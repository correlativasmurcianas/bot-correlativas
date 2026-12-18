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

_GEMINI_AGOTADOS = set()
_GEMINI_COOLDOWN = {}
_CLIENTES_GEMINI = {}
_PROVS_AGOTADOS = set()
_CACHE_MODELOS = {}

MAX_INLINE_BYTES = 18 * 1024 * 1024


def descubrir_modelos_gemini_gratis(rapido_primero: bool = False) -> list[str]:
    cache_k = f"gem_{rapido_primero}"
    if cache_k in _CACHE_MODELOS:
        return _CACHE_MODELOS[cache_k]
    base = (
        ["gemini-3.5-flash-lite", "gemini-4-hydrogen", "gemini-3.8-flash"]
        if rapido_primero
        else ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]
    )
    keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    if not keys or requests is None:
        _CACHE_MODELOS[cache_k] = base
        return base
    try:
        r = requests.get(f"https://generativelanguage.googleapis.com/v1beta/models?key={keys[0]}", timeout=6)
        if r.status_code == 200:
            cands = []
            for m in r.json().get("models", []):
                mid = str(m.get("name") or "").replace("models/", "").strip()
                ml = mid.lower()
                if "generateContent" not in (m.get("supportedGenerationMethods") or []):
                    continue
                if any(x in ml for x in ("pro", "ultra", "argon", "carbon", "neon", "tts", "image", "veo", "embed", "aqa", "robotics", "computer", "research", "2.0", "1.5", "1.0", "latest")):
                    continue
                if any(k in ml for k in ("hydrogen", "flash")):
                    mv = re.search(r"gemini-(\d+(?:\.\d+)?)", ml)
                    ver = float(mv.group(1)) if mv else 0.0
                    if ver >= 3.5:
                        bonus = 3 if (rapido_primero and "lite" in ml) else (2 if "hydrogen" in ml else (1 if "lite" not in ml else 0))
                        cands.append(((ver, bonus), mid))
            cands.sort(key=lambda x: x[0], reverse=True)
            out = []
            for _, mid in cands:
                if mid not in out:
                    out.append(mid)
            for b in base:
                if b not in out:
                    out.append(b)
            if out:
                _CACHE_MODELOS[cache_k] = out[:5]
                return _CACHE_MODELOS[cache_k]
    except Exception:
        pass
    _CACHE_MODELOS[cache_k] = base
    return base


def descubrir_modelos_gemini_tts() -> list[str]:
    if "gem_tts" in _CACHE_MODELOS:
        return _CACHE_MODELOS["gem_tts"]
    base = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
    keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    if not keys or requests is None:
        return base
    try:
        r = requests.get(f"https://generativelanguage.googleapis.com/v1beta/models?key={keys[0]}", timeout=6)
        if r.status_code == 200:
            cands = []
            for m in r.json().get("models", []):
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
        pass
    return base


def descubrir_modelos_groq(es_vision: bool = False) -> list[str]:
    cache_k = f"groq_{es_vision}"
    if cache_k in _CACHE_MODELOS:
        return _CACHE_MODELOS[cache_k]
    base = ["qwen/qwen3.8-27b", "meta-llama/llama-4-scout-17b-16e-instruct"] if es_vision else ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]
    tok = os.environ.get("GROQ_API_KEY", "").split(",")[0].strip()
    if not tok or requests is None:
        return base
    try:
        r = requests.get("https://api.groq.com/openai/v1/models", headers={"Authorization": f"Bearer {tok}"}, timeout=6)
        if r.status_code == 200:
            activos = {str(m.get("id") or "") for m in r.json().get("data", []) if m.get("active", True)}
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
        pass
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
            out = []
            for m in r.json().get("data", []):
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
    texto = (texto or "").strip()
    try:
        data = json.loads(texto)
    except Exception:
        m = re.search(r"\{[\s\S]*\}", texto)
        if not m:
            return None
        try:
            data = json.loads(m.group())
        except Exception:
            return None
    return data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else None)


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


def analizar_documento_multimotor(contenido_bytes: bytes, mime_type: str, prompt_custom: str = "", inicio: float = 0.0, max_seg: int = 220) -> dict | None:
    gemini_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    groq_key = os.environ.get("GROQ_API_KEY", "").split(",")[0].strip()
    or_key = os.environ.get("OPENROUTER_API_KEY", "").split(",")[0].strip()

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

    if contents_gemini is not None:
        for mod in descubrir_modelos_gemini_gratis(rapido_primero=False):
            for idx_k, k in enumerate(gemini_keys):
                if (idx_k, mod) in _GEMINI_AGOTADOS or time.time() < _GEMINI_COOLDOWN.get((idx_k, mod), 0):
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
                    datos = _extraer_json(resp.text)
                    if isinstance(datos, dict):
                        return datos
                except Exception as e:
                    err = str(e)
                    if any(c in err for c in ("429", "RESOURCE_EXHAUSTED", "403", "404")):
                        _GEMINI_AGOTADOS.add((idx_k, mod))
                    elif any(c in err for c in ("503", "504", "UNAVAILABLE", "DEADLINE_EXCEEDED")):
                        _GEMINI_COOLDOWN[(idx_k, mod)] = time.time() + 35
                    elif "closed" in err.lower():
                        _obtener_cliente_gemini(k, forzar=True)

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

    if groq_key and "Groq" not in _PROVS_AGOTADOS:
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
                if r.status_code == 200:
                    datos = _extraer_json((r.json()["choices"][0]["message"].get("content") or ""))
                    if isinstance(datos, dict):
                        return datos
                elif r.status_code in (401, 402, 403):
                    _PROVS_AGOTADOS.add("Groq")
                    break
            except Exception:
                pass

    if or_key and "OpenRouter" not in _PROVS_AGOTADOS:
        for mod_o in descubrir_modelos_openrouter_gratis(es_vision=not bool(texto_ocr)):
            try:
                content = prompt_final if texto_ocr else ([{"type": "text", "text": prompt_final}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}] if b64 else None)
                if not content:
                    break
                r = cffi_requests.post("https://openrouter.ai/api/v1/chat/completions", headers={"Authorization": f"Bearer {or_key}", "Content-Type": "application/json"}, json={"model": mod_o, "temperature": 0.0, "max_tokens": 2500, "messages": [{"role": "user", "content": content}]}, timeout=28)
                if r.status_code == 200:
                    datos = _extraer_json((r.json()["choices"][0]["message"].get("content") or ""))
                    if isinstance(datos, dict):
                        return datos
                elif r.status_code in (401, 402, 403):
                    _PROVS_AGOTADOS.add("OpenRouter")
                    break
            except Exception:
                pass
    return None
