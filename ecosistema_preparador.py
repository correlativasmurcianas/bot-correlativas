"""Eslabón preparador omnicanal v2.1 — Consejo Completo Multi-Agente + Suite Web.

Novedades v2.1:
- Procesador `procesar_pendientes_guion_desde_suite(...)`: toma TODA pieza en estado
  `PENDIENTE_GUION` / `SOLICITAR_GUION_IA` creada desde Suite Web (`Cola_FB`, `Cola_YT`,
  `Cola_TikTok`), hidrata su texto íntegro desde `Libro_Paginas` / `Salzillo` / `Videoteca`,
  y la pasa por el consejo completo de agentes comunicándose entre sí:
  1) Especialista Marketing/SEO (entidades, paleta oficial, CTA, URL UTM).
  2) Radar de Tendencias + Bandit Horarios + Observador de Estilo humano de esa red.
  3) Paleógrafo `[H1..Hn]` -> Léxico murciano condicional -> Guionista -> Juez fail-closed.
  4) Plan visual del modo elegido (`herramientas_lab.describir_modo_video`).
  Deja Título completo, Hook, Guion/Locución limpio, Copy SEO, Primer Comentario,
  Dossier Fase 1, Score y Dictamen escritos en `cola_editorial_plataforma` (`PENDIENTE_REVISION`).
- Aplica `obtener_reglas_estilo_editor` en TODAS las plataformas (FB, YT, TikTok, Threads).
- Mantiene `uso_por_plataforma` (cero bloqueos cruzados), `videoteca_tombstones`,
  `ModoAutonomia` fail-closed y TikTok preparado sin OAuth (`--incluir-tiktok-pendiente`).

Compatible con Python 3.12+, ruff y Astral ty 1.0 (cero Any / cero # type: ignore).
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import re
import sqlite3
from pathlib import Path

from agentes_especialistas_plataforma import (
    BanditHorariosPlataforma,
    PiezaBaseFuente,
    _hay_claves_ia_en_entorno,
    _resumir_tendencias_para_prompt,
    auditar_pieza_plataforma,
    especialista_marketing_plataforma,
    estratega_adaptar_pieza,
    evaluar_y_enviar_a_telegram,
)
from ecosistema_contratos import (
    IDX_LIBRO_PAGINAS,
    IDX_SALZILLO_OBRAS,
    TABS_REALES,
    ModoAutonomia,
    Plataforma,
    celda_segura,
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
from radar_tendencias_y_visual_qa import (
    cargar_activos_marca_corporativos,
    obtener_tendencias_cache,
)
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


def _describir_modo_seguro(modo_id: str) -> dict[str, object]:
    if importlib.util.find_spec("herramientas_lab") is not None:
        try:
            hl = importlib.import_module("herramientas_lab")
            fn = getattr(hl, "describir_modo_video", None)
            if callable(fn):
                res: object = fn(modo_id)
                if isinstance(res, dict):
                    return {str(k): v for k, v in res.items()}
        except Exception as e:
            print(f"   [ecosistema_preparador L97] {type(e).__name__}: {str(e)[:60]}")
    return {
        "id": modo_id,
        "nombre": modo_id,
        "aspecto": "16:9" if "16x9" in modo_id else "9:16",
        "duracion_objetivo": "25-60 s",
        "que_muestra": "Documento original animado con subtítulos y fuentes.",
    }


def _plataforma_enum(plat_raw: str) -> Plataforma:
    p = plat_raw.strip().lower()
    for e in Plataforma:
        if e.value == p:
            return e
    if p.startswith("youtube"):
        return Plataforma.YOUTUBE_SHORTS
    if p == "tiktok":
        return Plataforma.TIKTOK
    return Plataforma.FACEBOOK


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
    if not salida:
        return salida
    # Rotación equitativa: prioriza cofradías con menos piezas ya en esa plataforma.
    carga: dict[str, int] = {}
    for sql in (
        "SELECT cofradia_key, COUNT(*) AS n FROM cola_editorial_plataforma "
        "WHERE plataforma = ? GROUP BY cofradia_key",
        "SELECT cofradia_key, COUNT(*) AS n FROM programadas_plataforma "
        "WHERE plataforma = ? GROUP BY cofradia_key",
    ):
        for row in conn.execute(sql, (plataforma,)).fetchall():
            clave_c = str(row["cofradia_key"] or "otros")
            carga[clave_c] = carga.get(clave_c, 0) + int(row["n"])
    # Usos recientes por cofradía (últimas 50 entradas en cola para esta plataforma)
    # -> evita que una cofradía dominada (ej. salzill* -> jesus) acapare la rotación.
    usos_recientes_por_cofradia: dict[str, int] = {}
    for row in conn.execute(
        "SELECT cofradia_key FROM cola_editorial_plataforma "
        "WHERE plataforma = ? ORDER BY actualizado_en DESC LIMIT 50",
        (plataforma,),
    ).fetchall():
        clave_c = str(row["cofradia_key"] or "otros")
        usos_recientes_por_cofradia[clave_c] = (
            usos_recientes_por_cofradia.get(clave_c, 0) + 1
        )
    pares = list(enumerate(salida))
    pares.sort(
        key=lambda par: (
            carga.get(clasificar_cofradia_key(par[1].cofradia_o_tema), 0),
            usos_recientes_por_cofradia.get(
                clasificar_cofradia_key(par[1].cofradia_o_tema), 0
            ),
            par[0],
        )
    )
    return [p for _, p in pares]


def _resolver_estado_inicial_cola(
    conn: sqlite3.Connection,
    plataforma: str,
    pieza: PiezaBaseFuente,
    payload: dict[str, object],
) -> tuple[str, str]:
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


def _construir_resumen_notas_editor(
    *,
    modo_video: str,
    locucion: str,
    slot_madrid: str,
    dictamen_motivo: str,
) -> str:
    info_m = _describir_modo_seguro(modo_video)
    pals = len(re.findall(r"\S+", locucion))
    segs = max(12, round(pals / 2.35)) if pals else 0
    return (
        f"Modo {info_m.get('nombre', modo_video)} [{info_m.get('aspecto', '9:16')} · "
        f"dur. est. ~{segs}s ({pals} pal.)] · Muestra: {str(info_m.get('que_muestra', ''))[:160]} · "
        f"Horario Bandit: {slot_madrid} · Juez: {dictamen_motivo[:120]}"
    )[:440]


def _hidratar_pieza_desde_tablas(
    conn: sqlite3.Connection,
    row_cola: sqlite3.Row,
    *,
    rows_libro_paginas: list[list[object]],
    rows_salzillo_obras: list[list[object]],
    url_catalogo: str,
) -> PiezaBaseFuente:
    """Recupera la fuente COMPLETA sin truncar desde Libro_Paginas, Salzillo o Videoteca."""
    origen_id = str(row_cola["origen_id"] or "").strip()
    origen_pest = str(row_cola["origen_pestana"] or "").strip()
    plat_raw = str(row_cola["plataforma"] or "facebook").strip().lower()
    titulo_cur = str(row_cola["titulo"] or "").strip()
    texto_cur = str(row_cola["locucion"] or "").strip()
    fuente_cur = str(row_cola["fuente_documental"] or "").strip()
    fecha_cur = str(row_cola["fecha_doc"] or "").strip()
    cof_cur = str(row_cola["cofradia_key"] or "otros").strip()
    derechos_cur = str(row_cola["derechos_uso"] or "DOMINIO_PUBLICO_OK").strip()
    media_cur = str(row_cola["media_url"] or "").strip()
    dur_s = 0.0
    es_video = plat_raw in ("youtube_shorts", "youtube_long", "tiktok") or media_cur.lower().endswith(".mp4")

    # 1) Buscar en Libro_Paginas
    if origen_pest == "Libro_Paginas" or origen_id.startswith("LIB_"):
        for r in rows_libro_paginas:
            if celda_segura(r, IDX_LIBRO_PAGINAS["id_entrada"]) == origen_id:
                tit_full = celda_segura(r, IDX_LIBRO_PAGINAS["titulo_pagina"])
                txt_full = celda_segura(r, IDX_LIBRO_PAGINAS["texto_libro"])
                citas_raw = celda_segura(r, IDX_LIBRO_PAGINAS["citas_json"])
                per = celda_segura(r, IDX_LIBRO_PAGINAS["periodico"], fuente_cur or "Hemeroteca de Murcia")
                fec = celda_segura(r, IDX_LIBRO_PAGINAS["fecha_doc"]) or celda_segura(r, IDX_LIBRO_PAGINAS["anio"])
                cof_n = celda_segura(r, IDX_LIBRO_PAGINAS["cofradia_nombre"], cof_cur)
                der = celda_segura(r, IDX_LIBRO_PAGINAS["derechos_uso"], derechos_cur)
                rec_u = celda_segura(r, IDX_LIBRO_PAGINAS["recorte_url"])
                if tit_full:
                    titulo_cur = tit_full
                if txt_full:
                    texto_cur = txt_full + (f"\n\nCitas literales verificadas: {citas_raw}" if citas_raw and citas_raw != "[]" else "")
                fuente_cur = per
                fecha_cur = fec or fecha_cur
                cof_cur = cof_n
                derechos_cur = der
                media_cur = rec_u or media_cur
                break

    # 2) Buscar en Salzillo_Obras_Contratos
    elif origen_pest == "Salzillo_Obras_Contratos" or origen_id.startswith("SALZ_"):
        for r in rows_salzillo_obras:
            anio = celda_segura(r, IDX_SALZILLO_OBRAS["anio"])
            sig = celda_segura(r, IDX_SALZILLO_OBRAS["signatura"])
            if origen_id in (f"SALZ_{anio}_{sig}", sig):
                fecha = celda_segura(r, IDX_SALZILLO_OBRAS["fecha"], anio)
                autor = celda_segura(r, IDX_SALZILLO_OBRAS["autor"], "Francisco Salzillo")
                obra = celda_segura(r, IDX_SALZILLO_OBRAS["obra"])
                com = celda_segura(r, IDX_SALZILLO_OBRAS["comitente"])
                lug = celda_segura(r, IDX_SALZILLO_OBRAS["lugar"], "Murcia")
                imp = celda_segura(r, IDX_SALZILLO_OBRAS["importe_literal"])
                dr = celda_segura(r, IDX_SALZILLO_OBRAS["url_drive"])
                if obra:
                    titulo_cur = f"Salzillo ({fecha}): {obra}"
                    texto_cur = (
                        f"Protocolo notarial de {fecha} ({sig}): encargo de «{obra}» a {autor}"
                        + (f" para {com}" if com else "")
                        + f" en {lug}."
                        + (f" Importe documentado: {imp}." if imp and "ilegible" not in imp.lower() else "")
                    )
                    fuente_cur = f"AGRM {sig}"
                    fecha_cur = fecha
                    derechos_cur = "DOMINIO_PUBLICO_OK"
                    media_cur = dr or media_cur
                break

    # 3) Buscar en Videoteca_Clips
    elif origen_pest == "Videoteca_Clips" or origen_id.startswith(("CLIP_", "VID_")) or not texto_cur:
        clip_r = conn.execute(
            """
            SELECT c.inicio_s, c.fin_s, c.cofradia_key, c.anio_verificado,
                   c.paso_o_lugar, c.paso_nombre, c.hecho_verificado,
                   c.ruta_mp4, v.fuente, v.derechos_video
            FROM videoteca_clips c
            JOIN videoteca_indice v ON v.video_key = c.video_key
            WHERE c.clip_id = ?
            """,
            (origen_id,),
        ).fetchone()
        if clip_r is not None:
            dur_s = max(0.0, float(clip_r["fin_s"] or 0.0) - float(clip_r["inicio_s"] or 0.0))
            es_video = True
            paso_n = str(clip_r["paso_nombre"] or clip_r["paso_o_lugar"] or "").strip()
            anio_c = str(clip_r["anio_verificado"] or "").strip()
            if paso_n:
                titulo_cur = f"{paso_n} ({anio_c or 'Archivo'})"
            texto_cur = str(clip_r["hecho_verificado"] or texto_cur)
            fuente_cur = str(clip_r["fuente"] or fuente_cur)
            fecha_cur = anio_c or fecha_cur
            cof_cur = str(clip_r["cofradia_key"] or cof_cur)
            derechos_cur = str(clip_r["derechos_video"] or derechos_cur)
            media_cur = str(clip_r["ruta_mp4"] or media_cur)

    # Si es DocumentalYT16x9 sin vídeo aún, asegurar duración >= 480s solo si hay texto suficiente o marcar cápsula
    if plat_raw == "youtube_long" and dur_s <= 0.0:
        dur_s = 0.0  # Se ensambla posteriormente desde videoteca_clips o como cápsula documental

    return PiezaBaseFuente(
        origen_id=origen_id or str(row_cola["id_pieza"]),
        origen_pestana=origen_pest or "Suite_Web",
        titulo=titulo_cur or "Documento de Murcia",
        cofradia_o_tema=cof_cur,
        fecha_doc=fecha_cur,
        fuente_documental=fuente_cur or "Archivo de Murcia",
        texto_base=texto_cur or titulo_cur,
        derechos_uso=derechos_cur,
        es_video=es_video,
        duracion_s=dur_s,
        preview_url=media_cur,
        imagen_url="" if es_video else media_cur,
        url_catalogo=url_catalogo,
    )


def procesar_pendientes_guion_desde_suite(
    conn: sqlite3.Connection,
    *,
    rows_libro_paginas: list[list[object]],
    rows_salzillo_obras: list[list[object]],
    url_catalogo: str = "",
    max_items: int = 8,
    dry_run: bool = False,
) -> dict[str, object]:
    """Ejecuta el consejo completo de agentes sobre toda pieza `PENDIENTE_GUION` de la Suite Web."""
    rows = conn.execute(
        """
        SELECT * FROM cola_editorial_plataforma
        WHERE estado IN ('PENDIENTE_GUION', 'SOLICITAR_GUION_IA')
        ORDER BY actualizado_en ASC
        LIMIT ?
        """,
        (max(1, max_items),),
    ).fetchall()
    if not rows:
        return {"procesadas": 0, "listas_revision": 0, "rechazadas_rigor": 0, "detalle": []}

    router = None if (dry_run or not _hay_claves_ia_en_entorno()) else crear_router_ia_comite()
    ahora = utc_now_iso()
    listas = 0
    rechazadas = 0
    detalle: list[dict[str, object]] = []

    for r in rows:
        pid = str(r["id_pieza"])
        plat_raw = str(r["plataforma"] or "facebook").strip().lower()
        plat_enum = _plataforma_enum(plat_raw)
        modo_v = str(r["modo_video"] or "").strip() or (
            "DocumentalYT16x9" if plat_enum == Plataforma.YOUTUBE_LONG else plat_enum.value
        )
        pieza = _hidratar_pieza_desde_tablas(
            conn,
            r,
            rows_libro_paginas=rows_libro_paginas,
            rows_salzillo_obras=rows_salzillo_obras,
            url_catalogo=url_catalogo,
        )
        if dry_run:
            detalle.append({"id_pieza": pid, "plataforma": plat_raw, "estado": "dry_run_pendiente"})
            continue

        cof_k = clasificar_cofradia_key(pieza.cofradia_o_tema or pieza.titulo)
        paso_k, _ = clasificar_paso_murcia(f"{pieza.titulo} {pieza.texto_base[:400]}", cof_k)
        analista = BanditHorariosPlataforma(conn, plat_enum)
        slot = analista.elegir_slot_optimo()
        mkt = especialista_marketing_plataforma(pieza, plat_enum)
        tend_res = _resumir_tendencias_para_prompt(obtener_tendencias_cache(conn, plat_enum))
        reglas_ed = obtener_reglas_estilo_editor(conn, plat_enum, cofradia_key=cof_k)

        adapt = estratega_adaptar_pieza(
            pieza,
            plat_enum,
            mkt,
            llm_router=router,
            notas_editor=str(r["notas_editor"] or ""),
            tendencias_resumen=tend_res,
            memoria_editorial_prompt=reglas_ed,
        )
        aud = auditar_pieza_plataforma(pieza, adapt, plat_enum, llm_router=router)

        tit_ok = str(adapt.get("titulo") or pieza.titulo).strip()[:240]
        hook_ok = str(adapt.get("hook") or "").strip()[:180]
        loc_ok = str(adapt.get("copy_cuerpo") or pieza.texto_base).strip()
        copy_ok = str(adapt.get("copy_completo") or loc_ok).strip()
        com_ok = str(adapt.get("primer_comentario_sugerido") or "").strip()
        url_utm = str(mkt.get("url_utm") or "")
        dossier_f1 = str(adapt.get("dossier_fase1") or "")
        dictamen_adapt = str(adapt.get("dictamen_juez_estado") or "").strip().upper()
        if aud.aprobado:
            dictamen_j = dictamen_adapt or "APROBADO"
        elif dictamen_adapt.startswith("RECHAZADO"):
            dictamen_j = dictamen_adapt
        else:
            dictamen_j = "RECHAZADO_RIGOR"
        lex_cond = 1 if bool(adapt.get("lexico_condicional_activo", False)) else 0

        if aud.aprobado:
            est_fin, mot_aut = _resolver_estado_inicial_cola(conn, plat_raw, pieza, adapt)
            notas_fin = _construir_resumen_notas_editor(
                modo_video=modo_v,
                locucion=loc_ok,
                slot_madrid=slot.slot_madrid_str,
                dictamen_motivo=f"{aud.motivo} | {mot_aut}",
            )
            listas += 1
        else:
            est_fin = "RECHAZADO_RIGOR"
            notas_fin = f"JUEZ FRENÓ PIEZA: {aud.motivo}"[:440]
            rechazadas += 1

        conn.execute(
            """
            UPDATE cola_editorial_plataforma
            SET modo_video = ?, cofradia_key = ?, paso_key = ?,
                fecha_doc = ?, fuente_documental = ?, derechos_uso = ?,
                titulo = ?, hook = ?, locucion = ?, copy_completo = ?,
                primer_comentario = ?, url_utm = ?, media_url = ?,
                drive_file_id = ?, score_juez = ?, dictamen_juez = ?,
                lexico_condicional = ?, dossier_fase1 = ?, estado = ?,
                notas_editor = ?, actualizado_en = ?
            WHERE id_pieza = ?
            """,
            (
                modo_v,
                cof_k,
                paso_k,
                pieza.fecha_doc,
                pieza.fuente_documental,
                pieza.derechos_uso,
                tit_ok,
                hook_ok,
                loc_ok[:12000],
                copy_ok[:12000],
                com_ok[:800],
                url_utm[:500],
                pieza.preview_url,
                extraer_drive_file_id(pieza.preview_url),
                float(aud.score_1_10),
                dictamen_j,
                lex_cond,
                dossier_f1[:4000],
                est_fin,
                notas_fin,
                ahora,
                pid,
            ),
        )
        marcar_uso_plataforma(
            conn,
            plat_raw,
            pieza.origen_id,
            "EN_COLA" if aud.aprobado else "DESCARTADO",
            origen_pestana=pieza.origen_pestana,
            ref_publicacion=pid,
            notas=est_fin,
        )
        detalle.append(
            {
                "id_pieza": pid,
                "plataforma": plat_raw,
                "estado": est_fin,
                "score_juez": aud.score_1_10,
                "dictamen": dictamen_j,
            }
        )

    conn.commit()
    return {
        "procesadas": len(rows),
        "listas_revision": listas,
        "rechazadas_rigor": rechazadas,
        "detalle": detalle,
    }


def _registrar_en_cola_omnicanal(
    conn: sqlite3.Connection,
    aprobacion_id: str,
    plataforma: str,
    pieza: PiezaBaseFuente,
    res_evaluacion: dict[str, object],
) -> str:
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
    loc_limpia = str(pay.get("copy_cuerpo") or pay.get("locucion") or "")
    notas_full = _construir_resumen_notas_editor(
        modo_video=modo_v,
        locucion=loc_limpia,
        slot_madrid=str(res_evaluacion.get("slot_propuesto_madrid") or "-"),
        dictamen_motivo=f"{pay.get('dictamen_juez_motivo') or 'OK'} | {nota_autonomia}",
    )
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
            str(pay.get("titulo") or pieza.titulo)[:240],
            str(pay.get("hook") or "")[:180],
            loc_limpia[:12000],
            str(pay.get("copy_completo") or "")[:12000],
            str(pay.get("primer_comentario_sugerido") or "")[:800],
            str(pay.get("url_utm") or "")[:500],
            ent_json,
            media_url,
            extraer_drive_file_id(media_url),
            score_val,
            str(pay.get("dictamen_juez_estado") or ""),
            1 if bool(pay.get("lexico_condicional_activo", False)) else 0,
            str(pay.get("dossier_fase1") or "")[:4000],
            estado_cola,
            notas_full,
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
    procesar_pendientes_suite: bool = True,
) -> dict[str, object]:
    """Completa guiones `PENDIENTE_GUION` de la Suite Web y prepara nuevas candidatas por red."""
    suite_res = (
        procesar_pendientes_guion_desde_suite(
            conn,
            rows_libro_paginas=rows_libro_paginas,
            rows_salzillo_obras=rows_salzillo_obras,
            url_catalogo=url_catalogo,
            max_items=10,
            dry_run=dry_run,
        )
        if procesar_pendientes_suite
        else {"procesadas": 0, "listas_revision": 0, "rechazadas_rigor": 0, "detalle": []}
    )

    router = None if (dry_run or not _hay_claves_ia_en_entorno()) else crear_router_ia_comite()
    p_libro = piezas_desde_libro_paginas(rows_libro_paginas, url_catalogo)
    p_salzillo = piezas_desde_salzillo_obras(rows_salzillo_obras, url_catalogo)
    p_reels = piezas_desde_cola_reels(rows_cola_reels, url_catalogo)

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
            plat_e = _plataforma_enum(red)
            cof_k = clasificar_cofradia_key(pieza.cofradia_o_tema)
            reglas_ed = obtener_reglas_estilo_editor(conn, plat_e, cofradia_key=cof_k)

            if red == "facebook":
                res = evaluar_y_enviar_a_telegram(
                    conn,
                    pieza,
                    Plataforma.FACEBOOK,
                    llm_router=router,
                    memoria_editorial_prompt=reglas_ed,
                )
            elif red == "youtube_shorts":
                res = preparar_short_youtube(
                    conn,
                    pieza,
                    llm_router=router,
                    memoria_editorial_prompt=reglas_ed,
                )
            elif red == "tiktok":
                res = preparar_tiktok_con_agentes(
                    conn,
                    pieza,
                    llm_router=router,
                    memoria_editorial_prompt=reglas_ed,
                )
            else:
                res = preparar_hilo_threads_con_agentes(
                    conn,
                    pieza,
                    llm_router=router,
                    memoria_editorial_prompt=reglas_ed,
                )

            if bool(res.get("aprobada_por_auditor")) and bool(res.get("encolada_telegram")):
                aid = str(res.get("aprobacion_id") or "") or crear_aprobacion_id(red, pieza.origen_id)
                _adjuntar_marca_a_aprobacion(conn, aid, pieza, cliente_sheets=cliente_sheets)
                est_c = _registrar_en_cola_omnicanal(conn, aid, red, pieza, res)
                estados_cola[est_c] = estados_cola.get(est_c, 0) + 1
                encoladas.append(aid)
            else:
                motivo_rechazo = str(res.get("motivo_rechazo") or "ya_existente_o_rechazada")[:180]
                rechazadas.append({"origen_id": pieza.origen_id, "motivo": motivo_rechazo})
                # Solo se marca DESCARTADO el rechazo editorial del auditor (trae 'score').
                # Los rechazos previos (derechos, duración, ya usada) no traen score y no se tocan.
                if res.get("aprobada_por_auditor") is False and "score" in res:
                    marcar_uso_plataforma(
                        conn,
                        red,
                        pieza.origen_id,
                        "DESCARTADO",
                        origen_pestana=pieza.origen_pestana,
                        notas=f"RECHAZADO_RIGOR: {motivo_rechazo}"[:300],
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
        "pendientes_suite": suite_res,
        "total_encoladas": total_encoladas,
        "enviadas_telegram": enviadas_tg,
        "por_plataforma": resumen_redes,
    }


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Preparador omnicanal v2.1 (Consejo completo + PENDIENTE_GUION + Suite Web)."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--plataformas", type=str, default="")
    parser.add_argument("--max-por-plataforma", type=int, default=2)
    parser.add_argument("--url-catalogo", type=str, default="")
    parser.add_argument("--libro-paginas-json", type=Path, default=None)
    parser.add_argument("--salzillo-obras-json", type=Path, default=None)
    parser.add_argument("--cola-reels-json", type=Path, default=None)
    parser.add_argument("--incluir-tiktok-pendiente", action="store_true")
    parser.add_argument("--no-pendientes-suite", action="store_true")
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
            procesar_pendientes_suite=not bool(args.no_pendientes_suite),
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
                    "pendientes_suite": resumen["pendientes_suite"],
                    "total_encoladas": resumen["total_encoladas"],
                },
                ensure_ascii=False,
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
