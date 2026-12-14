import io
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from PIL import Image

import ia_comite
import publicador_legado
import reels_maker as rm
import renderizador_laminas as rl

try:
    import pymupdf
except Exception:
    pymupdf = None

if hasattr(sys.stdout, "reconfigure"):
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

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

if SA_KEY_RAW:
    SA_KEY_JSON = json.loads(SA_KEY_RAW)
    creds = service_account.Credentials.from_service_account_info(
        SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.readonly"]
    )
    sheets_svc = build("sheets", "v4", credentials=creds)
    drive_svc = build("drive", "v3", credentials=creds)
else:
    SA_KEY_JSON = {}
    creds = None
    sheets_svc = None
    drive_svc = None


def _limpiar(txt: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn").lower().strip()


def _leer_rango(rango: str) -> list[list]:
    if not sheets_svc:
        return []
    try:
        return sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=rango).execute().get("values", [])
    except Exception:
        return []


def asegurar_pestana_control():
    if not sheets_svc:
        return
    meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if TAB_CONTROL not in existentes:
        sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": TAB_CONTROL}}}]},
        ).execute()
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_CONTROL}'!A1:G1",
            valueInputOption="RAW",
            body={"values": [["Timestamp_ISO", "Fecha_ES", "Estado_Switch", "Dias_Inactividad", "Cola_Pendiente", "Ultimo_Post_ES", "Detalle_Accion"]]},
        ).execute()


def registrar_estado_control(ahora_es: datetime, estado: str, dias_inact: float, cola_pend: int, ultimo_es: str, detalle: str):
    if not sheets_svc:
        return
    sheets_svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID,
        range=f"'{TAB_CONTROL}'!A:G",
        valueInputOption="RAW",
        body={"values": [[
            ahora_es.isoformat(),
            ahora_es.strftime("%d/%m/%Y %H:%M"),
            estado,
            round(dias_inact, 1),
            cola_pend,
            ultimo_es,
            detalle[:400],
        ]]},
    ).execute()


def _notificar_issue_preaviso(dias_inact: float, ultimo_es: str):
    if not GITHUB_TOKEN:
        return
    try:
        h = {"Authorization": f"Bearer {GITHUB_TOKEN}", "Accept": "application/vnd.github+json"}
        r = requests.get(f"https://api.github.com/repos/{GITHUB_REPO}/issues", params={"state": "open", "per_page": 15}, headers=h, timeout=15)
        if r.status_code == 200 and any("[LEGADO]" in str(i.get("title", "")) for i in r.json()):
            return
        cuerpo = (
            f"### Aviso de activación del Modo Legado (Dead Man's Switch)\n\n"
            f"- **Cola pendiente:** `0` publicaciones programadas.\n"
            f"- **Inactividad detectada:** `{dias_inact:.1f}` días (última actividad: `{ultimo_es}`).\n"
            f"- **Periodo de gracia:** `{HORAS_GRACIA_PREAVISO}` horas.\n\n"
            f"Si no programas ninguna publicación antes de 72h (o no escribes `PAUSADO` en la columna `C` de la hoja `Control_Legado`), "
            f"`legado_bot.py` empezará a mantener vivo el perfil siguiendo el ritmo y formato dictados por `Auditoria_IG`."
        )
        requests.post(
            f"https://api.github.com/repos/{GITHUB_REPO}/issues",
            headers=h,
            json={"title": "[LEGADO] Pre-aviso: cola vacía e inactividad >= 14 días (72h gracia)", "body": cuerpo},
            timeout=15,
        )
    except Exception:
        pass


def _leer_mapa_auditoria() -> dict:
    rows = _leer_rango(f"'{TAB_AUD_IG}'!A1:D65")
    mapa = {}
    for r in rows:
        if len(r) >= 2 and str(r[0]).strip():
            mapa[str(r[0]).strip()] = str(r[1]).strip()
        if len(r) >= 4 and str(r[2]).strip():
            mapa[str(r[2]).strip()] = str(r[3]).strip()
    return mapa


def _parsear_iso_o_es(iso_str: str, fecha_str: str = "") -> datetime | None:
    s = (iso_str or "").strip()
    if s:
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            return dt.astimezone(TZ_ES) if dt.tzinfo else dt.replace(tzinfo=TZ_ES)
        except Exception:
            pass
    f = (fecha_str or "").strip()
    if f:
        for fmt in ("%d/%m/%Y %H:%M", "%d/%m/%Y"):
            try:
                return datetime.strptime(f[:16], fmt).replace(tzinfo=TZ_ES)
            except Exception:
                pass
    return None


def _clasificar_cofradia_idx(txt: str) -> int:
    t = _limpiar(re.sub(r"^(🎬 REEL|🧪 REEL TRIAL|🎭 MIXTO|📱 STORY|\[LEGADO\])\s*:\s*", "", txt or "", flags=re.I))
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
    ultima_dt = None
    ultima_cof_idx = -1

    for r in rows_p:
        est = str(r[8] if len(r) > 8 else "").strip().upper()
        raw_j = str(r[6] if len(r) > 6 else "")
        if '"STORY"' in raw_j.upper():
            continue
        dt_r = _parsear_iso_o_es(r[4] if len(r) > 4 else "", r[2] if len(r) > 2 else "")
        if est in ("PROGRAMADO", "REINTENTO_1", "REINTENTO_2", "EN_PROCESO"):
            cola_pend += 1
        if est in ("PUBLICADO", "PUBLICADO_DIRECTO", "PROGRAMADO") and dt_r is not None:
            if ultima_dt is None or dt_r > ultima_dt:
                ultima_dt = dt_r
                ultima_cof_idx = _clasificar_cofradia_idx(r[1] if len(r) > 1 else "")

    dias_inact = ((ahora_es - ultima_dt).total_seconds() / 86400.0) if ultima_dt else 999.0
    ultimo_str = ultima_dt.strftime("%d/%m/%Y %H:%M") if ultima_dt else "Sin publicaciones"

    rows_c = _leer_rango(f"'{TAB_CONTROL}'!A2:G")
    ult_row_c = rows_c[-1] if rows_c else []
    ult_estado = str(ult_row_c[2] if len(ult_row_c) > 2 else "").strip().upper()
    ult_ts = _parsear_iso_o_es(ult_row_c[0] if ult_row_c else "")

    if ult_estado in ("PAUSADO", "DESACTIVADO") and not FORZAR_LEGADO:
        return False, "Pausado manualmente en Control_Legado", ultima_dt, ultima_cof_idx

    if ult_estado == "LEGADO_ACTIVO":
        publicador_legado.publicar_vencidas_si_fallo_apps_script(sheets_svc, SHEET_ID, ahora_es, TZ_ES)

    if cola_pend > 0 and not FORZAR_LEGADO:
        if ult_estado != "STANDBY" and ult_estado != "LEGADO_ACTIVO":
            registrar_estado_control(ahora_es, "STANDBY", dias_inact, cola_pend, ultimo_str, "Cola con publicaciones humanas/pendientes.")
        return False, f"Cola activa ({cola_pend} pendientes)", ultima_dt, ultima_cof_idx

    if dias_inact < DIAS_INACTIVIDAD_MIN and not FORZAR_LEGADO:
        if ult_estado != "STANDBY":
            registrar_estado_control(ahora_es, "STANDBY", dias_inact, cola_pend, ultimo_str, f"Inactividad {dias_inact:.1f}d < {DIAS_INACTIVIDAD_MIN}d.")
        return False, f"Inactividad {dias_inact:.1f}d < {DIAS_INACTIVIDAD_MIN}d", ultima_dt, ultima_cof_idx

    if not FORZAR_LEGADO and ult_estado not in ("PRE_AVISO", "LEGADO_ACTIVO"):
        registrar_estado_control(ahora_es, "PRE_AVISO", dias_inact, 0, ultimo_str, f"Cola vacía e inactividad >= {DIAS_INACTIVIDAD_MIN}d. Esperando {HORAS_GRACIA_PREAVISO}h de gracia.")
        _notificar_issue_preaviso(dias_inact, ultimo_str)
        return False, f"PRE_AVISO iniciado ({HORAS_GRACIA_PREAVISO}h de gracia)", ultima_dt, ultima_cof_idx

    if not FORZAR_LEGADO and ult_estado == "PRE_AVISO":
        horas_gracia = ((ahora_es - ult_ts).total_seconds() / 3600.0) if ult_ts else 0.0
        if horas_gracia < HORAS_GRACIA_PREAVISO:
            return False, f"En periodo de gracia ({horas_gracia:.1f}h / {HORAS_GRACIA_PREAVISO}h)", ultima_dt, ultima_cof_idx

    return True, "LEGADO_ACTIVO", ultima_dt, ultima_cof_idx


def decidir_plan_segun_auditoria_ig(mapa_aud: dict, ahora_es: datetime, ultima_dt: datetime | None) -> tuple[bool, datetime, str, str]:
    map_dias = {"lunes": 0, "martes": 1, "miercoles": 2, "miércoles": 2, "jueves": 3, "viernes": 4, "sabado": 5, "sábado": 5, "domingo": 6}
    dias_str = mapa_aud.get("Mejores días reales (ES)", "Viernes, Domingo, Jueves")
    dias_prio = [map_dias[d.strip().lower()] for d in dias_str.split(",") if d.strip().lower() in map_dias]
    if not dias_prio:
        dias_prio = [4, 6, 3]

    mh = re.search(r"(\d{1,2}):(\d{2})", str(mapa_aud.get("Mejor hora real (ES)", "20:30")))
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
        return False, cand, "CARRUSEL", f"Esperando próximo día óptimo de Auditoria_IG ({cand.strftime('%A %d/%m')})"

    fmt_raw = " ".join([
        mapa_aud.get("Subformato Líder Real", ""),
        mapa_aud.get("Formato top No Seguidores", ""),
    ]).upper()
    modo_reel = ""
    if "CINE_HUERTA" in fmt_raw:
        modo_reel = "CINE_HUERTA"
    elif "DOCUMENTAL_TV" in fmt_raw:
        modo_reel = "DOCUMENTAL_TV"
    elif "CRONICA_HUERTA" in fmt_raw or "REEL_HUERTA" in fmt_raw:
        modo_reel = "CRONICA_HUERTA"
    elif "PERIODICO" in fmt_raw:
        modo_reel = "PERIODICO"
    elif "REEL" in fmt_raw:
        modo_reel = "CINE_HUERTA"

    tipo_pub = "REEL" if modo_reel else "CARRUSEL"
    return True, cand, tipo_pub, (modo_reel or "CARRUSEL")


def seleccionar_siguiente_ficha(ultima_cof_idx: int) -> dict | None:
    rows = _leer_rango(f"'{TAB_HEM}'!A1:M")
    if len(rows) <= 1:
        return None
    cands_por_cof = {i: [] for i in range(len(ORDEN_COFRADIAS))}
    for row_num, r in enumerate(rows[1:], start=2):
        archivo = str(r[0] if len(r) > 0 else "").strip()
        if not archivo:
            continue
        estado = _limpiar(r[7] if len(r) > 7 else "")
        if estado not in ("", "sin usar", "no usado", "disponible"):
            continue
        drive_url = str(r[9] if len(r) > 9 else "").strip()
        if not drive_url:
            continue
        nota_raw = str(r[6] if len(r) > 6 else "0").replace(",", ".")
        try:
            nota = float(nota_raw)
        except Exception:
            nota = 0.0
        if nota < 6.0:
            continue
        cof_txt = str(r[3] if len(r) > 3 else "")
        c_idx = _clasificar_cofradia_idx(cof_txt)
        jm = {}
        try:
            jm = json.loads(r[12] if len(r) > 12 else "{}")
        except Exception:
            pass
        cands_por_cof[c_idx].append({
            "fila": row_num,
            "archivo": archivo,
            "fecha": str(r[1] if len(r) > 1 else "").strip(),
            "periodico": str(r[2] if len(r) > 2 else "").strip(),
            "cofradia": cof_txt.strip() or ORDEN_COFRADIAS[c_idx][1],
            "resumen": str(r[4] if len(r) > 4 else "").strip(),
            "anecdota": str(r[5] if len(r) > 5 else "").strip(),
            "nota": nota,
            "drive_url": drive_url,
            "ubicacion": str(r[10] if len(r) > 10 else "").strip(),
            "texto_literal": str(r[11] if len(r) > 11 else "").strip(),
            "caja_recorte": jm.get("caja_recorte_norm"),
        })

    start_idx = (ultima_cof_idx + 1) % len(ORDEN_COFRADIAS) if ultima_cof_idx >= 0 else 0
    for step in range(len(ORDEN_COFRADIAS)):
        c_try = (start_idx + step) % len(ORDEN_COFRADIAS)
        lista = cands_por_cof[c_try]
        if lista:
            lista.sort(key=lambda x: (1 if x.get("texto_literal") else 0, 1 if x.get("caja_recorte") else 0, x["nota"]), reverse=True)
            return lista[0]
    return None


def _leer_memoria_humana_legado(cofradia: str) -> str:
    rows = _leer_rango("'Memoria_Editorial_Humana'!C2:K")
    c_n = _limpiar(cofradia)
    puntuadas = []
    for idx, r in enumerate(rows[-60:]):
        if len(r) < 9 or str(r[8]).strip().upper() != "ACTIVA":
            continue
        lec = str(r[7] or "").strip()
        if not lec:
            continue
        sc = idx * 0.01 + (10 if c_n and _limpiar(r[1]) and (c_n in _limpiar(r[1]) or _limpiar(r[1]) in c_n) else 0)
        puntuadas.append((sc, f"- [{r[0]}] {lec}"))
    puntuadas.sort(reverse=True)
    return "\n".join(x[1] for x in puntuadas[:6])


def _obtener_logo_y_escudo(cofradia: str) -> tuple[str, Image.Image | None, str, Image.Image | None]:
    logo_id, logo_img = "", None
    esc_id, esc_img = "", None
    rows_r = _leer_rango(f"'{TAB_REELS}'!C2:L")
    c_n = _limpiar(cofradia)
    for r in reversed(rows_r):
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

    if logo_img is None and drive_svc:
        try:
            res = drive_svc.files().list(q="name contains 'logo_corporativo_fijo' and trashed = false", pageSize=5, fields="files(id)", supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
            for f in res.get("files", []):
                im_l = rm._descargar_pil_seguro(f["id"])
                if im_l is not None:
                    logo_id, logo_img = f["id"], im_l
                    break
        except Exception:
            pass
    return logo_id, logo_img, esc_id, esc_img


def _preparar_recorte_y_original(ficha: dict) -> tuple[str, bytes, Image.Image | None]:
    orig_id = rm.extraer_drive_id(ficha["drive_url"])
    b_orig = rm.descargar_drive_por_id(orig_id)
    if not b_orig and drive_svc and orig_id:
        try:
            fh = io.BytesIO()
            req = drive_svc.files().get_media(fileId=orig_id, supportsAllDrives=True)
            dl = MediaIoBaseDownload(fh, req)
            done = False
            while not done:
                _, done = dl.next_chunk()
            b_orig = fh.getvalue()
        except Exception:
            pass
    if not b_orig:
        return orig_id, b"", None

    pag = 1
    m_p = re.search(r"P[aá]g\.?\s*(\d+)", ficha.get("ubicacion") or "", re.I)
    if m_p:
        pag = max(1, int(m_p.group(1)))

    if b_orig.startswith(b"%PDF-") and pymupdf is not None:
        doc = pymupdf.open(stream=b_orig, filetype="pdf")
        pix = doc[max(0, min(len(doc) - 1, pag - 1))].get_pixmap(dpi=190, alpha=False)
        img_full = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        doc.close()
    else:
        img_full = rm.bytes_a_imagen_pil(b_orig).convert("RGB")

    caja = ficha.get("caja_recorte")
    if isinstance(caja, list) and len(caja) == 4:
        esc = 1000.0 if max(float(v) for v in caja) <= 1.0 else 1.0
        ymin, xmin, ymax, xmax = [max(0, min(1000, int(round(float(v) * esc)))) for v in caja]
        ymin, xmin = max(0, ymin - 10), max(0, xmin - 10)
        ymax, xmax = min(1000, ymax + 10), min(1000, xmax + 10)
        if ymax > ymin + 20 and xmax > xmin + 20:
            w, h = img_full.size
            return orig_id, b_orig, img_full.crop((int(xmin * w / 1000), int(ymin * h / 1000), int(xmax * w / 1000), int(ymax * h / 1000)))
    return orig_id, b_orig, img_full


def _redactar_editorial_legado(ficha: dict, b_orig: bytes, recorte_img: Image.Image | None, mapa_aud: dict) -> tuple[list[dict], str, str, str]:
    mem_h = _leer_memoria_humana_legado(ficha["cofradia"])
    lit_ctx = rm.contexto_liturgico_doc(ficha["fecha"])
    fuente_txt = "\n".join(filter(None, [
        f"Archivo: {ficha['archivo']} | Periódico: {ficha['periodico']} | Fecha: {ficha['fecha']} | Cofradía: {ficha['cofradia']}",
        f"Resumen ficha: {ficha['resumen']}",
        f"Anécdota ficha: {ficha['anecdota']}",
        f"Transcripción literal: {ficha['texto_literal'][:6500]}" if ficha.get("texto_literal") else "",
    ]))

    prompt = f"""Eres la voz editorial de '@lascorrelativasmurcianas' en MODO LEGADO AUTÓNOMO (voz de nazareno veterano y cronista riguroso de Murcia capital).
Basándote EXCLUSIVAMENTE en los datos reales del documento adjunto y el texto literal (CERO invención):
{fuente_txt}

{lit_ctx}
{rm.LEXICO_MURCIANO_REGLA}
CRITERIO APRENDIDO DEL EDITOR HUMANO:
{mem_h or "(Sin notas previas)"}
SEO AUDIENCIA: Ganchos Top: {mapa_aud.get('Qué funciona en tus Top 5', '')[:220]} | Keywords: {mapa_aud.get('Palabras clave SEO recomendadas', '')[:180]}

REGLAS ESTRICTAS:
1. Genera 7 láminas (Láminas 1..6 en voz nazarena culta y fiel al documento de 70-90 palabras cada una; Lámina 7 ficha archivística de 35-55 palabras terminando literalmente con: "Colección de Documentos Históricos de 'Las Correlativas Murcianas'.").
2. Cero muletillas ('sin precisar horarios', 'sin invenciones', 'la crónica recuerda').
3. Redacta también caption IG (90-130 palabras, primera línea gancho <100 car., incluyendo al final: "{LLAMADA_ARCHIVO_TXT}"), máx 5 hashtags locales, y altText (100-125 car.).

DEVUELVE SOLO JSON VÁLIDO:
{{
  "laminas": [
    {{"numero": 1, "antetitulo": "...", "titulo": "...", "subtitulo": "...", "cuerpo": "..."}}
  ],
  "caption": "...",
  "hashtags": "#SemanaSantaMurcia #Murcia...",
  "alt_text": "..."
}}"""

    mime = "application/pdf" if b_orig.startswith(b"%PDF-") else "image/jpeg"
    bytes_in = b_orig
    if not bytes_in and recorte_img is not None:
        buf = io.BytesIO()
        recorte_img.convert("RGB").save(buf, format="JPEG", quality=88)
        bytes_in = buf.getvalue()
        mime = "image/jpeg"

    res = ia_comite.analizar_documento_multimotor(bytes_in, mime, prompt_custom=prompt) if bytes_in else None
    if not res or not isinstance(res.get("laminas"), list) or len(res["laminas"]) < 4:
        raise RuntimeError("Los motores IA no devolvieron un carrusel válido para el documento.")

    laminas_ok = []
    for idx, l in enumerate(res["laminas"][:8], start=1):
        cpo = rm.validar_lexico_nazareno_murciano(str(l.get("cuerpo") or "").strip())
        laminas_ok.append({
            "numero": idx,
            "antetitulo": str(l.get("antetitulo") or f"HEMEROTECA DE MURCIA | LÁMINA {idx}").strip(),
            "titulo": str(l.get("titulo") or ficha["cofradia"]).strip(),
            "subtitulo": str(l.get("subtitulo") or f"{ficha['periodico']} • {ficha['fecha']}").strip(),
            "cuerpo": cpo,
        })

    cap = rm.validar_lexico_nazareno_murciano(str(res.get("caption") or "").strip())
    if "ARCHIVO" not in cap.upper():
        cap = f"{cap}\n\n{LLAMADA_ARCHIVO_TXT}"
    tags_list = [t for t in str(res.get("hashtags") or "#SemanaSantaMurcia #Murcia").split() if t.startswith("#")][:5]
    cap_final = f"{cap}\n\n{' '.join(tags_list)}".strip()
    alt_txt = rm.validar_lexico_nazareno_murciano(str(res.get("alt_text") or "").strip())[:140]
    return laminas_ok, cap_final, alt_txt, fuente_txt


def _crear_carpeta_drive_legado(ficha: dict, caption: str) -> str:
    if not DRIVE_UPLOAD_URL:
        return DRIVE_FOLDER_ID or "HISTORIAS_IG"
    try:
        payload = {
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
            if d.get("folderId"):
                return str(d["folderId"])
    except Exception:
        pass
    return DRIVE_FOLDER_ID or "HISTORIAS_IG"


def main():
    t0 = time.time()
    ahora_es = datetime.now(TZ_ES)
    print("==========================================================")
    print("  MODO LEGADO / DEAD MAN'S SWITCH (@lascorrelativasmurcianas)")
    print("==========================================================")

    asegurar_pestana_control()
    activo, motivo, ultima_dt, ultima_cof_idx = evaluar_switch_legado(ahora_es)
    print(f"-> Estado Switch: {motivo}")
    if not activo:
        return

    mapa_aud = _leer_mapa_auditoria()
    debe_pub, fecha_slot, tipo_pub, modo_obj = decidir_plan_segun_auditoria_ig(mapa_aud, ahora_es, ultima_dt)
    print(f"-> Plan Auditoria_IG: publicar={debe_pub} | tipo={tipo_pub}/{modo_obj} | slot={fecha_slot.strftime('%d/%m/%Y %H:%M')}")
    if not debe_pub:
        registrar_estado_control(ahora_es, "LEGADO_ACTIVO", 14.0, 0, ultima_dt.strftime("%d/%m/%Y %H:%M") if ultima_dt else "-", f"En espera de cadencia/día óptimo: {modo_obj}")
        return

    ficha = seleccionar_siguiente_ficha(ultima_cof_idx)
    if not ficha:
        registrar_estado_control(ahora_es, "LEGADO_ACTIVO", 14.0, 0, "-", "Sin fichas SIN USAR con Drive en Hemeroteca.")
        print("⚠️ Sin fichas elegibles en Hemeroteca.")
        return

    print(f"-> Ficha elegida (Fila {ficha['fila']}): {ficha['cofradia']} | {ficha['archivo']}")
    orig_id, b_orig, recorte_img = _preparar_recorte_y_original(ficha)
    logo_id, logo_img, esc_id, esc_img = _obtener_logo_y_escudo(ficha["cofradia"])
    laminas_ok, cap_final, alt_txt, _ = _redactar_editorial_legado(ficha, b_orig, recorte_img, mapa_aud)

    pngs = rl.renderizar_carrusel_png(laminas_ok, recorte_img=recorte_img, logo_img=logo_img, escudo_img=esc_img)
    folder_id = _crear_carpeta_drive_legado(ficha, cap_final)

    file_ids = []
    for nom, b_png in pngs:
        up = rm.subir_archivo_generico_a_drive(b_png, folder_id, nom, "image/png")
        if up.get("id"):
            file_ids.append(str(up["id"]))
    if len(file_ids) < 2:
        raise RuntimeError("No se pudieron subir las láminas PNG a Drive.")

    rm.subir_archivo_generico_a_drive(json.dumps(laminas_ok, ensure_ascii=False, indent=2).encode("utf-8"), folder_id, "laminas_texto.json", "application/json")
    if alt_txt:
        rm.subir_archivo_generico_a_drive(alt_txt.encode("utf-8"), folder_id, "alt_text_seo.txt", "text/plain")

    val_g = json.dumps(file_ids)
    cof_prog = f"[LEGADO] {ficha['cofradia']}"
    id_pub = f"LEG_PROG_{int(time.time())}"

    if tipo_pub == "REEL":
        try:
            id_reel = f"LEG_REEL_{int(time.time())}"
            sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_REELS}'!A:R",
                valueInputOption="RAW",
                body={"values": [[
                    id_reel, modo_obj, ficha["cofradia"], ficha["periodico"], ficha["fecha"],
                    folder_id, cap_final, json.dumps(laminas_ok, ensure_ascii=False),
                    json.dumps(file_ids), orig_id, logo_id, esc_id,
                    "PENDIENTE", "", "", ahora_es.strftime("%Y-%m-%d %H:%M"),
                    json.dumps({"filaHemeroteca": ficha["fila"], "archivo": ficha["archivo"]}), "",
                ]]},
            ).execute()
            rows_r = _leer_rango(f"'{TAB_REELS}'!A1:R")
            fila_r = next((idx for idx, r in enumerate(rows_r[1:], start=2) if r and r[0] == id_reel), None)
            if fila_r:
                rm.procesar_trabajo(fila_r, rows_r[fila_r - 1])
                rows_r2 = _leer_rango(f"'{TAB_REELS}'!A{fila_r}:O{fila_r}")
                vid_id = str(rows_r2[0][13] if rows_r2 and len(rows_r2[0]) > 13 else "").strip()
                if vid_id:
                    val_g = json.dumps({"tipo": "REEL", "videoFileId": vid_id, "esTrial": False})
                    cof_prog = f"🎬 REEL: [LEGADO] {ficha['cofradia']}"
                    id_pub = f"LEG_REEL_PROG_{int(time.time())}"
                    rm.actualizar_fila_reel(fila_r, "PROGRAMADO_APP", vid_id)
        except Exception as e_reel:
            print(f"   [Fallback a CARRUSEL tras aviso Reel] {e_reel}")

    sheets_svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID,
        range=f"'{TAB_PROG}'!A:N",
        valueInputOption="RAW",
        body={"values": [[
            id_pub, cof_prog,
            fecha_slot.strftime("%d/%m/%Y"), fecha_slot.strftime("%H:%M:%S"),
            fecha_slot.isoformat(), folder_id, val_g, cap_final,
            "PROGRAMADO", "", "", "", "MODO_LEGADO_VERIFICAR", "",
        ]]},
    ).execute()

    sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID,
        range=f"'{TAB_HEM}'!H{ficha['fila']}",
        valueInputOption="RAW",
        body={"values": [["UTILIZADO"]]},
    ).execute()

    registrar_estado_control(
        ahora_es, "LEGADO_ACTIVO", 14.0, 1,
        fecha_slot.strftime("%d/%m/%Y %H:%M"),
        f"Programado {id_pub} ({cof_prog}) | {ficha['archivo']}",
    )
    print(f"-> ✓ Publicación Legado programada: {id_pub} para {fecha_slot.strftime('%d/%m/%Y %H:%M')} ({int(time.time() - t0)}s)")


if __name__ == "__main__":
    main()
