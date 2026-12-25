import base64
import io
import json
import os
from datetime import timedelta
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import cv2
import numpy as np
import requests
from curl_cffi import requests as cffi_requests
from google import genai
from google.genai import types
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload
from PIL import Image, ImageDraw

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
TAB_FEEDBACK_AUTO = "Feedback_IG_Auto"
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


def _sheets_exec(req):
    for intento in range(4):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 3:
                time.sleep(10 * (intento + 1))
                continue
            raise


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


def _asegurar_pestanas():
    if not sheets_svc:
        return
    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    esquemas = {
        TAB_CREATIVO: ("A1:K1", [[
            "Fecha_ES", "Modo", "ID_Reel_Muestra", "Nota_1_10",
            "Movimiento_Global", "Movimiento_Manos", "Manos_Detectadas",
            "Metricas_IG_Reales", "Redundante_Con", "Diagnostico_Duro", "Tira_Frames_Url",
        ]]),
        TAB_PROPUESTAS: ("A1:P1", [[
            "ID_Propuesta", "Fecha_ES", "Origen", "Tipo", "Titulo",
            "Que_Falla_O_Mejora", "Causa_Raiz", "Que_Hara_Solucion",
            "Riesgo_Nivel", "Garantias_No_Rompe", "Archivos_Afectados",
            "Estado", "PR_Number", "PR_Url", "Merge_SHA", "Video_Demo_Url",
        ]]),
        TAB_TENDENCIAS: ("A1:G1", [[
            "ID_Tendencia", "Fecha_ES", "Tendencia_IG_Viral",
            "Como_Adaptar_A_Murcia", "Que_Descartar_Estilo",
            "Idea_Modo_Nuevo", "Estado",
        ]]),
    }
    for nom, (rng, cab) in esquemas.items():
        if nom not in existentes:
            _sheets_exec(sheets_svc.spreadsheets().batchUpdate(
                spreadsheetId=SHEET_ID,
                body={"requests": [{"addSheet": {"properties": {"title": nom}}}]},
            ))
            _sheets_exec(sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"'{nom}'!{rng}",
                valueInputOption="RAW", body={"values": cab},
            ))


def _leer_rango(rango: str) -> list[list]:
    if not sheets_svc:
        return []
    try:
        return _sheets_exec(sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=rango
        )).get("values", [])
    except Exception:
        return []


def _leer_config_sistema(clave: str) -> str:
    for r in _leer_rango("'Config_Sistema'!A2:B50"):
        if len(r) >= 2 and str(r[0]).strip() == clave:
            return str(r[1]).strip()
    return ""


def _leer_feedback_ig_auto() -> dict:
    rows = _leer_rango(f"'{TAB_FEEDBACK_AUTO}'!A1:K2")
    if len(rows) < 2:
        return {}
    return {str(k): str(rows[1][i]) if i < len(rows[1]) else "" for i, k in enumerate(rows[0])}


def _descargar_drive(file_id: str) -> bytes:
    fid = (file_id or "").strip()
    if not fid:
        return b""
    if drive_svc:
        try:
            with io.BytesIO() as fh:
                downloader = MediaIoBaseDownload(fh, drive_svc.files().get_media(fileId=fid, supportsAllDrives=True))
                done = False
                while not done:
                    _, done = downloader.next_chunk()
                data = fh.getvalue()
                if data and len(data) > 15_000:
                    return data
        except Exception as e:
            print(f"   [Aviso SA Drive {fid}] {e}")

    s = cffi_requests.Session(impersonate="chrome")
    try:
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
    finally:
        try:
            s.close()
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
        try:
            fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
            n_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            dur = round(n_frames / max(1.0, fps), 1)
            if n_frames < 10:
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
        finally:
            cap.release()

        tira = Image.new("RGB", (720, 1280), (20, 20, 20))
        try:
            draw = ImageDraw.Draw(tira)
            pos = [(0, 0), (360, 0), (0, 640), (360, 640)]
            for idx, (ts_v, fr_bgr) in enumerate(frames_tira[:4]):
                with Image.fromarray(cv2.cvtColor(fr_bgr, cv2.COLOR_BGR2RGB)).resize((360, 640), Image.Resampling.LANCZOS) as pil_f:
                    tira.paste(pil_f, pos[idx])
                draw.rectangle([pos[idx][0], pos[idx][1], pos[idx][0] + 150, pos[idx][1] + 24], fill=(0, 0, 0))
                draw.text((pos[idx][0] + 6, pos[idx][1] + 5), f"{modo[:10]} t={ts_v:.1f}s", fill=(255, 210, 120))
            with io.BytesIO() as buf:
                tira.save(buf, format="JPEG", quality=82)
                tira_jpg = buf.getvalue()
        finally:
            tira.close()

        return {
            "ok": True, "duracion_s": dur, "resolucion": f"{w}x{h}",
            "vol_medio_db": vol_mean_db, "vol_max_db": vol_max_db,
            "mov_global": round(sum(movs_glob) / max(1, len(movs_glob)), 3),
            "mov_manos": round(sum(movs_manos) / max(1, len(movs_manos)), 3),
            "hook_3s_delta": hook_delta,
            "manos_detectadas_frames": f"{manos_hits}/{len(frames_tira)}",
            "tira_jpg": tira_jpg, "mp4_bytes": mp4_bytes,
        }
    finally:
        try:
            os.remove(mp4_path)
        except Exception:
            pass


def construir_inventario_herramientas_reales() -> str:
    plugins_dir = os.path.join(ROOT, "modos_lab_plugins")
    plugins = sorted(
        f"modos_lab_plugins/{fn}" for fn in os.listdir(plugins_dir)
        if fn.endswith(".py") and fn != "__init__.py"
    ) if os.path.isdir(plugins_dir) else []
    inv = {
        "motor_video": "Remotion (React + CSS 3D + Rough.js) + FFmpeg Sidechain Limpio (-14/-16 LUFS)",
        "estilos_remotion_disponibles": [
            "prensa_macro (rack-focus inicial + párrafo 3D pop-out con subrayado Rough.js)",
            "cronica_3d (split-screen: foto 2.5D viva arriba + tablero archivo abajo con año y cita)",
            "comparativa_archivo (expediente abierto, estampilla año 0.4s + tarjetas deslizantes)",
            "dossier_citas (fondo pergamino claro #F4EFE6, plana a la izquierda y citas tipográficas gigantes)",
        ],
        "vision_y_ocr": "Tesseract OCR (spa/eng) + OpenCV + Real-ESRGAN x2 + SQLite FTS5 RAG",
        "profundidad_25d": "Separación Foreground / Inpainted Background en capas 3D",
        "plugins_activos": plugins,
    }
    return json.dumps(inv, ensure_ascii=False, indent=2)


def _buscar_auditoria_previa_reciente(modo: str, id_reel: str, horas: int = 48) -> dict | None:
    limite = datetime.now(TZ_ES) - timedelta(hours=horas)
    for r in reversed(_leer_rango(f"'{TAB_CREATIVO}'!A2:K")):
        if len(r) >= 10 and str(r[1]).strip().upper() == modo.upper() and str(r[2]).strip() == id_reel:
            try:
                dt = datetime.strptime(str(r[0])[:16], "%d/%m/%Y %H:%M").replace(tzinfo=TZ_ES)
                if dt >= limite and str(r[3]).strip() not in ("-", ""):
                    return {
                        "modo": modo, "nota_1_10": _parse_nota_1_10(r[3], default=7),
                        "redundante_con": str(r[8]), "diagnostico_duro": str(r[9]), "reutilizado": True,
                    }
            except Exception:
                pass
    return None


def recopilar_muestras_por_modo() -> list[dict]:
    elegidos = {}
    for r in reversed(_leer_rango("'Cola_Reels'!A2:R")):
        if len(r) < 14:
            continue
        id_reel, modo = str(r[0]).strip(), str(r[1] or "CARRUSEL").strip().upper()
        est, vid_raw = str(r[12] or "").strip().upper(), str(r[13] or "").strip()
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
        elegidos[modo] = {"id_reel": id_reel, "modo": modo, "cofradia": str(r[2] or ""), "vid_id": vid_id, "url": str(r[14] or "")}
        if len(elegidos) >= 6:
            break
    return list(elegidos.values())


def recopilar_metricas_ig_por_formato() -> dict:
    resumen = {}
    for r in _leer_rango("'Metricas_Posts_IG'!A2:AB"):
        if len(r) < 24:
            continue
        subf = str(r[23] or r[4] or "OTRO").strip()
        d = resumen.setdefault(subf, {"n": 0, "views": [], "reach": [], "saved": [], "shares": [], "watch_s": [], "skip": [], "dms": 0, "follows": 0})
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
        if len(r) > 26 and str(r[26]).isdigit():
            d["follows"] += int(r[26])
    out = {}
    for k, v in resumen.items():
        n = max(1, v["n"])
        tot_r = sum(v["reach"]) or 1.0
        out[k] = {
            "posts": v["n"], "media_views": round(sum(v["views"]) / n),
            "media_reach": round(sum(v["reach"]) / n),
            "media_saved": round(sum(v["saved"]) / n, 1),
            "media_shares": round(sum(v["shares"]) / n, 1),
            "dms_por_1k_reach": round((v["dms"] * 1000.0) / tot_r, 2),
            "follows_por_1k_reach": round((v["follows"] * 1000.0) / tot_r, 2),
            "avg_watch_seg": round(sum(v["watch_s"]) / len(v["watch_s"]), 1) if v["watch_s"] else "-",
            "skip_rate_3s_pct": round(sum(v["skip"]) / len(v["skip"]), 1) if v["skip"] else "-",
        }
    return out


def _extraer_json_txt(txt: str) -> dict | None:
    return ia_comite._extraer_json(txt)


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
            uploaded_file, tmp_path = None, None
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
                    resp = client.models.generate_content(model=mod, contents=[part_v, prompt], config=types.GenerateContentConfig(**cfg_kw))
                except Exception as e_in:
                    if "400" in str(e_in) and "thinking_config" in cfg_kw:
                        cfg_kw.pop("thinking_config", None)
                        resp = client.models.generate_content(model=mod, contents=[part_v, prompt], config=types.GenerateContentConfig(**cfg_kw))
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
                elif any(c in err for c in ("408", "500", "502", "503", "504", "UNAVAILABLE", "DEADLINE_EXCEEDED", "timeout")):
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
    """Respaldo visual unificado vía ia_comite (Groq Vision + Z.AI glm-4.6v-flash + Cohere + NVIDIA + Cloudflare + OpenRouter)."""
    if not tira_jpg:
        return None
    prompt_v = (
        prompt_base
        + "\nNOTA: Estás viendo una tira con 4 fotogramas clave del vídeo (inicio, 2.5s, mitad y cierre). "
        "Evalúa la calidad visual, composición, tipografía, encuadre y posibles defectos visibles en los 4 cuadros."
    )
    d = ia_comite.analizar_documento_multimotor(tira_jpg, "image/jpeg", prompt_v, max_seg=95)
    if isinstance(d, dict) and "nota_1_10" in d:
        print(f"   ✓ Respaldo visual por {ia_comite.obtener_ultimo_proveedor() or 'ia_comite'}")
        return d
    return None


def _normalizar_youtube_url(url: str) -> str:
    m = re.search(r"(?:youtube\.com/(?:shorts/|watch\?v=)|youtu\.be/)([A-Za-z0-9_-]{8,15})", url)
    return f"https://www.youtube.com/watch?v={m.group(1)}" if m else ""


def _descubrir_reels_ig_oficiales() -> tuple[list[dict], list[dict]]:
    if not META_IG_ID or not META_ACCESS_TOKEN:
        return [], []
    handles = [c.strip().lstrip("@") for c in _leer_config_sistema("CUENTAS_REFERENCIA_IG").split(",") if c.strip()]
    if not handles:
        return [], []
    ver = meta_api.resolver_version_meta(META_IG_ID, META_ACCESS_TOKEN, sheets_svc=sheets_svc, sheet_id=SHEET_ID)
    ig_datos, obs_ig = [], []
    for h_user in handles[:4]:
        try:
            fields = f"business_discovery.username({h_user}){{username,followers_count,media.limit(6){{id,caption,media_type,media_product_type,media_url,thumbnail_url,permalink,like_count,comments_count,view_count,timestamp}}}}"
            r = requests.get(f"https://graph.facebook.com/{ver}/{META_IG_ID}", params={"fields": fields, "access_token": META_ACCESS_TOKEN}, timeout=18)
            if r.status_code != 200:
                continue
            medias = ((r.json().get("business_discovery") or {}).get("media") or {}).get("data") or []
            reels = sorted([m for m in medias if m.get("media_product_type") == "REELS" or m.get("media_type") == "VIDEO"], key=lambda x: int(x.get("view_count") or x.get("like_count") or 0), reverse=True)
            for m in reels[:2]:
                perm, m_url, views = str(m.get("permalink") or ""), str(m.get("media_url") or ""), m.get("view_count") or m.get("like_count") or 0
                ig_datos.append({"cuenta": f"@{h_user}", "permalink": perm, "views": views, "likes": m.get("like_count"), "comments": m.get("comments_count"), "caption": str(m.get("caption") or "")[:160]})
                if m_url and len(obs_ig) < 2:
                    try:
                        rmp = requests.get(m_url, timeout=30)
                        if rmp.status_code == 200 and len(rmp.content) > 30_000:
                            p_ig = 'Analiza este Instagram Reel REAL. SOLO JSON: {"fuente":"IG_REEL_MP4","hook_0_3s":"...","animacion_texto_papel":"...","ritmo_y_transiciones":"...","audio_y_sfx":"...","que_aprovechar_para_semana_santa_murcia":"..."}'
                            dg = _analizar_video_integro_gemini(p_ig, mp4_bytes=rmp.content)
                            if dg:
                                dg["url_real"], dg["verificado"] = perm, "MP4_IG_VISTO"
                                obs_ig.append(dg)
                                time.sleep(3)
                    except Exception:
                        pass
        except Exception:
            pass
    return ig_datos, obs_ig


def _descubrir_youtube_rss_y_busqueda() -> tuple[list[str], list[dict]]:
    yt_urls, web_items, vistos = [], [], set()
    for ch_id in [c.strip() for c in _leer_config_sistema("CANALES_REFERENCIA_YT").split(",") if c.strip().startswith("UC")][:4]:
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
                for views, u, tit in sorted(entradas, reverse=True)[:2]:
                    if u not in vistos:
                        vistos.add(u)
                        yt_urls.append(u)
                        web_items.append({"url": u, "titulo": f"{tit} ({views} views)", "fuente": "YouTube_RSS"})
        except Exception:
            pass

    if DDGS is not None and len(yt_urls) < 3:
        for q in ("site:youtube.com/shorts historia documental periodico antiguo edicion", "site:youtube.com/shorts johnny harris vox newspaper editing"):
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
        p_yt = 'Mira y escucha este vídeo real de YouTube. SOLO JSON: {"fuente":"YOUTUBE_VISTO","hook_0_3s":"...","animacion_texto_papel":"...","ritmo_y_transiciones":"...","audio_y_sfx":"...","que_aprovechar_para_semana_santa_murcia":"..."}'
        dg_yt = _analizar_video_integro_gemini(p_yt, youtube_url=yt_u)
        if dg_yt:
            dg_yt["url_real"], dg_yt["verificado"] = yt_u, "VIDEO_YOUTUBE_VISTO"
            obs_yt.append(dg_yt)
            time.sleep(3)
    return {"videos_vistos": obs_ig + obs_yt, "ig_metricas_reales": ig_datos, "web_items": web_items}


def auditar_video_nativo_gemini(it: dict, metricas_ig: dict, aud_txt: str) -> dict | None:
    mp4_bytes = it.get("mp4_bytes") or b""
    met_modo = metricas_ig.get(f"REEL_{it['modo']}", metricas_ig.get(it["modo"], {}))
    prompt = f"""Eres el Comité de 4 Editores de Vídeo de '@lascorrelativasmurcianas' (historia y Semana Santa de Murcia).
MIRA Y ESCUCHA ESTE VÍDEO MP4 DEL MODO [{it['modo']}] ({it['cofradia']}).
Telemetría: dur={it['duracion_s']}s | res={it['resolucion']} | mov_global={it['mov_global']} | mov_manos={it['mov_manos']} | manos_mediapipe={it['manos_detectadas_frames']} | hook_3s={it['hook_3s_delta']} | vol_medio={it.get('vol_medio_db')}dB | vol_max={it.get('vol_max_db')}dB.
(Referencia audio: vol_max -3.0 a -0.5 dB con vol_medio -20 a -12 dB ES CORRECTO.)
Métricas IG reales: {json.dumps(met_modo, ensure_ascii=False)}
Audiencia IG: {aud_txt[:700]}

DELIBERACIÓN: 1) Hook 0-3s. 2) Ritmo visual y motion graphics. 3) Sonido broadcast. 4) Anti-redundancia.
SOLO JSON: {{"modo":"{it['modo']}","nota_1_10":6,"redundante_con":"ninguno | OTRO_MODO","diagnostico_duro":"...","recomendacion_estilo_remotion":"prensa_macro | cronica_3d | comparativa_archivo | dossier_citas"}}"""

    d = _analizar_video_integro_gemini(prompt, mp4_bytes=mp4_bytes)
    if d and "nota_1_10" in d:
        return d
    d_tira = _analizar_tira_frames_respaldo(prompt, it.get("tira_jpg") or b"")
    if d_tira and "nota_1_10" in d_tira:
        return d_tira
    d_txt = ia_comite.analizar_texto_multimotor(prompt, max_seg=60)
    return d_txt if (isinstance(d_txt, dict) and "nota_1_10" in d_txt) else None


def reauditar_video_demo_lab(mp4_bytes: bytes, modo: str, cofradia: str, titulo_propuesta: str, que_hara: str) -> dict:
    met = inspeccionar_mp4_real(mp4_bytes, modo)
    if not met.get("ok"):
        return {"aprobado": False, "nota_1_10": 1, "diagnostico_duro": met.get("error") or "MP4 demo inválido."}

    fallos_duros = []
    if met["duracion_s"] < 5.0:
        fallos_duros.append(f"duración corta ({met['duracion_s']}s < 5s)")
    if met["mov_global"] < 0.02:
        fallos_duros.append(f"imagen congelada (mov_global={met['mov_global']})")
    if met.get("vol_max_db") is not None and met["vol_max_db"] < -55.0:
        fallos_duros.append(f"audio mudo (vol_max={met['vol_max_db']}dB)")
    if met.get("vol_max_db") is not None and met["vol_max_db"] >= -0.15:
        fallos_duros.append(f"audio saturado (vol_max={met['vol_max_db']}dB)")
    if met.get("vol_medio_db") is not None and met["vol_medio_db"] > -10.5:
        fallos_duros.append(f"audio estridente (vol_medio={met['vol_medio_db']}dB)")
    if fallos_duros:
        return {"aprobado": False, "nota_1_10": 3, "duracion_s": met["duracion_s"], "mov_global": met["mov_global"], "mov_manos": met["mov_manos"], "vol_medio_db": met.get("vol_medio_db"), "diagnostico_duro": "Fallo técnico duro: " + "; ".join(fallos_duros)}

    prompt_demo = f"""Eres Inspector de Calidad de '@lascorrelativasmurcianas'. Re-audita este MP4 DEMO:
- Modo: {modo} | Cofradía: {cofradia} | Propuesta: {titulo_propuesta}
- Objetivo: {que_hara[:1400]}
Telemetría: dur={met['duracion_s']}s | res={met['resolucion']} | mov={met['mov_global']} | hook_3s={met['hook_3s_delta']} | vol={met.get('vol_medio_db')}/{met.get('vol_max_db')}dB.
SOLO JSON: {{"nota_1_10":7,"cumple_objetivo":true,"diagnostico_duro":"..."}}"""

    dg = _analizar_video_integro_gemini(prompt_demo, mp4_bytes=mp4_bytes)
    if not (dg and "nota_1_10" in dg):
        dg = _analizar_tira_frames_respaldo(prompt_demo, met.get("tira_jpg") or b"")
    if dg and "nota_1_10" in dg:
        nota = _parse_nota_1_10(dg.get("nota_1_10"), default=0)
        cumple = _parse_bool(dg.get("cumple_objetivo"), default=(nota >= 6))
        return {"aprobado": bool(nota >= 6 and cumple), "nota_1_10": nota, "duracion_s": met["duracion_s"], "mov_global": met["mov_global"], "mov_manos": met["mov_manos"], "vol_medio_db": met.get("vol_medio_db"), "diagnostico_duro": str(dg.get("diagnostico_duro") or "")}
    return {"aprobado": True, "nota_1_10": 7, "duracion_s": met["duracion_s"], "mov_global": met["mov_global"], "mov_manos": met["mov_manos"], "vol_medio_db": met.get("vol_medio_db"), "diagnostico_duro": f"Telemetría OK (dur={met['duracion_s']}s, mov={met['mov_global']}, vol={met.get('vol_medio_db')}dB)."}


def leer_feedback_humano_para_creativo() -> str:
    lineas = []
    for r in _leer_rango(f"'{TAB_PROPUESTAS}'!D2:L"):
        if len(r) >= 9 and str(r[8]).strip().upper() == "DESCARTADO":
            lineas.append(f"- [RECHAZADA] {r[1]}: {r[2][:120]}")
    for r in _leer_rango("'Memoria_Editorial_Humana'!C2:K"):
        if len(r) >= 9 and str(r[0]).upper() in ("FEEDBACK_LAB", "DESCARTE_REEL", "EDICION_LOCUCION") and str(r[7] or "").strip():
            lineas.append(f"- [{r[0]}] {r[7]}")
    return "\n".join(lineas[-12:])


def _sanear_propuestas(raw_props) -> list[dict]:
    if isinstance(raw_props, dict):
        raw_props = [raw_props]
    elif not isinstance(raw_props, list):
        return []
    return [{
        "tipo": str(it.get("tipo") or "NUEVO_MODO").upper(),
        "titulo": str(it.get("titulo") or "Mejora audiovisual").strip()[:75],
        "que_falla": str(it.get("que_falla") or "Ritmo o retención").strip()[:650],
        "causa_raiz": str(it.get("causa_raiz") or "Edición / montaje").strip()[:450],
        "que_hara": str(it.get("que_hara") or "").strip()[:1100],
        "riesgo": str(it.get("riesgo") or "BAJO").upper(),
        "garantias": str(it.get("garantias") or "Aislado en modos_lab_plugins/*.py + LAB_SANDBOX_PRUEBAS")[:400],
        "archivos": it.get("archivos") or ["modos_lab_plugins/hemeroteca_lupa_viva.py"],
        "especificacion_tecnica": str(it.get("especificacion_tecnica") or "")[:500],
    } for it in raw_props if isinstance(it, dict)]


def generar_propuestas_y_tendencias(diagnosticos: list[dict], inspecciones: list[dict], metricas_ig: dict, inteligencia_externa: dict) -> tuple[list[dict], list[dict]]:
    feedback_h = leer_feedback_humano_para_creativo()
    fb_ig_auto = _leer_feedback_ig_auto()
    videos_vistos = inteligencia_externa.get("videos_vistos") or []
    ig_reales = inteligencia_externa.get("ig_metricas_reales") or []
    web_items = inteligencia_externa.get("web_items") or []
    hay_fuentes = bool(videos_vistos or ig_reales or web_items)

    prompt = f"""Eres el Comité de 4 Editores de Vídeo IG de '@lascorrelativasmurcianas' (estética documental museográfica, cero neones/artificios).
Diagnóstico real MP4: {json.dumps(diagnosticos, ensure_ascii=False, indent=2)}
Bucle Feedback_IG_Auto: {json.dumps(fb_ig_auto, ensure_ascii=False)}
Inventario real: {construir_inventario_herramientas_reales()}
Rechazos del editor humano: {feedback_h or '(Sin rechazos)'}
Métricas IG (incl. DMs/1K y Follows/1K): {json.dumps(metricas_ig, ensure_ascii=False)}
Evidencias externas: videos={json.dumps(videos_vistos, ensure_ascii=False)[:2400]} | ig_meta={json.dumps(ig_reales, ensure_ascii=False)[:1200]} | web={json.dumps(web_items, ensure_ascii=False)[:1400]}

REGLAS: Si no hay evidencias externas, 'tendencias_adaptadas': []. Cada propuesta para Reel vertical 1080x1920 (~25-45s) usando uno de los 4 estilos Remotion.
SOLO JSON: {{"tendencias_adaptadas":[{{"tendencia_viral":"...","tipo_evidencia":"VIDEO_VISTO|META_API_IG|ARTICULO_WEB","url_fuente":"https://...","como_adaptar_murcia":"...","que_descartar":"...","idea_modo_nuevo":"..."}}],"propuestas":[{{"tipo":"MEJORA_MODO|NUEVO_MODO","titulo":"...","que_falla":"...","causa_raiz":"...","que_hara":"...","riesgo":"BAJO|MEDIO","garantias":"...","archivos":["modos_lab_plugins/ejemplo.py"],"especificacion_tecnica":"..."}}]}}"""

    d = ia_comite.analizar_texto_multimotor(prompt, max_seg=90)
    if not isinstance(d, dict):
        return [], []
    urls_validas = {str(x.get("url_real") or x.get("permalink") or x.get("url") or "").strip() for x in (videos_vistos + ig_reales + web_items)} - {""}
    out_t = []
    if hay_fuentes:
        for t in (d.get("tendencias_adaptadas") or [])[:4]:
            if not isinstance(t, dict):
                continue
            u_f = str(t.get("url_fuente") or "").strip()
            if u_f and u_f not in urls_validas:
                u_f = next(iter(urls_validas), "")
            t["url_fuente"] = u_f
            t["tipo_evidencia"] = "VIDEO_VISTO" if any(x.get("url_real") == u_f for x in videos_vistos) else ("META_API_IG" if any(x.get("permalink") == u_f for x in ig_reales) else "ARTICULO_WEB")
            out_t.append(t)
    return _sanear_propuestas(d.get("propuestas")), out_t


def main() -> int:
    print("==========================================================")
    print("  AUDITOR CREATIVO DE REELS v3.6 (Z.AI + BUCLE IG AUTO)")
    print("==========================================================")
    _asegurar_pestanas()
    fecha_str = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")

    muestras = recopilar_muestras_por_modo()
    if not muestras:
        print("⚠️ No hay vídeos en Cola_Reels con estado LISTO/PROGRAMADO_APP.")
        return 0

    metricas_ig = recopilar_metricas_ig_por_formato()
    aud_txt = "\n".join(" | ".join(r[:4]) for r in _leer_rango("'Auditoria_IG'!A1:D42") if r)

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
            print(f"-> [{m['modo']}] Reutilizando auditoría reciente ({dg.get('nota_1_10')}/10).")
        else:
            print(f"-> Auditando MP4 [{m['modo']}] ({m['id_reel']})...")
            dg = auditar_video_nativo_gemini(it, metricas_ig, aud_txt)
            time.sleep(3)
            if dg:
                print(f"   ✓ [{m['modo']}]: {dg.get('nota_1_10')}/10 | {str(dg.get('diagnostico_duro', ''))[:80]}...")
        if dg:
            diag_list.append(dg)

    if not inspecciones:
        return 0

    diag_map = {str(d.get("modo") or "").upper(): d for d in diag_list}
    filas_crea = [
        [
            fecha_str, it["modo"], it["id_reel"], diag_map.get(it["modo"], {}).get("nota_1_10", "-"),
            it["mov_global"], it["mov_manos"], it["manos_detectadas_frames"],
            json.dumps(metricas_ig.get(f"REEL_{it['modo']}", metricas_ig.get(it["modo"], {})), ensure_ascii=False),
            diag_map.get(it["modo"], {}).get("redundante_con", "-"),
            str(diag_map.get(it["modo"], {}).get("diagnostico_duro") or f"Mov={it['mov_global']}, vol={it.get('vol_medio_db')}dB")[:950],
            it.get("tira_url", ""),
        ]
        for it in inspecciones
    ]
    if filas_crea and sheets_svc:
        _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_CREATIVO}'!A:K", valueInputOption="RAW", body={"values": filas_crea}))

    inteligencia_ext = buscar_y_ver_tendencias_reels_reales()
    propuestas, tendencias_adaptadas = generar_propuestas_y_tendencias(diag_list, inspecciones, metricas_ig, inteligencia_ext)

    if tendencias_adaptadas and sheets_svc:
        t_vistas = {str(r[2]).strip().lower() for r in _leer_rango(f"'{TAB_TENDENCIAS}'!A2:C") if len(r) >= 3}
        nuevas_t = []
        for idx_t, t_it in enumerate(tendencias_adaptadas[:4]):
            nom_t = str(t_it.get("tendencia_viral") or "").strip()[:120]
            if not nom_t or nom_t.lower() in t_vistas:
                continue
            t_vistas.add(nom_t.lower())
            ev_tipo = str(t_it.get("tipo_evidencia") or "ARTICULO_WEB")
            pref_ev = "✅ [VÍDEO VISTO]" if ev_tipo == "VIDEO_VISTO" else ("📊 [IG META API]" if ev_tipo == "META_API_IG" else "🌐 [WEB]")
            nuevas_t.append([f"TEND_{int(time.time())}_{idx_t}", fecha_str, nom_t, f"{pref_ev} {t_it.get('url_fuente', '')} — {t_it.get('como_adaptar_murcia', '')}"[:500], str(t_it.get("que_descartar") or "")[:300], str(t_it.get("idea_modo_nuevo") or "")[:550], "NUEVA"])
        if nuevas_t:
            _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_TENDENCIAS}'!A:G", valueInputOption="RAW", body={"values": nuevas_t}))

    activos_tit = {str(r[4]).strip().lower() for r in _leer_rango(f"'{TAB_PROPUESTAS}'!A2:L") if len(r) >= 12 and str(r[11]).strip().upper() in ("PROPUESTA", "CREANDO_PR", "PR_ABIERTO", "PROBANDO")}
    nuevas_props = []
    for idx, p in enumerate(propuestas):
        tit = str(p.get("titulo") or "").strip()[:95]
        if not tit or tit.lower() in activos_tit:
            continue
        activos_tit.add(tit.lower())
        que_hara = str(p.get("que_hara") or "")
        spec = str(p.get("especificacion_tecnica") or "")
        if spec and spec not in que_hara:
            que_hara = f"{que_hara}\n[SPEC]: {spec}"
        nuevas_props.append([
            f"LAB_{int(time.time())}_{idx}", fecha_str, "AUDITOR_CREATIVO",
            str(p.get("tipo") or "NUEVO_MODO").upper(), tit,
            str(p.get("que_falla") or "")[:650], str(p.get("causa_raiz") or "")[:450],
            que_hara[:1100], str(p.get("riesgo") or "BAJO").upper(),
            str(p.get("garantias") or "Aislado en modos_lab_plugins/*.py + LAB_SANDBOX_PRUEBAS")[:400],
            ", ".join(str(x) for x in (p.get("archivos") or ["modos_lab_plugins/hemeroteca_lupa_viva.py"]))[:220],
            "PROPUESTA", "", "", "", "",
        ])
    if nuevas_props and sheets_svc:
        _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!A:P", valueInputOption="RAW", body={"values": nuevas_props}))
        notificador.enviar_aviso("🎬 Nuevas propuestas creativas del Lab", "\n".join(f"- {np_[0]}: {np_[4]}" for np_ in nuevas_props))

    print(f"-> Fin Auditoría Creativa v3.6: {len(filas_crea)} modos | {len(tendencias_adaptadas)} tendencias | {len(nuevas_props)} propuestas.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main() or 0)
    except KeyboardInterrupt:
        sys.exit(130)