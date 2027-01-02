from __future__ import annotations

import asyncio
import base64
import concurrent.futures
import difflib
import html as html_lib
import importlib
import importlib.util
import inspect
import io
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timedelta
from typing import Any
import urllib.parse
import wave

import cv2
import edge_tts
import numpy as np
import pypdfium2 as pdfium
import requests
from curl_cffi import requests as cffi_requests
from google import genai
from google.genai import types
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from PIL import Image, ImageDraw, ImageFilter

import cine_huerta as ch
from ecosistema_contratos import redactar_secretos, url_publica_segura
import estudio_vivo as ev
import modos_lab
from lexico_murciano import normalizar_lexico_murciano


def _cargar_opcional(nombre: str) -> Any:
    if importlib.util.find_spec(nombre) is None:
        return None
    try:
        return importlib.import_module(nombre)
    except Exception:
        return None


anti_slop_es: Any = _cargar_opcional("anti_slop_es")

_fw_mod = _cargar_opcional("faster_whisper")
WhisperModel: Any = getattr(_fw_mod, "WhisperModel", None) if _fw_mod is not None else None

_gc_mod = _cargar_opcional("gradio_client")
GradioClient: Any = getattr(_gc_mod, "Client", None) if _gc_mod is not None else None
gradio_handle_file: Any = getattr(_gc_mod, "handle_file", None) if _gc_mod is not None else None

if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
ZAI_API_KEY = os.environ.get("ZAI_API_KEY", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
POLLINATIONS_API_KEY = os.environ.get("POLLINATIONS_API_KEY", "").strip()
HF_TOKEN = os.environ.get("HF_TOKEN", "").strip()
ACCION_REELS = os.environ.get("ACCION_REELS", "generar_reels").strip().lower()
SOLO_EPOCA = os.environ.get("SOLO_EPOCA", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()


def _bin(nombre: str) -> str:
    return shutil.which(nombre) or nombre


def _limpiar_cf_token(raw: str) -> str:
    s = (raw or "").strip()
    m = re.search(r"Bearer\s+([A-Za-z0-9_.\-=]+)", s)
    if m:
        t = m.group(1).strip()
        return "" if ("{" in t or "}" in t) else t
    return "" if ("\n" in s or "curl " in s or "{" in s) else s


def _limpiar_cf_account(raw: str) -> str:
    s = (raw or "").strip()
    m = re.search(r"/accounts/([a-f0-9]{32})", s) or re.search(r"\b([a-f0-9]{32})\b", s)
    return m.group(1) if m else ("" if ("\n" in s or " " in s) else s)


CF_ACCOUNT_ID = _limpiar_cf_account(os.environ.get("CF_ACCOUNT_ID", ""))
CF_API_TOKEN = _limpiar_cf_token(os.environ.get("CF_API_TOKEN", ""))

ia_comite: Any = _cargar_opcional("ia_comite")
if ia_comite is not None:
    try:
        MODELOS_GEMINI = ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=True)
        MODELOS_GEMINI_TTS = ia_comite.descubrir_modelos_gemini_tts()
    except Exception:
        MODELOS_GEMINI = ["gemini-3.8-flash", "gemini-2.5-flash", "gemini-3.5-flash-lite"]
        MODELOS_GEMINI_TTS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-2.5-flash-preview-tts"]
else:
    MODELOS_GEMINI = ["gemini-3.8-flash", "gemini-2.5-flash", "gemini-3.5-flash-lite"]
    MODELOS_GEMINI_TTS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-2.5-flash-preview-tts"]

PESTANA_REELS, PESTANA_ESTUDIOS, PESTANA_FEEDBACK_AUTO = "Cola_Reels", "Estudios_Epocas", "Feedback_IG_Auto"
_MAP_MODOS_DEPARTAMENTO: dict[str, str] = {
    "AUTO_DEPARTAMENTO": "auto",
    "DEPARTAMENTO_AUDIOVISUAL": "auto",
    "HISTORIA_ILUSTRADA": "HistoriaIlustrada",
    "HISTORIAILUSTRADA": "HistoriaIlustrada",
    "PROCESION_NOCTURNA": "ProcesionNocturna",
    "PROCESIONNOCTURNA": "ProcesionNocturna",
    "CRONICA_ATMOSFERICA": "CronicaAtmosferica",
    "CRONICAATMOSFERICA": "CronicaAtmosferica",
    "DIORAMA_PAPEL": "DioramaPapel",
    "DIORAMAPAPEL": "DioramaPapel",
    "LEYENDA_ANIMADA": "LeyendaAnimada",
    "LEYENDAANIMADA": "LeyendaAnimada",
    "CUADERNO_ACUARELA": "CuadernoAcuarela",
    "CUADERNOACUARELA": "CuadernoAcuarela",
    "SELLOS_GEOMETRICOS": "SellosGeometricos",
    "SELLOSGEOMETRICOS": "SellosGeometricos",
    "AZULEJO_MURCIANO": "AzulejoMurciano",
    "AZULEJOMURCIANO": "AzulejoMurciano",
    "LIBRO_POPUP": "LibroPopUp",
    "LIBROPOPUP": "LibroPopUp",
    "OLEO_Y_CINE_ARCHIVO": "OleoYCineArchivo",
    "OLEOYCINEARCHIVO": "OleoYCineArchivo",
    "DIORAMA_ESTRATEGICO": "DioramaEstrategico",
    "DIORAMAESTRATEGICO": "DioramaEstrategico",
}
VOZ_NARRACION_RESPALDO = "es-ES-AlvaroNeural"
MARCHAS_LIBRES = [
    ("marcha_metal_procesional.ogg", "https://commons.wikimedia.org/wiki/Special:FilePath/Kevin_MacLeod_-_Funeral_March_for_Brass.ogg", 0),
    ("marcha_banda_marine.ogg", "https://commons.wikimedia.org/wiki/Special:FilePath/Siegfrieds_funeral_march_and_finale.ogg", 185),
]
LEXICO_MURCIANO_REGLA = (
    "LÉXICO NAZARENO AUTÉNTICO DE MURCIA CAPITAL: 'estante'/'estantes' (nazareno que carga al hombro o vara de descanso), "
    "'cabo de andas', 'capuz', 'enaguas', 'sená', 'cíngulo', 'medias de repizco', 'esparteñas', 'mayordomo', 'burlas', 'trono'/'paso', 'tarima'."
)
GUIA_COFRADIAS_MURCIA = (
    "COFRADÍAS MURCIA: Caridad(Sta.Catalina), Fe(Capuchinos), Amparo(S.Nicolás), Esperanza(S.Pedro), Perdón(S.Antolín), "
    "Salud(S.Juan de Dios), Rescate(S.Juan Bautista), Coloraos/Sangre(Carmen), Refugio/Silencio(S.Lorenzo), "
    "Moraos/Jesús(Iglesia de Jesús/Salzillo), Misericordia(S.Esteban), Servitas/Sepulcro(S.Bartolomé), Yacente(S.Juan de Dios), Resucitado(Sta.Eulalia)."
)
COFRADIAS_COMPETIDORAS_MURCIA = (
    "moraos", "coloraos", "colorados", "santo sepulcro", "sepulcro", "rescate", "esperanza", "perdon", "perdón",
    "amparo", "silencio", "refugio", "yacente", "resucitado", "servitas", "caridad", "salud", "misericordia",
    "angustias", "gran poder", "cristo de la sangre", "preciosísima sangre",
)
TEMPLOS_COMPETIDORES_MURCIA = (
    "iglesia del carmen", "parroquia del carmen", "del carmen murcia", "iglesia de san nicolás", "iglesia de san nicolas",
    "iglesia de santa catalina", "iglesia de san esteban", "iglesia de san antolín", "iglesia de san antolin",
    "iglesia de san bartolomé", "iglesia de san bartolome", "iglesia de santa eulalia", "iglesia de san lorenzo",
    "iglesia de san pedro", "iglesia de san juan", "iglesia de jesús", "museo salzillo",
)
STOPWORDS_BUSQUEDA = ev.STOPWORDS_ES | {
    "cofradia", "cofradía", "hermandad", "cristo", "santisimo", "santísimo", "nuestro", "padre",
    "jesus", "jesús", "virgen", "maria", "maría", "diario", "periodico", "periódico", "hemeroteca",
    "portada", "fachada", "templo", "parroquia", "antigua", "antiguo", "ciudad", "procesion", "procesión",
    "obra", "talla", "escultor", "escultura", "sede", "nicolas", "nicolás", "bussy", "salzillo",
    "arturo", "serra", "hernandez", "hernández", "navarro",
}

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
sheets_svc: Any = build("sheets", "v4", credentials=creds, cache_discovery=False)


class _RechazoQADepartamentoError(RuntimeError):
    """Error fail-closed: el vídeo del Departamento se generó pero QA lo rechazó."""


def _sheets_exec(req: Any) -> Any:
    for intento in range(4):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 3:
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
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    return date(anio, mes, ((h + l - 7 * m + 114) % 31) + 1)


def contexto_liturgico_doc(fecha_doc: str) -> str:
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](18\d{2}|19\d{2}|20\d{2})", fecha_doc or "")
    if not m:
        return ""
    try:
        f_doc = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        res = calcular_domingo_resurreccion(f_doc.year)
        ramos = res - timedelta(days=7)
        est = (
            f"ES CUARESMA ({(ramos - f_doc).days} días antes de Ramos)."
            if f_doc < ramos
            else (f"DURANTE SEMANA SANTA {f_doc.year}." if f_doc <= res else f"POSTERIOR A SEMANA SANTA {f_doc.year}.")
        )
        return f"CALENDARIO {f_doc.year}: Ramos={ramos.strftime('%d/%m/%Y')}, Resurrección={res.strftime('%d/%m/%Y')}. {est}"
    except Exception:
        return ""


def _leer_feedback_ig_auto() -> str:
    try:
        resp = _sheets_exec(
            sheets_svc.spreadsheets().values().get(
                spreadsheetId=SHEET_ID, range=f"'{PESTANA_FEEDBACK_AUTO}'!A1:L2"
            )
        )
        rows = resp.get("values", []) if isinstance(resp, dict) else []
        if len(rows) < 2:
            return ""
        m = {str(k): str(rows[1][i]) if i < len(rows[1]) else "" for i, k in enumerate(rows[0])}
        partes = [f"{k}: {m[k]}" for k in ("Que_Potenciar", "Que_Evitar", "Preguntas_Audiencia") if m.get(k)]
        if m.get("Ganchos_Ganadores_JSON"):
            partes.append(f"Ganchos ganadores: {m['Ganchos_Ganadores_JSON'][:280]}")
        return ("\nAPRENDIZAJE IG:\n" + "\n".join(partes)) if partes else ""
    except Exception:
        return ""


def extraer_drive_id(valor: object) -> str:
    v = str(valor or "").strip()
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", v) or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", v)
    return m.group(1) if m else v


def asegurar_pestana_reels() -> None:
    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    sheets_raw = meta.get("sheets", []) if isinstance(meta, dict) else []
    existentes = {
        str(s["properties"]["title"])
        for s in sheets_raw
        if isinstance(s, dict) and isinstance(s.get("properties"), dict) and s["properties"].get("title")
    }
    if PESTANA_REELS not in existentes:
        _sheets_exec(sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": PESTANA_REELS}}}]}))
        _sheets_exec(sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_REELS}'!A1:R1", valueInputOption="USER_ENTERED",
            body={"values": [["ID_Reel", "Modo", "Cofradia", "Periodico", "Fecha_Doc", "Drive_Folder_Id", "Caption", "Guion_JSON", "File_IDs_JSON", "Original_File_Id", "Logo_File_Id", "Escudo_File_Id", "Estado", "Reel_File_Id", "Reel_Url", "Fecha_Actualizacion", "Instrucciones_Extra", "Locucion_Generada"]]},
        ))
    if PESTANA_ESTUDIOS not in existentes:
        _sheets_exec(sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": PESTANA_ESTUDIOS}}}]}))
        _sheets_exec(sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_ESTUDIOS}'!A1:L1", valueInputOption="USER_ENTERED",
            body={"values": [["Epoca_Id", "Nombre", "Imagen_Drive_Id", "Video_Manos_Drive_Id", "Ventana_JSON", "Trabajo_JSON", "Y_Corte_Wan", "Modo_Texto", "Fecha_Creacion", "Ver_Imagen", "Aprobado", "Ver_Video"]]},
        ))


def leer_estudio_epoca_sheet(epoca_id: str) -> tuple[int | None, dict[str, Any] | None]:
    try:
        resp = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_ESTUDIOS}'!A2:L"))
        rows = resp.get("values", []) if isinstance(resp, dict) else []
        for idx, r in enumerate(rows):
            if isinstance(r, list) and r and str(r[0] or "").strip() == epoca_id:
                return idx + 2, {
                    "epoca_id": str(r[0]).strip(), "nombre": r[1] if len(r) > 1 else "",
                    "imagen_id": str(r[2]).strip() if len(r) > 2 else "", "video_id": str(r[3]).strip() if len(r) > 3 else "",
                    "ventana_json": r[4] if len(r) > 4 else "", "trabajo_json": r[5] if len(r) > 5 else "",
                    "y_corte_wan": int(r[6]) if len(r) > 6 and str(r[6]).strip().isdigit() else 1140,
                    "modo_texto": str(r[7] if len(r) > 7 else "").strip(), "ver_url": r[9] if len(r) > 9 else "",
                    "aprobado": str(r[10] if len(r) > 10 else "").strip().upper(), "ver_video": r[11] if len(r) > 11 else "",
                }
    except Exception as e:
        print(f"   [reels_maker L291] {type(e).__name__}: {str(e)[:60]}")
    return None, None


def actualizar_fila_reel(
    fila: int, estado: str, reel_id: str = "", reel_url: str = "", locucion_txt: str = "", extra_json_upd: str = ""
) -> None:
    _sheets_exec(sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID, range=f"'{PESTANA_REELS}'!M{fila}:P{fila}", valueInputOption="USER_ENTERED",
        body={"values": [[redactar_secretos(estado), reel_id, reel_url, datetime.now().strftime("%Y-%m-%d %H:%M")]]},
    ))
    if extra_json_upd:
        try:
            _sheets_exec(sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"'{PESTANA_REELS}'!Q{fila}", valueInputOption="RAW",
                body={"values": [[extra_json_upd]]},
            ))
        except Exception as e:
            print(f"   [reels_maker L309] {type(e).__name__}: {str(e)[:60]}")
    if locucion_txt:
        try:
            _sheets_exec(sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"'{PESTANA_REELS}'!R{fila}", valueInputOption="USER_ENTERED",
                body={"values": [[locucion_txt]]},
            ))
        except Exception as e:
            print(f"   [reels_maker L317] {type(e).__name__}: {str(e)[:60]}")


def descargar_drive_por_id(file_id: str) -> bytes:
    fid = extraer_drive_id(file_id)
    if not fid:
        return b""
    s = cffi_requests.Session(impersonate="chrome")
    try:
        for url in (
            f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t",
            f"https://drive.google.com/uc?export=download&id={fid}",
            f"https://lh3.googleusercontent.com/d/{fid}=s2400",
        ):
            try:
                r = s.get(url, timeout=25)
                if r.status_code == 200 and len(r.content) > 300:
                    if "text/html" not in (r.headers.get("content-type") or "").lower():
                        return bytes(r.content)
                    m = re.search(r"confirm=([0-9A-Za-z_]+)", r.text)
                    if m:
                        r2 = s.get(f"https://drive.google.com/uc?export=download&confirm={m.group(1)}&id={fid}", timeout=25)
                        if r2.status_code == 200 and len(r2.content) > 300 and "text/html" not in (r2.headers.get("content-type") or "").lower():
                            return bytes(r2.content)
            except Exception as e:
                print(f"   [reels_maker L342] {type(e).__name__}: {str(e)[:60]}")
    finally:
        try:
            s.close()
        except Exception as e:
            print(f"   [reels_maker L347] {type(e).__name__}: {str(e)[:60]}")
    return b""


def bytes_a_imagen_pil(contenido: bytes) -> Image.Image:
    if not contenido:
        raise RuntimeError("Contenido vacío para imagen.")
    if contenido.startswith(b"%PDF"):
        return pdfium.PdfDocument(contenido)[0].render(scale=2.5).to_pil().convert("RGB")
    with Image.open(io.BytesIO(contenido)) as im:
        return im.convert("RGBA")


def _descargar_pil_seguro(file_id: str) -> Image.Image | None:
    if not file_id:
        return None
    try:
        b = descargar_drive_por_id(file_id)
        return bytes_a_imagen_pil(b) if b else None
    except Exception:
        return None


def subir_archivo_generico_a_drive(data_bytes: bytes, folder_id: str, filename: str, mime_type: str) -> dict[str, Any]:
    if not DRIVE_UPLOAD_URL:
        raise RuntimeError("Falta DRIVE_UPLOAD_URL en GitHub Secrets.")
    payload: dict[str, str] = {
        "folderId": folder_id or "HISTORIAS_IG", "fileName": filename,
        "mimeType": mime_type, "fileBase64": base64.b64encode(data_bytes).decode("utf-8"),
        **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {}),
    }
    r = requests.post(DRIVE_UPLOAD_URL, json=payload, allow_redirects=False, timeout=(15, 90))
    if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
        loc = str(r.headers["Location"])
        if url_publica_segura(loc, verificar_dns=True):
            for intento in range(3):
                time.sleep(1.2 + intento)
                recho = requests.get(loc, timeout=20)
                if recho.status_code == 200 and recho.text.strip().startswith("{"):
                    data = recho.json()
                    if isinstance(data, dict):
                        if data.get("error"):
                            raise RuntimeError("Error Apps Script: " + redactar_secretos(str(data["error"])))
                        return data
    elif r.status_code == 200 and r.text.strip().startswith("{"):
        data = r.json()
        if isinstance(data, dict):
            if data.get("error"):
                raise RuntimeError("Error Apps Script: " + redactar_secretos(str(data["error"])))
            return data
    time.sleep(2.0)
    rf = requests.get(
        DRIVE_UPLOAD_URL,
        params={"buscarArchivo": filename, "folderId": folder_id or "", **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {})},
        timeout=20,
    )
    if rf.status_code == 200 and rf.text.strip().startswith("{"):
        df = rf.json()
        if isinstance(df, dict) and df.get("id"):
            return df
    raise RuntimeError(f"Error subiendo archivo a Drive (HTTP {r.status_code}): {redactar_secretos(r.text[:250])}")


def subir_video_a_drive(mp4_bytes: bytes, folder_id: str, filename: str) -> dict[str, Any]:
    if len(mp4_bytes) > 14_000_000:
        p_in: str | None = None
        p_out: str | None = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf_in:
                tf_in.write(mp4_bytes)
                p_in = tf_in.name
            p_out = p_in + ".small.mp4"
            subprocess.run(
                [
                    _bin("ffmpeg"), "-y", "-i", p_in,
                    "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level", "4.0",
                    "-pix_fmt", "yuv420p", "-crf", "21", "-maxrate", "3500k", "-bufsize", "7000k",
                    "-c:a", "copy", "-movflags", "+faststart", p_out,
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90,
            )
            with open(p_out, "rb") as fs:
                mp4_bytes = fs.read()
        finally:
            for pp in (p_in, p_out):
                if pp and os.path.exists(pp):
                    os.remove(pp)
    return subir_archivo_generico_a_drive(mp4_bytes, folder_id, filename, "video/mp4")


def obtener_audio_marcha(tmp_dir: str) -> tuple[str, int]:
    if os.path.isdir("musica"):
        locales = sorted(
            os.path.join("musica", f)
            for f in os.listdir("musica")
            if f.lower().endswith((".mp3", ".ogg", ".wav", ".m4a"))
        )
        if locales:
            return random.choice(locales), 0
    candidatas = list(MARCHAS_LIBRES)
    random.shuffle(candidatas)
    for nombre, url, start_sec in candidatas:
        dest = os.path.join(tmp_dir, nombre)
        for metodo in ("requests", "curl_cffi"):
            try:
                r = (
                    requests.get(url, headers=ev.WIKIMEDIA_HEADERS, timeout=30, allow_redirects=True)
                    if metodo == "requests"
                    else cffi_requests.get(url, headers=ev.WIKIMEDIA_HEADERS, impersonate="chrome", timeout=30)
                )
                ctype = (r.headers.get("content-type") or "").lower()
                if (
                    r.status_code == 200
                    and 50_000 < len(r.content) <= 25_000_000
                    and "text/html" not in ctype
                    and not r.content.lstrip()[:20].lower().startswith((b"<!doctype", b"<html"))
                ):
                    with open(dest, "wb") as f:
                        f.write(r.content)
                    return dest, start_sec
            except Exception as e:
                print(f"   [reels_maker L468] {type(e).__name__}: {str(e)[:60]}")
    return "", 0


def _llamar_ia_guion(prompt: str, temp: float = 0.05) -> str:
    if ia_comite is not None:
        p_json = prompt + '\n\nDEVUELVE EXCLUSIVAMENTE JSON válido: {"texto": "..."}'
        d = ia_comite.analizar_texto_multimotor(
            p_json, max_seg=55, max_tokens=1100, tarea="general",
            nivel_razonamiento="LOW", claves_requeridas=("texto",),
        )
        if isinstance(d, dict) and len(str(d.get("texto") or "").strip()) > 25:
            return str(d["texto"]).strip()
    for url, raw_keys, mods in (
        ("https://api.groq.com/openai/v1/chat/completions", GROQ_API_KEY, ("openai/gpt-oss-120b", "qwen/qwen3.8-27b")),
        ("https://api.z.ai/api/paas/v4/chat/completions", ZAI_API_KEY, ("glm-4.7-flash", "glm-4.5-flash")),
        ("https://openrouter.ai/api/v1/chat/completions", OPENROUTER_API_KEY, ("openrouter/free",)),
    ):
        for tok in [k.strip() for k in raw_keys.split(",") if len(k.strip()) > 8]:
            for mod in mods:
                try:
                    r = requests.post(
                        url,
                        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                        json={"model": mod, "messages": [{"role": "user", "content": prompt}], "temperature": temp, "max_tokens": 1100},
                        timeout=24,
                    )
                    if r.status_code == 200:
                        j = r.json()
                        if isinstance(j, dict):
                            choices = j.get("choices") or []
                            msg = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
                            txt = str((msg.get("content") if isinstance(msg, dict) else "") or "").strip()
                            if len(txt) > 25:
                                return re.sub(r"<think>[\s\S]*?</think>", "", txt).strip()
                except Exception as e:
                    print(f"   [reels_maker L504] {type(e).__name__}: {str(e)[:60]}")
    return ""


def _verificar_datos_correccion_ia(cofradia: str, correcciones: str) -> str:
    if not correcciones or not any(w in correcciones.lower() for w in ("busca", "dataci", "fecha", "año", "escultor", "equivocad", "correcta", "correcto", "quien hizo", "autor")):
        return ""
    pf = f"Historiador Semana Santa Murcia.\nCofradía: {cofradia}\n{GUIA_COFRADIAS_MURCIA}\nPetición: '{correcciones}'\nMáx 60 palabras verificadas."
    for k in GEMINI_KEYS:
        for mod in (ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=True)[:2] if ia_comite is not None else MODELOS_GEMINI[:2]):
            try:
                cfg_kw: dict[str, Any] = {"tools": [types.Tool(google_search=types.GoogleSearch())]}
                if "lite" not in mod.lower() and hasattr(types, "ThinkingConfig"):
                    cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                resp = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=20_000)).models.generate_content(
                    model=mod, contents=pf, config=types.GenerateContentConfig(**cfg_kw)
                )
                if resp.text and len(resp.text.strip()) > 15:
                    return resp.text.strip()
            except Exception as e:
                print(f"   [reels_maker L524] {type(e).__name__}: {str(e)[:60]}")
    return _llamar_ia_guion(pf, temp=0.0)


def _recortar_locucion_por_oraciones(texto: str, max_palabras: int) -> str:
    palabras = texto.split()
    if len(palabras) <= max_palabras:
        return texto
    sub = " ".join(palabras[:max_palabras])
    corte = max(sub.rfind(". "), sub.rfind("! "), sub.rfind("? "))
    out = sub[:corte + 1].strip() if corte > int(len(sub) * 0.55) else (sub.rstrip(",;: ") + ".")
    return out if "archivo" in out.lower() else (out + " Comenta ARCHIVO para recibir el documento original.")


def _titulo_natural_para_tts(titulo: str, fallback: str) -> str:
    t = re.sub(r"\s+", " ", (titulo or "")).strip() or re.sub(r"\s+", " ", (fallback or "Documento histórico de Murcia")).strip()
    if t.isupper():
        t = t[0].upper() + t[1:].lower()
    return t if t.endswith((".", "!", "?")) else (t + ".")


def validar_lexico_nazareno_murciano(texto: str) -> str:
    if not texto:
        return texto
    normalizado = normalizar_lexico_murciano(texto)
    if anti_slop_es is not None:
        return str(anti_slop_es.limpiar_tics_seguros_es(normalizado, depurar_murcia=True))
    return normalizado


def generar_guion_locucion(
    cofradia: str, periodico: str, fecha_doc: str, laminas: list[Any], caption: str,
    palabras_objetivo: str = "55 y 68 palabras exactas", max_palabras_tope: int = 74,
    foco: str = "", correcciones: str = "", datos_verificados: str = "",
) -> str:
    resumen_laminas = [
        f"Lámina {i}: {str(l.get('titulo', '')).strip()}. {str(l.get('cuerpo', '')).strip()}"
        for i, l in enumerate(laminas, 1)
        if isinstance(l, dict) and (l.get("titulo") or l.get("cuerpo"))
    ]
    base_ed = ("\n".join(resumen_laminas)[:4200] + ("\n\nCAPTION:\n" + (caption or "").strip()[:1400])).strip()
    tema_eff = foco or cofradia
    bloque_corr = f"\n=== CORRECCIONES ===\n{correcciones}\n{datos_verificados}\n" if (correcciones or datos_verificados) else ""
    prompt = f"""Narrador documental de 'Las Correlativas Murcianas'. Redacta un guion fiel, natural y humano para Reel sobre '{tema_eff}' ({periodico}, {fecha_doc}) de entre {palabras_objetivo}.
{contexto_liturgico_doc(fecha_doc)}{bloque_corr}{_leer_feedback_ig_auto()}
{LEXICO_MURCIANO_REGLA}
1) Gancho concreto e intrigante en los primeros 2 segundos. 2) Céntrate en '{tema_eff}', CERO invención. 3) Sin muletillas IA. 4) Termina invitando a comentar ARCHIVO. SOLO texto hablado.
TEXTO BASE:\n{base_ed}"""
    guion = _llamar_ia_guion(prompt, temp=0.08)
    if guion:
        limpio = re.sub(r"\s+", " ", re.sub(r"[*_#\[\]@]", "", guion)).strip()
        if anti_slop_es is not None:
            limpio, info_h = anti_slop_es.humanizar_con_ia(limpio, lambda p: _llamar_ia_guion(p, temp=0.15), contexto="reel", umbral=82)
            if isinstance(info_h, dict) and info_h.get("aplicado"):
                print(f"   ✍️ [anti_slop_es] Guion humanizado ({info_h.get('score_antes')} -> {info_h.get('score_despues')})")
        return _recortar_locucion_por_oraciones(validar_lexico_nazareno_murciano(limpio), max_palabras_tope)
    texto_fb = " ".join(
        f"{str(l.get('titulo', '')).strip()}. {str(l.get('cuerpo', '')).strip()}"
        for l in laminas[:3] if isinstance(l, dict)
    )
    return _recortar_locucion_por_oraciones(validar_lexico_nazareno_murciano(re.sub(r"\s+", " ", texto_fb).strip()), min(62, max_palabras_tope))


def _formato_tiempo_srt(s: float) -> str:
    ms = max(0, int(round(s * 1000)))
    return f"{ms // 3600000:02d}:{(ms % 3600000) // 60000:02d}:{(ms % 60000) // 1000:02d},{ms % 1000:03d}"


def _formato_tiempo_ass(s: float) -> str:
    cs = max(0, int(round(s * 100)))
    return f"{cs // 360000}:{(cs % 360000) // 6000:02d}:{(cs % 6000) // 100:02d}.{cs % 100:02d}"


def obtener_duracion_audio(path_audio: str) -> float:
    ffprobe_bin = _bin("ffprobe")
    out = subprocess.check_output(
        [ffprobe_bin, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path_audio],
        timeout=20,
    )
    return float(out.decode().strip())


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
    subprocess.run(
        [_bin("ffmpeg"), "-y", "-i", path_wav, "-ar", "48000", "-ac", "2", "-b:a", "128k", path_mp3],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45,
    )
    return path_wav


def _sintetizar_gemini_tts(texto: str, path_mp3: str) -> tuple[bool, str]:
    """Envía solo el texto limpio (sin speech_metadata que provocaba HTTP 400)."""
    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options={"api_version": "v1beta", "timeout": 60_000})
        for mod in MODELOS_GEMINI_TTS:
            try:
                try:
                    sc = types.SpeechConfig(
                        voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Orus")),
                        language_code="es-ES",
                    )
                except Exception:
                    sc = types.SpeechConfig(
                        voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Orus")),
                    )
                resp = client.models.generate_content(
                    model=mod,
                    contents=[{"role": "user", "parts": [{"text": texto}]}],
                    config=types.GenerateContentConfig(response_modalities=["AUDIO"], speech_config=sc),
                )
                for cand in (getattr(resp, "candidates", None) or []):
                    for part in (getattr(getattr(cand, "content", None), "parts", None) or []):
                        inl = getattr(part, "inline_data", None)
                        raw_d = getattr(inl, "data", None) if inl is not None else None
                        if raw_d:
                            ab = bytes(raw_d) if isinstance(raw_d, (bytes, bytearray)) else base64.b64decode(str(raw_d))
                            if len(ab) > 1000:
                                return True, _guardar_bytes_audio_a_mp3(ab, path_mp3)
            except Exception as e:
                msg_err = str(e)
                if any(k in msg_err for k in ("INVALID_ARGUMENT", "speechConfig", "Unknown name")):
                    print("   [Gemini TTS] Error de configuración: se aborta el bucle de modelos/claves.")
                    return False, ""
                if "429" in msg_err or "RESOURCE_EXHAUSTED" in msg_err:
                    break
    return False, ""


def _sintetizar_piper_offline(texto: str, path_mp3: str) -> bool:
    piper_bin, modelo_p = shutil.which("piper"), os.environ.get("PIPER_MODEL_PATH", "").strip()
    if not piper_bin or not modelo_p or not os.path.exists(modelo_p):
        return False
    wav_p = path_mp3 + ".piper.wav"
    try:
        subprocess.run([piper_bin, "--model", modelo_p, "--output_file", wav_p], input=texto.encode("utf-8"), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45)
        subprocess.run([_bin("ffmpeg"), "-y", "-i", wav_p, "-ar", "48000", "-ac", "2", "-b:a", "128k", path_mp3], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45)
        return os.path.exists(path_mp3) and os.path.getsize(path_mp3) > 2000
    except Exception:
        return False
    finally:
        if os.path.exists(wav_p):
            try:
                os.remove(wav_p)
            except Exception as e:
                print(f"   [reels_maker L687] {type(e).__name__}: {str(e)[:60]}")


def _extraer_timestamps_whisper(path_audio: str, texto_guia: str) -> list[tuple[float, float, str]]:
    if WhisperModel is None or not os.path.exists(path_audio):
        return []
    for m_name in ("small", "base"):
        try:
            segs, _ = WhisperModel(m_name, device="cpu", compute_type="int8").transcribe(
                path_audio, language="es", word_timestamps=True, vad_filter=True,
                condition_on_previous_text=False, initial_prompt=texto_guia[:350],
            )
            evs = [
                (float(w.start), max(float(w.start) + 0.06, min(float(w.end), float(w.start) + max(0.30, len((w.word or "").strip()) * 0.12))), (w.word or "").strip())
                for seg in segs for w in (getattr(seg, "words", None) or []) if (w.word or "").strip()
            ]
            if len(evs) >= 4:
                return evs
        except Exception as e:
            print(f"   [reels_maker L706] {type(e).__name__}: {str(e)[:60]}")
    return []


def _alinear_guion_con_timestamps(
    texto: str, eventos_raw: list[tuple[float, float, str]], duracion: float
) -> list[tuple[float, float, str]]:
    orig_words = [w for w in texto.split() if w.strip()]
    n = len(orig_words)
    if n == 0:
        return []

    def _nw(w: str) -> str:
        return re.sub(r"[^\wáéíóúüñ]", "", w.lower())

    pesos = [max(2.0, float(len(_nw(w)) or 2) + (1.4 if w.endswith((".", "!", "?")) else (0.7 if w.endswith((",", ";", ":")) else 0.0))) for w in orig_words]
    anchors: dict[int, tuple[float, float]] = {}
    if len(eventos_raw) >= max(5, int(n * 0.40)):
        for tag, i1, i2, j1, _ in difflib.SequenceMatcher(None, [_nw(w) for w in orig_words], [_nw(e[2]) for e in eventos_raw], autojunk=False).get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    anchors[i1 + k] = (eventos_raw[j1 + k][0], eventos_raw[j1 + k][1])

    wt: list[tuple[float, float]] = [(0.0, 0.1)] * n
    if len(anchors) >= max(4, int(n * 0.30)):
        idx_s = sorted(anchors.keys())
        ext = dict(anchors)
        ext.setdefault(0, (max(0.0, anchors[idx_s[0]][0] - 0.15 * idx_s[0]), anchors[idx_s[0]][0] + 0.1))
        ext.setdefault(n - 1, (max(anchors[idx_s[-1]][1], duracion - 0.3), duracion))
        keys = sorted(ext.keys())
        for ki in range(len(keys) - 1):
            a, b = keys[ki], keys[ki + 1]
            span, tot_w, ct = max(0.05 * (b - a), ext[b][0] - ext[a][0]), (sum(pesos[a:b]) or 1.0), ext[a][0]
            for iw in range(a, b):
                dw = span * (pesos[iw] / tot_w)
                wt[iw] = (ct, ct + dw)
                ct += dw
        wt[n - 1] = (wt[n - 2][1] if n > 1 else 0.0, duracion)
    else:
        span, tot_w, ct = max(1.0, duracion - 0.1), (sum(pesos) or 1.0), 0.04
        for iw in range(n):
            dw = span * (pesos[iw] / tot_w)
            wt[iw] = (ct, ct + dw)
            ct += dw

    bloques: list[tuple[float, float, str]] = []
    gw: list[str] = []
    gt: list[tuple[float, float]] = []
    for w, (ws, we) in zip(orig_words, wt, strict=True):
        gw.append(w)
        gt.append((ws, we))
        if len(gw) >= 5 or len(" ".join(gw)) >= 34 or (w.endswith((".", ",", ";", ":", "!", "?")) and len(gw) >= 2):
            ini_b = gt[0][0] + 0.04
            fin_b = max(ini_b + 0.25, gt[-1][1] + 0.04)
            bloques.append((ini_b, fin_b, " ".join(gw)))
            gw, gt = [], []
    if gw:
        ini_b = gt[0][0] + 0.04
        fin_b = max(ini_b + 0.25, gt[-1][1] + 0.04, duracion + 0.04)
        bloques.append((ini_b, fin_b, " ".join(gw)))
    return bloques


async def _sintetizar_edge_tts(texto: str, path_mp3: str) -> list[tuple[float, float, str]]:
    comm = edge_tts.Communicate(texto, VOZ_NARRACION_RESPALDO, rate="-1%", pitch="-4Hz", boundary="WordBoundary")
    evs: list[tuple[float, float, str]] = []
    with open(path_mp3, "wb") as f_out:
        async for ch_k in comm.stream():
            if ch_k.get("type") == "audio":
                f_out.write(ch_k["data"])
            elif ch_k.get("type") in ("WordBoundary", "SentenceBoundary"):
                off = float(ch_k.get("offset", 0) or 0) / 10_000_000.0
                dur = float(ch_k.get("duration", 0) or 0) / 10_000_000.0
                txt = str(ch_k.get("text") or "").strip()
                if txt:
                    evs.append((off, off + max(dur, 0.15), txt))
    return evs


def _ejecutar_con_timeout(fn: Any, timeout_s: int, *args: Any) -> Any:
    ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    try:
        return ex.submit(fn, *args).result(timeout=timeout_s)
    finally:
        ex.shutdown(wait=False)


def generar_audio_solo(texto: str, path_mp3: str) -> float:
    ok_g, pw = False, ""
    try:
        ok_g, pw = _ejecutar_con_timeout(_sintetizar_gemini_tts, 90, texto, path_mp3)
    except Exception as e:
        print(f"   [reels_maker L798] {type(e).__name__}: {str(e)[:60]}")
    if ok_g and pw and os.path.exists(pw):
        try:
            os.remove(pw)
        except Exception as e:
            print(f"   [reels_maker L803] {type(e).__name__}: {str(e)[:60]}")
    elif not ok_g:
        try:
            asyncio.run(_sintetizar_edge_tts(texto, path_mp3))
        except Exception:
            _sintetizar_piper_offline(texto, path_mp3)
    return obtener_duracion_audio(path_mp3)


def generar_audio_y_srt(texto: str, path_mp3: str, path_srt: str, path_ass: str = "") -> float:
    ok_g, pw = False, ""
    eventos: list[tuple[float, float, str]] = []
    try:
        ok_g, pw = _ejecutar_con_timeout(_sintetizar_gemini_tts, 90, texto, path_mp3)
    except Exception as e:
        print(f"   [reels_maker L818] {type(e).__name__}: {str(e)[:60]}")
    if ok_g:
        try:
            eventos = _ejecutar_con_timeout(_extraer_timestamps_whisper, 90, pw or path_mp3, texto)
        except Exception:
            eventos = []
        if pw and os.path.exists(pw):
            try:
                os.remove(pw)
            except Exception as e:
                print(f"   [reels_maker L828] {type(e).__name__}: {str(e)[:60]}")
    else:
        try:
            eventos = asyncio.run(_sintetizar_edge_tts(texto, path_mp3))
        except Exception:
            if _sintetizar_piper_offline(texto, path_mp3):
                eventos = _extraer_timestamps_whisper(path_mp3, texto)
    dur = obtener_duracion_audio(path_mp3)
    bloques = _alinear_guion_con_timestamps(texto, eventos, max(0.2, dur))
    texto_srt = " ".join(b[2] for b in bloques)
    if re.sub(r"\s+", " ", texto_srt).strip().lower() != re.sub(r"\s+", " ", texto).strip().lower():
        print("   [Subtítulos] El texto alineado no coincide con el guion; se regeneran desde el guion.")
        bloques = _alinear_guion_con_timestamps(texto, [], max(0.2, dur))
    with open(path_srt, "w", encoding="utf-8") as fs:
        for i, (ini, fin, txt) in enumerate(bloques, 1):
            fs.write(f"{i}\n{_formato_tiempo_srt(ini)} --> {_formato_tiempo_srt(fin)}\n{txt}\n\n")
    if path_ass:
        hdr = "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,Liberation Serif,42,&H00F5F0E6,&H000000FF,&H00140E0C,&HBB140E0C,1,0,0,0,100,100,0,0,4,14,0,2,70,130,480,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        with open(path_ass, "w", encoding="utf-8") as fa:
            fa.write(hdr)
            for ini, fin, txt in bloques:
                fa.write(f"Dialogue: 0,{_formato_tiempo_ass(ini)},{_formato_tiempo_ass(fin)},Default,,0,0,0,,{txt.replace('{', '(').replace('}', ')')}\n")
    return dur


def _leer_bloques_srt(path_srt: str) -> list[dict[str, Any]]:
    if not os.path.exists(path_srt):
        return []
    bloques: list[dict[str, Any]] = []
    with open(path_srt, "r", encoding="utf-8") as f_srt:
        for blk in re.split(r"\n\s*\n", f_srt.read().strip()):
            ls = [l.strip() for l in blk.splitlines() if l.strip()]
            if len(ls) < 3:
                continue
            m = re.match(r"(\d+):(\d+):(\d+),(\d+)\s*-->\s*(\d+):(\d+):(\d+),(\d+)", ls[1])
            if m:
                h1, m1, s1, ms1, h2, m2, s2, ms2 = [int(x) for x in m.groups()]
                bloques.append({"start": round(h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0, 3), "end": round(h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0, 3), "text": " ".join(ls[2:])})
    return bloques


def _construir_filtro_audio_mezcla(idx_voz: int, idx_marcha: int | None, dur_total: float, idx_campana: int | None = None) -> str:
    voz_base = (
        f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"loudnorm=I=-14:TP=-1.5:LRA=7,adelay=40|40,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS"
    )
    if idx_marcha is None:
        return f"{voz_base}[voz];[voz]alimiter=limit=0.89:attack=5:release=50:level=0[aout]"
    mar_chain = (
        f"[{idx_marcha}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,"
        f"afade=t=in:st=0:d=0.6,afade=t=out:st={max(0.5, dur_total - 1.8):.2f}:d=1.8,volume=0.20[mar_pre];"
        "[mar_pre][voz_sc]sidechaincompress=threshold=0.035:ratio=3.5:attack=25:release=380[mar]"
    )
    if idx_campana is not None:
        return f"{voz_base},asplit=2[voz][voz_sc];{mar_chain};[{idx_campana}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=0.14[cam];[voz][mar][cam]amix=inputs=3:duration=longest:dropout_transition=0:normalize=0,alimiter=limit=0.89:attack=5:release=50:level=0[aout]"
    return f"{voz_base},asplit=2[voz][voz_sc];{mar_chain};[voz][mar]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0,alimiter=limit=0.89:attack=5:release=50:level=0[aout]"


def _pegar_imagen_proporcional(canvas: Image.Image, img: Image.Image | None, bx: int, by: int, bw: int, bh: int) -> None:
    if img is None:
        return
    src = img.convert("RGBA") if img.mode != "RGBA" else img
    r = src.width / max(1, src.height)
    w, h = (bw, int(bw / r)) if int(bw / r) <= bh else (int(bh * r), bh)
    rsz = src.resize((max(1, w), max(1, h)), Image.Resampling.LANCZOS)
    canvas.paste(rsz, (bx + (bw - w) // 2, by + (bh - h) // 2), rsz)


def _dibujar_cabecera_vertical(draw: ImageDraw.ImageDraw, cofradia: str, periodico: str, fecha_doc: str) -> None:
    draw.text((76, 248), "LAS CORRELATIVAS MURCIANAS  •  REEL DE ARCHIVO", fill="#5A4A42", font=ev.cargar_fuente(ev.FONT_SERIF_BOLD, 21))
    draw.line([(76, 278), (835, 278)], fill="#8C7369", width=2)
    draw.text((76, 290), (cofradia or "SEMANA SANTA DE MURCIA").upper()[:36], fill="#6A1B1A", font=ev.cargar_fuente(ev.FONT_SERIF_BOLD, 30))
    sub = f"{periodico} ({fecha_doc})".strip(" ()")
    if sub:
        draw.text((76, 326), sub[:52], fill="#3B322E", font=ev.cargar_fuente(ev.FONT_SERIF_ITALIC, 22))


def construir_clip_mixto_1x1(tmp_dir: str, lam_img: Image.Image, es_portada: bool, audio_path: str, audio_start: int, out_mp4: str, path_voz_mp3: str = "", dur_voz: float = 0.0) -> None:
    dur = max(5.0 if es_portada else 6.5, dur_voz + 1.4) if (path_voz_mp3 and dur_voz > 0) else (5.0 if es_portada else 6.5)
    frames = int(math.ceil(dur * 30))
    png_path = os.path.join(tmp_dir, f"mix_src_{'1' if es_portada else 'fin'}.png")
    lam_img.convert("RGB").resize((1080, 1080), Image.Resampling.LANCZOS).save(png_path, quality=95)
    zp = f"z='1.0+0.16*(on/{frames})':x='(iw-iw/zoom)*0.45':y='(ih-ih/zoom)*0.22'" if es_portada else f"z='1.0+0.24*(on/{frames})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.48'"
    vf = f"scale=2160:2160,zoompan={zp}:d={frames}:s=1080x1080:fps=30,format=yuv420p"
    ffmpeg_bin = _bin("ffmpeg")
    if path_voz_mp3 and os.path.exists(path_voz_mp3):
        inputs = ["-loop", "1", "-i", png_path, "-i", path_voz_mp3] + (["-ss", str(audio_start), "-i", audio_path] if audio_path else [])
        af = _construir_filtro_audio_mezcla(1, 2 if audio_path else None, dur)
        subprocess.run([ffmpeg_bin, "-y", *inputs, "-filter_complex", f"[0:v]{vf}[vout];{af}", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur:.2f}", "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out_mp4], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    else:
        inputs = ["-loop", "1", "-i", png_path] + (["-ss", str(audio_start), "-i", audio_path] if audio_path else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"])
        subprocess.run([ffmpeg_bin, "-y", *inputs, "-vf", vf, "-t", f"{dur:.2f}", "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out_mp4], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)


def construir_reel_carrusel(tmp_dir: str, lamina_imgs: list[Image.Image], logo_img: Image.Image | None, escudo_img: Image.Image | None, cofradia: str, periodico: str, fecha_doc: str, path_mp3: str, path_srt: str, dur_audio: float, audio_marcha: str, marcha_start: int, out_mp4: str) -> None:
    n, dur_total, trans_dur = len(lamina_imgs), min(88.0, max(dur_audio + 2.2, 16.0)), (0.40 if len(lamina_imgs) > 1 else 0.0)
    frames_clip = max(66, int(math.ceil((dur_total + (n - 1) * trans_dur) * 30.0 / n)) + 2)
    dur_clip, clips = frames_clip / 30.0, []
    ffmpeg_bin = _bin("ffmpeg")
    for idx, lam in enumerate(lamina_imgs):
        overlay = Image.new("RGBA", (1080, 1920), "#F4EFE6")
        draw = ImageDraw.Draw(overlay)
        draw.rectangle([(40, 40), (1040, 1880)], outline="#6E2625", width=4)
        _dibujar_cabecera_vertical(draw, cofradia, periodico, fecha_doc)
        _pegar_imagen_proporcional(overlay, logo_img, 868, 240, 108, 108)
        _pegar_imagen_proporcional(overlay, escudo_img, 82, 1296, 68, 68)
        draw.rectangle([(66, 368), (1014, 1272)], fill=(0, 0, 0, 0), outline="#6E2625", width=4)
        draw.rectangle([(165, 1322), (970, 1334)], fill="#DED4C3")
        draw.rectangle([(165, 1322), (165 + int(805 * ((idx + 1) / n)), 1334)], fill="#6E2625")
        draw.text((540, 1362), f"LÁMINA {idx + 1} DE {n}  •  @lascorrelativasmurcianas", fill="#5A4A42", font=ev.cargar_fuente(ev.FONT_SERIF_BOLD, 19), anchor="mm")
        ov_p, sl_p = os.path.join(tmp_dir, f"ov_{idx:02d}.png"), os.path.join(tmp_dir, f"lam_{idx:02d}.png")
        overlay.save(ov_p)
        lam.convert("RGB").save(sl_p, quality=95)
        zp = f"z='1.0+0.18*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.22'" if idx == 0 else f"z='1.13':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*(0.14+0.68*(on/{frames_clip}))'"
        clip_p = os.path.join(tmp_dir, f"clip_{idx:02d}.mp4")
        vf = f"[0:v]scale=1896:1808,zoompan={zp}:d={frames_clip}:s=948x904:fps=30,vignette=PI/7[slide];color=c=#F4EFE6:s=1080x1920:d={dur_clip:.3f}:r=30[base];[base][slide]overlay=66:368[ws];[ws][1:v]overlay=0:0,format=yuv420p[v]"
        subprocess.run([ffmpeg_bin, "-y", "-loop", "1", "-i", sl_p, "-i", ov_p, "-filter_complex", vf, "-map", "[v]", "-t", f"{dur_clip:.3f}", "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", clip_p], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
        clips.append(clip_p)

    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F5F0E6,BackColour=&HAA1D1D1D,BorderStyle=4,Outline=0,Shadow=0,MarginV=480,Alignment=2"
    inputs = [x for c in clips for x in ("-i", c)] + ["-i", path_mp3] + (["-ss", str(marcha_start), "-i", audio_marcha] if audio_marcha else [])
    if len(clips) == 1:
        filter_v = f"[0:v]subtitles='{srt_esc}':force_style='{estilo}'[vout]"
    else:
        partes, prev = [f"[{i}:v]settb=AVTB[s{i}]" for i in range(len(clips))], "s0"
        for k in range(len(clips) - 1):
            partes.append(f"[{prev}][s{k + 1}]xfade=transition=dissolve:duration={trans_dur:.2f}:offset={max(0.2, (k + 1) * (dur_clip - trans_dur)):.3f}[xf{k}]")
            prev = f"xf{k}"
        partes.append(f"[{prev}]subtitles='{srt_esc}':force_style='{estilo}'[vout]")
        filter_v = ";".join(partes)
    af = _construir_filtro_audio_mezcla(len(clips), len(clips) + 1 if audio_marcha else None, dur_total)
    subprocess.run(
        [ffmpeg_bin, "-y", *inputs, "-filter_complex", f"{filter_v};{af}", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-maxrate", "2800k", "-bufsize", "5600k", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_mp4],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=240,
    )


def construir_reel_periodico(tmp_dir: str, orig_img: Image.Image, logo_img: Image.Image | None, escudo_img: Image.Image | None, cofradia: str, periodico: str, fecha_doc: str, path_mp3: str, path_srt: str, dur_audio: float, audio_marcha: str, marcha_start: int, out_mp4: str) -> None:
    dur_total = min(88.0, max(dur_audio + 2.2, 16.0))
    total_frames = int(math.ceil(dur_total * 30)) + 2
    overlay = Image.new("RGBA", (1080, 1920), "#F4EFE6")
    draw = ImageDraw.Draw(overlay)
    draw.rectangle([(42, 42), (1038, 1878)], outline="#6E2625", width=4)
    _dibujar_cabecera_vertical(draw, cofradia, periodico, fecha_doc)
    _pegar_imagen_proporcional(overlay, logo_img, 868, 240, 108, 108)
    _pegar_imagen_proporcional(overlay, escudo_img, 82, 1296, 68, 68)
    draw.rectangle([(66, 368), (1014, 1272)], fill=(0, 0, 0, 0), outline="#6E2625", width=4)
    draw.text((540, 1340), "DOCUMENTO HISTÓRICO ORIGINAL  •  @lascorrelativasmurcianas", fill="#5A4A42", font=ev.cargar_fuente(ev.FONT_SERIF_BOLD, 19), anchor="mm")
    ov_p, orig_p = os.path.join(tmp_dir, "overlay.png"), os.path.join(tmp_dir, "periodico_hd.png")
    overlay.save(ov_p)
    paper_bg, orig_rgb = Image.new("RGB", (1896, 1808), "#EAE4D8"), orig_img.convert("RGB")
    pw = min(1840, int(1760 * (orig_rgb.width / max(1, orig_rgb.height))))
    ph = int(pw / max(0.1, orig_rgb.width / max(1, orig_rgb.height)))
    paper_bg.paste(orig_rgb.resize((pw, ph), Image.Resampling.LANCZOS), ((1896 - pw) // 2, (1808 - ph) // 2))
    paper_bg.save(orig_p, quality=95)
    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F5F0E6,BackColour=&HAA1D1D1D,BorderStyle=4,Outline=0,Shadow=0,MarginV=480,Alignment=2"
    vf = f"[0:v]scale=2844:2712,zoompan=z='1.0+0.60*(on/{total_frames})':x='(iw-iw/zoom)*(0.5+0.12*sin(on/90))':y='(ih-ih/zoom)*(0.12+0.65*(on/{total_frames}))':d={total_frames}:s=948x904:fps=30[paper];color=c=#F4EFE6:s=1080x1920:d={dur_total + 0.2:.2f}:r=30[base];[base][paper]overlay=66:368[wp];[wp][1:v]overlay=0:0,subtitles='{srt_esc}':force_style='{estilo}'[vout]"
    inputs = ["-loop", "1", "-i", orig_p, "-i", ov_p, "-i", path_mp3] + (["-ss", str(marcha_start), "-i", audio_marcha] if audio_marcha else [])
    af = _construir_filtro_audio_mezcla(2, 3 if audio_marcha else None, dur_total)
    ffmpeg_bin = _bin("ffmpeg")
    subprocess.run(
        [ffmpeg_bin, "-y", *inputs, "-filter_complex", f"{vf};{af}", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", "30", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-maxrate", "2800k", "-bufsize", "5600k", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_mp4],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=240,
    )


def _contiene_lugar_foraneo(texto: str, ctx: str = "") -> bool:
    t, c = (texto or "").lower(), (ctx or "").lower()
    return any(re.search(rf"\b{re.escape(l)}\b", t) and l not in c for l in ev.LUGARES_FORANEOS_PROHIBIDOS + ("cartagena", "lorca"))


def _contiene_otra_cofradia(texto: str, ctx: str = "") -> bool:
    t, c = (texto or "").lower(), (ctx or "").lower()
    return any(re.search(rf"\b{re.escape(cf)}\b", t) and not re.search(rf"\b{re.escape(cf)}\b", c) for cf in COFRADIAS_COMPETIDORAS_MURCIA) or any(tmp in t and tmp not in c for tmp in TEMPLOS_COMPETIDORES_MURCIA)


def _palabras_clave_distintivas(texto: str) -> list[str]:
    return [t for t in re.findall(r"[a-záéíóúüñ]{4,}", (texto or "").lower()) if t not in STOPWORDS_BUSQUEDA]


def _coincide_entidad(texto_cand: str, ent: str, q: str) -> bool:
    cl = _palabras_clave_distintivas(ent) or _palabras_clave_distintivas(q)
    return True if not cl else any(re.search(rf"\b{re.escape(c)}\b", (texto_cand or "").lower()) for c in cl)


def _queries_cortas_limpias(ent: str, q: str) -> list[str]:
    raw, cl = re.sub(r"\s+", " ", (q or ent or "")).strip(), _palabras_clave_distintivas(ent)
    q_list = [(" ".join(cl[:3]) + " Murcia")] if cl else []
    if raw:
        rm_val = raw if "murcia" in raw.lower() else f"{raw} Murcia"
        if rm_val not in q_list:
            q_list.append(rm_val)
    return q_list[:3]


def _firma_visual_img(pil_img: Image.Image) -> np.ndarray:
    return np.array(pil_img.convert("L").resize((24, 24), Image.Resampling.BILINEAR), dtype=np.float32).flatten()


def _es_duplicada_visual(pil_img: Image.Image, firmas: list[np.ndarray]) -> bool:
    if not firmas:
        return False
    v = _firma_visual_img(pil_img)
    vn = (v - v.mean()) / (v.std() + 1e-5)
    return any(float(np.mean(np.abs(v - p))) < 14.0 or float(np.dot(vn, (p - p.mean()) / (p.std() + 1e-5)) / len(vn)) > 0.89 for p in firmas)


def _parsear_json_vision(txt: str) -> dict[str, Any] | None:
    try:
        l = txt.replace("```json", "").replace("```", "").strip()
        p, u = l.find("{"), l.rfind("}")
        if p != -1 and u > p:
            d = json.loads(l[p:u + 1])
            return d if isinstance(d, dict) else None
    except Exception as e:
        print(f"   [reels_maker L1042] {type(e).__name__}: {str(e)[:60]}")
    return None


def _buscar_bing_images_directo(queries: list[str], ent: str, ctx: str, urls_usadas: set[str]) -> list[tuple[list[str], str, str]]:
    out: list[tuple[list[str], str, str]] = []
    vistas: set[str] = set()
    s = cffi_requests.Session(impersonate="chrome")
    try:
        for q in queries:
            try:
                r = s.get(f"https://www.bing.com/images/async?q={urllib.parse.quote(q)}&first=1&count=20&adlt=moderate", timeout=14)
                if r.status_code != 200:
                    continue
                for m in re.finditer(r'\bm=["\'](\{.*?\})["\']', r.text):
                    try:
                        meta = json.loads(html_lib.unescape(m.group(1)))
                        if not isinstance(meta, dict):
                            continue
                        mu, tu, tit, pu = str(meta.get("murl") or "").strip(), str(meta.get("turl") or "").strip(), str(meta.get("t") or "").strip(), str(meta.get("purl") or "").strip()
                        combo = f"{tit} {pu} {mu}"
                        if mu and mu not in urls_usadas and mu not in vistas and not _contiene_lugar_foraneo(combo, ctx) and not _contiene_otra_cofradia(combo, ctx) and _coincide_entidad(combo, ent, q):
                            vistas.add(mu)
                            out.append(([mu, tu], f"Bing:{urllib.parse.urlparse(pu).netloc}", tit))
                    except Exception:
                        continue
                if len(out) >= 10:
                    break
            except Exception as e:
                print(f"   [reels_maker L1071] {type(e).__name__}: {str(e)[:60]}")
    finally:
        try:
            s.close()
        except Exception as e:
            print(f"   [reels_maker L1076] {type(e).__name__}: {str(e)[:60]}")
    return out[:12]


def _buscar_paginas_google_y_ddg(queries: list[str], ent: str, ctx: str, urls_usadas: set[str]) -> list[tuple[str, str]]:
    urls_p: list[tuple[str, str]] = []
    vistas: set[str] = set()
    if ev.DDGS is not None and queries:
        try:
            for it in list(ev.DDGS(timeout=12).text(queries[0], region="es-es", max_results=6)):
                if not isinstance(it, dict):
                    continue
                u = str(it.get("href") or it.get("url") or "")
                if u.startswith("http") and u not in vistas and u not in urls_usadas and not _contiene_otra_cofradia(str(it.get("title") or ""), ctx):
                    vistas.add(u)
                    urls_p.append((u, str(it.get("title") or "")))
        except Exception as e:
            print(f"   [reels_maker L1093] {type(e).__name__}: {str(e)[:60]}")
    return urls_p[:8]


def _extraer_imagenes_de_pagina(u_pag: str, tit: str, ent: str, q: str, ctx: str, urls_usadas: set[str]) -> list[tuple[list[str], str, str]]:
    if not url_publica_segura(u_pag, verificar_dns=True):
        return []
    try:
        r = requests.get(u_pag, headers=ev.WEB_HEADERS, timeout=10, allow_redirects=False)
        if r.status_code != 200 or "text/html" not in (r.headers.get("content-type") or "").lower():
            return []
        return [([ua], "WebPage", tit) for m in re.finditer(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']', r.text[:250_000], re.I) if (ua := urllib.parse.urljoin(u_pag, html_lib.unescape(m.group(1).strip()))) not in urls_usadas and url_publica_segura(ua, verificar_dns=False) and not _contiene_otra_cofradia(ua, ctx)][:4]
    except Exception:
        return []


def _buscar_wikipedia_es_fotos(queries: list[str], ent: str, ctx: str, urls_usadas: set[str]) -> list[tuple[list[str], str, str]]:
    out: list[tuple[list[str], str, str]] = []
    for q in queries[:2]:
        try:
            rw = requests.get("https://es.wikipedia.org/w/api.php", params={"action": "query", "generator": "search", "gsrsearch": q, "gsrlimit": 5, "prop": "pageimages|extracts", "piprop": "original|thumbnail", "pithumbsize": 1024, "exintro": 1, "explaintext": 1, "format": "json"}, headers=ev.WIKIMEDIA_HEADERS, timeout=12)
            if rw.status_code == 200:
                j = rw.json()
                pages = (j.get("query") or {}).get("pages") if isinstance(j, dict) else {}
                if isinstance(pages, dict):
                    for _, p in pages.items():
                        if not isinstance(p, dict):
                            continue
                        wt = str(p.get("title", ""))
                        if not _contiene_otra_cofradia(wt, ctx) and "murcia" in f"{wt} {p.get('extract', '')}".lower():
                            ub = str((p.get("thumbnail") or {}).get("source") or (p.get("original") or {}).get("source") or "")
                            if ub and ub not in urls_usadas:
                                out.append(([ub], f"Wikipedia:{wt}", wt))
        except Exception as e:
            print(f"   [reels_maker L1127] {type(e).__name__}: {str(e)[:60]}")
    return out


def _descargar_archivo_wikimedia(tit: str) -> dict[str, Any] | None:
    try:
        r = requests.get("https://commons.wikimedia.org/w/api.php", params={"action": "query", "titles": tit, "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": 1024, "format": "json"}, headers=ev.WIKIMEDIA_HEADERS, timeout=15)
        if r.status_code == 200:
            j = r.json()
            pages = (j.get("query") or {}).get("pages") if isinstance(j, dict) else {}
            if isinstance(pages, dict):
                for _, p in pages.items():
                    if not isinstance(p, dict):
                        continue
                    ii = p.get("imageinfo") or [{}]
                    u = (ii[0].get("thumburl") or ii[0].get("url")) if isinstance(ii, list) and ii and isinstance(ii[0], dict) else ""
                    if u:
                        ri = requests.get(str(u), headers=ev.WIKIMEDIA_HEADERS, timeout=20)
                        if ri.status_code == 200 and len(ri.content) > 5000:
                            with Image.open(io.BytesIO(ri.content)) as im:
                                return {"titulo": tit, "url": str(u), "pil": im.convert("RGB")}
    except Exception as e:
        print(f"   [reels_maker L1149] {type(e).__name__}: {str(e)[:60]}")
    return None


def buscar_referencia_exacta_escena(ent: str, tipo_s: str, ctx: str, urls_usadas: set[str], firmas: list[np.ndarray]) -> dict[str, Any] | None:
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
                if r.status_code == 200:
                    j = r.json()
                    img_b64 = str(((j.get("result") or {}).get("image") if isinstance(j, dict) else "") or "").strip()
                    if img_b64:
                        with Image.open(io.BytesIO(base64.b64decode(img_b64))) as im:
                            return im.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
            except Exception as e:
                print(f"   [reels_maker L1185] {type(e).__name__}: {str(e)[:60]}")
    if POLLINATIONS_API_KEY:
        try:
            r = requests.get(
                f"https://gen.pollinations.ai/image/{urllib.parse.quote(prompt_en[:600])}?model=flux&width={width}&height={height}&seed={sv}&nologo=true",
                headers={"Authorization": f"Bearer {POLLINATIONS_API_KEY}"}, timeout=50,
            )
            if r.status_code == 200 and len(r.content) > 5000:
                with Image.open(io.BytesIO(r.content)) as im:
                    return im.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        except Exception as e:
            print(f"   [reels_maker L1196] {type(e).__name__}: {str(e)[:60]}")
    return None


def _llamar_hf_space_wan_i2v(room_pil: Image.Image, prompt_mov: str, tmp_dir: str, epoca_id: str) -> str:
    if GradioClient is None or gradio_handle_file is None:
        return ""
    in_png = os.path.join(tmp_dir, f"wan_in_{epoca_id}.png")
    room_pil.convert("RGB").resize((576, 1024), Image.Resampling.LANCZOS).save(in_png, format="PNG")
    ffmpeg_bin = _bin("ffmpeg")
    for sp in ("r3gm/wan2-2-fp8da-aoti-preview", "prithivMLmods/Wan2.2-Fast"):
        try:
            sig = inspect.signature(GradioClient.__init__)
            kw: dict[str, Any] = {"httpx_kwargs": {"timeout": 75}} if "httpx_kwargs" in sig.parameters else {}
            if HF_TOKEN and "token" in sig.parameters:
                kw["token"] = HF_TOKEN
            client = GradioClient(sp, **kw)
            api_info: object = client.view_api(return_format="dict")
            named_eps_raw = api_info.get("named_endpoints") if isinstance(api_info, dict) else None
            named_eps = named_eps_raw if isinstance(named_eps_raw, dict) else {}
            predict_fn = getattr(client, "predict", None)
            if not callable(predict_fn):
                continue
            for ep, info in named_eps.items():
                if not isinstance(info, dict) or "load_example" in str(ep).lower() or "extract_frame" in str(ep).lower():
                    continue
                kwargs: dict[str, Any] = {
                    str(p.get("parameter_name")): (
                        gradio_handle_file(in_png)
                        if ("image" in str(p.get("parameter_name") or "").lower() or "start" in str(p.get("parameter_name") or "").lower())
                        else (prompt_mov[:500] if ("prompt" in str(p.get("parameter_name") or "").lower() and "negative" not in str(p.get("parameter_name") or "").lower()) else p.get("parameter_default"))
                    )
                    for p in (info.get("parameters") or [])
                    if isinstance(p, dict) and p.get("parameter_name") and (("image" in str(p["parameter_name"]).lower() or "start" in str(p["parameter_name"]).lower()) or ("prompt" in str(p["parameter_name"]).lower() and "negative" not in str(p["parameter_name"]).lower()) or p.get("parameter_has_default"))
                }
                res = predict_fn(**kwargs, api_name=str(ep))
                vp: Any = res["video"] if isinstance(res, dict) and "video" in res else (res[0] if isinstance(res, (list, tuple)) and res else str(res))
                if isinstance(vp, dict):
                    vp = vp.get("path") or vp.get("url") or ""
                if isinstance(vp, str) and os.path.exists(vp):
                    loop_mp4 = os.path.join(tmp_dir, f"wan_loop_{epoca_id}.mp4")
                    subprocess.run([ffmpeg_bin, "-y", "-i", vp, "-filter_complex", "[0:v]fps=30,scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,split[f][r];[r]reverse,trim=start_frame=1,setpts=PTS-STARTPTS[rr];[f][rr]concat=n=2:v=1:a=0,format=yuv420p[vout]", "-map", "[vout]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", loop_mp4], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
                    if os.path.exists(loop_mp4):
                        return loop_mp4
        except Exception as e:
            print(f"   [reels_maker L1241] {type(e).__name__}: {str(e)[:60]}")
    return ""


def generar_storyboard_huerta(cofradia: str, periodico: str, fecha_doc: str, texto_locucion: str, laminas: list[Any], foco: str = "", correcciones: str = "", datos_verificados: str = "") -> dict[str, Any]:
    resumen = "\n".join(f"- {str(l.get('titulo', '')).strip()}: {str(l.get('cuerpo', '')).strip()}" for l in laminas[:5] if isinstance(l, dict))[:2400]
    tema_eff = foco or cofradia
    raw = _llamar_ia_guion(
        f"Director de Arte Historiador de 'Las Correlativas Murcianas'.\n{GUIA_COFRADIAS_MURCIA}\n"
        f"Cofradía: {tema_eff} ({periodico}, {fecha_doc}).\nLocución: {texto_locucion}\nHechos:\n{resumen}\n{correcciones} {datos_verificados}\n"
        "JSON con 3 objetos en 'dibujos' ('titulo_breve','tipo_sujeto','entidad_exacta','query_foto','prompt_en'). SOLO JSON.",
        temp=0.05,
    )
    if raw:
        data = _parsear_json_vision(raw)
        if data and isinstance(data.get("dibujos"), list) and len(data["dibujos"]) >= 2:
            return data
    return {
        "dibujos": [
            {"titulo_breve": f"Crónica {periodico or 'Murcia'}", "tipo_sujeto": "prensa_ciudad", "entidad_exacta": f"{periodico or 'La Verdad'} Murcia", "query_foto": f"{periodico or 'La Verdad'} Murcia", "prompt_en": "Spanish copperplate engraving on aged cream papyrus #EDE1C8, no text"},
            {"titulo_breve": tema_eff[:30], "tipo_sujeto": "paso_cofradia", "entidad_exacta": f"{tema_eff} Murcia", "query_foto": f"{tema_eff} Murcia", "prompt_en": f"Spanish copperplate engraving on aged cream papyrus #EDE1C8, {tema_eff} Murcia, no text"},
            {"titulo_breve": f"Murcia {fecha_doc}", "tipo_sujeto": "paso_cofradia", "entidad_exacta": f"Nazarenos {tema_eff} Murcia", "query_foto": f"nazarenos {tema_eff} Murcia", "prompt_en": "Spanish copperplate engraving on aged cream papyrus #EDE1C8, Murcia procession, no text"},
        ]
    }


def _ctx_cine_completo() -> dict[str, Any]:
    return {
        "sheets_svc": sheets_svc, "SHEET_ID": SHEET_ID, "DRIVE_UPLOAD_URL": DRIVE_UPLOAD_URL,
        "GEMINI_KEYS": GEMINI_KEYS, "GROQ_API_KEY": GROQ_API_KEY, "MODELOS_GEMINI": MODELOS_GEMINI,
        "descargar_drive_por_id": descargar_drive_por_id, "bytes_a_imagen_pil": bytes_a_imagen_pil,
        "subir_archivo_generico_a_drive": subir_archivo_generico_a_drive, "subir_video_a_drive": subir_video_a_drive,
        "generar_imagen_ia_gratis": generar_imagen_ia_gratis, "llamar_hf_space_wan_i2v": _llamar_hf_space_wan_i2v,
        "descargar_torre_catedral_murcia": ch.descargar_torre_catedral_murcia, "generar_storyboard_huerta": generar_storyboard_huerta,
        "buscar_referencia_exacta_escena": buscar_referencia_exacta_escena, "queries_cortas_limpias": _queries_cortas_limpias,
        "buscar_bing_images_directo": _buscar_bing_images_directo, "buscar_paginas_google_y_ddg": _buscar_paginas_google_y_ddg,
        "extraer_imagenes_de_pagina": _extraer_imagenes_de_pagina, "buscar_wikipedia_es_fotos": _buscar_wikipedia_es_fotos,
        "es_duplicada_visual": _es_duplicada_visual, "firma_visual_img": _firma_visual_img,
        "parsear_json_vision": _parsear_json_vision, "leer_bloques_srt": _leer_bloques_srt,
        "obtener_duracion_audio": obtener_duracion_audio, "construir_filtro_audio_mezcla": _construir_filtro_audio_mezcla,
    }


def construir_reel_cronica_huerta(tmp_dir: str, orig_img: Image.Image | None, lamina_imgs: list[Image.Image], logo_img: Image.Image | None, escudo_img: Image.Image | None, cofradia: str, periodico: str, fecha_doc: str, texto_locucion: str, laminas_texto: list[Any], path_mp3: str, path_ass: str, dur_audio: float, audio_marcha: str, marcha_start: int, out_mp4: str, folder_id: str = "", foco: str = "", correcciones: str = "", datos_verificados: str = "", escenas_custom: list[Any] | None = None) -> None:
    dur_total, fps = min(88.0, max(dur_audio + 4.5, 38.0)), 30
    total_frames = int(round(dur_total * fps))
    epoca = ev.obtener_perfil_epoca(ev.extraer_anio_documento(fecha_doc, cofradia, laminas_texto))
    _, cache = leer_estudio_epoca_sheet(epoca["id"])
    b_room = descargar_drive_por_id(cache["imagen_id"]) if (cache and cache.get("imagen_id")) else b""
    room_u8 = np.array(bytes_a_imagen_pil(b_room).convert("RGB").resize((1080, 1920), Image.Resampling.LANCZOS)) if b_room else None
    if room_u8 is None:
        gen = generar_imagen_ia_gratis(epoca["prompt_room"], width=576, height=1024)
        room_u8 = np.array(gen.resize((1080, 1920), Image.Resampling.LANCZOS)) if gen else np.full((1920, 1080, 3), (34, 24, 19), dtype=np.uint8)
    tb = tuple(json.loads(cache["trabajo_json"])) if (cache and cache.get("trabajo_json")) else tuple(epoca["default_zona"])
    tx1, ty1, tx2, ty2 = (int(tb[0]), int(tb[1]), int(tb[2]), int(tb[3])) if int(tb[1]) > int(tb[3]) else (int(tb[1]), int(tb[0]), int(tb[3]), int(tb[2]))
    trabajo_box = (tx1, ty1, tx2, ty2)
    quad_pts = ev.detectar_quad_superficie(room_u8, trabajo_box, epoca["modo_texto"])
    screen_mask = None
    if quad_pts is not None:
        m_u8 = np.zeros((1920, 1080), dtype=np.uint8)
        cv2.fillPoly(m_u8, [quad_pts.astype(np.int32)], 255)
        screen_mask = cv2.GaussianBlur(m_u8, (5, 5), 0).astype(np.float32) / 255.0
    _, pts_manos, _ = ev.detectar_y_validar_manos_21pts(room_u8, epoca["modo_texto"])
    anim_manos, atm_info = ev.preparar_animador_manos_21pts(room_u8, pts_manos), ev.preparar_atmosfera_epoca(room_u8, epoca)
    escena_room_25d = ev.Escena25D(room_u8, ev.estimar_profundidad_25d(room_u8), 1080, 1920, base_zoom=1.03)
    papiro_base_rgb, papiro_mask = ev.crear_mascara_papiro_envejecido(860, 810)

    sb = generar_storyboard_huerta(cofradia, periodico, fecha_doc, texto_locucion, laminas_texto, foco=foco, correcciones=correcciones, datos_verificados=datos_verificados)
    ctx_cine, ctx_doc = _ctx_cine_completo(), f"{foco or cofradia} {periodico} {fecha_doc} {texto_locucion} {correcciones}"
    urls_usadas: set[str] = set()
    firmas_vistas: list[np.ndarray] = []
    dibujos_data: list[tuple[str, np.ndarray, Any, Any]] = []
    custom_list = escenas_custom or []
    dib_raw = sb.get("dibujos", []) if isinstance(sb.get("dibujos"), list) else []
    for idx_d in range(3):
        c_item = custom_list[idx_d] if (idx_d < len(custom_list) and isinstance(custom_list[idx_d], dict)) else {}
        c_fid, c_q = str(c_item.get("fileId") or "").strip(), str(c_item.get("query") or "").strip()
        d_info = dib_raw[idx_d] if (idx_d < len(dib_raw) and isinstance(dib_raw[idx_d], dict)) else {}
        tit_b, tipo_s = str(c_q or d_info.get("titulo_breve") or cofradia)[:34], str(d_info.get("tipo_sujeto") or "paso_cofradia").strip()
        ent_ex, q_foto = str(c_q or d_info.get("entidad_exacta") or tit_b).strip(), str(c_q or d_info.get("query_foto") or f"{c_q or tit_b} Murcia")
        im_d = ev.convertir_a_grabado_pergamino(bytes_a_imagen_pil(descargar_drive_por_id(c_fid)), (600, 600)) if c_fid else None
        if im_d is None:
            fw = ch.buscar_foto_cine_huerta_afinado(ctx_cine, q_foto, ent_ex, tipo_s, foco or cofradia, ctx_doc, urls_usadas, firmas_vistas)
            if fw is not None:
                im_d = ev.convertir_a_grabado_pergamino(fw, (600, 600))
        if im_d is None:
            ref = buscar_referencia_exacta_escena(ent_ex, tipo_s, ctx_doc, urls_usadas, firmas_vistas)
            if ref is not None:
                im_d = ev.convertir_a_grabado_pergamino(ref["pil"], (600, 600))
        if im_d is None and d_info.get("prompt_en") and not c_q:
            cg = generar_imagen_ia_gratis(str(d_info["prompt_en"]), 600, 600)
            if cg is not None:
                im_d = ev.convertir_a_grabado_pergamino(cg, (600, 600))
        if im_d is None:
            fb = lamina_imgs[idx_d] if idx_d < len(lamina_imgs) else orig_img
            im_d = ev.convertir_a_grabado_pergamino(fb, (600, 600)) if fb is not None else Image.new("RGB", (600, 600), "#EDE1C8")
        rgb_d, cnt_d = ev.preparar_trazos_dibujo(im_d, 600, 600, base_bg=(237, 225, 200))
        dibujos_data.append((tit_b, rgb_d, cnt_d, ev.Escena25D(rgb_d, ev.estimar_profundidad_25d(rgb_d), 600, 600, base_zoom=1.0)))

    doc_src = orig_img if orig_img is not None else (lamina_imgs[-1] if lamina_imgs else Image.new("RGB", (740, 440), "#EDE1C8"))
    doc_fit, rd = Image.new("RGB", (740, 440), (237, 225, 200)), doc_src.width / max(1, doc_src.height)
    dw = min(740, int(440 * rd))
    doc_fit.paste(doc_src.convert("RGB").resize((dw, int(dw / max(0.1, rd))), Image.Resampling.LANCZOS), ((740 - dw) // 2, (440 - int(dw / max(0.1, rd))) // 2))
    escena_doc_25d = ev.Escena25D(np.array(doc_fit), ev.estimar_profundidad_25d(np.array(doc_fit)), 740, 440, base_zoom=1.0)
    logo_rgb, logo_alpha, _ = ev.preparar_emblema_pergamino(logo_img, 180)
    escudo_rgb, escudo_alpha, _ = ev.preparar_emblema_pergamino(escudo_img, 180)
    path_keys = os.path.join(tmp_dir, "escritura.wav")
    pulsos = ev.generar_sonido_escritura_epoca(path_keys, dur_total, epoca["sonido"])
    ass_esc, fade_st = path_ass.replace("\\", "/").replace(":", "\\:"), max(0.5, dur_total - 2.2)
    inputs_ff = ["-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24", "-s", "1080x1920", "-r", str(fps), "-i", "-", "-i", path_mp3, "-i", path_keys] + (["-ss", str(marcha_start), "-i", audio_marcha] if audio_marcha else [])
    af = (
        f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,loudnorm=I=-14:TP=-1.5:LRA=7,adelay=40|40,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS"
        + (",asplit=2[voz][voz_sc];" if audio_marcha else "[voz];")
        + f"[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=0.09[keys];"
        + (f"[3:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.6,afade=t=out:st={fade_st:.2f}:d=2.2,volume=0.20[mar_pre];[mar_pre][voz_sc]sidechaincompress=threshold=0.035:ratio=3.5:attack=25:release=380[mar];[voz][keys][mar]amix=inputs=3:duration=longest:dropout_transition=0:normalize=0,alimiter=limit=0.89:attack=5:release=50:level=0[aout]" if audio_marcha else "[voz][keys]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0,alimiter=limit=0.89:attack=5:release=50:level=0[aout]")
    )
    ffmpeg_bin = _bin("ffmpeg")
    proc = subprocess.Popen(
        [ffmpeg_bin, "-y", *inputs_ff, "-filter_complex", f"[0:v]ass='{ass_esc}'[vout];{af}", "-map", "[vout]", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", str(fps), "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-maxrate", "2200k", "-bufsize", "4400k", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_mp4],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    f_type, f_hook, f_pie = ev.cargar_fuente(ev.FONT_MONO, 24), ev.cargar_fuente(ev.FONT_SERIF_BOLD, 34), ev.cargar_fuente(ev.FONT_SERIF_ITALIC, 20)
    f_hook_end, f_doc_start = int(3.8 * fps), max(int(3.8 * fps) + 120, total_frames - int(9.5 * fps))
    frames_por_dib, frames_respiro = max(60, (f_doc_start - f_hook_end) // max(1, len(dibujos_data))), int(0.65 * fps)
    texto_maquina = (f"{foco or cofradia} • {periodico} ({fecha_doc}) • " + texto_locucion).upper()
    t0_enc = time.time()
    try:
        for f_idx in range(total_frames):
            if (time.time() - t0_enc) > 420:
                raise TimeoutError("construir_reel_cronica_huerta excedió 420s")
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
                p_loc, pap = (f_idx - f_doc_start) / max(1, total_frames - f_doc_start - 1), papiro_base_rgb.copy()
                pap[88:528, 60:800] = escena_doc_25d.frame(p_loc, amp_x=14.0, amp_y=10.0, zoom_extra=0.08)
                for em_rgb, em_alpha, bx in ((escudo_rgb, escudo_alpha, 135), (logo_rgb, logo_alpha, 545)):
                    if em_rgb is not None and em_alpha is not None:
                        pap[558:738, bx:bx + 180] = np.clip(pap[558:738, bx:bx + 180].astype(np.float32) * (1.0 - em_alpha) + em_rgb.astype(np.float32) * em_alpha, 0, 255).astype(np.uint8)
                pil_p = Image.fromarray(pap)
                dp = ImageDraw.Draw(pil_p)
                dp.rectangle([(55, 26), (805, 74)], fill="#6E2625")
                dp.text((430, 50), "PRUEBA DOCUMENTAL ORIGINAL • COMENTA ARCHIVO", fill="#F4EFE6", font=f_type, anchor="mm")
                canvas[105:915, 110:970] = np.clip(canvas[105:915, 110:970].astype(np.float32) * (1.0 - papiro_mask) + np.array(pil_p).astype(np.float32) * papiro_mask, 0, 255).astype(np.uint8)
            if proc.stdin is not None:
                proc.stdin.write(canvas.tobytes())
        if proc.stdin is not None:
            proc.stdin.close()
        proc.wait(timeout=90)
    except Exception:
        try:
            proc.kill()
        except Exception as e:
            print(f"   [reels_maker L1427] {type(e).__name__}: {str(e)[:60]}")
        raise
    finally:
        if proc.stdin is not None and not proc.stdin.closed:
            try:
                proc.stdin.close()
            except Exception as e:
                print(f"   [reels_maker L1434] {type(e).__name__}: {str(e)[:60]}")


def construir_reel_documental_tv(tmp_dir: str, orig_img: Image.Image | None, lamina_imgs: list[Image.Image], logo_img: Image.Image | None, escudo_img: Image.Image | None, cofradia: str, periodico: str, fecha_doc: str, texto_locucion: str, laminas_texto: list[Any], path_mp3: str, path_srt: str, dur_audio: float, audio_marcha: str, marcha_start: int, out_mp4: str, folder_id: str = "", foco: str = "", correcciones: str = "", datos_verificados: str = "", escenas_custom: list[Any] | None = None) -> None:
    remotion_dir = os.path.abspath("remotion_tv")
    if not os.path.isfile(os.path.join(remotion_dir, "package.json")):
        raise RuntimeError("Falta remotion_tv/ en el repositorio.")
    dur_total = min(88.0, max(dur_audio + 2.4, 18.0))
    total_frames = int(math.ceil(dur_total * 30))
    anio_doc = ev.extraer_anio_documento(fecha_doc, cofradia, laminas_texto)
    epoca, job_dir = ev.obtener_perfil_epoca(anio_doc), os.path.join(remotion_dir, "public", "job")
    if os.path.exists(job_dir):
        shutil.rmtree(job_dir, ignore_errors=True)
    os.makedirs(job_dir, exist_ok=True)
    torre_pil, (_, cache) = ch.descargar_torre_catedral_murcia(), leer_estudio_epoca_sheet(epoca["id"])
    estudio_src = ""
    if cache and cache.get("imagen_id"):
        be = descargar_drive_por_id(str(cache["imagen_id"]))
        if be:
            bytes_a_imagen_pil(be).convert("RGB").save(os.path.join(job_dir, "estudio.jpg"), quality=90)
            estudio_src = "job/estudio.jpg"
    torre_src = "job/torre.jpg" if torre_pil is not None else ""
    if torre_pil is not None:
        torre_pil.convert("RGB").save(os.path.join(job_dir, "torre.jpg"), quality=88)
    logo_src, escudo_src, orig_src = ("job/logo.png" if logo_img is not None else ""), ("job/escudo.png" if escudo_img is not None else ""), ("job/orig.jpg" if orig_img is not None else "")
    if logo_img is not None:
        logo_img.save(os.path.join(job_dir, "logo.png"))
    if escudo_img is not None:
        escudo_img.save(os.path.join(job_dir, "escudo.png"))
    if orig_img is not None:
        orig_img.convert("RGB").save(os.path.join(job_dir, "orig.jpg"), quality=92)

    sb = generar_storyboard_huerta(cofradia, periodico, fecha_doc, texto_locucion, laminas_texto, foco=foco, correcciones=correcciones, datos_verificados=datos_verificados)
    ctx_cine, ctx_doc = _ctx_cine_completo(), f"{foco or cofradia} {periodico} {fecha_doc} {texto_locucion} {correcciones}"
    urls_usadas: set[str] = set()
    firmas_vistas: list[np.ndarray] = []
    fotos_reales: list[tuple[Image.Image, str]] = []
    custom_list = escenas_custom or []
    dib_raw = sb.get("dibujos", []) if isinstance(sb.get("dibujos"), list) else []
    for idx in range(3):
        c_item = custom_list[idx] if (idx < len(custom_list) and isinstance(custom_list[idx], dict)) else {}
        c_fid, c_q = str(c_item.get("fileId") or "").strip(), str(c_item.get("query") or "").strip()
        d_info = dib_raw[idx] if (idx < len(dib_raw) and isinstance(dib_raw[idx], dict)) else {}
        tit_b, tipo_s = str(c_q or d_info.get("titulo_breve") or cofradia)[:55], str(d_info.get("tipo_sujeto") or "paso_cofradia").strip()
        ent_ex, q_foto = str(c_q or d_info.get("entidad_exacta") or tit_b).strip(), str(c_q or d_info.get("query_foto") or f"{c_q or tit_b} Murcia")
        foto: Image.Image | None = bytes_a_imagen_pil(descargar_drive_por_id(c_fid)).convert("RGB") if c_fid else None
        if foto is None:
            foto = ch.buscar_foto_cine_huerta_afinado(ctx_cine, q_foto, ent_ex, tipo_s, foco or cofradia, ctx_doc, urls_usadas, firmas_vistas)
        if foto is None:
            ref = buscar_referencia_exacta_escena(ent_ex, tipo_s, ctx_doc, urls_usadas, firmas_vistas)
            foto = ref.get("pil") if ref is not None else None
        if foto is not None:
            fotos_reales.append((foto, tit_b))

    escenas: list[dict[str, str]] = []
    fuentes_laminas = lamina_imgs[:-1] if len(lamina_imgs) > 1 else lamina_imgs
    for idx in range(max(len(fotos_reales), len(fuentes_laminas))):
        if len(escenas) >= 6:
            break
        if idx < len(fotos_reales):
            fotos_reales[idx][0].convert("RGB").save(os.path.join(job_dir, f"foto_{idx}.jpg"), quality=92)
            escenas.append({"imgSrc": f"job/foto_{idx}.jpg", "titulo": fotos_reales[idx][1], "cita": ""})
        if len(escenas) >= 6:
            break
        if idx < len(fuentes_laminas):
            fuentes_laminas[idx].convert("RGB").save(os.path.join(job_dir, f"lam_{idx}.jpg"), quality=92)
            txt_o = laminas_texto[idx] if (idx < len(laminas_texto) and isinstance(laminas_texto[idx], dict)) else {}
            m_c = re.search(r"«([^»]{12,130})»", str(txt_o.get("cuerpo") or ""))
            escenas.append({"imgSrc": f"job/lam_{idx}.jpg", "titulo": str(txt_o.get("titulo") or cofradia).strip()[:75], "cita": f"«{m_c.group(1)}»" if m_c else ""})
    if not escenas and orig_src:
        escenas.append({"imgSrc": orig_src, "titulo": cofradia, "cita": ""})

    titular_portada = str(laminas_texto[0].get("titulo") or cofradia).strip() if (laminas_texto and isinstance(laminas_texto[0], dict)) else cofradia
    with open(os.path.join(remotion_dir, "props.json"), "w", encoding="utf-8") as fp:
        json.dump({"durationInFrames": total_frames, "cofradia": cofradia, "periodico": periodico, "fechaDoc": fecha_doc, "anio": anio_doc, "epocaNombre": epoca.get("nombre", ""), "titular": titular_portada, "logoSrc": logo_src, "escudoSrc": escudo_src, "origSrc": orig_src, "estudioSrc": estudio_src, "ambienteImgSrc": estudio_src, "ambienteVideoSrc": "", "ambienteFrames": 150, "torreSrc": torre_src, "escenas": escenas, "subtitulos": _leer_bloques_srt(path_srt)}, fp, ensure_ascii=False)
    raw_mp4 = os.path.join(tmp_dir, "remotion_raw.mp4")
    cpus = max(1, min(4, os.cpu_count() or 2))
    npx_bin = _bin("npx")
    ffmpeg_bin = _bin("ffmpeg")
    try:
        subprocess.run(
            [npx_bin, "remotion", "render", "src/index.ts", "DocumentalTV", raw_mp4, "--props=./props.json", f"--concurrency={cpus}", "--offthreadvideo-cache-size-in-bytes=536870912", "--codec=h264", "--crf=20"],
            cwd=remotion_dir, check=True, timeout=300,
        )
        inputs = ["-i", raw_mp4, "-i", path_mp3] + (["-ss", str(marcha_start), "-i", audio_marcha] if audio_marcha else [])
        subprocess.run(
            [ffmpeg_bin, "-y", *inputs, "-filter_complex", _construir_filtro_audio_mezcla(1, 2 if audio_marcha else None, dur_total), "-map", "0:v", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", "30", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_mp4],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90,
        )
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)


def _extraer_gancho_portada(caption: str, laminas_texto: list[Any], cofradia: str) -> str:
    if caption:
        l1 = re.sub(r"[^\w\sáéíóúüñÁÉÍÓÚÜÑ¿?¡!.,:;«»\-]", "", caption.splitlines()[0].strip()).strip()
        if 12 <= len(l1) <= 72 and "archivo" not in l1.lower():
            return l1
    if laminas_texto and isinstance(laminas_texto[0], dict) and str(laminas_texto[0].get("titulo") or "").strip():
        return str(laminas_texto[0]["titulo"]).strip()[:68]
    return re.sub(r"^(🎬 REEL|🧪 REEL TRIAL|🎭 MIXTO|📱 STORY)\s*:\s*", "", str(cofradia or "Semana Santa de Murcia"), flags=re.I).strip()[:55]


def generar_portada_reel_jpg(orig_img: Image.Image | None, lamina_imgs: list[Image.Image], logo_img: Image.Image | None, escudo_img: Image.Image | None, cofradia: str, periodico: str, fecha_doc: str, gancho_txt: str, out_jpg: str) -> str:
    W, H = 1080, 1920
    src = (orig_img or (lamina_imgs[0] if lamina_imgs else Image.new("RGB", (W, H), "#241110"))).convert("RGB")
    rw, rh = src.size
    nw, nh = (int(round(H * (rw / max(1, rh)))), H) if (rw / max(1, rh) >= W / H) else (W, int(round(W / (rw / max(1, rh)))))
    cropped = src.resize((nw, nh), Image.Resampling.LANCZOS).crop(((nw - W) // 2, (nh - H) // 2, (nw - W) // 2 + W, (nh - H) // 2 + H)).filter(ImageFilter.GaussianBlur(radius=3))
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    vig = np.clip(1.0 - np.sqrt(((xs - W * 0.5) / (W * 0.65)) ** 2 + ((ys - H * 0.5) / (H * 0.45)) ** 2) * 0.52, 0.25, 1.0)[:, :, None]
    canvas = Image.fromarray(np.clip(np.array(cropped, dtype=np.float32) * 0.34 * vig + np.array([34.0, 12.0, 12.0], dtype=np.float32) * 0.64, 0, 255).astype(np.uint8)).convert("RGBA")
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
    lineas, act = [], ""
    for w in gancho_txt.split():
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
    canvas.close()
    return out_jpg


def _validar_y_reparar_fila_cola(rc: object, num_fila: int) -> tuple[dict[str, str], list[str]]:
    fallos: list[str] = []
    if not isinstance(rc, list):
        fallos.append(f"fila_{num_fila}: formato_no_lista")
        return {
            "vid_id": "",
            "logo": "",
            "esc": "",
            "orig": "",
            "periodico": "",
            "fecha": "",
            "guion": "[]",
            "estado_validacion": "REVISION_MANUAL",
        }, fallos
    if len(rc) < 14:
        fallos.append(f"fila_{num_fila}: columnas_incompletas({len(rc)}/14)")
    vid_id = str(rc[13] if len(rc) > 13 and rc[13] is not None else "").strip()
    if not vid_id:
        fallos.append(f"fila_{num_fila}: sin_video_id")
    periodico = str(rc[3] if len(rc) > 3 and rc[3] is not None else "").strip()
    fecha = str(rc[4] if len(rc) > 4 and rc[4] is not None else "").strip()
    guion_raw = str(rc[7] if len(rc) > 7 and rc[7] is not None else "").strip()
    if not guion_raw:
        fallos.append(f"fila_{num_fila}: guion_vacio_default")
        guion = "[]"
    else:
        try:
            guion_parsed = json.loads(guion_raw)
            if isinstance(guion_parsed, list):
                guion = guion_raw
            else:
                fallos.append(f"fila_{num_fila}: guion_no_lista_default")
                guion = "[]"
        except Exception:
            fallos.append(f"fila_{num_fila}: guion_json_invalido_default")
            guion = "[]"
    orig = extraer_drive_id(rc[9] if len(rc) > 9 and rc[9] is not None else "")
    logo = extraer_drive_id(rc[10] if len(rc) > 10 and rc[10] is not None else "")
    esc = extraer_drive_id(rc[11] if len(rc) > 11 and rc[11] is not None else "")
    estado = "REVISION_MANUAL" if not vid_id else ("REPARADO" if fallos else "OK")
    return {
        "vid_id": vid_id,
        "logo": logo,
        "esc": esc,
        "orig": orig,
        "periodico": periodico,
        "fecha": fecha,
        "guion": guion,
        "estado_validacion": estado,
    }, fallos


def retry_with_backoff(
    fn,
    max_retries: int = 3,
    base_delay: float = 5.0,
    factor: float = 3.0,
    contexto: str = "api",
):
    ultimo_error = None
    for intento in range(max_retries + 1):
        try:
            return fn()
        except requests.exceptions.Timeout as e:
            ultimo_error = e
            if intento >= max_retries:
                print(json.dumps({"evento": "retry_agotado", "contexto": contexto, "intento": intento + 1, "error": type(e).__name__, "detalle": str(e)[:120]}, ensure_ascii=False))
                raise
            espera = base_delay * (factor ** intento)
            print(json.dumps({"evento": "retry_timeout", "contexto": contexto, "intento": intento + 1, "espera_s": espera, "error": type(e).__name__}, ensure_ascii=False))
            time.sleep(espera)
        except (requests.exceptions.HTTPError, HttpError) as e:
            ultimo_error = e
            status = getattr(getattr(e, "response", None), "status_code", None)
            if status is None:
                status = getattr(getattr(e, "resp", None), "status", None)
            if status == 429 and intento < max_retries:
                espera = base_delay * (factor ** intento)
                print(json.dumps({"evento": "retry_429", "contexto": contexto, "intento": intento + 1, "espera_s": espera, "status": status}, ensure_ascii=False))
                time.sleep(espera)
                continue
            print(json.dumps({"evento": "http_error", "contexto": contexto, "intento": intento + 1, "status": status, "error": type(e).__name__, "detalle": str(e)[:120]}, ensure_ascii=False))
            raise
        except json.JSONDecodeError as e:
            print(json.dumps({"evento": "json_decode_error", "contexto": contexto, "intento": intento + 1, "error": str(e)[:120]}, ensure_ascii=False))
            raise
    if ultimo_error is not None:
        raise ultimo_error
    return None


def _parsear_json_seguro(texto: str, contexto: str = "api") -> dict[str, object] | None:
    crudo = (texto or "").strip()
    if not crudo or not crudo.startswith(("{", "[")):
        print(json.dumps({"evento": "respuesta_no_json", "contexto": contexto, "vacia": not bool(crudo)}, ensure_ascii=False))
        return None
    try:
        datos = json.loads(crudo)
    except (json.JSONDecodeError, TypeError, ValueError) as e:
        print(json.dumps({"evento": "json_invalido", "contexto": contexto, "error": type(e).__name__, "detalle": str(e)[:80]}, ensure_ascii=False))
        return None
    return datos if isinstance(datos, dict) else None


def generar_portadas_reels_programados() -> None:
    if not DRIVE_UPLOAD_URL:
        return
    try:
        resp_p = retry_with_backoff(
            lambda: _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Programadas_IG'!A2:N")),
            contexto="sheets_portadas_prog",
        )
        resp_c = retry_with_backoff(
            lambda: _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_REELS}'!A2:N")),
            contexto="sheets_portadas_cola",
        )
        rows_prog = resp_p.get("values", []) if isinstance(resp_p, dict) else []
        rows_cola = resp_c.get("values", []) if isinstance(resp_c, dict) else []
        if not isinstance(rows_prog, list) or not isinstance(rows_cola, list):
            print("[Portadas_Reels] Respuesta inesperada de Sheets al leer filas.")
            return
    except (HttpError, requests.exceptions.HTTPError, requests.exceptions.Timeout, json.JSONDecodeError, OSError, ValueError, RuntimeError) as e:
        print(f"[Portadas_Reels] Error leyendo hojas de cálculo: {type(e).__name__}: {str(e)[:120]}")
        return
    meta_por_vid: dict[str, dict[str, str]] = {}
    logo_fb = ""
    fallos_cola: list[str] = []
    for idx_fila, rc in enumerate(rows_cola, start=2):
        registro, fallos_fila = _validar_y_reparar_fila_cola(rc, idx_fila)
        if fallos_fila:
            fallos_cola.extend(fallos_fila)
        if registro["logo"] and not logo_fb:
            logo_fb = registro["logo"]
        if registro["vid_id"]:
            meta_por_vid[registro["vid_id"]] = registro
    if fallos_cola:
        muestra = ", ".join(fallos_cola[:10])
        print(f"[Cola_Reels] Validacion/reparacion aplicada ({len(fallos_cola)} incidencias): {muestra}")
    hechas = 0
    for idx_prog, r in enumerate(rows_prog, start=2):
        if not isinstance(r, list) or hechas >= 12 or str(r[8] if len(r) > 8 else "").strip().upper() not in ("PROGRAMADO", "REINTENTO_1", "REINTENTO_2"):
            continue
        folder_id, raw_json = str(r[5] if len(r) > 5 else "").strip(), str(r[6] if len(r) > 6 else "")
        if not folder_id or '"REEL"' not in raw_json:
            continue
        parsed_rj = _parsear_json_seguro(raw_json, contexto=f"portadas_fila_{idx_prog}")
        if parsed_rj is None:
            print(f"[Portadas_Reels] Fila {idx_prog}: metadatos vacíos o JSON inválido; se omite el ítem.")
            continue
        vid_id = str(parsed_rj.get("videoFileId") or "")
        m_meta = meta_por_vid.get(vid_id, {})
        files: list[object] = []
        listado_ok = False
        for intento in range(1, 3):
            try:
                rl = requests.post(
                    DRIVE_UPLOAD_URL,
                    json={"accion": "listar_carpeta", "folderId": folder_id, **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {})},
                    allow_redirects=True,
                    timeout=25,
                )
                if rl.status_code != 200:
                    print(f"[Portadas_Reels] Fila {idx_prog}: listar_carpeta HTTP {rl.status_code} (intento {intento}/2).")
                elif not rl.text.strip().startswith("{"):
                    print(f"[Portadas_Reels] Fila {idx_prog}: respuesta no JSON al listar carpeta (intento {intento}/2).")
                else:
                    rj = rl.json()
                    files_raw = rj.get("files") if isinstance(rj, dict) else None
                    if isinstance(files_raw, list):
                        files = files_raw
                        listado_ok = True
                        break
                    print(f"[Portadas_Reels] Fila {idx_prog}: campo 'files' ausente o inválido (intento {intento}/2).")
            except (requests.RequestException, ValueError) as e:
                print(f"[Portadas_Reels] Fila {idx_prog}: error listando carpeta {folder_id} (intento {intento}/2): {type(e).__name__}: {str(e)[:100]}")
            if intento < 2:
                time.sleep(1.5)
        if not listado_ok:
            continue
        nombres = {str(f.get("name", "")).lower(): str(f.get("id", "")) for f in files if isinstance(f, dict)}
        if "portada_reel_cover.jpg" in nombres:
            continue
        cofradia, caption = str(r[1] if len(r) > 1 else "Semana Santa de Murcia"), str(r[7] if len(r) > 7 else "")
        logo_id, esc_id = nombres.get("extra_logo.png") or m_meta.get("logo") or logo_fb, nombres.get("extra_escudo.png") or m_meta.get("esc") or ""
        orig_id = next((fid_l for nom_l, fid_l in nombres.items() if not nom_l.startswith(("lamina_", "extra_", "caption_", "registro_", "reel_", "mixto_", "story_", "auditoria_", "alt_text_")) and nom_l.endswith((".pdf", ".jpg", ".jpeg", ".png"))), "") or m_meta.get("orig") or nombres.get("lamina_01.png", "")
        periodico, fecha_doc = m_meta.get("periodico", ""), m_meta.get("fecha", "")
        try:
            raw_lt = json.loads(m_meta.get("guion") or "[]")
            lams_txt = raw_lt if isinstance(raw_lt, list) else []
        except (json.JSONDecodeError, TypeError, ValueError) as e:
            print(f"[Portadas_Reels] Fila {idx_prog}: guion corrupto para {vid_id or 'sin_id'} ({type(e).__name__}): {str(e)[:80]}")
            lams_txt = []
        try:
            with tempfile.TemporaryDirectory() as tmp_c:
                out_jpg = os.path.join(tmp_c, "portada_reel_cover.jpg")
                generar_portada_reel_jpg(_descargar_pil_seguro(orig_id), [], _descargar_pil_seguro(logo_id), _descargar_pil_seguro(esc_id), cofradia, periodico, fecha_doc, _extraer_gancho_portada(caption, lams_txt, cofradia), out_jpg)
                with open(out_jpg, "rb") as fc:
                    subir_archivo_generico_a_drive(fc.read(), folder_id, "portada_reel_cover.jpg", "image/jpeg")
            hechas += 1
        except (OSError, ValueError, RuntimeError, requests.RequestException) as e:
            print(f"[Portadas_Reels] Fila {idx_prog}: fallo generando/subiendo portada ({type(e).__name__}): {str(e)[:120]}")


def _extraer_fotos_manuales_extra(extra_dict: dict[str, Any]) -> list[str]:
    out: list[str] = []
    fm = extra_dict.get("fotosManuales")
    if isinstance(fm, list):
        for x in fm:
            s = str(x or "").strip()
            if s and s not in out:
                out.append(s)
    ec = extra_dict.get("escenasPersonalizadas")
    if isinstance(ec, list):
        for it in ec:
            if isinstance(it, dict):
                v = str(it.get("fileId") or it.get("url") or "").strip()
                if v and v not in out:
                    out.append(v)
    return out


def _ejecutar_departamento_en_reel(
    modo_dep: str,
    titulo: str,
    laminas_texto: list[Any],
    caption: str,
    cofradia_eff: str,
    fecha_doc: str,
    periodico: str,
    correcciones: str,
    datos_verif: str,
    out_mp4: str,
    fotos_manuales: list[str] | None = None,
    referencia: str = "",
) -> tuple[str, str, dict[str, Any], str]:
    """Ejecuta los 7 agentes de `departamento_audiovisual` v3.0 (acepta `fotos_manuales`)."""
    bloques: list[str] = []
    for l_it in laminas_texto:
        if isinstance(l_it, dict):
            t_l = str(l_it.get("titulo") or "").strip()
            c_l = str(l_it.get("cuerpo") or "").strip()
            if t_l or c_l:
                bloques.append(f"{t_l}. {c_l}".strip(". "))
    if caption.strip():
        bloques.append(caption.strip()[:1600])
    if correcciones:
        bloques.append(f"Correcciones del editor: {correcciones}")
    if datos_verif:
        bloques.append(datos_verif)
    texto_fuente = "\n\n".join(bloques).strip() or titulo or cofradia_eff

    res: dict[str, Any] = {}
    if not fotos_manuales and importlib.util.find_spec("herramientas_lab") is not None:
        hl_mod = importlib.import_module("herramientas_lab")
        fn_hl = getattr(hl_mod, "renderizar_con_departamento_audiovisual", None)
        if callable(fn_hl):
            res_raw = fn_hl(
                modo_departamento=("AUTO_DEPARTAMENTO" if modo_dep == "auto" else modo_dep),
                titulo=titulo[:90] or cofradia_eff,
                texto_fuente=texto_fuente,
                cofradia=cofradia_eff,
                fecha_doc=fecha_doc,
                fuente_doc=periodico or "Archivo Histórico de Murcia",
                out_mp4=out_mp4,
                referencia=referencia,
            )
            res = res_raw if isinstance(res_raw, dict) else {}

    if not res:
        import departamento_audiovisual as depto

        fn_prod = depto.producir_pieza_audiovisual
        sig_p = inspect.signature(fn_prod)
        kw_d: dict[str, Any] = {
            "titulo": titulo[:90] or cofradia_eff,
            "texto_fuente": texto_fuente,
            "cofradia": cofradia_eff,
            "fecha_doc": fecha_doc,
            "fuente_doc": periodico or "Archivo Histórico de Murcia",
            "modo": modo_dep,
            "salida_mp4": Path(out_mp4),
            "referencia": referencia,
        }
        if fotos_manuales and "fotos_manuales" in sig_p.parameters:
            kw_d["fotos_manuales"] = fotos_manuales
        res_raw_d = fn_prod(**kw_d)
        res = res_raw_d if isinstance(res_raw_d, dict) else {}

    qa_raw = res.get("qa")
    qa = qa_raw if isinstance(qa_raw, dict) else {}
    pendiente_revision = bool(qa.get("pendiente_revision_humana", False))
    if not bool(qa.get("aprobado", False)) and not pendiente_revision:
        raise _RechazoQADepartamentoError(f"QA Departamento rechazó MP4: {qa.get('motivo', 'sin detalle')}")

    raw_brief = res.get("brief_showrunner")
    raw_rigor = res.get("rigor_murciano")
    raw_inv = res.get("inventario_visual")
    raw_guion = res.get("guion_y_montaje")
    raw_aud = res.get("audio")
    brief_d: dict[str, Any] = raw_brief if isinstance(raw_brief, dict) else {}
    rigor_d: dict[str, Any] = raw_rigor if isinstance(raw_rigor, dict) else {}
    inv_d: dict[str, Any] = raw_inv if isinstance(raw_inv, dict) else {}
    guion_d: dict[str, Any] = raw_guion if isinstance(raw_guion, dict) else {}
    aud_d: dict[str, Any] = raw_aud if isinstance(raw_aud, dict) else {}

    modo_final = str(brief_d.get("modo_remotion") or modo_dep)
    loc_real = str(guion_d.get("locucion") or "").strip()
    if not loc_real:
        props_p = Path(str(res.get("props_path") or ""))
        if props_p.is_file():
            try:
                p_dec = json.loads(props_p.read_text(encoding="utf-8"))
                pals = p_dec.get("palabras") if isinstance(p_dec, dict) else None
                if isinstance(pals, list):
                    loc_real = " ".join(str(x.get("texto") or "") for x in pals if isinstance(x, dict)).strip()
            except Exception as e:
                print(f"   [reels_maker L1766] {type(e).__name__}: {str(e)[:60]}")

    raw_fr = inv_d.get("fotos_reales")
    raw_ir = inv_d.get("ilustraciones")
    fotos_r = raw_fr if isinstance(raw_fr, list) else []
    ilus_r = raw_ir if isinstance(raw_ir, list) else []
    raw_reg = res.get("registro_guion")
    reg_d = raw_reg if isinstance(raw_reg, dict) else {}
    registro_guion_path = str(reg_d.get("registro_path") or "")
    resumen_depto: dict[str, Any] = {
        "modo_remotion": modo_final,
        "cofradia_key": str(rigor_d.get("cofradia_key") or "otros"),
        "tunica_larga": bool(rigor_d.get("tunica_larga", False)),
        "fotos_reales": len(fotos_r),
        "ilustraciones": len(ilus_r),
        "motor_voz": str(aud_d.get("motor_voz") or ""),
        "nota_qa": qa.get("nota_1_10"),
        "vision_verificada": bool(qa.get("vision_verificada", False)),
        "pendiente_revision_humana": pendiente_revision,
        "qa_motivo": str(qa.get("motivo") or "")[:240],
        "lufs_i": qa.get("lufs_i"),
    }
    return modo_final, loc_real, resumen_depto, registro_guion_path


def procesar_trabajo(fila: int, row: list[Any]) -> None:
    id_reel = str(row[0] if len(row) > 0 else f"REEL_{fila}")
    modo = str(row[1] if len(row) > 1 else "CARRUSEL").strip().upper()
    cofradia = str(row[2] if len(row) > 2 else "Semana Santa de Murcia")
    periodico = str(row[3] if len(row) > 3 else "")
    fecha_doc = str(row[4] if len(row) > 4 else "")
    folder_id = extraer_drive_id(row[5] if len(row) > 5 else "")
    caption = str(row[6] if len(row) > 6 else "")
    guion_str = str(row[7] if len(row) > 7 else "[]")
    file_ids_str = str(row[8] if len(row) > 8 else "[]")
    orig_id = extraer_drive_id(row[9] if len(row) > 9 else "")
    logo_id = extraer_drive_id(row[10] if len(row) > 10 else "")
    escudo_id = extraer_drive_id(row[11] if len(row) > 11 else "")
    extra_str = str(row[16] if len(row) > 16 else "")

    extra_dict: dict[str, Any] = {}
    foco = correcciones = locucion_manual = fase_req = ""
    escenas_custom: list[Any] = []
    fotos_manuales: list[str] = []
    if extra_str:
        try:
            ej = json.loads(extra_str)
            if isinstance(ej, dict):
                extra_dict = ej
                foco = str(ej.get("foco") or "").strip()
                correcciones = str(ej.get("correcciones") or "").strip()
                locucion_manual = str(ej.get("locucionManual") or "").strip()
                fase_req = str(ej.get("fase") or "").strip().lower()
                ec_raw = ej.get("escenasPersonalizadas")
                escenas_custom = ec_raw if isinstance(ec_raw, list) else []
                fotos_manuales = _extraer_fotos_manuales_extra(ej)
        except Exception:
            extra_dict = {}
    cofradia_eff = foco or cofradia
    print(f"-> Procesando {id_reel} | Modo={modo} | Tema={cofradia_eff}")
    actualizar_fila_reel(fila, "PROCESANDO")
    try:
        lt_parsed = json.loads(guion_str)
        laminas_texto = lt_parsed if isinstance(lt_parsed, list) else []
    except Exception:
        laminas_texto = []
    try:
        fid_parsed = json.loads(file_ids_str)
        file_ids = fid_parsed if isinstance(fid_parsed, list) else []
    except Exception:
        file_ids = []

    modo_dep = _MAP_MODOS_DEPARTAMENTO.get(modo)

    # Flujo de 2 fases (Fase 1): prepara guion + candidatas SIN gastar TTS ni Remotion
    if modo_dep is not None and (fase_req == "preparar" or ACCION_REELS == "preparar_borradores"):
        import departamento_audiovisual as depto

        with tempfile.TemporaryDirectory() as tmp_b:
            bor_path = Path(tmp_b) / f"borrador_{id_reel}.json"
            bloques_f = [
                f"{str(l_it.get('titulo') or '').strip()}. {str(l_it.get('cuerpo') or '').strip()}".strip(". ")
                for l_it in laminas_texto if isinstance(l_it, dict)
            ]
            if caption.strip():
                bloques_f.append(caption.strip()[:1600])
            texto_fuente = "\n\n".join(b for b in bloques_f if b) or cofradia_eff
            bor = depto.preparar_borrador_estudio(
                titulo=_extraer_gancho_portada(caption, laminas_texto, cofradia_eff)[:90],
                texto_fuente=texto_fuente,
                cofradia=cofradia_eff,
                fecha_doc=fecha_doc,
                fuente_doc=periodico or "Archivo Histórico de Murcia",
                modo=modo_dep,
                salida_borrador_json=bor_path,
                referencia=id_reel,
            )
            bor_bytes = bor_path.read_bytes()
            up_bor = subir_archivo_generico_a_drive(
                bor_bytes, folder_id, f"borrador_{id_reel}.json", "application/json"
            )
            g_b = bor.get("guion") if isinstance(bor.get("guion"), dict) else {}
            loc_b = str(g_b.get("locucion") or "") if isinstance(g_b, dict) else ""
            extra_dict["borrador_file_id"] = str(up_bor.get("id") or "")
            extra_dict["borrador_url"] = str(up_bor.get("url") or "")
            extra_dict["requisitos_modo"] = bor.get("requisitos_modo")
            extra_dict["imagenes_seleccionadas"] = bor.get("imagenes_seleccionadas")
            extra_dict["imagenes_candidatas"] = bor.get("imagenes_candidatas")
            actualizar_fila_reel(
                fila,
                "BORRADOR_LISTO",
                str(up_bor.get("id") or ""),
                str(up_bor.get("url") or ""),
                locucion_txt=loc_b,
                extra_json_upd=json.dumps(extra_dict, ensure_ascii=False)[:42000],
            )
            print(f"-> [BORRADOR_LISTO] {id_reel} | {up_bor.get('url', '')}")
            return

    with tempfile.TemporaryDirectory() as tmp_dir:
        lamina_imgs: list[Image.Image] = []
        for fid in file_ids:
            im_l = _descargar_pil_seguro(str(fid))
            if im_l is not None:
                lamina_imgs.append(im_l)
        if not lamina_imgs and modo in ("CARRUSEL", "MIXTO"):
            raise RuntimeError("No se pudieron descargar las láminas PNG de Drive.")
        orig_img, logo_img, escudo_img = _descargar_pil_seguro(orig_id), _descargar_pil_seguro(logo_id), _descargar_pil_seguro(escudo_id)
        audio_marcha, start_sec = obtener_audio_marcha(tmp_dir)

        if modo == "MIXTO":
            if len(lamina_imgs) < 2:
                raise RuntimeError("El Carrusel Mixto necesita al menos 2 láminas.")
            t1 = laminas_texto[0] if (laminas_texto and isinstance(laminas_texto[0], dict)) else {}
            t_fin = laminas_texto[-1] if (laminas_texto and isinstance(laminas_texto[-1], dict)) else {}
            voz1 = _titulo_natural_para_tts(str(t1.get("titulo", "")), cofradia_eff)
            voz2 = _titulo_natural_para_tts(str(t_fin.get("titulo", "")), "Documento histórico original. Comenta ARCHIVO para recibirlo.")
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
            actualizar_fila_reel(
                fila, "LISTO",
                json.dumps({"vidFirst": r1.get("id", ""), "vidLast": r2.get("id", "")}),
                str(r1.get("url", "")),
                locucion_txt=f"Portada: {voz1} | Cierre: {voz2}",
            )
            return

        nombre_mp4 = f"reel_{modo.lower()}_{int(time.time())}.mp4"
        out_mp4 = os.path.join(tmp_dir, nombre_mp4)
        dur_audio = 30.0
        texto_loc = ""
        datos_verif = _verificar_datos_correccion_ia(cofradia_eff, correcciones)
        usar_depto_ok = False
        modo_eff = modo
        registro_guion_path = ""
        pendiente_revision = False

        if modo_dep is not None:
            try:
                titulo_dep = _extraer_gancho_portada(caption, laminas_texto, cofradia_eff)
                modo_usado, texto_loc, resumen_dep, registro_guion_path = _ejecutar_departamento_en_reel(
                    modo_dep, titulo_dep, laminas_texto, caption, cofradia_eff,
                    fecha_doc, periodico, correcciones, datos_verif, out_mp4,
                    fotos_manuales=fotos_manuales or None,
                    referencia=id_reel,
                )
                extra_dict["modo_departamento_usado"] = modo_usado
                extra_dict["departamento_resumen"] = resumen_dep
                pendiente_revision = bool(resumen_dep.get("pendiente_revision_humana", False))
                usar_depto_ok = True
            except _RechazoQADepartamentoError:
                raise
            except Exception as exc_dep:
                print(f"   [IG Fallback Departamento -> Clásico] {redactar_secretos(str(exc_dep))[:180]}")
                extra_dict["departamento_fallback_motivo"] = redactar_secretos(str(exc_dep))[:180]
                modo_eff = "DOCUMENTAL_TV" if orig_img is not None else ("CARRUSEL" if lamina_imgs else "DOCUMENTAL_TV")

        if not usar_depto_ok:
            if locucion_manual:
                texto_loc = validar_lexico_nazareno_murciano(re.sub(r"\s+", " ", re.sub(r"[*_#\[\]@]", "", locucion_manual)).strip())
            else:
                pal_obj, max_p = (
                    ("90 a 108 palabras exactas", 116)
                    if (modo_eff in ("CRONICA_HUERTA", "DOCUMENTAL_TV", "CINE_HUERTA") or modos_lab.soporta_modo(modo_eff))
                    else ("55 y 68 palabras exactas", 74)
                )
                texto_loc = generar_guion_locucion(cofradia, periodico, fecha_doc, laminas_texto, caption, palabras_objetivo=pal_obj, max_palabras_tope=max_p, foco=foco, correcciones=correcciones, datos_verificados=datos_verif)

            path_mp3, path_srt, path_ass = os.path.join(tmp_dir, "voz.mp3"), os.path.join(tmp_dir, "subs.srt"), os.path.join(tmp_dir, "subs.ass")
            dur_audio = generar_audio_y_srt(texto_loc, path_mp3, path_srt, path_ass)

            if modo_eff == "PERIODICO":
                doc_periodico = orig_img or (lamina_imgs[-1] if lamina_imgs else None)
                if doc_periodico is None:
                    raise RuntimeError("Falta imagen original y láminas para PERIODICO.")
                construir_reel_periodico(tmp_dir, doc_periodico, logo_img, escudo_img, cofradia_eff, periodico, fecha_doc, path_mp3, path_srt, dur_audio, audio_marcha, start_sec, out_mp4)
            elif modo_eff == "CRONICA_HUERTA":
                construir_reel_cronica_huerta(tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img, cofradia_eff, periodico, fecha_doc, texto_loc, laminas_texto, path_mp3, path_ass, dur_audio, audio_marcha, start_sec, out_mp4, folder_id=folder_id, foco=foco, correcciones=correcciones, datos_verificados=datos_verif, escenas_custom=escenas_custom)
            elif modo_eff == "DOCUMENTAL_TV":
                construir_reel_documental_tv(tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img, cofradia_eff, periodico, fecha_doc, texto_loc, laminas_texto, path_mp3, path_srt, dur_audio, audio_marcha, start_sec, out_mp4, folder_id=folder_id, foco=foco, correcciones=correcciones, datos_verificados=datos_verif, escenas_custom=escenas_custom)
            elif modo_eff == "CINE_HUERTA":
                ch.construir_reel_cine_huerta(tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img, cofradia_eff, periodico, fecha_doc, texto_loc, laminas_texto, path_mp3, path_srt, dur_audio, audio_marcha, start_sec, out_mp4, folder_id=folder_id, foco=foco, correcciones=correcciones, datos_verificados=datos_verif, escenas_custom=escenas_custom, rm_ctx=_ctx_cine_completo())
            elif modos_lab.soporta_modo(modo_eff):
                modos_lab.ejecutar_modo_lab(modo_eff, tmp_dir, orig_img, lamina_imgs, logo_img, escudo_img, cofradia_eff, periodico, fecha_doc, texto_loc, laminas_texto, path_mp3, path_srt, path_ass, dur_audio, audio_marcha, start_sec, out_mp4, folder_id=folder_id, foco=foco, correcciones=correcciones, datos_verificados=datos_verif, escenas_custom=escenas_custom, rm_ctx=_ctx_cine_completo())
            else:
                construir_reel_carrusel(tmp_dir, lamina_imgs, logo_img, escudo_img, cofradia_eff, periodico, fecha_doc, path_mp3, path_srt, dur_audio, audio_marcha, start_sec, out_mp4)

        try:
            dur_mp4_real = round(obtener_duracion_audio(out_mp4), 1)
        except Exception:
            dur_mp4_real = round(dur_audio + 1.8, 1)
        extra_dict["duracion_real_s"] = dur_mp4_real
        extra_upd = json.dumps(extra_dict, ensure_ascii=False)

        try:
            cov_jpg = os.path.join(tmp_dir, "portada_reel_cover.jpg")
            generar_portada_reel_jpg(orig_img, lamina_imgs, logo_img, escudo_img, cofradia_eff, periodico, fecha_doc, _extraer_gancho_portada(caption, laminas_texto, cofradia_eff), cov_jpg)
            with open(cov_jpg, "rb") as fc:
                subir_archivo_generico_a_drive(fc.read(), folder_id, "portada_reel_cover.jpg", "image/jpeg")
        except Exception as e_cov:
            print(f"   [Aviso portada Reel] {redactar_secretos(str(e_cov))[:140]}")

        with open(out_mp4, "rb") as fm:
            res_drive = subir_video_a_drive(fm.read(), folder_id, nombre_mp4)
        if registro_guion_path:
            import departamento_audiovisual as depto_reg

            depto_reg.actualizar_registro_guion_drive(
                registro_guion_path,
                str(res_drive.get("url") or ""),
                str(res_drive.get("id") or ""),
            )
        estado_final = "PENDIENTE_REVISION" if pendiente_revision else "LISTO"
        actualizar_fila_reel(
            fila, estado_final,
            str(res_drive.get("id", "")), str(res_drive.get("url", "")),
            locucion_txt=texto_loc, extra_json_upd=extra_upd,
        )
        print(f"-> [{estado_final} {modo_eff}] {id_reel} ({dur_mp4_real}s)")


def main() -> None:
    asegurar_pestana_reels()
    if ACCION_REELS in ("preparar_estudios", "preparar_estudio_epoca", "regenerar_epoca"):
        if hasattr(ev, "preparar_estudios_epoca"):
            ev.preparar_estudios_epoca(sheets_svc, SHEET_ID, PESTANA_ESTUDIOS, generar_imagen_ia_gratis, _llamar_hf_space_wan_i2v, descargar_drive_por_id, subir_archivo_generico_a_drive, subir_video_a_drive, solo_epoca=SOLO_EPOCA if ACCION_REELS == "regenerar_epoca" else "")
        return
    generar_portadas_reels_programados()
    if ACCION_REELS == "generar_portadas_programadas":
        return

    resp = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_REELS}'!A1:R"))
    rows = resp.get("values", []) if isinstance(resp, dict) else []
    procesados = 0
    for idx, row in enumerate(rows[1:], start=2):
        if isinstance(row, list) and (str(row[12]) if len(row) > 12 else "").strip().upper() in ("PENDIENTE", "SOLICITADO"):
            try:
                procesar_trabajo(idx, row)
                procesados += 1
            except Exception as e:
                print(f"   [ERROR] Fila {idx}: {redactar_secretos(str(e))[:200]}")
                actualizar_fila_reel(idx, f"ERROR: {redactar_secretos(str(e))[:120]}")
    print(f"-> Fábrica de Reels v5.6 finalizada. Trabajos procesados: {procesados}")


if __name__ == "__main__":
    main()