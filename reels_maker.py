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

# --- 1. CONFIGURACIÓN ---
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

    if PESTANA_ESTUDIOS not in existentes:
        sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": PESTANA_ESTUDIOS}}}]},
        ).execute()
        cab_est = [[
            "Epoca_Id", "Nombre", "Imagen_Drive_Id", "Video_Manos_Drive_Id",
            "Ventana_JSON", "Trabajo_JSON", "Y_Corte_Wan", "Modo_Texto", "Fecha_Creacion",
            "Ver_Imagen", "Aprobado", "Ver_Video"
        ]]
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{PESTANA_ESTUDIOS}'!A1:L1",
            valueInputOption="USER_ENTERED",
            body={"values": cab_est},
        ).execute()
    else:
        try:
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_ESTUDIOS}'!L1",
                valueInputOption="USER_ENTERED",
                body={"values": [["Ver_Video"]]},
            ).execute()
        except Exception:
            pass


def leer_estudio_epoca_sheet(epoca_id: str) -> tuple[int, dict] | tuple[None, None]:
    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_ESTUDIOS}'!A2:L"
        ).execute()
        for idx, r in enumerate(res.get("values", [])):
            if r and (r[0] or "").strip() == epoca_id:
                return idx + 2, {
                    "epoca_id": r[0].strip(),
                    "nombre": r[1] if len(r) > 1 else "",
                    "imagen_id": r[2].strip() if len(r) > 2 else "",
                    "video_id": r[3].strip() if len(r) > 3 else "",
                    "ventana_json": r[4] if len(r) > 4 else "",
                    "trabajo_json": r[5] if len(r) > 5 else "",
                    "y_corte_wan": int(r[6]) if len(r) > 6 and str(r[6]).strip().isdigit() else 1140,
                    "modo_texto": (r[7] if len(r) > 7 else "").strip(),
                    "ver_url": r[9] if len(r) > 9 else "",
                    "aprobado": (r[10] if len(r) > 10 else "").strip().upper(),
                    "ver_video": r[11] if len(r) > 11 else "",
                }
    except Exception as e:
        print(f"   [Aviso leyendo {PESTANA_ESTUDIOS}] {e}")
    return None, None


def guardar_estudio_epoca_sheet(fila: int | None, epoca: dict, img_id: str, vid_id: str, ventana: list, trabajo: list, y_corte: int, aprobado: str = "PENDIENTE_REVISION", prev_url: str = ""):
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    url_ver = f"https://drive.google.com/file/d/{img_id}/view" if img_id else ""
    url_vid = prev_url or (f"https://drive.google.com/file/d/{vid_id}/view" if vid_id else "")
    valores = [[
        epoca["id"], epoca["nombre"], img_id, vid_id,
        json.dumps(ventana), json.dumps(trabajo), str(y_corte),
        epoca["modo_texto"], ahora, url_ver, aprobado, url_vid
    ]]
    try:
        if fila is not None:
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_ESTUDIOS}'!A{fila}:L{fila}",
                valueInputOption="USER_ENTERED",
                body={"values": valores},
            ).execute()
        else:
            sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_ESTUDIOS}'!A:L",
                valueInputOption="USER_ENTERED",
                body={"values": valores},
            ).execute()
    except Exception as e:
        print(f"   [Aviso guardando {PESTANA_ESTUDIOS}] {e}")


def actualizar_celda_estudio_sheet(epoca_id: str, col_letra: str, valor: str):
    if not valor:
        return
    fila, _ = leer_estudio_epoca_sheet(epoca_id)
    if fila is None:
        return
    try:
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{PESTANA_ESTUDIOS}'!{col_letra}{fila}",
            valueInputOption="USER_ENTERED",
            body={"values": [[valor]]},
        ).execute()
    except Exception as e:
        print(f"   [Aviso actualizando {col_letra}{fila} en {PESTANA_ESTUDIOS}] {e}")


def intercambiar_estudios_en_sheet(id_a: str, id_b: str):
    fa, ca = leer_estudio_epoca_sheet(id_a)
    fb, cb = leer_estudio_epoca_sheet(id_b)
    if not ca or not cb:
        raise RuntimeError(f"No se encontraron ambas épocas en '{PESTANA_ESTUDIOS}': {id_a}, {id_b}")

    def _escribir_par(fila, c_src):
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{PESTANA_ESTUDIOS}'!C{fila}:H{fila}",
            valueInputOption="USER_ENTERED",
            body={"values": [[
                c_src["imagen_id"], c_src["video_id"], c_src["ventana_json"],
                c_src["trabajo_json"], str(c_src["y_corte_wan"]), c_src["modo_texto"]
            ]]},
        ).execute()
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{PESTANA_ESTUDIOS}'!J{fila}:L{fila}",
            valueInputOption="USER_ENTERED",
            body={"values": [[c_src["ver_url"], c_src["aprobado"], c_src["ver_video"]]]},
        ).execute()

    _escribir_par(fa, cb)
    _escribir_par(fb, ca)
    print(f"   -> Intercambio completado en '{PESTANA_ESTUDIOS}': {id_a} <-> {id_b}")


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
        params={"buscarArchivo": filename, "folderId": folder_id or ""},
        timeout=20,
    )
    if r_find.status_code == 200 and r_find.text.strip().startswith("{"):
        data_find = r_find.json()
        if data_find.get("id"):
            print(f"   -> Archivo recuperado en Drive: {data_find['id']}")
            return data_find

    raise RuntimeError(f"Error subiendo archivo a Drive (HTTP {r.status_code}, {len(data_bytes)//1024} KB): {r.text[:250]}")


def subir_video_a_drive(mp4_bytes: bytes, folder_id: str, filename: str) -> dict:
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

    return subir_archivo_generico_a_drive(mp4_bytes, folder_id, filename, "video/mp4")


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
                    r = requests.get(url, headers=ev.WIKIMEDIA_HEADERS, timeout=30, allow_redirects=True)
                else:
                    r = cffi_requests.get(url, headers=ev.WIKIMEDIA_HEADERS, impersonate="chrome", timeout=30)
                if r.status_code == 200 and len(r.content) > 50_000:
                    with open(dest, "wb") as f:
                        f.write(r.content)
                    print(f"   -> Marcha libre descargada ({len(r.content)//1024} KB): {nombre}")
                    return dest, start_sec
            except Exception as e:
                print(f"   [Aviso descargando {nombre} con {metodo}] {e}")

    return "", 0


def _llamar_ia_guion(prompt: str, temp: float = 0.05) -> str:
    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=20_000))
        for mod in MODELOS_GEMINI:
            try:
                resp = client.models.generate_content(
                    model=mod,
                    contents=prompt,
                    config=types.GenerateContentConfig(temperature=temp),
                )
                if resp.text and len(resp.text.strip()) > 30:
                    return resp.text.strip()
            except Exception as e:
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    break

    if GROQ_API_KEY:
        for mod_groq in ("openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"):
            try:
                r = cffi_requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                    json={"model": mod_groq, "messages": [{"role": "user", "content": prompt}], "temperature": temp, "max_tokens": 1100},
                    timeout=20,
                )
                if r.status_code == 200:
                    txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
                    if len(txt) > 30:
                        return txt
            except Exception:
                pass
    return ""


def _verificar_datos_correccion_ia(cofradia: str, correcciones: str) -> str:
    if not correcciones:
        return ""
    cl = correcciones.lower()
    pide_buscar = any(w in cl for w in ("busca", "dataci", "fecha", "año", "escultor", "equivocad", "correcta", "correcto", "quien hizo", "autor"))
    if not pide_buscar:
        return ""

    prompt_fact = (
        f"Eres un historiador riguroso de la Semana Santa de Murcia.\n"
        f"Cofradía / Contexto: {cofradia}\n"
        f"{GUIA_COFRADIAS_MURCIA}\n\n"
        f"El editor ha pedido esta verificación/corrección histórica:\n'{correcciones}'\n\n"
        f"Investiga y responde en máximo 60 palabras EXACTAS los datos verificados (cofradía correcta, año/datación real del paso o dato histórico solicitado), sin adornos."
    )
    for k in GEMINI_KEYS[:1]:
        for mod in ("gemini-3.5-flash-lite", "gemini-3.8-flash"):
            try:
                client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=18_000))
                resp = client.models.generate_content(
                    model=mod,
                    contents=prompt_fact,
                    config=types.GenerateContentConfig(
                        tools=[types.Tool(google_search=types.GoogleSearch())],
                        temperature=0.0,
                    ),
                )
                if resp.text and len(resp.text.strip()) > 15:
                    print(f"   -> Dato verificado para corrección: {resp.text.strip()[:140]}")
                    return resp.text.strip()
            except Exception:
                pass
    res_alt = _llamar_ia_guion(prompt_fact, temp=0.0)
    if res_alt:
        print(f"   -> Dato verificado (IA): {res_alt[:140]}")
    return res_alt


def _recortar_locucion_por_oraciones(texto: str, max_palabras: int) -> str:
    palabras = texto.split()
    if len(palabras) <= max_palabras:
        return texto
    sub = " ".join(palabras[:max_palabras])
    corte = max(sub.rfind(". "), sub.rfind("! "), sub.rfind("? "))
    if corte > int(len(sub) * 0.55):
        out = sub[:corte + 1].strip()
    else:
        out = sub.rstrip(",;: ") + "."
    if "archivo" not in out.lower():
        out += " Comenta ARCHIVO para recibir el documento original."
    return out


def _titulo_natural_para_tts(titulo: str, fallback: str) -> str:
    t = re.sub(r"\s+", " ", (titulo or "")).strip()
    if not t:
        t = re.sub(r"\s+", " ", (fallback or "Documento histórico de Murcia")).strip()
    if t.isupper():
        t = t[0].upper() + t[1:].lower()
    if not t.endswith((".", "!", "?")):
        t += "."
    return t


def generar_guion_locucion(
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    laminas: list,
    caption: str,
    palabras_objetivo: str = "55 y 68 palabras exactas (resumen ágil de 24 a 32 segundos)",
    max_palabras_tope: int = 74,
    foco: str = "",
    correcciones: str = "",
    datos_verificados: str = "",
) -> str:
    resumen_laminas = []
    for idx, lam in enumerate(laminas, 1):
        tit = str(lam.get("titulo", "")).strip()
        cpo = str(lam.get("cuerpo", "")).strip()
        if tit or cpo:
            resumen_laminas.append(f"Lámina {idx}: {tit}. {cpo}")
    base_laminas = "\n".join(resumen_laminas)[:4200]
    base_caption = (caption or "").strip()[:1400]
    base_editorial = (base_laminas + ("\n\nCAPTION VERIFICADO:\n" + base_caption if base_caption else "")).strip()

    tema_eff = foco or cofradia
    bloque_corr = ""
    if correcciones or datos_verificados:
        bloque_corr = (
            "\n=== CORRECCIONES OBLIGATORIAS DEL EDITOR (CUMPLIR AL 100%) ===\n"
            + (f"Petición del editor: {correcciones}\n" if correcciones else "")
            + (f"Dato verificado históricamente: {datos_verificados}\n" if datos_verificados else "")
            + "Las correcciones del editor prevalecen sobre cualquier error previo de nombre de cofradía o fecha.\n"
        )

    prompt = (
        f"Eres el narrador documental de 'Las Correlativas Murcianas'. "
        f"Redacta un RESUMEN ágil y directo para locutar un Reel sobre '{tema_eff}' ({periodico}, {fecha_doc}) "
        f"de entre {palabras_objetivo}.\n"
        f"{bloque_corr}\n"
        f"REGLAS INQUEBRANTABLES (CERO INVENCIÓN Y FOCO ESTRICTO):\n"
        f"- Céntrate EXCLUSIVAMENTE en '{tema_eff}', sin mezclar contenido de otras cofradías o pasos distintos.\n"
        f"- PROHIBIDO INVENTAR o añadir cualquier dato, fecha, año, nombre, calle, cifra, iglesia o anécdota que NO aparezca en el TEXTO BASE o en las CORRECCIONES VERIFICADAS.\n"
        f"- Resume lo más llamativo de forma clara y dinámica; NO leas párrafos largos ni enumeraciones pesadas.\n"
        f"- Terminología murciana obligatoria: estantes (nunca costaleros), cabo de andas/varas (nunca capataz), mayordomo, capuz, enagüilla, senojil, paso, trono.\n"
        f"- Escribe en castellano correcto CON TODAS SUS TILDES y signos ¿ ¡.\n"
        f"- Empieza con una frase gancho fiel al documento (máximo 10 palabras) y termina invitando brevemente a comentar ARCHIVO para recibir el documento original.\n"
        f"- Sin asteriscos, emojis, corchetes ni acotaciones; SOLO texto corrido para leer.\n\n"
        f"TEXTO BASE VERIFICADO:\n{base_editorial}"
    )
    guion = _llamar_ia_guion(prompt, temp=0.05)
    if guion:
        guion = re.sub(r"[*_#\[\]@]", "", guion)
        guion = re.sub(r"\s+", " ", guion).strip()
        return _recortar_locucion_por_oraciones(guion, max_palabras_tope)

    partes = [f"{str(l.get('titulo', '')).strip()}. {str(l.get('cuerpo', '')).strip()}" for l in laminas[:3]]
    fallback = re.sub(r"\s+", " ", " ".join(partes)).strip()
    return _recortar_locucion_por_oraciones(fallback, min(62, max_palabras_tope))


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


# --- VOZ BLINDADA (NO MODIFICAR) ---
def _sintetizar_gemini_tts(texto: str, path_mp3: str) -> tuple[bool, str]:
    estilo_doc = (
        "Mature adult male Spanish documentary narrator from Spain (authentic European Castilian "
        "accent, never Latin American). Deep warm baritone voice, natural breathing, solemn, "
        "authoritative yet engaging historical storytelling, clear diction and unhurried cadence."
    )
    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options={"api_version": "v1beta", "timeout": 60_000})
        for mod in MODELOS_GEMINI_TTS:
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
                if "429" in str(e1) or "RESOURCE_EXHAUSTED" in str(e1):
                    break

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
            except Exception:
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
    for m_name in ("small", "base"):
        try:
            model = WhisperModel(m_name, device="cpu", compute_type="int8")
            segments, _ = model.transcribe(
                path_audio,
                language="es",
                word_timestamps=True,
                vad_filter=True,
                condition_on_previous_text=False,
                initial_prompt=texto_guia[:350],
            )
            eventos = []
            for seg in segments:
                for w in (getattr(seg, "words", None) or []):
                    wt = (w.word or "").strip()
                    if wt:
                        st = float(w.start)
                        en = max(st + 0.06, min(float(w.end), st + max(0.30, len(wt) * 0.12)))
                        eventos.append((st, en, wt))
            if len(eventos) >= 4:
                print(f"   -> Timestamps Whisper ({m_name}): {len(eventos)} palabras ({eventos[0][0]:.2f}s..{eventos[-1][1]:.2f}s)")
                return eventos
        except Exception as e:
            print(f"   [Aviso alineación Whisper {m_name}] {e}")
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
        orig_norm = [_norm_w(w) for w in orig_words]
        wh_norm = [_norm_w(ev_w[2]) for ev_w in eventos_raw]
        sm = difflib.SequenceMatcher(None, orig_norm, wh_norm, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    anchors[i1 + k] = (eventos_raw[j1 + k][0], eventos_raw[j1 + k][1])
            elif tag == "replace" and (i2 - i1) == (j2 - j1):
                for k in range(i2 - i1):
                    if difflib.SequenceMatcher(None, orig_norm[i1 + k], wh_norm[j1 + k]).ratio() >= 0.72:
                        anchors[i1 + k] = (eventos_raw[j1 + k][0], eventos_raw[j1 + k][1])

    print(f"   -> Anclas de voz alineadas: {len(anchors)}/{n} palabras")

    if len(anchors) >= max(4, int(n * 0.30)):
        idx_sorted = sorted(anchors.keys())
        t_first = max(0.0, anchors[idx_sorted[0]][0] - 0.10)
        t_last = min(duracion, max(anchors[idx_sorted[-1]][1] + 0.12, duracion * 0.85))
        anchors_ext = dict(anchors)
        if 0 not in anchors_ext:
            anchors_ext[0] = (max(0.0, t_first - 0.15 * idx_sorted[0]), t_first + 0.12)
        if (n - 1) not in anchors_ext:
            anchors_ext[n - 1] = (max(anchors[idx_sorted[-1]][1], t_last - 0.30), t_last)

        keys = sorted(anchors_ext.keys())
        for k_i in range(1, len(keys)):
            p_k, c_k = keys[k_i - 1], keys[k_i]
            if anchors_ext[c_k][0] <= anchors_ext[p_k][0]:
                anchors_ext[c_k] = (anchors_ext[p_k][0] + 0.08, max(anchors_ext[c_k][1], anchors_ext[p_k][0] + 0.18))

        word_times = [None] * n
        for k_i in range(len(keys) - 1):
            a, b = keys[k_i], keys[k_i + 1]
            t_a = anchors_ext[a][0]
            t_b = anchors_ext[b][0]
            span = max(0.05 * (b - a), t_b - t_a)
            tot_w = sum(pesos[a:b]) or 1.0
            cur_t = t_a
            for idx_w in range(a, b):
                dw = span * (pesos[idx_w] / tot_w)
                word_times[idx_w] = (cur_t, cur_t + dw)
                cur_t += dw
        prev_end = word_times[n - 2][1] if n > 1 else 0.0
        word_times[n - 1] = (max(prev_end, anchors_ext[n - 1][0]), max(anchors_ext[n - 1][1], prev_end + 0.25))
    else:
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
    grupo_w = []
    grupo_t = []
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

    for i in range(len(bloques)):
        if i > 0 and bloques[i][0] < bloques[i - 1][1] + 0.01:
            bloques[i - 1][1] = max(bloques[i - 1][0] + 0.18, bloques[i][0] - 0.01)
            if bloques[i][0] < bloques[i - 1][1] + 0.01:
                bloques[i][0] = bloques[i - 1][1] + 0.01
        if bloques[i][1] <= bloques[i][0] + 0.15:
            bloques[i][1] = bloques[i][0] + 0.25

    return [(b[0], b[1], b[2]) for b in bloques]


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


def _ejecutar_con_timeout(fn, timeout_s: int, *args):
    import concurrent.futures
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    fut = ex.submit(fn, *args)
    try:
        return fut.result(timeout=timeout_s)
    except concurrent.futures.TimeoutError:
        ex.shutdown(wait=False, cancel_futures=True)
        raise TimeoutError(f"Tiempo agotado ({timeout_s}s)")
    finally:
        ex.shutdown(wait=False)


def generar_audio_solo(texto: str, path_mp3: str) -> float:
    print("   -> Sintetizando locución de clip Mixto (Gemini TTS / Edge-TTS)...")
    ok_gemini, path_wav_tmp = False, ""
    try:
        ok_gemini, path_wav_tmp = _ejecutar_con_timeout(_sintetizar_gemini_tts, 90, texto, path_mp3)
    except Exception as e_tts:
        print(f"   [Aviso] Gemini TTS ({e_tts}); cambiando a respaldo Edge-TTS...")

    if ok_gemini:
        if path_wav_tmp and os.path.exists(path_wav_tmp):
            try:
                os.remove(path_wav_tmp)
            except Exception:
                pass
    else:
        asyncio.run(_sintetizar_edge_tts(texto, path_mp3))

    return obtener_duracion_audio(path_mp3)


def generar_audio_y_srt(texto: str, path_mp3: str, path_srt: str, path_ass: str = "") -> float:
    print("   -> Sintetizando voz (Gemini TTS)...")
    ok_gemini, path_wav_tmp = False, ""
    try:
        ok_gemini, path_wav_tmp = _ejecutar_con_timeout(_sintetizar_gemini_tts, 90, texto, path_mp3)
    except Exception as e_tts:
        print(f"   [Aviso] Gemini TTS ({e_tts}); cambiando a respaldo Edge-TTS...")

    if ok_gemini:
        print("   -> Alineando subtítulos con Whisper...")
        try:
            eventos = _ejecutar_con_timeout(_extraer_timestamps_whisper, 90, path_wav_tmp or path_mp3, texto)
        except Exception as e_wh:
            print(f"   [Aviso] Whisper ({e_wh}); usando alineación proporcional.")
            eventos = []
        if path_wav_tmp and os.path.exists(path_wav_tmp):
            try:
                os.remove(path_wav_tmp)
            except Exception:
                pass
    else:
        print("   -> Respaldo TTS: usando Edge-TTS AlvaroNeural (tono adulto pausado)...")
        eventos = asyncio.run(_sintetizar_edge_tts(texto, path_mp3))

    duracion = obtener_duracion_audio(path_mp3)
    bloques = _alinear_guion_con_timestamps(texto, eventos, duracion)
    if bloques:
        muestra = " | ".join(f"{b[0]:.2f}-{b[1]:.2f}" for b in bloques[:4])
        print(f"   -> Subtítulos alineados ({len(bloques)} bloques, dur={duracion:.2f}s): [{muestra} ...]")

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
            "Style: Default,Liberation Serif,42,&H00F5F0E6,&H000000FF,&H00140E0C,&HBB140E0C,1,0,0,0,100,100,0,0,4,14,0,2,65,65,335,1\n\n"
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
    f_kicker = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 24)
    f_tit = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 34)
    f_sub = ev.cargar_fuente(ev.FONT_SERIF_ITALIC, 24)

    draw.text((88, 92), "LAS CORRELATIVAS MURCIANAS  •  REEL DE ARCHIVO", fill="#5A4A42", font=f_kicker)
    draw.line([(88, 132), (835, 132)], fill="#8C7369", width=2)
    titulo = (cofradia or "SEMANA SANTA DE MURCIA").upper()[:36]
    draw.text((88, 152), titulo, fill="#6A1B1A", font=f_tit)
    sub = f"{periodico} ({fecha_doc})".strip(" ()")
    if sub:
        draw.text((88, 200), sub[:52], fill="#3B322E", font=f_sub)


def _construir_filtro_audio_mezcla(idx_voz: int, idx_marcha: int | None, dur_total: float, idx_campana: int | None = None) -> str:
    if idx_campana is not None and idx_marcha is not None:
        fade_out_st = max(0.5, dur_total - 1.8)
        return (
            f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=1.25[voz];"
            f"[{idx_marcha}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,"
            f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_out_st:.2f}:d=1.8,volume=0.20[mar];"
            f"[{idx_campana}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=0.22[cam];"
            f"[voz][mar][cam]amix=inputs=3:duration=longest:dropout_transition=0,volume=2.0[aout]"
        )
    if idx_marcha is not None:
        fade_out_st = max(0.5, dur_total - 1.8)
        return (
            f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=1.25[voz];"
            f"[{idx_marcha}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,"
            f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_out_st:.2f}:d=1.8,volume=0.20[mar];"
            f"[voz][mar]amix=inputs=2:duration=longest:dropout_transition=0,volume=2.0[aout]"
        )
    return (
        f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS[aout]"
    )


def construir_clip_mixto_1x1(
    tmp_dir: str,
    lam_img: Image.Image,
    es_portada: bool,
    audio_path: str,
    audio_start: int,
    out_mp4: str,
    path_voz_mp3: str = "",
    dur_voz: float = 0.0,
):
    dur_base = 5.0 if es_portada else 6.5
    dur = max(dur_base, dur_voz + 1.4) if (path_voz_mp3 and dur_voz > 0) else dur_base
    frames = int(math.ceil(dur * 30))

    png_path = os.path.join(tmp_dir, f"mix_src_{'1' if es_portada else 'fin'}.png")
    lam_img.convert("RGB").resize((1080, 1080), Image.Resampling.LANCZOS).save(png_path, quality=95)

    if es_portada:
        zp = f"z='1.0+0.16*(on/{frames})':x='(iw-iw/zoom)*0.45':y='(ih-ih/zoom)*0.22'"
    else:
        zp = f"z='1.0+0.24*(on/{frames})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.48'"

    vf = f"scale=2160:2160,zoompan={zp}:d={frames}:s=1080x1080:fps=30,format=yuv420p"

    if path_voz_mp3 and os.path.exists(path_voz_mp3):
        inputs_cmd = ["-loop", "1", "-i", png_path, "-i", path_voz_mp3]
        idx_marcha = None
        if audio_path:
            inputs_cmd.extend(["-ss", str(audio_start), "-i", audio_path])
            idx_marcha = 2
        af = _construir_filtro_audio_mezcla(1, idx_marcha, dur)
        subprocess.run(
            ["ffmpeg", "-y"] + inputs_cmd + [
                "-filter_complex", f"[0:v]{vf}[vout];{af}",
                "-map", "[vout]", "-map", "[aout]",
                "-t", f"{dur:.2f}", "-r", "30", "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
                "-c:v", "libx264", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
                "-crf", "24", "-maxrate", "1200k", "-bufsize", "2400k",
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "96k",
                "-movflags", "+faststart", out_mp4
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    elif audio_path:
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
    dur_total = min(88.0, max(dur_audio + 2.2, 16.0))
    trans_dur = 0.40 if n > 1 else 0.0
    frames_clip = max(66, int(math.ceil((dur_total + (n - 1) * trans_dur) * 30.0 / n)) + 2)
    dur_clip = frames_clip / 30.0
    print(f"   -> Sincronización Carrusel: voz={dur_audio:.2f}s | video={dur_total:.2f}s | {n} láminas ({dur_clip:.2f}s c/u)")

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

        f_ind = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 20)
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
            offset = max(0.2, (k + 1) * (dur_clip - trans_dur))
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
    dur_total = min(88.0, max(dur_audio + 2.2, 16.0))
    total_frames = int(math.ceil(dur_total * 30)) + 2
    print(f"   -> Sincronización Periódico: voz={dur_audio:.2f}s | video={dur_total:.2f}s ({total_frames} frames)")

    overlay = Image.new("RGBA", (1080, 1920), "#F4EFE6")
    draw = ImageDraw.Draw(overlay)
    draw.rectangle([(42, 42), (1038, 1878)], outline="#6E2625", width=4)

    _dibujar_cabecera_vertical(draw, cofradia, periodico, fecha_doc)
    _pegar_imagen_proporcional(overlay, logo_img, 868, 70, 126, 126)
    _pegar_imagen_proporcional(overlay, escudo_img, 82, 1756, 86, 86)

    draw.rectangle([(70, 285), (1010, 1385)], fill=(0, 0, 0, 0), outline="#6E2625", width=4)
    f_pie = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 22)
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
        f"color=c=#F4EFE6:s=1080x1920:d={dur_total + 0.2:.2f}:r=30[base];"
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


def construir_reel_documental_tv(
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
    path_srt: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
    folder_id: str = "",
    foco: str = "",
    correcciones: str = "",
    datos_verificados: str = "",
):
    remotion_dir = os.path.abspath("remotion_tv")
    if not os.path.isfile(os.path.join(remotion_dir, "package.json")):
        raise RuntimeError("Falta la carpeta remotion_tv/ en el repositorio para el modo DOCUMENTAL_TV.")

    dur_total = min(88.0, max(dur_audio + 2.4, 18.0))
    total_frames = int(math.ceil(dur_total * 30))
    anio_doc = ev.extraer_anio_documento(fecha_doc, cofradia, laminas_texto)
    epoca = ev.obtener_perfil_epoca(anio_doc)

    job_dir = os.path.join(remotion_dir, "public", "job")
    if os.path.exists(job_dir):
        shutil.rmtree(job_dir, ignore_errors=True)
    os.makedirs(job_dir, exist_ok=True)

    torre_pil = descargar_torre_catedral_murcia()
    room_rgb, _, _, _, _, _, _, epoca_eff, _ = construir_habitacion_realista_con_catedral(
        torre_pil, epoca, tmp_dir, folder_id_cache=folder_id
    )

    estudio_src = ""
    if room_rgb is not None:
        Image.fromarray(room_rgb).save(os.path.join(job_dir, "estudio.jpg"), quality=90)
        estudio_src = "job/estudio.jpg"

    torre_src = ""
    if torre_pil is not None:
        torre_pil.convert("RGB").save(os.path.join(job_dir, "torre.jpg"), quality=88)
        torre_src = "job/torre.jpg"

    logo_src = ""
    if logo_img is not None:
        logo_img.save(os.path.join(job_dir, "logo.png"))
        logo_src = "job/logo.png"

    escudo_src = ""
    if escudo_img is not None:
        escudo_img.save(os.path.join(job_dir, "escudo.png"))
        escudo_src = "job/escudo.png"

    orig_src = ""
    if orig_img is not None:
        orig_img.convert("RGB").save(os.path.join(job_dir, "orig.jpg"), quality=92)
        orig_src = "job/orig.jpg"

    sb = generar_storyboard_huerta(
        cofradia, periodico, fecha_doc, texto_locucion, laminas_texto,
        foco=foco, correcciones=correcciones, datos_verificados=datos_verificados,
    )
    ctx_doc = f"{foco or cofradia} {periodico} {fecha_doc} {texto_locucion} {correcciones}"
    urls_usadas, firmas_vistas = set(), []
    fotos_reales = []
    for d_info in sb.get("dibujos", [])[:3]:
        tit_b = d_info.get("titulo_breve", cofradia)[:55]
        tipo_s = (d_info.get("tipo_sujeto") or "paso_cofradia").strip()
        ent_ex = (d_info.get("entidad_exacta") or tit_b).strip()
        q_foto = d_info.get("query_foto") or f"{ent_ex} Murcia"
        foto = buscar_foto_real_web_escena(q_foto, ent_ex, tipo_s, ctx_doc, urls_usadas, firmas_vistas)
        if foto is None:
            ref = buscar_referencia_exacta_escena(ent_ex, tipo_s, ctx_doc, urls_usadas, firmas_vistas)
            if ref is not None:
                foto = ref.get("pil")
        if foto is not None:
            fotos_reales.append((foto, tit_b))

    escenas = []
    fuentes_laminas = lamina_imgs[:-1] if len(lamina_imgs) > 1 else lamina_imgs
    max_esc = max(len(fotos_reales), len(fuentes_laminas))
    for idx in range(max_esc):
        if len(escenas) >= 6:
            break
        if idx < len(fotos_reales):
            im_f, tit_f = fotos_reales[idx]
            fname_f = f"foto_{idx}.jpg"
            im_f.convert("RGB").save(os.path.join(job_dir, fname_f), quality=92)
            txt_obj = laminas_texto[idx] if (idx < len(laminas_texto) and isinstance(laminas_texto[idx], dict)) else {}
            cuerpo = str(txt_obj.get("cuerpo") or "").strip()
            m_cita = re.search(r"«([^»]{12,130})»", cuerpo)
            cita = f"«{m_cita.group(1)}»" if m_cita else ""
            escenas.append({"imgSrc": f"job/{fname_f}", "titulo": tit_f, "cita": cita})
        if len(escenas) >= 6:
            break
        if idx < len(fuentes_laminas):
            fname_l = f"lam_{idx}.jpg"
            fuentes_laminas[idx].convert("RGB").save(os.path.join(job_dir, fname_l), quality=92)
            txt_obj = laminas_texto[idx] if (idx < len(laminas_texto) and isinstance(laminas_texto[idx], dict)) else {}
            tit_l = str(txt_obj.get("titulo") or cofradia).strip()[:75]
            cuerpo = str(txt_obj.get("cuerpo") or "").strip()
            m_cita = re.search(r"«([^»]{12,130})»", cuerpo)
            cita = f"«{m_cita.group(1)}»" if m_cita else ""
            escenas.append({"imgSrc": f"job/{fname_l}", "titulo": tit_l, "cita": cita})

    if not escenas and orig_src:
        escenas.append({"imgSrc": orig_src, "titulo": cofradia, "cita": ""})

    titular_portada = str(laminas_texto[0].get("titulo") or cofradia).strip() if (laminas_texto and isinstance(laminas_texto[0], dict)) else cofradia

    props = {
        "durationInFrames": total_frames,
        "cofradia": cofradia,
        "periodico": periodico,
        "fechaDoc": fecha_doc,
        "anio": anio_doc,
        "epocaNombre": epoca_eff.get("nombre", ""),
        "titular": titular_portada,
        "logoSrc": logo_src,
        "escudoSrc": escudo_src,
        "origSrc": orig_src,
        "estudioSrc": estudio_src,
        "ambienteImgSrc": estudio_src,
        "ambienteVideoSrc": "",
        "ambienteFrames": 150,
        "torreSrc": torre_src,
        "escenas": escenas,
        "subtitulos": _leer_bloques_srt(path_srt),
    }

    with open(os.path.join(remotion_dir, "props.json"), "w", encoding="utf-8") as fp:
        json.dump(props, fp, ensure_ascii=False)

    raw_mp4 = os.path.join(tmp_dir, "remotion_raw.mp4")
    print(f"   -> Renderizando Documental TV Barroco con Remotion ({total_frames} frames, {dur_total:.2f}s, {len(escenas)} escenas)...")
    subprocess.run(
        ["npx", "remotion", "render", "src/index.ts", "DocumentalTV", raw_mp4, "--props=./props.json"],
        cwd=remotion_dir,
        check=True,
    )

    inputs = ["-i", raw_mp4, "-i", path_mp3]
    idx_marcha = None
    if audio_marcha:
        inputs.extend(["-ss", str(marcha_start), "-i", audio_marcha])
        idx_marcha = 2

    af = _construir_filtro_audio_mezcla(1, idx_marcha, dur_total)
    subprocess.run(
        ["ffmpeg", "-y"] + inputs + [
            "-filter_complex", af,
            "-map", "0:v", "-map", "[aout]",
            "-t", f"{dur_total:.2f}", "-r", "30",
            "-c:v", "copy",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "64k",
            "-movflags", "+faststart", out_mp4,
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    shutil.rmtree(job_dir, ignore_errors=True)


# ==============================================================================
# 4º MODO: CRÓNICA EN PAPIRO + AMBIENTACIÓN REALISTA POR ÉPOCA + BÚSQUEDA PRECISA
# ==============================================================================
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
            headers=ev.WIKIMEDIA_HEADERS,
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
            r_img = requests.get(img_url, headers=ev.WIKIMEDIA_HEADERS, timeout=25)
            if r_img.status_code == 200 and len(r_img.content) > 5000:
                pil_ref = Image.open(io.BytesIO(r_img.content)).convert("RGB")
                desc_meta = (((ii.get("extmetadata") or {}).get("ImageDescription") or {}).get("value") or "")
                cats_meta = (((ii.get("extmetadata") or {}).get("Categories") or {}).get("value") or "")
                desc_clean = re.sub(r"<[^>]+>", " ", f"{desc_meta} {cats_meta}").strip()[:350]
                return {"titulo": titulo_archivo, "url": img_url, "pil": pil_ref, "desc": desc_clean}
    except Exception as e:
        print(f"   [Aviso descargando ref Wikimedia {titulo_archivo}] {e}")
    return None


def descargar_torre_catedral_murcia() -> Image.Image | None:
    for tit in ev.TORRE_CATEDRAL_MURCIA_FILES:
        item = _descargar_archivo_wikimedia(tit)
        if item and item.get("pil") is not None:
            print(f"   -> Torre REAL de la Catedral de Murcia descargada: {tit}")
            return item["pil"]
    return None


def _contiene_lugar_foraneo(texto: str, contexto_permitido: str = "") -> bool:
    t_low = (texto or "").lower()
    ctx_low = (contexto_permitido or "").lower()
    for lug in ev.LUGARES_FORANEOS_PROHIBIDOS:
        if re.search(rf"\b{re.escape(lug)}\b", t_low) and lug not in ctx_low:
            return True
    if "cartagena" in t_low and "cartagena" not in ctx_low:
        return True
    if "lorca" in t_low and "lorca" not in ctx_low:
        return True
    return False


def _contiene_otra_cofradia(texto: str, contexto_permitido: str = "") -> bool:
    t_low = (texto or "").lower()
    ctx_low = (contexto_permitido or "").lower()
    for cof in COFRADIAS_COMPETIDORAS_MURCIA:
        if re.search(rf"\b{re.escape(cof)}\b", t_low) and not re.search(rf"\b{re.escape(cof)}\b", ctx_low):
            return True
    for tmp in TEMPLOS_COMPETIDORES_MURCIA:
        if tmp in t_low and tmp not in ctx_low:
            return True
    return False


def _palabras_clave_distintivas(texto: str) -> list:
    tokens = re.findall(r"[a-záéíóúüñ]{4,}", (texto or "").lower())
    return [t for t in tokens if t not in STOPWORDS_BUSQUEDA]


def _coincide_entidad(texto_candidato: str, entidad_exacta: str, query_foto: str) -> bool:
    claves = _palabras_clave_distintivas(entidad_exacta) or _palabras_clave_distintivas(query_foto)
    if not claves:
        return True
    t_low = (texto_candidato or "").lower()
    return any(re.search(rf"\b{re.escape(c)}\b", t_low) for c in claves)


def _queries_cortas_limpias(entidad_exacta: str, query_foto: str) -> list:
    raw = re.sub(r"\s+", " ", (query_foto or entidad_exacta or "")).strip()
    claves = _palabras_clave_distintivas(entidad_exacta)
    q_list = []
    if claves:
        q_corta = " ".join(claves[:3]) + " Murcia"
        q_list.append(q_corta)
    if raw:
        if "murcia" not in raw.lower():
            raw = f"{raw} Murcia"
        if raw not in q_list:
            q_list.append(raw)
    if entidad_exacta and len(entidad_exacta.split()) <= 6:
        q_e = entidad_exacta if "murcia" in entidad_exacta.lower() else f"{entidad_exacta} Murcia"
        if q_e not in q_list:
            q_list.append(q_e)
    return q_list[:3]


def _firma_visual_img(pil_img: Image.Image) -> np.ndarray:
    arr = np.array(pil_img.convert("L").resize((24, 24), Image.Resampling.BILINEAR), dtype=np.float32)
    return arr.flatten()


def _es_duplicada_visual(pil_img: Image.Image, firmas_vistas: list) -> bool:
    if not firmas_vistas:
        return False
    v = _firma_visual_img(pil_img)
    v_n = (v - v.mean()) / (v.std() + 1e-5)
    for prev in firmas_vistas:
        if float(np.mean(np.abs(v - prev))) < 14.0:
            return True
        prev_n = (prev - prev.mean()) / (prev.std() + 1e-5)
        cos = float(np.dot(v_n, prev_n) / len(v_n))
        if cos > 0.89:
            return True
    return False


def _parsear_json_vision(txt: str) -> dict | None:
    try:
        limpio = txt.replace("```json", "").replace("```", "").strip()
        p, u = limpio.find("{"), limpio.rfind("}")
        if p != -1 and u > p:
            return json.loads(limpio[p:u + 1])
    except Exception:
        pass
    return None


def _verificar_foto_web_escena(pil_img: Image.Image, entidad_exacta: str, tipo_sujeto: str, query_foto: str, contexto: str, caption_fuente: str = "") -> bool:
    if not GEMINI_KEYS and not GROQ_API_KEY:
        return False
    buf = io.BytesIO()
    pil_img.convert("RGB").resize((480, 480), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=80)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

    ent_low = (entidad_exacta or "").lower()
    pide_nazarenos = any(w in ent_low for w in ("nazareno", "nazarenos", "penitente", "túnica", "tunica", "capirote", "capuz", "procesion", "procesión"))
    pide_cristo = any(w in ent_low for w in ("cristo", "jesús", "jesus", "gran poder", "nazareno", "resucitado", "yacente", "oración", "oracion")) and not pide_nazarenos
    pide_virgen = any(w in ent_low for w in ("virgen", "dolorosa", "angustias", "gloriosa", "soledad", "maría", "maria")) and not pide_nazarenos

    regla_iconografia = ""
    if tipo_sujeto == "paso_cofradia":
        if pide_nazarenos:
            regla_iconografia = " DEBE mostrar nazarenos, penitentes o cortejo procesional de esa cofradía en Murcia."
        elif pide_cristo and not pide_virgen:
            regla_iconografia = " Si la entidad pedida es un Cristo/Nazareno y en la foto SOLO sale una Virgen/Dolorosa sola, RECHAZA (valido: false)."
        elif pide_virgen and not pide_cristo:
            regla_iconografia = " Si la entidad pedida es una Virgen y en la foto SOLO sale un Cristo, RECHAZA (valido: false)."

    regla_tipo = {
        "iglesia": "DEBE verse claramente la arquitectura (fachada, torre o interior) de ESE templo concreto; RECHAZA si se ve un paso procesional o nazarenos en la calle en lugar de la iglesia.",
        "paso_cofradia": f"DEBE corresponder específicamente a ESE paso, imagen sagrada, nazarenos o cofradía concreta; RECHAZA si es otra cofradía distinta o una iglesia vacía.{regla_iconografia}",
        "escultor_persona": "DEBE ser retrato, busto, firma o taller histórico de esa persona o escultor (no otro paso cualquiera ni gente moderna).",
        "prensa_ciudad": "DEBE ser portada o página de ese periódico, imprenta histórica o vista urbana/monumental antigua de Murcia (RECHAZA retratos modernos o logotipos de TV).",
    }.get(tipo_sujeto, "DEBE representar fielmente el sujeto histórico exacto pedido.")

    fuente_txt = f"\nPIE DE FOTO / TÍTULO DE LA WEB DE ORIGEN: {caption_fuente[:220]}" if caption_fuente else ""
    prompt = (
        f"Eres un historiador estricto de Murcia (España). Inspecciona esta foto descargada para:\n"
        f"ENTIDAD EXACTA REQUERIDA: '{entidad_exacta}' (tipo: {tipo_sujeto}).\n"
        f"CONTEXTO DEL DOCUMENTO: {contexto[:200]}.{fuente_txt}\n"
        f"1) Escribe en 'que_ves' exactamente qué aparece en la imagen (máx 12 palabras).\n"
        f"2) {regla_tipo}\n"
        f"3) Si el pie de foto/título de origen menciona otra cofradía, otro templo u otro escultor distinto a '{entidad_exacta}', RECHÁZALA (valido: false).\n"
        f"4) RECHAZA también si hay marcas de agua, escudos sueltos pequeños, carteles modernos o arquitectura hispanoamericana.\n"
        f"Responde SOLO JSON: {{\"que_ves\": \"...\", \"valido\": true/false}}"
    )
    if GROQ_API_KEY:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={
                    "model": "qwen/qwen3.8-27b", "temperature": 0.0, "max_tokens": 140,
                    "reasoning_effort": "none", "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}],
                },
                timeout=14,
            )
            if r.status_code == 200:
                res = _parsear_json_vision(r.json()["choices"][0]["message"]["content"])
                if res is not None and "valido" in res:
                    ok = bool(res["valido"])
                    print(f"   [Filtro Web Groq '{entidad_exacta}'] vio='{res.get('que_ves', '')}' -> valido={ok}")
                    return ok
        except Exception:
            pass
    for k in GEMINI_KEYS[:1]:
        for mod in ("gemini-3.5-flash-lite", "gemini-3.8-flash"):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent",
                    headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                    json={
                        "contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 140},
                    },
                    timeout=14,
                )
                if r.status_code == 200:
                    res = _parsear_json_vision(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                    if res is not None and "valido" in res:
                        ok = bool(res["valido"])
                        print(f"   [Filtro Web '{entidad_exacta}'] vio='{res.get('que_ves', '')}' -> valido={ok}")
                        return ok
            except Exception:
                pass
    return False


def _buscar_bing_images_directo(queries: list, entidad_exacta: str, contexto: str, urls_usadas: set) -> list:
    out = []
    vistas = set()
    s = cffi_requests.Session(impersonate="chrome")
    for q in queries:
        try:
            url = f"https://www.bing.com/images/async?q={urllib.parse.quote(q)}&first=1&count=20&adlt=moderate"
            r = s.get(url, timeout=14)
            if r.status_code != 200:
                continue
            for m in re.finditer(r'\bm=["\'](\{.*?\})["\']', r.text):
                try:
                    meta = json.loads(html_lib.unescape(m.group(1)))
                    murl = (meta.get("murl") or "").strip()
                    turl = (meta.get("turl") or "").strip()
                    tit = (meta.get("t") or "").strip()
                    purl = (meta.get("purl") or "").strip()
                    combo = f"{tit} {purl} {murl}"
                    if not murl or murl in urls_usadas or murl in vistas:
                        continue
                    if _contiene_lugar_foraneo(combo, contexto) or _contiene_otra_cofradia(combo, contexto):
                        continue
                    if not _coincide_entidad(combo, entidad_exacta, q):
                        continue
                    vistas.add(murl)
                    out.append(([murl, turl], f"BingDirecto:{urllib.parse.urlparse(purl).netloc or 'bing'}", tit))
                except Exception:
                    continue
            if len(out) >= 10:
                break
        except Exception as e:
            print(f"   [Bing directo aviso '{q}'] {e}")
    return out[:12]


def _buscar_paginas_google_y_ddg(queries: list, entidad_exacta: str, contexto: str) -> list:
    urls_paginas = []
    vistas = set()

    for k in GEMINI_KEYS[:1]:
        try:
            client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=15_000))
            resp = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=f"Busca páginas web oficiales, hemerotecas y reportajes en español con fotografías reales de: {queries[0]}.",
                config=types.GenerateContentConfig(
                    tools=[types.Tool(google_search=types.GoogleSearch())],
                    temperature=0.0,
                ),
            )
            cands = getattr(resp, "candidates", None) or []
            if cands:
                gm = getattr(cands[0], "grounding_metadata", None)
                for ch in (getattr(gm, "grounding_chunks", None) or []):
                    w_obj = getattr(ch, "web", None)
                    uri = getattr(w_obj, "uri", "") if w_obj else ""
                    tit = getattr(w_obj, "title", "") if w_obj else ""
                    if uri and uri not in vistas and not _contiene_otra_cofradia(tit, contexto):
                        vistas.add(uri)
                        urls_paginas.append((uri, tit))
        except Exception as e:
            print(f"   [Google Grounding aviso] {str(e)[:120]}")

    if ev.DDGS is not None:
        for q_t in queries[:2]:
            try:
                ddgs = ev.DDGS(timeout=12)
                for it in list(ddgs.text(q_t, region="es-es", max_results=6)):
                    u = it.get("href") or it.get("url") or ""
                    tit = f"{it.get('title') or ''} {it.get('body') or ''}"
                    if (
                        u and u.startswith("http") and u not in vistas
                        and not _contiene_lugar_foraneo(tit, contexto)
                        and not _contiene_otra_cofradia(tit, contexto)
                    ):
                        vistas.add(u)
                        urls_paginas.append((u, it.get("title") or ""))
            except Exception:
                pass
            if len(urls_paginas) >= 8:
                break

    return urls_paginas[:8]


def _extraer_imagenes_de_pagina(url_pag: str, tit_pag: str, entidad_exacta: str, query_foto: str, contexto: str, urls_usadas: set) -> list:
    html_txt = ""
    for metodo in ("requests", "cffi"):
        try:
            r = (
                requests.get(url_pag, headers=ev.WEB_HEADERS, timeout=10, allow_redirects=True)
                if metodo == "requests"
                else cffi_requests.get(url_pag, headers=ev.WEB_HEADERS, impersonate="chrome", timeout=10)
            )
            if r.status_code == 200 and "text/html" in (r.headers.get("content-type") or "").lower():
                html_txt = r.text
                url_pag = str(getattr(r, "url", url_pag) or url_pag)
                break
        except Exception:
            pass
    if not html_txt:
        return []

    m_tit = re.search(r"<title[^>]*>(.*?)</title>", html_txt, re.IGNORECASE | re.DOTALL)
    page_title = re.sub(r"\s+", " ", html_lib.unescape(m_tit.group(1) if m_tit else tit_pag)).strip()
    if _contiene_lugar_foraneo(page_title, contexto) or _contiene_otra_cofradia(page_title, contexto):
        return []

    claves = _palabras_clave_distintivas(entidad_exacta) or _palabras_clave_distintivas(query_foto)
    title_match = _coincide_entidad(page_title, entidad_exacta, query_foto)
    encontradas = []

    for pat in (
        r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
        r'<meta[^>]+name=["\']twitter:image["\'][^>]+content=["\']([^"\']+)["\']',
    ):
        for m in re.finditer(pat, html_txt, re.IGNORECASE):
            u_abs = urllib.parse.urljoin(url_pag, html_lib.unescape(m.group(1).strip()))
            if u_abs not in urls_usadas and not _contiene_otra_cofradia(u_abs, contexto):
                encontradas.append((u_abs, page_title, 3 if title_match else 1))

    for m in re.finditer(r"<img\b([^>]+)>", html_txt, re.IGNORECASE):
        attrs = m.group(1)
        m_src = re.search(r'(?:data-src|data-lazy-src|src)=["\']([^"\']+)["\']', attrs, re.IGNORECASE)
        if not m_src:
            continue
        raw_src = html_lib.unescape(m_src.group(1).strip())
        if not raw_src or raw_src.startswith("data:"):
            continue
        u_abs = urllib.parse.urljoin(url_pag, raw_src)
        low_u = u_abs.lower()
        if any(bad in low_u for bad in ("logo", "escudo", "icon", "favicon", "avatar", "sprite", "banner", "emoji", "ads", ".svg", ".gif", "pixel", "wp-includes")):
            continue
        if u_abs in urls_usadas or _contiene_otra_cofradia(low_u, contexto):
            continue
        m_alt = re.search(r'(?:alt|title)=["\']([^"\']*)["\']', attrs, re.IGNORECASE)
        alt_txt = html_lib.unescape(m_alt.group(1).strip()) if m_alt else ""
        if _contiene_otra_cofradia(alt_txt, contexto):
            continue
        score = 0
        if any(c in low_u for c in claves):
            score += 3
        if _coincide_entidad(alt_txt, entidad_exacta, query_foto):
            score += 3
        if title_match:
            score += 1
        if score >= (1 if title_match else 2):
            encontradas.append((u_abs, f"{page_title} | {alt_txt}".strip(" |"), score))

    encontradas.sort(key=lambda x: x[2], reverse=True)
    return [(u, f"WebPage:{urllib.parse.urlparse(url_pag).netloc}", cap) for u, cap, _ in encontradas[:6]]


def _buscar_wikipedia_es_fotos(queries: list, entidad_exacta: str, contexto: str, urls_usadas: set) -> list:
    out = []
    claves = _palabras_clave_distintivas(entidad_exacta)
    for q in queries[:2]:
        try:
            r_wp = requests.get(
                "https://es.wikipedia.org/w/api.php",
                params={"action": "query", "generator": "search", "gsrsearch": q, "gsrlimit": 5, "prop": "pageimages|images|extracts", "piprop": "original|thumbnail", "pithumbsize": 1024, "imlimit": 20, "exintro": 1, "explaintext": 1, "exchars": 350, "format": "json"},
                headers=ev.WIKIMEDIA_HEADERS, timeout=12,
            )
            if r_wp.status_code != 200:
                continue
            archivos_a_resolver = []
            for _, p in ((r_wp.json().get("query") or {}).get("pages") or {}).items():
                wp_title = p.get("title", "")
                if wp_title.lower().startswith("semana santa en"):
                    continue
                texto_wp = f"{wp_title} {p.get('extract', '')}"
                if _contiene_lugar_foraneo(texto_wp, contexto) or "murcia" not in texto_wp.lower():
                    continue
                if _contiene_otra_cofradia(wp_title, contexto):
                    continue
                u_best = (p.get("thumbnail") or {}).get("source") or (p.get("original") or {}).get("source") or ""
                if u_best and u_best not in urls_usadas and not _contiene_otra_cofradia(u_best, contexto) and _coincide_entidad(f"{wp_title} {u_best}", entidad_exacta, q):
                    out.append(([u_best], f"Wikipedia-ES:{wp_title}", wp_title))
                for im_obj in (p.get("images") or []):
                    im_t = im_obj.get("title") or ""
                    im_l = im_t.lower()
                    if any(im_l.endswith(ext) for ext in (".jpg", ".jpeg", ".png")) and any(c in im_l for c in claves):
                        if not _contiene_otra_cofradia(im_l, contexto):
                            archivos_a_resolver.append((im_t, wp_title))

            if archivos_a_resolver:
                tit_str = "|".join(t for t, _ in archivos_a_resolver[:8])
                r_ii = requests.get(
                    "https://es.wikipedia.org/w/api.php",
                    params={"action": "query", "titles": tit_str, "prop": "imageinfo", "iiprop": "url", "iiurlwidth": 1024, "format": "json"},
                    headers=ev.WIKIMEDIA_HEADERS, timeout=12,
                )
                if r_ii.status_code == 200:
                    for _, ip in ((r_ii.json().get("query") or {}).get("pages") or {}).items():
                        ii = (ip.get("imageinfo") or [{}])[0]
                        u_f = ii.get("thumburl") or ii.get("url") or ""
                        if u_f and u_f not in urls_usadas:
                            out.append(([u_f], f"WikipediaImg:{ip.get('title','')}", ip.get("title", "")))
            if out:
                break
        except Exception:
            pass
    return out


def buscar_foto_real_web_escena(query_foto: str, entidad_exacta: str, tipo_sujeto: str, contexto: str, urls_usadas: set, firmas_vistas: list) -> Image.Image | None:
    queries = _queries_cortas_limpias(entidad_exacta, query_foto)
    candidatos = []

    cand_bing = _buscar_bing_images_directo(queries, entidad_exacta, contexto, urls_usadas)
    candidatos.extend(cand_bing)

    cand_pag = []
    for u_pag, t_pag in _buscar_paginas_google_y_ddg(queries, entidad_exacta, contexto):
        cand_pag.extend(_extraer_imagenes_de_pagina(u_pag, t_pag, entidad_exacta, queries[0], contexto, urls_usadas))
    candidatos.extend(cand_pag)

    cand_wp = _buscar_wikipedia_es_fotos(queries, entidad_exacta, contexto, urls_usadas)
    candidatos.extend(cand_wp)

    cand_cm = []
    for q in queries[:2]:
        try:
            r_cm = requests.get(
                "https://commons.wikimedia.org/w/api.php",
                params={"action": "query", "generator": "search", "gsrnamespace": 6, "gsrsearch": f"filetype:bitmap {q}", "gsrlimit": 10, "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": 1024, "format": "json"},
                headers=ev.WIKIMEDIA_HEADERS, timeout=12,
            )
            if r_cm.status_code == 200:
                for _, p in ((r_cm.json().get("query") or {}).get("pages") or {}).items():
                    cm_title = p.get("title", "")
                    ii = (p.get("imageinfo") or [{}])[0]
                    ext = ii.get("extmetadata") or {}
                    meta_txt = re.sub(r"<[^>]+>", " ", f"{cm_title} {(ext.get('ImageDescription') or {}).get('value', '')} {(ext.get('Categories') or {}).get('value', '')}")
                    if _contiene_lugar_foraneo(meta_txt, contexto) or "murcia" not in meta_txt.lower():
                        continue
                    if _contiene_otra_cofradia(meta_txt, contexto) or not _coincide_entidad(meta_txt, entidad_exacta, q):
                        continue
                    u_c = ii.get("thumburl") or ii.get("url") or ""
                    if u_c and u_c not in urls_usadas:
                        cand_cm.append(([u_c], f"Wikimedia:{cm_title}", meta_txt[:180]))
            if cand_cm:
                break
        except Exception:
            pass
    candidatos.extend(cand_cm)

    cand_ddg = []
    if ev.DDGS is not None and len(candidatos) < 6:
        for q_try in queries[:2]:
            for backend_opt in ("bing", "duckduckgo", "auto"):
                try:
                    ddgs = ev.DDGS(timeout=12)
                    try:
                        res = list(ddgs.images(query=q_try, region="es-es", safesearch="moderate", max_results=12, backend=backend_opt))
                    except TypeError:
                        res = list(ddgs.images(q_try, region="es-es", max_results=12))
                    for item in res:
                        img_u = item.get("image") or ""
                        th_u = item.get("thumbnail") or ""
                        tit = f"{item.get('title') or ''} {item.get('source') or ''} {img_u}"
                        if (
                            img_u and img_u not in urls_usadas
                            and not _contiene_lugar_foraneo(tit, contexto)
                            and not _contiene_otra_cofradia(tit, contexto)
                            and _coincide_entidad(tit, entidad_exacta, q_try)
                        ):
                            cand_ddg.append(([img_u, th_u], f"ImgWeb/{backend_opt}", item.get("title") or ""))
                    if cand_ddg:
                        break
                except Exception:
                    continue
            if len(cand_ddg) >= 8:
                break
    candidatos.extend(cand_ddg)

    print(f"   -> Candidatos reales '{entidad_exacta}' (queries={queries}): bing={len(cand_bing)}, web={len(cand_pag)}, wp={len(cand_wp)}, cm={len(cand_cm)}, ddg={len(cand_ddg)}")

    revisados = 0
    for url_pair, fuente, cap_fuente in candidatos:
        main_u = url_pair[0]
        if main_u in urls_usadas:
            continue
        im = None
        for u in url_pair:
            if not u or not u.startswith("http") or any(dom in u.lower() for dom in ev.DOMINIOS_MARCA_AGUA):
                continue
            try:
                r = requests.get(u, headers=ev.WEB_HEADERS, timeout=12, allow_redirects=True)
                if r.status_code == 200 and len(r.content) > 14_000 and "image" in (r.headers.get("content-type") or "").lower():
                    tmp_im = Image.open(io.BytesIO(r.content)).convert("RGB")
                    if tmp_im.width >= 300 and tmp_im.height >= 220 and 0.42 <= (tmp_im.width / max(1, tmp_im.height)) <= 2.35:
                        im = tmp_im
                        break
            except Exception:
                pass
        if im is None:
            continue
        if _es_duplicada_visual(im, firmas_vistas):
            urls_usadas.add(main_u)
            continue

        revisados += 1
        if _verificar_foto_web_escena(im, entidad_exacta or queries[0], tipo_sujeto, queries[0], contexto, caption_fuente=cap_fuente):
            urls_usadas.add(main_u)
            firmas_vistas.append(_firma_visual_img(im))
            print(f"   -> Foto real VERIFICADA ({fuente}) para '{entidad_exacta}'")
            return im
        urls_usadas.add(main_u)
        if revisados >= 12:
            break
    return None


def buscar_referencia_exacta_escena(entidad_exacta: str, tipo_sujeto: str, contexto: str, urls_usadas: set, firmas_vistas: list) -> dict | None:
    ent_low = (entidad_exacta or "").lower()
    claves_ent = _palabras_clave_distintivas(entidad_exacta)
    ignorar_kw = {"bussy", "salzillo", "jesus", "jesús", "carmen"}
    for keywords, files in ev.PASOS_EXACTOS_MURCIA:
        kw_validas = [kw for kw in keywords if kw not in ignorar_kw]
        if any(kw in ent_low for kw in kw_validas):
            for tit in files:
                tit_l = tit.lower()
                if tit in urls_usadas or _contiene_otra_cofradia(tit, contexto):
                    continue
                es_archivo_iglesia = any(w in tit_l for w in ("iglesia", "parroquia", "catedral", "interior", "museo"))
                if tipo_sujeto == "iglesia" and not es_archivo_iglesia:
                    continue
                if tipo_sujeto == "paso_cofradia" and (es_archivo_iglesia or "estante" in tit_l):
                    continue
                if claves_ent and not any(c in tit_l for c in claves_ent):
                    continue
                item = _descargar_archivo_wikimedia(tit)
                if item and item.get("pil") is not None:
                    if _contiene_otra_cofradia(f"{tit} {item.get('desc', '')}", contexto):
                        continue
                    if _es_duplicada_visual(item["pil"], firmas_vistas):
                        continue
                    urls_usadas.add(tit)
                    urls_usadas.add(item.get("url", ""))
                    firmas_vistas.append(_firma_visual_img(item["pil"]))
                    return item
    return None


# --- CONECTORES DE EDICIÓN Y VIDEO (HF ZEROGPU SPACES + POLLINATIONS + CF) ---
def _conectar_gradio_space(space_id: str):
    if GradioClient is None:
        return None
    sig = inspect.signature(GradioClient.__init__)
    kw = {"httpx_kwargs": {"timeout": 240}} if "httpx_kwargs" in sig.parameters else {}
    if HF_TOKEN:
        if "token" in sig.parameters:
            kw["token"] = HF_TOKEN
        elif "hf_token" in sig.parameters:
            kw["hf_token"] = HF_TOKEN
    try:
        return GradioClient(space_id, **kw)
    except Exception as e:
        print(f"   [HF Space {space_id} conexión] {str(e)[:150]}")
        return None


def _extraer_ruta_gradio(obj, exts: tuple[str, ...]) -> str:
    if isinstance(obj, str):
        if os.path.exists(obj) or any(obj.lower().endswith(ext) for ext in exts) or obj.startswith("http"):
            return obj
    elif isinstance(obj, dict):
        for k in ("path", "url", "video", "image", "value"):
            if k in obj:
                res = _extraer_ruta_gradio(obj[k], exts)
                if res:
                    return res
        for v in obj.values():
            res = _extraer_ruta_gradio(v, exts)
            if res:
                return res
    elif isinstance(obj, (list, tuple)):
        for it in obj:
            res = _extraer_ruta_gradio(it, exts)
            if res:
                return res
    return ""


def _llamar_hf_space_image_edit(ref_pil: Image.Image, prompt_en: str, width: int, height: int, seed_val: int) -> Image.Image | None:
    if GradioClient is None or gradio_handle_file is None:
        return None

    spaces_edit = [
        "multimodalart/Qwen-Image-Edit-Fast",
        "Qwen/Qwen-Image-Edit",
        "black-forest-labs/FLUX.1-Kontext-Dev",
        "prithivMLmods/Qwen-Image-Edit-2509-LoRAs-Fast",
    ]
    tmp_png = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
            ref_pil.convert("RGB").resize((min(720, width), min(1280, height)), Image.Resampling.LANCZOS).save(tf, format="PNG")
            tmp_png = tf.name

        for sp in spaces_edit:
            client = _conectar_gradio_space(sp)
            if client is None:
                continue
            try:
                api_d = client.view_api(return_format="dict")
                eps = api_d.get("named_endpoints") or {}
                ep_name, ep_info = None, None
                for k_ep, info in eps.items():
                    params = info.get("parameters") or []
                    has_img = any(
                        any(w in str(p.get("component") or "").lower() or w in str(p.get("parameter_name") or "").lower()
                            for w in ("image", "gallery", "file", "editor"))
                        for p in params
                    )
                    has_txt = any("str" in str(p.get("python_type") or "").lower() for p in params)
                    if has_img and has_txt:
                        ep_name, ep_info = k_ep, info
                        if any(pref in k_ep.lower() for pref in ("infer", "edit", "generate", "predict")):
                            break
                if not ep_name:
                    continue

                for gallery_mode in (0, 1):
                    kwargs = {}
                    img_set = False
                    for p in (ep_info.get("parameters") or []):
                        pn = p.get("parameter_name") or ""
                        pnl = pn.lower()
                        comp = str(p.get("component") or "").lower()
                        ptype = str(p.get("python_type") or "").lower()
                        if not img_set and any(w in comp or w in pnl for w in ("image", "gallery", "file", "editor")):
                            if "gallery" in comp or "list" in ptype:
                                kwargs[pn] = (
                                    [{"image": gradio_handle_file(tmp_png)}]
                                    if gallery_mode == 0 else [gradio_handle_file(tmp_png)]
                                )
                            elif "editor" in comp:
                                kwargs[pn] = {"background": gradio_handle_file(tmp_png), "layers": [], "composite": None}
                            else:
                                kwargs[pn] = gradio_handle_file(tmp_png)
                            img_set = True
                        elif any(w in pnl for w in ("prompt", "instruction")) and "negative" not in pnl:
                            kwargs[pn] = prompt_en[:850]
                        elif "negative" in pnl:
                            kwargs[pn] = "upside down hands, backwards hands, deformed fingers, extra fingers, text"
                        elif pnl == "seed":
                            kwargs[pn] = seed_val
                        elif "randomize" in pnl:
                            kwargs[pn] = False
                        elif pnl in ("steps", "num_inference_steps"):
                            dflt = p.get("parameter_default")
                            kwargs[pn] = min(16, int(dflt)) if isinstance(dflt, (int, float)) else 8
                        elif pnl in ("width",):
                            kwargs[pn] = width
                        elif pnl in ("height",):
                            kwargs[pn] = height
                        elif p.get("parameter_has_default"):
                            kwargs[pn] = p.get("parameter_default")

                    try:
                        res = client.predict(**kwargs, api_name=ep_name)
                        out_p = _extraer_ruta_gradio(res, (".png", ".jpg", ".jpeg", ".webp"))
                        if out_p:
                            if out_p.startswith("http"):
                                r_d = requests.get(out_p, timeout=30)
                                im_out = Image.open(io.BytesIO(r_d.content)).convert("RGB")
                            else:
                                im_out = Image.open(out_p).convert("RGB")
                            print(f"   [HF Space {sp} OK] editado correctamente.")
                            return im_out.resize((width, height), Image.Resampling.LANCZOS)
                    except Exception as e_pred:
                        msg = str(e_pred)
                        if gallery_mode == 0 and any(w in msg.lower() for w in ("list", "gallery", "schema", "dict")):
                            continue
                        print(f"   [HF Space {sp} aviso] {msg[:170]}")
                        break
            except Exception as e_sp:
                print(f"   [HF Space {sp} API aviso] {str(e_sp)[:150]}")
    finally:
        if tmp_png and os.path.exists(tmp_png):
            os.remove(tmp_png)
    return None


def _llamar_hf_space_wan_i2v(room_pil: Image.Image, prompt_mov: str, tmp_dir: str, epoca_id: str) -> str:
    if GradioClient is None or gradio_handle_file is None:
        return ""

    spaces_wan = [
        "r3gm/wan2-2-fp8da-aoti-preview",
        "prithivMLmods/Wan2.2-Fast",
        "Upsampler/wan-2-2-14b-image-to-video",
    ]
    in_png = os.path.join(tmp_dir, f"wan_in_{epoca_id}.png")
    room_pil.convert("RGB").resize((576, 1024), Image.Resampling.LANCZOS).save(in_png, format="PNG")
    seed_val = random.randint(1, 2_147_483_647)

    raw_vid_path = ""
    for sp in spaces_wan:
        client = _conectar_gradio_space(sp)
        if client is None:
            continue
        try:
            api_d = client.view_api(return_format="dict")
            eps = api_d.get("named_endpoints") or {}
            ep_name, ep_info = None, None
            for k_ep, info in eps.items():
                params = info.get("parameters") or []
                rets = info.get("returns") or []
                has_img = any(
                    any(w in str(p.get("component") or "").lower() or w in str(p.get("parameter_name") or "").lower()
                        for w in ("image", "start"))
                    for p in params
                )
                has_vid = any("video" in str(r.get("component") or "").lower() for r in rets)
                if has_img and (has_vid or len(params) >= 2):
                    ep_name, ep_info = k_ep, info
                    if any(w in k_ep.lower() for w in ("gen", "infer", "predict", "run", "video")):
                        break
            if not ep_name:
                continue

            kwargs = {}
            img_done = False
            for p in (ep_info.get("parameters") or []):
                pn = p.get("parameter_name") or ""
                pnl = pn.lower()
                comp = str(p.get("component") or "").lower()
                if not img_done and ("image" in comp or "image" in pnl or "start" in pnl):
                    kwargs[pn] = gradio_handle_file(in_png)
                    img_done = True
                elif any(w in pnl for w in ("prompt", "instruction")) and "negative" not in pnl:
                    kwargs[pn] = prompt_mov[:500]
                elif "negative" in pnl:
                    kwargs[pn] = "deformed fingers, extra fingers, camera shake, camera zoom, text changes, distorted lamp, distorted window"
                elif pnl == "seed":
                    kwargs[pn] = seed_val
                elif "randomize" in pnl:
                    kwargs[pn] = False
                elif "duration" in pnl:
                    kwargs[pn] = 3.2
                elif pnl in ("steps", "num_inference_steps"):
                    kwargs[pn] = 4
                elif p.get("parameter_has_default"):
                    kwargs[pn] = p.get("parameter_default")

            print(f"   -> Llamando a Wan 2.2 I2V ({sp}) para [{epoca_id}]...")
            res = client.predict(**kwargs, api_name=ep_name)
            vid_p = _extraer_ruta_gradio(res, (".mp4", ".webm", ".mov"))
            if vid_p:
                if vid_p.startswith("http"):
                    r_v = requests.get(vid_p, timeout=60)
                    if r_v.status_code == 200 and len(r_v.content) > 20_000:
                        raw_vid_path = os.path.join(tmp_dir, f"wan_raw_{epoca_id}.mp4")
                        with open(raw_vid_path, "wb") as fv:
                            fv.write(r_v.content)
                elif os.path.exists(vid_p) and os.path.getsize(vid_p) > 20_000:
                    raw_vid_path = vid_p
            if raw_vid_path:
                print(f"   [Wan 2.2 {sp} OK] vídeo generado ({os.path.getsize(raw_vid_path)//1024} KB).")
                break
        except Exception as e_w:
            print(f"   [Wan 2.2 {sp} aviso] {str(e_w)[:180]}")

    if not raw_vid_path:
        return ""

    loop_mp4 = os.path.join(tmp_dir, f"manos_wan_{epoca_id}.mp4")
    try:
        subprocess.run([
            "ffmpeg", "-y", "-i", raw_vid_path,
            "-filter_complex",
            "[0:v]fps=30,scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,split[f][r];"
            "[r]reverse,trim=start_frame=1,setpts=PTS-STARTPTS[rr];"
            "[f][rr]concat=n=2:v=1:a=0,format=yuv420p[vout]",
            "-map", "[vout]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-movflags", "+faststart",
            loop_mp4
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if os.path.exists(loop_mp4) and os.path.getsize(loop_mp4) > 20_000:
            return loop_mp4
    except Exception as e_pp:
        print(f"   [Aviso ping-pong Wan 2.2] {e_pp}")
    return ""


def _llamar_cloudflare_flux_edit(cf_mod: str, png_bytes: bytes, prompt_en: str, width: int, height: int, seed_val: int, guidance: float) -> Image.Image | None:
    if not (CF_ACCOUNT_ID and CF_API_TOKEN):
        return None
    url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{cf_mod}"
    for ow, oh in ((width, height), (512, 896)):
        try:
            r = requests.post(
                url,
                headers={"Authorization": f"Bearer {CF_API_TOKEN}"},
                files={"input_image_0": ("ref.png", png_bytes, "image/png")},
                data={"prompt": prompt_en[:1200], "width": str(ow), "height": str(oh), "seed": str(seed_val), "guidance": str(guidance)},
                timeout=65,
            )
            if r.status_code == 200:
                ct = (r.headers.get("content-type") or "").lower()
                if "image" in ct and len(r.content) > 5000:
                    return Image.open(io.BytesIO(r.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
                b64 = ((r.json().get("result") or {}).get("image") or "").strip()
                if b64:
                    return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
            print(f"   [CF {cf_mod} {ow}x{oh} HTTP {r.status_code}] {r.text[:160]}")
            if r.status_code in (401, 403):
                return None
        except Exception as e:
            print(f"   [CF {cf_mod} ERR] {e}")
    return None


def _llamar_pollinations_edit(p_mod: str, ref_url: str, png_bytes: bytes, prompt_en: str, width: int, height: int, seed_val: int) -> Image.Image | None:
    if not POLLINATIONS_API_KEY:
        return None
    headers = {"Authorization": f"Bearer {POLLINATIONS_API_KEY}"}
    if png_bytes:
        try:
            r = requests.post(
                "https://gen.pollinations.ai/v1/images/edits",
                headers=headers,
                files={"image": ("input.png", png_bytes, "image/png")},
                data={"model": p_mod, "prompt": prompt_en[:750], "size": f"{width}x{height}", "seed": str(seed_val)},
                timeout=65,
            )
            if r.status_code == 200:
                ct = (r.headers.get("content-type") or "").lower()
                if "image" in ct and len(r.content) > 5000:
                    print(f"   [Pollinations POST edits {p_mod} OK]")
                    return Image.open(io.BytesIO(r.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
                if "json" in ct:
                    d_arr = r.json().get("data") or []
                    if d_arr and d_arr[0].get("b64_json"):
                        print(f"   [Pollinations POST edits {p_mod} b64 OK]")
                        return Image.open(io.BytesIO(base64.b64decode(d_arr[0]["b64_json"]))).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
                    if d_arr and d_arr[0].get("url"):
                        r_i = requests.get(d_arr[0]["url"], timeout=30)
                        if r_i.status_code == 200:
                            return Image.open(io.BytesIO(r_i.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
            print(f"   [Pollinations POST {p_mod} HTTP {r.status_code}] {r.text[:160]}")
        except Exception as e:
            print(f"   [Pollinations POST {p_mod} ERR] {e}")

    if ref_url:
        try:
            q_p = urllib.parse.quote(prompt_en[:650])
            q_img = urllib.parse.quote(ref_url, safe="")
            url = f"https://gen.pollinations.ai/image/{q_p}?model={p_mod}&width={width}&height={height}&seed={seed_val}&nologo=true&image={q_img}"
            r = requests.get(url, headers=headers, timeout=65)
            if r.status_code == 200 and len(r.content) > 5000 and "image" in (r.headers.get("content-type") or "").lower():
                print(f"   [Pollinations GET {p_mod} OK]")
                return Image.open(io.BytesIO(r.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
            print(f"   [Pollinations GET {p_mod} HTTP {r.status_code}] {r.text[:160]}")
        except Exception as e:
            print(f"   [Pollinations GET {p_mod} ERR] {e}")
    return None


def generar_imagen_img2img_ref(ref_item: dict, prompt_en: str, width: int = 860, height: int = 860, guidance: float = 4.5, motor_pref: str = "auto") -> Image.Image | None:
    ref_pil = ref_item.get("pil")
    ref_url = ref_item.get("url", "")
    seed_val = random.randint(1, 2_147_483_647)

    png_cf = b""
    png_pol = b""
    if ref_pil is not None:
        rw, rh = ref_pil.size
        scale_cf = min(480.0 / max(1, rw), 480.0 / max(1, rh))
        b1 = io.BytesIO()
        ref_pil.convert("RGB").resize((max(64, int(round(rw * scale_cf))), max(64, int(round(rh * scale_cf)))), Image.Resampling.LANCZOS).save(b1, format="PNG")
        png_cf = b1.getvalue()

        b2 = io.BytesIO()
        ref_pil.convert("RGB").resize((min(720, width), min(1280, height)), Image.Resampling.LANCZOS).save(b2, format="PNG")
        png_pol = b2.getvalue()

    if motor_pref == "hf_space":
        orden = ["hf_space", "pollinations_klein", "cf_4b"]
    elif motor_pref == "pollinations":
        orden = ["pollinations_klein", "hf_space", "cf_4b"]
    else:
        orden = ["hf_space", "pollinations_klein", "cf_4b", "cf_9b"]

    for motor in orden:
        if motor == "hf_space" and ref_pil is not None:
            res = _llamar_hf_space_image_edit(ref_pil, prompt_en, width, height, seed_val)
            if res is not None:
                return res
        elif motor == "pollinations_klein":
            res = _llamar_pollinations_edit("klein", ref_url, png_pol, prompt_en, width, height, seed_val)
            if res is not None:
                return res
        elif motor == "cf_4b" and png_cf:
            res = _llamar_cloudflare_flux_edit("@cf/black-forest-labs/flux-2-klein-4b", png_cf, prompt_en, width, height, seed_val, guidance)
            if res is not None:
                return res
        elif motor == "cf_9b" and png_cf:
            res = _llamar_cloudflare_flux_edit("@cf/black-forest-labs/flux-2-klein-9b", png_cf, prompt_en, width, height, seed_val, guidance)
            if res is not None:
                return res
    return None


def generar_imagen_ia_gratis(prompt_en: str, width: int = 860, height: int = 860, seed: int | None = None) -> Image.Image | None:
    seed_val = seed if seed is not None else random.randint(1, 2_147_483_647)
    if CF_ACCOUNT_ID and CF_API_TOKEN:
        for cf_mod in ("@cf/black-forest-labs/flux-2-klein-4b", "@cf/black-forest-labs/flux-2-klein-9b"):
            try:
                url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{cf_mod}"
                r = requests.post(
                    url,
                    headers={"Authorization": f"Bearer {CF_API_TOKEN}"},
                    files={"prompt": (None, prompt_en[:1400]), "width": (None, str(width)), "height": (None, str(height)), "seed": (None, str(seed_val)), "guidance": (None, "4.5")},
                    timeout=55,
                )
                if r.status_code == 200:
                    b64 = ((r.json().get("result") or {}).get("image") or "").strip()
                    if b64:
                        return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
                elif r.status_code in (401, 403):
                    break
            except Exception as e:
                print(f"   [CF {cf_mod} ERR] {e}")

    if POLLINATIONS_API_KEY:
        try:
            q = urllib.parse.quote(prompt_en[:600])
            url = f"https://gen.pollinations.ai/image/{q}?model=flux&width={width}&height={height}&seed={seed_val}&nologo=true"
            r = requests.get(url, headers={"Authorization": f"Bearer {POLLINATIONS_API_KEY}"}, timeout=50)
            if r.status_code == 200 and len(r.content) > 5000 and "image" in (r.headers.get("content-type") or "").lower():
                return Image.open(io.BytesIO(r.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        except Exception:
            pass

    if HF_TOKEN:
        try:
            r = requests.post(
                "https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell",
                headers={"Authorization": f"Bearer {HF_TOKEN}"},
                json={"inputs": prompt_en}, timeout=50,
            )
            if r.status_code == 200 and len(r.content) > 5000:
                return Image.open(io.BytesIO(r.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        except Exception:
            pass
    return None


def _reparar_manos_en_estudio(cand_pil: Image.Image, epoca: dict) -> Image.Image | None:
    if epoca["modo_texto"] == "cuaderno":
        accion = f"{ev.POV_MANOS_PRIMERA_PERSONA} in 19th-century sleeves and cuffs, right hand holding feather quill writing on lower-right parchment"
    elif epoca["modo_texto"] == "rodillo":
        accion = f"{ev.POV_MANOS_PRIMERA_PERSONA} in period sleeves and cuffs, fingers curved naturally over the typewriter keys"
    else:
        accion = f"{ev.POV_MANOS_PRIMERA_PERSONA} in period sleeves, fingers resting naturally on the keyboard keys without covering the monitor"
    prompt_edit = f"Keep the exact room, window, lamp, desk, and device from image 0 unchanged. Replace the hands in the lower third foreground with {accion}. Photorealistic 35mm lighting, no text."
    return generar_imagen_img2img_ref({"pil": cand_pil}, prompt_edit, width=576, height=1024, guidance=5.5)


def _verificar_estudio_con_manos(room_pil: Image.Image, epoca: dict) -> tuple[bool, list]:
    room_u8 = np.array(room_pil.convert("RGB").resize((1080, 1920), Image.Resampling.LANCZOS))
    ok_mp, pts_manos, mot_mp = ev.detectar_y_validar_manos_21pts(room_u8, epoca["modo_texto"])
    if not ok_mp:
        print(f"   [MediaPipe 21pt RECHAZÓ estudio] {mot_mp}")
        return False, pts_manos

    if not GEMINI_KEYS and not GROQ_API_KEY:
        return True, pts_manos

    buf = io.BytesIO()
    room_pil.convert("RGB").resize((432, 768), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=80)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

    modo = epoca["modo_texto"]
    req_txt = (
        "un pliego/cuaderno claro abierto sobre la mesa y una mano sujetando realmente una pluma/plumilla escribiendo en la página" if modo == "cuaderno"
        else ("una máquina de escribir antigua con rodillo, teclas y dos manos tecleando" if modo == "rodillo"
              else "la pantalla rectangular vista de frente, el teclado y dos manos reales tecleando")
    )
    prompt = (
        f"Inspecciona esta foto de estudio de época ({epoca['nombre']}).\n"
        f"RECHAZA (ok: false) si:\n"
        f"1) No se ve claramente {req_txt}.\n"
        f"2) Las manos están AL REVÉS (palmas mirando a la cámara o dedos entrando desde arriba/lados), cortadas en bordes laterales, deformes o tienen dedos de más.\n"
        f"3) No hay antebrazos y manos visibles entrando desde el borde inferior, o las manos tapan la pantalla/página izquierda.\n"
        f"Responde SOLO JSON: {{\"ok\": true/false, \"motivo\": \"breve\"}}"
    )
    for k in GEMINI_KEYS[:1]:
        try:
            r = requests.post(
                "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
                headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                json={"contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 90}},
                timeout=12,
            )
            if r.status_code == 200:
                res = _parsear_json_vision(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                if res is not None and "ok" in res:
                    if not res["ok"]:
                        print(f"   [Auditor IA RECHAZÓ estudio] {res.get('motivo', '')}")
                    return bool(res["ok"]), pts_manos
        except Exception:
            pass
    return True, pts_manos


def _prompt_manos_por_epoca(epoca: dict) -> str:
    ep_id = epoca["id"]
    if ep_id == "1800_vela_pluma":
        return (
            "Keep the exact candle, wall, open window, cathedral tower, oak desk, open book, glasses, and coat shoulders unchanged. "
            f"Add {ev.POV_MANOS_PRIMERA_PERSONA} extending naturally from the bottom coat shoulders in 19th-century dark frock coat sleeves and cream linen cuffs: "
            "the right hand is actively holding a white feather quill pen between thumb and index/middle fingers with the nib touching the lower-right page in writing posture, "
            "and the left hand rests calmly holding down the lower-left edge of the open book. Photorealistic 35mm candlelight."
        )
    if ep_id == "1865_gas_pluma":
        return (
            "Completely remove the small partial hands/knuckles peeking at the far left and right edges of the image. "
            "Keep the gas lamp, wall, chair, open window, cathedral tower, mahogany desk, open book, and inkwell unchanged. "
            f"Add {ev.POV_MANOS_PRIMERA_PERSONA} entering from the bottom edge in 1880s dark wool coat sleeves and starched white cuffs: "
            "the right hand is actively holding a vintage wooden dip pen with metal nib touching the lower-right page in natural writing posture, "
            "and the left hand rests naturally on the lower-left page margin. Photorealistic 35mm sunset lighting."
        )
    if ep_id == "1895_edison_maquina_antigua":
        return (
            "Keep the Edison bulb lamp, wall, open window, cathedral tower, paper roller, and antique cast-iron typewriter unchanged. "
            f"Add {ev.POV_MANOS_PRIMERA_PERSONA} entering from the bottom edge in early-1900s dark suit sleeves and starched white cuffs, "
            "both hands positioned above the round typewriter keys with curved fingers actively typing. Photorealistic 35mm lighting."
        )
    if ep_id == "1920_filamento_clasica":
        return (
            "Keep the green banker's lamp, wall, open window, cathedral tower, paper roller, and black Underwood typewriter unchanged. "
            f"Add {ev.POV_MANOS_PRIMERA_PERSONA} entering from the bottom edge in 1930s-1940s wool jacket sleeves and cream shirt cuffs, "
            "both hands poised naturally over the typewriter keys actively typing. Photorealistic 35mm lighting."
        )
    if ep_id == "1960_flexo_electrica":
        return (
            "Keep the metal articulated desk lamp, open window, cathedral tower, paper roller, and 1970s electric typewriter unchanged. "
            f"Add {ev.POV_MANOS_PRIMERA_PERSONA} entering from the bottom edge in 1970s tailored jacket sleeves and dress shirt cuffs, "
            "both hands poised naturally over the clean typewriter keyboard keys actively typing. Photorealistic 35mm lighting."
        )
    if ep_id == "1997_pc_nuevo":
        return (
            "Keep the brushed-steel lamp, monitor bezel, blank dark screen, open window, and cathedral tower unchanged. "
            "In the lower foreground below the monitor, remove the extra cropped keyboard at the bottom edge so only the single main keyboard in front of the monitor remains. "
            f"Add {ev.POV_MANOS_PRIMERA_PERSONA} entering from the bottom edge in casual early-2000s shirt sleeves typing naturally on that main keyboard. Photorealistic 35mm lighting."
        )
    if ep_id == "2005_portatil_antiguo":
        return (
            "Keep the sleek desk lamp, open window, cathedral tower, and open silver-and-black laptop screen unchanged. "
            "In the lower foreground, remove the extra cropped keyboard at the bottom edge so only the laptop's built-in keyboard remains. "
            f"Add {ev.POV_MANOS_PRIMERA_PERSONA} entering from the bottom edge in late-2000s casual sleeves and wristwatch typing naturally on the laptop keyboard. Photorealistic 35mm lighting."
        )
    return (
        "Keep the LED desk lamp, open window, cathedral tower, and aluminum laptop screen unchanged. "
        f"Add {ev.POV_MANOS_PRIMERA_PERSONA} entering from the bottom edge in contemporary casual sleeves and wristwatch, "
        "both hands typing naturally on the aluminum laptop keyboard without covering the screen. Photorealistic lighting."
    )


def _prompt_wan_movimiento_epoca(epoca: dict) -> str:
    if epoca["modo_texto"] == "cuaderno":
        return (
            "Static locked camera, first-person POV. Only the writer's right hand holding the quill pen moves smoothly from left to right across the open book page "
            "writing cursive strokes, wrist flexing gently and pen nib tracing words, while the left hand holds the page steady. "
            "Keep the candle, lamp, window, cathedral tower, and room completely motionless."
        )
    return (
        "Static locked camera, first-person POV. Only the writer's forearms, hands, and individual fingers move naturally and realistically typing quickly across the keyboard keys, "
        "pressing keys one by one. Keep the monitor screen, typewriter roller, lamp, window, and cathedral tower completely motionless."
    )


def _y_lock_por_epoca(epoca: dict, trabajo_box: tuple[int, int, int, int]) -> int:
    modo = epoca["modo_texto"]
    if modo == "cuaderno":
        return 1040
    if modo == "rodillo":
        return max(1140, min(1260, int(trabajo_box[3]) + 22))
    return max(1170, min(1470, int(trabajo_box[3]) + 14))


def agregar_manos_pov_preservando_entorno(
    room_orig_pil: Image.Image,
    epoca: dict,
    trabajo_box: tuple[int, int, int, int],
    ref_url: str = "",
    folder_id_cache: str = "",
) -> tuple[Image.Image | None, list]:
    W, H = 1080, 1920
    orig_u8 = np.array(room_orig_pil.convert("RGB").resize((W, H), Image.Resampling.LANCZOS))
    modo = epoca["modo_texto"]
    y_lock = _y_lock_por_epoca(epoca, trabajo_box)

    ys = np.arange(H, dtype=np.float32)[:, None]
    alpha_v = np.clip((ys - (y_lock - 22.0)) / 44.0, 0.0, 1.0)
    alpha_mask = np.repeat(alpha_v, W, axis=1)[:, :, None]

    base_pil = room_orig_pil
    base_url = ref_url

    if epoca["id"] == "1960_flexo_electrica":
        prompt_clean = (
            "Completely remove both hands from the typewriter keyboard so only the clean empty black typewriter keys are visible. "
            "Keep the desk lamp, window, cathedral tower, paper roller, and wooden table completely identical."
        )
        for pref_c in ("hf_space", "pollinations"):
            cleaned = generar_imagen_img2img_ref(
                {"pil": room_orig_pil, "url": ref_url}, prompt_clean, width=576, height=1024, guidance=5.5, motor_pref=pref_c
            )
            if cleaned is not None:
                cl_u8 = np.array(cleaned.convert("RGB").resize((W, H), Image.Resampling.LANCZOS))
                cl_comp = np.ascontiguousarray(np.clip(
                    orig_u8.astype(np.float32) * (1.0 - alpha_mask) + cl_u8.astype(np.float32) * alpha_mask,
                    0, 255
                ).astype(np.uint8))
                ok_tmp, pts_tmp, _ = ev.detectar_y_validar_manos_21pts(cl_comp, modo)
                if len(pts_tmp) == 0 or ok_tmp:
                    base_pil = Image.fromarray(cl_comp)
                    print("   -> Paso 1 [1960_flexo_electrica]: manos al revés eliminadas del teclado.")
                    if DRIVE_UPLOAD_URL:
                        try:
                            b_cl = io.BytesIO()
                            base_pil.save(b_cl, format="JPEG", quality=92)
                            up_cl = subir_archivo_generico_a_drive(
                                b_cl.getvalue(), folder_id_cache, "cache_estudio_1960_flexo_electrica_clean.jpg", "image/jpeg"
                            )
                            if up_cl.get("id"):
                                base_url = f"https://lh3.googleusercontent.com/d/{up_cl['id']}=s1024"
                        except Exception:
                            pass
                    break

    prompt_edit = _prompt_manos_por_epoca(epoca)
    print(f"   -> Inyectando manos POV en [{epoca['id']}] preservando entorno superior (y_lock={y_lock})...")

    for intento, m_pref in enumerate(("hf_space", "hf_space", "pollinations")):
        ed = generar_imagen_img2img_ref(
            {"pil": base_pil, "url": base_url}, prompt_edit, width=576, height=1024, guidance=5.5, motor_pref=m_pref
        )
        if ed is None:
            time.sleep(0.8)
            continue

        ed_u8 = np.array(ed.convert("RGB").resize((W, H), Image.Resampling.LANCZOS))
        comp_u8 = np.ascontiguousarray(np.clip(
            orig_u8.astype(np.float32) * (1.0 - alpha_mask) + ed_u8.astype(np.float32) * alpha_mask,
            0, 255
        ).astype(np.uint8))
        comp_pil = Image.fromarray(comp_u8)

        ok_v, pts_v = _verificar_estudio_con_manos(comp_pil, epoca)
        if ok_v and len(pts_v) > 0:
            print(f"   -> Manos POV validadas en intento {intento + 1} ({m_pref}) para [{epoca['id']}] ({len(pts_v)} mano(s)).")
            return comp_pil, pts_v
        time.sleep(0.7)

    if epoca["id"] == "1960_flexo_electrica" and base_pil is not room_orig_pil:
        print("   [Aviso] 1960 quedó con teclado limpio sin manos al revés (reintentar para añadir manos).")
        return base_pil, []

    print(f"   [Aviso] No se lograron validar manos POV tras 3 intentos en [{epoca['id']}]; se conserva entorno.")
    return None, []


def _cargar_frames_wan_loop(video_drive_id: str, max_frames: int = 240) -> list:
    if not video_drive_id:
        return []
    vid_bytes = descargar_drive_por_id(video_drive_id)
    if not vid_bytes or len(vid_bytes) < 15_000:
        return []
    tmp_p = None
    frames = []
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
            tf.write(vid_bytes)
            tmp_p = tf.name
        cap = cv2.VideoCapture(tmp_p)
        while len(frames) < max_frames:
            ok, fr = cap.read()
            if not ok:
                break
            fr_rgb = cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)
            if fr_rgb.shape[:2] != (1920, 1080):
                fr_rgb = cv2.resize(fr_rgb, (1080, 1920), interpolation=cv2.INTER_LINEAR)
            frames.append(fr_rgb)
        cap.release()
    except Exception as e:
        print(f"   [Aviso cargando Wan loop {video_drive_id}] {e}")
    finally:
        if tmp_p and os.path.exists(tmp_p):
            os.remove(tmp_p)
    if frames:
        print(f"   -> Bucle Wan 2.2 cargado ({len(frames)} frames reales de manos).")
    return frames


def _componer_manos_wan_en_frame(frame_src: np.ndarray, wan_frame: np.ndarray, y_lock: int):
    H, W = 1920, 1080
    y0 = max(0, y_lock - 22)
    y1 = min(H, y_lock + 22)
    if y1 > y0:
        ys = np.arange(y0, H, dtype=np.float32)[:, None]
        alp = np.clip((ys - y0) / max(1.0, float(y1 - y0)), 0.0, 1.0)[:, :, None]
        roi_orig = frame_src[y0:H, 0:W].astype(np.float32)
        roi_wan = wan_frame[y0:H, 0:W].astype(np.float32)
        frame_src[y0:H, 0:W] = np.clip(roi_orig * (1.0 - alp) + roi_wan * alp, 0, 255).astype(np.uint8)


def _detectar_zonas_estudio_epoca(room_pil: Image.Image, epoca: dict) -> tuple[dict, np.ndarray | None, np.ndarray | None]:
    default = {"ventana": [30, 500, 560, 1070], "trabajo": list(epoca["default_zona"])}
    buf = io.BytesIO()
    room_pil.convert("RGB").resize((540, 960), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=85)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    prompt = (
        "Detecta en esta imagen dos cajas delimitadoras normalizadas 0..1000 [ymin, xmin, ymax, xmax]:\n"
        "1) 'ventana': el área de los cristales/cielo de la ventana en la parte superior derecha.\n"
        f"2) 'trabajo': {epoca['prompt_detect']}.\n"
        "Responde SOLO JSON válido: {\"ventana\": [ymin, xmin, ymax, xmax], \"trabajo\": [ymin, xmin, ymax, xmax]}"
    )

    res = None
    if GROQ_API_KEY:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={"model": "qwen/qwen3.8-27b", "temperature": 0.0, "max_tokens": 150, "reasoning_effort": "none", "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}]},
                timeout=15,
            )
            if r.status_code == 200:
                res = _parsear_json_vision(r.json()["choices"][0]["message"]["content"])
        except Exception:
            pass

    if res is None:
        for k in GEMINI_KEYS[:1]:
            for mod in ("gemini-3.5-flash-lite", "gemini-3.8-flash"):
                try:
                    r = requests.post(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent",
                        headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                        json={"contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 150}},
                        timeout=15,
                    )
                    if r.status_code == 200:
                        res = _parsear_json_vision(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                        if res:
                            break
                except Exception:
                    pass
            if res:
                break

    out = dict(default)
    if res:
        for clave in ("ventana", "trabajo"):
            box = res.get(clave)
            if isinstance(box, list) and len(box) == 4:
                y1, x1, y2, x2 = [int(v) for v in box]
                if 0 <= y1 < y2 <= 1000 and 0 <= x1 < x2 <= 1000:
                    out[clave] = [int(y1 * 1.920), int(x1 * 1.080), int(y2 * 1.920), int(x2 * 1.080)]

    room_np = np.array(room_pil.convert("RGB"))
    ty1, tx1, ty2, tx2 = out["trabajo"]
    quad_pts = ev.detectar_quad_superficie(room_np, (tx1, ty1, tx2, ty2), epoca["modo_texto"])
    screen_mask = None
    if quad_pts is not None:
        m_u8 = np.zeros((1920, 1080), dtype=np.uint8)
        cv2.fillPoly(m_u8, [quad_pts.astype(np.int32)], 255)
        screen_mask = cv2.GaussianBlur(m_u8, (5, 5), 0).astype(np.float32) / 255.0
        xs_q, ys_q = quad_pts[:, 0], quad_pts[:, 1]
        out["trabajo"] = [int(np.min(ys_q)), int(np.min(xs_q)), int(np.max(ys_q)), int(np.max(xs_q))]

    print(f"   -> Zonas estudio: ventana={out['ventana']} | trabajo={out['trabajo']} | quad={'SI' if quad_pts is not None else 'NO'}")
    return out, screen_mask, quad_pts


def construir_habitacion_realista_con_catedral(torre_pil: Image.Image | None, epoca: dict, tmp_dir: str, folder_id_cache: str = "", forzar_esta: bool = False):
    W, H = 1080, 1920
    ruta_fija = f"assets/estudio_{epoca['id']}.png"

    fila_cache, cache = leer_estudio_epoca_sheet(epoca["id"])
    es_blindada = (epoca["id"] in ev.EPOCAS_BLINDADAS) and not (ACCION_REELS == "regenerar_epoca" and SOLO_EPOCA == epoca["id"])
    rechazada = (cache is not None and cache.get("aprobado") == "RECHAZAR" and not es_blindada)
    usar_cache = (cache is not None and cache.get("imagen_id") and not forzar_esta and not rechazada and not FORZAR_REGENERAR_ESTUDIOS) or (es_blindada and cache and cache.get("imagen_id"))

    if not os.path.exists(ruta_fija) and usar_cache:
        img_bytes = descargar_drive_por_id(cache["imagen_id"])
        if img_bytes:
            try:
                room_u8 = np.array(bytes_a_imagen_pil(img_bytes).convert("RGB").resize((W, H), Image.Resampling.LANCZOS))
                epoca_eff = dict(epoca)
                if cache.get("modo_texto") in ("cuaderno", "rodillo", "pantalla_crt", "pantalla_lcd"):
                    epoca_eff["modo_texto"] = cache["modo_texto"]
                    if cache["modo_texto"] == "cuaderno":
                        epoca_eff["sonido"] = "pluma"
                    elif cache["modo_texto"] == "rodillo" and epoca_eff["sonido"] == "pluma":
                        epoca_eff["sonido"] = "maquina_antigua"

                trabajo = json.loads(cache["trabajo_json"]) if cache.get("trabajo_json") else list(epoca_eff["default_zona"])
                ty1, tx1, ty2, tx2 = trabajo
                tx1 = max(40, min(int(tx1), 880))
                tx2 = min(1040, max(int(tx2), tx1 + 140))
                ty1 = max(600, min(int(ty1), 1500))
                ty2 = min(1680, max(int(ty2), ty1 + 70))

                ok_mp, pts_manos, mot_mp = ev.detectar_y_validar_manos_21pts(room_u8, epoca_eff["modo_texto"])
                if not ok_mp:
                    print(f"   -> Caché [{epoca['id']}] sin manos POV válidas ({mot_mp}).")
                    pts_manos = []

                vid_wan_id = cache.get("video_id", "")
                if (not ok_mp or len(pts_manos) == 0) and not es_blindada and DRIVE_UPLOAD_URL:
                    ref_url_cache = f"https://lh3.googleusercontent.com/d/{cache['imagen_id']}=s1024"
                    comp_pil, pts_nuevas = agregar_manos_pov_preservando_entorno(
                        Image.fromarray(room_u8), epoca_eff, (tx1, ty1, tx2, ty2),
                        ref_url=ref_url_cache, folder_id_cache=folder_id_cache
                    )
                    if comp_pil is not None and (len(pts_nuevas) > 0 or epoca["id"] == "1960_flexo_electrica"):
                        room_u8 = np.array(comp_pil.convert("RGB"))
                        pts_manos = pts_nuevas
                        vid_wan_id = ""
                        try:
                            buf_jpg = io.BytesIO()
                            comp_pil.save(buf_jpg, format="JPEG", quality=93)
                            up_img = subir_archivo_generico_a_drive(
                                buf_jpg.getvalue(), folder_id_cache, f"cache_estudio_{epoca['id']}_manos.jpg", "image/jpeg"
                            )
                            new_img_id = up_img.get("id", "")
                            if new_img_id:
                                vent = json.loads(cache["ventana_json"]) if cache.get("ventana_json") else [30, 500, 560, 1070]
                                estado_n = "SI" if len(pts_nuevas) > 0 else "REVISAR_MANOS"
                                guardar_estudio_epoca_sheet(
                                    fila_cache, epoca_eff, new_img_id, "",
                                    vent, [ty1, tx1, ty2, tx2], _y_lock_por_epoca(epoca_eff, (tx1, ty1, tx2, ty2)),
                                    aprobado=estado_n, prev_url=cache.get("ver_video", "")
                                )
                                print(f"   -> Estudio [{epoca['id']}] actualizado en Drive: https://drive.google.com/file/d/{new_img_id}/view")
                        except Exception as e_upm:
                            print(f"   [Aviso guardando estudio con manos {epoca['id']}] {e_upm}")

                if (len(pts_manos) > 0) and (not vid_wan_id) and DRIVE_UPLOAD_URL:
                    wan_mp4 = _llamar_hf_space_wan_i2v(Image.fromarray(room_u8), _prompt_wan_movimiento_epoca(epoca_eff), tmp_dir, epoca["id"])
                    if wan_mp4 and os.path.exists(wan_mp4):
                        try:
                            with open(wan_mp4, "rb") as fw:
                                up_wan = subir_video_a_drive(fw.read(), folder_id_cache, f"manos_wan_{epoca['id']}.mp4")
                            vid_wan_id = up_wan.get("id", "")
                            if vid_wan_id:
                                actualizar_celda_estudio_sheet(epoca["id"], "D", vid_wan_id)
                                print(f"   -> Bucle Wan 2.2 guardado en col D ({vid_wan_id})")
                        except Exception as e_uw:
                            print(f"   [Aviso subiendo bucle Wan 2.2] {e_uw}")

                wan_frames = _cargar_frames_wan_loop(vid_wan_id)
                quad_pts = ev.detectar_quad_superficie(room_u8, (tx1, ty1, tx2, ty2), epoca_eff["modo_texto"])
                screen_mask = None
                if quad_pts is not None:
                    m_u8 = np.zeros((1920, 1080), dtype=np.uint8)
                    cv2.fillPoly(m_u8, [quad_pts.astype(np.int32)], 255)
                    screen_mask = cv2.GaussianBlur(m_u8, (5, 5), 0).astype(np.float32) / 255.0

                anim_manos = ev.preparar_animador_manos_21pts(room_u8, pts_manos)
                depth = ev.estimar_profundidad_25d(room_u8)
                atm_info = ev.preparar_atmosfera_epoca(room_u8, epoca_eff)
                print(f"   -> Estudio FIJO cacheado [{epoca_eff['nombre']}] | manos={len(anim_manos)} | wan_frames={len(wan_frames)}")
                return room_u8, depth, (tx1, ty1, tx2, ty2), screen_mask, quad_pts, anim_manos, atm_info, epoca_eff, wan_frames
            except Exception as e_c:
                print(f"   [Aviso cargando caché de época {epoca['id']}] {e_c}")

    room_pil = None
    verificado_ok = False
    pts_manos = []
    if os.path.exists(ruta_fija):
        print(f"   -> Cargando estudio fijo local: {ruta_fija}")
        room_pil = Image.open(ruta_fija).convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
        ok_f, pts_f, _ = ev.detectar_y_validar_manos_21pts(np.array(room_pil), epoca["modo_texto"])
        pts_manos = pts_f if ok_f else []
        verificado_ok = True
    else:
        print(f"   -> Generando estudio histórico [{epoca['nombre']}]...")
        for intento in range(3):
            gen = generar_imagen_ia_gratis(epoca["prompt_room"], width=576, height=1024, seed=random.randint(1, 2_147_483_647))
            if gen is None:
                continue
            cand = gen.resize((W, H), Image.Resampling.LANCZOS)
            room_pil = cand
            ok_v, pts_v = _verificar_estudio_con_manos(cand, epoca)
            if ok_v:
                pts_manos = pts_v
                verificado_ok = True
                break

        if room_pil is not None and not verificado_ok:
            print("   -> Aplicando reparación de manos en 1ª persona...")
            rep = _reparar_manos_en_estudio(room_pil, epoca)
            if rep is not None:
                cand_rep = rep.resize((W, H), Image.Resampling.LANCZOS)
                ok_v, pts_v = _verificar_estudio_con_manos(cand_rep, epoca)
                if ok_v:
                    room_pil = cand_rep
                    pts_manos = pts_v
                    verificado_ok = True

    if room_pil is None:
        room_pil = Image.new("RGB", (W, H), "#221813")
        zonas = {"ventana": [30, 500, 560, 1070], "trabajo": list(epoca["default_zona"])}
        screen_mask, quad_pts = None, None
        generacion_real = False
    else:
        zonas, screen_mask, quad_pts = _detectar_zonas_estudio_epoca(room_pil, epoca)
        generacion_real = True

    wy1, wx1, wy2, wx2 = zonas["ventana"]
    wy1, wx1 = max(0, wy1), max(100, wx1)
    wy2, wx2 = min(900, wy2), min(W, wx2)
    if (wx2 - wx1) < 220 or (wy2 - wy1) < 220:
        wy1, wx1, wy2, wx2 = 30, 500, 560, 1070

    arr_room = np.array(room_pil).astype(np.float32)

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

        tinte = np.array(epoca["tinte_luz"], dtype=np.float32)
        arr_t = cv2.GaussianBlur(np.array(t_crop), (5, 5), 0).astype(np.float32)
        arr_t = np.clip(arr_t * tinte + np.array([12, 8, 4]), 0, 255)

        roi_u8 = np.clip(arr_room[wy1:wy2, wx1:wx2], 0, 255).astype(np.uint8)
        gray_win = cv2.cvtColor(roi_u8, cv2.COLOR_RGB2GRAY).astype(np.float32)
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
    depth = ev.estimar_profundidad_25d(room_u8)
    anim_manos = ev.preparar_animador_manos_21pts(room_u8, pts_manos)
    atm_info = ev.preparar_atmosfera_epoca(room_u8, epoca)
    ty1, tx1, ty2, tx2 = zonas["trabajo"]

    wan_frames = []
    vid_wan_id = ""
    if generacion_real and not os.path.exists(ruta_fija) and DRIVE_UPLOAD_URL:
        if len(pts_manos) > 0:
            wan_mp4 = _llamar_hf_space_wan_i2v(Image.fromarray(room_u8), _prompt_wan_movimiento_epoca(epoca), tmp_dir, epoca["id"])
            if wan_mp4 and os.path.exists(wan_mp4):
                try:
                    with open(wan_mp4, "rb") as fw:
                        up_wan = subir_video_a_drive(fw.read(), folder_id_cache, f"manos_wan_{epoca['id']}.mp4")
                    vid_wan_id = up_wan.get("id", "")
                    wan_frames = _cargar_frames_wan_loop(vid_wan_id)
                except Exception:
                    pass
        try:
            buf_jpg = io.BytesIO()
            Image.fromarray(room_u8).save(buf_jpg, format="JPEG", quality=93)
            up_img = subir_archivo_generico_a_drive(buf_jpg.getvalue(), folder_id_cache, f"cache_estudio_{epoca['id']}.jpg", "image/jpeg")
            img_id_saved = up_img.get("id", "")
            if img_id_saved:
                estado_ap = "SI" if verificado_ok else "REVISAR_MANOS"
                guardar_estudio_epoca_sheet(
                    fila_cache, epoca, img_id_saved, vid_wan_id,
                    [wy1, wx1, wy2, wx2], [ty1, tx1, ty2, tx2],
                    _y_lock_por_epoca(epoca, (tx1, ty1, tx2, ty2)), aprobado=estado_ap
                )
                print(f"   -> Estudio [{epoca['id']}] guardado en Drive: https://drive.google.com/file/d/{img_id_saved}/view")
        except Exception as e_save:
            print(f"   [Aviso guardando caché de época] {e_save}")

    return room_u8, depth, (tx1, ty1, tx2, ty2), screen_mask, quad_pts, anim_manos, atm_info, dict(epoca), wan_frames


def generar_preview_estudio_mp4(
    tmp_dir: str,
    epoca: dict,
    room_rgb: np.ndarray,
    room_depth: np.ndarray,
    trabajo_box: tuple[int, int, int, int],
    screen_mask: np.ndarray | None,
    quad_pts: np.ndarray | None,
    anim_manos: list,
    atm_info: dict,
    folder_id_cache: str,
    wan_frames: list | None = None,
) -> str:
    if not DRIVE_UPLOAD_URL:
        return ""

    dur = 5.0
    fps = 30
    total_frames = int(round(dur * fps))
    path_keys = os.path.join(tmp_dir, f"prev_keys_{epoca['id']}.wav")
    pulsos = ev.generar_sonido_escritura_epoca(path_keys, dur, epoca["sonido"])
    out_mp4 = os.path.join(tmp_dir, f"preview_{epoca['id']}.mp4")

    cmd_ff = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24", "-s", "1080x1920", "-r", str(fps), "-i", "-",
        "-i", path_keys,
        "-filter_complex", f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{dur:.2f},volume=0.85[aout]",
        "-map", "0:v", "-map", "[aout]",
        "-t", f"{dur:.2f}", "-r", str(fps),
        "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
        "-crf", "26", "-maxrate", "700k", "-bufsize", "1400k",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "64k",
        "-movflags", "+faststart", out_mp4
    ]

    escena_25d = ev.Escena25D(room_rgb, room_depth, 1080, 1920, base_zoom=1.03)
    texto_demo = (
        f"ARCHIVO HISTÓRICO DE MURCIA • {epoca['nombre'].upper()} • "
        "SEMANA SANTA DE MURCIA • LOS ESTANTES Y CABOS DE ANDAS EN LA CRÓNICA ANTIGUA..."
    )
    f_badge = ev.cargar_fuente(ev.FONT_MONO, 20)
    y_lock = _y_lock_por_epoca(epoca, trabajo_box)
    usa_wan = bool(wan_frames)

    print(f"   -> Generando preview animado 5s [{epoca['id']}] (manos={len(anim_manos)}, wan={'SI' if usa_wan else 'NO'})...")
    proc = subprocess.Popen(cmd_ff, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for f_idx in range(total_frames):
            t_sec = f_idx / fps
            t_glob = f_idx / max(1, total_frames - 1)
            frame_src = room_rgb.copy()
            if usa_wan:
                _componer_manos_wan_en_frame(frame_src, wan_frames[f_idx % len(wan_frames)], y_lock)
            else:
                ev.animar_manos_con_21_puntos(frame_src, t_sec, pulsos, anim_manos, {}, epoca)

            ev.animar_escritura_epoca_perspectiva(frame_src, t_sec, pulsos, texto_demo, trabajo_box, quad_pts, screen_mask, epoca, f_idx)
            ev.aplicar_efectos_atmosfera_epoca(frame_src, f_idx, atm_info, trabajo_box)

            escena_25d.img = frame_src
            canvas = escena_25d.frame(t_glob, amp_x=11.0, amp_y=6.0, zoom_extra=0.04)

            pil_b = Image.fromarray(canvas)
            db = ImageDraw.Draw(pil_b)
            db.rectangle([(26, 28), (690, 74)], fill="#1B1412", outline="#E5D8BF", width=2)
            modo_anim = "WAN2.2" if usa_wan else f"21pt={len(anim_manos)}"
            db.text((40, 51), f"PREVIEW • {epoca['id']} • {modo_anim}", fill="#F4EFE6", font=f_badge, anchor="lm")
            proc.stdin.write(np.array(pil_b).tobytes())

        proc.stdin.close()
        stderr_out = proc.stderr.read().decode("utf-8", errors="ignore")
        ret = proc.wait()
        if ret != 0:
            print(f"   [Aviso preview FFmpeg {epoca['id']}] {stderr_out[-250:]}")
            return ""
    finally:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()

    try:
        with open(out_mp4, "rb") as fv:
            up_vid = subir_video_a_drive(fv.read(), folder_id_cache, f"preview_estudio_{epoca['id']}.mp4")
        vid_id = up_vid.get("id", "")
        if vid_id:
            url_prev = f"https://drive.google.com/file/d/{vid_id}/view"
            actualizar_celda_estudio_sheet(epoca["id"], "L", url_prev)
            print(f"   -> Vídeo preview [{epoca['id']}] listo: {url_prev}")
        return vid_id
    except Exception as e_up:
        print(f"   [Aviso subiendo preview {epoca['id']}] {e_up}")
        return ""


def generar_storyboard_huerta(
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    texto_locucion: str,
    laminas: list,
    foco: str = "",
    correcciones: str = "",
    datos_verificados: str = "",
) -> dict:
    resumen = "\n".join(f"- {str(l.get('titulo','')).strip()}: {str(l.get('cuerpo','')).strip()}" for l in laminas[:5])[:2400]
    tema_eff = foco or cofradia

    bloque_corr = ""
    if correcciones or datos_verificados:
        bloque_corr = (
            "\n=== INSTRUCCIONES Y CORRECCIONES DEL EDITOR PARA LOS DIBUJOS (OBLIGATORIAS) ===\n"
            + (f"- Correcciones solicitadas: {correcciones}\n" if correcciones else "")
            + (f"- Datos verificados: {datos_verificados}\n" if datos_verificados else "")
            + "Si el editor ha indicado cambiar el dibujo 1, dibujo 2 o dibujo 3, OBEDECE EXACTAMENTE esa asignación.\n"
        )

    prompt = (
        f"Eres el Director de Arte Historiador de 'Las Correlativas Murcianas'.\n"
        f"{GUIA_COFRADIAS_MURCIA}\n\n"
        f"Cofradía/Tema del documento: {tema_eff} ({periodico}, {fecha_doc}).\n"
        f"Locución verificada: {texto_locucion}\n"
        f"Hechos reales del documento:\n{resumen}\n"
        f"{bloque_corr}\n"
        f"REGLAS ESTRICTAS DE RIGOR Y VARIEDAD:\n"
        f"1) Cíñete EXCLUSIVAMENTE a la cofradía de arriba, su iglesia sede real, sus pasos y sus escultores exactos según la guía, el documento y las correcciones del editor.\n"
        f"2) PROHIBIDO mezclar otra cofradía o escultor ajeno.\n"
        f"3) Las 3 escenas DEBEN ser 3 sujetos visuales DISTINTOS (nunca repitas la misma iglesia ni el mismo paso).\n"
        f"Devuelve JSON con EXACTAMENTE 3 objetos en 'dibujos', cada uno con:\n"
        f"- 'titulo_breve': titular solemne en español (máx 5 palabras).\n"
        f"- 'tipo_sujeto': uno de ['iglesia', 'paso_cofradia', 'escultor_persona', 'prensa_ciudad'].\n"
        f"- 'entidad_exacta': nombre propio EXACTO incluyendo cofradía/paso/nazarenos o escultor.\n"
        f"- 'query_foto': consulta CORTA (3-5 palabras clave) ideal para buscar en Google/Bing Imágenes.\n"
        f"- 'prompt_en': prompt de respaldo en INGLÉS (55 palabras) para grabado sobre papiro #EDE1C8 tinta sepia y granate de esa escena exacta, sin texto.\n"
        f"DEVUELVE SOLO JSON VÁLIDO: {{\"dibujos\": [...]}}"
    )
    raw = _llamar_ia_guion(prompt, temp=0.05)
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
                "tipo_sujeto": "prensa_ciudad",
                "entidad_exacta": f"Diario {periodico or 'La Verdad'} de Murcia",
                "query_foto": f"{periodico or 'La Verdad'} Murcia hemeroteca",
                "prompt_en": "Vintage Spanish copperplate ink engraving with sepia and maroon wash isolated on aged cream papyrus #EDE1C8, antique printing press and newspaper pages, no text"
            },
            {
                "titulo_breve": f"{tema_eff[:28]}",
                "tipo_sujeto": "paso_cofradia",
                "entidad_exacta": f"{tema_eff} Murcia",
                "query_foto": f"{tema_eff} Murcia",
                "prompt_en": f"Spanish copperplate ink engraving with sepia and deep maroon #6E2625 wash on aged cream papyrus #EDE1C8, faithful scene of {tema_eff} in Murcia, no text"
            },
            {
                "titulo_breve": f"Murcia {fecha_doc}",
                "tipo_sujeto": "paso_cofradia",
                "entidad_exacta": f"Nazarenos {tema_eff} Murcia",
                "query_foto": f"nazarenos {tema_eff} Murcia",
                "prompt_en": "Spanish copperplate ink engraving with sepia and deep maroon #6E2625 wash on aged cream papyrus #EDE1C8, historic Murcia street procession at dusk, no text"
            },
        ],
    }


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
        f"1) Un paso, edificio o escena que NO corresponde al tema pedido (ni arquitectura colonial hispanoamericana, ni animales ni escenas ajenas).\n"
        f"2) Objetos absurdos, depósitos metálicos o indumentaria andaluza oculta bajo faldones largos.\n"
        f"3) Texto moderno o deformado.\n"
        f"Responde SOLO JSON válido: {{\"valido\": true/false, \"motivo\": \"breve\"}}"
    )
    for k in GEMINI_KEYS[:1]:
        try:
            r = requests.post(
                "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent",
                headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                json={"contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 120}},
                timeout=16,
            )
            if r.status_code == 200:
                res = _parsear_json_vision(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                if res is not None and "valido" in res:
                    return bool(res["valido"])
        except Exception:
            pass
    return True


def encajar_documento_proporcional_en_papiro(doc_pil: Image.Image, box_w: int = 740, box_h: int = 440) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    src = doc_pil.convert("RGB")
    ratio = src.width / max(1, src.height)
    pw = box_w
    ph = int(round(pw / ratio))
    if ph > box_h:
        ph = box_h
        pw = max(1, int(round(ph * ratio)))
    ox = (box_w - pw) // 2
    oy = (box_h - ph) // 2

    lienzo = Image.new("RGB", (box_w, box_h), (237, 225, 200))
    lienzo.paste(src.resize((pw, ph), Image.Resampling.LANCZOS), (ox, oy))
    return np.array(lienzo), (ox, oy, ox + pw, oy + ph)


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
    folder_id: str = "",
    foco: str = "",
    correcciones: str = "",
    datos_verificados: str = "",
):
    dur_total = min(88.0, max(dur_audio + 4.5, 38.0))
    fps = 30
    total_frames = int(round(dur_total * fps))

    anio_doc = ev.extraer_anio_documento(fecha_doc, cofradia, laminas_texto)
    epoca = ev.obtener_perfil_epoca(anio_doc)
    print(f"   -> Época histórica detectada: {epoca['nombre']}")

    torre_pil = descargar_torre_catedral_murcia()
    sb = generar_storyboard_huerta(
        cofradia, periodico, fecha_doc, texto_locucion, laminas_texto,
        foco=foco, correcciones=correcciones, datos_verificados=datos_verificados
    )
    ctx_doc = f"{foco or cofradia} {periodico} {fecha_doc} {texto_locucion} {correcciones} " + " ".join(
        f"{l.get('titulo','')} {l.get('cuerpo','')}" for l in laminas_texto[:5]
    )

    room_rgb, room_depth, trabajo_box, screen_mask, quad_pts, anim_manos, atm_info, epoca, wan_frames = construir_habitacion_realista_con_catedral(
        torre_pil, epoca, tmp_dir, folder_id_cache=folder_id
    )
    escena_room_25d = ev.Escena25D(room_rgb, room_depth, 1080, 1920, base_zoom=1.03)
    y_lock = _y_lock_por_epoca(epoca, trabajo_box)

    papiro_base_rgb, papiro_mask = ev.crear_mascara_papiro_envejecido(860, 810)

    dibujos_data = []
    urls_usadas = set()
    firmas_vistas = []
    for idx_d, d_info in enumerate(sb.get("dibujos", [])[:3]):
        p_en = d_info.get("prompt_en", "")
        tit_b = d_info.get("titulo_breve", cofradia)[:34]
        tipo_s = (d_info.get("tipo_sujeto") or "paso_cofradia").strip()
        ent_ex = (d_info.get("entidad_exacta") or tit_b).strip()
        q_foto = d_info.get("query_foto") or f"{ent_ex} Murcia"
        im_d = None

        foto_web = buscar_foto_real_web_escena(q_foto, ent_ex, tipo_s, ctx_doc, urls_usadas, firmas_vistas)
        if foto_web is not None:
            im_d = ev.convertir_a_grabado_pergamino(foto_web, (600, 600))

        if im_d is None:
            ref_exacta = buscar_referencia_exacta_escena(ent_ex, tipo_s, ctx_doc, urls_usadas, firmas_vistas)
            if ref_exacta is not None:
                print(f"   -> Referencia EXACTA de catálogo Murcia ({ref_exacta['titulo']}) para '{ent_ex}'")
                im_d = ev.convertir_a_grabado_pergamino(ref_exacta["pil"], (600, 600))

        if im_d is None and p_en:
            im_cand = generar_imagen_ia_gratis(p_en, 600, 600)
            if im_cand is not None and not _es_duplicada_visual(im_cand, firmas_vistas) and verificar_rigor_visual_ia(im_cand, f"{ent_ex} ({tit_b}) - {foco or cofradia}"):
                firmas_vistas.append(_firma_visual_img(im_cand))
                print(f"   -> Grabado histórico específico generado para '{ent_ex}'")
                im_d = ev.convertir_a_grabado_pergamino(im_cand, (600, 600))

        if im_d is None:
            src_fb = None
            for cand_lam in (lamina_imgs + ([orig_img] if orig_img is not None else [])):
                if cand_lam is not None and not _es_duplicada_visual(cand_lam, firmas_vistas):
                    src_fb = cand_lam
                    firmas_vistas.append(_firma_visual_img(cand_lam))
                    break
            im_d = ev.convertir_a_grabado_pergamino(src_fb, (600, 600)) if src_fb is not None else Image.new("RGB", (600, 600), "#EDE1C8")

        rgb_d, cnt_d = ev.preparar_trazos_dibujo(im_d, 600, 600, base_bg=(237, 225, 200))
        depth_d = ev.estimar_profundidad_25d(rgb_d)
        escena_d_25d = ev.Escena25D(rgb_d, depth_d, 600, 600, base_zoom=1.00)
        dibujos_data.append((tit_b, rgb_d, cnt_d, escena_d_25d))

    doc_src = orig_img if orig_img is not None else (lamina_imgs[-1] if lamina_imgs else Image.new("RGB", (740, 440), "#EDE1C8"))
    doc_np, doc_rect_local = encajar_documento_proporcional_en_papiro(doc_src, 740, 440)
    escena_doc_25d = ev.Escena25D(doc_np, ev.estimar_profundidad_25d(doc_np), 740, 440, base_zoom=1.00)

    logo_rgb, logo_alpha, logo_cnt = ev.preparar_emblema_pergamino(logo_img, 180)
    escudo_rgb, escudo_alpha, escudo_cnt = ev.preparar_emblema_pergamino(escudo_img, 180)
    print(f"   -> Emblemas listos: escudo_trazos={len(escudo_cnt)} | logo_trazos={len(logo_cnt)}")

    path_keys = os.path.join(tmp_dir, "escritura.wav")
    pulsos = ev.generar_sonido_escritura_epoca(path_keys, dur_total, epoca["sonido"])

    ass_esc = path_ass.replace("\\", "/").replace(":", "\\:")
    inputs_ff = ["-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24", "-s", "1080x1920", "-r", str(fps), "-i", "-"]
    inputs_ff.extend(["-i", path_mp3, "-i", path_keys])
    if audio_marcha:
        inputs_ff.extend(["-ss", str(marcha_start), "-i", audio_marcha])

    fade_st = max(0.5, dur_total - 2.2)
    if audio_marcha:
        af = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=1.30[voz];"
            f"[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=0.12[keys];"
            f"[3:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,"
            f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_st:.2f}:d=2.2,volume=0.18[mar];"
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

    f_type = ev.cargar_fuente(ev.FONT_MONO, 24)
    f_hook = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 34)
    f_pie = ev.cargar_fuente(ev.FONT_SERIF_ITALIC, 20)

    f_hook_end = int(4.2 * fps)
    f_doc_start = max(f_hook_end + 120, total_frames - int(9.5 * fps))
    n_dib = max(1, len(dibujos_data))
    frames_por_dib = max(60, (f_doc_start - f_hook_end) // n_dib)
    frames_respiro = int(0.65 * fps)

    def _componer_papiro(canvas_dst: np.ndarray, papiro_contenido: np.ndarray, x: int = 110, y: int = 105):
        h_p, w_p = papiro_contenido.shape[:2]
        sx1, sy1 = min(1080, x + 12), min(1920, y + 16)
        sx2, sy2 = min(1080, x + w_p + 18), min(1920, y + h_p + 20)
        canvas_dst[sy1:sy2, sx1:sx2] = cv2.convertScaleAbs(canvas_dst[sy1:sy2, sx1:sx2], alpha=0.42, beta=0)
        roi = canvas_dst[y:y + h_p, x:x + w_p].astype(np.float32)
        blended = roi * (1.0 - papiro_mask) + papiro_contenido.astype(np.float32) * papiro_mask
        canvas_dst[y:y + h_p, x:x + w_p] = np.clip(blended, 0, 255).astype(np.uint8)

    texto_maquina = (f"{foco or cofradia} • {periodico} ({fecha_doc}) • " + texto_locucion).upper()
    print(f"   -> Renderizando {total_frames} frames ({dur_total:.1f}s): {epoca['nombre']} (wan={'SI' if wan_frames else 'NO'})...")
    proc = subprocess.Popen(cmd_ff, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for f_idx in range(total_frames):
            t_sec = f_idx / fps
            t_glob = f_idx / max(1, total_frames - 1)

            frame_src = room_rgb.copy()
            if wan_frames:
                _componer_manos_wan_en_frame(frame_src, wan_frames[f_idx % len(wan_frames)], y_lock)
            else:
                ev.animar_manos_con_21_puntos(frame_src, t_sec, pulsos, anim_manos, {}, epoca)

            ev.animar_escritura_epoca_perspectiva(frame_src, t_sec, pulsos, texto_maquina, trabajo_box, quad_pts, screen_mask, epoca, f_idx)
            ev.aplicar_efectos_atmosfera_epoca(frame_src, f_idx, atm_info, trabajo_box)

            escena_room_25d.img = frame_src
            canvas = escena_room_25d.frame(t_glob, amp_x=12.0, amp_y=6.0, zoom_extra=0.04)
            luz_var = 0.97 + 0.03 * math.sin(f_idx * 0.22)
            canvas = cv2.convertScaleAbs(canvas, alpha=luz_var, beta=0)

            if f_idx < f_hook_end:
                p_loc = f_idx / max(1, f_hook_end)
                pil_c = Image.fromarray(canvas)
                dc = ImageDraw.Draw(pil_c)
                dc.rectangle([(80, 745), (1000, 910)], fill="#EDE1C8", outline="#6E2625", width=4)
                l1 = (foco or cofradia)[:32].upper()
                l2 = f"{periodico} • {fecha_doc or 'ARCHIVO HISTÓRICO'}".strip(" •")
                c1 = max(1, int(len(l1) * min(1.0, p_loc * 1.7)))
                c2 = max(0, int(len(l2) * max(0.0, (p_loc - 0.35) * 1.8)))
                dc.text((540, 804), l1[:c1] + ("_" if c1 < len(l1) and f_idx % 10 < 5 else ""), fill="#6A1B1A", font=f_hook, anchor="mm")
                if c2 > 0:
                    dc.text((540, 868), l2[:c2], fill="#3B322E", font=f_type, anchor="mm")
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
                        dib = pap[110:710, 130:730].copy()
                        p_stroke = min(1.0, p_loc / 0.48)
                        n_draw = max(1, int(len(cnt_d) * p_stroke))
                        cv2.drawContours(dib, cnt_d[:n_draw], -1, (58, 26, 24), 2)

                        if p_stroke < 0.98 and n_draw > 0 and len(cnt_d[n_draw - 1]) > 0:
                            pt = cnt_d[n_draw - 1][-1][0]
                            px, py = int(np.clip(pt[0], 10, 588)), int(np.clip(pt[1], 10, 588))
                            cv2.circle(dib, (px, py), 8, (150, 75, 65), -1)
                            cv2.circle(dib, (px, py), 4, (72, 24, 24), -1)

                        if p_loc > 0.44:
                            alpha_fill = min(1.0, (p_loc - 0.44) / 0.26)
                            dib = (dib.astype(np.float32) * (1.0 - alpha_fill) + rgb_d.astype(np.float32) * alpha_fill).astype(np.uint8)
                    else:
                        p_25 = (p_loc - 0.72) / 0.28
                        dib = escena_d_25d.frame(p_25, amp_x=15.0, amp_y=10.0, zoom_extra=0.08)

                    pap[110:710, 130:730] = dib
                    pil_p = Image.fromarray(pap)
                    dp = ImageDraw.Draw(pil_p)
                    chars = max(1, int(len(tit_b) * min(1.0, p_loc * 2.2)))
                    cur = "_" if (chars < len(tit_b) and f_idx % 10 < 5) else ""
                    dp.text((430, 58), tit_b[:chars] + cur, fill="#6A1B1A", font=f_type, anchor="mm")
                    dp.line([(110, 88), (750, 88)], fill="#8C7369", width=2)
                    dp.text((430, 764), f"{(foco or cofradia)[:32]}  •  {fecha_doc}", fill="#5A4A42", font=f_pie, anchor="mm")
                    _componer_papiro(canvas, np.array(pil_p), x=110, y=105)

            else:
                p_loc = (f_idx - f_doc_start) / max(1, total_frames - f_doc_start - 1)
                pap = papiro_base_rgb.copy()

                doc_25 = escena_doc_25d.frame(p_loc, amp_x=14.0, amp_y=10.0, zoom_extra=0.08)
                pap[88:528, 60:800] = doc_25
                rx1, ry1, rx2, ry2 = doc_rect_local
                cv2.rectangle(pap, (60 + rx1, 88 + ry1), (60 + rx2, 88 + ry2), (110, 38, 37), 3)

                def _pintar_emblema(em_rgb, em_alpha, em_cnt, bx, by):
                    if em_rgb is None or em_alpha is None:
                        return
                    zona = pap[by:by + 180, bx:bx + 180].copy()

                    if em_cnt:
                        p_tr = min(1.0, p_loc / 0.38)
                        nd = max(1, int(len(em_cnt) * p_tr))
                        cv2.drawContours(zona, em_cnt[:nd], -1, (64, 28, 26), 2)
                        if p_tr < 0.96 and len(em_cnt[nd - 1]) > 0:
                            pt = em_cnt[nd - 1][-1][0]
                            px, py = int(np.clip(pt[0], 6, 172)), int(np.clip(pt[1], 6, 172))
                            cv2.circle(zona, (px, py), 5, (145, 70, 62), -1)
                            cv2.circle(zona, (px, py), 3, (72, 24, 24), -1)

                    inicio_fill = 0.22 if em_cnt else 0.0
                    if p_loc >= inicio_fill:
                        af_e = min(1.0, (p_loc - inicio_fill) / 0.28)
                        mezcla = zona.astype(np.float32) * (1.0 - em_alpha * af_e) + em_rgb.astype(np.float32) * (em_alpha * af_e)
                        zona = np.clip(mezcla, 0, 255).astype(np.uint8)

                    pap[by:by + 180, bx:bx + 180] = zona

                _pintar_emblema(escudo_rgb, escudo_alpha, escudo_cnt, 135, 558)
                _pintar_emblema(logo_rgb, logo_alpha, logo_cnt, 545, 558)

                pil_p = Image.fromarray(pap)
                dp = ImageDraw.Draw(pil_p)
                dp.rectangle([(55, 26), (805, 74)], fill="#6E2625")
                dp.text((430, 50), "PRUEBA DOCUMENTAL ORIGINAL • COMENTA ARCHIVO", fill="#F4EFE6", font=f_type, anchor="mm")
                dp.text((430, 770), "LAS CORRELATIVAS MURCIANAS  •  @lascorrelativasmurcianas", fill="#6A1B1A", font=f_pie, anchor="mm")
                _componer_papiro(canvas, np.array(pil_p), x=110, y=105)

            proc.stdin.write(canvas.tobytes())

        proc.stdin.close()
        stderr_out = proc.stderr.read().decode("utf-8", errors="ignore")
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"FFmpeg falló en CRONICA_HUERTA ({ret}): {stderr_out[-350:]}")
    finally:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()


def _parsear_instrucciones_extra(raw_extra: str) -> tuple[str, str]:
    txt = (raw_extra or "").strip()
    if not txt:
        return "", ""
    if txt.startswith("{"):
        try:
            obj = json.loads(txt)
            if isinstance(obj, dict):
                return str(obj.get("foco") or "").strip(), str(obj.get("correcciones") or "").strip()
        except Exception:
            pass
    return "", txt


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

    foco_extra, correcciones = _parsear_instrucciones_extra(extra_raw)
    cofradia_eff = foco_extra or cofradia
    datos_verificados = _verificar_datos_correccion_ia(cofradia_eff, correcciones)

    print(f"\n-> Procesando {id_reel} | Modo: {modo} | Cofradía: {cofradia_eff}" + (f" | Correcciones: {correcciones[:80]}" if correcciones else ""))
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

            tit_primera = laminas_texto[0].get("titulo", "") if (laminas_texto and isinstance(laminas_texto[0], dict)) else ""
            texto_voz_first = _titulo_natural_para_tts(tit_primera, cofradia_eff)
            texto_voz_last = "¿Quieres ver el documento histórico original completo? Comenta la palabra ARCHIVO y te lo enviamos por mensaje privado."

            voz_first_mp3 = os.path.join(tmp_dir, "mixto_voz_1.mp3")
            voz_last_mp3 = os.path.join(tmp_dir, "mixto_voz_2.mp3")
            dur_v1 = generar_audio_solo(texto_voz_first, voz_first_mp3)
            dur_v2 = generar_audio_solo(texto_voz_last, voz_last_mp3)
            print(f"   -> Mixto locutado: portada ({dur_v1:.2f}s)='{texto_voz_first}' | final ({dur_v2:.2f}s)='Llamada ARCHIVO'")

            out_first = os.path.join(tmp_dir, "mixto_portada.mp4")
            out_last = os.path.join(tmp_dir, "mixto_final.mp4")
            print("   -> Renderizando clips 1:1 de Portada Viva y Lámina Final Viva con locución...")
            construir_clip_mixto_1x1(tmp_dir, im_first, True, audio_m, start_m, out_first, path_voz_mp3=voz_first_mp3, dur_voz=dur_v1)
            construir_clip_mixto_1x1(tmp_dir, im_last, False, audio_m, start_m + 5, out_last, path_voz_mp3=voz_last_mp3, dur_voz=dur_v2)

            with open(out_first, "rb") as f1, open(out_last, "rb") as f2:
                r1 = subir_video_a_drive(f1.read(), folder_id, f"mixto_portada_{int(time.time())}.mp4")
                r2 = subir_video_a_drive(f2.read(), folder_id, f"mixto_final_{int(time.time())}.mp4")

            mix_ids_json = json.dumps({"vidFirst": r1.get("id", ""), "vidLast": r2.get("id", "")})
            actualizar_fila_reel(fila, "LISTO", mix_ids_json, r1.get("url", ""))
            print("   -> [LISTO] Clips 1:1 locutados para Carrusel Mixto guardados en Drive.")
            return

        if modo in ("CRONICA_HUERTA", "DOCUMENTAL_TV", "CINE_HUERTA"):
            obj_pal = "95 y 112 palabras exactas (36 a 43 segundos)"
            tope_pal = 118
        else:
            obj_pal = "55 y 68 palabras exactas (resumen ágil de 24 a 32 segundos)"
            tope_pal = 74

        texto_locucion = generar_guion_locucion(
            cofradia_eff, periodico, fecha_doc, laminas_texto, caption,
            palabras_objetivo=obj_pal, max_palabras_tope=tope_pal,
            foco=foco_extra, correcciones=correcciones, datos_verificados=datos_verificados,
        )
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

        logo_img = bytes_a_imagen_pil(logo_bytes) if logo_bytes else None
        escudo_img = bytes_a_imagen_pil(escudo_bytes) if escudo_bytes else None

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
                cofradia_eff, periodico, fecha_doc, path_mp3, path_srt, dur_audio,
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
            print("   -> Renderizando Crónica en Papiro + Estudio Wan 2.2 / 21pt + Documento Fiel...")
            construir_reel_cronica_huerta(
                tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img,
                cofradia_eff, periodico, fecha_doc, texto_locucion, laminas_texto,
                path_mp3, path_ass, dur_audio, audio_m, start_m, out_mp4, folder_id=folder_id,
                foco=foco_extra, correcciones=correcciones, datos_verificados=datos_verificados,
            )
        elif modo == "DOCUMENTAL_TV":
            orig_bytes = descargar_drive_por_id(orig_id)
            orig_img = bytes_a_imagen_pil(orig_bytes) if orig_bytes else None
            lamina_imgs = []
            for fid in file_ids:
                b = descargar_drive_por_id(fid)
                if b:
                    lamina_imgs.append(bytes_a_imagen_pil(b))
            print("   -> Renderizando Documental TV Barroco por Épocas (Remotion + voz + marcha)...")
            construir_reel_documental_tv(
                tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img,
                cofradia_eff, periodico, fecha_doc, texto_locucion, laminas_texto,
                path_mp3, path_srt, dur_audio, audio_m, start_m, out_mp4, folder_id=folder_id,
                foco=foco_extra, correcciones=correcciones, datos_verificados=datos_verificados,
            )
        elif modo == "CINE_HUERTA":
            orig_bytes = descargar_drive_por_id(orig_id)
            orig_img = bytes_a_imagen_pil(orig_bytes) if orig_bytes else None
            lamina_imgs = []
            for fid in file_ids:
                b = descargar_drive_por_id(fid)
                if b:
                    lamina_imgs.append(bytes_a_imagen_pil(b))
            print("   -> Renderizando Cine Casa de Huerta Murciana (Remotion + Wan 2.2 + Campana)...")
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
                    "generar_imagen_ia_gratis": generar_imagen_ia_gratis,
                    "llamar_hf_space_wan_i2v": _llamar_hf_space_wan_i2v,
                    "descargar_torre_catedral_murcia": descargar_torre_catedral_murcia,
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
                },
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
                cofradia_eff, periodico, fecha_doc, path_mp3, path_srt, dur_audio,
                audio_m, start_m, out_mp4
            )

        with open(out_mp4, "rb") as f_mp4:
            mp4_bytes = f_mp4.read()
        print(f"   -> MP4 generado ({len(mp4_bytes) // 1024} KB). Subiendo a Drive...")

        res_drive = subir_video_a_drive(mp4_bytes, folder_id, nombre_mp4)
        actualizar_fila_reel(fila, "LISTO", res_drive.get("id", ""), res_drive.get("url", ""))
        print(f"   -> [LISTO] Reel guardado en Drive: {res_drive.get('url', '')}")


def _obtener_folder_destino_estudios() -> str:
    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_REELS}'!F2:F20"
        ).execute()
        for r in res.get("values", []):
            if r and (r[0] or "").strip():
                return r[0].strip()
    except Exception:
        pass
    return "HISTORIAS_IG"


def preparar_estudios_catalogo(solo_epoca: str = ""):
    print("-> Modo PREPARACIÓN Y REVISIÓN DE AMBIENTACIONES, MANOS POV Y ANIMACIÓN WAN 2.2")
    torre_pil = descargar_torre_catedral_murcia()
    folder_dest = _obtener_folder_destino_estudios()

    filtro_epocas = None
    if solo_epoca.startswith("swap:"):
        pares = [x.strip() for x in solo_epoca.split(":", 1)[1].split(",") if x.strip()]
        if len(pares) != 2:
            raise RuntimeError("Formato inválido para swap. Usa: swap:1865_gas_pluma,1895_edison_maquina_antigua")
        intercambiar_estudios_en_sheet(pares[0], pares[1])
        filtro_epocas = set(pares)
    elif solo_epoca and solo_epoca != "poner_manos":
        filtro_epocas = {solo_epoca}

    with tempfile.TemporaryDirectory() as tmp_dir:
        for anio in ev.ANIOS_CATALOGO_EPOCAS:
            epoca = ev.obtener_perfil_epoca(anio)
            ep_id = epoca["id"]
            if filtro_epocas is not None and ep_id not in filtro_epocas:
                continue
            if solo_epoca == "poner_manos" and ep_id in ev.EPOCAS_BLINDADAS:
                continue

            if not solo_epoca and ep_id in ev.EPOCAS_BLINDADAS:
                print(f"\n   === [{ep_id}] BLINDADA (imagen fija intacta) -> bucle Wan 2.2 + preview ===")
                forzar = False
            else:
                forzar = (solo_epoca == ep_id)
                print(f"\n   === Procesando época: {epoca['nombre']} ({ep_id}) ===")

            room_rgb, room_depth, trabajo_box, screen_mask, quad_pts, anim_manos, atm_info, epoca_eff, wan_frames = construir_habitacion_realista_con_catedral(
                torre_pil, epoca, tmp_dir, folder_id_cache=folder_dest, forzar_esta=forzar
            )
            generar_preview_estudio_mp4(
                tmp_dir, epoca_eff, room_rgb, room_depth, trabajo_box, screen_mask, quad_pts, anim_manos, atm_info, folder_dest, wan_frames=wan_frames
            )

    print("\n-> Revisa la pestaña 'Estudios_Epocas' en tu Google Sheet:")
    print("   - Columna D (Video_Manos_Drive_Id): bucle real Wan 2.2")
    print("   - Columna J (Ver_Imagen): foto fija con manos POV")
    print("   - Columna L (Ver_Video): clip animado final de 5s")


def main():
    print("==================================================")
    print(f"  FÁBRICA DE REELS Y ESTUDIOS ({ACCION_REELS.upper()})")
    print("==================================================")
    asegurar_pestana_reels()

    if ACCION_REELS == "preparar_estudios":
        preparar_estudios_catalogo("")
        return

    if ACCION_REELS == "regenerar_epoca":
        if not SOLO_EPOCA:
            raise RuntimeError("Debes indicar 'solo_epoca' (ej: 1920_filamento_clasica o poner_manos o swap:1865_gas_pluma,1895_edison_maquina_antigua).")
        preparar_estudios_catalogo(SOLO_EPOCA)
        return

    res = sheets_svc.spreadsheets().values().get(
        spreadsheetId=SHEET_ID, range=f"'{PESTANA_REELS}'!A2:Q"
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
