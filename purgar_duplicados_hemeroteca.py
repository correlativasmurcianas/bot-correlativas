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


def obtener_info_archivo_drive(file_id: str) -> dict:
    if not file_id:
        return {}
    try:
        return drive_svc.files().get(
            fileId=file_id, fields="id, name, md5Checksum, size, trashed", supportsAllDrives=True
        ).execute()
    except Exception:
        return {}


def main():
    print("==================================================================")
    print("  PURGA CRIPTOGRÁFICA Y DE ESTADO EN HEMEROTECA (MD5 + FECHA/COF)")
    print("==================================================================")

    meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    sheet_id_hemeroteca = None
    for s in meta.get("sheets", []):
        if s["properties"]["title"] == "Hemeroteca":
            sheet_id_hemeroteca = s["properties"]["sheetId"]
            break

    data = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Hemeroteca'!A1:J").execute().get("values", [])
    if len(data) <= 1:
        print("Hemeroteca vacía.")
        return

    items_por_md5 = {}
    items_por_clave_canonica = {}

    print(f"-> Analizando {len(data) - 1} filas en Hemeroteca...")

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

        # Nombre base sin el prefijo incremental: '7-20-3-1989.pdf' -> '20-3-1989.pdf'
        base_sin_prefijo = re.sub(r"^\d+-", "", archivo)

        info_dr = obtener_info_archivo_drive(fid) if fid else {}
        md5 = info_dr.get("md5Checksum") or ""
        tam = int(info_dr.get("size") or 0)

        item = {
            "fila": idx,
            "archivo": archivo,
            "base_archivo": base_sin_prefijo,
            "fecha": fecha_n,
            "periodico": r[2] if len(r) > 2 else "",
            "cofradia": r[3] if len(r) > 3 else "",
            "estado": estado,
            "es_utilizado": any(x in estado for x in ("UTILIZADO", "USADO", "PUBLICADO")),
            "file_id": fid,
            "md5": md5,
            "bytes": tam,
            "nota": float(str(r[6]).replace(",", ".")) if len(r) > 6 and str(r[6]).replace(".", "", 1).isdigit() else 0.0,
        }

        # Agrupación 1: Por huella MD5 idéntica (archivo 100% duplicado en Drive)
        if md5:
            items_por_md5.setdefault(md5, []).append(item)

        # Agrupación 2: Por ejemplar canónico (mismo periódico, misma fecha y misma cofradía)
        clave_canonica = f"{per_n}_{fecha_n}_{cof_n}"
        items_por_clave_canonica.setdefault(clave_canonica, []).append(item)

    filas_a_eliminar = set()
    files_drive_a_borrar = set()

    # --- PASO 1: PURGA POR MD5 (Archivos idénticos bit a bit en Drive) ---
    for md5, clones in items_por_md5.items():
        if len(clones) <= 1:
            continue
        print(f"\n🔐 DUPLICADO EXACTO EN DRIVE (MD5: {md5[:10]}... | {len(clones)} copias):")
        hay_usado = any(c["es_utilizado"] for c in clones)
        if hay_usado:
            conservado = [c for c in clones if c["es_utilizado"]][0]
        else:
            clones.sort(key=lambda x: (x["nota"], -x["fila"]), reverse=True)
            conservado = clones[0]

        print(f"   ✓ CONSERVAR: Fila {conservado['fila']} ({conservado['archivo']} - {conservado['estado']})")
        for c in clones:
            if c["fila"] != conservado["fila"]:
                print(f"   🗑️ PURGAR CLON: Fila {c['fila']} ({c['archivo']} - {c['estado']})")
                filas_a_eliminar.add(c["fila"])
                if c["file_id"] and c["file_id"] != conservado["file_id"]:
                    files_drive_a_borrar.add(c["file_id"])

    # --- PASO 2: PURGA POR CLAVE CANÓNICA (Mismo periódico, fecha y cofradía) ---
    for clave, lista in items_por_clave_canonica.items():
        vivos = [it for it in lista if it["fila"] not in filas_a_eliminar]
        if len(vivos) <= 1:
            continue

        # Si comparten base de nombre o fecha exacta
        print(f"\n📰 DUPLICADO DE EJEMPLAR [{clave}] ({len(vivos)} filas activas):")
        hay_usado = any(v["es_utilizado"] for v in vivos)
        if hay_usado:
            conservado = [v for v in vivos if v["es_utilizado"]][0]
            for v in vivos:
                if v["fila"] != conservado["fila"] and not v["es_utilizado"]:
                    print(f"   🗑️ PURGAR (Ya fue utilizado en fila {conservado['fila']}): Fila {v['fila']} ({v['archivo']})")
                    filas_a_eliminar.add(v["fila"])
                    if v["file_id"] and v["file_id"] != conservado["file_id"]:
                        files_drive_a_borrar.add(v["file_id"])
        else:
            # Todos están SIN USAR: nos quedamos con el que tenga mayor tamaño en bytes o mejor nota
            vivos.sort(key=lambda x: (x["bytes"], x["nota"]), reverse=True)
            conservado = vivos[0]
            for v in vivos[1:]:
                # Si el nombre difiere solo por el prefijo 1-, 7-, 9-
                if v["base_archivo"] == conservado["base_archivo"]:
                    print(f"   🗑️ PURGAR CLON SIN USAR ({v['archivo']}): Conservando fila {conservado['fila']} ({conservado['archivo']})")
                    filas_a_eliminar.add(v["fila"])
                    if v["file_id"] and v["file_id"] != conservado["file_id"]:
                        files_drive_a_borrar.add(v["file_id"])

    # 1. Enviar a papelera de Drive los archivos clonados
    if files_drive_a_borrar:
        print(f"\n📦 Enviando {len(files_drive_a_borrar)} archivos duplicados a la papelera de Drive...")
        for fid in files_drive_a_borrar:
            try:
                drive_svc.files().update(fileId=fid, body={"trashed": True}, supportsAllDrives=True).execute()
                print(f"   ✓ File {fid} movido a papelera.")
            except Exception as e:
                if DRIVE_UPLOAD_URL:
                    try:
                        requests.post(DRIVE_UPLOAD_URL, json={"accion": "eliminar_archivo", "fileId": fid}, timeout=10)
                    except Exception:
                        pass

    # 2. Eliminar filas en Google Sheets de abajo hacia arriba
    if filas_a_eliminar and sheet_id_hemeroteca is not None:
        filas_ord = sorted(filas_a_eliminar, reverse=True)
        print(f"\n📑 Eliminando {len(filas_ord)} filas clonadas en Hemeroteca...")
        reqs = [{
            "deleteDimension": {
                "range": {
                    "sheetId": sheet_id_hemeroteca,
                    "dimension": "ROWS",
                    "startIndex": f - 1,
                    "endIndex": f,
                }
            }
        } for f in filas_ord]

        for i in range(0, len(reqs), 50):
            sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": reqs[i:i + 50]}).execute()
        print("✓ Hemeroteca desduplicada y limpia.")

    print(f"\n=== FIN DE LA PURGA ===")
    print(f"- Filas duplicadas eliminadas en Sheets: {len(filas_a_eliminar)}")
    print(f"- Archivos duplicados enviados a papelera en Drive: {len(files_drive_a_borrar)}")


if __name__ == "__main__":
    main()