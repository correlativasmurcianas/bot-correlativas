from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from typing import Any

import requests

meta_api: Any = None
try:
    import meta_api as _meta_api

    meta_api = _meta_api
except Exception:
    pass

META_GRAPH_VERSION = os.environ.get("META_GRAPH_VERSION", "v27.0").strip() or "v27.0"
META_IG_ID = (os.environ.get("META_IG_ID") or os.environ.get("META_ACCOUNT_ID") or "").strip()
META_ACCESS_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()


def _resolver_version() -> str:
    return META_GRAPH_VERSION.lstrip("/") or "v27.0"


def _obtener_credenciales_pagina_fb(
    page_id: str = "",
    page_token: str = "",
    user_token: str = "",
    ig_user_id: str = "",
) -> tuple[str, str]:
    """Reutiliza META_PAGE_ID / META_ACCESS_TOKEN (mismos que ya usan tus láminas)."""
    pid = (
        page_id
        or os.environ.get("META_PAGE_ID", "")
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

    if pid:
        try:
            r_p = requests.get(
                f"https://graph.facebook.com/{ver}/{pid}",
                params={"fields": "access_token", "access_token": tok_seed},
                timeout=15,
            )
            if r_p.status_code == 200:
                jp = r_p.json()
                if isinstance(jp, dict) and jp.get("access_token"):
                    return pid, str(jp["access_token"])
        except Exception:
            pass

    try:
        r = requests.get(
            f"https://graph.facebook.com/{ver}/me/accounts",
            params={"fields": "id,name,access_token,instagram_business_account", "limit": 25, "access_token": tok_seed},
            timeout=15,
        )
        if r.status_code == 200:
            jr = r.json()
            data = jr.get("data") if isinstance(jr, dict) else []
            for pg in data if isinstance(data, list) else []:
                if not isinstance(pg, dict) or not pg.get("access_token"):
                    continue
                if pid and str(pg.get("id") or "") == pid:
                    return pid, str(pg["access_token"])
                iba = pg.get("instagram_business_account")
                if ig_target and isinstance(iba, dict) and str(iba.get("id") or "") == ig_target:
                    return str(pg["id"]), str(pg["access_token"])
            if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict) and data[0].get("access_token"):
                return str(data[0]["id"]), str(data[0]["access_token"])
    except Exception:
        pass

    return pid, (tok_seed if pid else ptok)


def _comprobar_mp4_valido_fb(mp4_bytes: bytes) -> tuple[bool, str]:
    if not mp4_bytes or len(mp4_bytes) < 25_000:
        return False, "MP4 vacío o demasiado pequeño (<25KB)."
    if len(mp4_bytes) > 950 * 1024 * 1024:
        return False, "MP4 supera el límite seguro de 950MB."
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        return True, "OK"
    p_tmp = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
            tf.write(mp4_bytes)
            p_tmp = tf.name
        pr = subprocess.run(
            [ffprobe_bin, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", p_tmp],
            capture_output=True, text=True, timeout=15,
        )
        dur = float((pr.stdout or "0").strip() or "0")
        if dur > 0 and (dur < 3.0 or dur > 90.0):
            return False, f"Duración fuera del rango de Facebook Reels (3-90s): {dur:.1f}s"
    except Exception:
        pass
    finally:
        if p_tmp and os.path.exists(p_tmp):
            try:
                os.remove(p_tmp)
            except Exception:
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
                if isinstance(d, dict):
                    ultimo = d
                    st = d.get("status")
                    st_d = st if isinstance(st, dict) else {}
                    v_stat = str(st_d.get("video_status") or "").lower()
                    pub_ph = str((st_d.get("publishing_phase") or {}).get("status") or "").lower()
                    proc_ph = str((st_d.get("processing_phase") or {}).get("status") or "").lower()
                    if v_stat == "error" or pub_ph == "error" or proc_ph == "error":
                        return {"ok": False, "status": d}
                    if pub_ph == "complete" or d.get("permalink_url"):
                        return {"ok": True, "status": d}
        except Exception:
            pass
        time.sleep(6)
    return {"ok": True, "status": ultimo, "aviso": "Sigue procesándose en segundo plano en Facebook."}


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
    graph_version: str = "",
) -> dict[str, Any]:
    """Flujo oficial Meta v27.0 en 3 fases: start -> rupload binario -> finish (graph.facebook.com)."""
    pid, ptok = _obtener_credenciales_pagina_fb(page_id=page_id, page_token=page_token)
    if not pid or not ptok:
        return {"ok": False, "error": "Faltan META_PAGE_ID / META_ACCESS_TOKEN (o permisos pages_show_list, pages_read_engagement, pages_manage_posts)."}

    if not mp4_bytes and mp4_path and os.path.isfile(mp4_path):
        with open(mp4_path, "rb") as fh:
            mp4_bytes = fh.read()
    if mp4_bytes:
        ok_mp4, msg_mp4 = _comprobar_mp4_valido_fb(mp4_bytes)
        if not ok_mp4:
            return {"ok": False, "error": msg_mp4}
    elif not video_url:
        return {"ok": False, "error": "Sin mp4_bytes, mp4_path ni video_url."}

    ver = (graph_version or _resolver_version()).lstrip("/")
    if not graph_version and meta_api is not None and hasattr(meta_api, "resolver_version_meta"):
        try:
            ver = meta_api.resolver_version_meta(META_IG_ID or pid, META_ACCESS_TOKEN or ptok) or ver
        except Exception:
            pass

    ultimo_err = ""
    for intento in range(max(1, reintentos)):
        try:
            r_start = requests.post(
                f"https://graph.facebook.com/{ver}/{pid}/video_reels",
                json={"upload_phase": "start", "access_token": ptok},
                timeout=25,
            )
            d_start = r_start.json() if "json" in (r_start.headers.get("content-type") or "").lower() else {"raw": r_start.text[:250]}
            if r_start.status_code != 200 or not isinstance(d_start, dict) or not d_start.get("video_id"):
                raise RuntimeError(f"Fase 1 start HTTP {r_start.status_code}: {str(d_start)[:240]}")

            video_id = str(d_start["video_id"])
            upload_url = str(d_start.get("upload_url") or f"https://rupload.facebook.com/video-upload/{ver}/{video_id}")
            if "rupload.facebook.com/video-upload/" in upload_url and f"/{ver}/" not in upload_url:
                upload_url = f"https://rupload.facebook.com/video-upload/{ver}/{video_id}"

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
                    headers={"Authorization": f"OAuth {ptok}", "file_url": video_url},
                    timeout=120,
                )
            d_up = r_up.json() if "json" in (r_up.headers.get("content-type") or "").lower() else {"raw": r_up.text[:250]}
            if r_up.status_code != 200 or (isinstance(d_up, dict) and d_up.get("error")):
                raise RuntimeError(f"Fase 2 upload HTTP {r_up.status_code}: {str(d_up)[:240]}")

            pay_fin: dict[str, Any] = {
                "upload_phase": "finish",
                "video_id": video_id,
                "video_state": video_state.upper(),
                "description": (caption or "")[:2200],
                "access_token": ptok,
            }
            if video_state.upper() == "SCHEDULED" and scheduled_unix_ts:
                pay_fin["scheduled_publish_time"] = int(scheduled_unix_ts)

            r_fin = requests.post(f"https://graph.facebook.com/{ver}/{pid}/video_reels", data=pay_fin, timeout=35)
            d_fin = r_fin.json() if "json" in (r_fin.headers.get("content-type") or "").lower() else {"raw": r_fin.text[:250]}
            if r_fin.status_code != 200 or (isinstance(d_fin, dict) and d_fin.get("error")):
                raise RuntimeError(f"Fase 3 finish HTTP {r_fin.status_code}: {str(d_fin)[:240]}")

            est = _esperar_procesamiento_reel_fb(video_id, ptok, ver) if esperar_estado else {"ok": True}
            if not est.get("ok"):
                raise RuntimeError(f"Meta rechazó Reel FB ({video_id}): {str(est.get('status'))[:240]}")
            st_obj = est.get("status")
            permalink = str((st_obj.get("permalink_url") if isinstance(st_obj, dict) else "") or "")
            if permalink.startswith("/"):
                permalink = f"https://www.facebook.com{permalink}"

            return {"ok": True, "video_id": video_id, "page_id": pid, "permalink": permalink, "aviso": est.get("aviso", "")}
        except Exception as exc:
            ultimo_err = str(exc)
            print(f"   [FB Reel intento {intento + 1}/{reintentos}] {ultimo_err[:200]}")
            if intento + 1 < reintentos:
                time.sleep(8 * (intento + 1))

    return {"ok": False, "error": ultimo_err or "Error desconocido publicando Reel FB."}