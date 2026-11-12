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

# Soporte para lista de claves de Gemini separadas por coma
GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
indice_clave_actual = 0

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

STOP_WORDS = {"de", "del", "la", "el", "los", "las", "en", "y", "a", "por", "para", "con", "un", "una"}

# --- 2. AUTENTICACIÓN GOOGLE ---
SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON,
    scopes=['https://www.googleapis.com/auth/spreadsheets']
)

sheets_svc = build('sheets', 'v4', credentials=creds)

def obtener_cliente_ai():
    global indice_clave_actual
    key = GEMINI_KEYS[indice_clave_actual] if GEMINI_KEYS else ""
    return genai.Client(api_key=key)

ai_client = obtener_cliente_ai()

print("==================================================")
print("     CORRELATIVAS MURCIANAS BOT - MOTOR PÁGINA REAL")
print("==================================================")
print(f"-> Conectado como: {creds.service_account_email}")
print(f"-> Google Sheet: {SHEET_ID}")
print(f"-> Carpeta Drive: {DRIVE_FOLDER_ID}")
print(f"-> Claves IA configuradas: {len(GEMINI_KEYS)}")
print("==================================================")

PROMPT_ANALISTA_MURCIANO = """
Actúa como un consumado archivero, experto analista de prensa histórica murciana y veterano nazareno de la ciudad de Murcia.
Analiza con rigor esta página de periódico histórico para 'Correlativas Murcianas'.

CRITERIO DE FILTRADO OBLIGATORIO:
1. Comprueba si esta página contiene INFORMACIÓN REAL sobre la temática buscada:
   - Cofradías, procesiones, cultos, traslados, devoción, imaginería (Salzillo, etc.) o Semana Santa de Murcia.
   - O bien festejos tradicionales y sucesos históricos murcianos (Bando de la Huerta, riadas, personajes ilustres, etc.).
2. Si la página es únicamente de anuncios comerciales, política general o noticias sin relación con Murcia ni la temática, pon estrictamente "relevante": false.

Si la página SÍ es relevante ("relevante": true):
- Identifica el diario (ej. 'El Liberal', 'La Paz', 'Diario de Murcia', 'La Verdad', 'Línea', 'El Eco de Cartagena').
- Determina la fecha en formato DD/MM/AAAA. Si solo ves el año, usa 01/01/AAAA.
- Si se nombran varias cofradías, genera un bloque independiente para cada una. Si habla de Murcia en general sin cofradía, pon "General".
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

def generar_variantes_busqueda(termino):
    t = termino.strip()
    palabras = [p for p in t.split() if p.lower() not in STOP_WORDS]
    
    expresiones_fijas = [
        "semana santa", "santa teresa", "santo sepulcro", "padre jesus",
        "bando de la huerta", "bando huerta", "calle traperia", "fiestas de primavera",
        "rio segura", "puente viejo", "cofradia de jesus", "virgen de la fuensanta",
        "teatro romea", "francisco salzillo"
    ]
    
    frase_fija = None
    for exp in expresiones_fijas:
        if exp in t.lower():
            frase_fija = exp
            break
            
    variantes = []
    if frase_fija:
        resto = re.sub(re.escape(frase_fija), "", t, flags=re.I).strip()
        palabras_resto = [p for p in resto.split() if p.lower() not in STOP_WORDS and p.lower() != "murcia"]
        if palabras_resto:
            variantes.append(f'"{frase_fija.title()}" AND {" AND ".join(palabras_resto)}')
        variantes.append(f'"{frase_fija.title()}"')
    else:
        if len(palabras) > 1:
            variantes.append(" AND ".join(palabras))
            variantes.append(f"{palabras[0]} AND {palabras[1]}")
        elif len(palabras) == 1:
            variantes.append(f'"{palabras[0]}"')
            
    return list(dict.fromkeys(variantes))

def analizar_con_cascada(contenido_bytes, mime_type):
    global ai_client, indice_clave_actual
    part_documento = types.Part.from_bytes(data=contenido_bytes, mime_type=mime_type)

    for modelo in MODELOS_GEMINI:
        # Reintento ante saturación 503
        for intento in range(2):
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
                if "503" in err_str:
                    print(f"   Aviso: {modelo} ocupado (503). Esperando 3 segundos...")
                    time.sleep(3)
                    continue
                if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                    # Intentar cambiar de clave API si hay más configuradas
                    if indice_clave_actual + 1 < len(GEMINI_KEYS):
                        indice_clave_actual += 1
                        print(f"   [CAMBIO DE CLAVE] Pasando a clave de respaldo {indice_clave_actual + 1}...")
                        ai_client = obtener_cliente_ai()
                        time.sleep(1)
                        break
                    print(f"   [CUOTA AGOTADA] Se alcanzó el límite diario en todas las claves.")
                    return None, True
                print(f"   Aviso con {modelo}: {e}. Probando siguiente...")
                time.sleep(1)
                break
            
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

def leer_cola_carrusel():
    res = sheets_svc.spreadsheets().values().get(
        spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!A2:D"
    ).execute()
    filas = res.get('values', [])
    
    cola = []
    for idx, fila in enumerate(filas):
        termino = fila[0].strip() if len(fila) > 0 and fila[0] else ""
        if not termino:
            continue
        pag = int(fila[1]) if len(fila) > 1 and str(fila[1]).isdigit() else 1
        ultima_fecha = fila[2].strip() if len(fila) > 2 else ""
        estado = fila[3].strip().upper() if len(fila) > 3 else "ACTIVO"
        
        if estado != "PAUSADO":
            cola.append({
                "fila_num": idx + 2,
                "termino": termino,
                "pagina": pag,
                "ultima_fecha": ultima_fecha
            })
            
    cola.sort(key=lambda x: x["ultima_fecha"] if x["ultima_fecha"] else "0000-00-00 00:00")
    return cola

def actualizar_progreso_termino(fila_num, nueva_pag):
    fecha_ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    rango = f"'{PESTANA_CONTROL}'!B{fila_num}:C{fila_num}"
    sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID, range=rango,
        valueInputOption="USER_ENTERED",
        body={'values': [[nueva_pag, fecha_ahora]]}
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

def extraer_paginas_reales(html, origen="regional"):
    """
    Extrae la página interior donde REALMENTE aparece el término buscado,
    descartando las miniaturas de portada (Página 1).
    """
    # 1. Enlaces que contienen el parámetro search= (los que llevan el texto coincidente)
    coincidencias_search = re.findall(r'id=([0-9]{6,12})[^"\'<>]*page=([0-9]+)[^"\'<>]*search=', html)
    if coincidencias_search:
        resultados = []
        vistos = set()
        for doc_id, num_pag in coincidencias_search:
            if doc_id not in vistos:
                vistos.add(doc_id)
                resultados.append({"id": doc_id, "pagina": num_pag, "origen": origen})
        return resultados

    # 2. Si no tienen search=, buscar páginas interiores (evitando la pág 1 si hay otra)
    todas = re.findall(r'id=([0-9]{6,12})[^"\'<>]*page=([0-9]+)', html)
    paginas_por_doc = {}
    for doc_id, num_pag in todas:
        if doc_id not in paginas_por_doc:
            paginas_por_doc[doc_id] = []
        paginas_por_doc[doc_id].append(num_pag)

    resultados = []
    for doc_id, pags in paginas_por_doc.items():
        # Preferir página interior antes que la portada
        pags_interiores = [p for p in pags if p != "1"]
        pag_elegida = pags_interiores[0] if pags_interiores else pags[0]
        resultados.append({"id": doc_id, "pagina": pag_elegida, "origen": origen})
        
    return resultados

def buscar_paginas_exactas_en_hemeroteca(termino, pagina):
    offset = (pagina - 1) * MAX_DESCARGAS_DIA
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0 Safari/537.36"}
    
    variantes = generar_variantes_busqueda(termino)
    
    for q in variantes:
        url_busqueda = f"http://hemeroteca.regmurcia.com/results.vm?q={requests.utils.quote(q)}&lang=es&s={offset}"
        try:
            r = requests.get(url_busqueda, headers=headers, timeout=20)
            res = extraer_paginas_reales(r.text, origen="regional")
            if res:
                print(f"   [COINCIDENCIA REGIONAL] Consulta: {q}")
                return res
        except Exception:
            pass

    for q in variantes:
        url_municipal = f"https://www.archivodemurcia.es/p_pandora4/results.vm?q={requests.utils.quote(q)}&lang=es&s={offset}"
        try:
            r_mun = requests.get(url_municipal, headers=headers, timeout=20)
            res_mun = extraer_paginas_reales(r_mun.text, origen="municipal")
            if res_mun:
                print(f"   [COINCIDENCIA MUNICIPAL] Consulta: {q}")
                return res_mun
        except Exception:
            pass
            
    return []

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

    cola = leer_cola_carrusel()
    if not cola:
        print("\n[INFO] No hay términos activos en Control_Bot.")
        return

    print(f"\n-> Términos en la cola del carrusel: {len(cola)}")

    for tarea in cola:
        if descargados_hoy >= MAX_DESCARGAS_DIA or consultas_ia_realizadas >= MAX_CONSULTAS_IA_DIA:
            break

        termino = tarea["termino"]
        pagina = tarea["pagina"]
        fila_num = tarea["fila_num"]

        print(f"\n==================================================")
        print(f"TURNO DE HOY: '{termino}' | Página: {pagina}")
        print(f"Llevamos {descargados_hoy}/{MAX_DESCARGAS_DIA} archivos guardados hoy")
        print(f"==================================================")

        documentos = buscar_paginas_exactas_en_hemeroteca(termino, pagina)
        
        if not documentos:
            print(f"-> Sin resultados en la página {pagina}. Pasando turno al siguiente término...")
            actualizar_progreso_termino(fila_num, pagina + 1)
            continue

        for doc in documentos:
            if descargados_hoy >= MAX_DESCARGAS_DIA or consultas_ia_realizadas >= MAX_CONSULTAS_IA_DIA:
                break

            doc_id = doc["id"]
            num_pag = doc["pagina"]
            origen = doc["origen"]

            print(f"\n-> Obteniendo Ejemplar {doc_id} (Pág. interior: {num_pag})...")
            contenido, extension, mime_type, url_exitosa = descargar_pagina_exacta(doc_id, num_pag, origen)
            
            if not contenido:
                continue

            try:
                consultas_ia_realizadas += 1
                datos_ia, cuota_agotada = analizar_con_cascada(contenido, mime_type)

                if cuota_agotada:
                    print("\n[PAUSA DE SEGURIDAD] Límite de cuota diaria de IA alcanzado.")
                    actualizar_progreso_termino(fila_num, pagina)
                    return

                if not datos_ia:
                    continue

                if not datos_ia.get("relevante", True):
                    print(f"   -> [DESCARTADO POR IA] La página {num_pag} no es relevante para '{termino}'. Saltando...")
                    continue

                fecha_doc = datos_ia.get("fecha_publicacion", "01/01/1900")
                periodico = datos_ia.get("periodico", "Prensa de Murcia")

                nombre_definitivo = calcular_nombre_archivo(fecha_doc, extension, archivos_existentes)

                # Subida a Drive
                print(f"   -> [VERIFICADO] Subiendo a Drive personal: {nombre_definitivo}...")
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

        actualizar_progreso_termino(fila_num, pagina + 1)

    print(f"\n[FIN DE LA JORNADA] Total: {descargados_hoy} archivos guardados | {consultas_ia_realizadas} páginas evaluadas.")

if __name__ == "__main__":
    ejecutar_descargas_y_analisis()
