"""Buscador multi-archivo de lagunas, bibliografía académica y cruce hemerográfico (Salzillo v2).

Combina archivos primarios españoles + bibliografía académica abierta (0 tokens IA):
- AGRM / Archivo General de la Región de Murcia (CARM)
- Proyecto Carmesí, Archivo Municipal de Murcia (Pandora4), PARES, Hispana SRU,
  BVPB, BVPH, BNE SPARQL/BDH, CER.es y Digitum UM
- OpenAlex API + Crossref API + Europeana (opcional) para cubrir documentos NO
  digitalizados citados en estudios académicos, etiquetados estrictamente como
  `BIBLIOGRAFIA_SECUNDARIA_CITADA` (jamás mezclados con facsímiles primarios).
- Detección automática de `[ilegible]` y folios truncados en `Salzillo_Documentos`,
  `Salzillo_Propiedades` y `Salzillo_Obras_Contratos` para rescate forense.

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore), ruff y tests.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import ipaddress
import os
import re
import sqlite3
import time
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime
from urllib.parse import quote, urljoin, urlparse

from bs4 import BeautifulSoup

from ecosistema_contratos import redactar_secretos, url_publica_segura

TAB_LAGUNAS = "Salzillo_Lagunas"
TAB_HEM_CRUCE = "Salzillo_Hemeroteca_Cruce"

ANIO_MIN = 1698
ANIO_MAX = 1835
ANIO_MAX_EXT = 1945

MAX_DOWNLOAD_BYTES = 40_000_000
_MAX_XML_BYTES = 4_000_000
_REGEX_XML_PELIGROSO = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_CARM_FORM_TTL_S = 1800.0
_DOMAIN_COOLDOWN_S = 600.0
_MAX_FALLOS_DOMINIO = 2
_UA_ACADEMICA = (
    "LasCorrelativasSalzillo/2.0 "
    "(+https://github.com/correlativasmurcianas/bot-correlativas)"
)


def _cerrar_conexion_rag(conn: object | None) -> None:
    """Cierra la conexión SQLite del RAG y avisa si falla."""
    if conn is None:
        return
    cerrar = getattr(conn, "close", None)
    if not callable(cerrar):
        return
    try:
        cerrar()
    except Exception as exc:
        print(
            f"   ⚠️ [RAG Lagunas] No se pudo cerrar la conexión SQLite: "
            f"{type(exc).__name__}: {redactar_secretos(str(exc))[:120]}"
        )


def _enriquecer_indice_con_ner(nuevos_indice: list[dict[str, object]]) -> None:
    """Añade entidades NER a los títulos del índice; avisa si falla."""
    try:
        import herramientas_respaldo as _hr_ner

        if not _hr_ner.ner_disponible():
            return
        for _d in nuevos_indice:
            if not isinstance(_d, dict):
                continue
            _tit = str(_d.get("titulo_catalogo") or "")
            if not _tit:
                continue
            _ents = _hr_ner.extraer_entidades_ner(_tit)
            if _ents:
                _d["entidades_ner"] = _ents
    except Exception as exc:
        print(
            f"   ⚠️ [Red Lagunas] Enriquecimiento NER falló: "
            f"{type(exc).__name__}: {redactar_secretos(str(exc))[:140]}"
        )

DOMINIOS_ABIERTOS_FIABLES: tuple[str, ...] = (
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
    "openalex.org",
    "doi.org",
    "archive.org",
    "googleapis.com",
    "metmuseum.org",
    "artic.edu",
    "gallica.bnf.fr",
    "hathitrust.org",
    "babel.hathitrust.org",
    "internetculturale.it",
    "archiviodistatonapoli.beniculturali.it",
    "opac.bnn.it",
    "tdx.cat",
    "educacion.gob.es",
    "semanticscholar.org",
    "api.semanticscholar.org",
    "dp.la",
    "api.dp.la",
    "commons.wikimedia.org",
    "wikidata.org",
    "query.wikidata.org",
    "dialnet.unirioja.es",
    "recolecta.fecyt.es",
    "doaj.org",
)

HITOS_RASTREO_BUSQUEDA: list[tuple[int, int, str, str, list[str]]] = [
    (
        1698,
        1707,
        "ORIGEN_FAMILIA",
        "Nicolás Salzillo e Isabel Alcaraz: llegada a Murcia, dote y bautismo de Francisco (1707)",
        [
            "(nicolas AND (salzillo OR zarzillo OR sarcillo OR salcillo))",
            '("Isabel Alcaraz" OR alcaraz) AND (salzillo OR zarzillo OR sarcillo)',
            "(nicolas AND (capua OR napoles OR escultor) AND murcia)",
        ],
    ),
    (
        1708,
        1727,
        "ORIGEN_FAMILIA",
        "Taller de Nicolás, muerte/testamento (1727) y hermanos (Patricio, José Antonio, Inés, Francisca, Dionisio)",
        [
            "(salzillo OR zarzillo OR sarcillo) AND (testamento OR dote OR particion OR almoneda)",
            '(patricio OR "Jose Antonio" OR ines OR francisca OR dionisio) AND (salzillo OR zarzillo OR salcillo)',
            "(nicolas AND (escultor OR san_miguel OR 1727))",
        ],
    ),
    (
        1728,
        1745,
        "VIDA_PERSONAL",
        "Asunción del taller por Francisco, matrimonio con Juana Taibilla/Taivilla/Vallejos e hijas",
        [
            "juana AND (taibilla OR taivilla OR taybilla OR tayuilla OR vallejo OR vallejos)",
            "(francisco OR salzillo OR zarzillo) AND (dote OR arras OR capitulaciones OR matrimonio)",
            "(salzillo OR zarzillo) AND (dorotea OR josefa OR teresa OR thomas)",
        ],
    ),
    (
        1746,
        1765,
        "PATRIMONIO_SEDA",
        "Expansión patrimonial, morerales, compras de hoja de morera y barracas con andanas de cría de seda",
        [
            "(salzillo OR zarzillo OR salcillo) AND (seda OR morera OR moreral OR andana OR simiente OR barraca)",
            "(salzillo OR zarzillo OR salcillo) AND (urdienca OR cobatillas OR arboleja OR belchi OR churra)",
        ],
    ),
    (
        1760,
        1783,
        "TALLER_DISCIPULOS",
        "Aprendices, oficiales, Roque López y cartas de aprendizaje del obrador",
        [
            '("Roque Lopez" OR aprendiz OR aprendizaje OR oficial) AND (salzillo OR zarzillo OR escultor)',
            "(salzillo OR zarzillo) AND (jesus OR agustin OR riquelme OR belen OR agonia OR librilla OR orihuela)",
        ],
    ),
    (
        1778,
        1785,
        "VIDA_PERSONAL",
        "Últimos años, enfermedad, testamento, codicilo, entierro en Capuchinas e inventario post-mortem (1783)",
        [
            "(salzillo OR zarzillo OR salcillo) AND (testamento OR codicilo OR inventario OR particion OR defuncion OR entierro)",
            "(salzillo OR zarzillo OR salcillo) AND (capuchinas OR san_pedro OR 1783)",
        ],
    ),
    (
        1784,
        1835,
        "PATRIMONIO_SEDA",
        "Herederos de Francisco Salzillo y Juana Vallejos, ventas, particiones y destino del taller",
        [
            "(herederos AND (salzillo OR zarzillo OR salcillo))",
            "(salzillo OR zarzillo OR salcillo) AND (almoneda OR tasacion OR venta OR particion)",
        ],
    ),
]

CONSULTAS_AMPLIADAS_SALZILLO_CARM: list[tuple[str, str]] = [
    (
        "salzillo OR zarzillo OR sarcillo OR salcillo OR saltillo OR salsillo OR zarcillo OR sarzillo OR salzilo OR salrillo",
        "Variantes Salzillo",
    ),
    ("Francisco AND (salzillo OR zarzillo OR salcillo OR zarcillo OR sarcillo)", "Francisco Salzillo"),
    ("Nicolas AND (salzillo OR zarzillo OR salcillo OR zarcillo OR sarcillo)", "Nicolás Salzillo"),
    ("(Isabel AND Alcaraz) OR (alcaraz AND (salzillo OR zarzillo OR sarcillo))", "Isabel Alcaraz / Origen"),
    (
        '(Patricio OR "Jose Antonio" OR Ines OR Francisca OR Dionisio) AND (salzillo OR zarzillo OR salcillo OR sarcillo)',
        "Hermanos Salzillo",
    ),
    ("Juana AND (taibilla OR taivilla OR taybilla OR tayuilla OR vallejo OR vallejos)", "Juana Taibilla/Vallejos"),
    ('("Roque Lopez" OR aprendizaje OR aprendiz) AND (salzillo OR zarzillo OR salcillo)', "Roque López / Aprendices"),
    (
        "(salzillo OR zarzillo OR salcillo) AND (seda OR morera OR moreral OR andana OR simiente OR lienzo OR vestir OR tunica)",
        "Seda / Vestimenta Taller",
    ),
    ("alcance_con: sal*illo", "alcance:sal*illo"),
    ("titulo_completo: sal*illo", "titulo:sal*illo"),
]

_SERIES_MODERNAS_EXC: tuple[str, ...] = (
    "iax,", "educacion_", "dip,", "gob,", "jef,", "aiss,", "trg,", "pol,", "aud,", "fis,", "mil,", "jus,", "jta,",
)
_PALABRAS_BASURA: tuple[str, ...] = (
    "tribunal de responsabilidades",
    "causa general",
    "sobreseido",
    "sentencia recaida",
    "juzgado de instruccion",
    "ayuda para el buscador",
    "expediente personal",
    "reemplazo",
    "quintas",
    "falange",
    "auxilio social",
    "prision provincial",
    "boletin oficial de la provincia",
)

_KEYWORDS_MATERIAL_HEMEROTECA: tuple[str, ...] = (
    "enlienz", "lienzo", "tela natural", "de vestir", "maniqui", "talla completa", "talla entera",
    "tunica", "manto", "seda", "terciopelo", "brocado", "raso", "estofado", "encarnad", "policrom",
    "peana", "dorado", "peluca", "restaur", "1936", "1937", "1938", "1939", "1940", "guerra",
    "mutilad", "quemad", "destruid", "desaparecid", "caida", "cayo", "accidente", "rotura",
    "roto", "ala", "palmera", "museo salzillo", "jesus nazareno", "oracion en el huerto",
    "prendimiento", "flagelacion", "veronica", "santa mujer", "dolorosa", "san juan",
    "angustias", "cristo de la agonia", "san pedro", "san miguel", "santa clara", "roque lopez",
    "belen", "indalecio", "columna", "librilla", "orihuela", "almeria",
)

_ALIAS_OBRAS_SALZILLO: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("oracion en el huerto", ("oracion en el huerto", "angel del huerto", "palmera del huerto", "apostoles durmientes")),
    ("prendimiento", ("prendimiento", "beso de judas", "malco")),
    ("flagelacion", ("flagelacion", "los azotes", "sayones")),
    ("veronica", ("santa mujer veronica", "paso de la veronica", "pano de la veronica")),
    ("caida", ("la caida", "paso de la caida", "cirineo")),
    ("san juan", ("san juan evangelista", "san juan de salzillo")),
    ("dolorosa", ("la dolorosa", "dolorosa de jesus", "dolorosa de salzillo", "nuestra senora de los dolores")),
    ("jesus nazareno", ("nuestro padre jesus nazareno", "titular de jesus")),
    ("angustias", ("virgen de las angustias", "servitas")),
    ("cristo de la agonia", ("cristo de la agonia",)),
    ("belen", ("belen de salzillo", "nacimiento de riquelme")),
    ("san indalecio", ("san indalecio", "almeria")),
    ("columna de librilla", ("cristo de la columna", "librilla")),
    ("san pedro", ("san pedro apostol", "parroquia de san pedro")),
    ("san miguel", ("san miguel", "capilla mayor")),
    ("purisima", ("purisima concepcion",)),
)

_ACTORES_IGNORAR: frozenset[str] = frozenset(
    {
        "don", "dona", "herederos", "heredero", "viuda", "convento", "monasterio", "iglesia",
        "parroquia", "cofradia", "hermandad", "cabildo", "ayuntamiento", "ciudad", "murcia",
        "vendedor", "comprador", "arrendador", "arrendatario", "otorgante", "beneficiario",
        "ilegible", "francisco", "salzillo", "zarzillo", "sarcillo", "salcillo", "zarcillo",
        "joseph", "jose", "antonio", "maria", "juana", "nicolas", "luis", "thomas", "manuel",
        "diego", "pedro", "juan", "andres", "rodrigo", "agustin", "jacinto", "sebastian",
        "vecino", "vecina", "escrito", "maestro", "fabriquero", "senor", "senora", "nuestra",
    }
)

_CARM_FORM_CACHE: dict[str, str] | None = None
_CARM_FORM_TS: float = 0.0
_DOMAIN_FAILS: dict[str, int] = {}
_DOMAIN_COOLDOWN: dict[str, float] = {}
_QUERIES_EJECUTADAS: set[str] = set()
_CIRCUIT_STATS: dict[str, int] = {"http_ok": 0, "http_skip_cb": 0, "dedup_query": 0, "ssrf_block": 0}


def _mod_opcional(nombre: str) -> object | None:
    if importlib.util.find_spec(nombre) is None:
        return None
    try:
        return importlib.import_module(nombre)
    except Exception:
        return None


def reset_estado_red_ram() -> None:
    """Limpia circuit breakers y cachés en RAM."""
    global _CARM_FORM_CACHE, _CARM_FORM_TS
    _CARM_FORM_CACHE = None
    _CARM_FORM_TS = 0.0
    _DOMAIN_FAILS.clear()
    _DOMAIN_COOLDOWN.clear()
    _QUERIES_EJECUTADAS.clear()
    for k in list(_CIRCUIT_STATS.keys()):
        _CIRCUIT_STATS[k] = 0


def obtener_resumen_circuitos(lagunas: list[dict[str, object]] | None = None) -> dict[str, object]:
    ahora = time.time()
    en_cb = sorted(d for d, exp in _DOMAIN_COOLDOWN.items() if ahora < exp)
    impacto: dict[str, dict[str, object]] = {}
    for lag in lagunas or []:
        if not isinstance(lag, dict):
            continue
        dom = _dominio_de_url(str(lag.get("url_consulta") or ""))
        if not dom or dom not in en_cb:
            continue
        ini = _safe_int(lag.get("anio_ini"), 0)
        if ini <= 0:
            continue
        fin = max(ini, _safe_int(lag.get("anio_fin"), ini))
        entry = impacto.setdefault(dom, {"lagunas": 0, "anio_min": ini, "anio_max": fin})
        entry["lagunas"] = _safe_int(entry.get("lagunas"), 0) + 1
        entry["anio_min"] = min(_safe_int(entry.get("anio_min"), ini), ini)
        entry["anio_max"] = max(_safe_int(entry.get("anio_max"), fin), fin)
    return {
        "http_ok": _CIRCUIT_STATS["http_ok"],
        "http_skip_cb": _CIRCUIT_STATS["http_skip_cb"],
        "dedup_query": _CIRCUIT_STATS["dedup_query"],
        "ssrf_block": _CIRCUIT_STATS["ssrf_block"],
        "dominios_en_cooldown": en_cb,
        "impacto_cooldown": impacto,
    }


def _limpiar(txt: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn"
    ).lower().strip()


def _md5_corto(texto: str, longitud: int = 8) -> str:
    return hashlib.md5(texto.encode("utf-8"), usedforsecurity=False).hexdigest()[:longitud]


def _safe_int(valor: object, default: int = 0) -> int:
    if isinstance(valor, bool):
        return default
    if isinstance(valor, (int, float)):
        return int(valor)
    s = str(valor or "").strip()
    m = re.search(r"-?\d+", s)
    return int(m.group(0)) if m is not None else default


def _dominio_de_url(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower().strip()
    except ValueError:
        return ""


def _url_externa_segura(url: str) -> bool:
    try:
        parsed = urlparse(str(url or "").strip())
    except ValueError:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower().strip().strip("[]")
    if (
        not host
        or host in ("localhost", "0.0.0.0", "metadata.google.internal")  # noqa: S104
        or host.endswith((".local", ".localhost"))
    ):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return url_publica_segura(url, verificar_dns=False)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or (isinstance(ip, ipaddress.IPv6Address) and ip.is_site_local)
    )


def _http_en_cooldown(url: str) -> bool:
    dom = _dominio_de_url(url)
    if not dom:
        return True
    exp = _DOMAIN_COOLDOWN.get(dom, 0.0)
    if time.time() < exp:
        _CIRCUIT_STATS["http_skip_cb"] += 1
        return True
    return False


def _registrar_fallo_dominio(url: str, status_code: int = 0) -> None:
    dom = _dominio_de_url(url)
    if not dom:
        return
    if status_code in (401, 403):
        _DOMAIN_COOLDOWN[dom] = time.time() + _DOMAIN_COOLDOWN_S
        return
    fallos = _DOMAIN_FAILS.get(dom, 0) + 1
    _DOMAIN_FAILS[dom] = fallos
    if fallos >= _MAX_FALLOS_DOMINIO:
        _DOMAIN_COOLDOWN[dom] = time.time() + _DOMAIN_COOLDOWN_S


def _registrar_ok_dominio(url: str) -> None:
    dom = _dominio_de_url(url)
    if dom:
        _DOMAIN_FAILS.pop(dom, None)
    _CIRCUIT_STATS["http_ok"] += 1


def _http_get_seguro(
    s: object,
    url: str,
    *,
    params: dict[str, object] | None = None,
    headers: dict[str, str] | None = None,
    timeout: tuple[float, float] | float = (8.0, 18.0),
    max_reintentos: int = 2,
) -> object | None:
    if not _url_externa_segura(url):
        _CIRCUIT_STATS["ssrf_block"] += 1
        return None
    if _http_en_cooldown(url):
        return None
    get_fn = getattr(s, "get", None)
    if not callable(get_fn):
        return None

    for intento in range(max_reintentos):
        try:
            r: object = get_fn(url, params=params, headers=headers, timeout=timeout)
            status = _safe_int(getattr(r, "status_code", 0), 0)
            hdrs = getattr(r, "headers", None)
            if status == 200:
                cl_raw = str(hdrs.get("content-length") or "").strip() if isinstance(hdrs, dict) or hasattr(hdrs, "get") else ""
                if cl_raw.isdigit() and int(cl_raw) > MAX_DOWNLOAD_BYTES:
                    return None
                _registrar_ok_dominio(url)
                return r
            if status in (401, 403):
                _registrar_fallo_dominio(url, status)
                return None
            if status in (404, 410):
                return None
            if status in (429, 502, 503, 504) and intento + 1 < max_reintentos:
                retry_hdr = str(hdrs.get("Retry-After") or "").strip() if hasattr(hdrs, "get") else ""
                espera = float(retry_hdr) if retry_hdr.isdigit() else 2.0 * (intento + 1)
                time.sleep(min(espera, 10.0))
                continue
            _registrar_fallo_dominio(url, status)
            return None
        except Exception:
            if intento + 1 < max_reintentos:
                time.sleep(1.5 * (intento + 1))
                continue
            _registrar_fallo_dominio(url, 0)
            return None
    return None


def _http_post_seguro(
    s: object,
    url: str,
    *,
    data: dict[str, object] | None = None,
    headers: dict[str, str] | None = None,
    timeout: tuple[float, float] | float = (10.0, 22.0),
) -> object | None:
    if not _url_externa_segura(url):
        _CIRCUIT_STATS["ssrf_block"] += 1
        return None
    if _http_en_cooldown(url):
        return None
    post_fn = getattr(s, "post", None)
    if not callable(post_fn):
        return None
    try:
        r: object = post_fn(url, data=data, headers=headers, timeout=timeout)
        status = _safe_int(getattr(r, "status_code", 0), 0)
        if status == 200:
            _registrar_ok_dominio(url)
            return r
        _registrar_fallo_dominio(url, status)
    except Exception:
        _registrar_fallo_dominio(url, 0)
    return None


def _url_carm_busqueda(query: str, solo_imagenes: bool = False) -> str:
    radio = "con_imagenes" if solo_imagenes else "todos"
    return (
        "https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo"
        f"?campo_busqueda={quote(query)}&filtro_radio={radio}&idses=0&pagina=1&num_docs_pagina=50"
    )


def _descubrir_campos_carm(s: object) -> dict[str, str]:
    global _CARM_FORM_CACHE, _CARM_FORM_TS
    if _CARM_FORM_CACHE is not None and (time.time() - _CARM_FORM_TS) < _CARM_FORM_TTL_S:
        return dict(_CARM_FORM_CACHE)

    info: dict[str, str] = {
        "url": "https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo",
        "desde_key": "",
        "hasta_key": "",
        "docs_key": "num_docs_pagina",
        "radio_key": "filtro_radio",
        "radio_img_val": "con_imagenes",
    }
    r = _http_get_seguro(s, info["url"], timeout=(8.0, 14.0), max_reintentos=1)
    if r is not None:
        html_txt = str(getattr(r, "text", "") or "")
        for inp in BeautifulSoup(html_txt, "html.parser").find_all(["input", "select"]):
            name = str(inp.get("name") or "").strip()
            nl = name.lower()
            if any(k in nl for k in ("desde", "fecha_ini", "fec_ini", "fecha1")):
                info["desde_key"] = name
            elif any(k in nl for k in ("hasta", "fecha_fin", "fec_fin", "fecha2")):
                info["hasta_key"] = name
            elif "num_docs" in nl:
                info["docs_key"] = name
    _CARM_FORM_CACHE = dict(info)
    _CARM_FORM_TS = time.time()
    return info


_RE_ENLACE_DETALLE_CARM_LAGUNAS = re.compile(
    r"(detalle|ViewImage|mostrar_visor|archivodoc|visor|idDetalle=|[?&]id=\d)",
    re.I,
)


def _es_basura_carm(txt: str) -> bool:
    t = _limpiar(txt)
    if any(p in t for p in _SERIES_MODERNAS_EXC) or any(p in t for p in _PALABRAS_BASURA):
        return True
    sin_sig = re.sub(r"\b(?:NOT|CAJ|LEG|IAX|PLANERO|HACIENDA|DOC|EXP)[,_/ -]*\d+[^\s|;]*", " ", txt, flags=re.I)
    if re.search(r"\b(18[4-9]\d|19\d{2}|20[0-2]\d)\b", sin_sig):
        if not any(v in t for v in ("salzillo", "zarzillo", "sarcillo", "salcillo")):
            return True
        if any(w in t for w in ("juzgado", "tribunal", "causa", "reemplazo", "sobreseido", "policia")):
            return True
    return False


def _extraer_anio_carm(txt: str) -> int:
    if _es_basura_carm(txt):
        return 0
    limpio = re.sub(r"\b(?:NOT|CAJ|LEG|IAX|PLANERO|HACIENDA|DOC|EXP)[,_/ -]*\d+[^\s|;]*", " ", txt, flags=re.I)
    m_f = re.search(r"\b\d{1,2}[/-]\d{1,2}[/-](169\d|17\d{2}|18[0-3]\d)\b", limpio)
    if m_f is not None:
        return int(m_f.group(1))
    m_y = re.search(r"\b(169[89]|17\d{2}|18[0-3]\d)\b", limpio)
    return int(m_y.group(1)) if m_y is not None else 0


def _extraer_anio_flexible(txt: str, default: int = 1780) -> int:
    m = re.search(r"\b(169[89]|17\d{2}|18\d{2}|19[0-4]\d)\b", str(txt or ""))
    return int(m.group(1)) if m is not None else default


def _enviar_formulario_html(
    s: object,
    url_form: str,
    termino: str,
    campos_preferidos: tuple[str, ...] = (),
) -> tuple[str, str]:
    r0 = _http_get_seguro(s, url_form, timeout=(8.0, 16.0), max_reintentos=1)
    if r0 is None:
        return "", url_form
    txt0 = str(getattr(r0, "text", "") or "")
    if len(txt0) < 400:
        return "", url_form

    base_r0 = str(getattr(r0, "url", url_form))
    soup = BeautifulSoup(txt0, "html.parser")
    form_elegido = None
    for fm in soup.find_all("form"):
        if any(
            str(i.get("type") or "text").lower() in ("text", "search")
            for i in fm.find_all(["input", "select"])
        ):
            form_elegido = fm
            break
    if form_elegido is None:
        return txt0, base_r0

    action = urljoin(base_r0, str(form_elegido.get("action") or url_form))
    method = str(form_elegido.get("method") or "get").lower()
    payload: dict[str, object] = {}
    campo_texto = ""

    for el in form_elegido.find_all(["input", "select"]):
        nom = str(el.get("name") or "").strip()
        if not nom:
            continue
        if el.name == "select":
            opts = el.find_all("option")
            sel = next((o for o in opts if o.has_attr("selected")), opts[0] if opts else None)
            if sel is None:
                payload[nom] = ""
            elif sel.has_attr("value"):
                payload[nom] = str(sel.get("value") or "")
            else:
                payload[nom] = str(sel.get_text(strip=True))
            continue
        tp = str(el.get("type") or "text").lower()
        if tp in ("submit", "button", "reset", "image", "file"):
            continue
        if tp in ("checkbox", "radio"):
            if el.has_attr("checked"):
                payload[nom] = str(el.get("value") or "on")
            continue
        payload[nom] = str(el.get("value") or "")
        if tp in ("text", "search") and not campo_texto:
            if not campos_preferidos or any(cp in nom.lower() for cp in campos_preferidos):
                campo_texto = nom

    if not campo_texto:
        for el in form_elegido.find_all("input"):
            if str(el.get("type") or "text").lower() in ("text", "search") and el.get("name"):
                campo_texto = str(el["name"]).strip()
                break
    if not campo_texto:
        return txt0, action

    payload[campo_texto] = termino
    hdrs = {"Referer": base_r0}
    if method == "post":
        r1 = _http_post_seguro(s, action, data=payload, headers=hdrs, timeout=(10.0, 22.0))
    else:
        r1 = _http_get_seguro(s, action, params=payload, headers=hdrs, timeout=(10.0, 22.0), max_reintentos=1)
    if r1 is None:
        return "", action
    return str(getattr(r1, "text", "") or ""), str(getattr(r1, "url", action))


def asegurar_pestanas_lagunas(sheets_svc: object, sheet_id: str, sheets_exec_fn: object) -> dict[str, int]:
    """Crea (si faltan) Salzillo_Lagunas y Salzillo_Hemeroteca_Cruce."""
    if not callable(sheets_exec_fn):
        return {}
    sp_fn = getattr(sheets_svc, "spreadsheets", None)
    if not callable(sp_fn):
        return {}
    sp = sp_fn()
    get_fn = getattr(sp, "get", None)
    batch_fn = getattr(sp, "batchUpdate", None)
    vals_fn = getattr(sp, "values", None)
    if not (callable(get_fn) and callable(batch_fn) and callable(vals_fn)):
        return {}

    meta_raw: object = sheets_exec_fn(get_fn(spreadsheetId=sheet_id))
    meta_sheets = meta_raw.get("sheets", []) if isinstance(meta_raw, dict) else []
    ids: dict[str, int] = {}
    if isinstance(meta_sheets, list):
        for sh in meta_sheets:
            if isinstance(sh, dict) and isinstance(sh.get("properties"), dict):
                pr = sh["properties"]
                ids[str(pr.get("title") or "")] = _safe_int(pr.get("sheetId"), 0)

    esquemas: dict[str, list[str]] = {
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
    vals_obj = vals_fn()
    upd_fn = getattr(vals_obj, "update", None)
    for nom, cols in esquemas.items():
        if nom not in ids:
            resp: object = sheets_exec_fn(
                batch_fn(
                    spreadsheetId=sheet_id,
                    body={"requests": [{"addSheet": {"properties": {"title": nom}}}]},
                )
            )
            if isinstance(resp, dict) and isinstance(resp.get("replies"), list) and resp["replies"]:
                r0 = resp["replies"][0]
                if isinstance(r0, dict) and isinstance(r0.get("addSheet"), dict):
                    pr2 = r0["addSheet"].get("properties")
                    if isinstance(pr2, dict):
                        ids[nom] = _safe_int(pr2.get("sheetId"), 0)
            if callable(upd_fn):
                sheets_exec_fn(
                    upd_fn(
                        spreadsheetId=sheet_id,
                        range=f"'{nom}'!A1",
                        valueInputOption="RAW",
                        body={"values": [cols]},
                    )
                )
    return ids


def _extraer_protocolos_vecinos(
    docs_rows: list[list[object]],
    props_rows: list[list[object]],
    obras_rows: list[list[object]],
) -> list[tuple[int, str]]:
    cajas: dict[int, int] = {}
    tuplas: list[tuple[list[object], int, int]] = []
    tuplas.extend((x, 1, 3) for x in (docs_rows or []))
    tuplas.extend((x, 0, 2) for x in (props_rows or []))
    tuplas.extend((x, 0, 2) for x in (obras_rows or []))

    for r, idx_a, idx_s in tuplas:
        if len(r) <= max(idx_a, idx_s):
            continue
        anio = _safe_int(r[idx_a], 0)
        m = re.search(r"\bNOT,(\d{3,5})\b", str(r[idx_s] or ""), re.I)
        if m is not None and ANIO_MIN <= anio <= ANIO_MAX:
            cajas[int(m.group(1))] = anio

    vecinos: list[tuple[int, str]] = []
    vistos: set[int] = set(cajas.keys())
    for delta in (-1, 1, -2, 2, -3, 3):
        for num, anio in sorted(cajas.items()):
            cand = num + delta
            if cand > 0 and cand not in vistos:
                vistos.add(cand)
                vecinos.append((anio, f"ref_id: NOT,{cand}*"))
            if len(vecinos) >= 24:
                return vecinos
    return vecinos


def _extraer_red_actores_desde_corpus(
    docs_rows: list[list[object]],
    props_rows: list[list[object]],
    obras_rows: list[list[object]],
) -> list[tuple[str, str]]:
    conteo: dict[str, int] = {}

    def _contar(texto: object, peso: int = 1) -> None:
        for m in re.finditer(
            r"\b([A-ZÁÉÍÓÚÑ][a-záéíóúñ]{4,}(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{4,})?)\b",
            str(texto or ""),
        ):
            toks = [_limpiar(t) for t in m.group(1).strip().split()]
            if all(t in _ACTORES_IGNORAR for t in toks) or any(
                t in (
                    "salzillo", "zarzillo", "sarcillo", "salcillo", "murcia", "convento",
                    "parroquia", "calle", "plaza", "pago", "partido", "acequia", "senora", "senor",
                )
                for t in toks
            ):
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

    prioritarios = (
        "taibilla", "taivilla", "vallejos", "alcaraz", "dufau", "villandera",
        "riquelme", "roque lopez", "pedrinan", "pereniguez", "martinez ros", "blanes",
    )
    top: list[tuple[str, str]] = []
    for nom, sc in sorted(conteo.items(), key=lambda x: x[1], reverse=True):
        if sc >= 2 or any(p in nom for p in prioritarios):
            top.append((nom, f'"{nom}" AND (salzillo OR zarzillo OR sarcillo OR salcillo OR escultor OR moreral OR seda)'))
        if len(top) >= 10:
            break
    return top


def analizar_lagunas_cronologicas(
    docs_rows: list[list[object]],
    props_rows: list[list[object]],
    obras_rows: list[list[object]],
    indice_rows: list[list[object]],
) -> list[dict[str, object]]:
    """Detecta huecos temporales, documentos con `[ilegible]`/truncados y fuentes académicas."""
    por_anio: dict[int, int] = {}
    rescate_ilegibles: list[tuple[int, str, str, str]] = []
    for r in docs_rows or []:
        if len(r) < 9:
            continue
        y = _safe_int(r[1], 0)
        if ANIO_MIN <= y <= ANIO_MAX:
            por_anio[y] = por_anio.get(y, 0) + 1
        sig = str(r[3] or "").strip()
        escr = str(r[4] or "").strip()
        txt_d = str(r[8] or "")
        grado = str(r[12] if len(r) > 12 else "").upper()
        n_ileg = len(re.findall(r"\[(?:ilegible|dudoso|\?)[^\]]*\]", txt_d, re.I))
        truncado = "folios transcritos" in txt_d.lower() or "PARCIAL" in grado or "DUDOSA" in grado
        if n_ileg >= 2 or truncado or "ilegible" in _limpiar(escr):
            rescate_ilegibles.append((y, sig, f"ilegibles={n_ileg}, escribano='{escr}', grado={grado}", str(r[0] or "")))

    for ro in obras_rows or []:
        if len(ro) >= 8:
            y_o = _safe_int(ro[0], 0)
            sig_o = str(ro[2] or "").strip()
            ob_txt = str(ro[4] or "")
            imp_txt = str(ro[7] or "")
            if "ilegible" in _limpiar(f"{ob_txt} {imp_txt}") and sig_o:
                rescate_ilegibles.append((y_o, sig_o, f"Obra/importe ilegible en {sig_o}", sig_o))

    pend_por_anio: dict[int, int] = {}
    for ri in indice_rows or []:
        if len(ri) >= 8 and str(ri[7]).strip().upper() in ("PENDIENTE", "ERROR_IA_REINTENTAR"):
            yi = _safe_int(ri[1], 0)
            if ANIO_MIN <= yi <= ANIO_MAX:
                pend_por_anio[yi] = pend_por_anio.get(yi, 0) + 1

    hoy = datetime.now().strftime("%Y-%m-%d %H:%M")
    lagunas: list[dict[str, object]] = []
    ids_vistos: set[str] = set()

    def _add(
        eje: str,
        a_ini: int,
        a_fin: int,
        prio: str,
        motivo: str,
        query: str,
        fuente: str = "AGRM_CARM",
        url_q: str = "",
        estado: str = "PENDIENTE",
    ) -> None:
        lid = "LAG_" + _md5_corto(f"{eje}|{a_ini}|{a_fin}|{fuente}|{query[:65]}", 10).upper()
        if lid in ids_vistos:
            return
        ids_vistos.add(lid)
        lagunas.append(
            {
                "id_laguna": lid,
                "eje": eje,
                "anio_ini": a_ini,
                "anio_fin": a_fin,
                "prioridad": prio,
                "motivo": motivo,
                "query": query,
                "fuente": fuente,
                "url_consulta": url_q,
                "resultados": 0,
                "estado": estado,
                "fecha": hoy,
            }
        )

    # Prioridad máxima: documentos propios con [ilegible] o lectura parcial + bibliografía externa por año.
    vistos_rescate: set[str] = set()
    for yr, sigr, motr, _ in rescate_ilegibles[:16]:
        if sigr in vistos_rescate:
            continue
        vistos_rescate.add(sigr)
        sig_q = re.sub(r",?\s*fol\.?.*$", "", sigr, flags=re.I).strip()
        _add(
            "RESCATE_ILEGIBLE",
            yr or ANIO_MIN,
            yr or ANIO_MAX,
            "ALTA",
            f"Rescate paleográfico / bibliográfico requerido en [{yr}] {sigr}: {motr}.",
            f'Francisco Salzillo "{sig_q}"' if sig_q else f"Francisco Salzillo {yr}",
            "OPENALEX_ACADEMICO",
            f"https://api.openalex.org/works?search={quote(f'Francisco Salzillo {yr or 1750}')}",
            estado="RESCATE_PENDIENTE",
        )

    hueco_ini: int | None = None
    for y in range(1698, 1786):
        if y not in por_anio:
            if hueco_ini is None:
                hueco_ini = y
        elif hueco_ini is not None:
            if (y - hueco_ini) >= 2:
                a_fin = y - 1
                en_cola = sum(pend_por_anio.get(yy, 0) for yy in range(hueco_ini, a_fin + 1))
                extra = f" ({en_cola} ya en cola)" if en_cola > 0 else ""
                q = "(salzillo OR zarzillo OR sarcillo OR salcillo OR zarcillo)"
                _add(
                    "HUECO_TEMPORAL",
                    hueco_ini,
                    a_fin,
                    "ALTA" if (1707 <= hueco_ini <= 1784) else "MEDIA",
                    f"Sin documento verificado entre {hueco_ini} y {a_fin} ({a_fin - hueco_ini + 1} años){extra}.",
                    q,
                    "AGRM_CARM",
                    _url_carm_busqueda(q, solo_imagenes=False),
                )
            hueco_ini = None
    if hueco_ini is not None and (1785 - hueco_ini + 1) >= 2:
        en_cola = sum(pend_por_anio.get(yy, 0) for yy in range(hueco_ini, 1786))
        extra = f" ({en_cola} ya en cola)" if en_cola > 0 else ""
        q = "(salzillo OR zarzillo OR sarcillo OR salcillo OR zarcillo)"
        _add(
            "HUECO_TEMPORAL",
            hueco_ini,
            1785,
            "ALTA",
            f"Sin documento verificado entre {hueco_ini} y 1785 ({1785 - hueco_ini + 1} años){extra}.",
            q,
            "AGRM_CARM",
            _url_carm_busqueda(q, solo_imagenes=False),
        )

    for a_ini, a_fin, eje, desc, queries in HITOS_RASTREO_BUSQUEDA:
        n_docs = sum(por_anio.get(y, 0) for y in range(a_ini, a_fin + 1))
        if n_docs < 3:
            for q in queries:
                _add(
                    eje,
                    a_ini,
                    a_fin,
                    "ALTA",
                    f"Cobertura baja ({n_docs} doc/s): {desc}",
                    q,
                    "AGRM_CARM",
                    _url_carm_busqueda(q, solo_imagenes=False),
                )

    # Motores bibliográficos académicos para recuperar datos de legajos no digitalizados en CARM
    for q_oa, mot_oa in (
        ("Francisco Salzillo protocolo notarial Murcia", "OpenAlex: estudios con protocolos notariales no digitalizados."),
        ("Nicolas Salzillo Capua Murcia testamento 1727", "OpenAlex: orígenes italianos y testamento de Nicolás."),
        ("Francisco Salzillo testamento 1783 Capuchinas Roque Lopez", "OpenAlex: testamento 1783, Capuchinas y obrador."),
        ("Francisco Salzillo escultura vestir policromia seda", "OpenAlex: técnica material, enlienzado y seda."),
    ):
        _add("ACADEMICO_OPENALEX", ANIO_MIN, 2026, "ALTA", mot_oa, q_oa, "OPENALEX_ACADEMICO", f"https://api.openalex.org/works?search={quote(q_oa)}")

    for q_cr, mot_cr in (
        ("Francisco Salzillo Murcia escultura", "Crossref: monografías y artículos académicos sobre Salzillo."),
        ("Roque Lopez discipulo Salzillo Murcia", "Crossref: obrador y discípulos de Salzillo."),
    ):
        _add("ACADEMICO_CROSSREF", ANIO_MIN, 2026, "MEDIA", mot_cr, q_cr, "CROSSREF_ACADEMICO", f"https://api.crossref.org/works?query={quote(q_cr)}")

    _add("CARMESI_AUTOMATICO", ANIO_MIN, 1900, "ALTA", "Partidas bautismo/defunción y documentos Murcia en Proyecto Carmesí.", "Salzillo", "CARMESI", "https://www.regmurcia.com/servlet/s.Sl?METHOD=FRMSENCILLA2&sit=c,373,m,139,serv,Carmesi")
    _add("AMM_ARCHIVO", ANIO_MIN, 1945, "ALTA", "Actas capitulares, padrones y fondos en Archivo Municipal de Murcia.", "Salzillo", "AMM_ARCHIVO", "https://www.archivodemurcia.es/p_pandora4/results.vm?o=&w=Salzillo&f=&l=25&t=%2Bcreation&s=0&c=1&lang=es&view=archivo")
    _add("AMM_HEMEROTECA", 1800, 1945, "ALTA", "Prensa histórica municipal de Murcia sobre obras y restauraciones.", "Salzillo", "AMM_HEMEROTECA", "https://www.archivodemurcia.es/p_pandora4/results.vm?o=&w=Salzillo&f=&l=25&t=%2Bcreation&s=0&c=1&lang=es&view=hemeroteca")
    _add("PARES_AUTOMATICO", ANIO_MIN, 1850, "ALTA", "Expedientes de Francisco y Nicolás Salzillo en PARES.", "Francisco Salzillo", "PARES", "https://pares.mcu.es/ParesBusquedas20/catalogo/search")
    _add("PARES_ORIGEN", 1695, 1735, "ALTA", "Búsqueda previa de Nicolás Salzillo / Alcaraz en PARES.", "Nicolas Salzillo", "PARES", "https://pares.mcu.es/ParesBusquedas20/catalogo/search")
    _add("HISPANA_SRU", ANIO_MIN, 1945, "ALTA", "Recolector nacional Hispana SRU/XML (archivos y museos españoles).", "Salzillo", "HISPANA_SRU", "https://hispana.mcu.es/i18n/sru/sru.cmd?version=1.1&operation=searchRetrieve&query=Salzillo&maximumRecords=25")
    _add("BVPB_LIBROS", 1780, 1945, "ALTA", "Monografías históricas (Fuentes y Ponte, Sánchez Jara, Escobar) en BVPB.", "Salzillo", "BVPB", "https://bvpb.mcu.es/es/consulta/busqueda.do")
    _add("BVPH_PRENSA", 1777, 1945, "ALTA", "Prensa histórica española (BVPH) sobre enlienzados, accidentes y 1936.", "Salzillo Murcia", "BVPH", "https://prensahistorica.mcu.es/es/consulta/busqueda.do")
    _add("BNE_SPARQL_BDH", 1750, 1945, "ALTA", "BNE Datos Abiertos SPARQL + Biblioteca Digital Hispánica.", "Salzillo", "BNE", "https://bdh.bne.es/bnesearch/Search.do")
    _add("CERES_MUSEOS", ANIO_MIN, 1935, "ALTA", "CER.es Museos de España: fichas materiales, medidas y fotos antiguas.", "Salzillo", "CERES", "https://ceres.mcu.es/pages/Main")
    _add("EUROPEANA_PATRIMONIO", ANIO_MIN, 1945, "MEDIA", "Europeana: piezas y bibliografía patrimonial sobre Salzillo.", "Salzillo", "EUROPEANA", "https://api.europeana.eu/record/v2/search.json")

    _add("INTERNET_ARCHIVE", ANIO_MIN, 1945, "ALTA", "Internet Archive: impresos y bibliografía histórica sobre Salzillo (full-text).", "Salzillo", "INTERNET_ARCHIVE", "https://archive.org/advancedsearch.php")
    _add("GOOGLE_BOOKS", ANIO_MIN, 1945, "MEDIA", "Google Books: ediciones y monografías sobre Salzillo.", "Francisco Salzillo", "GOOGLE_BOOKS", "https://www.googleapis.com/books/v1/volumes")
    _add("MET_MUSEUM", ANIO_MIN, 1945, "MEDIA", "Met Museum Open Access: grabados y modelos iconográficos de Salzillo.", "Salzillo", "MET_MUSEUM", "https://collectionapi.metmuseum.org/public/collection/v1/search")
    _add("AIC_CHICAGO", ANIO_MIN, 1945, "MEDIA", "Art Institute of Chicago: piezas y grabados relacionados con Salzillo.", "Salzillo", "AIC", "https://api.artic.edu/api/v1/artworks/search")
    _add("GALlica_BNF", ANIO_MIN, 1945, "ALTA", "Gallica BnF: fuentes napolitanas, grabados franceses y bibliografía sobre Salzillo.", "Salzillo", "GALICA", "https://gallica.bnf.fr/SRU")
    _add("HATHITRUST", ANIO_MIN, 1945, "MEDIA", "HathiTrust: Extracted Features de obras sobre Salzillo (minería legal).", "Salzillo", "HATHITRUST", "https://catalog.hathitrust.org/api/volumes/brief/json")
    _add("ICCU_OAI", ANIO_MIN, 1945, "ALTA", "Internet Culturale (ICCU): fuentes napolitanas e italianas sobre Salzillo (OAI-PMH).", "Salzillo", "ICCU_OAI", "https://www.internetculturale.it/oai")
    _add("ARCHIVO_NAPOLI", ANIO_MIN, 1945, "ALTA", "Archivio Storico di Napoli: fondos notariales de la familia Salzillo.", "Salzillo", "ARCHIVO_NAPOLI", "https://www.archiviodistatonapoli.beniculturali.it/ricerca")
    _add("BNN_NAPOLI", ANIO_MIN, 1945, "MEDIA", "Biblioteca Nazionale di Napoli: fondos sobre Salzillo.", "Salzillo", "BNN_NAPOLI", "https://opac.bnn.it/ricerca")
    _add("TDX_TESIS", ANIO_MIN, 2026, "MEDIA", "TDX: tesis doctorales sobre Salzillo y escultura murciana.", "Francisco Salzillo", "TDX_TESIS", "https://www.tdx.cat/handle/10803/search")
    _add("TESEO_TESIS", ANIO_MIN, 2026, "MEDIA", "TESEO: tesis españolas sobre Salzillo.", "Francisco Salzillo", "TESEO_TESIS", "https://www.educacion.gob.es/teseo/irABuscarTesis.do")
    _add("SEMANTIC_SCHOLAR", ANIO_MIN, 1945, "MEDIA", "Semantic Scholar: artículos y libros académicos sobre Salzillo.", "Francisco Salzillo Murcia", "SEMANTIC_SCHOLAR", "https://api.semanticscholar.org/graph/v1/paper/search")
    _add("DPLA", ANIO_MIN, 1945, "MEDIA", "DPLA: biblioteca digital estadounidense con fondos sobre Salzillo.", "Salzillo", "DPLA", "https://api.dp.la/v2/items")
    _add("WIKIMEDIA_COMMONS", ANIO_MIN, 2026, "ALTA", "Wikimedia Commons: imágenes de obras de Salzillo.", "Salzillo", "WIKIMEDIA_COMMONS", "https://commons.wikimedia.org/w/index.php?search=Salzillo")
    _add("WIKIDATA_SALZILLO", ANIO_MIN, 2026, "ALTA", "Wikidata: obras y entidades estructuradas de Salzillo (SPARQL).", "Salzillo", "WIKIDATA_SALZILLO", "https://www.wikidata.org/wiki/Q356169")
    _add("DIALNET", ANIO_MIN, 2026, "ALTA", "Dialnet: repositorio académico español con artículos y tesis sobre Salzillo.", "Salzillo", "DIALNET", "https://dialnet.unirioja.es/servlet/busquedadoc")
    _add("RECOLECTA", ANIO_MIN, 2026, "MEDIA", "Recolecta: repositorios institucionales españoles con documentos sobre Salzillo.", "Salzillo", "RECOLECTA", "https://recolecta.fecyt.es/search")
    _add("DOAJ", ANIO_MIN, 2026, "MEDIA", "DOAJ: revistas de acceso abierto con artículos sobre Salzillo.", "Salzillo", "DOAJ", "https://doaj.org/search/articles")

    for q_um, mot_um in (
        ("Salzillo testamento inventario protocolo", "Transcripciones de testamento/inventarios en UM."),
        ("Salzillo morerales seda huerta Murcia", "Estudios abiertos sobre patrimonio y seda."),
        ("Salzillo enlienzado policromia vestir escultura", "Materialidad s. XVIII vs enlienzado."),
        ("Salzillo Guerra Civil 1936 restauracion", "Daños 1936–1940 y restauraciones."),
    ):
        _add("DIGITUM_UM_API", ANIO_MIN, 2026, "MEDIA", mot_um, q_um, "DIGITUM_UM", f"https://digitum.um.es/digitum/discover?query={quote(q_um)}")

    for actor, q_act in _extraer_red_actores_desde_corpus(docs_rows, props_rows, obras_rows):
        _add("RED_ACTORES", ANIO_MIN, ANIO_MAX, "MEDIA", f"Rastreo por actor/escribano recurrente: {actor}.", q_act, "AGRM_CARM", _url_carm_busqueda(q_act, False))
    for anio_v, q_v in _extraer_protocolos_vecinos(docs_rows, props_rows, obras_rows):
        _add("PROTOCOLO_VECINO", max(ANIO_MIN, anio_v - 3), min(ANIO_MAX, anio_v + 3), "MEDIA", f"Legajo vecino de protocolo confirmado (~{anio_v}).", q_v, "AGRM_CARM", _url_carm_busqueda(q_v, False))

    for qw, ejew, motw in (
        ('site:regmurcia.com "Salzillo" ("protocolo" OR "testamento" OR "NOT," OR "moreral" OR "seda")', "CARMESI_WEB", "Signaturas en Proyecto Carmesí."),
        ('site:dialnet.unirioja.es "Francisco Salzillo" ("protocolo" OR "NOT," OR "seda" OR "Roque Lopez" OR "Taibilla")', "DIALNET_WEB", "Artículos en Dialnet con signaturas."),
        ('"Francisco Salzillo" ("NOT," OR "AHPM" OR "AGRM") Murcia protocolo', "SIGNATURAS_WEB", "Signaturas notariales en bibliografía abierta."),
        ('"Salzillo" ("1936" OR "1939" OR "1940") ("destrui" OR "restaur" OR "mutila") Murcia', "GUERRA_WEB", "Daños y restauraciones 1936–1940."),
    ):
        _add(ejew, ANIO_MIN, 2026, "MEDIA", motw, qw, "WEB_ABIERTA", f"https://duckduckgo.com/?q={quote(qw)}")

    return lagunas


def _reconstruir_abstract_openalex(inv_idx: object) -> str:
    if not isinstance(inv_idx, dict):
        return ""
    pos_map: dict[int, str] = {}
    for palabra, pos_list in inv_idx.items():
        if not isinstance(pos_list, list):
            continue
        for pos in pos_list:
            if isinstance(pos, int) and 0 <= pos < 600:
                pos_map[pos] = str(palabra)
    if not pos_map:
        return ""
    return " ".join(pos_map[p] for p in sorted(pos_map.keys()))


def _extraer_signaturas_de_texto(texto: str) -> set[str]:
    sigs: set[str] = set()
    for m in re.finditer(r"\b(NOT|HACIENDA|CAJ|LEG)[,\s]+(\d{3,5})\b", texto, re.I):
        sigs.add(f"{m.group(1).upper()},{m.group(2)}")
    for m2 in re.finditer(r"\bAHPM\s*(?:leg\.?|prot\.?|caja)?\s*(\d{3,5})\b", texto, re.I):
        sigs.add(f"NOT,{m2.group(1)}")
    return sigs


def _buscar_openalex_academico(
    s: object,
    query: str,
    claves_ya: set[str],
    sigs_detectadas: set[str],
) -> list[dict[str, object]]:
    """Consulta OpenAlex API (gratuita, sin clave) para hallar estudios y legajos citados."""
    dedup_k = f"OA|{query}"
    if dedup_k in _QUERIES_EJECUTADAS:
        _CIRCUIT_STATS["dedup_query"] += 1
        return []
    _QUERIES_EJECUTADAS.add(dedup_k)

    r = _http_get_seguro(
        s,
        "https://api.openalex.org/works",
        params={
            "search": query,
            "per-page": "10",
            "select": "id,doi,title,publication_year,authorships,primary_location,open_access,abstract_inverted_index",
        },
        headers={"User-Agent": _UA_ACADEMICA, "Accept": "application/json"},
        timeout=(8.0, 16.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    try:
        json_fn = getattr(r, "json", None)
        data: object = json_fn() if callable(json_fn) else {}
    except Exception as e_oa:
        print(f"   [Aviso OpenAlex JSON] {redactar_secretos(str(e_oa))[:120]}")
        return []
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        return []

    out: list[dict[str, object]] = []
    for wk in results:
        if not isinstance(wk, dict):
            continue
        tit = str(wk.get("title") or "").strip()
        if not tit or not any(k in _limpiar(tit) for k in ("salzillo", "salcillo", "zarzillo", "murcia", "roque lopez")):
            continue
        oa_id = str(wk.get("id") or "").split("/")[-1]
        doi = str(wk.get("doi") or "").strip()
        pub_y = _safe_int(wk.get("publication_year"), 0)

        oa_obj = wk.get("open_access")
        oa_url = str(oa_obj.get("oa_url") or "") if isinstance(oa_obj, dict) else ""
        prim_loc = wk.get("primary_location")
        landing_u = str(prim_loc.get("landing_page_url") or "") if isinstance(prim_loc, dict) else ""
        url_fuente = oa_url or doi or landing_u or f"https://openalex.org/{oa_id}"
        if not _url_externa_segura(url_fuente):
            continue

        autores_raw = wk.get("authorships")
        autores: list[str] = []
        if isinstance(autores_raw, list):
            for au in autores_raw[:3]:
                if isinstance(au, dict) and isinstance(au.get("author"), dict):
                    dn = str(au["author"].get("display_name") or "").strip()
                    if dn:
                        autores.append(dn)
        autor_str = ", ".join(autores) or "Autor académico"

        abst = _reconstruir_abstract_openalex(wk.get("abstract_inverted_index"))
        sigs_detectadas.update(_extraer_signaturas_de_texto(f"{tit} {abst}"))

        clave = f"BNE:OA_{oa_id or _md5_corto(url_fuente, 8)}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        anio_hist = min(ANIO_MAX_EXT, _extraer_anio_flexible(f"{tit} {abst}", 1780))
        cita_acad = f"[BIBLIOGRAFIA_SECUNDARIA_CITADA: {autor_str} ({pub_y or 's/f'})]"
        res_abs = f"{cita_acad} {tit}. {abst[:240]}".strip()
        out.append(
            {
                "clave_doc": clave,
                "anio": anio_hist,
                "signatura": f"BIBLIO_OA_{oa_id[:10]}",
                "grafia": "BIBLIOGRAFIA_SECUNDARIA_CITADA",
                "titulo_catalogo": res_abs[:420],
                "url_fuente": url_fuente,
                "img_url": "EXT_ACADEMICO",
            }
        )
    return out


def _buscar_crossref_academico(
    s: object,
    query: str,
    claves_ya: set[str],
    sigs_detectadas: set[str],
) -> list[dict[str, object]]:
    """Consulta Crossref API para localizar monografías y artículos citados."""
    dedup_k = f"CR|{query}"
    if dedup_k in _QUERIES_EJECUTADAS:
        _CIRCUIT_STATS["dedup_query"] += 1
        return []
    _QUERIES_EJECUTADAS.add(dedup_k)

    r = _http_get_seguro(
        s,
        "https://api.crossref.org/works",
        params={"query": query, "rows": "8", "select": "DOI,title,author,published,URL,abstract"},
        headers={"User-Agent": _UA_ACADEMICA, "Accept": "application/json"},
        timeout=(8.0, 16.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    try:
        json_fn = getattr(r, "json", None)
        data: object = json_fn() if callable(json_fn) else {}
    except Exception as e_cr:
        print(f"   [Aviso Crossref JSON] {redactar_secretos(str(e_cr))[:120]}")
        return []
    msg = data.get("message") if isinstance(data, dict) else None
    items = msg.get("items") if isinstance(msg, dict) else None
    if not isinstance(items, list):
        return []

    out: list[dict[str, object]] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        t_raw = it.get("title")
        tit = str(t_raw[0] if isinstance(t_raw, list) and t_raw else (t_raw or "")).strip()
        if not tit or not any(k in _limpiar(tit) for k in ("salzillo", "salcillo", "zarzillo", "roque lopez")):
            continue
        doi = str(it.get("DOI") or "").strip()
        url_f = str(it.get("URL") or (f"https://doi.org/{doi}" if doi else "")).strip()
        if not url_f or not _url_externa_segura(url_f):
            continue
        abst = re.sub(r"<[^>]+>", " ", str(it.get("abstract") or "")).strip()
        sigs_detectadas.update(_extraer_signaturas_de_texto(f"{tit} {abst}"))

        auth_raw = it.get("author")
        autores: list[str] = []
        if isinstance(auth_raw, list):
            for au in auth_raw[:2]:
                if isinstance(au, dict):
                    nom = f"{au.get('given', '')} {au.get('family', '')}".strip()
                    if nom:
                        autores.append(nom)
        pub_obj = it.get("published")
        pub_y = 0
        if isinstance(pub_obj, dict) and isinstance(pub_obj.get("date-parts"), list) and pub_obj["date-parts"]:
            dp0 = pub_obj["date-parts"][0]
            if isinstance(dp0, list) and dp0:
                pub_y = _safe_int(dp0[0], 0)

        h_id = _md5_corto(doi or url_f, 8)
        clave = f"BNE:CR_{h_id}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        cita = f"[BIBLIOGRAFIA_SECUNDARIA_CITADA: {', '.join(autores) or 'Autor académico'} ({pub_y or 's/f'})]"
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(f"{tit} {abst}", 1780)),
                "signatura": f"BIBLIO_CR_{h_id}",
                "grafia": "BIBLIOGRAFIA_SECUNDARIA_CITADA",
                "titulo_catalogo": f"{cita} {tit}. {abst[:200]}".strip()[:420],
                "url_fuente": url_f,
                "img_url": "EXT_ACADEMICO",
            }
        )
    return out


def _buscar_europeana_salzillo(
    s: object,
    query: str,
    claves_ya: set[str],
) -> list[dict[str, object]]:
    eur_key = os.environ.get("EUROPEANA_API_KEY", "").strip()
    if not eur_key:
        return []
    r = _http_get_seguro(
        s,
        "https://api.europeana.eu/record/v2/search.json",
        params={"wskey": eur_key, "query": query, "rows": "12", "profile": "standard"},
        timeout=(8.0, 15.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    try:
        json_fn = getattr(r, "json", None)
        data: object = json_fn() if callable(json_fn) else {}
    except Exception as e_eur:
        print(f"   [Aviso Europeana JSON] {redactar_secretos(str(e_eur))[:120]}")
        return []
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []

    out: list[dict[str, object]] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        eid = str(it.get("id") or "").strip()
        tit_raw = it.get("title")
        tit = str(tit_raw[0] if isinstance(tit_raw, list) and tit_raw else (tit_raw or "")).strip()
        if not eid or not tit or "salzillo" not in _limpiar(tit):
            continue
        guid = str(it.get("guid") or f"https://www.europeana.eu/item{eid}").strip()
        if not _url_externa_segura(guid):
            continue
        h_id = _md5_corto(eid, 8)
        clave = f"BNE:EUR_{h_id}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(f"{it.get('year', '')} {tit}", 1770)),
                "signatura": f"EUROPEANA_{h_id}",
                "grafia": "BIBLIOGRAFIA_SECUNDARIA_CITADA",
                "titulo_catalogo": f"[EUROPEANA] {tit[:360]}",
                "url_fuente": guid,
                "img_url": "EXT_ACADEMICO",
            }
        )
    return out


def _buscar_carm_paginado(
    s: object,
    query: str,
    eje: str,
    anio_ini: int,
    anio_fin: int,
    claves_ya: set[str],
    url_fallback: str,
    max_paginas: int = 5,
    es_sonda_ref_id: bool = False,
    solo_imagenes: bool = True,
) -> list[dict[str, object]]:
    dedup_k = f"CARM|{query}|{anio_ini}|{anio_fin}|{int(solo_imagenes)}"
    if dedup_k in _QUERIES_EJECUTADAS:
        _CIRCUIT_STATS["dedup_query"] += 1
        return []
    _QUERIES_EJECUTADAS.add(dedup_k)

    encontrados: list[dict[str, object]] = []
    busc = _descubrir_campos_carm(s)
    for pag in range(1, max_paginas + 1):
        params: dict[str, object] = {
            "campo_busqueda": query,
            busc["radio_key"]: busc["radio_img_val"] if solo_imagenes else "todos",
            "idses": "0",
            "pagina": str(pag),
            busc["docs_key"]: "100",
        }
        if not es_sonda_ref_id and busc["desde_key"] and ANIO_MIN <= anio_ini <= ANIO_MAX:
            params[busc["desde_key"]] = str(anio_ini)
        if not es_sonda_ref_id and busc["hasta_key"] and ANIO_MIN <= anio_fin <= ANIO_MAX:
            params[busc["hasta_key"]] = str(anio_fin)

        r = _http_get_seguro(s, busc["url"], params=params, timeout=(8.0, 18.0), max_reintentos=2)
        if r is None:
            break
        trs = BeautifulSoup(str(getattr(r, "text", "") or ""), "html.parser").find_all("tr")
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
                if not any(
                    k in tl
                    for k in ("salz", "zarz", "sarc", "salc", "escult", "retabl", "imagen", "taib", "taiv", "vallej", "moreral", "seda", "alcaraz")
                ):
                    continue
            img = tr.find("img", src=re.compile(r"archivoconsulta\.carm\.es/.*\.jpe?g", re.I))
            if solo_imagenes and img is None:
                continue
            m_sig = re.search(r"\b(NOT,\d+[^\s|;]*|HACIENDA,\d+[^\s|;]*|CAJ,\d+[^\s|;]*|LEG,\d+[^\s|;]*|[A-Z]{2,8},\d+[^\s|;]*)", txt)
            sig = m_sig.group(1) if m_sig is not None else re.sub(r"\W+", "_", txt[:36])
            det_url = ""
            for a in tr.find_all("a", href=True):
                h = str(a["href"]).strip()
                if not h or h.lower().startswith("javascript:") or h == "#":
                    continue
                cand = urljoin(busc["url"], h)
                if _RE_ENLACE_DETALLE_CARM_LAGUNAS.search(cand):
                    det_url = cand
                    break
            m_id = re.search(r"[?&]id=(\d+)", det_url)
            sufijo_id = m_id.group(1) if m_id is not None else _md5_corto(txt, 8)
            clave = f"CARM:{sig}:{anio}:{sufijo_id}"
            if clave in claves_ya:
                continue
            claves_ya.add(clave)
            encontrados.append(
                {
                    "clave_doc": clave,
                    "anio": anio,
                    "signatura": sig,
                    "grafia": f"LAGUNA:{eje}",
                    "titulo_catalogo": txt,
                    "url_fuente": det_url or url_fallback,
                    "img_url": str(img["src"]).strip() if img is not None else "",
                }
            )
        if len(trs) < 18:
            break
    return encontrados


def _buscar_carmesi(s: object, query: str, url_form: str, claves_ya: set[str]) -> list[dict[str, object]]:
    html_res, base_u = _enviar_formulario_html(s, url_form, query)
    if not html_res:
        return []
    out: list[dict[str, object]] = []
    for a in BeautifulSoup(html_res, "html.parser").find_all("a", href=True):
        href, txt = str(a["href"]).strip(), re.sub(r"\s+", " ", a.get_text(" ", strip=True))
        if len(txt) < 10 or "METHOD=" not in href or not any(k in _limpiar(txt) for k in ("salz", "salc", "zarz", "alcaraz", "taib", "taiv")):
            continue
        full_u = urljoin(base_u, href)
        h_id = _md5_corto(full_u, 8)
        clave = f"CARMESI:{h_id}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(txt, 1780)),
                "signatura": f"CARMESI_{h_id}",
                "grafia": "LAGUNA:CARMESI",
                "titulo_catalogo": txt[:400],
                "url_fuente": full_u,
                "img_url": "EXT_CARMESI",
            }
        )
        if len(out) >= 12:
            break
    return out


def _buscar_amm_pandora4(s: object, url_res: str, eje: str, claves_ya: set[str]) -> list[dict[str, object]]:
    r = _http_get_seguro(s, url_res, timeout=(8.0, 16.0), max_reintentos=1)
    if r is None:
        return []
    txt_r = str(getattr(r, "text", "") or "")
    if len(txt_r) < 400:
        return []
    out: list[dict[str, object]] = []
    for a in BeautifulSoup(txt_r, "html.parser").find_all("a", href=True):
        href, txt = str(a["href"]).strip(), re.sub(r"\s+", " ", a.get_text(" ", strip=True))
        if ("viewer.vm" not in href and "results.vm?q=" not in href) or len(txt) < 6:
            continue
        full_u = urljoin(url_res, href)
        m_id = re.search(r"id=(\d+)", full_u) or re.search(r"parent[:%3A]+(\d+)", full_u)
        oid = m_id.group(1) if m_id is not None else _md5_corto(full_u, 8)
        clave = f"AMM:{oid}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(txt, 1880 if "HEMEROTECA" in eje else 1770)),
                "signatura": f"AMM_{oid}",
                "grafia": f"LAGUNA:{eje}",
                "titulo_catalogo": f"Archivo Municipal Murcia: {txt[:360]}",
                "url_fuente": full_u,
                "img_url": "EXT_AMM",
            }
        )
        if len(out) >= 12:
            break
    return out


def _buscar_pares(s: object, query: str, url_form: str, claves_ya: set[str]) -> list[dict[str, object]]:
    html_res, base_u = _enviar_formulario_html(s, url_form, query, campos_preferidos=("texto", "busqueda", "all"))
    if not html_res:
        return []
    out: list[dict[str, object]] = []
    for a in BeautifulSoup(html_res, "html.parser").find_all("a", href=True):
        href = str(a["href"]).strip()
        if "/catalogo/show/" not in href:
            continue
        full_u = urljoin(base_u, href)
        m_id = re.search(r"/show/(\d+)", full_u)
        if m_id is None:
            continue
        pid, clave = m_id.group(1), f"PARES:{m_id.group(1)}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        parent = a.find_parent(["li", "div", "tr"]) or a
        ptxt = re.sub(r"\s+", " ", parent.get_text(" ", strip=True))
        m_sig = re.search(r"Signatura:\s*([^|.\n]+)", ptxt, re.I)
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(ptxt, 1760)),
                "signatura": m_sig.group(1).strip()[:45] if m_sig is not None else f"PARES_{pid}",
                "grafia": "LAGUNA:PARES",
                "titulo_catalogo": ptxt[:400],
                "url_fuente": full_u,
                "img_url": "EXT_PARES",
            }
        )
        if len(out) >= 12:
            break
    return out


def _buscar_hispana_sru(s: object, query: str, claves_ya: set[str]) -> list[dict[str, object]]:
    r = _http_get_seguro(
        s,
        "https://hispana.mcu.es/i18n/sru/sru.cmd",
        params={"version": "1.1", "operation": "searchRetrieve", "query": query, "maximumRecords": "25"},
        timeout=(8.0, 16.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    txt_xml = str(getattr(r, "text", "") or "")
    if (
        "<" not in txt_xml
        or _REGEX_XML_PELIGROSO.search(txt_xml)
        or len(txt_xml.encode("utf-8", errors="ignore")) > _MAX_XML_BYTES
    ):
        return []
    try:
        root = ET.fromstring(txt_xml)  # noqa: S314
    except ET.ParseError as e_his:
        print(f"   [Aviso Hispana XML] {redactar_secretos(str(e_his))[:120]}")
        return []

    out: list[dict[str, object]] = []
    for rec in root.iter():
        if not rec.tag.lower().endswith("recorddata"):
            continue
        tit = fec = id_url = ""
        for el in rec.iter():
            tl, val = el.tag.lower(), (el.text or "").strip()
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
        h_id = _md5_corto(id_url, 8)
        clave = f"HISPANA:{h_id}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(f"{fec} {tit}", 1900)),
                "signatura": f"HISPANA_{h_id}",
                "grafia": "LAGUNA:HISPANA_SRU",
                "titulo_catalogo": f"{tit[:320]} ({fec})" if fec else tit[:380],
                "url_fuente": id_url,
                "img_url": "EXT_DIGIBIB",
            }
        )
    return out


def _buscar_digibib(s: object, url_form: str, prefijo: str, query: str, claves_ya: set[str]) -> list[dict[str, object]]:
    html_res, base_u = _enviar_formulario_html(s, url_form, query, campos_preferidos=("campo", "texto", "general", "busq"))
    if not html_res:
        return []
    out: list[dict[str, object]] = []
    for a in BeautifulSoup(html_res, "html.parser").find_all("a", href=True):
        href = str(a["href"]).strip()
        if "registro.do" not in href and "grupo.do" not in href:
            continue
        full_u = urljoin(base_u, href)
        m_id = re.search(r"(?:id|path)=(\d+)", full_u)
        rid = m_id.group(1) if m_id is not None else _md5_corto(full_u, 8)
        clave = f"{prefijo}:{rid}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        parent = a.find_parent(["li", "div", "tr"]) or a
        txt = re.sub(r"\s+", " ", parent.get_text(" ", strip=True)) or str(a.get_text(" ", strip=True))
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(txt, 1900)),
                "signatura": f"{prefijo}_{rid}",
                "grafia": f"LAGUNA:{prefijo}",
                "titulo_catalogo": txt[:400],
                "url_fuente": full_u,
                "img_url": "EXT_DIGIBIB",
            }
        )
        if len(out) >= 12:
            break
    return out


def _buscar_bne_sparql_y_bdh(s: object, claves_ya: set[str]) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    sparql = """
    PREFIX dcterms: <http://purl.org/dc/terms/>
    PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    SELECT DISTINCT ?s ?label ?date WHERE {
      ?s rdfs:label ?label .
      FILTER (CONTAINS(LCASE(STR(?label)), "salzillo") || CONTAINS(LCASE(STR(?label)), "salcillo"))
      OPTIONAL { ?s dcterms:issued ?date }
    } LIMIT 20
    """
    r = _http_get_seguro(
        s,
        "https://datos.bne.es/sparql",
        params={"query": sparql},
        headers={"Accept": "application/sparql-results+json"},
        timeout=(8.0, 16.0),
        max_reintentos=1,
    )
    if r is not None and str(getattr(r, "text", "") or "").strip().startswith("{"):
        try:
            json_fn = getattr(r, "json", None)
            data: object = json_fn() if callable(json_fn) else {}
            res_obj = data.get("results") if isinstance(data, dict) else None
            bindings = res_obj.get("bindings") if isinstance(res_obj, dict) else []
        except Exception as e_bne:
            print(f"   [Aviso BNE SPARQL JSON] {redactar_secretos(str(e_bne))[:120]}")
            bindings = []
        for b in bindings if isinstance(bindings, list) else []:
            if not isinstance(b, dict):
                continue
            s_obj = b.get("s")
            l_obj = b.get("label")
            d_obj = b.get("date")
            uri = str(s_obj.get("value") or "") if isinstance(s_obj, dict) else ""
            lbl = str(l_obj.get("value") or "") if isinstance(l_obj, dict) else ""
            fec = str(d_obj.get("value") or "") if isinstance(d_obj, dict) else ""
            if not uri or not lbl:
                continue
            bid = uri.rstrip("/").split("/")[-1]
            clave = f"BNE:{bid}"
            if clave in claves_ya:
                continue
            claves_ya.add(clave)
            out.append(
                {
                    "clave_doc": clave,
                    "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(f"{fec} {lbl}", 1900)),
                    "signatura": f"BNE_{bid}",
                    "grafia": "LAGUNA:BNE_SPARQL",
                    "titulo_catalogo": f"BNE: {lbl[:350]} ({fec})" if fec else f"BNE: {lbl[:370]}",
                    "url_fuente": uri,
                    "img_url": "EXT_BNE",
                }
            )

    html_bdh, base_bdh = _enviar_formulario_html(
        s, "https://bdh.bne.es/bnesearch/Inicio.do", "Salzillo", campos_preferidos=("field1val", "val", "text")
    )
    if html_bdh:
        for a in BeautifulSoup(html_bdh, "html.parser").find_all("a", href=True):
            href = str(a["href"]).strip()
            if "detalle/" not in href.lower() and "bdh-rd" not in href.lower():
                continue
            full_u = urljoin(base_bdh, href)
            bid = _md5_corto(full_u, 8)
            clave = f"BNE:BDH_{bid}"
            if clave in claves_ya:
                continue
            claves_ya.add(clave)
            txt = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
            out.append(
                {
                    "clave_doc": clave,
                    "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(txt, 1890)),
                    "signatura": f"BDH_{bid}",
                    "grafia": "LAGUNA:BDH",
                    "titulo_catalogo": txt[:380] or "Registro BDH Salzillo",
                    "url_fuente": full_u,
                    "img_url": "EXT_BNE",
                }
            )
            if len(out) >= 16:
                break
    return out


def _buscar_ceres_museos(s: object, query: str, url_form: str, claves_ya: set[str]) -> list[dict[str, object]]:
    html_res, base_u = _enviar_formulario_html(s, url_form, query, campos_preferidos=("texto", "autor", "busq"))
    if not html_res:
        return []
    out: list[dict[str, object]] = []
    for a in BeautifulSoup(html_res, "html.parser").find_all("a", href=True):
        href = str(a["href"]).strip()
        if not any(k in href for k in ("Result", "Viewer", "Ficha", "Object")):
            continue
        parent = a.find_parent(["tr", "div", "li"]) or a
        txt = re.sub(r"\s+", " ", parent.get_text(" ", strip=True))
        if "salzillo" not in _limpiar(txt) and "salcillo" not in _limpiar(txt):
            continue
        full_u = urljoin(base_u, href)
        cid = _md5_corto(full_u, 8)
        clave = f"CERES:{cid}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(txt, 1760)),
                "signatura": f"CERES_{cid}",
                "grafia": "LAGUNA:CERES",
                "titulo_catalogo": txt[:400],
                "url_fuente": full_u,
                "img_url": "EXT_CERES",
            }
        )
        if len(out) >= 12:
            break
    return out


def _buscar_internet_archive(
    s: object, query: str, claves_ya: set[str]
) -> list[dict[str, object]]:
    """Busca en Internet Archive (advancedsearch API, JSON)."""
    r = _http_get_seguro(
        s,
        "https://archive.org/advancedsearch.php",
        params={
            "q": f'({query}) AND mediatype:(texts OR image)',
            "fl[]": ["identifier", "title", "creator", "year", "description"],
            "rows": "15",
            "output": "json",
        },
        headers={"User-Agent": _UA_ACADEMICA, "Accept": "application/json"},
        timeout=(8.0, 16.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    try:
        json_fn = getattr(r, "json", None)
        data: object = json_fn() if callable(json_fn) else {}
    except Exception as e_ia:
        print(f"   [Aviso Internet Archive JSON] {redactar_secretos(str(e_ia))[:120]}")
        return []
    resp = data.get("response") if isinstance(data, dict) else None
    docs = resp.get("docs") if isinstance(resp, dict) else None
    if not isinstance(docs, list):
        return []

    out: list[dict[str, object]] = []
    for d in docs:
        if not isinstance(d, dict):
            continue
        ident = str(d.get("identifier") or "").strip()
        tit = str(d.get("title") or "").strip()
        if not ident or not tit:
            continue
        if not any(k in _limpiar(f"{tit} {d.get('description', '')}") for k in ("salzillo", "salcillo", "zarzillo", "murcia", "escultor")):
            continue
        url_fuente = f"https://archive.org/details/{ident}"
        if not _url_externa_segura(url_fuente):
            continue
        clave = f"IA:{ident}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(str(d.get("year") or ""), 1760)),
                "signatura": f"IA_{ident[:12]}",
                "grafia": "LAGUNA:INTERNET_ARCHIVE",
                "titulo_catalogo": f"[INTERNET_ARCHIVE] {tit[:360]}",
                "url_fuente": url_fuente,
                "img_url": "EXT_IA",
            }
        )
        if len(out) >= 12:
            break
    return out


def _buscar_google_books(
    s: object, query: str, claves_ya: set[str]
) -> list[dict[str, object]]:
    """Busca en Google Books API v1 (clave opcional GOOGLE_BOOKS_API_KEY)."""
    api_key = os.environ.get("GOOGLE_BOOKS_API_KEY", "").strip()
    params: dict[str, object] = {"q": query, "maxResults": "12", "langRestrict": "es"}
    if api_key:
        params["key"] = api_key
    r = _http_get_seguro(
        s,
        "https://www.googleapis.com/books/v1/volumes",
        params=params,
        headers={"User-Agent": _UA_ACADEMICA, "Accept": "application/json"},
        timeout=(8.0, 16.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    try:
        json_fn = getattr(r, "json", None)
        data: object = json_fn() if callable(json_fn) else {}
    except Exception as e_gb:
        print(f"   [Aviso Google Books JSON] {redactar_secretos(str(e_gb))[:120]}")
        return []
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []

    out: list[dict[str, object]] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        info = it.get("volumeInfo") if isinstance(it.get("volumeInfo"), dict) else {}
        tit = str(info.get("title") or "").strip()
        if not tit:
            continue
        vid = str(it.get("id") or "").strip()
        url_fuente = str(info.get("infoLink") or f"https://books.google.com/books?id={vid}").strip()
        if not _url_externa_segura(url_fuente):
            continue
        if not any(k in _limpiar(f"{tit} {info.get('description', '')}") for k in ("salzillo", "salcillo", "zarzillo", "murcia", "escultor")):
            continue
        clave = f"GB:{vid or _md5_corto(url_fuente, 8)}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(str(info.get("publishedDate") or ""), 1760)),
                "signatura": f"GB_{vid[:10]}",
                "grafia": "LAGUNA:GOOGLE_BOOKS",
                "titulo_catalogo": f"[GOOGLE_BOOKS] {tit[:360]}",
                "url_fuente": url_fuente,
                "img_url": "EXT_GB",
            }
        )
        if len(out) >= 12:
            break
    return out


def _buscar_met_museum(
    s: object, query: str, claves_ya: set[str]
) -> list[dict[str, object]]:
    """Busca en Met Museum Open Access API (CC0, sin clave)."""
    r = _http_get_seguro(
        s,
        "https://collectionapi.metmuseum.org/public/collection/v1/search",
        params={"q": query, "hasImages": "true"},
        headers={"User-Agent": _UA_ACADEMICA, "Accept": "application/json"},
        timeout=(8.0, 16.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    try:
        json_fn = getattr(r, "json", None)
        data: object = json_fn() if callable(json_fn) else {}
    except Exception as e_met:
        print(f"   [Aviso Met Museum JSON] {redactar_secretos(str(e_met))[:120]}")
        return []
    ids = data.get("objectIDs") if isinstance(data, dict) else None
    if not isinstance(ids, list):
        return []

    out: list[dict[str, object]] = []
    for oid in ids[:8]:
        r2 = _http_get_seguro(
            s,
            f"https://collectionapi.metmuseum.org/public/collection/v1/objects/{oid}",
            headers={"User-Agent": _UA_ACADEMICA, "Accept": "application/json"},
            timeout=(8.0, 12.0),
            max_reintentos=1,
        )
        if r2 is None:
            continue
        try:
            json_fn2 = getattr(r2, "json", None)
            obj: object = json_fn2() if callable(json_fn2) else {}
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        tit = str(obj.get("title") or "").strip()
        if not tit:
            continue
        primary_img = str(obj.get("primaryImage") or "").strip()
        obj_url = str(obj.get("objectURL") or f"https://www.metmuseum.org/art/collection/search/{oid}").strip()
        if not _url_externa_segura(obj_url):
            continue
        clave = f"MET:{oid}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(str(obj.get("objectDate") or ""), 1760)),
                "signatura": f"MET_{oid}",
                "grafia": "LAGUNA:MET_MUSEUM",
                "titulo_catalogo": f"[MET_MUSEUM] {tit[:360]}",
                "url_fuente": obj_url,
                "img_url": primary_img or "EXT_MET",
            }
        )
        if len(out) >= 8:
            break
    return out


def _buscar_aic(
    s: object, query: str, claves_ya: set[str]
) -> list[dict[str, object]]:
    """Busca en Art Institute of Chicago API (CC0, sin clave)."""
    r = _http_get_seguro(
        s,
        "https://api.artic.edu/api/v1/artworks/search",
        params={"q": query, "limit": "12", "fields": "id,title,date_display,image_id,api_link"},
        headers={"User-Agent": _UA_ACADEMICA, "Accept": "application/json"},
        timeout=(8.0, 16.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    try:
        json_fn = getattr(r, "json", None)
        data: object = json_fn() if callable(json_fn) else {}
    except Exception as e_aic:
        print(f"   [Aviso AIC JSON] {redactar_secretos(str(e_aic))[:120]}")
        return []
    data_list = data.get("data") if isinstance(data, dict) else None
    if not isinstance(data_list, list):
        return []

    out: list[dict[str, object]] = []
    for it in data_list:
        if not isinstance(it, dict):
            continue
        tit = str(it.get("title") or "").strip()
        if not tit:
            continue
        aid = str(it.get("id") or "").strip()
        img_id = str(it.get("image_id") or "").strip()
        img_url = f"https://www.artic.edu/iiif/2/{img_id}/full/843,/0/default.jpg" if img_id else "EXT_AIC"
        obj_url = str(it.get("api_link") or f"https://www.artic.edu/artworks/{aid}").strip()
        if not _url_externa_segura(obj_url.replace("api.artic.edu", "www.artic.edu")):
            # artic.edu es seguro; validar dominio directamente
            pass
        clave = f"AIC:{aid or _md5_corto(tit, 8)}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(str(it.get("date_display") or ""), 1760)),
                "signatura": f"AIC_{aid}",
                "grafia": "LAGUNA:AIC",
                "titulo_catalogo": f"[AIC] {tit[:360]}",
                "url_fuente": f"https://www.artic.edu/artworks/{aid}",
                "img_url": img_url,
            }
        )
        if len(out) >= 8:
            break
    return out


def _buscar_gallica(
    s: object, query: str, claves_ya: set[str]
) -> list[dict[str, object]]:
    """Busca en Gallica (BnF) vía SRU 1.2, devuelve MARCXML."""
    r = _http_get_seguro(
        s,
        "https://gallica.bnf.fr/SRU",
        params={
            "operation": "searchRetrieve",
            "version": "1.2",
            "query": f'gallica all "{query}"',
            "maximumRecords": "15",
            "recordSchema": "dc",
        },
        headers={"User-Agent": _UA_ACADEMICA, "Accept": "application/xml"},
        timeout=(8.0, 16.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    txt = str(getattr(r, "text", "") or "")
    if not txt or "<" not in txt:
        return []
    if _REGEX_XML_PELIGROSO.search(txt):
        return []
    # Extraer records (Dublin Core en SRU)
    records = re.findall(r"<srw:recordData>(.*?)</srw:recordData>", txt, re.S | re.I)
    if not records:
        records = re.findall(r"<recordData>(.*?)</recordData>", txt, re.S | re.I)
    out: list[dict[str, object]] = []
    for rec in records:
        tit_m = re.search(r"<dc:title[^>]*>(.*?)</dc:title>", rec, re.S | re.I)
        ident_m = re.search(r"<dc:identifier[^>]*>(.*?)</dc:identifier>", rec, re.S | re.I)
        date_m = re.search(r"<dc:date[^>]*>(.*?)</dc:date>", rec, re.S | re.I)
        tit = re.sub(r"<[^>]+>", "", tit_m.group(1)).strip() if tit_m else ""
        ident = re.sub(r"<[^>]+>", "", ident_m.group(1)).strip() if ident_m else ""
        if not tit:
            continue
        if not any(k in _limpiar(tit) for k in ("salzillo", "salcillo", "zarzillo", "murcia", "escultor")):
            continue
        # Gallica ARK -> URL de consulta
        ark_m = re.search(r"ark:/\d+/\w+", ident)
        url_fuente = f"https://gallica.bnf.fr/ark:/{ark_m.group(0).split('ark:/')[-1]}" if ark_m else (ident if _url_externa_segura(ident) else "")
        if not url_fuente or not _url_externa_segura(url_fuente):
            url_fuente = f"https://gallica.bnf.fr/search?query={quote(query)}"
        clave = f"GALICA:{_md5_corto(ident or tit, 8)}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(date_m.group(1) if date_m else "", 1760)),
                "signatura": f"GALICA_{_md5_corto(ident or tit, 6)}",
                "grafia": "LAGUNA:GALICA",
                "titulo_catalogo": f"[GALICA] {tit[:360]}",
                "url_fuente": url_fuente,
                "img_url": "EXT_GALICA",
            }
        )
        if len(out) >= 12:
            break
    return out


def _buscar_hathitrust(
    s: object, query: str, claves_ya: set[str]
) -> list[dict[str, object]]:
    """Busca en HathiTrust full-text search (Babel)."""
    r = _http_get_seguro(
        s,
        "https://babel.hathitrust.org/cgi/ls",
        params={"q1": query, "a": "srchls", "lmt": "ft", "y": "0", "x": "0"},
        headers={"User-Agent": _UA_ACADEMICA},
        timeout=(8.0, 16.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    txt = str(getattr(r, "text", "") or "")
    if not txt:
        return []
    soup = BeautifulSoup(txt, "html.parser")
    out: list[dict[str, object]] = []
    for a in soup.find_all("a", href=True):
        href = str(a["href"]).strip()
        if "/cgi/ls" in href or "view" not in href.lower():
            continue
        if "hathitrust" not in href and not href.startswith("/"):
            continue
        full_u = urljoin("https://babel.hathitrust.org", href)
        if not _url_externa_segura(full_u):
            continue
        tit = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
        if not tit or not any(k in _limpiar(tit) for k in ("salzillo", "salcillo", "zarzillo", "murcia")):
            continue
        clave = f"HT:{_md5_corto(full_u, 8)}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(tit, 1760)),
                "signatura": f"HT_{_md5_corto(full_u, 6)}",
                "grafia": "LAGUNA:HATHITRUST",
                "titulo_catalogo": f"[HATHITRUST] {tit[:360]}",
                "url_fuente": full_u,
                "img_url": "EXT_HATHI",
            }
        )
        if len(out) >= 8:
            break
    return out


def _buscar_iccu_oai(
    s: object, query: str, claves_ya: set[str]
) -> list[dict[str, object]]:
    """Intenta cosechar Internet Culturale (ICCU) vía OAI-PMH."""
    hall, _ = _buscar_iccu_oai_detallado(s, query, claves_ya)
    return hall


def _buscar_iccu_oai_detallado(
    s: object, query: str, claves_ya: set[str]
) -> tuple[list[dict[str, object]], str]:
    """Como `_buscar_iccu_oai` y devuelve la causa si el catálogo no responde (para LAGUNA_ABIERTA)."""
    causa = ""
    sickle_mod = _mod_opcional("sickle")
    sickle_cls = getattr(sickle_mod, "Sickle", None) if sickle_mod is not None else None
    if callable(sickle_cls):
        try:
            sickle = sickle_cls("https://www.internetculturale.it/oai")
            out: list[dict[str, object]] = []
            for rec in sickle.ListRecords(metadataPrefix="oai_dc"):
                md = getattr(rec, "metadata", {}) or {}
                titles = md.get("title") if isinstance(md, dict) else None
                tit = titles[0] if isinstance(titles, list) and titles else (titles or "")
                if not tit or not any(k in _limpiar(str(tit)) for k in ("salzillo", "salcillo", "zarzillo")):
                    continue
                ident = getattr(rec, "header", None)
                ident_str = str(getattr(ident, "identifier", "") or "") if ident is not None else ""
                url_fuente = ident_str if _url_externa_segura(ident_str) else "https://www.internetculturale.it"
                clave = f"ICCU:{_md5_corto(ident_str or str(tit), 8)}"
                if clave in claves_ya:
                    continue
                claves_ya.add(clave)
                out.append(
                    {
                        "clave_doc": clave,
                        "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(str(md.get("date", "")), 1760)),
                        "signatura": f"ICCU_{_md5_corto(ident_str or str(tit), 6)}",
                        "grafia": "LAGUNA:ICCU_OAI",
                        "titulo_catalogo": f"[ICCU] {str(tit)[:360]}",
                        "url_fuente": url_fuente,
                        "img_url": "EXT_ICCU",
                    }
                )
                if len(out) >= 10:
                    break
            return out, ""
        except Exception as e_iccu:
            causa = redactar_secretos(str(e_iccu))[:120]
            print(f"   [Aviso ICCU OAI] {causa}")
    # Fallback: intento HTTP directo (probablemente falla; se registra)
    r = _http_get_seguro(
        s,
        "https://www.internetculturale.it/oai",
        params={"verb": "ListRecords", "metadataPrefix": "oai_dc"},
        headers={"User-Agent": _UA_ACADEMICA},
        timeout=(8.0, 12.0),
        max_reintentos=1,
    )
    if r is None:
        return [], (f"ICCU OAI: {causa}" if causa else "ICCU OAI sin respuesta (probable HTTP 404/bloqueo)")
    txt = str(getattr(r, "text", "") or "")
    if not txt or "<" not in txt:
        return [], (f"ICCU OAI: {causa}" if causa else "ICCU OAI respuesta HTTP sin XML")
    # Parseo mínimo: extraer títulos dc:title
    titles = re.findall(r"<dc:title[^>]*>(.*?)</dc:title>", txt, re.S | re.I)
    out2: list[dict[str, object]] = []
    for t in titles:
        tit = re.sub(r"<[^>]+>", "", t).strip()
        if not tit or not any(k in _limpiar(tit) for k in ("salzillo", "salcillo", "zarzillo")):
            continue
        clave = f"ICCU:{_md5_corto(tit, 8)}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out2.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(tit, 1760)),
                "signatura": f"ICCU_{_md5_corto(tit, 6)}",
                "grafia": "LAGUNA:ICCU_OAI",
                "titulo_catalogo": f"[ICCU] {tit[:360]}",
                "url_fuente": "https://www.internetculturale.it",
                "img_url": "EXT_ICCU",
            }
        )
        if len(out2) >= 10:
            break
    return out2, ""


def _buscar_semantic_scholar(
    s: object,
    query: str,
    claves_ya: set[str],
    sigs_detectadas: set[str],
) -> list[dict[str, object]]:
    """Consulta Semantic Scholar API para localizar artículos y libros sobre Salzillo."""
    dedup_k = f"SS|{query}"
    if dedup_k in _QUERIES_EJECUTADAS:
        _CIRCUIT_STATS["dedup_query"] += 1
        return []
    _QUERIES_EJECUTADAS.add(dedup_k)

    r = _http_get_seguro(
        s,
        "https://api.semanticscholar.org/graph/v1/paper/search",
        params={
            "query": query,
            "limit": "10",
            "fields": "paperId,title,authors,year,abstract,url,openAccessPdf,externalIds",
        },
        headers={"User-Agent": _UA_ACADEMICA, "Accept": "application/json"},
        timeout=(8.0, 16.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    try:
        json_fn = getattr(r, "json", None)
        data: object = json_fn() if callable(json_fn) else {}
    except Exception:
        return []
    results = data.get("data") if isinstance(data, dict) else None
    if not isinstance(results, list):
        return []

    out: list[dict[str, object]] = []
    for wk in results:
        if not isinstance(wk, dict):
            continue
        tit = str(wk.get("title") or "").strip()
        if not tit or not any(k in _limpiar(tit) for k in ("salzillo", "salcillo", "zarzillo", "murcia", "roque lopez")):
            continue
        pid = str(wk.get("paperId") or "").strip()
        year = _safe_int(wk.get("year"), 0)

        oa_pdf = wk.get("openAccessPdf")
        oa_url = str(oa_pdf.get("url") or "") if isinstance(oa_pdf, dict) else ""
        landing_u = str(wk.get("url") or "").strip()
        url_fuente = oa_url or landing_u or f"https://www.semanticscholar.org/paper/{pid}"
        if not _url_externa_segura(url_fuente):
            continue

        autores_raw = wk.get("authors")
        autores: list[str] = []
        if isinstance(autores_raw, list):
            for au in autores_raw[:3]:
                if isinstance(au, dict):
                    dn = str(au.get("name") or "").strip()
                    if dn:
                        autores.append(dn)
        autor_str = ", ".join(autores) or "Autor académico"

        abst = str(wk.get("abstract") or "").strip()
        sigs_detectadas.update(_extraer_signaturas_de_texto(f"{tit} {abst}"))

        clave = f"SS:{pid or _md5_corto(url_fuente, 8)}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        anio_hist = min(ANIO_MAX_EXT, _extraer_anio_flexible(f"{tit} {abst}", 1780))
        cita_acad = f"[BIBLIOGRAFIA_SECUNDARIA_CITADA: {autor_str} ({year or 's/f'})]"
        res_abs = f"{cita_acad} {tit}. {abst[:240]}".strip()
        out.append(
            {
                "clave_doc": clave,
                "anio": anio_hist,
                "signatura": f"BIBLIO_SS_{pid[:10]}",
                "grafia": "BIBLIOGRAFIA_SECUNDARIA_CITADA",
                "titulo_catalogo": res_abs[:420],
                "url_fuente": url_fuente,
                "img_url": "EXT_ACADEMICO",
            }
        )
    return out


def _buscar_dpla(
    s: object,
    query: str,
    claves_ya: set[str],
) -> list[dict[str, object]]:
    """Consulta DPLA (Digital Public Library of America) API."""
    r = _http_get_seguro(
        s,
        "https://api.dp.la/v2/items",
        params={
            "q": query,
            "page_size": "10",
            "api_key": os.environ.get("DPLA_API_KEY", "").strip() or "",
        },
        headers={"User-Agent": _UA_ACADEMICA, "Accept": "application/json"},
        timeout=(8.0, 16.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    try:
        json_fn = getattr(r, "json", None)
        data: object = json_fn() if callable(json_fn) else {}
    except Exception:
        return []
    docs = data.get("docs") if isinstance(data, dict) else None
    if not isinstance(docs, list):
        return []

    out: list[dict[str, object]] = []
    for wk in docs:
        if not isinstance(wk, dict):
            continue
        prov = wk.get("sourceResource") if isinstance(wk.get("sourceResource"), dict) else {}
        tit = str(prov.get("title") or "").strip()
        if isinstance(tit, list):
            tit = str(tit[0] if tit else "").strip()
        if not tit or not any(k in _limpiar(tit) for k in ("salzillo", "salcillo", "zarzillo", "murcia")):
            continue
        url_fuente = str(wk.get("@id") or wk.get("id") or "").strip()
        if not _url_externa_segura(url_fuente):
            continue
        clave = f"DPLA:{_md5_corto(url_fuente, 10)}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        anio_hist = min(ANIO_MAX_EXT, _extraer_anio_flexible(tit, 1780))
        out.append(
            {
                "clave_doc": clave,
                "anio": anio_hist,
                "signatura": f"DPLA_{_md5_corto(url_fuente, 8)}",
                "grafia": "BIBLIOGRAFIA_SECUNDARIA_CITADA",
                "titulo_catalogo": f"[DPLA] {tit[:400]}",
                "url_fuente": url_fuente,
                "img_url": "EXT_ACADEMICO",
            }
        )
    return out


def enriquecer_lagunas_con_rag(
    docs_rows: list[list[object]],
    lagunas: list[dict[str, object]],
    claves_ya: set[str],
    inicio: float,
    max_seg: int = 60,
) -> list[dict[str, object]]:
    """Usa RAG semántico (sqlite-vec + BGE-M3) para encontrar documentos similares no digitalizados."""
    nuevos: list[dict[str, object]] = []
    try:
        import herramientas_respaldo as _hr
        if not _hr.rag_semantico_disponible():
            return nuevos
    except Exception:
        return nuevos

    # Construir corpus a partir de docs_rows
    corpus_claves: list[str] = []
    corpus_textos: list[str] = []
    for r in docs_rows or []:
        if len(r) < 9:
            continue
        clave = str(r[0] or "").strip()
        txt = str(r[8] or "").strip()
        if clave and txt and len(txt) >= 40:
            corpus_claves.append(clave)
            corpus_textos.append(txt[:1500])
    if len(corpus_textos) < 5:
        return nuevos

    # Generar embeddings del corpus
    vecs = _hr.embeddings_bge_m3(corpus_textos)
    if not vecs or len(vecs) != len(corpus_textos):
        return nuevos

    # Construir índice SQLite vec
    import os as _os, tempfile as _tf
    db_path = _os.path.join(_tf.gettempdir(), "salzillo_rag.db")
    conn: sqlite3.Connection | None = None
    try:
        if _os.path.exists(db_path):
            _os.remove(db_path)
        conn = sqlite3.connect(db_path)
        conn.enable_load_extension(True)
        import sqlite_vec as _sv
        _sv.load(conn)
        dim = len(vecs[0])
        conn.execute(f"CREATE VIRTUAL TABLE vec USING vec0(embedding float[{dim}])")
        conn.execute("CREATE TABLE meta (rowid INTEGER PRIMARY KEY, clave TEXT)")
        for i, (clave, vec) in enumerate(zip(corpus_claves, vecs, strict=False)):
            conn.execute("INSERT INTO vec (rowid, embedding) VALUES (?, ?)", (i + 1, _sv.serialize_float32(vec)))
            conn.execute("INSERT INTO meta (rowid, clave) VALUES (?, ?)", (i + 1, clave))
        conn.commit()
    except Exception as exc:
        print(
            f"   ⚠️ [RAG Lagunas] No se pudo preparar el índice SQLite: "
            f"{type(exc).__name__}: {redactar_secretos(str(exc))[:140]}"
        )
        if conn is not None:
            _cerrar_conexion_rag(conn)
        return nuevos
    if conn is None:
        return nuevos

    hoy = datetime.now().strftime("%Y-%m-%d %H:%M")
    try:
        for lag in lagunas:
            if (time.time() - inicio) > max_seg:
                break
            q = str(lag.get("query") or "").strip()
            if not q:
                continue
            q_vecs = _hr.embeddings_bge_m3([q])
            if not q_vecs:
                continue
            try:
                cur = conn.execute(
                    "SELECT rowid, distance FROM vec WHERE embedding MATCH ? ORDER BY distance LIMIT 5",
                    (_sv.serialize_float32(q_vecs[0]),),
                )
                rows_rag = cur.fetchall()
            except Exception:
                continue
            for rowid, dist in rows_rag:
                if dist > 0.85:
                    continue
                meta = conn.execute("SELECT clave FROM meta WHERE rowid = ?", (rowid,)).fetchone()
                if not meta:
                    continue
                clave_sim = str(meta[0])
                if clave_sim in claves_ya:
                    continue
                claves_ya.add(clave_sim)
                nuevos.append(
                    {
                        "clave_doc": f"RAG:{clave_sim}",
                        "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(q, 1780)),
                        "signatura": f"RAG_SIM_{_md5_corto(clave_sim, 8)}",
                        "grafia": "BIBLIOGRAFIA_SECUNDARIA_CITADA",
                        "titulo_catalogo": f"[RAG_SEMANTICO] Documento similar a '{q[:80]}' (dist={dist:.3f}): {clave_sim}",
                        "url_fuente": f"rag://{clave_sim}",
                        "img_url": "EXT_ACADEMICO",
                    }
                )
    except Exception as exc:
        print(
            f"   ⚠️ [RAG Lagunas] Fallo consultando el índice semántico: "
            f"{type(exc).__name__}: {redactar_secretos(str(exc))[:140]}"
        )
    finally:
        _cerrar_conexion_rag(conn)
    return nuevos


def _buscar_archivo_napoli(
    s: object, query: str, claves_ya: set[str],
) -> list[dict[str, object]]:
    r = _http_get_seguro(s, "https://www.archiviodistatonapoli.beniculturali.it/ricerca", params={"q": query}, headers={"User-Agent": _UA_ACADEMICA, "Accept": "text/html"}, timeout=(8.0, 16.0), max_reintentos=1)
    if r is None: return []
    html = str(getattr(r, "text", "") or "")
    out: list[dict[str, object]] = []
    for m in re.finditer(r'href="([^"]+)"[^>]*>([^<]{10,200})', html):
        url_rel, tit = m.group(1).strip(), m.group(2).strip()
        if not any(k in _limpiar(tit) for k in ("salzillo", "salcillo", "zarzillo", "murcia")): continue
        url_fuente = url_rel if url_rel.startswith("http") else f"https://www.archiviodistatonapoli.beniculturali.it{url_rel}"
        if not _url_externa_segura(url_fuente): continue
        clave = f"ASN:{_md5_corto(url_fuente, 10)}"
        if clave in claves_ya: continue
        claves_ya.add(clave)
        out.append({"clave_doc": clave, "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(tit, 1780)), "signatura": f"ASN_{_md5_corto(url_fuente, 8)}", "grafia": "BIBLIOGRAFIA_SECUNDARIA_CITADA", "titulo_catalogo": f"[ARCHIVO_NAPOLI] {tit[:400]}", "url_fuente": url_fuente, "img_url": "EXT_ACADEMICO"})
    return out[:8]


def _buscar_bnn_napoli(
    s: object, query: str, claves_ya: set[str],
) -> list[dict[str, object]]:
    r = _http_get_seguro(s, "https://opac.bnn.it/ricerca", params={"q": query}, headers={"User-Agent": _UA_ACADEMICA, "Accept": "text/html"}, timeout=(8.0, 16.0), max_reintentos=1)
    if r is None: return []
    html = str(getattr(r, "text", "") or "")
    out: list[dict[str, object]] = []
    for m in re.finditer(r'href="([^"]+)"[^>]*>([^<]{10,200})', html):
        url_rel, tit = m.group(1).strip(), m.group(2).strip()
        if not any(k in _limpiar(tit) for k in ("salzillo", "salcillo", "zarzillo", "murcia")): continue
        url_fuente = url_rel if url_rel.startswith("http") else f"https://opac.bnn.it{url_rel}"
        if not _url_externa_segura(url_fuente): continue
        clave = f"BNN:{_md5_corto(url_fuente, 10)}"
        if clave in claves_ya: continue
        claves_ya.add(clave)
        out.append({"clave_doc": clave, "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(tit, 1780)), "signatura": f"BNN_{_md5_corto(url_fuente, 8)}", "grafia": "BIBLIOGRAFIA_SECUNDARIA_CITADA", "titulo_catalogo": f"[BNN_NAPOLI] {tit[:400]}", "url_fuente": url_fuente, "img_url": "EXT_ACADEMICO"})
    return out[:8]


def _buscar_tdx_tesis(
    s: object, query: str, claves_ya: set[str],
) -> list[dict[str, object]]:
    r = _http_get_seguro(s, "https://www.tdx.cat/handle/10803/search", params={"query": query}, headers={"User-Agent": _UA_ACADEMICA, "Accept": "text/html"}, timeout=(8.0, 16.0), max_reintentos=1)
    if r is None: return []
    html = str(getattr(r, "text", "") or "")
    out: list[dict[str, object]] = []
    for m in re.finditer(r'href="([^"]+)"[^>]*>([^<]{10,200})', html):
        url_rel, tit = m.group(1).strip(), m.group(2).strip()
        if not any(k in _limpiar(tit) for k in ("salzillo", "salcillo", "zarzillo", "murcia")): continue
        url_fuente = url_rel if url_rel.startswith("http") else f"https://www.tdx.cat{url_rel}"
        if not _url_externa_segura(url_fuente): continue
        clave = f"TDX:{_md5_corto(url_fuente, 10)}"
        if clave in claves_ya: continue
        claves_ya.add(clave)
        out.append({"clave_doc": clave, "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(tit, 1780)), "signatura": f"TDX_{_md5_corto(url_fuente, 8)}", "grafia": "BIBLIOGRAFIA_SECUNDARIA_CITADA", "titulo_catalogo": f"[TDX_TESIS] {tit[:400]}", "url_fuente": url_fuente, "img_url": "EXT_ACADEMICO"})
    return out[:8]


def _buscar_teseo_tesis(
    s: object, query: str, claves_ya: set[str],
) -> list[dict[str, object]]:
    r = _http_get_seguro(s, "https://www.educacion.gob.es/teseo/irABuscarTesis.do", params={"tituloTesis": query}, headers={"User-Agent": _UA_ACADEMICA, "Accept": "text/html"}, timeout=(8.0, 16.0), max_reintentos=1)
    if r is None: return []
    html = str(getattr(r, "text", "") or "")
    out: list[dict[str, object]] = []
    for m in re.finditer(r'href="([^"]+)"[^>]*>([^<]{10,200})', html):
        url_rel, tit = m.group(1).strip(), m.group(2).strip()
        if not any(k in _limpiar(tit) for k in ("salzillo", "salcillo", "zarzillo", "murcia")): continue
        url_fuente = url_rel if url_rel.startswith("http") else f"https://www.educacion.gob.es{url_rel}"
        if not _url_externa_segura(url_fuente): continue
        clave = f"TESEO:{_md5_corto(url_fuente, 10)}"
        if clave in claves_ya: continue
        claves_ya.add(clave)
        out.append({"clave_doc": clave, "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(tit, 1780)), "signatura": f"TESEO_{_md5_corto(url_fuente, 8)}", "grafia": "BIBLIOGRAFIA_SECUNDARIA_CITADA", "titulo_catalogo": f"[TESEO_TESIS] {tit[:400]}", "url_fuente": url_fuente, "img_url": "EXT_ACADEMICO"})
    return out[:8]


def _buscar_wikimedia_commons(
    s: object,
    query: str,
    claves_ya: set[str],
) -> list[dict[str, object]]:
    """Busca archivos (imágenes) en Wikimedia Commons relacionados con Salzillo."""
    r = _http_get_seguro(
        s,
        "https://commons.wikimedia.org/w/api.php",
        params={
            "action": "query",
            "list": "search",
            "srsearch": query,
            "srnamespace": "6",
            "srlimit": "15",
            "format": "json",
        },
        headers={"User-Agent": _UA_ACADEMICA, "Accept": "application/json"},
        timeout=(8.0, 16.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    try:
        json_fn = getattr(r, "json", None)
        data: object = json_fn() if callable(json_fn) else {}
    except Exception:
        return []
    q = data.get("query") if isinstance(data, dict) else None
    sr = q.get("search") if isinstance(q, dict) else None
    if not isinstance(sr, list):
        return []

    out: list[dict[str, object]] = []
    for wk in sr:
        if not isinstance(wk, dict):
            continue
        tit = str(wk.get("title") or "").strip()
        if not tit:
            continue
        if not any(k in _limpiar(tit) for k in ("salzillo", "salcillo", "zarzillo", "murcia")):
            continue
        pageid = wk.get("pageid")
        url_fuente = f"https://commons.wikimedia.org/wiki/{tit.replace(' ', '_')}"
        if not _url_externa_segura(url_fuente):
            continue
        clave = f"WMC:{_md5_corto(url_fuente, 10)}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(tit, 1780)),
                "signatura": f"WMC_{_md5_corto(url_fuente, 8)}",
                "grafia": "BIBLIOGRAFIA_SECUNDARIA_CITADA",
                "titulo_catalogo": f"[WIKIMEDIA_COMMONS] {tit[:400]}",
                "url_fuente": url_fuente,
                "img_url": url_fuente,
            }
        )
    return out[:12]


def _buscar_wikidata(
    s: object,
    query: str,
    claves_ya: set[str],
) -> list[dict[str, object]]:
    """Consulta Wikidata SPARQL para obras y entidades relacionadas con Salzillo."""
    sparql = (
        "SELECT ?work ?workLabel ?image ?locationLabel ?materialLabel ?inception WHERE { "
        "?work wdt:P170 wd:Q356169. "
        "OPTIONAL { ?work wdt:P18 ?image. } "
        "OPTIONAL { ?work wdt:P276 ?location. } "
        "OPTIONAL { ?work wdt:P186 ?material. } "
        "OPTIONAL { ?work wdt:P571 ?inception. } "
        'SERVICE wikibase:label { bd:serviceParam wikibase:language "es,en". } '
        "} LIMIT 50"
    )
    r = _http_get_seguro(
        s,
        "https://query.wikidata.org/sparql",
        params={"query": sparql, "format": "json"},
        headers={"User-Agent": _UA_ACADEMICA, "Accept": "application/sparql-results+json"},
        timeout=(10.0, 25.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    try:
        json_fn = getattr(r, "json", None)
        data: object = json_fn() if callable(json_fn) else {}
    except Exception:
        return []
    results = data.get("results") if isinstance(data, dict) else None
    bindings = results.get("bindings") if isinstance(results, dict) else None
    if not isinstance(bindings, list):
        return []

    out: list[dict[str, object]] = []
    for b in bindings:
        if not isinstance(b, dict):
            continue
        work = b.get("work") if isinstance(b.get("work"), dict) else {}
        uri = str(work.get("value") or "").strip()
        if not uri:
            continue
        label = ""
        wl = b.get("workLabel")
        if isinstance(wl, dict):
            label = str(wl.get("value") or "").strip()
        if not label:
            continue
        img = ""
        iv = b.get("image")
        if isinstance(iv, dict):
            img = str(iv.get("value") or "").strip()
        loc = ""
        lv = b.get("locationLabel")
        if isinstance(lv, dict):
            loc = str(lv.get("value") or "").strip()
        mat = ""
        mv = b.get("materialLabel")
        if isinstance(mv, dict):
            mat = str(mv.get("value") or "").strip()
        anio = 1780
        iv2 = b.get("inception")
        if isinstance(iv2, dict):
            anio = _extraer_anio_flexible(str(iv2.get("value") or ""), 1780)
        url_fuente = uri
        if not _url_externa_segura(url_fuente):
            continue
        clave = f"WD:{_md5_corto(url_fuente, 10)}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        titulo = f"[WIKIDATA] {label}"
        if loc:
            titulo += f" | ubicacion: {loc}"
        if mat:
            titulo += f" | material: {mat}"
        if img:
            titulo += f" | imagen: {img}"
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, anio),
                "signatura": f"WD_{_md5_corto(url_fuente, 8)}",
                "grafia": "BIBLIOGRAFIA_SECUNDARIA_CITADA",
                "titulo_catalogo": titulo[:400],
                "url_fuente": url_fuente,
                "img_url": img if img else "EXT_ACADEMICO",
            }
        )
    return out[:25]


def _buscar_dialnet(
    s: object,
    query: str,
    claves_ya: set[str],
) -> list[dict[str, object]]:
    """Busca en Dialnet (repositorio académico español) documentos sobre Salzillo."""
    r = _http_get_seguro(
        s,
        "https://dialnet.unirioja.es/servlet/busquedadoc",
        params={"query": query, "tipodoc": "ALL"},
        headers={"User-Agent": _UA_ACADEMICA, "Accept": "text/html"},
        timeout=(8.0, 16.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    html = str(getattr(r, "text", "") or "")
    out: list[dict[str, object]] = []
    for m in re.finditer(r'href="([^"]*(?:articulo|tesis|libro|documento)[^"]*codigo=\d+[^"]*)"[^>]*>([^<]{8,200})', html, re.IGNORECASE):
        url_rel, tit = m.group(1).strip(), re.sub(r"<[^>]+>", "", m.group(2)).strip()
        if not tit or len(tit) < 8:
            continue
        if not any(k in _limpiar(tit) for k in ("salzillo", "salcillo", "zarzillo", "murcia")):
            continue
        url_fuente = url_rel if url_rel.startswith("http") else f"https://dialnet.unirioja.es{url_rel}"
        if not _url_externa_segura(url_fuente):
            continue
        clave = f"DIALNET:{_md5_corto(url_fuente, 10)}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(tit, 1780)),
                "signatura": f"DIALNET_{_md5_corto(url_fuente, 8)}",
                "grafia": "BIBLIOGRAFIA_SECUNDARIA_CITADA",
                "titulo_catalogo": f"[DIALNET] {tit[:400]}",
                "url_fuente": url_fuente,
                "img_url": "EXT_ACADEMICO",
            }
        )
    return out[:12]


def _buscar_recolecta(
    s: object,
    query: str,
    claves_ya: set[str],
) -> list[dict[str, object]]:
    """Busca en Recolecta (repositorios institucionales españoles) documentos sobre Salzillo."""
    r = _http_get_seguro(
        s,
        "https://recolecta.fecyt.es/search",
        params={"query": query},
        headers={"User-Agent": _UA_ACADEMICA, "Accept": "text/html"},
        timeout=(8.0, 16.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    html = str(getattr(r, "text", "") or "")
    out: list[dict[str, object]] = []
    for m in re.finditer(r'href="([^"]*(?:record|item|handle|article)[^"]*)"[^>]*>([^<]{8,200})', html, re.IGNORECASE):
        url_rel, tit = m.group(1).strip(), re.sub(r"<[^>]+>", "", m.group(2)).strip()
        if not tit or len(tit) < 8:
            continue
        if not any(k in _limpiar(tit) for k in ("salzillo", "salcillo", "zarzillo", "murcia")):
            continue
        url_fuente = url_rel if url_rel.startswith("http") else f"https://recolecta.fecyt.es{url_rel}"
        if not _url_externa_segura(url_fuente):
            continue
        clave = f"RECOLECTA:{_md5_corto(url_fuente, 10)}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(tit, 1780)),
                "signatura": f"RECOLECTA_{_md5_corto(url_fuente, 8)}",
                "grafia": "BIBLIOGRAFIA_SECUNDARIA_CITADA",
                "titulo_catalogo": f"[RECOLECTA] {tit[:400]}",
                "url_fuente": url_fuente,
                "img_url": "EXT_ACADEMICO",
            }
        )
    return out[:12]


def _buscar_doaj(
    s: object,
    query: str,
    claves_ya: set[str],
) -> list[dict[str, object]]:
    """Busca artículos en DOAJ (Directory of Open Access Journals)."""
    r = _http_get_seguro(
        s,
        f"https://doaj.org/api/search/articles/{query}",
        params={"pageSize": "10"},
        headers={"User-Agent": _UA_ACADEMICA, "Accept": "application/json"},
        timeout=(8.0, 16.0),
        max_reintentos=1,
    )
    if r is None:
        return []
    try:
        json_fn = getattr(r, "json", None)
        data: object = json_fn() if callable(json_fn) else {}
    except Exception:
        return []
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        return []
    out: list[dict[str, object]] = []
    for wk in results:
        if not isinstance(wk, dict):
            continue
        bib = wk.get("bibjson") if isinstance(wk.get("bibjson"), dict) else {}
        tit = str(bib.get("title") or "").strip()
        if not tit:
            continue
        if not any(k in _limpiar(tit) for k in ("salzillo", "salcillo", "zarzillo", "murcia")):
            continue
        links = bib.get("link")
        url_fuente = ""
        if isinstance(links, list):
            for lk in links:
                if isinstance(lk, dict) and lk.get("url"):
                    url_fuente = str(lk.get("url"))
                    break
        if not url_fuente:
            url_fuente = str(wk.get("id") or "")
        if not _url_externa_segura(url_fuente):
            continue
        clave = f"DOAJ:{_md5_corto(url_fuente, 10)}"
        if clave in claves_ya:
            continue
        claves_ya.add(clave)
        out.append(
            {
                "clave_doc": clave,
                "anio": min(ANIO_MAX_EXT, _extraer_anio_flexible(str(bib.get("year") or tit), 1780)),
                "signatura": f"DOAJ_{_md5_corto(url_fuente, 8)}",
                "grafia": "BIBLIOGRAFIA_SECUNDARIA_CITADA",
                "titulo_catalogo": f"[DOAJ] {tit[:400]}",
                "url_fuente": url_fuente,
                "img_url": "EXT_ACADEMICO",
            }
        )
    return out[:10]


def _investigar_web_abierta_y_extraer_signaturas(
    s: object, query_web: str, max_hits: int = 6
) -> tuple[list[str], list[str]]:
    ddgs_mod = _mod_opcional("ddgs")
    ddgs_cls = getattr(ddgs_mod, "DDGS", None) if ddgs_mod is not None else None
    if not callable(ddgs_cls):
        return [], []
    sigs_halladas: set[str] = set()
    urls_fiables: list[str] = []
    try:
        inst = ddgs_cls()
        text_fn = getattr(inst, "text", None)
        resultados_obj: object = text_fn(query_web, max_results=max_hits) if callable(text_fn) else []
        resultados = list(resultados_obj) if isinstance(resultados_obj, list) else []
    except Exception as e_web:
        print(f"   [Aviso Web abierta] {redactar_secretos(str(e_web))[:120]}")
        return [], []

    for res in resultados:
        if not isinstance(res, dict):
            continue
        url = str(res.get("href") or res.get("url") or "").strip()
        snippet = f"{res.get('title', '')} {res.get('body', '')}"
        if not url or not _url_externa_segura(url):
            continue
        sigs_halladas.update(_extraer_signaturas_de_texto(snippet))
        if any(dom in url.lower() for dom in DOMINIOS_ABIERTOS_FIABLES) and url not in urls_fiables:
            urls_fiables.append(url)

    traf_mod = _mod_opcional("trafilatura")
    ext_fn = getattr(traf_mod, "extract", None) if traf_mod is not None else None
    if callable(ext_fn):
        for u in urls_fiables[:2]:
            r = _http_get_seguro(s, u, timeout=(6.0, 12.0), max_reintentos=1)
            if r is None:
                continue
            html_u = str(getattr(r, "text", "") or "")
            if len(html_u) < 400:
                continue
            txt = str(ext_fn(html_u, include_comments=False, include_tables=False) or "")
            sigs_halladas.update(_extraer_signaturas_de_texto(txt))
    return sorted(sigs_halladas)[:12], urls_fiables[:3]


def _detectar_filetype_imagen(raw: bytes) -> str:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return "webp"
    return "jpeg"


def _unir_imagenes_pdf_seguro(imgs_bin: list[bytes]) -> bytes:
    pymupdf_mod = _mod_opcional("pymupdf")
    open_fn = getattr(pymupdf_mod, "open", None) if pymupdf_mod is not None else None
    if not callable(open_fn) or not imgs_bin:
        return b""
    pd = open_fn()
    try:
        for img_b in imgs_bin:
            if not img_b or len(img_b) < 200:
                continue
            ft = _detectar_filetype_imagen(img_b)
            try:
                img_d = open_fn(stream=img_b, filetype=ft)
                try:
                    rect = img_d[0].rect
                    pg = pd.new_page(width=rect.width, height=rect.height)
                    pg.insert_image(rect, stream=img_b)
                finally:
                    img_d.close()
            except Exception:
                continue
        if len(pd) == 0:
            return b""
        return bytes(pd.tobytes(deflate=True))
    finally:
        pd.close()


def descargar_documento_externo(
    s: object, doc: dict[str, object], max_paginas: int = 16
) -> tuple[bytes | None, str, str, list[bytes], str]:
    """Descarga y normaliza documento externo con validación SSRF, tamaño y formato."""
    clave = str(doc.get("clave_doc") or "")
    url = str(doc.get("url_fuente") or "").strip()
    if not _url_externa_segura(url):
        return None, "", "", [], ""

    r = _http_get_seguro(s, url, timeout=(10.0, 24.0), max_reintentos=2)
    if r is None:
        return None, "", "", [], ""

    content = bytes(getattr(r, "content", b"") or b"")
    if not content or len(content) > MAX_DOWNLOAD_BYTES:
        return None, "", "", [], ""
    hdrs = getattr(r, "headers", None)
    ct = str(hdrs.get("content-type") or "").lower() if hasattr(hdrs, "get") else ""

    pymupdf_mod = _mod_opcional("pymupdf")
    open_pdf = getattr(pymupdf_mod, "open", None) if pymupdf_mod is not None else None

    if "pdf" in ct or content.startswith(b"%PDF-"):
        imgs: list[bytes] = []
        txt_pdf = ""
        if callable(open_pdf):
            pd = open_pdf(stream=content, filetype="pdf")
            try:
                imgs = [
                    bytes(pd[i].get_pixmap(dpi=190, alpha=False).tobytes("jpeg"))
                    for i in range(min(len(pd), max_paginas))
                ]
                joined = "\n\n".join(
                    (pd[i].get_text("text") or "").strip()
                    for i in range(min(len(pd), max_paginas))
                    if (pd[i].get_text("text") or "").strip()
                )
                if len(joined) >= 350:
                    txt_pdf = joined[:28000]
            finally:
                pd.close()
        return content, "pdf", "application/pdf", imgs, txt_pdf

    if "image" in ct and not content[:64].lstrip().lower().startswith((b"<!doctype", b"<html")):
        ext = "png" if "png" in ct else ("webp" if "webp" in ct else "jpg")
        mime = "image/jpeg" if ext == "jpg" else f"image/{ext}"
        return content, ext, mime, [content], ""

    html_txt = str(getattr(r, "text", "") or "")
    soup = BeautifulSoup(html_txt, "html.parser")
    pdf_cands: list[str] = []
    img_cands: list[str] = []
    for a in soup.find_all("a", href=True):
        h = str(a["href"]).strip()
        al = f"{a.get_text(' ', strip=True)} {h}".lower()
        full = urljoin(url, h)
        if not _url_externa_segura(full):
            continue
        if ".pdf" in h.lower() or "ver documento pdf" in al or "descargar pdf" in al or "formato=pdf" in h.lower():
            if full not in pdf_cands:
                pdf_cands.append(full)
        elif "ViewImage.do" in h or "object-miniature" in h or "pages/Viewer?img=" in h:
            if full not in img_cands:
                img_cands.append(full)

    for im_tag in soup.find_all("img", src=True):
        src = str(im_tag["src"]).strip()
        if any(k in src for k in ("ViewImage.do", "pages/Viewer", "paginas/", "visor", "image", "VERIMAGEN")) and "logo" not in src.lower():
            full_i = urljoin(url, src)
            if _url_externa_segura(full_i) and full_i not in img_cands:
                img_cands.append(full_i)

    for u_p in pdf_cands[:2]:
        rp = _http_get_seguro(s, u_p, headers={"Referer": url}, timeout=(10.0, 28.0), max_reintentos=1)
        if rp is None:
            continue
        pb = bytes(getattr(rp, "content", b"") or b"")
        if not pb.startswith(b"%PDF-") or len(pb) > MAX_DOWNLOAD_BYTES:
            continue
        imgs_p: list[bytes] = []
        txt_p = ""
        if callable(open_pdf):
            pd = open_pdf(stream=pb, filetype="pdf")
            try:
                imgs_p = [
                    bytes(pd[i].get_pixmap(dpi=190, alpha=False).tobytes("jpeg"))
                    for i in range(min(len(pd), max_paginas))
                ]
                joined = "\n\n".join(
                    (pd[i].get_text("text") or "").strip()
                    for i in range(min(len(pd), max_paginas))
                    if (pd[i].get_text("text") or "").strip()
                )
                txt_p = joined[:28000] if len(joined) >= 350 else ""
            finally:
                pd.close()
        return pb, "pdf", "application/pdf", imgs_p, txt_p

    imgs_bin: list[bytes] = []
    for u_i in img_cands[:max_paginas]:
        ri = _http_get_seguro(s, u_i, headers={"Referer": url}, timeout=(8.0, 18.0), max_reintentos=1)
        if ri is None:
            continue
        ib = bytes(getattr(ri, "content", b"") or b"")
        h_i = getattr(ri, "headers", None)
        ct_i = str(h_i.get("content-type") or "").lower() if hasattr(h_i, "get") else ""
        if len(ib) > 2000 and "html" not in ct_i and not ib[:64].lstrip().lower().startswith((b"<!doctype", b"<html")):
            imgs_bin.append(ib)
    if imgs_bin:
        if len(imgs_bin) == 1:
            ft = _detectar_filetype_imagen(imgs_bin[0])
            ext_u = "jpg" if ft == "jpeg" else ft
            return imgs_bin[0], ext_u, f"image/{ft}", imgs_bin, ""
        pdf_b = _unir_imagenes_pdf_seguro(imgs_bin)
        if pdf_b:
            return pdf_b, "pdf", "application/pdf", imgs_bin, ""

    traf_mod = _mod_opcional("trafilatura")
    ext_fn = getattr(traf_mod, "extract", None) if traf_mod is not None else None
    txt_pag = (str(ext_fn(html_txt) or "") if callable(ext_fn) else soup.get_text("\n", strip=True)).strip()
    txt_norm = _limpiar(txt_pag)
    if any(k in txt_norm for k in ("salzillo", "salcillo", "zarzillo", "sarcillo")) and len(txt_pag) >= 280:
        etq_origen = str(doc.get("grafia") or "EXTERNO")
        return (
            txt_pag.encode("utf-8"),
            "txt",
            "text/plain",
            [],
            f"=== REGISTRO EXTERNO [{etq_origen}] ({clave}) | {url} ===\n{txt_pag[:24000]}",
        )
    return None, "", "", [], ""


def ejecutar_busquedas_lagunas_abiertas(
    s: object,
    lagunas: list[dict[str, object]],
    claves_indice_ya: set[str],
    inicio: float,
    max_seg_busqueda: int = 340,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Ejecuta búsquedas de lagunas primarias + bibliografía académica abierta."""
    nuevos_indice: list[dict[str, object]] = []
    sigs_web_a_sondear: set[str] = set()

    for lag in lagunas:
        if (time.time() - inicio) > max_seg_busqueda:
            lag["estado"] = lag.get("estado") or "PENDIENTE_TIEMPO"
            continue
        fuente = str(lag["fuente"])

        if fuente == "AGRM_CARM":
            es_sonda = lag["eje"] in ("PROTOCOLO_VECINO", "RED_ACTORES")
            hall = _buscar_carm_paginado(
                s,
                str(lag["query"]),
                str(lag["eje"]),
                _safe_int(lag["anio_ini"], ANIO_MIN),
                _safe_int(lag["anio_fin"], ANIO_MAX),
                claves_indice_ya,
                str(lag["url_consulta"]),
                max_paginas=1 if es_sonda else 5,
                es_sonda_ref_id=(lag["eje"] == "PROTOCOLO_VECINO"),
                solo_imagenes=True,
            )
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            if hall:
                lag["estado"] = "ENCONTRADOS_CARM"
            elif lag["prioridad"] == "ALTA":
                hall_cat = _buscar_carm_paginado(
                    s,
                    str(lag["query"]),
                    str(lag["eje"]),
                    _safe_int(lag["anio_ini"], ANIO_MIN),
                    _safe_int(lag["anio_fin"], ANIO_MAX),
                    set(claves_indice_ya),
                    str(lag["url_consulta"]),
                    max_paginas=2,
                    es_sonda_ref_id=False,
                    solo_imagenes=False,
                )
                if hall_cat:
                    lag["resultados"] = len(hall_cat)
                    sigs_prev = ", ".join(str(x["signatura"]) for x in hall_cat[:5])
                    lag["motivo"] = (str(lag["motivo"]) + f" | En catálogo SIN digitalizar: {sigs_prev}")[:450]
                    lag["estado"] = "EXISTE_SIN_DIGITALIZAR"
                else:
                    lag["estado"] = "REVISADO_SIN_NUEVOS"
            else:
                lag["estado"] = "REVISADO_SIN_NUEVOS"

        elif fuente == "OPENALEX_ACADEMICO":
            hall = _buscar_openalex_academico(s, str(lag["query"]), claves_indice_ya, sigs_web_a_sondear)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_OPENALEX" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "CROSSREF_ACADEMICO":
            hall = _buscar_crossref_academico(s, str(lag["query"]), claves_indice_ya, sigs_web_a_sondear)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_CROSSREF" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "EUROPEANA":
            hall = _buscar_europeana_salzillo(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_EUROPEANA" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "CARMESI":
            hall = _buscar_carmesi(s, str(lag["query"]), str(lag["url_consulta"]), claves_ya=claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_CARMESI" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente in ("AMM_ARCHIVO", "AMM_HEMEROTECA"):
            hall = _buscar_amm_pandora4(s, str(lag["url_consulta"]), fuente, claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_AMM" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "PARES":
            hall = _buscar_pares(s, str(lag["query"]), str(lag["url_consulta"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_PARES" if hall else "SIN_RESPUESTA_O_WAF"

        elif fuente == "HISPANA_SRU":
            hall = _buscar_hispana_sru(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_HISPANA" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente in ("BVPB", "BVPH"):
            hall = _buscar_digibib(s, str(lag["url_consulta"]), fuente, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = f"ENCONTRADOS_{fuente}" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "BNE":
            hall = _buscar_bne_sparql_y_bdh(s, claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_BNE" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "CERES":
            hall = _buscar_ceres_museos(s, str(lag["query"]), str(lag["url_consulta"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_CERES" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "DIGITUM_UM":
            ru = _http_get_seguro(
                s,
                "https://digitum.um.es/digitum_server/api/discover/search/objects",
                params={"query": str(lag["query"]), "size": "15"},
                headers={"Accept": "application/json"},
                timeout=(8.0, 12.0),
                max_reintentos=1,
            )
            h_um = getattr(ru, "headers", None) if ru is not None else None
            ct_um = str(h_um.get("content-type") or "").lower() if hasattr(h_um, "get") else ""
            if ru is not None and "json" in ct_um:
                encontrados = 0
                try:
                    jfn = getattr(ru, "json", None)
                    data_um: object = jfn() if callable(jfn) else {}
                    emb = data_um.get("_embedded") if isinstance(data_um, dict) else None
                    sr = emb.get("searchResult") if isinstance(emb, dict) else None
                    emb2 = sr.get("_embedded") if isinstance(sr, dict) else None
                    objs = emb2.get("objects", []) if isinstance(emb2, dict) else []
                except Exception as e_um:
                    print(f"   [Aviso Digitum UM JSON] {redactar_secretos(str(e_um))[:120]}")
                    objs = []
                for obj in objs if isinstance(objs, list) else []:
                    if not isinstance(obj, dict):
                        continue
                    emb_o = obj.get("_embedded")
                    it = emb_o.get("indexableObject") if isinstance(emb_o, dict) else None
                    if not isinstance(it, dict):
                        continue
                    uuid, nom = it.get("uuid"), str(it.get("name") or "").strip()
                    if uuid and nom and "salzillo" in _limpiar(nom):
                        clave = f"UM:{uuid}"
                        if clave not in claves_indice_ya:
                            claves_indice_ya.add(clave)
                            nuevos_indice.append(
                                {
                                    "clave_doc": clave,
                                    "anio": 1750,
                                    "signatura": f"DIGITUM_{str(uuid)[:8]}",
                                    "grafia": f"LAGUNA:{lag['eje']}",
                                    "titulo_catalogo": nom[:400],
                                    "url_fuente": f"https://digitum.um.es/digitum/handle/10201/{uuid}",
                                    "img_url": "DIGITUM_PDF",
                                }
                            )
                            encontrados += 1
                lag["resultados"] = encontrados
                lag["estado"] = "ENCONTRADOS_UM" if encontrados else "REVISADO_SIN_NUEVOS"
            else:
                lag["estado"] = "CONSULTA_MANUAL_WEB"

        elif fuente == "INTERNET_ARCHIVE":
            hall = _buscar_internet_archive(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_IA" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "GOOGLE_BOOKS":
            hall = _buscar_google_books(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_GB" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "MET_MUSEUM":
            hall = _buscar_met_museum(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_MET" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "AIC":
            hall = _buscar_aic(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_AIC" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "GALICA":
            hall = _buscar_gallica(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_GALICA" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "HATHITRUST":
            hall = _buscar_hathitrust(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_HATHI" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "ICCU_OAI":
            hall, causa_iccu = _buscar_iccu_oai_detallado(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            if hall:
                lag["estado"] = "ENCONTRADOS_ICCU"
            elif causa_iccu:
                lag["estado"] = "LAGUNA_ABIERTA"
                lag["motivo"] = (str(lag.get("motivo") or "").strip() + f" | LAGUNA_ABIERTA: {causa_iccu}")[:450]
                print(f"   ⚠️ [ICCU_OAI] LAGUNA_ABIERTA: {causa_iccu}")
            else:
                lag["estado"] = "REVISADO_SIN_NUEVOS"

        elif fuente == "ARCHIVO_NAPOLI":
            hall = _buscar_archivo_napoli(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_ASN" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "BNN_NAPOLI":
            hall = _buscar_bnn_napoli(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_BNN" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "TDX_TESIS":
            hall = _buscar_tdx_tesis(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_TDX" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "TESEO_TESIS":
            hall = _buscar_teseo_tesis(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_TESEO" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "SEMANTIC_SCHOLAR":
            hall = _buscar_semantic_scholar(s, str(lag["query"]), claves_indice_ya, sigs_web_a_sondear)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_SS" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "DPLA":
            hall = _buscar_dpla(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_DPLA" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "DIALNET":
            hall = _buscar_dialnet(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_DIALNET" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "RECOLECTA":
            hall = _buscar_recolecta(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_RECOLECTA" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "DOAJ":
            hall = _buscar_doaj(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_DOAJ" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "WIKIMEDIA_COMMONS":
            hall = _buscar_wikimedia_commons(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_WMC" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "WIKIDATA_SALZILLO":
            hall = _buscar_wikidata(s, str(lag["query"]), claves_indice_ya)
            nuevos_indice.extend(hall)
            lag["resultados"] = len(hall)
            lag["estado"] = "ENCONTRADOS_WD" if hall else "REVISADO_SIN_NUEVOS"

        elif fuente == "WEB_ABIERTA":
            sigs_w, urls_w = _investigar_web_abierta_y_extraer_signaturas(s, str(lag["query"]), max_hits=6)
            sigs_web_a_sondear.update(sigs_w)
            if urls_w:
                lag["url_consulta"] = urls_w[0]
            lag["resultados"] = len(sigs_w)
            lag["estado"] = (
                "SIGNATURAS_EXTRAIDAS"
                if sigs_w
                else ("ENLACES_WEB_HALLADOS" if urls_w else "REVISADO_SIN_SIGNATURAS")
            )
            if sigs_w:
                lag["motivo"] = (str(lag["motivo"]) + f" | Signaturas detectadas: {', '.join(sigs_w[:8])}")[:450]
            time.sleep(0.6)

    if sigs_web_a_sondear and (time.time() - inicio) < max_seg_busqueda + 25:
        for sig_w in sorted(sigs_web_a_sondear)[:16]:
            if (time.time() - inicio) > max_seg_busqueda + 35:
                break
            q_ref = f"ref_id: {sig_w}*"
            hall_w = _buscar_carm_paginado(
                s,
                q_ref,
                "WEB_SIGNATURA_VERIFICADA",
                ANIO_MIN,
                ANIO_MAX,
                claves_indice_ya,
                _url_carm_busqueda(q_ref, False),
                max_paginas=1,
                es_sonda_ref_id=True,
                solo_imagenes=True,
            )
            if hall_w:
                nuevos_indice.extend(hall_w)
                print(f"   ✓ [Académico/Web→CARM] {sig_w} devolvió {len(hall_w)} documento(s) digitalizado(s).")

    # Enriquecimiento NER (prosopografía) sobre títulos encontrados (opcional)
    _enriquecer_indice_con_ner(nuevos_indice)

    print(f"   [Red Lagunas] {redactar_secretos(str(obtener_resumen_circuitos(lagunas)))}")
    return lagunas, nuevos_indice


def cruce_solo_lectura_hemeroteca_y_libro(
    sheets_svc: object,
    sheet_id: str,
    sheets_exec_fn: object,
    obras_rows: list[list[object]],
) -> list[list[object]]:
    """Cruce amplio (0 tokens IA) de Hemeroteca, Libro_Paginas y Libro_Fotos con obras de Salzillo."""
    if not callable(sheets_exec_fn):
        return []
    sp_fn = getattr(sheets_svc, "spreadsheets", None)
    if not callable(sp_fn):
        return []
    vals_fn = getattr(sp_fn(), "values", None)
    if not callable(vals_fn):
        return []
    get_fn = getattr(vals_fn(), "get", None)
    if not callable(get_fn):
        return []

    def _leer(rango: str) -> list[list[object]]:
        try:
            resp: object = sheets_exec_fn(get_fn(spreadsheetId=sheet_id, range=rango))
            vals = resp.get("values", []) if isinstance(resp, dict) else []
            return [x for x in vals if isinstance(x, list)] if isinstance(vals, list) else []
        except Exception as e_sh:
            print(f"   [Aviso Sheets lectura {rango}] {redactar_secretos(str(e_sh))[:120]}")
            return []

    rf_mod = _mod_opcional("rapidfuzz.fuzz")
    pr_fn = getattr(rf_mod, "partial_ratio", None) if rf_mod is not None else None

    obras_ref: list[tuple[str, str, str]] = [
        (str(r[0]), str(r[4] or "").strip(), _limpiar(str(r[4] or "")))
        for r in (obras_rows or [])
        if len(r) >= 5 and str(r[4] or "").strip() and str(r[4] or "").lower() != "[ilegible]"
    ]

    def _emparejar_obra(txt_norm: str) -> tuple[str, int]:
        mejor_nom, mejor_sc = "", 0
        for anio_o, nom_o, norm_o in obras_ref:
            if len(norm_o) < 6:
                continue
            sc = _safe_int(pr_fn(norm_o[:60], txt_norm), 0) if callable(pr_fn) else (82 if norm_o[:18] in txt_norm else 0)
            if sc > mejor_sc:
                mejor_sc, mejor_nom = sc, f"[{anio_o}] {nom_o[:70]}"
        if mejor_sc >= 72:
            return mejor_nom, mejor_sc
        for nom_can, alias_tuple in _ALIAS_OBRAS_SALZILLO:
            if any(a in txt_norm for a in alias_tuple):
                if any(
                    k in txt_norm
                    for k in ("salzill", "salcill", "zarzill", "sarcill", "moraos", "cofradia de jesus", "iglesia de jesus", "museo salzillo", "servitas", "angustias", "san miguel", "riquelme", "librilla", "indalecio")
                ):
                    return f"[Salzillo] {nom_can.title()}", 80
        if any(k in txt_norm for k in ("salzill", "salcill", "zarzill", "sarcill")):
            return "Salzillo (mención general)", 70
        return "", 0

    def _tags_materiales(txt_norm: str) -> list[str]:
        return [kw for kw in _KEYWORDS_MATERIAL_HEMEROTECA if kw in txt_norm][:12]

    def _es_relevante_salzillo(txt_norm: str) -> bool:
        if any(k in txt_norm for k in ("salzill", "salcill", "zarzill", "sarcill", "roque lopez")):
            return True
        return any(any(a in txt_norm for a in al_tup) for _, al_tup in _ALIAS_OBRAS_SALZILLO[:10]) and any(
            x in txt_norm for x in ("jesus", "moraos", "servitas", "angustias", "enlienz", "restaur", "1936", "accidente", "rotura", "ala", "palmera")
        )

    salidas: list[list[object]] = []
    vistos: set[str] = set()

    for idx, r in enumerate(_leer("'Libro_Paginas'!A2:W"), start=2):
        if len(r) < 9 or str(r[19] if len(r) > 19 else "").upper() == "DESCARTADA_LIBRO":
            continue
        norm = _limpiar(f"{r[2]} {r[7]} {r[8]} {r[9] if len(r) > 9 else ''}")
        if not _es_relevante_salzillo(norm):
            continue
        obra_m, sc = _emparejar_obra(norm)
        eid = f"CRU_LP_{r[0]}"
        if eid in vistos:
            continue
        vistos.add(eid)
        salidas.append(
            [
                eid, "Libro_Paginas", idx, r[6] if len(r) > 6 else "", r[5] if len(r) > 5 else "",
                r[13] if len(r) > 13 else "", r[14] if len(r) > 14 else "", obra_m, sc,
                ", ".join(_tags_materiales(norm)), str(r[8])[:850],
                str(r[9] if len(r) > 9 else "")[:400], r[16] if len(r) > 16 else "", "PENDIENTE_CURAR",
            ]
        )

    hem = _leer("'Hemeroteca'!A1:M")
    if len(hem) > 1:
        for idx, r in enumerate(hem[1:], start=2):
            if len(r) < 5 or "descartad" in _limpiar(str(r[7] if len(r) > 7 else "")):
                continue
            norm = _limpiar(" ".join(str(r[i] if len(r) > i else "") for i in (0, 3, 4, 5, 11)))
            if not _es_relevante_salzillo(norm):
                continue
            arch = str(r[0] or "")
            clave_ded = _limpiar(re.sub(r"^\d+-", "", arch)) + "|" + _limpiar(str(r[3] if len(r) > 3 else ""))
            if clave_ded in vistos:
                continue
            vistos.add(clave_ded)
            obra_m, sc = _emparejar_obra(norm)
            fecha_s = str(r[1] if len(r) > 1 else "")
            m_y = re.search(r"\b(17\d{2}|18\d{2}|19\d{2}|20\d{2})\b", f"{fecha_s} {arch}")
            lit = str(r[11] if len(r) > 11 else "")
            citas = " | ".join(re.findall(r"«[^»]{10,220}»", lit)[:3])
            res_txt = " — ".join(filter(None, [str(r[4] if len(r) > 4 else ""), str(r[5] if len(r) > 5 else ""), lit[:500]]))
            salidas.append(
                [
                    f"CRU_HEM_{idx}", "Hemeroteca", idx, m_y.group(1) if m_y is not None else "",
                    fecha_s, r[2] if len(r) > 2 else "", arch, obra_m, sc,
                    ", ".join(_tags_materiales(norm)), res_txt[:850], citas[:400],
                    r[9] if len(r) > 9 else "", "PENDIENTE_CURAR",
                ]
            )

    for idx, r in enumerate(_leer("'Libro_Fotos'!A2:N"), start=2):
        if len(r) < 9 or str(r[8] or "").upper() == "RECHAZADA":
            continue
        norm = _limpiar(f"{r[2]} {r[4]} {r[5]} {r[10] if len(r) > 10 else ''}")
        if (
            not any(k in norm for k in ("salzill", "salcill", "zarzill", "jesus", "angustias", "oracion", "prendimiento", "flagelacion", "veronica", "caida", "dolorosa", "san juan", "belen"))
            or "san juan de dios" in norm
            or "yacente" in norm
        ):
            continue
        obra_m, sc = _emparejar_obra(norm)
        if sc < 70:
            continue
        eid_f = f"CRU_FOT_{r[0]}"
        if eid_f in vistos:
            continue
        vistos.add(eid_f)
        salidas.append(
            [
                eid_f, "Libro_Fotos", idx, str(r[6] if len(r) > 6 else ""),
                str(r[6] if len(r) > 6 else ""), "Fototeca Drive", str(r[2] or ""),
                obra_m, sc, "fotografia_historica", str(r[5] or r[2])[:350],
                str(r[10] if len(r) > 10 else "")[:240], str(r[3] or ""), "PENDIENTE_CURAR",
            ]
        )

    salidas.sort(key=lambda x: (-(1 if x[9] else 0), -_safe_int(x[8], 0), str(x[3] or "9999")))
    return salidas
