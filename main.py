import os
import re
import json
import time
import requests
from datetime import datetime
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google import genai
from google.genai import types
from playwright.sync_api import sync_playwright

# --- 1. CONFIGURACIÓN Y LIMPIEZA DE IDENTIFICADORES ---
RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()

if "/d/" in RAW_SHEET_ID:
    SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0]
else:
    SHEET_ID = RAW_SHEET_ID

if "folders/" in RAW_DRIVE_ID:
    DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0]
else:
    DRIVE_FOLDER_ID = RAW_DRIVE_ID

PESTANA_DATOS = "Hemeroteca"
PESTANA_CONTROL = "Control_Bot"
MAX_DESCARGAS_DIA = 10

# MODELOS GRATUITOS EN CASCADA (Fallback)
MODELOS_GEMINI = [
    "gemini-2.0-flash",
    "gemini-1.5-flash",
    "gemini-1.5-pro"
]

# --- 2. AUTENTICACIÓN GOOGLE ---
SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON,
    scopes=['https://www.googleapis.com/auth/drive', 'https://www.googleapis.com/auth/spreadsheets']
)

drive_svc = build('drive', 'v3', credentials=creds)
sheets_svc = build('sheets', 'v4', credentials=creds)
ai_client = genai.Client(api_key=GEMINI_KEY)

# --- 3. DIAGNÓSTICO EN CONSOLA ---
print("==================================================")
print("              DIAGNÓSTICO DE CONEXIÓN             ")
print("==================================================")
print(f"-> Email del bot a autorizar en Google: {creds.service_account_email}")
print(f"-> ID procesado del Sheet: {SHEET_ID}")
print(f"-> ID procesado de Drive: {DRIVE_FOLDER_ID}")
print(f"-> Modelos IA en cascada: {', '.join(MODELOS_GEMINI)}")
print("==================================================")

PROMPT_ANALISTA_MURCIANO = """
Actúa como un consumado archivero, experto analista de prensa histórica murciana y veterano nazareno de la ciudad de Murcia.
Analiza este documento/prensa histórica adjunta para 'Correlativas Murcianas'.

Reglas:
1. PERIÓDICO: Identifica el diario (ej. 'Línea', 'La Verdad', 'El Liberal', 'Diario de Murcia', 'La Paz', 'Prensa de Murcia').
2. FECHA: Formato DD/MM/AAAA.
3. COFRADÍAS O GENERAL:
   - Detecta si se habla de cofradías de Murcia (Jesús, Sangre/Coloraos, Sepulcro, Servitas, Resucitado, Perdón, etc.).
   - Si se nombran varias: genera un bloque individual en 'analisis' para cada una, extrayendo el resumen y la anécdota que le compete a esa hermandad.
   - Si NO se nombra ninguna cofradía concreta pero tiene interés histórico de Murcia (huerta, riadas, Bando, fiestas): pon en 'cofradia' exactamente la palabra "General".
4. VALORACIÓN (1 al 10):
   - 9-10: Hito histórico excepcional, estrenos de Salzillo/escultores, sucesos insólitos, altísimo gancho en redes.
   - 7-8: Crónicas con sabrosas anécdotas locales, traslados antiguos, personajes ilustres y devoción murciana.
   - 5-6: Noticia o crónica procesional ordinaria.
   - 1-4: Anuncios breves o notas administrativas frías.

Devuelve ESTRICTAMENTE este JSON:
{
  "periodico": "Nombre del Periódico",
  "fecha_publicacion": "DD/MM/AAAA",
  "analisis": [
    {
      "cofradia": "Nombre de la Cofradía (o 'General')",
      "resumen": "Resumen conciso del hecho documentado",
      "anecdota": "Curiosidad, dato costumbrista o detalle llamativo",
      "valoracion": 8
    }
  ]
}
"""

def analizar_con_cascada(archivo_temporal):
    doc_ia = ai_client.files.upload(file=archivo_temporal)
    
    for modelo in MODELOS_GEMINI:
        try:
            print(f"-> Analizando con modelo: {modelo}...")
            resp = ai_client.models.generate_content(
                model=modelo,
                contents=[doc_ia, PROMPT_ANALISTA_MURCIANO],
                config=types.GenerateContentConfig(response_mime_type="application/json")
            )
            return json.loads(resp.text)
        except Exception as e:
            print(f"Aviso: {modelo} dio error ({e}). Probando siguiente...")
            time.sleep(2)
            
    raise Exception("Todos los modelos de Gemini disponibles en cascada fallaron.")

def leer_archivos_existentes():
    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A2:A"
        ).execute()
        filas = res.get('values', [])
        return set(f[0].strip() for f in filas if f)
    except Exception as e:
        print(f"Aviso leyendo columna A de {PESTANA_DATOS}: {e}")
        return set()

def leer_tarea_actual():
    res = sheets_svc.spreadsheets().values().get(
        spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!A2:C"
    ).execute()
    filas = res.get('values', [])
    for idx, fila in enumerate(filas):
        termino = fila[0]
        pag = int(fila[1]) if len(fila) > 1 and str(fila[1]).isdigit() else 1
        estado = fila[2] if len(fila) > 2 else "PENDIENTE"
        if estado in ["EN PROCESO", "PENDIENTE"]:
            return idx + 2, termino, pag
    return None, None, None

def actualizar_tarea(fila_num, nueva_pag, nuevo_estado):
    rango = f"'{PESTANA_CONTROL}'!B{fila_num}:C{fila_num}"
    sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID, range=rango,
        valueInputOption="USER_ENTERED",
        body={'values': [[nueva_pag, nuevo_estado]]}
    ).execute()

def calcular_nombre_archivo(fecha_str, existentes):
    try:
        partes = fecha_str.split("/")
        d, m, y = str(int(partes[0])), str(int(partes[1])), partes[2]
        base = f"{d}-{m}-{y}.pdf"
    except Exception:
        base = f"doc_{int(time.time())}.pdf"

    if base not in existentes:
        return base
    orden = 1
    while f"{orden}-{base}" in existentes:
        orden += 1
    return f"{orden}-{base}"

def ejecutar_descargas_y_analisis():
    fila_idx, termino, pagina = leer_tarea_actual()
    if not termino:
        print("No hay tareas pendientes en Control_Bot.")
        return

    print(f"--- Buscando: '{termino}' | Página: {pagina} ---")
    archivos_existentes = leer_archivos_existentes()
    descargados_hoy = 0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
        page = context.new_page()

        url_hemeroteca = f"https://archivogeneral.carm.es/archivoGeneral/arg.busqueda_avanzada?termino={termino}&pag={pagina}"
        try:
            page.goto(url_hemeroteca, timeout=30000)
            time.sleep(3)
            enlaces = page.eval_on_selector_all("a[href*='.pdf']", "elements => elements.map(e => e.href)")
            print(f"-> Enlaces directos encontrados en esta página: {len(enlaces)}")
        except Exception as e:
            print(f"Aviso consultando portal: {e}")
            enlaces = []

        browser.close()

        for url_pdf in enlaces:
            if descargados_hoy >= MAX_DESCARGAS_DIA:
                print("Límite diario de 10 completado.")
                break

            archivo_temporal = f"temp_{descargados_hoy}.pdf"
            try:
                time.sleep(4)
                r = requests.get(url_pdf, timeout=20)
                if r.status_code != 200:
                    continue

                with open(archivo_temporal, "wb") as f:
                    f.write(r.content)

                # Análisis con IA en cascada
                datos = analizar_con_cascada(archivo_temporal)
                fecha_doc = datos.get("fecha_publicacion", "01/01/1900")
                periodico = datos.get("periodico", "Prensa de Murcia")

                nombre_definitivo = calcular_nombre_archivo(fecha_doc, archivos_existentes)

                # Subida a Drive
                meta_drive = {'name': nombre_definitivo, 'parents': [DRIVE_FOLDER_ID]}
                media = MediaFileUpload(archivo_temporal, mimetype='application/pdf', resumable=True)
                drive_svc.files().create(body=meta_drive, media_body=media).execute()

                # Registro en Sheets de A a I
                fecha_registro = datetime.now().strftime("%d/%m/%Y")
                filas_para_sheet = []
                for item in datos.get("analisis", []):
                    filas_para_sheet.append([
                        nombre_definitivo,
                        fecha_doc,
                        periodico,
                        item.get("cofradia", "General"),
                        item.get("resumen", ""),
                        item.get("anecdota", ""),
                        int(item.get("valoracion", 5)),
                        "SIN USAR",
                        f"BOT ({fecha_registro})"   # Columna I
                    ])

                sheets_svc.spreadsheets().values().append(
                    spreadsheetId=SHEET_ID,
                    range=f"'{PESTANA_DATOS}'!A:I",
                    valueInputOption="USER_ENTERED",
                    body={'values': filas_para_sheet}
                ).execute()

                archivos_existentes.add(nombre_definitivo)
                descargados_hoy += 1
                print(f"[{descargados_hoy}/10] Registrado: {nombre_definitivo}")

            except Exception as err:
                print(f"Error procesando documento: {err}")
            finally:
                if os.path.exists(archivo_temporal):
                    os.remove(archivo_temporal)

    actualizar_tarea(fila_idx, pagina + 1, "EN PROCESO")
    print("Ejecución finalizada con éxito.")

if __name__ == "__main__":
    ejecutar_descargas_y_analisis()
