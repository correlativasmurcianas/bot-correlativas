"""Publicador oficial de Facebook Reels en 3 fases y primer comentario (Meta Graph API v27.0).

Blindado para repositorio público y producción:
- 100% stdlib + `ecosistema_contratos` (cero `requests`, cero `Any`, cero `# type: ignore`).
- Allowlist estricta de hosts Meta (`graph.facebook.com`, `graph-video.facebook.com`,
  `rupload.facebook.com`) + `abrir_url_segura(..., verificar_dns=True, permitir_redirects=False)`.
- Control de tamaño ANTES de leer `mp4_path` a memoria (anti-OOM) y validación real
  vía `ffprobe` sin copiar el fichero cuando ya está en disco.
- Anti header-injection en `file_url` y validación de `scheduled_unix_ts`.
- Incluye `publicar_primer_comentario_facebook(...)` para colocar enlaces `ARCHIVO` / UTM
  en el primer comentario sin penalizar el alcance orgánico del cuerpo principal.
- Redacción automática de tokens y secretos en logs y respuestas de error.
- 100% retrocompatible con `publicador_legado.py` y `fb_publicador_aprobado.py`.

Compatible con Python 3.12+, Astral ty 1.0, ruff y tests_sistema.py.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from ecosistema_contratos import (
    META_GRAPH_VERSION,
    abrir_url_segura,
    redactar_secretos,
    url_publica_segura,
)

_META_API_HOSTS: frozenset[str] = frozenset(
    {
        "graph.facebook.com",
        "graph-video.facebook.com",
        "rupload.facebook.com",
    }
)
_MAX_RESP_BYTES = 1_000_000
_MAX_MP4_BYTES = 950 * 1024 * 1024
_MIN_MP4_BYTES = 25_000
_MIN_SCHEDULE_LEAD_S = 600


def _resolver_version() -> str:
    env_v = os.environ.get("META_GRAPH_VERSION", META_GRAPH_VERSION).strip().lstrip("/")
    if re.fullmatch(r"v\d+\.\d+", env_v):
        return env_v
    return META_GRAPH_VERSION


def _es_url_meta_permitida(url: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(url.strip())
    except ValueError:
        return False
    return (
        parsed.scheme.lower() == "https"
        and (parsed.hostname or "").lower() in _META_API_HOSTS
        and url_publica_segura(url, verificar_dns=False)
    )


def _http_meta_seguro(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    timeout_s: float = 30.0,
) -> tuple[int, dict[str, object]]:
    if not _es_url_meta_permitida(url):
        return 0, {"error": {"message": "URL fuera de allowlist Meta HTTPS."}}
    hdrs = {"Accept": "application/json", "User-Agent": "LasCorrelativas-FBMirror/2.1"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)  # noqa: S310
    try:
        with abrir_url_segura(
            req,
            timeout_s=timeout_s,
            verificar_dns=True,
            permitir_redirects=False,
        ) as resp:
            status = int(getattr(resp, "status", 200))
            raw = resp.read(_MAX_RESP_BYTES).decode("utf-8", errors="replace")
            if raw.strip().startswith("{"):
                dec: object = json.loads(raw)
                body = {str(k): v for k, v in dec.items()} if isinstance(dec, dict) else {"raw": redactar_secretos(raw[:240])}
                return status, body
            return status, {"raw": redactar_secretos(raw[:240])}
    except urllib.error.HTTPError as exc:
        try:
            raw_err = exc.read(65536).decode("utf-8", errors="replace")
        except OSError:
            raw_err = ""
        try:
            dec_e: object = json.loads(raw_err)
            body_e = (
                {str(k): v for k, v in dec_e.items()}
                if isinstance(dec_e, dict)
                else {"error": {"message": redactar_secretos(raw_err[:240])}}
            )
            return int(exc.code), body_e
        except json.JSONDecodeError:
            return int(exc.code), {"error": {"message": redactar_secretos(raw_err[:240])}}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc_net:
        return 0, {"error": {"message": redactar_secretos(str(exc_net)[:240])}}


def _resolver_version_con_meta_api(pid: str, tok: str, graph_version: str) -> str:
    ver = graph_version.strip().lstrip("/") if graph_version else _resolver_version()
    if graph_version or importlib.util.find_spec("meta_api") is None:
        return ver
    try:
        meta_mod = importlib.import_module("meta_api")
        fn = getattr(meta_mod, "resolver_version_meta", None)
        ig_id = (os.environ.get("META_IG_ID") or os.environ.get("META_ACCOUNT_ID") or pid).strip()
        seed = (os.environ.get("META_ACCESS_TOKEN") or tok).strip()
        if callable(fn):
            res = fn(ig_id, seed)
            if isinstance(res, str) and re.fullmatch(r"v\d+\.\d+", res.strip()):
                return res.strip()
    except Exception as exc:
        print(f"   [FB Mirror meta_api] Usando versión {ver}: {redactar_secretos(str(exc))[:100]}")
    return ver


def _obtener_credenciales_pagina_fb(
    page_id: str = "",
    page_token: str = "",
    user_token: str = "",
    ig_user_id: str = "",
) -> tuple[str, str]:
    """Resuelve Page ID y Page Token desde env, /{page_id} o /me/accounts (v27.0)."""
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

    tok_seed = (user_token or os.environ.get("META_ACCESS_TOKEN", "") or ptok).strip()
    ig_target = (
        ig_user_id
        or os.environ.get("META_IG_ID", "")
        or os.environ.get("META_ACCOUNT_ID", "")
    ).strip()
    ver = _resolver_version()
    if not tok_seed:
        return pid, ptok

    if pid:
        qs_p = urllib.parse.urlencode({"fields": "access_token", "access_token": tok_seed})
        st_p, jp = _http_meta_seguro(
            f"https://graph.facebook.com/{ver}/{urllib.parse.quote(pid, safe='')}?{qs_p}",
            timeout_s=15.0,
        )
        if st_p == 200 and isinstance(jp.get("access_token"), str):
            return pid, str(jp["access_token"])

    qs_a = urllib.parse.urlencode(
        {"fields": "id,name,access_token,instagram_business_account", "limit": "25", "access_token": tok_seed}
    )
    st_a, jr = _http_meta_seguro(f"https://graph.facebook.com/{ver}/me/accounts?{qs_a}", timeout_s=15.0)
    if st_a == 200:
        data = jr.get("data")
        paginas = [pg for pg in data if isinstance(pg, dict) and pg.get("access_token")] if isinstance(data, list) else []
        for pg in paginas:
            if pid and str(pg.get("id") or "") == pid:
                return pid, str(pg["access_token"])
            iba = pg.get("instagram_business_account")
            if ig_target and isinstance(iba, dict) and str(iba.get("id") or "") == ig_target:
                return str(pg["id"]), str(pg["access_token"])
        for pg in paginas:
            nom = str(pg.get("name") or "").lower()
            if "correlativa" in nom or "murcia" in nom:
                return str(pg["id"]), str(pg["access_token"])
        if len(paginas) == 1:
            return str(paginas[0]["id"]), str(paginas[0]["access_token"])

    # Si tok_seed ya es un Page Token directo, /me devuelve 'category'.
    qs_me = urllib.parse.urlencode({"fields": "id,name,category", "access_token": tok_seed})
    st_m, jm = _http_meta_seguro(f"https://graph.facebook.com/{ver}/me?{qs_me}", timeout_s=15.0)
    if st_m == 200 and jm.get("id") and jm.get("category"):
        return str(jm["id"]), tok_seed

    return pid, (tok_seed if pid else ptok)


def _validar_mp4_con_ffprobe(ruta_archivo: str) -> tuple[bool, str]:
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        return True, "OK"
    try:
        pr = subprocess.run(
            [
                ffprobe_bin,
                "-v", "error",
                "-show_entries", "format=duration:stream=codec_type,codec_name,width,height",
                "-of", "json",
                ruta_archivo,
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        if pr.returncode != 0:
            return False, "ffprobe no pudo leer el contenedor MP4."
        dec: object = json.loads(pr.stdout or "{}")
        if not isinstance(dec, dict):
            return False, "Metadatos ffprobe inválidos."
        fmt = dec.get("format")
        dur_raw = fmt.get("duration") if isinstance(fmt, dict) else 0
        try:
            dur = float(str(dur_raw or 0))
        except ValueError:
            dur = 0.0
        if dur > 0 and (dur < 3.0 or dur > 90.0):
            return False, f"Duración fuera del rango de Facebook Reels (3-90s): {dur:.1f}s"

        streams = dec.get("streams")
        tiene_video = False
        ancho = 0
        if isinstance(streams, list):
            for st in streams:
                if isinstance(st, dict) and str(st.get("codec_type") or "") == "video":
                    tiene_video = True
                    rw = st.get("width")
                    ancho = int(rw) if isinstance(rw, (int, float)) else 0
                    break
        if not tiene_video:
            return False, "El MP4 no contiene pista de vídeo."
        if 0 < ancho < 540:
            return False, f"Resolución horizontal insuficiente para Reels ({ancho}px < 540px)."
    except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError, ValueError):
        return False, "Error validando calidad técnica del MP4 con ffprobe."
    return True, "OK"


def _comprobar_mp4_valido_fb(mp4_bytes: bytes) -> tuple[bool, str]:
    if not mp4_bytes or len(mp4_bytes) < _MIN_MP4_BYTES:
        return False, "MP4 vacío o demasiado pequeño (<25KB)."
    if len(mp4_bytes) > _MAX_MP4_BYTES:
        return False, "MP4 supera el límite seguro de 950MB."
    if not shutil.which("ffprobe"):
        return True, "OK"

    p_tmp = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
            tf.write(mp4_bytes)
            p_tmp = tf.name
        return _validar_mp4_con_ffprobe(p_tmp)
    except OSError:
        return False, "No se pudo crear archivo temporal para validar MP4."
    finally:
        if p_tmp:
            Path(p_tmp).unlink(missing_ok=True)


def _esperar_procesamiento_reel_fb(
    video_id: str,
    page_token: str,
    ver: str,
    max_espera_s: int = 120,
) -> dict[str, object]:
    t0 = time.time()
    ultimo: dict[str, object] = {}
    vid_enc = urllib.parse.quote(video_id, safe="")
    while (time.time() - t0) < max_espera_s:
        qs = urllib.parse.urlencode({"fields": "status,permalink_url", "access_token": page_token})
        st_code, d = _http_meta_seguro(f"https://graph.facebook.com/{ver}/{vid_enc}?{qs}", timeout_s=15.0)
        if st_code == 200:
            ultimo = d
            st = d.get("status")
            st_d = st if isinstance(st, dict) else {}
            v_stat = str(st_d.get("video_status") or "").lower()
            pub_obj = st_d.get("publishing_phase")
            pub_ph = str(pub_obj.get("status") or "").lower() if isinstance(pub_obj, dict) else ""
            proc_obj = st_d.get("processing_phase")
            proc_ph = str(proc_obj.get("status") or "").lower() if isinstance(proc_obj, dict) else ""
            if v_stat == "error" or pub_ph == "error" or proc_ph == "error":
                return {"ok": False, "status": d}
            if pub_ph == "complete" or d.get("permalink_url"):
                return {"ok": True, "status": d}
        time.sleep(6)
    return {"ok": True, "status": ultimo, "aviso": "Sigue procesándose en segundo plano en Facebook."}


def publicar_primer_comentario_facebook(
    target_id: str,
    mensaje: str,
    *,
    page_id: str = "",
    page_token: str = "",
    graph_version: str = "",
) -> dict[str, object]:
    """Publica un primer comentario (ej. enlace ARCHIVO/UTM) sin penalizar alcance del post."""
    tid = str(target_id or "").strip()
    txt = str(mensaje or "").strip()
    if not tid or not re.fullmatch(r"[0-9_]+", tid):
        return {"ok": False, "error": "target_id de Facebook inválido para comentario."}
    if not txt:
        return {"ok": False, "error": "Mensaje de primer comentario vacío."}

    pid, ptok = _obtener_credenciales_pagina_fb(page_id=page_id, page_token=page_token)
    if not ptok:
        return {"ok": False, "error": "Falta Page Token de Facebook para comentar."}

    ver = _resolver_version_con_meta_api(pid, ptok, graph_version)
    tid_enc = urllib.parse.quote(tid, safe="")
    payload = urllib.parse.urlencode({"message": txt[:2000], "access_token": ptok}).encode("utf-8")
    st_c, body_c = _http_meta_seguro(
        f"https://graph.facebook.com/{ver}/{tid_enc}/comments",
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data=payload,
        timeout_s=20.0,
    )
    if st_c == 200 and isinstance(body_c.get("id"), str):
        return {"ok": True, "comment_id": str(body_c["id"])}
    return {"ok": False, "error": f"HTTP {st_c}: {redactar_secretos(str(body_c))[:200]}"}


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
) -> dict[str, object]:
    """Flujo oficial Meta v27.0 en 3 fases: start -> rupload -> finish."""
    pid, ptok = _obtener_credenciales_pagina_fb(page_id=page_id, page_token=page_token)
    if not pid or not ptok:
        return {
            "ok": False,
            "error": (
                "Faltan META_PAGE_ID / META_ACCESS_TOKEN "
                "(permisos: pages_show_list, pages_read_engagement, pages_manage_posts)."
            ),
        }

    estado_fin = video_state.strip().upper()
    if estado_fin == "SCHEDULED":
        ahora_unix = int(time.time())
        if not scheduled_unix_ts or int(scheduled_unix_ts) < ahora_unix + _MIN_SCHEDULE_LEAD_S:
            return {
                "ok": False,
                "error": f"scheduled_unix_ts debe ser >= ahora + {_MIN_SCHEDULE_LEAD_S}s para SCHEDULED.",
            }

    if not mp4_bytes and mp4_path and os.path.isfile(mp4_path):
        try:
            tam_disco = os.path.getsize(mp4_path)
        except OSError:
            return {"ok": False, "error": "No se pudo leer el tamaño de mp4_path."}
        if tam_disco < _MIN_MP4_BYTES:
            return {"ok": False, "error": "MP4 en disco demasiado pequeño (<25KB)."}
        if tam_disco > _MAX_MP4_BYTES:
            return {"ok": False, "error": "MP4 en disco supera el límite seguro de 950MB."}
        ok_disco, msg_disco = _validar_mp4_con_ffprobe(mp4_path)
        if not ok_disco:
            return {"ok": False, "error": msg_disco}
        with open(mp4_path, "rb") as fh:
            mp4_bytes = fh.read()
    elif mp4_bytes:
        ok_mp4, msg_mp4 = _comprobar_mp4_valido_fb(mp4_bytes)
        if not ok_mp4:
            return {"ok": False, "error": msg_mp4}
    elif not video_url:
        return {"ok": False, "error": "Sin mp4_bytes, mp4_path ni video_url."}
    else:
        video_url = video_url.strip()
        if any(ch in video_url for ch in ("\r", "\n", "\x00")) or not url_publica_segura(video_url, verificar_dns=True):
            return {"ok": False, "error": "video_url inválida o bloqueada por política SSRF/DNS."}

    ver = _resolver_version_con_meta_api(pid, ptok, graph_version)
    pid_enc = urllib.parse.quote(pid, safe="")
    ultimo_err = ""

    for intento in range(max(1, reintentos)):
        try:
            # Fase 1: start
            st_s, d_start = _http_meta_seguro(
                f"https://graph.facebook.com/{ver}/{pid_enc}/video_reels",
                method="POST",
                headers={"Content-Type": "application/json"},
                data=json.dumps({"upload_phase": "start", "access_token": ptok}).encode("utf-8"),
                timeout_s=25.0,
            )
            video_id = str(d_start.get("video_id") or "").strip()
            if st_s != 200 or not video_id or not re.fullmatch(r"\d+", video_id):
                raise RuntimeError(f"Fase 1 start HTTP {st_s}: {redactar_secretos(str(d_start))[:220]}")

            raw_upload = str(
                d_start.get("upload_url")
                or f"https://rupload.facebook.com/video-upload/{ver}/{video_id}"
            ).strip()
            if "rupload.facebook.com/video-upload/" in raw_upload and f"/{ver}/" not in raw_upload:
                raw_upload = f"https://rupload.facebook.com/video-upload/{ver}/{video_id}"
            if not _es_url_meta_permitida(raw_upload):
                raise RuntimeError("Fase 1 devolvió upload_url fuera de allowlist Meta.")

            # Fase 2: upload binario o file_url
            if mp4_bytes:
                st_u, d_up = _http_meta_seguro(
                    raw_upload,
                    method="POST",
                    headers={
                        "Authorization": f"OAuth {ptok}",
                        "offset": "0",
                        "file_size": str(len(mp4_bytes)),
                        "Content-Type": "application/octet-stream",
                    },
                    data=mp4_bytes,
                    timeout_s=180.0,
                )
            else:
                st_u, d_up = _http_meta_seguro(
                    raw_upload,
                    method="POST",
                    headers={
                        "Authorization": f"OAuth {ptok}",
                        "file_url": video_url,
                    },
                    timeout_s=120.0,
                )
            if st_u != 200 or d_up.get("error"):
                raise RuntimeError(f"Fase 2 upload HTTP {st_u}: {redactar_secretos(str(d_up))[:220]}")

            # Fase 3: finish
            pay_fin: dict[str, str] = {
                "upload_phase": "finish",
                "video_id": video_id,
                "video_state": estado_fin,
                "description": (caption or "")[:2200],
                "access_token": ptok,
            }
            if estado_fin == "SCHEDULED" and scheduled_unix_ts:
                pay_fin["scheduled_publish_time"] = str(int(scheduled_unix_ts))

            st_f, d_fin = _http_meta_seguro(
                f"https://graph.facebook.com/{ver}/{pid_enc}/video_reels",
                method="POST",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                data=urllib.parse.urlencode(pay_fin).encode("utf-8"),
                timeout_s=35.0,
            )
            if st_f != 200 or d_fin.get("error"):
                raise RuntimeError(f"Fase 3 finish HTTP {st_f}: {redactar_secretos(str(d_fin))[:220]}")

            est = _esperar_procesamiento_reel_fb(video_id, ptok, ver) if esperar_estado else {"ok": True}
            if not bool(est.get("ok")):
                raise RuntimeError(f"Meta rechazó Reel FB ({video_id}): {redactar_secretos(str(est.get('status')))[:220]}")
            st_obj = est.get("status")
            permalink = str((st_obj.get("permalink_url") if isinstance(st_obj, dict) else "") or "")
            if permalink.startswith("/"):
                permalink = f"https://www.facebook.com{permalink}"

            return {
                "ok": True,
                "video_id": video_id,
                "page_id": pid,
                "permalink": permalink,
                "aviso": str(est.get("aviso") or ""),
            }
        except Exception as exc:
            ultimo_err = redactar_secretos(str(exc))
            print(f"   [FB Reel intento {intento + 1}/{reintentos}] {ultimo_err[:200]}")
            if intento + 1 < reintentos:
                time.sleep(8 * (intento + 1))

    return {"ok": False, "error": ultimo_err or "Error desconocido publicando Reel FB."}