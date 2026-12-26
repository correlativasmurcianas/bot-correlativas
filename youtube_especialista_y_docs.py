"""Archivo Nuevo #13 — Especialista YouTube (Shorts + Documentales 16:9 YPP + Telegram).

Incluye:
- Auditor independiente YouTube Analytics v2 / Data API v3 (horas vistas YPP + bandit horarios).
- Shorts <60s optimizados para YouTube Search.
- Ensamblado documental 16:9 (8-15 min) con capítulos 00:00, SRT y ducking `sidechaincompress` -14 LUFS.
- Subida oficial YouTube Data API v3 SOLO tras tu `Aceptar` en Telegram.

Compatible con Python 3.12+, Astral ty 1.0, ruff (F401,B,S) y tests_sistema.py.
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
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from agentes_especialistas_plataforma import (
    BanditHorariosPlataforma,
    PiezaBaseFuente,
    calcular_ucb_subformatos,
    evaluar_y_enviar_a_telegram,
    resumen_horarios_plataforma,
)
from ecosistema_contratos import (
    CTAS_POR_PLATAFORMA,
    HttpTransportProtocol,
    LLMRouterProtocol,
    Plataforma,
    UrllibJsonTransport,
    crear_router_ia_comite,
    derechos_permite_video_monetizable,
    escribir_json_atomico,
    hash_estable,
    inicializar_db_ecosistema,
    redactar_secretos,
    utc_now_iso,
)
from telegram_aprobacion_hub import (
    TelegramAprobacionHub,
    listar_aprobadas_en_ventana,
    marcar_publicada,
)

DURACION_MIN_DOC_S = 480.0   # 8 minutos (activa mid-roll ads en YPP)
DURACION_MAX_DOC_S = 900.0   # 15 minutos
DURACION_MAX_SHORT_S = 59.5

YT_DATA_API_BASE = "https://www.googleapis.com/youtube/v3"
YT_ANALYTICS_API_BASE = "https://youtubeanalytics.googleapis.com/v2"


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


def _limpiar_titulo_yt(texto: str, max_len: int = 96) -> str:
    limpio = re.sub(r"\s+", " ", texto).strip()
    if len(limpio) <= max_len:
        return limpio
    corte = limpio[: max_len - 1].rsplit(" ", 1)[0].rstrip(" ,.;:")
    return (corte if len(corte) >= 20 else limpio[: max_len - 1]) + "…"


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


# =============================================================================
# 1. AUDITOR INDEPENDIENTE YOUTUBE (YPP + HORARIOS PROPIOS)
# =============================================================================


class YouTubeMetricsClient:
    """Cliente de lectura YouTube Data API v3 + Analytics API v2."""

    def __init__(
        self,
        oauth_access_token: str,
        transport: HttpTransportProtocol | None = None,
    ) -> None:
        self._token = oauth_access_token.strip()
        self._transport: HttpTransportProtocol = transport or UrllibJsonTransport()

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    def listar_videos_canal(self, max_results: int = 25) -> list[dict[str, object]]:
        """Obtiene últimos vídeos del canal autenticado (`mine=true`)."""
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
            return []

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
            }
        if not ids:
            return []

        det = self._transport.get_json(
            f"{YT_DATA_API_BASE}/videos",
            {"part": "contentDetails,statistics", "id": ",".join(ids)},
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
            dur_iso = str(cd.get("duration") or "PT0S") if isinstance(cd, dict) else "PT0S"
            dur_s = _parsear_duracion_iso8601(dur_iso)
            base_m = meta_por_id.get(vid, {})
            salida.append(
                {
                    "video_id": vid,
                    "title": base_m.get("title", vid),
                    "publishedAt": base_m.get("publishedAt", utc_now_iso()),
                    "duracion_s": dur_s,
                    "es_short": dur_s <= 60.0 or "#shorts" in base_m.get("title", "").lower(),
                    "statistics": st if isinstance(st, dict) else {},
                }
            )
        return salida

    def consultar_analytics_canal_90d(self, ahora_utc: datetime | None = None) -> dict[str, dict[str, float]]:
        """Lee retención, minutos vistos y suscriptores por vídeo vía Analytics v2."""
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


def _parsear_duracion_iso8601(dur_str: str) -> float:
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", dur_str.strip(), re.IGNORECASE)
    if m is None:
        return 0.0
    h = int(m.group(1) or 0)
    mins = int(m.group(2) or 0)
    segs = int(m.group(3) or 0)
    return float(h * 3600 + mins * 60 + segs)


def ejecutar_auditoria_youtube(
    db_path: Path,
    salida_dir: Path,
    oauth_access_token: str,
    *,
    transport: HttpTransportProtocol | None = None,
    llm_router: LLMRouterProtocol | None = None,
    ahora_utc: datetime | None = None,
) -> dict[str, object]:
    """Auditor independiente YouTube: aprende horarios propios Shorts y Largos + progreso YPP."""
    ref = ahora_utc or datetime.now(timezone.utc)
    corte_madurez = ref - timedelta(hours=48)
    conn = inicializar_db_ecosistema(db_path)
    try:
        cliente = YouTubeMetricsClient(oauth_access_token, transport=transport)
        videos = cliente.listar_videos_canal(max_results=30)
        analytics = cliente.consultar_analytics_canal_90d(ahora_utc=ref)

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
        subs_90d = sum(m.subscribers_gained for m in metricas)
        ranking_ucb = calcular_ucb_subformatos(por_fmt)

        diagnostico = (
            f"Acumulado 90d: {horas_vistas_90d} h vistas y +{subs_90d} suscriptores hacia YPP. "
            "Agrupar crónicas temáticas de 8-15 min para acelerar horas de visualización."
        )
        router = llm_router if llm_router is not None else crear_router_ia_comite()
        if router is not None and metricas:
            try:
                ia_out = router.generar_json(
                    "Estratega YouTube (Shorts + Documentales 8-15 min para YPP). "
                    "Devuelve JSON {'diagnostico': '...', 'temas_documentales_sugeridos': ['...']}.",
                    json.dumps(
                        {
                            "horas_90d": horas_vistas_90d,
                            "subs_90d": subs_90d,
                            "ranking_ucb": ranking_ucb,
                            "top_videos": [m.to_dict() for m in sorted(metricas, key=lambda x: x.score_yt(), reverse=True)[:5]],
                        },
                        ensure_ascii=False,
                    ),
                    tarea="auditar",
                    max_tokens=500,
                )
                txt_d = str(ia_out.get("diagnostico") or "").strip()
                if txt_d:
                    diagnostico = txt_d
            except RuntimeError:
                pass

        auditoria: dict[str, object] = {
            "fecha_iso": utc_now_iso(),
            "horas_visualizacion_90d": horas_vistas_90d,
            "progreso_ypp_4000h_pct": round(min(100.0, (horas_vistas_90d / 4000.0) * 100.0), 2),
            "suscriptores_ganados_90d": subs_90d,
            "ranking_ucb_formatos": ranking_ucb,
            "mejores_horarios_shorts": resumen_horarios_plataforma(conn, Plataforma.YOUTUBE_SHORTS),
            "mejores_horarios_long": resumen_horarios_plataforma(conn, Plataforma.YOUTUBE_LONG),
            "diagnostico": diagnostico,
            "videos": [m.to_dict() for m in metricas],
        }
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
    """Valida <60s, adapta por los 4 agentes YT Shorts y envía a Telegram."""
    if not pieza.es_video or pieza.duracion_s <= 0 or pieza.duracion_s >= 60.0:
        return {
            "aprobada_por_auditor": False,
            "motivo_rechazo": f"YouTube Short requiere duración (0, 60) s; recibida: {pieza.duracion_s:.1f}s.",
        }
    res = evaluar_y_enviar_a_telegram(conn, pieza, Plataforma.YOUTUBE_SHORTS, llm_router=llm_router)
    if tg_hub is not None and bool(res.get("encolada_telegram")):
        tg_hub.enviar_pendientes_revision(max_envios=1)
    return res


def seleccionar_capitulos_documental(
    candidatos: list[CapituloVideo],
    duracion_min_s: float = DURACION_MIN_DOC_S,
    duracion_max_s: float = DURACION_MAX_DOC_S,
) -> list[CapituloVideo]:
    """Agrupa capítulos verificados y libres en derechos para ventana 8-15 min."""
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
    """Genera marcas oficiales YouTube (`00:00`, >=3 capítulos, >=10s cada uno)."""
    if len(capitulos) < 3:
        raise ValueError("YouTube exige al menos 3 capítulos para indexar la barra.")
    lineas: list[str] = []
    cursor = 0.0
    for idx, cap in enumerate(capitulos):
        if cap.duracion_s < 10.0:
            raise ValueError(f"Capítulo '{cap.titulo}' dura <10s ({cap.duracion_s:.1f}s).")
        etiqueta = f"Introducción: {cap.titulo}" if idx == 0 else cap.titulo
        lineas.append(f"{_formatear_mmss(cursor)} {etiqueta[:75]}")
        cursor += cap.duracion_s
    return "\n".join(lineas)


def escribir_srt_capitulos(capitulos: list[CapituloVideo], salida_srt: Path) -> Path:
    """Genera SRT limpio con rótulos de capítulo al inicio de cada bloque."""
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


def escribir_lista_concat_ffmpeg(capitulos: list[CapituloVideo], ruta_lista: Path) -> Path:
    ruta_lista.parent.mkdir(parents=True, exist_ok=True)
    lineas = [f"file '{cap.ruta_mp4.replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for cap in capitulos]
    ruta_lista.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return ruta_lista


def construir_cmd_documental_16_9(
    ruta_lista_concat: Path,
    salida_mp4: Path,
    banda_sonora_mp3: Path | None = None,
    volumen_musica: float = 0.22,
) -> tuple[str, ...]:
    """Ensambla documental 1080p con ducking real `sidechaincompress` y -14 LUFS."""
    if banda_sonora_mp3 is not None:
        filtro_complex = (
            "[0:a]asplit=2[vo_sc][vo_mix];"
            f"[1:a]aloop=loop=-1:size=2000000000,volume={volumen_musica:.2f}[bgm];"
            "[bgm][vo_sc]sidechaincompress=threshold=0.03:ratio=6:attack=40:release=400[bgm_duck];"
            "[vo_mix][bgm_duck]amix=inputs=2:duration=first:dropout_transition=3,"
            "loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
        )
        return (
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(ruta_lista_concat),
            "-i",
            str(banda_sonora_mp3),
            "-filter_complex",
            filtro_complex,
            "-map",
            "0:v:0",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            str(salida_mp4),
        )
    return (
        "ffmpeg",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(ruta_lista_concat),
        "-af",
        "loudnorm=I=-14:TP=-1.5:LRA=11",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-movflags",
        "+faststart",
        str(salida_mp4),
    )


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
    """Ensambla documental 8-15 min, lo audita con los 4 agentes y pide tu `Aceptar` en Telegram."""
    elegidos = seleccionar_capitulos_documental(candidatos)
    capitulos_ts = generar_capitulos_youtube(elegidos)
    dur_total = round(sum(c.duracion_s for c in elegidos), 2)

    lista_concat = escribir_lista_concat_ffmpeg(elegidos, salida_dir / f"{slug}_concat.txt")
    srt_path = escribir_srt_capitulos(elegidos, salida_dir / f"{slug}_capitulos.srt")
    salida_mp4 = salida_dir / f"{slug}_16_9.mp4"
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

    fuentes_txt = "\n".join(f"- {c.titulo}: {c.fuente}" for c in elegidos if c.fuente.strip())
    temas = ", ".join(sorted({c.cofradia_o_tema for c in elegidos if c.cofradia_o_tema.strip()}))
    cuerpo_base = "\n\n".join(
        b
        for b in (
            sinopsis.strip(),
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
    res_tg["comando_ffmpeg"] = list(cmd_ffmpeg)

    if bool(res_tg.get("encolada_telegram")):
        aid = str(res_tg["aprobacion_id"])
        row = conn.execute(
            "SELECT payload_json FROM telegram_aprobaciones WHERE aprobacion_id = ?",
            (aid,),
        ).fetchone()
        if row is not None:
            try:
                dec: object = json.loads(str(row["payload_json"]))
                pd = dec if isinstance(dec, dict) else {}
            except json.JSONDecodeError:
                pd = {}
            pd["video_salida"] = str(salida_mp4)
            pd["archivo_srt"] = str(srt_path)
            conn.execute(
                "UPDATE telegram_aprobaciones SET payload_json = ? WHERE aprobacion_id = ?",
                (json.dumps(pd, ensure_ascii=False), aid),
            )
            conn.commit()

    if tg_hub is not None and bool(res_tg.get("encolada_telegram")):
        tg_hub.enviar_pendientes_revision(max_envios=1)
    return res_tg


# =============================================================================
# 3. PUBLICADOR OFICIAL YOUTUBE DATA API v3 (SOLO TRAS `Aceptar` EN TELEGRAM)
# =============================================================================


def _construir_servicio_youtube_oauth() -> Any | None:
    """Construye cliente `youtube v3` desde refresh token OAuth gratuito."""
    cid = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    csec = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    rtok = os.environ.get("YOUTUBE_OAUTH_REFRESH_TOKEN", "").strip()
    if not (cid and csec and rtok):
        return None
    if importlib.util.find_spec("google.oauth2.credentials") is None or importlib.util.find_spec("googleapiclient") is None:
        return None
    try:
        creds_mod = importlib.import_module("google.oauth2.credentials")
        disc_mod = importlib.import_module("googleapiclient.discovery")
        creds = creds_mod.Credentials(
            token=None,
            refresh_token=rtok,
            token_uri="https://oauth2.googleapis.com/token",  # noqa: S106
            client_id=cid,
            client_secret=csec,
            scopes=["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.force-ssl"],
        )
        return disc_mod.build("youtube", "v3", credentials=creds, cache_discovery=False)
    except Exception:
        return None


def publicar_aprobadas_youtube(
    conn: sqlite3.Connection,
    *,
    dry_run: bool = False,
    tg_hub: TelegramAprobacionHub | None = None,
    ahora_utc: datetime | None = None,
) -> list[dict[str, object]]:
    """Sube Shorts o Documentales Largos SOLO tras tu `Aceptar` y en su franja óptima."""
    if tg_hub is not None:
        tg_hub.sincronizar_respuestas_telegram()

    pendientes = listar_aprobadas_en_ventana(
        conn, Plataforma.YOUTUBE_SHORTS.value, ahora_utc=ahora_utc
    ) + listar_aprobadas_en_ventana(
        conn, Plataforma.YOUTUBE_LONG.value, ahora_utc=ahora_utc
    )
    if not pendientes:
        return []

    privacy_def = os.environ.get("YOUTUBE_PRIVACY_DEFAULT", "private").strip().lower()
    if privacy_def not in ("private", "unlisted", "public"):
        privacy_def = "private"

    yt_svc = None if dry_run else _construir_servicio_youtube_oauth()
    resultados: list[dict[str, object]] = []

    for item in pendientes:
        aid = str(item["aprobacion_id"])
        payload = item.get("payload")
        pd = payload if isinstance(payload, dict) else {}
        titulo = _limpiar_titulo_yt(str(pd.get("titulo") or item.get("titulo") or ""), max_len=100)
        desc = str(pd.get("copy_completo") or "")[:4900]
        video_path = str(item.get("preview_url") or pd.get("video_salida") or "")
        tags_raw = pd.get("hashtags")
        tags = [str(t).lstrip("#") for t in tags_raw] if isinstance(tags_raw, list) else ["Murcia", "Salzillo"]

        if dry_run:
            resultados.append({"aprobacion_id": aid, "estado": "dry_run_listo", "privacy": privacy_def})
            continue
        if yt_svc is None or not video_path or not Path(video_path).is_file():
            resultados.append(
                {
                    "aprobacion_id": aid,
                    "estado": "bloqueado",
                    "motivo": "Falta OAuth YouTube o archivo MP4 local.",
                }
            )
            continue

        try:
            http_mod = importlib.import_module("googleapiclient.http")
            media = http_mod.MediaFileUpload(video_path, mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
            req = yt_svc.videos().insert(
                part="snippet,status",
                body={
                    "snippet": {
                        "title": titulo,
                        "description": desc,
                        "tags": tags[:12],
                        "categoryId": "27",
                        "defaultLanguage": "es",
                        "defaultAudioLanguage": "es",
                    },
                    "status": {"privacyStatus": privacy_def, "selfDeclaredMadeForKids": False},
                },
                media_body=media,
            )
            resp_up: dict[str, Any] | None = None
            while resp_up is None:
                _, resp_up = req.next_chunk()
            vid_id = str((resp_up or {}).get("id") or "")
            if not vid_id:
                resultados.append({"aprobacion_id": aid, "estado": "error", "error": "YouTube API no devolvió videoId."})
                continue
            url_yt = f"https://www.youtube.com/watch?v={vid_id}"

            url_utm = str(pd.get("url_utm") or "")
            if url_utm:
                try:
                    yt_svc.commentThreads().insert(
                        part="snippet",
                        body={
                            "snippet": {
                                "videoId": vid_id,
                                "topLevelComment": {
                                    "snippet": {
                                        "textOriginal": f"Expediente documental, libros y archivo digital: {url_utm}"
                                    }
                                },
                            }
                        },
                    ).execute()
                except Exception:
                    pass

            marcar_publicada(conn, aid, url_publicada=url_yt)
            resultados.append({"aprobacion_id": aid, "estado": "publicada", "url": url_yt, "privacy": privacy_def})
        except Exception as exc:
            resultados.append({"aprobacion_id": aid, "estado": "error", "error": redactar_secretos(str(exc))[:240]})

    return resultados


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Auditor, compilador documental 16:9 YPP y publicador YouTube (con Telegram)."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--modo", choices=("auditar", "publicar"), default="publicar")
    parser.add_argument("--salida-dir", type=Path, default=Path("estado"))
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    if args.modo == "auditar":
        tok = os.environ.get("YOUTUBE_OAUTH_ACCESS_TOKEN", "").strip()
        if not tok:
            raise SystemExit("Falta YOUTUBE_OAUTH_ACCESS_TOKEN para auditar canal.")
        res_aud = ejecutar_auditoria_youtube(Path(args.db), Path(args.salida_dir), tok)
        print(json.dumps({"ok": True, "horas_90d": res_aud["horas_visualizacion_90d"]}))
        return 0

    conn = inicializar_db_ecosistema(Path(args.db))
    try:
        tg_tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        hub = TelegramAprobacionHub(conn, tg_tok, tg_chat) if (tg_tok and tg_chat) else None
        res_pub = publicar_aprobadas_youtube(conn, dry_run=bool(args.dry_run), tg_hub=hub)
    finally:
        conn.close()
    print(json.dumps({"ok": True, "publicadas": len(res_pub), "detalle": res_pub}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())