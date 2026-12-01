import os
import re
import io
import sys
import json
import time
import unicodedata
import requests
from datetime import datetime
from PIL import Image
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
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
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
REINICIAR_CURSOR = os.environ.get("REINICIAR_CURSOR", "false").strip().lower() == "true"
FORZAR_IA_COMPLETO = os.environ.get("FORZAR_IA_COMPLETO", "false").strip().lower() == "true"

MAX_FILAS_LOTE = 12
MAX_SEGUNDOS = 240
MODELOS_GEMINI = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]

OTROS_MUNICIPIOS = {
    "cartagena", "lorca", "villena", "alicante", "orihuela", "elche", "albacete",
    "cieza", "jumilla", "yecla", "totana", "caravaca", "cehegin", "cehegín",
    "mula", "alcantarilla", "molina de segura", "aguilas", "águilas", "fortuna",
    "voz de fortuna", "marrajos", "californios", "paso azul", "paso blanco",
}
MARCADORES_MURCIA_CAPITAL = {
    "ciudad de murcia", "murcia capital", "cabildo superior de cofradias de murcia",
    "san nicolas", "san antolin", "san andres", "san bartolome", "san esteban",
    "san lorenzo", "santa eulalia", "santa catalina", "el carmen", "san juan de dios",
    "capuchinos", "iglesia de jesus", "museo salzillo", "los coloraos", "los salzillos",
}

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"])
sheets_svc = build("sheets", "v4", credentials=creds)


def _limpiar(txt: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn").lower().strip()


def es_de_otro_municipio(texto: str) -> bool:
    t = _limpiar(texto)
    if not t:
        return False
    t_eval = re.sub(r"diocesis de cartagena|obispado de cartagena|region de murcia|archivo municipal de cartagena", " ", t)
    if not any(re.search(rf"\b{re.escape(m)}\b", t_eval) for m in OTROS_MUNICIPIOS):
        return False
    return not any(cap in t_eval for cap in MARCADORES_MURCIA_CAPITAL)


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


def leer_cursor() -> tuple[int | None, int]:
    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Cursor_Anos_Bots'!A2:E").execute().get("values", [])
    for idx, r in enumerate(rows):
        if r and r[0] == "REANALISIS_HEM_FILA":
            val = int(r[1]) if len(r) > 1 and str(r[1]).isdigit() else 2
            return idx + 2, max(2, val)
    return None, 2


def guardar_cursor(fila_c: int | None, proxima_fila: int, estado: str):
    vals = [["REANALISIS_HEM_FILA", proxima_fila, 1, "", estado, datetime.now().strftime("%Y-%m-%d %H:%M")]]
    if fila_c:
        sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Cursor_Anos_Bots'!A{fila_c}:F{fila_c}", valueInputOption="USER_ENTERED", body={"values": vals}).execute()
    else:
        sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range="'Cursor_Anos_Bots'!A:F", valueInputOption="USER_ENTERED", body={"values": vals}).execute()


def buscar_drive_url_por_nombre(nombre_archivo: str) -> str:
    if not DRIVE_UPLOAD_URL or not nombre_archivo:
        return ""
    try:
        r = requests.get(DRIVE_UPLOAD_URL, params={"cron": "buscar_original", "nombre": nombre_archivo}, timeout=20)
        if r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            if d.get("encontrado") and d.get("url"):
                return d["url"]
    except Exception:
        pass
    return ""


def descargar_desde_drive_url(drive_url: str) -> tuple[bytes, str]:
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", drive_url or "") or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", drive_url or "")
    if not m:
        return b"", ""
    fid = m.group(1)
    try:
        r = cffi_requests.Session(impersonate="chrome").get(f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t", timeout=30)
        if r.status_code == 200 and len(r.content) > 2500 and "text/html" not in (r.headers.get("content-type") or "").lower():
            if r.content.startswith(b"%PDF-"):
                return r.content, "application/pdf"
            return r.content, "image/jpeg"
    except Exception:
        pass
    return b"", ""


def _analizar_rearchivo_ia(contenido: bytes, mime: str, archivo: str, cofradia: str) -> dict | None:
    if mime == "application/pdf" and pymupdf is not None:
        try:
            doc = pymupdf.open(stream=contenido, filetype="pdf")
            if len(doc) > 3:
                nuevo = pymupdf.open()
                for p in range(min(3, len(doc))):
                    nuevo.insert_pdf(doc, from_page=p, to_page=p)
                contenido = nuevo.tobytes(deflate=True)
        except Exception:
            pass

    prompt = f"""Reanaliza con RIGOR HISTÓRICO ABSOLUTO (cero invención) este documento ya guardado en Drive ({archivo}, etiqueta actual '{cofradia}').
1. ÁMBITO ESTRICTO MURCIA CAPITAL: Si el texto trata de Semana Santa de Cartagena, Lorca, Villena, Cieza, Jumilla, Yecla, Fortuna u otro municipio distinto a Murcia capital, pon "es_murcia_capital": false.
2. Extrae fecha exacta DD/MM/AAAA, medio real, cofradía real de Murcia capital, resumen fiel (45-85 palabras basado SOLO en lo escrito), anécdota literal y valoración 1-10.
SOLO JSON: {{"es_murcia_capital": true, "fecha": "DD/MM/AAAA", "periodico": "...", "cofradia": "...", "resumen": "...", "anecdota": "...", "valoracion": 8}}"""

    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=25_000))
        for mod in MODELOS_GEMINI:
            try:
                resp = client.models.generate_content(
                    model=mod,
                    contents=[types.Part.from_bytes(data=contenido, mime_type=mime), prompt],
                    config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0),
                )
                d = _extraer_json(resp.text)
                if d:
                    return d
            except Exception as e:
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    break
    return None


def main():
    t0 = time.time()
    print("==========================================================")
    print("  REANALIZADOR NO DESTRUCTIVO HEMEROTECA + DRIVE")
    print("==========================================================")
    fila_c, inicio_fila = leer_cursor()
    if REINICIAR_CURSOR:
        inicio_fila = 2

    rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Hemeroteca'!A1:J").execute().get("values", [])
    total_filas = len(rows)
    if inicio_fila > total_filas:
        guardar_cursor(fila_c, 2, "COMPLETADO_VUELTA")
        print("-> Reanálisis completado al 100 %. Cursor reiniciado a fila 2.")
        return

    procesadas, enriquecidas, descartadas_mun, enlazadas_drive = 0, 0, 0, 0
    ultima_fila = inicio_fila

    for row_num in range(inicio_fila, total_filas + 1):
        if procesadas >= MAX_FILAS_LOTE or (time.time() - t0) > MAX_SEGUNDOS:
            break
        ultima_fila = row_num
        r = rows[row_num - 1]
        if not r or not (r[0] if len(r) > 0 else "").strip():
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

        if "[Reanalizado_v2]" in origen and not FORZAR_IA_COMPLETO:
            continue

        # 1) Rellenar Drive_URL si falta (seguro para cualquier fila)
        if not drive_url:
            drive_url = buscar_drive_url_por_nombre(archivo)
            if drive_url:
                sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!J{row_num}", valueInputOption="USER_ENTERED", body={"values": [[drive_url]]}).execute()
                enlazadas_drive += 1

        # 2) Proteger al 100% las filas ya usadas o en borrador
        if estado in ("UTILIZADO", "USADO", "EN BORRADOR", "DESCARTADO"):
            procesadas += 1
            continue

        # 3) Filtro rápido geográfico para proteger Murcia capital
        if es_de_otro_municipio(f"{archivo} {periodico} {cofradia} {resumen}"):
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!H{row_num}:I{row_num}", valueInputOption="USER_ENTERED",
                body={"values": [["DESCARTADO", f"{origen} [Reanalizado_v2: fuera de Murcia capital]".strip()]]},
            ).execute()
            descartadas_mun += 1
            procesadas += 1
            continue

        # 4) Reanálisis IA desde Drive si el resumen es pobre, la fecha es genérica o se fuerza IA
        necesita_ia = FORZAR_IA_COMPLETO or len(resumen) < 95 or fecha in ("", "01/01/1900")
        if necesita_ia and drive_url:
            contenido, mime = descargar_desde_drive_url(drive_url)
            if contenido:
                res_ia = _analizar_rearchivo_ia(contenido, mime, archivo, cofradia)
                if res_ia:
                    if res_ia.get("es_murcia_capital") is False:
                        sheets_svc.spreadsheets().values().update(
                            spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!H{row_num}:I{row_num}", valueInputOption="USER_ENTERED",
                            body={"values": [["DESCARTADO", f"{origen} [Reanalizado_v2: IA detectó otro municipio]".strip()]]},
                        ).execute()
                        descartadas_mun += 1
                    else:
                        n_fec = res_ia.get("fecha") or fecha
                        n_per = res_ia.get("periodico") or periodico
                        n_cof = res_ia.get("cofradia") or cofradia
                        n_res = res_ia.get("resumen") or resumen
                        n_ane = res_ia.get("anecdota") or anecdota
                        n_val = res_ia.get("valoracion") or valoracion
                        sheets_svc.spreadsheets().values().update(
                            spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!B{row_num}:I{row_num}", valueInputOption="USER_ENTERED",
                            body={"values": [[n_fec, n_per, n_cof, n_res, n_ane, n_val, estado or "SIN USAR", f"{origen} [Reanalizado_v2]".strip()]]},
                        ).execute()
                        enriquecidas += 1
        else:
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!I{row_num}", valueInputOption="USER_ENTERED",
                body={"values": [[f"{origen} [Reanalizado_v2]".strip()]]},
            ).execute()

        procesadas += 1

    sig = ultima_fila + 1 if ultima_fila < total_filas else 2
    guardar_cursor(fila_c, sig, "COMPLETADO_VUELTA" if sig == 2 else "EN_CURSO")
    print(f"-> Lote finalizado: {procesadas} revisadas | Enlazadas Drive: {enlazadas_drive} | Enriquecidas IA: {enriquecidas} | Descartadas (otro municipio): {descartadas_mun} | Próxima fila: {sig}")


if __name__ == "__main__":
    main()
