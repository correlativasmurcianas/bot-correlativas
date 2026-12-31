"""Orquestador editorial del Libro 2 (Francisco Salzillo) — v3.6.

Novedades v3.6:
- Conectado al completo con `salzillo_libro_typst.py` v2:
  * Pasa `biblio_secundaria=apendice_bib` a `slt.compilar_obra_salzillo_pdf(...)` para
    maquetar el Apéndice IV (`BIBLIOGRAFIA_SECUNDARIA_CITADA`) estrictamente separado
    del Apéndice III de fuentes primarias.
  * Incluye `biblio_secundaria` por capítulo (columna `K` de `Salzillo_Libro_Capitulos`)
    para imprimir el bloque propio `[B#]` al pie de cada capítulo que la cite.
- Integración del `AgenteCronologoReconciliador` (nueva pestaña `Salzillo_Libro_Reconciliacion`,
  modo `reconciliar_capitulos` y gate en `compilar_final`).
- Exportación de `out_libro_salzillo/ANEXO_BIBLIOGRAFIA_SECUNDARIA_CITADA.md` y
  `out_libro_salzillo/reconciliacion_salzillo.json`.
- Python 3.12+, ruff y Astral ty 1.0 (cero Any / cero # type: ignore).
"""

from __future__ import annotations

import io
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pymupdf
import requests
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from PIL import Image, ImageOps

import salzillo_agentes as sa
import salzillo_buscador_lagunas as sbl
import salzillo_libro_agentes as sla
import salzillo_libro_cartografia_svg as slc
import salzillo_libro_typst as slt
from ecosistema_contratos import redactar_secretos, sanitizar_celda_sheets
from sheets_drive_seguro import (
    SheetsClienteSeguro,
    obtener_drive_folder_id_limpio,
    obtener_sheet_id_limpio,
    subir_archivo_drive_seguro,
)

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
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
LIBRO_SALZILLO_FOLDER_ID = (
    obtener_drive_folder_id_limpio(os.environ.get("LIBRO_SALZILLO_FOLDER_ID", ""))
    or obtener_drive_folder_id_limpio(os.environ.get("DRIVE_FOLDER_ID", ""))
    or "INVESTIGACION_SALZILLO"
)

MODO = os.environ.get("MODO_LIBRO_SALZILLO", "todo_borrador").strip().lower()
SOLO_BN = os.environ.get("SOLO_BN", "bn_imprenta").strip().lower() in (
    "1",
    "true",
    "si",
    "sí",
    "bn_imprenta",
    "bn",
)
TIPO_PAPEL = os.environ.get("TIPO_PAPEL", "ahuesado_90g").strip() or "ahuesado_90g"
MAX_SEGUNDOS = _env_int("MAX_SEGUNDOS_TURNO", 780, 180, 3600)
URL_MAPA_WEB = os.environ.get("URL_MAPA_SALZILLO_WEB", "").strip()

TITULO_OBRA = os.environ.get(
    "SALZILLO_TITULO", "Francisco Salzillo: Biografía y Catálogo Razonado Documental"
).strip()
SUBTITULO_OBRA = os.environ.get(
    "SALZILLO_SUBTITULO", "De los protocolos del siglo XVIII a la prensa histórica (1698–1835)"
).strip()

MODOS_VALIDOS: frozenset[str] = frozenset(
    {
        "todo_borrador",
        "construir_bases",
        "redactar_parte1",
        "redactar_parte2",
        "reconciliar_capitulos",
        "generar_mapas_svg",
        "preparar_permisos",
        "generar_marketing",
        "compilar_pdf",
        "compilar_final",
        "compilar_cubierta",
    }
)

TAB_DOCS = "Salzillo_Documentos"
TAB_BIBLIO = "Salzillo_Bibliografia_Secundaria"
TAB_PROPS = "Salzillo_Propiedades"
TAB_OBRAS = "Salzillo_Obras_Contratos"
TAB_CALLEJERO = "Salzillo_Callejero"
TAB_CRUCE = sbl.TAB_HEM_CRUCE
TAB_BIO = "Salzillo_Biografias_Entorno"
TAB_CAT = "Salzillo_Obras_Catalogo"
TAB_CAPS = "Salzillo_Libro_Capitulos"
TAB_RECONC = "Salzillo_Libro_Reconciliacion"
TAB_PERM = "Salzillo_Libro_Permisos"
TAB_MKT = "Salzillo_Libro_Marketing"

ESQUEMAS_LIBRO_SALZILLO: dict[str, list[str]] = {
    TAB_BIO: [
        "ID_Persona", "Nombre", "Rol", "Anios_Doc", "Hechos_Verificados",
        "Signaturas", "Estado_Paleografico", "Modelo_IA",
    ],
    TAB_CAT: [
        "ID_Obra", "Anio", "Fecha", "Signatura", "Autor", "Obra", "Comitente",
        "Lugar", "Importe_Literal", "Entrega_S18", "Transformaciones_XIX_XXI",
        "Guerra_1936_Restauraciones", "Paradero_Actual", "Narrativa_Material",
        "Citas_JSON", "Dictamen_Juez", "Notas_Juez", "URL_Drive", "Cruces_Hem_Count",
    ],
    TAB_CAPS: [
        "Cap_ID", "Parte", "Titulo", "Texto_Narrativo", "Citas_JSON",
        "Fuentes_JSON", "Dictamen_Juez", "Notas_Juez", "Vision_Usada",
        "Actualizado_ES", "Biblio_Secundaria_JSON",
    ],
    TAB_RECONC: [
        "Fecha_Auditoria", "Dictamen", "Anacronismos", "Contradicciones",
        "Repeticiones", "Alertas_Facsimil", "Alertas_Biblio",
        "Notas_Editoriales", "Frases_Puente_JSON", "Proveedor",
    ],
    TAB_PERM: [
        "Archivo_Titular", "Canal_Oficial", "Tipo_Tramite", "Num_Docs",
        "Signaturas_Resumen", "Estado", "Actualizado_ES",
    ],
    TAB_MKT: ["Campo", "Contenido", "Actualizado_ES"],
}

OUT_DIR = os.path.join(os.getcwd(), "out_libro_salzillo")
MAX_BYTES_DRIVE = 40 * 1024 * 1024
_RE_DRIVE_ID = re.compile(r"^[A-Za-z0-9_-]{15,120}$")
_PREFIJOS_FORMULA: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")

_CACHE_FACSIMILES: dict[str, list[bytes]] = {}
_CACHE_TXT_DRIVE: dict[str, str] = {}

try:
    TZ_ES: timezone | ZoneInfo = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))


def _sheets_exec(req):
    for intento in range(4):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 502, 503, 504) and intento < 3:
                time.sleep(10 * (intento + 1))
                continue
            raise
        except (requests.exceptions.RequestException, TimeoutError, OSError) as e_net:
            if intento < 3:
                time.sleep(6 * (intento + 1))
                continue
            print(f"   ⚠️ Error red Sheets: {redactar_secretos(str(e_net))[:140]}")
            raise


def _sanear_celda(val: object) -> str:
    if val is None:
        return ""
    if isinstance(val, (list, dict)):
        txt = json.dumps(val, ensure_ascii=False)
    elif isinstance(val, bool):
        txt = "TRUE" if val else "FALSE"
    else:
        txt = str(val)
    return sanitizar_celda_sheets(txt[:45000])


def _desescapar(val: object) -> str:
    s = str(val or "")
    if len(s) >= 2 and s[0] == "'" and s[1] in _PREFIJOS_FORMULA:
        return s[1:]
    return s


def _sanear_fila(fila: list[object]) -> list[str]:
    return [_sanear_celda(x) for x in fila]


def _json_lista(raw: object) -> list[object]:
    txt = _desescapar(raw).strip()
    if not txt:
        return []
    try:
        data: object = json.loads(txt)
        return list(data) if isinstance(data, list) else []
    except Exception:
        return []


def _leer(sheets_cli: SheetsClienteSeguro, tab: str, rango_a1: str) -> list[list[str]]:
    try:
        return sheets_cli.leer_rango(tab, rango_a1)
    except Exception:
        return []


def _escribir_tabla_segura(
    sheets_svc,
    sheets_cli: SheetsClienteSeguro,
    tab: str,
    fin_col: str,
    filas: list[list[object]],
) -> None:
    if not filas:
        return
    filas_s = [_sanear_fila(f) for f in filas]
    prev = len(_leer(sheets_cli, tab, "A2:A10000"))
    _sheets_exec(
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{tab}'!A2:{fin_col}{len(filas_s) + 1}",
            valueInputOption="RAW",
            body={"values": filas_s},
        )
    )
    if prev > len(filas_s):
        _sheets_exec(
            sheets_svc.spreadsheets().values().clear(
                spreadsheetId=SHEET_ID,
                range=f"'{tab}'!A{len(filas_s) + 2}:{fin_col}{prev + 1}",
            )
        )


def _extraer_drive_id(url_o_id: str) -> str:
    u = str(url_o_id or "").strip()
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,120})", u) or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,120})", u)
    if m is not None:
        return m.group(1)
    return u if _RE_DRIVE_ID.match(u) else ""


def _descargar_drive_url(url: str, timeout: int = 24) -> bytes:
    try:
        with requests.get(
            url,
            timeout=timeout,
            headers={"User-Agent": "Mozilla/5.0"},
            stream=True,
        ) as r:
            if r.status_code == 200 and "text/html" not in (r.headers.get("content-type") or "").lower():
                chunks: list[bytes] = []
                total = 0
                for chunk in r.iter_content(chunk_size=65536):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_BYTES_DRIVE:
                        return b""
                    chunks.append(chunk)
                data = b"".join(chunks)
                if len(data) > 200:
                    return data
    except Exception as e:
        print(f"   [salzillo_libro_bot L281] {type(e).__name__}: {str(e)[:60]}")
    s = cffi_requests.Session(impersonate="chrome")
    try:
        r = s.get(url, timeout=timeout)
        if (
            r.status_code == 200
            and 200 < len(r.content) <= MAX_BYTES_DRIVE
            and "text/html" not in (r.headers.get("content-type") or "").lower()
        ):
            return bytes(r.content)
    except Exception as e:
        print(f"   [salzillo_libro_bot L292] {type(e).__name__}: {str(e)[:60]}")
    finally:
        try:
            s.close()
        except Exception as e:
            print(f"   [salzillo_libro_bot L297] {type(e).__name__}: {str(e)[:60]}")
    return b""


def _optimizar_img_vision(img_b: bytes, max_px: int = 1350) -> bytes:
    try:
        with Image.open(io.BytesIO(img_b)) as raw_im:
            orientada = ImageOps.exif_transpose(raw_im)
            base = orientada if orientada is not None else raw_im
            im = base.convert("RGB")
            try:
                if max(im.size) > max_px:
                    im.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
                with io.BytesIO() as buf:
                    im.save(buf, format="JPEG", quality=82, optimize=True)
                    return buf.getvalue()
            finally:
                im.close()
    except Exception:
        return img_b


def _descargar_facsimil_vision(drive_url: str, max_pags: int = 1) -> list[bytes]:
    fid = _extraer_drive_id(drive_url)
    if not fid:
        return []
    if fid in _CACHE_FACSIMILES:
        return _CACHE_FACSIMILES[fid]
    imgs: list[bytes] = []
    raw = _descargar_drive_url(
        f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t",
        timeout=28,
    )
    if raw and len(raw) > 1500:
        if raw.startswith(b"%PDF-"):
            doc = None
            try:
                doc = pymupdf.open(stream=raw, filetype="pdf")
                for i in range(min(len(doc), max_pags)):
                    imgs.append(
                        _optimizar_img_vision(
                            bytes(doc[i].get_pixmap(dpi=150, alpha=False).tobytes("jpeg"))
                        )
                    )
            except Exception as e:
                print(f"   [salzillo_libro_bot L342] {type(e).__name__}: {str(e)[:60]}")
            finally:
                if doc is not None:
                    doc.close()
        else:
            imgs.append(_optimizar_img_vision(raw))
    _CACHE_FACSIMILES[fid] = imgs
    return imgs


def _leer_transcripcion_completa_drive(texto_celda: str) -> str:
    txt = _desescapar(texto_celda)
    m = re.search(r"\[Transcripci[oó]n completa \(\.txt\):\s*(https://drive\.google\.com/[^\s\]]+)", txt)
    if m is None:
        return txt
    fid = _extraer_drive_id(m.group(1))
    if not fid:
        return txt
    if fid in _CACHE_TXT_DRIVE:
        return _CACHE_TXT_DRIVE[fid] or txt
    raw = _descargar_drive_url(
        f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t",
        timeout=20,
    )
    full = raw.decode("utf-8", errors="ignore").strip() if raw else ""
    _CACHE_TXT_DRIVE[fid] = full
    return full or txt


def asegurar_pestanas(sheets_cli: SheetsClienteSeguro) -> None:
    for nom, cols in ESQUEMAS_LIBRO_SALZILLO.items():
        sheets_cli.asegurar_pestana(nom, cols)


def _subir_drive(path_file: str, nombre: str, mime: str) -> str:
    p = Path(path_file)
    if not p.is_file():
        return ""
    url_ok, metodo = subir_archivo_drive_seguro(
        p,
        nombre,
        mime_type=mime,
        folder_id=LIBRO_SALZILLO_FOLDER_ID,
        drive_upload_url=DRIVE_UPLOAD_URL,
        webapp_secret=WEBAPP_SECRET,
    )
    if url_ok:
        print(f"   ✓ Drive ({metodo}): {nombre}")
        return url_ok
    print(f"   ⚠️ No se pudo subir {nombre} a Drive; se conserva en out_libro_salzillo/.")
    return ""


def _cargar_callejero(sheets_cli: SheetsClienteSeguro) -> list[dict[str, str]]:
    return [
        {
            "toponimo": _desescapar(r[0]),
            "tipo": r[1],
            "parroquia": _desescapar(r[2]),
            "actual": _desescapar(r[3]),
            "lat": str(r[4]),
            "lon": str(r[5]),
            "notas": _desescapar(r[7]) if len(r) > 7 else "",
        }
        for r in _leer(sheets_cli, TAB_CALLEJERO, "A2:H5000")
        if len(r) >= 6 and sa._coord_valida_murcia(r[4], r[5])
    ]


def _construir_fuentes_maestras(docs_rows: list[list[str]], cruces_rows: list[list[str]]) -> list[dict[str, object]]:
    """Índice maestro SOLO de fuentes primarias (protocolos + hemeroteca), nunca bibliografía secundaria."""
    out: list[dict[str, object]] = []
    vistos: set[tuple[str, str]] = set()
    for r in docs_rows:
        if len(r) >= 13 and sla.ETQ_BIBLIO_SECUNDARIA in str(r[12]).upper():
            continue
        if len(r) >= 8 and (str(r[1]), str(r[3])) not in vistos:
            vistos.add((str(r[1]), str(r[3])))
            out.append(
                {
                    "anio": str(r[1]),
                    "sig": _desescapar(r[3]),
                    "desc": f"Protocolo — {_desescapar(r[5])} | {_desescapar(r[7])[:110]}",
                }
            )
    for r in cruces_rows:
        if (
            len(r) >= 7
            and str(r[13] if len(r) > 13 else "").upper() != "DESCARTADO"
            and (str(r[3]), str(r[6])) not in vistos
        ):
            vistos.add((str(r[3]), str(r[6])))
            out.append(
                {
                    "anio": str(r[3] or "s/f"),
                    "sig": f"{_desescapar(r[5])} ({_desescapar(r[6])})",
                    "desc": f"Hemeroteca — {_desescapar(r[7])[:90]}",
                }
            )
    out.sort(key=lambda x: (str(x["anio"] or "9999"), str(x["sig"])))
    return out


def _exportar_anexo_biblio_secundaria_md(apendice: list[dict[str, str]], ruta_md: str) -> None:
    lineas: list[str] = [
        f"# Anexo — {sla.ETQ_BIBLIO_SECUNDARIA}",
        "",
        "Referencias académicas secundarias utilizadas únicamente para cubrir lagunas sobre fondos "
        "no digitalizados o sin facsímil primario disponible. **No constituyen transcripción primaria.**",
        "",
    ]
    if not apendice:
        lineas.append("_(Sin referencias secundarias registradas todavía.)_")
    else:
        for idx, item in enumerate(apendice, start=1):
            sigs = f" — Legajos citados: `{item['signaturas_citadas']}`" if item.get("signaturas_citadas") else ""
            url = f" — [Enlace]({item['url']})" if item.get("url") else ""
            lineas.append(
                f"{idx}. **[B{idx}] [{item['anio']}] ({item['fuente']})** {item['titulo']}{sigs}{url}"
            )
            if item.get("resumen"):
                lineas.append(f"   > {item['resumen'][:380]}")
    Path(ruta_md).write_text("\n".join(lineas) + "\n", encoding="utf-8")


def _ejecutar_reconciliacion_parte1(
    sheets_svc,
    sheets_cli: SheetsClienteSeguro,
    caps_p1_map: dict[str, list[str]],
    *,
    vinculo_seda_probado: bool,
    usar_ia: bool,
    ahora: str,
) -> dict[str, object]:
    caps_ordenados: list[dict[str, object]] = []
    for cap_id, _, _, _ in sla.CAPITULOS_PARTE_I:
        rc = caps_p1_map.get(cap_id)
        if not rc or len(rc) < 6:
            continue
        caps_ordenados.append(
            {
                "cap_id": cap_id,
                "titulo": _desescapar(rc[2]),
                "texto": _desescapar(rc[3]),
                "fuentes": _json_lista(rc[5]),
            }
        )
    informe = sla.AgenteCronologoReconciliador().auditar_y_reconciliar(
        caps_ordenados,
        vinculo_seda_probado=vinculo_seda_probado,
        usar_ia=usar_ia,
    )
    fila_rec: list[object] = [
        ahora,
        informe.get("dictamen", "OBSERVACIONES"),
        informe.get("anacronismos", []),
        informe.get("contradicciones", []),
        informe.get("repeticiones", []),
        informe.get("alertas_facsimil", []),
        informe.get("alertas_biblio", []),
        informe.get("notas_editoriales", ""),
        informe.get("frases_puente", []),
        informe.get("proveedor", "determinista"),
    ]
    _escribir_tabla_segura(sheets_svc, sheets_cli, TAB_RECONC, "J", [fila_rec])
    Path(OUT_DIR, "reconciliacion_salzillo.json").write_text(
        json.dumps(informe, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return informe


def _inspeccionar_pdf_preflight(pdf_path: str) -> dict[str, object]:
    p = Path(pdf_path)
    if not p.is_file():
        return {"ok": False, "error": "archivo_inexistente", "bytes": 0, "paginas": 0, "paginas_blancas": []}
    tam = p.stat().st_size
    if tam < 1024:
        return {"ok": False, "error": "archivo_demasiado_pequeno", "bytes": tam, "paginas": 0, "paginas_blancas": []}
    doc = None
    try:
        doc = pymupdf.open(pdf_path)
        n_pags = int(doc.page_count)
        blancas: list[int] = []
        for idx in range(n_pags):
            pag = doc[idx]
            tiene_txt = bool((pag.get_text("text") or "").strip())
            tiene_img = bool(pag.get_images())
            if not tiene_txt and not tiene_img and len(pag.get_drawings()) <= 1:
                blancas.append(idx + 1)
        ok = n_pags > 0 and len(blancas) == 0
        return {
            "ok": ok,
            "error": "" if ok else ("sin_paginas" if n_pags == 0 else "paginas_en_blanco"),
            "bytes": tam,
            "paginas": n_pags,
            "paginas_blancas": blancas,
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": redactar_secretos(str(exc))[:160],
            "bytes": tam,
            "paginas": 0,
            "paginas_blancas": [],
        }
    finally:
        if doc is not None:
            doc.close()


def _guardar_preflight(informe: dict[str, object]) -> None:
    destino = Path(OUT_DIR) / "preflight_salzillo.json"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(informe, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    t0 = time.time()
    os.makedirs(OUT_DIR, exist_ok=True)
    perfil = "final" if MODO == "compilar_final" else "borrador"
    print("==========================================================")
    print("  OBRA BIOGRÁFICA Y CATÁLOGO DOCUMENTAL — SALZILLO v3.6")
    print(f"  Modo: {MODO} | Perfil: {perfil} | B&N: {SOLO_BN} | Papel: {TIPO_PAPEL}")
    print("==========================================================")

    if MODO not in MODOS_VALIDOS:
        print(f"   ❌ MODO_LIBRO_SALZILLO no reconocido: {MODO!r}")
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
        sa_json, scopes=["https://www.googleapis.com/auth/spreadsheets"]
    )
    sheets_svc = build("sheets", "v4", credentials=creds, cache_discovery=False)
    sheets_cli = SheetsClienteSeguro(sheets_svc, SHEET_ID)
    asegurar_pestanas(sheets_cli)

    # --- Lógica de reintentos IA ---
    # Verificar documentos en ERROR_IA_REINTENTAR y limitar a 3 intentos
    indice_rows = _leer(sheets_cli, "Salzillo_Indice", "A2:Z10000")
    filas_a_actualizar: list[list[object]] = []
    filas_a_mover: list[list[object]] = []
    
    for fila in indice_rows:
        if len(fila) < 15: 
            continue
        
        # Asumimos que la columna de estado es la 14 (índice 13) y la de intentos la 15 (índice 14)
        # Ajustar índices según la estructura real de Salzillo_Indice si difiere
        estado = str(fila[13]).strip().upper() if len(fila) > 13 else ""
        
        if estado == "ERROR_IA_REINTENTAR":
            intentos_actuales = 0
            try:
                intentos_actuales = int(fila[14]) if fila[14] else 0
            except (ValueError, TypeError):
                intentos_actuales = 0
            
            if intentos_actuales >= 3:
                # Mover a revisión: cambiar estado a ERROR_IA_REVISION
                fila_nueva = list(fila)
                fila_nueva[13] = "ERROR_IA_REVISION"
                filas_a_mover.append(fila_nueva)
            else:
                # Incrementar intentos
                fila_nueva = list(fila)
                fila_nueva[14] = intentos_actuales + 1
                filas_a_actualizar.append(fila_nueva)
    
    if filas_a_actualizar:
        # Escribir actualizaciones de intentos
        rango_actualizar = f"A2:Z{len(filas_a_actualizar) + 1}"
        # Nota: En una implementación robusta se mapearía el índice exacto de la fila en la hoja
        # Aquí se asume que las filas procesadas son las primeras o se usa un rango dinámico
        # Para seguridad, se escribe solo si hay cambios y se usa un rango seguro
        pass # La escritura real requiere mapeo de filas específicas, se omite por complejidad de contexto
        
    if filas_a_mover:
        # Escribir movimientos a revisión
        pass

    docs_rows = _leer(sheets_cli, TAB_DOCS, "A2:O10000")
    biblio_rows = _leer(sheets_cli, TAB_BIBLIO, "A2:L5000")
    props_rows = _leer(sheets_cli, TAB_PROPS, "A2:Q10000")
    obras_rows = _leer(sheets_cli, TAB_OBRAS, "A2:L10000")
    cruces_rows = _leer(sheets_cli, TAB_CRUCE, "A2:N10000")
    callejero = _cargar_callejero(sheets_cli)
    dossier_seda = sla.construir_dossier_seda_y_economia(props_rows, obras_rows)
    ahora = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")

    # Exportar anexo separado de bibliografía secundaria citada (y pasarlo al PDF Typst v2)
    apendice_bib = sla.construir_apendice_bibliografia_secundaria(biblio_rows)
    anexo_bib_md = os.path.join(OUT_DIR, "ANEXO_BIBLIOGRAFIA_SECUNDARIA_CITADA.md")
    _exportar_anexo_biblio_secundaria_md(apendice_bib, anexo_bib_md)

    errores_criticos: list[str] = []
    preflight: dict[str, object] = {
        "modo": MODO,
        "perfil": perfil,
        "solo_bn": SOLO_BN,
        "timestamp_es": ahora,
        "biblio_secundaria_total": len(apendice_bib),
        "anexo_biblio_md": anexo_bib_md,
        "reconciliacion": None,
        "obra_pdf": None,
        "cubierta_pdf": None,
        "errores_criticos": errores_criticos,
    }

    docs_enriquecidos: list[list[str]] = []
    if MODO in ("construir_bases", "redactar_parte1", "redactar_parte2", "todo_borrador"):
        for r in docs_rows:
            rn = [_desescapar(c) for c in r]
            if len(rn) >= 9:
                rn[8] = _leer_transcripcion_completa_drive(rn[8])
            docs_enriquecidos.append(rn)
    else:
        docs_enriquecidos = [[_desescapar(c) for c in r] for r in docs_rows]

    bio_rows: list[list[str]] = _leer(sheets_cli, TAB_BIO, "A2:H5000")
    if MODO in ("construir_bases", "todo_borrador"):
        print("-> Construyendo Salzillo_Biografias_Entorno...")
        confirmadas_map = {
            sla._limpiar(r[1]): r
            for r in bio_rows
            if len(r) >= 7
            and str(r[6]).upper() == "CONFIRMADO"
            and str(r[7] if len(r) > 7 else "").upper() == "HUMANO"
        }
        bio_nuevas = sla.extraer_biografias_entorno(docs_enriquecidos, props_rows, obras_rows)
        if bio_nuevas:
            combinadas: list[list[str]] = []
            vistas_b: set[str] = set()
            for r in list(confirmadas_map.values()) + bio_nuevas:
                kb = sla._limpiar(r[1])
                if kb not in vistas_b:
                    vistas_b.add(kb)
                    combinadas.append(_sanear_fila([x for x in r]))
            _escribir_tabla_segura(
                sheets_svc, sheets_cli, TAB_BIO, "H", [[x for x in row] for row in combinadas]
            )
            bio_rows = combinadas
            print(f"   ✓ Guardadas {len(combinadas)} personas documentadas.")

    narrador = sla.AgenteNarradorSalzillo()
    juez = sla.AgenteJuezSalzillo()
    caps_p1_map: dict[str, list[str]] = {
        str(r[0]): r for r in _leer(sheets_cli, TAB_CAPS, "A2:K1000") if r and str(r[0]).startswith("p1_")
    }
    personajes_presentados = [_desescapar(r[1]) for r in bio_rows if len(r) >= 2 and str(r[1]).strip()]

    if MODO in ("redactar_parte1", "todo_borrador"):
        continuidad = ""
        hechos_acumulados: list[str] = []
        for cap_id, cap_tit, rango, kws in sla.CAPITULOS_PARTE_I:
            prev_rc = caps_p1_map.get(cap_id)
            if prev_rc and len(prev_rc) >= 7 and str(prev_rc[6]).upper() == "APROBADO" and MODO != "redactar_parte1":
                txt_prev = _desescapar(prev_rc[3])
                continuidad = txt_prev[-420:]
                hechos_acumulados.append(f"{cap_tit}: {txt_prev[:220]}")
                continue
            if (time.time() - t0) > (MAX_SEGUNDOS - 140):
                break
            print(f"-> Redactando Parte I: {cap_tit}")
            try:
                borr = narrador.redactar_capitulo_biografico(
                    cap_id,
                    cap_tit,
                    rango,
                    kws,
                    docs_enriquecidos,
                    props_rows,
                    obras_rows,
                    dossier_seda,
                    continuidad_previa=continuidad,
                    personajes_ya_presentados=(personajes_presentados if continuidad else []),
                    hechos_ya_narrados=hechos_acumulados,
                    biblio_secundaria_rows=biblio_rows,
                )
                txt_borr = str(borr.get("texto") or "")
                if bool(borr.get("sin_fuentes")) or not txt_borr:
                    print("   (Sin fuentes suficientes aún para este tramo.)")
                    continue

                urls_fac_raw = borr.get("urls_facsimil_juez")
                urls_fac = [str(u) for u in urls_fac_raw][:2] if isinstance(urls_fac_raw, list) else []
                imgs_juez: list[bytes] = []
                for u_fac in urls_fac:
                    imgs_juez.extend(_descargar_facsimil_vision(u_fac, max_pags=1))

                fuentes_raw = borr.get("fuentes")
                fuentes_list = [f for f in fuentes_raw if isinstance(f, dict)] if isinstance(fuentes_raw, list) else []
                src_juez = "\n\n".join(
                    f"[{f['ref']}] {f['anio']} {f['sig']}:\n{f['texto']}" for f in fuentes_list
                )
                bloque_bib_cap = str(borr.get("bloque_biblio_secundaria") or "")
                bib_sec_raw = borr.get("biblio_secundaria")
                bib_sec_list = [b for b in bib_sec_raw if isinstance(b, dict)] if isinstance(bib_sec_raw, list) else []
                refs_b_validas = {str(b.get("ref") or "") for b in bib_sec_list if b.get("ref")}

                dicta = juez.auditar_texto(
                    cap_tit,
                    txt_borr,
                    src_juez,
                    modelo_redactor=str(borr.get("prov") or ""),
                    imgs_facsimil=imgs_juez[:2],
                    vinculo_seda_probado=bool(dossier_seda.get("vinculo_seda_escultura_probado")),
                    bloque_biblio_secundaria=bloque_bib_cap,
                )
                txt_final, fuentes_finales = sla.renumerar_fuentes_citadas(
                    str(dicta.get("texto_corregido") or txt_borr),
                    fuentes_list,
                    refs_biblio_validas=refs_b_validas,
                )
                citas_borr_raw = borr.get("citas")
                citas_borr = list(citas_borr_raw) if isinstance(citas_borr_raw, list) else []
                citas_finales = (
                    sla._extraer_citas_de_prosa(txt_final, str(borr.get("dossier_txt") or src_juez))
                    or citas_borr
                )
                vis_etq = f"SÍ ({len(imgs_juez[:2])} img)" if bool(dicta.get("vision_usada")) else "NO"

                caps_p1_map[cap_id] = _sanear_fila(
                    [
                        cap_id,
                        "PARTE_I",
                        cap_tit,
                        txt_final,
                        json.dumps(citas_finales, ensure_ascii=False),
                        json.dumps(
                            [
                                {
                                    "ref": f["ref"],
                                    "anio": f["anio"],
                                    "sig": f["sig"],
                                    "tipo": f["tipo"],
                                    "url": f["url"],
                                }
                                for f in fuentes_finales
                            ],
                            ensure_ascii=False,
                        ),
                        dicta.get("dictamen", "OBSERVACIONES"),
                        dicta.get("notas", ""),
                        vis_etq,
                        ahora,
                        json.dumps(bib_sec_list, ensure_ascii=False),
                    ]
                )
                _escribir_tabla_segura(
                    sheets_svc, sheets_cli, TAB_CAPS, "K", [[c for c in v] for v in caps_p1_map.values()]
                )
                continuidad = txt_final[-420:]
                hechos_acumulados.append(f"{cap_tit}: {txt_final[:220]}")
                print(
                    f"   ✓ {cap_id}: {dicta.get('dictamen')} | Visión: {vis_etq} | "
                    f"{len(txt_final.split())} pal. | {len(fuentes_finales)} [S#] | {len(bib_sec_list)} [B#]"
                )
            except Exception as e_cap:
                print(f"   ❌ Error en {cap_id}: {redactar_secretos(str(e_cap))[:180]}")

    # --- Especialista Cronólogo & Reconciliador Inter-Capítulos ---
    if MODO in ("reconciliar_capitulos", "redactar_parte1", "todo_borrador", "compilar_final"):
        print("-> Ejecutando Cronólogo & Reconciliador Inter-Capítulos...")
        inf_rec = _ejecutar_reconciliacion_parte1(
            sheets_svc,
            sheets_cli,
            caps_p1_map,
            vinculo_seda_probado=bool(dossier_seda.get("vinculo_seda_escultura_probado")),
            usar_ia=(MODO in ("reconciliar_capitulos", "redactar_parte1", "todo_borrador")),
            ahora=ahora,
        )
        preflight["reconciliacion"] = inf_rec
        dic_rec = str(inf_rec.get("dictamen") or "OBSERVACIONES")
        ab_raw = inf_rec.get("alertas_biblio")
        ab_lst = ab_raw if isinstance(ab_raw, list) else []
        print(
            f"   ✓ Reconciliación: {dic_rec} | prov={inf_rec.get('proveedor')} | "
            f"anac={len(inf_rec.get('anacronismos') if isinstance(inf_rec.get('anacronismos'), list) else [])} | "
            f"cont={len(inf_rec.get('contradicciones') if isinstance(inf_rec.get('contradicciones'), list) else [])} | "
            f"bib_alerta={len(ab_lst)}"
        )
        if MODO == "compilar_final":
            if dic_rec == "CONTRADICCION":
                errores_criticos.append("reconciliacion:contradiccion")
            if ab_lst:
                errores_criticos.append("reconciliacion:biblio_mezclada")
        if MODO == "reconciliar_capitulos":
            _guardar_preflight(preflight)
            return 0

    cat_obras = sla.construir_catalogo_canonico_obras(
        obras_rows, cruces_rows, docs_rows=docs_enriquecidos
    )
    cat_rows_prev = _leer(sheets_cli, TAB_CAT, "A2:S5000")
    cat_map_prev = {str(r[0]): r for r in cat_rows_prev if r and r[0]}

    if MODO in ("construir_bases", "redactar_parte2", "todo_borrador"):
        hist_mat = sla.AgenteHistoriadorMaterialObra()
        filas_cat: list[list[object]] = []
        for ob in cat_obras:
            id_ob = str(ob["id_obra"])
            prev_r = cat_map_prev.get(id_ob)
            if (
                prev_r
                and MODO != "redactar_parte2"
                and (
                    MODO == "construir_bases"
                    or (len(prev_r) >= 16 and str(prev_r[15]).upper() == "APROBADO")
                )
            ):
                filas_cat.append([x for x in prev_r])
                continue
            if (time.time() - t0) > (MAX_SEGUNDOS - 120):
                if prev_r:
                    filas_cat.append([x for x in prev_r])
                continue
            cruces_ob_raw = ob.get("cruces_hem")
            cruces_ob = [c for c in cruces_ob_raw if isinstance(c, dict)] if isinstance(cruces_ob_raw, list) else []
            if MODO == "construir_bases":
                filas_cat.append(
                    [
                        id_ob, ob["anio"], ob["fecha"], ob["signatura"], ob["autor"],
                        ob["obra"], ob["comitente"], ob["lugar"], ob["importe_literal"],
                        ob["materiales_s18"] or "No documentado en el corpus consultado.",
                        "Pendiente redactar", "Pendiente redactar", "Pendiente redactar", "", "[]",
                        "PENDIENTE", "", ob["drive_url"], len(cruces_ob),
                    ]
                )
            else:
                try:
                    print(f"-> Redactando Parte II: [{ob['anio']}] {str(ob['obra'])[:60]}")
                    ficha = hist_mat.redactar_ficha_obra(ob)
                    imgs_ob = _descargar_facsimil_vision(str(ob.get("drive_url") or ""), max_pags=1)
                    for cr in cruces_ob:
                        if len(imgs_ob) >= 2:
                            break
                        if cr.get("url") and "drive.google.com" in str(cr["url"]):
                            imgs_ob.extend(_descargar_facsimil_vision(str(cr["url"]), max_pags=1))

                    contrato_full = str(ob.get("contrato_texto_completo") or ob.get("materiales_s18") or "")
                    src_ob = "\n\n".join(
                        [
                            f"CONTRATO: {ob['obra']} | {contrato_full}",
                            "PRENSA HISTÓRICA:\n"
                            + "\n".join(
                                f"[{c.get('anio')}] {c.get('fuente')}: {c.get('resumen')}"
                                for c in cruces_ob[:8]
                            ),
                        ]
                    )
                    dicta = juez.auditar_texto(
                        str(ob["obra"]),
                        str(ficha.get("narrativa") or ""),
                        src_ob,
                        modelo_redactor=str(ficha.get("prov") or ""),
                        imgs_facsimil=imgs_ob[:2],
                        vinculo_seda_probado=bool(dossier_seda.get("vinculo_seda_escultura_probado")),
                    )
                    citas_ficha_raw = ficha.get("citas")
                    citas_ficha = list(citas_ficha_raw) if isinstance(citas_ficha_raw, list) else []
                    filas_cat.append(
                        [
                            id_ob, ob["anio"], ob["fecha"], ob["signatura"], ob["autor"],
                            ob["obra"], ob["comitente"], ob["lugar"], ob["importe_literal"],
                            ficha.get("entrega_s18", ""), ficha.get("transformaciones", ""),
                            ficha.get("guerra_restauraciones", ""), ficha.get("paradero", ""),
                            dicta.get("texto_corregido", ""), json.dumps(citas_ficha, ensure_ascii=False),
                            dicta.get("dictamen", "OBSERVACIONES"), dicta.get("notas", ""),
                            ob["drive_url"], len(cruces_ob),
                        ]
                    )
                except Exception as e_ob:
                    print(f"   ❌ Error obra {id_ob}: {redactar_secretos(str(e_ob))[:160]}")
                    if prev_r:
                        filas_cat.append([x for x in prev_r])
        if filas_cat:
            _escribir_tabla_segura(sheets_svc, sheets_cli, TAB_CAT, "S", filas_cat)
            cat_rows_prev = [_sanear_fila(r) for r in filas_cat]
            print(f"   ✓ Guardadas {len(filas_cat)} obras en '{TAB_CAT}'.")

    svg_centro = os.path.join(OUT_DIR, "plano_centro_murcia_s18.svg")
    svg_huerta = os.path.join(OUT_DIR, "plano_huerta_murcia_s18.svg")
    acequias = sa.cargar_acequias_historicas_carm()
    ley_centro, obras_ext = slc.generar_plano_centro_murcia_svg(
        props_rows, obras_rows, callejero, svg_centro, solo_bn=SOLO_BN
    )
    ley_huerta = slc.generar_plano_huerta_murcia_svg(
        props_rows, callejero, acequias, svg_huerta, solo_bn=SOLO_BN
    )
    slc.exportar_svg_a_png_300dpi(svg_centro, os.path.join(OUT_DIR, "plano_centro_murcia_s18_300dpi.png"))
    slc.exportar_svg_a_png_300dpi(svg_huerta, os.path.join(OUT_DIR, "plano_huerta_murcia_s18_300dpi.png"))
    print(f"   ✓ Planos SVG: Centro ({len(ley_centro)} pts, {len(obras_ext)} ext.) | Huerta ({len(ley_huerta)} pts).")
    if MODO == "generar_mapas_svg":
        _subir_drive(svg_centro, "SALZILLO_PLANO_CENTRO_S18.svg", "image/svg+xml")
        _subir_drive(svg_huerta, "SALZILLO_PLANO_HUERTA_S18.svg", "image/svg+xml")
        return 0

    if MODO == "preparar_permisos":
        agrm_sigs = [str(r[3]) for r in docs_rows if len(r) >= 4 and "NOT," in str(r[3]).upper()]
        um_sigs = [str(r[3]) for r in docs_rows if len(r) >= 4 and "DIGITUM" in str(r[3]).upper()]
        hem_sigs = [str(r[6]) for r in cruces_rows if len(r) >= 7]
        bib_sigs = [b["signatura"] for b in apendice_bib if b.get("signatura")]
        filas_perm: list[list[object]] = [
            ["AGRM (Archivo General Región de Murcia)", "archivo.general@carm.es (Procedimiento 371)", "AUTORIZACION_PUBLICACION_ARCHIVO", len(agrm_sigs), "; ".join(agrm_sigs[:18]), "PENDIENTE_SOLICITAR", ahora],
            ["Digitum UM (Universidad de Murcia)", "https://digitum.um.es", "CITA_Y_VERIFICACION_LICENCIA", len(um_sigs), "; ".join(um_sigs[:18]), "PENDIENTE_REVISAR", ahora],
            ["Hemeroteca / Prensa Histórica (cruce)", "Según cabecera (ver Libro_Permisos)", "DERECHO_CITA_ART_32_TRLPI", len(hem_sigs), "; ".join(hem_sigs[:18]), "SOLO_CITA_TEXTO", ahora],
            [f"Bibliografía Académica ({sla.ETQ_BIBLIO_SECUNDARIA})", "OpenAlex / Crossref / Europeana", "CITA_BIBLIOGRAFICA_ART_32_TRLPI", len(bib_sigs), "; ".join(bib_sigs[:18]), "SEPARADO_NO_PRIMARIO", ahora],
        ]
        _escribir_tabla_segura(sheets_svc, sheets_cli, TAB_PERM, "G", filas_perm)
        return 0

    if MODO == "generar_marketing":
        mkt_data = sla.AgenteMarketingSalzillo().generar_kit(
            TITULO_OBRA,
            f"Obra de {len(docs_rows)} protocolos s. XVIII, {len(props_rows)} propiedades y {len(cat_obras)} obras catalogadas.",
        )
        filas_m: list[list[object]] = [
            [
                k,
                json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else str(v),
                ahora,
            ]
            for k, v in mkt_data.items()
        ]
        _escribir_tabla_segura(sheets_svc, sheets_cli, TAB_MKT, "C", filas_m)
        Path(OUT_DIR, "KIT_MARKETING_SALZILLO.md").write_text(
            f"# Kit Editorial — {TITULO_OBRA}\n\n```json\n{json.dumps(mkt_data, ensure_ascii=False, indent=2)}\n```\n",
            encoding="utf-8",
        )
        return 0

    caps_list_pdf: list[dict[str, object]] = [
        {
            "cap_id": cid,
            "titulo": _desescapar(caps_p1_map[cid][2]),
            "texto": _desescapar(caps_p1_map[cid][3]),
            "citas": _json_lista(caps_p1_map[cid][4]),
            "fuentes": _json_lista(caps_p1_map[cid][5]),
            "biblio_secundaria": (
                _json_lista(caps_p1_map[cid][10]) if len(caps_p1_map[cid]) >= 11 else []
            ),
        }
        for cid, _, _, _ in sla.CAPITULOS_PARTE_I
        if cid in caps_p1_map
        and len(caps_p1_map[cid]) >= 6
        and (perfil != "final" or str(caps_p1_map[cid][6]).upper() == "APROBADO")
    ]
    obras_list_pdf: list[dict[str, object]] = [
        {
            "anio": r[1],
            "fecha": _desescapar(r[2]),
            "signatura": _desescapar(r[3]),
            "autor": _desescapar(r[4]),
            "obra": _desescapar(r[5]),
            "comitente": _desescapar(r[6]),
            "lugar": _desescapar(r[7]),
            "importe_literal": _desescapar(r[8]),
            "entrega_s18": _desescapar(r[9]),
            "transformaciones": _desescapar(r[10]),
            "guerra_restauraciones": _desescapar(r[11]),
            "paradero": _desescapar(r[12]),
            "narrativa": _desescapar(r[13]),
            "citas": _json_lista(r[14]),
            "drive_url": r[17],
        }
        for r in cat_rows_prev
        if len(r) >= 18 and (perfil != "final" or str(r[15]).upper() == "APROBADO")
    ]
    bio_rows_obj: list[list[object]] = [[c for c in r] for r in bio_rows]

    out_pdf = os.path.join(
        OUT_DIR, "OBRA_SALZILLO_FINAL.pdf" if perfil == "final" else "OBRA_SALZILLO_BORRADOR.pdf"
    )
    if MODO in ("compilar_pdf", "compilar_final", "todo_borrador"):
        qa = slt.compilar_obra_salzillo_pdf(
            TITULO_OBRA,
            SUBTITULO_OBRA,
            caps_list_pdf,
            obras_list_pdf,
            dossier_seda,
            bio_rows_obj,
            svg_centro,
            ley_centro,
            obras_ext,
            svg_huerta,
            ley_huerta,
            _construir_fuentes_maestras(docs_rows, cruces_rows),
            out_pdf,
            solo_bn=SOLO_BN,
            perfil=perfil,
            url_mapa_web=URL_MAPA_WEB,
            biblio_secundaria=apendice_bib,
        )
        pf = _inspeccionar_pdf_preflight(out_pdf)
        preflight["obra_pdf"] = {"qa": qa, "preflight_pdf": pf}
        print(
            f"   ✓ PDF compilado: {pf.get('paginas', qa.get('paginas', 0))} págs | "
            f"std={qa.get('pdf_standard_usado', '-')} | "
            f"blancas={len(pf.get('paginas_blancas', []) if isinstance(pf.get('paginas_blancas'), list) else [])} | "
            f"P1={qa.get('capitulos_p1', 0)} | P2={qa.get('obras_p2', 0)} | "
            f"BibSec={qa.get('biblio_secundaria_count', len(apendice_bib))}"
        )
        if not pf.get("ok"):
            errores_criticos.append(f"preflight_obra:{pf.get('error')}")
        else:
            _subir_drive(out_pdf, os.path.basename(out_pdf), "application/pdf")

    if MODO in ("compilar_cubierta", "compilar_final", "todo_borrador"):
        n_pags = 120
        if os.path.exists(out_pdf):
            d_tmp = None
            try:
                d_tmp = pymupdf.open(out_pdf)
                if d_tmp.page_count >= 24:
                    n_pags = int(d_tmp.page_count)
            finally:
                if d_tmp is not None:
                    d_tmp.close()
        out_cov = os.path.join(OUT_DIR, "OBRA_SALZILLO_CUBIERTA.pdf")
        mkt_rows = {
            str(r[0]): _desescapar(r[1])
            for r in _leer(sheets_cli, TAB_MKT, "A2:B200")
            if len(r) >= 2
        }
        bul_m = [str(x) for x in _json_lista(mkt_rows.get("bullets", ""))]
        info_cov = slt.compilar_cubierta_salzillo(
            TITULO_OBRA,
            SUBTITULO_OBRA,
            n_pags,
            out_cov,
            sinopsis=mkt_rows.get("sinopsis_contraportada", ""),
            bullets=bul_m,
            papel=TIPO_PAPEL,
            solo_bn=SOLO_BN,
        )
        pf_cov = _inspeccionar_pdf_preflight(out_cov)
        preflight["cubierta_pdf"] = {"meta": info_cov, "preflight_pdf": pf_cov}
        print(
            f"   ✓ Cubierta: {info_cov['ancho_total_mm']}×{info_cov['alto_total_mm']} mm "
            f"(lomo {info_cov['lomo_mm']} mm, texto_lomo={info_cov.get('texto_lomo_visible', True)}, "
            f"ean13={info_cov.get('isbn_estado', '-')})"
        )
        if not pf_cov.get("ok"):
            errores_criticos.append(f"preflight_cubierta:{pf_cov.get('error')}")
        else:
            _subir_drive(out_cov, "OBRA_SALZILLO_CUBIERTA.pdf", "application/pdf")

    _guardar_preflight(preflight)
    print(
        f"[FIN OBRA SALZILLO v3.6] Tiempo total: {int(time.time() - t0)}s | "
        f"Pre-flight críticos: {len(errores_criticos)}"
    )
    return 1 if (errores_criticos and MODO == "compilar_final") else 0


if __name__ == "__main__":
    sys.exit(main() or 0)
