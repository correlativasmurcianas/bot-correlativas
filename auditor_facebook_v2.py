"""Archivo Nuevo #10 — Auditor independiente de Facebook Page (v27.0, 35-65+ Murcia).

Equivalente independiente de `auditor_ig.py` v5.2 para Facebook:
- No usa métricas retiradas en v27.0 (ni `page_impressions_unique` ni `impressions`).
- Autodescubre Page ID y Page Token desde META_ACCESS_TOKEN (/me/accounts y /me).
- Aprende sus propios días y horas óptimos en `slot_bandit_plataforma` (Europe/Madrid).
- Usa medianas bayesianas + UCB 80/20 por formato (Reel, Álbum, Enlace).
- Mina comentarios reales y disparadores `ARCHIVO` hacia Pilar 6.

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
import sqlite3
import statistics
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from agentes_especialistas_plataforma import (
    BanditHorariosPlataforma,
    DIAS_SEMANA_ES,
    calcular_ucb_subformatos,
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
    crear_router_ia_comite,
    escribir_json_atomico,
    hash_estable,
    inicializar_db_ecosistema,
    redactar_secretos,
    utc_now_iso,
    validar_peticion_meta_v27,
)

TZ_MADRID = ZoneInfo("Europe/Madrid")

METRICAS_PAGINA_FB_V27: tuple[str, ...] = (
    "page_media_view",
    "page_total_media_view_unique",
    "page_post_engagements",
    "page_follows",
)

_REGEX_ARCHIVO = re.compile(r"\barchivo[s]?\b", re.IGNORECASE)
_REGEX_PREGUNTA = re.compile(
    r"(\?|¿|\b(d[oó]nde|cu[aá]ndo|c[oó]mo|qui[eé]n|qu[eé]\s+calle|recuerd|sab[eé]is)\b)",
    re.IGNORECASE,
)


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

    def shares_por_1k(self) -> float:
        return round((self.shares * 1000.0) / max(100, self.views), 2)

    def comments_por_1k(self) -> float:
        return round((self.comments * 1000.0) / max(100, self.views), 2)

    def score_fb(self) -> float:
        """Puntuación enfocada al algoritmo 35-65+ de FB (compartidos y debate)."""
        if self.views <= 0 and (self.shares + self.comments + self.reactions) <= 0:
            return 0.0
        react_1k = (self.reactions * 1000.0) / max(100, self.views)
        return round(
            (self.shares_por_1k() * 3.5)
            + (self.comments_por_1k() * 2.5)
            + (react_1k * 0.9)
            + (math.log10(max(1, self.views) + 10.0) * 14.0),
            2,
        )

    def recompensa_normalizada_0_1(self) -> float:
        """Escala acotada [0, 1] para actualizar `slot_bandit_plataforma`."""
        return max(0.0, min(self.score_fb() / 120.0, 1.0))

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["shares_1k"] = self.shares_por_1k()
        data["comments_1k"] = self.comments_por_1k()
        data["score_fb"] = self.score_fb()
        return data


def _extraer_int(valor: object) -> int:
    if isinstance(valor, bool):
        return int(valor)
    if isinstance(valor, (int, float)):
        return int(valor)
    if isinstance(valor, str) and valor.strip().isdigit():
        return int(valor.strip())
    return 0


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

    # Respaldo: si seed_tok ya es un Page Access Token directo, /me devuelve 'category'.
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
    """Cliente de lectura para Página de Facebook (Meta Graph API v27.0)."""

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

    def obtener_metricas_pagina_28d(self) -> dict[str, int]:
        resp = self._get(
            f"{self._page_id}/insights",
            {"metric": ",".join(METRICAS_PAGINA_FB_V27), "period": "days_28"},
        )
        if resp["status"] == 0 or resp["status"] >= 400:
            resp = self._get(
                f"{self._page_id}/insights",
                {"metric": "page_media_view,page_post_engagements,page_follows", "period": "day"},
            )
        salida: dict[str, int] = {k: 0 for k in METRICAS_PAGINA_FB_V27}
        if resp["status"] == 0 or resp["status"] >= 400:
            return salida
        raw_data = resp["body"].get("data")
        if not isinstance(raw_data, list):
            return salida
        for item in raw_data:
            if not isinstance(item, dict):
                continue
            nom = str(item.get("name") or "")
            vals = item.get("values")
            if nom in salida and isinstance(vals, list) and vals and isinstance(vals[-1], dict):
                salida[nom] = _extraer_int(vals[-1].get("value"))
        return salida

    def listar_posts_recientes(self, limit: int = 30) -> list[dict[str, object]]:
        resp = self._get(
            f"{self._page_id}/published_posts",
            {
                "fields": (
                    "id,message,created_time,permalink_url,shares,"
                    "attachments{media_type,type},reactions.summary(total_count),"
                    "comments.summary(total_count)"
                ),
                "limit": str(max(1, min(limit, 50))),
            },
        )
        if resp["status"] == 0 or resp["status"] >= 400:
            msg = redactar_secretos(str(resp["body"]))
            raise RuntimeError(f"Error listando posts FB v27.0 ({resp['status']}): {msg}")
        data = resp["body"].get("data")
        return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []

    def obtener_views_post(self, post_id: str) -> int:
        resp = self._get(f"{post_id}/insights", {"metric": "post_media_view"})
        if resp["status"] == 0 or resp["status"] >= 400:
            return 0
        data = resp["body"].get("data")
        if isinstance(data, list) and data and isinstance(data[0], dict):
            vals = data[0].get("values")
            if isinstance(vals, list) and vals and isinstance(vals[0], dict):
                return _extraer_int(vals[0].get("value"))
        return 0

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
            shares_obj = p.get("shares")
            shares = _extraer_int(shares_obj.get("count")) if isinstance(shares_obj, dict) else 0
            react_obj = p.get("reactions")
            react_sum = react_obj.get("summary") if isinstance(react_obj, dict) else None
            reactions = _extraer_int(react_sum.get("total_count")) if isinstance(react_sum, dict) else 0
            com_obj = p.get("comments")
            com_sum = com_obj.get("summary") if isinstance(com_obj, dict) else None
            comments = _extraer_int(com_sum.get("total_count")) if isinstance(com_sum, dict) else 0
            views = self.obtener_views_post(pid)

            salida.append(
                MetricaPostFB(
                    post_id=pid,
                    permalink_url=str(p.get("permalink_url") or ""),
                    formato=_inferir_formato_fb(p),
                    timestamp_iso=ts_iso,
                    dia_es=DIAS_SEMANA_ES[dt_es.weekday()],
                    hora_es=dt_es.strftime("%H:%M"),
                    views=views,
                    reactions=reactions,
                    comments=comments,
                    shares=shares,
                    datos_parciales=dt_utc > corte,
                    mensaje=str(p.get("message") or ""),
                )
            )
        return salida


def minar_comentarios_facebook(
    conn: sqlite3.Connection,
    comentarios_por_post: dict[str, list[dict[str, object]]],
) -> dict[str, object]:
    """Extrae preguntas reales del público 35-65+ y leads ARCHIVO hacia Pilar 6."""
    ahora = utc_now_iso()
    nuevos_leads = 0
    preguntas: list[dict[str, object]] = []
    total_coms = 0

    for post_id, lista in comentarios_por_post.items():
        for com in lista:
            cid_raw = str(com.get("id") or "")
            texto = re.sub(r"\s+", " ", str(com.get("message") or "")).strip()
            if not cid_raw or not texto:
                continue
            total_coms += 1
            from_obj = com.get("from")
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
        "preguntas_audiencia": preguntas[:12],
    }


def _guardar_en_sheets_si_configurado(resumen_auditoria: dict[str, object]) -> None:
    """Sincroniza opcionalmente con Auditoria_FB / Feedback_FB_Auto si hay credenciales."""
    raw_sheet = os.environ.get("SHEET_ID", "").strip()
    sheet_id = raw_sheet.split("/d/")[1].split("/")[0] if "/d/" in raw_sheet else raw_sheet
    sa_raw = os.environ.get("GCP_SA_KEY", "").strip()
    if not sheet_id or not sa_raw or importlib.util.find_spec("googleapiclient") is None:
        return
    try:
        sa_mod = importlib.import_module("google.oauth2.service_account")
        disc_mod = importlib.import_module("googleapiclient.discovery")
        creds = sa_mod.Credentials.from_service_account_info(
            json.loads(sa_raw),
            scopes=["https://www.googleapis.com/auth/spreadsheets"],
        )
        svc = disc_mod.build("sheets", "v4", credentials=creds, cache_discovery=False)
        meta: dict[str, Any] = svc.spreadsheets().get(spreadsheetId=sheet_id).execute()
        tabs = {
            str(s["properties"]["title"])
            for s in meta.get("sheets", [])
            if isinstance(s, dict) and isinstance(s.get("properties"), dict)
        }
        for tab in ("Auditoria_FB", "Feedback_FB_Auto"):
            if tab not in tabs:
                svc.spreadsheets().batchUpdate(
                    spreadsheetId=sheet_id,
                    body={"requests": [{"addSheet": {"properties": {"title": tab}}}]},
                ).execute()
        filas_fb = [
            ["AUDITORÍA INDEPENDIENTE FACEBOOK v2 (35-65+ MURCIA)", str(resumen_auditoria.get("fecha_iso", ""))],
            ["Page Views 28d", str(resumen_auditoria.get("page_media_view_28d", 0))],
            ["Espectadores Únicos 28d", str(resumen_auditoria.get("page_total_media_view_unique_28d", 0))],
            ["Formato Líder (UCB 80/20)", str(resumen_auditoria.get("formato_lider", "-"))],
            ["Mejores Horarios FB (ES)", json.dumps(resumen_auditoria.get("mejores_horarios_fb", []), ensure_ascii=False)],
            ["Diagnóstico Estratega", str(resumen_auditoria.get("diagnostico_estrategico", ""))],
        ]
        svc.spreadsheets().values().update(
            spreadsheetId=sheet_id,
            range="'Auditoria_FB'!A1",
            valueInputOption="RAW",
            body={"values": filas_fb},
        ).execute()
        svc.spreadsheets().values().update(
            spreadsheetId=sheet_id,
            range="'Feedback_FB_Auto'!A1",
            valueInputOption="RAW",
            body={
                "values": [
                    ["Fecha_ES", "Formato_Lider", "Top_Horarios_JSON", "Nuevos_Leads_ARCHIVO", "Diagnostico"],
                    [
                        str(resumen_auditoria.get("fecha_iso", "")),
                        str(resumen_auditoria.get("formato_lider", "-")),
                        json.dumps(resumen_auditoria.get("mejores_horarios_fb", []), ensure_ascii=False),
                        str(resumen_auditoria.get("nuevos_leads_archivo", 0)),
                        str(resumen_auditoria.get("diagnostico_estrategico", "")),
                    ],
                ]
            },
        ).execute()
    except Exception as exc:
        print(f"   [Aviso Sheets FB] {redactar_secretos(str(exc))[:140]}")


def ejecutar_auditoria_facebook(
    db_path: Path,
    salida_dir: Path,
    page_id: str,
    page_token: str,
    *,
    limit: int = 30,
    transport: HttpTransportProtocol | None = None,
    llm_router: LLMRouterProtocol | None = None,
) -> dict[str, object]:
    """Ejecuta auditoría independiente completa de Facebook y aprende sus mejores horarios."""
    conn = inicializar_db_ecosistema(db_path)
    try:
        cliente = FacebookV27Client(page_id, page_token, transport=transport)
        page_stats = cliente.obtener_metricas_pagina_28d()
        posts = cliente.sincronizar_posts(limit=limit)

        bandit_h = BanditHorariosPlataforma(conn, Plataforma.FACEBOOK)
        maduros = [p for p in posts if not p.datos_parciales]
        for mp in maduros:
            dt_pub = _parsear_ts(mp.timestamp_iso)
            bandit_h.registrar_recompensa_slot(dt_pub, mp.recompensa_normalizada_0_1())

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
        for p in posts[:12]:
            if p.comments > 0:
                coms_por_post[p.post_id] = cliente.listar_comentarios_post(p.post_id)
        mineria = minar_comentarios_facebook(conn, coms_por_post)
        mejores_horarios = resumen_horarios_plataforma(conn, Plataforma.FACEBOOK)

        diagnostico = (
            f"Líder FB: {formato_lider}. En 35-65+ priorizar memoria local de Murcia, "
            "preguntas abiertas y enlaces a facsímiles para potenciar Compartir."
        )
        router = llm_router if llm_router is not None else crear_router_ia_comite()
        if router is not None and maduros:
            try:
                ia_diag = router.generar_json(
                    "Eres Director de Crecimiento Facebook (público 35-65+ Murcia). "
                    "Devuelve JSON {'diagnostico_estrategico': '...', 'recomendacion_copy': '...'}",
                    json.dumps(
                        {
                            "page_28d": page_stats,
                            "ranking_formatos_ucb": ranking_ucb,
                            "ranking_dias": ranking_dias,
                            "preguntas": mineria["preguntas_audiencia"],
                        },
                        ensure_ascii=False,
                    ),
                    tarea="auditar",
                    max_tokens=500,
                )
                txt_d = str(ia_diag.get("diagnostico_estrategico") or "").strip()
                if txt_d:
                    diagnostico = txt_d
            except RuntimeError:
                pass

        auditoria: dict[str, object] = {
            "fecha_iso": utc_now_iso(),
            "plataforma": Plataforma.FACEBOOK.value,
            "page_media_view_28d": page_stats["page_media_view"],
            "page_total_media_view_unique_28d": page_stats["page_total_media_view_unique"],
            "page_post_engagements_28d": page_stats["page_post_engagements"],
            "page_follows": page_stats["page_follows"],
            "posts_analizados": len(posts),
            "posts_maduros": len(maduros),
            "formato_lider": formato_lider,
            "ranking_ucb_formatos": ranking_ucb,
            "ranking_dias_fb": ranking_dias,
            "mejores_horarios_fb": mejores_horarios,
            "nuevos_leads_archivo": mineria["nuevos_leads_archivo"],
            "diagnostico_estrategico": diagnostico,
            "detalle_posts": [p.to_dict() for p in posts],
        }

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
        description="Auditor independiente Facebook Page v27.0 (35-65+ Murcia)."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--salida-dir", type=Path, default=Path("estado"))
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--sincronizar-sheets", action="store_true")
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    page_id, page_token = resolver_page_id_y_token_fb()
    if not page_id or not page_token:
        raise SystemExit(
            f"No se pudo resolver la Página de Facebook (page_id_ok={bool(page_id)}, token_ok={bool(page_token)}). "
            "Revisa permisos pages_show_list / pages_read_engagement de META_ACCESS_TOKEN."
        )

    res = ejecutar_auditoria_facebook(
        db_path=Path(args.db),
        salida_dir=Path(args.salida_dir),
        page_id=page_id,
        page_token=page_token,
        limit=int(args.limit),
    )
    if bool(args.sincronizar_sheets):
        _guardar_en_sheets_si_configurado(res)
    print(
        json.dumps(
            {
                "ok": True,
                "page_id_resuelto": page_id,
                "formato_lider": res["formato_lider"],
                "posts_maduros": res["posts_maduros"],
                "nuevos_leads_archivo": res["nuevos_leads_archivo"],
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())