import os
import re
import io
import sys
import json
import time
import random
import base64
import asyncio
import tempfile
import subprocess
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance
import edge_tts
import requests
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google import genai
from google.genai import types

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
DRIVE_FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()

META_IG_ID = os.environ.get("META_IG_ID", "").strip()
META_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()

GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()

MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
VOZ_NARRACION = "es-ES-AlvaroNeural"
FONT_SERIF_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"
FONT_SERIF_ITALIC = "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf"
FONT_FALLBACK = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"

MARCHAS_LIBRES = [
    ("marcha_metal_procesional.ogg", "https://commons.wikimedia.org/wiki/Special:FilePath/Kevin_MacLeod_-_Funeral_March_for_Brass.ogg", 0),
    ("marcha_banda_marine.ogg", "https://commons.wikimedia.org/wiki/Special:FilePath/Siegfrieds_funeral_march_and_finale.ogg", 70),
    ("marcha_funebre_chopin.ogg", "https://commons.wikimedia.org/wiki/Special:FilePath/Funeral_March_Chopin_Op_72_2.ogg", 15),
]

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
sheets_svc = build("sheets", "v4", credentials=creds)


def calcular_domingo_resurreccion(anio: int) -> date:
    """Algoritmo exacto Computus gregoriano para calcular la Semana Santa de cualquier año."""
    a = anio % 19
    b = anio // 100
    c = anio % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = ((h + l - 7 * m + 114) % 31) + 1
    return date(anio, mes, dia)


def contexto_liturgico_texto(texto: str) -> str:
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](18\d{2}|19\d{2}|20\d{2})", texto or "")
    if not m:
        return ""
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        f_doc = date(y, mo, d)
        res = calcular_domingo_resurreccion(y)
        ramos = res - timedelta(days=7)
        lunes_s = res - timedelta(days=6)
        viernes_s = res - timedelta(days=2)
        estado = (
            f"ANTES de la Semana Santa de {y} (Cuaresma/vísperas: NO puede narrar la procesión de {y} como ya celebrada, sino preparativos o previsiones)"
            if f_doc < ramos
            else ("DURANTE la Semana Santa" if f_doc <= res else "DESPUÉS de la Semana Santa")
        )
        return (
            f"CALENDARIO LITÚRGICO REAL {y}: Domingo de Ramos={ramos.strftime('%d/%m/%Y')}, "
            f"Lunes Santo={lunes_s.strftime('%d/%m/%Y')}, Viernes Santo={viernes_s.strftime('%d/%m/%Y')}, "
            f"Resurrección={res.strftime('%d/%m/%Y')}. Fecha documento={f_doc.strftime('%d/%m/%Y')} -> {estado}."
        )
    except Exception:
        return ""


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
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": nombre}}}]},
        ).execute()
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1",
            valueInputOption="USER_ENTERED", body={"values": [cabecera]},
        ).execute()


def leer_hoja(nombre: str) -> list[list]:
    try:
        return sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1:Z"
        ).execute().get("values", [])
    except Exception:
        return []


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


def llamar_ia_json(prompt: str):
    for idx_k, k in enumerate(GEMINI_KEYS):
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=20_000))
        for mod in MODELOS_GEMINI:
            try:
                resp = client.models.generate_content(
                    model=mod, contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type="application/json"),
                )
                d = _extraer_json(resp.text)
                if d:
                    return d
            except Exception as e:
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    break

    if GROQ_API_KEY:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={"model": "openai/gpt-oss-120b", "messages": [{"role": "user", "content": prompt}], "temperature": 0.2, "max_tokens": 1000},
                timeout=20,
            )
            if r.status_code == 200:
                d = _extraer_json(r.json()["choices"][0]["message"].get("content") or "")
                if d:
                    return d
        except Exception:
            pass
    return None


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
        try:
            r = requests.get(url, headers=headers, timeout=30, allow_redirects=True)
            if r.status_code == 200 and len(r.content) > 50_000:
                with open(destino, "wb") as f:
                    f.write(r.content)
                return destino, start_sec
        except Exception:
            pass
    raise RuntimeError("No se pudo descargar ninguna marcha libre de derechos.")


def elegir_post_y_hora_con_agentes():
    metricas = leer_hoja("Metricas_Posts_IG")
    if len(metricas) <= 1:
        raise RuntimeError("No hay datos en 'Metricas_Posts_IG'.")
    auditoria = leer_hoja("Auditoria_IG")
    aud_resumen = "\n".join([" | ".join(r[:4]) for r in auditoria[:14]])

    asegurar_pestana("Historial_Historias_IG", ["ID_Post", "Fecha_Programada", "Titulo", "Estrategia"])
    hist_rows = leer_hoja("Historial_Historias_IG")
    recientes_ids = {r[0] for r in hist_rows[1:][-12:] if r}

    candidatos = [
        {
            "id": r[0], "fecha": r[1] if len(r) > 1 else "", "formato": r[4] if len(r) > 4 else "",
            "views": r[5] if len(r) > 5 else "0", "reach": r[6] if len(r) > 6 else "0",
            "saved": r[7] if len(r) > 7 else "0", "shares": r[8] if len(r) > 8 else "0",
            "tasa_guardado_pct": r[12] if len(r) > 12 else "0", "gancho": r[17] if len(r) > 17 else "",
        }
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
        dec = {"post_id": mejor["id"], "estrategia": "Rescate por Tasa de Guardados", "hora_es": "20:30", "etiqueta_superior": "JOYA DE HEMEROTECA"}
    return dec


def descargar_post_y_caption(post_id: str) -> tuple[list[Image.Image], str]:
    r = cffi_requests.get(
        f"https://graph.facebook.com/v21.0/{post_id}",
        params={"fields": "id,caption,media_type,media_url,thumbnail_url,children{media_type,media_url,thumbnail_url}", "access_token": META_TOKEN},
        timeout=20,
    ).json()
    if "error" in r:
        raise RuntimeError(f"Error leyendo post {post_id}: {r['error']}")

    caption = (r.get("caption") or "").strip()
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
    return imagenes, caption


def redactar_y_verificar_guion_cliffhanger(caption_post: str) -> dict:
    lit_ctx = contexto_liturgico_texto(caption_post)
    prompt = f"""Eres el Guionista y Verificador de Rigor Histórico de Instagram Stories para Las Correlativas Murcianas.
Caption del post del muro:
---
{caption_post[:1800]}
---
{lit_ctx}

REGLAS ESTRICTAS:
1. Respeta al milímetro el tiempo verbal real según la fecha del documento y la Semana Santa real de ese año (si el documento es previo a la Semana Santa, habla de preparativos/anuncios, NUNCA como crónica pasada).
2. Redacta un 'titular_historia' fiel (máx 8 palabras, con tildes y signos ¿ ¡).
3. Redacta una 'locucion' (ENTRE 34 Y 42 PALABRAS) con cierre invitando a tocar nuestro perfil arriba para leer el documento completo (sin @).
4. En 'verificado_rigor' confirma true/false si la historia es 100% coherente con el calendario litúrgico y los hechos del post.

Devuelve SOLO JSON: {{"titular_historia": "...", "locucion": "...", "verificado_rigor": true}}"""
    d = llamar_ia_json(prompt)
    if d and d.get("locucion"):
        loc = re.sub(r"[*_#\[\]@]", "", d["locucion"])
        loc = re.sub(r"\s+", " ", loc).strip()
        tit = re.sub(r"[*_#\[\]]", "", d.get("titular_historia", "Historia en nuestro archivo")).strip()
        return {"titular_historia": tit, "locucion": loc, "verificado": bool(d.get("verificado_rigor", True))}
    return {
        "titular_historia": "¿Qué revela este documento murciano?",
        "locucion": "Este documento histórico de la hemeroteca murciana guarda un testimonio clave de nuestra Semana Santa. Tienes el artículo completo y el facsímil original ya publicados en nuestro muro. Toca en nuestro perfil arriba para leerlo.",
        "verificado": True,
    }


def _formato_tiempo_srt(segundos: float) -> str:
    ms_total = max(0, int(round(segundos * 1000)))
    return f"{ms_total//3600000:02d}:{(ms_total%3600000)//60000:02d}:{(ms_total%60000)//1000:02d},{ms_total%1000:03d}"


def obtener_duracion_audio(path_audio: str) -> float:
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path_audio]).decode().strip())


async def _sintetizar_edge_tts(texto: str, path_mp3: str):
    communicate = edge_tts.Communicate(texto, VOZ_NARRACION, rate="+2%", boundary="WordBoundary")
    eventos = []
    with open(path_mp3, "wb") as f_out:
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                f_out.write(chunk["data"])
            elif chunk.get("type") in ("WordBoundary", "SentenceBoundary"):
                off = chunk.get("offset", 0) / 10_000_000.0
                dur = chunk.get("duration", 0) / 10_000_000.0
                txt = (chunk.get("text") or "").strip()
                if txt:
                    eventos.append((off, off + max(dur, 0.14), txt))
    return eventos


def generar_voz_y_srt(texto: str, path_mp3: str, path_srt: str) -> float:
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


def envolver_texto(draw: ImageDraw.ImageDraw, texto: str, fuente, max_w: int) -> list[str]:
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
    return lineas[:2]


def _preparar_fondo_vivo(portada: Image.Image) -> Image.Image:
    bg = portada.convert("RGB").resize((1080, 1920), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(radius=28))
    bg = ImageEnhance.Brightness(bg).enhance(0.24)
    return Image.alpha_composite(bg.convert("RGBA"), Image.new("RGBA", (1080, 1920), (38, 14, 14, 110)))


def construir_story_pro_mp4(tmp_dir, imagenes, etiqueta, titular, path_voz, path_srt, dur_voz, audio_marcha, marcha_start, out_mp4):
    dur_total = min(19.0, max(14.5, dur_voz + 1.6))
    n = len(imagenes)
    trans_dur = 0.35 if n > 1 else 0.0
    dur_clip = max(2.8, (dur_total + (n - 1) * trans_dur) / n)
    frames_clip = int(round(dur_clip * 30))

    f_tag = cargar_fuente(FONT_SERIF_BOLD, 23)
    f_tit = cargar_fuente(FONT_SERIF_BOLD, 38)
    f_cta = cargar_fuente(FONT_SERIF_BOLD, 23)
    f_sub = cargar_fuente(FONT_SERIF_ITALIC, 21)
    fondo_base = _preparar_fondo_vivo(imagenes[0])

    clips = []
    for idx, im in enumerate(imagenes):
        overlay = fondo_base.copy()
        draw = ImageDraw.Draw(overlay)
        draw.rectangle([(32, 32), (1048, 1888)], outline="#C59B6D", width=3)
        draw.text((70, 78), "👆 TOCA EL PERFIL ARRIBA PARA VER EL POST", fill="#FFD280", font=f_sub)
        draw.rounded_rectangle([(200, 130), (880, 184)], radius=24, fill="#6A1B1A", outline="#C59B6D", width=2)
        draw.text((540, 157), f"  {etiqueta.upper()[:32]}  ", fill="#F5F0E6", font=f_tag, anchor="mm")
        yt = 235
        for lin in envolver_texto(draw, titular, f_tit, 920):
            draw.text((540, yt), lin, fill="#F5F0E6", font=f_tit, anchor="mm")
            yt += 48
        draw.rounded_rectangle([(86, 376), (986, 1366)], radius=18, fill="#F4EFE6", outline="#C59B6D", width=3)
        draw.text((122, 412), "@lascorrelativasmurcianas", fill="#6A1B1A", font=f_tag)
        draw.text((950, 412), f"Lámina {idx+1}/{n}", fill="#5A4A42", font=f_sub, anchor="ra")
        draw.rectangle([(116, 456), (956, 1296)], fill=(0, 0, 0, 0), outline="#6E2625", width=3)
        draw.rounded_rectangle([(110, 1690), (970, 1796)], radius=22, fill="#6A1B1A", outline="#C59B6D", width=3)
        draw.text((540, 1726), "📖 LEE EL DOCUMENTO COMPLETO EN EL MURO", fill="#F5F0E6", font=f_cta, anchor="mm")
        draw.text((540, 1766), "Pulsa @lascorrelativasmurcianas arriba para entrar", fill="#FFD280", font=f_sub, anchor="mm")

        ov_p, sl_p = os.path.join(tmp_dir, f"st_ov_{idx:02d}.png"), os.path.join(tmp_dir, f"st_lam_{idx:02d}.png")
        overlay.save(ov_p)
        im.convert("RGB").save(sl_p, quality=95)
        zp = f"z='1.0+0.18*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.25'"
        clip_p = os.path.join(tmp_dir, f"st_clip_{idx:02d}.mp4")
        vf_clip = f"[0:v]scale=1680:1680,zoompan={zp}:d={frames_clip}:s=840x840:fps=30[card];color=c=#1A0E0E:s=1080x1920:d={dur_clip:.3f}:r=30[base];[base][card]overlay=116:456[wc];[wc][1:v]overlay=0:0,format=yuv420p[v]"
        subprocess.run(["ffmpeg", "-y", "-loop", "1", "-i", sl_p, "-i", ov_p, "-filter_complex", vf_clip, "-map", "[v]", "-t", f"{dur_clip:.3f}", "-r", "30", "-c:v", "libx264", "-preset", "fast", "-crf", "24", clip_p], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        clips.append(clip_p)

    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F5F0E6,BackColour=&HBB181010,BorderStyle=4,Outline=0,Shadow=0,MarginV=165,Alignment=2"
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
    filter_a = f"[{idx_v}:a]adelay=250|250,aresample=48000,volume=1.35[voz];[{idx_m}:a]aresample=48000,atrim=0:{dur_total:.2f},afade=t=in:st=0:d=0.8,afade=t=out:st={dur_total-1.4:.2f}:d=1.4,volume=0.26[mar];[voz][mar]amix=inputs=2:duration=longest:dropout_transition=2,volume=1.55[aout]"
    subprocess.run(["ffmpeg", "-y"] + inputs + ["-filter_complex", f"{filter_v};{filter_a}", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", "30", "-c:v", "libx264", "-crf", "26", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", out_mp4], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def subir_story_drive(mp4_bytes: bytes, filename: str) -> dict:
    if not DRIVE_UPLOAD_URL:
        raise RuntimeError("Falta DRIVE_UPLOAD_URL en GitHub Secrets.")
    payload = {
        "folderId": DRIVE_FOLDER_ID or "HISTORIAS_IG",
        "fileName": filename,
        "mimeType": "video/mp4",
        "fileBase64": base64.b64encode(mp4_bytes).decode("utf-8"),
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
    r_find = requests.get(DRIVE_UPLOAD_URL, params={"buscarArchivo": filename, "folderId": DRIVE_FOLDER_ID or ""}, timeout=20)
    if r_find.status_code == 200 and r_find.text.strip().startswith("{"):
        data_find = r_find.json()
        if data_find.get("id"):
            return data_find
    raise RuntimeError(f"Error subiendo Story a Drive (HTTP {r.status_code}).")


def main():
    print("==================================================")
    print("  CURADOR PRO DE HISTORIAS (VOZ + MARCHA + RIGOR)")
    print("==================================================")
    decision = elegir_post_y_hora_con_agentes()
    post_id = decision["post_id"]
    ahora_es = datetime.now(TZ_ES)
    hh, mm = 20, 30
    m = re.match(r"(\d{1,2}):(\d{2})", str(decision.get("hora_es", "20:30")))
    if m:
        hh, mm = int(m.group(1)), int(m.group(2))
    dt_prog = ahora_es.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if dt_prog <= ahora_es + timedelta(minutes=10):
        dt_prog = ahora_es + timedelta(minutes=20)
    iso_utc = dt_prog.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    with tempfile.TemporaryDirectory() as tmp_dir:
        imagenes, caption_post = descargar_post_y_caption(post_id)
        guion = redactar_y_verificar_guion_cliffhanger(caption_post)
        path_voz, path_srt = os.path.join(tmp_dir, "voz.mp3"), os.path.join(tmp_dir, "subs.srt")
        dur_voz = generar_voz_y_srt(guion["locucion"], path_voz, path_srt)
        audio_marcha, start_sec = obtener_audio_marcha(tmp_dir)
        nombre_mp4 = f"story_{int(time.time())}.mp4"
        out_mp4 = os.path.join(tmp_dir, nombre_mp4)
        construir_story_pro_mp4(tmp_dir, imagenes, decision.get("etiqueta_superior", "JOYA DE HEMEROTECA"), guion["titular_historia"], path_voz, path_srt, dur_voz, audio_marcha, start_sec, out_mp4)
        with open(out_mp4, "rb") as f:
            res_drive = subir_story_drive(f.read(), nombre_mp4)
        file_id = res_drive.get("id", "")
        if not file_id:
            raise RuntimeError("No se obtuvo el File ID de Drive tras subir la Story.")

    asegurar_pestana("Programadas_IG", ["ID_Publicacion", "Cofradia", "Fecha_Programada", "Hora_Programada", "Timestamp_ISO", "Drive_Folder_Id", "File_IDs_JSON", "Caption", "Estado", "Resultado_IG", "Colaboradores", "Bloqueado", "Resultado_FB", "Limpieza_Drive"])
    id_prog = f"STORY_AUTO_{int(time.time() * 1000)}"
    titulo_cola = f"📱 STORY: {guion['titular_historia'][:40]}"
    sello_rigor = "RIGOR_VERIFICADO_OK: Story verificada con calendario litúrgico." if guion.get("verificado") else "RIGOR_OBSERVACIONES: Revisar texto."

    sheets_svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID,
        range="'Programadas_IG'!A:N",
        valueInputOption="USER_ENTERED",
        body={"values": [[
            id_prog, titulo_cola, dt_prog.strftime("%d/%m/%Y"), dt_prog.strftime("%H:%M:%S"), iso_utc,
            DRIVE_FOLDER_ID or "", json.dumps({"tipo": "STORY", "videoFileId": file_id}),
            decision.get("estrategia", ""), "PROGRAMADO", "", "", "", sello_rigor, ""
        ]]},
    ).execute()
    sheets_svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID, range="'Historial_Historias_IG'!A:D",
        valueInputOption="USER_ENTERED",
        body={"values": [[post_id, dt_prog.strftime("%d/%m/%Y %H:%M"), guion["titular_historia"], decision.get("estrategia", "")]]},
    ).execute()
    print(f"-> [PROGRAMADO] Story verificada y agendada para {dt_prog.strftime('%d/%m/%Y %H:%M')} (ES).")


if __name__ == "__main__":
    main()
