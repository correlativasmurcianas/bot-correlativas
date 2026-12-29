"""Motor Editorial Compartido de Fuente Cerrada para @lascorrelativasmurcianas.

Replica y endurece (fail-closed) la tubería real de rigor documental de `Code.gs`
para todas las plataformas independientes (Facebook, YouTube Shorts, YouTube Long 16:9,
TikTok, Threads y X):

1. Fase 1 Paleógrafo:
   - Extracción literal estructurada con hechos numerados `[H1..Hn]`, citas `« »`,
     fecha impresa, tiempo verbal, cofradías/municipios y aislamiento de firma del
     periodista/articulista (`limpiar_firma_en_dossier`).
2. Calendario litúrgico real (algoritmo Computus idéntico a `Code.gs`):
   - Detecta anacronismos duros (ej. narrar en pasado la procesión del mismo año
     desde un periódico anterior al Domingo de Ramos).
3. Fase 2 Redactor con `LEXICO_MURCIANO_POSITIVO` ESTRICTAMENTE CONDICIONAL:
   - Solo se incluye en el prompt si el dossier trata vestimenta o portadores.
   - Candado determinista POR FAMILIAS LÉXICAS: aunque una fuente mencione `capuz`,
     prohíbe e impide inventar `estante`, `cabo de andas`, `enaguas`, `sená`, `cíngulo`,
     `esparteñas`, `medias de repizco`, `burlas` o `tarima` si no constan en la fuente.
4. Juez Verificador de Fuente Cerrada (estrictamente FAIL-CLOSED):
   - Audita fidelidad literal, citas `« »`, coherencia litúrgica, fugas de articulista,
     meta-slop, vocabulario foráneo fuera de citas y absurdos materiales.
   - Si el juez no responde, devuelve JSON inválido o el texto corregido sigue violando
     cualquier regla determinista, la pieza se RECHAZA (nunca se publica basura).

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore), ruff y
tests_sistema.py (cero side effects al importar).
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import re
from dataclasses import dataclass
from datetime import date, timedelta

from ecosistema_contratos import (
    LLMRouterProtocol,
    Plataforma,
    construir_prompt_fuente_cerrada,
    crear_router_ia_comite,
    redactar_secretos,
)

# =============================================================================
# 1. CONSTANTES CLONADAS DE Code.gs (FUENTE CERRADA Y LÉXICO CONDICIONAL)
# =============================================================================

LEXICO_MURCIANO_POSITIVO: str = "\n".join(
    (
        "LÉXICO NAZARENO AUTÉNTICO DE MURCIA CAPITAL (USAR SOLO SI EL DOCUMENTO TRATA ESE ELEMENTO):",
        "- 'estante' / 'estantes': (1) nazareno que carga el trono al hombro; (2) vara o palo con horqueta metálica superior que porta para descansar el trono en las paradas.",
        "- 'cabo de andas': quien dirige a los estantes del paso golpeando la placa del trono.",
        "- 'capuz': capirote cónico de tela (corto y romo de cara descubierta en los tradicionales, o alto de penitente).",
        "- 'enaguas': prenda blanca almidonada que llevan los estantes bajo la túnica corta para darle vuelo.",
        "- 'sená': pliegue o buche amplio de la túnica sujeta en la cintura con el 'cíngulo' (donde portan caramelos, monas o habas).",
        "- 'medias de repizco', 'ligas', 'esparteñas', 'mayordomo', 'burlas', 'trono' / 'paso', 'tarima'.",
        "- Si el documento NO describe vestimenta ni portadores, NO introduzcas estas palabras por tu cuenta.",
    )
)

# Cada familia léxica se habilita ÚNICAMENTE si el texto fuente contiene al menos uno
# de sus activadores (incluyendo equivalentes foráneos si el recorte los usó).
_FAMILIAS_LEXICO_CONDICIONAL: tuple[tuple[str, re.Pattern[str], re.Pattern[str]], ...] = (
    (
        "estante",
        re.compile(r"\b(?:estantes?|costaleros?|cargadores?|portadores?|hombres?\s+de\s+trono|horquillas?)\b", re.I),
        re.compile(r"\bestantes?\b", re.I),
    ),
    (
        "cabo de andas",
        re.compile(r"\b(?:cabos?\s+de\s+andas?|cabos?\s+de\s+varas?|capataz|capataces|contragu[ií]as?)\b", re.I),
        re.compile(r"\bcabos?\s+de\s+andas?\b", re.I),
    ),
    (
        "capuz",
        re.compile(r"\b(?:capuz|capuces|capirote|capirotes)\b", re.I),
        re.compile(r"\b(?:capuz|capuces)\b", re.I),
    ),
    (
        "enaguas",
        re.compile(r"\b(?:enaguas?|enag[uü]illas?)\b", re.I),
        re.compile(r"\benaguas\b", re.I),
    ),
    (
        "sená",
        re.compile(r"\b(?:sen[aá]s?|buche)\b", re.I),
        re.compile(r"\bsen[aá]s?\b", re.I),
    ),
    (
        "cíngulo",
        re.compile(r"\b(?:c[ií]ngulos?|senojil(?:es)?)\b", re.I),
        re.compile(r"\bc[ií]ngulos?\b", re.I),
    ),
    (
        "medias de repizco",
        re.compile(r"\bmedias?\s+de\s+repizco\b", re.I),
        re.compile(r"\bmedias?\s+de\s+repizco\b", re.I),
    ),
    (
        "esparteñas",
        re.compile(r"\besparte[ñn]as?\b", re.I),
        re.compile(r"\besparte[ñn]as?\b", re.I),
    ),
    (
        "ligas",
        re.compile(r"\bligas\b", re.I),
        re.compile(r"\bligas\b", re.I),
    ),
    (
        "burlas",
        re.compile(r"\bburlas\b", re.I),
        re.compile(r"\bburlas\b", re.I),
    ),
    (
        "tarima",
        re.compile(r"\btarima\b", re.I),
        re.compile(r"\btarima\b", re.I),
    ),
    (
        "mayordomo",
        re.compile(r"\bmayordomos?\b", re.I),
        re.compile(r"\bmayordomos?\b", re.I),
    ),
)

_REGEX_TRIGGERS_BLOQUE_LEXICO = re.compile(
    r"\b(?:estante|cabo de andas|capuz|enaguas|sena|cingulo|tunica|medias|ligas|espartena|"
    r"mayordomo|burlas|trono|paso|tarima|portador|costalero|capirote|cargador|capataz)\b"
)

_REGEX_META_SLOP = re.compile(
    r"\b(?:sin precisar horarios|sin precisar recorridos|sin aclarar si corresponde|"
    r"sin invenciones|conserva la voz del cronista|cierra la exposicion|"
    r"mantiene la carga espiritual|se alude a su presencia|contexto social|"
    r"tono del cronista|tono literario|pulso del cronista|carga emotiva|"
    r"clima devocional|pone de relieve la importancia|refleja el sentir|"
    r"testimonio de fe de la epoca|el articulo destaca|la cronica recuerda|"
    r"el escrito informa)\b"
)

_REGEX_ARTICULISTA = re.compile(
    r"\b(?:el articulista|la articulista|el columnista|la columnista|"
    r"el firmante|la firmante|el periodista|la periodista|"
    r"firma el articulo|firma la cronica|firma el texto|firmado por|"
    r"el autor del articulo|el autor de la cronica|el autor de la nota|"
    r"el autor de la columna|el autor senala|el autor destaca|el autor recuerda|"
    r"el autor explica|el autor apunta|el autor afirma|el autor relata|"
    r"el autor recoge|el autor indica|el autor advierte|el cronista senala|"
    r"el cronista destaca|el cronista recuerda|el cronista explica|el cronista relata|"
    r"el cronista apunta|el cronista afirma|el cronista recoge|el redactor del)\b"
)

_REGEX_FORANEOS_PROHIBIDOS = re.compile(
    r"\b(?:enag[uü]illas?|horquillas?|senojil(?:es)?|cabos?\s+de\s+varas?|"
    r"capataz|capataces|contragu[ií]as?|costaleros?|cargadores?|"
    r"hombres?\s+de\s+trono|capirotes?|pasos?\s+de\s+misterio|"
    r"madrug[aá]|chicot[aá]|levant[aá]|arri[aá])\b",
    re.I,
)

_REGEX_ABSURDOS_MATERIALES = re.compile(
    r"\b(?:c[ií]ngulos?|enaguas)\s+de\s+(?:madera|encina|roble|nogal|hierro|plata)\b|"
    r"\bestantes\s+de\s+(?:terciopelo|seda|brocado|lino|encaje)\b",
    re.I,
)

_REGEX_SLOP_ES: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bcabe\s+destacar\b", re.I),
    re.compile(r"\btestigo\s+mudo\b", re.I),
    re.compile(r"\ben\s+el\s+marco\s+de\b", re.I),
    re.compile(r"\bmarc[oó]\s+un\s+antes\s+y\s+un\s+despu[eé]s\b", re.I),
    re.compile(r"\bsin\s+lugar\s+a\s+dudas\b", re.I),
    re.compile(r"\bpiedra\s+angular\b", re.I),
    re.compile(r"¿sab[ií]as\s+qu[eé]\s+secreto\s+guardan\s+los\s+archivos\s+de\s+murcia", re.I),
    re.compile(r"en\s+el\s+coraz[oó]n\s+de\s+nuestra\s+ciudad,\s+un\s+antiguo\s+documento", re.I),
    re.compile(r"este\s+testimonio\s+devuelve\s+la\s+vida\s+a\s+nuestras\s+ra[ií]ces", re.I),
)

_REGEX_OCR_SOSPECHOSO = re.compile(
    r"(?:\b(?:una|dos|tres|cuatro|cinco|seis|varias)\s+unidades\b|\[ilegible\]|\?\?\?)",
    re.I,
)

_REGEX_FIRMA_PROTEGIDA = re.compile(
    r"\b(?:cofrad|iglesia|parroqui|plaza|calle|avenida|virgen|cristo|san|santa|santo|"
    r"nuestra\s+senora|hermandad|archicofrad|senor|senora|salzillo|gonzalez\s+moreno|"
    r"domingo\s+beltran|roque\s+lopez|bussy|sanchez\s+lozano|capuz|roses|"
    r"hernandez\s+navarro|lizarza|dorado|orfeon|archiduque|franciscan|capuchin|"
    r"servita|viernes|lunes|martes|miercoles|jueves|sabado|domingo|semana\s+santa|"
    r"murcia|cartagena|lorca|cieza|linea|la\s+verdad|pagina|itinerario|procesion|"
    r"sepulcro|misericordia|soledad|amargura|angustias|glorieta|traperia|plateria|"
    r"belluga|veronicas|academia|escuela|museo|cabildo|ayuntamiento|obispado|"
    r"catedral|convento|templo|ermita|capilla|barrio|huerta|puente|paseo|alameda)\b"
)

_REGEX_PASADO_PROCESION = re.compile(
    r"\b(?:salio en procesion|recorrio las calles|desfilo ayer|tuvo lugar la procesion|"
    r"se celebro la estacion)\b"
)

_REGEX_CITA_LATINA = re.compile(r"«([^»]{8,220})»")
_REGEX_FECHA_DOC = re.compile(r"(\d{1,2})[/-](\d{1,2})[/-](18\d{2}|19\d{2}|20\d{2})")
_REGEX_FECHA_IMPRESA = re.compile(
    r"FECHA_IMPRESA:\s*(\d{1,2}[/-]\d{1,2}[/-](?:18|19|20)\d{2})",
    re.I,
)
_REGEX_HECHO_NUMERADO = re.compile(r"\[H\d+\]")
_REGEX_CTA_DUPLICADA = re.compile(
    r"(?:comenta\s+archivo|suscr[ií]bete\s+(?:para|al)|toca\s+el\s+enlace\s+de\s+la\s+bio|"
    r"sigue\s+el\s+hilo\s+para\s+ver|abre\s+el\s+hilo\s+completo)",
    re.I,
)

# Reemplazos de léxico murciano idénticos a `Code.gs` (solo fuera de citas verificadas).
_REEMPLAZOS_MURCIANOS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bcabos?\s+de\s+varas?\b", re.I), "cabo de andas"),
    (re.compile(r"\bcapataces\b", re.I), "cabos de andas"),
    (re.compile(r"\bcapataz\b", re.I), "cabo de andas"),
    (re.compile(r"\bcontragu[ií]as?\b", re.I), "cabo de andas"),
    (re.compile(r"\bcostaleros\b", re.I), "estantes"),
    (re.compile(r"\bcostalero\b", re.I), "estante"),
    (re.compile(r"\bcargadores\b", re.I), "estantes"),
    (re.compile(r"\bcargador\b", re.I), "estante"),
    (re.compile(r"\bhombres?\s+de\s+trono\b", re.I), "estantes"),
    (re.compile(r"\bcapirotes\b", re.I), "capuces"),
    (re.compile(r"\bcapirote\b", re.I), "capuz"),
    (re.compile(r"\benag[uü]illas?\b", re.I), "enaguas"),
    (re.compile(r"\bhorquillas?\b", re.I), "estante"),
    (re.compile(r"\bsenojiles\b", re.I), "cíngulos"),
    (re.compile(r"\bsenojil\b", re.I), "cíngulo"),
    (re.compile(r"\bpasos?\s+de\s+misterio\b", re.I), "trono"),
    (re.compile(r"\bmadrug[aá]\b", re.I), "noche procesional"),
    (re.compile(r"\b(?:chicot[aá]|levant[aá]|arri[aá])\b", re.I), "marcha del trono"),
)

_GUIA_RED_ESTILO: dict[Plataforma, str] = {
    Plataforma.FACEBOOK: (
        "Público 35-65+ de Murcia. Narrador cálido, cercano y sobrio. "
        "Hook de memoria murciana (<=95 car.). 2 párrafos claros que inviten a recordar y comentar "
        "con una pregunta abierta al final. PROHIBIDO incluir enlaces externos en `copy_cuerpo` "
        "y PROHIBIDO repetir `hook` o CTA ARCHIVO dentro de `copy_cuerpo`."
    ),
    Plataforma.YOUTUBE_SHORTS: (
        "Hook directo de búsqueda (<=90 car.) + narración documental ágil con ritmo claro "
        "y descripción SEO breve que invite a suscribirse para ver los documentales largos."
    ),
    Plataforma.YOUTUBE_LONG: (
        "Tono de documental histórico riguroso estructurado por bloques cronológicos con "
        "entidades locales exactas (cofradía, año, templo, archivo) y llamada a suscribirse."
    ),
    Plataforma.TIKTOK: (
        "Hook visual directo para 0-1,5s (<=50 car., puede ir en mayúsculas) + narración "
        "directa y envolvente con enfoque de serie documental (sin relleno ni exageración)."
    ),
    Plataforma.THREADS: (
        "Hilo ágil y conversacional (<=460 car. por bloque) con pregunta patrimonial abierta "
        "para fomentar respuestas y debate respetuoso."
    ),
    Plataforma.X: (
        "Hilo conciso y documental (<=260 car. por bloque) estrictamente fiel a la fuente."
    ),
    Plataforma.INSTAGRAM: (
        "Voz sobria, precisa y cercana de archivo histórico de Murcia capital."
    ),
}

# =============================================================================
# 2. MODELOS DE DATOS INMUTABLES (TIPADO ESTRICTO)
# =============================================================================


@dataclass(frozen=True, slots=True)
class InfoLiturgica:
    """Resultado de la calculadora litúrgica Computus para un documento."""

    texto_prompt: str
    alerta_dura: str
    anio: int


@dataclass(frozen=True, slots=True)
class ResultadoFase1Paleografo:
    """Dossier literal extraído en Fase 1 (sin firma del articulista)."""

    ok: bool
    dossier: str
    fecha_impresa: str
    hechos_count: int
    citas_count: int
    firma_eliminada: bool
    motivo_error: str = ""


@dataclass(frozen=True, slots=True)
class DictamenRigorFuenteCerrada:
    """Veredicto fail-closed combinando reglas deterministas + Juez IA."""

    aprobado: bool
    nota_1_10: float
    estado: str
    motivo: str
    alertas: tuple[str, ...]
    terminos_vestimenta_inventados: tuple[str, ...]
    citas_no_verificadas: tuple[str, ...]
    es_fallback_sin_juez: bool = False


@dataclass(frozen=True, slots=True)
class ResultadoGuionEditorial:
    """Salida lista para render de vídeo (FB Reels, YT Shorts, TikTok)."""

    ok: bool
    titulo: str
    hook: str
    locucion: str
    laminas_txt: tuple[dict[str, object], ...]
    entidades_apoyo: tuple[tuple[str, str], ...]
    copy_cuerpo: str
    dossier_fase1: str
    lexico_condicional_activo: bool
    dictamen_juez: DictamenRigorFuenteCerrada
    motivo_rechazo: str = ""


@dataclass(frozen=True, slots=True)
class ResultadoCopyEditorial:
    """Salida lista para adaptación textual (FB Post, YT desc., TikTok, Threads, X)."""

    ok: bool
    titulo: str
    hook: str
    copy_cuerpo: str
    dossier_fase1: str
    lexico_condicional_activo: bool
    dictamen_juez: DictamenRigorFuenteCerrada
    motivo_rechazo: str = ""


# =============================================================================
# 3. UTILIDADES DE NORMALIZACIÓN, FIRMA, CITAS Y CALENDARIO LITÚRGICO
# =============================================================================


def limpiar_texto_ascii(texto: str) -> str:
    """Minúsculas sin tildes ni espacios dobles (equivalente a `limpiarTexto` en Code.gs)."""
    import unicodedata

    descompuesto = unicodedata.normalize("NFD", str(texto or ""))
    sin_tildes = "".join(ch for ch in descompuesto if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", sin_tildes).lower().strip()


def limpiar_espacios_unicode(texto: str) -> str:
    limpio = str(texto or "").replace("\u202f", " ").replace("\u00a0", " ")
    return re.sub(r"[ \t]{2,}", " ", limpio).strip()


def _patron_acentos_es(frase: str) -> str:
    esc = re.escape(frase)
    tabla = (
        ("a", "[aá]"),
        ("á", "[aá]"),
        ("e", "[eé]"),
        ("é", "[eé]"),
        ("i", "[ií]"),
        ("í", "[ií]"),
        ("o", "[oó]"),
        ("ó", "[oó]"),
        ("u", "[uúü]"),
        ("ú", "[uúü]"),
        ("ü", "[uúü]"),
        ("n", "[nñ]"),
        ("ñ", "[nñ]"),
    )
    out_chars: list[str] = []
    i = 0
    while i < len(esc):
        if esc[i] == "\\" and i + 1 < len(esc):
            out_chars.append(esc[i : i + 2])
            i += 2
            continue
        ch_low = esc[i].lower()
        reemplazo = ""
        for ori, pat in tabla:
            if ch_low == ori:
                reemplazo = pat
                break
        out_chars.append(reemplazo if reemplazo else esc[i])
        i += 1
    return re.sub(r"(?:\\\s|\s)+", r"\\s+", "".join(out_chars))


def limpiar_firma_en_dossier(texto: str) -> tuple[str, bool]:
    """Aísla y elimina la firma del articulista protegiendo artistas, cargos y lugares."""
    t = str(texto or "")
    t_norm_completo = limpiar_texto_ascii(t)
    firmas: list[str] = []

    def _es_persona_del_hecho(f_low: str) -> bool:
        f_esc = re.escape(f_low).replace(r"\ ", r"\s+")
        rx_ctx = re.compile(
            r"(?:obra\s+de|talla\s+de|tallad[oa]\s+por|esculpid[oa]\s+por|realizad[oa]\s+por|"
            r"atribuid[oa]\s+a|autor(?:\s+es)?|escultor|imaginero|pintor|orfebre|"
            r"bordad[oa]\s+por|grupo\s+de|imagen\s+de|trono\s+de|paso\s+de|retablo\s+de|"
            r"hermano\s+mayor|mayordomo|cabo\s+de\s+andas|presidente|director|dirigid[oa]\s+por|"
            r"con\s+musica\s+de|dono|regalo|presidio|oficio)\s+" + f_esc,
            re.I,
        )
        return rx_ctx.search(t_norm_completo) is not None

    def _registrar_firma(raw: str, es_explicita: bool) -> None:
        firma = re.sub(r"\([^)]*\)", "", str(raw or ""))
        firma = re.sub(r"[\[\]]", "", firma).strip().rstrip(".\"«»'").strip()
        f_low = limpiar_texto_ascii(firma)
        if not f_low or re.fullmatch(
            r"(?:ninguna|ninguno|no|n/a|sin firma|desconocida|desconocido|-)",
            f_low,
        ):
            return
        if len(firma) < 5 or _REGEX_FIRMA_PROTEGIDA.search(f_low):
            return
        if not es_explicita and _es_persona_del_hecho(f_low):
            return
        if firma not in firmas:
            firmas.append(firma)

    m_etq = re.search(r"FIRMA_ARTICULISTA_EXCLUIDA:\s*(.+)", t, re.I)
    t = re.sub(r"^\s*FIRMA_ARTICULISTA_EXCLUIDA:.*$", "", t, flags=re.I | re.M)
    if m_etq is not None and m_etq.group(1):
        for part in re.split(r"[,;|/]+", m_etq.group(1)):
            _registrar_firma(part, True)

    rx_pref = re.compile(
        r"(?:^|\n|[.!?][ \t]+)(?:fdo\.?|firma(?:do\s+por)?|autor|redactor|articulista|columnista)"
        r"\s*:?[ \t]*([A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,}(?:[ \t]+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,}){1,2})\.?[ \t]*(?=\n|$)",
        re.I,
    )
    for mp in rx_pref.finditer(t):
        _registrar_firma(mp.group(1), True)

    rx_cierre = re.compile(
        r"[.!?][ \t]+([A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,}(?:[ \t]+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,}){1,2})\.?[ \t]*(?=\n(?:===|---|$)|$)"
    )
    for mc in rx_cierre.finditer(t):
        _registrar_firma(mc.group(1), False)

    for firma in firmas:
        rx_del = re.compile(
            r"[ \t]*(?:(?:fdo\.?|firma(?:do\s+por)?|autor|redactor)\s*:?\s*)?"
            + _patron_acentos_es(firma)
            + r"\.?",
            re.I,
        )
        t = rx_del.sub("", t)

    t = re.sub(
        r"^\s*[-*]?\s*(?:autor|firma(?:do\s+por)?|redactor|articulista|columnista)\s*:.*$",
        "",
        t,
        flags=re.I | re.M,
    )
    t = re.sub(r"\|\s*(?:autor|firma)\s*:[^|\n]+", "", t, flags=re.I)
    t = re.sub(r"\s+([.,;:])", r"\1", t)
    t = re.sub(r",\s*\.", ".", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    return t, bool(firmas)


def calcular_semana_santa_anio(anio: int) -> dict[str, date | str] | None:
    """Algoritmo Computus idéntico a `calcularSemanaSantaAnio_` en Code.gs."""
    if anio < 1800 or anio > 2099:
        return None
    a = anio % 19
    b = anio // 100
    c = anio % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l_val = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_val) // 451
    mes = (h + l_val - 7 * m + 114) // 31
    dia = ((h + l_val - 7 * m + 114) % 31) + 1
    try:
        res = date(anio, mes, dia)
    except ValueError:
        return None
    ramos = res - timedelta(days=7)
    lunes = res - timedelta(days=6)
    miercoles = res - timedelta(days=4)
    viernes = res - timedelta(days=2)

    def _fmt(dt: date) -> str:
        return dt.strftime("%d/%m/%Y")

    tabla = (
        f"Domingo de Ramos={_fmt(ramos)}, Lunes Santo={_fmt(lunes)}, "
        f"Miércoles Santo={_fmt(miercoles)}, Viernes Santo={_fmt(viernes)}, "
        f"Resurrección={_fmt(res)}"
    )
    return {
        "domingo_ramos": ramos,
        "resurreccion": res,
        "texto_tabla": tabla,
    }


def evaluar_coherencia_liturgica(fecha_str: str, texto_eval: str) -> InfoLiturgica:
    """Detecta anacronismos temporales frente al calendario litúrgico real."""
    m = _REGEX_FECHA_DOC.search(str(fecha_str or ""))
    if m is None:
        return InfoLiturgica(texto_prompt="", alerta_dura="", anio=0)
    dia = int(m.group(1))
    mes = int(m.group(2))
    anio = int(m.group(3))
    try:
        f_doc = date(anio, mes, dia)
    except ValueError:
        return InfoLiturgica(texto_prompt="", alerta_dura="", anio=0)
    ss = calcular_semana_santa_anio(anio)
    if ss is None:
        return InfoLiturgica(texto_prompt="", alerta_dura="", anio=anio)
    ramos = ss["domingo_ramos"]
    resur = ss["resurreccion"]
    tabla = str(ss["texto_tabla"])
    if not isinstance(ramos, date) or not isinstance(resur, date):
        return InfoLiturgica(texto_prompt="", alerta_dura="", anio=anio)

    f_fmt = f_doc.strftime("%d/%m/%Y")
    alerta = ""
    t_low = limpiar_texto_ascii(texto_eval)
    if f_doc < ramos:
        dias = (ramos - f_doc).days
        estado = (
            f"EL EJEMPLAR ES {dias} DÍAS ANTERIOR AL DOMINGO DE RAMOS DE {anio} (CUARESMA). "
            f"NO puede narrar la procesión de {anio} como ya realizada."
        )
        if _REGEX_PASADO_PROCESION.search(t_low) and str(anio - 1) not in t_low:
            alerta = (
                f"INCOHERENCIA LITÚRGICA: El ejemplar es del {f_fmt} ({dias} días antes de Ramos de {anio}), "
                f"pero el texto narra la procesión en pasado como ya realizada."
            )
    elif f_doc <= resur:
        estado = f"EL EJEMPLAR ES DE SEMANA SANTA DE {anio} ({f_fmt})."
    else:
        estado = f"EL EJEMPLAR ES POSTERIOR A LA SEMANA SANTA DE {anio}."

    prompt_lit = (
        f"CALENDARIO LITÚRGICO REAL DE {anio}: {tabla}.\n"
        f"Fecha ejemplar: {f_fmt} -> {estado}"
    )
    return InfoLiturgica(texto_prompt=prompt_lit, alerta_dura=alerta, anio=anio)


def requiere_lexico_nazareno_murciano(texto_fuente: str) -> bool:
    """True SOLO si la fuente trata vestimenta, tronos o portadores (regla Code.gs)."""
    return _REGEX_TRIGGERS_BLOQUE_LEXICO.search(limpiar_texto_ascii(texto_fuente)) is not None


def bloque_lexico_condicional(texto_fuente: str) -> str:
    """Devuelve `LEXICO_MURCIANO_POSITIVO` únicamente cuando corresponde a la fuente."""
    if not requiere_lexico_nazareno_murciano(texto_fuente):
        return ""
    permitidos = [
        etq
        for etq, rx_src, _ in _FAMILIAS_LEXICO_CONDICIONAL
        if rx_src.search(str(texto_fuente or "")) is not None
    ]
    if not permitidos:
        return LEXICO_MURCIANO_POSITIVO
    return (
        f"{LEXICO_MURCIANO_POSITIVO}\n"
        f"- Términos de vestimenta/portadores AUTORIZADOS por constar en esta fuente: {', '.join(permitidos)}.\n"
        "- PROHIBIDO introducir cualquier otro término nazareno que no conste en la lista anterior."
    )


def detectar_lexico_vestimenta_inventado(texto_generado: str, texto_fuente: str) -> list[str]:
    """Candado determinista por familias léxicas: atrapa alucinaciones tipo 'estante'/'enaguas'."""
    src = str(texto_fuente or "")
    gen = str(texto_generado or "")
    inventados: list[str] = []
    for etiqueta, rx_fuente, rx_generado in _FAMILIAS_LEXICO_CONDICIONAL:
        if rx_generado.search(gen) is not None and rx_fuente.search(src) is None:
            inventados.append(etiqueta)
    return inventados


def verificar_citas_literales(texto_generado: str, texto_fuente: str) -> tuple[list[str], list[str]]:
    """Separa citas `«...»` verificadas vs. no halladas en la fuente (tolerancia 85% OCR)."""
    src_norm = re.sub(r"[^a-z0-9\s]", " ", limpiar_texto_ascii(texto_fuente))
    src_norm = re.sub(r"\s+", " ", src_norm).strip()
    if not src_norm:
        return [], []
    ok_list: list[str] = []
    bad_list: list[str] = []
    for m in _REGEX_CITA_LATINA.finditer(str(texto_generado or "")):
        raw = m.group(1).strip()
        c_norm = re.sub(r"[^a-z0-9\s]", " ", limpiar_texto_ascii(raw))
        c_norm = re.sub(r"\s+", " ", c_norm).strip()
        if len(c_norm) < 8:
            continue
        if c_norm in src_norm:
            ok_list.append(f"«{raw}»")
            continue
        toks = [w for w in c_norm.split() if len(w) >= 4]
        if len(toks) >= 3:
            hits = sum(1 for w in toks if w in src_norm)
            if (hits / float(len(toks))) >= 0.85:
                ok_list.append(f"«{raw}»")
                continue
        bad_list.append(f"«{raw}»")
    return ok_list, bad_list


def tiene_meta_slop(texto: str) -> bool:
    return _REGEX_META_SLOP.search(limpiar_texto_ascii(texto)) is not None


def tiene_contexto_articulista(texto: str) -> bool:
    return _REGEX_ARTICULISTA.search(limpiar_texto_ascii(texto)) is not None


def hay_texto_duplicado(texto: str) -> bool:
    parrafos = [
        re.sub(r"\s+", " ", p).strip().lower()
        for p in str(texto or "").splitlines()
        if len(p.strip()) >= 28
    ]
    if len(parrafos) != len(set(parrafos)):
        return True
    return len(_REGEX_CTA_DUPLICADA.findall(str(texto or ""))) > 1


def depurar_vocabulario_murciano_condicional(texto: str, texto_fuente_ref: str) -> str:
    """Corrige términos foráneos SOLO si están fuera de citas `«...»` verificadas.

    Nunca añade prendas ni términos de portadores nuevos cuando la fuente no los trata.
    """
    t = str(texto or "").strip()
    if not t:
        return t
    ref_low = limpiar_texto_ascii(texto_fuente_ref)
    partes = re.split(r"(«[^»]+»)", t)
    for idx, seg in enumerate(partes):
        if seg.startswith("«") and seg.endswith("»") and ref_low:
            frag = limpiar_texto_ascii(seg[1:-1])[:20]
            if len(frag) >= 6 and frag in ref_low:
                continue
        if not (seg.startswith("«") and seg.endswith("»")):
            s = seg
            for rx_pat, rep in _REEMPLAZOS_MURCIANOS:
                s = rx_pat.sub(rep, s)
            partes[idx] = s
    limpio = "".join(partes)

    # Invocación opcional a `anti_slop_es` solo si está disponible en el entorno.
    if importlib.util.find_spec("anti_slop_es") is not None:
        try:
            as_mod = importlib.import_module("anti_slop_es")
            fn_clean = getattr(as_mod, "limpiar_tics_seguros_es", None)
            if callable(fn_clean):
                limpio = str(fn_clean(limpio, depurar_murcia=False))
        except Exception as exc_as:
            print(f"   [MotorEditorial anti_slop_es] Omitido: {redactar_secretos(str(exc_as))[:80]}")
    return limpio


def _obtener_alertas_anti_slop_opcional(texto: str, contexto: str) -> tuple[int, list[str]]:
    if importlib.util.find_spec("anti_slop_es") is None:
        return 80, []
    try:
        as_mod = importlib.import_module("anti_slop_es")
        fn_aud = getattr(as_mod, "auditar_texto_es", None)
        if not callable(fn_aud):
            return 80, []
        res: object = fn_aud(texto, contexto=contexto)
        if not isinstance(res, dict):
            return 80, []
        raw_sc = res.get("score")
        score = int(round(float(raw_sc))) if isinstance(raw_sc, (int, float)) and not isinstance(raw_sc, bool) else 80
        alertas: list[str] = []
        if score < 65:
            alertas.append(f"anti_slop_es detectó tono artificial ({score}/100).")
        return score, alertas
    except Exception:
        return 80, []


def _comprobar_foraneos_fuera_de_citas(texto_generado: str, texto_fuente_ref: str) -> list[str]:
    ref_low = limpiar_texto_ascii(texto_fuente_ref)
    hallados: list[str] = []
    for seg in re.split(r"(«[^»]+»)", str(texto_generado or "")):
        if seg.startswith("«") and seg.endswith("»") and ref_low:
            frag = limpiar_texto_ascii(seg[1:-1])[:20]
            if len(frag) >= 6 and frag in ref_low:
                continue
        for m in _REGEX_FORANEOS_PROHIBIDOS.finditer(seg):
            tok = m.group(0).lower()
            if tok not in hallados:
                hallados.append(tok)
    return hallados


def _resolver_router(router: LLMRouterProtocol | None) -> LLMRouterProtocol | None:
    if router is not None:
        return router
    return crear_router_ia_comite()


def _limpiar_dict_laminas(raw_laminas: object) -> tuple[dict[str, object], ...]:
    if not isinstance(raw_laminas, list):
        return ()
    salida: list[dict[str, object]] = []
    for idx, item in enumerate(raw_laminas[:4]):
        if not isinstance(item, dict):
            continue
        tit = limpiar_espacios_unicode(str(item.get("titulo") or ""))[:90]
        cpo = limpiar_espacios_unicode(str(item.get("cuerpo") or ""))[:420]
        if not tit and not cpo:
            continue
        raw_num = item.get("numero")
        num = int(raw_num) if isinstance(raw_num, int) and not isinstance(raw_num, bool) else (idx + 1)
        salida.append({"numero": num, "titulo": tit, "cuerpo": cpo})
    return tuple(salida)


def _limpiar_entidades_apoyo(raw_ents: object) -> tuple[tuple[str, str], ...]:
    if not isinstance(raw_ents, list):
        return ()
    salida: list[tuple[str, str]] = []
    for item in raw_ents[:3]:
        if isinstance(item, dict):
            ent = limpiar_espacios_unicode(str(item.get("entidad") or ""))[:80]
            q = limpiar_espacios_unicode(str(item.get("query") or ""))[:100]
            if ent:
                salida.append((ent, q or f"{ent} Murcia"))
    return tuple(salida)


# =============================================================================
# 4. FASE 1: PALEÓGRAFO LITERAL DE FUENTE CERRADA
# =============================================================================


def extraer_dossier_paleografo(
    *,
    titulo: str,
    cofradia_o_tema: str,
    fecha_doc: str,
    fuente_documental: str,
    texto_fuente: str,
    llm_router: LLMRouterProtocol | None = None,
) -> ResultadoFase1Paleografo:
    """Ejecuta la Fase 1 Paleógrafo sobre texto documental en fuente cerrada."""
    crudo = str(texto_fuente or "").strip()
    if len(crudo) < 40:
        return ResultadoFase1Paleografo(
            ok=False,
            dossier="",
            fecha_impresa=fecha_doc,
            hechos_count=0,
            citas_count=0,
            firma_eliminada=False,
            motivo_error="Texto fuente demasiado corto para Fase 1 Paleógrafo.",
        )

    texto_sin_firma, firma_prev = limpiar_firma_en_dossier(crudo)
    router = _resolver_router(llm_router)
    if router is None:
        return ResultadoFase1Paleografo(
            ok=False,
            dossier="",
            fecha_impresa=fecha_doc,
            hechos_count=0,
            citas_count=0,
            firma_eliminada=firma_prev,
            motivo_error="FAIL-CLOSED: sin router IA para ejecutar Fase 1 Paleógrafo.",
        )

    prompt_sis = (
        "Eres el Paleógrafo Mayor y Archivero Jefe de 'Las Correlativas Murcianas' (Murcia capital).\n"
        "TU MISIÓN: Extraer EXCLUSIVAMENTE los hechos literales del texto fuente para redactores posteriores.\n"
        "REGLAS INQUEBRANTABLES:\n"
        "1. CERO INVENCIÓN Y CERO CONOCIMIENTO EXTERNO: copia únicamente lo que dice el texto.\n"
        "2. SEPARACIÓN DE MUNICIPIOS: no mezcles Cartagena, Lorca, Cieza u otras ciudades con Murcia capital.\n"
        "3. INVENTARIO NUMERADO: enumera cada dato concreto como [H1], [H2], [H3]... (fechas, cargos, "
        "lugares/templos, obras, itinerarios, cifras, incidentes y vestimenta SOLO si consta literalmente).\n"
        "4. CITAS LITERALES: extrae entre 2 y 8 citas textuales breves entre «comillas latinas» copiadas letra por letra.\n"
        "5. FIRMA DE ARTICULISTA: si aparece firma de periodista/firmante, ponla SOLO en `firma_articulista_excluida` "
        "y jamás dentro de `hechos`, `citas_literales` ni `resumen_literal`.\n"
        "6. CERO INTERPRETACIÓN: no opines sobre el tono, estilo ni importancia histórica."
    )
    prompt_usr = construir_prompt_fuente_cerrada(
        "Construye el dossier literal en fuente cerrada.",
        [
            (
                "METADATA_DOC",
                json.dumps(
                    {
                        "titulo": titulo,
                        "cofradia_o_tema": cofradia_o_tema,
                        "fecha_doc": fecha_doc,
                        "fuente": fuente_documental,
                    },
                    ensure_ascii=False,
                ),
                800,
            ),
            ("TEXTO_ORIGINAL", texto_sin_firma, 12000),
        ],
        (
            'SOLO JSON: {"fecha_impresa":"DD/MM/AAAA o texto exacto","tiempo_verbal":"pasado|futuro|ensayo",'
            '"cofradias_y_municipios":"...","firma_articulista_excluida":"NINGUNA",'
            '"hechos":["[H1] ...","[H2] ..."],"citas_literales":["«...»"],'
            '"vestimenta_o_portadores_literales":"NINGUNA o cita exacta",'
            '"resumen_literal":"..."}'
        ),
    )

    try:
        res = router.generar_json(prompt_sis, prompt_usr, tarea="general", max_tokens=2000)
    except RuntimeError as exc:
        return ResultadoFase1Paleografo(
            ok=False,
            dossier="",
            fecha_impresa=fecha_doc,
            hechos_count=0,
            citas_count=0,
            firma_eliminada=firma_prev,
            motivo_error=f"FAIL-CLOSED: error en Fase 1 Paleógrafo: {redactar_secretos(str(exc))[:160]}",
        )

    raw_hechos = res.get("hechos")
    hechos: list[str] = []
    if isinstance(raw_hechos, list):
        for idx, h in enumerate(raw_hechos[:24]):
            ht = limpiar_espacios_unicode(str(h))
            if not ht:
                continue
            if not _REGEX_HECHO_NUMERADO.search(ht):
                ht = f"[H{idx + 1}] {ht}"
            hechos.append(ht)

    if not hechos:
        return ResultadoFase1Paleografo(
            ok=False,
            dossier="",
            fecha_impresa=fecha_doc,
            hechos_count=0,
            citas_count=0,
            firma_eliminada=firma_prev,
            motivo_error="FAIL-CLOSED: Fase 1 no extrajo hechos numerados [H1..Hn].",
        )

    raw_citas = res.get("citas_literales")
    citas_cand = (
        "\n".join(str(c) for c in raw_citas[:10])
        if isinstance(raw_citas, list)
        else ""
    )
    citas_ok, _ = verificar_citas_literales(citas_cand, texto_sin_firma)

    fecha_imp = limpiar_espacios_unicode(str(res.get("fecha_impresa") or fecha_doc))
    tiempo_v = limpiar_espacios_unicode(str(res.get("tiempo_verbal") or ""))
    cofs_mun = limpiar_espacios_unicode(str(res.get("cofradias_y_municipios") or cofradia_o_tema))
    firma_exc = limpiar_espacios_unicode(str(res.get("firma_articulista_excluida") or "NINGUNA"))
    vest_lit = limpiar_espacios_unicode(str(res.get("vestimenta_o_portadores_literales") or "NINGUNA"))
    resumen_lit = limpiar_espacios_unicode(str(res.get("resumen_literal") or ""))

    dossier_bruto = "\n".join(
        [
            f"FECHA_IMPRESA: {fecha_imp}",
            f"TIEMPO_VERBAL_DEL_TEXTO: {tiempo_v}",
            f"COFRADÍAS_Y_MUNICIPIOS: {cofs_mun}",
            f"FIRMA_ARTICULISTA_EXCLUIDA: {firma_exc}",
            f"VESTIMENTA_O_PORTADORES_LITERALES: {vest_lit}",
            "INVENTARIO DE HECHOS NUMERADOS:",
            "\n".join(f"- {h}" for h in hechos),
            "CITAS LITERALES VERIFICADAS « »:",
            " | ".join(citas_ok) if citas_ok else "NINGUNA",
            f"RESUMEN LITERAL: {resumen_lit}",
        ]
    )
    dossier_limpio, firma_f1 = limpiar_firma_en_dossier(dossier_bruto)
    return ResultadoFase1Paleografo(
        ok=True,
        dossier=dossier_limpio,
        fecha_impresa=fecha_imp,
        hechos_count=len(hechos),
        citas_count=len(citas_ok),
        firma_eliminada=(firma_prev or firma_f1),
    )


# =============================================================================
# 5. AUDITORÍA DETERMINISTA + JUEZ VERIFICADOR (ESTRICTO FAIL-CLOSED)
# =============================================================================


def evaluar_reglas_deterministas(
    texto_generado: str,
    texto_fuente: str,
    *,
    fecha_doc: str = "",
    contexto: str = "reel",
    plataforma: Plataforma = Plataforma.FACEBOOK,
) -> tuple[list[str], list[str], list[str]]:
    """Aplica todas las barreras duras sin depender de la IA."""
    alertas: list[str] = []
    txt = str(texto_generado or "").strip()

    if not txt:
        return ["Texto generado vacío."], [], []

    vest_inv = detectar_lexico_vestimenta_inventado(txt, texto_fuente)
    if vest_inv:
        alertas.append(
            "Léxico nazareno/vestimenta AUSENTE en la fuente: " + ", ".join(vest_inv)
        )

    _, citas_bad = verificar_citas_literales(txt, texto_fuente)
    if citas_bad:
        alertas.append("Citas «...» no verificadas en la fuente: " + ", ".join(citas_bad[:3]))

    foraneos = _comprobar_foraneos_fuera_de_citas(txt, texto_fuente)
    if foraneos:
        alertas.append("Términos ajenos a Murcia capital: " + ", ".join(foraneos[:5]))

    if _REGEX_ABSURDOS_MATERIALES.search(txt):
        alertas.append("Absurdo material detectado (textil vs. madera/persona).")

    if tiene_meta_slop(txt):
        alertas.append("Meta-discurso/slop editorial prohibido detectado.")

    if tiene_contexto_articulista(txt):
        alertas.append("Mención o contexto prohibido sobre articulista/firmante.")

    if _REGEX_OCR_SOSPECHOSO.search(txt):
        alertas.append("Artefacto/error OCR sospechoso sin limpiar.")

    if hay_texto_duplicado(txt):
        alertas.append("Párrafo o CTA duplicada.")

    for pat in _REGEX_SLOP_ES:
        if pat.search(txt):
            alertas.append(f"Muletilla/plantilla robótica prohibida: {pat.pattern}")

    lit = evaluar_coherencia_liturgica(fecha_doc, txt)
    if lit.alerta_dura:
        alertas.append(lit.alerta_dura)

    if plataforma == Plataforma.FACEBOOK and re.search(r"https?://", txt, re.I):
        alertas.append("Enlace externo detectado en el cuerpo de Facebook (debe ir en primer comentario).")

    sc_as, al_as = _obtener_alertas_anti_slop_opcional(txt, contexto=contexto)
    if sc_as < 65:
        alertas.extend(al_as)

    return alertas, vest_inv, citas_bad


def auditar_texto_fuente_cerrada(
    texto_generado: str,
    dossier_fase1: str,
    texto_fuente_crudo: str,
    *,
    plataforma: Plataforma,
    fecha_doc: str = "",
    nota_minima: float = 7.5,
    llm_router: LLMRouterProtocol | None = None,
    memoria_editorial_prompt: str = "",
) -> DictamenRigorFuenteCerrada:
    """Juez Verificador de Fuente Cerrada estrictamente FAIL-CLOSED."""
    fuente_completa = f"{dossier_fase1}\n\n{texto_fuente_crudo}".strip()
    alertas_det, vest_inv, citas_bad = evaluar_reglas_deterministas(
        texto_generado,
        fuente_completa,
        fecha_doc=fecha_doc,
        contexto=plataforma.value,
        plataforma=plataforma,
    )
    if alertas_det:
        return DictamenRigorFuenteCerrada(
            aprobado=False,
            nota_1_10=max(0.0, round(6.0 - 0.8 * len(alertas_det), 2)),
            estado="RECHAZADO_DETERMINISTA",
            motivo=" | ".join(alertas_det[:5]),
            alertas=tuple(alertas_det),
            terminos_vestimenta_inventados=tuple(vest_inv),
            citas_no_verificadas=tuple(citas_bad),
        )

    router = _resolver_router(llm_router)
    if router is None:
        return DictamenRigorFuenteCerrada(
            aprobado=False,
            nota_1_10=0.0,
            estado="RECHAZADO_SIN_JUEZ",
            motivo="FAIL-CLOSED: sin Juez Verificador IA disponible.",
            alertas=("Sin Juez Verificador IA disponible.",),
            terminos_vestimenta_inventados=(),
            citas_no_verificadas=(),
            es_fallback_sin_juez=True,
        )

    lit = evaluar_coherencia_liturgica(fecha_doc, texto_generado)
    prompt_sis = (
        "Eres el Juez Verificador Supremo de Fuente Cerrada de 'Las Correlativas Murcianas' "
        f"(plataforma: {plataforma.value.upper()}).\n"
        "Compara CADA afirmación, nombre, cargo, iglesia, calle, cifra, fecha, prenda/vestimenta "
        "y cita « » del BORRADOR frente a la FUENTE CERRADA (dossier + original).\n"
        "RECHAZA (`aprobado=false`) si detectas cualquiera de estos fallos:\n"
        "1. Cualquier dato, lugar, cargo, prenda o palabra de vestimenta/portadores inventado o ausente en la fuente.\n"
        "2. Mezcla de municipios distintos (Cartagena, Lorca, etc.) o atribución a otra cofradía.\n"
        "3. Mención o firma de periodista/articulista/columnista.\n"
        "4. Anacronismo temporal o litúrgico.\n"
        "5. Tono robótico, meta-discurso o cliché.\n"
        "No penalices ganchos fieles a la fuente ni preguntas abiertas al lector al final."
    )
    bloques: list[tuple[str, str, int]] = [
        ("DOSSIER_FASE1", dossier_fase1, 6000),
        ("FUENTE_ORIGINAL", texto_fuente_crudo, 6000),
        ("BORRADOR_A_VERIFICAR", texto_generado, 3200),
    ]
    if lit.texto_prompt:
        bloques.append(("CALENDARIO_LITURGICO", lit.texto_prompt, 500))
    if memoria_editorial_prompt.strip():
        bloques.append(("MEMORIA_EDITOR", memoria_editorial_prompt, 1200))

    prompt_usr = construir_prompt_fuente_cerrada(
        "Emite dictamen estricto en fuente cerrada.",
        bloques,
        'SOLO JSON: {"aprobado":true,"nota_1_10":8.5,"fallos":[],"resumen":"..."}',
    )
    try:
        ver = router.generar_json(prompt_sis, prompt_usr, tarea="auditar", max_tokens=700)
    except RuntimeError as exc:
        return DictamenRigorFuenteCerrada(
            aprobado=False,
            nota_1_10=0.0,
            estado="RECHAZADO_ERROR_JUEZ",
            motivo=f"FAIL-CLOSED: Juez Verificador sin respuesta: {redactar_secretos(str(exc))[:140]}",
            alertas=("Error ejecutando Juez Verificador IA.",),
            terminos_vestimenta_inventados=(),
            citas_no_verificadas=(),
            es_fallback_sin_juez=True,
        )

    raw_nota = ver.get("nota_1_10")
    nota = float(raw_nota) if isinstance(raw_nota, (int, float)) and not isinstance(raw_nota, bool) else 0.0
    nota = round(max(0.0, min(10.0, nota)), 2)
    raw_fallos = ver.get("fallos")
    fallos_juez = [str(x).strip() for x in raw_fallos if str(x).strip()] if isinstance(raw_fallos, list) else []
    resumen = limpiar_espacios_unicode(str(ver.get("resumen") or ""))[:280]
    aprobado = bool(ver.get("aprobado", False)) and (nota >= nota_minima) and (len(fallos_juez) == 0)
    estado = "VERIFICADO_OK" if aprobado else "RECHAZADO_JUEZ"
    motivo = (
        resumen or "Verificado en fuente cerrada."
        if aprobado
        else (" | ".join(fallos_juez[:4]) or resumen or f"Nota juez {nota}/10 < {nota_minima}")
    )
    return DictamenRigorFuenteCerrada(
        aprobado=aprobado,
        nota_1_10=nota,
        estado=estado,
        motivo=motivo,
        alertas=tuple(fallos_juez),
        terminos_vestimenta_inventados=(),
        citas_no_verificadas=(),
    )


# =============================================================================
# 6. FASE 2: REDACTORES COMPARTIDOS (REEL/VÍDEO Y COPY) CON REINTENTO ÚNICO
# =============================================================================


def _extraer_fecha_real(dossier: str, fecha_doc: str) -> str:
    m = _REGEX_FECHA_IMPRESA.search(dossier)
    if m is not None:
        return m.group(1)
    return fecha_doc


def redactar_guion_reel_fuente_cerrada(
    *,
    plataforma: Plataforma,
    titulo: str,
    cofradia_o_tema: str,
    fecha_doc: str,
    fuente_documental: str,
    texto_fuente: str,
    palabras_min: int = 70,
    palabras_max: int = 115,
    notas_editor: str = "",
    feedback_plataforma: str = "",
    tendencias_vistas: str = "",
    memoria_editorial_prompt: str = "",
    nota_minima_juez: float = 7.5,
    llm_router: LLMRouterProtocol | None = None,
) -> ResultadoGuionEditorial:
    """Tubería completa para vídeo: Paleógrafo -> Redactor condicional -> Juez fail-closed."""
    router = _resolver_router(llm_router)
    dict_fail_empty = DictamenRigorFuenteCerrada(
        aprobado=False,
        nota_1_10=0.0,
        estado="RECHAZADO_FASE1",
        motivo="Pipeline detenido en Fase 1.",
        alertas=(),
        terminos_vestimenta_inventados=(),
        citas_no_verificadas=(),
    )
    if router is None:
        return ResultadoGuionEditorial(
            ok=False,
            titulo="",
            hook="",
            locucion="",
            laminas_txt=(),
            entidades_apoyo=(),
            copy_cuerpo="",
            dossier_fase1="",
            lexico_condicional_activo=False,
            dictamen_juez=dict_fail_empty,
            motivo_rechazo="FAIL-CLOSED: IA de redacción no disponible.",
        )

    f1 = extraer_dossier_paleografo(
        titulo=titulo,
        cofradia_o_tema=cofradia_o_tema,
        fecha_doc=fecha_doc,
        fuente_documental=fuente_documental,
        texto_fuente=texto_fuente,
        llm_router=router,
    )
    if not f1.ok:
        return ResultadoGuionEditorial(
            ok=False,
            titulo="",
            hook="",
            locucion="",
            laminas_txt=(),
            entidades_apoyo=(),
            copy_cuerpo="",
            dossier_fase1="",
            lexico_condicional_activo=False,
            dictamen_juez=DictamenRigorFuenteCerrada(
                aprobado=False,
                nota_1_10=0.0,
                estado="RECHAZADO_FASE1",
                motivo=f1.motivo_error,
                alertas=(f1.motivo_error,),
                terminos_vestimenta_inventados=(),
                citas_no_verificadas=(),
            ),
            motivo_rechazo=f1.motivo_error,
        )

    fecha_real = _extraer_fecha_real(f1.dossier, fecha_doc)
    lit = evaluar_coherencia_liturgica(fecha_real, "")
    lex_bloque = bloque_lexico_condicional(f1.dossier + "\n" + texto_fuente)
    lex_activo = bool(lex_bloque)
    guia = _GUIA_RED_ESTILO.get(plataforma, _GUIA_RED_ESTILO[Plataforma.FACEBOOK])

    instruccion_correccion = ""
    ultimo_dictamen = dict_fail_empty
    for _intento in range(2):
        bloques: list[tuple[str, str, int]] = [
            ("DOSSIER_PALEOGRAFO_VERIFICADO", f1.dossier, 6500),
            ("TEXTO_ORIGINAL_RESPALDO", texto_fuente, 3200),
        ]
        if lit.texto_prompt:
            bloques.append(("CALENDARIO_LITURGICO", lit.texto_prompt, 500))
        if notas_editor.strip():
            bloques.append(("NOTAS_EDITOR", notas_editor, 500))
        if feedback_plataforma.strip():
            bloques.append(("FEEDBACK_PLATAFORMA", feedback_plataforma, 800))
        if tendencias_vistas.strip():
            bloques.append(("TENDENCIAS_ESTRUCTURALES", tendencias_vistas, 800))
        if memoria_editorial_prompt.strip():
            bloques.append(("MEMORIA_EDITOR_ESTILO", memoria_editorial_prompt, 1200))
        if instruccion_correccion:
            bloques.append(("FALLOS_A_CORREGIR", instruccion_correccion, 800))

        partes_sis = [
            f"Eres el Guionista Documentalista de 'Las Correlativas Murcianas' para {plataforma.value.upper()}.",
            f"VOZ Y FORMATO: {guia}",
            lex_bloque if lex_bloque else (
                "AVISO CRÍTICO: Esta fuente NO trata vestimenta ni portadores. "
                "PROHIBIDO usar palabras como 'estante', 'cabo de andas', 'capuz', 'enaguas', 'sená', "
                "'cíngulo', 'esparteñas', 'medias de repizco', 'burlas' o 'tarima'."
            ),
            "REGLAS INQUEBRANTABLES:",
            "1. CERO INVENCIÓN: cada dato, cargo, templo, calle, fecha, cifra o cita « » debe figurar literalmente en DOSSIER_PALEOGRAFO_VERIFICADO.",
            "2. CERO ARTICULISTA / CERO METADISCURSO: no nombres al firmante/periodista ni comentes el tono del texto.",
            f"3. `locucion`: {palabras_min}-{palabras_max} palabras fluidas y naturales para locución en voz alta.",
            "4. `laminas_txt`: 2-3 bloques {'numero':1,'titulo':'...','cuerpo':'...'} fieles al dossier.",
            "5. `entidades_apoyo`: hasta 3 elementos concretos de Murcia citados literalmente [{'entidad':'...','query':'... Murcia'}].",
            "6. `copy_cuerpo`: sin enlaces externos si es Facebook, sin repetir `hook` ni CTA ARCHIVO.",
        ]
        prompt_sis = "\n".join(partes_sis)
        prompt_usr = construir_prompt_fuente_cerrada(
            "Redacta el guion documental y copy en fuente cerrada.",
            bloques,
            (
                'SOLO JSON: {"titulo":"...","hook":"...","locucion":"...",'
                '"laminas_txt":[{"numero":1,"titulo":"...","cuerpo":"..."}],'
                '"entidades_apoyo":[{"entidad":"...","query":"... Murcia"}],'
                '"copy_cuerpo":"..."}'
            ),
        )
        try:
            res = router.generar_json(prompt_sis, prompt_usr, tarea="general", max_tokens=2200)
        except RuntimeError as exc:
            motivo_ia = f"FAIL-CLOSED: IA redactora sin respuesta: {redactar_secretos(str(exc))[:140]}"
            return ResultadoGuionEditorial(
                ok=False,
                titulo="",
                hook="",
                locucion="",
                laminas_txt=(),
                entidades_apoyo=(),
                copy_cuerpo="",
                dossier_fase1=f1.dossier,
                lexico_condicional_activo=lex_activo,
                dictamen_juez=DictamenRigorFuenteCerrada(
                    aprobado=False,
                    nota_1_10=0.0,
                    estado="RECHAZADO_IA",
                    motivo=motivo_ia,
                    alertas=(motivo_ia,),
                    terminos_vestimenta_inventados=(),
                    citas_no_verificadas=(),
                ),
                motivo_rechazo=motivo_ia,
            )

        fuente_ref = f"{f1.dossier}\n\n{texto_fuente}"
        tit_out = depurar_vocabulario_murciano_condicional(
            limpiar_espacios_unicode(str(res.get("titulo") or titulo))[:120],
            fuente_ref,
        )
        hook_out = depurar_vocabulario_murciano_condicional(
            limpiar_espacios_unicode(str(res.get("hook") or ""))[:110],
            fuente_ref,
        )
        loc_out = depurar_vocabulario_murciano_condicional(
            limpiar_espacios_unicode(str(res.get("locucion") or "")),
            fuente_ref,
        )
        copy_out = depurar_vocabulario_murciano_condicional(
            limpiar_espacios_unicode(str(res.get("copy_cuerpo") or "")),
            fuente_ref,
        )
        laminas_raw = _limpiar_dict_laminas(res.get("laminas_txt"))
        laminas_out = tuple(
            {
                "numero": lam["numero"],
                "titulo": depurar_vocabulario_murciano_condicional(str(lam["titulo"]), fuente_ref),
                "cuerpo": depurar_vocabulario_murciano_condicional(str(lam["cuerpo"]), fuente_ref),
            }
            for lam in laminas_raw
        )
        ents_out = _limpiar_entidades_apoyo(res.get("entidades_apoyo"))

        n_pal = len(loc_out.split())
        if n_pal < max(30, palabras_min - 25) or n_pal > palabras_max + 30:
            instruccion_correccion = f"Ajusta la duración de `locucion` a {palabras_min}-{palabras_max} palabras (actual: {n_pal})."
            ultimo_dictamen = DictamenRigorFuenteCerrada(
                aprobado=False,
                nota_1_10=5.0,
                estado="RECHAZADO_LONGITUD",
                motivo=instruccion_correccion,
                alertas=(instruccion_correccion,),
                terminos_vestimenta_inventados=(),
                citas_no_verificadas=(),
            )
            continue

        bloque_auditar = "\n".join(
            [
                f"TÍTULO: {tit_out}",
                f"HOOK: {hook_out}",
                f"LOCUCIÓN: {loc_out}",
                f"COPY: {copy_out}",
            ]
        )
        ultimo_dictamen = auditar_texto_fuente_cerrada(
            bloque_auditar,
            f1.dossier,
            texto_fuente,
            plataforma=plataforma,
            fecha_doc=fecha_real,
            nota_minima=nota_minima_juez,
            llm_router=router,
            memoria_editorial_prompt=memoria_editorial_prompt,
        )
        if ultimo_dictamen.aprobado:
            return ResultadoGuionEditorial(
                ok=True,
                titulo=tit_out,
                hook=hook_out,
                locucion=loc_out,
                laminas_txt=laminas_out,
                entidades_apoyo=ents_out,
                copy_cuerpo=copy_out,
                dossier_fase1=f1.dossier,
                lexico_condicional_activo=lex_activo,
                dictamen_juez=ultimo_dictamen,
            )
        if ultimo_dictamen.es_fallback_sin_juez:
            break
        instruccion_correccion = (
            "Tu borrador anterior fue RECHAZADO por el Juez de Fuente Cerrada. "
            f"Corrige obligatoriamente: {ultimo_dictamen.motivo}"
        )

    return ResultadoGuionEditorial(
        ok=False,
        titulo="",
        hook="",
        locucion="",
        laminas_txt=(),
        entidades_apoyo=(),
        copy_cuerpo="",
        dossier_fase1=f1.dossier,
        lexico_condicional_activo=lex_activo,
        dictamen_juez=ultimo_dictamen,
        motivo_rechazo=ultimo_dictamen.motivo,
    )


def redactar_copy_plataforma_fuente_cerrada(
    *,
    plataforma: Plataforma,
    titulo: str,
    cofradia_o_tema: str,
    fecha_doc: str,
    fuente_documental: str,
    texto_fuente: str,
    notas_editor: str = "",
    tendencias_vistas: str = "",
    memoria_editorial_prompt: str = "",
    nota_minima_juez: float = 7.0,
    llm_router: LLMRouterProtocol | None = None,
) -> ResultadoCopyEditorial:
    """Tubería completa para posts/descripciones: Paleógrafo -> Redactor -> Juez fail-closed."""
    router = _resolver_router(llm_router)
    dict_fail = DictamenRigorFuenteCerrada(
        aprobado=False,
        nota_1_10=0.0,
        estado="RECHAZADO_INICIO",
        motivo="Pipeline detenido antes de redactar.",
        alertas=(),
        terminos_vestimenta_inventados=(),
        citas_no_verificadas=(),
    )
    if router is None:
        return ResultadoCopyEditorial(
            ok=False,
            titulo="",
            hook="",
            copy_cuerpo="",
            dossier_fase1="",
            lexico_condicional_activo=False,
            dictamen_juez=dict_fail,
            motivo_rechazo="FAIL-CLOSED: IA no disponible para redactar en fuente cerrada.",
        )

    f1 = extraer_dossier_paleografo(
        titulo=titulo,
        cofradia_o_tema=cofradia_o_tema,
        fecha_doc=fecha_doc,
        fuente_documental=fuente_documental,
        texto_fuente=texto_fuente,
        llm_router=router,
    )
    if not f1.ok:
        return ResultadoCopyEditorial(
            ok=False,
            titulo="",
            hook="",
            copy_cuerpo="",
            dossier_fase1="",
            lexico_condicional_activo=False,
            dictamen_juez=DictamenRigorFuenteCerrada(
                aprobado=False,
                nota_1_10=0.0,
                estado="RECHAZADO_FASE1",
                motivo=f1.motivo_error,
                alertas=(f1.motivo_error,),
                terminos_vestimenta_inventados=(),
                citas_no_verificadas=(),
            ),
            motivo_rechazo=f1.motivo_error,
        )

    fecha_real = _extraer_fecha_real(f1.dossier, fecha_doc)
    lit = evaluar_coherencia_liturgica(fecha_real, "")
    lex_bloque = bloque_lexico_condicional(f1.dossier + "\n" + texto_fuente)
    lex_activo = bool(lex_bloque)
    guia = _GUIA_RED_ESTILO.get(plataforma, _GUIA_RED_ESTILO[Plataforma.FACEBOOK])

    instruccion_correccion = ""
    ultimo_dictamen = dict_fail
    for _intento in range(2):
        bloques: list[tuple[str, str, int]] = [
            ("DOSSIER_PALEOGRAFO_VERIFICADO", f1.dossier, 6000),
            ("TEXTO_ORIGINAL_RESPALDO", texto_fuente, 2800),
        ]
        if lit.texto_prompt:
            bloques.append(("CALENDARIO_LITURGICO", lit.texto_prompt, 500))
        if notas_editor.strip():
            bloques.append(("NOTAS_EDITOR", notas_editor, 500))
        if tendencias_vistas.strip():
            bloques.append(("TENDENCIAS_ESTRUCTURALES", tendencias_vistas, 700))
        if memoria_editorial_prompt.strip():
            bloques.append(("MEMORIA_EDITOR_ESTILO", memoria_editorial_prompt, 1200))
        if instruccion_correccion:
            bloques.append(("FALLOS_A_CORREGIR", instruccion_correccion, 800))

        prompt_sis = "\n".join(
            [
                f"Eres el Estratega Editorial de {plataforma.value.upper()} en @lascorrelativasmurcianas.",
                f"OBJETIVO: {guia}",
                lex_bloque if lex_bloque else (
                    "AVISO CRÍTICO: Esta fuente NO trata vestimenta ni portadores. "
                    "PROHIBIDO usar 'estante', 'cabo de andas', 'capuz', 'enaguas', 'sená', "
                    "'cíngulo', 'esparteñas', 'medias de repizco', 'burlas' o 'tarima'."
                ),
                "REGLA INQUEBRANTABLE: CERO INVENCIÓN. Usa SOLO datos de DOSSIER_PALEOGRAFO_VERIFICADO. "
                "NO menciones al periodista/firmante ni incluyas la CTA ARCHIVO dentro de `copy_cuerpo`.",
            ]
        )
        prompt_usr = construir_prompt_fuente_cerrada(
            "Redacta la adaptación en fuente cerrada.",
            bloques,
            'SOLO JSON: {"titulo":"...","hook":"...","copy_cuerpo":"..."}',
        )
        try:
            res = router.generar_json(prompt_sis, prompt_usr, tarea="general", max_tokens=1100)
        except RuntimeError as exc:
            motivo_ia = f"FAIL-CLOSED: IA redactora sin respuesta: {redactar_secretos(str(exc))[:140]}"
            return ResultadoCopyEditorial(
                ok=False,
                titulo="",
                hook="",
                copy_cuerpo="",
                dossier_fase1=f1.dossier,
                lexico_condicional_activo=lex_activo,
                dictamen_juez=DictamenRigorFuenteCerrada(
                    aprobado=False,
                    nota_1_10=0.0,
                    estado="RECHAZADO_IA",
                    motivo=motivo_ia,
                    alertas=(motivo_ia,),
                    terminos_vestimenta_inventados=(),
                    citas_no_verificadas=(),
                ),
                motivo_rechazo=motivo_ia,
            )

        fuente_ref = f"{f1.dossier}\n\n{texto_fuente}"
        tit_out = depurar_vocabulario_murciano_condicional(
            limpiar_espacios_unicode(str(res.get("titulo") or titulo))[:140],
            fuente_ref,
        )
        hook_out = depurar_vocabulario_murciano_condicional(
            limpiar_espacios_unicode(str(res.get("hook") or tit_out[:90]))[:120],
            fuente_ref,
        )
        copy_out = depurar_vocabulario_murciano_condicional(
            limpiar_espacios_unicode(str(res.get("copy_cuerpo") or "")),
            fuente_ref,
        )
        if not copy_out:
            instruccion_correccion = "`copy_cuerpo` no puede estar vacío."
            continue

        bloque_aud = f"TÍTULO: {tit_out}\nHOOK: {hook_out}\nCOPY: {copy_out}"
        ultimo_dictamen = auditar_texto_fuente_cerrada(
            bloque_aud,
            f1.dossier,
            texto_fuente,
            plataforma=plataforma,
            fecha_doc=fecha_real,
            nota_minima=nota_minima_juez,
            llm_router=router,
            memoria_editorial_prompt=memoria_editorial_prompt,
        )
        if ultimo_dictamen.aprobado:
            return ResultadoCopyEditorial(
                ok=True,
                titulo=tit_out,
                hook=hook_out,
                copy_cuerpo=copy_out,
                dossier_fase1=f1.dossier,
                lexico_condicional_activo=lex_activo,
                dictamen_juez=ultimo_dictamen,
            )
        if ultimo_dictamen.es_fallback_sin_juez:
            break
        instruccion_correccion = (
            "Tu borrador anterior fue RECHAZADO por el Juez de Fuente Cerrada. "
            f"Corrige obligatoriamente: {ultimo_dictamen.motivo}"
        )

    return ResultadoCopyEditorial(
        ok=False,
        titulo="",
        hook="",
        copy_cuerpo="",
        dossier_fase1=f1.dossier,
        lexico_condicional_activo=lex_activo,
        dictamen_juez=ultimo_dictamen,
        motivo_rechazo=ultimo_dictamen.motivo,
    )
