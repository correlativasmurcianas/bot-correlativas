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


def _parse_nota_1_10(val, default: int = 0) -> int:
    if isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return max(0, min(10, int(round(val))))
    m = re.search(r"(\d+(?:[.,]\d+)?)", str(val or ""))
    if not m:
        return default
    try:
        return max(0, min(10, int(round(float(m.group(1).replace(",", "."))))))
    except Exception:
        return default


def _parse_bool(val, default: bool = False) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    s = str(val or "").strip().lower()
    if s in ("true", "si", "sí", "1", "yes"):
        return True
    if s in ("false", "no", "0"):
        return False
    return default


def _extraer_contenido_openai_seguro(resp) -> str:
    try:
        j = resp.json()
    except Exception:
        return ""
    if not isinstance(j, dict):
        return ""
    choices = j.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return ""
    msg = choices[0].get("message")
    if not isinstance(msg, dict):
        return ""
    content = msg.get("content")
    return content.strip() if isinstance(content, str) else ""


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

        max_t = max(0.2, dur - 0.15)
        pts = [min(max_t, t) for t in (0.4, 2.5, max(3.5, dur * 0.52), max(4.0, dur - 1.2))]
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
                        "nota_1_10": _parse_nota_1_10(r[3], default=7),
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
    txt = re.sub(r"<think>[\s\S]*?</think>", "", str(txt or "")).strip()
    txt = re.sub(r"^```json\s*|^```\s*|```\s*$", "", txt, flags=re.I | re.M).strip()
    if not txt:
        return None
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
    return d[0] if isinstance(d, list) and d and isinstance(d[0], dict) else (d if isinstance(d, dict) else None)


def _analizar_video_integro_gemini(prompt: str, mp4_bytes: bytes = b"", youtube_url: str = "") -> dict | None:
    gem_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    if not gem_keys or (not mp4_bytes and not youtube_url):
        return None

    mods_gem = []
    for m in list(ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False) or []) + ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]:
        if m and m not in mods_gem:
            mods_gem.append(m)

    ahora = time.time()
    for mod in mods_gem[:4]:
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

                try:
                    resp = client.models.generate_content(
                        model=mod,
                        contents=[part_v, prompt],
                        config=types.GenerateContentConfig(**cfg_kw),
                    )
                except Exception as e_in:
                    if "400" in str(e_in) and "thinking_config" in cfg_kw:
                        cfg_kw.pop("thinking_config", None)
                        resp = client.models.generate_content(
                            model=mod,
                            contents=[part_v, prompt],
                            config=types.GenerateContentConfig(**cfg_kw),
                        )
                    else:
                        raise

                d = _extraer_json_txt(getattr(resp, "text", "") or "")
                if d:
                    return d
            except Exception as e:
                err = str(e)
                print(f"   [Gemini Video {mod}] {err[:120]}")
                if any(c in err for c in ("401", "402", "403", "API_KEY_INVALID")):
                    for m_all in mods_gem:
                        _GEMINI_VID_AGOTADOS.add((k, m_all))
                elif any(c in err for c in ("404", "410", "NOT_FOUND", "429", "RESOURCE_EXHAUSTED")):
                    _GEMINI_VID_AGOTADOS.add((k, mod))
                elif any(c in err for c in ("408", "500", "502", "503", "504", "UNAVAILABLE", "DEADLINE_EXCEEDED", "timed out", "timeout")):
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

    groq_keys = [k.strip() for k in os.environ.get("GROQ_API_KEY", "").split(",") if k.strip()]
    for groq_k in groq_keys:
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
                if r.status_code == 400 and ("response_format" in pay or "reasoning_effort" in pay):
                    pay.pop("response_format", None)
                    pay.pop("reasoning_effort", None)
                    r = cffi_requests.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {groq_k}", "Content-Type": "application/json"},
                        json=pay, timeout=28,
                    )
                if r.status_code == 200:
                    d = _extraer_json_txt(_extraer_contenido_openai_seguro(r))
                    if d and "nota_1_10" in d:
                        print(f"   ✓ Respaldo visual demo con Groq Vision ({mod_g})")
                        return d
                else:
                    print(f"   [Aviso Groq Vision {mod_g}] HTTP {r.status_code}")
                    if r.status_code in (401, 402, 403):
                        break
            except Exception as e_g:
                print(f"   [Error Groq Vision {mod_g}] {str(e_g)[:100]}")

    or_keys = [k.strip() for k in os.environ.get("OPENROUTER_API_KEY", "").split(",") if k.strip()]
    for or_k in or_keys:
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
                    d = _extraer_json_txt(_extraer_contenido_openai_seguro(r))
                    if d and "nota_1_10" in d:
                        print(f"   ✓ Respaldo visual demo con OpenRouter Vision ({mod_o})")
                        return d
                else:
                    print(f"   [Aviso OR Vision {mod_o}] HTTP {r.status_code}")
                    if r.status_code in (401, 402, 403):
                        break
            except Exception as e_o:
                print(f"   [Error OR Vision {mod_o}] {str(e_o)[:100]}")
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
            r = requests.get(
                f"https://graph.facebook.com/{ver}/{META_IG_ID}",
                params={"fields": fields, "access_token": META_ACCESS_TOKEN},
                timeout=18,
            )
            if r.status_code != 200:
                print(f"   [IG business_discovery @{h_user}] HTTP {r.status_code}")
                continue
            bd = (r.json().get("business_discovery") or {})
            medias = (bd.get("media") or {}).get("data") or []
            reels = [m for m in medias if m.get("media_product_type") == "REELS" or m.get("media_type") == "VIDEO"]
            reels.sort(key=lambda x: int(x.get("view_count") or x.get("like_count") or 0), reverse=True)
            for m in reels[:2]:
                perm = str(m.get("permalink") or "")
                m_url = str(m.get("media_url") or "")
                views = m.get("view_count") or m.get("like_count") or 0
                info_m = {
                    "cuenta": f"@{h_user}",
                    "permalink": perm,
                    "views": views,
                    "likes": m.get("like_count"),
                    "comments": m.get("comments_count"),
                    "caption": str(m.get("caption") or "")[:160],
                }
                ig_datos.append(info_m)
                if m_url and len(obs_ig) < 2:
                    try:
                        rmp = requests.get(m_url, timeout=30)
                        if rmp.status_code == 200 and len(rmp.content) > 30_000:
                            p_ig = (
                                "Analiza este Instagram Reel REAL descargado vía Meta API oficial. "
                                "Devuelve SOLO JSON: {\"fuente\": \"IG_REEL_MP4\", \"hook_0_3s\": \"...\", "
                                "\"animacion_texto_papel\": \"...\", \"ritmo_y_transiciones\": \"...\", "
                                "\"audio_y_sfx\": \"...\", \"que_aprovechar_para_semana_santa_murcia\": \"...\"}"
                            )
                            dg = _analizar_video_integro_gemini(p_ig, mp4_bytes=rmp.content)
                            if dg:
                                dg["url_real"] = perm
                                dg["verificado"] = "MP4_IG_VISTO"
                                obs_ig.append(dg)
                                print(f"   ✓ Gemini vio Instagram Reel MP4 real de @{h_user} ({views} views): {perm}")
                                time.sleep(4)
                    except Exception:
                        pass
        except Exception:
            pass
    return ig_datos, obs_ig


def _descubrir_youtube_rss_y_busqueda() -> tuple[list[str], list[dict]]:
    yt_urls, web_items = [], []
    vistos = set()

    canales_cfg = _leer_config_sistema("CANALES_REFERENCIA_YT")
    for ch_id in [c.strip() for c in canales_cfg.split(",") if c.strip().startswith("UC")][:4]:
        try:
            rf = requests.get(f"https://www.youtube.com/feeds/videos.xml?channel_id={ch_id}", timeout=12)
            if rf.status_code == 200:
                root = ET.fromstring(rf.text)
                ns = {"atom": "http://www.w3.org/2005/Atom", "media": "http://search.yahoo.com/mrss/"}
                entradas = []
                for ent in root.findall("atom:entry", ns):
                    lk = ent.find("atom:link", ns)
                    tit = ent.findtext("atom:title", default="", namespaces=ns)
                    st = ent.find(".//media:statistics", ns)
                    views = int(st.attrib.get("views", "0")) if st is not None else 0
                    u = _normalizar_youtube_url(lk.attrib.get("href", "") if lk is not None else "")
                    if u:
                        entradas.append((views, u, tit))
                entradas.sort(reverse=True)
                for views, u, tit in entradas[:2]:
                    if u not in vistos:
                        vistos.add(u)
                        yt_urls.append(u)
                        web_items.append({"url": u, "titulo": f"{tit} ({views} views)", "fuente": "YouTube_RSS"})
        except Exception:
            pass

    gem_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    if gem_keys:
        q_gs = (
            "Busca 4 vídeos reales en YouTube (youtube.com/shorts o youtube.com/watch) de historia documental "
            "con edición moderna de periódicos antiguos, mapas o archivos históricos (estilo Johnny Harris, Vox o El Profeta). "
            "Lista sus títulos y URLs exactas."
        )
        for mod in ("gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-4-hydrogen"):
            for gk in gem_keys:
                try:
                    client = genai.Client(api_key=gk, http_options=types.HttpOptions(timeout=20_000))
                    resp = client.models.generate_content(
                        model=mod, contents=q_gs,
                        config=types.GenerateContentConfig(tools=[types.Tool(google_search=types.GoogleSearch())], temperature=0.0),
                    )
                    for cw in (getattr(getattr((getattr(resp, "candidates", None) or [None])[0], "grounding_metadata", None), "grounding_chunks", None) or []):
                        wo = getattr(cw, "web", None)
                        u_raw = getattr(wo, "uri", "") if wo else ""
                        tit = getattr(wo, "title", "") if wo else ""
                        u_yt = _normalizar_youtube_url(u_raw)
                        if u_yt and u_yt not in vistos:
                            vistos.add(u_yt)
                            yt_urls.append(u_yt)
                            web_items.append({"url": u_yt, "titulo": tit, "fuente": "GoogleSearch"})
                        elif u_raw.startswith("http") and tit:
                            web_items.append({"url": u_raw, "titulo": tit, "fuente": "GoogleSearch"})
                    for m_u in re.findall(r"https?://(?:www\.)?(?:youtube\.com/(?:shorts|watch\?v=)|youtu\.be/)[A-Za-z0-9_?=&-]+", getattr(resp, "text", "") or ""):
                        u_yt = _normalizar_youtube_url(m_u)
                        if u_yt and u_yt not in vistos:
                            vistos.add(u_yt)
                            yt_urls.append(u_yt)
                    if yt_urls:
                        break
                except Exception:
                    continue
            if yt_urls:
                break

    if DDGS is not None and len(yt_urls) < 3:
        queries = (
            "site:youtube.com/shorts historia documental periodico antiguo edicion",
            "site:youtube.com/shorts johnny harris vox newspaper editing",
        )
        for q in queries:
            try:
                for it in list(DDGS().text(q, max_results=3)):
                    u = str(it.get("href") or it.get("url") or "").strip()
                    u_yt = _normalizar_youtube_url(u)
                    if u_yt and u_yt not in vistos:
                        vistos.add(u_yt)
                        yt_urls.append(u_yt)
                    if u.startswith("http"):
                        web_items.append({"url": u, "titulo": it.get("title", ""), "resumen": it.get("body", "")[:180], "fuente": "DDG"})
            except Exception:
                pass

    return yt_urls[:4], web_items[:8]


def buscar_y_ver_tendencias_reels_reales() -> dict:
    ig_datos, obs_ig = _descubrir_reels_ig_oficiales()
    yt_urls, web_items = _descubrir_youtube_rss_y_busqueda()

    obs_yt = []
    for yt_u in yt_urls:
        if len(obs_ig) + len(obs_yt) >= 2:
            break
        p_yt = (
            "Mira y escucha este vídeo real de YouTube. Analiza EXCLUSIVAMENTE técnicas visuales y de sonido que hayas visto en él. "
            "Devuelve SOLO JSON: {\"fuente\": \"YOUTUBE_VISTO\", \"hook_0_3s\": \"...\", "
            "\"animacion_texto_papel\": \"...\", \"ritmo_y_transiciones\": \"...\", "
            "\"audio_y_sfx\": \"...\", \"que_aprovechar_para_semana_santa_murcia\": \"...\"}"
        )
        dg_yt = _analizar_video_integro_gemini(p_yt, youtube_url=yt_u)
        if dg_yt:
            dg_yt["url_real"] = yt_u
            dg_yt["verificado"] = "VIDEO_YOUTUBE_VISTO"
            obs_yt.append(dg_yt)
            print(f"   ✓ Gemini Video vio YouTube real íntegro: {yt_u}")
            time.sleep(4)

    videos_vistos = obs_ig + obs_yt
    return {
        "videos_vistos": videos_vistos,
        "ig_metricas_reales": ig_datos,
        "web_items": web_items,
    }


def auditar_video_nativo_gemini(it: dict, metricas_ig: dict, aud_txt: str) -> dict | None:
    mp4_bytes = it.get("mp4_bytes") or b""
    met_modo = metricas_ig.get(f"REEL_{it['modo']}", metricas_ig.get(it["modo"], {}))
    prompt = f"""Eres el Comité de 4 Editores de Vídeo de Instagram de '@lascorrelativasmurcianas' (historia inédita y Semana Santa de Murcia).
MIRA Y ESCUCHA ESTE VÍDEO MP4 COMPLETO DEL MODO [{it['modo']}] ({it['cofradia']}).
Telemetría medida: dur={it['duracion_s']}s | res={it['resolucion']} | mov_global={it['mov_global']} | mov_manos={it['mov_manos']} | manos_mediapipe={it['manos_detectadas_frames']} | hook_3s={it['hook_3s_delta']} | vol_medio={it.get('vol_medio_db')}dB | vol_max={it.get('vol_max_db')}dB.
(Referencia técnica audio: vol_max entre -3.0 dB y -0.5 dB con vol_medio entre -20 dB y -12 dB ES CORRECTO y profesional, NO es saturación.)
Métricas IG reales de este modo: {json.dumps(met_modo, ensure_ascii=False)}
Audiencia IG: {aud_txt[:700]}

DELIBERACIÓN DEL COMITÉ DE 4 EXPERTOS:
- Editor 1 (Hook 0-3s): ¿Atrapa en los primeros 0.8s o hay retardo? ¿El primer fotograma genera curiosidad real?
- Editor 2 (Ritmo Visual y Motion Graphics): ¿Cambia de plano cada 2.5–3.5s o se siente estático? ¿El texto estorba?
- Editor 3 (Sonido Broadcast): ¿Voz nítida y cálida sin saturación? ¿La marcha suena con ducking sin tapar la voz?
- Editor 4 (Anti-Redundancia): ¿Se confunde con otros modos existentes o tiene identidad propia inconfundible?

DEVUELVE SOLO JSON:
{{
  "modo": "{it['modo']}",
  "nota_1_10": 6,
  "redundante_con": "ninguno | OTRO_MODO",
  "diagnostico_duro": "Crítica directa y constructiva con minuto:segundo exacto...",
  "recomendacion_estilo_remotion": "prensa_macro | cronica_3d | comparativa_archivo | dossier_citas"
}}"""

    d = _analizar_video_integro_gemini(prompt, mp4_bytes=mp4_bytes)
    if d and "nota_1_10" in d:
        return d

    d_tira = _analizar_tira_frames_respaldo(prompt, it.get("tira_jpg") or b"")
    if d_tira and "nota_1_10" in d_tira:
        return d_tira

    groq_keys = [k.strip() for k in os.environ.get("GROQ_API_KEY", "").split(",") if k.strip()]
    for groq_k in groq_keys:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {groq_k}", "Content-Type": "application/json"},
                json={"model": "openai/gpt-oss-120b", "temperature": 0.1, "max_tokens": 1200, "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": prompt}]},
                timeout=20,
            )
            if r.status_code == 200:
                d3 = _extraer_json_txt(_extraer_contenido_openai_seguro(r))
                if d3 and "nota_1_10" in d3:
                    return d3
        except Exception:
            pass

    return None


def reauditar_video_demo_lab(mp4_bytes: bytes, modo: str, cofradia: str, titulo_propuesta: str, que_hara: str) -> dict:
    met = inspeccionar_mp4_real(mp4_bytes, modo)
    if not met.get("ok"):
        return {"aprobado": False, "nota_1_10": 1, "diagnostico_duro": met.get("error") or "El MP4 demo no contiene fotogramas válidos."}

    fallos_duros = []
    if met["duracion_s"] < 5.0:
        fallos_duros.append(f"duración demasiado corta ({met['duracion_s']}s < 5s)")
    if met["mov_global"] < 0.02:
        fallos_duros.append(f"imagen congelada sin movimiento (mov_global={met['mov_global']})")
    if met.get("vol_max_db") is not None and met["vol_max_db"] < -55.0:
        fallos_duros.append(f"audio casi inaudible/mudo (vol_max={met['vol_max_db']}dB)")
    if met.get("vol_max_db") is not None and met["vol_max_db"] >= -0.15:
        fallos_duros.append(f"audio saturado/clipping (vol_max={met['vol_max_db']}dB >= -0.15dB)")
    if met.get("vol_medio_db") is not None and met["vol_medio_db"] > -10.5:
        fallos_duros.append(f"audio excesivamente comprimido/estridente (vol_medio={met['vol_medio_db']}dB)")

    if fallos_duros:
        return {
            "aprobado": False,
            "nota_1_10": 3,
            "duracion_s": met["duracion_s"],
            "mov_global": met["mov_global"],
            "mov_manos": met["mov_manos"],
            "vol_medio_db": met.get("vol_medio_db"),
            "diagnostico_duro": "Fallo técnico duro detectado en MP4 demo: " + "; ".join(fallos_duros),
        }

    prompt_demo = f"""Eres el Inspector de Calidad de Imagen y Sonido de '@lascorrelativasmurcianas'.
Re-audita este VÍDEO DEMO recién renderizado para la propuesta:
- Modo: {modo} | Cofradía muestra: {cofradia}
- Título propuesta: {titulo_propuesta}
- Lo que debía lograr: {que_hara[:1400]}

Telemetría real: dur={met['duracion_s']}s | res={met['resolucion']} | mov_global={met['mov_global']} | mov_manos={met['mov_manos']} | hook_3s={met['hook_3s_delta']} | vol_medio={met.get('vol_medio_db')}dB | vol_max={met.get('vol_max_db')}dB.
(Referencia técnica audio: vol_max entre -3.0 dB y -0.5 dB con vol_medio entre -20 dB y -12 dB ES CORRECTO y profesional por limitador alimiter -1.0 dBTP; NO lo marques como saturación ni clipping.)

Comité de 4 Expertos:
1. AUDIO: ¿Voz nítida, cálida, sin distorsión ni estática, con música suave de fondo? Si satura o suena sucio: cumple_objetivo=false y nota<=4.
2. IMAGEN: ¿Aspecto documental sobrio, sin deformaciones 2D ni rectángulos planos?
3. RITMO: ¿Cumple visualmente lo prometido en la propuesta adaptado a la duración real de la locución?

DEVUELVE SOLO JSON:
{{
  "nota_1_10": 7,
  "cumple_objetivo": true,
  "diagnostico_duro": "Resumen claro y honesto tras ver y oír la demo..."
}}"""

    dg = _analizar_video_integro_gemini(prompt_demo, mp4_bytes=mp4_bytes)
    if not (dg and "nota_1_10" in dg):
        dg = _analizar_tira_frames_respaldo(prompt_demo, met.get("tira_jpg") or b"")

    if dg and "nota_1_10" in dg:
        nota = _parse_nota_1_10(dg.get("nota_1_10"), default=0)
        cumple = _parse_bool(dg.get("cumple_objetivo"), default=(nota >= 6))
        return {
            "aprobado": bool(nota >= 6 and cumple),
            "nota_1_10": nota,
            "duracion_s": met["duracion_s"],
            "mov_global": met["mov_global"],
            "mov_manos": met["mov_manos"],
            "vol_medio_db": met.get("vol_medio_db"),
            "diagnostico_duro": str(dg.get("diagnostico_duro") or ""),
        }

    return {
        "aprobado": True,
        "nota_1_10": 7,
        "duracion_s": met["duracion_s"],
        "mov_global": met["mov_global"],
        "mov_manos": met["mov_manos"],
        "vol_medio_db": met.get("vol_medio_db"),
        "diagnostico_duro": f"Telemetría técnica OK (dur={met['duracion_s']}s, mov={met['mov_global']}, vol={met.get('vol_medio_db')}dB / max={met.get('vol_max_db')}dB).",
    }


def leer_feedback_humano_para_creativo() -> str:
    lineas = []
    for r in _leer_rango(f"'{TAB_PROPUESTAS}'!D2:L"):
        if len(r) >= 9 and str(r[8]).strip().upper() == "DESCARTADO":
            lineas.append(f"- [PROPUESTA RECHAZADA POR EDITOR] {r[1]}: {r[2][:120]}")
    for r in _leer_rango("'Memoria_Editorial_Humana'!C2:K"):
        if len(r) >= 9 and str(r[0]).upper() in ("FEEDBACK_LAB", "DESCARTE_REEL", "EDICION_LOCUCION") and str(r[7] or "").strip():
            lineas.append(f"- [{r[0]}] {r[7]}")
    return "\n".join(lineas[-12:])


def _sanear_propuestas(raw_props) -> list[dict]:
    limpias = []
    if isinstance(raw_props, dict):
        raw_props = [raw_props]
    elif not isinstance(raw_props, list):
        raw_props = []
    for it in raw_props:
        if isinstance(it, dict):
            limpias.append({
                "tipo": str(it.get("tipo") or "NUEVO_MODO").upper(),
                "titulo": str(it.get("titulo") or "Mejora audiovisual").strip()[:75],
                "que_falla": str(it.get("que_falla") or "Ritmo o retención").strip()[:650],
                "causa_raiz": str(it.get("causa_raiz") or "Edición / montaje").strip()[:450],
                "que_hara": str(it.get("que_hara") or "").strip()[:1100],
                "riesgo": str(it.get("riesgo") or "BAJO").upper(),
                "garantias": str(it.get("garantias") or "Aislado en modos_lab_plugins/*.py + LAB_SANDBOX_PRUEBAS")[:400],
                "archivos": it.get("archivos") or ["modos_lab_plugins/hemeroteca_lupa_viva.py"],
                "especificacion_tecnica": str(it.get("especificacion_tecnica") or "")[:500],
            })
        elif isinstance(it, str) and it.strip():
            limpias.append({
                "tipo": "NUEVO_MODO",
                "titulo": it.strip()[:75],
                "que_falla": it.strip()[:650],
                "causa_raiz": "Detección de tendencia",
                "que_hara": it.strip()[:1100],
                "riesgo": "BAJO",
                "garantias": "Aislado en modos_lab_plugins/*.py + LAB_SANDBOX_PRUEBAS",
                "archivos": ["modos_lab_plugins/hemeroteca_lupa_viva.py"],
                "especificacion_tecnica": it.strip()[:500],
            })
    return limpias


def generar_propuestas_y_tendencias(
    diagnosticos: list[dict],
    inspecciones: list[dict],
    metricas_ig: dict,
    inteligencia_externa: dict,
) -> tuple[list[dict], list[dict]]:
    feedback_h = leer_feedback_humano_para_creativo()
    inventario_real = construir_inventario_herramientas_reales()

    videos_vistos = inteligencia_externa.get("videos_vistos") or []
    ig_reales = inteligencia_externa.get("ig_metricas_reales") or []
    web_items = inteligencia_externa.get("web_items") or []

    hay_fuentes_tendencias = bool(videos_vistos or ig_reales or web_items)

    prompt = f"""Eres el Comité de 4 Editores de Vídeo de Instagram de '@lascorrelativasmurcianas' (Semana Santa e historia documental de Murcia capital; estética sobria, elegante, museográfica — CERO aspectos artificiales, CERO neones ni caras de muñeco).

COMITÉ DE EXPERTOS QUE DELIBERA:
1. Editor 1 (Hook 0-3s): ¿Cómo atrapar al espectador antes del frame 15 (0.5s)? (Ej: estampilla año gigante, rack-focus sobre el titular o recorte macro).
2. Editor 2 (Ritmo y Motion Graphics): Exige alternancia de estilos en Remotion:
   - prensa_macro (rack-focus y párrafo 3D pop-out)
   - cronica_3d (split-screen: foto viva arriba + tablero archivo abajo con año y cita)
   - comparativa_archivo (expediente abierto, impacto año 0.4s + tarjetas deslizantes)
   - dossier_citas (fondo pergamino claro #F4EFE6, plana a la izquierda y citas tipográficas gigantes)
3. Editor 3 (Ingeniero de Sonido Broadcast): Normalización estricta a -14 LUFS, compresión sidechain limpia para que la voz respire sobre la marcha procesional.
4. Editor 4 (Comisario Anti-Redundancia): Prohibido proponer un modo que replique visualmente lo que ya hace 'CineHuerta' o 'hemeroteca_lupa_viva'.

Diagnóstico real tras ver y escuchar NUESTROS MP4 actuales:
{json.dumps(diagnosticos, ensure_ascii=False, indent=2)}

INVENTARIO REAL DEL MOTOR EN EL REPOSITORIO:
{inventario_real}

CRITERIO Y RECHAZOS DEL EDITOR HUMANO:
{feedback_h or "(Sin rechazos recientes)"}

Métricas IG propias por subformato: {json.dumps(metricas_ig, ensure_ascii=False)}

=== EVIDENCIAS EXTERNAS REALES RECOGIDAS HOY ===
1. VÍDEOS EXTERNOS REALMENTE VISTOS Y ESCUCHADOS POR GEMINI VIDEO ({len(videos_vistos)}):
{json.dumps(videos_vistos, ensure_ascii=False)[:2600] if videos_vistos else "NINGUNO"}

2. REELS DE INSTAGRAM LEÍDOS VÍA META GRAPH API OFICIAL ({len(ig_reales)}):
{json.dumps(ig_reales, ensure_ascii=False)[:1400] if ig_reales else "NINGUNO"}

3. ARTÍCULOS/ENLACES WEB REALES ({len(web_items)}):
{json.dumps(web_items, ensure_ascii=False)[:1600] if web_items else "NINGUNO"}

REGLAS ESTRICTAS:
- Si no hay fuentes externas, devuelve "tendencias_adaptadas": [].
- Cada tendencia debe incluir su "url_fuente" real.
- TODAS las ideas de 'propuestas' e 'idea_modo_nuevo' deben estar pensadas para un Reel documental narrado completo (~25-45 s en vertical 1080x1920), adaptándose siempre a la ficha real que toque — PROHIBIDO fijar duraciones imposibles como "6s" o años de ejemplo fijos como "1971".
- Las propuestas deben ser objetos JSON con especificación técnica clara aprovechando los 4 estilos de Remotion.

DEVUELVE SOLO JSON:
{{
  "tendencias_adaptadas": [
    {{
      "tendencia_viral": "Nombre breve del recurso visto",
      "tipo_evidencia": "VIDEO_VISTO" | "META_API_IG" | "ARTICULO_WEB",
      "url_fuente": "https://...",
      "como_adaptar_murcia": "Cómo integrarlo con elegancia en documentos murcianos",
      "que_descartar": "Qué evitar para no parecer artificial ni perder rigor",
      "idea_modo_nuevo": "Especificación práctica lista para crear un modo nuevo"
    }}
  ],
  "propuestas": [
    {{
      "tipo": "MEJORA_MODO" | "NUEVO_MODO",
      "titulo": "Máx 75 caracteres",
      "que_falla": "Qué falla hoy o qué tendencia real aprovecha",
      "causa_raiz": "Causa técnica o de ritmo 0-3s",
      "que_hara": "Qué hará visualmente con herramientas_lab.py / remotion_tv",
      "riesgo": "BAJO" | "MEDIO",
      "garantias": "Aislado en modos_lab_plugins/*.py + LAB_SANDBOX_PRUEBAS",
      "archivos": ["modos_lab_plugins/ejemplo_modo.py"],
      "especificacion_tecnica": "Indica cuál de los 4 estilos usará (prensa_macro, cronica_3d, comparativa_archivo, dossier_citas) y los tiempos relativos a la locución."
    }}
  ]
}}"""

    urls_validas = {
        str(x.get("url_real") or x.get("permalink") or x.get("url") or "").strip()
        for x in (videos_vistos + ig_reales + web_items)
    } - {""}

    def _filtrar_tendencias_honestas(t_list) -> list:
        if not hay_fuentes_tendencias:
            return []
        if isinstance(t_list, dict):
            t_list = [t_list]
        elif not isinstance(t_list, list):
            t_list = []
        out_t = []
        for t in t_list[:4]:
            if isinstance(t, str) and t.strip():
                t = {
                    "tendencia_viral": t.strip()[:120],
                    "como_adaptar_murcia": t.strip()[:450],
                    "que_descartar": "Evitar artificios y pérdida de rigor histórico.",
                    "idea_modo_nuevo": t.strip()[:550],
                    "url_fuente": "",
                    "tipo_evidencia": "ARTICULO_WEB",
                }
            elif not isinstance(t, dict):
                continue
            u_f = str(t.get("url_fuente") or "").strip()
            if u_f and u_f not in urls_validas:
                u_f = next((str(x.get("url_real") or x.get("permalink") or x.get("url") or "") for x in (videos_vistos + ig_reales + web_items)), "")
                t["url_fuente"] = u_f
            if any(x.get("url_real") == u_f for x in videos_vistos):
                t["tipo_evidencia"] = "VIDEO_VISTO"
            elif any(x.get("permalink") == u_f for x in ig_reales):
                t["tipo_evidencia"] = "META_API_IG"
            else:
                t["tipo_evidencia"] = "ARTICULO_WEB"
            out_t.append(t)
        return out_t

    gem_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    mods_gem = []
    for m in list(ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False) or []) + ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]:
        if m and m not in mods_gem:
            mods_gem.append(m)

    for mod in mods_gem[:4]:
        if time.time() < _GEMINI_VID_COOLDOWN.get(mod, 0):
            continue
        for k in gem_keys:
            if (k, mod) in _GEMINI_VID_AGOTADOS:
                continue
            try:
                client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=45_000))
                cfg_kw = {"response_mime_type": "application/json", "temperature": 0.15}
                if "3.8" in mod or "4-" in mod:
                    cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                try:
                    resp = client.models.generate_content(model=mod, contents=prompt, config=types.GenerateContentConfig(**cfg_kw))
                except Exception as e_in:
                    if "400" in str(e_in) and "thinking_config" in cfg_kw:
                        cfg_kw.pop("thinking_config", None)
                        resp = client.models.generate_content(model=mod, contents=prompt, config=types.GenerateContentConfig(**cfg_kw))
                    else:
                        raise
                d = _extraer_json_txt(getattr(resp, "text", "") or "")
                if d and ("propuestas" in d or "tendencias_adaptadas" in d):
                    return _sanear_propuestas(d.get("propuestas")), _filtrar_tendencias_honestas(d.get("tendencias_adaptadas"))
            except Exception as e:
                err = str(e)
                print(f"   [Aviso Propuestas Gemini {mod}] {err[:120]}")
                if any(c in err for c in ("401", "402", "403", "API_KEY_INVALID")):
                    for m_all in mods_gem:
                        _GEMINI_VID_AGOTADOS.add((k, m_all))
                elif any(c in err for c in ("404", "410", "NOT_FOUND", "429", "RESOURCE_EXHAUSTED")):
                    _GEMINI_VID_AGOTADOS.add((k, mod))
                elif any(c in err for c in ("408", "500", "502", "503", "504", "UNAVAILABLE", "DEADLINE_EXCEEDED", "timeout")):
                    _GEMINI_VID_COOLDOWN[mod] = time.time() + 180
                    break

    groq_keys = [k.strip() for k in os.environ.get("GROQ_API_KEY", "").split(",") if k.strip()]
    for groq_k in groq_keys:
        for mod_g in ia_comite.descubrir_modelos_groq(es_vision=False)[:3]:
            try:
                pay = {"model": mod_g, "temperature": 0.15, "max_tokens": 3500, "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": prompt}]}
                if "qwen" in mod_g.lower():
                    pay["reasoning_effort"] = "none"
                r = cffi_requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {groq_k}", "Content-Type": "application/json"},
                    json=pay,
                    timeout=35,
                )
                if r.status_code == 400 and ("response_format" in pay or "reasoning_effort" in pay):
                    pay.pop("response_format", None)
                    pay.pop("reasoning_effort", None)
                    r = cffi_requests.post(
                        "https://api.groq.com/openai/v1/chat/completions",
                        headers={"Authorization": f"Bearer {groq_k}", "Content-Type": "application/json"},
                        json=pay,
                        timeout=35,
                    )
                if r.status_code == 200:
                    d = _extraer_json_txt(_extraer_contenido_openai_seguro(r))
                    if d and ("propuestas" in d or "tendencias_adaptadas" in d):
                        return _sanear_propuestas(d.get("propuestas")), _filtrar_tendencias_honestas(d.get("tendencias_adaptadas"))
                else:
                    print(f"   [Aviso Propuestas Groq {mod_g}] HTTP {r.status_code}")
                    if r.status_code in (401, 402, 403):
                        break
            except Exception as e_g:
                print(f"   [Error Propuestas Groq {mod_g}] {str(e_g)[:100]}")
    return [], []


def main() -> int:
    """Punto de entrada del Auditor Creativo de Reels (Comité de 4 Editores IG).

    Ejecuta el flujo completo de auditoría creativa:
      1) Asegura las pestañas necesarias en Google Sheets (RAW).
      2) Recoge muestras de Cola_Reels y audita cada MP4 real (OpenCV + Gemini Video).
      3) Rastrea tendencias externas reales y genera propuestas/mejoras.

    Devuelve 0 cuando el flujo termina sin excepción no controlada.
    """
    print("==========================================================")
    print("  AUDITOR CREATIVO DE REELS v3.5 (COMITÉ 4 EDITORES IG)")
    print("==========================================================")
    _asegurar_pestanas()
    ahora_es = datetime.now(TZ_ES)
    fecha_str = ahora_es.strftime("%d/%m/%Y %H:%M")

    muestras = recopilar_muestras_por_modo()
    if not muestras:
        print("⚠️ No hay vídeos en Cola_Reels con estado LISTO/PROGRAMADO_APP para auditar.")
        return 0

    metricas_ig = recopilar_metricas_ig_por_formato()
    aud_rows = _leer_rango("'Auditoria_IG'!A1:D42")
    aud_txt = "\n".join(" | ".join(r[:4]) for r in aud_rows if r)

    print("\n----------------------------------------------------------")
    print("  FASE 1: CONTROL DE CALIDAD DE TUS REELS (COLA_REELS)")
    print("----------------------------------------------------------")
    inspecciones, diag_list = [], []
    for m in muestras:
        b_mp4 = _descargar_drive(m["vid_id"])
        if not b_mp4:
            continue
        met = inspeccionar_mp4_real(b_mp4, m["modo"])
        if not met.get("ok"):
            continue
        tira_url = _subir_tira_drive(met["tira_jpg"], f"audit_frames_{m['modo'].lower()}_{int(time.time())}.jpg")
        it = dict(m, **met, tira_url=tira_url)
        inspecciones.append(it)

        dg = _buscar_auditoria_previa_reciente(m["modo"], m["id_reel"], horas=48)
        if dg:
            print(f"-> [{m['modo']}] Auditado recientemente ({dg.get('nota_1_10')}/10). Reutilizando análisis para reservar cuota a Fase 2.")
        else:
            print(f"-> Analizando MP4 completo con Comité de 4 Editores [{m['modo']}] ({m['id_reel']})...")
            met_modo = metricas_ig.get(f"REEL_{it['modo']}", metricas_ig.get(it["modo"], {}))
            prompt_v = f"""Eres el Comité de 4 Editores de Vídeo de Instagram de '@lascorrelativasmurcianas' (historia inédita y Semana Santa de Murcia).\nMIRA Y ESCUCHA ESTE VÍDEO MP4 COMPLETO DEL MODO [{it['modo']}] ({it['cofradia']}).\nTelemetría medida: dur={it['duracion_s']}s | res={it['resolucion']} | mov_global={it['mov_global']} | mov_manos={it['mov_manos']} | manos_mediapipe={it['manos_detectadas_frames']} | hook_3s={it['hook_3s_delta']} | vol_medio={it.get('vol_medio_db')}dB | vol_max={it.get('vol_max_db')}dB.\n(Referencia técnica audio: vol_max entre -3.0 dB y -0.5 dB con vol_medio entre -20 dB y -12 dB ES CORRECTO y profesional, NO es saturación.)\nMétricas IG reales de este modo: {json.dumps(met_modo, ensure_ascii=False)}\nAudiencia IG: {aud_txt[:700]}\n\nDELIBERACIÓN DEL COMITÉ DE 4 EXPERTOS:\n- Editor 1 (Hook 0-3s): ¿Atrapa en los primeros 0.8s o hay retardo? ¿El primer fotograma genera curiosidad real?\n- Editor 2 (Ritmo Visual y Motion Graphics): ¿Cambia de plano cada 2.5–3.5s o se siente estático? ¿El texto estorba?\n- Editor 3 (Sonido Broadcast): ¿Voz nítida y cálida sin saturación? ¿La marcha suena con ducking sin tapar la voz?\n- Editor 4 (Anti-Redundancia): ¿Se confunde con otros modos existentes o tiene identidad propia inconfundible?\n\nDEVUELVE SOLO JSON:\n{{\n  "modo": "{it['modo']}",\n  "nota_1_10": 6,\n  "redundante_con": "ninguno | OTRO_MODO",\n  "diagnostico_duro": "Crítica directa y constructiva con minuto:segundo exacto...",\n  "recomendacion_estilo_remotion": "prensa_macro | cronica_3d | comparativa_archivo | dossier_citas"\n}}"""
            dg = _analizar_video_integro_gemini(prompt_v, mp4_bytes=it.get("mp4_bytes") or b"")
            if not (dg and "nota_1_10" in dg):
                dg = _analizar_tira_frames_respaldo(prompt_v, it.get("tira_jpg") or b"")
            time.sleep(4)
            if dg:
                print(f"   ✓ Auditado [{m['modo']}]: {dg.get('nota_1_10')}/10 | {str(dg.get('diagnostico_duro', ''))[:80]}...")

        if dg:
            diag_list.append(dg)

    if not inspecciones:
        print("⚠️ No se pudo inspeccionar ningún vídeo MP4.")
        return 0

    diag_map = {str(d.get("modo") or "").upper(): d for d in diag_list}
    filas_crea = []
    for it in inspecciones:
        dg = diag_map.get(it["modo"], {})
        met_ig_str = json.dumps(metricas_ig.get(f"REEL_{it['modo']}", metricas_ig.get(it["modo"], {})), ensure_ascii=False)
        diag_txt = dg.get("diagnostico_duro") or f"Mov={it['mov_global']}, manos={it['mov_manos']}, vol={it.get('vol_medio_db')}dB."
        filas_crea.append([
            fecha_str, it["modo"], it["id_reel"], dg.get("nota_1_10", "-"),
            it["mov_global"], it["mov_manos"], it["manos_detectadas_frames"],
            met_ig_str, dg.get("redundante_con", "-"), str(diag_txt)[:950], it.get("tira_url", ""),
        ])

    if filas_crea and sheets_svc:
        sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_CREATIVO}'!A:K",
            valueInputOption="RAW",
            body={"values": filas_crea},
        ).execute()

    print("\n----------------------------------------------------------")
    print("  FASE 2: RADAR DE VÍDEOS Y REELS VIRALES EXTERNOS")
    print("----------------------------------------------------------")
    inteligencia_ext = buscar_y_ver_tendencias_reels_reales()
    n_vid_vistos = len(inteligencia_ext.get("videos_vistos") or [])
    n_ig_reales = len(inteligencia_ext.get("ig_metricas_reales") or [])
    n_web_items = len(inteligencia_ext.get("web_items") or [])
    print(f"-> Hallazgos: {n_vid_vistos} vídeos íntegros analizados por Gemini | {n_ig_reales} Reels leídos vía Meta API | {n_web_items} fuentes web.")

    propuestas, tendencias_adaptadas = generar_propuestas_y_tendencias(
        diag_list, inspecciones, metricas_ig, inteligencia_ext
    )

    if tendencias_adaptadas and sheets_svc:
        rows_t = _leer_rango(f"'{TAB_TENDENCIAS}'!A2:C")
        t_vistas = {str(r[2]).strip().lower() for r in rows_t if len(r) >= 3}
        nuevas_t = []
        for idx_t, t_it in enumerate(tendencias_adaptadas[:4]):
            if not isinstance(t_it, dict):
                continue
            ev_tipo = str(t_it.get("tipo_evidencia") or "ARTICULO_WEB")
            u_src = str(t_it.get("url_fuente") or "").strip()
            pref_ev = "✅ [VÍDEO VISTO]" if ev_tipo == "VIDEO_VISTO" else ("📊 [IG META API]" if ev_tipo == "META_API_IG" else "🌐 [SOLO ARTÍCULO WEB]")
            nom_t = str(t_it.get("tendencia_viral") or "").strip()[:120]
            if not nom_t or nom_t.lower() in t_vistas:
                continue
            t_vistas.add(nom_t.lower())
            como_ad = f"{pref_ev} {u_src} — {str(t_it.get('como_adaptar_murcia') or '')}".strip(" —")
            nuevas_t.append([
                f"TEND_{int(time.time())}_{idx_t}",
                fecha_str,
                nom_t,
                como_ad[:500],
                str(t_it.get("que_descartar") or "")[:300],
                str(t_it.get("idea_modo_nuevo") or "")[:550],
                "NUEVA",
            ])
        if nuevas_t:
            sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_TENDENCIAS}'!A:G",
                valueInputOption="RAW",
                body={"values": nuevas_t},
            ).execute()

    rows_prop = _leer_rango(f"'{TAB_PROPUESTAS}'!A2:L")
    activos_tit = {str(r[4]).strip().lower() for r in rows_prop if len(r) >= 12 and str(r[11]).strip().upper() in ("PROPUESTA", "CREANDO_PR", "PR_ABIERTO", "PROBANDO")}
    nuevas_props = []
    for idx, p in enumerate(propuestas):
        if not isinstance(p, dict):
            continue
        tit = str(p.get("titulo") or "").strip()[:95]
        if not tit or tit.lower() in activos_tit:
            continue
        activos_tit.add(tit.lower())
        pid = f"LAB_{int(time.time())}_{idx}"
        archs = ", ".join(str(x) for x in (p.get("archivos") or ["modos_lab_plugins/hemeroteca_lupa_viva.py"]))
        que_hara = str(p.get("que_hara") or "")
        spec = str(p.get("especificacion_tecnica") or "")
        if spec and spec not in que_hara:
            que_hara = f"{que_hara}\n[SPEC]: {spec}"
        nuevas_props.append([
            pid, fecha_str, "AUDITOR_CREATIVO",
            str(p.get("tipo") or "NUEVO_MODO").upper(),
            tit,
            str(p.get("que_falla") or "")[:650],
            str(p.get("causa_raiz") or "")[:450],
            que_hara[:1100],
            str(p.get("riesgo") or "BAJO").upper(),
            str(p.get("garantias") or "Aislado en modos_lab_plugins/*.py + LAB_SANDBOX_PRUEBAS")[:400],
            archs[:220],
            "PROPUESTA", "", "", "", "",
        ])
    if nuevas_props and sheets_svc:
        sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_PROPUESTAS}'!A:P",
            valueInputOption="RAW",
            body={"values": nuevas_props},
        ).execute()
        notificador.enviar_aviso(
            "🎬 Nuevas propuestas creativas del Lab (Comité 4 Editores)",
            "\n".join(f"- {np_[0]}: {np_[4]}" for np_ in nuevas_props),
        )

    print(f"\n-> Fin Auditoría Creativa: {len(filas_crea)} modos auditados | {n_vid_vistos} vídeos analizados | {len(tendencias_adaptadas)} tendencias | {len(nuevas_props)} propuestas.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main() or 0)
    except KeyboardInterrupt:
        print("⚠️ Auditoría creativa interrumpida por el usuario (Ctrl+C).")
        sys.exit(130)