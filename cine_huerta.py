import os
import re
import io
import json
import math
import wave
import shutil
import random
import base64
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
            with open(p_v, "wb") as fv:
                fv.write(b_vid)
            vid_path_out = p_v
            print(f"   -> Bucle animado Wan 2.2 Casa de Huerta cargado ({len(b_vid)//1024} KB).")

    if not vid_path_out and room_pil is not None and ctx.get("DRIVE_UPLOAD_URL"):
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

    if room_pil is not None and (not cache or not cache.get("imagen_id") or cache.get("aprobado") == "RECHAZAR") and ctx.get("DRIVE_UPLOAD_URL"):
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


def puntuar_foto_documental_ia(ctx: dict, pil_img: Image.Image, entidad_exacta: str, tipo_sujeto: str, cofradia: str, caption_fuente: str = "") -> int:
    gemini_keys = ctx.get("GEMINI_KEYS") or []
    groq_key = ctx.get("GROQ_API_KEY") or ""
    if not gemini_keys and not groq_key:
        return 0
    buf = io.BytesIO()
    pil_img.convert("RGB").resize((512, 512), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=82)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

    prompt = (
        f"Eres comisario documental de la Semana Santa de Murcia capital.\n"
        f"Cofradía exigida: '{cofradia}'.\n"
        f"Escena requerida: '{entidad_exacta}' (tipo: {tipo_sujeto}).\n"
        + (f"Pie de foto origen: {caption_fuente[:200]}\n" if caption_fuente else "")
        + "Puntúa del 1 al 10 la idoneidad histórica y visual de esta foto:\n"
        "- 1 a 4: es de otra ciudad (Sevilla/Málaga/Cartagena/Lorca), es otra cofradía distinta, tiene marcas de agua/texto grande encima, es borrosa o es un escudo suelto.\n"
        "- 5 a 6: dudosa o genérica sin claridad.\n"
        "- 7 a 10: foto nítida, solemne y fiel exactamente a esa cofradía/templo/paso/nazarenos de Murcia capital.\n"
        "Responde SOLO JSON: {\"que_ves\": \"máx 10 palabras\", \"nota\": 8}"
    )
    for k in gemini_keys[:1]:
        for mod in ("gemini-3.5-flash-lite", "gemini-3.8-flash"):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent",
                    headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                    json={
                        "contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 120},
                    },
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
                json={
                    "model": "qwen/qwen3.8-27b", "temperature": 0.0, "max_tokens": 120,
                    "reasoning_effort": "none", "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}],
                },
                timeout=14,
            )
            if r.status_code == 200:
                res = ctx["parsear_json_vision"](r.json()["choices"][0]["message"]["content"])
                if res and "nota" in res:
                    nota = int(res["nota"])
                    print(f"   [Juez Foto Groq '{entidad_exacta}'] {nota}/10 | {res.get('que_ves', '')}")
                    return nota
        except Exception:
            pass
    return 0


def _buscar_fotos_carm_para_cine(query: str, urls_usadas: set) -> list:
    out = []
    try:
        s = cffi_requests.Session(impersonate="chrome")
        r = s.get(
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

    mejor_img, mejor_nota = None, 0
    revisados = 0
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
                if r.status_code == 200 and len(r.content) > 16_000 and "image" in (r.headers.get("content-type") or "").lower():
                    tmp_im = Image.open(io.BytesIO(r.content)).convert("RGB")
                    if tmp_im.width >= 380 and tmp_im.height >= 260 and 0.45 <= (tmp_im.width / max(1, tmp_im.height)) <= 2.2:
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

    if mejor_nota >= 7 and mejor_img is not None:
        firmas_vistas.append(ctx["firma_visual_img"](mejor_img))
        print(f"   -> Foto Cine Huerta APROBADA ({mejor_nota}/10) para '{entidad_exacta}'")
        return mejor_img
    return None


def generar_campana_solemne_wav(path_wav: str, dur_s: float = 3.6):
    sr = 48000
    n = int(sr * dur_s)
    t = np.linspace(0, dur_s, n, dtype=np.float32)
    sig = (
        0.50 * np.sin(2 * np.pi * 196.0 * t) * np.exp(-t * 1.15)
        + 0.32 * np.sin(2 * np.pi * 392.0 * t) * np.exp(-t * 1.55)
        + 0.22 * np.sin(2 * np.pi * 466.16 * t) * np.exp(-t * 1.85)
        + 0.14 * np.sin(2 * np.pi * 587.33 * t) * np.exp(-t * 2.25)
    )
    attack = np.clip(t / 0.035, 0.0, 1.0)
    sig = sig * attack * 0.65
    pcm = np.clip(sig * 32767.0, -32767, 32767).astype(np.int16)
    stereo = np.column_stack((pcm, pcm)).tobytes()
    with wave.open(path_wav, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(stereo)


def construir_reel_cine_huerta(
    tmp_dir: str,
    orig_img: Image.Image | None,
    lamina_imgs: list,
    logo_img,
    escudo_img,
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    texto_locucion: str,
    laminas_texto: list,
    path_mp3: str,
    path_srt: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
    folder_id: str = "",
    foco: str = "",
    correcciones: str = "",
    datos_verificados: str = "",
    escenas_custom: list | None = None,
    rm_ctx: dict | None = None,
):
    ctx = rm_ctx or {}
    remotion_dir = os.path.abspath("remotion_tv")
    if not os.path.isfile(os.path.join(remotion_dir, "package.json")):
        raise RuntimeError("Falta la carpeta remotion_tv/ en el repositorio para el modo CINE_HUERTA.")

    dur_total = min(88.0, max(dur_audio + 2.6, 20.0))
    total_frames = int(math.ceil(dur_total * 30))
    anio_doc = ev.extraer_anio_documento(fecha_doc, cofradia, laminas_texto)

    job_dir = os.path.join(remotion_dir, "public", "job")
    if os.path.exists(job_dir):
        shutil.rmtree(job_dir, ignore_errors=True)
    os.makedirs(job_dir, exist_ok=True)

    torre_pil = descargar_torre_catedral_murcia()
    room_pil, wan_huerta_mp4 = obtener_o_generar_escenario_huerta_tv(ctx, torre_pil, cofradia, tmp_dir, folder_id)

    ambiente_img_src = ""
    if room_pil is not None:
        room_pil.convert("RGB").save(os.path.join(job_dir, "huerta_bg.jpg"), quality=92)
        ambiente_img_src = "job/huerta_bg.jpg"

    ambiente_video_src = ""
    ambiente_frames = 150
    if wan_huerta_mp4 and os.path.exists(wan_huerta_mp4):
        dst_v = os.path.join(job_dir, "huerta_loop.mp4")
        shutil.copyfile(wan_huerta_mp4, dst_v)
        ambiente_video_src = "job/huerta_loop.mp4"
        try:
            ambiente_frames = max(60, int(round(ctx["obtener_duracion_audio"](dst_v) * 30)))
        except Exception:
            ambiente_frames = 150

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

    orig_src = ""
    if orig_img is not None:
        orig_img.convert("RGB").save(os.path.join(job_dir, "orig.jpg"), quality=92)
        orig_src = "job/orig.jpg"

    sb = ctx["generar_storyboard_huerta"](
        cofradia, periodico, fecha_doc, texto_locucion, laminas_texto,
        foco=foco, correcciones=correcciones, datos_verificados=datos_verificados,
    )
    ctx_doc = f"{foco or cofradia} {periodico} {fecha_doc} {texto_locucion} {correcciones}"
    urls_usadas, firmas_vistas = set(), []
    custom_list = escenas_custom or []
    dibujos_sb = sb.get("dibujos", [])
    fotos_aprobadas = []

    for idx in range(3):
        c_item = custom_list[idx] if (idx < len(custom_list) and isinstance(custom_list[idx], dict)) else {}
        c_fid = str(c_item.get("fileId") or "").strip()
        c_query = str(c_item.get("query") or "").strip()
        d_info = dibujos_sb[idx] if (idx < len(dibujos_sb) and isinstance(dibujos_sb[idx], dict)) else {}

        tit_b = (c_query or d_info.get("titulo_breve") or cofradia)[:55]
        tipo_s = (d_info.get("tipo_sujeto") or "paso_cofradia").strip()
        ent_ex = c_query or (d_info.get("entidad_exacta") or tit_b).strip()
        q_foto = c_query or d_info.get("query_foto") or f"{ent_ex} Murcia"
        p_en = d_info.get("prompt_en", "")

        foto = None
        if c_fid:
            b_m = ctx["descargar_drive_por_id"](c_fid)
            if b_m:
                try:
                    foto = ctx["bytes_a_imagen_pil"](b_m).convert("RGB")
                    print(f"   -> Escena {idx+1} Cine Huerta: foto manual del editor aplicada.")
                except Exception:
                    foto = None

        if foto is None:
            foto = buscar_foto_cine_huerta_afinado(ctx, q_foto, ent_ex, tipo_s, foco or cofradia, ctx_doc, urls_usadas, firmas_vistas)
        if foto is None:
            ref = ctx["buscar_referencia_exacta_escena"](ent_ex, tipo_s, ctx_doc, urls_usadas, firmas_vistas)
            if ref is not None:
                foto = ref.get("pil")
        if foto is None and p_en and not c_query:
            cand_g = ctx["generar_imagen_ia_gratis"](p_en, 768, 768)
            if cand_g is not None and not ctx["es_duplicada_visual"](cand_g, firmas_vistas):
                firmas_vistas.append(ctx["firma_visual_img"](cand_g))
                foto = cand_g
        if foto is not None:
            fotos_aprobadas.append((foto, tit_b))

    escenas = []
    fuentes_laminas = lamina_imgs[:-1] if len(lamina_imgs) > 1 else lamina_imgs
    max_esc = max(len(fotos_aprobadas), len(fuentes_laminas))
    for idx in range(max_esc):
        if len(escenas) >= 6:
            break
        if idx < len(fotos_aprobadas):
            im_f, tit_f = fotos_aprobadas[idx]
            fname_f = f"cine_foto_{idx}.jpg"
            im_f.convert("RGB").save(os.path.join(job_dir, fname_f), quality=92)
            txt_obj = laminas_texto[idx] if (idx < len(laminas_texto) and isinstance(laminas_texto[idx], dict)) else {}
            cuerpo = str(txt_obj.get("cuerpo") or "").strip()
            m_cita = re.search(r"«([^»]{12,130})»", cuerpo)
            cita = f"«{m_cita.group(1)}»" if m_cita else ""
            escenas.append({"imgSrc": f"job/{fname_f}", "titulo": tit_f, "cita": cita})
        if len(escenas) >= 6:
            break
        if idx < len(fuentes_laminas):
            fname_l = f"cine_lam_{idx}.jpg"
            fuentes_laminas[idx].convert("RGB").save(os.path.join(job_dir, fname_l), quality=92)
            txt_obj = laminas_texto[idx] if (idx < len(laminas_texto) and isinstance(laminas_texto[idx], dict)) else {}
            tit_l = str(txt_obj.get("titulo") or cofradia).strip()[:75]
            cuerpo = str(txt_obj.get("cuerpo") or "").strip()
            m_cita = re.search(r"«([^»]{12,130})»", cuerpo)
            cita = f"«{m_cita.group(1)}»" if m_cita else ""
            escenas.append({"imgSrc": f"job/{fname_l}", "titulo": tit_l, "cita": cita})

    if not escenas and orig_src:
        escenas.append({"imgSrc": orig_src, "titulo": cofradia, "cita": ""})

    titular_portada = str(laminas_texto[0].get("titulo") or cofradia).strip() if (laminas_texto and isinstance(laminas_texto[0], dict)) else cofradia

    props = {
        "durationInFrames": total_frames,
        "cofradia": cofradia,
        "periodico": periodico,
        "fechaDoc": fecha_doc,
        "anio": anio_doc,
        "titular": titular_portada,
        "logoSrc": logo_src,
        "escudoSrc": escudo_src,
        "origSrc": orig_src,
        "ambienteImgSrc": ambiente_img_src,
        "ambienteVideoSrc": ambiente_video_src,
        "ambienteFrames": ambiente_frames,
        "torreSrc": torre_src,
        "escenas": escenas,
        "subtitulos": ctx["leer_bloques_srt"](path_srt),
    }

    with open(os.path.join(remotion_dir, "props.json"), "w", encoding="utf-8") as fp:
        json.dump(props, fp, ensure_ascii=False)

    raw_mp4 = os.path.join(tmp_dir, "cine_huerta_raw.mp4")
    print(f"   -> Renderizando Cine Casa de Huerta con Remotion ({total_frames} frames, {dur_total:.2f}s, wan={'SI' if ambiente_video_src else 'NO'})...")
    subprocess.run(
        ["npx", "remotion", "render", "src/index.ts", "CineHuerta", raw_mp4, "--props=./props.json"],
        cwd=remotion_dir,
        check=True,
    )

    path_campana = os.path.join(tmp_dir, "campana.wav")
    generar_campana_solemne_wav(path_campana, 3.6)

    inputs = ["-i", raw_mp4, "-i", path_mp3]
    idx_marcha = None
    idx_campana = 2
    if audio_marcha:
        inputs.extend(["-ss", str(marcha_start), "-i", audio_marcha])
        idx_marcha = 2
        idx_campana = 3
    inputs.extend(["-i", path_campana])

    af = ctx["construir_filtro_audio_mezcla"](1, idx_marcha, dur_total, idx_campana=idx_campana)
    subprocess.run(
        ["ffmpeg", "-y"] + inputs + [
            "-filter_complex", af,
            "-map", "0:v", "-map", "[aout]",
            "-t", f"{dur_total:.2f}", "-r", "30",
            "-c:v", "copy",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "64k",
            "-movflags", "+faststart", out_mp4,
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    shutil.rmtree(job_dir, ignore_errors=True)
