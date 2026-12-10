import os
import re
import io
import sys
import json
import time
import unicodedata
import requests
from datetime import datetime
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

import ia_comite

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
REINICIAR_CURSOR = os.environ.get("REINICIAR_CURSOR", "false").strip().lower() == "true"
FORZAR_TODO = os.environ.get("FORZAR_TODO", "false").strip().lower() == "true"

MAX_FILAS_LOTE = int(os.environ.get("MAX_FILAS_LOTE", "10") or 10)
MAX_SEGUNDOS = int(os.environ.get("MAX_SEGUNDOS", "320") or 320)

OTROS_MUNICIPIOS = {
    "cartagena", "lorca", "villena", "alicante", "orihuela", "elche", "albacete",
    "cieza", "jumilla", "yecla", "totana", "caravaca", "cehegin", "cehegín",
    "mula", "alcantarilla", "molina de segura", "aguilas", "águilas", "fortuna",
    "voz de fortuna", "sodales", "marrajos", "californios", "paso azul", "paso blanco",
}

MARCADORES_MURCIA_CAPITAL = {
    "ciudad de murcia", "murcia capital", "cabildo superior de cofradias de murcia",
    "san nicolas", "san antolin", "san andres", "san bartolome", "san esteban",
    "san lorenzo", "santa eulalia", "santa catalina", "el carmen", "san juan de dios",
    "capuchinos", "iglesia de jesus", "museo salzillo", "los coloraos", "los salzillos",
}

KEYWORDS_COFRADES = {
    "semana santa", "cofradia", "cofradía", "procesion", "procesión", "nazareno",
    "estante", "cabo de andas", "salzillo", "trono", "paso", "capuz", "túnica",
    "tunica", "coloraos", "sangre", "perdon", "perdón", "jesus", "jesús", "rescate",
}

COFRADIAS_OFICIALES = [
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
    ("otros", "General / Cabildo"),
]

SA_KEY_JSON = json.loads(SA_KEY_RAW)
SCOPES = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.readonly"]
creds = service_account.Credentials.from_service_account_info(SA_KEY_JSON, scopes=SCOPES)
sheets_svc = build("sheets", "v4", credentials=creds)
drive_svc = build("drive", "v3", credentials=creds)


def _limpiar(txt: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn").lower().strip()


def _clave_cofradia(txt: str) -> str:
    t = _limpiar(txt)
    if "amparo" in t or "san nicolas" in t: return "amparo"
    if "capuchino" in t or "cofradia de la fe" in t or re.search(r"\bfe\b", t): return "fe"
    if "caridad" in t: return "caridad"
    if "esperanza" in t or "san pedro" in t: return "esperanza"
    if "perdon" in t or "antolin" in t or "las colas" in t: return "perdon"
    if "salud" in t: return "salud"
    if "yacente" in t or "soledad" in t or "san juan de dios" in t: return "yacente"
    if "rescate" in t or "san juan" in t: return "rescate"
    if "sangre" in t or "colorao" in t: return "sangre"
    if "refugio" in t or "silencio" in t: return "refugio"
    if "jesus" in t or "salzillo" in t or "nazareno" in t or "moraos" in t: return "jesus"
    if "misericordia" in t or "san esteban" in t: return "misericordia"
    if "servitas" in t or "angustias" in t: return "servitas"
    if "sepulcro" in t or "entierro" in t: return "sepulcro"
    if "resucitado" in t or "resurreccion" in t: return "resucitado"
    return "otros"


def _normalizar_cofradia_oficial(raw: str) -> str:
    cl = _clave_cofradia(raw)
    if cl == "otros":
        r = str(raw or "").strip()
        return r if r and r.lower() not in ("general", "otra", "otras") else "General / Cabildo"
    return dict(COFRADIAS_OFICIALES).get(cl, str(raw or "General / Cabildo").strip())


def es_de_otro_municipio(texto: str) -> bool:
    t = _limpiar(texto)
    if not t: return False
    t_eval = re.sub(r"diocesis de cartagena|obispado de cartagena|region de murcia|archivo municipal de cartagena", " ", t)
    if not any(re.search(rf"\b{re.escape(m)}\b", t_eval) for m in OTROS_MUNICIPIOS): return False
    return not any(cap in t_eval for cap in MARCADORES_MURCIA_CAPITAL)


def leer_cursor() -> tuple[int | None, int]:
    try:
        for idx, r in enumerate(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Cursor_Anos_Bots'!A2:E").execute().get("values", [])):
            if r and r[0] == "REANALISIS_HEM_FILA":
                return idx + 2, max(2, int(r[1]) if len(r) > 1 and str(r[1]).isdigit() else 2)
    except Exception:
        pass
    return None, 2


def guardar_cursor(fila_c: int | None, proxima_fila: int, estado: str):
    vals = [["REANALISIS_HEM_FILA", proxima_fila, 1, "", estado, datetime.now().strftime("%Y-%m-%d %H:%M")]]
    try:
        if fila_c:
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Cursor_Anos_Bots'!A{fila_c}:F{fila_c}", valueInputOption="USER_ENTERED", body={"values": vals}).execute()
        else:
            sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range="'Cursor_Anos_Bots'!A:F", valueInputOption="USER_ENTERED", body={"values": vals}).execute()
    except Exception:
        pass


def extraer_id_drive(drive_url: str) -> str:
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", drive_url or "") or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", drive_url or "")
    return m.group(1) if m else (drive_url.strip() if re.match(r"^[a-zA-Z0-9_-]{15,}$", str(drive_url or "").strip()) else "")


def construir_indice_drive_sa() -> dict:
    """Carga en memoria todos los archivos visibles por el Service Account (1 sola consulta paginada)."""
    idx = {}
    try:
        page_token = None
        while True:
            resp = drive_svc.files().list(
                q="trashed = false and mimeType != 'application/vnd.google-apps.folder'",
                pageSize=1000, pageToken=page_token,
                fields="nextPageToken, files(id, name)",
                includeItemsFromAllDrives=True, supportsAllDrives=True,
            ).execute()
            for f in resp.get("files", []):
                nl = str(f.get("name", "")).lower().strip()
                if nl and not nl.startswith(("lamina_", "portada_reel")) and not nl.endswith((".txt", ".mp4")):
                    idx.setdefault(nl, f["id"])
                    idx.setdefault(os.path.splitext(nl)[0], f["id"])
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
    except Exception:
        pass
    return idx


def buscar_en_drive_via_apps_script(nombre: str) -> tuple[str, str]:
    if not DRIVE_UPLOAD_URL or not nombre:
        return "", ""
    try:
        r = requests.post(DRIVE_UPLOAD_URL, json={"accion": "buscar_archivo_drive_personal", "nombre": nombre}, allow_redirects=False, timeout=20)
        data = None
        if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
            recho = requests.get(r.headers["Location"], timeout=20)
            if recho.status_code == 200 and recho.text.strip().startswith("{"):
                data = recho.json()
        elif r.status_code == 200 and r.text.strip().startswith("{"):
            data = r.json()
        files = (data or {}).get("files") or []
        if files:
            files.sort(key=lambda x: (0 if str(x.get("name", "")).lower() == nombre.lower() else 1, len(str(x.get("name", "")))))
            return str(files[0].get("id") or ""), str(files[0].get("url") or "")
    except Exception:
        pass
    return "", ""


def buscar_archivo_en_drive_completo(campo_archivo: str, url_drive_fila: str, indice_sa: dict) -> tuple[str, str]:
    fid = extraer_id_drive(url_drive_fila)
    if fid:
        return fid, f"https://drive.google.com/file/d/{fid}/view"

    nombres_cand = [x.strip() for x in re.split(r"[,;\n]+", str(campo_archivo or "")) if x.strip()]
    for nom in nombres_cand:
        nl = nom.lower()
        base = os.path.splitext(nl)[0]
        # 1) Búsqueda exacta o por base en índice SA
        for key in (nl, base):
            if key in indice_sa:
                f_id = indice_sa[key]
                return f_id, f"https://drive.google.com/file/d/{f_id}/view"
        # 2) Subcadena en índice SA (tolerando ceros a la izquierda o prefijos)
        for k_idx, f_id in indice_sa.items():
            if base and len(base) >= 6 and (base in k_idx or k_idx.endswith(base)):
                return f_id, f"https://drive.google.com/file/d/{f_id}/view"
        # 3) Puente por Apps Script (ve TODO tu Drive personal aunque la carpeta no esté compartida con SA)
        f_as, u_as = buscar_en_drive_via_apps_script(nom)
        if f_as:
            indice_sa[nl] = f_as
            return f_as, (u_as or f"https://drive.google.com/file/d/{f_as}/view")
    return "", url_drive_fila


def descargar_desde_drive_api(drive_url_o_id: str) -> tuple[bytes, str]:
    fid = extraer_id_drive(drive_url_o_id)
    if not fid:
        return b"", ""
    try:
        meta = drive_svc.files().get(fileId=fid, fields="mimeType").execute()
        mime = meta.get("mimeType", "")
        fh = io.BytesIO()
        downloader = MediaIoBaseDownload(fh, drive_svc.files().get_media(fileId=fid))
        done = False
        while not done:
            _, done = downloader.next_chunk()
        contenido = fh.getvalue()
        if contenido and len(contenido) > 500:
            return contenido, ("application/pdf" if ("pdf" in mime.lower() or contenido.startswith(b"%PDF-")) else "image/jpeg")
    except Exception:
        pass
    try:
        s_pub = cffi_requests.Session(impersonate="chrome")
        for url_d in (f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t", f"https://lh3.googleusercontent.com/d/{fid}=s2400"):
            r = s_pub.get(url_d, timeout=25)
            if r.status_code == 200 and len(r.content) > 1500 and "text/html" not in (r.headers.get("content-type") or "").lower():
                return r.content, ("application/pdf" if r.content.startswith(b"%PDF-") else "image/jpeg")
    except Exception:
        pass
    return b"", ""


def recortar_pdf_inteligente(pdf_bytes: bytes, cofradia: str) -> tuple[bytes, int]:
    if pymupdf is None or not pdf_bytes or not pdf_bytes.startswith(b"%PDF-"):
        return pdf_bytes, 1
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        total_pags = len(doc)
        if total_pags <= 4:
            doc.close()
            return pdf_bytes, 1
        cof_palabras = [w for w in _limpiar(cofradia).split() if len(w) > 3]
        puntuadas = []
        for idx in range(total_pags):
            txt = _limpiar(doc[idx].get_text("text") or "")
            if not txt:
                continue
            score = sum(1 for k in KEYWORDS_COFRADES if k in txt) + sum(2 for w in cof_palabras if w in txt)
            if score > 0:
                puntuadas.append((score, idx))
        puntuadas.sort(key=lambda x: -x[0])
        mejor_pag = puntuadas[0][1] if puntuadas else 0
        pags = sorted({p for p in range(mejor_pag, min(total_pags, mejor_pag + 3))})
        nuevo = pymupdf.open()
        for p in pags:
            nuevo.insert_pdf(doc, from_page=p, to_page=p)
        out = nuevo.tobytes(deflate=True)
        nuevo.close(); doc.close()
        return out, mejor_pag + 1
    except Exception:
        return pdf_bytes, 1


def asegurar_cabeceras_rigor():
    try:
        vals = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Hemeroteca'!K1:M1").execute().get("values", [[]])[0]
        if len(vals) < 3 or not vals[0]:
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range="'Hemeroteca'!K1:M1", valueInputOption="RAW", body={"values": [["Evidencia_Página", "Cita_Literal_Exacta", "Laminas_JSON"]]}).execute()
    except Exception:
        pass


def main():
    t0 = time.time()
    print("==========================================================")
    print("  REANALIZADOR FORENSE v4 (PUENTE DRIVE + MULTI-COFRADÍA)")
    print(f"  Modo Forzado: {FORZAR_TODO} | Reiniciar: {REINICIAR_CURSOR} | MaxSeg: {MAX_SEGUNDOS}s")
    print("==========================================================")

    asegurar_cabeceras_rigor()
    indice_sa = construir_indice_drive_sa()
    print(f"-> Índice Drive Service Account: {len(indice_sa)//2} archivos | Puente Apps Script: {'Activo ✓' if DRIVE_UPLOAD_URL else 'No configurado'}")

    fila_c, inicio_fila = leer_cursor()
    if REINICIAR_CURSOR:
        inicio_fila = 2

    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Hemeroteca'!A1:M").execute().get("values", [])
    total_filas = len(rows)
    if inicio_fila > total_filas:
        guardar_cursor(fila_c, 2, "COMPLETADO_VUELTA")
        print("-> Reanálisis completado al 100 %. Cursor reiniciado a fila 2.")
        return

    pares_existentes = {
        (_limpiar(r[0]), _clave_cofradia(r[3] if len(r) > 3 else ""))
        for r in rows[1:] if r and r[0]
    }

    procesadas, enriquecidas, desglosadas, descartadas_mun, enlazadas_drive = 0, 0, 0, 0, 0
    ultima_fila = inicio_fila

    for row_num in range(inicio_fila, total_filas + 1):
        if procesadas >= MAX_FILAS_LOTE or (time.time() - t0) > (MAX_SEGUNDOS - 35):
            print("   ⏱️ Límite de tiempo/lote alcanzado. Guardando cursor.")
            break
        ultima_fila = row_num
        r = rows[row_num - 1]
        if not r or not (r[0] if len(r) > 0 else "").strip():
            continue

        archivo = str(r[0]).strip()
        fecha = str(r[1] if len(r) > 1 else "").strip()
        periodico = str(r[2] if len(r) > 2 else "").strip()
        cofradia = str(r[3] if len(r) > 3 else "").strip()
        resumen = str(r[4] if len(r) > 4 else "").strip()
        anecdota = str(r[5] if len(r) > 5 else "").strip()
        valoracion = str(r[6] if len(r) > 6 else "7").strip()
        estado = str(r[7] if len(r) > 7 else "").strip().upper()
        origen = str(r[8] if len(r) > 8 else "").strip()
        drive_url = str(r[9] if len(r) > 9 else "").strip()
        evid_pag = str(r[10] if len(r) > 10 else "").strip()
        cita_lit = str(r[11] if len(r) > 11 else "").strip()
        laminas_json = str(r[12] if len(r) > 12 else "").strip()

        if evid_pag and cita_lit and laminas_json.startswith("{") and not FORZAR_TODO:
            continue

        print(f"\n-> [FILA {row_num}/{total_filas}] {archivo} ({cofradia})")
        fid, drive_url_nueva = buscar_archivo_en_drive_completo(archivo, drive_url, indice_sa)
        if fid and drive_url_nueva != drive_url:
            drive_url = drive_url_nueva
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!J{row_num}", valueInputOption="RAW", body={"values": [[drive_url]]}).execute()
            enlazadas_drive += 1
            print(f"   ✓ Enlazado Drive: {drive_url}")
        elif not fid:
            print(f"   ⚠️ No encontrado en Drive: {archivo}")

        if estado in ("UTILIZADO", "USADO", "PUBLICADO", "DESCARTADO"):
            print(f"   -> Fila protegida por estado: {estado}")
            procesadas += 1
            continue

        if es_de_otro_municipio(f"{archivo} {periodico} {cofradia} {resumen}"):
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!H{row_num}:I{row_num}", valueInputOption="RAW", body={"values": [["DESCARTADO", f"{origen} [Descarte_Municipio]".strip()]]}).execute()
            descartadas_mun += 1; procesadas += 1
            continue

        if not fid:
            continue

        contenido, mime = descargar_desde_drive_api(drive_url)
        if not contenido:
            print("   ✗ No se pudo descargar el archivo de Drive.")
            continue

        contenido_recortado, pag_hallazgo = recortar_pdf_inteligente(contenido, cofradia)
        res_ia = ia_comite.analizar_documento_multimotor(
            contenido_recortado, mime,
            prompt_custom=f"""Eres el Archivero Mayor e Historiador de la Semana Santa de la CIUDAD DE MURCIA.
Analiza palabra por palabra con RIGOR ABSOLUTO este documento original (Archivo: "{archivo}", Cofradía orientativa: "{cofradia}"):

REGLAS INQUEBRANTABLES:
1. PROHIBIDO INVENTAR: Solo datos literalmente impresos y legibles en el documento.
2. ÁMBITO MURCIA CAPITAL: Si trata sobre otro municipio (Fortuna, Cartagena, Lorca, Cieza, etc.), pon "es_murcia_capital": false.
3. DESGLOSE MULTI-COFRADÍA: Si el documento contiene hechos concretos sobre MÁS DE UNA cofradía de Murcia capital, devuelve UN objeto separado dentro de "cofradias_encontradas" por cada cofradía con datos reales suyos (con su resumen propio, su anécdota/accidente/curiosidad propia, su cita literal exacta « » y su valoración 0-10 independiente).
4. BAREMO VALORACIÓN (0-10): 0-3 trámite vacío; 4-6 crónica ordinaria; 7-8 datos patrimoniales/escultores/estrenos; 9-10 accidentes insólitos, pleitos, cifras exactas, revelaciones inéditas.

DEVUELVE SOLO JSON:
{{
  "es_murcia_capital": true,
  "fecha_exacta": "DD/MM/AAAA",
  "periodico_o_fuente": "Nombre exacto",
  "cofradias_encontradas": [
    {{
      "cofradia_real": "Nombre de la cofradía de Murcia (o 'General / Cabildo')",
      "resumen_fiel": "Resumen riguroso de 45-85 palabras basado SOLO en los párrafos de esa cofradía",
      "anecdota_literal": "Accidente, suceso, coste o curiosidad literal hallada",
      "valoracion": 8,
      "pagina": {pag_hallazgo},
      "cita_literal_exacta": "«...cita literal exacta...»",
      "ubicacion_en_pagina": "Columna / sección"
    }}
  ]
}}""",
            inicio=t0, max_seg=MAX_SEGUNDOS,
        )

        if not res_ia:
            print("   ⚠️ Sin JSON válido de IA.")
            continue
        if res_ia.get("es_murcia_capital") is False:
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!H{row_num}:I{row_num}", valueInputOption="RAW", body={"values": [["DESCARTADO", f"{origen} [IA: Fuera de Murcia]".strip()]]}).execute()
            descartadas_mun += 1; procesadas += 1
            continue

        lista_cofs = res_ia.get("cofradias_encontradas") or []
        if not lista_cofs:
            continue

        n_fec = str(res_ia.get("fecha_exacta") or fecha)
        n_per = str(res_ia.get("periodico_o_fuente") or periodico)

        # Elegir qué bloque actualiza esta fila actual (priorizando coincidencia con cofradía previa de la fila)
        clave_fila_act = _clave_cofradia(cofradia)
        idx_ppal = next((idx for idx, c in enumerate(lista_cofs) if _clave_cofradia(c.get("cofradia_real", "")) == clave_fila_act), 0)
        ppal = lista_cofs[idx_ppal]
        cof_ppal = _normalizar_cofradia_oficial(ppal.get("cofradia_real") or cofradia)
        pares_existentes.add((_limpiar(archivo), _clave_cofradia(cof_ppal)))

        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!B{row_num}:M{row_num}", valueInputOption="RAW",
            body={"values": [[
                n_fec, n_per, cof_ppal,
                str(ppal.get("resumen_fiel") or resumen),
                str(ppal.get("anecdota_literal") or anecdota),
                str(ppal.get("valoracion") or valoracion),
                estado or "SIN USAR", f"{origen} [Blindado_v4]".strip(), drive_url,
                str(ppal.get("pagina") or pag_hallazgo),
                str(ppal.get("cita_literal_exacta") or ""),
                json.dumps(ppal, ensure_ascii=False),
            ]]},
        ).execute()
        enriquecidas += 1
        print(f"   ✓ [BLINDADO] {cof_ppal} | Nota: {ppal.get('valoracion')}/10 | Cita: {str(ppal.get('cita_literal_exacta') or '')[:60]}")

        # Crear filas nuevas en Hemeroteca para el resto de cofradías reales presentes en el documento
        nuevas_filas = []
        for idx_c, c_item in enumerate(lista_cofs):
            if idx_c == idx_ppal:
                continue
            cof_extra = _normalizar_cofradia_oficial(c_item.get("cofradia_real") or "")
            par_k = (_limpiar(archivo), _clave_cofradia(cof_extra))
            if par_k in pares_existentes or _clave_cofradia(cof_extra) == "otros":
                continue
            pares_existentes.add(par_k)
            nuevas_filas.append([
                archivo, n_fec, n_per, cof_extra,
                str(c_item.get("resumen_fiel") or ""),
                str(c_item.get("anecdota_literal") or ""),
                str(c_item.get("valoracion") or 7),
                "SIN USAR", f"{origen} [Desglose_v4]".strip(), drive_url,
                str(c_item.get("pagina") or pag_hallazgo),
                str(c_item.get("cita_literal_exacta") or ""),
                json.dumps(c_item, ensure_ascii=False),
            ])
        if nuevas_filas:
            sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range="'Hemeroteca'!A:M", valueInputOption="RAW", body={"values": nuevas_filas}).execute()
            desglosadas += len(nuevas_filas)
            print(f"   ➕ [DESGLOSE MULTI-COFRADÍA] Añadidas {len(nuevas_filas)} fila(s): {', '.join(nf[3] for nf in nuevas_filas)}")

        procesadas += 1

    sig = ultima_fila + 1 if ultima_fila < total_filas else 2
    guardar_cursor(fila_c, sig, "COMPLETADO_VUELTA" if sig == 2 else "EN_CURSO")
    print(f"\n==========================================================")
    print(f"  Lote ({int(time.time() - t0)}s): {procesadas} revisadas | Enlazadas Drive: {enlazadas_drive} | Blindadas: {enriquecidas} | Nuevas por desglose: {desglosadas} | Descartadas: {descartadas_mun} | Próxima: {sig}")
    print("==========================================================")


if __name__ == "__main__":
    main()
