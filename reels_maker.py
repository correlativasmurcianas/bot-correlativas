import os
import re
import io
import sys
import glob
import json
import time
import wave
import random
import base64
import asyncio
import tempfile
import subprocess
from datetime import datetime
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import edge_tts
import pypdfium2 as pdfium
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

GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()

MODELOS_TEXTO = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]
MODELOS_TTS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
PESTANA_REELS = "Cola_Reels"
VOZ_FALLBACK_EDGE = "es-ES-AlvaroNeural"

# Música procesional y sacra libre de derechos (CC-BY 4.0 Kevin MacLeod) si no hay MP3 propio en carpeta musica/
MUSICAS_SOLEMNES_URL = [
    "https://incompetech.com/music/royalty-free/mp3-royaltyfree/Funeral%20March%20for%20Brass.mp3",
    "https://incompetech.com/music/royalty-free/mp3-royaltyfree/At%20Rest.mp3",
    "https://incompetech.com/music/royalty-free/mp3-royaltyfree/Rites.mp3",
]

FONT_SERIF_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"
FONT_SERIF_ITALIC = "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf"
FONT_FALLBACK = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"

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
            r = s.get(url, timeout=30)
            if r.status_code == 200 and len(r.content) > 500:
                ct = (r.headers.get("content-type") or "").lower()
                if "text/html" not in ct:
                    return r.content
                m = re.search(r'confirm=([0-9A-Za-z_\-]+)', r.text)
                if m:
                    r2 = s.get(
                        f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm={m.group(1)}",
                        timeout=30,
                    )
                    if r2.status_code == 200 and len(r2.content) > 500 and "text/html" not in (r2.headers.get("content-type") or "").lower():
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


def restaurar_periodico_antiguo(orig_img: Image.Image) -> Image.Image:
    """Restauración óptica con OpenCV: enderezado suave, realce adaptativo CLAHE y tono sepia documental."""
    try:
        arr = np.array(orig_img.convert("RGB"))
        bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

        # 1) Enderezado leve si el escaneo viene inclinado (±4.5°)
        edges = cv2.Canny(gray, 60, 180, apertureSize=3)
        lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=140, minLineLength=gray.shape[1] // 4, maxLineGap=20)
        if lines is not None:
            angulos = []
            for l in lines[:40]:
                x1, y1, x2, y2 = l[0]
                if abs(x2 - x1) > abs(y2 - y1) * 2:
                    ang = np.degrees(np.arctan2(y2 - y1, x2 - x1))
                    if -4.5 <= ang <= 4.5:
                        angulos.append(ang)
            if angulos:
                ang_med = float(np.median(angulos))
                if abs(ang_med) > 0.35:
                    h, w = bgr.shape[:2]
                    M = cv2.getRotationMatrix2D((w / 2, h / 2), ang_med, 1.0)
                    bgr = cv2.warpAffine(bgr, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
                    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)

        # 2) Contraste adaptativo CLAHE para resaltar tinta de 1895 sin quemar el papel
        clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
        l_enh = clahe.apply(gray)
        l_enh = cv2.fastNlMeansDenoising(l_enh, None, h=5, templateWindowSize=7, searchWindowSize=15)

        # 3) Tono cálido de papel antiguo (#EAE0CC) y tinta sepia profunda (#241A15)
        norm = l_enh.astype(np.float32) / 255.0
        norm = np.clip((norm - 0.06) / 0.88, 0.0, 1.0)
        tinta = np.array([36, 26, 21], dtype=np.float32)
        papel = np.array([234, 224, 204], dtype=np.float32)
        sepia_rgb = (tinta[None, None, :] * (1.0 - norm[:, :, None]) + papel[None, None, :] * norm[:, :, None]).astype(np.uint8)
        print("   -> Periódico restaurado ópticamente con OpenCV (deskew + CLAHE + tono archivo).")
        return Image.fromarray(sepia_rgb, mode="RGB")
    except Exception as e:
        print(f"   [OpenCV AVISO] Se usa imagen original sin restaurar: {e}")
        return orig_img.convert("RGB")


def subir_video_a_drive(mp4_bytes: bytes, folder_id: str, filename: str) -> dict:
    if not DRIVE_UPLOAD_URL:
        raise RuntimeError("Falta DRIVE_UPLOAD_URL en GitHub Secrets.")
    b64 = base64.b64encode(mp4_bytes).decode("utf-8")
    payload = {
        "folderId": folder_id,
        "fileName": filename,
        "mimeType": "video/mp4",
        "fileBase64": b64,
    }
    r = requests.post(DRIVE_UPLOAD_URL, json=payload, timeout=(15, 110))
    if r.status_code == 200:
        return r.json()
    raise RuntimeError(f"Error subiendo Reel a Drive ({r.status_code}): {r.text[:180]}")


def _llamar_ia_guion(prompt: str) -> str:
    for idx_k, k in enumerate(GEMINI_KEYS):
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=20_000))
        for mod in MODELOS_TEXTO:
            try:
                resp = client.models.generate_content(model=mod, contents=prompt)
                if resp.text and len(resp.text.strip()) > 30:
                    return resp.text.strip()
            except Exception as e:
                print(f"   [Gemini {mod} clave {idx_k+1}] {str(e)[:100]}")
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
                txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
                if len(txt) > 30:
                    return txt
        except Exception as e:
            print(f"   [Groq Guion ERROR] {e}")

    return ""


def generar_guion_locucion(cofradia: str, periodico: str, fecha_doc: str, laminas: list, caption: str) -> str:
    resumen_laminas = []
    for idx, lam in enumerate(laminas, 1):
        tit = str(lam.get("titulo", "")).strip()
        cpo = str(lam.get("cuerpo", "")).strip()
        if tit or cpo:
            resumen_laminas.append(f"Lámina {idx}: {tit}. {cpo}")
    base_editorial = "\n".join(resumen_laminas)[:3500] or caption[:1500]

    prompt = (
        f"Eres un veterano archivero y nazareno de Murcia, narrador de documentales históricos para 'Las Correlativas Murcianas'. "
        f"Convierte fielmente este documento elegido sobre {cofradia} ({periodico}, {fecha_doc}) "
        f"en un guion hablado solemne y emotivo de unos 35 a 42 segundos (entre 75 y 100 palabras).\n"
        f"REGLAS ESTRICTAS:\n"
        f"- NO inventes ningún dato ni fecha fuera del texto base.\n"
        f"- Empieza con una frase inicial corta y evocadora (máximo 10 palabras) que atrape al oído.\n"
        f"- Usa frases cortas y bien puntuadas (puntos y comas) para que la locución respire con solemnidad nazarena y poso murciano.\n"
        f"- Sin asteriscos, sin emojis, sin corchetes ni acotaciones; escribe SOLO el texto exacto a pronunciar.\n"
        f"- Termina invitando serenamente a guardar este documento de Las Correlativas Murcianas.\n\n"
        f"TEXTO BASE:\n{base_editorial}"
    )
    guion = _llamar_ia_guion(prompt)
    if guion:
        guion = re.sub(r"[*_#\[\]]", "", guion)
        guion = re.sub(r"\s+", " ", guion).strip()
        return guion

    partes = [f"{str(l.get('titulo', '')).strip()}. {str(l.get('cuerpo', '')).strip()}" for l in laminas[:4]]
    return re.sub(r"\s+", " ", " ".join(partes))[:550]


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


def _tts_gemini_solemne(texto: str, path_wav: str) -> bool:
    if not GEMINI_KEYS:
        return False

    for idx_k, k in enumerate(GEMINI_KEYS):
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=50_000))
        for mod in MODELOS_TTS:
            try:
                print(f"   -> Generando voz humana solemne con {mod} (Charon es-ES, clave {idx_k+1})...")
                resp = client.models.generate_content(
                    model=mod,
                    contents=texto,
                    config=types.GenerateContentConfig(
                        response_modalities=["AUDIO"],
                        speech_config=types.SpeechConfig(
                            language_code="es-ES",
                            voice_config=types.VoiceConfig(
                                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")
                            ),
                        ),
                    ),
                )
                cand = resp.candidates[0] if resp.candidates else None
                parts = cand.content.parts if cand and cand.content else []
                for part in parts:
                    if getattr(part, "inline_data", None) and part.inline_data.data:
                        raw = part.inline_data.data
                        pcm = base64.b64decode(raw) if isinstance(raw, str) else raw
                        if len(pcm) > 4000:
                            raw_wav = path_wav + ".raw.wav"
                            with wave.open(raw_wav, "wb") as wf:
                                wf.setnchannels(1)
                                wf.setsampwidth(2)
                                wf.setframerate(24000)
                                wf.writeframes(pcm)
                            subprocess.run([
                                "ffmpeg", "-y", "-i", raw_wav,
                                "-af", "loudnorm=I=-16:TP=-1.5:LRA=9",
                                "-ar", "44100", "-ac", "2", path_wav
                            ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                            return True
            except Exception as e:
                print(f"   [Gemini TTS {mod}] {str(e)[:130]}")
    return False


async def _sintetizar_edge_tts(texto: str, path_mp3: str):
    communicate = edge_tts.Communicate(texto, VOZ_FALLBACK_EDGE, rate="-3%", pitch="-3Hz", boundary="WordBoundary")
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


def _alinear_con_faster_whisper(path_voz_wav: str, texto_original: str, delay_intro: float):
    """Usa faster-whisper (open source CPU) para sacar marcas exactas palabra por palabra."""
    try:
        from faster_whisper import WhisperModel
        model = WhisperModel("tiny", device="cpu", compute_type="int8")
        segments, _ = model.transcribe(path_voz_wav, language="es", word_timestamps=True, beam_size=1)
        w_events = []
        for seg in segments:
            for w in (seg.words or []):
                w_events.append((w.start, w.end, w.word.strip()))

        if len(w_events) < 5:
            return []

        palabras_guion = texto_original.split()
        # Si coinciden aproximadamente en número, usamos las palabras exactas del guion con los tiempos de Whisper
        if abs(len(w_events) - len(palabras_guion)) <= max(4, int(len(palabras_guion) * 0.25)):
            alineadas = []
            for idx, pal in enumerate(palabras_guion):
                w_idx = min(len(w_events) - 1, int(round(idx * (len(w_events) - 1) / max(1, len(palabras_guion) - 1))))
                alineadas.append((w_events[w_idx][0], w_events[w_idx][1], pal))
            w_events = alineadas

        bloques = []
        grupo = []
        for ev in w_events:
            grupo.append(ev)
            if len(grupo) >= 5 or ev[2].endswith((".", ",", ";", ":", "!", "?")):
                t_ini = grupo[0][0] + delay_intro
                t_fin = max(grupo[-1][1], grupo[0][0] + 0.5) + delay_intro
                bloques.append((t_ini, t_fin, " ".join(g[2] for g in grupo)))
                grupo = []
        if grupo:
            bloques.append((grupo[0][0] + delay_intro, grupo[-1][1] + delay_intro + 0.3, " ".join(g[2] for g in grupo)))
        print(f"   -> Subtítulos sincronizados al milisegundo con faster-whisper ({len(bloques)} bloques).")
        return bloques
    except Exception as e:
        print(f"   [Whisper AVISO] Fallback de subtítulos: {e}")
        return []


def _detectar_ventana_voz(path_audio: str, dur_total: float):
    try:
        proc = subprocess.run(
            ["ffmpeg", "-i", path_audio, "-af", "silencedetect=noise=-35dB:d=0.20", "-f", "null", "-"],
            capture_output=True, text=True
        )
        txt = proc.stderr
        inicio = 0.0
        fin = dur_total
        m_start = re.search(r"silence_start:\s*([0-9.]+).*?silence_end:\s*([0-9.]+)", txt, re.S)
        if m_start and float(m_start.group(1)) < 0.25:
            inicio = float(m_start.group(2))
        ends = re.findall(r"silence_start:\s*([0-9.]+)", txt)
        if ends and float(ends[-1]) > dur_total - 1.5 and float(ends[-1]) > inicio + 2.0:
            fin = float(ends[-1])
        return inicio, max(inicio + 2.0, fin)
    except Exception:
        return 0.0, dur_total


def generar_voz_y_srt(texto: str, path_voz_wav: str, path_srt: str, delay_intro: float = 1.2) -> float:
    uso_gemini = _tts_gemini_solemne(texto, path_voz_wav)
    eventos = []

    if not uso_gemini:
        print("   -> Usando voz fallback Edge-TTS...")
        tmp_mp3 = path_voz_wav + ".mp3"
        eventos = asyncio.run(_sintetizar_edge_tts(texto, tmp_mp3))
        subprocess.run([
            "ffmpeg", "-y", "-i", tmp_mp3,
            "-af", "loudnorm=I=-16:TP=-1.5:LRA=9",
            "-ar", "44100", "-ac", "2", path_voz_wav
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    duracion = obtener_duracion_audio(path_voz_wav)
    bloques = _alinear_con_faster_whisper(path_voz_wav, texto, delay_intro)

    if not bloques and eventos and len(eventos) >= 4:
        grupo = []
        for ev in eventos:
            grupo.append(ev)
            if len(grupo) >= 5 or ev[2].endswith((".", ",", ";", ":", "!", "?")):
                t_ini = grupo[0][0] + delay_intro
                t_fin = max(grupo[-1][1], grupo[0][0] + 0.5) + delay_intro
                bloques.append((t_ini, t_fin, " ".join(g[2] for g in grupo)))
                grupo = []
        if grupo:
            bloques.append((grupo[0][0] + delay_intro, duracion + delay_intro, " ".join(g[2] for g in grupo)))

    if not bloques:
        t0, t1 = _detectar_ventana_voz(path_voz_wav, duracion)
        t_activo = max(2.0, t1 - t0)
        grupos, actual = [], []
        for w in texto.split():
            actual.append(w)
            if len(actual) >= 5 or w.endswith((".", ",", ";", ":", "!", "?")):
                grupos.append(" ".join(actual))
                actual = []
        if actual:
            grupos.append(" ".join(actual))
        pesos = [max(4, len(g) + (10 if g.endswith((".", "!", "?")) else (4 if g.endswith((",", ";", ":")) else 0))) for g in grupos]
        total_peso = max(1, sum(pesos))
        cursor = t0 + delay_intro
        for g, p in zip(grupos, pesos):
            dur_g = t_activo * (p / total_peso)
            bloques.append((cursor, cursor + max(0.55, dur_g), g))
            cursor += dur_g

    with open(path_srt, "w", encoding="utf-8") as f_srt:
        for i, (ini, fin, txt) in enumerate(bloques, 1):
            f_srt.write(f"{i}\n{_formato_tiempo_srt(ini)} --> {_formato_tiempo_srt(fin)}\n{txt}\n\n")

    return duracion


def obtener_musica_fondo(tmp_dir: str, dur_total: float) -> str:
    archivos_locales = []
    for ext in ("*.mp3", "*.ogg", "*.wav", "*.m4a"):
        archivos_locales.extend(glob.glob(os.path.join("musica", ext)))
    if archivos_locales:
        elegido = random.choice(archivos_locales)
        print(f"   -> Usando música cofrade propia del repositorio: {elegido}")
        return elegido

    s = cffi_requests.Session(impersonate="chrome")
    for url in MUSICAS_SOLEMNES_URL:
        try:
            r = s.get(url, timeout=20)
            ct = (r.headers.get("content-type") or "").lower()
            if r.status_code == 200 and len(r.content) > 40_000 and "text/html" not in ct:
                out_mus = os.path.join(tmp_dir, "musica_fondo.mp3")
                with open(out_mus, "wb") as f:
                    f.write(r.content)
                print(f"   -> Música solemne procesional cargada: {url.split('/')[-1]}")
                return out_mus
        except Exception as e:
            print(f"   [Musica URL AVISO] {e}")

    out_syn = os.path.join(tmp_dir, "organo_solemne.wav")
    subprocess.run([
        "ffmpeg", "-y", "-f", "lavfi",
        "-i", f"aevalsrc=0.18*sin(2*PI*73.42*t)+0.14*sin(2*PI*110*t)+0.10*sin(2*PI*146.83*t)+0.08*sin(2*PI*174.61*t):d={dur_total:.2f}",
        "-af", "lowpass=f=380,aecho=0.8:0.88:60:0.4", out_syn
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return out_syn


def _crear_fondo_pergamino_antiguo() -> Image.Image:
    bg = Image.new("RGBA", (1080, 1920), "#ECE3D3")
    draw = ImageDraw.Draw(bg)
    for y in range(0, 1920, 6):
        delta = int(6 * ((y % 47) / 47.0 - 0.5))
        draw.line([(0, y), (1080, y)], fill=(236 + delta, 227 + delta, 211 + delta, 255), width=6)
    draw.rectangle([(36, 36), (1044, 1884)], outline="#6E2625", width=4)
    draw.rectangle([(48, 48), (1032, 1872)], outline="#A8824A", width=2)
    return bg


def _pegar_con_sombra(base: Image.Image, img: Image.Image, x: int, y: int, w: int, h: int):
    sombra = Image.new("RGBA", (w + 34, h + 34), (0, 0, 0, 0))
    ds = ImageDraw.Draw(sombra)
    ds.rectangle([(16, 16), (w + 18, h + 18)], fill=(35, 20, 15, 115))
    sombra = sombra.filter(ImageFilter.GaussianBlur(12))
    base.paste(sombra, (x - 10, y - 6), sombra)
    resized = img.convert("RGBA").resize((w, h), Image.Resampling.LANCZOS)
    base.paste(resized, (x, y), resized)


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
    canvas.paste(resized, (box_x + (box_w - w) // 2, box_y + (box_h - h) // 2), resized)


def _dibujar_cabecera_vertical(draw: ImageDraw.ImageDraw, cofradia: str, periodico: str, fecha_doc: str):
    f_kicker = cargar_fuente(FONT_SERIF_BOLD, 22)
    f_tit = cargar_fuente(FONT_SERIF_BOLD, 34)
    f_sub = cargar_fuente(FONT_SERIF_ITALIC, 24)
    draw.text((86, 88), "LAS CORRELATIVAS MURCIANAS  •  ARCHIVO HISTÓRICO", fill="#5A4A42", font=f_kicker)
    draw.line([(86, 126), (830, 126)], fill="#A8824A", width=2)
    draw.text((86, 146), (cofradia or "SEMANA SANTA DE MURCIA").upper()[:34], fill="#6A1B1A", font=f_tit)
    sub = f"{periodico}  ({fecha_doc})".strip(" ()")
    if sub:
        draw.text((86, 194), sub[:50], fill="#3B322E", font=f_sub)


def _mezclar_audio_profesional(tmp_dir: str, path_voz_wav: str, path_musica: str, dur_total: float, delay_intro: float = 1.2) -> str:
    delay_ms = int(delay_intro * 1000)
    fade_out_st = max(0.5, dur_total - 1.8)
    out_audio = os.path.join(tmp_dir, "audio_final.m4a")
    fc = (
        f"[0:a]aformat=sample_rates=44100:channel_layouts=stereo,adelay={delay_ms}|{delay_ms},apad[v_pad];"
        f"[v_pad]asplit=2[v_mix][v_sc];"
        f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo,aloop=loop=-1:size=2000000000,"
        f"atrim=0:{dur_total:.2f},volume=0.25,afade=t=in:st=0:d=1.0,afade=t=out:st={fade_out_st:.2f}:d=1.8[mus];"
        f"[mus][v_sc]sidechaincompress=threshold=0.02:ratio=5:attack=100:release=450[mus_duck];"
        f"[v_mix][mus_duck]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,atrim=0:{dur_total:.2f}[aout]"
    )
    subprocess.run([
        "ffmpeg", "-y", "-i", path_voz_wav, "-i", path_musica,
        "-filter_complex", fc, "-map", "[aout]",
        "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "128k", out_audio
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return out_audio


def construir_reel_carrusel(tmp_dir: str, lamina_imgs: list, logo_img, escudo_img, cofradia: str, periodico: str, fecha_doc: str, path_audio_mix: str, path_srt: str, dur_total: float, out_mp4: str):
    n = len(lamina_imgs)
    fade_dur = 0.45 if n > 1 else 0.0
    dur_clip = max(2.8, (dur_total + (n - 1) * fade_dur) / n)
    frames_clip = int(round(dur_clip * 30))

    overlay = _crear_fondo_pergamino_antiguo()
    draw_ov = ImageDraw.Draw(overlay)
    _dibujar_cabecera_vertical(draw_ov, cofradia, periodico, fecha_doc)
    _pegar_imagen_proporcional(overlay, logo_img, 868, 68, 126, 126)
    _pegar_imagen_proporcional(overlay, escudo_img, 82, 1756, 86, 86)
    f_pie = cargar_fuente(FONT_SERIF_BOLD, 21)
    draw_ov.text((540, 1810), "@lascorrelativasmurcianas  •  Patrimonio e Historia", fill="#5A4A42", font=f_pie, anchor="mm")
    draw_ov.rectangle([(52, 275), (1028, 1345)], fill=(0, 0, 0, 0))
    overlay_path = os.path.join(tmp_dir, "overlay_carrusel.png")
    overlay.save(overlay_path)

    clips = []
    for idx, lam in enumerate(lamina_imgs):
        escena = _crear_fondo_pergamino_antiguo()
        _pegar_con_sombra(escena, lam, 62, 305, 956, 956)
        png_path = os.path.join(tmp_dir, f"escena_{idx:02d}.png")
        escena.convert("RGB").save(png_path, quality=95)

        clip_path = os.path.join(tmp_dir, f"clip_{idx:02d}.mp4")
        if idx == 0:
            zp = f"z='1.0+0.13*(on/{frames_clip})':x='iw/2-(iw/zoom/2)':y='ih*0.36-(ih/zoom/2)'"
        elif idx == n - 1:
            zp = f"z='1.02+0.15*(on/{frames_clip})':x='iw/2-(iw/zoom/2)':y='ih*0.44-(ih/zoom/2)'"
        elif idx % 2 == 1:
            zp = f"z='1.10-0.08*(on/{frames_clip})':x='(iw-iw/zoom)*(0.2+0.6*(on/{frames_clip}))':y='ih/2-(ih/zoom/2)'"
        else:
            zp = f"z='1.02+0.09*(on/{frames_clip})':x='(iw-iw/zoom)*(0.8-0.6*(on/{frames_clip}))':y='ih/2-(ih/zoom/2)'"

        vf = f"scale=2160:3840,zoompan={zp}:d={frames_clip}:s=1080x1920:fps=30,settb=AVTB,format=yuv420p"
        subprocess.run([
            "ffmpeg", "-y", "-loop", "1", "-i", png_path,
            "-vf", vf, "-t", f"{dur_clip:.2f}",
            "-c:v", "libx264", "-preset", "fast", "-crf", "21", clip_path
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        clips.append(clip_path)

    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F5F0E6,BackColour=&HBB1A1614,BorderStyle=4,Outline=0,Shadow=0,MarginV=125,Alignment=2"

    inputs_cmd = []
    for c in clips:
        inputs_cmd.extend(["-i", c])
    inputs_cmd.extend(["-i", overlay_path, "-i", path_audio_mix])

    fc_parts = []
    if n == 1:
        fc_parts.append("[0:v]setpts=PTS-STARTPTS[vseq];")
    else:
        transiciones = ["dissolve", "fade", "smoothleft", "dissolve", "fade"]
        prev_lbl = "0:v"
        for i in range(1, n):
            offset = i * (dur_clip - fade_dur)
            out_lbl = "vseq" if i == n - 1 else f"vx{i}"
            tr = transiciones[(i - 1) % len(transiciones)]
            fc_parts.append(f"[{prev_lbl}][{i}:v]xfade=transition={tr}:duration={fade_dur:.2f}:offset={offset:.3f}[{out_lbl}];")
            prev_lbl = out_lbl

    ov_idx = n
    aud_idx = n + 1
    fc_parts.append(
        f"[vseq][{ov_idx}:v]overlay=0:0,vignette=PI/6,noise=alls=4:allf=t+u,"
        f"subtitles='{srt_esc}':force_style='{estilo}'[vout]"
    )

    subprocess.run(
        ["ffmpeg", "-y"] + inputs_cmd + [
            "-filter_complex", "".join(fc_parts),
            "-map", "[vout]", "-map", f"{aud_idx}:a",
            "-c:v", "libx264", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p", "-crf", "22",
            "-c:a", "copy", "-movflags", "+faststart", "-t", f"{dur_total:.2f}", out_mp4
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


def construir_reel_periodico(tmp_dir: str, orig_img: Image.Image, logo_img, escudo_img, cofradia: str, periodico: str, fecha_doc: str, path_audio_mix: str, path_srt: str, dur_total: float, out_mp4: str):
    overlay = _crear_fondo_pergamino_antiguo()
    draw = ImageDraw.Draw(overlay)
    _dibujar_cabecera_vertical(draw, cofradia, periodico, fecha_doc)
    _pegar_imagen_proporcional(overlay, logo_img, 868, 68, 126, 126)
    _pegar_imagen_proporcional(overlay, escudo_img, 82, 1756, 86, 86)

    draw.rectangle([(64, 278), (1016, 1408)], outline="#6E2625", width=5)
    draw.rectangle([(70, 284), (1010, 1402)], fill=(0, 0, 0, 0), outline="#A8824A", width=2)
    f_pie = cargar_fuente(FONT_SERIF_BOLD, 21)
    draw.text((540, 1810), "DOCUMENTO HISTÓRICO ORIGINAL  •  LAS CORRELATIVAS MURCIANAS", fill="#5A4A42", font=f_pie, anchor="mm")
    overlay_path = os.path.join(tmp_dir, "overlay_periodico.png")
    overlay.save(overlay_path)

    restored = restaurar_periodico_antiguo(orig_img)
    paper_bg = Image.new("RGB", (1880, 2240), "#EAE0CC")
    ratio = restored.width / restored.height
    pw = 1820
    ph = int(pw / ratio)
    if ph > 2180:
        ph = 2180
        pw = int(ph * ratio)
    orig_res = restored.resize((pw, ph), Image.Resampling.LANCZOS)
    paper_bg.paste(orig_res, ((1880 - pw) // 2, (2240 - ph) // 2))
    orig_path = os.path.join(tmp_dir, "periodico_hd.png")
    paper_bg.save(orig_path, quality=95)

    # 4 planos cinematográficos unidos con transiciones suaves sobre el ejemplar restaurado
    fade_dur = 0.45
    n_shots = 4
    dur_shot = (dur_total + (n_shots - 1) * fade_dur) / n_shots
    frames_shot = int(round(dur_shot * 30))

    movimientos = [
        f"z='1.0+0.20*(on/{frames_shot})':x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*0.25'",
        f"z='1.55+0.22*(on/{frames_shot})':x='(iw-iw/zoom)*(0.20+0.55*(on/{frames_shot}))':y='(ih-ih/zoom)*0.12'",
        f"z='1.65':x='(iw-iw/zoom)*(0.52-0.12*(on/{frames_shot}))':y='(ih-ih/zoom)*(0.22+0.44*(on/{frames_shot}))'",
        f"z='1.68-0.42*(on/{frames_shot})':x='iw/2-(iw/zoom/2)':y='(ih-ih/zoom)*(0.66-0.24*(on/{frames_shot}))'",
    ]

    shots = []
    for i, zp in enumerate(movimientos):
        shot_path = os.path.join(tmp_dir, f"shot_{i:02d}.mp4")
        vf = f"scale=1880:2236,zoompan={zp}:d={frames_shot}:s=940x1118:fps=30,settb=AVTB,format=yuv420p"
        subprocess.run([
            "ffmpeg", "-y", "-loop", "1", "-i", orig_path,
            "-vf", vf, "-t", f"{dur_shot:.2f}",
            "-c:v", "libx264", "-preset", "fast", "-crf", "21", shot_path
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shots.append(shot_path)

    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F5F0E6,BackColour=&HBB1A1614,BorderStyle=4,Outline=0,Shadow=0,MarginV=125,Alignment=2"

    inputs_cmd = []
    for s_p in shots:
        inputs_cmd.extend(["-i", s_p])
    inputs_cmd.extend(["-i", overlay_path, "-i", path_audio_mix])

    fc = [
        f"[0:v][1:v]xfade=transition=dissolve:duration={fade_dur}:offset={dur_shot - fade_dur:.3f}[s1];",
        f"[s1][2:v]xfade=transition=fade:duration={fade_dur}:offset={2 * (dur_shot - fade_dur):.3f}[s2];",
        f"[s2][3:v]xfade=transition=dissolve:duration={fade_dur}:offset={3 * (dur_shot - fade_dur):.3f}[paper];",
        f"color=c=#EAE0CC:s=1080x1920:d={dur_total:.2f}:r=30[base];",
        f"[base][paper]overlay=70:284[with_paper];",
        f"[with_paper][4:v]overlay=0:0,vignette=PI/6,noise=alls=4:allf=t+u,subtitles='{srt_esc}':force_style='{estilo}'[vout]"
    ]

    subprocess.run(
        ["ffmpeg", "-y"] + inputs_cmd + [
            "-filter_complex", "".join(fc),
            "-map", "[vout]", "-map", "5:a",
            "-c:v", "libx264", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p", "-crf", "22",
            "-c:a", "copy", "-movflags", "+faststart", "-t", f"{dur_total:.2f}", out_mp4
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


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

    print(f"\n-> Procesando Reel {id_reel} | Modo: {modo} | Cofradía: {cofradia}")
    actualizar_fila_reel(fila, "PROCESANDO")

    laminas_texto = json.loads(guion_json or "[]")
    file_ids = json.loads(file_ids_json or "[]")

    texto_locucion = generar_guion_locucion(cofradia, periodico, fecha_doc, laminas_texto, caption)
    print(f"   -> Guion locución ({len(texto_locucion.split())} palabras): {texto_locucion[:110]}...")

    with tempfile.TemporaryDirectory() as tmp_dir:
        delay_intro = 1.2
        path_voz = os.path.join(tmp_dir, "voz.wav")
        path_srt = os.path.join(tmp_dir, "subs.srt")
        dur_voz = generar_voz_y_srt(texto_locucion, path_voz, path_srt, delay_intro=delay_intro)
        dur_total = max(14.0, delay_intro + dur_voz + 1.6)
        print(f"   -> Voz lista ({dur_voz:.1f}s) | Duración total Reel: {dur_total:.1f}s")

        path_musica = obtener_musica_fondo(tmp_dir, dur_total)
        path_audio_mix = _mezclar_audio_profesional(tmp_dir, path_voz, path_musica, dur_total, delay_intro=delay_intro)
        print("   -> Banda sonora mezclada con auto-ducking bajo la voz.")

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
            print("   -> Renderizando documental Ken Burns multi-plano (Periódico Antiguo Vivo)...")
            construir_reel_periodico(
                tmp_dir, orig_img, logo_img, escudo_img,
                cofradia, periodico, fecha_doc, path_audio_mix, path_srt, dur_total, out_mp4
            )
        else:
            lamina_imgs = []
            for fid in file_ids:
                b = descargar_drive_por_id(fid)
                if b:
                    lamina_imgs.append(bytes_a_imagen_pil(b))
            if not lamina_imgs:
                raise RuntimeError("No se pudieron descargar las láminas PNG desde Drive.")
            print(f"   -> Renderizando Carrusel Cinematográfico ({len(lamina_imgs)} láminas con xfade)...")
            construir_reel_carrusel(
                tmp_dir, lamina_imgs, logo_img, escudo_img,
                cofradia, periodico, fecha_doc, path_audio_mix, path_srt, dur_total, out_mp4
            )

        with open(out_mp4, "rb") as f_mp4:
            mp4_bytes = f_mp4.read()
        print(f"   -> MP4 generado ({len(mp4_bytes) // 1024} KB). Subiendo a Drive...")

        res_drive = subir_video_a_drive(mp4_bytes, folder_id, nombre_mp4)
        reel_file_id = res_drive.get("id", "")
        reel_url = res_drive.get("url", "")
        actualizar_fila_reel(fila, "LISTO", reel_file_id, reel_url)
        print(f"   -> [LISTO] Reel guardado en Drive: {reel_url}")


def main():
    print("==================================================")
    print("  FÁBRICA DE REELS v3 - LAS CORRELATIVAS MURCIANAS")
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
        print("-> No hay Reels pendientes en 'Cola_Reels'.")
        return

    for fila, row in pendientes[:3]:
        try:
            procesar_trabajo(fila, row)
        except Exception as e:
            print(f"   [ERROR REEL fila {fila}] {e}")
            actualizar_fila_reel(fila, f"ERROR: {str(e)[:120]}")

    print("==================================================")
    print("  FIN DE FÁBRICA DE REELS")
    print("==================================================")


if __name__ == "__main__":
    main()
