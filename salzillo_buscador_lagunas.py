import hashlib
import re
import time
import unicodedata
from datetime import datetime
from urllib.parse import quote

from bs4 import BeautifulSoup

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

# Dominios académicos y archivísticos fiables para investigación web abierta (0 tokens IA)
DOMINIOS_ABIERTOS_FIABLES = (
    "regmurcia.com",
    "archivogeneral.carm.es",
    "digitum.um.es",
    "dialnet.unirioja.es",
    "prensahistorica.mcu.es",
    "hemerotecadigital.bne.es",
    "pares.mcu.es",
    "museosalzillo.es",
    "archivodemurcia.es",
    "bibliotecaregional.carm.es",
    "cervantesvirtual.com",
    "redalyc.org",
    "scielo.es",
)

# Hitos biográficos esenciales para detectar vacíos reales del hilo documental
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

# Consultas ampliadas para salzillo_bot.py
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


def _es_basura_carm(txt: str) -> bool:
    t = _limpiar(txt)
    if any(p in t for p in _SERIES_MODERNAS_EXC) or any(p in t for p in _PALABRAS_BASURA):
        return True
    sin_sig = re.sub(r"\b(?:NOT|CAJ|LEG|IAX|PLANERO|HACIENDA|DOC|EXP)[,_/ -]*\d+[^\s|;]*", " ", txt, flags=re.I)
    if re.search(r"\b(18[4-9]\d|19\d{2}|20[0-2]\d)\b", sin_sig):
        return True
    return False


def _extraer_anio_carm(txt: str) -> int:
    if _es_basura_carm(txt):
        return 0
    limpio = re.sub(r"\b(?:NOT|CAJ|LEG|IAX|PLANERO|HACIENDA|DOC|EXP)[,_/ -]*\d+[^\s|;]*", " ", txt, flags=re.I)
    m_f = re.search(r"\b\d{1,2}[/-]\d{1,2}[/-](169\d|17\d{2}|18[0-3]\d)\b", limpio)
    if m_f:
        return int(m_f.group(1))
    m_y = re.search(r"\b(169[89]|17\d{2}|18[0-3]\d)\b", limpio)
    return int(m_y.group(1)) if m_y else 0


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
    """Extrae cajas NOT,XXXX ya verificadas y genera sondas ±1 y ±2 del mismo escribano/época."""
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

    vecinos = []
    vistos = set(cajas.keys())
    # Prioriza cajas más cercanas (±1 primero, luego ±2)
    for delta in (-1, 1, -2, 2):
        for num, anio in sorted(cajas.items()):
            cand = num + delta
            if cand > 0 and cand not in vistos:
                vistos.add(cand)
                vecinos.append((anio, f"ref_id: NOT,{cand}*"))
            if len(vecinos) >= 18:
                return vecinos
    return vecinos


def _extraer_red_actores_desde_corpus(docs_rows: list, props_rows: list, obras_rows: list) -> list[tuple[str, str]]:
    """
    Construye una red determinista (0 tokens IA) de apellidos/personas y escribanos
    recurrentes alrededor de Salzillo para descubrir escrituras cruzadas en AGRM/CARM.
    """
    conteo = {}
    def _contar(texto: str, peso: int = 1):
        for m in re.finditer(r"\b([A-ZÁÉÍÓÚÑ][a-záéíóúñ]{4,}(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{4,})?)\b", str(texto or "")):
            frase = m.group(1).strip()
            toks = [_limpiar(t) for t in frase.split()]
            if all(t in _ACTORES_IGNORAR for t in toks):
                continue
            if any(t in ("salzillo", "zarzillo", "sarcillo", "salcillo", "murcia", "convento", "parroquia", "calle", "plaza", "pago", "partido", "acequia", "senora", "senor") for t in toks):
                continue
            norm = " ".join(toks)
            if len(norm) >= 5:
                conteo[norm] = conteo.get(norm, 0) + peso

    for r in docs_rows or []:
        if len(r) >= 5:
            _contar(r[4], peso=3)  # Escribano
    for r in props_rows or []:
        if len(r) >= 4:
            _contar(r[3], peso=2)  # Comprador / vendedor
        if len(r) >= 14:
            _contar(r[13], peso=1)  # Linderos (vecinos de pared/huerto)
    for r in obras_rows or []:
        if len(r) >= 6:
            _contar(r[5], peso=2)  # Comitentes

    # Incluye apellidos clave conocidos aunque aún tengan pocas apariciones
    prioritarios = ("taibilla", "taivilla", "vallejos", "alcaraz", "dufau", "villandera", "riquelme font", "roque lopez", "pedrinan", "pereniguez", "martinez ros", "blanes")
    top = []
    for nom, sc in sorted(conteo.items(), key=lambda x: x[1], reverse=True):
        if sc >= 2 or any(p in nom for p in prioritarios):
            top.append((nom, f'"{nom}" AND (salzillo OR zarzillo OR sarcillo OR salcillo OR escultor OR moreral OR seda)'))
        if len(top) >= 10:
            break
    return top


def analizar_lagunas_cronologicas(docs_rows: list, props_rows: list, obras_rows: list, indice_rows: list) -> list[dict]:
    """Construye el plan completo de investigación (0 tokens IA): huecos + red de actores + vecinos + web abierta."""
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

    # 1. Huecos continuos >= 2 años (1698–1785)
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
                    f"Sin ningún documento verificado entre {hueco_ini} y {a_fin} ({a_fin - hueco_ini + 1} años).",
                    q, "AGRM_CARM",
                    f"https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo?campo_busqueda={quote(q)}",
                )
            hueco_ini = None

    # 2. Hitos biográficos esenciales con baja cobertura
    for a_ini, a_fin, eje, desc, queries in HITOS_RASTREO_BUSQUEDA:
        n_docs = sum(por_anio.get(y, 0) for y in range(a_ini, a_fin + 1))
        if n_docs < 2:
            for q in queries:
                _add(
                    eje, a_ini, a_fin, "ALTA",
                    f"Cobertura baja ({n_docs} doc/s) para: {desc}",
                    q, "AGRM_CARM",
                    f"https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo?campo_busqueda={quote(q)}",
                )

    # 3. Red de escribanos, testigos, parientes y comitentes detectados en el propio corpus
    for actor, q_act in _extraer_red_actores_desde_corpus(docs_rows, props_rows, obras_rows):
        _add(
            "RED_ACTORES", ANIO_MIN, ANIO_MAX, "MEDIA",
            f"Rastreo correlativo por actor/escribano/lindero recurrente: {actor}.",
            q_act, "AGRM_CARM",
            f"https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo?campo_busqueda={quote(q_act)}",
        )

    # 4. Cajas notariales vecinas (±1 y ±2) de protocolos Salzillo confirmados
    for anio_v, q_v in _extraer_protocolos_vecinos(docs_rows, props_rows, obras_rows):
        _add(
            "PROTOCOLO_VECINO", max(ANIO_MIN, anio_v - 3), min(ANIO_MAX, anio_v + 3), "MEDIA",
            f"Legajo vecino de protocolo Salzillo confirmado (~{anio_v}): alta probabilidad de escrituras correlativas.",
            q_v, "AGRM_CARM",
            f"https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo?campo_busqueda={quote(q_v)}",
        )

    # 5. Digitum UM (API REST abierta, 0 tokens IA)
    for q_um, mot_um in (
        ("Salzillo testamento inventario protocolo", "Estudios y transcripciones de testamento/inventarios en UM."),
        ("Salzillo morerales seda huerta Murcia", "Investigación abierta sobre patrimonio y seda salzillesca."),
        ("Salzillo enlienzado policromia vestir escultura", "Materialidad original vs transformaciones (enlienzado)."),
        ("Salzillo Guerra Civil 1936 restauracion", "Actas, daños 1936–1940 y restauraciones de sus pasos."),
    ):
        _add(
            "DIGITUM_UM_API", ANIO_MIN, 2026, "ALTA", mot_um, q_um, "DIGITUM_UM",
            f"https://digitum.um.es/digitum/discover?query={quote(q_um)}",
        )

    # 6. Investigación Web Abierta con ddgs + trafilatura (extrae signaturas NOT,XXXX y citas en abierto)
    queries_web = (
        ('site:regmurcia.com "Salzillo" ("protocolo" OR "testamento" OR "NOT," OR "moreral" OR "seda")', "CARMESI_WEB", "Rastrear signaturas y fondos en Proyecto Carmesí."),
        ('site:prensahistorica.mcu.es "Salzillo" Murcia ("enlienz" OR "tunica" OR "vestir" OR "restaur" OR "caida")', "BVPH_WEB", "Prensa histórica s. XIX–XX (BVPH) sobre vida posterior de sus tallas."),
        ('site:dialnet.unirioja.es "Francisco Salzillo" ("protocolo" OR "NOT," OR "seda" OR "Roque Lopez" OR "Taibilla")', "DIALNET_WEB", "Artículos académicos abiertos que citen signaturas de archivo."),
        ('"Francisco Salzillo" ("NOT," OR "AHPM" OR "AGRM") Murcia protocolo', "SIGNATURAS_WEB", "Detección de signaturas notariales citadas en bibliografía abierta."),
        ('"Nicolas Salzillo" ("Isabel Alcaraz" OR "1727" OR "testamento" OR "bautismo") Murcia', "ORIGEN_WEB", "Orígenes familiares previos a 1727 en fuentes abiertas."),
        ('"Salzillo" ("1936" OR "1939" OR "1940") ("destrui" OR "restaur" OR "mutila") Murcia', "GUERRA_WEB", "Daños, actas 1936–1940 y restauraciones en fuentes abiertas."),
    )
    for qw, ejew, motw in queries_web:
        _add(ejew, ANIO_MIN, 2026, "ALTA", motw, qw, "WEB_ABIERTA", f"https://duckduckgo.com/?q={quote(qw)}")

    # 7. Enlaces de referencia directa para portales con WAF/JS estricto
    for fuente, q_e, url_e, eje_e, mot_e in (
        ("PARES", "Francisco Salzillo", "https://pares.mcu.es/ParesBusquedas20/catalogo/search?texto=Francisco+Salzillo", "OBRAS_Y_BIO", "Expedientes de Salzillo y Catastro de Ensenada en PARES."),
        ("PARES", "Nicolás Salzillo Murcia", "https://pares.mcu.es/ParesBusquedas20/catalogo/search?texto=Nicolas+Salzillo", "ORIGEN_FAMILIA", "Orígenes e historial previo a 1727 en PARES."),
        ("BNE_HEMEROTECA", "Salzillo Murcia", "https://hemerotecadigital.bne.es/hd/es/results?q=Salzillo+Murcia", "VIDA_POSTERIOR_OBRA", "Hemeroteca Digital BNE: noticias s. XIX–XX sobre tallas y restauraciones."),
        ("AMM_MURCIA", "Salzillo", "https://www.archivodemurcia.es", "ORIGEN_FAMILIA", "Archivo Municipal de Murcia: actas capitulares, padrón y obras."),
    ):
        _add(eje_e, ANIO_MIN, 1945, "MEDIA", mot_e, q_e, fuente, url_e)

    return lagunas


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
) -> list[dict]:
    """Búsqueda real paginada sobre AGRM/CARM (hasta 3 páginas × 100 registros)."""
    encontrados = []
    for pag in range(1, max_paginas + 1):
        try:
            params = {
                "campo_busqueda": query,
                "filtro_radio": "con_imagenes",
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
            soup = BeautifulSoup(r.text, "html.parser")
            trs = soup.find_all("tr")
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
                # En sondas por actor/vecino exigimos mención temática mínima para evitar ruido masivo
                if es_sonda_ref_id:
                    tl = _limpiar(txt)
                    if not any(k in tl for k in ("salz", "zarz", "sarc", "salc", "escult", "retabl", "imagen", "taib", "taiv", "vallej", "moreral", "seda", "alcaraz")):
                        continue

                img = tr.find("img", src=re.compile(r"archivoconsulta\.carm\.es/.*\.jpe?g", re.I))
                if not img:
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
                    "url_fuente": det_url or url_fallback, "img_url": img["src"].strip(),
                })
            if len(trs) < 18:
                break
        except Exception:
            break
    return encontrados


def _investigar_web_abierta_y_extraer_signaturas(s, query_web: str, max_hits: int = 5) -> tuple[list[str], list[str]]:
    """Usa ddgs + trafilatura (0 tokens IA) para localizar páginas abiertas y extraer signaturas NOT,XXXX."""
    if DDGS is None:
        return [], []
    sigs_halladas = set()
    urls_fiables = []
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
        es_fiable = any(dom in url.lower() for dom in DOMINIOS_ABIERTOS_FIABLES)
        # Extrae signaturas del título/snippet directamente (coste 0)
        for m in re.finditer(r"\b(?:NOT|HACIENDA|CAJ|LEG)[,\s]+(\d{3,5})\b", snippet, re.I):
            pref = m.group(0).split(",")[0].split()[0].upper()
            sigs_halladas.add(f"{pref},{m.group(1)}")
        for m2 in re.finditer(r"\bAHPM\s*(?:leg\.?|prot\.?|caja)?\s*(\d{3,5})\b", snippet, re.I):
            sigs_halladas.add(f"NOT,{m2.group(1)}")
        if es_fiable:
            urls_fiables.append(url)

    # Extrae texto completo solo de las 2 URLs fiables principales con trafilatura
    if trafilatura is not None:
        for u in urls_fiables[:2]:
            try:
                r = s.get(u, timeout=(6, 12))
                if r.status_code != 200 or len(r.text) < 400:
                    continue
                txt = trafilatura.extract(r.text, include_comments=False, include_tables=False) or ""
                if not txt:
                    continue
                for m in re.finditer(r"\b(NOT|HACIENDA|CAJ|LEG)[,\s]+(\d{3,5})\b", txt, re.I):
                    sigs_halladas.add(f"{m.group(1).upper()},{m.group(2)}")
                for m2 in re.finditer(r"\bAHPM\s*(?:leg\.?|prot\.?|caja)?\s*(\d{3,5})\b", txt, re.I):
                    sigs_halladas.add(f"NOT,{m2.group(1)}")
            except Exception:
                continue

    return sorted(sigs_halladas)[:12], urls_fiables[:3]


def ejecutar_busquedas_lagunas_abiertas(
    s,
    lagunas: list[dict],
    claves_indice_ya: set,
    inicio: float,
    max_seg_busqueda: int = 135,
) -> tuple[list[dict], list[dict]]:
    """
    Ejecuta el Escuadrón Investigador v2 (0 tokens IA):
    1) AGRM/CARM paginado (huecos, familia, red de actores y protocolos vecinos).
    2) Digitum UM REST API.
    3) Web abierta (ddgs + trafilatura): extrae signaturas NOT,XXXX y las sondea inmediatamente en CARM.
    4) Enlaces honestos verificados para portales con WAF (PARES, BNE, AMM).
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
            )
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_CARM" if hall else "REVISADO_SIN_NUEVOS"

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
                lag["estado"] = "CONSULTA_MANUAL_WEB" if DDGS is None else "REVISADO_SIN_SIGNATURAS"
            time.sleep(0.9)

        else:
            try:
                r_ext = s.get(lag["url_consulta"], timeout=(6, 10))
                lag["estado"] = "ENLACE_LISTO_MANUAL" if (r_ext.status_code == 200 and len(r_ext.text) > 1200) else "CONSULTA_MANUAL_WEB"
            except Exception:
                lag["estado"] = "CONSULTA_MANUAL_WEB"

    # Fase de cierre: sondear directamente en AGRM/CARM cualquier signatura nueva descubierta en la Web
    if sigs_web_a_sondear and (time.time() - inicio) < max_seg_busqueda + 25:
        for sig_w in sorted(sigs_web_a_sondear)[:12]:
            if (time.time() - inicio) > max_seg_busqueda + 35:
                break
            q_ref = f"ref_id: {sig_w}*"
            u_ref = f"https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo?campo_busqueda={quote(q_ref)}"
            hall_w = _buscar_carm_paginado(
                s, q_ref, "WEB_SIGNATURA_VERIFICADA", ANIO_MIN, ANIO_MAX,
                claves_indice_ya, u_ref, max_paginas=1, es_sonda_ref_id=True,
            )
            if hall_w:
                nuevos_indice.extend(hall_w)
                print(f"   ✓ [Web→CARM] {sig_w} devolvió {len(hall_w)} documento(s) digitalizado(s).")

    return lagunas, nuevos_indice


def cruce_solo_lectura_hemeroteca_y_libro(sheets_svc, sheet_id: str, sheets_exec_fn, obras_rows: list) -> list[list]:
    """
    Cruce 100 % SOLO LECTURA (0 tokens IA) contra Libro_Paginas, Hemeroteca y Libro_Fotos
    para reconstruir la 'vida posterior' de cada escultura (ss. XIX–XXI).
    """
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

    salidas = []
    vistos = set()

    # 1. Libro_Paginas (ya verificadas) — SOLO LECTURA
    for idx, r in enumerate(_leer("'Libro_Paginas'!A2:W"), start=2):
        if len(r) < 9:
            continue
        if str(r[19] if len(r) > 19 else "").upper() == "DESCARTADA_LIBRO":
            continue
        txt_all = f"{r[2]} {r[7]} {r[8]} {r[9] if len(r) > 9 else ''}"
        norm = _limpiar(txt_all)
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

    # 2. Hemeroteca — SOLO LECTURA
    hem = _leer("'Hemeroteca'!A1:M")
    if len(hem) > 1:
        for idx, r in enumerate(hem[1:], start=2):
            if len(r) < 5:
                continue
            if "descartad" in _limpiar(r[7] if len(r) > 7 else ""):
                continue
            txt_all = " ".join(str(r[i] if len(r) > i else "") for i in (0, 3, 4, 5, 11))
            norm = _limpiar(txt_all)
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

    # 3. Libro_Fotos — SOLO LECTURA (fotografías históricas atribuidas a pasos salzillescos)
    for idx, r in enumerate(_leer("'Libro_Fotos'!A2:N"), start=2):
        if len(r) < 9:
            continue
        if str(r[8] or "").upper() == "RECHAZADA":
            continue
        txt_f = f"{r[2]} {r[4]} {r[5]} {r[10] if len(r) > 10 else ''}"
        norm = _limpiar(txt_f)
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
