import os
import re
import io
import json
import time
import base64
from PIL import Image
from curl_cffi import requests as cffi_requests
from google import genai
from google.genai import types

try:
    import requests
except Exception:
    requests = None

try:
    import pymupdf
except Exception:
    pymupdf = None

MODELOS_GEMINI_RESPALDO_FIJO = [
    "gemini-4-hydrogen",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
]

_GEMINI_AGOTADOS = set()
_GEMINI_AGOTADOS_PERM = set()
_GEMINI_COOLDOWN = {}
_CLIENTES_GEMINI = {}
_PROVS_AGOTADOS = set()
_CACHE_MODELOS = {}

MAX_INLINE_BYTES = 18 * 1024 * 1024


def _asegurar_respaldo_gemini(mods: list[str], rapido_primero: bool = False) -> list[str]:
    out = []
    fijos = (
        ["gemini-3.5-flash-lite", "gemini-4-hydrogen", "gemini-3.8-flash"]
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
    return content.strip() if isinstance(content, str) else ""


def descubrir_modelos_gemini_gratis(rapido_primero: bool = False) -> list[str]:
    cache_k = f"gem_{rapido_primero}"
    if cache_k in _CACHE_MODELOS:
        return _CACHE_MODELOS[cache_k]
    base = _asegurar_respaldo_gemini([], rapido_primero=rapido_primero)
    keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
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
                if "generateContent" not in (m.get("supportedGenerationMethods") or []):
                    continue
                if any(x in ml for x in ("pro", "ultra", "argon", "carbon", "neon", "tts", "image", "veo", "embed", "aqa", "robotics", "computer", "research", "2.0", "1.5", "1.0", "latest")):
                    continue
                if any(kw in ml for kw in ("hydrogen", "flash")):
                    mv = re.search(r"gemini-(\d+(?:\.\d+)?)", ml)
                    ver = float(mv.group(1)) if mv else 0.0
                    if ver >= 3.5:
                        bonus = 3 if (rapido_primero and "lite" in ml) else (2 if "hydrogen" in ml else (1 if "lite" not in ml else 0))
                        cands.append(((ver, bonus), mid))
            cands.sort(key=lambda x: x[0], reverse=True)
            out = _asegurar_respaldo_gemini([mid for _, mid in cands[:4]], rapido_primero=rapido_primero)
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
    keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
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
                if "tts" in ml and not any(x in ml for x in ("pro", "ultra", "argon", "carbon")):
                    mv = re.search(r"gemini-(\d+(?:\.\d+)?)", ml)
                    ver = float(mv.group(1)) if mv else 0.0
                    cands.append(((ver, 0 if "lite" in ml else 1), mid))
            cands.sort(key=lambda x: x[0], reverse=True)
            out = [mid for _, mid in cands] + [b for b in base if b not in [m for _, m in cands]]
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
    keys = [k.strip() for k in os.environ.get("GROQ_API_KEY", "").split(",") if k.strip()]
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
                if not any(x in mid.lower() for x in ("whisper", "guard", "tts", "orpheus"))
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
                if not mid.endswith(":free") or str(pr.get("prompt", "1")) != "0":
                    continue
                mods_in = ((m.get("architecture") or {}).get("input_modalities") or [])
                if es_vision and "image" not in mods_in:
                    continue
                if any(k in mid.lower() for k in ("gemma-4", "qwen3.8", "qwen3", "llama-4", "mistral")):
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
    keys = [k.strip() for k in os.environ.get("NVIDIA_API_KEY", "").split(",") if k.strip()]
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
                activos.sort(key=lambda s: ("gemma-4" in s.lower(), "qwen" in s.lower(), "mistral-large" in s.lower(), "llama-4" in s.lower()), reverse=True)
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
        _CLIENTES_GEMINI[k] = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=30_000))
    return _CLIENTES_GEMINI[k]


def _extraer_json(texto: str):
    txt = re.sub(r"<think>[\s\S]*?</think>", "", str(texto or "")).strip()
    txt = re.sub(r"^```json\s*|^```\s*|```\s*$", "", txt, flags=re.I | re.M).strip()
    if not txt:
        return None
    try:
        data = json.loads(txt)
    except Exception:
        m = re.search(r"\{[\s\S]*\}", txt)
        if not m:
            return None
        try:
            data = json.loads(m.group())
        except Exception:
            return None
    return data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else (data if isinstance(data, dict) else None)


def _extraer_texto_pdf_si_existe(contenido_bytes: bytes, mime_type: str) -> str:
    if mime_type != "application/pdf" or pymupdf is None or not contenido_bytes.startswith(b"%PDF"):
        return ""
    try:
        doc = pymupdf.open(stream=contenido_bytes, filetype="pdf")
        txt = "\n".join((doc[i].get_text("text") or "").strip() for i in range(min(len(doc), 5))).strip()
        doc.close()
        return txt[:14000] if len(txt) >= 180 else ""
    except Exception:
        return ""


def _renderizar_portada_pdf_jpg(contenido_bytes: bytes, dpi: int = 160) -> bytes:
    if pymupdf is None or not contenido_bytes.startswith(b"%PDF"):
        return b""
    try:
        doc = pymupdf.open(stream=contenido_bytes, filetype="pdf")
        img_b = doc[0].get_pixmap(dpi=dpi, alpha=False).tobytes("jpeg")
        doc.close()
        return img_b
    except Exception:
        return b""


def _intentar_gemini_multimotor(gemini_keys: list[str], modelos: list[str], contents_gemini: list, inicio: float, max_seg: int, ignorar_cooldown: bool = False) -> dict | None:
    for mod in modelos:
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
                if "3.8" in mod or "4-" in mod:
                    cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                resp = client.models.generate_content(
                    model=mod,
                    contents=contents_gemini,
                    config=types.GenerateContentConfig(**cfg_kw),
                )
                datos = _extraer_json(getattr(resp, "text", "") or "")
                if isinstance(datos, dict):
                    return datos
                print(f"   [Aviso ia_comite Gemini {mod}] Respuesta sin JSON válido.")
            except Exception as e:
                err = str(e)
                print(f"   [Aviso ia_comite Gemini {mod}] {err[:120]}")
                if any(c in err for c in ("401", "402", "403", "API_KEY_INVALID")):
                    for m_all in modelos:
                        _GEMINI_AGOTADOS_PERM.add((idx_k, m_all))
                elif any(c in err for c in ("404", "410", "NOT_FOUND")):
                    _GEMINI_AGOTADOS_PERM.add((idx_k, mod))
                elif any(c in err for c in ("429", "RESOURCE_EXHAUSTED")):
                    _GEMINI_AGOTADOS.add((idx_k, mod))
                elif any(c in err for c in ("408", "500", "502", "503", "504", "UNAVAILABLE", "DEADLINE_EXCEEDED", "timed out", "timeout")):
                    _GEMINI_COOLDOWN[(idx_k, mod)] = time.time() + 35
                elif "closed" in err.lower():
                    _obtener_cliente_gemini(k, forzar=True)
    return None


def analizar_documento_multimotor(contenido_bytes: bytes, mime_type: str, prompt_custom: str = "", inicio: float = 0.0, max_seg: int = 220) -> dict | None:
    gemini_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    groq_keys = [k.strip() for k in os.environ.get("GROQ_API_KEY", "").split(",") if k.strip()]
    or_keys = [k.strip() for k in os.environ.get("OPENROUTER_API_KEY", "").split(",") if k.strip()]

    texto_ocr = _extraer_texto_pdf_si_existe(contenido_bytes, mime_type)
    prompt_final = prompt_custom
    if texto_ocr:
        prompt_final = f"{prompt_custom}\n\nTEXTO OCR EXTRAÍDO DEL PDF:\n\"\"\"\n{texto_ocr}\n\"\"\""

    # Evita exceder el límite inline de Gemini con PDFs grandes de hemeroteca
    contents_gemini = None
    if len(contenido_bytes) <= MAX_INLINE_BYTES:
        contents_gemini = [types.Part.from_bytes(data=contenido_bytes, mime_type=mime_type), prompt_final]
    elif texto_ocr:
        contents_gemini = [prompt_final]
    else:
        img_fb = _renderizar_portada_pdf_jpg(contenido_bytes, dpi=150)
        if img_fb and len(img_fb) <= MAX_INLINE_BYTES:
            contents_gemini = [types.Part.from_bytes(data=img_fb, mime_type="image/jpeg"), prompt_final]

    if contents_gemini is not None and gemini_keys:
        mods_gem = _asegurar_respaldo_gemini(descubrir_modelos_gemini_gratis(rapido_primero=False), rapido_primero=False)
        res_g = _intentar_gemini_multimotor(gemini_keys, mods_gem, contents_gemini, inicio, max_seg)
        if res_g is not None:
            return res_g

    b64 = ""
    if not texto_ocr:
        img_b = _renderizar_portada_pdf_jpg(contenido_bytes, dpi=180) if mime_type == "application/pdf" else contenido_bytes
        if img_b:
            try:
                im = Image.open(io.BytesIO(img_b)).convert("RGB")
                if max(im.size) > 2200:
                    im.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                im.save(buf, format="JPEG", quality=88)
                b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
            except Exception:
                b64 = ""

    for groq_key in groq_keys:
        if ("Groq", groq_key) in _PROVS_AGOTADOS:
            continue
        if inicio > 0 and (time.time() - inicio) > max_seg:
            return None
        for mod_g in descubrir_modelos_groq(es_vision=not bool(texto_ocr)):
            try:
                if texto_ocr:
                    payload = {"model": mod_g, "temperature": 0.0, "max_tokens": 2500, "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": prompt_final}]}
                elif b64:
                    payload = {"model": mod_g, "temperature": 0.0, "max_tokens": 2500, "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": [{"type": "text", "text": prompt_final}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}]}
                    if "qwen" in mod_g.lower():
                        payload["reasoning_effort"] = "none"
                else:
                    break
                r = cffi_requests.post("https://api.groq.com/openai/v1/chat/completions", headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"}, json=payload, timeout=28)
                if r.status_code == 400 and ("response_format" in payload or "reasoning_effort" in payload):
                    payload.pop("response_format", None)
                    payload.pop("reasoning_effort", None)
                    r = cffi_requests.post("https://api.groq.com/openai/v1/chat/completions", headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"}, json=payload, timeout=28)
                if r.status_code == 200:
                    datos = _extraer_json(_extraer_contenido_openai(r))
                    if isinstance(datos, dict):
                        return datos
                    print(f"   [Aviso ia_comite Groq {mod_g}] Respuesta 200 sin JSON válido.")
                else:
                    print(f"   [Aviso ia_comite Groq {mod_g}] HTTP {r.status_code}")
                    if r.status_code in (401, 402, 403):
                        _PROVS_AGOTADOS.add(("Groq", groq_key))
                        break
            except Exception as e_g:
                print(f"   [Error ia_comite Groq {mod_g}] {str(e_g)[:120]}")

    for or_key in or_keys:
        if ("OpenRouter", or_key) in _PROVS_AGOTADOS:
            continue
        if inicio > 0 and (time.time() - inicio) > max_seg:
            return None
        for mod_o in descubrir_modelos_openrouter_gratis(es_vision=not bool(texto_ocr)):
            try:
                content = prompt_final if texto_ocr else ([{"type": "text", "text": prompt_final}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}] if b64 else None)
                if not content:
                    break
                r = cffi_requests.post("https://openrouter.ai/api/v1/chat/completions", headers={"Authorization": f"Bearer {or_key}", "Content-Type": "application/json"}, json={"model": mod_o, "temperature": 0.0, "max_tokens": 2500, "messages": [{"role": "user", "content": content}]}, timeout=28)
                if r.status_code == 200:
                    datos = _extraer_json(_extraer_contenido_openai(r))
                    if isinstance(datos, dict):
                        return datos
                    print(f"   [Aviso ia_comite OpenRouter {mod_o}] Respuesta 200 sin JSON válido.")
                else:
                    print(f"   [Aviso ia_comite OpenRouter {mod_o}] HTTP {r.status_code}")
                    if r.status_code in (401, 402, 403):
                        _PROVS_AGOTADOS.add(("OpenRouter", or_key))
                        break
            except Exception as e_o:
                print(f"   [Error ia_comite OpenRouter {mod_o}] {str(e_o)[:120]}")

    # Reintento final con modelos de respaldo fijos de Gemini si solo tuvieron cooldown temporal
    if contents_gemini is not None and gemini_keys and (inicio <= 0 or (time.time() - inicio) <= max_seg):
        pendientes = any(
            (idx_k, m_f) not in _GEMINI_AGOTADOS_PERM and (idx_k, m_f) not in _GEMINI_AGOTADOS
            for m_f in MODELOS_GEMINI_RESPALDO_FIJO
            for idx_k in range(len(gemini_keys))
        )
        if pendientes:
            time.sleep(3)
            return _intentar_gemini_multimotor(
                gemini_keys, list(MODELOS_GEMINI_RESPALDO_FIJO), contents_gemini, inicio, max_seg, ignorar_cooldown=True
            )
    return None
