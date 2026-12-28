"""Orquestador y publicador Facebook con compuerta criptográfica Telegram (v27.0).

Integra:
- Índices reales de Cola_Reels, Libro_Paginas, Salzillo_Obras_Contratos y videoteca_clips.
- Especialistas independientes de Facebook (`agentes_especialistas_plataforma`).
- Aprobación obligatoria en Telegram con verificación SHA-256 (`exigir_hash=True`).
- Reubicación y compactación automática de huecos libres si una pieza quedó lejana.
- `facebook_mirror.py` blindado (Reels 3 fases + ffprobe) y álbumes/enlaces Graph v27.0.
- Notificación inmediata a Telegram con el enlace directo una vez publicado.
- Cero `Any`, SSRF/DNS + `permitir_redirects=False` en todas las llamadas autenticadas.

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore), ruff y tests_sistema.py.
"""

from __future__ import annotations

import argparse
import html
import importlib
import importlib.util
import json
import os
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from agentes_especialistas_plataforma import (
    BanditHorariosPlataforma,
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
    derechos_permite_imagen,
    escribir_json_atomico,
    inicializar_db_ecosistema,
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
_MAX_RESP_BYTES = 1_000_000


def _cargar_facebook_mirror() -> object | None:
    if importlib.util.find_spec("facebook_mirror") is None:
        return None
    try:
        return importlib.import_module("facebook_mirror")
    except Exception:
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
            try:
                vm: object = json.loads(video_meta_raw)
                if isinstance(vm, dict):
                    raw_d = vm.get("duracion_s") or vm.get("duration_s") or 0
                    dur_s = float(str(raw_d)) if str(raw_d).replace(".", "", 1).isdigit() else 0.0
                    mp4_url = str(vm.get("url") or vm.get("drive_url") or "")
            except (json.JSONDecodeError, ValueError):
                pass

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


def piezas_desde_videoteca_clips(conn: sqlite3.Connection, url_catalogo_base: str = "") -> list[PiezaBaseFuente]:
    rows = conn.execute(
        """
        SELECT c.clip_id, c.inicio_s, c.fin_s, c.cofradia_key, c.anio_verificado,
               c.paso_o_lugar, c.hecho_verificado, c.ruta_mp4, v.fuente, v.derechos_video
        FROM videoteca_clips c
        JOIN videoteca_indice v ON v.video_key = c.video_key
        WHERE c.estado = 'PENDIENTE_REVISION'
        ORDER BY CASE WHEN c.anio_verificado = '' THEN 1 ELSE 0 END ASC,
                 c.anio_verificado ASC,
                 c.calidad_score DESC
        LIMIT 10
        """
    ).fetchall()
    piezas: list[PiezaBaseFuente] = []
    for r in rows:
        dur = max(0.0, float(r["fin_s"]) - float(r["inicio_s"]))
        ruta = str(r["ruta_mp4"] or "")
        piezas.append(
            PiezaBaseFuente(
                origen_id=str(r["clip_id"]),
                origen_pestana="videoteca_clips",
                titulo=f"{r['paso_o_lugar']} ({r['anio_verificado'] or 'Archivo'})",
                cofradia_o_tema=str(r["cofradia_key"]),
                fecha_doc=str(r["anio_verificado"] or ""),
                fuente_documental=str(r["fuente"]),
                texto_base=str(r["hecho_verificado"]),
                derechos_uso=str(r["derechos_video"]),
                es_video=True,
                duracion_s=dur,
                preview_url=ruta if ruta.startswith("https://") else "",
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
            dec: object = json.loads(raw) if raw.strip() else {}
            return status, dec if isinstance(dec, dict) else {"raw": redactar_secretos(raw[:240])}
    except urllib.error.HTTPError as exc:
        try:
            raw_err = exc.read(16384).decode("utf-8", errors="replace")
        except OSError:
            raw_err = ""
        try:
            dec_err: object = json.loads(raw_err)
            return int(exc.code), dec_err if isinstance(dec_err, dict) else {"error": {"message": redactar_secretos(raw_err)}}
        except json.JSONDecodeError:
            return int(exc.code), {"error": {"message": redactar_secretos(raw_err)}}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc_net:
        return 0, {"error": {"message": redactar_secretos(str(exc_net))}}


def _publicar_album_o_post_fb(
    page_id: str,
    page_token: str,
    mensaje: str,
    *,
    imagenes_urls: list[str],
    enlace: str,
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
    elif enlace and url_publica_segura(enlace, verificar_dns=False):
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


def _registrar_en_cola_fb(
    conn: sqlite3.Connection,
    aprobacion_id: str,
    item_tg: dict[str, object],
) -> None:
    payload = item_tg.get("payload")
    payload_d = payload if isinstance(payload, dict) else {}
    slot_utc_str = str(item_tg.get("slot_propuesto_utc") or utc_now_iso())
    try:
        slot_unix = int(datetime.fromisoformat(slot_utc_str.replace("Z", "+00:00")).timestamp())
    except ValueError:
        slot_unix = int(datetime.now(timezone.utc).timestamp())

    conn.execute(
        """
        INSERT OR IGNORE INTO fb_cola_autonoma (
            pieza_id, origen_pestana, origen_id, formato, score_compartibilidad,
            programada_utc, programada_unix, estado, intentos, ultimo_error, payload_json, creado_en
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'aprobada_telegram', 0, '', ?, ?)
        """,
        (
            aprobacion_id,
            str(payload_d.get("origen_pestana") or "telegram"),
            str(item_tg.get("origen_id") or aprobacion_id),
            "REEL_9_16" if payload_d.get("es_video") else "ALBUM_O_FICHA",
            float(str(item_tg.get("score_auditor") or 8.0)),
            slot_utc_str,
            slot_unix,
            json.dumps(payload_d, ensure_ascii=False),
            utc_now_iso(),
        ),
    )
    conn.commit()


def compactar_y_reubicar_cola_fb(
    conn: sqlite3.Connection,
    *,
    ahora_utc: datetime | None = None,
) -> int:
    """Acerca piezas aprobadas programadas muy lejos (>4 días) si hoy/mañana hay franjas libres."""
    ref_utc = ahora_utc or datetime.now(timezone.utc)
    ref_es = ref_utc.astimezone(TZ_MADRID)
    limite_lejana = (ref_utc + timedelta(days=4)).isoformat()

    rows = conn.execute(
        """
        SELECT * FROM telegram_aprobaciones
        WHERE plataforma = 'facebook'
          AND estado IN ('APROBADA', 'MODIFICADA_LISTA')
          AND slot_propuesto_utc > ?
        ORDER BY slot_propuesto_utc ASC
        """,
        (limite_lejana,),
    ).fetchall()

    if not rows:
        return 0

    candidatas_dias: list[tuple[datetime, str, str]] = []
    for delta_dias in (0, 1, 2):
        dia_obj = ref_es + timedelta(days=delta_dias)
        for h_hora, h_min in ((13, 15), (20, 15), (18, 15)):
            dt_cand_es = dia_obj.replace(hour=h_hora, minute=h_min, second=0, microsecond=0)
            if dt_cand_es <= ref_es + timedelta(minutes=10):
                continue
            dt_cand_utc = dt_cand_es.astimezone(timezone.utc)
            iso_utc = dt_cand_utc.replace(microsecond=0).isoformat()
            madrid_str = dt_cand_es.strftime("%Y-%m-%d %H:%M")
            candidatas_dias.append((dt_cand_utc, iso_utc, madrid_str))

    compactadas = 0
    for r in rows:
        aid = str(r["aprobacion_id"])
        try:
            dec: object = json.loads(str(r["payload_json"]))
            payload = dec if isinstance(dec, dict) else {}
        except json.JSONDecodeError:
            payload = {}

        nuevo_slot_utc = ""
        nuevo_slot_madrid = ""
        for _, iso_u, mad_s in candidatas_dias:
            ocupado = conn.execute(
                """
                SELECT 1 FROM telegram_aprobaciones
                WHERE plataforma = 'facebook'
                  AND estado IN ('APROBADA', 'MODIFICADA_LISTA', 'PUBLICADA')
                  AND (
                      slot_propuesto_utc = ?
                      OR date(slot_propuesto_utc) = date(?)
                  )
                """,
                (iso_u, iso_u),
            ).fetchone()
            if ocupado is None:
                nuevo_slot_utc = iso_u
                nuevo_slot_madrid = mad_s
                break

        if not nuevo_slot_utc:
            continue

        payload["slot_propuesto_utc"] = nuevo_slot_utc
        payload["slot_propuesto_madrid"] = nuevo_slot_madrid
        nueva_firma = calcular_hash_aprobacion(
            plataforma="facebook",
            slot_propuesto_utc=nuevo_slot_utc,
            titulo=str(r["titulo"]),
            preview_url=str(r["preview_url"] or ""),
            derechos_uso=str(r["derechos_uso"]),
            copy_principal=extraer_copy_canonico(payload),
        )
        conn.execute(
            """
            UPDATE telegram_aprobaciones
            SET slot_propuesto_utc = ?, slot_propuesto_madrid = ?,
                approved_sha256 = ?, payload_json = ?, actualizado_en = ?
            WHERE aprobacion_id = ?
            """,
            (
                nuevo_slot_utc,
                nuevo_slot_madrid,
                nueva_firma,
                json.dumps(payload, ensure_ascii=False),
                utc_now_iso(),
                aid,
            ),
        )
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
        res = evaluar_y_enviar_a_telegram(conn, pieza, Plataforma.FACEBOOK)
        if bool(res.get("aprobada_por_auditor")) and bool(res.get("encolada_telegram")):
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
        try:
            dec: object = json.loads(str(r["payload_json"]))
            payload_old = dec if isinstance(dec, dict) else {}
        except json.JSONDecodeError:
            payload_old = {}
        notas = str(r["notas_editor"] or payload_old.get("instruccion_editor") or "").strip()
        pieza = PiezaBaseFuente(
            origen_id=str(r["origen_id"]),
            origen_pestana=str(payload_old.get("origen_pestana") or "telegram"),
            titulo=str(r["titulo"]),
            cofradia_o_tema=str(payload_old.get("cofradia_o_tema") or "Semana Santa de Murcia"),
            fecha_doc=str(payload_old.get("fecha_doc") or ""),
            fuente_documental=str(payload_old.get("fuente_documental") or "Archivo"),
            texto_base=str(payload_old.get("copy_cuerpo") or str(r["titulo"])),
            derechos_uso=str(r["derechos_uso"]),
            es_video=bool(payload_old.get("es_video", False)),
            preview_url=str(r["preview_url"] or ""),
            imagen_url=str(payload_old.get("imagen_url") or ""),
            url_catalogo=str(payload_old.get("url_catalogo") or ""),
        )
        mkt = especialista_marketing_plataforma(pieza, Plataforma.FACEBOOK)
        adapt = estratega_adaptar_pieza(
            pieza,
            Plataforma.FACEBOOK,
            mkt,
            notas_editor=notas,
            tendencias_resumen=tend_resumen,
        )
        aud = auditar_pieza_plataforma(pieza, adapt, Plataforma.FACEBOOK)
        if not aud.aprobado:
            continue
        nuevo_payload = {**payload_old, **mkt, **adapt}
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
    """Publica piezas aprobadas en ventana óptima o compactadas por el estratega."""
    if tg_hub is not None:
        tg_hub.sincronizar_respuestas_telegram()
        reprocesar_modificadas_fb(conn, tg_hub=tg_hub)

    compactar_y_reubicar_cola_fb(conn, ahora_utc=ahora_utc)

    pendientes = listar_aprobadas_en_ventana(
        conn,
        Plataforma.FACEBOOK.value,
        ahora_utc=ahora_utc,
        exigir_hash=exigir_hash,
    )
    if not pendientes:
        return []

    if not dry_run and (not page_id or not page_token):
        page_id, page_token = resolver_page_id_y_token_fb()

    fb_mirror = _cargar_facebook_mirror()
    pub_reel_fn = getattr(fb_mirror, "publicar_reel_facebook", None) if fb_mirror is not None else None
    resultados: list[dict[str, object]] = []

    for item in pendientes:
        aid = str(item["aprobacion_id"])
        _registrar_en_cola_fb(conn, aid, item)
        row_cola = conn.execute(
            "SELECT intentos, estado FROM fb_cola_autonoma WHERE pieza_id = ?",
            (aid,),
        ).fetchone()
        if row_cola is not None and (
            int(row_cola["intentos"]) >= MAX_REINTENTOS_PUBLICACION
            or str(row_cola["estado"]) == "error_permanente"
        ):
            continue

        payload = item.get("payload")
        payload_d = payload if isinstance(payload, dict) else {}
        copy_full = str(payload_d.get("copy_completo") or item.get("titulo") or "")
        preview_u = str(item.get("preview_url") or "")
        ruta_render = str(payload_d.get("ruta_video_render") or payload_d.get("video_salida") or "")
        derechos = str(item.get("derechos_uso") or "")
        enlace = str(payload_d.get("url_utm") or "")

        if dry_run:
            resultados.append({"aprobacion_id": aid, "estado": "dry_run_listo", "slot": item["slot_propuesto_madrid"]})
            continue

        if not page_id or not page_token:
            resultados.append({"aprobacion_id": aid, "estado": "reintentar", "error": "Faltan credenciales de página FB."})
            continue

        es_reel = (
            bool(payload_d.get("es_video"))
            or preview_u.lower().endswith(".mp4")
            or str(payload_d.get("origen_pestana") or "") in ("Cola_Reels", "videoteca_clips")
        )
        res_pub: dict[str, object]
        if es_reel:
            if not callable(pub_reel_fn):
                res_pub = {"ok": False, "error": "facebook_mirror.py no disponible."}
            else:
                local_path = _ruta_video_local_segura(ruta_render) or _ruta_video_local_segura(preview_u)
                video_dl = "" if local_path else _url_descarga_drive_directa(preview_u)
                if not local_path and (not video_dl or not url_publica_segura(video_dl, verificar_dns=True)):
                    res_pub = {"ok": False, "error": "URL/ruta de vídeo inválida o bloqueada por SSRF/DNS."}
                else:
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
            )

        if bool(res_pub.get("ok")):
            permalink = str(res_pub.get("permalink") or "")
            marcar_publicada(conn, aid, url_publicada=permalink)
            conn.execute(
                "UPDATE fb_cola_autonoma SET estado = 'publicada' WHERE pieza_id = ?",
                (aid,),
            )
            conn.commit()
            resultados.append({"aprobacion_id": aid, "estado": "publicada", "permalink": permalink})

            if tg_hub is not None and permalink:
                tg_hub._call(
                    "sendMessage",
                    {
                        "chat_id": tg_hub._chat_id,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": False,
                        "text": (
                            f"🎉 <b>PUBLICADO CON ÉXITO EN FACEBOOK</b>\n\n"
                            f"<b>ID:</b> <code>{html.escape(aid)}</code>\n"
                            f"<b>Título:</b> {html.escape(str(item.get('titulo') or 'Reel'))}\n\n"
                            f'🔗 <a href="{html.escape(permalink, quote=True)}">Ver publicación en Facebook ↗</a>'
                        ),
                    },
                )
        else:
            err_txt = redactar_secretos(str(res_pub.get("error") or "Error desconocido"))[:300]
            intentos_nuevos = (int(row_cola["intentos"]) if row_cola is not None else 0) + 1
            est_cola = "error_permanente" if intentos_nuevos >= MAX_REINTENTOS_PUBLICACION else "reintentar"
            conn.execute(
                """
                UPDATE fb_cola_autonoma
                SET intentos = ?, ultimo_error = ?, estado = ?
                WHERE pieza_id = ?
                """,
                (intentos_nuevos, err_txt, est_cola, aid),
            )
            conn.commit()
            resultados.append({"aprobacion_id": aid, "estado": est_cola, "error": err_txt})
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
        description="Preparador y publicador Facebook con aprobación criptográfica en Telegram."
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

    prep_res: list[dict[str, object]] = []
    pub_res: list[dict[str, object]] = []
    try:
        if args.modo in ("preparar", "ambos"):
            piezas: list[PiezaBaseFuente] = []
            piezas.extend(piezas_desde_cola_reels(_cargar_matriz_json(args.cola_reels_json), args.url_catalogo))
            piezas.extend(piezas_desde_libro_paginas(_cargar_matriz_json(args.libro_paginas_json), args.url_catalogo))
            piezas.extend(piezas_desde_salzillo_obras(_cargar_matriz_json(args.salzillo_obras_json), args.url_catalogo))
            piezas.extend(piezas_desde_videoteca_clips(conn, args.url_catalogo))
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
        "dry_run": bool(args.dry_run),
        "propuestas_enviadas_telegram": len(prep_res),
        "publicaciones_ejecutadas": pub_res,
    }
    escribir_json_atomico(Path(args.salida_json), resumen)
    print(redactar_secretos(json.dumps({"ok": True, "propuestas": len(prep_res), "publicadas": len(pub_res)})))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())