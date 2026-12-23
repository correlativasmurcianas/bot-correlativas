import gc
import hashlib
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

import libro_agentes as la
import libro_maquetador_pdf as lmp_pdf

try:
    import libro_maquetador_typst as lmp
except Exception:
    lmp = lmp_pdf

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
LIBRO_DRIVE_FOLDER_ID = os.environ.get("LIBRO_DRIVE_FOLDER_ID", "").strip() or "LIBRO_MURCIA"
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
FOTOTECA_FOLDER_ID = os.environ.get("FOTOTECA_FOLDER_ID", "").strip() or la.FOTOTECA_FOLDER_ID_DEFAULT

MODO_LIBRO = os.environ.get("MODO_LIBRO", "goteo").strip().lower()
COFRADIA_OBJETIVO = os.environ.get("COFRADIA_LIBRO", "").strip()
MAX_DOCS_TURNO = max(1, min(25, int(os.environ.get("MAX_DOCS_LIBRO", "3") or 3)))
MAX_SEGUNDOS_TURNO = max(120, int(os.environ.get("MAX_SEGUNDOS_TURNO", "660") or 660))
SOLO_BN = os.environ.get("SOLO_BN", "bn_imprenta").strip().lower() in ("1", "true", "si", "sí", "bn_imprenta", "bn")
MAX_REINTENTOS = 3

TAB_HEM = "Hemeroteca"
TAB_COLA = "Libro_Cola"
TAB_PAGINAS = "Libro_Paginas"
TAB_FOTOS = "Libro_Fotos"
TAB_PROGRESO = "Libro_Progreso"
TAB_MEMORIA = "Memoria_Editorial_Humana"

OUT_ARTIFACTS_DIR = os.path.join(os.getcwd(), "out_libro")

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))


def _sheets_exec(req):
    for intento in range(4):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 3:
                time.sleep(10 * (intento + 1))
                continue
            raise


def _sanear_celda(v):
    if v is None:
        return ""
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return v if isinstance(v, (int, float, bool)) else str(v)


def _sanear_fila(fila: list) -> list:
    return [_sanear_celda(x) for x in fila]


def _col_letra(n_cols: int) -> str:
    res = ""
    n = n_cols
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def asegurar_pestanas_libro(sheets_svc) -> dict:
    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    sheet_ids = {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta.get("sheets", [])}
    esquemas = {
        TAB_COLA: ["ID_Entrada", "Fila_Hemeroteca", "Archivo", "Fecha_ISO", "Anio", "Cofradia_Key", "Cofradia_Nombre", "Periodico", "Drive_Url", "Estado_Cola", "Reintentos", "Ultimo_Error"],
        TAB_PAGINAS: ["ID_Entrada", "Cofradia_Key", "Cofradia_Nombre", "Orden_Capitulo", "Fecha_ISO", "Fecha_Doc", "Anio", "Titulo_Pagina", "Texto_Libro", "Citas_Literales_JSON", "Datos_Clave_JSON", "Recorte_Drive_Id", "Recorte_Url", "Periodico", "Archivo", "Ubicacion_Plana", "Original_Drive_Url", "Dictamen_Juez", "Notas_Juez", "Estado_Editorial", "Actualizado_ES", "Fuentes_Paralelas_JSON"],
        TAB_FOTOS: ["ID_Foto", "Drive_File_Id", "Nombre_Archivo", "Drive_Url", "Cofradia_Key", "Paso_o_Imagen", "Anio_o_Decada", "Fuente_Atribucion", "Estado_Validacion", "ID_Entrada_Vinculada", "Notas", "MD5", "Sugerencia_Entrada"],
        TAB_PROGRESO: ["Cofradia_Key", "Cofradia_Nombre", "Total_Paginas", "Aprobadas", "Borradores", "Revisar_Pertenencia", "PDF_Capitulo_Url", "PDF_Capitulo_Drive_Id", "Ultima_Compilacion_ES", "Ultimo_Hash", "HTML_Web_Url"],
    }
    for nombre, cols in esquemas.items():
        if nombre not in sheet_ids:
            resp = _sheets_exec(sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": nombre}}}]}))
            sheet_ids[nombre] = resp["replies"][0]["addSheet"]["properties"]["sheetId"]
            _sheets_exec(sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1", valueInputOption="RAW", body={"values": [cols]},
            ))
        else:
            cab_act = _leer_rango(sheets_svc, f"'{nombre}'!A1:{_col_letra(len(cols))}1")
            fila_cab = cab_act[0] if cab_act else []
            if len(fila_cab) < len(cols):
                nuevas_hdr = fila_cab + cols[len(fila_cab):]
                _sheets_exec(sheets_svc.spreadsheets().values().update(
                    spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1", valueInputOption="RAW", body={"values": [nuevas_hdr]},
                ))
    return sheet_ids


def _leer_rango(sheets_svc, rango: str) -> list[list]:
    try:
        return _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=rango)).get("values", [])
    except Exception:
        return []


def _mapear_columnas_hem(cabecera: list) -> dict:
    norm = [la.limpiar_texto(c) for c in cabecera]

    def idx(nombre: str, fallback: int) -> int:
        return norm.index(nombre) if nombre in norm else fallback

    return {
        "archivo": idx("archivo", 0),
        "fecha": idx("fecha", 1),
        "periodico": idx("periodico", 2),
        "cofradia": idx("cofradia", 3),
        "resumen": idx("resumen", 4),
        "anecdota": idx("anecdota", 5),
        "valoracion": idx("valoracion", 6),
        "estado": idx("estado", 7),
        "drive_url": 9,
        "ubicacion": 10,
        "literal": 11,
        "meta_json": 12,
    }


def _cel(row: list, idx: int) -> str:
    return str(row[idx]).strip() if 0 <= idx < len(row) and row[idx] is not None else ""


def _cargar_memoria_humana(sheets_svc) -> list[dict]:
    rows = _leer_rango(sheets_svc, f"'{TAB_MEMORIA}'!A2:K")
    out = []
    for r in rows[-100:]:
        if len(r) < 11:
            continue
        if _cel(r, 10).upper() == "ACTIVA" and _cel(r, 9):
            out.append({
                "tipo": _cel(r, 2).upper(),
                "cof_norm": la.limpiar_texto(_cel(r, 3)),
                "per_norm": la.limpiar_texto(_cel(r, 4)),
                "leccion": _cel(r, 9),
            })
    return out


def _rescatar_cola_huerfanas(sheets_svc) -> int:
    rows_c = _leer_rango(sheets_svc, f"'{TAB_COLA}'!A2:L")
    if not rows_c:
        return 0
    rows_p = _leer_rango(sheets_svc, f"'{TAB_PAGINAS}'!A2:A")
    ids_en_paginas = {str(r[0]).strip() for r in rows_p if r and str(r[0]).strip()}

    updates = []
    rescat_proc = 0
    rescat_sin_pag = 0
    for i, r in enumerate(rows_c, start=2):
        eid = _cel(r, 0)
        est = _cel(r, 9).upper()
        if est == "EN_PROCESO":
            updates.append({"range": f"'{TAB_COLA}'!J{i}", "values": [["PENDIENTE"]]})
            rescat_proc += 1
        elif est in ("HECHO", "REVISAR_PERTENENCIA") and eid and eid not in ids_en_paginas:
            if not any(pid.startswith(eid + "_") for pid in ids_en_paginas):
                updates.append({"range": f"'{TAB_COLA}'!J{i}", "values": [["PENDIENTE"]]})
                rescat_sin_pag += 1

    if updates:
        for k in range(0, len(updates), 100):
            _sheets_exec(sheets_svc.spreadsheets().values().batchUpdate(
                spreadsheetId=SHEET_ID, body={"valueInputOption": "RAW", "data": updates[k:k + 100]},
            ))
        print(f"   ♻️ Cola saneada: {rescat_proc} EN_PROCESO y {rescat_sin_pag} HECHO sin página -> PENDIENTE.")
    return len(updates)


def sincronizar_hemeroteca_a_cola(sheets_svc, incluir_errores: bool = False) -> tuple[int, list[dict]]:
    rows_hem = _leer_rango(sheets_svc, f"'{TAB_HEM}'!A1:M")
    if len(rows_hem) <= 1:
        return 0, []
    col = _mapear_columnas_hem(rows_hem[0])

    rows_cola = _leer_rango(sheets_svc, f"'{TAB_COLA}'!A2:L")
    rows_pags = _leer_rango(sheets_svc, f"'{TAB_PAGINAS}'!A2:A")
    ya_en_cola = {str(r[0]).strip(): idx + 2 for idx, r in enumerate(rows_cola) if r and r[0]}
    ya_en_pags = {str(r[0]).strip() for r in rows_pags if r and r[0]}

    nuevas_cola = []
    updates = []
    for fila_h, r in enumerate(rows_hem[1:], start=2):
        arch = _cel(r, col["archivo"])
        if not arch:
            continue
        est_h = la.limpiar_texto(_cel(r, col["estado"]))
        if "descartad" in est_h:
            continue

        fecha_s = _cel(r, col["fecha"])
        periodico = _cel(r, col["periodico"]) or "Archivo histórico"
        cof_raw = _cel(r, col["cofradia"])
        resumen = _cel(r, col["resumen"])
        anecdota = _cel(r, col["anecdota"])
        drive_url = _cel(r, col["drive_url"])
        literal = _cel(r, col["literal"])
        if (len(resumen) + len(anecdota) + len(literal)) < 60 and not drive_url:
            continue

        cof_key, cof_nom = la.clasificar_cofradia(cof_raw)
        arch_base = re.sub(r"^\d+-", "", la.limpiar_texto(arch))
        id_ent = "LIB_" + hashlib.md5(f"{arch_base}|{cof_key}".encode("utf-8")).hexdigest()[:12]
        f_iso, anio = la.parsear_fecha_iso(fecha_s, fallback_archivo=arch)

        if id_ent in ya_en_cola:
            fila_c = ya_en_cola[id_ent]
            idx_c = fila_c - 2
            if 0 <= idx_c < len(rows_cola):
                prev_fh = _cel(rows_cola[idx_c], 1)
                prev_iso = _cel(rows_cola[idx_c], 3)
                if prev_fh != str(fila_h):
                    updates.append({"range": f"'{TAB_COLA}'!B{fila_c}", "values": [[fila_h]]})
                mejora_fecha = (
                    f_iso != "9999-12-31"
                    and f_iso != prev_iso
                    and (prev_iso in ("", "9999-12-31") or (prev_iso.endswith("-01-01") and not f_iso.endswith("-01-01")))
                )
                if mejora_fecha:
                    updates.append({"range": f"'{TAB_COLA}'!D{fila_c}:E{fila_c}", "values": [[f_iso, anio]]})
            continue

        est_ini = "HECHO" if id_ent in ya_en_pags else "PENDIENTE"
        nuevas_cola.append(_sanear_fila([id_ent, fila_h, arch, f_iso, anio, cof_key, cof_nom, periodico, drive_url, est_ini, 0, ""]))
        ya_en_cola[id_ent] = len(rows_cola) + len(nuevas_cola) + 1

    if updates:
        for i in range(0, len(updates), 100):
            _sheets_exec(sheets_svc.spreadsheets().values().batchUpdate(
                spreadsheetId=SHEET_ID, body={"valueInputOption": "RAW", "data": updates[i:i + 100]},
            ))
    if nuevas_cola:
        for i in range(0, len(nuevas_cola), 250):
            _sheets_exec(sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID, range=f"'{TAB_COLA}'!A:L", valueInputOption="RAW", body={"values": nuevas_cola[i:i + 250]},
            ))
        print(f"   ✓ Sincronizadas {len(nuevas_cola)} nueva(s) ficha(s) de Hemeroteca -> {TAB_COLA}.")

    rows_cola_act = _leer_rango(sheets_svc, f"'{TAB_COLA}'!A2:L")
    pendientes = []
    for idx, rc in enumerate(rows_cola_act, start=2):
        if len(rc) < 10:
            continue
        est_c = _cel(rc, 9).upper()
        reint = int(_cel(rc, 10)) if _cel(rc, 10).isdigit() else 0
        elegible = (est_c == "PENDIENTE") or (incluir_errores and est_c == "ERROR" and reint < MAX_REINTENTOS)
        if elegible:
            pendientes.append({
                "fila_cola": idx,
                "id_entrada": _cel(rc, 0),
                "fila_hem": int(_cel(rc, 1)) if _cel(rc, 1).isdigit() else 0,
                "archivo": _cel(rc, 2),
                "fecha_iso": _cel(rc, 3) or "9999-12-31",
                "anio": int(_cel(rc, 4)) if _cel(rc, 4).isdigit() else 0,
                "cofradia_key": _cel(rc, 5),
                "cofradia_nombre": _cel(rc, 6),
                "periodico": _cel(rc, 7),
                "drive_url": _cel(rc, 8),
                "reintentos": reint,
            })
    pendientes.sort(key=la.clave_orden_cronologico)
    return len(nuevas_cola), pendientes


def _cargar_filas_paginas_ordenadas(sheets_svc) -> tuple[list[dict], bool]:
    rows = _leer_rango(sheets_svc, f"'{TAB_PAGINAS}'!A2:V")
    pags = []
    necesita_guardar = False
    for r in rows:
        if not r or not str(r[0]).strip():
            continue
        try:
            citas = json.loads(_cel(r, 9) or "[]")
        except Exception:
            citas = []
        try:
            dk = json.loads(_cel(r, 10) or "{}")
        except Exception:
            dk = {}
        try:
            fpar = json.loads(_cel(r, 21) or "[]")
        except Exception:
            fpar = []

        arch = _cel(r, 14)
        f_doc = _cel(r, 5)
        f_iso = _cel(r, 4)
        anio = int(_cel(r, 6)) if _cel(r, 6).isdigit() else 0

        if not re.match(r"^\d{4}-\d{2}-\d{2}$", f_iso) or f_iso.endswith("-01-01") or f_iso == "9999-12-31":
            f_fix, a_fix = la.parsear_fecha_iso(f_doc, fallback_archivo=arch)
            if f_fix != "9999-12-31" and f_fix != f_iso:
                f_iso, anio = f_fix, a_fix
                necesita_guardar = True

        if anio == 0 and re.match(r"^(1\d{3}|20\d{2})-\d{2}-\d{2}$", f_iso):