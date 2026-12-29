"""Curador de Historias Dual IG v4.3 (Encuadre Fotográfico Profesional + Rigor).

Novedades v4.3:
- Soluciona el recorte ciego de fotografías horizontales/descentradas:
  * Visión IA devuelve subtítulo + caja exacta del sujeto/escultura (`caja_sujeto`).
  * Fallback local OpenCV por saliencia (Sobel + Laplaciano + rostros Haar) si la IA no responde.
  * Fotos horizontales (`ratio >= 1.15`) -> MODO MARCO MUSEO: fondo atmosférico desenfocado
    1080×1920 + fotografía nítida centrada con filete dorado `#D4AF37`, mostrando la escultura
    completa con Ken Burns suave apuntado al foco real.
  * Fotos verticales/cuadradas -> MODO FULL-BLEED INTELIGENTE centrado en la escultura con
    margen protector superior (coronas, cruces y cabezas).
- Mismo encuadre inteligente aplicado en `_preparar_fondo_fullbleed` (Stories de rescate).
- Cero `Any`, cero `# type: ignore`, Python 3.12+, ruff limpio y `redactar_secretos`.
"""

from __future__ import annotations

import asyncio
import base64
import importlib
import importlib.util
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import cv2
import edge_tts
import numpy as np
import requests
from curl_cffi import requests as cffi_requests
from google import genai
from google.genai import types
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import meta_api
from ecosistema_contratos import redactar_secretos, url_publica_segura


def _mod_opcional(nombre: str) -> object | None:
    if importlib.util.find_spec(nombre) is None:
        return None
    try:
        return importlib.import_module(nombre)
    except Exception:
        return None


if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
DRIVE_FOLDER_ID = (
    RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0]
    if "folders/" in RAW_DRIVE_ID
    else RAW_DRIVE_ID
)
FOTOTECA_FOLDER_ID = os.environ.get("FOTOTECA_FOLDER_ID", "").strip() or "1iBxk5BPYGZdSQ9ne_HTAxX7lKKS4y-1E"
MODO_STORY = os.environ.get("MODO_STORY", "auto").strip().lower()

META_IG_ID = os.environ.get("META_IG_ID", "").strip()
META_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()
META_GRAPH_VERSION = os.environ.get("META_GRAPH_VERSION", "v27.0").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]


def _descubrir_modelos_tts() -> list[str]:
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "descubrir_modelos_gemini_tts", None) if ia_mod is not None else None
    if callable(fn):
        try:
            ms: object = fn()
            if isinstance(ms, list) and ms:
                return [str(m) for m in ms if str(m).strip()]
        except Exception:
            pass
    return ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]


MODELOS_GEMINI_TTS = _descubrir_modelos_tts()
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
    "- estante, cabo de andas, mayordomo, penitente, capuz, túnica, enaguas, sená, cíngulo, "
    "medias de repizco, ligas, esparteñas, burlas, caramelos, trono / paso, tarima."
)

try:
    TZ_ES: timezone | ZoneInfo = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

sheets_svc = None
drive_svc = None
if SA_KEY_RAW:
    SA_KEY_JSON = json.loads(SA_KEY_RAW)
    creds = service_account.Credentials.from_service_account_info(
        SA_KEY_JSON,
        scopes=["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"],
    )
    sheets_svc = build("sheets", "v4", credentials=creds, cache_discovery=False)
    drive_svc = build("drive", "v3", credentials=creds, cache_discovery=False)
else:
    SA_KEY_JSON = {}


def _bin(nombre: str) -> str:
    return shutil.which(nombre) or nombre


def _sheets_exec(req):
    for intento in range(4):
        try:
            return req.execute()
        except Exception as e:
            if getattr(getattr(e, "resp", None), "status", None) in (429, 500, 503) and intento < 3:
                time.sleep(8 * (intento + 1))
                continue
            raise
    return {}


def calcular_domingo_resurreccion(anio: int) -> date:
    a, b, c = anio % 19, anio // 100, anio % 100
    d, e, f = b // 4, b % 4, (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_val = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_val) // 451
    mes = (h + l_val - 7 * m + 114) // 31
    return date(anio, mes, ((h + l_val - 7 * m + 114) % 31) + 1)


def contexto_temporal_y_liturgico(caption: str, post_fecha_es: str, ahora_es: datetime) -> str:
    hoy_str = ahora_es.strftime("%d/%m/%Y")
    res_hoy = calcular_domingo_resurreccion(ahora_es.year)
    ramos_hoy = res_hoy - timedelta(days=7)
    estado = (
        f"YA PASÓ en {ramos_hoy.strftime('%d/%m/%Y')}–{res_hoy.strftime('%d/%m/%Y')}"
        if ahora_es.date() > res_hoy
        else f"es del {ramos_hoy.strftime('%d/%m/%Y')} al {res_hoy.strftime('%d/%m/%Y')}"
    )
    lineas = [
        f"FECHA REAL DE HOY EN ESPAÑA: {hoy_str}. Semana Santa {ahora_es.year} {estado}.",
        f"Publicación promocionada del {post_fecha_es}." if post_fecha_es else "",
        "Presenta SIEMPRE la historia como hallazgo de archivo, nunca como procesión futura.",
    ]
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](18\d{2}|19\d{2}|20\d{2})", caption or "")
    if m is not None:
        try:
            f_doc = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            ramos = calcular_domingo_resurreccion(f_doc.year) - timedelta(days=7)
            lineas.append(f"Fecha documento histórico: {f_doc.strftime('%d/%m/%Y')} (Ramos {f_doc.year}={ramos.strftime('%d/%m/%Y')}).")
        except Exception:
            pass
    return "\n".join(lin for lin in lineas if lin)


def cargar_fuente(path: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in (path, FONT_FALLBACK):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def asegurar_pestana(nombre: str, cabecera: list[str]) -> None:
    if sheets_svc is None:
        return
    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    sheets_raw = meta.get("sheets", []) if isinstance(meta, dict) else []
    existentes = {
        str(s["properties"]["title"])
        for s in sheets_raw
        if isinstance(s, dict) and isinstance(s.get("properties"), dict) and s["properties"].get("title")
    }
    if nombre not in existentes:
        _sheets_exec(
            sheets_svc.spreadsheets().batchUpdate(
                spreadsheetId=SHEET_ID,
                body={"requests": [{"addSheet": {"properties": {"title": nombre}}}]},
            )
        )
        _sheets_exec(
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{nombre}'!A1",
                valueInputOption="RAW",
                body={"values": [cabecera]},
            )
        )


def leer_hoja(nombre: str) -> list[list[object]]:
    if sheets_svc is None:
        return []
    try:
        resp = _sheets_exec(
            sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1:AC")
        )
        vals = resp.get("values", []) if isinstance(resp, dict) else []
        return [list(r) for r in vals if isinstance(r, list)] if isinstance(vals, list) else []
    except Exception:
        return []


def _leer_mapa_auditoria() -> dict[str, str]:
    mapa: dict[str, str] = {}
    for r in leer_hoja("Auditoria_IG"):
        if len(r) >= 2 and r[0]:
            mapa[str(r[0]).strip()] = str(r[1]).strip()
        if len(r) >= 4 and r[2]:
            mapa[str(r[2]).strip()] = str(r[3]).strip()
    return mapa


def llamar_ia_json(
    prompt: str, tarea: str = "general", claves_requeridas: tuple[str, ...] = ()
) -> dict[str, object] | None:
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "analizar_texto_multimotor", None) if ia_mod is not None else None
    if callable(fn):
        d: object = fn(
            prompt,
            max_seg=60,
            max_tokens=1100,
            tarea=tarea,
            nivel_razonamiento=("LOW" if tarea != "estrategia" else "MEDIUM"),
            claves_requeridas=claves_requeridas,
        )
        if isinstance(d, dict):
            return {str(k): v for k, v in d.items()}
    return None


def _sanear_palabros_murcia(texto: str) -> str:
    if not texto:
        return texto
    slop_mod = _mod_opcional("anti_slop_es")
    fn = getattr(slop_mod, "limpiar_tics_seguros_es", None) if slop_mod is not None else None
    if callable(fn):
        return str(fn(texto, depurar_murcia=True))
    for pat, rep in (
        (r"\bcabos?\s+de\s+varas?\b", "cabo de andas"),
        (r"\bcapataz\b", "cabo de andas"),
        (r"\bcostaleros\b", "estantes"),
        (r"\bcostalero\b", "estante"),
        (r"\bcapirotes\b", "capuces"),
        (r"\bcapirote\b", "capuz"),
    ):
        texto = re.sub(pat, rep, texto, flags=re.IGNORECASE)
    return texto


def _normalizar_fecha_dmy(fecha_txt: str) -> str:
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", str(fecha_txt or "").strip())
    return f"{int(m.group(1))}/{int(m.group(2))}/{int(m.group(3))}" if m is not None else str(fecha_txt or "").strip()


def comprobar_autorizacion_especialistas_ig(ahora_es: datetime) -> tuple[bool, str]:
    if os.environ.get("FORZAR_STORY", "").strip().lower() in ("true", "1", "si"):
        return True, "Forzado manualmente."
    ayer_es = ahora_es - timedelta(days=1)
    hoy_norm = f"{ahora_es.day}/{ahora_es.month}/{ahora_es.year}"
    ayer_norm = f"{ayer_es.day}/{ayer_es.month}/{ayer_es.year}"
    mapa = _leer_mapa_auditoria()

    posts_hoy: list[str] = []
    for r in leer_hoja("Programadas_IG")[1:]:
        if len(r) < 9:
            continue
        est = str(r[8]).strip().upper()
        if est not in ("PROGRAMADO", "PUBLICADO", "PUBLICADO_DIRECTO", "EN_PROCESO", "REINTENTO_1", "REINTENTO_2"):
            continue
        f_norm = _normalizar_fecha_dmy(str(r[2]))
        es_story = "STORY" in str(r[1]).upper() or '"STORY"' in str(r[6]).upper()
        if es_story and f_norm in (hoy_norm, ayer_norm):
            return False, f"Bloqueo anti-saturación: ya hubo Story el {r[2]} ({r[1]})."
        if not es_story and f_norm == hoy_norm:
            posts_hoy.append(f"{r[1]} ({r[3]} - {est})")

    hist_rows = leer_hoja("Historial_Historias_IG")
    for r in hist_rows[1:]:
        if (
            len(r) >= 2
            and str(r[0]).strip() != "STORY_IG"
            and _normalizar_fecha_dmy(str(r[1])) in (hoy_norm, ayer_norm)
        ):
            return False, f"Ya se registró una Story el {r[1]}."

    fec_dec_raw = mapa.get("Fecha decisión Story") or mapa.get("Actualizado (ES)", "")
    if _normalizar_fecha_dmy(fec_dec_raw) == hoy_norm and mapa.get("Publicar Story hoy (SI/NO)") in ("SI", "NO"):
        return (mapa["Publicar Story hoy (SI/NO)"] == "SI"), mapa.get("Motivo decisión Story hoy", "Decisión de Auditoria_IG.")

    ult_stories = [f"{r[1] if len(r) > 1 else ''}: {r[2] if len(r) > 2 else ''}" for r in hist_rows[1:][-5:]]
    dec = llamar_ia_json(
        f"Director de Estrategia @lascorrelativasmurcianas. Hoy {ahora_es.strftime('%A %d/%m/%Y %H:%M')}.\n"
        f"Auditoría: {mapa.get('Resumen ejecutivo', '-')}\nMuro hoy: {json.dumps(posts_hoy, ensure_ascii=False)}\n"
        f"Últimas Stories: {json.dumps(ult_stories, ensure_ascii=False)}\n"
        'SOLO JSON: {"publicar_hoy": true, "motivo": "..."}',
        tarea="clasificar",
        claves_requeridas=("publicar_hoy",),
    )
    if isinstance(dec, dict) and "publicar_hoy" in dec:
        return bool(dec["publicar_hoy"]), str(dec.get("motivo") or "Evaluación estratégica.")
    return True, "Autorizada: sin Story ayer ni hoy."


def obtener_audio_marcha(tmp_dir: str) -> tuple[str, int]:
    if os.path.isdir("musica"):
        locales = [
            os.path.join("musica", f)
            for f in os.listdir("musica")
            if f.lower().endswith((".mp3", ".ogg", ".wav", ".m4a"))
        ]
        if locales:
            return random.choice(locales), 0
    candidatas = list(MARCHAS_LIBRES)
    random.shuffle(candidatas)
    headers = {"User-Agent": "CorrelativasMurcianasBot/1.0 (https://instagram.com/lascorrelativasmurcianas)"}
    for nombre, url, start_sec in candidatas:
        if not url_publica_segura(url, verificar_dns=False):
            continue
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


def _recortar_logo_circular(img_pil: Image.Image, size: int = 86) -> Image.Image:
    im = img_pil.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size, size), fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(im, (0, 0), mask)
    return out


def _obtener_logo_corporativo_pil() -> Image.Image | None:
    if drive_svc is None:
        return None
    for q in (
        "(name = 'logo_corporativo_fijo.jpeg' or name = 'logo_corporativo_fijo.png' or name = 'logo.png') and trashed = false",
        "(name contains 'logo_corporativo' or name contains 'extra_logo') and trashed = false",
    ):
        try:
            resp = (
                drive_svc.files()
                .list(
                    q=q,
                    pageSize=3,
                    fields="files(id, name)",
                    includeItemsFromAllDrives=True,
                    supportsAllDrives=True,
                )
                .execute()
            )
            files = resp.get("files") if isinstance(resp, dict) else []
            if isinstance(files, list) and files and isinstance(files[0], dict):
                b = descargar_drive_por_id(str(files[0].get("id") or ""))
                if b:
                    with Image.open(io.BytesIO(b)) as im:
                        return im.convert("RGBA")
        except Exception:
            pass
    return None


def descargar_drive_por_id(file_id: str) -> bytes:
    if not file_id:
        return b""
    if drive_svc is not None:
        try:
            with io.BytesIO() as fh:
                dl = MediaIoBaseDownload(fh, drive_svc.files().get_media(fileId=file_id, supportsAllDrives=True))
                done = False
                while not done:
                    _, done = dl.next_chunk()
                data = fh.getvalue()
                if data and len(data) > 300:
                    return data
        except Exception:
            pass
    s = cffi_requests.Session(impersonate="chrome")
    try:
        for url in (
            f"https://drive.google.com/uc?export=download&id={file_id}",
            f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t",
            f"https://lh3.googleusercontent.com/d/{file_id}=s2400",
        ):
            try:
                r = s.get(url, timeout=25)
                if (
                    r.status_code == 200
                    and len(r.content) > 300
                    and "text/html" not in (r.headers.get("content-type") or "").lower()
                ):
                    return bytes(r.content)
            except Exception:
                pass
    finally:
        try:
            s.close()
        except Exception:
            pass
    return b""


def listar_fotos_disponibles_fototeca(folder_id: str, ids_usados: set[str]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    excl = ("logo", "escudo", "marca", "watermark", "lcm", "cover", "portada")
    if drive_svc is None:
        return out
    try:
        pt: str | None = None
        while True:
            r = (
                drive_svc.files()
                .list(
                    q=f"'{folder_id}' in parents and trashed = false",
                    pageSize=100,
                    pageToken=pt,
                    fields="nextPageToken, files(id, name, mimeType)",
                    includeItemsFromAllDrives=True,
                    supportsAllDrives=True,
                )
                .execute()
            )
            files = r.get("files", []) if isinstance(r, dict) else []
            for f in files if isinstance(files, list) else []:
                if not isinstance(f, dict):
                    continue
                fid, nom = str(f.get("id") or "").strip(), str(f.get("name") or "").strip()
                nom_l, mime = nom.lower(), str(f.get("mimeType") or "").lower()
                if any(p in nom_l for p in excl):
                    continue
                if (
                    ("image" in mime or os.path.splitext(nom_l)[1] in (".jpg", ".jpeg", ".png", ".webp", ".jfif"))
                    and fid.lower() not in ids_usados
                    and nom_l not in ids_usados
                ):
                    out.append({"id": fid, "nombre": nom, "mime": mime})
            pt = r.get("nextPageToken") if isinstance(r, dict) else None
            if not pt or len(out) >= 100:
                break
    except Exception as e:
        print(f"   [Aviso listar fototeca] {redactar_secretos(str(e))[:140]}")
    out.sort(key=lambda x: x["nombre"].lower())
    return out


# ==============================================================================
# MOTOR DE ENCUADRE PROFESIONAL (FOTÓGRAFO DOCUMENTAL: ESCULTURAS Y PASOS)
# ==============================================================================
def _normalizar_caja_sujeto(raw_caja: object) -> tuple[float, float, float, float] | None:
    """Normaliza `[ymin, xmin, ymax, xmax]` (0..1000) a fracciones (0..1)."""
    if not isinstance(raw_caja, list) or len(raw_caja) != 4:
        return None
    try:
        vals = [float(str(v)) for v in raw_caja]
    except ValueError:
        return None
    esc = 1.0 if max(vals) <= 1.05 else 1000.0
    y0, x0, y1, x1 = [max(0.0, min(1.0, v / esc)) for v in vals]
    if y1 <= y0 + 0.08 or x1 <= x0 + 0.08:
        return None
    return y0, x0, y1, x1


def _detectar_sujeto_saliencia_opencv(img_pil: Image.Image) -> tuple[float, float, float, float]:
    """Fallback local de fotógrafo: estima la caja del sujeto principal (Sobel + Laplaciano + rostros)."""
    try:
        rgb = np.array(img_pil.convert("RGB"))
        h, w = rgb.shape[:2]
        if h < 40 or w < 40:
            return 0.15, 0.20, 0.85, 0.80

        esc = min(1.0, 560.0 / float(max(h, w)))
        small = cv2.resize(rgb, (max(1, int(w * esc)), max(1, int(h * esc))), interpolation=cv2.INTER_AREA)
        sh, sw = small.shape[:2]
        gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)

        # Mapa 1: bordes/relieves escultóricos (Sobel)
        gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        edge = cv2.magnitude(gx, gy)
        edge_s = cv2.GaussianBlur(edge, (0, 0), sigmaX=max(4.0, sw * 0.03))
        edge_n = edge_s / max(1e-5, float(np.max(edge_s)))

        # Mapa 2: nitidez / detalle fino (Laplaciano) frente a cielo o muros planos
        lap = np.abs(cv2.Laplacian(gray, cv2.CV_32F, ksize=3))
        lap_s = cv2.GaussianBlur(lap, (0, 0), sigmaX=max(4.0, sw * 0.03))
        lap_n = lap_s / max(1e-5, float(np.max(lap_s)))

        # Prior gaussiano suave (evita marcas de agua en esquinas)
        yy, xx = np.mgrid[0:sh, 0:sw].astype(np.float32)
        cy, cx = sh * 0.48, sw * 0.50
        prior = np.exp(-(((xx - cx) / (sw * 0.46)) ** 2 + ((yy - cy) / (sh * 0.50)) ** 2))
        saliencia = (0.50 * edge_n + 0.35 * lap_n + 0.15 * prior).astype(np.float32)

        # Bonus por rostros detectables (incluye tallas realistas / retratos antiguos)
        haar_root = getattr(cv2, "data", None)
        haarcascades = str(getattr(haar_root, "haarcascades", "")) if haar_root is not None else ""
        if haarcascades:
            xml_face = os.path.join(haarcascades, "haarcascade_frontalface_default.xml")
            if os.path.isfile(xml_face):
                casc = cv2.CascadeClassifier(xml_face)
                faces = casc.detectMultiScale(gray, scaleFactor=1.12, minNeighbors=4, minSize=(24, 24))
                for fx, fy, fw, fh in faces:
                    saliencia[max(0, fy - fh // 2) : min(sh, fy + fh * 2), max(0, fx) : min(sw, fx + fw)] += 0.65

        umbral = float(np.percentile(saliencia, 76))
        mask = (saliencia >= umbral).astype(np.uint8)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((11, 11), np.uint8))
        ys, xs = np.where(mask > 0)
        if len(xs) >= max(20, int(sh * sw * 0.015)):
            y0 = max(0.0, float(np.percentile(ys, 4)) / float(sh) - 0.06)
            y1 = min(1.0, float(np.percentile(ys, 96)) / float(sh) + 0.04)
            x0 = max(0.0, float(np.percentile(xs, 4)) / float(sw) - 0.04)
            x1 = min(1.0, float(np.percentile(xs, 96)) / float(sw) + 0.04)
            if (y1 - y0) >= 0.14 and (x1 - x0) >= 0.14:
                return y0, x0, y1, x1
    except Exception:
        pass
    return 0.12, 0.18, 0.88, 0.82


def _analizar_contexto_y_encuadre_vision(
    img_pil: Image.Image,
) -> tuple[str, tuple[float, float, float, float]]:
    """Obtiene en 1 sola llamada IA el subtítulo (<=5 pal.) y la caja real de la escultura/sujeto."""
    subtitulo = "Archivo Histórico de Murcia"
    caja_vis: tuple[float, float, float, float] | None = None
    try:
        thumb = img_pil.convert("RGB").copy()
        thumb.thumbnail((896, 896), Image.Resampling.LANCZOS)
        with io.BytesIO() as buf:
            thumb.save(buf, format="JPEG", quality=84)
            jpg_b = buf.getvalue()
        thumb.close()

        ia_mod = _mod_opcional("ia_comite")
        fn = getattr(ia_mod, "analizar_documento_multimotor", None) if ia_mod is not None else None
        if callable(fn):
            prompt = (
                "Eres director de fotografía y conservador de arte de la Semana Santa de Murcia.\n"
                "1) Escribe 'subtitulo' (máximo 5 palabras: cofradía/templo/paso o 'Archivo Histórico de Murcia').\n"
                "2) Localiza en 'caja_sujeto' [ymin, xmin, ymax, xmax] (escala 0 a 1000) el elemento principal "
                "a mostrar en un encuadre vertical profesional (normalmente la escultura, Cristo, Virgen o paso entero "
                "incluyendo coronas/cruces y sin cortar rostros).\n"
                'SOLO JSON: {"subtitulo":"...","caja_sujeto":[120,200,880,800]}'
            )
            d: object = fn(
                jpg_b,
                "image/jpeg",
                prompt,
                max_seg=45,
                max_tokens=260,
                tarea="extraer",
                nivel_razonamiento="MINIMAL",
                claves_requeridas=("subtitulo",),
            )
            if isinstance(d, dict):
                raw_sub = str(d.get("subtitulo") or "").strip()
                if raw_sub:
                    txt = _sanear_palabros_murcia(re.sub(r"[*_#\[\]\"]", "", raw_sub).strip())
                    if txt and len(txt) <= 50 and "no puedo" not in txt.lower():
                        subtitulo = txt
                caja_vis = _normalizar_caja_sujeto(d.get("caja_sujeto"))
    except Exception:
        pass

    caja_final = caja_vis if caja_vis is not None else _detectar_sujeto_saliencia_opencv(img_pil)
    return subtitulo, caja_final


def _recortar_foco_vertical(
    src_rgb: Image.Image,
    target_w: int,
    target_h: int,
    caja_sujeto: tuple[float, float, float, float],
) -> Image.Image:
    """Recorta `src_rgb` a `(target_w, target_h)` centrando la escultura y protegiendo la parte superior."""
    rw, rh = src_rgb.size
    ratio_src = rw / max(1, rh)
    ratio_dst = target_w / max(1, target_h)
    if ratio_src >= ratio_dst:
        nh = target_h
        nw = max(target_w, int(round(target_h * ratio_src)))
    else:
        nw = target_w
        nh = max(target_h, int(round(target_w / max(0.1, ratio_src))))
    scaled = src_rgb.resize((nw, nh), Image.Resampling.LANCZOS)

    y0, x0, y1, x1 = caja_sujeto
    cx_norm = (x0 + x1) * 0.5
    # Sesgo superior para proteger coronas, halos, cruces y cabezas de esculturas
    cy_norm = y0 + (y1 - y0) * 0.44

    ideal_x = int(round(cx_norm * nw - target_w * 0.5))
    ideal_y = int(round(cy_norm * nh - target_h * 0.5))
    cx = max(0, min(nw - target_w, ideal_x))
    cy = max(0, min(nh - target_h, ideal_y))
    return scaled.crop((cx, cy, cx + target_w, cy + target_h))


def _preparar_fondo_atmosferico_museo(
    src_rgb: Image.Image,
    caja_sujeto: tuple[float, float, float, float],
    W: int = 1080,
    H: int = 1920,
) -> Image.Image:
    """Crea fondo 9:16 desenfocado derivado de la propia foto (cero barras negras)."""
    base = _recortar_foco_vertical(src_rgb, W, H, caja_sujeto).filter(ImageFilter.GaussianBlur(radius=34))
    arr = np.array(base, dtype=np.float32)
    # Desaturación sutil + tinte cálido burdeos oscuro para enmarcar como museo
    lum = (0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2])[:, :, None]
    arr = arr * 0.62 + lum * 0.38
    ys = np.arange(H, dtype=np.float32)[:, None]
    dark = np.clip(
        np.maximum(
            0.54,
            np.maximum(
                np.clip((520.0 - ys) / 520.0, 0.0, 1.0) ** 1.2 * 0.88,
                np.clip((ys - (H - 580.0)) / 580.0, 0.0, 1.0) ** 1.2 * 0.90,
            ),
        ),
        0.0,
        0.92,
    )[:, :, None]
    fondo = np.clip(arr * (1.0 - dark) + np.array([18.0, 10.0, 10.0], dtype=np.float32) * dark, 0, 255).astype(np.uint8)
    return Image.fromarray(fondo)


def _preparar_recorte_museo_horizontal(
    src_rgb: Image.Image,
    caja_sujeto: tuple[float, float, float, float],
) -> tuple[Image.Image, int, int, int, int, float, float]:
    """Calcula ventana de exposición profesional para fotos horizontales sin amputar la escultura."""
    rw, rh = src_rgb.size
    ratio_src = rw / max(1, rh)
    y0, x0, y1, x1 = caja_sujeto
    ancho_suj = max(0.12, x1 - x0)
    cx_norm = (x0 + x1) * 0.5
    cy_norm = y0 + (y1 - y0) * 0.46

    vp_w = 1004
    # Si la escultura es compacta en un plano muy ancho, cerramos un poco con aire lateral
    # para que luzca grande en móvil; si ocupa >78%, mostramos el 100 % de la fotografía.
    if ancho_suj <= 0.78 and ratio_src > 1.38:
        vp_ratio = max(1.18, min(ratio_src, max(1.22, ancho_suj * ratio_src * 1.30)))
        vp_h = max(560, min(860, int(round(vp_w / vp_ratio))))
        crop_w = min(rw, int(round(rh * vp_ratio)))
        crop_h = rh
        ix0 = max(0, min(rw - crop_w, int(round(cx_norm * rw - crop_w * 0.5))))
        iy0 = 0
        recorte = src_rgb.crop((ix0, iy0, ix0 + crop_w, iy0 + crop_h))
        fx_rel = max(0.08, min(0.92, (cx_norm * rw - ix0) / max(1.0, float(crop_w))))
        fy_rel = max(0.08, min(0.92, cy_norm))
    else:
        vp_h = max(500, min(920, int(round(vp_w / max(0.85, ratio_src)))))
        recorte = src_rgb.copy()
        fx_rel = max(0.08, min(0.92, cx_norm))
        fy_rel = max(0.08, min(0.92, cy_norm))

    vp_x = (1080 - vp_w) // 2
    # Centrado en la banda segura libre entre cabecera (y=420) y pie (y=1470)
    vp_y = 435 + (1010 - vp_h) // 2
    return recorte, vp_x, vp_y, vp_w, vp_h, fx_rel, fy_rel


def construir_story_fotografia_inedita_mp4(
    tmp_dir: str,
    img_pil: Image.Image,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
    subtitulo_contexto: str = "Archivo Histórico de Murcia",
    caja_sujeto: tuple[float, float, float, float] | None = None,
) -> str:
    W, H, fps, duracion = 1080, 1920, 30, 15.0
    frames_total = int(round(duracion * fps))
    src = img_pil.convert("RGB")
    rw, rh = src.size
    ratio_src = rw / max(1, rh)
    caja = caja_sujeto if caja_sujeto is not None else _detectar_sujeto_saliencia_opencv(src)
    es_horizontal = ratio_src >= 1.15

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    f_top = cargar_fuente(FONT_SERIF_BOLD, 20)
    f_titulo = cargar_fuente(FONT_SERIF_BOLD, 46)
    f_sub = cargar_fuente(FONT_SERIF_ITALIC, 24)
    f_pie = cargar_fuente(FONT_SERIF_BOLD, 22)
    f_pie_sub = cargar_fuente(FONT_SERIF_ITALIC, 18)

    draw.rectangle([(36, 36), (W - 36, H - 36)], outline=(212, 175, 55, 115), width=2)
    draw.text((W // 2, 266), "L A S   C O R R E L A T I V A S   M U R C I A N A S", fill=(212, 175, 55, 245), font=f_top, anchor="mm")
    draw.line([(300, 290), (780, 290)], fill=(212, 175, 55, 165), width=2)
    draw.text((W // 2 + 3, 344), "Imágenes de nuestro pasado", fill=(0, 0, 0, 220), font=f_titulo, anchor="mm")
    draw.text((W // 2, 341), "Imágenes de nuestro pasado", fill=(245, 240, 230, 255), font=f_titulo, anchor="mm")
    if subtitulo_contexto:
        sub_s = _sanear_palabros_murcia(subtitulo_contexto)[:45]
        draw.text((W // 2 + 1, 396), sub_s, fill=(0, 0, 0, 200), font=f_sub, anchor="mm")
        draw.text((W // 2, 395), sub_s, fill=(229, 216, 191, 245), font=f_sub, anchor="mm")

    logo_img = _obtener_logo_corporativo_pil()
    bx1, by1 = (W - 540) // 2, 1500
    draw.rounded_rectangle([(bx1, by1), (bx1 + 540, by1 + 114)], radius=20, fill=(18, 9, 9, 232), outline=(212, 175, 55, 230), width=2)
    if logo_img is not None:
        logo_circ = _recortar_logo_circular(logo_img, 86)
        overlay.paste(logo_circ, (bx1 + 16, by1 + 14), logo_circ)
        tx = bx1 + 118
    else:
        tx = bx1 + 26
    draw.text((tx, by1 + 42), "@lascorrelativasmurcianas", fill=(212, 175, 55, 255), font=f_pie, anchor="lm")
    draw.text((tx, by1 + 74), "Fototeca Histórica de Murcia", fill=(244, 239, 230, 230), font=f_pie_sub, anchor="lm")

    af = (
        f"[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"atrim=0:{duracion:.2f},dynaudnorm=f=150:g=15,"
        f"afade=t=in:st=0:d=1.0,afade=t=out:st={duracion - 2.2:.2f}:d=2.2,"
        f"loudnorm=I=-14:TP=-1.5:LRA=7[aout]"
    )

    if es_horizontal:
        # MODO MARCO MUSEO: fondo atmosférico desenfocado + fotografía completa/panorámica nítida
        rec_fg, vp_x, vp_y, vp_w, vp_h, fx_rel, fy_rel = _preparar_recorte_museo_horizontal(src, caja)
        bg_img = _preparar_fondo_atmosferico_museo(src, caja, W=W, H=H)

        # Sombra y filete dorado alrededor de la fotografía de exposición
        draw.rectangle([(vp_x - 8, vp_y - 6), (vp_x + vp_w + 8, vp_y + vp_h + 12)], fill=(0, 0, 0, 120))
        draw.rectangle([(vp_x - 3, vp_y - 3), (vp_x + vp_w + 3, vp_y + vp_h + 3)], outline=(212, 175, 55, 225), width=3)

        bg_path = os.path.join(tmp_dir, "foto_bg_museo.jpg")
        fg_path = os.path.join(tmp_dir, "foto_fg_museo.jpg")
        ov_path = os.path.join(tmp_dir, "foto_overlay.png")
        bg_img.save(bg_path, quality=92)
        rec_fg.resize((int(vp_w * 1.35), int(vp_h * 1.35)), Image.Resampling.LANCZOS).save(fg_path, quality=95)
        overlay.save(ov_path)

        zp_fg = (
            f"z='1.0+0.07*(on/{frames_total})':"
            f"x='max(0,min(iw-iw/zoom,iw*{fx_rel:.3f}-iw/(2*zoom)))':"
            f"y='max(0,min(ih-ih/zoom,ih*{fy_rel:.3f}-ih/(2*zoom)))'"
        )
        vf = (
            f"[0:v]scale={W}:{H}[bg];"
            f"[3:v]zoompan={zp_fg}:d={frames_total}:s={vp_w}x{vp_h}:fps={fps}[fg];"
            f"[bg][fg]overlay={vp_x}:{vp_y}[comp];"
            f"[comp][1:v]overlay=0:0,format=yuv420p[vout]"
        )
        af_museo = af.replace("[2:a]", "[2:a]")
        print(f"   🎞️ Encuadre MODO_MARCO_MUSEO (ratio={ratio_src:.2f}, vp={vp_w}x{vp_h}, foco={fx_rel:.2f},{fy_rel:.2f})")
        subprocess.run(
            [
                _bin("ffmpeg"), "-y",
                "-loop", "1", "-i", bg_path,
                "-i", ov_path,
                "-ss", str(marcha_start), "-i", audio_marcha,
                "-loop", "1", "-i", fg_path,
                "-filter_complex", f"{vf};{af_museo}",
                "-map", "[vout]", "-map", "[aout]",
                "-t", f"{duracion:.2f}", "-r", str(fps),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-maxrate", "2800k", "-bufsize", "5600k",
                "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_mp4,
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180,
        )
        return out_mp4

    # MODO FULL-BLEED INTELIGENTE (fotos verticales o cuadradas centradas en la escultura)
    full_bleed = _recortar_foco_vertical(src, int(W * 1.25), int(H * 1.25), caja)
    arr = np.array(full_bleed, dtype=np.float32)
    ys = np.arange(arr.shape[0], dtype=np.float32)[:, None]
    dark = np.clip(
        np.maximum(
            np.clip((480.0 - ys) / 480.0, 0.0, 1.0) ** 1.3 * 0.88,
            np.clip((ys - (arr.shape[0] - 580.0)) / 580.0, 0.0, 1.0) ** 1.2 * 0.90,
        ),
        0.0,
        0.93,
    )[:, :, None]
    bg_path = os.path.join(tmp_dir, "foto_bg_hires.jpg")
    Image.fromarray(
        np.clip(arr * (1.0 - dark) + np.array([16.0, 9.0, 9.0], dtype=np.float32) * dark, 0, 255).astype(np.uint8)
    ).save(bg_path, quality=94)

    ov_path = os.path.join(tmp_dir, "foto_overlay.png")
    overlay.save(ov_path)
    zp = f"z='1.0+0.07*(on/{frames_total})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*(0.45+0.03*cos(on/100))'"
    vf = f"[0:v]scale=1620:2880,zoompan={zp}:d={frames_total}:s=1080x1920:fps={fps}[zoomed];[zoomed][1:v]overlay=0:0,format=yuv420p[vout]"
    print(f"   🎞️ Encuadre MODO_FULLBLEED_INTELIGENTE (ratio={ratio_src:.2f}, caja={tuple(round(v, 2) for v in caja)})")
    subprocess.run(
        [
            _bin("ffmpeg"), "-y", "-loop", "1", "-i", bg_path, "-i", ov_path, "-ss", str(marcha_start), "-i", audio_marcha,
            "-filter_complex", f"{vf};{af}", "-map", "[vout]", "-map", "[aout]",
            "-t", f"{duracion:.2f}", "-r", str(fps),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-maxrate", "2800k", "-bufsize", "5600k",
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_mp4,
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180,
    )
    return out_mp4


def elegir_post_y_hora_con_agentes() -> dict[str, str]:
    metricas = leer_hoja("Metricas_Posts_IG")
    if len(metricas) <= 1:
        raise RuntimeError("No hay datos en 'Metricas_Posts_IG'.")
    aud_resumen = "\n".join(" | ".join(str(c) for c in r[:4]) for r in leer_hoja("Auditoria_IG")[:22])
    asegurar_pestana(
        "Historial_Historias_IG",
        ["ID_Post", "Fecha_Programada", "Titulo", "Estrategia", "Views_Story", "Reach_Story", "Shares_Story", "ID_Story_Meta"],
    )
    recientes_ids = {str(r[0]) for r in leer_hoja("Historial_Historias_IG")[1:][-12:] if r}
    candidatos = [
        {
            "id": str(r[0]),
            "fecha": str(r[1] if len(r) > 1 else ""),
            "subformato": str(r[23] if len(r) > 23 else (r[4] if len(r) > 4 else "")),
            "views": r[5] if len(r) > 5 else "0",
            "reach": r[6] if len(r) > 6 else "0",
            "saved": r[7] if len(r) > 7 else "0",
            "shares": r[8] if len(r) > 8 else "0",
            "dms": r[24] if len(r) > 24 else "0",
            "follows": r[26] if len(r) > 26 else "0",
            "tasa_guardado_pct": r[12] if len(r) > 12 else "0",
            "gancho": str(r[17] if len(r) > 17 else "")[:95],
        }
        for r in metricas[1:]
        if r and r[0] and str(r[0]) not in recientes_ids
    ] or [
        {
            "id": str(r[0]),
            "fecha": str(r[1] if len(r) > 1 else ""),
            "tasa_guardado_pct": r[12] if len(r) > 12 else "0",
            "gancho": str(r[17] if len(r) > 17 else "")[:95],
        }
        for r in metricas[1:]
        if r and r[0]
    ]

    ahora_es = datetime.now(TZ_ES)
    dec = llamar_ia_json(
        f"Director de Estrategia @lascorrelativasmurcianas. Hoy {ahora_es.strftime('%A %d/%m/%Y %H:%M')}.\n"
        "Prioriza posts que generen FOLLOWS, DMs ARCHIVO y GUARDADOS.\n"
        f"AUDITORÍA:\n{aud_resumen}\nCANDIDATAS:\n{json.dumps(candidatos[:30], ensure_ascii=False)}\n"
        'SOLO JSON: {"post_id":"...","estrategia":"...","hora_es":"HH:MM","etiqueta_superior":"MAX 4 PALABRAS"}',
        tarea="estrategia",
        claves_requeridas=("post_id", "hora_es"),
    )
    if not isinstance(dec, dict) or not dec.get("post_id"):
        mejor = sorted(
            candidatos,
            key=lambda x: float(str(x.get("tasa_guardado_pct", 0)).replace(",", ".") or 0),
            reverse=True,
        )[0]
        return {
            "post_id": str(mejor["id"]),
            "estrategia": "Rescate por Tasa de Guardados",
            "hora_es": "20:30",
            "etiqueta_superior": "ARCHIVO HISTÓRICO",
        }
    return {
        "post_id": str(dec.get("post_id") or ""),
        "estrategia": str(dec.get("estrategia") or "Rescate estratégico"),
        "hora_es": str(dec.get("hora_es") or "20:30"),
        "etiqueta_superior": str(dec.get("etiqueta_superior") or "ARCHIVO HISTÓRICO"),
    }


def descargar_post_y_caption(post_id: str) -> tuple[list[Image.Image], str, str]:
    global META_GRAPH_VERSION
    META_GRAPH_VERSION = meta_api.resolver_version_meta(META_IG_ID, META_TOKEN, sheets_svc, SHEET_ID)
    raw = cffi_requests.get(
        meta_api.meta_url(post_id, META_GRAPH_VERSION),
        params={
            "fields": "id,caption,timestamp,media_type,media_url,thumbnail_url,children{media_type,media_url,thumbnail_url}",
            "access_token": META_TOKEN,
        },
        timeout=20,
    ).json()
    r: dict[str, object] = raw if isinstance(raw, dict) else {"error": {"message": "Respuesta Meta inválida"}}
    if meta_api.es_error_version_obsoleta(r):
        META_GRAPH_VERSION = meta_api.resolver_version_meta(META_IG_ID, META_TOKEN, sheets_svc, SHEET_ID, forzar_probe=True)
        raw2 = cffi_requests.get(
            meta_api.meta_url(post_id, META_GRAPH_VERSION),
            params={
                "fields": "id,caption,timestamp,media_type,media_url,thumbnail_url,children{media_type,media_url,thumbnail_url}",
                "access_token": META_TOKEN,
            },
            timeout=20,
        ).json()
        r = raw2 if isinstance(raw2, dict) else {"error": {"message": "Respuesta Meta inválida"}}
    if "error" in r:
        raise RuntimeError(f"Error leyendo post {post_id}: {redactar_secretos(str(r['error']))}")

    caption = str(r.get("caption") or "").strip()
    post_fecha_es = ""
    if r.get("timestamp"):
        try:
            post_fecha_es = (
                datetime.strptime(str(r["timestamp"]), "%Y-%m-%dT%H:%M:%S%z")
                .astimezone(TZ_ES)
                .strftime("%d/%m/%Y")
            )
        except Exception:
            pass
    urls_img: list[str] = []
    children_obj = r.get("children")
    hijos = children_obj.get("data") if isinstance(children_obj, dict) else None
    if isinstance(hijos, list) and hijos:
        indices = [0] + ([1] if len(hijos) >= 3 else []) + ([len(hijos) // 2] if len(hijos) >= 5 else []) + ([len(hijos) - 1] if len(hijos) >= 2 else [])
        for i in dict.fromkeys(indices):
            it = hijos[i]
            if isinstance(it, dict):
                u = it.get("thumbnail_url") if it.get("media_type") == "VIDEO" else it.get("media_url")
                if u:
                    urls_img.append(str(u))
    else:
        u = r.get("thumbnail_url") if r.get("media_type") == "VIDEO" else r.get("media_url")
        if u:
            urls_img.append(str(u))
    imagenes: list[Image.Image] = []
    for u in urls_img[:4]:
        if not url_publica_segura(u, verificar_dns=False):
            continue
        resp = requests.get(u, timeout=20)
        if resp.status_code == 200 and len(resp.content) > 2000:
            with Image.open(io.BytesIO(resp.content)) as im:
                imagenes.append(im.convert("RGBA"))
    if not imagenes:
        raise RuntimeError(f"No se pudieron descargar imágenes del post {post_id}.")
    return imagenes, caption, post_fecha_es


def redactar_y_verificar_guion_cliffhanger(
    caption_post: str, post_fecha_es: str, ahora_es: datetime
) -> dict[str, object]:
    ctx_temp = contexto_temporal_y_liturgico(caption_post, post_fecha_es, ahora_es)
    mapa_aud = _leer_mapa_auditoria()
    ganchos_top = mapa_aud.get("Qué funciona en tus Top 5", "") + "\n" + mapa_aud.get("5 Ganchos listos para usar", "")
    d: dict[str, object] = llamar_ia_json(
        f"""Eres Director Editorial de 'Las Correlativas Murcianas' (Murcia capital).
{ctx_temp}
{LEXICO_MURCIANO_REGLA}
Patrones Top IG:\n{ganchos_top[:700]}
Caption:\n{caption_post[:2200]}
Crea una Story cliffhanger con 'profundidad' ('BREVE_IMPACTO' 45-55 pal. o 'CRONICA_RICA' 68-85 pal.), 'titular_historia' (máx 8 pal.), 'subtitulo_historia' (máx 7 pal.), 'datos_pantalla' (2-3 frases con hechos/citas « ») y 'locucion' (sin cliches IA, invitando a tocar el perfil arriba).
SOLO JSON: {{"profundidad":"BREVE_IMPACTO|CRONICA_RICA","titular_historia":"...","subtitulo_historia":"...","datos_pantalla":["..."],"locucion":"..."}}""",
        tarea="estrategia",
        claves_requeridas=("titular_historia", "locucion"),
    ) or {
        "profundidad": "CRONICA_RICA",
        "titular_historia": "El documento olvidado que explica esta cofradía",
        "subtitulo_historia": "Hemeroteca Histórica de Murcia",
        "datos_pantalla": ["Testimonio conservado en nuestra hemeroteca murciana.", "Consulta el facsímil original completo en el muro."],
        "locucion": "Este documento de la hemeroteca murciana guarda detalles poco conocidos sobre nuestra Semana Santa. Toca nuestro perfil arriba para leerlo.",
    }

    ver = llamar_ia_json(
        f"Verificador Temporal y de Léxico Murciano.\n{ctx_temp}\n{LEXICO_MURCIANO_REGLA}\nCaption: {caption_post[:1400]}\nBorrador: {json.dumps(d, ensure_ascii=False)}\n"
        'SOLO JSON: {"aprobado":true,"motivo":"...","titular_corregido":"...","datos_pantalla_corregidos":["..."],"locucion_corregida":"..."}',
        tarea="auditar",
        claves_requeridas=("aprobado",),
    )
    if isinstance(ver, dict) and ver.get("aprobado") is False and ver.get("locucion_corregida"):
        d["titular_historia"] = ver.get("titular_corregido") or d["titular_historia"]
        if isinstance(ver.get("datos_pantalla_corregidos"), list) and ver["datos_pantalla_corregidos"]:
            d["datos_pantalla"] = ver["datos_pantalla_corregidos"]
        d["locucion"] = ver["locucion_corregida"]

    loc = _sanear_palabros_murcia(re.sub(r"\s+", " ", re.sub(r"[*_#\[\]@]", "", str(d.get("locucion", "")))).strip())
    tit = _sanear_palabros_murcia(re.sub(r"[*_#\[\]]", "", str(d.get("titular_historia", "Hallazgo en nuestro archivo"))).strip())
    sub = _sanear_palabros_murcia(re.sub(r"[*_#\[\]]", "", str(d.get("subtitulo_historia", "Archivo de Murcia"))).strip())
    raw_datos = d.get("datos_pantalla")
    datos_p = [
        _sanear_palabros_murcia(re.sub(r"[*_#\[\]]", "", str(x)).strip())
        for x in (raw_datos if isinstance(raw_datos, list) else [])
        if str(x).strip()
    ]
    return {
        "profundidad": str(d.get("profundidad") or "CRONICA_RICA").upper(),
        "titular_historia": tit,
        "subtitulo_historia": sub,
        "datos_pantalla": datos_p,
        "locucion": loc,
    }


def _formato_tiempo_srt(segundos: float) -> str:
    ms = max(0, int(round(segundos * 1000)))
    return f"{ms // 3600000:02d}:{(ms % 3600000) // 60000:02d}:{(ms % 60000) // 1000:02d},{ms % 1000:03d}"


def obtener_duracion_audio(path_audio: str) -> float:
    out = subprocess.check_output(
        [_bin("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path_audio],
        timeout=20,
    )
    return float(out.decode().strip())


def _guardar_bytes_audio_a_mp3(audio_bytes: bytes, path_mp3: str) -> None:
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
    subprocess.run(
        [_bin("ffmpeg"), "-y", "-i", path_wav, "-ar", "48000", "-ac", "2", "-b:a", "128k", path_mp3],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45,
    )
    try:
        os.remove(path_wav)
    except Exception:
        pass


def _sintetizar_gemini_tts(texto: str, path_mp3: str) -> bool:
    estilo = "Mature adult male Spanish documentary narrator from Spain (Castilian accent). Deep warm baritone voice."
    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options=types.HttpOptions(api_version="v1beta", timeout=45_000))
        for mod in MODELOS_GEMINI_TTS:
            try:
                sc = types.SpeechConfig(
                    voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")),
                    language_code="es-ES",
                )
                resp = client.models.generate_content(
                    model=mod,
                    contents=f"[{estilo}] {texto}",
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


async def _sintetizar_edge_tts(texto: str, path_mp3: str) -> list[tuple[float, float, str]]:
    comm = edge_tts.Communicate(texto, VOZ_NARRACION_RESPALDO, rate="-2%", pitch="-6Hz", boundary="WordBoundary")
    eventos: list[tuple[float, float, str]] = []
    with open(path_mp3, "wb") as f_out:
        async for chunk in comm.stream():
            if chunk.get("type") == "audio":
                data_b = chunk.get("data")
                if isinstance(data_b, (bytes, bytearray)):
                    f_out.write(data_b)
            elif chunk.get("type") in ("WordBoundary", "SentenceBoundary"):
                off = float(str(chunk.get("offset", 0) or 0)) / 10_000_000.0
                dur = float(str(chunk.get("duration", 0) or 0)) / 10_000_000.0
                txt = str(chunk.get("text") or "").strip()
                if txt:
                    eventos.append((off, off + max(dur, 0.14), txt))
    return eventos


def generar_voz_y_srt(texto: str, path_mp3: str, path_srt: str) -> float:
    ok_gemini = False
    try:
        ok_gemini = _sintetizar_gemini_tts(texto, path_mp3)
    except Exception:
        pass
    eventos: list[tuple[float, float, str]] = []
    if ok_gemini:
        duracion = obtener_duracion_audio(path_mp3)
        palabras = [w for w in texto.split() if w.strip()]
        pesos = [
            max(2.0, float(len(w)) + (1.3 if w.endswith((".", "!", "?")) else 0.7 if w.endswith((",", ";", ":")) else 0.0))
            for w in palabras
        ]
        tot, cur_t = (sum(pesos) or 1.0), 0.04
        for w, p in zip(palabras, pesos, strict=True):
            dw = max(0.08, (duracion - 0.08) * (p / tot))
            eventos.append((cur_t, cur_t + dw, w))
            cur_t += dw
    else:
        eventos = asyncio.run(_sintetizar_edge_tts(texto, path_mp3))
        duracion = obtener_duracion_audio(path_mp3)

    bloques: list[tuple[float, float, str]] = []
    grupo: list[tuple[float, float, str]] = []
    for ev in eventos:
        grupo.append(ev)
        if len(grupo) >= 4 or ev[2].endswith((".", ",", ";", ":", "!", "?")):
            t_ini = grupo[0][0] + 0.04
            bloques.append((t_ini, max(grupo[-1][1] + 0.04, t_ini + 0.42), " ".join(g[2] for g in grupo)))
            grupo = []
    if grupo:
        bloques.append((grupo[0][0] + 0.04, max(grupo[-1][1] + 0.04, duracion + 0.04), " ".join(g[2] for g in grupo)))
    with open(path_srt, "w", encoding="utf-8") as f_srt:
        for i, (ini, fin, txt) in enumerate(bloques, 1):
            f_srt.write(f"{i}\n{_formato_tiempo_srt(ini)} --> {_formato_tiempo_srt(fin)}\n{txt}\n\n")
    return duracion


def envolver_texto(
    draw: ImageDraw.ImageDraw,
    texto: str,
    fuente: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_w: int,
    max_lineas: int = 2,
) -> list[str]:
    lineas: list[str] = []
    actual = ""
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
    """Encuadre inteligente focal para Stories de rescate (verticales u horizontales)."""
    W, H = 1080, 1920
    src = img_pil.convert("RGB")
    rw, rh = src.size
    caja = _detectar_sujeto_saliencia_opencv(src)
    if (rw / max(1, rh)) >= 1.18:
        fondo = _preparar_fondo_atmosferico_museo(src, caja, W=W, H=H)
        rec_fg, vp_x, vp_y, vp_w, vp_h, _, _ = _preparar_recorte_museo_horizontal(src, caja)
        fg_fit = rec_fg.resize((vp_w, vp_h), Image.Resampling.LANCZOS)
        fondo.paste(fg_fit, (vp_x, vp_y))
        d_f = ImageDraw.Draw(fondo)
        d_f.rectangle([(vp_x - 2, vp_y - 2), (vp_x + vp_w + 2, vp_y + vp_h + 2)], outline=(212, 175, 55), width=2)
        return fondo.convert("RGBA")

    full = _recortar_foco_vertical(src, W, H, caja)
    arr = np.array(full, dtype=np.float32) * np.array([1.0, 0.96, 0.91], dtype=np.float32)
    ys = np.arange(H, dtype=np.float32)[:, None]
    dark = np.clip(
        np.maximum(
            np.maximum(
                np.clip((600.0 - ys) / 600.0, 0.0, 1.0) ** 1.3 * 0.88,
                np.clip((ys - 1080.0) / 840.0, 0.0, 1.0) ** 1.2 * 0.92,
            ),
            0.14,
        ),
        0.0,
        0.93,
    )[:, :, None]
    return Image.fromarray(
        np.clip(arr * (1.0 - dark) + np.array([22.0, 11.0, 10.0], dtype=np.float32) * dark, 0, 255).astype(np.uint8)
    ).convert("RGBA")


def _dibujar_capa_editorial_fullbleed(
    etiqueta: str, titular: str, subtitulo: str, dato_escena: str, slide_idx: int, total_slides: int
) -> Image.Image:
    W, H = 1080, 1920
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)
    f_eti = cargar_fuente(FONT_SERIF_BOLD, 20)
    f_tit = cargar_fuente(FONT_SERIF_BOLD, 46)
    f_sub = cargar_fuente(FONT_SERIF_ITALIC, 24)
    f_dato = cargar_fuente(FONT_SERIF_ITALIC, 26)
    f_cta = cargar_fuente(FONT_SERIF_BOLD, 22)
    f_cta_sub = cargar_fuente(FONT_SERIF_ITALIC, 19)

    draw.rectangle([(36, 36), (1044, 1884)], outline=(212, 175, 55, 115), width=2)
    draw.text((540, 262), (etiqueta or "ARCHIVO HISTÓRICO").upper()[:32], fill=(212, 175, 55, 245), font=f_eti, anchor="mm")
    draw.line([(310, 286), (770, 286)], fill=(212, 175, 55, 165), width=2)
    yt = 334
    for lin in envolver_texto(draw, titular, f_tit, 920, max_lineas=2):
        draw.text((542, yt + 3), lin, fill=(10, 5, 4, 215), font=f_tit, anchor="mm")
        draw.text((540, yt), lin, fill=(244, 239, 230, 255), font=f_tit, anchor="mm")
        yt += 56
    draw.text((540, yt + 12), subtitulo[:54], fill=(229, 216, 191, 235), font=f_sub, anchor="mm")

    if dato_escena:
        lineas_d = envolver_texto(draw, dato_escena, f_dato, 840, max_lineas=3)
        alto_box = 42 + len(lineas_d) * 36
        y_bot_dato = 1448
        draw.rounded_rectangle([(84, y_bot_dato - alto_box), (996, y_bot_dato)], radius=10, fill=(24, 12, 11, 215), outline=(212, 175, 55, 155), width=1)
        yd = y_bot_dato - alto_box + 26
        for ld in lineas_d:
            draw.text((540, yd), ld, fill=(244, 239, 230, 250), font=f_dato, anchor="mm")
            yd += 36

    draw.rounded_rectangle([(120, 1492), (960, 1592)], radius=12, fill=(106, 27, 26, 235), outline=(212, 175, 55, 220), width=2)
    draw.text((540, 1527), "CRÓNICA Y FACSÍMIL ORIGINAL EN EL MURO", fill=(244, 239, 230, 255), font=f_cta, anchor="mm")
    draw.text((540, 1564), "Toca @lascorrelativasmurcianas arriba para leerlo completo", fill=(255, 218, 138, 245), font=f_cta_sub, anchor="mm")

    if total_slides > 1:
        sx = (W - (total_slides * 120 + (total_slides - 1) * 12)) // 2
        for i in range(total_slides):
            draw.rectangle(
                [(sx + i * 132, 1618), (sx + i * 132 + 120, 1623)],
                fill=((212, 175, 55, 245) if i == slide_idx else (244, 239, 230, 75)),
            )
    return ov


def construir_story_pro_mp4(
    tmp_dir: str,
    imagenes: list[Image.Image],
    etiqueta: str,
    titular: str,
    subtitulo: str,
    datos_pantalla: list[str],
    path_voz: str,
    path_srt: str,
    dur_voz: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
) -> None:
    dur_total, n = min(38.0, max(14.5, dur_voz + 1.8)), len(imagenes)
    trans_dur = 0.45 if n > 1 else 0.0
    dur_clip = max(3.0, (dur_total + (n - 1) * trans_dur) / n)
    frames_clip, clips = int(round(dur_clip * 30)), []
    ffmpeg_bin = _bin("ffmpeg")
    for idx, im in enumerate(imagenes):
        bg_p = os.path.join(tmp_dir, f"st_bg_{idx:02d}.jpg")
        ov_p = os.path.join(tmp_dir, f"st_ov_{idx:02d}.png")
        _preparar_fondo_fullbleed(im).convert("RGB").save(bg_p, quality=94)
        dato_idx = datos_pantalla[idx] if idx < len(datos_pantalla) else (datos_pantalla[-1] if datos_pantalla else "")
        _dibujar_capa_editorial_fullbleed(etiqueta, titular, subtitulo, dato_idx, idx, n).save(ov_p)
        zp = (
            f"z='1.0+0.10*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.45'"
            if idx % 2 == 0
            else f"z='1.10-0.08*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.52'"
        )
        clip_p = os.path.join(tmp_dir, f"st_clip_{idx:02d}.mp4")
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-loop", "1", "-i", bg_p, "-i", ov_p,
                "-filter_complex", f"[0:v]scale=1620:2880,zoompan={zp}:d={frames_clip}:s=1080x1920:fps=30[bg];[bg][1:v]overlay=0:0,format=yuv420p[v]",
                "-map", "[v]", "-t", f"{dur_clip:.3f}", "-r", "30",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", clip_p,
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120,
        )
        clips.append(clip_p)

    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F4EFE6,BackColour=&H99160B0A,BorderStyle=4,Outline=0,Shadow=0,MarginV=340,Alignment=2"
    inputs = [x for c in clips for x in ("-i", c)] + ["-i", path_voz, "-ss", str(marcha_start), "-i", audio_marcha]
    if len(clips) == 1:
        filter_v = f"[0:v]subtitles='{srt_esc}':force_style='{estilo}'[vout]"
    else:
        partes, prev = [f"[{i}:v]settb=AVTB[s{i}]" for i in range(len(clips))], "s0"
        for k in range(len(clips) - 1):
            offset_k = max(0.2, (k + 1) * dur_clip - (k + 1) * trans_dur)
            partes.append(f"[{prev}][s{k + 1}]xfade=transition=dissolve:duration={trans_dur:.2f}:offset={offset_k:.3f}[xf{k}]")
            prev = f"xf{k}"
        partes.append(f"[{prev}]subtitles='{srt_esc}':force_style='{estilo}'[vout]")
        filter_v = ";".join(partes)

    idx_v, idx_m = len(clips), len(clips) + 1
    filter_a = (
        f"[{idx_v}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,adelay=40|40,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=1.10,asplit=2[voz][voz_sc];"
        f"[{idx_m}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,afade=t=in:st=0:d=0.6,afade=t=out:st={dur_total - 1.4:.2f}:d=1.4,volume=0.22[mar_pre];"
        f"[mar_pre][voz_sc]sidechaincompress=threshold=0.035:ratio=3.5:attack=25:release=380[mar];"
        f"[voz][mar]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=7[aout]"
    )
    subprocess.run(
        [
            ffmpeg_bin, "-y", *inputs, "-filter_complex", f"{filter_v};{filter_a}",
            "-map", "[vout]", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", "30",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-maxrate", "2800k", "-bufsize", "5600k",
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_mp4,
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180,
    )


def subir_story_drive(mp4_bytes: bytes, filename: str) -> dict[str, object]:
    if not DRIVE_UPLOAD_URL or not url_publica_segura(DRIVE_UPLOAD_URL, verificar_dns=False):
        raise RuntimeError("Falta DRIVE_UPLOAD_URL válida en GitHub Secrets.")
    payload: dict[str, str] = {
        "folderId": DRIVE_FOLDER_ID or "HISTORIAS_IG",
        "fileName": filename,
        "mimeType": "video/mp4",
        "fileBase64": base64.b64encode(mp4_bytes).decode("utf-8"),
        **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {}),
    }
    r = requests.post(DRIVE_UPLOAD_URL, json=payload, allow_redirects=False, timeout=(15, 90))
    if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
        loc_u = str(r.headers["Location"])
        if url_publica_segura(loc_u, verificar_dns=False):
            for intento in range(3):
                time.sleep(1.2 + intento)
                recho = requests.get(loc_u, timeout=20)
                if recho.status_code == 200 and recho.text.strip().startswith("{"):
                    d: object = recho.json()
                    if isinstance(d, dict):
                        return {str(k): v for k, v in d.items()}
    elif r.status_code == 200 and r.text.strip().startswith("{"):
        d = r.json()
        if isinstance(d, dict):
            return {str(k): v for k, v in d.items()}
    time.sleep(2.0)
    rf = requests.get(
        DRIVE_UPLOAD_URL,
        params={
            "buscarArchivo": filename,
            "folderId": DRIVE_FOLDER_ID or "",
            **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {}),
        },
        timeout=20,
    )
    if rf.status_code == 200 and rf.text.strip().startswith("{"):
        df: object = rf.json()
        if isinstance(df, dict) and df.get("id"):
            return {str(k): v for k, v in df.items()}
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
        return "NORMAL" if (c0.startswith("FOTO_") or "FOTOTECA" in c3) else "FOTOTECA"
    return "FOTOTECA"


def main() -> None:
    print("==================================================")
    print("  CURADOR DE HISTORIAS DUAL v4.3 (ENCUADRE MUSEO)")
    print("==================================================")
    ahora_check = datetime.now(TZ_ES)
    autorizado, motivo_aut = comprobar_autorizacion_especialistas_ig(ahora_check)
    if not autorizado:
        print(f"⏸️ [DECISIÓN DE ESPECIALISTAS IG] Hoy NO se crea Story: {motivo_aut}")
        return
    print(f"✓ [ESPECIALISTAS IG AUTORIZAN STORY HOY] {motivo_aut}")

    modo_turno = determinar_turno_story()
    asegurar_pestana(
        "Historial_Historias_IG",
        ["ID_Post", "Fecha_Programada", "Titulo", "Estrategia", "Views_Story", "Reach_Story", "Shares_Story", "ID_Story_Meta"],
    )
    asegurar_pestana(
        "Programadas_IG",
        ["ID_Publicacion", "Cofradia", "Fecha_Programada", "Hora_Programada", "Timestamp_ISO", "Drive_Folder_Id", "File_IDs_JSON", "Caption", "Estado", "Resultado_IG", "Colaboradores", "Bloqueado", "Resultado_FB", "Limpieza_Drive"],
    )

    fotos_ya_usadas: set[str] = set()
    for r in leer_hoja("Historial_Historias_IG")[1:]:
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
    m_h = re.match(r"(\d{1,2}):(\d{2})", str(decision_aud.get("hora_es", "20:30")))
    hh, mm = (int(m_h.group(1)), int(m_h.group(2))) if m_h is not None else (20, 30)
    dt_prog = ahora_es.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if dt_prog <= ahora_es + timedelta(minutes=10):
        dt_prog = ahora_es + timedelta(minutes=20)
    iso_utc = dt_prog.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    if modo_turno == "FOTOTECA":
        candidatas = listar_fotos_disponibles_fototeca(FOTOTECA_FOLDER_ID, fotos_ya_usadas)
        if not candidatas:
            modo_turno = "NORMAL"
        else:
            foto_sel = candidatas[0]
            b_foto = descargar_drive_por_id(foto_sel["id"])
            if not b_foto:
                raise RuntimeError(f"No se pudo descargar {foto_sel['nombre']} de Drive.")
            with Image.open(io.BytesIO(b_foto)) as raw_im:
                img_pil = raw_im.convert("RGB")
            subtitulo, caja_sujeto = _analizar_contexto_y_encuadre_vision(img_pil)
            with tempfile.TemporaryDirectory() as tmp_dir:
                audio_marcha, start_sec = obtener_audio_marcha(tmp_dir)
                nombre_mp4 = f"story_foto_{int(time.time())}.mp4"
                out_mp4 = os.path.join(tmp_dir, nombre_mp4)
                construir_story_fotografia_inedita_mp4(
                    tmp_dir,
                    img_pil,
                    audio_marcha,
                    start_sec,
                    out_mp4,
                    subtitulo_contexto=subtitulo,
                    caja_sujeto=caja_sujeto,
                )
                with open(out_mp4, "rb") as f_vid:
                    file_id = str(subir_story_drive(f_vid.read(), nombre_mp4).get("id", ""))
            if not file_id:
                raise RuntimeError("Sin File ID tras subir Story de Fototeca.")
            _sheets_exec(
                sheets_svc.spreadsheets().values().append(
                    spreadsheetId=SHEET_ID,
                    range="'Programadas_IG'!A:N",
                    valueInputOption="RAW",
                    body={
                        "values": [
                            [
                                f"STORY_FOTO_{int(time.time() * 1000)}",
                                f"📱 STORY: Imágenes de nuestro pasado ({subtitulo[:35]})",
                                dt_prog.strftime("%d/%m/%Y"),
                                dt_prog.strftime("%H:%M:%S"),
                                iso_utc,
                                DRIVE_FOLDER_ID or "",
                                json.dumps({"tipo": "STORY", "videoFileId": file_id}),
                                "Fototeca Histórica • Imágenes de nuestro pasado",
                                "PROGRAMADO",
                                "",
                                "",
                                "",
                                "RIGOR_VERIFICADO_OK: Story Fototeca Inédita (encuadre fotográfico profesional, marcha solemne, 15s).",
                                "",
                            ]
                        ]
                    },
                )
            )
            _sheets_exec(
                sheets_svc.spreadsheets().values().append(
                    spreadsheetId=SHEET_ID,
                    range="'Historial_Historias_IG'!A:D",
                    valueInputOption="RAW",
                    body={
                        "values": [
                            [
                                f"FOTO_{foto_sel['id']}",
                                dt_prog.strftime("%d/%m/%Y %H:%M"),
                                f"Imágenes de nuestro pasado: {foto_sel['nombre']}",
                                "FOTOTECA_HISTORICA",
                            ]
                        ]
                    },
                )
            )
            print(f"-> [PROGRAMADO FOTOTECA] {foto_sel['nombre']} | {dt_prog.strftime('%d/%m/%Y %H:%M')}")
            return

    post_id = decision_aud["post_id"]
    with tempfile.TemporaryDirectory() as tmp_dir:
        imagenes, caption_post, post_fecha_es = descargar_post_y_caption(post_id)
        guion = redactar_y_verificar_guion_cliffhanger(caption_post, post_fecha_es, ahora_es)
        path_voz, path_srt = os.path.join(tmp_dir, "voz.mp3"), os.path.join(tmp_dir, "subs.srt")
        dur_voz = generar_voz_y_srt(str(guion["locucion"]), path_voz, path_srt)
        audio_marcha, start_sec = obtener_audio_marcha(tmp_dir)
        nombre_mp4 = f"story_{int(time.time())}.mp4"
        out_mp4 = os.path.join(tmp_dir, nombre_mp4)
        datos_raw = guion["datos_pantalla"]
        datos_lst = [str(x) for x in datos_raw] if isinstance(datos_raw, list) else []
        construir_story_pro_mp4(
            tmp_dir,
            imagenes,
            decision_aud.get("etiqueta_superior", "ARCHIVO HISTÓRICO"),
            str(guion["titular_historia"]),
            str(guion["subtitulo_historia"]),
            datos_lst,
            path_voz,
            path_srt,
            dur_voz,
            audio_marcha,
            start_sec,
            out_mp4,
        )
        with open(out_mp4, "rb") as f:
            file_id = str(subir_story_drive(f.read(), nombre_mp4).get("id", ""))
    if not file_id:
        raise RuntimeError("Sin File ID tras subir Story.")

    _sheets_exec(
        sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID,
            range="'Programadas_IG'!A:N",
            valueInputOption="RAW",
            body={
                "values": [
                    [
                        f"STORY_AUTO_{int(time.time() * 1000)}",
                        f"📱 STORY: {str(guion['titular_historia'])[:40]}",
                        dt_prog.strftime("%d/%m/%Y"),
                        dt_prog.strftime("%H:%M:%S"),
                        iso_utc,
                        DRIVE_FOLDER_ID or "",
                        json.dumps({"tipo": "STORY", "videoFileId": file_id}),
                        decision_aud.get("estrategia", ""),
                        "PROGRAMADO",
                        "",
                        "",
                        "",
                        f"RIGOR_VERIFICADO_OK: Story {guion['profundidad']} 9:16.",
                        "",
                    ]
                ]
            },
        )
    )
    _sheets_exec(
        sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID,
            range="'Historial_Historias_IG'!A:D",
            valueInputOption="RAW",
            body={
                "values": [
                    [
                        post_id,
                        dt_prog.strftime("%d/%m/%Y %H:%M"),
                        str(guion["titular_historia"]),
                        decision_aud.get("estrategia", ""),
                    ]
                ]
            },
        )
    )
    print(f"-> [PROGRAMADO RESCATE] Story {guion['profundidad']} | {dt_prog.strftime('%d/%m/%Y %H:%M')}")


if __name__ == "__main__":
    main()
