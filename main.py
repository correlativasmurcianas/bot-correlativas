import os
import re
import json
import time
import base64
import requests
from datetime import datetime
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google import genai
from google.genai import types

# --- 1. CONFIGURACIÓN E IDENTIFICADORES ---
RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()

GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
indice_clave = 0

SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID

PESTANA_DATOS = "Hemeroteca"
PESTANA_CONTROL = "Control_Bot"
MAX_DESCARGAS_TURNO = 5
MAX_CONSULTAS_IA_TURNO = 8

MODELOS_GEMINI = ["gemini-3.8-flash", "gemini-3.5-flash", "gemini-3.6-flash"]
STOP_WORDS = {"de", "del", "la", "el", "los", "las", "en", "y", "a", "por", "para", "con"}

# --- 2. AUTENTICACIÓN GOOGLE ---
SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=['https://www.googleapis.com/auth/spreadsheets']
)
sheets_svc = build('sheets', 'v4', credentials=creds)

def get_ai_client():
    global indice_clave
    k = GEMINI_KEYS[indice_clave] if GEMINI_KEYS else ""
    return genai.Client(api_key=k)

ai_client = get_ai_client()

print("==================================================")
print("     CORRELATIVAS MURCIANAS BOT - MOTOR PANDORA   ")
print("==================================================")
print(f"-> Conectado como: {creds.service_account_email}")
print(f"-> Google Sheet: {SHEET_ID}")
print(f"-> Carpeta Drive: {DRIVE_FOLDER_ID}")
print("==================================================")

PROMPT_ANALISTA_MURCIANO = """
Actúa como archivero y veterano nazareno de Murcia para 'Correlativas Murcianas'.
Analiza con rigor esta página de periódico histórico y extrae:
1. Cabecera del diario o fuente (ej. 'El Liberal', 'La Paz', 'Diario de Murcia', 'La Verdad', 'Línea', etc.).
2. Fecha exacta en formato DD/MM/AAAA. Si solo aparece el año, usa 01/01/AAAA.
3. Desglose independiente por cada cofradía de Murcia mencionada. Si habla de Murcia en general sin cofradía, pon "General".
4. Resumen conciso, anécdota destacada y valoración histórica (1 al 10).

Devuelve ESTRICTAMENTE este JSON:
{
  "periodico": "Nombre Diario",
  "fecha_publicacion": "DD/MM/AAAA",
  "analisis": [
    {
      "cofradia": "Nombre de Cofradía o 'General'",
      "resumen": "Resumen conciso",
      "anecdota": "Curiosidad histórica",
      "valoracion": 8
    }
  ]
}
"""

def analizar_con_ia(contenido_bytes, mime_type):
    global ai_client, indice_clave
    part = types.Part.from_bytes(data=contenido_bytes, mime_type=mime_type)

    for mod in MODELOS_GEMINI:
        try:
            print(f"   -> Analizando con IA ({mod})...")
            resp = ai_client.models.generate_content(
                model=mod,
                contents=[part, PROMPT_ANALISTA_MURCIANO],
                config=types.GenerateContentConfig(response_mime_type="application/json")
            )
            return json.loads(resp.text), False
        except Exception as e:
            err = str(e)
            if "503" in err:
                time.sleep(2)
                continue
            if "429" in err or "RESOURCE_EXHAUSTED" in err:
                if indice_clave + 1 < len(GEMINI_KEYS):
                    indice_clave += 1
                    print(f"   [AVISO] Cambiando a clave de respaldo {indice_clave + 1}...")
                    ai_client = get_ai_client()
                    break
                print(f"   [CUOTA] Límite diario alcanzado en Google AI.")
                return None, True
            break
    return None, False

def subir_a_drive(contenido_bytes, nombre_archivo, mime_type):
    if not DRIVE_UPLOAD_URL:
        return {}
    b64 = base64.b64encode(contenido_bytes).decode("utf-8")
    payload = {
        "folderId": DRIVE_FOLDER_ID,
        "fileName": nombre_archivo,
        "mimeType": mime_type,
        "fileBase64": b64
    }
    r = requests.post(DRIVE_UPLOAD_URL, json=payload, timeout=25)
    return r.json() if r.status_code == 200 else {}

def leer_archivos_existentes():
    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A2:A"
        ).execute()
        return set(f[0].strip() for f in res.get('values', []) if f)
    except Exception:
        return set()

def leer_siguiente_termino():
    res = sheets_svc.spreadsheets().values().get(
        spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!A2:D"
    ).execute()
    filas = res.get('values', [])
    cola = []
    for idx, f in enumerate(filas):
        termino = f[0].strip() if len(f) > 0 and f[0] else ""
        if not termino:
            continue
        pag = int(f[1]) if len(f) > 1 and str(f[1]).isdigit() else 1
        ult = f[2].strip() if len(f) > 2 else ""
        estado = f[3].strip().upper() if len(f) > 3 else "ACTIVO"
        if estado != "PAUSADO":
            cola.append({"fila": idx + 2, "termino": termino, "pagina": pag, "fecha": ult})
    
    cola.sort(key=lambda x: x["fecha"] if x["fecha"] else "0000-00-00 00:00")
    return cola[0] if cola else None

def actualizar_termino(fila, pag):
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!B{fila}:C{fila}",
        valueInputOption="USER_ENTERED",
        body={'values': [[pag, ahora]]}
    ).execute()

def calcular_nombre(fecha_str, ext, existentes):
    try:
        partes = fecha_str.split("/")
        d = str(int(partes[0])) if int(partes[0]) > 0 else "1"
        m = str(int(partes[1])) if int(partes[1]) > 0 else "1"
        y = partes[2] if int(partes[2]) > 1000 else "1900"
        base = f"{d}-{m}-{y}.{ext}"
    except Exception:
        base = f"doc_{int(time.time())}.{ext}"
    if base not in existentes:
        return base
    orden = 1
    while f"{orden}-{base}" in existentes:
        orden += 1
    return f"{orden}-{base}"

# ==============================================================================
# BÚSQUEDA REAL EN PANDORA (ARCHIVO MUNICIPAL Y REGIONAL)
# ==============================================================================
def buscar_paginas_reales_pandora(termino, pagina):
    """
    Usa los parámetros nativos de Pandora:
    w = palabra clave
    f = text (busca en el OCR)
    g = pages (devuelve páginas sueltas, no ejemplares completos)
    view = hemeroteca
    """
    offset = (pagina - 1) * 10
    headers = {"User-Agent": "Mozilla/5.0"}
    
    bases = [
        "https://www.archivodemurcia.es/p_pandora4",
        "http://hemeroteca.regmurcia.com"
    ]
    
    resultados = []
    
    for base in bases:
        url = f"{base}/results.vm?w={requests.utils.quote(termino)}&f=text&g=pages&view=hemeroteca&l=10&s={offset}&lang=es"
        print(f"-> Conectando a {base} con consulta nativa: {termino}")
        try:
            r = requests.get(url, headers=headers, timeout=(3, 8))
            html = r.text
            
            # Extraer enlaces a las páginas de resultados encontradas
            matches = re.findall(r'id=([0-9]{6,12})[^"\'<>]*page=([0-9]+)', html)
            
            # Filtro de seguridad: excluir los IDs fijos de muestra que no sean parte del resultado
            vistos = set()
            for did, p in matches:
                # 0000183365 y 0000183307 son los destacados fijos del pie de página
                if did in ["0000183365", "0000183307"]:
                    continue
                clave = f"{did}_{p}"
                if clave not in vistos:
                    vistos.add(clave)
                    resultados.append({"id": did, "pagina": p, "base": base})
            
            if resultados:
                print(f"   [ÉXITO] Se han localizado {len(resultados)} páginas auténticas con coincidencias.")
                break
        except Exception as e:
            print(f"   Aviso en {base}: {e}")

    return resultados

def descargar_facsimil(base, doc_id, num_pag):
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "image/*"}
    url = f"{base}/medium.raw?id={doc_id}&page={num_pag}"
    try:
        r = requests.get(url, headers=headers, timeout=(3, 8))
        if r.status_code == 200 and len(r.content) > 3000:
            if r.content.startswith(b"\xff\xd8\xff"):
                return r.content, "jpg", "image/jpeg"
            elif r.content.startswith(b"%PDF"):
                return r.content, "pdf", "application/pdf"
    except Exception:
        pass
    return None, None, None

def main():
    inicio = time.time()
    existentes = leer_archivos_existentes()
    
    tarea = leer_siguiente_termino()
    if not tarea:
        print("[INFO] No hay términos activos en Control_Bot.")
        return

    termino = tarea["termino"]
    pagina = tarea["pagina"]
    fila = tarea["fila"]

    print("==================================================")
    print(f"TURNO DE HOY: '{termino}' | Bloque catálogo: {pagina}")
    print("==================================================")

    documentos = buscar_paginas_reales_pandora(termino, pagina)
    print(f"-> Documentos auténticos listos: {len(documentos)}")
    
    guardados = 0

    for doc in documentos:
        if (time.time() - inicio) > 60 or guardados >= MAX_DESCARGAS_TURNO:
            break

        doc_id = doc["id"]
        p = doc["pagina"]
        base = doc["base"]

        print(f"\nDescargando página real del periódico: {doc_id} (Pág. {p})...")
        contenido, ext, mime = descargar_facsimil(base, doc_id, p)
        if not contenido:
            continue

        datos_ia, cuota = analizar_con_ia(contenido, mime)
        if cuota:
            print("[AVISO] Cuota diaria de IA alcanzada. Guardando turno.")
            break
        if not datos_ia:
            continue

        fecha_doc = datos_ia.get("fecha_publicacion", "01/01/1900")
        periodico = datos_ia.get("periodico", "Archivo Municipal de Murcia")
        nombre_def = calcular_nombre(fecha_doc, ext, existentes)

        print(f"   -> [GUARDANDO] Subiendo a Drive personal: {nombre_def}...")
        subir_a_drive(contenido, nombre_def, mime)

        # Inserción en Sheets
        fecha_hoy = datetime.now().strftime("%d/%m/%Y")
        filas = []
        for it in datos_ia.get("analisis", []):
            filas.append([
                nombre_def, fecha_doc, periodico,
                it.get("cofradia", "General"), it.get("resumen", ""),
                it.get("anecdota", ""), int(it.get("valoracion", 5)),
                "SIN USAR", f"BOT ({fecha_hoy})"
            ])

        sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A:I",
            valueInputOption="USER_ENTERED", body={'values': filas}
        ).execute()

        existentes.add(nombre_def)
        guardados += 1
        print(f"   -> [ÉXITO {guardados}/{MAX_DESCARGAS_TURNO}] Guardado en Sheet y Drive: {nombre_def}")

    actualizar_termino(fila, pagina + 1)
    duracion = int(time.time() - inicio)
    print(f"\n==================================================")
    print(f"[FIN] Turno finalizado en {duracion} segundos.")
    print(f"Archivos guardados hoy: {guardados}")
    print("Mañana le tocará al siguiente término de la lista.")
    print("==================================================")

if __name__ == "__main__":
    main()
