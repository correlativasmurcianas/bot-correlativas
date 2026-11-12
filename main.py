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

# --- 1. CONFIGURACIÓN ---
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
MAX_DESCARGAS_TURNO = 5       # Descargas por día para no saturar
MAX_CONSULTAS_IA_TURNO = 8    # Límite estricto de llamadas a la IA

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

PROMPT_ANALISTA_MURCIANO = """
Actúa como archivero y veterano nazareno de Murcia. Analiza este periódico para 'Correlativas Murcianas'.
1. Comprueba si habla de: cofradías, procesiones, Semana Santa, festejos tradicionales o historia de Murcia.
2. Si son solo anuncios, política general o no tiene relación con Murcia ni la temática, pon "relevante": false.
3. Si SÍ es relevante ("relevante": true), extrae: cabecera del diario, fecha DD/MM/AAAA, desglose por cofradía (o "General"), resumen, anécdota y valoración (1-10).

Devuelve ESTRICTAMENTE este JSON:
{
  "relevante": true,
  "periodico": "Cabecera",
  "fecha_publicacion": "DD/MM/AAAA",
  "analisis": [
    {
      "cofradia": "Nombre de Cofradía o 'General'",
      "resumen": "Resumen conciso",
      "anecdota": "Curiosidad o dato llamativo",
      "valoracion": 8
    }
  ]
}
"""

def generar_variantes(termino):
    t = termino.strip()
    palabras = [p for p in t.split() if p.lower() not in STOP_WORDS]
    if len(palabras) > 1:
        return [f'"{" ".join(palabras)}"', f"{palabras[0]} AND {palabras[1]}"]
    return [f'"{t}"']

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
                    print(f"   [AVISO] Pasando a clave de respaldo {indice_clave + 1}...")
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
    r = requests.post(DRIVE_UPLOAD_URL, json=payload, timeout=30)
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
    """Lee y devuelve ÚNICAMENTE el término que toca hoy por turno rotativo."""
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
    
    # El más antiguo (o vacío) va primero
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

def buscar_paginas(termino, pagina):
    offset = (pagina - 1) * 10
    variantes = generar_variantes(termino)
    headers = {"User-Agent": "Mozilla/5.0"}
    
    for q in variantes:
        url = f"http://hemeroteca.regmurcia.com/results.vm?q={requests.utils.quote(q)}&lang=es&s={offset}"
        try:
            r = requests.get(url, headers=headers, timeout=(3, 6))
            # Extraer páginas reales
            matches = re.findall(r'id=([0-9]{6,12})[^"\'<>]*page=([0-9]+)', r.text)
            if matches:
                # Filtrar miniaturas de portada (preferir páginas interiores)
                pags_por_id = {}
                for did, p in matches:
                    if did not in pags_por_id:
                        pags_por_id[did] = []
                    pags_por_id[did].append(p)
                
                res = []
                for did, pags in pags_por_id.items():
                    interiores = [p for p in pags if p != "1"]
                    p_final = interiores[0] if interiores else pags[0]
                    res.append({"id": did, "pagina": p_final})
                return res
        except Exception:
            continue
    return []

def descargar_imagen(doc_id, num_pag):
    bases = ["https://archivo.murcia.es/fondos", "http://hemeroteca.regmurcia.com"]
    headers = {"User-Agent": "Mozilla/5.0", "Accept": "image/*"}
    for b in bases:
        url = f"{b}/medium.raw?id={doc_id}&page={num_pag}"
        try:
            r = requests.get(url, headers=headers, timeout=(3, 8))
            if r.status_code == 200 and len(r.content) > 3000:
                if r.content.startswith(b"\xff\xd8\xff"):
                    return r.content, "jpg", "image/jpeg"
                elif r.content.startswith(b"%PDF"):
                    return r.content, "pdf", "application/pdf"
        except Exception:
            continue
    return None, None, None

def main():
    inicio_tiempo = time.time()
    existentes = leer_archivos_existentes()
    
    # 1. Obtener ÚNICAMENTE el término que toca hoy
    tarea = leer_siguiente_termino()
    if not tarea:
        print("No hay términos activos en Control_Bot.")
        return

    termino = tarea["termino"]
    pagina = tarea["pagina"]
    fila = tarea["fila"]

    print(f"\n[TURNO ÚNICO DE HOY] '{termino}' | Página: {pagina}")
    documentos = buscar_paginas(termino, pagina)
    print(f"-> Localizados {len(documentos)} ejemplares.")

    guardados = 0
    consultas = 0

    for doc in documentos:
        # Freno de tiempo total (máximo 60 segundos de reloj)
        if (time.time() - inicio_tiempo) > 60 or guardados >= MAX_DESCARGAS_TURNO or consultas >= MAX_CONSULTAS_IA_TURNO:
            break

        doc_id = doc["id"]
        p = doc["pagina"]
        print(f"\nDescargando ejemplar {doc_id} (Pág. {p})...")
        contenido, ext, mime = descargar_imagen(doc_id, p)
        if not contenido:
            continue

        consultas += 1
        datos_ia, cuota = analizar_con_ia(contenido, mime)
        if cuota:
            break
        if not datos_ia or not datos_ia.get("relevante", True):
            print(f"-> [DESCARTE] La página {p} no es relevante para '{termino}'.")
            continue

        fecha_doc = datos_ia.get("fecha_publicacion", "01/01/1900")
        periodico = datos_ia.get("periodico", "Prensa de Murcia")
        nombre_def = calcular_nombre(fecha_doc, ext, existentes)

        print(f"-> [SUBIENDO] Guardando {nombre_def}...")
        subir_a_drive(contenido, nombre_def, mime)

        # Guardar en Sheet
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
        print(f"-> [ÉXITO {guardados}/{MAX_DESCARGAS_TURNO}] Registrado en Sheet y Drive: {nombre_def}")

    # Pasa el turno al siguiente término y anota la fecha de hoy
    actualizar_termino(fila, pagina + 1)
    segundos_totales = int(time.time() - inicio_tiempo)
    print(f"\n[FIN] Tarea de hoy completada en {segundos_totales} segundos. Mañana le toca al siguiente término.")

if __name__ == "__main__":
    main()
