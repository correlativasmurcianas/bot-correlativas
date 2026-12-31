"""Orquestador del Libro 1 (Historia de la Semana Santa de Murcia) — v4.3.

Novedades v4.3:
- Conectado a `libro_agentes.py` v2:
  * Nuevo modo `buscar_lagunas` -> pestaña `Libro_Lagunas` (BVPH, BNE, AMM Pandora4,
    Digitum UM y OpenAlex etiquetado como `BIBLIOGRAFIA_SECUNDARIA_CITADA`).
  * Nuevo modo `reconciliar_paralelas` -> pestaña `Libro_Reconciliacion` (contraste
    *La Verdad* vs *El Tiempo* vs *Línea* preservando discrepancias sin inventar).
  * Chequeo determinista de noticias paralelas en `compilar_final` -> `preflight_libro.json`.
- `usedforsecurity=False` en todos los hashes MD5 (ruff S324).
- Python 3.12+, ruff y Astral ty 1.0 (cero Any / cero # type: ignore).
"""

from __future__ import annotations

import gc
import hashlib
import importlib.util
import json
import os
import re
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pymupdf
import requests
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

import libro_agentes as la
import libro_derechos as ld
import libro_maquetador_pdf as lmp_pdf
from ecosistema_contratos import redactar_secretos, sanitizar_celda_sheets
from sheets_drive_seguro import (
    SheetsClienteSeguro,
    obtener_sheet_id_limpio,
    subir_archivo_drive_seguro,
)

try:
    import libro_maquetador_typst as lmp
except Exception:
    lmp = lmp_pdf

try:
    import libro_cubierta
except Exception:
    libro_cubierta = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)


def _env_int(nombre: str, defecto: int, minimo: int, maximo: int) -> int:
    bruto = os.environ.get(nombre, "").strip()
    if not bruto:
        return defecto
    try:
        val = int(bruto)
    except ValueError:
        return defecto
    return max(minimo, min(maximo, val))


SHEET_ID = obtener_sheet_id_limpio(os.environ.get("SHEET_ID", ""))
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
LIBRO_DRIVE_FOLDER_ID = (
    os.environ.get("LIBRO_DRIVE_FOLDER_ID", "").strip() or "LIBRO_MURCIA"
)
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
FOTOTECA_FOLDER_ID = (
    os.environ.get("FOTOTECA_FOLDER_ID", "").strip() or la.FOTOTECA_FOLDER_ID_DEFAULT
)
LIBRO_ISBN = os.environ.get("LIBRO_ISBN", "").strip()

MODO_LIBRO = os.environ.get("MODO_LIBRO", "goteo").strip().lower()
COFRADIA_OBJETIVO = os.environ.get("COFRADIA_LIBRO", "").strip()
MAX_DOCS_TURNO = _env_int("MAX_DOCS_LIBRO", 3, 1, 25)
MAX_SEGUNDOS_TURNO = _env_int("MAX_SEGUNDOS_TURNO", 660, 120, 3600)
SOLO_BN = os.environ.get("SOLO_BN", "bn_imprenta").strip().lower() in (
    "1",
    "true",
    "si",
    "sí",
    "bn_imprenta",
    "bn",
)
TIPO_PAPEL = os.environ.get("TIPO_PAPEL", "ahuesado_90g").strip() or "ahuesado_90g"
ORIGEN_PORTADA = os.environ.get("ORIGEN_PORTADA", "ambas").strip().lower()
MAX_REINTENTOS = 3
MAX_BYTES_RECURSO_DRIVE = 40 * 1024 * 1024

MODOS_VALIDOS: frozenset[str] = frozenset(
    {
        "goteo",
        "enriquecer_borradores",
        "rehacer_recortes",
        "reintentar_errores",
        "buscar_lagunas",
        "reconciliar_paralelas",
        "generar_prologos",
        "preparar_permisos",
        "generar_marketing",
        "compilar_cofradia",
        "compilar_tomo",
        "compilar_final",
        "compilar_cubierta",
        "indexar_fotos",
        "exportar_web",
    }
)

TAB_HEM = "Hemeroteca"
TAB_COLA = "Libro_Cola"
TAB_PAGINAS = "Libro_Paginas"
TAB_FOTOS = "Libro_Fotos"
TAB_PROGRESO = "Libro_Progreso"
TAB_PROLOGOS = "Libro_Prologos"
TAB_LAGUNAS = "Libro_Lagunas"
TAB_RECONC = "Libro_Reconciliacion"
TAB_PERMISOS = "Libro_Permisos"
TAB_MARKETING = "Libro_Marketing"
TAB_MEMORIA = "Memoria_Editorial_Humana"
TAB_VIDEOTECA_CLIPS = "Videoteca_Clips"

ESQUEMAS_LIBRO: dict[str, list[str]] = {
    TAB_COLA: [
        "ID_Entrada", "Fila_Hemeroteca", "Archivo", "Fecha_ISO", "Anio",
        "Cofradia_Key", "Cofradia_Nombre", "Periodico", "Drive_Url",
        "Estado_Cola", "Reintentos", "Ultimo_Error",
    ],
    TAB_PAGINAS: [
        "ID_Entrada", "Cofradia_Key", "Cofradia_Nombre", "Orden_Capitulo",
        "Fecha_ISO", "Fecha_Doc", "Anio", "Titulo_Pagina", "Texto_Libro",
        "Citas_Literales_JSON", "Datos_Clave_JSON", "Recorte_Drive_Id",
        "Recorte_Url", "Periodico", "Archivo", "Ubicacion_Plana",
        "Original_Drive_Url", "Dictamen_Juez", "Notas_Juez",
        "Estado_Editorial", "Actualizado_ES", "Fuentes_Paralelas_JSON",
        "Derechos_Uso",
    ],
    TAB_FOTOS: [
        "ID_Foto", "Drive_File_Id", "Nombre_Archivo", "Drive_Url",
        "Cofradia_Key", "Paso_o_Imagen", "Anio_o_Decada",
        "Fuente_Atribucion", "Estado_Validacion", "ID_Entrada_Vinculada",
        "Notas", "MD5", "Sugerencia_Entrada", "Derechos_Uso",
    ],
    TAB_PROGRESO: [
        "Cofradia_Key", "Cofradia_Nombre", "Total_Paginas", "Aprobadas",
        "Borradores", "Revisar_Pertenencia", "PDF_Capitulo_Url",
        "PDF_Capitulo_Drive_Id", "Ultima_Compilacion_ES", "Ultimo_Hash",
        "HTML_Web_Url",
    ],
    TAB_PROLOGOS: [
        "Cofradia_Key", "Cofradia_Nombre", "Prologo_Texto",
        "Hash_Capitulo", "Actualizado_ES", "Estado_Editorial",
    ],
    TAB_LAGUNAS: [
        "ID_Laguna", "Cofradia_Key", "Cofradia_Nombre", "Decada",
        "Anio_Ini", "Anio_Fin", "Docs_Actuales", "Prioridad", "Query",
        "URL_BVPH", "URL_BNE", "URL_AMM", "URL_Digitum", "URL_OpenAlex",
        "Hallazgos_JSON", "Estado", "Actualizado_ES",
    ],
    TAB_RECONC: [
        "ID_Grupo", "Cofradia_Key", "Cofradia_Nombre", "Fecha_Ref",
        "Periodicos", "IDs_Entrada", "Dictamen", "Consenso_Editorial",
        "Divergencias_JSON", "Discrepancias_Det_JSON", "Proveedor",
        "Actualizado_ES",
    ],
    TAB_PERMISOS: [
        "ID_Solicitud", "Titular_Key", "Titular_Nombre", "Email_o_Portal",
        "Email_Directo", "Tipo_Tramite", "Cofradias", "Num_Documentos",
        "Signaturas_Resumen", "Estado", "Asunto", "Cuerpo_Carta",
        "Borrador_Gmail_Id", "Actualizado_ES",
    ],
    TAB_MARKETING: [
        "Alcance", "Titulo_Obra", "Sinopsis_Contraportada", "Bullets_JSON",
        "Nota_Prensa", "Propuesta_Cofradias", "Campana_IG_JSON",
        "Actualizado_ES", "Subtitulo_Obra", "Propuestas_Titulo_JSON",
    ],
}

OUT_ARTIFACTS_DIR = os.path.join(os.getcwd(), "out_libro")
_RE_DRIVE_ID = re.compile(r"^[A-Za-z0-9_-]{10,128}$")
_PREFIJOS_FORMULA: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")

try:
    TZ_ES: timezone | ZoneInfo = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))


def _nombre_slug_seguro(texto: str, fallback: str = "ITEM") -> str:
    slug = re.sub(r"[^A-Z0-9_-]", "_", (texto or "").strip().upper())
    slug = re.sub(r"_+", "_", slug).strip("_")
    return slug[:64] or fallback


def _ruta_salida_segura(nombre_archivo: str) -> str:
    base_dir = os.path.realpath(OUT_ARTIFACTS_DIR)
    os.makedirs(base_dir, exist_ok=True)
    nombre_limpio = os.path.basename(nombre_archivo).replace("\x00", "")
    destino = os.path.realpath(os.path.join(base_dir, nombre_limpio))
    if os.path.commonpath([base_dir, destino]) != base_dir:
        raise ValueError(f"Ruta fuera de out_libro bloqueada: {nombre_limpio}")
    return destino


def _sanear_celda(v: object) -> str:
    """Usa `ecosistema_contratos.sanitizar_celda_sheets` (JSON limpio para dict/list)."""
    if v is None:
        return ""
    if isinstance(v, (list, dict)):
        txt = json.dumps(v, ensure_ascii=False)
    elif isinstance(v, bool):
        txt = "TRUE" if v else "FALSE"
    else:
        txt = str(v)
    return sanitizar_celda_sheets(txt)


def _desescapar_lectura(v: str) -> str:
    if len(v) >= 2 and v[0] == "'" and v[1] in _PREFIJOS_FORMULA:
        return v[1:]
    return v


def _sanear_fila(fila: list[object]) -> list[str]:
    return [_sanear_celda(x) for x in fila]


def _sheets_exec(req):
    for intento in range(4):
        try:
            return req.execute()
        except HttpError as e:
            status = getattr(e.resp, "status", None)
            if status in (429, 500, 502, 503, 504) and intento < 3:
                time.sleep(8 * (intento + 1))
                continue
            raise


def _leer_rango(sheets_cli: SheetsClienteSeguro, nombre: str, rango_a1: str) -> list[list[str]]:
    try:
        return sheets_cli.leer_rango(nombre, rango_a1)
    except Exception:
        return []


def asegurar_pestanas_libro(sheets_cli: SheetsClienteSeguro) -> None:
    for nombre, cols in ESQUEMAS_LIBRO.items():
        sheets_cli.asegurar_pestana(nombre, cols)


def _cel(row: list[str], idx: int, desescapar: bool = False) -> str:
    if 0 <= idx < len(row) and row[idx] is not None:
        val = str(row[idx]).strip()
        return _desescapar_lectura(val) if desescapar else val
    return ""


def _mapear_columnas_hem(cabecera: list[str]) -> dict[str, int]:
    norm = [la.limpiar_texto(c) for c in cabecera]

    def _idx(nombre: str, fallback: int) -> int:
        return norm.index(nombre) if nombre in norm else fallback

    return {
        "archivo": _idx("archivo", 0),
        "fecha": _idx("fecha", 1),
        "periodico": _idx("periodico", 2),
        "cofradia": _idx("cofradia", 3),
        "resumen": _idx("resumen", 4),
        "anecdota": _idx("anecdota", 5),
        "valoracion": _idx("valoracion", 6),
        "estado": _idx("estado", 7),
        "drive_url": 9,
        "ubicacion": 10,
        "literal": 11,
        "meta_json": 12,
    }


def _cargar_memoria_humana(sheets_cli: SheetsClienteSeguro) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for r in _leer_rango(sheets_cli, TAB_MEMORIA, "A2:K")[-100:]:
        if len(r) >= 11 and _cel(r, 10).upper() == "ACTIVA":
            leccion = _cel(r, 9, desescapar=True)
            if leccion:
                out.append(
                    {
                        "tipo": _cel(r, 2).upper(),
                        "cof_norm": la.limpiar_texto(_cel(r, 3, desescapar=True)),
                        "per_norm": la.limpiar_texto(_cel(r, 4, desescapar=True)),
                        "leccion": leccion,
                    }
                )
    return out


def _resumen_videoteca(sheets_cli: SheetsClienteSeguro) -> dict[str, int]:
    """Comprueba fuentes disponibles de Videoteca (SQLite local + pestaña Sheets)."""
    n_sqlite = 0
    db_path = Path("estado/ecosistema.db")
    if db_path.is_file():
        try:
            conn = sqlite3.connect(str(db_path), timeout=5.0)
            try:
                fila = conn.execute(
                    "SELECT COUNT(*) FROM videoteca_indice WHERE es_murcia_capital = 1"
                ).fetchone()
                n_sqlite = int(fila[0]) if fila else 0
            finally:
                conn.close()
        except sqlite3.Error:
            n_sqlite = 0

    n_clips_sheet = 0
    if TAB_VIDEOTECA_CLIPS in sheets_cli.listar_pestanas():
        filas_vc = _leer_rango(sheets_cli, TAB_VIDEOTECA_CLIPS, "A2:A2000")
        n_clips_sheet = sum(1 for r in filas_vc if _cel(r, 0))
    return {"videoteca_indice_sqlite": n_sqlite, "videoteca_clips_sheet": n_clips_sheet}


def _rescatar_cola_huerfanas(sheets_svc, sheets_cli: SheetsClienteSeguro) -> int:
    rows_c = _leer_rango(sheets_cli, TAB_COLA, "A2:L")
    if not rows_c:
        return 0
    ids_en_paginas = {_cel(r, 0) for r in _leer_rango(sheets_cli, TAB_PAGINAS, "A2:A") if _cel(r, 0)}
    updates: list[dict[str, object]] = []
    for i, r in enumerate(rows_c, start=2):
        eid = _cel(r, 0)
        est = _cel(r, 9).upper()
        huerfana = (
            est in ("HECHO", "REVISAR_PERTENENCIA")
            and bool(eid)
            and eid not in ids_en_paginas
            and not any(pid.startswith(eid + "_") for pid in ids_en_paginas)
        )
        if est == "EN_PROCESO" or huerfana:
            updates.append({"range": f"'{TAB_COLA}'!J{i}", "values": [["PENDIENTE"]]})
    for k in range(0, len(updates), 100):
        _sheets_exec(
            sheets_svc.spreadsheets().values().batchUpdate(
                spreadsheetId=SHEET_ID,
                body={"valueInputOption": "RAW", "data": updates[k : k + 100]},
            )
        )
    if updates:
        print(f"   ♻️ Cola saneada: {len(updates)} entrada(s) rescatada(s) a PENDIENTE.")
    return len(updates)


def sincronizar_hemeroteca_a_cola(
    sheets_svc,
    sheets_cli: SheetsClienteSeguro,
    incluir_errores: bool = False,
) -> tuple[int, list[dict[str, object]]]:
    rows_hem = _leer_rango(sheets_cli, TAB_HEM, "A1:M")
    if len(rows_hem) <= 1:
        return 0, []
    col = _mapear_columnas_hem(rows_hem[0])
    rows_cola = _leer_rango(sheets_cli, TAB_COLA, "A2:L")
    ya_en_cola: dict[str, int] = {_cel(r, 0): idx + 2 for idx, r in enumerate(rows_cola) if _cel(r, 0)}
    ya_en_pags = {_cel(r, 0) for r in _leer_rango(sheets_cli, TAB_PAGINAS, "A2:A") if _cel(r, 0)}

    nuevas_cola: list[list[object]] = []
    updates: list[dict[str, object]] = []
    for fila_h, r in enumerate(rows_hem[1:], start=2):
        arch = _cel(r, col["archivo"], desescapar=True)
        if not arch or "descartad" in la.limpiar_texto(_cel(r, col["estado"])):
            continue
        fecha_s = _cel(r, col["fecha"], desescapar=True)
        periodico = _cel(r, col["periodico"], desescapar=True) or "Archivo histórico"
        cof_raw = _cel(r, col["cofradia"], desescapar=True)
        resumen = _cel(r, col["resumen"], desescapar=True)
        anecdota = _cel(r, col["anecdota"], desescapar=True)
        drive_url = _cel(r, col["drive_url"])
        literal = _cel(r, col["literal"], desescapar=True)
        if (len(resumen) + len(anecdota) + len(literal)) < 60 and not drive_url:
            continue

        cof_key, cof_nom = la.clasificar_cofradia(cof_raw)
        arch_base = re.sub(r"^\d+-", "", la.limpiar_texto(arch))
        id_ent = "LIB_" + hashlib.md5(
            f"{arch_base}|{cof_key}".encode("utf-8"), usedforsecurity=False
        ).hexdigest()[:12]
        f_iso, anio = la.parsear_fecha_iso(fecha_s, fallback_archivo=arch)

        if id_ent in ya_en_cola:
            fila_c = ya_en_cola[id_ent]
            idx_c = fila_c - 2
            if 0 <= idx_c < len(rows_cola):
                if _cel(rows_cola[idx_c], 1) != str(fila_h):
                    updates.append({"range": f"'{TAB_COLA}'!B{fila_c}", "values": [[fila_h]]})
                prev_iso = _cel(rows_cola[idx_c], 3)
                mejora_fecha = (
                    f_iso != "9999-12-31"
                    and f_iso != prev_iso
                    and (
                        prev_iso in ("", "9999-12-31")
                        or (prev_iso.endswith("-01-01") and not f_iso.endswith("-01-01"))
                    )
                )
                if mejora_fecha:
                    updates.append(
                        {"range": f"'{TAB_COLA}'!D{fila_c}:E{fila_c}", "values": [[f_iso, anio]]}
                    )
            continue

        est_ini = "HECHO" if id_ent in ya_en_pags else "PENDIENTE"
        nuevas_cola.append(
            [id_ent, fila_h, arch, f_iso, anio, cof_key, cof_nom, periodico, drive_url, est_ini, 0, ""]
        )
        ya_en_cola[id_ent] = len(rows_cola) + len(nuevas_cola) + 1

    for i in range(0, len(updates), 100):
        _sheets_exec(
            sheets_svc.spreadsheets().values().batchUpdate(
                spreadsheetId=SHEET_ID,
                body={"valueInputOption": "RAW", "data": updates[i : i + 100]},
            )
        )
    if nuevas_cola:
        sheets_cli.append_filas_seguras(TAB_COLA, ESQUEMAS_LIBRO[TAB_COLA], nuevas_cola)
        print(f"   ✓ Sincronizadas {len(nuevas_cola)} ficha(s) de Hemeroteca -> {TAB_COLA}.")

    pendientes: list[dict[str, object]] = []
    for idx, rc in enumerate(_leer_rango(sheets_cli, TAB_COLA, "A2:L"), start=2):
        if len(rc) < 10:
            continue
        est_c = _cel(rc, 9).upper()
        reint_s = _cel(rc, 10)
        reint = int(reint_s) if reint_s.isdigit() else 0
        if est_c == "PENDIENTE" or (incluir_errores and est_c == "ERROR" and reint < MAX_REINTENTOS):
            fh_s = _cel(rc, 1)
            an_s = _cel(rc, 4)
            pendientes.append(
                {
                    "fila_cola": idx,
                    "id_entrada": _cel(rc, 0),
                    "fila_hem": int(fh_s) if fh_s.isdigit() else 0,
                    "archivo": _cel(rc, 2, desescapar=True),
                    "fecha_iso": _cel(rc, 3) or "9999-12-31",
                    "anio": int(an_s) if an_s.isdigit() else 0,
                    "cofradia_key": _cel(rc, 5),
                    "cofradia_nombre": _cel(rc, 6, desescapar=True),
                    "periodico": _cel(rc, 7, desescapar=True),
                    "drive_url": _cel(rc, 8),
                    "reintentos": reint,
                }
            )
    pendientes.sort(key=la.clave_orden_cronologico)
    return len(nuevas_cola), pendientes


def _json_lista(raw: str) -> list[object]:
    if not raw:
        return []
    try:
        data: object = json.loads(raw)
        return list(data) if isinstance(data, list) else []
    except Exception:
        return []


def _json_dict(raw: str) -> dict[str, object]:
    if not raw:
        return {}
    try:
        data: object = json.loads(raw)
        return {str(k): v for k, v in data.items()} if isinstance(data, dict) else {}
    except Exception:
        return {}


def _cargar_filas_paginas_ordenadas(
    sheets_cli: SheetsClienteSeguro,
) -> tuple[list[dict[str, object]], bool]:
    rows = _leer_rango(sheets_cli, TAB_PAGINAS, "A2:W")
    pags: list[dict[str, object]] = []
    necesita_guardar = False
    for r in rows:
        id_ent = _cel(r, 0)
        if not id_ent:
            continue
        citas = _json_lista(_cel(r, 9, desescapar=True))
        dk = _json_dict(_cel(r, 10, desescapar=True))
        fpar = _json_lista(_cel(r, 21, desescapar=True))

        arch = _cel(r, 14, desescapar=True)
        f_doc = _cel(r, 5, desescapar=True)
        f_iso = _cel(r, 4)
        an_s = _cel(r, 6)
        anio = int(an_s) if an_s.isdigit() else 0
        if (
            not re.match(r"^\d{4}-\d{2}-\d{2}$", f_iso)
            or f_iso.endswith("-01-01")
            or f_iso == "9999-12-31"
        ):
            f_fix, a_fix = la.parsear_fecha_iso(f_doc, fallback_archivo=arch)
            if f_fix != "9999-12-31" and f_fix != f_iso:
                f_iso, anio, necesita_guardar = f_fix, a_fix, True
        if anio == 0 and re.match(r"^(1\d{3}|20\d{2})-\d{2}-\d{2}$", f_iso):
            anio, necesita_guardar = int(f_iso[:4]), True

        per = _cel(r, 13, desescapar=True)
        der_raw = _cel(r, 22)
        der_calc = der_raw or ld.clasificar_derechos_entrada({"periodico": per, "anio": anio})
        if not der_raw:
            necesita_guardar = True

        ord_s = _cel(r, 3)
        ord_orig = int(ord_s) if ord_s.isdigit() else 0
        pags.append(
            {
                "id_entrada": id_ent,
                "cofradia_key": _cel(r, 1) or "otros",
                "cofradia_nombre": _cel(r, 2, desescapar=True),
                "orden_capitulo": ord_orig,
                "fecha_iso": f_iso or "9999-12-31",
                "fecha_doc": f_doc,
                "anio": anio,
                "titulo_pagina": _cel(r, 7, desescapar=True),
                "texto_libro": _cel(r, 8, desescapar=True),
                "citas_literales": citas,
                "datos_clave": dk,
                "recorte_drive_id": _cel(r, 11),
                "recorte_url": _cel(r, 12),
                "periodico": per,
                "archivo": arch,
                "ubicacion_plana": _cel(r, 15, desescapar=True),
                "original_drive_url": _cel(r, 16),
                "dictamen_juez": _cel(r, 17),
                "notas_juez": _cel(r, 18, desescapar=True),
                "estado_editorial": _cel(r, 19) or "BORRADOR",
                "actualizado_es": _cel(r, 20),
                "fuentes_paralelas": fpar,
                "derechos_uso": der_calc,
            }
        )

    ids_antes = [str(p["id_entrada"]) for p in pags]
    pags.sort(key=la.clave_orden_cronologico)
    if [str(p["id_entrada"]) for p in pags] != ids_antes:
        necesita_guardar = True

    cont_cap: dict[str, int] = {}
    for p in pags:
        ck = str(p["cofradia_key"])
        cont_cap[ck] = cont_cap.get(ck, 0) + 1
        if p["orden_capitulo"] != cont_cap[ck]:
            necesita_guardar = True
        p["orden_capitulo"] = cont_cap[ck]
    return pags, necesita_guardar


def _fusionar_y_guardar_paginas_ordenadas(
    sheets_svc,
    sheets_cli: SheetsClienteSeguro,
    nuevas_por_id: dict[str, dict[str, object]],
) -> list[dict[str, object]]:
    actuales, _ = _cargar_filas_paginas_ordenadas(sheets_cli)
    mapa: dict[str, dict[str, object]] = {str(p["id_entrada"]): p for p in actuales}
    mapa.update(nuevas_por_id)

    ordenadas = sorted(mapa.values(), key=la.clave_orden_cronologico)
    cont_cap: dict[str, int] = {}
    filas_out: list[list[str]] = []
    for p in ordenadas:
        ck = str(p["cofradia_key"])
        cont_cap[ck] = cont_cap.get(ck, 0) + 1
        p["orden_capitulo"] = cont_cap[ck]
        filas_out.append(
            _sanear_fila(
                [
                    p["id_entrada"],
                    p["cofradia_key"],
                    p["cofradia_nombre"],
                    p["orden_capitulo"],
                    p["fecha_iso"],
                    p["fecha_doc"],
                    p["anio"],
                    p["titulo_pagina"],
                    p["texto_libro"],
                    json.dumps(p["citas_literales"], ensure_ascii=False),
                    json.dumps(p["datos_clave"], ensure_ascii=False),
                    p["recorte_drive_id"],
                    p["recorte_url"],
                    p["periodico"],
                    p["archivo"],
                    p["ubicacion_plana"],
                    p["original_drive_url"],
                    p["dictamen_juez"],
                    p["notas_juez"],
                    p["estado_editorial"],
                    p["actualizado_es"],
                    json.dumps(p.get("fuentes_paralelas") or [], ensure_ascii=False),
                    p.get("derechos_uso") or "SOLO_CITA_TEXTO",
                ]
            )
        )

    existentes = _leer_rango(sheets_cli, TAB_PAGINAS, "A2:A")
    if filas_out:
        _sheets_exec(
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_PAGINAS}'!A2:W{len(filas_out) + 1}",
                valueInputOption="RAW",
                body={"values": filas_out},
            )
        )
    if len(existentes) > len(filas_out):
        _sheets_exec(
            sheets_svc.spreadsheets().values().clear(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_PAGINAS}'!A{len(filas_out) + 2}:W{len(existentes) + 1}",
            )
        )
    return ordenadas


def _cargar_fotos_validadas_meta(
    sheets_cli: SheetsClienteSeguro,
    cofradia_filtro: str = "",
) -> dict[str, list[dict[str, str]]]:
    por_entrada: dict[str, list[dict[str, str]]] = {}
    for r in _leer_rango(sheets_cli, TAB_FOTOS, "A2:N"):
        if len(r) < 10 or _cel(r, 8).upper() != "VALIDADA" or not _cel(r, 9) or not _cel(r, 1):
            continue
        if cofradia_filtro and _cel(r, 4) != cofradia_filtro:
            continue
        partes_pie = [
            x
            for x in (
                _cel(r, 5, desescapar=True),
                _cel(r, 6, desescapar=True),
                _cel(r, 7, desescapar=True),
            )
            if x
        ]
        pie = " • ".join(partes_pie) if partes_pie else _cel(r, 2, desescapar=True)
        por_entrada.setdefault(_cel(r, 9), []).append({"fid": _cel(r, 1), "pie": pie})
    return por_entrada


def _descargar_drive_rest_seguro(
    archivero: la.AgenteArchiveroRecortador,
    fid: str,
    token: str,
) -> tuple[str, bytes]:
    if not _RE_DRIVE_ID.match(fid):
        return fid, b""
    url = f"https://www.googleapis.com/drive/v3/files/{fid}?alt=media&supportsAllDrives=true"
    headers = {"Authorization": f"Bearer {token}"}
    for intento in range(3):
        try:
            with requests.get(
                url,
                headers=headers,
                timeout=28,
                allow_redirects=False,
                stream=True,
            ) as resp:
                if resp.status_code in (429, 500, 502, 503, 504) and intento < 2:
                    time.sleep(2 * (intento + 1))
                    continue
                if resp.status_code != 200:
                    return fid, b""
                ctype = resp.headers.get("content-type", "")
                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_content(chunk_size=65536):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_BYTES_RECURSO_DRIVE:
                        return fid, b""
                    chunks.append(chunk)
                data = b"".join(chunks)
                if archivero._es_binario_valido(data, ctype):
                    return fid, data
                return fid, b""
        except Exception:
            if intento < 2:
                time.sleep(1.5 * (intento + 1))
                continue
            return fid, b""
    return fid, b""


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
            if not _RE_DRIVE_ID.match(fid):
                continue
            data = archivero.descargar_original_bytes(fid)
            if data and len(data) <= MAX_BYTES_RECURSO_DRIVE:
                cache_mem[fid] = data
        return cache_mem

    token = ""
    try:
        if not creds.valid or not creds.token:
            creds.refresh(GoogleAuthRequest())
        token = str(creds.token or "")
    except Exception:
        token = ""
    if token:
        with ThreadPoolExecutor(max_workers=4) as ex:
            futuros = [
                ex.submit(_descargar_drive_rest_seguro, archivero, fid, token)
                for fid in pendientes
            ]
            for f in as_completed(futuros):
                try:
                    fid, data = f.result()
                    if data:
                        cache_mem[fid] = data
                except Exception as e:
                    print(f"   [libro_bot L738] {type(e).__name__}: {str(e)[:60]}")
    for fid in pendientes:
        if fid not in cache_mem and _RE_DRIVE_ID.match(fid):
            data = archivero.descargar_original_bytes(fid)
            if data and len(data) <= MAX_BYTES_RECURSO_DRIVE:
                cache_mem[fid] = data
    return cache_mem


def _descargar_recortes_y_fotos(
    archivero: la.AgenteArchiveroRecortador,
    pags: list[dict[str, object]],
    fotos_meta: dict[str, list[dict[str, str]]],
    cache_mem: dict[str, bytes],
    creds=None,
) -> tuple[dict[str, bytes], dict[str, list[dict[str, object]]]]:
    ids_nec: set[str] = set()
    mapa_rid: dict[str, str] = {}
    for p in pags:
        eid = str(p["id_entrada"])
        rid = str(p.get("recorte_drive_id") or "") or la.extraer_drive_id(
            str(p.get("recorte_url") or "")
        )
        if rid:
            mapa_rid[eid] = rid
            ids_nec.add(rid)
        for fm in fotos_meta.get(eid, []):
            if fm.get("fid"):
                ids_nec.add(fm["fid"])
    _descargar_en_paralelo(archivero, ids_nec, cache_mem, creds=creds)
    rec_map = {eid: cache_mem[rid] for eid, rid in mapa_rid.items() if rid in cache_mem}
    fots_bytes: dict[str, list[dict[str, object]]] = {}
    for eid, fl in fotos_meta.items():
        lst: list[dict[str, object]] = [
            {"bytes": cache_mem[fm["fid"]], "pie": fm["pie"]}
            for fm in fl
            if fm.get("fid") in cache_mem
        ]
        if lst:
            fots_bytes[eid] = lst
    return rec_map, fots_bytes


def _subir_archivo_con_respaldo(
    archivero: la.AgenteArchiveroRecortador,
    ruta_local: str,
    nombre_drive: str,
    mime_type: str,
    reemplazar_file_id: str = "",
) -> tuple[str, str]:
    p = Path(ruta_local)
    if not p.is_file():
        return "", ""
    data = p.read_bytes()
    fid, url = archivero.subir_archivo_drive(
        data,
        nombre_drive,
        mime_type,
        folder_id=LIBRO_DRIVE_FOLDER_ID,
        reemplazar_file_id=reemplazar_file_id,
    )
    if url:
        return fid, url

    url_res, metodo = subir_archivo_drive_seguro(
        p,
        nombre_drive,
        mime_type=mime_type,
        folder_id=LIBRO_DRIVE_FOLDER_ID,
        drive_upload_url=DRIVE_UPLOAD_URL,
        webapp_secret=WEBAPP_SECRET,
    )
    if url_res:
        print(f"   ✓ Respaldo Drive completado vía {metodo}: {nombre_drive}")
        return la.extraer_drive_id(url_res), url_res
    return "", ""


def _hash_capitulo_real(
    p_cof: list[dict[str, object]],
    fotos_meta: dict[str, list[dict[str, str]]],
) -> str:
    partes: list[str] = []
    for p in sorted(p_cof, key=la.clave_orden_cronologico):
        eid = str(p["id_entrada"])
        fids = sorted(fm["fid"] for fm in fotos_meta.get(eid, []))
        t_h = hashlib.md5(
            f"{p.get('titulo_pagina', '')}|{p.get('texto_libro', '')}".encode("utf-8"),
            usedforsecurity=False,
        ).hexdigest()[:6]
        partes.append(
            f"{eid}:{p['orden_capitulo']}:{p['fecha_iso']}:{p['estado_editorial']}:"
            f"{p.get('recorte_drive_id', '')}:{t_h}:{','.join(fids)}"
        )
    return hashlib.md5("|".join(partes).encode("utf-8"), usedforsecurity=False).hexdigest()[:12]


def _cargar_progreso_previo(sheets_cli: SheetsClienteSeguro) -> dict[str, list[str]]:
    return {_cel(r, 0): r for r in _leer_rango(sheets_cli, TAB_PROGRESO, "A2:K") if _cel(r, 0)}


def _actualizar_progreso_sheet(
    sheets_cli: SheetsClienteSeguro,
    paginas: list[dict[str, object]],
    fotos_meta: dict[str, list[dict[str, str]]],
    prev_map: dict[str, list[str]],
    pdfs_subidos: dict[str, tuple[str, str]],
    tomo_info: tuple[str, str] | None = None,
    html_url: str = "",
) -> None:
    ahora_es = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")
    filas: list[list[object]] = []
    for ck, cnom in la.ORDEN_COFRADIAS:
        p_cof = [
            p
            for p in paginas
            if p["cofradia_key"] == ck and p["estado_editorial"] != "DESCARTADA_LIBRO"
        ]
        pr = prev_map.get(ck, [])
        pdf_u, pdf_id = pdfs_subidos.get(ck, (_cel(pr, 6), _cel(pr, 7)))
        comp_es = ahora_es if ck in pdfs_subidos else _cel(pr, 8)
        h_cap = _hash_capitulo_real(p_cof, fotos_meta) if p_cof else ""
        if p_cof and not pdf_u and ck not in pdfs_subidos:
            h_cap = _cel(pr, 9)
        filas.append(
            [
                ck,
                cnom,
                len(p_cof),
                sum(1 for p in p_cof if p["estado_editorial"] == "APROBADA"),
                sum(1 for p in p_cof if p["estado_editorial"] == "BORRADOR"),
                sum(1 for p in p_cof if p["estado_editorial"] == "REVISAR_PERTENENCIA"),
                pdf_u,
                pdf_id,
                comp_es,
                h_cap,
                _cel(pr, 10),
            ]
        )

    pr_t = prev_map.get("__TOMO_GLOBAL__", [])
    t_url, t_id = tomo_info if tomo_info else (_cel(pr_t, 6), _cel(pr_t, 7))
    t_comp = ahora_es if tomo_info else _cel(pr_t, 8)
    tot_vivas = [p for p in paginas if p["estado_editorial"] != "DESCARTADA_LIBRO"]
    h_global = hashlib.md5(
        "|".join(
            _hash_capitulo_real(
                [p for p in tot_vivas if p["cofradia_key"] == ck],
                fotos_meta,
            )
            for ck, _ in la.ORDEN_COFRADIAS
        ).encode("utf-8"),
        usedforsecurity=False,
    ).hexdigest()[:12]
    filas.append(
        [
            "__TOMO_GLOBAL__",
            "TOMO GLOBAL COMPLETO",
            len(tot_vivas),
            sum(1 for p in tot_vivas if p["estado_editorial"] == "APROBADA"),
            sum(1 for p in tot_vivas if p["estado_editorial"] == "BORRADOR"),
            sum(1 for p in tot_vivas if p["estado_editorial"] == "REVISAR_PERTENENCIA"),
            t_url,
            t_id,
            t_comp,
            h_global,
            html_url or _cel(pr_t, 10),
        ]
    )
    sheets_cli.upsert_por_clave(TAB_PROGRESO, ESQUEMAS_LIBRO[TAB_PROGRESO], filas, col_clave=0)


def _construir_indice_hemeroteca(
    rows_hem: list[list[str]],
) -> tuple[dict[tuple[str, str], tuple[int, list[str]]], dict[str, tuple[int, list[str]]], dict[str, int]]:
    col_h = _mapear_columnas_hem(rows_hem[0]) if rows_hem else _mapear_columnas_hem([])
    por_par: dict[tuple[str, str], tuple[int, list[str]]] = {}
    por_arch: dict[str, tuple[int, list[str]]] = {}
    for fh, rh in enumerate(rows_hem[1:], start=2):
        arch_r = _cel(rh, col_h["archivo"], desescapar=True)
        if not arch_r:
            continue
        arch_b = re.sub(r"^\d+-", "", la.limpiar_texto(arch_r))
        ck_h, _ = la.clasificar_cofradia(_cel(rh, col_h["cofradia"], desescapar=True))
        por_par[(arch_b, ck_h)] = (fh, rh)
        por_arch.setdefault(arch_b, (fh, rh))
    return por_par, por_arch, col_h


def _cargar_marketing_map(sheets_cli: SheetsClienteSeguro) -> dict[str, dict[str, object]]:
    out: dict[str, dict[str, object]] = {}
    for r in _leer_rango(sheets_cli, TAB_MARKETING, "A2:J"):
        alcance = _cel(r, 0)
        if not alcance:
            continue
        bul = _json_lista(_cel(r, 3, desescapar=True))
        out[alcance] = {
            "titulo": _cel(r, 1, desescapar=True),
            "subtitulo": _cel(r, 8, desescapar=True),
            "sinopsis": _cel(r, 2, desescapar=True),
            "bullets": [str(x) for x in bul],
        }
    return out


def _buscar_imagenes_collage_drive(
    drive_svc,
    sheets_cli: SheetsClienteSeguro,
    archivero: la.AgenteArchiveroRecortador,
    cofradia_key: str = "",
    origen: str = "ambas",
    max_imgs: int = 45,
    creds=None,
) -> list[bytes]:
    ids: list[str] = []
    if origen in ("ambas", "historias_ig"):
        try:
            res_f = drive_svc.files().list(
                q="name = 'HISTORIAS_IG' and mimeType = 'application/vnd.google-apps.folder' and trashed = false",
                fields="files(id)",
                pageSize=5,
                includeItemsFromAllDrives=True,
                supportsAllDrives=True,
            ).execute()
            for carp in res_f.get("files", []):
                pt: str | None = None
                while len(ids) < max_imgs:
                    res_i = drive_svc.files().list(
                        q=f"'{carp['id']}' in parents and trashed = false",
                        fields="nextPageToken, files(id, name, mimeType)",
                        pageSize=60,
                        pageToken=pt,
                        includeItemsFromAllDrives=True,
                        supportsAllDrives=True,
                    ).execute()
                    for f in res_i.get("files", []):
                        nm = str(f.get("name") or "").lower()
                        mm = str(f.get("mimeType") or "").lower()
                        fid = str(f.get("id") or "")
                        if (
                            ("image" in mm or nm.endswith((".jpg", ".jpeg", ".png", ".webp")))
                            and _RE_DRIVE_ID.match(fid)
                            and fid not in ids
                        ):
                            ids.append(fid)
                            if len(ids) >= max_imgs:
                                break
                    pt = res_i.get("nextPageToken")
                    if not pt:
                        break
        except Exception as e_st:
            print(f"   ⚠️ Aviso buscando HISTORIAS_IG: {redactar_secretos(str(e_st))}")

    if origen in ("ambas", "fototeca") and len(ids) < max_imgs:
        for r in _leer_rango(sheets_cli, TAB_FOTOS, "A2:N"):
            if len(ids) >= max_imgs:
                break
            fid = _cel(r, 1)
            if _cel(r, 8).upper() == "RECHAZADA" or not _RE_DRIVE_ID.match(fid):
                continue
            if cofradia_key and _cel(r, 4) not in (cofradia_key, "otros"):
                continue
            if fid not in ids:
                ids.append(fid)

    if not ids:
        return []
    cache_c: dict[str, bytes] = {}
    _descargar_en_paralelo(archivero, set(ids), cache_c, creds=creds)
    return [cache_c[fid] for fid in ids if fid in cache_c]


def _inspeccionar_pdf_preflight(pdf_path: str) -> dict[str, object]:
    """Pre-flight independiente PyMuPDF (verifica existencia, páginas no vacías y tamaño)."""
    if not os.path.isfile(pdf_path):
        return {"ok": False, "error": "archivo_inexistente", "bytes": 0, "paginas": 0, "paginas_blancas": []}
    tam = os.path.getsize(pdf_path)
    if tam < 1024:
        return {"ok": False, "error": "archivo_demasiado_pequeno", "bytes": tam, "paginas": 0, "paginas_blancas": []}
    doc = None
    try:
        doc = pymupdf.open(pdf_path)
        n_pags = int(doc.page_count)
        blancas: list[int] = []
        for idx in range(n_pags):
            pag = doc[idx]
            tiene_texto = bool((pag.get_text("text") or "").strip())
            tiene_img = bool(pag.get_images())
            dibujos = pag.get_drawings()
            if not tiene_texto and not tiene_img and len(dibujos) <= 1:
                blancas.append(idx + 1)
        ok = n_pags > 0 and len(blancas) == 0
        return {
            "ok": ok,
            "error": "" if ok else ("sin_paginas" if n_pags == 0 else "paginas_en_blanco"),
            "bytes": tam,
            "paginas": n_pags,
            "paginas_blancas": blancas,
        }
    except Exception as e:
        return {
            "ok": False,
            "error": redactar_secretos(str(e))[:180],
            "bytes": tam,
            "paginas": 0,
            "paginas_blancas": [],
        }
    finally:
        if doc is not None:
            doc.close()


def _guardar_reporte_preflight(informe: dict[str, object]) -> None:
    ruta = _ruta_salida_segura("preflight_libro.json")
    Path(ruta).write_text(json.dumps(informe, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    t0 = time.time()
    os.makedirs(OUT_ARTIFACTS_DIR, exist_ok=True)
    perfil_pdf = "final" if MODO_LIBRO == "compilar_final" else "borrador"
    motor_pdf = (
        "Typst"
        if (lmp is not lmp_pdf and importlib.util.find_spec("typst") is not None)
        else "PyMuPDF"
    )

    print("==========================================================")
    print("  LIBRO HISTORIA SEMANA SANTA DE MURCIA (v4.3 Editorial)")
    print(
        f"  Modo: {MODO_LIBRO} | Cofradía: {COFRADIA_OBJETIVO or 'Todas'} | "
        f"MaxDocs: {MAX_DOCS_TURNO} | Motor: {motor_pdf} | B&N: {SOLO_BN}"
    )
    print("==========================================================")

    if MODO_LIBRO not in MODOS_VALIDOS:
        print(f"   ❌ MODO_LIBRO no reconocido: {MODO_LIBRO!r}")
        return 1
    if not SHEET_ID or not SA_KEY_RAW:
        print("   ❌ Faltan SHEET_ID o GCP_SA_KEY en el entorno.")
        return 1

    try:
        sa_json = json.loads(SA_KEY_RAW)
    except Exception:
        print("   ❌ GCP_SA_KEY no es JSON válido.")
        return 1

    creds = service_account.Credentials.from_service_account_info(
        sa_json,
        scopes=[
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive.readonly",
        ],
    )
    sheets_svc = build("sheets", "v4", credentials=creds, cache_discovery=False)
    drive_svc = build("drive", "v3", credentials=creds, cache_discovery=False)
    sheets_cli = SheetsClienteSeguro(sheets_svc, SHEET_ID)

    asegurar_pestanas_libro(sheets_cli)
    _rescatar_cola_huerfanas(sheets_svc, sheets_cli)

    archivero = la.AgenteArchiveroRecortador(
        drive_svc=drive_svc,
        drive_upload_url=DRIVE_UPLOAD_URL,
        webapp_secret=WEBAPP_SECRET,
    )
    doc_fotos = la.AgenteDocumentalistaFotos(drive_svc=drive_svc, archivero=archivero)
    cronista = la.AgenteCronistaLibro()
    juez = la.AgenteJuezLibro()
    memoria_humana = _cargar_memoria_humana(sheets_cli)
    prev_progreso = _cargar_progreso_previo(sheets_cli)

    paginas, orden_reparado = _cargar_filas_paginas_ordenadas(sheets_cli)
    if orden_reparado and paginas:
        print("   🔄 Reparando orden cronológico / derechos en Libro_Paginas...")
        paginas = _fusionar_y_guardar_paginas_ordenadas(sheets_svc, sheets_cli, {})

    vid_stats = _resumen_videoteca(sheets_cli)
    print(
        f"   🎬 Videoteca cruzable: {vid_stats['videoteca_indice_sqlite']} en SQLite "
        f"| {vid_stats['videoteca_clips_sheet']} en pestaña {TAB_VIDEOTECA_CLIPS}"
    )

    cache_bytes: dict[str, bytes] = {}
    cof_tocadas: set[str] = set()
    errores_criticos: list[str] = []
    caps_preflight: dict[str, object] = {}
    preflight_reporte: dict[str, object] = {
        "modo": MODO_LIBRO,
        "perfil": perfil_pdf,
        "motor": motor_pdf,
        "solo_bn": SOLO_BN,
        "videoteca": vid_stats,
        "timestamp_es": datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M"),
        "lagunas_detectadas": 0,
        "reconciliacion_paralelas": None,
        "capitulos": caps_preflight,
        "tomo": None,
        "cubierta": None,
        "errores_criticos": errores_criticos,
    }

    # 1. Indexar fotos nuevas
    if MODO_LIBRO in ("goteo", "indexar_fotos"):
        try:
            fotos_rows = _leer_rango(sheets_cli, TAB_FOTOS, "A2:N")
            ids_f_ya = {_cel(r, 1) for r in fotos_rows if _cel(r, 1)}
            md5_f_ya = {_cel(r, 11) for r in fotos_rows if _cel(r, 11)}
            nuevas_f = doc_fotos.listar_y_clasificar_nuevas(
                FOTOTECA_FOLDER_ID,
                ids_f_ya,
                md5_ya_indexados=md5_f_ya,
                paginas_ref=paginas,
                max_vision_nuevas=4,
                max_nuevas_turno=25,
            )
            if nuevas_f:
                filas_f: list[list[object]] = [list(r) + ["SOLO_CITA_TEXTO"] for r in nuevas_f]
                sheets_cli.append_filas_seguras(TAB_FOTOS, ESQUEMAS_LIBRO[TAB_FOTOS], filas_f)
                print(f"   ✓ Indexadas {len(nuevas_f)} foto(s) nueva(s) en '{TAB_FOTOS}'.")
        except Exception as e_fot:
            print(f"   ⚠️ Aviso FOTOTECA: {redactar_secretos(str(e_fot))}")
        if MODO_LIBRO == "indexar_fotos":
            return 0

    # 1B. Buscador de lagunas por cofradía y década (BVPH, BNE, AMM Pandora4, Digitum UM, OpenAlex)
    if MODO_LIBRO == "buscar_lagunas":
        buscador = la.AgenteBuscadorLagunasSemanaSanta()
        lagunas = buscador.detectar_lagunas_por_cofradia_decada(
            paginas,
            cofradia_filtro=COFRADIA_OBJETIVO,
        )
        max_s = max(60.0, float(MAX_SEGUNDOS_TURNO) - 90.0)
        lagunas = buscador.ejecutar_sondeo_lagunas(
            lagunas,
            max_lagunas=14,
            max_segundos=min(220.0, max_s),
        )
        filas_lag: list[list[object]] = [
            [
                lg["id_laguna"], lg["cofradia_key"], lg["cofradia_nombre"],
                lg["decada"], lg["anio_ini"], lg["anio_fin"],
                lg["docs_actuales"], lg["prioridad"], lg["query"],
                lg["url_bvph"], lg["url_bne"], lg["url_amm"],
                lg["url_digitum"], lg["url_openalex"], lg["hallazgos_json"],
                lg["estado"], lg["actualizado_es"],
            ]
            for lg in lagunas
        ]
        if filas_lag:
            sheets_cli.upsert_por_clave(TAB_LAGUNAS, ESQUEMAS_LIBRO[TAB_LAGUNAS], filas_lag, col_clave=0)
        Path(_ruta_salida_segura("lagunas_libro1.json")).write_text(
            json.dumps(lagunas, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        preflight_reporte["lagunas_detectadas"] = len(lagunas)
        _guardar_reporte_preflight(preflight_reporte)
        print(f"   ✓ Lagunas Libro 1: {len(lagunas)} rutas guardadas en '{TAB_LAGUNAS}'.")
        return 0

    # 1C. Reconciliador de noticias paralelas (La Verdad vs El Tiempo vs Línea)
    if MODO_LIBRO in ("reconciliar_paralelas", "compilar_final"):
        reconciliador = la.AgenteReconciliadorFuentesParalelas()
        grupos = reconciliador.agrupar_noticias_paralelas(paginas, max_dias=3)
        if COFRADIA_OBJETIVO:
            ck_obj_r, _ = la.clasificar_cofradia(COFRADIA_OBJETIVO)
            grupos = [g for g in grupos if str(g[0].get("cofradia_key") or "") == ck_obj_r]
        ahora_r = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")
        resultados_r: list[dict[str, object]] = []
        usar_ia_r = MODO_LIBRO == "reconciliar_paralelas"
        for grp in grupos:
            if usar_ia_r and (time.time() - t0) > (MAX_SEGUNDOS_TURNO - 90):
                break
            resultados_r.append(reconciliador.reconciliar_grupo(grp, usar_ia=usar_ia_r))
        filas_rec: list[list[object]] = [
            [
                res["id_grupo"], res["cofradia_key"], res["cofradia_nombre"],
                res["fecha_ref"], ", ".join(str(x) for x in res["periodicos"]) if isinstance(res["periodicos"], list) else "",
                ", ".join(str(x) for x in res["ids_entrada"]) if isinstance(res["ids_entrada"], list) else "",
                res["dictamen"], res["consenso_editorial"],
                json.dumps(res["divergencias"], ensure_ascii=False),
                json.dumps(res["discrepancias_deterministas"], ensure_ascii=False),
                res["proveedor"], ahora_r,
            ]
            for res in resultados_r
        ]
        if filas_rec:
            sheets_cli.upsert_por_clave(TAB_RECONC, ESQUEMAS_LIBRO[TAB_RECONC], filas_rec, col_clave=0)
        Path(_ruta_salida_segura("reconciliacion_libro1.json")).write_text(
            json.dumps(resultados_r, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        n_div = sum(1 for r_it in resultados_r if str(r_it.get("dictamen")) != "CONSENSO")
        preflight_reporte["reconciliacion_paralelas"] = {
            "grupos": len(resultados_r),
            "con_divergencias": n_div,
        }
        print(
            f"   ✓ Reconciliador fuentes paralelas: {len(resultados_r)} grupo(s) "
            f"| divergencias={n_div} -> '{TAB_RECONC}'."
        )
        if MODO_LIBRO == "reconciliar_paralelas":
            _guardar_reporte_preflight(preflight_reporte)
            return 0

    # 2. Goteo incremental / reintentar errores
    if MODO_LIBRO in ("goteo", "reintentar_errores"):
        _, pendientes = sincronizar_hemeroteca_a_cola(
            sheets_svc,
            sheets_cli,
            incluir_errores=(MODO_LIBRO == "reintentar_errores"),
        )
        if COFRADIA_OBJETIVO:
            ck_obj, _ = la.clasificar_cofradia(COFRADIA_OBJETIVO)
            pendientes = [p for p in pendientes if p["cofradia_key"] == ck_obj]
        rows_hem = _leer_rango(sheets_cli, TAB_HEM, "A1:M")
        col_h = _mapear_columnas_hem(rows_hem[0]) if rows_hem else _mapear_columnas_hem([])

        hechos = 0
        for item in pendientes[:MAX_DOCS_TURNO]:
            if (time.time() - t0) > (MAX_SEGUNDOS_TURNO - 120):
                break
            fh = int(str(item["fila_hem"]))
            fila_cola = int(str(item["fila_cola"]))
            if fh < 2 or fh > len(rows_hem):
                continue
            r_h = rows_hem[fh - 1]
            resumen = _cel(r_h, col_h["resumen"], desescapar=True)
            anecdota = _cel(r_h, col_h["anecdota"], desescapar=True)
            ubic = _cel(r_h, col_h["ubicacion"], desescapar=True)
            literal = _cel(r_h, col_h["literal"], desescapar=True)
            fecha_raw = _cel(r_h, col_h["fecha"], desescapar=True)
            archivo_item = str(item["archivo"])
            id_item = str(item["id_entrada"])
            ck_item = str(item["cofradia_key"])
            cnom_item = str(item["cofradia_nombre"])
            per_item = str(item["periodico"])
            url_item = str(item["drive_url"])
            reint_item = int(str(item["reintentos"]))

            f_iso, anio = la.parsear_fecha_iso(fecha_raw, fallback_archivo=archivo_item)
            meta_raw = _cel(r_h, col_h["meta_json"], desescapar=True)
            jm = _json_dict(meta_raw) if meta_raw.startswith("{") else {}
            caja_raw = jm.get("caja_recorte_norm")
            caja_norm = caja_raw if isinstance(caja_raw, list) else None

            _sheets_exec(
                sheets_svc.spreadsheets().values().update(
                    spreadsheetId=SHEET_ID,
                    range=f"'{TAB_COLA}'!J{fila_cola}",
                    valueInputOption="RAW",
                    body={"values": [["EN_PROCESO"]]},
                )
            )
            print(f"\n-> [LIBRO {hechos + 1}/{MAX_DOCS_TURNO}] {cnom_item} | {archivo_item} ({f_iso})")
            try:
                raw_b = archivero.descargar_original_bytes(url_item)
                rec_b, txt_pdf = archivero.procesar_recorte(
                    raw_b,
                    ubicacion=ubic,
                    caja_norm=caja_norm,
                    citas_obj=re.findall(r"«([^»]{10,120})»", literal)[:3],
                )
                rec_id, rec_url = (
                    archivero.subir_archivo_drive(
                        rec_b,
                        f"REC_{_nombre_slug_seguro(id_item)}.jpg",
                        "image/jpeg",
                        folder_id=LIBRO_DRIVE_FOLDER_ID,
                    )
                    if rec_b
                    else ("", "")
                )
                if rec_id:
                    cache_bytes[rec_id] = rec_b

                fuente_txt = "\n\n".join(
                    filter(
                        None,
                        [
                            f"RESUMEN FICHA: {resumen}" if resumen else "",
                            f"ANÉCDOTA FICHA: {anecdota}" if anecdota else "",
                            f"TRANSCRIPCIÓN LITERAL:\n{literal}"
                            if literal
                            else (f"TEXTO PDF:\n{txt_pdf}" if txt_pdf else ""),
                        ],
                    )
                )
                doc_ctx: dict[str, object] = {
                    "cofradia_key": ck_item,
                    "cofradia_nombre": cnom_item,
                    "fecha": fecha_raw,
                    "resumen": resumen,
                    "anecdota": anecdota,
                }
                borrador = cronista.redactar_pagina(
                    doc_ctx,
                    fuente_txt,
                    img_bytes=rec_b,
                    memoria_humana=la.filtrar_memoria_humana(
                        memoria_humana,
                        cnom_item,
                        per_item,
                        ("EDICION_LAMINA", "DESCARTE_LIBRO", "RECLASIFICACION_COFRADIA"),
                    ),
                )
                dictamen = juez.auditar_pagina(
                    doc_ctx,
                    borrador,
                    fuente_txt,
                    img_bytes=rec_b,
                    memoria_humana=la.filtrar_memoria_humana(
                        memoria_humana,
                        cnom_item,
                        per_item,
                        ("FALSO_POSITIVO_RIGOR", "RECLASIFICACION_COFRADIA", "DESCARTE_LIBRO"),
                    ),
                )

                raw_dk = borrador.get("datos_clave")
                dk_fin: dict[str, object] = dict(raw_dk) if isinstance(raw_dk, dict) else {}
                dk_fin["_v3"] = 1
                est_ed = (
                    "REVISAR_PERTENENCIA"
                    if not dictamen.get("cofradia_clara", True)
                    else "BORRADOR"
                )
                nueva_pag: dict[str, object] = {
                    "id_entrada": id_item,
                    "cofradia_key": ck_item,
                    "cofradia_nombre": cnom_item,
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
                    "periodico": per_item,
                    "archivo": archivo_item,
                    "ubicacion_plana": ubic,
                    "original_drive_url": url_item,
                    "dictamen_juez": dictamen["dictamen"],
                    "notas_juez": dictamen["notas"],
                    "estado_editorial": est_ed,
                    "actualizado_es": datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M"),
                    "fuentes_paralelas": [],
                    "derechos_uso": ld.clasificar_derechos_entrada(
                        {"periodico": per_item, "anio": anio}
                    ),
                }
                par = la.detectar_fuente_paralela(
                    nueva_pag,
                    [p for p in paginas if p["cofradia_key"] == ck_item],
                )
                if par:
                    nueva_pag["fuentes_paralelas"] = [par]
                    notas_prev = str(nueva_pag["notas_juez"] or "")
                    nueva_pag["notas_juez"] = (
                        notas_prev
                        + f" | Posible fuente paralela: {par['periodico']} ({par['fecha_doc']}, sim {par['similitud']})"
                    ).strip(" |")[:450]

                paginas = _fusionar_y_guardar_paginas_ordenadas(
                    sheets_svc, sheets_cli, {id_item: nueva_pag}
                )
                cof_tocadas.add(ck_item)
                hechos += 1
                est_cola = "REVISAR_PERTENENCIA" if est_ed == "REVISAR_PERTENENCIA" else "HECHO"
                _sheets_exec(
                    sheets_svc.spreadsheets().values().update(
                        spreadsheetId=SHEET_ID,
                        range=f"'{TAB_COLA}'!J{fila_cola}:L{fila_cola}",
                        valueInputOption="RAW",
                        body={"values": [[est_cola, reint_item, ""]]},
                    )
                )
            except Exception as e_doc:
                reint_n = reint_item + 1
                msg_err = redactar_secretos(str(e_doc))[:220]
                print(f"   ❌ Error en {id_item}: {msg_err}")
                _sheets_exec(
                    sheets_svc.spreadsheets().values().update(
                        spreadsheetId=SHEET_ID,
                        range=f"'{TAB_COLA}'!J{fila_cola}:L{fila_cola}",
                        valueInputOption="RAW",
                        body={"values": [_sanear_fila(["ERROR", reint_n, msg_err])]},
                    )
                )

    # 2B. Modo rehacer_recortes
    if MODO_LIBRO == "rehacer_recortes":
        por_par, por_arch, col_h = _construir_indice_hemeroteca(
            _leer_rango(sheets_cli, TAB_HEM, "A1:M")
        )
        ck_filtro = la.clasificar_cofradia(COFRADIA_OBJETIVO)[0] if COFRADIA_OBJETIVO else ""
        rehechos = 0
        mod_lote: dict[str, dict[str, object]] = {}
        for p in paginas:
            if (time.time() - t0) > (MAX_SEGUNDOS_TURNO - 130):
                break
            if p["estado_editorial"] == "DESCARTADA_LIBRO" or (
                ck_filtro and p["cofradia_key"] != ck_filtro
            ):
                continue
            old_rid = str(p.get("recorte_drive_id") or "") or la.extraer_drive_id(
                str(p.get("recorte_url") or "")
            )
            old_es_auto_rec = False
            if old_rid and _RE_DRIVE_ID.match(old_rid):
                try:
                    nom_old = str(
                        drive_svc.files()
                        .get(fileId=old_rid, fields="name", supportsAllDrives=True)
                        .execute()
                        .get("name")
                        or ""
                    )
                    if nom_old.startswith("REC_MAN_"):
                        continue
                    old_es_auto_rec = nom_old.startswith("REC_")
                except Exception as e:
                    print(f"   [libro_bot L1462] {type(e).__name__}: {str(e)[:60]}")
            raw_b = archivero.descargar_original_bytes(str(p.get("original_drive_url") or ""))
            if not raw_b:
                continue
            arch_b = re.sub(r"^\d+-", "", la.limpiar_texto(str(p.get("archivo") or "")))
            _, rh = por_par.get((arch_b, str(p["cofradia_key"]))) or por_arch.get(arch_b) or (0, [])
            meta_h = _cel(rh, col_h["meta_json"], desescapar=True) if rh else ""
            jm_h = _json_dict(meta_h) if meta_h.startswith("{") else {}
            caja_h_raw = jm_h.get("caja_recorte_norm")
            caja_h = caja_h_raw if isinstance(caja_h_raw, list) else None
            lit_h = _cel(rh, col_h["literal"], desescapar=True) if rh else ""
            citas_h = re.findall(r"«([^»]{10,120})»", lit_h)[:3]
            rec_b, _ = archivero.procesar_recorte(
                raw_b,
                ubicacion=str(p.get("ubicacion_plana") or ""),
                caja_norm=caja_h,
                citas_obj=citas_h,
            )
            if not rec_b:
                continue
            eid = str(p["id_entrada"])
            new_id, new_url = archivero.subir_archivo_drive(
                rec_b,
                f"REC_{_nombre_slug_seguro(eid)}.jpg",
                "image/jpeg",
                folder_id=LIBRO_DRIVE_FOLDER_ID,
                reemplazar_file_id=(old_rid if old_es_auto_rec else ""),
            )
            if new_id:
                p["recorte_drive_id"] = new_id
                p["recorte_url"] = new_url
                p["actualizado_es"] = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")
                cache_bytes[new_id] = rec_b
                mod_lote[eid] = p
                cof_tocadas.add(str(p["cofradia_key"]))
                rehechos += 1
                if len(mod_lote) >= 10:
                    paginas = _fusionar_y_guardar_paginas_ordenadas(
                        sheets_svc, sheets_cli, mod_lote
                    )
                    mod_lote = {}
                    gc.collect()
        if mod_lote:
            paginas = _fusionar_y_guardar_paginas_ordenadas(sheets_svc, sheets_cli, mod_lote)
        print(f"   ✓ Recortes regenerados: {rehechos}")

    # 2C. Modo enriquecer_borradores
    if MODO_LIBRO == "enriquecer_borradores":
        por_par, por_arch, col_h = _construir_indice_hemeroteca(
            _leer_rango(sheets_cli, TAB_HEM, "A1:M")
        )
        ck_filtro = la.clasificar_cofradia(COFRADIA_OBJETIVO)[0] if COFRADIA_OBJETIVO else ""

        def _es_pendiente_enriquecer(pag: dict[str, object]) -> bool:
            dk_p = pag.get("datos_clave")
            v3 = dk_p.get("_v3") if isinstance(dk_p, dict) else 0
            return (
                pag["estado_editorial"] != "DESCARTADA_LIBRO"
                and (not ck_filtro or pag["cofradia_key"] == ck_filtro)
                and v3 != 1
            )

        objetivos = [p for p in paginas if _es_pendiente_enriquecer(p)]
        objetivos.sort(
            key=lambda x: (
                0
                if isinstance(x.get("datos_clave"), dict) and x["datos_clave"].get("_foco_cofradia")
                else 1,
                la.clave_orden_cronologico(x),
            )
        )
        print(f"   🔎 Pendientes de enriquecer: {len(objetivos)} | Lote turno: {MAX_DOCS_TURNO}")
        for p in objetivos[:MAX_DOCS_TURNO]:
            if (time.time() - t0) > (MAX_SEGUNDOS_TURNO - 130):
                break
            arch_b = re.sub(r"^\d+-", "", la.limpiar_texto(str(p.get("archivo") or "")))
            _, rh = por_par.get((arch_b, str(p["cofradia_key"]))) or por_arch.get(arch_b) or (0, [])
            resumen = _cel(rh, col_h["resumen"], desescapar=True) if rh else ""
            anecdota = _cel(rh, col_h["anecdota"], desescapar=True) if rh else ""
            ubic = _cel(rh, col_h["ubicacion"], desescapar=True) if rh else str(p.get("ubicacion_plana") or "")
            literal = _cel(rh, col_h["literal"], desescapar=True) if rh else ""
            fecha_raw = _cel(rh, col_h["fecha"], desescapar=True) if rh else str(p.get("fecha_doc") or "")
            dk_act = p.get("datos_clave") if isinstance(p.get("datos_clave"), dict) else {}
            foco_exc = str(dk_act.get("_foco_cofradia") or "").strip()

            eid = str(p["id_entrada"])
            rec_id = str(p.get("recorte_drive_id") or "") or la.extraer_drive_id(
                str(p.get("recorte_url") or "")
            )
            rec_url = str(p.get("recorte_url") or "")
            rec_b = archivero.descargar_original_bytes(rec_id) if rec_id else b""
            txt_pdf = ""
            orig_url = str(p.get("original_drive_url") or "")
            if not rec_b and orig_url:
                raw_b = archivero.descargar_original_bytes(orig_url)
                if raw_b:
                    meta_h = _cel(rh, col_h["meta_json"], desescapar=True) if rh else ""
                    jm_h = _json_dict(meta_h) if meta_h.startswith("{") else {}
                    caja_h_raw = jm_h.get("caja_recorte_norm")
                    caja_h = None if foco_exc else (caja_h_raw if isinstance(caja_h_raw, list) else None)
                    rec_b, txt_pdf = archivero.procesar_recorte(
                        raw_b,
                        ubicacion=ubic,
                        caja_norm=caja_h,
                        citas_obj=re.findall(r"«([^»]{10,120})»", literal)[:3],
                    )
                    if rec_b:
                        rec_id, rec_url = archivero.subir_archivo_drive(
                            rec_b,
                            f"REC_{_nombre_slug_seguro(eid)}.jpg",
                            "image/jpeg",
                            folder_id=LIBRO_DRIVE_FOLDER_ID,
                        )
            elif not literal and orig_url:
                raw_b = archivero.descargar_original_bytes(orig_url)
                if raw_b and raw_b.startswith(b"%PDF-"):
                    _, txt_pdf = archivero.procesar_recorte(raw_b, ubicacion=ubic)

            if rec_id and rec_b:
                cache_bytes[rec_id] = rec_b
            fuente_txt = "\n\n".join(
                filter(
                    None,
                    [
                        f"RESUMEN FICHA: {resumen}" if resumen and not foco_exc else "",
                        f"ANÉCDOTA FICHA: {anecdota}" if anecdota and not foco_exc else "",
                        f"TRANSCRIPCIÓN LITERAL:\n{literal}"
                        if literal
                        else (f"TEXTO PDF:\n{txt_pdf}" if txt_pdf else ""),
                    ],
                )
            )
            if not fuente_txt and not rec_b:
                continue

            cnom_p = str(p["cofradia_nombre"])
            per_p = str(p["periodico"])
            doc_ctx = {
                "cofradia_key": str(p["cofradia_key"]),
                "cofradia_nombre": cnom_p,
                "fecha": fecha_raw,
                "resumen": "" if foco_exc else resumen,
                "anecdota": "" if foco_exc else anecdota,
                "foco_exclusivo": foco_exc,
            }
            borrador = cronista.redactar_pagina(
                doc_ctx,
                fuente_txt,
                img_bytes=rec_b,
                memoria_humana=la.filtrar_memoria_humana(
                    memoria_humana,
                    cnom_p,
                    per_p,
                    ("EDICION_LAMINA", "DESCARTE_LIBRO", "RECLASIFICACION_COFRADIA"),
                ),
            )
            dictamen = juez.auditar_pagina(
                doc_ctx,
                borrador,
                fuente_txt,
                img_bytes=rec_b,
                memoria_humana=la.filtrar_memoria_humana(
                    memoria_humana,
                    cnom_p,
                    per_p,
                    ("FALSO_POSITIVO_RIGOR", "RECLASIFICACION_COFRADIA", "DESCARTE_LIBRO"),
                ),
            )
            raw_dk = borrador.get("datos_clave")
            dk_fin: dict[str, object] = dict(raw_dk) if isinstance(raw_dk, dict) else {}
            dk_fin["_v3"] = 1
            if foco_exc:
                dk_fin["_foco_cofradia"] = foco_exc
            est_ed = (
                "REVISAR_PERTENENCIA"
                if not dictamen.get("cofradia_clara", True)
                else "BORRADOR"
            )
            pag_act = dict(p)
            pag_act.update(
                {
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
                    "actualizado_es": datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M"),
                }
            )
            paginas = _fusionar_y_guardar_paginas_ordenadas(
                sheets_svc, sheets_cli, {eid: pag_act}
            )
            cof_tocadas.add(str(p["cofradia_key"]))

    # 2D. Prólogos por capítulo
    prologos_map: dict[str, str] = {
        _cel(rp, 0): _cel(rp, 2, desescapar=True)
        for rp in _leer_rango(sheets_cli, TAB_PROLOGOS, "A2:F")
        if _cel(rp, 0) and _cel(rp, 2)
    }
    if MODO_LIBRO == "generar_prologos":
        editor_cap = la.AgenteEditorCapitulo()
        pr_prev = {_cel(r, 0): r for r in _leer_rango(sheets_cli, TAB_PROLOGOS, "A2:F") if _cel(r, 0)}
        ck_filtro = la.clasificar_cofradia(COFRADIA_OBJETIVO)[0] if COFRADIA_OBJETIVO else ""
        filas_pr: list[list[object]] = []
        gen = 0
        for ck, cnom in la.ORDEN_COFRADIAS:
            p_cof = [
                p
                for p in paginas
                if p["cofradia_key"] == ck and p["estado_editorial"] != "DESCARTADA_LIBRO"
            ]
            pr_old = pr_prev.get(ck, [])
            h_act = (
                _hash_capitulo_real(p_cof, _cargar_fotos_validadas_meta(sheets_cli, ck))
                if p_cof
                else ""
            )
            txt_pr = _cel(pr_old, 2, desescapar=True)
            est_pr = _cel(pr_old, 5) or "BORRADOR"
            if (
                len(p_cof) >= 2
                and (not ck_filtro or ck == ck_filtro)
                and (not txt_pr or _cel(pr_old, 3) != h_act)
                and (time.time() - t0) < (MAX_SEGUNDOS_TURNO - 100)
            ):
                nuevo = editor_cap.redactar_prologo(cnom, p_cof)
                if nuevo:
                    txt_pr, est_pr = nuevo, "BORRADOR"
                    gen += 1
            prologos_map[ck] = txt_pr
            if txt_pr or p_cof:
                filas_pr.append(
                    [ck, cnom, txt_pr, h_act, datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M"), est_pr]
                )
        if filas_pr:
            sheets_cli.upsert_por_clave(TAB_PROLOGOS, ESQUEMAS_LIBRO[TAB_PROLOGOS], filas_pr, col_clave=0)
        print(f"   ✍️ Prólogos generados/actualizados: {gen}")

    # 2E. Solicitudes legales de permiso
    if MODO_LIBRO == "preparar_permisos":
        fotos_objs = [
            {
                "id_foto": _cel(r, 0),
                "nombre": _cel(r, 2, desescapar=True),
                "cofradia_key": _cel(r, 4),
                "paso_imagen": _cel(r, 5, desescapar=True),
                "anio_decada": _cel(r, 6, desescapar=True),
                "estado_validacion": _cel(r, 8),
                "derechos_uso": _cel(r, 13),
            }
            for r in _leer_rango(sheets_cli, TAB_FOTOS, "A2:N")
            if _cel(r, 0)
        ]
        sols = ld.generar_solicitudes_permiso(paginas, fotos_objs)
        est_prev: dict[str, tuple[str, str]] = {
            _cel(r, 1): (_cel(r, 9), _cel(r, 12))
            for r in _leer_rango(sheets_cli, TAB_PERMISOS, "A2:N")
            if _cel(r, 1)
            and _cel(r, 9) in ("BORRADOR_GMAIL_LISTO", "ENVIADA", "AUTORIZADA", "DENEGADA")
        }
        filas_perm: list[list[object]] = [
            [
                s["id_solicitud"],
                s["titular_key"],
                s["titular_nombre"],
                s["email_o_portal"],
                s["email_directo"],
                s["tipo_tramite"],
                s["cofradias"],
                s["num_documentos"],
                s["signaturas_resumen"],
                est_prev.get(str(s["titular_key"]), (s["estado"], ""))[0],
                s["asunto"],
                s["cuerpo_carta"],
                est_prev.get(str(s["titular_key"]), ("", s["borrador_gmail_id"]))[1],
                s["actualizado_es"],
            ]
            for s in sols
        ]
        if filas_perm:
            sheets_cli.upsert_por_clave(TAB_PERMISOS, ESQUEMAS_LIBRO[TAB_PERMISOS], filas_perm, col_clave=1)
        ld.exportar_dossier_permisos_md(sols, _ruta_salida_segura("DOSSIER_PERMISOS_LEGALES.md"))
        print(f"   ⚖️ Generadas {len(sols)} solicitud(es) legal(es) en '{TAB_PERMISOS}'.")
        return 0

    # 2F. Kit de Marketing Editorial
    mkt_all = _cargar_marketing_map(sheets_cli)
    if MODO_LIBRO == "generar_marketing":
        mkt_agent = la.AgenteMarketingEditorial()
        ck_f = la.clasificar_cofradia(COFRADIA_OBJETIVO)[0] if COFRADIA_OBJETIVO else ""
        alcance = ck_f or "__TOMO_GLOBAL__"
        prev_tit = str(mkt_all.get(alcance, {}).get("titulo") or "")
        tit_ob = prev_tit or (
            la.NOMBRES_COF_MAP.get(ck_f, ck_f)
            if ck_f
            else "Libro de la Historia de la Semana Santa de Murcia"
        )
        p_obj = [
            p
            for p in paginas
            if p["estado_editorial"] != "DESCARTADA_LIBRO"
            and (not ck_f or p["cofradia_key"] == ck_f)
        ]
        kit = mkt_agent.generar_kit_lanzamiento(tit_ob, p_obj, cofradia_nombre=tit_ob)
        sub_keep = str(mkt_all.get(alcance, {}).get("subtitulo") or "") or str(
            kit.get("subtitulo_sugerido", "")
        )
        fila_mkt: list[object] = [
            alcance,
            tit_ob,
            kit.get("sinopsis_contraportada", ""),
            json.dumps(kit.get("bullets_venta", []), ensure_ascii=False),
            kit.get("nota_prensa", ""),
            kit.get("propuesta_cofradias", ""),
            json.dumps(kit.get("guiones_ig_preventa", []), ensure_ascii=False),
            datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M"),
            sub_keep,
            json.dumps(kit.get("propuestas_titulo", []), ensure_ascii=False),
        ]
        sheets_cli.upsert_por_clave(TAB_MARKETING, ESQUEMAS_LIBRO[TAB_MARKETING], [fila_mkt], col_clave=0)

        props_raw = kit.get("propuestas_titulo")
        props_txt = "\n".join(
            f"- **{x.get('coleccion', '')}** | _{x.get('titulo', '')}_ — {x.get('subtitulo', '')}"
            for x in (props_raw if isinstance(props_raw, list) else [])
            if isinstance(x, dict)
        )
        Path(_ruta_salida_segura("KIT_MARKETING_LANZAMIENTO.md")).write_text(
            f"# Kit de Marketing — {tit_ob}\n\n"
            f"## Propuestas de Título y Colección\n{props_txt}\n\n"
            f"## Sinopsis Contraportada\n{kit.get('sinopsis_contraportada', '')}\n\n"
            f"## Nota de Prensa\n{kit.get('nota_prensa', '')}\n\n"
            f"## Propuesta Cofradías y Librerías\n{kit.get('propuesta_cofradias', '')}\n",
            encoding="utf-8",
        )
        print(f"   📣 Kit de Marketing guardado en '{TAB_MARKETING}' y out_libro/KIT_MARKETING_LANZAMIENTO.md.")
        return 0

    # 3. Detectar capítulos modificados manualmente para recompilar
    fotos_meta = _cargar_fotos_validadas_meta(sheets_cli)
    if MODO_LIBRO in ("goteo", "reintentar_errores"):
        for ck, _ in la.ORDEN_COFRADIAS:
            p_cof = [
                p
                for p in paginas
                if p["cofradia_key"] == ck and p["estado_editorial"] != "DESCARTADA_LIBRO"
            ]
            if p_cof:
                pr = prev_progreso.get(ck, [])
                if _hash_capitulo_real(p_cof, fotos_meta) != _cel(pr, 9) or not _cel(pr, 6):
                    cof_tocadas.add(ck)

    # 4. Compilación de PDFs + Pre-flight estricto + Cubierta desplegada + HTML
    pdfs_subidos: dict[str, tuple[str, str]] = {}
    tomo_subido: tuple[str, str] | None = None
    html_url = ""
    errores_subida: list[str] = []

    if MODO_LIBRO == "compilar_cofradia":
        if COFRADIA_OBJETIVO:
            cof_tocadas = {la.clasificar_cofradia(COFRADIA_OBJETIVO)[0]}
        else:
            cof_tocadas = set()
            print("   ⚠️ MODO_LIBRO=compilar_cofradia sin COFRADIA_LIBRO definida.")

    for ck in sorted(cof_tocadas):
        if MODO_LIBRO in ("compilar_tomo", "compilar_final", "exportar_web", "compilar_cubierta"):
            break
        cnom = str(mkt_all.get(ck, {}).get("titulo") or "") or la.NOMBRES_COF_MAP.get(ck, ck)
        p_cof = sorted(
            [
                p
                for p in paginas
                if p["cofradia_key"] == ck and p["estado_editorial"] != "DESCARTADA_LIBRO"
            ],
            key=la.clave_orden_cronologico,
        )
        if not p_cof:
            continue
        rec_map, fots_map = _descargar_recortes_y_fotos(
            archivero, p_cof, fotos_meta, cache_bytes, creds=creds
        )
        nom_pdf = f"LIBRO_CAP_{_nombre_slug_seguro(ck)}.pdf"
        out_p = _ruta_salida_segura(nom_pdf)
        if lmp is not lmp_pdf:
            qa = lmp.compilar_pdf_capitulo(
                ck,
                cnom,
                p_cof,
                fots_map,
                out_p,
                recorte_bytes_map=rec_map,
                perfil=perfil_pdf,
                solo_bn=SOLO_BN,
                prologo=prologos_map.get(ck, ""),
            )
        else:
            qa = lmp.compilar_pdf_capitulo(
                ck,
                cnom,
                p_cof,
                fots_map,
                out_p,
                recorte_bytes_map=rec_map,
                perfil=perfil_pdf,
                solo_bn=SOLO_BN,
            )
        pf = _inspeccionar_pdf_preflight(out_p)
        caps_preflight[ck] = {"qa": qa, "preflight_pdf": pf}
        dpi_bajos = qa.get("dpi_bajos") if isinstance(qa.get("dpi_bajos"), list) else []
        blancas = qa.get("paginas_en_blanco")
        if not isinstance(blancas, list):
            blancas = pf.get("paginas_blancas") if isinstance(pf.get("paginas_blancas"), list) else []
        print(
            f"   🔎 QA [{ck}]: {qa.get('entradas_renderizadas', 0)} hitos | "
            f"{pf.get('paginas', qa.get('paginas_totales', 0))} págs | "
            f"std={qa.get('pdf_standard_usado', '-')} | blancas={len(blancas)} | "
            f"dpi_bajos={len(dpi_bajos)} | omitidos_legal={qa.get('sin_permiso_omitidos', 0)} | "
            f"{qa.get('recomendacion_tomos', '')}"
        )
        if not pf.get("ok") or (perfil_pdf == "final" and blancas):
            errores_criticos.append(f"preflight_fallido:{nom_pdf}:{pf.get('error') or 'paginas_en_blanco'}")
            continue
        pid_dr, purl_dr = _subir_archivo_con_respaldo(
            archivero,
            out_p,
            nom_pdf,
            "application/pdf",
            reemplazar_file_id=_cel(prev_progreso.get(ck, []), 7),
        )
        if purl_dr:
            pdfs_subidos[ck] = (purl_dr, pid_dr)
        else:
            errores_subida.append(nom_pdf)
        gc.collect()

    if MODO_LIBRO in ("compilar_tomo", "compilar_final"):
        caps_ord: list[tuple[str, str, list[dict[str, object]]]] = []
        for ck, cnom in la.ORDEN_COFRADIAS:
            p_cof = sorted(
                [
                    p
                    for p in paginas
                    if p["cofradia_key"] == ck and p["estado_editorial"] != "DESCARTADA_LIBRO"
                ],
                key=la.clave_orden_cronologico,
            )
            if p_cof:
                caps_ord.append((ck, cnom, p_cof))
        if caps_ord:
            todas_act = [p for _, _, ps in caps_ord for p in ps]
            rec_all, fots_all = _descargar_recortes_y_fotos(
                archivero, todas_act, fotos_meta, cache_bytes, creds=creds
            )
            nom_t = (
                "LIBRO_HISTORIA_SEMANA_SANTA_MURCIA_FINAL.pdf"
                if perfil_pdf == "final"
                else "LIBRO_HISTORIA_SEMANA_SANTA_MURCIA.pdf"
            )
            out_t = _ruta_salida_segura(nom_t)
            if lmp is not lmp_pdf:
                qa_t = lmp.compilar_tomo_global(
                    caps_ord,
                    fots_all,
                    out_t,
                    recorte_bytes_map=rec_all,
                    perfil=perfil_pdf,
                    solo_bn=SOLO_BN,
                    prologos_por_cof=prologos_map,
                )
            else:
                qa_t = lmp.compilar_tomo_global(
                    caps_ord,
                    fots_all,
                    out_t,
                    recorte_bytes_map=rec_all,
                    perfil=perfil_pdf,
                    solo_bn=SOLO_BN,
                )
            pf_t = _inspeccionar_pdf_preflight(out_t)
            preflight_reporte["tomo"] = {"qa": qa_t, "preflight_pdf": pf_t}
            dpi_bajos_t = qa_t.get("dpi_bajos") if isinstance(qa_t.get("dpi_bajos"), list) else []
            blancas_t = qa_t.get("paginas_en_blanco")
            if not isinstance(blancas_t, list):
                blancas_t = pf_t.get("paginas_blancas") if isinstance(pf_t.get("paginas_blancas"), list) else []
            print(
                f"   🔎 QA TOMO: {qa_t.get('entradas_renderizadas', 0)} hitos | "
                f"{pf_t.get('paginas', qa_t.get('paginas_totales', 0))} págs | "
                f"std={qa_t.get('pdf_standard_usado', '-')} | blancas={len(blancas_t)} | "
                f"dpi_bajos={len(dpi_bajos_t)} | omitidos_legal={qa_t.get('sin_permiso_omitidos', 0)} | "
                f"{qa_t.get('recomendacion_tomos', '')}"
            )
            if not pf_t.get("ok") or (perfil_pdf == "final" and blancas_t):
                errores_criticos.append(f"preflight_fallido:{nom_t}:{pf_t.get('error') or 'paginas_en_blanco'}")
            else:
                tid_dr, turl_dr = _subir_archivo_con_respaldo(
                    archivero,
                    out_t,
                    nom_t,
                    "application/pdf",
                    reemplazar_file_id=(
                        _cel(prev_progreso.get("__TOMO_GLOBAL__", []), 7)
                        if perfil_pdf != "final"
                        else ""
                    ),
                )
                if turl_dr:
                    tomo_subido = (turl_dr, tid_dr)
                else:
                    errores_subida.append(nom_t)

    if MODO_LIBRO == "compilar_cubierta" and libro_cubierta is not None:
        ck_f = la.clasificar_cofradia(COFRADIA_OBJETIVO)[0] if COFRADIA_OBJETIVO else ""
        alcance = ck_f or "__TOMO_GLOBAL__"
        mkt_info = mkt_all.get(alcance, {})
        tit_ob = str(mkt_info.get("titulo") or "") or (
            la.NOMBRES_COF_MAP.get(ck_f, ck_f)
            if ck_f
            else "Libro de la Historia de la Semana Santa de Murcia"
        )
        p_obj = [
            p
            for p in paginas
            if p["estado_editorial"] != "DESCARTADA_LIBRO"
            and (not ck_f or p["cofradia_key"] == ck_f)
        ]
        sub_ob = (
            str(mkt_info.get("subtitulo") or "")
            or f"{len(p_obj)} hitos históricos verificados · Murcia capital"
        )

        num_pags = max(48, len(p_obj) + 12)
        prev_pdf_id = _cel(prev_progreso.get(alcance, []), 7)
        if prev_pdf_id and _RE_DRIVE_ID.match(prev_pdf_id):
            pdf_b = archivero.descargar_original_bytes(prev_pdf_id)
            if pdf_b and pdf_b.startswith(b"%PDF-"):
                d_tmp = None
                try:
                    d_tmp = pymupdf.open(stream=pdf_b, filetype="pdf")
                    if d_tmp.page_count >= 24:
                        num_pags = int(d_tmp.page_count)
                except Exception as e:
                    print(f"   [libro_bot L2010] {type(e).__name__}: {str(e)[:60]}")
                finally:
                    if d_tmp is not None:
                        d_tmp.close()

        collage_imgs = _buscar_imagenes_collage_drive(
            drive_svc,
            sheets_cli,
            archivero,
            cofradia_key=ck_f,
            origen=ORIGEN_PORTADA,
            creds=creds,
        )
        nom_cov = f"CUBIERTA_{_nombre_slug_seguro(ck_f) if ck_f else 'TOMO_GLOBAL'}.pdf"
        out_cov = _ruta_salida_segura(nom_cov)
        bullets_raw = mkt_info.get("bullets")
        bullets_lst = [str(b) for b in bullets_raw] if isinstance(bullets_raw, list) else []
        res_cov = libro_cubierta.compilar_cubierta_desplegada(
            tit_ob,
            sub_ob,
            num_pags,
            out_cov,
            sinopsis=str(mkt_info.get("sinopsis") or ""),
            bullets=bullets_lst,
            solo_bn=SOLO_BN,
            papel=TIPO_PAPEL,
            isbn=LIBRO_ISBN,
            collage_imgs_bytes=collage_imgs,
        )
        pf_cov = _inspeccionar_pdf_preflight(out_cov)
        preflight_reporte["cubierta"] = {"meta": res_cov, "preflight_pdf": pf_cov}
        print(
            f"   📕 Cubierta ({res_cov['ancho_total_mm']}×{res_cov['alto_total_mm']} mm, "
            f"lomo={res_cov['lomo_mm']} mm, texto_lomo={res_cov.get('texto_lomo_visible')}, "
            f"ean13={res_cov.get('isbn_estado')}, pdf={res_cov.get('pdf_standard')}, "
            f"mosaico={res_cov.get('mosaico_usado')} [{len(collage_imgs)} fotos, {res_cov.get('dpi_mosaico')} dpi])"
        )
        if not pf_cov.get("ok"):
            errores_criticos.append(f"preflight_fallido:{nom_cov}:{pf_cov.get('error')}")
        else:
            _, curl_dr = _subir_archivo_con_respaldo(archivero, out_cov, nom_cov, "application/pdf")
            if curl_dr:
                print(f"   ✓ Cubierta subida a Drive: {curl_dr}")
            else:
                errores_subida.append(nom_cov)
    elif MODO_LIBRO == "compilar_cubierta":
        errores_criticos.append("libro_cubierta_no_disponible")

    if MODO_LIBRO in ("compilar_tomo", "compilar_final", "exportar_web") or cof_tocadas:
        out_html = _ruta_salida_segura("LIBRO_INTERACTIVO_MURCIA.html")
        lmp.exportar_html_navegable(paginas, out_html)
        if (
            MODO_LIBRO in ("compilar_tomo", "compilar_final", "exportar_web")
            and os.path.isfile(out_html)
        ):
            _, html_url = _subir_archivo_con_respaldo(
                archivero,
                out_html,
                "LIBRO_INTERACTIVO_MURCIA.html",
                "text/html",
                reemplazar_file_id=la.extraer_drive_id(
                    _cel(prev_progreso.get("__TOMO_GLOBAL__", []), 10)
                ),
            )

    _guardar_reporte_preflight(preflight_reporte)
    _actualizar_progreso_sheet(
        sheets_cli,
        paginas,
        fotos_meta,
        prev_progreso,
        pdfs_subidos,
        tomo_info=tomo_subido,
        html_url=html_url,
    )
    print(
        f"[FIN LIBRO v4.3] Tiempo: {int(time.time() - t0)}s | "
        f"PDFs: {len(pdfs_subidos)} | Errores subida: {len(errores_subida)} | "
        f"Pre-flight críticos: {len(errores_criticos)}"
    )
    if (errores_criticos or errores_subida) and MODO_LIBRO in (
        "compilar_cofradia",
        "compilar_tomo",
        "compilar_final",
        "compilar_cubierta",
    ):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
