import os
import re
import io
import json
import math
import wave
import shutil
import random
import subprocess
import numpy as np
from PIL import Image
from curl_cffi import requests as cffi_requests
import requests
import cv2

import estudio_vivo as ev

def color_tunica_murcia(cofradia: str) -> tuple[str, str]:
    t = (cofradia or "").lower()
    if "sangre" in t or "colora" in t:
        return "huerta_encarnado", "deep crimson red Murcia nazarene tunic and tall capuz hood with satin sash"
    if "amparo" in t or "nicol" in t:
        return "huerta_azul", "royal blue Murcia nazarene tunic and capuz hood with cream linen sash"
    if "esperanza" in t or "pedro" in t:
        return "huerta_verde", "emerald green Murcia nazarene tunic and capuz hood"
    if "perd" in t or "antol" in t:
        return "huerta_malva", "magenta-mauve Murcia nazarene tunic and capuz hood"
    if "sepulcro" in t or "servitas" in t or "silencio" in t or "refugio" in t or "yacente" in t or "soledad" in t:
        return "huerta_negro", "solemn black velvet Murcia nazarene tunic and capuz hood"
    if "resucitado" in t or "blanco" in t:
        return "huerta_blanco", "ivory white Murcia nazarene tunic and capuz hood with gold trim"
    if "caridad" in t:
        return "huerta_corinto", "garnet burgundy Murcia nazarene tunic and capuz hood"
    if "fe" in t or "capuchin" in t:
        return "huerta_marron", "brown Franciscan Murcia nazarene tunic with hemp cord"
    return "huerta_morado", "deep purple Murcia nazarene tunic and capuz hood with white esparto belt"

def leer_escenario_huerta_sheet(ctx: dict, esc_id: str) -> tuple[int | None, dict | None]:
    try:
        sheets_svc = ctx["sheets_svc"]
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=ctx["SHEET_ID"], range="'Escenarios_Huerta_TV'!A2:I"
        ).execute()
        for idx, r in enumerate(res.get("values", [])):
            if r and (r[0] or "").strip() == esc_id:
                return idx + 2, {
                    "esc_id": r[0].strip(),
                    "nombre": r[1] if len(r) > 1 else "",
                    "imagen_id": r[2].strip() if len(r) > 2 else "",
                    "video_id": r[3].strip() if len(r) > 3 else "",
                    "color": r[4] if len(r) > 4 else "",
                    "aprobado": (r[7] if len(r) > 7 else "").strip().upper(),
                }
    except Exception:
        pass
    return None, None

def guardar_escenario_huerta_sheet(ctx: dict, fila: int | None, esc_id: str, nombre: str, img_id: str, vid_id: str, color_txt: str, aprobado: str = "SI"):
    from datetime import datetime
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    url_img = f"https://drive.google.com/file/d/{img_id}/view" if img_id else ""
    url_vid = f"https://drive.google.com/file/d/{vid_id}/view" if vid_id else ""
    vals = [[esc_id, nombre, img_id, vid_id, color_txt, ahora, url_img, aprobado, url_vid]]
    try:
        sheets_svc = ctx["sheets_svc"]
        if fila is not None:
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=ctx["SHEET_ID"], range=f"'Escenarios_Huerta_TV'!A{fila}:I{fila}",
                valueInputOption="USER_ENTERED", body={"values": vals},
            ).execute()
        else:
            sheets_svc.spreadsheets().values().append(
                spreadsheetId=ctx["SHEET_ID"], range="'Escenarios_Huerta_TV'!A:I",
                valueInputOption="USER_ENTERED", body={"values": vals},
            ).execute()
    except Exception as e:
        print(f"   [Aviso guardando Escenarios_Huerta_TV] {e}")

def obtener_o_generar_escenario_huerta_tv(ctx: dict, torre_pil: Image.Image | None, cofradia: str, tmp_dir: str, folder_id_cache: str) -> tuple[Image.Image | None, str]:
    esc_id, tunica_desc = color_tunica_murcia(cofradia)
    fila_c, cache = leer_escenario_huerta_sheet(ctx, esc_id)
    room_pil = None
    vid_path_out = ""

    if cache and cache.get("imagen_id") and cache.get("aprobado") != "RECHAZAR":
        b_img = ctx["descargar_drive_por_id"](cache["imagen_id"])
        if b_img:
            try:
                room_pil = ctx["bytes_a_imagen_pil"](b_img).convert("RGB").resize((1080, 1920), Image.Resampling.LANCZOS)
                print(f"   -> Escenario Casa de Huerta cacheado [{esc_id}] cargado.")
            except Exception:
                room_pil = None

    if room_pil is None:
        prompt_huerta = (
            "Photorealistic 35mm cinema still inside a traditional 19th-century Murcian orchard house (Casa de la Huerta Murciana) at twilight, vertical 9:16 composition. "
            "Whitewashed lime plaster walls, dark aged wooden ceiling beams, terracotta tile floor, woven esparto rug. "
            f"On a rustic carved wooden bench in the lower left foreground rests a {tunica_desc} neatly folded beside a brass processional candlestick with lit flickering wax candles, fresh red carnations, and orange blossom (azahar). "
            "In the upper right wall is an open wooden shuttered window with translucent lace curtains blowing gently, framing a clear view of Murcia Cathedral baroque stone bell tower against a deep dusk sky. "
            "Warm chiaroscuro candlelight, drifting translucent incense smoke, NO typewriters, NO computers, NO people, NO text."
        )
        print(f"   -> Creando escenario Casa de Huerta Murciana [{esc_id}]...")
        gen = ctx["generar_imagen_ia_gratis"](prompt_huerta, width=576, height=1024, seed=random.randint(1, 2_147_483_647))
        if gen is not None:
            room_pil = gen.resize((1080, 1920), Image.Resampling.LANCZOS)
            if torre_pil is not None:
                arr_r = np.array(room_pil).astype(np.float32)
                wy1, wx1, wy2, wx2 = 120, 560, 680, 1020
                ww, wh = wx2 - wx1, wy2 - wy1
                t_fit = torre_pil.convert("RGB").resize((ww, wh), Image.Resampling.LANCZOS)
                arr_t = cv2.GaussianBlur(np.array(t_fit), (3, 3), 0).astype(np.float32) * np.array([1.02, 0.92, 0.80], dtype=np.float32)
                roi = arr_r[wy1:wy2, wx1:wx2]
                gray = cv2.cvtColor(np.clip(roi, 0, 255).astype(np.uint8), cv2.COLOR_RGB2GRAY).astype(np.float32)
                sky = np.clip((gray - 105.0) / 55.0, 0.0, 1.0)
                mask = np.zeros((wh, ww), dtype=np.float32)
                cv2.rectangle(mask, (18, 18), (ww - 18, wh - 18), 1.0, -1)
                mask = cv2.GaussianBlur(mask * sky, (23, 23), 0)[:, :, None]
                if float(np.mean(mask)) > 0.05:
                    arr_r[wy1:wy2, wx1:wx2] = roi * (1.0 - mask) + arr_t * mask
                    room_pil = Image.fromarray(np.clip(arr_r, 0, 255).astype(np.uint8))

    vid_id = cache.get("video_id", "") if cache else ""
    if vid_id and not (cache and cache.get("aprobado") == "RECHAZAR"):
        b_vid = ctx["descargar_drive_por_id"](vid_id)
        if b_vid and len(b_vid) > 20_000:
            p_v = os.path.join(tmp_dir, "huerta_wan_cache.mp4")
            with open(p_v, "wb") as fv: fv.write(b_vid)
            vid_path_out = p_v

    if not vid_path_out and room_pil is not None and ctx["DRIVE_UPLOAD_URL"]:
        prompt_wan_h = (
            "Static tripod cinema camera inside traditional Murcian house. "
            "Candle flames flicker warmly and gently, sheer lace curtains sway softly in the evening breeze at the window, and wisps of incense smoke rise slowly. "
            "No camera movement, no people appearing, completely photorealistic."
        )
        wan_mp4 = ctx["llamar_hf_space_wan_i2v"](room_pil, prompt_wan_h, tmp_dir, esc_id)
        if wan_mp4 and os.path.exists(wan_mp4):
            vid_path_out = wan_mp4
            try:
                with open(wan_mp4, "rb") as fw:
                    up_v = ctx["subir_video_a_drive"](fw.read(), folder_id_cache, f"cache_huerta_{esc_id}.mp4")
                vid_id = up_v.get("id", "")
            except Exception:
                pass

    if room_pil is not None and (not cache or not cache.get("imagen_id") or cache.get("aprobado") == "RECHAZAR") and ctx["DRIVE_UPLOAD_URL"]:
        try:
            buf_j = io.BytesIO()
            room_pil.save(buf_j, format="JPEG", quality=92)
            up_i = ctx["subir_archivo_generico_a_drive"](buf_j.getvalue(), folder_id_cache, f"cache_huerta_{esc_id}.jpg", "image/jpeg")
            img_id_s = up_i.get("id", "")
            if img_id_s:
                guardar_escenario_huerta_sheet(ctx, fila_c, esc_id, f"Casa Huerta ({esc_id})", img_id_s, vid_id, tunica_desc, aprobado="SI")
        except Exception:
            pass

    return room_pil, vid_path_out

def descargar_torre_catedral_murcia() -> Image.Image | None:
    for tit in ev.TORRE_CATEDRAL_MURCIA_FILES:
        try:
            r = requests.get(
                "https://commons.wikimedia.org/w/api.php",
                params={"action": "query", "titles": tit, "prop": "imageinfo", "iiprop": "url", "iiurlwidth": 1024, "format": "json"},
                headers=ev.WIKIMEDIA_HEADERS, timeout=15,
            )
            if r.status_code == 200:
                pages = (r.json().get("query") or {}).get("pages") or {}
                for _, p in pages.items():
                    ii = (p.get("imageinfo") or [{}])[0]
                    u = ii.get("thumburl") or ii.get("url")
                    if u:
                        r_img = requests.get(u, headers=ev.WIKIMEDIA_HEADERS, timeout=20)
                        if r_img.status_code == 200 and len(r_img.content) > 5000:
                            return Image.open(io.BytesIO(r_img.content)).convert("RGB")
        except Exception:
            pass
    return None
