import os
import re
import io
import sys
import json
import time
import socket
import base64
import unicodedata
import requests
from datetime import datetime
from PIL import Image, ImageDraw
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload
from google import genai
from google.genai import types

socket.setdefaulttimeout(25)

try:
    import pymupdf
except Exception:
    pymupdf = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()

RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()

GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
CF_API_TOKEN = os.environ.get("CF_API_TOKEN", "").strip()
CF_ACCOUNT_ID = os.environ.get("CF_ACCOUNT_ID", "").strip() or "efd1615872b59df3c81add2512c09392"
COHERE_API_KEY = os.environ.get("COHERE_API_KEY", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()

REINICIAR_CURSOR = os.environ.get("REINICIAR_CURSOR", "false").strip().lower() == "true"
FORZAR_TODO = os.environ.get("FORZAR_TODO", "false").strip().lower() == "true"
MAX_FILAS_LOTE = int(os.environ.get("MAX_FILAS_LOTE", "45") or 45)
MAX_SEGUNDOS = int(os.environ.get("MAX_SEGUNDOS", "500") or 500)

try:
    import ia_comite
    MODELOS_GEMINI = ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=True)
except Exception:
    MODELOS_GEMINI = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]

TERMINOS_VETADOS = [
    "cabo de varas", "cabo de vara", "enaguilla", "enaguillas", "horquilla", "horquillas",
    "senojil", "senojiles", "costalero", "costaleros", "costal", "palio",
    "bambalina", "bambalinas", "chicota", "capataz", "capataces", "contraguia", "contraguía",
    "manigueta", "varal", "varales", "respiradero", "capirote", "capirotes",
    "cargador", "cargadores", "hombre de trono", "hombres de trono", "paso de misterio",
    "madruga", "madrugá", "levanta", "levantá", "arria", "arriá",
]

OTROS_MUNICIPIOS = {
    "cartagena", "lorca", "villena", "alicante", "orihuela", "elche", "albacete",
    "cieza", "jumilla", "yecla", "totana", "caravaca", "cehegin", "cehegín",
    "mula", "alcantarilla", "molina de segura", "aguilas", "águilas", "fortuna",
    "voz de fortuna", "sodales", "marrajos", "californios", "paso azul", "paso blanco",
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

COFRADIAS_OFICIALES = [
    ("amparo", "Cristo del Amparo (San Nicolás)"),
    ("fe", "Cofradía de la Fe (Capuchinos)"),
    ("caridad", "Cristo de la Caridad"),
    ("esperanza", "Cristo de la Esperanza (San Pedro)"),
    ("perdon", "Cofradía del Perdón (San Antolín)"),
    ("salud", "Cristo de la Salud"),
    ("rescate", "Cristo del Rescate (San Juan)"),
    ("sangre", "Archicofradía de la Sangre (Coloraos)"),
    ("refugio", "Cristo del Refugio (El Silencio)"),
    ("jesus", "Cofradía de Jesús (Salzillos)"),
    ("misericordia", "Cofradía de la Misericordia (San Esteban)"),
    ("servitas", "Servitas (Angustias)"),
    ("sepulcro", "Santo Sepulcro (Santo Entierro)"),
    ("yacente", "Cristo Yacente (San Juan de Dios)"),
    ("resucitado", "Jesucristo Resucitado"),
    ("otros", "General / Cabildo"),
]

SA_KEY_JSON = json.loads(SA_KEY_RAW)
SCOPES = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.readonly"]
creds = service_account.Credentials.from_service_account_info(SA_KEY_JSON, scopes=SCOPES)
sheets_svc = build("sheets", "v4", credentials=creds)
drive_svc = build("drive", "v3", credentials=creds)

_GEMINI_AGOTADOS = set()
_PROVS_BLOQUEADOS = set()
_PROVS_COOLDOWN = {}
_GEMINI_CLIENTES = {}
_APPS_SCRIPT_NO_HALLADOS = set()
_CACHE_MEM_HUMANA = None


def _sheets_exec(req):
    for intento in range(3):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 2:
                time.sleep(15 * (intento + 1))
                continue
            raise


def _limpiar(txt: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn").lower().strip()


def _clave_cofradia(txt: str) -> str:
    t = _limpiar(txt)
    if "amparo" in t or "san nicolas" in t: return "amparo"
    if "capuchino" in t or "cofradia de la fe" in t or re.search(r"\bfe\b", t): return "fe"
    if "caridad" in t: return "caridad"
    if "esperanza" in t or "san pedro" in t: return "esperanza"
    if "perdon" in t or "antolin" in t or "las colas" in t: return "perdon"
    if "salud" in t: return "salud"
    if "yacente" in t or "soledad" in t or "san juan de dios" in t: return "yacente"
    if "rescate" in t or "san juan" in t: return "rescate"
    if "sangre" in t or "colorao" in t: return "sangre"
    if "refugio" in t or "silencio" in t: return "refugio"
    if "jesus" in t or "salzillo" in t or "nazareno" in t or "moraos" in t: return "jesus"
    if "misericordia" in t or "san esteban" in t: return "misericordia"
    if "servitas" in t or "angustias" in t: return "servitas"
    if "sepulcro" in t or "entierro" in t: return "sepulcro"
    if "resucitado" in t or "resurreccion" in t: return "resucitado"
    return "otros"


def _normalizar_cofradia_oficial(raw: str) -> str:
    cl = _clave_cofradia(raw)
    if cl == "otros":
        r = str(raw or "").strip()
        return r if r and r.lower() not in ("general", "otra", "otras") else "General / Cabildo"
    return dict(COFRADIAS_OFICIALES).get(cl, str(raw or "General / Cabildo").strip())


def _extraer_json(texto: str):
    texto = (texto or "").strip()
    try:
        d = json.loads(texto)
    except Exception:
        m = re.search(r"\{[\s\S]*\}", texto)
        if not m: return None
        try: d = json.loads(m.group())
        except Exception: return None
    return d[0] if isinstance(d, list) and d else (d if isinstance(d, dict) else None)


def es_de_otro_municipio(texto: str) -> bool:
    t = _limpiar(texto)
    if not t: return False
    t_eval = re.sub(r"diocesis de cartagena|obispado de cartagena|region de murcia|archivo municipal de cartagena", " ", t)
    if not any(re.search(rf"\b{re.escape(m)}\b", t_eval) for m in OTROS_MUNICIPIOS): return False
    return not any(cap in t_eval for cap in MARCADORES_MURCIA)


def es_basura_admin(texto: str) -> bool:
    t = _limpiar(texto)
    return any(adm in t for adm in FALSOS_POSITIVOS_ADMIN) and not any(k in t for k in KEYWORDS_COFRADES)


def limpiar_lexico_murciano(texto: str, texto_original: str = "") -> str:
    t = str(texto or "")
    orig_low = _limpiar(texto_original)
    reemplazos = (
        (r"\bcabos?\s+de\s+varas?\b", "cabo de andas"),
        (r"\bcapataces\b", "cabos de andas"),
        (r"\bcapataz\b", "cabo de andas"),
        (r"\bcontragu[ií]as?\b", "cabo de andas"),
        (r"\bcostaleros\b", "estantes"),
        (r"\bcostalero\b", "estante"),
        (r"\bcargadores\b", "estantes"),
        (r"\bcargador\b", "estante"),
        (r"\bhombres?\s+de\s+trono\b", "estantes"),
        (r"\benag[uü]illas?\b", "enaguas"),
        (r"\bhorquillas?\b", "estante"),
        (r"\bsenojiles\b", "cíngulos"),
        (r"\bsenojil\b", "cíngulo"),
        (r"\bcapirotes\b", "capuces"),
        (r"\bcapirote\b", "capuz"),
        (r"\bpasos?\s+de\s+misterio\b", "trono"),
        (r"\bmadrug[aá]\b", "noche procesional"),
        (r"\b(?:chicot[aá]|levant[aá]|arri[aá])\b", "marcha del trono"),
    )
    partes = re.split(r"(«[^»]+»)", t)
    for i, seg in enumerate(partes):
        if seg.startswith("«") and seg.endswith("»"):
            frag = _limpiar(seg[1:-1])[:20]
            if len(frag) >= 6 and frag in orig_low:
                continue
        s = seg
        for pat, rep in reemplazos:
            s = re.sub(pat, rep, s, flags=re.I)
        for vetado in TERMINOS_VETADOS:
            if _limpiar(vetado) not in orig_low:
                s = re.sub(rf"\b{re.escape(vetado)}\b", "[término omitido]", s, flags=re.I)
        partes[i] = s
    return "".join(partes)


def extraer_id_drive(drive_url: str) -> str:
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", drive_url or "") or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", drive_url or "")
    return m.group(1) if m else (drive_url.strip() if re.match(r"^[a-zA-Z0-9_-]{15,}$", str(drive_url or "").strip()) else "")


def construir_indice_drive_sa() -> dict:
    idx = {}
    try:
        pt = None
        while True:
            res = drive_svc.files().list(
                q="trashed = false and mimeType != 'application/vnd.google-apps.folder'",
                pageSize=1000, pageToken=pt, fields="nextPageToken, files(id, name)",
                includeItemsFromAllDrives=True, supportsAllDrives=True,
            ).execute()
            for f in res.get("files", []):
                nl = str(f.get("name", "")).lower().strip()
                if nl and not nl.startswith(("lamina_", "portada_reel", "marcado_")) and not nl.endswith((".txt", ".mp4")):
                    idx.setdefault(nl, f["id"])
                    idx.setdefault(os.path.splitext(nl)[0], f["id"])
            pt = res.get("nextPageToken")
            if not pt: break
    except Exception:
        pass
    return idx


def buscar_archivo_drive_completo(campo_archivo: str, drive_url_fila: str, indice_sa: dict) -> tuple[str, str]:
    fid = extraer_id_drive(drive_url_fila)
    if fid:
        return fid, f"https://drive.google.com/file/d/{fid}/view"
    for nom in [x.strip() for x in re.split(r"[,;\n]+", str(campo_archivo or "")) if x.strip()]:
        nl, base = nom.lower(), os.path.splitext(nom.lower())[0]
        for k in (nl, base):
            if k in indice_sa:
                return indice_sa[k], f"https://drive.google.com/file/d/{indice_sa[k]}/view"
        for k_i, f_id in indice_sa.items():
            if base and len(base) >= 6 and (base in k_i or k_i.endswith(base)):
                return f_id, f"https://drive.google.com/file/d/{f_id}/view"
        if DRIVE_UPLOAD_URL and nl not in _APPS_SCRIPT_NO_HALLADOS:
            try:
                payload_b = {"accion": "buscar_archivo_drive_personal", "nombre": nom}
                if WEBAPP_SECRET:
                    payload_b["secret"] = WEBAPP_SECRET
                r = requests.post(DRIVE_UPLOAD_URL, json=payload_b, allow_redirects=False, timeout=16)
                data = None
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
                    recho = requests.get(r.headers["Location"], timeout=16)
                    if recho.status_code == 200 and recho.text.strip().startswith("{"): data = recho.json()
                elif r.status_code == 200 and r.text.strip().startswith("{"):
                    data = r.json()
                files = (data or {}).get("files") or []
                if files:
                    files.sort(key=lambda x: (0 if str(x.get("name", "")).lower() == nl else 1, len(str(x.get("name", "")))))
                    fid_as = str(files[0].get("id") or "")
                    if fid_as:
                        indice_sa[nl] = fid_as
                        return fid_as, str(files[0].get("url") or f"https://drive.google.com/file/d/{fid_as}/view")
                _APPS_SCRIPT_NO_HALLADOS.add(nl)
            except Exception:
                pass
    return "", ""


def descargar_de_drive(fid: str) -> tuple[bytes, str]:
    if not fid: return b"", ""
    try:
        meta = drive_svc.files().get(fileId=fid, fields="mimeType", supportsAllDrives=True).execute()
        mime = meta.get("mimeType", "")
        fh = io.BytesIO()
        downloader = MediaIoBaseDownload(fh, drive_svc.files().get_media(fileId=fid, supportsAllDrives=True))
        done = False
        while not done: _, done = downloader.next_chunk()
        contenido = fh.getvalue()
        if contenido and len(contenido) > 500:
            return contenido, ("application/pdf" if ("pdf" in mime.lower() or contenido.startswith(b"%PDF-")) else "image/jpeg")
    except Exception:
        pass
    try:
        s_pub = cffi_requests.Session(impersonate="chrome")
        for u in (f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t", f"https://lh3.googleusercontent.com/d/{fid}=s2400"):
            r = s_pub.get(u, timeout=22)
            if r.status_code == 200 and len(r.content) > 1500 and "text/html" not in (r.headers.get("content-type") or "").lower():
                return r.content, ("application/pdf" if r.content.startswith(b"%PDF-") else "image/jpeg")
    except Exception:
        pass
    return b"", ""


def subir_imagen_marcada_drive(img_bytes: bytes, nombre_archivo: str) -> str:
    if not DRIVE_UPLOAD_URL or not img_bytes: return ""
    payload = {
        "folderId": DRIVE_FOLDER_ID or "HEMEROTECA_MARCADOS",
        "fileName": nombre_archivo,
        "mimeType": "image/jpeg",
        "fileBase64": base64.b64encode(img_bytes).decode("utf-8"),
    }
    if WEBAPP_SECRET:
        payload["secret"] = WEBAPP_SECRET
    try:
        r = requests.post(DRIVE_UPLOAD_URL, json=payload, allow_redirects=False, timeout=(8, 22))
        if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
            for intento in range(2):
                time.sleep(0.5 + intento * 0.8)
                recho = requests.get(r.headers["Location"], timeout=14)
                if recho.status_code == 200 and recho.text.strip().startswith("{"):
                    d = recho.json()
                    if d.get("url") or d.get("id"): return d.get("url") or f"https://drive.google.com/file/d/{d['id']}/view"
        elif r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            if d.get("url") or d.get("id"): return d.get("url") or f"https://drive.google.com/file/d/{d['id']}/view"
        params_f = {"buscarArchivo": nombre_archivo, "folderId": DRIVE_FOLDER_ID or ""}
        if WEBAPP_SECRET:
            params_f["secret"] = WEBAPP_SECRET
        rf = requests.get(DRIVE_UPLOAD_URL, params=params_f, timeout=12)
        if rf.status_code == 200 and rf.text.strip().startswith("{") and rf.json().get("id"):
            return rf.json().get("url") or f"https://drive.google.com/file/d/{rf.json()['id']}/view"
    except Exception:
        pass
    return ""


def _render_pagina_jpg(contenido: bytes, mime: str, pag_num: int = 1, max_lado: int = 1900) -> bytes:
    try:
        if mime == "application/pdf" and pymupdf is not None:
            doc = pymupdf.open(stream=contenido, filetype="pdf")
            pix = doc[max(0, min(len(doc) - 1, pag_num - 1))].get_pixmap(dpi=165, alpha=False)
            im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            doc.close()
        else:
            im = Image.open(io.BytesIO(contenido)).convert("RGB")
        if max(im.size) > max_lado: im.thumbnail((max_lado, max_lado), Image.Resampling.LANCZOS)
        buf = io.BytesIO(); im.save(buf, format="JPEG", quality=82, optimize=True); return buf.getvalue()
    except Exception:
        return b""


def _dibujar_recuadro_rojo(img_jpg: bytes, caja_norm: list, cajas_parrafos: list | None = None) -> bytes:
    if not img_jpg or not isinstance(caja_norm, (list, tuple)) or len(caja_norm) != 4: return b""
    try:
        ymin, xmin, ymax, xmax = [max(0, min(1000, int(v))) for v in caja_norm]
        ymin, xmin = max(0, ymin - 8), max(0, xmin - 8)
        ymax, xmax = min(1000, ymax + 8), min(1000, xmax + 8)
        if ymax <= ymin or xmax <= xmin: return b""
        im = Image.open(io.BytesIO(img_jpg)).convert("RGB")
        if max(im.size) > 1400: im.thumbnail((1400, 1400), Image.Resampling.LANCZOS)
        w, h = im.size; draw = ImageDraw.Draw(im)
        for cp in (cajas_parrafos or []):
            if isinstance(cp, (list, tuple)) and len(cp) == 4:
                py1, px1, py2, px2 = [max(0, min(1000, int(v))) for v in cp]
                if py2 > py1 and px2 > px1:
                    draw.rectangle([int((px1 / 1000.0) * w), int((py1 / 1000.0) * h), int((px2 / 1000.0) * w), int((py2 / 1000.0) * h)], outline=(240, 140, 20), width=max(2, w // 420))
        draw.rectangle([int((xmin / 1000.0) * w), int((ymin / 1000.0) * h), int((xmax / 1000.0) * w), int((ymax / 1000.0) * h)], outline=(210, 25, 25), width=max(4, w // 220))
        buf = io.BytesIO(); im.save(buf, format="JPEG", quality=78, optimize=True); return buf.getvalue()
    except Exception:
        return b""


def _extraer_bloques_pagina(page) -> list:
    w, h = max(1.0, page.rect.width), max(1.0, page.rect.height)
    bloques = []
    for b in (page.get_text("blocks") or []):
        if len(b) >= 7 and b[6] == 0:
            txt_b = re.sub(r"\s+", " ", str(b[4] or "")).strip()
            if len(txt_b) < 12: continue
            col_aprox = min(5, max(1, int((b[0] / w) * 5) + 1))
            tercio = "sup." if b[1] < h * 0.33 else ("med." if b[1] < h * 0.66 else "inf.")
            bloques.append({"id": len(bloques) + 1, "col": col_aprox, "zona": tercio, "box": [int((b[1] / h) * 1000), int((b[0] / w) * 1000), int((b[3] / h) * 1000), int((b[2] / w) * 1000)], "texto": txt_b})
    bloques.sort(key=lambda x: (x["col"], x["box"][0]))
    for i, b in enumerate(bloques, start=1): b["id"] = i
    return bloques


def inspeccionar_plana_local(contenido: bytes, mime: str, cofradia: str) -> dict:
    if mime != "application/pdf" or pymupdf is None or not contenido.startswith(b"%PDF-"):
        return {"modo": "VISION", "pag": 1, "bloques": [], "texto_bloques": "", "img_jpg": _render_pagina_jpg(contenido, mime, 1), "imgs_extra": []}
    try:
        doc = pymupdf.open(stream=contenido, filetype="pdf")
        cof_pals = [w for w in _limpiar(cofradia).split() if len(w) > 3]
        mejor_pag_idx, mejor_score_pag, todo_txt, scores_pag = 0, -1, [], []
        for idx in range(len(doc)):
            t_p = doc[idx].get_text("text") or ""; todo_txt.append(t_p); t_n = _limpiar(t_p)
            sc = sum(1 for k in KEYWORDS_COFRADES if k in t_n) + sum(2 for w in cof_pals if w in t_n)
            scores_pag.append(sc)
            if sc > mejor_score_pag: mejor_score_pag, mejor_pag_idx = sc, idx
        txt_total = " ".join(todo_txt).strip()
        if len(txt_total) > 160 and (es_de_otro_municipio(txt_total) or es_basura_admin(txt_total)):
            doc.close(); return {"modo": "DESCARTADO_LOCAL", "motivo": "Municipio ajeno o expediente administrativo"}

        bloques_txt = _extraer_bloques_pagina(doc[mejor_pag_idx])
        cont_txt, imgs_extra = "", []
        if mejor_pag_idx + 1 < len(doc) and scores_pag[mejor_pag_idx + 1] > 0:
            b_sig = _extraer_bloques_pagina(doc[mejor_pag_idx + 1])
            if b_sig:
                cont_txt = "\n\n--- [CONTINUACIÓN PÁGINA " + str(mejor_pag_idx + 2) + "] ---\n" + "\n".join(f"[P{mejor_pag_idx + 2}-B{x['id']}] {x['texto']}" for x in b_sig[:20])
            else:
                img_sig = _render_pagina_jpg(contenido, mime, mejor_pag_idx + 2)
                if img_sig: imgs_extra.append(img_sig)

        img_b = _render_pagina_jpg(contenido, mime, mejor_pag_idx + 1)
        doc.close()

        if sum(len(x["texto"]) for x in bloques_txt) >= 220 and bloques_txt:
            hits_idx = [i for i, b in enumerate(bloques_txt) if any(k in _limpiar(b["texto"]) for k in KEYWORDS_COFRADES) or any(w in _limpiar(b["texto"]) for w in cof_pals)]
            sub = [bloques_txt[j] for j in sorted({j for hi in hits_idx for j in range(max(0, hi - 2), min(len(bloques_txt), hi + 4))})] if (hits_idx and len(bloques_txt) > 30) else bloques_txt
            txt_final = ("\n".join(f"[B{b['id']} | Col.{b['col']} {b['zona']}] {b['texto']}" for b in sub) + cont_txt)[:14000]
            return {"modo": "TEXTO_BLOQUES", "pag": mejor_pag_idx + 1, "bloques": bloques_txt, "texto_bloques": txt_final, "img_jpg": img_b, "imgs_extra": imgs_extra}
        return {"modo": "VISION", "pag": mejor_pag_idx + 1, "bloques": [], "texto_bloques": "", "img_jpg": img_b, "imgs_extra": imgs_extra}
    except Exception:
        return {"modo": "VISION", "pag": 1, "bloques": [], "texto_bloques": "", "img_jpg": _render_pagina_jpg(contenido, mime, 1), "imgs_extra": []}


def leer_lecciones_humanas_hemeroteca() -> str:
    global _CACHE_MEM_HUMANA
    if _CACHE_MEM_HUMANA is not None:
        return _CACHE_MEM_HUMANA
    lecciones = []
    try:
        rows = _sheets_exec(
            sheets_svc.spreadsheets().values().get(
                spreadsheetId=SHEET_ID, range="'Memoria_Editorial_Humana'!C2:K"
            )
        ).get("values", [])
        for r in rows[-60:]:
            if len(r) >= 9 and str(r[8]).strip().upper() == "ACTIVA" and str(r[0]).upper() in ("RECORTE_MANUAL", "RECLASIFICACION_COFRADIA", "DESCARTE_FICHA", "EDICION_LAMINA"):
                if str(r[7]).strip():
                    lecciones.append(f"- [{r[0]}] {r[7].strip()}")
    except Exception:
        pass
    _CACHE_MEM_HUMANA = "\n".join(lecciones[-10:])
    return _CACHE_MEM_HUMANA


def _construir_prompt(archivo: str, cofradia: str, pag: int, texto_bloques: str = "") -> str:
    if texto_bloques:
        fuente = f"BLOQUES EXTRAÍDOS DE LA PLANA (PÁGINA {pag}):\n\"\"\"\n{texto_bloques}\n\"\"\""
        instruccion_loc = '"bloques_articulo": [IDs exactos de bloques B... de ESA cofradía en la página principal, ej: [4, 5, 6]],\n      "cajas_parrafos": [[ymin, xmin, ymax, xmax], ...],'
    else:
        fuente = f"PLANA HISTÓRICA ADJUNTA EN IMAGEN (PÁGINA {pag})"
        instruccion_loc = '"caja_recorte": [ymin, xmin, ymax, xmax] en escala 0-1000 rodeando el artículo completo,\n      "cajas_parrafos": [[ymin, xmin, ymax, xmax], ...] coordenadas de cada párrafo destacado,'

    mem_txt = leer_lecciones_humanas_hemeroteca()
    bloque_mem = f"\nCRITERIO APRENDIDO DEL EDITOR HUMANO:\n{mem_txt}\n" if mem_txt else ""

    return f"""Eres el Archivero Mayor e Historiador de la Semana Santa de MURCIA CAPITAL ('Correlativas Murcianas').
Archivo: "{archivo}" | Cofradía orientativa: "{cofradia}"

{fuente}

NORMAS ESTRICTAS DE RIGOR, MARCAJE Y MULTI-COFRADÍA:
1. ÁMBITO MURCIA CAPITAL: Si el texto trata de Cartagena, Lorca, Cieza, Jumilla, Yecla, Fortuna u otro municipio, responde "es_murcia_capital": false.
2. CERO INVENCIÓN: Extrae SOLO hechos, nombres, cifras, iglesias, autores y detalles literalmente impresos. Léxico genuino de Murcia (cabo de andas, estantes, capuz, enaguas, sená, cíngulo, medias de repizco, esparteñas, mayordomo, burlas, trono/paso) solo si el texto describe ese elemento. Si no hay titular visible pon "", jamás "No especificado".
3. DESGLOSE MULTI-COFRADÍA: Si la plana contiene noticias, párrafos o crónicas reales sobre MÁS DE UNA cofradía de Murcia capital, devuelve UN objeto separado dentro de "cofradias_encontradas" por cada cofradía con datos reales suyos.
4. BAREMO VALORACIÓN (0-10) Y MARCAJE DE PÁRRAFOS:
   - 0-3 trámite vacío; 4-6 crónica ordinaria; 7-8 imagineros, estrenos, patrimonio; 9-10 accidentes de tronos, incidentes insólitos, pleitos, precios exactos o revelaciones inéditas.
{bloque_mem}
Devuelve SOLO JSON:
{{
  "es_murcia_capital": true,
  "fecha_exacta": "DD/MM/AAAA",
  "periodico_o_fuente": "Cabecera o libro real",
  "cofradias_encontradas": [
    {{
      "cofradia_real": "Cofradía de Murcia capital",
      "titular_articulo": "Titular o epígrafe exacto (o vacío si no hay)",
      "columna_posicion": "Columna X, tercio superior/medio/inferior",
      {instruccion_loc}
      "etiquetas_interes": ["ACCIDENTE/SUCESO" | "ECONOMÍA/CONTRATO" | "ESTRENO/PATRIMONIO" | "PLEITO" | "CITA_LITERARIA"],
      "texto_literal_transcripcion": "«Transcripción íntegra de los párrafos de esa cofradía...»",
      "resumen_fiel": "Resumen histórico denso y fiel (100-190 palabras)",
      "anecdota_literal": "Accidente, suceso, coste o curiosidad literal presente en esa sección",
      "valoracion": 8,
      "datos_clave": {{"personajes_y_cargos": [], "imagineros_o_artistas": [], "cifras_o_precios": [], "templos_y_calles": []}}
    }}
  ]
}}"""


def _obtener_cliente_gemini(k: str, forzar: bool = False):
    if forzar or k not in _GEMINI_CLIENTES:
        _GEMINI_CLIENTES[k] = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=28_000))
    return _GEMINI_CLIENTES[k]


def _llamar_openai_rapido(prov: str, url: str, tok: str, mods: list[str], prompt: str, imgs: list[bytes] = None, timeout_s: int = 20, extra: dict = None) -> dict | None:
    if not tok or prov in _PROVS_BLOQUEADOS or time.time() < _PROVS_COOLDOWN.get(prov, 0):
        return None
    for mod in mods:
        try:
            content = ([{"type": "text", "text": prompt}] + [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(b).decode("utf-8")}} for b in imgs[:2]]) if imgs else prompt
            payload = {"model": mod, "messages": [{"role": "user", "content": content}], "temperature": 0.0, "max_tokens": 3600}
            if extra: payload.update(extra)
            if prov in ("Groq", "Groq_Vis"): payload["response_format"] = {"type": "json_object"}
            r = cffi_requests.post(url, headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, json=payload, timeout=timeout_s)
            if r.status_code == 200:
                d = _extraer_json((r.json().get("choices") or [{}])[0].get("message", {}).get("content", ""))
                if d: return d
            elif r.status_code in (401, 402, 403):
                _PROVS_BLOQUEADOS.add(prov); break
            elif r.status_code in (429, 500, 502, 503):
                _PROVS_COOLDOWN[prov] = time.time() + 55; break
        except Exception:
            _PROVS_COOLDOWN[prov] = time.time() + 30
    return None


def _llamar_gemini_lote(prompt: str, imgs: list[bytes], es_texto: bool, turno: int) -> dict | None:
    for mod in MODELOS_GEMINI:
        for step in range(len(GEMINI_KEYS)):
            idx_k = (turno + step) % len(GEMINI_KEYS)
            if (idx_k, mod) in _GEMINI_AGOTADOS:
                continue
            k = GEMINI_KEYS[idx_k]
            try:
                client = _obtener_cliente_gemini(k)
                contents = ([types.Part.from_bytes(data=b, mime_type="image/jpeg") for b in imgs[:2]] + [prompt]) if (imgs and not es_texto) else [prompt]
                cfg_kw = {"response_mime_type": "application/json", "temperature": 0.0}
                if "3.8" in mod or "4-" in mod:
                    cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                cfg = types.GenerateContentConfig(**cfg_kw)
                try:
                    resp = client.models.generate_content(model=mod, contents=contents, config=cfg)
                except RuntimeError as e_rt:
                    if "closed" in str(e_rt).lower():
                        resp = _obtener_cliente_gemini(k, forzar=True).models.generate_content(model=mod, contents=contents, config=cfg)
                    else:
                        raise
                d = _extraer_json(resp.text)
                if d: return d
            except Exception as e:
                err = str(e)
                if any(c in err for c in ("429", "RESOURCE_EXHAUSTED", "403", "API_KEY_INVALID")):
                    _GEMINI_AGOTADOS.add((idx_k, mod))
    return None


def _llamar_ia(prompt: str, imgs: list[bytes], es_texto: bool, turno: int) -> dict | None:
    if es_texto:
        groq_first = (turno % 2 == 0)
        if groq_first:
            d = _llamar_openai_rapido("Groq", "https://api.groq.com/openai/v1/chat/completions", GROQ_API_KEY, ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"], prompt, timeout_s=22, extra={"reasoning_effort": "low"})
            if d: return d
            d = _llamar_gemini_lote(prompt, imgs, True, turno)
            if d: return d
        else:
            d = _llamar_gemini_lote(prompt, imgs, True, turno)
            if d: return d
            d = _llamar_openai_rapido("Groq", "https://api.groq.com/openai/v1/chat/completions", GROQ_API_KEY, ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"], prompt, timeout_s=22, extra={"reasoning_effort": "low"})
            if d: return d

        for prov, url, tok, mods in (
            ("Cohere", "https://api.cohere.ai/compatibility/v1/chat/completions", COHERE_API_KEY, ["command-a-03-2025"]),
            ("Cloudflare", f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/v1/chat/completions", CF_API_TOKEN, ["@cf/openai/gpt-oss-120b"]),
            ("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", OPENROUTER_API_KEY, ["google/gemma-4-31b-it:free"]),
        ):
            d = _llamar_openai_rapido(prov, url, tok, mods, prompt, timeout_s=15)
            if d: return d
        return None

    d = _llamar_gemini_lote(prompt, imgs, False, turno)
    if d: return d
    d = _llamar_openai_rapido("Groq_Vis", "https://api.groq.com/openai/v1/chat/completions", GROQ_API_KEY, ["qwen/qwen3.8-27b"], prompt, imgs=imgs, timeout_s=25, extra={"reasoning_effort": "none"})
    if d: return d
    return _llamar_openai_rapido("Cloudflare_Vis", f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/v1/chat/completions", CF_API_TOKEN, ["@cf/google/gemma-4-26b-a4b-it"], prompt, imgs=imgs, timeout_s=20)


def leer_cursor() -> tuple[int | None, int]:
    try:
        for idx, r in enumerate(_sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Cursor_Anos_Bots'!A2:E")).get("values", [])):
            if r and r[0] == "ALTA_PRODUCCION_HEM":
                return idx + 2, max(2, int(r[1]) if len(r) > 1 and str(r[1]).isdigit() else 2)
    except Exception:
        pass
    return None, 2


def guardar_cursor(fila_c: int | None, proxima_fila: int, estado: str):
    vals = [["ALTA_PRODUCCION_HEM", proxima_fila, 1, "", estado, datetime.now().strftime("%Y-%m-%d %H:%M")]]
    try:
        if fila_c:
            _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Cursor_Anos_Bots'!A{fila_c}:F{fila_c}", valueInputOption="RAW", body={"values": vals}))
        else:
            _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range="'Cursor_Anos_Bots'!A:F", valueInputOption="RAW", body={"values": vals}))
    except Exception:
        pass


def asegurar_cabeceras():
    try:
        vals = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Hemeroteca'!K1:M1")).get("values", [[]])[0]
        if len(vals) < 3 or not vals[0]:
            _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range="'Hemeroteca'!K1:M1", valueInputOption="RAW", body={"values": [["Ubicacion_en_Plana", "Texto_Literal_Transcripcion", "Datos_Clave_y_Marcado"]]}))
    except Exception:
        pass


def main():
    t0 = time.time()
    print("==========================================================")
    print("  REANALIZADOR UNIFICADO v6.2 (LAZY DRIVE + LÉXICO PURGADO)")
    print(f"  Lote: {MAX_FILAS_LOTE} | MaxSeg: {MAX_SEGUNDOS}s | Forzar: {FORZAR_TODO} | Reiniciar: {REINICIAR_CURSOR}")
    print("==========================================================")

    asegurar_cabeceras()
    indice_sa = None  # Carga perezosa: solo se lista Drive si alguna fila lo necesita
    fila_c, inicio_fila = leer_cursor()
    if REINICIAR_CURSOR: inicio_fila = 2

    rows = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Hemeroteca'!A1:M")).get("values", [])
    total_filas = len(rows)
    if inicio_fila > total_filas:
        guardar_cursor(fila_c, 2, "COMPLETADO_VUELTA"); return

    pares_existentes = {(_limpiar(r[0]), _clave_cofradia(r[3] if len(r) > 3 else "")) for r in rows[1:] if r and r[0]}
    procesadas, enriquecidas, desglosadas, descartadas, enlazadas_drive = 0, 0, 0, 0, 0
    ultima_fila, primera_fallida = inicio_fila, None

    for row_num in range(inicio_fila, total_filas + 1):
        if procesadas >= MAX_FILAS_LOTE or (time.time() - t0) > (MAX_SEGUNDOS - 25):
            print("⏱️ Fin de ventana de tiempo/lote. Guardando cursor."); break
        ultima_fila = row_num
        r = rows[row_num - 1]
        if not r or not str(r[0]).strip(): continue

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
        json_prev = str(r[12] if len(r) > 12 else "").strip()

        ya_v5 = ubic_prev.startswith("Pág.") and len(trans_prev) > 80 and ("caja_recorte_norm" in json_prev or "cajas_parrafos" in json_prev)
        if not FORZAR_TODO and ((ya_v5 and drive_url) or (estado in ("UTILIZADO", "USADO", "PUBLICADO", "DESCARTADO") and drive_url)):
            continue

        if not extraer_id_drive(drive_url) and indice_sa is None:
            print("-> Indexando Drive SA bajo demanda...")
            indice_sa = construir_indice_drive_sa()

        fid, nueva_u = buscar_archivo_drive_completo(archivo, drive_url, indice_sa or {})
        if fid and nueva_u and nueva_u != drive_url:
            drive_url = nueva_u
            if estado in ("UTILIZADO", "USADO", "PUBLICADO", "DESCARTADO"):
                _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!J{row_num}", valueInputOption="RAW", body={"values": [[drive_url]]}))
            enlazadas_drive += 1
            print(f"   ✓ [Fila {row_num}] Enlazado Drive en Col. J: {drive_url}")

        if estado in ("UTILIZADO", "USADO", "PUBLICADO", "DESCARTADO") or not fid:
            continue

        print(f"\n-> [FILA {row_num}/{total_filas}] {archivo} ({cofradia})")
        contenido, mime = descargar_de_drive(fid)
        if not contenido:
            print("   ✗ No se pudo descargar de Drive (saltada sin bloquear cola)."); continue

        info = inspeccionar_plana_local(contenido, mime, cofradia)
        if info["modo"] == "DESCARTADO_LOCAL":
            _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!H{row_num}:J{row_num}", valueInputOption="RAW", body={"values": [["DESCARTADO", f"{origen} [FiltroLocal]".strip(), drive_url]]}))
            descartadas += 1; procesadas += 1; continue

        es_texto = (info["modo"] == "TEXTO_BLOQUES")
        imgs_envio = [info["img_jpg"]] + (info.get("imgs_extra") or [])
        res_ia = _llamar_ia(_construir_prompt(archivo, cofradia, info["pag"], info["texto_bloques"]), [x for x in imgs_envio if x], es_texto, procesadas)
        if not res_ia:
            if primera_fallida is None: primera_fallida = row_num
            print("   ⚠️ Sin respuesta válida de IA; se reintentará en el próximo turno."); continue
        if res_ia.get("es_murcia_capital") is False:
            _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!H{row_num}:J{row_num}", valueInputOption="RAW", body={"values": [["DESCARTADO", f"{origen} [Descarte_IA]".strip(), drive_url]]}))
            descartadas += 1; procesadas += 1; continue

        lista_cofs = res_ia.get("cofradias_encontradas") or [res_ia]
        n_fec = str(res_ia.get("fecha_exacta") or fecha)
        n_per = str(res_ia.get("periodico_o_fuente") or periodico)

        def _preparar_campos_cofradia(c_item):
            caja, cajas_p = None, []
            if es_texto and isinstance(c_item.get("bloques_articulo"), list) and info["bloques"]:
                ids_ok = set()
                for x in c_item["bloques_articulo"]:
                    m_id = re.search(r"\d+", str(x))
                    if m_id: ids_ok.add(int(m_id.group()))
                b_sel = [b["box"] for b in info["bloques"] if b["id"] in ids_ok]
                if b_sel:
                    cajas_p = b_sel[:12]
                    caja = [min(x[0] for x in b_sel), min(x[1] for x in b_sel), max(x[2] for x in b_sel), max(x[3] for x in b_sel)]
            if isinstance(c_item.get("cajas_parrafos"), list):
                cajas_p = [cp for cp in c_item["cajas_parrafos"] if isinstance(cp, list) and len(cp) == 4][:12] or cajas_p
            if not caja and isinstance(c_item.get("caja_recorte"), list) and len(c_item["caja_recorte"]) == 4:
                caja = c_item["caja_recorte"]
            if not caja and cajas_p:
                caja = [min(x[0] for x in cajas_p), min(x[1] for x in cajas_p), max(x[2] for x in cajas_p), max(x[3] for x in cajas_p)]

            cof_nom = _normalizar_cofradia_oficial(c_item.get("cofradia_real") or cofradia)
            url_marc = ""
            if caja and info["img_jpg"] and DRIVE_UPLOAD_URL:
                img_m = _dibujar_recuadro_rojo(info["img_jpg"], caja, cajas_p)
                if img_m:
                    slug_c = re.sub(r"[^A-Za-z0-9_-]", "", _clave_cofradia(cof_nom))
                    url_marc = subir_imagen_marcada_drive(img_m, f"MARCADO_{slug_c}_{re.sub(r'[^A-Za-z0-9_.-]', '_', archivo)}.jpg")

            trans = str(c_item.get("texto_literal_transcripcion") or "").strip()
            tit_a = str(c_item.get("titular_articulo") or "").strip()
            if _limpiar(tit_a) in ("no especificado", "sin titulo", "ninguno", "n/a"): tit_a = ""
            col_p = str(c_item.get("columna_posicion") or f"Pág. {info['pag']}").strip()
            ubic = f"Pág. {info['pag']} | {col_p}" + (f" — «{tit_a}»" if tit_a else "")
            dc = c_item.get("datos_clave") if isinstance(c_item.get("datos_clave"), dict) else {}
            if c_item.get("etiquetas_interes"): dc["etiquetas_interes"] = c_item["etiquetas_interes"]
            if caja: dc["caja_recorte_norm"] = caja
            if cajas_p: dc["cajas_parrafos"] = cajas_p
            if url_marc: dc["url_plana_marcada"] = url_marc
            return (cof_nom, limpiar_lexico_murciano(c_item.get("resumen_fiel") or resumen, trans), limpiar_lexico_murciano(c_item.get("anecdota_literal") or anecdota, trans), str(c_item.get("valoracion") or valoracion), ubic, trans, json.dumps(dc, ensure_ascii=False, indent=2), url_marc)

        clave_act = _clave_cofradia(cofradia)
        idx_ppal = next((i for i, x in enumerate(lista_cofs) if _clave_cofradia(x.get("cofradia_real", "")) == clave_act), 0)
        cof_p, res_p, ane_p, val_p, ubi_p, tra_p, js_p, url_m_p = _preparar_campos_cofradia(lista_cofs[idx_ppal])
        pares_existentes.add((_limpiar(archivo), _clave_cofradia(cof_p)))

        _sheets_exec(sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'Hemeroteca'!B{row_num}:M{row_num}", valueInputOption="RAW",
            body={"values": [[n_fec, n_per, cof_p, res_p, ane_p, val_p, estado or "SIN USAR", f"{origen} [Forense_Plana_v6]".strip(), drive_url, ubi_p, tra_p, js_p]]},
        ))
        enriquecidas += 1
        print(f"   ✓ [BLINDADO {'TEXTO' if es_texto else 'VISIÓN'}] {cof_p} ({val_p}/10) | {ubi_p}" + (f" | Marcado: {url_m_p}" if url_m_p else ""))

        nuevas_filas = []
        for idx_c, c_it in enumerate(lista_cofs):
            if idx_c == idx_ppal: continue
            cof_e, res_e, ane_e, val_e, ubi_e, tra_e, js_e, _ = _preparar_campos_cofradia(c_it)
            par_k = (_limpiar(archivo), _clave_cofradia(cof_e))
            if par_k in pares_existentes or _clave_cofradia(cof_e) == "otros": continue
            pares_existentes.add(par_k)
            nuevas_filas.append([archivo, n_fec, n_per, cof_e, res_e, ane_e, val_e, "SIN USAR", f"{origen} [Forense_Desglose_v6]".strip(), drive_url, ubi_e, tra_e, js_e])
        if nuevas_filas:
            _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range="'Hemeroteca'!A:M", valueInputOption="RAW", body={"values": nuevas_filas}))
            desglosadas += len(nuevas_filas)
            print(f"   ➕ [DESGLOSE MULTI-COFRADÍA] Añadidas {len(nuevas_filas)} fila(s): {', '.join(nf[3] for nf in nuevas_filas)}")

        procesadas += 1
        time.sleep(0.5)

    sig = primera_fallida if primera_fallida is not None else (ultima_fila + 1 if ultima_fila < total_filas else 2)
    guardar_cursor(fila_c, sig, "COMPLETADO_VUELTA" if sig == 2 else "EN_CURSO")
    print(f"\n[FIN TURNO] Procesadas: {procesadas} | Enlazadas Drive: {enlazadas_drive} | Enriquecidas: {enriquecidas} | Desglose nuevas: {desglosadas} | Descartadas: {descartadas} | Próxima: {sig}")


if __name__ == "__main__":
    main()
