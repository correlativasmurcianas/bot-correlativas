import os
import re
import io
import sys
import json
import time
import wave
import random
import base64
import asyncio
import tempfile
import subprocess
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import edge_tts
import requests
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from google import genai
from google.genai import types

import meta_api

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID

FOTOTECA_FOLDER_ID = os.environ.get("FOTOTECA_FOLDER_ID", "").strip() or "1iBxk5BPYGZdSQ9ne_HTAxX7lKKS4y-1E"
MODO_STORY = os.environ.get("MODO_STORY", "auto").strip().lower()

META_IG_ID = os.environ.get("META_IG_ID", "").strip()
META_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()
META_GRAPH_VERSION = os.environ.get("META_GRAPH_VERSION", "v27.0").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()

GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()

try:
    import ia_comite
    MODELOS_GEMINI = ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=True)
    MODELOS_GEMINI_TTS = ia_comite.descubrir_modelos_gemini_tts()
except Exception:
    MODELOS_GEMINI = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]
    MODELOS_GEMINI_TTS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]

VOZ_NARRACION_RESPALDO = "es-ES-AlvaroNeural"
FONT_SERIF_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"
FONT_SERIF_ITALIC = "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf"
FONT_FALLBACK = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"

MARCHAS_LIBRES = [
    ("marcha_metal_procesional.ogg", "https://commons.wikimedia.org/wiki/Special:FilePath/Kevin_MacLeod_-_Funeral_March_for_Brass.ogg", 0),
    ("marcha_banda_marine.ogg", "https://commons.wikimedia.org/wiki/Special:FilePath/Siegfrieds_funeral_march_and_finale.ogg", 70),
    ("marcha_funebre_chopin.ogg", "https://commons.wikimedia.org/wiki/Special:FilePath/Funeral_March_Chopin_Op_72_2.ogg", 15),
]

LEXICO_MURCIANO_REGLA = (
    "LÉXICO NAZARENO AUTÉNTICO DE MURCIA CAPITAL (USAR SOLO SI EL POST TRATA ESE ELEMENTO):\n"
    "- estante (nazareno que carga el trono o su vara de apoyo), cabo de andas (quien manda el paso), "
    "mayordomo, penitente, capuz, túnica, enaguas (prenda blanca almidonada bajo túnica corta), "
    "sená (pliegue de túnica en la cintura), cíngulo, medias de repizco, ligas, esparteñas, "
    "burlas, caramelos, trono / paso, tarima.\n"
    "- Si el post no menciona vestimenta ni portadores, no los introduzcas."
)

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]
)
sheets_svc = build("sheets", "v4", credentials=creds)
drive_svc = build("drive", "v3", credentials=creds)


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


def contexto_temporal_y_liturgico(caption: str, post_fecha_es: str, ahora_es: datetime) -> str:
    hoy_str = ahora_es.strftime("%d/%m/%Y")
    res_hoy = calcular_domingo_resurreccion(ahora_es.year)
    ramos_hoy = res_hoy - timedelta(days=7)
    estado_actual = (
        f"YA PASÓ en {ramos_hoy.strftime('%d/%m/%Y')}–{res_hoy.strftime('%d/%m/%Y')}"
        if ahora_es.date() > res_hoy
        else f"es del {ramos_hoy.strftime('%d/%m/%Y')} al {res_hoy.strftime('%d/%m/%Y')}"
    )
    lineas = [
        f"FECHA REAL DE HOY EN ESPAÑA: {hoy_str}. La Semana Santa de {ahora_es.year} {estado_actual}.",
        f"La publicación del muro que estás promocionando se publicó el {post_fecha_es or 'pasado'}." if post_fecha_es else "",
        "PROHIBIDO hablar en presente o futuro como si la procesión estuviera por venir. Presenta SIEMPRE la historia como un hallazgo documental de archivo.",
    ]
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](18\d{2}|19\d{2}|20\d{2})", caption or "")
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            f_doc = date(y, mo, d)
            res = calcular_domingo_resurreccion(y)
            ramos = res - timedelta(days=7)
            lineas.append(f"Fecha del documento histórico citado: {f_doc.strftime('%d/%m/%Y')} (Ramos {y}={ramos.strftime('%d/%m/%Y')}).")
        except Exception:
            pass
    return "\n".join(l for l in lineas if l)


def cargar_fuente(path: str, size: int):
    for p in (path, FONT_FALLBACK):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def asegurar_pestana(nombre: str, cabecera: list[str]):
    meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if nombre not in existentes:
        sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": nombre}}}]}
        ).execute()
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1", valueInputOption="RAW", body={"values": [cabecera]}
        ).execute()


def leer_hoja(nombre: str) -> list[list]:
    try:
        return sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1:Z"
        ).execute().get("values", [])
    except Exception:
        return []


def _leer_mapa_auditoria() -> dict:
    mapa = {}
    for r in leer_hoja("Auditoria_IG"):
        if len(r) >= 2 and r[0]:
            mapa[str(r[0]).strip()] = str(r[1]).strip()
        if len(r) >= 4 and r[2]:
            mapa[str(r[2]).strip()] = str(r[3]).strip()
    return mapa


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


def llamar_ia_json(prompt: str, preferir_groq: bool = False):
    orden = ("groq", "gemini") if preferir_groq else ("gemini", "groq")
    for motor in orden:
        if motor == "groq" and GROQ_API_KEY:
            try:
                r = cffi_requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                    json={"model": "openai/gpt-oss-120b", "messages": [{"role": "user", "content": prompt}], "temperature": 0.1, "max_tokens": 1300, "response_format": {"type": "json_object"}},
                    timeout=20,
                )
                if r.status_code == 200:
                    d = _extraer_json(r.json()["choices"][0]["message"].get("content") or "")
                    if d:
                        return d
            except Exception:
                pass
        elif motor == "gemini":
            for k in GEMINI_KEYS:
                client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=20_000))
                for mod in MODELOS_GEMINI:
                    try:
                        resp = client.models.generate_content(model=mod, contents=prompt, config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.1))
                        d = _extraer_json(resp.text)
                        if d:
                            return d
                    except Exception as e:
                        if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                            break
    return None


def _sanear_palabros_murcia(texto: str) -> str:
    if not texto:
        return texto
    for pat, rep in (
        (r"\bcabos?\s+de\s+varas?\b", "cabo de andas"),
        (r"\bcapataces\b", "cabos de andas"),
        (r"\bcapataz\b", "cabo de andas"),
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
    ):
        texto = re.sub(pat, rep, texto, flags=re.IGNORECASE)
    return texto


def _normalizar_fecha_dmy(fecha_txt: str) -> str:
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", str(fecha_txt or "").strip())
    if m:
        return f"{int(m.group(1))}/{int(m.group(2))}/{int(m.group(3))}"
    return str(fecha_txt or "").strip()


def comprobar_autorizacion_especialistas_ig(ahora_es: datetime) -> tuple[bool, str]:
    if os.environ.get("FORZAR_STORY", "").strip().lower() in ("true", "1", "si"):
        return True, "Forzado manualmente por el editor."

    ayer_es = ahora_es - timedelta(days=1)
    hoy_norm = f"{ahora_es.day}/{ahora_es.month}/{ahora_es.year}"
    ayer_norm = f"{ayer_es.day}/{ayer_es.month}/{ayer_es.year}"
    mapa = _leer_mapa_auditoria()

    prog_rows = leer_hoja("Programadas_IG")
    posts_hoy = []
    for r in prog_rows[1:]:
        if len(r) < 9:
            continue
        est = str(r[8]).strip().upper()
        if est not in ("PROGRAMADO", "PUBLICADO", "PUBLICADO_DIRECTO", "EN_PROCESO", "REINTENTO_1", "REINTENTO_2"):
            continue
        f_norm = _normalizar_fecha_dmy(r[2])
        es_story = ("STORY" in str(r[1]).upper() or '"STORY"' in str(r[6]).upper())
        if es_story and f_norm in (hoy_norm, ayer_norm):
            return False, f"Bloqueo anti-saturación: ya hubo Story el {r[2]} ({r[1]})."
        if not es_story and f_norm == hoy_norm:
            posts_hoy.append(f"{r[1]} ({r[3]} - {est})")

    hist_rows = leer_hoja("Historial_Historias_IG")
    for r in hist_rows[1:]:
        if len(r) >= 2 and str(r[0]).strip() != "STORY_IG":
            f_h = _normalizar_fecha_dmy(r[1])
            if f_h in (hoy_norm, ayer_norm):
                return False, f"Ya se registró una Story reciente el {r[1]}."

    fec_dec = mapa.get("Fecha decisión Story", "")
    if _normalizar_fecha_dmy(fec_dec) == hoy_norm and mapa.get("Publicar Story hoy (SI/NO)") in ("SI", "NO"):
        ok = mapa["Publicar Story hoy (SI/NO)"] == "SI"
        return ok, mapa.get("Motivo decisión Story hoy", "Decisión directa de Auditoria_IG de hoy.")

    ult_stories = [f"{r[1] if len(r) > 1 else ''}: {r[2] if len(r) > 2 else ''}" for r in hist_rows[1:][-5:]]
    prompt = (
        f"Eres el Director de Estrategia de @lascorrelativasmurcianas. Hoy es {ahora_es.strftime('%A %d/%m/%Y %H:%M')}.\n"
        f"- Resumen Auditoría reciente: {mapa.get('Resumen ejecutivo', 'Sin auditoría reciente')}\n"
        f"- Frecuencia recomendada: {mapa.get('Frecuencia Stories recomendada', '3-4 por semana evitando saturar')}\n"
        f"- Publicaciones principales hoy en el muro: {json.dumps(posts_hoy, ensure_ascii=False)}\n"
        f"- Últimas Stories publicadas: {json.dumps(ult_stories, ensure_ascii=False)}\n"
        "Decide si HOY conviene crear y programar una Story (true/false).\n"
        'SOLO JSON: {"publicar_hoy": true/false, "motivo": "explicación breve"}'
    )
    dec = llamar_ia_json(prompt, preferir_groq=False)
    if dec and "publicar_hoy" in dec:
        return bool(dec["publicar_hoy"]), str(dec.get("motivo") or "Evaluación estratégica al vuelo.")
    return True, "Autorizada: sin Story ayer ni hoy."


def obtener_audio_marcha(tmp_dir: str) -> tuple[str, int]:
    if os.path.isdir("musica"):
        locales = [os.path.join("musica", f) for f in os.listdir("musica") if f.lower().endswith((".mp3", ".ogg", ".wav", ".m4a"))]
        if locales:
            return random.choice(locales), 0
    candidatas = list(MARCHAS_LIBRES)
    random.shuffle(candidatas)
    headers = {"User-Agent": "CorrelativasMurcianasBot/1.0 (https://instagram.com/lascorrelativasmurcianas)"}
    for nombre, url, start_sec in candidatas:
        destino = os.path.join(tmp_dir, nombre)
        for metodo in ("requests", "curl_cffi"):
            try:
                r = (
                    requests.get(url, headers=headers, timeout=30, allow_redirects=True)
                    if metodo == "requests"
                    else cffi_requests.get(url, headers=headers, impersonate="chrome", timeout=30)
                )
                if r.status_code == 200 and len(r.content) > 50_000:
                    with open(destino, "wb") as f:
                        f.write(r.content)
                    return destino, start_sec
            except Exception:
                pass
    raise RuntimeError("No se pudo descargar ninguna marcha libre de derechos.")


def _recortar_logo_circular(img_pil: Image.Image, size: int = 92) -> Image.Image:
    im = img_pil.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size, size), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(im, (0, 0), mask)
    return out


def _obtener_logo_corporativo_pil() -> Image.Image | None:
    try:
        r = drive_svc.files().list(
            q="(name = 'logo_corporativo_fijo.jpeg' or name = 'logo_corporativo_fijo.png' or name = 'logo.png') and trashed = false",
            pageSize=3, fields="files(id, name)", includeItemsFromAllDrives=True, supportsAllDrives=True
        ).execute()
        files = r.get("files") or []
        if files:
            b = descargar_drive_por_id(files[0]["id"])
            if b:
                return Image.open(io.BytesIO(b)).convert("RGBA")
    except Exception:
        pass

    try:
        r_fold = drive_svc.files().list(
            q="name = 'IMAGENES STORYS' and mimeType = 'application/vnd.google-apps.folder' and trashed = false",
            pageSize=1, fields="files(id)", includeItemsFromAllDrives=True, supportsAllDrives=True
        ).execute()
        folders = r_fold.get("files") or []
        target_f = folders[0]["id"] if folders else FOTOTECA_FOLDER_ID
        r_img = drive_svc.files().list(
            q=f"'{target_f}' in parents and (name contains 'logo' or name contains 'escudo' or name contains 'lcm') and trashed = false",
            pageSize=3, fields="files(id, name)", includeItemsFromAllDrives=True, supportsAllDrives=True
        ).execute()
        for f_img in (r_img.get("files") or []):
            b = descargar_drive_por_id(f_img["id"])
            if b:
                return Image.open(io.BytesIO(b)).convert("RGBA")
    except Exception:
        pass

    try:
        r = drive_svc.files().list(
            q="(name contains 'logo_corporativo' or name contains 'extra_logo') and trashed = false",
            pageSize=3, fields="files(id, name)", includeItemsFromAllDrives=True, supportsAllDrives=True
        ).execute()
        for f_img in (r.get("files") or []):
            b = descargar_drive_por_id(f_img["id"])
            if b:
                return Image.open(io.BytesIO(b)).convert("RGBA")
    except Exception:
        pass
    return None


def descargar_drive_por_id(file_id: str) -> bytes:
    if not file_id:
        return b""
    try:
        fh = io.BytesIO()
        req = drive_svc.files().get_media(fileId=file_id, supportsAllDrives=True)
        downloader = MediaIoBaseDownload(fh, req)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        data = fh.getvalue()
        if data and len(data) > 300:
            return data
    except Exception as e_sa:
        print(f"   [Aviso descarga SA Drive {file_id}] {e_sa}")

    s = cffi_requests.Session(impersonate="chrome")
    for url in (
        f"https://drive.google.com/uc?export=download&id={file_id}",
        f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t",
        f"https://lh3.googleusercontent.com/d/{file_id}=s2400",
    ):
        try:
            r = s.get(url, timeout=25)
            if r.status_code == 200 and len(r.content) > 300 and "text/html" not in (r.headers.get("content-type") or "").lower():
                return r.content
        except Exception:
            pass
    return b""


def listar_fotos_disponibles_fototeca(folder_id: str, ids_usados: set) -> list[dict]:
    out = []
    palabras_excluidas = ("logo", "escudo", "marca", "watermark", "lcm", "cover", "portada")
    try:
        pt = None
        while True:
            r = drive_svc.files().list(
                q=f"'{folder_id}' in parents and trashed = false",
                pageSize=100, pageToken=pt, fields="nextPageToken, files(id, name, mimeType)",
                includeItemsFromAllDrives=True, supportsAllDrives=True
            ).execute()
            for f in r.get("files", []):
                fid = str(f.get("id") or "").strip()
                nom = str(f.get("name") or "").strip()
                nom_l = nom.lower()
                mime = str(f.get("mimeType") or "").lower()
                ext = os.path.splitext(nom_l)[1]

                if any(p in nom_l for p in palabras_excluidas):
                    continue
                if "image" in mime or ext in (".jpg", ".jpeg", ".png", ".webp", ".jfif"):
                    if fid.lower() not in ids_usados and nom_l not in ids_usados:
                        out.append({"id": fid, "nombre": nom, "mime": mime})
            pt = r.get("nextPageToken")
            if not pt or len(out) >= 100:
                break
    except Exception as e:
        print(f"   [Aviso listar fototeca Drive] {e}")
    out.sort(key=lambda x: x["nombre"].lower())
    return out


def _analizar_contexto_foto_vision(img_pil: Image.Image) -> str:
    try:
        buf = io.BytesIO()
        img_pil.convert("RGB").resize((768, 768), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=80)
        p = "Foto histórica de la Semana Santa de Murcia capital. Responde en MÁXIMO 5 PALABRAS qué cofradía, templo o paso se aprecia (ej: 'Cofradía de Jesús • Años 50' o 'Paso de la Santa Cena'). Si no se distingue con certeza, responde 'Archivo Histórico de Murcia'."
        for k in GEMINI_KEYS[:2]:
            try:
                client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=14_000))
                resp = client.models.generate_content(
                    model=MODELOS_GEMINI[0],
                    contents=[types.Part.from_bytes(data=buf.getvalue(), mime_type="image/jpeg"), p]
                )
                txt = (resp.text or "").strip()
                if txt and len(txt) <= 50 and "no puedo" not in txt.lower():
                    return re.sub(r"[*_#\[\]\"]", "", txt).strip()
            except Exception:
                pass
    except Exception:
        pass
    return "Archivo Histórico de Murcia"


def construir_story_fotografia_inedita_mp4(
    tmp_dir: str,
    img_pil: Image.Image,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
    subtitulo_contexto: str = "Archivo Histórico de Murcia"
) -> str:
    W, H = 1080, 1920
    fps = 30
    duracion = 15.0
    frames_total = int(round(duracion * fps))

    src = img_pil.convert("RGB")
    rw, rh = src.size
    ratio_src, ratio_dst = rw / max(1, rh), W / H
    if ratio_src >= ratio_dst:
        nh = int(round(H * 1.45))
        nw = int(round(nh * ratio_src))
    else:
        nw = int(round(W * 1.45))
        nh = int(round(nw / ratio_src))
    hi_res = src.resize((nw, nh), Image.Resampling.LANCZOS)
    cx, cy = (nw - int(W * 1.45)) // 2, (nh - int(H * 1.45)) // 2
    full_bleed = hi_res.crop((cx, cy, cx + int(W * 1.45), cy + int(H * 1.45)))

    arr = np.array(full_bleed, dtype=np.float32)
    h_arr = arr.shape[0]
    ys = np.arange(h_arr, dtype=np.float32)[:, None]
    top_dark = np.clip((450.0 - ys) / 450.0, 0.0, 1.0) ** 1.3 * 0.88
    bot_dark = np.clip((ys - (h_arr - 620.0)) / 620.0, 0.0, 1.0) ** 1.2 * 0.90
    dark = np.clip(np.maximum(top_dark, bot_dark), 0.0, 0.93)[:, :, None]
    comp = arr * (1.0 - dark) + np.array([16.0, 9.0, 9.0], dtype=np.float32) * dark
    bg_pil = Image.fromarray(np.clip(comp, 0, 255).astype(np.uint8))

    bg_path = os.path.join(tmp_dir, "foto_bg_hires.jpg")
    bg_pil.save(bg_path, quality=94)

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    f_top = cargar_fuente(FONT_SERIF_BOLD, 21)
    f_titulo = cargar_fuente(FONT_SERIF_BOLD, 46)
    f_sub = cargar_fuente(FONT_SERIF_ITALIC, 24)
    f_pie = cargar_fuente(FONT_SERIF_BOLD, 22)
    f_pie_sub = cargar_fuente(FONT_SERIF_ITALIC, 18)

    draw.rectangle([(32, 32), (W - 32, H - 32)], outline=(212, 175, 55, 130), width=2)
    draw.text((W // 2, 115), "L A S   C O R R E L A T I V A S   M U R C I A N A S", fill=(212, 175, 55, 245), font=f_top, anchor="mm")
    draw.line([(310, 142), (770, 142)], fill=(212, 175, 55, 160), width=2)

    tit_texto = "Imágenes de nuestro pasado"
    draw.text((W // 2 + 3, 203), tit_texto, fill=(0, 0, 0, 220), font=f_titulo, anchor="mm")
    draw.text((W // 2, 200), tit_texto, fill=(245, 240, 230, 255), font=f_titulo, anchor="mm")

    if subtitulo_contexto:
        sub_t = subtitulo_contexto[:45]
        draw.text((W // 2 + 1, 256), sub_t, fill=(0, 0, 0, 200), font=f_sub, anchor="mm")
        draw.text((W // 2, 255), sub_t, fill=(229, 216, 191, 245), font=f_sub, anchor="mm")

    logo_img = _obtener_logo_corporativo_pil()
    box_w, box_h = 540, 120
    bx1 = (W - box_w) // 2
    by1 = 1715
    draw.rounded_rectangle([(bx1, by1), (bx1 + box_w, by1 + box_h)], radius=22, fill=(18, 9, 9, 230), outline=(212, 175, 55, 230), width=2)

    if logo_img is not None:
        logo_circ = _recortar_logo_circular(logo_img, 94)
        overlay.paste(logo_circ, (bx1 + 16, by1 + 13), logo_circ)
        text_start_x = bx1 + 128
    else:
        text_start_x = bx1 + 26

    draw.text((text_start_x, by1 + 45), "@lascorrelativasmurcianas", fill=(212, 175, 55, 255), font=f_pie, anchor="lm")
    draw.text((text_start_x, by1 + 78), "Fototeca Histórica de Murcia", fill=(244, 239, 230, 230), font=f_pie_sub, anchor="lm")

    ov_path = os.path.join(tmp_dir, "foto_overlay.png")
    overlay.save(ov_path)

    zp = f"z='1.0+0.07*(on/{frames_total})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*(0.48+0.02*cos(on/100))'"
    vf = f"[0:v]scale=1620:2880,zoompan={zp}:d={frames_total}:s=1080x1920:fps={fps}[zoomed];[zoomed][1:v]overlay=0:0,format=yuv420p[vout]"

    fade_out_st = max(0.5, duracion - 2.5)
    af = f"[2:a]aresample=48000,atrim=0:{duracion:.2f},afade=t=in:st=0:d=1.2,afade=t=out:st={fade_out_st:.2f}:d=2.5,volume=0.32[aout]"

    inputs = ["-loop", "1", "-i", bg_path, "-i", ov_path, "-ss", str(marcha_start), "-i", audio_marcha]
    cmd = [
        "ffmpeg", "-y", *inputs,
        "-filter_complex", f"{vf};{af}",
        "-map", "[vout]", "-map", "[aout]",
        "-t", f"{duracion:.2f}", "-r", str(fps),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
        "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart",
        out_mp4,
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return out_mp4


def elegir_post_y_hora_con_agentes():
    metricas = leer_hoja("Metricas_Posts_IG")
    if len(metricas) <= 1:
        raise RuntimeError("No hay datos en 'Metricas_Posts_IG'.")
    auditoria = leer_hoja("Auditoria_IG")
    aud_resumen = "\n".join([" | ".join(r[:4]) for r in auditoria[:20]])

    asegurar_pestana("Historial_Historias_IG", ["ID_Post", "Fecha_Programada", "Titulo", "Estrategia", "Views_Story", "Reach_Story", "Shares_Story", "ID_Story_Meta"])
    hist_rows = leer_hoja("Historial_Historias_IG")
    recientes_ids = {r[0] for r in hist_rows[1:][-12:] if r}

    candidatos = [
        {"id": r[0], "fecha": r[1] if len(r) > 1 else "", "formato": r[4] if len(r) > 4 else "", "views": r[5] if len(r) > 5 else "0", "reach": r[6] if len(r) > 6 else "0", "saved": r[7] if len(r) > 7 else "0", "shares": r[8] if len(r) > 8 else "0", "tasa_guardado_pct": r[12] if len(r) > 12 else "0", "gancho": r[17] if len(r) > 17 else ""}
        for r in metricas[1:] if r and r[0] and r[0] not in recientes_ids
    ] or [{"id": r[0], "fecha": r[1], "tasa_guardado_pct": r[12], "gancho": r[17]} for r in metricas[1:] if r and r[0]]

    ahora_es = datetime.now(TZ_ES)
    prompt = (
        f"Eres el Director de Estrategia de @lascorrelativasmurcianas. Hoy es {ahora_es.strftime('%A %d/%m/%Y %H:%M')}.\n"
        f"AUDITORÍA:\n{aud_resumen}\nCANDIDATAS:\n{json.dumps(candidatos[:30], ensure_ascii=False)}\n"
        "Elige LA MEJOR publicación para rescatar hoy en HISTORIA y la MEJOR HORA HOY en España (HH:MM entre 10:00 y 22:30).\n"
        "Devuelve SOLO JSON: {\"post_id\": \"...\", \"estrategia\": \"...\", \"hora_es\": \"HH:MM\", \"etiqueta_superior\": \"MAX 4 PALABRAS\"}"
    )
    dec = llamar_ia_json(prompt)
    if not dec or not dec.get("post_id"):
        mejor = sorted(candidatos, key=lambda x: float(str(x.get("tasa_guardado_pct", 0)).replace(",", ".") or 0), reverse=True)[0]
        dec = {"post_id": mejor["id"], "estrategia": "Rescate por Tasa de Guardados", "hora_es": "20:30", "etiqueta_superior": "ARCHIVO HISTÓRICO"}
    return dec


def descargar_post_y_caption(post_id: str) -> tuple[list[Image.Image], str, str]:
    global META_GRAPH_VERSION
    META_GRAPH_VERSION = meta_api.resolver_version_meta(META_IG_ID, META_TOKEN, sheets_svc, SHEET_ID)
    r = cffi_requests.get(
        meta_api.meta_url(post_id, META_GRAPH_VERSION),
        params={"fields": "id,caption,timestamp,media_type,media_url,thumbnail_url,children{media_type,media_url,thumbnail_url}", "access_token": META_TOKEN},
        timeout=20,
    ).json()
    if meta_api.es_error_version_obsoleta(r):
        META_GRAPH_VERSION = meta_api.resolver_version_meta(META_IG_ID, META_TOKEN, sheets_svc, SHEET_ID, forzar_probe=True)
        r = cffi_requests.get(
            meta_api.meta_url(post_id, META_GRAPH_VERSION),
            params={"fields": "id,caption,timestamp,media_type,media_url,thumbnail_url,children{media_type,media_url,thumbnail_url}", "access_token": META_TOKEN},
            timeout=20,
        ).json()
    if "error" in r:
        raise RuntimeError(f"Error leyendo post {post_id}: {r['error']}")

    caption = (r.get("caption") or "").strip()
    post_fecha_es = ""
    if r.get("timestamp"):
        try:
            dt = datetime.strptime(r["timestamp"], "%Y-%m-%dT%H:%M:%S%z").astimezone(TZ_ES)
            post_fecha_es = dt.strftime("%d/%m/%Y")
        except Exception:
            pass

    urls_img = []
    if r.get("children") and r["children"].get("data"):
        hijos = r["children"]["data"]
        indices = [0] + ([1] if len(hijos) >= 3 else []) + ([len(hijos) // 2] if len(hijos) >= 5 else []) + ([len(hijos) - 1] if len(hijos) >= 2 else [])
        for i in dict.fromkeys(indices):
            h = hijos[i]
            u = h.get("thumbnail_url") if h.get("media_type") == "VIDEO" else h.get("media_url")
            if u:
                urls_img.append(u)
    else:
        u = r.get("thumbnail_url") if r.get("media_type") == "VIDEO" else r.get("media_url")
        if u:
            urls_img.append(u)

    imagenes = []
    for u in urls_img[:4]:
        resp = requests.get(u, timeout=20)
        if resp.status_code == 200 and len(resp.content) > 2000:
            imagenes.append(Image.open(io.BytesIO(resp.content)).convert("RGBA"))
    if not imagenes:
        raise RuntimeError(f"No se pudieron descargar imágenes del post {post_id}.")
    return imagenes, caption, post_fecha_es


def redactar_y_verificar_guion_cliffhanger(caption_post: str, post_fecha_es: str, ahora_es: datetime) -> dict:
    ctx_temp = contexto_temporal_y_liturgico(caption_post, post_fecha_es, ahora_es)
    mapa_aud = _leer_mapa_auditoria()
    ganchos_top = mapa_aud.get("Qué funciona en tus Top 5", "") + "\n" + mapa_aud.get("5 Ganchos listos para usar", "")

    prompt_red = f"""Eres el Director Editorial de 'Las Correlativas Murcianas' (perfil cofrade e histórico de Murcia capital).
{ctx_temp}
{LEXICO_MURCIANO_REGLA}

Patrones que funcionan en tu perfil según Auditoría real:
{ganchos_top[:700]}

Caption del post en nuestro muro:
---
{caption_post[:2200]}
---

TAREA — DECIDE LA DENSIDAD IDEAL Y CREA UN GANCHO REAL:
1. Analiza cuánta sustancia histórica tiene este documento y decide 'profundidad':
   - "BREVE_IMPACTO" (45-55 palabras habladas, ~17s): cuando es una noticia directa con 1 dato sorprendente.
   - "CRONICA_RICA" (68-85 palabras habladas, ~26-34s): cuando el documento trae nombres, cifras, anécdotas o contexto de hemeroteca.
2. 'titular_historia': GANCHO FUERTE y directo en MÁXIMO 8 palabras.
3. 'subtitulo_historia': contexto real (ej: "La Verdad • 14 de abril de 1924", máx 7 palabras).
4. 'datos_pantalla': lista de 2 o 3 bloques breves (15-24 palabras cada uno) con hechos concretos/citas « » del archivo sin desvelar el desenlace.
5. 'locucion': narración documental rigurosa cerrando con invitación clara a tocar arriba para leer el documento completo en el muro.

Devuelve SOLO JSON:
{{
  "profundidad": "BREVE_IMPACTO" | "CRONICA_RICA",
  "titular_historia": "...",
  "subtitulo_historia": "...",
  "datos_pantalla": ["Dato concreto 1...", "Dato concreto 2..."],
  "locucion": "..."
}}"""

    d = llamar_ia_json(prompt_red, preferir_groq=False) or {
        "profundidad": "CRONICA_RICA",
        "titular_historia": "El documento olvidado que explica esta cofradía",
        "subtitulo_historia": "Hemeroteca Histórica de Murcia",
        "datos_pantalla": ["Un testimonio conservado en nuestra hemeroteca murciana.", "Consulta el facsímil original completo en el muro."],
        "locucion": "Este documento de la hemeroteca murciana guarda detalles poco conocidos sobre nuestra Semana Santa. Nombres propios, acuerdos y una crónica íntegra que ya puedes consultar junto al facsímil original en nuestro muro. Toca nuestro perfil arriba para leerlo.",
    }

    prompt_ver = f"""Eres el Verificador Supremo Temporal y de Léxico Nazareno Murciano.
{ctx_temp}
{LEXICO_MURCIANO_REGLA}
Caption original: {caption_post[:1400]}
Borrador Story generado:
{json.dumps(d, ensure_ascii=False)}

Comprueba OBLIGATORIAMENTE:
1) ¿Usa algún término impropio de Murcia capital? Cámbialo por el léxico auténtico de Murcia ('cabo de andas', 'estante', 'capuz', 'enaguas', 'sená', 'cíngulo', 'trono').
2) ¿Habla en presente/futuro como si procesiones pasadas estuvieran por venir?
Devuelve JSON corregido:
{{"aprobado": true/false, "motivo": "...", "titular_corregido": "...", "datos_pantalla_corregidos": ["..."], "locucion_corregida": "..."}}"""

    ver = llamar_ia_json(prompt_ver, preferir_groq=True)
    if ver and ver.get("aprobado") is False and ver.get("locucion_corregida"):
        d["titular_historia"] = ver.get("titular_corregido") or d["titular_historia"]
        if isinstance(ver.get("datos_pantalla_corregidos"), list) and ver["datos_pantalla_corregidos"]:
            d["datos_pantalla"] = ver["datos_pantalla_corregidos"]
        d["locucion"] = ver["locucion_corregida"]

    loc = _sanear_palabros_murcia(re.sub(r"\s+", " ", re.sub(r"[*_#\[\]@]", "", str(d.get("locucion", "")))).strip())
    tit = _sanear_palabros_murcia(re.sub(r"[*_#\[\]]", "", str(d.get("titular_historia", "Hallazgo en nuestro archivo"))).strip())
    sub = _sanear_palabros_murcia(re.sub(r"[*_#\[\]]", "", str(d.get("subtitulo_historia", "Archivo de Murcia"))).strip())
    datos_p = [_sanear_palabros_murcia(re.sub(r"[*_#\[\]]", "", str(x)).strip()) for x in (d.get("datos_pantalla") or []) if str(x).strip()]
    prof = str(d.get("profundidad") or "CRONICA_RICA").upper()
    return {"profundidad": prof, "titular_historia": tit, "subtitulo_historia": sub, "datos_pantalla": datos_p, "locucion": loc}


def _formato_tiempo_srt(segundos: float) -> str:
    ms_total = max(0, int(round(segundos * 1000)))
    return f"{ms_total//3600000:02d}:{(ms_total%3600000)//60000:02d}:{(ms_total%60000)//1000:02d},{ms_total%1000:03d}"


def obtener_duracion_audio(path_audio: str) -> float:
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path_audio]).decode().strip())


def _guardar_bytes_audio_a_mp3(audio_bytes: bytes, path_mp3: str):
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
    try:
        os.remove(path_wav)
    except Exception:
        pass


def _sintetizar_gemini_tts(texto: str, path_mp3: str) -> bool:
    estilo_doc = "Mature adult male Spanish documentary narrator from Spain (Castilian accent). Deep warm baritone voice, clear solemn pacing."
    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options={"api_version": "v1beta", "timeout": 45_000})
        for mod in MODELOS_GEMINI_TTS:
            try:
                sc = types.SpeechConfig(voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")), language_code="es-ES")
                resp = client.models.generate_content(
                    model=mod,
                    contents=[{"role": "user", "parts": [{"text": texto, "speech_metadata": {"style": estilo_doc}}]}],
                    config=types.GenerateContentConfig(response_modalities=["AUDIO"], speech_config=sc),
                )
                for cand in (getattr(resp, "candidates", None) or []):
                    for part in (getattr(getattr(cand, "content", None), "parts", None) or []):
                        inl = getattr(part, "inline_data", None)
                        if inl and getattr(inl, "data", None):
                            _guardar_bytes_audio_a_mp3(bytes(inl.data), path_mp3)
                            return True
            except Exception as e:
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    break
    return False


async def _sintetizar_edge_tts(texto: str, path_mp3: str):
    communicate = edge_tts.Communicate(texto, VOZ_NARRACION_RESPALDO, rate="-3%", pitch="-8Hz", boundary="WordBoundary")
    eventos = []
    with open(path_mp3, "wb") as f_out:
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                f_out.write(chunk["data"])
            elif chunk.get("type") in ("WordBoundary", "SentenceBoundary"):
                off, dur, txt = chunk.get("offset", 0) / 10_000_000.0, chunk.get("duration", 0) / 10_000_000.0, (chunk.get("text") or "").strip()
                if txt:
                    eventos.append((off, off + max(dur, 0.14), txt))
    return eventos


def generar_voz_y_srt(texto: str, path_mp3: str, path_srt: str) -> float:
    ok_gemini = False
    try:
        ok_gemini = _sintetizar_gemini_tts(texto, path_mp3)
    except Exception:
        ok_gemini = False

    eventos = []
    if ok_gemini:
        print("   -> Voz Story generada con Gemini TTS (Charon documental).")
        duracion = obtener_duracion_audio(path_mp3)
        palabras = [w for w in texto.split() if w.strip()]
        pesos = [max(2.0, float(len(w)) + (1.3 if w.endswith((".", "!", "?")) else (0.7 if w.endswith((",", ";", ":")) else 0.0))) for w in palabras]
        tot = sum(pesos) or 1.0
        cur_t = 0.05
        for w, p in zip(palabras, pesos):
            dw = max(0.08, (duracion - 0.1) * (p / tot))
            eventos.append((cur_t, cur_t + dw, w))
            cur_t += dw
    else:
        print("   -> Voz Story generada con EdgeTTS (Álvaro documental).")
        eventos = asyncio.run(_sintetizar_edge_tts(texto, path_mp3))
        duracion = obtener_duracion_audio(path_mp3)

    bloques, grupo = [], []
    for ev in eventos:
        grupo.append(ev)
        if len(grupo) >= 4 or ev[2].endswith((".", ",", ";", ":", "!", "?")):
            t_ini = grupo[0][0] + 0.25
            bloques.append((t_ini, max(grupo[-1][1] + 0.25, t_ini + 0.45), " ".join(g[2] for g in grupo)))
            grupo = []
    if grupo:
        bloques.append((grupo[0][0] + 0.25, max(grupo[-1][1] + 0.25, duracion + 0.25), " ".join(g[2] for g in grupo)))
    with open(path_srt, "w", encoding="utf-8") as f_srt:
        for i, (ini, fin, txt) in enumerate(bloques, 1):
            f_srt.write(f"{i}\n{_formato_tiempo_srt(ini)} --> {_formato_tiempo_srt(fin)}\n{txt}\n\n")
    return duracion


def envolver_texto(draw: ImageDraw.ImageDraw, texto: str, fuente, max_w: int, max_lineas: int = 2) -> list[str]:
    lineas, actual = [], ""
    for p in (texto or "").split():
        prueba = f"{actual} {p}".strip()
        if draw.textbbox((0, 0), prueba, font=fuente)[2] <= max_w or not actual:
            actual = prueba
        else:
            lineas.append(actual)
            actual = p
    if actual:
        lineas.append(actual)
    return lineas[:max_lineas]


def _preparar_fondo_fullbleed(img_pil: Image.Image) -> Image.Image:
    W, H = 1080, 1920
    src = img_pil.convert("RGB")
    rw, rh = src.size
    ratio_src, ratio_dst = rw / max(1, rh), W / H
    if ratio_src >= ratio_dst:
        nh = H
        nw = int(round(nh * ratio_src))
    else:
        nw = W
        nh = int(round(nw / ratio_src))
    scaled = src.resize((nw, nh), Image.Resampling.LANCZOS)
    cx, cy = (nw - W) // 2, (nh - H) // 2
    full = scaled.crop((cx, cy, cx + W, cy + H))

    arr = np.array(full, dtype=np.float32) * np.array([1.0, 0.96, 0.91], dtype=np.float32)
    ys = np.arange(H, dtype=np.float32)[:, None]
    top_dark = np.clip((600.0 - ys) / 600.0, 0.0, 1.0) ** 1.3 * 0.88
    bot_dark = np.clip((ys - 1080.0) / 840.0, 0.0, 1.0) ** 1.2 * 0.92
    dark = np.clip(np.maximum(np.maximum(top_dark, bot_dark), 0.14), 0.0, 0.93)[:, :, None]
    comp = arr * (1.0 - dark) + np.array([22.0, 11.0, 10.0], dtype=np.float32) * dark
    return Image.fromarray(np.clip(comp, 0, 255).astype(np.uint8)).convert("RGBA")


def _dibujar_capa_editorial_fullbleed(etiqueta: str, titular: str, subtitulo: str, dato_escena: str, slide_idx: int, total_slides: int) -> Image.Image:
    W, H = 1080, 1920
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)

    f_kicker = cargar_fuente(FONT_SERIF_BOLD, 21)
    f_tit = cargar_fuente(FONT_SERIF_BOLD, 46)
    f_sub = cargar_fuente(FONT_SERIF_ITALIC, 25)
    f_dato = cargar_fuente(FONT_SERIF_ITALIC, 26)
    f_cta = cargar_fuente(FONT_SERIF_BOLD, 23)
    f_cta_sub = cargar_fuente(FONT_SERIF_ITALIC, 20)

    draw.rectangle([(34, 34), (1046, 1886)], outline=(212, 175, 55, 130), width=2)
    draw.text((540, 1632), "CRÓNICA Y FACSÍMIL ORIGINAL EN EL MURO", fill=(244, 239, 230, 255), font=f_cta, anchor="mm")
    draw.line([(310, 248), (770, 248)], fill=(212, 175, 55, 165), width=2)

    yt = 292
    for lin in envolver_texto(draw, titular, f_tit, 930, max_lineas=2):
        draw.text((542, yt + 3), lin, fill=(10, 5, 4, 215), font=f_tit, anchor="mm")
        draw.text((540, yt), lin, fill=(244, 239, 230, 255), font=f_tit, anchor="mm")
        yt += 56
    draw.text((540, yt + 14), subtitulo[:54], fill=(229, 216, 191, 235), font=f_sub, anchor="mm")

    if dato_escena:
        lineas_d = envolver_texto(draw, dato_escena, f_dato, 840, max_lineas=3)
        alto_box = 42 + len(lineas_d) * 36
        y_box_bot = 1545
        y_box_top = y_box_bot - alto_box
        draw.rounded_rectangle([(84, y_box_top), (996, y_box_bot)], radius=10, fill=(24, 12, 11, 210), outline=(212, 175, 55, 155), width=1)
        yd = y_box_top + 26
        for ld in lineas_d:
            draw.text((540, yd), ld, fill=(244, 239, 230, 250), font=f_dato, anchor="mm")
            yd += 36

    draw.rounded_rectangle([(120, 1595), (960, 1705)], radius=12, fill=(106, 27, 26, 230), outline=(212, 175, 55, 220), width=2)
    draw.text((540, 1632), "CRÓNICA Y FACSIMIL ORIGINAL EN EL MURO", fill=(244, 239, 230, 255), font=f_cta, anchor="mm")
    draw.text((540, 1672), "Toca @lascorrelativasmurcianas arriba para leerlo completo", fill=(255, 218, 138, 245), font=f_cta_sub, anchor="mm")

    if total_slides > 1:
        ancho_seg, gap = 120, 12
        sx = (W - (total_slides * ancho_seg + (total_slides - 1) * gap)) // 2
        for i in range(total_slides):
            col_b = (212, 175, 55, 245) if i == slide_idx else (244, 239, 230, 75)
            draw.rectangle([(sx + i * (ancho_seg + gap), 1742), (sx + i * (ancho_seg + gap) + ancho_seg, 1747)], fill=col_b)

    return ov


def construir_story_pro_mp4(tmp_dir, imagenes, etiqueta, titular, subtitulo, datos_pantalla, path_voz, path_srt, dur_voz, audio_marcha, marcha_start, out_mp4):
    dur_total = min(38.0, max(14.5, dur_voz + 1.8))
    n = len(imagenes)
    trans_dur = 0.45 if n > 1 else 0.0
    dur_clip = max(3.0, (dur_total + (n - 1) * trans_dur) / n)
    frames_clip = int(round(dur_clip * 30))

    clips = []
    for idx, im in enumerate(imagenes):
        fondo_full = _preparar_fondo_fullbleed(im).convert("RGB")
        dato_esc = datos_pantalla[idx] if idx < len(datos_pantalla) else (datos_pantalla[-1] if datos_pantalla else "")
        capa_txt = _dibujar_capa_editorial_fullbleed(etiqueta, titular, subtitulo, dato_esc, idx, n)

        bg_p = os.path.join(tmp_dir, f"st_bg_{idx:02d}.jpg")
        ov_p = os.path.join(tmp_dir, f"st_ov_{idx:02d}.png")
        fondo_full.save(bg_p, quality=94)
        capa_txt.save(ov_p)

        zp = f"z='1.0+0.12*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.45'" if idx % 2 == 0 else f"z='1.12-0.10*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.52'"
        clip_p = os.path.join(tmp_dir, f"st_clip_{idx:02d}.mp4")
        vf_clip = f"[0:v]scale=1620:2880,zoompan={zp}:d={frames_clip}:s=1080x1920:fps=30[bg];[bg][1:v]overlay=0:0,format=yuv420p[v]"
        subprocess.run(["ffmpeg", "-y", "-loop", "1", "-i", bg_p, "-i", ov_p, "-filter_complex", vf_clip, "-map", "[v]", "-t", f"{dur_clip:.3f}", "-r", "30", "-c:v", "libx264", "-preset", "fast", "-crf", "23", clip_p], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        clips.append(clip_p)

    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F4EFE6,BackColour=&H99160B0A,BorderStyle=4,Outline=0,Shadow=0,MarginV=245,Alignment=2"
    inputs = []
    for c in clips:
        inputs.extend(["-i", c])
    inputs.extend(["-i", path_voz, "-ss", str(marcha_start), "-i", audio_marcha])

    if len(clips) == 1:
        filter_v = f"[0:v]subtitles='{srt_esc}':force_style='{estilo}'[vout]"
    else:
        partes = [f"[{i}:v]settb=AVTB[s{i}]" for i in range(len(clips))]
        prev = "s0"
        for k in range(len(clips) - 1):
            offset = max(0.2, (k + 1) * dur_clip - (k + 1) * trans_dur)
            out_lbl = f"xf{k}"
            partes.append(f"[{prev}][s{k + 1}]xfade=transition=dissolve:duration={trans_dur:.2f}:offset={offset:.3f}[{out_lbl}]")
            prev = out_lbl
        partes.append(f"[{prev}]subtitles='{srt_esc}':force_style='{estilo}'[vout]")
        filter_v = ";".join(partes)

    idx_v, idx_m = len(clips), len(clips) + 1
    filter_a = f"[{idx_v}:a]adelay=250|250,aresample=48000,volume=1.35[voz];[{idx_m}:a]aresample=48000,atrim=0:{dur_total:.2f},afade=t=in:st=0:d=0.8,afade=t=out:st={dur_total-1.4:.2f}:d=1.4,volume=0.22[mar];[voz][mar]amix=inputs=2:duration=longest:dropout_transition=2,volume=1.6[aout]"
    subprocess.run(["ffmpeg", "-y"] + inputs + ["-filter_complex", f"{filter_v};{filter_a}", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", "30", "-c:v", "libx264", "-crf", "24", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", out_mp4], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def subir_story_drive(mp4_bytes: bytes, filename: str) -> dict:
    if not DRIVE_UPLOAD_URL:
        raise RuntimeError("Falta DRIVE_UPLOAD_URL en GitHub Secrets.")
    payload = {
        "folderId": DRIVE_FOLDER_ID or "HISTORIAS_IG",
        "fileName": filename,
        "mimeType": "video/mp4",
        "fileBase64": base64.b64encode(mp4_bytes).decode("utf-8"),
        **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {}),
    }
    r = requests.post(DRIVE_UPLOAD_URL, json=payload, allow_redirects=False, timeout=(15, 90))
    if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
        for intento in range(3):
            time.sleep(1.2 + intento * 1.0)
            r_echo = requests.get(r.headers["Location"], timeout=20)
            if r_echo.status_code == 200 and r_echo.text.strip().startswith("{"):
                return r_echo.json()
    elif r.status_code == 200 and r.text.strip().startswith("{"):
        return r.json()

    time.sleep(2.0)
    r_find = requests.get(
        DRIVE_UPLOAD_URL,
        params={"buscarArchivo": filename, "folderId": DRIVE_FOLDER_ID or "", **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {})},
        timeout=20,
    )
    if r_find.status_code == 200 and r_find.text.strip().startswith("{"):
        data_find = r_find.json()
        if data_find.get("id"):
            return data_find
    raise RuntimeError(f"Error subiendo Story a Drive (HTTP {r.status_code}).")


def determinar_turno_story() -> str:
    if MODO_STORY == "foto":
        return "FOTOTECA"
    if MODO_STORY == "normal":
        return "NORMAL"
    hist_rows = leer_hoja("Historial_Historias_IG")
    if len(hist_rows) <= 1:
        return "FOTOTECA"
    for r in reversed(hist_rows[1:]):
        c0 = str(r[0] if len(r) > 0 else "").strip()
        c3 = str(r[3] if len(r) > 3 else "").strip().upper()
        if c0 == "STORY_IG" or "CAPTURA" in c3:
            continue
        if c0.startswith("FOTO_") or "FOTOTECA" in c3:
            return "NORMAL"
        return "FOTOTECA"
    return "FOTOTECA"


def main():
    print("==================================================")
    print("  CURADOR DE HISTORIAS DUAL (FOTOTECA + RESCATE MURO)")
    print("==================================================")
    ahora_check = datetime.now(TZ_ES)
    autorizado, motivo_aut = comprobar_autorizacion_especialistas_ig(ahora_check)
    if not autorizado:
        print(f"⏸️ [DECISIÓN DE ESPECIALISTAS IG] Hoy NO se crea Story: {motivo_aut}")
        return
    print(f"✓ [ESPECIALISTAS IG AUTORIZAN STORY HOY] {motivo_aut}")

    modo_turno = determinar_turno_story()
    print(f"-> Turno de Story para hoy: [{modo_turno}]")

    asegurar_pestana("Historial_Historias_IG", ["ID_Post", "Fecha_Programada", "Titulo", "Estrategia", "Views_Story", "Reach_Story", "Shares_Story", "ID_Story_Meta"])
    asegurar_pestana("Programadas_IG", ["ID_Publicacion", "Cofradia", "Fecha_Programada", "Hora_Programada", "Timestamp_ISO", "Drive_Folder_Id", "File_IDs_JSON", "Caption", "Estado", "Resultado_IG", "Colaboradores", "Bloqueado", "Resultado_FB", "Limpieza_Drive"])

    hist_rows = leer_hoja("Historial_Historias_IG")
    fotos_ya_usadas = set()
    for r in hist_rows[1:]:
        if len(r) >= 1 and r[0]:
            c0 = str(r[0]).strip()
            fotos_ya_usadas.add(c0.lower())
            if c0.upper().startswith("FOTO_"):
                fotos_ya_usadas.add(c0[5:].strip().lower())
        if len(r) >= 3 and r[2]:
            tit = str(r[2]).strip()
            fotos_ya_usadas.add(tit.lower())
            if ":" in tit:
                fotos_ya_usadas.add(tit.split(":", 1)[-1].strip().lower())

    ahora_es = datetime.now(TZ_ES)
    decision_aud = elegir_post_y_hora_con_agentes()
    hh, mm = 20, 30
    m_h = re.match(r"(\d{1,2}):(\d{2})", str(decision_aud.get("hora_es", "20:30")))
    if m_h:
        hh, mm = int(m_h.group(1)), int(m_h.group(2))
    dt_prog = ahora_es.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if dt_prog <= ahora_es + timedelta(minutes=10):
        dt_prog = ahora_es + timedelta(minutes=20)
    iso_utc = dt_prog.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    if modo_turno == "FOTOTECA":
        print(f"-> Buscando fotografías inéditas en Drive (Carpeta {FOTOTECA_FOLDER_ID})...")
        candidatas = listar_fotos_disponibles_fototeca(FOTOTECA_FOLDER_ID, fotos_ya_usadas)
        if not candidatas:
            print("   ⚠️ No quedan fotografías inéditas sin usar en la carpeta; alternando a Story normal de rescate.")
            modo_turno = "NORMAL"
        else:
            foto_sel = candidatas[0]
            print(f"   ✓ Fotografía inédita elegida: {foto_sel['nombre']} (ID: {foto_sel['id']})")
            b_foto = descargar_drive_por_id(foto_sel["id"])
            if not b_foto:
                raise RuntimeError(f"No se pudo descargar la foto {foto_sel['nombre']} de Drive.")

            img_pil = Image.open(io.BytesIO(b_foto))
            subtitulo = _analizar_contexto_foto_vision(img_pil)
            print(f"   ✓ Subtítulo detectado: {subtitulo}")

            with tempfile.TemporaryDirectory() as tmp_dir:
                audio_marcha, start_sec = obtener_audio_marcha(tmp_dir)
                nombre_mp4 = f"story_foto_{int(time.time())}.mp4"
                out_mp4 = os.path.join(tmp_dir, nombre_mp4)

                construir_story_fotografia_inedita_mp4(
                    tmp_dir, img_pil, audio_marcha, start_sec, out_mp4, subtitulo_contexto=subtitulo
                )

                with open(out_mp4, "rb") as f_vid:
                    res_drive = subir_story_drive(f_vid.read(), nombre_mp4)
                file_id = res_drive.get("id", "")
                if not file_id:
                    raise RuntimeError("No se obtuvo el File ID de Drive tras subir la Story de fotografía.")

            id_prog = f"STORY_FOTO_{int(time.time() * 1000)}"
            titulo_cola = f"📱 STORY: Imágenes de nuestro pasado ({subtitulo[:35]})"
            sello_rigor = "RIGOR_VERIFICADO_OK: Story Fototeca Inédita (sin locución, marcha solemne, 15s)."

            sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID,
                range="'Programadas_IG'!A:N",
                valueInputOption="RAW",
                body={"values": [[
                    id_prog, titulo_cola, dt_prog.strftime("%d/%m/%Y"), dt_prog.strftime("%H:%M:%S"), iso_utc,
                    DRIVE_FOLDER_ID or "", json.dumps({"tipo": "STORY", "videoFileId": file_id}),
                    "Fototeca Histórica • Imágenes de nuestro pasado", "PROGRAMADO", "", "", "", sello_rigor, ""
                ]]},
            ).execute()

            sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID, range="'Historial_Historias_IG'!A:D",
                valueInputOption="RAW",
                body={"values": [[
                    f"FOTO_{foto_sel['id']}",
                    dt_prog.strftime("%d/%m/%Y %H:%M"),
                    f"Imágenes de nuestro pasado: {foto_sel['nombre']}",
                    "FOTOTECA_HISTORICA"
                ]]},
            ).execute()
            print(f"-> [PROGRAMADO FOTOTECA] Story agendada para {dt_prog.strftime('%d/%m/%Y %H:%M')} (ES) con la foto {foto_sel['nombre']}.")
            return

    post_id = decision_aud["post_id"]
    with tempfile.TemporaryDirectory() as tmp_dir:
        imagenes, caption_post, post_fecha_es = descargar_post_y_caption(post_id)
        guion = redactar_y_verificar_guion_cliffhanger(caption_post, post_fecha_es, ahora_es)
        path_voz, path_srt = os.path.join(tmp_dir, "voz.mp3"), os.path.join(tmp_dir, "subs.srt")
        dur_voz = generar_voz_y_srt(guion["locucion"], path_voz, path_srt)
        audio_marcha, start_sec = obtener_audio_marcha(tmp_dir)
        nombre_mp4 = f"story_{int(time.time())}.mp4"
        out_mp4 = os.path.join(tmp_dir, nombre_mp4)

        construir_story_pro_mp4(
            tmp_dir, imagenes,
            decision_aud.get("etiqueta_superior", "ARCHIVO HISTÓRICO"),
            guion["titular_historia"], guion["subtitulo_historia"], guion["datos_pantalla"],
            path_voz, path_srt, dur_voz, audio_marcha, start_sec, out_mp4
        )

        with open(out_mp4, "rb") as f:
            res_drive = subir_story_drive(f.read(), nombre_mp4)
        file_id = res_drive.get("id", "")
        if not file_id:
            raise RuntimeError("No se obtuvo el File ID de Drive tras subir la Story.")

    id_prog = f"STORY_AUTO_{int(time.time() * 1000)}"
    titulo_cola = f"📱 STORY: {guion['titular_historia'][:40]}"
    sello_rigor = f"RIGOR_VERIFICADO_OK: Story {guion['profundidad']} 9:16 con léxico murciano verificado."

    sheets_svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID,
        range="'Programadas_IG'!A:N",
        valueInputOption="RAW",
        body={"values": [[
            id_prog, titulo_cola, dt_prog.strftime("%d/%m/%Y"), dt_prog.strftime("%H:%M:%S"), iso_utc,
            DRIVE_FOLDER_ID or "", json.dumps({"tipo": "STORY", "videoFileId": file_id}),
            decision_aud.get("estrategia", ""), "PROGRAMADO", "", "", "", sello_rigor, ""
        ]]},
    ).execute()

    sheets_svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID, range="'Historial_Historias_IG'!A:D",
        valueInputOption="RAW",
        body={"values": [[post_id, dt_prog.strftime("%d/%m/%Y %H:%M"), guion["titular_historia"], decision_aud.get("estrategia", "")]]},
    ).execute()
    print(f"-> [PROGRAMADO RESCATE] Story {guion['profundidad']} agendada para {dt_prog.strftime('%d/%m/%Y %H:%M')} (ES).")


if __name__ == "__main__":
    main()
