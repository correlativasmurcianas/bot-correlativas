"""Especialista unificado de YouTube (Shorts + Documentales 16:9 YPP + Visión + API v3).

Absorbe por completo `youtube_publicador_api.py` (cero duplicación):
- Auditor independiente de 5 agentes con VISIÓN REAL (Grid 3x3 16:9 + Collage Top/Peor)
  y caché de miniaturas por URL para no duplicar descargas.
- Ahorro del 97% de cuota YouTube Data API v3: usa `channels.list` + `playlistItems.list`
  + `videos.list` (3 unidades vs 101+ de `search.list`), con respaldo a `search.list`.
- Seguimiento YPP real: horas públicas 365d (objetivo 4.000 h), suscriptores totales
  (objetivo 1.000) y views de Shorts 90d (objetivo 10 M), preservando las claves 90d previas.
- OAuth auto-refresh real (evita expiración cada 60 min).
- Radar de Tendencias propio (`YOUTUBE_SHORTS` y `YOUTUBE_LONG`).
- Sincronización Google Sheets (`Metricas_YT`, `Auditoria_YT`, `Feedback_YT_Auto`,
  `Historial_Auditoria_YT`) vía `SheetsClienteSeguro`.
- Puente `videoteca_clips` -> documental 16:9 (8-15 min YPP) con normalización FFmpeg
  (1080p30, fondo difuminado para clips verticales, audio 48kHz estéreo / `anullsrc`),
  capítulos `00:00`, `.srt`, ducking `sidechaincompress`, `normalize=0`, `alimiter` y -14 LUFS.
- Publicación oficial YouTube Data API v3 (resumable 8 MiB + miniatura + captions `.srt`
  + comentario UTM + sanitización anti-400) SOLO tras `Aceptar` en Telegram con sello
  SHA-256 (`exigir_hash=True`) y derechos monetizables verificados.

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore), ruff y tests_sistema.py.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agentes_especialistas_plataforma import (
    BanditHorariosPlataforma,
    PiezaBaseFuente,
    _construir_collage_desde_bytes,
    calcular_ucb_subformatos,
    construir_grid_3x3_bytes,
    descargar_miniatura_segura_bytes,
    evaluar_y_enviar_a_telegram,
    resumen_horarios_plataforma,
)
from ecosistema_contratos import (
    CTAS_POR_PLATAFORMA,
    HttpTransportProtocol,
    LLMRouterProtocol,
    Plataforma,
    UrllibJsonTransport,
    abrir_url_segura,
    construir_prompt_fuente_cerrada,
    crear_router_ia_comite,
    derechos_permite_video_monetizable,
    escribir_json_atomico,
    hash_estable,
    inicializar_db_ecosistema,
    redactar_secretos,
    utc_now_iso,
)
from radar_tendencias_y_visual_qa import (
    escanear_tendencias_plataforma,
    obtener_tendencias_cache,
    validar_voz_y_guion_humano,
)
from sheets_drive_seguro import SheetsClienteSeguro
from telegram_aprobacion_hub import (
    TelegramAprobacionHub,
    listar_aprobadas_en_ventana,
    marcar_publicada,
)

DURACION_MIN_DOC_S = 480.0   # 8 minutos (habilita mid-roll ads en YPP)
DURACION_MAX_DOC_S = 900.0   # 15 minutos
DURACION_MAX_SHORT_S = 59.5
META_YPP_HORAS_365D = 4000.0
META_YPP_SUBS = 1000
META_YPP_SHORTS_90D = 10_000_000
MAX_TAGS_CHARS_YT = 480  # Límite estricto YouTube Data API v3: 500 chars combinados.

YT_DATA_API_BASE = "https://www.googleapis.com/youtube/v3"
YT_ANALYTICS_API_BASE = "https://youtubeanalytics.googleapis.com/v2"
_EXT_VIDEO_VALIDAS: frozenset[str] = frozenset({".mp4", ".mov", ".webm"})
_EXT_IMG_VALIDAS: frozenset[str] = frozenset({".jpg", ".jpeg", ".png", ".webp"})

CABECERAS_METRICAS_YT: list[str] = [
    "video_id", "published_at", "formato", "titulo", "views", "watch_minutes",
    "avg_view_duration_s", "avg_view_pct", "subscribers_gained", "likes",
    "shares", "comments", "score_yt", "datos_parciales",
]

CABECERAS_FEEDBACK_YT: list[str] = [
    "Fecha_ISO", "Horas_90d", "Progreso_YPP_Pct", "Subs_90d",
    "Formato_Lider", "Mejores_Horarios_Shorts_JSON", "Mejores_Horarios_Long_JSON",
    "Temas_Documentales_JSON", "Diagnostico",
]

CABECERAS_HIST_YT: list[str] = [
    "Fecha", "Horas_90d", "Progreso_YPP_Pct", "Subs_90d", "Videos_Analizados",
    "Nota_Salud", "Nota_Miniaturas_Grid", "Formato_Lider",
]


@dataclass(frozen=True, slots=True)
class CapituloVideo:
    """Segmento 16:9 verificado que compone un documental largo."""

    titulo: str
    ruta_mp4: str
    duracion_s: float
    cofradia_o_tema: str
    fuente: str = ""
    derechos_video: str = "DOMINIO_PUBLICO_OK"


@dataclass(frozen=True, slots=True)
class MetricaVideoYT:
    """Métricas reales de un vídeo o Short de YouTube."""

    video_id: str
    titulo: str
    es_short: bool
    timestamp_iso: str
    views: int
    watch_minutes: float
    avg_view_duration_s: float
    avg_view_pct: float
    subscribers_gained: int
    likes: int
    shares: int
    comments: int
    datos_parciales: bool
    thumbnail_url: str = ""

    def score_yt(self) -> float:
        if self.views <= 0:
            return 0.0
        subs_1k = (self.subscribers_gained * 1000.0) / max(100, self.views)
        shares_1k = (self.shares * 1000.0) / max(100, self.views)
        return round(
            (self.avg_view_pct * 0.65)
            + (subs_1k * 4.5)
            + (shares_1k * 2.5)
            + (math.log10(max(1, self.views) + 10.0) * 14.0),
            2,
        )

    def recompensa_normalizada_0_1(self) -> float:
        return max(0.0, min(self.score_yt() / 130.0, 1.0))

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["score_yt"] = self.score_yt()
        return data


def _formatear_mmss(segundos: float) -> str:
    total = max(0, int(segundos))
    mins, segs = divmod(total, 60)
    return f"{mins:02d}:{segs:02d}"


def _formatear_srt_ts(segundos: float) -> str:
    ms_total = max(0, int(round(segundos * 1000.0)))
    horas, resto = divmod(ms_total, 3_600_000)
    mins, resto = divmod(resto, 60_000)
    segs, ms = divmod(resto, 1000)
    return f"{horas:02d}:{mins:02d}:{segs:02d},{ms:03d}"


def _sanitizar_texto_yt(texto: str) -> str:
    """Evita HTTP 400 invalidDescription/invalidTitle por caracteres `<` o `>`."""
    return str(texto or "").replace("<", "‹").replace(">", "›")


def _limpiar_titulo_yt(texto: str, max_len: int = 96) -> str:
    limpio = re.sub(r"\s+", " ", _sanitizar_texto_yt(texto)).strip()
    if len(limpio) <= max_len:
        return limpio
    corte = limpio[: max_len - 1].rsplit(" ", 1)[0].rstrip(" ,.;:")
    return (corte if len(corte) >= 20 else limpio[: max_len - 1]) + "…"


def _limpiar_tags_youtube(tags_raw: object) -> list[str]:
    """Limpia hashtags y respeta el tope combinado de 500 caracteres de YouTube API v3."""
    if not isinstance(tags_raw, list):
        return ["Murcia", "Salzillo", "Semana Santa"]
    salida: list[str] = []
    vistos: set[str] = set()
    chars_acum = 0
    for raw in tags_raw:
        limpio = re.sub(r"\s+", " ", _sanitizar_texto_yt(str(raw)).lstrip("#")).strip()[:30]
        if not limpio:
            continue
        clave = limpio.lower()
        if clave in vistos:
            continue
        # YouTube cuenta comillas alrededor de tags con espacios y comas separadoras.
        coste = len(limpio) + (2 if " " in limpio else 0) + (1 if salida else 0)
        if chars_acum + coste > MAX_TAGS_CHARS_YT:
            break
        vistos.add(clave)
        salida.append(limpio)
        chars_acum += coste
        if len(salida) >= 15:
            break
    return salida or ["Murcia", "Salzillo", "Semana Santa"]


def _parsear_ts(ts: str) -> datetime:
    norm = ts.strip()
    if norm.endswith("Z"):
        norm = norm[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(norm)
    except ValueError:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _extraer_float(val: object) -> float:
    if isinstance(val, bool):
        return float(int(val))
    if isinstance(val, (int, float)):
        return float(val)
    try:
        return float(str(val or 0).replace(",", "."))
    except ValueError:
        return 0.0


def _parsear_duracion_iso8601(dur_str: str) -> float:
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", dur_str.strip(), re.IGNORECASE)
    if m is None:
        return 0.0
    return float(int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0))


def _ruta_archivo_local_segura(ruta_raw: str, extensiones: frozenset[str]) -> str:
    txt = str(ruta_raw or "").strip()
    if not txt or "://" in txt or "\x00" in txt or "\n" in txt or "\r" in txt:
        return ""
    p = Path(txt)
    if ".." in p.parts or p.suffix.lower() not in extensiones:
        return ""
    return str(p) if p.is_file() else ""


def _ruta_video_local_segura(ruta_raw: str) -> str:
    return _ruta_archivo_local_segura(ruta_raw, _EXT_VIDEO_VALIDAS)


def _extraer_mejor_thumbnail(snip: dict[str, object]) -> str:
    thumbs = snip.get("thumbnails")
    if not isinstance(thumbs, dict):
        return ""
    for tk in ("maxres", "standard", "high", "medium", "default"):
        tobj = thumbs.get(tk)
        if isinstance(tobj, dict):
            url = str(tobj.get("url") or "").strip()
            if url.startswith("https://"):
                return url
    return ""


def _obtener_access_token_oauth_yt() -> str:
    """Devuelve access token válido refrescando vía OAuth si existen client/secret/refresh."""
    cid = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    csec = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    rtok = os.environ.get("YOUTUBE_OAUTH_REFRESH_TOKEN", "").strip()
    if cid and csec and rtok:
        payload = urllib.parse.urlencode(
            {
                "client_id": cid,
                "client_secret": csec,
                "refresh_token": rtok,
                "grant_type": "refresh_token",
            }
        ).encode("utf-8")
        req = urllib.request.Request(  # noqa: S310
            "https://oauth2.googleapis.com/token",
            data=payload,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
            method="POST",
        )
        try:
            with abrir_url_segura(
                req,
                timeout_s=15.0,
                verificar_dns=True,
                permitir_redirects=False,
            ) as resp:
                raw = resp.read(65536).decode("utf-8", errors="replace")
                dec: object = json.loads(raw) if raw.strip() else {}
                if isinstance(dec, dict) and isinstance(dec.get("access_token"), str):
                    return str(dec["access_token"]).strip()
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError) as exc:
            print(f"   [YT OAuth Refresh] Error: {redactar_secretos(str(exc))[:140]}")
    return os.environ.get("YOUTUBE_OAUTH_ACCESS_TOKEN", "").strip()


# =============================================================================
# 1. CLIENTE YOUTUBE DATA v3 + ANALYTICS v2 + AUDITOR 5 AGENTES CON VISIÓN
# =============================================================================


class YouTubeMetricsClient:
    """Cliente de lectura eficiente YouTube Data API v3 (3 unidades) + Analytics API v2."""

    def __init__(
        self,
        oauth_access_token: str,
        transport: HttpTransportProtocol | None = None,
    ) -> None:
        self._token = oauth_access_token.strip()
        self._transport: HttpTransportProtocol = transport or UrllibJsonTransport()

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    def obtener_stats_canal(self) -> dict[str, object]:
        """Obtiene playlist de subidas y contadores globales reales (1 unidad de cuota)."""
        resp = self._transport.get_json(
            f"{YT_DATA_API_BASE}/channels",
            {"part": "contentDetails,statistics", "mine": "true"},
            headers=self._headers(),
        )
        if resp["status"] == 0 or resp["status"] >= 400:
            return {}
        items = resp["body"].get("items")
        if not isinstance(items, list) or not items or not isinstance(items[0], dict):
            return {}
        ch = items[0]
        cd = ch.get("contentDetails")
        rel = cd.get("relatedPlaylists") if isinstance(cd, dict) else None
        uploads_id = str(rel.get("uploads") or "").strip() if isinstance(rel, dict) else ""
        st = ch.get("statistics")
        st_d = st if isinstance(st, dict) else {}
        return {
            "uploads_playlist_id": uploads_id,
            "subscriber_count": int(_extraer_float(st_d.get("subscriberCount"))),
            "view_count": int(_extraer_float(st_d.get("viewCount"))),
            "video_count": int(_extraer_float(st_d.get("videoCount"))),
        }

    def _listar_ids_via_playlist_uploads(
        self, uploads_playlist_id: str, max_results: int
    ) -> tuple[list[str], dict[str, dict[str, str]]]:
        resp = self._transport.get_json(
            f"{YT_DATA_API_BASE}/playlistItems",
            {
                "part": "snippet,contentDetails",
                "playlistId": uploads_playlist_id,
                "maxResults": str(max(1, min(max_results, 50))),
            },
            headers=self._headers(),
        )
        if resp["status"] == 0 or resp["status"] >= 400:
            return [], {}
        items = resp["body"].get("items")
        if not isinstance(items, list):
            return [], {}
        ids: list[str] = []
        meta_por_id: dict[str, dict[str, str]] = {}
        for it in items:
            if not isinstance(it, dict):
                continue
            cd = it.get("contentDetails")
            snip = it.get("snippet")
            if not isinstance(snip, dict):
                continue
            vid = str(cd.get("videoId") or "") if isinstance(cd, dict) else ""
            if not vid:
                res_id = snip.get("resourceId")
                vid = str(res_id.get("videoId") or "") if isinstance(res_id, dict) else ""
            if not vid:
                continue
            ids.append(vid)
            meta_por_id[vid] = {
                "title": str(snip.get("title") or ""),
                "publishedAt": str(
                    (cd.get("videoPublishedAt") if isinstance(cd, dict) else "")
                    or snip.get("publishedAt")
                    or utc_now_iso()
                ),
                "thumbnail_url": _extraer_mejor_thumbnail({str(k): v for k, v in snip.items()}),
            }
        return ids, meta_por_id

    def _listar_ids_via_search_fallback(
        self, max_results: int
    ) -> tuple[list[str], dict[str, dict[str, str]]]:
        """Fallback de 100 unidades solo si `channels/playlistItems` no están disponibles."""
        resp = self._transport.get_json(
            f"{YT_DATA_API_BASE}/search",
            {
                "part": "snippet",
                "forMine": "true",
                "type": "video",
                "order": "date",
                "maxResults": str(max(1, min(max_results, 50))),
            },
            headers=self._headers(),
        )
        if resp["status"] == 0 or resp["status"] >= 400:
            raise RuntimeError(f"Error YT Data API ({resp['status']}): {redactar_secretos(str(resp['body']))}")
        items = resp["body"].get("items")
        if not isinstance(items, list):
            return [], {}
        ids: list[str] = []
        meta_por_id: dict[str, dict[str, str]] = {}
        for it in items:
            if not isinstance(it, dict):
                continue
            id_obj = it.get("id")
            vid = str(id_obj.get("videoId") or "") if isinstance(id_obj, dict) else ""
            snip = it.get("snippet")
            if not vid or not isinstance(snip, dict):
                continue
            ids.append(vid)
            meta_por_id[vid] = {
                "title": str(snip.get("title") or ""),
                "publishedAt": str(snip.get("publishedAt") or utc_now_iso()),
                "thumbnail_url": _extraer_mejor_thumbnail({str(k): v for k, v in snip.items()}),
            }
        return ids, meta_por_id

    def listar_videos_canal(
        self,
        max_results: int = 25,
        *,
        uploads_playlist_id: str = "",
    ) -> list[dict[str, object]]:
        ids: list[str] = []
        meta_por_id: dict[str, dict[str, str]] = {}

        playlist_id = uploads_playlist_id.strip()
        if not playlist_id:
            ch_stats = self.obtener_stats_canal()
            playlist_id = str(ch_stats.get("uploads_playlist_id") or "").strip()

        if playlist_id:
            ids, meta_por_id = self._listar_ids_via_playlist_uploads(playlist_id, max_results)
        if not ids:
            ids, meta_por_id = self._listar_ids_via_search_fallback(max_results)
        if not ids:
            return []

        det = self._transport.get_json(
            f"{YT_DATA_API_BASE}/videos",
            {"part": "snippet,contentDetails,statistics", "id": ",".join(ids[:50])},
            headers=self._headers(),
        )
        det_items = det["body"].get("items") if 0 < det["status"] < 400 else []
        salida: list[dict[str, object]] = []
        for d in det_items if isinstance(det_items, list) else []:
            if not isinstance(d, dict):
                continue
            vid = str(d.get("id") or "")
            cd = d.get("contentDetails")
            st = d.get("statistics")
            sn = d.get("snippet")
            dur_iso = str(cd.get("duration") or "PT0S") if isinstance(cd, dict) else "PT0S"
            dur_s = _parsear_duracion_iso8601(dur_iso)
            base_m = meta_por_id.get(vid, {})
            thumb_det = _extraer_mejor_thumbnail({str(k): v for k, v in sn.items()}) if isinstance(sn, dict) else ""
            title_ok = (str(sn.get("title") or "") if isinstance(sn, dict) else "") or base_m.get("title", vid)
            salida.append(
                {
                    "video_id": vid,
                    "title": title_ok,
                    "publishedAt": base_m.get("publishedAt", utc_now_iso()),
                    "thumbnail_url": thumb_det or base_m.get("thumbnail_url", ""),
                    "duracion_s": dur_s,
                    "es_short": dur_s <= 60.0 or "#shorts" in title_ok.lower(),
                    "statistics": st if isinstance(st, dict) else {},
                }
            )
        return salida

    def consultar_analytics_canal_90d(self, ahora_utc: datetime | None = None) -> dict[str, dict[str, float]]:
        ref = (ahora_utc or datetime.now(timezone.utc)).date()
        inicio = (ref - timedelta(days=90)).isoformat()
        fin = ref.isoformat()
        resp = self._transport.get_json(
            f"{YT_ANALYTICS_API_BASE}/reports",
            {
                "ids": "channel==MINE",
                "startDate": inicio,
                "endDate": fin,
                "dimensions": "video",
                "metrics": "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained,likes,shares,comments",
                "maxResults": "50",
                "sort": "-views",
            },
            headers=self._headers(),
        )
        por_video: dict[str, dict[str, float]] = {}
        if resp["status"] == 0 or resp["status"] >= 400:
            return por_video
        rows = resp["body"].get("rows")
        if not isinstance(rows, list):
            return por_video
        for r in rows:
            if not isinstance(r, list) or len(r) < 9:
                continue
            vid = str(r[0] or "")
            if not vid:
                continue
            por_video[vid] = {
                "views": _extraer_float(r[1]),
                "watch_minutes": _extraer_float(r[2]),
                "avg_view_duration_s": _extraer_float(r[3]),
                "avg_view_pct": _extraer_float(r[4]),
                "subscribers_gained": _extraer_float(r[5]),
                "likes": _extraer_float(r[6]),
                "shares": _extraer_float(r[7]),
                "comments": _extraer_float(r[8]),
            }
        return por_video

    def consultar_analytics_ypp_365d(self, ahora_utc: datetime | None = None) -> dict[str, float]:
        """Consulta el agregado oficial de 365 días para YPP (4.000 h)."""
        ref = (ahora_utc or datetime.now(timezone.utc)).date()
        inicio = (ref - timedelta(days=365)).isoformat()
        fin = ref.isoformat()
        resp = self._transport.get_json(
            f"{YT_ANALYTICS_API_BASE}/reports",
            {
                "ids": "channel==MINE",
                "startDate": inicio,
                "endDate": fin,
                "metrics": "views,estimatedMinutesWatched,subscribersGained",
            },
            headers=self._headers(),
        )
        if resp["status"] == 0 or resp["status"] >= 400:
            return {}
        rows = resp["body"].get("rows")
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], list) or len(rows[0]) < 3:
            return {}
        return {
            "views_365d": _extraer_float(rows[0][0]),
            "watch_minutes_365d": _extraer_float(rows[0][1]),
            "subs_gained_365d": _extraer_float(rows[0][2]),
        }


def _llamar_agente_yt(
    router: LLMRouterProtocol | None,
    etiqueta: str,
    prompt_sis: str,
    bloques_ext: list[tuple[str, str, int]],
    esquema: str,
    *,
    img_jpg: bytes = b"",
    tarea: str = "auditar",
    max_tokens: int = 750,
    claves_req: tuple[str, ...] = (),
) -> dict[str, object] | None:
    if router is None:
        return None
    prompt_usr = construir_prompt_fuente_cerrada(
        "Evalúa estrictamente con los datos suministrados. Cero invención.",
        bloques_ext,
        esquema,
    )
    try:
        if img_jpg and hasattr(router, "analizar_imagen_json"):
            fn_img = getattr(router, "analizar_imagen_json", None)
            if callable(fn_img):
                res_i: object = fn_img(
                    img_jpg,
                    "image/jpeg",
                    f"{prompt_sis}\n\n{prompt_usr}",
                    max_seg=70,
                    max_tokens=max_tokens,
                    tarea=tarea,
                    nivel_razonamiento="LOW",
                    claves_requeridas=claves_req,
                )
                if isinstance(res_i, dict):
                    print(f"   ✓ [{etiqueta}] con VISIÓN REAL")
                    return {str(k): v for k, v in res_i.items()}
        res = router.generar_json(prompt_sis, prompt_usr, tarea=tarea, max_tokens=max_tokens)
        if isinstance(res, dict) and res:
            print(f"   ✓ [{etiqueta}]")
            return res
    except Exception as exc:
        print(f"   ⚠️ [{etiqueta}] {redactar_secretos(str(exc))[:100]}")
    return None


def _guardar_yt_en_sheets(
    auditoria: dict[str, object],
    metricas: list[MetricaVideoYT],
    *,
    cliente: SheetsClienteSeguro | None = None,
) -> bool:
    cli = cliente if cliente is not None else SheetsClienteSeguro.desde_entorno()
    if cli is None:
        return False
    try:
        filas_m: list[list[object]] = [
            [
                m.video_id, m.timestamp_iso, "SHORT" if m.es_short else "LONG_16_9",
                m.titulo[:120], m.views, m.watch_minutes, m.avg_view_duration_s,
                m.avg_view_pct, m.subscribers_gained, m.likes, m.shares, m.comments,
                m.score_yt(), "SI" if m.datos_parciales else "NO",
            ]
            for m in metricas
        ]
        cli.upsert_por_clave("Metricas_YT", CABECERAS_METRICAS_YT, filas_m, col_clave=0)

        ag1 = auditoria.get("agente_1_ypp")
        ag2 = auditoria.get("agente_2_top_peor")
        ag3 = auditoria.get("agente_3_estratega")
        ag5 = auditoria.get("agente_5_miniaturas")
        d1 = ag1 if isinstance(ag1, dict) else {}
        d2 = ag2 if isinstance(ag2, dict) else {}
        d3 = ag3 if isinstance(ag3, dict) else {}
        d5 = ag5 if isinstance(ag5, dict) else {}

        cab_aud = ["Metrica / Seccion", "Valor", "Detalle", "Extra"]
        filas_aud: list[list[object]] = [
            [
                "AUDITORÍA YOUTUBE v2 (5 AGENTES + VISIÓN)",
                auditoria.get("fecha_iso", ""),
                "YPP 4000h (365d) / Subs",
                f"{auditoria.get('ypp_horas_4000_pct_365d', auditoria.get('progreso_ypp_4000h_pct', 0))}% · Subs {auditoria.get('suscriptores_totales_canal', 0)}/{META_YPP_SUBS}",
            ],
            [
                "Horas vistas 90d",
                auditoria.get("horas_visualizacion_90d", 0),
                "Horas 365d / Shorts 90d",
                f"{auditoria.get('horas_visualizacion_365d', 0)}h · {auditoria.get('shorts_views_90d', 0)} views Shorts",
            ],
            [
                "Formato Líder",
                auditoria.get("formato_lider", "-"),
                "Notas Salud / Miniaturas",
                f"{d1.get('nota_salud', '-')}/10 · Grid {d5.get('nota_escaparate', '-')}/10",
            ],
            [
                "Horarios Shorts (ES)",
                json.dumps(auditoria.get("mejores_horarios_shorts", []), ensure_ascii=False),
                "Horarios Long 16:9 (ES)",
                json.dumps(auditoria.get("mejores_horarios_long", []), ensure_ascii=False),
            ],
            ["AGENTE 1 — YPP y Retención", d1.get("cuello_botella", ""), "Plan retención", d1.get("plan_retencion", "")],
            ["AGENTE 2 — Top vs Peores (VISIÓN)", d2.get("por_que_funcionan_top", ""), "Por qué fallan peores", d2.get("por_que_fallan_peores", "")],
            [
                "AGENTE 3 — Estratega + Tendencias",
                d3.get("diagnostico", auditoria.get("diagnostico", "")),
                "Temas documentales",
                json.dumps(d3.get("temas_documentales_sugeridos", []), ensure_ascii=False),
            ],
            ["AGENTE 5 — Miniaturas 16:9 Grid (VISIÓN)", d5.get("diagnostico_grid", ""), "Ajuste CTR", d5.get("ajuste_miniaturas", "")],
        ]
        cli.upsert_por_clave("Auditoria_YT", cab_aud, filas_aud, col_clave=0)

        cli.upsert_por_clave(
            "Feedback_YT_Auto",
            CABECERAS_FEEDBACK_YT,
            [
                [
                    str(auditoria.get("fecha_iso", ""))[:10],
                    auditoria.get("horas_visualizacion_90d", 0),
                    auditoria.get("progreso_ypp_4000h_pct", 0),
                    auditoria.get("suscriptores_ganados_90d", 0),
                    auditoria.get("formato_lider", "-"),
                    json.dumps(auditoria.get("mejores_horarios_shorts", []), ensure_ascii=False),
                    json.dumps(auditoria.get("mejores_horarios_long", []), ensure_ascii=False),
                    json.dumps(d3.get("temas_documentales_sugeridos", []), ensure_ascii=False),
                    str(auditoria.get("diagnostico", ""))[:500],
                ]
            ],
            col_clave=0,
        )

        cli.upsert_por_clave(
            "Historial_Auditoria_YT",
            CABECERAS_HIST_YT,
            [
                [
                    str(auditoria.get("fecha_iso", ""))[:10],
                    auditoria.get("horas_visualizacion_90d", 0),
                    auditoria.get("progreso_ypp_4000h_pct", 0),
                    auditoria.get("suscriptores_ganados_90d", 0),
                    len(metricas),
                    d1.get("nota_salud", "-"),
                    d5.get("nota_escaparate", "-"),
                    auditoria.get("formato_lider", "-"),
                ]
            ],
            col_clave=0,
        )
        return True
    except Exception as exc:
        print(f"   [Aviso Sheets YT] {redactar_secretos(str(exc))[:140]}")
        return False


def ejecutar_auditoria_youtube(
    db_path: Path,
    salida_dir: Path,
    oauth_access_token: str,
    *,
    transport: HttpTransportProtocol | None = None,
    llm_router: LLMRouterProtocol | None = None,
    ahora_utc: datetime | None = None,
    escanear_tendencias: bool = False,
    sincronizar_sheets: bool = False,
) -> dict[str, object]:
    """Auditor independiente YouTube con visión real, tendencias y progreso YPP 90d/365d."""
    t0 = time.time()
    ref = ahora_utc or datetime.now(timezone.utc)
    corte_madurez = ref - timedelta(hours=48)
    conn = inicializar_db_ecosistema(db_path)
    try:
        cliente = YouTubeMetricsClient(oauth_access_token, transport=transport)
        ch_stats = cliente.obtener_stats_canal()
        uploads_id = str(ch_stats.get("uploads_playlist_id") or "")
        subs_totales = int(ch_stats.get("subscriber_count") or 0) if isinstance(ch_stats.get("subscriber_count"), (int, float)) else 0

        videos = cliente.listar_videos_canal(max_results=30, uploads_playlist_id=uploads_id)
        analytics = cliente.consultar_analytics_canal_90d(ahora_utc=ref)
        ypp_365 = cliente.consultar_analytics_ypp_365d(ahora_utc=ref)

        bandit_shorts = BanditHorariosPlataforma(conn, Plataforma.YOUTUBE_SHORTS)
        bandit_long = BanditHorariosPlataforma(conn, Plataforma.YOUTUBE_LONG)

        metricas: list[MetricaVideoYT] = []
        por_fmt: dict[str, list[float]] = {}

        for v in videos:
            vid = str(v["video_id"])
            an = analytics.get(vid, {})
            st = v.get("statistics")
            st_d = st if isinstance(st, dict) else {}
            es_short = bool(v.get("es_short"))
            ts_iso = str(v.get("publishedAt") or utc_now_iso())
            dt_pub = _parsear_ts(ts_iso)
            parcial = dt_pub > corte_madurez

            views = int(an.get("views") or _extraer_float(st_d.get("viewCount")))
            m = MetricaVideoYT(
                video_id=vid,
                titulo=str(v.get("title") or ""),
                es_short=es_short,
                timestamp_iso=ts_iso,
                views=views,
                watch_minutes=round(float(an.get("watch_minutes") or 0.0), 1),
                avg_view_duration_s=round(float(an.get("avg_view_duration_s") or 0.0), 1),
                avg_view_pct=round(float(an.get("avg_view_pct") or 0.0), 1),
                subscribers_gained=int(an.get("subscribers_gained") or 0),
                likes=int(an.get("likes") or _extraer_float(st_d.get("likeCount"))),
                shares=int(an.get("shares") or 0),
                comments=int(an.get("comments") or _extraer_float(st_d.get("commentCount"))),
                datos_parciales=parcial,
                thumbnail_url=str(v.get("thumbnail_url") or ""),
            )
            metricas.append(m)
            if not parcial:
                tag_fmt = "YT_SHORTS" if es_short else "YT_LONG_16_9"
                por_fmt.setdefault(tag_fmt, []).append(m.score_yt())
                if es_short:
                    bandit_shorts.registrar_recompensa_slot(dt_pub, m.recompensa_normalizada_0_1())
                else:
                    bandit_long.registrar_recompensa_slot(dt_pub, m.recompensa_normalizada_0_1())

        horas_vistas_90d = round(sum(m.watch_minutes for m in metricas) / 60.0, 2)
        horas_vistas_365d = round(
            float(ypp_365.get("watch_minutes_365d", 0.0)) / 60.0, 2
        ) if ypp_365 else horas_vistas_90d
        shorts_views_90d = sum(m.views for m in metricas if m.es_short)
        subs_90d = sum(m.subscribers_gained for m in metricas)
        ranking_ucb = calcular_ucb_subformatos(por_fmt)
        formato_lider = str(ranking_ucb[0]["subformato"]) if ranking_ucb else "YT_LONG_16_9"

        tend_s = (
            escanear_tendencias_plataforma(conn, Plataforma.YOUTUBE_SHORTS, max_videos_vistos=2, sincronizar_sheets=sincronizar_sheets)
            if escanear_tendencias
            else obtener_tendencias_cache(conn, Plataforma.YOUTUBE_SHORTS)
        )
        tend_l = (
            escanear_tendencias_plataforma(conn, Plataforma.YOUTUBE_LONG, max_videos_vistos=1, sincronizar_sheets=sincronizar_sheets)
            if escanear_tendencias
            else obtener_tendencias_cache(conn, Plataforma.YOUTUBE_LONG)
        )

        # Miniaturas reales con caché por URL para no repetir descargas.
        ordenados = sorted(metricas, key=lambda x: x.score_yt(), reverse=True)
        top_3 = ordenados[:3]
        peores_3 = ordenados[-3:] if len(ordenados) >= 6 else ordenados[-2:]
        thumbs_top: list[tuple[bytes, str]] = []
        thumbs_peor: list[tuple[bytes, str]] = []
        grid_imgs: list[bytes] = []
        cache_thumbs: dict[str, bytes] = {}
        if transport is None:
            def _bajar_cacheado(u: str) -> bytes:
                if not u:
                    return b""
                if u not in cache_thumbs:
                    cache_thumbs[u] = descargar_miniatura_segura_bytes(u)
                return cache_thumbs[u]

            for idx, vm in enumerate(top_3):
                thumbs_top.append((_bajar_cacheado(vm.thumbnail_url), f"TOP#{idx + 1} V:{vm.views} {vm.avg_view_pct}%"))
            for idx, vm in enumerate(peores_3):
                thumbs_peor.append((_bajar_cacheado(vm.thumbnail_url), f"PEOR#{idx + 1} V:{vm.views} {vm.avg_view_pct}%"))
            for vm in metricas[:9]:
                b_t = _bajar_cacheado(vm.thumbnail_url)
                if b_t:
                    grid_imgs.append(b_t)
        collage_jpg, n_col = _construir_collage_desde_bytes(thumbs_top, thumbs_peor)
        grid_jpg, n_grid = construir_grid_3x3_bytes(grid_imgs, proporcion="16:9")

        router = llm_router if llm_router is not None else crear_router_ia_comite()
        pct_ypp_90 = round(min(100.0, (horas_vistas_90d / META_YPP_HORAS_365D) * 100.0), 2)
        pct_ypp_365 = round(min(100.0, (horas_vistas_365d / META_YPP_HORAS_365D) * 100.0), 2)
        pct_ypp_subs = round(min(100.0, (subs_totales / float(META_YPP_SUBS)) * 100.0), 2)
        pct_ypp_shorts = round(min(100.0, (shorts_views_90d / float(META_YPP_SHORTS_90D)) * 100.0), 3)

        ctx_ypp = json.dumps(
            {
                "horas_90d": horas_vistas_90d,
                "horas_365d": horas_vistas_365d,
                "ypp_horas_pct_365d": pct_ypp_365,
                "shorts_views_90d": shorts_views_90d,
                "ypp_shorts_pct_90d": pct_ypp_shorts,
                "subs_90d": subs_90d,
                "subs_totales": subs_totales,
                "ypp_subs_pct": pct_ypp_subs,
                "ranking_ucb": ranking_ucb,
            },
            ensure_ascii=False,
        )
        with ThreadPoolExecutor(max_workers=3) as ex:
            f1 = ex.submit(
                _llamar_agente_yt,
                router,
                "YT Agente 1 (YPP + Retención)",
                "Eres Analista Senior de YouTube Analytics (Shorts + Documentales 8-15 min YPP).",
                [("METRICAS_YPP", ctx_ypp, 1400)],
                'SOLO JSON: {"nota_salud":7,"cuello_botella":"...","plan_retencion":"..."}',
            )
            f2 = ex.submit(
                _llamar_agente_yt,
                router,
                "YT Agente 2 (Top vs Peores)",
                "Eres Editor de CTR y Retención YouTube. Evalúa el collage Top 3 (arriba) vs Peores 3 (abajo).",
                [("VIDEOS", json.dumps([m.to_dict() for m in top_3 + peores_3], ensure_ascii=False), 2000)],
                'SOLO JSON: {"por_que_funcionan_top":"...","por_que_fallan_peores":"..."}',
                img_jpg=(collage_jpg if n_col >= 2 else b""),
            )
            f5 = ex.submit(
                _llamar_agente_yt,
                router,
                "YT Agente 5 (Miniaturas 16:9 Grid)",
                "Eres Director de Miniaturas YouTube (Grid 3x3 16:9). Juzga CTR móvil, contraste, texto <=4 palabras e identidad Murcia.",
                [("CONTEO", f"miniaturas={n_grid}", 100)],
                'SOLO JSON: {"nota_escaparate":7,"diagnostico_grid":"...","ajuste_miniaturas":"..."}',
                img_jpg=(grid_jpg if n_grid >= 3 else b""),
            )
            r1 = f1.result() or {"nota_salud": 7, "cuello_botella": f"Acumulado {horas_vistas_365d}h/4000h YPP (365d).", "plan_retencion": "Agrupar episodios en documentales 8-15 min."}
            r2 = f2.result() or {"por_que_funcionan_top": "Curiosidad concreta + retención inicial.", "por_que_fallan_peores": "Miniatura débil o ritmo lento."}
            r5 = f5.result() or {"nota_escaparate": "-", "diagnostico_grid": "Sin miniaturas suficientes.", "ajuste_miniaturas": "Año grande + rostro/paso + contraste."}

        raw_vv_s = tend_s.get("videos_vistos")
        raw_vv_l = tend_l.get("videos_vistos")
        tend_txt = json.dumps(
            {
                "shorts": raw_vv_s[:2] if isinstance(raw_vv_s, list) else [],
                "long": raw_vv_l[:1] if isinstance(raw_vv_l, list) else [],
            },
            ensure_ascii=False,
        )[:1100]
        r3 = _llamar_agente_yt(
            router,
            "YT Agente 3 (Estratega Jefe + Tendencias)",
            "Eres Estratega Jefe de YouTube (@lascorrelativasmurcianas) para crecer en Shorts y YPP 16:9.",
            [
                ("AGENTES", json.dumps({"ag1": r1, "ag2": r2, "ag5": r5}, ensure_ascii=False), 2000),
                ("TENDENCIAS_REALES", tend_txt, 1100),
            ],
            'SOLO JSON: {"diagnostico":"...","temas_documentales_sugeridos":["..."],"idea_modo_yt_nuevo":"..."}',
            tarea="estrategia",
            max_tokens=700,
        ) or {
            "diagnostico": (
                f"Acumulado 90d: {horas_vistas_90d} h vistas (+{subs_90d} subs) · "
                f"365d YPP: {horas_vistas_365d} h/4.000 h ({pct_ypp_365}%) y {subs_totales}/{META_YPP_SUBS} subs. "
                "Agrupar crónicas temáticas de 8-15 min para acelerar horas de visualización."
            ),
            "temas_documentales_sugeridos": [],
        }

        auditoria: dict[str, object] = {
            "fecha_iso": utc_now_iso(),
            "tiempo_s": round(time.time() - t0, 1),
            "horas_visualizacion_90d": horas_vistas_90d,
            "horas_visualizacion_365d": horas_vistas_365d,
            "progreso_ypp_4000h_pct": pct_ypp_90,
            "ypp_horas_4000_pct_365d": pct_ypp_365,
            "suscriptores_ganados_90d": subs_90d,
            "suscriptores_totales_canal": subs_totales,
            "ypp_subs_1000_pct": pct_ypp_subs,
            "shorts_views_90d": shorts_views_90d,
            "ypp_shorts_10m_pct_90d": pct_ypp_shorts,
            "formato_lider": formato_lider,
            "ranking_ucb_formatos": ranking_ucb,
            "mejores_horarios_shorts": resumen_horarios_plataforma(conn, Plataforma.YOUTUBE_SHORTS),
            "mejores_horarios_long": resumen_horarios_plataforma(conn, Plataforma.YOUTUBE_LONG),
            "grid_3x3_count": n_grid,
            "collage_count": n_col,
            "agente_1_ypp": r1,
            "agente_2_top_peor": r2,
            "agente_3_estratega": r3,
            "agente_5_miniaturas": r5,
            "diagnostico": str(r3.get("diagnostico") or ""),
            "videos": [m.to_dict() for m in metricas],
        }
        if sincronizar_sheets:
            auditoria["sync_sheets_ok"] = _guardar_yt_en_sheets(auditoria, metricas)
        escribir_json_atomico(salida_dir / "yt_auditoria.json", auditoria)
        return auditoria
    finally:
        conn.close()


# =============================================================================
# 2. PREPARACIÓN DE SHORTS (<60s) Y DOCUMENTALES LARGOS 16:9 (8–15 MIN YPP)
# =============================================================================


def preparar_short_youtube(
    conn: sqlite3.Connection,
    pieza: PiezaBaseFuente,
    *,
    tg_hub: TelegramAprobacionHub | None = None,
    llm_router: LLMRouterProtocol | None = None,
) -> dict[str, object]:
    """Valida <60s, derechos monetizables, aplica voz humana/tendencias y envía a Telegram."""
    if not pieza.es_video or pieza.duracion_s <= 0 or pieza.duracion_s >= 60.0:
        return {
            "aprobada_por_auditor": False,
            "motivo_rechazo": f"YouTube Short requiere duración (0, 60) s; recibida: {pieza.duracion_s:.1f}s.",
        }
    if not derechos_permite_video_monetizable(pieza.derechos_uso):
        return {
            "aprobada_por_auditor": False,
            "motivo_rechazo": f"Derechos no monetizables para YouTube Short: {pieza.derechos_uso}.",
        }
    res = evaluar_y_enviar_a_telegram(conn, pieza, Plataforma.YOUTUBE_SHORTS, llm_router=llm_router)
    if tg_hub is not None and bool(res.get("encolada_telegram")):
        tg_hub.enviar_pendientes_revision(max_envios=1)
    return res


def cargar_capitulos_desde_videoteca(
    conn: sqlite3.Connection,
    *,
    cofradia_key: str = "",
    limite: int = 80,
) -> list[CapituloVideo]:
    """Recupera clips locales monetizables desde `videoteca_clips` excluyendo `PENDIENTE_PERMISO`."""
    cof_clean = cofradia_key.strip().lower()
    lim_ok = max(1, min(limite, 200))
    if cof_clean:
        rows = conn.execute(
            """
            SELECT c.inicio_s, c.fin_s, c.cofradia_key, c.anio_verificado,
                   c.paso_o_lugar, c.ruta_mp4, c.estado,
                   v.fuente, v.derechos_video
            FROM videoteca_clips c
            JOIN videoteca_indice v ON v.video_key = c.video_key
            WHERE c.estado IN ('PENDIENTE_REVISION', 'APROBADO', 'LISTO')
              AND UPPER(COALESCE(v.derechos_video, '')) NOT LIKE '%PENDIENTE_PERMISO%'
              AND UPPER(COALESCE(v.derechos_video, '')) NOT LIKE '%SOLO_ARCHIVO%'
              AND c.cofradia_key = ?
            ORDER BY CASE WHEN c.anio_verificado = '' THEN 1 ELSE 0 END ASC,
                     c.anio_verificado ASC,
                     c.calidad_score DESC
            LIMIT ?
            """,
            (cof_clean, lim_ok),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT c.inicio_s, c.fin_s, c.cofradia_key, c.anio_verificado,
                   c.paso_o_lugar, c.ruta_mp4, c.estado,
                   v.fuente, v.derechos_video
            FROM videoteca_clips c
            JOIN videoteca_indice v ON v.video_key = c.video_key
            WHERE c.estado IN ('PENDIENTE_REVISION', 'APROBADO', 'LISTO')
              AND UPPER(COALESCE(v.derechos_video, '')) NOT LIKE '%PENDIENTE_PERMISO%'
              AND UPPER(COALESCE(v.derechos_video, '')) NOT LIKE '%SOLO_ARCHIVO%'
            ORDER BY CASE WHEN c.anio_verificado = '' THEN 1 ELSE 0 END ASC,
                     c.anio_verificado ASC,
                     c.calidad_score DESC
            LIMIT ?
            """,
            (lim_ok,),
        ).fetchall()

    capitulos: list[CapituloVideo] = []
    for r in rows:
        derechos = str(r["derechos_video"] or "")
        if not derechos_permite_video_monetizable(derechos):
            continue
        ruta_ok = _ruta_video_local_segura(str(r["ruta_mp4"] or ""))
        if not ruta_ok:
            continue
        dur = max(0.0, float(r["fin_s"] or 0.0) - float(r["inicio_s"] or 0.0))
        if dur < 10.0:
            continue
        anio = str(r["anio_verificado"] or "").strip()
        paso = str(r["paso_o_lugar"] or r["cofradia_key"] or "Murcia").strip()
        titulo = f"{paso} ({anio})" if anio else paso
        capitulos.append(
            CapituloVideo(
                titulo=titulo[:75],
                ruta_mp4=ruta_ok,
                duracion_s=round(dur, 2),
                cofradia_o_tema=str(r["cofradia_key"] or "otros"),
                fuente=str(r["fuente"] or ""),
                derechos_video=derechos,
            )
        )
    return capitulos


def seleccionar_capitulos_documental(
    candidatos: list[CapituloVideo],
    duracion_min_s: float = DURACION_MIN_DOC_S,
    duracion_max_s: float = DURACION_MAX_DOC_S,
) -> list[CapituloVideo]:
    validos = [
        c
        for c in candidatos
        if c.duracion_s >= 10.0
        and c.ruta_mp4.strip()
        and derechos_permite_video_monetizable(c.derechos_video)
    ]
    elegidos: list[CapituloVideo] = []
    acumulado = 0.0
    for cap in validos:
        if acumulado + cap.duracion_s > duracion_max_s:
            continue
        elegidos.append(cap)
        acumulado += cap.duracion_s
        if acumulado >= duracion_min_s and len(elegidos) >= 3:
            break
    if acumulado < duracion_min_s or len(elegidos) < 3:
        raise ValueError(
            f"Material insuficiente para documental 8-15 min: {len(elegidos)} capítulos / {acumulado:.1f}s."
        )
    return elegidos


def generar_capitulos_youtube(capitulos: list[CapituloVideo]) -> str:
    if len(capitulos) < 3:
        raise ValueError("YouTube exige al menos 3 capítulos para indexar la barra.")
    lineas: list[str] = []
    cursor = 0.0
    for idx, cap in enumerate(capitulos):
        if cap.duracion_s < 10.0:
            raise ValueError(f"Capítulo '{cap.titulo}' dura <10s ({cap.duracion_s:.1f}s).")
        tit_limpio = re.sub(r"\s+", " ", _sanitizar_texto_yt(cap.titulo)).strip()
        etiqueta = f"Introducción: {tit_limpio}" if idx == 0 else tit_limpio
        lineas.append(f"{_formatear_mmss(cursor)} {etiqueta[:75]}")
        cursor += cap.duracion_s
    return "\n".join(lineas)


def escribir_srt_capitulos(capitulos: list[CapituloVideo], salida_srt: Path) -> Path:
    salida_srt.parent.mkdir(parents=True, exist_ok=True)
    bloques: list[str] = []
    cursor = 0.0
    for idx, cap in enumerate(capitulos, start=1):
        t_ini = _formatear_srt_ts(cursor + 0.5)
        t_fin = _formatear_srt_ts(min(cursor + 4.5, cursor + cap.duracion_s - 0.5))
        bloques.append(f"{idx}\n{t_ini} --> {t_fin}\n{cap.titulo}\n")
        cursor += cap.duracion_s
    salida_srt.write_text("\n".join(bloques), encoding="utf-8")
    return salida_srt


def _clip_tiene_audio(ruta_mp4: Path) -> bool:
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin is None or not ruta_mp4.is_file():
        return False
    try:
        pr = subprocess.run(
            [ffprobe_bin, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(ruta_mp4)],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        return pr.returncode == 0 and "audio" in (pr.stdout or "").lower()
    except (subprocess.TimeoutExpired, OSError):
        return False


def normalizar_capitulo_16_9(
    cap: CapituloVideo,
    salida_mp4: Path,
) -> CapituloVideo | None:
    """Normaliza un clip cualquiera (vertical/B&N/mudo) a 1920x1080@30fps + 48kHz estéreo."""
    ffmpeg_bin = shutil.which("ffmpeg")
    ruta_in = _ruta_video_local_segura(cap.ruta_mp4)
    if ffmpeg_bin is None or not ruta_in:
        return None
    salida_mp4.parent.mkdir(parents=True, exist_ok=True)
    tiene_audio = _clip_tiene_audio(Path(ruta_in))
    vf = (
        "split=2[bg][fg];"
        "[bg]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,boxblur=20:10[bgb];"
        "[fg]scale=1920:1080:force_original_aspect_ratio=decrease[fgb];"
        "[bgb][fgb]overlay=(W-w)/2:(H-h)/2,fps=30,format=yuv420p,setsar=1[vout]"
    )
    cmd: list[str] = [ffmpeg_bin, "-y", "-i", ruta_in]
    if not tiene_audio:
        cmd.extend(["-f", "lavfi", "-t", f"{cap.duracion_s:.2f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"])
    cmd.extend(
        [
            "-filter_complex", vf,
            "-map", "[vout]",
            "-map", "0:a:0" if tiene_audio else "1:a:0",
            "-t", f"{cap.duracion_s:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", str(salida_mp4),
        ]
    )
    try:
        pr = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=240)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if pr.returncode != 0 or not salida_mp4.is_file() or salida_mp4.stat().st_size < 10_000:
        return None
    return CapituloVideo(
        titulo=cap.titulo,
        ruta_mp4=str(salida_mp4),
        duracion_s=cap.duracion_s,
        cofradia_o_tema=cap.cofradia_o_tema,
        fuente=cap.fuente,
        derechos_video=cap.derechos_video,
    )


def escribir_lista_concat_ffmpeg(capitulos: list[CapituloVideo], ruta_lista: Path) -> Path:
    ruta_lista.parent.mkdir(parents=True, exist_ok=True)
    lineas: list[str] = []
    for cap in capitulos:
        ruta_limpia = str(cap.ruta_mp4).replace("\n", "").replace("\r", "").replace("\x00", "")
        p = Path(ruta_limpia)
        if ".." in p.parts:
            raise ValueError(f"Ruta inválida en concat FFmpeg: {ruta_limpia}")
        lineas.append(f"file '{ruta_limpia.replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'")
    ruta_lista.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return ruta_lista


def construir_cmd_documental_16_9(
    ruta_lista_concat: Path,
    salida_mp4: Path,
    banda_sonora_mp3: Path | None = None,
    volumen_musica: float = 0.22,
) -> tuple[str, ...]:
    """Ensambla documental 1080p con ducking real `sidechaincompress`, normalize=0, alimiter y -14 LUFS."""
    if banda_sonora_mp3 is not None:
        filtro_complex = (
            "[0:a]asplit=2[vo_sc][vo_mix];"
            f"[1:a]aloop=loop=-1:size=2000000000,volume={volumen_musica:.2f}[bgm];"
            "[bgm][vo_sc]sidechaincompress=threshold=0.03:ratio=6:attack=40:release=400[bgm_duck];"
            "[vo_mix][bgm_duck]amix=inputs=2:duration=first:dropout_transition=3:normalize=0,"
            "loudnorm=I=-14:TP=-1.5:LRA=11,alimiter=limit=0.891:attack=5:release=50:level=0[aout]"
        )
        return (
            "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(ruta_lista_concat),
            "-i", str(banda_sonora_mp3), "-filter_complex", filtro_complex,
            "-map", "0:v:0", "-map", "[aout]", "-c:v", "libx264", "-preset", "medium",
            "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            "-ar", "48000", "-movflags", "+faststart", str(salida_mp4),
        )
    return (
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(ruta_lista_concat),
        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11,alimiter=limit=0.891:attack=5:release=50:level=0",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(salida_mp4),
    )


def _extraer_miniatura_documental_jpg(video_mp4: Path, salida_jpg: Path, ts_s: float = 3.0) -> str:
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin is None or not video_mp4.is_file():
        return ""
    salida_jpg.parent.mkdir(parents=True, exist_ok=True)
    try:
        pr = subprocess.run(
            [
                ffmpeg_bin, "-y", "-ss", f"{max(0.0, ts_s):.2f}", "-i", str(video_mp4),
                "-frames:v", "1", "-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720",
                "-q:v", "3", str(salida_jpg),
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        if pr.returncode == 0 and salida_jpg.is_file() and salida_jpg.stat().st_size > 5000:
            return str(salida_jpg)
    except (subprocess.TimeoutExpired, OSError):
        return ""
    return ""


def preparar_documental_largo_y_enviar_telegram(
    conn: sqlite3.Connection,
    titulo_documental: str,
    sinopsis: str,
    candidatos: list[CapituloVideo],
    salida_dir: Path,
    *,
    slug: str = "doc_murcia",
    enlace_catalogo: str = "",
    banda_sonora_mp3: Path | None = None,
    ejecutar_ffmpeg: bool = False,
    tg_hub: TelegramAprobacionHub | None = None,
    llm_router: LLMRouterProtocol | None = None,
) -> dict[str, object]:
    """Ensambla documental 8-15 min (normalizando clips), valida voz humana y envía a Telegram."""
    elegidos = seleccionar_capitulos_documental(candidatos)
    capitulos_ts = generar_capitulos_youtube(elegidos)
    dur_total = round(sum(c.duracion_s for c in elegidos), 2)

    elegidos_concat = elegidos
    norm_dir = salida_dir / f"{slug}_norm"
    if ejecutar_ffmpeg and shutil.which("ffmpeg") is not None:
        normalizados: list[CapituloVideo] = []
        for idx, cap in enumerate(elegidos):
            cap_n = normalizar_capitulo_16_9(cap, norm_dir / f"cap_{idx:02d}.mp4")
            if cap_n is not None:
                normalizados.append(cap_n)
        if len(normalizados) == len(elegidos):
            elegidos_concat = normalizados

    lista_concat = escribir_lista_concat_ffmpeg(elegidos_concat, salida_dir / f"{slug}_concat.txt")
    srt_path = escribir_srt_capitulos(elegidos, salida_dir / f"{slug}_capitulos.srt")
    salida_mp4 = salida_dir / f"{slug}_16_9.mp4"
    thumb_path = ""
    cmd_ffmpeg = construir_cmd_documental_16_9(
        lista_concat, salida_mp4, banda_sonora_mp3=banda_sonora_mp3
    )
    if ejecutar_ffmpeg and shutil.which("ffmpeg") is not None:
        try:
            proc = subprocess.run(cmd_ffmpeg, capture_output=True, text=True, check=False, timeout=600)
        except (subprocess.TimeoutExpired, OSError) as exc_ff:
            raise RuntimeError(f"Error ejecutando FFmpeg documental 16:9: {exc_ff}") from exc_ff
        if proc.returncode != 0:
            raise RuntimeError(f"Error ensamblando documental 16:9: {(proc.stderr or '')[-400:]}")
        thumb_path = _extraer_miniatura_documental_jpg(salida_mp4, salida_dir / f"{slug}_thumb.jpg")

    sinopsis_limpia, _, _ = validar_voz_y_guion_humano(sinopsis, contexto="youtube_long")
    fuentes_txt = "\n".join(f"- {c.titulo}: {c.fuente}" for c in elegidos if c.fuente.strip())
    temas = ", ".join(sorted({c.cofradia_o_tema for c in elegidos if c.cofradia_o_tema.strip()}))
    cuerpo_base = "\n\n".join(
        b
        for b in (
            sinopsis_limpia.strip(),
            f"Capítulos:\n{capitulos_ts}",
            CTAS_POR_PLATAFORMA[Plataforma.YOUTUBE_LONG],
            f"Fuentes consultadas:\n{fuentes_txt}" if fuentes_txt else "",
        )
        if b
    )

    pieza = PiezaBaseFuente(
        origen_id=f"YTDOC_{hash_estable(slug + '|' + capitulos_ts, 10)}",
        origen_pestana="youtube_documentales",
        titulo=_limpiar_titulo_yt(titulo_documental, max_len=98),
        cofradia_o_tema=temas[:80] or "Semana Santa de Murcia",
        fecha_doc="Documental Archivo",
        fuente_documental="Hemeroteca y Archivo de Murcia",
        texto_base=cuerpo_base,
        derechos_uso="DOMINIO_PUBLICO_OK",
        es_video=True,
        duracion_s=dur_total,
        preview_url=str(salida_mp4),
        url_catalogo=enlace_catalogo,
    )
    res_tg = evaluar_y_enviar_a_telegram(conn, pieza, Plataforma.YOUTUBE_LONG, llm_router=llm_router)
    res_tg["duracion_total_s"] = dur_total
    res_tg["capitulos_timestamps"] = capitulos_ts
    res_tg["archivo_srt"] = str(srt_path)
    res_tg["video_salida"] = str(salida_mp4)
    if thumb_path:
        res_tg["thumbnail_path"] = thumb_path
    res_tg["comando_ffmpeg"] = list(cmd_ffmpeg)

    if bool(res_tg.get("encolada_telegram")):
        aid = str(res_tg["aprobacion_id"])
        row = conn.execute(
            "SELECT payload_json FROM telegram_aprobaciones WHERE aprobacion_id = ?",
            (aid,),
        ).fetchone()
        if row is not None:
            try:
                dec: object = json.loads(str(row["payload_json"] or "{}"))
                pd = {str(k): v for k, v in dec.items()} if isinstance(dec, dict) else {}
            except json.JSONDecodeError:
                pd = {}
            pd["video_salida"] = str(salida_mp4)
            pd["archivo_srt"] = str(srt_path)
            if thumb_path:
                pd["thumbnail_path"] = thumb_path
            conn.execute(
                "UPDATE telegram_aprobaciones SET payload_json = ? WHERE aprobacion_id = ?",
                (json.dumps(pd, ensure_ascii=False), aid),
            )
            conn.commit()

    if tg_hub is not None and bool(res_tg.get("encolada_telegram")):
        tg_hub.enviar_pendientes_revision(max_envios=1)
    return res_tg


# =============================================================================
# 3. PUBLICADOR UNIFICADO YOUTUBE DATA API v3 (absorbe youtube_publicador_api.py)
# =============================================================================


def _construir_servicio_youtube_oauth() -> object | None:
    cid = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    csec = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    rtok = os.environ.get("YOUTUBE_OAUTH_REFRESH_TOKEN", "").strip()
    if not (cid and csec and rtok):
        return None
    if importlib.util.find_spec("google.oauth2.credentials") is None or importlib.util.find_spec("googleapiclient.discovery") is None:
        return None
    try:
        creds_mod = importlib.import_module("google.oauth2.credentials")
        disc_mod = importlib.import_module("googleapiclient.discovery")
        creds_cls = getattr(creds_mod, "Credentials", None)
        build_fn = getattr(disc_mod, "build", None)
        if not callable(creds_cls) or not callable(build_fn):
            return None
        creds = creds_cls(
            token=None,
            refresh_token=rtok,
            token_uri="https://oauth2.googleapis.com/token",  # noqa: S106
            client_id=cid,
            client_secret=csec,
            scopes=[
                "https://www.googleapis.com/auth/youtube.upload",
                "https://www.googleapis.com/auth/youtube.force-ssl",
            ],
        )
        return build_fn("youtube", "v3", credentials=creds, cache_discovery=False)
    except Exception as exc:
        print(f"   [YT OAuth Client] Error: {redactar_secretos(str(exc))[:140]}")
        return None


def publicar_aprobadas_youtube(
    conn: sqlite3.Connection,
    *,
    dry_run: bool = False,
    tg_hub: TelegramAprobacionHub | None = None,
    ahora_utc: datetime | None = None,
    exigir_hash: bool = True,
) -> list[dict[str, object]]:
    """Sube Shorts o Documentales Largos + miniatura + `.srt` + UTM SOLO tras `Aceptar`."""
    if tg_hub is not None:
        tg_hub.sincronizar_respuestas_telegram()

    pendientes = listar_aprobadas_en_ventana(
        conn, Plataforma.YOUTUBE_SHORTS.value, ahora_utc=ahora_utc, exigir_hash=exigir_hash
    ) + listar_aprobadas_en_ventana(
        conn, Plataforma.YOUTUBE_LONG.value, ahora_utc=ahora_utc, exigir_hash=exigir_hash
    )
    if not pendientes:
        return []

    privacy_def = os.environ.get("YOUTUBE_PRIVACY_DEFAULT", "private").strip().lower()
    if privacy_def not in ("private", "unlisted", "public"):
        privacy_def = "private"
    if privacy_def != "private":
        print("   [Aviso YT OAuth] Si la app OAuth aún no está verificada por Google, YouTube forzará 'private'.")

    yt_svc = None if dry_run else _construir_servicio_youtube_oauth()
    resultados: list[dict[str, object]] = []

    for item in pendientes:
        aid = str(item["aprobacion_id"])
        derechos = str(item.get("derechos_uso") or "")
        if not derechos_permite_video_monetizable(derechos):
            resultados.append(
                {
                    "aprobacion_id": aid,
                    "estado": "bloqueado",
                    "motivo": f"Derechos no monetizables para YouTube: {derechos}",
                }
            )
            continue

        payload = item.get("payload")
        pd = {str(k): v for k, v in payload.items()} if isinstance(payload, dict) else {}
        titulo = _limpiar_titulo_yt(str(pd.get("titulo") or item.get("titulo") or ""), max_len=100)
        desc = _sanitizar_texto_yt(str(pd.get("copy_completo") or pd.get("descripcion") or ""))[:4900]
        video_path = _ruta_video_local_segura(str(pd.get("video_salida") or item.get("preview_url") or ""))
        thumb_path = _ruta_archivo_local_segura(str(pd.get("thumbnail_path") or ""), _EXT_IMG_VALIDAS)
        srt_raw = str(pd.get("archivo_srt") or "").strip()
        srt_ok = bool(srt_raw and ".." not in Path(srt_raw).parts and Path(srt_raw).suffix.lower() == ".srt" and Path(srt_raw).is_file())
        tags = _limpiar_tags_youtube(pd.get("hashtags"))

        if dry_run:
            resultados.append({"aprobacion_id": aid, "estado": "dry_run_listo", "privacy": privacy_def})
            continue
        if yt_svc is None or not video_path:
            resultados.append(
                {
                    "aprobacion_id": aid,
                    "estado": "bloqueado",
                    "motivo": "Falta OAuth YouTube o archivo MP4 local válido.",
                }
            )
            continue

        try:
            http_mod = importlib.import_module("googleapiclient.http")
            media_cls = getattr(http_mod, "MediaFileUpload", None)
            if not callable(media_cls):
                raise RuntimeError("MediaFileUpload no disponible.")
            media = media_cls(video_path, mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
            videos_fn = getattr(yt_svc, "videos", None)
            if not callable(videos_fn):
                raise RuntimeError("Cliente YouTube sin método videos().")
            ins_fn = getattr(videos_fn(), "insert", None)
            if not callable(ins_fn):
                raise RuntimeError("Cliente YouTube videos() sin insert().")
            req = ins_fn(
                part="snippet,status",
                body={
                    "snippet": {
                        "title": titulo,
                        "description": desc,
                        "tags": tags,
                        "categoryId": "27",
                        "defaultLanguage": "es",
                        "defaultAudioLanguage": "es",
                    },
                    "status": {"privacyStatus": privacy_def, "selfDeclaredMadeForKids": False},
                },
                media_body=media,
            )
            next_chunk_fn = getattr(req, "next_chunk", None)
            if not callable(next_chunk_fn):
                raise RuntimeError("Upload request sin next_chunk().")
            resp_up: object = None
            while resp_up is None:
                _, resp_up = next_chunk_fn()

            vid_id = str(resp_up.get("id") or "") if isinstance(resp_up, dict) else ""
            if not vid_id:
                resultados.append({"aprobacion_id": aid, "estado": "error", "error": "YouTube API no devolvió videoId."})
                continue
            url_yt = f"https://www.youtube.com/watch?v={vid_id}"

            # Miniatura personalizada (clave para CTR en documentales 16:9).
            thumbnail_ok = False
            if thumb_path:
                try:
                    thumbs_fn = getattr(yt_svc, "thumbnails", None)
                    if callable(thumbs_fn):
                        t_set = getattr(thumbs_fn(), "set", None)
                        if callable(t_set):
                            mime_t = "image/png" if thumb_path.lower().endswith(".png") else "image/jpeg"
                            t_media = media_cls(thumb_path, mimetype=mime_t, resumable=False)
                            t_req = t_set(videoId=vid_id, media_body=t_media)
                            t_exec = getattr(t_req, "execute", None)
                            if callable(t_exec):
                                t_exec()
                                thumbnail_ok = True
                except Exception as exc_t:
                    print(f"   [YT Thumbnail] No subida en {vid_id}: {redactar_secretos(str(exc_t))[:120]}")

            # Subida automática de subtítulos .srt (si existen).
            captions_ok = False
            if srt_ok:
                try:
                    captions_fn = getattr(yt_svc, "captions", None)
                    if callable(captions_fn):
                        c_ins = getattr(captions_fn(), "insert", None)
                        if callable(c_ins):
                            srt_media = media_cls(srt_raw, mimetype="application/x-subrip", resumable=False)
                            c_req = c_ins(
                                part="snippet",
                                body={
                                    "snippet": {
                                        "videoId": vid_id,
                                        "language": "es",
                                        "name": "Español",
                                        "isDraft": False,
                                    }
                                },
                                media_body=srt_media,
                            )
                            c_exec = getattr(c_req, "execute", None)
                            if callable(c_exec):
                                c_exec()
                                captions_ok = True
                except Exception as exc_c:
                    print(f"   [YT Captions] No subidos en {vid_id}: {redactar_secretos(str(exc_c))[:120]}")

            # Comentario inicial con enlace UTM.
            comment_ok = False
            url_utm = str(pd.get("url_utm") or "")
            if url_utm:
                try:
                    ct_fn = getattr(yt_svc, "commentThreads", None)
                    if callable(ct_fn):
                        ct_ins = getattr(ct_fn(), "insert", None)
                        if callable(ct_ins):
                            ct_req = ct_ins(
                                part="snippet",
                                body={
                                    "snippet": {
                                        "videoId": vid_id,
                                        "topLevelComment": {
                                            "snippet": {
                                                "textOriginal": _sanitizar_texto_yt(
                                                    f"Expediente documental, archivo digital y mecenazgo: {url_utm}"
                                                )
                                            }
                                        },
                                    }
                                },
                            )
                            ct_exec = getattr(ct_req, "execute", None)
                            if callable(ct_exec):
                                ct_exec()
                                comment_ok = True
                except Exception as exc_cm:
                    print(f"   [YT Comment] No publicado en {vid_id}: {redactar_secretos(str(exc_cm))[:120]}")

            marcar_publicada(conn, aid, url_publicada=url_yt)
            resultados.append(
                {
                    "aprobacion_id": aid,
                    "estado": "publicada",
                    "url": url_yt,
                    "privacy": privacy_def,
                    "thumbnail_ok": thumbnail_ok,
                    "captions_ok": captions_ok,
                    "comment_ok": comment_ok,
                }
            )
        except Exception as exc:
            resultados.append({"aprobacion_id": aid, "estado": "error", "error": redactar_secretos(str(exc))[:240]})

    return resultados


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Auditor con visión, compilador documental 16:9 YPP y publicador unificado YouTube."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--modo", choices=("auditar", "ensamblar", "publicar"), default="publicar")
    parser.add_argument("--cofradia", type=str, default="")
    parser.add_argument("--titulo-doc", type=str, default="Crónicas de Archivo: Semana Santa de Murcia")
    parser.add_argument("--sinopsis-doc", type=str, default="Recorrido documental verificado por la historia procesional de Murcia.")
    parser.add_argument("--ejecutar-ffmpeg", action="store_true")
    parser.add_argument("--salida-dir", type=Path, default=Path("estado"))
    parser.add_argument("--salida-json", type=Path, default=Path("estado/youtube_publicador_resultado.json"))
    parser.add_argument("--sincronizar-sheets", action="store_true")
    parser.add_argument("--no-tendencias", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    if args.modo == "auditar":
        tok = _obtener_access_token_oauth_yt()
        if not tok:
            raise SystemExit("Falta OAuth de YouTube (YOUTUBE_OAUTH_REFRESH_TOKEN o YOUTUBE_OAUTH_ACCESS_TOKEN).")
        res_aud = ejecutar_auditoria_youtube(
            Path(args.db),
            Path(args.salida_dir),
            tok,
            escanear_tendencias=not bool(args.no_tendencias),
            sincronizar_sheets=bool(args.sincronizar_sheets),
        )
        print(
            redactar_secretos(
                json.dumps(
                    {
                        "ok": True,
                        "horas_90d": res_aud["horas_visualizacion_90d"],
                        "horas_365d": res_aud["horas_visualizacion_365d"],
                        "subs_totales": res_aud["suscriptores_totales_canal"],
                        "grid_3x3": res_aud["grid_3x3_count"],
                    }
                )
            )
        )
        return 0

    conn = inicializar_db_ecosistema(Path(args.db))
    try:
        tg_tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        hub = TelegramAprobacionHub(conn, tg_tok, tg_chat) if (tg_tok and tg_chat) else None

        if args.modo == "ensamblar":
            cands = cargar_capitulos_desde_videoteca(conn, cofradia_key=str(args.cofradia))
            slug = re.sub(r"[^a-z0-9_]", "_", str(args.cofradia or "doc_murcia").lower())[:30] or "doc_murcia"
            res_ens = preparar_documental_largo_y_enviar_telegram(
                conn,
                str(args.titulo_doc),
                str(args.sinopsis_doc),
                cands,
                Path(args.salida_dir) / "documentales_yt",
                slug=slug,
                ejecutar_ffmpeg=bool(args.ejecutar_ffmpeg) and not bool(args.dry_run),
                tg_hub=hub,
            )
            escribir_json_atomico(Path(args.salida_json), {"generado_en": utc_now_iso(), "documental": res_ens})
            print(redactar_secretos(json.dumps({"ok": True, "documental": res_ens}, ensure_ascii=False)))
            return 0

        res_pub = publicar_aprobadas_youtube(conn, dry_run=bool(args.dry_run), tg_hub=hub, exigir_hash=True)
    finally:
        conn.close()
    escribir_json_atomico(Path(args.salida_json), {"generado_en": utc_now_iso(), "publicaciones": res_pub})
    print(redactar_secretos(json.dumps({"ok": True, "publicadas": len(res_pub), "detalle": res_pub}, ensure_ascii=False)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())