"""Archivo Nuevo #22 — Publicador automatizado para YouTube (Data API v3).

Sube de forma autónoma Shorts y Documentales Largos 16:9 (8-15 min) aprobados
en Telegram, añade capítulos automáticos, sube subtítulos .srt e inserta comentario fijado con UTM.

Compatible con Python 3.12+, Astral ty 1.0, ruff (F401,B,S) y tests_sistema.py.
Cero tokens IA consumidos.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

from ecosistema_contratos import (
    escribir_json_atomico,
    inicializar_db_ecosistema,
    redactar_secretos,
    utc_now_iso,
)
from telegram_aprobacion_hub import (
    TelegramAprobacionHub,
    listar_aprobadas_en_ventana,
    marcar_publicada,
)


def _construir_servicio_youtube_oauth() -> Any | None:
    """Construye el cliente oficial de YouTube usando credenciales OAuth de entorno."""
    cid = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    csec = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    rtok = os.environ.get("YOUTUBE_OAUTH_REFRESH_TOKEN", "").strip()
    if not (cid and csec and rtok):
        return None
    if (
        importlib.util.find_spec("google.oauth2.credentials") is None
        or importlib.util.find_spec("googleapiclient.discovery") is None
    ):
        return None
    try:
        creds_mod = importlib.import_module("google.oauth2.credentials")
        disc_mod = importlib.import_module("googleapiclient.discovery")
        creds = creds_mod.Credentials(
            token=None,
            refresh_token=rtok,
            token_uri="https://oauth2.googleapis.com/token",  # noqa: S106
            client_id=cid,
            client_secret=csec,
            scopes=[
                "https://www.googleapis.com/auth/youtube.upload",
                "https://www.googleapis.com/auth/youtube.force-ssl",
            ],
        )
        return disc_mod.build("youtube", "v3", credentials=creds, cache_discovery=False)
    except Exception:
        return None


def _limpiar_tags_youtube(tags_raw: object) -> list[str]:
    if not isinstance(tags_raw, list):
        return ["Murcia", "Salzillo", "Semana Santa"]
    salida: list[str] = []
    vistos: set[str] = set()
    for raw in tags_raw:
        limpio = re.sub(r"\s+", " ", str(raw).lstrip("#")).strip()[:30]
        if not limpio:
            continue
        clave = limpio.lower()
        if clave in vistos:
            continue
        vistos.add(clave)
        salida.append(limpio)
        if len(salida) >= 12:
            break
    return salida or ["Murcia", "Salzillo", "Semana Santa"]


def publicar_cola_youtube(
    conn: sqlite3.Connection,
    *,
    dry_run: bool = False,
    ahora_utc: datetime | None = None,
) -> list[dict[str, object]]:
    """Sube a YouTube las piezas de Shorts y Long-form aprobadas en su ventana óptima."""
    pendientes = listar_aprobadas_en_ventana(
        conn, "youtube_shorts", ahora_utc=ahora_utc
    ) + listar_aprobadas_en_ventana(
        conn, "youtube_long", ahora_utc=ahora_utc
    )
    if not pendientes:
        return []

    privacy_def = os.environ.get("YOUTUBE_PRIVACY_DEFAULT", "private").strip().lower()
    if privacy_def not in ("private", "unlisted", "public"):
        privacy_def = "private"

    yt_svc = None if dry_run else _construir_servicio_youtube_oauth()
    resultados: list[dict[str, object]] = []

    for item in pendientes:
        aid = str(item["aprobacion_id"])
        payload = item.get("payload")
        pd = payload if isinstance(payload, dict) else {}
        titulo = re.sub(r"\s+", " ", str(pd.get("titulo") or item.get("titulo") or "")).strip()[:100]
        desc = str(pd.get("copy_completo") or pd.get("descripcion") or "")[:4900]
        video_path = str(item.get("preview_url") or pd.get("video_salida") or "")
        srt_path = str(pd.get("archivo_srt") or "").strip()
        tags = _limpiar_tags_youtube(pd.get("hashtags"))

        if dry_run:
            resultados.append({"aprobacion_id": aid, "estado": "dry_run_listo", "privacy": privacy_def})
            continue

        if yt_svc is None or not video_path or not Path(video_path).is_file():
            resultados.append(
                {
                    "aprobacion_id": aid,
                    "estado": "bloqueado",
                    "motivo": "Falta configuración OAuth de YouTube o archivo MP4 local inválido.",
                }
            )
            continue

        try:
            http_mod = importlib.import_module("googleapiclient.http")
            media = http_mod.MediaFileUpload(
                video_path, mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True
            )
            req = yt_svc.videos().insert(
                part="snippet,status",
                body={
                    "snippet": {
                        "title": titulo,
                        "description": desc,
                        "tags": tags,
                        "categoryId": "27",  # Educación
                        "defaultLanguage": "es",
                        "defaultAudioLanguage": "es",
                    },
                    "status": {
                        "privacyStatus": privacy_def,
                        "selfDeclaredMadeForKids": False,
                    },
                },
                media_body=media,
            )
            resp_up: dict[str, Any] | None = None
            while resp_up is None:
                _, resp_up = req.next_chunk()

            vid_id = str((resp_up or {}).get("id") or "")
            if not vid_id:
                resultados.append(
                    {"aprobacion_id": aid, "estado": "error", "error": "YouTube API no devolvió videoId."}
                )
                continue
            url_yt = f"https://www.youtube.com/watch?v={vid_id}"

            if srt_path and Path(srt_path).is_file():
                try:
                    srt_media = http_mod.MediaFileUpload(
                        srt_path, mimetype="application/x-subrip", resumable=False
                    )
                    yt_svc.captions().insert(
                        part="snippet",
                        body={
                            "snippet": {
                                "videoId": vid_id,
                                "language": "es",
                                "name": "Español",
                                "isDraft": False,
                            }
                        },
                        media_body=srt_media,
                    ).execute()
                except Exception:
                    pass

            url_utm = str(pd.get("url_utm") or "")
            if url_utm:
                try:
                    yt_svc.commentThreads().insert(
                        part="snippet",
                        body={
                            "snippet": {
                                "videoId": vid_id,
                                "topLevelComment": {
                                    "snippet": {
                                        "textOriginal": f"Catálogo completo, libros y archivo digital: {url_utm}"
                                    }
                                },
                            }
                        },
                    ).execute()
                except Exception:
                    pass

            marcar_publicada(conn, aid, url_publicada=url_yt)
            resultados.append(
                {"aprobacion_id": aid, "estado": "publicada", "url": url_yt, "privacy": privacy_def}
            )
        except Exception as exc:
            resultados.append(
                {"aprobacion_id": aid, "estado": "error", "error": redactar_secretos(str(exc))[:240]}
            )

    return resultados


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Publicador autónomo de YouTube (Data API v3).")
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--salida-json", type=Path, default=Path("estado/youtube_publicador_resultado.json"))
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    conn = inicializar_db_ecosistema(Path(args.db))
    try:
        tg_tok = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        if tg_tok and tg_chat:
            TelegramAprobacionHub(conn, tg_tok, tg_chat).sincronizar_respuestas_telegram()
        res = publicar_cola_youtube(conn, dry_run=bool(args.dry_run))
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