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
MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]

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


def _extraer_json(texto: str):
    texto = (texto or "").strip()
    try:
        d = json.loads(texto)
    except Exception:
        m = re.search(r"\{[\s\S]*\}", texto)
        if not m:
            return None
        try:
            d = json.loads(m.group())
        except Exception:
            return None
    return d[0] if isinstance(d, list) and d else (d if isinstance(d, dict) else None)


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


def buscar_archivo_en_drive_api(nombre_archivo: str, url_drive_fila: str = "", service_creds=None) -> bytes:
    """Busca y descarga el archivo de Drive de forma robusta:
       1º Directo por ID si la URL de la celda lo contiene.
       2º Por nombre exacto.
       3º Por coincidencia parcial o búsqueda en la carpeta general de Hemeroteca.
    """
    import urllib.parse
    
    # 1. Intento por ID directo desde la URL guardada en Sheets
    if url_drive_fila:
        m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", url_drive_fila) or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", url_drive_fila)
        if m:
            fid = m.group(1)
            try:
                # Descarga usando las credenciales de Service Account de Google Drive API v3
                res_bytes = _descargar_bytes_drive_id_sa(fid, service_creds)
                if res_bytes and len(res_bytes) > 500:
                    return res_bytes
            except Exception:
                pass

    # 2. Si no hay URL o falló, intentamos buscar el archivo por nombre vía API de Google Drive
    if not nombre_archivo or not service_creds:
        return b""
    
    try:
        from googleapiclient.discovery import build
        drive_svc = build('drive', 'v3', credentials=service_creds)
        
        # Búsqueda por nombre exacto
        query = f"name = '{nombre_archivo.replace(chr(39), chr(92)+chr(39))}' and trashed = false"
        results = drive_svc.files().list(q=query, pageSize=1, fields="files(id, name)").execute()
        files = results.get('files', [])
        
        # Si no aparece exacto, búsqueda parcial por si cambió el formato
        if not files:
            base_n = os.path.splitext(nombre_archivo)[0]
            if len(base_n) >= 4:
                query_parcial = f"name contains '{base_n.replace(chr(39), chr(92)+chr(39))}' and trashed = false"
                results = drive_svc.files().list(q=query_parcial, pageSize=3, fields="files(id, name)").execute()
                files = results.get('files', [])

        if files:
            fid = files[0]['id']
            return _descargar_bytes_drive_id_sa(fid, service_creds)
    except Exception as e:
        print(f"   [AVISO DRIVE API] {e}")

    return b""

def _descargar_bytes_drive_id_sa(file_id: str, creds) -> bytes:
    try:
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaIoBaseDownload
        import io
        drive_svc = build('drive', 'v3', credentials=creds)
        request = drive_svc.files().get_media(fileId=file_id)
        fh = io.BytesIO()
        downloader = MediaIoBaseDownload(fh, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        return fh.getvalue()
    except Exception:
        # Respaldo por enlace público de descarga directa
        try:
            s_pub = cffi_requests.Session(impersonate="chrome")
            r = s_pub.get(f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t", timeout=25)
            if r.status_code == 200 and len(r.content) > 500:
                return r.content
        except Exception:
            pass
    return b""


def descargar_desde_drive_api(drive_url_o_id: str) -> tuple[bytes, str]:
    """Descarga el contenido binario real del archivo usando las credenciales oficiales de Drive."""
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
    except Exception as e:
        # Fallback HTTP autenticado si hiciera falta
        try:
            r = cffi_requests.Session(impersonate="chrome").get(f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t", timeout=25)
            if r.status_code == 200 and len(r.content) > 1500 and "text/html" not in (r.headers.get("content-type") or "").lower():
                return r.content, ("application/pdf" if r.content.startswith(b"%PDF-") else "image/jpeg")
        except Exception:
            pass
    return b"", ""


def recortar_pdf_inteligente(pdf_bytes: bytes, cofradia: str) -> tuple[bytes, int, str]:
    """Escanea el PDF y selecciona exactamente las páginas que hablan de Semana Santa."""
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
            # Si no hay texto OCR detectable, enviar las primeras 3 páginas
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


def ejecutar_analisis_ia_forense(contenido: bytes, mime: str, archivo: str, cofradia_pista: str, pag_estimada: int) -> dict | None:
    prompt = f"""Eres el Archivero Mayor e Historiador de la Semana Santa de la CIUDAD DE MURCIA para 'Correlativas Murcianas'.
Analiza con RIGOR HISTÓRICO ABSOLUTO (cero invención) este documento original ya guardado en Drive:
- Archivo: "{archivo}"
- Cofradía orientativa: "{cofradia_pista}"
- Página estimada del hallazgo: {pag_estimada}

REGLAS INQUEBRANTABLES:
1. ÁMBITO ESTRICTO MURCIA CAPITAL: Si el documento trata sobre la Semana Santa de Cartagena, Lorca, Villena, Cieza, Jumilla, Yecla, Totana, Fortuna u otro municipio ajeno a Murcia capital, responde obligatoriamente: "es_murcia_capital": false.
2. CERO INVENCIÓN: Extrae SOLO lo que esté literalmente impreso. Si el texto no menciona flores, túnicas o imagineros, PROHIBIDO inventarlos.
3. LÉXICO GENUINO DE MURCIA CAPITAL:
   - Prohibido terminantemente: "cabo de varas", "costalero", "enaguilla", "palio", "chicota", "capataz".
   - En Murcia se dice: "cabo de andas", "estante", "paso / trono", "capuz", "túnica", "seno".
4. LOCALIZACIÓN VISUAL OBLIGATORIA: Identifica la página exacta del hallazgo y copia una cita literal exacta de 3 a 6 líneas entrecomilladas que demuestre la noticia.
5. GENERAR LÁMINAS MAXIMIZADAS: Genera entre 3 y 8 láminas con datos reales desglosados (nombres, fechas, horarios, precios, anécdotas documentadas).

Devuelve EXCLUSIVAMENTE este JSON:
{{
  "es_murcia_capital": true,
  "fecha_exacta": "DD/MM/AAAA",
  "periodico_o_fuente": "Nombre exacto de la cabecera o libro",
  "cofradia_real": "Nombre de la cofradía de Murcia capital",
  "resumen_fiel": "Resumen histórico riguroso (50-90 palabras basado SOLO en el texto)",
  "anecdota_literal": "Curiosidad o detalle comprobable presente en el documento",
  "valoracion": 8,
  "evidencia_localizada": {{
    "pagina": {pag_estimada},
    "cita_literal_exacta": "«...párrafo literal copiado exactamente como está escrito...»",
    "ubicacion_en_pagina": "Columna / faldón / párrafo"
  }},
  "laminas_carrusel": [
    {{
      "numero": 1,
      "tipo": "PORTADA",
      "titular": "Titular riguroso de impacto (máx 9 palabras)",
      "bajada": "Fuente histórica y fecha exacta",
      "cita_destacada": ""
    }},
    {{
      "numero": 2,
      "tipo": "CRONICA_DATOS",
      "titular": "Subtítulo temático",
      "cuerpo": "Desarrollo con nombres, datos o acuerdos sin inventar nada.",
      "cita_destacada": "«Frase literal del documento»"
    }}
  ]
}}"""

    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=35_000))
        for mod in MODELOS_GEMINI:
            try:
                cfg = types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0)
                if "3.8" in mod:
                    cfg.thinking_config = types.ThinkingConfig(thinking_level="low")
                resp = client.models.generate_content(
                    model=mod,
                    contents=[types.Part.from_bytes(data=contenido, mime_type=mime), prompt],
                    config=cfg,
                )
                raw = resp.text.strip()
                raw_limpio = validar_lexico_murciano(raw)
                d = _extraer_json(raw_limpio)
                if d and ("es_murcia_capital" in d or "resumen_fiel" in d):
                    return d
            except Exception as e:
                err = str(e)
                if any(c in err for c in ("429", "RESOURCE_EXHAUSTED", "400", "404")):
                    break
    return None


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

        # Si ya tiene cita literal, página y láminas verificadas, no gastar saldo salvo forzar
        ya_blindado = bool(evid_pag and cita_lit and laminas_json.startswith("{"))
        if ya_blindado and not FORZAR_TODO:
            continue

        print(f"\n-> [FILA {row_num}/{total_filas}] {archivo} ({cofradia})")

        # 1) Asegurar Drive_URL si falta
        fid = extraer_id_drive(drive_url)
        if not fid:
            fid, drive_url_nueva = buscar_archivo_en_drive_api(archivo)
            if fid:
                drive_url = drive_url_nueva
                sheets_svc.spreadsheets().values().update(
                    spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!J{row_num}",
                    valueInputOption="RAW", body={"values": [[drive_url]]}
                ).execute()
                enlazadas_drive += 1
                print(f"   ✓ Enlazado a Drive: {drive_url}")
            else:
                print(f"   ⚠️ Archivo no encontrado en Drive por nombre: {archivo}")

        # 2) Proteger filas ya publicadas o descartadas definitivamente
        if estado in ("UTILIZADO", "USADO", "PUBLICADO", "DESCARTADO"):
            print(f"   -> Fila protegida por estado: {estado}")
            procesadas += 1
            continue

        # 3) Filtro rápido geográfico (fuera de Murcia capital)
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

        # 4) Descarga real del archivo desde Drive
        if not fid:
            print("   ✗ Imposible reanalizar sin enlace de Drive.")
            continue

        contenido, mime = descargar_desde_drive_api(fid)
        if not contenido:
            print("   ✗ Error al descargar el contenido del archivo de Drive.")
            continue

        # 5) Recorte inteligente al pasaje cofrade real
        contenido_recortado, pag_hallazgo, muestra_ocr = recortar_pdf_inteligente(contenido, cofradia)

        # 6) Reanálisis Forense con IA
        res_ia = ejecutar_analisis_ia_forense(contenido_recortado, mime, archivo, cofradia, pag_hallazgo)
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

        # 7) Guardar resultados blindados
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
        print(f"   ✓ [REANALIZADO Y BLINDADO] Pág. {n_pag} | Cita: {n_cita[:80]}... | Láminas: {len(res_ia.get('laminas_carrusel', []))}")

    sig = ultima_fila + 1 if ultima_fila < total_filas else 2
    guardar_cursor(fila_c, sig, "COMPLETADO_VUELTA" if sig == 2 else "EN_CURSO")
    print(f"\n==========================================================")
    print(f"  Lote completado en {int(time.time() - t0)}s: {procesadas} revisadas | Enlazadas Drive: {enlazadas_drive} | Blindadas con Láminas: {enriquecidas} | Descartadas: {descartadas_mun} | Próxima fila: {sig}")
    print("==========================================================")


if __name__ == "__main__":
    main()