"""Sincronizador bidireccional del plano de control omnicanal v2 (SQLite <-> Sheets).

Novedades v2:
- Corrige la pérdida de piezas nuevas creadas desde Google Sheets / Suite Web:
  `_importar_cola_desde_sheets` inserta en `cola_editorial_plataforma` las filas
  nuevas (`PENDIENTE_GUION`, etc.) en lugar de ignorarlas con `if row is None: continue`,
  y registra `uso_por_plataforma`.
- Promoción automática `_promover_aprobadas_a_programadas`: toda pieza aprobada en
  `Cola_<RED>` (`APROBADO` / `LISTO_PILOTO`) entra a `programadas_plataforma` con el
  mejor horario de `BanditHorariosPlataforma` (`PROGRAMADO` si el media ya es final
  o `PENDIENTE_RENDER` si requiere renderizado Remotion MP4).
- Nuevo flag `--solo-importar-sheets` para sincronizar cambios humanos y piezas
  nuevas ANTES de ejecutar `ecosistema_preparador.py` en `ecosistema_diario.yml`.
- Mantiene rotación de 15 cofradías respetando `bloqueado=1`, detección de cambios de
  tendencias (`Tendencias_Cambios`), destilación de lecciones del editor y madurez
  `MANUAL | SEMIAUTOMATICO | PILOTO_AUTOMATICO`.

Compatible con Python 3.12+, ruff y Astral ty 1.0 (cero Any / cero # type: ignore).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agentes_especialistas_plataforma import BanditHorariosPlataforma, TZ_MADRID
from ecosistema_contratos import (
    CABECERAS_COLA_OMNICANAL,
    CABECERAS_CONFIG_PLATAFORMAS,
    CABECERAS_MEMORIA_PLATAFORMA,
    CABECERAS_PROGRAMADAS_OMNICANAL,
    CABECERAS_USO_PLATAFORMA,
    ModoAutonomia,
    Plataforma,
    TABS_REALES,
    clasificar_cofradia_key,
    clasificar_paso_murcia,
    crear_router_ia_comite,
    escribir_json_atomico,
    establecer_modo_autonomia,
    extraer_drive_file_id,
    hash_estable,
    inicializar_db_ecosistema,
    marcar_uso_plataforma,
    obtener_modo_autonomia,
    redactar_secretos,
    registrar_senal_editor,
    utc_now_iso,
)
from radar_tendencias_y_visual_qa import obtener_tendencias_cache
from sheets_drive_seguro import SheetsClienteSeguro, asegurar_esquema_omnicanal

CABECERAS_TENDENCIAS_CAMBIOS: list[str] = [
    "snapshot_id", "plataforma", "fecha_dia", "nuevos_hooks_json",
    "retencion_activa_json", "cambio_detectado", "creado_en",
]

_MAPA_TABS_PLATAFORMA: tuple[tuple[str, str, str, str], ...] = (
    ("facebook", TABS_REALES["cola_fb"], TABS_REALES["programadas_fb"], TABS_REALES["memoria_fb"]),
    ("youtube", TABS_REALES["cola_yt"], TABS_REALES["programadas_yt"], TABS_REALES["memoria_yt"]),
    ("tiktok", TABS_REALES["cola_tiktok"], TABS_REALES["programadas_tiktok"], TABS_REALES["memoria_tiktok"]),
    ("threads", TABS_REALES["cola_threads"], TABS_REALES["programadas_threads"], TABS_REALES["memoria_threads"]),
)

_ORDEN_COFRADIAS: dict[str, int] = {
    "amparo": 0, "fe": 1, "caridad": 2, "esperanza": 3, "perdon": 4,
    "salud": 5, "rescate": 6, "sangre": 7, "refugio": 8, "jesus": 9,
    "misericordia": 10, "servitas": 11, "sepulcro": 12, "yacente": 13,
    "resucitado": 14, "otros": 15,
}

_ESTADOS_BORRAR: frozenset[str] = frozenset({"BORRAR", "ELIMINAR", "ELIMINADO"})


def _safe_float(valor: object, default: float = 0.0) -> float:
    try:
        return float(str(valor or default).replace(",", ".").strip())
    except ValueError:
        return default


def _grupo_plataforma(plat_raw: str) -> str:
    p = plat_raw.strip().lower()
    if p.startswith("youtube"):
        return "youtube"
    if p == "tiktok":
        return "tiktok"
    if p == "facebook":
        return "facebook"
    if p == "threads":
        return "threads"
    return ""


def _plataforma_vinculada_env(grupo: str) -> bool:
    if grupo == "facebook":
        return bool(
            os.environ.get("META_PAGE_ID", "").strip()
            and (
                os.environ.get("FB_PAGE_TOKEN", "").strip()
                or os.environ.get("META_ACCESS_TOKEN", "").strip()
            )
        )
    if grupo == "youtube":
        return bool(
            os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
            and os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
            and os.environ.get("YOUTUBE_OAUTH_REFRESH_TOKEN", "").strip()
        )
    if grupo == "tiktok":
        return bool(
            os.environ.get("TIKTOK_ACCESS_TOKEN", "").strip()
            or os.environ.get("TIKTOK_REFRESH_TOKEN", "").strip()
        )
    if grupo == "threads":
        return bool(os.environ.get("THREADS_ACCESS_TOKEN", "").strip())
    return False


def _plataforma_enum_principal(grupo: str) -> Plataforma:
    if grupo == "youtube":
        return Plataforma.YOUTUBE_SHORTS
    if grupo == "tiktok":
        return Plataforma.TIKTOK
    if grupo == "threads":
        return Plataforma.THREADS
    return Plataforma.FACEBOOK


def _plataforma_enum_exacto(plat_raw: str) -> Plataforma:
    p = plat_raw.strip().lower()
    for enum_p in Plataforma:
        if enum_p.value == p:
            return enum_p
    return _plataforma_enum_principal(_grupo_plataforma(p) or "facebook")


def _normalizar_modo_autonomia(raw: str) -> ModoAutonomia:
    val = str(raw or "").strip().upper()
    if val == ModoAutonomia.PILOTO_AUTOMATICO.value:
        return ModoAutonomia.PILOTO_AUTOMATICO
    if val == ModoAutonomia.SEMIAUTOMATICO.value:
        return ModoAutonomia.SEMIAUTOMATICO
    return ModoAutonomia.MANUAL


def _grupo_desde_tab_cola(tab_cola: str) -> str:
    low = tab_cola.lower()
    if "yt" in low:
        return "youtube_shorts"
    if "tiktok" in low:
        return "tiktok"
    if "threads" in low:
        return "threads"
    return "facebook"


def reflejar_aprobaciones_en_cola_omnicanal(conn: sqlite3.Connection) -> int:
    """Importa ítems heredados de `telegram_aprobaciones` hacia `cola_editorial_plataforma`."""
    rows = conn.execute(
        """
        SELECT * FROM telegram_aprobaciones
        WHERE plataforma IN ('facebook', 'youtube_shorts', 'youtube_long', 'tiktok', 'threads')
        """
    ).fetchall()
    insertadas = 0
    for r in rows:
        aid = str(r["aprobacion_id"])
        existe = conn.execute(
            "SELECT 1 FROM cola_editorial_plataforma WHERE id_pieza = ?",
            (aid,),
        ).fetchone()
        if existe is not None:
            continue
        plat_raw = str(r["plataforma"] or "").lower()
        grupo = _grupo_plataforma(plat_raw)
        if not grupo:
            continue
        try:
            dec: object = json.loads(str(r["payload_json"] or "{}"))
            pay = {str(k): v for k, v in dec.items()} if isinstance(dec, dict) else {}
        except json.JSONDecodeError:
            pay = {}

        cof_k = clasificar_cofradia_key(str(pay.get("cofradia_o_tema") or r["titulo"] or "otros"))
        paso_k, _ = clasificar_paso_murcia(
            f"{str(r['titulo'] or '')} {str(pay.get('locucion') or '')}",
            cof_k,
        )
        media_url = str(r["preview_url"] or pay.get("video_salida") or pay.get("imagen_url") or "")
        modo_v = str(pay.get("estilo_fb") or pay.get("modo_video") or plat_raw.upper())
        est_tg = str(r["estado"] or "PENDIENTE_REVISION").upper()
        est_cola = (
            "PUBLICADO" if est_tg == "PUBLICADA"
            else ("DESCARTADO" if "RECHAZ" in est_tg or est_tg == "DESCARTADA"
                  else ("LISTO_RENDER" if est_tg == "GUION_APROBADO"
                        else ("APROBADO" if est_tg in ("APROBADA", "MODIFICADA_LISTA")
                              else "PENDIENTE_REVISION")))
        )
        ent_json = json.dumps(pay.get("entidades_apoyo") or [], ensure_ascii=False)
        conn.execute(
            """
            INSERT OR IGNORE INTO cola_editorial_plataforma (
                id_pieza, plataforma, modo_video, origen_pestana, origen_id,
                cofradia_key, paso_key, fecha_doc, fuente_documental, derechos_uso,
                titulo, hook, locucion, copy_completo, primer_comentario, url_utm,
                entidades_apoyo_json, media_url, drive_file_id, score_juez,
                dictamen_juez, lexico_condicional, dossier_fase1, estado,
                notas_editor, actualizado_en
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                aid,
                plat_raw,
                modo_v,
                str(pay.get("origen_pestana") or ""),
                str(r["origen_id"] or ""),
                cof_k,
                paso_k,
                str(pay.get("fecha_doc") or ""),
                str(pay.get("fuente_documental") or ""),
                str(r["derechos_uso"] or ""),
                str(r["titulo"] or ""),
                str(pay.get("hook") or ""),
                str(pay.get("locucion") or ""),
                str(pay.get("copy_completo") or ""),
                str(pay.get("primer_comentario_sugerido") or ""),
                str(pay.get("url_utm") or ""),
                ent_json,
                media_url,
                extraer_drive_file_id(media_url),
                float(r["score_auditor"] or 0.0),
                str(pay.get("dictamen_juez_estado") or ""),
                1 if bool(pay.get("lexico_condicional_activo", False)) else 0,
                str(pay.get("dossier_fase1") or ""),
                est_cola,
                str(r["notas_editor"] or ""),
                str(r["actualizado_en"] or utc_now_iso()),
            ),
        )
        if est_cola in ("APROBADO", "PUBLICADO", "DESCARTADO"):
            marcar_uso_plataforma(
                conn,
                plat_raw,
                str(r["origen_id"] or aid),
                "PUBLICADO" if est_cola == "PUBLICADO" else est_cola,
                origen_pestana=str(pay.get("origen_pestana") or ""),
                ref_publicacion=aid,
            )
        insertadas += 1
    if insertadas:
        conn.commit()
    return insertadas


def _importar_cola_desde_sheets(
    conn: sqlite3.Connection,
    cliente: SheetsClienteSeguro,
    tab_cola: str,
) -> int:
    filas = cliente.leer_matriz_objetos(tab_cola, max_filas=1000)
    cambios = 0
    claves_borrar: set[str] = set()
    ahora = utc_now_iso()
    plat_fallback = _grupo_desde_tab_cola(tab_cola)

    for f in filas:
        pid = f.get("id_pieza", "").strip()
        if not pid:
            continue
        est_sh = f.get("estado", "").strip().upper()
        if est_sh in _ESTADOS_BORRAR:
            claves_borrar.add(pid)
            prev = conn.execute(
                "SELECT plataforma, cofradia_key, modo_video, origen_id FROM cola_editorial_plataforma WHERE id_pieza = ?",
                (pid,),
            ).fetchone()
            if prev is not None:
                registrar_senal_editor(
                    conn,
                    str(prev["plataforma"]),
                    "BORRADO_COLA",
                    cofradia_key=str(prev["cofradia_key"]),
                    modo_video=str(prev["modo_video"]),
                    ref_id=pid,
                )
                marcar_uso_plataforma(
                    conn,
                    str(prev["plataforma"]),
                    str(prev["origen_id"]),
                    "DESCARTADO",
                    ref_publicacion=pid,
                )
            conn.execute("DELETE FROM cola_editorial_plataforma WHERE id_pieza = ?", (pid,))
            cambios += 1
            continue

        row = conn.execute(
            "SELECT * FROM cola_editorial_plataforma WHERE id_pieza = ?",
            (pid,),
        ).fetchone()

        # Pieza nueva creada directamente desde Google Sheets / Suite Web -> insertar en SQLite
        if row is None:
            plat_in = (f.get("plataforma", "") or plat_fallback).strip().lower()
            modo_in = f.get("modo_video", "").strip() or (
                "DocumentalYT16x9" if plat_in == "youtube_long" else plat_in.upper()
            )
            orig_pest = f.get("origen_pestana", "").strip()
            orig_id = f.get("origen_id", "").strip() or pid
            cof_in = clasificar_cofradia_key(f.get("cofradia_key", "") or f.get("titulo", "otros"))
            paso_in = f.get("paso_key", "").strip() or "sin_especificar"
            media_in = f.get("media_url", "").strip()
            dfid_in = f.get("drive_file_id", "").strip() or extraer_drive_file_id(media_in)
            lex_in = 1 if f.get("lexico_condicional", "").strip().upper() == "SI" else 0
            est_in = est_sh or "PENDIENTE_GUION"

            conn.execute(
                """
                INSERT INTO cola_editorial_plataforma (
                    id_pieza, plataforma, modo_video, origen_pestana, origen_id,
                    cofradia_key, paso_key, fecha_doc, fuente_documental, derechos_uso,
                    titulo, hook, locucion, copy_completo, primer_comentario, url_utm,
                    entidades_apoyo_json, media_url, drive_file_id, score_juez,
                    dictamen_juez, lexico_condicional, dossier_fase1, estado,
                    notas_editor, actualizado_en
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    plat_in,
                    modo_in,
                    orig_pest,
                    orig_id,
                    cof_in,
                    paso_in,
                    f.get("fecha_doc", "").strip(),
                    f.get("fuente_documental", "").strip(),
                    f.get("derechos_uso", "").strip() or "DOMINIO_PUBLICO_OK",
                    f.get("titulo", "").strip(),
                    f.get("hook", "").strip(),
                    f.get("locucion", "").strip(),
                    f.get("copy_completo", "").strip(),
                    f.get("primer_comentario", "").strip(),
                    f.get("url_utm", "").strip(),
                    f.get("entidades_apoyo_json", "").strip() or "[]",
                    media_in,
                    dfid_in,
                    _safe_float(f.get("score_juez"), 0.0),
                    f.get("dictamen_juez", "").strip() or est_in,
                    lex_in,
                    f.get("dossier_fase1", "").strip(),
                    est_in,
                    f.get("notas_editor", "").strip(),
                    ahora,
                ),
            )
            marcar_uso_plataforma(
                conn,
                plat_in,
                orig_id,
                "EN_COLA",
                origen_pestana=orig_pest,
                ref_publicacion=pid,
                notas=est_in,
            )
            cambios += 1
            continue

        plat = str(row["plataforma"])
        cof = str(row["cofradia_key"])
        nuevo_modo = f.get("modo_video", str(row["modo_video"])).strip()
        nuevo_tit = f.get("titulo", str(row["titulo"])).strip()
        nuevo_hook = f.get("hook", str(row["hook"])).strip()
        nueva_loc = f.get("locucion", str(row["locucion"])).strip()
        nuevo_copy = f.get("copy_completo", str(row["copy_completo"])).strip()
        nuevo_com = f.get("primer_comentario", str(row["primer_comentario"])).strip()
        notas_ed = f.get("notas_editor", str(row["notas_editor"])).strip()
        est_prev = str(row["estado"]).upper()
        est_nuevo = est_sh or est_prev

        hubo_edicion = False
        if nuevo_modo and nuevo_modo != str(row["modo_video"]):
            registrar_senal_editor(
                conn,
                plat,
                "CAMBIO_MODO_VIDEO",
                cofradia_key=cof,
                modo_video=nuevo_modo,
                ref_id=pid,
                antes_ia=str(row["modo_video"]),
                despues_humano=nuevo_modo,
                leccion_destilada=f"En {cof}, el editor cambió modo de '{row['modo_video']}' a '{nuevo_modo}'.",
            )
            hubo_edicion = True
        if (nueva_loc and nueva_loc != str(row["locucion"])) or (
            nuevo_copy and nuevo_copy != str(row["copy_completo"])
        ):
            registrar_senal_editor(
                conn,
                plat,
                "EDICION_GUION_COPY",
                cofradia_key=cof,
                modo_video=nuevo_modo,
                ref_id=pid,
                antes_ia=f"{str(row['locucion'])[:900]}\n---\n{str(row['copy_completo'])[:900]}",
                despues_humano=f"{nueva_loc[:900]}\n---\n{nuevo_copy[:900]}",
            )
            hubo_edicion = True
        if est_nuevo != est_prev:
            if est_nuevo in ("APROBADO", "LISTO_RENDER", "PROGRAMADO"):
                registrar_senal_editor(
                    conn,
                    plat,
                    "APROBACION_CON_EDICION" if hubo_edicion else "APROBACION_DIRECTA",
                    cofradia_key=cof,
                    modo_video=nuevo_modo,
                    ref_id=pid,
                    despues_humano=f"estado={est_nuevo}",
                )
                marcar_uso_plataforma(
                    conn,
                    plat,
                    str(row["origen_id"]),
                    "EN_COLA" if est_nuevo != "PROGRAMADO" else "PROGRAMADO",
                    origen_pestana=str(row["origen_pestana"]),
                    ref_publicacion=pid,
                )
            elif est_nuevo in ("DESCARTADO", "RECHAZADO"):
                registrar_senal_editor(
                    conn,
                    plat,
                    "RECHAZO_PIEZA",
                    cofradia_key=cof,
                    modo_video=nuevo_modo,
                    ref_id=pid,
                    antes_ia=f"{nuevo_tit} | {nuevo_hook}",
                    despues_humano=notas_ed or "Descartado desde Suite",
                    leccion_destilada=(
                        f"Evitar piezas similares a '{nuevo_tit[:60]}' ({notas_ed[:100]})."
                        if notas_ed
                        else ""
                    ),
                )
                marcar_uso_plataforma(
                    conn,
                    plat,
                    str(row["origen_id"]),
                    "DESCARTADO",
                    origen_pestana=str(row["origen_pestana"]),
                    ref_publicacion=pid,
                )
            hubo_edicion = True

        if hubo_edicion or notas_ed != str(row["notas_editor"]) or nuevo_tit != str(row["titulo"]):
            conn.execute(
                """
                UPDATE cola_editorial_plataforma
                SET modo_video = ?, titulo = ?, hook = ?, locucion = ?,
                    copy_completo = ?, primer_comentario = ?, estado = ?,
                    notas_editor = ?, actualizado_en = ?
                WHERE id_pieza = ?
                """,
                (
                    nuevo_modo,
                    nuevo_tit,
                    nuevo_hook,
                    nueva_loc,
                    nuevo_copy,
                    nuevo_com,
                    est_nuevo,
                    notas_ed,
                    ahora,
                    pid,
                ),
            )
            cambios += 1

    conn.commit()
    if claves_borrar:
        cliente.eliminar_filas_por_clave(tab_cola, claves_borrar, col_clave=0)
    return cambios


def _importar_programadas_desde_sheets(
    conn: sqlite3.Connection,
    cliente: SheetsClienteSeguro,
    tab_prog: str,
) -> int:
    filas = cliente.leer_matriz_objetos(tab_prog, max_filas=1000)
    cambios = 0
    claves_borrar: set[str] = set()
    ahora = utc_now_iso()

    for f in filas:
        ip = f.get("id_prog", "").strip()
        if not ip:
            continue
        est_sh = f.get("estado", "").strip().upper()
        if est_sh in _ESTADOS_BORRAR:
            claves_borrar.add(ip)
            conn.execute("DELETE FROM programadas_plataforma WHERE id_prog = ?", (ip,))
            cambios += 1
            continue
        row = conn.execute(
            "SELECT * FROM programadas_plataforma WHERE id_prog = ?",
            (ip,),
        ).fetchone()
        if row is None:
            continue
        bloq_nuevo = 1 if f.get("bloqueado", "").strip().upper() in ("SI", "TRUE", "1") else 0
        slot_nuevo = f.get("slot_utc_iso", str(row["slot_utc_iso"])).strip()
        est_nuevo = est_sh or str(row["estado"])
        fec_m = f.get("fecha_madrid", str(row["fecha_madrid"])).strip()
        hor_m = f.get("hora_madrid", str(row["hora_madrid"])).strip()

        if slot_nuevo != str(row["slot_utc_iso"]):
            registrar_senal_editor(
                conn,
                str(row["plataforma"]),
                "CAMBIO_HORARIO",
                cofradia_key=str(row["cofradia_key"]),
                modo_video=str(row["modo_video"]),
                ref_id=ip,
                antes_ia=str(row["slot_utc_iso"]),
                despues_humano=slot_nuevo,
                leccion_destilada=f"Horario preferido manual para {row['cofradia_key']}: {fec_m} {hor_m}.",
            )
        if (
            bloq_nuevo != int(row["bloqueado"])
            or slot_nuevo != str(row["slot_utc_iso"])
            or est_nuevo != str(row["estado"])
        ):
            conn.execute(
                """
                UPDATE programadas_plataforma
                SET bloqueado = ?, fecha_madrid = ?, hora_madrid = ?,
                    slot_utc_iso = ?, estado = ?, actualizado_en = ?
                WHERE id_prog = ?
                """,
                (bloq_nuevo, fec_m, hor_m, slot_nuevo, est_nuevo, ahora, ip),
            )
            cambios += 1

    conn.commit()
    if claves_borrar:
        cliente.eliminar_filas_por_clave(tab_prog, claves_borrar, col_clave=0)
    return cambios


def promover_aprobadas_a_programadas(conn: sqlite3.Connection) -> int:
    """Promueve piezas aprobadas de la cola y libera las pendientes de revisión humana cuando el editor las aprueba."""
    liberadas = conn.execute(
        """
        UPDATE programadas_plataforma
        SET estado = 'PROGRAMADO', actualizado_en = ?
        WHERE estado = 'PENDIENTE_REVISION'
          AND TRIM(COALESCE(media_url, '')) <> ''
          AND id_pieza IN (
              SELECT id_pieza FROM cola_editorial_plataforma
              WHERE estado IN ('APROBADO', 'LISTO_PILOTO')
          )
        """,
        (utc_now_iso(),),
    ).rowcount
    rows = conn.execute(
        """
        SELECT c.* FROM cola_editorial_plataforma c
        WHERE c.estado IN ('APROBADO', 'LISTO_PILOTO')
          AND NOT EXISTS (
              SELECT 1 FROM programadas_plataforma p
              WHERE p.id_pieza = c.id_pieza OR p.id_prog = ('PROG_' || c.id_pieza)
          )
        ORDER BY c.actualizado_en ASC
        """
    ).fetchall()
    promovidas = liberadas
    ahora_utc = datetime.now(timezone.utc)
    ahora_iso = utc_now_iso()

    for r in rows:
        pid = str(r["id_pieza"])
        plat_raw = str(r["plataforma"] or "facebook").strip().lower()
        plat_enum = _plataforma_enum_exacto(plat_raw)
        analista = BanditHorariosPlataforma(conn, plat_enum)
        slot = analista.elegir_slot_optimo(ahora_utc=ahora_utc + timedelta(hours=promovidas * 12))
        dt_es = datetime.fromisoformat(slot.slot_utc_iso.replace("Z", "+00:00")).astimezone(TZ_MADRID)

        media_u = str(r["media_url"] or "").strip()
        es_mp4 = media_u.lower().endswith((".mp4", ".mov", ".webm"))
        requiere_video = plat_raw in ("youtube_shorts", "youtube_long", "tiktok") or "REEL" in str(r["modo_video"] or "").upper()
        est_prog = "PROGRAMADO" if (not requiere_video or es_mp4) else "PENDIENTE_RENDER"

        conn.execute(
            """
            INSERT OR IGNORE INTO programadas_plataforma (
                id_prog, id_pieza, plataforma, modo_video, cofradia_key, paso_key,
                titulo, fecha_madrid, hora_madrid, slot_utc_iso, media_url,
                copy_completo, primer_comentario, bloqueado, estado,
                id_publicacion_red, url_publicada, resultado_auditoria,
                reorden_prioridad, actualizado_en
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, '', '', ?, 100, ?)
            """,
            (
                f"PROG_{pid}",
                pid,
                plat_raw,
                str(r["modo_video"] or ""),
                str(r["cofradia_key"] or "otros"),
                str(r["paso_key"] or "sin_especificar"),
                str(r["titulo"] or ""),
                dt_es.strftime("%Y-%m-%d"),
                dt_es.strftime("%H:%M"),
                slot.slot_utc_iso,
                media_u,
                str(r["copy_completo"] or ""),
                str(r["primer_comentario"] or ""),
                est_prog,
                slot.motivo,
                ahora_iso,
            ),
        )
        marcar_uso_plataforma(
            conn,
            plat_raw,
            str(r["origen_id"] or pid),
            "PROGRAMADO",
            origen_pestana=str(r["origen_pestana"] or ""),
            ref_publicacion=f"PROG_{pid}",
        )
        promovidas += 1

    if promovidas:
        conn.commit()
    return promovidas


def reordenar_programadas_plataforma(
    conn: sqlite3.Connection,
    grupo: str,
    *,
    separacion_min_horas: int = 12,
) -> int:
    """Reordena las piezas libres de `programadas_plataforma` respetando bloqueadas y cofradías."""
    plats = (
        ("youtube_shorts", "youtube_long")
        if grupo == "youtube"
        else ((grupo,) if grupo in ("facebook", "tiktok", "threads") else ())
    )
    if not plats:
        return 0
    placeholders = ",".join("?" for _ in plats)
    sql = (
        f"SELECT * FROM programadas_plataforma WHERE plataforma IN ({placeholders}) "  # noqa: S608
        "AND estado IN ('PROGRAMADO', 'PENDIENTE_RENDER', 'REINTENTO_1', 'REINTENTO_2') ORDER BY slot_utc_iso ASC"
    )
    rows = conn.execute(sql, plats).fetchall()
    if not rows:
        return 0

    ahora_utc = datetime.now(timezone.utc)
    umbral_fijo = ahora_utc + timedelta(hours=2)
    ocupados_ts: list[float] = []
    libres: list[sqlite3.Row] = []

    for r in rows:
        bloq = int(r["bloqueado"] or 0) == 1
        try:
            dt_r = datetime.fromisoformat(str(r["slot_utc_iso"]).replace("Z", "+00:00"))
            if dt_r.tzinfo is None:
                dt_r = dt_r.replace(tzinfo=timezone.utc)
        except ValueError:
            dt_r = ahora_utc + timedelta(days=2)
        if bloq or dt_r <= umbral_fijo or str(r["estado"]).upper() not in ("PROGRAMADO", "PENDIENTE_RENDER"):
            ocupados_ts.append(dt_r.timestamp())
        else:
            libres.append(r)

    if not libres:
        return 0

    buckets: dict[int, list[sqlite3.Row]] = {i: [] for i in range(16)}
    carga_cofradia: dict[int, int] = {i: 0 for i in range(16)}
    for r in libres:
        idx_c = _ORDEN_COFRADIAS.get(str(r["cofradia_key"] or "otros"), 15)
        buckets[idx_c].append(r)
    for r in rows:
        idx_c = _ORDEN_COFRADIAS.get(str(r["cofradia_key"] or "otros"), 15)
        carga_cofradia[idx_c] = carga_cofradia.get(idx_c, 0) + 1
    # Rotación equitativa: primero las cofradías con menos piezas ya programadas en esta plataforma.
    orden_cofradias = sorted(range(16), key=lambda i: (carga_cofradia.get(i, 0), i))

    ordenadas: list[sqlite3.Row] = []
    ultimo_modo = ""
    while any(buckets.values()):
        for idx_c in orden_cofradias:
            lst = buckets[idx_c]
            if not lst:
                continue
            pick_i = 0
            for j, cand in enumerate(lst):
                if str(cand["modo_video"]) != ultimo_modo:
                    pick_i = j
                    break
            elegida = lst.pop(pick_i)
            ultimo_modo = str(elegida["modo_video"])
            ordenadas.append(elegida)

    analista = BanditHorariosPlataforma(conn, _plataforma_enum_principal(grupo))
    ranking = sorted(
        conn.execute(
            """
            SELECT weekday, hora_bucket, alpha, beta
            FROM slot_bandit_plataforma
            WHERE plataforma = ?
            """,
            (_plataforma_enum_principal(grupo).value,),
        ).fetchall(),
        key=lambda x: float(x["alpha"]) / max(float(x["alpha"]) + float(x["beta"]), 1e-9),
        reverse=True,
    )
    huecos_pref = [(int(x["weekday"]), int(x["hora_bucket"])) for x in ranking[:8]] or [(1, 19), (3, 20), (6, 19)]

    ahora_es = ahora_utc.astimezone(TZ_MADRID)
    movidas = 0
    cursor_dia = 0
    huecos_usados: list[float] = list(ocupados_ts)

    for prio, row in enumerate(ordenadas, start=1):
        asignado: datetime | None = None
        for delta_d in range(cursor_dia, 90):
            fecha_es = (ahora_es + timedelta(days=delta_d)).date()
            wd = fecha_es.weekday()
            horas_dia = [h for d, h in huecos_pref if d == wd]
            for hb in horas_dia:
                cand_es = datetime(fecha_es.year, fecha_es.month, fecha_es.day, hb, 15, 0, tzinfo=TZ_MADRID)
                cand_utc = cand_es.astimezone(timezone.utc)
                if cand_utc <= umbral_fijo:
                    continue
                if any(abs(cand_utc.timestamp() - ts) < separacion_min_horas * 3600 for ts in huecos_usados):
                    continue
                asignado = cand_utc
                huecos_usados.append(cand_utc.timestamp())
                cursor_dia = delta_d
                break
            if asignado is not None:
                break

        if asignado is None:
            slot_fb = analista.elegir_slot_optimo(ahora_utc=ahora_utc + timedelta(days=prio))
            asignado = datetime.fromisoformat(slot_fb.slot_utc_iso.replace("Z", "+00:00"))
            huecos_usados.append(asignado.timestamp())

        dt_es = asignado.astimezone(TZ_MADRID)
        iso_nuevo = asignado.replace(microsecond=0).isoformat()
        if iso_nuevo != str(row["slot_utc_iso"]) or prio != int(row["reorden_prioridad"] or 100):
            conn.execute(
                """
                UPDATE programadas_plataforma
                SET fecha_madrid = ?, hora_madrid = ?, slot_utc_iso = ?,
                    reorden_prioridad = ?, actualizado_en = ?
                WHERE id_prog = ?
                """,
                (
                    dt_es.strftime("%Y-%m-%d"),
                    dt_es.strftime("%H:%M"),
                    iso_nuevo,
                    prio,
                    utc_now_iso(),
                    str(row["id_prog"]),
                ),
            )
            movidas += 1
    conn.commit()
    return movidas


def registrar_snapshot_tendencias_y_detectar_cambios(
    conn: sqlite3.Connection,
    cliente: SheetsClienteSeguro | None = None,
) -> list[dict[str, object]]:
    hoy = datetime.now(TZ_MADRID).strftime("%Y-%m-%d")
    reportes: list[dict[str, object]] = []
    filas_sheets: list[list[object]] = []

    for plat in (
        Plataforma.FACEBOOK,
        Plataforma.YOUTUBE_SHORTS,
        Plataforma.YOUTUBE_LONG,
        Plataforma.TIKTOK,
    ):
        cache = obtener_tendencias_cache(conn, plat)
        raw_v = cache.get("videos_vistos")
        if not isinstance(raw_v, list) or not raw_v:
            continue
        hooks_hoy: list[str] = []
        ret_hoy: list[str] = []
        for it in raw_v[:6]:
            if not isinstance(it, dict):
                continue
            hk = str(it.get("hook_0_2s") or "").strip()[:120]
            rt = str(it.get("mecanismo_retencion") or "").strip()[:120]
            if hk and hk not in hooks_hoy:
                hooks_hoy.append(hk)
            if rt and rt not in ret_hoy:
                ret_hoy.append(rt)

        prev_row = conn.execute(
            """
            SELECT resumen_json, fecha_dia FROM tendencias_snapshots
            WHERE plataforma = ? AND fecha_dia < ?
            ORDER BY fecha_dia DESC LIMIT 1
            """,
            (plat.value, hoy),
        ).fetchone()
        cambio_txt = "Primer registro base."
        nuevos_hooks: list[str] = list(hooks_hoy)
        if prev_row is not None:
            try:
                prev_obj: object = json.loads(str(prev_row["resumen_json"] or "{}"))
                prev_hooks = (
                    {str(x).lower() for x in prev_obj.get("hooks", [])}
                    if isinstance(prev_obj, dict) and isinstance(prev_obj.get("hooks"), list)
                    else set()
                )
            except json.JSONDecodeError:
                prev_hooks = set()
            nuevos_hooks = [h for h in hooks_hoy if h.lower() not in prev_hooks]
            cambio_txt = (
                f"Nuevos patrones desde {prev_row['fecha_dia']}: {', '.join(nuevos_hooks[:3])}"
                if nuevos_hooks
                else f"Sin cambios relevantes frente a {prev_row['fecha_dia']}."
            )

        snap_id = f"SNAP_{plat.value.upper()}_{hoy}"
        resumen_json = json.dumps({"hooks": hooks_hoy, "retencion": ret_hoy}, ensure_ascii=False)
        ahora = utc_now_iso()
        conn.execute(
            """
            INSERT OR REPLACE INTO tendencias_snapshots
            (snapshot_id, plataforma, fecha_dia, resumen_json, cambio_detectado, creado_en)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (snap_id, plat.value, hoy, resumen_json, cambio_txt[:450], ahora),
        )
        filas_sheets.append(
            [
                snap_id,
                plat.value,
                hoy,
                json.dumps(nuevos_hooks[:5], ensure_ascii=False),
                json.dumps(ret_hoy[:5], ensure_ascii=False),
                cambio_txt[:450],
                ahora,
            ]
        )
        reportes.append({"plataforma": plat.value, "fecha": hoy, "cambio": cambio_txt})

    conn.commit()
    if cliente is not None and filas_sheets:
        cliente.upsert_por_clave(
            TABS_REALES["tendencias_cambios"],
            CABECERAS_TENDENCIAS_CAMBIOS,
            filas_sheets,
            col_clave=0,
        )
    return reportes


def destilar_lecciones_pendientes(conn: sqlite3.Connection, *, max_items: int = 4) -> int:
    rows = conn.execute(
        """
        SELECT * FROM memoria_editorial_plataforma
        WHERE estado = 'PENDIENTE_DESTILAR'
        ORDER BY fecha_es DESC
        LIMIT ?
        """,
        (max(1, max_items),),
    ).fetchall()
    if not rows:
        return 0
    router = crear_router_ia_comite()
    if router is None:
        return 0
    destiladas = 0
    for r in rows:
        prompt_sis = (
            "Eres el Analista de Estilo del editor humano de @lascorrelativasmurcianas. "
            "Resume en UNA regla concreta (máx 28 palabras) qué prefiere o qué corrigió el editor."
        )
        prompt_usr = (
            f"Plataforma: {r['plataforma']} | Evento: {r['tipo_evento']} | Cofradía: {r['cofradia_key']}\n"
            f"ANTES (IA):\n{str(r['antes_ia'])[:1000]}\n\n"
            f"DESPUÉS (EDITOR):\n{str(r['despues_humano'])[:1000]}\n\n"
            'SOLO JSON: {"regla":"..."}'
        )
        try:
            res = router.generar_json(prompt_sis, prompt_usr, tarea="general", max_tokens=200)
            regla = re.sub(r"\s+", " ", str(res.get("regla") or "")).strip()[:400]
            if len(regla) >= 10:
                conn.execute(
                    "UPDATE memoria_editorial_plataforma SET leccion_destilada = ?, estado = 'ACTIVA' WHERE id_evento = ?",
                    (regla, str(r["id_evento"])),
                )
                destiladas += 1
        except RuntimeError as exc:
            print(f"   [Observador Estilo] {redactar_secretos(str(exc))[:110]}")
            break
    if destiladas:
        conn.commit()
    return destiladas


def recalcular_confianza_autonomia_plataforma(
    conn: sqlite3.Connection,
    cliente: SheetsClienteSeguro | None = None,
) -> list[dict[str, object]]:
    modo_sheet_map: dict[str, ModoAutonomia] = {}
    if cliente is not None:
        for row in cliente.leer_matriz_objetos(TABS_REALES["config_plataformas"], max_filas=30):
            pk = row.get("plataforma", "").strip().lower()
            if pk:
                modo_sheet_map[pk] = _normalizar_modo_autonomia(row.get("modo_autonomia", "MANUAL"))

    filas_out: list[list[object]] = []
    resumen: list[dict[str, object]] = []
    ahora = utc_now_iso()

    for grupo, _, _, _ in _MAPA_TABS_PLATAFORMA:
        vinc = _plataforma_vinculada_env(grupo)
        bandit = BanditHorariosPlataforma(conn, _plataforma_enum_principal(grupo))
        conf_b = bandit.resumen_confianza_piloto()
        raw_mt = conf_b.get("muestras_totales")
        m_met = int(raw_mt) if isinstance(raw_mt, int) else 0

        if grupo == "youtube":
            obs_rows = conn.execute(
                "SELECT tipo_evento FROM memoria_editorial_plataforma WHERE plataforma IN ('youtube_shorts', 'youtube_long', 'youtube')"
            ).fetchall()
        else:
            obs_rows = conn.execute(
                "SELECT tipo_evento FROM memoria_editorial_plataforma WHERE plataforma = ?",
                (grupo,),
            ).fetchall()
        m_ed = len(obs_rows)
        ap_dir = sum(1 for r in obs_rows if str(r["tipo_evento"]) == "APROBACION_DIRECTA")
        ap_tot = sum(
            1
            for r in obs_rows
            if str(r["tipo_evento"]) in ("APROBACION_DIRECTA", "APROBACION_CON_EDICION", "RECHAZO_PIEZA")
        )
        ratio_ap = round((ap_dir / float(ap_tot)) if ap_tot > 0 else 0.0, 3)

        c_ed = min(1.0, m_ed / 15.0)
        c_met = min(1.0, m_met / 25.0)
        conf_score = round((0.50 * c_ed) + (0.30 * ratio_ap) + (0.20 * c_met), 3)

        modo_actual = modo_sheet_map.get(grupo, obtener_modo_autonomia(conn, grupo))
        if not vinc and modo_actual == ModoAutonomia.PILOTO_AUTOMATICO:
            modo_actual = ModoAutonomia.MANUAL

        establecer_modo_autonomia(
            conn,
            grupo,
            modo_actual,
            vinculada=vinc,
            confianza_score=conf_score,
            muestras_metricas=m_met,
            muestras_editor=m_ed,
            ratio_aprobacion_directa=ratio_ap,
        )
        modos_json = json.dumps(
            (
                ["FacebookMemoria", "HEMEROTECA_LUPA_VIVA", "PRENSA_MACRO_DOC", "DUELO_TITULARES", "dossier_citas"]
                if grupo == "facebook"
                else (
                    ["DocumentalYT16x9", "TikTokArchivoHook", "CRONOLOGIA_ACELERADA", "HEMEROTECA_LUPA_VIVA", "EXPEDIENTE_CENSURADO"]
                    if grupo == "youtube"
                    else ["TikTokArchivoHook", "DUELO_TITULARES", "CURIOSIDADES_COFRADIA", "EXPEDIENTE_CENSURADO", "cronologia_acelerada"]
                )
            ),
            ensure_ascii=False,
        )
        radar_ts = str(obtener_tendencias_cache(conn, _plataforma_enum_principal(grupo)).get("generado_en") or "")
        filas_out.append(
            [
                grupo,
                "SI" if vinc else "NO",
                modo_actual.value,
                conf_score,
                m_met,
                m_ed,
                ratio_ap,
                modos_json,
                radar_ts,
                ahora,
            ]
        )
        resumen.append(
            {
                "plataforma": grupo,
                "vinculada": vinc,
                "modo_autonomia": modo_actual.value,
                "confianza_score": conf_score,
                "muestras_metricas": m_met,
                "muestras_editor": m_ed,
                "ratio_aprobacion_directa": ratio_ap,
            }
        )

    if cliente is not None and filas_out:
        cliente.upsert_por_clave(
            TABS_REALES["config_plataformas"],
            CABECERAS_CONFIG_PLATAFORMAS,
            filas_out,
            col_clave=0,
        )
    return resumen


def _push_tablas_plataforma_sheets(conn: sqlite3.Connection, cliente: SheetsClienteSeguro) -> dict[str, int]:
    stats = {"cola_upd": 0, "prog_upd": 0, "uso_upd": 0, "mem_upd": 0}
    for grupo, tab_cola, tab_prog, tab_mem in _MAPA_TABS_PLATAFORMA:
        plats = (
            ("youtube_shorts", "youtube_long", "youtube")
            if grupo == "youtube"
            else (grupo,)
        )
        ph = ",".join("?" for _ in plats)

        sql_c = f"SELECT * FROM cola_editorial_plataforma WHERE plataforma IN ({ph}) ORDER BY actualizado_en DESC LIMIT 400"  # noqa: S608
        rows_c = conn.execute(sql_c, plats).fetchall()
        filas_c: list[list[object]] = [
            [
                r["id_pieza"], r["plataforma"], r["modo_video"], r["origen_pestana"],
                r["origen_id"], r["cofradia_key"], r["paso_key"], r["fecha_doc"],
                r["fuente_documental"], r["derechos_uso"], r["titulo"], r["hook"],
                r["locucion"], r["copy_completo"], r["primer_comentario"], r["url_utm"],
                r["entidades_apoyo_json"], r["media_url"], r["drive_file_id"],
                r["score_juez"], r["dictamen_juez"], "SI" if int(r["lexico_condicional"] or 0) == 1 else "NO",
                r["dossier_fase1"], r["estado"], r["notas_editor"], r["actualizado_en"],
            ]
            for r in rows_c
        ]
        st_c = cliente.upsert_por_clave(tab_cola, CABECERAS_COLA_OMNICANAL, filas_c, col_clave=0)
        stats["cola_upd"] += st_c["insertadas"] + st_c["actualizadas"]

        sql_p = f"SELECT * FROM programadas_plataforma WHERE plataforma IN ({ph}) ORDER BY slot_utc_iso ASC LIMIT 400"  # noqa: S608
        rows_p = conn.execute(sql_p, plats).fetchall()
        filas_p: list[list[object]] = [
            [
                r["id_prog"], r["id_pieza"], r["plataforma"], r["modo_video"],
                r["cofradia_key"], r["paso_key"], r["titulo"], r["fecha_madrid"],
                r["hora_madrid"], r["slot_utc_iso"], r["media_url"], r["copy_completo"],
                r["primer_comentario"], "SI" if int(r["bloqueado"] or 0) == 1 else "NO",
                r["estado"], r["id_publicacion_red"], r["url_publicada"],
                r["resultado_auditoria"], r["reorden_prioridad"], r["actualizado_en"],
            ]
            for r in rows_p
        ]
        st_p = cliente.upsert_por_clave(tab_prog, CABECERAS_PROGRAMADAS_OMNICANAL, filas_p, col_clave=0)
        stats["prog_upd"] += st_p["insertadas"] + st_p["actualizadas"]

        sql_m = f"SELECT * FROM memoria_editorial_plataforma WHERE plataforma IN ({ph}) ORDER BY fecha_es DESC LIMIT 300"  # noqa: S608
        rows_m = conn.execute(sql_m, plats).fetchall()
        filas_m: list[list[object]] = [
            [
                r["id_evento"], r["fecha_es"], r["plataforma"], r["tipo_evento"],
                r["cofradia_key"], r["modo_video"], r["ref_id"], r["antes_ia"],
                r["despues_humano"], r["leccion_destilada"], r["estado"],
            ]
            for r in rows_m
        ]
        st_m = cliente.upsert_por_clave(tab_mem, CABECERAS_MEMORIA_PLATAFORMA, filas_m, col_clave=0)
        stats["mem_upd"] += st_m["insertadas"] + st_m["actualizadas"]

    uso_rows = conn.execute(
        "SELECT * FROM uso_por_plataforma ORDER BY actualizado_en DESC LIMIT 2000"
    ).fetchall()
    filas_u: list[list[object]] = [
        [
            hash_estable(f"{r['plataforma']}::{r['origen_id']}", 16),
            r["plataforma"],
            r["origen_pestana"],
            r["origen_id"],
            r["estado_uso"],
            r["ref_publicacion"],
            r["notas"],
            r["actualizado_en"],
        ]
        for r in uso_rows
    ]
    st_u = cliente.upsert_por_clave(TABS_REALES["uso_por_plataforma"], CABECERAS_USO_PLATAFORMA, filas_u, col_clave=0)
    stats["uso_upd"] = st_u["insertadas"] + st_u["actualizadas"]
    return stats


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Sincronizador bidireccional del plano de control omnicanal v2 (SQLite <-> Sheets)."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--reordenar-colas", action="store_true")
    parser.add_argument("--solo-importar-sheets", action="store_true")
    parser.add_argument("--destilar-max", type=int, default=4)
    parser.add_argument("--no-sheets", action="store_true")
    parser.add_argument("--salida-json", type=Path, default=Path("estado/plano_control_resumen.json"))
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    conn = inicializar_db_ecosistema(Path(args.db))
    resumen: dict[str, object] = {"generado_en": utc_now_iso()}
    try:
        migradas_tg = reflejar_aprobaciones_en_cola_omnicanal(conn)
        cli = None if args.no_sheets else SheetsClienteSeguro.desde_entorno()
        tabs_ok: list[str] = []
        cambios_in = 0
        if cli is not None:
            tabs_ok = asegurar_esquema_omnicanal(cli)
            for _, tab_c, tab_p, _ in _MAPA_TABS_PLATAFORMA:
                cambios_in += _importar_cola_desde_sheets(conn, cli, tab_c)
                cambios_in += _importar_programadas_desde_sheets(conn, cli, tab_p)

        promovidas = promover_aprobadas_a_programadas(conn)
        if args.solo_importar_sheets:
            resumen.update(
                {
                    "ok": True,
                    "solo_importar_sheets": True,
                    "tabs_aseguradas": tabs_ok,
                    "migradas_desde_tg": migradas_tg,
                    "cambios_humanos_importados": cambios_in,
                    "promovidas_a_programadas": promovidas,
                }
            )
        else:
            reordenadas: dict[str, int] = {}
            if args.reordenar_colas:
                for grupo, _, _, _ in _MAPA_TABS_PLATAFORMA:
                    reordenadas[grupo] = reordenar_programadas_plataforma(conn, grupo)

            destiladas = destilar_lecciones_pendientes(conn, max_items=max(0, int(args.destilar_max)))
            tend_cambios = registrar_snapshot_tendencias_y_detectar_cambios(conn, cliente=cli)
            autonomia = recalcular_confianza_autonomia_plataforma(conn, cliente=cli)
            push_stats = _push_tablas_plataforma_sheets(conn, cli) if cli is not None else {}

            resumen.update(
                {
                    "ok": True,
                    "tabs_aseguradas": tabs_ok,
                    "migradas_desde_tg": migradas_tg,
                    "cambios_humanos_importados": cambios_in,
                    "promovidas_a_programadas": promovidas,
                    "colas_reordenadas": reordenadas,
                    "lecciones_destiladas": destiladas,
                    "tendencias_cambios": tend_cambios,
                    "autonomia": autonomia,
                    "push_sheets": push_stats,
                }
            )
    finally:
        conn.close()

    escribir_json_atomico(Path(args.salida_json), resumen)
    print(redactar_secretos(json.dumps(resumen, ensure_ascii=False)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
