"""Especialistas unificados para TikTok y Threads / X (Visión + Tendencias + API v2).

Reemplaza y absorbe por completo `tiktok_publicador_api.py` (cero duplicación):
- Auditor independiente TikTok con VISIÓN REAL (`cover_image_url`: Grid 3x3 3:4 +
  Collage Top 3 vs Peores 3) + Radar de Tendencias propio + bandit horarios.
- Preparador TikTok (hook 0-1.5s + voz humana) + publicador API v2 (`SELF_ONLY` seguro)
  con sello criptográfico Telegram (`exigir_hash=True`).
- Auditor independiente Threads (replies/reposts/quotes + tendencias + bandit horarios).
- Generador de hilos patrimoniales Threads (<=500) / X (<=280) con derechos estrictos.
- Publicador encadenado Threads Graph API (`reply_to_id`) SOLO tras `Aceptar` (SHA-256).
- Sincronización segura Google Sheets (`Metricas_*`, `Auditoria_*`, `Feedback_*_Auto`).

Compatible con Python 3.12+, Astral ty 1.0, ruff y tests_sistema.py.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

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
    RespuestaHttp,
    UrllibJsonTransport,
    abrir_url_segura,
    construir_prompt_fuente_cerrada,
    crear_router_ia_comite,
    derechos_permite_imagen,
    escribir_json_atomico,
    inicializar_db_ecosistema,
    redactar_secretos,
    url_publica_segura,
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

TIKTOK_API_BASE = "https://open.tiktokapis.com/v2"
THREADS_API_BASE = "https://graph.threads.net/v1.0"
_ALLOWED_POST_HOSTS: frozenset[str] = frozenset({"open.tiktokapis.com", "graph.threads.net"})

CABECERAS_METRICAS_TK: list[str] = [
    "video_id", "timestamp_iso", "duracion_s", "titulo",
    "views", "likes", "comments", "shares", "score_tiktok", "datos_parciales",
]

CABECERAS_METRICAS_TH: list[str] = [
    "thread_id", "timestamp_iso", "views", "likes",
    "replies", "reposts", "quotes", "score_threads", "datos_parciales", "texto",
]


class PostJsonTransportProtocol(Protocol):
    """Transporte POST JSON inyectable para pruebas offline de TikTok/Threads."""

    def post_json(
        self,
        url: str,
        payload: dict[str, object],
        headers: dict[str, str] | None = None,
        timeout_s: float = 25.0,
    ) -> RespuestaHttp: ...


class UrllibPostJsonTransport:
    """Transporte stdlib POST JSON blindado (allowlist + DNS + sin redirects)."""

    def post_json(
        self,
        url: str,
        payload: dict[str, object],
        headers: dict[str, str] | None = None,
        timeout_s: float = 25.0,
    ) -> RespuestaHttp:
        try:
            parsed = urllib.parse.urlsplit(url.strip())
        except ValueError:
            return {"status": 0, "body": {"error": {"message": "URL inválida"}}}
        host = (parsed.hostname or "").lower()
        if parsed.scheme.lower() != "https" or host not in _ALLOWED_POST_HOSTS:
            return {"status": 0, "body": {"error": {"message": "URL fuera de allowlist TikTok/Threads."}}}
        if not url_publica_segura(url, verificar_dns=True):
            return {"status": 0, "body": {"error": {"message": "URL bloqueada por política SSRF/DNS"}}}

        req_headers = {"Content-Type": "application/json; charset=UTF-8", "Accept": "application/json"}
        if headers:
            req_headers.update(headers)
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")  # noqa: S310
        try:
            with abrir_url_segura(
                req,
                timeout_s=timeout_s,
                verificar_dns=True,
                permitir_redirects=False,
            ) as resp:
                raw = resp.read(2_000_000).decode("utf-8", errors="replace")
                dec: object = json.loads(raw) if raw.strip() else {}
                return {
                    "status": int(getattr(resp, "status", 200)),
                    "body": dec if isinstance(dec, dict) else {"data": dec},
                }
        except urllib.error.HTTPError as exc:
            try:
                raw_err = exc.read(32768).decode("utf-8", errors="replace")
            except OSError:
                raw_err = ""
            try:
                dec_e: object = json.loads(raw_err)
                return {
                    "status": int(exc.code),
                    "body": dec_e if isinstance(dec_e, dict) else {"error": redactar_secretos(raw_err)},
                }
            except json.JSONDecodeError:
                return {"status": int(exc.code), "body": {"error": redactar_secretos(raw_err)}}
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc_net:
            return {"status": 0, "body": {"error": redactar_secretos(str(exc_net))}}


@dataclass(frozen=True, slots=True)
class MetricaTikTok:
    """Métricas reales de un vídeo publicado en TikTok."""

    video_id: str
    titulo: str
    timestamp_iso: str
    duracion_s: int
    views: int
    likes: int
    comments: int
    shares: int
    datos_parciales: bool
    cover_image_url: str = ""

    def score_tiktok(self) -> float:
        if self.views <= 0:
            return 0.0
        shares_1k = (self.shares * 1000.0) / max(100, self.views)
        comments_1k = (self.comments * 1000.0) / max(100, self.views)
        likes_1k = (self.likes * 1000.0) / max(100, self.views)
        return round(
            (shares_1k * 3.8)
            + (comments_1k * 2.2)
            + (likes_1k * 0.8)
            + (math.log10(max(1, self.views) + 10.0) * 14.0),
            2,
        )

    def recompensa_normalizada_0_1(self) -> float:
        return max(0.0, min(self.score_tiktok() / 130.0, 1.0))

    def to_dict(self) -> dict[str, object]:
        d = asdict(self)
        d["score_tiktok"] = self.score_tiktok()
        return d


@dataclass(frozen=True, slots=True)
class MetricaThreads:
    """Métricas reales de una publicación/hilo de Threads."""

    thread_id: str
    texto: str
    timestamp_iso: str
    views: int
    likes: int
    replies: int
    reposts: int
    quotes: int
    datos_parciales: bool

    def score_threads(self) -> float:
        if self.views <= 0 and (self.replies + self.reposts + self.quotes) <= 0:
            return 0.0
        rep_1k = (self.replies * 1000.0) / max(100, self.views)
        repost_1k = ((self.reposts + self.quotes) * 1000.0) / max(100, self.views)
        return round(
            (repost_1k * 3.6)
            + (rep_1k * 3.0)
            + (math.log10(max(1, self.views) + 10.0) * 12.0),
            2,
        )

    def recompensa_normalizada_0_1(self) -> float:
        return max(0.0, min(self.score_threads() / 110.0, 1.0))

    def to_dict(self) -> dict[str, object]:
        d = asdict(self)
        d["score_threads"] = self.score_threads()
        return d


@dataclass(frozen=True, slots=True)
class PostHilo:
    """Publicación individual dentro de un hilo de Threads o X."""

    indice: int
    total: int
    texto: str
    imagen_url: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _extraer_int(valor: object) -> int:
    if isinstance(valor, bool):
        return int(valor)
    if isinstance(valor, (int, float)):
        return int(valor)
    if isinstance(valor, str):
        txt = valor.strip()
        if txt.isdigit():
            return int(txt)
        try:
            return int(float(txt))
        except ValueError:
            return 0
    return 0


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


def _acortar_hook(texto: str, max_len: int = 52) -> str:
    limpio = re.sub(r"\s+", " ", texto).strip(" .,:;")
    if len(limpio) <= max_len:
        return limpio
    corte = limpio[:max_len].rsplit(" ", 1)[0]
    return (corte if len(corte) >= 18 else limpio[:max_len]).rstrip(" ,.;:")


def _extraer_anio(texto: str) -> str:
    m = re.search(r"\b(16\d{2}|17\d{2}|18\d{2}|19\d{2}|20[0-2]\d)\b", texto)
    return m.group(1) if m is not None else ""


# =============================================================================
# 1. TIKTOK: AUDITORÍA CON VISIÓN + TENDENCIAS + PREPARACIÓN + PUBLICACIÓN v2
# =============================================================================


def ejecutar_auditoria_tiktok(
    db_path: Path,
    salida_dir: Path,
    tiktok_access_token: str,
    *,
    post_transport: PostJsonTransportProtocol | None = None,
    llm_router: LLMRouterProtocol | None = None,
    ahora_utc: datetime | None = None,
    escanear_tendencias: bool = False,
    sincronizar_sheets: bool = False,
) -> dict[str, object]:
    """Auditor independiente TikTok con visión real (`cover_image_url`) y tendencias."""
    ref = ahora_utc or datetime.now(timezone.utc)
    corte = ref - timedelta(hours=48)
    tr = post_transport or UrllibPostJsonTransport()
    resp = tr.post_json(
        (
            f"{TIKTOK_API_BASE}/video/list/?fields="
            "id,title,create_time,duration,view_count,like_count,comment_count,share_count,cover_image_url"
        ),
        {"max_count": 20},
        headers={"Authorization": f"Bearer {tiktok_access_token.strip()}"},
    )
    if resp["status"] == 0 or resp["status"] >= 400:
        raise RuntimeError(f"Error TikTok Video List ({resp['status']}): {redactar_secretos(str(resp['body']))}")

    data_obj = resp["body"].get("data")
    videos_raw = data_obj.get("videos") if isinstance(data_obj, dict) else []
    metricas: list[MetricaTikTok] = []
    por_dur: dict[str, list[float]] = {}

    conn = inicializar_db_ecosistema(db_path)
    try:
        bandit = BanditHorariosPlataforma(conn, Plataforma.TIKTOK)
        for v in videos_raw if isinstance(videos_raw, list) else []:
            if not isinstance(v, dict):
                continue
            vid = str(v.get("id") or "")
            if not vid:
                continue
            ts_unix = _extraer_int(v.get("create_time"))
            dt_pub = datetime.fromtimestamp(ts_unix, tz=timezone.utc) if ts_unix > 0 else ref
            parcial = dt_pub > corte
            dur = _extraer_int(v.get("duration"))
            mt = MetricaTikTok(
                video_id=vid,
                titulo=str(v.get("title") or ""),
                timestamp_iso=dt_pub.replace(microsecond=0).isoformat(),
                duracion_s=dur,
                views=_extraer_int(v.get("view_count")),
                likes=_extraer_int(v.get("like_count")),
                comments=_extraer_int(v.get("comment_count")),
                shares=_extraer_int(v.get("share_count")),
                datos_parciales=parcial,
                cover_image_url=str(v.get("cover_image_url") or ""),
            )
            metricas.append(mt)
            if not parcial:
                bucket = "CORTO_15_35S" if dur <= 35 else "MEDIO_36_60S"
                por_dur.setdefault(bucket, []).append(mt.score_tiktok())
                bandit.registrar_recompensa_slot(dt_pub, mt.recompensa_normalizada_0_1())

        ranking_ucb = calcular_ucb_subformatos(por_dur)
        tendencias = (
            escanear_tendencias_plataforma(conn, Plataforma.TIKTOK, max_videos_vistos=2, sincronizar_sheets=sincronizar_sheets)
            if escanear_tendencias
            else obtener_tendencias_cache(conn, Plataforma.TIKTOK)
        )
        raw_vv_tk = tendencias.get("videos_vistos")
        vv_tk = raw_vv_tk[:2] if isinstance(raw_vv_tk, list) else []
        tend_txt = json.dumps(vv_tk, ensure_ascii=False)[:900]

        # Portadas reales para VISIÓN (solo fuera de mocks offline).
        ordenados = sorted(metricas, key=lambda x: x.score_tiktok(), reverse=True)
        top_3 = ordenados[:3]
        peores_3 = ordenados[-3:] if len(ordenados) >= 6 else ordenados[-2:]
        thumbs_top: list[tuple[bytes, str]] = []
        thumbs_peor: list[tuple[bytes, str]] = []
        grid_imgs: list[bytes] = []
        if post_transport is None:
            for idx, m_tk in enumerate(top_3):
                thumbs_top.append((descargar_miniatura_segura_bytes(m_tk.cover_image_url), f"TOP#{idx + 1} {m_tk.duracion_s}s V:{m_tk.views}"))
            for idx, m_tk in enumerate(peores_3):
                thumbs_peor.append((descargar_miniatura_segura_bytes(m_tk.cover_image_url), f"PEOR#{idx + 1} {m_tk.duracion_s}s V:{m_tk.views}"))
            for m_tk in metricas[:9]:
                cb = descargar_miniatura_segura_bytes(m_tk.cover_image_url)
                if cb:
                    grid_imgs.append(cb)
        collage_jpg, n_col = _construir_collage_desde_bytes(thumbs_top, thumbs_peor)
        grid_jpg, n_grid = construir_grid_3x3_bytes(grid_imgs, proporcion="3:4")

        diagnostico = (
            "TikTok premia gancho textual visible 0-1,5s, subtítulos centrados y SEO por entidades locales."
        )
        diag_visual = "Sin suficientes portadas cover_image_url para visión."
        router = llm_router if llm_router is not None else crear_router_ia_comite()
        if router is not None and metricas:
            try:
                p_usr = construir_prompt_fuente_cerrada(
                    "Evalúa rendimiento TikTok (duración, compartidos, ganchos 0-1.5s) y tendencias reales.",
                    [
                        ("METRICAS_TIKTOK", json.dumps({"ranking": ranking_ucb, "top": [m.to_dict() for m in top_3]}, ensure_ascii=False), 1800),
                        ("TENDENCIAS_REALES", tend_txt or "Sin escaneo reciente", 900),
                    ],
                    'SOLO JSON: {"diagnostico":"...","hooks_sugeridos":["..."],"idea_modo_tiktok_nuevo":"..."}',
                )
                ia_d = router.generar_json(
                    "Analista algoritmo TikTok (@lascorrelativasmurcianas, documental histórico Murcia).",
                    p_usr,
                    tarea="auditar",
                    max_tokens=550,
                )
                txt = str(ia_d.get("diagnostico") or "").strip()
                if txt:
                    diagnostico = txt
            except RuntimeError:
                pass
            if (n_col >= 2 or n_grid >= 3) and hasattr(router, "analizar_imagen_json"):
                fn_img = getattr(router, "analizar_imagen_json", None)
                if callable(fn_img):
                    img_eval = grid_jpg if n_grid >= 3 else collage_jpg
                    try:
                        vis_r: object = fn_img(
                            img_eval,
                            "image/jpeg",
                            (
                                "Director de Escaparate TikTok (@lascorrelativasmurcianas). "
                                "Evalúa legibilidad móvil de portadas, contraste, hook textual e identidad de marca Murcia. "
                                'SOLO JSON: {"nota_visual":7,"diagnostico_visual":"..."}'
                            ),
                            max_seg=60,
                            max_tokens=450,
                            tarea="auditar",
                            nivel_razonamiento="LOW",
                            claves_requeridas=("diagnostico_visual",),
                        )
                        if isinstance(vis_r, dict):
                            diag_visual = str(vis_r.get("diagnostico_visual") or diag_visual)
                    except Exception:
                        pass

        horarios_tk = resumen_horarios_plataforma(conn, Plataforma.TIKTOK)
        auditoria: dict[str, object] = {
            "fecha_iso": utc_now_iso(),
            "plataforma": Plataforma.TIKTOK.value,
            "videos_analizados": len(metricas),
            "grid_3x3_count": n_grid,
            "collage_count": n_col,
            "ranking_ucb_duracion": ranking_ucb,
            "mejores_horarios_tiktok": horarios_tk,
            "diagnostico": diagnostico,
            "diagnostico_visual": diag_visual,
            "tendencias_resumen": tend_txt,
            "detalle": [m.to_dict() for m in metricas],
        }

        if sincronizar_sheets:
            cli = SheetsClienteSeguro.desde_entorno()
            if cli is not None:
                try:
                    cli.upsert_por_clave(
                        "Metricas_TikTok",
                        CABECERAS_METRICAS_TK,
                        [
                            [m.video_id, m.timestamp_iso, m.duracion_s, m.titulo[:120], m.views, m.likes, m.comments, m.shares, m.score_tiktok(), "SI" if m.datos_parciales else "NO"]
                            for m in metricas
                        ],
                        col_clave=0,
                    )
                    cli.upsert_por_clave(
                        "Auditoria_TikTok",
                        ["Metrica / Seccion", "Valor", "Detalle"],
                        [
                            ["AUDITORÍA TIKTOK (VISIÓN + TENDENCIAS)", auditoria["fecha_iso"], f"Vídeos: {len(metricas)}"],
                            ["Horarios óptimos (ES)", json.dumps(horarios_tk, ensure_ascii=False), f"Grid {n_grid}/9"],
                            ["Diagnóstico Algoritmo", diagnostico, ""],
                            ["Diagnóstico Visual (VISIÓN)", diag_visual, ""],
                            ["Tendencias vistas", tend_txt[:500], ""],
                        ],
                        col_clave=0,
                    )
                    cli.upsert_por_clave(
                        "Feedback_TikTok_Auto",
                        ["Fecha_ISO", "Top_Horarios_JSON", "Diagnostico", "Diagnostico_Visual", "Tendencias"],
                        [[str(auditoria["fecha_iso"])[:10], json.dumps(horarios_tk, ensure_ascii=False), diagnostico[:500], diag_visual[:400], tend_txt[:500]]],
                        col_clave=0,
                    )
                except Exception as exc_s:
                    print(f"   [Sheets TikTok] {redactar_secretos(str(exc_s))[:120]}")

        escribir_json_atomico(salida_dir / "tiktok_auditoria.json", auditoria)
        return auditoria
    finally:
        conn.close()


def construir_hook_tiktok(titulo: str, cofradia_o_tema: str, fecha_doc: str) -> str:
    """Construye gancho visual agresivo <=52 caracteres para 0-1,5 s."""
    anio = _extraer_anio(fecha_doc) or _extraer_anio(titulo)
    if "salzillo" in f"{titulo} {cofradia_o_tema}".lower():
        return _acortar_hook(f"NO TE CONTARON ESTO DE SALZILLO ({anio or 'S. XVIII'})")
    if anio:
        return _acortar_hook(f"MURCIA {anio}: EL DATO DEL ARCHIVO")
    return _acortar_hook(f"ARCHIVO REAL: {titulo.upper()}")


def preparar_tiktok_con_agentes(
    conn: sqlite3.Connection,
    pieza: PiezaBaseFuente,
    *,
    tg_hub: TelegramAprobacionHub | None = None,
    llm_router: LLMRouterProtocol | None = None,
) -> dict[str, object]:
    """Evalúa pieza con los agentes TikTok (tendencias + voz humana) y envía a Telegram."""
    res = evaluar_y_enviar_a_telegram(conn, pieza, Plataforma.TIKTOK, llm_router=llm_router)
    if bool(res.get("encolada_telegram")):
        hook = construir_hook_tiktok(pieza.titulo, pieza.cofradia_o_tema, pieza.fecha_doc)
        aid = str(res["aprobacion_id"])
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
            pd["hook"] = hook
            pd["hook_0_a_1_5s"] = hook
            conn.execute(
                "UPDATE telegram_aprobaciones SET payload_json = ? WHERE aprobacion_id = ?",
                (json.dumps(pd, ensure_ascii=False), aid),
            )
            conn.commit()
    if tg_hub is not None and bool(res.get("encolada_telegram")):
        tg_hub.enviar_pendientes_revision(max_envios=1)
    return res


def publicar_aprobadas_tiktok(
    conn: sqlite3.Connection,
    tiktok_access_token: str,
    *,
    privacy_level: str = "SELF_ONLY",
    dry_run: bool = False,
    tg_hub: TelegramAprobacionHub | None = None,
    post_transport: PostJsonTransportProtocol | None = None,
    ahora_utc: datetime | None = None,
    exigir_hash: bool = True,
) -> list[dict[str, object]]:
    """Publica en TikTok Content Posting API v2 SOLO tras `Aceptar` (SHA-256 válido)."""
    if tg_hub is not None:
        tg_hub.sincronizar_respuestas_telegram()

    pendientes = listar_aprobadas_en_ventana(
        conn, Plataforma.TIKTOK.value, ahora_utc=ahora_utc, exigir_hash=exigir_hash
    )
    if not pendientes:
        return []

    tr = post_transport or UrllibPostJsonTransport()
    priv_segura = (
        privacy_level
        if privacy_level in ("SELF_ONLY", "PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS")
        else "SELF_ONLY"
    )
    resultados: list[dict[str, object]] = []

    for item in pendientes:
        aid = str(item["aprobacion_id"])
        payload = item.get("payload")
        pd = payload if isinstance(payload, dict) else {}
        titulo_full = str(pd.get("copy_completo") or item.get("titulo") or "")[:2200]
        video_url = str(item.get("preview_url") or pd.get("video_salida") or "")
        if dry_run:
            resultados.append({"aprobacion_id": aid, "estado": "dry_run_listo", "privacy": priv_segura})
            continue
        if not tiktok_access_token.strip():
            resultados.append({"aprobacion_id": aid, "estado": "error", "error": "Falta TIKTOK_ACCESS_TOKEN."})
            continue
        if not video_url.startswith("https://") or not url_publica_segura(video_url, verificar_dns=True):
            resultados.append(
                {
                    "aprobacion_id": aid,
                    "estado": "bloqueado",
                    "motivo": "TikTok PULL_FROM_URL exige URL HTTPS pública en dominio verificado.",
                }
            )
            continue

        resp = tr.post_json(
            f"{TIKTOK_API_BASE}/post/publish/video/init/",
            {
                "post_info": {
                    "title": titulo_full,
                    "privacy_level": priv_segura,
                    "disable_duet": False,
                    "disable_comment": False,
                    "disable_stitch": False,
                    "video_cover_timestamp_ms": 150,
                },
                "source_info": {
                    "source": "PULL_FROM_URL",
                    "video_url": video_url,
                },
            },
            headers={"Authorization": f"Bearer {tiktok_access_token.strip()}"},
        )
        data_r = resp["body"].get("data")
        err_r = resp["body"].get("error")
        err_code = str(err_r.get("code") or "ok") if isinstance(err_r, dict) else "ok"
        pub_id = str(data_r.get("publish_id") or "") if isinstance(data_r, dict) else ""
        if resp["status"] == 200 and err_code == "ok" and pub_id:
            marcar_publicada(conn, aid, url_publicada=f"tiktok_publish_id:{pub_id}")
            resultados.append({"aprobacion_id": aid, "estado": "publicada", "publish_id": pub_id, "privacy": priv_segura})
        else:
            resultados.append({"aprobacion_id": aid, "estado": "error", "error": redactar_secretos(str(resp["body"]))[:240]})
    return resultados


# =============================================================================
# 2. THREADS / X: AUDITORÍA INDEPENDIENTE, HILOS CON DERECHOS Y PUBLICACIÓN
# =============================================================================


def _dividir_texto_chunks(texto: str, limite: int) -> list[str]:
    palabras = re.sub(r"\s+", " ", texto).strip().split()
    if not palabras:
        return []
    bloques: list[str] = []
    actual = ""
    for pal in palabras:
        cand = f"{actual} {pal}".strip() if actual else pal
        if len(cand) <= limite:
            actual = cand
        else:
            if actual:
                bloques.append(actual)
            actual = pal[:limite]
    if actual:
        bloques.append(actual)
    return bloques


def construir_hilo_editorial(
    titulo: str,
    cuerpo: str,
    fuente: str,
    *,
    red: str = "threads",
    derechos_uso: str = "SOLO_CITA_TEXTO",
    imagenes_hd: list[str] | None = None,
    enlace_catalogo: str = "",
) -> list[PostHilo]:
    """Construye hilo patrimonial para Threads (<=500) o X (<=280) respetando derechos."""
    red_norm = red.strip().lower()
    if red_norm not in ("threads", "x"):
        raise ValueError(f"Red no soportada para hilos: {red}")
    max_chars = 500 if red_norm == "threads" else 280
    util = max_chars - 10

    imgs_permitidas = (
        [u.strip() for u in (imagenes_hd or []) if u.strip().startswith("https://") and url_publica_segura(u, verificar_dns=False)]
        if derechos_permite_imagen(derechos_uso)
        else []
    )
    cuerpo_limpio, _, _ = validar_voz_y_guion_humano(cuerpo, contexto=red_norm)
    apertura = f"🧵 {titulo.strip()}\nFuente: {fuente.strip()}"
    trozos = _dividir_texto_chunks(cuerpo_limpio, util)
    cta = CTAS_POR_PLATAFORMA[Plataforma.THREADS if red_norm == "threads" else Plataforma.X]
    cierre = f"{cta}\n{enlace_catalogo.strip()}" if enlace_catalogo.strip() else cta

    crudos: list[str] = [apertura[:util]] + trozos + [cierre[:util]]
    total = len(crudos)
    return [
        PostHilo(
            indice=idx,
            total=total,
            texto=f"({idx}/{total}) {txt}",
            imagen_url=imgs_permitidas[idx - 1] if (idx - 1) < len(imgs_permitidas) else "",
        )
        for idx, txt in enumerate(crudos, start=1)
    ]


def ejecutar_auditoria_threads(
    db_path: Path,
    salida_dir: Path,
    threads_access_token: str,
    *,
    get_transport: HttpTransportProtocol | None = None,
    ahora_utc: datetime | None = None,
    escanear_tendencias: bool = False,
    sincronizar_sheets: bool = False,
) -> dict[str, object]:
    """Auditor independiente Threads: replies/reposts/quotes, tendencias y horarios propios."""
    ref = ahora_utc or datetime.now(timezone.utc)
    corte = ref - timedelta(hours=48)
    tr = get_transport or UrllibJsonTransport()
    tok = threads_access_token.strip()

    resp = tr.get_json(
        f"{THREADS_API_BASE}/me/threads",
        {"fields": "id,text,timestamp,permalink", "limit": "25", "access_token": tok},
    )
    if resp["status"] == 0 or resp["status"] >= 400:
        raise RuntimeError(f"Error Threads API ({resp['status']}): {redactar_secretos(str(resp['body']))}")
    items = resp["body"].get("data")
    metricas: list[MetricaThreads] = []

    conn = inicializar_db_ecosistema(db_path)
    try:
        bandit = BanditHorariosPlataforma(conn, Plataforma.THREADS)
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict):
                continue
            tid = str(it.get("id") or "")
            if not tid:
                continue
            ts_iso = str(it.get("timestamp") or utc_now_iso())
            dt_pub = _parsear_ts(ts_iso)
            parcial = dt_pub > corte

            ins = tr.get_json(
                f"{THREADS_API_BASE}/{tid}/insights",
                {"metric": "views,likes,replies,reposts,quotes", "access_token": tok},
            )
            vals_m: dict[str, int] = {}
            ins_data = ins["body"].get("data") if 0 < ins["status"] < 400 else []
            for entry in ins_data if isinstance(ins_data, list) else []:
                if not isinstance(entry, dict):
                    continue
                nom = str(entry.get("name") or "")
                vals = entry.get("values")
                if nom and isinstance(vals, list) and vals and isinstance(vals[0], dict):
                    vals_m[nom] = _extraer_int(vals[0].get("value"))

            mt = MetricaThreads(
                thread_id=tid,
                texto=str(it.get("text") or "")[:180],
                timestamp_iso=ts_iso,
                views=vals_m.get("views", 0),
                likes=vals_m.get("likes", 0),
                replies=vals_m.get("replies", 0),
                reposts=vals_m.get("reposts", 0),
                quotes=vals_m.get("quotes", 0),
                datos_parciales=parcial,
            )
            metricas.append(mt)
            if not parcial:
                bandit.registrar_recompensa_slot(dt_pub, mt.recompensa_normalizada_0_1())

        tendencias = (
            escanear_tendencias_plataforma(conn, Plataforma.THREADS, max_videos_vistos=1, sincronizar_sheets=sincronizar_sheets)
            if escanear_tendencias
            else obtener_tendencias_cache(conn, Plataforma.THREADS)
        )
        raw_vv_th = tendencias.get("videos_vistos")
        vv_th = raw_vv_th[:1] if isinstance(raw_vv_th, list) else []
        horarios_th = resumen_horarios_plataforma(conn, Plataforma.THREADS)
        auditoria: dict[str, object] = {
            "fecha_iso": utc_now_iso(),
            "plataforma": Plataforma.THREADS.value,
            "threads_analizados": len(metricas),
            "mejores_horarios_threads": horarios_th,
            "tendencias_resumen": json.dumps(vv_th, ensure_ascii=False)[:600],
            "detalle": [m.to_dict() for m in metricas],
        }

        if sincronizar_sheets:
            cli = SheetsClienteSeguro.desde_entorno()
            if cli is not None:
                try:
                    cli.upsert_por_clave(
                        "Metricas_Threads",
                        CABECERAS_METRICAS_TH,
                        [
                            [m.thread_id, m.timestamp_iso, m.views, m.likes, m.replies, m.reposts, m.quotes, m.score_threads(), "SI" if m.datos_parciales else "NO", m.texto]
                            for m in metricas
                        ],
                        col_clave=0,
                    )
                    cli.upsert_por_clave(
                        "Auditoria_Threads",
                        ["Metrica / Seccion", "Valor", "Detalle"],
                        [
                            ["AUDITORÍA THREADS", auditoria["fecha_iso"], f"Hilos: {len(metricas)}"],
                            ["Horarios óptimos (ES)", json.dumps(horarios_th, ensure_ascii=False), ""],
                            ["Tendencias", str(auditoria["tendencias_resumen"]), ""],
                        ],
                        col_clave=0,
                    )
                except Exception as exc_s:
                    print(f"   [Sheets Threads] {redactar_secretos(str(exc_s))[:120]}")

        escribir_json_atomico(salida_dir / "threads_auditoria.json", auditoria)
        return auditoria
    finally:
        conn.close()


def preparar_hilo_threads_con_agentes(
    conn: sqlite3.Connection,
    pieza: PiezaBaseFuente,
    *,
    imagenes_hd: list[str] | None = None,
    tg_hub: TelegramAprobacionHub | None = None,
    llm_router: LLMRouterProtocol | None = None,
) -> dict[str, object]:
    """Genera hilo con los agentes Threads y lo envía al Telegram del editor."""
    res = evaluar_y_enviar_a_telegram(conn, pieza, Plataforma.THREADS, llm_router=llm_router)
    if bool(res.get("encolada_telegram")):
        aid = str(res["aprobacion_id"])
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
            hilo = construir_hilo_editorial(
                str(pd.get("titulo") or pieza.titulo),
                str(pd.get("copy_cuerpo") or pieza.texto_base),
                pieza.fuente_documental,
                red="threads",
                derechos_uso=pieza.derechos_uso,
                imagenes_hd=imagenes_hd or ([pieza.imagen_url] if pieza.imagen_url else []),
                enlace_catalogo=str(pd.get("url_utm") or ""),
            )
            pd["hilo_posts"] = [p.to_dict() for p in hilo]
            pd["copy_completo"] = "\n\n".join(p.texto for p in hilo)
            conn.execute(
                "UPDATE telegram_aprobaciones SET payload_json = ? WHERE aprobacion_id = ?",
                (json.dumps(pd, ensure_ascii=False), aid),
            )
            conn.commit()
    if tg_hub is not None and bool(res.get("encolada_telegram")):
        tg_hub.enviar_pendientes_revision(max_envios=1)
    return res


def publicar_aprobadas_threads(
    conn: sqlite3.Connection,
    threads_user_id: str,
    threads_access_token: str,
    *,
    dry_run: bool = False,
    tg_hub: TelegramAprobacionHub | None = None,
    post_transport: PostJsonTransportProtocol | None = None,
    ahora_utc: datetime | None = None,
    exigir_hash: bool = True,
) -> list[dict[str, object]]:
    """Publica hilos encadenados en Threads Graph API SOLO tras `Aceptar` (SHA-256 válido)."""
    if tg_hub is not None:
        tg_hub.sincronizar_respuestas_telegram()

    pendientes = listar_aprobadas_en_ventana(
        conn, Plataforma.THREADS.value, ahora_utc=ahora_utc, exigir_hash=exigir_hash
    )
    if not pendientes:
        return []

    tr = post_transport or UrllibPostJsonTransport()
    uid = urllib.parse.quote(threads_user_id.strip(), safe="")
    tok = threads_access_token.strip()
    resultados: list[dict[str, object]] = []

    for item in pendientes:
        aid = str(item["aprobacion_id"])
        payload = item.get("payload")
        pd = payload if isinstance(payload, dict) else {}
        hilo_raw = pd.get("hilo_posts")
        posts = (
            [p for p in hilo_raw if isinstance(p, dict)]
            if isinstance(hilo_raw, list) and hilo_raw
            else [{"texto": str(pd.get("copy_completo") or item.get("titulo") or "")[:500], "imagen_url": ""}]
        )
        if dry_run:
            resultados.append({"aprobacion_id": aid, "estado": "dry_run_listo", "num_posts_hilo": len(posts)})
            continue

        prev_published_id = ""
        primer_id = ""
        error_hilo = ""
        for p_dict in posts:
            txt = str(p_dict.get("texto") or "")[:500]
            raw_img = str(p_dict.get("imagen_url") or "").strip()
            img_u = raw_img if (raw_img.startswith("https://") and url_publica_segura(raw_img, verificar_dns=True)) else ""
            create_payload: dict[str, object] = {
                "media_type": "IMAGE" if img_u else "TEXT",
                "text": txt,
                "access_token": tok,
            }
            if img_u:
                create_payload["image_url"] = img_u
            if prev_published_id:
                create_payload["reply_to_id"] = prev_published_id

            r_create = tr.post_json(f"{THREADS_API_BASE}/{uid}/threads", create_payload)
            creation_id = str(r_create["body"].get("id") or "")
            if r_create["status"] == 0 or r_create["status"] >= 400 or not creation_id:
                error_hilo = redactar_secretos(str(r_create["body"]))[:220]
                break

            time.sleep(2.0)

            r_pub = tr.post_json(
                f"{THREADS_API_BASE}/{uid}/threads_publish",
                {"creation_id": creation_id, "access_token": tok},
            )
            pub_id = str(r_pub["body"].get("id") or "")
            if r_pub["status"] == 0 or r_pub["status"] >= 400 or not pub_id:
                error_hilo = redactar_secretos(str(r_pub["body"]))[:220]
                break
            if not primer_id:
                primer_id = pub_id
            prev_published_id = pub_id

        if error_hilo or not primer_id:
            err_entry: dict[str, object] = {
                "aprobacion_id": aid,
                "estado": "error",
                "error": error_hilo or "Fallo publicando hilo",
            }
            if primer_id:
                err_entry["thread_id_parcial"] = primer_id
            resultados.append(err_entry)
        else:
            marcar_publicada(conn, aid, url_publicada=f"https://www.threads.net/post/{primer_id}")
            resultados.append({"aprobacion_id": aid, "estado": "publicada", "thread_id": primer_id, "posts_publicados": len(posts)})

    return resultados


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Auditores con visión y publicadores unificados TikTok + Threads."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--red", choices=("tiktok", "threads"), required=True)
    parser.add_argument("--modo", choices=("auditar", "publicar"), default="publicar")
    parser.add_argument("--salida-dir", type=Path, default=Path("estado"))
    parser.add_argument("--sincronizar-sheets", action="store_true")
    parser.add_argument("--no-tendencias", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    if args.red == "tiktok":
        tok_tk = os.environ.get("TIKTOK_ACCESS_TOKEN", "").strip()
        if args.modo == "auditar":
            if not tok_tk:
                raise SystemExit("Falta TIKTOK_ACCESS_TOKEN.")
            res_tk = ejecutar_auditoria_tiktok(
                Path(args.db),
                Path(args.salida_dir),
                tok_tk,
                escanear_tendencias=not bool(args.no_tendencias),
                sincronizar_sheets=bool(args.sincronizar_sheets),
            )
            print(redactar_secretos(json.dumps({"ok": True, "videos": res_tk["videos_analizados"], "grid_3x3": res_tk["grid_3x3_count"]})))
            return 0
        conn = inicializar_db_ecosistema(Path(args.db))
        try:
            tg_tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
            tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
            hub = TelegramAprobacionHub(conn, tg_tok, tg_chat) if (tg_tok and tg_chat) else None
            priv = os.environ.get("TIKTOK_PRIVACY_LEVEL", "SELF_ONLY").strip()
            out_tk = publicar_aprobadas_tiktok(
                conn, tok_tk or "dry_run", privacy_level=priv, dry_run=bool(args.dry_run), tg_hub=hub, exigir_hash=True
            )
            print(redactar_secretos(json.dumps({"ok": True, "resultados": out_tk}, ensure_ascii=False)))
            return 0
        finally:
            conn.close()

    tok_th = os.environ.get("THREADS_ACCESS_TOKEN", "").strip()
    uid_th = os.environ.get("THREADS_USER_ID", "me").strip()
    if args.modo == "auditar":
        if not tok_th:
            raise SystemExit("Falta THREADS_ACCESS_TOKEN.")
        res_th = ejecutar_auditoria_threads(
            Path(args.db),
            Path(args.salida_dir),
            tok_th,
            escanear_tendencias=not bool(args.no_tendencias),
            sincronizar_sheets=bool(args.sincronizar_sheets),
        )
        print(redactar_secretos(json.dumps({"ok": True, "threads": res_th["threads_analizados"]})))
        return 0

    conn = inicializar_db_ecosistema(Path(args.db))
    try:
        tg_tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        hub = TelegramAprobacionHub(conn, tg_tok, tg_chat) if (tg_tok and tg_chat) else None
        out_th = publicar_aprobadas_threads(
            conn, uid_th, tok_th or "dry_run", dry_run=bool(args.dry_run), tg_hub=hub, exigir_hash=True
        )
        print(redactar_secretos(json.dumps({"ok": True, "resultados": out_th}, ensure_ascii=False)))
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
