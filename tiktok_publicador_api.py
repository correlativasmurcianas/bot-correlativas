"""Archivo — Publicador automatizado para TikTok (Content Posting API v2).

Sube de forma autónoma vídeos verticales programados aprobados en Telegram.
Respeta el nivel de privacidad configurable (`TIKTOK_PRIVACY_LEVEL`, por defecto 'SELF_ONLY'
para dejarlo preparado en borradores de la app hasta superar la auditoría comercial).

Compatible con Python 3.12+, Astral ty 1.0, ruff (F401,B,S) y tests_sistema.py.
Cero tokens IA consumidos.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from ecosistema_contratos import (
    HttpTransportProtocol,
    escribir_json_atomico,
    inicializar_db_ecosistema,
    redactar_secretos,
    url_publica_segura,
    utc_now_iso,
)
from telegram_aprobacion_hub import (
    TelegramAprobacionHub,
    listar_aprobadas_en_ventana,
    marcar_publicada,
)

TIKTOK_API_BASE = "https://open.tiktokapis.com/v2"


def _post_tiktok_json(
    url: str,
    payload: dict[str, object],
    token: str,
    transport: HttpTransportProtocol | None = None,
) -> tuple[int, dict[str, object], str]:
    """Ejecuta POST JSON seguro contra TikTok API v2 (admite mock con post_json)."""
    if not url_publica_segura(url):
        return 0, {}, "URL bloqueada por política SSRF"

    headers = {
        "Authorization": f"Bearer {token.strip()}",
        "Content-Type": "application/json; charset=UTF-8",
    }
    fn_post = getattr(transport, "post_json", None) if transport is not None else None
    if callable(fn_post):
        resp_obj: object = fn_post(url, payload, headers=headers)
        if isinstance(resp_obj, dict):
            st_raw = resp_obj.get("status", 0)
            st = int(st_raw) if isinstance(st_raw, (int, float)) else 0
            body_raw = resp_obj.get("body")
            body = body_raw if isinstance(body_raw, dict) else {}
            return st, body, json.dumps(body, ensure_ascii=False)
        return 0, {}, "Respuesta de transporte inválida"

    data_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data_bytes, headers=headers, method="POST")  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=30.0) as resp_tk:  # noqa: S310
            raw_tk = resp_tk.read(1_000_000).decode("utf-8", errors="replace")
            dec_tk: Any = json.loads(raw_tk) if raw_tk.strip() else {}
            body_tk = dec_tk if isinstance(dec_tk, dict) else {}
            return int(resp_tk.status), body_tk, raw_tk
    except urllib.error.HTTPError as exc:
        try:
            raw_err = exc.read(16384).decode("utf-8", errors="replace")
        except OSError:
            raw_err = ""
        try:
            dec_err: object = json.loads(raw_err)
            return int(exc.code), dec_err if isinstance(dec_err, dict) else {}, raw_err
        except json.JSONDecodeError:
            return int(exc.code), {}, raw_err
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError) as exc_net:
        return 0, {}, str(exc_net)


def publicar_cola_tiktok(
    conn: sqlite3.Connection,
    tiktok_access_token: str,
    *,
    privacy_level: str = "SELF_ONLY",
    dry_run: bool = False,
    transport: HttpTransportProtocol | None = None,
    ahora_utc: datetime | None = None,
) -> list[dict[str, object]]:
    """Programa o publica en TikTok Content Posting API v2 tras `Aceptar` en Telegram."""
    pendientes = listar_aprobadas_en_ventana(conn, "tiktok", ahora_utc=ahora_utc)
    if not pendientes:
        return []

    priv_segura = (
        privacy_level
        if privacy_level in ("SELF_ONLY", "PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS")
        else "SELF_ONLY"
    )
    resultados: list[dict[str, object]] = []

    for item in pendientes:
        aid = str(item["aprobacion_id"])
        payload = item.get("payload")
        pd = payload if isinstance(payload, dict) else {}
        titulo_full = str(pd.get("copy_completo") or item.get("titulo") or "")[:2200]
        video_url = str(item.get("preview_url") or pd.get("video_salida") or "")

        if dry_run:
            resultados.append({"aprobacion_id": aid, "estado": "dry_run_listo", "privacy": priv_segura})
            continue

        if not tiktok_access_token.strip():
            resultados.append({"aprobacion_id": aid, "estado": "error", "error": "Falta TIKTOK_ACCESS_TOKEN."})
            continue

        if not video_url.startswith("https://") or not url_publica_segura(video_url):
            resultados.append(
                {
                    "aprobacion_id": aid,
                    "estado": "bloqueado",
                    "motivo": "TikTok PULL_FROM_URL requiere una URL HTTPS pública permanente (ej. archivo subido a Google Drive público o CDN).",
                }
            )
            continue

        pay_dict: dict[str, object] = {
            "post_info": {
                "title": titulo_full,
                "privacy_level": priv_segura,
                "disable_duet": False,
                "disable_comment": False,
                "disable_stitch": False,
                "video_cover_timestamp_ms": 150,
            },
            "source_info": {
                "source": "PULL_FROM_URL",
                "video_url": video_url,
            },
        }
        status_tk, dec_tk, raw_tk = _post_tiktok_json(
            f"{TIKTOK_API_BASE}/post/publish/video/init/",
            pay_dict,
            tiktok_access_token,
            transport=transport,
        )
        data_r = dec_tk.get("data")
        err_r = dec_tk.get("error")
        err_code = str(err_r.get("code") or "ok") if isinstance(err_r, dict) else "ok"
        pub_id = str(data_r.get("publish_id") or "") if isinstance(data_r, dict) else ""

        if status_tk == 200 and err_code == "ok" and pub_id:
            marcar_publicada(conn, aid, url_publicada=f"tiktok_publish_id:{pub_id}")
            resultados.append({"aprobacion_id": aid, "estado": "publicada", "publish_id": pub_id, "privacy": priv_segura})
        else:
            resultados.append({"aprobacion_id": aid, "estado": "error", "error": redactar_secretos(raw_tk)[:240]})

    return resultados


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Publicador autónomo para TikTok (Content Posting API v2).")
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--salida-json", type=Path, default=Path("estado/tiktok_publicador_resultado.json"))
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    token = os.environ.get("TIKTOK_ACCESS_TOKEN", "").strip()
    if not token and not args.dry_run:
        raise SystemExit("Falta la variable de entorno TIKTOK_ACCESS_TOKEN.")

    conn = inicializar_db_ecosistema(Path(args.db))
    try:
        tg_tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        if tg_tok and tg_chat:
            TelegramAprobacionHub(conn, tg_tok, tg_chat).sincronizar_respuestas_telegram()
        priv = os.environ.get("TIKTOK_PRIVACY_LEVEL", "SELF_ONLY").strip()
        res = publicar_cola_tiktok(conn, token or "dry_run", privacy_level=priv, dry_run=bool(args.dry_run))
    finally:
        conn.close()

    escribir_json_atomico(
        Path(args.salida_json),
        {"generado_en": utc_now_iso(), "publicaciones": res},
    )
    print(json.dumps({"ok": True, "publicadas": len(res)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())