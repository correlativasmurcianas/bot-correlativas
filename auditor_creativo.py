import ast
import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import cv2
import numpy as np
from PIL import Image, ImageDraw
import requests
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from google import genai
from google.genai import types

import estudio_vivo as ev
import ia_comite
import meta_api
import notificador

try:
    from ddgs import DDGS
except Exception:
    DDGS = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
ID_REEL_OBJETIVO = os.environ.get("ID_REEL_OBJETIVO", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
META_IG_ID = os.environ.get("META_IG_ID", "").strip()
META_ACCESS_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()

TAB_CREATIVO = "Auditoria_Creativa_Reels"
TAB_PROPUESTAS = "Propuestas_Mejora"
TAB_TENDENCIAS = "Tendencias_Reels"
ROOT = os.path.dirname(os.path.abspath(__file__))

_GEMINI_VID_AGOTADOS = set()
_GEMINI_VID_COOLDOWN = {}

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

if SA_KEY_RAW:
    SA_KEY_JSON = json.loads(SA_KEY_RAW)
    creds = service_account.Credentials.from_service_account_info(
        SA_KEY_JSON,
        scopes=["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.readonly"],
    )
    sheets_svc = build("sheets", "v4", credentials=creds)
    drive_svc = build("drive", "v3", credentials=creds)
else:
    SA_KEY_JSON = {}
    creds = None
    sheets_svc = None
    drive_svc = None


def _asegurar_pestanas():
    if not sheets_svc:
        return
    meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if TAB_CREATIVO not in existentes:
        sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": TAB_CREATIVO}}}]},
        ).execute()
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_CREATIVO}'!A1:K1",
            valueInputOption="RAW",
            body={"values": [[
                "Fecha_ES", "Modo", "ID_Reel_Muestra", "Nota_1_10",
                "Movimiento_Global", "Movimiento_Manos", "Manos_Detectadas",
                "Metricas_IG_Reales", "Redundante_Con", "Diagnostico_Duro", "Tira_Frames_Url",
            ]]},
        ).execute()
    if TAB_PROPUESTAS not in existentes:
        sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": TAB_PROPUESTAS}}}]},
        ).execute()
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_PROPUESTAS}'!A1:P1",
            valueInputOption="RAW",
            body={"values": [[
                "ID_Propuesta", "Fecha_ES", "Origen", "Tipo", "Titulo",
                "Que_Falla_O_Mejora", "Causa_Raiz", "Que_Hara_Solucion",
                "Riesgo_Nivel", "Garantias_No_Rompe", "Archivos_Afectados",
                "Estado", "PR_Number", "PR_Url", "Merge_SHA", "Video_Demo_Url",
            ]]},
        ).execute()
    if TAB_TENDENCIAS not in existentes:
        sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": TAB_TENDENCIAS}}}]},
        ).execute()
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_TENDENCIAS}'!A1:G1",
            valueInputOption="RAW",
            body={"values": [[
                "ID_Tendencia", "Fecha_ES", "Tendencia_IG_Viral",
                "Como_Adaptar_A_Murcia", "Que_Descartar_Estilo",
                "Idea_Modo_Nuevo", "Estado",
            ]]},
        ).execute()


def _leer_rango(rango: str) -> list[list]:
    if not sheets_svc:
        return []
    try:
        return sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=rango
        ).execute().get("values", [])
    except Exception:
        return []


def _leer_config_sistema(clave: str) -> str:
    for r in _leer_rango("'Config_Sistema'!A2:B50"):
        if len(r) >= 2 and str(r[0]).strip() == clave:
            return str(r[1]).strip()
    return ""


def _descargar_drive(file_id: str) -> bytes:
    fid = (file_id or "").strip()
    if not fid:
        return b""
    if drive_svc:
        try:
            fh = io.BytesIO()
            req = drive_svc.files().get_media(fileId=fid, supportsAllDrives=True)
            downloader = MediaIoBaseDownload(fh, req)
            done = False
            while not done:
                _, done = downloader.next_chunk()
            data = fh.getvalue()
            if data and len(data) > 15_000:
                return data
        except Exception as e:
            print(f"   [Aviso SA Drive {fid}] {e}")

    s = cffi_requests.Session(impersonate="chrome")
    for u in (
        f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t",
        f"https://drive.google.com/uc?export=download&id={fid}",
    ):
        try:
            r = s.get(u, timeout=35)
            if r.status_code == 200 and len(r.content) > 15_000 and "text/html" not in (r.headers.get("content-type") or "").lower():
                return r.content
        except Exception:
            pass
    return b""


def _subir_tira_drive(jpg_bytes: bytes, nombre: str) -> str:
    if not DRIVE_UPLOAD_URL or not jpg_bytes:
        return ""
    try:
        payload = {
            "folderId": "LAB_SANDBOX_PRUEBAS",
            "fileName": nombre,
            "mimeType": "image/jpeg",
            "fileBase64": base64.b64encode(jpg_bytes).decode("utf-8"),
        }
        if WEBAPP_SECRET:
            payload["secret"] = WEBAPP_SECRET
        r = requests.post(DRIVE_UPLOAD_URL, json=payload, allow_redirects=True, timeout=35)
        if r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            return str(d.get("url") or (f"https://drive.google.com/file/d/{d['id']}/view" if d.get("id") else ""))
    except Exception:
        pass
    return ""


def _flujo_optico_par(prev_bgr: np.ndarray, next_bgr: np.ndarray) -> tuple[float, float]:
    g1 = cv2.resize(cv2.cvtColor(prev_bgr, cv2.COLOR_BGR2GRAY), (270, 480))
    g2 = cv2.resize(cv2.cvtColor(next_bgr, cv2.COLOR_BGR2GRAY), (270, 480))
    flow = cv2.calcOpticalFlowFarneback(g1, g2, None, 0.5, 3, 15, 3, 5, 1.2, 0)
    mag, _ = cv2.cartToPolar(flow[..., 0], flow[..., 1])
    return round(float(np.mean(mag)), 3), round(float(np.mean(mag[250:440, 40:230])), 3)


def inspeccionar_mp4_real(mp4_bytes: bytes, modo: str) -> dict:
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
        tf.write(mp4_bytes)
        mp4_path = tf.name
    try:
        vol_mean_db, vol_max_db = None, None
        try:
            pv = subprocess.run(
                ["ffmpeg", "-i", mp4_path, "-af", "volumedetect", "-f", "null", "-"],
                capture_output=True, text=True, timeout=25,
            )
            mm = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", pv.stderr)
            mx = re.search(r"max_volume:\s*([-\d.]+)\s*dB", pv.stderr)
            if mm:
                vol_mean_db = float(mm.group(1))
            if mx:
                vol_max_db = float(mx.group(1))
        except Exception:
            pass

        cap = cv2.VideoCapture(mp4_path)
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        n_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        dur = round(n_frames / max(1.0, fps), 1)
        if n_frames < 10:
            cap.release()
            return {"ok": False, "error": "Vídeo sin fotogramas suficientes."}

        def _leer_idx(idx_f: int):
            cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, min(n_frames - 1, idx_f)))
            ok, fr = cap.read()
            return fr if ok else None

        pts = [0.4, 2.5, max(3.5, dur * 0.52), max(4.0, dur - 1.2)]
        frames_tira, manos_hits, movs_glob, movs_manos = [], 0, [], []

        for t_s in pts:
            idx_a = int(t_s * fps)
            idx_b = min(n_frames - 1, idx_a + int(0.45 * fps))
            fa, fb = _leer_idx(idx_a), _leer_idx(idx_b)
            if fa is not None:
                frames_tira.append((t_s, fa))
                try:
                    fa_rgb = cv2.cvtColor(cv2.resize(fa, (1080, 1920)), cv2.COLOR_BGR2RGB)
                    ok_m, pts_m, _ = ev.detectar_y_validar_manos_21pts(fa_rgb, "rodillo")
                    if ok_m and pts_m:
                        manos_hits += 1
                except Exception:
                    pass
                if fb is not None:
                    mg, mm_f = _flujo_optico_par(fa, fb)
                    movs_glob.append(mg)
                    movs_manos.append(mm_f)

        hook_delta = 0.0
        if len(frames_tira) >= 2:
            g0 = cv2.resize(cv2.cvtColor(frames_tira[0][1], cv2.COLOR_BGR2GRAY), (180, 320))
            g1 = cv2.resize(cv2.cvtColor(frames_tira[1][1], cv2.COLOR_BGR2GRAY), (180, 320))
            hook_delta = round(float(np.mean(np.abs(g1.astype(np.float32) - g0.astype(np.float32)))), 2)
        cap.release()

        tira = Image.new("RGB", (720, 1280), (20, 20, 20))
        draw = ImageDraw.Draw(tira)
        pos = [(0, 0), (360, 0), (0, 640), (360, 640)]
        for idx, (ts_v, fr_bgr) in enumerate(frames_tira[:4]):
            pil_f = Image.fromarray(cv2.cvtColor(fr_bgr, cv2.COLOR_BGR2RGB)).resize((360, 640), Image.Resampling.LANCZOS)
            tira.paste(pil_f, pos[idx])
            draw.rectangle([pos[idx][0], pos[idx][1], pos[idx][0] + 150, pos[idx][1] + 24], fill=(0, 0, 0))
            draw.text((pos[idx][0] + 6, pos[idx][1] + 5), f"{modo[:10]} t={ts_v:.1f}s", fill=(255, 210, 120))
        buf = io.BytesIO()
        tira.save(buf, format="JPEG", quality=82)

        return {
            "ok": True,
            "duracion_s": dur,
            "resolucion": f"{w}x{h}",
            "vol_medio_db": vol_mean_db,
            "vol_max_db": vol_max_db,
            "mov_global": round(sum(movs_glob) / max(1, len(movs_glob)), 3),
            "mov_manos": round(sum(movs_manos) / max(1, len(movs_manos)), 3),
            "hook_3s_delta": hook_delta,
            "manos_detectadas_frames": f"{manos_hits}/{len(frames_tira)}",
            "tira_jpg": buf.getvalue(),
            "mp4_bytes": mp4_bytes,
        }
    finally:
        try:
            os.remove(mp4_path)
        except Exception:
            pass


def construir_inventario_herramientas_reales() -> str:
    plugins_dir = os.path.join(ROOT, "modos_lab_plugins")
    plugins = []
    if os.path.isdir(plugins_dir):
        plugins = sorted(
            f"modos_lab_plugins/{fn}" for fn in os.listdir(plugins_dir)
            if fn.endswith(".py") and fn != "__init__.py"
        )
    inv = {
        "motor_video": "Remotion (React + CSS 3D + Rough.js) + FFmpeg Sidechain Limpio (-14 LUFS)",
        "estilos_remotion_disponibles": [
            "prensa_macro (rack-focus inicial + párrafo 3D pop-out con subrayado Rough.js)",
            "cronica_3d (split-screen: foto 2.5D viva arriba + tablero archivo abajo con año y cita)",
            "comparativa_archivo (expediente abierto, estampilla año 0.4s + tarjetas deslizantes)",
            "dossier_citas (fondo pergamino claro #F4EFE6, plana a la izquierda y citas tipográficas gigantes)",
        ],
        "vision_y_ocr": "Tesseract OCR (spa/eng) + OpenCV + FFT 2D destramado + Real-ESRGAN x2",
        "profundidad_25d": "Separación Foreground / Inpainted Background en capas 3D",
        "plugins_activos": plugins,
    }
    return json.dumps(inv, ensure_ascii=False, indent=2)


def _buscar_auditoria_previa_reciente(modo: str, id_reel: str, horas: int = 48) -> dict | None:
    rows = _leer_rango(f"'{TAB_CREATIVO}'!A2:K")
    ahora = datetime.now(TZ_ES)
    limite = ahora - timedelta(hours=horas)
    for r in reversed(rows):
        if len(r) >= 10 and str(r[1]).strip().upper() == modo.upper() and str(r[2]).strip() == id_reel:
            try:
                dt = datetime.strptime(str(r[0])[:16], "%d/%m/%Y %H:%M").replace(tzinfo=TZ_ES)
                if dt >= limite and str(r[3]).strip() not in ("-", ""):
                    return {
                        "modo": modo,
                        "nota_1_10": int(r[3]) if str(r[3]).isdigit() else 7,
                        "redundante_con": str(r[8]),
                        "diagnostico_duro": str(r[9]),
                        "reutilizado": True,
                    }
            except Exception:
                pass
    return None


def recopilar_muestras_por_modo() -> list[dict]:
    rows = _leer_rango("'Cola_Reels'!A2:R")
    elegidos = {}
    for r in reversed(rows):
        if len(r) < 14:
            continue
        id_reel = str(r[0]).strip()
        modo = str(r[1] or "CARRUSEL").strip().upper()
        est = str(r[12] or "").strip().upper()
        vid_raw = str(r[13] or "").strip()
        if not vid_raw or est not in ("LISTO", "PROGRAMADO_APP", "PUBLICADO_APP"):
            continue
        if ID_REEL_OBJETIVO and id_reel != ID_REEL_OBJETIVO:
            continue
        if modo in elegidos and not ID_REEL_OBJETIVO:
            continue
        vid_id = vid_raw
        if vid_raw.startswith("{"):
            try:
                vid_id = str(json.loads(vid_raw).get("vidFirst") or "")
            except Exception:
                vid_id = ""
        if not vid_id:
            continue
        elegidos[modo] = {
            "id_reel": id_reel,
            "modo": modo,
            "cofradia": str(r[2] or ""),
            "vid_id": vid_id,
            "url": str(r[14] or ""),
        }
        if len(elegidos) >= 6:
            break
    return list(elegidos.values())


def recopilar_metricas_ig_por_formato() -> dict:
    rows = _leer_rango("'Metricas_Posts_IG'!A2:Z")
    resumen = {}
    for r in rows:
        if len(r) < 24:
            continue
        subf = str(r[23] or r[4] or "OTRO").strip()
        d = resumen.setdefault(subf, {"n": 0, "views": [], "reach": [], "saved": [], "shares": [], "watch_s": [], "skip": [], "dms": 0})
        d["n"] += 1
        d["views"].append(float(r[5] or 0))
        d["reach"].append(float(r[6] or 0))
        d["saved"].append(float(r[7] or 0))
        d["shares"].append(float(r[8] or 0))
        if len(r) > 15 and str(r[15]).replace(".", "", 1).isdigit():
            d["watch_s"].append(round(float(r[15]) / 1000.0, 1))
        if len(r) > 16 and str(r[16]).replace(".", "", 1).isdigit():
            d["skip"].append(float(r[16]))
        if len(r) > 24 and str(r[24]).isdigit():
            d["dms"] += int(r[24])
    out = {}
    for k, v in resumen.items():
        n = max(1, v["n"])
        out[k] = {
            "posts": v["n"],
            "media_views": round(sum(v["views"]) / n),
            "media_reach": round(sum(v["reach"]) / n),
            "media_saved": round(sum(v["saved"]) / n, 1),
            "media_shares": round(sum(v["shares"]) / n, 1),
            "avg_watch_seg": round(sum(v["watch_s"]) / len(v["watch_s"]), 1) if v["watch_s"] else "-",
            "skip_rate_3s_pct": round(sum(v["skip"]) / len(v["skip"]), 1) if v["skip"] else "-",
            "dms_archivo": v["dms"],
        }
    return out


def _extraer_json_txt(txt: str) -> dict | None:
    txt = (txt or "").strip()
    try:
        d = json.loads(txt)
    except Exception:
        m = re.search(r"\{[\s\S]*\}", txt)
        if not m:
            return None
        try:
            d = json.loads(m.group())
        except Exception:
            return None
    return d[0] if isinstance(d, list) and d else (d if isinstance(d, dict) else None)


def _analizar_video_integro_gemini(prompt: str, mp4_bytes: bytes = b"", youtube_url: str = "") -> dict | None:
    gem_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    if not gem_keys or (not mp4_bytes and not youtube_url):
        return None

    ahora = time.time()
    for mod in ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False)[:3]:
        if ahora < _GEMINI_VID_COOLDOWN.get(mod, 0):
            continue
        for k in gem_keys:
            if (k, mod) in _GEMINI_VID_AGOTADOS:
                continue
            client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=120_000))
            uploaded_file = None
            tmp_path = None
            try:
                if youtube_url:
                    part_v = types.Part.from_uri(file_uri=youtube_url, mime_type="video/mp4")
                else:
                    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
                        tf.write(mp4_bytes)
                        tmp_path = tf.name

                    uploaded_file = client.files.upload(file=tmp_path)
                    espera = 0
                    while getattr(uploaded_file.state, "name", "") == "PROCESSING" and espera < 45:
                        time.sleep(2)
                        espera += 2
                        uploaded_file = client.files.get(name=uploaded_file.name)
                    part_v = uploaded_file

                cfg_kw = {"response_mime_type": "application/json", "temperature": 0.1}
                if "3.8" in mod or "4-" in mod:
                    cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")

                resp = client.models.generate_content(
                    model=mod,
                    contents=[part_v, prompt],
                    config=types.GenerateContentConfig(**cfg_kw),
                )
                d = _extraer_json_txt(resp.text)
                if d:
                    return d
            except Exception as e:
                err = str(e)
                print(f"   [Gemini Video {mod}] {err[:120]}")
                if any(c in err for c in ("429", "RESOURCE_EXHAUSTED", "403", "API_KEY_INVALID")):
                    _GEMINI_VID_AGOTADOS.add((k, mod))
                elif any(c in err for c in ("503", "504", "UNAVAILABLE", "DEADLINE_EXCEEDED", "timed out")):
                    _GEMINI_VID_COOLDOWN[mod] = time.time() + 180
                    break
            finally:
                if uploaded_file is not None:
                    try:
                        client.files.delete(name=uploaded_file.name)
                    except Exception:
                        pass
                if tmp_path and os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except Exception:
                        pass

    return None


def _analizar_tira_frames_respaldo(prompt_base: str, tira_jpg: bytes) -> dict | None:
    if not tira_jpg:
        return None
    b64 = base64.b64encode(tira_jpg).decode("utf-8")
    prompt_v = (
        prompt_base
        + "\nNOTA: Estás viendo una tira con 4 fotogramas clave del vídeo (inicio, 2.5s, mitad y cierre). "
        "Evalúa la calidad visual, composición, tipografía, encuadre y posibles defectos visibles en los 4 cuadros."
    )
    groq_k = os.environ.get("GROQ_API_KEY", "").split(",")[0].strip()
    if groq_k:
        for mod_g in ia_comite.descubrir_modelos_groq(es_vision=True)[:2]:
            try:
                pay = {
                    "model": mod_g,
                    "temperature": 0.1,
                    "max_tokens": 900,
                    "response_format": {"type": "json_object"},
                    "messages": [{
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt_v},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                        ],
                    }],
                }
                if "qwen" in mod_g.lower():
                    pay["reasoning_effort"] = "none"
                r = cffi_requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {groq_k}", "Content-Type": "application/json"},
                    json=pay, timeout=28,
                )
                if r.status_code == 200:
                    d = _extraer_json_txt(r.json()["choices"][0]["message"].get("content") or "")
                    if d and "nota_1_10" in d:
                        print(f"   ✓ Respaldo visual demo con Groq Vision ({mod_g})")
                        return d
            except Exception:
                pass

    or_k = os.environ.get("OPENROUTER_API_KEY", "").split(",")[0].strip()
    if or_k:
        for mod_o in ia_comite.descubrir_modelos_openrouter_gratis(es_vision=True)[:2]:
            try:
                r = cffi_requests.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={"Authorization": f"Bearer {or_k}", "Content-Type": "application/json"},
                    json={
                        "model": mod_o,
                        "temperature": 0.1,
                        "max_tokens": 900,
                        "messages": [{
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt_v},
                                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                            ],
                        }],
                    },
                    timeout=30,
                )
                if r.status_code == 200:
                    d = _extraer_json_txt(r.json()["choices"][0]["message"].get("content") or "")
                    if d and "nota_1_10" in d:
                        print(f"   ✓ Respaldo visual demo con OpenRouter Vision ({mod_o})")
                        return d
            except Exception:
                pass
    return None


def _normalizar_youtube_url(url: str) -> str:
    m_sh = re.search(r"youtube\.com/shorts/([A-Za-z0-9_-]{8,15})", url)
    if m_sh:
        return f"https://www.youtube.com/watch?v={m_sh.group(1)}"
    m_be = re.search(r"youtu\.be/([A-Za-z0-9_-]{8,15})", url)
    if m_be:
        return f"https://www.youtube.com/watch?v={m_be.group(1)}"
    m_w = re.search(r"youtube\.com/watch\?v=([A-Za-z0-9_-]{8,15})", url)
    return f"https://www.youtube.com/watch?v={m_w.group(1)}" if m_w else ""


def _descubrir_reels_ig_oficiales() -> tuple[list[dict], list[dict]]:
    if not META_IG_ID or not META_ACCESS_TOKEN:
        return [], []
    cuentas_cfg = _leer_config_sistema("CUENTAS_REFERENCIA_IG")
    handles = [c.strip().lstrip("@") for c in cuentas_cfg.split(",") if c.strip()]
    if not handles:
        return [], []

    ver = meta_api.resolver_version_meta(META_IG_ID, META_ACCESS_TOKEN, sheets_svc=sheets_svc, sheet_id=SHEET_ID)
    ig_datos, obs_ig = [], []
    for h_user in handles[:4]:
        try:
            fields = f"business_discovery.username({h_user}){{username,followers_count,media.limit(6){{id,caption,media_type,media_product_type,media_url,thumbnail_url,permalink,like_count,comments_count,view_count,timestamp}}}}"
            r = cffi_requests.get(
                f"https://graph.facebook.com/{ver}/{META_IG_ID}",
                params={"fields": fields, "access_token": META_ACCESS_TOKEN},
                timeout=30,
            )
            if r.status_code == 200:
                d = r.json()
                bd = d.get("business_discovery", {})
                media_list = bd.get("media", {}).get("data", [])
                for m in media_list:
                    if m.get("media_product_type") == "REELS" or m.get("media_type") == "VIDEO":
                        ig_datos.append({
                            "id": m.get("id"),
                            "caption": m.get("caption", ""),
                            "media_url": m.get("media_url") or m.get("thumbnail_url", ""),
                            "permalink": m.get("permalink", ""),
                            "views": m.get("view_count", 0),
                            "likes": m.get(
                                "like_count", 0
                            ),
                            "username": h_user,
                        })
        except Exception as e:
            obs_ig.append(f"@{h_user}: {e}")
    return ig_datos, obs_ig


def main():
    print("=== INICIANDO AUDITOR CREATIVO MULTIMODAL DE REELS ===")
    _asegurar_pestanas()
    muestras = recopilar_muestras_por_modo()
    if not muestras:
        print("No hay muestras de reels listas para auditar.")
        return

    for m in muestras:
        modo = m["modo"]
        id_reel = m["id_reel"]
        vid_id = m["vid_id"]
        print(f"\nAuditando Reel ID: {id_reel} (Modo: {modo}, Vid: {vid_id})")
        
        prev = _buscar_auditoria_previa_reciente(modo, id_reel)
        if prev:
            print(f"   Reutilizando auditoría previa reciente para {modo} / {id_reel}")
            continue

        mp4_bytes = _descargar_drive(vid_id)
        if not mp4_bytes:
            print(f"   No se pudo descargar el vídeo {vid_id} desde Drive.")
            continue

        ins = inspeccionar_mp4_real(mp4_bytes, modo)
        if not ins.get("ok"):
            print(f"   Error inspeccionando mp4: {ins.get('error')}")
            continue

        tira_url = _subir_tira_drive(ins["tira_jpg"], f"auditoria_{modo}_{id_reel}.jpg")
        
        prompt = (
            f"Analiza este reel de historia local de Murcia (modo {modo}). "
            f"Responde en JSON estricto con las claves: nota_1_10 (int), movimiento_global (float), "
            f"movimiento_manos (float), manos_detectadas (str), diagnostico_duro (str)."
        )
        
        res_analisis = _analizar_video_integro_gemini(prompt, mp4_bytes=ins["mp4_bytes"])
        if not res_analisis:
            res_analisis = _analizar_tira_frames_respaldo(prompt, ins["tira_jpg"])

        if not res_analisis:
            res_analisis = {
                "nota_1_10": 7,
                "diagnostico_duro": "Auditoría automática de respaldo aplicada por fallo de IA visual."
            }

        row_vals = [
            datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M"),
            modo,
            id_reel,
            str(res_analisis.get("nota_1_10", 7)),
            str(ins["mov_global"]),
            str(ins["mov_manos"]),
            str(ins["manos_detectadas_frames"]),
            "-",
            "-",
            str(res_analisis.get("diagnostico_duro", "OK")),
            tira_url,
        ];
        
        if sheets_svc:
            sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_CREATIVO}'!A2:K2",
                valueInputOption="RAW",
                body={"values": [row_vals]},
            ).execute()
            print(f"   ✓ Auditoría guardada en Google Sheets para {modo}")

    print("=== AUDITOR CREATIVO FINALIZADO CON ÉXITO ===")

if __name__ == "__main__":
    main()
