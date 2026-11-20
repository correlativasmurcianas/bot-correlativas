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

# Secrets opcionales 0 € para ilustraciones alegóricas de CRONICA_HUERTA
CF_ACCOUNT_ID = os.environ.get("CF_ACCOUNT_ID", "").strip()
CF_API_TOKEN = os.environ.get("CF_API_TOKEN", "").strip()
POLLINATIONS_API_KEY = os.environ.get("POLLINATIONS_API_KEY", "").strip()
HF_TOKEN = os.environ.get("HF_TOKEN", "").strip()

MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"]
PESTANA_REELS = "Cola_Reels"
VOZ_NARRACION = "es-ES-AlvaroNeural"

FONT_SERIF_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"
FONT_SERIF_ITALIC = "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf"
FONT_MONO = "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf"
FONT_FALLBACK = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"

DAV2_ONNX_URLS = [
    "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model_fp16.onnx",
    "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model_quantized.onnx",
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
            if r.status_code == 200 and len(r.content) > 500:
                ct = (r.headers.get("content-type") or "").lower()
                if "text/html" not in ct:
                    return r.content
                m = re.search(r'confirm=([0-9A-Za-z_]+)', r.text)
                if m:
                    r2 = s.get(f"https://drive.google.com/uc?export=download&confirm={m.group(1)}&id={file_id}", timeout=25)
                    if r2.status_code == 200 and len(r2.content) > 500:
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
                "-c:v", "libx264", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
                "-crf", "28", "-maxrate", "820k", "-bufsize", "1640k",
                "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", p_out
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
    headers = {"User-Agent": "CorrelativasMurcianasBot/1.0 (https://instagram.com/lascorrelativasmurcianas)"}

    for nombre, url, start_sec in candidatas:
        dest = os.path.join(tmp_dir, nombre)
        for metodo in ("requests", "curl_cffi"):
            try:
                if metodo == "requests":
                    r = requests.get(url, headers=headers, timeout=30, allow_redirects=True)
                else:
                    r = cffi_requests.get(url, headers=headers, impersonate="chrome", timeout=30)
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


def generar_guion_locucion(cofradia: str, periodico: str, fecha_doc: str, laminas: list, caption: str) -> str:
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
        f"en un guion de locución rico en contenido para un Reel de Instagram de unos 33 a 37 segundos (entre 80 y 94 palabras exactas).\n"
        f"REGLAS ESTRICTAS:\n"
        f"- NO inventes ningún dato fuera del texto base.\n"
        f"- Terminología murciana obligatoria: estantes (nunca costaleros), cabo de andas/varas (nunca capataz), mayordomo, capuz, enagüilla, senojil, paso, trono.\n"
        f"- Incluye 2 o 3 datos históricos concretos del documento (fechas, nombres propios, cifras, acuerdos o anécdotas singulares).\n"
        f"- Escribe en castellano correcto CON TODAS SUS TILDES y signos ¿ ¡.\n"
        f"- Empieza con una frase gancho potente de máximo 12 palabras.\n"
        f"- Sin asteriscos, sin emojis, sin corchetes ni acotaciones; escribe SOLO el texto corrido que leerá el locutor.\n"
        f"- Termina invitando brevemente a guardar la publicación en Las Correlativas Murcianas.\n\n"
        f"TEXTO BASE:\n{base_editorial}"
    )
    guion = _llamar_ia_guion(prompt)
    if guion:
        guion = re.sub(r"[*_#\[\]@]", "", guion)
        guion = re.sub(r"\s+", " ", guion).strip()
        return guion

    partes = [f"{str(l.get('titulo', '')).strip()}. {str(l.get('cuerpo', '')).strip()}" for l in laminas[:5]]
    return re.sub(r"\s+", " ", " ".join(partes))[:620]


def _formato_tiempo_srt(segundos: float) -> str:
    ms_total = max(0, int(round(segundos * 1000)))
    h = ms_total // 3600000
    m = (ms_total % 3600000) // 60000
    s = (ms_total % 60000) // 1000
    ms = ms_total % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def obtener_duracion_audio(path_audio: str) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", path_audio
    ]).decode().strip()
    return float(out)


async def _sintetizar_edge_tts(texto: str, path_mp3: str):
    communicate = edge_tts.Communicate(texto, VOZ_NARRACION, rate="+0%", boundary="WordBoundary")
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


def generar_audio_y_srt(texto: str, path_mp3: str, path_srt: str) -> float:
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
            "-c:v", "libx264", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
            "-crf", "25", "-maxrate", "950k", "-bufsize", "1900k",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "96k",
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
            "-c:v", "libx264", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
            "-crf", "25", "-maxrate", "950k", "-bufsize", "1900k",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "96k",
            "-movflags", "+faststart", out_mp4
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


# ==============================================================================
# 4º MODO: CRÓNICA DE HUERTA Y MÁQUINA 2.5D (Depth Anything V2 + Trazos OpenCV)
# ==============================================================================
_DAV2_SESSION = None


def _obtener_sesion_depth_anything(tmp_dir: str):
    global _DAV2_SESSION
    if _DAV2_SESSION is not None:
        return _DAV2_SESSION
    if ort is None:
        return None
    cache_path = os.path.join(tempfile.gettempdir(), "dav2_small_fp16.onnx")
    if not os.path.exists(cache_path) or os.path.getsize(cache_path) < 1_000_000:
        for url in DAV2_ONNX_URLS:
            try:
                print(f"   -> Descargando Depth Anything V2 Small ONNX...")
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


def estimar_profundidad_25d(img_rgb: np.ndarray, tmp_dir: str) -> np.ndarray:
    h, w = img_rgb.shape[:2]
    sess = _obtener_sesion_depth_anything(tmp_dir)
    if sess is not None:
        try:
            in_name = sess.get_inputs()[0].name
            # Multiplo de 14 cercano a 364px para velocidad optima en CPU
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

    # Respaldo determinista en gradiente vertical suave (primer plano abajo, fondo arriba)
    grad = np.linspace(0.15, 0.95, h, dtype=np.float32)[:, None]
    return np.repeat(grad, w, axis=1)


def render_frame_paralaje_25d(img_rgb: np.ndarray, depth: np.ndarray, out_w: int, out_h: int, prog: float, amp_x: float = 22.0, amp_y: float = 12.0, zoom_extra: float = 0.08) -> np.ndarray:
    h, w = img_rgb.shape[:2]
    zoom = 1.07 + zoom_extra * prog
    shift_x = amp_x * math.sin(prog * math.pi * 1.6)
    shift_y = amp_y * math.cos(prog * math.pi * 1.2)

    xs = np.linspace(0, w - 1, out_w, dtype=np.float32)
    ys = np.linspace(0, h - 1, out_h, dtype=np.float32)
    grid_x, grid_y = np.meshgrid(xs, ys)

    d_resized = cv2.resize(depth, (out_w, out_h), interpolation=cv2.INTER_LINEAR)
    cx, cy = w * 0.5, h * 0.5
    map_x = cx + (grid_x - cx) / zoom - shift_x * (0.25 + 0.75 * d_resized)
    map_y = cy + (grid_y - cy) / zoom - shift_y * (0.25 + 0.75 * d_resized)
    return cv2.remap(img_rgb, map_x, map_y, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)


def generar_storyboard_huerta(cofradia: str, periodico: str, fecha_doc: str, texto_locucion: str, laminas: list) -> dict:
    resumen = "\n".join(f"- {str(l.get('titulo','')).strip()}: {str(l.get('cuerpo','')).strip()}" for l in laminas[:5])[:2600]
    prompt = (
        f"Eres el Director de Arte de 'Las Correlativas Murcianas' (@lascorrelativasmurcianas).\n"
        f"Cofradía/Tema: {cofradia} ({periodico}, {fecha_doc}).\n"
        f"Locución del Reel: {texto_locucion}\n"
        f"Detalles del documento:\n{resumen}\n\n"
        f"Genera un JSON estricto con:\n"
        f"1) 'escena_huerta': prompt en INGLÉS (65-85 palabras) para una escena atmosférica cinematográfica pintada en estilo editorial clásico: "
        f"interior de una antigua casa de huerta murciana con paredes encaladas, luz dorada de quinqué y ventana de madera entreabierta mostrando naranjos y la torre barroca de la Catedral de Murcia al fondo; "
        f"sobre una mesa rústica de madera hay un capuz nazareno murciano doblado, una vara antigua y unas manos de periodista/cronista escribiendo en una máquina de escribir vintage con folio pergamino crema. Sin texto legible.\n"
        f"2) 'dibujos': array de EXACTAMENTE 3 objetos alegóricos y fieles a lo que cuenta el documento/locución, cada uno con:\n"
        f"   - 'titulo_breve': titular en español (máx 5 palabras, glosario murciano: estantes, cabo de andas/varas, mayordomo, capuz, paso, trono).\n"
        f"   - 'prompt_en': prompt en INGLÉS (55-75 palabras) para ilustración alegórica en estilo '19th-century Spanish copperplate ink engraving and sepia-maroon wash illustration isolated on clean cream #F4EFE6 parchment, crisp dark sepia and maroon #6E2625 line art, generous cream margins, no text, no modern elements'. "
        f"OBLIGATORIO si aparecen nazarenos o procesiones: especificar 'Murcian nazareno wearing tall conical pointed capuz and short tunic with waist-sash, wooden paso carried on shoulders by estantes (never Andalusian costaleros)'.\n\n"
        f"DEVUELVE SOLO JSON VÁLIDO:\n"
        f"{{\"escena_huerta\": \"...\", \"dibujos\": [{{\"titulo_breve\": \"...\", \"prompt_en\": \"...\"}}, ...]}}"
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
        "escena_huerta": (
            "Warm editorial oil and ink painting of an antique rustic wooden desk inside an old traditional Murcian huerta farmhouse, "
            "weathered hands typing on a vintage Underwood typewriter with cream parchment paper, a folded Murcian nazareno conical capuz and brass oil lamp on the table, "
            "open wooden shutters revealing sunlit orange trees and the baroque bell tower of Murcia Cathedral in soft distance, golden hour, no text"
        ),
        "dibujos": [
            {
                "titulo_breve": f"Crónica en {periodico or 'prensa'}",
                "prompt_en": "19th-century Spanish copperplate ink engraving and sepia wash illustration on clean warm cream #F4EFE6 parchment, antique printing press and vintage journalist quill over historic newspaper folio, crisp dark sepia and maroon #6E2625 line art, no text"
            },
            {
                "titulo_breve": f"{cofradia[:28]}",
                "prompt_en": "19th-century Spanish copperplate ink engraving and sepia-maroon wash on clean #F4EFE6 parchment, solemn Holy Week of Murcia procession at dusk, Murcian nazarenos in tall pointed conical capuz carrying a carved baroque wooden trono on their shoulders as estantes, Murcia cathedral tower silhouette, no text"
            },
            {
                "titulo_breve": f"Memoria de {fecha_doc or 'Murcia'}",
                "prompt_en": "19th-century Spanish copperplate ink engraving and sepia-maroon wash on clean #F4EFE6 parchment, traditional Murcian huerta stone street with lanterns, nazareno robes and carved wooden staff vara, fine crosshatching, generous cream margins, no text"
            },
        ],
    }


def generar_imagen_ia_gratis(prompt_en: str, width: int = 768, height: int = 768) -> Image.Image | None:
    # 1) Cloudflare Workers AI (@cf/black-forest-labs/flux-1-schnell, 10k neurons gratis/día)
    if CF_ACCOUNT_ID and CF_API_TOKEN:
        try:
            url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/@cf/black-forest-labs/flux-1-schnell"
            r = requests.post(
                url,
                headers={"Authorization": f"Bearer {CF_API_TOKEN}", "Content-Type": "application/json"},
                json={"prompt": prompt_en, "steps": 4},
                timeout=45,
            )
            if r.status_code == 200:
                b64 = ((r.json().get("result") or {}).get("image") or "").strip()
                if b64:
                    img = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")
                    return img.resize((width, height), Image.Resampling.LANCZOS)
            else:
                print(f"   [CF Workers AI HTTP {r.status_code}] {r.text[:120]}")
        except Exception as e:
            print(f"   [CF Workers AI ERR] {e}")

    # 2) Pollinations gen.pollinations.ai (con clave gratuita de enter.pollinations.ai)
    if POLLINATIONS_API_KEY:
        try:
            q = urllib.parse.quote(prompt_en[:600])
            url = f"https://gen.pollinations.ai/image/{q}?model=flux&width={width}&height={height}&nologo=true"
            r = requests.get(url, headers={"Authorization": f"Bearer {POLLINATIONS_API_KEY}"}, timeout=50)
            if r.status_code == 200 and len(r.content) > 5000 and "image" in (r.headers.get("content-type") or "").lower():
                return Image.open(io.BytesIO(r.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        except Exception as e:
            print(f"   [Pollinations Key ERR] {e}")

    # 3) Hugging Face Inference Providers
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
            print(f"   [HF Inference ERR] {e}")

    return None


def convertir_a_grabado_pergamino(pil_img: Image.Image, size: tuple[int, int] = (780, 780)) -> Image.Image:
    rgb = np.array(pil_img.convert("RGB").resize(size, Image.Resampling.LANCZOS))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 15, 6)
    # Tinta sepia/granate (#3A201E) sobre pergamino #F4EFE6
    canvas = np.full((size[1], size[0], 3), (244, 239, 230), dtype=np.uint8)
    mask_ink = edges == 0
    canvas[mask_ink] = (68, 34, 32)
    # Toque suave de aguada sepia
    sepia = np.clip(rgb.astype(np.float32) * 0.28 + canvas.astype(np.float32) * 0.72, 0, 255).astype(np.uint8)
    return Image.fromarray(sepia)


def _crear_escena_huerta_respaldo(orig_img: Image.Image, escudo_img) -> Image.Image:
    base = Image.new("RGB", (1080, 720), "#2B1E17")
    d = ImageDraw.Draw(base)
    # Ventana de casa de huerta luminosa al fondo
    d.rectangle([(580, 35), (1020, 420)], fill="#E9D6A8", outline="#4A3222", width=14)
    d.line([(800, 35), (800, 420)], fill="#4A3222", width=10)
    d.line([(580, 225), (1020, 225)], fill="#4A3222", width=10)
    # Mesa rústica en primer plano
    d.polygon([(0, 410), (1080, 410), (1080, 720), (0, 720)], fill="#4A3022")
    d.line([(0, 410), (1080, 410)], fill="#6E4B35", width=6)
    # Pliego inclinado de periódico antiguo en la mesa
    grab = convertir_a_grabado_pergamino(orig_img, (480, 340))
    base.paste(grab, (300, 320))
    if escudo_img:
        _pegar_imagen_proporcional(base, escudo_img, 70, 460, 150, 150)
    return base


def preparar_trazos_dibujo(pil_img: Image.Image, out_w: int = 860, out_h: int = 860):
    rgb = np.array(pil_img.convert("RGB").resize((out_w, out_h), Image.Resampling.LANCZOS))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    th = cv2.adaptiveThreshold(blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 13, 5)
    contours, _ = cv2.findContours(th, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    # Filtrar ruido minusculo y ordenar de arriba-izquierda a abajo-derecha priorizando trazos grandes
    filtrados = [c for c in contours if cv2.arcLength(c, False) >= 18.0]
    filtrados.sort(key=lambda c: (cv2.boundingRect(c)[1] // 40, -cv2.arcLength(c, False)))
    if len(filtrados) > 900:
        filtrados = filtrados[:900]
    return rgb, filtrados


def generar_sonido_maquina_escribir(path_wav: str, dur_total: float):
    sr = 48000
    n_samples = int(round(dur_total * sr))
    audio = np.zeros(n_samples, dtype=np.float32)
    rng = np.random.default_rng(42)

    t = 0.25
    while t < dur_total - 0.8:
        # Simular rafagas de tecleo con pausas naturales de carro
        burst_end = min(dur_total - 0.6, t + rng.uniform(1.8, 3.4))
        while t < burst_end:
            idx = int(t * sr)
            click_len = int(0.018 * sr)
            if idx + click_len < n_samples:
                env = np.exp(-np.linspace(0, 7, click_len, dtype=np.float32))
                noise = rng.normal(0, 0.32, click_len).astype(np.float32)
                tone = 0.25 * np.sin(2 * np.pi * rng.uniform(850, 1450) * np.linspace(0, 0.018, click_len, dtype=np.float32))
                audio[idx:idx + click_len] += (noise + tone) * env
            t += float(rng.uniform(0.085, 0.165))
        # Timbre sutil de retorno de carro
        idx_bell = int(t * sr)
        bell_len = int(0.28 * sr)
        if idx_bell + bell_len < n_samples:
            tb = np.linspace(0, 0.28, bell_len, dtype=np.float32)
            bell = 0.14 * np.exp(-12 * tb) * (np.sin(2 * np.pi * 1760 * tb) + 0.5 * np.sin(2 * np.pi * 2640 * tb))
            audio[idx_bell:idx_bell + bell_len] += bell
        t += float(rng.uniform(0.45, 0.85))

    pcm = np.clip(audio * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(path_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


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
    path_srt: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
):
    dur_total = min(39.2, max(dur_audio + 0.9, 18.0))
    fps = 30
    total_frames = int(round(dur_total * fps))

    # 1) Storyboard e ilustraciones alegoricas murcianas
    sb = generar_storyboard_huerta(cofradia, periodico, fecha_doc, texto_locucion, laminas_texto)
    print("   -> Generando escena huerta + 3 dibujos alegóricos murcianos...")
    img_huerta = generar_imagen_ia_gratis(sb.get("escena_huerta", ""), 1024, 680)
    if img_huerta is None:
        base_ref = orig_img if orig_img is not None else (lamina_imgs[0] if lamina_imgs else Image.new("RGB", (800, 800), "#EAE4D8"))
        img_huerta = _crear_escena_huerta_respaldo(base_ref, escudo_img)

    huerta_np = np.array(img_huerta.convert("RGB").resize((1080, 720), Image.Resampling.LANCZOS))
    depth_huerta = estimar_profundidad_25d(huerta_np, tmp_dir)

    dibujos_data = []
    for idx_d, d_info in enumerate(sb.get("dibujos", [])[:3]):
        p_en = d_info.get("prompt_en", "")
        tit_b = d_info.get("titulo_breve", cofradia)[:34]
        im_d = generar_imagen_ia_gratis(p_en, 768, 768) if p_en else None
        if im_d is None:
            src_fallback = lamina_imgs[min(idx_d, len(lamina_imgs) - 1)] if lamina_imgs else orig_img
            im_d = convertir_a_grabado_pergamino(src_fallback, (780, 780)) if src_fallback is not None else Image.new("RGB", (780, 780), "#F4EFE6")
        rgb_d, cnt_d = preparar_trazos_dibujo(im_d, 860, 860)
        dibujos_data.append((tit_b, rgb_d, cnt_d))

    # Escena final documental con el recorte original en 2.5D
    doc_src = orig_img if orig_img is not None else (lamina_imgs[-1] if lamina_imgs else Image.new("RGB", (860, 860), "#EAE4D8"))
    doc_np = np.array(doc_src.convert("RGB").resize((920, 920), Image.Resampling.LANCZOS))
    depth_doc = estimar_profundidad_25d(doc_np, tmp_dir)

    # 2) Marco editorial superior e inferior pre-renderizado en RGBA
    marco = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    d_m = ImageDraw.Draw(marco)
    d_m.rectangle([(36, 36), (1044, 1884)], outline="#6E2625", width=4)
    _pegar_imagen_proporcional(marco, logo_img, 886, 56, 118, 118)
    _pegar_imagen_proporcional(marco, escudo_img, 72, 1768, 84, 84)
    f_tit_top = cargar_fuente(FONT_SERIF_BOLD, 25)
    f_sub_top = cargar_fuente(FONT_SERIF_ITALIC, 21)
    d_m.rectangle([(64, 58), (856, 152)], fill=(244, 239, 230, 228), outline="#6E2625", width=2)
    d_m.text((84, 74), (cofradia or "SEMANA SANTA DE MURCIA").upper()[:36], fill="#6A1B1A", font=f_tit_top)
    sub_txt = f"{periodico} • {fecha_doc}".strip(" •")
    if sub_txt:
        d_m.text((84, 110), sub_txt[:48], fill="#3B322E", font=f_sub_top)
    marco_np = np.array(marco)
    marco_rgb = marco_np[:, :, :3]
    marco_alpha = (marco_np[:, :, 3:4].astype(np.float32) / 255.0)

    # 3) Audio: voz + marcha + sonido mecanico de maquina de escribir
    path_keys = os.path.join(tmp_dir, "teclas.wav")
    generar_sonido_maquina_escribir(path_keys, dur_total)

    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F5F0E6,BackColour=&HAA1D1D1D,BorderStyle=4,Outline=0,Shadow=0,MarginV=120,Alignment=2"

    inputs_ff = ["-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24", "-s", "1080x1920", "-r", str(fps), "-i", "-"]
    inputs_ff.extend(["-i", path_mp3, "-i", path_keys])
    idx_marcha = None
    if audio_marcha:
        inputs_ff.extend(["-ss", str(marcha_start), "-i", audio_marcha])
        idx_marcha = 3

    fade_st = max(0.5, dur_total - 1.6)
    if idx_marcha is not None:
        af = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=1.30[voz];"
            f"[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=0.11[keys];"
            f"[3:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,"
            f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_st:.2f}:d=1.6,volume=0.18[mar];"
            f"[voz][keys][mar]amix=inputs=3:duration=longest:dropout_transition=0,volume=2.0[aout]"
        )
    else:
        af = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=1.25[voz];"
            f"[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=0.11[keys];"
            f"[voz][keys]amix=inputs=2:duration=longest:dropout_transition=0,volume=1.8[aout]"
        )

    cmd_ff = [
        "ffmpeg", "-y", *inputs_ff,
        "-filter_complex", f"[0:v]subtitles='{srt_esc}':force_style='{estilo}'[vout];{af}",
        "-map", "[vout]", "-map", "[aout]",
        "-t", f"{dur_total:.2f}", "-r", str(fps), "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
        "-c:v", "libx264", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
        "-crf", "24", "-maxrate", "950k", "-bufsize", "1900k",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "96k",
        "-movflags", "+faststart", out_mp4
    ]

    f_type = cargar_fuente(FONT_MONO, 27)
    f_hook = cargar_fuente(FONT_SERIF_BOLD, 34)

    # Tiempos de escenas: Hook 2.5D (0..3.6s), 3 dibujos (3.6..dur-4.5s), Prueba documental 2.5D (ultimos 4.5s)
    f_hook_end = int(3.6 * fps)
    f_doc_start = max(f_hook_end + 60, total_frames - int(4.5 * fps))
    n_dib = max(1, len(dibujos_data))
    frames_por_dib = max(30, (f_doc_start - f_hook_end) // n_dib)

    print(f"   -> Renderizando {total_frames} frames 2.5D + trazos en vivo directo a FFmpeg...")
    proc = subprocess.Popen(cmd_ff, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for f_idx in range(total_frames):
            t_glob = f_idx / max(1, total_frames - 1)
            canvas = np.full((1920, 1080, 3), (244, 239, 230), dtype=np.uint8)

            # Cabecera viva superior: escena 2.5D de la casa de huerta + maquina de escribir
            top_25d = render_frame_paralaje_25d(huerta_np, depth_huerta, 1080, 620, t_glob, amp_x=24.0, amp_y=12.0, zoom_extra=0.09)
            # Micro-vibracion organica de tecleo mientras escribe
            if f_idx % 7 in (1, 2):
                top_25d = np.roll(top_25d, 1, axis=0)
            canvas[0:620, 0:1080] = top_25d
            # Degradado pergamino uniendo la escena de huerta con el pliego de papel inferior
            grad_alpha = np.linspace(0.0, 1.0, 110, dtype=np.float32)[:, None, None]
            canvas[510:620, 0:1080] = (
                canvas[510:620, 0:1080].astype(np.float32) * (1.0 - grad_alpha)
                + np.array([244, 239, 230], dtype=np.float32) * grad_alpha
            ).astype(np.uint8)

            if f_idx < f_hook_end:
                p_loc = f_idx / max(1, f_hook_end)
                # Portada grande 2.5D + pliego mecanografiado entrando desde abajo
                zoom_huerta = render_frame_paralaje_25d(huerta_np, depth_huerta, 960, 740, p_loc, amp_x=30.0, amp_y=16.0, zoom_extra=0.14)
                canvas[620:1360, 60:1020] = zoom_huerta
                cv2.rectangle(canvas, (60, 620), (1020, 1360), (110, 38, 37), 4)

                # Titular mecanografiandose en vivo sobre cinta pergamino
                pil_t = Image.fromarray(canvas)
                dt = ImageDraw.Draw(pil_t)
                txt_full = f"{cofradia[:30].upper()} • {fecha_doc or 'ARCHIVO HISTÓRICO'}"
                chars = max(1, int(len(txt_full) * min(1.0, p_loc * 1.4)))
                dt.rectangle([(90, 1388), (990, 1466)], fill="#F4EFE6", outline="#6E2625", width=3)
                dt.text((540, 1427), txt_full[:chars] + ("_" if f_idx % 12 < 6 else ""), fill="#6A1B1A", font=f_hook, anchor="mm")
                canvas = np.array(pil_t)

            elif f_idx < f_doc_start:
                rel = f_idx - f_hook_end
                idx_d = min(n_dib - 1, rel // frames_por_dib)
                f_local = rel - idx_d * frames_por_dib
                p_loc = min(1.0, f_local / max(1, frames_por_dib - 1))

                tit_b, rgb_d, cnt_d = dibujos_data[idx_d]
                papel = np.full((860, 860, 3), (244, 239, 230), dtype=np.uint8)

                # 0.0..0.52: dibujo trazo a trazo en tinta sepia-granate; 0.52..0.78: fundido de aguada sepia
                p_stroke = min(1.0, p_loc / 0.52)
                n_draw = max(1, int(len(cnt_d) * p_stroke))
                cv2.drawContours(papel, cnt_d[:n_draw], -1, (68, 34, 32), 2)

                # Indicador de plumilla siguiendo el ultimo trazo activo
                if p_stroke < 0.98 and n_draw > 0 and len(cnt_d[n_draw - 1]) > 0:
                    pt = cnt_d[n_draw - 1][-1][0]
                    px, py = int(np.clip(pt[0], 10, 845)), int(np.clip(pt[1], 10, 845))
                    cv2.circle(papel, (px, py), 7, (110, 38, 37), -1)
                    cv2.line(papel, (px, py), (min(855, px + 36), max(5, py - 42)), (42, 36, 33), 4)

                if p_loc > 0.45:
                    alpha_fill = min(1.0, (p_loc - 0.45) / 0.30)
                    papel = (papel.astype(np.float32) * (1.0 - alpha_fill) + rgb_d.astype(np.float32) * alpha_fill).astype(np.uint8)

                # Sutil zoom sobre el dibujo vivo dentro del pliego
                canvas[600:1460, 110:970] = papel
                cv2.rectangle(canvas, (110, 600), (970, 1460), (110, 38, 37), 4)

                # Renglon mecanografiado en la parte superior del pliego
                pil_t = Image.fromarray(canvas)
                dt = ImageDraw.Draw(pil_t)
                chars = max(1, int(len(tit_b) * min(1.0, p_loc * 1.9)))
                cursor_ch = "_" if (chars < len(tit_b) and f_idx % 10 < 5) else ""
                dt.rectangle([(110, 536), (970, 594)], fill="#F4EFE6", outline="#8C7369", width=2)
                dt.text((540, 565), tit_b[:chars] + cursor_ch, fill="#3B322E", font=f_type, anchor="mm")
                canvas = np.array(pil_t)

            else:
                p_loc = (f_idx - f_doc_start) / max(1, total_frames - f_doc_start - 1)
                doc_25d = render_frame_paralaje_25d(doc_np, depth_doc, 880, 880, p_loc, amp_x=22.0, amp_y=18.0, zoom_extra=0.14)
                canvas[590:1470, 100:980] = doc_25d
                cv2.rectangle(canvas, (100, 590), (980, 1470), (110, 38, 37), 4)

                pil_t = Image.fromarray(canvas)
                dt = ImageDraw.Draw(pil_t)
                dt.rectangle([(100, 536), (980, 586)], fill="#6E2625")
                dt.text((540, 561), "PRUEBA DOCUMENTAL ORIGINAL • COMENTA ARCHIVO", fill="#F4EFE6", font=f_type, anchor="mm")
                canvas = np.array(pil_t)

            # Superponer marco editorial fijo (logo, escudo, filete granate)
            canvas = (canvas.astype(np.float32) * (1.0 - marco_alpha) + marco_rgb.astype(np.float32) * marco_alpha).astype(np.uint8)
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

        texto_locucion = generar_guion_locucion(cofradia, periodico, fecha_doc, laminas_texto, caption)
        print(f"   -> Guion locución ({len(texto_locucion.split())} palabras): {texto_locucion[:110]}...")

        path_mp3 = os.path.join(tmp_dir, "voz.mp3")
        path_srt = os.path.join(tmp_dir, "subs.srt")
        dur_audio = generar_audio_y_srt(texto_locucion, path_mp3, path_srt)

        logo_bytes = descargar_drive_por_id(logo_id)
        escudo_bytes = descargar_drive_por_id(escudo_id)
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
            print("   -> Renderizando Crónica de Huerta y Máquina 2.5D + Dibujos Alegóricos...")
            construir_reel_cronica_huerta(
                tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img,
                cofradia, periodico, fecha_doc, texto_locucion, laminas_texto,
                path_mp3, path_srt, dur_audio, audio_m, start_m, out_mp4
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
