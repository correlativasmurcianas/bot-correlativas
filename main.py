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

# --- TESAURO DE EQUIVALENCIAS Y VOCABULARIO HISTÓRICO MURCIANO ---
TESAURO_MURCIANO = {
    # Figuras y oficios cofrades
    "cabo de andas": ["cabo de varas", "mayordomo de paso", "estantes"],
    "capataz": ["cabo de varas", "mayordomo de paso"],
    "costalero": ["estante", "nazareno estante", "estantes"],
    "costaleros": ["estantes", "nazarenos estantes"],
    "portador": ["estante", "nazareno estante"],
    "portadores": ["estantes"],
    
    # Cofradías y hermandades
    "coloraos": ["archicofradía de la sangre", "los coloraos", "la sangre"],
    "los colorados": ["archicofradía de la sangre", "los coloraos"],
    "salzillos": ["cofradía de jesús", "los salzillos", "nuestro padre jesús"],
    "los morados": ["cofradía de jesús", "nuestro padre jesús nazareno"],
    "la burrica": ["entrada de jesús en jerusalén", "procesión de las palmas"],
    "borriquita": ["entrada de jesús en jerusalén", "procesión de las palmas"],
    "sepulcro": ["santo sepulcro", "santo entierro"],
    "servitas": ["virgen de las angustias", "cofradía de servitas"],
    "resucitado": ["cofradía del resucitado", "procesión del resucitado"],
    "el perdon": ["cofradía del perdón", "san antolín"],
    "la caridad": ["cofradía de la caridad", "santa catalina"],
    "la esperanza": ["cofradía de la esperanza", "san pedro"],
    "la misericordia": ["cofradía de la misericordia", "san esteban"],
    
    # Tradiciones, elementos y festejos murcianos
    "caramelos": ["reparto de caramelos", "nazarenos caramelos"],
    "monas": ["mona de pascua"],
    "bando de la huerta": ["bando huerta", "fiestas de primavera"],
    "riada": ["riada de santa teresa", "inundación del segura", "crecida del segura"],
    "inundacion": ["riada de santa teresa", "crecida segura"],
    "serenos": ["cuerpo de serenos", "sereno"],
    "tranvia": ["tranvía de murcia", "tranvías"]
}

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
print("     CORRELATIVAS MURCIANAS - VOCABULARIO MURCIANO")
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
      "resumen": "Resumen conciso del contenido",
      "anecdota": "Curiosidad histórica o detalle costumbrista",
      "valoracion": 8
    }
  ]
}
"""

def expandir_termino_con_vocabulario_murciano(termino):
    """
    Traduce términos modernos o genéricos a su equivalente real en la historia de Murcia.
    Ej: 'Cabo de andas' -> ['Cabo de andas', 'cabo de varas', 'mayordomo de paso', 'estantes']
    """
    t_limpio = termino.strip().lower()
    variantes = [termino.strip()]
    
    # 1. Comprobar coincidencias exactas o parciales en el tesauro murciano
    for clave, sinonimos in TESAURO_MURCIANO.items():
        if clave in t_limpio or t_limpio in clave:
            for s in sinonimos:
                if s not in [v.lower() for v in variantes]:
                    variantes.append(s.title())
                    
    # 2. Si no tiene sinónimos específicos, crear combinaciones de palabras sueltas sin conectores
    palabras = [p for p in termino.split() if p.lower() not in STOP_WORDS]
    if len(palabras) > 1:
        frase_limpia = " ".join(palabras)
        if frase_limpia.lower() not in [v.lower() for v in variantes]:
            variantes.append(frase_limpia)

    return list(dict.fromkeys(variantes))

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

def leer_cola_carrusel():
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
    return cola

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

def buscar_paginas_con_sinonimos_murcianos(termino, pagina):
    offset = (pagina - 1) * 10
    headers = {"User-Agent": "Mozilla/5.0"}
    
    # Genera el término original + sus traducciones murcianas
    variantes = expandir_termino_con_vocabulario_murciano(termino)
    print(f"-> Variantes y equivalencias murcianas a probar: {variantes}")
    
    bases = [
        "https://www.archivodemurcia.es/p_pandora4",
        "http://hemeroteca.regmurcia.com"
    ]
    
    # Prueba cada equivalente hasta encontrar periódicos reales
    for q in variantes:
        for base in bases:
            url = f"{base}/results.vm?w={requests.utils.quote(q)}&f=text&g=pages&view=hemeroteca&l=10&s={offset}&lang=es"
            try:
                r = requests.get(url, headers=headers, timeout=(3, 6))
                matches = re.findall(r'id=([0-9]{6,12})[^"\'<>]*page=([0-9]+)', r.text)
                
                vistos = set()
                resultados = []
                for did, p in matches:
                    clave = f"{did}_{p}"
                    if clave not in vistos:
                        vistos.add(clave)
                        resultados.append({"id": did, "pagina": p, "base": base, "termino_exitoso": q})
                
                if resultados:
                    print(f"   [ÉXITO] '{q}' ha localizado {len(resultados)} páginas reales en {base}.")
                    return resultados
            except Exception:
                continue
                
    return []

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
    
    cola = leer_cola_carrusel()
    if not cola:
        print("[INFO] No hay términos activos en Control_Bot.")
        return

    print("==================================================")
    print(f"CARRUSEL ACTIVO: {len(cola)} términos en lista")
    print("==================================================")

    guardados = 0
    consultas = 0

    for tarea in cola:
        if guardados >= MAX_DESCARGAS_TURNO or (time.time() - inicio) > 90:
            break

        termino = tarea["termino"]
        pagina = tarea["pagina"]
        fila = tarea["fila"]

        print(f"\n[PROBANDO TURNO] '{termino}' | Página: {pagina}")
        documentos = buscar_paginas_con_sinonimos_murcianos(termino, pagina)
        
        # Si ni con equivalencias murcianas hay resultados, pasa al siguiente término
        if not documentos:
            print(f"-> Sin resultados históricos para '{termino}' ni sus equivalencias. Pasando al siguiente...")
            actualizar_termino(fila, pagina + 1)
            continue

        termino_usado = documentos[0].get("termino_exitoso", termino)
        print(f"-> [DOCUMENTOS CONFIRMADOS] Procesando resultados de: '{termino_usado}'")

        for doc in documentos:
            if guardados >= MAX_DESCARGAS_TURNO or consultas >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > 90:
                break

            doc_id = doc["id"]
            p = doc["pagina"]
            base = doc["base"]

            print(f"\nDescargando página {p} del ejemplar {doc_id}...")
            contenido, ext, mime = descargar_facsimil(base, doc_id, p)
            if not contenido:
                continue

            consultas += 1
            datos_ia, cuota = analizar_con_ia(contenido, mime)
            if cuota:
                print("[AVISO] Cuota diaria de IA alcanzada.")
                actualizar_termino(fila, pagina)
                return
            if not datos_ia:
                continue

            fecha_doc = datos_ia.get("fecha_publicacion", "01/01/1900")
            periodico = datos_ia.get("periodico", "Archivo Municipal de Murcia")
            nombre_def = calcular_nombre(fecha_doc, ext, existentes)

            print(f"   -> Subiendo a Drive personal: {nombre_def}...")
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
            print(f"   -> [GUARDADO {guardados}/{MAX_DESCARGAS_TURNO}] Registrado en Sheet y Drive: {nombre_def}")

        actualizar_termino(fila, pagina + 1)

    duracion = int(time.time() - inicio)
    print(f"\n==================================================")
    print(f"[FIN] Turno completado en {duracion} segundos.")
    print(f"Archivos reales guardados hoy: {guardados}")
    print("==================================================")

if __name__ == "__main__":
    main()
