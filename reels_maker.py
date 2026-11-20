import os
import re
import io
import sys
import json
import math
import time
import wave
import random
import base64
import asyncio
import tempfile
import subprocess
import urllib.parse
from datetime import datetime
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import edge_tts
import pypdfium2 as pdfium
import requests
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google import genai
from google.genai import types

try:
    import onnxruntime as ort
except Exception:
    ort = None

try:
    from faster_whisper import WhisperModel
except Exception:
    WhisperModel = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)


def _limpiar_cf_token(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    m = re.search(r"Bearer\s+([A-Za-z0-9_.\-=]+)", s)
    if m:
        tok = m.group(1).strip()
        return "" if ("{" in tok or "}" in tok) else tok
    if "\n" in s or "curl " in s or "{" in s:
        return ""
    return s


def _limpiar_cf_account(raw: str) -> str:
    s = (raw or "").strip()
    m = re.search(r"/accounts/([a-f0-9]{32})", s)
    if m:
        return m.group(1)
    m2 = re.search(r"\b([a-f0-9]{32})\b", s)
    return m2.group(1) if m2 else ("" if ("\n" in s or " " in s) else s)


# --- 1. CONFIGURACIÓN ---
RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()

GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()

CF_ACCOUNT_ID = _limpiar_cf_account(os.environ.get("CF_ACCOUNT_ID", ""))
CF_API_TOKEN = _limpiar_cf_token(os.environ.get("CF_API_TOKEN", ""))
POLLINATIONS_API_KEY = os.environ.get("POLLINATIONS_API_KEY", "").strip()
HF_TOKEN = os.environ.get("HF_TOKEN", "").strip()

MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"]
MODELOS_GEMINI_TTS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
PESTANA_REELS = "Cola_Reels"
VOZ_NARRACION_RESPALDO = "es-ES-AlvaroNeural"

FONT_SERIF_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"
FONT_SERIF_ITALIC = "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf"
FONT_MONO = "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf"
FONT_FALLBACK = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"

DAV2_ONNX_URLS = [
    "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model_fp16.onnx",
    "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model_quantized.onnx",
]

WIKIMEDIA_HEADERS = {
    "User-Agent": "CorrelativasMurcianasBot/1.0 (https://instagram.com/lascorrelativasmurcianas)"
}

TORRE_CATEDRAL_MURCIA_FILES = [
    "File:Torre_Campanario_Catedral_de_Murcia.jpg",
    "File:Catedral_de_murcia-2.jpg",
    "File:Torre_Catedral_de_Murcia.JPG",
]

PASOS_EXACTOS_MURCIA = [
    (["cristo de la sangre", "preciosísima sangre", "preciosima sangre", "bussy", "sangre"],
     ["File:Cristo_de_la_Sangre,_Nicolás_de_Bussy.jpg", "File:CristoSangre.jpg", "File:Estantecolorao.jpg"]),
    (["samaritana"],
     ["File:LasamaritanaColoraos.jpg", "File:Estantecolorao.jpg"]),
    (["colorao", "colorados"],
     ["File:Estantecolorao.jpg", "File:Cristo_de_la_Sangre,_Nicolás_de_Bussy.jpg"]),
    (["oracion en el huerto", "oración en el huerto", "salzillo", "jesus", "jesús", "nazareno", "moraos"],
     ["File:Laoraciondelhuertomurcia.JPG", "File:Penitenteymayordomomorao.JPG"]),
    (["rescate"],
     ["File:Nuestropadrejesusdelrescate.JPG", "File:Penitenteymayordomomorao.JPG"]),
    (["salud"],
     ["File:DSCFsanjuandelasalud.JPG", "File:Estantecolorao.jpg"]),
    (["refugio", "silencio"],
     ["File:Penitentedelrefugio.JPG", "File:Estantecolorao.jpg"]),
    (["yacente"],
     ["File:Penitentesdelyacente.JPG", "File:Penitenteymayordomomorao.JPG"]),
    (["resucitado", "resurreccion", "resurrección"],
     ["File:Nuestroseñorjesucristoresucitadomurcia.JPG", "File:Estantecolorao.jpg"]),
    (["caridad"],
     ["File:Estantecolorao.jpg", "File:Penitenteymayordomomorao.JPG"]),
]

MARCHAS_LIBRES = [
    (
        "marcha_metal_procesional.ogg",
        "https://commons.wikimedia.org/wiki/Special:FilePath/Kevin_MacLeod_-_Funeral_March_for_Brass.ogg",
        0,
    ),
    (
        "marcha_banda_marine.ogg",
        "https://commons.wikimedia.org/wiki/Special:FilePath/Siegfrieds_funeral_march_and_finale.ogg",
        185,
    ),
]

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
sheets_svc = build("sheets", "v4", credentials=creds)


def cargar_fuente(path: str, size: int):
    for p in (path, FONT_FALLBACK):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def extraer_drive_id(valor: str) -> str:
    v = (valor or "").strip()
    if not v:
        return ""
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", v)
    if m:
        return m.group(1)
    m = re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", v)
    if m:
        return m.group(1)
    return v


def asegurar_pestana_reels():
    meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if PESTANA_REELS not in existentes:
        sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": PESTANA_REELS}}}]},
        ).execute()
        cabecera = [[
            "ID_Reel", "Modo", "Cofradia", "Periodico", "Fecha_Doc",
            "Drive_Folder_Id", "Caption", "Guion_JSON", "File_IDs_JSON",
            "Original_File_Id", "Logo_File_Id", "Escudo_File_Id",
            "Estado", "Reel_File_Id", "Reel_Url", "Fecha_Actualizacion"
        ]]
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{PESTANA_REELS}'!A1:P1",
            valueInputOption="USER_ENTERED",
            body={"values": cabecera},
        ).execute()


def actualizar_fila_reel(fila: int, estado: str, reel_id: str = "", reel_url: str = ""):
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID,
        range=f"'{PESTANA_REELS}'!M{fila}:P{fila}",
        valueInputOption="USER_ENTERED",
        body={"values": [[estado, reel_id, reel_url, ahora]]},
    ).execute()


def descargar_drive_por_id(file_id: str) -> bytes:
    file_id = extraer_drive_id(file_id)
    if not file_id:
        return b""
    s = cffi_requests.Session(impersonate="chrome")
    urls = [
        f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t",
        f"https://drive.google.com/uc?export=download&id={file_id}",
        f"https://lh3.googleusercontent.com/d/{file_id}=s2400",
    ]
    for url in urls:
        try:
            r = s.get(url, timeout=25)
            if r.status_code == 200 and len(r.content) > 300:
                ct = (r.headers.get("content-type") or "").lower()
                if "text/html" not in ct:
                    return r.content
                m = re.search(r'confirm=([0-9A-Za-z_]+)', r.text)
                if m:
                    r2 = s.get(f"https://drive.google.com/uc?export=download&confirm={m.group(1)}&id={file_id}", timeout=25)
                    if r2.status_code == 200 and len(r2.content) > 300:
                        ct2 = (r2.headers.get("content-type") or "").lower()
                        if "text/html" not in ct2:
                            return r2.content
        except Exception as e:
            print(f"   [Drive Download ERROR {file_id}] {e}")
    return b""


def bytes_a_imagen_pil(contenido: bytes) -> Image.Image:
    if contenido.startswith(b"%PDF"):
        pdf = pdfium.PdfDocument(contenido)
        page = pdf[0]
        pil_img = page.render(scale=2.5).to_pil()
        return pil_img.convert("RGB")
    return Image.open(io.BytesIO(contenido)).convert("RGBA")


def subir_video_a_drive(mp4_bytes: bytes, folder_id: str, filename: str) -> dict:
    if not DRIVE_UPLOAD_URL:
        raise RuntimeError("Falta DRIVE_UPLOAD_URL en GitHub Secrets.")

    if len(mp4_bytes) > 3_400_000:
        print(f"   -> Recomprimiendo vídeo ({len(mp4_bytes)//1024} KB) para subida segura...")
        p_in = None
        p_out = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf_in:
                tf_in.write(mp4_bytes)
                p_in = tf_in.name
            p_out = p_in + ".small.mp4"
            subprocess.run([
                "ffmpeg", "-y", "-i", p_in,
                "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
                "-crf", "28", "-maxrate", "460k", "-bufsize", "920k",
                "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", p_out
            ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with open(p_out, "rb") as f_s:
                mp4_bytes = f_s.read()
            print(f"   -> Tamaño optimizado: {len(mp4_bytes)//1024} KB")
        finally:
            if p_in and os.path.exists(p_in):
                os.remove(p_in)
            if p_out and os.path.exists(p_out):
                os.remove(p_out)

    b64 = base64.b64encode(mp4_bytes).decode("utf-8")
    payload = {
        "folderId": folder_id,
        "fileName": filename,
        "mimeType": "video/mp4",
        "fileBase64": b64,
    }
    r = requests.post(DRIVE_UPLOAD_URL, json=payload, allow_redirects=False, timeout=(15, 90))
    if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
        echo_url = r.headers["Location"]
        for intento in range(3):
            time.sleep(1.2 + intento * 1.0)
            r_echo = requests.get(echo_url, timeout=20)
            if r_echo.status_code == 200 and r_echo.text.strip().startswith("{"):
                data = r_echo.json()
                if data.get("error"):
                    raise RuntimeError("Error en Apps Script doPost: " + data["error"])
                return data
    elif r.status_code == 200 and r.text.strip().startswith("{"):
        data = r.json()
        if data.get("error"):
            raise RuntimeError("Error en Apps Script doPost: " + data["error"])
        return data

    time.sleep(2.0)
    r_find = requests.get(
        DRIVE_UPLOAD_URL,
        params={"buscarArchivo": filename, "folderId": folder_id},
        timeout=20,
    )
    if r_find.status_code == 200 and r_find.text.strip().startswith("{"):
        data_find = r_find.json()
        if data_find.get("id"):
            print(f"   -> Archivo recuperado en Drive: {data_find['id']}")
            return data_find

    raise RuntimeError(f"Error subiendo MP4 a Drive (HTTP {r.status_code}, {len(mp4_bytes)//1024} KB): {r.text[:250]}")


def obtener_audio_marcha(tmp_dir: str) -> tuple[str, int]:
    if os.path.isdir("musica"):
        locales = [os.path.join("musica", f) for f in os.listdir("musica") if f.lower().endswith((".mp3", ".ogg", ".wav", ".m4a"))]
        if locales:
            elegido = random.choice(locales)
            print(f"   -> Usando marcha local de musica/: {elegido}")
            return elegido, 0

    candidatas = list(MARCHAS_LIBRES)
    random.shuffle(candidatas)

    for nombre, url, start_sec in candidatas:
        dest = os.path.join(tmp_dir, nombre)
        for metodo in ("requests", "curl_cffi"):
            try:
                if metodo == "requests":
                    r = requests.get(url, headers=WIKIMEDIA_HEADERS, timeout=30, allow_redirects=True)
                else:
                    r = cffi_requests.get(url, headers=WIKIMEDIA_HEADERS, impersonate="chrome", timeout=30)
                if r.status_code == 200 and len(r.content) > 50_000:
                    with open(dest, "wb") as f:
                        f.write(r.content)
                    print(f"   -> Marcha libre de derechos descargada ({len(r.content)//1024} KB): {nombre}")
                    return dest, start_sec
            except Exception as e:
                print(f"   [Aviso descargando {nombre} con {metodo}] {e}")

    print("   [Aviso] No se pudo descargar marcha; el Reel se generará solo con locución.")
    return "", 0


def _llamar_ia_guion(prompt: str) -> str:
    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=20_000))
        for mod in MODELOS_GEMINI:
            try:
                resp = client.models.generate_content(model=mod, contents=prompt)
                if resp.text and len(resp.text.strip()) > 30:
                    return resp.text.strip()
            except Exception as e:
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    break

    if GROQ_API_KEY:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={"model": "openai/gpt-oss-120b", "messages": [{"role": "user", "content": prompt}], "temperature": 0.3, "max_tokens": 1100},
                timeout=20,
            )
            if r.status_code == 200:
                txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
                if len(txt) > 30:
                    return txt
        except Exception:
            pass
    return ""


def generar_guion_locucion(cofradia: str, periodico: str, fecha_doc: str, laminas: list, caption: str, palabras_objetivo: str = "80 y 94 palabras exactas (33 a 37 segundos)") -> str:
    resumen_laminas = []
    for idx, lam in enumerate(laminas, 1):
        tit = str(lam.get("titulo", "")).strip()
        cpo = str(lam.get("cuerpo", "")).strip()
        if tit or cpo:
            resumen_laminas.append(f"Lámina {idx}: {tit}. {cpo}")
    base_editorial = "\n".join(resumen_laminas)[:4200] or caption[:1800]

    prompt = (
        f"Eres el narrador documental de 'Las Correlativas Murcianas'. "
        f"Convierte fielmente el contenido elegido sobre {cofradia} ({periodico}, {fecha_doc}) "
        f"en un guion de locución solemne y rico en contenido para un Reel de Instagram de {palabras_objetivo}.\n"
        f"REGLAS ESTRICTAS:\n"
        f"- NO inventes ningún dato fuera del texto base.\n"
        f"- Terminología murciana obligatoria: estantes (nunca costaleros), cabo de andas/varas (nunca capataz), mayordomo, capuz, enagüilla, senojil, paso, trono.\n"
        f"- Incluye 2 o 3 datos históricos concretos del documento (fechas, nombres propios, cifras, acuerdos o anécdotas singulares).\n"
        f"- Escribe en castellano correcto CON TODAS SUS TILDES y signos ¿ ¡.\n"
        f"- Empieza con una frase gancho potente de máximo 12 palabras.\n"
        f"- Sin asteriscos, sin emojis, sin corchetes ni acotaciones; escribe SOLO el texto corrido que leerá el locutor.\n"
        f"- Termina invitando brevemente a guardar la publicación o comentar ARCHIVO en Las Correlativas Murcianas.\n\n"
        f"TEXTO BASE:\n{base_editorial}"
    )
    guion = _llamar_ia_guion(prompt)
    if guion:
        guion = re.sub(r"[*_#\[\]@]", "", guion)
        guion = re.sub(r"\s+", " ", guion).strip()
        return guion

    partes = [f"{str(l.get('titulo', '')).strip()}. {str(l.get('cuerpo', '')).strip()}" for l in laminas[:5]]
    return re.sub(r"\s+", " ", " ".join(partes))[:750]


def _formato_tiempo_srt(segundos: float) -> str:
    ms_total = max(0, int(round(segundos * 1000)))
    h = ms_total // 3600000
    m = (ms_total % 3600000) // 60000
    s = (ms_total % 60000) // 1000
    ms = ms_total % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _formato_tiempo_ass(segundos: float) -> str:
    cs_total = max(0, int(round(segundos * 100)))
    h = cs_total // 360000
    m = (cs_total % 360000) // 6000
    s = (cs_total % 6000) // 100
    cs = cs_total % 100
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def obtener_duracion_audio(path_audio: str) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", path_audio
    ]).decode().strip()
    return float(out)


def _guardar_bytes_audio_a_mp3(audio_bytes: bytes, path_mp3: str) -> str:
    """Convierte WAV o PCM crudo de Gemini TTS a WAV temporal + MP3 final para FFmpeg."""
    path_wav = path_mp3 + ".src.wav"
    if audio_bytes.startswith(b"RIFF"):
        with open(path_wav, "wb") as fw:
            fw.write(audio_bytes)
    else:
        with wave.open(path_wav, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(audio_bytes)

    subprocess.run([
        "ffmpeg", "-y", "-i", path_wav, "-ar", "48000", "-ac", "2", "-b:a", "128k", path_mp3
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return path_wav


def _sintetizar_gemini_tts(texto: str, path_mp3: str) -> tuple[bool, str]:
    """
    Genera locución humana realista adulta en castellano de España con Gemini 3.8 Flash TTS.
    Devuelve (exito, path_wav_temporal).
    """
    estilo_doc = (
        "Mature adult male Spanish documentary narrator from Spain (authentic European Castilian "
        "accent, never Latin American). Deep warm baritone voice, natural breathing, solemn, "
        "authoritative yet engaging historical storytelling, clear diction and unhurried cadence."
    )
    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options={"api_version": "v1beta", "timeout": 60_000})
        for mod in MODELOS_GEMINI_TTS:
            # Ruta 1: Interactions API con speech_metadata explícito
            try:
                inter = client.interactions.create(
                    model=mod,
                    input=[{
                        "type": "user_input",
                        "content": [{
                            "type": "text",
                            "text": texto,
                            "annotations": [{"type": "speech_metadata", "style": estilo_doc}],
                        }],
                    }],
                    response_format={"type": "audio"},
                    generation_config={"speech_config": [{"voice": "Charon"}]},
                )
                out_aud = getattr(inter, "output_audio", None)
                raw_data = getattr(out_aud, "data", None) if out_aud is not None else None
                if raw_data:
                    audio_bytes = base64.b64decode(raw_data) if isinstance(raw_data, str) else bytes(raw_data)
                    if len(audio_bytes) > 8000:
                        pw = _guardar_bytes_audio_a_mp3(audio_bytes, path_mp3)
                        print(f"   -> Locución humana realista generada con {mod} (Interactions/Charon es-ES)")
                        return True, pw
            except Exception as e1:
                msg1 = str(e1)
                if "429" in msg1 or "RESOURCE_EXHAUSTED" in msg1:
                    break

            # Ruta 2: generate_content con speech_config es-ES
            try:
                try:
                    sc = types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")
                        ),
                        language_code="es-ES",
                    )
                except Exception:
                    sc = types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")
                        )
                    )
                resp = client.models.generate_content(
                    model=mod,
                    contents=[{
                        "role": "user",
                        "parts": [{"text": texto, "speech_metadata": {"style": estilo_doc}}],
                    }],
                    config=types.GenerateContentConfig(response_modalities=["AUDIO"], speech_config=sc),
                )
                for cand in (getattr(resp, "candidates", None) or []):
                    for part in (getattr(getattr(cand, "content", None), "parts", None) or []):
                        inl = getattr(part, "inline_data", None)
                        if inl and getattr(inl, "data", None):
                            pw = _guardar_bytes_audio_a_mp3(bytes(inl.data), path_mp3)
                            print(f"   -> Locución humana realista generada con {mod} (GenerateContent/Charon es-ES)")
                            return True, pw
            except Exception as e2:
                # Ruta 3: generate_content sin speech_metadata por compatibilidad SDK
                try:
                    resp2 = client.models.generate_content(
                        model=mod,
                        contents=texto,
                        config=types.GenerateContentConfig(
                            response_modalities=["AUDIO"],
                            speech_config=types.SpeechConfig(
                                voice_config=types.VoiceConfig(
                                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")
                                )
                            ),
                        ),
                    )
                    for cand in (getattr(resp2, "candidates", None) or []):
                        for part in (getattr(getattr(cand, "content", None), "parts", None) or []):
                            inl = getattr(part, "inline_data", None)
                            if inl and getattr(inl, "data", None):
                                pw = _guardar_bytes_audio_a_mp3(bytes(inl.data), path_mp3)
                                print(f"   -> Locución humana realista generada con {mod} (Charon)")
                                return True, pw
                except Exception as e3:
                    print(f"   [Aviso Gemini TTS {mod}] {str(e3)[:140]}")
                    if "429" in str(e3) or "RESOURCE_EXHAUSTED" in str(e3):
                        break
    return False, ""


def _extraer_timestamps_whisper(path_audio: str, texto_guia: str) -> list:
    if WhisperModel is None or not os.path.exists(path_audio):
        return []
    try:
        model = WhisperModel("base", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(
            path_audio,
            language="es",
            word_timestamps=True,
            initial_prompt=texto_guia[:350],
        )
        eventos = []
        for seg in segments:
            for w in (getattr(seg, "words", None) or []):
                wt = (w.word or "").strip()
                if wt:
                    eventos.append((float(w.start), max(float(w.end), float(w.start) + 0.12), wt))
        if len(eventos) >= 4:
            print(f"   -> Subtítulos sincronizados con Whisper ({len(eventos)} palabras)")
            return eventos
    except Exception as e:
        print(f"   [Aviso alineación Whisper] {e}")
    return []


async def _sintetizar_edge_tts(texto: str, path_mp3: str):
    communicate = edge_tts.Communicate(texto, VOZ_NARRACION_RESPALDO, rate="-5%", pitch="-10Hz", boundary="WordBoundary")
    eventos_palabras = []
    with open(path_mp3, "wb") as f_out:
        async for chunk in communicate.stream():
            tipo = chunk.get("type")
            if tipo == "audio":
                f_out.write(chunk["data"])
            elif tipo in ("WordBoundary", "SentenceBoundary"):
                offset_s = chunk.get("offset", 0) / 10_000_000.0
                dur_s = chunk.get("duration", 0) / 10_000_000.0
                txt = (chunk.get("text") or "").strip()
                if txt:
                    eventos_palabras.append((offset_s, offset_s + max(dur_s, 0.15), txt))
    return eventos_palabras


def generar_audio_y_srt(texto: str, path_mp3: str, path_srt: str, path_ass: str = "") -> float:
    ok_gemini, path_wav_tmp = _sintetizar_gemini_tts(texto, path_mp3)
    if ok_gemini:
        eventos = _extraer_timestamps_whisper(path_wav_tmp or path_mp3, texto)
        if path_wav_tmp and os.path.exists(path_wav_tmp):
            try:
                os.remove(path_wav_tmp)
            except Exception:
                pass
    else:
        print("   -> Respaldo TTS: usando Edge-TTS AlvaroNeural (tono adulto pausado)...")
        eventos = asyncio.run(_sintetizar_edge_tts(texto, path_mp3))

    duracion = obtener_duracion_audio(path_mp3)

    bloques = []
    if len(eventos) >= 4:
        grupo = []
        for ev in eventos:
            grupo.append(ev)
            if len(grupo) >= 5 or ev[2].endswith((".", ",", ";", ":", "!", "?")):
                t_ini = grupo[0][0] + 0.25
                t_fin = max(grupo[-1][1] + 0.25, t_ini + 0.45)
                linea = " ".join(g[2] for g in grupo)
                bloques.append((t_ini, t_fin, linea))
                grupo = []
        if grupo:
            bloques.append((grupo[0][0] + 0.25, max(grupo[-1][1] + 0.25, duracion + 0.25), " ".join(g[2] for g in grupo)))
    else:
        palabras = texto.split()
        grupos = [" ".join(palabras[i:i + 6]) for i in range(0, len(palabras), 6)]
        total_chars = max(1, sum(len(g) for g in grupos))
        cursor = 0.25
        for g in grupos:
            dur_g = max(0.8, duracion * (len(g) / total_chars))
            bloques.append((cursor, cursor + dur_g, g))
            cursor += dur_g

    with open(path_srt, "w", encoding="utf-8") as f_srt:
        for i, (ini, fin, txt) in enumerate(bloques, 1):
            f_srt.write(f"{i}\n{_formato_tiempo_srt(ini)} --> {_formato_tiempo_srt(fin)}\n{txt}\n\n")

    if path_ass:
        ass_header = (
            "[Script Info]\n"
            "ScriptType: v4.00+\n"
            "PlayResX: 1080\n"
            "PlayResY: 1920\n"
            "WrapStyle: 0\n\n"
            "[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Liberation Serif,44,&H00F5F0E6,&H000000FF,&H00140E0C,&HBB140E0C,1,0,0,0,100,100,0,0,4,14,0,2,70,70,65,1\n\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        )
        with open(path_ass, "w", encoding="utf-8") as f_ass:
            f_ass.write(ass_header)
            for ini, fin, txt in bloques:
                txt_clean = txt.replace("\n", " ").replace("{", "(").replace("}", ")")
                f_ass.write(f"Dialogue: 0,{_formato_tiempo_ass(ini)},{_formato_tiempo_ass(fin)},Default,,0,0,0,,{txt_clean}\n")

    return duracion


def _pegar_imagen_proporcional(canvas: Image.Image, img: Image.Image, box_x: int, box_y: int, box_w: int, box_h: int):
    if img is None:
        return
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    ratio = img.width / img.height
    w = box_w
    h = int(w / ratio)
    if h > box_h:
        h = box_h
        w = int(h * ratio)
    resized = img.resize((max(1, w), max(1, h)), Image.Resampling.LANCZOS)
    dx = box_x + (box_w - w) // 2
    dy = box_y + (box_h - h) // 2
    canvas.paste(resized, (dx, dy), resized)


def _dibujar_cabecera_vertical(draw: ImageDraw.ImageDraw, cofradia: str, periodico: str, fecha_doc: str):
    f_kicker = cargar_fuente(FONT_SERIF_BOLD, 24)
    f_tit = cargar_fuente(FONT_SERIF_BOLD, 34)
    f_sub = cargar_fuente(FONT_SERIF_ITALIC, 24)

    draw.text((88, 92), "LAS CORRELATIVAS MURCIANAS  •  REEL DE ARCHIVO", fill="#5A4A42", font=f_kicker)
    draw.line([(88, 132), (835, 132)], fill="#8C7369", width=2)
    titulo = (cofradia or "SEMANA SANTA DE MURCIA").upper()[:36]
    draw.text((88, 152), titulo, fill="#6A1B1A", font=f_tit)
    sub = f"{periodico} ({fecha_doc})".strip(" ()")
    if sub:
        draw.text((88, 200), sub[:52], fill="#3B322E", font=f_sub)


def _construir_filtro_audio_mezcla(idx_voz: int, idx_marcha: int | None, dur_total: float) -> str:
    if idx_marcha is not None:
        fade_out_st = max(0.5, dur_total - 1.6)
        return (
            f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=1.25[voz];"
            f"[{idx_marcha}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,"
            f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_out_st:.2f}:d=1.6,volume=0.20[mar];"
            f"[voz][mar]amix=inputs=2:duration=longest:dropout_transition=0,volume=2.0[aout]"
        )
    return (
        f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS[aout]"
    )


def construir_clip_mixto_1x1(tmp_dir: str, lam_img: Image.Image, es_portada: bool, audio_path: str, audio_start: int, out_mp4: str):
    dur = 5.0 if es_portada else 6.5
    frames = int(round(dur * 30))

    png_path = os.path.join(tmp_dir, f"mix_src_{'1' if es_portada else 'fin'}.png")
    lam_img.convert("RGB").resize((1080, 1080), Image.Resampling.LANCZOS).save(png_path, quality=95)

    if es_portada:
        zp = f"z='1.0+0.16*(on/{frames})':x='(iw-iw/zoom)*0.45':y='(ih-ih/zoom)*0.22'"
    else:
        zp = f"z='1.0+0.24*(on/{frames})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.48'"

    vf = f"scale=2160:2160,zoompan={zp}:d={frames}:s=1080x1080:fps=30,format=yuv420p"

    if audio_path:
        af = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,"
            f"afade=t=in:st=0:d=0.6,afade=t=out:st={dur-1.0:.2f}:d=1.0,volume=0.65[aout]"
        )
        subprocess.run([
            "ffmpeg", "-y", "-loop", "1", "-i", png_path, "-ss", str(audio_start), "-i", audio_path,
            "-filter_complex", f"[0:v]{vf}[vout];{af}",
            "-map", "[vout]", "-map", "[aout]",
            "-t", f"{dur:.2f}", "-r", "30", "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
            "-c:v", "libx264", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
            "-crf", "24", "-maxrate", "1200k", "-bufsize", "2400k",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "96k",
            "-movflags", "+faststart", out_mp4
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.run([
            "ffmpeg", "-y", "-loop", "1", "-i", png_path, "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
            "-vf", vf, "-t", f"{dur:.2f}", "-r", "30", "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
            "-c:v", "libx264", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
            "-crf", "24", "-maxrate", "1200k", "-bufsize", "2400k",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "96k",
            "-movflags", "+faststart", out_mp4
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def construir_reel_carrusel(
    tmp_dir: str,
    lamina_imgs: list,
    logo_img,
    escudo_img,
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    path_mp3: str,
    path_srt: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
):
    n = len(lamina_imgs)
    dur_total = min(39.2, max(dur_audio + 0.9, 16.0))
    trans_dur = 0.40 if n > 1 else 0.0
    dur_clip = max(2.2, (dur_total + (n - 1) * trans_dur) / n)
    frames_clip = int(round(dur_clip * 30))

    clips = []
    for idx, lam in enumerate(lamina_imgs):
        overlay = Image.new("RGBA", (1080, 1920), "#F4EFE6")
        draw = ImageDraw.Draw(overlay)
        draw.rectangle([(40, 40), (1040, 1880)], outline="#6E2625", width=4)

        _dibujar_cabecera_vertical(draw, cofradia, periodico, fecha_doc)
        _pegar_imagen_proporcional(overlay, logo_img, 868, 70, 126, 126)
        _pegar_imagen_proporcional(overlay, escudo_img, 82, 1756, 86, 86)

        draw.rectangle([(50, 278), (1030, 1258)], fill=(0, 0, 0, 0), outline="#6E2625", width=4)

        bar_x1, bar_y1, bar_x2, bar_y2 = 110, 1296, 970, 1308
        draw.rectangle([(bar_x1, bar_y1), (bar_x2, bar_y2)], fill="#DED4C3")
        progreso_w = int((bar_x2 - bar_x1) * ((idx + 1) / n))
        draw.rectangle([(bar_x1, bar_y1), (bar_x1 + progreso_w, bar_y2)], fill="#6E2625")

        f_ind = cargar_fuente(FONT_SERIF_BOLD, 20)
        draw.text((540, 1336), f"LÁMINA {idx + 1} DE {n}  •  @lascorrelativasmurcianas", fill="#5A4A42", font=f_ind, anchor="mm")

        overlay_path = os.path.join(tmp_dir, f"ov_{idx:02d}.png")
        overlay.save(overlay_path)

        slide_path = os.path.join(tmp_dir, f"lam_{idx:02d}.png")
        lam.convert("RGB").save(slide_path, quality=95)

        if idx == 0:
            zp = f"z='1.0+0.20*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.22'"
        elif idx == n - 1:
            zp = f"z='1.0+0.28*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.48'"
        elif idx % 2 == 1:
            zp = f"z='1.15':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*(0.14+0.68*(on/{frames_clip}))'"
        else:
            zp = f"z='1.18-0.14*(on/{frames_clip})':x='(iw-iw/zoom)*(0.25+0.50*(on/{frames_clip}))':y='(ih-ih/zoom)*0.42'"

        clip_path = os.path.join(tmp_dir, f"clip_{idx:02d}.mp4")
        vf_clip = (
            f"[0:v]scale=2160:2160,zoompan={zp}:d={frames_clip}:s=980x980:fps=30,vignette=PI/7[slide];"
            f"color=c=#F4EFE6:s=1080x1920:d={dur_clip:.3f}:r=30[base];"
            f"[base][slide]overlay=50:278[with_slide];"
            f"[with_slide][1:v]overlay=0:0,format=yuv420p[v]"
        )

        subprocess.run([
            "ffmpeg", "-y", "-loop", "1", "-i", slide_path, "-i", overlay_path,
            "-filter_complex", vf_clip, "-map", "[v]",
            "-t", f"{dur_clip:.3f}", "-r", "30",
            "-c:v", "libx264", "-preset", "fast", "-crf", "23", clip_path
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        clips.append(clip_path)

    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F5F0E6,BackColour=&HAA1D1D1D,BorderStyle=4,Outline=0,Shadow=0,MarginV=125,Alignment=2"

    inputs_cmd = []
    for c in clips:
        inputs_cmd.extend(["-i", c])
    inputs_cmd.extend(["-i", path_mp3])
    idx_voz = len(clips)
    idx_marcha = None
    if audio_marcha:
        inputs_cmd.extend(["-ss", str(marcha_start), "-i", audio_marcha])
        idx_marcha = len(clips) + 1

    if len(clips) == 1:
        filter_v = f"[0:v]subtitles='{srt_esc}':force_style='{estilo}'[vout]"
    else:
        transiciones = ["slideleft", "dissolve", "slideright", "smoothup"]
        partes = [f"[{i}:v]settb=AVTB[s{i}]" for i in range(len(clips))]
        prev = "s0"
        for k in range(len(clips) - 1):
            offset = max(0.2, (k + 1) * dur_clip - (k + 1) * trans_dur)
            tr = transiciones[k % len(transiciones)]
            out_lbl = f"xf{k}"
            partes.append(f"[{prev}][s{k + 1}]xfade=transition={tr}:duration={trans_dur:.2f}:offset={offset:.3f}[{out_lbl}]")
            prev = out_lbl
        partes.append(f"[{prev}]subtitles='{srt_esc}':force_style='{estilo}'[vout]")
        filter_v = ";".join(partes)

    filter_a = _construir_filtro_audio_mezcla(idx_voz, idx_marcha, dur_total)

    subprocess.run(
        ["ffmpeg", "-y"] + inputs_cmd + [
            "-filter_complex", f"{filter_v};{filter_a}",
            "-map", "[vout]", "-map", "[aout]",
            "-t", f"{dur_total:.2f}", "-r", "30", "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
            "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
            "-crf", "26", "-maxrate", "520k", "-bufsize", "1040k",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "64k",
            "-movflags", "+faststart", out_mp4
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


def construir_reel_periodico(
    tmp_dir: str,
    orig_img: Image.Image,
    logo_img,
    escudo_img,
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    path_mp3: str,
    path_srt: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
):
    dur_total = min(39.2, max(dur_audio + 0.9, 16.0))
    total_frames = int(round(dur_total * 30))

    overlay = Image.new("RGBA", (1080, 1920), "#F4EFE6")
    draw = ImageDraw.Draw(overlay)
    draw.rectangle([(42, 42), (1038, 1878)], outline="#6E2625", width=4)

    _dibujar_cabecera_vertical(draw, cofradia, periodico, fecha_doc)
    _pegar_imagen_proporcional(overlay, logo_img, 868, 70, 126, 126)
    _pegar_imagen_proporcional(overlay, escudo_img, 82, 1756, 86, 86)

    draw.rectangle([(70, 285), (1010, 1385)], fill=(0, 0, 0, 0), outline="#6E2625", width=4)
    f_pie = cargar_fuente(FONT_SERIF_BOLD, 22)
    draw.text((540, 1810), "DOCUMENTO HISTÓRICO ORIGINAL  •  LAS CORRELATIVAS MURCIANAS", fill="#5A4A42", font=f_pie, anchor="mm")

    overlay_path = os.path.join(tmp_dir, "overlay.png")
    overlay.save(overlay_path)

    paper_bg = Image.new("RGB", (1880, 2200), "#EAE4D8")
    orig_rgb = orig_img.convert("RGB")
    ratio = orig_rgb.width / orig_rgb.height
    pw = 1820
    ph = int(pw / ratio)
    if ph > 2140:
        ph = 2140
        pw = int(ph * ratio)
    orig_res = orig_rgb.resize((pw, ph), Image.Resampling.LANCZOS)
    paper_bg.paste(orig_res, ((1880 - pw) // 2, (2200 - ph) // 2))

    orig_path = os.path.join(tmp_dir, "periodico_hd.png")
    paper_bg.save(orig_path, quality=95)

    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F5F0E6,BackColour=&HAA1D1D1D,BorderStyle=4,Outline=0,Shadow=0,MarginV=125,Alignment=2"

    vf_complex = (
        f"[0:v]scale=2820:3300,"
        f"zoompan=z='1.0+0.65*(on/{total_frames})':"
        f"x='(iw-iw/zoom)*(0.5+0.12*sin(on/90))':"
        f"y='(ih-ih/zoom)*(0.12+0.65*(on/{total_frames}))':"
        f"d={total_frames}:s=940x1100:fps=30[paper];"
        f"color=c=#F4EFE6:s=1080x1920:d={dur_total:.2f}:r=30[base];"
        f"[base][paper]overlay=70:285[with_paper];"
        f"[with_paper][1:v]overlay=0:0,subtitles='{srt_esc}':force_style='{estilo}'[vout]"
    )

    inputs = ["-loop", "1", "-i", orig_path, "-i", overlay_path, "-i", path_mp3]
    idx_marcha = None
    if audio_marcha:
        inputs.extend(["-ss", str(marcha_start), "-i", audio_marcha])
        idx_marcha = 3

    af_complex = _construir_filtro_audio_mezcla(2, idx_marcha, dur_total)

    subprocess.run(
        ["ffmpeg", "-y"] + inputs + [
            "-filter_complex", f"{vf_complex};{af_complex}",
            "-map", "[vout]", "-map", "[aout]",
            "-t", f"{dur_total:.2f}", "-r", "30", "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
            "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
            "-crf", "26", "-maxrate", "520k", "-bufsize", "1040k",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "64k",
            "-movflags", "+faststart", out_mp4
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


# ==============================================================================
# 4º MODO: CRÓNICA EN PAPIRO + ESTUDIO FOTORREALISTA + MANOS REALES + CATEDRAL
# ==============================================================================
_DAV2_SESSION = None


def _obtener_sesion_depth_anything():
    global _DAV2_SESSION
    if _DAV2_SESSION is not None:
        return _DAV2_SESSION
    if ort is None:
        return None
    cache_path = os.path.join(tempfile.gettempdir(), "dav2_small_fp16.onnx")
    if not os.path.exists(cache_path) or os.path.getsize(cache_path) < 1_000_000:
        for url in DAV2_ONNX_URLS:
            try:
                print("   -> Descargando Depth Anything V2 Small ONNX...")
                r = requests.get(url, timeout=90, allow_redirects=True)
                if r.status_code == 200 and len(r.content) > 5_000_000:
                    with open(cache_path, "wb") as f_m:
                        f_m.write(r.content)
                    break
            except Exception as e:
                print(f"   [Aviso descarga DAV2] {e}")
    if not os.path.exists(cache_path) or os.path.getsize(cache_path) < 1_000_000:
        return None
    try:
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, os.cpu_count() or 2)
        _DAV2_SESSION = ort.InferenceSession(cache_path, sess_options=opts, providers=["CPUExecutionProvider"])
        return _DAV2_SESSION
    except Exception as e:
        print(f"   [Aviso inicializando ONNX Runtime] {e}")
        return None


def estimar_profundidad_25d(img_rgb: np.ndarray) -> np.ndarray:
    h, w = img_rgb.shape[:2]
    sess = _obtener_sesion_depth_anything()
    if sess is not None:
        try:
            in_name = sess.get_inputs()[0].name
            th = max(140, (min(364, h) // 14) * 14)
            tw = max(140, (int(round(th * (w / max(1, h)))) // 14) * 14)
            tw = min(518, max(140, tw))
            resized = cv2.resize(img_rgb, (tw, th), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255.0
            mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
            std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
            norm = (resized - mean) / std
            inp = np.transpose(norm, (2, 0, 1))[None, ...].astype(np.float32)
            depth = sess.run(None, {in_name: inp})[0][0]
            d_min, d_max = float(depth.min()), float(depth.max())
            d_norm = (depth - d_min) / max(1e-6, d_max - d_min)
            d_full = cv2.resize(d_norm.astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
            return cv2.GaussianBlur(d_full, (31, 31), 0)
        except Exception as e:
            print(f"   [Aviso inferencia DAV2] {e}")

    grad = np.linspace(0.15, 0.95, h, dtype=np.float32)[:, None]
    return np.repeat(grad, w, axis=1)


class Escena25D:
    def __init__(self, img_rgb: np.ndarray, depth: np.ndarray, out_w: int, out_h: int):
        self.img = img_rgb
        self.h, self.w = img_rgb.shape[:2]
        self.out_w = out_w
        self.out_h = out_h
        xs = np.linspace(0, self.w - 1, out_w, dtype=np.float32)
        ys = np.linspace(0, self.h - 1, out_h, dtype=np.float32)
        self.gx, self.gy = np.meshgrid(xs, ys)
        d_res = cv2.resize(depth, (out_w, out_h), interpolation=cv2.INTER_LINEAR)
        self.d_weight = (0.20 + 0.80 * d_res).astype(np.float32)
        self.cx = np.float32(self.w * 0.5)
        self.cy = np.float32(self.h * 0.5)

    def frame(self, prog: float, amp_x: float = 20.0, amp_y: float = 12.0, zoom_extra: float = 0.08) -> np.ndarray:
        zoom = np.float32(1.05 + zoom_extra * prog)
        sx = np.float32(amp_x * math.sin(prog * math.pi * 1.5))
        sy = np.float32(amp_y * math.cos(prog * math.pi * 1.1))
        map_x = self.cx + (self.gx - self.cx) / zoom - sx * self.d_weight
        map_y = self.cy + (self.gy - self.cy) / zoom - sy * self.d_weight
        return cv2.remap(self.img, map_x, map_y, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)


def _descargar_archivo_wikimedia(titulo_archivo: str) -> dict | None:
    try:
        r = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "titles": titulo_archivo,
                "prop": "imageinfo",
                "iiprop": "url|extmetadata",
                "iiurlwidth": 1024,
                "format": "json",
            },
            headers=WIKIMEDIA_HEADERS,
            timeout=20,
        )
        if r.status_code != 200:
            return None
        pages = (r.json().get("query") or {}).get("pages") or {}
        for _, p in pages.items():
            ii = (p.get("imageinfo") or [{}])[0]
            img_url = ii.get("thumburl") or ii.get("url")
            if not img_url:
                continue
            r_img = requests.get(img_url, headers=WIKIMEDIA_HEADERS, timeout=25)
            if r_img.status_code == 200 and len(r_img.content) > 5000:
                pil_ref = Image.open(io.BytesIO(r_img.content)).convert("RGB")
                desc_meta = (((ii.get("extmetadata") or {}).get("ImageDescription") or {}).get("value") or "")
                desc_clean = re.sub(r"<[^>]+>", " ", desc_meta).strip()[:280]
                return {"titulo": titulo_archivo, "url": img_url, "pil": pil_ref, "desc": desc_clean}
    except Exception as e:
        print(f"   [Aviso descargando ref Wikimedia {titulo_archivo}] {e}")
    return None


def descargar_torre_catedral_murcia() -> Image.Image | None:
    for tit in TORRE_CATEDRAL_MURCIA_FILES:
        item = _descargar_archivo_wikimedia(tit)
        if item and item.get("pil") is not None:
            print(f"   -> Torre REAL de la Catedral de Murcia descargada: {tit}")
            return item["pil"]
    return None


def buscar_referencias_reales_murcia(cofradia: str, texto_locucion: str) -> list:
    txt_norm = (cofradia + " " + texto_locucion).lower()
    candidatos_titulos = []

    for keywords, files in PASOS_EXACTOS_MURCIA:
        if any(kw in txt_norm for kw in keywords):
            candidatos_titulos.extend(files)

    try:
        q_busq = f"filetype:bitmap {cofradia} Murcia"
        r = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrnamespace": 6,
                "gsrsearch": q_busq,
                "gsrlimit": 5,
                "prop": "imageinfo",
                "iiprop": "url|extmetadata",
                "iiurlwidth": 1024,
                "format": "json",
            },
            headers=WIKIMEDIA_HEADERS,
            timeout=20,
        )
        if r.status_code == 200:
            pages = (r.json().get("query") or {}).get("pages") or {}
            for _, p in pages.items():
                t = p.get("title", "")
                t_low = t.lower()
                if "samaritana" in t_low and "samaritana" not in txt_norm:
                    continue
                if "cartagena" in t_low and "cartagena" not in txt_norm:
                    continue
                if t and any(t_low.endswith(ext) for ext in (".jpg", ".jpeg", ".png")):
                    candidatos_titulos.append(t)
    except Exception as e:
        print(f"   [Aviso búsqueda Commons] {e}")

    candidatos_titulos.extend(["File:Estantecolorao.jpg", "File:Penitenteymayordomomorao.JPG"])

    vistos = set()
    refs = []
    for tit in candidatos_titulos:
        if tit in vistos:
            continue
        vistos.add(tit)
        item = _descargar_archivo_wikimedia(tit)
        if item:
            refs.append(item)
            print(f"   -> Referencia real encontrada en Wikimedia: {tit}")
        if len(refs) >= 3:
            break
    return refs


def verificar_rigor_visual_ia(pil_img: Image.Image, contexto: str) -> bool:
    if not GEMINI_KEYS and not GROQ_API_KEY:
        return True

    buf = io.BytesIO()
    pil_img.convert("RGB").resize((512, 512), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=82)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

    prompt = (
        f"Eres un historiador estricto de la Semana Santa de Murcia capital. Inspecciona este grabado.\n"
        f"Tema EXACTO exigido: {contexto[:250]}.\n"
        f"RECHÁZALO (valido: false) SI DETECTAS:\n"
        f"1) Un paso o escena que NO corresponde al tema pedido (ej. si pide Cristo de la Sangre y muestra otra escena).\n"
        f"2) Objetos absurdos, depósitos metálicos, tanques, bidones o cajas industriales.\n"
        f"3) Costaleros ocultos bajo faldones largos o indumentaria no murciana (en Murcia los estantes llevan túnica corta a la rodilla con enagüilla, medias y esparteñas, con varas exteriores al hombro).\n"
        f"4) Texto moderno o deformado.\n"
        f"Responde SOLO JSON válido: {{\"valido\": true/false, \"motivo\": \"breve\"}}"
    )

    for k in GEMINI_KEYS[:1]:
        try:
            r = requests.post(
                "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent",
                headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                json={
                    "contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 150},
                },
                timeout=18,
            )
            if r.status_code == 200:
                res = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                ok = bool(res.get("valido", True))
                if not ok:
                    print(f"   [Auditor Visual RECHAZÓ imagen IA] {res.get('motivo', '')}")
                return ok
        except Exception:
            pass

    if GROQ_API_KEY:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={
                    "model": "qwen/qwen3.8-27b",
                    "temperature": 0.0,
                    "max_tokens": 150,
                    "reasoning_effort": "none",
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    ]}],
                },
                timeout=18,
            )
            if r.status_code == 200:
                res = json.loads(r.json()["choices"][0]["message"]["content"])
                ok = bool(res.get("valido", True))
                if not ok:
                    print(f"   [Auditor Visual Groq RECHAZÓ imagen IA] {res.get('motivo', '')}")
                return ok
        except Exception:
            pass
    return True


def generar_storyboard_huerta(cofradia: str, periodico: str, fecha_doc: str, texto_locucion: str, laminas: list, refs: list) -> dict:
    resumen = "\n".join(f"- {str(l.get('titulo','')).strip()}: {str(l.get('cuerpo','')).strip()}" for l in laminas[:5])[:2400]
    notas_ref = "\n".join(f"- {r['titulo']}: {r['desc']}" for r in refs if r.get("desc"))[:600]

    prompt = (
        f"Eres el Director de Arte Historiador de 'Las Correlativas Murcianas' (@lascorrelativasmurcianas).\n"
        f"Cofradía/Tema: {cofradia} ({periodico}, {fecha_doc}).\n"
        f"Locución: {texto_locucion}\n"
        f"Hechos reales:\n{resumen}\n"
        f"Fotos reales encontradas:\n{notas_ref}\n\n"
        f"Genera JSON con EXACTAMENTE 3 escenas de grabado sobre papiro fieles al tema EXACTO (no mezclar con otros pasos):\n"
        f"Cada objeto en 'dibujos' tendrá:\n"
        f"- 'titulo_breve': titular solemne en español (máx 5 palabras).\n"
        f"- 'usa_ref_cofrade': boolean (true si muestra la imagen titular/estantes de esa cofradía usando la foto real de Wikimedia; false si es escena simbólica de prensa/archivo/ciudad de Murcia).\n"
        f"- 'prompt_en': prompt en INGLÉS (55-70 palabras) para grabado sobre papiro antiguo crema #EDE1C8, tinta sepia oscura y granate #6E2625, estilo plumilla siglo XIX, sin texto.\n"
        f"DEVUELVE SOLO JSON VÁLIDO: {{\"dibujos\": [...]}}"
    )
    raw = _llamar_ia_guion(prompt)
    if raw:
        try:
            limpio = raw.replace("```json", "").replace("```", "").strip()
            p, u = limpio.find("{"), limpio.rfind("}")
            if p != -1 and u > p:
                data = json.loads(limpio[p:u + 1])
                if isinstance(data.get("dibujos"), list) and len(data["dibujos"]) >= 2:
                    return data
        except Exception as e:
            print(f"   [Aviso parseando storyboard] {e}")

    return {
        "dibujos": [
            {
                "titulo_breve": f"Crónica en {periodico or 'Murcia'}",
                "usa_ref_cofrade": False,
                "prompt_en": "19th-century Spanish copperplate ink engraving and sepia-maroon wash isolated on aged cream papyrus #EDE1C8, antique cast-iron printing press, brass inkwell and historic parchment sheets, fine crosshatching, generous margins, no text"
            },
            {
                "titulo_breve": f"{cofradia[:28]}",
                "usa_ref_cofrade": True,
                "prompt_en": f"Restyle this exact reference photograph of {cofradia} into a 19th-century Spanish copperplate ink engraving with sepia and deep maroon #6E2625 wash on aged cream papyrus #EDE1C8 background, preserving exact silhouette, sacred sculpture and traditional Murcian vestments, no text"
            },
            {
                "titulo_breve": f"Tradición de {fecha_doc or 'Murcia'}",
                "usa_ref_cofrade": True,
                "prompt_en": "Restyle this exact reference photograph into a 19th-century Spanish copperplate ink engraving with sepia and deep maroon #6E2625 wash on aged cream papyrus #EDE1C8 background, preserving authentic Murcian estantes short tunics and wooden poles, no text"
            },
        ],
    }


def generar_imagen_img2img_ref(ref_item: dict, prompt_en: str, width: int = 860, height: int = 860) -> Image.Image | None:
    ref_pil = ref_item.get("pil")
    ref_url = ref_item.get("url", "")

    if CF_ACCOUNT_ID and CF_API_TOKEN and ref_pil is not None:
        buf = io.BytesIO()
        ref_pil.convert("RGB").resize((width, height), Image.Resampling.LANCZOS).save(buf, format="PNG")
        png_bytes = buf.getvalue()
        for cf_mod in ("@cf/black-forest-labs/flux-2-klein-9b", "@cf/black-forest-labs/flux-2-klein-4b"):
            try:
                url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{cf_mod}"
                r = requests.post(
                    url,
                    headers={"Authorization": f"Bearer {CF_API_TOKEN}"},
                    files={"input_image_0": ("ref.png", png_bytes, "image/png")},
                    data={"prompt": prompt_en[:1200], "width": str(width), "height": str(height)},
                    timeout=55,
                )
                if r.status_code == 200:
                    b64 = ((r.json().get("result") or {}).get("image") or "").strip()
                    if b64:
                        return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
                else:
                    print(f"   [CF img2img {cf_mod} HTTP {r.status_code}] {r.text[:120]}")
            except Exception as e:
                print(f"   [CF img2img ERR] {e}")

    if POLLINATIONS_API_KEY and ref_url:
        for p_mod in ("flux-2-klein-4b", "flux"):
            try:
                q_p = urllib.parse.quote(prompt_en[:550])
                q_img = urllib.parse.quote(ref_url, safe="")
                url = f"https://gen.pollinations.ai/image/{q_p}?model={p_mod}&width={width}&height={height}&nologo=true&image={q_img}"
                r = requests.get(url, headers={"Authorization": f"Bearer {POLLINATIONS_API_KEY}"}, timeout=55)
                if r.status_code == 200 and len(r.content) > 5000 and "image" in (r.headers.get("content-type") or "").lower():
                    return Image.open(io.BytesIO(r.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
            except Exception as e:
                print(f"   [Pollinations img2img ERR] {e}")

    return None


def generar_imagen_ia_gratis(prompt_en: str, width: int = 860, height: int = 860) -> Image.Image | None:
    if CF_ACCOUNT_ID and CF_API_TOKEN:
        for cf_mod in ("@cf/black-forest-labs/flux-2-klein-9b", "@cf/black-forest-labs/flux-2-klein-4b"):
            try:
                url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{cf_mod}"
                r = requests.post(
                    url,
                    headers={"Authorization": f"Bearer {CF_API_TOKEN}"},
                    files={"prompt": (None, prompt_en[:1400]), "width": (None, str(width)), "height": (None, str(height))},
                    timeout=55,
                )
                if r.status_code == 200:
                    b64 = ((r.json().get("result") or {}).get("image") or "").strip()
                    if b64:
                        return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
            except Exception as e:
                print(f"   [CF {cf_mod} ERR] {e}")

    if POLLINATIONS_API_KEY:
        try:
            q = urllib.parse.quote(prompt_en[:600])
            url = f"https://gen.pollinations.ai/image/{q}?model=flux&width={width}&height={height}&nologo=true"
            r = requests.get(url, headers={"Authorization": f"Bearer {POLLINATIONS_API_KEY}"}, timeout=50)
            if r.status_code == 200 and len(r.content) > 5000 and "image" in (r.headers.get("content-type") or "").lower():
                return Image.open(io.BytesIO(r.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        except Exception as e:
            print(f"   [Pollinations ERR] {e}")

    if HF_TOKEN:
        try:
            r = requests.post(
                "https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell",
                headers={"Authorization": f"Bearer {HF_TOKEN}"},
                json={"inputs": prompt_en},
                timeout=50,
            )
            if r.status_code == 200 and len(r.content) > 5000:
                return Image.open(io.BytesIO(r.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        except Exception as e:
            print(f"   [HF ERR] {e}")
    return None


def convertir_a_grabado_pergamino(pil_img: Image.Image, size: tuple[int, int] = (680, 680), base_rgb: tuple[int, int, int] = (237, 225, 200)) -> Image.Image:
    w_t, h_t = size
    src = pil_img.convert("RGB")
    ratio = src.width / max(1, src.height)
    pw = int(w_t * 0.92)
    ph = int(pw / ratio)
    if ph > int(h_t * 0.92):
        ph = int(h_t * 0.92)
        pw = int(ph * ratio)
    src_res = src.resize((max(1, pw), max(1, ph)), Image.Resampling.LANCZOS)

    lienzo = Image.new("RGB", (w_t, h_t), base_rgb)
    ox, oy = (w_t - pw) // 2, (h_t - ph) // 2
    lienzo.paste(src_res, (ox, oy))
    rgb = np.array(lienzo)

    smooth = cv2.bilateralFilter(rgb, 9, 55, 55)
    gray = cv2.cvtColor(smooth, cv2.COLOR_RGB2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8)).apply(gray)
    edges = cv2.adaptiveThreshold(clahe, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 13, 6)

    papel = np.full((h_t, w_t, 3), base_rgb, dtype=np.float32)
    grabado = papel.copy()
    grabado[edges == 0] = (58, 26, 24)

    lum = (clahe.astype(np.float32) / 255.0)[:, :, None]
    veladura = np.clip(papel * (0.42 + 0.58 * lum), 0, 255)
    grabado = np.clip(grabado * 0.68 + veladura * 0.32, 0, 255)

    yy, xx = np.ogrid[:h_t, :w_t]
    dist = (((xx - w_t * 0.5) / (w_t * 0.45)) ** 2 + ((yy - h_t * 0.5) / (h_t * 0.45)) ** 2)
    alpha = np.clip(1.32 - dist, 0.0, 1.0)[:, :, None].astype(np.float32)
    final = np.clip(papel * (1.0 - alpha) + grabado * alpha, 0, 255).astype(np.uint8)
    return Image.fromarray(final)


def preparar_trazos_dibujo(pil_img: Image.Image, out_w: int = 680, out_h: int = 680, base_bg: tuple[int, int, int] = (237, 225, 200)):
    if pil_img.mode == "RGBA":
        bg = Image.new("RGB", pil_img.size, base_bg)
        bg.paste(pil_img, (0, 0), pil_img)
        pil_img = bg
    else:
        pil_img = pil_img.convert("RGB")
    rgb = np.array(pil_img.resize((out_w, out_h), Image.Resampling.LANCZOS))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    th = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 13, 5)
    contours, _ = cv2.findContours(th, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    filtrados = [c for c in contours if cv2.arcLength(c, False) >= 14.0]
    filtrados.sort(key=lambda c: (cv2.boundingRect(c)[1] // 36, -cv2.arcLength(c, False)))
    if len(filtrados) > 950:
        filtrados = filtrados[:950]
    return rgb, filtrados


def preparar_emblema_pergamino(pil_img: Image.Image, box_size: int = 200):
    if pil_img is None:
        return None, None, []

    rgba = pil_img.convert("RGBA")
    ratio = rgba.width / max(1, rgba.height)
    if ratio >= 1.0:
        nw = box_size
        nh = max(1, int(round(box_size / ratio)))
    else:
        nh = box_size
        nw = max(1, int(round(box_size * ratio)))

    resized = rgba.resize((nw, nh), Image.Resampling.LANCZOS)
    lienzo = Image.new("RGBA", (box_size, box_size), (0, 0, 0, 0))
    lienzo.paste(resized, ((box_size - nw) // 2, (box_size - nh) // 2), resized)

    arr = np.array(lienzo)
    rgb = arr[:, :, :3].copy()
    alpha_u8 = arr[:, :, 3].copy()

    if int(np.min(alpha_u8)) > 235:
        gray_bg = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        alpha_u8 = np.clip((244.0 - gray_bg.astype(np.float32)) * (255.0 / 38.0), 0, 255).astype(np.uint8)

    mask_vis = alpha_u8 > 30
    if np.any(mask_vis) and float(np.mean(rgb[mask_vis])) > 205.0:
        rgb[mask_vis] = (74, 28, 26)

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    th = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 13, 4)
    canny = cv2.Canny(blur, 45, 130)
    alpha_edges = cv2.Canny(alpha_u8, 40, 120)
    combined = cv2.bitwise_or(cv2.bitwise_or(th, canny), alpha_edges)
    combined = cv2.bitwise_and(combined, combined, mask=(alpha_u8 > 20).astype(np.uint8))

    contours, _ = cv2.findContours(combined, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    filtrados = [c for c in contours if cv2.arcLength(c, False) >= 8.0]
    filtrados.sort(key=lambda c: (cv2.boundingRect(c)[1] // 24, -cv2.arcLength(c, False)))
    if len(filtrados) > 700:
        filtrados = filtrados[:700]

    alpha_f = (alpha_u8.astype(np.float32) / 255.0)[:, :, None]
    return rgb, alpha_f, filtrados


def _crear_guia_espacial_estudio() -> Image.Image:
    W, H = 576, 1024
    g = Image.new("RGB", (W, H), "#261B15")
    d = ImageDraw.Draw(g)
    d.rectangle([(275, 25), (560, 290)], fill="#DCEEFF", outline="#3A2518", width=10)
    d.ellipse([(68, 175), (128, 255)], fill="#F7C873")
    d.rectangle([(76, 250), (120, 315)], fill="#9C6F32")
    d.rectangle([(0, 685), (W, H)], fill="#382418")
    d.rectangle([(180, 730), (396, 760)], fill="#141312")
    d.polygon([(150, 760), (426, 760), (455, 915), (121, 915)], fill="#1B1918", outline="#9A783E")
    return g


def _detectar_zonas_estudio_ia(room_pil: Image.Image) -> dict:
    default = {
        "ventana": [30, 500, 560, 1070],
        "rodillo": [1345, 345, 1435, 735],
        "teclado": [1460, 290, 1765, 790],
    }
    if not GEMINI_KEYS:
        return default

    buf = io.BytesIO()
    room_pil.convert("RGB").resize((540, 960), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=85)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    prompt = (
        "Detecta en esta imagen tres cajas delimitadoras normalizadas 0..1000 [ymin, xmin, ymax, xmax]:\n"
        "1) 'ventana': toda el área de los cristales/cielo de la ventana en la parte superior derecha.\n"
        "2) 'rodillo': el cilindro/rodillo negro superior de la máquina de escribir donde entra el papel.\n"
        "3) 'teclado': el bloque de las teclas redondas de la máquina de escribir en la parte inferior.\n"
        "Responde SOLO JSON válido: {\"ventana\": [ymin, xmin, ymax, xmax], \"rodillo\": [ymin, xmin, ymax, xmax], \"teclado\": [ymin, xmin, ymax, xmax]}"
    )
    for k in GEMINI_KEYS[:1]:
        try:
            r = requests.post(
                "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent",
                headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                json={
                    "contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 160},
                },
                timeout=15,
            )
            if r.status_code == 200:
                res = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                out = dict(default)
                for clave in ("ventana", "rodillo", "teclado"):
                    box = res.get(clave)
                    if isinstance(box, list) and len(box) == 4:
                        y1, x1, y2, x2 = [int(v) for v in box]
                        if 0 <= y1 < y2 <= 1000 and 0 <= x1 < x2 <= 1000:
                            out[clave] = [
                                int(y1 * 1.920), int(x1 * 1.080),
                                int(y2 * 1.920), int(x2 * 1.080),
                            ]
                return out
        except Exception:
            pass
    return default


def _extraer_sprite_mano(rgb_patch: np.ndarray, alpha_patch: np.ndarray, target_h: int = 230) -> tuple[np.ndarray, np.ndarray] | None:
    ys, xs = np.where(alpha_patch > 0.25)
    if len(ys) < 120 or len(xs) < 40:
        return None
    y1, y2 = int(ys.min()), int(ys.max()) + 1
    x1, x2 = int(xs.min()), int(xs.max()) + 1
    c_rgb = rgb_patch[y1:y2, x1:x2]
    c_alp = alpha_patch[y1:y2, x1:x2]
    h0, w0 = c_rgb.shape[:2]
    if h0 < 40 or w0 < 40:
        return None

    nw = max(40, int(round(w0 * (target_h / h0))))
    rgb_r = cv2.resize(c_rgb, (nw, target_h), interpolation=cv2.INTER_AREA)
    alp_r = cv2.resize(c_alp, (nw, target_h), interpolation=cv2.INTER_AREA)[:, :, None].astype(np.float32)

    # Igualar calidez de luz de quinqué / ocaso del estudio
    rgb_warm = np.clip(rgb_r.astype(np.float32) * np.array([1.02, 0.90, 0.74], dtype=np.float32) * 0.90, 0, 255).astype(np.uint8)
    return rgb_warm, alp_r


def _verificar_manos_ia(pil_img: Image.Image) -> bool:
    if not GEMINI_KEYS:
        return True
    buf = io.BytesIO()
    pil_img.convert("RGB").resize((512, 360), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=82)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    prompt = (
        "Inspecciona esta imagen. ¿Muestra únicamente dos manos humanas realistas con mangas oscuras de época "
        "en postura de teclear sobre un fondo verde uniforme limpio, SIN máquina de escribir, SIN escritorio y SIN manos deformes? "
        "Responde SOLO JSON: {\"valido\": true/false}"
    )
    for k in GEMINI_KEYS[:1]:
        try:
            r = requests.post(
                "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent",
                headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                json={
                    "contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 60},
                },
                timeout=12,
            )
            if r.status_code == 200:
                return bool(json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"]).get("valido", True))
        except Exception:
            pass
    return True


def obtener_sprites_manos_realistas() -> tuple[tuple[np.ndarray, np.ndarray] | None, tuple[np.ndarray, np.ndarray] | None]:
    """
    Carga assets/mano_izq.png y assets/mano_der.png si existen, o genera con Flux
    un par de manos reales de época sobre croma verde para animarlas independientemente.
    """
    def _cargar_png_alfa(path: str, target_h: int = 230):
        im = Image.open(path).convert("RGBA")
        arr = np.array(im)
        return _extraer_sprite_mano(arr[:, :, :3], arr[:, :, 3].astype(np.float32) / 255.0, target_h)

    if os.path.exists("assets/mano_izq.png") and os.path.exists("assets/mano_der.png"):
        print("   -> Cargando sprites reales de manos desde assets/mano_*.png")
        return _cargar_png_alfa("assets/mano_izq.png"), _cargar_png_alfa("assets/mano_der.png")

    print("   -> Generando manos fotorrealistas de época para el teclado...")
    prompt_hands = (
        "Studio photograph of a pair of realistic adult male hands in dark brown 1920s wool jacket sleeves "
        "and cream shirt cuffs, viewed from behind at a 45-degree typing angle, fingers curved naturally in "
        "typing position over empty air, left hand on left half and right hand on right half with clear gap "
        "between them, strictly isolated on a completely flat uniform solid pure chroma-key green #00FF00 "
        "background, warm tungsten rim light, 35mm film photography, NO typewriter, NO keyboard, NO desk, NO text."
    )
    for intento in range(2):
        gen = generar_imagen_ia_gratis(prompt_hands, width=768, height=512)
        if gen is None:
            continue
        rgb = np.array(gen.convert("RGB"))
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        r_c, g_c, b_c = rgb[:, :, 0].astype(np.int16), rgb[:, :, 1].astype(np.int16), rgb[:, :, 2].astype(np.int16)

        # Máscara croma verde robusta + comprobación de limpieza de fondo
        is_green = (hsv[:, :, 0] >= 32) & (hsv[:, :, 0] <= 94) & (hsv[:, :, 1] >= 48) & (hsv[:, :, 2] >= 45)
        is_green = is_green & ((g_c - r_c) > 16) & ((g_c - b_c) > 16)
        green_ratio = float(np.mean(is_green))
        if not (0.25 <= green_ratio <= 0.90):
            print(f"   [Aviso manos intento {intento+1}] Fondo croma no uniforme ({green_ratio:.2f})")
            continue
        if not _verificar_manos_ia(gen):
            print(f"   [Aviso manos intento {intento+1}] Auditor rechazó el recorte de manos")
            continue

        fg_mask = (~is_green).astype(np.uint8) * 255
        kernel = np.ones((3, 3), np.uint8)
        fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, kernel)
        alpha = cv2.GaussianBlur(fg_mask, (5, 5), 0).astype(np.float32) / 255.0

        # Supresión de halo verde (green spill removal) en bordes
        spill = (g_c > np.maximum(r_c, b_c)) & (alpha < 0.99)
        rgb_clean = rgb.copy()
        rgb_clean[spill, 1] = np.clip((r_c[spill] + b_c[spill]) // 2, 0, 255).astype(np.uint8)

        mid = rgb_clean.shape[1] // 2
        s_izq = _extraer_sprite_mano(rgb_clean[:, :mid], alpha[:, :mid], target_h=235)
        s_der = _extraer_sprite_mano(rgb_clean[:, mid:], alpha[:, mid:], target_h=235)
        if s_izq is not None and s_der is not None:
            print("   -> Sprites fotorrealistas de manos listos para animar sobre el teclado.")
            return s_izq, s_der

    print("   [Aviso] Se animará el teclado sin sprites de manos para mantener máximo realismo.")
    return None, None


def animar_manos_realistas(
    canvas: np.ndarray,
    t_sec: float,
    pulsos: list,
    teclado_box: tuple[int, int, int, int],
    mano_izq: tuple[np.ndarray, np.ndarray] | None,
    mano_der: tuple[np.ndarray, np.ndarray] | None,
):
    if mano_izq is None or mano_der is None:
        return

    ty1, tx1, ty2, tx2 = teclado_box
    kb_cx = (tx1 + tx2) // 2
    kb_w = max(240, tx2 - tx1)
    kb_y = int(ty1 + (ty2 - ty1) * 0.42)

    # Calcular objetivo de mano izq/der según último pulso reciente
    dx_l, dy_l, tap_l = 0.0, 0.0, 0.0
    dx_r, dy_r, tap_r = 0.0, 0.0, 0.0
    for pt, k_idx, _, is_ret in pulsos:
        if pt <= t_sec:
            dt = t_sec - pt
            if dt <= 0.16:
                imp = math.sin(min(1.0, dt / 0.16) * math.pi)
                if is_ret:
                    dx_l, dy_l, tap_l = -42.0 * imp, -45.0 * imp, imp
                elif k_idx >= 0:
                    col = k_idx % 10
                    row = (k_idx // 10) % 3
                    if col < 5:
                        dx_l = (col - 2.0) * (kb_w * 0.055)
                        dy_l = (row - 1.0) * 14.0 + 10.0 * imp
                        tap_l = imp
                    else:
                        dx_r = (col - 7.0) * (kb_w * 0.055)
                        dy_r = (row - 1.0) * 14.0 + 10.0 * imp
                        tap_r = imp
        else:
            break

    def _pegar_mano(sprite: tuple[np.ndarray, np.ndarray], cx_tgt: int, cy_tgt: int, tap: float):
        s_rgb, s_alp = sprite
        sh, sw = s_rgb.shape[:2]
        x1 = int(cx_tgt - sw // 2)
        y1 = int(cy_tgt - int(sh * 0.22))
        x2, y2 = x1 + sw, y1 + sh

        cx1, cy1 = max(0, x1), max(0, y1)
        cx2, cy2 = min(1080, x2), min(1920, y2)
        if cx2 <= cx1 or cy2 <= cy1:
            return
        sx1, sy1 = cx1 - x1, cy1 - y1
        sx2, sy2 = sx1 + (cx2 - cx1), sy1 + (cy2 - cy1)

        # Sombra de contacto realista sobre las teclas debajo de los dedos
        sh_y1 = max(0, cy1 + 10 - int(tap * 4))
        sh_y2 = min(1920, cy2 + 10 - int(tap * 4))
        sh_x1 = max(0, cx1 + 8)
        sh_x2 = min(1080, cx2 + 8)
        if sh_y2 > sh_y1 and sh_x2 > sh_x1:
            a_sh = s_alp[sy1:sy1 + (sh_y2 - sh_y1), sx1:sx1 + (sh_x2 - sh_x1)]
            if a_sh.shape[:2] == (sh_y2 - sh_y1, sh_x2 - sh_x1):
                roi_sh = canvas[sh_y1:sh_y2, sh_x1:sh_x2].astype(np.float32)
                canvas[sh_y1:sh_y2, sh_x1:sh_x2] = np.clip(roi_sh * (1.0 - 0.42 * a_sh), 0, 255).astype(np.uint8)

        a_crop = s_alp[sy1:sy2, sx1:sx2]
        rgb_crop = s_rgb[sy1:sy2, sx1:sx2].astype(np.float32)
        roi = canvas[cy1:cy2, cx1:cx2].astype(np.float32)
        canvas[cy1:cy2, cx1:cx2] = np.clip(roi * (1.0 - a_crop) + rgb_crop * a_crop, 0, 255).astype(np.uint8)

    resp_l = 4.0 * math.sin(t_sec * 3.1)
    resp_r = 4.0 * math.cos(t_sec * 2.8)
    _pegar_mano(mano_izq, int(kb_cx - kb_w * 0.25 + dx_l), int(kb_y + dy_l + resp_l), tap_l)
    _pegar_mano(mano_der, int(kb_cx + kb_w * 0.25 + dx_r), int(kb_y + dy_r + resp_r), tap_r)


def construir_habitacion_realista_con_catedral(torre_pil: Image.Image | None) -> tuple[np.ndarray, np.ndarray, tuple[int, int, int, int], tuple[int, int, int, int]]:
    W, H = 1080, 1920
    room_pil = None

    if os.path.exists("assets/estudio_murcia.png"):
        print("   -> Cargando estudio fotorrealista fijo desde assets/estudio_murcia.png")
        room_pil = Image.open("assets/estudio_murcia.png").convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
    else:
        print("   -> Generando estudio histórico fotorrealista con Flux...")
        guia = _crear_guia_espacial_estudio()
        prompt_room = (
            "Transform this layout into an ultra-realistic 35mm photograph of a historic 1920s Murcian "
            "writer's study at golden sunset. Keep the exact spatial positions: an open rustic dark wooden "
            "window in the upper right showing a bright empty pale-blue sky, a warm glowing brass oil lamp "
            "on the left, a dark antique walnut wooden desk across the lower third, and an authentic 1920s "
            "black and brass Underwood mechanical typewriter centered on the desk in the foreground. "
            "Rich photographic textures, natural wood grain, realistic metallic reflections on keys and platen roller, "
            "warm candlelight chiaroscuro, shallow depth of field, NO people, NO hands, NO text."
        )
        gen = generar_imagen_img2img_ref({"pil": guia, "url": ""}, prompt_room, width=576, height=1024)
        if gen is None:
            gen = generar_imagen_ia_gratis(prompt_room, width=576, height=1024)
        if gen is not None:
            room_pil = gen.resize((W, H), Image.Resampling.LANCZOS)

    if room_pil is None:
        room_pil = Image.new("RGB", (W, H), "#221813")
        zonas = {
            "ventana": [30, 500, 560, 1070],
            "rodillo": [1345, 345, 1435, 735],
            "teclado": [1460, 290, 1765, 790],
        }
    else:
        zonas = _detectar_zonas_estudio_ia(room_pil)

    wy1, wx1, wy2, wx2 = zonas["ventana"]
    wy1, wx1 = max(0, wy1), max(100, wx1)
    wy2, wx2 = min(900, wy2), min(W, wx2)
    if (wx2 - wx1) < 220 or (wy2 - wy1) < 220:
        wy1, wx1, wy2, wx2 = 30, 500, 560, 1070

    arr_room = np.array(room_pil).astype(np.float32)

    # Integración óptica real: solo sustituye los cristales luminosos del cielo (los barrotes de madera reales quedan DELANTE)
    if torre_pil is not None:
        ww, wh = wx2 - wx1, wy2 - wy1
        t_res = torre_pil.convert("RGB")
        ratio_t = t_res.width / max(1, t_res.height)
        nw = ww
        nh = int(nw / ratio_t)
        if nh < wh:
            nh = wh
            nw = int(nh * ratio_t)
        t_fit = t_res.resize((nw, nh), Image.Resampling.LANCZOS)
        left = max(0, (nw - ww) // 2)
        top = max(0, int((nh - wh) * 0.16))
        t_crop = t_fit.crop((left, top, left + ww, top + wh))

        arr_t = cv2.GaussianBlur(np.array(t_crop), (5, 5), 0).astype(np.float32)
        arr_t = np.clip(arr_t * np.array([1.07, 0.95, 0.79], dtype=np.float32) + np.array([16, 10, 4]), 0, 255)

        roi_u8 = np.clip(arr_room[wy1:wy2, wx1:wx2], 0, 255).astype(np.uint8)
        gray_win = cv2.cvtColor(roi_u8, cv2.COLOR_RGB2GRAY).astype(np.float32)
        # Detectar solo zonas claras de cielo/cristal; los marcos/barrotes oscuros se mantienen intactos
        sky_mask = np.clip((gray_win - 95.0) / 60.0, 0.0, 1.0)

        pad = max(10, min(20, min(ww, wh) // 10))
        edge_mask = np.zeros((wh, ww), dtype=np.float32)
        cv2.rectangle(edge_mask, (pad, pad), (ww - pad, wh - pad), 1.0, -1)
        edge_mask = cv2.GaussianBlur(edge_mask, (27, 27), 0)

        final_mask = cv2.GaussianBlur(sky_mask * edge_mask, (7, 7), 0)[:, :, None]
        if float(np.mean(final_mask)) < 0.08:
            final_mask = edge_mask[:, :, None]

        roi = arr_room[wy1:wy2, wx1:wx2]
        arr_room[wy1:wy2, wx1:wx2] = roi * (1.0 - final_mask) + arr_t * final_mask

    room_u8 = np.ascontiguousarray(np.clip(arr_room, 0, 255).astype(np.uint8))
    depth = estimar_profundidad_25d(room_u8)
    ry1, rx1, ry2, rx2 = zonas["rodillo"]
    ty1, tx1, ty2, tx2 = zonas["teclado"]
    return room_u8, depth, (rx1, ry1, rx2, ry2), (ty1, tx1, ty2, tx2)


def crear_mascara_papiro_envejecido(w: int = 900, h: int = 920) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(1924)
    base = np.full((h, w, 3), (237, 225, 200), dtype=np.float32)
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dx = np.minimum(xx, w - 1 - xx) / (w * 0.5)
    dy = np.minimum(yy, h - 1 - yy) / (h * 0.5)
    edge_dist = np.minimum(dx, dy)
    tint_edge = np.clip(1.0 - edge_dist * 4.5, 0.0, 1.0)[:, :, None]
    base = base * (1.0 - 0.16 * tint_edge) + np.array([150, 112, 74], dtype=np.float32) * (0.16 * tint_edge)
    grain = rng.normal(0, 3.2, (h, w, 1)).astype(np.float32)
    papiro_rgb = np.clip(base + grain, 0, 255).astype(np.uint8)

    mask = np.zeros((h, w), dtype=np.uint8)
    pts = []
    step = 18
    for x in range(24, w - 24, step):
        pts.append([x, int(16 + 6 * math.sin(x * 0.045) + rng.integers(-4, 5))])
    for y in range(20, h - 20, step):
        pts.append([int(w - 20 + 6 * math.cos(y * 0.04) + rng.integers(-4, 5)), y])
    for x in range(w - 24, 24, -step):
        pts.append([x, int(h - 18 + 6 * math.sin(x * 0.05 + 1.2) + rng.integers(-4, 5))])
    for y in range(h - 20, 20, -step):
        pts.append([int(20 + 6 * math.cos(y * 0.045 + 0.7) + rng.integers(-4, 5)), y])

    cv2.fillPoly(mask, [np.array(pts, dtype=np.int32)], 255)
    cv2.polylines(papiro_rgb, [np.array(pts, dtype=np.int32)], True, (125, 88, 56), 3)
    mask_f = (cv2.GaussianBlur(mask, (5, 5), 0).astype(np.float32) / 255.0)[:, :, None]
    return papiro_rgb, mask_f


def generar_sonido_y_pulsos_maquina(path_wav: str, dur_total: float) -> list:
    sr = 48000
    n_samples = int(round(dur_total * sr))
    audio = np.zeros(n_samples, dtype=np.float32)
    rng = np.random.default_rng(42)
    pulsos = []

    t = 0.22
    carro = 0.0
    while t < dur_total - 0.8:
        burst_end = min(dur_total - 0.6, t + rng.uniform(1.8, 3.2))
        while t < burst_end:
            idx = int(t * sr)
            click_len = int(0.020 * sr)
            if idx + click_len < n_samples:
                env = np.exp(-np.linspace(0, 7, click_len, dtype=np.float32))
                noise = rng.normal(0, 0.34, click_len).astype(np.float32)
                tone = 0.28 * np.sin(2 * np.pi * rng.uniform(850, 1450) * np.linspace(0, 0.020, click_len, dtype=np.float32))
                audio[idx:idx + click_len] += (noise + tone) * env
            key_idx = int(rng.integers(0, 30))
            carro = min(1.0, carro + 0.055)
            pulsos.append((t, key_idx, carro, False))
            t += float(rng.uniform(0.085, 0.160))

        idx_bell = int(t * sr)
        bell_len = int(0.30 * sr)
        if idx_bell + bell_len < n_samples:
            tb = np.linspace(0, 0.30, bell_len, dtype=np.float32)
            bell = 0.16 * np.exp(-11 * tb) * (np.sin(2 * np.pi * 1760 * tb) + 0.5 * np.sin(2 * np.pi * 2640 * tb))
            audio[idx_bell:idx_bell + bell_len] += bell
        carro = 0.0
        pulsos.append((t, -1, 0.0, True))
        t += float(rng.uniform(0.38, 0.72))

    pcm = np.clip(audio * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(path_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return pulsos


def animar_papel_maquina_realista(canvas: np.ndarray, t_sec: float, pulsos: list, texto_muestra: str, rodillo_box: tuple[int, int, int, int]):
    """
    Muestra el papel saliendo del rodillo SIEMPRE por debajo del papiro (y > 1105),
    con varias líneas nítidas mecanografiándose al ritmo del tecleo.
    """
    teclas = 0
    carro_norm = 0.0
    vib_y = 0
    for pt, k_idx, c_val, _ in pulsos:
        if pt <= t_sec:
            if k_idx >= 0:
                teclas += 1
            carro_norm = c_val
            if (t_sec - pt) <= 0.055:
                vib_y = -2
        else:
            break

    rx1, ry1, rx2, ry2 = rodillo_box
    cx_base = (rx1 + rx2) // 2
    pw = int(np.clip((rx2 - rx1) * 0.80, 240, 380))
    cx = int(np.clip(cx_base + (0.45 - carro_norm) * 26, pw // 2 + 30, 1080 - pw // 2 - 30))

    py_bot = int(np.clip(ry1 + 14 + vib_y, 1260, 1490))
    py_top = max(1110, py_bot - 145)
    x1, x2 = cx - pw // 2, cx + pw // 2

    sy1, sy2 = max(0, py_top + 6), min(1920, py_bot + 6)
    sx1, sx2 = max(0, x1 + 6), min(1080, x2 + 6)
    if sy2 > sy1 and sx2 > sx1:
        canvas[sy1:sy2, sx1:sx2] = cv2.convertScaleAbs(canvas[sy1:sy2, sx1:sx2], alpha=0.55, beta=0)

    pil_c = Image.fromarray(canvas)
    dc = ImageDraw.Draw(pil_c)
    dc.rectangle([(x1, py_top), (x2, py_bot)], fill="#EAE0C8", outline="#8C785E", width=2)

    chars_por_linea = max(20, (pw - 28) // 10)
    vis = texto_muestra[:max(1, teclas)]
    lineas = [vis[i:i + chars_por_linea] for i in range(0, len(vis), chars_por_linea)][-5:]
    f_mini = cargar_fuente(FONT_MONO, 16)
    for idx_l, lin in enumerate(lineas):
        dc.text((x1 + 14, py_top + 12 + idx_l * 23), lin, fill="#2A1D19", font=f_mini)

    canvas[:] = np.array(pil_c)


def construir_reel_cronica_huerta(
    tmp_dir: str,
    orig_img: Image.Image | None,
    lamina_imgs: list,
    logo_img,
    escudo_img,
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    texto_locucion: str,
    laminas_texto: list,
    path_mp3: str,
    path_ass: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
):
    dur_total = min(46.0, max(dur_audio + 1.5, 32.0))
    fps = 30
    total_frames = int(round(dur_total * fps))

    print("   -> Descargando Torre REAL de la Catedral de Murcia y referencias exactas en Wikimedia...")
    torre_pil = descargar_torre_catedral_murcia()
    refs = buscar_referencias_reales_murcia(cofradia, texto_locucion)
    sb = generar_storyboard_huerta(cofradia, periodico, fecha_doc, texto_locucion, laminas_texto, refs)

    room_rgb, room_depth, rodillo_box, teclado_box = construir_habitacion_realista_con_catedral(torre_pil)
    escena_room_25d = Escena25D(room_rgb, room_depth, 1080, 1920)
    mano_izq, mano_der = obtener_sprites_manos_realistas()

    # Papiro 900x920 en x=90, y=160 -> termina en y=1080, dejando libre el papel y la máquina abajo
    papiro_base_rgb, papiro_mask = crear_mascara_papiro_envejecido(900, 920)

    dibujos_data = []
    ref_idx = 0
    for idx_d, d_info in enumerate(sb.get("dibujos", [])[:3]):
        p_en = d_info.get("prompt_en", "")
        tit_b = d_info.get("titulo_breve", cofradia)[:34]
        usa_ref = bool(d_info.get("usa_ref_cofrade", True))
        im_d = None

        if usa_ref and refs:
            ref_actual = refs[ref_idx % len(refs)]
            ref_idx += 1
            im_cand = generar_imagen_img2img_ref(ref_actual, p_en, 680, 680)
            if im_cand is not None and verificar_rigor_visual_ia(im_cand, f"{cofradia} - {tit_b} ({ref_actual['titulo']})"):
                im_d = convertir_a_grabado_pergamino(im_cand, (680, 680))
            else:
                print(f"   -> Grabado directo fiel de foto real Wikimedia: {ref_actual['titulo']}")
                im_d = convertir_a_grabado_pergamino(ref_actual["pil"], (680, 680))
        else:
            if p_en:
                im_cand = generar_imagen_ia_gratis(p_en, 680, 680)
                if im_cand is not None and verificar_rigor_visual_ia(im_cand, f"{cofradia} - {tit_b}"):
                    im_d = convertir_a_grabado_pergamino(im_cand, (680, 680))
            if im_d is None and refs:
                ref_actual = refs[ref_idx % len(refs)]
                ref_idx += 1
                im_d = convertir_a_grabado_pergamino(ref_actual["pil"], (680, 680))

        if im_d is None:
            src_fb = lamina_imgs[min(idx_d, len(lamina_imgs) - 1)] if lamina_imgs else orig_img
            im_d = convertir_a_grabado_pergamino(src_fb, (680, 680)) if src_fb is not None else Image.new("RGB", (680, 680), "#EDE1C8")

        rgb_d, cnt_d = preparar_trazos_dibujo(im_d, 680, 680, base_bg=(237, 225, 200))
        depth_d = estimar_profundidad_25d(rgb_d)
        escena_d_25d = Escena25D(rgb_d, depth_d, 680, 680)
        dibujos_data.append((tit_b, rgb_d, cnt_d, escena_d_25d))

    doc_src = orig_img if orig_img is not None else (lamina_imgs[-1] if lamina_imgs else Image.new("RGB", (780, 490), "#EDE1C8"))
    doc_np = np.array(doc_src.convert("RGB").resize((780, 490), Image.Resampling.LANCZOS))
    escena_doc_25d = Escena25D(doc_np, estimar_profundidad_25d(doc_np), 780, 490)

    logo_rgb, logo_alpha, logo_cnt = preparar_emblema_pergamino(logo_img, 200)
    escudo_rgb, escudo_alpha, escudo_cnt = preparar_emblema_pergamino(escudo_img, 200)
    print(f"   -> Emblemas preparados: escudo_trazos={len(escudo_cnt)} | logo_trazos={len(logo_cnt)}")

    path_keys = os.path.join(tmp_dir, "teclas.wav")
    pulsos = generar_sonido_y_pulsos_maquina(path_keys, dur_total)

    ass_esc = path_ass.replace("\\", "/").replace(":", "\\:")
    inputs_ff = ["-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24", "-s", "1080x1920", "-r", str(fps), "-i", "-"]
    inputs_ff.extend(["-i", path_mp3, "-i", path_keys])
    if audio_marcha:
        inputs_ff.extend(["-ss", str(marcha_start), "-i", audio_marcha])

    fade_st = max(0.5, dur_total - 1.8)
    if audio_marcha:
        af = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=1.30[voz];"
            f"[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=0.12[keys];"
            f"[3:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,"
            f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_st:.2f}:d=1.8,volume=0.18[mar];"
            f"[voz][keys][mar]amix=inputs=3:duration=longest:dropout_transition=0,volume=2.0[aout]"
        )
    else:
        af = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=1.25[voz];"
            f"[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=0.12[keys];"
            f"[voz][keys]amix=inputs=2:duration=longest:dropout_transition=0,volume=1.8[aout]"
        )

    cmd_ff = [
        "ffmpeg", "-y", *inputs_ff,
        "-filter_complex", f"[0:v]ass='{ass_esc}'[vout];{af}",
        "-map", "[vout]", "-map", "[aout]",
        "-t", f"{dur_total:.2f}", "-r", str(fps), "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
        "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
        "-crf", "26", "-maxrate", "460k", "-bufsize", "920k",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "64k",
        "-movflags", "+faststart", out_mp4
    ]

    f_type = cargar_fuente(FONT_MONO, 25)
    f_hook = cargar_fuente(FONT_SERIF_BOLD, 34)
    f_pie = cargar_fuente(FONT_SERIF_ITALIC, 21)

    f_hook_end = int(4.2 * fps)
    f_doc_start = max(f_hook_end + 120, total_frames - int(6.5 * fps))
    n_dib = max(1, len(dibujos_data))
    frames_por_dib = max(60, (f_doc_start - f_hook_end) // n_dib)
    frames_respiro = int(0.65 * fps)

    def _componer_papiro(canvas_dst: np.ndarray, papiro_contenido: np.ndarray, x: int = 90, y: int = 160):
        h_p, w_p = papiro_contenido.shape[:2]
        sx1, sy1 = min(1080, x + 12), min(1920, y + 16)
        sx2, sy2 = min(1080, x + w_p + 18), min(1920, y + h_p + 20)
        canvas_dst[sy1:sy2, sx1:sx2] = cv2.convertScaleAbs(canvas_dst[sy1:sy2, sx1:sx2], alpha=0.42, beta=0)
        roi = canvas_dst[y:y + h_p, x:x + w_p].astype(np.float32)
        blended = roi * (1.0 - papiro_mask) + papiro_contenido.astype(np.float32) * papiro_mask
        canvas_dst[y:y + h_p, x:x + w_p] = np.clip(blended, 0, 255).astype(np.uint8)

    texto_maquina = (f"{cofradia} • {periodico} ({fecha_doc}) • " + texto_locucion).upper()
    print(f"   -> Renderizando {total_frames} frames ({dur_total:.1f}s): estudio real + Catedral + manos + papiros...")
    proc = subprocess.Popen(cmd_ff, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for f_idx in range(total_frames):
            t_sec = f_idx / fps
            t_glob = f_idx / max(1, total_frames - 1)

            canvas = escena_room_25d.frame(t_glob, amp_x=14.0, amp_y=8.0, zoom_extra=0.04)
            luz_cirio = 0.97 + 0.03 * math.sin(f_idx * 0.22)
            canvas = cv2.convertScaleAbs(canvas, alpha=luz_cirio, beta=0)

            animar_papel_maquina_realista(canvas, t_sec, pulsos, texto_maquina, rodillo_box)
            animar_manos_realistas(canvas, t_sec, pulsos, teclado_box, mano_izq, mano_der)

            if f_idx < f_hook_end:
                p_loc = f_idx / max(1, f_hook_end)
                pil_c = Image.fromarray(canvas)
                dc = ImageDraw.Draw(pil_c)
                dc.rectangle([(70, 910), (1010, 1080)], fill="#EDE1C8", outline="#6E2625", width=4)
                l1 = cofradia[:32].upper()
                l2 = f"{periodico} • {fecha_doc or 'ARCHIVO HISTÓRICO'}".strip(" •")
                c1 = max(1, int(len(l1) * min(1.0, p_loc * 1.7)))
                c2 = max(0, int(len(l2) * max(0.0, (p_loc - 0.35) * 1.8)))
                dc.text((540, 968), l1[:c1] + ("_" if c1 < len(l1) and f_idx % 10 < 5 else ""), fill="#6A1B1A", font=f_hook, anchor="mm")
                if c2 > 0:
                    dc.text((540, 1036), l2[:c2], fill="#3B322E", font=f_type, anchor="mm")
                canvas = np.array(pil_c)

            elif f_idx < f_doc_start:
                rel = f_idx - f_hook_end
                idx_d = min(n_dib - 1, rel // frames_por_dib)
                f_local = rel - idx_d * frames_por_dib

                if f_local >= frames_respiro:
                    p_loc = min(1.0, (f_local - frames_respiro) / max(1, frames_por_dib - frames_respiro - 1))
                    tit_b, rgb_d, cnt_d, escena_d_25d = dibujos_data[idx_d]
                    pap = papiro_base_rgb.copy()

                    if p_loc < 0.72:
                        dib = pap[128:808, 110:790].copy()
                        p_stroke = min(1.0, p_loc / 0.48)
                        n_draw = max(1, int(len(cnt_d) * p_stroke))
                        cv2.drawContours(dib, cnt_d[:n_draw], -1, (58, 26, 24), 2)

                        if p_stroke < 0.98 and n_draw > 0 and len(cnt_d[n_draw - 1]) > 0:
                            pt = cnt_d[n_draw - 1][-1][0]
                            px, py = int(np.clip(pt[0], 10, 668)), int(np.clip(pt[1], 10, 668))
                            cv2.circle(dib, (px, py), 8, (150, 75, 65), -1)
                            cv2.circle(dib, (px, py), 4, (72, 24, 24), -1)

                        if p_loc > 0.44:
                            alpha_fill = min(1.0, (p_loc - 0.44) / 0.26)
                            dib = (dib.astype(np.float32) * (1.0 - alpha_fill) + rgb_d.astype(np.float32) * alpha_fill).astype(np.uint8)
                    else:
                        p_25 = (p_loc - 0.72) / 0.28
                        dib = escena_d_25d.frame(p_25, amp_x=15.0, amp_y=10.0, zoom_extra=0.08)

                    pap[128:808, 110:790] = dib
                    pil_p = Image.fromarray(pap)
                    dp = ImageDraw.Draw(pil_p)
                    chars = max(1, int(len(tit_b) * min(1.0, p_loc * 2.2)))
                    cur = "_" if (chars < len(tit_b) and f_idx % 10 < 5) else ""
                    dp.text((450, 68), tit_b[:chars] + cur, fill="#6A1B1A", font=f_type, anchor="mm")
                    dp.line([(120, 102), (780, 102)], fill="#8C7369", width=2)
                    dp.text((450, 868), f"{cofradia[:32]}  •  {fecha_doc}", fill="#5A4A42", font=f_pie, anchor="mm")
                    _componer_papiro(canvas, np.array(pil_p), x=90, y=160)

            else:
                p_loc = (f_idx - f_doc_start) / max(1, total_frames - f_doc_start - 1)
                pap = papiro_base_rgb.copy()

                doc_25 = escena_doc_25d.frame(p_loc, amp_x=16.0, amp_y=12.0, zoom_extra=0.12)
                pap[98:588, 60:840] = doc_25
                cv2.rectangle(pap, (60, 98), (840, 588), (110, 38, 37), 3)

                def _pintar_emblema(em_rgb, em_alpha, em_cnt, bx, by):
                    if em_rgb is None or em_alpha is None:
                        return
                    zona = pap[by:by + 200, bx:bx + 200].copy()

                    if em_cnt:
                        p_tr = min(1.0, p_loc / 0.50)
                        nd = max(1, int(len(em_cnt) * p_tr))
                        cv2.drawContours(zona, em_cnt[:nd], -1, (64, 28, 26), 2)
                        if p_tr < 0.96 and len(em_cnt[nd - 1]) > 0:
                            pt = em_cnt[nd - 1][-1][0]
                            px, py = int(np.clip(pt[0], 6, 192)), int(np.clip(pt[1], 6, 192))
                            cv2.circle(zona, (px, py), 5, (145, 70, 62), -1)
                            cv2.circle(zona, (px, py), 3, (72, 24, 24), -1)

                    inicio_fill = 0.28 if em_cnt else 0.0
                    if p_loc >= inicio_fill:
                        af_e = min(1.0, (p_loc - inicio_fill) / 0.34)
                        mezcla = zona.astype(np.float32) * (1.0 - em_alpha * af_e) + em_rgb.astype(np.float32) * (em_alpha * af_e)
                        zona = np.clip(mezcla, 0, 255).astype(np.uint8)

                    pap[by:by + 200, bx:bx + 200] = zona

                _pintar_emblema(escudo_rgb, escudo_alpha, escudo_cnt, 135, 625)
                _pintar_emblema(logo_rgb, logo_alpha, logo_cnt, 565, 625)

                pil_p = Image.fromarray(pap)
                dp = ImageDraw.Draw(pil_p)
                dp.rectangle([(60, 32), (840, 84)], fill="#6E2625")
                dp.text((450, 58), "PRUEBA DOCUMENTAL ORIGINAL • COMENTA ARCHIVO", fill="#F4EFE6", font=f_type, anchor="mm")
                dp.text((450, 870), "LAS CORRELATIVAS MURCIANAS  •  @lascorrelativasmurcianas", fill="#6A1B1A", font=f_pie, anchor="mm")
                _componer_papiro(canvas, np.array(pil_p), x=90, y=160)

            proc.stdin.write(canvas.tobytes())

        proc.stdin.close()
        stderr_out = proc.stderr.read().decode("utf-8", errors="ignore")
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"FFmpeg falló en CRONICA_HUERTA ({ret}): {stderr_out[-350:]}")
    finally:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()


def procesar_trabajo(fila: int, row: list):
    id_reel = row[0]
    modo = (row[1] or "CARRUSEL").strip().upper()
    cofradia = row[2] if len(row) > 2 else "Semana Santa de Murcia"
    periodico = row[3] if len(row) > 3 else ""
    fecha_doc = row[4] if len(row) > 4 else ""
    folder_id = row[5] if len(row) > 5 else ""
    caption = row[6] if len(row) > 6 else ""
    guion_json = row[7] if len(row) > 7 else "[]"
    file_ids_json = row[8] if len(row) > 8 else "[]"
    orig_id = row[9] if len(row) > 9 else ""
    logo_id = row[10] if len(row) > 10 else ""
    escudo_id = row[11] if len(row) > 11 else ""

    print(f"\n-> Procesando {id_reel} | Modo: {modo} | Cofradía: {cofradia}")
    actualizar_fila_reel(fila, "PROCESANDO")

    laminas_texto = json.loads(guion_json or "[]")
    file_ids = json.loads(file_ids_json or "[]")

    with tempfile.TemporaryDirectory() as tmp_dir:
        audio_m, start_m = obtener_audio_marcha(tmp_dir)

        if modo == "MIXTO":
            if len(file_ids) < 2:
                raise RuntimeError("Se necesitan al menos 2 láminas para el Carrusel Mixto.")
            b_first = descargar_drive_por_id(file_ids[0])
            b_last = descargar_drive_por_id(file_ids[-1])
            if not b_first or not b_last:
                raise RuntimeError("No se pudieron descargar la portada o la lámina final desde Drive.")
            im_first = bytes_a_imagen_pil(b_first)
            im_last = bytes_a_imagen_pil(b_last)

            out_first = os.path.join(tmp_dir, "mixto_portada.mp4")
            out_last = os.path.join(tmp_dir, "mixto_final.mp4")
            print("   -> Renderizando clips 1:1 de Portada Viva y Lámina Final Viva...")
            construir_clip_mixto_1x1(tmp_dir, im_first, True, audio_m, start_m, out_first)
            construir_clip_mixto_1x1(tmp_dir, im_last, False, audio_m, start_m + 5, out_last)

            with open(out_first, "rb") as f1, open(out_last, "rb") as f2:
                r1 = subir_video_a_drive(f1.read(), folder_id, f"mixto_portada_{int(time.time())}.mp4")
                r2 = subir_video_a_drive(f2.read(), folder_id, f"mixto_final_{int(time.time())}.mp4")

            mix_ids_json = json.dumps({"vidFirst": r1.get("id", ""), "vidLast": r2.get("id", "")})
            actualizar_fila_reel(fila, "LISTO", mix_ids_json, r1.get("url", ""))
            print("   -> [LISTO] Clips 1:1 para Carrusel Mixto guardados en Drive.")
            return

        obj_pal = "95 y 112 palabras exactas (36 a 43 segundos)" if modo == "CRONICA_HUERTA" else "80 y 94 palabras exactas (33 a 37 segundos)"
        texto_locucion = generar_guion_locucion(cofradia, periodico, fecha_doc, laminas_texto, caption, palabras_objetivo=obj_pal)
        print(f"   -> Guion locución ({len(texto_locucion.split())} palabras): {texto_locucion[:110]}...")

        path_mp3 = os.path.join(tmp_dir, "voz.mp3")
        path_srt = os.path.join(tmp_dir, "subs.srt")
        path_ass = os.path.join(tmp_dir, "subs.ass")
        dur_audio = generar_audio_y_srt(texto_locucion, path_mp3, path_srt, path_ass)

        logo_id_c = extraer_drive_id(logo_id)
        escudo_id_c = extraer_drive_id(escudo_id)
        logo_bytes = descargar_drive_por_id(logo_id_c)
        escudo_bytes = descargar_drive_por_id(escudo_id_c)
        print(f"   -> Logo ID={logo_id_c or 'VACÍO'} ({len(logo_bytes)} B) | Escudo ID={escudo_id_c or 'VACÍO'} ({len(escudo_bytes)} B)")

        logo_img = None
        if logo_bytes:
            try:
                logo_img = bytes_a_imagen_pil(logo_bytes)
            except Exception as e:
                print(f"   [Aviso abriendo Logo] {e}")

        escudo_img = None
        if escudo_bytes:
            try:
                escudo_img = bytes_a_imagen_pil(escudo_bytes)
            except Exception as e:
                print(f"   [Aviso abriendo Escudo] {e}")

        nombre_mp4 = f"reel_{modo.lower()}_{int(time.time())}.mp4"
        out_mp4 = os.path.join(tmp_dir, nombre_mp4)

        if modo == "PERIODICO":
            orig_bytes = descargar_drive_por_id(orig_id)
            if not orig_bytes:
                raise RuntimeError("No se pudo descargar el archivo original del periódico desde Drive.")
            orig_img = bytes_a_imagen_pil(orig_bytes)
            print("   -> Renderizando Periódico Antiguo Vivo (Ken Burns + voz + marcha de fondo)...")
            construir_reel_periodico(
                tmp_dir, orig_img, logo_img, escudo_img,
                cofradia, periodico, fecha_doc, path_mp3, path_srt, dur_audio,
                audio_m, start_m, out_mp4
            )
        elif modo == "CRONICA_HUERTA":
            orig_bytes = descargar_drive_por_id(orig_id)
            orig_img = bytes_a_imagen_pil(orig_bytes) if orig_bytes else None
            lamina_imgs = []
            for fid in file_ids[:4]:
                b = descargar_drive_por_id(fid)
                if b:
                    lamina_imgs.append(bytes_a_imagen_pil(b))
            print("   -> Renderizando Crónica en Papiro + Estudio Fotorrealista + Manos + Catedral...")
            construir_reel_cronica_huerta(
                tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img,
                cofradia, periodico, fecha_doc, texto_locucion, laminas_texto,
                path_mp3, path_ass, dur_audio, audio_m, start_m, out_mp4
            )
        else:
            lamina_imgs = []
            for fid in file_ids:
                b = descargar_drive_por_id(fid)
                if b:
                    lamina_imgs.append(bytes_a_imagen_pil(b))
            if not lamina_imgs:
                raise RuntimeError("No se pudieron descargar las láminas PNG desde Drive.")
            print(f"   -> Renderizando Carrusel Animado Dinámico ({len(lamina_imgs)} láminas + voz + marcha)...")
            construir_reel_carrusel(
                tmp_dir, lamina_imgs, logo_img, escudo_img,
                cofradia, periodico, fecha_doc, path_mp3, path_srt, dur_audio,
                audio_m, start_m, out_mp4
            )

        with open(out_mp4, "rb") as f_mp4:
            mp4_bytes = f_mp4.read()
        print(f"   -> MP4 generado ({len(mp4_bytes) // 1024} KB). Subiendo a Drive...")

        res_drive = subir_video_a_drive(mp4_bytes, folder_id, nombre_mp4)
        actualizar_fila_reel(fila, "LISTO", res_drive.get("id", ""), res_drive.get("url", ""))
        print(f"   -> [LISTO] Reel guardado en Drive: {res_drive.get('url', '')}")


def main():
    print("==================================================")
    print("  FÁBRICA DE REELS Y MIXTOS - LAS CORRELATIVAS")
    print("==================================================")
    asegurar_pestana_reels()

    res = sheets_svc.spreadsheets().values().get(
        spreadsheetId=SHEET_ID, range=f"'{PESTANA_REELS}'!A2:P"
    ).execute()
    filas = res.get("values", [])

    pendientes = []
    for idx, row in enumerate(filas):
        estado = (row[12] if len(row) > 12 else "").strip().upper()
        if estado == "PENDIENTE":
            pendientes.append((idx + 2, row))

    if not pendientes:
        print("-> No hay trabajos pendientes en 'Cola_Reels'.")
        return

    for fila, row in pendientes[:3]:
        try:
            procesar_trabajo(fila, row)
        except Exception as e:
            print(f"   [ERROR fila {fila}] {e}")
            actualizar_fila_reel(fila, f"ERROR: {str(e)[:120]}")

    print("==================================================")
    print("  FIN DE PROCESO")
    print("==================================================")


if __name__ == "__main__":
    main()
