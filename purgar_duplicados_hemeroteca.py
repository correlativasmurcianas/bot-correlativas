import os
import re
import sys
import json
import requests
from google.oauth2 import service_account
from googleapiclient.discovery import build

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]
)
sheets_svc = build("sheets", "v4", credentials=creds)
drive_svc = build("drive", "v3", credentials=creds)

def _extraer_drive_id(url_o_id: str) -> str:
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", str(url_o_id or "")) or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", str(url_o_id or ""))
    return m.group(1) if m else (url_o_id.strip() if re.match(r"^[a-zA-Z0-9_-]{15,}$", str(url_o_id or "").strip()) else "")

def normalizar_fecha(f_str: str) -> str:
    m = re.search(r"(\d{1,2})[\/-](\d{1,2})[\/-](\d{4})", str(f_str or "").strip())
    if m:
        return f"{int(m.group(1)):02d}/{int(m.group(2)):02d}/{m.group(3)}"
    return str(f_str or "").strip()

def purgar_duplicados():
    print("=== PURGA Y DESDUPLICACIÓN PROFUNDA DE HEMEROTECA ===")
    meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    sheet_id_hemeroteca = None
    for s in meta.get("sheets", []):
        if s["properties"]["title"] == "Hemeroteca":
            sheet_id_hemeroteca = s["properties"]["sheetId"]
            break

    data = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Hemeroteca'!A1:M").execute().get("values", [])
    if len(data) <= 1:
        print("Hemeroteca vacía.")
        return

    # Columnas: 0: Archivo, 1: Fecha, 2: Periodico, 3: Cofradia, 7: Estado, 9: URL_Drive
    # Agrupar por clave canónica: (Fecha_Normalizada, Periodico_Normalizado)
    grupos = {}
    for idx, r in enumerate(data[1:], start=2):
        if len(r) < 2 or not r[0]:
            continue
        archivo = str(r[0]).strip()
        fecha_n = normalizar_fecha(r[1] if len(r) > 1 else "")
        per_n = re.sub(r"[^\w]", "", str(r[2] if len(r) > 2 else "").lower())
        cof_n = re.sub(r"[^\w]", "", str(r[3] if len(r) > 3 else "").lower())
        estado = str(r[7] if len(r) > 7 else "").strip().upper()
        drive_url = str(r[9] if len(r) > 9 else "").strip()
        fid = _extraer_drive_id(drive_url)
        
        # El nombre sin el prefijo numérico (ej. '7-20-3-1989.pdf' -> '20-3-1989.pdf')
        base_nombre = re.sub(r"^\d+-", "", archivo)
        
        # Clave primaria de agrupación
        clave = f"{per_n}_{fecha_n}_{base_nombre}"
        grupos.setdefault(clave, []).append({
            "fila": idx,
            "archivo": archivo,
            "fecha": fecha_n,
            "periodico": r[2] if len(r) > 2 else "",
            "cofradia": r[3] if len(r) > 3 else "",
            "estado": estado,
            "es_utilizado": ("UTILIZADO" in estado or "USADO" in estado),
            "file_id": fid,
            "nota": float(str(r[6]).replace(",", ".")) if len(r) > 6 and str(r[6]).replace(".", "", 1).isdigit() else 0.0
        })

    filas_a_eliminar = []
    files_drive_a_borrar = []
    purgados_con_utilizado = 0
    purgados_sin_usar = 0

    for clave, items in grupos.items():
        if len(items) <= 1:
            continue

        print(f"\n🔍 Duplicados detectados para [{clave}] ({len(items)} copias):")
        for it in items:
            print(f"   - Fila {it['fila']}: {it['archivo']} | Estado: {it['estado']} | Drive: {it['file_id']}")

        # Caso 1: Hay al menos un UTILIZADO
        hay_utilizado = any(it["es_utilizado"] for it in items)
        
        if hay_utilizado:
            # Conservamos el primer UTILIZADO, todos los SIN USAR se marcan para eliminar
            conservado = [it for it in items if it["es_utilizado"]][0]
            para_borrar = [it for it in items if it["fila"] != conservado["fila"]]
            print(f"   👉 Conservando fila {conservado['fila']} ({conservado['archivo']} - UTILIZADO)")
            for b in para_borrar:
                print(f"   🗑️ Eliminando duplicado sin usar: Fila {b['fila']} ({b['archivo']})")
                filas_a_eliminar.append(b["fila"])
                if b["file_id"] and b["file_id"] != conservado["file_id"]:
                    files_drive_a_borrar.append(b["file_id"])
                purgados_con_utilizado += 1
        else:
            # Caso 2: Todos están SIN USAR. Conservamos el de mayor nota o primer archivo
            items.sort(key=lambda x: x["nota"], reverse=True)
            conservado = items[0]
            para_borrar = items[1:]
            print(f"   👉 Conservando mejor ficha: Fila {conservado['fila']} ({conservado['archivo']} - Nota: {conservado['nota']})")
            for b in para_borrar:
                print(f"   🗑️ Eliminando clon sobrante: Fila {b['fila']} ({b['archivo']})")
                filas_a_eliminar.append(b["fila"])
                if b["file_id"] and b["file_id"] != conservado["file_id"]:
                    files_drive_a_borrar.append(b["file_id"])
                purgados_sin_usar += 1

    # 1. Enviar a papelera de Drive los archivos duplicados reales
    if files_drive_a_borrar:
        print(f"\n📦 Enviando a papelera {len(files_drive_a_borrar)} archivos duplicados en Google Drive...")
        for fid in set(files_drive_a_borrar):
            try:
                drive_svc.files().update(fileId=fid, body={"trashed": True}, supportsAllDrives=True).execute()
                print(f"   ✓ Archivo Drive {fid} enviado a la papelera.")
            except Exception as e:
                # Intento mediante Web App
                if DRIVE_UPLOAD_URL:
                    try:
                        requests.post(DRIVE_UPLOAD_URL, json={"accion": "eliminar_archivo", "fileId": fid}, timeout=10)
                    except Exception:
                        pass

    # 2. Eliminar filas de Sheets de abajo hacia arriba (para no desfasar índices)
    if filas_a_eliminar and sheet_id_hemeroteca is not None:
        filas_ordenadas = sorted(set(filas_a_eliminar), reverse=True)
        print(f"\n📑 Eliminando {len(filas_ordenadas)} filas duplicadas en la pestaña Hemeroteca...")
        reqs = [{
            "deleteDimension": {
                "range": {
                    "sheetId": sheet_id_hemeroteca,
                    "dimension": "ROWS",
                    "startIndex": f - 1, # 0-indexed
                    "endIndex": f
                }
            }
        } for f in filas_ordenadas]
        
        # Ejecutar en bloques de 50 para evitar límites de API
        for i in range(0, len(reqs), 50):
            sheets_svc.spreadsheets().batchUpdate(
                spreadsheetId=SHEET_ID,
                body={"requests": reqs[i:i+50]}
            ).execute()
        print("✓ Pestaña Hemeroteca saneada.")

    print(f"\n=== PURGA COMPLETADA ===")
    print(f"- Duplicados eliminados de documentos ya utilizados: {purgados_con_utilizado}")
    print(f"- Duplicados eliminados de documentos sin usar: {purgados_con_utilizado + purgados_sin_usar}")
    print(f"- Archivos duplicados retirados de Drive: {len(set(files_drive_a_borrar))}")

if __name__ == "__main__":
    purgar_duplicados()