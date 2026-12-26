"""Eslabón preparador omnicanal — Conecta Sheets/Videoteca con Agentes y Telegram.

Flujo:
1. Lee `Libro_Paginas`, `Salzillo_Obras_Contratos` (y `Cola_Reels` solo para YT/TikTok,
   NUNCA para Facebook para evitar duplicar el espejo de `vigilante_publicador.yml`).
2. Lee `videoteca_clips` pendientes desde `estado/ecosistema.db`.
3. Filtra piezas ya registradas en `telegram_aprobaciones` (cero tokens repetidos).
4. Pasa candidatas por los 4 agentes de cada red activa con `llm_router=crear_router_ia_comite()`.
5. Envía las tarjetas aprobadas por Telegram para tu `Aceptar / Modificar / Rechazar`.

Compatible con Python 3.12+, Astral ty 1.0, ruff (F401,B,S) y tests_sistema.py.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import sqlite3
from pathlib import Path

from agentes_especialistas_plataforma import (
    PiezaBaseFuente,
    evaluar_y_enviar_a_telegram,
)
from ecosistema_contratos import (
    TABS_REALES,
    Plataforma,
    crear_router_ia_comite,
    escribir_json_atomico,
    inicializar_db_ecosistema,
    redactar_secretos,
    utc_now_iso,
)
from fb_publicador_aprobado import (
    piezas_desde_cola_reels,
    piezas_desde_libro_paginas,
    piezas_desde_salzillo_obras,
    piezas_desde_videoteca_clips,
)
from telegram_aprobacion_hub import (
    TelegramAprobacionHub,
    crear_aprobacion_id,
)
from tiktok_threads_especialistas import (
    preparar_hilo_threads_con_agentes,
    preparar_tiktok_con_agentes,
)
from youtube_especialista_y_docs import preparar_short_youtube

_PLATAFORMAS_SOPORTADAS = ("facebook", "youtube_shorts", "tiktok", "threads")


def _normalizar_sheet_id(raw: str) -> str:
    txt = str(raw or "").strip()
    if "/d/" in txt:
        return txt.split("/d/", 1)[1].split("/", 1)[0].strip()
    return txt


def _llamar_metodo(obj: object, nombre: str, *args: object, **kwargs: object) -> object:
    fn = getattr(obj, nombre, None)
    if not callable(fn):
        raise RuntimeError(f"El objeto no expone el método '{nombre}'.")
    return fn(*args, **kwargs)


def _crear_servicio_sheets() -> object | None:
    sa_raw = os.environ.get("GCP_SA_KEY", "").strip()
    if not sa_raw:
        return None
    if (
        importlib.util.find_spec("google.oauth2.service_account") is None
        or importlib.util.find_spec("googleapiclient.discovery") is None
    ):
        return None
    try:
        sa_info: object = json.loads(sa_raw)
        if not isinstance(sa_info, dict):
            return None
        sa_mod = importlib.import_module("google.oauth2.service_account")
        disc_mod = importlib.import_module("googleapiclient.discovery")
        creds_cls = getattr(sa_mod, "Credentials", None)
        if creds_cls is None:
            return None
        creds = _llamar_metodo(
            creds_cls,
            "from_service_account_info",
            sa_info,
            scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"],
        )
        return _llamar_metodo(
            disc_mod,
            "build",
            "sheets",
            "v4",
            credentials=creds,
            cache_discovery=False,
        )
    except Exception:
        return None


def _leer_rango_sheets(svc: object | None, sheet_id: str, rango: str) -> list[list[object]]:
    if svc is None or not sheet_id:
        return []
    try:
        ss = _llamar_metodo(svc, "spreadsheets")
        vals_api = _llamar_metodo(ss, "values")
        req = _llamar_metodo(vals_api, "get", spreadsheetId=sheet_id, range=rango)
        resp = _llamar_metodo(req, "execute")
        if not isinstance(resp, dict):
            return []
        raw_vals = resp.get("values")
        if not isinstance(raw_vals, list):
            return []
        return [fila for fila in raw_vals if isinstance(fila, list)]
    except Exception:
        return []


def _cargar_matriz_json(ruta: Path | None) -> list[list[object]]:
    if ruta is None or not ruta.is_file():
        return []
    try:
        decoded: object = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(decoded, dict):
        posible = decoded.get("values") or decoded.get("rows")
        decoded = posible if isinstance(posible, list) else []
    if not isinstance(decoded, list):
        return []
    return [fila for fila in decoded if isinstance(fila, list)]


def _ya_en_telegram(conn: sqlite3.Connection, plataforma: str, origen_id: str) -> bool:
    aid = crear_aprobacion_id(plataforma, origen_id)
    row = conn.execute(
        "SELECT 1 FROM telegram_aprobaciones WHERE aprobacion_id = ?",
        (aid,),
    ).fetchone()
    return row is not None


def _detectar_plataformas_activas(cli_plataformas: str) -> list[str]:
    if cli_plataformas.strip():
        pedidas = [p.strip().lower() for p in cli_plataformas.split(",") if p.strip()]
        return [p for p in pedidas if p in _PLATAFORMAS_SOPORTADAS]

    activas: list[str] = []
    if (
        os.environ.get("META_ACCESS_TOKEN", "").strip()
        or os.environ.get("FB_PAGE_TOKEN", "").strip()
        or os.environ.get("META_PAGE_ID", "").strip()
        or os.environ.get("FB_PAGE_ID", "").strip()
    ):
        activas.append("facebook")
    if (
        os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
        and os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
        and os.environ.get("YOUTUBE_OAUTH_REFRESH_TOKEN", "").strip()
    ):
        activas.append("youtube_shorts")
    if os.environ.get("TIKTOK_ACCESS_TOKEN", "").strip():
        activas.append("tiktok")
    if os.environ.get("THREADS_ACCESS_TOKEN", "").strip():
        activas.append("threads")
    return activas


def _filtrar_nuevas(
    conn: sqlite3.Connection,
    plataforma: str,
    piezas: list[PiezaBaseFuente],
) -> list[PiezaBaseFuente]:
    vistos: set[str] = set()
    salida: list[PiezaBaseFuente] = []
    for p in piezas:
        if p.origen_id in vistos:
            continue
        vistos.add(p.origen_id)
        if not _ya_en_telegram(conn, plataforma, p.origen_id):
            salida.append(p)
    return salida


def ejecutar_preparacion(
    conn: sqlite3.Connection,
    *,
    plataformas: list[str],
    rows_libro_paginas: list[list[object]],
    rows_salzillo_obras: list[list[object]],
    rows_cola_reels: list[list[object]],
    url_catalogo: str = "",
    max_por_plataforma: int = 2,
    dry_run: bool = False,
    tg_hub: TelegramAprobacionHub | None = None,
) -> dict[str, object]:
    """Evalúa candidatas nuevas por red y envía las aprobadas a Telegram."""
    router = None if dry_run else crear_router_ia_comite()
    p_libro = piezas_desde_libro_paginas(rows_libro_paginas, url_catalogo)
    p_salzillo = piezas_desde_salzillo_obras(rows_salzillo_obras, url_catalogo)
    p_clips = piezas_desde_videoteca_clips(conn, url_catalogo)
    p_reels = piezas_desde_cola_reels(rows_cola_reels, url_catalogo)

    # Facebook EXCLUYE Cola_Reels porque vigilante_publicador.yml ya espeja los Reels de IG.
    candidatas_por_red: dict[str, list[PiezaBaseFuente]] = {
        "facebook": _filtrar_nuevas(conn, "facebook", p_clips + p_libro + p_salzillo),
        "youtube_shorts": _filtrar_nuevas(
            conn,
            "youtube_shorts",
            [p for p in (p_clips + p_reels) if p.es_video and 0.0 < p.duracion_s < 60.0],
        ),
        "tiktok": _filtrar_nuevas(
            conn,
            "tiktok",
            [p for p in (p_clips + p_reels) if p.es_video],
        ),
        "threads": _filtrar_nuevas(conn, "threads", p_salzillo + p_libro),
    }

    resumen_redes: dict[str, dict[str, object]] = {}
    total_encoladas = 0

    for red in plataformas:
        cands = candidatas_por_red.get(red, [])
        if dry_run:
            resumen_redes[red] = {
                "candidatas_nuevas": len(cands),
                "seleccionadas_dry_run": [p.origen_id for p in cands[:max_por_plataforma]],
                "encoladas": 0,
                "rechazadas": 0,
            }
            continue

        encoladas: list[str] = []
        rechazadas: list[dict[str, object]] = []
        for pieza in cands:
            if len(encoladas) >= max_por_plataforma:
                break
            if red == "facebook":
                res = evaluar_y_enviar_a_telegram(
                    conn, pieza, Plataforma.FACEBOOK, llm_router=router
                )
            elif red == "youtube_shorts":
                res = preparar_short_youtube(conn, pieza, llm_router=router)
            elif red == "tiktok":
                res = preparar_tiktok_con_agentes(conn, pieza, llm_router=router)
            else:
                res = preparar_hilo_threads_con_agentes(conn, pieza, llm_router=router)

            if bool(res.get("aprobada_por_auditor")) and bool(res.get("encolada_telegram")):
                encoladas.append(str(res.get("aprobacion_id") or pieza.origen_id))
            else:
                rechazadas.append(
                    {
                        "origen_id": pieza.origen_id,
                        "motivo": str(res.get("motivo_rechazo") or "ya_existente_o_rechazada")[:180],
                    }
                )

        total_encoladas += len(encoladas)
        resumen_redes[red] = {
            "candidatas_nuevas": len(cands),
            "encoladas": len(encoladas),
            "ids_encoladas": encoladas,
            "rechazadas": len(rechazadas),
            "detalle_rechazos": rechazadas[:5],
        }

    enviadas_tg: list[str] = []
    if not dry_run and tg_hub is not None and total_encoladas > 0:
        enviadas_tg = tg_hub.enviar_pendientes_revision(max_envios=max(total_encoladas, 5))

    return {
        "generado_en": utc_now_iso(),
        "dry_run": dry_run,
        "ia_activa": router is not None,
        "plataformas_activas": plataformas,
        "total_encoladas": total_encoladas,
        "enviadas_telegram": enviadas_tg,
        "por_plataforma": resumen_redes,
    }


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Prepara propuestas desde Sheets/Videoteca y las envía a Telegram."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--plataformas", type=str, default="")
    parser.add_argument("--max-por-plataforma", type=int, default=2)
    parser.add_argument("--url-catalogo", type=str, default="")
    parser.add_argument("--libro-paginas-json", type=Path, default=None)
    parser.add_argument("--salzillo-obras-json", type=Path, default=None)
    parser.add_argument("--cola-reels-json", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--salida-json", type=Path, default=Path("estado/preparador_resultado.json"))
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    plataformas = _detectar_plataformas_activas(str(args.plataformas))
    if not plataformas:
        res_vacio: dict[str, object] = {
            "generado_en": utc_now_iso(),
            "ok": True,
            "aviso": "Ninguna plataforma conectada (faltan tokens de red).",
            "total_encoladas": 0,
        }
        escribir_json_atomico(Path(args.salida_json), res_vacio)
        print(json.dumps(res_vacio, ensure_ascii=False))
        return 0

    svc = _crear_servicio_sheets()
    sheet_id = _normalizar_sheet_id(os.environ.get("SHEET_ID", ""))

    rows_libro = (
        _cargar_matriz_json(args.libro_paginas_json)
        if args.libro_paginas_json is not None
        else _leer_rango_sheets(svc, sheet_id, f"'{TABS_REALES['libro_paginas']}'!A2:W")
    )
    rows_salzillo = (
        _cargar_matriz_json(args.salzillo_obras_json)
        if args.salzillo_obras_json is not None
        else _leer_rango_sheets(svc, sheet_id, f"'{TABS_REALES['salzillo_obras']}'!A2:L")
    )
    necesita_reels = any(p in plataformas for p in ("youtube_shorts", "tiktok"))
    rows_reels: list[list[object]] = []
    if necesita_reels:
        rows_reels = (
            _cargar_matriz_json(args.cola_reels_json)
            if args.cola_reels_json is not None
            else _leer_rango_sheets(svc, sheet_id, f"'{TABS_REALES['cola_reels']}'!A2:R")
        )

    url_cat = (args.url_catalogo or os.environ.get("LANDING_BASE_URL", "")).strip()
    conn = inicializar_db_ecosistema(Path(args.db))
    try:
        tg_tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        hub = TelegramAprobacionHub(conn, tg_tok, tg_chat) if (tg_tok and tg_chat) else None
        resumen = ejecutar_preparacion(
            conn,
            plataformas=plataformas,
            rows_libro_paginas=rows_libro,
            rows_salzillo_obras=rows_salzillo,
            rows_cola_reels=rows_reels,
            url_catalogo=url_cat,
            max_por_plataforma=max(1, int(args.max_por_plataforma)),
            dry_run=bool(args.dry_run),
            tg_hub=hub,
        )
    finally:
        conn.close()

    escribir_json_atomico(Path(args.salida_json), resumen)
    print(
        redactar_secretos(
            json.dumps(
                {
                    "ok": True,
                    "ia_activa": resumen["ia_activa"],
                    "plataformas": plataformas,
                    "total_encoladas": resumen["total_encoladas"],
                },
                ensure_ascii=False,
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())