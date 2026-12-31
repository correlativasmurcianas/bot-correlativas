import base64
import gzip
import hashlib
import html
import io
import json
import os
import re
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pymupdf
import pytesseract
import requests
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload
from PIL import Image, ImageOps

from herramientas_respaldo import ocr_rapidocr_imagen

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()

TERMINO_RAW = os.environ.get("NOMBRE_BUSCAR", "").strip()
ALCANCE = os.environ.get("ALCANCE_BUSQUEDA", "sheets_y_drive_vacios").strip().lower()
COFRADIA_FILTRO = os.environ.get("COFRADIA_FILTRO", "").strip()
USAR_OCR = os.environ.get("USAR_OCR", "true").strip().lower() in ("1", "true", "si", "sí")
MAX_SEGUNDOS = max(120, int(os.environ.get("MAX_SEGUNDOS_BUSQUEDA", "720") or 720))

TAB_RESULTADOS = "Buscador_Resultados"
TAB_RAG_ESTADO = "RAG_Estado"
CACHE_OCR_NOMBRE = "cache_ocr_buscador.json.gz"
OUT_DIR = os.path.join(os.getcwd(), "out_busqueda")

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))


def _norm(txt: str) -> str:
    dehyph = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", str(txt or ""))
    return "".join(c for c in unicodedata.normalize("NFD", dehyph) if unicodedata.category(c) != "Mn").lower().strip()


def _extraer_drive_id(txt: str) -> str:
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", str(txt or "")) or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", str(txt or ""))
    return m.group(1) if m else (txt.strip() if re.match(r"^[a-zA-Z0-9_-]{15,}$", str(txt or "").strip()) else "")


def _sheets_exec(req):
    for intento in range(4):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 3:
                time.sleep(10 * (intento + 1))
                continue
            raise


def _leer_rango(sheets_svc, rango: str) -> list[list]:
    try:
        return _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=rango)).get("values", [])
    except Exception:
        return []


def _cel(row: list, idx: int) -> str:
    return str(row[idx]).strip() if 0 <= idx < len(row) and row[idx] is not None else ""


def _compilar_patrones(termino_raw: str) -> list[tuple[str, re.Pattern]]:
    partes = [p.strip() for p in re.split(r"[,;|]+", termino_raw) if p.strip()]
    pats = []
    for p in partes:
        pn = re.sub(r"\s+", " ", _norm(p))
        if not pn:
            continue
        rx_s = r"\b" + r"\s+".join(re.escape(w) for w in pn.split()) + r"\b"
        pats.append((p, re.compile(rx_s, re.I)))
    return pats


def _buscar_fragmentos(texto: str, patrones: list[tuple[str, re.Pattern]], radio: int = 180) -> list[str]:
    if not texto or not patrones:
        return []
    raw_limpio = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", str(texto))
    norm_txt = _norm(raw_limpio)
    hits = []
    for _, rx in patrones:
        for m in rx.finditer(norm_txt):
            ini = max(0, m.start() - radio)
            fin = min(len(raw_limpio), m.end() + radio)
            frag = re.sub(r"\s+", " ", raw_limpio[ini:fin]).strip()
            if frag and frag not in hits:
                hits.append(f"...{frag}...")
            if len(hits) >= 3:
                return hits
    return hits


def _descargar_drive_bytes(drive_svc, fid: str) -> bytes:
    if not fid:
        return b""
    try:
        with io.BytesIO() as fh:
            dl = MediaIoBaseDownload(fh, drive_svc.files().get_media(fileId=fid, supportsAllDrives=True))
            done = False
            while not done:
                _, done = dl.next_chunk()
            return fh.getvalue()
    except Exception:
        return b""


def _descargar_lote_paralelo(drive_svc, creds, fids: list[str]) -> dict[str, bytes]:
    out = {}
    if not fids:
        return out
    try:
        if not creds.valid or not creds.token:
            creds.refresh(GoogleAuthRequest())
        token = creds.token
    except Exception:
        token = ""

    if token and len(fids) > 1:
        headers = {"Authorization": f"Bearer {token}"}

        def _dl(fid: str):
            r = requests.get(f"https://www.googleapis.com/drive/v3/files/{fid}?alt=media&supportsAllDrives=true", headers=headers, timeout=24)
            return (fid, r.content) if (r.status_code == 200 and len(r.content) > 400) else (fid, b"")

        with ThreadPoolExecutor(max_workers=4) as ex:
            for fut in as_completed([ex.submit(_dl, fid) for fid in fids]):
                try:
                    fid, data = fut.result()
                    if data:
                        out[fid] = data
                except Exception as e:
                    print(f"   [buscador_archivos L156] {type(e).__name__}: {str(e)[:60]}")

    for fid in fids:
        if fid not in out:
            b = _descargar_drive_bytes(drive_svc, fid)
            if b:
                out[fid] = b
    return out


def _ocr_pagina_img_bytes(img_bytes: bytes) -> str:
    texto_tesseract = ""
    try:
        with Image.open(io.BytesIO(img_bytes)) as raw_im:
            im = ImageOps.exif_transpose(raw_im).convert("L")
        try:
            if max(im.size) > 2000:
                im.thumbnail((2000, 2000), Image.Resampling.LANCZOS)
            texto_tesseract = (pytesseract.image_to_string(im, lang="spa", config="--psm 6") or "").strip()
        finally:
            im.close()
    except Exception:
        texto_tesseract = ""
    if texto_tesseract:
        return texto_tesseract
    return ocr_rapidocr_imagen(img_bytes)


def _extraer_texto_pdf_o_imagen(raw: bytes, ubicacion: str = "", usar_ocr: bool = True) -> dict[str, str]:
    """Devuelve {num_pagina_str: texto}. Prioriza página de ubicacion y tope de 8 págs OCR por PDF."""
    if not raw or len(raw) < 400:
        return {}
    pags_txt = {}
    if raw.startswith(b"%PDF-"):
        imgs_para_ocr = []
        mp = re.search(r"P[aá]g\.?\s*(\d+)", str(ubicacion or ""), re.I)
        pag_pref = max(1, int(mp.group(1))) if mp else 0
        try:
            doc = pymupdf.open(stream=raw, filetype="pdf")
            try:
                indices = list(range(min(len(doc), 25)))
                if pag_pref and (pag_pref - 1) in indices:
                    indices.remove(pag_pref - 1)
                    indices.insert(0, pag_pref - 1)
                for i in indices:
                    t = (doc[i].get_text("text") or "").strip()
                    if len(t) >= 120:
                        pags_txt[str(i + 1)] = t
                    elif usar_ocr and len(imgs_para_ocr) < 8:
                        try:
                            pix = doc[i].get_pixmap(dpi=155, alpha=False)
                            imgs_para_ocr.append((str(i + 1), pix.tobytes("jpeg")))
                        except Exception as e:
                            print(f"   [buscador_archivos L209] {type(e).__name__}: {str(e)[:60]}")
            finally:
                doc.close()
        except Exception as e:
            print(f"   [buscador_archivos L213] {type(e).__name__}: {str(e)[:60]}")
        if imgs_para_ocr:
            with ThreadPoolExecutor(max_workers=2) as ex:
                futs = {ex.submit(_ocr_pagina_img_bytes, jb): pnum for pnum, jb in imgs_para_ocr}
                for fut in as_completed(futs):
                    pnum = futs[fut]
                    try:
                        t_ocr = fut.result()
                        if t_ocr:
                            pags_txt[pnum] = t_ocr
                    except Exception as e:
                        print(f"   [buscador_archivos L224] {type(e).__name__}: {str(e)[:60]}")
    elif usar_ocr:
        t = _ocr_pagina_img_bytes(raw)
        if t:
            pags_txt["1"] = t
    return pags_txt


def _leer_estado_rag(sheets_svc) -> dict[str, str]:
    try:
        rows = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_RAG_ESTADO}'!A2:C",
        ).execute().get("values", [])
    except Exception:
        return {}
    estado: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, list) or len(row) < 2:
            continue
        clave, valor = str(row[0]).strip(), str(row[1]).strip()
        if clave and valor:
            estado[clave] = valor
    return estado


def _guardar_estado_rag(sheets_svc, clave: str, valor: str) -> None:
    if not sheets_svc or not clave or not valor:
        return
    try:
        meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
        tabs = {str(s["properties"]["title"]) for s in meta.get("sheets", [])}
        if TAB_RAG_ESTADO not in tabs:
            sheets_svc.spreadsheets().batchUpdate(
                spreadsheetId=SHEET_ID,
                body={"requests": [{"addSheet": {"properties": {"title": TAB_RAG_ESTADO}}}]},
            ).execute()
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_RAG_ESTADO}'!A1:C1",
                valueInputOption="RAW",
                body={"values": [["Clave", "Valor", "Actualizado"]]},
            ).execute()
        rows = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_RAG_ESTADO}'!A2:C",
        ).execute().get("values", [])
        fila = None
        for idx, row in enumerate(rows, start=2):
            if isinstance(row, list) and row and str(row[0]).strip() == clave:
                fila = idx
                break
        ahora = datetime.now(TZ_ES).strftime("%Y-%m-%d %H:%M:%S")
        vals = [[clave, valor, ahora]]
        if fila is not None:
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_RAG_ESTADO}'!A{fila}:C{fila}",
                valueInputOption="RAW",
                body={"values": vals},
            ).execute()
        else:
            sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_RAG_ESTADO}'!A:C",
                valueInputOption="RAW",
                body={"values": vals},
            ).execute()
    except Exception as e:
        print(f"   [buscador_archivos L293] {type(e).__name__}: {str(e)[:60]}")


def _buscar_drive_personal_archivo(nombre: str) -> list[str]:
    if not DRIVE_UPLOAD_URL or not nombre:
        return []
    pay = {"accion": "buscar_archivo_drive_personal", "nombre": nombre}
    if WEBAPP_SECRET:
        pay["secret"] = WEBAPP_SECRET
    try:
        r = requests.post(DRIVE_UPLOAD_URL, json=pay, allow_redirects=False, timeout=18)
        texto = ""
        if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
            recho = requests.get(r.headers["Location"], timeout=18)
            if recho.status_code == 200:
                texto = recho.text.strip()
        elif r.status_code == 200:
            texto = r.text.strip()
        if not texto.startswith("{"):
            return []
        data: object = json.loads(texto)
        if not isinstance(data, dict):
            return []
        files = data.get("files")
        if not isinstance(files, list):
            return []
        ids: list[str] = []
        for item in files:
            if not isinstance(item, dict):
                continue
            fid = str(item.get("id") or "").strip()
            if fid and fid not in ids:
                ids.append(fid)
        return ids
    except Exception:
        return []


def _descargar_publico_drive(fid: str) -> bytes:
    if not fid:
        return b""
    try:
        r = requests.get(
            "https://drive.usercontent.google.com/download",
            params={"id": fid, "export": "download", "confirm": "t"},
            timeout=50,
        )
        if r.status_code != 200 or len(r.content) < 100:
            return b""
        if "text/html" in str(r.headers.get("Content-Type") or "").lower():
            return b""
        return r.content
    except Exception:
        return b""


def _cargar_cache_ocr_drive(drive_svc, sheets_svc=None) -> tuple[dict, str]:
    estado = _leer_estado_rag(sheets_svc) if sheets_svc is not None else {}
    candidatos: list[str] = []
    fid_est = estado.get("cache_ocr_file_id", "").strip()
    if fid_est:
        candidatos.append(fid_est)
    try:
        res = drive_svc.files().list(
            q=f"name = '{CACHE_OCR_NOMBRE}' and trashed = false",
            orderBy="modifiedTime desc", pageSize=2, fields="files(id)",
            includeItemsFromAllDrives=True, supportsAllDrives=True,
        ).execute()
        for item in res.get("files") or []:
            fid_api = str(item.get("id") or "").strip()
            if fid_api and fid_api not in candidatos:
                candidatos.append(fid_api)
    except Exception as e:
        print(f"   [buscador_archivos L366] {type(e).__name__}: {str(e)[:60]}")
    for fid_apps in _buscar_drive_personal_archivo(CACHE_OCR_NOMBRE):
        if fid_apps not in candidatos:
            candidatos.append(fid_apps)
    for fid in candidatos[:8]:
        raw = _descargar_drive_bytes(drive_svc, fid)
        if not raw:
            raw = _descargar_publico_drive(fid)
        if not raw:
            continue
        try:
            data = json.loads(gzip.decompress(raw).decode("utf-8"))
        except Exception:
            continue
        if isinstance(data, dict):
            if sheets_svc is not None and fid != fid_est:
                _guardar_estado_rag(sheets_svc, "cache_ocr_file_id", fid)
            return data, fid
    return {}, fid_est


def _guardar_cache_ocr_drive(cache_ocr: dict, old_fid: str, sheets_svc=None) -> str:
    if not DRIVE_UPLOAD_URL or not cache_ocr:
        return old_fid
    try:
        gz = gzip.compress(json.dumps(cache_ocr, ensure_ascii=False).encode("utf-8"))
        pay = {
            "folderId": "PUBLICACIONES",
            "fileName": CACHE_OCR_NOMBRE,
            "mimeType": "application/gzip",
            "fileBase64": base64.b64encode(gz).decode("utf-8"),
        }
        if WEBAPP_SECRET:
            pay["secret"] = WEBAPP_SECRET
        r = requests.post(DRIVE_UPLOAD_URL, json=pay, timeout=45)
        if r.status_code == 200 and r.text.strip().startswith("{"):
            data: object = json.loads(r.text)
            new_id = str(data.get("id") or "").strip() if isinstance(data, dict) else ""
            if new_id:
                if old_fid and old_fid != new_id:
                    del_p = {"accion": "eliminar_archivo", "fileId": old_fid}
                    if WEBAPP_SECRET:
                        del_p["secret"] = WEBAPP_SECRET
                    try:
                        requests.post(DRIVE_UPLOAD_URL, json=del_p, timeout=20)
                    except Exception as e:
                        print(f"   [buscador_archivos L412] {type(e).__name__}: {str(e)[:60]}")
                if sheets_svc is not None:
                    _guardar_estado_rag(sheets_svc, "cache_ocr_file_id", new_id)
                return new_id
    except Exception as e:
        print(f"   [buscador_archivos L417] {type(e).__name__}: {str(e)[:60]}")
    return old_fid


def _buscar_en_sheets(sheets_svc, patrones: list, cof_filtro_norm: str) -> tuple[list[dict], list[dict]]:
    resultados, sin_transcripcion, vistos_res = [], [], set()

    rows_h = _leer_rango(sheets_svc, "'Hemeroteca'!A1:M")
    if len(rows_h) > 1:
        for i, r in enumerate(rows_h[1:], start=2):
            arch = _cel(r, 0)
            if not arch:
                continue
            cof = _cel(r, 3)
            if cof_filtro_norm and cof_filtro_norm not in _norm(cof):
                continue
            fecha, per, res, ane, url, ubic, lit = _cel(r, 1), _cel(r, 2), _cel(r, 4), _cel(r, 5), _cel(r, 9), _cel(r, 10), _cel(r, 11)
            todo = "\n".join(filter(None, [arch, fecha, per, cof, res, ane, ubic, lit]))
            frags = _buscar_fragmentos(todo, patrones)
            if frags:
                k = ("Hemeroteca", arch, cof)
                if k not in vistos_res:
                    vistos_res.add(k)
                    resultados.append({
                        "origen": f"Hemeroteca (Fila {i})", "archivo": arch, "fecha": fecha,
                        "cofradia": cof, "periodico": per, "pagina": ubic or "-",
                        "fragmento": " | ".join(frags), "drive_url": url,
                    })
            elif len(lit) < 80 and url:
                fid = _extraer_drive_id(url)
                if fid:
                    sin_transcripcion.append({
                        "fid": fid, "archivo": arch, "fecha": fecha,
                        "cofradia": cof, "periodico": per, "ubicacion": ubic, "drive_url": url,
                    })

    for i, r in enumerate(_leer_rango(sheets_svc, "'Libro_Paginas'!A2:W"), start=2):
        eid = _cel(r, 0)
        if not eid:
            continue
        cof = _cel(r, 2)
        if cof_filtro_norm and cof_filtro_norm not in _norm(cof):
            continue
        tit, txt, cit, dk, per, arch, url = _cel(r, 7), _cel(r, 8), _cel(r, 9), _cel(r, 10), _cel(r, 13), _cel(r, 14), _cel(r, 16)
        frags = _buscar_fragmentos("\n".join([tit, txt, cit, dk, arch]), patrones)
        if frags:
            resultados.append({
                "origen": f"Libro_Paginas (Fila {i})", "archivo": arch or eid, "fecha": _cel(r, 5),
                "cofradia": cof, "periodico": per, "pagina": _cel(r, 15) or "-",
                "fragmento": " | ".join(frags), "drive_url": url,
            })

    for i, r in enumerate(_leer_rango(sheets_svc, "'Libro_Fotos'!A2:N"), start=2):
        if not _cel(r, 0):
            continue
        cof = _cel(r, 4)
        if cof_filtro_norm and cof_filtro_norm not in _norm(cof):
            continue
        frags = _buscar_fragmentos(" ".join([_cel(r, 2), _cel(r, 5), _cel(r, 6), _cel(r, 7), _cel(r, 10)]), patrones)
        if frags:
            resultados.append({
                "origen": f"Libro_Fotos (Fila {i})", "archivo": _cel(r, 2), "fecha": _cel(r, 6),
                "cofradia": cof, "periodico": _cel(r, 7), "pagina": "Foto",
                "fragmento": " | ".join(frags), "drive_url": _cel(r, 3),
            })

    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    titulos_tabs = {s["properties"]["title"] for s in meta.get("sheets", [])}
    for tab in (
        "Programadas_IG",
        "Salzillo_Documentos",
        "Salzillo_Propiedades",
        "Salzillo_Obras_Contratos",
        "Salzillo_Biografias_Entorno",
        "Salzillo_Obras_Catalogo",
        "Salzillo_Libro_Capitulos",
    ):
        if tab not in titulos_tabs:
            continue
        for i, r in enumerate(_leer_rango(sheets_svc, f"'{tab}'!A2:S"), start=2):
            todo = " | ".join(str(x) for x in r if x)
            if cof_filtro_norm and cof_filtro_norm not in _norm(todo):
                continue
            frags = _buscar_fragmentos(todo, patrones)
            if frags:
                url_m = next((str(x) for x in r if str(x).startswith("http")), "")
                resultados.append({
                    "origen": f"{tab} (Fila {i})", "archivo": _cel(r, 3) if tab == "Salzillo_Documentos" else (_cel(r, 0) or _cel(r, 1)),
                    "fecha": _cel(r, 2) or _cel(r, 1), "cofradia": _cel(r, 1) or "Estudio",
                    "periodico": tab, "pagina": "-", "fragmento": " | ".join(frags), "drive_url": url_m,
                })

    return resultados, sin_transcripcion


def _listar_drive_recursivo(drive_svc, root_fid: str, max_files: int = 450) -> list[dict]:
    excl_pref = ("lamina_", "rec_", "libro_cap_", "cubierta_", "dossier_", "mosaico", "cover", "cache_ocr_", "obra_salzillo_")
    archivos, cola, vistas = [], [root_fid], {root_fid}
    while cola and len(archivos) < max_files:
        cur = cola.pop(0)
        pt = None
        while len(archivos) < max_files:
            res = drive_svc.files().list(
                q=f"'{cur}' in parents and trashed = false", pageSize=100, pageToken=pt,
                fields="nextPageToken, files(id, name, mimeType)", includeItemsFromAllDrives=True, supportsAllDrives=True,
            ).execute()
            for f in res.get("files", []):
                fid, nom, mime = str(f.get("id") or ""), str(f.get("name") or ""), str(f.get("mimeType") or "").lower()
                nl = nom.lower()
                if not fid:
                    continue
                if mime == "application/vnd.google-apps.folder":
                    if fid not in vistas:
                        vistas.add(fid)
                        cola.append(fid)
                    continue
                if any(nl.startswith(p) for p in excl_pref):
                    continue
                if "pdf" in mime or "image" in mime or nl.endswith((".pdf", ".jpg", ".jpeg", ".png")):
                    archivos.append({"fid": fid, "archivo": nom, "fecha": "-", "cofradia": "-", "periodico": "Drive", "ubicacion": "", "drive_url": f"https://drive.google.com/file/d/{fid}/view"})
                if len(archivos) >= max_files:
                    break
            pt = res.get("nextPageToken")
            if not pt:
                break
    return archivos


def _guardar_reportes_y_sheet(sheets_svc, termino: str, resultados: list[dict]) -> str:
    os.makedirs(OUT_DIR, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "_", _norm(termino)).strip("_")[:35] or "consulta"
    ahora_es = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")

    rows_html = "".join(
        f"<tr><td>{html.escape(r['origen'])}</td><td><strong>{html.escape(r['archivo'])}</strong></td>"
        f"<td>{html.escape(r['fecha'])}</td><td>{html.escape(r['cofradia'])}</td><td>Pág. {html.escape(r['pagina'])}</td>"
        f"<td>{html.escape(r['fragmento'])}</td>"
        f"<td>{('<a target=_blank href=' + html.escape(r['drive_url']) + '>Abrir</a>') if r['drive_url'] else '-'}</td></tr>"
        for r in resultados
    )
    html_doc = (
        f"<!doctype html><html lang='es'><head><meta charset='utf-8'><title>Búsqueda: {html.escape(termino)}</title>"
        "<style>body{font-family:Georgia,serif;background:#faf7f2;color:#1a1817;padding:24px}h1{color:#6a1b1a}"
        "table{width:100%;border-collapse:collapse;background:#fff;font-size:13px}th{background:#6a1b1a;color:#fff;padding:8px;text-align:left}"
        "td{padding:8px;border-bottom:1px solid #dfd3bf;vertical-align:top}a{color:#6a1b1a;font-weight:bold}</style></head><body>"
        f"<h1>Resultados para: «{html.escape(termino)}»</h1>"
        f"<p>Total coincidencias: <strong>{len(resultados)}</strong> · Alcance: <code>{html.escape(ALCANCE)}</code> · {ahora_es}</p>"
        f"<table><thead><tr><th>Origen</th><th>Archivo</th><th>Fecha</th><th>Cofradía</th><th>Pág.</th><th>Fragmento</th><th>Drive</th></tr></thead><tbody>"
        f"{rows_html or '<tr><td colspan=7>Sin coincidencias.</td></tr>'}</tbody></table></body></html>"
    )
    with open(os.path.join(OUT_DIR, f"BUSQUEDA_{slug}.html"), "w", encoding="utf-8") as fh:
        fh.write(html_doc)

    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    tabs = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if TAB_RESULTADOS not in tabs:
        _sheets_exec(sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": TAB_RESULTADOS}}}]}))
        _sheets_exec(sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{TAB_RESULTADOS}'!A1", valueInputOption="RAW",
            body={"values": [["Fecha_Busqueda", "Termino", "Origen", "Archivo", "Fecha_Doc", "Cofradia", "Pagina", "Fragmento", "Drive_Url"]]},
        ))
    if resultados:
        filas = [[ahora_es, termino, r["origen"], r["archivo"], r["fecha"], r["cofradia"], r["pagina"], r["fragmento"][:480], r["drive_url"]] for r in resultados[:150]]
        _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_RESULTADOS}'!A:I", valueInputOption="RAW", body={"values": filas}))

    if DRIVE_UPLOAD_URL:
        try:
            pay = {"folderId": "PUBLICACIONES", "fileName": f"BUSQUEDA_{slug}_{hashlib.md5(ahora_es.encode()).hexdigest()[:5]}.html", "mimeType": "text/html", "fileBase64": base64.b64encode(html_doc.encode("utf-8")).decode("utf-8")}
            if WEBAPP_SECRET:
                pay["secret"] = WEBAPP_SECRET
            rp = requests.post(DRIVE_UPLOAD_URL, json=pay, timeout=35)
            if rp.status_code == 200 and rp.text.strip().startswith("{"):
                return str(rp.json().get("url") or "")
        except Exception as e:
            print(f"   [buscador_archivos L591] {type(e).__name__}: {str(e)[:60]}")
    return ""


def main() -> int:
    t0 = time.time()
    if not TERMINO_RAW:
        print("❌ Debes escribir un nombre o término en 'nombre_buscar'.")
        return 1

    patrones = _compilar_patrones(TERMINO_RAW)
    cof_norm = _norm(COFRADIA_FILTRO)
    print("==========================================================")
    print(f"  BUSCADOR DE NOMBRES EN ARCHIVO: «{TERMINO_RAW}»")
    print(f"  Alcance: {ALCANCE} | OCR: {USAR_OCR} | Cofradía: {COFRADIA_FILTRO or 'Todas'}")
    print("==========================================================")

    sa_json = json.loads(SA_KEY_RAW)
    creds = service_account.Credentials.from_service_account_info(
        sa_json, scopes=["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.readonly"],
    )
    sheets_svc = build("sheets", "v4", credentials=creds)
    drive_svc = build("drive", "v3", credentials=creds)

    resultados, sin_trans = _buscar_en_sheets(sheets_svc, patrones, cof_norm)
    print(f"   ✓ Fase 1 (Google Sheets): {len(resultados)} coincidencia(s) | {len(sin_trans)} archivo(s) de Hemeroteca sin transcripción.")

    cands_drive = []
    if ALCANCE == "sheets_y_drive_vacios":
        cands_drive = sin_trans
    elif ALCANCE == "drive_completo_profundo" and DRIVE_FOLDER_ID:
        vistos_f = {x["fid"] for x in sin_trans}
        cands_drive = list(sin_trans)
        for item_d in _listar_drive_recursivo(drive_svc, DRIVE_FOLDER_ID, max_files=400):
            if item_d["fid"] not in vistos_f:
                cands_drive.append(item_d)
                vistos_f.add(item_d["fid"])

    cola_unicos, vistos_ids = [], set()
    for it in cands_drive:
        if it["fid"] not in vistos_ids:
            vistos_ids.add(it["fid"])
            cola_unicos.append(it)

    cache_ocr, cache_fid = _cargar_cache_ocr_drive(drive_svc, sheets_svc) if cola_unicos else ({}, "")
    if cache_ocr:
        print(f"   ⚡ Caché OCR cargada desde Drive ({len(cache_ocr)} archivo(s) instantáneos).")

    pendientes_descarga = []
    for it in cola_unicos:
        ent_c = cache_ocr.get(it["fid"])
        if ent_c and isinstance(ent_c, dict):
            for num_p, txt_p in ent_c.items():
                frags = _buscar_fragmentos(txt_p, patrones)
                if frags:
                    resultados.append({"origen": f"Drive caché (pág. {num_p})", "archivo": it["archivo"], "fecha": it["fecha"], "cofradia": it["cofradia"], "periodico": it["periodico"], "pagina": str(num_p), "fragmento": " | ".join(frags), "drive_url": it["drive_url"]})
                    print(f"   ★ HALLADO (caché): {it['archivo']} (pág. {num_p}) -> {it['drive_url']}")
        else:
            pendientes_descarga.append(it)

    escaneados, cache_modificada = 0, False
    total_pend = len(pendientes_descarga)
    for ini in range(0, total_pend, 16):
        if (time.time() - t0) > (MAX_SEGUNDOS - 50):
            print(f"   ⏳ Tope de tiempo alcanzado en {escaneados}/{total_pend} nuevos (la caché guardará lo procesado).")
            break
        lote = pendientes_descarga[ini:ini + 16]
        bytes_map = _descargar_lote_paralelo(drive_svc, creds, [x["fid"] for x in lote])
        for it in lote:
            if (time.time() - t0) > (MAX_SEGUNDOS - 45):
                break
            raw = bytes_map.get(it["fid"])
            if not raw:
                continue
            escaneados += 1
            pags_txt = _extraer_texto_pdf_o_imagen(raw, ubicacion=it.get("ubicacion") or "", usar_ocr=USAR_OCR)
            if pags_txt:
                cache_ocr[it["fid"]] = {k: v[:12000] for k, v in pags_txt.items()}
                cache_modificada = True
            for num_p, txt_p in pags_txt.items():
                frags = _buscar_fragmentos(txt_p, patrones)
                if frags:
                    resultados.append({"origen": f"Drive (PDF/OCR pág. {num_p})", "archivo": it["archivo"], "fecha": it["fecha"], "cofradia": it["cofradia"], "periodico": it["periodico"], "pagina": str(num_p), "fragmento": " | ".join(frags), "drive_url": it["drive_url"]})
                    print(f"   ★ HALLADO en Drive: {it['archivo']} (pág. {num_p}) -> {it['drive_url']}")
            if escaneados % 10 == 0 or escaneados == total_pend:
                print(f"   🔎 Progreso Drive: {escaneados}/{total_pend} ({int(time.time() - t0)}s) | Hallazgos totales: {len(resultados)}")
            if cache_modificada and escaneados % 80 == 0:
                cache_fid = _guardar_cache_ocr_drive(cache_ocr, cache_fid, sheets_svc)
                cache_modificada = False
                print(f"   💾 Guardado intermedio de caché OCR ({len(cache_ocr)} archivos).")

    if cache_modificada:
        _guardar_cache_ocr_drive(cache_ocr, cache_fid, sheets_svc)
        print(f"   💾 Caché OCR actualizada en Drive ({len(cache_ocr)} archivo(s) indexados para búsquedas de 3s).")

    print("\n==================== RESUMEN DE COINCIDENCIAS ====================")
    for idx, r in enumerate(resultados, start=1):
        print(f"{idx:02d}. [{r['origen']}] {r['archivo']} ({r['fecha']} · {r['cofradia']} · Pág. {r['pagina']})")
        print(f"    {r['fragmento']}")
        if r["drive_url"]:
            print(f"    🔗 {r['drive_url']}")

    url_html = _guardar_reportes_y_sheet(sheets_svc, TERMINO_RAW, resultados)
    print(f"\n[FIN BUSCADOR] Total: {len(resultados)} hallazgo(s) | Escaneados nuevos: {escaneados} | Tiempo: {int(time.time() - t0)}s")
    if url_html:
        print(f"🌐 Informe HTML en Drive: {url_html}")
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
