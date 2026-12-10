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
    import pymupdf
except Exception:
    pymupdf = None

MODELOS_GEMINI = ["gemini-3.8-flash", "gemini-4-hydrogen", "gemini-3.5-flash-lite"]
_GEMINI_AGOTADOS = set()
_CLIENTES_GEMINI = {}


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


def analizar_documento_multimotor(contenido_bytes: bytes, mime_type: str, prompt_custom: str = "", inicio: float = 0.0, max_seg: int = 220) -> dict | None:
    gemini_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    groq_key = os.environ.get("GROQ_API_KEY", "").strip()

    texto_ocr = _extraer_texto_pdf_si_existe(contenido_bytes, mime_type)
    prompt_final = prompt_custom
    if texto_ocr:
        prompt_final = f"{prompt_custom}\n\nTEXTO OCR EXTRAÍDO DEL PDF:\n\"\"\"\n{texto_ocr}\n\"\"\""

    part = types.Part.from_bytes(data=contenido_bytes, mime_type=mime_type)

    for mod in MODELOS_GEMINI:
        for idx_k, k in enumerate(gemini_keys):
            if (idx_k, mod) in _GEMINI_AGOTADOS:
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
                    contents=[part, prompt_final],
                    config=types.GenerateContentConfig(**cfg_kw),
                )
                datos = _extraer_json(resp.text)
                if isinstance(datos, dict):
                    return datos
            except Exception as e:
                err = str(e)
                if any(c in err for c in ("429", "RESOURCE_EXHAUSTED")):
                    _GEMINI_AGOTADOS.add((idx_k, mod))
                elif "closed" in err.lower():
                    _obtener_cliente_gemini(k, forzar=True)

    # Respaldo Groq: texto puro si hay OCR, o primera página en JPEG si es escaneado
    if groq_key:
        try:
            if texto_ocr:
                payload = {"model": "openai/gpt-oss-120b", "temperature": 0.0, "max_tokens": 2500, "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": prompt_final}]}
            else:
                img_b = contenido_bytes
                if mime_type == "application/pdf" and pymupdf is not None:
                    doc = pymupdf.open(stream=contenido_bytes, filetype="pdf")
                    img_b = doc[0].get_pixmap(dpi=180, alpha=False).tobytes("jpeg")
                    doc.close()
                im = Image.open(io.BytesIO(img_b)).convert("RGB")
                if max(im.size) > 2200:
                    im.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
                buf = io.BytesIO(); im.save(buf, format="JPEG", quality=88)
                b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
                payload = {"model": "qwen/qwen3.8-27b", "temperature": 0.0, "max_tokens": 2500, "reasoning_effort": "none", "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": [{"type": "text", "text": prompt_final}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}]}
            r = cffi_requests.post("https://api.groq.com/openai/v1/chat/completions", headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"}, json=payload, timeout=28)
            if r.status_code == 200:
                datos = _extraer_json((r.json()["choices"][0]["message"].get("content") or ""))
                if isinstance(datos, dict):
                    return datos
        except Exception:
            pass
    return None
