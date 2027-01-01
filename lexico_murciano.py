"""Validación y normalización reutilizable del léxico murciano y nazareno.

Se aplica al texto ANTES de gastar TTS y ANTES de la QA visual. No depende de
servicios externos ni de claves de IA: solo biblioteca estándar.

Reglas:
- Corrige términos ajenos a Murcia capital (costaleros, capataz, capirote...).
- Corrige variantes y erratas de términos canónicos (Salzillo, Semana Santa,
  devoción, cofradía, estante, cabo de andas...) comparando por clases de
  confusión ortográfica (b/v, c/s/z, g/j, r/l, m/n, h muda, ll/y) y permitiendo
  palabras partidas o unidas en términos de varias palabras.
- Respeta las citas literales entre «...» sin modificarlas.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_RE_TOKEN = re.compile(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+")
_RE_CITA = re.compile(r"(«[^»]+»)")
_MAPA_CONFUSION = str.maketrans(
    {
        "b": "b",
        "v": "b",
        "c": "s",
        "z": "s",
        "s": "s",
        "g": "j",
        "j": "j",
        "r": "l",
        "l": "l",
        "m": "n",
        "n": "n",
        "h": "",
    }
)


@dataclass(frozen=True, slots=True)
class HallazgoLexico:
    """Incidencia de léxico murciano encontrada en un texto."""

    tipo: str
    detectado: str
    correccion: str

    def mensaje(self) -> str:
        if self.tipo == "foraneo":
            return (
                f"término ajeno a Murcia capital '{self.detectado}' "
                f"(usar '{self.correccion}')"
            )
        return f"'{self.detectado}' debería escribirse '{self.correccion}'"


@dataclass(frozen=True, slots=True)
class _EntradaCanonica:
    texto: str
    propio: bool = False
    singular_s: bool = False


_ENTRADAS_CANONICAS: tuple[_EntradaCanonica, ...] = (
    # Nombres propios y advocaciones de Murcia capital
    _EntradaCanonica("Salzillo", propio=True, singular_s=True),
    _EntradaCanonica("Murcia", propio=True),
    _EntradaCanonica("Semana Santa", propio=True),
    _EntradaCanonica("Jesús Nazareno", propio=True),
    _EntradaCanonica("Francisco Salzillo", propio=True),
    _EntradaCanonica("San Antolín", propio=True),
    _EntradaCanonica("San Juan de Dios", propio=True),
    _EntradaCanonica("Cristo de la Salud", propio=True),
    _EntradaCanonica("Cristo del Rescate", propio=True),
    _EntradaCanonica("Cristo de la Esperanza", propio=True),
    _EntradaCanonica("Cristo de la Sangre", propio=True),
    _EntradaCanonica("Virgen de la Fuensanta", propio=True),
    _EntradaCanonica("Fuensanta", propio=True),
    _EntradaCanonica("Agonía", propio=True),
    _EntradaCanonica("Antolín", propio=True),
    _EntradaCanonica("Yacente", propio=True),
    _EntradaCanonica("Resucitado", propio=True),
    _EntradaCanonica("Sepulcro", propio=True),
    _EntradaCanonica("Servitas", propio=True),
    _EntradaCanonica("Coloraos", propio=True),
    _EntradaCanonica("Moraos", propio=True),
    # Léxico nazareno y editorial de Murcia
    _EntradaCanonica("nazareno"),
    _EntradaCanonica("cofradía"),
    _EntradaCanonica("cofradías"),
    _EntradaCanonica("archicofradía"),
    _EntradaCanonica("hermandad"),
    _EntradaCanonica("devoción"),
    _EntradaCanonica("procesión"),
    _EntradaCanonica("estante"),
    _EntradaCanonica("estantes"),
    _EntradaCanonica("cabo de andas"),
    _EntradaCanonica("capuz"),
    _EntradaCanonica("capuces"),
    _EntradaCanonica("mayordomo"),
    _EntradaCanonica("mayordomos"),
    _EntradaCanonica("trono"),
    _EntradaCanonica("tronos"),
    _EntradaCanonica("tarima"),
    _EntradaCanonica("cíngulo"),
    _EntradaCanonica("enaguas"),
    _EntradaCanonica("esparteñas"),
    _EntradaCanonica("burlas"),
    _EntradaCanonica("sená"),
    _EntradaCanonica("medias de repizco"),
)

_REGLAS_FORANEAS: tuple[tuple[re.Pattern[str], str], ...] = (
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


def _clave_confusion(texto: str) -> str:
    """Clave insensible a acentos, mayúsculas, separación y confusiones típicas."""
    sin_acentos = unicodedata.normalize("NFD", str(texto).lower())
    solo_letras = "".join(c for c in sin_acentos if unicodedata.category(c) != "Mn")
    solo_letras = re.sub(r"[^a-z]", "", solo_letras).replace("ll", "y")
    return solo_letras.translate(_MAPA_CONFUSION)


_POR_CLAVE: dict[str, _EntradaCanonica] = {}
for _entrada in _ENTRADAS_CANONICAS:
    _POR_CLAVE.setdefault(_clave_confusion(_entrada.texto), _entrada)
_MAX_PALABRAS_CANONICAS = max(len(e.texto.split()) for e in _ENTRADAS_CANONICAS)


def _solo_letras(texto: str) -> str:
    return "".join(c for c in texto if c.isalpha())


def _necesita_cambio(original: str, entrada: _EntradaCanonica) -> bool:
    superficie = re.sub(r"\s+", " ", original.strip())
    letras = _solo_letras(superficie)
    if not letras:
        return False
    if len(letras) > 1 and letras.isupper():
        return superficie.casefold() != entrada.texto.casefold()
    if entrada.propio:
        return superficie != entrada.texto
    return superficie.casefold() != entrada.texto.casefold()


def _ajustar_mayusculas(original: str, canonico: str) -> str:
    letras = _solo_letras(original)
    if len(letras) > 1 and letras.isupper():
        return canonico.upper()
    if canonico[:1].islower() and letras[:1].isupper():
        return canonico[0].upper() + canonico[1:]
    return canonico


def _buscar_coincidencias(segmento: str) -> list[tuple[int, int, str, _EntradaCanonica, int]]:
    tokens = list(_RE_TOKEN.finditer(segmento))
    salida: list[tuple[int, int, str, _EntradaCanonica, int]] = []
    i = 0
    while i < len(tokens):
        candidato: tuple[int, int, str, _EntradaCanonica, int] | None = None
        max_n = min(_MAX_PALABRAS_CANONICAS, len(tokens) - i)
        for n in range(max_n, 0, -1):
            t0, t1 = tokens[i], tokens[i + n - 1]
            if n > 1 and any(
                not re.fullmatch(r"\s+", segmento[tokens[k].end() : tokens[k + 1].start()])
                for k in range(i, i + n - 1)
            ):
                continue
            original = segmento[t0.start() : t1.end()]
            clave = _clave_confusion(original)
            entrada = _POR_CLAVE.get(clave)
            if entrada is None and n == 1 and len(clave) > 5 and clave.endswith("s"):
                posible = _POR_CLAVE.get(clave[:-1])
                if posible is not None and posible.singular_s:
                    entrada = posible
            if entrada is not None:
                candidato = (t0.start(), t1.end(), original, entrada, n)
                break
        if candidato is not None:
            salida.append(candidato)
            i += candidato[4]
        else:
            i += 1
    return salida


def _aplicar_canonicos(segmento: str) -> str:
    coincidencias = _buscar_coincidencias(segmento)
    if not coincidencias:
        return segmento
    salida: list[str] = []
    pos = 0
    for inicio, fin, original, entrada, _n in coincidencias:
        if not _necesita_cambio(original, entrada):
            continue
        salida.append(segmento[pos:inicio])
        salida.append(_ajustar_mayusculas(original, entrada.texto))
        pos = fin
    salida.append(segmento[pos:])
    return "".join(salida)


def _es_cita(segmento: str) -> bool:
    return len(segmento) >= 2 and segmento.startswith("«") and segmento.endswith("»")


def normalizar_lexico_murciano(texto: str) -> str:
    """Devuelve el texto con el léxico murciano normalizado (sin tocar citas «...»)."""
    if not texto:
        return texto
    salida: list[str] = []
    for segmento in _RE_CITA.split(str(texto)):
        if _es_cita(segmento):
            salida.append(segmento)
            continue
        limpio = segmento
        for patron, reemplazo in _REGLAS_FORANEAS:
            limpio = patron.sub(reemplazo, limpio)
        salida.append(_aplicar_canonicos(limpio))
    return "".join(salida)


def validar_lexico_murciano(texto: str) -> list[HallazgoLexico]:
    """Devuelve los problemas de léxico murciano que quedan en el texto."""
    if not texto:
        return []
    hallazgos: list[HallazgoLexico] = []
    vistos: set[tuple[str, str, str]] = set()
    for segmento in _RE_CITA.split(str(texto)):
        if _es_cita(segmento):
            continue
        for patron, reemplazo in _REGLAS_FORANEAS:
            for coincidencia in patron.finditer(segmento):
                detectado = coincidencia.group(0)
                clave = ("foraneo", detectado.lower(), reemplazo.lower())
                if clave in vistos:
                    continue
                vistos.add(clave)
                hallazgos.append(
                    HallazgoLexico("foraneo", detectado, patron.sub(reemplazo, detectado, count=1))
                )
        for _inicio, _fin, original, entrada, _n in _buscar_coincidencias(segmento):
            if not _necesita_cambio(original, entrada):
                continue
            correccion = _ajustar_mayusculas(original, entrada.texto)
            clave = ("errata", original.lower(), correccion.lower())
            if clave in vistos:
                continue
            vistos.add(clave)
            hallazgos.append(HallazgoLexico("errata", original, correccion))
    return hallazgos
