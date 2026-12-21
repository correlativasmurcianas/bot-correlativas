import base64
import hashlib
import io
import json
import os
import re
import time

from google import genai
from google.genai import types
from PIL import Image, ImageOps

try:
    import requests
except Exception:
    requests = None

try:
    import pymupdf
except Exception:
    pymupdf = None

MODELOS_GEMINI_RESPALDO_FIJO = [
    "gemini-helium",
    "gemini-4-hydrogen",
    "gemini-3.5-flash-lite",
]

# Lista negra futura: excluye modelos de pago fijo, especializados o legados,
# permitiendo automáticamente gemini-helium y cualquier futuro modelo general por elemento.
_GEMINI_EXCLUIR_RE = re.compile(
    r"(?:pro|ultra|argon|carbon|neon|tts|image|imagen|veo|embed|decision|aqa|"
    r"robotics|computer|research|live|audio|nano|transcribe|lyria|learnlm|"
    r"customtools|latest|gemma|omni|antigravity|exp-|\b1\.0\b|\b1\.5\b|\b2\.0\b|\b2\.5\b|\b3\.[0-4]\b)"
)

_GEMINI_AGOTADOS = set()       # (idx_k, mod) -> cuota diaria agotada en este run
_GEMINI_AGOTADOS_PERM = set()  # (idx_k, mod) -> clave inválida o modelo 404
_GEMINI_COOLDOWN = {}          # (idx_k, mod) -> timestamp hasta el que pausar
_GEMINI_MOD_AGOTADO = set()    # modelos agotados en todas las claves
_CLIENTES_GEMINI = {}
_PROVS_AGOTADOS = set()        # (prov, key_hash) -> 401/402/403
_PROVS_COOLDOWN = {}           # (prov, key_hash) -> timestamp cooldown
_CACHE_MODELOS = {}
_ULTIMO_PROVEEDOR = ""

MAX_INLINE_BYTES = 18 * 1024 * 1024


def obtener_ultimo_proveedor() -> str:
    return _ULTIMO_PROVEEDOR


def _split_keys(env_name: str) -> list[str]:
    return [k.strip() for k in os.environ.get(env_name, "").split(",") if len(k.strip()) > 8]


def _limpiar_cf_token(raw: str) -> str:
    s = (raw or "").strip()
    m = re.search(r"Bearer\s+([A-Za-z0-9_.\-=]+)", s)
    if m:
        return m.group(1).strip()
    return "" if ("\n" in s or "curl " in s or "{" in s) else s


def _cf_tokens() -> list[str]:
    out = []
    for raw in os.environ.get("CF_API_TOKEN", "").split(","):
        tok = _limpiar_cf_token(raw)
        if len(tok) > 8:
            out.append(tok)
    return out


def resumen_proveedores_activos() -> str:
    cf_ok = len(_cf_tokens()) if os.environ.get("CF_ACCOUNT_ID", "").strip() else 0
    conteos = [
        ("Gemini", len(_split_keys("GEMINI_API_KEY"))),
        ("Groq", len(_split_keys("GROQ_API_KEY"))),
        ("SambaNova", len(_split_keys("SAMBANOVA_API_KEY"))),
        ("Mistral", len(_split_keys("MISTRAL_API_KEY"))),
        ("NVIDIA", len(_split_keys("NVIDIA_API_KEY"))),
        ("Cohere", len(_split_keys("COHERE_API_KEY"))),
        ("Cloudflare", cf_ok),
        ("OpenRouter", len(_split_keys("OPENROUTER_API_KEY"))),
    ]
    return " | ".join(f"{n}:{c}" for n, c in conteos if c > 0) or "NINGUNO"


def _modelo_gemini_usa_thinking(modelo: str) -> bool:
    ml = str(modelo or "").lower()
    if "lite" in ml:
        return False
    return (
        any(v in ml for v in ("helium", "hydrogen", "3.8", "4-", "3.7", "3.6"))
        or not bool(re.search(r"gemini-\d", ml))
    )


def _asegurar_respaldo_gemini(mods: list[str], rapido_primero: bool = False) -> list[str]:
    out = []
    fijos = (
        ["gemini-3.5-flash-lite", "gemini-helium", "gemini-4-hydrogen"]
        if rapido_primero
        else list(MODELOS_GEMINI_RESPALDO_FIJO)
    )
    for m in (mods or []):
        m_s = str(m or "").strip()
        if m_s and m_s not in out:
            out.append(m_s)
    for f in fijos:
        if f not in out:
            out.append(f)
    return out


def _safe_json_response(resp) -> dict | None:
    try:
        data = resp.json()
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _extraer_contenido_openai(resp) -> str:
    data = _safe_json_response(resp)
    if not data:
        return ""
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return ""
    msg = choices[0].get("message")
    if not isinstance(msg, dict):
        return ""
    content = msg.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        partes = [
            str(it.get("text") or "")
            for it in content
            if isinstance(it, dict) and it.get("type") == "text"
        ]
        return "\n".join(partes).strip()
    return ""


def descubrir_modelos_gemini_gratis(rapido_primero: bool = False) -> list[str]:
    """Autodescubre gemini-helium, flash/lite >= 3.5 y cualquier futuro modelo general sin número."""
    cache_k = f"gem_{rapido_primero}"
    if cache_k in _CACHE_MODELOS:
        return _CACHE_MODELOS[cache_k]
    base = _asegurar_respaldo_gemini([], rapido_primero=rapido_primero)
    keys = _split_keys("GEMINI_API_KEY")
    if not keys or requests is None:
        _CACHE_MODELOS[cache_k] = base
        return base
    for k in keys:
        try:
            r = requests.get(f"https://generativelanguage.googleapis.com/v1beta/models?key={k}", timeout=6)
            if r.status_code != 200:
                continue
            data = _safe_json_response(r) or {}
            cands = []
            for m in data.get("models", []):
                if not isinstance(m, dict):
                    continue
                mid = str(m.get("name") or "").replace("models/", "").strip()
                ml = mid.lower()
                if not ml.startswith("gemini-"):
                    continue
                if "generateContent" not in (m.get("supportedGenerationMethods") or []):
                    continue
                if _GEMINI_EXCLUIR_RE.search(ml):
                    continue
                if re.match(r"^gemini-(?:3\.7|3\.6|3\.5)-flash$", ml):
                    continue

                mv = re.search(r"gemini-(\d+(?:\.\d+)?)", ml)
                ver = float(mv.group(1)) if mv else 0.0
                es_sin_num = (ver == 0.0)
                if not es_sin_num and ver < 3.5:
                    continue

                es_lite = "lite" in ml
                es_helium = "helium" in ml
                es_hydrogen = "hydrogen" in ml
                es_preview = bool(re.search(r"(?:preview|-\d{4}$)", ml))

                if rapido_primero:
                    prio = (
                        95 if es_lite else
                        90 if es_helium else
                        82 if (es_sin_num and not es_hydrogen) else
                        75 if es_hydrogen else
                        60 + min(ver, 20.0)
                    )
                else:
                    prio = (
                        95 if es_helium else
                        88 if (es_sin_num and not es_hydrogen) else
                        80 if es_hydrogen else
                        70 + min(ver, 20.0) if not es_lite else
                        50 + min(ver, 20.0)
                    )
                if es_preview:
                    prio -= 8
                cands.append((prio, mid))

            cands.sort(key=lambda x: x[0], reverse=True)
            out = _asegurar_respaldo_gemini([mid for _, mid in cands[:5]], rapido_primero=rapido_primero)
            _CACHE_MODELOS[cache_k] = out[:6]
            return _CACHE_MODELOS[cache_k]
        except Exception:
            continue
    _CACHE_MODELOS[cache_k] = base
    return base


def descubrir_modelos_gemini_tts() -> list[str]:
    if "gem_tts" in _CACHE_MODELOS:
        return _CACHE_MODELOS["gem_tts"]
    base = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
    keys = _split_keys("GEMINI_API_KEY")
    if not keys or requests is None:
        return base
    for k in keys:
        try:
            r = requests.get(f"https://generativelanguage.googleapis.com/v1beta/models?key={k}", timeout=6)
            if r.status_code != 200:
                continue
            data = _safe_json_response(r) or {}
            cands = []
            for m in data.get("models", []):
                if not isinstance(m, dict):
                    continue
                mid = str(m.get("name") or "").replace("models/", "").strip()
                ml = mid.lower()
                if "tts" in ml and not any(x in ml for x in ("pro", "ultra", "argon", "carbon", "neon")):
                    mv = re.search(r"gemini-(\d+(?:\.\d+)?)", ml)
                    ver = float(mv.group(1)) if mv else 99.0
                    cands.append(((ver, 0 if "lite" in ml else 1), mid))
            cands.sort(key=lambda x: x[0], reverse=True)
            vistos = [mid for _, mid in cands]
            out = vistos + [b for b in base if b not in vistos]
            if out:
                _CACHE_MODELOS["gem_tts"] = out[:4]
                return _CACHE_MODELOS["gem_tts"]
        except Exception:
            continue
    return base


def descubrir_modelos_groq(es_vision: bool = False) -> list[str]:
    cache_k = f"groq_{es_vision}"
    if cache_k in _CACHE_MODELOS:
        return _CACHE_MODELOS[cache_k]
    base = (
        ["qwen/qwen3.8-27b", "meta-llama/llama-4-scout-17b-16e-instruct"]
        if es_vision
        else ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"]
    )
    keys = _split_keys("GROQ_API_KEY")
    if not keys or requests is None:
        return base
    for tok in keys:
        try:
            r = requests.get("https://api.groq.com/openai/v1/models", headers={"Authorization": f"Bearer {tok}"}, timeout=6)
            if r.status_code != 200:
                continue
            data = _safe_json_response(r) or {}
            activos = {str(m.get("id") or "") for m in data.get("data", []) if isinstance(m, dict) and m.get("active", True)}
            nuevos = [
                mid for mid in activos
                if not any(x in mid.lower() for x in ("whisper", "guard", "tts", "orpheus", "embed", "rerank"))
                and (
                    ("vision" in mid.lower() or "scout" in mid.lower() or "qwen3.8" in mid.lower() or "llama-4" in mid.lower())
                    if es_vision
                    else any(k in mid.lower() for k in ("gpt-oss", "qwen3", "llama-4", "llama-3.3"))
                )
            ]
            out = [b for b in base if b in activos] + [n for n in sorted(nuevos, reverse=True) if n not in base]
            if out:
                _CACHE_MODELOS[cache_k] = out[:4]
                return _CACHE_MODELOS[cache_k]
        except Exception:
            continue
    return base


def descubrir_modelos_openrouter_gratis(es_vision: bool = False) -> list[str]:
    cache_k = f"or_{es_vision}"
    if cache_k in _CACHE_MODELOS:
        return _CACHE_MODELOS[cache_k]
    base = ["google/gemma-4-31b-it:free", "openrouter/free"] if es_vision else ["openrouter/free"]
    if requests is None:
        return base
    try:
        r = requests.get("https://openrouter.ai/api/v1/models", timeout=7)
        if r.status_code == 200:
            data = _safe_json_response(r) or {}
            out = []
            for m in data.get("data", []):
                if not isinstance(m, dict):
                    continue
                mid = str(m.get("id") or "")
                pr = m.get("pricing") or {}
                if (
                    not mid.endswith(":free")
                    or str(pr.get("prompt", "1")) != "0"
                    or str(pr.get("completion", "1")) != "0"
                ):
                    continue
                mods_in = ((m.get("architecture") or {}).get("input_modalities") or [])
                if es_vision and "image" not in mods_in:
                    continue
                if any(k in mid.lower() for k in ("gemma-4", "qwen3.8", "qwen3", "llama-4", "mistral", "deepseek", "helium")):
                    out.append(mid)
            for b in base:
                if b not in out:
                    out.append(b)
            _CACHE_MODELOS[cache_k] = out[:4]
            return _CACHE_MODELOS[cache_k]
    except Exception:
        pass
    return base


def descubrir_modelos_nvidia() -> list[str]:
    cache_k = "nvidia"
    if cache_k in _CACHE_MODELOS:
        return _CACHE_MODELOS[cache_k]
    base = ["google/gemma-4-31b-it"]
    keys = _split_keys("NVIDIA_API_KEY")
    if not keys or requests is None:
        return base
    for tok in keys:
        try:
            r = requests.get("https://integrate.api.nvidia.com/v1/models", headers={"Authorization": f"Bearer {tok}"}, timeout=6)
            if r.status_code != 200:
                continue
            data = _safe_json_response(r) or {}
            activos = []
            for m in data.get("data", []):
                if not isinstance(m, dict):
                    continue
                mid = str(m.get("id") or "").strip()
                ml = mid.lower()
                if not mid or any(x in ml for x in ("embed", "rerank", "guard", "nemotron-parse", "cosmos", "reward", "whisper", "tts", "safety", "shield", "clip", "2-instruct")):
                    continue
                if any(k in ml for k in ("gemma-4", "qwen", "llama-4", "llama-3.3", "deepseek", "mistral-large")):
                    activos.append(mid)
            if activos:
                activos.sort(
                    key=lambda s: ("gemma-4" in s.lower(), "qwen" in s.lower(), "mistral-large" in s.lower(), "llama-4" in s.lower()),
                    reverse=True,
                )
                _CACHE_MODELOS[cache_k] = activos[:3]
                return _CACHE_MODELOS[cache_k]
        except Exception:
            continue
    return base


def __getattr__(name: str):
    """Inicialización lazy para evitar peticiones HTTP al importar ia_comite."""
    if name == "MODELOS_GEMINI":
        return descubrir_modelos_gemini_gratis(rapido_primero=False)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _obtener_cliente_gemini(k: str, forzar: bool = False):
    if forzar or k not in _CLIENTES_GEMINI:
        try:
            _CLIENTES_GEMINI[k] = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=28_000))
        except Exception:
            _CLIENTES_GEMINI[k] = genai.Client(api_key=k)
    return _CLIENTES_GEMINI[k]


def _sanear_saltos_en_json(s: str) -> str:
    """Escapa saltos de línea literales dentro de cadenas JSON malformadas por modelos abiertos."""
    out = []
    en_str = False
    esc = False
    for ch in s:
        if esc:
            out.append(ch)
            esc = False
            continue
        if ch == "\\":
            out.append(ch)
            esc = True
            continue
        if ch == '"':
            en_str = not en_str
            out.append(ch)
            continue
        if en_str and ch == "\n":
            out.append("\\n")
        elif en_str and ch == "\r":
            continue
        elif en_str and ch == "\t":
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def _extraer_json(texto: str):
    txt = re.sub(r"<think>[\s\S]*?</think>", "", str(texto or "")).strip()
    txt = re.sub(r"^```json\s*|^```\s*|```\s*$", "", txt, flags=re.I | re.M).strip()
    if not txt:
        return None
    try:
        data = json.loads(txt)
        return data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else (data if isinstance(data, dict) else None)
    except Exception:
        pass

    m = re.search(r"\{[\s\S]*\}", txt)
    if not m:
        return None
    cand = re.sub(r",\s*([}\]])", r"\1", m.group())
    cand = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F]", "", cand)
    for intento in (cand, _sanear_saltos_en_json(cand)):
        try:
            data = json.loads(intento)
            return data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else (data if isinstance(data, dict) else None)
        except Exception:
            continue
    return None


def extraer_texto_pdf_completo(contenido_bytes: bytes, max_pags: int = 8) -> str:
    """Extrae texto PDF des-guionizando saltos de línea de prensa antigua y cerrando PyMuPDF siempre."""
    if pymupdf is None or not contenido_bytes or not contenido_bytes.startswith(b"%PDF"):
        return ""
    try:
        doc = pymupdf.open(stream=contenido_bytes, filetype="pdf")
        try:
            partes = []
            for i in range(min(len(doc), max_pags)):
                t = (doc[i].get_text("text") or "").strip()
                if t:
                    partes.append(re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", t))
            return "\n\n".join(partes).strip()
        finally:
            doc.close()
    except Exception:
        return ""


def _extraer_texto_pdf_si_existe(contenido_bytes: bytes, mime_type: str) -> str:
    """Conservada por compatibilidad con tests_sistema.py y otros bots del repo."""
    if mime_type != "application/pdf":
        return ""
    txt = extraer_texto_pdf_completo(contenido_bytes, max_pags=6)
    return txt[:14000] if len(txt) >= 160 else ""


def _renderizar_portada_pdf_jpg(contenido_bytes: bytes, dpi: int = 160) -> bytes:
    if pymupdf is None or not contenido_bytes or not contenido_bytes.startswith(b"%PDF"):
        return b""
    try:
        doc = pymupdf.open(stream=contenido_bytes, filetype="pdf")
        try:
            return doc[0].get_pixmap(dpi=dpi, alpha=False).tobytes("jpeg")
        finally:
            doc.close()
    except Exception:
        return b""


def _preparar_b64_imagen(contenido_bytes: bytes, mime_type: str) -> str:
    img_b = _renderizar_portada_pdf_jpg(contenido_bytes, dpi=175) if mime_type == "application/pdf" else contenido_bytes
    if not img_b:
        return ""
    try:
        with Image.open(io.BytesIO(img_b)) as raw_im:
            im = ImageOps.exif_transpose(raw_im).convert("RGB")
        try:
            if max(im.size) > 2000:
                im.thumbnail((2000, 2000), Image.Resampling.LANCZOS)
            with io.BytesIO() as buf:
                im.save(buf, format="JPEG", quality=85)
                return base64.b64encode(buf.getvalue()).decode("utf-8")
        finally:
            im.close()
    except Exception:
        return ""


def _intentar_gemini_multimotor(
    gemini_keys: list[str],
    modelos: list[str],
    contents_gemini: list,
    inicio: float,
    max_seg: int,
    ignorar_cooldown: bool = False,
) -> dict | None:
    global _ULTIMO_PROVEEDOR
    for mod in modelos:
        if mod in _GEMINI_MOD_AGOTADO:
            continue
        fallos_429_mod = 0
        for idx_k, k in enumerate(gemini_keys):
            if (idx_k, mod) in _GEMINI_AGOTADOS_PERM or (idx_k, mod) in _GEMINI_AGOTADOS:
                continue
            if not ignorar_cooldown and time.time() < _GEMINI_COOLDOWN.get((idx_k, mod), 0):
                continue
            if inicio > 0 and (time.time() - inicio) > max_seg:
                return None
            try:
                client = _obtener_cliente_gemini(k)
                cfg_kw = {"response_mime_type": "application/json", "temperature": 0.0}
                usa_think = _modelo_gemini_usa_thinking(mod)
                if usa_think and hasattr(types, "ThinkingConfig"):
                    cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                try:
                    resp = client.models.generate_content(
                        model=mod, contents=contents_gemini, config=types.GenerateContentConfig(**cfg_kw),
                    )
                except Exception as e_t:
                    msg_t = str(e_t).lower()
                    if usa_think and ("thinking" in msg_t or "400" in msg_t or "invalid" in msg_t or "unsupported" in msg_t):
                        cfg_kw.pop("thinking_config", None)
                        resp = client.models.generate_content(
                            model=mod, contents=contents_gemini, config=types.GenerateContentConfig(**cfg_kw),
                        )
                    else:
                        raise
                datos = _extraer_json(getattr(resp, "text", "") or "")
                if isinstance(datos, dict):
                    _ULTIMO_PROVEEDOR = f"Gemini/{mod}"
                    return datos
                print(f"   [ia_comite] Gemini/{mod} sin JSON válido.")
            except Exception as e:
                err = str(e)
                err_l = err.lower()
                if any(c in err for c in ("401", "402", "403", "API_KEY_INVALID")):
                    for m_all in modelos:
                        _GEMINI_AGOTADOS_PERM.add((idx_k, m_all))
                    print(f"   [ia_comite] Gemini key #{idx_k + 1} inválida (HTTP 401/403).")
                elif any(c in err for c in ("404", "410", "NOT_FOUND")):
                    _GEMINI_AGOTADOS_PERM.add((idx_k, mod))
                    _GEMINI_MOD_AGOTADO.add(mod)
                    print(f"   [ia_comite] Gemini/{mod} no disponible (404), saltando modelo.")
                    break
                elif any(c in err for c in ("429", "RESOURCE_EXHAUSTED")):
                    es_diario = any(x in err_l for x in ("perday", "per_day", "daily", "limit: 0", "exceeded your current quota"))
                    if es_diario:
                        _GEMINI_AGOTADOS.add((idx_k, mod))
                        fallos_429_mod += 1
                        if fallos_429_mod >= len(gemini_keys):
                            _GEMINI_MOD_AGOTADO.add(mod)
                            print(f"   [ia_comite] Gemini/{mod} sin cuota diaria ({fallos_429_mod} clave/s); pausado este run.")
                            break
                    else:
                        _GEMINI_COOLDOWN[(idx_k, mod)] = time.time() + 65
                        print(f"   [ia_comite] Gemini/{mod} límite por minuto (cooldown 65s).")
                elif any(c in err for c in ("408", "500", "502", "503", "504", "UNAVAILABLE", "DEADLINE_EXCEEDED", "timed out", "timeout")):
                    _GEMINI_COOLDOWN[(idx_k, mod)] = time.time() + 40
                    print(f"   [ia_comite] Gemini/{mod} saturado/timeout (cooldown 40s).")
                elif "closed" in err_l:
                    _obtener_cliente_gemini(k, forzar=True)
                else:
                    print(f"   [ia_comite] Gemini/{mod}: {err[:100]}")
    return None


def _intentar_externos_openai(prompt: str, b64: str, solo_texto: bool, inicio: float, max_seg: int) -> dict | None:
    """Recorre los 7 proveedores OpenAI-compatible con requests.post puro y rotación completa de claves."""
    global _ULTIMO_PROVEEDOR
    if requests is None:
        return None
    es_vis = (not solo_texto) and bool(b64)
    if not solo_texto and not b64:
        return None

    cf_acc = os.environ.get("CF_ACCOUNT_ID", "").strip()
    proveedores = [
        ("Groq", "https://api.groq.com/openai/v1/chat/completions", _split_keys("GROQ_API_KEY"), descubrir_modelos_groq(es_vision=es_vis), True),
        ("SambaNova", "https://api.sambanova.ai/v1/chat/completions", _split_keys("SAMBANOVA_API_KEY"), ["gpt-oss-120b", "Meta-Llama-3.3-70B-Instruct"] if not es_vis else [], False),
        ("Mistral", "https://api.mistral.ai/v1/chat/completions", _split_keys("MISTRAL_API_KEY"), ["mistral-small-latest", "mistral-medium-latest"] if not es_vis else [], True),
        ("NVIDIA", "https://integrate.api.nvidia.com/v1/chat/completions", _split_keys("NVIDIA_API_KEY"), descubrir_modelos_nvidia() if not es_vis else ["google/gemma-4-31b-it"], False),
        ("Cohere", "https://api.cohere.ai/compatibility/v1/chat/completions", _split_keys("COHERE_API_KEY"), ["command-a-03-2025"] if not es_vis else [], False),
        ("Cloudflare", f"https://api.cloudflare.com/client/v4/accounts/{cf_acc}/ai/v1/chat/completions" if cf_acc else "", _cf_tokens(), ["@cf/openai/gpt-oss-120b", "@cf/meta/llama-3.3-70b-instruct-fp8-fast"] if not es_vis else [], False),
        ("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", _split_keys("OPENROUTER_API_KEY"), descubrir_modelos_openrouter_gratis(es_vision=es_vis), False),
    ]

    ahora = time.time()
    for prov, url, tokens, mods, use_j in proveedores:
        if not url or not tokens or not mods:
            continue
        for tok in tokens:
            if inicio > 0 and (time.time() - inicio) > max_seg:
                return None
            kh = hashlib.md5(tok.encode("utf-8")).hexdigest()[:8]
            cred_id = (prov, kh)
            if cred_id in _PROVS_AGOTADOS or ahora < _PROVS_COOLDOWN.get(cred_id, 0):
                continue
            for mod in mods:
                if inicio > 0 and (time.time() - inicio) > max_seg:
                    return None
                try:
                    content = (
                        [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]
                        if es_vis else prompt
                    )
                    payload = {
                        "model": mod,
                        "temperature": 0.0,
                        "max_tokens": 2400,
                        "messages": [{"role": "user", "content": content}],
                    }
                    if use_j:
                        payload["response_format"] = {"type": "json_object"}
                    if prov == "Groq" and es_vis and "qwen" in mod.lower():
                        payload["reasoning_effort"] = "none"

                    hdrs = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
                    if prov == "OpenRouter":
                        hdrs["X-Title"] = "Las Correlativas Murcianas"

                    r = requests.post(url, headers=hdrs, json=payload, timeout=(8, 28))
                    if r.status_code == 400 and ("response_format" in payload or "reasoning_effort" in payload):
                        payload.pop("response_format", None)
                        payload.pop("reasoning_effort", None)
                        r = requests.post(url, headers=hdrs, json=payload, timeout=(8, 28))

                    if r.status_code == 200:
                        datos = _extraer_json(_extraer_contenido_openai(r))
                        if isinstance(datos, dict):
                            _ULTIMO_PROVEEDOR = f"{prov}/{mod}"
                            return datos
                        print(f"   [ia_comite] {prov}/{mod} HTTP 200 sin JSON válido.")
                    elif r.status_code in (401, 402, 403):
                        _PROVS_AGOTADOS.add(cred_id)
                        print(f"   [ia_comite] {prov} HTTP {r.status_code} (clave desactivada este run).")
                        break
                    elif r.status_code in (429, 500, 502, 503, 504):
                        _PROVS_COOLDOWN[cred_id] = time.time() + 45
                        print(f"   [ia_comite] {prov}/{mod} HTTP {r.status_code} (cooldown 45s).")
                        break
                    else:
                        print(f"   [ia_comite] {prov}/{mod} HTTP {r.status_code}.")
                except Exception as e_ext:
                    _PROVS_COOLDOWN[cred_id] = time.time() + 30
                    print(f"   [ia_comite] {prov}/{mod} error: {str(e_ext)[:90]}")
                    break
    return None


def analizar_texto_multimotor(prompt_texto: str, inicio: float = 0.0, max_seg: int = 120) -> dict | None:
    """Triaje ultrarrápido solo texto: usa los 7 externos primero (ahorra cuota Gemini) y Gemini como respaldo."""
    global _ULTIMO_PROVEEDOR
    _ULTIMO_PROVEEDOR = ""
    res_ext = _intentar_externos_openai(prompt_texto, "", solo_texto=True, inicio=inicio, max_seg=max_seg)
    if res_ext is not None:
        return res_ext
    gemini_keys = _split_keys("GEMINI_API_KEY")
    if gemini_keys:
        mods_gem = _asegurar_respaldo_gemini(descubrir_modelos_gemini_gratis(rapido_primero=True), rapido_primero=True)
        return _intentar_gemini_multimotor(gemini_keys, mods_gem, [prompt_texto], inicio, max_seg)
    return None


def analizar_documento_multimotor(
    contenido_bytes: bytes,
    mime_type: str,
    prompt_custom: str = "",
    inicio: float = 0.0,
    max_seg: int = 220,
    texto_extra: str = "",
    preferir_texto_externo: bool = False,
) -> dict | None:
    """Cascada completa de 8 proveedores (texto + visión), 100 % compatible con todos los bots."""
    global _ULTIMO_PROVEEDOR
    _ULTIMO_PROVEEDOR = ""

    datos_bytes = contenido_bytes or b""
    mime_safe = str(mime_type or "application/pdf").strip()

    texto_ocr = (texto_extra or "").strip()
    if len(texto_ocr) < 160 and datos_bytes:
        texto_ocr = _extraer_texto_pdf_si_existe(datos_bytes, mime_safe)
    tiene_texto = len(texto_ocr) >= 160

    prompt_final = prompt_custom
    if tiene_texto:
        prompt_final = f"{prompt_custom}\n\nTEXTO EXTRAÍDO / VENTANA DEL DOCUMENTO:\n\"\"\"\n{texto_ocr[:10000]}\n\"\"\""

    # MODO AHORRO: si ya hay texto legible y el caller lo pide, prueba primero los 7 proveedores externos
    if preferir_texto_externo and tiene_texto:
        res_ext = _intentar_externos_openai(prompt_final, "", solo_texto=True, inicio=inicio, max_seg=max_seg)
        if res_ext is not None:
            return res_ext

    gemini_keys = _split_keys("GEMINI_API_KEY")
    contents_gemini = None
    if datos_bytes and len(datos_bytes) <= MAX_INLINE_BYTES and not (preferir_texto_externo and tiene_texto):
        contents_gemini = [types.Part.from_bytes(data=datos_bytes, mime_type=mime_safe), prompt_final]
    elif tiene_texto:
        contents_gemini = [prompt_final]
    elif datos_bytes:
        img_fb = _renderizar_portada_pdf_jpg(datos_bytes, dpi=150)
        if img_fb and len(img_fb) <= MAX_INLINE_BYTES:
            contents_gemini = [types.Part.from_bytes(data=img_fb, mime_type="image/jpeg"), prompt_final]

    if contents_gemini is not None and gemini_keys:
        mods_gem = _asegurar_respaldo_gemini(descubrir_modelos_gemini_gratis(rapido_primero=False), rapido_primero=False)
        res_g = _intentar_gemini_multimotor(gemini_keys, mods_gem, contents_gemini, inicio, max_seg)
        if res_g is not None:
            return res_g

    if tiene_texto and not preferir_texto_externo:
        res_ext = _intentar_externos_openai(prompt_final, "", solo_texto=True, inicio=inicio, max_seg=max_seg)
        if res_ext is not None:
            return res_ext

    b64 = _preparar_b64_imagen(datos_bytes, mime_safe) if datos_bytes else ""
    if b64:
        res_vis = _intentar_externos_openai(prompt_final, b64, solo_texto=False, inicio=inicio, max_seg=max_seg)
        if res_vis is not None:
            return res_vis

    return None
