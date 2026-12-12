import base64
import io
import json
import os
import re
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
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID
ID_REEL_OBJETIVO = os.environ.get("ID_REEL_OBJETIVO", "").strip()

TAB_CREATIVO = "Auditoria_Creativa_Reels"
TAB_PROPUESTAS = "Propuestas_Mejora"
ROOT = os.path.dirname(os.path.abspath(__file__))

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
sheets_svc = build("sheets", "v4", credentials=creds)


def _asegurar_pestanas():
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


def _leer_rango(rango: str) -> list[list]:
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
        r = requests.post(
            DRIVE_UPLOAD_URL,
            json={"folderId": DRIVE_FOLDER_ID or "HISTORIAS_IG", "fileName": nombre, "mimeType": "image/jpeg", "fileBase64": base64.b64encode(jpg_bytes).decode("utf-8")},
            allow_redirects=True, timeout=35,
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
    mov_global = float(np.mean(mag))
    # Zona inferior-media donde suelen estar las manos / teclado / pluma (y: 52%..92%)
    mov_manos = float(np.mean(mag[250:440, 40:230]))
    return round(mov_global, 3), round(mov_manos, 3)


def inspeccionar_mp4_real(mp4_bytes: bytes, modo: str) -> dict:
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
        tf.write(mp4_bytes)
        mp4_path = tf.name
    try:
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
        frames_tira = []
        manos_hits = 0
        movs_glob, movs_manos = [], []

        for t_s in pts:
            idx_a = int(t_s * fps)
            idx_b = min(n_frames - 1, idx_a + int(0.45 * fps))
            fa = _leer_idx(idx_a)
            fb = _leer_idx(idx_b)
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
                    mg, mm = _flujo_optico_par(fa, fb)
                    movs_glob.append(mg)
                    movs_manos.append(mm)

        hook_delta = 0.0
        if len(frames_tira) >= 2:
            g0 = cv2.resize(cv2.cvtColor(frames_tira[0][1], cv2.COLOR_BGR2GRAY), (180, 320))
            g1 = cv2.resize(cv2.cvtColor(frames_tira[1][1], cv2.COLOR_BGR2GRAY), (180, 320))
            hook_delta = round(float(np.mean(np.abs(g1.astype(np.float32) - g0.astype(np.float32)))), 2)

        cap.release()

        # Tira visual 2x2 de los 4 momentos clave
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
            "mov_global": round(sum(movs_glob) / max(1, len(movs_glob)), 3),
            "mov_manos": round(sum(movs_manos) / max(1, len(movs_manos)), 3),
            "hook_3s_delta": hook_delta,
            "manos_detectadas_frames": f"{manos_hits}/{len(frames_tira)}",
            "tira_jpg": buf.getvalue(),
        }
    finally:
        try:
            os.remove(mp4_path)
        except Exception:
            pass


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


def buscar_tendencias_reels_historia() -> str:
    if DDGS is None:
        return ""
    snippets = []
    for q in (
        "instagram reels history documentary retention hook 3 seconds editing 2026",
        "archival newspaper documentary video style social media engagement",
    ):
        try:
            for it in list(DDGS(timeout=10).text(q, max_results=3)):
                snippets.append(f"- {it.get('title','')}: {it.get('body','')[:180]}")
        except Exception:
            pass
    return "\n".join(snippets)[:1400]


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


def consultar_comite_creativo(inspecciones: list[dict], metricas_ig: dict, tendencias: str) -> dict | None:
    gem_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    aud_rows = _leer_rango("'Auditoria_IG'!A1:D42")
    aud_txt = "\n".join(" | ".join(r[:4]) for r in aud_rows if r)[:2500]
    resumen_tecnico = [
        {
            "modo": it["modo"],
            "cofradia_muestra": it["cofradia"],
            "duracion_s": it["duracion_s"],
            "resolucion": it["resolucion"],
            "mov_global_flow": it["mov_global"],
            "mov_zona_manos_flow": it["mov_manos"],
            "hook_3s_delta_px": it["hook_3s_delta"],
            "manos_detectadas_mediapipe": it["manos_detectadas_frames"],
        }
        for it in inspecciones
    ]

    prompt = f"""Eres el Comité Mundial de Dirección Creativa, Retención de Instagram y Producción Documental auditando '@lascorrelativasmurcianas' (historia inédita y Semana Santa de Murcia capital, con hemeroteca real 1850-2000).
PROHIBIDO ser complaciente o hacer peloteo. Si un formato es aburrido, estático o parece barato, dilo claro ("es pobre/aburrido/redundante") y explica exactamente cómo arreglarlo o sustituirlo.

DATOS TÉCNICOS REALES MEDIDOS SOBRE LOS MP4 RENDERIZADOS:
{json.dumps(resumen_tecnico, ensure_ascii=False, indent=2)}

MÉTRICAS REALES EN NUESTRO INSTAGRAM POR SUBFORMATO:
{json.dumps(metricas_ig, ensure_ascii=False, indent=2)}

CONTEXTO DE AUDIENCIA REAL (Auditoria_IG):
{aud_txt}

TENDENCIAS ACTUALES DE REELS DOCUMENTALES / ARCHIVO EN IG:
{tendencias or "(sin búsqueda externa)"}

ARQUITECTURA ACTUAL DEL CREADOR DE REELS:
- PERIODICO: solo zoompan plano de 1 JPG sobre fondo crema sin manos ni escenas ni subrayados.
- CRONICA_HUERTA: foto fija de escritorio con manos estáticas deformadas 2D (cv2.remap ~14px) + recuadro de texto en pantalla y 3 grabados. Si mov_zona_manos_flow < 0.8 o manos_detectadas=0, las manos NO se mueven o no existen.
- DOCUMENTAL_TV: Remotion, prólogo Torre Catedral -> 3 fotos + láminas con marco barroco -> prueba final.
- CINE_HUERTA: Remotion + fondo Casa Huerta + humo 2.5D en B&N + 3 fotos -> prueba final.
- CARRUSEL / MIXTO: animación de láminas cuadradas.

TAREA:
1. Evalúa CADA modo inspeccionado (nota 1-10), di si tiene manos congeladas, arranque lento en los primeros 3s, o si es redundante con otro modo.
2. Detecta qué modos son redundantes entre sí y qué oportunidades reales hay mirando nuestro perfil y lo que funciona en divulgación histórica de Instagram.
3. Propón entre 2 y 4 acciones concretas (`MEJORA_MODO` o `NUEVO_MODO`) con riesgo y especificación técnica real implementable en `modos_lab.py` (Python + OpenCV + Pillow + FFmpeg) o `remotion_tv`.

DEVUELVE SOLO JSON VÁLIDO:
{{
  "resumen_redundancias": "...",
  "diagnosticos_por_modo": [
    {{
      "modo": "PERIODICO",
      "nota_1_10": 4,
      "redundante_con": "ninguno | DOCUMENTAL_TV",
      "diagnostico_duro": "Crítica directa basada en fotogramas, flujo óptico y métricas..."
    }}
  ],
  "propuestas": [
    {{
      "tipo": "MEJORA_MODO" | "NUEVO_MODO",
      "titulo": "Máx 75 caracteres",
      "que_falla": "Qué falla hoy en el vídeo o qué hueco cubre",
      "causa_raiz": "Causa técnica o de ritmo en 0-3s",
      "que_hara": "Qué hará visualmente el modo mejorado/nuevo para enganchar y lucir nuestro archivo",
      "riesgo": "BAJO" | "MEDIO",
      "garantias": "Se desarrolla aislado en modos_lab.py / rama lab/* sin tocar modos actuales ni Story/Salzillo",
      "archivos": ["modos_lab.py"],
      "especificacion_tecnica": "Pasos concretos de composición visual, tiempos, zoom/lupa, subrayados, ritmo 0-3s y audio."
    }}
  ]
}}"""

    parts = [types.Part.from_bytes(data=it["tira_jpg"], mime_type="image/jpeg") for it in inspecciones if it.get("tira_jpg")] + [prompt]
    for mod in ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False):
        for k in gem_keys:
            try:
                client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=45_000))
                resp = client.models.generate_content(
                    model=mod, contents=parts,
                    config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.1),
                )
                d = _extraer_json_txt(resp.text)
                if d and d.get("diagnosticos_por_modo"):
                    return d
            except Exception:
                pass

    groq_k = os.environ.get("GROQ_API_KEY", "").split(",")[0].strip()
    if groq_k:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {groq_k}", "Content-Type": "application/json"},
                json={"model": "openai/gpt-oss-120b", "temperature": 0.1, "max_tokens": 3200, "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": prompt}]},
                timeout=30,
            )
            if r.status_code == 200:
                d = _extraer_json_txt(r.json()["choices"][0]["message"].get("content") or "")
                if d:
                    return d
        except Exception:
            pass
    return None


def main():
    print("==========================================================")
    print("  AUDITOR CREATIVO DE REELS Y FORMATOS (OPENCV + VISIÓN IA)")
    print("==========================================================")
    _asegurar_pestanas()
    ahora_es = datetime.now(TZ_ES)
    fecha_str = ahora_es.strftime("%d/%m/%Y %H:%M")

    muestras = recopilar_muestras_por_modo()
    if not muestras:
        print("⚠️ No hay vídeos en Cola_Reels con estado LISTO/PROGRAMADO_APP para auditar.")
        return

    inspecciones = []
    for m in muestras:
        print(f"-> Descargando e inspeccionando MP4 [{m['modo']}] ({m['id_reel']})...")
        b_mp4 = _descargar_drive(m["vid_id"])
        if not b_mp4:
            print(f"   ⚠️ No se pudo descargar {m['vid_id']} de Drive.")
            continue
        met = inspeccionar_mp4_real(b_mp4, m["modo"])
        if not met.get("ok"):
            continue
        tira_url = _subir_tira_drive(met["tira_jpg"], f"audit_frames_{m['modo'].lower()}_{int(time.time())}.jpg")
        inspecciones.append(dict(m, **met, tira_url=tira_url))
        print(f"   ✓ {m['modo']}: {met['duracion_s']}s | mov_global={met['mov_global']} | mov_manos={met['mov_manos']} | manos={met['manos_detectadas_frames']} | hook_3s={met['hook_3s_delta']}")

    if not inspecciones:
        print("⚠️ No se pudo inspeccionar ningún vídeo MP4.")
        return

    metricas_ig = recopilar_metricas_ig_por_formato()
    tendencias = buscar_tendencias_reels_historia()
    dictamen = consultar_comite_creativo(inspecciones, metricas_ig, tendencias)

    diag_map = {str(d.get("modo") or "").upper(): d for d in ((dictamen or {}).get("diagnosticos_por_modo") or [])}
    filas_crea = []
    for it in inspecciones:
        dg = diag_map.get(it["modo"], {})
        met_ig_str = json.dumps(metricas_ig.get(f"REEL_{it['modo']}", metricas_ig.get(it["modo"], {})), ensure_ascii=False)
        diag_txt = dg.get("diagnostico_duro") or (
            f"Mov. global={it['mov_global']}, mov. manos={it['mov_manos']}, manos={it['manos_detectadas_frames']}. "
            + ("⚠️ Manos estáticas o ausentes." if it["mov_manos"] < 0.7 else "Movimiento presente.")
        )
        filas_crea.append([
            fecha_str, it["modo"], it["id_reel"], dg.get("nota_1_10", "-"),
            it["mov_global"], it["mov_manos"], it["manos_detectadas_frames"],
            met_ig_str, dg.get("redundante_con", "-"), diag_txt[:900], it.get("tira_url", ""),
        ])

    if filas_crea:
        sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_CREATIVO}'!A:K",
            valueInputOption="RAW",
            body={"values": filas_crea},
        ).execute()

    propuestas = (dictamen or {}).get("propuestas") or []
    rows_prop = _leer_rango(f"'{TAB_PROPUESTAS}'!A2:L")
    activos_tit = {str(r[4]).strip().lower() for r in rows_prop if len(r) >= 12 and str(r[11]).strip().upper() in ("PROPUESTA", "CREANDO_PR", "PR_ABIERTO", "PROBANDO")}
    nuevas_props = []
    for idx, p in enumerate(propuestas):
        tit = str(p.get("titulo") or "").strip()[:95]
        if not tit or tit.lower() in activos_tit:
            continue
        activos_tit.add(tit.lower())
        pid = f"LAB_{int(time.time())}_{idx}"
        archs = ", ".join(str(x) for x in (p.get("archivos") or ["modos_lab.py"]))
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
            str(p.get("garantias") or "Aislado en modos_lab.py + rama lab/*")[:400],
            archs[:220],
            "PROPUESTA", "", "", "", "",
        ])
    if nuevas_props:
        sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_PROPUESTAS}'!A:P",
            valueInputOption="RAW",
            body={"values": nuevas_props},
        ).execute()

    print(f"-> Auditoría Creativa completada: {len(filas_crea)} modos auditados | {len(nuevas_props)} propuestas nuevas registradas.")


if __name__ == "__main__":
    main()
