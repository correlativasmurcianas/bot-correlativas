"""Archivo Nuevo #6 — Buscador multi-videoteca y sucesos Semana Santa de Murcia.

Clona el criterio editorial de `bot_cazador_sucesos.py` v3 y las 16 claves reales
de `libro_agentes.ORDEN_COFRADIAS`:
- Matriz de búsqueda: salidas procesionales, nuevos pasos/bendiciones, anécdotas,
  accidentes/caídas/roturas, lluvia/suspensiones, restauraciones y 1936.
- Fuentes:
  * Libres (descarga efímera auto en /tmp): Internet Archive (Advanced + Metadata API),
    Wikimedia Commons, Europeana abierta y Vídeo Repositorio Región de Murcia 4K (JSON).
  * Catálogo / licencia (genera dossier con libro_derechos.py, cero strikes):
    RTVE ('Noticias de Murcia', NO-DO, Informe Semanal), Mediateca RegMurcia y
    Filmoteca Regional de Murcia 'Francisco Rabal'.
- Orden estricto: más antiguo -> más nuevo. Cero tokens IA.

Compatible con Python 3.12+, Astral ty 1.0, ruff (F401,B,S) y tests_sistema.py.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sqlite3
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

import libro_derechos as ld
from ecosistema_contratos import (
    HttpTransportProtocol,
    UrllibJsonTransport,
    escribir_json_atomico,
    hash_estable,
    inicializar_db_ecosistema,
    redactar_secretos,
    url_publica_segura,
    utc_now_iso,
)

# =============================================================================
# 1. REGLAS HEREDADAS DE bot_cazador_sucesos.py v3 + libro_agentes.py
# =============================================================================

OTROS_MUNICIPIOS_EXCLUIR: frozenset[str] = frozenset(
    {
        "cartagena", "lorca", "villena", "alicante", "orihuela", "elche", "albacete",
        "cieza", "jumilla", "yecla", "totana", "caravaca", "cehegin", "mula", "bullas",
        "alcantarilla", "molina de segura", "aguilas", "fortuna", "marrajos",
        "californios", "paso azul", "paso blanco",
        "sevilla", "malaga", "zamora", "valladolid", "cuenca", "toledo", "granada",
        "cordoba", "avila", "leon", "verges", "medina de rioseco",
    }
)

MARCADORES_MURCIA_CAPITAL: tuple[str, ...] = (
    "ciudad de murcia", "murcia capital", "san nicolas", "san antolin", "san andres",
    "san bartolome", "san esteban", "san lorenzo", "santa eulalia", "santa catalina",
    "el carmen", "san juan de dios", "capuchinos", "iglesia de jesus", "museo salzillo",
    "los coloraos", "los salzillos", "procesiones de murcia", "semana santa de murcia",
    "puente viejo", "catedral de murcia", "traperia", "plateria", "belluga",
)

COFRADIA_REGLAS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("yacente", ("yacente", "soledad", "san juan de dios")),
    ("sepulcro", ("sepulcro", "santo entierro")),
    ("servitas", ("servitas", "angustias")),
    ("misericordia", ("misericordia", "san esteban")),
    ("resucitado", ("resucitado", "resurreccion")),
    ("amparo", ("amparo", "san nicolas")),
    ("fe", ("capuchino", "cofradia de la fe", "cristo de la fe")),
    ("caridad", ("caridad",)),
    ("esperanza", ("esperanza", "san pedro")),
    ("perdon", ("perdon", "antolin", "malva")),
    ("salud", ("cristo de la salud", "cofradia de la salud")),
    ("rescate", ("rescate", "san juan")),
    ("sangre", ("sangre", "colorao", "colorados", "archicofradia")),
    ("refugio", ("refugio", "silencio")),
    ("jesus", ("cofradia de jesus", "nuestro padre jesus", "los salzillos", "salzillo", "moraos", "nazareno")),
)

# Ejes de sucesos audiovisuales (clonados y ampliados desde bot_cazador_sucesos.py).
MISIONES_CAZA_VIDEO: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "accidentes_roturas",
        (
            "caida trono murcia",
            "accidente paso murcia",
            "rotura trono semana santa murcia",
            "incidente procesion murcia",
        ),
    ),
    (
        "salidas_suspensiones",
        (
            "salida procesional murcia",
            "lluvia suspendida procesion murcia",
            "Noticias de Murcia Semana Santa",
            "procesion extraordinaria murcia",
        ),
    ),
    (
        "nuevos_pasos_bendiciones",
        (
            "nuevo paso bendicion murcia",
            "estreno trono semana santa murcia",
            "nueva imagen bendicion cofradia murcia",
            "traslado imagen procesion murcia",
        ),
    ),
    (
        "restauraciones_1936",
        (
            "restauracion salzillo murcia",
            "museo salzillo restauracion",
            "guerra civil semana santa murcia",
            "Noticias de Murcia Salzillo",
        ),
    ),
    (
        "anecdotas_hitos_archivo",
        (
            "NO-DO Murcia Salzillo",
            "aniversario cofradia murcia",
            "Semana Santa Murcia archivo",
            "Los Coloraos Murcia",
        ),
    ),
)

_PATRONES_SUCESO_VIDEO: tuple[tuple[re.Pattern[str], str, int], ...] = (
    (re.compile(r"\b(?:volc\w*|vuelc\w*|desplom\w*|caid\w*|cayo|accident\w*|rotur\w*|rompi\w*|desperfect\w*|incendi\w*)", re.I), "accidentes_roturas", 26),
    (re.compile(r"\b(?:suspend\w*|suspens\w*|lluvi\w*|torment\w*|vendaval\w*|altercad\w*|protest\w*|tumult\w*|guardia\s+civil)", re.I), "salidas_suspensiones", 22),
    (re.compile(r"\b(?:bendici\w*|estren\w*|nuevo\s+paso|nuevo\s+trono|nueva\s+imagen|nueva\s+talla|manto|corona|palio|traslad\w*)", re.I), "nuevos_pasos_bendiciones", 24),
    (re.compile(r"\b(?:restaur\w*|1936|1939|mutilad\w*|enlienz\w*|policrom\w*|conservaci\w*|taller)", re.I), "restauraciones_1936", 24),
    (re.compile(r"\b(?:aniversari\w*|centenari\w*|anecdot\w*|curios\w*|insolit\w*|interes\s+turistico|extraordinari\w*|no-?do|noticias\s+de\s+murcia)", re.I), "anecdotas_hitos_archivo", 20),
    (re.compile(r"\b(?:salida\s+procesional|recogid\w*|encuentro|itinerari\w*|procesi[oó]n|semana\s+santa)", re.I), "salidas_suspensiones", 14),
)

_MAX_TAMANO_SEGURO_BYTES = 1_800_000_000  # 1,8 GB máx. en runner gratuito.
_DOMAIN_COOLDOWN_S = 300.0
_DOMAIN_FAILS: dict[str, int] = {}
_DOMAIN_COOLDOWN: dict[str, float] = {}


@dataclass(frozen=True, slots=True)
class HallazgoVideo:
    """Registro audiovisual normalizado e idempotente para `videoteca_indice`."""

    video_key: str
    fuente: str
    id_externo: str
    anio: int
    fecha_doc: str
    titulo: str
    descripcion: str
    cofradia_key: str
    tipo_suceso: str
    score_suceso: int
    url_ficha: str
    url_descarga_directa: str
    licencia_raw: str
    derechos_video: str
    duracion_s: int
    resolucion: str
    es_murcia_capital: bool

    def apto_descarga_auto(self) -> bool:
        """Solo descarga automáticamente contenido libre con URL HTTPS segura."""
        return (
            ld.permite_monetizacion_video(self.derechos_video)
            and self.url_descarga_directa.startswith("https://")
            and url_publica_segura(self.url_descarga_directa)
        )

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["apto_descarga_auto"] = self.apto_descarga_auto()
        return data


def _limpiar(texto: str) -> str:
    norm = unicodedata.normalize("NFD", str(texto or ""))
    sin_tildes = "".join(c for c in norm if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", sin_tildes).lower().strip()


def _extraer_str(valor: object, default: str = "") -> str:
    if isinstance(valor, str):
        return valor.strip()
    if isinstance(valor, list) and valor:
        return str(valor[0]).strip()
    return default


def _extraer_int(valor: object, default: int = 0) -> int:
    if isinstance(valor, bool):
        return default
    if isinstance(valor, (int, float)):
        return int(valor)
    m = re.search(r"\d+", str(valor or ""))
    return int(m.group(0)) if m is not None else default


def _extraer_duracion_s(valor: object, default: int = 0) -> int:
    """Convierte duraciones en segundos (int/float/str) o formato HH:MM:SS / MM:SS."""
    if isinstance(valor, bool):
        return default
    if isinstance(valor, (int, float)):
        return max(0, int(round(valor)))
    txt = str(valor or "").strip()
    if not txt:
        return default
    if ":" in txt:
        partes = txt.split(":")
        if 2 <= len(partes) <= 3:
            try:
                nums = [float(p) for p in partes]
                total = 0.0
                for n in nums:
                    total = total * 60.0 + n
                return max(0, int(round(total)))
            except ValueError:
                return default
    try:
        return max(0, int(round(float(txt))))
    except ValueError:
        return _extraer_int(txt, default=default)


def _extraer_anio(texto: str, fallback: int = 9999) -> int:
    m = re.search(r"\b(189\d|19\d{2}|20[0-2]\d)\b", texto)
    return int(m.group(1)) if m is not None else fallback


def _clasificar_cofradia_video(texto: str) -> str:
    t = _limpiar(texto)
    for key, pats in COFRADIA_REGLAS:
        if any(p in t for p in pats):
            return key
    return "otros"


def _puntuar_suceso_video(titulo: str, descripcion: str, eje_origen: str = "general") -> tuple[str, int]:
    """Devuelve (tipo_suceso, score 0..100) replicando el filtro de bot_cazador_sucesos."""
    todo = _limpiar(f"{titulo} {descripcion}")
    score = 0
    mejor_tipo = eje_origen if eje_origen != "general" else "anecdotas_hitos_archivo"
    mejor_peso = 0
    for rx, tipo_eje, peso in _PATRONES_SUCESO_VIDEO:
        if rx.search(todo):
            score += peso
            if peso > mejor_peso:
                mejor_peso = peso
                mejor_tipo = tipo_eje
    if any(m in todo for m in MARCADORES_MURCIA_CAPITAL):
        score += 12
    if "salzillo" in todo:
        score += 10
    if "noticias de murcia" in todo or "no-do" in todo or "nodo" in todo:
        score += 8
    return mejor_tipo, min(100, score)


def _es_murcia_capital_relevante(titulo: str, descripcion: str) -> bool:
    """Filtro estricto Murcia capital clonado de bot_cazador_sucesos.py."""
    todo = _limpiar(f"{titulo} {descripcion}")
    if not any(k in todo for k in ("murcia", "salzillo", "colorao", "colorados")):
        return False
    pat_ambito = r"diocesis de cartagena|obispado de cartagena|region de murcia"
    todo_eval = re.sub(pat_ambito, " ", todo)
    tiene_otro = any(re.search(rf"\b{re.escape(m)}\b", todo_eval) for m in OTROS_MUNICIPIOS_EXCLUIR)
    if not tiene_otro:
        return True
    tit_eval = re.sub(pat_ambito, " ", _limpiar(titulo))
    if any(re.search(rf"\b{re.escape(m)}\b", tit_eval) for m in ("sevilla", "malaga", "zamora", "valladolid", "cartagena", "lorca")):
        return False
    return any(marc in todo_eval for marc in MARCADORES_MURCIA_CAPITAL)


def _dominio(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _dominio_en_cooldown(url: str) -> bool:
    dom = _dominio(url)
    return bool(dom and time.time() < _DOMAIN_COOLDOWN.get(dom, 0.0))


def _registrar_fallo_dom(url: str, status: int) -> None:
    dom = _dominio(url)
    if not dom:
        return
    if status in (401, 403):
        _DOMAIN_COOLDOWN[dom] = time.time() + _DOMAIN_COOLDOWN_S
        return
    n = _DOMAIN_FAILS.get(dom, 0) + 1
    _DOMAIN_FAILS[dom] = n
    if n >= 2:
        _DOMAIN_COOLDOWN[dom] = time.time() + _DOMAIN_COOLDOWN_S


def consultar_tamano_remoto_bytes(url: str, timeout_s: float = 10.0) -> tuple[int | None, bool]:
    """Pre-chequeo HEAD antes de descargar en /tmp: (bytes | None, soporta_rangos)."""
    if not url_publica_segura(url):
        return None, False
    req = urllib.request.Request(  # noqa: S310
        url,
        headers={"User-Agent": "LasCorrelativasMurcianas-Videoteca/1.1 (+research)"},
        method="HEAD",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310
            cl = str(resp.headers.get("Content-Length") or "").strip()
            ar = str(resp.headers.get("Accept-Ranges") or "").lower()
            size = int(cl) if cl.isdigit() else None
            return size, ("bytes" in ar)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None, False


def es_descarga_segura_runner(url: str, max_bytes: int = _MAX_TAMANO_SEGURO_BYTES) -> tuple[bool, int | None, bool]:
    """Comprueba que el vídeo no sature el disco efímero del runner de GitHub Actions."""
    size, rangos = consultar_tamano_remoto_bytes(url)
    if size is not None and size > max_bytes:
        return False, size, rangos
    return True, size, rangos


class BuscadorVideotecas:
    """Buscador determinista multi-fuente (RTVE Noticias de Murcia + NO-DO + libres)."""

    def __init__(
        self,
        transport: HttpTransportProtocol | None = None,
        *,
        incluir_region_murcia: bool = False,
        europeana_api_key: str = "",
    ) -> None:
        self._transport: HttpTransportProtocol = transport or UrllibJsonTransport()
        self._incluir_region = incluir_region_murcia
        self._europeana_key = europeana_api_key.strip()

    def _get(self, url: str, params: dict[str, str]) -> dict[str, object] | None:
        if _dominio_en_cooldown(url):
            return None
        resp = self._transport.get_json(url, params)
        if resp["status"] >= 400 or resp["status"] == 0:
            _registrar_fallo_dom(url, resp["status"])
            return None
        dom = _dominio(url)
        if dom:
            _DOMAIN_FAILS.pop(dom, None)
        return resp["body"]

    def _aceptar_ambito(self, titulo: str, descripcion: str) -> bool:
        if self._incluir_region:
            todo = _limpiar(f"{titulo} {descripcion}")
            return "murcia" in todo or "salzillo" in todo
        return _es_murcia_capital_relevante(titulo, descripcion)

    def buscar_rtve_noticias_y_nodo(
        self, query: str, eje_origen: str = "salidas_suspensiones", size: int = 25
    ) -> list[HallazgoVideo]:
        """Consulta oficial RTVE API (Noticias de Murcia, NO-DO, Informe Semanal)."""
        body = self._get(
            "https://www.rtve.es/api/videos.json",
            {"q": query, "size": str(max(1, min(size, 60))), "lang": "es"},
        )
        if body is None:
            return []
        page = body.get("page")
        items = page.get("items") if isinstance(page, dict) else None
        if not isinstance(items, list):
            return []

        salida: list[HallazgoVideo] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            vid = _extraer_str(item.get("id"))
            titulo = _extraer_str(item.get("longTitle")) or _extraer_str(item.get("title"))
            desc = _extraer_str(item.get("shortDescription")) or _extraer_str(item.get("description"))
            prog_obj = item.get("programInfo")
            prog_title = _extraer_str(prog_obj.get("title")) if isinstance(prog_obj, dict) else ""
            contexto = f"{prog_title} {desc}".strip()
            if not vid or not self._aceptar_ambito(titulo, contexto):
                continue

            fecha_raw = _extraer_str(item.get("broadcastDate")) or _extraer_str(item.get("publicationDate"))
            anio = _extraer_anio(f"{fecha_raw} {titulo}")
            dur_raw = _extraer_duracion_s(item.get("duration"))
            dur_s = dur_raw // 1000 if dur_raw > 10000 else dur_raw
            url_html = _extraer_str(item.get("htmlUrl")) or f"https://www.rtve.es/v/{vid}"

            fuente_tag = "rtve_noticias_murcia" if "noticias de murcia" in _limpiar(prog_title) else (
                "rtve_nodo_archivo" if ("no-do" in _limpiar(f"{prog_title} {titulo}") or "nodo" in _limpiar(prog_title)) else "rtve_archivo"
            )
            tipo_suc, sc_suc = _puntuar_suceso_video(titulo, contexto, eje_origen)
            derechos = ld.clasificar_derechos_video(fuente_tag, "RTVE / Filmoteca Española")
            salida.append(
                HallazgoVideo(
                    video_key=hash_estable(f"RTVE::{vid}", 20),
                    fuente=fuente_tag,
                    id_externo=vid,
                    anio=anio,
                    fecha_doc=fecha_raw[:20],
                    titulo=titulo[:220],
                    descripcion=(f"[{prog_title}] {desc}" if prog_title else desc)[:600],
                    cofradia_key=_clasificar_cofradia_video(f"{titulo} {contexto}"),
                    tipo_suceso=tipo_suc,
                    score_suceso=sc_suc,
                    url_ficha=url_html,
                    url_descarga_directa="",  # Protegido: se tramita vía libro_derechos.py.
                    licencia_raw="RTVE / Filmoteca Española (solicitar autorización)",
                    derechos_video=derechos,
                    duracion_s=dur_s,
                    resolucion="",
                    es_murcia_capital=_es_murcia_capital_relevante(titulo, contexto),
                )
            )
        return salida

    def buscar_internet_archive(
        self, query: str, eje_origen: str = "anecdotas_hitos_archivo", rows: int = 25
    ) -> list[HallazgoVideo]:
        """Internet Archive Advanced Search (ordenado por año ascendente)."""
        q_ia = f"({query}) AND mediatype:movies"
        campos = ("identifier", "title", "year", "date", "description", "licenseurl")
        qs_parts = [f"q={urllib.parse.quote(q_ia)}"]
        qs_parts.extend(f"fl[]={urllib.parse.quote(c)}" for c in campos)
        qs_parts.extend(["sort[]=year%20asc", f"rows={max(1, min(rows, 50))}", "output=json"])
        url = f"https://archive.org/advancedsearch.php?{'&'.join(qs_parts)}"
        body = self._get(url, {})
        if body is None:
            return []
        resp_obj = body.get("response")
        docs = resp_obj.get("docs") if isinstance(resp_obj, dict) else None
        if not isinstance(docs, list):
            return []

        salida: list[HallazgoVideo] = []
        for doc in docs:
            if not isinstance(doc, dict):
                continue
            ident = _extraer_str(doc.get("identifier"))
            titulo = _extraer_str(doc.get("title"), ident)
            desc = _extraer_str(doc.get("description"))
            if not ident or not self._aceptar_ambito(titulo, desc):
                continue
            fecha_raw = _extraer_str(doc.get("date")) or _extraer_str(doc.get("year"))
            anio = _extraer_int(doc.get("year"), default=_extraer_anio(f"{fecha_raw} {titulo}"))
            lic = _extraer_str(doc.get("licenseurl"))
            derechos = ld.clasificar_derechos_video("internet_archive", lic)
            tipo_suc, sc_suc = _puntuar_suceso_video(titulo, desc, eje_origen)

            dl_url = ""
            dur_s = 0
            res_str = ""
            if ld.permite_monetizacion_video(derechos):
                dl_url, dur_s, res_str = self.resolver_mp4_internet_archive(ident)

            salida.append(
                HallazgoVideo(
                    video_key=hash_estable(f"IA::{ident}", 20),
                    fuente="internet_archive",
                    id_externo=ident,
                    anio=anio,
                    fecha_doc=fecha_raw[:20],
                    titulo=titulo[:220],
                    descripcion=desc[:600],
                    cofradia_key=_clasificar_cofradia_video(f"{titulo} {desc}"),
                    tipo_suceso=tipo_suc,
                    score_suceso=sc_suc,
                    url_ficha=f"https://archive.org/details/{urllib.parse.quote(ident, safe='')}",
                    url_descarga_directa=dl_url,
                    licencia_raw=lic or "sin_especificar",
                    derechos_video=derechos,
                    duracion_s=dur_s,
                    resolucion=res_str,
                    es_murcia_capital=_es_murcia_capital_relevante(titulo, desc),
                )
            )
        return salida

    def resolver_mp4_internet_archive(self, identifier: str) -> tuple[str, int, str]:
        """Resuelve el archivo MP4/WebM real vía Metadata API oficial."""
        id_enc = urllib.parse.quote(identifier, safe="")
        body = self._get(f"https://archive.org/metadata/{id_enc}", {})
        if body is None:
            return "", 0, ""
        files = body.get("files")
        if not isinstance(files, list):
            return "", 0, ""
        cands: list[tuple[int, str, int, str]] = []
        for fobj in files:
            if not isinstance(fobj, dict):
                continue
            name = _extraer_str(fobj.get("name"))
            if not name.lower().endswith((".mp4", ".webm", ".ogv")):
                continue
            w = _extraer_int(fobj.get("width"))
            h = _extraer_int(fobj.get("height"))
            dur = _extraer_duracion_s(fobj.get("length"))
            peso = 3 if name.lower().endswith(".mp4") else 1
            dl_url = f"https://archive.org/download/{id_enc}/{urllib.parse.quote(name, safe='/')}"
            cands.append((peso * 10000 + w, dl_url, dur, f"{w}x{h}" if (w > 0 and h > 0) else ""))
        if not cands:
            return "", 0, ""
        cands.sort(key=lambda x: x[0], reverse=True)
        _, best_u, best_d, best_r = cands[0]
        return best_u, best_d, best_r

    def buscar_wikimedia_commons(
        self, query: str, eje_origen: str = "anecdotas_hitos_archivo", limit: int = 20
    ) -> list[HallazgoVideo]:
        """API MediaWiki oficial de Wikimedia Commons (filetype:video + extmetadata)."""
        body = self._get(
            "https://commons.wikimedia.org/w/api.php",
            {
                "action": "query",
                "generator": "search",
                "gsrnamespace": "6",
                "gsrsearch": f"filetype:video {query}",
                "gsrlimit": str(max(1, min(limit, 40))),
                "prop": "imageinfo",
                "iiprop": "url|size|mime|extmetadata",
                "format": "json",
            },
        )
        if body is None:
            return []
        q_obj = body.get("query")
        pages = q_obj.get("pages") if isinstance(q_obj, dict) else None
        if not isinstance(pages, dict):
            return []

        salida: list[HallazgoVideo] = []
        for pv in pages.values():
            if not isinstance(pv, dict):
                continue
            titulo_raw = _extraer_str(pv.get("title")).replace("File:", "")
            info_l = pv.get("imageinfo")
            if not isinstance(info_l, list) or not info_l or not isinstance(info_l[0], dict):
                continue
            ii = info_l[0]
            mime = _extraer_str(ii.get("mime")).lower()
            if "video" not in mime and not titulo_raw.lower().endswith((".webm", ".ogv", ".mp4")):
                continue
            extmeta = ii.get("extmetadata")
            ext_d = extmeta if isinstance(extmeta, dict) else {}

            def _mv(k: str, _ext: dict[str, object] = ext_d) -> str:
                entry = _ext.get(k)
                return _extraer_str(entry.get("value")) if isinstance(entry, dict) else ""

            desc = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", _mv("ImageDescription")))).strip()
            if not self._aceptar_ambito(titulo_raw, desc):
                continue
            lic = _mv("LicenseShortName") or _mv("LicenseUrl")
            fecha_raw = _mv("DateTimeOriginal") or _mv("DateTime")
            anio = _extraer_anio(f"{fecha_raw} {titulo_raw}")
            w = _extraer_int(ii.get("width"))
            h = _extraer_int(ii.get("height"))
            dur = _extraer_duracion_s(ii.get("duration"))
            u_dir = _extraer_str(ii.get("url"))
            u_desc = _extraer_str(ii.get("descriptionurl"))
            derechos = ld.clasificar_derechos_video("wikimedia_commons", lic)
            tipo_suc, sc_suc = _puntuar_suceso_video(titulo_raw, desc, eje_origen)
            salida.append(
                HallazgoVideo(
                    video_key=hash_estable(f"WMC::{titulo_raw}", 20),
                    fuente="wikimedia_commons",
                    id_externo=titulo_raw[:120],
                    anio=anio,
                    fecha_doc=fecha_raw[:20],
                    titulo=titulo_raw[:220],
                    descripcion=desc[:600],
                    cofradia_key=_clasificar_cofradia_video(f"{titulo_raw} {desc}"),
                    tipo_suceso=tipo_suc,
                    score_suceso=sc_suc,
                    url_ficha=u_desc or u_dir,
                    url_descarga_directa=u_dir if ld.permite_monetizacion_video(derechos) else "",
                    licencia_raw=lic or "sin_especificar",
                    derechos_video=derechos,
                    duracion_s=dur,
                    resolucion=f"{w}x{h}" if (w > 0 and h > 0) else "",
                    es_murcia_capital=_es_murcia_capital_relevante(titulo_raw, desc),
                )
            )
        return salida

    def buscar_europeana(
        self, query: str, eje_origen: str = "anecdotas_hitos_archivo", rows: int = 20
    ) -> list[HallazgoVideo]:
        """Europeana Search API v2 (requiere EUROPEANA_API_KEY gratuita)."""
        if not self._europeana_key:
            return []
        body = self._get(
            "https://api.europeana.eu/record/v2/search.json",
            {
                "wskey": self._europeana_key,
                "query": query,
                "qf": "TYPE:VIDEO",
                "reusability": "open",
                "rows": str(max(1, min(rows, 50))),
                "profile": "standard",
            },
        )
        if body is None:
            return []
        items = body.get("items")
        if not isinstance(items, list):
            return []

        salida: list[HallazgoVideo] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            eid = _extraer_str(item.get("id"))
            titulo = _extraer_str(item.get("title"), eid)
            desc = _extraer_str(item.get("dcDescription"))
            if not eid or not self._aceptar_ambito(titulo, desc):
                continue
            fecha_raw = _extraer_str(item.get("year"))
            anio = _extraer_anio(f"{fecha_raw} {titulo}")
            rights = _extraer_str(item.get("rights"))
            u_ficha = _extraer_str(item.get("guid")) or f"https://www.europeana.eu/item{eid}"
            shown = _extraer_str(item.get("edmIsShownBy"))
            try:
                shown_path = urllib.parse.urlsplit(shown).path.lower()
            except ValueError:
                shown_path = ""
            derechos = ld.clasificar_derechos_video("europeana", rights)
            tipo_suc, sc_suc = _puntuar_suceso_video(titulo, desc, eje_origen)
            salida.append(
                HallazgoVideo(
                    video_key=hash_estable(f"EUR::{eid}", 20),
                    fuente="europeana",
                    id_externo=eid,
                    anio=anio,
                    fecha_doc=fecha_raw[:20],
                    titulo=titulo[:220],
                    descripcion=desc[:600],
                    cofradia_key=_clasificar_cofradia_video(f"{titulo} {desc}"),
                    tipo_suceso=tipo_suc,
                    score_suceso=sc_suc,
                    url_ficha=u_ficha,
                    url_descarga_directa=(
                        shown if (ld.permite_monetizacion_video(derechos) and shown_path.endswith((".mp4", ".webm"))) else ""
                    ),
                    licencia_raw=rights or "sin_especificar",
                    derechos_video=derechos,
                    duracion_s=0,
                    resolucion="",
                    es_murcia_capital=_es_murcia_capital_relevante(titulo, desc),
                )
            )
        return salida

    def cargar_catalogo_json(
        self, ruta_json: Path, fuente_nombre: str, licencia_defecto: str
    ) -> list[HallazgoVideo]:
        """Carga catálogos locales (Vídeo Repositorio 4K CC0, Mediateca, Filmoteca)."""
        if not ruta_json.is_file():
            return []
        try:
            decoded: object = json.loads(ruta_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        lista = decoded.get("items") if isinstance(decoded, dict) else decoded
        if not isinstance(lista, list):
            return []

        salida: list[HallazgoVideo] = []
        for idx, item in enumerate(lista, start=1):
            if not isinstance(item, dict):
                continue
            ext_id = _extraer_str(item.get("id"), f"item_{idx}")
            titulo = _extraer_str(item.get("titulo"))
            desc = _extraer_str(item.get("descripcion"))
            if not titulo or not self._aceptar_ambito(titulo, desc):
                continue
            fecha_raw = _extraer_str(item.get("fecha"))
            anio = _extraer_int(item.get("anio"), default=_extraer_anio(f"{fecha_raw} {titulo}"))
            lic = _extraer_str(item.get("licencia"), licencia_defecto)
            derechos = ld.clasificar_derechos_video(fuente_nombre, lic)
            tipo_suc, sc_suc = _puntuar_suceso_video(titulo, desc, _extraer_str(item.get("tipo_suceso"), "general"))
            u_dl = _extraer_str(item.get("url_descarga_directa"))
            salida.append(
                HallazgoVideo(
                    video_key=hash_estable(f"{fuente_nombre}::{ext_id}", 20),
                    fuente=fuente_nombre,
                    id_externo=ext_id,
                    anio=anio,
                    fecha_doc=fecha_raw[:20],
                    titulo=titulo[:220],
                    descripcion=desc[:600],
                    cofradia_key=_clasificar_cofradia_video(f"{titulo} {desc}"),
                    tipo_suceso=tipo_suc,
                    score_suceso=sc_suc,
                    url_ficha=_extraer_str(item.get("url_ficha")),
                    url_descarga_directa=u_dl if ld.permite_monetizacion_video(derechos) else "",
                    licencia_raw=lic,
                    derechos_video=derechos,
                    duracion_s=_extraer_duracion_s(item.get("duracion_s")),
                    resolucion=_extraer_str(item.get("resolucion")),
                    es_murcia_capital=_es_murcia_capital_relevante(titulo, desc),
                )
            )
        return salida

    def ejecutar_barrido(
        self,
        misiones: tuple[tuple[str, tuple[str, ...]], ...] = MISIONES_CAZA_VIDEO,
        *,
        catalogo_videorepo_json: Path | None = None,
        catalogo_mediateca_json: Path | None = None,
        catalogo_filmoteca_json: Path | None = None,
    ) -> list[HallazgoVideo]:
        """Barrido deduplicado y ordenado estrictamente de más antiguo a más nuevo."""
        mapa: dict[str, HallazgoVideo] = {}
        queries_vistas: set[str] = set()

        for eje, queries in misiones:
            for q in queries:
                q_norm = _limpiar(q)
                if q_norm in queries_vistas:
                    continue
                queries_vistas.add(q_norm)
                for item in (
                    self.buscar_rtve_noticias_y_nodo(q, eje_origen=eje)
                    + self.buscar_internet_archive(q, eje_origen=eje)
                    + self.buscar_wikimedia_commons(q, eje_origen=eje)
                    + self.buscar_europeana(q, eje_origen=eje)
                ):
                    prev = mapa.get(item.video_key)
                    if prev is None or item.score_suceso > prev.score_suceso:
                        mapa[item.video_key] = item

        if catalogo_videorepo_json is not None:
            for item in self.cargar_catalogo_json(
                catalogo_videorepo_json, "videorepositorio_murcia_4k", "CC0 / Public Domain Mark 1.0"
            ):
                mapa.setdefault(item.video_key, item)
        if catalogo_mediateca_json is not None:
            for item in self.cargar_catalogo_json(
                catalogo_mediateca_json, "mediateca_regmurcia", "Fundación Integra - verificar licencia"
            ):
                mapa.setdefault(item.video_key, item)
        if catalogo_filmoteca_json is not None:
            for item in self.cargar_catalogo_json(
                catalogo_filmoteca_json, "filmoteca_regional_murcia", "Filmoteca Regional - solicitar cesión"
            ):
                mapa.setdefault(item.video_key, item)

        return sorted(
            mapa.values(),
            key=lambda h: (
                h.anio,
                0 if h.es_murcia_capital else 1,
                -h.score_suceso,
                0 if h.apto_descarga_auto() else 1,
                h.titulo.lower(),
            ),
        )


def persistir_hallazgos_sqlite(conn: sqlite3.Connection, hallazgos: list[HallazgoVideo]) -> int:
    """Inserta registros nuevos en `videoteca_indice` sin sobrescribir estados curados."""
    ahora = utc_now_iso()
    nuevos = 0
    for h in hallazgos:
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO videoteca_indice (
                video_key, fuente, id_externo, anio, fecha_doc, titulo, descripcion,
                cofradia_key, tipo_suceso, url_ficha, url_descarga_directa, licencia_raw,
                derechos_video, duracion_s, resolucion, es_murcia_capital, estado, actualizado_en
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'INDEXADO', ?)
            """,
            (
                h.video_key,
                h.fuente,
                h.id_externo,
                h.anio,
                h.fecha_doc,
                h.titulo,
                h.descripcion,
                h.cofradia_key,
                h.tipo_suceso,
                h.url_ficha,
                h.url_descarga_directa,
                h.licencia_raw,
                h.derechos_video,
                h.duracion_s,
                h.resolucion,
                1 if h.es_murcia_capital else 0,
                ahora,
            ),
        )
        if cur.rowcount > 0:
            nuevos += 1
    conn.commit()
    return nuevos


def obtener_cola_cronologica(
    conn: sqlite3.Connection,
    *,
    solo_descargables: bool = True,
    limite: int = 10,
) -> list[dict[str, object]]:
    """Devuelve pendientes ordenados estrictamente de más antiguo a más moderno."""
    if solo_descargables:
        rows = conn.execute(
            """
            SELECT * FROM videoteca_indice
            WHERE estado = 'INDEXADO'
              AND derechos_video IN ('DOMINIO_PUBLICO_OK', 'CC_BY_OK', 'AUTORIZADO_ARCHIVO', 'PROPIO_CEDIDO')
              AND url_descarga_directa LIKE 'https://%'
            ORDER BY anio ASC, es_murcia_capital DESC, video_key ASC
            LIMIT ?
            """,
            (max(1, min(limite, 100)),),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT * FROM videoteca_indice
            WHERE estado = 'INDEXADO'
            ORDER BY anio ASC, es_murcia_capital DESC, video_key ASC
            LIMIT ?
            """,
            (max(1, min(limite, 100)),),
        ).fetchall()
    return [{k: row[k] for k in row.keys()} for row in rows]


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Buscador multi-videoteca y sucesos RTVE/NO-DO/archivos libres (0 tokens IA)."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--salida-json", type=Path, default=Path("estado/videoteca_indice.json"))
    parser.add_argument("--salida-permisos-md", type=Path, default=Path("estado/videoteca_permisos_audiovisuales.md"))
    parser.add_argument("--incluir-region", action="store_true")
    parser.add_argument("--catalogo-videorepo", type=Path, default=None)
    parser.add_argument("--catalogo-mediateca", type=Path, default=None)
    parser.add_argument("--catalogo-filmoteca", type=Path, default=None)
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    buscador = BuscadorVideotecas(
        incluir_region_murcia=bool(args.incluir_region),
        europeana_api_key=os.environ.get("EUROPEANA_API_KEY", ""),
    )
    hallazgos = buscador.ejecutar_barrido(
        catalogo_videorepo_json=args.catalogo_videorepo,
        catalogo_mediateca_json=args.catalogo_mediateca,
        catalogo_filmoteca_json=args.catalogo_filmoteca,
    )
    conn = inicializar_db_ecosistema(Path(args.db))
    try:
        nuevos = persistir_hallazgos_sqlite(conn, hallazgos)
        cola_libre = obtener_cola_cronologica(conn, solo_descargables=True, limite=15)
    finally:
        conn.close()

    solicitudes_perm = ld.generar_solicitudes_permiso_videos([h.to_dict() for h in hallazgos])
    if solicitudes_perm:
        ld.exportar_dossier_permisos_md(solicitudes_perm, str(args.salida_permisos_md))

    resumen: dict[str, object] = {
        "generado_en": utc_now_iso(),
        "total_encontrados": len(hallazgos),
        "nuevos_indexados": nuevos,
        "aptos_descarga_auto": sum(1 for h in hallazgos if h.apto_descarga_auto()),
        "titulares_permiso_audiovisual": len(solicitudes_perm),
        "proximos_antiguo_a_nuevo": cola_libre,
        "top_sucesos_detectados": [h.to_dict() for h in sorted(hallazgos, key=lambda x: (-x.score_suceso, x.anio))[:20]],
    }
    escribir_json_atomico(Path(args.salida_json), resumen)
    print(
        redactar_secretos(
            json.dumps(
                {
                    "ok": True,
                    "encontrados": len(hallazgos),
                    "nuevos": nuevos,
                    "descarga_auto": resumen["aptos_descarga_auto"],
                    "titulares_licencia": len(solicitudes_perm),
                }
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())