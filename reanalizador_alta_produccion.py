import os
import re
import io
import sys
import json
import time
import difflib
import unicodedata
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
DRIVE_FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()

GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
MISTRAL_API_KEY = os.environ.get("MISTRAL_API_KEY", "").strip()

REINICIAR_CURSOR = os.environ.get("REINICIAR_CURSOR", "false").strip().lower() == "true"
FORZAR_TODO = os.environ.get("FORZAR_TODO", "false").strip().lower() == "true"
MAX_FILAS_LOTE = int(os.environ.get("MAX_FILAS_LOTE", "15") or 15)
MAX_SEGUNDOS = int(os.environ.get("MAX_SEGUNDOS", "240") or 240)

TERMINOS_VETADOS = [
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

MARCADORES_MURCIA = {
    "ciudad de murcia", "murcia capital", "cabildo superior de cofradias de murcia",
    "san nicolas", "san antolin", "san andres", "san bartolome", "san esteban",
    "san lorenzo", "santa eulalia", "santa catalina", "el carmen", "san juan de dios",
    "capuchinos", "iglesia de jesus", "museo salzillo", "los coloraos", "los salzillos",
}

FALSOS_POSITIVOS_ADMIN = {
    "licencias de conduccion", "permisos de conduccion", "permiso de conducir",
    "jefatura provincial de trafico", "quintas", "reemplazo", "servicio militar",
    "cedula personal", "boletin oficial de la provincia", "subasta de obras",
}

KEYWORDS_COFRADES = {
    "semana santa", "cofradia", "cofradía", "procesion", "procesión", "nazareno",
    "estante", "cabo de andas", "salzillo", "trono", "paso", "capuz", "túnica",
    "tunica", "coloraos", "sangre", "perdon", "perdón", "jesus", "jesús", "rescate"
}

SA_KEY_JSON = json.loads(SA_KEY_RAW)
SCOPES = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.readonly"]
creds = service_account.Credentials.from_service_account_info(SA_KEY_JSON, scopes=SCOPES)
sheets_svc = build("sheets", "v4", credentials=creds)
drive_svc = build("drive", "v3", credentials=creds)

_PROVS_COOLDOWN = {}


def _limpiar(txt: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn").lower().strip()


def es_de_otro_municipio(texto: str) -> bool:
    t = _limpiar(texto)
    if not t:
        return False
    t_eval = re.sub(r"diocesis de cartagena|obispado de cartagena|region de murcia|archivo municipal de cartagena", " ", t)
    if not any(re.search(rf"\b{re.escape(m)}\b", t_eval) for m in OTROS_MUNICIPIOS):
        return False
    return not any(cap in t_eval for cap in MARCADORES_MURCIA)


def es_basura_admin(texto: str) -> bool:
    t = _limpiar(texto)
    return any(adm in t for adm in FALSOS_POSITIVOS_ADMIN) and not any(k in t for k in KEYWORDS_COFRADES)


def corregir_lexico_murciano(texto: str) -> str:
    t = texto
    t = re.sub(r"\bcabo de varas\b", "cabo de andas", t, flags=re.I)
    t = re.sub(r"\bcostaleros?\b", "estantes", t, flags=re.I)
    for vetado in TERMINOS_VETADOS:
        t = re.sub(rf"\b{re.escape(vetado)}\b", "[término omitido]", t, flags=re.I)
    return t


def extraer_id_drive(drive_url: str) -> str:
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", drive_url or "") or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", drive_url or "")
    return m.group(1) if m else (drive_url.strip() if re.match(r"^[a-zA-Z0-9_-]{15,}$", str(drive_url or "").strip()) else "")


def descargar_de_drive(fid: str) -> tuple[bytes, str]:
    if not fid:
        return b"", ""
    try:
        meta = drive_svc.files().get(fileId=fid, fields="mimeType").execute()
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
        pass
    return b"", ""


def analizar_pdf_localmente(pdf_bytes: bytes, cofradia: str) -> dict:
    """Extrae texto con PyMuPDF en 20ms para saber si se puede mandar texto puro (0 tokens visión)."""
    if pymupdf is None or not pdf_bytes or not pdf_bytes.startswith(b"%PDF-"):
        return {"tipo": "BINARIO", "texto": "", "pag_hallazgo": 1, "bytes": pdf_bytes}

    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        total_pags = len(doc)
        texto_acum = []
        paginas_cofrades = []

        cof_palabras = [w for w in _limpiar(cofradia).split() if len(w) > 3]

        for idx in range(total_pags):
            t_pag = doc[idx].get_text("text") or ""
            t_norm = _limpiar(t_pag)
            if not t_norm:
                continue
            texto_acum.append(t_pag)

            hits = sum(1 for k in KEYWORDS_COFRADES if k in t_norm)
            hits_cof = sum(2 for w in cof_palabras if w in t_norm)
            score = hits + hits_cof
            if score > 0:
                paginas_cofrades.append((score, idx + 1, t_pag))

        todo_el_texto = " ".join(texto_acum).strip()

        # Descarte local sin IA si el texto es claramente de otro pueblo o expediente
        if len(todo_el_texto) > 150:
            if es_de_otro_municipio(todo_el_texto) or es_basura_admin(todo_el_texto):
                doc.close()
                return {"tipo": "DESCARTADO_LOCAL", "motivo": "Municipio ajeno o expediente administrativo"}

        # Caso A: El PDF tiene buen texto digital/OCR
        if paginas_cofrades and len(paginas_cofrades[0][2].strip()) > 100:
            paginas_cofrades.sort(key=lambda x: -x[0])
            mejor_pag = paginas_cofrades[0][1]
            extracto = paginas_cofrades[0][2][:3200]
            doc.close()
            return {"tipo": "TEXTO_OCR", "texto": extracto, "pag_hallazgo": mejor_pag, "bytes": None}

        # Caso B: Escaneo de imagen sin OCR (toca mandar imagen a la IA)
        mejor_pag_idx = (paginas_cofrades[0][1] - 1) if paginas_cofrades else 0
        nuevo = pymupdf.open()
        nuevo.insert_pdf(doc, from_page=mejor_pag_idx, to_page=min(total_pags - 1, mejor_pag_idx + 1))
        out_b = nuevo.tobytes(deflate=True)
        doc.close()
        return {"tipo": "IMAGEN_ESCANEO", "texto": "", "pag_hallazgo": mejor_pag_idx + 1, "bytes": out_b}

    except Exception:
        return {"tipo": "BINARIO", "texto": "", "pag_hallazgo": 1, "bytes": pdf_bytes}


def generar_prompt_forense(archivo: str, cofradia: str, pag_hallazgo: int, texto_extracto: str = "") -> str:
    base_fuente = f"TEXTO EXTRACTO DEL DOCUMENTO (PÁGINA {pag_hallazgo}):\n\"\"\"\n{texto_extracto}\n\"\"\"" if texto_extracto else f"DOCUMENTO ADJUNTO EN IMAGEN (PÁGINA {pag_hallazgo})"
    return f"""Eres el Archivero Mayor de la Semana Santa de MURCIA CAPITAL para 'Correlativas Murcianas'.
Analiza con RIGOR HISTÓRICO ABSOLUTO (cero invención):
Archivo: "{archivo}" | Cofradía pista: "{cofradia}"

{base_fuente}

NORMAS ESTRICTAS:
1. ÁMBITO MURCIA CAPITAL: Si el documento trata de Cartagena, Lorca, Cieza, Jumilla, Yecla u otro pueblo, responde: "es_murcia_capital": false.
2. CERO INVENCIÓN: Extrae SOLO hechos, personas y datos literalmente impresos. Prohibido inventar adornos o detalles ausentes.
3. LÉXICO OBLIGATORIO DE MURCIA:
   - Prohibido terminantemente: "cabo de varas", "costalero", "enaguilla", "palio", "chicota", "capataz".
   - En Murcia se dice: "cabo de andas", "estante", "paso / trono", "capuz", "túnica", "seno".
4. LOCALIZACIÓN VISUAL: Indica la página exacta y copia una cita literal exacta de 3 a 5 líneas entrecomilladas.
5. LÁMINAS CARRUSEL: Genera entre 3 y 6 láminas desglosando los datos comprobables.

Devuelve SOLO JSON:
{{
  "es_murcia_capital": true,
  "fecha_exacta": "DD/MM/AAAA",
  "periodico_o_fuente": "...",
  "cofradia_real": "...",
  "resumen_fiel": "...",
  "anecdota_literal": "...",
  "valoracion": 8,
  "evidencia_localizada": {{
    "pagina": {pag_hallazgo},
    "cita_literal_exacta": "«...»",
    "ubicacion_en_pagina": "..."
  }},
  "laminas_carrusel": [
    {{
      "numero": 1,
      "tipo": "PORTADA",
      "titular": "...",
      "bajada": "...",
      "cita_destacada": ""
    }},
    {{
      "numero": 2,
      "tipo": "CRONICA_DATOS",
      "titular": "...",
      "cuerpo": "...",
      "cita_destacada": "«...»"
    }}
  ]
}}"""


def llamar_ia_multiruta(prompt: str, partes_binarias: list, es_solo_texto: bool, turno_idx: int) -> dict | None:
    """Distribuye las llamadas en Round-Robin entre Groq, Gemini y Mistral para no agotar ninguna."""
    # 1. Si es solo texto y tenemos Groq, usar Groq (Llama-3.3-70B es gratis, vuela y no gasta Gemini)
    if es_solo_texto and GROQ_API_KEY and time.time() > _PROVS_COOLDOWN.get("Groq", 0):
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={
                    "model": "llama-3.3-70b-versatile",
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.0,
                    "response_format": {"type": "json_object"}
                },
                timeout=25
            )
            if r.status_code == 200:
                txt = corregir_lexico_murciano(r.json()["choices"][0]["message"].get("content") or "")
                d = json.loads(txt)
                if d and ("es_murcia_capital" in d or "resumen_fiel" in d):
                    return d
            elif r.status_code in (429, 500, 503):
                _PROVS_COOLDOWN["Groq"] = time.time() + 60
        except Exception:
            pass

    # 2. Si es escaneo de imagen o Groq falló, usar Gemini Flash-Lite
    if GEMINI_KEYS:
        k = GEMINI_KEYS[turno_idx % len(GEMINI_KEYS)]
        try:
            client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=30_000))
            contents = [prompt]
            if partes_binarias:
                contents.insert(0, types.Part.from_bytes(data=partes_binarias[0], mime_type="application/pdf"))

            resp = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=contents,
                config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0)
            )
            txt = corregir_lexico_murciano(resp.text.strip())
            d = json.loads(txt)
            if d and ("es_murcia_capital" in d or "resumen_fiel" in d):
                return d
        except Exception as e:
            if "429" in str(e):
                time.sleep(2)

    # 3. Fallback con Mistral si está configurado
    if es_solo_texto and MISTRAL_API_KEY and time.time() > _PROVS_COOLDOWN.get("Mistral", 0):
        try:
            r = cffi_requests.post(
                "https://api.mistral.ai/v1/chat/completions",
                headers={"Authorization": f"Bearer {MISTRAL_API_KEY}", "Content-Type": "application/json"},
                json={
                    "model": "mistral-small-latest",
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.0,
                    "response_format": {"type": "json_object"}
                },
                timeout=25
            )
            if r.status_code == 200:
                txt = corregir_lexico_murciano(r.json()["choices"][0]["message"].get("content") or "")
                return json.loads(txt)
        except Exception:
            pass

    return None


def leer_cursor() -> tuple[int | None, int]:
    try:
        rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Cursor_Anos_Bots'!A2:E").execute().get("values", [])
        for idx, r in enumerate(rows):
            if r and r[0] == "ALTA_PRODUCCION_HEM":
                val = int(r[1]) if len(r) > 1 and str(r[1]).isdigit() else 2
                return idx + 2, max(2, val)
    except Exception:
        pass
    return None, 2


def guardar_cursor(fila_c: int | None, proxima_fila: int, estado: str):
    vals = [["ALTA_PRODUCCION_HEM", proxima_fila, 1, "", estado, datetime.now().strftime("%Y-%m-%d %H:%M")]]
    try:
        if fila_c:
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Cursor_Anos_Bots'!A{fila_c}:F{fila_c}", valueInputOption="RAW", body={"values": vals}).execute()
        else:
            sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range="'Cursor_Anos_Bots'!A:F", valueInputOption="RAW", body={"values": vals}).execute()
    except Exception:
        pass


def main():
    t0 = time.time()
    print("==========================================================")
    print("  MOTOR DE ALTA PRODUCCIÓN HEMEROTECA (COSTE $0 - TOKEN FREE)")
    print(f"  Lote: {MAX_FILAS_LOTE} filas | Forzar todo: {FORZAR_TODO} | Timeout: {MAX_SEGUNDOS}s")
    print("==========================================================")

    fila_c, inicio_fila = leer_cursor()
    if REINICIAR_CURSOR:
        inicio_fila = 2

    res_h = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Hemeroteca'!A1:M").execute()
    rows = res_h.get("values", [])
    total_filas = len(rows)

    if inicio_fila > total_filas:
        guardar_cursor(fila_c, 2, "COMPLETADO_VUELTA")
        print("-> Ciclo completo terminado. Cursor reiniciado a fila 2.")
        return

    procesadas, blindadas, descartadas_loc, descartadas_ia = 0, 0, 0, 0
    ultima_fila = inicio_fila

    for row_num in range(inicio_fila, total_filas + 1):
        if procesadas >= MAX_FILAS_LOTE or (time.time() - t0) > (MAX_SEGUNDOS - 25):
            print("⏱️ Ventana de tiempo completada. Guardando cursor para la siguiente pasada.")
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

        # Si ya está blindada con láminas válidas, saltar para no gastar recursos
        if not FORZAR_TODO and evid_pag and cita_lit and laminas_json.startswith("{"):
            continue

        # Proteger filas ya publicadas
        if estado in ("UTILIZADO", "USADO", "PUBLICADO", "DESCARTADO"):
            continue

        fid = extraer_id_drive(drive_url)
        if not fid:
            continue

        print(f"\n-> [FILA {row_num}/{total_filas}] {archivo} ({cofradia})")

        # 1. Descarga binaria con API de Drive (0 cuotas de IA)
        contenido, mime = descargar_de_drive(fid)
        if not contenido:
            print("   ✗ Archivo inaccesible en Drive.")
            continue

        # 2. Análisis local con PyMuPDF (0 tokens de IA, detecta texto y filtra en 20ms)
        info_local = analizar_pdf_localmente(contenido, cofradia)
        if info_local.get("tipo") == "DESCARTADO_LOCAL":
            print(f"   ✗ Descarte local en 0.02s (0 tokens gastados): {info_local['motivo']}")
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!H{row_num}:I{row_num}",
                valueInputOption="RAW",
                body={"values": [["DESCARTADO", f"{origen} [FiltroLocal]".strip()]]}
            ).execute()
            descartadas_loc += 1
            procesadas += 1
            continue

        es_solo_texto = (info_local.get("tipo") == "TEXTO_OCR")
        texto_extracto = info_local.get("texto", "")
        pag_hallazgo = info_local.get("pag_hallazgo", 1)
        partes_bin = [info_local.get("bytes")] if info_local.get("bytes") else []

        # 3. Prompt forense hiper-concentrado
        prompt = generar_prompt_forense(archivo, cofradia, pag_hallazgo, texto_extracto)

        # 4. Invocación Round-Robin optimizada (Groq texto -> Gemini Flash-Lite)
        res_ia = llamar_ia_multiruta(prompt, partes_bin, es_solo_texto, procesadas)
        if not res_ia:
            print("   ⚠️ Sin respuesta válida de IA; se reintentará en el siguiente pase.")
            continue

        if res_ia.get("es_murcia_capital") is False:
            print("   ✗ La IA confirmó municipio ajeno.")
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!H{row_num}:I{row_num}",
                valueInputOption="RAW",
                body={"values": [["DESCARTADO", f"{origen} [Descarte_IA]".strip()]]}
            ).execute()
            descartadas_ia += 1
            procesadas += 1
            continue

        # 5. Guardado blindado de Evidencia y Láminas en Sheets
        n_fec = res_ia.get("fecha_exacta") or fecha
        n_per = res_ia.get("periodico_o_fuente") or periodico
        n_cof = res_ia.get("cofradia_real") or cofradia
        n_res = res_ia.get("resumen_fiel") or resumen
        n_ane = res_ia.get("anecdota_literal") or anecdota
        n_val = str(res_ia.get("valoracion") or valoracion)

        evid = res_ia.get("evidencia_localizada") or {}
        n_pag = str(evid.get("pagina") or pag_hallazgo)
        n_cita = str(evid.get("cita_literal_exacta") or "").strip()
        n_laminas = json.dumps(res_ia, ensure_ascii=False, indent=2)

        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!B{row_num}:M{row_num}",
            valueInputOption="RAW",
            body={"values": [[
                n_fec, n_per, n_cof, n_res, n_ane, n_val,
                estado or "SIN USAR",
                f"{origen} [AltaProd_Blindado]".strip(),
                drive_url,
                n_pag, n_cita, n_laminas
            ]]}
        ).execute()

        blindadas += 1
        procesadas += 1
        modo_txt = "TEXTO (800 tokens)" if es_solo_texto else "VISIÓN (1 pág)"
        print(f"   ✓ [BLINDADO {modo_txt}] Pág. {n_pag} | Cita: {n_cita[:70]}... | Láminas: {len(res_ia.get('laminas_carrusel', []))}")
        time.sleep(1.2)  # Pausa profiláctica anti-burst

    sig = ultima_fila + 1 if ultima_fila < total_filas else 2
    guardar_cursor(fila_c, sig, "COMPLETADO_VUELTA" if sig == 2 else "EN_CURSO")

    print(f"\n==========================================================")
    print(f"  Turno finalizado en {int(time.time() - t0)}s: {procesadas} procesadas | Blindadas: {blindadas} | Descarte Local: {descartadas_loc} | Descarte IA: {descartadas_ia} | Próxima fila: {sig}")
    print("==========================================================")


if __name__ == "__main__":
    main()