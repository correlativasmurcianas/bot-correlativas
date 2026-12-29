"""Eslabón preparador omnicanal v2.0 — Plano Independiente + Videoteca + Autonomía.

Conecta Sheets/Videoteca con los especialistas de cada red, el plano de control
(`cola_editorial_plataforma`, `uso_por_plataforma`, `config_autonomia_plataforma`)
y Telegram como canal opcional de alertas:

1. Lee `Libro_Paginas`, `Salzillo_Obras_Contratos` y `Cola_Reels` vía `SheetsClienteSeguro`
   (Facebook EXCLUYE `Cola_Reels` para evitar duplicar el espejo de `vigilante_publicador.yml`).
2. Lee `videoteca_clips` válidos por plataforma respetando `videoteca_tombstones` y
   `uso_por_plataforma` (misma base documental, cero bloqueos cruzados).
3. Inyecta las reglas de estilo aprendidas por plataforma (`obtener_reglas_estilo_editor`)
   en los agentes compatibles.
4. Persiste cada pieza aprobada por el auditor en `cola_editorial_plataforma` con `paso_key`,
   `modo_video`, `dossier_fase1`, `lexico_condicional`, `score_juez` y `estado` gobernado
   por `ModoAutonomia` (`MANUAL | SEMIAUTOMATICO | PILOTO_AUTOMATICO` con freno fail-closed).
5. Adjunta `logo_url` corporativo y `escudo_url` EXACTO de la cofradía.
6. Telegram queda degradado a canal opcional de alertas (no bloquea el flujo).
7. Permite poblar `Cola_TikTok` antes de vincular OAuth (`--incluir-tiktok-pendiente`).

Compatible con Python 3.12+, ruff y Astral ty 1.0 (cero Any / cero # type: ignore).
"""

from __future__ import annotations

import argparse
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
    ModoAutonomia,
    Plataforma,
    clasificar_cofradia_key,
    clasificar_paso_murcia,
    crear_router_ia_comite,
    derechos_permite_video_monetizable,
    escribir_json_atomico,
    esta_usado_en_plataforma,
    extraer_drive_file_id,
    inicializar_db_ecosistema,
    marcar_uso_plataforma,
    obtener_modo_autonomia,
    obtener_reglas_estilo_editor,
    puede_autopublicar_fail_closed,
    redactar_secretos,
    utc_now_iso,
)
from fb_publicador_aprobado import (
    piezas_desde_cola_reels,
    piezas_desde_libro_paginas,
    piezas_desde_salzillo_obras,
    piezas_desde_videoteca_clips,
)
from radar_tendencias_y_visual_qa import cargar_activos_marca_corporativos
from sheets_drive_seguro import SheetsClienteSeguro
from telegram_aprobacion_hub import (
    TelegramAprobacionHub,
    crear_aprobacion_id,
)
from tiktok_threads_especialistas import (
    preparar_hilo_threads_con_agentes,
    preparar_tiktok_con_agentes,
)
from youtube_especialista_y_docs import preparar_short_youtube

_PLATAFORMAS_SOPORTADAS: tuple[str, ...] = ("facebook", "youtube_shorts", "tiktok", "threads")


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


def _detectar_plataformas_activas(
    cli_plataformas: str,
    *,
    incluir_tiktok_pendiente: bool = False,
) -> list[str]:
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
    if os.environ.get("TIKTOK_ACCESS_TOKEN", "").strip() or incluir_tiktok_pendiente:
        activas.append("tiktok")
    if os.environ.get("THREADS_ACCESS_TOKEN", "").strip():
        activas.append("threads")
    return activas


def _filtrar_nuevas_por_plataforma(
    conn: sqlite3.Connection,
    plataforma: str,
    piezas: list[PiezaBaseFuente],
) -> list[PiezaBaseFuente]:
    """Filtra solo lo ya usado/encolado en ESA plataforma (cero bloqueos cruzados)."""
    vistos: set[str] = set()
    salida: list[PiezaBaseFuente] = []
    for p in piezas:
        if p.origen_id in vistos:
            continue
        vistos.add(p.origen_id)
        if esta_usado_en_plataforma(conn, plataforma, p.origen_id):
            continue
        if _ya_en_telegram(conn, plataforma, p.origen_id):
            continue
        salida.append(p)
    return salida


def _resolver_estado_inicial_cola(
    conn: sqlite3.Connection,
    plataforma: str,
    pieza: PiezaBaseFuente,
    payload: dict[str, object],
) -> tuple[str, str]:
    """Aplica el interruptor `MANUAL | SEMIAUTOMATICO | PILOTO_AUTOMATICO` (fail-closed)."""
    grupo = "youtube" if plataforma.startswith("youtube") else plataforma
    modo = obtener_modo_autonomia(conn, grupo)
    if modo != ModoAutonomia.PILOTO_AUTOMATICO:
        return "PENDIENTE_REVISION", f"modo={modo.value}"

    derechos_ok = (
        derechos_permite_video_monetizable(pieza.derechos_uso) if pieza.es_video else True
    )
    juez_ok = str(payload.get("dictamen_juez_estado") or "").upper() == "VERIFICADO_OK"
    qa_vis_ok = bool(pieza.preview_url or pieza.imagen_url or payload.get("video_salida"))
    ok_pil, mot_pil = puede_autopublicar_fail_closed(
        conn,
        grupo,
        derechos_ok=derechos_ok,
        juez_fuente_cerrada_ok=juez_ok,
        qa_visual_ok=qa_vis_ok,
        cuota_ok=True,
    )
    if ok_pil:
        return "LISTO_PILOTO", "autopublicacion_autorizada_fail_closed_verde"
    return "PENDIENTE_REVISION", mot_pil


def _registrar_en_cola_omnicanal(
    conn: sqlite3.Connection,
    aprobacion_id: str,
    plataforma: str,
    pieza: PiezaBaseFuente,
    res_evaluacion: dict[str, object],
) -> str:
    """Persiste la pieza aprobada por el auditor en `cola_editorial_plataforma` y `uso_por_plataforma`."""
    raw_pay = res_evaluacion.get("payload")
    pay = {str(k): v for k, v in raw_pay.items()} if isinstance(raw_pay, dict) else {}
    if not pay:
        row_tg = conn.execute(
            "SELECT payload_json, score_auditor, preview_url FROM telegram_aprobaciones WHERE aprobacion_id = ?",
            (aprobacion_id,),
        ).fetchone()
        if row_tg is not None:
            try:
                dec: object = json.loads(str(row_tg["payload_json"] or "{}"))
                if isinstance(dec, dict):
                    pay = {str(k): v for k, v in dec.items()}
            except json.JSONDecodeError:
                pay = {}

    cof_k = clasificar_cofradia_key(pieza.cofradia_o_tema or pieza.titulo)
    paso_k, _ = clasificar_paso_murcia(f"{pieza.titulo} {pieza.texto_base[:400]}", cof_k)
    modo_v = str(pay.get("estilo_fb") or pay.get("modo_video") or plataforma.upper())
    media_url = str(pieza.preview_url or pay.get("video_salida") or pay.get("imagen_url") or "")
    estado_cola, nota_autonomia = _resolver_estado_inicial_cola(conn, plataforma, pieza, pay)
    score_val = float(str(res_evaluacion.get("score") or 0.0))
    ent_json = json.dumps(pay.get("entidades_apoyo") or [], ensure_ascii=False)
    ahora = utc_now_iso()

    conn.execute(
        """
        INSERT OR REPLACE INTO cola_editorial_plataforma (
            id_pieza, plataforma, modo_video, origen_pestana, origen_id,
            cofradia_key, paso_key, fecha_doc, fuente_documental, derechos_uso,
            titulo, hook, locucion, copy_completo, primer_comentario, url_utm,
            entidades_apoyo_json, media_url, drive_file_id, score_juez,
            dictamen_juez, lexico_condicional, dossier_fase1, estado,
            notas_editor, actualizado_en
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            aprobacion_id,
            plataforma,
            modo_v,
            pieza.origen_pestana,
            pieza.origen_id,
            cof_k,
            paso_k,
            pieza.fecha_doc,
            pieza.fuente_documental,
            pieza.derechos_uso,
            str(pay.get("titulo") or pieza.titulo)[:220],
            str(pay.get("hook") or "")[:240],
            str(pay.get("locucion") or "")[:6000],
            str(pay.get("copy_completo") or "")[:6000],
            str(pay.get("primer_comentario_sugerido") or "")[:1000],
            str(pay.get("url_utm") or "")[:500],
            ent_json,
            media_url,
            extraer_drive_file_id(media_url),
            score_val,
            str(pay.get("dictamen_juez_estado") or ""),
            1 if bool(pay.get("lexico_condicional_activo", False)) else 0,
            str(pay.get("dossier_fase1") or "")[:4000],
            estado_cola,
            nota_autonomia[:300],
            ahora,
        ),
    )
    marcar_uso_plataforma(
        conn,
        plataforma,
        pieza.origen_id,
        "EN_COLA",
        origen_pestana=pieza.origen_pestana,
        ref_publicacion=aprobacion_id,
        notas=estado_cola,
    )
    conn.commit()
    return estado_cola


def _adjuntar_marca_a_aprobacion(
    conn: sqlite3.Connection,
    aprobacion_id: str,
    pieza: PiezaBaseFuente,
    *,
    cliente_sheets: SheetsClienteSeguro | None = None,
) -> None:
    """Enriquece la propuesta con logo corporativo y escudo EXACTO de la cofradía."""
    row = conn.execute(
        "SELECT payload_json FROM telegram_aprobaciones WHERE aprobacion_id = ?",
        (aprobacion_id,),
    ).fetchone()
    if row is None:
        return
    try:
        dec: object = json.loads(str(row["payload_json"]))
        pd = {str(k): v for k, v in dec.items()} if isinstance(dec, dict) else {}
    except json.JSONDecodeError:
        return
    es_cofrade = bool(pd.get("es_contexto_semana_santa", True))
    logo_id, escudo_id = cargar_activos_marca_corporativos(
        pieza.cofradia_o_tema,
        es_cofrade=es_cofrade,
        cliente_sheets=cliente_sheets,
    )
    if logo_id and not pd.get("logo_url"):
        pd["logo_url"] = logo_id
    if escudo_id and not pd.get("escudo_url"):
        pd["escudo_url"] = escudo_id
    conn.execute(
        "UPDATE telegram_aprobaciones SET payload_json = ? WHERE aprobacion_id = ?",
        (json.dumps(pd, ensure_ascii=False), aprobacion_id),
    )
    conn.commit()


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
    cliente_sheets: SheetsClienteSeguro | None = None,
) -> dict[str, object]:
    """Evalúa candidatas independientes por red, aplica autonomía y sincroniza plano."""
    router = None if dry_run else crear_router_ia_comite()
    p_libro = piezas_desde_libro_paginas(rows_libro_paginas, url_catalogo)
    p_salzillo = piezas_desde_salzillo_obras(rows_salzillo_obras, url_catalogo)
    p_reels = piezas_desde_cola_reels(rows_cola_reels, url_catalogo)

    # Clips de Videoteca filtrados de forma independiente por plataforma (sin bloqueos cruzados).
    candidatas_por_red: dict[str, list[PiezaBaseFuente]] = {
        "facebook": _filtrar_nuevas_por_plataforma(
            conn,
            "facebook",
            piezas_desde_videoteca_clips(conn, url_catalogo, plataforma=Plataforma.FACEBOOK)
            + p_libro
            + p_salzillo,
        ),
        "youtube_shorts": _filtrar_nuevas_por_plataforma(
            conn,
            "youtube_shorts",
            [
                p
                for p in (
                    piezas_desde_videoteca_clips(conn, url_catalogo, plataforma=Plataforma.YOUTUBE_SHORTS)
                    + p_reels
                )
                if p.es_video and 0.0 < p.duracion_s < 60.0
            ],
        ),
        "tiktok": _filtrar_nuevas_por_plataforma(
            conn,
            "tiktok",
            [
                p
                for p in (
                    piezas_desde_videoteca_clips(conn, url_catalogo, plataforma=Plataforma.TIKTOK)
                    + p_reels
                )
                if p.es_video
            ],
        ),
        "threads": _filtrar_nuevas_por_plataforma(conn, "threads", p_salzillo + p_libro),
    }

    resumen_redes: dict[str, dict[str, object]] = {}
    total_encoladas = 0

    for red in plataformas:
        cands = candidatas_por_red.get(red, [])
        if dry_run:
            grupo = "youtube" if red.startswith("youtube") else red
            resumen_redes[red] = {
                "modo_autonomia": obtener_modo_autonomia(conn, grupo).value,
                "candidatas_nuevas": len(cands),
                "seleccionadas_dry_run": [p.origen_id for p in cands[:max_por_plataforma]],
                "encoladas": 0,
                "rechazadas": 0,
            }
            continue

        encoladas: list[str] = []
        estados_cola: dict[str, int] = {}
        rechazadas: list[dict[str, object]] = []
        for pieza in cands:
            if len(encoladas) >= max_por_plataforma:
                break
            if red == "facebook":
                cof_k = clasificar_cofradia_key(pieza.cofradia_o_tema)
                reglas_ed = obtener_reglas_estilo_editor(
                    conn, Plataforma.FACEBOOK, cofradia_key=cof_k
                )
                res = evaluar_y_enviar_a_telegram(
                    conn,
                    pieza,
                    Plataforma.FACEBOOK,
                    llm_router=router,
                    memoria_editorial_prompt=reglas_ed,
                )
            elif red == "youtube_shorts":
                res = preparar_short_youtube(conn, pieza, llm_router=router)
            elif red == "tiktok":
                res = preparar_tiktok_con_agentes(conn, pieza, llm_router=router)
            else:
                res = preparar_hilo_threads_con_agentes(conn, pieza, llm_router=router)

            if bool(res.get("aprobada_por_auditor")) and bool(res.get("encolada_telegram")):
                aid = str(res.get("aprobacion_id") or "") or crear_aprobacion_id(red, pieza.origen_id)
                _adjuntar_marca_a_aprobacion(conn, aid, pieza, cliente_sheets=cliente_sheets)
                est_c = _registrar_en_cola_omnicanal(conn, aid, red, pieza, res)
                estados_cola[est_c] = estados_cola.get(est_c, 0) + 1
                encoladas.append(aid)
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
            "estados_cola": estados_cola,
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
        description="Preparador omnicanal v2.0 (uso_por_plataforma + ModoAutonomia + Suite Web)."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--plataformas", type=str, default="")
    parser.add_argument("--max-por-plataforma", type=int, default=2)
    parser.add_argument("--url-catalogo", type=str, default="")
    parser.add_argument("--libro-paginas-json", type=Path, default=None)
    parser.add_argument("--salzillo-obras-json", type=Path, default=None)
    parser.add_argument("--cola-reels-json", type=Path, default=None)
    parser.add_argument("--incluir-tiktok-pendiente", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--salida-json", type=Path, default=Path("estado/preparador_resultado.json"))
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    incluir_tt = bool(args.incluir_tiktok_pendiente) or (
        os.environ.get("TIKTOK_PREPARAR_SIN_OAUTH", "").strip().lower() in ("1", "true", "si")
    )
    plataformas = _detectar_plataformas_activas(
        str(args.plataformas),
        incluir_tiktok_pendiente=incluir_tt,
    )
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

    cli_sh = SheetsClienteSeguro.desde_entorno()
    rows_libro: list[list[object]] = (
        _cargar_matriz_json(args.libro_paginas_json)
        if args.libro_paginas_json is not None
        else ([list(r) for r in cli_sh.leer_rango(TABS_REALES["libro_paginas"], "A2:W")] if cli_sh is not None else [])
    )
    rows_salzillo: list[list[object]] = (
        _cargar_matriz_json(args.salzillo_obras_json)
        if args.salzillo_obras_json is not None
        else ([list(r) for r in cli_sh.leer_rango(TABS_REALES["salzillo_obras"], "A2:L")] if cli_sh is not None else [])
    )
    necesita_reels = any(p in plataformas for p in ("youtube_shorts", "tiktok"))
    rows_reels: list[list[object]] = []
    if necesita_reels:
        rows_reels = (
            _cargar_matriz_json(args.cola_reels_json)
            if args.cola_reels_json is not None
            else ([list(r) for r in cli_sh.leer_rango(TABS_REALES["cola_reels"], "A2:R")] if cli_sh is not None else [])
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
            cliente_sheets=cli_sh,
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
