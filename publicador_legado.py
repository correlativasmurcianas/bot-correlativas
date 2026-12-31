from __future__ import annotations

import io
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

import facebook_mirror
import meta_api

META_ACCOUNT_ID = (os.environ.get("META_ACCOUNT_ID") or os.environ.get("META_IG_ID") or "").strip()
META_PAGE_ID = (os.environ.get("META_PAGE_ID") or os.environ.get("FB_PAGE_ID") or "").strip()
META_ACCESS_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()
RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))


def _normalizar_collabs(coll_str: str) -> list[str]:
    if not coll_str:
        return []
    out = []
    for c in re.split(r"[\s,;]+", str(coll_str)):
        u = re.sub(r"^@+", "", c).strip().lower()
        if re.match(r"^[a-z0-9._]{1,30}$", u) and u not in out:
            out.append(u)
    return out[:3]


def _meta_post(path: str, data: dict, ver: str) -> tuple[int, dict]:
    r = requests.post(meta_api.meta_url(path, ver), data=data, timeout=45)
    j = r.json() if r.text.strip().startswith("{") else {}
    return r.status_code, j


def _esperar_contenedor(cid: str, token: str, ver: str):
    for t in range(22):
        time.sleep(2.5 if t == 0 else 5.0)
        r = requests.get(
            meta_api.meta_url(cid, ver),
            params={"fields": "status_code,status", "access_token": token},
            timeout=15,
        )
        jr = r.json() if r.text.strip().startswith("{") else {}
        sc = str(jr.get("status_code") or "").upper()
        if sc in ("FINISHED", "PUBLISHED"):
            return
        if sc in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Meta rechazó contenedor {cid}: {sc} ({jr.get('status', '')})")
    raise RuntimeError(f"Timeout esperando contenedor Meta {cid}")


def _crear_contenedor_collabs_seguro(base_payload: dict, collabs: list[str], ver: str) -> str:
    path = f"{META_ACCOUNT_ID}/media"
    if not collabs:
        for intento in range(2):
            _, j = _meta_post(path, base_payload, ver)
            if j.get("id"):
                return str(j["id"])
            # Reintento ante error transitorio Meta v27.0 2207076
            if intento == 0 and "2207076" in str(j):
                time.sleep(6)
                continue
            raise RuntimeError(f"Error creando contenedor Meta: {j}")

    pay_all = dict(base_payload, collaborators=json.dumps(collabs))
    _, j_all = _meta_post(path, pay_all, ver)
    if j_all.get("id"):
        return str(j_all["id"])

    ok_collabs, last_id = [], ""
    if len(collabs) > 1:
        for u in collabs:
            _, j_u = _meta_post(path, dict(base_payload, collaborators=json.dumps([u])), ver)
            if j_u.get("id"):
                ok_collabs.append(u)
                last_id = str(j_u["id"])
        if len(ok_collabs) == 1 and last_id:
            return last_id
        if len(ok_collabs) > 1:
            _, j_g = _meta_post(path, dict(base_payload, collaborators=json.dumps(ok_collabs)), ver)
            if j_g.get("id"):
                return str(j_g["id"])

    _, j_sin = _meta_post(path, base_payload, ver)
    if not j_sin.get("id"):
        raise RuntimeError(f"Error creando contenedor Meta sin collabs: {j_sin}")
    return str(j_sin["id"])


def _descargar_video_drive(file_id: str, drive_svc=None) -> bytes:
    fid = (file_id or "").strip()
    if not fid:
        return b""
    if drive_svc is not None:
        try:
            with io.BytesIO() as fh:
                dl = MediaIoBaseDownload(fh, drive_svc.files().get_media(fileId=fid, supportsAllDrives=True))
                done = False
                while not done:
                    _, done = dl.next_chunk()
                data = fh.getvalue()
                if len(data) > 25_000:
                    return data
        except Exception as e:
            print(f"   [Aviso SA Drive {fid}] {str(e)[:120]}")
    s = cffi_requests.Session(impersonate="chrome")
    try:
        for u in (
            f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t",
            f"https://drive.google.com/uc?export=download&id={fid}",
        ):
            try:
                r = s.get(u, timeout=60)
                if r.status_code == 200 and len(r.content) > 25_000 and "text/html" not in (r.headers.get("content-type") or "").lower():
                    return r.content
            except Exception as e:
                print(f"   [publicador_legado L132] {type(e).__name__}: {str(e)[:60]}")
    finally:
        try:
            s.close()
        except Exception as e:
            print(f"   [publicador_legado L137] {type(e).__name__}: {str(e)[:60]}")
    return b""


def _publicar_ig(parsed, caption: str, coll_str: str, ver: str) -> str:
    collabs = _normalizar_collabs(coll_str)
    if isinstance(parsed, dict) and parsed.get("tipo") == "REEL":
        vid_id = str(parsed.get("videoFileId") or "")
        pay = {
            "media_type": "REELS",
            "video_url": f"https://drive.usercontent.google.com/download?id={vid_id}&export=download&confirm=t",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": META_ACCESS_TOKEN,
        }
        cid = _crear_contenedor_collabs_seguro(pay, collabs, ver)
        _esperar_contenedor(cid, META_ACCESS_TOKEN, ver)
    elif isinstance(parsed, list):
        cids = []
        for el in parsed:
            es_v = isinstance(el, dict) and el.get("tipo") == "VIDEO"
            fid = str(el.get("fileId") if es_v else el)
            pay_it = (
                {"media_type": "VIDEO", "video_url": f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t", "is_carousel_item": "true", "access_token": META_ACCESS_TOKEN}
                if es_v
                else {"image_url": f"https://lh3.googleusercontent.com/d/{fid}", "is_carousel_item": "true", "access_token": META_ACCESS_TOKEN}
            )
            _, j_it = _meta_post(f"{META_ACCOUNT_ID}/media", pay_it, ver)
            if not j_it.get("id"):
                raise RuntimeError(f"Error ítem carrusel {fid}: {j_it}")
            if es_v:
                _esperar_contenedor(str(j_it["id"]), META_ACCESS_TOKEN, ver)
            cids.append(str(j_it["id"]))
            time.sleep(0.8)
        cid = _crear_contenedor_collabs_seguro(
            {"media_type": "CAROUSEL", "children": ",".join(cids), "caption": caption, "access_token": META_ACCESS_TOKEN},
            collabs,
            ver,
        )
        _esperar_contenedor(cid, META_ACCESS_TOKEN, ver)
    else:
        raise RuntimeError("Formato no soportado para respaldo directo.")

    _, j_pub = _meta_post(f"{META_ACCOUNT_ID}/media_publish", {"creation_id": cid, "access_token": META_ACCESS_TOKEN}, ver)
    if not j_pub.get("id"):
        raise RuntimeError(f"Error media_publish Meta: {j_pub}")
    return str(j_pub["id"])


def _obtener_page_token(ver: str) -> str:
    if not META_PAGE_ID:
        return ""
    try:
        r = requests.get(
            meta_api.meta_url(META_PAGE_ID, ver),
            params={"fields": "access_token", "access_token": META_ACCESS_TOKEN},
            timeout=15,
        )
        return str((r.json() if r.text.strip().startswith("{") else {}).get("access_token") or META_ACCESS_TOKEN)
    except Exception:
        return META_ACCESS_TOKEN


def _publicar_fb_carrusel_o_reel(parsed, caption: str, ver: str, drive_svc=None) -> str:
    """Publica tanto carruseles/láminas como REELS 9:16 reales en tu Página espejo de Facebook."""
    if not META_PAGE_ID:
        return ""

    # NUEVO: soporte real de Reels 9:16 en Facebook
    if isinstance(parsed, dict) and str(parsed.get("tipo") or "").upper() == "REEL":
        vid_id = str(parsed.get("videoFileId") or "").strip()
        if not vid_id:
            return "FB_ERROR_FINAL: sin videoFileId"
        mp4_bytes = _descargar_video_drive(vid_id, drive_svc=drive_svc)
        if not mp4_bytes:
            return f"FB_ERROR: no se pudo descargar {vid_id} de Drive"
        res_fb = facebook_mirror.publicar_reel_facebook(
            caption=caption,
            mp4_bytes=mp4_bytes,
            page_id=META_PAGE_ID,
            graph_version=ver,
        )
        if res_fb.get("ok"):
            return f"FB_REEL_ID: {res_fb.get('video_id')}"
        return f"FB_ERROR: {str(res_fb.get('error') or '')[:140]}"

    # Láminas / carrusel (igual que antes, ahora devolviendo estado real)
    if isinstance(parsed, list):
        pt = _obtener_page_token(ver)
        fids = [str(x) for x in parsed if isinstance(x, str)][:10]
        if not fids:
            return ""
        att = []
        for fid in fids:
            _, jf = _meta_post(
                f"{META_PAGE_ID}/photos",
                {"url": f"https://lh3.googleusercontent.com/d/{fid}", "published": "false", "access_token": pt},
                ver,
            )
            if jf.get("id"):
                att.append({"media_fbid": jf["id"]})
        if att:
            rf = requests.post(
                meta_api.meta_url(f"{META_PAGE_ID}/feed", ver),
                json={"message": caption, "published": True, "attached_media": att, "access_token": pt},
                timeout=30,
            )
            if rf.status_code == 200 and rf.text.strip().startswith("{") and rf.json().get("id"):
                return f"FB_POST_ID: {rf.json()['id']}"
            return f"FB_ERROR: HTTP {rf.status_code} {rf.text[:100]}"
    return ""


def _mezclar_col_m(nuevo: str, previo: str) -> str:
    prev_limpio = re.sub(r"FB_(?:ERROR(?:_1|_FINAL)?|REEL_ID|POST_ID):[^|]*\|?\s*", "", str(previo or "")).strip()
    if prev_limpio:
        return f"{nuevo} | {prev_limpio}"[:300]
    return nuevo[:300]


def _construir_servicios_google():
    if not (SA_KEY_RAW and SHEET_ID):
        return None, None
    creds = service_account.Credentials.from_service_account_info(
        json.loads(SA_KEY_RAW),
        scopes=["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.readonly"],
    )
    return build("sheets", "v4", credentials=creds, cache_discovery=False), build("drive", "v3", credentials=creds, cache_discovery=False)


def espejo_fb_reels_pendientes(sheets_svc, drive_svc, sheet_id: str, ahora_es: datetime, max_por_run: int = 2) -> int:
    """
    Espeja en Facebook TODOS los Reels publicados en IG (por Code.gs o Python) en las últimas 72h
    cuya columna M (Resultado_FB) aún no tenga FB_REEL_ID.
    """
    if not (META_PAGE_ID and META_ACCESS_TOKEN and sheets_svc):
        print("-> [Espejo FB Reels] Omitido (falta META_PAGE_ID / META_ACCESS_TOKEN / sheets_svc).")
        return 0

    ver = meta_api.resolver_version_meta(META_ACCOUNT_ID or META_PAGE_ID, META_ACCESS_TOKEN, sheets_svc, sheet_id)
    rows = sheets_svc.spreadsheets().values().get(
        spreadsheetId=sheet_id, range="'Programadas_IG'!A2:M"
    ).execute().get("values", [])

    espejados = 0
    for fila_num, r in enumerate(rows, start=2):
        if espejados >= max_por_run:
            break
        est = str(r[8] if len(r) > 8 else "").strip().upper()
        if est not in ("PUBLICADO", "PUBLICADO_DIRECTO"):
            continue
        raw_j = str(r[6] if len(r) > 6 else "")
        if '"REEL"' not in raw_j.upper():
            continue
        prev_m = str(r[12] if len(r) > 12 else "").strip()
        if "FB_REEL_ID:" in prev_m or "FB_ERROR_FINAL:" in prev_m or "FB_SKIP:" in prev_m:
            continue

        iso_s = str(r[4] if len(r) > 4 else "").strip()
        if not iso_s:
            continue
        try:
            dt_prog = datetime.fromisoformat(iso_s.replace("Z", "+00:00"))
            dt_prog = dt_prog.astimezone(TZ_ES) if dt_prog.tzinfo else dt_prog.replace(tzinfo=TZ_ES)
        except Exception:
            continue
        # Seguridad: solo Reels de las últimas 72h (jamás inundar Facebook con histórico antiguo)
        edad_h = (ahora_es - dt_prog).total_seconds() / 3600.0
        if edad_h < -0.5 or edad_h > 72.0:
            continue

        try:
            parsed = json.loads(raw_j)
            caption = str(r[7] if len(r) > 7 else "")
            res_str = _publicar_fb_carrusel_o_reel(parsed, caption, ver, drive_svc=drive_svc)
            if not res_str:
                continue
            # Control de reintentos (máximo 2 intentos por Reel)
            if res_str.startswith("FB_ERROR:"):
                if "FB_ERROR_1:" in prev_m:
                    res_str = res_str.replace("FB_ERROR:", "FB_ERROR_FINAL:", 1)
                else:
                    res_str = res_str.replace("FB_ERROR:", "FB_ERROR_1:", 1)
            else:
                espejados += 1
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=f"'Programadas_IG'!M{fila_num}",
                valueInputOption="RAW",
                body={"values": [[_mezclar_col_m(res_str, prev_m)]]},
            ).execute()
            print(f"   -> [Espejo FB Fila {fila_num}] {res_str[:120]}")
        except Exception as exc:
            print(f"   [Aviso Espejo FB Fila {fila_num}] {str(exc)[:140]}")
    return espejados


def publicar_vencidas_si_fallo_apps_script(sheets_svc, sheet_id: str, ahora_es: datetime, tz_es, drive_svc=None) -> int:
    if not (META_ACCOUNT_ID and META_ACCESS_TOKEN and sheets_svc):
        return 0
    if drive_svc is None and SA_KEY_RAW:
        try:
            _, drive_svc = _construir_servicios_google()
        except Exception:
            drive_svc = None

    ver = meta_api.resolver_version_meta(META_ACCOUNT_ID, META_ACCESS_TOKEN, sheets_svc, sheet_id)
    rows = sheets_svc.spreadsheets().values().get(
        spreadsheetId=sheet_id, range="'Programadas_IG'!A2:M"
    ).execute().get("values", [])

    publicadas = 0
    for fila_num, r in enumerate(rows, start=2):
        est = str(r[8] if len(r) > 8 else "").strip().upper()
        if est not in ("PROGRAMADO", "REINTENTO_1", "REINTENTO_2", "ERROR"):
            continue
        raw_j = str(r[6] if len(r) > 6 else "")
        if '"STORY"' in raw_j.upper():
            continue
        iso_s = str(r[4] if len(r) > 4 else "").strip()
        if not iso_s:
            continue
        try:
            dt_prog = datetime.fromisoformat(iso_s.replace("Z", "+00:00"))
            dt_prog = dt_prog.astimezone(tz_es) if dt_prog.tzinfo else dt_prog.replace(tzinfo=tz_es)
        except Exception:
            continue
        if (ahora_es - dt_prog).total_seconds() < 7200:
            continue

        try:
            parsed = json.loads(raw_j)
            caption = str(r[7] if len(r) > 7 else "")
            coll = str(r[10] if len(r) > 10 else "")
            prev_m = str(r[12] if len(r) > 12 else "")
            try:
                ig_id = _publicar_ig(parsed, caption, coll, ver)
            except Exception as e_v:
                if meta_api.es_error_version_obsoleta({"error": {"message": str(e_v)}}):
                    ver = meta_api.resolver_version_meta(META_ACCOUNT_ID, META_ACCESS_TOKEN, sheets_svc, sheet_id, forzar_probe=True)
                    ig_id = _publicar_ig(parsed, caption, coll, ver)
                else:
                    raise

            fb_res = ""
            try:
                fb_res = _publicar_fb_carrusel_o_reel(parsed, caption, ver, drive_svc=drive_svc)
            except Exception as e_fb:
                fb_res = f"FB_ERROR_1: {str(e_fb)[:120]}"

            sheets_svc.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=f"'Programadas_IG'!I{fila_num}:J{fila_num}",
                valueInputOption="RAW",
                body={"values": [["PUBLICADO", f"ID: {ig_id}"]]},
            ).execute()
            if fb_res:
                sheets_svc.spreadsheets().values().update(
                    spreadsheetId=sheet_id,
                    range=f"'Programadas_IG'!M{fila_num}",
                    valueInputOption="RAW",
                    body={"values": [[_mezclar_col_m(fb_res, prev_m)]]},
                ).execute()
            publicadas += 1
            print(f"   ✓ [Respaldo Meta Python ({ver})] Fila {fila_num} IG:{ig_id} | {fb_res}")
        except Exception as err:
            print(f"   [Aviso Respaldo Meta fila {fila_num}] {err}")

    return publicadas


if __name__ == "__main__":
    if "--solo-espejo-fb-reels" in sys.argv:
        s_svc, d_svc = _construir_servicios_google()
        n = espejo_fb_reels_pendientes(s_svc, d_svc, SHEET_ID, datetime.now(TZ_ES))
        print(f"-> Espejo FB Reels finalizado: {n} Reel(s) publicados en Facebook.")