"""Hub blindado de aprobación humana por Telegram antes de publicar.

Soporta flujo de 1 fase (YT / TikTok / Threads / Clips) y flujo de 2 fases
para Facebook Reels:
  Fase 1: PENDIENTE_GUION_ENVIO -> PENDIENTE_GUION -> GUION_APROBADO -> (render + QA) -> Fase 2
  Fase 2: PENDIENTE_VIDEO_ENVIO -> sendVideo -> PENDIENTE_VIDEO -> APROBADA -> PUBLICADA

Conexión dual y tolerante a fallos:
- Si el webhook instantáneo de Code.gs (o Cloudflare Worker) está activo (getUpdates devuelve HTTP 409),
  descarga y confirma automáticamente los eventos pendientes desde la cola de la WebApp (?cron=tg_updates).
- Si no hay webhook, consulta directamente getUpdates con TELEGRAM_BOT_TOKEN.
- Registra el botón `≡ Menú` (`/cola`, `/ayuda`, `/menu`) y la barra fija inferior con botones.
- En Fase 2 (vídeo) ofrece `⚡ Adelantar y publicar hoy` y `📅 Mantener horario óptimo`.

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore), ruff y tests_sistema.py.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import secrets
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo

from ecosistema_contratos import (
    DEFAULT_HTTP_USER_AGENT,
    abrir_url_segura,
    calcular_hash_aprobacion,
    escribir_json_atomico,
    hash_estable,
    inicializar_db_ecosistema,
    kv_get,
    kv_set,
    redactar_secretos,
    url_publica_segura,
    utc_now_iso,
)

TZ_MADRID = ZoneInfo("Europe/Madrid")
TELEGRAM_API_BASE = "https://api.telegram.org"
GITHUB_API_VERSION = "2026-03-10"

_OFFSET_KV_KEY = "telegram_getupdates_offset"
_PENDING_EDIT_KV_KEY = "telegram_pending_edit_id"
_MENU_CMDS_KV_KEY = "telegram_bot_commands_ver"
_MENU_KB_KV_KEY = "telegram_quick_kb_ver"
_MENU_CMDS_VER = "v2"
_MENU_KB_VER = "v1"

_REGEX_CALLBACK = re.compile(r"^(APROBAR|APROBAR_YA|MODIFICAR|RECHAZAR):([a-z0-9]{2,6}_[a-f0-9]{12})$")
_REGEX_GH_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_MAX_TG_RESPONSE_BYTES = 2_000_000
_MAX_TG_VIDEO_BYTES = 50_000_000
_EXT_VIDEO_LOCAL = frozenset({".mp4", ".mov", ".webm"})
_ESTILOS_FB_VALIDOS = frozenset({"FB_CRONICA_RECORTE", "FB_ARCHIVO_VIVO", "FB_MISTERIO_DEBATE"})
_DERECHOS_VIDEO_BLOQUEADOS = frozenset(
    {
        "PENDIENTE_PERMISO",
        "SOLO_ARCHIVO",
        "NO_PUBLICAR",
        "BLOQUEADO",
        "SIN_LICENCIA",
        "RESTRINGIDO",
    }
)
_MAX_TELEGRAM_TEXT = 3900
_MAX_TELEGRAM_CAPTION = 1000


class TelegramTransportProtocol(Protocol):
    """Transporte HTTP POST JSON inyectable para pruebas offline."""

    def post_json(
        self,
        url: str,
        payload: dict[str, object],
        timeout_s: float = 20.0,
    ) -> tuple[int, dict[str, object]]: ...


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


def _es_video_pieza(payload: dict[str, object], preview_url: str) -> bool:
    return (
        bool(payload.get("es_video"))
        or preview_url.strip().lower().endswith(".mp4")
        or str(payload.get("origen_pestana") or "") in ("Cola_Reels", "videoteca_clips")
    )


def _derechos_bloquean_publicacion_video(derechos_raw: str) -> bool:
    norm = str(derechos_raw or "").strip().upper()
    if not norm:
        return False
    return any(tok in norm for tok in _DERECHOS_VIDEO_BLOQUEADOS)


def _es_url_telegram_api(url: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    return (
        parsed.scheme.lower() == "https"
        and (parsed.hostname or "").lower() == "api.telegram.org"
        and parsed.path.startswith("/bot")
    )


def _ya_en_ciclo_render_o_publicacion() -> bool:
    return os.environ.get("MODO_EXEC", "").strip() in ("completo", "solo_telegram_y_publicar")


def _dispatch_diferido_activo() -> bool:
    return os.environ.get("TG_DEFER_DISPATCH", "").strip() == "1"


def _disparar_workflow_ecosistema(modo: str = "solo_telegram_y_publicar") -> tuple[bool, str, str]:
    """Dispara `ecosistema_diario.yml` vía GitHub REST API `2026-03-10`."""
    token = (os.environ.get("GH_PAT") or os.environ.get("GITHUB_PAT") or "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "correlativasmurcianas/bot-correlativas").strip()
    if not token:
        return False, "sin_gh_pat", ""
    if not _REGEX_GH_REPO.fullmatch(repo):
        return False, "repo_invalido", ""

    url = f"https://api.github.com/repos/{repo}/actions/workflows/ecosistema_diario.yml/dispatches"
    payload = json.dumps(
        {"ref": "main", "inputs": {"modo": modo, "dry_run": "false"}},
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310
        url,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
            "Content-Type": "application/json",
            "User-Agent": DEFAULT_HTTP_USER_AGENT,
        },
        method="POST",
    )
    try:
        with abrir_url_segura(
            req,
            timeout_s=15.0,
            verificar_dns=True,
            permitir_redirects=False,
        ) as resp:
            code = int(getattr(resp, "status", 0))
            run_url = ""
            if code == 200:
                raw = resp.read(32768).decode("utf-8", errors="replace")
                try:
                    dec: object = json.loads(raw) if raw.strip() else {}
                except json.JSONDecodeError:
                    dec = {}
                if isinstance(dec, dict):
                    html_u = str(dec.get("html_url") or dec.get("run_url") or "").strip()
                    run_id = str(dec.get("workflow_run_id") or dec.get("id") or "").strip()
                    if html_u and url_publica_segura(html_u, verificar_dns=False):
                        run_url = html_u
                    elif run_id.isdigit():
                        run_url = f"https://github.com/{repo}/actions/runs/{run_id}"
            return code in (200, 204), f"HTTP_{code}", run_url
    except urllib.error.HTTPError as exc:
        return False, f"HTTP_{exc.code}", ""
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return False, _sanear_tg_log(str(exc))[:80], ""


class UrllibTelegramTransport:
    """Transporte stdlib seguro para Bot API de Telegram (DNS + sin redirecciones)."""

    def post_json(
        self,
        url: str,
        payload: dict[str, object],
        timeout_s: float = 20.0,
    ) -> tuple[int, dict[str, object]]:
        if not _es_url_telegram_api(url):
            return 0, {"ok": False, "description": "URL fuera de allowlist api.telegram.org"}
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(  # noqa: S310
            url,
            data=data,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with abrir_url_segura(
                req,
                timeout_s=timeout_s,
                verificar_dns=True,
                permitir_redirects=False,
            ) as resp:
                raw = resp.read(_MAX_TG_RESPONSE_BYTES).decode("utf-8", errors="replace")
                decoded: object = json.loads(raw) if raw.strip() else {}
                body = {str(k): v for k, v in decoded.items()} if isinstance(decoded, dict) else {"ok": False}
                return int(getattr(resp, "status", 200)), body
        except urllib.error.HTTPError as exc:
            try:
                raw_err = _sanear_tg_log(exc.read(16384).decode("utf-8", errors="replace"))
            except OSError:
                raw_err = ""
            try:
                decoded_err: object = json.loads(raw_err)
                body_err = (
                    {str(k): v for k, v in decoded_err.items()}
                    if isinstance(decoded_err, dict)
                    else {"ok": False, "description": raw_err}
                )
            except json.JSONDecodeError:
                body_err = {"ok": False, "description": raw_err}
            return int(exc.code), body_err
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc_net:
            return 0, {"ok": False, "description": _sanear_tg_log(str(exc_net))}


def _post_multipart_telegram(
    url: str,
    fields: dict[str, str],
    file_field: str,
    file_path: Path,
    mime_type: str = "video/mp4",
    timeout_s: float = 120.0,
) -> tuple[int, dict[str, object]]:
    """Sube un MP4 real por multipart/form-data seguro (anti CRLF + sin redirects)."""
    if not _es_url_telegram_api(url) or not file_path.is_file():
        return 0, {"ok": False, "description": "URL inválida o archivo inexistente"}
    tam = file_path.stat().st_size
    if tam <= 0 or tam > _MAX_TG_VIDEO_BYTES:
        return 0, {"ok": False, "description": f"Tamaño fuera de límite Telegram ({tam} bytes)"}

    boundary = f"----CorrelativasTG{uuid.uuid4().hex}"
    partes: list[bytes] = []
    for k, v in fields.items():
        safe_k = re.sub(r"[^a-zA-Z0-9_]", "", k)
        if not safe_k:
            continue
        partes.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{safe_k}"\r\n\r\n'
                f"{v}\r\n"
            ).encode("utf-8")
        )
    safe_field = re.sub(r"[^a-zA-Z0-9_]", "", file_field) or "video"
    safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", file_path.name) or "reel.mp4"
    partes.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{safe_field}"; filename="{safe_name}"\r\n'
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode("utf-8")
    )
    partes.append(file_path.read_bytes())
    partes.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    body_bytes = b"".join(partes)

    req = urllib.request.Request(  # noqa: S310
        url,
        data=body_bytes,
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with abrir_url_segura(
            req,
            timeout_s=timeout_s,
            verificar_dns=True,
            permitir_redirects=False,
        ) as resp:
            raw = resp.read(_MAX_TG_RESPONSE_BYTES).decode("utf-8", errors="replace")
            decoded: object = json.loads(raw) if raw.strip() else {}
            body = {str(k): v for k, v in decoded.items()} if isinstance(decoded, dict) else {"ok": False}
            return int(getattr(resp, "status", 200)), body
    except urllib.error.HTTPError as exc:
        try:
            raw_err = _sanear_tg_log(exc.read(16384).decode("utf-8", errors="replace"))
        except OSError:
            raw_err = ""
        try:
            dec_e: object = json.loads(raw_err)
            body_e = (
                {str(k): v for k, v in dec_e.items()}
                if isinstance(dec_e, dict)
                else {"ok": False, "description": raw_err}
            )
            return int(exc.code), body_e
        except json.JSONDecodeError:
            return int(exc.code), {"ok": False, "description": raw_err}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc_net:
        return 0, {"ok": False, "description": _sanear_tg_log(str(exc_net))}


@dataclass(frozen=True, slots=True)
class PropuestaAprobacion:
    """Solicitud de revisión enviada al editor humano vía Telegram."""

    aprobacion_id: str
    plataforma: str
    origen_id: str
    titulo: str
    slot_propuesto_utc: str
    slot_propuesto_madrid: str
    preview_url: str
    derechos_uso: str
    score_auditor: float
    payload: dict[str, object]


def _sanear_tg_log(texto: str) -> str:
    return redactar_secretos(str(texto or ""))


def _sanear_preview_al_guardar(preview_url: str) -> str:
    txt = str(preview_url or "").strip()
    if not txt or "\x00" in txt:
        return ""
    if url_publica_segura(txt, verificar_dns=False):
        return txt
    if "://" in txt or txt.lower().startswith(("javascript:", "data:")):
        return ""
    ruta = Path(txt)
    if ruta.suffix.lower() in _EXT_VIDEO_LOCAL and ".." not in ruta.parts:
        return txt
    return ""


def _leer_payload_dict(raw_json: object) -> dict[str, object]:
    try:
        dec: object = json.loads(str(raw_json or "{}"))
        return {str(k): v for k, v in dec.items()} if isinstance(dec, dict) else {}
    except json.JSONDecodeError:
        return {}


def extraer_copy_canonico(payload: dict[str, object]) -> str:
    return str(
        payload.get("copy_completo")
        or payload.get("texto_completo")
        or payload.get("descripcion")
        or payload.get("locucion")
        or ""
    ).strip()


def _calcular_hash_fila(row: sqlite3.Row, payload: dict[str, object]) -> str:
    return calcular_hash_aprobacion(
        plataforma=str(row["plataforma"]),
        slot_propuesto_utc=str(row["slot_propuesto_utc"]),
        titulo=str(row["titulo"]),
        preview_url=str(row["preview_url"] or ""),
        derechos_uso=str(row["derechos_uso"]),
        copy_principal=extraer_copy_canonico(payload),
    )


def _sincronizar_fb_cola_si_existe(
    conn: sqlite3.Connection,
    aprobacion_id: str,
    slot_utc: str,
    slot_unix: int,
    payload_json: str,
) -> None:
    tabla = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'fb_cola_autonoma'"
    ).fetchone()
    if tabla is None:
        return
    conn.execute(
        """
        UPDATE fb_cola_autonoma
        SET programada_utc = ?, programada_unix = ?, payload_json = ?
        WHERE pieza_id = ? AND estado != 'publicada'
        """,
        (slot_utc, slot_unix, payload_json, aprobacion_id),
    )


def _leer_estado_tg(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    val = kv_get(conn, key, "")
    if val:
        return val
    row = conn.execute(
        "SELECT payload_json FROM cache_ogc WHERE cache_key = ?",
        (key,),
    ).fetchone()
    if row is not None and row["payload_json"]:
        migrado = str(row["payload_json"])
        kv_set(conn, key, migrado, namespace="telegram_hub")
        conn.execute("DELETE FROM cache_ogc WHERE cache_key = ?", (key,))
        conn.commit()
        return migrado
    return default


def _guardar_estado_tg(conn: sqlite3.Connection, key: str, valor: str) -> None:
    kv_set(conn, key, valor, namespace="telegram_hub")


def crear_aprobacion_id(plataforma: str, origen_id: str) -> str:
    pref = re.sub(r"[^a-z0-9]", "", plataforma.lower())[:6] or "omni"
    return f"{pref}_{hash_estable(f'{plataforma}|{origen_id}', 12)}"


def registrar_propuesta_para_revision(
    conn: sqlite3.Connection,
    propuesta: PropuestaAprobacion,
) -> bool:
    existe = conn.execute(
        "SELECT 1 FROM telegram_aprobaciones WHERE aprobacion_id = ?",
        (propuesta.aprobacion_id,),
    ).fetchone()
    if existe is not None:
        return False

    conn.execute(
        """
        INSERT INTO telegram_aprobaciones (
            aprobacion_id, plataforma, origen_id, titulo, slot_propuesto_utc,
            slot_propuesto_madrid, preview_url, derechos_uso, score_auditor,
            estado, telegram_message_id, notas_editor, payload_json,
            approved_sha256, approved_by_user_id, approved_at, nonce, actualizado_en
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDIENTE_ENVIO', 0, '', ?, '', '', '', '', ?)
        """,
        (
            propuesta.aprobacion_id,
            propuesta.plataforma,
            propuesta.origen_id,
            propuesta.titulo[:220],
            propuesta.slot_propuesto_utc,
            propuesta.slot_propuesto_madrid,
            _sanear_preview_al_guardar(propuesta.preview_url),
            propuesta.derechos_uso,
            round(propuesta.score_auditor, 2),
            json.dumps(propuesta.payload, ensure_ascii=False),
            utc_now_iso(),
        ),
    )
    conn.commit()
    return True


def _formatear_tarjeta_html(row: sqlite3.Row) -> str:
    payload = _leer_payload_dict(row["payload_json"])
    plat = html.escape(str(row["plataforma"]).upper())
    titulo = html.escape(str(row["titulo"])[:220])
    slot_es = html.escape(str(row["slot_propuesto_madrid"]))
    derechos = html.escape(str(row["derechos_uso"]))
    score = float(row["score_auditor"])
    aid = html.escape(str(row["aprobacion_id"]))
    origen = html.escape(str(row["origen_id"])[:80])
    preview_url = str(row["preview_url"] or "").strip()
    fase = str(payload.get("fase") or "").upper()

    if fase == "GUION":
        estilo = html.escape(str(payload.get("estilo_fb") or "FB_CRONICA_RECORTE"))
        motivo_est = html.escape(str(payload.get("motivo_estilo") or "")[:220])
        loc_raw = str(payload.get("locucion") or "")
        escenas_raw = payload.get("escenas")
        escenas = [html.escape(str(e)[:120]) for e in escenas_raw[:3]] if isinstance(escenas_raw, list) else []
        hook = html.escape(str(payload.get("hook") or "")[:160])

        partes: list[str] = [
            f"🎬 <b>FASE 1/2 — GUION REEL [{plat}]</b> · <code>{aid}</code>",
            f"<b>Estilo:</b> {estilo}",
            f"<b>Por qué este estilo:</b> {motivo_est}" if motivo_est else "",
            f"<b>Fecha/Hora óptima (ES):</b> {slot_es}",
            f"<b>Auditor guion:</b> {score:.1f}/10 · <b>Derechos:</b> {derechos}",
            f"<b>Origen:</b> {origen}",
            f"<b>Título:</b> {titulo}",
            f"<b>Hook:</b> {hook}" if hook else "",
        ]
        cabecera = [p for p in partes if p]
        pie = (
            "\n\n✅ <i>Al pulsar Aceptar guion, se renderizará el MP4 con locución y música y te llegará en Fase 2 "
            "con las opciones «⚡ Adelantar y publicar hoy» o «📅 Mantener horario óptimo».</i>"
        )
        base_len = len("\n".join(cabecera)) + len(pie) + 120
        presupuesto = max(0, min(1800, 3850 - base_len))
        loc_esc = html.escape(loc_raw[:presupuesto])
        while len(loc_esc) > presupuesto and loc_raw:
            loc_raw = loc_raw[: max(0, len(loc_raw) - 40)]
            loc_esc = html.escape(loc_raw)
        txt = "\n".join(cabecera)
        if loc_esc:
            txt += f"\n\n<b>Guion de locución:</b>\n{loc_esc}"
        if escenas:
            txt += "\n\n<b>Escenas en pantalla:</b>\n" + "\n".join(f"• {e}" for e in escenas)
        return txt + pie

    es_video = _es_video_pieza(payload, preview_url)
    tipo_pieza = (
        "🎬 VÍDEO / REEL"
        if es_video
        else ("🧵 HILO DE TEXTO/FOTO" if str(row["plataforma"]).lower() in ("threads", "x") else "📸 POST FOTO + TEXTO")
    )
    hook = html.escape(str(payload.get("hook") or payload.get("titulo_linea_1") or "")[:180])
    raw_copy = extraer_copy_canonico(payload)
    motivo_slot = html.escape(str(payload.get("motivo_horario") or "Franja óptima por métricas de la plataforma")[:220])
    estrategia = html.escape(str(payload.get("angulo_marketing") or "")[:320])

    cabecera = [
        f"📣 <b>REVISIÓN [{plat}]</b> · <code>{aid}</code>",
        f"<b>Formato:</b> {tipo_pieza}",
        f"<b>Fecha/Hora óptima (ES):</b> {slot_es}",
        f"<b>Motivo horario:</b> {motivo_slot}",
        f"<b>Auditor:</b> {score:.1f}/10 · <b>Derechos:</b> {derechos}",
        f"<b>Origen:</b> {origen}",
        f"<b>Título:</b> {titulo}",
    ]
    if hook:
        cabecera.append(f"<b>Hook:</b> {hook}")
    if estrategia:
        cabecera.append(f"<b>Enfoque difusión:</b> {estrategia}")

    pie = ""
    if preview_url and url_publica_segura(preview_url, verificar_dns=False):
        pie = f'\n\n🔗 <a href="{html.escape(preview_url, quote=True)}">Abrir vista previa / recurso</a>'

    base_len = len("\n".join(cabecera)) + len(pie) + 40
    presupuesto_copy = max(0, min(1800, _MAX_TELEGRAM_TEXT - base_len))
    copy_seguro = ""
    if raw_copy and presupuesto_copy > 0:
        trozo = raw_copy[:presupuesto_copy]
        copy_esc = html.escape(trozo)
        while len(copy_esc) > presupuesto_copy and trozo:
            trozo = trozo[: max(0, len(trozo) - 40)]
            copy_esc = html.escape(trozo)
        copy_seguro = copy_esc

    texto = "\n".join(cabecera)
    if copy_seguro:
        texto += f"\n\n<b>Guion / Copy propuesto:</b>\n{copy_seguro}"
    return texto + pie


def _construir_teclado_revision(aprobacion_id: str, preview_url: str, *, es_guion: bool = False) -> dict[str, object]:
    """Teclado con doble vía en vídeo: publicar de inmediato vs respetar franja del algoritmo."""
    if es_guion:
        fila_acciones: list[dict[str, str]] = [
            {"text": "✅ Aceptar guion", "callback_data": f"APROBAR:{aprobacion_id}"},
            {"text": "✏️ Modificar", "callback_data": f"MODIFICAR:{aprobacion_id}"},
            {"text": "❌ Rechazar", "callback_data": f"RECHAZAR:{aprobacion_id}"},
        ]
        filas: list[list[dict[str, str]]] = [fila_acciones]
    else:
        fila_1 = [
            {"text": "⚡ Adelantar y publicar hoy", "callback_data": f"APROBAR_YA:{aprobacion_id}"},
            {"text": "📅 Mantener horario óptimo", "callback_data": f"APROBAR:{aprobacion_id}"},
        ]
        fila_2 = [
            {"text": "✏️ Modificar", "callback_data": f"MODIFICAR:{aprobacion_id}"},
            {"text": "❌ Rechazar", "callback_data": f"RECHAZAR:{aprobacion_id}"},
        ]
        filas = [fila_1, fila_2]

    if preview_url and url_publica_segura(preview_url, verificar_dns=False):
        filas.insert(0, [{"text": "👁️ Ver vista previa", "url": preview_url}])
    return {"inline_keyboard": filas}


def _parsear_directivas_edicion(
    texto: str,
    payload_actual: dict[str, object],
    *,
    permitir_guion_y_estilo: bool = True,
) -> tuple[dict[str, object], str, str, str, list[str]]:
    nuevo = dict(payload_actual)
    nuevo_slot_utc = ""
    nuevo_slot_es = ""
    notas_extra: list[str] = []
    advertencias: list[str] = []
    hubo_estructurado = False

    for linea in texto.splitlines():
        l_strip = linea.strip()
        if not l_strip:
            continue
        upper = l_strip.upper()
        if upper.startswith("HORA:"):
            val = l_strip.split(":", 1)[1].strip()
            m = re.match(r"^(\d{4}-\d{2}-\d{2})\s+(\d{1,2}):(\d{2})$", val)
            if m is not None:
                fecha_s, hh_s, mm_s = m.groups()
                try:
                    dt_es = datetime.strptime(
                        f"{fecha_s} {int(hh_s):02d}:{int(mm_s):02d}", "%Y-%m-%d %H:%M"
                    ).replace(tzinfo=TZ_MADRID)
                    nuevo_slot_es = dt_es.strftime("%Y-%m-%d %H:%M")
                    nuevo_slot_utc = dt_es.astimezone(timezone.utc).replace(microsecond=0).isoformat()
                    hubo_estructurado = True
                except ValueError:
                    notas_extra.append(l_strip)
            else:
                notas_extra.append(l_strip)
        elif upper.startswith("TITULO:"):
            val = l_strip.split(":", 1)[1].strip()
            if val:
                nuevo["titulo"] = val
                hubo_estructurado = True
        elif upper.startswith("HOOK:"):
            val = l_strip.split(":", 1)[1].strip()
            if val:
                nuevo["hook"] = val
                nuevo["titulo_linea_1"] = val
                hubo_estructurado = True
        elif upper.startswith("GUION:"):
            if not permitir_guion_y_estilo:
                advertencias.append("GUION ignorado: este vídeo ya está renderizado; rechaza y regenera en Fase 1.")
                continue
            val = l_strip.split(":", 1)[1].strip()
            if val:
                nuevo["locucion"] = val
                hubo_estructurado = True
        elif upper.startswith("ESTILO:"):
            if not permitir_guion_y_estilo:
                advertencias.append("ESTILO ignorado: este vídeo ya está renderizado; rechaza y regenera en Fase 1.")
                continue
            val = l_strip.split(":", 1)[1].strip().upper()
            if val in _ESTILOS_FB_VALIDOS:
                nuevo["estilo_fb"] = val
                hubo_estructurado = True
            else:
                notas_extra.append(l_strip)
        elif upper.startswith("COPY:"):
            val = l_strip.split(":", 1)[1].strip()
            if val:
                nuevo["copy_completo"] = val
                nuevo["texto_completo"] = val
                hubo_estructurado = True
        elif upper.startswith("NOTAS:"):
            val = l_strip.split(":", 1)[1].strip()
            if val:
                notas_extra.append(val)
        else:
            notas_extra.append(l_strip)

    if not hubo_estructurado and notas_extra:
        nuevo["instruccion_editor"] = " | ".join(notas_extra)
    return nuevo, nuevo_slot_utc, nuevo_slot_es, " | ".join(notas_extra), advertencias


def construir_ayuda_botones_html() -> str:
    """Guía breve en español de cada fase y botón para consultar en 1 toque."""
    return (
        "❓ <b>QUÉ HACE CADA BOTÓN</b>\n\n"
        "<b>FASE 1 — Propuesta de Guion (texto)</b>\n"
        "• <b>✅ Aceptar guion</b>: aprueba el texto y lanza el render MP4 (2–4 min). "
        "Cuando termine te llegará el vídeo para que decidas cuándo publicarlo.\n"
        "• <b>✏️ Modificar</b>: te pide cambios (<code>TITULO:</code>, <code>GUION:</code>, <code>NOTAS:</code>…).\n"
        "• <b>❌ Rechazar</b>: descarta la propuesta.\n\n"
        "<b>FASE 2 — Vídeo MP4 listo (o post YT/TikTok/Threads)</b>\n"
        "• <b>⚡ Adelantar y publicar hoy</b>: lo publica inmediatamente en el ciclo actual.\n"
        "• <b>📅 Mantener horario óptimo</b>: lo deja programado en la fecha/hora de España indicada.\n"
        "• <b>✏️ Modificar</b>: cambia título, copy o <code>HORA: AAAA-MM-DD HH:MM</code>.\n"
        "• <b>❌ Rechazar</b>: cancela la publicación.\n\n"
        "💡 Pulsa <b>📋 Ver cola</b> aquí abajo cuando quieras ver qué está pendiente o programado."
    )


def construir_resumen_cola_html(conn: sqlite3.Connection) -> str:
    """Genera informe legible del estado real de la cola para el botón `📋 Ver cola`."""
    rows = conn.execute(
        """
        SELECT aprobacion_id, plataforma, titulo, estado, slot_propuesto_madrid, actualizado_en
        FROM telegram_aprobaciones
        ORDER BY actualizado_en DESC
        LIMIT 80
        """
    ).fetchall()
    if not rows:
        return "📭 <b>Cola vacía</b>\nNo hay piezas registradas en <code>telegram_aprobaciones</code>."

    guiones_pend: list[sqlite3.Row] = []
    guiones_aprob: list[sqlite3.Row] = []
    videos_pend: list[sqlite3.Row] = []
    programadas: list[sqlite3.Row] = []
    publicadas: list[sqlite3.Row] = []
    rechazadas_qa: list[sqlite3.Row] = []

    for r in rows:
        est = str(r["estado"] or "").upper()
        if est in ("PENDIENTE_GUION_ENVIO", "PENDIENTE_GUION"):
            guiones_pend.append(r)
        elif est == "GUION_APROBADO":
            guiones_aprob.append(r)
        elif est in ("PENDIENTE_ENVIO", "PENDIENTE_REVISION", "PENDIENTE_VIDEO_ENVIO", "PENDIENTE_VIDEO"):
            videos_pend.append(r)
        elif est in ("APROBADA", "MODIFICADA_LISTA"):
            programadas.append(r)
        elif est == "PUBLICADA":
            publicadas.append(r)
        elif est == "RECHAZADO_QA_VISUAL":
            rechazadas_qa.append(r)

    programadas.sort(key=lambda x: str(x["slot_propuesto_madrid"] or ""))
    lineas: list[str] = ["📊 <b>ESTADO REAL DE LA COLA (ecosistema.db)</b>"]
    lineas.append(
        f"• Guiones esperando tu decisión: <b>{len(guiones_pend)}</b>\n"
        f"• Guiones aprobados esperando render MP4: <b>{len(guiones_aprob)}</b>\n"
        f"• Vídeos/posts esperando tu revisión (Fase 2): <b>{len(videos_pend)}</b>\n"
        f"• Aprobados y programados para publicar: <b>{len(programadas)}</b>"
    )

    if guiones_aprob:
        lineas.append("\n⏳ <b>Pendientes de render (GUION_APROBADO):</b>")
        for r in guiones_aprob[:5]:
            lineas.append(
                f"  · [{html.escape(str(r['plataforma']).upper())}] <code>{html.escape(str(r['aprobacion_id']))}</code> "
                f"— {html.escape(str(r['titulo'])[:55])}"
            )

    if programadas:
        lineas.append("\n📅 <b>Programados para publicar (hora España):</b>")
        for r in programadas[:8]:
            lineas.append(
                f"  · <b>{html.escape(str(r['slot_propuesto_madrid']))}</b> [{html.escape(str(r['plataforma']).upper())}] "
                f"<code>{html.escape(str(r['aprobacion_id']))}</code> — {html.escape(str(r['titulo'])[:50])}"
            )

    if rechazadas_qa:
        lineas.append(f"\n⚠️ <b>Rechazados por QA visual:</b> {len(rechazadas_qa)}")
        for r in rechazadas_qa[:2]:
            lineas.append(f"  · <code>{html.escape(str(r['aprobacion_id']))}</code> — {html.escape(str(r['titulo'])[:50])}")

    if publicadas:
        lineas.append("\n🎉 <b>Últimas publicadas:</b>")
        for r in publicadas[:3]:
            lineas.append(
                f"  · [{html.escape(str(r['plataforma']).upper())}] {html.escape(str(r['titulo'])[:55])}"
            )

    return "\n".join(lineas)[:_MAX_TELEGRAM_TEXT]


def _consultar_cola_webhook_webapp(
    base_url: str,
    secret: str,
    *,
    ack_update_id: int = 0,
) -> tuple[int, list[dict[str, object]]]:
    """Descarga o confirma la cola de actualizaciones desde Code.gs (?cron=tg_updates)."""
    if not base_url or not base_url.startswith("https://") or not url_publica_segura(base_url, verificar_dns=True):
        return 0, []
    params: dict[str, str] = {"cron": "tg_updates"}
    if secret:
        params["secret"] = secret
    if ack_update_id > 0:
        params["ack_update_id"] = str(int(ack_update_id))
    sep = "&" if "?" in base_url else "?"
    full_url = f"{base_url}{sep}{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(  # noqa: S310
        full_url,
        headers={"User-Agent": DEFAULT_HTTP_USER_AGENT, "Accept": "application/json"},
        method="GET",
    )
    try:
        with abrir_url_segura(
            req,
            timeout_s=15.0,
            verificar_dns=True,
            permitir_redirects=True,
        ) as resp:
            status = int(getattr(resp, "status", 200))
            raw = resp.read(_MAX_TG_RESPONSE_BYTES).decode("utf-8", errors="replace")
            try:
                dec: object = json.loads(raw) if raw.strip() else {}
            except json.JSONDecodeError:
                dec = {}
            if isinstance(dec, dict) and bool(dec.get("ok")):
                raw_upds = dec.get("updates")
                if isinstance(raw_upds, list):
                    return status, [u for u in raw_upds if isinstance(u, dict)]
            return status, []
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        print(f"   [TG WebApp Queue] Error {redactar_secretos(str(exc))[:120]}")
        return 0, []


def _consultar_cola_webhook_worker(
    worker_url: str,
    secret: str,
) -> tuple[int, list[dict[str, object]]]:
    """Descarga actualizaciones desde Cloudflare Worker si estuviera configurado."""
    if not worker_url or not worker_url.startswith("https://") or not url_publica_segura(worker_url, verificar_dns=True):
        return 0, []
    full_url = f"{worker_url.rstrip('/')}/updates"
    req = urllib.request.Request(  # noqa: S310
        full_url,
        headers={
            "User-Agent": DEFAULT_HTTP_USER_AGENT,
            "Accept": "application/json",
            "Authorization": f"Bearer {secret.strip()}",
        },
        method="GET",
    )
    try:
        with abrir_url_segura(
            req,
            timeout_s=12.0,
            verificar_dns=True,
            permitir_redirects=False,
        ) as resp:
            status = int(getattr(resp, "status", 200))
            raw = resp.read(_MAX_TG_RESPONSE_BYTES).decode("utf-8", errors="replace")
            try:
                dec: object = json.loads(raw) if raw.strip() else {}
            except json.JSONDecodeError:
                dec = {}
            if isinstance(dec, dict):
                raw_upds = dec.get("updates") or dec.get("result")
                if isinstance(raw_upds, list):
                    return status, [u for u in raw_upds if isinstance(u, dict)]
            return status, []
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError):
        return 0, []


class TelegramAprobacionHub:
    """Gestor de tarjetas, vídeos y aprobaciones vía Telegram Bot API nativa."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        bot_token: str,
        chat_id: str,
        transport: TelegramTransportProtocol | None = None,
        *,
        admin_user_id: str = "",
    ) -> None:
        self._conn = conn
        self._token = bot_token.strip()
        self._chat_id = str(chat_id).strip()
        self._admin_user_id = (
            admin_user_id.strip() or os.environ.get("TELEGRAM_ADMIN_USER_ID", "").strip()
        )
        self._transport: TelegramTransportProtocol = transport or UrllibTelegramTransport()

    def _call(self, method: str, payload: dict[str, object]) -> tuple[int, dict[str, object]]:
        url = f"{TELEGRAM_API_BASE}/bot{self._token}/{method}"
        return self._transport.post_json(url, payload)

    def _remitente_autorizado(self, chat_id: str, from_user_obj: object) -> tuple[bool, str]:
        if chat_id != self._chat_id:
            return False, ""
        from_id = ""
        if isinstance(from_user_obj, dict):
            raw_uid = from_user_obj.get("id")
            if raw_uid is not None:
                from_id = str(raw_uid).strip()
        if self._admin_user_id:
            if not from_id or from_id != self._admin_user_id:
                return False, from_id
            return True, from_id
        if self._chat_id.isdigit() and from_id and from_id != self._chat_id:
            return False, from_id
        return True, from_id

    def _enviar_aviso_html(self, html_txt: str, *, con_boton_cola: bool = True) -> None:
        payload: dict[str, object] = {
            "chat_id": self._chat_id,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "text": html_txt[:_MAX_TELEGRAM_TEXT],
        }
        if con_boton_cola:
            payload["reply_markup"] = {
                "inline_keyboard": [
                    [
                        {"text": "📋 Ver cola", "callback_data": "VER_COLA"},
                        {"text": "❓ Ayuda botones", "callback_data": "VER_AYUDA"},
                    ]
                ]
            }
        st, body = self._call("sendMessage", payload)
        if st != 200 or not bool(body.get("ok")):
            print(f"   [TG sendMessage HTTP {st}] {_sanear_tg_log(str(body))[:140]}")

    def _enviar_teclado_fijo_inferior(self) -> bool:
        st, body = self._call(
            "sendMessage",
            {
                "chat_id": self._chat_id,
                "parse_mode": "HTML",
                "text": (
                    "🎛️ <b>Panel rápido activado abajo</b>\n"
                    "Usa los botones fijos <b>📋 Ver cola</b> o <b>❓ Ayuda botones</b> cuando quieras."
                ),
                "reply_markup": {
                    "keyboard": [
                        [{"text": "📋 Ver cola"}, {"text": "❓ Ayuda botones"}],
                    ],
                    "resize_keyboard": True,
                    "is_persistent": True,
                },
            },
        )
        return st == 200 and bool(body.get("ok"))

    def asegurar_menu_rapido(self) -> None:
        """Registra una sola vez el botón `≡ Menú` y la barra fija inferior de Telegram."""
        if not self._token or not self._chat_id:
            return
        if _leer_estado_tg(self._conn, _MENU_CMDS_KV_KEY, "") != _MENU_CMDS_VER:
            st, _ = self._call(
                "setMyCommands",
                {
                    "commands": [
                        {"command": "cola", "description": "Ver guiones, renders y vídeos programados"},
                        {"command": "ayuda", "description": "Qué hace cada botón (Fase 1 y Fase 2)"},
                        {"command": "menu", "description": "Mostrar barra fija con botones abajo"},
                    ]
                },
            )
            if st == 200:
                _guardar_estado_tg(self._conn, _MENU_CMDS_KV_KEY, _MENU_CMDS_VER)

        if _leer_estado_tg(self._conn, _MENU_KB_KV_KEY, "") != _MENU_KB_VER:
            if self._enviar_teclado_fijo_inferior():
                _guardar_estado_tg(self._conn, _MENU_KB_KV_KEY, _MENU_KB_VER)

    def enviar_video_revision(
        self,
        *,
        aprobacion_id: str,
        ruta_mp4: Path,
        caption_html: str,
        preview_url: str = "",
    ) -> bool:
        if not self._token or not self._chat_id or not ruta_mp4.is_file():
            return False
        teclado = _construir_teclado_revision(aprobacion_id, preview_url, es_guion=False)
        url = f"{TELEGRAM_API_BASE}/bot{self._token}/sendVideo"
        status, body = _post_multipart_telegram(
            url,
            fields={
                "chat_id": self._chat_id,
                "caption": caption_html[:_MAX_TELEGRAM_CAPTION],
                "parse_mode": "HTML",
                "supports_streaming": "true",
                "reply_markup": json.dumps(teclado, ensure_ascii=False),
            },
            file_field="video",
            file_path=ruta_mp4,
            mime_type="video/mp4",
        )
        if status == 200 and bool(body.get("ok")):
            res = body.get("result")
            msg_id = int(res.get("message_id") or 0) if isinstance(res, dict) else 0
            self._conn.execute(
                """
                UPDATE telegram_aprobaciones
                SET estado = 'PENDIENTE_VIDEO', telegram_message_id = ?,
                    approved_sha256 = '', approved_at = '', nonce = '', actualizado_en = ?
                WHERE aprobacion_id = ?
                """,
                (msg_id, utc_now_iso(), aprobacion_id),
            )
            self._conn.commit()
            return True
        print(f"   [TG sendVideo HTTP {status}] {_sanear_tg_log(str(body))[:160]}")
        return False

    def enviar_pendientes_revision(self, max_envios: int = 5) -> list[str]:
        if not self._token or not self._chat_id:
            return []
        rows = self._conn.execute(
            """
            SELECT * FROM telegram_aprobaciones
            WHERE estado IN ('PENDIENTE_ENVIO', 'PENDIENTE_GUION_ENVIO')
            ORDER BY slot_propuesto_utc ASC, aprobacion_id ASC
            LIMIT ?
            """,
            (max(1, min(max_envios, 20)),),
        ).fetchall()

        enviados: list[str] = []
        ahora = utc_now_iso()
        for row in rows:
            aid = str(row["aprobacion_id"])
            estado_actual = str(row["estado"])
            es_guion = estado_actual == "PENDIENTE_GUION_ENVIO"
            texto = _formatear_tarjeta_html(row)
            teclado = _construir_teclado_revision(
                aid, str(row["preview_url"] or ""), es_guion=es_guion
            )
            status, body = self._call(
                "sendMessage",
                {
                    "chat_id": self._chat_id,
                    "text": texto,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": False,
                    "reply_markup": teclado,
                },
            )
            if status == 200 and bool(body.get("ok")):
                res = body.get("result")
                msg_id = int(res.get("message_id") or 0) if isinstance(res, dict) else 0
                nuevo_estado = "PENDIENTE_GUION" if es_guion else "PENDIENTE_REVISION"
                self._conn.execute(
                    """
                    UPDATE telegram_aprobaciones
                    SET estado = ?, telegram_message_id = ?, actualizado_en = ?
                    WHERE aprobacion_id = ?
                    """,
                    (nuevo_estado, msg_id, ahora, aid),
                )
                enviados.append(aid)
        self._conn.commit()
        return enviados

    def sincronizar_respuestas_telegram(self) -> dict[str, int]:
        resumen: dict[str, int] = {
            "aprobadas": 0,
            "aprobadas_inmediatas": 0,
            "guiones_aprobados": 0,
            "rechazadas": 0,
            "solicitadas_mod": 0,
            "modificadas": 0,
            "consultas_cola": 0,
        }
        if not self._token or not self._chat_id:
            return resumen

        offset_raw = _leer_estado_tg(self._conn, _OFFSET_KV_KEY, "0")
        offset = int(offset_raw) if offset_raw.isdigit() else 0
        status, body = self._call(
            "getUpdates",
            {
                "offset": offset,
                "limit": 50,
                "timeout": 0,
                "allowed_updates": ["callback_query", "message"],
            },
        )

        updates: list[dict[str, object]] = []
        origen_canal = "getUpdates"
        usar_ack_webapp = False
        webapp_url = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
        webapp_sec = os.environ.get("WEBAPP_SECRET", "").strip()
        worker_url = os.environ.get("TG_WORKER_URL", "").strip()
        worker_sec = os.environ.get("TG_WEBHOOK_SECRET", "").strip()

        if status == 200 and bool(body.get("ok")):
            raw_upds = body.get("result")
            if isinstance(raw_upds, list):
                updates = [u for u in raw_upds if isinstance(u, dict)]
        elif status == 409 or int(str(body.get("error_code") or 0)) == 409:
            # Webhook activo en Telegram: consultar la cola de Code.gs o Cloudflare Worker
            if webapp_url:
                st_w, upds_w = _consultar_cola_webhook_webapp(webapp_url, webapp_sec, ack_update_id=0)
                if st_w == 200 and upds_w:
                    updates = upds_w
                    origen_canal = "Code.gs Webhook"
                    usar_ack_webapp = True
            elif worker_url and worker_sec:
                st_k, upds_k = _consultar_cola_webhook_worker(worker_url, worker_sec)
                if st_k == 200 and upds_k:
                    updates = upds_k
                    origen_canal = "TG Worker"
            if not updates:
                print("   [TG Sync] Webhook activo en Telegram pero sin eventos pendientes en la cola WebApp/Worker.")
                return resumen
        else:
            print(f"   [TG getUpdates HTTP {status}] {_sanear_tg_log(str(body.get('description') or ''))[:120]}")
            return resumen

        if not updates:
            return resumen

        print(f"   [TG Sync] Procesando {len(updates)} actualización(es) vía {origen_canal}...")
        max_uid = offset - 1
        for upd in updates:
            raw_uid = upd.get("update_id")
            if isinstance(raw_uid, int):
                max_uid = max(max_uid, raw_uid)
            self._despachar_update({str(k): v for k, v in upd.items()}, resumen)

        if max_uid >= offset:
            _guardar_estado_tg(self._conn, _OFFSET_KV_KEY, str(max_uid + 1))
            if usar_ack_webapp and webapp_url:
                _consultar_cola_webhook_webapp(webapp_url, webapp_sec, ack_update_id=max_uid)

        if (
            (resumen["guiones_aprobados"] > 0 or resumen["aprobadas_inmediatas"] > 0)
            and not _ya_en_ciclo_render_o_publicacion()
            and not _dispatch_diferido_activo()
        ):
            ok_d, det_d, run_url = _disparar_workflow_ecosistema("solo_telegram_y_publicar")
            enlace = f'\n🔗 <a href="{html.escape(run_url, quote=True)}">Abrir ejecución en GitHub Actions ↗</a>' if run_url else ""
            if ok_d:
                self._enviar_aviso_html(
                    f"⚙️ <b>GitHub Actions lanzado</b> (<code>{html.escape(det_d)}</code>)\n"
                    "Procesando guiones aprobados / publicaciones inmediatas…"
                    f"{enlace}",
                    con_boton_cola=True,
                )
            else:
                self._enviar_aviso_html(
                    f"⚠️ <b>No se pudo lanzar GitHub Actions automáticamente</b> (<code>{html.escape(det_d)}</code>)\n"
                    "Tus aprobaciones SÍ están guardadas en <code>ecosistema.db</code>, pero requieren "
                    "<code>GH_PAT</code> con permiso de workflows o ejecutar manualmente "
                    "<code>ecosistema_diario.yml</code> (modo <code>solo_telegram_y_publicar</code>).",
                    con_boton_cola=True,
                )
        return resumen

    def _despachar_update(self, upd: dict[str, object], resumen: dict[str, int]) -> None:
        cb = upd.get("callback_query")
        if isinstance(cb, dict):
            self._procesar_callback({str(k): v for k, v in cb.items()}, resumen)
            return
        msg = upd.get("message")
        if isinstance(msg, dict):
            self._procesar_mensaje_edicion({str(k): v for k, v in msg.items()}, resumen)

    def _editar_mensaje_o_caption(self, msg_id: int, es_media: bool, html_txt: str) -> None:
        if msg_id <= 0:
            return
        if es_media:
            st, body = self._call(
                "editMessageCaption",
                {
                    "chat_id": self._chat_id,
                    "message_id": msg_id,
                    "parse_mode": "HTML",
                    "caption": html_txt[:_MAX_TELEGRAM_CAPTION],
                },
            )
        else:
            st, body = self._call(
                "editMessageText",
                {
                    "chat_id": self._chat_id,
                    "message_id": msg_id,
                    "parse_mode": "HTML",
                    "text": html_txt[:_MAX_TELEGRAM_TEXT],
                },
            )
        if st != 200 or not bool(body.get("ok")):
            print(f"   [TG editMessage HTTP {st}] {_sanear_tg_log(str(body))[:140]}")

    def _procesar_callback(self, cb: dict[str, object], resumen: dict[str, int]) -> None:
        cb_id = str(cb.get("id") or "")
        data = str(cb.get("data") or "").strip()
        msg_obj = cb.get("message")
        chat_id = ""
        msg_id = 0
        es_media = False
        if isinstance(msg_obj, dict):
            chat_obj = msg_obj.get("chat")
            if isinstance(chat_obj, dict):
                chat_id = str(chat_obj.get("id") or "")
            raw_mid = msg_obj.get("message_id")
            if isinstance(raw_mid, int):
                msg_id = raw_mid
            es_media = any(k in msg_obj for k in ("video", "photo", "document"))

        autorizado, from_id = self._remitente_autorizado(chat_id, cb.get("from"))
        if not autorizado:
            if cb_id:
                self._call("answerCallbackQuery", {"callback_query_id": cb_id, "text": "No autorizado."})
            return

        if data == "VER_COLA":
            resumen["consultas_cola"] += 1
            if cb_id:
                self._call("answerCallbackQuery", {"callback_query_id": cb_id, "text": "Actualizando cola…"})
            self._enviar_aviso_html(construir_resumen_cola_html(self._conn), con_boton_cola=True)
            return
        if data == "VER_AYUDA":
            resumen["consultas_cola"] += 1
            if cb_id:
                self._call("answerCallbackQuery", {"callback_query_id": cb_id, "text": "Mostrando guía…"})
            self._enviar_aviso_html(construir_ayuda_botones_html(), con_boton_cola=True)
            return

        m_cb = _REGEX_CALLBACK.match(data)
        if m_cb is None:
            if cb_id:
                self._call("answerCallbackQuery", {"callback_query_id": cb_id, "text": "Acción inválida."})
            return
        accion, aid = m_cb.group(1), m_cb.group(2)

        row = self._conn.execute(
            "SELECT * FROM telegram_aprobaciones WHERE aprobacion_id = ?",
            (aid,),
        ).fetchone()
        if row is None:
            print(f"   [TG Callback] aprobacion_id '{aid}' no encontrada en ecosistema.db.")
            if cb_id:
                self._call("answerCallbackQuery", {"callback_query_id": cb_id, "text": "Propuesta no encontrada."})
            self._enviar_aviso_html(
                f"⚠️ <b>No encontrada</b> <code>{html.escape(aid)}</code> en <code>ecosistema.db</code>."
            )
            return

        if str(row["estado"]) == "PUBLICADA":
            if cb_id:
                self._call("answerCallbackQuery", {"callback_query_id": cb_id, "text": "Ya fue publicada; no se modifica."})
            return

        payload = _leer_payload_dict(row["payload_json"])
        es_fase_guion = str(payload.get("fase") or "").upper() == "GUION"
        preview_r = str(row["preview_url"] or "")
        derechos_r = str(row["derechos_uso"] or "")
        titulo_r = str(row["titulo"] or "")
        plat_r = str(row["plataforma"] or "")
        ahora_dt = datetime.now(timezone.utc).replace(microsecond=0)
        ahora = ahora_dt.isoformat()

        if accion in ("APROBAR", "APROBAR_YA"):
            if es_fase_guion:
                self._conn.execute(
                    """
                    UPDATE telegram_aprobaciones
                    SET estado = 'GUION_APROBADO', approved_by_user_id = ?, approved_at = ?, actualizado_en = ?
                    WHERE aprobacion_id = ?
                    """,
                    (from_id, ahora, ahora, aid),
                )
                self._conn.commit()
                resumen["guiones_aprobados"] += 1

                if _ya_en_ciclo_render_o_publicacion():
                    txt_popup = "🎬 Guion aprobado. Renderizando en este ciclo."
                    txt_cuerpo = "<i>Renderizando vídeo MP4 en este mismo ciclo de GitHub Actions…</i>"
                elif _dispatch_diferido_activo():
                    txt_popup = "🎬 Guion aprobado. Guardando DB y lanzando render…"
                    txt_cuerpo = "<i>Guardado como GUION_APROBADO. El workflow lanzará el render al cerrar este paso.</i>"
                else:
                    txt_popup = "🎬 Guion aprobado. Lanzando render MP4…"
                    txt_cuerpo = "<i>Guardado como GUION_APROBADO. En cuanto termine el render + QA visual recibirás el MP4 aquí (Fase 2).</i>"

                if cb_id:
                    self._call("answerCallbackQuery", {"callback_query_id": cb_id, "text": txt_popup})
                card_txt = (
                    f"🎬 <b>GUION APROBADO</b> · <code>{html.escape(aid)}</code>\n"
                    f"<b>Título:</b> {html.escape(titulo_r)}\n"
                    f"{txt_cuerpo}"
                )
                self._editar_mensaje_o_caption(msg_id, es_media, card_txt)
                self._enviar_aviso_html(
                    f"✅ <b>Fase 1 confirmada</b> · <code>{html.escape(aid)}</code> [{html.escape(plat_r.upper())}]\n"
                    f"<b>Estado en DB:</b> <code>GUION_APROBADO</code>\n"
                    f"<b>Título:</b> {html.escape(titulo_r[:120])}\n"
                    "Siguiente paso: renderizado MP4 + QA visual → recibirás el vídeo aquí para elegir hora o publicar hoy."
                )
            else:
                if _es_video_pieza(payload, preview_r) and _derechos_bloquean_publicacion_video(derechos_r):
                    if cb_id:
                        self._call(
                            "answerCallbackQuery",
                            {
                                "callback_query_id": cb_id,
                                "text": f"Bloqueado por derechos: {derechos_r[:40]}",
                            },
                        )
                    self._enviar_aviso_html(
                        f"⛔ <b>Bloqueado por derechos</b> <code>{html.escape(aid)}</code>\n"
                        f"Derechos actuales: <code>{html.escape(derechos_r)}</code> (solo archivo privado)."
                    )
                    print(f"   [SEGURIDAD TG] Aprobación bloqueada en {aid}: derechos={derechos_r}")
                    return

                # FASE 2: VÍDEO / PIEZA APROBADA
                publicar_inmediato = accion == "APROBAR_YA"
                if publicar_inmediato:
                    dt_slot_final = ahora_dt
                    slot_final_utc = dt_slot_final.isoformat()
                    slot_final_madrid = dt_slot_final.astimezone(TZ_MADRID).strftime("%Y-%m-%d %H:%M")
                else:
                    slot_prev_raw = str(row["slot_propuesto_utc"] or "")
                    dt_prev = _parsear_iso_utc(slot_prev_raw)
                    dt_slot_final = dt_prev if dt_prev is not None else ahora_dt
                    slot_final_utc = dt_prev.replace(microsecond=0).isoformat() if dt_prev is not None else slot_prev_raw
                    slot_final_madrid = str(row["slot_propuesto_madrid"] or dt_slot_final.astimezone(TZ_MADRID).strftime("%Y-%m-%d %H:%M"))

                payload["slot_propuesto_utc"] = slot_final_utc
                payload["slot_propuesto_madrid"] = slot_final_madrid
                payload_json_str = json.dumps(payload, ensure_ascii=False)

                firma_sha = calcular_hash_aprobacion(
                    plataforma=plat_r,
                    slot_propuesto_utc=slot_final_utc,
                    titulo=titulo_r,
                    preview_url=preview_r,
                    derechos_uso=derechos_r,
                    copy_principal=extraer_copy_canonico(payload),
                )
                nonce = secrets.token_hex(16)
                self._conn.execute(
                    """
                    UPDATE telegram_aprobaciones
                    SET estado = 'APROBADA', slot_propuesto_utc = ?, slot_propuesto_madrid = ?,
                        approved_sha256 = ?, approved_by_user_id = ?,
                        approved_at = ?, nonce = ?, payload_json = ?, actualizado_en = ?
                    WHERE aprobacion_id = ?
                    """,
                    (
                        slot_final_utc,
                        slot_final_madrid,
                        firma_sha,
                        from_id,
                        ahora,
                        nonce,
                        payload_json_str,
                        ahora,
                        aid,
                    ),
                )
                if plat_r.lower() == "facebook":
                    _sincronizar_fb_cola_si_existe(
                        self._conn,
                        aid,
                        slot_final_utc,
                        int(dt_slot_final.timestamp()),
                        payload_json_str,
                    )
                self._conn.commit()
                resumen["aprobadas"] += 1
                if publicar_inmediato:
                    resumen["aprobadas_inmediatas"] += 1

                if publicar_inmediato:
                    txt_popup = "🚀 Aprobada. Publicación inmediata activada."
                    txt_cuerpo = "<i>Publicación inmediata solicitada (slot ajustado a ahora mismo).</i>"
                    tit_estado = "🚀 <b>APROBADA · PUBLICANDO AHORA</b>"
                else:
                    txt_popup = f"📅 Programada para: {slot_final_madrid}"
                    txt_cuerpo = (
                        f"<i>Programada y sellada para publicar el {html.escape(slot_final_madrid)} (hora España).</i>"
                    )
                    tit_estado = "✅ <b>PROGRAMADA PARA FRANJA ÓPTIMA</b>"

                if cb_id:
                    self._call("answerCallbackQuery", {"callback_query_id": cb_id, "text": txt_popup})
                self._editar_mensaje_o_caption(
                    msg_id,
                    es_media,
                    (
                        f"{tit_estado} · <code>{html.escape(aid)}</code>\n"
                        f"<b>Plataforma:</b> {html.escape(plat_r.upper())}\n"
                        f"<b>Programado (ES):</b> {html.escape(slot_final_madrid)}\n"
                        f"<b>Sello integridad:</b> <code>{firma_sha[:12]}</code>\n"
                        f"<b>Título:</b> {html.escape(titulo_r)}\n\n"
                        f"{txt_cuerpo}"
                    ),
                )
                self._enviar_aviso_html(
                    f"{'🚀' if publicar_inmediato else '📅'} <b>Fase 2 confirmada</b> · <code>{html.escape(aid)}</code> [{html.escape(plat_r.upper())}]\n"
                    f"<b>Estado en DB:</b> <code>APROBADA</code>\n"
                    f"<b>Programado (ES):</b> {html.escape(slot_final_madrid)}\n"
                    f"<b>Título:</b> {html.escape(titulo_r[:120])}"
                )
        elif accion == "RECHAZAR":
            self._conn.execute(
                """
                UPDATE telegram_aprobaciones
                SET estado = 'RECHAZADA', approved_sha256 = '', nonce = '', actualizado_en = ?
                WHERE aprobacion_id = ?
                """,
                (ahora, aid),
            )
            self._conn.commit()
            resumen["rechazadas"] += 1
            if cb_id:
                self._call("answerCallbackQuery", {"callback_query_id": cb_id, "text": "❌ Rechazada."})
            self._editar_mensaje_o_caption(
                msg_id,
                es_media,
                (
                    f"❌ <b>RECHAZADA</b> · <code>{html.escape(aid)}</code>\n"
                    f"<b>Título:</b> {html.escape(titulo_r)}"
                ),
            )
            self._enviar_aviso_html(
                f"❌ <b>Pieza rechazada</b> · <code>{html.escape(aid)}</code> — {html.escape(titulo_r[:100])}"
            )
        elif accion == "MODIFICAR":
            self._conn.execute(
                """
                UPDATE telegram_aprobaciones
                SET estado = 'ESPERANDO_EDICION', approved_sha256 = '', nonce = '', actualizado_en = ?
                WHERE aprobacion_id = ?
                """,
                (ahora, aid),
            )
            self._conn.commit()
            _guardar_estado_tg(self._conn, _PENDING_EDIT_KV_KEY, aid)
            resumen["solicitadas_mod"] += 1
            if cb_id:
                self._call("answerCallbackQuery", {"callback_query_id": cb_id, "text": "Envía tu modificación."})
            self._call(
                "sendMessage",
                {
                    "chat_id": self._chat_id,
                    "parse_mode": "HTML",
                    "text": (
                        f"✏️ <b>Modificar</b> <code>{html.escape(aid)}</code> ({html.escape(titulo_r)})\n\n"
                        "Responde con cualquiera de estas líneas:\n"
                        "<code>HORA: 2026-12-28 20:15</code>\n"
                        "<code>TITULO: Nuevo título</code>\n"
                        "<code>HOOK: Nuevo gancho</code>\n"
                        "<code>GUION: Nueva locución completa</code>\n"
                        "<code>ESTILO: FB_CRONICA_RECORTE | FB_ARCHIVO_VIVO | FB_MISTERIO_DEBATE</code>\n"
                        "<code>COPY: Nuevo texto del post</code>\n"
                        "<code>NOTAS: Indicaciones para el agente</code>"
                    ),
                    "reply_markup": {"force_reply": True, "selective": True},
                },
            )

    def _procesar_mensaje_edicion(self, msg: dict[str, object], resumen: dict[str, int]) -> None:
        chat_obj = msg.get("chat")
        chat_id = str(chat_obj.get("id") or "") if isinstance(chat_obj, dict) else ""
        autorizado, _ = self._remitente_autorizado(chat_id, msg.get("from"))
        if not autorizado:
            return
        texto = str(msg.get("text") or "").strip()
        if not texto:
            return

        txt_low = texto.lower()
        cmd_norm = txt_low.split()[0].split("@", 1)[0]
        if cmd_norm in ("/cola", "/estado") or txt_low in ("📋 ver cola", "ver cola", "cola", "estado"):
            resumen["consultas_cola"] += 1
            self._enviar_aviso_html(construir_resumen_cola_html(self._conn), con_boton_cola=True)
            return
        if cmd_norm in ("/ayuda", "/help") or txt_low in ("❓ ayuda botones", "ayuda botones", "ayuda"):
            resumen["consultas_cola"] += 1
            self._enviar_aviso_html(construir_ayuda_botones_html(), con_boton_cola=True)
            return
        if cmd_norm in ("/menu", "/start") or txt_low == "menu":
            self._enviar_teclado_fijo_inferior()
            return

        aid = ""
        m_id = re.search(r"\b([a-z0-9]{2,6}_[a-f0-9]{12})\b", texto)
        if m_id is not None:
            aid = m_id.group(1)
        if not aid:
            reply_obj = msg.get("reply_to_message")
            if isinstance(reply_obj, dict):
                m_rep = re.search(r"\b([a-z0-9]{2,6}_[a-f0-9]{12})\b", str(reply_obj.get("text") or ""))
                if m_rep is not None:
                    aid = m_rep.group(1)
        if not aid:
            aid = _leer_estado_tg(self._conn, _PENDING_EDIT_KV_KEY, "")
        if not aid:
            return

        row = self._conn.execute(
            "SELECT * FROM telegram_aprobaciones WHERE aprobacion_id = ?",
            (aid,),
        ).fetchone()
        if row is None or str(row["estado"]) == "PUBLICADA":
            return

        payload_act = _leer_payload_dict(row["payload_json"])
        es_fase_guion = str(payload_act.get("fase") or "").upper() == "GUION"
        es_video_renderizado = str(row["estado"]) == "PENDIENTE_VIDEO" or bool(payload_act.get("ruta_video_render"))
        permitir_guion = es_fase_guion or not es_video_renderizado

        nuevo_payload, nuevo_utc, nuevo_es, notas, advertencias = _parsear_directivas_edicion(
            texto,
            payload_act,
            permitir_guion_y_estilo=permitir_guion,
        )
        nuevo_tit = str(nuevo_payload.get("titulo") or row["titulo"])
        slot_utc = nuevo_utc or str(row["slot_propuesto_utc"])
        slot_es = nuevo_es or str(row["slot_propuesto_madrid"])

        if es_fase_guion:
            estado_nuevo = "PENDIENTE_GUION"
        else:
            estado_nuevo = "MODIFICADA_REAUDITAR" if "instruccion_editor" in nuevo_payload else "MODIFICADA_LISTA"

        self._conn.execute(
            """
            UPDATE telegram_aprobaciones
            SET titulo = ?, slot_propuesto_utc = ?, slot_propuesto_madrid = ?,
                estado = ?, notas_editor = ?, payload_json = ?,
                approved_sha256 = '', approved_at = '', nonce = '', actualizado_en = ?
            WHERE aprobacion_id = ?
            """,
            (
                nuevo_tit[:220],
                slot_utc,
                slot_es,
                estado_nuevo,
                notas[:500],
                json.dumps(nuevo_payload, ensure_ascii=False),
                utc_now_iso(),
                aid,
            ),
        )
        self._conn.commit()
        _guardar_estado_tg(self._conn, _PENDING_EDIT_KV_KEY, "")
        resumen["modificadas"] += 1

        aviso_adv = ""
        if advertencias:
            aviso_adv = "\n⚠️ " + "\n⚠️ ".join(html.escape(a) for a in advertencias)

        if es_fase_guion:
            teclado_ed = [
                [
                    {"text": "✅ Aceptar guion", "callback_data": f"APROBAR:{aid}"},
                    {"text": "❌ Rechazar", "callback_data": f"RECHAZAR:{aid}"},
                ]
            ]
        else:
            teclado_ed = [
                [
                    {"text": "⚡ Adelantar y publicar hoy", "callback_data": f"APROBAR_YA:{aid}"},
                    {"text": "📅 Mantener horario", "callback_data": f"APROBAR:{aid}"},
                ],
                [
                    {"text": "❌ Rechazar", "callback_data": f"RECHAZAR:{aid}"},
                ],
            ]

        self._call(
            "sendMessage",
            {
                "chat_id": self._chat_id,
                "parse_mode": "HTML",
                "text": (
                    f"🛠️ <b>Actualizada</b> <code>{html.escape(aid)}</code> → estado <b>{estado_nuevo}</b>\n"
                    f"<b>Franja (ES):</b> {html.escape(slot_es)}\n"
                    f"<b>Título:</b> {html.escape(nuevo_tit)}"
                    f"{aviso_adv}"
                ),
                "reply_markup": {"inline_keyboard": teclado_ed},
            },
        )


def listar_aprobadas_en_ventana(
    conn: sqlite3.Connection,
    plataforma: str,
    *,
    ahora_utc: datetime | None = None,
    tolerancia_min: int = 15,
    exigir_hash: bool = False,
) -> list[dict[str, object]]:
    """Devuelve SOLO piezas aprobadas en ventana y con integridad SHA-256 verificada."""
    ref = (ahora_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    limite_dt = ref + timedelta(minutes=max(0, tolerancia_min))
    rows = conn.execute(
        """
        SELECT * FROM telegram_aprobaciones
        WHERE plataforma = ?
          AND estado IN ('APROBADA', 'MODIFICADA_LISTA')
        """,
        (plataforma,),
    ).fetchall()

    en_ventana: list[tuple[datetime, str, sqlite3.Row]] = []
    for r in rows:
        aid = str(r["aprobacion_id"])
        dt_slot = _parsear_iso_utc(str(r["slot_propuesto_utc"] or ""))
        if dt_slot is None:
            print(f"   [SEGURIDAD TG] Slot UTC inválido en {aid}; omitida fail-closed.")
            continue
        if dt_slot <= limite_dt:
            en_ventana.append((dt_slot, aid, r))

    en_ventana.sort(key=lambda t: (t[0], t[1]))

    salida: list[dict[str, object]] = []
    for _, aid, r in en_ventana:
        payload = _leer_payload_dict(r["payload_json"])
        estado = str(r["estado"])
        hash_guardado = str(r["approved_sha256"] or "").strip()

        if hash_guardado:
            hash_actual = _calcular_hash_fila(r, payload)
            if not secrets.compare_digest(hash_guardado, hash_actual):
                print(
                    f"   [SEGURIDAD TG] Integrity mismatch en {aid}: "
                    "la pieza fue modificada tras tu aprobación; bloqueada."
                )
                conn.execute(
                    "UPDATE telegram_aprobaciones SET estado = 'INTEGRIDAD_FALLIDA', actualizado_en = ? WHERE aprobacion_id = ?",
                    (utc_now_iso(), aid),
                )
                conn.commit()
                continue
        elif estado == "APROBADA" and exigir_hash:
            print(f"   [SEGURIDAD TG] Pieza {aid} sin sello approved_sha256; bloqueada por política estricta.")
            continue

        item: dict[str, object] = {k: r[k] for k in r.keys()}
        item["payload"] = payload
        salida.append(item)
    return salida


def marcar_publicada(conn: sqlite3.Connection, aprobacion_id: str, url_publicada: str = "") -> None:
    """Marca una aprobación como PUBLICADA evitando dobles publicaciones."""
    row = conn.execute(
        "SELECT estado, payload_json FROM telegram_aprobaciones WHERE aprobacion_id = ?",
        (aprobacion_id,),
    ).fetchone()
    if row is None or str(row["estado"]) == "PUBLICADA":
        return
    payload = _leer_payload_dict(row["payload_json"])
    if url_publicada and url_publica_segura(url_publicada, verificar_dns=False):
        payload["url_publicada"] = url_publicada
    conn.execute(
        """
        UPDATE telegram_aprobaciones
        SET estado = 'PUBLICADA', payload_json = ?, actualizado_en = ?
        WHERE aprobacion_id = ?
        """,
        (json.dumps(payload, ensure_ascii=False), utc_now_iso(), aprobacion_id),
    )
    conn.commit()


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Hub Telegram blindado: sincroniza Aceptar/Modificar/Rechazar y envía pendientes."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--salida-json", type=Path, default=Path("estado/telegram_aprobaciones.json"))
    parser.add_argument("--max-envios", type=int, default=5)
    parser.add_argument("--defer-dispatch", action="store_true")
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    if args.defer_dispatch:
        os.environ["TG_DEFER_DISPATCH"] = "1"
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise SystemExit("Faltan variables de entorno TELEGRAM_BOT_TOKEN y/o TELEGRAM_CHAT_ID.")

    conn = inicializar_db_ecosistema(Path(args.db))
    try:
        hub = TelegramAprobacionHub(conn, token, chat_id)
        hub.asegurar_menu_rapido()
        respuestas = hub.sincronizar_respuestas_telegram()
        enviadas = hub.enviar_pendientes_revision(max_envios=int(args.max_envios))
    finally:
        conn.close()

    requiere_dispatch = (
        respuestas.get("guiones_aprobados", 0) > 0
        or respuestas.get("aprobadas_inmediatas", 0) > 0
    )
    resumen: dict[str, object] = {
        "generado_en": utc_now_iso(),
        "respuestas_procesadas": respuestas,
        "nuevas_enviadas": enviadas,
        "requiere_ecosistema_dispatch": requiere_dispatch,
    }
    escribir_json_atomico(Path(args.salida_json), resumen)
    print(redactar_secretos(json.dumps(resumen, ensure_ascii=False)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
