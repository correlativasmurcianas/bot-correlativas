import os
import re
import io
import json
import math
import wave
import shutil
import random
import base64
import urllib.parse
import subprocess
import numpy as np
from datetime import datetime
from PIL import Image
import requests
from curl_cffi import requests as cffi_requests
import cv2

import estudio_vivo as ev


def color_tunica_murcia(cofradia: str) -> tuple[str, str]:
    t = (cofradia or "").lower()
    if "sangre" in t or "colora" in t:
        return "huerta_encarnado", "deep crimson red Murcia nazarene tunic with wide short pleated skirt (enagüilla), tall pointed capuz hood, and satin senojil sash"
    if "amparo" in t or "nicol" in t:
        return "huerta_azul", "royal blue Murcia nazarene tunic, tall pointed capuz hood, and cream linen sash"
    if "esperanza" in t or "pedro" in t:
        return "huerta_verde", "emerald green Murcia nazarene tunic and tall pointed capuz hood"
    if "perd" in t or "antol" in t:
        return "huerta_malva", "magenta-mauve Murcia nazarene tunic and tall pointed capuz hood"
    if "sepulcro" in t or "servitas" in t or "silencio" in t or "refugio" in t or "yacente" in t or "soledad" in t:
        return "huerta_negro", "solemn black velvet Murcia nazarene tunic and tall pointed capuz hood"
    if "resucitado" in t or "blanco" in t:
        return "huerta_blanco", "ivory white Murcia nazarene tunic and tall pointed capuz hood with gold trim"
    if "caridad" in t:
        return "huerta_corinto", "garnet burgundy Murcia nazarene tunic and tall pointed capuz hood"
    if "fe" in t or "capuchin" in t:
        return "huerta_marron", "brown Franciscan Murcia nazarene tunic with hemp cord"
    return "huerta_morado", "deep purple Murcia nazarene tunic with enagüilla pleat, tall capuz hood, and white esparto belt"


def _iluminacion_huerta_por_epoca(anio: int) -> tuple[str, str]:
    if anio <= 1875:
        return "ep19", "19th-century brass oil lamps and tall beeswax candles casting warm amber candlelight"
    if anio <= 1935:
        return "ep20a", "early-1900s vintage brass candlesticks and warm amber filament lantern glow at dusk"
    if anio <= 1979:
        return "ep20b", "mid-20th-century warm tungsten wall lantern and brass processional cirios at twilight"
    return "ep21", "warm evening twilight glow with traditional tall beeswax candles and solemn chiaroscuro"


def _asegurar_pestana_escenarios(ctx: dict):
    try:
        sheets_svc = ctx["sheets_svc"]
        meta = sheets_svc.spreadsheets().get(spreadsheetId=ctx["SHEET_ID"]).execute()
        existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
        if "Escenarios_Huerta_TV" not in existentes:
            sheets_svc.spreadsheets().batchUpdate(
                spreadsheetId=ctx["SHEET_ID"],
                body={"requests": [{"addSheet": {"properties": {"title": "Escenarios_Huerta_TV"}}}]},
            ).execute()
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=ctx["SHEET_ID"],
                range="'Escenarios_Huerta_TV'!A1:I1",
                valueInputOption="USER_ENTERED",
                body={"values": [[
                    "Escenario_Id", "Nombre", "Imagen_Drive_Id", "Video_Drive_Id",
                    "Color_Tunica", "Fecha_Creacion", "Ver_Imagen", "Aprobado", "Ver_Video"
                ]]},
            ).execute()
    except Exception:
        pass


def leer_escenario_huerta_sheet(ctx: dict, esc_id: str) -> tuple[int | None, dict | None]:
    _asegurar_pestana_escenarios(ctx)
    try:
        res = ctx["sheets_svc"].spreadsheets().values().get(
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


def _generar_imagen_ia_robusta(ctx: dict, prompt_en: str, width: int = 576, height: int = 1024) -> Image.Image | None:
    seed_val = random.randint(1, 2_147_483_647)
    im = ctx["generar_imagen_ia_gratis"](prompt_en, width, height, seed_val)
    if im is not None:
        return im

    cf_acc = (os.environ.get("CF_ACCOUNT_ID", "") or "efd1615872b59df3c81add2512c09392").strip()
    cf_tok = (os.environ.get("CF_API_TOKEN", "") or "").strip()
    if cf_acc and cf_tok and "{" not in cf_tok:
        try:
            r = requests.post(
                f"https://api.cloudflare.com/client/v4/accounts/{cf_acc}/ai/run/@cf/black-forest-labs/flux-1-schnell",
                headers={"Authorization": f"Bearer {cf_tok}"},
                json={"prompt": prompt_en[:1200], "steps": 6},
                timeout=50,
            )
            if r.status_code == 200:
                b64 = ((r.json().get("result") or {}).get("image") or "").strip()
                if b64:
                    return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        except Exception as e:
            print(f"   [Aviso CF flux-1-schnell] {e}")

    try:
        q = urllib.parse.quote(prompt_en[:550])
        r = requests.get(f"https://image.pollinations.ai/prompt/{q}?width={width}&height={height}&seed={seed_val}&nologo=true", timeout=45)
        if r.status_code == 200 and len(r.content) > 8000 and "image" in (r.headers.get("content-type") or "").lower():
            return Image.open(io.BytesIO(r.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
    except Exception as e:
        print(f"   [Aviso Pollinations libre] {e}")
    return None


def _crear_escenario_respaldo_murcia(torre_pil: Image.Image | None) -> Image.Image:
    W, H = 1080, 1920
    base = np.full((H, W, 3), (34, 21, 15), dtype=np.float32)
    if torre_pil is not None:
        arr_t = np.array(torre_pil.convert("RGB").resize((W, H), Image.Resampling.LANCZOS), dtype=np.float32)
        base = arr_t * np.array([0.55, 0.45, 0.35], dtype=np.float32) + base * 0.45
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    glow1 = np.exp(-(((xs - 220.0) ** 2 + (ys - 1560.0) ** 2) / (2.0 * 320.0 ** 2)))[:, :, None]
    glow2 = np.exp(-(((xs - 870.0) ** 2 + (ys - 1480.0) ** 2) / (2.0 * 280.0 ** 2)))[:, :, None]
    base += glow1 * np.array([145.0, 92.0, 36.0]) + glow2 * np.array([120.0, 74.0, 30.0])
    return Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))


def obtener_o_generar_escenario_huerta_tv(ctx: dict, torre_pil: Image.Image | None, cofradia: str, anio_doc: int, tmp_dir: str, folder_id_cache: str) -> tuple[Image.Image, str]:
    col_id, tunica_desc = color_tunica_murcia(cofradia)
    ep_id, luz_desc = _iluminacion_huerta_por_epoca(anio_doc)
    esc_id = f"{col_id}_{ep_id}"
    fila_c, cache = leer_escenario_huerta_sheet(ctx, esc_id)
    room_pil = None
    vid_path_out = ""

    if cache and cache.get("imagen_id") and cache.get("aprobado") != "RECHAZAR":
        b_img = ctx["descargar_drive_por_id"](cache["imagen_id"])
        if b_img:
            try:
                cand = ctx["bytes_a_imagen_pil"](b_img).convert("RGB").resize((1080, 1920), Image.Resampling.LANCZOS)
                if float(np.mean(np.array(cand))) >= 18.0:
                    room_pil = cand
                    print(f"   -> Escenario Casa de Huerta + Estante [{esc_id}] cargado.")
            except Exception:
                room_pil = None

    if room_pil is None:
        prompt_huerta = (
            f"Photorealistic 35mm cinema still inside an authentic Murcian orchard house (Casa de la Huerta Murciana) around year {anio_doc}, vertical 9:16 composition. "
            "Whitewashed lime plaster walls, dark aged wooden ceiling beams, rustic terracotta floor, woven esparto grass mat. "
            f"Against the lower-left carved wooden bench rests a traditional Murcian Estante bearer's wooden forked staff (horquilla de estante) and woven esparto sandals (esparteñas), "
            f"beside a folded {tunica_desc}, a traditional brass incense censer centered low in the lower third emitting gentle smoke, fresh red carnations and orange blossom (azahar), and {luz_desc}. "
            "In the upper right wall, an open wooden huerta shuttered window with sheer lace curtain frames Murcia Cathedral baroque bell tower at dusk. "
            "Solemn chiaroscuro, clear space in the middle for smoke projection, NO typewriters, NO computers, NO people, NO text."
        )
        print(f"   -> Creando escenario Casa de Huerta + Estante + Nazareno [{esc_id}]...")
        gen = _generar_imagen_ia_robusta(ctx, prompt_huerta, width=576, height=1024)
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

    if room_pil is None:
        print("   -> Usando escenario de respaldo atmosférico con Catedral de Murcia...")
        room_pil = _crear_escenario_respaldo_murcia(torre_pil)

    vid_id = cache.get("video_id", "") if cache else ""
    if vid_id and not (cache and cache.get("aprobado") == "RECHAZAR"):
        b_vid = ctx["descargar_drive_por_id"](vid_id)
        if b_vid and len(b_vid) > 20_000:
            p_v = os.path.join(tmp_dir, "huerta_wan_cache.mp4")
            with open(p_v, "wb") as fv:
                fv.write(b_vid)
            vid_path_out = p_v

    if not vid_path_out and ctx.get("DRIVE_UPLOAD_URL"):
        wan_mp4 = ctx["llamar_hf_space_wan_i2v"](
            room_pil,
            "Static tripod cinema camera inside Murcian house. Candle flames flicker, incense smoke rises softly from brass censer, curtains sway gently. No zoom, no people.",
            tmp_dir, esc_id
        )
        if wan_mp4 and os.path.exists(wan_mp4):
            vid_path_out = wan_mp4
            try:
                with open(wan_mp4, "rb") as fw:
                    up_v = ctx["subir_video_a_drive"](fw.read(), folder_id_cache, f"cache_huerta_{esc_id}.mp4")
                vid_id = up_v.get("id", "")
            except Exception:
                pass

    if (not cache or not cache.get("imagen_id") or cache.get("aprobado") == "RECHAZAR") and ctx.get("DRIVE_UPLOAD_URL"):
        try:
            buf_j = io.BytesIO()
            room_pil.save(buf_j, format="JPEG", quality=92)
            up_i = ctx["subir_archivo_generico_a_drive"](buf_j.getvalue(), folder_id_cache, f"cache_huerta_{esc_id}.jpg", "image/jpeg")
            img_id_s = up_i.get("id", "")
            if img_id_s:
                guardar_escenario_huerta_sheet(ctx, fila_c, esc_id, f"Casa Huerta ({esc_id})", img_id_s, vid_id, tunica_desc, aprobado="SI")
        except Exception:
            pass
    elif vid_id and cache and not cache.get("video_id"):
        guardar_escenario_huerta_sheet(ctx, fila_c, esc_id, f"Casa Huerta ({esc_id})", cache.get("imagen_id", ""), vid_id, tunica_desc, aprobado="SI")

    return room_pil, vid_path_out


# ==============================================================================
# MOTOR DE HUMO VOLUMÉTRICO + DIBUJO EN BLANCO Y NEGRO 2.5D EN EL HUMO
# ==============================================================================
def _generar_bucle_humo_seamless(n_frames: int = 120, w: int = 270, h: int = 480) -> np.ndarray:
    """Genera un bucle 100% continuo de humo de incienso ascendente (0.0 .. 1.0)."""
    ys_n = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    xs_n = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
    # La columna nace estrecha abajo (incensario) y se abre hacia el centro/arriba
    width_env = 0.22 + 0.58 * (1.0 - ys_n)
    vert_fade = np.maximum(0.0, np.sin(np.clip(ys_n, 0.0, 1.0) * math.pi)) ** 0.75
    smoke_loop = np.zeros((n_frames, h, w), dtype=np.float32)

    for f_i in range(n_frames):
        th = (2.0 * math.pi * f_i) / n_frames
        sway1 = 0.14 * np.sin(ys_n * 5.2 + th) + 0.07 * np.cos(ys_n * 9.0 - 2.0 * th)
        sway2 = 0.16 * np.cos(ys_n * 4.1 - th) + 0.08 * np.sin(ys_n * 7.8 + 2.0 * th)

        plume1 = np.exp(-((xs_n - sway1) ** 2) / (2.0 * (width_env * 0.52) ** 2))
        plume2 = np.exp(-((xs_n - 0.15 - sway2) ** 2) / (2.0 * (width_env * 0.44) ** 2))

        turb = (
            0.55
            + 0.25 * np.sin(ys_n * 14.0 + th * 2.0 + xs_n * 4.5)
            + 0.20 * np.cos(ys_n * 21.0 + th * 3.0 - xs_n * 6.5)
        )
        raw = np.clip((plume1 * 0.65 + plume2 * 0.50) * turb * vert_fade, 0.0, 1.0)
        smoke_loop[f_i] = cv2.GaussianBlur(raw, (15, 15), 0)

    return smoke_loop


def _preparar_escena_para_humo_25d(img_pil: Image.Image, box_w: int = 920, box_h: int = 1020, mantener_color: bool = False) -> dict:
    """Prepara la foto en Blanco y Negro de alto contraste + bordes para dibujado en humo + mapa de profundidad 2.5D."""
    src = img_pil.convert("RGB")
    ratio = src.width / max(1, src.height)
    nw = box_w
    nh = int(round(nw / ratio))
    if nh > box_h:
        nh = box_h
        nw = max(1, int(round(nh * ratio)))
    ox, oy = (box_w - nw) // 2, (box_h - nh) // 2

    # Lienzo negro para que al fundir sin bordes nunca quede un rectángulo
    canvas_col = Image.new("RGB", (box_w, box_h), (0, 0, 0))
    canvas_col.paste(src.resize((nw, nh), Image.Resampling.LANCZOS), (ox, oy))
    rgb_orig = np.array(canvas_col)

    # Blanco y Negro dramático de plata antigua
    gray = cv2.cvtColor(rgb_orig, cv2.COLOR_RGB2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.4, tileGridSize=(8, 8)).apply(gray)
    # Realce suave en tonos plateados/marfil cálido
    bw_rgb = np.stack([
        np.clip(clahe.astype(np.float32) * 1.03, 0, 255),
        np.clip(clahe.astype(np.float32) * 0.99, 0, 255),
        np.clip(clahe.astype(np.float32) * 0.93, 0, 255),
    ], axis=2).astype(np.uint8)

    # Máscara orgánica suave para disolver totalmente los bordes de la foto
    edge_mask = np.zeros((box_h, box_w), dtype=np.float32)
    px = max(24, min(65, nw // 8))
    py = max(24, min(65, nh // 8))
    cv2.rectangle(edge_mask, (ox + px, oy + py), (ox + nw - px, oy + nh - py), 1.0, -1)
    edge_mask = cv2.GaussianBlur(edge_mask, (85, 85), 0)

    # Trazos de contorno en blanco/plata para el efecto de "dibujarse en el humo"
    edges = cv2.Canny(cv2.GaussianBlur(clahe, (3, 3), 0), 45, 130)
    cnts, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    cnts = [c for c in cnts if len(c) >= 4 and cv2.arcLength(c, False) >= 14.0]
    cnts.sort(key=lambda c: (int(np.min(c[:, 0, 1])) // 40, int(np.min(c[:, 0, 0]))))

    # Profundidad real 2.5D con Depth Anything V2
    depth = ev.estimar_profundidad_25d(rgb_orig)
    escena_bw = ev.Escena25D(bw_rgb, depth, box_w, box_h, base_zoom=1.02)
    escena_col = ev.Escena25D(rgb_orig, depth, box_w, box_h, base_zoom=1.02) if mantener_color else None

    return {
        "bw_rgb": bw_rgb,
        "depth": depth,
        "escena_bw": escena_bw,
        "escena_col": escena_col,
        "edge_mask": edge_mask,
        "contours": cnts,
        "rect_inner": (ox, oy, nw, nh),
    }


def _cargar_bucle_wan_frames(wan_mp4: str, max_f: int = 180) -> list:
    if not wan_mp4 or not os.path.exists(wan_mp4):
        return []
    frames = []
    try:
        cap = cv2.VideoCapture(wan_mp4)
        while len(frames) < max_f:
            ok, fr = cap.read()
            if not ok:
                break
            fr_rgb = cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)
            if fr_rgb.shape[:2] != (1920, 1080):
                fr_rgb = cv2.resize(fr_rgb, (1080, 1920), interpolation=cv2.INTER_LINEAR)
            frames.append(fr_rgb)
        cap.release()
    except Exception:
        return []
    return frames


def _renderizar_cine_base_con_humo(
    out_mp4: str,
    room_pil: Image.Image,
    wan_mp4: str,
    fotos_data: list[dict],
    orig_data: dict | None,
    total_frames: int,
    intro_frames: int,
    outro_frames: int,
) -> bool:
    """Compone toda la película base 1080x1920: Casa Huerta viva + humo ascendente + fotos B&N 2.5D dibujadas en el humo."""
    W, H = 1080, 1920
    # Procesamos la mezcla NumPy a mitad de resolución (540x960) y FFmpeg escala a 1080x1920: 4x más rápido en CPU
    RW, RH = 540, 960
    fps = 30
    room_u8 = np.array(room_pil.convert("RGB").resize((W, H), Image.Resampling.LANCZOS))
    room_depth = ev.estimar_profundidad_25d(room_u8)
    escena_room = ev.Escena25D(room_u8, room_depth, W, H, base_zoom=1.03)
    wan_frames = _cargar_bucle_wan_frames(wan_mp4)

    print("   -> Generando simulación de humo de incienso volumétrico...")
    smoke_small = _generar_bucle_humo_seamless(n_frames=120, w=270, h=480)
    smoke_rw = np.array([cv2.resize(s, (RW, RH), interpolation=cv2.INTER_LINEAR) for s in smoke_small], dtype=np.float32)

    body_frames = max(60, total_frames - intro_frames - outro_frames)
    n_esc = max(1, len(fotos_data))
    dur_por_esc = body_frames // n_esc

    # Zona central escalada a RWxRH (equivale a 80, 230, 920, 1020 en 1080x1920)
    bx, by, bw, bh = 40, 115, 460, 510

    # Precalculamos máscaras escaladas a bw x bh para no hacer GaussianBlur en cada frame
    for d in fotos_data + ([orig_data] if orig_data is not None else []):
        d["edge_mask_half"] = cv2.resize(d["edge_mask"], (bw, bh), interpolation=cv2.INTER_LINEAR)
        if d.get("rect_inner") is not None:
            ox_r, oy_r, nw_r, nh_r = d["rect_inner"]
            rm = np.zeros((1020, 920), dtype=np.float32)
            cv2.rectangle(rm, (ox_r + 6, oy_r + 6), (ox_r + nw_r - 6, oy_r + nh_r - 6), 1.0, -1)
            rm = cv2.GaussianBlur(rm, (21, 21), 0)
            d["rect_mask_half"] = cv2.resize(rm, (bw, bh), interpolation=cv2.INTER_LINEAR)

    cmd = [
        "ffmpeg", "-y", "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{RW}x{RH}", "-r", str(fps), "-i", "-",
        "-vf", f"scale={W}:{H}:flags=bilinear",
        "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level", "4.0",
        "-pix_fmt", "yuv420p", "-crf", "22", "-an", out_mp4
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    sm_col = np.array([235.0, 226.0, 212.0], dtype=np.float32)
    stroke_col = np.array([245.0, 236.0, 220.0], dtype=np.float32)

    try:
        for f_idx in range(total_frames):
            if f_idx % 150 == 0 or f_idx == total_frames - 1:
                print(f"   -> [CineHuerta] Renderizando frame {f_idx}/{total_frames}...")
            t_glob = f_idx / max(1, total_frames - 1)

            if wan_frames:
                bg_full = wan_frames[f_idx % len(wan_frames)]
            else:
                bg_full = escena_room.frame(math.sin(t_glob * math.pi), amp_x=11.0, amp_y=5.0, zoom_extra=0.05)

            bg = cv2.resize(bg_full, (RW, RH), interpolation=cv2.INTER_LINEAR).astype(np.float32)
            flicker = 0.94 + 0.05 * math.sin(f_idx * 0.27) + 0.02 * math.cos(f_idx * 0.43)
            bg *= flicker
            bg[85:680, :] *= 0.62

            sm_f = smoke_rw[f_idx % len(smoke_rw)]

            esc_actual = None
            p_local = 0.0
            es_outro = False

            if intro_frames <= f_idx < (intro_frames + body_frames):
                rel = f_idx - intro_frames
                idx_e = min(n_esc - 1, rel // max(1, dur_por_esc))
                f_e = rel - idx_e * dur_por_esc
                d_e = (body_frames - idx_e * dur_por_esc) if (idx_e == n_esc - 1) else dur_por_esc
                p_local = f_e / max(1, d_e - 1)
                esc_actual = fotos_data[idx_e]
            elif f_idx >= (intro_frames + body_frames) and orig_data is not None:
                es_outro = True
                f_o = f_idx - (intro_frames + body_frames)
                p_local = f_o / max(1, outro_frames - 1)
                esc_actual = orig_data

            if esc_actual is not None:
                if p_local < 0.24:
                    fade_env = p_local / 0.24
                elif p_local > 0.84 and not es_outro:
                    fade_env = max(0.0, (1.0 - p_local) / 0.16)
                else:
                    fade_env = 1.0

                fr_bw_full = esc_actual["escena_bw"].frame(p_local, amp_x=20.0, amp_y=10.0, zoom_extra=0.11)
                fr_bw = cv2.resize(fr_bw_full, (bw, bh), interpolation=cv2.INTER_LINEAR).astype(np.float32)

                stroke_fade = 1.0 if p_local < 0.26 else max(0.0, 1.0 - (p_local - 0.26) / 0.18)
                stroke_glow = None
                cnts = esc_actual["contours"]
                if p_local < 0.42 and cnts and stroke_fade > 0.01:
                    stroke_canvas = np.zeros((1020, 920), dtype=np.uint8)
                    n_cnt = max(1, int(len(cnts) * min(1.0, p_local / 0.34)))
                    cv2.drawContours(stroke_canvas, cnts[:n_cnt], -1, 255, 2)
                    sg_small = cv2.resize(stroke_canvas, (bw, bh), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
                    stroke_glow = cv2.GaussianBlur(sg_small, (3, 3), 0)

                sm_roi = sm_f[by:by + bh, bx:bx + bw]
                sm_reveal = np.clip(0.30 + 1.35 * sm_roi, 0.0, 1.0)
                lum_bw = np.mean(fr_bw, axis=2) / 255.0
                edge_m = esc_actual["edge_mask_half"]

                if es_outro and p_local > 0.28 and esc_actual["escena_col"] is not None:
                    p_color = min(1.0, (p_local - 0.28) / 0.24)
                    fr_col_full = esc_actual["escena_col"].frame(p_local, amp_x=14.0, amp_y=8.0, zoom_extra=0.09)
                    fr_col = cv2.resize(fr_col_full, (bw, bh), interpolation=cv2.INTER_LINEAR).astype(np.float32)
                    fr_mix = fr_bw * (1.0 - p_color) + fr_col * p_color
                    rect_m = esc_actual["rect_mask_half"]
                    alpha_img = edge_m * (1.0 - p_color) + rect_m * p_color
                    alpha_img = np.clip(alpha_img * fade_env * (0.45 + 0.55 * np.maximum(lum_bw, p_color)), 0.0, 0.96)
                else:
                    fr_mix = fr_bw
                    alpha_img = edge_m * fade_env * np.clip(
                        (lum_bw * 0.92 + 0.14) * (0.35 + 0.65 * sm_reveal) * min(1.0, p_local / 0.28 + 0.15),
                        0.0, 0.92
                    )

                alp3 = alpha_img[:, :, None]
                roi_bg = bg[by:by + bh, bx:bx + bw]
                bg[by:by + bh, bx:bx + bw] = roi_bg * (1.0 - alp3) + fr_mix * alp3

                if stroke_glow is not None:
                    sg3 = (stroke_glow * edge_m * stroke_fade * 0.85)[:, :, None]
                    bg[by:by + bh, bx:bx + bw] = np.clip(bg[by:by + bh, bx:bx + bw] + sg3 * stroke_col, 0, 255)

            front_sm = np.clip(sm_f * 0.34, 0.0, 0.34)[:, :, None]
            bg = bg * (1.0 - front_sm) + sm_col * front_sm

            proc.stdin.write(np.clip(bg, 0, 255).astype(np.uint8).tobytes())

        proc.stdin.close()
        proc.wait()
        return os.path.exists(out_mp4) and os.path.getsize(out_mp4) > 50_000
    finally:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()


def puntuar_foto_documental_ia(ctx: dict, pil_img: Image.Image, entidad_exacta: str, tipo_sujeto: str, cofradia: str, caption_fuente: str = "") -> int:
    gemini_keys = ctx.get("GEMINI_KEYS") or []
    groq_key = ctx.get("GROQ_API_KEY") or ""
    if not gemini_keys and not groq_key:
        return 6
    buf = io.BytesIO()
    pil_img.convert("RGB").resize((512, 512), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=82)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    prompt = (
        f"Eres comisario documental de Semana Santa de Murcia.\nCofradía: '{cofradia}'.\nEscena: '{entidad_exacta}' ({tipo_sujeto}).\n"
        + (f"Origen: {caption_fuente[:200]}\n" if caption_fuente else "")
        + "Puntúa 1-10: 1-4 si es de otra ciudad (Sevilla/Málaga/Cartagena/Lorca), marca de agua enorme o borrosa; 6-10 si es foto nítida de templo, paso o nazarenos compatible con Murcia.\n"
        "SOLO JSON: {\"que_ves\": \"...\", \"nota\": 8}"
    )
    for k in gemini_keys[:1]:
        for mod in ctx.get("MODELOS_GEMINI", ("gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite")):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent",
                    headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                    json={"contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 120}},
                    timeout=14,
                )
                if r.status_code == 200:
                    res = ctx["parsear_json_vision"](r.json()["candidates"][0]["content"]["parts"][0]["text"])
                    if res and "nota" in res:
                        nota = int(res["nota"])
                        print(f"   [Juez Foto '{entidad_exacta}'] {nota}/10 | {res.get('que_ves', '')}")
                        return nota
            except Exception:
                pass
    if groq_key:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                json={"model": "qwen/qwen3.8-27b", "temperature": 0.0, "max_tokens": 120, "reasoning_effort": "none", "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}]},
                timeout=14,
            )
            if r.status_code == 200:
                res = ctx["parsear_json_vision"](r.json()["choices"][0]["message"]["content"])
                if res and "nota" in res:
                    return int(res["nota"])
        except Exception:
            pass
    return 6


def _buscar_fotos_carm_para_cine(query: str, urls_usadas: set) -> list:
    out = []
    try:
        r = cffi_requests.Session(impersonate="chrome").get(
            "https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo",
            params={"campo_busqueda": query, "filtro_radio": "con_imagenes", "idses": "0", "pagina": "1", "num_docs_pagina": "6"},
            timeout=12,
        )
        if r.status_code == 200:
            for m in re.finditer(r'src=["\'](https?://archivoconsulta\.carm\.es/[^"\']+\.jpg)["\']', r.text, re.I):
                u = m.group(1).strip()
                if u not in urls_usadas:
                    out.append(([u], "ArchivoGeneralCARM", query))
    except Exception:
        pass
    return out[:4]


def buscar_foto_cine_huerta_afinado(ctx: dict, query_foto: str, entidad_exacta: str, tipo_sujeto: str, cofradia: str, contexto: str, urls_usadas: set, firmas_vistas: list) -> Image.Image | None:
    queries = ctx["queries_cortas_limpias"](entidad_exacta, query_foto)
    candidatos = []
    candidatos.extend(_buscar_fotos_carm_para_cine(queries[0], urls_usadas))
    candidatos.extend(ctx["buscar_bing_images_directo"](queries, entidad_exacta, contexto, urls_usadas))
    for u_pag, t_pag in ctx["buscar_paginas_google_y_ddg"](queries, entidad_exacta, contexto):
        candidatos.extend(ctx["extraer_imagenes_de_pagina"](u_pag, t_pag, entidad_exacta, queries[0], contexto, urls_usadas))
    candidatos.extend(ctx["buscar_wikipedia_es_fotos"](queries, entidad_exacta, contexto, urls_usadas))

    mejor_img, mejor_nota, revisados = None, 0, 0
    for url_pair, fuente, cap_fuente in candidatos:
        main_u = url_pair[0]
        if main_u in urls_usadas:
            continue
        im = None
        for u in url_pair:
            if not u or not u.startswith("http") or any(dom in u.lower() for dom in ev.DOMINIOS_MARCA_AGUA):
                continue
            try:
                r = requests.get(u, headers=ev.WEB_HEADERS, timeout=12, allow_redirects=True)
                if r.status_code == 200 and len(r.content) > 14_000 and "image" in (r.headers.get("content-type") or "").lower():
                    tmp_im = Image.open(io.BytesIO(r.content)).convert("RGB")
                    if tmp_im.width >= 340 and tmp_im.height >= 240 and 0.45 <= (tmp_im.width / max(1, tmp_im.height)) <= 2.2:
                        im = tmp_im
                        break
            except Exception:
                pass
        if im is None:
            continue
        if ctx["es_duplicada_visual"](im, firmas_vistas):
            urls_usadas.add(main_u)
            continue
        revisados += 1
        nota = puntuar_foto_documental_ia(ctx, im, entidad_exacta or queries[0], tipo_sujeto, cofradia, caption_fuente=cap_fuente)
        urls_usadas.add(main_u)
        if nota > mejor_nota:
            mejor_nota, mejor_img = nota, im
        if nota >= 8 or revisados >= 10:
            break

    if mejor_nota >= 6 and mejor_img is not None:
        firmas_vistas.append(ctx["firma_visual_img"](mejor_img))
        print(f"   -> Foto Cine Huerta APROBADA ({mejor_nota}/10) para '{entidad_exacta}'")
        return mejor_img
    return None


def generar_campana_solemne_wav(path_wav: str, dur_s: float = 3.6):
    sr = 48000
    t = np.linspace(0, dur_s, int(sr * dur_s), dtype=np.float32)
    sig = (0.50 * np.sin(2 * np.pi * 196.0 * t) * np.exp(-t * 1.15) + 0.32 * np.sin(2 * np.pi * 392.0 * t) * np.exp(-t * 1.55) + 0.22 * np.sin(2 * np.pi * 466.16 * t) * np.exp(-t * 1.85))
    sig = sig * np.clip(t / 0.035, 0.0, 1.0) * 0.65
    pcm = np.clip(sig * 32767.0, -32767, 32767).astype(np.int16)
    with wave.open(path_wav, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(np.column_stack((pcm, pcm)).tobytes())


def construir_reel_cine_huerta(
    tmp_dir: str, orig_img: Image.Image | None, lamina_imgs: list, logo_img, escudo_img,
    cofradia: str, periodico: str, fecha_doc: str, texto_locucion: str, laminas_texto: list,
    path_mp3: str, path_srt: str, dur_audio: float, audio_marcha: str, marcha_start: int,
    out_mp4: str, folder_id: str = "", foco: str = "", correcciones: str = "", datos_verificados: str = "",
    escenas_custom: list | None = None, rm_ctx: dict | None = None,
):
    ctx = rm_ctx or {}
    remotion_dir = os.path.abspath("remotion_tv")
    if not os.path.isfile(os.path.join(remotion_dir, "package.json")):
        raise RuntimeError("Falta la carpeta remotion_tv/.")

    dur_total = min(88.0, max(dur_audio + 2.8, 22.0))
    total_frames = int(math.ceil(dur_total * 30))
    intro_frames = min(125, int(total_frames * 0.16))
    outro_frames = min(215, int(total_frames * 0.23))
    anio_doc = ev.extraer_anio_documento(fecha_doc, cofradia, laminas_texto)

    job_dir = os.path.join(remotion_dir, "public", "job")
    if os.path.exists(job_dir):
        shutil.rmtree(job_dir, ignore_errors=True)
    os.makedirs(job_dir, exist_ok=True)

    torre_pil = descargar_torre_catedral_murcia()
    room_pil, wan_huerta_mp4 = obtener_o_generar_escenario_huerta_tv(ctx, torre_pil, cofradia, anio_doc, tmp_dir, folder_id)

    torre_src = ""
    if torre_pil is not None:
        torre_pil.convert("RGB").save(os.path.join(job_dir, "torre.jpg"), quality=90)
        torre_src = "job/torre.jpg"
    logo_src = ""
    if logo_img is not None:
        logo_img.save(os.path.join(job_dir, "logo.png"))
        logo_src = "job/logo.png"
    escudo_src = ""
    if escudo_img is not None:
        escudo_img.save(os.path.join(job_dir, "escudo.png"))
        escudo_src = "job/escudo.png"

    sb = ctx["generar_storyboard_huerta"](cofradia, periodico, fecha_doc, texto_locucion, laminas_texto, foco=foco, correcciones=correcciones, datos_verificados=datos_verificados)
    ctx_doc = f"{foco or cofradia} {periodico} {fecha_doc} {texto_locucion} {correcciones}"
    urls_usadas, firmas_vistas, fotos_data, escenas_meta = set(), [], [], []
    custom_list = escenas_custom or []
    dibujos_sb = sb.get("dibujos", [])

    for idx in range(3):
        c_item = custom_list[idx] if (idx < len(custom_list) and isinstance(custom_list[idx], dict)) else {}
        c_fid, c_q = str(c_item.get("fileId") or "").strip(), str(c_item.get("query") or "").strip()
        d_info = dibujos_sb[idx] if (idx < len(dibujos_sb) and isinstance(dibujos_sb[idx], dict)) else {}
        tit_b = (c_q or d_info.get("titulo_breve") or cofradia)[:55]
        tipo_s = (d_info.get("tipo_sujeto") or "paso_cofradia").strip()
        ent_ex = c_q or (d_info.get("entidad_exacta") or tit_b).strip()
        q_foto = c_q or d_info.get("query_foto") or f"{ent_ex} Murcia"
        p_en = d_info.get("prompt_en", "")

        foto = None
        if c_fid:
            b_m = ctx["descargar_drive_por_id"](c_fid)
            if b_m:
                try:
                    foto = ctx["bytes_a_imagen_pil"](b_m).convert("RGB")
                except Exception:
                    foto = None
        # Primero busca en catálogo verificado de Murcia (Wikimedia) y luego web con juez 1-10
        if foto is None and not c_q:
            ref = ctx["buscar_referencia_exacta_escena"](ent_ex, tipo_s, ctx_doc, urls_usadas, firmas_vistas)
            if ref is not None:
                foto = ref.get("pil")
        if foto is None:
            foto = buscar_foto_cine_huerta_afinado(ctx, q_foto, ent_ex, tipo_s, foco or cofradia, ctx_doc, urls_usadas, firmas_vistas)
        if foto is None and p_en and not c_q:
            cand_g = _generar_imagen_ia_robusta(ctx, p_en, 768, 768)
            if cand_g is not None and not ctx["es_duplicada_visual"](cand_g, firmas_vistas):
                firmas_vistas.append(ctx["firma_visual_img"](cand_g))
                foto = cand_g
        if foto is None and idx < len(lamina_imgs):
            foto = lamina_imgs[idx].convert("RGB")

        if foto is not None:
            txt_obj = laminas_texto[idx] if (idx < len(laminas_texto) and isinstance(laminas_texto[idx], dict)) else {}
            m_cita = re.search(r"«([^»]{12,130})»", str(txt_obj.get("cuerpo") or ""))
            cita_txt = f"«{m_cita.group(1)}»" if m_cita else ""
            fotos_data.append(_preparar_escena_para_humo_25d(foto, box_w=920, box_h=1020, mantener_color=False))
            escenas_meta.append({"imgSrc": "", "titulo": tit_b, "cita": cita_txt})

    orig_data = _preparar_escena_para_humo_25d(orig_img, box_w=920, box_h=1020, mantener_color=True) if orig_img is not None else None
    if not fotos_data and orig_data is not None:
        fotos_data.append(orig_data)
        escenas_meta.append({"imgSrc": "", "titulo": cofradia, "cita": ""})

    cine_base_path = os.path.join(job_dir, "cine_base.mp4")
    ok_base = _renderizar_cine_base_con_humo(
        cine_base_path, room_pil, wan_huerta_mp4, fotos_data, orig_data,
        total_frames, intro_frames, outro_frames,
    )

    titular_portada = str(laminas_texto[0].get("titulo") or cofradia).strip() if (laminas_texto and isinstance(laminas_texto[0], dict)) else cofradia
    props = {
        "durationInFrames": total_frames, "cofradia": cofradia, "periodico": periodico, "fechaDoc": fecha_doc,
        "anio": anio_doc, "titular": titular_portada, "logoSrc": logo_src, "escudoSrc": escudo_src,
        "origSrc": "", "ambienteImgSrc": "", "ambienteVideoSrc": "", "ambienteFrames": 150,
        "cineBaseVideoSrc": "job/cine_base.mp4" if ok_base else "",
        "torreSrc": torre_src, "escenas": escenas_meta, "subtitulos": ctx["leer_bloques_srt"](path_srt),
    }

    with open(os.path.join(remotion_dir, "props.json"), "w", encoding="utf-8") as fp:
        json.dump(props, fp, ensure_ascii=False)

    raw_mp4 = os.path.join(tmp_dir, "cine_huerta_raw.mp4")
    print(f"   -> Componiendo tipografía y subtítulos en Remotion ({total_frames} frames)...")
    subprocess.run(["npx", "remotion", "render", "src/index.ts", "CineHuerta", raw_mp4, "--props=./props.json"], cwd=remotion_dir, check=True)

    path_campana = os.path.join(tmp_dir, "campana.wav")
    generar_campana_solemne_wav(path_campana, 3.6)

    inputs = ["-i", raw_mp4, "-i", path_mp3]
    idx_marcha, idx_campana = None, 2
    if audio_marcha:
        inputs.extend(["-ss", str(marcha_start), "-i", audio_marcha])
        idx_marcha, idx_campana = 2, 3
    inputs.extend(["-i", path_campana])

    af = ctx["construir_filtro_audio_mezcla"](1, idx_marcha, dur_total, idx_campana=idx_campana)
    subprocess.run(
        ["ffmpeg", "-y"] + inputs + [
            "-filter_complex", af, "-map", "0:v", "-map", "[aout]", "-t", f"{dur_total:.2f}", "-r", "30",
            "-c:v", "copy", "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "64k", "-movflags", "+faststart", out_mp4,
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    shutil.rmtree(job_dir, ignore_errors=True)
