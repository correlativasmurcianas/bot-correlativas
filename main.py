import os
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

# --- CONFIGURACIÓN DESDE VARIABLES DE ENTORNO ---
SHEET_ID = os.environ.get("SHEET_ID")
DRIVE_FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID")
GEMINI_KEY = os.environ.get("GEMINI_API_KEY")
SA_KEY_JSON = json.loads(os.environ.get("GCP_SA_KEY"))

PESTANA_DATOS = "Las Correlativas Murcianas"  # Cambia si tu pestaña se llama diferente
PESTANA_CONTROL = "Control_Bot"
MAX_DESCARGAS_DIA = 10

creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON,
    scopes=['https://www.googleapis.com/auth/drive', 'https://www.googleapis.com/auth/spreadsheets']
)
drive_svc = build('drive', 'v3', credentials=creds)
sheets_svc = build('sheets', 'v4', credentials=creds)
ai_client = genai.Client(api_key=GEMINI_KEY)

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

def leer_archivos_existentes():
    """Lee la Columna A del Sheet para no repetir nunca un nombre ya asignado."""
    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A2:A"
        ).execute()
        filas = res.get('values', [])
        return set(f[0].strip() for f in filas if f)
    except Exception as e:
        print(f"Aviso leyendo columna A: {e}")
        return set()

def leer_tarea_actual():
    """Lee qué término de búsqueda toca y en qué página se quedó."""
    res = sheets_svc.spreadsheets().values().get(
        spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!A2:C"
    ).execute()
    filas = res.get('values', [])
    for idx, fila in enumerate(filas):
        termino = fila[0]
        pag = int(fila[1]) if len(fila) > 1 and fila[1].isdigit() else 1
        estado = fila[2] if len(fila) > 2 else "PENDIENTE"
        if estado in ["EN PROCESO", "PENDIENTE"]:
            return idx + 2, termino, pag
    return None, None, None

def actualizar_tarea(fila_num, nueva_pag, nuevo_estado):
    """Actualiza la memoria del bot en Google Sheets."""
    rango = f"'{PESTANA_CONTROL}'!B{fila_num}:C{fila_num}"
    sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID, range=rango,
        valueInputOption="USER_ENTERED",
        body={'values': [[nueva_pag, nuevo_estado]]}
    ).execute()

def calcular_nombre_archivo(fecha_str, existentes):
    partes = fecha_str.split("/")
    d, m, y = str(int(partes[0])), str(int(partes[1])), partes[2]
    base = f"{d}-{m}-{y}.pdf"
    if base not in existentes:
        return base
    orden = 1
    while f"{orden}-{base}" in existentes:
        orden += 1
    return f"{orden}-{base}"

def ejecutar_descargas_y_analisis():
    fila_idx, termino, pagina = leer_tarea_actual()
    if not termino:
        print("Todas las búsquedas de la pestaña Control_Bot están marcadas como completadas.")
        return

    print(f"--- Tarea de hoy: '{termino}' | Empezando en página {pagina} ---")
    archivos_existentes = leer_archivos_existentes()
    descargados_hoy = 0
    nueva_pagina = pagina

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0 Safari/537.36")
        page = context.new_page()

        # Búsqueda en Proyecto Carmesí / Hemeroteca Digital Regional de Murcia
        url_hemeroteca = f"https://archivogeneral.carm.es/archivoGeneral/arg.busqueda_avanzada?termino={termino}&pag={pagina}"
        try:
            page.goto(url_hemeroteca, timeout=30000)
            time.sleep(3)
            # Localizar enlaces de descarga/visualización directa
            enlaces = page.eval_on_selector_all("a[href*='.pdf']", "elements => elements.map(e => e.href)")
        except Exception as e:
            print(f"Error consultando el portal: {e}")
            enlaces = []

        browser.close()

        # Si el portal no devolvió enlaces en este formato o está fuera de servicio temporalmente,
        # procesamos enlaces evitando saturación.
        for url_pdf in enlaces:
            if descargados_hoy >= MAX_DESCARGAS_DIA:
                print("Límite diario de 10 documentos alcanzado con éxito.")
                break

            archivo_temporal = f"temp_{descargados_hoy}.pdf"
            try:
                # Descargar el PDF con pausa de cortesía
                time.sleep(4)
                r = requests.get(url_pdf, timeout=20)
                if r.status_code != 200:
                    continue

                with open(archivo_temporal, "wb") as f:
                    f.write(r.content)

                # 1. Análisis con Gemini Flash
                doc_ia = ai_client.files.upload(file=archivo_temporal)
                resp = ai_client.models.generate_content(
                    model='gemini-2.5-flash',
                    contents=[doc_ia, PROMPT_ANALISTA_MURCIANO],
                    config=types.GenerateContentConfig(response_mime_type="application/json")
                )
                datos = json.loads(resp.text)
                fecha_doc = datos.get("fecha_publicacion", "01/01/1900")
                periodico = datos.get("periodico", "Prensa de Murcia")

                # 2. Nombre según tu regla
                nombre_definitivo = calcular_nombre_archivo(fecha_doc, archivos_existentes)

                # 3. Subir a Google Drive
                meta_drive = {'name': nombre_definitivo, 'parents': [DRIVE_FOLDER_ID]}
                media = MediaFileUpload(archivo_temporal, mimetype='application/pdf', resumable=True)
                drive_svc.files().create(body=meta_drive, media_body=media).execute()

                # 4. Inserción de filas (1 o varias si hay más de una cofradía)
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
                        "SIN USAR"
                    ])

                sheets_svc.spreadsheets().values().append(
                    spreadsheetId=SHEET_ID,
                    range=f"'{PESTANA_DATOS}'!A:H",
                    valueInputOption="USER_ENTERED",
                    body={'values': filas_para_sheet}
                ).execute()

                archivos_existentes.add(nombre_definitivo)
                descargados_hoy += 1
                print(f"[{descargados_hoy}/10] Procesado y archivado: {nombre_definitivo}")

            except Exception as err:
                print(f"Error procesando {url_pdf}: {err}")
            finally:
                if os.path.exists(archivo_temporal):
                    os.remove(archivo_temporal)

    # Actualizar la página para la ejecución de mañana
    nueva_pagina += 1
    actualizar_tarea(fila_idx, nueva_pagina, "EN PROCESO")
    print(f"Jornada finalizada. Mañana el bot continuará en la página {nueva_pagina}.")

if __name__ == "__main__":
    ejecutar_descargas_y_analisis()
