"""Notificador seguro de alertas y avisos de Videoteca (Telegram + Discord).

- 100% stdlib + `ecosistema_contratos` (cero `requests`, cero `Any`, cero `# type: ignore`).
- Lectura dinámica de variables de entorno en cada llamada.
- Seguridad: allowlist de hosts HTTPS, validación DNS/SSRF, `permitir_redirects=False`,
  escape HTML de contenido externo y redacción automática de secretos en logs.
- Resiliencia: respeto de `Retry-After` (429) y respaldo automático HTML -> texto plano.

Compatible con Python 3.12+, Astral ty 1.0, ruff y tests_sistema.py.
"""

from __future__ import annotations

import html
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

from ecosistema_contratos import (
    abrir_url_segura,
    redactar_secretos,
    url_publica_segura,
)

# Se conservan por compatibilidad con imports legacy; el envío siempre lee os.environ en vivo.
TELEGRAM_BOT_TOKEN: str = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID: str = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
DISCORD_WEBHOOK_URL: str = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()

_TELEGRAM_HOST = "api.telegram.org"
_DISCORD_HOSTS: frozenset[str] = frozenset(
    {
        "discord.com",
        "discordapp.com",
        "ptb.discord.com",
        "canary.discord.com",
    }
)
_MAX_TG_CHARS = 3800
_MAX_DISCORD_CHARS = 1900
_MAX_RESP_BYTES = 131_072
_MAX_RETRY_AFTER_S = 15.0


def _leer_retry_after(err_body: str, default_s: float = 2.0) -> float:
    try:
        dec: object = json.loads(err_body)
        if isinstance(dec, dict):
            params = dec.get("parameters")
            if isinstance(params, dict):
                ra = params.get("retry_after")
                if isinstance(ra, (int, float)):
                    return min(max(0.5, float(ra)), _MAX_RETRY_AFTER_S)
            ra_d = dec.get("retry_after")
            if isinstance(ra_d, (int, float)):
                return min(max(0.5, float(ra_d)), _MAX_RETRY_AFTER_S)
    except json.JSONDecodeError as e:
        print(f"   [notificador L60] {type(e).__name__}: {str(e)[:60]}")
    return default_s


def _post_json_seguro(
    url: str,
    payload: dict[str, object],
    *,
    timeout_s: float = 12.0,
) -> tuple[int, str]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "LasCorrelativasNotificador/2.0",
        },
        method="POST",
    )
    for intento in range(2):
        try:
            with abrir_url_segura(
                req,
                timeout_s=timeout_s,
                verificar_dns=True,
                permitir_redirects=False,
            ) as resp:
                status = int(getattr(resp, "status", 0))
                body = resp.read(_MAX_RESP_BYTES).decode("utf-8", errors="replace")
                return status, body
        except urllib.error.HTTPError as exc:
            status = int(exc.code)
            try:
                body_err = exc.read(_MAX_RESP_BYTES).decode("utf-8", errors="replace")
            except OSError:
                body_err = ""
            if status == 429 and intento == 0:
                time.sleep(_leer_retry_after(body_err))
                continue
            return status, redactar_secretos(body_err)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc_net:
            return 0, redactar_secretos(str(exc_net))
    return 0, "max_reintentos"


def _validar_discord_webhook(url: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(url.strip())
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return (
        parsed.scheme.lower() == "https"
        and host in _DISCORD_HOSTS
        and parsed.path.startswith("/api/webhooks/")
        and url_publica_segura(url, verificar_dns=False)
    )


def _enviar_telegram(
    token: str,
    chat_id: str,
    texto: str,
    *,
    usar_html: bool = False,
    silencioso: bool = False,
) -> bool:
    if not token or not chat_id:
        return False
    url = f"https://{_TELEGRAM_HOST}/bot{token}/sendMessage"
    payload: dict[str, object] = {
        "chat_id": chat_id,
        "text": texto[:_MAX_TG_CHARS],
        "disable_web_page_preview": True,
        "disable_notification": silencioso,
    }
    if usar_html:
        payload["parse_mode"] = "HTML"

    status, body = _post_json_seguro(url, payload)
    if status == 200:
        return True
    # Respaldo automático si Telegram rechaza alguna entidad HTML.
    if usar_html and status == 400 and "parse entities" in body.lower():
        payload_plano = dict(payload)
        payload_plano.pop("parse_mode", None)
        status_fb, body_fb = _post_json_seguro(url, payload_plano)
        if status_fb == 200:
            return True
        print(f"   [notificador] Telegram fallback HTTP {status_fb}: {redactar_secretos(body_fb)[:140]}")
        return False
    print(f"   [notificador] Telegram HTTP {status}: {redactar_secretos(body)[:140]}")
    return False


def _enviar_discord(webhook_url: str, texto_plano: str) -> bool:
    if not webhook_url:
        return False
    if not _validar_discord_webhook(webhook_url):
        print("   [notificador] Discord webhook bloqueado por política allowlist/SSRF.")
        return False
    status, body = _post_json_seguro(webhook_url, {"content": texto_plano[:_MAX_DISCORD_CHARS]})
    if status in (200, 204):
        return True
    print(f"   [notificador] Discord HTTP {status}: {redactar_secretos(body)[:140]}")
    return False


def _link_html_seguro(url: str, etiqueta: str) -> str:
    limpia = str(url or "").strip()
    if not limpia or not url_publica_segura(limpia, verificar_dns=False):
        return html.escape(etiqueta)
    return f'<a href="{html.escape(limpia, quote=True)}">{html.escape(etiqueta)}</a>'


def enviar_aviso(
    titulo: str,
    mensaje: str,
    *,
    usar_html: bool = False,
    silencioso: bool = False,
) -> bool:
    """Envía alerta a Telegram/Discord sin interrumpir nunca el flujo del bot."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    discord_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()

    tit_limpio = redactar_secretos(str(titulo or "")).strip()
    msg_limpio = redactar_secretos(str(mensaje or "")).strip()
    cuerpo = f"{tit_limpio}\n\n{msg_limpio}".strip() if tit_limpio else msg_limpio
    if not cuerpo:
        return False

    enviado = False
    if token and chat_id:
        enviado = _enviar_telegram(token, chat_id, cuerpo, usar_html=usar_html, silencioso=silencioso) or enviado
    if discord_url:
        texto_disc = f"{tit_limpio}\n\n{msg_limpio}".strip()
        if usar_html:
            texto_disc = texto_disc.replace("<b>", "**").replace("</b>", "**").replace("<code>", "`").replace("</code>", "`")
        enviado = _enviar_discord(discord_url, texto_disc) or enviado
    return enviado


def enviar_alerta_videoteca(
    *,
    total_encontrados: int = 0,
    nuevos_indexados: int = 0,
    aptos_descarga: int = 0,
    titulares_licencia: int = 0,
    joyas: list[dict[str, object]] | None = None,
    clips_nuevos: list[dict[str, object]] | None = None,
    sync_sheets_ok: bool = False,
) -> bool:
    """Envía resumen claro a Telegram cuando la Videoteca halla joyas o corta clips nuevos."""
    joyas_lista = joyas or []
    clips_lista = clips_nuevos or []
    if nuevos_indexados <= 0 and not clips_lista:
        return False

    lineas_html: list[str] = [
        "🎞️ <b>VIDEOTECA HISTÓRICA — ACTUALIZACIÓN</b>",
        (
            f"<b>Encontrados:</b> {total_encontrados} · "
            f"<b>Nuevos:</b> {nuevos_indexados} · "
            f"<b>Descarga libre:</b> {aptos_descarga} · "
            f"<b>Licencias RTVE/Archivo:</b> {titulares_licencia}"
        ),
        (
            "<b>Google Sheets:</b> "
            + (
                "✅ Sincronizado (<code>Videoteca_Indice</code>, <code>Videoteca_Clips</code>, <code>Videoteca_Permisos</code>)"
                if sync_sheets_ok
                else "⚠️ Pendiente (revisar <code>SHEET_ID</code> / <code>GCP_SA_KEY</code>)"
            )
        ),
    ]

    if joyas_lista:
        lineas_html.append("\n<b>Top joyas / sucesos detectados:</b>")
        for item in joyas_lista[:5]:
            anio = html.escape(str(item.get("anio") or "s/f"))
            cof = html.escape(str(item.get("cofradia_key") or "otros"))
            score = html.escape(str(item.get("score_suceso") or 0))
            fuente = html.escape(str(item.get("fuente") or ""))
            tit = html.escape(str(item.get("titulo") or "")[:95])
            url_f = str(item.get("url_ficha") or "")
            tit_link = _link_html_seguro(url_f, tit) if url_f else tit
            lineas_html.append(f"• [{anio}] <b>{cof}</b> ({score} pts · {fuente}) — {tit_link}")

    if clips_lista:
        lineas_html.append(f"\n<b>Clips cortados y verificados ({len(clips_lista)}):</b>")
        for cl in clips_lista[:5]:
            cid = html.escape(str(cl.get("clip_id") or ""))
            anio_c = html.escape(str(cl.get("anio_verificado") or "s/f"))
            cof_c = html.escape(str(cl.get("cofradia_key") or "otros"))
            ini_s = str(cl.get("inicio_s") or 0)
            fin_s = str(cl.get("fin_s") or 0)
            nota = html.escape(str(cl.get("calidad_score") or 0))
            hecho = html.escape(str(cl.get("hecho_verificado") or "")[:100])
            ruta = str(cl.get("ruta_mp4_o_drive") or cl.get("ruta_mp4") or "")
            enlace_c = (
                f" · {_link_html_seguro(ruta, 'Ver clip en Drive')}"
                if ruta.startswith("https://")
                else " · <i>guardado local (sin DRIVE_UPLOAD_URL)</i>"
            )
            lineas_html.append(
                f"• <code>{cid}</code> [{anio_c}] <b>{cof_c}</b> ({ini_s}s–{fin_s}s · {nota}/10) — {hecho}{enlace_c}"
            )

    return enviar_aviso("", "\n".join(lineas_html), usar_html=True)
