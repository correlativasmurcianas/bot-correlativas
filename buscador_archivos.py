import base64
import hashlib
import html
import io
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pymupdf
import pytesseract
import requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload
from PIL import Image, ImageOps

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
    if not partes:
        return []
    pats = []
    for p in partes:
        pn = re.sub(r"\s+", " ", _norm(p))
        if not pn:
            continue
        # Permite espacios o saltos de línea flexibles entre palabras del nombre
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


def _extraer_texto_pdf_o_imagen(raw: bytes, usar_ocr: bool = True) -> list[tuple[int, str]]:
    """Devuelve lista de (num_pagina, texto) para PDF o imagen."""
    if not raw or len(raw) < 400:
        return []
    paginas_txt = []
    if raw.startswith(b"%PDF-"):
        try:
            doc = pymupdf.open(stream=raw, filetype="pdf")
            try:
                for i in range(min(len(doc), 30)):
                    t = (doc[i].get_text("text") or "").strip()
                    if len(t) < 120 and usar_ocr:
                        try:
                            pix = doc[i].get_pixmap(dpi=165, alpha=False)
                            im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                            try:
                                t = (pytesseract.image_to_string(im, lang="spa", config="--psm 6") or "").strip()
                            finally:
                                im.close()
                        except Exception:
                            pass
                    if t:
                        paginas_txt.append((i + 1, t))
            finally:
                doc.close()
        except Exception:
            pass
    elif usar_ocr:
        try:
            with Image.open(io.BytesIO(raw)) as raw_im:
                im = ImageOps.exif_transpose(raw_im).convert("L")
            try:
                if max(im.size) > 2200:
                    im.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
                t = (pytesseract.image_to_string(im, lang="spa", config="--psm 6") or "").strip()
                if t:
                    paginas_txt.append((1, t))
            finally:
                im.close()
        except Exception:
            pass
    return paginas_txt


def _buscar_en_sheets(sheets_svc, patrones: list, cof_filtro_norm: str) -> tuple[list[dict], list[dict]]:
    """Busca en todas las pestañas de archivo y devuelve (resultados, candidatos_drive_sin_transcripcion)."""
    resultados = []
    sin_transcripcion = []
    vistos_res = set()

    # 1) Hemeroteca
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
                        "cofradia": cof, "periodico": per, "drive_url": url,
                    })

    # 2) Libro_Paginas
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

    # 3) Libro_Fotos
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

    # 4) Programadas_IG y pestañas Salzillo si existen
    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    titulos_tabs = {s["properties"]["title"] for s in meta.get("sheets", [])}
    for tab in ("Programadas_IG", "Documentos_Salzillo", "Propiedades_Salzillo", "Obras_Salzillo", "Salzillo_Documentos"):
        if tab not in titulos_tabs:
            continue
        for i, r in enumerate(_leer_rango(sheets_svc, f"'{tab}'!A2:P"), start=2):
            todo = " | ".join(str(x) for x in r if x)
            if cof_filtro_norm and cof_filtro_norm not in _norm(todo):
                continue
            frags = _buscar_fragmentos(todo, patrones)
            if frags:
                url_m = next((str(x) for x in r if str(x).startswith("http")), "")
                resultados.append({
                    "origen": f"{tab} (Fila {i})", "archivo": _cel(r, 0) or _cel(r, 1),
                    "fecha": _cel(r, 2) or _cel(r, 1), "cofradia": _cel(r, 1) or "Estudio",
                    "periodico": tab, "pagina": "-", "fragmento": " | ".join(frags), "drive_url": url_m,
                })

    return resultados, sin_transcripcion


def _listar_drive_recursivo(drive_svc, root_fid: str, max_files: int = 450) -> list[dict]:
    excl_pref = ("lamina_", "rec_", "libro_cap_", "cubierta_", "dossier_", "mosaico", "cover")
    archivos = []
    cola, vistas = [root_fid], {root_fid}
    while cola and len(archivos) < max_files:
        cur = cola.pop(0)
        pt = None
        while len(archivos) < max_files:
            res = drive_svc.files().list(
                q=f"'{cur}' in parents and trashed = false",
                pageSize=100, pageToken=pt,
                fields="nextPageToken, files(id, name, mimeType)",
                includeItemsFromAllDrives=True, supportsAllDrives=True,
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
                    archivos.append({
                        "fid": fid, "archivo": nom, "fecha": "-", "cofradia": "-",
                        "periodico": "Drive", "drive_url": f"https://drive.google.com/file/d/{fid}/view",
                    })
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

    # 1) HTML descargable como Artifact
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
    html_path = os.path.join(OUT_DIR, f"BUSQUEDA_{slug}.html")
    with open(html_path, "w", encoding="utf-8") as fh:
        fh.write(html_doc)

    # 2) Guardar en pestaña Buscador_Resultados de Sheets
    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    tabs = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if TAB_RESULTADOS not in tabs:
        _sheets_exec(sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": TAB_RESULTADOS}}}]}))
        _sheets_exec(sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{TAB_RESULTADOS}'!A1", valueInputOption="RAW",
            body={"values": [["Fecha_Busqueda", "Termino", "Origen", "Archivo", "Fecha_Doc", "Cofradia", "Pagina", "Fragmento", "Drive_Url"]]},
        ))
    if resultados:
        filas = [
            [ahora_es, termino, r["origen"], r["archivo"], r["fecha"], r["cofradia"], r["pagina"], r["fragmento"][:480], r["drive_url"]]
            for r in resultados[:150]
        ]
        _sheets_exec(sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID, range=f"'{TAB_RESULTADOS}'!A:I", valueInputOption="RAW", body={"values": filas},
        ))

    # 3) Subir HTML a Drive si está configurado DRIVE_UPLOAD_URL
    if DRIVE_UPLOAD_URL:
        try:
            pay = {
                "folderId": "PUBLICACIONES",
                "fileName": f"BUSQUEDA_{slug}_{hashlib.md5(ahora_es.encode()).hexdigest()[:5]}.html",
                "mimeType": "text/html",
                "fileBase64": base64.b64encode(html_doc.encode("utf-8")).decode("utf-8"),
            }
            if WEBAPP_SECRET:
                pay["secret"] = WEBAPP_SECRET
            rp = requests.post(DRIVE_UPLOAD_URL, json=pay, timeout=35)
            if rp.status_code == 200 and rp.text.strip().startswith("{"):
                return str(rp.json().get("url") or "")
        except Exception:
            pass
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

    vistos_ids = set()
    escaneados = 0
    for item in cands_drive:
        if (time.time() - t0) > (MAX_SEGUNDOS - 35):
            print("   ⏳ Tope de tiempo alcanzado en escaneo Drive.")
            break
        fid = item["fid"]
        if fid in vistos_ids:
            continue
        vistos_ids.add(fid)
        raw = _descargar_drive_bytes(drive_svc, fid)
        if not raw:
            continue
        escaneados += 1
        for num_p, txt_p in _extraer_texto_pdf_o_imagen(raw, usar_ocr=USAR_OCR):
            frags = _buscar_fragmentos(txt_p, patrones)
            if frags:
                resultados.append({
                    "origen": f"Drive (PDF/OCR pág. {num_p})", "archivo": item["archivo"],
                    "fecha": item["fecha"], "cofradia": item["cofradia"],
                    "periodico": item["periodico"], "pagina": str(num_p),
                    "fragmento": " | ".join(frags), "drive_url": item["drive_url"],
                })
                print(f"   ★ HALLADO en Drive: {item['archivo']} (pág. {num_p}) -> {item['drive_url']}")

    print("\n==================== RESUMEN DE COINCIDENCIAS ====================")
    for idx, r in enumerate(resultados, start=1):
        print(f"{idx:02d}. [{r['origen']}] {r['archivo']} ({r['fecha']} · {r['cofradia']} · Pág. {r['pagina']})")
        print(f"    {r['fragmento']}")
        if r["drive_url"]:
            print(f"    🔗 {r['drive_url']}")

    url_html = _guardar_reportes_y_sheet(sheets_svc, TERMINO_RAW, resultados)
    print(f"\n[FIN BUSCADOR] Total: {len(resultados)} hallazgo(s) | Escaneados en Drive: {escaneados} | Tiempo: {int(time.time() - t0)}s")
    if url_html:
        print(f"🌐 Informe HTML en Drive: {url_html}")
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
