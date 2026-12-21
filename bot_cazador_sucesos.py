import base64
import html
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime
from urllib.parse import parse_qs, quote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build

import ia_comite

try:
    import pymupdf
except Exception:
    pymupdf = None

try:
    from ddgs import DDGS
except Exception:
    try:
        from duckduckgo_search import DDGS
    except Exception:
        DDGS = None

try:
    import trafilatura
except Exception:
    trafilatura = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)


def _sanear_env_input(val: str) -> str:
    s = (val or "").strip()
    sl = s.lower()
    if not s or "os.environ" in sl or "${{" in sl or "github.event" in sl or sl in ("none", "null", "auto"):
        return ""
    return s


RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
RAW_DRIVE_ID = os.environ.get("DRIVE_FOLDER_ID", "").strip()
DRIVE_FOLDER_ID = RAW_DRIVE_ID.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in RAW_DRIVE_ID else RAW_DRIVE_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
TEMA_LIBRE = _sanear_env_input(os.environ.get("TEMA_CAZADOR", ""))

PESTANA_DATOS = "Hemeroteca"
PESTANA_MEMORIA = "Memoria_Bots"
PESTANA_CURSORES = "Cursor_Anos_Bots"

MAX_GUARDADOS_TURNO = 4
MAX_CONSULTAS_IA = 10
MAX_SEGUNDOS_TURNO = 240
MAX_PAGINAS_CURSOR = 25

MISIONES_CAZA = [
    ("accidentes_pasos", [
        '"caída" paso OR trono "Semana Santa" Murcia',
        '"volcó" OR "vuelco" trono Murcia',
        '"Verónica" cayó OR suelo OR accidente Murcia',
        '"Flagelación" caída OR accidente OR daño Murcia',
        '"Oración en el Huerto" palmera OR ala ángel Murcia',
        '"se rompió" OR "rotura" trono OR imagen Murcia',
    ]),
    ("revueltas_guardia", [
        '"suspendida" procesión "Guardia Civil" Murcia',
        '"sacaron" pasos "acera" Murcia',
        '"Guardia Civil" procesión incidente OR susto Murcia',
        '"tumulto" OR "protesta" procesión Murcia',
        '"párroco" suspendió procesión Murcia',
    ]),
    ("emocion_enfermos", [
        '"Dolorosa" OR "Virgen" cama OR enfermo OR lecho Murcia',
        '"cabo de andas" enfermo OR hijo OR promesa Murcia',
        '"saetas" cárcel OR presos procesión Murcia',
        '"cólera" procesión "Nuestro Padre Jesús" Murcia',
    ]),
    ("esquelas_cofrades", [
        '"cabo de andas" falleció OR esquela Murcia',
        '"estante" falleció OR esquela cofradía Murcia',
        '"mayordomo" falleció esquela cofradía Murcia',
        '"cabo de varas" falleció OR esquela Murcia',
    ]),
]

OTROS_MUNICIPIOS = {
    "cartagena", "lorca", "villena", "alicante", "orihuela", "elche", "albacete",
    "cieza", "jumilla", "yecla", "totana", "caravaca", "cehegin", "cehegín",
    "mula", "bullas", "alcantarilla", "molina de segura", "aguilas", "águilas",
    "fortuna", "marrajos", "californios", "paso azul", "paso blanco",
}

MARCADORES_MURCIA = {
    "ciudad de murcia", "murcia capital", "san nicolas", "san antolin", "san andres",
    "san bartolome", "san esteban", "san lorenzo", "santa eulalia", "santa catalina",
    "el carmen", "san juan de dios", "capuchinos", "iglesia de jesus", "museo salzillo",
    "los coloraos", "los salzillos", "procesiones de murcia", "semana santa de murcia",
}

STOP_WORDS = {"de", "del", "la", "el", "los", "las", "en", "y", "a", "por", "para", "con", "un", "una", "or", "and"}

PROMPT_CAZADOR_SUCESOS = """
Eres el Cazador de Joyas Documentales de 'Las Correlativas Murcianas' (Semana Santa de MURCIA CAPITAL).
Objetivo buscado: "{termino}"
Pista del catálogo: "{pista_archivo}"

FILTRO DE INTERÉS EXCEPCIONAL (RESPONDE es_relevante: false SI NO CUMPLE):
Solo nos interesan noticias con HISTORIA HUMANA O SUCESO CONCRETO, por ejemplo:
- Accidentes, vuelcos, caídas o roturas de pasos, tronos, imágenes, alas o palmeras.
- Revueltas, suspensiones conflictivas, desacuerdos con párrocos/autoridades, pasos en la acera o intervención de la Guardia Civil/policía.
- Episodios emotivos o prodigios (imágenes llevadas junto a un enfermo, rogativas en epidemias, saetas en cárceles).
- Esquelas o semblanzas emotivas de estantes, cabos de andas o cofrades con dedicatorias de sus compañeros.

REGLAS INQUEBRANTABLES:
1. PROHIBIDO usar memoria externa: extrae SOLO hechos, nombres, cifras y citas « » literalmente presentes en el documento.
2. ÁMBITO ESTRICTO MURCIA CAPITAL: si trata de Cartagena, Lorca, Cieza, Yecla, Jumilla, Alicante, Orihuela, etc., pon "es_relevante": false.
3. Si es un simple anuncio genérico de horario/itinerario sin suceso, accidente, conflicto, milagro ni esquela emotiva, pon "es_relevante": false.

Devuelve SOLO JSON:
{
  "es_relevante": true,
  "motivo_descarte": "",
  "periodico": "Nombre de la cabecera",
  "fecha_publicacion": "DD/MM/AAAA",
  "analisis": [
    {
      "cofradia": "Nombre exacto de la cofradía de Murcia o 'Cabildo / General'",
      "resumen": "Resumen riguroso basado SOLO en el documento",
      "anecdota": "El suceso, accidente, conflicto, gesto emotivo o cita literal « » más potente",
      "valoracion": 9
    }
  ]
}
"""


def _limpiar(txt: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn").lower().strip()


def _slug(txt: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", _limpiar(txt)).strip("_")[:32]


def _es_otro_municipio(txt: str) -> bool:
    t = _limpiar(txt)
    if not t:
        return False
    t_eval = re.sub(r"diocesis de cartagena|obispado de cartagena|region de murcia", " ", t)
    if not any(re.search(rf"\b{re.escape(m)}\b", t_eval) for m in OTROS_MUNICIPIOS):
        return False
    return not any(c in t_eval for c in MARCADORES_MURCIA)


def _norm_fecha(f_str: str) -> str:
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", str(f_str or "").strip())
    return f"{int(m.group(1)):02d}/{int(m.group(2)):02d}/{int(m.group(3)):04d}" if m else ""


def _clave_cofradia(obj: str) -> str:
    t = _limpiar(obj)
    for k, pats in (
        ("amparo", ("amparo", "nicolas")), ("fe", ("capuchino", "cofradia de la fe")),
        ("caridad", ("caridad",)), ("esperanza", ("esperanza", "san pedro")),
        ("perdon", ("perdon", "antolin")), ("salud", ("salud",)),
        ("yacente", ("yacente", "soledad", "san juan de dios")),
        ("rescate", ("rescate", "san juan")), ("sangre", ("sangre", "colorao")),
        ("refugio", ("refugio", "silencio")), ("jesus", ("jesus", "salzillo", "nazareno")),
        ("misericordia", ("misericordia", "san esteban")), ("servitas", ("servitas", "angustias")),
        ("sepulcro", ("sepulcro", "entierro")), ("resucitado", ("resucitado", "resurreccion")),
    ):
        if any(p in t for p in pats):
            return k
    return "otros"


def _tiene_senal_suceso_o_emocion(txt: str) -> bool:
    t = _limpiar(txt)
    if not t:
        return False
    rx = re.compile(
        r"\b(cama|enferm[oa]?|lecho|volc[oó]|accidente|suelo|se cay[oó]|desplom|rotura|"
        r"esquela|fallec|compa[ñn]er|guardia civil|acera|mot[ií]n|revuelt|tumult|"
        r"desaloj|saetas?|c[oó]lera|c[aá]rcel|reclus|suspend|incendi|alarma)\b"
    )
    return bool(rx.search(t))


def _sesion():
    s = cffi_requests.Session(impersonate="chrome")
    s.headers.update({"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8", "Accept-Language": "es-ES,es;q=0.9"})
    return s


def _buscar_la_verdad(s, q_raw: str, pag: int, mem: set) -> tuple[list[dict], int]:
    q_clean = re.sub(r'\b(?:OR|AND)\b|"', " ", q_raw)
    q_clean = re.sub(r"\s+", " ", q_clean).strip()
    docs, vistos, raw_hits = [], set(), 0
    try:
        r = s.get(f"https://hemeroteca.laverdad.es/buscador?query={quote(q_clean)}&page={pag}&edition=MUR", timeout=14)
        if r.status_code != 200:
            return [], 0
        soup = BeautifulSoup(r.text, "html.parser")
        for a in soup.find_all("a", href=True):
            h = a["href"].strip()
            m = re.match(r"^/?(\d{2})/(\d{2})/(\d{4})/(\d+)/[a-f0-9]+\.html(?:\?subedition=[A-Z]+)?", h)
            if not m or h in vistos or any(x in h for x in ("subedition=CT", "subedition=AL", "subedition=AB")):
                continue
            vistos.add(h)
            raw_hits += 1
            dd, mm, yyyy, pnum = m.groups()
            f_pista = f"{dd}/{mm}/{yyyy}"
            clave = f"LV:{f_pista}:p{pnum}:{h.split('?')[0].split('/')[-1]}"
            if clave in mem:
                continue
            pista = re.sub(r"\s+", " ", (a.find_parent(["article", "div", "li"]) or a).get_text(" ", strip=True))[:280]
            if _es_otro_municipio(pista):
                continue
            docs.append({
                "clave_doc": clave, "origen": "LV", "fuente": "La Verdad", "pagina": pnum,
                "url_pagina": "https://hemeroteca.laverdad.es" + ("" if h.startswith("/") else "/") + h,
                "fecha_pista": f_pista, "pista": f"La Verdad {f_pista} Pág {pnum} | {pista}",
            })
    except Exception:
        pass
    return docs, raw_hits


def _buscar_archivo_murcia_y_regmurcia(s, q_raw: str, pag: int, mem: set) -> tuple[list[dict], int]:
    pals = [w for w in _limpiar(re.sub(r'"|\b(?:OR|AND)\b', " ", q_raw)).split() if w not in STOP_WORDS and len(w) > 2][:4]
    q_p = " ".join(pals)
    if not q_p:
        return [], 0
    offset = (max(1, pag) - 1) * 10
    docs, raw_hits = [], 0

    for base_u, fuente_n, pref in (
        ("https://archivo.murcia.es/fondos", "Archivo Municipal de Murcia", "AM"),
        ("http://hemeroteca.regmurcia.com", "Hemeroteca RegMurcia", "RM"),
    ):
        try:
            r = s.get(f"{base_u}/results.vm?o=AND&w={quote(q_p)}&f=text&l=12&t=%2Bcreation&g=pages&s={offset}&lang=es", timeout=12)
            if r.status_code != 200:
                continue
            matches = list(re.finditer(r'href=["\']([^"\']*(?:viewer|page|issue)\.vm[^"\']*)["\']', r.text, re.I))
            raw_hits += len(matches)
            for idx, m in enumerate(matches[:10]):
                full = urljoin(base_u + "/", m.group(1).replace("&amp;", "&"))
                qs = parse_qs(urlparse(full).query)
                did, pg = (qs.get("id") or [None])[0], (qs.get("page") or ["1"])[0]
                if not did or not did.isdigit():
                    continue
                clave = f"{pref}:{did}_{pg}"
                if clave in mem:
                    continue
                fin_t = matches[idx + 1].start() if idx + 1 < len(matches) else min(len(r.text), m.end() + 500)
                pista = html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text[m.end():fin_t]))).strip()[:280]
                if _es_otro_municipio(pista):
                    continue
                mf = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", pista)
                docs.append({
                    "clave_doc": clave, "origen": pref, "fuente": fuente_n, "pagina": pg,
                    "url_img": f"{base_u}/medium.raw?id={did}&page={pg}",
                    "fecha_pista": _norm_fecha(mf.group(1)) if mf else "",
                    "pista": f"{fuente_n} | {pista}",
                })
        except Exception:
            pass
    return docs, raw_hits


def _buscar_web_y_carm(s, q_raw: str, pag: int, mem: set) -> tuple[list[dict], int]:
    docs, raw_hits = [], 0
    q_clean = re.sub(r'"|\b(?:OR|AND)\b', " ", q_raw)
    q_clean = re.sub(r"\s+", " ", q_clean).strip()
    if DDGS is not None and pag == 1:
        try:
            q_w = f"{q_clean} (site:laverdad.es OR site:laopiniondemurcia.es OR site:regmurcia.com)"
            for it in list(DDGS(timeout=12).text(q_w, region="es-es", max_results=6)):
                u = (it.get("href") or it.get("url") or "").split("?")[0].strip()
                tit = (it.get("title") or "").strip()
                body = (it.get("body") or "").strip()
                if not u.startswith("http") or _es_otro_municipio(f"{u} {tit} {body}"):
                    continue
                raw_hits += 1
                clave = f"WEB:{u.rstrip('/').split('/')[-1][:40]}"
                if clave in mem:
                    continue
                mf = re.search(r"/(\d{4})/(\d{2})/(\d{2})/", u)
                fp = f"{mf.group(3)}/{mf.group(2)}/{mf.group(1)}" if mf else ""
                docs.append({
                    "clave_doc": clave, "origen": "WEB",
                    "fuente": "La Opinión de Murcia" if "laopinion" in u else ("La Verdad" if "laverdad" in u else "RegMurcia"),
                    "pagina": "1", "url_web": u, "fecha_pista": fp, "pista": f"{tit} | {body[:180]}",
                })
        except Exception:
            pass
    try:
        r = s.get("https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo", params={"campo_busqueda": q_clean, "filtro_radio": "con_imagenes", "idses": "0", "pagina": str(pag), "num_docs_pagina": "10"}, timeout=14)
        if r.status_code == 200:
            for tr in BeautifulSoup(r.text, "html.parser").find_all("tr"):
                img = tr.find("img", src=re.compile(r"archivoconsulta\.carm\.es/.*\.jpg", re.I))
                if not img:
                    continue
                iu = img["src"].strip()
                raw_hits += 1
                clave = f"CARM:{iu.split('/')[-1]}"
                if clave in mem:
                    continue
                txt = " | ".join(td.get_text(" ", strip=True) for td in tr.find_all("td") if td.get_text(strip=True))[:260]
                if _es_otro_municipio(txt):
                    continue
                mf = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", txt)
                docs.append({
                    "clave_doc": clave, "origen": "CARM", "fuente": "Archivo General Región de Murcia",
                    "pagina": "1", "url_img": iu, "fecha_pista": _norm_fecha(mf.group(1)) if mf else "", "pista": txt,
                })
    except Exception:
        pass
    return docs, raw_hits


def _descargar_candidato(s, doc: dict):
    if doc["origen"] == "LV":
        try:
            rp = s.get(doc["url_pagina"], timeout=14)
            if rp.status_code != 200:
                return None, None, None
            for up in re.findall(r'href=["\'](https://hemeroteca\.laverdad\.es/files/download/[^"\']+\.pdf)["\']', rp.text, re.I):
                rf = s.get(up, headers={"Referer": doc["url_pagina"]}, timeout=20)
                if rf.status_code == 200 and rf.content.startswith(b"%PDF") and len(rf.content) > 4000:
                    if pymupdf is not None:
                        try:
                            pd = pymupdf.open(stream=rf.content, filetype="pdf")
                            txt = " ".join(pg.get_text("text") or "" for pg in pd)
                            pd.close()
                            if len(txt) > 500 and (_es_otro_municipio(txt) or not _tiene_senal_suceso_o_emocion(txt)):
                                return None, None, "DESCARTADO_SIN_SENAL"
                        except Exception:
                            pass
                    return rf.content, "pdf", "application/pdf"
            for ui in re.findall(r'(?:src|href)=["\']((?:https?:)?//static\.laverdad\.es/hpdf/img/[^"\']+\.jpg)["\']', rp.text, re.I):
                ui_f = ("https:" + ui) if ui.startswith("//") else ui
                ri = s.get(ui_f, headers={"Referer": doc["url_pagina"]}, timeout=15)
                if ri.status_code == 200 and ri.content.startswith(b"\xff\xd8\xff"):
                    return ri.content, "jpg", "image/jpeg"
        except Exception:
            pass
    elif doc["origen"] == "WEB":
        try:
            rw = s.get(doc["url_web"], timeout=14)
            if rw.status_code == 200 and len(rw.text) > 500:
                soup = BeautifulSoup(rw.text, "html.parser")
                tit = soup.find("h1").get_text(" ", strip=True) if soup.find("h1") else doc["fuente"]
                cpo = (trafilatura.extract(rw.text, include_comments=False) or "") if trafilatura else ""
                if len(cpo) < 150:
                    cpo = "\n\n".join(p.get_text(" ", strip=True) for p in soup.find_all("p") if len(p.get_text(strip=True)) > 35)
                if len(cpo) < 180 or _es_otro_municipio(f"{tit} {cpo[:600]}") or not _tiene_senal_suceso_o_emocion(f"{tit} {cpo}"):
                    return None, None, "DESCARTADO_SIN_SENAL"
                if pymupdf is not None:
                    pdf = pymupdf.open()
                    pg = pdf.new_page(width=595, height=842)
                    pg.insert_textbox(pymupdf.Rect(42, 38, 553, 86), f"{doc['fuente'].upper()} • {doc.get('fecha_pista','')}\n{doc['url_web']}", fontsize=9.5, fontname="hebo", color=(0.42, 0.11, 0.10))
                    pg.insert_textbox(pymupdf.Rect(42, 95, 553, 175), tit, fontsize=15, fontname="hebo", color=(0.12, 0.12, 0.12))
                    pg.insert_textbox(pymupdf.Rect(42, 182, 553, 800), cpo[:4800], fontsize=10.5, fontname="helv", color=(0.15, 0.15, 0.15))
                    return pdf.tobytes(), "pdf", "application/pdf"
        except Exception:
            pass
    elif doc.get("url_img"):
        try:
            ri = s.get(doc["url_img"], timeout=16)
            if ri.status_code == 200 and len(ri.content) > 3500:
                if ri.content.startswith(b"%PDF"):
                    return ri.content, "pdf", "application/pdf"
                if ri.content.startswith(b"\xff\xd8\xff"):
                    return ri.content, "jpg", "image/jpeg"
        except Exception:
            pass
    return None, None, None


def _subir_drive(contenido: bytes, nombre: str, mime: str) -> str:
    if not DRIVE_UPLOAD_URL:
        return ""
    try:
        pay = {
            "folderId": DRIVE_FOLDER_ID, "fileName": nombre,
            "mimeType": mime, "fileBase64": base64.b64encode(contenido).decode("utf-8"),
        }
        if WEBAPP_SECRET:
            pay["secret"] = WEBAPP_SECRET
        r = requests.post(DRIVE_UPLOAD_URL, json=pay, timeout=(10, 28))
        if r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            return str(d.get("url") or (f"https://drive.google.com/file/d/{d['id']}/view" if d.get("id") else ""))
    except Exception:
        pass
    return ""


def main():
    inicio = time.time()
    print("==========================================================")
    print("  BOT CAZADOR DE SUCESOS, ACCIDENTES Y EMOCIONES (MURCIA)")
    print(f"  Tema forzado: {TEMA_LIBRE or 'Rotación automática 4 ejes'}")
    print("==========================================================")

    sa_json = json.loads(SA_KEY_RAW)
    creds = service_account.Credentials.from_service_account_info(sa_json, scopes=["https://www.googleapis.com/auth/spreadsheets"])
    sheets_svc = build("sheets", "v4", credentials=creds)

    hem_rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A2:H").execute().get("values", [])
    existentes = {str(r[0]).strip() for r in hem_rows if r and r[0]}
    registrados = {(_norm_fecha(r[1] if len(r) > 1 else ""), _limpiar(r[2] if len(r) > 2 else ""), _clave_cofradia(r[3] if len(r) > 3 else "")) for r in hem_rows if r and len(r) > 1}

    mem_rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_MEMORIA}'!A2:A").execute().get("values", [])
    mem_vistos = {str(r[0]).strip() for r in mem_rows if r and r[0]}

    cur_rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A2:F").execute().get("values", [])
    cursores = {str(r[0]).strip(): {"fila": idx + 2, "pag": max(1, int(r[2])) if len(r) > 2 and str(r[2]).isdigit() else 1} for idx, r in enumerate(cur_rows) if r and r[0]}

    tareas = [("tema_libre", [TEMA_LIBRE])] if TEMA_LIBRE else MISIONES_CAZA
    s = _sesion()
    guardados, ia_calls = 0, 0

    for eje, queries in tareas:
        for q in queries:
            if guardados >= MAX_GUARDADOS_TURNO or ia_calls >= MAX_CONSULTAS_IA or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                break
            ckey = f"CAZADOR|{eje}|{_slug(q)}"
            cinfo = cursores.get(ckey, {"fila": None, "pag": 1})
            pag = 1 if cinfo["pag"] > MAX_PAGINAS_CURSOR else cinfo["pag"]
            print(f"\n🔎 [{eje}] '{q}' | Pág: {pag}")

            c_lv, r_lv = _buscar_la_verdad(s, q, pag, mem_vistos)
            c_am, r_am = _buscar_archivo_murcia_y_regmurcia(s, q, pag, mem_vistos)
            c_wb, r_wb = _buscar_web_y_carm(s, q, pag, mem_vistos)
            cands = sorted(c_lv + c_am + c_wb, key=lambda d: 0 if _tiene_senal_suceso_o_emocion(d.get("pista", "")) else 1)

            raw_tot = r_lv + r_am + r_wb
            if not cands:
                pag_sig = (pag + 1) if (raw_tot > 0 and pag < MAX_PAGINAS_CURSOR) else 1
                vals_c = [ckey, 1900, pag_sig, "", "AVANZANDO_VISTOS" if raw_tot > 0 else "SIN_NUEVOS", datetime.now().strftime("%Y-%m-%d %H:%M")]
                if cinfo["fila"]:
                    sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A{cinfo['fila']}:F{cinfo['fila']}", valueInputOption="RAW", body={"values": [vals_c]}).execute()
                else:
                    sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A:F", valueInputOption="RAW", body={"values": [vals_c]}).execute()
                continue

            for doc in cands[:8]:
                if guardados >= MAX_GUARDADOS_TURNO or ia_calls >= MAX_CONSULTAS_IA or (time.time() - inicio) > MAX_SEGUNDOS_TURNO:
                    break
                clave_d = doc["clave_doc"]
                if clave_d in mem_vistos:
                    continue

                cont, ext, mime = _descargar_candidato(s, doc)
                if mime == "DESCARTADO_SIN_SENAL":
                    mem_vistos.add(clave_d)
                    sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_MEMORIA}'!A:E", valueInputOption="RAW", body={"values": [[clave_d, "CAZADOR", doc.get("fecha_pista", ""), "DESCARTADO_SIN_SENAL", datetime.now().strftime("%Y-%m-%d %H:%M")]]}).execute()
                    continue
                if not cont:
                    continue

                prompt = PROMPT_CAZADOR_SUCESOS.replace("{termino}", q).replace("{pista_archivo}", doc.get("pista", ""))
                ia_calls += 1
                res = ia_comite.analizar_documento_multimotor(cont, mime, prompt, inicio=inicio, max_seg=MAX_SEGUNDOS_TURNO)
                if not res:
                    continue
                if not res.get("es_relevante", False):
                    mem_vistos.add(clave_d)
                    sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_MEMORIA}'!A:E", valueInputOption="RAW", body={"values": [[clave_d, "CAZADOR", doc.get("fecha_pista", ""), "DESCARTADO_IA", datetime.now().strftime("%Y-%m-%d %H:%M")]]}).execute()
                    continue

                f_doc = res.get("fecha_publicacion") or doc.get("fecha_pista") or "01/01/1900"
                f_norm = _norm_fecha(f_doc)
                per = res.get("periodico") or doc["fuente"]
                per_l = _limpiar(per)

                filas_ok = [it for it in (res.get("analisis") or []) if (f_norm, per_l, _clave_cofradia(it.get("cofradia", ""))) not in registrados]
                if not filas_ok:
                    mem_vistos.add(clave_d)
                    continue

                m_f = re.match(r"(\d{2})/(\d{2})/(\d{4})", f_norm)
                base_n = f"{int(m_f.group(1))}-{int(m_f.group(2))}-{m_f.group(3)}.{ext}" if m_f else f"cazador_{int(time.time())}.{ext}"
                nom = base_n
                ord_n = 1
                while nom in existentes:
                    nom = f"{ord_n}-{base_n}"
                    ord_n += 1

                url_dr = _subir_drive(cont, nom, mime)
                ahora_h = datetime.now().strftime("%d/%m/%Y %H:%M")
                filas_sheet = []
                for it in filas_ok:
                    cof_s = it.get("cofradia", "Cabildo / General")
                    val_n = max(7, min(10, int(re.search(r"\d+", str(it.get("valoracion", 9))).group()))) if re.search(r"\d+", str(it.get("valoracion", 9))) else 9
                    filas_sheet.append([nom, f_doc, per, cof_s, it.get("resumen", ""), it.get("anecdota", ""), val_n, "SIN USAR", f"BOT-CAZADOR ({ahora_h})", url_dr])
                    registrados.add((f_norm, per_l, _clave_cofradia(cof_s)))

                sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_DATOS}'!A:J", valueInputOption="RAW", body={"values": filas_sheet}).execute()
                existentes.add(nom)
                mem_vistos.add(clave_d)
                sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_MEMORIA}'!A:E", valueInputOption="RAW", body={"values": [[clave_d, "CAZADOR", f_norm, "GUARDADO", datetime.now().strftime("%Y-%m-%d %H:%M")]]}).execute()
                guardados += 1
                print(f"   ★ [JOYA CAZADA {guardados}/{MAX_GUARDADOS_TURNO}] {nom} | {per} ({f_doc})")

            vals_u = [ckey, 1900, pag + 1, "", "ACTIVO", datetime.now().strftime("%Y-%m-%d %H:%M")]
            if cinfo["fila"]:
                sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A{cinfo['fila']}:F{cinfo['fila']}", valueInputOption="RAW", body={"values": [vals_u]}).execute()
            else:
                sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_CURSORES}'!A:F", valueInputOption="RAW", body={"values": [vals_u]}).execute()

    print(f"\n[FIN CAZADOR DE SUCESOS] Joyas guardadas: {guardados}")


if __name__ == "__main__":
    main()
