import os
import re
import io
import sys
import json
import time
import base64
import random
import tempfile
import subprocess
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont
import requests
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google import genai
from google.genai import types

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

# --- 1. CONFIGURACIÓN ---
RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
RAW_FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
DRIVE_FOLDER_ID = RAW_FOLDER_ID.split("/folders/")[-1].split("?")[0] if "/folders/" in RAW_FOLDER_ID else RAW_FOLDER_ID

META_IG_ID = os.environ.get("META_IG_ID", "").strip()
META_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()

GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()

MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"]
FONT_SERIF_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"
FONT_SERIF_ITALIC = "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf"
FONT_FALLBACK = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"

MARCHAS_LIBRES = [
    (
        "marcha_metal_procesional.ogg",
        "https://commons.wikimedia.org/wiki/Special:FilePath/Kevin_MacLeod_-_Funeral_March_for_Brass.ogg",
        0,
    ),
    (
        "marcha_banda_marine.ogg",
        "https://commons.wikimedia.org/wiki/Special:FilePath/Siegfrieds_funeral_march_and_finale.ogg",
        70,
    ),
    (
        "marcha_funebre_chopin.ogg",
        "https://commons.wikimedia.org/wiki/Special:FilePath/Funeral_March_Chopin_Op_72_2.ogg",
        15,
    ),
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
            spreadsheetId=SHEET_ID,
            range=f"'{nombre}'!A1",
            valueInputOption="USER_ENTERED",
            body={"values": [cabecera]},
        ).execute()


def leer_hoja(nombre: str) -> list[list]:
    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1:Z"
        ).execute()
        return res.get("values", [])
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
                    model=mod,
                    contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type="application/json"),
                )
                d = _extraer_json(resp.text)
                if d:
                    return d
            except Exception as e:
                print(f"   [Gemini {mod} clave {idx_k+1}] {str(e)[:90]}")
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    break

    if GROQ_API_KEY:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={"model": "openai/gpt-oss-120b", "messages": [{"role": "user", "content": prompt}], "temperature": 0.3, "max_tokens": 900},
                timeout=20,
            )
            if r.status_code == 200:
                d = _extraer_json(r.json()["choices"][0]["message"].get("content") or "")
                if d:
                    return d
        except Exception as e:
            print(f"   [Groq ERROR] {e}")
    return None


def obtener_audio_marcha(tmp_dir: str) -> tuple[str, int]:
    # 1. Priorizar marchas propias en la carpeta 'musica/' del repositorio
    if os.path.isdir("musica"):
        locales = [
            os.path.join("musica", f)
            for f in os.listdir("musica")
            if f.lower().endswith((".mp3", ".ogg", ".wav", ".m4a"))
        ]
        if locales:
            elegido = random.choice(locales)
            print(f"   -> Usando marcha local de carpeta musica/: {elegido}")
            return elegido, 0

    headers = {"User-Agent": "CorrelativasMurcianasBot/1.0 (https://instagram.com/lascorrelativasmurcianas)"}

    # 2. Buscador en Internet Archive (marchas de banda en Dominio Público)
    try:
        q = 'mediatype:audio AND (title:"funeral march" OR title:"marcha" OR subject:"funeral march") AND licenseurl:*publicdomain*'
        r_ia = requests.get(
            "https://archive.org/advancedsearch.php",
            params={"q": q, "fl[]": "identifier,title", "rows": 8, "output": "json"},
            headers=headers,
            timeout=15,
        ).json()
        docs = r_ia.get("response", {}).get("docs", [])
        random.shuffle(docs)
        for doc in docs[:3]:
            ident = doc.get("identifier")
            meta = requests.get(f"https://archive.org/metadata/{ident}", headers=headers, timeout=15).json()
            for f in meta.get("files", []):
                fname = f.get("name", "")
                size = int(f.get("size") or 0)
                if fname.lower().endswith((".mp3", ".ogg")) and 80_000 < size < 10_000_000:
                    dl_url = f"https://archive.org/download/{ident}/{fname}"
                    r_dl = requests.get(dl_url, headers=headers, timeout=30)
                    if r_dl.status_code == 200 and len(r_dl.content) > 80_000:
                        dest = os.path.join(tmp_dir, os.path.basename(fname))
                        with open(dest, "wb") as fp:
                            fp.write(r_dl.content)
                        print(f"   -> Marcha Dominio Público de Internet Archive: {doc.get('title')} ({len(r_dl.content)//1024} KB)")
                        return dest, 10
    except Exception as e:
        print(f"   [Aviso Internet Archive] {e}")

    # 3. Respaldo garantizado: marchas verificadas en Wikimedia Commons
    candidatas = list(MARCHAS_LIBRES)
    random.shuffle(candidatas)
    for nombre, url, start_sec in candidatas:
        destino = os.path.join(tmp_dir, nombre)
        try:
            r = requests.get(url, headers=headers, timeout=30, allow_redirects=True)
            if r.status_code == 200 and len(r.content) > 50_000:
                with open(destino, "wb") as f:
                    f.write(r.content)
                print(f"   -> Marcha libre de derechos descargada: {nombre} ({len(r.content)//1024} KB)")
                return destino, start_sec
        except Exception as e:
            print(f"   [Aviso descargando {nombre}] {e}")

    raise RuntimeError("No se pudo obtener ningún archivo de música libre de derechos.")


def elegir_post_y_hora_con_agentes():
    metricas = leer_hoja("Metricas_Posts_IG")
    if len(metricas) <= 1:
        raise RuntimeError("No hay datos en 'Metricas_Posts_IG'. Ejecuta primero la Auditoría.")

    auditoria = leer_hoja("Auditoria_IG")
    aud_resumen = "\n".join([" | ".join(r[:4]) for r in auditoria[:14]])

    asegurar_pestana("Historial_Historias_IG", ["ID_Post", "Fecha_Programada", "Titulo", "Estrategia"])
    hist_rows = leer_hoja("Historial_Historias_IG")
    recientes_ids = {r[0] for r in hist_rows[1:][-12:] if r}

    candidatos = []
    for r in metricas[1:]:
        if not r or not r[0] or r[0] in recientes_ids:
            continue
        candidatos.append({
            "id": r[0],
            "fecha": r[1] if len(r) > 1 else "",
            "formato": r[4] if len(r) > 4 else "",
            "views": r[5] if len(r) > 5 else "0",
            "reach": r[6] if len(r) > 6 else "0",
            "saved": r[7] if len(r) > 7 else "0",
            "shares": r[8] if len(r) > 8 else "0",
            "tasa_guardado_pct": r[12] if len(r) > 12 else "0",
            "tasa_viralidad_pct": r[13] if len(r) > 13 else "0",
            "gancho": r[17] if len(r) > 17 else "",
        })

    if not candidatos:
        candidatos = [
            {"id": r[0], "fecha": r[1], "formato": r[4], "views": r[5], "reach": r[6], "saved": r[7], "shares": r[8], "tasa_guardado_pct": r[12], "tasa_viralidad_pct": r[13], "gancho": r[17]}
            for r in metricas[1:] if r and r[0]
        ]

    ahora_es = datetime.now(TZ_ES)
    prompt = f"""Eres el Comité de Especialistas en Alcance y Difusión de @lascorrelativasmurcianas.
Hoy es {ahora_es.strftime('%A %d/%m/%Y %H:%M')} (hora de España).

AUDITORÍA Y HORAS ACTIVAS DE SEGUIDORES:
{aud_resumen}

PUBLICACIONES CANDIDATAS DEL MURO (ya auditadas):
{json.dumps(candidatos[:30], ensure_ascii=False)}

TAREA:
1. Elige LA MEJOR publicación para difundir hoy en HISTORIA de Instagram (prioriza rescatar una joya con alta 'tasa_guardado_pct' y bajo 'reach' para darle segunda vida, o un éxito viral de alto interés cofrade).
2. Decide la MEJOR HORA EXACTA HOY en España (formato HH:MM entre 10:00 y 22:30) basándote en las horas activas de los seguidores.
3. Redacta una etiqueta corta (máx. 4 palabras en mayúsculas, ej: JOYA DE HEMEROTECA) y un titular gancho corto (máx. 9 palabras) para mostrar sobre la Historia.

Devuelve SOLO este JSON:
{{
  "post_id": "ID exacto elegido",
  "estrategia": "Nombre corto de la estrategia (ej. Rescate de Joya Oculta)",
  "hora_es": "HH:MM",
  "etiqueta_superior": "TEXTO CORTO",
  "titular_historia": "Titular magnético de máximo 9 palabras"
}}"""

    dec = llamar_ia_json(prompt)
    if not dec or not dec.get("post_id"):
        mejor = sorted(candidatos, key=lambda x: float(str(x.get("tasa_guardado_pct", 0)).replace(",", ".") or 0), reverse=True)[0]
        dec = {
            "post_id": mejor["id"],
            "estrategia": "Rescate por Tasa de Guardados",
            "hora_es": "20:30",
            "etiqueta_superior": "ARCHIVO HISTÓRICO DE MURCIA",
            "titular_historia": (mejor.get("gancho") or "Descubre este documento histórico")[:55],
        }
    return dec


def descargar_imagenes_post(post_id: str) -> list[Image.Image]:
    url = f"https://graph.facebook.com/v21.0/{post_id}"
    params = {
        "fields": "id,media_type,media_product_type,media_url,thumbnail_url,children{media_type,media_url,thumbnail_url}",
        "access_token": META_TOKEN,
    }
    r = cffi_requests.get(url, params=params, timeout=20).json()
    if "error" in r:
        raise RuntimeError(f"Error leyendo post {post_id} desde Meta: {r['error']}")

    urls_img = []
    if r.get("children") and r["children"].get("data"):
        hijos = r["children"]["data"]
        indices = [0]
        if len(hijos) >= 3:
            indices.append(1)
        if len(hijos) >= 5:
            indices.append(len(hijos) // 2)
        if len(hijos) >= 2:
            indices.append(len(hijos) - 1)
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
            im = Image.open(io.BytesIO(resp.content)).convert("RGBA")
            imagenes.append(im)

    if not imagenes:
        raise RuntimeError(f"No se pudieron descargar imágenes del post {post_id}.")
    return imagenes


def envolver_texto(draw: ImageDraw.ImageDraw, texto: str, fuente, max_w: int) -> list[str]:
    palabras = (texto or "").split()
    lineas, actual = [], ""
    for p in palabras:
        prueba = f"{actual} {p}".strip()
        bbox = draw.textbbox((0, 0), prueba, font=fuente)
        if bbox[2] - bbox[0] <= max_w or not actual:
            actual = prueba
        else:
            lineas.append(actual)
            actual = p
    if actual:
        lineas.append(actual)
    return lineas[:3]


def construir_story_mp4(tmp_dir: str, imagenes: list[Image.Image], etiqueta: str, titular: str, audio_path: str, audio_start: int, out_mp4: str):
    dur_total = 15.0
    n = len(imagenes)
    trans_dur = 0.40 if n > 1 else 0.0
    dur_clip = (dur_total + (n - 1) * trans_dur) / n
    frames_clip = int(round(dur_clip * 30))

    f_tag = cargar_fuente(FONT_SERIF_BOLD, 24)
    f_tit = cargar_fuente(FONT_SERIF_BOLD, 38)
    f_cta = cargar_fuente(FONT_SERIF_BOLD, 24)
    f_sub = cargar_fuente(FONT_SERIF_ITALIC, 22)

    clips = []
    for idx, im in enumerate(imagenes):
        lienzo = Image.new("RGBA", (1080, 1920), "#221212")
        draw = ImageDraw.Draw(lienzo)

        draw.rectangle([(34, 34), (1046, 1886)], outline="#C59B6D", width=3)
        draw.rectangle([(48, 48), (1032, 1872)], outline="#6E2625", width=2)

        et_txt = f"  {etiqueta.upper()[:34]}  "
        draw.rounded_rectangle([(200, 118), (880, 174)], radius=24, fill="#6A1B1A", outline="#C59B6D", width=2)
        draw.text((540, 146), et_txt, fill="#F5F0E6", font=f_tag, anchor="mm")

        lineas_tit = envolver_texto(draw, titular, f_tit, 900)
        yt = 225
        for lin in lineas_tit:
            draw.text((540, yt), lin, fill="#F5F0E6", font=f_tit, anchor="mm")
            yt += 48

        card_x1, card_y1, card_x2, card_y2 = 90, 390, 990, 1430
        draw.rounded_rectangle([(card_x1 + 10, card_y1 + 14), (card_x2 + 10, card_y2 + 14)], radius=18, fill="#120808")
        draw.rounded_rectangle([(card_x1, card_y1), (card_x2, card_y2)], radius=18, fill="#F4EFE6", outline="#C59B6D", width=3)

        draw.text((130, 422), "@lascorrelativasmurcianas", fill="#6A1B1A", font=f_tag)
        draw.text((950, 422), f"{idx+1}/{n}", fill="#5A4A42", font=f_sub, anchor="ra")

        box_w, box_h = 840, 840
        ratio = im.width / im.height
        w = box_w
        h = int(w / ratio)
        if h > box_h:
            h = box_h
            w = int(h * ratio)
        im_res = im.resize((max(1, w), max(1, h)), Image.Resampling.LANCZOS)
        dx = 120 + (box_w - w) // 2
        dy = 475 + (box_h - h) // 2
        lienzo.paste(im_res, (dx, dy), im_res)

        draw.text((540, 1375), "Archivo Documental de la Semana Santa de Murcia", fill="#5A4A42", font=f_sub, anchor="mm")

        draw.rounded_rectangle([(125, 1545), (955, 1665)], radius=20, fill="#F4EFE6", outline="#6E2625", width=3)
        draw.text((540, 1585), "📖 LEE EL DOCUMENTO COMPLETO EN EL PERFIL", fill="#6A1B1A", font=f_cta, anchor="mm")
        draw.text((540, 1628), "Toca @lascorrelativasmurcianas arriba para verlo", fill="#3B322E", font=f_sub, anchor="mm")

        png_path = os.path.join(tmp_dir, f"st_{idx:02d}.png")
        lienzo.convert("RGB").save(png_path, quality=92)

        clip_path = os.path.join(tmp_dir, f"st_clip_{idx:02d}.mp4")
        vf = (
            f"scale=2160:3840,"
            f"zoompan=z='1.0+0.05*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.5':"
            f"d={frames_clip}:s=1080x1920:fps=30,format=yuv420p"
        )
        subprocess.run([
            "ffmpeg", "-y", "-loop", "1", "-i", png_path,
            "-vf", vf, "-t", f"{dur_clip:.3f}", "-r", "30",
            "-c:v", "libx264", "-preset", "fast", "-crf", "24", clip_path
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        clips.append(clip_path)

    inputs = []
    for c in clips:
        inputs.extend(["-i", c])
    inputs.extend(["-ss", str(audio_start), "-i", audio_path])

    if len(clips) == 1:
        filter_v = "[0:v]format=yuv420p[vout]"
    else:
        partes = [f"[{i}:v]settb=AVTB[s{i}]" for i in range(len(clips))]
        prev = "s0"
        for k in range(len(clips) - 1):
            offset = max(0.2, (k + 1) * dur_clip - (k + 1) * trans_dur)
            out_lbl = f"xf{k}"
            partes.append(f"[{prev}][s{k + 1}]xfade=transition=dissolve:duration={trans_dur:.2f}:offset={offset:.3f}[{out_lbl}]")
            prev = out_lbl
        filter_v = ";".join(partes) + f";[{prev}]format=yuv420p[vout]"

    audio_idx = len(clips)
    af = f"[{audio_idx}:a]afade=t=in:st=0:d=1.0,afade=t=out:st=13.5:d=1.5,volume=0.85[aout]"

    subprocess.run(
        ["ffmpeg", "-y"] + inputs + [
            "-filter_complex", f"{filter_v};{af}",
            "-map", "[vout]", "-map", "[aout]",
            "-t", "15.0", "-r", "30", "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
            "-c:v", "libx264", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
            "-crf", "27", "-maxrate", "1800k", "-bufsize", "3600k",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
            "-movflags", "+faststart", out_mp4
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


def subir_story_drive(mp4_bytes: bytes, filename: str) -> dict:
    if not DRIVE_UPLOAD_URL or not DRIVE_FOLDER_ID:
        raise RuntimeError("Faltan DRIVE_UPLOAD_URL o DRIVE_FOLDER_ID en GitHub Secrets.")
    payload = {
        "folderId": DRIVE_FOLDER_ID,
        "fileName": filename,
        "mimeType": "video/mp4",
        "fileBase64": base64.b64encode(mp4_bytes).decode("utf-8"),
    }
    r = requests.post(DRIVE_UPLOAD_URL, json=payload, timeout=(15, 90))
    texto = (r.text or "").strip()
    if r.status_code == 200 and texto.startswith("{"):
        return r.json()
    raise RuntimeError(f"Respuesta no válida de Apps Script (HTTP {r.status_code}, {len(mp4_bytes)//1024} KB): {texto[:300]}")


def main():
    print("==================================================")
    print("  CURADOR AUTÓNOMO DE HISTORIAS - LAS CORRELATIVAS")
    print("==================================================")

    decision = elegir_post_y_hora_con_agentes()
    post_id = decision["post_id"]
    print(f"-> Post elegido por los Agentes: {post_id}")
    print(f"-> Estrategia: {decision.get('estrategia')} | Hora óptima ES: {decision.get('hora_es')}")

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
        imagenes = descargar_imagenes_post(post_id)
        audio_path, start_sec = obtener_audio_marcha(tmp_dir)

        nombre_mp4 = f"story_{int(time.time())}.mp4"
        out_mp4 = os.path.join(tmp_dir, nombre_mp4)
        print(f"-> Montando Historia 9:16 (15s, {len(imagenes)} láminas + marcha)...")
        construir_story_mp4(
            tmp_dir,
            imagenes,
            decision.get("etiqueta_superior", "ARCHIVO DE MURCIA"),
            decision.get("titular_historia", "Historia de la Semana Santa de Murcia"),
            audio_path,
            start_sec,
            out_mp4,
        )

        with open(out_mp4, "rb") as f:
            mp4_bytes = f.read()
        print(f"-> Story MP4 generada ({len(mp4_bytes)//1024} KB). Subiendo a Drive...")
        res_drive = subir_story_drive(mp4_bytes, nombre_mp4)
        file_id = res_drive.get("id", "")

    asegurar_pestana("Programadas_IG", ["ID_Publicacion", "Cofradia", "Fecha_Programada", "Hora_Programada", "Timestamp_ISO", "Drive_Folder_Id", "File_IDs_JSON", "Caption", "Estado", "Resultado_IG", "Colaboradores"])
    id_prog = f"STORY_AUTO_{int(time.time() * 1000)}"
    titulo_cola = f"📱 STORY: {decision.get('titular_historia', 'Archivo')[:40]}"

    sheets_svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID,
        range="'Programadas_IG'!A:K",
        valueInputOption="USER_ENTERED",
        body={"values": [[
            id_prog,
            titulo_cola,
            dt_prog.strftime("%d/%m/%Y"),
            dt_prog.strftime("%H:%M:%S"),
            iso_utc,
            DRIVE_FOLDER_ID,
            json.dumps({"tipo": "STORY", "videoFileId": file_id}),
            decision.get("estrategia", ""),
            "PROGRAMADO",
            "",
            "",
        ]]},
    ).execute()

    sheets_svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID,
        range="'Historial_Historias_IG'!A:D",
        valueInputOption="USER_ENTERED",
        body={"values": [[post_id, dt_prog.strftime("%d/%m/%Y %H:%M"), decision.get("titular_historia", ""), decision.get("estrategia", "")]]},
    ).execute()

    print(f"-> [PROGRAMADO] Historia agendada para el {dt_prog.strftime('%d/%m/%Y a las %H:%M')} (ES).")


if __name__ == "__main__":
    main()
