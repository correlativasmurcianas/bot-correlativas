"""Orquestador y publicador Facebook v28.0 (Plano Omnicanal + Telegram opcional).

Conecta con el plano de control independiente de `ecosistema_contratos.py` v2:
- `uso_por_plataforma`: cero bloqueos cruzados entre Facebook, YT, TikTok e IG.
- `videoteca_tombstones` + `paso_key` / `paso_nombre` / `drive_file_id` en `piezas_desde_videoteca_clips`.
- `cola_editorial_plataforma` y `programadas_plataforma` (Sheets/Suite Web como plano primario):
  * Publica tanto piezas en `programadas_plataforma` (`PROGRAMADO`) como aprobaciones
    heredadas verificadas por SHA-256 en `telegram_aprobaciones`.
  * Respeta estrictamente `bloqueado=1` al compactar/reubicar huecos libres.
  * Freno fail-closed `puede_autopublicar_fail_closed` cuando no hay aprobación manual humana.
- Observador de estilo (`obtener_reglas_estilo_editor`) inyectado en propuesta y re-edición.
- Telegram queda degradado a canal opcional de alertas (no bloquea la publicación).
- Mantiene Graph v27.0, SSRF/DNS + `permitir_redirects=False` y `redactar_secretos`.

Compatible con Python 3.12+, ruff y Astral ty 1.0 (cero Any / cero # type: ignore).
"""

from __future__ import annotations

import argparse
import hmac
import html
import importlib
import importlib.util
import json
import math
import os
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from agentes_especialistas_plataforma import (
    PiezaBaseFuente,
    _resumir_tendencias_para_prompt,
    auditar_pieza_plataforma,
    especialista_marketing_plataforma,
    estratega_adaptar_pieza,
    evaluar_y_enviar_a_telegram,
)
from auditor_facebook_v2 import resolver_page_id_y_token_fb
from ecosistema_contratos import (
    IDX_COLA_REELS,
    IDX_LIBRO_PAGINAS,
    IDX_SALZILLO_OBRAS,
    META_GRAPH_BASE_URL,
    Plataforma,
    abrir_url_segura,
    calcular_hash_aprobacion,
    celda_segura,
    clasificar_cofradia_key,
    clasificar_paso_murcia,
    derechos_permite_imagen,
    escribir_json_atomico,
    esta_usado_en_plataforma,
    extraer_drive_file_id,
    inicializar_db_ecosistema,
    marcar_uso_plataforma,
    obtener_modo_autonomia,
    obtener_reglas_estilo_editor,
    puede_autopublicar_fail_closed,
    redactar_secretos,
    url_publica_segura,
    utc_now_iso,
    validar_peticion_meta_v27,
)
from radar_tendencias_y_visual_qa import obtener_tendencias_cache
from telegram_aprobacion_hub import (
    TelegramAprobacionHub,
    extraer_copy_canonico,
    listar_aprobadas_en_ventana,
    marcar_publicada,
)

TZ_MADRID = ZoneInfo("Europe/Madrid")
MAX_REINTENTOS_PUBLICACION = 3
_REGEX_DRIVE_ID = re.compile(r"(?:/d/|[?&]id=)([a-zA-Z0-9_-]{15,})")
_EXT_VIDEO_VALIDAS: frozenset[str] = frozenset({".mp4", ".mov", ".webm"})
_DERECHOS_REEL_BLOQUEADOS: frozenset[str] = frozenset(
    {
        "PENDIENTE_PERMISO",
        "SOLO_ARCHIVO",
        "NO_PUBLICAR",
        "BLOQUEADO",
        "SIN_LICENCIA",
        "RESTRINGIDO",
    }
)
_MAX_RESP_BYTES = 1_000_000


def _cargar_facebook_mirror() -> object | None:
    if importlib.util.find_spec("facebook_mirror") is None:
        return None
    try:
        return importlib.import_module("facebook_mirror")
    except (ImportError, OSError, SyntaxError, RuntimeError):
        return None


def _extraer_drive_id(url_o_id: str) -> str:
    txt = str(url_o_id or "").strip()
    m = _REGEX_DRIVE_ID.search(txt)
    if m is not None:
        return m.group(1)
    if re.fullmatch(r"[a-zA-Z0-9_-]{15,}", txt):
        return txt
    return ""


def _url_descarga_drive_directa(url_o_id: str) -> str:
    fid = _extraer_drive_id(url_o_id)
    if fid and ("drive.google.com" in url_o_id or re.fullmatch(r"[a-zA-Z0-9_-]{15,}", url_o_id.strip())):
        return f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t"
    limpia = str(url_o_id or "").strip()
    return limpia if (limpia.startswith("https://") and url_publica_segura(limpia, verificar_dns=False)) else ""


def _ruta_video_local_segura(ruta_raw: str) -> str:
    txt = str(ruta_raw or "").strip()
    if not txt or "://" in txt or "\x00" in txt:
        return ""
    p = Path(txt)
    if ".." in p.parts or p.suffix.lower() not in _EXT_VIDEO_VALIDAS:
        return ""
    return str(p) if p.is_file() else ""


def _parsear_iso_utc(raw: str) -> datetime | None:
    txt = str(raw or "").strip()
    if not txt:
        return None
    if txt.endswith("Z"):
        txt = f"{txt[:-1]}+00:00"
    try:
        dt = datetime.fromisoformat(txt)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _derechos_permite_publicar_reel(derechos_raw: str) -> bool:
    norm = str(derechos_raw or "").strip().upper()
    if not norm:
        return True
    return not any(token in norm for token in _DERECHOS_REEL_BLOQUEADOS)


def _decodificar_dict_json(raw: object) -> dict[str, object]:
    txt = str(raw or "").strip()
    if not txt:
        return {}
    try:
        dec: object = json.loads(txt)
    except json.JSONDecodeError:
        return {}
    if not isinstance(dec, dict):
        return {}
    return {str(k): v for k, v in dec.items()}


def piezas_desde_cola_reels(rows: list[list[object]], url_catalogo_base: str = "") -> list[PiezaBaseFuente]:
    piezas: list[PiezaBaseFuente] = []
    for row in rows:
        oid = celda_segura(row, IDX_COLA_REELS["id"])
        if not oid:
            continue
        tipo = celda_segura(row, IDX_COLA_REELS["tipo"], "REEL").upper()
        cofradia = celda_segura(row, IDX_COLA_REELS["cofradia"], "Semana Santa de Murcia")
        periodico = celda_segura(row, IDX_COLA_REELS["periodico"], "Hemeroteca de Murcia")
        fecha_doc = celda_segura(row, IDX_COLA_REELS["fecha_doc"])
        resumen = celda_segura(row, IDX_COLA_REELS["resumen"])
        orig_url = celda_segura(row, IDX_COLA_REELS["orig_url"])
        locucion = celda_segura(row, IDX_COLA_REELS["locucion"])
        video_meta_raw = celda_segura(row, IDX_COLA_REELS["video_meta"])

        dur_s = 0.0
        mp4_url = ""
        if video_meta_raw.startswith("{"):
            vm = _decodificar_dict_json(video_meta_raw)
            if vm:
                raw_d = vm.get("duracion_s") or vm.get("duration_s") or 0
                raw_d_str = str(raw_d).strip()
                try:
                    parsed_d = float(raw_d_str) if not isinstance(raw_d, bool) else 0.0
                    dur_s = parsed_d if (math.isfinite(parsed_d) and parsed_d >= 0.0) else 0.0
                except ValueError:
                    dur_s = 0.0
                mp4_url = str(vm.get("url") or vm.get("drive_url") or "")

        texto = locucion or resumen
        if not texto:
            continue
        es_video = "REEL" in tipo or bool(mp4_url)
        preview = mp4_url or orig_url
        piezas.append(
            PiezaBaseFuente(
                origen_id=oid,
                origen_pestana="Cola_Reels",
                titulo=f"{cofradia} ({fecha_doc or 'Hemeroteca'})",
                cofradia_o_tema=cofradia,
                fecha_doc=fecha_doc,
                fuente_documental=periodico,
                texto_base=texto,
                derechos_uso="PROPIO_CEDIDO",
                es_video=es_video,
                duracion_s=dur_s,
                preview_url=preview,
                imagen_url="" if es_video else orig_url,
                url_catalogo=url_catalogo_base,
            )
        )
    return piezas


def piezas_desde_libro_paginas(rows: list[list[object]], url_catalogo_base: str = "") -> list[PiezaBaseFuente]:
    piezas: list[PiezaBaseFuente] = []
    for row in rows:
        estado = celda_segura(row, IDX_LIBRO_PAGINAS["estado_editorial"]).upper()
        if estado == "DESCARTADA_LIBRO":
            continue
        oid = celda_segura(row, IDX_LIBRO_PAGINAS["id_entrada"])
        if not oid:
            continue
        cofradia = celda_segura(row, IDX_LIBRO_PAGINAS["cofradia_nombre"], "Semana Santa de Murcia")
        fecha_doc = celda_segura(row, IDX_LIBRO_PAGINAS["fecha_doc"]) or celda_segura(row, IDX_LIBRO_PAGINAS["anio"])
        titulo = celda_segura(row, IDX_LIBRO_PAGINAS["titulo_pagina"], cofradia)
        texto = celda_segura(row, IDX_LIBRO_PAGINAS["texto_libro"])
        recorte_url = celda_segura(row, IDX_LIBRO_PAGINAS["recorte_url"])
        periodico = celda_segura(row, IDX_LIBRO_PAGINAS["periodico"], "Archivo histórico")
        orig_url = celda_segura(row, IDX_LIBRO_PAGINAS["original_drive_url"])
        derechos = celda_segura(row, IDX_LIBRO_PAGINAS["derechos_uso"], "SOLO_CITA_TEXTO").upper()
        if not texto:
            continue

        img_ok = recorte_url if (derechos_permite_imagen(derechos) and recorte_url.startswith("http")) else ""
        preview = img_ok or (orig_url if derechos_permite_imagen(derechos) else "")
        piezas.append(
            PiezaBaseFuente(
                origen_id=oid,
                origen_pestana="Libro_Paginas",
                titulo=titulo,
                cofradia_o_tema=cofradia,
                fecha_doc=fecha_doc,
                fuente_documental=periodico,
                texto_base=texto[:1600],
                derechos_uso=derechos,
                es_video=False,
                duracion_s=0.0,
                preview_url=preview,
                imagen_url=img_ok,
                url_catalogo=url_catalogo_base,
            )
        )
    return piezas


def piezas_desde_salzillo_obras(rows: list[list[object]], url_catalogo_base: str = "") -> list[PiezaBaseFuente]:
    piezas: list[PiezaBaseFuente] = []
    for row in rows:
        anio = celda_segura(row, IDX_SALZILLO_OBRAS["anio"])
        fecha = celda_segura(row, IDX_SALZILLO_OBRAS["fecha"], anio)
        sig = celda_segura(row, IDX_SALZILLO_OBRAS["signatura"])
        autor = celda_segura(row, IDX_SALZILLO_OBRAS["autor"], "Francisco Salzillo")
        obra = celda_segura(row, IDX_SALZILLO_OBRAS["obra"])
        comitente = celda_segura(row, IDX_SALZILLO_OBRAS["comitente"])
        lugar = celda_segura(row, IDX_SALZILLO_OBRAS["lugar"], "Murcia")
        importe = celda_segura(row, IDX_SALZILLO_OBRAS["importe_literal"])
        drive_url = celda_segura(row, IDX_SALZILLO_OBRAS["url_drive"])
        if not obra or "[ilegible]" in obra.lower():
            continue

        texto = (
            f"Protocolo notarial de {fecha} ({sig}): encargo de «{obra}» atribuido a {autor}"
            + (f" para {comitente}" if comitente else "")
            + f" en {lugar}."
            + (f" Importe documentado: {importe}." if importe and "ilegible" not in importe.lower() else "")
        )
        piezas.append(
            PiezaBaseFuente(
                origen_id=f"SALZ_{anio}_{sig}",
                origen_pestana="Salzillo_Obras_Contratos",
                titulo=f"Salzillo ({fecha}): {obra[:85]}",
                cofradia_o_tema=f"Francisco Salzillo · {lugar}",
                fecha_doc=fecha,
                fuente_documental=f"AGRM {sig}",
                texto_base=texto,
                derechos_uso="DOMINIO_PUBLICO_OK",
                es_video=False,
                duracion_s=0.0,
                preview_url=drive_url,
                imagen_url="",
                url_catalogo=url_catalogo_base,
            )
        )
    return piezas


def piezas_desde_videoteca_clips(
    conn: sqlite3.Connection,
    url_catalogo_base: str = "",
    *,
    plataforma: Plataforma | str | None = None,
) -> list[PiezaBaseFuente]:
    """Lee clips válidos excluyendo `videoteca_tombstones` y respetando `uso_por_plataforma`."""
    rows = conn.execute(
        """
        SELECT c.clip_id, c.video_key, c.inicio_s, c.fin_s, c.cofradia_key,
               c.anio_verificado, c.paso_o_lugar, c.hecho_verificado,
               c.ruta_mp4, c.paso_key, c.paso_nombre, c.drive_file_id,
               v.fuente, v.derechos_video
        FROM videoteca_clips c
        JOIN videoteca_indice v ON v.video_key = c.video_key
        WHERE c.estado IN ('PENDIENTE_REVISION', 'APROBADO', 'VERIFICADO')
          AND (
              UPPER(COALESCE(c.dictamen_juez, '')) = 'APROBADO'
              OR UPPER(COALESCE(c.estado, '')) IN ('APROBADO', 'VERIFICADO')
          )
          AND NOT EXISTS (
              SELECT 1 FROM videoteca_tombstones t
              WHERE t.item_key = c.clip_id OR t.item_key = c.video_key
          )
          AND UPPER(COALESCE(v.derechos_video, '')) NOT LIKE '%PENDIENTE_PERMISO%'
          AND UPPER(COALESCE(v.derechos_video, '')) NOT LIKE '%SOLO_ARCHIVO%'
          AND UPPER(COALESCE(v.derechos_video, '')) NOT LIKE '%NO_PUBLICAR%'
          AND UPPER(COALESCE(v.derechos_video, '')) NOT LIKE '%BLOQUEADO%'
          AND UPPER(COALESCE(v.derechos_video, '')) NOT LIKE '%SIN_LICENCIA%'
          AND UPPER(COALESCE(v.derechos_video, '')) NOT LIKE '%RESTRINGIDO%'
        ORDER BY CASE WHEN c.anio_verificado = '' THEN 1 ELSE 0 END ASC,
                 c.anio_verificado ASC,
                 c.calidad_score DESC
        LIMIT 25
        """
    ).fetchall()
    piezas: list[PiezaBaseFuente] = []
    for r in rows:
        cid = str(r["clip_id"])
        if plataforma is not None and esta_usado_en_plataforma(conn, plataforma, cid):
            continue
        derechos = str(r["derechos_video"] or "")
        if not _derechos_permite_publicar_reel(derechos):
            continue
        dur = max(0.0, float(r["fin_s"]) - float(r["inicio_s"]))
        ruta = str(r["ruta_mp4"] or "")
        dfid = str(r["drive_file_id"] or "")
        preview = ruta if ruta.startswith("https://") else (
            f"https://drive.google.com/file/d/{dfid}/view" if dfid else ""
        )
        paso_nom = str(r["paso_nombre"] or "").strip()
        paso_lugar = str(r["paso_o_lugar"] or "").strip()
        etiqueta_titulo = (
            f"{paso_nom} · {paso_lugar}"
            if (paso_nom and paso_nom.lower() != "sin especificar" and paso_nom.lower() not in paso_lugar.lower())
            else (paso_lugar or paso_nom or "Archivo de Murcia")
        )
        piezas.append(
            PiezaBaseFuente(
                origen_id=cid,
                origen_pestana="videoteca_clips",
                titulo=f"{etiqueta_titulo} ({r['anio_verificado'] or 'Archivo'})",
                cofradia_o_tema=str(r["cofradia_key"]),
                fecha_doc=str(r["anio_verificado"] or ""),
                fuente_documental=str(r["fuente"]),
                texto_base=str(r["hecho_verificado"]),
                derechos_uso=derechos,
                es_video=True,
                duracion_s=dur,
                preview_url=preview,
                imagen_url="",
                url_catalogo=url_catalogo_base,
            )
        )
    return piezas


def _post_meta_v27_form(
    url: str,
    form_data: dict[str, str],
    timeout_s: float = 35.0,
) -> tuple[int, dict[str, object]]:
    validar_peticion_meta_v27(url, form_data)
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme.lower() != "https" or (parsed.hostname or "").lower() != "graph.facebook.com":
        return 0, {"error": {"message": "URL fuera de allowlist graph.facebook.com"}}
    if not url_publica_segura(url, verificar_dns=True):
        return 0, {"error": {"message": "URL bloqueada por política SSRF/DNS"}}
    encoded = urllib.parse.urlencode(form_data).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310
        url,
        data=encoded,
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        method="POST",
    )
    try:
        with abrir_url_segura(
            req,
            timeout_s=timeout_s,
            verificar_dns=True,
            permitir_redirects=False,
        ) as resp:
            status = int(getattr(resp, "status", 200))
            raw = resp.read(_MAX_RESP_BYTES).decode("utf-8", errors="replace")
            dec = _decodificar_dict_json(raw)
            return status, dec if dec or not raw.strip() else {"raw": redactar_secretos(raw[:240])}
    except urllib.error.HTTPError as exc:
        try:
            raw_err = exc.read(16384).decode("utf-8", errors="replace")
        except OSError:
            raw_err = ""
        dec_err = _decodificar_dict_json(raw_err)
        if dec_err:
            return int(exc.code), dec_err
        return int(exc.code), {"error": {"message": redactar_secretos(raw_err)}}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc_net:
        return 0, {"error": {"message": redactar_secretos(str(exc_net))}}


def _publicar_album_o_post_fb(
    page_id: str,
    page_token: str,
    mensaje: str,
    *,
    imagenes_urls: list[str],
    enlace: str,
    incluir_enlace_en_feed: bool = True,
) -> dict[str, object]:
    attached: list[dict[str, str]] = []
    for img_u in imagenes_urls[:6]:
        if not img_u.startswith("https://") or not url_publica_segura(img_u, verificar_dns=True):
            continue
        st_p, body_p = _post_meta_v27_form(
            f"{META_GRAPH_BASE_URL}/{urllib.parse.quote(page_id, safe='')}/photos",
            {
                "url": img_u,
                "published": "false",
                "access_token": page_token,
            },
        )
        if st_p == 200 and isinstance(body_p.get("id"), str):
            attached.append({"media_fbid": str(body_p["id"])})

    feed_payload: dict[str, str] = {
        "message": mensaje[:4000],
        "access_token": page_token,
    }
    if attached:
        feed_payload["attached_media"] = json.dumps(attached)
    elif incluir_enlace_en_feed and enlace.startswith("https://") and url_publica_segura(enlace, verificar_dns=False):
        feed_payload["link"] = enlace

    st_f, body_f = _post_meta_v27_form(
        f"{META_GRAPH_BASE_URL}/{urllib.parse.quote(page_id, safe='')}/feed",
        feed_payload,
    )
    if st_f == 200 and isinstance(body_f.get("id"), str):
        post_id = str(body_f["id"])
        return {
            "ok": True,
            "post_id": post_id,
            "permalink": f"https://www.facebook.com/{post_id}",
        }
    return {"ok": False, "error": redactar_secretos(str(body_f))}


def _sincronizar_pieza_cola_fb(
    conn: sqlite3.Connection,
    aprobacion_id: str,
    item_tg: dict[str, object],
    *,
    estado_cola: str = "APROBADO",
) -> None:
    """Mantiene sincronizadas `fb_cola_autonoma`, `cola_editorial_plataforma` y `programadas_plataforma`."""
    payload = item_tg.get("payload")
    payload_d = {str(k): v for k, v in payload.items()} if isinstance(payload, dict) else {}
    slot_utc_str = str(item_tg.get("slot_propuesto_utc") or utc_now_iso())
    dt_slot = _parsear_iso_utc(slot_utc_str) or datetime.now(timezone.utc)
    dt_es = dt_slot.astimezone(TZ_MADRID)
    slot_unix = int(dt_slot.timestamp())
    ahora = utc_now_iso()
    origen_id = str(item_tg.get("origen_id") or aprobacion_id)
    origen_pest = str(payload_d.get("origen_pestana") or "telegram")
    titulo = str(item_tg.get("titulo") or payload_d.get("titulo") or "")
    preview_u = str(item_tg.get("preview_url") or payload_d.get("imagen_url") or "")
    cof_k = clasificar_cofradia_key(str(payload_d.get("cofradia_o_tema") or titulo))
    paso_k, _ = clasificar_paso_murcia(f"{titulo} {payload_d.get('copy_cuerpo', '')}", cof_k)
    modo_v = str(payload_d.get("estilo_fb") or payload_d.get("modo_video") or ("REEL_9_16" if payload_d.get("es_video") else "ALBUM_O_FICHA"))

    conn.execute(
        """
        INSERT OR IGNORE INTO fb_cola_autonoma (
            pieza_id, origen_pestana, origen_id, formato, score_compartibilidad,
            programada_utc, programada_unix, estado, intentos, ultimo_error, payload_json, creado_en
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'aprobada_telegram', 0, '', ?, ?)
        """,
        (
            aprobacion_id,
            origen_pest,
            origen_id,
            modo_v,
            float(str(item_tg.get("score_auditor") or 8.0)),
            slot_utc_str,
            slot_unix,
            json.dumps(payload_d, ensure_ascii=False),
            ahora,
        ),
    )

    conn.execute(
        """
        INSERT OR IGNORE INTO cola_editorial_plataforma (
            id_pieza, plataforma, modo_video, origen_pestana, origen_id,
            cofradia_key, paso_key, fecha_doc, fuente_documental, derechos_uso,
            titulo, hook, locucion, copy_completo, primer_comentario, url_utm,
            entidades_apoyo_json, media_url, drive_file_id, score_juez,
            dictamen_juez, lexico_condicional, dossier_fase1, estado,
            notas_editor, actualizado_en
        ) VALUES (?, 'facebook', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, ?, ?, ?, ?, ?, '', ?)
        """,
        (
            aprobacion_id,
            modo_v,
            origen_pest,
            origen_id,
            cof_k,
            paso_k,
            str(payload_d.get("fecha_doc") or ""),
            str(payload_d.get("fuente_documental") or ""),
            str(item_tg.get("derechos_uso") or ""),
            titulo,
            str(payload_d.get("hook") or ""),
            str(payload_d.get("locucion") or ""),
            str(payload_d.get("copy_completo") or ""),
            str(payload_d.get("primer_comentario_sugerido") or ""),
            str(payload_d.get("url_utm") or ""),
            preview_u,
            extraer_drive_file_id(preview_u),
            float(str(item_tg.get("score_auditor") or 8.0)),
            str(payload_d.get("dictamen_juez_estado") or ""),
            1 if bool(payload_d.get("lexico_condicional_activo", False)) else 0,
            str(payload_d.get("dossier_fase1") or ""),
            estado_cola,
            ahora,
        ),
    )

    conn.execute(
        """
        INSERT OR IGNORE INTO programadas_plataforma (
            id_prog, id_pieza, plataforma, modo_video, cofradia_key, paso_key,
            titulo, fecha_madrid, hora_madrid, slot_utc_iso, media_url,
            copy_completo, primer_comentario, bloqueado, estado,
            id_publicacion_red, url_publicada, resultado_auditoria,
            reorden_prioridad, actualizado_en
        ) VALUES (?, ?, 'facebook', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'PROGRAMADO', '', '', '', 100, ?)
        """,
        (
            f"PROG_{aprobacion_id}",
            aprobacion_id,
            modo_v,
            cof_k,
            paso_k,
            titulo,
            dt_es.strftime("%Y-%m-%d"),
            dt_es.strftime("%H:%M"),
            slot_utc_str,
            preview_u,
            str(payload_d.get("copy_completo") or ""),
            str(payload_d.get("primer_comentario_sugerido") or ""),
            ahora,
        ),
    )
    conn.commit()


def _es_pieza_bloqueada(conn: sqlite3.Connection, aprobacion_id: str) -> bool:
    row = conn.execute(
        "SELECT bloqueado FROM programadas_plataforma WHERE id_pieza = ? OR id_prog = ?",
        (aprobacion_id, f"PROG_{aprobacion_id}"),
    ).fetchone()
    return row is not None and int(row["bloqueado"] or 0) == 1


def compactar_y_reubicar_cola_fb(
    conn: sqlite3.Connection,
    *,
    ahora_utc: datetime | None = None,
    exigir_hash: bool = True,
) -> int:
    """Acerca piezas aprobadas lejanas (>4 días) respetando estrictamente `bloqueado=1`."""
    ref_utc = (ahora_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    ref_es = ref_utc.astimezone(TZ_MADRID)
    limite_lejana = ref_utc + timedelta(days=4)

    rows_todas = conn.execute(
        """
        SELECT * FROM telegram_aprobaciones
        WHERE plataforma = 'facebook'
          AND estado IN ('APROBADA', 'MODIFICADA_LISTA', 'PUBLICADA')
        ORDER BY slot_propuesto_utc ASC
        """
    ).fetchall()
    if not rows_todas:
        return 0

    dias_ocupados_madrid: set[date] = set()
    lejanas: list[sqlite3.Row] = []
    for r in rows_todas:
        dt_slot = _parsear_iso_utc(str(r["slot_propuesto_utc"] or ""))
        if dt_slot is not None:
            dias_ocupados_madrid.add(dt_slot.astimezone(TZ_MADRID).date())
        estado = str(r["estado"] or "").upper()
        if estado in ("APROBADA", "MODIFICADA_LISTA") and dt_slot is not None and dt_slot > limite_lejana:
            lejanas.append(r)

    if not lejanas:
        return 0

    candidatas_franjas: list[tuple[date, str, str, int]] = []
    for delta_dias in (0, 1, 2):
        dia_obj = ref_es + timedelta(days=delta_dias)
        for h_hora, h_min in ((13, 15), (20, 15), (18, 15)):
            dt_cand_es = dia_obj.replace(hour=h_hora, minute=h_min, second=0, microsecond=0)
            if dt_cand_es <= ref_es + timedelta(minutes=10):
                continue
            dt_cand_utc = dt_cand_es.astimezone(timezone.utc).replace(microsecond=0)
            candidatas_franjas.append(
                (
                    dt_cand_es.date(),
                    dt_cand_utc.isoformat(),
                    dt_cand_es.strftime("%Y-%m-%d %H:%M"),
                    int(dt_cand_utc.timestamp()),
                )
            )

    compactadas = 0
    for r in lejanas:
        aid = str(r["aprobacion_id"])
        if _es_pieza_bloqueada(conn, aid):
            continue
        slot_prev_utc = str(r["slot_propuesto_utc"] or "")
        titulo_r = str(r["titulo"] or "")
        preview_r = str(r["preview_url"] or "")
        derechos_r = str(r["derechos_uso"] or "")
        payload = _decodificar_dict_json(r["payload_json"])

        es_reel = (
            bool(payload.get("es_video"))
            or preview_r.lower().endswith(".mp4")
            or str(payload.get("origen_pestana") or "") in ("Cola_Reels", "videoteca_clips")
        )
        if es_reel and not _derechos_permite_publicar_reel(derechos_r):
            continue

        if exigir_hash:
            firma_actual = str(r["approved_sha256"] or "").strip()
            firma_esperada = calcular_hash_aprobacion(
                plataforma="facebook",
                slot_propuesto_utc=slot_prev_utc,
                titulo=titulo_r,
                preview_url=preview_r,
                derechos_uso=derechos_r,
                copy_principal=extraer_copy_canonico(payload),
            )
            if not firma_actual or not hmac.compare_digest(firma_actual, firma_esperada):
                print(
                    f"   [FB Cola Compactada] Omitida {aid}: firma SHA-256 ausente o inválida."
                )
                continue

        dia_elegido: date | None = None
        nuevo_slot_utc = ""
        nuevo_slot_madrid = ""
        nuevo_slot_unix = 0
        for dia_c, iso_u, mad_s, unix_u in candidatas_franjas:
            if dia_c not in dias_ocupados_madrid:
                dia_elegido = dia_c
                nuevo_slot_utc = iso_u
                nuevo_slot_madrid = mad_s
                nuevo_slot_unix = unix_u
                break

        if dia_elegido is None or not nuevo_slot_utc:
            continue

        payload["slot_propuesto_utc"] = nuevo_slot_utc
        payload["slot_propuesto_madrid"] = nuevo_slot_madrid
        nueva_firma = calcular_hash_aprobacion(
            plataforma="facebook",
            slot_propuesto_utc=nuevo_slot_utc,
            titulo=titulo_r,
            preview_url=preview_r,
            derechos_uso=derechos_r,
            copy_principal=extraer_copy_canonico(payload),
        )
        payload_json_nuevo = json.dumps(payload, ensure_ascii=False)
        ahora = utc_now_iso()
        conn.execute(
            """
            UPDATE telegram_aprobaciones
            SET slot_propuesto_utc = ?, slot_propuesto_madrid = ?,
                approved_sha256 = ?, payload_json = ?, actualizado_en = ?
            WHERE aprobacion_id = ?
            """,
            (nuevo_slot_utc, nuevo_slot_madrid, nueva_firma, payload_json_nuevo, ahora, aid),
        )
        conn.execute(
            """
            UPDATE fb_cola_autonoma
            SET programada_utc = ?, programada_unix = ?, payload_json = ?
            WHERE pieza_id = ? AND estado != 'publicada'
            """,
            (nuevo_slot_utc, nuevo_slot_unix, payload_json_nuevo, aid),
        )
        fec_m, hor_m = (nuevo_slot_madrid.split(" ", 1) + ["20:15"])[:2]
        conn.execute(
            """
            UPDATE programadas_plataforma
            SET fecha_madrid = ?, hora_madrid = ?, slot_utc_iso = ?, actualizado_en = ?
            WHERE (id_pieza = ? OR id_prog = ?) AND bloqueado = 0 AND estado = 'PROGRAMADO'
            """,
            (fec_m, hor_m, nuevo_slot_utc, ahora, aid, f"PROG_{aid}"),
        )
        dias_ocupados_madrid.add(dia_elegido)
        compactadas += 1
        print(
            f"   [FB Cola Compactada] {aid}: adelantado de {r['slot_propuesto_madrid']} "
            f"a {nuevo_slot_madrid} (estrategia 35-65+ Murcia)."
        )

    if compactadas:
        conn.commit()
    return compactadas


def preparar_propuestas_fb(
    conn: sqlite3.Connection,
    piezas: list[PiezaBaseFuente],
    *,
    max_propuestas: int = 3,
    tg_hub: TelegramAprobacionHub | None = None,
) -> list[dict[str, object]]:
    generadas: list[dict[str, object]] = []
    for pieza in piezas:
        if len(generadas) >= max_propuestas:
            break
        if esta_usado_en_plataforma(conn, Plataforma.FACEBOOK, pieza.origen_id):
            continue
        cof_k = clasificar_cofradia_key(pieza.cofradia_o_tema)
        reglas_ed = obtener_reglas_estilo_editor(conn, Plataforma.FACEBOOK, cofradia_key=cof_k)
        res = evaluar_y_enviar_a_telegram(
            conn,
            pieza,
            Plataforma.FACEBOOK,
            memoria_editorial_prompt=reglas_ed,
        )
        if bool(res.get("aprobada_por_auditor")) and bool(res.get("encolada_telegram")):
            aid = str(res.get("aprobacion_id") or "")
            marcar_uso_plataforma(
                conn,
                Plataforma.FACEBOOK,
                pieza.origen_id,
                "EN_COLA",
                origen_pestana=pieza.origen_pestana,
                ref_publicacion=aid,
            )
            generadas.append(res)

    if tg_hub is not None and generadas:
        tg_hub.enviar_pendientes_revision(max_envios=max_propuestas)
    return generadas


def reprocesar_modificadas_fb(
    conn: sqlite3.Connection,
    tg_hub: TelegramAprobacionHub | None = None,
) -> int:
    rows = conn.execute(
        """
        SELECT * FROM telegram_aprobaciones
        WHERE plataforma = 'facebook' AND estado = 'MODIFICADA_REAUDITAR'
        """
    ).fetchall()
    tend_resumen = _resumir_tendencias_para_prompt(obtener_tendencias_cache(conn, Plataforma.FACEBOOK))
    reprocesadas = 0
    for r in rows:
        payload_old = _decodificar_dict_json(r["payload_json"])
        notas = str(r["notas_editor"] or payload_old.get("instruccion_editor") or "").strip()
        tema_r = str(payload_old.get("cofradia_o_tema") or "Semana Santa de Murcia")
        pieza = PiezaBaseFuente(
            origen_id=str(r["origen_id"]),
            origen_pestana=str(payload_old.get("origen_pestana") or "telegram"),
            titulo=str(r["titulo"]),
            cofradia_o_tema=tema_r,
            fecha_doc=str(payload_old.get("fecha_doc") or ""),
            fuente_documental=str(payload_old.get("fuente_documental") or "Archivo"),
            texto_base=str(payload_old.get("copy_cuerpo") or str(r["titulo"])),
            derechos_uso=str(r["derechos_uso"]),
            es_video=bool(payload_old.get("es_video", False)),
            preview_url=str(r["preview_url"] or ""),
            imagen_url=str(payload_old.get("imagen_url") or ""),
            url_catalogo=str(payload_old.get("url_catalogo") or ""),
        )
        reglas_ed = obtener_reglas_estilo_editor(
            conn, Plataforma.FACEBOOK, cofradia_key=clasificar_cofradia_key(tema_r)
        )
        mkt = especialista_marketing_plataforma(pieza, Plataforma.FACEBOOK)
        adapt = estratega_adaptar_pieza(
            pieza,
            Plataforma.FACEBOOK,
            mkt,
            notas_editor=notas,
            tendencias_resumen=tend_resumen,
            memoria_editorial_prompt=reglas_ed,
        )
        aud = auditar_pieza_plataforma(pieza, adapt, Plataforma.FACEBOOK)
        if not aud.aprobado:
            continue
        nuevo_payload: dict[str, object] = {**payload_old, **mkt, **adapt}
        nuevo_payload.pop("instruccion_editor", None)
        conn.execute(
            """
            UPDATE telegram_aprobaciones
            SET titulo = ?, score_auditor = ?, estado = 'PENDIENTE_ENVIO',
                approved_sha256 = '', nonce = '', payload_json = ?, actualizado_en = ?
            WHERE aprobacion_id = ?
            """,
            (
                str(adapt["titulo"])[:220],
                aud.score_1_10,
                json.dumps(nuevo_payload, ensure_ascii=False),
                utc_now_iso(),
                str(r["aprobacion_id"]),
            ),
        )
        reprocesadas += 1
    conn.commit()
    if tg_hub is not None and reprocesadas > 0:
        tg_hub.enviar_pendientes_revision(max_envios=reprocesadas)
    return reprocesadas


def _notificar_publicacion_telegram(
    tg_hub: TelegramAprobacionHub,
    aprobacion_id: str,
    titulo: str,
    permalink: str,
    *,
    primer_comentario_ok: bool | None = None,
) -> bool:
    extra_com = ""
    if primer_comentario_ok is True:
        extra_com = "\n<b>Primer comentario (ARCHIVO/UTM):</b> ✅ publicado"
    elif primer_comentario_ok is False:
        extra_com = "\n<b>Primer comentario (ARCHIVO/UTM):</b> ⚠️ revisar manualmente"
    try:
        tg_hub._call(
            "sendMessage",
            {
                "chat_id": tg_hub._chat_id,
                "parse_mode": "HTML",
                "disable_web_page_preview": False,
                "text": (
                    f"🎉 <b>PUBLICADO CON ÉXITO EN FACEBOOK</b>\n\n"
                    f"<b>ID:</b> <code>{html.escape(aprobacion_id)}</code>\n"
                    f"<b>Título:</b> {html.escape(titulo or 'Reel')}"
                    f"{extra_com}\n\n"
                    f'🔗 <a href="{html.escape(permalink, quote=True)}">Ver publicación en Facebook ↗</a>'
                ),
            },
        )
        return True
    except Exception as exc:
        print(f"   [FB Telegram] No se pudo notificar {aprobacion_id}: {redactar_secretos(str(exc))}")
        return False


def _ejecutar_envio_fb(
    *,
    copy_full: str,
    primer_comentario: str,
    preview_u: str,
    ruta_render: str,
    derechos: str,
    enlace: str,
    es_reel: bool,
    page_id: str,
    page_token: str,
    pub_reel_fn: object,
    pub_com_fn: object,
    aid: str,
) -> tuple[dict[str, object], bool | None]:
    if es_reel:
        if not callable(pub_reel_fn):
            return {"ok": False, "error": "facebook_mirror.py no disponible."}, None
        local_path = _ruta_video_local_segura(ruta_render) or _ruta_video_local_segura(preview_u)
        video_dl = "" if local_path else _url_descarga_drive_directa(preview_u)
        if not local_path and (not video_dl or not url_publica_segura(video_dl, verificar_dns=True)):
            return {"ok": False, "error": "URL/ruta de vídeo inválida o bloqueada por SSRF/DNS."}, None
        try:
            raw_res: object = pub_reel_fn(
                caption=copy_full,
                mp4_path=local_path,
                video_url=video_dl,
                page_id=page_id,
                page_token=page_token,
                video_state="PUBLISHED",
                esperar_estado=True,
            )
            res_pub = (
                {str(k): v for k, v in raw_res.items()}
                if isinstance(raw_res, dict)
                else {"ok": False, "error": "Respuesta inválida de facebook_mirror."}
            )
        except Exception as exc_reel:
            res_pub = {"ok": False, "error": redactar_secretos(str(exc_reel))}
    else:
        imgs = (
            [_url_descarga_drive_directa(preview_u)]
            if (preview_u and derechos_permite_imagen(derechos))
            else []
        )
        res_pub = _publicar_album_o_post_fb(
            page_id,
            page_token,
            copy_full,
            imagenes_urls=[u for u in imgs if u],
            enlace=enlace,
            incluir_enlace_en_feed=not bool(primer_comentario),
        )

    primer_com_ok: bool | None = None
    if bool(res_pub.get("ok")):
        target_id = str(res_pub.get("video_id") or res_pub.get("post_id") or "").strip()
        if primer_comentario and target_id and callable(pub_com_fn):
            try:
                raw_com: object = pub_com_fn(
                    target_id,
                    primer_comentario,
                    page_id=page_id,
                    page_token=page_token,
                )
                primer_com_ok = bool(raw_com.get("ok")) if isinstance(raw_com, dict) else False
            except Exception as exc_com:
                primer_com_ok = False
                print(f"   [FB Primer Comentario] Error en {aid}: {redactar_secretos(str(exc_com))[:160]}")
    return res_pub, primer_com_ok


def _publicar_desde_programadas_fb(
    conn: sqlite3.Connection,
    *,
    page_id: str,
    page_token: str,
    dry_run: bool,
    tg_hub: TelegramAprobacionHub | None,
    ref_utc: datetime,
    pub_reel_fn: object,
    pub_com_fn: object,
    ya_procesadas: set[str],
) -> list[dict[str, object]]:
    """Publica piezas aprobadas directamente desde `programadas_plataforma` (Suite Web / Sheets)."""
    rows = conn.execute(
        """
        SELECT p.*, c.origen_id AS cola_origen_id, c.origen_pestana AS cola_origen_pestana,
               c.derechos_uso AS cola_derechos, c.dictamen_juez AS cola_dictamen,
               c.url_utm AS cola_utm, c.estado AS cola_estado
        FROM programadas_plataforma p
        LEFT JOIN cola_editorial_plataforma c ON c.id_pieza = p.id_pieza
        WHERE p.plataforma = 'facebook'
          AND p.estado IN ('PROGRAMADO', 'REINTENTO_1', 'REINTENTO_2')
        ORDER BY p.slot_utc_iso ASC
        """
    ).fetchall()
    resultados: list[dict[str, object]] = []
    for r in rows:
        id_prog = str(r["id_prog"])
        id_pieza = str(r["id_pieza"] or id_prog)
        if id_pieza in ya_procesadas or id_prog in ya_procesadas:
            continue
        dt_slot = _parsear_iso_utc(str(r["slot_utc_iso"] or ""))
        if dt_slot is None or dt_slot > ref_utc:
            continue

        derechos = str(r["cola_derechos"] or "PROPIO_CEDIDO")
        modo_v = str(r["modo_video"] or "").upper()
        media_u = str(r["media_url"] or "")
        es_reel = (
            media_u.lower().endswith(".mp4")
            or "REEL" in modo_v
            or str(r["cola_origen_pestana"] or "") in ("Cola_Reels", "videoteca_clips")
        )
        if es_reel and not _derechos_permite_publicar_reel(derechos):
            conn.execute(
                "UPDATE programadas_plataforma SET estado = 'BLOQUEADO_DERECHOS', actualizado_en = ? WHERE id_prog = ?",
                (utc_now_iso(), id_prog),
            )
            conn.commit()
            resultados.append({"id_prog": id_prog, "estado": "bloqueado_derechos"})
            continue

        # Si entró por piloto automático sin aprobación explícita, exige los 4 candados verdes.
        if str(r["cola_estado"] or "").upper() == "LISTO_PILOTO":
            ok_pil, mot_pil = puede_autopublicar_fail_closed(
                conn,
                Plataforma.FACEBOOK,
                derechos_ok=_derechos_permite_publicar_reel(derechos),
                juez_fuente_cerrada_ok=str(r["cola_dictamen"] or "").upper() == "VERIFICADO_OK",
                qa_visual_ok=bool(media_u),
                cuota_ok=True,
            )
            if not ok_pil:
                resultados.append({"id_prog": id_prog, "estado": "freno_fail_closed", "motivo": mot_pil})
                continue

        if dry_run:
            resultados.append({"id_prog": id_prog, "id_pieza": id_pieza, "estado": "dry_run_listo"})
            continue

        if not page_id or not page_token:
            resultados.append({"id_prog": id_prog, "estado": "reintentar", "error": "Faltan credenciales de página FB."})
            continue

        res_pub, primer_com_ok = _ejecutar_envio_fb(
            copy_full=str(r["copy_completo"] or r["titulo"] or ""),
            primer_comentario=str(r["primer_comentario"] or ""),
            preview_u=media_u,
            ruta_render=media_u,
            derechos=derechos,
            enlace=str(r["cola_utm"] or ""),
            es_reel=es_reel,
            page_id=page_id,
            page_token=page_token,
            pub_reel_fn=pub_reel_fn,
            pub_com_fn=pub_com_fn,
            aid=id_prog,
        )
        ahora = utc_now_iso()
        if bool(res_pub.get("ok")):
            permalink = str(res_pub.get("permalink") or "")
            pub_red_id = str(res_pub.get("video_id") or res_pub.get("post_id") or "")
            conn.execute(
                """
                UPDATE programadas_plataforma
                SET estado = 'PUBLICADO', id_publicacion_red = ?, url_publicada = ?, actualizado_en = ?
                WHERE id_prog = ?
                """,
                (pub_red_id, permalink, ahora, id_prog),
            )
            conn.execute(
                "UPDATE cola_editorial_plataforma SET estado = 'PUBLICADO', actualizado_en = ? WHERE id_pieza = ?",
                (ahora, id_pieza),
            )
            marcar_uso_plataforma(
                conn,
                Plataforma.FACEBOOK,
                str(r["cola_origen_id"] or id_pieza),
                "PUBLICADO",
                origen_pestana=str(r["cola_origen_pestana"] or ""),
                ref_publicacion=pub_red_id or id_prog,
            )
            conn.commit()
            if tg_hub is not None and permalink:
                _notificar_publicacion_telegram(
                    tg_hub, id_prog, str(r["titulo"] or "Reel"), permalink, primer_comentario_ok=primer_com_ok
                )
            resultados.append({"id_prog": id_prog, "estado": "publicada", "permalink": permalink})
        else:
            est_act = str(r["estado"] or "PROGRAMADO").upper()
            sig_est = "REINTENTO_1" if est_act == "PROGRAMADO" else ("REINTENTO_2" if est_act == "REINTENTO_1" else "ERROR")
            err_txt = redactar_secretos(str(res_pub.get("error") or "Error desconocido"))[:260]
            conn.execute(
                "UPDATE programadas_plataforma SET estado = ?, resultado_auditoria = ?, actualizado_en = ? WHERE id_prog = ?",
                (sig_est, err_txt, ahora, id_prog),
            )
            conn.commit()
            resultados.append({"id_prog": id_prog, "estado": sig_est, "error": err_txt})
    return resultados


def publicar_aprobadas_facebook(
    conn: sqlite3.Connection,
    *,
    page_id: str = "",
    page_token: str = "",
    dry_run: bool = False,
    tg_hub: TelegramAprobacionHub | None = None,
    ahora_utc: datetime | None = None,
    exigir_hash: bool = True,
) -> list[dict[str, object]]:
    """Publica piezas aprobadas desde `telegram_aprobaciones` y `programadas_plataforma`."""
    ref_utc = (ahora_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if tg_hub is not None:
        tg_hub.sincronizar_respuestas_telegram()
        reprocesar_modificadas_fb(conn, tg_hub=tg_hub)

    compactar_y_reubicar_cola_fb(conn, ahora_utc=ref_utc, exigir_hash=exigir_hash)

    pendientes = listar_aprobadas_en_ventana(
        conn,
        Plataforma.FACEBOOK.value,
        ahora_utc=ref_utc,
        exigir_hash=exigir_hash,
    )
    if not dry_run and (not page_id or not page_token):
        page_id, page_token = resolver_page_id_y_token_fb()

    fb_mirror = _cargar_facebook_mirror()
    pub_reel_fn = getattr(fb_mirror, "publicar_reel_facebook", None) if fb_mirror is not None else None
    pub_com_fn = getattr(fb_mirror, "publicar_primer_comentario_facebook", None) if fb_mirror is not None else None
    resultados: list[dict[str, object]] = []
    procesadas_ids: set[str] = set()

    for item in pendientes:
        aid = str(item["aprobacion_id"])
        procesadas_ids.add(aid)
        _sincronizar_pieza_cola_fb(conn, aid, item, estado_cola="APROBADO")
        row_cola = conn.execute(
            "SELECT intentos, estado FROM fb_cola_autonoma WHERE pieza_id = ?",
            (aid,),
        ).fetchone()
        intentos_actuales = int(row_cola["intentos"] or 0) if row_cola is not None else 0
        if row_cola is not None and (
            intentos_actuales >= MAX_REINTENTOS_PUBLICACION
            or str(row_cola["estado"] or "") == "error_permanente"
        ):
            continue

        payload = item.get("payload")
        payload_d = {str(k): v for k, v in payload.items()} if isinstance(payload, dict) else {}
        copy_full = str(payload_d.get("copy_completo") or item.get("titulo") or "")
        primer_comentario = str(payload_d.get("primer_comentario_sugerido") or "").strip()
        preview_u = str(item.get("preview_url") or "")
        ruta_render = str(payload_d.get("ruta_video_render") or payload_d.get("video_salida") or "")
        derechos = str(item.get("derechos_uso") or "")
        enlace = str(payload_d.get("url_utm") or "")
        origen_id = str(item.get("origen_id") or aid)
        origen_pest = str(payload_d.get("origen_pestana") or "")

        es_reel = (
            bool(payload_d.get("es_video"))
            or preview_u.lower().endswith(".mp4")
            or origen_pest in ("Cola_Reels", "videoteca_clips")
        )
        if es_reel and not _derechos_permite_publicar_reel(derechos):
            err_lic = f"Bloqueado por derechos no comerciales: {derechos}"
            conn.execute(
                "UPDATE fb_cola_autonoma SET ultimo_error = ?, estado = 'error_permanente' WHERE pieza_id = ?",
                (err_lic[:300], aid),
            )
            conn.execute(
                "UPDATE programadas_plataforma SET estado = 'BLOQUEADO_DERECHOS', actualizado_en = ? WHERE id_pieza = ?",
                (utc_now_iso(), aid),
            )
            conn.commit()
            resultados.append({"aprobacion_id": aid, "estado": "error_permanente", "error": err_lic})
            continue

        if dry_run:
            resultados.append(
                {
                    "aprobacion_id": aid,
                    "estado": "dry_run_listo",
                    "slot": item["slot_propuesto_madrid"],
                    "con_primer_comentario": bool(primer_comentario),
                }
            )
            continue

        if not page_id or not page_token:
            resultados.append({"aprobacion_id": aid, "estado": "reintentar", "error": "Faltan credenciales de página FB."})
            continue

        res_pub, primer_com_ok = _ejecutar_envio_fb(
            copy_full=copy_full,
            primer_comentario=primer_comentario,
            preview_u=preview_u,
            ruta_render=ruta_render,
            derechos=derechos,
            enlace=enlace,
            es_reel=es_reel,
            page_id=page_id,
            page_token=page_token,
            pub_reel_fn=pub_reel_fn,
            pub_com_fn=pub_com_fn,
            aid=aid,
        )

        ahora = utc_now_iso()
        if bool(res_pub.get("ok")):
            permalink = str(res_pub.get("permalink") or "")
            target_id = str(res_pub.get("video_id") or res_pub.get("post_id") or "").strip()
            marcar_publicada(conn, aid, url_publicada=permalink)
            conn.execute("UPDATE fb_cola_autonoma SET estado = 'publicada' WHERE pieza_id = ?", (aid,))
            conn.execute(
                "UPDATE cola_editorial_plataforma SET estado = 'PUBLICADO', actualizado_en = ? WHERE id_pieza = ?",
                (ahora, aid),
            )
            conn.execute(
                """
                UPDATE programadas_plataforma
                SET estado = 'PUBLICADO', id_publicacion_red = ?, url_publicada = ?, actualizado_en = ?
                WHERE id_pieza = ? OR id_prog = ?
                """,
                (target_id, permalink, ahora, aid, f"PROG_{aid}"),
            )
            marcar_uso_plataforma(
                conn,
                Plataforma.FACEBOOK,
                origen_id,
                "PUBLICADO",
                origen_pestana=origen_pest,
                ref_publicacion=target_id or aid,
            )
            conn.commit()
            tg_notificado = False
            if tg_hub is not None and permalink:
                tg_notificado = _notificar_publicacion_telegram(
                    tg_hub,
                    aid,
                    str(item.get("titulo") or "Reel"),
                    permalink,
                    primer_comentario_ok=primer_com_ok,
                )
            res_item: dict[str, object] = {
                "aprobacion_id": aid,
                "estado": "publicada",
                "permalink": permalink,
                "tg_notificado": tg_notificado,
            }
            if primer_com_ok is not None:
                res_item["primer_comentario_ok"] = primer_com_ok
            resultados.append(res_item)
        else:
            err_txt = redactar_secretos(str(res_pub.get("error") or "Error desconocido"))[:300]
            intentos_nuevos = intentos_actuales + 1
            est_cola = "error_permanente" if intentos_nuevos >= MAX_REINTENTOS_PUBLICACION else "reintentar"
            conn.execute(
                "UPDATE fb_cola_autonoma SET intentos = ?, ultimo_error = ?, estado = ? WHERE pieza_id = ?",
                (intentos_nuevos, err_txt, est_cola, aid),
            )
            conn.commit()
            resultados.append({"aprobacion_id": aid, "estado": est_cola, "error": err_txt})

    # Publicación nativa desde Suite Web / Sheets (`programadas_plataforma`)
    resultados.extend(
        _publicar_desde_programadas_fb(
            conn,
            page_id=page_id,
            page_token=page_token,
            dry_run=dry_run,
            tg_hub=tg_hub,
            ref_utc=ref_utc,
            pub_reel_fn=pub_reel_fn,
            pub_com_fn=pub_com_fn,
            ya_procesadas=procesadas_ids,
        )
    )
    return resultados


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


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Preparador y publicador Facebook v28.0 (Plano Omnicanal + Telegram opcional)."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--modo", choices=("preparar", "publicar", "ambos"), default="ambos")
    parser.add_argument("--cola-reels-json", type=Path, default=None)
    parser.add_argument("--libro-paginas-json", type=Path, default=None)
    parser.add_argument("--salzillo-obras-json", type=Path, default=None)
    parser.add_argument("--url-catalogo", type=str, default="")
    parser.add_argument("--max-propuestas", type=int, default=3)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--salida-json", type=Path, default=Path("estado/fb_publicador_resultado.json"))
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    conn = inicializar_db_ecosistema(Path(args.db))
    tg_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    tg_hub = TelegramAprobacionHub(conn, tg_token, tg_chat) if (tg_token and tg_chat) else None
    modo_auto = obtener_modo_autonomia(conn, Plataforma.FACEBOOK)

    prep_res: list[dict[str, object]] = []
    pub_res: list[dict[str, object]] = []
    try:
        if args.modo in ("preparar", "ambos"):
            piezas: list[PiezaBaseFuente] = []
            piezas.extend(piezas_desde_cola_reels(_cargar_matriz_json(args.cola_reels_json), args.url_catalogo))
            piezas.extend(piezas_desde_libro_paginas(_cargar_matriz_json(args.libro_paginas_json), args.url_catalogo))
            piezas.extend(piezas_desde_salzillo_obras(_cargar_matriz_json(args.salzillo_obras_json), args.url_catalogo))
            piezas.extend(
                piezas_desde_videoteca_clips(conn, args.url_catalogo, plataforma=Plataforma.FACEBOOK)
            )
            prep_res = preparar_propuestas_fb(
                conn,
                piezas,
                max_propuestas=max(1, int(args.max_propuestas)),
                tg_hub=tg_hub,
            )

        if args.modo in ("publicar", "ambos"):
            pub_res = publicar_aprobadas_facebook(
                conn,
                dry_run=bool(args.dry_run),
                tg_hub=tg_hub,
                exigir_hash=True,
            )
    finally:
        conn.close()

    resumen: dict[str, object] = {
        "generado_en": utc_now_iso(),
        "modo": args.modo,
        "modo_autonomia": modo_auto.value,
        "dry_run": bool(args.dry_run),
        "propuestas_enviadas_telegram": len(prep_res),
        "publicaciones_ejecutadas": pub_res,
    }
    escribir_json_atomico(Path(args.salida_json), resumen)
    print(
        redactar_secretos(
            json.dumps(
                {
                    "ok": True,
                    "modo_autonomia": modo_auto.value,
                    "propuestas": len(prep_res),
                    "publicadas": len(pub_res),
                }
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
