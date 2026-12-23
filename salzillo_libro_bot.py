import base64
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pymupdf
import requests
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

import salzillo_agentes as sa
import salzillo_buscador_lagunas as sbl
import salzillo_libro_agentes as sla
import salzillo_libro_cartografia_svg as slc
import salzillo_libro_typst as slt

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
LIBRO_SALZILLO_FOLDER_ID = (
    os.environ.get("LIBRO_SALZILLO_FOLDER_ID", "").strip()
    or os.environ.get("DRIVE_FOLDER_ID", "").strip()
    or "INVESTIGACION_SALZILLO"
)

MODO = os.environ.get("MODO_LIBRO_SALZILLO", "todo_borrador").strip().lower()
SOLO_BN = os.environ.get("SOLO_BN", "bn_imprenta").strip().lower() in ("1", "true", "si", "sí", "bn_imprenta", "bn")
TIPO_PAPEL = os.environ.get("TIPO_PAPEL", "ahuesado_90g").strip()
MAX_SEGUNDOS = max(180, int(os.environ.get("MAX_SEGUNDOS_TURNO", "780") or 780))
URL_MAPA_WEB = os.environ.get("URL_MAPA_SALZILLO_WEB", "").strip()

TITULO_OBRA = os.environ.get("SALZILLO_TITULO", "Francisco Salzillo: Biografía y Catálogo Razonado Documental").strip()
SUBTITULO_OBRA = os.environ.get("SALZILLO_SUBTITULO", "De los protocolos del siglo XVIII a la prensa histórica (1698–1835)").strip()

TAB_DOCS = "Salzillo_Documentos"
TAB_PROPS = "Salzillo_Propiedades"
TAB_OBRAS = "Salzillo_Obras_Contratos"
TAB_CALLEJERO = "Salzillo_Callejero"
TAB_CRUCE = sbl.TAB_HEM_CRUCE

TAB_BIO = "Salzillo_Biografias_Entorno"
TAB_CAT = "Salzillo_Obras_Catalogo"
TAB_CAPS = "Salzillo_Libro_Capitulos"
TAB_PERM = "Salzillo_Libro_Permisos"
TAB_MKT = "Salzillo_Libro_Marketing"

OUT_DIR = os.path.join(os.getcwd(), "out_libro_salzillo")
_CACHE_FACSIMILES = {}
_CACHE_TXT_DRIVE = {}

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
        except (requests.exceptions.RequestException, TimeoutError, OSError) as e_net:
            if intento < 3:
                time.sleep(6 * (intento + 1))
                continue
            print(f"   ⚠️ Error red Sheets: {e_net}")
            raise


def _sanear_fila(fila: list) -> list:
    out = []
    for x in fila:
        if x is None:
            out.append("")
        elif isinstance(x, (int, float, bool)):
            out.append(x)
        else:
            out.append(str(x)[:45000])
    return out


def _leer(sheets_svc, rango: str) -> list[list]:
    try:
        return _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=rango)).get("values", [])
    except Exception:
        return []


def _descargar_facsimil_vision(drive_url: str, max_pags: int = 1) -> list[bytes]:
    u = str(drive_url or "").strip()
    if not u:
        return []
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", u) or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", u)
    if not m:
        return []
    fid = m.group(1)
    if fid in _CACHE_FACSIMILES:
        return _CACHE_FACSIMILES[fid]

    imgs = []
    try:
        s = cffi_requests.Session(impersonate="chrome")
        r = s.get(f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t", timeout=28)
        if r.status_code == 200 and len(r.content) > 1500 and "text/html" not in (r.headers.get("content-type") or "").lower():
            if r.content.startswith(b"%PDF-"):
                doc = pymupdf.open(stream=r.content, filetype="pdf")
                try:
                    for i in range(min(len(doc), max_pags)):
                        imgs.append(doc[i].get_pixmap(dpi=150, alpha=False).tobytes("jpeg"))
                finally:
                    doc.close()
            else:
                imgs.append(r.content)
    except Exception as e:
        print(f"   ⚠️ No se pudo descargar facsímil {fid[:8]} para Visión: {e}")
    _CACHE_FACSIMILES[fid] = imgs
    return imgs


def _leer_transcripcion_completa_drive(texto_celda: str) -> str:
    """Descarga el _TRANSCRIPCION.txt completo desde Drive para no recortar folios intermedios."""
    txt = str(texto_celda or "")
    m = re.search(r"\[Transcripci[oó]n completa \(\.txt\):\s*(https://drive\.google\.com/[^\s\]]+)", txt)
    if not m:
        return txt
    u = m.group(1)
    m_id = re.search(r"/d/([a-zA-Z0-9_-]{15,})", u) or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", u)
    if not m_id:
        return txt
    fid = m_id.group(1)
    if fid in _CACHE_TXT_DRIVE:
        return _CACHE_TXT_DRIVE[fid] or txt
    try:
        r = cffi_requests.Session(impersonate="chrome").get(
            f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t",
            timeout=20,
        )
        if r.status_code == 200 and len(r.content) > 200 and "text/html" not in (r.headers.get("content-type") or "").lower():
            full = r.content.decode("utf-8", errors="ignore").strip()
            _CACHE_TXT_DRIVE[fid] = full
            return full
    except Exception:
        pass
    _CACHE_TXT_DRIVE[fid] = ""
    return txt


def asegurar_pestanas(sheets_svc) -> dict:
    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    ids = {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta.get("sheets", [])}
    esquemas = {
        TAB_BIO: ["ID_Persona", "Nombre", "Rol", "Anios_Doc", "Hechos_Verificados", "Signaturas", "Estado_Paleografico", "Modelo_IA"],
        TAB_CAT: ["ID_Obra", "Anio", "Fecha", "Signatura", "Autor", "Obra", "Comitente", "Lugar", "Importe_Literal", "Entrega_S18", "Transformaciones_XIX_XXI", "Guerra_1936_Restauraciones", "Paradero_Actual", "Narrativa_Material", "Citas_JSON", "Dictamen_Juez", "Notas_Juez", "URL_Drive", "Cruces_Hem_Count"],
        TAB_CAPS: ["Cap_ID", "Parte", "Titulo", "Texto_Narrativo", "Citas_JSON", "Fuentes_JSON", "Dictamen_Juez", "Notas_Juez", "Vision_Usada", "Actualizado_ES"],
        TAB_PERM: ["Archivo_Titular", "Canal_Oficial", "Tipo_Tramite", "Num_Docs", "Signaturas_Resumen", "Estado", "Actualizado_ES"],
        TAB_MKT: ["Campo", "Contenido", "Actualizado_ES"],
    }
    for nom, cols in esquemas.items():
        if nom not in ids:
            resp = _sheets_exec(sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": nom}}}]}))
            ids[nom] = resp["replies"][0]["addSheet"]["properties"]["sheetId"]
            _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{nom}'!A1", valueInputOption="RAW", body={"values": [cols]}))
    return ids


def _subir_drive(path_file: str, nombre: str, mime: str) -> str:
    if not DRIVE_UPLOAD_URL or not os.path.exists(path_file):
        return ""
    with open(path_file, "rb") as f:
        raw = f.read()
    if len(raw) > 22_000_000:
        print(f"   ⚠️ {nombre} supera 22 MB ({len(raw) // 1048576} MB); se conserva en Artifacts.")
        return ""
    pay = {
        "folderId": LIBRO_SALZILLO_FOLDER_ID,
        "fileName": nombre,
        "mimeType": mime,
        "fileBase64": base64.b64encode(raw).decode("utf-8"),
    }
    if WEBAPP_SECRET:
        pay["secret"] = WEBAPP_SECRET
    for intento in range(2):
        try:
            r = requests.post(DRIVE_UPLOAD_URL, json=pay, allow_redirects=True, timeout=(15, 110))
            if r.status_code == 200 and r.text.strip().startswith("{"):
                return str(r.json().get("url") or "")
        except Exception as e:
            print(f"   ⚠️ Error subiendo {nombre} a Drive (intento {intento + 1}): {e}")
        time.sleep(3)
    return ""


def _cargar_callejero(sheets_svc) -> list[dict]:
    out = []
    for r in _leer(sheets_svc, f"'{TAB_CALLEJERO}'!A2:H"):
        if len(r) >= 6 and sa._coord_valida_murcia(r[4], r[5]):
            out.append({
                "toponimo": r[0], "tipo": r[1], "parroquia": r[2],
                "actual": r[3], "lat": str(r[4]), "lon": str(r[5]), "notas": r[7] if len(r) > 7 else "",
            })
    return out


def _construir_fuentes_maestras(docs_rows: list, cruces_rows: list) -> list[dict]:
    out, vistos = [], set()
    for r in docs_rows or []:
        if len(r) >= 8:
            k = (str(r[1]), str(r[3]))
            if k not in vistos:
                vistos.add(k)
                out.append({"anio": str(r[1]), "sig": str(r[3]), "desc": f"Protocolo — {str(r[5])} | {str(r[7])[:110]}"})
    for r in cruces_rows or []:
        if len(r) >= 7 and str(r[13] if len(r) > 13 else "").upper() != "DESCARTADO":
            k = (str(r[3]), str(r[6]))
            if k not in vistos:
                vistos.add(k)
                out.append({"anio": str(r[3] or "s/f"), "sig": f"{r[5]} ({r[6]})", "desc": f"Hemeroteca — {str(r[7])[:90]}"})
    out.sort(key=lambda x: (str(x["anio"] or "9999"), x["sig"]))
    return out


def main() -> int:
    t0 = time.time()
    os.makedirs(OUT_DIR, exist_ok=True)
    perfil = "final" if MODO == "compilar_final" else "borrador"
    print("==========================================================")
    print("  OBRA BIOGRÁFICA Y CATÁLOGO DOCUMENTAL — SALZILLO v3")
    print(f"  Modo: {MODO} | Perfil: {perfil} | B&N: {SOLO_BN} | Papel: {TIPO_PAPEL}")
    print("==========================================================")

    sa_json = json.loads(SA_KEY_RAW)
    creds = service_account.Credentials.from_service_account_info(sa_json, scopes=["https://www.googleapis.com/auth/spreadsheets"])
    sheets_svc = build("sheets", "v4", credentials=creds)
    asegurar_pestanas(sheets_svc)

    docs_rows = _leer(sheets_svc, f"'{TAB_DOCS}'!A2:N")
    props_rows = _leer(sheets_svc, f"'{TAB_PROPS}'!A2:Q")
    obras_rows = _leer(sheets_svc, f"'{TAB_OBRAS}'!A2:L")
    cruces_rows = _leer(sheets_svc, f"'{TAB_CRUCE}'!A2:N")
    callejero = _cargar_callejero(sheets_svc)
    dossier_seda = sla.construir_dossier_seda_y_economia(props_rows, obras_rows)
    ahora = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")

    # Enriquecer en memoria los textos completos .txt desde Drive (sin reescribir Sheets)
    docs_enriquecidos = []
    if MODO in ("construir_bases", "redactar_parte1", "todo_borrador"):
        for r in docs_rows:
            rn = list(r)
            if len(rn) >= 9:
                rn[8] = _leer_transcripcion_completa_drive(rn[8])
            docs_enriquecidos.append(rn)
    else:
        docs_enriquecidos = docs_rows

    # 1. Base prosopográfica (preserva filas ya marcadas CONFIRMADO por el editor)
    bio_rows = _leer(sheets_svc, f"'{TAB_BIO}'!A2:H")
    if MODO in ("construir_bases", "todo_borrador"):
        print("-> Construyendo Salzillo_Biografias_Entorno...")
        confirmadas_map = {
            sla._limpiar(r[1]): r for r in bio_rows
            if len(r) >= 7 and str(r[6]).upper() == "CONFIRMADO" and str(r[7] if len(r) > 7 else "").upper() == "HUMANO"
        }
        bio_nuevas = sla.extraer_biografias_entorno(docs_enriquecidos, props_rows, obras_rows)
        if bio_nuevas:
            combinadas = []
            vistas_b = set()
            for r in confirmadas_map.values():
                vistas_b.add(sla._limpiar(r[1]))
                combinadas.append(_sanear_fila(r))
            for r in bio_nuevas:
                k_b = sla._limpiar(r[1])
                if k_b not in vistas_b:
                    vistas_b.add(k_b)
                    combinadas.append(_sanear_fila(r))
            _sheets_exec(sheets_svc.spreadsheets().values().clear(spreadsheetId=SHEET_ID, range=f"'{TAB_BIO}'!A2:H"))
            _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_BIO}'!A2:H{len(combinadas) + 1}", valueInputOption="RAW", body={"values": combinadas}))
            bio_rows = combinadas
            print(f"   ✓ Guardadas {len(combinadas)} personas documentadas.")

    # 2. Parte I — Prosa literaria continua + Pulidor Anti-IA + Juez con Visión REAL + Renumeración [S#] exacta
    narrador = sla.AgenteNarradorSalzillo()
    juez = sla.AgenteJuezSalzillo()
    caps_p1_guardados = _leer(sheets_svc, f"'{TAB_CAPS}'!A2:J")
    caps_p1_map = {str(r[0]): r for r in caps_p1_guardados if r and str(r[0]).startswith("p1_")}
    personajes_presentados = [str(r[1]) for r in bio_rows if len(r) >= 2 and str(r[1]).strip()]

    if MODO in ("redactar_parte1", "todo_borrador"):
        continuidad = ""
        for cap_id, cap_tit, rango, kws in sla.CAPITULOS_PARTE_I:
            prev_rc = caps_p1_map.get(cap_id)
            if prev_rc and len(prev_rc) >= 7 and str(prev_rc[6]).upper() == "APROBADO" and MODO != "redactar_parte1":
                continuidad = str(prev_rc[3])[-420:]
                continue
            if (time.time() - t0) > (MAX_SEGUNDOS - 140):
                break
            print(f"-> Redactando Parte I: {cap_tit}")
            borr = narrador.redactar_capitulo_biografico(
                cap_id, cap_tit, rango, kws, docs_enriquecidos, props_rows, obras_rows, dossier_seda,
                continuidad_previa=continuidad,
                personajes_ya_presentados=(personajes_presentados if continuidad else []),
            )
            if borr.get("sin_fuentes") or not borr.get("texto"):
                print("   (Sin fuentes suficientes aún para este tramo.)")
                continue

            imgs_juez = []
            for u_fac in (borr.get("urls_facsimil_juez") or [])[:2]:
                imgs_juez.extend(_descargar_facsimil_vision(u_fac, max_pags=1))
            src_juez = "\n".join(f"[{f['ref']}] {f['anio']} {f['sig']}: {f['texto'][:850]}" for f in borr["fuentes"])
            dicta = juez.auditar_texto(
                cap_tit, borr["texto"], src_juez,
                modelo_redactor=borr["prov"],
                imgs_facsimil=imgs_juez[:2],
                vinculo_seda_probado=dossier_seda["vinculo_seda_escultura_probado"],
            )
            txt_final, fuentes_finales = sla.renumerar_fuentes_citadas(dicta["texto_corregido"], borr["fuentes"])
            citas_finales = sla._extraer_citas_de_prosa(txt_final, borr.get("dossier_txt") or src_juez) or borr["citas"]
            vis_etq = f"SÍ ({len(imgs_juez[:2])} img)" if dicta["vision_usada"] else "NO"

            fila_c = _sanear_fila([
                cap_id, "PARTE_I", cap_tit, txt_final,
                json.dumps(citas_finales, ensure_ascii=False),
                json.dumps([{"ref": f["ref"], "anio": f["anio"], "sig": f["sig"], "tipo": f["tipo"], "url": f["url"]} for f in fuentes_finales], ensure_ascii=False),
                dicta["dictamen"], dicta["notas"], vis_etq, ahora,
            ])
            caps_p1_map[cap_id] = fila_c
            continuidad = txt_final[-420:]
            print(f"   ✓ {cap_id}: {dicta['dictamen']} | Visión: {vis_etq} | {len(txt_final.split())} pal. | {len(fuentes_finales)} fuentes [S1..S{len(fuentes_finales)}]")

        filas_caps = list(caps_p1_map.values())
        if filas_caps:
            _sheets_exec(sheets_svc.spreadsheets().values().clear(spreadsheetId=SHEET_ID, range=f"'{TAB_CAPS}'!A2:J"))
            _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_CAPS}'!A2:J{len(filas_caps) + 1}", valueInputOption="RAW", body={"values": filas_caps}))

    # 3. Parte II — Vida posterior de cada escultura + Juez con Visión REAL
    cat_obras = sla.construir_catalogo_canonico_obras(obras_rows, cruces_rows)
    cat_rows_prev = _leer(sheets_svc, f"'{TAB_CAT}'!A2:S")
    cat_map_prev = {str(r[0]): r for r in cat_rows_prev if r and r[0]}

    if MODO in ("construir_bases", "redactar_parte2", "todo_borrador"):
        hist_mat = sla.AgenteHistoriadorMaterialObra()
        filas_cat = []
        for ob in cat_obras:
            prev_r = cat_map_prev.get(ob["id_obra"])
            if prev_r and MODO != "redactar_parte2" and (MODO == "construir_bases" or (len(prev_r) >= 16 and str(prev_r[15]).upper() == "APROBADO")):
                filas_cat.append(prev_r)
                continue
            if (time.time() - t0) > (MAX_SEGUNDOS - 120):
                if prev_r:
                    filas_cat.append(prev_r)
                continue
            if MODO == "construir_bases":
                filas_cat.append(_sanear_fila([
                    ob["id_obra"], ob["anio"], ob["fecha"], ob["signatura"], ob["autor"], ob["obra"],
                    ob["comitente"], ob["lugar"], ob["importe_literal"], ob["materiales_s18"] or "No documentado en el corpus consultado.",
                    "Pendiente redactar", "Pendiente redactar", "Pendiente redactar", "", "[]",
                    "PENDIENTE", "", ob["drive_url"], len(ob["cruces_hem"]),
                ]))
            else:
                print(f"-> Redactando Parte II: [{ob['anio']}] {ob['obra'][:60]}")
                ficha = hist_mat.redactar_ficha_obra(ob)
                imgs_ob = _descargar_facsimil_vision(ob.get("drive_url") or "", max_pags=1)
                for cr in ob.get("cruces_hem") or []:
                    if len(imgs_ob) >= 2:
                        break
                    if cr.get("url") and "drive.google.com" in cr["url"]:
                        imgs_ob.extend(_descargar_facsimil_vision(cr["url"], max_pags=1))
                src_ob = f"{ob['obra']} | {ob['materiales_s18']} | " + " | ".join(c["resumen"] for c in ob["cruces_hem"][:6])
                dicta = juez.auditar_texto(
                    ob["obra"], ficha["narrativa"], src_ob,
                    modelo_redactor=ficha["prov"],
                    imgs_facsimil=imgs_ob[:2],
                    vinculo_seda_probado=dossier_seda["vinculo_seda_escultura_probado"],
                )
                filas_cat.append(_sanear_fila([
                    ob["id_obra"], ob["anio"], ob["fecha"], ob["signatura"], ob["autor"], ob["obra"],
                    ob["comitente"], ob["lugar"], ob["importe_literal"], ficha["entrega_s18"],
                    ficha["transformaciones"], ficha["guerra_restauraciones"], ficha["paradero"],
                    dicta["texto_corregido"], json.dumps(ficha["citas"], ensure_ascii=False),
                    dicta["dictamen"], dicta["notas"], ob["drive_url"], len(ob["cruces_hem"]),
                ]))
        if filas_cat:
            _sheets_exec(sheets_svc.spreadsheets().values().clear(spreadsheetId=SHEET_ID, range=f"'{TAB_CAT}'!A2:S"))
            _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_CAT}'!A2:S{len(filas_cat) + 1}", valueInputOption="RAW", body={"values": filas_cat}))
            cat_rows_prev = filas_cat
            print(f"   ✓ Guardadas {len(filas_cat)} obras en '{TAB_CAT}'.")

    # 4. Planos vectoriales SVG (Centro + Huerta) + PNG 300 DPI
    svg_centro = os.path.join(OUT_DIR, "plano_centro_murcia_s18.svg")
    svg_huerta = os.path.join(OUT_DIR, "plano_huerta_murcia_s18.svg")
    acequias = sa.cargar_acequias_historicas_carm()
    ley_centro, obras_ext = slc.generar_plano_centro_murcia_svg(props_rows, obras_rows, callejero, svg_centro, solo_bn=SOLO_BN)
    ley_huerta = slc.generar_plano_huerta_murcia_svg(props_rows, callejero, acequias, svg_huerta, solo_bn=SOLO_BN)
    slc.exportar_svg_a_png_300dpi(svg_centro, os.path.join(OUT_DIR, "plano_centro_murcia_s18_300dpi.png"))
    slc.exportar_svg_a_png_300dpi(svg_huerta, os.path.join(OUT_DIR, "plano_huerta_murcia_s18_300dpi.png"))
    print(f"   ✓ Planos SVG generados: Centro ({len(ley_centro)} puntos, {len(obras_ext)} ext.) | Huerta ({len(ley_huerta)} puntos).")
    if MODO == "generar_mapas_svg":
        _subir_drive(svg_centro, "SALZILLO_PLANO_CENTRO_S18.svg", "image/svg+xml")
        _subir_drive(svg_huerta, "SALZILLO_PLANO_HUERTA_S18.svg", "image/svg+xml")
        return 0

    # 5. Permisos legales agrupados
    if MODO == "preparar_permisos":
        agrm_sigs = [str(r[3]) for r in docs_rows if len(r) >= 4 and "NOT," in str(r[3]).upper()]
        um_sigs = [str(r[3]) for r in docs_rows if len(r) >= 4 and "DIGITUM" in str(r[3]).upper()]
        hem_sigs = [str(r[6]) for r in cruces_rows if len(r) >= 7]
        filas_perm = [
            ["AGRM (Archivo General Región de Murcia)", "archivo.general@carm.es (Procedimiento 371)", "AUTORIZACION_PUBLICACION_ARCHIVO", len(agrm_sigs), "; ".join(agrm_sigs[:18]), "PENDIENTE_SOLICITAR", ahora],
            ["Digitum UM (Universidad de Murcia)", "https://digitum.um.es", "CITA_Y_VERIFICACION_LICENCIA", len(um_sigs), "; ".join(um_sigs[:18]), "PENDIENTE_REVISAR", ahora],
            ["Hemeroteca / Prensa Histórica (cruce)", "Según cabecera (ver Libro_Permisos)", "DERECHO_CITA_ART_32_TRLPI", len(hem_sigs), "; ".join(hem_sigs[:18]), "SOLO_CITA_TEXTO", ahora],
        ]
        _sheets_exec(sheets_svc.spreadsheets().values().clear(spreadsheetId=SHEET_ID, range=f"'{TAB_PERM}'!A2:G"))
        _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_PERM}'!A2:G{len(filas_perm) + 1}", valueInputOption="RAW", body={"values": filas_perm}))
        print(f"   ✓ Dossier de permisos guardado en '{TAB_PERM}'.")
        return 0

    # 6. Marketing
    if MODO == "generar_marketing":
        resumen_m = f"Obra de {len(docs_rows)} protocolos s. XVIII, {len(props_rows)} propiedades ({dossier_seda['casas']} casas, {dossier_seda['huertos_morerales']} huertos, {dossier_seda['registros_seda']} registros seda/moreras) y {len(cat_obras)} obras catalogadas con rastro hemerográfico s. XIX–XXI."
        mkt_data = sla.AgenteMarketingSalzillo().generar_kit(TITULO_OBRA, resumen_m)
        filas_m = [[k, json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else str(v), ahora] for k, v in mkt_data.items()]
        if filas_m:
            _sheets_exec(sheets_svc.spreadsheets().values().clear(spreadsheetId=SHEET_ID, range=f"'{TAB_MKT}'!A2:C"))
            _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_MKT}'!A2:C{len(filas_m) + 1}", valueInputOption="RAW", body={"values": filas_m}))
        with open(os.path.join(OUT_DIR, "KIT_MARKETING_SALZILLO.md"), "w", encoding="utf-8") as fm:
            fm.write(f"# Kit Editorial — {TITULO_OBRA}\n\n```json\n{json.dumps(mkt_data, ensure_ascii=False, indent=2)}\n```\n")
        print("   ✓ Kit de Marketing guardado.")
        return 0

    # 7. Compilación Typst 17×24 cm + Cubierta
    caps_list_pdf = []
    for cap_id, _, _, _ in sla.CAPITULOS_PARTE_I:
        rc = caps_p1_map.get(cap_id)
        if not rc or len(rc) < 6:
            continue
        if perfil == "final" and str(rc[6]).upper() != "APROBADO":
            continue
        caps_list_pdf.append({
            "cap_id": cap_id, "titulo": rc[2], "texto": rc[3],
            "citas": json.loads(rc[4] or "[]"), "fuentes": json.loads(rc[5] or "[]"),
        })

    obras_list_pdf = []
    for r in cat_rows_prev:
        if len(r) < 18:
            continue
        if perfil == "final" and str(r[15]).upper() != "APROBADO":
            continue
        obras_list_pdf.append({
            "anio": r[1], "fecha": r[2], "signatura": r[3], "autor": r[4], "obra": r[5],
            "comitente": r[6], "lugar": r[7], "importe_literal": r[8],
            "entrega_s18": r[9], "transformaciones": r[10], "guerra_restauraciones": r[11],
            "paradero": r[12], "narrativa": r[13], "citas": json.loads(r[14] or "[]"),
            "drive_url": r[17],
        })

    out_pdf = os.path.join(OUT_DIR, "OBRA_SALZILLO_FINAL.pdf" if perfil == "final" else "OBRA_SALZILLO_BORRADOR.pdf")
    fuentes_m = _construir_fuentes_maestras(docs_rows, cruces_rows)

    if MODO in ("compilar_pdf", "compilar_final", "todo_borrador"):
        qa = slt.compilar_obra_salzillo_pdf(
            TITULO_OBRA, SUBTITULO_OBRA, caps_list_pdf, obras_list_pdf,
            dossier_seda, bio_rows, svg_centro, ley_centro, obras_ext,
            svg_huerta, ley_huerta, fuentes_m, out_pdf,
            solo_bn=SOLO_BN, perfil=perfil, url_mapa_web=URL_MAPA_WEB,
        )
        print(f"   ✓ PDF compilado: {out_pdf} ({qa['paginas']} págs | P1={qa['capitulos_p1']} caps | P2={qa['obras_p2']} obras)")
        u_pdf = _subir_drive(out_pdf, os.path.basename(out_pdf), "application/pdf")
        if u_pdf:
            print(f"   ✓ Subido a Drive: {u_pdf}")

    if MODO in ("compilar_cubierta", "compilar_final", "todo_borrador"):
        n_pags = 120
        if os.path.exists(out_pdf):
            d_tmp = pymupdf.open(out_pdf)
            n_pags = d_tmp.page_count
            d_tmp.close()
        out_cov = os.path.join(OUT_DIR, "OBRA_SALZILLO_CUBIERTA.pdf")
        mkt_rows = {str(r[0]): str(r[1]) for r in _leer(sheets_svc, f"'{TAB_MKT}'!A2:B") if len(r) >= 2}
        sin_m = mkt_rows.get("sinopsis_contraportada", "")
        bul_m = []
        if mkt_rows.get("bullets"):
            try:
                bul_m = json.loads(mkt_rows["bullets"])
            except Exception:
                bul_m = []
        info_cov = slt.compilar_cubierta_salzillo(
            TITULO_OBRA, SUBTITULO_OBRA, n_pags, out_cov,
            sinopsis=sin_m, bullets=bul_m, papel=TIPO_PAPEL, solo_bn=SOLO_BN,
        )
        print(f"   ✓ Cubierta generada: {info_cov['ancho_total_mm']}×{info_cov['alto_total_mm']} mm (lomo {info_cov['lomo_mm']} mm)")
        u_cov = _subir_drive(out_cov, "OBRA_SALZILLO_CUBIERTA.pdf", "application/pdf")
        if u_cov:
            print(f"   ✓ Cubierta en Drive: {u_cov}")

    print(f"[FIN OBRA SALZILLO v3] Tiempo total: {int(time.time() - t0)}s")
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
