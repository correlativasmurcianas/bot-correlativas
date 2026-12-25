import asyncio
import base64
import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import wave
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import edge_tts
import numpy as np
import requests
from curl_cffi import requests as cffi_requests
from google import genai
from google.genai import types
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from PIL import Image, ImageDraw, ImageFont

import meta_api

try:
    import anti_slop_es
except Exception:
    anti_slop_es = None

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

GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()

try:
    import ia_comite
    MODELOS_GEMINI = ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=True)
    MODELOS_GEMINI_TTS = ia_comite.descubrir_modelos_gemini_tts()
except Exception:
    ia_comite = None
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
    "- estante, cabo de andas, mayordomo, penitente, capuz, túnica, enaguas, sená, cíngulo, "
    "medias de repizco, ligas, esparteñas, burlas, caramelos, trono / paso, tarima."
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


def _sheets_exec(req):
    for intento in range(4):
        try:
            return req.execute()
        except Exception as e:
            status = getattr(getattr(e, "resp", None), "status", None)
            if status in (429, 500, 503) and intento < 3:
                time.sleep(10 * (intento + 1))
                continue
            raise


def calcular_domingo_resurreccion(anio: int) -> date:
    a, b, c = anio % 19, anio // 100, anio % 100
    d, e, f = b // 4, b % 4, (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    return date(anio, mes, ((h + l - 7 * m + 114) % 31) + 1)


def contexto_temporal_y_liturgico(caption: str, post_fecha_es: str, ahora_es: datetime) -> str:
    hoy_str = ahora_es.strftime("%d/%m/%Y")
    res_hoy = calcular_domingo_resurreccion(ahora_es.year)
    ramos_hoy = res_hoy - timedelta(days=7)
    estado_actual = f"YA PASÓ en {ramos_hoy.strftime('%d/%m/%Y')}–{res_hoy.strftime('%d/%m/%Y')}" if ahora_es.date() > res_hoy else f"es del {ramos_hoy.strftime('%d/%m/%Y')} al {res_hoy.strftime('%d/%m/%Y')}"
    lineas = [
        f"FECHA REAL DE HOY EN ESPAÑA: {hoy_str}. La Semana Santa de {ahora_es.year} {estado_actual}.",
        f"Publicación promocionada del {post_fecha_es}." if post_fecha_es else "",
        "PROHIBIDO hablar en presente o futuro como si la procesión estuviera por venir. Presenta SIEMPRE la historia como hallazgo de archivo.",
    ]
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](18\d{2}|19\d{2}|20\d{2})", caption or "")
    if m:
        try:
            f_doc = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            ramos = calcular_domingo_resurreccion(f_doc.year) - timedelta(days=7)
            lineas.append(f"Fecha documento histórico: {f_doc.strftime('%d/%m/%Y')} (Ramos {f_doc.year}={ramos.strftime('%d/%m/%Y')}).")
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
    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    if nombre not in {s["properties"]["title"] for s in meta.get("sheets", [])}:
        _sheets_exec(sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": nombre}}}]}))
        _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1", valueInputOption="RAW", body={"values": [cabecera]}))


def leer_hoja(nombre: str) -> list[list]:
    try:
        return _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1:Z")).get("values", [])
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
    if ia_comite is not None:
        return ia_comite._extraer_json(texto)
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
    if ia_comite is not None:
        d = ia_comite.analizar_texto_multimotor(prompt, max_seg=60)
        if isinstance(d, dict):
            return d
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
    if anti_slop_es is not None:
        return anti_slop_es.limpiar_tics_seguros_es(texto, depurar_murcia=True)
    for pat, rep in ((r"\bcabos?\s+de\s+varas?\b", "cabo de andas"), (r"\bcapataz\b", "cabo de andas"), (r"\bcostaleros\b", "estantes"), (r"\bcostalero\b", "estante"), (r"\bcapirotes\b", "capuces"), (r"\bcapirote\b", "capuz")):
        texto = re.sub(pat, rep, texto, flags=re.IGNORECASE)
    return texto


def _normalizar_fecha_dmy(fecha_txt: str) -> str:
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", str(fecha_txt or "").strip())
    return f"{int(m.group(1))}/{int(m.group(2))}/{int(m.group(3))}" if m else str(fecha_txt or "").strip()


def comprobar_autorizacion_especialistas_ig(ahora_es: datetime) -> tuple[bool, str]:
    if os.environ.get("FORZAR_STORY", "").strip().lower() in ("true", "1", "si"):
        return True, "Forzado manualmente por el editor."

    ayer_es = ahora_es - timedelta(days=1)
    hoy_norm, ayer_norm = f"{ahora_es.day}/{ahora_es.month}/{ahora_es.year}", f"{ayer_es.day}/{ayer_es.month}/{ayer_es.year}"
    mapa = _leer_mapa_auditoria()

    prog_rows, posts_hoy = leer_hoja("Programadas_IG"), []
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
        if len(r) >= 2 and str(r[0]).strip() != "STORY_IG" and _normalizar_fecha_dmy(r[1]) in (hoy_norm, ayer_norm):
            return False, f"Ya se registró una Story reciente el {r[1]}."

    fec_dec = mapa.get("Fecha decisión Story", "")
    if _normalizar_fecha_dmy(fec_dec) == hoy_norm and mapa.get("Publicar Story hoy (SI/NO)") in ("SI", "NO"):
        return (mapa["Publicar Story hoy (SI/NO)"] == "SI"), mapa.get("Motivo decisión Story hoy", "Decisión directa de Auditoria_IG de hoy.")

    ult_stories = [f"{r[1] if len(r) > 1 else ''}: {r[2] if len(r) > 2 else ''}" for r in hist_rows[1:][-5:]]
    dec = llamar_ia_json(
        f"Director de Estrategia @lascorrelativasmurcianas. Hoy {ahora_es.strftime('%A %d/%m/%Y %H:%M')}.\n"
        f"Auditoría: {mapa.get('Resumen ejecutivo', '-')}\nMuro hoy: {json.dumps(posts_hoy, ensure_ascii=False)}\n"
        f"Últimas Stories: {json.dumps(ult_stories, ensure_ascii=False)}\n"
        'SOLO JSON: {"publicar_hoy": true/false, "motivo": "..."}',
        preferir_groq=False,
    )
    if dec and "publicar_hoy" in dec:
        return bool(dec["publicar_hoy"]), str(dec.get("motivo") or "Evaluación estratégica.")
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
                r = requests.get(url, headers=headers, timeout=30, allow_redirects=True) if metodo == "requests" else cffi_requests.get(url, headers=headers, impersonate="chrome", timeout=30)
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
    for q in (
        "(name = 'logo_corporativo_fijo.jpeg' or name = 'logo_corporativo_fijo.png' or name = 'logo.png') and trashed = false",
        "(name contains 'logo_corporativo' or name contains 'extra_logo') and trashed = false",
    ):
        try:
            files = drive_svc.files().list(q=q, pageSize=3, fields="files(id, name)", includeItemsFromAllDrives=True, supportsAllDrives=True).execute().get("files") or []
            if files:
                b = descargar_drive_por_id(files[0]["id"])
                if b:
                    with Image.open(io.BytesIO(b)) as im:
                        return im.convert("RGBA")
        except Exception:
            pass
    return None


def descargar_drive_por_id(file_id: str) -> bytes:
    if not file_id:
        return b""
    try:
        with io.BytesIO() as fh:
            downloader = MediaIoBaseDownload(fh, drive_svc.files().get_media(fileId=file_id, supportsAllDrives=True))
            done = False
            while not done:
                _, done = downloader.next_chunk()
            data = fh.getvalue()
            if data and len(data) > 300:
                return data
    except Exception:
        pass
    s = cffi_requests.Session(impersonate="chrome")
    try:
        for url in (f"https://drive.google.com/uc?export=download&id={file_id}", f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t", f"https://lh3.googleusercontent.com/d/{file_id}=s2400"):
            try:
                r = s.get(url, timeout=25)
                if r.status_code == 200 and len(r.content) > 300 and "text/html" not in (r.headers.get("content-type") or "").lower():
                    return r.content
            except Exception:
                pass
    finally:
        try:
            s.close()
        except Exception:
            pass
    return b""


def listar_fotos_disponibles_fototeca(folder_id: str, ids_usados: set) -> list[dict]:
    out = []
    palabras_excluidas = ("logo", "escudo", "marca", "watermark", "lcm", "cover", "portada")
    try:
        pt = None
        while True:
            r = drive_svc.files().list(q=f"'{folder_id}' in parents and trashed = false", pageSize=100, pageToken=pt, fields="nextPageToken, files(id, name, mimeType)", includeItemsFromAllDrives=True, supportsAllDrives=True).execute()
            for f in r.get("files", []):
                fid, nom = str(f.get("id") or "").strip(), str(f.get("name") or "").strip()
                nom_l, mime = nom.lower(), str(f.get("mimeType") or "").lower()
                if any(p in nom_l for p in palabras_excluidas):
                    continue
                if "image" in mime or os.path.splitext(nom_l)[1] in (".jpg", ".jpeg", ".png", ".webp", ".jfif"):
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
    """Identifica escena/cofradía usando la cascada Visión completa (incl. Z.AI glm-4.6v-flash)."""
    try:
        with io.BytesIO() as buf:
            img_pil.convert("RGB").resize((768, 768), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=82)
            jpg_b = buf.getvalue()
        p = (
            "Foto histórica de la Semana Santa de Murcia capital. "
            "Identifica en MÁXIMO 5 PALABRAS qué cofradía, templo o paso se aprecia "
            "(ej: 'Cofradía de Jesús • Años 50'). Si no es seguro, pon 'Archivo Histórico de Murcia'.\n"
            'SOLO JSON: {"subtitulo": "..."}'
        )
        if ia_comite is not None:
            d = ia_comite.analizar_documento_multimotor(jpg_b, "image/jpeg", p, max_seg=45)
            if isinstance(d, dict) and str(d.get("subtitulo") or "").strip():
                txt = re.sub(r"[*_#\[\]\"]", "", str(d["subtitulo"])).strip()
                if txt and len(txt) <= 50 and "no puedo" not in txt.lower():
                    return txt
    except Exception:
        pass
    return "Archivo Histórico de Murcia"


def construir_story_fotografia_inedita_mp4(tmp_dir: str, img_pil: Image.Image, audio_marcha: str, marcha_start: int, out_mp4: str, subtitulo_contexto: str = "Archivo Histórico de Murcia") -> str:
    W, H, fps, duracion = 1080, 1920, 30, 15.0
    frames_total = int(round(duracion * fps))
    src = img_pil.convert("RGB")
    rw, rh = src.size
    ratio_src, ratio_dst = rw / max(1, rh), W / H
    nh, nw = (int(round(H * 1.45)), int(round(H * 1.45 * ratio_src))) if ratio_src >= ratio_dst else (int(round(W * 1.45 / ratio_src)), int(round(W * 1.45)))
    hi_res = src.resize((nw, nh), Image.Resampling.LANCZOS)
    cx, cy = (nw - int(W * 1.45)) // 2, (nh - int(H * 1.45)) // 2
    full_bleed = hi_res.crop((cx, cy, cx + int(W * 1.45), cy + int(H * 1.45)))

    arr = np.array(full_bleed, dtype=np.float32)
    ys = np.arange(arr.shape[0], dtype=np.float32)[:, None]
    dark = np.clip(np.maximum(np.clip((450.0 - ys) / 450.0, 0.0, 1.0) ** 1.3 * 0.88, np.clip((ys - (arr.shape[0] - 620.0)) / 620.0, 0.0, 1.0) ** 1.2 * 0.90), 0.0, 0.93)[:, :, None]
    bg_path = os.path.join(tmp_dir, "foto_bg_hires.jpg")
    Image.fromarray(np.clip(arr * (1.0 - dark) + np.array([16.0, 9.0, 9.0], dtype=np.float32) * dark, 0, 255).astype(np.uint8)).save(bg_path, quality=94)

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    f_top, f_titulo, f_sub, f_pie, f_pie_sub = cargar_fuente(FONT_SERIF_BOLD, 21), cargar_fuente(FONT_SERIF_BOLD, 46), cargar_fuente(FONT_SERIF_ITALIC, 24), cargar_fuente(FONT_SERIF_BOLD, 22), cargar_fuente(FONT_SERIF_ITALIC, 18)
    draw.rectangle([(32, 32), (W - 32, H - 32)], outline=(212, 175, 55, 130), width=2)
    draw.text((W // 2, 115), "L A S   C O R R E L A T I V A S   M U R C I A N A S", fill=(212, 175, 55, 245), font=f_top, anchor="mm")
    draw.line([(310, 142), (770, 142)], fill=(212, 175, 55, 160), width=2)
    draw.text((W // 2 + 3, 203), "Imágenes de nuestro pasado", fill=(0, 0, 0, 220), font=f_titulo, anchor="mm")
    draw.text((W // 2, 200), "Imágenes de nuestro pasado", fill=(245, 240, 230, 255), font=f_titulo, anchor="mm")
    if subtitulo_contexto:
        draw.text((W // 2 + 1, 256), subtitulo_contexto[:45], fill=(0, 0, 0, 200), font=f_sub, anchor="mm")
        draw.text((W // 2, 255), subtitulo_contexto[:45], fill=(229, 216, 191, 245), font=f_sub, anchor="mm")

    logo_img = _obtener_logo_corporativo_pil()
    bx1, by1 = (W - 540) // 2, 1715
    draw.rounded_rectangle([(bx1, by1), (bx1 + 540, by1 + 120)], radius=22, fill=(18, 9, 9, 230), outline=(212, 175, 55, 230), width=2)
    if logo_img is not None:
        logo_circ = _recortar_logo_circular(logo_img, 94)
        overlay.paste(logo_circ, (bx1 + 16, by1 + 13), logo_circ)
        tx = bx1 + 128
    else:
        tx = bx1 + 26
    draw.text((tx, by1 + 45), "@lascorrelativasmurcianas", fill=(212, 175, 55, 255), font=f_pie, anchor="lm")
    draw.text((tx, by1 + 78), "Fototeca Histórica de Murcia", fill=(244, 239, 230, 230), font=f_pie_sub, anchor="lm")

    ov_path = os.path.join(tmp_dir, "foto_overlay.png")
    overlay.save(ov_path)
    zp = f"z='1.0+0.07*(on/{frames_total})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*(0.48+0.02*cos(on/100))'"
    vf = f"[0:v]scale=1620:2880,zoompan={zp}:d={frames_total}:s=1080x1920:fps={fps}[zoomed];[zoomed][1:v]overlay=0:0,format=yuv420p[vout]"
    af = f"[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{duracion:.2f},dynaudnorm=f=150:g=15,afade=t=in:st=0:d=1.2,afade=t=out:st={duracion-2.5:.2f}:d=2.5,volume=0.32,alimiter=limit=0.89:attack=5:release=50:level=0[aout]"
    subprocess.run(["ffmpeg", "-y", "-loop", "1", "-i", bg_path, "-i", ov_path, "-ss", str(marcha_start), "-i", audio_marcha, "-filter_complex", f"{vf};{af}", "-map", "[vout]", "-map", "[aout]", "-t", f"{duracion:.2f}", "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out_mp4], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return out_mp4


def elegir_post_y_hora_con_agentes():
    metricas = leer_hoja("Metricas_Posts_IG")
    if len(metricas) <= 1:
        raise RuntimeError("No hay datos en 'Metricas_Posts_IG'.")
    aud_resumen = "\n".join(" | ".join(r[:4]) for r in leer_hoja("Auditoria_IG")[:20])
    asegurar_pestana("Historial_Historias_IG", ["ID_Post", "Fecha_Programada", "Titulo", "Estrategia", "Views_Story", "Reach_Story", "Shares_Story", "ID_Story_Meta"])
    recientes_ids = {r[0] for r in leer_hoja("Historial_Historias_IG")[1:][-12:] if r}
    candidatos = [{"id": r[0], "fecha": r[1] if len(r) > 1 else "", "formato": r[4] if len(r) > 4 else "", "views": r[5] if len(r) > 5 else "0", "reach": r[6] if len(r) > 6 else "0", "saved": r[7] if len(r) > 7 else "0", "shares": r[8] if len(r) > 8 else "0", "tasa_guardado_pct": r[12] if len(r) > 12 else "0", "gancho": r[17] if len(r) > 17 else ""} for r in metricas[1:] if r and r[0] and r[0] not in recientes_ids] or [{"id": r[0], "fecha": r[1], "tasa_guardado_pct": r[12], "gancho": r[17]} for r in metricas[1:] if r and r[0]]
    ahora_es = datetime.now(TZ_ES)
    dec = llamar_ia_json(f"Director de Estrategia @lascorrelativasmurcianas. Hoy {ahora_es.strftime('%A %d/%m/%Y %H:%M')}.\nAUDITORÍA:\n{aud_resumen}\nCANDIDATAS:\n{json.dumps(candidatos[:30], ensure_ascii=False)}\nSOLO JSON: {{\"post_id\":\"...\",\"estrategia\":\"...\",\"hora_es\":\"HH:MM\",\"etiqueta_superior\":\"MAX 4 PALABRAS\"}}")
    if not dec or not dec.get("post_id"):
        mejor = sorted(candidatos, key=lambda x: float(str(x.get("tasa_guardado_pct", 0)).replace(",", ".") or 0), reverse=True)[0]
        dec = {"post_id": mejor["id"], "estrategia": "Rescate por Tasa de Guardados", "hora_es": "20:30", "etiqueta_superior": "ARCHIVO HISTÓRICO"}
    return dec


def descargar_post_y_caption(post_id: str) -> tuple[list[Image.Image], str, str]:
    global META_GRAPH_VERSION
    META_GRAPH_VERSION = meta_api.resolver_version_meta(META_IG_ID, META_TOKEN, sheets_svc, SHEET_ID)
    r = cffi_requests.get(meta_api.meta_url(post_id, META_GRAPH_VERSION), params={"fields": "id,caption,timestamp,media_type,media_url,thumbnail_url,children{media_type,media_url,thumbnail_url}", "access_token": META_TOKEN}, timeout=20).json()
    if meta_api.es_error_version_obsoleta(r):
        META_GRAPH_VERSION = meta_api.resolver_version_meta(META_IG_ID, META_TOKEN, sheets_svc, SHEET_ID, forzar_probe=True)
        r = cffi_requests.get(meta_api.meta_url(post_id, META_GRAPH_VERSION), params={"fields": "id,caption,timestamp,media_type,media_url,thumbnail_url,children{media_type,media_url,thumbnail_url}", "access_token": META_TOKEN}, timeout=20).json()
    if "error" in r:
        raise RuntimeError(f"Error leyendo post {post_id}: {r['error']}")
    caption, post_fecha_es = (r.get("caption") or "").strip(), ""
    if r.get("timestamp"):
        try:
            post_fecha_es = datetime.strptime(r["timestamp"], "%Y-%m-%dT%H:%M:%S%z").astimezone(TZ_ES).strftime("%d/%m/%Y")
        except Exception:
            pass
    urls_img = []
    if r.get("children") and r["children"].get("data"):
        hijos = r["children"]["data"]
        for i in dict.fromkeys([0] + ([1] if len(hijos) >= 3 else []) + ([len(hijos) // 2] if len(hijos) >= 5 else []) + ([len(hijos) - 1] if len(hijos) >= 2 else [])):
            u = hijos[i].get("thumbnail_url") if hijos[i].get("media_type") == "VIDEO" else hijos[i].get("media_url")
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
            with Image.open(io.BytesIO(resp.content)) as im:
                imagenes.append(im.convert("RGBA"))
    if not imagenes:
        raise RuntimeError(f"No se pudieron descargar imágenes del post {post_id}.")
    return imagenes, caption, post_fecha_es


def redactar_y_verificar_guion_cliffhanger(caption_post: str, post_fecha_es: str, ahora_es: datetime) -> dict:
    ctx_temp, mapa_aud = contexto_temporal_y_liturgico(caption_post, post_fecha_es, ahora_es), _leer_mapa_auditoria()
    ganchos_top = mapa_aud.get("Qué funciona en tus Top 5", "") + "\n" + mapa_aud.get("5 Ganchos listos para usar", "")
    d = llamar_ia_json(
        f"""Eres Director Editorial de 'Las Correlativas Murcianas' (Murcia capital).
{ctx_temp}
{LEXICO_MURCIANO_REGLA}
Patrones Top IG:\n{ganchos_top[:700]}
Caption:\n{caption_post[:2200]}
Crea una Story cliffhanger con 'profundidad' ('BREVE_IMPACTO' 45-55 pal. o 'CRONICA_RICA' 68-85 pal.), 'titular_historia' (máx 8 pal.), 'subtitulo_historia' (máx 7 pal.), 'datos_pantalla' (2-3 frases con hechos/citas « ») y 'locucion' (sin cliches IA, invitando a tocar el perfil arriba).
SOLO JSON: {{"profundidad":"BREVE_IMPACTO|CRONICA_RICA","titular_historia":"...","subtitulo_historia":"...","datos_pantalla":["..."],"locucion":"..."}}""",
        preferir_groq=False,
    ) or {"profundidad": "CRONICA_RICA", "titular_historia": "El documento olvidado que explica esta cofradía", "subtitulo_historia": "Hemeroteca Histórica de Murcia", "datos_pantalla": ["Testimonio conservado en nuestra hemeroteca murciana.", "Consulta el facsímil original completo en el muro."], "locucion": "Este documento de la hemeroteca murciana guarda detalles poco conocidos sobre nuestra Semana Santa. Toca nuestro perfil arriba para leerlo."}

    ver = llamar_ia_json(
        f"Verificador Temporal y de Léxico Murciano.\n{ctx_temp}\n{LEXICO_MURCIANO_REGLA}\nCaption: {caption_post[:1400]}\nBorrador: {json.dumps(d, ensure_ascii=False)}\n"
        'SOLO JSON: {"aprobado":true/false,"motivo":"...","titular_corregido":"...","datos_pantalla_corregidos":["..."],"locucion_corregida":"..."}',
        preferir_groq=True,
    )
    if ver and ver.get("aprobado") is False and ver.get("locucion_corregida"):
        d["titular_historia"] = ver.get("titular_corregido") or d["titular_historia"]
        if isinstance(ver.get("datos_pantalla_corregidos"), list) and ver["datos_pantalla_corregidos"]:
            d["datos_pantalla"] = ver["datos_pantalla_corregidos"]
        d["locucion"] = ver["locucion_corregida"]

    loc = _sanear_palabros_murcia(re.sub(r"\s+", " ", re.sub(r"[*_#\[\]@]", "", str(d.get("locucion", "")))).strip())
    tit = _sanear_palabros_murcia(re.sub(r"[*_#\[\]]", "", str(d.get("titular_historia", "Hallazgo en nuestro archivo"))).strip())
    sub = _sanear_palabros_murcia(re.sub(r"[*_#\[\]]", "", str(d.get("subtitulo_historia", "Archivo de Murcia"))).strip())
    datos_p = [_sanear_palabros_murcia(re.sub(r"[*_#\[\]]", "", str(x)).strip()) for x in (d.get("datos_pantalla") or []) if str(x).strip()]
    return {"profundidad": str(d.get("profundidad") or "CRONICA_RICA").upper(), "titular_historia": tit, "subtitulo_historia": sub, "datos_pantalla": datos_p, "locucion": loc}


def _formato_tiempo_srt(segundos: float) -> str:
    ms = max(0, int(round(segundos * 1000)))
    return f"{ms//3600000:02d}:{(ms%3600000)//60000:02d}:{(ms%60000)//1000:02d},{ms%1000:03d}"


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
    estilo = "Mature adult male Spanish documentary narrator from Spain (Castilian accent). Deep warm baritone voice."
    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options={"api_version": "v1beta", "timeout": 45_000})
        for mod in MODELOS_GEMINI_TTS:
            try:
                sc = types.SpeechConfig(voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")), language_code="es-ES")
                resp = client.models.generate_content(model=mod, contents=[{"role": "user", "parts": [{"text": texto, "speech_metadata": {"style": estilo}}]}], config=types.GenerateContentConfig(response_modalities=["AUDIO"], speech_config=sc))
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
    comm = edge_tts.Communicate(texto, VOZ_NARRACION_RESPALDO, rate="-3%", pitch="-8Hz", boundary="WordBoundary")
    eventos = []
    with open(path_mp3, "wb") as f_out:
        async for chunk in comm.stream():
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
        pass
    eventos = []
    if ok_gemini:
        duracion = obtener_duracion_audio(path_mp3)
        palabras = [w for w in texto.split() if w.strip()]
        pesos = [max(2.0, float(len(w)) + (1.3 if w.endswith((".", "!", "?")) else 0.7 if w.endswith((",", ";", ":")) else 0.0)) for w in palabras]
        tot, cur_t = (sum(pesos) or 1.0), 0.05
        for w, p in zip(palabras, pesos):
            dw = max(0.08, (duracion - 0.1) * (p / tot))
            eventos.append((cur_t, cur_t + dw, w))
            cur_t += dw
    else:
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
    nh, nw = (H, int(round(H * (rw / max(1, rh))))) if (rw / max(1, rh) >= W / H) else (int(round(W / (rw / max(1, rh)))), W)
    full = src.resize((nw, nh), Image.Resampling.LANCZOS).crop(((nw - W) // 2, (nh - H) // 2, (nw - W) // 2 + W, (nh - H) // 2 + H))
    arr, ys = np.array(full, dtype=np.float32) * np.array([1.0, 0.96, 0.91], dtype=np.float32), np.arange(H, dtype=np.float32)[:, None]
    dark = np.clip(np.maximum(np.maximum(np.clip((600.0 - ys) / 600.0, 0.0, 1.0) ** 1.3 * 0.88, np.clip((ys - 1080.0) / 840.0, 0.0, 1.0) ** 1.2 * 0.92), 0.14), 0.0, 0.93)[:, :, None]
    return Image.fromarray(np.clip(arr * (1.0 - dark) + np.array([22.0, 11.0, 10.0], dtype=np.float32) * dark, 0, 255).astype(np.uint8)).convert("RGBA")


def _dibujar_capa_editorial_fullbleed(etiqueta: str, titular: str, subtitulo: str, dato_escena: str, slide_idx: int, total_slides: int) -> Image.Image:
    W, H = 1080, 1920
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(ov)
    f_tit, f_sub, f_dato, f_cta, f_cta_sub = cargar_fuente(FONT_SERIF_BOLD, 46), cargar_fuente(FONT_SERIF_ITALIC, 25), cargar_fuente(FONT_SERIF_ITALIC, 26), cargar_fuente(FONT_SERIF_BOLD, 23), cargar_fuente(FONT_SERIF_ITALIC, 20)
    draw.rectangle([(34, 34), (1046, 1886)], outline=(212, 175, 55, 130), width=2)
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
        draw.rounded_rectangle([(84, 1545 - alto_box), (996, 1545)], radius=10, fill=(24, 12, 11, 210), outline=(212, 175, 55, 155), width=1)
        yd = 1545 - alto_box + 26
        for ld in lineas_d:
            draw.text((540, yd), ld, fill=(244, 239, 230, 250), font=f_dato, anchor="mm")
            yd += 36
    draw.rounded_rectangle([(120, 1595), (960, 1705)], radius=12, fill=(106, 27, 26, 230), outline=(212, 175, 55, 220), width=2)
    draw.text((540, 1632), "CRÓNICA Y FACSÍMIL ORIGINAL EN EL MURO", fill=(244, 239, 230, 255), font=f_cta, anchor="mm")
    draw.text((540, 1672), "Toca @lascorrelativasmurcianas arriba para leerlo completo", fill=(255, 218, 138, 245), font=f_cta_sub, anchor="mm")
    if total_slides > 1:
        sx = (W - (total_slides * 120 + (total_slides - 1) * 12)) // 2
        for i in range(total_slides):
            draw.rectangle([(sx + i * 132, 1742), (sx + i * 132 + 120, 1747)], fill=((212, 175, 55, 245) if i == slide_idx else (244, 239, 230, 75)))
    return ov


def construir_story_pro_mp4(tmp_dir, imagenes, etiqueta, titular, subtitulo, datos_pantalla, path_voz, path_srt, dur_voz, audio_marcha, marcha_start, out_mp4):
    dur_total, n = min(38.0, max(14.5, dur_voz + 1.8)), len(imagenes)
    trans_dur = 0.45 if n > 1 else 0.0
    dur_clip = max(3.0, (dur_total + (n - 1) * trans_dur) / n)
    frames_clip, clips = int(round(dur_clip * 30)), []
    for idx, im in enumerate(imagenes):
        bg_p, ov_p = os.path.join(tmp_dir, f"st_bg_{idx:02d}.jpg"), os.path.join(tmp_dir, f"st_ov_{idx:02d}.png")
        _preparar_fondo_fullbleed(im).convert("RGB").save(bg_p, quality=94)
        _dibujar_capa_editorial_fullbleed(etiqueta, titular, subtitulo, datos_pantalla[idx] if idx < len(datos_pantalla) else (datos_pantalla[-1] if datos_pantalla else ""), idx, n).save(ov_p)
        zp = f"z='1.0+0.12*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.45'" if idx % 2 == 0 else f"z='1.12-0.10*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.52'"
        clip_p = os.path.join(tmp_dir, f"st_clip_{idx:02d}.mp4")
        subprocess.run(["ffmpeg", "-y", "-loop", "1", "-i", bg_p, "-i", ov_p, "-filter_complex", f"[0:v]scale=1620:2880,zoompan={zp}:d={frames_clip}:s=1080x1920:fps=30[bg];[bg][1:v]overlay=0:0,format=yuv420p[v]", "-map", "[v]", "-t", f"{dur_clip:.3f}", "-r", "30", "-c:v", "libx264", "-preset", "fast", "-crf", "23", clip_p], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        clips.append(clip_p)

    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F4EFE6,BackColour=&H99160B0A,BorderStyle=4,Outline=0,Shadow=0,MarginV=245,Alignment=2"
    inputs = [x for c in clips for x in ("-i", c)] + ["-i", path_voz, "-ss", str(marcha_start), "-i", audio_marcha]
    if len(clips) == 1:
        filter_v = f"[0:v]subtitles='{srt_esc}':force_style='{estilo}'[vout]"
    else:
        partes, prev = [f"[{i}:v]settb=AVTB[s{i}]" for i in range(len(clips))], "s0"
        for k in range(len(clips) - 1):
            partes.append(f"[{prev}][s{k+1}]xfade=transition=dissolve:duration={trans_dur:.2f}:offset={max(0.2, (k + 1) * dur_clip - (k + 1) * trans_dur):.3f}[xf{k}]")
            prev = f"xf{k}"
        partes.append(f"[{prev}]subtitles='{srt_esc}':force_style='{estilo}'[vout]")
        filter_v = ";".join(partes)

    idx_v, idx_m = len(clips), len(clips) + 1
    filter_a = (
        f"[{idx_v}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,loudnorm=I=-16:TP=-2.0:LRA=9,adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,asplit=2[voz][voz_sc];"
        f"[{idx_m}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,afade=t=in:st=0:d=0.8,afade=t=out:st={dur_total-1.4:.2f}:d=1.4,volume=0.24[mar_pre];"
        f"[mar_pre][voz_sc]sidechaincompress=threshold=0.03:ratio=4:attack=40:release=420[mar];"
        f"[voz][mar]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0,alimiter=limit=0.89:attack=5:release=50:level=0[aout]"
    )
    subprocess.run(["ffmpeg", "-y"] + inputs + ["-filter_complex", f"{filter_v};{filter_a}", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", "30", "-c:v", "libx264", "-crf", "24", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out_mp4], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def subir_story_drive(mp4_bytes: bytes, filename: str) -> dict:
    if not DRIVE_UPLOAD_URL:
        raise RuntimeError("Falta DRIVE_UPLOAD_URL en GitHub Secrets.")
    payload = {"folderId": DRIVE_FOLDER_ID or "HISTORIAS_IG", "fileName": filename, "mimeType": "video/mp4", "fileBase64": base64.b64encode(mp4_bytes).decode("utf-8"), **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {})}
    r = requests.post(DRIVE_UPLOAD_URL, json=payload, allow_redirects=False, timeout=(15, 90))
    if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
        for intento in range(3):
            time.sleep(1.2 + intento)
            recho = requests.get(r.headers["Location"], timeout=20)
            if recho.status_code == 200 and recho.text.strip().startswith("{"):
                return recho.json()
    elif r.status_code == 200 and r.text.strip().startswith("{"):
        return r.json()
    time.sleep(2.0)
    rf = requests.get(DRIVE_UPLOAD_URL, params={"buscarArchivo": filename, "folderId": DRIVE_FOLDER_ID or "", **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {})}, timeout=20)
    if rf.status_code == 200 and rf.text.strip().startswith("{") and rf.json().get("id"):
        return rf.json()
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
        c0, c3 = str(r[0] if len(r) > 0 else "").strip(), str(r[3] if len(r) > 3 else "").strip().upper()
        if c0 == "STORY_IG" or "CAPTURA" in c3:
            continue
        return "NORMAL" if (c0.startswith("FOTO_") or "FOTOTECA" in c3) else "FOTOTECA"
    return "FOTOTECA"


def main():
    print("==================================================")
    print("  CURADOR DE HISTORIAS DUAL v3.1 (Z.AI + AUDIO TV)")
    print("==================================================")
    ahora_check = datetime.now(TZ_ES)
    autorizado, motivo_aut = comprobar_autorizacion_especialistas_ig(ahora_check)
    if not autorizado:
        print(f"⏸️ [DECISIÓN DE ESPECIALISTAS IG] Hoy NO se crea Story: {motivo_aut}")
        return
    print(f"✓ [ESPECIALISTAS IG AUTORIZAN STORY HOY] {motivo_aut}")

    modo_turno = determinar_turno_story()
    asegurar_pestana("Historial_Historias_IG", ["ID_Post", "Fecha_Programada", "Titulo", "Estrategia", "Views_Story", "Reach_Story", "Shares_Story", "ID_Story_Meta"])
    asegurar_pestana("Programadas_IG", ["ID_Publicacion", "Cofradia", "Fecha_Programada", "Hora_Programada", "Timestamp_ISO", "Drive_Folder_Id", "File_IDs_JSON", "Caption", "Estado", "Resultado_IG", "Colaboradores", "Bloqueado", "Resultado_FB", "Limpieza_Drive"])

    fotos_ya_usadas = set()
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
    hh, mm = (int(m_h.group(1)), int(m_h.group(2))) if m_h else (20, 30)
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
            subtitulo = _analizar_contexto_foto_vision(img_pil)
            with tempfile.TemporaryDirectory() as tmp_dir:
                audio_marcha, start_sec = obtener_audio_marcha(tmp_dir)
                nombre_mp4 = f"story_foto_{int(time.time())}.mp4"
                out_mp4 = os.path.join(tmp_dir, nombre_mp4)
                construir_story_fotografia_inedita_mp4(tmp_dir, img_pil, audio_marcha, start_sec, out_mp4, subtitulo_contexto=subtitulo)
                with open(out_mp4, "rb") as f_vid:
                    file_id = subir_story_drive(f_vid.read(), nombre_mp4).get("id", "")
            if not file_id:
                raise RuntimeError("Sin File ID tras subir Story de Fototeca.")
            _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range="'Programadas_IG'!A:N", valueInputOption="RAW", body={"values": [[f"STORY_FOTO_{int(time.time() * 1000)}", f"📱 STORY: Imágenes de nuestro pasado ({subtitulo[:35]})", dt_prog.strftime("%d/%m/%Y"), dt_prog.strftime("%H:%M:%S"), iso_utc, DRIVE_FOLDER_ID or "", json.dumps({"tipo": "STORY", "videoFileId": file_id}), "Fototeca Histórica • Imágenes de nuestro pasado", "PROGRAMADO", "", "", "", "RIGOR_VERIFICADO_OK: Story Fototeca Inédita (sin locución, marcha solemne, 15s).", ""]]}))
            _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range="'Historial_Historias_IG'!A:D", valueInputOption="RAW", body={"values": [[f"FOTO_{foto_sel['id']}", dt_prog.strftime("%d/%m/%Y %H:%M"), f"Imágenes de nuestro pasado: {foto_sel['nombre']}", "FOTOTECA_HISTORICA"]]}))
            print(f"-> [PROGRAMADO FOTOTECA] {foto_sel['nombre']} | {dt_prog.strftime('%d/%m/%Y %H:%M')}")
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
        construir_story_pro_mp4(tmp_dir, imagenes, decision_aud.get("etiqueta_superior", "ARCHIVO HISTÓRICO"), guion["titular_historia"], guion["subtitulo_historia"], guion["datos_pantalla"], path_voz, path_srt, dur_voz, audio_marcha, start_sec, out_mp4)
        with open(out_mp4, "rb") as f:
            file_id = subir_story_drive(f.read(), nombre_mp4).get("id", "")
    if not file_id:
        raise RuntimeError("Sin File ID tras subir Story.")

    _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range="'Programadas_IG'!A:N", valueInputOption="RAW", body={"values": [[f"STORY_AUTO_{int(time.time() * 1000)}", f"📱 STORY: {guion['titular_historia'][:40]}", dt_prog.strftime("%d/%m/%Y"), dt_prog.strftime("%H:%M:%S"), iso_utc, DRIVE_FOLDER_ID or "", json.dumps({"tipo": "STORY", "videoFileId": file_id}), decision_aud.get("estrategia", ""), "PROGRAMADO", "", "", "", f"RIGOR_VERIFICADO_OK: Story {guion['profundidad']} 9:16.", ""]]}))
    _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range="'Historial_Historias_IG'!A:D", valueInputOption="RAW", body={"values": [[post_id, dt_prog.strftime("%d/%m/%Y %H:%M"), guion["titular_historia"], decision_aud.get("estrategia", "")]]}))
    print(f"-> [PROGRAMADO RESCATE] Story {guion['profundidad']} | {dt_prog.strftime('%d/%m/%Y %H:%M')}")


if __name__ == "__main__":
    main()