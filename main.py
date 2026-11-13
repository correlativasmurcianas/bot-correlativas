import os
import re
import json
import time
import base64
import requests
from urllib.parse import urlparse, parse_qs, urljoin, quote
from datetime import datetime
from curl_cffi import requests as cffi_requests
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
carm_bloqueado = False

SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID

PESTANA_DATOS = "Hemeroteca"
PESTANA_CONTROL = "Control_Bot"
MAX_DESCARGAS_TURNO = 5
MAX_CONSULTAS_IA_TURNO = 8

MODELOS_GEMINI = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]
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
    "tranvia": ["tranvía de murcia", "tranvías"],
}

# Filtro gratuito de contexto nazareno / Semana Santa antes de gastar cuota de Gemini
CONTEXTO_NAZARENO = {
    "semana santa", "nazareno", "nazarenos", "cofradia", "cofradía",
    "hermandad", "procesion", "procesión", "procesiones", "paso", "pasos",
    "estante", "estantes", "cabo de varas", "mayordomo", "trono",
    "salzillo", "bussi", "roque lopez", "roque lópez", "gonzalez moreno",
    "cristo", "virgen", "dolorosa", "soledad", "viernes santo",
    "jueves santo", "miercoles santo", "miércoles santo", "martes santo",
    "lunes santo", "domingo de ramos", "resucitado", "santo entierro",
    "sepulcro", "penitente", "túnica", "tunica", "capirote", "capuz",
    "auroros", "coloraos", "sangre", "perdon", "perdón", "caridad",
    "esperanza", "misericordia", "servitas", "despojado", "caramelos",
}

# --- 2. AUTENTICACIÓN GOOGLE ---
SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
sheets_svc = build("sheets", "v4", credentials=creds)


def get_ai_client():
    global indice_clave
    k = GEMINI_KEYS[indice_clave] if GEMINI_KEYS else ""
    return genai.Client(api_key=k)


ai_client = get_ai_client()

print("==================================================")
print("     CORRELATIVAS MURCIANAS - MOTOR MULTIFUENTE")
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


def tiene_contexto_nazareno(texto: str) -> bool:
    if not texto:
        return False
    t = texto.lower()
    return any(p in t for p in CONTEXTO_NAZARENO)


def expandir_termino_con_vocabulario_murciano(termino):
    t_limpio = termino.strip().lower()
    variantes = [termino.strip()]

    for clave, sinonimos in TESAURO_MURCIANO.items():
        if clave in t_limpio or t_limpio in clave:
            for s in sinonimos:
                if s not in [v.lower() for v in variantes]:
                    variantes.append(s.title())

    palabras = [p for p in termino.split() if p.lower() not in STOP_WORDS]
    if len(palabras) > 1:
        frase_limpia = " ".join(palabras)
        if frase_limpia.lower() not in [v.lower() for v in variantes]:
            variantes.append(frase_limpia)

    return list(dict.fromkeys(variantes))


def analizar_con_ia(contenido_bytes, mime_type):
    global ai_client, indice_clave
    part = types.Part.from_bytes(data=contenido_bytes, mime_type=mime_type)

    claves_totales = max(1, len(GEMINI_KEYS))
    for _ in range(claves_totales):
        cambio_clave = False
        for mod in MODELOS_GEMINI:
            try:
                print(f"   -> Analizando con IA ({mod}, clave {indice_clave + 1})...")
                resp = ai_client.models.generate_content(
                    model=mod,
                    contents=[part, PROMPT_ANALISTA_MURCIANO],
                    config=types.GenerateContentConfig(response_mime_type="application/json"),
                )
                datos = json.loads(resp.text)
                if isinstance(datos, list) and datos:
                    datos = datos[0]
                return datos, False
            except Exception as e:
                err = str(e)
                print(f"   [IA ERROR {mod}] {err[:160]}")
                if "503" in err:
                    time.sleep(2)
                    continue
                if "429" in err or "RESOURCE_EXHAUSTED" in err:
                    if indice_clave + 1 < len(GEMINI_KEYS):
                        indice_clave += 1
                        print(f"   [AVISO] Cambiando a clave de respaldo {indice_clave + 1}...")
                        ai_client = get_ai_client()
                        cambio_clave = True
                        break
                    print("   [CUOTA] Límite diario alcanzado en Google AI.")
                    return None, True
        if not cambio_clave:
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
        "fileBase64": b64,
    }
    try:
        r = requests.post(DRIVE_UPLOAD_URL, json=payload, timeout=30)
        if r.status_code == 200:
            try:
                return r.json()
            except Exception:
                print(f"   [AVISO DRIVE] Respuesta no JSON: {r.text[:150]}")
        else:
            print(f"   [AVISO DRIVE] HTTP {r.status_code}: {r.text[:150]}")
    except Exception as e:
        print(f"   [ERROR DRIVE] {type(e).__name__}: {e}")
    return {}


def leer_archivos_existentes():
    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A2:A"
        ).execute()
        return set(f[0].strip() for f in res.get("values", []) if f)
    except Exception:
        return set()


def leer_cola_carrusel():
    res = sheets_svc.spreadsheets().values().get(
        spreadsheetId=SHEET_ID, range=f"'{PESTANA_CONTROL}'!A2:D"
    ).execute()
    filas = res.get("values", [])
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
        spreadsheetId=SHEET_ID,
        range=f"'{PESTANA_CONTROL}'!B{fila}:C{fila}",
        valueInputOption="USER_ENTERED",
        body={"values": [[pag, ahora]]},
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


def _crear_sesion_cffi():
    s = cffi_requests.Session(impersonate="chrome")
    s.headers.update({
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "es-ES,es;q=0.9",
    })
    return s


def buscar_paginas_con_sinonimos_murcianos(termino, pagina):
    global carm_bloqueado
    offset = (pagina - 1) * 10
    variantes = expandir_termino_con_vocabulario_murciano(termino)
    print(f"-> Variantes y equivalencias murcianas a probar: {variantes}")

    s = _crear_sesion_cffi()
    hubo_error_red = False

    # 1) ARCHIVO MUNICIPAL DE MURCIA (https://archivo.murcia.es/fondos)
    base_am = "https://archivo.murcia.es/fondos"
    try:
        s.get(f"{base_am}/index.vm?view=hemeroteca&lang=es", timeout=12)
        for q in variantes:
            url = (
                f"{base_am}/results.vm?o=&w={quote(q)}&f=text&l=10"
                f"&t=%2Bcreation&g=pages&s={offset}&c=1&lang=es&view=hemeroteca"
            )
            r = s.get(url, timeout=15)
            print(f"   [Archivo Murcia] '{q}' -> HTTP {r.status_code} ({len(r.text)} bytes)")
            if r.status_code == 200:
                hrefs = re.findall(r'href=["\']([^"\']*viewer\.vm[^"\']*)["\']', r.text, re.I)
                interiores, portadas, vistos = [], [], set()
                for h in hrefs:
                    qs = parse_qs(urlparse(urljoin(base_am + "/", h.replace("&amp;", "&"))).query)
                    did = (qs.get("id") or [None])[0]
                    pag = (qs.get("page") or ["1"])[0]
                    if did and did.isdigit() and f"{did}_{pag}" not in vistos:
                        vistos.add(f"{did}_{pag}")
                        item = {
                            "fuente": "Archivo Municipal de Murcia",
                            "id": did,
                            "pagina": pag,
                            "url_img": f"{base_am}/medium.raw?id={did}&page={pag}",
                            "url_high": f"{base_am}/high.raw?id={did}&page={pag}",
                            "termino_exitoso": q,
                        }
                        (portadas if pag == "1" else interiores).append(item)
                docs = interiores + portadas
                if docs:
                    print(f"   [ÉXITO] '{q}' localizó {len(docs)} páginas en Archivo de Murcia.")
                    return docs, False
    except Exception as e:
        hubo_error_red = True
        print(f"   [Archivo Murcia ERROR] {type(e).__name__}: {e}")

    # 2) HEMEROTECA REGIONAL (http://hemeroteca.regmurcia.com) + FILTRO OCR NAZARENO
    base_reg = "http://hemeroteca.regmurcia.com"
    try:
        s.get(f"{base_reg}/index.vm?lang=es", timeout=12)
        for q in variantes:
            url = f"{base_reg}/results.vm?w={quote(q)}&f=text&g=pages&view=hemeroteca&l=10&s={offset}&lang=es"
            r = s.get(url, timeout=15)
            print(f"   [RegMurcia] '{q}' -> HTTP {r.status_code} ({len(r.text)} bytes)")
            if r.status_code == 200:
                hrefs = re.findall(r'href=["\']([^"\']*(?:page|issue)\.vm[^"\']*)["\']', r.text, re.I)
                resultados, vistos = [], set()
                for h in hrefs:
                    full = urljoin(base_reg + "/", h.replace("&amp;", "&"))
                    parsed = urlparse(full)
                    qs = parse_qs(parsed.query)
                    did = (qs.get("id") or [None])[0]
                    if not did or not did.isdigit() or did in vistos:
                        continue
                    vistos.add(did)

                    if "page.vm" in parsed.path:
                        try:
                            rp = s.get(full, timeout=12)
                            if not tiene_contexto_nazareno(rp.text):
                                continue
                        except Exception:
                            pass
                        resultados.append({
                            "fuente": "Hemeroteca RegMurcia",
                            "id": did,
                            "pagina": "OCR",
                            "url_img": f"{base_reg}/medium.raw?id={did}",
                            "url_high": f"{base_reg}/high.raw?id={did}",
                            "termino_exitoso": q,
                        })
                    else:
                        pag = (qs.get("page") or ["2"])[0]
                        resultados.append({
                            "fuente": "Hemeroteca RegMurcia",
                            "id": did,
                            "pagina": pag,
                            "url_img": f"{base_reg}/medium.raw?id={did}&page={pag}",
                            "url_high": f"{base_reg}/high.raw?id={did}&page={pag}",
                            "termino_exitoso": q,
                        })
                if resultados:
                    print(f"   [ÉXITO] '{q}' localizó {len(resultados)} páginas nazarenas en RegMurcia.")
                    return resultados, False
    except Exception as e:
        hubo_error_red = True
        print(f"   [RegMurcia ERROR] {type(e).__name__}: {e}")

    # 3) HISPANA SRU (Ministerio de Cultura)
    for q in variantes:
        try:
            r = s.get(
                "https://hispana.mcu.es/es/sru/sru.do",
                params={
                    "version": "1.1",
                    "operation": "searchRetrieve",
                    "query": f'Murcia AND "{q}"',
                    "startRecord": offset + 1,
                    "maximumRecords": 10,
                },
                timeout=15,
            )
            print(f"   [Hispana SRU] '{q}' -> HTTP {r.status_code} ({len(r.text)} bytes)")
            if r.status_code == 200:
                urls_raw = re.findall(
                    r'https?://archivo\.murcia\.es/fondos/(?:medium\.raw|viewer\.vm)\?id=([0-9]+)',
                    r.text,
                )
                resultados = []
                for did in dict.fromkeys(urls_raw):
                    resultados.append({
                        "fuente": "Hispana -> Archivo Murcia",
                        "id": did,
                        "pagina": "1",
                        "url_img": f"https://archivo.murcia.es/fondos/medium.raw?id={did}",
                        "url_high": f"https://archivo.murcia.es/fondos/high.raw?id={did}",
                        "termino_exitoso": q,
                    })
                if resultados:
                    print(f"   [ÉXITO] '{q}' localizó {len(resultados)} registros vía Hispana SRU.")
                    return resultados, False
        except Exception as e:
            hubo_error_red = True
            print(f"   [Hispana ERROR] {type(e).__name__}: {e}")

    # 4) ARCHIVO GENERAL REGIÓN DE MURCIA (si no está bloqueado por WAF)
    if not carm_bloqueado:
        try:
            r = s.get(
                "https://archivogeneral.carm.es/archivoGeneral/arg.busqueda_avanzada",
                params={"texto": f"{variantes[0]} semana santa"},
                timeout=6,
            )
            if r.status_code == 200:
                imgs = re.findall(
                    r'https?://archivogeneral\.carm\.es/imagenes/[^"\'\s<>]+\.(?:jpg|jpeg|png)',
                    r.text,
                    re.I,
                )
                resultados = [
                    {
                        "fuente": "Archivo General Región de Murcia",
                        "id": img.split("/")[-1],
                        "pagina": "1",
                        "url_img": img,
                        "url_high": img,
                        "termino_exitoso": variantes[0],
                    }
                    for img in dict.fromkeys(imgs)
                ]
                if resultados:
                    return resultados, False
        except Exception as e:
            carm_bloqueado = True
            print(f"   [AGRM CARM] Bloqueado desde este runner ({type(e).__name__}); omitido el resto del turno.")

    return [], hubo_error_red


def descargar_facsimil(doc):
    s = _crear_sesion_cffi()
    s.headers.update({"Accept": "image/*,application/pdf"})
    for url in [doc["url_img"], doc["url_high"]]:
        try:
            r = s.get(url, timeout=18)
            if r.status_code == 200 and len(r.content) > 3000:
                if r.content.startswith(b"\xff\xd8\xff"):
                    return r.content, "jpg", "image/jpeg"
                if r.content.startswith(b"%PDF"):
                    return r.content, "pdf", "application/pdf"
            print(f"   [DESC DEBUG] {url} -> HTTP {r.status_code}, {len(r.content)} bytes")
        except Exception as e:
            print(f"   [DESC ERROR] {url} -> {type(e).__name__}: {e}")
    return None, None, None


def _parse_valoracion(val):
    try:
        m = re.search(r"\d+", str(val))
        return max(1, min(10, int(m.group()))) if m else 5
    except Exception:
        return 5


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
        if guardados >= MAX_DESCARGAS_TURNO or consultas >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > 120:
            break

        termino = tarea["termino"]
        pagina = tarea["pagina"]
        fila = tarea["fila"]

        print(f"\n[PROBANDO TURNO] '{termino}' | Página: {pagina}")
        documentos, hubo_error_red = buscar_paginas_con_sinonimos_murcianos(termino, pagina)

        if not documentos:
            if hubo_error_red:
                print(f"-> Fallo de red consultando '{termino}'. Se mantiene en página {pagina}.")
                actualizar_termino(fila, pagina)
            else:
                print(f"-> Sin resultados históricos para '{termino}'. Pasando al siguiente...")
                actualizar_termino(fila, pagina + 1)
            continue

        termino_usado = documentos[0].get("termino_exitoso", termino)
        print(f"-> [DOCUMENTOS CONFIRMADOS] Procesando resultados de: '{termino_usado}'")

        for doc in documentos:
            if guardados >= MAX_DESCARGAS_TURNO or consultas >= MAX_CONSULTAS_IA_TURNO or (time.time() - inicio) > 120:
                break

            print(f"\nDescargando ({doc['fuente']}) id={doc['id']} pág={doc['pagina']}...")
            contenido, ext, mime = descargar_facsimil(doc)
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
            periodico = datos_ia.get("periodico", doc["fuente"])
            nombre_def = calcular_nombre(fecha_doc, ext, existentes)

            print(f"   -> Subiendo a Drive personal: {nombre_def}...")
            subir_a_drive(contenido, nombre_def, mime)

            fecha_hoy = datetime.now().strftime("%d/%m/%Y")
            filas = []
            for it in datos_ia.get("analisis", []):
                filas.append([
                    nombre_def,
                    fecha_doc,
                    periodico,
                    it.get("cofradia", "General"),
                    it.get("resumen", ""),
                    it.get("anecdota", ""),
                    _parse_valoracion(it.get("valoracion", 5)),
                    "SIN USAR",
                    f"BOT ({fecha_hoy})",
                ])

            if filas:
                sheets_svc.spreadsheets().values().append(
                    spreadsheetId=SHEET_ID,
                    range=f"'{PESTANA_DATOS}'!A:I",
                    valueInputOption="USER_ENTERED",
                    body={"values": filas},
                ).execute()

            existentes.add(nombre_def)
            guardados += 1
            print(f"   -> [GUARDADO {guardados}/{MAX_DESCARGAS_TURNO}] Registrado en Sheet y Drive: {nombre_def}")

        actualizar_termino(fila, pagina + 1)

    duracion = int(time.time() - inicio)
    print("\n==================================================")
    print(f"[FIN] Turno completado en {duracion} segundos.")
    print(f"Archivos reales guardados hoy: {guardados}")
    print("==================================================")


if __name__ == "__main__":
    main()
