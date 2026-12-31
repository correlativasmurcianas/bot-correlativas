from __future__ import annotations

import io
import json
import os
import random
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload
from PIL import Image

import ia_comite
import modos_lab
import publicador_legado
import reels_maker as rm
import renderizador_laminas as rl

pymupdf: Any = None
try:
    import pymupdf as _pymupdf

    pymupdf = _pymupdf
except Exception as e:
    print(f"   [legado_bot L33] {type(e).__name__}: {str(e)[:60]}")

if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID
GITHUB_TOKEN = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GITHUB_PAT") or "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "correlativasmurcianas/bot-correlativas").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
FORZAR_LEGADO = os.environ.get("FORZAR_LEGADO", "false").strip().lower() == "true"

DIAS_INACTIVIDAD_MIN = 14
HORAS_GRACIA_PREAVISO = 72
LLAMADA_ARCHIVO_TXT = "📂 ¿Quieres ver el documento histórico original completo? Comenta la palabra ARCHIVO y te lo enviamos por mensaje privado."

TAB_CONTROL = "Control_Legado"
TAB_PROG = "Programadas_IG"
TAB_HEM = "Hemeroteca"
TAB_AUD_IG = "Auditoria_IG"
TAB_REELS = "Cola_Reels"
TAB_FEEDBACK_AUTO = "Feedback_IG_Auto"

ORDEN_COFRADIAS = [
    ("amparo", "Cristo del Amparo (San Nicolás)"),
    ("fe", "Cofradía de la Fe (Capuchinos)"),
    ("caridad", "Cristo de la Caridad"),
    ("esperanza", "Cristo de la Esperanza (San Pedro)"),
    ("perdon", "Cofradía del Perdón (San Antolín)"),
    ("salud", "Cristo de la Salud"),
    ("rescate", "Cristo del Rescate (San Juan)"),
    ("sangre", "Archicofradía de la Sangre (Coloraos)"),
    ("refugio", "Cristo del Refugio (El Silencio)"),
    ("jesus", "Cofradía de Jesús (Salzillos)"),
    ("misericordia", "Cofradía de la Misericordia (San Esteban)"),
    ("servitas", "Servitas (Angustias)"),
    ("sepulcro", "Santo Sepulcro (Santo Entierro)"),
    ("yacente", "Cristo Yacente (San Juan de Dios)"),
    ("resucitado", "Jesucristo Resucitado"),
    ("otros", "OTRAS (Cabildo, Pregones, crónicas generales)"),
]

MODOS_REEL_BASE = (
    "EXPEDIENTE_CENSURADO",
    "DUELO_TITULARES",
    "CRONOLOGIA_ACELERADA",
    "COMPARATIVA_LEGAJOS",
    "PRENSA_MACRO_DOC",
    "HEMEROTECA_LUPA_VIVA",
    "VOX_NEWSPAPER_POP_OUT",
    "CINE_HUERTA",
    "DOCUMENTAL_TV",
    "CRONICA_HUERTA",
    "PERIODICO",
)

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

sheets_svc: Any = None
drive_svc: Any = None
if SA_KEY_RAW:
    SA_KEY_JSON = json.loads(SA_KEY_RAW)
    creds = service_account.Credentials.from_service_account_info(
        SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.readonly"]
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


def _limpiar(txt: object) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn").lower().strip()


def _leer_rango(rango: str) -> list[list[Any]]:
    if sheets_svc is None:
        return []
    try:
        resp = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=rango))
        vals = resp.get("values", []) if isinstance(resp, dict) else []
        return vals if isinstance(vals, list) else []
    except Exception:
        return []


def asegurar_pestana_control() -> None:
    if sheets_svc is None:
        return
    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    sheets_raw = meta.get("sheets", []) if isinstance(meta, dict) else []
    existentes = {
        str(s["properties"]["title"])
        for s in sheets_raw
        if isinstance(s, dict) and isinstance(s.get("properties"), dict) and s["properties"].get("title")
    }
    if TAB_CONTROL not in existentes:
        _sheets_exec(sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": TAB_CONTROL}}}]},
        ))
        _sheets_exec(sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{TAB_CONTROL}'!A1:G1", valueInputOption="RAW",
            body={"values": [["Timestamp_ISO", "Fecha_ES", "Estado_Switch", "Dias_Inactividad", "Cola_Pendiente", "Ultimo_Post_ES", "Detalle_Accion"]]},
        ))


def registrar_estado_control(ahora_es: datetime, estado: str, dias_inact: float, cola_pend: int, ultimo_es: str, detalle: str) -> None:
    if sheets_svc is None:
        return
    _sheets_exec(sheets_svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID, range=f"'{TAB_CONTROL}'!A:G", valueInputOption="RAW",
        body={"values": [[ahora_es.isoformat(), ahora_es.strftime("%d/%m/%Y %H:%M"), estado, round(dias_inact, 1), cola_pend, ultimo_es, detalle[:400]]]},
    ))


def _notificar_issue_preaviso(dias_inact: float, ultimo_es: str) -> None:
    if not GITHUB_TOKEN:
        return
    try:
        h = {"Authorization": f"Bearer {GITHUB_TOKEN}", "Accept": "application/vnd.github+json"}
        r = requests.get(f"https://api.github.com/repos/{GITHUB_REPO}/issues", params={"state": "open", "per_page": 15}, headers=h, timeout=15)
        if r.status_code == 200:
            issues = r.json()
            if isinstance(issues, list) and any(isinstance(i, dict) and "[LEGADO]" in str(i.get("title", "")) for i in issues):
                return
        cuerpo = (
            f"### Aviso de activación del Modo Legado (Dead Man's Switch)\n\n"
            f"- **Cola pendiente:** `0` publicaciones programadas.\n"
            f"- **Inactividad detectada:** `{dias_inact:.1f}` días (última actividad: `{ultimo_es}`).\n"
            f"- **Periodo de gracia:** `{HORAS_GRACIA_PREAVISO}` horas.\n\n"
            f"Si no programas ninguna publicación antes de 72h (o no escribes `PAUSADO` en la columna `C` de `Control_Legado`), "
            f"`legado_bot.py` mantendrá vivo el perfil siguiendo `Auditoria_IG`."
        )
        requests.post(f"https://api.github.com/repos/{GITHUB_REPO}/issues", headers=h, json={"title": "[LEGADO] Pre-aviso: cola vacía e inactividad >= 14 días (72h gracia)", "body": cuerpo}, timeout=15)
    except Exception as e:
        print(f"   [legado_bot L188] {type(e).__name__}: {str(e)[:60]}")


def _leer_mapa_auditoria() -> dict[str, str]:
    mapa: dict[str, str] = {}
    for r in _leer_rango(f"'{TAB_AUD_IG}'!A1:D65"):
        if not isinstance(r, list):
            continue
        if len(r) >= 2 and str(r[0]).strip():
            mapa[str(r[0]).strip()] = str(r[1]).strip()
        if len(r) >= 4 and str(r[2]).strip():
            mapa[str(r[2]).strip()] = str(r[3]).strip()
    return mapa


def _leer_feedback_auto_map() -> dict[str, str]:
    rows = _leer_rango(f"'{TAB_FEEDBACK_AUTO}'!A1:L2")
    if len(rows) < 2 or not isinstance(rows[0], list) or not isinstance(rows[1], list):
        return {}
    return {str(k): str(rows[1][i]) if i < len(rows[1]) else "" for i, k in enumerate(rows[0])}


def _parsear_iso_o_es(iso_str: object, fecha_str: object = "") -> datetime | None:
    s = str(iso_str or "").strip()
    if s:
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            return dt.astimezone(TZ_ES) if dt.tzinfo else dt.replace(tzinfo=TZ_ES)
        except Exception as e:
            print(f"   [legado_bot L217] {type(e).__name__}: {str(e)[:60]}")
    f = str(fecha_str or "").strip()
    if f:
        for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%Y"):
            try:
                return datetime.strptime(f[:16], fmt).replace(tzinfo=TZ_ES)
            except Exception as e:
                print(f"   [legado_bot L224] {type(e).__name__}: {str(e)[:60]}")
    return None


def _clasificar_cofradia_idx(txt: object) -> int:
    t = _limpiar(re.sub(r"^(🎬 REEL|🧪 REEL TRIAL|🎭 MIXTO|📱 STORY|\[LEGADO\])\s*:\s*", "", str(txt or ""), flags=re.I))
    if not t:
        return 15
    if "amparo" in t or "nicolas" in t: return 0
    if "capuchino" in t or "cofradia de la fe" in t or re.search(r"\bfe\b", t): return 1
    if "caridad" in t: return 2
    if "esperanza" in t or "san pedro" in t: return 3
    if "perdon" in t or "antolin" in t: return 4
    if "salud" in t: return 5
    if "yacente" in t or "soledad" in t or "san juan de dios" in t: return 13
    if "rescate" in t or "san juan" in t: return 6
    if "sangre" in t or "colorao" in t: return 7
    if "refugio" in t or "silencio" in t: return 8
    if "jesus" in t or "salzillo" in t or "nazareno" in t: return 9
    if "misericordia" in t or "san esteban" in t: return 10
    if "servitas" in t or "angustias" in t: return 11
    if "sepulcro" in t or "entierro" in t: return 12
    if "resucitado" in t or "resurreccion" in t: return 14
    return 15


def evaluar_switch_legado(ahora_es: datetime) -> tuple[bool, str, datetime | None, int]:
    rows_p = _leer_rango(f"'{TAB_PROG}'!A2:N")
    cola_pend = 0
    ultima_dt: datetime | None = None
    ultima_cof_idx = -1
    for r in rows_p:
        if not isinstance(r, list):
            continue
        est = str(r[8] if len(r) > 8 else "").strip().upper()
        if '"STORY"' in str(r[6] if len(r) > 6 else "").upper():
            continue
        dt_r = _parsear_iso_o_es(r[4] if len(r) > 4 else "", r[2] if len(r) > 2 else "")
        if est in ("PROGRAMADO", "REINTENTO_1", "REINTENTO_2", "EN_PROCESO"):
            cola_pend += 1
        if est in ("PUBLICADO", "PUBLICADO_DIRECTO", "PROGRAMADO") and dt_r is not None:
            if ultima_dt is None or dt_r > ultima_dt:
                ultima_dt, ultima_cof_idx = dt_r, _clasificar_cofradia_idx(r[1] if len(r) > 1 else "")

    dias_inact = ((ahora_es - ultima_dt).total_seconds() / 86400.0) if ultima_dt else 999.0
    ultimo_str = ultima_dt.strftime("%d/%m/%Y %H:%M") if ultima_dt else "Sin publicaciones"
    rows_c = _leer_rango(f"'{TAB_CONTROL}'!A2:G")
    ult_row_c = rows_c[-1] if rows_c and isinstance(rows_c[-1], list) else []
    ult_estado = str(ult_row_c[2] if len(ult_row_c) > 2 else "").strip().upper()
    ult_ts = _parsear_iso_o_es(ult_row_c[0] if ult_row_c else "")

    if ult_estado in ("PAUSADO", "DESACTIVADO") and not FORZAR_LEGADO:
        return False, "Pausado manualmente en Control_Legado", ultima_dt, ultima_cof_idx

    if ult_estado == "LEGADO_ACTIVO" and sheets_svc is not None:
        publicador_legado.publicar_vencidas_si_fallo_apps_script(sheets_svc, SHEET_ID, ahora_es, TZ_ES, drive_svc=drive_svc)
        publicador_legado.espejo_fb_reels_pendientes(sheets_svc, drive_svc, SHEET_ID, ahora_es)

    if cola_pend > 0 and not FORZAR_LEGADO:
        if ult_estado not in ("STANDBY", "LEGADO_ACTIVO"):
            registrar_estado_control(ahora_es, "STANDBY", dias_inact, cola_pend, ultimo_str, "Cola con publicaciones pendientes.")
        return False, f"Cola activa ({cola_pend} pendientes)", ultima_dt, ultima_cof_idx
    if dias_inact < DIAS_INACTIVIDAD_MIN and not FORZAR_LEGADO:
        if ult_estado != "STANDBY":
            registrar_estado_control(ahora_es, "STANDBY", dias_inact, cola_pend, ultimo_str, f"Inactividad {dias_inact:.1f}d < {DIAS_INACTIVIDAD_MIN}d.")
        return False, f"Inactividad {dias_inact:.1f}d < {DIAS_INACTIVIDAD_MIN}d", ultima_dt, ultima_cof_idx
    if not FORZAR_LEGADO and ult_estado not in ("PRE_AVISO", "LEGADO_ACTIVO"):
        registrar_estado_control(ahora_es, "PRE_AVISO", dias_inact, 0, ultimo_str, f"Cola vacía e inactividad >= {DIAS_INACTIVIDAD_MIN}d. Esperando {HORAS_GRACIA_PREAVISO}h.")
        _notificar_issue_preaviso(dias_inact, ultimo_str)
        return False, f"PRE_AVISO iniciado ({HORAS_GRACIA_PREAVISO}h)", ultima_dt, ultima_cof_idx
    if not FORZAR_LEGADO and ult_estado == "PRE_AVISO":
        horas_gracia = ((ahora_es - ult_ts).total_seconds() / 3600.0) if ult_ts else 0.0
        if horas_gracia < HORAS_GRACIA_PREAVISO:
            return False, f"En periodo de gracia ({horas_gracia:.1f}h / {HORAS_GRACIA_PREAVISO}h)", ultima_dt, ultima_cof_idx
    return True, "LEGADO_ACTIVO", ultima_dt, ultima_cof_idx


def _modos_reel_dinamicos() -> list[str]:
    dinamicos = [str(m.get("id") or "").upper() for m in modos_lab.listar_modos_lab() if isinstance(m, dict) and m.get("id")]
    combinados: list[str] = []
    for m in dinamicos + list(MODOS_REEL_BASE):
        if m and m not in combinados:
            combinados.append(m)
    return combinados


def decidir_plan_segun_auditoria_ig(
    mapa_aud: dict[str, str], fb_auto: dict[str, str], ahora_es: datetime, ultima_dt: datetime | None
) -> tuple[bool, datetime, str, str]:
    map_dias = {"lunes": 0, "martes": 1, "miercoles": 2, "miércoles": 2, "jueves": 3, "viernes": 4, "sabado": 5, "sábado": 5, "domingo": 6}
    dias_str = fb_auto.get("Mejores_Dias") or mapa_aud.get("Mejores días reales (ES)", "Viernes, Domingo, Jueves")
    dias_prio = [map_dias[d.strip().lower()] for d in dias_str.split(",") if d.strip().lower() in map_dias] or [4, 6, 3]
    mh = re.search(r"(\d{1,2}):(\d{2})", str(fb_auto.get("Mejor_Hora_ES") or mapa_aud.get("Mejor hora real (ES)", "20:30")))
    hh, mm = (int(mh.group(1)), int(mh.group(2))) if mh else (20, 30)

    parrilla = str(mapa_aud.get("Parrilla semanal óptima") or "").lower()
    posts_sem = 2
    m_num = re.search(r"\b([1-3])\s*(?:post|publicacion|publicaciones|veces|reel)", parrilla)
    if m_num:
        posts_sem = int(m_num.group(1))
    min_gap_dias = max(2, min(7, 7 // max(1, posts_sem)))
    if ultima_dt and not FORZAR_LEGADO:
        dias_desde_ult = (ahora_es.date() - ultima_dt.date()).days
        if dias_desde_ult < min_gap_dias:
            return False, ahora_es, "CARRUSEL", f"Cadencia Auditoria_IG ({posts_sem}/sem -> esperar {min_gap_dias}d; van {dias_desde_ult}d)"

    cand = ahora_es.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if cand <= ahora_es + timedelta(minutes=20):
        cand += timedelta(days=1)
    for _ in range(14):
        if cand.weekday() in dias_prio:
            break
        cand += timedelta(days=1)
    if not FORZAR_LEGADO and (cand.date() - ahora_es.date()).days > 1:
        return False, cand, "CARRUSEL", f"Esperando próximo día óptimo ({cand.strftime('%A %d/%m')})"

    modos_disp = _modos_reel_dinamicos()
    fmt_raw = " ".join([
        fb_auto.get("Subformato_Lider", ""),
        mapa_aud.get("Subformato Líder (Mediana)", ""),
        mapa_aud.get("Subformato Líder Norm.", ""),
        mapa_aud.get("Subformato Líder Real", ""),
        mapa_aud.get("Formato top No Seguidores", ""),
    ]).upper()
    modo_reel = next((m for m in modos_disp if m in fmt_raw), "")

    modos_lab_ids = [str(m.get("id") or "").upper() for m in modos_lab.listar_modos_lab() if isinstance(m, dict) and m.get("id")]
    if modos_lab_ids and random.random() < 0.20:
        candidatos_exp = [m for m in modos_lab_ids if m != modo_reel] or modos_lab_ids
        modo_reel = random.choice(candidatos_exp)
        print(f"   🧪 [Bandit 20% Exploración] Probando modo Lab: {modo_reel}")
    elif not modo_reel and "REEL" in fmt_raw:
        modo_reel = modos_lab_ids[0] if modos_lab_ids else "PRENSA_MACRO_DOC"

    tipo_pub = "REEL" if modo_reel else "CARRUSEL"
    return True, cand, tipo_pub, (modo_reel or "CARRUSEL")


def seleccionar_siguiente_ficha(ultima_cof_idx: int) -> dict[str, Any] | None:
    rows = _leer_rango(f"'{TAB_HEM}'!A1:M")
    if len(rows) <= 1:
        return None
    cands_por_cof: dict[int, list[dict[str, Any]]] = {i: [] for i in range(len(ORDEN_COFRADIAS))}
    for row_num, r in enumerate(rows[1:], start=2):
        if not isinstance(r, list):
            continue
        archivo = str(r[0] if len(r) > 0 else "").strip()
        if not archivo or _limpiar(r[7] if len(r) > 7 else "") not in ("", "sin usar", "no usado", "disponible"):
            continue
        drive_url = str(r[9] if len(r) > 9 else "").strip()
        if not drive_url:
            continue
        try:
            nota = float(str(r[6] if len(r) > 6 else "0").replace(",", "."))
        except Exception:
            nota = 0.0
        if nota < 6.0:
            continue
        cof_txt = str(r[3] if len(r) > 3 else "")
        c_idx = _clasificar_cofradia_idx(cof_txt)
        jm: dict[str, Any] = {}
        try:
            parsed_jm = json.loads(str(r[12] if len(r) > 12 else "{}"))
            if isinstance(parsed_jm, dict):
                jm = parsed_jm
        except Exception as e:
            print(f"   [legado_bot L390] {type(e).__name__}: {str(e)[:60]}")
        cands_por_cof[c_idx].append({
            "fila": row_num, "archivo": archivo, "fecha": str(r[1] if len(r) > 1 else "").strip(),
            "periodico": str(r[2] if len(r) > 2 else "").strip(), "cofradia": cof_txt.strip() or ORDEN_COFRADIAS[c_idx][1],
            "resumen": str(r[4] if len(r) > 4 else "").strip(), "anecdota": str(r[5] if len(r) > 5 else "").strip(),
            "nota": nota, "drive_url": drive_url, "ubicacion": str(r[10] if len(r) > 10 else "").strip(),
            "texto_literal": str(r[11] if len(r) > 11 else "").strip(), "caja_recorte": jm.get("caja_recorte_norm"),
        })

    start_idx = (ultima_cof_idx + 1) % len(ORDEN_COFRADIAS) if ultima_cof_idx >= 0 else 0
    for step in range(len(ORDEN_COFRADIAS)):
        lista = cands_por_cof[(start_idx + step) % len(ORDEN_COFRADIAS)]
        if lista:
            lista.sort(key=lambda x: (1 if x.get("texto_literal") else 0, 1 if x.get("caja_recorte") else 0, float(x["nota"])), reverse=True)
            return lista[0]
    return None


def _leer_memoria_humana_legado(cofradia: str) -> str:
    rows = _leer_rango("'Memoria_Editorial_Humana'!C2:K")
    c_n = _limpiar(cofradia)
    puntuadas: list[tuple[float, str]] = []
    for idx, r in enumerate(rows[-60:]):
        if not isinstance(r, list) or len(r) < 9 or str(r[8]).strip().upper() != "ACTIVA":
            continue
        lec = str(r[7] or "").strip()
        if not lec:
            continue
        sc = idx * 0.01 + (10 if c_n and _limpiar(r[1]) and (c_n in _limpiar(r[1]) or _limpiar(r[1]) in c_n) else 0)
        puntuadas.append((sc, f"- [{r[0]}] {lec}"))
    puntuadas.sort(reverse=True)
    return "\n".join(x[1] for x in puntuadas[:6])


def _obtener_logo_y_escudo(cofradia: str) -> tuple[str, Image.Image | None, str, Image.Image | None]:
    logo_id, logo_img, esc_id, esc_img = "", None, "", None
    rows_r = _leer_rango(f"'{TAB_REELS}'!C2:L")
    c_n = _limpiar(cofradia)
    for r in reversed(rows_r):
        if not isinstance(r, list):
            continue
        if not logo_id and len(r) > 8 and str(r[8]).strip():
            lid = rm.extraer_drive_id(r[8])
            im_l = rm._descargar_pil_seguro(lid)
            if im_l is not None:
                logo_id, logo_img = lid, im_l
        if not esc_id and len(r) > 9 and str(r[9]).strip() and c_n and c_n in _limpiar(r[0]):
            eid = rm.extraer_drive_id(r[9])
            im_e = rm._descargar_pil_seguro(eid)
            if im_e is not None:
                esc_id, esc_img = eid, im_e
        if logo_img is not None and esc_img is not None:
            break
    if logo_img is None and drive_svc is not None:
        try:
            res = drive_svc.files().list(
                q="name contains 'logo_corporativo_fijo' and trashed = false",
                pageSize=5, fields="files(id)", supportsAllDrives=True, includeItemsFromAllDrives=True,
            ).execute()
            files = res.get("files", []) if isinstance(res, dict) else []
            for f in files if isinstance(files, list) else []:
                if isinstance(f, dict) and f.get("id"):
                    im_l = rm._descargar_pil_seguro(str(f["id"]))
                    if im_l is not None:
                        logo_id, logo_img = str(f["id"]), im_l
                        break
        except Exception as e:
            print(f"   [legado_bot L457] {type(e).__name__}: {str(e)[:60]}")
    return logo_id, logo_img, esc_id, esc_img


def _preparar_recorte_y_original(ficha: dict[str, Any]) -> tuple[str, bytes, Image.Image | None]:
    orig_id = rm.extraer_drive_id(ficha.get("drive_url"))
    b_orig = rm.descargar_drive_por_id(orig_id)
    if not b_orig and drive_svc is not None and orig_id:
        try:
            fh = io.BytesIO()
            dl = MediaIoBaseDownload(fh, drive_svc.files().get_media(fileId=orig_id, supportsAllDrives=True))
            done = False
            while not done:
                _, done = dl.next_chunk()
            b_orig = fh.getvalue()
        except Exception as e:
            print(f"   [legado_bot L473] {type(e).__name__}: {str(e)[:60]}")
    if not b_orig:
        return orig_id, b"", None

    pag = 1
    m_p = re.search(r"P[aá]g\.?\s*(\d+)", str(ficha.get("ubicacion") or ""), re.I)
    if m_p:
        pag = max(1, int(m_p.group(1)))

    if b_orig.startswith(b"%PDF-") and pymupdf is not None:
        doc = pymupdf.open(stream=b_orig, filetype="pdf")
        try:
            pix = doc[max(0, min(len(doc) - 1, pag - 1))].get_pixmap(dpi=190, alpha=False)
            img_full = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        finally:
            doc.close()
    else:
        img_full = rm.bytes_a_imagen_pil(b_orig).convert("RGB")

    caja = ficha.get("caja_recorte")
    if isinstance(caja, list) and len(caja) == 4:
        try:
            esc = 1000.0 if max(float(v) for v in caja) <= 1.0 else 1.0
            ymin, xmin, ymax, xmax = [max(0, min(1000, int(round(float(v) * esc)))) for v in caja]
            ymin, xmin = max(0, ymin - 10), max(0, xmin - 10)
            ymax, xmax = min(1000, ymax + 10), min(1000, xmax + 10)
            if ymax > ymin + 20 and xmax > xmin + 20:
                w, h = img_full.size
                return orig_id, b_orig, img_full.crop((int(xmin * w / 1000), int(ymin * h / 1000), int(xmax * w / 1000), int(ymax * h / 1000)))
        except (ValueError, TypeError):
            pass
    return orig_id, b_orig, img_full


def _redactar_editorial_legado(
    ficha: dict[str, Any], b_orig: bytes, recorte_img: Image.Image | None, mapa_aud: dict[str, str], fb_auto: dict[str, str]
) -> tuple[list[dict[str, Any]], str, str, str]:
    mem_h = _leer_memoria_humana_legado(str(ficha["cofradia"]))
    lit_ctx = rm.contexto_liturgico_doc(str(ficha["fecha"]))
    fuente_txt = "\n".join(filter(None, [
        f"Archivo: {ficha['archivo']} | Periódico: {ficha['periodico']} | Fecha: {ficha['fecha']} | Cofradía: {ficha['cofradia']}",
        f"Resumen ficha: {ficha['resumen']}",
        f"Anécdota ficha: {ficha['anecdota']}",
        f"Transcripción literal: {str(ficha['texto_literal'])[:6500]}" if ficha.get("texto_literal") else "",
    ]))

    ganchos_top = fb_auto.get("Ganchos_Ganadores_JSON") or mapa_aud.get("Qué funciona en tus Top 5", "")
    preg_aud = fb_auto.get("Preguntas_Audiencia") or mapa_aud.get("Preguntas / Temas de la Audiencia", "")
    kw_seo = fb_auto.get("Keywords_SEO") or mapa_aud.get("Palabras clave SEO recomendadas", "")

    prompt = f"""Eres la voz editorial de '@lascorrelativasmurcianas' en MODO LEGADO AUTÓNOMO (nazareno veterano y cronista riguroso de Murcia capital).
Basándote EXCLUSIVAMENTE en los datos reales del documento adjunto y el texto literal (CERO invención):
{fuente_txt}
{lit_ctx}
{rm.LEXICO_MURCIANO_REGLA}
CRITERIO EDITOR HUMANO: {mem_h or "(Sin notas previas)"}
SEO & AUDIENCIA: Ganchos Top: {ganchos_top[:240]} | Keywords: {kw_seo[:180]} | Intereses/Preguntas audiencia: {preg_aud[:180]} | Evitar: {fb_auto.get('Que_Evitar', '')[:160]}

REGLAS:
1. 7 láminas (1..6 de 70-90 pal.; Lámina 7 ficha 35-55 pal. acabando literalmente con: "Colección de Documentos Históricos de 'Las Correlativas Murcianas'.").
2. Cero muletillas ('sin precisar horarios', 'sin invenciones', 'la crónica recuerda').
3. Caption IG (90-130 pal., línea 1 gancho <100 car. + "{LLAMADA_ARCHIVO_TXT}"), máx 5 hashtags locales, altText (100-125 car.).
SOLO JSON: {{"laminas":[{{"numero":1,"antetitulo":"...","titulo":"...","subtitulo":"...","cuerpo":"..."}}],"caption":"...","hashtags":"#SemanaSantaMurcia #Murcia","alt_text":"..."}}"""

    mime = "application/pdf" if b_orig.startswith(b"%PDF-") else "image/jpeg"
    bytes_in = b_orig
    if not bytes_in and recorte_img is not None:
        buf = io.BytesIO()
        recorte_img.convert("RGB").save(buf, format="JPEG", quality=88)
        bytes_in, mime = buf.getvalue(), "image/jpeg"

    res = ia_comite.analizar_documento_multimotor(
        bytes_in, mime, prompt_custom=prompt, max_seg=180, max_tokens=2800,
        tarea="estrategia", nivel_razonamiento="MEDIUM",
        claves_requeridas=("laminas", "caption"),
    ) if bytes_in else None
    raw_lams = res.get("laminas") if isinstance(res, dict) else None
    if not isinstance(res, dict) or not isinstance(raw_lams, list) or len(raw_lams) < 4:
        raise RuntimeError("Los motores IA no devolvieron un carrusel válido.")

    laminas_ok: list[dict[str, Any]] = []
    for idx, l in enumerate(raw_lams[:8], start=1):
        if not isinstance(l, dict):
            continue
        laminas_ok.append({
            "numero": idx,
            "antetitulo": str(l.get("antetitulo") or f"HEMEROTECA DE MURCIA | LÁMINA {idx}").strip(),
            "titulo": str(l.get("titulo") or ficha["cofradia"]).strip(),
            "subtitulo": str(l.get("subtitulo") or f"{ficha['periodico']} • {ficha['fecha']}").strip(),
            "cuerpo": rm.validar_lexico_nazareno_murciano(str(l.get("cuerpo") or "").strip()),
        })
    if len(laminas_ok) < 4:
        raise RuntimeError("Láminas insuficientes en la respuesta IA.")

    cap = rm.validar_lexico_nazareno_murciano(str(res.get("caption") or "").strip())
    if "ARCHIVO" not in cap.upper():
        cap = f"{cap}\n\n{LLAMADA_ARCHIVO_TXT}"
    tags_list = [t for t in str(res.get("hashtags") or "#SemanaSantaMurcia #Murcia").split() if t.startswith("#")][:5]
    return laminas_ok, f"{cap}\n\n{' '.join(tags_list)}".strip(), rm.validar_lexico_nazareno_murciano(str(res.get("alt_text") or "").strip())[:140], fuente_txt


def _crear_carpeta_drive_legado(ficha: dict[str, Any], caption: str) -> str:
    if not DRIVE_UPLOAD_URL:
        return DRIVE_FOLDER_ID or "HISTORIAS_IG"
    try:
        payload: dict[str, Any] = {
            "accion": "iniciar_carpeta_publicacion",
            "ficha": {"archivo": ficha["archivo"], "fecha": ficha["fecha"], "periodico": ficha["periodico"], "cofradia": ficha["cofradia"]},
            "categoriaCofradiaNombre": ficha["cofradia"],
            "textoCaptionCompleto": caption,
            "colaboradores": "",
            **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {}),
        }
        r = requests.post(DRIVE_UPLOAD_URL, json=payload, allow_redirects=True, timeout=30)
        if r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            if isinstance(d, dict) and d.get("folderId"):
                return str(d["folderId"])
    except Exception as e:
        print(f"   [legado_bot L592] {type(e).__name__}: {str(e)[:60]}")
    return DRIVE_FOLDER_ID or "HISTORIAS_IG"


def main() -> None:
    t0 = time.time()
    ahora_es = datetime.now(TZ_ES)
    print("==========================================================")
    print("  MODO LEGADO v2 (TY + AUTODESCUBRIMIENTO + BANDIT 80/20)")
    print("==========================================================")
    asegurar_pestana_control()
    activo, motivo, ultima_dt, ultima_cof_idx = evaluar_switch_legado(ahora_es)
    print(f"-> Estado Switch: {motivo}")
    if not activo:
        return
    if sheets_svc is None:
        raise RuntimeError("Falta configuración de Google Sheets para ejecutar legado_bot.")

    mapa_aud = _leer_mapa_auditoria()
    fb_auto = _leer_feedback_auto_map()
    debe_pub, fecha_slot, tipo_pub, modo_obj = decidir_plan_segun_auditoria_ig(mapa_aud, fb_auto, ahora_es, ultima_dt)
    print(f"-> Plan Auditoria_IG: publicar={debe_pub} | tipo={tipo_pub}/{modo_obj} | slot={fecha_slot.strftime('%d/%m/%Y %H:%M')}")
    if not debe_pub:
        registrar_estado_control(ahora_es, "LEGADO_ACTIVO", 14.0, 0, ultima_dt.strftime("%d/%m/%Y %H:%M") if ultima_dt else "-", f"En espera: {modo_obj}")
        return

    ficha = seleccionar_siguiente_ficha(ultima_cof_idx)
    if not ficha:
        registrar_estado_control(ahora_es, "LEGADO_ACTIVO", 14.0, 0, "-", "Sin fichas SIN USAR en Hemeroteca.")
        return

    orig_id, b_orig, recorte_img = _preparar_recorte_y_original(ficha)
    logo_id, logo_img, esc_id, esc_img = _obtener_logo_y_escudo(str(ficha["cofradia"]))
    laminas_ok, cap_final, alt_txt, _ = _redactar_editorial_legado(ficha, b_orig, recorte_img, mapa_aud, fb_auto)

    pngs = rl.renderizar_carrusel_png(laminas_ok, recorte_img=recorte_img, logo_img=logo_img, escudo_img=esc_img)
    folder_id = _crear_carpeta_drive_legado(ficha, cap_final)
    file_ids: list[str] = []
    for nom, b_png in pngs:
        up = rm.subir_archivo_generico_a_drive(b_png, folder_id, nom, "image/png")
        if isinstance(up, dict) and up.get("id"):
            file_ids.append(str(up["id"]))
    if len(file_ids) < 2:
        raise RuntimeError("No se pudieron subir las láminas PNG a Drive.")

    rm.subir_archivo_generico_a_drive(json.dumps(laminas_ok, ensure_ascii=False, indent=2).encode("utf-8"), folder_id, "laminas_texto.json", "application/json")
    if alt_txt:
        rm.subir_archivo_generico_a_drive(alt_txt.encode("utf-8"), folder_id, "alt_text_seo.txt", "text/plain")

    val_g, cof_prog, id_pub = json.dumps(file_ids), f"[LEGADO] {ficha['cofradia']}", f"LEG_PROG_{int(time.time())}"
    if tipo_pub == "REEL":
        try:
            id_reel = f"LEG_REEL_{int(time.time())}"
            _sheets_exec(sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID, range=f"'{TAB_REELS}'!A:R", valueInputOption="RAW",
                body={"values": [[id_reel, modo_obj, ficha["cofradia"], ficha["periodico"], ficha["fecha"], folder_id, cap_final, json.dumps(laminas_ok, ensure_ascii=False), json.dumps(file_ids), orig_id, logo_id, esc_id, "PENDIENTE", "", "", ahora_es.strftime("%Y-%m-%d %H:%M"), json.dumps({"filaHemeroteca": ficha["fila"], "archivo": ficha["archivo"]}), ""]]},
            ))
            rows_r = _leer_rango(f"'{TAB_REELS}'!A1:R")
            fila_r = next((idx for idx, r in enumerate(rows_r[1:], start=2) if isinstance(r, list) and r and r[0] == id_reel), None)
            if fila_r is not None and 1 <= fila_r <= len(rows_r):
                rm.procesar_trabajo(fila_r, rows_r[fila_r - 1])
                rows_r2 = _leer_rango(f"'{TAB_REELS}'!A{fila_r}:O{fila_r}")
                vid_id = str(rows_r2[0][13] if rows_r2 and isinstance(rows_r2[0], list) and len(rows_r2[0]) > 13 else "").strip()
                if vid_id:
                    val_g = json.dumps({"tipo": "REEL", "videoFileId": vid_id, "esTrial": False})
                    cof_prog, id_pub = f"🎬 REEL: [LEGADO] {ficha['cofradia']}", f"LEG_REEL_PROG_{int(time.time())}"
                    rm.actualizar_fila_reel(fila_r, "PROGRAMADO_APP", vid_id)
        except Exception as e_reel:
            print(f"   [Fallback a CARRUSEL tras aviso Reel] {e_reel}")

    _sheets_exec(sheets_svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID, range=f"'{TAB_PROG}'!A:N", valueInputOption="RAW",
        body={"values": [[id_pub, cof_prog, fecha_slot.strftime("%d/%m/%Y"), fecha_slot.strftime("%H:%M:%S"), fecha_slot.isoformat(), folder_id, val_g, cap_final, "PROGRAMADO", "", "", "", "MODO_LEGADO_VERIFICAR", ""]]},
    ))
    _sheets_exec(sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID, range=f"'{TAB_HEM}'!H{ficha['fila']}", valueInputOption="RAW", body={"values": [["UTILIZADO"]]},
    ))
    registrar_estado_control(
        ahora_es, "LEGADO_ACTIVO", 14.0, 1, fecha_slot.strftime("%d/%m/%Y %H:%M"),
        f"Programado {id_pub} ({cof_prog}) | {ficha['archivo']}",
    )
    print(f"-> ✓ Publicación Legado programada: {id_pub} ({int(time.time() - t0)}s)")


if __name__ == "__main__":
    main()