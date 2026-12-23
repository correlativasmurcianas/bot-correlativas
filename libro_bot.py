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
            anio = int(f_iso[:4])
            necesita_guardar = True

        ord_orig = int(_cel(r, 3)) if _cel(r, 3).isdigit() else 0
        pags.append({
            "id_entrada": _cel(r, 0),
            "cofradia_key": _cel(r, 1) or "otros",
            "cofradia_nombre": _cel(r, 2),
            "orden_capitulo": ord_orig,
            "fecha_iso": f_iso or "9999-12-31",
            "fecha_doc": f_doc,
            "anio": anio,
            "titulo_pagina": _cel(r, 7),
            "texto_libro": _cel(r, 8),
            "citas_literales": citas if isinstance(citas, list) else [],
            "datos_clave": dk if isinstance(dk, dict) else {},
            "recorte_drive_id": _cel(r, 11),
            "recorte_url": _cel(r, 12),
            "periodico": _cel(r, 13),
            "archivo": arch,
            "ubicacion_plana": _cel(r, 15),
            "original_drive_url": _cel(r, 16),
            "dictamen_juez": _cel(r, 17),
            "notas_juez": _cel(r, 18),
            "estado_editorial": _cel(r, 19) or "BORRADOR",
            "actualizado_es": _cel(r, 20),
            "fuentes_paralelas": fpar if isinstance(fpar, list) else [],
        })

    ids_antes = [p["id_entrada"] for p in pags]
    pags.sort(key=la.clave_orden_cronologico)
    if [p["id_entrada"] for p in pags] != ids_antes:
        necesita_guardar = True

    cont_cap = {}
    for p in pags:
        ck = p["cofradia_key"]
        cont_cap[ck] = cont_cap.get(ck, 0) + 1
        if p["orden_capitulo"] != cont_cap[ck]:
            necesita_guardar = True
        p["orden_capitulo"] = cont_cap[ck]
    return pags, necesita_guardar


def _fusionar_y_guardar_paginas_ordenadas(sheets_svc, nuevas_por_id: dict[str, dict]) -> list[dict]:
    actuales, _ = _cargar_filas_paginas_ordenadas(sheets_svc)
    mapa = {p["id_entrada"]: p for p in actuales}
    for eid, nueva in nuevas_por_id.items():
        mapa[eid] = nueva

    ordenadas = sorted(mapa.values(), key=la.clave_orden_cronologico)
    cont_cap = {}
    filas_out = []
    for p in ordenadas:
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
            json.dumps(p.get("fuentes_paralelas") or [], ensure_ascii=False),
        ]))

    existentes = _leer_rango(sheets_svc, f"'{TAB_PAGINAS}'!A2:A")
    if filas_out:
        _sheets_exec(sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{TAB_PAGINAS}'!A2:V{len(filas_out) + 1}",
            valueInputOption="RAW", body={"values": filas_out},
        ))
    if len(existentes) > len(filas_out):
        _sheets_exec(sheets_svc.spreadsheets().values().clear(
            spreadsheetId=SHEET_ID, range=f"'{TAB_PAGINAS}'!A{len(filas_out) + 2}:V{len(existentes) + 1}",
        ))
    return ordenadas


def _cargar_fotos_validadas_meta(sheets_svc, cofradia_filtro: str = "") -> dict[str, list[dict]]:
    rows = _leer_rango(sheets_svc, f"'{TAB_FOTOS}'!A2:M")
    por_entrada = {}
    for r in rows:
        if len(r) < 10:
            continue
        est = _cel(r, 8).upper()
        id_ent = _cel(r, 9)
        ck = _cel(r, 4)
        fid = _cel(r, 1)
        if est != "VALIDADA" or not id_ent or not fid:
            continue
        if cofradia_filtro and ck != cofradia_filtro:
            continue
        partes_pie = [x for x in (_cel(r, 5), _cel(r, 6), _cel(r, 7)) if x]
        por_entrada.setdefault(id_ent, []).append({
            "fid": fid,
            "pie": " • ".join(partes_pie) if partes_pie else _cel(r, 2),
        })
    return por_entrada


def _descargar_en_paralelo(
    archivero: la.AgenteArchiveroRecortador,
    ids_descarga: set[str],
    cache_mem: dict[str, bytes],
    creds=None,
) -> dict[str, bytes]:
    pendientes = [fid for fid in ids_descarga if fid and fid not in cache_mem]
    if not pendientes:
        return cache_mem

    print(f"   ⬇️ Descargando {len(pendientes)} recurso(s) de Drive...")
    if len(pendientes) <= 8 or creds is None:
        for fid in pendientes:
            data = archivero.descargar_original_bytes(fid)
            if data:
                cache_mem[fid] = data
        return cache_mem

    try:
        if not creds.valid or not creds.token:
            creds.refresh(GoogleAuthRequest())
        token = creds.token
    except Exception:
        token = ""

    if token:
        headers = {"Authorization": f"Bearer {token}"}

        def _dl_rest(fid: str):
            url = f"https://www.googleapis.com/drive/v3/files/{fid}?alt=media&supportsAllDrives=true"
            r = requests.get(url, headers=headers, timeout=28)
            if r.status_code == 200 and archivero._es_binario_valido(r.content, r.headers.get("content-type", "")):
                return fid, r.content
            return fid, b""

        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = [ex.submit(_dl_rest, fid) for fid in pendientes]
            for f in as_completed(futs):
                try:
                    fid, data = f.result()
                    if data:
                        cache_mem[fid] = data
                except Exception:
                    pass

    for fid in pendientes:
        if fid not in cache_mem:
            data = archivero.descargar_original_bytes(fid)
            if data:
                cache_mem[fid] = data
    return cache_mem


def _descargar_recortes_y_fotos(
    archivero: la.AgenteArchiveroRecortador,
    pags: list[dict],
    fotos_meta: dict[str, list[dict]],
    cache_mem: dict[str, bytes],
    creds=None,
) -> tuple[dict[str, bytes], dict[str, list[dict]]]:
    ids_necesarios = set()
    mapa_rid = {}
    for p in pags:
        rid = p.get("recorte_drive_id") or la.extraer_drive_id(p.get("recorte_url") or "")
        if rid:
            mapa_rid[p["id_entrada"]] = rid
            ids_necesarios.add(rid)
        for fm in fotos_meta.get(p["id_entrada"], []):
            if fm.get("fid"):
                ids_necesarios.add(fm["fid"])

    _descargar_en_paralelo(archivero, ids_necesarios, cache_mem, creds=creds)

    rec_map = {eid: cache_mem[rid] for eid, rid in mapa_rid.items() if rid in cache_mem}
    fots_bytes = {}
    for eid, flist in fotos_meta.items():
        items = [{"bytes": cache_mem[fm["fid"]], "pie": fm["pie"]} for fm in flist if fm.get("fid") in cache_mem]
        if items:
            fots_bytes[eid] = items
    return rec_map, fots_bytes


def _hash_capitulo_real(p_cof: list[dict], fotos_meta: dict[str, list[dict]]) -> str:
    p_ord = sorted(p_cof, key=la.clave_orden_cronologico)
    partes = []
    for p in p_ord:
        fids = sorted(fm["fid"] for fm in fotos_meta.get(p["id_entrada"], []))
        t_h = hashlib.md5((p.get("titulo_pagina", "") + "|" + p.get("texto_libro", "")).encode("utf-8")).hexdigest()[:6]
        partes.append(f"{p['id_entrada']}:{p['orden_capitulo']}:{p['fecha_iso']}:{p['estado_editorial']}:{p.get('recorte_drive_id','')}:{t_h}:{','.join(fids)}")
    return hashlib.md5("|".join(partes).encode("utf-8")).hexdigest()[:12]


def _cargar_progreso_previo(sheets_svc) -> dict[str, list]:
    rows = _leer_rango(sheets_svc, f"'{TAB_PROGRESO}'!A2:K")
    return {_cel(r, 0): r for r in rows if r and _cel(r, 0)}


def _actualizar_progreso_sheet(
    sheets_svc,
    paginas: list[dict],
    fotos_meta: dict[str, list[dict]],
    prev_map: dict[str, list],
    pdfs_subidos: dict[str, tuple[str, str]],
    tomo_info: tuple[str, str] | None = None,
    html_url: str = "",
) -> None:
    ahora_es = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")
    filas = []
    for ck, cnom in la.ORDEN_COFRADIAS:
        p_cof = [p for p in paginas if p["cofradia_key"] == ck and p["estado_editorial"] != "DESCARTADA_LIBRO"]
        pr = prev_map.get(ck, [])
        pdf_u, pdf_id = pdfs_subidos.get(ck, (_cel(pr, 6), _cel(pr, 7)))
        comp_es = ahora_es if ck in pdfs_subidos else _cel(pr, 8)
        h_cap = _hash_capitulo_real(p_cof, fotos_meta) if p_cof else ""
        if p_cof and not pdf_u and ck not in pdfs_subidos:
            h_cap = _cel(pr, 9)
        filas.append(_sanear_fila([
            ck, cnom, len(p_cof),
            sum(1 for p in p_cof if p["estado_editorial"] == "APROBADA"),
            sum(1 for p in p_cof if p["estado_editorial"] == "BORRADOR"),
            sum(1 for p in p_cof if p["estado_editorial"] == "REVISAR_PERTENENCIA"),
            pdf_u, pdf_id, comp_es, h_cap, _cel(pr, 10),
        ]))

    pr_t = prev_map.get("__TOMO_GLOBAL__", [])
    t_url, t_id = tomo_info if tomo_info else (_cel(pr_t, 6), _cel(pr_t, 7))
    t_comp = ahora_es if tomo_info else _cel(pr_t, 8)
    tot_vivas = [p for p in paginas if p["estado_editorial"] != "DESCARTADA_LIBRO"]
    h_global = hashlib.md5("|".join(_hash_capitulo_real([p for p in tot_vivas if p["cofradia_key"] == ck], fotos_meta) for ck, _ in la.ORDEN_COFRADIAS).encode()).hexdigest()[:12]
    filas.append(_sanear_fila([
        "__TOMO_GLOBAL__", "TOMO GLOBAL COMPLETO", len(tot_vivas),
        sum(1 for p in tot_vivas if p["estado_editorial"] == "APROBADA"),
        sum(1 for p in tot_vivas if p["estado_editorial"] == "BORRADOR"),
        sum(1 for p in tot_vivas if p["estado_editorial"] == "REVISAR_PERTENENCIA"),
        t_url, t_id, t_comp, h_global, html_url or _cel(pr_t, 10),
    ]))

    _sheets_exec(sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID, range=f"'{TAB_PROGRESO}'!A2:K{len(filas) + 1}",
        valueInputOption="RAW", body={"values": filas},
    ))


def _construir_indice_hemeroteca(rows_hem: list[list]) -> tuple[dict, dict, dict]:
    col_h = _mapear_columnas_hem(rows_hem[0]) if rows_hem else _mapear_columnas_hem([])
    por_par = {}
    por_arch = {}
    for fh, rh in enumerate(rows_hem[1:], start=2):
        arch_r = _cel(rh, col_h["archivo"])
        if not arch_r:
            continue
        arch_b = re.sub(r"^\d+-", "", la.limpiar_texto(arch_r))
        ck_h, _ = la.clasificar_cofradia(_cel(rh, col_h["cofradia"]))
        por_par[(arch_b, ck_h)] = (fh, rh)
        por_arch.setdefault(arch_b, (fh, rh))
    return por_par, por_arch, col_h


def main() -> int:
    t0 = time.time()
    os.makedirs(OUT_ARTIFACTS_DIR, exist_ok=True)
    perfil_pdf = "final" if MODO_LIBRO == "compilar_final" else "borrador"
    motor_pdf = "Typst" if (lmp is not lmp_pdf and getattr(lmp, "typst", None) is not None) else "PyMuPDF"

    print("==========================================================")
    print("  LIBRO HISTORIA SEMANA SANTA DE MURCIA (v4 Editorial)")
    print(f"  Modo: {MODO_LIBRO} | Cofradía: {COFRADIA_OBJETIVO or 'Todas'} | MaxDocs: {MAX_DOCS_TURNO} | Motor: {motor_pdf} | B&N: {SOLO_BN}")
    print("==========================================================")

    sa_json = json.loads(SA_KEY_RAW)
    creds = service_account.Credentials.from_service_account_info(
        sa_json, scopes=["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.readonly"],
    )
    sheets_svc = build("sheets", "v4", credentials=creds)
    drive_svc = build("drive", "v3", credentials=creds)

    asegurar_pestanas_libro(sheets_svc)
    _rescatar_cola_huerfanas(sheets_svc)

    archivero = la.AgenteArchiveroRecortador(drive_svc=drive_svc, drive_upload_url=DRIVE_UPLOAD_URL, webapp_secret=WEBAPP_SECRET)
    doc_fotos = la.AgenteDocumentalistaFotos(drive_svc=drive_svc, archivero=archivero)
    cronista = la.AgenteCronistaLibro()
    juez = la.AgenteJuezLibro()
    memoria_humana = _cargar_memoria_humana(sheets_svc)
    prev_progreso = _cargar_progreso_previo(sheets_svc)

    paginas, orden_reparado = _cargar_filas_paginas_ordenadas(sheets_svc)
    if orden_reparado and paginas:
        print("   🔄 Reparando orden cronológico / fechas en Libro_Paginas...")
        paginas = _fusionar_y_guardar_paginas_ordenadas(sheets_svc, {})

    cache_bytes = {}
    cof_tocadas = set()

    # 1. Indexar fotos nuevas en FOTOTECA
    if MODO_LIBRO in ("goteo", "indexar_fotos"):
        try:
            fotos_rows = _leer_rango(sheets_svc, f"'{TAB_FOTOS}'!A2:M")
            ids_f_ya = {_cel(r, 1) for r in fotos_rows if _cel(r, 1)}
            md5_f_ya = {_cel(r, 11) for r in fotos_rows if _cel(r, 11)}
            nuevas_f = doc_fotos.listar_y_clasificar_nuevas(
                FOTOTECA_FOLDER_ID, ids_f_ya, md5_ya_indexados=md5_f_ya, paginas_ref=paginas, max_vision_nuevas=4, max_nuevas_turno=25,
            )
            if nuevas_f:
                _sheets_exec(sheets_svc.spreadsheets().values().append(
                    spreadsheetId=SHEET_ID, range=f"'{TAB_FOTOS}'!A:M", valueInputOption="RAW", body={"values": nuevas_f},
                ))
                print(f"   ✓ Indexadas {len(nuevas_f)} fotografía(s) nueva(s) en '{TAB_FOTOS}'.")
        except Exception as e_fot:
            print(f"   ⚠️ Aviso indexando FOTOTECA (se continúa): {e_fot}")
        if MODO_LIBRO == "indexar_fotos":
            return 0

    # 2. Goteo incremental / reintento de errores
    if MODO_LIBRO in ("goteo", "reintentar_errores"):
        _, pendientes = sincronizar_hemeroteca_a_cola(sheets_svc, incluir_errores=(MODO_LIBRO == "reintentar_errores"))
        if COFRADIA_OBJETIVO:
            ck_obj, _ = la.clasificar_cofradia(COFRADIA_OBJETIVO)
            pendientes = [p for p in pendientes if p["cofradia_key"] == ck_obj]

        rows_hem = _leer_rango(sheets_svc, f"'{TAB_HEM}'!A1:M")
        col_h = _mapear_columnas_hem(rows_hem[0]) if rows_hem else _mapear_columnas_hem([])

        hechos = 0
        for item in pendientes[:MAX_DOCS_TURNO]:
            if (time.time() - t0) > (MAX_SEGUNDOS_TURNO - 120):
                print("   ⏳ Límite de tiempo de turno alcanzado; se continúa en la siguiente ejecución.")
                break
            fh = item["fila_hem"]
            if fh < 2 or fh > len(rows_hem):
                continue
            r_h = rows_hem[fh - 1]
            resumen = _cel(r_h, col_h["resumen"])
            anecdota = _cel(r_h, col_h["anecdota"])
            ubic = _cel(r_h, col_h["ubicacion"])
            literal = _cel(r_h, col_h["literal"])
            fecha_raw = _cel(r_h, col_h["fecha"])
            f_iso, anio = la.parsear_fecha_iso(fecha_raw, fallback_archivo=item["archivo"])

            jm = {}
            mj_raw = _cel(r_h, col_h["meta_json"])
            if mj_raw.startswith("{"):
                try:
                    jm = json.loads(mj_raw)
                except Exception:
                    pass

            _sheets_exec(sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"'{TAB_COLA}'!J{item['fila_cola']}", valueInputOption="RAW", body={"values": [["EN_PROCESO"]]},
            ))
            print(f"\n-> [LIBRO {hechos + 1}/{MAX_DOCS_TURNO}] {item['cofradia_nombre']} | {item['archivo']} ({f_iso})")

            try:
                raw_b = archivero.descargar_original_bytes(item["drive_url"])
                citas_seed = re.findall(r"«([^»]{10,120})»", literal)[:3]
                rec_b, txt_pdf = archivero.procesar_recorte(raw_b, ubicacion=ubic, caja_norm=jm.get("caja_recorte_norm"), citas_obj=citas_seed)

                rec_id, rec_url = "", ""
                if rec_b:
                    rec_id, rec_url = archivero.subir_archivo_drive(
                        rec_b, f"REC_{item['id_entrada']}.jpg", "image/jpeg", folder_id=LIBRO_DRIVE_FOLDER_ID,
                    )
                    if rec_id:
                        cache_bytes[rec_id] = rec_b

                fuente_txt = "\n\n".join(filter(None, [
                    f"RESUMEN FICHA: {resumen}" if resumen else "",
                    f"ANÉCDOTA FICHA: {anecdota}" if anecdota else "",
                    f"TRANSCRIPCIÓN LITERAL:\n{literal}" if literal else (f"TEXTO PDF:\n{txt_pdf}" if txt_pdf else ""),
                ]))
                doc_ctx = {
                    "cofradia_key": item["cofradia_key"],
                    "cofradia_nombre": item["cofradia_nombre"],
                    "fecha": fecha_raw,
                    "resumen": resumen,
                    "anecdota": anecdota,
                }
                mem_cron = la.filtrar_memoria_humana(memoria_humana, item["cofradia_nombre"], item["periodico"], ("EDICION_LAMINA", "DESCARTE_LIBRO", "RECLASIFICACION_COFRADIA"))
                mem_juez = la.filtrar_memoria_humana(memoria_humana, item["cofradia_nombre"], item["periodico"], ("FALSO_POSITIVO_RIGOR", "RECLASIFICACION_COFRADIA", "DESCARTE_LIBRO"))

                borrador = cronista.redactar_pagina(doc_ctx, fuente_txt, img_bytes=rec_b, memoria_humana=mem_cron)
                dictamen = juez.auditar_pagina(doc_ctx, borrador, fuente_txt, img_bytes=rec_b, memoria_humana=mem_juez)

                dk_fin = dict(borrador["datos_clave"])
                dk_fin["_v3"] = 1

                est_ed = "REVISAR_PERTENENCIA" if not dictamen.get("cofradia_clara", True) else "BORRADOR"
                ahora_es = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")

                nueva_pag = {
                    "id_entrada": item["id_entrada"],
                    "cofradia_key": item["cofradia_key"],
                    "cofradia_nombre": item["cofradia_nombre"],
                    "orden_capitulo": 1,
                    "fecha_iso": f_iso,
                    "fecha_doc": fecha_raw,
                    "anio": anio,
                    "titulo_pagina": dictamen["titulo_corregido"],
                    "texto_libro": dictamen["texto_corregido"],
                    "citas_literales": dictamen["citas_corregidas"],
                    "datos_clave": dk_fin,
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
                    "fuentes_paralelas": [],
                }

                existentes_cof = [p for p in paginas if p["cofradia_key"] == item["cofradia_key"]]
                par = la.detectar_fuente_paralela(nueva_pag, existentes_cof)
                if par:
                    nueva_pag["fuentes_paralelas"] = [par]
                    nueva_pag["notas_juez"] = (nueva_pag["notas_juez"] + f" | Posible fuente paralela: {par['periodico']} ({par['fecha_doc']}, sim {par['similitud']})").strip(" |")[:450]

                paginas = _fusionar_y_guardar_paginas_ordenadas(sheets_svc, {item["id_entrada"]: nueva_pag})
                cof_tocadas.add(item["cofradia_key"])
                hechos += 1

                _sheets_exec(sheets_svc.spreadsheets().values().update(
                    spreadsheetId=SHEET_ID, range=f"'{TAB_COLA}'!J{item['fila_cola']}:L{item['fila_cola']}",
                    valueInputOption="RAW", body={"values": [["REVISAR_PERTENENCIA" if est_ed == "REVISAR_PERTENENCIA" else "HECHO", item["reintentos"], ""]]},
                ))
                print(f"   ✓ Guardada ({f_iso}) | Juez: {dictamen['dictamen']} | Editorial: {est_ed}")
            except Exception as e_doc:
                reint_n = item["reintentos"] + 1
                print(f"   ❌ Error en {item['id_entrada']} (intento {reint_n}/{MAX_REINTENTOS}): {e_doc}")
                _sheets_exec(sheets_svc.spreadsheets().values().update(
                    spreadsheetId=SHEET_ID, range=f"'{TAB_COLA}'!J{item['fila_cola']}:L{item['fila_cola']}",
                    valueInputOption="RAW", body={"values": [["ERROR", reint_n, str(e_doc)[:220]]]},
                ))

    # 2B. Modo rehacer_recortes: regenera recortes automáticos limpios (0 tokens IA, respeta REC_MAN_)
    if MODO_LIBRO == "rehacer_recortes":
        rows_hem = _leer_rango(sheets_svc, f"'{TAB_HEM}'!A1:M")
        por_par, por_arch, col_h = _construir_indice_hemeroteca(rows_hem)

        ck_filtro = la.clasificar_cofradia(COFRADIA_OBJETIVO)[0] if COFRADIA_OBJETIVO else ""
        rehechos = 0
        mod_lote = {}
        for p in paginas:
            if (time.time() - t0) > (MAX_SEGUNDOS_TURNO - 130):
                print("   ⏳ Tope de tiempo alcanzado en rehacer_recortes; el resto queda listo para otro turno.")
                break
            if p["estado_editorial"] == "DESCARTADA_LIBRO":
                continue
            if ck_filtro and p["cofradia_key"] != ck_filtro:
                continue

            old_rid = p.get("recorte_drive_id") or la.extraer_drive_id(p.get("recorte_url") or "")
            old_es_auto_rec = False
            if old_rid:
                try:
                    meta_r = drive_svc.files().get(fileId=old_rid, fields="name", supportsAllDrives=True).execute()
                    nom_old = str(meta_r.get("name") or "")
                    if nom_old.startswith("REC_MAN_"):
                        print(f"   ⏭️ Respetando recorte manual en {p['id_entrada']}")
                        continue
                    old_es_auto_rec = nom_old.startswith("REC_")
                except Exception:
                    pass

            raw_b = archivero.descargar_original_bytes(p.get("original_drive_url") or "")
            if not raw_b:
                continue
            arch_b = re.sub(r"^\d+-", "", la.limpiar_texto(p.get("archivo") or ""))
            _, rh = por_par.get((arch_b, p["cofradia_key"])) or por_arch.get(arch_b) or (0, [])
            jm_h = {}
            mj_r = _cel(rh, col_h["meta_json"]) if rh else ""
            if mj_r.startswith("{"):
                try:
                    jm_h = json.loads(mj_r)
                except Exception:
                    pass
            lit_h = _cel(rh, col_h["literal"]) if rh else ""
            citas_h = re.findall(r"«([^»]{10,120})»", lit_h)[:3]
            rec_b, _ = archivero.procesar_recorte(raw_b, ubicacion=p.get("ubicacion_plana") or "", caja_norm=jm_h.get("caja_recorte_norm"), citas_obj=citas_h)
            if not rec_b:
                continue

            reemplazar_id = old_rid if old_es_auto_rec else ""
            new_id, new_url = archivero.subir_archivo_drive(
                rec_b, f"REC_{p['id_entrada']}.jpg", "image/jpeg",
                folder_id=LIBRO_DRIVE_FOLDER_ID, reemplazar_file_id=reemplazar_id,
            )
            if new_id:
                p["recorte_drive_id"] = new_id
                p["recorte_url"] = new_url
                p["actualizado_es"] = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")
                cache_bytes[new_id] = rec_b
                mod_lote[p["id_entrada"]] = p
                cof_tocadas.add(p["cofradia_key"])
                rehechos += 1
                print(f"   ✓ Recorte limpio actualizado [{rehechos}]: {p['id_entrada']} ({p['archivo']})")
                if len(mod_lote) >= 10:
                    paginas = _fusionar_y_guardar_paginas_ordenadas(sheets_svc, mod_lote)
                    mod_lote = {}

        if mod_lote:
            paginas = _fusionar_y_guardar_paginas_ordenadas(sheets_svc, mod_lote)
        print(f"   ✓ Total recortes regenerados: {rehechos} (capítulos a recompilar: {len(cof_tocadas)})")

    # 2C. Modo enriquecer_borradores: reanaliza TODAS las páginas (incluidas APROBADA) sin _v3 y respeta _foco_cofradia
    if MODO_LIBRO == "enriquecer_borradores":
        rows_hem = _leer_rango(sheets_svc, f"'{TAB_HEM}'!A1:M")
        por_par, por_arch, col_h = _construir_indice_hemeroteca(rows_hem)

        ck_filtro = la.clasificar_cofradia(COFRADIA_OBJETIVO)[0] if COFRADIA_OBJETIVO else ""
        objetivos = [
            p for p in paginas
            if p["estado_editorial"] != "DESCARTADA_LIBRO"
            and (not ck_filtro or p["cofradia_key"] == ck_filtro)
            and (p.get("datos_clave") or {}).get("_v3") != 1
        ]
        # Prioriza primero las páginas con _foco_cofradia (recién duplicadas/movidas)
        objetivos.sort(key=lambda x: (0 if (x.get("datos_clave") or {}).get("_foco_cofradia") else 1, la.clave_orden_cronologico(x)))
        print(f"   🔎 Páginas pendientes de enriquecer a v3/v4 (incluyendo ya aprobadas): {len(objetivos)} | Lote turno: {MAX_DOCS_TURNO}")

        enriq = 0
        for p in objetivos[:MAX_DOCS_TURNO]:
            if (time.time() - t0) > (MAX_SEGUNDOS_TURNO - 130):
                print("   ⏳ Límite de tiempo alcanzado en enriquecer_borradores; continúa en el siguiente turno.")
                break

            arch_b = re.sub(r"^\d+-", "", la.limpiar_texto(p.get("archivo") or ""))
            _, rh = por_par.get((arch_b, p["cofradia_key"])) or por_arch.get(arch_b) or (0, [])
            resumen = _cel(rh, col_h["resumen"]) if rh else ""
            anecdota = _cel(rh, col_h["anecdota"]) if rh else ""
            ubic = _cel(rh, col_h["ubicacion"]) if rh else (p.get("ubicacion_plana") or "")
            literal = _cel(rh, col_h["literal"]) if rh else ""
            fecha_raw = _cel(rh, col_h["fecha"]) if rh else (p.get("fecha_doc") or "")
            foco_exc = str((p.get("datos_clave") or {}).get("_foco_cofradia") or "").strip()

            rec_id = p.get("recorte_drive_id") or la.extraer_drive_id(p.get("recorte_url") or "")
            rec_url = p.get("recorte_url") or ""
            rec_b = archivero.descargar_original_bytes(rec_id) if rec_id else b""
            txt_pdf = ""

            if not rec_b and p.get("original_drive_url"):
                raw_b = archivero.descargar_original_bytes(p["original_drive_url"])
                if raw_b:
                    jm_h = {}
                    mj_r = _cel(rh, col_h["meta_json"]) if rh else ""
                    if mj_r.startswith("{"):
                        try:
                            jm_h = json.loads(mj_r)
                        except Exception:
                            pass
                    caja_usar = None if foco_exc else jm_h.get("caja_recorte_norm")
                    citas_seed = re.findall(r"«([^»]{10,120})»", literal)[:3]
                    rec_b, txt_pdf = archivero.procesar_recorte(raw_b, ubicacion=ubic, caja_norm=caja_usar, citas_obj=citas_seed)
                    if rec_b:
                        rec_id, rec_url = archivero.subir_archivo_drive(
                            rec_b, f"REC_{p['id_entrada']}.jpg", "image/jpeg", folder_id=LIBRO_DRIVE_FOLDER_ID,
                        )
            elif not literal and p.get("original_drive_url"):
                raw_b = archivero.descargar_original_bytes(p["original_drive_url"])
                if raw_b and raw_b.startswith(b"%PDF-"):
                    _, txt_pdf = archivero.procesar_recorte(raw_b, ubicacion=ubic)

            if rec_id and rec_b:
                cache_bytes[rec_id] = rec_b

            fuente_txt = "\n\n".join(filter(None, [
                f"RESUMEN FICHA: {resumen}" if resumen and not foco_exc else "",
                f"ANÉCDOTA FICHA: {anecdota}" if anecdota and not foco_exc else "",
                f"TRANSCRIPCIÓN LITERAL:\n{literal}" if literal else (f"TEXTO PDF:\n{txt_pdf}" if txt_pdf else ""),
            ]))
            if not fuente_txt and not rec_b:
                print(f"   ⚠️ Saltando {p['id_entrada']}: sin texto ni imagen.")
                continue

            print(f"\n-> [ENRIQUECER {enriq + 1}/{min(MAX_DOCS_TURNO, len(objetivos))}] {p['cofradia_nombre']} | {p['archivo']}" + (f" [FOCO: {foco_exc}]" if foco_exc else ""))
            doc_ctx = {
                "cofradia_key": p["cofradia_key"],
                "cofradia_nombre": p["cofradia_nombre"],
                "fecha": fecha_raw,
                "resumen": resumen if not foco_exc else "",
                "anecdota": anecdota if not foco_exc else "",
                "foco_exclusivo": foco_exc,
            }
            mem_cron = la.filtrar_memoria_humana(memoria_humana, p["cofradia_nombre"], p["periodico"], ("EDICION_LAMINA", "DESCARTE_LIBRO", "RECLASIFICACION_COFRADIA"))
            mem_juez = la.filtrar_memoria_humana(memoria_humana, p["cofradia_nombre"], p["periodico"], ("FALSO_POSITIVO_RIGOR", "RECLASIFICACION_COFRADIA", "DESCARTE_LIBRO"))

            borrador = cronista.redactar_pagina(doc_ctx, fuente_txt, img_bytes=rec_b, memoria_humana=mem_cron)
            dictamen = juez.auditar_pagina(doc_ctx, borrador, fuente_txt, img_bytes=rec_b, memoria_humana=mem_juez)

            dk_fin = dict(borrador["datos_clave"])
            dk_fin["_v3"] = 1
            if foco_exc:
                dk_fin["_foco_cofradia"] = foco_exc

            est_ed = "REVISAR_PERTENENCIA" if not dictamen.get("cofradia_clara", True) else "BORRADOR"
            ahora_es = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")

            pag_actualizada = dict(p)
            pag_actualizada.update({
                "titulo_pagina": dictamen["titulo_corregido"],
                "texto_libro": dictamen["texto_corregido"],
                "citas_literales": dictamen["citas_corregidas"],
                "datos_clave": dk_fin,
                "recorte_drive_id": rec_id,
                "recorte_url": rec_url,
                "ubicacion_plana": ubic,
                "dictamen_juez": dictamen["dictamen"],
                "notas_juez": dictamen["notas"],
                "estado_editorial": est_ed,
                "actualizado_es": ahora_es,
            })

            paginas = _fusionar_y_guardar_paginas_ordenadas(sheets_svc, {p["id_entrada"]: pag_actualizada})
            cof_tocadas.add(p["cofradia_key"])
            enriq += 1
            print(f"   ✓ Enriquecida ({len(dictamen['texto_corregido'].split())} pal, {len(dictamen['citas_corregidas'])} citas) -> {est_ed}")

    # 3. Detectar capítulos modificados manualmente para recompilar automáticamente
    fotos_meta = _cargar_fotos_validadas_meta(sheets_svc)
    if MODO_LIBRO in ("goteo", "reintentar_errores"):
        for ck, _ in la.ORDEN_COFRADIAS:
            p_cof = [p for p in paginas if p["cofradia_key"] == ck and p["estado_editorial"] != "DESCARTADA_LIBRO"]
            if not p_cof:
                continue
            pr = prev_progreso.get(ck, [])
            hash_act = _hash_capitulo_real(p_cof, fotos_meta)
            if hash_act != _cel(pr, 9) or not _cel(pr, 6):
                cof_tocadas.add(ck)

    # 4. Compilación de PDFs (Typst 17×24 cm con fallback PyMuPDF) + HTML buscable
    pdfs_subidos = {}
    tomo_subido = None
    html_url = ""
    errores_subida = []

    if MODO_LIBRO == "compilar_cofradia":
        if not COFRADIA_OBJETIVO:
            print("   ⚠️ 'compilar_cofradia' requiere indicar una cofradía.")
            cof_tocadas = set()
        else:
            ck, _ = la.clasificar_cofradia(COFRADIA_OBJETIVO)
            cof_tocadas = {ck}

    for ck in sorted(cof_tocadas):
        if MODO_LIBRO in ("compilar_tomo", "compilar_final", "exportar_web"):
            break
        cnom = la.NOMBRES_COF_MAP.get(ck, ck)
        p_cof = [p for p in paginas if p["cofradia_key"] == ck and p["estado_editorial"] != "DESCARTADA_LIBRO"]
        if not p_cof:
            continue
        p_cof.sort(key=la.clave_orden_cronologico)
        rec_map, fots_map = _descargar_recortes_y_fotos(archivero, p_cof, fotos_meta, cache_bytes, creds=creds)
        nom_pdf = f"LIBRO_CAP_{ck.upper()}.pdf"
        out_p = os.path.join(OUT_ARTIFACTS_DIR, nom_pdf)
        print(f"   🛠️ Maquetando PDF [{ck}] ({len(p_cof)} hitos) con {motor_pdf} (B&N={SOLO_BN})...")
        qa = lmp.compilar_pdf_capitulo(ck, cnom, p_cof, fots_map, out_p, recorte_bytes_map=rec_map, perfil=perfil_pdf, solo_bn=SOLO_BN)
        print(f"   🔎 QA [{ck}]: {qa['entradas_renderizadas']} hitos | {qa['paginas_totales']} págs | alertas_léxico={len(qa['lexico_alertas'])}")
        if qa["lexico_alertas"]:
            print(f"      ⚠️ Léxico residual en [{ck}]: {qa['lexico_alertas'][:5]}")
        prev_id = _cel(prev_progreso.get(ck, []), 7)
        print(f"   ☁️ Subiendo {nom_pdf} a Drive...")
        with open(out_p, "rb") as fp:
            pid_dr, purl_dr = archivero.subir_archivo_drive(fp.read(), nom_pdf, "application/pdf", folder_id=LIBRO_DRIVE_FOLDER_ID, reemplazar_file_id=prev_id)
        if purl_dr:
            pdfs_subidos[ck] = (purl_dr, pid_dr)
            print(f"   📖 PDF Capítulo [{ck}] actualizado en Drive: {purl_dr}")
        else:
            errores_subida.append(nom_pdf)
        gc.collect()

    if MODO_LIBRO in ("compilar_tomo", "compilar_final"):
        caps_ord = []
        for ck, cnom in la.ORDEN_COFRADIAS:
            p_cof = [p for p in paginas if p["cofradia_key"] == ck and p["estado_editorial"] != "DESCARTADA_LIBRO"]
            if p_cof:
                p_cof.sort(key=la.clave_orden_cronologico)
                caps_ord.append((ck, cnom, p_cof))
        if caps_ord:
            todas_act = [p for _, _, ps in caps_ord for p in ps]
            rec_all, fots_all = _descargar_recortes_y_fotos(archivero, todas_act, fotos_meta, cache_bytes, creds=creds)
            nom_t = "LIBRO_HISTORIA_SEMANA_SANTA_MURCIA_FINAL.pdf" if perfil_pdf == "final" else "LIBRO_HISTORIA_SEMANA_SANTA_MURCIA.pdf"
            out_t = os.path.join(OUT_ARTIFACTS_DIR, nom_t)
            print(f"   🛠️ Maquetando TOMO GLOBAL ({len(todas_act)} hitos) con {motor_pdf} (B&N={SOLO_BN})...")
            qa_t = lmp.compilar_tomo_global(caps_ord, fots_all, out_t, recorte_bytes_map=rec_all, perfil=perfil_pdf, solo_bn=SOLO_BN)
            print(f"   🔎 QA TOMO: {qa_t['entradas_renderizadas']} hitos | {qa_t['paginas_totales']} págs | alertas_léxico={len(qa_t['lexico_alertas'])}")
            prev_tid = _cel(prev_progreso.get("__TOMO_GLOBAL__", []), 7) if perfil_pdf != "final" else ""
            print(f"   ☁️ Subiendo {nom_t} a Drive...")
            with open(out_t, "rb") as ft:
                tid_dr, turl_dr = archivero.subir_archivo_drive(ft.read(), nom_t, "application/pdf", folder_id=LIBRO_DRIVE_FOLDER_ID, reemplazar_file_id=prev_tid)
            if turl_dr:
                tomo_subido = (turl_dr, tid_dr)
                print(f"   📚 TOMO GLOBAL actualizado en Drive: {turl_dr}")
            else:
                errores_subida.append(nom_t)

    if MODO_LIBRO in ("compilar_tomo", "compilar_final", "exportar_web") or cof_tocadas:
        out_html = os.path.join(OUT_ARTIFACTS_DIR, "LIBRO_INTERACTIVO_MURCIA.html")
        lmp.exportar_html_navegable(paginas, out_html)
        out_json = os.path.join(OUT_ARTIFACTS_DIR, "libro_indice.json")
        with open(out_json, "w", encoding="utf-8") as fj:
            json.dump(
                [{k: p.get(k) for k in ("id_entrada", "cofradia_key", "orden_capitulo", "fecha_iso", "fecha_doc", "anio", "titulo_pagina", "periodico", "archivo", "estado_editorial", "original_drive_url")} for p in paginas if p.get("estado_editorial") != "DESCARTADA_LIBRO"],
                fj, ensure_ascii=False, indent=2,
            )
        if MODO_LIBRO in ("compilar_tomo", "compilar_final", "exportar_web"):
            prev_html_id = la.extraer_drive_id(_cel(prev_progreso.get("__TOMO_GLOBAL__", []), 10))
            print("   ☁️ Subiendo LIBRO_INTERACTIVO_MURCIA.html a Drive...")
            with open(out_html, "rb") as fh:
                _, html_url = archivero.subir_archivo_drive(fh.read(), "LIBRO_INTERACTIVO_MURCIA.html", "text/html", folder_id=LIBRO_DRIVE_FOLDER_ID, reemplazar_file_id=prev_html_id)
            if html_url:
                print(f"   🌐 Edición web buscable subida a Drive: {html_url}")

    _actualizar_progreso_sheet(sheets_svc, paginas, fotos_meta, prev_progreso, pdfs_subidos, tomo_info=tomo_subido, html_url=html_url)
    print(f"[FIN LIBRO v4] Tiempo total: {int(time.time() - t0)}s | Motor: {motor_pdf} | B&N: {SOLO_BN} | PDFs actualizados: {len(pdfs_subidos)} | Errores subida: {len(errores_subida)}")

    if errores_subida and MODO_LIBRO in ("compilar_cofradia", "compilar_tomo", "compilar_final"):
        print(f"❌ FALLO CRÍTICO DE SUBIDA A DRIVE: {errores_subida}. Revisa el Artifact 'libro-murcia-salidas' en GitHub Actions.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)