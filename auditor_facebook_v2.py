"""Auditor independiente de Facebook Page v4 (Meta Graph v27.0 + Plano Omnicanal).

Novedades v4:
- Conectado al plano de control independiente de `ecosistema_contratos.py` v2:
  * Registra `modo_autonomia`, `confianza_piloto` (Bandit) y `cambio_tendencias`
    en `fb_auditoria.json` y en la pestaña `Auditoria_FB`.
  * Inyecta `obtener_reglas_estilo_editor(conn, Plataforma.FACEBOOK)` en el Agente 3
    (Estratega Jefe) para alinear los consejos con el doble autoaprendizaje
    (espectador + gusto real del editor).
- Mantiene intactas las llamadas Meta Graph v27.0 (`post_media_view,post_clicks`,
  fallback métrica a métrica en `video_insights`, `post_video_retention_graph`),
  visión real (Collage Top 3 vs Peores 3 + Grid 3x3 3:4 con caché de miniaturas),
  minería de leads `ARCHIVO`, sincronización Sheets y `redactar_secretos`.

Compatible con Python 3.12+, ruff y Astral ty 1.0 (cero Any / cero # type: ignore).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from agentes_especialistas_plataforma import (
    DIAS_SEMANA_ES,
    BanditHorariosPlataforma,
    _construir_collage_desde_bytes,
    calcular_ucb_subformatos,
    construir_grid_3x3_bytes,
    descargar_miniatura_segura_bytes,
    mediana_bayesiana,
    resumen_horarios_plataforma,
)
from ecosistema_contratos import (
    META_GRAPH_BASE_URL,
    HttpTransportProtocol,
    LLMRouterProtocol,
    Plataforma,
    RespuestaHttp,
    UrllibJsonTransport,
    construir_prompt_fuente_cerrada,
    crear_router_ia_comite,
    escribir_json_atomico,
    hash_estable,
    inicializar_db_ecosistema,
    obtener_modo_autonomia,
    obtener_reglas_estilo_editor,
    redactar_secretos,
    utc_now_iso,
    validar_peticion_meta_v27,
)
from radar_tendencias_y_visual_qa import (
    escanear_tendencias_plataforma,
    obtener_tendencias_cache,
)
from sheets_drive_seguro import SheetsClienteSeguro

TZ_MADRID = ZoneInfo("Europe/Madrid")

METRICAS_PAGINA_FB_V27: tuple[str, ...] = (
    "page_media_view",
    "page_total_media_view_unique",
    "page_post_engagements",
    "page_follows",
)

_METRICAS_REEL_V27: tuple[str, ...] = (
    "blue_reels_play_count",
    "fb_reels_total_plays",
    "fb_reels_replay_count",
    "post_video_avg_time_watched",
    "post_video_view_time",
)

_REGEX_ARCHIVO = re.compile(r"\barchivo[s]?\b", re.IGNORECASE)
_REGEX_PREGUNTA = re.compile(
    r"(\?|¿|\b(d[oó]nde|cu[aá]ndo|c[oó]mo|qui[eé]n|qu[eé]\s+calle|recuerd|sab[eé]is)\b)",
    re.IGNORECASE,
)

CABECERAS_METRICAS_FB: list[str] = [
    "post_id", "fecha_iso", "dia_es", "hora_es", "formato",
    "views", "plays_total", "replays", "avg_watch_s", "clicks",
    "reactions", "comments", "shares", "shares_1k", "comments_1k",
    "score_fb", "datos_parciales", "permalink_url", "mensaje",
]

CABECERAS_HIST_FB: list[str] = [
    "fecha", "page_follows", "page_media_view_28d", "unique_28d",
    "engagements_28d", "follows_net_28d", "formato_lider", "nota_salud",
    "nota_grid_3x3", "leads_archivo",
]

CABECERAS_FEEDBACK_FB: list[str] = [
    "Fecha_ES", "Formato_Lider", "Top_Horarios_JSON", "Nuevos_Leads_ARCHIVO",
    "Ganchos_Recomendados_JSON", "Que_Potenciar", "Que_Corregir", "Diagnostico",
    "Tendencias_Resumen",
]


@dataclass(frozen=True, slots=True)
class MetricaPostFB:
    """Snapshot normalizado de un post/Reel de la Página de Facebook (v27.0)."""

    post_id: str
    permalink_url: str
    formato: str
    timestamp_iso: str
    dia_es: str
    hora_es: str
    views: int
    reactions: int
    comments: int
    shares: int
    datos_parciales: bool
    mensaje: str
    thumbnail_url: str = ""
    plays_total: int = 0
    replays: int = 0
    avg_watch_s: float = 0.0
    clicks: int = 0
    video_id: str = ""
    total_watch_s: float = 0.0
    retencion_inicial_pct: float = 0.0

    def shares_por_1k(self) -> float:
        base = max(100, self.views, self.plays_total)
        return round((self.shares * 1000.0) / base, 2)

    def comments_por_1k(self) -> float:
        base = max(100, self.views, self.plays_total)
        return round((self.comments * 1000.0) / base, 2)

    def replay_rate_pct(self) -> float:
        if self.plays_total <= 0:
            return 0.0
        return round((self.replays * 100.0) / max(1, self.plays_total), 2)

    def ctr_clics_pct(self) -> float:
        base = max(self.views, self.plays_total)
        if base <= 0:
            return 0.0
        return round((self.clicks * 100.0) / base, 2)

    def score_fb(self) -> float:
        """Puntuación enfocada al algoritmo 35-65+ de FB (compartidos, debate y replays)."""
        alcance = max(self.views, self.plays_total)
        if alcance <= 0 and (self.shares + self.comments + self.reactions) <= 0:
            return 0.0
        react_1k = (self.reactions * 1000.0) / max(100, alcance)
        bonus_ret = min(18.0, self.avg_watch_s * 0.7 + self.replay_rate_pct() * 0.35)
        return round(
            (self.shares_por_1k() * 3.5)
            + (self.comments_por_1k() * 2.5)
            + (react_1k * 0.9)
            + bonus_ret
            + (math.log10(max(1, alcance) + 10.0) * 14.0),
            2,
        )

    def recompensa_normalizada_0_1(self) -> float:
        """Escala acotada [0, 1] para actualizar `slot_bandit_plataforma`."""
        return max(0.0, min(self.score_fb() / 130.0, 1.0))

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["shares_1k"] = self.shares_por_1k()
        data["comments_1k"] = self.comments_por_1k()
        data["replay_rate_pct"] = self.replay_rate_pct()
        data["ctr_clics_pct"] = self.ctr_clics_pct()
        data["score_fb"] = self.score_fb()
        return data


def _extraer_int(valor: object) -> int:
    if isinstance(valor, bool):
        return int(valor)
    if isinstance(valor, (int, float)):
        return int(valor)
    if isinstance(valor, str):
        limpio = valor.strip()
        if limpio.isdigit():
            return int(limpio)
        try:
            return int(float(limpio))
        except ValueError:
            return 0
    return 0


def _extraer_float(valor: object) -> float:
    if isinstance(valor, bool):
        return float(int(valor))
    if isinstance(valor, (int, float)):
        return float(valor)
    try:
        num = float(str(valor if valor is not None else 0).replace(",", "."))
        return num if math.isfinite(num) else 0.0
    except ValueError:
        return 0.0


def _parsear_ts(ts: str) -> datetime:
    norm = ts.strip()
    if norm.endswith("Z"):
        norm = norm[:-1] + "+00:00"
    if re.search(r"[+-]\d{4}$", norm):
        norm = norm[:-2] + ":" + norm[-2:]
    try:
        dt = datetime.fromisoformat(norm)
    except ValueError:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _inferir_formato_fb(post_obj: dict[str, object]) -> str:
    permalink = str(post_obj.get("permalink_url") or "").lower()
    if "/reel/" in permalink:
        return "REEL_9_16"
    att_root = post_obj.get("attachments")
    data_att = att_root.get("data") if isinstance(att_root, dict) else None
    if isinstance(data_att, list) and data_att and isinstance(data_att[0], dict):
        m_type = str(data_att[0].get("media_type") or data_att[0].get("type") or "").lower()
        if "video" in m_type:
            return "REEL_9_16"
        if "album" in m_type or "photo" in m_type:
            return "ALBUM_LAMINAS"
    return "ENLACE_FACSIMIL"


def _extraer_video_id_post(post_obj: dict[str, object]) -> str:
    permalink = str(post_obj.get("permalink_url") or "")
    m = re.search(r"/(?:reel|videos)/(\d+)", permalink)
    if m is not None:
        return m.group(1)
    att_root = post_obj.get("attachments")
    data_att = att_root.get("data") if isinstance(att_root, dict) else None
    if isinstance(data_att, list) and data_att and isinstance(data_att[0], dict):
        tgt = data_att[0].get("target")
        if isinstance(tgt, dict):
            tid = str(tgt.get("id") or "")
            if tid.isdigit():
                return tid
    return ""


def _extraer_thumb_post(post_obj: dict[str, object]) -> str:
    fp = str(post_obj.get("full_picture") or "").strip()
    if fp.startswith("https://"):
        return fp
    att_root = post_obj.get("attachments")
    data_att = att_root.get("data") if isinstance(att_root, dict) else None
    if isinstance(data_att, list) and data_att and isinstance(data_att[0], dict):
        media = data_att[0].get("media")
        if isinstance(media, dict):
            img = media.get("image")
            if isinstance(img, dict):
                src = str(img.get("src") or "").strip()
                if src.startswith("https://"):
                    return src
    return ""


def resolver_page_id_y_token_fb(
    transport: HttpTransportProtocol | None = None,
) -> tuple[str, str]:
    """Resuelve Page ID y Page Token desde env, /me/accounts o /me (token directo de Página)."""
    pid = (
        os.environ.get("META_PAGE_ID")
        or os.environ.get("FB_PAGE_ID")
        or os.environ.get("FACEBOOK_PAGE_ID")
        or ""
    ).strip()
    ptok = (
        os.environ.get("FB_PAGE_TOKEN")
        or os.environ.get("FB_PAGE_ACCESS_TOKEN")
        or os.environ.get("FACEBOOK_PAGE_TOKEN")
        or os.environ.get("META_PAGE_ACCESS_TOKEN")
        or ""
    ).strip()
    if pid and ptok:
        return pid, ptok

    seed_tok = (os.environ.get("META_ACCESS_TOKEN") or ptok).strip()
    if not seed_tok:
        return pid, ptok

    tr = transport or UrllibJsonTransport()
    if pid:
        url = f"{META_GRAPH_BASE_URL}/{pid}"
        params = {"fields": "access_token", "access_token": seed_tok}
        validar_peticion_meta_v27(url, params)
        r = tr.get_json(url, params)
        if r["status"] == 200 and isinstance(r["body"].get("access_token"), str):
            return pid, str(r["body"]["access_token"])

    url_acc = f"{META_GRAPH_BASE_URL}/me/accounts"
    params_acc = {"fields": "id,name,access_token", "limit": "25", "access_token": seed_tok}
    validar_peticion_meta_v27(url_acc, params_acc)
    r_acc = tr.get_json(url_acc, params_acc)
    if r_acc["status"] == 200:
        data = r_acc["body"].get("data")
        paginas = [pg for pg in data if isinstance(pg, dict)] if isinstance(data, list) else []
        if paginas:
            elegida = (
                next((pg for pg in paginas if pid and str(pg.get("id") or "") == pid), None)
                or next(
                    (
                        pg
                        for pg in paginas
                        if any(k in str(pg.get("name") or "").lower() for k in ("correlativa", "murcia"))
                    ),
                    paginas[0],
                )
            )
            pg_id = str(elegida.get("id") or pid).strip()
            pg_tok = str(elegida.get("access_token") or seed_tok).strip()
            if pg_id:
                return pg_id, pg_tok

    url_me = f"{META_GRAPH_BASE_URL}/me"
    params_me = {"fields": "id,name,category", "access_token": seed_tok}
    validar_peticion_meta_v27(url_me, params_me)
    r_me = tr.get_json(url_me, params_me)
    if r_me["status"] == 200:
        me_id = str(r_me["body"].get("id") or "").strip()
        me_cat = str(r_me["body"].get("category") or "").strip()
        if me_id and me_cat:
            return me_id, seed_tok

    return pid, seed_tok


class FacebookV27Client:
    """Cliente completo de lectura para Página de Facebook y Reels (Meta Graph v27.0)."""

    def __init__(
        self,
        page_id: str,
        page_access_token: str,
        transport: HttpTransportProtocol | None = None,
    ) -> None:
        self._page_id = page_id.strip()
        self._token = page_access_token.strip()
        self._transport: HttpTransportProtocol = transport or UrllibJsonTransport()

    def _get(self, path: str, params: dict[str, str]) -> RespuestaHttp:
        url = f"{META_GRAPH_BASE_URL}/{path.lstrip('/')}"
        req_p = dict(params)
        req_p["access_token"] = self._token
        validar_peticion_meta_v27(url, req_p)
        return self._transport.get_json(url, req_p)

    def _extraer_ultima_serie(self, resp: RespuestaHttp) -> dict[str, int]:
        out: dict[str, int] = {}
        if resp["status"] == 0 or resp["status"] >= 400:
            return out
        raw_data = resp["body"].get("data")
        if not isinstance(raw_data, list):
            return out
        for item in raw_data:
            if not isinstance(item, dict):
                continue
            nom = str(item.get("name") or "")
            vals = item.get("values")
            if nom and isinstance(vals, list) and vals and isinstance(vals[-1], dict):
                out[nom] = _extraer_int(vals[-1].get("value"))
        return out

    def obtener_metricas_pagina_28d(self) -> dict[str, int]:
        salida: dict[str, int] = {
            "page_media_view": 0,
            "page_total_media_view_unique": 0,
            "page_post_engagements": 0,
            "page_follows": 0,
            "page_daily_follows_unique": 0,
            "page_daily_unfollows_unique": 0,
            "page_video_views": 0,
        }
        resp_28 = self._get(
            f"{self._page_id}/insights",
            {"metric": ",".join(METRICAS_PAGINA_FB_V27), "period": "days_28"},
        )
        salida.update(self._extraer_ultima_serie(resp_28))
        if resp_28["status"] == 0 or resp_28["status"] >= 400:
            for m_ind in METRICAS_PAGINA_FB_V27:
                per = "day" if m_ind == "page_follows" else "days_28"
                salida.update(self._extraer_ultima_serie(self._get(f"{self._page_id}/insights", {"metric": m_ind, "period": per})))

        resp_day = self._get(
            f"{self._page_id}/insights",
            {"metric": "page_follows,page_daily_follows_unique,page_daily_unfollows_unique,page_video_views", "period": "day"},
        )
        vals_day = self._extraer_ultima_serie(resp_day)
        for k, v in vals_day.items():
            if v > 0 or salida.get(k, 0) == 0:
                salida[k] = v
        return salida

    def obtener_ciudades_seguidores(self) -> list[str]:
        resp = self._get(f"{self._page_id}/insights", {"metric": "page_follows_city", "period": "week"})
        if resp["status"] == 0 or resp["status"] >= 400:
            return []
        raw_data = resp["body"].get("data")
        if not isinstance(raw_data, list) or not raw_data or not isinstance(raw_data[0], dict):
            return []
        vals = raw_data[0].get("values")
        if not isinstance(vals, list) or not vals or not isinstance(vals[-1], dict):
            return []
        mapa = vals[-1].get("value")
        if not isinstance(mapa, dict):
            return []
        pares = sorted(((str(k), _extraer_int(v)) for k, v in mapa.items()), key=lambda x: x[1], reverse=True)
        tot = sum(v for _, v in pares) or 1
        return [f"{k} ({round(v * 100.0 / tot, 1)}%)" for k, v in pares[:5] if v > 0]

    def listar_posts_recientes(self, limit: int = 30) -> list[dict[str, object]]:
        resp = self._get(
            f"{self._page_id}/published_posts",
            {
                "fields": (
                    "id,message,created_time,permalink_url,full_picture,shares,"
                    "attachments{media_type,type,target,media{image}},"
                    "reactions.summary(total_count),comments.summary(total_count)"
                ),
                "limit": str(max(1, min(limit, 50))),
            },
        )
        if resp["status"] == 0 or resp["status"] >= 400:
            msg = redactar_secretos(str(resp["body"]))
            raise RuntimeError(f"Error listando posts FB v27.0 ({resp['status']}): {msg}")
        data = resp["body"].get("data")
        return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []

    def obtener_metricas_post(self, post_id: str) -> tuple[int, int]:
        resp = self._get(f"{post_id}/insights", {"metric": "post_media_view,post_clicks"})
        if resp["status"] == 200:
            vals = self._extraer_ultima_serie(resp)
            return vals.get("post_media_view", 0), vals.get("post_clicks", 0)
        return self.obtener_views_post(post_id), self.obtener_clicks_post(post_id)

    def obtener_views_post(self, post_id: str) -> int:
        resp = self._get(f"{post_id}/insights", {"metric": "post_media_view"})
        vals = self._extraer_ultima_serie(resp)
        return vals.get("post_media_view", 0)

    def obtener_clicks_post(self, post_id: str) -> int:
        resp = self._get(f"{post_id}/insights", {"metric": "post_clicks"})
        vals = self._extraer_ultima_serie(resp)
        return vals.get("post_clicks", 0)

    def obtener_insights_reel(self, video_id: str) -> dict[str, int]:
        out: dict[str, int] = {m: 0 for m in _METRICAS_REEL_V27}
        if not video_id or not video_id.isdigit():
            return out
        resp = self._get(
            f"{video_id}/video_insights",
            {"metric": ",".join(_METRICAS_REEL_V27)},
        )
        if resp["status"] == 200:
            raw_data = resp["body"].get("data")
            if isinstance(raw_data, list):
                for item in raw_data:
                    if not isinstance(item, dict):
                        continue
                    nom = str(item.get("name") or "")
                    vals = item.get("values")
                    if nom in out and isinstance(vals, list) and vals and isinstance(vals[0], dict):
                        out[nom] = _extraer_int(vals[0].get("value"))
            return out

        for metrica in _METRICAS_REEL_V27:
            r_ind = self._get(f"{video_id}/video_insights", {"metric": metrica})
            if r_ind["status"] != 200:
                continue
            raw_i = r_ind["body"].get("data")
            if not isinstance(raw_i, list):
                continue
            for item in raw_i:
                if not isinstance(item, dict):
                    continue
                nom = str(item.get("name") or "")
                vals = item.get("values")
                if nom == metrica and isinstance(vals, list) and vals and isinstance(vals[0], dict):
                    out[metrica] = _extraer_int(vals[0].get("value"))
        return out

    def obtener_retencion_inicial_reel(self, video_id: str) -> float:
        if not video_id or not video_id.isdigit():
            return 0.0
        resp = self._get(
            f"{video_id}/video_insights",
            {"metric": "post_video_retention_graph"},
        )
        if resp["status"] != 200:
            return 0.0
        raw_data = resp["body"].get("data")
        if not isinstance(raw_data, list) or not raw_data or not isinstance(raw_data[0], dict):
            return 0.0
        vals = raw_data[0].get("values")
        if not isinstance(vals, list) or not vals or not isinstance(vals[0], dict):
            return 0.0
        curva = vals[0].get("value")
        if not isinstance(curva, dict) or not curva:
            return 0.0
        val_raw = curva.get("1")
        if val_raw is None:
            val_raw = curva.get("0")
        ratio = _extraer_float(val_raw)
        if ratio <= 0.0:
            return 0.0
        return round(min(100.0, ratio * 100.0 if ratio <= 1.0 else ratio), 1)

    def listar_comentarios_post(self, post_id: str, limit: int = 40) -> list[dict[str, object]]:
        resp = self._get(
            f"{post_id}/comments",
            {"fields": "id,from,message,created_time,like_count", "limit": str(max(1, min(limit, 100)))},
        )
        if resp["status"] == 0 or resp["status"] >= 400:
            return []
        data = resp["body"].get("data")
        return [c for c in data if isinstance(c, dict)] if isinstance(data, list) else []

    def sincronizar_posts(
        self,
        limit: int = 30,
        horas_maduracion: int = 48,
        ahora_utc: datetime | None = None,
    ) -> list[MetricaPostFB]:
        ref = ahora_utc or datetime.now(timezone.utc)
        corte = ref - timedelta(hours=horas_maduracion)
        raw_posts = self.listar_posts_recientes(limit=limit)
        salida: list[MetricaPostFB] = []
        for p in raw_posts:
            pid = str(p.get("id") or "")
            if not pid:
                continue
            ts_iso = str(p.get("created_time") or utc_now_iso())
            dt_utc = _parsear_ts(ts_iso)
            dt_es = dt_utc.astimezone(TZ_MADRID)
            formato = _inferir_formato_fb(p)
            video_id = _extraer_video_id_post(p) if formato == "REEL_9_16" else ""
            thumb_u = _extraer_thumb_post(p)

            shares_obj = p.get("shares")
            shares = _extraer_int(shares_obj.get("count")) if isinstance(shares_obj, dict) else 0
            react_obj = p.get("reactions")
            react_sum = react_obj.get("summary") if isinstance(react_obj, dict) else None
            reactions = _extraer_int(react_sum.get("total_count")) if isinstance(react_sum, dict) else 0
            com_obj = p.get("comments")
            com_sum = com_obj.get("summary") if isinstance(com_obj, dict) else None
            comments = _extraer_int(com_sum.get("total_count")) if isinstance(com_sum, dict) else 0

            views, clicks = self.obtener_metricas_post(pid)
            plays_total = 0
            replays = 0
            avg_watch_s = 0.0
            total_watch_s = 0.0
            ret_inicial_pct = 0.0
            if video_id:
                ri = self.obtener_insights_reel(video_id)
                plays_total = max(ri["fb_reels_total_plays"], ri["blue_reels_play_count"])
                replays = ri["fb_reels_replay_count"]
                avg_watch_s = round(ri["post_video_avg_time_watched"] / 1000.0, 1)
                total_watch_s = round(ri["post_video_view_time"] / 1000.0, 1)
                if views == 0 and ri["blue_reels_play_count"] > 0:
                    views = ri["blue_reels_play_count"]
                if plays_total > 0:
                    ret_inicial_pct = self.obtener_retencion_inicial_reel(video_id)

            salida.append(
                MetricaPostFB(
                    post_id=pid,
                    permalink_url=str(p.get("permalink_url") or ""),
                    formato=formato,
                    timestamp_iso=ts_iso,
                    dia_es=DIAS_SEMANA_ES[dt_es.weekday()],
                    hora_es=dt_es.strftime("%H:%M"),
                    views=views,
                    reactions=reactions,
                    comments=comments,
                    shares=shares,
                    datos_parciales=dt_utc > corte,
                    mensaje=str(p.get("message") or ""),
                    thumbnail_url=thumb_u,
                    plays_total=plays_total,
                    replays=replays,
                    avg_watch_s=avg_watch_s,
                    clicks=clicks,
                    video_id=video_id,
                    total_watch_s=total_watch_s,
                    retencion_inicial_pct=ret_inicial_pct,
                )
            )
        return salida


def _calcular_precursores_fb(
    maduros: list[MetricaPostFB],
    page_stats: dict[str, int],
    leads_pendientes_total: int,
) -> dict[str, object]:
    reels = [p for p in maduros if p.formato == "REEL_9_16"]
    shares_1k = [p.shares_por_1k() for p in maduros]
    comments_1k = [p.comments_por_1k() for p in maduros]
    ctrs = [p.ctr_clics_pct() for p in maduros if max(p.views, p.plays_total) > 0]
    replay_rates = [p.replay_rate_pct() for p in reels if p.plays_total > 0]
    watch_s_vals = [p.avg_watch_s for p in reels if p.avg_watch_s > 0]
    ret_ini_vals = [p.retencion_inicial_pct for p in reels if p.retencion_inicial_pct > 0]
    watch_min_total = round(sum(p.total_watch_s for p in reels) / 60.0, 2)
    return {
        "mediana_shares_1k": round(statistics.median(shares_1k), 2) if shares_1k else 0.0,
        "mediana_comments_1k": round(statistics.median(comments_1k), 2) if comments_1k else 0.0,
        "mediana_ctr_clics_pct": round(statistics.median(ctrs), 2) if ctrs else 0.0,
        "mediana_replay_rate_pct": round(statistics.median(replay_rates), 2) if replay_rates else 0.0,
        "mediana_avg_watch_s": round(statistics.median(watch_s_vals), 1) if watch_s_vals else 0.0,
        "mediana_retencion_inicial_pct": round(statistics.median(ret_ini_vals), 1) if ret_ini_vals else 0.0,
        "watch_minutes_reels_total": watch_min_total,
        "balance_follows_dia": page_stats.get("page_daily_follows_unique", 0) - page_stats.get("page_daily_unfollows_unique", 0),
        "leads_fb_pendientes_total": leads_pendientes_total,
    }


def minar_comentarios_facebook(
    conn: sqlite3.Connection,
    comentarios_por_post: dict[str, list[dict[str, object]]],
    *,
    page_id: str = "",
) -> dict[str, object]:
    ahora = utc_now_iso()
    nuevos_leads = 0
    preguntas: list[dict[str, object]] = []
    total_coms = 0
    pid_propia = page_id.strip()

    for post_id, lista in comentarios_por_post.items():
        for com in lista:
            cid_raw = str(com.get("id") or "")
            texto = re.sub(r"\s+", " ", str(com.get("message") or "")).strip()
            if not cid_raw or not texto:
                continue
            from_obj = com.get("from")
            from_id = str(from_obj.get("id") or "").strip() if isinstance(from_obj, dict) else ""
            if pid_propia and from_id and from_id == pid_propia:
                continue
            total_coms += 1
            username = (
                str(from_obj.get("name") or "lector_fb")
                if isinstance(from_obj, dict)
                else "lector_fb"
            )
            es_archivo = bool(_REGEX_ARCHIVO.search(texto))
            es_preg = bool(_REGEX_PREGUNTA.search(texto)) and len(texto) >= 12
            cid = f"fb_{cid_raw}"

            conn.execute(
                """
                INSERT OR REPLACE INTO comentarios_minados (
                    comment_id, media_id, username, text, timestamp_iso,
                    es_trigger_archivo, es_pregunta, entidades_json, tema_detectado, procesado_en
                ) VALUES (?, ?, ?, ?, ?, ?, ?, '[]', 'facebook_murcia', ?)
                """,
                (
                    cid,
                    post_id,
                    username,
                    texto,
                    str(com.get("created_time") or ahora),
                    1 if es_archivo else 0,
                    1 if es_preg else 0,
                    ahora,
                ),
            )
            if es_archivo:
                lead_key = hash_estable(f"facebook::{username.lower()}::{post_id}", 20)
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO leads_archivo (
                        lead_key, plataforma, username, email, media_id, comment_id,
                        utm_campaign, estado_envio, creado_en
                    ) VALUES (?, 'facebook', ?, '', ?, ?, 'fb_archivo_organico', 'pendiente', ?)
                    """,
                    (lead_key, username, post_id, cid, ahora),
                )
                if cur.rowcount > 0:
                    nuevos_leads += 1
            if es_preg:
                preguntas.append(
                    {
                        "post_id": post_id,
                        "autor": username,
                        "pregunta": texto[:180],
                        "likes": _extraer_int(com.get("like_count")),
                    }
                )
    conn.commit()
    preguntas.sort(key=lambda x: _extraer_int(x.get("likes")), reverse=True)
    return {
        "fecha_iso": ahora,
        "total_comentarios": total_coms,
        "nuevos_leads_archivo": nuevos_leads,
        "preguntas_audiencia": preguntas[:15],
    }


def _llamar_agente_json(
    router: LLMRouterProtocol | None,
    etiqueta: str,
    prompt_sis: str,
    bloques_ext: list[tuple[str, str, int]],
    esquema: str,
    *,
    img_jpg: bytes = b"",
    tarea: str = "auditar",
    max_tokens: int = 850,
    claves_req: tuple[str, ...] = (),
) -> dict[str, object] | None:
    if router is None:
        return None
    prompt_usr = construir_prompt_fuente_cerrada(
        "Analiza únicamente la evidencia suministrada. Cero invención.",
        bloques_ext,
        esquema,
    )
    try:
        if img_jpg and hasattr(router, "analizar_imagen_json"):
            fn_img = getattr(router, "analizar_imagen_json", None)
            if callable(fn_img):
                res_img: object = fn_img(
                    img_jpg,
                    "image/jpeg",
                    f"{prompt_sis}\n\n{prompt_usr}",
                    max_seg=75,
                    max_tokens=max_tokens,
                    tarea=tarea,
                    nivel_razonamiento="LOW",
                    claves_requeridas=claves_req,
                )
                if isinstance(res_img, dict):
                    print(f"   ✓ [{etiqueta}] con VISIÓN REAL")
                    return {str(k): v for k, v in res_img.items()}
        res = router.generar_json(prompt_sis, prompt_usr, tarea=tarea, max_tokens=max_tokens)
        if isinstance(res, dict) and res:
            print(f"   ✓ [{etiqueta}]")
            return res
    except Exception as exc:
        print(f"   ⚠️ [{etiqueta}] sin respuesta IA: {redactar_secretos(str(exc))[:100]}")
    return None


def _guardar_en_sheets_seguro(
    auditoria: dict[str, object],
    posts: list[MetricaPostFB],
    *,
    cliente: SheetsClienteSeguro | None = None,
) -> bool:
    cli = cliente if cliente is not None else SheetsClienteSeguro.desde_entorno()
    if cli is None:
        return False
    try:
        filas_m: list[list[object]] = [
            [
                p.post_id, p.timestamp_iso, p.dia_es, p.hora_es, p.formato,
                p.views, p.plays_total, p.replays, p.avg_watch_s, p.clicks,
                p.reactions, p.comments, p.shares, p.shares_por_1k(), p.comments_por_1k(),
                p.score_fb(), "SI" if p.datos_parciales else "NO", p.permalink_url, p.mensaje[:600],
            ]
            for p in posts
        ]
        cli.upsert_por_clave("Metricas_Posts_FB", CABECERAS_METRICAS_FB, filas_m, col_clave=0)

        ag1 = auditoria.get("agente_1_algoritmo")
        ag2 = auditoria.get("agente_2_visual_copy")
        ag3 = auditoria.get("agente_3_estratega")
        ag4 = auditoria.get("agente_4_conversion")
        ag5 = auditoria.get("agente_5_grid_3x3")
        d1 = ag1 if isinstance(ag1, dict) else {}
        d2 = ag2 if isinstance(ag2, dict) else {}
        d3 = ag3 if isinstance(ag3, dict) else {}
        d4 = ag4 if isinstance(ag4, dict) else {}
        d5 = ag5 if isinstance(ag5, dict) else {}
        ciudades_raw = auditoria.get("ciudades_seguidores")
        ciudades_lst = ciudades_raw if isinstance(ciudades_raw, list) else []

        cab_aud = ["Metrica / Seccion", "Valor", "Detalle", "Fecha / Extra"]
        filas_aud: list[list[object]] = [
            ["AUDITORÍA INDEPENDIENTE FACEBOOK v4 (5 AGENTES + VISIÓN)", auditoria.get("fecha_iso", ""), f"Graph v27.0 · Modo: {auditoria.get('modo_autonomia', 'MANUAL')}", "35-65+ Murcia"],
            ["Page Follows", auditoria.get("page_follows", 0), "Altas/Bajas día", f"+{auditoria.get('page_daily_follows_unique', 0)} / -{auditoria.get('page_daily_unfollows_unique', 0)}"],
            ["Page Media Views 28d", auditoria.get("page_media_view_28d", 0), "Espectadores Únicos 28d", auditoria.get("page_total_media_view_unique_28d", 0)],
            ["Engagements 28d", auditoria.get("page_post_engagements_28d", 0), "Video Views día", auditoria.get("page_video_views_day", 0)],
            ["Cambio Tendencias", str(auditoria.get("cambio_tendencias", "")), "Confianza Bandit", json.dumps(auditoria.get("confianza_piloto", {}), ensure_ascii=False)],
            ["Precursores Alcance y Retención", json.dumps(auditoria.get("precursores_alcance_retencion", {}), ensure_ascii=False), "Posts Auditados", f"{auditoria.get('posts_maduros', 0)} / {auditoria.get('posts_analizados', 0)}"],
            ["Ciudades Seguidores", ", ".join(str(x) for x in ciudades_lst) or "Sin datos (<100 likes o API)", "Leads ARCHIVO nuevos", auditoria.get("nuevos_leads_archivo", 0)],
            ["Formato Líder (UCB 80/20)", auditoria.get("formato_lider", "-"), "Notas Salud / Grid 3x3", f"{d1.get('nota_salud', '-')}/10 · Grid {d5.get('nota_escaparate', '-')}/10"],
            ["Mejores Horarios FB (ES)", json.dumps(auditoria.get("mejores_horarios_fb", []), ensure_ascii=False), "Nota Escaparate", d5.get("nota_escaparate", "-")],
            ["AGENTE 1 — Cuello botella", d1.get("cuello_botella", ""), "Plan formatos", d1.get("analisis_formatos", "")],
            ["AGENTE 2 — Top 3 vs Peores 3 (VISIÓN)", d2.get("por_que_funcionan_top", ""), "Por qué fallan peores", d2.get("por_que_fallan_peores", "")],
            ["AGENTE 2 — 5 Ganchos FB", json.dumps(d2.get("ganchos_fb", []), ensure_ascii=False), "Miniaturas vistas", auditoria.get("thumbs_top_peor_count", 0)],
            ["AGENTE 3 — Estratega Jefe", d3.get("resumen_ejecutivo", auditoria.get("diagnostico_estrategico", "")), "Plan semanal 80/20", d3.get("plan_semanal", "")],
            ["AGENTE 3 — Modos FB a potenciar/crear", d3.get("idea_modo_fb_nuevo", ""), "Tendencias vistas", auditoria.get("tendencias_resumen", "")],
            ["AGENTE 4 — Debate y Conversión", d4.get("diagnostico_debate", ""), "Preguntas audiencia", json.dumps(d4.get("preguntas_clave", []), ensure_ascii=False)],
            ["AGENTE 5 — Escaparate Grid 3x3 (VISIÓN)", d5.get("diagnostico_grid_3x3", ""), "Ajuste portadas", d5.get("ajuste_portadas", "")],
        ]
        cli.upsert_por_clave("Auditoria_FB", cab_aud, filas_aud, col_clave=0)

        cli.upsert_por_clave(
            "Feedback_FB_Auto",
            CABECERAS_FEEDBACK_FB,
            [
                [
                    str(auditoria.get("fecha_iso", ""))[:10],
                    auditoria.get("formato_lider", "-"),
                    json.dumps(auditoria.get("mejores_horarios_fb", []), ensure_ascii=False),
                    auditoria.get("nuevos_leads_archivo", 0),
                    json.dumps(d2.get("ganchos_fb", []), ensure_ascii=False),
                    d3.get("que_potenciar", ""),
                    d3.get("que_corregir", ""),
                    str(auditoria.get("diagnostico_estrategico", "")),
                    str(auditoria.get("tendencias_resumen", ""))[:500],
                ]
            ],
            col_clave=0,
        )

        cli.upsert_por_clave(
            "Historial_Auditoria_FB",
            CABECERAS_HIST_FB,
            [
                [
                    str(auditoria.get("fecha_iso", ""))[:10],
                    auditoria.get("page_follows", 0),
                    auditoria.get("page_media_view_28d", 0),
                    auditoria.get("page_total_media_view_unique_28d", 0),
                    auditoria.get("page_post_engagements_28d", 0),
                    int(str(auditoria.get("page_daily_follows_unique", 0))) - int(str(auditoria.get("page_daily_unfollows_unique", 0))),
                    auditoria.get("formato_lider", "-"),
                    d1.get("nota_salud", "-"),
                    d5.get("nota_escaparate", "-"),
                    auditoria.get("nuevos_leads_archivo", 0),
                ]
            ],
            col_clave=0,
        )
        return True
    except Exception as exc:
        print(f"   [Aviso Sheets FB] {redactar_secretos(str(exc))[:140]}")
        return False


def ejecutar_auditoria_facebook(
    db_path: Path,
    salida_dir: Path,
    page_id: str,
    page_token: str,
    *,
    limit: int = 30,
    transport: HttpTransportProtocol | None = None,
    llm_router: LLMRouterProtocol | None = None,
    escanear_tendencias: bool = False,
    sincronizar_sheets: bool = False,
) -> dict[str, object]:
    """Ejecuta auditoría independiente de 5 agentes con visión, tendencias y observador editorial."""
    t0 = time.time()
    conn = inicializar_db_ecosistema(db_path)
    try:
        cliente = FacebookV27Client(page_id, page_token, transport=transport)
        page_stats = cliente.obtener_metricas_pagina_28d()
        ciudades = cliente.obtener_ciudades_seguidores()
        posts = cliente.sincronizar_posts(limit=limit)

        bandit_h = BanditHorariosPlataforma(conn, Plataforma.FACEBOOK)
        maduros = [p for p in posts if not p.datos_parciales]
        for mp in maduros:
            bandit_h.registrar_recompensa_slot(_parsear_ts(mp.timestamp_iso), mp.recompensa_normalizada_0_1())

        por_fmt: dict[str, list[float]] = {}
        por_dia: dict[str, list[float]] = {}
        scores_maduros = [p.score_fb() for p in maduros] or [0.0]
        med_global = statistics.median(scores_maduros)
        for mp in maduros:
            por_fmt.setdefault(mp.formato, []).append(mp.score_fb())
            por_dia.setdefault(mp.dia_es, []).append(mp.score_fb())

        ranking_ucb = calcular_ucb_subformatos(por_fmt)
        ranking_dias = sorted(
            [
                {"dia": d, "muestras": len(v), "mediana_bayesiana": mediana_bayesiana(v, med_global)}
                for d, v in por_dia.items()
            ],
            key=lambda x: float(str(x["mediana_bayesiana"])),
            reverse=True,
        )
        formato_lider = str(ranking_ucb[0]["subformato"]) if ranking_ucb else "REEL_9_16"

        coms_por_post: dict[str, list[dict[str, object]]] = {}
        for p in posts[:14]:
            if p.comments > 0:
                coms_por_post[p.post_id] = cliente.listar_comentarios_post(p.post_id)
        mineria = minar_comentarios_facebook(conn, coms_por_post, page_id=page_id)

        row_pend = conn.execute(
            "SELECT COUNT(*) AS n FROM leads_archivo WHERE plataforma = 'facebook' AND estado_envio = 'pendiente'"
        ).fetchone()
        leads_pend_fb = int(row_pend["n"]) if row_pend is not None else 0
        precursores = _calcular_precursores_fb(maduros or posts, page_stats, leads_pend_fb)
        mejores_horarios = resumen_horarios_plataforma(conn, Plataforma.FACEBOOK)
        reglas_editor_fb = obtener_reglas_estilo_editor(conn, Plataforma.FACEBOOK, max_reglas=6)

        tendencias = (
            escanear_tendencias_plataforma(
                conn,
                Plataforma.FACEBOOK,
                max_videos_vistos=2,
                sincronizar_sheets=sincronizar_sheets,
            )
            if escanear_tendencias
            else obtener_tendencias_cache(conn, Plataforma.FACEBOOK)
        )
        raw_vv_fb = tendencias.get("videos_vistos")
        vv_fb = raw_vv_fb[:2] if isinstance(raw_vv_fb, list) else []
        tend_txt = json.dumps(vv_fb, ensure_ascii=False)[:900]
        cambio_tend = str(tendencias.get("cambio_detectado") or "")

        ordenados = sorted(maduros or posts, key=lambda p: p.score_fb(), reverse=True)
        top_3 = ordenados[:3]
        peores_3 = ordenados[-3:] if len(ordenados) >= 6 else ordenados[-2:]
        thumbs_top: list[tuple[bytes, str]] = []
        thumbs_peor: list[tuple[bytes, str]] = []
        grid_imgs: list[bytes] = []
        cache_thumbs: dict[str, bytes] = {}
        if transport is None:
            def _bajar_thumb(u: str) -> bytes:
                if not u:
                    return b""
                if u not in cache_thumbs:
                    cache_thumbs[u] = descargar_miniatura_segura_bytes(u)
                return cache_thumbs[u]

            for idx, p in enumerate(top_3):
                thumbs_top.append((_bajar_thumb(p.thumbnail_url), f"TOP#{idx + 1} {p.formato[:6]} V:{p.views} Sh:{p.shares}"))
            for idx, p in enumerate(peores_3):
                thumbs_peor.append((_bajar_thumb(p.thumbnail_url), f"PEOR#{idx + 1} {p.formato[:6]} V:{p.views} Sh:{p.shares}"))
            for p in posts[:9]:
                gb = _bajar_thumb(p.thumbnail_url)
                if gb:
                    grid_imgs.append(gb)

        collage_jpg, n_collage = _construir_collage_desde_bytes(thumbs_top, thumbs_peor)
        grid_jpg, n_grid = construir_grid_3x3_bytes(grid_imgs, proporcion="3:4")

        router = llm_router if llm_router is not None else crear_router_ia_comite()
        ctx_metricas = json.dumps(
            {
                "page_28d": page_stats,
                "precursores": precursores,
                "ciudades": ciudades,
                "ranking_formatos_ucb": ranking_ucb,
                "ranking_dias": ranking_dias,
                "mejores_horarios": mejores_horarios[:5],
            },
            ensure_ascii=False,
        )
        pack_top_peor = json.dumps(
            {
                "top_3": [
                    {"fmt": p.formato, "views": p.views, "plays": p.plays_total, "replays": p.replays, "watch_s": p.avg_watch_s, "ret_ini_pct": p.retencion_inicial_pct, "shares": p.shares, "coms": p.comments, "msg": p.mensaje[:120]}
                    for p in top_3
                ],
                "peores_3": [
                    {"fmt": p.formato, "views": p.views, "plays": p.plays_total, "replays": p.replays, "watch_s": p.avg_watch_s, "ret_ini_pct": p.retencion_inicial_pct, "shares": p.shares, "coms": p.comments, "msg": p.mensaje[:120]}
                    for p in peores_3
                ],
            },
            ensure_ascii=False,
        )

        with ThreadPoolExecutor(max_workers=4) as ex:
            f1 = ex.submit(
                _llamar_agente_json,
                router,
                "FB Agente 1 (Algoritmo v27.0)",
                "Eres Analista Senior de Facebook Page v27.0 (público 35-65+ Murcia).",
                [("METRICAS_FB", ctx_metricas, 2400)],
                'SOLO JSON: {"nota_salud":7,"cuello_botella":"...","analisis_formatos":"...","mejor_horario_es":"..."}',
            )
            f2 = ex.submit(
                _llamar_agente_json,
                router,
                "FB Agente 2 (Top3 vs Peores3)",
                "Eres Editor Visual y de Copy para Facebook 35-65+ Murcia. Evalúa el collage Top 3 (arriba) vs Peores 3 (abajo).",
                [("DATOS_TOP_PEORES", pack_top_peor, 1800)],
                'SOLO JSON: {"por_que_funcionan_top":"...","por_que_fallan_peores":"...","ganchos_fb":["..."]}',
                img_jpg=(collage_jpg if n_collage >= 2 else b""),
                claves_req=("por_que_funcionan_top",),
            )
            f4 = ex.submit(
                _llamar_agente_json,
                router,
                "FB Agente 4 (Debate+ARCHIVO)",
                "Eres Especialista en Comunidad Facebook 35-65+ Murcia y embudo ARCHIVO.",
                [("COMENTARIOS_PREGUNTAS", json.dumps(mineria["preguntas_audiencia"], ensure_ascii=False), 1600)],
                'SOLO JSON: {"diagnostico_debate":"...","preguntas_clave":["..."]}',
            )
            f5 = ex.submit(
                _llamar_agente_json,
                router,
                "FB Agente 5 (Grid 3x3)",
                "Eres Director de Escaparate Facebook (Grid 3x3 3:4). Evalúa contraste, legibilidad móvil, logo/identidad y variedad.",
                [("RESUMEN_POSTS", f"posts={len(posts)}, miniaturas={n_grid}", 200)],
                'SOLO JSON: {"nota_escaparate":7,"diagnostico_grid_3x3":"...","ajuste_portadas":"..."}',
                img_jpg=(grid_jpg if n_grid >= 3 else b""),
                claves_req=("nota_escaparate", "diagnostico_grid_3x3"),
            )
            r1 = f1.result() or {
                "nota_salud": 7,
                "cuello_botella": f"Formato líder {formato_lider}; reforzar compartidos, replays y retención inicial en 35-65+.",
                "analisis_formatos": json.dumps(ranking_ucb, ensure_ascii=False)[:300],
            }
            r2 = f2.result() or {
                "por_que_funcionan_top": "Memoria local concreta, año visible y pregunta final.",
                "por_que_fallan_peores": "Ganchos genéricos o falta de contraste visual/marca.",
                "ganchos_fb": [],
            }
            r4 = f4.result() or {
                "diagnostico_debate": f"{mineria['nuevos_leads_archivo']} nuevos leads ARCHIVO detectados ({leads_pend_fb} pendientes).",
                "preguntas_clave": [],
            }
            r5 = f5.result() or {
                "nota_escaparate": "-",
                "diagnostico_grid_3x3": "Sin suficientes miniaturas full_picture para evaluar Grid.",
                "ajuste_portadas": "Incluir logo corporativo, año grande y escudo exacto.",
            }

        bloques_r3: list[tuple[str, str, int]] = [
            ("AGENTES_1_2_4_5", json.dumps({"ag1": r1, "ag2": r2, "ag4": r4, "ag5": r5}, ensure_ascii=False), 2600),
            ("PRECURSORES", json.dumps(precursores, ensure_ascii=False), 600),
            ("TENDENCIAS_REALES_VISTAS", tend_txt or "Sin escaneo reciente", 1000),
        ]
        if reglas_editor_fb:
            bloques_r3.append(("PREFERENCIAS_EDITOR_FB", reglas_editor_fb, 900))

        r3 = _llamar_agente_json(
            router,
            "FB Agente 3 (Estratega Jefe + Tendencias)",
            "Eres el Estratega Jefe de Facebook @lascorrelativasmurcianas (35-65+ Murcia).",
            bloques_r3,
            'SOLO JSON: {"diagnostico_estrategico":"...","resumen_ejecutivo":"...","plan_semanal":"...","que_potenciar":"...","que_corregir":"...","idea_modo_fb_nuevo":"..."}',
            tarea="estrategia",
            max_tokens=900,
        ) or {
            "diagnostico_estrategico": (
                f"Líder FB: {formato_lider}. Priorizar nostalgia verificada de Murcia, "
                "animación del documento original, logo/escudo y voz humana Charon/Alvaro."
            ),
            "resumen_ejecutivo": f"Enfoque 80% {formato_lider} / 20% prueba de modos nuevos basados en tendencias.",
            "plan_semanal": "Alternar Reels de archivo vivo, álbumes de láminas y debates locales.",
            "que_potenciar": "Replays en 0-3s, preguntas de memoria local, documento original.",
            "que_corregir": "Eliminar texto robótico y fotos de apoyo sin verificar.",
            "idea_modo_fb_nuevo": "Lupa cronológica sobre recorte original con año grande y escudo.",
        }

        diagnostico = str(r3.get("diagnostico_estrategico") or r3.get("resumen_ejecutivo") or "")

        auditoria: dict[str, object] = {
            "fecha_iso": utc_now_iso(),
            "plataforma": Plataforma.FACEBOOK.value,
            "modo_autonomia": obtener_modo_autonomia(conn, Plataforma.FACEBOOK).value,
            "confianza_piloto": bandit_h.resumen_confianza_piloto(),
            "cambio_tendencias": cambio_tend,
            "tiempo_s": round(time.time() - t0, 1),
            "page_media_view_28d": page_stats["page_media_view"],
            "page_total_media_view_unique_28d": page_stats["page_total_media_view_unique"],
            "page_post_engagements_28d": page_stats["page_post_engagements"],
            "page_follows": page_stats["page_follows"],
            "page_daily_follows_unique": page_stats["page_daily_follows_unique"],
            "page_daily_unfollows_unique": page_stats["page_daily_unfollows_unique"],
            "page_video_views_day": page_stats["page_video_views"],
            "ciudades_seguidores": ciudades,
            "posts_analizados": len(posts),
            "posts_maduros": len(maduros),
            "formato_lider": formato_lider,
            "ranking_ucb_formatos": ranking_ucb,
            "ranking_dias_fb": ranking_dias,
            "mejores_horarios_fb": mejores_horarios,
            "precursores_alcance_retencion": precursores,
            "nuevos_leads_archivo": mineria["nuevos_leads_archivo"],
            "thumbs_top_peor_count": n_collage,
            "grid_3x3_count": n_grid,
            "tendencias_resumen": tend_txt,
            "agente_1_algoritmo": r1,
            "agente_2_visual_copy": r2,
            "agente_3_estratega": r3,
            "agente_4_conversion": r4,
            "agente_5_grid_3x3": r5,
            "diagnostico_estrategico": diagnostico,
            "detalle_posts": [p.to_dict() for p in posts],
        }

        if sincronizar_sheets:
            auditoria["sync_sheets_ok"] = _guardar_en_sheets_seguro(auditoria, posts)

        escribir_json_atomico(salida_dir / "fb_auditoria.json", auditoria)
        escribir_json_atomico(
            salida_dir / "fb_horarios_optimos.json",
            {"fecha_iso": utc_now_iso(), "top_horarios": mejores_horarios},
        )
        escribir_json_atomico(salida_dir / "fb_mineria_comentarios.json", mineria)
        return auditoria
    finally:
        conn.close()


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Auditor independiente Facebook Page v4 (v27.0, plano omnicanal + visión)."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--salida-dir", type=Path, default=Path("estado"))
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--sincronizar-sheets", action="store_true")
    parser.add_argument("--no-tendencias", action="store_true")
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    page_id, page_token = resolver_page_id_y_token_fb()
    if not page_id or not page_token:
        raise SystemExit(
            f"No se pudo resolver la Página de Facebook (page_id_ok={bool(page_id)}, token_ok={bool(page_token)}). "
            "Revisa permisos pages_show_list / pages_read_engagement / read_insights de META_ACCESS_TOKEN."
        )

    res = ejecutar_auditoria_facebook(
        db_path=Path(args.db),
        salida_dir=Path(args.salida_dir),
        page_id=page_id,
        page_token=page_token,
        limit=int(args.limit),
        escanear_tendencias=not bool(args.no_tendencias),
        sincronizar_sheets=bool(args.sincronizar_sheets),
    )
    print(
        redactar_secretos(
            json.dumps(
                {
                    "ok": True,
                    "page_id_resuelto": page_id,
                    "modo_autonomia": res["modo_autonomia"],
                    "formato_lider": res["formato_lider"],
                    "posts_maduros": res["posts_maduros"],
                    "grid_3x3": res["grid_3x3_count"],
                    "collage_top_peor": res["thumbs_top_peor_count"],
                    "nuevos_leads_archivo": res["nuevos_leads_archivo"],
                }
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())