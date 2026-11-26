import os
import re
import io
import sys
import json
import math
import time
import wave
import shutil
import html as html_lib
import random
import base64
import inspect
import asyncio
import difflib
import tempfile
import subprocess
import urllib.parse
from datetime import datetime
import cv2
import numpy as np
from PIL import Image, ImageDraw
import edge_tts
import pypdfium2 as pdfium
import requests
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google import genai
from google.genai import types

import estudio_vivo as ev
import cine_huerta as ch

try:
    from faster_whisper import WhisperModel
except Exception:
    WhisperModel = None

try:
    from gradio_client import Client as GradioClient, handle_file as gradio_handle_file
except Exception:
    GradioClient = None
    gradio_handle_file = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

# --- 1. CONFIGURACIÓN E IDENTIFICADORES ---
RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()

GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()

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

CF_ACCOUNT_ID = _limpiar_cf_account(os.environ.get("CF_ACCOUNT_ID", "")) or "efd1615872b59df3c81add2512c09392"
CF_API_TOKEN = _limpiar_cf_token(os.environ.get("CF_API_TOKEN", ""))
POLLINATIONS_API_KEY = os.environ.get("POLLINATIONS_API_KEY", "").strip()
HF_TOKEN = os.environ.get("HF_TOKEN", "").strip()
FORZAR_REGENERAR_ESTUDIOS = os.environ.get("FORZAR_REGENERAR_ESTUDIOS", "").strip() == "1"
ACCION_REELS = os.environ.get("ACCION_REELS", "generar_reels").strip().lower()
SOLO_EPOCA = os.environ.get("SOLO_EPOCA", "").strip()

MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
MODELOS_GEMINI_TTS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
PESTANA_REELS = "Cola_Reels"
PESTANA_ESTUDIOS = "Estudios_Epocas"
PESTANA_ESCENARIOS_HUERTA = "Escenarios_Huerta_TV"
VOZ_NARRACION_RESPALDO = "es-ES-AlvaroNeural"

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

GUIA_COFRADIAS_MURCIA = (
    "MAPA VERIFICADO DE COFRADÍAS, SEDES Y ESCULTORES DE MURCIA CAPITAL:\n"
    "- Caridad (Sábado de Pasión): Sede Iglesia de Santa Catalina | Oración en el Huerto (Arturo Serra), Flagelación/Coronación/Verónica (Hernández Navarro), Cristo de la Caridad (Roses Rivadavia), Dolorosa (Salzillo).\n"
    "- Fe (Sábado de Pasión): Sede San Francisco de Asís (Capuchinos) | Cristo de la Fe (Antonio Dorrego), Mª de los Ángeles (Pedro Arrúe).\n"
    "- Amparo (Viernes de Dolores): Sede San Nicolás de Bari | Cristo del Amparo y Dolorosa (Salzillo), Gran Poder (Nicolás de Bussy, Convento Capuchinas del Malecón).\n"
    "- Esperanza (Domingo de Ramos): Sede San Pedro Apóstol | Cristo de la Esperanza/San Pedro/Dolorosa (Salzillo), Arrepentimiento (González Moreno).\n"
    "- Perdón (Lunes Santo): Sede San Antolín | Cristo del Perdón, Getsemaní/Coronación (Hernández Navarro), Prendimiento (Sánchez Lozano).\n"
    "- Salud (Martes Santo): Sede San Juan de Dios | Cristo de la Salud, Primer Dolor (Salzillo).\n"
    "- Rescate (Martes Santo): Sede San Juan Bautista | Jesús del Rescate, Esperanza (Sánchez Lozano).\n"
    "- Coloraos / Sangre (Miércoles Santo): Sede Iglesia del Carmen | Cristo de la Sangre (Nicolás de Bussy), Hijas de Jerusalén (González Moreno), Penas (Hernández Navarro).\n"
    "- Refugio / Silencio (Jueves Santo): Sede San Lorenzo | Cristo del Refugio.\n"
    "- Moraos / Jesús Nazareno (Viernes Santo mañana): Sede Iglesia de Jesús (Museo Salzillo) | Santa Cena, Oración en el Huerto, Prendimiento, Azotes, Verónica, Caída, San Juan y Dolorosa (Francisco Salzillo).\n"
    "- Misericordia (Viernes Santo tarde): Sede San Esteban | Cristo de la Misericordia (Domingo Beltrán), Madre de Misericordia (Sánchez Lozano).\n"
    "- Servitas / Santo Sepulcro (Viernes Santo noche): Sede San Bartolomé | Angustias (Salzillo), Santo Sepulcro (González Moreno).\n"
    "- Yacente (Sábado Santo): Sede San Juan de Dios | Cristo Yacente (Diego de Ayala).\n"
    "- Resucitado (Domingo de Resurrección): Sede Santa Eulalia | Resucitado (José Planes), Virgen Gloriosa (Sánchez Lozano)."
)

COFRADIAS_COMPETIDORAS_MURCIA = (
    "moraos", "coloraos", "colorados", "santo sepulcro", "sepulcro",
    "rescate", "esperanza", "perdon", "perdón", "amparo", "silencio", "refugio",
    "yacente", "resucitado", "servitas", "caridad", "salud", "misericordia",
    "angustias", "gran poder", "cristo de la sangre", "preciosísima sangre",
)

TEMPLOS_COMPETIDORES_MURCIA = (
    "iglesia del carmen", "parroquia del carmen", "del carmen murcia",
    "iglesia de san nicolás", "iglesia de san nicolas",
    "iglesia de santa catalina", "iglesia de san esteban",
    "iglesia de san antolín", "iglesia de san antolin",
    "iglesia de san bartolomé", "iglesia de san bartolome",
    "iglesia de santa eulalia", "iglesia de san lorenzo",
    "iglesia de san pedro", "iglesia de san juan",
    "iglesia de jesús", "museo salzillo",
)

STOPWORDS_BUSQUEDA = ev.STOPWORDS_ES | {
    "cofradia", "cofradía", "hermandad", "cristo", "santisimo", "santísimo",
    "nuestro", "padre", "jesus", "jesús", "virgen", "maria", "maría",
    "diario", "periodico", "periódico", "hemeroteca", "portada", "fachada",
    "templo", "parroquia", "antigua", "antiguo", "ciudad", "procesion", "procesión",
    "obra", "talla", "escultor", "escultura", "sede", "nicolas", "nicolás",
    "bussy", "salzillo", "arturo", "serra", "hernandez", "hernández", "navarro",
}

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
sheets_svc = build("sheets", "v4", credentials=creds)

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
            "Estado", "Reel_File_Id", "Reel_Url", "Fecha_Actualizacion", "Instrucciones_Extra"
        ]]
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{PESTANA_REELS}'!A1:Q1",
            valueInputOption="USER_ENTERED",
            body={"values": cabecera},
        ).execute()
    else:
        try:
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_REELS}'!Q1",
                valueInputOption="USER_ENTERED",
                body={"values": [["Instrucciones_Extra"]]},
            ).execute()
        except Exception:
            pass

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
        return page.render(scale=2.5).to_pil().convert("RGB")
    return Image.open(io.BytesIO(contenido)).convert("RGBA")

def subir_archivo_generico_a_drive(data_bytes: bytes, folder_id: str, filename: str, mime_type: str) -> dict:
    if not DRIVE_UPLOAD_URL:
        raise RuntimeError("Falta DRIVE_UPLOAD_URL en GitHub Secrets.")
    b64 = base64.b64encode(data_bytes).decode("utf-8")
    payload = {
        "folderId": folder_id or "HISTORIAS_IG",
        "fileName": filename,
        "mimeType": mime_type,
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
                    raise RuntimeError("Error en Apps Script: " + data["error"])
                return data
    elif r.status_code == 200 and r.text.strip().startswith("{"):
        data = r.json()
        if data.get("error"):
            raise RuntimeError("Error en Apps Script: " + data["error"])
        return data

    time.sleep(2.0)
    r_find = requests.get(
        DRIVE_UPLOAD_URL,
        params={"buscarArchivo": filename, "folderId": folder_id or ""},
        timeout=20,
    )
    if r_find.status_code == 200 and r_find.text.strip().startswith("{"):
        data_find = r_find.json()
        if data_find.get("id"):
            return data_find

    raise RuntimeError(f"Error subiendo archivo a Drive (HTTP {r.status_code}): {r.text[:250]}")

def subir_video_a_drive(mp4_bytes: bytes, folder_id: str, filename: str) -> dict:
    if len(mp4_bytes) > 3_400_000:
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
        finally:
            if p_in and os.path.exists(p_in): os.remove(p_in)
            if p_out and os.path.exists(p_out): os.remove(p_out)

    return subir_archivo_generico_a_drive(mp4_bytes, folder_id, filename, "video/mp4")

def actualizar_fila_reel(fila: int, estado: str, reel_id: str = "", reel_url: str = ""):
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID,
        range=f"'{PESTANA_REELS}'!M{fila}:P{fila}",
        valueInputOption="USER_ENTERED",
        body={"values": [[estado, reel_id, reel_url, ahora]]},
    ).execute()

def obtener_audio_marcha(tmp_dir: str) -> tuple[str, int]:
    if os.path.isdir("musica"):
        locales = [os.path.join("musica", f) for f in os.listdir("musica") if f.lower().endswith((".mp3", ".ogg", ".wav", ".m4a"))]
        if locales:
            elegido = random.choice(locales)
            return elegido, 0

    candidatas = list(MARCHAS_LIBRES)
    random.shuffle(candidatas)
    for nombre, url, start_sec in candidatas:
        dest = os.path.join(tmp_dir, nombre)
        for metodo in ("requests", "curl_cffi"):
            try:
                r = requests.get(url, headers=ev.WIKIMEDIA_HEADERS, timeout=30, allow_redirects=True) if metodo == "requests" else cffi_requests.get(url, headers=ev.WIKIMEDIA_HEADERS, impersonate="chrome", timeout=30)
                if r.status_code == 200 and len(r.content) > 50_000:
                    with open(dest, "wb") as f:
                        f.write(r.content)
                    return dest, start_sec
            except Exception:
                pass
    return "", 0

# --- 2. SÍNTESIS DE VOZ Y SUBTÍTULOS WHISPER ---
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
    estilo_doc = (
        "Mature adult male Spanish documentary narrator from Spain (authentic European Castilian accent). "
        "Deep warm baritone voice, natural breathing, solemn, authoritative historical storytelling, clear diction."
    )
    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options={"api_version": "v1beta", "timeout": 60_000})
        for mod in MODELOS_GEMINI_TTS:
            try:
                sc = types.SpeechConfig(
                    voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")),
                    language_code="es-ES"
                )
                resp = client.models.generate_content(
                    model=mod,
                    contents=[{"role": "user", "parts": [{"text": texto, "speech_metadata": {"style": estilo_doc}}]}],
                    config=types.GenerateContentConfig(response_modalities=["AUDIO"], speech_config=sc),
                )
                for cand in (getattr(resp, "candidates", None) or []):
                    for part in (getattr(getattr(cand, "content", None), "parts", None) or []):
                        inl = getattr(part, "inline_data", None)
                        if inl and getattr(inl, "data", None):
                            pw = _guardar_bytes_audio_a_mp3(bytes(inl.data), path_mp3)
                            print(f"   -> Voz realista generada con {mod} (Charon es-ES)")
                            return True, pw
            except Exception as e:
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    break
    return False, ""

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

def _alinear_guion_con_timestamps(texto: str, eventos_raw: list, duracion: float) -> list:
    orig_words = [w for w in texto.split() if w.strip()]
    n = len(orig_words)
    if n == 0:
        return []

    def _norm_w(w: str) -> str:
        return re.sub(r"[^\wáéíóúüñ]", "", w.lower())

    pesos = [max(2.0, float(len(_norm_w(w)) or 2) + (1.4 if w.endswith((".", "!", "?")) else (0.7 if w.endswith((",", ";", ":")) else 0.0))) for w in orig_words]
    t0 = max(0.0, eventos_raw[0][0] if eventos_raw else 0.05)
    t1 = min(duracion, max(eventos_raw[-1][1] if eventos_raw else duracion - 0.08, duracion * 0.90))
    span = max(1.0, t1 - t0)
    tot_w = sum(pesos) or 1.0
    word_times = []
    cur_t = t0
    for idx_w in range(n):
        dw = span * (pesos[idx_w] / tot_w)
        word_times.append((cur_t, cur_t + dw))
        cur_t += dw

    bloques = []
    grupo_w, grupo_t = [], []
    for w, (ws, we) in zip(orig_words, word_times):
        grupo_w.append(w)
        grupo_t.append((ws, we))
        linea_actual = " ".join(grupo_w)
        corta_puntuacion = w.endswith((".", ",", ";", ":", "!", "?")) and len(grupo_w) >= 2
        if len(grupo_w) >= 5 or len(linea_actual) >= 34 or corta_puntuacion:
            bloques.append([grupo_t[0][0] + 0.25, grupo_t[-1][1] + 0.25, linea_actual])
            grupo_w, grupo_t = [], []
    if grupo_w:
        bloques.append([grupo_t[0][0] + 0.25, max(grupo_t[-1][1] + 0.25, duracion + 0.25), " ".join(grupo_w)])

    return [(b[0], b[1], b[2]) for b in bloques]

def generar_audio_solo(texto: str, path_mp3: str) -> float:
    ok_gemini, path_wav_tmp = False, ""
    try:
        ok_gemini, path_wav_tmp = _sintetizar_gemini_tts(texto, path_mp3)
    except Exception:
        pass
    if ok_gemini and path_wav_tmp and os.path.exists(path_wav_tmp):
        try: os.remove(path_wav_tmp)
        except Exception: pass
    elif not ok_gemini:
        asyncio.run(_sintetizar_edge_tts(texto, path_mp3))
    return obtener_duracion_audio(path_mp3)

def generar_audio_y_srt(texto: str, path_mp3: str, path_srt: str, path_ass: str = "") -> float:
    ok_gemini, path_wav_tmp = False, ""
    try:
        ok_gemini, path_wav_tmp = _sintetizar_gemini_tts(texto, path_mp3)
    except Exception:
        pass

    eventos = []
    if ok_gemini:
        if WhisperModel is not None:
            try:
                model = WhisperModel("base", device="cpu", compute_type="int8")
                segs, _ = model.transcribe(path_wav_tmp or path_mp3, language="es", word_timestamps=True)
                for s in segs:
                    for w in (getattr(s, "words", None) or []):
                        if (w.word or "").strip():
                            eventos.append((float(w.start), float(w.end), w.word.strip()))
            except Exception:
                pass
        if path_wav_tmp and os.path.exists(path_wav_tmp):
            try: os.remove(path_wav_tmp)
            except Exception: pass
    else:
        eventos = asyncio.run(_sintetizar_edge_tts(texto, path_mp3))

    duracion = obtener_duracion_audio(path_mp3)
    bloques = _alinear_guion_con_timestamps(texto, eventos, duracion)

    with open(path_srt, "w", encoding="utf-8") as f_srt:
        for i, (ini, fin, txt) in enumerate(bloques, 1):
            f_srt.write(f"{i}\n{_formato_tiempo_srt(ini)} --> {_formato_tiempo_srt(fin)}\n{txt}\n\n")

    if path_ass:
        ass_header = (
            "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Liberation Serif,42,&H00F5F0E6,&H000000FF,&H00140E0C,&HBB140E0C,1,0,0,0,100,100,0,0,4,14,0,2,65,65,335,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        )
        with open(path_ass, "w", encoding="utf-8") as f_ass:
            f_ass.write(ass_header)
            for ini, fin, txt in bloques:
                txt_clean = txt.replace("\n", " ").replace("{", "(").replace("}", ")")
                f_ass.write(f"Dialogue: 0,{_formato_tiempo_ass(ini)},{_formato_tiempo_ass(fin)},Default,,0,0,0,,{txt_clean}\n")

    return duracion

def _leer_bloques_srt(path_srt: str) -> list:
    bloques = []
    if not os.path.exists(path_srt):
        return bloques
    with open(path_srt, "r", encoding="utf-8") as f:
        contenido = f.read().strip()
    for bloque in re.split(r"\n\s*\n", contenido):
        lineas = [l.strip() for l in bloque.splitlines() if l.strip()]
        if len(lineas) < 3:
            continue
        m = re.match(r"(\d+):(\d+):(\d+),(\d+)\s*-->\s*(\d+):(\d+):(\d+),(\d+)", lineas[1])
        if not m:
            continue
        h1, m1, s1, ms1, h2, m2, s2, ms2 = [int(x) for x in m.groups()]
        st = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0
        en = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0
        bloques.append({"start": round(st, 3), "end": round(en, 3), "text": " ".join(lineas[2:])})
    return bloques

# --- 3. REDACCIÓN Y VERIFICACIÓN HISTÓRICA ---
def _llamar_ia_guion(prompt: str, temp: float = 0.05) -> str:
    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=20_000))
        for mod in MODELOS_GEMINI:
            try:
                resp = client.models.generate_content(
                    model=mod, contents=prompt, config=types.GenerateContentConfig(temperature=temp)
                )
                if resp.text and len(resp.text.strip()) > 30:
                    return resp.text.strip()
            except Exception:
                pass
    if GROQ_API_KEY:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={"model": "openai/gpt-oss-120b", "messages": [{"role": "user", "content": prompt}], "temperature": temp, "max_tokens": 1100},
                timeout=20,
            )
            if r.status_code == 200:
                txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
                if len(txt) > 30: return txt
        except Exception:
            pass
    return ""

def _verificar_datos_correccion_ia(cofradia: str, correcciones: str) -> str:
    if not correcciones: return ""
    prompt_fact = (
        f"Eres un historiador riguroso de la Semana Santa de Murcia.\n"
        f"Cofradía / Contexto: {cofradia}\n{GUIA_COFRADIAS_MURCIA}\n\n"
        f"El editor ha pedido esta verificación/corrección histórica:\n'{correcciones}'\n\n"
        f"Investiga y responde en máximo 60 palabras EXACTAS los datos verificados (cofradía correcta, año real del paso o escultor), sin adornos."
    )
    for k in GEMINI_KEYS[:1]:
        for mod in ("gemini-3.5-flash-lite", "gemini-3.8-flash"):
            try:
                client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=18_000))
                resp = client.models.generate_content(
                    model=mod, contents=prompt_fact,
                    config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())], temperature=0.0)
                )
                if resp.text and len(resp.text.strip()) > 15:
                    return resp.text.strip()
            except Exception:
                pass
    return _llamar_ia_guion(prompt_fact, temp=0.0)

def generar_guion_locucion(
    cofradia: str, periodico: str, fecha_doc: str, laminas: list, caption: str,
    palabras_objetivo: str = "55 y 68 palabras exactas", max_palabras_tope: int = 74,
    foco: str = "", correcciones: str = "", datos_verificados: str = ""
) -> str:
    resumen_laminas = [f"Lámina {i+1}: {str(l.get('titulo','')).strip()}. {str(l.get('cuerpo','')).strip()}" for i, l in enumerate(laminas) if l]
    base_editorial = ("\n".join(resumen_laminas)[:4200] + ("\n\nCAPTION:\n" + (caption or "").strip()[:1400])).strip()
    tema_eff = foco or cofradia

    bloque_corr = ""
    if correcciones or datos_verificados:
        bloque_corr = f"\n=== CORRECCIONES DEL EDITOR ===\nPetición: {correcciones}\nDato verificado: {datos_verificados}\n"

    prompt = (
        f"Eres el narrador documental de 'Las Correlativas Murcianas'. "
        f"Redacta un RESUMEN ágil y solemne para locutar un Reel sobre '{tema_eff}' ({periodico}, {fecha_doc}) "
        f"de entre {palabras_objetivo}.\n{bloque_corr}\n"
        f"REGLAS INQUEBRANTABLES: Céntrate SOLO en '{tema_eff}'. Cero invención. "
        f"Usa estantes (nunca costaleros), cabo de varas (nunca capataz). Termina invitando a comentar ARCHIVO.\n\n"
        f"DOCUMENTO:\n{base_editorial}"
    )
    guion = _llamar_ia_guion(prompt, temp=0.05)
    if not guion:
        guion = " ".join(f"{str(l.get('titulo','')).strip()}. {str(l.get('cuerpo','')).strip()}" for l in laminas[:3])

    pal = re.sub(r"[*_#\[\]@]", "", guion).strip().split()
    if len(pal) > max_palabras_tope:
        sub = " ".join(pal[:max_palabras_tope])
        corte = max(sub.rfind(". "), sub.rfind("! "), sub.rfind("? "))
        guion = sub[:corte+1].strip() if corte > len(sub)*0.55 else sub.rstrip(",;: ") + "."
    if "archivo" not in guion.lower():
        guion += " Comenta ARCHIVO para recibir el documento original."
    return guion

# --- 4. FORMATOS CLÁSICOS (1, 2, 3, 4) ---
def _construir_filtro_audio_mezcla(idx_voz: int, idx_marcha: int | None, dur_total: float, idx_campana: int | None = None) -> str:
    if idx_campana is not None and idx_marcha is not None:
        fade_st = max(0.5, dur_total - 1.8)
        return (
            f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,adelay=250|250,apad,atrim=0:{dur_total:.2f},volume=1.25[voz];"
            f"[{idx_marcha}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{dur_total:.2f},afade=t=in:st=0:d=0.8,afade=t=out:st={fade_st:.2f}:d=1.8,volume=0.20[mar];"
            f"[{idx_campana}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,apad,atrim=0:{dur_total:.2f},volume=0.22[cam];"
            f"[voz][mar][cam]amix=inputs=3:duration=longest:dropout_transition=0,volume=2.0[aout]"
        )
    if idx_marcha is not None:
        fade_st = max(0.5, dur_total - 1.8)
        return (
            f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,adelay=250|250,apad,atrim=0:{dur_total:.2f},volume=1.25[voz];"
            f"[{idx_marcha}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{dur_total:.2f},afade=t=in:st=0:d=0.8,afade=t=out:st={fade_st:.2f}:d=1.8,volume=0.20[mar];"
            f"[voz][mar]amix=inputs=2:duration=longest:dropout_transition=0,volume=2.0[aout]"
        )
    return f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,adelay=250|250,apad,atrim=0:{dur_total:.2f}[aout]"

def construir_clip_mixto_1x1(tmp_dir, lam_img, es_portada, audio_path, audio_start, out_mp4, path_voz_mp3="", dur_voz=0.0):
    dur = max(5.0 if es_portada else 6.5, dur_voz + 1.4) if (path_voz_mp3 and dur_voz > 0) else (5.0 if es_portada else 6.5)
    frames = int(math.ceil(dur * 30))
    png_path = os.path.join(tmp_dir, f"mix_{'1' if es_portada else 'fin'}.png")
    lam_img.convert("RGB").resize((1080, 1080), Image.Resampling.LANCZOS).save(png_path, quality=95)
    zp = f"z='1.0+0.16*(on/{frames})':x='(iw-iw/zoom)*0.45':y='(ih-ih/zoom)*0.22'" if es_portada else f"z='1.0+0.24*(on/{frames})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.48'"
    vf = f"scale=2160:2160,zoompan={zp}:d={frames}:s=1080x1080:fps=30,format=yuv420p"

    inputs = ["-loop", "1", "-i", png_path]
    idx_v = None
    if path_voz_mp3 and os.path.exists(path_voz_mp3):
        inputs.extend(["-i", path_voz_mp3])
        idx_v = 1
    idx_m = None
    if audio_path:
        inputs.extend(["-ss", str(audio_start), "-i", audio_path])
        idx_m = len(inputs) // 2 - 1

    af = _construir_filtro_audio_mezcla(idx_v if idx_v else 0, idx_m, dur)
    subprocess.run(
        ["ffmpeg", "-y"] + inputs + [
            "-filter_complex", f"[0:v]{vf}[vout];{af}", "-map", "[vout]", "-map", "[aout]",
            "-t", f"{dur:.2f}", "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
            "-c:a", "aac", "-ar", "48000", "-b:a", "96k", "-movflags", "+faststart", out_mp4
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )

def construir_reel_carrusel(tmp_dir, lamina_imgs, logo_img, escudo_img, cofradia, periodico, fecha_doc, path_mp3, path_srt, dur_audio, audio_marcha, marcha_start, out_mp4):
    n = len(lamina_imgs)
    dur_total = min(88.0, max(dur_audio + 2.2, 16.0))
    trans_dur = 0.40 if n > 1 else 0.0
    dur_clip = (dur_total + (n - 1) * trans_dur) / n
    frames_clip = max(66, int(math.ceil(dur_clip * 30.0)))
    clips = []

    for idx, lam in enumerate(lamina_imgs):
        ov = Image.new("RGBA", (1080, 1920), "#F4EFE6")
        draw = ImageDraw.Draw(ov)
        draw.rectangle([(40, 40), (1040, 1880)], outline="#6E2625", width=4)
        draw.text((88, 92), "LAS CORRELATIVAS MURCIANAS  •  REEL", fill="#5A4A42", font=ev.cargar_fuente(ev.FONT_SERIF_BOLD, 24))
        draw.text((88, 152), (cofradia or "MURCIA").upper()[:36], fill="#6A1B1A", font=ev.cargar_fuente(ev.FONT_SERIF_BOLD, 34))
        if logo_img:
            resized_logo = logo_img.resize((120, 120), Image.Resampling.LANCZOS)
            ov.paste(resized_logo, (868, 70), resized_logo)
        if escudo_img:
            resized_esc = escudo_img.resize((86, 86), Image.Resampling.LANCZOS)
            ov.paste(resized_esc, (82, 1756), resized_esc)

        ov_p = os.path.join(tmp_dir, f"ov_{idx:02d}.png")
        ov.save(ov_p)
        sl_p = os.path.join(tmp_dir, f"lam_{idx:02d}.png")
        lam.convert("RGB").save(sl_p, quality=95)

        zp = f"z='1.0+0.18*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.3'"
        clip_p = os.path.join(tmp_dir, f"c_{idx:02d}.mp4")
        vf = f"[0:v]scale=2160:2160,zoompan={zp}:d={frames_clip}:s=980x980:fps=30[slide];color=c=#F4EFE6:s=1080x1920:d={dur_clip:.3f}:r=30[base];[base][slide]overlay=50:278[ws];[ws][1:v]overlay=0:0,format=yuv420p[v]"
        subprocess.run(["ffmpeg", "-y", "-loop", "1", "-i", sl_p, "-i", ov_p, "-filter_complex", vf, "-map", "[v]", "-t", f"{dur_clip:.3f}", "-r", "30", "-c:v", "libx264", "-crf", "23", clip_p], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        clips.append(clip_p)

    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F5F0E6,BackColour=&HAA1D1D1D,BorderStyle=4,Outline=0,Shadow=0,MarginV=125,Alignment=2"
    inputs = []
    for c in clips: inputs.extend(["-i", c])
    inputs.extend(["-i", path_mp3])
    idx_v = len(clips)
    idx_m = None
    if audio_marcha:
        inputs.extend(["-ss", str(marcha_start), "-i", audio_marcha])
        idx_m = len(clips) + 1

    partes = [f"[{i}:v]settb=AVTB[s{i}]" for i in range(len(clips))]
    prev = "s0"
    for k in range(len(clips) - 1):
        off = max(0.2, (k + 1) * (dur_clip - trans_dur))
        out_lbl = f"xf{k}"
        partes.append(f"[{prev}][s{k + 1}]xfade=transition=dissolve:duration={trans_dur:.2f}:offset={off:.3f}[{out_lbl}]")
        prev = out_lbl
    partes.append(f"[{prev}]subtitles='{srt_esc}':force_style='{estilo}'[vout]")

    af = _construir_filtro_audio_mezcla(idx_v, idx_m, dur_total)
    subprocess.run(["ffmpeg", "-y"] + inputs + ["-filter_complex", f"{';'.join(partes)};{af}", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-c:v", "libx264", "-crf", "26", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", out_mp4], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def construir_reel_periodico(tmp_dir, orig_img, logo_img, escudo_img, cofradia, periodico, fecha_doc, path_mp3, path_srt, dur_audio, audio_marcha, marcha_start, out_mp4):
    dur_total = min(88.0, max(dur_audio + 2.2, 16.0))
    total_frames = int(math.ceil(dur_total * 30)) + 2

    ov = Image.new("RGBA", (1080, 1920), "#F4EFE6")
    draw = ImageDraw.Draw(ov)
    draw.rectangle([(42, 42), (1038, 1878)], outline="#6E2625", width=4)
    draw.text((88, 92), "LAS CORRELATIVAS MURCIANAS  •  HEMEROTECA", fill="#5A4A42", font=ev.cargar_fuente(ev.FONT_SERIF_BOLD, 24))
    draw.text((88, 152), (cofradia or "MURCIA").upper()[:36], fill="#6A1B1A", font=ev.cargar_fuente(ev.FONT_SERIF_BOLD, 34))
    if logo_img:
        resized_logo = logo_img.resize((120, 120), Image.Resampling.LANCZOS)
        ov.paste(resized_logo, (868, 70), resized_logo)
    if escudo_img:
        resized_esc = escudo_img.resize((86, 86), Image.Resampling.LANCZOS)
        ov.paste(resized_esc, (82, 1756), resized_esc)

    ov_p = os.path.join(tmp_dir, "ov_p.png")
    ov.save(ov_p)

    paper = Image.new("RGB", (1880, 2200), "#EAE4D8")
    orig_rgb = orig_img.convert("RGB")
    ratio = orig_rgb.width / orig_rgb.height
    pw = min(1820, int(2140 * ratio))
    ph = int(pw / ratio)
    paper.paste(orig_rgb.resize((pw, ph), Image.Resampling.LANCZOS), ((1880 - pw) // 2, (2200 - ph) // 2))
    p_hd = os.path.join(tmp_dir, "per_hd.png")
    paper.save(p_hd, quality=95)

    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F5F0E6,BackColour=&HAA1D1D1D,BorderStyle=4,Outline=0,Shadow=0,MarginV=125,Alignment=2"
    vf = f"[0:v]scale=2820:3300,zoompan=z='1.0+0.55*(on/{total_frames})':x='(iw-iw/zoom)*(0.5+0.1*sin(on/80))':y='(ih-ih/zoom)*(0.15+0.6*(on/{total_frames}))':d={total_frames}:s=940x1100:fps=30[paper];color=c=#F4EFE6:s=1080x1920:d={dur_total+0.2:.2f}:r=30[b];[b][paper]overlay=70:285[wp];[wp][1:v]overlay=0:0,subtitles='{srt_esc}':force_style='{estilo}'[vout]"

    inputs = ["-loop", "1", "-i", p_hd, "-i", ov_p, "-i", path_mp3]
    idx_m = None
    if audio_marcha:
        inputs.extend(["-ss", str(marcha_start), "-i", audio_marcha])
        idx_m = 3

    af = _construir_filtro_audio_mezcla(2, idx_m, dur_total)
    subprocess.run(["ffmpeg", "-y"] + inputs + ["-filter_complex", f"{vf};{af}", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-c:v", "libx264", "-crf", "26", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", out_mp4], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

# --- 5. RESOLUTOR DE IMÁGENES / ESCENAS Y DOCUMENTAL TV ---
def _resolver_escenas_hibridas(escenas_custom: list, sb_dibujos: list, cofradia: str, periodico: str, fecha_doc: str, laminas_texto: list, lamina_imgs: list, orig_img: Image.Image | None, job_dir: str) -> list[dict]:
    escenas_out = []
    fuentes_laminas = lamina_imgs[:-1] if len(lamina_imgs) > 1 else lamina_imgs

    for idx in range(3):
        custom_item = escenas_custom[idx] if (idx < len(escenas_custom) and isinstance(escenas_custom[idx], dict)) else {}
        file_id = custom_item.get("fileId", "").strip()
        query_override = custom_item.get("query", "").strip()

        im_res = None
        tit_res = (custom_item.get("titulo") or query_override or cofradia)[:70]
        cita_res = ""

        # 1. Si el editor subió foto manual directamente desde la app
        if file_id:
            b_custom = descargar_drive_por_id(file_id)
            if b_custom:
                try:
                    im_res = bytes_a_imagen_pil(b_custom).convert("RGB")
                    print(f"   -> Escena {idx+1}: Usando fotografía manual subida por el editor.")
                except Exception:
                    im_res = None

        # 2. Si el editor especificó una búsqueda exacta
        if im_res is None and query_override:
            im_res = ch.buscar_foto_cine_huerta_afinado(
                {"descargar_drive_por_id": descargar_drive_por_id, "queries_cortas_limpias": ch.ev.STOPWORDS_ES, "buscar_bing_images_directo": lambda q, e, c, u: [], "buscar_paginas_google_y_ddg": lambda q, e, c: [], "extraer_imagenes_de_pagina": lambda u, t, e, q, c, s: [], "buscar_wikipedia_es_fotos": lambda q, e, c, u: [], "es_duplicada_visual": lambda i, f: False, "firma_visual_img": lambda i: np.zeros(24), "GEMINI_KEYS": GEMINI_KEYS, "GROQ_API_KEY": GROQ_API_KEY, "parsear_json_vision": lambda t: None},
                query_override, query_override, "paso_cofradia", cofradia, f"{cofradia} {periodico} {fecha_doc}", set(), []
            )

        # 3. Respaldo en láminas del carrusel si no se encontró
        if im_res is None and idx < len(fuentes_laminas):
            im_res = fuentes_laminas[idx].convert("RGB")
            txt_obj = laminas_texto[idx] if (idx < len(laminas_texto) and isinstance(laminas_texto[idx], dict)) else {}
            tit_res = str(txt_obj.get("titulo") or tit_res)[:70]
            m_c = re.search(r"«([^»]{12,130})»", str(txt_obj.get("cuerpo") or ""))
            if m_c: cita_res = f"«{m_c.group(1)}»"

        if im_res is not None:
            fname = f"scene_{idx}.jpg"
            im_res.save(os.path.join(job_dir, fname), quality=92)
            escenas_out.append({"imgSrc": f"job/{fname}", "titulo": tit_res, "cita": cita_res})

    if not escenas_out and orig_img:
        fname = "orig_fallback.jpg"
        orig_img.convert("RGB").save(os.path.join(job_dir, fname), quality=92)
        escenas_out.append({"imgSrc": f"job/{fname}", "titulo": cofradia, "cita": ""})

    return escenas_out

def construir_reel_documental_tv(tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img, cofradia, periodico, fecha_doc, texto_locucion, laminas_texto, path_mp3, path_srt, dur_audio, audio_marcha, marcha_start, out_mp4, folder_id="", escenas_custom=None):
    remotion_dir = os.path.abspath("remotion_tv")
    if not os.path.isfile(os.path.join(remotion_dir, "package.json")):
        raise RuntimeError("Falta remotion_tv en el repositorio.")

    dur_total = min(88.0, max(dur_audio + 2.4, 18.0))
    total_frames = int(math.ceil(dur_total * 30))
    anio_doc = ev.extraer_anio_documento(fecha_doc, cofradia, laminas_texto)
    epoca = ev.obtener_perfil_epoca(anio_doc)

    job_dir = os.path.join(remotion_dir, "public", "job")
    if os.path.exists(job_dir): shutil.rmtree(job_dir, ignore_errors=True)
    os.makedirs(job_dir, exist_ok=True)

    torre_pil = ch.descargar_torre_catedral_murcia()
    room_pil, _ = ch.obtener_o_generar_escenario_huerta_tv(
        {"sheets_svc": sheets_svc, "SHEET_ID": SHEET_ID, "DRIVE_UPLOAD_URL": DRIVE_UPLOAD_URL, "descargar_drive_por_id": descargar_drive_por_id, "bytes_a_imagen_pil": bytes_a_imagen_pil, "generar_imagen_ia_gratis": lambda p, w, h, s: None, "llamar_hf_space_wan_i2v": lambda r, p, t, e: "", "subir_video_a_drive": lambda b, f, n: {}, "subir_archivo_generico_a_drive": lambda b, f, n, m: {}},
        torre_pil, cofradia, tmp_dir, folder_id
    )

    estudio_src = ""
    if room_pil is not None:
        room_pil.convert("RGB").save(os.path.join(job_dir, "estudio.jpg"), quality=90)
        estudio_src = "job/estudio.jpg"

    torre_src = ""
    if torre_pil is not None:
        torre_pil.convert("RGB").save(os.path.join(job_dir, "torre.jpg"), quality=88)
        torre_src = "job/torre.jpg"

    logo_src = ""
    if logo_img:
        logo_img.save(os.path.join(job_dir, "logo.png"))
        logo_src = "job/logo.png"

    escudo_src = ""
    if escudo_img:
        escudo_img.save(os.path.join(job_dir, "escudo.png"))
        escudo_src = "job/escudo.png"

    orig_src = ""
    if orig_img:
        orig_img.convert("RGB").save(os.path.join(job_dir, "orig.jpg"), quality=92)
        orig_src = "job/orig.jpg"

    escenas = _resolver_escenas_hibridas(escenas_custom or [], [], cofradia, periodico, fecha_doc, laminas_texto, lamina_imgs, orig_img, job_dir)
    titular_portada = str(laminas_texto[0].get("titulo") or cofradia).strip() if (laminas_texto and isinstance(laminas_texto[0], dict)) else cofradia

    props = {
        "durationInFrames": total_frames, "cofradia": cofradia, "periodico": periodico, "fechaDoc": fecha_doc,
        "anio": anio_doc, "epocaNombre": epoca.get("nombre", ""), "titular": titular_portada,
        "logoSrc": logo_src, "escudoSrc": escudo_src, "origSrc": orig_src,
        "estudioSrc": estudio_src, "ambienteImgSrc": estudio_src, "ambienteVideoSrc": "", "ambienteFrames": 150,
        "torreSrc": torre_src, "escenas": escenas, "subtitulos": _leer_bloques_srt(path_srt)
    }

    with open(os.path.join(remotion_dir, "props.json"), "w", encoding="utf-8") as fp:
        json.dump(props, fp, ensure_ascii=False)

    raw_mp4 = os.path.join(tmp_dir, "remotion_raw.mp4")
    print(f"   -> Renderizando Documental TV Remotion ({total_frames} frames)...")
    subprocess.run(["npx", "remotion", "render", "src/index.ts", "DocumentalTV", raw_mp4, "--props=./props.json"], cwd=remotion_dir, check=True)

    inputs = ["-i", raw_mp4, "-i", path_mp3]
    idx_m = None
    if audio_marcha:
        inputs.extend(["-ss", str(marcha_start), "-i", audio_marcha])
        idx_m = 2

    af = _construir_filtro_audio_mezcla(1, idx_m, dur_total)
    subprocess.run(["ffmpeg", "-y"] + inputs + ["-filter_complex", af, "-map", "0:v", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-c:v", "copy", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", out_mp4], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    shutil.rmtree(job_dir, ignore_errors=True)

# --- 6. PROCESADOR PRINCIPAL DE TRABAJOS EN COLA ---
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
    extra_raw = row[16] if len(row) > 16 else ""

    extra_obj = json.loads(extra_raw) if extra_raw.strip().startswith("{") else {}
    foco_extra = extra_obj.get("foco", "").strip()
    correcciones = extra_obj.get("correcciones", "").strip()
    locucion_manual = extra_obj.get("locucionManual", "").strip()
    escenas_custom = extra_obj.get("escenasPersonalizadas", [])

    cofradia_eff = foco_extra or cofradia
    datos_verificados = _verificar_datos_correccion_ia(cofradia_eff, correcciones)

    print(f"\n-> Procesando {id_reel} | Modo: {modo} | Cofradía: {cofradia_eff}")
    actualizar_fila_reel(fila, "PROCESANDO")

    laminas_texto = json.loads(guion_json or "[]")
    file_ids = json.loads(file_ids_json or "[]")

    with tempfile.TemporaryDirectory() as tmp_dir:
        audio_m, start_m = obtener_audio_marcha(tmp_dir)

        # 1. Modo Carrusel Mixto (Clips 1:1)
        if modo == "MIXTO":
            if len(file_ids) < 2:
                raise RuntimeError("Se necesitan al menos 2 láminas para el Carrusel Mixto.")
            b_first = descargar_drive_por_id(file_ids[0])
            b_last = descargar_drive_por_id(file_ids[-1])
            im_first = bytes_a_imagen_pil(b_first)
            im_last = bytes_a_imagen_pil(b_last)

            tit_p = laminas_texto[0].get("titulo", "") if (laminas_texto and isinstance(laminas_texto[0], dict)) else cofradia_eff
            v_p1 = os.path.join(tmp_dir, "v1.mp3")
            v_p2 = os.path.join(tmp_dir, "v2.mp3")
            d1 = generar_audio_solo(tit_p, v_p1)
            d2 = generar_audio_solo("¿Quieres ver el documento histórico original completo? Comenta la palabra ARCHIVO y te lo enviamos por mensaje privado.", v_p2)

            out_first = os.path.join(tmp_dir, "m1.mp4")
            out_last = os.path.join(tmp_dir, "m2.mp4")
            construir_clip_mixto_1x1(tmp_dir, im_first, True, audio_m, start_m, out_first, v_p1, d1)
            construir_clip_mixto_1x1(tmp_dir, im_last, False, audio_m, start_m + 5, out_last, v_p2, d2)

            with open(out_first, "rb") as f1, open(out_last, "rb") as f2:
                r1 = subir_video_a_drive(f1.read(), folder_id, f"mixto_portada_{int(time.time())}.mp4")
                r2 = subir_video_a_drive(f2.read(), folder_id, f"mixto_final_{int(time.time())}.mp4")

            mix_ids = json.dumps({"vidFirst": r1.get("id",""), "vidLast": r2.get("id","")})
            actualizar_fila_reel(fila, "LISTO", mix_ids, r1.get("url",""))
            return

        # 2. Locución: Si el editor la escribió/editó en la app, se respeta al 100%
        if locucion_manual:
            texto_locucion = locucion_manual
            print(f"   -> Usando locución EDITADA por el editor ({len(texto_locucion.split())} palabras).")
        else:
            obj_pal = "95 y 112 palabras exactas" if modo in ("CRONICA_HUERTA", "DOCUMENTAL_TV", "CINE_HUERTA") else "55 y 68 palabras exactas"
            tope_pal = 118 if modo in ("CRONICA_HUERTA", "DOCUMENTAL_TV", "CINE_HUERTA") else 74
            texto_locucion = generar_guion_locucion(
                cofradia_eff, periodico, fecha_doc, laminas_texto, caption,
                palabras_objetivo=obj_pal, max_palabras_tope=tope_pal,
                foco=foco_extra, correcciones=correcciones, datos_verificados=datos_verificados
            )

        path_mp3 = os.path.join(tmp_dir, "voz.mp3")
        path_srt = os.path.join(tmp_dir, "subs.srt")
        path_ass = os.path.join(tmp_dir, "subs.ass")
        dur_audio = generar_audio_y_srt(texto_locucion, path_mp3, path_srt, path_ass)

        logo_img = bytes_a_imagen_pil(descargar_drive_por_id(logo_id)) if logo_id else None
        escudo_img = bytes_a_imagen_pil(descargar_drive_por_id(escudo_id)) if escudo_id else None
        orig_bytes = descargar_drive_por_id(orig_id) if orig_id else None
        orig_img = bytes_a_imagen_pil(orig_bytes) if orig_bytes else None

        lamina_imgs = [bytes_a_imagen_pil(descargar_drive_por_id(fid)) for fid in file_ids if fid]
        nombre_mp4 = f"reel_{modo.lower()}_{int(time.time())}.mp4"
        out_mp4 = os.path.join(tmp_dir, nombre_mp4)

        if modo == "PERIODICO":
            if not orig_img: raise RuntimeError("Falta el documento original para el modo PERIODICO.")
            construir_reel_periodico(tmp_dir, orig_img, logo_img, escudo_img, cofradia_eff, periodico, fecha_doc, path_mp3, path_srt, dur_audio, audio_m, start_m, out_mp4)
        elif modo == "DOCUMENTAL_TV":
            construir_reel_documental_tv(tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img, cofradia_eff, periodico, fecha_doc, texto_locucion, laminas_texto, path_mp3, path_srt, dur_audio, audio_m, start_m, out_mp4, folder_id, escenas_custom=escenas_custom)
        elif modo == "CINE_HUERTA":
            ch.construir_reel_cine_huerta(
                tmp_dir=tmp_dir, orig_img=orig_img, lamina_imgs=lamina_imgs,
                logo_img=logo_img, escudo_img=escudo_img,
                cofradia=cofradia_eff, periodico=periodico, fecha_doc=fecha_doc,
                texto_locucion=texto_locucion, laminas_texto=laminas_texto,
                path_mp3=path_mp3, path_srt=path_srt, dur_audio=dur_audio,
                audio_marcha=audio_m, marcha_start=start_m, out_mp4=out_mp4,
                folder_id=folder_id, foco=foco_extra, correcciones=correcciones,
                datos_verificados=datos_verificados,
                rm_ctx={
                    "sheets_svc": sheets_svc, "SHEET_ID": SHEET_ID, "DRIVE_UPLOAD_URL": DRIVE_UPLOAD_URL,
                    "GEMINI_KEYS": GEMINI_KEYS, "GROQ_API_KEY": GROQ_API_KEY,
                    "descargar_drive_por_id": descargar_drive_por_id,
                    "bytes_a_imagen_pil": bytes_a_imagen_pil,
                    "subir_archivo_generico_a_drive": subir_archivo_generico_a_drive,
                    "subir_video_a_drive": subir_video_a_drive,
                    "generar_imagen_ia_gratis": lambda p, w, h, s: None,
                    "llamar_hf_space_wan_i2v": lambda r, p, t, e: "",
                    "descargar_torre_catedral_murcia": ch.descargar_torre_catedral_murcia,
                    "generar_storyboard_huerta": generar_storyboard_huerta,
                    "buscar_referencia_exacta_escena": buscar_referencia_exacta_escena,
                    "queries_cortas_limpias": _queries_cortas_limpias,
                    "buscar_bing_images_directo": _buscar_bing_images_directo,
                    "buscar_paginas_google_y_ddg": _buscar_paginas_google_y_ddg,
                    "extraer_imagenes_de_pagina": _extraer_imagenes_de_pagina,
                    "buscar_wikipedia_es_fotos": _buscar_wikipedia_es_fotos,
                    "es_duplicada_visual": _es_duplicada_visual,
                    "firma_visual_img": _firma_visual_img,
                    "parsear_json_vision": _parsear_json_vision,
                    "leer_bloques_srt": _leer_bloques_srt,
                    "obtener_duracion_audio": obtener_duracion_audio,
                    "construir_filtro_audio_mezcla": _construir_filtro_audio_mezcla,
                }
            )
        elif modo == "CRONICA_HUERTA":
            construir_reel_cronica_huerta(tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img, cofradia_eff, periodico, fecha_doc, texto_locucion, laminas_texto, path_mp3, path_ass, dur_audio, audio_m, start_m, out_mp4, folder_id, foco=foco_extra, correcciones=correcciones, datos_verificados=datos_verificados)
        else: # CARRUSEL
            construir_reel_carrusel(tmp_dir, lamina_imgs, logo_img, escudo_img, cofradia_eff, periodico, fecha_doc, path_mp3, path_srt, dur_audio, audio_m, start_m, out_mp4)

        with open(out_mp4, "rb") as f_mp4:
            mp4_bytes = f_mp4.read()
        res_drive = subir_video_a_drive(mp4_bytes, folder_id, nombre_mp4)
        actualizar_fila_reel(fila, "LISTO", res_drive.get("id", ""), res_drive.get("url", ""))
        print(f"   -> [LISTO] Reel guardado en Drive: {res_drive.get('url', '')}")

def main():
    print("==================================================")
    print(f"  FÁBRICA DE REELS Y ESTUDIOS ({ACCION_REELS.upper()})")
    print("==================================================")
    asegurar_pestana_reels()

    res = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_REELS}'!A2:Q").execute()
    filas = res.get("values", [])
    pendientes = [(idx + 2, r) for idx, r in enumerate(filas) if (r[12] if len(r) > 12 else "").strip().upper() == "PENDIENTE"]

    if not pendientes:
        print("-> No hay trabajos pendientes en 'Cola_Reels'.")
        return

    for fila, row in pendientes[:3]:
        try:
            procesar_trabajo(fila, row)
        except Exception as e:
            print(f"   [ERROR fila {fila}] {e}")
            actualizar_fila_reel(fila, f"ERROR: {str(e)[:120]}")

if __name__ == "__main__":
    main()
