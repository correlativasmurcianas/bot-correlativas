import json
import os
import re
import time
from datetime import datetime

import requests

import meta_api

META_ACCOUNT_ID = (os.environ.get("META_ACCOUNT_ID") or os.environ.get("META_IG_ID") or "").strip()
META_PAGE_ID = os.environ.get("META_PAGE_ID", "").strip()
META_ACCESS_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()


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
    r = requests.post(meta_api.meta_url(path, ver), data=data, timeout=40)
    j = r.json() if r.text.strip().startswith("{") else {}
    return r.status_code, j


def _esperar_contenedor(cid: str, token: str, ver: str):
    for t in range(20):
        time.sleep(2.5 if t == 0 else 5.0)
        r = requests.get(
            meta_api.meta_url(cid, ver),
            params={"fields": "status_code", "access_token": token},
            timeout=15,
        )
        sc = str((r.json() if r.text.strip().startswith("{") else {}).get("status_code") or "").upper()
        if sc in ("FINISHED", "PUBLISHED"):
            return
        if sc in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Meta rechazó contenedor {cid}: {sc}")
    raise RuntimeError(f"Timeout esperando contenedor Meta {cid}")


def _crear_contenedor_collabs_seguro(base_payload: dict, collabs: list[str], ver: str) -> str:
    path = f"{META_ACCOUNT_ID}/media"
    if not collabs:
        _, j = _meta_post(path, base_payload, ver)
        if not j.get("id"):
            raise RuntimeError(f"Error creando contenedor Meta: {j}")
        return str(j["id"])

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
                {
                    "media_type": "VIDEO",
                    "video_url": f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t",
                    "is_carousel_item": "true",
                    "access_token": META_ACCESS_TOKEN,
                }
                if es_v
                else {
                    "image_url": f"https://lh3.googleusercontent.com/d/{fid}",
                    "is_carousel_item": "true",
                    "access_token": META_ACCESS_TOKEN,
                }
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


def _publicar_fb_carrusel(parsed, caption: str, ver: str):
    if not META_PAGE_ID or not isinstance(parsed, list):
        return
    pt = _obtener_page_token(ver)
    fids = [str(x) for x in parsed if isinstance(x, str)][:10]
    if not fids:
        return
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
        requests.post(
            meta_api.meta_url(f"{META_PAGE_ID}/feed", ver),
            json={"message": caption, "published": True, "attached_media": att, "access_token": pt},
            timeout=30,
        )


def publicar_vencidas_si_fallo_apps_script(sheets_svc, sheet_id: str, ahora_es: datetime, tz_es) -> int:
    """Si Code.gs dejó alguna publicación vencida >2h durante LEGADO_ACTIVO, la publica directo por Python."""
    if not (META_ACCOUNT_ID and META_ACCESS_TOKEN and sheets_svc):
        return 0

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
            try:
                ig_id = _publicar_ig(parsed, caption, coll, ver)
            except Exception as e_v:
                if meta_api.es_error_version_obsoleta({"error": {"message": str(e_v)}}):
                    ver = meta_api.resolver_version_meta(META_ACCOUNT_ID, META_ACCESS_TOKEN, sheets_svc, sheet_id, forzar_probe=True)
                    ig_id = _publicar_ig(parsed, caption, coll, ver)
                else:
                    raise

            try:
                _publicar_fb_carrusel(parsed, caption, ver)
            except Exception:
                pass

            sheets_svc.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=f"'Programadas_IG'!I{fila_num}:J{fila_num}",
                valueInputOption="RAW",
                body={"values": [["PUBLICADO", f"ID: {ig_id}"]]},
            ).execute()
            publicadas += 1
            print(f"   ✓ [Respaldo Meta Python ({ver})] Fila {fila_num} publicada (IG ID: {ig_id})")
        except Exception as err:
            print(f"   [Aviso Respaldo Meta fila {fila_num}] {err}")

    return publicadas
