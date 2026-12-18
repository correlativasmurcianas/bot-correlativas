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
from datetime import date, datetime, timedelta
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter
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
import modos_lab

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
    return "" if ("\n" in s or "curl " in s or "{" in s) else s


def _limpiar_cf_account(raw: str) -> str:
    s = (raw or "").strip()
    m = re.search(r"/accounts/([a-f0-9]{32})", s) or re.search(r"\b([a-f0-9]{32})\b", s)
    return m.group(1) if m else ("" if ("\n" in s or " " in s) else s)


CF_ACCOUNT_ID = _limpiar_cf_account(os.environ.get("CF_ACCOUNT_ID", "")) or "efd1615872b59df3c81add2512c09392"
CF_API_TOKEN = _limpiar_cf_token(os.environ.get("CF_API_TOKEN", ""))
POLLINATIONS_API_KEY = os.environ.get("POLLINATIONS_API_KEY", "").strip()
HF_TOKEN = os.environ.get("HF_TOKEN", "").strip()
ACCION_REELS = os.environ.get("ACCION_REELS", "generar_reels").strip().lower()
SOLO_EPOCA = os.environ.get("SOLO_EPOCA", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()

try:
    import ia_comite
    MODELOS_GEMINI = ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=True)
    MODELOS_GEMINI_TTS = ia_comite.descubrir_modelos_gemini_tts()
except Exception:
    MODELOS_GEMINI = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]
    MODELOS_GEMINI_TTS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]

PESTANA_REELS = "Cola_Reels"
PESTANA_ESTUDIOS = "Estudios_Epocas"
VOZ_NARRACION_RESPALDO = "es-ES-AlvaroNeural"

MARCHAS_LIBRES = [
    ("marcha_metal_procesional.ogg", "https://commons.wikimedia.org/wiki/Special:FilePath/Kevin_MacLeod_-_Funeral_March_for_Brass.ogg", 0),
    ("marcha_banda_marine.ogg", "https://commons.wikimedia.org/wiki/Special:FilePath/Siegfrieds_funeral_march_and_finale.ogg", 185),
]

LEXICO_MURCIANO_REGLA = (
    "LÉXICO NAZARENO AUTÉNTICO DE MURCIA CAPITAL (USAR SOLO SI EL RECORTE TRATA ESE ELEMENTO):\n"
    "- 'estante' / 'estantes': (1) nazareno que porta el trono sobre el hombro; (2) vara de madera con soporte para calzar el trono en las paradas.\n"
    "- 'cabo de andas': persona que dirige a los estantes y manda el paso.\n"
    "- 'capuz': capirote corto y romo de cara descubierta en los tradicionales o alto en penitentes.\n"
    "- 'enaguas': prenda blanca almidonada bajo la túnica corta del estante.\n"
    "- 'sená': buche de la túnica en la cintura sujeta por el 'cíngulo' (donde llevan caramelos y viandas).\n"
    "- 'medias de repizco', 'ligas', 'esparteñas', 'mayordomo', 'burlas', 'trono' / 'paso', 'tarima'.\n"
    "- Si el documento histórico no describe vestimenta ni portadores, NO inventes esos términos."
)

GUIA_COFRADIAS_MURCIA = (
    "MAPA VERIFICADO DE COFRADÍAS, SEDES Y ESCULTORES DE MURCIA CAPITAL:\n"
    "- Caridad (Sábado de Pasión): Sede Santa Catalina | Oración en el Huerto (Arturo Serra), Flagelación/Coronación/Verónica (Hernández Navarro), Caridad (Roses Rivadavia), Dolorosa (Salzillo).\n"
    "- Fe (Sábado de Pasión): Sede Capuchinos | Cristo de la Fe (Dorrego), Mª de los Ángeles (Pedro Arrúe).\n"
    "- Amparo (Viernes de Dolores): Sede San Nicolás | Cristo del Amparo y Dolorosa (Salzillo), Gran Poder (Bussy).\n"
    "- Esperanza (Domingo de Ramos): Sede San Pedro | Cristo de la Esperanza/San Pedro/Dolorosa (Salzillo), Arrepentimiento (González Moreno).\n"
    "- Perdón (Lunes Santo): Sede San Antolín | Cristo del Perdón, Getsemaní/Coronación (Hernández Navarro), Prendimiento (Sánchez Lozano).\n"
    "- Salud (Martes Santo): Sede San Juan de Dios | Cristo de la Salud, Primer Dolor (Salzillo).\n"
    "- Rescate (Martes Santo): Sede San Juan Bautista | Jesús del Rescate, Esperanza (Sánchez Lozano).\n"
    "- Coloraos / Sangre (Miércoles Santo): Sede Iglesia del Carmen | Cristo de la Sangre (Nicolás de Bussy), Hijas de Jerusalén (González Moreno), Penas (Hernández Navarro).\n"
    "- Refugio / Silencio (Jueves Santo): Sede San Lorenzo | Cristo del Refugio.\n"
    "- Moraos / Jesús (Viernes Santo mañana): Sede Iglesia de Jesús (Museo Salzillo) | Francisco Salzillo.\n"
    "- Misericordia (Viernes Santo tarde): Sede San Esteban | Cristo de la Misericordia (Domingo Beltrán), Madre de Misericordia (Sánchez Lozano).\n"
    "- Servitas / Santo Sepulcro (Viernes Santo noche): Sede San Bartolomé | Angustias (Salzillo), Santo Sepulcro (González Moreno).\n"
    "- Yacente (Sábado Santo): Sede San Juan de Dios | Cristo Yacente (Diego de Ayala).\n"
    "- Resucitado (Domingo de Resurrección): Sede Santa Eulalia | Resucitado (Planes), Virgen Gloriosa (Sánchez Lozano)."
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


def calcular_domingo_resurreccion(anio: int) -> date:
    a, b, c = anio % 19, anio // 100, anio % 100
    d, e, f = b // 4, b % 4, (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = ((h + l - 7 * m + 114) % 31) + 1
    return date(anio, mes, dia)


def contexto_liturgico_doc(fecha_doc: str) -> str:
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](18\d{2}|19\d{2}|20\d{2})", fecha_doc or "")
    if not m:
        return ""
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        f_doc = date(y, mo, d)
        res = calcular_domingo_resurreccion(y)
        ramos, lunes_s, miercoles_s, viernes_s = res - timedelta(days=7), res - timedelta(days=6), res - timedelta(days=4), res - timedelta(days=2)
        if f_doc < ramos:
            estado = f"FECHA ANTERIOR A SEMANA SANTA ({(ramos - f_doc).days} días antes de Ramos): ES CUARESMA/VÍSPERAS. PROHIBIDO narrar la procesión de {y} en pasado como ya celebrada."
        elif f_doc <= res:
            estado = f"DURANTE LA SEMANA SANTA DE {y}: respeta qué día ya pasó y cuál no respecto a {f_doc.strftime('%d/%m/%Y')}."
        else:
            estado = f"POSTERIOR A LA SEMANA SANTA DE {y}."
        return f"CALENDARIO LITÚRGICO REAL {y}: Ramos={ramos.strftime('%d/%m/%Y')}, Lunes={lunes_s.strftime('%d/%m/%Y')}, Miércoles={miercoles_s.strftime('%d/%m/%Y')}, Viernes={viernes_s.strftime('%d/%m/%Y')}, Resurrección={res.strftime('%d/%m/%Y')}.\n{estado}"
    except Exception:
        return ""


def extraer_drive_id(valor: str) -> str:
    v = (valor or "").strip()
    if not v:
        return ""
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", v) or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", v)
    return m.group(1) if m else v


def asegurar_pestana_reels():
    meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if PESTANA_REELS not in existentes:
        sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": PESTANA_REELS}}}]}).execute()
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_REELS}'!A1:R1", valueInputOption="USER_ENTERED",
            body={"values": [["ID_Reel", "Modo", "Cofradia", "Periodico", "Fecha_Doc", "Drive_Folder_Id", "Caption", "Guion_JSON", "File_IDs_JSON", "Original_File_Id", "Logo_File_Id", "Escudo_File_Id", "Estado", "Reel_File_Id", "Reel_Url", "Fecha_Actualizacion", "Instrucciones_Extra", "Locucion_Generada"]]},
        ).execute()
    if PESTANA_ESTUDIOS not in existentes:
        sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": PESTANA_ESTUDIOS}}}]}).execute()
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_ESTUDIOS}'!A1:L1", valueInputOption="USER_ENTERED",
            body={"values": [["Epoca_Id", "Nombre", "Imagen_Drive_Id", "Video_Manos_Drive_Id", "Ventana_JSON", "Trabajo_JSON", "Y_Corte_Wan", "Modo_Texto", "Fecha_Creacion", "Ver_Imagen", "Aprobado", "Ver_Video"]]},
        ).execute()


def leer_estudio_epoca_sheet(epoca_id: str) -> tuple[int, dict] | tuple[None, None]:
    try:
        res = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_ESTUDIOS}'!A2:L").execute()
        for idx, r in enumerate(res.get("values", [])):
            if r and (r[0] or "").strip() == epoca_id:
                return idx + 2, {"epoca_id": r[0].strip(), "nombre": r[1] if len(r) > 1 else "", "imagen_id": r[2].strip() if len(r) > 2 else "", "video_id": r[3].strip() if len(r) > 3 else "", "ventana_json": r[4] if len(r) > 4 else "", "trabajo_json": r[5] if len(r) > 5 else "", "y_corte_wan": int(r[6]) if len(r) > 6 and str(r[6]).strip().isdigit() else 1140, "modo_texto": (r[7] if len(r) > 7 else "").strip(), "ver_url": r[9] if len(r) > 9 else "", "aprobado": (r[10] if len(r) > 10 else "").strip().upper(), "ver_video": r[11] if len(r) > 11 else ""}
    except Exception:
        pass
    return None, None


def actualizar_fila_reel(fila: int, estado: str, reel_id: str = "", reel_url: str = "", locucion_txt: str = ""):
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_REELS}'!M{fila}:P{fila}", valueInputOption="USER_ENTERED", body={"values": [[estado, reel_id, reel_url, ahora]]}).execute()
    if locucion_txt:
        try:
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_REELS}'!R{fila}", valueInputOption="USER_ENTERED", body={"values": [[locucion_txt]]}).execute()
        except Exception:
            pass


def descargar_drive_por_id(file_id: str) -> bytes:
    file_id = extraer_drive_id(file_id)
    if not file_id:
        return b""
    s = cffi_requests.Session(impersonate="chrome")
    for url in (f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t", f"https://drive.google.com/uc?export=download&id={file_id}", f"https://lh3.googleusercontent.com/d/{file_id}=s2400"):
        try:
            r = s.get(url, timeout=25)
            if r.status_code == 200 and len(r.content) > 300:
                if "text/html" not in (r.headers.get("content-type") or "").lower():
                    return r.content
                m = re.search(r"confirm=([0-9A-Za-z_]+)", r.text)
                if m:
                    r2 = s.get(f"https://drive.google.com/uc?export=download&confirm={m.group(1)}&id={file_id}", timeout=25)
                    if r2.status_code == 200 and len(r2.content) > 300 and "text/html" not in (r2.headers.get("content-type") or "").lower():
                        return r2.content
        except Exception:
            pass
    return b""


def bytes_a_imagen_pil(contenido: bytes) -> Image.Image:
    if not contenido:
        raise RuntimeError("Contenido vacío para imagen.")
    if contenido.startswith(b"%PDF"):
        return pdfium.PdfDocument(contenido)[0].render(scale=2.5).to_pil().convert("RGB")
    return Image.open(io.BytesIO(contenido)).convert("RGBA")


def _descargar_pil_seguro(file_id: str) -> Image.Image | None:
    if not file_id:
        return None
    try:
        b = descargar_drive_por_id(file_id)
        return bytes_a_imagen_pil(b) if b else None
    except Exception:
        return None


def subir_archivo_generico_a_drive(data_bytes: bytes, folder_id: str, filename: str, mime_type: str) -> dict:
    if not DRIVE_UPLOAD_URL:
        raise RuntimeError("Falta DRIVE_UPLOAD_URL en GitHub Secrets.")
    payload = {
        "folderId": folder_id or "HISTORIAS_IG",
        "fileName": filename,
        "mimeType": mime_type,
        "fileBase64": base64.b64encode(data_bytes).decode("utf-8"),
        **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {}),
    }
    r = requests.post(DRIVE_UPLOAD_URL, json=payload, allow_redirects=False, timeout=(15, 90))
    if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
        for intento in range(3):
            time.sleep(1.2 + intento)
            recho = requests.get(r.headers["Location"], timeout=20)
            if recho.status_code == 200 and recho.text.strip().startswith("{"):
                data = recho.json()
                if data.get("error"):
                    raise RuntimeError("Error Apps Script: " + data["error"])
                return data
    elif r.status_code == 200 and r.text.strip().startswith("{"):
        data = r.json()
        if data.get("error"):
            raise RuntimeError("Error Apps Script: " + data["error"])
        return data
    time.sleep(2.0)
    rf = requests.get(
        DRIVE_UPLOAD_URL,
        params={"buscarArchivo": filename, "folderId": folder_id or "", **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {})},
        timeout=20,
    )
    if rf.status_code == 200 and rf.text.strip().startswith("{") and rf.json().get("id"):
        return rf.json()
    raise RuntimeError(f"Error subiendo archivo a Drive (HTTP {r.status_code}): {r.text[:250]}")


def subir_video_a_drive(mp4_bytes: bytes, folder_id: str, filename: str) -> dict:
    if len(mp4_bytes) > 14_000_000:
        p_in, p_out = None, None
        try:
            with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf_in:
                tf_in.write(mp4_bytes)
                p_in = tf_in.name
            p_out = p_in + ".small.mp4"
            subprocess.run([
                "ffmpeg", "-y", "-i", p_in,
                "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level", "4.0",
                "-pix_fmt", "yuv420p", "-crf", "21", "-maxrate", "3500k", "-bufsize", "7000k",
                "-c:a", "copy",
                "-movflags", "+faststart", p_out
            ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with open(p_out, "rb") as fs:
                mp4_bytes = fs.read()
        finally:
            if p_in and os.path.exists(p_in):
                os.remove(p_in)
            if p_out and os.path.exists(p_out):
                os.remove(p_out)
    return subir_archivo_generico_a_drive(mp4_bytes, folder_id, filename, "video/mp4")


def obtener_audio_marcha(tmp_dir: str) -> tuple[str, int]:
    if os.path.isdir("musica"):
        locales = [os.path.join("musica", f) for f in os.listdir("musica") if f.lower().endswith((".mp3", ".ogg", ".wav", ".m4a"))]
        if locales:
            return random.choice(locales), 0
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


def _llamar_ia_guion(prompt: str, temp: float = 0.05) -> str:
    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=20_000))
        for mod in MODELOS_GEMINI:
            try:
                resp = client.models.generate_content(model=mod, contents=prompt, config=types.GenerateContentConfig(temperature=temp))
                if resp.text and len(resp.text.strip()) > 30:
                    return resp.text.strip()
            except Exception as e:
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    break
    if GROQ_API_KEY:
        for mod_groq in ("openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"):
            try:
                r = cffi_requests.post("https://api.groq.com/openai/v1/chat/completions", headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}, json={"model": mod_groq, "messages": [{"role": "user", "content": prompt}], "temperature": temp, "max_tokens": 1100}, timeout=20)
                if r.status_code == 200:
                    txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
                    if len(txt) > 30:
                        return txt
            except Exception:
                pass
    return ""


def _verificar_datos_correccion_ia(cofradia: str, correcciones: str) -> str:
    if not correcciones or not any(w in correcciones.lower() for w in ("busca", "dataci", "fecha", "año", "escultor", "equivocad", "correcta", "correcto", "quien hizo", "autor")):
        return ""
    prompt_fact = f"Eres historiador riguroso de la Semana Santa de Murcia.\nCofradía: {cofradia}\n{GUIA_COFRADIAS_MURCIA}\n\nPetición:\n'{correcciones}'\nResponde en máx 60 palabras los datos verificados."
    for k in GEMINI_KEYS[:1]:
        for mod in ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=True)[:2]:
            try:
                resp = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=18_000)).models.generate_content(model=mod, contents=prompt_fact, config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())], temperature=0.0))
                if resp.text and len(resp.text.strip()) > 15:
                    return resp.text.strip()
            except Exception:
                pass
    return _llamar_ia_guion(prompt_fact, temp=0.0)


def _recortar_locucion_por_oraciones(texto: str, max_palabras: int) -> str:
    palabras = texto.split()
    if len(palabras) <= max_palabras:
        return texto
    sub = " ".join(palabras[:max_palabras])
    corte = max(sub.rfind(". "), sub.rfind("! "), sub.rfind("? "))
    out = sub[:corte + 1].strip() if corte > int(len(sub) * 0.55) else (sub.rstrip(",;: ") + ".")
    if "archivo" not in out.lower():
        out += " Comenta ARCHIVO para recibir el documento original."
    return out


def _titulo_natural_para_tts(titulo: str, fallback: str) -> str:
    t = re.sub(r"\s+", " ", (titulo or "")).strip() or re.sub(r"\s+", " ", (fallback or "Documento histórico de Murcia")).strip()
    if t.isupper():
        t = t[0].upper() + t[1:].lower()
    return t if t.endswith((".", "!", "?")) else (t + ".")


def validar_lexico_nazareno_murciano(texto: str) -> str:
    if not texto:
        return texto
    reemplazos = (
        (r"\bcabos?\s+de\s+varas?\b", "cabo de andas"),
        (r"\bcapataz\b", "cabo de andas"),
        (r"\bcapataces\b", "cabos de andas"),
        (r"\bcontragu[ií]as?\b", "cabo de andas"),
        (r"\bcostaleros\b", "estantes"),
        (r"\bcostalero\b", "estante"),
        (r"\bcargadores\b", "estantes"),
        (r"\bcargador\b", "estante"),
        (r"\bhombres?\s+de\s+trono\b", "estantes"),
        (r"\benag[uü]illas?\b", "enaguas"),
        (r"\bhorquillas?\b", "estante"),
        (r"\bsenojiles\b", "cíngulos"),
        (r"\bsenojil\b", "cíngulo"),
        (r"\bcapirotes\b", "capuces"),
        (r"\bcapirote\b", "capuz"),
        (r"\bpasos?\s+de\s+misterio\b", "trono"),
        (r"\bmadrug[aá]\b", "noche procesional"),
        (r"\b(?:chicot[aá]|levant[aá]|arri[aá])\b", "marcha del trono"),
    )
    partes = re.split(r"(«[^»]+»)", texto)
    for i, seg in enumerate(partes):
        if seg.startswith("«") and seg.endswith("»"):
            continue
        s = seg
        for pat, rep in reemplazos:
            s = re.sub(pat, rep, s, flags=re.I)
        partes[i] = s
    return "".join(partes)


def generar_guion_locucion(cofradia: str, periodico: str, fecha_doc: str, laminas: list, caption: str, palabras_objetivo: str = "55 y 68 palabras exactas", max_palabras_tope: int = 74, foco: str = "", correcciones: str = "", datos_verificados: str = "") -> str:
    resumen_laminas = [f"Lámina {i}: {str(l.get('titulo','')).strip()}. {str(l.get('cuerpo','')).strip()}" for i, l in enumerate(laminas, 1) if l.get("titulo") or l.get("cuerpo")]
    base_editorial = ("\n".join(resumen_laminas)[:4200] + ("\n\nCAPTION:\n" + (caption or "").strip()[:1400])).strip()
    tema_eff = foco or cofradia
    lit_ctx = contexto_liturgico_doc(fecha_doc)
    bloque_corr = f"\n=== CORRECCIONES OBLIGATORIAS DEL EDITOR ===\n{correcciones}\n{datos_verificados}\n" if (correcciones or datos_verificados) else ""
    prompt = f"""Eres el narrador documental de 'Las Correlativas Murcianas'. Redacta un RESUMEN fiel y solemne para locutar un Reel sobre '{tema_eff}' ({periodico}, {fecha_doc}) de entre {palabras_objetivo}.
{lit_ctx}{bloque_corr}
{LEXICO_MURCIANO_REGLA}

REGLAS INQUEBRANTABLES: Céntrate EXCLUSIVAMENTE en '{tema_eff}'. PROHIBIDO inventar datos. Castellano perfecto CON TILDES y ¿ ¡. Termina invitando a comentar ARCHIVO. SOLO texto hablado.
TEXTO BASE:\n{base_editorial}"""
    guion = _llamar_ia_guion(prompt, temp=0.05)
    if guion:
        return _recortar_locucion_por_oraciones(validar_lexico_nazareno_murciano(re.sub(r"\s+", " ", re.sub(r"[*_#\[\]@]", "", guion)).strip()), max_palabras_tope)
    fallback = re.sub(r"\s+", " ", " ".join(f"{str(l.get('titulo','')).strip()}. {str(l.get('cuerpo','')).strip()}" for l in laminas[:3])).strip()
    return _recortar_locucion_por_oraciones(validar_lexico_nazareno_murciano(fallback), min(62, max_palabras_tope))


# --- VOZ + WHISPER ---
def _formato_tiempo_srt(segundos: float) -> str:
    ms = max(0, int(round(segundos * 1000)))
    return f"{ms//3600000:02d}:{(ms%3600000)//60000:02d}:{(ms%60000)//1000:02d},{ms%1000:03d}"


def _formato_tiempo_ass(segundos: float) -> str:
    cs = max(0, int(round(segundos * 100)))
    return f"{cs//360000}:{(cs%360000)//6000:02d}:{(cs%6000)//100:02d}.{cs%100:02d}"


def obtener_duracion_audio(path_audio: str) -> float:
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path_audio]).decode().strip())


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
    subprocess.run(["ffmpeg", "-y", "-i", path_wav, "-ar", "48000", "-ac", "2", "-b:a", "128k", path_mp3], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return path_wav


def _sintetizar_gemini_tts(texto: str, path_mp3: str) -> tuple[bool, str]:
    estilo_doc = "Mature adult male Spanish documentary narrator from Spain (Castilian accent). Deep warm baritone voice, solemn historical storytelling."
    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options={"api_version": "v1beta", "timeout": 60_000})
        for mod in MODELOS_GEMINI_TTS:
            try:
                sc = types.SpeechConfig(voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")), language_code="es-ES")
                resp = client.models.generate_content(model=mod, contents=[{"role": "user", "parts": [{"text": texto, "speech_metadata": {"style": estilo_doc}}]}], config=types.GenerateContentConfig(response_modalities=["AUDIO"], speech_config=sc))
                for cand in (getattr(resp, "candidates", None) or []):
                    for part in (getattr(getattr(cand, "content", None), "parts", None) or []):
                        inl = getattr(part, "inline_data", None)
                        if inl and getattr(inl, "data", None):
                            return True, _guardar_bytes_audio_a_mp3(bytes(inl.data), path_mp3)
            except Exception as e:
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    break
    return False, ""


def _extraer_timestamps_whisper(path_audio: str, texto_guia: str) -> list:
    if WhisperModel is None or not os.path.exists(path_audio):
        return []
    for m_name in ("small", "base"):
        try:
            segments, _ = WhisperModel(m_name, device="cpu", compute_type="int8").transcribe(path_audio, language="es", word_timestamps=True, vad_filter=True, condition_on_previous_text=False, initial_prompt=texto_guia[:350])
            eventos = []
            for seg in segments:
                for w in (getattr(seg, "words", None) or []):
                    wt = (w.word or "").strip()
                    if wt:
                        st = float(w.start)
                        eventos.append((st, max(st + 0.06, min(float(w.end), st + max(0.30, len(wt) * 0.12))), wt))
            if len(eventos) >= 4:
                return eventos
        except Exception:
            pass
    return []


def _alinear_guion_con_timestamps(texto: str, eventos_raw: list, duracion: float) -> list:
    orig_words = [w for w in texto.split() if w.strip()]
    n = len(orig_words)
    if n == 0:
        return []

    def _norm_w(w: str) -> str:
        return re.sub(r"[^\wáéíóúüñ]", "", w.lower())

    pesos = [max(2.0, float(len(_norm_w(w)) or 2) + (1.4 if w.endswith((".", "!", "?")) else (0.7 if w.endswith((",", ";", ":")) else 0.0))) for w in orig_words]
    anchors = {}
    if len(eventos_raw) >= max(5, int(n * 0.40)):
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, [_norm_w(w) for w in orig_words], [_norm_w(e[2]) for e in eventos_raw], autojunk=False).get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    anchors[i1 + k] = (eventos_raw[j1 + k][0], eventos_raw[j1 + k][1])
    if len(anchors) >= max(4, int(n * 0.30)):
        idx_s = sorted(anchors.keys())
        ext = dict(anchors)
        if 0 not in ext:
            ext[0] = (max(0.0, anchors[idx_s[0]][0] - 0.15 * idx_s[0]), anchors[idx_s[0]][0] + 0.1)
        if (n - 1) not in ext:
            ext[n - 1] = (max(anchors[idx_s[-1]][1], duracion - 0.3), duracion)
        keys, wt = sorted(ext.keys()), [None] * n
        for ki in range(len(keys) - 1):
            a, b = keys[ki], keys[ki + 1]
            span, tot_w, ct = max(0.05 * (b - a), ext[b][0] - ext[a][0]), (sum(pesos[a:b]) or 1.0), ext[a][0]
            for iw in range(a, b):
                dw = span * (pesos[iw] / tot_w)
                wt[iw] = (ct, ct + dw)
                ct += dw
        wt[n - 1] = (wt[n - 2][1] if n > 1 else 0.0, duracion)
    else:
        span, tot_w, wt, ct = max(1.0, duracion - 0.1), (sum(pesos) or 1.0), [], 0.05
        for iw in range(n):
            dw = span * (pesos[iw] / tot_w)
            wt.append((ct, ct + dw))
            ct += dw

    bloques, gw, gt = [], [], []
    for w, (ws, we) in zip(orig_words, wt):
        gw.append(w)
        gt.append((ws, we))
        linea = " ".join(gw)
        if len(gw) >= 5 or len(linea) >= 34 or (w.endswith((".", ",", ";", ":", "!", "?")) and len(gw) >= 2):
            bloques.append([gt[0][0] + 0.25, gt[-1][1] + 0.25, linea])
            gw, gt = [], []
    if gw:
        bloques.append([gt[0][0] + 0.25, max(gt[-1][1] + 0.25, duracion + 0.25), " ".join(gw)])
    return [(b[0], max(b[0] + 0.25, b[1]), b[2]) for b in bloques]


async def _sintetizar_edge_tts(texto: str, path_mp3: str):
    comm = edge_tts.Communicate(texto, VOZ_NARRACION_RESPALDO, rate="-5%", pitch="-10Hz", boundary="WordBoundary")
    evs = []
    with open(path_mp3, "wb") as f_out:
        async for ch_k in comm.stream():
            if ch_k.get("type") == "audio":
                f_out.write(ch_k["data"])
            elif ch_k.get("type") in ("WordBoundary", "SentenceBoundary"):
                off, dur, txt = ch_k.get("offset", 0) / 10_000_000.0, ch_k.get("duration", 0) / 10_000_000.0, (ch_k.get("text") or "").strip()
                if txt:
                    evs.append((off, off + max(dur, 0.15), txt))
    return evs


def _ejecutar_con_timeout(fn, timeout_s: int, *args):
    import concurrent.futures
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    fut = ex.submit(fn, *args)
    try:
        return fut.result(timeout=timeout_s)
    finally:
        ex.shutdown(wait=False)


def generar_audio_solo(texto: str, path_mp3: str) -> float:
    ok_g, pw = False, ""
    try:
        ok_g, pw = _ejecutar_con_timeout(_sintetizar_gemini_tts, 90, texto, path_mp3)
    except Exception:
        pass
    if ok_g and pw and os.path.exists(pw):
        try:
            os.remove(pw)
        except Exception:
            pass
    elif not ok_g:
        asyncio.run(_sintetizar_edge_tts(texto, path_mp3))
    return obtener_duracion_audio(path_mp3)


def generar_audio_y_srt(texto: str, path_mp3: str, path_srt: str, path_ass: str = "") -> float:
    ok_g, pw = False, ""
    try:
        ok_g, pw = _ejecutar_con_timeout(_sintetizar_gemini_tts, 90, texto, path_mp3)
    except Exception:
        pass
    if ok_g:
        try:
            eventos = _ejecutar_con_timeout(_extraer_timestamps_whisper, 90, pw or path_mp3, texto)
        except Exception:
            eventos = []
        if pw and os.path.exists(pw):
            try:
                os.remove(pw)
            except Exception:
                pass
    else:
        eventos = asyncio.run(_sintetizar_edge_tts(texto, path_mp3))
    dur = obtener_duracion_audio(path_mp3)
    bloques = _alinear_guion_con_timestamps(texto, eventos, dur)
    with open(path_srt, "w", encoding="utf-8") as fs:
        for i, (ini, fin, txt) in enumerate(bloques, 1):
            fs.write(f"{i}\n{_formato_tiempo_srt(ini)} --> {_formato_tiempo_srt(fin)}\n{txt}\n\n")
    if path_ass:
        hdr = "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,Liberation Serif,42,&H00F5F0E6,&H000000FF,&H00140E0C,&HBB140E0C,1,0,0,0,100,100,0,0,4,14,0,2,65,65,335,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        with open(path_ass, "w", encoding="utf-8") as fa:
            fa.write(hdr)
            for ini, fin, txt in bloques:
                fa.write(f"Dialogue: 0,{_formato_tiempo_ass(ini)},{_formato_tiempo_ass(fin)},Default,,0,0,0,,{txt.replace('{','(').replace('}',')')}\n")
    return dur


def _leer_bloques_srt(path_srt: str) -> list:
    bloques = []
    if not os.path.exists(path_srt):
        return bloques
    with open(path_srt, "r", encoding="utf-8") as f_srt:
        raw_srt = f_srt.read().strip()
    for blk in re.split(r"\n\s*\n", raw_srt):
        ls = [l.strip() for l in blk.splitlines() if l.strip()]
        if len(ls) < 3:
            continue
        m = re.match(r"(\d+):(\d+):(\d+),(\d+)\s*-->\s*(\d+):(\d+):(\d+),(\d+)", ls[1])
        if m:
            h1, m1, s1, ms1, h2, m2, s2, ms2 = [int(x) for x in m.groups()]
            bloques.append({"start": round(h1*3600+m1*60+s1+ms1/1000.0, 3), "end": round(h2*3600+m2*60+s2+ms2/1000.0, 3), "text": " ".join(ls[2:])})
    return bloques


# --- MODOS CLÁSICOS + MEZCLA ---
def _pegar_imagen_proporcional(canvas: Image.Image, img: Image.Image, bx: int, by: int, bw: int, bh: int):
    if img is None:
        return
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    r = img.width / max(1, img.height)
    w = bw
    h = int(w / r)
    if h > bh:
        h = bh
        w = int(h * r)
    res = img.resize((max(1, w), max(1, h)), Image.Resampling.LANCZOS)
    canvas.paste(res, (bx + (bw - w) // 2, by + (bh - h) // 2), res)


def _dibujar_cabecera_vertical(draw: ImageDraw.ImageDraw, cofradia: str, periodico: str, fecha_doc: str):
    draw.text((88, 92), "LAS CORRELATIVAS MURCIANAS  •  REEL DE ARCHIVO", fill="#5A4A42", font=ev.cargar_fuente(ev.FONT_SERIF_BOLD, 24))
    draw.line([(88, 132), (835, 132)], fill="#8C7369", width=2)
    draw.text((88, 152), (cofradia or "SEMANA SANTA DE MURCIA").upper()[:36], fill="#6A1B1A", font=ev.cargar_fuente(ev.FONT_SERIF_BOLD, 34))
    sub = f"{periodico} ({fecha_doc})".strip(" ()")
    if sub:
        draw.text((88, 200), sub[:52], fill="#3B322E", font=ev.cargar_fuente(ev.FONT_SERIF_ITALIC, 24))


def _construir_filtro_audio_mezcla(idx_voz: int, idx_marcha: int | None, dur_total: float, idx_campana: int | None = None) -> str:
    # loudnorm ANTES de adelay/apad para medir solo la voz real (sin silencio final)
    voz_f = (
        f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"loudnorm=I=-16:TP=-2.0:LRA=9,"
        f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS[voz]"
    )
    if idx_campana is not None and idx_marcha is not None:
        return (
            f"{voz_f};"
            f"[{idx_marcha}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,"
            f"afade=t=in:st=0:d=0.8,afade=t=out:st={max(0.5, dur_total-1.8):.2f}:d=1.8,volume=0.14[mar];"
            f"[{idx_campana}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=0.14[cam];"
            f"[voz][mar][cam]amix=inputs=3:duration=longest:dropout_transition=0:normalize=0,"
            f"alimiter=limit=0.89:attack=5:release=50:level=0[aout]"
        )
    if idx_marcha is not None:
        return (
            f"{voz_f};"
            f"[{idx_marcha}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,"
            f"afade=t=in:st=0:d=0.8,afade=t=out:st={max(0.5, dur_total-1.8):.2f}:d=1.8,volume=0.14[mar];"
            f"[voz][mar]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0,"
            f"alimiter=limit=0.89:attack=5:release=50:level=0[aout]"
        )
    return (
        f"{voz_f};"
        f"[voz]alimiter=limit=0.89:attack=5:release=50:level=0[aout]"
    )

def construir_clip_mixto_1x1(tmp_dir, lam_img, es_portada, audio_path, audio_start, out_mp4, path_voz_mp3="", dur_voz=0.0):
    dur = max(5.0 if es_portada else 6.5, dur_voz + 1.4) if (path_voz_mp3 and dur_voz > 0) else (5.0 if es_portada else 6.5)
    frames = int(math.ceil(dur * 30))
    png_path = os.path.join(tmp_dir, f"mix_src_{'1' if es_portada else 'fin'}.png")
    lam_img.convert("RGB").resize((1080, 1080), Image.Resampling.LANCZOS).save(png_path, quality=95)
    zp = f"z='1.0+0.16*(on/{frames})':x='(iw-iw/zoom)*0.45':y='(ih-ih/zoom)*0.22'" if es_portada else f"z='1.0+0.24*(on/{frames})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.48'"
    vf = f"scale=2160:2160,zoompan={zp}:d={frames}:s=1080x1080:fps=30,format=yuv420p"
    if path_voz_mp3 and os.path.exists(path_voz_mp3):
        inputs = ["-loop", "1", "-i", png_path, "-i", path_voz_mp3] + (["-ss", str(audio_start), "-i", audio_path] if audio_path else [])
        af = _construir_filtro_audio_mezcla(1, 2 if audio_path else None, dur)
        subprocess.run(["ffmpeg", "-y"] + inputs + ["-filter_complex", f"[0:v]{vf}[vout];{af}", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur:.2f}", "-r", "30", "-c:v", "libx264", "-crf", "24", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out_mp4], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        inputs = ["-loop", "1", "-i", png_path] + (["-ss", str(audio_start), "-i", audio_path] if audio_path else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"])
        subprocess.run(["ffmpeg", "-y"] + inputs + ["-vf", vf, "-t", f"{dur:.2f}", "-r", "30", "-c:v", "libx264", "-crf", "24", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out_mp4], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def construir_reel_carrusel(tmp_dir, lamina_imgs, logo_img, escudo_img, cofradia, periodico, fecha_doc, path_mp3, path_srt, dur_audio, audio_marcha, marcha_start, out_mp4):
    n = len(lamina_imgs)
    dur_total = min(88.0, max(dur_audio + 2.2, 16.0))
    trans_dur = 0.40 if n > 1 else 0.0
    frames_clip = max(66, int(math.ceil((dur_total + (n - 1) * trans_dur) * 30.0 / n)) + 2)
    dur_clip = frames_clip / 30.0
    clips = []
    for idx, lam in enumerate(lamina_imgs):
        overlay = Image.new("RGBA", (1080, 1920), "#F4EFE6")
        draw = ImageDraw.Draw(overlay)
        draw.rectangle([(40, 40), (1040, 1880)], outline="#6E2625", width=4)
        _dibujar_cabecera_vertical(draw, cofradia, periodico, fecha_doc)
        _pegar_imagen_proporcional(overlay, logo_img, 868, 70, 126, 126)
        _pegar_imagen_proporcional(overlay, escudo_img, 82, 1756, 86, 86)
        draw.rectangle([(50, 278), (1030, 1258)], fill=(0, 0, 0, 0), outline="#6E2625", width=4)
        draw.rectangle([(110, 1296), (970, 1308)], fill="#DED4C3")
        draw.rectangle([(110, 1296), (110 + int(860 * ((idx + 1) / n)), 1308)], fill="#6E2625")
        draw.text((540, 1336), f"LÁMINA {idx + 1} DE {n}  •  @lascorrelativasmurcianas", fill="#5A4A42", font=ev.cargar_fuente(ev.FONT_SERIF_BOLD, 20), anchor="mm")
        ov_p, sl_p = os.path.join(tmp_dir, f"ov_{idx:02d}.png"), os.path.join(tmp_dir, f"lam_{idx:02d}.png")
        overlay.save(ov_p)
        lam.convert("RGB").save(sl_p, quality=95)
        zp = f"z='1.0+0.20*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.22'" if idx == 0 else f"z='1.15':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*(0.14+0.68*(on/{frames_clip}))'"
        clip_p = os.path.join(tmp_dir, f"clip_{idx:02d}.mp4")
        vf = f"[0:v]scale=2160:2160,zoompan={zp}:d={frames_clip}:s=980x980:fps=30,vignette=PI/7[slide];color=c=#F4EFE6:s=1080x1920:d={dur_clip:.3f}:r=30[base];[base][slide]overlay=50:278[ws];[ws][1:v]overlay=0:0,format=yuv420p[v]"
        subprocess.run(["ffmpeg", "-y", "-loop", "1", "-i", sl_p, "-i", ov_p, "-filter_complex", vf, "-map", "[v]", "-t", f"{dur_clip:.3f}", "-r", "30", "-c:v", "libx264", "-preset", "fast", "-crf", "23", clip_p], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        clips.append(clip_p)

    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F5F0E6,BackColour=&HAA1D1D1D,BorderStyle=4,Outline=0,Shadow=0,MarginV=125,Alignment=2"
    inputs = []
    for c in clips:
        inputs.extend(["-i", c])
    inputs.extend(["-i", path_mp3] + (["-ss", str(marcha_start), "-i", audio_marcha] if audio_marcha else []))
    if len(clips) == 1:
        filter_v = f"[0:v]subtitles='{srt_esc}':force_style='{estilo}'[vout]"
    else:
        partes = [f"[{i}:v]settb=AVTB[s{i}]" for i in range(len(clips))]
        prev = "s0"
        for k in range(len(clips) - 1):
            out_lbl = f"xf{k}"
            partes.append(f"[{prev}][s{k+1}]xfade=transition=dissolve:duration={trans_dur:.2f}:offset={max(0.2, (k + 1) * (dur_clip - trans_dur)):.3f}[{out_lbl}]")
            prev = out_lbl
        partes.append(f"[{prev}]subtitles='{srt_esc}':force_style='{estilo}'[vout]")
        filter_v = ";".join(partes)
    af = _construir_filtro_audio_mezcla(len(clips), len(clips) + 1 if audio_marcha else None, dur_total)
    subprocess.run(["ffmpeg", "-y"] + inputs + ["-filter_complex", f"{filter_v};{af}", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-maxrate", "520k", "-bufsize", "1040k", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out_mp4], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def construir_reel_periodico(tmp_dir, orig_img, logo_img, escudo_img, cofradia, periodico, fecha_doc, path_mp3, path_srt, dur_audio, audio_marcha, marcha_start, out_mp4):
    dur_total = min(88.0, max(dur_audio + 2.2, 16.0))
    total_frames = int(math.ceil(dur_total * 30)) + 2
    overlay = Image.new("RGBA", (1080, 1920), "#F4EFE6")
    draw = ImageDraw.Draw(overlay)
    draw.rectangle([(42, 42), (1038, 1878)], outline="#6E2625", width=4)
    _dibujar_cabecera_vertical(draw, cofradia, periodico, fecha_doc)
    _pegar_imagen_proporcional(overlay, logo_img, 868, 70, 126, 126)
    _pegar_imagen_proporcional(overlay, escudo_img, 82, 1756, 86, 86)
    draw.rectangle([(70, 285), (1010, 1385)], fill=(0, 0, 0, 0), outline="#6E2625", width=4)
    draw.text((540, 1810), "DOCUMENTO HISTÓRICO ORIGINAL  •  LAS CORRELATIVAS MURCIANAS", fill="#5A4A42", font=ev.cargar_fuente(ev.FONT_SERIF_BOLD, 22), anchor="mm")
    ov_p = os.path.join(tmp_dir, "overlay.png")
    overlay.save(ov_p)
    paper_bg = Image.new("RGB", (1880, 2200), "#EAE4D8")
    orig_rgb = orig_img.convert("RGB")
    pw = min(1820, int(2140 * (orig_rgb.width / max(1, orig_rgb.height))))
    ph = int(pw / max(0.1, orig_rgb.width / max(1, orig_rgb.height)))
    paper_bg.paste(orig_rgb.resize((pw, ph), Image.Resampling.LANCZOS), ((1880 - pw) // 2, (2200 - ph) // 2))
    orig_p = os.path.join(tmp_dir, "periodico_hd.png")
    paper_bg.save(orig_p, quality=95)
    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F5F0E6,BackColour=&HAA1D1D1D,BorderStyle=4,Outline=0,Shadow=0,MarginV=125,Alignment=2"
    vf = f"[0:v]scale=2820:3300,zoompan=z='1.0+0.65*(on/{total_frames})':x='(iw-iw/zoom)*(0.5+0.12*sin(on/90))':y='(ih-ih/zoom)*(0.12+0.65*(on/{total_frames}))':d={total_frames}:s=940x1100:fps=30[paper];color=c=#F4EFE6:s=1080x1920:d={dur_total+0.2:.2f}:r=30[base];[base][paper]overlay=70:285[wp];[wp][1:v]overlay=0:0,subtitles='{srt_esc}':force_style='{estilo}'[vout]"
    inputs = ["-loop", "1", "-i", orig_p, "-i", ov_p, "-i", path_mp3] + (["-ss", str(marcha_start), "-i", audio_marcha] if audio_marcha else [])
    af = _construir_filtro_audio_mezcla(2, 3 if audio_marcha else None, dur_total)
    subprocess.run(["ffmpeg", "-y"] + inputs + ["-filter_complex", f"{vf};{af}", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-maxrate", "520k", "-bufsize", "1040k", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out_mp4], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# --- FOTOS, JUEZ Y GENERACIÓN ---
def _contiene_lugar_foraneo(texto: str, ctx: str = "") -> bool:
    t, c = (texto or "").lower(), (ctx or "").lower()
    return any(re.search(rf"\b{re.escape(l)}\b", t) and l not in c for l in ev.LUGARES_FORANEOS_PROHIBIDOS + ("cartagena", "lorca"))


def _contiene_otra_cofradia(texto: str, ctx: str = "") -> bool:
    t, c = (texto or "").lower(), (ctx or "").lower()
    return any(re.search(rf"\b{re.escape(cf)}\b", t) and not re.search(rf"\b{re.escape(cf)}\b", c) for cf in COFRADIAS_COMPETIDORAS_MURCIA) or any(tmp in t and tmp not in c for tmp in TEMPLOS_COMPETIDORES_MURCIA)


def _palabras_clave_distintivas(texto: str) -> list:
    return [t for t in re.findall(r"[a-záéíóúüñ]{4,}", (texto or "").lower()) if t not in STOPWORDS_BUSQUEDA]


def _coincide_entidad(texto_cand: str, ent: str, q: str) -> bool:
    cl = _palabras_clave_distintivas(ent) or _palabras_clave_distintivas(q)
    return True if not cl else any(re.search(rf"\b{re.escape(c)}\b", (texto_cand or "").lower()) for c in cl)


def _queries_cortas_limpias(ent: str, q: str) -> list:
    raw = re.sub(r"\s+", " ", (q or ent or "")).strip()
    cl = _palabras_clave_distintivas(ent)
    q_list = [(" ".join(cl[:3]) + " Murcia")] if cl else []
    if raw:
        rm = raw if "murcia" in raw.lower() else f"{raw} Murcia"
        if rm not in q_list:
            q_list.append(rm)
    return q_list[:3]


def _firma_visual_img(pil_img: Image.Image) -> np.ndarray:
    return np.array(pil_img.convert("L").resize((24, 24), Image.Resampling.BILINEAR), dtype=np.float32).flatten()


def _es_duplicada_visual(pil_img: Image.Image, firmas: list) -> bool:
    if not firmas:
        return False
    v = _firma_visual_img(pil_img)
    vn = (v - v.mean()) / (v.std() + 1e-5)
    return any(float(np.mean(np.abs(v - p))) < 14.0 or float(np.dot(vn, (p - p.mean()) / (p.std() + 1e-5)) / len(vn)) > 0.89 for p in firmas)


def _parsear_json_vision(txt: str) -> dict | None:
    try:
        l = txt.replace("```json", "").replace("```", "").strip()
        p, u = l.find("{"), l.rfind("}")
        return json.loads(l[p:u+1]) if p != -1 and u > p else None
    except Exception:
        return None


def _buscar_bing_images_directo(queries: list, ent: str, ctx: str, urls_usadas: set) -> list:
    out, vistas, s = [], set(), cffi_requests.Session(impersonate="chrome")
    for q in queries:
        try:
            r = s.get(f"https://www.bing.com/images/async?q={urllib.parse.quote(q)}&first=1&count=20&adlt=moderate", timeout=14)
            if r.status_code != 200:
                continue
            for m in re.finditer(r'\bm=["\'](\{.*?\})["\']', r.text):
                try:
                    meta = json.loads(html_lib.unescape(m.group(1)))
                    mu, tu, tit, pu = (meta.get("murl") or "").strip(), (meta.get("turl") or "").strip(), (meta.get("t") or "").strip(), (meta.get("purl") or "").strip()
                    combo = f"{tit} {pu} {mu}"
                    if mu and mu not in urls_usadas and mu not in vistas and not _contiene_lugar_foraneo(combo, ctx) and not _contiene_otra_cofradia(combo, ctx) and _coincide_entidad(combo, ent, q):
                        vistas.add(mu)
                        out.append(([mu, tu], f"Bing:{urllib.parse.urlparse(pu).netloc}", tit))
                except Exception:
                    continue
            if len(out) >= 10:
                break
        except Exception:
            pass
    return out[:12]


def _buscar_paginas_google_y_ddg(queries: list, ent: str, ctx: str, urls_usadas: set) -> list:
    urls_p, vistas = [], set()
    for k in GEMINI_KEYS[:1]:
        try:
            resp = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=15_000)).models.generate_content(
                model=MODELOS_GEMINI[0],
                contents=f"Busca páginas web con fotografías reales de: {queries[0]}.",
                config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())], temperature=0.0),
            )
            for cw in (getattr(getattr((getattr(resp, "candidates", None) or [None])[0], "grounding_metadata", None), "grounding_chunks", None) or []):
                wo = getattr(cw, "web", None)
                u, t = (getattr(wo, "uri", "") if wo else ""), (getattr(wo, "title", "") if wo else "")
                if u and u not in vistas and u not in urls_usadas and not _contiene_otra_cofradia(t, ctx):
                    vistas.add(u)
                    urls_p.append((u, t))
        except Exception:
            pass
    if ev.DDGS is not None:
        try:
            for it in list(ev.DDGS(timeout=12).text(queries[0], region="es-es", max_results=6)):
                u = it.get("href") or it.get("url") or ""
                if u.startswith("http") and u not in vistas and u not in urls_usadas and not _contiene_otra_cofradia(it.get("title") or "", ctx):
                    vistas.add(u)
                    urls_p.append((u, it.get("title") or ""))
        except Exception:
            pass
    return urls_p[:8]


def _extraer_imagenes_de_pagina(u_pag: str, tit: str, ent: str, q: str, ctx: str, urls_usadas: set) -> list:
    try:
        r = requests.get(u_pag, headers=ev.WEB_HEADERS, timeout=10, allow_redirects=True)
        if r.status_code != 200 or "text/html" not in (r.headers.get("content-type") or "").lower():
            return []
        out = []
        for m in re.finditer(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', r.text, re.I):
            ua = urllib.parse.urljoin(u_pag, html_lib.unescape(m.group(1).strip()))
            if ua not in urls_usadas and not _contiene_otra_cofradia(ua, ctx):
                out.append(([ua], "WebPage", tit))
        return out[:4]
    except Exception:
        return []


def _buscar_wikipedia_es_fotos(queries: list, ent: str, ctx: str, urls_usadas: set) -> list:
    out = []
    for q in queries[:2]:
        try:
            rw = requests.get("https://es.wikipedia.org/w/api.php", params={"action": "query", "generator": "search", "gsrsearch": q, "gsrlimit": 5, "prop": "pageimages|extracts", "piprop": "original|thumbnail", "pithumbsize": 1024, "exintro": 1, "explaintext": 1, "format": "json"}, headers=ev.WIKIMEDIA_HEADERS, timeout=12)
            if rw.status_code == 200:
                for _, p in ((rw.json().get("query") or {}).get("pages") or {}).items():
                    wt = p.get("title", "")
                    if not _contiene_otra_cofradia(wt, ctx) and "murcia" in f"{wt} {p.get('extract','')}".lower():
                        ub = (p.get("thumbnail") or {}).get("source") or (p.get("original") or {}).get("source") or ""
                        if ub and ub not in urls_usadas:
                            out.append(([ub], f"Wikipedia:{wt}", wt))
        except Exception:
            pass
    return out


def _descargar_archivo_wikimedia(tit: str) -> dict | None:
    try:
        r = requests.get("https://commons.wikimedia.org/w/api.php", params={"action": "query", "titles": tit, "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": 1024, "format": "json"}, headers=ev.WIKIMEDIA_HEADERS, timeout=15)
        if r.status_code == 200:
            for _, p in ((r.json().get("query") or {}).get("pages") or {}).items():
                u = (p.get("imageinfo") or [{}])[0].get("thumburl") or (p.get("imageinfo") or [{}])[0].get("url")
                if u:
                    ri = requests.get(u, headers=ev.WIKIMEDIA_HEADERS, timeout=20)
                    if ri.status_code == 200 and len(ri.content) > 5000:
                        return {"titulo": tit, "url": u, "pil": Image.open(io.BytesIO(ri.content)).convert("RGB")}
    except Exception:
        pass
    return None


def buscar_referencia_exacta_escena(ent: str, tipo_s: str, ctx: str, urls_usadas: set, firmas: list) -> dict | None:
    el = (ent or "").lower()
    for kws, files in ev.PASOS_EXACTOS_MURCIA:
        if any(kw in el for kw in kws if kw not in {"bussy", "salzillo", "jesus", "jesús", "carmen"}):
            for tit in files:
                if tit not in urls_usadas and not _contiene_otra_cofradia(tit, ctx):
                    it = _descargar_archivo_wikimedia(tit)
                    if it and not _es_duplicada_visual(it["pil"], firmas):
                        urls_usadas.add(tit)
                        firmas.append(_firma_visual_img(it["pil"]))
                        return it
    return None


def generar_imagen_ia_gratis(prompt_en: str, width: int = 860, height: int = 860, seed: int | None = None) -> Image.Image | None:
    sv = seed if seed is not None else random.randint(1, 2_147_483_647)
    if CF_ACCOUNT_ID and CF_API_TOKEN:
        for mod in ("@cf/black-forest-labs/flux-2-klein-4b", "@cf/black-forest-labs/flux-2-klein-9b"):
            try:
                r = requests.post(
                    f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{mod}",
                    headers={"Authorization": f"Bearer {CF_API_TOKEN}"},
                    files={"prompt": (None, prompt_en[:1400]), "width": (None, str(width)), "height": (None, str(height)), "seed": (None, str(sv)), "guidance": (None, "4.5")},
                    timeout=55,
                )
                if r.status_code == 200 and ((r.json().get("result") or {}).get("image") or "").strip():
                    return Image.open(io.BytesIO(base64.b64decode(r.json()["result"]["image"]))).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
            except Exception:
                pass
    if POLLINATIONS_API_KEY:
        try:
            r = requests.get(f"https://gen.pollinations.ai/image/{urllib.parse.quote(prompt_en[:600])}?model=flux&width={width}&height={height}&seed={sv}&nologo=true", headers={"Authorization": f"Bearer {POLLINATIONS_API_KEY}"}, timeout=50)
            if r.status_code == 200 and len(r.content) > 5000:
                return Image.open(io.BytesIO(r.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        except Exception:
            pass
    if HF_TOKEN:
        try:
            r = requests.post("https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell", headers={"Authorization": f"Bearer {HF_TOKEN}"}, json={"inputs": prompt_en}, timeout=50)
            if r.status_code == 200 and len(r.content) > 5000:
                return Image.open(io.BytesIO(r.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        except Exception:
            pass
    return None


def _llamar_hf_space_wan_i2v(room_pil: Image.Image, prompt_mov: str, tmp_dir: str, epoca_id: str) -> str:
    if GradioClient is None or gradio_handle_file is None:
        return ""
    in_png = os.path.join(tmp_dir, f"wan_in_{epoca_id}.png")
    room_pil.convert("RGB").resize((576, 1024), Image.Resampling.LANCZOS).save(in_png, format="PNG")
    for sp in ("r3gm/wan2-2-fp8da-aoti-preview", "prithivMLmods/Wan2.2-Fast"):
        try:
            sig = inspect.signature(GradioClient.__init__)
            kw = {"httpx_kwargs": {"timeout": 75}} if "httpx_kwargs" in sig.parameters else {}
            if HF_TOKEN and "token" in sig.parameters:
                kw["token"] = HF_TOKEN
            client = GradioClient(sp, **kw)
            for ep, info in (client.view_api(return_format="dict").get("named_endpoints") or {}).items():
                if "load_example" in ep.lower() or "extract_frame" in ep.lower():
                    continue
                kwargs = {}
                for p in (info.get("parameters") or []):
                    pn = p.get("parameter_name") or ""
                    if "image" in pn.lower() or "start" in pn.lower():
                        kwargs[pn] = gradio_handle_file(in_png)
                    elif "prompt" in pn.lower() and "negative" not in pn.lower():
                        kwargs[pn] = prompt_mov[:500]
                    elif p.get("parameter_has_default"):
                        kwargs[pn] = p.get("parameter_default")
                res = client.predict(**kwargs, api_name=ep)
                vp = res["video"] if isinstance(res, dict) and "video" in res else (res[0] if isinstance(res, (list, tuple)) else str(res))
                if isinstance(vp, dict):
                    vp = vp.get("path") or vp.get("url") or ""
                if isinstance(vp, str) and os.path.exists(vp):
                    loop_mp4 = os.path.join(tmp_dir, f"wan_loop_{epoca_id}.mp4")
                    subprocess.run(["ffmpeg", "-y", "-i", vp, "-filter_complex", "[0:v]fps=30,scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,split[f][r];[r]reverse,trim=start_frame=1,setpts=PTS-STARTPTS[rr];[f][rr]concat=n=2:v=1:a=0,format=yuv420p[vout]", "-map", "[vout]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", loop_mp4], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    if os.path.exists(loop_mp4):
                        return loop_mp4
        except Exception:
            pass
    return ""


def generar_storyboard_huerta(cofradia: str, periodico: str, fecha_doc: str, texto_locucion: str, laminas: list, foco: str = "", correcciones: str = "", datos_verificados: str = "") -> dict:
    resumen = "\n".join(f"- {str(l.get('titulo','')).strip()}: {str(l.get('cuerpo','')).strip()}" for l in laminas[:5])[:2400]
    tema_eff = foco or cofradia
    raw = _llamar_ia_guion(f"Director de Arte Historiador de 'Las Correlativas Murcianas'.\n{GUIA_COFRADIAS_MURCIA}\n\nCofradía: {tema_eff} ({periodico}, {fecha_doc}).\nLocución: {texto_locucion}\nHechos:\n{resumen}\n{correcciones} {datos_verificados}\nDevuelve JSON con EXACTAMENTE 3 objetos en 'dibujos' ('titulo_breve', 'tipo_sujeto', 'entidad_exacta', 'query_foto', 'prompt_en'). SOLO JSON.", temp=0.05)
    if raw:
        data = _parsear_json_vision(raw)
        if data and isinstance(data.get("dibujos"), list) and len(data["dibujos"]) >= 2:
            return data
    return {"dibujos": [{"titulo_breve": f"Crónica {periodico or 'Murcia'}", "tipo_sujeto": "prensa_ciudad", "entidad_exacta": f"{periodico or 'La Verdad'} Murcia", "query_foto": f"{periodico or 'La Verdad'} Murcia", "prompt_en": "Spanish copperplate engraving on aged cream papyrus #EDE1C8, no text"}, {"titulo_breve": tema_eff[:30], "tipo_sujeto": "paso_cofradia", "entidad_exacta": f"{tema_eff} Murcia", "query_foto": f"{tema_eff} Murcia", "prompt_en": f"Spanish copperplate engraving on aged cream papyrus #EDE1C8, {tema_eff} Murcia, no text"}, {"titulo_breve": f"Murcia {fecha_doc}", "tipo_sujeto": "paso_cofradia", "entidad_exacta": f"Nazarenos {tema_eff} Murcia", "query_foto": f"nazarenos {tema_eff} Murcia", "prompt_en": "Spanish copperplate engraving on aged cream papyrus #EDE1C8, Murcia procession, no text"}]}


def _ctx_cine_completo() -> dict:
    return {
        "sheets_svc": sheets_svc,
        "SHEET_ID": SHEET_ID,
        "DRIVE_UPLOAD_URL": DRIVE_UPLOAD_URL,
        "GEMINI_KEYS": GEMINI_KEYS,
        "GROQ_API_KEY": GROQ_API_KEY,
        "MODELOS_GEMINI": MODELOS_GEMINI,
        "descargar_drive_por_id": descargar_drive_por_id,
        "bytes_a_imagen_pil": bytes_a_imagen_pil,
        "subir_archivo_generico_a_drive": subir_archivo_generico_a_drive,
        "subir_video_a_drive": subir_video_a_drive,
        "generar_imagen_ia_gratis": generar_imagen_ia_gratis,
        "llamar_hf_space_wan_i2v": _llamar_hf_space_wan_i2v,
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


# --- 4º MODO: CRÓNICA HUERTA 2.5D ---
def construir_reel_cronica_huerta(tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img, cofradia, periodico, fecha_doc, texto_locucion, laminas_texto, path_mp3, path_ass, dur_audio, audio_marcha, marcha_start, out_mp4, folder_id="", foco="", correcciones="", datos_verificados="", escenas_custom=None):
    dur_total = min(88.0, max(dur_audio + 4.5, 38.0))
    fps = 30
    total_frames = int(round(dur_total * fps))
    anio_doc = ev.extraer_anio_documento(fecha_doc, cofradia, laminas_texto)
    epoca = ev.obtener_perfil_epoca(anio_doc)
    _, cache = leer_estudio_epoca_sheet(epoca["id"])
    room_u8 = None
    if cache and cache.get("imagen_id"):
        b_e = descargar_drive_por_id(cache["imagen_id"])
        if b_e:
            room_u8 = np.array(bytes_a_imagen_pil(b_e).convert("RGB").resize((1080, 1920), Image.Resampling.LANCZOS))
    if room_u8 is None:
        gen = generar_imagen_ia_gratis(epoca["prompt_room"], width=576, height=1024)
        room_u8 = np.array(gen.resize((1080, 1920), Image.Resampling.LANCZOS)) if gen else np.full((1920, 1080, 3), (34, 24, 19), dtype=np.uint8)
    tb = tuple(json.loads(cache["trabajo_json"])) if (cache and cache.get("trabajo_json")) else tuple(epoca["default_zona"])
    tx1, ty1, tx2, ty2 = int(tb[1]), int(tb[0]), int(tb[3]), int(tb[2])
    if tx1 > tx2:
        tx1, ty1, tx2, ty2 = int(tb[0]), int(tb[1]), int(tb[2]), int(tb[3])
    trabajo_box = (tx1, ty1, tx2, ty2)
    quad_pts = ev.detectar_quad_superficie(room_u8, trabajo_box, epoca["modo_texto"])
    screen_mask = None
    if quad_pts is not None:
        m_u8 = np.zeros((1920, 1080), dtype=np.uint8)
        cv2.fillPoly(m_u8, [quad_pts.astype(np.int32)], 255)
        screen_mask = cv2.GaussianBlur(m_u8, (5, 5), 0).astype(np.float32) / 255.0
    _, pts_manos, _ = ev.detectar_y_validar_manos_21pts(room_u8, epoca["modo_texto"])
    anim_manos = ev.preparar_animador_manos_21pts(room_u8, pts_manos)
    atm_info = ev.preparar_atmosfera_epoca(room_u8, epoca)
    escena_room_25d = ev.Escena25D(room_u8, ev.estimar_profundidad_25d(room_u8), 1080, 1920, base_zoom=1.03)
    papiro_base_rgb, papiro_mask = ev.crear_mascara_papiro_envejecido(860, 810)

    sb = generar_storyboard_huerta(cofradia, periodico, fecha_doc, texto_locucion, laminas_texto, foco=foco, correcciones=correcciones, datos_verificados=datos_verificados)
    ctx_cine, ctx_doc = _ctx_cine_completo(), f"{foco or cofradia} {periodico} {fecha_doc} {texto_locucion} {correcciones}"
    urls_usadas, firmas_vistas, dibujos_data = set(), [], []
    custom_list = escenas_custom or []
    for idx_d in range(3):
        c_item = custom_list[idx_d] if (idx_d < len(custom_list) and isinstance(custom_list[idx_d], dict)) else {}
        c_fid, c_q = str(c_item.get("fileId") or "").strip(), str(c_item.get("query") or "").strip()
        d_info = sb.get("dibujos", [])[idx_d] if idx_d < len(sb.get("dibujos", [])) else {}
        tit_b, tipo_s = (c_q or d_info.get("titulo_breve") or cofradia)[:34], (d_info.get("tipo_sujeto") or "paso_cofradia").strip()
        ent_ex, q_foto = c_q or (d_info.get("entidad_exacta") or tit_b).strip(), c_q or d_info.get("query_foto") or f"{c_q or tit_b} Murcia"
        im_d = None
        if c_fid:
            b_m = descargar_drive_por_id(c_fid)
            if b_m:
                im_d = ev.convertir_a_grabado_pergamino(bytes_a_imagen_pil(b_m), (600, 600))
        if im_d is None:
            fw = ch.buscar_foto_cine_huerta_afinado(ctx_cine, q_foto, ent_ex, tipo_s, foco or cofradia, ctx_doc, urls_usadas, firmas_vistas)
            if fw is not None:
                im_d = ev.convertir_a_grabado_pergamino(fw, (600, 600))
        if im_d is None:
            ref = buscar_referencia_exacta_escena(ent_ex, tipo_s, ctx_doc, urls_usadas, firmas_vistas)
            if ref is not None:
                im_d = ev.convertir_a_grabado_pergamino(ref["pil"], (600, 600))
        if im_d is None and d_info.get("prompt_en") and not c_q:
            cg = generar_imagen_ia_gratis(d_info["prompt_en"], 600, 600)
            if cg is not None:
                im_d = ev.convertir_a_grabado_pergamino(cg, (600, 600))
        if im_d is None:
            fb = lamina_imgs[idx_d] if idx_d < len(lamina_imgs) else orig_img
            im_d = ev.convertir_a_grabado_pergamino(fb, (600, 600)) if fb else Image.new("RGB", (600, 600), "#EDE1C8")
        rgb_d, cnt_d = ev.preparar_trazos_dibujo(im_d, 600, 600, base_bg=(237, 225, 200))
        dibujos_data.append((tit_b, rgb_d, cnt_d, ev.Escena25D(rgb_d, ev.estimar_profundidad_25d(rgb_d), 600, 600, base_zoom=1.0)))

    doc_src = orig_img if orig_img is not None else (lamina_imgs[-1] if lamina_imgs else Image.new("RGB", (740, 440), "#EDE1C8"))
    doc_fit = Image.new("RGB", (740, 440), (237, 225, 200))
    rd = doc_src.width / max(1, doc_src.height)
    dw = min(740, int(440 * rd))
    doc_fit.paste(doc_src.convert("RGB").resize((dw, int(dw / max(0.1, rd))), Image.Resampling.LANCZOS), ((740 - dw) // 2, (440 - int(dw / max(0.1, rd))) // 2))
    escena_doc_25d = ev.Escena25D(np.array(doc_fit), ev.estimar_profundidad_25d(np.array(doc_fit)), 740, 440, base_zoom=1.0)
    logo_rgb, logo_alpha, _ = ev.preparar_emblema_pergamino(logo_img, 180)
    escudo_rgb, escudo_alpha, _ = ev.preparar_emblema_pergamino(escudo_img, 180)
    path_keys = os.path.join(tmp_dir, "escritura.wav")
    pulsos = ev.generar_sonido_escritura_epoca(path_keys, dur_total, epoca["sonido"])
    ass_esc = path_ass.replace("\\", "/").replace(":", "\\:")
    inputs_ff = ["-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24", "-s", "1080x1920", "-r", str(fps), "-i", "-", "-i", path_mp3, "-i", path_keys] + (["-ss", str(marcha_start), "-i", audio_marcha] if audio_marcha else [])
    fade_st = max(0.5, dur_total - 2.2)
    af = (
        f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"loudnorm=I=-16:TP=-2.0:LRA=9,"
        f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS[voz];"
        f"[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=0.09[keys];"
        + (
            f"[3:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_st:.2f}:d=2.2,volume=0.13[mar];"
            f"[voz][keys][mar]amix=inputs=3:duration=longest:dropout_transition=0:normalize=0,"
            f"alimiter=limit=0.89:attack=5:release=50:level=0[aout]"
            if audio_marcha else
            f"[voz][keys]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0,"
            f"alimiter=limit=0.89:attack=5:release=50:level=0[aout]"
        )
    )
    proc = subprocess.Popen(["ffmpeg", "-y", *inputs_ff, "-filter_complex", f"[0:v]ass='{ass_esc}'[vout];{af}", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-maxrate", "460k", "-bufsize", "920k", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out_mp4], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    f_type, f_hook, f_pie = ev.cargar_fuente(ev.FONT_MONO, 24), ev.cargar_fuente(ev.FONT_SERIF_BOLD, 34), ev.cargar_fuente(ev.FONT_SERIF_ITALIC, 20)
    f_hook_end, f_doc_start = int(4.2 * fps), max(int(4.2 * fps) + 120, total_frames - int(9.5 * fps))
    frames_por_dib, frames_respiro = max(60, (f_doc_start - f_hook_end) // max(1, len(dibujos_data))), int(0.65 * fps)
    texto_maquina = (f"{foco or cofradia} • {periodico} ({fecha_doc}) • " + texto_locucion).upper()
    try:
        for f_idx in range(total_frames):
            t_sec, t_glob = f_idx / fps, f_idx / max(1, total_frames - 1)
            frame_src = room_u8.copy()
            ev.animar_manos_con_21_puntos(frame_src, t_sec, pulsos, anim_manos, {}, epoca)
            ev.animar_escritura_epoca_perspectiva(frame_src, t_sec, pulsos, texto_maquina, trabajo_box, quad_pts, screen_mask, epoca, f_idx)
            ev.aplicar_efectos_atmosfera_epoca(frame_src, f_idx, atm_info, trabajo_box)
            escena_room_25d.img = frame_src
            canvas = escena_room_25d.frame(t_glob, amp_x=12.0, amp_y=6.0, zoom_extra=0.04)
            if f_idx < f_hook_end:
                pil_c = Image.fromarray(canvas)
                dc = ImageDraw.Draw(pil_c)
                dc.rectangle([(80, 745), (1000, 910)], fill="#EDE1C8", outline="#6E2625", width=4)
                dc.text((540, 804), (foco or cofradia)[:32].upper(), fill="#6A1B1A", font=f_hook, anchor="mm")
                dc.text((540, 868), f"{periodico} • {fecha_doc}", fill="#3B322E", font=f_type, anchor="mm")
                canvas = np.array(pil_c)
            elif f_idx < f_doc_start:
                rel = f_idx - f_hook_end
                idx_d = min(len(dibujos_data) - 1, rel // frames_por_dib)
                f_loc = rel - idx_d * frames_por_dib
                if f_loc >= frames_respiro:
                    p_loc = min(1.0, (f_loc - frames_respiro) / max(1, frames_por_dib - frames_respiro - 1))
                    tit_b, rgb_d, cnt_d, escena_d_25d = dibujos_data[idx_d]
                    pap = papiro_base_rgb.copy()
                    if p_loc < 0.72:
                        dib = pap[110:710, 130:730].copy()
                        cv2.drawContours(dib, cnt_d[:max(1, int(len(cnt_d) * min(1.0, p_loc / 0.48)))], -1, (58, 26, 24), 2)
                        if p_loc > 0.44:
                            af_d = min(1.0, (p_loc - 0.44) / 0.26)
                            dib = (dib.astype(np.float32) * (1.0 - af_d) + rgb_d.astype(np.float32) * af_d).astype(np.uint8)
                    else:
                        dib = escena_d_25d.frame((p_loc - 0.72) / 0.28, amp_x=15.0, amp_y=10.0, zoom_extra=0.08)
                    pap[110:710, 130:730] = dib
                    pil_p = Image.fromarray(pap)
                    dp = ImageDraw.Draw(pil_p)
                    dp.text((430, 58), tit_b, fill="#6A1B1A", font=f_type, anchor="mm")
                    dp.text((430, 764), f"{(foco or cofradia)[:32]}  •  {fecha_doc}", fill="#5A4A42", font=f_pie, anchor="mm")
                    canvas[105:915, 110:970] = np.clip(canvas[105:915, 110:970].astype(np.float32) * (1.0 - papiro_mask) + np.array(pil_p).astype(np.float32) * papiro_mask, 0, 255).astype(np.uint8)
            else:
                p_loc = (f_idx - f_doc_start) / max(1, total_frames - f_doc_start - 1)
                pap = papiro_base_rgb.copy()
                pap[88:528, 60:800] = escena_doc_25d.frame(p_loc, amp_x=14.0, amp_y=10.0, zoom_extra=0.08)
                for em_rgb, em_alpha, bx in ((escudo_rgb, escudo_alpha, 135), (logo_rgb, logo_alpha, 545)):
                    if em_rgb is not None and em_alpha is not None:
                        pap[558:738, bx:bx+180] = np.clip(pap[558:738, bx:bx+180].astype(np.float32) * (1.0 - em_alpha) + em_rgb.astype(np.float32) * em_alpha, 0, 255).astype(np.uint8)
                pil_p = Image.fromarray(pap)
                dp = ImageDraw.Draw(pil_p)
                dp.rectangle([(55, 26), (805, 74)], fill="#6E2625")
                dp.text((430, 50), "PRUEBA DOCUMENTAL ORIGINAL • COMENTA ARCHIVO", fill="#F4EFE6", font=f_type, anchor="mm")
                canvas[105:915, 110:970] = np.clip(canvas[105:915, 110:970].astype(np.float32) * (1.0 - papiro_mask) + np.array(pil_p).astype(np.float32) * papiro_mask, 0, 255).astype(np.uint8)
            proc.stdin.write(canvas.tobytes())
        proc.stdin.close()
        proc.wait()
    finally:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()


# --- 5º MODO: DOCUMENTAL TV (REMOTION) ---
def construir_reel_documental_tv(tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img, cofradia, periodico, fecha_doc, texto_locucion, laminas_texto, path_mp3, path_srt, dur_audio, audio_marcha, marcha_start, out_mp4, folder_id="", foco="", correcciones="", datos_verificados="", escenas_custom=None):
    remotion_dir = os.path.abspath("remotion_tv")
    if not os.path.isfile(os.path.join(remotion_dir, "package.json")):
        raise RuntimeError("Falta remotion_tv/ en el repositorio.")
    dur_total = min(88.0, max(dur_audio + 2.4, 18.0))
    total_frames = int(math.ceil(dur_total * 30))
    anio_doc = ev.extraer_anio_documento(fecha_doc, cofradia, laminas_texto)
    epoca = ev.obtener_perfil_epoca(anio_doc)
    job_dir = os.path.join(remotion_dir, "public", "job")
    if os.path.exists(job_dir):
        shutil.rmtree(job_dir, ignore_errors=True)
    os.makedirs(job_dir, exist_ok=True)
    torre_pil = ch.descargar_torre_catedral_murcia()
    _, cache = leer_estudio_epoca_sheet(epoca["id"])
    estudio_src = ""
    if cache and cache.get("imagen_id"):
        be = descargar_drive_por_id(cache["imagen_id"])
        if be:
            bytes_a_imagen_pil(be).convert("RGB").save(os.path.join(job_dir, "estudio.jpg"), quality=90)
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

    sb = generar_storyboard_huerta(cofradia, periodico, fecha_doc, texto_locucion, laminas_texto, foco=foco, correcciones=correcciones, datos_verificados=datos_verificados)
    ctx_cine, ctx_doc = _ctx_cine_completo(), f"{foco or cofradia} {periodico} {fecha_doc} {texto_locucion} {correcciones}"
    urls_usadas, firmas_vistas, fotos_reales, custom_list = set(), [], [], (escenas_custom or [])
    for idx in range(3):
        c_item = custom_list[idx] if (idx < len(custom_list) and isinstance(custom_list[idx], dict)) else {}
        c_fid, c_q = str(c_item.get("fileId") or "").strip(), str(c_item.get("query") or "").strip()
        d_info = sb.get("dibujos", [])[idx] if idx < len(sb.get("dibujos", [])) else {}
        tit_b, tipo_s = (c_q or d_info.get("titulo_breve") or cofradia)[:55], (d_info.get("tipo_sujeto") or "paso_cofradia").strip()
        ent_ex, q_foto = c_q or (d_info.get("entidad_exacta") or tit_b).strip(), c_q or d_info.get("query_foto") or f"{c_q or tit_b} Murcia"
        foto = None
        if c_fid:
            bm = descargar_drive_por_id(c_fid)
            if bm:
                foto = bytes_a_imagen_pil(bm).convert("RGB")
        if foto is None:
            foto = ch.buscar_foto_cine_huerta_afinado(ctx_cine, q_foto, ent_ex, tipo_s, foco or cofradia, ctx_doc, urls_usadas, firmas_vistas)
        if foto is None:
            ref = buscar_referencia_exacta_escena(ent_ex, tipo_s, ctx_doc, urls_usadas, firmas_vistas)
            if ref is not None:
                foto = ref.get("pil")
        if foto is not None:
            fotos_reales.append((foto, tit_b))

    escenas, fuentes_laminas = [], (lamina_imgs[:-1] if len(lamina_imgs) > 1 else lamina_imgs)
    for idx in range(max(len(fotos_reales), len(fuentes_laminas))):
        if len(escenas) >= 6:
            break
        if idx < len(fotos_reales):
            im_f, tit_f = fotos_reales[idx]
            fn = f"foto_{idx}.jpg"
            im_f.convert("RGB").save(os.path.join(job_dir, fn), quality=92)
            escenas.append({"imgSrc": f"job/{fn}", "titulo": tit_f, "cita": ""})
        if len(escenas) >= 6:
            break
        if idx < len(fuentes_laminas):
            fn_l = f"lam_{idx}.jpg"
            fuentes_laminas[idx].convert("RGB").save(os.path.join(job_dir, fn_l), quality=92)
            txt_o = laminas_texto[idx] if (idx < len(laminas_texto) and isinstance(laminas_texto[idx], dict)) else {}
            m_c = re.search(r"«([^»]{12,130})»", str(txt_o.get("cuerpo") or ""))
            escenas.append({"imgSrc": f"job/{fn_l}", "titulo": str(txt_o.get("titulo") or cofradia).strip()[:75], "cita": f"«{m_c.group(1)}»" if m_c else ""})
    if not escenas and orig_src:
        escenas.append({"imgSrc": orig_src, "titulo": cofradia, "cita": ""})

    titular_portada = str(laminas_texto[0].get("titulo") or cofradia).strip() if (laminas_texto and isinstance(laminas_texto[0], dict)) else cofradia
    props = {"durationInFrames": total_frames, "cofradia": cofradia, "periodico": periodico, "fechaDoc": fecha_doc, "anio": anio_doc, "epocaNombre": epoca.get("nombre", ""), "titular": titular_portada, "logoSrc": logo_src, "escudoSrc": escudo_src, "origSrc": orig_src, "estudioSrc": estudio_src, "ambienteImgSrc": estudio_src, "ambienteVideoSrc": "", "ambienteFrames": 150, "torreSrc": torre_src, "escenas": escenas, "subtitulos": _leer_bloques_srt(path_srt)}
    with open(os.path.join(remotion_dir, "props.json"), "w", encoding="utf-8") as fp:
        json.dump(props, fp, ensure_ascii=False)
    raw_mp4 = os.path.join(tmp_dir, "remotion_raw.mp4")
    subprocess.run(["npx", "remotion", "render", "src/index.ts", "DocumentalTV", raw_mp4, "--props=./props.json"], cwd=remotion_dir, check=True)
    inputs = ["-i", raw_mp4, "-i", path_mp3] + (["-ss", str(marcha_start), "-i", audio_marcha] if audio_marcha else [])
    af = _construir_filtro_audio_mezcla(1, 2 if audio_marcha else None, dur_total)
    subprocess.run(["ffmpeg", "-y"] + inputs + ["-filter_complex", af, "-map", "0:v", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", "30", "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out_mp4], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    shutil.rmtree(job_dir, ignore_errors=True)


# --- PORTADA DE LUJO 1080x1920 + RETRO-GENERADOR PARA REELS YA PROGRAMADOS ---
def _extraer_gancho_portada(caption: str, laminas_texto: list, cofradia: str) -> str:
    if caption:
        l1 = re.sub(r"[^\w\sáéíóúüñÁÉÍÓÚÜÑ¿?¡!.,:;«»\-]", "", caption.splitlines()[0].strip()).strip()
        if 12 <= len(l1) <= 72 and "archivo" not in l1.lower():
            return l1
    if laminas_texto and isinstance(laminas_texto[0], dict):
        tit = str(laminas_texto[0].get("titulo") or "").strip()
        if tit:
            return tit[:68]
    return re.sub(r"^(🎬 REEL|🧪 REEL TRIAL|🎭 MIXTO|📱 STORY)\s*:\s*", "", str(cofradia or "Semana Santa de Murcia"), flags=re.I).strip()[:55]


def generar_portada_reel_jpg(orig_img, lamina_imgs: list, logo_img, escudo_img, cofradia: str, periodico: str, fecha_doc: str, gancho_txt: str, out_jpg: str) -> str:
    W, H = 1080, 1920
    src = (orig_img or (lamina_imgs[0] if lamina_imgs else Image.new("RGB", (W, H), "#241110"))).convert("RGB")
    rw, rh = src.size
    if rw / max(1, rh) >= W / H:
        nh, nw = H, int(round(H * (rw / max(1, rh))))
    else:
        nw, nh = W, int(round(W / (rw / max(1, rh))))
    cropped = src.resize((nw, nh), Image.Resampling.LANCZOS).crop(((nw - W) // 2, (nh - H) // 2, (nw - W) // 2 + W, (nh - H) // 2 + H)).filter(ImageFilter.GaussianBlur(radius=3))
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    vig = np.clip(1.0 - np.sqrt(((xs - W * 0.5) / (W * 0.65)) ** 2 + ((ys - H * 0.5) / (H * 0.45)) ** 2) * 0.52, 0.25, 1.0)[:, :, None]
    fondo_arr = np.clip(np.array(cropped, dtype=np.float32) * 0.34 * vig + np.array([34.0, 12.0, 12.0], dtype=np.float32) * 0.64, 0, 255).astype(np.uint8)
    canvas = Image.fromarray(fondo_arr).convert("RGBA")
    draw = ImageDraw.Draw(canvas)

    draw.rectangle([(28, 28), (1052, 1892)], outline=(212, 175, 55, 85), width=2)
    draw.rectangle([(52, 448), (1028, 1472)], fill=(20, 9, 9, 178), outline=(212, 175, 55, 225), width=3)
    draw.rectangle([(64, 460), (1016, 1460)], outline=(110, 38, 37, 235), width=2)

    if logo_img is not None:
        draw.rounded_rectangle([(824, 480), (992, 648)], radius=18, fill=(244, 239, 230, 238), outline=(212, 175, 55, 230), width=2)
        _pegar_imagen_proporcional(canvas, logo_img, 834, 490, 148, 148)
    if escudo_img is not None:
        draw.rounded_rectangle([(88, 1280), (242, 1434)], radius=16, fill=(244, 239, 230, 238), outline=(212, 175, 55, 230), width=2)
        _pegar_imagen_proporcional(canvas, escudo_img, 96, 1288, 138, 138)

    anio = ev.extraer_anio_documento(fecha_doc, cofradia, [])
    f_kick, f_anio, f_hook, f_cta, f_sub = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 24), ev.cargar_fuente(ev.FONT_SERIF_BOLD, 132), ev.cargar_fuente(ev.FONT_SERIF_BOLD, 44), ev.cargar_fuente(ev.FONT_SERIF_BOLD, 24), ev.cargar_fuente(ev.FONT_SERIF_ITALIC, 26)
    cof_limpia = re.sub(r"^(🎬 REEL|🧪 REEL TRIAL|🎭 MIXTO|📱 STORY)\s*:\s*", "", str(cofradia or "Semana Santa de Murcia"), flags=re.I).strip()
    draw.text((92, 515), f"ARCHIVO DE HEMEROTECA  •  {cof_limpia[:26].upper()}", fill=(212, 175, 55, 250), font=f_kick)
    draw.line([(92, 555), (795, 555)], fill=(212, 175, 55, 160), width=2)

    anio_str = str(anio) if anio > 1600 else "MURCIA"
    draw.text((543, 694), anio_str, fill=(0, 0, 0, 180), font=f_anio, anchor="mm")
    draw.text((540, 690), anio_str, fill=(244, 239, 230, 255), font=f_anio, anchor="mm")
    draw.line([(380, 780), (700, 780)], fill=(212, 175, 55, 220), width=3)

    palabras, lineas, act = gancho_txt.split(), [], ""
    for w in palabras:
        p = f"{act} {w}".strip()
        if draw.textbbox((0, 0), p, font=f_hook)[2] <= 860 or not act:
            act = p
        else:
            lineas.append(act)
            act = w
    if act:
        lineas.append(act)
    yg = 845
    for lin in lineas[:3]:
        draw.text((542, yg + 2), lin, fill=(0, 0, 0, 190), font=f_hook, anchor="mm")
        draw.text((540, yg), lin, fill=(244, 239, 230, 255), font=f_hook, anchor="mm")
        yg += 56

    y_btn = max(yg + 35, 1085)
    draw.rounded_rectangle([(270, y_btn), (810, y_btn + 62)], radius=31, fill=(106, 27, 26, 245), outline=(212, 175, 55, 235), width=2)
    draw.text((540, y_btn + 31), "▶  VER DOCUMENTAL DE ARCHIVO", fill=(244, 239, 230, 255), font=f_cta, anchor="mm")

    pie_txt = f"{periodico} • {fecha_doc}".strip(" •") if (periodico or fecha_doc) else "Las Correlativas Murcianas"
    draw.text((985, 1345), pie_txt[:42], fill=(229, 216, 191, 245), font=f_sub, anchor="rm")
    draw.text((985, 1385), "@lascorrelativasmurcianas", fill=(212, 175, 55, 235), font=f_kick, anchor="rm")
    canvas.convert("RGB").save(out_jpg, format="JPEG", quality=92)
    return out_jpg


def generar_portadas_reels_programados():
    if not DRIVE_UPLOAD_URL:
        return
    try:
        rows_prog = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Programadas_IG'!A2:N").execute().get("values", [])
        rows_cola = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_REELS}'!A2:N").execute().get("values", [])
    except Exception:
        return

    meta_por_vid = {}
    logo_global_fallback = ""
    for rc in rows_cola:
        if len(rc) > 10 and rc[10] and not logo_global_fallback:
            logo_global_fallback = extraer_drive_id(rc[10])
        vid = str(rc[13] if len(rc) > 13 else "").strip()
        if vid:
            meta_por_vid[vid] = {
                "logo": extraer_drive_id(rc[10] if len(rc) > 10 else ""),
                "esc": extraer_drive_id(rc[11] if len(rc) > 11 else ""),
                "orig": extraer_drive_id(rc[9] if len(rc) > 9 else ""),
                "periodico": rc[3] if len(rc) > 3 else "",
                "fecha": rc[4] if len(rc) > 4 else "",
                "guion": rc[7] if len(rc) > 7 else "[]",
            }

    hechas = 0
    for r in rows_prog:
        if hechas >= 12:
            break
        est = str(r[8] if len(r) > 8 else "").strip().upper()
        if est not in ("PROGRAMADO", "REINTENTO_1", "REINTENTO_2"):
            continue
        folder_id = str(r[5] if len(r) > 5 else "").strip()
        raw_json = str(r[6] if len(r) > 6 else "")
        if not folder_id or '"REEL"' not in raw_json:
            continue
        try:
            vid_id = str(json.loads(raw_json).get("videoFileId") or "")
        except Exception:
            vid_id = ""
        m_meta = meta_por_vid.get(vid_id, {})

        try:
            pay_list = {"accion": "listar_carpeta", "folderId": folder_id}
            if WEBAPP_SECRET:
                pay_list["secret"] = WEBAPP_SECRET
            rl = requests.post(DRIVE_UPLOAD_URL, json=pay_list, allow_redirects=True, timeout=25)
            files = (rl.json().get("files") or []) if (rl.status_code == 200 and rl.text.strip().startswith("{")) else []
        except Exception:
            continue

        nombres = {str(f.get("name", "")).lower(): f.get("id", "") for f in files}
        if "portada_reel_cover.jpg" in nombres:
            continue

        cofradia = str(r[1] if len(r) > 1 else "Semana Santa de Murcia")
        caption = str(r[7] if len(r) > 7 else "")
        logo_id = nombres.get("extra_logo.png") or m_meta.get("logo") or logo_global_fallback
        esc_id = nombres.get("extra_escudo.png") or m_meta.get("esc") or ""
        orig_id = ""
        for nom_l, fid_l in nombres.items():
            if not nom_l.startswith(("lamina_", "extra_", "caption_", "registro_", "reel_", "mixto_", "story_", "auditoria_", "alt_text_")) and nom_l.endswith((".pdf", ".jpg", ".jpeg", ".png")):
                orig_id = fid_l
                break
        if not orig_id:
            orig_id = m_meta.get("orig") or nombres.get("lamina_01.png", "")

        periodico = m_meta.get("periodico", "")
        fecha_doc = m_meta.get("fecha", "")
        if "registro_publicacion.txt" in nombres and (not periodico or not fecha_doc):
            b_reg = descargar_drive_por_id(nombres["registro_publicacion.txt"]).decode("utf-8", errors="ignore")
            mp = re.search(r"Periódico / Fondo:\s*(.+)", b_reg, re.I)
            mf = re.search(r"Ficha histórica:.*?\(([^)]+)\)", b_reg, re.I)
            if mp and not periodico:
                periodico = mp.group(1).strip()
            if mf and not fecha_doc:
                fecha_doc = mf.group(1).strip()

        try:
            lams_txt = json.loads(m_meta.get("guion") or "[]")
        except Exception:
            lams_txt = []

        logo_img = _descargar_pil_seguro(logo_id)
        esc_img = _descargar_pil_seguro(esc_id)
        orig_img = _descargar_pil_seguro(orig_id)
        gancho = _extraer_gancho_portada(caption, lams_txt, cofradia)

        with tempfile.TemporaryDirectory() as tmp_c:
            out_jpg = os.path.join(tmp_c, "portada_reel_cover.jpg")
            generar_portada_reel_jpg(orig_img, [], logo_img, esc_img, cofradia, periodico, fecha_doc, gancho, out_jpg)
            with open(out_jpg, "rb") as fc:
                subir_archivo_generico_a_drive(fc.read(), folder_id, "portada_reel_cover.jpg", "image/jpeg")
        hechas += 1
        print(f"   ✓ [Portada Retroactiva #{hechas}] Creada portada_reel_cover.jpg para: {cofradia}")


def procesar_trabajo(fila: int, row: list):
    id_reel = row[0] if len(row) > 0 else f"REEL_{fila}"
    modo = (row[1] if len(row) > 1 else "CARRUSEL").strip().upper()
    cofradia = row[2] if len(row) > 2 else "Semana Santa de Murcia"
    periodico = row[3] if len(row) > 3 else ""
    fecha_doc = row[4] if len(row) > 4 else ""
    folder_id = extraer_drive_id(row[5] if len(row) > 5 else "")
    caption = row[6] if len(row) > 6 else ""
    guion_str = row[7] if len(row) > 7 else "[]"
    file_ids_str = row[8] if len(row) > 8 else "[]"
    orig_id = extraer_drive_id(row[9] if len(row) > 9 else "")
    logo_id = extraer_drive_id(row[10] if len(row) > 10 else "")
    escudo_id = extraer_drive_id(row[11] if len(row) > 11 else "")
    extra_str = row[16] if len(row) > 16 else ""

    foco, correcciones, locucion_manual, escenas_custom = "", "", "", []
    if extra_str:
        try:
            ej = json.loads(extra_str)
            foco = str(ej.get("foco") or "").strip()
            correcciones = str(ej.get("correcciones") or "").strip()
            locucion_manual = str(ej.get("locucionManual") or "").strip()
            escenas_custom = ej.get("escenasPersonalizadas") or []
        except Exception:
            pass

    cofradia_eff = foco or cofradia
    print(f"-> Procesando {id_reel} | Modo={modo} | Tema={cofradia_eff}")
    actualizar_fila_reel(fila, "PROCESANDO")

    try:
        laminas_texto = json.loads(guion_str)
    except Exception:
        laminas_texto = []
    try:
        file_ids = json.loads(file_ids_str)
    except Exception:
        file_ids = []

    with tempfile.TemporaryDirectory() as tmp_dir:
        lamina_imgs = []
        for fid in file_ids:
            im_l = _descargar_pil_seguro(str(fid))
            if im_l is not None:
                lamina_imgs.append(im_l)
        if not lamina_imgs and modo in ("CARRUSEL", "MIXTO"):
            raise RuntimeError("No se pudieron descargar las láminas PNG de Drive.")

        orig_img = _descargar_pil_seguro(orig_id)
        logo_img = _descargar_pil_seguro(logo_id)
        escudo_img = _descargar_pil_seguro(escudo_id)
        audio_marcha, start_sec = obtener_audio_marcha(tmp_dir)

        if modo == "MIXTO":
            if len(lamina_imgs) < 2:
                raise RuntimeError("El Carrusel Mixto necesita al menos 2 láminas.")
            t1, t_fin = (laminas_texto[0] if laminas_texto else {}), (laminas_texto[-1] if laminas_texto else {})
            voz1 = _titulo_natural_para_tts(t1.get("titulo", ""), cofradia_eff)
            voz2 = _titulo_natural_para_tts(t_fin.get("titulo", ""), "Documento histórico original. Comenta ARCHIVO para recibirlo.")
            if "archivo" not in voz2.lower():
                voz2 += " Comenta ARCHIVO para recibir el documento original."
            p_v1, p_v2 = os.path.join(tmp_dir, "mix_v1.mp3"), os.path.join(tmp_dir, "mix_v2.mp3")
            dv1, dv2 = generar_audio_solo(voz1, p_v1), generar_audio_solo(voz2, p_v2)
            out1, out_fin = os.path.join(tmp_dir, "mixto_01.mp4"), os.path.join(tmp_dir, "mixto_fin.mp4")
            construir_clip_mixto_1x1(tmp_dir, lamina_imgs[0], True, audio_marcha, start_sec, out1, p_v1, dv1)
            construir_clip_mixto_1x1(tmp_dir, lamina_imgs[-1], False, audio_marcha, start_sec + 12, out_fin, p_v2, dv2)
            with open(out1, "rb") as f1:
                r1 = subir_video_a_drive(f1.read(), folder_id, f"mixto_portada_{int(time.time())}.mp4")
            with open(out_fin, "rb") as f2:
                r2 = subir_video_a_drive(f2.read(), folder_id, f"mixto_final_{int(time.time())}.mp4")
            actualizar_fila_reel(fila, "LISTO", json.dumps({"vidFirst": r1.get("id", ""), "vidLast": r2.get("id", "")}), r1.get("url", ""), locucion_txt=f"Portada: {voz1} | Cierre: {voz2}")
            print(f"-> [LISTO MIXTO] {id_reel}")
            return

        datos_verif = ""
        if locucion_manual:
            texto_loc = validar_lexico_nazareno_murciano(re.sub(r"\s+", " ", re.sub(r"[*_#\[\]@]", "", locucion_manual)).strip())
        else:
            datos_verif = _verificar_datos_correccion_ia(cofradia_eff, correcciones)
            pal_obj, max_p = ("90 a 108 palabras exactas", 116) if (modo in ("CRONICA_HUERTA", "DOCUMENTAL_TV", "CINE_HUERTA") or modos_lab.soporta_modo(modo)) else ("55 y 68 palabras exactas", 74)
            texto_loc = generar_guion_locucion(cofradia, periodico, fecha_doc, laminas_texto, caption, palabras_objetivo=pal_obj, max_palabras_tope=max_p, foco=foco, correcciones=correcciones, datos_verificados=datos_verif)

        path_mp3, path_srt, path_ass = os.path.join(tmp_dir, "voz.mp3"), os.path.join(tmp_dir, "subs.srt"), os.path.join(tmp_dir, "subs.ass")
        dur_audio = generar_audio_y_srt(texto_loc, path_mp3, path_srt, path_ass)
        nombre_mp4 = f"reel_{modo.lower()}_{int(time.time())}.mp4"
        out_mp4 = os.path.join(tmp_dir, nombre_mp4)

        if modo == "PERIODICO":
            doc_periodico = orig_img or (lamina_imgs[-1] if lamina_imgs else None)
            if doc_periodico is None:
                raise RuntimeError("Falta imagen original y láminas para modo PERIODICO.")
            construir_reel_periodico(tmp_dir, doc_periodico, logo_img, escudo_img, cofradia_eff, periodico, fecha_doc, path_mp3, path_srt, dur_audio, audio_marcha, start_sec, out_mp4)
        elif modo == "CRONICA_HUERTA":
            construir_reel_cronica_huerta(tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img, cofradia_eff, periodico, fecha_doc, texto_loc, laminas_texto, path_mp3, path_ass, dur_audio, audio_marcha, start_sec, out_mp4, folder_id=folder_id, foco=foco, correcciones=correcciones, datos_verificados=datos_verif, escenas_custom=escenas_custom)
        elif modo == "DOCUMENTAL_TV":
            construir_reel_documental_tv(tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img, cofradia_eff, periodico, fecha_doc, texto_loc, laminas_texto, path_mp3, path_srt, dur_audio, audio_marcha, start_sec, out_mp4, folder_id=folder_id, foco=foco, correcciones=correcciones, datos_verificados=datos_verif, escenas_custom=escenas_custom)
        elif modo == "CINE_HUERTA":
            ch.construir_reel_cine_huerta(
                tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img,
                cofradia_eff, periodico, fecha_doc, texto_loc, laminas_texto,
                path_mp3, path_srt, dur_audio, audio_marcha, start_sec, out_mp4,
                folder_id=folder_id, foco=foco, correcciones=correcciones,
                datos_verificados=datos_verif, escenas_custom=escenas_custom,
                rm_ctx=_ctx_cine_completo()
            )
        elif modos_lab.soporta_modo(modo):
            modos_lab.ejecutar_modo_lab(
                modo, tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img,
                cofradia_eff, periodico, fecha_doc, texto_loc, laminas_texto,
                path_mp3, path_srt, path_ass, dur_audio, audio_marcha, start_sec,
                out_mp4, folder_id=folder_id, foco=foco, correcciones=correcciones,
                datos_verificados=datos_verif, escenas_custom=escenas_custom,
                rm_ctx=_ctx_cine_completo(),
            )
        else:
            construir_reel_carrusel(tmp_dir, lamina_imgs, logo_img, escudo_img, cofradia_eff, periodico, fecha_doc, path_mp3, path_srt, dur_audio, audio_marcha, start_sec, out_mp4)
        try:
            cov_jpg = os.path.join(tmp_dir, "portada_reel_cover.jpg")
            gancho_cov = _extraer_gancho_portada(caption, laminas_texto, cofradia_eff)
            generar_portada_reel_jpg(orig_img, lamina_imgs, logo_img, escudo_img, cofradia_eff, periodico, fecha_doc, gancho_cov, cov_jpg)
            with open(cov_jpg, "rb") as fc:
                subir_archivo_generico_a_drive(fc.read(), folder_id, "portada_reel_cover.jpg", "image/jpeg")
        except Exception as e_cov:
            print(f"   [Aviso portada Reel] {e_cov}")

        with open(out_mp4, "rb") as fm:
            res_drive = subir_video_a_drive(fm.read(), folder_id, nombre_mp4)
        actualizar_fila_reel(fila, "LISTO", res_drive.get("id", ""), res_drive.get("url", ""), locucion_txt=texto_loc)
        print(f"-> [LISTO {modo}] {id_reel} | Portada cover_url subida.")


def main():
    asegurar_pestana_reels()
    if ACCION_REELS in ("preparar_estudios", "preparar_estudio_epoca", "regenerar_epoca"):
        if hasattr(ev, "preparar_estudios_epoca"):
            ev.preparar_estudios_epoca(
                sheets_svc, SHEET_ID, PESTANA_ESTUDIOS,
                generar_imagen_ia_gratis, _llamar_hf_space_wan_i2v,
                descargar_drive_por_id, subir_archivo_generico_a_drive, subir_video_a_drive,
                solo_epoca=SOLO_EPOCA if ACCION_REELS == "regenerar_epoca" else "",
            )
        else:
            print("⚠️ 'preparar_estudios_epoca' no está implementada en estudio_vivo.py.")
        return
    generar_portadas_reels_programados()
    if ACCION_REELS == "generar_portadas_programadas":
        return

    res = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_REELS}'!A1:R").execute()
    rows = res.get("values", [])
    procesados = 0
    for idx, row in enumerate(rows[1:], start=2):
        estado = (row[12] if len(row) > 12 else "").strip().upper()
        if estado in ("PENDIENTE", "SOLICITADO"):
            try:
                procesar_trabajo(idx, row)
                procesados += 1
            except Exception as e:
                print(f"   [ERROR] Fila {idx}: {e}")
                actualizar_fila_reel(idx, f"ERROR: {str(e)[:120]}")
    print(f"-> Fábrica de Reels finalizada. Trabajos procesados: {procesados}")


if __name__ == "__main__":
    main()
