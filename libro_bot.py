import hashlib
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

import libro_agentes as la
import libro_maquetador_pdf as lmp

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID
LIBRO_DRIVE_FOLDER_ID = os.environ.get("LIBRO_DRIVE_FOLDER_ID", "").strip() or DRIVE_FOLDER_ID
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
FOTOTECA_FOLDER_ID = os.environ.get("FOTOTECA_FOLDER_ID", "").strip() or la.FOTOTECA_FOLDER_ID_DEFAULT

MODO_LIBRO = os.environ.get("MODO_LIBRO", "goteo").strip().lower()
COFRADIA_OBJETIVO = os.environ.get("COFRADIA_LIBRO", "").strip()
MAX_DOCS_TURNO = max(1, min(10, int(os.environ.get("MAX_DOCS_LIBRO", "3") or 3)))
MAX_SEGUNDOS_TURNO = max(120, int(os.environ.get("MAX_SEGUNDOS_TURNO", "540") or 540))

TAB_HEM = "Hemeroteca"
TAB_COLA = "Libro_Cola"
TAB_PAGINAS = "Libro_Paginas"
TAB_FOTOS = "Libro_Fotos"
TAB_PROGRESO = "Libro_Progreso"

ORDEN_COF_MAP = {k: idx for idx, (k, _) in enumerate(la.ORDEN_COFRADIAS)}

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))


def _sheets_exec(req):
    for intento in range(3):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 2:
                time.sleep(15 * (intento + 1))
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


def asegurar_pestanas_libro(sheets_svc) -> dict:
    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    sheet_ids = {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta.get("sheets", [])}
    esquemas = {
        TAB_COLA: ["ID_Entrada", "Fila_Hemeroteca", "Archivo", "Fecha_ISO", "Anio", "Cofradia_Key", "Cofradia_Nombre", "Periodico", "Drive_Url", "Estado_Cola"],
        TAB_PAGINAS: ["ID_Entrada", "Cofradia_Key", "Cofradia_Nombre", "Orden_Capitulo", "Fecha_ISO", "Fecha_Doc", "Anio", "Titulo_Pagina", "Texto_Libro", "Citas_Literales_JSON", "Datos_Clave_JSON", "Recorte_Drive_Id", "Recorte_Url", "Periodico", "Archivo", "Ubicacion_Plana", "Original_Drive_Url", "Dictamen_Juez", "Notas_Juez", "Estado_Editorial", "Actualizado_ES"],
        TAB_FOTOS: ["ID_Foto", "Drive_File_Id", "Nombre_Archivo", "Drive_Url", "Cofradia_Key", "Paso_o_Imagen", "Anio_o_Decada", "Fuente_Atribucion", "Estado_Validacion", "ID_Entrada_Vinculada", "Notas"],
        TAB_PROGRESO: ["Cofradia_Key", "Cofradia_Nombre", "Total_Paginas", "Aprobadas", "Borradores", "Revisar_Pertenencia", "PDF_Capitulo_Url", "PDF_Capitulo_Drive_Id", "Ultima_Compilacion_ES", "Ultimo_Hash"],
    }
    for nombre, cols in esquemas.items():
        if nombre not in sheet_ids:
            resp = _sheets_exec(sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": nombre}}}]}))
            sheet_ids[nombre] = resp["replies"][0]["addSheet"]["properties"]["sheetId"]
            _sheets_exec(sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1", valueInputOption="RAW", body={"values": [cols]},
            ))
    return sheet_ids


def _leer_rango(sheets_svc, rango: str) -> list[list]:
    try:
        return _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=rango)).get("values", [])
    except Exception:
        return []


def sincronizar_hemeroteca_a_cola(sheets_svc) -> tuple[int, list[dict]]:
    rows_hem = _leer_rango(sheets_svc, f"'{TAB_HEM}'!A1:M")
    if len(rows_hem) <= 1:
        return 0, []

    rows_cola = _leer_rango(sheets_svc, f"'{TAB_COLA}'!A2:J")
    rows_pags = _leer_rango(sheets_svc, f"'{TAB_PAGINAS}'!A2:A")
    ya_en_cola = {str(r[0]).strip(): idx + 2 for idx, r in enumerate(rows_cola) if r and r[0]}
    ya_en_pags = {str(r[0]).strip() for r in rows_pags if r and r[0]}

    nuevas_cola = []
    updates_fila_hem = []
    for fila_h, r in enumerate(rows_hem[1:], start=2):
        arch = str(r[0] if len(r) > 0 else "").strip()
        if not arch:
            continue
        est_h = la.limpiar_texto(r[7] if len(r) > 7 else "")
        if "descartad" in est_h:
            continue

        fecha_s = str(r[1] if len(r) > 1 else "").strip()
        periodico = str(r[2] if len(r) > 2 else "").strip() or "Archivo histórico"
        cof_raw = str(r[3] if len(r) > 3 else "").strip()
        resumen = str(r[4] if len(r) > 4 else "").strip()
        anecdota = str(r[5] if len(r) > 5 else "").strip()
        drive_url = str(r[9] if len(r) > 9 else "").strip()
        literal = str(r[11] if len(r) > 11 else "").strip()
        if (len(resumen) + len(anecdota) + len(literal)) < 60 and not drive_url:
            continue

        cof_key, cof_nom = la.clasificar_cofradia(cof_raw)
        arch_base = re.sub(r"^\d+-", "", la.limpiar_texto(arch))
        id_ent = "LIB_" + hashlib.md5(f"{arch_base}|{cof_key}".encode("utf-8")).hexdigest()[:12]
        f_iso, anio = la.parsear_fecha_iso(fecha_s)

        if id_ent in ya_en_cola:
            fila_c = ya_en_cola[id_ent]
            idx_c = fila_c - 2
            if 0 <= idx_c < len(rows_cola):
                prev_fh = str(rows_cola[idx_c][1] if len(rows_cola[idx_c]) > 1 else "")
                if prev_fh != str(fila_h):
                    updates_fila_hem.append({"range": f"'{TAB_COLA}'!B{fila_c}", "values": [[fila_h]]})
            continue

        est_ini = "HECHO" if id_ent in ya_en_pags else "PENDIENTE"
        nuevas_cola.append(_sanear_fila([id_ent, fila_h, arch, f_iso, anio, cof_key, cof_nom, periodico, drive_url, est_ini]))
        ya_en_cola[id_ent] = len(rows_cola) + len(nuevas_cola) + 1

    if updates_fila_hem:
        for i in range(0, len(updates_fila_hem), 100):
            _sheets_exec(sheets_svc.spreadsheets().values().batchUpdate(
                spreadsheetId=SHEET_ID, body={"valueInputOption": "RAW", "data": updates_fila_hem[i:i + 100]},
            ))
    if nuevas_cola:
        for i in range(0, len(nuevas_cola), 250):
            _sheets_exec(sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID, range=f"'{TAB_COLA}'!A:J", valueInputOption="RAW", body={"values": nuevas_cola[i:i + 250]},
            ))
        print(f"   ✓ Sincronizadas {len(nuevas_cola)} nueva(s) ficha(s) de Hemeroteca -> {TAB_COLA}.")

    rows_cola_act = _leer_rango(sheets_svc, f"'{TAB_COLA}'!A2:J")
    pendientes = []
    for idx, rc in enumerate(rows_cola_act, start=2):
        if len(rc) < 10:
            continue
        if str(rc[9]).strip().upper() == "PENDIENTE":
            pendientes.append({
                "fila_cola": idx,
                "id_entrada": str(rc[0]).strip(),
                "fila_hem": int(rc[1]) if str(rc[1]).isdigit() else 0,
                "archivo": str(rc[2]).strip(),
                "fecha_iso": str(rc[3]).strip(),
                "anio": int(rc[4]) if str(rc[4]).isdigit() else 0,
                "cofradia_key": str(rc[5]).strip(),
                "cofradia_nombre": str(rc[6]).strip(),
                "periodico": str(rc[7]).strip(),
                "drive_url": str(rc[8]).strip(),
            })
    pendientes.sort(key=lambda x: (ORDEN_COF_MAP.get(x["cofradia_key"], 99), x["fecha_iso"]))
    return len(nuevas_cola), pendientes


def _cargar_filas_paginas_ordenadas(sheets_svc) -> list[dict]:
    rows = _leer_rango(sheets_svc, f"'{TAB_PAGINAS}'!A2:U")
    pags = []
    for r in rows:
        if not r or not str(r[0]).strip():
            continue
        citas, dk = [], {}
        try:
            citas = json.loads(r[9] if len(r) > 9 else "[]")
        except Exception:
            citas = []
        try:
            dk = json.loads(r[10] if len(r) > 10 else "{}")
        except Exception:
            dk = {}
        pags.append({
            "id_entrada": str(r[0]).strip(),
            "cofradia_key": str(r[1] if len(r) > 1 else "otros").strip(),
            "cofradia_nombre": str(r[2] if len(r) > 2 else "").strip(),
            "orden_capitulo": int(r[3]) if len(r) > 3 and str(r[3]).isdigit() else 1,
            "fecha_iso": str(r[4] if len(r) > 4 else "9999-12-31").strip(),
            "fecha_doc": str(r[5] if len(r) > 5 else "").strip(),
            "anio": int(r[6]) if len(r) > 6 and str(r[6]).isdigit() else 0,
            "titulo_pagina": str(r[7] if len(r) > 7 else "").strip(),
            "texto_libro": str(r[8] if len(r) > 8 else "").strip(),
            "citas_literales": citas if isinstance(citas, list) else [],
            "datos_clave": dk if isinstance(dk, dict) else {},
            "recorte_drive_id": str(r[11] if len(r) > 11 else "").strip(),
            "recorte_url": str(r[12] if len(r) > 12 else "").strip(),
            "periodico": str(r[13] if len(r) > 13 else "").strip(),
            "archivo": str(r[14] if len(r) > 14 else "").strip(),
            "ubicacion_plana": str(r[15] if len(r) > 15 else "").strip(),
            "original_drive_url": str(r[16] if len(r) > 16 else "").strip(),
            "dictamen_juez": str(r[17] if len(r) > 17 else "").strip(),
            "notas_juez": str(r[18] if len(r) > 18 else "").strip(),
            "estado_editorial": str(r[19] if len(r) > 19 else "BORRADOR").strip(),
            "actualizado_es": str(r[20] if len(r) > 20 else "").strip(),
        })
    pags.sort(key=lambda p: (ORDEN_COF_MAP.get(p["cofradia_key"], 99), p["fecha_iso"], p["titulo_pagina"]))
    cont_cap = {}
    for p in pags:
        ck = p["cofradia_key"]
        cont_cap[ck] = cont_cap.get(ck, 0) + 1
        p["orden_capitulo"] = cont_cap[ck]
    return pags


def _guardar_paginas_ordenadas(sheets_svc, paginas: list[dict]) -> None:
    paginas.sort(key=lambda p: (ORDEN_COF_MAP.get(p["cofradia_key"], 99), p["fecha_iso"], p["titulo_pagina"]))
    cont_cap = {}
    filas_out = []
    for p in paginas:
        ck = p["cofradia_key"]
        cont_cap[ck] = cont_cap.get(ck, 0) + 1
        p["orden_capitulo"] = cont_cap[ck]
        filas_out.append(_sanear_fila([
            p["id_entrada"], p["cofradia_key"], p["cofradia_nombre"], p["orden_capitulo"],
            p["fecha_iso"], p["fecha_doc"], p["anio"], p["titulo_pagina"], p["texto_libro"],
            json.dumps(p["citas_literales"], ensure_ascii=False),
            json.dumps(p["datos_clave"], ensure_ascii=False),
            p["recorte_drive_id"], p["recorte_url"], p["periodico"], p["archivo"],
            p["ubicacion_plana"], p["original_drive_url"], p["dictamen_juez"], p["notas_juez"],
            p["estado_editorial"], p["actualizado_es"],
        ]))

    existentes = _leer_rango(sheets_svc, f"'{TAB_PAGINAS}'!A2:A")
    if filas_out:
        _sheets_exec(sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{TAB_PAGINAS}'!A2:U{len(filas_out) + 1}",
            valueInputOption="RAW", body={"values": filas_out},
        ))
    if len(existentes) > len(filas_out):
        _sheets_exec(sheets_svc.spreadsheets().values().clear(
            spreadsheetId=SHEET_ID, range=f"'{TAB_PAGINAS}'!A{len(filas_out) + 2}:U{len(existentes) + 1}",
        ))


def _cargar_fotos_validadas_por_entrada(sheets_svc, archivero: la.AgenteArchiveroRecortador, cofradia_filtro: str = "") -> dict[str, list[bytes]]:
    rows = _leer_rango(sheets_svc, f"'{TAB_FOTOS}'!A2:K")
    por_entrada = {}
    for r in rows:
        if len(r) < 10:
            continue
        est = str(r[8]).strip().upper()
        id_ent = str(r[9]).strip()
        ck = str(r[4]).strip()
        fid = str(r[1]).strip()
        if est != "VALIDADA" or not id_ent or not fid:
            continue
        if cofradia_filtro and ck != cofradia_filtro:
            continue
        b_f = archivero.descargar_original_bytes(fid)
        if b_f:
            por_entrada.setdefault(id_ent, []).append(b_f)
    return por_entrada


def _actualizar_progreso_sheet(sheets_svc, paginas: list[dict], pdfs_subidos: dict[str, tuple[str, str]], tomo_info: tuple[str, str] | None = None) -> None:
    prev_rows = _leer_rango(sheets_svc, f"'{TAB_PROGRESO}'!A2:J")
    prev_map = {str(r[0]).strip(): r for r in prev_rows if r and r[0]}
    ahora_es = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")

    filas = []
    for ck, cnom in la.ORDEN_COFRADIAS:
        p_cof = [p for p in paginas if p["cofradia_key"] == ck and p["estado_editorial"] != "DESCARTADA_LIBRO"]
        aprob = sum(1 for p in p_cof if p["estado_editorial"] == "APROBADA")
        borr = sum(1 for p in p_cof if p["estado_editorial"] == "BORRADOR")
        rev = sum(1 for p in p_cof if p["estado_editorial"] == "REVISAR_PERTENENCIA")
        pr = prev_map.get(ck, [])
        pdf_u, pdf_id = pdfs_subidos.get(ck, (str(pr[6] if len(pr) > 6 else ""), str(pr[7] if len(pr) > 7 else "")))
        comp_es = ahora_es if ck in pdfs_subidos else str(pr[8] if len(pr) > 8 else "")
        h_cap = hashlib.md5("|".join(f"{p['id_entrada']}:{p['estado_editorial']}" for p in p_cof).encode()).hexdigest()[:10]
        filas.append(_sanear_fila([ck, cnom, len(p_cof), aprob, borr, rev, pdf_u, pdf_id, comp_es, h_cap]))

    pr_t = prev_map.get("__TOMO_GLOBAL__", [])
    t_url, t_id = tomo_info if tomo_info else (str(pr_t[6] if len(pr_t) > 6 else ""), str(pr_t[7] if len(pr_t) > 7 else ""))
    t_comp = ahora_es if tomo_info else str(pr_t[8] if len(pr_t) > 8 else "")
    tot_vivas = [p for p in paginas if p["estado_editorial"] != "DESCARTADA_LIBRO"]
    filas.append(_sanear_fila([
        "__TOMO_GLOBAL__", "TOMO GLOBAL COMPLETO", len(tot_vivas),
        sum(1 for p in tot_vivas if p["estado_editorial"] == "APROBADA"),
        sum(1 for p in tot_vivas if p["estado_editorial"] == "BORRADOR"),
        sum(1 for p in tot_vivas if p["estado_editorial"] == "REVISAR_PERTENENCIA"),
        t_url, t_id, t_comp, str(len(tot_vivas)),
    ]))

    _sheets_exec(sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID, range=f"'{TAB_PROGRESO}'!A2:J{len(filas) + 1}",
        valueInputOption="RAW", body={"values": filas},
    ))


def _descargar_recortes_capitulo(archivero: la.AgenteArchiveroRecortador, pags: list[dict], cache_mem: dict) -> dict[str, bytes]:
    out = {}
    for p in pags:
        eid = p["id_entrada"]
        if eid in cache_mem:
            out[eid] = cache_mem[eid]
            continue
        rid = p.get("recorte_drive_id") or la.extraer_drive_id(p.get("recorte_url") or "")
        if rid:
            b = archivero.descargar_original_bytes(rid)
            if b:
                out[eid] = b
    return out


def main() -> int:
    t0 = time.time()
    print("==========================================================")
    print("  LIBRO DE LA HISTORIA DE LA SEMANA SANTA DE MURCIA")
    print(f"  Modo: {MODO_LIBRO} | Cofradía: {COFRADIA_OBJETIVO or 'Todas'} | MaxDocs: {MAX_DOCS_TURNO}")
    print("==========================================================")

    sa_json = json.loads(SA_KEY_RAW)
    creds = service_account.Credentials.from_service_account_info(
        sa_json, scopes=["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.readonly"],
    )
    sheets_svc = build("sheets", "v4", credentials=creds)
    drive_svc = build("drive", "v3", credentials=creds)

    asegurar_pestanas_libro(sheets_svc)
    archivero = la.AgenteArchiveroRecortador(drive_svc=drive_svc, drive_upload_url=DRIVE_UPLOAD_URL, webapp_secret=WEBAPP_SECRET)
    doc_fotos = la.AgenteDocumentalistaFotos(drive_svc=drive_svc, archivero=archivero)
    cronista = la.AgenteCronistaLibro()
    juez = la.AgenteJuezLibro()

    # 1. Indexar fotos nuevas en FOTOTECA (coste 0 si ya estaban indexadas)
    if MODO_LIBRO in ("goteo", "indexar_fotos"):
        fotos_rows = _leer_rango(sheets_svc, f"'{TAB_FOTOS}'!A2:B")
        ids_f_ya = {str(r[1]).strip() for r in fotos_rows if len(r) > 1 and r[1]}
        nuevas_f = doc_fotos.listar_y_clasificar_nuevas(FOTOTECA_FOLDER_ID, ids_f_ya, max_vision_nuevas=4)
        if nuevas_f:
            _sheets_exec(sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID, range=f"'{TAB_FOTOS}'!A:K", valueInputOption="RAW", body={"values": nuevas_f},
            ))
            print(f"   ✓ Indexadas {len(nuevas_f)} fotografía(s) nueva(s) en '{TAB_FOTOS}'.")
        if MODO_LIBRO == "indexar_fotos":
            return 0

    paginas = _cargar_filas_paginas_ordenadas(sheets_svc)
    pag_por_id = {p["id_entrada"]: p for p in paginas}
    recortes_mem = {}
    cof_tocadas = set()

    # 2. Goteo incremental de nuevos documentos de Hemeroteca -> Libro_Paginas
    if MODO_LIBRO == "goteo":
        _, pendientes = sincronizar_hemeroteca_a_cola(sheets_svc)
        if COFRADIA_OBJETIVO:
            ck_obj, _ = la.clasificar_cofradia(COFRADIA_OBJETIVO)
            pendientes = [p for p in pendientes if p["cofradia_key"] == ck_obj]

        rows_hem = _leer_rango(sheets_svc, f"'{TAB_HEM}'!A1:M")
        hechos = 0
        for item in pendientes[:MAX_DOCS_TURNO]:
            if (time.time() - t0) > (MAX_SEGUNDOS_TURNO - 90):
                break
            fh = item["fila_hem"]
            if fh < 2 or fh > len(rows_hem):
                continue
            r_h = rows_hem[fh - 1]
            resumen = str(r_h[4] if len(r_h) > 4 else "").strip()
            anecdota = str(r_h[5] if len(r_h) > 5 else "").strip()
            ubic = str(r_h[10] if len(r_h) > 10 else "").strip()
            literal = str(r_h[11] if len(r_h) > 11 else "").strip()
            jm = {}
            if len(r_h) > 12 and str(r_h[12]).strip().startswith("{"):
                try:
                    jm = json.loads(r_h[12])
                except Exception:
                    pass

            _sheets_exec(sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"'{TAB_COLA}'!J{item['fila_cola']}", valueInputOption="RAW", body={"values": [["EN_PROCESO"]]},
            ))
            print(f"\n-> [LIBRO {hechos + 1}/{MAX_DOCS_TURNO}] {item['cofradia_nombre']} | {item['archivo']} ({item['fecha_iso']})")

            try:
                raw_b = archivero.descargar_original_bytes(item["drive_url"])
                citas_seed = re.findall(r"«([^»]{10,120})»", literal)[:3]
                rec_b, txt_pdf = archivero.procesar_recorte(raw_b, ubicacion=ubic, caja_norm=jm.get("caja_recorte_norm"), citas_obj=citas_seed)

                rec_id, rec_url = "", ""
                if rec_b:
                    rec_id, rec_url = archivero.subir_archivo_drive(
                        rec_b, f"REC_{item['id_entrada']}.jpg", "image/jpeg", folder_id=LIBRO_DRIVE_FOLDER_ID,
                    )
                    recortes_mem[item["id_entrada"]] = rec_b

                fuente_txt = "\n\n".join(filter(None, [
                    f"RESUMEN FICHA: {resumen}" if resumen else "",
                    f"ANÉCDOTA FICHA: {anecdota}" if anecdota else "",
                    f"TRANSCRIPCIÓN LITERAL:\n{literal}" if literal else (f"TEXTO PDF:\n{txt_pdf}" if txt_pdf else ""),
                ]))
                doc_ctx = {
                    "cofradia_key": item["cofradia_key"],
                    "cofradia_nombre": item["cofradia_nombre"],
                    "fecha": str(r_h[1] if len(r_h) > 1 else ""),
                    "resumen": resumen,
                    "anecdota": anecdota,
                }
                borrador = cronista.redactar_pagina(doc_ctx, fuente_txt, img_bytes=rec_b if not literal else b"")
                dictamen = juez.auditar_pagina(doc_ctx, borrador, fuente_txt)

                est_ed = "REVISAR_PERTENENCIA" if not dictamen.get("cofradia_clara", True) else "BORRADOR"
                ahora_es = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")
                nueva_pag = {
                    "id_entrada": item["id_entrada"],
                    "cofradia_key": item["cofradia_key"],
                    "cofradia_nombre": item["cofradia_nombre"],
                    "orden_capitulo": 1,
                    "fecha_iso": item["fecha_iso"],
                    "fecha_doc": doc_ctx["fecha"],
                    "anio": item["anio"],
                    "titulo_pagina": borrador["titulo_pagina"],
                    "texto_libro": dictamen["texto_corregido"],
                    "citas_literales": borrador["citas_literales"],
                    "datos_clave": borrador["datos_clave"],
                    "recorte_drive_id": rec_id,
                    "recorte_url": rec_url,
                    "periodico": item["periodico"],
                    "archivo": item["archivo"],
                    "ubicacion_plana": ubic,
                    "original_drive_url": item["drive_url"],
                    "dictamen_juez": dictamen["dictamen"],
                    "notas_juez": dictamen["notas"],
                    "estado_editorial": est_ed,
                    "actualizado_es": ahora_es,
                }
                pag_por_id[item["id_entrada"]] = nueva_pag
                cof_tocadas.add(item["cofradia_key"])
                hechos += 1

                _sheets_exec(sheets_svc.spreadsheets().values().update(
                    spreadsheetId=SHEET_ID, range=f"'{TAB_COLA}'!J{item['fila_cola']}", valueInputOption="RAW",
                    body={"values": [["REVISAR_PERTENENCIA" if est_ed == "REVISAR_PERTENENCIA" else "HECHO"]]},
                ))
                print(f"   ✓ Guardada en orden cronológico ({item['fecha_iso']}) | Juez: {dictamen['dictamen']} | Editorial: {est_ed}")
            except Exception as e_doc:
                print(f"   ❌ Error en {item['id_entrada']}: {e_doc}")
                _sheets_exec(sheets_svc.spreadsheets().values().update(
                    spreadsheetId=SHEET_ID, range=f"'{TAB_COLA}'!J{item['fila_cola']}", valueInputOption="RAW", body={"values": [["ERROR"]]},
                ))

        paginas = list(pag_por_id.values())
        if hechos > 0:
            _guardar_paginas_ordenadas(sheets_svc, paginas)

    # 3. Compilación de PDFs (capítulos tocados o cofradía solicitada o tomo global)
    pdfs_subidos = {}
    tomo_subido = None
    with tempfile.TemporaryDirectory() as tmp_d:
        if MODO_LIBRO == "compilar_cofradia" and COFRADIA_OBJETIVO:
            ck, _ = la.clasificar_cofradia(COFRADIA_OBJETIVO)
            cof_tocadas.add(ck)

        for ck in sorted(cof_tocadas):
            cnom = dict(la.ORDEN_COFRADIAS).get(ck, ck)
            p_cof = [p for p in paginas if p["cofradia_key"] == ck and p["estado_editorial"] != "DESCARTADA_LIBRO"]
            if not p_cof:
                continue
            rec_map = _descargar_recortes_capitulo(archivero, p_cof, recortes_mem)
            fots_map = _cargar_fotos_validadas_por_entrada(sheets_svc, archivero, cofradia_filtro=ck)
            nom_pdf = f"LIBRO_CAP_{ck.upper()}.pdf"
            out_p = os.path.join(tmp_d, nom_pdf)
            lmp.compilar_pdf_capitulo(ck, cnom, p_cof, fots_map, out_p, recorte_bytes_map=rec_map)
            with open(out_p, "rb") as fp:
                pid_dr, purl_dr = archivero.subir_archivo_drive(fp.read(), nom_pdf, "application/pdf", folder_id=LIBRO_DRIVE_FOLDER_ID)
            if purl_dr:
                pdfs_subidos[ck] = (purl_dr, pid_dr)
                print(f"   📖 PDF Capítulo [{ck}] actualizado en Drive: {purl_dr}")

        if MODO_LIBRO == "compilar_tomo":
            caps_ord = []
            for ck, cnom in la.ORDEN_COFRADIAS:
                p_cof = [p for p in paginas if p["cofradia_key"] == ck and p["estado_editorial"] != "DESCARTADA_LIBRO"]
                if p_cof:
                    caps_ord.append((ck, cnom, p_cof))
            if caps_ord:
                rec_all = _descargar_recortes_capitulo(archivero, [p for _, _, ps in caps_ord for p in ps], recortes_mem)
                fots_all = _cargar_fotos_validadas_por_entrada(sheets_svc, archivero)
                nom_t = "LIBRO_HISTORIA_SEMANA_SANTA_MURCIA.pdf"
                out_t = os.path.join(tmp_d, nom_t)
                lmp.compilar_tomo_global(caps_ord, fots_all, out_t, recorte_bytes_map=rec_all)
                with open(out_t, "rb") as ft:
                    tid_dr, turl_dr = archivero.subir_archivo_drive(ft.read(), nom_t, "application/pdf", folder_id=LIBRO_DRIVE_FOLDER_ID)
                if turl_dr:
                    tomo_subido = (turl_dr, tid_dr)
                    print(f"   📚 TOMO GLOBAL actualizado en Drive: {turl_dr}")

    _actualizar_progreso_sheet(sheets_svc, paginas, pdfs_subidos, tomo_info=tomo_subido)
    print(f"[FIN LIBRO] Tiempo total: {int(time.time() - t0)}s")
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
