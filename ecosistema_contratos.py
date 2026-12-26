"""Archivo 4/5 — Contratos estrictos y núcleo compartido de @lascorrelativasmurcianas.

Reemplaza completamente cualquier versión previa de `ecosistema_contratos.py`.
Ubicación: raíz del repositorio (NUNCA dentro de `modos_lab_plugins/`).

Compatible con:
- Python 3.12+
- Astral ty 1.0 (sin `Any` ni `# type: ignore`)
- ruff check --select E9,F63,F7,F82,F823,F401,B,S
- tests_sistema.py (cero side effects al importar, 100% stdlib)
"""

from __future__ import annotations

import ast
import hashlib
import importlib
import importlib.util
import ipaddress
import json
import re
import sqlite3
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from http.client import HTTPMessage
from pathlib import Path
from typing import IO, Protocol, TypedDict

# =============================================================================
# 1. CONSTANTES META GRAPH API v27.0 (Nov 2026) Y DERECHOS
# =============================================================================

META_GRAPH_VERSION: str = "v27.0"
META_GRAPH_BASE_URL: str = f"https://graph.facebook.com/{META_GRAPH_VERSION}"

META_V27_METRICAS_PROHIBIDAS: frozenset[str] = frozenset(
    {
        "total_video_consumption_rate",
        "impressions",
        "plays",
        "page_impressions",
        "page_impressions_unique",
        "post_impressions",
        "post_impressions_unique",
        "video_views_organic_unique",
    }
)

META_V27_PARAMS_PROHIBIDOS: frozenset[str] = frozenset(
    {
        "ids",
        "date_format",
        "pretty",
        "debug",
        "method",
        "callback",
        "suppress_http_code",
    }
)

_REGEX_FIELD_ALIAS = re.compile(r"(?:^|,)\s*[a-zA-Z0-9_]+\s*:\s*[a-zA-Z0-9_]+")
_REGEX_SECRET_QS = re.compile(r"(access_token|secret|token|key|wskey)=([^&\s]+)", re.IGNORECASE)
_MAX_HTTP_JSON_BYTES = 10_000_000

DERECHOS_PERMITE_IMAGEN: frozenset[str] = frozenset(
    {
        "DOMINIO_PUBLICO_OK",
        "AUTORIZADO_ARCHIVO",
        "PROPIO_CEDIDO",
    }
)

DERECHOS_PERMITE_VIDEO_MONETIZABLE: frozenset[str] = frozenset(
    {
        "DOMINIO_PUBLICO_OK",
        "CC_BY_OK",
        "AUTORIZADO_ARCHIVO",
        "PROPIO_CEDIDO",
    }
)

# =============================================================================
# 2. PESTAÑAS E ÍNDICES REALES VERIFICADOS DE GOOGLE SHEETS
# =============================================================================

TABS_REALES: dict[str, str] = {
    "hemeroteca": "Hemeroteca",
    "cola_reels": "Cola_Reels",
    "programadas_ig": "Programadas_IG",
    "historial_dm": "Historial_DM_Archivo",
    "config_sistema": "Config_Sistema",
    "libro_cola": "Libro_Cola",
    "libro_paginas": "Libro_Paginas",
    "libro_fotos": "Libro_Fotos",
    "libro_progreso": "Libro_Progreso",
    "libro_prologos": "Libro_Prologos",
    "libro_permisos": "Libro_Permisos",
    "libro_marketing": "Libro_Marketing",
    "memoria_humana": "Memoria_Editorial_Humana",
    "propuestas_mejora": "Propuestas_Mejora",
    "control_legado": "Control_Legado",
    "salzillo_callejero": "Salzillo_Callejero",
    "salzillo_indice": "Salzillo_Indice",
    "salzillo_documentos": "Salzillo_Documentos",
    "salzillo_propiedades": "Salzillo_Propiedades",
    "salzillo_obras": "Salzillo_Obras_Contratos",
    "salzillo_catalogo": "Salzillo_Obras_Catalogo",
    "salzillo_biografias": "Salzillo_Biografias_Entorno",
    "salzillo_capitulos": "Salzillo_Libro_Capitulos",
    "salzillo_marketing": "Salzillo_Libro_Marketing",
    "salzillo_cruce": "Salzillo_Hemeroteca_Cruce",
}

IDX_COLA_REELS: dict[str, int] = {
    "id": 0,
    "tipo": 1,
    "cofradia": 2,
    "periodico": 3,
    "fecha_doc": 4,
    "resumen": 6,
    "laminas_json": 7,
    "file_ids_json": 8,
    "orig_url": 9,
    "logo_url": 10,
    "escudo_url": 11,
    "video_meta": 13,
    "qa_json": 16,
    "locucion": 17,
}

IDX_LIBRO_PAGINAS: dict[str, int] = {
    "id_entrada": 0,
    "cofradia_key": 1,
    "cofradia_nombre": 2,
    "orden_capitulo": 3,
    "fecha_iso": 4,
    "fecha_doc": 5,
    "anio": 6,
    "titulo_pagina": 7,
    "texto_libro": 8,
    "citas_json": 9,
    "datos_clave_json": 10,
    "recorte_drive_id": 11,
    "recorte_url": 12,
    "periodico": 13,
    "archivo": 14,
    "ubicacion_plana": 15,
    "original_drive_url": 16,
    "dictamen_juez": 17,
    "notas_juez": 18,
    "estado_editorial": 19,
    "actualizado_es": 20,
    "fuentes_paralelas_json": 21,
    "derechos_uso": 22,
}

IDX_SALZILLO_PROPS: dict[str, int] = {
    "anio": 0,
    "fecha": 1,
    "signatura": 2,
    "partes": 3,
    "tipo_bien": 4,
    "ubicacion_literal": 5,
    "parroquia_partido": 6,
    "callejero_match": 7,
    "latitud": 8,
    "longitud": 9,
    "extension_tahullas": 10,
    "importe_literal": 11,
    "importe_reales": 12,
    "observaciones": 13,
    "url_drive": 14,
    "precision_geo": 15,
    "geojson_parcela": 16,
}

IDX_SALZILLO_OBRAS: dict[str, int] = {
    "anio": 0,
    "fecha": 1,
    "signatura": 2,
    "autor": 3,
    "obra": 4,
    "comitente": 5,
    "lugar": 6,
    "importe_literal": 7,
    "importe_reales": 8,
    "plazos_condiciones": 9,
    "estado_doc": 10,
    "url_drive": 11,
}

# =============================================================================
# 3. PALETA OFICIAL VERIFICADA DE LAS 15 COFRADÍAS DE MURCIA CAPITAL
# =============================================================================


@dataclass(frozen=True, slots=True)
class PaletaCofradia:
    """Identidad cromática verificada de cada cofradía de Murcia capital."""

    key: str
    nombre: str
    dia_salida: str
    sede: str
    tunica_hex: str
    acento_hex: str
    fondo_oscuro_hex: str
    texto_sobre_tunica: str


PALETA_COFRADIAS_MURCIA: dict[str, PaletaCofradia] = {
    "amparo": PaletaCofradia("amparo", "Cristo del Amparo", "Viernes de Dolores", "San Nicolás", "#1E4D8C", "#D4B062", "#0F1B2E", "#F7F4EE"),
    "fe": PaletaCofradia("fe", "Cofradía de la Fe", "Sábado de Pasión", "Capuchinos", "#6B4226", "#C8A35A", "#1C130D", "#F7F4EE"),
    "caridad": PaletaCofradia("caridad", "Cristo de la Caridad", "Sábado de Pasión", "Santa Catalina", "#8C1D2C", "#D4AF5F", "#1E0E11", "#F7F4EE"),
    "esperanza": PaletaCofradia("esperanza", "Cristo de la Esperanza", "Domingo de Ramos", "San Pedro", "#1F6B43", "#D4B062", "#0F2117", "#F7F4EE"),
    "perdon": PaletaCofradia("perdon", "Cofradía del Perdón", "Lunes Santo", "San Antolín", "#9E1F63", "#D9B86C", "#210E18", "#F7F4EE"),
    "salud": PaletaCofradia("salud", "Cristo de la Salud", "Martes Santo", "San Juan de Dios", "#F2EFE9", "#B32428", "#231214", "#1A1614"),
    "rescate": PaletaCofradia("rescate", "Cristo del Rescate", "Martes Santo", "San Juan Bautista", "#5A2D82", "#F2EFE9", "#170F21", "#F7F4EE"),
    "sangre": PaletaCofradia("sangre", "Archicofradía de la Sangre (Coloraos)", "Miércoles Santo", "El Carmen", "#B81D24", "#D8B362", "#220D0F", "#F7F4EE"),
    "refugio": PaletaCofradia("refugio", "Cristo del Refugio (Silencio)", "Jueves Santo", "San Lorenzo", "#1B191E", "#5C3478", "#0E0D11", "#F2EFE9"),
    "jesus": PaletaCofradia("jesus", "Cofradía de Jesús (Salzillos)", "Viernes Santo mañana", "Iglesia de Jesús", "#4B2668", "#D4B062", "#160E1F", "#F7F4EE"),
    "misericordia": PaletaCofradia("misericordia", "Cofradía de la Misericordia", "Viernes Santo tarde", "San Esteban / San Miguel", "#8A1C2A", "#1B191E", "#1A0D10", "#F7F4EE"),
    "servitas": PaletaCofradia("servitas", "Servitas (Angustias)", "Viernes Santo tarde", "San Bartolomé", "#3B7EB8", "#1B191E", "#101A24", "#F7F4EE"),
    "sepulcro": PaletaCofradia("sepulcro", "Santo Sepulcro", "Viernes Santo tarde", "San Bartolomé", "#161618", "#C8A35A", "#0B0B0D", "#F4F1EA"),
    "yacente": PaletaCofradia("yacente", "Cristo Yacente", "Sábado Santo", "San Juan de Dios", "#F4F1EA", "#B8974E", "#1B1916", "#1A1714"),
    "resucitado": PaletaCofradia("resucitado", "Jesucristo Resucitado", "Domingo de Resurrección", "Santa Eulalia", "#F4F1EA", "#C8A35A", "#1E1912", "#1A1714"),
    "otros": PaletaCofradia("otros", "Semana Santa de Murcia", "Archivo histórico", "Murcia capital", "#6A1B1A", "#C8A35A", "#1B1512", "#F7F4EE"),
}


def obtener_paleta_cofradia(clave_o_nombre: str) -> PaletaCofradia:
    """Devuelve la paleta cromática real a partir de cofradia_key o texto libre."""
    raw = str(clave_o_nombre or "").strip().lower()
    if raw in PALETA_COFRADIAS_MURCIA:
        return PALETA_COFRADIAS_MURCIA[raw]
    norm = "".join(c for c in unicodedata.normalize("NFD", raw) if unicodedata.category(c) != "Mn")
    reglas: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("yacente", ("yacente", "soledad", "san juan de dios")),
        ("sepulcro", ("sepulcro", "santo entierro")),
        ("servitas", ("servitas", "angustias")),
        ("misericordia", ("misericordia", "san esteban")),
        ("resucitado", ("resucitado", "resurreccion")),
        ("amparo", ("amparo", "san nicolas")),
        ("fe", ("capuchino", "de la fe")),
        ("caridad", ("caridad",)),
        ("esperanza", ("esperanza", "san pedro")),
        ("perdon", ("perdon", "antolin")),
        ("salud", ("de la salud", "cristo de la salud")),
        ("rescate", ("rescate", "san juan")),
        ("sangre", ("sangre", "colorao", "colorados")),
        ("refugio", ("refugio", "silencio")),
        ("jesus", ("salzillo", "jesus", "moraos", "nazareno")),
    )
    for k, pats in reglas:
        if any(p in norm for p in pats):
            return PALETA_COFRADIAS_MURCIA[k]
    return PALETA_COFRADIAS_MURCIA["otros"]


# =============================================================================
# 4. ENUMS, ZONAS SEGURAS MULTI-RED Y CTAs POR PLATAFORMA
# =============================================================================


class Plataforma(StrEnum):
    """Plataformas soportadas por el ecosistema omnicanal."""

    INSTAGRAM = "instagram"
    FACEBOOK = "facebook"
    YOUTUBE_SHORTS = "youtube_shorts"
    YOUTUBE_LONG = "youtube_long"
    TIKTOK = "tiktok"
    THREADS = "threads"
    X = "x"


class ModoEditorial(StrEnum):
    """Estilos base (se amplían dinámicamente leyendo modos_lab_plugins/)."""

    CRONICA_HEMEROTECA = "cronica_hemeroteca"
    DOSSIER_SALZILLO = "dossier_salzillo"
    MAPA_CALLEJERO = "mapa_callejero"
    DETALLE_POLICROMIA = "detalle_policromia"
    MISTERIO_ARCHIVO = "misterio_archivo"
    COMPARATIVA_ANTES_DESPUES = "comparativa_antes_despues"
    TESTIMONIO_PROTOCOLO = "testimonio_protocolo"


class AspectoDestino(StrEnum):
    """Relaciones de aspecto canónicas del pipeline de re-adaptación."""

    VERTICAL_9_16 = "9:16"
    GRID_IG_3_4 = "3:4"
    FEED_4_5 = "4:5"
    CUADRADO_1_1 = "1:1"
    HORIZONTAL_16_9 = "16:9"


@dataclass(frozen=True, slots=True)
class ZonaSegura:
    """Rectángulo seguro en píxeles (x, y, ancho, alto) para texto/logos."""

    lienzo_w: int
    lienzo_h: int
    safe_x: int
    safe_y: int
    safe_w: int
    safe_h: int
    aspecto: AspectoDestino

    def validar(self) -> bool:
        return (
            self.lienzo_w > 0
            and self.lienzo_h > 0
            and self.safe_x >= 0
            and self.safe_y >= 0
            and self.safe_w > 0
            and self.safe_h > 0
            and self.safe_x + self.safe_w <= self.lienzo_w
            and self.safe_y + self.safe_h <= self.lienzo_h
        )


IG_GRID_CROP_3_4 = ZonaSegura(1080, 1920, 0, 240, 1080, 1440, AspectoDestino.GRID_IG_3_4)

ZONAS_SEGURAS: dict[Plataforma, ZonaSegura] = {
    Plataforma.INSTAGRAM: ZonaSegura(1080, 1920, 64, 248, 868, 1260, AspectoDestino.VERTICAL_9_16),
    Plataforma.FACEBOOK: ZonaSegura(1080, 1920, 64, 248, 912, 1280, AspectoDestino.VERTICAL_9_16),
    Plataforma.YOUTUBE_SHORTS: ZonaSegura(1080, 1920, 60, 220, 870, 1300, AspectoDestino.VERTICAL_9_16),
    Plataforma.YOUTUBE_LONG: ZonaSegura(1920, 1080, 96, 54, 1728, 972, AspectoDestino.HORIZONTAL_16_9),
    Plataforma.TIKTOK: ZonaSegura(1080, 1920, 72, 230, 840, 1240, AspectoDestino.VERTICAL_9_16),
    Plataforma.THREADS: ZonaSegura(1080, 1350, 64, 64, 952, 1222, AspectoDestino.FEED_4_5),
    Plataforma.X: ZonaSegura(1080, 1080, 64, 64, 952, 952, AspectoDestino.CUADRADO_1_1),
}

CTAS_POR_PLATAFORMA: dict[Plataforma, str] = {
    Plataforma.INSTAGRAM: "Comenta ARCHIVO y te envío la ficha documental y la muestra en alta resolución por privado.",
    Plataforma.FACEBOOK: "Comenta ARCHIVO para recibir la lámina completa y compártelo con quien vivió esta Murcia.",
    Plataforma.YOUTUBE_SHORTS: "Suscríbete para la crónica completa. Enlace al expediente y libros fijado en el primer comentario.",
    Plataforma.YOUTUBE_LONG: "Suscríbete al archivo, activa la campana y accede al catálogo de facsímiles y preventa en la descripción.",
    Plataforma.TIKTOK: "Guarda este documento y toca el enlace de la bio para acceder a la serie histórica y libros.",
    Plataforma.THREADS: "Sigue el hilo para ver el expediente completo y cuéntanos qué detalle histórico te ha sorprendido.",
    Plataforma.X: "Abre el hilo completo y responde si reconoces este rincón o cofradía de Murcia.",
}

# =============================================================================
# 5. PROTOCOLOS, PUENTE REAL A ia_comite.py Y UTILIDADES SEGURAS
# =============================================================================


class RespuestaHttp(TypedDict):
    """Respuesta HTTP JSON normalizada."""

    status: int
    body: dict[str, object]


class HttpTransportProtocol(Protocol):
    """Interfaz HTTP inyectable para pruebas offline."""

    def get_json(
        self,
        url: str,
        params: dict[str, str],
        headers: dict[str, str] | None = None,
        timeout_s: float = 20.0,
    ) -> RespuestaHttp: ...


class LLMRouterProtocol(Protocol):
    """Interfaz mínima compatible con ia_comite.py."""

    def generar_json(
        self,
        prompt_sistema: str,
        prompt_usuario: str,
        *,
        tarea: str = "general",
        max_tokens: int = 1600,
    ) -> dict[str, object]: ...


class IaComiteRouterAdapter:
    """Envoltorio tipado directo sobre tu `ia_comite.py` real."""

    def __init__(self, modulo_ia: object) -> None:
        self._modulo = modulo_ia

    def generar_json(
        self,
        prompt_sistema: str,
        prompt_usuario: str,
        *,
        tarea: str = "general",
        max_tokens: int = 1600,
    ) -> dict[str, object]:
        fn = getattr(self._modulo, "analizar_texto_multimotor", None)
        if not callable(fn):
            raise RuntimeError("ia_comite no expone analizar_texto_multimotor().")
        prompt_completo = f"{prompt_sistema.strip()}\n\n{prompt_usuario.strip()}"
        res: object = fn(
            prompt_completo,
            max_seg=75,
            max_tokens=max_tokens,
            tarea=tarea,
        )
        if isinstance(res, dict):
            return {str(k): v for k, v in res.items()}
        raise RuntimeError("ia_comite no devolvió un JSON dict válido.")


def crear_router_ia_comite() -> LLMRouterProtocol | None:
    """Devuelve adaptador al `ia_comite.py` real si está disponible, o None offline."""
    if importlib.util.find_spec("ia_comite") is None:
        return None
    try:
        mod = importlib.import_module("ia_comite")
        return IaComiteRouterAdapter(mod)
    except Exception:
        return None


def utc_now_iso() -> str:
    """Timestamp UTC ISO 8601 sin microsegundos."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def redactar_secretos(texto: str) -> str:
    """Enmascara tokens y claves en logs y mensajes de error."""
    return _REGEX_SECRET_QS.sub(r"\1=***", texto)


def derechos_permite_imagen(derechos_uso: str) -> bool:
    """True si la pieza puede reproducirse gráficamente en libros o redes."""
    return derechos_uso.strip().upper() in DERECHOS_PERMITE_IMAGEN


def derechos_permite_video_monetizable(derechos_video: str) -> bool:
    """True si un clip puede editarse/monetizarse sin riesgo de strike."""
    return derechos_video.strip().upper() in DERECHOS_PERMITE_VIDEO_MONETIZABLE


def celda_segura(row: list[object], idx: int, default: str = "") -> str:
    """Acceso seguro a columna de una fila de Google Sheets."""
    if idx < 0 or idx >= len(row) or row[idx] is None:
        return default
    return str(row[idx]).strip()


def hash_estable(texto: str, longitud: int = 16) -> str:
    """SHA-256 truncado determinista para claves idempotentes."""
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[: max(8, min(longitud, 64))]


def _ip_es_publica(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Evalúa si una dirección IP es pública (incluyendo mapeo IPv4-en-IPv6)."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def url_publica_segura(url: str) -> bool:
    """Protección SSRF: solo permite HTTP/HTTPS hacia hosts públicos."""
    try:
        parsed = urllib.parse.urlsplit(url.strip())
    except ValueError:
        return False
    if parsed.scheme.lower() not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower().strip()
    if not host or host in ("localhost", "0.0.0.0") or host.endswith(".local"):  # noqa: S104
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True
    return _ip_es_publica(ip)


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Bloquea redirecciones HTTP hacia hosts internos o esquemas no HTTP(S)."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        if not url_publica_segura(newurl):
            raise urllib.error.URLError("Redirección bloqueada por política SSRF")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def crear_opener_seguro() -> urllib.request.OpenerDirector:
    """Construye un OpenerDirector stdlib que revalida SSRF en cada redirección."""
    return urllib.request.build_opener(_SafeRedirectHandler())


def validar_peticion_meta_v27(url: str, params: dict[str, str]) -> None:
    """Guardrail fail-closed contra sintaxis y métricas prohibidas en Graph v27.0."""
    parsed = urllib.parse.urlsplit(url)
    path_norm = parsed.path.rstrip("/")
    version_prefix = f"/{META_GRAPH_VERSION}"
    if path_norm != version_prefix and not path_norm.startswith(f"{version_prefix}/"):
        raise ValueError(f"URL fuera de Meta Graph {META_GRAPH_VERSION}: {redactar_secretos(url)}")
    if path_norm == version_prefix and ("ids" in params or "batch" in params):
        raise ValueError("Batch/multi-ID raíz prohibido en Meta Graph v27.0.")
    for key in params:
        if key.lower() in META_V27_PARAMS_PROHIBIDOS:
            raise ValueError(f"Parámetro legado prohibido en Meta Graph v27.0: {key}")
    fields_raw = params.get("fields", "")
    if fields_raw and _REGEX_FIELD_ALIAS.search(fields_raw):
        raise ValueError("Alias de campos ('alias:campo') prohibido en Meta Graph v27.0.")
    metric_raw = params.get("metric", "")
    if metric_raw:
        solicitadas = {m.strip().lower() for m in metric_raw.split(",") if m.strip()}
        prohibidas = solicitadas.intersection(META_V27_METRICAS_PROHIBIDAS)
        if prohibidas:
            raise ValueError(
                f"Métricas deprecadas en Meta Graph v27.0: {', '.join(sorted(prohibidas))}"
            )


def descubrir_modos_plugins_lab(plugins_dir: Path = Path("modos_lab_plugins")) -> list[str]:
    """Lee MODO_ID de plugins reales vía AST sin ejecutar código."""
    modos: list[str] = [m.value for m in ModoEditorial]
    if not plugins_dir.is_dir():
        return modos
    for ruta in sorted(plugins_dir.glob("*.py")):
        if ruta.name.startswith("_"):
            continue
        try:
            tree = ast.parse(ruta.read_text(encoding="utf-8"), filename=str(ruta))
        except (OSError, SyntaxError):
            continue
        for node in tree.body:
            if not isinstance(node, ast.Assign):
                continue
            if not isinstance(node.value, ast.Constant) or not isinstance(node.value.value, str):
                continue
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "MODO_ID":
                    valor = node.value.value.strip().lower()
                    if valor and valor not in modos:
                        modos.append(valor)
    return modos


class UrllibJsonTransport:
    """Transporte HTTP JSON stdlib con SSRF guard (incl. redirects), Retry-After y backoff."""

    def __init__(self, max_reintentos: int = 3, backoff_base_s: float = 1.5) -> None:
        self._max_reintentos = max(1, min(max_reintentos, 5))
        self._backoff_base_s = max(0.2, backoff_base_s)
        self._opener = crear_opener_seguro()

    def get_json(
        self,
        url: str,
        params: dict[str, str],
        headers: dict[str, str] | None = None,
        timeout_s: float = 20.0,
    ) -> RespuestaHttp:
        if not url_publica_segura(url):
            return {"status": 0, "body": {"error": {"message": "URL bloqueada por política SSRF"}}}
        query = urllib.parse.urlencode(params)
        sep = "&" if "?" in url else "?"
        full_url = f"{url}{sep}{query}" if query else url
        if not url_publica_segura(full_url):
            return {"status": 0, "body": {"error": {"message": "URL bloqueada por política SSRF"}}}
        req_headers = {"Accept": "application/json", "User-Agent": "LasCorrelativasBot/2.1"}
        if headers:
            req_headers.update(headers)

        ultimo_status = 0
        ultimo_body: dict[str, object] = {"error": {"message": "sin respuesta"}}

        for intento in range(self._max_reintentos):
            req = urllib.request.Request(full_url, headers=req_headers, method="GET")  # noqa: S310
            try:
                with self._opener.open(req, timeout=timeout_s) as resp:
                    raw_bytes = resp.read(_MAX_HTTP_JSON_BYTES + 1)
                    if len(raw_bytes) > _MAX_HTTP_JSON_BYTES:
                        return {"status": 413, "body": {"error": {"message": "Respuesta JSON excede límite seguro"}}}
                    raw = raw_bytes.decode("utf-8", errors="replace")
                    decoded: object = json.loads(raw) if raw.strip() else {}
                    body = decoded if isinstance(decoded, dict) else {"data": decoded}
                    return {"status": int(resp.status), "body": body}
            except urllib.error.HTTPError as exc:
                ultimo_status = int(exc.code)
                raw_err = exc.read(65536).decode("utf-8", errors="replace")
                try:
                    decoded_err: object = json.loads(raw_err)
                    ultimo_body = (
                        decoded_err
                        if isinstance(decoded_err, dict)
                        else {"error": {"message": redactar_secretos(raw_err)}}
                    )
                except json.JSONDecodeError:
                    ultimo_body = {"error": {"message": redactar_secretos(raw_err), "code": ultimo_status}}
                if ultimo_status not in (429, 500, 502, 503, 504) or intento + 1 >= self._max_reintentos:
                    return {"status": ultimo_status, "body": ultimo_body}
                retry_hdr = exc.headers.get("Retry-After", "") if exc.headers is not None else ""
                espera = float(retry_hdr) if retry_hdr.isdigit() else self._backoff_base_s * (2**intento)
                time.sleep(min(espera, 30.0))
            except (urllib.error.URLError, TimeoutError, OSError) as exc_net:
                ultimo_body = {"error": {"message": redactar_secretos(str(exc_net))}}
                if intento + 1 >= self._max_reintentos:
                    return {"status": 0, "body": ultimo_body}
                time.sleep(min(self._backoff_base_s * (2**intento), 15.0))
        return {"status": ultimo_status, "body": ultimo_body}


# =============================================================================
# 6. PERSISTENCIA SQLITE UNIFICADA (13 TABLAS: PILARES 1–6 + VIDEOTECA + TELEGRAM)
# =============================================================================


def inicializar_db_ecosistema(db_path: Path) -> sqlite3.Connection:
    """Inicializa la base SQLite unificada (WAL + busy_timeout + índices)."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        PRAGMA journal_mode = WAL;
        PRAGMA busy_timeout = 5000;
        PRAGMA foreign_keys = ON;

        CREATE TABLE IF NOT EXISTS metricas_ig (
            media_id TEXT PRIMARY KEY,
            permalink TEXT NOT NULL,
            media_type TEXT NOT NULL,
            media_product_type TEXT NOT NULL,
            timestamp_iso TEXT NOT NULL,
            modo_id TEXT NOT NULL,
            subformato TEXT NOT NULL,
            views INTEGER NOT NULL,
            reach INTEGER NOT NULL,
            profile_visits INTEGER NOT NULL,
            follows INTEGER NOT NULL,
            saved INTEGER NOT NULL,
            shares INTEGER NOT NULL,
            likes INTEGER NOT NULL,
            comments INTEGER NOT NULL,
            total_interactions INTEGER NOT NULL,
            datos_parciales INTEGER NOT NULL,
            caption TEXT NOT NULL,
            actualizado_en TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS bandit_arms (
            arm_key TEXT PRIMARY KEY,
            modo_id TEXT NOT NULL,
            subformato TEXT NOT NULL,
            alpha REAL NOT NULL,
            beta REAL NOT NULL,
            pulls INTEGER NOT NULL,
            recompensa_acumulada REAL NOT NULL,
            ultimo_update TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS bandit_aplicados (
            media_id TEXT PRIMARY KEY,
            arm_key TEXT NOT NULL,
            recompensa REAL NOT NULL,
            aplicado_en TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS comentarios_minados (
            comment_id TEXT PRIMARY KEY,
            media_id TEXT NOT NULL,
            username TEXT NOT NULL,
            text TEXT NOT NULL,
            timestamp_iso TEXT NOT NULL,
            es_trigger_archivo INTEGER NOT NULL,
            es_pregunta INTEGER NOT NULL,
            entidades_json TEXT NOT NULL,
            tema_detectado TEXT NOT NULL,
            procesado_en TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS leads_archivo (
            lead_key TEXT PRIMARY KEY,
            plataforma TEXT NOT NULL,
            username TEXT NOT NULL,
            email TEXT NOT NULL DEFAULT '',
            media_id TEXT NOT NULL,
            comment_id TEXT NOT NULL,
            utm_campaign TEXT NOT NULL DEFAULT 'archivo_organico',
            estado_envio TEXT NOT NULL DEFAULT 'pendiente',
            creado_en TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_leads_estado ON leads_archivo(estado_envio);

        CREATE TABLE IF NOT EXISTS cache_ogc (
            cache_key TEXT PRIMARY KEY,
            servicio TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            creado_en TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS videoteca_indice (
            video_key TEXT PRIMARY KEY,
            fuente TEXT NOT NULL,
            id_externo TEXT NOT NULL,
            anio INTEGER NOT NULL,
            fecha_doc TEXT NOT NULL,
            titulo TEXT NOT NULL,
            descripcion TEXT NOT NULL,
            cofradia_key TEXT NOT NULL,
            tipo_suceso TEXT NOT NULL DEFAULT 'general',
            url_ficha TEXT NOT NULL,
            url_descarga_directa TEXT NOT NULL,
            licencia_raw TEXT NOT NULL,
            derechos_video TEXT NOT NULL,
            duracion_s INTEGER NOT NULL,
            resolucion TEXT NOT NULL,
            es_murcia_capital INTEGER NOT NULL,
            estado TEXT NOT NULL DEFAULT 'INDEXADO',
            actualizado_en TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_vid_orden ON videoteca_indice(anio ASC, es_murcia_capital DESC, estado);

        CREATE TABLE IF NOT EXISTS videoteca_clips (
            clip_id TEXT PRIMARY KEY,
            video_key TEXT NOT NULL,
            inicio_s REAL NOT NULL,
            fin_s REAL NOT NULL,
            cofradia_key TEXT NOT NULL,
            anio_verificado TEXT NOT NULL,
            paso_o_lugar TEXT NOT NULL,
            hecho_verificado TEXT NOT NULL,
            calidad_score REAL NOT NULL,
            dictamen_juez TEXT NOT NULL,
            ruta_mp4 TEXT NOT NULL DEFAULT '',
            estado TEXT NOT NULL DEFAULT 'PENDIENTE_REVISION',
            creado_en TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS slot_bandit_plataforma (
            slot_key TEXT PRIMARY KEY,
            plataforma TEXT NOT NULL,
            weekday INTEGER NOT NULL,
            hora_bucket INTEGER NOT NULL,
            alpha REAL NOT NULL DEFAULT 1.5,
            beta REAL NOT NULL DEFAULT 1.5,
            pulls INTEGER NOT NULL DEFAULT 0,
            ultimo_update TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_slot_plat ON slot_bandit_plataforma(plataforma, weekday);

        CREATE TABLE IF NOT EXISTS telegram_aprobaciones (
            aprobacion_id TEXT PRIMARY KEY,
            plataforma TEXT NOT NULL,
            origen_id TEXT NOT NULL,
            titulo TEXT NOT NULL,
            slot_propuesto_utc TEXT NOT NULL,
            slot_propuesto_madrid TEXT NOT NULL,
            preview_url TEXT NOT NULL DEFAULT '',
            derechos_uso TEXT NOT NULL,
            score_auditor REAL NOT NULL,
            estado TEXT NOT NULL DEFAULT 'PENDIENTE_REVISION',
            telegram_message_id INTEGER NOT NULL DEFAULT 0,
            notas_editor TEXT NOT NULL DEFAULT '',
            payload_json TEXT NOT NULL,
            actualizado_en TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_tg_estado ON telegram_aprobaciones(estado, plataforma);

        CREATE TABLE IF NOT EXISTS fb_cola_autonoma (
            pieza_id TEXT PRIMARY KEY,
            origen_pestana TEXT NOT NULL,
            origen_id TEXT NOT NULL,
            formato TEXT NOT NULL,
            score_compartibilidad REAL NOT NULL,
            programada_utc TEXT NOT NULL,
            programada_unix INTEGER NOT NULL,
            estado TEXT NOT NULL DEFAULT 'pendiente_telegram',
            intentos INTEGER NOT NULL DEFAULT 0,
            ultimo_error TEXT NOT NULL DEFAULT '',
            payload_json TEXT NOT NULL,
            creado_en TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_fb_cola_estado ON fb_cola_autonoma(estado, programada_unix);

        CREATE TABLE IF NOT EXISTS omnicanal_cola (
            item_id TEXT PRIMARY KEY,
            plataforma TEXT NOT NULL,
            origen_id TEXT NOT NULL,
            estado TEXT NOT NULL DEFAULT 'pendiente_telegram',
            payload_json TEXT NOT NULL,
            creado_en TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS funnel_eventos (
            evento_id TEXT PRIMARY KEY,
            lead_key TEXT NOT NULL,
            tipo_evento TEXT NOT NULL,
            producto TEXT NOT NULL DEFAULT '',
            importe_eur REAL NOT NULL DEFAULT 0.0,
            origen_utm TEXT NOT NULL DEFAULT '',
            registrado_en TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_funnel_tipo ON funnel_eventos(tipo_evento);
        """
    )
    conn.commit()
    return conn


def escribir_json_atomico(destino: Path, payload: dict[str, object]) -> None:
    """Escritura atómica para evitar JSON truncados en runners CI/CD."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = destino.with_suffix(destino.suffix + ".tmp")
    contenido = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    tmp_path.write_text(contenido + "\n", encoding="utf-8")
    tmp_path.replace(destino)