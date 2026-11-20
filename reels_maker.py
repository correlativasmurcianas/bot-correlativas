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
import difflib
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
    import mediapipe as mp
except Exception:
    mp = None

try:
    from faster_whisper import WhisperModel
except Exception:
    WhisperModel = None

try:
    from gradio_client import Client as GradioClient, handle_file as gradio_handle_file
except Exception:
    GradioClient = None
    gradio_handle_file = None

try:
    from ddgs import DDGS
except Exception:
    try:
        from duckduckgo_search import DDGS
    except Exception:
        DDGS = None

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

CF_ACCOUNT_ID = _limpiar_cf_account(os.environ.get("CF_ACCOUNT_ID", "")) or "efd1615872b59df3c81add2512c09392"
CF_API_TOKEN = _limpiar_cf_token(os.environ.get("CF_API_TOKEN", ""))
POLLINATIONS_API_KEY = os.environ.get("POLLINATIONS_API_KEY", "").strip()
HF_TOKEN_RAW = os.environ.get("HF_TOKEN", "").strip()
HF_TOKENS = [t.strip() for t in HF_TOKEN_RAW.split(",") if t.strip()]
HF_TOKEN = HF_TOKENS[0] if HF_TOKENS else ""
FORZAR_REGENERAR_ESTUDIOS = os.environ.get("FORZAR_REGENERAR_ESTUDIOS", "").strip() == "1"
MAX_REELS_POR_EJECUCION = max(1, int(os.environ.get("MAX_REELS_POR_EJECUCION", "2") or "2"))

MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"]
MODELOS_GEMINI_TTS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
PESTANA_REELS = "Cola_Reels"
PESTANA_ESTUDIOS = "Estudios_Epocas"
VOZ_NARRACION_RESPALDO = "es-ES-AlvaroNeural"

WAN_I2V_SPACES = [
    "zerogpu-aoti/wan2-2-fp8da-aoti-faster",
    "r3gm/wan2-2-fp8da-aoti-preview",
    "dream2589632147/Dream-wan2-2-faster-Pro",
    "prithivMLmods/Wan2.2-Fast",
]

DOMINIOS_MARCA_AGUA = (
    "shutterstock", "alamy", "istockphoto", "gettyimages", "dreamstime",
    "123rf", "depositphotos", "vecteezy", "stock.adobe", "agefotostock",
    "vectorstock", "freepik", "canstockphoto", "bigstockphoto",
)

PAISES_AJENOS_WEB = (
    "peru", "rumbosdelperu", "cuzco", "cusco", "lima", "arequipa",
    "mexico", "colombia", "bogota", "medellin", "ecuador", "quito",
    "argentina", "buenosaires", "chile", "bolivia", "guatemala", "venezuela",
)

STOPWORDS_ES = {
    "de", "la", "el", "en", "los", "las", "del", "al", "un", "una", "unos",
    "unas", "por", "para", "con", "sin", "sobre", "san", "santa", "santo",
    "murcia", "semana", "iglesia", "paso", "foto", "imagen",
}

FONT_SERIF_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"
FONT_SERIF_ITALIC = "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf"
FONT_MONO = "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf"
FONT_FALLBACK = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"

DAV2_ONNX_URLS = [
    "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model_fp16.onnx",
    "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model_quantized.onnx",
]

MP_HAND_TASK_URL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task"

WIKIMEDIA_HEADERS = {
    "User-Agent": "CorrelativasMurcianasBot/1.0 (https://instagram.com/lascorrelativasmurcianas)"
}

WEB_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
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


def extraer_anio_documento(fecha_doc: str, cofradia: str = "", laminas_texto: list | None = None) -> int:
    fuentes = [fecha_doc or "", cofradia or ""]
    if laminas_texto:
        for l in laminas_texto[:4]:
            fuentes.append(f"{l.get('titulo', '')} {l.get('cuerpo', '')}")
    for txt in fuentes:
        m = re.search(r"\b(18\d{2}|19\d{2}|20[0-2]\d)\b", str(txt))
        if m:
            return int(m.group(1))
    if "siglo xix" in (fecha_doc or "").lower():
        return 1865
    return 1925


def obtener_perfil_epoca(anio: int) -> dict:
    if anio <= 1864:
        return {
            "id": "1800_vela_pluma",
            "nombre": f"Siglo XIX ({anio}) • Vela y Pluma",
            "modo_texto": "cuaderno",
            "sonido": "pluma",
            "tinte_luz": [1.10, 0.92, 0.72],
            "prompt_room": (
                f"Ultra-realistic 35mm photograph of an authentic {anio} 19th-century Murcian writer's study at dusk, slightly elevated 30-degree POV looking down at the desk. "
                "Upper half shows a dark study wall, a lit brass candlestick with flickering candle on the left, and an open rustic dark wooden window on the upper right looking onto bright pale-blue sky. "
                "Lower foreground shows a flat open cream parchment ledger centered on an antique oak desk and a glass inkwell. "
                "Fully visible inside the lower third foreground are two realistic adult male hands with five natural fingers each in 19th-century dark frock coat sleeves and cream linen cuffs, "
                "right hand holding a white feather quill pen writing near the lower-right of the parchment, left hand steadying the lower-left margin. Anatomically accurate 3D hands, no text."
            ),
            "prompt_i2v": (
                "Static locked camera. Only the adult right hand and fingers holding the feather quill pen write fluidly and continuously "
                "in natural cursive wrist strokes across the parchment paper, candle flame softly flickering. "
                "Desk, window, left hand, and camera remain completely still."
            ),
            "prompt_detect": "SOLO el área limpia superior e izquierda de la página blanca/crema del pliego abierto (sin incluir la mano ni la pluma)",
            "default_zona": [1010, 220, 1340, 700],
        }
    if anio <= 1894:
        return {
            "id": "1865_gas_pluma",
            "nombre": f"Finales s. XIX ({anio}) • Lámpara de Gas y Pluma",
            "modo_texto": "cuaderno",
            "sonido": "pluma",
            "tinte_luz": [1.08, 0.94, 0.76],
            "prompt_room": (
                f"Ultra-realistic 35mm photograph of an authentic {anio} late 19th-century Murcian study at sunset, slightly elevated 30-degree POV looking down at the desk. "
                "Upper half shows a dark wall, a glowing antique brass gas lamp on the left, and an open wooden window frame on the upper right looking onto bright pale-blue sky. "
                "Lower foreground shows a flat open leather-bound journal centered on a mahogany desk and a brass inkwell. "
                "Fully visible inside the lower third foreground are two realistic adult male hands with five natural fingers each in 1880s dark wool coat sleeves and starched white cuffs, "
                "right hand holding a vintage dip pen writing near the lower-right of the page, left hand resting on the lower-left edge. Anatomically accurate 3D hands, no text."
            ),
            "prompt_i2v": (
                "Static locked camera. Only the adult right hand and fingers holding the dip pen write fluidly and continuously in natural cursive strokes across the open journal page, "
                "gas lamp glow flickering softly. Desk and camera completely still."
            ),
            "prompt_detect": "SOLO el área limpia superior e izquierda de la página abierta del cuaderno (sin incluir la mano ni la pluma)",
            "default_zona": [1010, 220, 1340, 700],
        }
    if anio <= 1919:
        return {
            "id": "1895_edison_maquina_antigua",
            "nombre": f"Principios s. XX ({anio}) • Bombilla Edison y Máquina 1900",
            "modo_texto": "rodillo",
            "sonido": "maquina_antigua",
            "tinte_luz": [1.08, 0.94, 0.78],
            "prompt_room": (
                f"Ultra-realistic 35mm photograph of an authentic {anio} early 1900s Murcian newspaper desk at dusk, slightly elevated front POV so both the roller and the entire keyboard are fully visible. "
                "Upper half shows a dark room wall, a vintage brass lamp with exposed-filament Edison bulb on the left, and an open dark wooden window on the upper right looking onto bright pale-blue sky. "
                "Lower foreground shows an early 1900s heavy cast-iron antique mechanical typewriter centered on a walnut desk. "
                "Both realistic adult male hands with five natural fingers each in early-1900s dark suit sleeves and starched white cuffs are clearly visible inside the lower third resting on the round keys in typing position. Anatomically accurate 3D hands, no text."
            ),
            "prompt_i2v": (
                "Static locked camera. Both adult hands type realistically and continuously on the round typewriter keys, "
                "individual fingers pressing down and lifting naturally in alternating rhythm. Typewriter body, desk, and camera completely still."
            ),
            "prompt_detect": "el cilindro/rodillo negro horizontal superior de la máquina de escribir donde entra el papel (sin las perillas laterales)",
            "default_zona": [1230, 345, 1320, 735],
        }
    if anio <= 1959:
        return {
            "id": "1920_filamento_clasica",
            "nombre": f"Época Clásica ({anio}) • Lámpara Filamento y Máquina Clásica",
            "modo_texto": "rodillo",
            "sonido": "maquina_clasica",
            "tinte_luz": [1.07, 0.95, 0.79],
            "prompt_room": (
                f"Ultra-realistic 35mm photograph of an authentic {anio} 1930s-1950s Murcian writer's study at sunset, slightly elevated front POV so both the roller and the entire keyboard are fully visible. "
                "Upper half shows a dark study wall, a classic green-shaded brass banker's lamp on the left, and an open wooden window on the upper right looking onto bright pale-blue sky. "
                "Lower foreground shows a classic black-and-chrome Underwood mechanical typewriter centered on a walnut desk. "
                "Both realistic adult male hands with five natural fingers each in vintage wool jacket sleeves and cream shirt cuffs are clearly visible inside the lower third typing on the typewriter keys. Anatomically accurate 3D hands, no text."
            ),
            "prompt_i2v": (
                "Static locked camera. Both adult hands type realistically and continuously on the typewriter keys, "
                "individual fingers pressing different keys with natural human rhythm. Typewriter body, desk, and camera completely still."
            ),
            "prompt_detect": "el cilindro/rodillo negro horizontal superior de la máquina de escribir donde entra el papel (sin las perillas laterales)",
            "default_zona": [1230, 345, 1320, 735],
        }
    if anio <= 1984:
        return {
            "id": "1960_flexo_electrica",
            "nombre": f"Años 60-80 ({anio}) • Flexo Clásico y Máquina Eléctrica",
            "modo_texto": "rodillo",
            "sonido": "maquina_electrica",
            "tinte_luz": [1.04, 0.97, 0.86],
            "prompt_room": (
                f"Ultra-realistic 35mm photograph of a {anio} 1970s Spanish journalist's study at dusk, slightly elevated front POV so both the roller and the entire keyboard are fully visible. "
                "Upper half shows a study wall, a 1970s metal articulated desk lamp on the left, and an open window on the upper right looking onto bright pale-blue sky. "
                "Lower foreground shows a 1970s boxy electric typewriter centered on a wooden desk. "
                "Both realistic adult male hands with five natural fingers each in 1970s tailored jacket sleeves and dress shirt cuffs are clearly visible inside the lower third typing on the keyboard. Anatomically accurate 3D hands, no text."
            ),
            "prompt_i2v": (
                "Static locked camera. Both adult hands type realistically and continuously on the electric typewriter keyboard, "
                "individual fingers moving smoothly with natural human typing motion. Typewriter body and camera completely still."
            ),
            "prompt_detect": "el cilindro/rodillo horizontal superior de la máquina de escribir eléctrica donde sale el papel",
            "default_zona": [1230, 345, 1320, 735],
        }
    if anio <= 1996:
        return {
            "id": "1985_crt_retro",
            "nombre": f"Años 80-90 ({anio}) • Flexo Halógeno y PC CRT Antiguo",
            "modo_texto": "pantalla_crt",
            "sonido": "teclado_pc",
            "tinte_luz": [1.02, 0.99, 0.92],
            "prompt_room": (
                f"Ultra-realistic 35mm photograph of a {anio} early-1990s Murcian writer's study at dusk, slightly elevated front POV facing the monitor squarely so both the screen and entire keyboard are fully visible. "
                "Upper half shows a dimly lit room wall, a 1990s black halogen desk lamp on the left, and an open classic window on the upper right looking onto bright pale-blue sky. "
                "Lower foreground shows a vintage bulky beige 1990s CRT computer monitor centered squarely facing the camera with a flat solid pitch-black blank screen, and a chunky beige mechanical keyboard directly in front of the monitor. "
                "Both realistic adult male hands with five natural fingers each in 1990s rolled-up sweater sleeves are clearly visible inside the lower third typing on the keyboard without blocking the screen. Anatomically accurate 3D hands, no text on screen."
            ),
            "prompt_i2v": (
                "Static locked camera. Both adult hands type realistically and continuously on the beige mechanical keyboard, "
                "individual fingers pressing different keys naturally throughout the video. The CRT monitor, desk, and camera remain completely still."
            ),
            "prompt_detect": "SOLO el cristal oscuro interior de la pantalla del monitor CRT, excluyendo por completo el marco de plástico beige exterior",
            "default_zona": [975, 275, 1315, 805],
        }
    if anio <= 2004:
        return {
            "id": "1997_pc_nuevo",
            "nombre": f"Cambio de Siglo ({anio}) • Lámpara Moderna y PC Pantalla Plana",
            "modo_texto": "pantalla_lcd",
            "sonido": "teclado_pc",
            "tinte_luz": [1.01, 1.00, 0.96],
            "prompt_room": (
                f"Ultra-realistic 35mm photograph of a {anio} early-2000s Spanish study room at dusk, slightly elevated front POV facing the monitor squarely so both the screen and entire keyboard are fully visible. "
                "Upper half shows a room wall, a brushed-steel desk lamp on the left, and an open window on the upper right looking onto bright pale-blue sky. "
                "Lower foreground shows an early-2000s silver-grey flat LCD desktop monitor centered squarely facing the camera with a solid blank dark screen, and a black keyboard directly in front. "
                "Both realistic adult male hands with five natural fingers each in casual 2000s shirt sleeves are clearly visible inside the lower third typing on the keyboard without blocking the screen. Anatomically accurate 3D hands, no text."
            ),
            "prompt_i2v": (
                "Static locked camera. Both adult hands type realistically and continuously on the desktop keyboard, "
                "individual fingers pressing keys naturally throughout the clip. Monitor, desk, and camera completely still."
            ),
            "prompt_detect": "SOLO el panel interior de la pantalla del monitor plano, sin incluir el marco exterior",
            "default_zona": [975, 275, 1325, 805],
        }
    if anio <= 2013:
        return {
            "id": "2005_portatil_antiguo",
            "nombre": f"Años 2005-2013 ({anio}) • Portátil Antiguo Grueso",
            "modo_texto": "pantalla_lcd",
            "sonido": "teclado_portatil",
            "tinte_luz": [1.00, 1.00, 0.98],
            "prompt_room": (
                f"Ultra-realistic 35mm photograph of a {anio} late-2000s modern Spanish study at sunset, slightly elevated front POV facing the laptop squarely so both the screen and laptop keyboard are fully visible. "
                "Upper half shows a room wall, a sleek desk lamp on the left, and an open modern wooden window on the upper right looking onto bright pale-blue sky. "
                "Lower foreground shows a thick chunky late-2000s silver-and-black vintage laptop computer centered open on the desk facing squarely (solid blank dark screen). "
                "Both realistic adult male hands with five natural fingers each in casual sleeves and wristwatch are clearly visible inside the lower third typing on the laptop keyboard without blocking the screen. Anatomically accurate 3D hands, no text."
            ),
            "prompt_i2v": (
                "Static locked camera. Both adult hands type realistically and continuously on the laptop keyboard, "
                "individual fingers moving up and down pressing keys naturally throughout the clip. Laptop screen and camera completely still."
            ),
            "prompt_detect": "SOLO el área interior del cristal de la pantalla del portátil, excluyendo por completo el marco de plástico alrededor",
            "default_zona": [985, 285, 1315, 795],
        }
    return {
        "id": "2014_portatil_led",
        "nombre": f"Época Actual ({anio}) • Foco LED y Portátil Moderno",
        "modo_texto": "pantalla_lcd",
        "sonido": "teclado_portatil",
        "tinte_luz": [1.00, 1.00, 1.00],
        "prompt_room": (
            f"Ultra-realistic photograph of a contemporary {anio} Murcian study at sunset, slightly elevated front POV facing the laptop squarely so both the screen and laptop keyboard are fully visible. "
            "Upper half shows a room wall, a minimalist modern LED desk lamp on the left, and a large modern open window on the upper right looking onto bright pale-blue sky. "
            "Lower foreground shows an ultra-thin modern aluminum laptop centered open on a clean wooden desk facing squarely (solid blank dark screen). "
            "Both realistic adult male hands with five natural fingers each in contemporary casual sleeves and modern watch are clearly visible inside the lower third typing on the aluminum laptop keyboard without blocking the screen. Anatomically accurate 3D hands, no text."
        ),
        "prompt_i2v": (
            "Static locked camera. Both adult hands type realistically and continuously on the aluminum laptop keyboard, "
            "individual fingers moving naturally pressing keys throughout the clip. Laptop screen and camera completely still."
        ),
        "prompt_detect": "SOLO el rectángulo interior de la pantalla del portátil moderno, sin incluir el bisel ni la base del teclado",
        "default_zona": [985, 285, 1315, 795],
    }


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

    if PESTANA_ESTUDIOS not in existentes:
        sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": PESTANA_ESTUDIOS}}}]},
        ).execute()
        cab_est = [[
            "Epoca_Id", "Nombre", "Imagen_Drive_Id", "Video_Manos_Drive_Id",
            "Ventana_JSON", "Trabajo_JSON", "Y_Corte_Wan", "Modo_Texto", "Fecha_Creacion"
        ]]
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{PESTANA_ESTUDIOS}'!A1:I1",
            valueInputOption="USER_ENTERED",
            body={"values": cab_est},
        ).execute()


def leer_estudio_epoca_sheet(epoca_id: str) -> tuple[int, dict] | tuple[None, None]:
    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_ESTUDIOS}'!A2:I"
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
                    "modo_texto": r[7] if len(r) > 7 else "",
                }
    except Exception as e:
        print(f"   [Aviso leyendo {PESTANA_ESTUDIOS}] {e}")
    return None, None


def guardar_estudio_epoca_sheet(fila: int | None, epoca: dict, img_id: str, vid_id: str, ventana: list, trabajo: list, y_corte: int):
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    valores = [[
        epoca["id"], epoca["nombre"], img_id, vid_id,
        json.dumps(ventana), json.dumps(trabajo), str(y_corte),
        epoca["modo_texto"], ahora
    ]]
    try:
        if fila is not None:
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_ESTUDIOS}'!A{fila}:I{fila}",
                valueInputOption="USER_ENTERED",
                body={"values": valores},
            ).execute()
        else:
            sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_ESTUDIOS}'!A:I",
                valueInputOption="USER_ENTERED",
                body={"values": valores},
            ).execute()
    except Exception as e:
        print(f"   [Aviso guardando {PESTANA_ESTUDIOS}] {e}")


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


def subir_archivo_generico_a_drive(data_bytes: bytes, folder_id: str, filename: str, mime_type: str) -> dict:
    if not DRIVE_UPLOAD_URL:
        raise RuntimeError("Falta DRIVE_UPLOAD_URL en GitHub Secrets.")

    b64 = base64.b64encode(data_bytes).decode("utf-8")
    payload = {
        "folderId": folder_id,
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
        params={"buscarArchivo": filename, "folderId": folder_id},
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
                    r = requests.get(url, headers=WIKIMEDIA_HEADERS, timeout=25, allow_redirects=True)
                else:
                    r = cffi_requests.get(url, headers=WIKIMEDIA_HEADERS, impersonate="chrome", timeout=25)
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
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=18_000))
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
                timeout=18,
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
        f"- Nunca uses 'costaleros' ni 'capataz'; si el texto menciona portadores o responsables del paso, usa el término murciano del texto (estantes, cabo de andas/varas, mayordomo).\n"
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
    """Llamada REST directa con timeout estricto de socket (16s) y tope global de 26s para evitar cuelgues."""
    if not GEMINI_KEYS:
        return False, ""

    t_inicio = time.monotonic()
    prompt_tts = (
        "Narrador documental español de España (acento castellano europeo, barítono adulto, solemne, claro y pausado). "
        "Lee literalmente el siguiente texto sin añadir ni omitir palabras:\n\n" + texto
    )

    for idx_k, k in enumerate(GEMINI_KEYS):
        if (time.monotonic() - t_inicio) > 26.0:
            print("   [Aviso Gemini TTS] Tope de 26s alcanzado; cambiando rápido a respaldo Edge-TTS.")
            break
        for mod in MODELOS_GEMINI_TTS:
            if (time.monotonic() - t_inicio) > 26.0:
                break
            print(f"   -> Solicitando locución TTS ({mod}, clave #{idx_k + 1})...")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent"
            payload = {
                "contents": [{"role": "user", "parts": [{"text": prompt_tts}]}],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {
                        "voiceConfig": {
                            "prebuiltVoiceConfig": {"voiceName": "Charon"}
                        }
                    },
                },
            }
            try:
                r = requests.post(
                    url,
                    headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                    json=payload,
                    timeout=(5, 16),
                )
                if r.status_code == 200:
                    data_j = r.json()
                    for cand in (data_j.get("candidates") or []):
                        for part in ((cand.get("content") or {}).get("parts") or []):
                            b64_aud = ((part.get("inlineData") or {}).get("data") or "").strip()
                            if b64_aud:
                                audio_bytes = base64.b64decode(b64_aud)
                                if len(audio_bytes) > 8000:
                                    pw = _guardar_bytes_audio_a_mp3(audio_bytes, path_mp3)
                                    print(f"   -> Locución humana generada con {mod} en {time.monotonic() - t_inicio:.1f}s")
                                    return True, pw
                    print(f"   [Aviso Gemini TTS {mod}] Respuesta sin audio inline.")
                else:
                    print(f"   [Aviso Gemini TTS {mod} HTTP {r.status_code}] {r.text[:140]}")
                    if r.status_code in (400, 403, 429):
                        break
            except Exception as e:
                print(f"   [Aviso Gemini TTS {mod}] {str(e)[:120]}")
    return False, ""


def _extraer_timestamps_whisper(path_audio: str, texto_guia: str) -> list:
    if WhisperModel is None or not os.path.exists(path_audio):
        return []
    for m_name in ("base", "tiny"):
        try:
            t0 = time.monotonic()
            print(f"   -> Alineando subtítulos con Whisper ({m_name})...")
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
                print(f"   -> Timestamps Whisper ({m_name}) listos en {time.monotonic() - t0:.1f}s: {len(eventos)} palabras")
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
        wh_norm = [_norm_w(ev[2]) for ev in eventos_raw]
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
        print("   -> Respaldo TTS: usando Edge-TTS AlvaroNeural (rápido y con marcas exactas)...")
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
            "Style: Default,Liberation Serif,44,&H00F5F0E6,&H000000FF,&H00140E0C,&HBB140E0C,1,0,0,0,100,100,0,0,4,14,0,2,70,70,58,1\n\n"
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
# 4º MODO: CRÓNICA EN PAPIRO + ESTUDIO FIJO CACHEADO + MEDIAPIPE 21-PUNTOS 3D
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


def _parsear_json_vision(txt: str) -> dict | None:
    try:
        limpio = txt.replace("```json", "").replace("```", "").strip()
        p, u = limpio.find("{"), limpio.rfind("}")
        if p != -1 and u > p:
            return json.loads(limpio[p:u + 1])
    except Exception:
        pass
    return None


def _verificar_foto_web_escena(pil_img: Image.Image, query_foto: str, contexto: str) -> bool:
    if not GEMINI_KEYS and not GROQ_API_KEY:
        return False
    buf = io.BytesIO()
    pil_img.convert("RGB").resize((480, 480), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=80)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    prompt = (
        f"Inspecciona esta fotografía descargada de internet para ilustrar el tema en MURCIA (España): '{query_foto}' ({contexto[:160]}).\n"
        f"1) Escribe en 'que_ves' exactamente qué aparece en la imagen (máx 10 palabras).\n"
        f"2) Devuelve valido: true ÚNICAMENTE si es una fotografía real que encaja con '{query_foto}' en España/Murcia "
        f"(templo/iglesia española, escultura religiosa, paso de Semana Santa española, calle histórica o persona/escultor relacionado) "
        f"y NO tiene marcas de agua ni texto grande encima.\n"
        f"RECHAZA (valido: false) si parece arquitectura colonial/latinoamericana (Perú, México, etc.), animales, objetos sin relación, mapas, carteles o tienes dudas.\n"
        f"Responde SOLO JSON: {{\"que_ves\": \"...\", \"valido\": true/false}}"
    )

    for k in GEMINI_KEYS[:1]:
        for mod in ("gemini-3.8-flash", "gemini-3.5-flash-lite"):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent",
                    headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                    json={
                        "contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 120},
                    },
                    timeout=14,
                )
                if r.status_code == 200:
                    res = _parsear_json_vision(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                    if res is not None and "valido" in res:
                        ok = bool(res["valido"])
                        print(f"   [Filtro Web '{query_foto}'] vio='{res.get('que_ves', '')}' -> valido={ok}")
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
                    "max_tokens": 120,
                    "reasoning_effort": "none",
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    ]}],
                },
                timeout=14,
            )
            if r.status_code == 200:
                res = _parsear_json_vision(r.json()["choices"][0]["message"]["content"])
                if res is not None and "valido" in res:
                    ok = bool(res["valido"])
                    print(f"   [Filtro Web Groq '{query_foto}'] vio='{res.get('que_ves', '')}' -> valido={ok}")
                    return ok
        except Exception:
            pass

    return False


def _titulo_relevante(titulo: str, query: str) -> bool:
    t_low = re.sub(r"[^\wáéíóúüñ\s]", " ", (titulo or "").lower())
    if any(p in t_low for p in PAISES_AJENOS_WEB):
        return False
    palabras_q = [
        p for p in re.findall(r"[a-záéíóúüñ]{4,}", query.lower())
        if p not in STOPWORDS_ES
    ]
    if not palabras_q:
        return True
    coinciden = sum(1 for p in palabras_q if p in t_low)
    return coinciden >= 1


def _descargar_imagen_url_valida(urls: list[str]) -> Image.Image | None:
    for u in urls:
        if not u or not u.startswith("http"):
            continue
        u_low = u.lower()
        if any(dom in u_low for dom in DOMINIOS_MARCA_AGUA):
            continue
        if any(pais in u_low for pais in PAISES_AJENOS_WEB):
            continue
        if any(u_low.split("?")[0].endswith(ext) for ext in (".svg", ".gif", ".webp")):
            continue
        for fn in (
            lambda url: requests.get(url, headers=WEB_HEADERS, timeout=12, allow_redirects=True),
            lambda url: cffi_requests.get(url, headers=WEB_HEADERS, impersonate="chrome", timeout=12),
        ):
            try:
                r = fn(u)
                if r.status_code == 200 and len(r.content) > 14_000:
                    ct = (r.headers.get("content-type") or "").lower()
                    if "image" not in ct and "octet-stream" not in ct:
                        continue
                    im = Image.open(io.BytesIO(r.content)).convert("RGB")
                    if im.width >= 320 and im.height >= 240:
                        ratio = im.width / max(1, im.height)
                        if 0.45 <= ratio <= 2.3:
                            return im
                    break
            except Exception:
                continue
    return None


def buscar_foto_real_web_escena(query_foto: str, contexto: str, urls_usadas: set) -> Image.Image | None:
    q = (query_foto or "").strip()
    if not q:
        return None

    candidatos = []

    if DDGS is not None:
        queries_try = [q] if "murcia" in q.lower() else [f"{q} Murcia", q]
        for q_try in queries_try:
            for backend_opt in ("bing", "duckduckgo", "auto"):
                try:
                    ddgs = DDGS(timeout=12)
                    try:
                        res = list(ddgs.images(query=q_try, region="es-es", safesearch="moderate", max_results=10, backend=backend_opt))
                    except TypeError:
                        res = list(ddgs.images(q_try, region="es-es", max_results=10))
                    for item in res:
                        img_u = item.get("image") or ""
                        th_u = item.get("thumbnail") or ""
                        tit = item.get("title") or ""
                        if img_u and img_u not in urls_usadas and (_titulo_relevante(tit + " " + img_u, q_try)):
                            candidatos.append(([img_u, th_u], f"Web/{backend_opt}"))
                    if candidatos:
                        break
                except Exception:
                    continue
            if len(candidatos) >= 6:
                break

    try:
        r_wp = requests.get(
            "https://es.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": q,
                "gsrlimit": 5,
                "prop": "pageimages",
                "piprop": "original|thumbnail",
                "pithumbsize": 1024,
                "format": "json",
            },
            headers=WIKIMEDIA_HEADERS,
            timeout=12,
        )
        if r_wp.status_code == 200:
            pages = (r_wp.json().get("query") or {}).get("pages") or {}
            for _, p in pages.items():
                wp_title = p.get("title", "")
                if not _titulo_relevante(wp_title, q):
                    continue
                orig_u = (p.get("original") or {}).get("source") or ""
                th_u = (p.get("thumbnail") or {}).get("source") or ""
                u_best = th_u or orig_u
                if u_best and u_best not in urls_usadas:
                    candidatos.append(([u_best, orig_u], f"Wikipedia-ES:{wp_title}"))
    except Exception:
        pass

    try:
        r_cm = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrnamespace": 6,
                "gsrsearch": f"filetype:bitmap {q}",
                "gsrlimit": 6,
                "prop": "imageinfo",
                "iiprop": "url",
                "iiurlwidth": 1024,
                "format": "json",
            },
            headers=WIKIMEDIA_HEADERS,
            timeout=12,
        )
        if r_cm.status_code == 200:
            pages = (r_cm.json().get("query") or {}).get("pages") or {}
            for _, p in pages.items():
                cm_title = p.get("title", "")
                if not _titulo_relevante(cm_title, q):
                    continue
                ii = (p.get("imageinfo") or [{}])[0]
                u_c = ii.get("thumburl") or ii.get("url") or ""
                if u_c and u_c not in urls_usadas and ("cartagena" not in u_c.lower() or "cartagena" in contexto.lower()):
                    candidatos.append(([u_c], "Wikimedia"))
    except Exception:
        pass

    revisados = 0
    for url_pair, fuente in candidatos:
        main_u = url_pair[0]
        if main_u in urls_usadas:
            continue
        im = _descargar_imagen_url_valida(url_pair)
        if im is None:
            continue
        revisados += 1
        if _verificar_foto_web_escena(im, q, contexto):
            urls_usadas.add(main_u)
            print(f"   -> Foto real VERIFICADA ({fuente}) para '{q}': {main_u[:85]}")
            return im
        urls_usadas.add(main_u)
        if revisados >= 5:
            break

    return None


def buscar_referencias_reales_murcia(cofradia: str, texto_locucion: str) -> list:
    txt_norm = (cofradia + " " + texto_locucion).lower()
    candidatos_titulos = []

    for keywords, files in PASOS_EXACTOS_MURCIA:
        if any(kw in txt_norm for kw in keywords):
            candidatos_titulos.extend(files)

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
        f"1) Un paso, edificio o escena que NO corresponde al tema pedido (ni animales ni escenas ajenas).\n"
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

    prompt = (
        f"Eres el Director de Arte Historiador de 'Las Correlativas Murcianas' (@lascorrelativasmurcianas).\n"
        f"Cofradía/Tema: {cofradia} ({periodico}, {fecha_doc}).\n"
        f"Locución: {texto_locucion}\n"
        f"Hechos reales del documento:\n{resumen}\n\n"
        f"Genera JSON con EXACTAMENTE 3 escenas visuales concretas fieles a los hechos del documento.\n"
        f"Cada objeto en 'dibujos' tendrá:\n"
        f"- 'titulo_breve': titular solemne en español (máx 5 palabras).\n"
        f"- 'query_foto': consulta CORTA Y CONCRETA DE SUSTANTIVOS REALES EN ESPAÑOL (3-6 palabras) para buscar una FOTOGRAFÍA REAL "
        f"de ese lugar, iglesia, escultor o paso en Murcia (ej: 'Iglesia Santa Catalina Murcia fachada', "
        f"'Cristo de la Caridad Murcia procesión', 'Oración en el Huerto Caridad Murcia', 'Arturo Serra escultor Murcia', 'Catedral de Murcia interior'). "
        f"NUNCA pongas palabras abstractas ni frases genéricas; cada una de las 3 consultas debe buscar un elemento visual distinto del documento.\n"
        f"- 'usa_ref_cofrade': boolean (true si muestra el paso/cofradía, false si muestra iglesia/escultor/calle/prensa).\n"
        f"- 'prompt_en': prompt de respaldo en INGLÉS (50 palabras) para grabado sobre papiro #EDE1C8 tinta sepia y granate, sin texto.\n"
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
                "query_foto": f"{cofradia} Murcia Semana Santa",
                "usa_ref_cofrade": False,
                "prompt_en": "19th-century Spanish copperplate ink engraving and sepia-maroon wash isolated on aged cream papyrus #EDE1C8, antique cast-iron printing press, brass inkwell and historic parchment sheets, fine crosshatching, generous margins, no text"
            },
            {
                "titulo_breve": f"{cofradia[:28]}",
                "query_foto": f"Paso {cofradia} Murcia",
                "usa_ref_cofrade": True,
                "prompt_en": f"19th-century Spanish copperplate ink engraving with sepia and deep maroon #6E2625 wash on aged cream papyrus #EDE1C8 background, {cofradia} Murcia procession, no text"
            },
            {
                "titulo_breve": f"Tradición de {fecha_doc or 'Murcia'}",
                "query_foto": "Semana Santa Murcia procesión estantes",
                "usa_ref_cofrade": True,
                "prompt_en": "19th-century Spanish copperplate ink engraving with sepia and deep maroon #6E2625 wash on aged cream papyrus #EDE1C8 background, authentic Murcian estantes short tunics and wooden poles, no text"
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
        seed_val = random.randint(1, 2_147_483_647)
        for cf_mod in ("@cf/black-forest-labs/flux-2-klein-9b", "@cf/black-forest-labs/flux-2-klein-4b"):
            try:
                url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{cf_mod}"
                r = requests.post(
                    url,
                    headers={"Authorization": f"Bearer {CF_API_TOKEN}"},
                    files={"input_image_0": ("ref.png", png_bytes, "image/png")},
                    data={
                        "prompt": prompt_en[:1200],
                        "width": str(width),
                        "height": str(height),
                        "seed": str(seed_val),
                        "guidance": "4.5",
                    },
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


def generar_imagen_ia_gratis(prompt_en: str, width: int = 860, height: int = 860, seed: int | None = None) -> Image.Image | None:
    seed_val = seed if seed is not None else random.randint(1, 2_147_483_647)
    if CF_ACCOUNT_ID and CF_API_TOKEN:
        for cf_mod in ("@cf/black-forest-labs/flux-2-klein-9b", "@cf/black-forest-labs/flux-2-klein-4b"):
            try:
                url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{cf_mod}"
                r = requests.post(
                    url,
                    headers={"Authorization": f"Bearer {CF_API_TOKEN}"},
                    files={
                        "prompt": (None, prompt_en[:1400]),
                        "width": (None, str(width)),
                        "height": (None, str(height)),
                        "seed": (None, str(seed_val)),
                        "guidance": (None, "4.5"),
                    },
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
            url = f"https://gen.pollinations.ai/image/{q}?model=flux&width={width}&height={height}&seed={seed_val}&nologo=true"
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


def _reparar_manos_en_estudio(cand_pil: Image.Image, epoca: dict) -> Image.Image | None:
    if epoca["modo_texto"] == "cuaderno":
        accion = (
            "two realistic 3D adult male hands with five natural fingers each in 19th-century dark sleeves and cream linen cuffs "
            "fully visible inside the lower third, right hand holding the feather quill/dip pen touching the lower-right of the open parchment, "
            "left hand resting gently on the lower-left edge of the desk"
        )
    elif epoca["modo_texto"] == "rodillo":
        accion = (
            "two realistic 3D adult male hands with five natural fingers each in period sleeves and cuffs "
            "fully visible inside the lower third, fingers resting curved naturally on the typewriter keys ready to type"
        )
    else:
        accion = (
            "two realistic 3D adult male hands with five natural fingers each in period sleeves "
            "fully visible inside the lower third, fingers resting naturally on the keyboard keys without covering the monitor screen"
        )

    prompt_edit = (
        f"Keep the exact room, window, lamp, desk, and device from image 0 unchanged. "
        f"In the lower third foreground, clearly render {accion}. "
        f"Photorealistic 35mm lighting matching the room, anatomically accurate human hands, no text."
    )
    return generar_imagen_img2img_ref({"pil": cand_pil}, prompt_edit, width=576, height=1024)


def convertir_a_grabado_pergamino(pil_img: Image.Image, size: tuple[int, int] = (600, 600), base_rgb: tuple[int, int, int] = (237, 225, 200)) -> Image.Image:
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


def preparar_trazos_dibujo(pil_img: Image.Image, out_w: int = 600, out_h: int = 600, base_bg: tuple[int, int, int] = (237, 225, 200)):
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


def preparar_emblema_pergamino(pil_img: Image.Image, box_size: int = 180):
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


def _verificar_estudio_con_manos(room_pil: Image.Image, epoca: dict) -> bool:
    if not GEMINI_KEYS and not GROQ_API_KEY:
        return True

    buf = io.BytesIO()
    room_pil.convert("RGB").resize((432, 768), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=80)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

    modo = epoca["modo_texto"]
    if modo == "cuaderno":
        req_txt = "1) un pliego/cuaderno de papel claro abierto sobre la mesa Y 2) manos humanas reales (al menos la derecha sujetando una pluma sobre el papel)"
    elif modo == "rodillo":
        req_txt = "1) una máquina de escribir antigua con rodillo y teclas Y 2) dos manos humanas reales sobre el teclado"
    else:
        req_txt = "1) la pantalla rectangular del ordenador/portátil vista de frente Y 2) un teclado con dos manos humanas reales tecleando en la parte inferior"

    prompt = (
        f"Inspecciona la mitad inferior de esta fotografía.\n"
        f"¿Cumple TODAS estas condiciones?: A) Se ven claramente {req_txt}; "
        f"B) Las manos tienen anatomía humana normal (sin muñones ni dedos fusionados o deformes) y están enteras dentro del tercio inferior; "
        f"C) NO tapan el área de lectura de la pantalla o el texto superior.\n"
        f"Si falta alguna mano, están cortadas o deformadas, o la pantalla está muy inclinada, devuelve ok: false.\n"
        f"Responde SOLO JSON: {{\"ok\": true/false, \"motivo\": \"breve\"}}"
    )

    for k in GEMINI_KEYS[:1]:
        for mod in ("gemini-3.8-flash", "gemini-3.5-flash-lite"):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent",
                    headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                    json={
                        "contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 90},
                    },
                    timeout=12,
                )
                if r.status_code == 200:
                    res = _parsear_json_vision(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                    if res is not None and "ok" in res:
                        ok = bool(res["ok"])
                        if not ok:
                            print(f"   [Reintentando estudio: faltan manos o encuadre] {res.get('motivo', '')}")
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
                    "max_tokens": 90,
                    "reasoning_effort": "none",
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    ]}],
                },
                timeout=12,
            )
            if r.status_code == 200:
                res = _parsear_json_vision(r.json()["choices"][0]["message"]["content"])
                if res is not None and "ok" in res:
                    ok = bool(res["ok"])
                    if not ok:
                        print(f"   [Reintentando estudio Groq: faltan manos] {res.get('motivo', '')}")
                    return ok
        except Exception:
            pass

    return True


def _crear_mascara_cristal_desde_caja(room_u8: np.ndarray, trabajo_box: list, modo_texto: str) -> np.ndarray | None:
    if modo_texto not in ("pantalla_crt", "pantalla_lcd"):
        return None
    H, W = room_u8.shape[:2]
    ty1, tx1, ty2, tx2 = trabajo_box
    rad = 14 if modo_texto == "pantalla_crt" else 6
    pil_m = Image.new("L", (W, H), 0)
    dm = ImageDraw.Draw(pil_m)
    dm.rounded_rectangle([(max(0, tx1 - 6), max(914, ty1 - 4)), (min(W, tx2 + 6), min(H, ty2 + 4))], radius=rad, fill=255)
    return cv2.GaussianBlur(np.array(pil_m), (5, 5), 0).astype(np.float32) / 255.0


def _refinar_caja_y_mascara_pantalla(room_u8: np.ndarray, box_yxyx: list, modo_texto: str) -> tuple[list, np.ndarray | None]:
    H, W = room_u8.shape[:2]
    y1, x1, y2, x2 = box_yxyx
    y1 = max(890, min(y1, 1450))
    y2 = max(y1 + 80, min(y2, 1600))
    x1 = max(110, min(x1, 760))
    x2 = max(x1 + 120, min(x2, 970))

    gray = cv2.cvtColor(room_u8, cv2.COLOR_RGB2GRAY).astype(np.float32)
    bh, bw = y2 - y1, x2 - x1
    cx = (x1 + x2) // 2
    cy = (y1 + y2) // 2

    c_patch = gray[max(0, cy - int(bh * 0.12)):min(H, cy + int(bh * 0.12)),
                   max(0, cx - int(bw * 0.12)):min(W, cx + int(bw * 0.12))]
    center_med = float(np.median(c_patch))

    lim_l = max(80, x1 - int(bw * 0.12))
    lim_r = min(W - 80, x2 + int(bw * 0.12))
    lim_u = max(890, y1 - int(bh * 0.12))
    lim_d = min(1580, y2 + int(bh * 0.12))

    by1, by2 = max(0, cy - int(bh * 0.18)), min(H, cy + int(bh * 0.18))
    bx1, bx2 = max(0, cx - int(bw * 0.18)), min(W, cx + int(bw * 0.18))
    umbral = 26.0 if modo_texto in ("pantalla_crt", "pantalla_lcd") else 30.0

    gx1 = lim_l
    for x in range(cx, lim_l, -2):
        val = float(np.median(gray[by1:by2, max(0, x - 2):x + 1]))
        if abs(val - center_med) > umbral:
            gx1 = x + 4
            break

    gx2 = lim_r
    for x in range(cx, lim_r, 2):
        val = float(np.median(gray[by1:by2, x:min(W, x + 3)]))
        if abs(val - center_med) > umbral:
            gx2 = x - 4
            break

    gy1 = lim_u
    for y in range(cy, lim_u, -2):
        val = float(np.median(gray[max(0, y - 2):y + 1, bx1:bx2]))
        if abs(val - center_med) > umbral:
            gy1 = y + 4
            break

    gy2 = lim_d
    for y in range(cy, lim_d, 2):
        val = float(np.median(gray[y:min(H, y + 3), bx1:bx2]))
        if abs(val - center_med) > umbral:
            gy2 = y - 4
            break

    if (gx2 - gx1) < 150:
        gx1, gx2 = x1 + 12, x2 - 12
    if (gy2 - gy1) < 95:
        gy1, gy2 = y1 + 10, y2 - 10

    sx1 = max(100, gx1 + 14)
    sx2 = min(980, gx2 - 14)
    sy1 = max(926, gy1 + 12)
    sy2 = min(1560, gy2 - 12)
    if (sx2 - sx1) < 130 or (sy2 - sy1) < 75:
        caja_out = [max(926, y1 + 12), x1 + 14, min(1560, y2 - 12), x2 - 14]
        return caja_out, _crear_mascara_cristal_desde_caja(room_u8, caja_out, modo_texto)

    caja_out = [sy1, sx1, sy2, sx2]
    return caja_out, _crear_mascara_cristal_desde_caja(room_u8, caja_out, modo_texto)


def _detectar_zonas_estudio_epoca(room_pil: Image.Image, epoca: dict) -> tuple[dict, np.ndarray | None]:
    default = {
        "ventana": [30, 500, 560, 1070],
        "trabajo": list(epoca["default_zona"]),
    }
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
    for k in GEMINI_KEYS[:1]:
        for mod in ("gemini-3.8-flash", "gemini-3.5-flash-lite"):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent",
                    headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                    json={
                        "contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 150},
                    },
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

    if res is None and GROQ_API_KEY:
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
                timeout=15,
            )
            if r.status_code == 200:
                res = _parsear_json_vision(r.json()["choices"][0]["message"]["content"])
        except Exception:
            pass

    out = dict(default)
    if res:
        for clave in ("ventana", "trabajo"):
            box = res.get(clave)
            if isinstance(box, list) and len(box) == 4:
                y1, x1, y2, x2 = [int(v) for v in box]
                if 0 <= y1 < y2 <= 1000 and 0 <= x1 < x2 <= 1000:
                    out[clave] = [
                        int(y1 * 1.920), int(x1 * 1.080),
                        int(y2 * 1.920), int(x2 * 1.080),
                    ]

    screen_mask = None
    if epoca["modo_texto"] in ("pantalla_crt", "pantalla_lcd", "cuaderno"):
        room_np = np.array(room_pil.convert("RGB"))
        out["trabajo"], screen_mask = _refinar_caja_y_mascara_pantalla(room_np, out["trabajo"], epoca["modo_texto"])

    print(f"   -> Zonas estudio ajustadas: ventana={out['ventana']} | trabajo={out['trabajo']} | mask={'SI' if screen_mask is not None else 'NO'}")
    return out, screen_mask


def _extraer_video_de_respuesta_gradio(res, tmp_dir: str) -> str:
    if isinstance(res, str):
        if os.path.exists(res):
            return res
        if res.startswith("http"):
            try:
                r = requests.get(res, timeout=30)
                if r.status_code == 200 and len(r.content) > 10_000:
                    p_dl = os.path.join(tmp_dir, f"wan_dl_{int(time.time() * 1000)}.mp4")
                    with open(p_dl, "wb") as f:
                        f.write(r.content)
                    return p_dl
            except Exception:
                pass
        return ""
    if isinstance(res, dict):
        for k in ("video", "path", "url"):
            if k in res and res[k] is not None:
                p = _extraer_video_de_respuesta_gradio(res[k], tmp_dir)
                if p:
                    return p
    if isinstance(res, (tuple, list)):
        for item in res:
            p = _extraer_video_de_respuesta_gradio(item, tmp_dir)
            if p:
                return p
    return ""


def _decodificar_frames_video(vid_path: str, cw: int, ch: int, crop_ref: np.ndarray, target_fps: float = 30.0) -> list | None:
    cap = cv2.VideoCapture(vid_path)
    src_fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
    if src_fps < 8.0 or src_fps > 60.0:
        src_fps = 16.0

    raw_frames = []
    while True:
        ok, bgr = cap.read()
        if not ok:
            break
        rgb_f = cv2.cvtColor(cv2.resize(bgr, (cw, ch), interpolation=cv2.INTER_CUBIC), cv2.COLOR_BGR2RGB)
        raw_frames.append(rgb_f)
    cap.release()

    if len(raw_frames) < 10:
        return None

    ref_top = crop_ref[:24, :, :].astype(np.float32)
    ref_mean = ref_top.mean(axis=(0, 1))
    aligned = []
    for rf in raw_frames:
        cur_mean = rf[:24, :, :].astype(np.float32).mean(axis=(0, 1)) + 1e-4
        gain = np.clip(ref_mean / cur_mean, 0.88, 1.14)
        aligned.append(np.clip(rf.astype(np.float32) * gain, 0, 255).astype(np.uint8))

    ov = min(8, len(aligned) // 4)
    if ov >= 3:
        head = aligned[:ov]
        tail = aligned[-ov:]
        body = aligned[ov:-ov]
        seam = []
        for k in range(ov):
            w = 0.5 - 0.5 * math.cos(math.pi * (k + 1) / (ov + 1))
            f_blend = np.clip(tail[k].astype(np.float32) * (1.0 - w) + head[k].astype(np.float32) * w, 0, 255).astype(np.uint8)
            seam.append(f_blend)
        loop_raw = body + seam
    else:
        loop_raw = aligned

    n_src = len(loop_raw)
    if n_src >= 8 and src_fps < (target_fps - 2.0):
        src_dur = n_src / src_fps
        n_out = max(n_src, int(round(src_dur * target_fps)))
        interp_frames = []
        for k in range(n_out):
            pos = (k / n_out) * n_src
            i0 = int(math.floor(pos)) % n_src
            i1 = (i0 + 1) % n_src
            frac = pos - math.floor(pos)
            if frac < 0.02:
                interp_frames.append(loop_raw[i0])
            elif frac > 0.98:
                interp_frames.append(loop_raw[i1])
            else:
                bl = np.clip(
                    loop_raw[i0].astype(np.float32) * (1.0 - frac) + loop_raw[i1].astype(np.float32) * frac,
                    0, 255
                ).astype(np.uint8)
                interp_frames.append(bl)
        return interp_frames

    return loop_raw


def _generar_bucle_manos_wan22(room_u8: np.ndarray, epoca: dict, tmp_dir: str, y_corte: int = 1140) -> tuple[list | None, str]:
    """Intenta Wan 2.2 si hay cuota ZeroGPU; si no, retorna en segundos al motor MediaPipe/OpenCV 3D."""
    if GradioClient is None or gradio_handle_file is None:
        return None, ""

    crop = room_u8[y_corte:1920, 0:1080]
    ch, cw = crop.shape[:2]
    wan_w = 576
    wan_h = max(256, (int(round(wan_w * (ch / max(1, cw)))) // 16) * 16)
    crop_path = os.path.join(tmp_dir, "wan_desk_input.png")
    Image.fromarray(crop).resize((wan_w, wan_h), Image.Resampling.LANCZOS).save(crop_path)

    with open(crop_path, "rb") as f_b:
        img_b64_uri = "data:image/png;base64," + base64.b64encode(f_b.read()).decode("utf-8")

    tokens_try = HF_TOKENS if HF_TOKENS else [None]
    for tok in tokens_try:
        cuota_agotada = False
        for space_id in WAN_I2V_SPACES:
            try:
                print(f"   -> Intentando manos 3D Wan 2.2 ({space_id}, y={y_corte}..1920)...")
                try:
                    client = GradioClient(space_id, token=tok, verbose=False)
                except TypeError:
                    client = GradioClient(space_id, hf_token=tok, verbose=False)

                api_info = client.view_api(return_format="dict")
                endpoints = api_info.get("named_endpoints") or {}
                candidatos_ep = []
                for ep_name, ep_data in endpoints.items():
                    plist = ep_data.get("parameters") or []
                    names = [str(p.get("parameter_name", "")).lower() for p in plist]
                    if any("image" in n for n in names) and any("prompt" in n for n in names):
                        prio = 0 if any(k in ep_name.lower() for k in ("generate", "predict", "infer", "run")) else 1
                        candidatos_ep.append((prio, ep_name, plist))
                if not candidatos_ep:
                    continue
                candidatos_ep.sort(key=lambda x: x[0])
                _, chosen_ep, chosen_params = candidatos_ep[0]

                kwargs = {}
                for p in chosen_params:
                    pname = p.get("parameter_name")
                    p_low = str(pname).lower()
                    if "b64" in p_low:
                        kwargs[pname] = img_b64_uri
                    elif "image" in p_low and "negative" not in p_low:
                        kwargs[pname] = gradio_handle_file(crop_path)
                    elif "negative" in p_low:
                        kwargs[pname] = "frozen hands, static fingers, camera pan, zoom, shake, extra fingers, deformed hands, text overlay, blur"
                    elif "prompt" in p_low:
                        kwargs[pname] = epoca["prompt_i2v"]
                    elif "duration" in p_low:
                        kwargs[pname] = 2.0
                    elif "frame_multiplier" in p_low:
                        kwargs[pname] = "32"
                    elif "fps" in p_low or "fluid" in p_low:
                        kwargs[pname] = 24
                    elif "step" in p_low:
                        kwargs[pname] = 4
                    elif "guidance" in p_low:
                        kwargs[pname] = 1.0
                    elif "width" in p_low:
                        kwargs[pname] = wan_w
                    elif "height" in p_low:
                        kwargs[pname] = wan_h
                    elif "random" in p_low:
                        kwargs[pname] = True
                    elif "seed" in p_low:
                        kwargs[pname] = random.randint(1, 999999)
                    elif p.get("parameter_has_default"):
                        kwargs[pname] = p.get("parameter_default")

                job = client.submit(api_name=chosen_ep, **kwargs)
                res = job.result(timeout=180)
                vid_path = _extraer_video_de_respuesta_gradio(res, tmp_dir)
                if not vid_path:
                    continue

                loop_frames = _decodificar_frames_video(vid_path, cw, ch, crop)
                if loop_frames:
                    print(f"   -> ¡Manos 3D animadas con Wan 2.2 ({len(loop_frames)}f a 30fps en bucle)!")
                    return loop_frames, vid_path
            except Exception as e:
                msg_e = str(e)
                print(f"   [Aviso Wan 2.2 {space_id}] {msg_e[:150]}")
                if "ZeroGPU quota" in msg_e or "exceeded your free" in msg_e:
                    cuota_agotada = True
                    break
        if cuota_agotada:
            continue

    return None, ""


def _detectar_mediapipe_manos(room_u8: np.ndarray, y_ini: int = 960) -> list:
    """Detecta los 21 puntos óseos reales de cada mano usando MediaPipe (Tasks >=0.10.30 o Solutions <=0.10.21)."""
    if mp is None:
        return []
    crop = np.ascontiguousarray(room_u8[y_ini:1920, 0:1080])
    ch, cw = crop.shape[:2]
    detectadas = []

    try:
        if hasattr(mp, "tasks") and hasattr(mp.tasks, "vision") and hasattr(mp.tasks.vision, "HandLandmarker"):
            task_path = os.path.join(tempfile.gettempdir(), "hand_landmarker.task")
            if not os.path.exists(task_path) or os.path.getsize(task_path) < 100_000:
                print("   -> Descargando modelo MediaPipe HandLandmarker (7.5 MB)...")
                r = requests.get(MP_HAND_TASK_URL, timeout=25)
                if r.status_code == 200 and len(r.content) > 100_000:
                    with open(task_path, "wb") as ft:
                        ft.write(r.content)
            if os.path.exists(task_path) and os.path.getsize(task_path) > 100_000:
                BaseOptions = mp.tasks.BaseOptions
                HandLandmarker = mp.tasks.vision.HandLandmarker
                HandLandmarkerOptions = mp.tasks.vision.HandLandmarkerOptions
                VisionRunningMode = mp.tasks.vision.RunningMode
                opts = HandLandmarkerOptions(
                    base_options=BaseOptions(model_asset_path=task_path),
                    running_mode=VisionRunningMode.IMAGE,
                    num_hands=2,
                    min_hand_detection_confidence=0.25,
                )
                with HandLandmarker.create_from_options(opts) as landmarker:
                    mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=crop)
                    res = landmarker.detect(mp_img)
                    for lms in (res.hand_landmarks or []):
                        pts = [(float(lm.x) * cw, float(lm.y) * ch + y_ini) for lm in lms]
                        if len(pts) >= 21:
                            detectadas.append(pts)
        elif hasattr(mp, "solutions") and hasattr(mp.solutions, "hands"):
            with mp.solutions.hands.Hands(static_image_mode=True, max_num_hands=2, min_detection_confidence=0.25) as hands:
                res = hands.process(crop)
                for h_lms in (res.multi_hand_landmarks or []):
                    pts = [(float(lm.x) * cw, float(lm.y) * ch + y_ini) for lm in h_lms.landmark]
                    if len(pts) >= 21:
                        detectadas.append(pts)
    except Exception as e:
        print(f"   [Aviso MediaPipe HandLandmarker] {e}")

    if detectadas:
        print(f"   -> MediaPipe detectó {len(detectadas)} mano(s) con 21 puntos óseos reales.")
    return detectadas


def detectar_cajas_manos(room_u8: np.ndarray, epoca: dict) -> dict:
    if epoca["modo_texto"] == "cuaderno":
        default = {"mano_izq": [1340, 150, 1850, 430], "mano_der": [1230, 500, 1850, 910]}
    else:
        default = {"mano_izq": [1400, 160, 1880, 510], "mano_der": [1400, 570, 1880, 920]}

    if not GEMINI_KEYS and not GROQ_API_KEY:
        return default

    buf = io.BytesIO()
    Image.fromarray(room_u8).resize((432, 768), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=80)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    prompt = (
        "Detecta en la mitad inferior las cajas ajustadas normalizadas 0..1000 [ymin, xmin, ymax, xmax] de:\n"
        "- 'mano_izq': dedos, nudillos y palma izquierdos (sin codo ni antebrazo lejano).\n"
        "- 'mano_der': dedos, nudillos y palma derechos (si sujeta pluma, incluye la punta de la pluma).\n"
        "Responde SOLO JSON: {\"mano_izq\": [y1,x1,y2,x2], \"mano_der\": [y1,x1,y2,x2]}"
    )

    res = None
    for k in GEMINI_KEYS[:1]:
        for mod in ("gemini-3.8-flash", "gemini-3.5-flash-lite"):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent",
                    headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                    json={
                        "contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 120},
                    },
                    timeout=12,
                )
                if r.status_code == 200:
                    res = _parsear_json_vision(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                    if res:
                        break
            except Exception:
                pass
        if res:
            break

    if res is None and GROQ_API_KEY:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={
                    "model": "qwen/qwen3.8-27b",
                    "temperature": 0.0,
                    "max_tokens": 120,
                    "reasoning_effort": "none",
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    ]}],
                },
                timeout=12,
            )
            if r.status_code == 200:
                res = _parsear_json_vision(r.json()["choices"][0]["message"]["content"])
        except Exception:
            pass

    if res:
        for k_m in ("mano_izq", "mano_der"):
            box = res.get(k_m)
            if isinstance(box, list) and len(box) == 4:
                y1, x1, y2, x2 = [int(v) for v in box]
                if 450 <= y1 < y2 <= 1000 and 0 <= x1 < x2 <= 1000:
                    default[k_m] = [int(y1 * 1.92), int(x1 * 1.08), int(y2 * 1.92), int(x2 * 1.08)]
    return default


class AnimadorManos3D:
    """
    Precalcula los campos óseos reales de cada dedo (vía MediaPipe 21-puntos o cajas Vision)
    UNA SOLA VEZ antes del bucle de vídeo, logrando articulación anatómica real en <2ms/frame.
    """
    def __init__(self, room_u8: np.ndarray, epoca: dict):
        self.modo = epoca["modo_texto"]
        self.manos = {}

        lms_list = _detectar_mediapipe_manos(room_u8, y_ini=960)
        cajas_vis = detectar_cajas_manos(room_u8, epoca)

        mp_izq, mp_der = None, None
        if len(lms_list) >= 2:
            lms_sorted = sorted(lms_list, key=lambda pts: float(np.mean([p[0] for p in pts])))
            mp_izq, mp_der = lms_sorted[0], lms_sorted[-1]
        elif len(lms_list) == 1:
            cx = float(np.mean([p[0] for p in lms_list[0]]))
            if cx < 540.0:
                mp_izq = lms_list[0]
            else:
                mp_der = lms_list[0]

        self._preparar_mano("izq", mp_izq, cajas_vis["mano_izq"])
        self._preparar_mano("der", mp_der, cajas_vis["mano_der"])

    def _preparar_mano(self, nombre: str, pts_21: list | None, box_fallback: list):
        if pts_21 is not None:
            xs_p = [p[0] for p in pts_21]
            ys_p = [p[1] for p in pts_21]
            x1 = max(0, int(min(xs_p)) - 42)
            y1 = max(980, int(min(ys_p)) - 48)
            x2 = min(1080, int(max(xs_p)) + 42)
            y2 = min(1920, int(max(ys_p)) + 52)
        else:
            y1, x1, y2, x2 = max(980, box_fallback[0]), max(0, box_fallback[1]), min(1920, box_fallback[2]), min(1080, box_fallback[3])

        h, w = y2 - y1, x2 - x1
        if h < 65 or w < 65:
            return

        gx, gy = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
        anchor_bot = np.clip((h - gy) / (h * 0.24), 0.0, 1.0).astype(np.float32)

        if pts_21 is not None:
            # Pares reales (nudillo MCP, punta TIP) para Índice(5-8), Corazón(9-12), Anular(13-16), Meñique(17-20)
            pares_dedos = [(5, 8), (9, 12), (13, 16), (17, 20)]
            if nombre == "der":
                pares_dedos = list(reversed(pares_dedos))
            px = float(np.mean([pts_21[i][0] for i in (0, 5, 9, 13, 17)])) - x1
            py = float(np.mean([pts_21[i][1] for i in (0, 5, 9, 13, 17)])) - y1
            pen_x = float((pts_21[4][0] + pts_21[8][0]) * 0.5) - x1
            pen_y = float((pts_21[4][1] + pts_21[8][1]) * 0.5) - y1
        else:
            pares_dedos = None
            px, py = w * 0.5, h * 0.56
            pen_x, pen_y = w * 0.36, h * 0.36

        w_palma = (
            np.exp(-((gx - px) / (w * 0.42)) ** 2)
            * np.exp(-((gy - py) / (h * 0.36)) ** 2)
            * anchor_bot
        ).astype(np.float32)

        dedos_campos = []
        finger_rad = max(14.0, w * 0.115)
        for i_f in range(4):
            if pts_21 is not None:
                k_idx, t_idx = pares_dedos[i_f]
                kx, ky = pts_21[k_idx][0] - x1, pts_21[k_idx][1] - y1
                tx, ty = pts_21[t_idx][0] - x1, pts_21[t_idx][1] - y1
            else:
                fx = (0.20, 0.40, 0.60, 0.80)[i_f] * w
                kx, ky = fx, h * 0.44
                tx, ty = fx, h * 0.18

            vx, vy = tx - kx, ty - ky
            l2 = max(16.0, vx * vx + vy * vy)
            proj = np.clip(((gx - kx) * vx + (gy - ky) * vy) / l2, 0.0, 1.05)
            dist2 = (gx - (kx + proj * vx)) ** 2 + (gy - (ky + proj * vy)) ** 2
            wf = (
                np.exp(-dist2 / (2.0 * finger_rad * finger_rad))
                * np.clip(proj * 2.0, 0.0, 1.0)
                * anchor_bot
            ).astype(np.float32)
            sh = (
                np.exp(-((gx - tx) ** 2 + (gy - (ty + 5.0)) ** 2) / (2.0 * (finger_rad * 0.72) ** 2))
            ).astype(np.float32)
            length = math.sqrt(l2)
            ux, uy = vx / max(1.0, length), vy / max(1.0, length)
            dedos_campos.append((wf, sh, ux, uy))

        w_punta = (
            np.exp(-((gx - pen_x) / (w * 0.34)) ** 2)
            * np.exp(-((gy - pen_y) / (h * 0.32)) ** 2)
            * anchor_bot
        ).astype(np.float32)
        w_pluma_top = (
            np.exp(-((gx - min(w * 0.85, pen_x + w * 0.24)) / (w * 0.25)) ** 2)
            * np.exp(-((gy - max(h * 0.10, pen_y - h * 0.20)) / (h * 0.18)) ** 2)
            * anchor_bot
        ).astype(np.float32)

        self.manos[nombre] = {
            "box": (y1, x1, y2, x2),
            "gx": gx,
            "gy": gy,
            "w_palma": w_palma,
            "dedos": dedos_campos,
            "w_punta": w_punta,
            "w_pluma_top": w_pluma_top,
        }

    def aplicar(self, frame_src: np.ndarray, t_sec: float, pulsos: list):
        ultimo_t = -1.0
        ultimo_key = 0
        prev_t = -1.0
        prev_key = 1
        prox_t = 9999.0
        prox_key = 0
        for pt, k_idx, _, _ in pulsos:
            if pt <= t_sec:
                if k_idx >= 0:
                    prev_t = ultimo_t
                    prev_key = ultimo_key
                    ultimo_key = k_idx
                ultimo_t = pt
            else:
                if k_idx >= 0:
                    prox_t = pt
                    prox_key = k_idx
                break

        def _pulso_env(dt_val: float) -> float:
            if dt_val < 0.0 or dt_val > 0.21:
                return 0.0
            if dt_val < 0.032:
                return dt_val / 0.032
            return math.exp(-(dt_val - 0.032) * 19.0)

        golpe_act = _pulso_env(t_sec - ultimo_t)
        golpe_prev = _pulso_env(t_sec - prev_t) * 0.55
        dt_next = prox_t - t_sec
        pre_next = math.sin(math.pi * (1.0 - dt_next / 0.055)) if (0.0 < dt_next <= 0.055) else 0.0

        glide = min(1.0, max(0.0, (t_sec - ultimo_t) / 0.11)) if ultimo_t >= 0 else 1.0
        glide_s = glide * glide * (3.0 - 2.0 * glide)

        if self.modo == "cuaderno":
            m_der = self.manos.get("der")
            if m_der is not None:
                y1, x1, y2, x2 = m_der["box"]
                fase_linea = (t_sec % 3.2) / 3.2
                if fase_linea < 0.84:
                    avance_x = -14.0 + 28.0 * (fase_linea / 0.84)
                    bucle_x = 5.5 * math.sin(t_sec * 10.5) + 2.5 * math.cos(t_sec * 17.0)
                    bucle_y = 4.5 * math.cos(t_sec * 11.2) - 3.0 * golpe_act
                else:
                    ret = (fase_linea - 0.84) / 0.16
                    avance_x = 14.0 - 28.0 * (0.5 - 0.5 * math.cos(math.pi * ret))
                    bucle_x = 0.0
                    bucle_y = -6.0 * math.sin(math.pi * ret)

                dx_f = np.float32(avance_x + bucle_x) * m_der["w_punta"] + np.float32(avance_x * 0.5 + bucle_x * 1.35) * m_der["w_pluma_top"]
                dy_f = np.float32(bucle_y) * m_der["w_punta"] + np.float32(bucle_y * 0.7) * m_der["w_pluma_top"]
                frame_src[y1:y2, x1:x2] = cv2.remap(
                    frame_src[y1:y2, x1:x2], m_der["gx"] - dx_f, m_der["gy"] - dy_f,
                    interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
                )

            m_izq = self.manos.get("izq")
            if m_izq is not None:
                y1, x1, y2, x2 = m_izq["box"]
                dx_l = np.float32(1.8 * math.sin(t_sec * 1.4)) * m_izq["w_palma"]
                dy_l = np.float32(2.2 * math.cos(t_sec * 1.2)) * m_izq["w_palma"]
                frame_src[y1:y2, x1:x2] = cv2.remap(
                    frame_src[y1:y2, x1:x2], m_izq["gx"] - dx_l, m_izq["gy"] - dy_l,
                    interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
                )
            return

        for nombre in ("izq", "der"):
            m_data = self.manos.get(nombre)
            if m_data is None:
                continue
            es_izq = (nombre == "izq")
            y1, x1, y2, x2 = m_data["box"]
            roi = frame_src[y1:y2, x1:x2]

            mano_act = ((ultimo_key % 2) == 0) if es_izq else ((ultimo_key % 2) == 1)
            mano_prev = ((prev_key % 2) == 0) if es_izq else ((prev_key % 2) == 1)
            mano_next = ((prox_key % 2) == 0) if es_izq else ((prox_key % 2) == 1)
            dedo_act = (ultimo_key // 2) % 4
            dedo_prev = (prev_key // 2) % 4
            dedo_next = (prox_key // 2) % 4

            fase_off = 0.0 if es_izq else 1.15
            dx_palma = (7.5 * math.sin(prev_key * 1.45 + fase_off)) * (1.0 - glide_s) + (7.5 * math.sin(ultimo_key * 1.45 + fase_off)) * glide_s
            dy_resp = 1.6 * math.sin(t_sec * 2.5 + fase_off)

            dx_field = np.float32(dx_palma) * m_data["w_palma"]
            dy_field = np.float32(dy_resp) * m_data["w_palma"]
            shadow_map = None

            for idx_f, (wf, sh, ux, uy) in enumerate(m_data["dedos"]):
                imp = 0.0
                if mano_act:
                    if idx_f == dedo_act:
                        imp += golpe_act
                    elif abs(idx_f - dedo_act) == 1:
                        imp += 0.28 * golpe_act
                if mano_prev:
                    if idx_f == dedo_prev:
                        imp += golpe_prev
                    elif abs(idx_f - dedo_prev) == 1:
                        imp += 0.18 * golpe_prev
                lift = (-3.6 * pre_next) if (mano_next and idx_f == dedo_next) else 0.0

                if imp > 0.02 or abs(lift) > 0.1:
                    mag = 12.0 * imp + lift
                    dx_field += np.float32(mag * ux * 0.28) * wf
                    dy_field += np.float32(mag * max(0.78, abs(uy))) * wf
                    if imp > 0.04:
                        if shadow_map is None:
                            shadow_map = np.float32(imp) * sh
                        else:
                            shadow_map += np.float32(imp) * sh

            remapped = cv2.remap(roi, m_data["gx"] - dx_field, m_data["gy"] - dy_field, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            if shadow_map is not None:
                lum_sh = np.clip(1.0 - 0.17 * shadow_map, 0.81, 1.0)[:, :, None]
                remapped = np.clip(remapped.astype(np.float32) * lum_sh, 0, 255).astype(np.uint8)
            frame_src[y1:y2, x1:x2] = remapped


def construir_habitacion_realista_con_catedral(torre_pil: Image.Image | None, epoca: dict, tmp_dir: str, folder_id_cache: str = ""):
    W, H = 1080, 1920
    ruta_fija = f"assets/estudio_{epoca['id']}.png"

    fila_cache, cache = leer_estudio_epoca_sheet(epoca["id"])
    if not FORZAR_REGENERAR_ESTUDIOS and not os.path.exists(ruta_fija) and cache and cache.get("imagen_id"):
        img_bytes = descargar_drive_por_id(cache["imagen_id"])
        if img_bytes:
            try:
                room_u8 = np.array(bytes_a_imagen_pil(img_bytes).convert("RGB").resize((W, H), Image.Resampling.LANCZOS))
                ventana = json.loads(cache["ventana_json"]) if cache.get("ventana_json") else [30, 500, 560, 1070]
                trabajo = json.loads(cache["trabajo_json"]) if cache.get("trabajo_json") else list(epoca["default_zona"])
                y_corte_wan = cache.get("y_corte_wan") or 1140
                ty1, tx1, ty2, tx2 = trabajo
                if epoca["modo_texto"] == "cuaderno" and y_corte_wan > 1100:
                    y_corte_wan = max(950, min(1100, ty1 - 20))
                screen_mask = _crear_mascara_cristal_desde_caja(room_u8, [ty1, tx1, ty2, tx2], epoca["modo_texto"])

                wan_frames = None
                vid_id = cache.get("video_id", "")
                if vid_id:
                    vid_bytes = descargar_drive_por_id(vid_id)
                    if vid_bytes:
                        vid_tmp = os.path.join(tmp_dir, f"cache_manos_{epoca['id']}.mp4")
                        with open(vid_tmp, "wb") as fv:
                            fv.write(vid_bytes)
                        crop_ref = room_u8[y_corte_wan:1920, 0:1080]
                        wan_frames = _decodificar_frames_video(vid_tmp, 1080, 1920 - y_corte_wan, crop_ref)

                if wan_frames is None:
                    wan_frames, raw_vid_path = _generar_bucle_manos_wan22(room_u8, epoca, tmp_dir, y_corte=y_corte_wan)
                    if wan_frames and raw_vid_path and DRIVE_UPLOAD_URL:
                        try:
                            with open(raw_vid_path, "rb") as f_v:
                                up_v = subir_archivo_generico_a_drive(f_v.read(), folder_id_cache, f"cache_manos_{epoca['id']}.mp4", "video/mp4")
                            if up_v.get("id"):
                                guardar_estudio_epoca_sheet(fila_cache, epoca, cache["imagen_id"], up_v["id"], ventana, trabajo, y_corte_wan)
                                print(f"   -> Vídeo de manos guardado en caché permanente para [{epoca['id']}].")
                        except Exception as e_up:
                            print(f"   [Aviso cacheando vídeo manos] {e_up}")

                depth = estimar_profundidad_25d(room_u8)
                print(f"   -> Usando estudio FIJO cacheado en Drive para [{epoca['nombre']}] (manos={'VIDEO_3D_30FPS' if wan_frames else 'MEDIAPIPE_3D_LOCAL'}).")
                return room_u8, depth, (tx1, ty1, tx2, ty2), screen_mask, wan_frames, y_corte_wan
            except Exception as e_c:
                print(f"   [Aviso cargando caché de época {epoca['id']}] {e_c}")

    room_pil = None
    verificado_ok = False
    if os.path.exists(ruta_fija):
        print(f"   -> Cargando estudio fijo de época: {ruta_fija}")
        room_pil = Image.open(ruta_fija).convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
        verificado_ok = True
    else:
        print(f"   -> Generando estudio histórico [{epoca['nombre']}] por 1ª vez...")
        for intento in range(3):
            gen = generar_imagen_ia_gratis(epoca["prompt_room"], width=576, height=1024, seed=random.randint(1, 2_147_483_647))
            if gen is None:
                continue
            cand = gen.resize((W, H), Image.Resampling.LANCZOS)
            room_pil = cand
            if _verificar_estudio_con_manos(cand, epoca):
                print(f"   -> Estudio verificado con manos visibles (intento {intento + 1}).")
                verificado_ok = True
                break

        if room_pil is not None and not verificado_ok:
            print("   -> Aplicando pase de reparación de manos 3D con flux-2-klein-9b...")
            rep = _reparar_manos_en_estudio(room_pil, epoca)
            if rep is not None:
                cand_rep = rep.resize((W, H), Image.Resampling.LANCZOS)
                if _verificar_estudio_con_manos(cand_rep, epoca):
                    room_pil = cand_rep
                    verificado_ok = True
                    print("   -> ¡Manos 3D reparadas y verificadas!")

    if room_pil is None:
        room_pil = Image.new("RGB", (W, H), "#221813")
        zonas = {"ventana": [30, 500, 560, 1070], "trabajo": list(epoca["default_zona"])}
        screen_mask = None
        generacion_real = False
    else:
        zonas, screen_mask = _detectar_zonas_estudio_epoca(room_pil, epoca)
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
    depth = estimar_profundidad_25d(room_u8)

    ty1, tx1, ty2, tx2 = zonas["trabajo"]
    if epoca["modo_texto"] in ("pantalla_crt", "pantalla_lcd"):
        y_corte_wan = max(1140, min(1450, ty2 + 8))
    elif epoca["modo_texto"] == "rodillo":
        y_corte_wan = max(1160, min(1380, ty2 + 4))
    else:
        y_corte_wan = max(950, min(1100, ty1 - 20))

    wan_frames, raw_vid_path = _generar_bucle_manos_wan22(room_u8, epoca, tmp_dir, y_corte=y_corte_wan)

    if generacion_real and verificado_ok and not os.path.exists(ruta_fija) and DRIVE_UPLOAD_URL:
        try:
            buf_jpg = io.BytesIO()
            Image.fromarray(room_u8).save(buf_jpg, format="JPEG", quality=93)
            up_img = subir_archivo_generico_a_drive(buf_jpg.getvalue(), folder_id_cache, f"cache_estudio_{epoca['id']}.jpg", "image/jpeg")
            img_id_saved = up_img.get("id", "")
            vid_id_saved = ""
            if wan_frames and raw_vid_path and os.path.exists(raw_vid_path):
                with open(raw_vid_path, "rb") as f_v:
                    up_vid = subir_archivo_generico_a_drive(f_v.read(), folder_id_cache, f"cache_manos_{epoca['id']}.mp4", "video/mp4")
                vid_id_saved = up_vid.get("id", "")
            if img_id_saved:
                guardar_estudio_epoca_sheet(fila_cache, epoca, img_id_saved, vid_id_saved, [wy1, wx1, wy2, wx2], [ty1, tx1, ty2, tx2], y_corte_wan)
                print(f"   -> Estudio fijo de [{epoca['id']}] guardado en '{PESTANA_ESTUDIOS}' (img={img_id_saved}, vid={vid_id_saved or 'pendiente'}).")
        except Exception as e_save:
            print(f"   [Aviso guardando caché de época] {e_save}")

    return room_u8, depth, (tx1, ty1, tx2, ty2), screen_mask, wan_frames, y_corte_wan


def crear_mascara_papiro_envejecido(w: int = 860, h: int = 800) -> tuple[np.ndarray, np.ndarray]:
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
    for x in range(22, w - 22, step):
        pts.append([x, int(14 + 5 * math.sin(x * 0.045) + rng.integers(-4, 5))])
    for y in range(18, h - 18, step):
        pts.append([int(w - 18 + 5 * math.cos(y * 0.04) + rng.integers(-4, 5)), y])
    for x in range(w - 22, 22, -step):
        pts.append([x, int(h - 15 + 5 * math.sin(x * 0.05 + 1.2) + rng.integers(-4, 5))])
    for y in range(h - 18, 18, -step):
        pts.append([int(18 + 5 * math.cos(y * 0.045 + 0.7) + rng.integers(-4, 5)), y])

    cv2.fillPoly(mask, [np.array(pts, dtype=np.int32)], 255)
    cv2.polylines(papiro_rgb, [np.array(pts, dtype=np.int32)], True, (125, 88, 56), 3)
    mask_f = (cv2.GaussianBlur(mask, (5, 5), 0).astype(np.float32) / 255.0)[:, :, None]
    return papiro_rgb, mask_f


def generar_sonido_escritura_epoca(path_wav: str, dur_total: float, tipo_sonido: str) -> list:
    sr = 48000
    n_samples = int(round(dur_total * sr))
    audio = np.zeros(n_samples, dtype=np.float32)
    rng = np.random.default_rng(42)
    pulsos = []

    t = 0.22
    carro = 0.0
    if tipo_sonido == "pluma":
        while t < dur_total - 0.5:
            idx = int(t * sr)
            stroke_len = int(0.065 * sr)
            if idx + stroke_len < n_samples:
                env = np.sin(np.linspace(0, np.pi, stroke_len, dtype=np.float32)) ** 1.5
                raw_n = rng.normal(0, 0.14, stroke_len).astype(np.float32)
                brush = np.convolve(raw_n, np.ones(11, dtype=np.float32) / 11.0, mode="same")
                audio[idx:idx + stroke_len] += (raw_n - brush) * 0.65 * env
            pulsos.append((t, 0, 0.0, False))
            t += float(rng.uniform(0.07, 0.13))
    else:
        es_pc = tipo_sonido in ("teclado_pc", "teclado_portatil")
        es_silencioso = (tipo_sonido == "teclado_portatil")
        freq_base = (650, 950) if tipo_sonido == "maquina_antigua" else (
            (900, 1400) if tipo_sonido in ("maquina_clasica", "maquina_electrica") else (380, 620)
        )
        amp_click = 0.15 if es_silencioso else (0.24 if es_pc else 0.34)

        while t < dur_total - 0.8:
            burst_end = min(dur_total - 0.6, t + rng.uniform(1.8, 3.2))
            while t < burst_end:
                idx = int(t * sr)
                click_len = int((0.014 if es_silencioso else 0.020) * sr)
                if idx + click_len < n_samples:
                    env = np.exp(-np.linspace(0, 8, click_len, dtype=np.float32))
                    noise = rng.normal(0, amp_click, click_len).astype(np.float32)
                    tone = (amp_click * 0.7) * np.sin(
                        2 * np.pi * rng.uniform(*freq_base) * np.linspace(0, click_len / sr, click_len, dtype=np.float32)
                    )
                    audio[idx:idx + click_len] += (noise + tone) * env
                key_idx = int(rng.integers(0, 30))
                carro = min(1.0, carro + 0.055)
                pulsos.append((t, key_idx, carro, False))
                t += float(rng.uniform(0.075, 0.145) if tipo_sonido in ("maquina_electrica", "teclado_portatil") else rng.uniform(0.085, 0.160))

            if not es_pc:
                idx_bell = int(t * sr)
                bell_len = int(0.30 * sr)
                if idx_bell + bell_len < n_samples:
                    tb = np.linspace(0, 0.30, bell_len, dtype=np.float32)
                    bell = 0.16 * np.exp(-11 * tb) * (np.sin(2 * np.pi * 1760 * tb) + 0.5 * np.sin(2 * np.pi * 2640 * tb))
                    audio[idx_bell:idx_bell + bell_len] += bell
            carro = 0.0
            pulsos.append((t, -1, 0.0, not es_pc))
            t += float(rng.uniform(0.32, 0.62))

    pcm = np.clip(audio * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(path_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return pulsos


def animar_escritura_epoca(
    frame_src: np.ndarray,
    t_sec: float,
    pulsos: list,
    texto_muestra: str,
    zona_box: tuple[int, int, int, int],
    screen_mask: np.ndarray | None,
    epoca: dict,
    f_idx: int,
):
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

    modo_txt = epoca["modo_texto"]
    zx1, zy1, zx2, zy2 = zona_box
    cur = "_" if (f_idx % 12 < 6) else ""
    vis = texto_muestra[:max(1, teclas)]

    if modo_txt == "rodillo":
        cx_base = (zx1 + zx2) // 2
        pw = int(np.clip((zx2 - zx1) * 0.74, 240, 360))
        cx = int(np.clip(cx_base + (0.45 - carro_norm) * 24, pw // 2 + 40, 1080 - pw // 2 - 40))
        py_bot = int(np.clip(zy1 + 14 + vib_y, 1080, 1460))
        py_top = max(926, py_bot - 140)
        x1, x2 = cx - pw // 2, cx + pw // 2

        sy1, sy2 = max(0, py_top + 6), min(1920, py_bot + 6)
        sx1, sx2 = max(0, x1 + 6), min(1080, x2 + 6)
        if sy2 > sy1 and sx2 > sx1:
            frame_src[sy1:sy2, sx1:sx2] = cv2.convertScaleAbs(frame_src[sy1:sy2, sx1:sx2], alpha=0.55, beta=0)

        pil_c = Image.fromarray(frame_src)
        dc = ImageDraw.Draw(pil_c)
        dc.rectangle([(x1, py_top), (x2, py_bot)], fill="#EAE0C8", outline="#8C785E", width=2)
        chars_por_linea = max(18, (pw - 28) // 10)
        lineas = [vis[i:i + chars_por_linea] for i in range(0, len(vis), chars_por_linea)][-5:]
        f_mini = cargar_fuente(FONT_MONO, 16)
        for idx_l, lin in enumerate(lineas):
            txt_l = lin + (cur if idx_l == len(lineas) - 1 else "")
            dc.text((x1 + 14, py_top + 12 + idx_l * 23), txt_l, fill="#2A1D19", font=f_mini)
        frame_src[:] = np.array(pil_c)

    elif modo_txt in ("pantalla_crt", "pantalla_lcd"):
        sx1 = max(100, min(zx1, 880))
        sx2 = min(980, max(zx2, sx1 + 140))
        sy1 = max(926, min(zy1, 1440))
        sy2 = min(1560, max(zy2, sy1 + 85))

        es_crt = (modo_txt == "pantalla_crt")
        patch_gray = cv2.cvtColor(frame_src[sy1:sy2, sx1:sx2], cv2.COLOR_RGB2GRAY)
        cristal_claro = (not es_crt) and (float(np.median(patch_gray)) > 140.0)

        txt_rgba = Image.new("RGBA", (sx2 - sx1, sy2 - sy1), (0, 0, 0, 0))
        dc = ImageDraw.Draw(txt_rgba)
        if es_crt:
            tint_rgb = np.array([10.0, 38.0, 20.0], dtype=np.float32)
            fg_col = (140, 255, 174, 248)
        elif cristal_claro:
            tint_rgb = np.array([242.0, 238.0, 228.0], dtype=np.float32)
            fg_col = (24, 22, 20, 248)
        else:
            tint_rgb = np.array([18.0, 26.0, 36.0], dtype=np.float32)
            fg_col = (232, 238, 246, 248)

        w_box = sx2 - sx1
        h_box = sy2 - sy1
        font_sz = 14 if w_box < 360 else 15
        pad_x = 16
        pad_y = 16
        char_w = max(8.5, font_sz * 0.62)
        chars_por_linea = max(14, int((w_box - 2 * pad_x) / char_w))
        line_h = font_sz + 7
        max_lin = max(3, (h_box - 2 * pad_y) // line_h)
        lineas = [vis[i:i + chars_por_linea] for i in range(0, len(vis), chars_por_linea)][-max_lin:]
        f_scr = cargar_fuente(FONT_MONO, font_sz)
        for idx_l, lin in enumerate(lineas):
            txt_l = lin + (cur if idx_l == len(lineas) - 1 else "")
            dc.text((pad_x, pad_y + idx_l * line_h), txt_l, fill=fg_col, font=f_scr)

        txt_arr = np.array(txt_rgba)
        txt_rgb = txt_arr[:, :, :3].astype(np.float32)
        txt_alp = (txt_arr[:, :, 3].astype(np.float32) / 255.0)[:, :, None]

        roi_orig = frame_src[sy1:sy2, sx1:sx2].astype(np.float32)
        if screen_mask is not None:
            m_roi = screen_mask[sy1:sy2, sx1:sx2, None]
        else:
            m_roi = np.ones((sy2 - sy1, sx2 - sx1, 1), dtype=np.float32) * 0.90

        glass_tinted = roi_orig * (1.0 - 0.42 * m_roi) + tint_rgb * (0.42 * m_roi)
        final_roi = glass_tinted * (1.0 - txt_alp * m_roi) + txt_rgb * (txt_alp * m_roi)
        frame_src[sy1:sy2, sx1:sx2] = np.clip(final_roi, 0, 255).astype(np.uint8)

    else:
        sx1 = max(110, min(zx1, 740))
        sx2 = min(920, max(zx2, sx1 + 180))
        sy1 = max(926, min(zy1, 1440))
        sy2 = min(1560, max(zy2, sy1 + 100))

        txt_rgba = Image.new("RGBA", (sx2 - sx1, sy2 - sy1), (0, 0, 0, 0))
        dc = ImageDraw.Draw(txt_rgba)
        chars_por_linea = max(18, int((sx2 - sx1 - 24) / 9.5))
        max_lin = max(3, (sy2 - sy1 - 20) // 24)
        lineas = [vis[i:i + chars_por_linea] for i in range(0, len(vis), chars_por_linea)][-max_lin:]
        f_man = cargar_fuente(FONT_SERIF_ITALIC, 18)
        for idx_l, lin in enumerate(lineas):
            dc.text((12, 10 + idx_l * 24), lin, fill=(58, 30, 20, 225), font=f_man)

        t_arr = np.array(txt_rgba)
        t_rgb = t_arr[:, :, :3].astype(np.float32)
        t_alp = (t_arr[:, :, 3].astype(np.float32) / 255.0)[:, :, None]
        roi_p = frame_src[sy1:sy2, sx1:sx2].astype(np.float32)
        ink_blend = np.minimum(roi_p, t_rgb)
        frame_src[sy1:sy2, sx1:sx2] = np.clip(roi_p * (1.0 - t_alp * 0.85) + ink_blend * (t_alp * 0.85), 0, 255).astype(np.uint8)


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
):
    dur_total = min(46.0, max(dur_audio + 1.5, 32.0))
    fps = 30
    total_frames = int(round(dur_total * fps))

    anio_doc = extraer_anio_documento(fecha_doc, cofradia, laminas_texto)
    epoca = obtener_perfil_epoca(anio_doc)
    print(f"   -> Época histórica detectada: {epoca['nombre']}")

    print("   -> Descargando Torre REAL de la Catedral de Murcia...")
    torre_pil = descargar_torre_catedral_murcia()
    refs = buscar_referencias_reales_murcia(cofradia, texto_locucion)
    sb = generar_storyboard_huerta(cofradia, periodico, fecha_doc, texto_locucion, laminas_texto, refs)

    room_rgb, room_depth, trabajo_box, screen_mask, wan_frames, y_corte_wan = construir_habitacion_realista_con_catedral(
        torre_pil, epoca, tmp_dir, folder_id_cache=folder_id
    )
    animador_local = AnimadorManos3D(room_rgb, epoca) if not wan_frames else None
    escena_room_25d = Escena25D(room_rgb, room_depth, 1080, 1920)

    papiro_base_rgb, papiro_mask = crear_mascara_papiro_envejecido(860, 800)

    f_type = cargar_fuente(FONT_MONO, 24)
    f_hook = cargar_fuente(FONT_SERIF_BOLD, 34)
    f_pie = cargar_fuente(FONT_SERIF_ITALIC, 20)

    dibujos_data = []
    urls_usadas = set()
    ref_idx = 0
    for idx_d, d_info in enumerate(sb.get("dibujos", [])[:3]):
        p_en = d_info.get("prompt_en", "")
        tit_b = d_info.get("titulo_breve", cofradia)[:34]
        q_foto = d_info.get("query_foto") or f"{tit_b} {cofradia} Murcia"
        usa_ref = bool(d_info.get("usa_ref_cofrade", True))
        im_d = None

        foto_web = buscar_foto_real_web_escena(q_foto, f"{cofradia} - {tit_b}", urls_usadas)
        if foto_web is not None:
            im_d = convertir_a_grabado_pergamino(foto_web, (600, 600))

        if im_d is None and refs:
            ref_actual = refs[ref_idx % len(refs)]
            ref_idx += 1
            if usa_ref:
                im_cand = generar_imagen_img2img_ref(ref_actual, p_en, 600, 600)
                if im_cand is not None and verificar_rigor_visual_ia(im_cand, f"{cofradia} - {tit_b} ({ref_actual['titulo']})"):
                    im_d = convertir_a_grabado_pergamino(im_cand, (600, 600))
            if im_d is None:
                print(f"   -> Grabado directo fiel de catálogo real Murcia: {ref_actual['titulo']}")
                im_d = convertir_a_grabado_pergamino(ref_actual["pil"], (600, 600))

        if im_d is None and p_en:
            im_cand = generar_imagen_ia_gratis(p_en, 600, 600)
            if im_cand is not None and verificar_rigor_visual_ia(im_cand, f"{cofradia} - {tit_b}"):
                im_d = convertir_a_grabado_pergamino(im_cand, (600, 600))

        if im_d is None:
            src_fb = lamina_imgs[min(idx_d, len(lamina_imgs) - 1)] if lamina_imgs else orig_img
            im_d = convertir_a_grabado_pergamino(src_fb, (600, 600)) if src_fb is not None else Image.new("RGB", (600, 600), "#EDE1C8")

        rgb_d, cnt_d = preparar_trazos_dibujo(im_d, 600, 600, base_bg=(237, 225, 200))
        depth_d = estimar_profundidad_25d(rgb_d)
        escena_d_25d = Escena25D(rgb_d, depth_d, 600, 600)

        # Pre-renderiza la base estática del papiro (línea + pie + versión con titular completo) para ahorrar cientos de PIL/frame
        pil_base_d = Image.fromarray(papiro_base_rgb.copy())
        dp_b = ImageDraw.Draw(pil_base_d)
        dp_b.line([(110, 88), (750, 88)], fill="#8C7369", width=2)
        dp_b.text((430, 758), f"{cofradia[:32]}  •  {fecha_doc}", fill="#5A4A42", font=f_pie, anchor="mm")
        pap_sin_tit = np.array(pil_base_d)

        dp_b.text((430, 58), tit_b, fill="#6A1B1A", font=f_type, anchor="mm")
        pap_tit_completo = np.array(pil_base_d)

        dibujos_data.append((tit_b, rgb_d, cnt_d, escena_d_25d, pap_sin_tit, pap_tit_completo))

    doc_src = orig_img if orig_img is not None else (lamina_imgs[-1] if lamina_imgs else Image.new("RGB", (740, 430), "#EDE1C8"))
    doc_np = np.array(doc_src.convert("RGB").resize((740, 430), Image.Resampling.LANCZOS))
    escena_doc_25d = Escena25D(doc_np, estimar_profundidad_25d(doc_np), 740, 430)

    # Pre-renderiza la plantilla estática del papiro final (cabecera y pie fijos)
    pil_doc_tpl = Image.fromarray(papiro_base_rgb.copy())
    dp_doc = ImageDraw.Draw(pil_doc_tpl)
    dp_doc.rectangle([(55, 26), (805, 74)], fill="#6E2625")
    dp_doc.text((430, 50), "PRUEBA DOCUMENTAL ORIGINAL • COMENTA ARCHIVO", fill="#F4EFE6", font=f_type, anchor="mm")
    dp_doc.text((430, 762), "LAS CORRELATIVAS MURCIANAS  •  @lascorrelativasmurcianas", fill="#6A1B1A", font=f_pie, anchor="mm")
    pap_doc_base = np.array(pil_doc_tpl)

    logo_rgb, logo_alpha, logo_cnt = preparar_emblema_pergamino(logo_img, 180)
    escudo_rgb, escudo_alpha, escudo_cnt = preparar_emblema_pergamino(escudo_img, 180)
    print(f"   -> Emblemas preparados: escudo_trazos={len(escudo_cnt)} | logo_trazos={len(logo_cnt)}")

    path_keys = os.path.join(tmp_dir, "escritura.wav")
    pulsos = generar_sonido_escritura_epoca(path_keys, dur_total, epoca["sonido"])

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

    f_hook_end = int(4.2 * fps)
    f_doc_start = max(f_hook_end + 120, total_frames - int(6.5 * fps))
    n_dib = max(1, len(dibujos_data))
    frames_por_dib = max(60, (f_doc_start - f_hook_end) // n_dib)
    f_trans_in = int(0.55 * fps)
    f_trans_out = int(0.55 * fps)
    f_breathe_gap = 4

    blend_h = 1920 - y_corte_wan
    ramp_len = min(60, max(10, blend_h // 4))
    v_ramp = np.linspace(0.0, 1.0, ramp_len, dtype=np.float32)
    mask_wan = np.ones((blend_h, 1080, 1), dtype=np.float32)
    mask_wan[:ramp_len, :, 0] = v_ramp[:, None]

    def _ease_out_cubic(t: float) -> float:
        t = max(0.0, min(1.0, t))
        return 1.0 - (1.0 - t) ** 3

    def _smoothstep(t: float) -> float:
        t = max(0.0, min(1.0, t))
        return t * t * (3.0 - 2.0 * t)

    def _componer_papiro(
        canvas_dst: np.ndarray,
        papiro_contenido: np.ndarray,
        x: int = 110,
        y: int = 110,
        alpha: float = 1.0,
        offset_y: int = 0,
        scale: float = 1.0,
        unfurl: float = 1.0,
    ):
        if alpha <= 0.01 or unfurl <= 0.01:
            return
        h_p, w_p = papiro_contenido.shape[:2]
        if abs(scale - 1.0) > 0.004:
            nw = max(4, int(round(w_p * scale)))
            nh = max(4, int(round(h_p * scale)))
            pap_cur = cv2.resize(papiro_contenido, (nw, nh), interpolation=cv2.INTER_LINEAR)
            mask_cur = cv2.resize(papiro_mask[:, :, 0], (nw, nh), interpolation=cv2.INTER_LINEAR)[:, :, None]
        else:
            nw, nh = w_p, h_p
            pap_cur = papiro_contenido
            mask_cur = papiro_mask

        nx = x + (w_p - nw) // 2
        ny = y + (h_p - nh) // 2 + int(offset_y)

        if unfurl < 0.998:
            reveal_h = nh * unfurl
            yy = np.arange(nh, dtype=np.float32)[:, None, None]
            feather = max(28.0, nh * 0.11)
            scroll_m = np.clip((reveal_h - yy) / feather + 0.5, 0.0, 1.0)
            mask_cur = mask_cur * scroll_m

        eff_mask = mask_cur * float(alpha)

        sh_vis_h = int(nh * min(1.0, unfurl + 0.06))
        shx1, shy1 = max(0, nx + 14), max(0, ny + 18)
        shx2, shy2 = min(1080, nx + nw + 18), min(1920, ny + sh_vis_h + 20)
        if shx2 > shx1 and shy2 > shy1:
            sh_alpha = 1.0 - 0.52 * float(alpha) * min(1.0, unfurl + 0.15)
            canvas_dst[shy1:shy2, shx1:shx2] = cv2.convertScaleAbs(
                canvas_dst[shy1:shy2, shx1:shx2], alpha=sh_alpha, beta=0
            )

        dx1, dy1 = max(0, nx), max(0, ny)
        dx2, dy2 = min(1080, nx + nw), min(1920, ny + nh)
        if dx2 > dx1 and dy2 > dy1:
            sx1, sy1 = dx1 - nx, dy1 - ny
            sx2, sy2 = sx1 + (dx2 - dx1), sy1 + (dy2 - dy1)
            roi = canvas_dst[dy1:dy2, dx1:dx2].astype(np.float32)
            m_sl = eff_mask[sy1:sy2, sx1:sx2]
            p_sl = pap_cur[sy1:sy2, sx1:sx2].astype(np.float32)
            canvas_dst[dy1:dy2, dx1:dx2] = np.clip(roi * (1.0 - m_sl) + p_sl * m_sl, 0, 255).astype(np.uint8)

    texto_maquina = (f"{cofradia} • {periodico} ({fecha_doc}) • " + texto_locucion).upper()
    print(f"   -> Renderizando {total_frames} frames ({dur_total:.1f}s): {epoca['nombre']}...")
    t_render0 = time.monotonic()
    proc = subprocess.Popen(cmd_ff, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for f_idx in range(total_frames):
            t_sec = f_idx / fps
            t_glob = f_idx / max(1, total_frames - 1)

            frame_src = room_rgb.copy()
            if wan_frames:
                wf = wan_frames[f_idx % len(wan_frames)]
                base_bot = frame_src[y_corte_wan:1920, :].astype(np.float32)
                frame_src[y_corte_wan:1920, :] = np.clip(
                    base_bot * (1.0 - mask_wan) + wf.astype(np.float32) * mask_wan, 0, 255
                ).astype(np.uint8)
            elif animador_local is not None:
                animador_local.aplicar(frame_src, t_sec, pulsos)

            animar_escritura_epoca(frame_src, t_sec, pulsos, texto_maquina, trabajo_box, screen_mask, epoca, f_idx)
            escena_room_25d.img = frame_src

            canvas = escena_room_25d.frame(t_glob, amp_x=12.0, amp_y=6.0, zoom_extra=0.04)
            luz_var = 0.97 + 0.03 * math.sin(f_idx * 0.22)
            if abs(luz_var - 1.0) >= 0.008:
                canvas = cv2.convertScaleAbs(canvas, alpha=luz_var, beta=0)

            if f_idx < f_hook_end:
                p_loc = f_idx / max(1, f_hook_end)
                f_in_h = 14
                if f_idx < f_in_h:
                    e_h = _ease_out_cubic(f_idx / f_in_h)
                    a_h = e_h
                    dy_h = int(round((1.0 - e_h) * 34))
                elif f_idx > (f_hook_end - f_in_h):
                    e_h = _smoothstep((f_hook_end - f_idx) / f_in_h)
                    a_h = e_h
                    dy_h = -int(round((1.0 - e_h) * 26))
                else:
                    a_h = 1.0
                    dy_h = 0

                box_hook = Image.new("RGB", (920, 165), "#EDE1C8")
                dh = ImageDraw.Draw(box_hook)
                dh.rectangle([(0, 0), (919, 164)], outline="#6E2625", width=4)
                l1 = cofradia[:32].upper()
                l2 = f"{periodico} • {fecha_doc or 'ARCHIVO HISTÓRICO'}".strip(" •")
                c1 = max(1, int(len(l1) * min(1.0, p_loc * 1.9)))
                c2 = max(0, int(len(l2) * max(0.0, (p_loc - 0.30) * 1.9)))
                dh.text((460, 59), l1[:c1] + ("_" if c1 < len(l1) and f_idx % 10 < 5 else ""), fill="#6A1B1A", font=f_hook, anchor="mm")
                if c2 > 0:
                    dh.text((460, 123), l2[:c2], fill="#3B322E", font=f_type, anchor="mm")

                hx1, hy1 = 80, 745 + dy_h
                hx2, hy2 = 1000, hy1 + 165
                if a_h > 0.02:
                    sh_h = 1.0 - 0.42 * a_h
                    canvas[hy1 + 10:hy2 + 12, hx1 + 10:hx2 + 12] = cv2.convertScaleAbs(
                        canvas[hy1 + 10:hy2 + 12, hx1 + 10:hx2 + 12], alpha=sh_h, beta=0
                    )
                    roi_h = canvas[hy1:hy2, hx1:hx2].astype(np.float32)
                    canvas[hy1:hy2, hx1:hx2] = np.clip(
                        roi_h * (1.0 - a_h) + np.array(box_hook, dtype=np.float32) * a_h, 0, 255
                    ).astype(np.uint8)

            elif f_idx < f_doc_start:
                rel = f_idx - f_hook_end
                idx_d = min(n_dib - 1, rel // frames_por_dib)
                f_local = rel - idx_d * frames_por_dib
                span_dib = frames_por_dib - f_breathe_gap

                if f_local >= f_breathe_gap and span_dib > (f_trans_in + f_trans_out + 8):
                    f_active = f_local - f_breathe_gap
                    p_loc = min(1.0, f_active / max(1, span_dib - 1))

                    if f_active < f_trans_in:
                        e_in = _ease_out_cubic(f_active / f_trans_in)
                        alpha_p = e_in
                        unfurl_p = 0.18 + 0.82 * e_in
                        scale_p = 0.92 + 0.08 * e_in
                        off_y = int(round((1.0 - e_in) * 52))
                    elif f_active > (span_dib - f_trans_out):
                        rem = max(0, span_dib - f_active)
                        e_out = _smoothstep(rem / f_trans_out)
                        alpha_p = e_out
                        unfurl_p = 1.0
                        scale_p = 0.95 + 0.05 * e_out
                        off_y = -int(round((1.0 - e_out) * 44))
                    else:
                        alpha_p = 1.0
                        unfurl_p = 1.0
                        scale_p = 1.0
                        off_y = int(round(4.0 * math.sin(f_active * 0.07)))

                    tit_b, rgb_d, cnt_d, escena_d_25d, pap_sin_tit, pap_tit_completo = dibujos_data[idx_d]
                    chars = max(1, int(len(tit_b) * min(1.0, p_loc * 2.4)))
                    if chars >= len(tit_b):
                        pap = pap_tit_completo.copy()
                    else:
                        pil_p = Image.fromarray(pap_sin_tit.copy())
                        dp = ImageDraw.Draw(pil_p)
                        cur = "_" if (f_idx % 10 < 5) else ""
                        dp.text((430, 58), tit_b[:chars] + cur, fill="#6A1B1A", font=f_type, anchor="mm")
                        pap = np.array(pil_p)

                    p_anim = min(1.0, max(0.0, (f_active - 6) / max(1, span_dib - f_trans_out - 6)))
                    if p_anim < 0.72:
                        dib = pap[110:710, 130:730].copy()
                        p_stroke = min(1.0, p_anim / 0.48)
                        n_draw = max(1, int(len(cnt_d) * p_stroke))
                        cv2.drawContours(dib, cnt_d[:n_draw], -1, (58, 26, 24), 2)

                        if p_stroke < 0.98 and n_draw > 0 and len(cnt_d[n_draw - 1]) > 0:
                            pt = cnt_d[n_draw - 1][-1][0]
                            px, py = int(np.clip(pt[0], 10, 588)), int(np.clip(pt[1], 10, 588))
                            cv2.circle(dib, (px, py), 8, (150, 75, 65), -1)
                            cv2.circle(dib, (px, py), 4, (72, 24, 24), -1)

                        if p_anim > 0.44:
                            alpha_fill = min(1.0, (p_anim - 0.44) / 0.26)
                            dib = (dib.astype(np.float32) * (1.0 - alpha_fill) + rgb_d.astype(np.float32) * alpha_fill).astype(np.uint8)
                    else:
                        p_25 = (p_anim - 0.72) / 0.28
                        dib = escena_d_25d.frame(p_25, amp_x=15.0, amp_y=10.0, zoom_extra=0.08)

                    pap[110:710, 130:730] = dib
                    _componer_papiro(canvas, pap, x=110, y=110, alpha=alpha_p, offset_y=off_y, scale=scale_p, unfurl=unfurl_p)

            else:
                f_doc_rel = f_idx - f_doc_start
                p_loc = f_doc_rel / max(1, total_frames - f_doc_start - 1)
                f_doc_in = int(0.60 * fps)
                if f_doc_rel < f_doc_in:
                    e_doc = _ease_out_cubic(f_doc_rel / f_doc_in)
                    alpha_d = e_doc
                    unfurl_d = 0.20 + 0.80 * e_doc
                    scale_d = 0.93 + 0.07 * e_doc
                    off_yd = int(round((1.0 - e_doc) * 48))
                else:
                    alpha_d = 1.0
                    unfurl_d = 1.0
                    scale_d = 1.0
                    off_yd = int(round(3.0 * math.sin(f_doc_rel * 0.06)))

                pap = pap_doc_base.copy()
                doc_25 = escena_doc_25d.frame(p_loc, amp_x=16.0, amp_y=12.0, zoom_extra=0.12)
                pap[88:518, 60:800] = doc_25
                cv2.rectangle(pap, (60, 88), (800, 518), (110, 38, 37), 3)

                def _pintar_emblema(em_rgb, em_alpha, em_cnt, bx, by):
                    if em_rgb is None or em_alpha is None:
                        return
                    zona = pap[by:by + 180, bx:bx + 180].copy()

                    if em_cnt:
                        p_tr = min(1.0, p_loc / 0.50)
                        nd = max(1, int(len(em_cnt) * p_tr))
                        cv2.drawContours(zona, em_cnt[:nd], -1, (64, 28, 26), 2)
                        if p_tr < 0.96 and len(em_cnt[nd - 1]) > 0:
                            pt = em_cnt[nd - 1][-1][0]
                            px, py = int(np.clip(pt[0], 6, 172)), int(np.clip(pt[1], 6, 172))
                            cv2.circle(zona, (px, py), 5, (145, 70, 62), -1)
                            cv2.circle(zona, (px, py), 3, (72, 24, 24), -1)

                    inicio_fill = 0.28 if em_cnt else 0.0
                    if p_loc >= inicio_fill:
                        af_e = min(1.0, (p_loc - inicio_fill) / 0.34)
                        mezcla = zona.astype(np.float32) * (1.0 - em_alpha * af_e) + em_rgb.astype(np.float32) * (em_alpha * af_e)
                        zona = np.clip(mezcla, 0, 255).astype(np.uint8)

                    pap[by:by + 180, bx:bx + 180] = zona

                _pintar_emblema(escudo_rgb, escudo_alpha, escudo_cnt, 135, 550)
                _pintar_emblema(logo_rgb, logo_alpha, logo_cnt, 545, 550)
                _componer_papiro(canvas, pap, x=110, y=110, alpha=alpha_d, offset_y=off_yd, scale=scale_d, unfurl=unfurl_d)

            proc.stdin.write(canvas.tobytes())

        proc.stdin.close()
        stderr_out = proc.stderr.read().decode("utf-8", errors="ignore")
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"FFmpeg falló en CRONICA_HUERTA ({ret}): {stderr_out[-350:]}")
        print(f"   -> Vídeo renderizado en {time.monotonic() - t_render0:.1f}s.")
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
            print("   -> Renderizando Crónica en Papiro + Estudio Fijo Cacheado + Manos 3D...")
            construir_reel_cronica_huerta(
                tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img,
                cofradia, periodico, fecha_doc, texto_locucion, laminas_texto,
                path_mp3, path_ass, dur_audio, audio_m, start_m, out_mp4, folder_id=folder_id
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

    for fila, row in pendientes[:MAX_REELS_POR_EJECUCION]:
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
    
