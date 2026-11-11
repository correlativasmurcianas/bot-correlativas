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
print("             CORRELATIVAS MURCIANAS BOT           ")
print("==================================================")
print(f"-> Conectado como: {creds.service_account_email}")
print(f"-> Google Sheet: {SHEET_ID}")
print(f"-> Carpeta Drive: {DRIVE_FOLDER_ID}")
print("==================================================")

PROMPT_ANALISTA_MURCIANO = """
Actúa como un consumado archivero, experto analista de prensa histórica murciana y veterano nazareno de la ciudad de Murcia.
Analiza este documento, recorte o fotografía histórica adjunta para 'Correlativas Murcianas'.

Reglas:
1. PERIÓDICO / FUENTE: Identifica la cabecera o procedencia (ej. 'Línea', 'La Verdad', 'El Liberal', 'Diario de Murcia', 'Archivo General de Murcia', 'Fotografía Histórica').
2. FECHA: Formato DD/MM/AAAA. Si solo aparece el año, usa 01/01/AAAA.
3. COFRADÍAS O GENERAL:
   - Detecta si se habla de cofradías de Murcia (Jesús/Salzillos, Sangre/Coloraos, Santo Sepulcro, Servitas, Resucitado, Perdón, etc.).
   - Si se nombran varias: genera un bloque individual en 'analisis' para cada una, extrayendo el resumen y la anécdota que le compete a esa hermandad.
   - Si NO se nombra ninguna cofradía concreta pero tiene interés histórico de Murcia (huerta, riadas, Bando de la Huerta, festejos, planos, fotos antiguas): pon en 'cofradia' exactamente la palabra "General".
4. VALORACIÓN (1 al 10):
   - 9-10: Hito histórico excepcional, tallas maestras de Salzillo/escultores, fotos inéditas, sucesos insólitos, altísimo gancho en redes.
   - 7-8: Crónicas con sabrosas anécdotas locales, devoción murciana, personajes ilustres, estampas costumbristas.
   - 5-6: Noticia, foto o crónica estándar.
   - 1-4: Documentos fríos o de escaso interés para divulgación.

Devuelve ESTRICTAMENTE este JSON:
{
  "periodico": "Nombre de la Fuente o Diario",
  "fecha_publicacion": "DD/MM/AAAA",
  "analisis": [
    {
      "cofradia": "Nombre de la Cofradía (o 'General')",
      "resumen": "Resumen conciso del documento o fotografía",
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

def ejecutar_descargas_y_analisis():
    fila_idx, termino, pagina = leer_tarea_actual()
    if not termino:
        print("No hay tareas pendientes en Control_Bot.")
        return

    print(f"\n[INICIO] Búsqueda: '{termino}' | Página: {pagina}")
    archivos_existentes = leer_archivos_existentes()
    descargados_hoy = 0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")
        page = context.new_page()

        print("1. Conectando al portal del Archivo General de la Región de Murcia...")
        page.goto("https://archivogeneral.carm.es/archivoGeneral/arg.inicio", timeout=45000)
        time.sleep(3)

        print(f"2. Escribiendo '{termino}' en el buscador...")
        input_busq = page.locator("input:visible:not(#usu):not([name='usu'])").first
        input_busq.fill(termino)

        print("3. Marcando filtro 'Documentos digitalizados'...")
        try:
            page.get_by_text("Documentos digitalizados").first.click(timeout=3000)
            print("-> Filtro marcado correctamente.")
        except Exception:
            try:
                page.locator("input[type='radio']").nth(1).check()
                print("-> Radio button marcado por posición.")
            except Exception as e:
                print(f"Aviso al marcar digitalizados: {e}")

        print("4. Enviando búsqueda (pulsando ENTER y botón BUSCAR)...")
        # Pulsar enter en el teclado
        input_busq.press("Enter")
        time.sleep(2)

        # Si aún no ha navegado, pulsar el botón BUSCAR expresamente
        try:
            boton = page.locator("input[value*='BUSCAR' i], button:has-text('BUSCAR'), a:has-text('BUSCAR')").first
            if boton.count() > 0:
                boton.click(timeout=3000)
        except Exception:
            pass

        time.sleep(5)

        # Comprobar si se abrió en una pestaña secundaria emergente (Pop-up)
        if len(context.pages) > 1:
            print("-> Detectada nueva ventana emergente con los resultados. Cambiando de pestaña...")
            page = context.pages[-1]
            page.wait_for_load_state("domcontentloaded")
            time.sleep(3)

        print(f"-> URL activa tras buscar: {page.url}")

        # 5. Extraer enlaces a las fichas reales de resultados
        print("5. Escaneando fichas y documentos encontrados...")
        todos_enlaces = page.eval_on_selector_all("a", "elements => elements.map(e => e.href)")

        # Las fichas reales de detalle del archivo usan muestra_detalle, idDetalle o id=
        fichas_reales = [
            url for url in todos_enlaces 
            if any(k in url.lower() for k in ["muestra_detalle", "iddetalle", "detalle_documento", "p_id="])
        ]
        fichas_unicas = list(dict.fromkeys(fichas_reales))

        # Si no detectó por URL, buscamos los enlaces dentro de la tabla o contenedor de resultados
        if len(fichas_unicas) == 0:
            print("-> Buscando enlaces directos dentro del contenedor de resultados...")
            enlaces_tabla = page.locator("table a, .resultado a, .resultados a, td a").all()
            for a in enlaces_tabla:
                href = a.get_attribute("href")
                if href and href.startswith("http") and href not in fichas_unicas:
                    fichas_unicas.append(href)

        print(f"-> Fichas documentales reales localizadas: {len(fichas_unicas)}")

        for url_ficha in fichas_unicas:
            if descargados_hoy >= MAX_DESCARGAS_DIA:
                print("\n[OK] Límite diario de 10 documentos alcanzado.")
                break

            try:
                print(f"\n[Documento {descargados_hoy + 1}] Accediendo a: {url_ficha}")
                page.goto(url_ficha, timeout=30000)
                time.sleep(3)

                # Si tiene botón para abrir el visor de imágenes, lo pulsamos
                try:
                    boton_visor = page.locator("text='mostrar el visor', text='visor', a:has-text('visor')").first
                    if boton_visor.count() > 0:
                        boton_visor.click(timeout=3000)
                        time.sleep(2)
                except Exception:
                    pass

                archivo_url = None
                extension = "jpg"

                # 1. Comprobar si hay PDF
                enlace_pdf = page.locator("a[href*='.pdf']").first
                if enlace_pdf.count() > 0:
                    archivo_url = enlace_pdf.get_attribute("href")
                    extension = "pdf"
                else:
                    # 2. Comprobar imágenes en alta resolución o miniaturas ampliables
                    img_elem = page.locator("img[src*='imagenes'], img[src*='descarga'], img[src*='estaticoarchivo']").first
                    if img_elem.count() > 0:
                        archivo_url = img_elem.get_attribute("src")
                        extension = "jpg"

                if not archivo_url:
                    print("   -> No se encontró objeto digital descargable en esta ficha. Pasando a la siguiente...")
                    continue

                if archivo_url.startswith("/"):
                    archivo_url = f"https://archivogeneral.carm.es{archivo_url}"

                print(f"   -> Enlace del archivo localizado [{extension.upper()}]: {archivo_url}")
                archivo_temp = f"temp_{descargados_hoy}.{extension}"

                r = requests.get(archivo_url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
                if r.status_code != 200 or len(r.content) < 1000:
                    print("   -> Error descargando el binario del archivo.")
                    continue

                with open(archivo_temp, "wb") as f:
                    f.write(r.content)

                print(f"   -> Descargado con éxito ({len(r.content)} bytes). Pasando a la IA...")

                # Análisis con IA en cascada
                datos_ia = analizar_con_cascada(archivo_temp)
                fecha_doc = datos_ia.get("fecha_publicacion", "01/01/1900")
                periodico = datos_ia.get("periodico", "Archivo General de Murcia")

                nombre_definitivo = calcular_nombre_archivo(fecha_doc, extension, archivos_existentes)

                # Subir a Google Drive
                print(f"   -> Subiendo a Google Drive como: {nombre_definitivo}...")
                mime_type = "application/pdf" if extension == "pdf" else "image/jpeg"
                meta_drive = {'name': nombre_definitivo, 'parents': [DRIVE_FOLDER_ID]}
                media = MediaFileUpload(archivo_temp, mimetype=mime_type, resumable=True)
                drive_svc.files().create(body=meta_drive, media_body=media).execute()

                # Escribir en Google Sheet (A hasta I)
                print("   -> Registrando en la hoja de cálculo...")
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
                        f"BOT ({fecha_hoy})"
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
                print(f"   -> Error con la ficha: {err}")
            finally:
                if 'archivo_temp' in locals() and os.path.exists(archivo_temp):
                    os.remove(archivo_temp)

        browser.close()

    actualizar_tarea(fila_idx, pagina + 1, "EN PROCESO")
    print("\n[FIN] Ciclo completado.")

if __name__ == "__main__":
    ejecutar_descargas_y_analisis()
