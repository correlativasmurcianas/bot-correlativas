import os
import re
import io
import sys
import json
import time
import unicodedata
import requests
from datetime import datetime
from PIL import Image
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from google import genai
from google.genai import types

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
DRIVE_FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
REINICIAR_CURSOR = os.environ.get("REINICIAR_CURSOR", "false").strip().lower() == "true"
FORZAR_TODO = os.environ.get("FORZAR_TODO", "false").strip().lower() == "true"

MAX_FILAS_LOTE = int(os.environ.get("MAX_FILAS_LOTE", "8") or 8)
MAX_SEGUNDOS = int(os.environ.get("MAX_SEGUNDOS", "320") or 320)

TERMINOS_VETADOS_MURCIA = [
    "cabo de varas", "enaguilla", "enaguillas", "costalero", "costaleros",
    "costal", "palio", "bambalina", "bambalinas", "chicota", "capataz",
    "manigueta", "fajin", "fajín", "varal", "varales", "respiradero"
]

OTROS_MUNICIPIOS = {
    "cartagena", "lorca", "villena", "alicante", "orihuela", "elche", "albacete",
    "cieza", "jumilla", "yecla", "totana", "caravaca", "cehegin", "cehegín",
    "mula", "alcantarilla", "molina de segura", "aguilas", "águilas", "fortuna",
    "voz de fortuna", "marrajos", "californios", "paso azul", "paso blanco",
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
    "tunica", "coloraos", "sangre", "perdon", "perdón", "jesus", "jesús", "rescate"
}

SA_KEY_JSON = json.loads(SA_KEY_RAW)
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly"
]
creds = service_account.Credentials.from_service_account_info(SA_KEY_JSON, scopes=SCOPES)
sheets_svc = build("sheets", "v4", credentials=creds)
drive_svc = build("drive", "v3", credentials=creds)


def _limpiar(txt: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn").lower().strip()


def es_de_otro_municipio(texto: str) -> bool:
    t = _limpiar(texto)
    if not t:
        return False
    t_eval = re.sub(r"diocesis de cartagena|obispado de cartagena|region de murcia|archivo municipal de cartagena", " ", t)
    if not any(re.search(rf"\b{re.escape(m)}\b", t_eval) for m in OTROS_MUNICIPIOS):
        return False
    return not any(cap in t_eval for cap in MARCADORES_MURCIA_CAPITAL)


def validar_lexico_murciano(texto: str) -> str:
    t = texto
    t = re.sub(r"\bcabo de varas\b", "cabo de andas", t, flags=re.I)
    t = re.sub(r"\bcostaleros?\b", "estantes", t, flags=re.I)
    for vetado in TERMINOS_VETADOS_MURCIA:
        t = re.sub(rf"\b{re.escape(vetado)}\b", "[término impropio omitido]", t, flags=re.I)
    return t


def leer_cursor() -> tuple[int | None, int]:
    try:
        rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Cursor_Anos_Bots'!A2:E").execute().get("values", [])
        for idx, r in enumerate(rows):
            if r and r[0] == "REANALISIS_HEM_FILA":
                val = int(r[1]) if len(r) > 1 and str(r[1]).isdigit() else 2
                return idx + 2, max(2, val)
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
    except Exception as e:
        print(f"   ⚠️ Error guardando cursor: {e}")


def extraer_id_drive(drive_url: str) -> str:
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", drive_url or "") or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", drive_url or "")
    return m.group(1) if m else (drive_url.strip() if re.match(r"^[a-zA-Z0-9_-]{15,}$", str(drive_url or "").strip()) else "")


def buscar_archivo_en_drive_api(nombre_archivo: str, url_drive_fila: str = "", service_creds=None) -> tuple[str, str]:
    """Busca el archivo en Drive de forma tolerante a prefijos de duplicados (ej. '1-28-3-1978.pdf')."""
    fid = ""
    if url_drive_fila:
        m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", url_drive_fila) or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", url_drive_fila)
        if m:
            fid = m.group(1)
    
    if not fid and nombre_archivo:
        try:
            limpio_nom = nombre_archivo.strip()
            base_n = os.path.splitext(limpio_nom)[0]
            base_limpia = re.sub(r"^\d+-", "", base_n)
            
            query = f"name contains '{base_limpia.replace(chr(39), chr(92)+chr(39))}' and trashed = false"
            results = drive_svc.files().list(q=query, pageSize=5, fields="files(id, name)").execute()
            files = results.get('files', [])
            
            if files:
                files.sort(key=lambda x: (0 if x['name'].lower() == limpio_nom.lower() else 1, len(x['name'])))
                fid = files[0]['id']
        except Exception:
            pass

    url_res = f"https://drive.google.com/file/d/{fid}/view" if fid else url_drive_fila
    return fid, url_res


def descargar_desde_drive_api(drive_url_o_id: str) -> tuple[bytes, str]:
    fid = extraer_id_drive(drive_url_o_id)
    if not fid:
        return b"", ""
    try:
        meta = drive_svc.files().get(fileId=fid, fields="mimeType, size").execute()
        mime = meta.get("mimeType", "")
        req = drive_svc.files().get_media(fileId=fid)
        fh = io.BytesIO()
        downloader = MediaIoBaseDownload(fh, req)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        contenido = fh.getvalue()
        if contenido and len(contenido) > 500:
            if "pdf" in mime.lower() or contenido.startswith(b"%PDF-"):
                return contenido, "application/pdf"
            return contenido, "image/jpeg"
    except Exception:
        try:
            s_pub = cffi_requests.Session(impersonate="chrome")
            r = s_pub.get(f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t", timeout=25)
            if r.status_code == 200 and len(r.content) > 1500 and "text/html" not in (r.headers.get("content-type") or "").lower():
                return r.content, ("application/pdf" if r.content.startswith(b"%PDF-") else "image/jpeg")
        except Exception:
            pass
    return b"", ""


def recortar_pdf_inteligente(pdf_bytes: bytes, cofradia: str) -> tuple[bytes, int, str]:
    if pymupdf is None or not pdf_bytes or not pdf_bytes.startswith(b"%PDF-"):
        return pdf_bytes, 1, ""
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        total_pags = len(doc)
        if total_pags <= 3:
            return pdf_bytes, 1, (doc[0].get_text("text") or "")[:1500]

        cof_palabras = [w for w in _limpiar(cofradia).split() if len(w) > 3]
        puntuadas = []
        for idx in range(total_pags):
            txt = _limpiar(doc[idx].get_text("text") or "")
            if not txt:
                continue
            hits_cofrades = sum(1 for k in KEYWORDS_COFRADES if k in txt)
            hits_especificos = sum(2 for w in cof_palabras if w in txt)
            score = hits_cofrades + hits_especificos
            if score > 0:
                puntuadas.append((score, idx, doc[idx].get_text("text") or ""))

        if not puntuadas:
            nuevo = pymupdf.open()
            for p in range(min(3, total_pags)):
                nuevo.insert_pdf(doc, from_page=p, to_page=p)
            out = nuevo.tobytes(deflate=True)
            doc.close()
            return out, 1, ""

        puntuadas.sort(key=lambda x: -x[0])
        mejor_pag = puntuadas[0][1]
        pags_a_incluir = sorted({mejor_pag, min(total_pags - 1, mejor_pag + 1)})
        nuevo = pymupdf.open()
        for p in pags_a_incluir:
            nuevo.insert_pdf(doc, from_page=p, to_page=p)
        out = nuevo.tobytes(deflate=True)
        doc.close()
        return out, mejor_pag + 1, puntuadas[0][2][:2000]
    except Exception:
        return pdf_bytes, 1, ""


def asegurar_cabeceras_rigor():
    try:
        res = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Hemeroteca'!K1:M1").execute()
        vals = res.get("values", [[]])[0] if res.get("values") else []
        if len(vals) < 3 or not vals[0]:
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range="'Hemeroteca'!K1:M1",
                valueInputOption="RAW",
                body={"values": [["Evidencia_Página", "Cita_Literal_Exacta", "Laminas_JSON"]]}
            ).execute()
    except Exception as e:
        print(f"   ⚠️ Error asegurando cabeceras de rigor: {e}")


def main():
    t0 = time.time()
    print("==========================================================")
    print("  REANALIZADOR FORENSE HEMEROTECA + DRIVE (CERO INVENCIÓN)")
    print(f"  Modo Forzado: {FORZAR_TODO} | Reiniciar cursor: {REINICIAR_CURSOR} | MaxSeg: {MAX_SEGUNDOS}s")
    print("==========================================================")

    asegurar_cabeceras_rigor()
    fila_c, inicio_fila = leer_cursor()
    if REINICIAR_CURSOR:
        inicio_fila = 2

    res_h = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Hemeroteca'!A1:M").execute()
    rows = res_h.get("values", [])
    total_filas = len(rows)

    if inicio_fila > total_filas:
        guardar_cursor(fila_c, 2, "COMPLETADO_VUELTA")
        print("-> Reanálisis completado al 100 %. Cursor reiniciado a fila 2.")
        return

    procesadas, enriquecidas, descartadas_mun, enlazadas_drive = 0, 0, 0, 0
    ultima_fila = inicio_fila

    for row_num in range(inicio_fila, total_filas + 1):
        if procesadas >= MAX_FILAS_LOTE or (time.time() - t0) > (MAX_SEGUNDOS - 35):
            print("   ⏱️ Límite de tiempo por turno alcanzado. Guardando cursor y cerrando limpiamente.")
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

        ya_blindado = bool(evid_pag and cita_lit and laminas_json.startswith("{"))
        if ya_blindado and not FORZAR_TODO:
            continue

        print(f"\n-> [FILA {row_num}/{total_filas}] {archivo} ({cofradia})")

        # Llamada corregida con empaquetado de 2 valores
        fid, drive_url_nueva = buscar_archivo_en_drive_api(archivo, drive_url)
        if fid and drive_url_nueva != drive_url:
            drive_url = drive_url_nueva
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!J{row_num}",
                valueInputOption="RAW", body={"values": [[drive_url]]}
            ).execute()
            enlazadas_drive += 1
            print(f"   ✓ Enlazado a Drive: {drive_url}")
        elif not fid:
            print(f"   ⚠️ Archivo no encontrado en Drive por nombre: {archivo}")

        if estado in ("UTILIZADO", "USADO", "PUBLICADO", "DESCARTADO"):
            print(f"   -> Fila protegida por estado: {estado}")
            procesadas += 1
            continue

        if es_de_otro_municipio(f"{archivo} {periodico} {cofradia} {resumen}"):
            print("   ✗ Descartado: municipio ajeno a Murcia capital.")
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!H{row_num}:I{row_num}",
                valueInputOption="RAW",
                body={"values": [["DESCARTADO", f"{origen} [Descarte_Municipio]".strip()]]}
            ).execute()
            descartadas_mun += 1
            procesadas += 1
            continue

        if not fid:
            print("   ✗ Imposible reanalizar sin enlace de Drive.")
            continue

        contenido, mime = descargar_desde_drive_api(drive_url)
        if not contenido:
            print("   ✗ Error al descargar el contenido del archivo de Drive.")
            continue

        contenido_recortado, pag_hallazgo, muestra_ocr = recortar_pdf_inteligente(contenido, cofradia)

        # Conectado al nuevo ia_comite con lupa de párrafos y nota 0-10
        res_ia = ia_comite.analizar_documento_multimotor(
            contenido_recortado, mime,
            prompt_custom=f"""Eres el Archivero Mayor e Historiador de la Semana Santa de la CIUDAD DE MURCIA para 'Correlativas Murcianas'.
Analiza con RIGOR HISTÓRICO ABSOLUTO este documento original de Drive:
- Archivo: "{archivo}"
- Cofradía orientativa: "{cofradia}"
- Página estimada del hallazgo: {pag_hallazgo}

APLICA LA TÉCNICA DE MARCAJE DE PÁRRAFOS Y VALORACIÓN 0 AL 10:
1. Identifica si es de Murcia capital ("es_murcia_capital": true/false).
2. Calcula la valoración (0-10) buscando anécdotas, accidentes, datos económicos de patrimonio o crónicas de impacto.
3. Extrae la cita literal exacta en evidencias.
4. Genera entre 3 y 8 láminas con datos reales desglosados.

DEVUELVE EXCLUSIVAMENTE ESTE JSON:
{{
  "es_murcia_capital": true,
  "motivo_descarte": "",
  "fecha_exacta": "DD/MM/AAAA",
  "periodico_o_fuente": "Nombre exacto",
  "cofradia_real": "Cofradía de Murcia",
  "resumen_fiel": "Resumen riguroso (50-90 palabras)",
  "anecdota_literal": "Curiosidad, suceso o detalle comprobable",
  "valoracion": 8,
  "evidencia_localizada": {{
    "pagina": {pag_hallazgo},
    "cita_literal_exacta": "«...párrafo literal copiado...»",
    "ubicacion_en_pagina": "Columna / faldón"
  }},
  "laminas_carrusel": [
    {{
      "numero": 1,
      "tipo": "PORTADA",
      "titular": "Titular de impacto (máx 9 palabras)",
      "bajada": "Fuente y fecha",
      "cita_destacada": ""
    }}
  ]
}}""",
            inicio=t0, max_seg=MAX_SEGUNDOS
        )

        if not res_ia:
            print("   ⚠️ La IA no devolvió un JSON válido.")
            continue

        if res_ia.get("es_murcia_capital") is False:
            print("   ✗ La IA confirmó que el documento trata de otro municipio.")
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!H{row_num}:I{row_num}",
                valueInputOption="RAW",
                body={"values": [["DESCARTADO", f"{origen} [IA: Fuera de Murcia capital]".strip()]]}
            ).execute()
            descartadas_mun += 1
            procesadas += 1
            continue

        n_fec = res_ia.get("fecha_exacta") or fecha
        n_per = res_ia.get("periodico_o_fuente") or periodico
        n_cof = res_ia.get("cofradia_real") or cofradia
        n_res = res_ia.get("resumen_fiel") or resumen
        n_ane = res_ia.get("anecdota_literal") or anecdota
        n_val = str(res_ia.get("valoracion") or valoracion)

        evid = res_ia.get("evidencia_localizada") or {}
        n_pag = str(evid.get("pagina") or pag_hallazgo)
        n_cita = str(evid.get("cita_literal_exacta") or "").strip()
        n_laminas_json = json.dumps(res_ia, ensure_ascii=False, indent=2)

        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!B{row_num}:M{row_num}",
            valueInputOption="RAW",
            body={"values": [[
                n_fec, n_per, n_cof, n_res, n_ane, n_val,
                estado or "SIN USAR",
                f"{origen} [Blindado_v3]".strip(),
                drive_url,
                n_pag, n_cita, n_laminas_json
            ]]}
        ).execute()

        enriquecidas += 1
        procesadas += 1
        print(f"   ✓ [REANALIZADO Y BLINDADO] Pág. {n_pag} | Nota: {n_val}/10 | Cita: {n_cita[:70]}...")

    sig = ultima_fila + 1 if ultima_fila < total_filas else 2
    guardar_cursor(fila_c, sig, "COMPLETADO_VUELTA" if sig == 2 else "EN_CURSO")
    print(f"\n==========================================================")
    print(f"  Lote completado en {int(time.time() - t0)}s: {procesadas} revisadas | Enlazadas Drive: {enlazadas_drive} | Blindadas con Láminas: {enriquecidas} | Descartadas: {descartadas_mun} | Próxima fila: {sig}")
    print("==========================================================")


if __name__ == "__main__":
    main()