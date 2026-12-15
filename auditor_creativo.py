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
        r = requests.post(
            DRIVE_UPLOAD_URL,
            json=payload,
            allow_redirects=True,
            timeout=35,
        )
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


def _inspeccionar_api_modulo_py(rel_path: str) -> dict:
    full_p = os.path.join(ROOT, rel_path)
    if not os.path.isfile(full_p):
        return {"presente": False}
    try:
        with open(full_p, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=rel_path)
        funcs, clases, consts = [], [], []
        for n in tree.body:
            if isinstance(n, ast.FunctionDef) and not n.name.startswith("_"):
                args = [a.arg for a in n.args.args]
                funcs.append(f"{n.name}({', '.join(args[:6])})")
            elif isinstance(n, ast.ClassDef) and not n.name.startswith("_"):
                metodos = [m.name for m in n.body if isinstance(m, ast.FunctionDef) and not m.name.startswith("_")]
                clases.append(f"{n.name}[{', '.join(metodos[:5])}]")
            elif isinstance(n, ast.Assign):
                for tgt in n.targets:
                    if isinstance(tgt, ast.Name) and tgt.id.isupper() and not tgt.id.startswith("_"):
                        consts.append(tgt.id)
        return {"presente": True, "clases": clases[:10], "funciones": funcs[:22], "constantes": consts[:15]}
    except Exception as e:
        return {"presente": True, "error": str(e)[:120]}


def construir_inventario_herramientas_reales() -> str:
    inv = {
        "herramientas_lab.py": _inspeccionar_api_modulo_py("herramientas_lab.py"),
        "estudio_vivo.py": _inspeccionar_api_modulo_py("estudio_vivo.py"),
        "cine_huerta.py": _inspeccionar_api_modulo_py("cine_huerta.py"),
        "modos_lab.py": _inspeccionar_api_modulo_py("modos_lab.py"),
    }

    plugins_dir = os.path.join(ROOT, "modos_lab_plugins")
    if os.path.isdir(plugins_dir):
        inv["modos_lab_plugins"] = sorted(
            f"modos_lab_plugins/{fn}" for fn in os.listdir(plugins_dir)
            if fn.endswith(".py") and fn != "__init__.py"
        )

    rem_pkg = os.path.join(ROOT, "remotion_tv", "package.json")
    rem_info = {"presente": os.path.isdir(os.path.join(ROOT, "remotion_tv"))}
    if os.path.isfile(rem_pkg):
        try:
            with open(rem_pkg, "r", encoding="utf-8") as fp:
                pj = json.load(fp)
            deps = dict(pj.get("dependencies") or {})
            rem_info["paquetes"] = {k: v for k, v in deps.items() if k in ("remotion", "@remotion/cli", "roughjs", "react")}
        except Exception:
            pass
    rem_root = os.path.join(ROOT, "remotion_tv", "src", "Root.tsx")
    if os.path.isfile(rem_root):
        try:
            with open(rem_root, "r", encoding="utf-8") as fr:
                txt_r = fr.read()
            rem_info["composiciones"] = re.findall(r'<Composition[^>]*\bid=["\']([^"\']+)["\']', txt_r)
        except Exception:
            pass
    inv["remotion_tv"] = rem_info

    bins = {
        "ffmpeg_sidechain_loudnorm": bool(shutil.which("ffmpeg")),
        "tesseract_ocr": bool(shutil.which("tesseract")),
        "yt_dlp": bool(shutil.which("yt-dlp")),
        "cv2": True,
        "PIL": True,
        "mediapipe": False,
        "onnxruntime_esrgan_dav2": False,
    }
    for lib_n, k_b in (("mediapipe", "mediapipe"), ("onnxruntime", "onnxruntime_esrgan_dav2")):
        try:
            __import__(lib_n)
            bins[k_b] = True
        except Exception:
            pass
    inv["entorno_binarios"] = bins
    return json.dumps(inv, ensure_ascii=False, indent=2)[:5800]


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
            "skip_3s_pct": round(sum(v["skip"]) / len(v["skip"]), 1) if v["skip"] else "-",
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


def _analizar_mp4_gemini(mp4_bytes: bytes, prompt: str) -> dict | None:
    gem_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    if not gem_keys or not mp4_bytes:
        return None
    ahora = time.time()
    for mod in ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False)[:2]:
        if ahora < _GEMINI_VID_COOLDOWN.get(mod, 0):
            continue
        for k in gem_keys:
            if (k, mod) in _GEMINI_VID_AGOTADOS:
                continue
            try:
                client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=50_000))
                if len(mp4_bytes) < 18_000_000:
                    part_v = types.Part.from_bytes(data=mp4_bytes, mime_type="video/mp4")
                else:
                    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
                        tf.write(mp4_bytes)
                        tmp_p = tf.name
                    try:
                        up = client.files.upload(file=tmp_p)
                        while getattr(up.state, "name", "") == "PROCESSING":
                            time.sleep(2)
                            up = client.files.get(name=up.name)
                        part_v = up
                    finally:
                        os.remove(tmp_p)
                cfg_kw = {"response_mime_type": "application/json", "temperature": 0.1}
                if "3.8" in mod or "4-" in mod:
                    cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                resp = client.models.generate_content(
                    model=mod, contents=[part_v, prompt],
                    config=types.GenerateContentConfig(**cfg_kw),
                )
                d = _extraer_json_txt(resp.text)
                if d:
                    return d
            except Exception as e:
                err = str(e)
                print(f"   [Gemini Video {mod}] {err[:110]}")
                if any(c in err for c in ("429", "RESOURCE_EXHAUSTED", "403", "API_KEY_INVALID")):
                    _GEMINI_VID_AGOTADOS.add((k, mod))
                elif any(c in err for c in ("503", "504", "UNAVAILABLE", "DEADLINE_EXCEEDED", "timed out")):
                    _GEMINI_VID_COOLDOWN[mod] = time.time() + 180
                    break
    return None


def buscar_y_ver_tendencias_reels_reales() -> tuple[str, list[str]]:
    """
    Busca ejemplos reales de Reels/Shorts documentales en tendencia, intenta descargar
    hasta 2 muestras cortas con yt-dlp para que Gemini Video las VEA y extraiga técnicas,
    y combina con análisis web (GoogleSearch + DuckDuckGo) sin fallar si cloud IP bloquea descarga.
    """
    snippets = []
    video_urls = []
    if DDGS is not None:
        queries = (
            "instagram reels history documentary editing style retention hook 3 seconds 2026",
            "johnny harris vox style newspaper article highlight pop out animation",
            "site:youtube.com/shorts historia documental periodico antiguo",
            "site:tiktok.com/@ history newspaper documentary editing",
        )
        for q in queries:
            try:
                for it in list(DDGS().text(q, max_results=3)):
                    u = str(it.get("href") or it.get("url") or "").strip()
                    snippets.append(f"- {it.get('title','')}: {it.get('body','')[:190]}")
                    if any(dom in u for dom in ("youtube.com/shorts/", "youtu.be/", "tiktok.com/", "instagram.com/reel/")):
                        if u not in video_urls:
                            video_urls.append(u)
            except Exception:
                pass

    observaciones_video = []
    yt_bin = shutil.which("yt-dlp")
    if yt_bin and video_urls:
        with tempfile.TemporaryDirectory() as tmp_v:
            for idx_u, v_url in enumerate(video_urls[:3]):
                if len(observaciones_video) >= 2:
                    break
                out_tpl = os.path.join(tmp_v, f"ref_{idx_u}.mp4")
                try:
                    rc = subprocess.run(
                        [
                            yt_bin, "-f", "mp4[height<=1080][filesize<16M]/best[filesize<16M]",
                            "--no-playlist", "--socket-timeout", "12", "--max-downloads", "1",
                            "-o", out_tpl, v_url,
                        ],
                        capture_output=True, text=True, timeout=30,
                    )
                    if rc.returncode == 0 and os.path.exists(out_tpl) and os.path.getsize(out_tpl) > 25_000:
                        with open(out_tpl, "rb") as fmp:
                            b_ref = fmp.read()
                        p_ref = (
                            "Analiza este vídeo documental/histórico viral real. "
                            "Describe en JSON SOLO: {\"hook_0_3s\": \"...\", \"animacion_texto_papel\": \"...\", "
                            "\"ritmo_y_transiciones\": \"...\", \"audio_y_sfx\": \"...\", \"que_aprovechar_para_semana_santa_murcia\": \"...\"}"
                        )
                        dg_v = _analizar_mp4_gemini(b_ref, p_ref)
                        if dg_v:
                            observaciones_video.append(f"[VÍDEO REAL {v_url}]: {json.dumps(dg_v, ensure_ascii=False)}")
                except Exception:
                    pass

    return "\n".join(snippets)[:2200], observaciones_video


def auditar_video_nativo_gemini(it: dict, metricas_ig: dict, aud_txt: str) -> dict | None:
    mp4_bytes = it.get("mp4_bytes") or b""
    met_modo = metricas_ig.get(f"REEL_{it['modo']}", metricas_ig.get(it["modo"], {}))
    prompt = f"""Eres el Comité Mundial de Montaje Cinematográfico, Retención 3s y Audio de '@lascorrelativasmurcianas' (historia inédita y Semana Santa de Murcia).
MIRA Y ESCUCHA ESTE VÍDEO MP4 REAL DEL MODO [{it['modo']}] ({it['cofradia']}).
Telemetría medida: dur={it['duracion_s']}s | res={it['resolucion']} | mov_global={it['mov_global']} | mov_manos={it['mov_manos']} | manos_mediapipe={it['manos_detectadas_frames']} | hook_3s={it['hook_3s_delta']} | vol_medio={it.get('vol_medio_db')}dB.
Métricas IG reales de este modo: {json.dumps(met_modo, ensure_ascii=False)}
Audiencia IG: {aud_txt[:700]}

SÉ BRUTALMENTE HONESTO (cero peloteo). Señala cada fallo visual o de audio con MINUTO:SEGUNDO exacto.
DEVUELVE SOLO JSON:
{{
  "modo": "{it['modo']}",
  "nota_1_10": 6,
  "redundante_con": "ninguno | OTRO_MODO",
  "diagnostico_duro": "Crítica directa con minutos:segundos exactos tras ver y oír el vídeo..."
}}"""
    d = _analizar_mp4_gemini(mp4_bytes, prompt)
    return d if (d and "nota_1_10" in d) else None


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

    prompt_demo = f"""Eres el Inspector de Calidad del Laboratorio de '@lascorrelativasmurcianas'.
Re-audita este VÍDEO DEMO recién renderizado para la propuesta:
- Modo: {modo} | Cofradía muestra: {cofradia}
- Título propuesta: {titulo_propuesta}
- Lo que debía lograr: {que_hara[:800]}

Telemetría real medida: dur={met['duracion_s']}s | res={met['resolucion']} | mov_global={met['mov_global']} | mov_manos={met['mov_manos']} | hook_3s={met['hook_3s_delta']} | vol_medio={met.get('vol_medio_db')}dB.

Mira y escucha el vídeo completo:
1. ¿Tiene aspecto documental realista y sobrio (sin caras deformadas, sin neones/cajas baratas, sin texto tapado)?
2. ¿Cumple visualmente lo prometido en la propuesta?
3. Si hay un fallo real, indícalo con minuto:segundo exacto para corregirlo antes de enseñárselo al editor.

DEVUELVE SOLO JSON:
{{
  "nota_1_10": 7,
  "cumple_objetivo": true,
  "diagnostico_duro": "Resumen claro y honesto tras ver y oír la demo..."
}}"""

    dg = _analizar_mp4_gemini(mp4_bytes, prompt_demo)
    if dg and "nota_1_10" in dg:
        nota = int(dg.get("nota_1_10") or 0)
        cumple = bool(dg.get("cumple_objetivo", nota >= 6))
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
        "diagnostico_duro": f"Telemetría técnica OK (dur={met['duracion_s']}s, mov={met['mov_global']}, vol={met.get('vol_medio_db')}dB; sin análisis Gemini Video disponible).",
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


def generar_propuestas_y_tendencias(
    diagnosticos: list[dict],
    inspecciones: list[dict],
    metricas_ig: dict,
    tendencias_web: str,
    obs_videos_ref: list[str],
) -> tuple[list[dict], list[dict]]:
    feedback_h = leer_feedback_humano_para_creativo()
    inventario_real = construir_inventario_herramientas_reales()
    bloque_vid_ref = "\n".join(obs_videos_ref) if obs_videos_ref else "(Sin descarga directa de MP4 externo en este turno; usar búsqueda web)"

    prompt = f"""Eres el Director Creativo Jefe de '@lascorrelativasmurcianas' (Semana Santa e historia documental de Murcia capital; estética sobria, elegante, museográfica — CERO aspectos artificiales, CERO neones ni caras de muñeco).
Diagnóstico real tras ver y escuchar los MP4 actuales:
{json.dumps(diagnosticos, ensure_ascii=False, indent=2)}

INVENTARIO REAL DEL MOTOR PRO EN EL REPOSITORIO:
{inventario_real}
(Destacado: `herramientas_lab.renderizar_con_remotion_lab` ejecuta Remotion `LabEditorial` con párrafo pop-out estilo El Profeta, subrayado `Rough.js` sobre OCR exacto `Tesseract`, extracción/destramado FFT + `Real-ESRGAN x2` de fotos de periódico y animación 2.5D multicapa sin deformar caras, más audio sidechain `-14 LUFS`).

CRITERIO Y RECHAZOS DEL EDITOR HUMANO:
{feedback_h or "(Sin rechazos recientes)"}

Métricas IG por subformato: {json.dumps(metricas_ig, ensure_ascii=False)}
ANÁLISIS DE VÍDEOS VIRALES DE REFERENCIA VISTOS POR GEMINI VIDEO:
{bloque_vid_ref[:1800]}

TENDENCIAS WEB RECIENTES DE REELS DOCUMENTALES:
{tendencias_web[:1600]}

TAREA 1 — TENDENCIAS IG ADAPTADAS A NUESTRO ESTILO:
Extrae 3 tendencias reales concretas y explica QUÉ coger para nuestra estética de archivo histórico murciano y QUÉ descartar por cutre/ajeno.

TAREA 2 — PROPUESTAS IMPLEMENTABLES EN `modos_lab_plugins/*.py` o `remotion_tv/src/` (entre 2 y 4):
- PROHIBIDO proponer caras caminando con IA ni deformaciones 2D de personas ni rectángulos Pillow cutres.
- Apóyate en `herramientas_lab.py` (extracción + destramado + ESRGAN + 2.5D multicapa + OCR palabras + sidechain) y `LabEditorial.tsx` (efecto Profeta pop-out).

DEVUELVE SOLO JSON:
{{
  "tendencias_adaptadas": [
    {{
      "tendencia_viral": "Nombre breve del recurso o estilo viral",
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
      "especificacion_tecnica": "Detalles de tiempos, párrafo pop-out, foto extraída 2.5D multicapa, subrayado OCR y audio sidechain."
    }}
  ]
}}"""

    gem_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    parts = [types.Part.from_bytes(data=it["tira_jpg"], mime_type="image/jpeg") for it in inspecciones if it.get("tira_jpg")] + [prompt]
    for mod in ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False)[:3]:
        for k in gem_keys:
            try:
                client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=45_000))
                cfg_kw = {"response_mime_type": "application/json", "temperature": 0.15}
                if "3.8" in mod or "4-" in mod:
                    cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                resp = client.models.generate_content(model=mod, contents=parts, config=types.GenerateContentConfig(**cfg_kw))
                d = _extraer_json_txt(resp.text)
                if d and isinstance(d.get("propuestas"), list):
                    return d["propuestas"], (d.get("tendencias_adaptadas") or [])
            except Exception:
                pass
    groq_k = os.environ.get("GROQ_API_KEY", "").split(",")[0].strip()
    if groq_k:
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
                if r.status_code == 200:
                    d = _extraer_json_txt(r.json()["choices"][0]["message"].get("content") or "")
                    if d and isinstance(d.get("propuestas"), list):
                        return d["propuestas"], (d.get("tendencias_adaptadas") or [])
            except Exception:
                pass
    return [], []


def main():
    print("==========================================================")
    print("  AUDITOR CREATIVO DE REELS v2.3 (PROFETA 2.5D + TENDENCIAS)")
    print("==========================================================")
    _asegurar_pestanas()
    ahora_es = datetime.now(TZ_ES)
    fecha_str = ahora_es.strftime("%d/%m/%Y %H:%M")

    muestras = recopilar_muestras_por_modo()
    if not muestras:
        print("⚠️ No hay vídeos en Cola_Reels con estado LISTO/PROGRAMADO_APP para auditar.")
        return

    metricas_ig = recopilar_metricas_ig_por_formato()
    aud_rows = _leer_rango("'Auditoria_IG'!A1:D42")
    aud_txt = "\n".join(" | ".join(r[:4]) for r in aud_rows if r)

    inspecciones, diag_list = [], []
    for m in muestras:
        print(f"-> Descargando y viendo MP4 [{m['modo']}] ({m['id_reel']})...")
        b_mp4 = _descargar_drive(m["vid_id"])
        if not b_mp4:
            print(f"   ⚠️ No se pudo descargar {m['vid_id']} de Drive.")
            continue
        met = inspeccionar_mp4_real(b_mp4, m["modo"])
        if not met.get("ok"):
            continue
        tira_url = _subir_tira_drive(met["tira_jpg"], f"audit_frames_{m['modo'].lower()}_{int(time.time())}.jpg")
        it = dict(m, **met, tira_url=tira_url)
        inspecciones.append(it)
        print(f"   Telemetría: {met['duracion_s']}s | mov={met['mov_global']} | manos={met['mov_manos']} ({met['manos_detectadas_frames']}) | vol={met.get('vol_medio_db')}dB")

        dg = auditar_video_nativo_gemini(it, metricas_ig, aud_txt)
        if dg:
            diag_list.append(dg)
            print(f"   ✓ Gemini Video [{m['modo']}]: {dg.get('nota_1_10')}/10 | Redundante: {dg.get('redundante_con')}")

    if not inspecciones:
        print("⚠️ No se pudo inspeccionar ningún vídeo MP4.")
        return

    diag_map = {str(d.get("modo") or "").upper(): d for d in diag_list}
    filas_crea = []
    for it in inspecciones:
        dg = diag_map.get(it["modo"], {})
        met_ig_str = json.dumps(metricas_ig.get(f"REEL_{it['modo']}", metricas_ig.get(it["modo"], {})), ensure_ascii=False)
        diag_txt = dg.get("diagnostico_duro") or (
            f"Mov={it['mov_global']}, manos={it['mov_manos']} ({it['manos_detectadas_frames']}), vol={it.get('vol_medio_db')}dB. "
            + ("⚠️ Manos estáticas o ausentes." if it["mov_manos"] < 0.7 else "Movimiento presente.")
        )
        filas_crea.append([
            fecha_str, it["modo"], it["id_reel"], dg.get("nota_1_10", "-"),
            it["mov_global"], it["mov_manos"], it["manos_detectadas_frames"],
            met_ig_str, dg.get("redundante_con", "-"), diag_txt[:950], it.get("tira_url", ""),
        ])

    if filas_crea and sheets_svc:
        sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_CREATIVO}'!A:K",
            valueInputOption="RAW",
            body={"values": filas_crea},
        ).execute()

    tendencias_web, obs_vid_ref = buscar_y_ver_tendencias_reels_reales()
    propuestas, tendencias_adaptadas = generar_propuestas_y_tendencias(
        diag_list, inspecciones, metricas_ig, tendencias_web, obs_vid_ref
    )

    if tendencias_adaptadas and sheets_svc:
        rows_t = _leer_rango(f"'{TAB_TENDENCIAS}'!A2:C")
        t_vistas = {str(r[2]).strip().lower() for r in rows_t if len(r) >= 3}
        nuevas_t = []
        for idx_t, t_it in enumerate(tendencias_adaptadas[:4]):
            nom_t = str(t_it.get("tendencia_viral") or "").strip()[:120]
            if not nom_t or nom_t.lower() in t_vistas:
                continue
            t_vistas.add(nom_t.lower())
            nuevas_t.append([
                f"TEND_{int(time.time())}_{idx_t}",
                fecha_str,
                nom_t,
                str(t_it.get("como_adaptar_murcia") or "")[:450],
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

    print(f"-> Auditoría Creativa completada: {len(filas_crea)} modos auditados | {len(obs_vid_ref)} vídeos virales vistos | {len(tendencias_adaptadas)} tendencias IG | {len(nuevas_props)} propuestas.")


if __name__ == "__main__":
    main()