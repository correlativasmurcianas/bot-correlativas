import os
import re
import io
import sys
import json
import time
import base64
import unicodedata
import requests
from datetime import datetime
from PIL import Image, ImageDraw
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from google import genai
from google.genai import types

try:
    import pymupdf
except Exception:
    pymupdf = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_FOLDER_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()

GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
MISTRAL_API_KEY = os.environ.get("MISTRAL_API_KEY", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()

REINICIAR_CURSOR = os.environ.get("REINICIAR_CURSOR", "false").strip().lower() == "true"
FORZAR_TODO = os.environ.get("FORZAR_TODO", "false").strip().lower() == "true"
MAX_FILAS_LOTE = int(os.environ.get("MAX_FILAS_LOTE", "15") or 15)
MAX_SEGUNDOS = int(os.environ.get("MAX_SEGUNDOS", "240") or 240)

MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]

TERMINOS_VETADOS = [
    "cabo de varas", "enaguilla", "enaguillas", "costalero", "costaleros",
    "costal", "palio", "bambalina", "bambalinas", "chicota", "capataz",
    "manigueta", "fajin", "fajín", "varal", "varales", "respiradero",
]

OTROS_MUNICIPIOS = {
    "cartagena", "lorca", "villena", "alicante", "orihuela", "elche", "albacete",
    "cieza", "jumilla", "yecla", "totana", "caravaca", "cehegin", "cehegín",
    "mula", "alcantarilla", "molina de segura", "aguilas", "águilas", "fortuna",
    "voz de fortuna", "marrajos", "californios", "paso azul", "paso blanco",
}

MARCADORES_MURCIA = {
    "ciudad de murcia", "murcia capital", "cabildo superior de cofradias de murcia",
    "san nicolas", "san antolin", "san andres", "san bartolome", "san esteban",
    "san lorenzo", "santa eulalia", "santa catalina", "el carmen", "san juan de dios",
    "capuchinos", "iglesia de jesus", "museo salzillo", "los coloraos", "los salzillos",
}

FALSOS_POSITIVOS_ADMIN = {
    "licencias de conduccion", "permisos de conduccion", "permiso de conducir",
    "jefatura provincial de trafico", "quintas", "reemplazo", "servicio militar",
    "cedula personal", "boletin oficial de la provincia", "subasta de obras",
}

KEYWORDS_COFRADES = {
    "semana santa", "cofradia", "cofradía", "procesion", "procesión", "nazareno",
    "estante", "cabo de andas", "salzillo", "trono", "paso", "capuz", "túnica",
    "tunica", "coloraos", "sangre", "perdon", "perdón", "jesus", "jesús", "rescate",
    "servitas", "sepulcro", "yacente", "caridad", "esperanza", "amparo", "misericordia",
}

SA_KEY_JSON = json.loads(SA_KEY_RAW)
SCOPES = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.readonly"]
creds = service_account.Credentials.from_service_account_info(SA_KEY_JSON, scopes=SCOPES)
sheets_svc = build("sheets", "v4", credentials=creds)
drive_svc = build("drive", "v3", credentials=creds)

_PROVS_COOLDOWN = {}


def _limpiar(txt: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn").lower().strip()


def _extraer_json(texto: str):
    texto = (texto or "").strip()
    try:
        d = json.loads(texto)
    except Exception:
        m = re.search(r"\{[\s\S]*\}", texto)
        if not m:
            return None
        try:
            d = json.loads(m.group())
        except Exception:
            return None
    return d[0] if isinstance(d, list) and d else (d if isinstance(d, dict) else None)


def es_de_otro_municipio(texto: str) -> bool:
    t = _limpiar(texto)
    if not t:
        return False
    t_eval = re.sub(r"diocesis de cartagena|obispado de cartagena|region de murcia|archivo municipal de cartagena", " ", t)
    if not any(re.search(rf"\b{re.escape(m)}\b", t_eval) for m in OTROS_MUNICIPIOS):
        return False
    return not any(cap in t_eval for cap in MARCADORES_MURCIA)


def es_basura_admin(texto: str) -> bool:
    t = _limpiar(texto)
    return any(adm in t for adm in FALSOS_POSITIVOS_ADMIN) and not any(k in t for k in KEYWORDS_COFRADES)


def limpiar_lexico_murciano(texto: str, texto_original: str = "") -> str:
    t = str(texto or "")
    orig_low = _limpiar(texto_original)
    t = re.sub(r"\bcabo de varas\b", "cabo de andas", t, flags=re.I)
    t = re.sub(r"\bcostaleros?\b", "estantes", t, flags=re.I)
    for vetado in TERMINOS_VETADOS:
        if _limpiar(vetado) not in orig_low:
            t = re.sub(rf"\b{re.escape(vetado)}\b", "[término omitido]", t, flags=re.I)
    return t


def extraer_id_drive(drive_url: str) -> str:
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", drive_url or "") or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", drive_url or "")
    return m.group(1) if m else (drive_url.strip() if re.match(r"^[a-zA-Z0-9_-]{15,}$", str(drive_url or "").strip()) else "")


def buscar_archivo_drive(nombre_archivo: str) -> tuple[str, str]:
    if not nombre_archivo:
        return "", ""
    try:
        nom_esc = nombre_archivo.replace("'", "\\'")
        res = drive_svc.files().list(
            q=f"name = '{nom_esc}' and trashed = false",
            fields="files(id, name, webViewLink)",
            supportsAllDrives=True, includeItemsFromAllDrives=True,
        ).execute()
        files = res.get("files", [])
        if files:
            f = files[0]
            return f["id"], f.get("webViewLink") or f"https://drive.google.com/file/d/{f['id']}/view"
    except Exception:
        pass
    if DRIVE_UPLOAD_URL:
        try:
            r = requests.get(DRIVE_UPLOAD_URL, params={"buscarArchivo": nombre_archivo, "folderId": DRIVE_FOLDER_ID or ""}, timeout=15)
            if r.status_code == 200 and r.text.strip().startswith("{"):
                d = r.json()
                if d.get("id"):
                    return d["id"], d.get("url") or f"https://drive.google.com/file/d/{d['id']}/view"
        except Exception:
            pass
    return "", ""


def descargar_de_drive(fid: str) -> tuple[bytes, str]:
    if not fid:
        return b"", ""
    try:
        meta = drive_svc.files().get(fileId=fid, fields="mimeType", supportsAllDrives=True).execute()
        mime = meta.get("mimeType", "")
        req = drive_svc.files().get_media(fileId=fid, supportsAllDrives=True)
        fh = io.BytesIO()
        downloader = MediaIoBaseDownload(fh, req)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        contenido = fh.getvalue()
        if contenido and len(contenido) > 500:
            if "pdf" in mime.lower() or contenido.startswith(b"%PDF-"):
                return contenido, "application/pdf"
            return contenido, "image/jpeg"
    except Exception:
        try:
            r = cffi_requests.Session(impersonate="chrome").get(
                f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t", timeout=25
            )
            if r.status_code == 200 and len(r.content) > 1500 and "text/html" not in (r.headers.get("content-type") or "").lower():
                return r.content, ("application/pdf" if r.content.startswith(b"%PDF-") else "image/jpeg")
        except Exception:
            pass
    return b"", ""


def subir_imagen_marcada_drive(img_bytes: bytes, nombre_archivo: str) -> str:
    if not DRIVE_UPLOAD_URL or not img_bytes:
        return ""
    payload = {
        "folderId": DRIVE_FOLDER_ID or "HEMEROTECA_MARCADOS",
        "fileName": nombre_archivo,
        "mimeType": "image/jpeg",
        "fileBase64": base64.b64encode(img_bytes).decode("utf-8"),
    }
    try:
        r = requests.post(DRIVE_UPLOAD_URL, json=payload, allow_redirects=False, timeout=(10, 45))
        if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
            time.sleep(1.2)
            recho = requests.get(r.headers["Location"], timeout=15)
            if recho.status_code == 200 and recho.text.strip().startswith("{"):
                d = recho.json()
                return d.get("url") or (f"https://drive.google.com/file/d/{d['id']}/view" if d.get("id") else "")
        elif r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            return d.get("url") or (f"https://drive.google.com/file/d/{d['id']}/view" if d.get("id") else "")
    except Exception:
        pass
    return ""


def _render_pagina_jpg(contenido: bytes, mime: str, pag_num: int = 1, max_lado: int = 1850) -> bytes:
    try:
        if mime == "application/pdf" and pymupdf is not None:
            doc = pymupdf.open(stream=contenido, filetype="pdf")
            idx = max(0, min(len(doc) - 1, pag_num - 1))
            pix = doc[idx].get_pixmap(dpi=165, alpha=False)
            im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            doc.close()
        else:
            im = Image.open(io.BytesIO(contenido)).convert("RGB")
        if max(im.size) > max_lado:
            im.thumbnail((max_lado, max_lado), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=82, optimize=True)
        return buf.getvalue()
    except Exception:
        return b""


def _dibujar_recuadro_rojo(img_jpg: bytes, caja_norm: list) -> bytes:
    """Dibuja un recuadro rojo visible alrededor de [ymin, xmin, ymax, xmax] (escala 0-1000)."""
    if not img_jpg or not isinstance(caja_norm, (list, tuple)) or len(caja_norm) != 4:
        return b""
    try:
        ymin, xmin, ymax, xmax = [max(0, min(1000, int(v))) for v in caja_norm]
        if ymax <= ymin or xmax <= xmin:
            return b""
        im = Image.open(io.BytesIO(img_jpg)).convert("RGB")
        w, h = im.size
        draw = ImageDraw.Draw(im)
        x0, y0 = int((xmin / 1000.0) * w), int((ymin / 1000.0) * h)
        x1, y1 = int((xmax / 1000.0) * w), int((ymax / 1000.0) * h)
        draw.rectangle([x0, y0, x1, y1], outline=(210, 25, 25), width=max(4, w // 220))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=80, optimize=True)
        return buf.getvalue()
    except Exception:
        return b""


def inspeccionar_plana_local(contenido: bytes, mime: str, cofradia: str) -> dict:
    """Extrae bloques por columnas de la plana (0 tokens) para localizar el artículo y ahorrar cuota de visión."""
    if mime != "application/pdf" or pymupdf is None or not contenido.startswith(b"%PDF-"):
        img_b = _render_pagina_jpg(contenido, mime, 1)
        return {"modo": "VISION", "pag": 1, "bloques": [], "texto_bloques": "", "img_jpg": img_b}

    try:
        doc = pymupdf.open(stream=contenido, filetype="pdf")
        cof_pals = [w for w in _limpiar(cofradia).split() if len(w) > 3]
        mejor_pag_idx, mejor_score_pag, todo_txt = 0, -1, []

        for idx in range(len(doc)):
            t_p = doc[idx].get_text("text") or ""
            todo_txt.append(t_p)
            t_n = _limpiar(t_p)
            sc = sum(1 for k in KEYWORDS_COFRADES if k in t_n) + sum(2 for w in cof_pals if w in t_n)
            if sc > mejor_score_pag:
                mejor_score_pag, mejor_pag_idx = sc, idx

        txt_total = " ".join(todo_txt).strip()
        if len(txt_total) > 160 and (es_de_otro_municipio(txt_total) or es_basura_admin(txt_total)):
            doc.close()
            return {"modo": "DESCARTADO_LOCAL", "motivo": "Municipio ajeno o expediente administrativo"}

        page = doc[mejor_pag_idx]
        w, h = max(1.0, page.rect.width), max(1.0, page.rect.height)
        raw_blocks = page.get_text("blocks") or []
        bloques_txt = []
        for b in raw_blocks:
            if len(b) >= 7 and b[6] == 0:
                txt_b = re.sub(r"\s+", " ", str(b[4] or "")).strip()
                if len(txt_b) < 12:
                    continue
                col_aprox = min(5, max(1, int((b[0] / w) * 5) + 1))
                tercio = "sup." if b[1] < h * 0.33 else ("med." if b[1] < h * 0.66 else "inf.")
                box_norm = [int((b[1] / h) * 1000), int((b[0] / w) * 1000), int((b[3] / h) * 1000), int((b[2] / w) * 1000)]
                bloques_txt.append({
                    "id": len(bloques_txt) + 1,
                    "col": col_aprox,
                    "zona": tercio,
                    "box": box_norm,
                    "texto": txt_b,
                })

        doc.close()
        total_chars = sum(len(x["texto"]) for x in bloques_txt)
        img_b = _render_pagina_jpg(contenido, mime, mejor_pag_idx + 1)

        if total_chars >= 220 and bloques_txt:
            # Ordenar por columna y luego verticalmente para respetar lectura de prensa
            bloques_txt.sort(key=lambda x: (x["col"], x["box"][0]))
            for i, b in enumerate(bloques_txt, start=1):
                b["id"] = i
            # Si es muy densa, seleccionar ventana alrededor de los bloques cofrades
            hits_idx = [
                i for i, b in enumerate(bloques_txt)
                if any(k in _limpiar(b["texto"]) for k in KEYWORDS_COFRADES) or any(w in _limpiar(b["texto"]) for w in cof_pals)
            ]
            if hits_idx and len(bloques_txt) > 35:
                elegidos = sorted({j for hi in hits_idx for j in range(max(0, hi - 2), min(len(bloques_txt), hi + 4))})
                sub = [bloques_txt[j] for j in elegidos]
            else:
                sub = bloques_txt
            txt_formateado = "\n".join(f"[B{b['id']} | Col.{b['col']} {b['zona']}] {b['texto']}" for b in sub)[:14000]
            return {"modo": "TEXTO_BLOQUES", "pag": mejor_pag_idx + 1, "bloques": bloques_txt, "texto_bloques": txt_formateado, "img_jpg": img_b}

        return {"modo": "VISION", "pag": mejor_pag_idx + 1, "bloques": [], "texto_bloques": "", "img_jpg": img_b}
    except Exception:
        return {"modo": "VISION", "pag": 1, "bloques": [], "texto_bloques": "", "img_jpg": _render_pagina_jpg(contenido, mime, 1)}


def _construir_prompt(archivo: str, cofradia: str, pag: int, texto_bloques: str = "") -> str:
    if texto_bloques:
        fuente = f"BLOQUES EXTRAÍDOS DE LA PLANA (PÁGINA {pag}):\n\"\"\"\n{texto_bloques}\n\"\"\""
        instruccion_loc = '"bloques_articulo": [lista con los números ID exactos de los bloques B... que forman el artículo de Semana Santa, ej: [4, 5, 6]],'
    else:
        fuente = f"PLANA HISTÓRICA ADJUNTA EN IMAGEN (PÁGINA {pag})"
        instruccion_loc = '"caja_recorte": [ymin, xmin, ymax, xmax] en escala 0-1000 rodeando el artículo exacto de Semana Santa en la plana,'

    return f"""Eres Archivero Historiador de la Semana Santa de MURCIA CAPITAL ('Correlativas Murcianas').
Archivo: "{archivo}" | Cofradía pista: "{cofradia}"

{fuente}

NORMAS ESTRICTAS DE RIGOR Y CERO INVENCIÓN:
1. ÁMBITO MURCIA CAPITAL: Si el artículo trata de Cartagena, Lorca, Cieza, Jumilla, Yecla, Fortuna u otro municipio, responde: "es_murcia_capital": false.
2. CERO INVENCIÓN: Extrae SOLO hechos, nombres, cifras y detalles literalmente impresos. Prohibido inventar adornos.
3. LÉXICO GENUINO DE MURCIA: Prohibido usar "cabo de varas" (en Murcia es cabo de andas), "costalero" (es estante), "enaguilla", "palio", "chicota", "capataz".
4. IDENTIFICACIÓN DEL ARTÍCULO EN LA PLANA:
   - Indica el titular o sección exacta y la columna/zona (ej: "Columna 2 de 5, tercio superior").
   - Transcribe ÍNTEGRO de principio a fin el artículo concreto que habla de Semana Santa / Cofradías (no resumas la transcripción).
   - "resumen_fiel": síntesis histórica densa (120-220 palabras) con TODOS los datos reales del artículo.

Devuelve SOLO JSON:
{{
  "es_murcia_capital": true,
  "fecha_exacta": "DD/MM/AAAA",
  "periodico_o_fuente": "Cabecera o libro real",
  "cofradia_real": "Cofradía de Murcia capital",
  "titular_articulo": "Titular o epígrafe exacto",
  "columna_posicion": "Columna X, tercio superior/medio/inferior",
  {instruccion_loc}
  "texto_literal_transcripcion": "«Transcripción íntegra y literal del artículo completo...»",
  "resumen_fiel": "Resumen histórico denso y fiel (120-220 palabras)...",
  "anecdota_literal": "Detalle o curiosidad literal presente en el artículo",
  "valoracion": 8,
  "datos_clave": {{
    "personajes_y_cargos": ["..."],
    "imagineros_o_artistas": ["..."],
    "cifras_o_precios": ["..."],
    "templos_y_calles": ["..."]
  }}
}}"""


def _llamar_ia(prompt: str, img_jpg: bytes | None, es_texto: bool, turno: int) -> dict | None:
    if es_texto:
        ruteo = []
        if GROQ_API_KEY and time.time() > _PROVS_COOLDOWN.get("Groq", 0):
            ruteo.append(("Groq", "https://api.groq.com/openai/v1/chat/completions", GROQ_API_KEY, ["llama-3.3-70b-versatile", "openai/gpt-oss-120b"]))
        if MISTRAL_API_KEY and time.time() > _PROVS_COOLDOWN.get("Mistral", 0):
            ruteo.append(("Mistral", "https://api.mistral.ai/v1/chat/completions", MISTRAL_API_KEY, ["mistral-small-latest"]))
        if OPENROUTER_API_KEY and time.time() > _PROVS_COOLDOWN.get("OpenRouter", 0):
            ruteo.append(("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", OPENROUTER_API_KEY, ["openrouter/free"]))

        if ruteo:
            rot = turno % len(ruteo)
            for prov, url, tok, mods in ruteo[rot:] + ruteo[:rot]:
                for mod in mods:
                    try:
                        payload = {"model": mod, "messages": [{"role": "user", "content": prompt}], "temperature": 0.0, "max_tokens": 3500}
                        if prov in ("Groq", "Mistral"):
                            payload["response_format"] = {"type": "json_object"}
                        r = cffi_requests.post(url, headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, json=payload, timeout=30)
                        if r.status_code == 200:
                            d = _extraer_json((r.json().get("choices") or [{}])[0].get("message", {}).get("content", ""))
                            if d:
                                return d
                        elif r.status_code in (429, 500, 503):
                            _PROVS_COOLDOWN[prov] = time.time() + 55
                            break
                    except Exception:
                        pass

    for idx_k in range(len(GEMINI_KEYS)):
        k = GEMINI_KEYS[(turno + idx_k) % len(GEMINI_KEYS)]
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=35_000))
        for mod in MODELOS_GEMINI:
            try:
                contents = [types.Part.from_bytes(data=img_jpg, mime_type="image/jpeg"), prompt] if (img_jpg and not es_texto) else [prompt]
                cfg_kw = {"response_mime_type": "application/json", "temperature": 0.0}
                if "3.8" in mod:
                    cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="low")
                resp = client.models.generate_content(model=mod, contents=contents, config=types.GenerateContentConfig(**cfg_kw))
                d = _extraer_json(resp.text)
                if d:
                    return d
            except Exception as e:
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    break
    return None


def leer_cursor() -> tuple[int | None, int]:
    try:
        rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Cursor_Anos_Bots'!A2:E").execute().get("values", [])
        for idx, r in enumerate(rows):
            if r and r[0] == "ALTA_PRODUCCION_HEM":
                val = int(r[1]) if len(r) > 1 and str(r[1]).isdigit() else 2
                return idx + 2, max(2, val)
    except Exception:
        pass
    return None, 2


def guardar_cursor(fila_c: int | None, proxima_fila: int, estado: str):
    vals = [["ALTA_PRODUCCION_HEM", proxima_fila, 1, "", estado, datetime.now().strftime("%Y-%m-%d %H:%M")]]
    try:
        if fila_c:
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Cursor_Anos_Bots'!A{fila_c}:F{fila_c}", valueInputOption="RAW", body={"values": vals}).execute()
        else:
            sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range="'Cursor_Anos_Bots'!A:F", valueInputOption="RAW", body={"values": vals}).execute()
    except Exception:
        pass


def asegurar_cabeceras():
    try:
        res = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Hemeroteca'!K1:M1").execute()
        vals = res.get("values", [[]])[0] if res.get("values") else []
        if len(vals) < 3 or not vals[0]:
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range="'Hemeroteca'!K1:M1", valueInputOption="RAW",
                body={"values": [["Ubicacion_en_Plana", "Texto_Literal_Transcripcion", "Datos_Clave_y_Marcado"]]},
            ).execute()
    except Exception:
        pass


def main():
    t0 = time.time()
    print("==========================================================")
    print("  REANALIZADOR FORENSE DE PLANAS HEMEROTECA (MARCADO + OCR)")
    print(f"  Lote: {MAX_FILAS_LOTE} | Forzar: {FORZAR_TODO} | Reiniciar: {REINICIAR_CURSOR}")
    print("==========================================================")

    asegurar_cabeceras()
    fila_c, inicio_fila = leer_cursor()
    if REINICIAR_CURSOR:
        inicio_fila = 2

    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Hemeroteca'!A1:M").execute().get("values", [])
    total_filas = len(rows)
    if inicio_fila > total_filas:
        guardar_cursor(fila_c, 2, "COMPLETADO_VUELTA")
        print("-> Vuelta completada al 100 %. Cursor reiniciado a fila 2.")
        return

    procesadas, enriquecidas, descartadas = 0, 0, 0
    ultima_fila = inicio_fila

    for row_num in range(inicio_fila, total_filas + 1):
        if procesadas >= MAX_FILAS_LOTE or (time.time() - t0) > (MAX_SEGUNDOS - 25):
            print("⏱️ Fin de ventana de tiempo. Guardando cursor.")
            break
        ultima_fila = row_num
        r = rows[row_num - 1]
        if not r or not str(r[0]).strip():
            continue

        archivo = str(r[0]).strip()
        fecha = str(r[1] if len(r) > 1 else "").strip()
        periodico = str(r[2] if len(r) > 2 else "").strip()
        cofradia = str(r[3] if len(r) > 3 else "").strip()
        resumen = str(r[4] if len(r) > 4 else "").strip()
        anecdota = str(r[5] if len(r) > 5 else "").strip()
        valoracion = str(r[6] if len(r) > 6 else "7").strip()
        estado = str(r[7] if len(r) > 7 else "").strip().upper()
        origen = str(r[8] if len(r) > 8 else "").strip()
        drive_url = str(r[9] if len(r) > 9 else "").strip()
        ubic_prev = str(r[10] if len(r) > 10 else "").strip()
        trans_prev = str(r[11] if len(r) > 11 else "").strip()

        if not FORZAR_TODO and ubic_prev and len(trans_prev) > 80:
            continue
        if estado in ("UTILIZADO", "USADO", "PUBLICADO", "DESCARTADO"):
            continue

        fid = extraer_id_drive(drive_url)
        if not fid:
            fid, nueva_u = buscar_archivo_drive(archivo)
            if fid:
                drive_url = nueva_u
            else:
                continue

        print(f"\n-> [FILA {row_num}/{total_filas}] {archivo} ({cofradia})")
        contenido, mime = descargar_de_drive(fid)
        if not contenido:
            print("   ✗ No se pudo descargar de Drive.")
            continue

        info = inspeccionar_plana_local(contenido, mime, cofradia)
        if info["modo"] == "DESCARTADO_LOCAL":
            print(f"   ✗ Descarte local (0 tokens): {info['motivo']}")
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!H{row_num}:I{row_num}", valueInputOption="RAW",
                body={"values": [["DESCARTADO", f"{origen} [FiltroLocal]".strip()]]},
            ).execute()
            descartadas += 1
            procesadas += 1
            continue

        es_texto = (info["modo"] == "TEXTO_BLOQUES")
        prompt = _construir_prompt(archivo, cofradia, info["pag"], info["texto_bloques"])
        res_ia = _llamar_ia(prompt, info["img_jpg"], es_texto, procesadas)
        if not res_ia:
            print("   ⚠️ Sin respuesta válida de IA; se reintentará.")
            continue

        if res_ia.get("es_murcia_capital") is False:
            print("   ✗ Descartado por IA: municipio ajeno a Murcia capital.")
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!H{row_num}:I{row_num}", valueInputOption="RAW",
                body={"values": [["DESCARTADO", f"{origen} [Descarte_IA]".strip()]]},
            ).execute()
            descartadas += 1
            procesadas += 1
            continue

        # Calcular caja exacta del artículo (por bloques de PyMuPDF o por Visión)
        caja = None
        if es_texto and isinstance(res_ia.get("bloques_articulo"), list) and info["bloques"]:
            ids_ok = {int(x) for x in res_ia["bloques_articulo"] if str(x).isdigit()}
            b_sel = [b["box"] for b in info["bloques"] if b["id"] in ids_ok]
            if b_sel:
                caja = [min(x[0] for x in b_sel), min(x[1] for x in b_sel), max(x[2] for x in b_sel), max(x[3] for x in b_sel)]
        if not caja and isinstance(res_ia.get("caja_recorte"), list) and len(res_ia["caja_recorte"]) == 4:
            caja = res_ia["caja_recorte"]

        url_marcado = ""
        if caja and info["img_jpg"]:
            img_marcada = _dibujar_recuadro_rojo(info["img_jpg"], caja)
            if img_marcada and DRIVE_UPLOAD_URL:
                nom_m = f"MARCADO_{re.sub(r'[^A-Za-z0-9_.-]', '_', archivo)}.jpg"
                url_marcado = subir_imagen_marcada_drive(img_marcada, nom_m)

        transcripcion = str(res_ia.get("texto_literal_transcripcion") or "").strip()
        n_fec = res_ia.get("fecha_exacta") or fecha
        n_per = res_ia.get("periodico_o_fuente") or periodico
        n_cof = res_ia.get("cofradia_real") or cofradia
        n_res = limpiar_lexico_murciano(res_ia.get("resumen_fiel") or resumen, transcripcion)
        n_ane = limpiar_lexico_murciano(res_ia.get("anecdota_literal") or anecdota, transcripcion)
        n_val = str(res_ia.get("valoracion") or valoracion)

        tit_art = str(res_ia.get("titular_articulo") or "").strip()
        col_pos = str(res_ia.get("columna_posicion") or f"Pág. {info['pag']}").strip()
        n_ubicacion = f"Pág. {info['pag']} | {col_pos}" + (f" — «{tit_art}»" if tit_art else "")

        datos_clave = res_ia.get("datos_clave") if isinstance(res_ia.get("datos_clave"), dict) else {}
        if caja:
            datos_clave["caja_recorte_norm"] = caja
        if url_marcado:
            datos_clave["url_plana_marcada"] = url_marcado
        n_datos_json = json.dumps(datos_clave, ensure_ascii=False, indent=2)

        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!B{row_num}:M{row_num}", valueInputOption="RAW",
            body={"values": [[
                n_fec, n_per, n_cof, n_res, n_ane, n_val,
                estado or "SIN USAR", f"{origen} [Forense_Plana]".strip(),
                drive_url, n_ubicacion, transcripcion, n_datos_json,
            ]]},
        ).execute()

        enriquecidas += 1
        procesadas += 1
        print(f"   ✓ [BLINDADO {'TEXTO' if es_texto else 'VISIÓN'}] {n_ubicacion}" + (f" | Marcado: {url_marcado}" if url_marcado else ""))
        time.sleep(1.0)

    sig = ultima_fila + 1 if ultima_fila < total_filas else 2
    guardar_cursor(fila_c, sig, "COMPLETADO_VUELTA" if sig == 2 else "EN_CURSO")
    print(f"\n[FIN TURNO] Procesadas: {procesadas} | Enriquecidas: {enriquecidas} | Descartadas: {descartadas} | Próxima fila: {sig}")


if __name__ == "__main__":
    main()