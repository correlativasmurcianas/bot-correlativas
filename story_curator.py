"""Curador de Historias Dual IG v4.6 (Encuadre Fotográfico Profesional + Tipado Estricto).

Novedades v4.6:
- Restauración íntegra de envolver_texto, elegir_post_y_hora_con_agentes,
  descargar_post_y_caption, redactar_y_verificar_guion_cliffhanger y generar_voz_y_srt.
- Guardas `if sheets_svc is not None:` y protocolo `_SheetsRequest` para Astral ty 1.0.
- Encuadre museo fotográfico para imágenes horizontales (cero esculturas cortadas).
- Detección de saliencia y fallback local OpenCV.
- Cero Any, cero # type: ignore, Python 3.12+, ruff limpio y redactar_secretos.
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
from typing import Protocol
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


class _SheetsRequest(Protocol):
    def execute(self) -> object: ...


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
        except Exception as e:
            print(f"   [story_curator L93] {type(e).__name__}: {str(e)[:60]}")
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


def _sheets_exec(req: _SheetsRequest) -> object:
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
        except Exception as e:
            print(f"   [story_curator L183] {type(e).__name__}: {str(e)[:60]}")
    return "\n".join(lin for lin in lineas if lin)


def cargar_fuente(path: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in (path, FONT_FALLBACK):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception as e:
                print(f"   [story_curator L193] {type(e).__name__}: {str(e)[:60]}")
    return ImageFont.load_default()


def _ancho_texto(
    draw: ImageDraw.ImageDraw,
    texto: str,
    fuente: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> int:
    bbox = draw.textbbox((0, 0), texto, font=fuente)
    return int(round(bbox[2] - bbox[0]))


def envolver_texto(
    draw: ImageDraw.ImageDraw,
    texto: str,
    fuente: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_ancho: int,
    max_lineas: int = 2,
) -> list[str]:
    limpio = re.sub(r"\s+", " ", str(texto or "")).strip()
    if not limpio or max_lineas <= 0:
        return []
    palabras = limpio.split(" ")
    lineas: list[str] = []
    actual = ""
    truncado = False

    for palabra in palabras:
        cand = palabra if not actual else f"{actual} {palabra}"
        if _ancho_texto(draw, cand, fuente) <= max_ancho:
            actual = cand
            continue
        if actual:
            lineas.append(actual)
            if len(lineas) >= max_lineas:
                truncado = True
                actual = ""
                break
            actual = palabra
        else:
            lineas.append(palabra)
            if len(lineas) >= max_lineas:
                truncado = True
                actual = ""
                break
            actual = ""

    if actual and len(lineas) < max_lineas:
        lineas.append(actual)
    elif actual:
        truncado = True

    if truncado and lineas:
        ultima = lineas[-1].rstrip(".,;: ")
        while ultima and _ancho_texto(draw, f"{ultima}…", fuente) > max_ancho:
            partes = ultima.rsplit(" ", 1)
            if len(partes) > 1:
                ultima = partes[0].rstrip(".,;: ")
            else:
                ultima = ultima[:-1].rstrip()
        lineas[-1] = f"{ultima}…" if ultima else "…"

    return lineas[:max_lineas]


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


def _as_int(val: object, default: int = 0) -> int:
    try:
        return int(str(val).strip())
    except (ValueError, TypeError):
        return default


def _meta_graph_get(endpoint: str, params: dict[str, str]) -> dict[str, object]:
    if not META_TOKEN:
        return {}
    ver = str(getattr(meta_api, "GRAPH_VERSION", META_GRAPH_VERSION) or META_GRAPH_VERSION).strip()
    url = f"https://graph.facebook.com/{ver}/{endpoint.lstrip('/')}"
    if not url_publica_segura(url, verificar_dns=False):
        return {}
    try:
        r = requests.get(url, params={**params, "access_token": META_TOKEN}, timeout=25)
        if r.status_code == 200 and r.text.strip().startswith("{"):
            raw: object = r.json()
            if isinstance(raw, dict):
                return {str(k): v for k, v in raw.items()}
    except Exception as e:
        print(f"   [Aviso Graph API] {redactar_secretos(str(e))[:140]}")
    return {}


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
        "Prioriza posts que generen FOLLOWS, DMs ARCHIVO y GUARDADOS.\n"
        f"AUDITORÍA:\n{mapa.get('Resumen ejecutivo', '-')}\nMuro hoy: {json.dumps(posts_hoy, ensure_ascii=False)}\n"
        f"Últimas Stories: {json.dumps(ult_stories, ensure_ascii=False)}\n"
        'SOLO JSON: {"publicar_hoy": true, "motivo": "..."}',
        tarea="clasificar",
        claves_requeridas=("publicar_hoy",),
    )
    if isinstance(dec, dict) and "publicar_hoy" in dec:
        return bool(dec["publicar_hoy"]), str(dec.get("motivo") or "Evaluación estratégica.")
    return True, "Autorizada: sin Story ayer ni hoy."


def _normalizar_hora_hhmm(hora_raw: str, default: str = "20:30") -> str:
    m = re.search(r"(\d{1,2}):(\d{2})", str(hora_raw or "").strip())
    if m is None:
        return default
    hh, mm = int(m.group(1)), int(m.group(2))
    if 0 <= hh <= 23 and 0 <= mm <= 59:
        return f"{hh:02d}:{mm:02d}"
    return default


def elegir_post_y_hora_con_agentes() -> dict[str, str]:
    mapa = _leer_mapa_auditoria()
    hora_default = _normalizar_hora_hhmm(
        mapa.get("Mejor hora Story") or mapa.get("Hora óptima Story") or mapa.get("Hora Story", "20:30"),
        "20:30",
    )
    res_base: dict[str, str] = {
        "post_id": "",
        "hora_es": hora_default,
        "etiqueta_superior": "ARCHIVO HISTÓRICO",
        "estrategia": "RESCATE_ARCHIVO",
    }
    if not META_IG_ID or not META_TOKEN:
        return res_base

    hist_rows = leer_hoja("Historial_Historias_IG")
    ids_usados = {
        str(r[0]).strip()
        for r in hist_rows[1:]
        if len(r) >= 1 and r[0] and not str(r[0]).strip().upper().startswith("FOTO_")
    }

    resp = _meta_graph_get(
        f"{META_IG_ID}/media",
        {
            "fields": "id,caption,media_type,timestamp,permalink,like_count,comments_count",
            "limit": "25",
        },
    )
    data_raw = resp.get("data", [])
    items = data_raw if isinstance(data_raw, list) else []

    candidatos: list[dict[str, object]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("id") or "").strip()
        cap = re.sub(r"\s+", " ", str(item.get("caption") or "")).strip()
        if not pid or len(cap) < 40:
            continue
        likes = _as_int(item.get("like_count"), 0)
        comments = _as_int(item.get("comments_count"), 0)
        candidatos.append(
            {
                "id": pid,
                "usado": pid in ids_usados,
                "tipo": str(item.get("media_type") or ""),
                "timestamp": str(item.get("timestamp") or "")[:10],
                "likes": likes,
                "comments": comments,
                "score": likes + comments * 3,
                "resumen": cap[:180],
            }
        )

    if not candidatos:
        return res_base

    no_usados = [c for c in candidatos if not bool(c["usado"])]
    pool = no_usados if no_usados else candidatos
    pool.sort(key=lambda x: _as_int(x.get("score"), 0), reverse=True)
    seleccion = pool[:10]
    ids_validos = {str(c["id"]) for c in seleccion}

    prompt = (
        "Eres Director de Estrategia de @lascorrelativasmurcianas (Semana Santa de Murcia).\n"
        "Elige el mejor post del muro para rescatar hoy en formato Story vertical 9:16 con gancho hacia el muro.\n"
        f"AUDITORÍA:\n{mapa.get('Resumen ejecutivo', '-')}\n"
        f"Hora sugerida por defecto: {hora_default}\n"
        f"CANDIDATOS:\n{json.dumps(seleccion, ensure_ascii=False)}\n"
        'SOLO JSON: {"post_id":"...","hora_es":"20:30","etiqueta_superior":"ARCHIVO HISTÓRICO","estrategia":"RESCATE_ARCHIVO"}'
    )
    dec = llamar_ia_json(prompt, tarea="estrategia", claves_requeridas=("post_id",))
    if isinstance(dec, dict):
        pid_ia = str(dec.get("post_id") or "").strip()
        if pid_ia in ids_validos:
            eti = _sanear_palabros_murcia(str(dec.get("etiqueta_superior") or "ARCHIVO HISTÓRICO")).strip().upper()[:32]
            est = re.sub(r"\s+", " ", str(dec.get("estrategia") or "RESCATE_ARCHIVO")).strip()[:60]
            return {
                "post_id": pid_ia,
                "hora_es": _normalizar_hora_hhmm(str(dec.get("hora_es") or hora_default), hora_default),
                "etiqueta_superior": eti or "ARCHIVO HISTÓRICO",
                "estrategia": est or "RESCATE_ARCHIVO",
            }

    mejor = seleccion[0]
    return {
        "post_id": str(mejor["id"]),
        "hora_es": hora_default,
        "etiqueta_superior": "ARCHIVO HISTÓRICO",
        "estrategia": "RESCATE_TOP_ENGAGEMENT",
    }


def _formatear_fecha_iso_es(ts_raw: str) -> str:
    txt = str(ts_raw or "").strip()
    if not txt:
        return ""
    try:
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        return dt.astimezone(TZ_ES).strftime("%d/%m/%Y")
    except Exception:
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", txt)
        return f"{m.group(3)}/{m.group(2)}/{m.group(1)}" if m is not None else ""


def descargar_post_y_caption(post_id: str) -> tuple[list[Image.Image], str, str]:
    data = _meta_graph_get(
        post_id,
        {
            "fields": (
                "id,caption,media_type,media_url,thumbnail_url,timestamp,"
                "children{id,media_type,media_url,thumbnail_url}"
            )
        },
    )
    if not data:
        raise RuntimeError(f"No se pudieron obtener datos del post IG {post_id}.")

    caption = str(data.get("caption") or "").strip()
    post_fecha_es = _formatear_fecha_iso_es(str(data.get("timestamp") or ""))

    urls: list[str] = []
    children = data.get("children")
    if isinstance(children, dict):
        ch_data = children.get("data")
        if isinstance(ch_data, list):
            for ch in ch_data[:4]:
                if not isinstance(ch, dict):
                    continue
                mt = str(ch.get("media_type") or "").upper()
                u = str(ch.get("thumbnail_url") if mt == "VIDEO" else (ch.get("media_url") or ch.get("thumbnail_url") or "")).strip()
                if u:
                    urls.append(u)

    if not urls:
        mt_root = str(data.get("media_type") or "").upper()
        u_root = str(
            data.get("thumbnail_url") if mt_root == "VIDEO" else (data.get("media_url") or data.get("thumbnail_url") or "")
        ).strip()
        if u_root:
            urls.append(u_root)

    imagenes: list[Image.Image] = []
    for u in urls[:4]:
        if not url_publica_segura(u, verificar_dns=False):
            continue
        try:
            r = requests.get(u, timeout=25)
            if r.status_code == 200 and len(r.content) > 1000:
                with Image.open(io.BytesIO(r.content)) as raw_im:
                    imagenes.append(raw_im.convert("RGB").copy())
        except Exception as e:
            print(f"   [Aviso descarga lámina IG] {redactar_secretos(str(e))[:120]}")

    if not imagenes:
        raise RuntimeError(f"No se pudieron descargar imágenes válidas del post {post_id}.")
    return imagenes, caption, post_fecha_es


def redactar_y_verificar_guion_cliffhanger(
    caption_post: str, post_fecha_es: str, ahora_es: datetime
) -> dict[str, object]:
    ctx = contexto_temporal_y_liturgico(caption_post, post_fecha_es, ahora_es)
    prompt = (
        "Eres guionista e historiador de @lascorrelativasmurcianas.\n"
        f"{ctx}\n\n"
        f"{LEXICO_MURCIANO_REGLA}\n\n"
        "REGLAS DE RIGOR:\n"
        "- Usa ÚNICAMENTE hechos, nombres y fechas presentes en el texto original. No inventes nada.\n"
        "- Tono sobrio, documental, cercano y sin clichés vacíos.\n"
        "- La locución debe durar entre 18 y 30 segundos (42 a 68 palabras) y cerrar invitando a entrar al muro "
        "para leer la crónica completa y ver el facsímil original.\n\n"
        f"TEXTO ORIGINAL DEL POST:\n{(caption_post or '')[:2600]}\n\n"
        "SOLO JSON:\n"
        '{"titular_historia":"...","subtitulo_historia":"...","locucion":"...",'
        '"datos_pantalla":["...","..."],"profundidad":"CLIFFHANGER"}'
    )
    res = llamar_ia_json(
        prompt,
        tarea="redactar",
        claves_requeridas=("titular_historia", "locucion"),
    )
    if isinstance(res, dict):
        tit = _sanear_palabros_murcia(re.sub(r"[*_#\[\]\"]", "", str(res.get("titular_historia") or "")).strip())
        sub = _sanear_palabros_murcia(re.sub(r"[*_#\[\]\"]", "", str(res.get("subtitulo_historia") or "")).strip())
        loc = _sanear_palabros_murcia(re.sub(r"\s+", " ", str(res.get("locucion") or "")).strip())
        datos_raw = res.get("datos_pantalla")
        datos = (
            [_sanear_palabros_murcia(re.sub(r"\s+", " ", str(d)).strip())[:140] for d in datos_raw if str(d).strip()][:3]
            if isinstance(datos_raw, list)
            else []
        )
        prof = str(res.get("profundidad") or "CLIFFHANGER").strip().upper()
        if prof not in ("BREVE", "CLIFFHANGER", "PROFUNDA"):
            prof = "CLIFFHANGER"
        if tit and len(loc.split()) >= 14:
            return {
                "titular_historia": tit[:64],
                "subtitulo_historia": (sub or "Archivo Histórico de Murcia")[:64],
                "locucion": loc,
                "datos_pantalla": datos if datos else [tit[:120]],
                "profundidad": prof,
            }

    limpio = _sanear_palabros_murcia(re.sub(r"#\w+", "", caption_post or ""))
    limpio = re.sub(r"\s+", " ", limpio).strip()
    frases = [f.strip() for f in re.split(r"(?<=[.!?])\s+", limpio) if len(f.strip()) > 12]
    tit_fb = (frases[0][:58].rstrip(".,;:") if frases else "Hallazgo de archivo")
    dato_fb = (frases[1][:130] if len(frases) > 1 else (frases[0][:130] if frases else "Crónica recuperada del archivo."))
    loc_fb = (
        f"{tit_fb}. {dato_fb} "
        "Tienes la crónica completa y el facsímil original ahora mismo en nuestro muro."
    )
    return {
        "titular_historia": tit_fb,
        "subtitulo_historia": f"Publicación de archivo ({post_fecha_es})" if post_fecha_es else "Archivo Histórico de Murcia",
        "locucion": loc_fb,
        "datos_pantalla": [dato_fb],
        "profundidad": "BREVE",
    }


def _formatear_ts_srt(seg: float) -> str:
    ms_total = max(0, int(round(seg * 1000.0)))
    hh = ms_total // 3_600_000
    mm = (ms_total % 3_600_000) // 60_000
    ss = (ms_total % 60_000) // 1000
    ms = ms_total % 1000
    return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"


def _escribir_srt_desde_cues(cues: list[tuple[float, float, str]], path_srt: str) -> None:
    bloques: list[str] = []
    for idx, (t0, t1, txt) in enumerate(cues, start=1):
        limpio = re.sub(r"\s+", " ", txt).strip()
        if not limpio:
            continue
        t_ini = max(0.0, t0)
        t_fin = max(t_ini + 0.25, t1)
        bloques.append(f"{idx}\n{_formatear_ts_srt(t_ini)} --> {_formatear_ts_srt(t_fin)}\n{limpio}\n")
    with open(path_srt, "w", encoding="utf-8") as f:
        f.write("\n".join(bloques))


def _escribir_srt_desde_texto(texto: str, duracion: float, path_srt: str) -> None:
    palabras = re.sub(r"\s+", " ", texto).strip().split(" ")
    palabras = [p for p in palabras if p]
    if not palabras:
        _escribir_srt_desde_cues([], path_srt)
        return
    trozos: list[str] = []
    actual: list[str] = []
    for p in palabras:
        actual.append(p)
        if len(actual) >= 7 or (len(actual) >= 4 and p.endswith((".", "!", "?", ":", ";"))):
            trozos.append(" ".join(actual))
            actual = []
    if actual:
        trozos.append(" ".join(actual))

    pesos = [max(4, len(t)) for t in trozos]
    total_peso = float(sum(pesos))
    dur_util = max(1.5, duracion - 0.15)
    t_cur = 0.05
    cues: list[tuple[float, float, str]] = []
    for t_txt, peso in zip(trozos, pesos, strict=True):
        seg = dur_util * (float(peso) / total_peso)
        cues.append((t_cur, t_cur + seg, t_txt))
        t_cur += seg
    _escribir_srt_desde_cues(cues, path_srt)


def _medir_duracion_audio(path_audio: str, texto_respaldo: str = "") -> float:
    try:
        r = subprocess.run(
            [
                _bin("ffprobe"), "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", path_audio,
            ],
            check=True, capture_output=True, text=True, timeout=20,
        )
        dur = float(r.stdout.strip())
        if dur > 0.5:
            return dur
    except Exception as e:
        print(f"   [story_curator L723] {type(e).__name__}: {str(e)[:60]}")
    palabras = len(texto_respaldo.split())
    return max(6.0, round(palabras / 2.45, 2))


def _convertir_a_mp3(path_in: str, path_out: str) -> None:
    subprocess.run(
        [_bin("ffmpeg"), "-y", "-i", path_in, "-vn", "-ac", "2", "-ar", "48000", "-b:a", "160k", path_out],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
    )


def _generar_voz_gemini_tts(texto: str, path_voz: str) -> bool:
    if not GEMINI_KEYS or not MODELOS_GEMINI_TTS:
        return False
    with tempfile.TemporaryDirectory() as tmp_tts:
        for key in GEMINI_KEYS:
            for modelo in MODELOS_GEMINI_TTS:
                try:
                    # google-genai >=3 usa API v1 por defecto; Gemini TTS exige v1beta
                    client = genai.Client(api_key=key, http_options={"api_version": "v1beta", "timeout": 60_000})
                    config = types.GenerateContentConfig(
                        response_modalities=["AUDIO"],
                        speech_config=types.SpeechConfig(
                            voice_config=types.VoiceConfig(
                                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")
                            )
                        ),
                    )
                    resp = client.models.generate_content(model=modelo, contents=texto, config=config)
                    cands = getattr(resp, "candidates", None)
                    if not isinstance(cands, list) or not cands:
                        continue
                    content = getattr(cands[0], "content", None)
                    parts = getattr(content, "parts", None) if content is not None else None
                    if not isinstance(parts, list) or not parts:
                        continue
                    inline = getattr(parts[0], "inline_data", None)
                    raw_data = getattr(inline, "data", None) if inline is not None else None
                    mime = str(getattr(inline, "mime_type", "") or "").lower() if inline is not None else ""
                    if raw_data is None:
                        continue
                    audio_bytes = (
                        bytes(raw_data)
                        if isinstance(raw_data, (bytes, bytearray))
                        else base64.b64decode(str(raw_data))
                    )
                    if len(audio_bytes) < 1000:
                        continue

                    if "wav" in mime:
                        raw_p = os.path.join(tmp_tts, "gemini.wav")
                        with open(raw_p, "wb") as f:
                            f.write(audio_bytes)
                    elif "mp3" in mime or "mpeg" in mime:
                        raw_p = os.path.join(tmp_tts, "gemini.mp3")
                        with open(raw_p, "wb") as f:
                            f.write(audio_bytes)
                    elif "ogg" in mime or "opus" in mime:
                        raw_p = os.path.join(tmp_tts, "gemini.ogg")
                        with open(raw_p, "wb") as f:
                            f.write(audio_bytes)
                    else:
                        m_rate = re.search(r"rate=(\d+)", mime)
                        rate = int(m_rate.group(1)) if m_rate is not None else 24000
                        raw_p = os.path.join(tmp_tts, "gemini_pcm.wav")
                        with wave.open(raw_p, "wb") as wf:
                            wf.setnchannels(1)
                            wf.setsampwidth(2)
                            wf.setframerate(rate)
                            wf.writeframes(audio_bytes)

                    _convertir_a_mp3(raw_p, path_voz)
                    if os.path.exists(path_voz) and os.path.getsize(path_voz) > 2000:
                        return True
                except Exception as e:
                    msg_err = redactar_secretos(str(e))
                    print(f"   [Aviso Gemini TTS {modelo}] {msg_err[:120]}")
                    if any(k in msg_err for k in ("INVALID_ARGUMENT", "speechConfig", "Unknown name")):
                        print("   [Gemini TTS] Error de configuración: se aborta el bucle de modelos/claves y se usa edge-tts.")
                        return False
                    if "429" in msg_err or "RESOURCE_EXHAUSTED" in msg_err:
                        break
    return False


async def _generar_voz_edge_tts_async(texto: str, path_voz: str) -> list[tuple[float, float, str]]:
    cues_sent: list[tuple[float, float, str]] = []
    cues_word: list[tuple[float, float, str]] = []
    comm = edge_tts.Communicate(texto, VOZ_NARRACION_RESPALDO, rate="-4%")
    with open(path_voz, "wb") as f_out:
        async for chunk in comm.stream():
            if not isinstance(chunk, dict):
                continue
            ctype = str(chunk.get("type") or "")
            if ctype == "audio":
                data = chunk.get("data")
                if isinstance(data, (bytes, bytearray)):
                    f_out.write(data)
            elif ctype in ("SentenceBoundary", "WordBoundary"):
                txt = str(chunk.get("text") or "").strip()
                off = float(_as_int(chunk.get("offset"), 0)) / 10_000_000.0
                dur = float(_as_int(chunk.get("duration"), 0)) / 10_000_000.0
                if txt and dur > 0.0:
                    if ctype == "SentenceBoundary":
                        cues_sent.append((off, off + dur, txt))
                    else:
                        cues_word.append((off, off + dur, txt))
    if cues_sent:
        return cues_sent
    if not cues_word:
        return []
    agrupadas: list[tuple[float, float, str]] = []
    buf: list[tuple[float, float, str]] = []
    for item in cues_word:
        buf.append(item)
        if len(buf) >= 7:
            agrupadas.append((buf[0][0], buf[-1][1], " ".join(x[2] for x in buf)))
            buf = []
    if buf:
        agrupadas.append((buf[0][0], buf[-1][1], " ".join(x[2] for x in buf)))
    return agrupadas


def generar_voz_y_srt(locucion: str, path_voz: str, path_srt: str) -> float:
    texto = re.sub(r"[*_#`]+", "", str(locucion or ""))
    texto = re.sub(r"\s+", " ", texto).strip()
    if not texto:
        raise RuntimeError("La locución de la Story está vacía.")

    if _generar_voz_gemini_tts(texto, path_voz):
        dur = _medir_duracion_audio(path_voz, texto)
        _escribir_srt_desde_texto(texto, dur, path_srt)
        print(f"   [TTS Story] proveedor=Gemini | dur={dur:.1f}s")
        return max(3.0, dur)

    print("   [TTS Story] Gemini no disponible; usando edge-tts.")
    cues = asyncio.run(_generar_voz_edge_tts_async(texto, path_voz))
    if not os.path.exists(path_voz) or os.path.getsize(path_voz) < 1000:
        raise RuntimeError("No se pudo generar el audio de narración con Gemini TTS ni edge-tts.")
    print("   [TTS Story] proveedor=edge-tts")
    dur = _medir_duracion_audio(path_voz, texto)
    if cues:
        _escribir_srt_desde_cues(cues, path_srt)
    else:
        _escribir_srt_desde_texto(texto, dur, path_srt)
    return max(3.0, dur)


_TTS_SONDA_OK: bool | None = None


def probar_tts_corto(tmp_dir: str) -> bool:
    """Prueba corta de TTS al inicio del turno para no generar una historia sin voz."""
    global _TTS_SONDA_OK
    if _TTS_SONDA_OK is not None:
        return _TTS_SONDA_OK
    try:
        dur = generar_voz_y_srt(
            "Archivo histórico de Murcia.",
            os.path.join(tmp_dir, "tts_sonda.mp3"),
            os.path.join(tmp_dir, "tts_sonda.srt"),
        )
        _TTS_SONDA_OK = dur > 0.1
    except Exception as e:
        print(f"   [TTS Sonda] Fallo: {redactar_secretos(str(e))[:120]}")
        _TTS_SONDA_OK = False
    return _TTS_SONDA_OK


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
            except Exception as e:
                print(f"   [story_curator L890] {type(e).__name__}: {str(e)[:60]}")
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
        except Exception as e:
            print(f"   [story_curator L929] {type(e).__name__}: {str(e)[:60]}")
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
        except Exception as e:
            print(f"   [story_curator L947] {type(e).__name__}: {str(e)[:60]}")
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
            except Exception as e:
                print(f"   [story_curator L964] {type(e).__name__}: {str(e)[:60]}")
    finally:
        try:
            s.close()
        except Exception as e:
            print(f"   [story_curator L969] {type(e).__name__}: {str(e)[:60]}")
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
            pt_raw = r.get("nextPageToken") if isinstance(r, dict) else None
            pt = str(pt_raw) if isinstance(pt_raw, str) and pt_raw else None
            if not pt or len(out) >= 100:
                break
    except Exception as e:
        print(f"   [Aviso listar fototeca] {redactar_secretos(str(e))[:140]}")
    out.sort(key=lambda x: x["nombre"].lower())
    return out


def _normalizar_caja_sujeto(raw_caja: object) -> tuple[float, float, float, float] | None:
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
    try:
        rgb = np.array(img_pil.convert("RGB"))
        h, w = rgb.shape[:2]
        if h < 40 or w < 40:
            return 0.15, 0.20, 0.85, 0.80
        esc = min(1.0, 560.0 / float(max(h, w)))
        small = cv2.resize(rgb, (max(1, int(w * esc)), max(1, int(h * esc))), interpolation=cv2.INTER_AREA)
        sh, sw = small.shape[:2]
        gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
        gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        edge = cv2.GaussianBlur(cv2.magnitude(gx, gy), (0, 0), sigmaX=max(4.0, sw * 0.03))
        edge_n = edge / max(1e-5, float(np.max(edge)))
        lap = cv2.GaussianBlur(np.abs(cv2.Laplacian(gray, cv2.CV_32F, ksize=3)), (0, 0), sigmaX=max(4.0, sw * 0.03))
        lap_n = lap / max(1e-5, float(np.max(lap)))
        yy, xx = np.mgrid[0:sh, 0:sw].astype(np.float32)
        prior = np.exp(-(((xx - sw * 0.50) / (sw * 0.46)) ** 2 + ((yy - sh * 0.48) / (sh * 0.50)) ** 2))
        saliencia = (0.50 * edge_n + 0.35 * lap_n + 0.15 * prior).astype(np.float32)
        ys, xs = np.where(saliencia >= float(np.percentile(saliencia, 76)))
        if len(xs) >= max(20, int(sh * sw * 0.015)):
            y0 = max(0.0, float(np.percentile(ys, 4)) / float(sh) - 0.06)
            y1 = min(1.0, float(np.percentile(ys, 96)) / float(sh) + 0.04)
            x0 = max(0.0, float(np.percentile(xs, 4)) / float(sw) - 0.04)
            x1 = min(1.0, float(np.percentile(xs, 96)) / float(sw) + 0.04)
            if (y1 - y0) >= 0.14 and (x1 - x0) >= 0.14:
                return y0, x0, y1, x1
    except Exception as e:
        print(f"   [story_curator L1059] {type(e).__name__}: {str(e)[:60]}")
    return 0.12, 0.18, 0.88, 0.82


def _analizar_contexto_y_encuadre_vision(
    img_pil: Image.Image,
) -> tuple[str, tuple[float, float, float, float]]:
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
    except Exception as e:
        print(f"   [story_curator L1105] {type(e).__name__}: {str(e)[:60]}")

    caja_final = caja_vis if caja_vis is not None else _detectar_sujeto_saliencia_opencv(img_pil)
    return subtitulo, caja_final


def _recortar_foco_vertical(
    src_rgb: Image.Image,
    target_w: int,
    target_h: int,
    caja_sujeto: tuple[float, float, float, float],
) -> Image.Image:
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
    cx = max(0, min(nw - target_w, int(round((x0 + x1) * 0.5 * nw - target_w * 0.5))))
    cy = max(0, min(nh - target_h, int(round((y0 + (y1 - y0) * 0.44) * nh - target_h * 0.5))))
    return scaled.crop((cx, cy, cx + target_w, cy + target_h))


def _preparar_fondo_atmosferico_museo(src_rgb: Image.Image, caja: tuple[float, float, float, float], W: int = 1080, H: int = 1920) -> Image.Image:
    base = _recortar_foco_vertical(src_rgb, W, H, caja).filter(ImageFilter.GaussianBlur(radius=34))
    arr = np.array(base, dtype=np.float32)
    lum = (0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2])[:, :, None]
    arr = arr * 0.62 + lum * 0.38
    ys = np.arange(H, dtype=np.float32)[:, None]
    dark = np.clip(np.maximum(0.54, np.maximum(np.clip((520.0 - ys) / 520.0, 0.0, 1.0) ** 1.2 * 0.88, np.clip((ys - (H - 580.0)) / 580.0, 0.0, 1.0) ** 1.2 * 0.90)), 0.0, 0.92)[:, :, None]
    return Image.fromarray(np.clip(arr * (1.0 - dark) + np.array([18.0, 10.0, 10.0], dtype=np.float32) * dark, 0, 255).astype(np.uint8))


def _preparar_recorte_museo_horizontal(src_rgb: Image.Image, caja: tuple[float, float, float, float]) -> tuple[Image.Image, int, int, int, int, float, float]:
    rw, rh = src_rgb.size
    ratio_src = rw / max(1, rh)
    y0, x0, y1, x1 = caja
    ancho_suj = max(0.12, x1 - x0)
    cx_norm = (x0 + x1) * 0.5
    cy_norm = y0 + (y1 - y0) * 0.46
    vp_w = 1004
    if ancho_suj <= 0.78 and ratio_src > 1.38:
        vp_ratio = max(1.18, min(ratio_src, max(1.22, ancho_suj * ratio_src * 1.30)))
        vp_h = max(560, min(860, int(round(vp_w / vp_ratio))))
        crop_w, crop_h = min(rw, int(round(rh * vp_ratio))), rh
        ix0 = max(0, min(rw - crop_w, int(round(cx_norm * rw - crop_w * 0.5))))
        recorte = src_rgb.crop((ix0, 0, ix0 + crop_w, crop_h))
        fx_rel = max(0.08, min(0.92, (cx_norm * rw - ix0) / max(1.0, float(crop_w))))
        fy_rel = max(0.08, min(0.92, cy_norm))
    else:
        vp_h = max(500, min(920, int(round(vp_w / max(0.85, ratio_src)))))
        recorte = src_rgb.copy()
        fx_rel, fy_rel = max(0.08, min(0.92, cx_norm)), max(0.08, min(0.92, cy_norm))
    vp_x = (1080 - vp_w) // 2
    vp_y = 435 + (1010 - vp_h) // 2
    return recorte, vp_x, vp_y, vp_w, vp_h, fx_rel, fy_rel


def _preparar_fondo_fullbleed(img_pil: Image.Image) -> Image.Image:
    W, H = 1080, 1920
    src = img_pil.convert("RGB")
    caja = _detectar_sujeto_saliencia_opencv(src)
    if (src.width / max(1, src.height)) >= 1.18:
        fondo = _preparar_fondo_atmosferico_museo(src, caja, W=W, H=H)
        rec_fg, vp_x, vp_y, vp_w, vp_h, _, _ = _preparar_recorte_museo_horizontal(src, caja)
        fondo.paste(rec_fg.resize((vp_w, vp_h), Image.Resampling.LANCZOS), (vp_x, vp_y))
        ImageDraw.Draw(fondo).rectangle([(vp_x - 2, vp_y - 2), (vp_x + vp_w + 2, vp_y + vp_h + 2)], outline=(212, 175, 55), width=2)
        return fondo.convert("RGBA")

    full = _recortar_foco_vertical(src, W, H, caja)
    arr = np.array(full, dtype=np.float32) * np.array([1.0, 0.96, 0.91], dtype=np.float32)
    ys = np.arange(H, dtype=np.float32)[:, None]
    dark = np.clip(np.maximum(np.maximum(np.clip((600.0 - ys) / 600.0, 0.0, 1.0) ** 1.3 * 0.88, np.clip((ys - 1080.0) / 840.0, 0.0, 1.0) ** 1.2 * 0.92), 0.14), 0.0, 0.93)[:, :, None]
    return Image.fromarray(np.clip(arr * (1.0 - dark) + np.array([22.0, 11.0, 10.0], dtype=np.float32) * dark, 0, 255).astype(np.uint8)).convert("RGBA")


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
            draw.rectangle([(sx + i * 132, 1618), (sx + i * 132 + 120, 1623)], fill=((212, 175, 55, 245) if i == slide_idx else (244, 239, 230, 75)))
    return ov


def construir_story_pro_mp4(
    tmp_dir: str, imagenes: list[Image.Image], etiqueta: str, titular: str, subtitulo: str,
    datos_pantalla: list[str], path_voz: str, path_srt: str, dur_voz: float, audio_marcha: str,
    marcha_start: int, out_mp4: str,
) -> None:
    dur_total = min(38.0, max(14.5, dur_voz + 1.8))
    n = len(imagenes)
    trans_dur = 0.45 if n > 1 else 0.0
    dur_clip = max(3.0, (dur_total + (n - 1) * trans_dur) / n)
    frames_clip = int(round(dur_clip * 30))
    clips: list[str] = []
    ffmpeg_bin = _bin("ffmpeg")

    for idx, im in enumerate(imagenes):
        bg_p = os.path.join(tmp_dir, f"st_bg_{idx:02d}.jpg")
        ov_p = os.path.join(tmp_dir, f"st_ov_{idx:02d}.png")
        _preparar_fondo_fullbleed(im).convert("RGB").save(bg_p, quality=94)
        dato_idx = datos_pantalla[idx] if idx < len(datos_pantalla) else (datos_pantalla[-1] if datos_pantalla else "")
        _dibujar_capa_editorial_fullbleed(etiqueta, titular, subtitulo, dato_idx, idx, n).save(ov_p)
        zp = f"z='1.0+0.10*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.45'" if idx % 2 == 0 else f"z='1.10-0.08*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.52'"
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
        params={"buscarArchivo": filename, "folderId": DRIVE_FOLDER_ID or "", **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {})},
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
        rec_fg, vp_x, vp_y, vp_w, vp_h, fx_rel, fy_rel = _preparar_recorte_museo_horizontal(src, caja)
        bg_img = _preparar_fondo_atmosferico_museo(src, caja, W=W, H=H)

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
        subprocess.run(
            [
                _bin("ffmpeg"), "-y",
                "-loop", "1", "-i", bg_path,
                "-i", ov_path,
                "-ss", str(marcha_start), "-i", audio_marcha,
                "-loop", "1", "-i", fg_path,
                "-filter_complex", f"{vf};{af}",
                "-map", "[vout]", "-map", "[aout]",
                "-t", f"{duracion:.2f}", "-r", str(fps),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-maxrate", "2800k", "-bufsize", "5600k",
                "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out_mp4,
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180,
        )
        return out_mp4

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


def main() -> None:
    print("==================================================")
    print("  CURADOR DE HISTORIAS DUAL v4.6 (ENCUADRE MUSEO)")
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
                    tmp_dir, img_pil, audio_marcha, start_sec, out_mp4,
                    subtitulo_contexto=subtitulo, caja_sujeto=caja_sujeto,
                )
                with open(out_mp4, "rb") as f_vid:
                    file_id = str(subir_story_drive(f_vid.read(), nombre_mp4).get("id", ""))
            if not file_id:
                raise RuntimeError("Sin File ID tras subir Story de Fototeca.")

            if sheets_svc is not None:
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
                                    "PROGRAMADO", "", "", "",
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
    if not post_id:
        raise RuntimeError("No hay publicaciones disponibles en Instagram para rescatar en Story.")
    with tempfile.TemporaryDirectory() as tmp_dir:
        imagenes, caption_post, post_fecha_es = descargar_post_y_caption(post_id)
        if not probar_tts_corto(tmp_dir):
            raise RuntimeError("TTS no disponible tras la prueba corta; no se genera la Story.")
        guion = redactar_y_verificar_guion_cliffhanger(caption_post, post_fecha_es, ahora_es)
        path_voz, path_srt = os.path.join(tmp_dir, "voz.mp3"), os.path.join(tmp_dir, "subs.srt")
        dur_voz = generar_voz_y_srt(str(guion["locucion"]), path_voz, path_srt)
        audio_marcha, start_sec = obtener_audio_marcha(tmp_dir)
        nombre_mp4 = f"story_{int(time.time())}.mp4"
        out_mp4 = os.path.join(tmp_dir, nombre_mp4)
        datos_raw = guion["datos_pantalla"]
        datos_lst = [str(x) for x in datos_raw] if isinstance(datos_raw, list) else []
        construir_story_pro_mp4(
            tmp_dir, imagenes, decision_aud.get("etiqueta_superior", "ARCHIVO HISTÓRICO"),
            str(guion["titular_historia"]), str(guion["subtitulo_historia"]), datos_lst,
            path_voz, path_srt, dur_voz, audio_marcha, start_sec, out_mp4,
        )
        with open(out_mp4, "rb") as f:
            file_id = str(subir_story_drive(f.read(), nombre_mp4).get("id", ""))
    if not file_id:
        raise RuntimeError("Sin File ID tras subir Story.")

    if sheets_svc is not None:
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
                            "PROGRAMADO", "", "", "",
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
