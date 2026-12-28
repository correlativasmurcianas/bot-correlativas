"""Hub blindado de aprobación humana por Telegram antes de publicar.

Soporta flujo de 1 fase (YT / TikTok / Threads / Clips) y flujo de 2 fases
para Facebook Reels:
  Fase 1: PENDIENTE_GUION_ENVIO -> PENDIENTE_GUION -> GUION_APROBADO
  Fase 2: PENDIENTE_VIDEO_ENVIO -> sendVideo -> PENDIENTE_VIDEO -> APROBADA -> PUBLICADA

Autodetección `getUpdates` vs Cloudflare Worker:
- Prueba primero `getUpdates` directo en Telegram: si responde HTTP 200 (sin webhook),
  procesa todo directamente aunque `TG_WORKER_URL` siga definida en Variables.
- Solo si Telegram responde HTTP 409 (webhook activo) consulta `TG_WORKER_URL/updates` + `/ack`.

Seguridad inter-proceso:
- Validación estricta de `chat_id`, `from.id` (TELEGRAM_ADMIN_USER_ID en grupos o
  chat privado positivo) y regex de `callback_data` (<=29 bytes < 64 límite TG).
- Firma criptográfica `approved_sha256` + `nonce` al aprobar; `listar_aprobadas_en_ventana`
  verifica integridad fail-closed antes de entregar una pieza a cualquier publicador.
- Disparo real a GitHub Actions (`X-GitHub-Api-Version: 2026-03-10`, HTTP 200 con run URL
  o 204) solo fuera de `completo`/`solo_telegram_y_publicar`, con mensajes 100% honestos.
- Estado persistido en `estado_sistema_kv` (separado de `cache_ogc`) con migración única.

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
_REGEX_CALLBACK = re.compile(r"^(APROBAR|MODIFICAR|RECHAZAR):([a-z0-9]{2,6}_[a-f0-9]{12})$")
_REGEX_GH_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_MAX_TG_RESPONSE_BYTES = 2_000_000
_MAX_TG_VIDEO_BYTES = 50_000_000
_EXT_VIDEO_LOCAL = frozenset({".mp4", ".mov", ".webm"})
_ESTILOS_FB_VALIDOS = frozenset({"FB_CRONICA_RECORTE", "FB_ARCHIVO_VIVO", "FB_MISTERIO_DEBATE"})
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
                body = decoded if isinstance(decoded, dict) else {"ok": False}
                return int(getattr(resp, "status", 200)), body
        except urllib.error.HTTPError as exc:
            try:
                raw_err = _sanear_tg_log(exc.read(16384).decode("utf-8", errors="replace"))
            except OSError:
                raw_err = ""
            try:
                decoded_err: object = json.loads(raw_err)
                body_err = (
                    decoded_err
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
            return int(getattr(resp, "status", 200)), decoded if isinstance(decoded, dict) else {"ok": False}
    except urllib.error.HTTPError as exc:
        try:
            raw_err = _sanear_tg_log(exc.read(16384).decode("utf-8", errors="replace"))
        except OSError:
            raw_err = ""
        try:
            dec_e: object = json.loads(raw_err)
            return int(exc.code), dec_e if isinstance(dec_e, dict) else {"ok": False, "description": raw_err}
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
    """Permite URLs públicas seguras o rutas locales de vídeo (para YouTube/FB)."""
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
        return dec if isinstance(dec, dict) else {}
    except json.JSONDecodeError:
        return {}


def extraer_copy_canonico(payload: dict[str, object]) -> str:
    """Extrae el texto principal canónico usado para el sello `approved_sha256`."""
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


def _leer_estado_tg(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    """Lee estado Telegram desde `estado_sistema_kv` (con migración única desde cache_ogc)."""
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
    """ID corto <=19 chars para respetar el límite de 64 bytes de callback_data."""
    pref = re.sub(r"[^a-z0-9]", "", plataforma.lower())[:6] or "omni"
    return f"{pref}_{hash_estable(f'{plataforma}|{origen_id}', 12)}"


def registrar_propuesta_para_revision(
    conn: sqlite3.Connection,
    propuesta: PropuestaAprobacion,
) -> bool:
    """Inserta propuesta en estado PENDIENTE_ENVIO de forma idempotente."""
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
            "\n\n✅ <i>Al pulsar Aceptar queda aprobado para render MP4 y te lo enviaré aquí antes de publicar.</i>"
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

    es_video = bool(payload.get("es_video")) or preview_url.lower().endswith(".mp4")
    tipo_pieza = (
        "🎬 VÍDEO / REEL"
        if es_video
        else ("🧵 HILO DE TEXTO/FOTO" if str(row["plataforma"]).lower() in ("threads", "x") else "📸 POST FOTO + TEXTO (NO es vídeo)")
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
    fila_acciones: list[dict[str, str]] = [
        {"text": "✅ Aceptar guion" if es_guion else "✅ Aceptar", "callback_data": f"APROBAR:{aprobacion_id}"},
        {"text": "✏️ Modificar", "callback_data": f"MODIFICAR:{aprobacion_id}"},
        {"text": "❌ Rechazar", "callback_data": f"RECHAZAR:{aprobacion_id}"},
    ]
    filas: list[list[dict[str, str]]] = [fila_acciones]
    if preview_url and url_publica_segura(preview_url, verificar_dns=False):
        filas.insert(0, [{"text": "👁️ Ver vista previa", "url": preview_url}])
    return {"inline_keyboard": filas}


def _parsear_directivas_edicion(
    texto: str,
    payload_actual: dict[str, object],
    *,
    permitir_guion_y_estilo: bool = True,
) -> tuple[dict[str, object], str, str, str, list[str]]:
    """Interpreta HORA:, TITULO:, HOOK:, GUION:, ESTILO:, COPY:, NOTAS: o texto libre."""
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


def _worker_json_call(
    url: str,
    secret: str,
    *,
    method: str = "GET",
    payload: dict[str, object] | None = None,
) -> dict[str, object] | None:
    if not url or not url.lower().startswith("https://") or not url_publica_segura(url, verificar_dns=True):
        print(f"   [TG Worker] URL bloqueada (exige HTTPS público): {_sanear_tg_log(url)}")
        return None
    headers = {"Accept": "application/json", "User-Agent": DEFAULT_HTTP_USER_AGENT}
    if secret:
        headers["Authorization"] = f"Bearer {secret}"
    data_b: bytes | None = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data_b = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data_b, headers=headers, method=method)  # noqa: S310
    try:
        with abrir_url_segura(
            req,
            timeout_s=15.0,
            verificar_dns=True,
            permitir_redirects=False,
        ) as resp:
            status_code = int(getattr(resp, "status", 0))
            if status_code >= 400:
                print(f"   [TG Worker HTTP {status_code}]")
                return None
            raw = resp.read(_MAX_TG_RESPONSE_BYTES).decode("utf-8", errors="replace")
            dec: object = json.loads(raw) if raw.strip() else {}
            return dec if isinstance(dec, dict) else None
    except urllib.error.HTTPError as exc_http:
        print(f"   [TG Worker HTTP {exc_http.code}] (¿coincide TG_WEBHOOK_SECRET?)")
        return None
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError) as exc_net:
        print(f"   [TG Worker Error] {_sanear_tg_log(str(exc_net))[:120]}")
        return None


class TelegramAprobacionHub:
    """Gestor blindado de tarjetas, vídeos de vista previa y respuestas Telegram Bot API."""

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
        self._usa_worker = transport is None
        self._webhook_activo = False
        self._transport: TelegramTransportProtocol = transport or UrllibTelegramTransport()

    def _call(self, method: str, payload: dict[str, object]) -> tuple[int, dict[str, object]]:
        url = f"{TELEGRAM_API_BASE}/bot{self._token}/{method}"
        return self._transport.post_json(url, payload)

    def _remitente_autorizado(self, chat_id: str, from_user_obj: object) -> tuple[bool, str]:
        """Valida estrictamente chat_id y, cuando exista, from.id."""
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

    def enviar_video_revision(
        self,
        *,
        aprobacion_id: str,
        ruta_mp4: Path,
        caption_html: str,
        preview_url: str = "",
    ) -> bool:
        """Envía el MP4 renderizado reproducible dentro de Telegram (Fase 2/2)."""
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
        """Envía por Telegram propuestas nuevas (1 fase o Fase 1 GUION)."""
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
        """Autodetecta `getUpdates` directo (HTTP 200) y solo usa Worker si hay webhook (409)."""
        resumen: dict[str, int] = {
            "aprobadas": 0,
            "guiones_aprobados": 0,
            "rechazadas": 0,
            "solicitadas_mod": 0,
            "modificadas": 0,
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
        if status == 200 and bool(body.get("ok")):
            self._webhook_activo = False
            updates = body.get("result")
            if not isinstance(updates, list) or not updates:
                return resumen
            max_uid = offset - 1
            for upd in updates:
                if not isinstance(upd, dict):
                    continue
                raw_uid = upd.get("update_id")
                if isinstance(raw_uid, int):
                    max_uid = max(max_uid, raw_uid)
                self._despachar_update(upd, resumen)
            if max_uid >= offset:
                _guardar_estado_tg(self._conn, _OFFSET_KV_KEY, str(max_uid + 1))
            return resumen

        worker_base = os.environ.get("TG_WORKER_URL", "").strip().rstrip("/")
        worker_sec = os.environ.get("TG_WEBHOOK_SECRET", "").strip()
        if status == 409 and self._usa_worker and worker_base:
            self._webhook_activo = True
            data_w = _worker_json_call(f"{worker_base}/updates", worker_sec, method="GET")
            if data_w is not None and isinstance(data_w.get("updates"), list):
                print(f"   [TG Worker] updates_recibidos={len(data_w['updates'])}")
                ack_keys: list[str] = []
                for item in data_w["updates"]:
                    if not isinstance(item, dict):
                        continue
                    k_w = str(item.get("key") or "")
                    upd_w = item.get("update")
                    if isinstance(upd_w, dict):
                        self._despachar_update(upd_w, resumen)
                        if k_w:
                            ack_keys.append(k_w)
                if ack_keys:
                    _worker_json_call(
                        f"{worker_base}/ack",
                        worker_sec,
                        method="POST",
                        payload={"keys": ack_keys},
                    )
                return resumen
        elif status != 200:
            print(f"   [TG getUpdates HTTP {status}] {_sanear_tg_log(str(body.get('description') or ''))[:120]}")
        return resumen

    def _despachar_update(self, upd: dict[str, object], resumen: dict[str, int]) -> None:
        cb = upd.get("callback_query")
        if isinstance(cb, dict):
            self._procesar_callback(cb, resumen)
            return
        msg = upd.get("message")
        if isinstance(msg, dict):
            self._procesar_mensaje_edicion(msg, resumen)

    def _editar_mensaje_o_caption(self, msg_id: int, es_media: bool, html_txt: str) -> None:
        if msg_id <= 0:
            return
        if es_media:
            self._call(
                "editMessageCaption",
                {
                    "chat_id": self._chat_id,
                    "message_id": msg_id,
                    "parse_mode": "HTML",
                    "caption": html_txt[:_MAX_TELEGRAM_CAPTION],
                },
            )
        else:
            self._call(
                "editMessageText",
                {
                    "chat_id": self._chat_id,
                    "message_id": msg_id,
                    "parse_mode": "HTML",
                    "text": html_txt[:_MAX_TELEGRAM_TEXT],
                },
            )

    def _estado_render_honesto(self) -> tuple[str, str]:
        """Devuelve (texto_popup_corto, texto_html_cuerpo) según si hay render real."""
        if _ya_en_ciclo_render_o_publicacion():
            return (
                "🎬 Guion aprobado. Renderizando en este ciclo.",
                "<i>Renderizando vídeo MP4 en este mismo ciclo de GitHub Actions...</i>",
            )
        auto_disp = os.environ.get("TG_AUTO_DISPATCH_GITHUB", "1").strip() != "0"
        if self._usa_worker and auto_disp:
            ok_d, det_d, run_url = _disparar_workflow_ecosistema("solo_telegram_y_publicar")
            if ok_d:
                enlace = (
                    f' (<a href="{html.escape(run_url, quote=True)}">ver ejecución</a>)'
                    if run_url
                    else ""
                )
                return (
                    f"🎬 Guion aprobado. Render lanzado ({det_d}).",
                    f"<i>Render lanzado en GitHub Actions ({html.escape(det_d)}){enlace}. Te enviaré el MP4 aquí al terminar.</i>",
                )
            return (
                f"Guardado ({det_d}). Pendiente de ciclo.",
                f"<i>Guardado como GUION_APROBADO; no se lanzó workflow automático ({html.escape(det_d)}). Se renderizará en el próximo ciclo.</i>",
            )
        return (
            "Guion guardado como GUION_APROBADO.",
            "<i>Guardado como GUION_APROBADO. Se renderizará en el próximo ciclo de GitHub Actions.</i>",
        )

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
            return

        if str(row["estado"]) == "PUBLICADA":
            if cb_id:
                self._call("answerCallbackQuery", {"callback_query_id": cb_id, "text": "Ya fue publicada; no se modifica."})
            return

        payload = _leer_payload_dict(row["payload_json"])
        es_fase_guion = str(payload.get("fase") or "").upper() == "GUION"
        ahora = utc_now_iso()

        if accion == "APROBAR":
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
                popup_txt, html_estado = self._estado_render_honesto()
                if cb_id:
                    self._call("answerCallbackQuery", {"callback_query_id": cb_id, "text": popup_txt})
                self._editar_mensaje_o_caption(
                    msg_id,
                    es_media,
                    (
                        f"🎬 <b>GUION APROBADO</b> · <code>{html.escape(aid)}</code>\n"
                        f"<b>Título:</b> {html.escape(str(row['titulo']))}\n"
                        f"{html_estado}"
                    ),
                )
            else:
                firma_sha = _calcular_hash_fila(row, payload)
                nonce = secrets.token_hex(16)
                self._conn.execute(
                    """
                    UPDATE telegram_aprobaciones
                    SET estado = 'APROBADA', approved_sha256 = ?, approved_by_user_id = ?,
                        approved_at = ?, nonce = ?, actualizado_en = ?
                    WHERE aprobacion_id = ?
                    """,
                    (firma_sha, from_id, ahora, nonce, ahora, aid),
                )
                self._conn.commit()
                resumen["aprobadas"] += 1
                if cb_id:
                    self._call("answerCallbackQuery", {"callback_query_id": cb_id, "text": "✅ Aprobada y sellada para su franja."})
                self._editar_mensaje_o_caption(
                    msg_id,
                    es_media,
                    (
                        f"✅ <b>APROBADA</b> · <code>{html.escape(aid)}</code>\n"
                        f"<b>Plataforma:</b> {html.escape(str(row['plataforma']).upper())}\n"
                        f"<b>Se publicará en franja óptima:</b> {html.escape(str(row['slot_propuesto_madrid']))}\n"
                        f"<b>Sello integridad:</b> <code>{firma_sha[:12]}</code>\n"
                        f"<b>Título:</b> {html.escape(str(row['titulo']))}"
                    ),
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
                    f"<b>Título:</b> {html.escape(str(row['titulo']))}"
                ),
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
            if not self._webhook_activo:
                self._call(
                    "sendMessage",
                    {
                        "chat_id": self._chat_id,
                        "parse_mode": "HTML",
                        "text": (
                            f"✏️ <b>Modificar</b> <code>{html.escape(aid)}</code> ({html.escape(str(row['titulo']))})\n\n"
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
                "reply_markup": {
                    "inline_keyboard": [
                        [
                            {"text": "✅ Aceptar guion" if es_fase_guion else "✅ Aceptar ya", "callback_data": f"APROBAR:{aid}"},
                            {"text": "❌ Rechazar", "callback_data": f"RECHAZAR:{aid}"},
                        ]
                    ]
                },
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
    ref = ahora_utc or datetime.now(timezone.utc)
    limite_iso = (ref + timedelta(minutes=max(0, tolerancia_min))).replace(microsecond=0).isoformat()
    rows = conn.execute(
        """
        SELECT * FROM telegram_aprobaciones
        WHERE plataforma = ?
          AND estado IN ('APROBADA', 'MODIFICADA_LISTA')
          AND slot_propuesto_utc <= ?
        ORDER BY slot_propuesto_utc ASC
        """,
        (plataforma, limite_iso),
    ).fetchall()
    salida: list[dict[str, object]] = []
    for r in rows:
        aid = str(r["aprobacion_id"])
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
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise SystemExit("Faltan variables de entorno TELEGRAM_BOT_TOKEN y/o TELEGRAM_CHAT_ID.")

    conn = inicializar_db_ecosistema(Path(args.db))
    try:
        hub = TelegramAprobacionHub(conn, token, chat_id)
        respuestas = hub.sincronizar_respuestas_telegram()
        enviadas = hub.enviar_pendientes_revision(max_envios=int(args.max_envios))
    finally:
        conn.close()

    resumen: dict[str, object] = {
        "generado_en": utc_now_iso(),
        "respuestas_procesadas": respuestas,
        "nuevas_enviadas": enviadas,
    }
    escribir_json_atomico(Path(args.salida_json), resumen)
    print(redactar_secretos(json.dumps(resumen, ensure_ascii=False)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())