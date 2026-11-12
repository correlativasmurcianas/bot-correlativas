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
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()

SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID

PESTANA_DATOS = "Hemeroteca"
PESTANA_CONTROL = "Control_Bot"
MAX_DESCARGAS_DIA = 10
MAX_CONSULTAS_IA_DIA = 15

MODELOS_GEMINI = [
    "gemini-3.8-flash",
    "gemini-3.5-flash",
    "gemini-3.6-flash"
]

# --- 2. AUTENTICACIÓN GOOGLE ---
SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON,
    scopes=['https://www.googleapis.com/auth/spreadsheets']
)

sheets_svc = build('sheets', 'v4', credentials=creds)
ai_client = genai.Client(api_key=GEMINI_KEY)

print("==================================================")
print("     CORRELATIVAS MURCIANAS BOT - MOTOR EXACTO    ")
print("==================================================")
print(f"-> Conectado como: {creds.service_account_email}")
print(f"-> Google Sheet: {SHEET_ID}")
print(f"-> Carpeta Drive: {DRIVE_FOLDER_ID}")
print("==================================================")

PROMPT_ANALISTA_MURCIANO = """
Actúa como un consumado archivero, experto analista de prensa histórica murciana y veterano nazareno de la ciudad de Murcia.
Analiza con rigor esta página de periódico histórico para 'Correlativas Murcianas'.

CRITERIO DE FILTRADO OBLIGATORIO:
1. Comprueba si esta página contiene INFORMACIÓN REAL sobre:
   - Cofradías, procesiones, cultos, traslados o Semana Santa de Murcia.
   - O bien festejos tradicionales y sucesos históricos de Murcia (Bando de la Huerta, primavera, etc.).
2. Si la página es únicamente de anuncios comerciales, política general o noticias sin relación con Murcia ni la temática, pon estrictamente "relevante": false.

Si la página SÍ es relevante ("relevante": true):
- Identifica el diario (ej. 'El Liberal', 'La Paz', 'Diario de Murcia', 'La Verdad', 'Línea', 'El Eco de Cartagena').
- Determina la fecha en formato DD/MM/AAAA. Si solo ves el año, usa 01/01/AAAA.
- Si se nombran varias cofradías, genera un bloque independiente para cada una. Si habla de Murcia en general, pon "General".
- Valoración (1 al 10): 9-10 (hitos excepcionales o tallas maestras), 7-8 (anécdotas locales sabrosas), 5-6 (reseña ordinaria), 1-4 (notas breves).

Devuelve ESTRICTAMENTE este JSON:
{
  "relevante": true,
  "periodico": "Nombre de la Cabecera",
  "fecha_publicacion": "DD/MM/AAAA",
  "analisis": [
    {
      "cofradia": "Nombre de la Cofradía (o 'General')",
      "resumen": "Resumen conciso y riguroso de la noticia o crónica",
      "anecdota": "Curiosidad histórica o detalle nazareno llamativo",
      "valoracion": 8
    }
  ]
}
"""

def analizar_con_cascada(contenido_bytes, mime_type):
    part_documento = types.Part.from_bytes(data=contenido_bytes, mime_type=mime_type)

    for modelo in MODELOS_GEMINI:
        try:
            print(f"   -> Analizando con IA ({modelo})...")
            resp = ai_client.models.generate_content(
                model=modelo,
                contents=[part_documento, PROMPT_ANALISTA_MURCIANO],
                config=types.GenerateContentConfig(response_mime_type="application/json")
            )
            return json.loads(resp.text), False
        except Exception as e:
            err_str = str(e)
            if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                print(f"   [CUOTA AGOTADA] El modelo {modelo} ha llegado al límite diario de Google.")
                return None, True
            print(f"   Aviso con {modelo}: {e}. Probando siguiente modelo...")
            time.sleep(2)
            
    return None, False

def subir_a_drive_personal(contenido_bytes, nombre_archivo, mime_type):
    if not DRIVE_UPLOAD_URL:
        raise Exception("Falta configurar el secreto DRIVE_UPLOAD_URL en GitHub.")
        
    b64_data = base64.b64encode(contenido_bytes).decode("utf-8")
    payload = {
        "folderId": DRIVE_FOLDER_ID,
        "fileName": nombre_archivo,
        "mimeType": mime_type,
        "fileBase64": b64_data
    }
    
    res = requests.post(DRIVE_UPLOAD_URL, json=payload, timeout=60)
    if res.status_code == 200:
        return res.json()
    else:
        raise Exception(f"Error en Apps Script: {res.status_code} - {res.text}")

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
        d = str(int(partes[0])) if int(partes[0]) > 0 else "1"
        m = str(int(partes[1])) if int(partes[1]) > 0 else "1"
        y = partes[2] if int(partes[2]) > 1000 else "1900"
        base = f"{d}-{m}-{y}.{extension}"
    except Exception:
        base = f"doc_{int(time.time())}.{extension}"

    if base not in existentes:
        return base
    orden = 1
    while f"{orden}-{base}" in existentes:
        orden += 1
    return f"{orden}-{base}"

def preparar_termino_busqueda(termino):
    """
    Formatea la consulta para la Hemeroteca de Murcia usando operadores lógicos.
    Evita buscar 'Semana Santa Murcia' como frase pegada imposible.
    """
    t = termino.strip()
    if "semana santa" in t.lower():
        # Busca la frase exacta "Semana Santa" y además exige que hable de Murcia
        resto = re.sub(r'semana\s+santa', '', t, flags=re.I).strip()
        if resto:
            return f'"Semana Santa" AND {resto}'
        return '"Semana Santa"'
    
    # Para otros términos (ej. Cofradía Jesús), une las palabras con AND
    palabras = t.split()
    if len(palabras) > 1:
        return " AND ".join(palabras)
    return f'"{t}"'

def buscar_paginas_exactas_en_hemeroteca(termino, pagina):
    offset = (pagina - 1) * MAX_DESCARGAS_DIA
    termino_query = preparar_termino_busqueda(termino)
    url_busqueda = f"http://hemeroteca.regmurcia.com/results.vm?q={requests.utils.quote(termino_query)}&lang=es&s={offset}"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0 Safari/537.36"}
    
    print(f"\n-> Consultando catálogo (Página {pagina}): {url_busqueda}")
    try:
        r = requests.get(url_busqueda, headers=headers, timeout=25)
        html = r.text
    except Exception:
        html = ""

    coincidencias = re.findall(r'id=([0-9]{6,12})[^"\'<>]*page=([0-9]+)', html)
    
    resultados = []
    ejemplares_procesados = set()

    for doc_id, num_pag in coincidencias:
        if doc_id not in ejemplares_procesados:
            ejemplares_procesados.add(doc_id)
            resultados.append({
                "id": doc_id,
                "pagina": num_pag,
                "origen": "regional"
            })

    if not resultados:
        url_municipal = f"https://www.archivodemurcia.es/p_pandora4/results.vm?q={requests.utils.quote(termino_query)}&lang=es&s={offset}"
        try:
            r_mun = requests.get(url_municipal, headers=headers, timeout=25)
            coincidencias_mun = re.findall(r'id=([0-9]{6,12})[^"\'<>]*page=([0-9]+)', r_mun.text)
            for doc_id, num_pag in coincidencias_mun:
                if doc_id not in ejemplares_procesados:
                    ejemplares_procesados.add(doc_id)
                    resultados.append({
                        "id": doc_id,
                        "pagina": num_pag,
                        "origen": "municipal"
                    })
        except Exception:
            pass
            
    return resultados

def descargar_pagina_exacta(doc_id, num_pag, origen="regional"):
    bases = [
        "https://archivo.murcia.es/fondos",
        "http://hemeroteca.regmurcia.com",
        "https://www.archivodemurcia.es/p_pandora4"
    ]
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/122.0.0.0 Safari/537.36",
        "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8"
    }

    candidatos = [
        f"{bases[0]}/medium.raw?id={doc_id}&page={num_pag}",
        f"{bases[1]}/medium.raw?id={doc_id}&page={num_pag}",
        f"{bases[2]}/medium.raw?id={doc_id}&page={num_pag}"
    ]

    for url_descarga in candidatos:
        try:
            r = requests.get(url_descarga, headers=headers, timeout=20)
            if r.status_code == 200 and len(r.content) > 2000:
                if r.content.startswith(b"\xff\xd8\xff"):
                    return r.content, "jpg", "image/jpeg", url_descarga
                elif r.content.startswith(b"%PDF"):
                    return r.content, "pdf", "application/pdf", url_descarga
        except Exception:
            continue

    return None, None, None, None

def ejecutar_descargas_y_analisis():
    archivos_existentes = leer_archivos_existentes()
    descargados_hoy = 0
    consultas_ia_realizadas = 0

    while descargados_hoy < MAX_DESCARGAS_DIA and consultas_ia_realizadas < MAX_CONSULTAS_IA_DIA:
        fila_idx, termino, pagina = leer_tarea_actual()
        if not termino:
            print("\n[INFO] No hay tareas pendientes en Control_Bot.")
            break

        print(f"\n[BUSCANDO] '{termino}' | Página: {pagina} (Guardados: {descargados_hoy}/{MAX_DESCARGAS_DIA} | Consultas IA: {consultas_ia_realizadas}/{MAX_CONSULTAS_IA_DIA})")
        documentos = buscar_paginas_exactas_en_hemeroteca(termino, pagina)

        if not documentos:
            print(f"-> No se encontraron coincidencias para '{termino}' en la página {pagina}.")
            if pagina > 1:
                print("Fin de resultados para esta búsqueda. Pasando a la siguiente...")
                actualizar_tarea(fila_idx, pagina, "COMPLETADA")
            else:
                print("Aviso: No se obtuvieron resultados en la página inicial. Revisa el término.")
                actualizar_tarea(fila_idx, pagina + 1, "EN PROCESO")
            continue

        print(f"-> Ejemplares con página interior localizados: {len(documentos)}")

        for doc in documentos:
            if descargados_hoy >= MAX_DESCARGAS_DIA or consultas_ia_realizadas >= MAX_CONSULTAS_IA_DIA:
                break

            doc_id = doc["id"]
            num_pag = doc["pagina"]
            origen = doc["origen"]

            print(f"\n-> Obteniendo Ejemplar {doc_id} (Pág. {num_pag})...")
            contenido, extension, mime_type, url_exitosa = descargar_pagina_exacta(doc_id, num_pag, origen)
            
            if not contenido:
                continue

            try:
                consultas_ia_realizadas += 1
                datos_ia, cuota_agotada = analizar_con_cascada(contenido, mime_type)

                if cuota_agotada:
                    print("\n[PAUSA] Cuota diaria de la IA de Google alcanzada.")
                    print("El bot continuará automáticamente en la siguiente ejecución programada.")
                    actualizar_tarea(fila_idx, pagina, "EN PROCESO")
                    return

                if not datos_ia:
                    continue

                if not datos_ia.get("relevante", True):
                    print(f"   -> [DESCARTADO POR IA] La página {num_pag} no trata sobre la temática. Saltando...")
                    continue

                fecha_doc = datos_ia.get("fecha_publicacion", "01/01/1900")
                periodico = datos_ia.get("periodico", "Prensa de Murcia")

                nombre_definitivo = calcular_nombre_archivo(fecha_doc, extension, archivos_existentes)

                # Subida a Drive
                print(f"   -> [CONTENIDO VERIFICADO] Subiendo a Drive: {nombre_definitivo}...")
                resultado_drive = subir_a_drive_personal(contenido, nombre_definitivo, mime_type)
                print(f"   -> ¡Guardado en Drive! (ID: {resultado_drive.get('id')})")

                # Registro en Sheets
                print("   -> Registrando en pestaña Hemeroteca...")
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
                print(f"   -> [EXITO {descargados_hoy}/{MAX_DESCARGAS_DIA}] ¡Guardado en Sheet y Drive!: {nombre_definitivo}")

            except Exception as err:
                print(f"   -> Error procesando documento {doc_id} pág {num_pag}: {err}")

        actualizar_tarea(fila_idx, pagina + 1, "EN PROCESO")

    print(f"\n[FIN] Ciclo terminado ({descargados_hoy} archivos guardados | {consultas_ia_realizadas} páginas evaluadas).")

if __name__ == "__main__":
    ejecutar_descargas_y_analisis()