import os
import re
import io
import json
import time
import random
import base64
from PIL import Image
from curl_cffi import requests as cffi_requests
from google import genai
from google.genai import types

try:
    import pymupdf
except Exception:
    pymupdf = None


def _limpiar_cf_token(raw: str) -> str:
    s = (raw or "").strip()
    m = re.search(r"Bearer\s+([A-Za-z0-9_.\-=]+)", s)
    if m:
        tok = m.group(1).strip()
        return "" if ("{" in tok or "}" in tok) else tok
    return "" if ("\n" in s or "curl " in s or "{" in s) else s


def _limpiar_cf_account(raw: str) -> str:
    s = (raw or "").strip()
    m = re.search(r"/accounts/([a-f0-9]{32})", s) or re.search(r"\b([a-f0-9]{32})\b", s)
    return m.group(1) if m else ("" if ("\n" in s or " " in s) else s)


GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
CF_ACCOUNT_ID = _limpiar_cf_account(os.environ.get("CF_ACCOUNT_ID", "")) or "efd1615872b59df3c81add2512c09392"
CF_API_TOKEN = _limpiar_cf_token(os.environ.get("CF_API_TOKEN", ""))
MISTRAL_API_KEY = os.environ.get("MISTRAL_API_KEY", "").strip()
NVIDIA_API_KEY = os.environ.get("NVIDIA_API_KEY", "").strip()
SAMBANOVA_API_KEY = os.environ.get("SAMBANOVA_API_KEY", "").strip()
COHERE_API_KEY = os.environ.get("COHERE_API_KEY", "").strip()

MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
_GEMINI_AGOTADOS = set()
_PROVS_AGOTADOS = set()


def _extraer_json(texto: str):
    texto = (texto or "").strip()
    try:
        d = json.loads(texto)
    except Exception:
        m = re.search(r"\{[\s\S]*\}", texto)
        if not m:
            return None
        try:
            d = json.loads(m.group())
        except Exception:
            return None
    return d[0] if isinstance(d, list) and d else (d if isinstance(d, dict) else None)


def _optimizar_imagen_jpg(img_bytes: bytes, max_lado: int = 1800) -> bytes:
    try:
        im = Image.open(io.BytesIO(img_bytes)).convert("RGB")
        if max(im.size) > max_lado:
            im.thumbnail((max_lado, max_lado), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=82, optimize=True)
        return buf.getvalue()
    except Exception:
        return img_bytes


def _extraer_texto_y_jpgs_de_pdf(pdf_bytes: bytes, max_pags: int = 2) -> tuple[str, list[bytes]]:
    if pymupdf is None or not pdf_bytes:
        return "", []
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        texto = "\n".join((doc[i].get_text("text") or "").strip() for i in range(min(len(doc), 4))).strip()
        imgs = [doc[i].get_pixmap(dpi=155, alpha=False).tobytes("jpeg", jpg_quality=82) for i in range(min(len(doc), max_pags))]
        doc.close()
        return texto, imgs
    except Exception:
        return "", []


def _llamar_openai(prov: str, url: str, token: str, modelos: list[str], prompt: str, imgs: list[bytes], json_mode: bool = True, extra: dict = None):
    if not token or prov in _PROVS_AGOTADOS:
        return None
    for mod in modelos:
        try:
            content = [{"type": "text", "text": prompt}]
            for b in imgs[:2]:
                content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(b).decode("utf-8")}})
            payload = {"model": mod, "messages": [{"role": "user", "content": content}], "temperature": 0.05, "max_tokens": 1100}
            if extra:
                payload.update(extra)
            if json_mode and prov in ("Groq", "SambaNova", "Mistral"):
                payload["response_format"] = {"type": "json_object"}
            r = cffi_requests.post(url, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, json=payload, timeout=26)
            if r.status_code == 200:
                d = _extraer_json(r.json()["choices"][0]["message"].get("content") or "")
                if d:
                    return d
            else:
                print(f"   [{prov} {mod} HTTP {r.status_code}] {r.text[:110]}")
                if r.status_code in (401, 402, 403, 429):
                    _PROVS_AGOTADOS.add(prov)
                    break
        except Exception as e:
            print(f"   [{prov} {mod} ERR] {str(e)[:100]}")
    return None


def analizar_documento_multimotor(contenido_bytes: bytes, mime_type: str, prompt: str, inicio: float = 0.0, max_seg: int = 210):
    """1) Si el PDF tiene texto digital limpio, usa modo TEXTO (ahorra 95% de tokens). 2) Si no, Vision en 8 proveedores con cortafuegos."""
    es_pdf = (mime_type == "application/pdf") or contenido_bytes.startswith(b"%PDF")
    texto_pdf, imgs_pdf = _extraer_texto_y_jpgs_de_pdf(contenido_bytes) if es_pdf else ("", [])
    imgs_vis = imgs_pdf if es_pdf else [_optimizar_imagen_jpg(contenido_bytes)]

    # Modo ahorro masivo de tokens: si el PDF ya trae texto digital claro (>350 chars), analizamos por texto primero
    if len(texto_pdf) >= 350:
        prompt_txt = prompt + "\n\nTEXTO EXTRAÍDO DEL DOCUMENTO:\n" + texto_pdf[:9000]
        if GROQ_API_KEY:
            d = _llamar_openai("Groq", "https://api.groq.com/openai/v1/chat/completions", GROQ_API_KEY, ["openai/gpt-oss-120b"], prompt_txt, [])
            if d:
                return d
        if MISTRAL_API_KEY:
            d = _llamar_openai("Mistral", "https://api.mistral.ai/v1/chat/completions", MISTRAL_API_KEY, ["mistral-small-latest"], prompt_txt, [])
            if d:
                return d

    # Rotación aleatoria inicial de claves Gemini para que 3 bots simultáneos no quemen la clave 1 a la vez
    if GEMINI_KEYS and (not inicio or (time.time() - inicio) <= max_seg):
        indices = list(range(len(GEMINI_KEYS)))
        random.shuffle(indices)
        if es_pdf and len(contenido_bytes) > 4_500_000:
            part = types.Part.from_bytes(data=imgs_vis[0], mime_type="image/jpeg") if imgs_vis else None
        else:
            part = types.Part.from_bytes(data=contenido_bytes, mime_type=mime_type)

        if part is not None:
            for idx_k in indices:
                client = genai.Client(api_key=GEMINI_KEYS[idx_k], http_options=types.HttpOptions(timeout=22_000))
                for mod in MODELOS_GEMINI:
                    if (idx_k, mod) in _GEMINI_AGOTADOS:
                        continue
                    if inicio and (time.time() - inicio) > max_seg:
                        return None
                    try:
                        resp = client.models.generate_content(model=mod, contents=[part, prompt], config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.05))
                        d = _extraer_json(resp.text)
                        if d:
                            return d
                    except Exception as e:
                        err = str(e)
                        print(f"   [Gemini {mod} k{idx_k+1}] {err[:110]}")
                        if any(c in err for c in ("429", "RESOURCE_EXHAUSTED")):
                            _GEMINI_AGOTADOS.add((idx_k, mod))
                        elif any(c in err for c in ("403", "API_KEY_INVALID")):
                            for m_all in MODELOS_GEMINI:
                                _GEMINI_AGOTADOS.add((idx_k, m_all))

    if not imgs_vis:
        return None

    # Cascada de 7 respaldos Vision gratuitos (todos aceptan JPG convertido de PDF o imagen)
    cascada = []
    if GROQ_API_KEY:
        cascada.append(("Groq_VIS", "https://api.groq.com/openai/v1/chat/completions", GROQ_API_KEY, ["qwen/qwen3.8-27b"], {"reasoning_effort": "none"}))
    if SAMBANOVA_API_KEY:
        cascada.append(("SambaNova", "https://api.sambanova.ai/v1/chat/completions", SAMBANOVA_API_KEY, ["gemma-4-31B-it", "MiniMax-M3.1-Flash"], None))
    if MISTRAL_API_KEY:
        cascada.append(("Mistral", "https://api.mistral.ai/v1/chat/completions", MISTRAL_API_KEY, ["mistral-small-latest"], None))
    if NVIDIA_API_KEY:
        cascada.append(("NVIDIA", "https://integrate.api.nvidia.com/v1/chat/completions", NVIDIA_API_KEY, ["nvidia/nemotron-3.5-super-vl-120b-a12b"], None))
    if COHERE_API_KEY:
        cascada.append(("Cohere", "https://api.cohere.ai/compatibility/v1/chat/completions", COHERE_API_KEY, ["command-a-vision-07-2025"], None))
    if CF_ACCOUNT_ID and CF_API_TOKEN:
        cascada.append(("Cloudflare", f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/v1/chat/completions", CF_API_TOKEN, ["@cf/google/gemma-4-26b-a4b-it", "@cf/qwen/qwen3.8-27b"], None))
    if OPENROUTER_API_KEY:
        cascada.append(("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", OPENROUTER_API_KEY, ["google/gemma-4-31b-it:free", "nvidia/nemotron-3.5-super-vl:free", "openrouter/free"], None))

    for prov, url, tok, mods, ex in cascada:
        if inicio and (time.time() - inicio) > max_seg:
            break
        d = _llamar_openai(prov, url, tok, mods, prompt, imgs_vis, True, ex)
        if d:
            return d
    return None
