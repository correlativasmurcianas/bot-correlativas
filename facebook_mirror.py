from __future__ import annotations

import os
import subprocess
import tempfile
import time
from typing import Any

import requests

try:
    import meta_api
except Exception:
    meta_api = None

META_GRAPH_VERSION = os.environ.get("META_GRAPH_VERSION", "v27.0").strip() or "v27.0"
META_IG_ID = os.environ.get("META_IG_ID", "").strip()
META_ACCESS_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()


def _resolver_version() -> str:
    return META_GRAPH_VERSION.lstrip("/") or "v27.0"


def _obtener_credenciales_pagina_fb(
    page_id: str = "",
    page_token: str = "",
    user_token: str = "",
    ig_user_id: str = "",
) -> tuple[str, str]:
    """
    Obtiene (FB_PAGE_ID, FB_PAGE_ACCESS_TOKEN):
    1) Usa argumentos explícitos o variables de entorno existentes (las que ya usan tus láminas).
    2) Si faltan, autodescubre la Página vinculada a META_IG_ID vía /me/accounts.
    """
    pid = (
        page_id
        or os.environ.get("FB_PAGE_ID", "")
        or os.environ.get("FACEBOOK_PAGE_ID", "")
    ).strip()
    ptok = (
        page_token
        or os.environ.get("FB_PAGE_TOKEN", "")
        or os.environ.get("FB_PAGE_ACCESS_TOKEN", "")
        or os.environ.get("FACEBOOK_PAGE_TOKEN", "")
        or os.environ.get("META_PAGE_ACCESS_TOKEN", "")
    ).strip()

    if pid and ptok:
        return pid, ptok

    tok_seed = (user_token or META_ACCESS_TOKEN or ptok).strip()
    ig_target = (ig_user_id or META_IG_ID).strip()
    ver = _resolver_version()
    if not tok_seed:
        return pid, ptok

    # Caso A: tok_seed es User/System User token -> buscar páginas en /me/accounts
    try:
        r = requests.get(
            f"https://graph.facebook.com/{ver}/me/accounts",
            params={
                "fields": "id,name,access_token,instagram_business_account",
                "limit": 25,
                "access_token": tok_seed,
            },
            timeout=15,
        )
        if r.status_code == 200:
            data = r.json().get("data") or []
            if pid:
                for pg in data:
                    if str(pg.get("id") or "") == pid and pg.get("access_token"):
                        return pid, str(pg["access_token"])
            if ig_target:
                for pg in data:
                    iba = pg.get("instagram_business_account") or {}
                    if str(iba.get("id") or "") == ig_target and pg.get("access_token"):
                        return str(pg["id"]), str(pg["access_token"])
            if len(data) == 1 and data[0].get("access_token"):
                return str(data[0]["id"]), str(data[0]["access_token"])
    except Exception:
        pass

    # Caso B: tok_seed ya es directamente un Page Access Token
    if not pid:
        try:
            rm = requests.get(
                f"https://graph.facebook.com/{ver}/me",
                params={"fields": "id,name", "access_token": tok_seed},
                timeout=12,
            )
            if rm.status_code == 200 and rm.json().get("id"):
                return str(rm.json()["id"]), tok_seed
        except Exception:
            pass

    return pid, ptok


def _comprobar_mp4_valido_fb(mp4_bytes: bytes) -> tuple[bool, str]:
    if not mp4_bytes or len(mp4_bytes) < 25_000:
        return False, "MP4 vacío o demasiado pequeño (<25KB)."
    if len(mp4_bytes) > 950 * 1024 * 1024:
        return False, "MP4 supera el límite seguro de 950MB."
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
            tf.write(mp4_bytes)
            p_tmp = tf.name
        try:
            pr = subprocess.run(
                [
                    "ffprobe", "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    p_tmp,
                ],
                capture_output=True, text=True, timeout=15,
            )
            dur = float((pr.stdout or "0").strip() or "0")
            if dur > 0 and (dur < 3.0 or dur > 90.0):
                return False, f"Duración fuera del rango de Facebook Reels (3-90s): {dur:.1f}s"
        finally:
            if os.path.exists(p_tmp):
                os.remove(p_tmp)
    except Exception:
        # Si ffprobe no está instalado, continuar sin bloquear
        pass
    return True, "OK"


def _esperar_procesamiento_reel_fb(video_id: str, page_token: str, ver: str, max_espera_s: int = 120) -> dict[str, Any]:
    t0 = time.time()
    ultimo: dict[str, Any] = {}
    while (time.time() - t0) < max_espera_s:
        try:
            r = requests.get(
                f"https://graph.facebook.com/{ver}/{video_id}",
                params={"fields": "status,permalink_url", "access_token": page_token},
                timeout=15,
            )
            if r.status_code == 200:
                d = r.json()
                ultimo = d
                st = d.get("status") or {}
                v_stat = str(st.get("video_status") or "").lower()
                pub_ph = str((st.get("publishing_phase") or {}).get("status") or "").lower()
                proc_ph = str((st.get("processing_phase") or {}).get("status") or "").lower()
                if v_stat == "error" or pub_ph == "error" or proc_ph == "error":
                    return {"ok": False, "status": d}
                if pub_ph in ("complete", "not_started") and v_stat in ("ready", "processing_complete", ""):
                    if pub_ph == "complete" or d.get("permalink_url"):
                        return {"ok": True, "status": d}
        except Exception:
            pass
        time.sleep(6)
    return {"ok": True, "status": ultimo, "aviso": "Tiempo de espera agotado comprobando estado final (puede seguir procesándose)."}


def publicar_reel_facebook(
    caption: str,
    mp4_bytes: bytes = b"",
    mp4_path: str = "",
    video_url: str = "",
    page_id: str = "",
    page_token: str = "",
    video_state: str = "PUBLISHED",
    scheduled_unix_ts: int | None = None,
    reintentos: int = 2,
    esperar_estado: bool = True,
) -> dict[str, Any]:
    """
    Publica un Reel REAL 9:16 en una Página de Facebook vía Graph API v27.0 (3 fases oficiales):
      1) POST graph.facebook.com/{ver}/{PAGE_ID}/video_reels  (upload_phase=start)
      2) POST rupload.facebook.com/video-upload/{ver}/{VIDEO_ID} (Authorization: OAuth <PAGE_TOKEN>, bytes binarios o file_url)
      3) POST graph.facebook.com/{ver}/{PAGE_ID}/video_reels  (upload_phase=finish)
    """
    pid, ptok = _obtener_credenciales_pagina_fb(page_id=page_id, page_token=page_token)
    if not pid or not ptok:
        return {
            "ok": False,
            "error": (
                "Faltan FB_PAGE_ID / FB_PAGE_TOKEN (y no se pudo autodescubrir desde META_ACCESS_TOKEN). "
                "Asegúrate de tener permisos pages_show_list, pages_read_engagement y pages_manage_posts."
            ),
        }

    if not mp4_bytes and mp4_path and os.path.isfile(mp4_path):
        with open(mp4_path, "rb") as fh:
            mp4_bytes = fh.read()

    if mp4_bytes:
        ok_mp4, msg_mp4 = _comprobar_mp4_valido_fb(mp4_bytes)
        if not ok_mp4:
            return {"ok": False, "error": msg_mp4}
    elif not video_url:
        return {"ok": False, "error": "Debes pasar mp4_bytes, mp4_path o video_url pública."}

    ver = _resolver_version()
    if meta_api is not None and hasattr(meta_api, "resolver_version_meta"):
        try:
            ver = meta_api.resolver_version_meta(META_IG_ID or pid, META_ACCESS_TOKEN or ptok) or ver
        except Exception:
            pass

    ultimo_err = ""
    for intento in range(max(1, reintentos)):
        try:
            # --- FASE 1: START (siempre graph.facebook.com) ---
            r_start = requests.post(
                f"https://graph.facebook.com/{ver}/{pid}/video_reels",
                json={"upload_phase": "start", "access_token": ptok},
                timeout=25,
            )
            d_start = r_start.json() if r_start.headers.get("content-type", "").startswith("application/json") else {"raw": r_start.text[:250]}
            if r_start.status_code != 200 or not d_start.get("video_id"):
                raise RuntimeError(f"Fase 1 start HTTP {r_start.status_code}: {str(d_start)[:240]}")

            video_id = str(d_start["video_id"])
            upload_url = str(d_start.get("upload_url") or f"https://rupload.facebook.com/video-upload/{ver}/{video_id}")
            # Garantizar que rupload incluya la versión de API
            if "rupload.facebook.com/video-upload/" in upload_url and f"/{ver}/" not in upload_url:
                upload_url = f"https://rupload.facebook.com/video-upload/{ver}/{video_id}"

            # --- FASE 2: UPLOAD (siempre rupload.facebook.com con Authorization: OAuth) ---
            if mp4_bytes:
                r_up = requests.post(
                    upload_url,
                    headers={
                        "Authorization": f"OAuth {ptok}",
                        "offset": "0",
                        "file_size": str(len(mp4_bytes)),
                        "Content-Type": "application/octet-stream",
                    },
                    data=mp4_bytes,
                    timeout=180,
                )
            else:
                r_up = requests.post(
                    upload_url,
                    headers={
                        "Authorization": f"OAuth {ptok}",
                        "file_url": video_url,
                    },
                    timeout=120,
                )

            d_up = r_up.json() if "json" in (r_up.headers.get("content-type") or "").lower() else {"raw": r_up.text[:250]}
            if r_up.status_code != 200 or (isinstance(d_up, dict) and d_up.get("error")):
                raise RuntimeError(f"Fase 2 upload HTTP {r_up.status_code}: {str(d_up)[:240]}")

            # --- FASE 3: FINISH (siempre graph.facebook.com, NUNCA graph-video.facebook.com) ---
            payload_fin: dict[str, Any] = {
                "upload_phase": "finish",
                "video_id": video_id,
                "video_state": video_state.upper(),
                "description": (caption or "")[:2200],
                "access_token": ptok,
            }
            if video_state.upper() == "SCHEDULED" and scheduled_unix_ts:
                payload_fin["scheduled_publish_time"] = int(scheduled_unix_ts)

            r_fin = requests.post(
                f"https://graph.facebook.com/{ver}/{pid}/video_reels",
                data=payload_fin,
                timeout=35,
            )
            d_fin = r_fin.json() if "json" in (r_fin.headers.get("content-type") or "").lower() else {"raw": r_fin.text[:250]}
            if r_fin.status_code != 200 or (isinstance(d_fin, dict) and d_fin.get("error")):
                raise RuntimeError(f"Fase 3 finish HTTP {r_fin.status_code}: {str(d_fin)[:240]}")

            est = _esperar_procesamiento_reel_fb(video_id, ptok, ver) if esperar_estado else {"ok": True}
            permalink = str((est.get("status") or {}).get("permalink_url") or "")
            if permalink and permalink.startswith("/"):
                permalink = f"https://www.facebook.com{permalink}"
            if not est.get("ok"):
                raise RuntimeError(f"Meta marcó error procesando el Reel FB ({video_id}): {str(est.get('status'))[:240]}")

            return {
                "ok": True,
                "video_id": video_id,
                "page_id": pid,
                "permalink": permalink,
                "respuesta_finish": d_fin,
                "aviso": est.get("aviso", ""),
            }
        except Exception as exc:
            ultimo_err = str(exc)
            print(f"   [FB Reel intento {intento + 1}/{reintentos}] {ultimo_err[:200]}")
            if intento + 1 < reintentos:
                time.sleep(8 * (intento + 1))

    return {"ok": False, "error": ultimo_err or "Error desconocido publicando Reel en Facebook."}


# =============================================================================
# CÓMO CONECTARLO EN TU PUBLICADOR DE REELS (solo estas 3 líneas tras IG OK):
#
#   import facebook_mirror
#   res_fb = facebook_mirror.publicar_reel_facebook(caption=caption, mp4_bytes=mp4_bytes)
#   print("FB Reel:", res_fb)
#
# (Nunca bloquea ni tumba la publicación de Instagram si FB devuelve error).
# =============================================================================