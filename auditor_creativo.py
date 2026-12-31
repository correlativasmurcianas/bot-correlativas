from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import html as html_lib
import importlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import cv2
import numpy as np
import requests
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload
from PIL import Image, ImageDraw

from ecosistema_contratos import redactar_secretos, url_publica_segura
import estudio_vivo as ev
import herramientas_lab as hl
import ia_comite
import meta_api
import notificador

DDGS: Any = None
if importlib.util.find_spec("ddgs") is not None:
    try:
        DDGS = getattr(importlib.import_module("ddgs"), "DDGS", None)
    except Exception:
        DDGS = None

if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
ID_REEL_OBJETIVO = os.environ.get("ID_REEL_OBJETIVO", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
META_IG_ID = os.environ.get("META_IG_ID", "").strip()
META_ACCESS_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()

RUBRICA_VER = "v4.6"
DEADLINE_JOB_S = 540
TAB_CREATIVO = "Auditoria_Creativa_Reels"
TAB_PROPUESTAS = "Propuestas_Mejora"
TAB_TENDENCIAS = "Tendencias_Reels"
TAB_FEEDBACK_AUTO = "Feedback_IG_Auto"
ROOT = os.path.dirname(os.path.abspath(__file__))
_YT_CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{20,26}$")
_MAX_IG_REF_BYTES = 25_000_000

CAPACIDADES_CINEMA_KIT_V2: dict[str, Any] = {
    "motor_comun": "remotion_tv/src/CinemaKit.tsx",
    "primitivas_disponibles": [
        "CINEMA_EASE (cubic-bezier 0.22, 1, 0.36, 1)",
        "CinemaAtmosphere (grano celuloide CPU rápido + viñeta óptica + haces + polvo dorado)",
        "CinemaLightLeakFlash (destello cálido sincronizado en cada corte TransitionSeries)",
        "CinemaRainLayer (lluvia atmosférica en 2 planos de profundidad)",
        "CinemaPhotoStage (Ken Burns ease-in-out + fondo blur sin barras negras)",
        "PlacaArchivoMuseografica (placa barroca solemne sin caramelos + auto-fit)",
        "CinemaKaraokeSafe (anticolisión con paintOrder stroke fill, gap 20px, safe zone IG)",
        "CinemaProgressRail (barra progreso + marca segura)",
        "autoFitFontSize (evita cortes como 'MUR' o 'risto Yacen')",
        "TransitionSeries (fade + slide con springTiming/linearTiming compensando audio)",
    ],
    "garantias_nucleo_v25": [
        "Alineación Whisper -> texto literal del guion (cero 'Zarcillo'/'Gonia')",
        "Anti-cruce de advocaciones/pasos + lectura literal de texto_visible + umbral 8/10",
        "Presupuestos seguros de texto para evitar desbordes sin tocar los .tsx",
        "Eliminada escena mapa_ruta genérica ARCHIVO -> MURCIA en DioramaPapel",
        "QA con hoja de contacto 9:16 real (1080x960, 4x2 tiles de 270x480)",
    ],
    "modos_remotion_v2": [
        "HistoriaIlustrada", "ProcesionNocturna", "CronicaAtmosferica",
        "DioramaPapel", "LeyendaAnimada", "CuadernoAcuarela",
        "SellosGeometricos", "AzulejoMurciano", "LibroPopUp",
        "OleoYCineArchivo", "DioramaEstrategico", "CuriosidadesCofrades",
    ],
    "upgrades_opcionales_futuros": [
        "@remotion/effects (WebGL2: filmBurn, lensBlur, lut, glow)",
        "@remotion/motion-blur",
        "@remotion/noise",
    ],
}

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

sheets_svc: Any = None
drive_svc: Any = None
if SA_KEY_RAW:
    SA_KEY_JSON = json.loads(SA_KEY_RAW)
    creds = service_account.Credentials.from_service_account_info(
        SA_KEY_JSON,
        scopes=["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.readonly"],
    )
    sheets_svc = build("sheets", "v4", credentials=creds, cache_discovery=False)
    drive_svc = build("drive", "v3", credentials=creds, cache_discovery=False)
else:
    SA_KEY_JSON = {}


def _sheets_exec(req: Any) -> Any:
    for intento in range(4):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 3:
                time.sleep(8 * (intento + 1))
                continue
            raise
    return {}


def _parse_nota_1_10(val: object, default: int = 0) -> int:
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


def _parse_bool(val: object, default: bool = False) -> bool:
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


def _parse_float_seguro(val: object, default: float | None = None) -> float | None:
    try:
        s = str(val if val is not None else "").strip().replace(",", ".")
        if not s or s.lower() in ("-inf", "inf", "nan", "-", "n/a"):
            return default
        return round(float(s), 2)
    except Exception:
        return default


def _normalizar_lista_archivos(raw: object) -> list[str]:
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    if isinstance(raw, str) and raw.strip():
        return [x.strip() for x in raw.split(",") if x.strip()]
    return ["remotion_tv/src/CinemaKit.tsx"]


def _asegurar_pestanas() -> None:
    if sheets_svc is None:
        return
    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    sheets_raw = meta.get("sheets", []) if isinstance(meta, dict) else []
    existentes = {
        str(s["properties"]["title"])
        for s in sheets_raw
        if isinstance(s, dict) and isinstance(s.get("properties"), dict) and s["properties"].get("title")
    }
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


def _leer_rango(rango: str) -> list[list[Any]]:
    if sheets_svc is None:
        return []
    try:
        resp = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=rango))
        vals = resp.get("values", []) if isinstance(resp, dict) else []
        return vals if isinstance(vals, list) else []
    except Exception:
        return []


def _leer_config_sistema(clave: str) -> str:
    for r in _leer_rango("'Config_Sistema'!A2:B60"):
        if isinstance(r, list) and len(r) >= 2 and str(r[0]).strip() == clave:
            return str(r[1]).strip()
    return ""


def _leer_feedback_ig_auto() -> dict[str, str]:
    rows = _leer_rango(f"'{TAB_FEEDBACK_AUTO}'!A1:L2")
    if len(rows) < 2:
        return {}
    return {str(k): str(rows[1][i]) if i < len(rows[1]) else "" for i, k in enumerate(rows[0])}


def _descargar_drive(file_id: str) -> bytes:
    fid = (file_id or "").strip()
    if not fid:
        return b""
    if drive_svc is not None:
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
            print(f"   [Aviso SA Drive {fid}] {redactar_secretos(str(e))[:120]}")

    s = cffi_requests.Session(impersonate="chrome")
    try:
        for u in (
            f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t",
            f"https://drive.google.com/uc?export=download&id={fid}",
        ):
            try:
                r = s.get(u, timeout=35)
                if r.status_code == 200 and len(r.content) > 15_000 and "text/html" not in (r.headers.get("content-type") or "").lower():
                    return bytes(r.content)
            except Exception as e:
                print(f"   [auditor_creativo L269] {type(e).__name__}: {str(e)[:60]}")
    finally:
        try:
            s.close()
        except Exception as e:
            print(f"   [auditor_creativo L274] {type(e).__name__}: {str(e)[:60]}")
    return b""


def _subir_tira_drive(jpg_bytes: bytes, nombre: str) -> str:
    if (
        not DRIVE_UPLOAD_URL
        or not jpg_bytes
        or not DRIVE_UPLOAD_URL.startswith("https://")
        or not url_publica_segura(DRIVE_UPLOAD_URL, verificar_dns=True)
    ):
        return ""
    try:
        payload: dict[str, str] = {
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
            if isinstance(d, dict):
                return str(d.get("url") or (f"https://drive.google.com/file/d/{d['id']}/view" if d.get("id") else ""))
    except Exception as exc:
        print(f"   [Aviso Drive Tira] {redactar_secretos(str(exc))[:100]}")
    return ""


def _flujo_optico_par(prev_bgr: np.ndarray, next_bgr: np.ndarray) -> tuple[float, float]:
    g1 = cv2.resize(cv2.cvtColor(prev_bgr, cv2.COLOR_BGR2GRAY), (270, 480))
    g2 = cv2.resize(cv2.cvtColor(next_bgr, cv2.COLOR_BGR2GRAY), (270, 480))
    flow = cv2.calcOpticalFlowFarneback(g1, g2, None, 0.5, 3, 15, 3, 5, 1.2, 0)
    mag, _ = cv2.cartToPolar(flow[..., 0], flow[..., 1])
    return round(float(np.mean(mag)), 3), round(float(np.mean(mag[250:440, 40:230])), 3)


def _detectar_cortes_reales(mp4_path: str, dur_s: float) -> tuple[int, float]:
    if importlib.util.find_spec("scenedetect") is not None:
        try:
            sc_mod = importlib.import_module("scenedetect")
            det_fn = getattr(sc_mod, "detect", None)
            cd_cls = getattr(sc_mod, "ContentDetector", None)
            if callable(det_fn) and callable(cd_cls):
                scenes = det_fn(mp4_path, cd_cls(threshold=26.0))
                cortes = max(0, len(scenes) - 1)
                return cortes, round((cortes * 10.0) / max(1.0, dur_s), 2)
        except Exception as e:
            print(f"   [auditor_creativo L324] {type(e).__name__}: {str(e)[:60]}")

    cap = cv2.VideoCapture(mp4_path)
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        step = max(1, int(round(fps * 0.25)))
        prev_hist: np.ndarray | None = None
        cortes = 0
        last_cut_t = -99.0
        idx = 0
        while True:
            ok, fr = cap.read()
            if not ok or fr is None:
                break
            if idx % step == 0:
                t_s = idx / max(1.0, fps)
                hsv = cv2.cvtColor(cv2.resize(fr, (160, 284)), cv2.COLOR_BGR2HSV)
                hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
                cv2.normalize(hist, hist)
                if prev_hist is not None:
                    diff = float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA))
                    if diff > 0.34 and (t_s - last_cut_t) >= 0.8:
                        cortes += 1
                        last_cut_t = t_s
                prev_hist = hist
            idx += 1
        return cortes, round((cortes * 10.0) / max(1.0, dur_s), 2)
    finally:
        cap.release()


def _medir_silencios_seg(mp4_path: str, dur_s: float) -> tuple[float, float]:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return 0.0, 0.0
    try:
        p = subprocess.run(
            [ffmpeg_bin, "-i", mp4_path, "-af", "silencedetect=noise=-38dB:d=0.6", "-f", "null", "-"],
            capture_output=True, text=True, timeout=25,
        )
        durs = [float(x) for x in re.findall(r"silence_duration:\s*([\d.]+)", p.stderr or "")]
        tot = round(sum(durs), 2)
        return tot, round((tot / max(1.0, dur_s)) * 100.0, 1)
    except Exception:
        return 0.0, 0.0


def _evaluar_nitidez_frame(fr_bgr: np.ndarray) -> float:
    gray = cv2.resize(cv2.cvtColor(fr_bgr, cv2.COLOR_BGR2GRAY), (360, 640))
    return round(float(cv2.Laplacian(gray, cv2.CV_64F).var()), 1)


def _es_modo_con_manos(modo: str) -> bool:
    m = (modo or "").upper()
    return any(k in m for k in ("MANO", "RODILLO", "ESCRIT", "MESA_REAL", "CALIGRAF"))


def inspeccionar_mp4_real(mp4_bytes: bytes, modo: str) -> dict[str, Any]:
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
        tf.write(mp4_bytes)
        mp4_path = tf.name
    try:
        ebu = hl.medir_loudness_ebur128(mp4_path, timeout_s=30)
        lufs_i = _parse_float_seguro(ebu.get("input_i"))
        tp_db = _parse_float_seguro(ebu.get("input_tp"))
        lra_lu = _parse_float_seguro(ebu.get("input_lra"))

        vol_mean_db: float | None = None
        vol_max_db: float | None = None
        ffmpeg_bin = shutil.which("ffmpeg")
        if ffmpeg_bin:
            try:
                pv = subprocess.run(
                    [ffmpeg_bin, "-i", mp4_path, "-af", "volumedetect", "-f", "null", "-"],
                    capture_output=True, text=True, timeout=25,
                )
                mm = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", pv.stderr or "")
                mx = re.search(r"max_volume:\s*([-\d.]+)\s*dB", pv.stderr or "")
                if mm:
                    vol_mean_db = float(mm.group(1))
                if mx:
                    vol_max_db = float(mx.group(1))
            except Exception as e:
                print(f"   [auditor_creativo L407] {type(e).__name__}: {str(e)[:60]}")

        cap = cv2.VideoCapture(mp4_path)
        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
            n_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            dur = round(n_frames / max(1.0, fps), 1)
            if n_frames < 10 or w < 100 or h < 100:
                return {"ok": False, "error": "Vídeo sin fotogramas o resolución inválida."}

            def _leer_idx(idx_f: int) -> np.ndarray | None:
                cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, min(n_frames - 1, idx_f)))
                ok, fr = cap.read()
                return fr if ok and fr is not None else None

            max_t = max(0.2, dur - 0.15)
            pts = [
                min(max_t, t)
                for t in (0.12, 0.75, 1.50, 2.40, max(2.8, dur * 0.36), max(3.2, dur * 0.56), max(3.6, dur * 0.78), max(4.0, dur - 1.1))
            ]
            frames_tira: list[tuple[float, np.ndarray]] = []
            manos_hits = 0
            movs_glob: list[float] = []
            movs_manos: list[float] = []
            dhashes: list[int] = []
            evaluar_manos = _es_modo_con_manos(modo)

            for t_s in pts:
                idx_a = int(t_s * fps)
                idx_b = min(n_frames - 1, idx_a + int(0.42 * fps))
                fa, fb = _leer_idx(idx_a), _leer_idx(idx_b)
                if fa is not None:
                    frames_tira.append((t_s, fa))
                    dhashes.append(hl.calcular_dhash_frame(fa))
                    if evaluar_manos and len(frames_tira) <= 4:
                        try:
                            fa_rgb = cv2.cvtColor(cv2.resize(fa, (1080, 1920)), cv2.COLOR_BGR2RGB)
                            ok_m, pts_m, _ = ev.detectar_y_validar_manos_21pts(fa_rgb, "rodillo")
                            if ok_m and pts_m:
                                manos_hits += 1
                        except Exception as e:
                            print(f"   [auditor_creativo L450] {type(e).__name__}: {str(e)[:60]}")
                    if fb is not None:
                        mg, mm_f = _flujo_optico_par(fa, fb)
                        movs_glob.append(mg)
                        movs_manos.append(mm_f)

            nitidez_f0 = _evaluar_nitidez_frame(frames_tira[0][1]) if frames_tira else 0.0
            nitidez_f2 = _evaluar_nitidez_frame(frames_tira[2][1]) if len(frames_tira) > 2 else nitidez_f0
            apertura_borrosa = bool(nitidez_f2 > 80 and nitidez_f0 < nitidez_f2 * 0.45)

            hook_delta = 0.0
            if len(frames_tira) >= 4:
                g0 = cv2.resize(cv2.cvtColor(frames_tira[0][1], cv2.COLOR_BGR2GRAY), (180, 320))
                g3 = cv2.resize(cv2.cvtColor(frames_tira[3][1], cv2.COLOR_BGR2GRAY), (180, 320))
                hook_delta = round(float(np.mean(np.abs(g3.astype(np.float32) - g0.astype(np.float32)))), 2)

            alerta_safe_bottom = False
            if len(frames_tira) >= 5:
                fm = cv2.resize(frames_tira[4][1], (270, 480))
                roi_bot = cv2.cvtColor(fm[385:472, 20:250], cv2.COLOR_BGR2GRAY)
                edges_bot = cv2.Canny(roi_bot, 90, 180)
                alerta_safe_bottom = float(np.mean(edges_bot > 0)) > 0.14
        finally:
            cap.release()

        cortes_n, cortes_10s = _detectar_cortes_reales(mp4_path, dur)
        sil_s, sil_pct = _medir_silencios_seg(mp4_path, dur)

        sim_int = 0.0
        if len(dhashes) >= 4:
            pares_sim = [hl.similitud_dhash(dhashes[0], dhashes[i]) for i in (2, 4, 6) if i < len(dhashes)]
            sim_int = round(sum(pares_sim) / max(1, len(pares_sim)), 3)

        # Hoja de contacto en 9:16 REAL (4x2 tiles de 270x480) sin deformar
        with Image.new("RGB", (1080, 960), (18, 18, 18)) as tira:
            draw = ImageDraw.Draw(tira)
            for idx, (ts_v, fr_bgr) in enumerate(frames_tira[:8]):
                x0, y0 = (idx % 4) * 270, (idx // 4) * 480
                with Image.fromarray(cv2.cvtColor(fr_bgr, cv2.COLOR_BGR2RGB)) as raw_f:
                    pil_f = raw_f.resize((270, 480), Image.Resampling.LANCZOS)
                    try:
                        tira.paste(pil_f, (x0, y0))
                    finally:
                        pil_f.close()
                draw.rectangle([x0, y0, x0 + 150, y0 + 22], fill=(0, 0, 0))
                draw.text((x0 + 5, y0 + 4), f"{modo[:8]} {ts_v:.1f}s", fill=(255, 214, 122))
            with io.BytesIO() as buf:
                tira.save(buf, format="JPEG", quality=88)
                tira_jpg = buf.getvalue()

        return {
            "ok": True, "duracion_s": dur, "resolucion": f"{w}x{h}",
            "lufs_i": lufs_i, "true_peak_db": tp_db, "lra_lu": lra_lu,
            "vol_medio_db": vol_mean_db, "vol_max_db": vol_max_db,
            "silencio_s": sil_s, "silencio_pct": sil_pct,
            "cortes_n": cortes_n, "cortes_por_10s": cortes_10s,
            "nitidez_f0": nitidez_f0, "nitidez_f2": nitidez_f2,
            "apertura_borrosa": apertura_borrosa, "alerta_safe_bottom": alerta_safe_bottom,
            "similitud_interna": sim_int,
            "dhash_apertura": dhashes[0] if dhashes else 0,
            "dhash_medio": dhashes[min(4, len(dhashes) - 1)] if dhashes else 0,
            "dhash_cierre": dhashes[-1] if dhashes else 0,
            "mov_global": round(sum(movs_glob) / max(1, len(movs_glob)), 3),
            "mov_manos": round(sum(movs_manos) / max(1, len(movs_manos)), 3),
            "hook_3s_delta": hook_delta,
            "manos_detectadas_frames": f"{manos_hits}/{min(4, len(frames_tira))}" if evaluar_manos else "N/A (editorial)",
            "tira_jpg": tira_jpg, "mp4_bytes": mp4_bytes,
        }
    finally:
        try:
            os.remove(mp4_path)
        except Exception as e:
            print(f"   [auditor_creativo L522] {type(e).__name__}: {str(e)[:60]}")


def construir_inventario_herramientas_reales() -> str:
    base = hl.obtener_capacidades_reales_lab()
    caps = dict(base) if isinstance(base, dict) else {"lab_base": base}
    caps["cinema_kit_v2"] = CAPACIDADES_CINEMA_KIT_V2
    return json.dumps(caps, ensure_ascii=False, indent=2)


def _buscar_auditoria_previa_reciente(modo: str, id_reel: str, horas: int = 36) -> dict[str, Any] | None:
    limite = datetime.now(TZ_ES) - timedelta(hours=horas)
    for r in reversed(_leer_rango(f"'{TAB_CREATIVO}'!A2:K")):
        if len(r) >= 10 and str(r[1]).strip().upper() == modo.upper() and str(r[2]).strip() == id_reel:
            diag_txt = str(r[9])
            if f"[{RUBRICA_VER}]" not in diag_txt or "sin_vision_real" in diag_txt:
                continue
            nota = _parse_nota_1_10(r[3], default=0)
            if nota <= 0:
                continue
            try:
                dt = datetime.strptime(str(r[0])[:16], "%d/%m/%Y %H:%M").replace(tzinfo=TZ_ES)
                if dt >= limite:
                    return {
                        "modo": modo, "nota_1_10": nota,
                        "redundante_con": str(r[8]), "diagnostico_duro": diag_txt, "reutilizado": True,
                    }
            except Exception as e:
                print(f"   [auditor_creativo L550] {type(e).__name__}: {str(e)[:60]}")
    return None


def recopilar_muestras_por_modo() -> list[dict[str, str]]:
    elegidos: dict[str, dict[str, str]] = {}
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
                parsed = json.loads(vid_raw)
                vid_id = str(parsed.get("vidFirst") or "") if isinstance(parsed, dict) else ""
            except Exception:
                vid_id = ""
        if not vid_id:
            continue
        ref_ed = " | ".join(
            str(r[i] or "").strip()[:110]
            for i in (3, 4, 5)
            if i < len(r) and str(r[i] or "").strip()
        )[:280]
        elegidos[modo] = {
            "id_reel": id_reel, "modo": modo, "cofradia": str(r[2] or ""),
            "vid_id": vid_id, "url": str(r[14] or ""),
            "referencia_editorial": ref_ed,
        }
        if len(elegidos) >= 7:
            break
    return list(elegidos.values())


def recopilar_metricas_ig_por_formato() -> dict[str, dict[str, Any]]:
    resumen: dict[str, dict[str, Any]] = {}
    for r in _leer_rango("'Metricas_Posts_IG'!A2:AB"):
        if len(r) < 24:
            continue
        subf = str(r[23] or r[4] or "OTRO").strip()
        d = resumen.setdefault(
            subf,
            {"n": 0, "views": [], "reach": [], "saved": [], "shares": [], "watch_s": [], "skip": [], "dms": 0, "follows": 0},
        )
        d["n"] += 1
        d["views"].append(_parse_float_seguro(r[5], 0.0) or 0.0)
        d["reach"].append(_parse_float_seguro(r[6], 0.0) or 0.0)
        d["saved"].append(_parse_float_seguro(r[7], 0.0) or 0.0)
        d["shares"].append(_parse_float_seguro(r[8], 0.0) or 0.0)
        if len(r) > 15:
            val_w = _parse_float_seguro(r[15])
            if val_w is not None and val_w > 0:
                d["watch_s"].append(round(val_w / 1000.0, 1))
        if len(r) > 16:
            val_sk = _parse_float_seguro(r[16])
            if val_sk is not None:
                d["skip"].append(val_sk)
        if len(r) > 24 and str(r[24]).strip().isdigit():
            d["dms"] += int(r[24])
        if len(r) > 26 and str(r[26]).strip().isdigit():
            d["follows"] += int(r[26])
    out: dict[str, dict[str, Any]] = {}
    for k, v in resumen.items():
        n = max(1, int(v["n"]))
        tot_r = sum(v["reach"]) or 1.0
        out[k] = {
            "posts": n, "media_views": round(sum(v["views"]) / n),
            "media_reach": round(sum(v["reach"]) / n),
            "shares_por_1k_reach": round((sum(v["shares"]) * 1000.0) / tot_r, 2),
            "saves_por_1k_reach": round((sum(v["saved"]) * 1000.0) / tot_r, 2),
            "dms_por_1k_reach": round((int(v["dms"]) * 1000.0) / tot_r, 2),
            "follows_por_1k_reach": round((int(v["follows"]) * 1000.0) / tot_r, 2),
            "avg_watch_seg": round(sum(v["watch_s"]) / len(v["watch_s"]), 1) if v["watch_s"] else "-",
            "skip_rate_3s_pct": round(sum(v["skip"]) / len(v["skip"]), 1) if v["skip"] else "-",
        }
    return out


def _normalizar_youtube_url(url: str) -> str:
    m = re.search(r"(?:youtube\.com/(?:shorts/|watch\?v=)|youtu\.be/)([A-Za-z0-9_-]{8,15})", url)
    return f"https://www.youtube.com/watch?v={m.group(1)}" if m else ""


def _descargar_clip_referencia_ytdlp(url: str, max_dur_s: int = 75, max_bytes: int = 18_000_000) -> bytes:
    yt_bin = shutil.which("yt-dlp")
    safe_url = _normalizar_youtube_url(url)
    if not safe_url or not yt_bin or not url_publica_segura(safe_url, verificar_dns=False):
        return b""
    max_mb = max(4, int(max_bytes // (1024 * 1024)))
    with tempfile.TemporaryDirectory() as td:
        out_tmpl = os.path.join(td, "ref.%(ext)s")
        try:
            subprocess.run(
                [
                    yt_bin, "--no-playlist", "--quiet", "--no-warnings",
                    "--socket-timeout", "10", "--max-filesize", f"{max_mb}M",
                    "--match-filter", f"duration <= {max_dur_s}",
                    "-f", "mp4[height<=640]/worst[ext=mp4]/worst",
                    "-o", out_tmpl, "--", safe_url,
                ],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45,
            )
            for fn in os.listdir(td):
                p = os.path.join(td, fn)
                if os.path.isfile(p) and 20_000 < os.path.getsize(p) <= max_bytes:
                    with open(p, "rb") as fh:
                        return fh.read()
        except Exception as e:
            print(f"   [auditor_creativo L665] {type(e).__name__}: {str(e)[:60]}")
    return b""


def _descubrir_reels_ig_oficiales(t_inicio: float) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not META_IG_ID or not META_ACCESS_TOKEN:
        return [], []
    handles = [c.strip().lstrip("@") for c in _leer_config_sistema("CUENTAS_REFERENCIA_IG").split(",") if c.strip()]
    if not handles:
        return [], []
    ver = meta_api.resolver_version_meta(META_IG_ID, META_ACCESS_TOKEN, sheets_svc=sheets_svc, sheet_id=SHEET_ID)
    ig_datos: list[dict[str, Any]] = []
    obs_ig: list[dict[str, Any]] = []
    for h_user in handles[:4]:
        if (time.time() - t_inicio) > DEADLINE_JOB_S - 110:
            break
        try:
            fields = (
                f"business_discovery.username({h_user})"
                "{{username,followers_count,media.limit(8){{id,caption,media_type,media_product_type,media_url,thumbnail_url,permalink,like_count,comments_count,view_count,timestamp}}}}"
            )
            r = requests.get(meta_api.meta_url(META_IG_ID, ver), params={"fields": fields, "access_token": META_ACCESS_TOKEN}, timeout=18)
            raw_j = r.json() if "json" in (r.headers.get("content-type") or "").lower() else {}
            data_j = raw_j if isinstance(raw_j, dict) else {}
            if meta_api.es_error_version_obsoleta(data_j):
                ver = meta_api.resolver_version_meta(META_IG_ID, META_ACCESS_TOKEN, sheets_svc=sheets_svc, sheet_id=SHEET_ID, forzar_probe=True)
                r = requests.get(meta_api.meta_url(META_IG_ID, ver), params={"fields": fields, "access_token": META_ACCESS_TOKEN}, timeout=18)
                raw_j = r.json() if "json" in (r.headers.get("content-type") or "").lower() else {}
                data_j = raw_j if isinstance(raw_j, dict) else {}
            if r.status_code != 200 or "error" in data_j:
                print(f"   [Radar IG @{h_user}] HTTP {r.status_code}: {redactar_secretos(str(data_j))[:140]}")
                continue
            bd = data_j.get("business_discovery")
            bd_d = bd if isinstance(bd, dict) else {}
            fols = max(1, int(bd_d.get("followers_count") or 0))
            media_obj = bd_d.get("media")
            medias = media_obj.get("data") if isinstance(media_obj, dict) and isinstance(media_obj.get("data"), list) else []
            reels = [m for m in medias if isinstance(m, dict) and (m.get("media_product_type") == "REELS" or m.get("media_type") == "VIDEO")]
            reels.sort(key=lambda x: (int(x.get("view_count") or x.get("like_count") or 0) / float(fols)), reverse=True)
            for m in reels[:2]:
                perm = str(m.get("permalink") or "")
                m_url = str(m.get("media_url") or "")
                views = int(m.get("view_count") or m.get("like_count") or 0)
                outlier = round(views / float(fols), 2)
                ig_datos.append({
                    "cuenta": f"@{h_user}", "followers": fols, "permalink": perm,
                    "views": views, "outlier_ratio": outlier,
                    "likes": m.get("like_count"), "comments": m.get("comments_count"),
                    "media_url_disponible": bool(m_url),
                    "caption": str(m.get("caption") or "")[:180],
                })
                if not m_url or not url_publica_segura(m_url, verificar_dns=True):
                    continue
                if len(obs_ig) < 2 and (time.time() - t_inicio) < DEADLINE_JOB_S - 110:
                    try:
                        with requests.get(m_url, stream=True, timeout=28) as rmp:
                            if rmp.status_code != 200:
                                continue
                            buf = bytearray()
                            for chunk in rmp.iter_content(chunk_size=262_144):
                                if not chunk:
                                    continue
                                buf.extend(chunk)
                                if len(buf) > _MAX_IG_REF_BYTES:
                                    buf.clear()
                                    break
                        if len(buf) > 30_000:
                            proxy = hl.generar_proxy_analisis_mp4(bytes(buf))
                            p_ig = (
                                "Ingeniería inversa de este Reel viral REAL. SOLO JSON: "
                                '{"fuente":"IG_REEL_MP4","hook_0_2s":"...","cortes_ritmo":"...",'
                                '"tipografia_subtitulos":"...","audio_y_sfx":"...","mecanismo_retencion":"...",'
                                '"adaptacion_murcia":"..."}'
                            )
                            dg = ia_comite.analizar_video_multimotor(
                                p_ig, mp4_bytes=proxy, max_seg=85, max_tokens=1000,
                                tarea="auditar", nivel_razonamiento="LOW",
                                claves_requeridas=("hook_0_2s", "mecanismo_retencion"),
                            )
                            if isinstance(dg, dict):
                                dg["url_real"], dg["outlier_ratio"], dg["verificado"] = perm, outlier, "MP4_IG_VISTO"
                                obs_ig.append(dg)
                    except Exception as e_dl:
                        print(f"   [Radar IG MP4 @{h_user}] {redactar_secretos(str(e_dl))[:100]}")
        except Exception as e_bd:
            print(f"   [Radar IG @{h_user}] Error: {redactar_secretos(str(e_bd))[:100]}")
    return ig_datos, obs_ig


def _parsear_feed_youtube_sin_xml(xml_txt: str) -> list[tuple[int, str, str]]:
    entradas: list[tuple[int, str, str]] = []
    for bloque in re.findall(r"<entry\b[^>]*>([\s\S]*?)</entry>", xml_txt or "", re.I):
        m_lk = re.search(r'<link[^>]+href=["\']([^"\']+)["\']', bloque, re.I)
        m_tit = re.search(r"<title[^>]*>([\s\S]*?)</title>", bloque, re.I)
        m_st = re.search(r'media:statistics[^>]+views=["\'](\d+)["\']', bloque, re.I)
        u = _normalizar_youtube_url(m_lk.group(1) if m_lk else "")
        if not u:
            continue
        tit = html_lib.unescape(re.sub(r"<[^>]+>", "", m_tit.group(1))).strip() if m_tit else ""
        views = int(m_st.group(1)) if m_st else 0
        entradas.append((views, u, tit))
    return entradas


def _buscar_refs_ytdlp_fallback(limite: int = 6) -> list[dict[str, Any]]:
    yt_bin = shutil.which("yt-dlp")
    if not yt_bin:
        return []
    try:
        pr = subprocess.run(
            [
                yt_bin, "--flat-playlist", "--dump-single-json",
                "--no-warnings", "--ignore-errors", "--socket-timeout", "10",
                f"ytsearch{max(3, min(limite, 8))}:historia documental archivo periodico antiguo shorts",
            ],
            capture_output=True, text=True, check=False, timeout=25,
        )
        if not pr.stdout.strip().startswith("{"):
            return []
        dec = json.loads(pr.stdout)
        entries = dec.get("entries") if isinstance(dec, dict) else None
        if not isinstance(entries, list):
            return []
        out: list[dict[str, Any]] = []
        for ent in entries:
            if not isinstance(ent, dict):
                continue
            yid = str(ent.get("id") or "").strip()
            tit = str(ent.get("title") or "").strip()
            views = int(ent.get("view_count") or 0) if not isinstance(ent.get("view_count"), bool) else 0
            u = _normalizar_youtube_url(f"https://www.youtube.com/watch?v={yid}")
            if u:
                out.append({"url": u, "views": views, "titulo": tit})
        return out
    except Exception:
        return []


def _descubrir_youtube_rss_y_busqueda() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    yt_cands: list[dict[str, Any]] = []
    web_items: list[dict[str, Any]] = []
    vistos: set[str] = set()
    canales = [c.strip() for c in _leer_config_sistema("CANALES_REFERENCIA_YT").split(",") if _YT_CHANNEL_ID_RE.fullmatch(c.strip())]
    for ch_id in canales[:4]:
        try:
            rf = requests.get(f"https://www.youtube.com/feeds/videos.xml?channel_id={ch_id}", timeout=12)
            if rf.status_code == 200:
                for views, u, tit in sorted(_parsear_feed_youtube_sin_xml(rf.text), reverse=True)[:2]:
                    if u not in vistos:
                        vistos.add(u)
                        yt_cands.append({"url": u, "views": views, "titulo": tit})
                        web_items.append({"url": u, "titulo": f"{tit} ({views} views)", "fuente": "YouTube_RSS"})
        except Exception as e:
            print(f"   [auditor_creativo L818] {type(e).__name__}: {str(e)[:60]}")

    if DDGS is not None and len(yt_cands) < 4:
        for q in (
            "site:youtube.com/shorts historia documental periodico archivo edicion",
            "site:youtube.com/shorts vox johnny harris newspaper editing",
        ):
            try:
                for it in list(DDGS().text(q, max_results=3)):
                    if not isinstance(it, dict):
                        continue
                    u = str(it.get("href") or it.get("url") or "").strip()
                    u_yt = _normalizar_youtube_url(u)
                    if u_yt and u_yt not in vistos:
                        vistos.add(u_yt)
                        yt_cands.append({"url": u_yt, "views": 0, "titulo": str(it.get("title") or "")})
                    if u.startswith("http"):
                        web_items.append({"url": u, "titulo": str(it.get("title", "")), "resumen": str(it.get("body", ""))[:160], "fuente": "DDG"})
            except Exception as e:
                print(f"   [auditor_creativo L837] {type(e).__name__}: {str(e)[:60]}")

    if len(yt_cands) < 3:
        for it_fb in _buscar_refs_ytdlp_fallback(limite=6):
            u_fb = str(it_fb["url"])
            if u_fb not in vistos:
                vistos.add(u_fb)
                yt_cands.append(it_fb)
                web_items.append({"url": u_fb, "titulo": f"{it_fb['titulo']} ({it_fb['views']} views)", "fuente": "yt-dlp"})

    yt_cands.sort(key=lambda x: int(x.get("views") or 0), reverse=True)
    return yt_cands[:4], web_items[:8]


def buscar_y_ver_tendencias_reels_reales(t_inicio: float | None = None) -> dict[str, Any]:
    t0 = t_inicio if t_inicio is not None else time.time()
    ig_datos, obs_ig = _descubrir_reels_ig_oficiales(t0)
    yt_cands, web_items = _descubrir_youtube_rss_y_busqueda()
    obs_yt: list[dict[str, Any]] = []
    for it_yt in yt_cands:
        if len(obs_ig) + len(obs_yt) >= 3 or (time.time() - t0) > DEADLINE_JOB_S - 95:
            break
        yt_u = str(it_yt["url"])
        raw_yt = _descargar_clip_referencia_ytdlp(yt_u)
        tele_ref: dict[str, Any] = {}
        proxy_yt = b""
        tira_yt = b""
        if raw_yt:
            ins_ref = inspeccionar_mp4_real(raw_yt, "REF_YT")
            if ins_ref.get("ok"):
                tele_ref = {
                    "dur_s": ins_ref["duracion_s"], "cortes_10s": ins_ref["cortes_por_10s"],
                    "lufs": ins_ref.get("lufs_i"), "silencio_pct": ins_ref.get("silencio_pct"),
                }
                tira_yt = bytes(ins_ref.get("tira_jpg") or b"")
            proxy_yt = hl.generar_proxy_analisis_mp4(raw_yt)

        p_yt = (
            f"Ingeniería inversa de este vídeo corto de referencia ({json.dumps(tele_ref)}). "
            'SOLO JSON: {"fuente":"YOUTUBE_VISTO","hook_0_2s":"...","cortes_ritmo":"...",'
            '"tipografia_subtitulos":"...","audio_y_sfx":"...","mecanismo_retencion":"...",'
            '"adaptacion_murcia":"..."}'
        )
        dg_yt = ia_comite.analizar_video_multimotor(
            p_yt, mp4_bytes=proxy_yt, youtube_url="" if proxy_yt else yt_u,
            tira_jpg=tira_yt, max_seg=80, max_tokens=1000,
            tarea="auditar", nivel_razonamiento="LOW",
            claves_requeridas=("hook_0_2s", "mecanismo_retencion"),
        )
        if isinstance(dg_yt, dict):
            dg_yt["url_real"], dg_yt["telemetria_real"] = yt_u, tele_ref
            dg_yt["verificado"] = "MP4_YT_VISTO" if proxy_yt else "URL_YT_VISTA"
            obs_yt.append(dg_yt)
    return {"videos_vistos": obs_ig + obs_yt, "ig_metricas_reales": ig_datos, "web_items": web_items}


def _detectar_redundancia_dhash(it: dict[str, Any], otras_inspecciones: list[dict[str, Any]]) -> tuple[str, float]:
    h_self = int(it.get("dhash_medio") or 0)
    if not h_self:
        return "ninguno", 0.0
    peor_modo, mejor_sim = "ninguno", 0.0
    for other in otras_inspecciones:
        if other.get("modo") == it.get("modo"):
            continue
        h_o = int(other.get("dhash_medio") or 0)
        if not h_o:
            continue
        sim = hl.similitud_dhash(h_self, h_o)
        if sim > mejor_sim:
            mejor_sim, peor_modo = sim, str(other.get("modo") or "")
    return (peor_modo, mejor_sim) if mejor_sim >= 0.88 else ("ninguno", mejor_sim)


def auditar_video_comite_real(
    it: dict[str, Any], metricas_ig: dict[str, Any], aud_txt: str, otras_inspecciones: list[dict[str, Any]]
) -> dict[str, Any] | None:
    t0 = time.time()
    mp4_bytes = bytes(it.get("mp4_bytes") or b"")
    proxy = hl.generar_proxy_analisis_mp4(mp4_bytes) if mp4_bytes else b""
    modo_str = str(it.get("modo") or "")
    ref_ed = str(it.get("referencia_editorial") or "")
    met_modo = metricas_ig.get(f"REEL_{modo_str}", metricas_ig.get(modo_str, {}))
    red_modo, red_sim = _detectar_redundancia_dhash(it, otras_inspecciones)

    tele = {
        "dur_s": it.get("duracion_s"), "res": it.get("resolucion"),
        "cortes_n": it.get("cortes_n"), "cortes_10s": it.get("cortes_por_10s"),
        "mov_global": it.get("mov_global"), "nitidez_f0": it.get("nitidez_f0"),
        "apertura_borrosa": it.get("apertura_borrosa"), "alerta_safe_bottom": it.get("alerta_safe_bottom"),
        "sim_interna": it.get("similitud_interna"), "lufs_i": it.get("lufs_i"),
        "true_peak_db": it.get("true_peak_db"), "lra_lu": it.get("lra_lu"),
        "silencio_pct": it.get("silencio_pct"),
        "redundante_dhash": f"{red_modo} ({red_sim})" if red_modo != "ninguno" else "no",
    }
    estilos_disp: list[str] = list(CAPACIDADES_CINEMA_KIT_V2["modos_remotion_v2"])
    tira_bytes = bytes(it.get("tira_jpg") or b"")

    def _ag_montador() -> dict[str, Any] | None:
        p = (
            f"Agente 1 — MONTADOR SENIOR REELS ({modo_str} · {it.get('cofradia', '')}).\n"
            f"Referencia esperada del documento: {ref_ed or '(sin referencia)'}\n"
            f"Telemetría real: {json.dumps(tele)}\n"
            "INSTRUCCIÓN CRÍTICA: Lee LITERALMENTE cualquier rótulo impreso en grabados/fotos y los subtítulos karaoke en la hoja 9:16.\n"
            "PENALIZA FUERTE (nota<=3) si ves CUALQUIERA de estos fallos:\n"
            "1) Erratas en nombres o palabras en subtítulos (ej: 'Zarcillo', 'Gonia', 'sesión' por 'cesión', 'entrejo', 'PENITENCIALESDE').\n"
            "2) Grabado o foto que nombra o muestra OTRA advocación, otro Cristo/Virgen u otra ciudad (ej: 'Cristo de la Columna' en vídeo del 'Cristo de la Agonía').\n"
            "3) Titular cortado, saliéndose del pergamino/marco o frases fusionadas ('...en la', '¿Qué ocultaba').\n"
            "4) Mapa abstracto tipo 'ARCHIVO -> MURCIA' sin mapa real.\n"
            "5) Edificios en ruinas/corral/genéricos sin relación con la iglesia o paso pedido, o caramelos en cofradía solemne.\n"
            "6) Iconos tapando letras, recuadro vacío 'RECREACIÓN ILUSTRADA', hook borroso o cortes/10s < 2.0.\n"
            'SOLO JSON: {"nota":6,"texto_detectado_en_fotos":"...","hallazgo":"...","accion":"..."}'
        )
        return ia_comite.analizar_video_multimotor(
            p, mp4_bytes=proxy, tira_jpg=tira_bytes,
            max_seg=80, max_tokens=720, tarea="auditar", nivel_razonamiento="LOW",
            claves_requeridas=("nota", "hallazgo"),
        )

    def _ag_divulgador() -> dict[str, Any] | None:
        p = (
            f"Agente 2 — DIVULGADOR HISTÓRICO & RETENCIÓN ({modo_str} · {it.get('cofradia', '')}).\n"
            f"Referencia: {ref_ed or '(sin referencia)'}\n"
            f"Métricas IG del modo: {json.dumps(met_modo, ensure_ascii=False)}\n"
            f"Telemetría: dur={tele['dur_s']}s, cortes/10s={tele['cortes_10s']}, hook_delta={it.get('hook_3s_delta')}.\n"
            "Penaliza fuerte si: hay clickbait hueco ('misterioso convento', '¿te imaginas qué ordenaban?' sin resolver), "
            "se leen siglas de archivo en voz (AMM/AC/NOT/1592-1593), el titular se trunca o se desvía a otras ciudades.\n"
            f"Sugiere mejor modo de {estilos_disp}.\n"
            'SOLO JSON: {"nota":6,"hallazgo":"...","estilo_sugerido":"ProcesionNocturna"}'
        )
        return ia_comite.analizar_texto_multimotor(
            p, max_seg=38, max_tokens=550, tarea="auditar", nivel_razonamiento="LOW",
            claves_requeridas=("nota", "hallazgo"),
        )

    def _ag_audio() -> dict[str, Any] | None:
        p = (
            f"Agente 3 — INGENIERO DE AUDIO BROADCAST ({modo_str}).\n"
            f"LUFS={tele['lufs_i']} (objetivo -16 a -12), TruePeak={tele['true_peak_db']}dBTP (≤ -0.5), "
            f"LRA={tele['lra_lu']}, vol_medio={it.get('vol_medio_db')}dB, silencio={tele['silencio_pct']}%.\n"
            "Penaliza voz plana/robótica/acelerada sin gancho, pitidos de fondo o falta de pausas naturales.\n"
            'SOLO JSON: {"nota":7,"hallazgo":"..."}'
        )
        return ia_comite.analizar_texto_multimotor(
            p, max_seg=30, max_tokens=400, tarea="extraer", nivel_razonamiento="MINIMAL",
            claves_requeridas=("nota", "hallazgo"),
        )

    def _ag_growth() -> dict[str, Any] | None:
        p = (
            f"Agente 4 — IG GROWTH, SEO & ANTI-CLON ({modo_str}).\n"
            f"Métricas IG: {json.dumps(met_modo, ensure_ascii=False)} | Alerta UI inferior: {tele['alerta_safe_bottom']} | "
            f"Redundancia dHash: {tele['redundante_dhash']}.\n"
            f"Audiencia IG: {aud_txt[:400]}\n"
            'SOLO JSON: {"nota":6,"hallazgo":"...","redundante_con":"ninguno"}'
        )
        return ia_comite.analizar_texto_multimotor(
            p, max_seg=35, max_tokens=500, tarea="auditar", nivel_razonamiento="LOW",
            claves_requeridas=("nota", "hallazgo"),
        )

    res_ags: dict[str, dict[str, Any] | None] = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {
            ex.submit(_ag_montador): "montador",
            ex.submit(_ag_divulgador): "divulgador",
            ex.submit(_ag_audio): "audio",
            ex.submit(_ag_growth): "growth",
        }
        for f in as_completed(futs):
            nom = futs[f]
            try:
                res_ags[nom] = f.result()
            except Exception as e_a:
                print(f"   [Comité {nom}] {str(e_a)[:80]}")
                res_ags[nom] = None

    if all(v is None for v in res_ags.values()):
        return None

    sin_vision_real = res_ags.get("montador") is None
    pesos = {"montador": 0.45, "divulgador": 0.25, "audio": 0.15, "growth": 0.15}
    num = 0.0
    den = 0.0
    partes_diag = [f"[{RUBRICA_VER}] ({round(time.time() - t0, 1)}s)"]
    if sin_vision_real:
        partes_diag.append("sin_vision_real")

    etiquetas = {"montador": "MONT", "divulgador": "DIV", "audio": "AUD", "growth": "IG"}
    for k, w_p in pesos.items():
        ag_res = res_ags.get(k)
        if isinstance(ag_res, dict):
            nota_k = _parse_nota_1_10(ag_res.get("nota"), 0)
            num += nota_k * w_p
            den += w_p
            extra_txt = ""
            if k == "montador" and ag_res.get("texto_detectado_en_fotos"):
                extra_txt = f" [txt:{str(ag_res['texto_detectado_en_fotos'])[:60]}]"
            partes_diag.append(f"{etiquetas[k]}:{nota_k}/10 {str(ag_res.get('hallazgo') or '')[:150]}{extra_txt}")

    nota_final = 0 if sin_vision_real else (int(round(num / den)) if den > 0 else 0)
    if nota_final > 0 and tele["apertura_borrosa"]:
        nota_final = max(1, nota_final - 2)
    if nota_final > 0 and tele["alerta_safe_bottom"]:
        nota_final = max(1, nota_final - 1)
    if tele["apertura_borrosa"]:
        partes_diag.append("ALERTA:apertura_borrosa")
    if tele["alerta_safe_bottom"]:
        partes_diag.append("ALERTA:safe_zone_inferior")

    ag_growth = res_ags.get("growth")
    ag_div = res_ags.get("divulgador")
    red_final = red_modo if red_modo != "ninguno" else str((ag_growth.get("redundante_con") if isinstance(ag_growth, dict) else None) or "ninguno")
    est_sug = str((ag_div.get("estilo_sugerido") if isinstance(ag_div, dict) else None) or "ProcesionNocturna")
    return {
        "modo": modo_str,
        "nota_1_10": nota_final,
        "pendiente_vision": sin_vision_real,
        "redundante_con": red_final,
        "diagnostico_duro": " | ".join(partes_diag)[:940],
        "recomendacion_estilo_remotion": est_sug if est_sug in estilos_disp else "ProcesionNocturna",
    }


def auditar_video_nativo_gemini(
    it: dict[str, Any],
    metricas_ig: dict[str, Any],
    aud_txt: str,
    otras_inspecciones: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    return auditar_video_comite_real(it, metricas_ig, aud_txt, otras_inspecciones or [it])


def reauditar_video_demo_lab(
    mp4_bytes: bytes,
    modo: str,
    cofradia: str,
    titulo_propuesta: str,
    que_hara: str,
    dhash_referencia: list[int] | None = None,
) -> dict[str, Any]:
    met = inspeccionar_mp4_real(mp4_bytes, modo)
    if not met.get("ok"):
        return {"aprobado": False, "nota_1_10": 1, "diagnostico_duro": str(met.get("error") or "MP4 demo inválido.")}

    fallos_duros: list[str] = []
    if float(met["duracion_s"]) < 5.0:
        fallos_duros.append(f"duración corta ({met['duracion_s']}s < 5s)")
    if float(met["mov_global"]) < 0.018:
        fallos_duros.append(f"imagen congelada (mov_global={met['mov_global']})")
    if met.get("apertura_borrosa"):
        fallos_duros.append(f"apertura borrosa (nitidez_f0={met['nitidez_f0']} << f2={met['nitidez_f2']})")
    lufs_i = met.get("lufs_i")
    if isinstance(lufs_i, (int, float)) and (lufs_i < -23.0 or lufs_i > -9.5):
        fallos_duros.append(f"loudness fuera de norma ({lufs_i} LUFS)")
    tp_db = met.get("true_peak_db")
    if isinstance(tp_db, (int, float)) and tp_db >= -0.1:
        fallos_duros.append(f"clipping audio ({tp_db} dBTP)")
    vol_max = met.get("vol_max_db")
    if isinstance(vol_max, (int, float)) and vol_max < -55.0:
        fallos_duros.append(f"audio mudo (vol_max={vol_max}dB)")
    if float(met.get("silencio_pct") or 0.0) > 35.0:
        fallos_duros.append(f"exceso de silencios ({met['silencio_pct']}%)")
    if float(met.get("similitud_interna") or 0.0) > 0.96:
        fallos_duros.append(f"vídeo estático (sim_interna={met['similitud_interna']})")

    if dhash_referencia and met.get("dhash_medio"):
        validos_ref = [int(h) for h in dhash_referencia if h]
        if validos_ref:
            max_sim = max(hl.similitud_dhash(int(met["dhash_medio"]), h) for h in validos_ref)
            if max_sim >= 0.93:
                fallos_duros.append(f"clon visual de modo existente (sim_dhash={max_sim})")

    if fallos_duros:
        return {
            "aprobado": False, "nota_1_10": 3,
            "duracion_s": met["duracion_s"], "mov_global": met["mov_global"],
            "mov_manos": met["mov_manos"], "vol_medio_db": met.get("vol_medio_db"),
            "lufs_i": lufs_i, "cortes_por_10s": met.get("cortes_por_10s"),
            "diagnostico_duro": "Fallo técnico duro: " + "; ".join(fallos_duros),
        }

    proxy = hl.generar_proxy_analisis_mp4(mp4_bytes)
    prompt_demo = (
        f"Inspector QA FAIL-CLOSED de '@lascorrelativasmurcianas'. Re-audita este MP4 DEMO (hoja 9:16 real):\n"
        f"- Modo: {modo} | Cofradía: {cofradia} | Propuesta: {titulo_propuesta}\n"
        f"- Objetivo: {que_hara[:1100]}\n"
        f"- Telemetría real: dur={met['duracion_s']}s | cortes/10s={met['cortes_por_10s']} | "
        f"mov={met['mov_global']} | nitidez_f0={met['nitidez_f0']} | LUFS={lufs_i} | "
        f"TP={tp_db}dBTP | silencio={met.get('silencio_pct')}% | safe_bottom_alert={met.get('alerta_safe_bottom')}.\n"
        "RECHAZA (`cumple_objetivo:false`, `nota_1_10<=3`) si ves: erratas en nombres históricos o subtítulos "
        "('Zarcillo', 'Gonia', 'sesión'), grabado/foto de otra advocación o ciudad, edificio en ruinas/genérico, "
        "titular desbordado/cortado o frases fusionadas, mapa inventado 'ARCHIVO -> MURCIA', iconos tapando letras, "
        "palabras pegadas, recuadro vacío 'RECREACIÓN ILUSTRADA' o caramelos en cofradía solemne.\n"
        'SOLO JSON: {"nota_1_10":7,"cumple_objetivo":true,"diagnostico_duro":"..."}'
    )
    dg = ia_comite.analizar_video_multimotor(
        prompt_demo, mp4_bytes=proxy, tira_jpg=bytes(met.get("tira_jpg") or b""),
        max_seg=100, max_tokens=700, tarea="auditar", nivel_razonamiento="LOW",
        claves_requeridas=("nota_1_10", "diagnostico_duro"),
    )
    if isinstance(dg, dict) and "nota_1_10" in dg:
        nota = _parse_nota_1_10(dg.get("nota_1_10"), default=0)
        cumple = _parse_bool(dg.get("cumple_objetivo"), default=(nota >= 6))
        return {
            "aprobado": bool(nota >= 6 and cumple and not met.get("alerta_safe_bottom")),
            "nota_1_10": nota, "duracion_s": met["duracion_s"],
            "mov_global": met["mov_global"], "mov_manos": met["mov_manos"],
            "vol_medio_db": met.get("vol_medio_db"), "lufs_i": lufs_i,
            "cortes_por_10s": met.get("cortes_por_10s"), "dhash_medio": met.get("dhash_medio"),
            "diagnostico_duro": str(dg.get("diagnostico_duro") or ""),
        }

    return {
        "aprobado": False, "pendiente_vision": True, "nota_1_10": 0,
        "duracion_s": met["duracion_s"], "mov_global": met["mov_global"],
        "mov_manos": met["mov_manos"], "vol_medio_db": met.get("vol_medio_db"),
        "lufs_i": lufs_i, "cortes_por_10s": met.get("cortes_por_10s"),
        "diagnostico_duro": (
            f"FAIL-CLOSED: Telemetría OK (dur={met['duracion_s']}s, cortes/10s={met['cortes_por_10s']}, "
            f"LUFS={lufs_i}), pero ninguna IA visual respondió."
        ),
    }


def leer_feedback_humano_para_creativo() -> str:
    lineas: list[str] = []
    for r in _leer_rango(f"'{TAB_PROPUESTAS}'!D2:L"):
        if len(r) >= 9 and str(r[8]).strip().upper() == "DESCARTADO":
            lineas.append(f"- [RECHAZADA] {r[1]}: {str(r[2])[:120]}")
    for r in _leer_rango("'Memoria_Editorial_Humana'!C2:K"):
        if len(r) >= 9 and str(r[0]).upper() in ("FEEDBACK_LAB", "DESCARTE_REEL", "EDICION_LOCUCION") and str(r[7] or "").strip():
            lineas.append(f"- [{r[0]}] {r[7]}")
    return "\n".join(lineas[-12:])


def _sanear_propuestas(raw_props: object) -> list[dict[str, Any]]:
    if isinstance(raw_props, dict):
        items: list[Any] = [raw_props]
    elif isinstance(raw_props, list):
        items = raw_props
    else:
        return []
    return [
        {
            "tipo": str(it.get("tipo") or "NUEVO_MODO").upper(),
            "titulo": str(it.get("titulo") or "Mejora audiovisual").strip()[:75],
            "que_falla": str(it.get("que_falla") or "Ritmo o retención").strip()[:650],
            "causa_raiz": str(it.get("causa_raiz") or "Edición / montaje").strip()[:450],
            "que_hara": str(it.get("que_hara") or "").strip()[:1100],
            "riesgo": str(it.get("riesgo") or "BAJO").upper(),
            "garantias": str(it.get("garantias") or "Aislado en rama lab + fail-closed QA")[:400],
            "archivos": _normalizar_lista_archivos(it.get("archivos")),
            "especificacion_tecnica": str(it.get("especificacion_tecnica") or "")[:500],
        }
        for it in items if isinstance(it, dict)
    ]


def generar_propuestas_y_tendencias(
    diagnosticos: list[dict[str, Any]],
    inspecciones: list[dict[str, Any]],
    metricas_ig: dict[str, Any],
    inteligencia_externa: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    del inspecciones
    feedback_h = leer_feedback_humano_para_creativo()
    fb_ig_auto = _leer_feedback_ig_auto()
    raw_vv = inteligencia_externa.get("videos_vistos")
    raw_ig = inteligencia_externa.get("ig_metricas_reales")
    raw_web = inteligencia_externa.get("web_items")
    videos_vistos: list[Any] = raw_vv if isinstance(raw_vv, list) else []
    ig_reales: list[Any] = raw_ig if isinstance(raw_ig, list) else []
    web_items: list[Any] = raw_web if isinstance(raw_web, list) else []
    hay_fuentes = bool(videos_vistos or ig_reales or web_items)

    prompt = f"""Director Creativo Jefe de '@lascorrelativasmurcianas' (documental histórico museográfico de Murcia, cero neones).
Diagnóstico Comité 4 Agentes: {json.dumps(diagnosticos, ensure_ascii=False)}
Bucle Feedback_IG_Auto: {json.dumps(fb_ig_auto, ensure_ascii=False)}
Capacidades REALES verificadas (incluye CinemaKit v2 y núcleo v2.5): {construir_inventario_herramientas_reales()}
Rechazos editor humano: {feedback_h or '(Ninguno)'}
Métricas IG: {json.dumps(metricas_ig, ensure_ascii=False)[:1800]}
Evidencia externa real: videos={json.dumps(videos_vistos, ensure_ascii=False)[:2200]} | ig={json.dumps(ig_reales, ensure_ascii=False)[:1000]} | web={json.dumps(web_items, ensure_ascii=False)[:900]}

REGLAS ANTI-CLON Y RIGOR:
1) NO propongas volver a crear primitivas que ya existen en `cinema_kit_v2` ni en `garantias_nucleo_v25`.
2) Prioriza mejoras transversales en `departamento_audiovisual.py`, `auditor_reels.py` y `herramientas_lab.py` que mejoren todos los modos sin romper los modos legados de Instagram.
3) Prohibido proponer mapas abstractos sin geografía real (`ARCHIVO -> MURCIA`) o clickbait hueco.
4) No des por instalados paquetes opcionales de `upgrades_opcionales_futuros` hasta que estén en `package.json`.
5) Si no hay evidencias externas reales, devuelve `"tendencias_adaptadas": []`.
SOLO JSON: {{"tendencias_adaptadas":[{{"tendencia_viral":"...","tipo_evidencia":"VIDEO_VISTO|META_API_IG|ARTICULO_WEB","url_fuente":"https://...","como_adaptar_murcia":"...","que_descartar":"...","idea_modo_nuevo":"..."}}],"propuestas":[{{"tipo":"MEJORA_MODO|NUEVO_MODO","titulo":"...","que_falla":"...","causa_raiz":"...","que_hara":"...","riesgo":"BAJO|MEDIO","garantias":"...","archivos":["departamento_audiovisual.py"],"especificacion_tecnica":"..."}}]}}"""

    d = ia_comite.analizar_texto_multimotor(
        prompt, max_seg=90, max_tokens=2400, tarea="estrategia",
        nivel_razonamiento="MEDIUM", claves_requeridas=("propuestas",),
    )
    if not isinstance(d, dict):
        return [], []
    urls_validas = {
        str(x.get("url_real") or x.get("permalink") or x.get("url") or "").strip()
        for x in (videos_vistos + ig_reales + web_items)
        if isinstance(x, dict)
    } - {""}
    out_t: list[dict[str, Any]] = []
    if hay_fuentes and isinstance(d.get("tendencias_adaptadas"), list):
        for t in d["tendencias_adaptadas"][:4]:
            if not isinstance(t, dict):
                continue
            u_f = str(t.get("url_fuente") or "").strip()
            if u_f and u_f not in urls_validas:
                u_f = next(iter(urls_validas), "")
            t["url_fuente"] = u_f
            t["tipo_evidencia"] = (
                "VIDEO_VISTO" if any(isinstance(x, dict) and x.get("url_real") == u_f for x in videos_vistos)
                else ("META_API_IG" if any(isinstance(x, dict) and x.get("permalink") == u_f for x in ig_reales) else "ARTICULO_WEB")
            )
            out_t.append(t)
    return _sanear_propuestas(d.get("propuestas")), out_t


def main() -> int:
    t_inicio = time.time()
    print("==========================================================")
    print(f"  AUDITOR CREATIVO DE REELS {RUBRICA_VER} (9:16 REAL + RIGOR)")
    print("==========================================================")
    _asegurar_pestanas()
    fecha_str = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")

    muestras = recopilar_muestras_por_modo()
    if not muestras:
        print("⚠️ No hay vídeos en Cola_Reels con estado LISTO/PROGRAMADO_APP.")
        return 0

    metricas_ig = recopilar_metricas_ig_por_formato()
    aud_txt = "\n".join(" | ".join(str(c) for c in r[:4]) for r in _leer_rango("'Auditoria_IG'!A1:D42") if r)

    inspecciones: list[dict[str, Any]] = []
    for m in muestras:
        if (time.time() - t_inicio) > DEADLINE_JOB_S - 180:
            break
        b_mp4 = _descargar_drive(m["vid_id"])
        if not b_mp4:
            continue
        met = inspeccionar_mp4_real(b_mp4, m["modo"])
        if not met.get("ok"):
            continue
        tira_url = _subir_tira_drive(bytes(met["tira_jpg"]), f"audit_frames_{m['modo'].lower()}_{int(time.time())}.jpg")
        inspecciones.append({**m, **met, "tira_url": tira_url})

    if not inspecciones:
        return 0

    diag_list: list[dict[str, Any]] = []
    for it in inspecciones:
        if (time.time() - t_inicio) > DEADLINE_JOB_S - 120:
            print("   [Aviso] Presupuesto de tiempo alcanzado; pasando a consolidación.")
            break
        dg = _buscar_auditoria_previa_reciente(str(it["modo"]), str(it["id_reel"]), horas=36)
        if dg:
            print(f"-> [{it['modo']}] Reutilizando auditoría {RUBRICA_VER} ({dg.get('nota_1_10')}/10).")
        else:
            print(f"-> Auditando [{it['modo']}] ({it['id_reel']}) [dur={it['duracion_s']}s | cortes/10s={it['cortes_por_10s']} | LUFS={it.get('lufs_i')}]...")
            dg = auditar_video_comite_real(it, metricas_ig, aud_txt, inspecciones)
            if dg:
                print(f"   ✓ [{it['modo']}]: {dg.get('nota_1_10')}/10 | {str(dg.get('diagnostico_duro', ''))[:110]}...")
        if dg:
            diag_list.append(dg)

    diag_map: dict[str, dict[str, Any]] = {str(d.get("modo") or "").upper(): d for d in diag_list}
    filas_crea = [
        [
            fecha_str, it["modo"], it["id_reel"],
            "PENDIENTE_VISION" if diag_map.get(str(it["modo"]), {}).get("pendiente_vision") else (diag_map.get(str(it["modo"]), {}).get("nota_1_10") or "-"),
            it["mov_global"], it["mov_manos"], it["manos_detectadas_frames"],
            json.dumps(metricas_ig.get(f"REEL_{it['modo']}", metricas_ig.get(str(it["modo"]), {})), ensure_ascii=False),
            diag_map.get(str(it["modo"]), {}).get("redundante_con", "-"),
            str(diag_map.get(str(it["modo"]), {}).get("diagnostico_duro") or f"[{RUBRICA_VER}] sin_vision_real | dur={it['duracion_s']}s cortes/10s={it['cortes_por_10s']} LUFS={it.get('lufs_i')}")[:950],
            it.get("tira_url", ""),
        ]
        for it in inspecciones
    ]
    if filas_crea and sheets_svc is not None:
        _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_CREATIVO}'!A:K", valueInputOption="RAW", body={"values": filas_crea}))

    inteligencia_ext = buscar_y_ver_tendencias_reels_reales(t_inicio=t_inicio)
    propuestas, tendencias_adaptadas = generar_propuestas_y_tendencias(diag_list, inspecciones, metricas_ig, inteligencia_ext)

    if tendencias_adaptadas and sheets_svc is not None:
        t_vistas = {str(r[2]).strip().lower() for r in _leer_rango(f"'{TAB_TENDENCIAS}'!A2:C") if len(r) >= 3}
        nuevas_t: list[list[str]] = []
        for idx_t, t_it in enumerate(tendencias_adaptadas[:4]):
            nom_t = str(t_it.get("tendencia_viral") or "").strip()[:120]
            if not nom_t or nom_t.lower() in t_vistas:
                continue
            t_vistas.add(nom_t.lower())
            ev_tipo = str(t_it.get("tipo_evidencia") or "ARTICULO_WEB")
            pref_ev = "✅ [VÍDEO VISTO]" if ev_tipo == "VIDEO_VISTO" else ("📊 [IG META API]" if ev_tipo == "META_API_IG" else "🌐 [WEB]")
            nuevas_t.append([
                f"TEND_{int(time.time())}_{idx_t}", fecha_str, nom_t,
                f"{pref_ev} {t_it.get('url_fuente', '')} — {t_it.get('como_adaptar_murcia', '')}"[:500],
                str(t_it.get("que_descartar") or "")[:300],
                str(t_it.get("idea_modo_nuevo") or "")[:550], "NUEVA",
            ])
        if nuevas_t:
            _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_TENDENCIAS}'!A:G", valueInputOption="RAW", body={"values": nuevas_t}))

    activos_tit = {
        str(r[4]).strip().lower()
        for r in _leer_rango(f"'{TAB_PROPUESTAS}'!A2:L")
        if len(r) >= 12 and str(r[11]).strip().upper() in ("PROPUESTA", "CREANDO_PR", "PR_ABIERTO", "PROBANDO")
    }
    nuevas_props: list[list[str]] = []
    for idx, p in enumerate(propuestas):
        tit = str(p.get("titulo") or "").strip()[:95]
        if not tit or tit.lower() in activos_tit:
            continue
        activos_tit.add(tit.lower())
        que_hara = str(p.get("que_hara") or "")
        spec = str(p.get("especificacion_tecnica") or "")
        if spec and spec not in que_hara:
            que_hara = f"{que_hara}\n[SPEC]: {spec}"
        archs_lista = _normalizar_lista_archivos(p.get("archivos"))
        nuevas_props.append([
            f"LAB_{int(time.time())}_{idx}", fecha_str, "AUDITOR_CREATIVO",
            str(p.get("tipo") or "NUEVO_MODO").upper(), tit,
            str(p.get("que_falla") or "")[:650], str(p.get("causa_raiz") or "")[:450],
            que_hara[:1100], str(p.get("riesgo") or "BAJO").upper(),
            str(p.get("garantias") or "Aislado en rama lab + fail-closed QA")[:400],
            ", ".join(archs_lista)[:220],
            "PROPUESTA", "", "", "", "",
        ])
    if nuevas_props and sheets_svc is not None:
        _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!A:P", valueInputOption="RAW", body={"values": nuevas_props}))
        notificador.enviar_aviso(
            f"🎬 Nuevas propuestas creativas {RUBRICA_VER}",
            "\n".join(f"- {np_[0]}: {np_[4]}" for np_ in nuevas_props),
        )

    print(f"-> Fin Auditoría Creativa {RUBRICA_VER}: {len(filas_crea)} modos | {len(tendencias_adaptadas)} tendencias | {len(nuevas_props)} propuestas ({int(time.time() - t_inicio)}s).")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main() or 0)
    except KeyboardInterrupt:
        sys.exit(130)
