import hashlib
import io
import re
import time
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup

try:
    import pymupdf
except Exception:
    pymupdf = None

try:
    from rapidfuzz import fuzz as rf_fuzz
except Exception:
    rf_fuzz = None

try:
    from ddgs import DDGS
except Exception:
    DDGS = None

try:
    import trafilatura
except Exception:
    trafilatura = None

TAB_LAGUNAS = "Salzillo_Lagunas"
TAB_HEM_CRUCE = "Salzillo_Hemeroteca_Cruce"

ANIO_MIN = 1698
ANIO_MAX = 1835
ANIO_MAX_EXT = 1945

DOMINIOS_ABIERTOS_FIABLES = (
    "regmurcia.com",
    "archivogeneral.carm.es",
    "digitum.um.es",
    "dialnet.unirioja.es",
    "prensahistorica.mcu.es",
    "bvpb.mcu.es",
    "hispana.mcu.es",
    "hemerotecadigital.bne.es",
    "bdh.bne.es",
    "pares.mcu.es",
    "ceres.mcu.es",
    "museosalzillo.es",
    "archivodemurcia.es",
    "bibliotecaregional.carm.es",
    "cervantesvirtual.com",
    "redalyc.org",
    "scielo.es",
)

HITOS_RASTREO_BUSQUEDA = [
    (1698, 1707, "ORIGEN_FAMILIA", "Nicolás Salzillo e Isabel Alcaraz: llegada a Murcia, dote y bautismo de Francisco (1707)", [
        "(nicolas AND (salzillo OR zarzillo OR sarcillo OR salcillo))",
        '("Isabel Alcaraz" OR alcaraz) AND (salzillo OR zarzillo OR sarcillo)',
    ]),
    (1708, 1727, "ORIGEN_FAMILIA", "Taller de Nicolás, muerte/testamento (1727) y hermanos (Patricio, José Antonio, Inés, Francisca, Dionisio)", [
        "(salzillo OR zarzillo OR sarcillo) AND (testamento OR dote OR particion OR almoneda)",
        '(patricio OR "Jose Antonio" OR ines OR francisca OR dionisio) AND (salzillo OR zarzillo OR salcillo)',
    ]),
    (1728, 1745, "VIDA_PERSONAL", "Asunción del taller por Francisco, matrimonio con Juana Taibilla/Taivilla/Vallejos e hijas", [
        "juana AND (taibilla OR taivilla OR taybilla OR tayuilla OR vallejo OR vallejos)",
        "(francisco OR salzillo OR zarzillo) AND (dote OR arras OR capitulaciones OR matrimonio)",
    ]),
    (1746, 1765, "PATRIMONIO_SEDA", "Expansión patrimonial, morerales, compras de hoja de morera y barracas con andanas de cría de seda", [
        "(salzillo OR zarzillo OR salcillo) AND (seda OR morera OR moreral OR andana OR simiente OR barraca)",
        "(salzillo OR zarzillo OR salcillo) AND (urdienca OR cobatillas OR arboleja OR belchi OR churra)",
    ]),
    (1760, 1783, "TALLER_DISCIPULOS", "Aprendices, oficiales, Roque López y cartas de aprendizaje del obrador", [
        '("Roque Lopez" OR aprendiz OR aprendizaje OR oficial) AND (salzillo OR zarzillo OR escultor)',
    ]),
    (1778, 1785, "VIDA_PERSONAL", "Últimos años, enfermedad, testamento, codicilo, entierro en Capuchinas e inventario post-mortem (1783)", [
        "(salzillo OR zarzillo OR salcillo) AND (testamento OR codicilo OR inventario OR particion OR defuncion OR entierro)",
    ]),
    (1784, 1835, "PATRIMONIO_SEDA", "Herederos de Francisco Salzillo y Juana Vallejos, ventas, particiones y destino del taller", [
        "(herederos AND (salzillo OR zarzillo OR salcillo))",
        "(salzillo OR zarzillo OR salcillo) AND (almoneda OR tasacion OR venta OR particion)",
    ]),
]

CONSULTAS_AMPLIADAS_SALZILLO_CARM = [
    ("salzillo OR zarzillo OR sarcillo OR salcillo OR saltillo OR salsillo OR zarcillo OR sarzillo OR salzilo OR salrillo", "Variantes Salzillo"),
    ("Francisco AND (salzillo OR zarzillo OR salcillo OR zarcillo OR sarcillo)", "Francisco Salzillo"),
    ("Nicolas AND (salzillo OR zarzillo OR salcillo OR zarcillo OR sarcillo)", "Nicolás Salzillo"),
    ("(Isabel AND Alcaraz) OR (alcaraz AND (salzillo OR zarzillo OR sarcillo))", "Isabel Alcaraz / Origen"),
    ('(Patricio OR "Jose Antonio" OR Ines OR Francisca OR Dionisio) AND (salzillo OR zarzillo OR salcillo OR sarcillo)', "Hermanos Salzillo"),
    ("Juana AND (taibilla OR taivilla OR taybilla OR tayuilla OR vallejo OR vallejos)", "Juana Taibilla/Vallejos"),
    ('("Roque Lopez" OR aprendizaje OR aprendiz) AND (salzillo OR zarzillo OR salcillo)', "Roque López / Aprendices"),
    ("(salzillo OR zarzillo OR salcillo) AND (seda OR morera OR moreral OR andana OR simiente OR lienzo OR vestir OR tunica)", "Seda / Vestimenta Taller"),
    ("alcance_con: sal*illo", "alcance:sal*illo"),
    ("titulo_completo: sal*illo", "titulo:sal*illo"),
]

_SERIES_MODERNAS_EXC = ("iax,", "educacion_", "dip,", "gob,", "jef,", "aiss,", "trg,", "pol,", "aud,", "fis,", "mil,", "jus,", "jta,")
_PALABRAS_BASURA = (
    "tribunal de responsabilidades", "causa general", "sobreseido", "sentencia recaida",
    "juzgado de instruccion", "ayuda para el buscador", "expediente personal",
    "reemplazo", "quintas", "falange", "auxilio social", "prision provincial",
    "boletin oficial de la provincia",
)

_KEYWORDS_MATERIAL_HEMEROTECA = (
    "enlienz", "lienzo", "tela natural", "de vestir", "maniqui", "talla completa", "talla entera",
    "tunica", "manto", "seda", "terciopelo", "brocado", "raso", "estofado", "encarnad", "policrom",
    "peana", "dorado", "peluca", "restaur", "1936", "1937", "1938", "1939", "1940", "guerra",
    "mutilad", "quemad", "destruid", "desaparecid", "caida", "cayo", "accidente", "rotura",
    "roto", "ala", "palmera", "museo salzillo", "jesus nazareno", "oracion en el huerto",
    "prendimiento", "flagelacion", "veronica", "santa mujer", "dolorosa", "san juan",
    "angustias", "cristo de la agonia", "san pedro", "san miguel", "santa clara", "roque lopez",
    "belen", "indalecio", "columna", "librilla", "orihuela", "almeria",
)

_ALIAS_OBRAS_SALZILLO = (
    ("oracion en el huerto", ("oracion", "huerto", "angel", "palmera", "apostoles durmientes")),
    ("prendimiento", ("prendimiento", "beso de judas", "malco")),
    ("flagelacion", ("flagelacion", "azotes", "sayones")),
    ("veronica", ("veronica", "santa mujer", "pano de la veronica")),
    ("caida", ("la caida", "caida", "cirineo")),
    ("san juan", ("san juan", "san juan evangelista")),
    ("dolorosa", ("la dolorosa", "dolorosa", "nuestra senora de los dolores")),
    ("jesus nazareno", ("jesus nazareno", "nuestro padre jesus", "titular de jesus")),
    ("angustias", ("angustias", "virgen de las angustias", "servitas")),
    ("cristo de la agonia", ("cristo de la agonia", "agonia")),
    ("belen", ("belen", "nacimiento", "riquelme")),
    ("san indalecio", ("indalecio", "almeria")),
    ("columna de librilla", ("columna", "librilla")),
    ("san pedro", ("san pedro", "parroquia de san pedro")),
    ("san miguel", ("san miguel", "capilla mayor")),
    ("purisima", ("purisima", "concepcion")),
)

_ACTORES_IGNORAR = {
    "don", "dona", "herederos", "heredero", "viuda", "convento", "monasterio", "iglesia",
    "parroquia", "cofradia", "hermandad", "cabildo", "ayuntamiento", "ciudad", "murcia",
    "vendedor", "comprador", "arrendador", "arrendatario", "otorgante", "beneficiario",
    "ilegible", "francisco", "salzillo", "zarzillo", "sarcillo", "salcillo", "zarcillo",
    "joseph", "jose", "antonio", "maria", "juana", "nicolas", "luis", "thomas", "manuel",
    "diego", "pedro", "juan", "andres", "rodrigo", "agustin", "jacinto", "sebastian",
    "vecino", "vecina", "escrito", "maestro", "fabriquero", "senor", "senora", "nuestra",
}


def _limpiar(txt: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(txt or ""))
        if unicodedata.category(c) != "Mn"
    ).lower().strip()


def _url_carm_busqueda(query: str, solo_imagenes: bool = False) -> str:
    radio = "con_imagenes" if solo_imagenes else "todos"
    return (
        "https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo"
        f"?campo_busqueda={quote(query)}&filtro_radio={radio}&idses=0&pagina=1&num_docs_pagina=50"
    )


def _es_basura_carm(txt: str) -> bool:
    t = _limpiar(txt)
    if any(p in t for p in _SERIES_MODERNAS_EXC) or any(p in t for p in _PALABRAS_BASURA):
        return True
    sin_sig = re.sub(r"\b(?:NOT|CAJ|LEG|IAX|PLANERO|HACIENDA|DOC|EXP)[,_/ -]*\d+[^\s|;]*", " ", txt, flags=re.I)
    return bool(re.search(r"\b(18[4-9]\d|19\d{2}|20[0-2]\d)\b", sin_sig))


def _extraer_anio_carm(txt: str) -> int:
    if _es_basura_carm(txt):
        return 0
    limpio = re.sub(r"\b(?:NOT|CAJ|LEG|IAX|PLANERO|HACIENDA|DOC|EXP)[,_/ -]*\d+[^\s|;]*", " ", txt, flags=re.I)
    m_f = re.search(r"\b\d{1,2}[/-]\d{1,2}[/-](169\d|17\d{2}|18[0-3]\d)\b", limpio)
    if m_f:
        return int(m_f.group(1))
    m_y = re.search(r"\b(169[89]|17\d{2}|18[0-3]\d)\b", limpio)
    return int(m_y.group(1)) if m_y else 0


def _extraer_anio_flexible(txt: str, default: int = 1780) -> int:
    m = re.search(r"\b(169[89]|17\d{2}|18\d{2}|19[0-4]\d)\b", str(txt or ""))
    return int(m.group(1)) if m else default


def _enviar_formulario_html(s, url_form: str, termino: str, campos_preferidos: tuple[str, ...] = ()) -> tuple[str, str]:
    """Lee el formulario HTML real del portal (inputs ocultos/sesión) y lo envía automáticamente."""
    try:
        r0 = s.get(url_form, timeout=(8, 16))
        if r0.status_code != 200 or len(r0.text) < 400:
            return "", url_form
        soup = BeautifulSoup(r0.text, "html.parser")
        form_elegido = None
        for fm in soup.find_all("form"):
            inps = fm.find_all(["input", "select"])
            if any((i.get("type") or "text").lower() in ("text", "search") for i in inps):
                form_elegido = fm
                break
        if form_elegido is None:
            return r0.text, str(getattr(r0, "url", url_form))

        action = urljoin(str(getattr(r0, "url", url_form)), form_elegido.get("action") or url_form)
        method = str(form_elegido.get("method") or "get").lower()
        payload = {}
        campo_texto = ""

        for el in form_elegido.find_all(["input", "select"]):
            nom = (el.get("name") or "").strip()
            if not nom:
                continue
            if el.name == "select":
                opts = el.find_all("option")
                sel = next((o for o in opts if o.has_attr("selected")), opts[0] if opts else None)
                payload[nom] = (sel.get("value") if (sel and sel.has_attr("value")) else (sel.get_text(strip=True) if sel else ""))
                continue
            tp = (el.get("type") or "text").lower()
            if tp in ("submit", "button", "reset", "image", "file"):
                continue
            if tp in ("checkbox", "radio"):
                if el.has_attr("checked"):
                    payload[nom] = el.get("value") or "on"
                continue
            val = el.get("value") or ""
            payload[nom] = val
            if tp in ("text", "search") and not campo_texto:
                if not campos_preferidos or any(cp in nom.lower() for cp in campos_preferidos):
                    campo_texto = nom

        if not campo_texto:
            for el in form_elegido.find_all("input"):
                if (el.get("type") or "text").lower() in ("text", "search") and el.get("name"):
                    campo_texto = el["name"].strip()
                    break
        if not campo_texto:
            return r0.text, action

        payload[campo_texto] = termino
        hdrs = {"Referer": str(getattr(r0, "url", url_form))}
        if method == "post":
            r1 = s.post(action, data=payload, headers=hdrs, timeout=(10, 22))
        else:
            r1 = s.get(action, params=payload, headers=hdrs, timeout=(10, 22))
        if r1.status_code == 200:
            return r1.text, str(getattr(r1, "url", action))
    except Exception:
        pass
    return "", url_form


def asegurar_pestanas_lagunas(sheets_svc, sheet_id: str, sheets_exec_fn) -> dict:
    meta = sheets_exec_fn(sheets_svc.spreadsheets().get(spreadsheetId=sheet_id))
    ids = {s["properties"]["title"]: s["properties"]["sheetId"] for s in meta.get("sheets", [])}
    esquemas = {
        TAB_LAGUNAS: [
            "ID_Laguna", "Eje_Biografico", "Anio_Inicio", "Anio_Fin", "Prioridad",
            "Motivo_Laguna", "Query_Sugerida", "Fuente_Archivo", "URL_Consulta",
            "Resultados_Encontrados", "Estado", "Fecha_Deteccion",
        ],
        TAB_HEM_CRUCE: [
            "ID_Cruce", "Origen_Pestana", "Fila_Origen", "Anio", "Fecha",
            "Periodico_Fuente", "Archivo_Signatura", "Obra_Salzillo_Match",
            "Score_Match", "Etiquetas_Materiales", "Resumen_Extracto",
            "Cita_Literal", "URL_Drive", "Estado_Validacion",
        ],
    }
    for nom, cols in esquemas.items():
        if nom not in ids:
            resp = sheets_exec_fn(sheets_svc.spreadsheets().batchUpdate(
                spreadsheetId=sheet_id,
                body={"requests": [{"addSheet": {"properties": {"title": nom}}}]},
            ))
            ids[nom] = resp["replies"][0]["addSheet"]["properties"]["sheetId"]
            sheets_exec_fn(sheets_svc.spreadsheets().values().update(
                spreadsheetId=sheet_id, range=f"'{nom}'!A1",
                valueInputOption="RAW", body={"values": [cols]},
            ))
    return ids


def _extraer_protocolos_vecinos(docs_rows: list, props_rows: list, obras_rows: list) -> list[tuple[int, str]]:
    cajas = {}
    for r, idx_a, idx_s in (
        *[(x, 1, 3) for x in (docs_rows or [])],
        *[(x, 0, 2) for x in (props_rows or [])],
        *[(x, 0, 2) for x in (obras_rows or [])],
    ):
        if len(r) <= max(idx_a, idx_s):
            continue
        anio = int(r[idx_a]) if str(r[idx_a]).isdigit() else 0
        m = re.search(r"\bNOT,(\d{3,5})\b", str(r[idx_s] or ""), re.I)
        if m and ANIO_MIN <= anio <= ANIO_MAX:
            cajas[int(m.group(1))] = anio

    vecinos, vistos = [], set(cajas.keys())
    for delta in (-1, 1, -2, 2):
        for num, anio in sorted(cajas.items()):
            cand = num + delta
            if cand > 0 and cand not in vistos:
                vistos.add(cand)
                vecinos.append((anio, f"ref_id: NOT,{cand}*"))
            if len(vecinos) >= 16:
                return vecinos
    return vecinos


def _extraer_red_actores_desde_corpus(docs_rows: list, props_rows: list, obras_rows: list) -> list[tuple[str, str]]:
    conteo = {}

    def _contar(texto: str, peso: int = 1):
        for m in re.finditer(r"\b([A-ZÁÉÍÓÚÑ][a-záéíóúñ]{4,}(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{4,})?)\b", str(texto or "")):
            toks = [_limpiar(t) for t in m.group(1).strip().split()]
            if all(t in _ACTORES_IGNORAR for t in toks):
                continue
            if any(t in ("salzillo", "zarzillo", "sarcillo", "salcillo", "murcia", "convento", "parroquia", "calle", "plaza", "pago", "partido", "acequia", "senora", "senor") for t in toks):
                continue
            norm = " ".join(toks)
            if len(norm) >= 5:
                conteo[norm] = conteo.get(norm, 0) + peso

    for r in docs_rows or []:
        if len(r) >= 5:
            _contar(r[4], peso=3)
    for r in props_rows or []:
        if len(r) >= 4:
            _contar(r[3], peso=2)
        if len(r) >= 14:
            _contar(r[13], peso=1)
    for r in obras_rows or []:
        if len(r) >= 6:
            _contar(r[5], peso=2)

    prioritarios = ("taibilla", "taivilla", "vallejos", "alcaraz", "dufau", "villandera", "riquelme", "roque lopez", "pedrinan", "pereniguez", "martinez ros", "blanes")
    top = []
    for nom, sc in sorted(conteo.items(), key=lambda x: x[1], reverse=True):
        if sc >= 2 or any(p in nom for p in prioritarios):
            top.append((nom, f'"{nom}" AND (salzillo OR zarzillo OR sarcillo OR salcillo OR escultor OR moreral OR seda)'))
        if len(top) >= 8:
            break
    return top


def analizar_lagunas_cronologicas(docs_rows: list, props_rows: list, obras_rows: list, indice_rows: list) -> list[dict]:
    por_anio = {}
    for r in docs_rows or []:
        if len(r) >= 2 and str(r[1]).isdigit():
            y = int(r[1])
            if ANIO_MIN <= y <= ANIO_MAX:
                por_anio[y] = por_anio.get(y, 0) + 1

    hoy = datetime.now().strftime("%Y-%m-%d %H:%M")
    lagunas = []

    def _add(eje, a_ini, a_fin, prio, motivo, query, fuente="AGRM_CARM", url_q="", estado="PENDIENTE"):
        lid = "LAG_" + hashlib.md5(f"{eje}|{a_ini}|{a_fin}|{fuente}|{query[:65]}".encode("utf-8")).hexdigest()[:10].upper()
        if any(x["id_laguna"] == lid for x in lagunas):
            return
        lagunas.append({
            "id_laguna": lid, "eje": eje, "anio_ini": a_ini, "anio_fin": a_fin,
            "prioridad": prio, "motivo": motivo, "query": query,
            "fuente": fuente, "url_consulta": url_q, "resultados": 0,
            "estado": estado, "fecha": hoy,
        })

    # 1. Huecos temporales >= 2 años (1698–1785)
    hueco_ini = None
    for y in range(1698, 1786):
        if y not in por_anio:
            if hueco_ini is None:
                hueco_ini = y
        else:
            if hueco_ini is not None and (y - hueco_ini) >= 2:
                a_fin = y - 1
                q = "(salzillo OR zarzillo OR sarcillo OR salcillo OR zarcillo)"
                _add(
                    "HUECO_TEMPORAL", hueco_ini, a_fin,
                    "ALTA" if (1707 <= hueco_ini <= 1784) else "MEDIA",
                    f"Sin documento verificado entre {hueco_ini} y {a_fin} ({a_fin - hueco_ini + 1} años).",
                    q, "AGRM_CARM", _url_carm_busqueda(q, solo_imagenes=False),
                )
            hueco_ini = None

    # 2. Hitos biográficos esenciales
    for a_ini, a_fin, eje, desc, queries in HITOS_RASTREO_BUSQUEDA:
        n_docs = sum(por_anio.get(y, 0) for y in range(a_ini, a_fin + 1))
        if n_docs < 2:
            for q in queries:
                _add(eje, a_ini, a_fin, "ALTA", f"Cobertura baja ({n_docs} doc/s): {desc}", q, "AGRM_CARM", _url_carm_busqueda(q, solo_imagenes=False))

    # 3. Conectores automáticos reales sobre portales nacionales y locales
    _add("CARMESI_AUTOMATICO", ANIO_MIN, 1900, "ALTA", "Partidas bautismo/defunción y documentos Murcia en Proyecto Carmesí.", "Salzillo", "CARMESI", "https://www.regmurcia.com/servlet/s.Sl?METHOD=FRMSENCILLA2&sit=c,373,m,139,serv,Carmesi")
    _add("AMM_ARCHIVO", ANIO_MIN, 1945, "ALTA", "Actas capitulares, padrones y fondos en Archivo Municipal de Murcia (Pandora4).", "Salzillo", "AMM_ARCHIVO", "https://www.archivodemurcia.es/p_pandora4/results.vm?o=&w=Salzillo&f=&l=25&t=%2Bcreation&s=0&c=1&lang=es&view=archivo")
    _add("AMM_HEMEROTECA", 1800, 1945, "ALTA", "Prensa histórica municipal de Murcia sobre obras y restauraciones.", "Salzillo", "AMM_HEMEROTECA", "https://www.archivodemurcia.es/p_pandora4/results.vm?o=&w=Salzillo&f=&l=25&t=%2Bcreation&s=0&c=1&lang=es&view=hemeroteca")
    _add("PARES_AUTOMATICO", ANIO_MIN, 1850, "ALTA", "Expedientes de Francisco y Nicolás Salzillo en PARES (Archivos Estatales).", "Francisco Salzillo", "PARES", "https://pares.mcu.es/ParesBusquedas20/catalogo/search")
    _add("PARES_ORIGEN", 1695, 1735, "ALTA", "Búsqueda previa de Nicolás Salzillo / Alcaraz en PARES.", "Nicolas Salzillo", "PARES", "https://pares.mcu.es/ParesBusquedas20/catalogo/search")
    _add("HISPANA_SRU", ANIO_MIN, 1945, "ALTA", "Recolector nacional Hispana SRU/XML (archivos y bibliotecas españolas).", "Salzillo", "HISPANA_SRU", "https://hispana.mcu.es/i18n/sru/sru.cmd?version=1.1&operation=searchRetrieve&query=Salzillo&maximumRecords=25")
    _add("BVPB_LIBROS", 1780, 1945, "ALTA", "Monografías históricas (Fuentes y Ponte 1900, Sánchez Jara 1929, Escobar) en BVPB.", "Salzillo", "BVPB", "https://bvpb.mcu.es/es/consulta/busqueda.do")
    _add("BVPH_PRENSA", 1777, 1945, "ALTA", "Prensa histórica española (BVPH) sobre enlienzados, accidentes y 1936.", "Salzillo Murcia", "BVPH", "https://prensahistorica.mcu.es/es/consulta/busqueda.do")
    _add("BNE_SPARQL_BDH", 1750, 1945, "ALTA", "BNE Datos Abiertos SPARQL + Biblioteca Digital Hispánica + Hemeroteca.", "Salzillo", "BNE", "https://bdh.bne.es/bnesearch/Search.do")
    _add("CERES_MUSEOS", ANIO_MIN, 1935, "ALTA", "CER.es Museos de España: fichas materiales, medidas y fotos Laurent/1918.", "Salzillo", "CERES", "https://ceres.mcu.es/pages/Main")

    # 4. Digitum UM REST API
    for q_um, mot_um in (
        ("Salzillo testamento inventario protocolo", "Transcripciones de testamento/inventarios en UM."),
        ("Salzillo morerales seda huerta Murcia", "Estudios abiertos sobre patrimonio y seda."),
        ("Salzillo enlienzado policromia vestir escultura", "Materialidad s. XVIII vs enlienzado."),
        ("Salzillo Guerra Civil 1936 restauracion", "Daños 1936–1940 y restauraciones."),
    ):
        _add("DIGITUM_UM_API", ANIO_MIN, 2026, "MEDIA", mot_um, q_um, "DIGITUM_UM", f"https://digitum.um.es/digitum/discover?query={quote(q_um)}")

    # 5. Red de actores y protocolos vecinos (CARM)
    for actor, q_act in _extraer_red_actores_desde_corpus(docs_rows, props_rows, obras_rows):
        _add("RED_ACTORES", ANIO_MIN, ANIO_MAX, "MEDIA", f"Rastreo por actor/escribano recurrente: {actor}.", q_act, "AGRM_CARM", _url_carm_busqueda(q_act, False))
    for anio_v, q_v in _extraer_protocolos_vecinos(docs_rows, props_rows, obras_rows):
        _add("PROTOCOLO_VECINO", max(ANIO_MIN, anio_v - 3), min(ANIO_MAX, anio_v + 3), "MEDIA", f"Legajo vecino de protocolo confirmado (~{anio_v}).", q_v, "AGRM_CARM", _url_carm_busqueda(q_v, False))

    # 6. Web abierta (ddgs + trafilatura) para cazar signaturas citadas NOT,XXXX
    for qw, ejew, motw in (
        ('site:regmurcia.com "Salzillo" ("protocolo" OR "testamento" OR "NOT," OR "moreral" OR "seda")', "CARMESI_WEB", "Signaturas en Proyecto Carmesí."),
        ('site:dialnet.unirioja.es "Francisco Salzillo" ("protocolo" OR "NOT," OR "seda" OR "Roque Lopez" OR "Taibilla")', "DIALNET_WEB", "Artículos en Dialnet con signaturas."),
        ('"Francisco Salzillo" ("NOT," OR "AHPM" OR "AGRM") Murcia protocolo', "SIGNATURAS_WEB", "Signaturas notariales en bibliografía abierta."),
        ('"Salzillo" ("1936" OR "1939" OR "1940") ("destrui" OR "restaur" OR "mutila") Murcia', "GUERRA_WEB", "Daños y restauraciones 1936–1940."),
    ):
        _add(ejew, ANIO_MIN, 2026, "MEDIA", motw, qw, "WEB_ABIERTA", f"https://duckduckgo.com/?q={quote(qw)}")

    return lagunas


# ==============================================================================
# CONECTORES REALES MULTI-ARCHIVO (ENTRADA + BÚSQUEDA + GUARDADO EN ÍNDICE)
# ==============================================================================
def _buscar_carm_paginado(
    s,
    query: str,
    eje: str,
    anio_ini: int,
    anio_fin: int,
    claves_ya: set,
    url_fallback: str,
    max_paginas: int = 3,
    es_sonda_ref_id: bool = False,
    solo_imagenes: bool = True,
) -> list[dict]:
    encontrados = []
    for pag in range(1, max_paginas + 1):
        try:
            params = {
                "campo_busqueda": query,
                "filtro_radio": "con_imagenes" if solo_imagenes else "todos",
                "idses": "0",
                "pagina": str(pag),
                "num_docs_pagina": "100",
            }
            if not es_sonda_ref_id and ANIO_MIN <= anio_ini <= ANIO_MAX:
                params["fecha_ini"] = str(anio_ini)
            if not es_sonda_ref_id and ANIO_MIN <= anio_fin <= ANIO_MAX:
                params["fecha_fin"] = str(anio_fin)

            r = s.get("https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo", params=params, timeout=(8, 18))
            if r.status_code != 200:
                break
            trs = BeautifulSoup(r.text, "html.parser").find_all("tr")
            for tr in trs:
                celdas = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)) for td in tr.find_all("td") if td.get_text(strip=True)]
                if not celdas:
                    continue
                txt = " | ".join(celdas)[:560]
                anio = _extraer_anio_carm(txt)
                if anio == 0 or not (ANIO_MIN <= anio <= ANIO_MAX):
                    continue
                if eje == "HUECO_TEMPORAL" and not (anio_ini <= anio <= anio_fin):
                    continue
                if es_sonda_ref_id:
                    tl = _limpiar(txt)
                    if not any(k in tl for k in ("salz", "zarz", "sarc", "salc", "escult", "retabl", "imagen", "taib", "taiv", "vallej", "moreral", "seda", "alcaraz")):
                        continue
                img = tr.find("img", src=re.compile(r"archivoconsulta\.carm\.es/.*\.jpe?g", re.I))
                if solo_imagenes and not img:
                    continue
                m_sig = re.search(r"\b(NOT,\d+[^\s|;]*|HACIENDA,\d+[^\s|;]*|CAJ,\d+[^\s|;]*|LEG,\d+[^\s|;]*|[A-Z]{2,8},\d+[^\s|;]*)", txt)
                sig = m_sig.group(1) if m_sig else re.sub(r"\W+", "_", txt[:36])
                det_url = ""
                for a in tr.find_all("a", href=True):
                    h = a["href"].strip()
                    if h and not h.lower().startswith("javascript:") and h != "#":
                        det_url = h if h.startswith("http") else f"https://archivo.carm.es/ArchivoGeneral/{h.lstrip('/')}"
                        break
                m_id = re.search(r"[?&]id=(\d+)", det_url)
                clave = f"CARM:{sig}:{anio}:{m_id.group(1) if m_id else hashlib.md5(txt.encode('utf-8')).hexdigest()[:8]}"
                if clave in claves_ya:
                    continue
                claves_ya.add(clave)
                encontrados.append({
                    "clave_doc": clave, "anio": anio, "signatura": sig,
                    "grafia": f"LAGUNA:{eje}", "titulo_catalogo": txt,
                    "url_fuente": det_url or url_fallback,
                    "img_url": img["src"].strip() if img else "",
                })
            if len(trs) < 18:
                break
        except Exception:
            break
    return encontrados


def _buscar_carmesi(s, query: str, url_form: str, claves_ya: set) -> list[dict]:
    html_res, base_u = _enviar_formulario_html(s, url_form, query)
    if not html_res:
        return []
    soup = BeautifulSoup(html_res, "html.parser")
    out = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        txt = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
        if len(txt) < 10 or "METHOD=" not in href:
            continue
        if not any(k in _limpiar(txt) for k in ("salz", "salc", "zarz", "alcaraz", "taib", "taiv")):
            continue
        full_u = urljoin(base_u, href)
        h_id = hashlib.md5(full_u.encode("utf-8")).hexdigest()[:8]
        clave = f"CARMESI:{h_id}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        anio = _extraer_anio_flexible(txt, 1780)
        out.append({
            "clave_doc": clave, "anio": min(ANIO_MAX_EXT, anio), "signatura": f"CARMESI_{h_id}",
            "grafia": "LAGUNA:CARMESI", "titulo_catalogo": txt[:400],
            "url_fuente": full_u, "img_url": "EXT_CARMESI",
        })
        if len(out) >= 12:
            break
    return out


def _buscar_amm_pandora4(s, url_res: str, eje: str, claves_ya: set) -> list[dict]:
    out = []
    try:
        r = s.get(url_res, timeout=(8, 16))
        if r.status_code != 200 or len(r.text) < 400:
            return []
        soup = BeautifulSoup(r.text, "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if "viewer.vm" not in href and "results.vm?q=" not in href:
                continue
            txt = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
            if len(txt) < 6:
                continue
            full_u = urljoin(url_res, href)
            m_id = re.search(r"id=(\d+)", full_u) or re.search(r"parent[:%3A]+(\d+)", full_u)
            oid = m_id.group(1) if m_id else hashlib.md5(full_u.encode("utf-8")).hexdigest()[:8]
            clave = f"AMM:{oid}"
            if clave in claves_ya:
                continue
            claves_ya.add(clave)
            anio = _extraer_anio_flexible(txt, 1880 if "HEMEROTECA" in eje else 1770)
            out.append({
                "clave_doc": clave, "anio": min(ANIO_MAX_EXT, anio), "signatura": f"AMM_{oid}",
                "grafia": f"LAGUNA:{eje}", "titulo_catalogo": f"Archivo Municipal Murcia: {txt[:360]}",
                "url_fuente": full_u, "img_url": "EXT_AMM",
            })
            if len(out) >= 12:
                break
    except Exception:
        pass
    return out


def _buscar_pares(s, query: str, url_form: str, claves_ya: set) -> list[dict]:
    html_res, base_u = _enviar_formulario_html(s, url_form, query, campos_preferidos=("texto", "busqueda", "all"))
    if not html_res:
        return []
    soup = BeautifulSoup(html_res, "html.parser")
    out = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if "/catalogo/show/" not in href:
            continue
        full_u = urljoin(base_u, href)
        m_id = re.search(r"/show/(\d+)", full_u)
        if not m_id:
            continue
        pid = m_id.group(1)
        clave = f"PARES:{pid}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        parent_txt = re.sub(r"\s+", " ", (a.find_parent(["li", "div", "tr"]) or a).get_text(" ", strip=True))
        anio = _extraer_anio_flexible(parent_txt, 1760)
        m_sig = re.search(r"Signatura:\s*([^|.\n]+)", parent_txt, re.I)
        sig = m_sig.group(1).strip()[:45] if m_sig else f"PARES_{pid}"
        out.append({
            "clave_doc": clave, "anio": min(ANIO_MAX_EXT, anio), "signatura": sig,
            "grafia": "LAGUNA:PARES", "titulo_catalogo": parent_txt[:400],
            "url_fuente": full_u, "img_url": "EXT_PARES",
        })
        if len(out) >= 12:
            break
    return out


def _buscar_hispana_sru(s, query: str, claves_ya: set) -> list[dict]:
    out = []
    try:
        r = s.get(
            "https://hispana.mcu.es/i18n/sru/sru.cmd",
            params={"version": "1.1", "operation": "searchRetrieve", "query": query, "maximumRecords": "25"},
            timeout=(8, 16),
        )
        if r.status_code != 200 or "<" not in r.text:
            return []
        root = ET.fromstring(r.text)
        for rec in root.iter():
            if not rec.tag.lower().endswith("recorddata"):
                continue
            tit, fec, id_url = "", "", ""
            for el in rec.iter():
                tl = el.tag.lower()
                val = (el.text or "").strip()
                if not val:
                    continue
                if tl.endswith("title") and not tit:
                    tit = val
                elif tl.endswith("date") and not fec:
                    fec = val
                elif tl.endswith("identifier") and val.startswith("http") and not id_url:
                    id_url = val
            if not tit or not id_url:
                continue
            h_id = hashlib.md5(id_url.encode("utf-8")).hexdigest()[:8]
            clave = f"HISPANA:{h_id}"
            if clave in claves_ya:
                continue
            claves_ya.add(clave)
            out.append({
                "clave_doc": clave, "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(f"{fec} {tit}", 1900)),
                "signatura": f"HISPANA_{h_id}", "grafia": "LAGUNA:HISPANA_SRU",
                "titulo_catalogo": f"{tit[:320]} ({fec})" if fec else tit[:380],
                "url_fuente": id_url, "img_url": "EXT_DIGIBIB",
            })
    except Exception:
        pass
    return out


def _buscar_digibib(s, url_form: str, prefijo: str, query: str, claves_ya: set) -> list[dict]:
    html_res, base_u = _enviar_formulario_html(s, url_form, query, campos_preferidos=("campo", "texto", "general", "busq"))
    if not html_res:
        return []
    soup = BeautifulSoup(html_res, "html.parser")
    out = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if "registro.do" not in href and "grupo.do" not in href:
            continue
        full_u = urljoin(base_u, href)
        m_id = re.search(r"(?:id|path)=(\d+)", full_u)
        rid = m_id.group(1) if m_id else hashlib.md5(full_u.encode("utf-8")).hexdigest()[:8]
        clave = f"{prefijo}:{rid}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        txt = re.sub(r"\s+", " ", (a.find_parent(["li", "div", "tr"]) or a).get_text(" ", strip=True))
        if len(txt) < 6:
            txt = a.get_text(" ", strip=True)
        out.append({
            "clave_doc": clave, "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(txt, 1900)),
            "signatura": f"{prefijo}_{rid}", "grafia": f"LAGUNA:{prefijo}",
            "titulo_catalogo": txt[:400], "url_fuente": full_u, "img_url": "EXT_DIGIBIB",
        })
        if len(out) >= 12:
            break
    return out


def _buscar_bne_sparql_y_bdh(s, claves_ya: set) -> list[dict]:
    out = []
    # 1. SPARQL oficial de datos.bne.es (coste 0, JSON limpio)
    sparql = """
    PREFIX dc: <http://purl.org/dc/elements/1.1/>
    PREFIX dcterms: <http://purl.org/dc/terms/>
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    SELECT DISTINCT ?s ?label ?date WHERE {
      ?s rdfs:label ?label .
      FILTER (CONTAINS(LCASE(STR(?label)), "salzillo") || CONTAINS(LCASE(STR(?label)), "salcillo"))
      OPTIONAL { ?s dcterms:issued ?date }
    } LIMIT 20
    """
    try:
        r = s.get(
            "https://datos.bne.es/sparql",
            params={"query": sparql},
            headers={"Accept": "application/sparql-results+json"},
            timeout=(8, 16),
        )
        if r.status_code == 200 and r.text.strip().startswith("{"):
            for b in r.json().get("results", {}).get("bindings", []):
                uri = (b.get("s") or {}).get("value") or ""
                lbl = (b.get("label") or {}).get("value") or ""
                fec = (b.get("date") or {}).get("value") or ""
                if not uri or not lbl:
                    continue
                bid = uri.rstrip("/").split("/")[-1]
                clave = f"BNE:{bid}"
                if clave in claves_ya:
                    continue
                claves_ya.add(clave)
                out.append({
                    "clave_doc": clave, "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(f"{fec} {lbl}", 1900)),
                    "signatura": f"BNE_{bid}", "grafia": "LAGUNA:BNE_SPARQL",
                    "titulo_catalogo": f"BNE: {lbl[:350]} ({fec})" if fec else f"BNE: {lbl[:370]}",
                    "url_fuente": uri, "img_url": "EXT_BNE",
                })
    except Exception:
        pass

    # 2. Biblioteca Digital Hispánica (formularios Search.do)
    html_bdh, base_bdh = _enviar_formulario_html(s, "https://bdh.bne.es/bnesearch/Inicio.do", "Salzillo", campos_preferidos=("field1val", "val", "text"))
    if html_bdh:
        soup = BeautifulSoup(html_bdh, "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if "detalle/" not in href.lower() and "bdh-rd" not in href.lower():
                continue
            full_u = urljoin(base_bdh, href)
            bid = hashlib.md5(full_u.encode("utf-8")).hexdigest()[:8]
            clave = f"BNE:BDH_{bid}"
            if clave in claves_ya:
                continue
            claves_ya.add(clave)
            txt = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
            out.append({
                "clave_doc": clave, "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(txt, 1890)),
                "signatura": f"BDH_{bid}", "grafia": "LAGUNA:BDH",
                "titulo_catalogo": txt[:380] or "Registro BDH Salzillo",
                "url_fuente": full_u, "img_url": "EXT_BNE",
            })
            if len(out) >= 16:
                break
    return out


def _buscar_ceres_museos(s, query: str, url_form: str, claves_ya: set) -> list[dict]:
    html_res, base_u = _enviar_formulario_html(s, url_form, query, campos_preferidos=("texto", "autor", "busq"))
    if not html_res:
        return []
    soup = BeautifulSoup(html_res, "html.parser")
    out = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if "Result" not in href and "Viewer" not in href and "Ficha" not in href and "Object" not in href:
            continue
        txt = re.sub(r"\s+", " ", (a.find_parent(["tr", "div", "li"]) or a).get_text(" ", strip=True))
        if "salzillo" not in _limpiar(txt) and "salcillo" not in _limpiar(txt):
            continue
        full_u = urljoin(base_u, href)
        cid = hashlib.md5(full_u.encode("utf-8")).hexdigest()[:8]
        clave = f"CERES:{cid}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out.append({
            "clave_doc": clave, "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(txt, 1760)),
            "signatura": f"CERES_{cid}", "grafia": "LAGUNA:CERES",
            "titulo_catalogo": txt[:400], "url_fuente": full_u, "img_url": "EXT_CERES",
        })
        if len(out) >= 12:
            break
    return out


def _investigar_web_abierta_y_extraer_signaturas(s, query_web: str, max_hits: int = 6) -> tuple[list[str], list[str]]:
    if DDGS is None:
        return [], []
    sigs_halladas, urls_fiables = set(), []
    try:
        with DDGS() as ddgs:
            resultados = list(ddgs.text(query_web, max_results=max_hits))
    except Exception:
        return [], []

    for res in resultados:
        url = str(res.get("href") or res.get("url") or "").strip()
        snippet = f"{res.get('title', '')} {res.get('body', '')}"
        if not url:
            continue
        for m in re.finditer(r"\b(NOT|HACIENDA|CAJ|LEG)[,\s]+(\d{3,5})\b", snippet, re.I):
            sigs_halladas.add(f"{m.group(1).upper()},{m.group(2)}")
        for m2 in re.finditer(r"\bAHPM\s*(?:leg\.?|prot\.?|caja)?\s*(\d{3,5})\b", snippet, re.I):
            sigs_halladas.add(f"NOT,{m2.group(1)}")
        if any(dom in url.lower() for dom in DOMINIOS_ABIERTOS_FIABLES):
            urls_fiables.append(url)

    if trafilatura is not None:
        for u in urls_fiables[:2]:
            try:
                r = s.get(u, timeout=(6, 12))
                if r.status_code != 200 or len(r.text) < 400:
                    continue
                txt = trafilatura.extract(r.text, include_comments=False, include_tables=False) or ""
                for m in re.finditer(r"\b(NOT|HACIENDA|CAJ|LEG)[,\s]+(\d{3,5})\b", txt, re.I):
                    sigs_halladas.add(f"{m.group(1).upper()},{m.group(2)}")
                for m2 in re.finditer(r"\bAHPM\s*(?:leg\.?|prot\.?|caja)?\s*(\d{3,5})\b", txt, re.I):
                    sigs_halladas.add(f"NOT,{m2.group(1)}")
            except Exception:
                continue

    return sorted(sigs_halladas)[:12], urls_fiables[:3]


def descargar_documento_externo(s, doc: dict, max_paginas: int = 16) -> tuple[bytes | None, str, str, list[bytes], str]:
    """
    Descarga automática para salzillo_bot.py de archivos hallados fuera de CARM:
    Carmesí, AMM Pandora4, PARES, BVPB, BVPH, Hispana, BNE y CER.es.
    Devuelve: (contenido_bytes, ext, mime, imgs_raw, texto_directo_si_digital)
    """
    clave = str(doc.get("clave_doc") or "")
    url = str(doc.get("url_fuente") or "").strip()
    if not url.startswith("http"):
        return None, "", "", [], ""

    try:
        r = s.get(url, timeout=(10, 24))
        if r.status_code != 200:
            return None, "", "", [], ""
        ct = (r.headers.get("content-type") or "").lower()

        # 1. PDF directo
        if "pdf" in ct or r.content.startswith(b"%PDF-"):
            imgs, txt_pdf = [], ""
            if pymupdf is not None:
                pd = pymupdf.open(stream=r.content, filetype="pdf")
                try:
                    imgs = [pd[i].get_pixmap(dpi=190, alpha=False).tobytes("jpeg") for i in range(min(len(pd), max_paginas))]
                    partes = [(pd[i].get_text("text") or "").strip() for i in range(min(len(pd), max_paginas))]
                    joined = "\n\n".join(p for p in partes if p)
                    if len(joined) >= 350:
                        txt_pdf = joined[:28000]
                finally:
                    pd.close()
            return r.content, "pdf", "application/pdf", imgs, txt_pdf

        # 2. Imagen directa
        if "image" in ct:
            ext = "png" if "png" in ct else "jpg"
            return r.content, ext, f"image/{ext}", [r.content], ""

        # 3. HTML: extraer enlace a PDF, visor DIGIBIB/Carmesí, imágenes PARES o ficha CER.es
        soup = BeautifulSoup(r.text, "html.parser")
        pdf_cands, img_cands = [], []

        for a in soup.find_all("a", href=True):
            h = a["href"].strip()
            al = (a.get_text(" ", strip=True) + " " + h).lower()
            full = urljoin(url, h)
            if ".pdf" in h.lower() or "ver documento pdf" in al or "descargar pdf" in al or "formato=pdf" in h.lower():
                if full not in pdf_cands:
                    pdf_cands.append(full)
            elif "ViewImage.do" in h or "object-miniature" in h or "pages/Viewer?img=" in h:
                if full not in img_cands:
                    img_cands.append(full)

        for im_tag in soup.find_all("img", src=True):
            src = im_tag["src"].strip()
            if any(k in src for k in ("ViewImage.do", "pages/Viewer", "paginas/", "visor", "image", "VERIMAGEN")) and "logo" not in src.lower():
                full_i = urljoin(url, src)
                if full_i not in img_cands:
                    img_cands.append(full_i)

        # Intentar descargar el PDF hallado
        for u_p in pdf_cands[:2]:
            try:
                rp = s.get(u_p, headers={"Referer": url}, timeout=(10, 28))
                if rp.status_code == 200 and rp.content.startswith(b"%PDF-"):
                    imgs, txt_pdf = [], ""
                    if pymupdf is not None:
                        pd = pymupdf.open(stream=rp.content, filetype="pdf")
                        try:
                            imgs = [pd[i].get_pixmap(dpi=190, alpha=False).tobytes("jpeg") for i in range(min(len(pd), max_paginas))]
                            partes = [(pd[i].get_text("text") or "").strip() for i in range(min(len(pd), max_paginas))]
                            joined = "\n\n".join(p for p in partes if p)
                            if len(joined) >= 350:
                                txt_pdf = joined[:28000]
                        finally:
                            pd.close()
                    return rp.content, "pdf", "application/pdf", imgs, txt_pdf
            except Exception:
                continue

        # Intentar descargar imágenes (ej. folios PARES o fotos CER.es)
        imgs_bin = []
        for u_i in img_cands[:max_paginas]:
            try:
                ri = s.get(u_i, headers={"Referer": url}, timeout=(8, 18))
                if ri.status_code == 200 and len(ri.content) > 2000 and "html" not in (ri.headers.get("content-type") or "").lower():
                    imgs_bin.append(ri.content)
            except Exception:
                continue
        if imgs_bin:
            if len(imgs_bin) == 1:
                return imgs_bin[0], "jpg", "image/jpeg", imgs_bin, ""
            if pymupdf is not None:
                pd = pymupdf.open()
                for jb in imgs_bin:
                    try:
                        img_d = pymupdf.open(stream=jb, filetype="jpeg")
                        rect = img_d[0].rect
                        pg = pd.new_page(width=rect.width, height=rect.height)
                        pg.insert_image(rect, stream=jb)
                        img_d.close()
                    except Exception:
                        pass
                pdf_b = pd.to_bytes(deflate=True)
                pd.close()
                return pdf_b, "pdf", "application/pdf", imgs_bin, ""

        # Si es una ficha descriptiva estructurada (ej. CER.es / Carmesí sin PDF / BNE SPARQL) con texto rico sobre Salzillo
        txt_pag = trafilatura.extract(r.text) if trafilatura is not None else soup.get_text("\n", strip=True)
        txt_pag = (txt_pag or "").strip()
        if ("salzillo" in _limpiar(txt_pag) or "salcillo" in _limpiar(txt_pag)) and len(txt_pag) >= 280:
            cab = f"=== REGISTRO EXTERNO ({clave}) | {url} ===\n"
            return txt_pag.encode("utf-8"), "txt", "text/plain", [], (cab + txt_pag[:24000])
    except Exception:
        pass
    return None, "", "", [], ""


def ejecutar_busquedas_lagunas_abiertas(
    s,
    lagunas: list[dict],
    claves_indice_ya: set,
    inicio: float,
    max_seg_busqueda: int = 165,
) -> tuple[list[dict], list[dict]]:
    """
    Orquesta todos los conectores automáticos (0 tokens IA):
    CARM (con detección de no digitalizados), Carmesí, AMM Pandora4, PARES, Hispana SRU,
    BVPB, BVPH, BNE SPARQL+BDH, CER.es, Digitum UM y Web abierta (ddgs+trafilatura).
    """
    nuevos_indice = []
    sigs_web_a_sondear = set()

    for lag in lagunas:
        if (time.time() - inicio) > max_seg_busqueda:
            lag["estado"] = lag.get("estado") or "PENDIENTE_TIEMPO"
            continue
        fuente = lag["fuente"]

        if fuente == "AGRM_CARM":
            es_sonda = lag["eje"] in ("PROTOCOLO_VECINO", "RED_ACTORES")
            hall = _buscar_carm_paginado(
                s, lag["query"], lag["eje"], lag["anio_ini"], lag["anio_fin"],
                claves_indice_ya, lag["url_consulta"],
                max_paginas=(1 if es_sonda else 3),
                es_sonda_ref_id=(lag["eje"] == "PROTOCOLO_VECINO"),
                solo_imagenes=True,
            )
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            if hall:
                lag["estado"] = "ENCONTRADOS_CARM"
            elif lag["prioridad"] == "ALTA":
                hall_cat = _buscar_carm_paginado(
                    s, lag["query"], lag["eje"], lag["anio_ini"], lag["anio_fin"],
                    set(claves_indice_ya), lag["url_consulta"],
                    max_paginas=1, es_sonda_ref_id=False, solo_imagenes=False,
                )
                if hall_cat:
                    sigs_cat = ", ".join(x["signatura"] for x in hall_cat[:5])
                    lag["resultados"] = len(hall_cat)
                    lag["motivo"] = (lag["motivo"] + f" | En catálogo SIN digitalizar: {sigs_cat}")[:450]
                    lag["estado"] = "EXISTE_SIN_DIGITALIZAR"
                else:
                    lag["estado"] = "REVISADO_SIN_NUEVOS"
            else:
                lag["estado"] = "REVISADO_SIN_NUEVOS"

        elif fuente == "CARMESI":
            hall = _buscar_carmesi(s, lag["query"], lag["url_consulta"], claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_CARMESI" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente in ("AMM_ARCHIVO", "AMM_HEMEROTECA"):
            hall = _buscar_amm_pandora4(s, lag["url_consulta"], fuente, claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_AMM" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "PARES":
            hall = _buscar_pares(s, lag["query"], lag["url_consulta"], claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_PARES" if hall else "SIN_RESPUESTA_O_WAF"

        elif fuente == "HISPANA_SRU":
            hall = _buscar_hispana_sru(s, lag["query"], claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_HISPANA" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente in ("BVPB", "BVPH"):
            hall = _buscar_digibib(s, lag["url_consulta"], fuente, lag["query"], claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = f"ENCONTRADOS_{fuente}" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "BNE":
            hall = _buscar_bne_sparql_y_bdh(s, claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_BNE" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "CERES":
            hall = _buscar_ceres_museos(s, lag["query"], lag["url_consulta"], claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_CERES" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "DIGITUM_UM":
            try:
                ru = s.get(
                    "https://digitum.um.es/digitum_server/api/discover/search/objects",
                    params={"query": lag["query"], "size": "15"},
                    headers={"Accept": "application/json"},
                    timeout=(8, 12),
                )
                encontrados = 0
                if ru.status_code == 200 and "json" in (ru.headers.get("content-type") or "").lower():
                    objs = ru.json().get("_embedded", {}).get("searchResult", {}).get("_embedded", {}).get("objects", [])
                    for obj in objs:
                        it = obj.get("_embedded", {}).get("indexableObject", {})
                        uuid = it.get("uuid")
                        nom = str(it.get("name") or "").strip()
                        if uuid and nom and "salzillo" in _limpiar(nom):
                            clave = f"UM:{uuid}"
                            if clave not in claves_indice_ya:
                                claves_indice_ya.add(clave)
                                nuevos_indice.append({
                                    "clave_doc": clave, "anio": 1750, "signatura": f"DIGITUM_{uuid[:8]}",
                                    "grafia": f"LAGUNA:{lag['eje']}", "titulo_catalogo": nom[:400],
                                    "url_fuente": f"https://digitum.um.es/digitum/handle/10201/{uuid}",
                                    "img_url": "DIGITUM_PDF",
                                })
                                encontrados += 1
                    lag["resultados"] = encontrados
                    lag["estado"] = "ENCONTRADOS_UM" if encontrados else "REVISADO_SIN_NUEVOS"
                else:
                    lag["estado"] = "CONSULTA_MANUAL_WEB"
            except Exception:
                lag["estado"] = "CONSULTA_MANUAL_WEB"

        elif fuente == "WEB_ABIERTA":
            sigs_w, urls_w = _investigar_web_abierta_y_extraer_signaturas(s, lag["query"], max_hits=6)
            sigs_web_a_sondear.update(sigs_w)
            if urls_w:
                lag["url_consulta"] = urls_w[0]
            lag["resultados"] = len(sigs_w)
            if sigs_w:
                lag["motivo"] = (lag["motivo"] + f" | Signaturas detectadas: {', '.join(sigs_w[:8])}")[:450]
                lag["estado"] = "SIGNATURAS_EXTRAIDAS"
            elif urls_w:
                lag["estado"] = "ENLACES_WEB_HALLADOS"
            else:
                lag["estado"] = "REVISADO_SIN_SIGNATURAS" if DDGS is not None else "SIN_DDGS"
            time.sleep(0.8)

    # Sonda final en AGRM/CARM para signaturas nuevas descubiertas en bibliografía web
    if sigs_web_a_sondear and (time.time() - inicio) < max_seg_busqueda + 25:
        for sig_w in sorted(sigs_web_a_sondear)[:12]:
            if (time.time() - inicio) > max_seg_busqueda + 35:
                break
            q_ref = f"ref_id: {sig_w}*"
            hall_w = _buscar_carm_paginado(
                s, q_ref, "WEB_SIGNATURA_VERIFICADA", ANIO_MIN, ANIO_MAX,
                claves_indice_ya, _url_carm_busqueda(q_ref, False), max_paginas=1, es_sonda_ref_id=True, solo_imagenes=True,
            )
            if hall_w:
                nuevos_indice.extend(hall_w)
                print(f"   ✓ [Web→CARM] {sig_w} devolvió {len(hall_w)} documento(s) digitalizado(s).")

    return lagunas, nuevos_indice


def cruce_solo_lectura_hemeroteca_y_libro(sheets_svc, sheet_id: str, sheets_exec_fn, obras_rows: list) -> list[list]:
    """Cruce 100 % SOLO LECTURA (0 tokens IA) contra Libro_Paginas, Hemeroteca y Libro_Fotos."""
    def _leer(rango: str) -> list[list]:
        try:
            return sheets_exec_fn(sheets_svc.spreadsheets().values().get(spreadsheetId=sheet_id, range=rango)).get("values", [])
        except Exception:
            return []

    obras_ref = []
    for r in obras_rows or []:
        if len(r) < 5:
            continue
        nom = str(r[4] or "").strip()
        if nom and nom.lower() != "[ilegible]":
            obras_ref.append((str(r[0]), nom, _limpiar(nom)))

    def _emparejar_obra(txt_norm: str) -> tuple[str, int]:
        mejor_nom, mejor_sc = "", 0
        for anio_o, nom_o, norm_o in obras_ref:
            if len(norm_o) < 6:
                continue
            sc = int(rf_fuzz.partial_ratio(norm_o[:60], txt_norm)) if rf_fuzz is not None else (82 if norm_o[:18] in txt_norm else 0)
            if sc > mejor_sc:
                mejor_sc, mejor_nom = sc, f"[{anio_o}] {nom_o[:70]}"
        if mejor_sc >= 72:
            return mejor_nom, mejor_sc
        for nom_can, alias_tuple in _ALIAS_OBRAS_SALZILLO:
            if any(a in txt_norm for a in alias_tuple) and any(k in txt_norm for k in ("salzill", "salcill", "zarzill", "sarcill", "moraos", "cofradia de jesus", "museo salzillo")):
                return f"[Salzillo] {nom_can.title()}", 78
        if any(k in txt_norm for k in ("salzill", "salcill", "zarzill", "sarcill")):
            return "Salzillo (mención general)", 70
        return "", 0

    def _tags_materiales(txt_norm: str) -> list[str]:
        return [kw for kw in _KEYWORDS_MATERIAL_HEMEROTECA if kw in txt_norm][:10]

    salidas, vistos = [], set()

    for idx, r in enumerate(_leer("'Libro_Paginas'!A2:W"), start=2):
        if len(r) < 9 or str(r[19] if len(r) > 19 else "").upper() == "DESCARTADA_LIBRO":
            continue
        norm = _limpiar(f"{r[2]} {r[7]} {r[8]} {r[9] if len(r) > 9 else ''}")
        if not any(k in norm for k in ("salzill", "salcill", "zarzill", "sarcill", "roque lopez")):
            continue
        obra_m, sc = _emparejar_obra(norm)
        eid = f"CRU_LP_{r[0]}"
        if eid in vistos:
            continue
        vistos.add(eid)
        salidas.append([
            eid, "Libro_Paginas", idx, r[6] if len(r) > 6 else "", r[5] if len(r) > 5 else "",
            r[13] if len(r) > 13 else "", r[14] if len(r) > 14 else "",
            obra_m, sc, ", ".join(_tags_materiales(norm)), str(r[8])[:360],
            str(r[9] if len(r) > 9 else "")[:300],
            r[16] if len(r) > 16 else "", "PENDIENTE_CURAR",
        ])

    hem = _leer("'Hemeroteca'!A1:M")
    if len(hem) > 1:
        for idx, r in enumerate(hem[1:], start=2):
            if len(r) < 5 or "descartad" in _limpiar(r[7] if len(r) > 7 else ""):
                continue
            norm = _limpiar(" ".join(str(r[i] if len(r) > i else "") for i in (0, 3, 4, 5, 11)))
            if not any(k in norm for k in ("salzill", "salcill", "zarzill", "sarcill", "roque lopez")):
                continue
            arch = str(r[0] or "")
            clave_ded = _limpiar(re.sub(r"^\d+-", "", arch)) + "|" + _limpiar(r[3] if len(r) > 3 else "")
            if clave_ded in vistos:
                continue
            vistos.add(clave_ded)
            obra_m, sc = _emparejar_obra(norm)
            fecha_s = str(r[1] if len(r) > 1 else "")
            m_y = re.search(r"\b(17\d{2}|18\d{2}|19\d{2}|20\d{2})\b", fecha_s + " " + arch)
            lit = str(r[11] if len(r) > 11 else "")
            citas = " | ".join(re.findall(r"«[^»]{10,180}»", lit)[:2])
            res_txt = " — ".join(filter(None, [str(r[4] if len(r) > 4 else ""), str(r[5] if len(r) > 5 else "")]))
            salidas.append([
                f"CRU_HEM_{idx}", "Hemeroteca", idx, m_y.group(1) if m_y else "", fecha_s,
                r[2] if len(r) > 2 else "", arch,
                obra_m, sc, ", ".join(_tags_materiales(norm)), res_txt[:360], citas[:300],
                r[9] if len(r) > 9 else "", "PENDIENTE_CURAR",
            ])

    for idx, r in enumerate(_leer("'Libro_Fotos'!A2:N"), start=2):
        if len(r) < 9 or str(r[8] or "").upper() == "RECHAZADA":
            continue
        norm = _limpiar(f"{r[2]} {r[4]} {r[5]} {r[10] if len(r) > 10 else ''}")
        if not any(k in norm for k in ("salzill", "salcill", "zarzill", "jesus", "angustias", "oracion", "prendimiento", "flagelacion", "veronica", "caida", "dolorosa", "san juan", "belen")):
            continue
        if "san juan de dios" in norm or "yacente" in norm:
            continue
        obra_m, sc = _emparejar_obra(norm)
        if sc < 72:
            continue
        salidas.append([
            f"CRU_FOT_{r[0]}", "Libro_Fotos", idx, str(r[6] if len(r) > 6 else ""), str(r[6] if len(r) > 6 else ""),
            "Fototeca Drive", str(r[2] or ""),
            obra_m, sc, "fotografia_historica", str(r[5] or r[2])[:300],
            str(r[10] if len(r) > 10 else "")[:240],
            str(r[3] or ""), "PENDIENTE_CURAR",
        ])

    salidas.sort(key=lambda x: (-(1 if x[9] else 0), -int(x[8] or 0), str(x[3] or "9999")))
    return salidas
