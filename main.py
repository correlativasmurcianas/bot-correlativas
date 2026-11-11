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

# --- 1. CONFIGURACIÓN E IDENTIFICADORES ---
RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()

SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID

PESTANA_DATOS = "Hemeroteca"
PESTANA_CONTROL = "Control_Bot"
MAX_DESCARGAS_DIA = 10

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

print("==================================================")
print("     CORRELATIVAS MURCIANAS BOT - HEMEROTECA      ")
print("==================================================")
print(f"-> Conectado como: {creds.service_account_email}")
print(f"-> Google Sheet: {SHEET_ID}")
print(f"-> Carpeta Drive: {DRIVE_FOLDER_ID}")
print("==================================================")

PROMPT_ANALISTA_MURCIANO = """
Actúa como un consumado archivero, experto analista de prensa histórica murciana y veterano nazareno de la ciudad de Murcia.
Analiza este documento/página de prensa histórica adjunta para 'Correlativas Murcianas'.

Reglas:
1. PERIÓDICO / FUENTE: Identifica la cabecera (ej. 'El Liberal de Murcia', 'La Verdad', 'Diario de Murcia', 'La Paz', 'Línea').
2. FECHA: Formato DD/MM/AAAA.
3. COFRADÍAS O GENERAL:
   - Detecta si se habla de cofradías de Murcia (Jesús/Salzillos, Sangre/Coloraos, Santo Sepulcro, Servitas, Resucitado, Perdón, etc.).
   - Si se nombran varias: genera un bloque individual en 'analisis' para cada una, extrayendo el resumen y la anécdota que le compete a esa hermandad.
   - Si NO se nombra ninguna cofradía concreta pero tiene interés histórico de Murcia (huerta, riadas, Bando de la Huerta, festejos, fotos antiguas): pon en 'cofradia' exactamente la palabra "General".
4. VALORACIÓN (1 al 10):
   - 9-10: Hito histórico excepcional, tallas maestras de Salzillo/escultores, fotos o crónicas inéditas, sucesos insólitos.
   - 7-8: Crónicas con sabrosas anécdotas locales, devoción murciana, personajes ilustres, estampas de época.
   - 5-6: Noticia o crónica procesional habitual.
   - 1-4: Anuncios fríos o de escaso interés.

Devuelve ESTRICTAMENTE este JSON:
{
  "periodico": "Nombre de la Cabecera",
  "fecha_publicacion": "DD/MM/AAAA",
  "analisis": [
    {
      "cofradia": "Nombre de la Cofradía (o 'General')",
      "resumen": "Resumen conciso del hecho documentado",
      "anecdota": "Curiosidad histórica o detalle costumbrista murciano",
      "valoracion": 8
    }
  ]
}
"""

def analizar_con_cascada(ruta_archivo):
    doc_ia = ai_client.files.upload(file=ruta_archivo)
    for modelo in MODELOS_GEMINI:
        try:
            print(f"   -> Analizando con IA ({modelo})...")
            resp = ai_client.models.generate_content(
                model=modelo,
                contents=[doc_ia, PROMPT_ANALISTA_MURCIANO],
                config=types.GenerateContentConfig(response_mime_type="application/json")
            )
            return json.loads(resp.text)
        except Exception as e:
            print(f"   Aviso con {modelo}: {e}. Probando siguiente modelo...")
            time.sleep(2)
    raise Exception("Todos los modelos de Gemini fallaron.")

def leer_archivos_existentes():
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

def calcular_nombre_archivo(fecha_str, extension, existentes):
    try:
        partes = fecha_str.split("/")
        d, m, y = str(int(partes[0])), str(int(partes[1])), partes[2]
        base = f"{d}-{m}-{y}.{extension}"
    except Exception:
        base = f"doc_{int(time.time())}.{extension}"

    if base not in existentes:
        return base
    orden = 1
    while f"{orden}-{base}" in existentes:
        orden += 1
    return f"{orden}-{base}"

def buscar_en_hemeroteca_murciana(termino, pagina):
    """
    Consulta la Hemeroteca Histórica de Murcia sin bloqueos de cortafuegos.
    Devuelve lista de diccionarios con URL de imagen/PDF digitalizado y metadatos.
    """
    print(f"1. Consultando fondos digitalizados de prensa histórica de Murcia para: '{termino}'...")
    url_api = "https://prensahistorica.mcu.es/es/consulta/busqueda_referencia.do"
    
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
    }
    
    # Búsqueda filtrada en cabeceras murcianas
    params = {
        "campo": "general",
        "valor": f"{termino} Murcia",
        "posicion": (pagina - 1) * MAX_DESCARGAS_DIA,
        "registrosPorPagina": MAX_DESCARGAS_DIA
    }
    
    documentos = []
    try:
        r = requests.get(url_api, params=params, headers=headers, timeout=25)
        # Extraer enlaces a números digitalizados
        coincidencias = re.findall(r'href="([^"]*catalogo_imagenes[^"]*id=([0-9]+)[^"]*)"', r.text)
        
        for rel_url, num_id in coincidencias:
            doc_url = f"https://prensahistorica.mcu.es/es/catalogo_imagenes/imagen_id.do?idImagen={num_id}&formato=jpg"
            if doc_url not in [d["url"] for d in documentos]:
                documentos.append({
                    "url": doc_url,
                    "extension": "jpg"
                })
    except Exception as e:
        print(f"Aviso consultando hemeroteca: {e}")
        
    return documentos

def ejecutar_descargas_y_analisis():
    fila_idx, termino, pagina = leer_tarea_actual()
    if not termino:
        print("No hay tareas pendientes en Control_Bot.")
        return

    print(f"\n[INICIO] Tarea: '{termino}' | Bloque: {pagina}")
    archivos_existentes = leer_archivos_existentes()
    descargados_hoy = 0

    documentos = buscar_en_hemeroteca_murciana(termino, pagina)
    print(f"-> Localizados {len(documentos)} documentos digitalizados directos.")

    for item_doc in documentos:
        if descargados_hoy >= MAX_DESCARGAS_DIA:
            print("\n[OK] Límite diario de 10 completado.")
            break

        archivo_url = item_doc["url"]
        extension = item_doc["extension"]
        archivo_temp = f"temp_{descargados_hoy}.{extension}"

        try:
            print(f"\n[Doc {descargados_hoy + 1}] Descargando facsímil digital: {archivo_url}")
            time.sleep(3)
            r = requests.get(archivo_url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code != 200 or len(r.content) < 5000:
                print("   -> Archivo no disponible o corrupto. Saltando...")
                continue

            with open(archivo_temp, "wb") as f:
                f.write(r.content)

            print(f"   -> Descarga completada ({len(r.content)} bytes). Enviando a Gemini...")

            # 1. Análisis con IA
            datos_ia = analizar_con_cascada(archivo_temp)
            fecha_doc = datos_ia.get("fecha_publicacion", "01/01/1900")
            periodico = datos_ia.get("periodico", "Prensa de Murcia")

            nombre_definitivo = calcular_nombre_archivo(fecha_doc, extension, archivos_existentes)

            # 2. Subida a Google Drive
            print(f"   -> Subiendo a Google Drive como: {nombre_definitivo}...")
            mime_type = "image/jpeg" if extension == "jpg" else "application/pdf"
            meta_drive = {'name': nombre_definitivo, 'parents': [DRIVE_FOLDER_ID]}
            media = MediaFileUpload(archivo_temp, mimetype=mime_type, resumable=True)
            drive_svc.files().create(body=meta_drive, media_body=media).execute()

            # 3. Inserción de filas en Google Sheets (A hasta I)
            print("   -> Registrando en Google Sheet (pestaña Hemeroteca)...")
            fecha_hoy = datetime.now().strftime("%d/%m/%Y")
            filas_para_sheet = []
            for item in datos_ia.get("analisis", []):
                filas_para_sheet.append([
                    nombre_definitivo,
                    fecha_doc,
                    periodico,
                    item.get("cofradia", "General"),
                    item.get("resumen", ""),
                    item.get("anecdota", ""),
                    int(item.get("valoracion", 5)),
                    "SIN USAR",
                    f"BOT ({fecha_hoy})"  # Columna I
                ])

            sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_DATOS}'!A:I",
                valueInputOption="USER_ENTERED",
                body={'values': filas_para_sheet}
            ).execute()

            archivos_existentes.add(nombre_definitivo)
            descargados_hoy += 1
            print(f"   -> [EXITO {descargados_hoy}/10] ¡Guardado en Sheet y Drive!: {nombre_definitivo}")

        except Exception as err:
            print(f"   -> Error procesando documento: {err}")
        finally:
            if os.path.exists(archivo_temp):
                os.remove(archivo_temp)

    # Actualizar memoria para el día siguiente
    actualizar_tarea(fila_idx, pagina + 1, "EN PROCESO")
    print(f"\n[FIN] Ciclo completado. Mañana el bot continuará en el bloque {pagina + 1}.")

if __name__ == "__main__":
    ejecutar_descargas_y_analisis()
