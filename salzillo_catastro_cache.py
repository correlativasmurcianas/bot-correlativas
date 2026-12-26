"""Archivo 5/5 — Cliente cacheado Catastro INSPIRE WFS/WMS + Cartomur/PNOA.

Drop-in definitivo para `salzillo_bot.py` (`obtener_parcela_catastro_wfs`).
Reutiliza `cache_ogc` y guardrails SSRF de `ecosistema_contratos.py` (Archivo 4/5).

Compatible con Python 3.12+, Astral ty 1.0, ruff (F401,B,S) y tests_sistema.py.
Cero tokens IA consumidos.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import TracebackType
from typing import Protocol

from ecosistema_contratos import (
    hash_estable,
    inicializar_db_ecosistema,
    redactar_secretos,
    url_publica_segura,
    utc_now_iso,
)

CATASTRO_INSPIRE_WFS_URL = "https://ovc.catastro.meh.es/INSPIRE/wfsCP.aspx"
CATASTRO_WMS_URL = "http://ovc.catastro.meh.es/cartografia/WMS/ServidorWMS.aspx"
CARTOMUR_ORTOFOTOS_WMS_URL = "https://ortofotos-gis.carm.es/geoserver/ORTOFOTOS/wms"
IGN_PNOA_WMS_URL = "https://www.ign.es/wms-inspire/pnoa-ma"
SEDE_CATASTRO_CONSULTA_URL = (
    "https://www1.sedecatastro.gob.es/CYCBienInmueble/OVCListaBienes.aspx"
)

_TTL_POSITIVO_DIAS = 180
_TTL_NEGATIVO_DIAS = 14
_MAX_XML_BYTES = 2_000_000
_MAX_FALLOS_SEGUIDOS = 3

_REGEX_XML_PELIGROSO = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_REGEX_RC_PARAM = re.compile(r"(?:rc|refcat)=([0-9A-Z]{14,20})", re.IGNORECASE)
_REGEX_RC_TEXTO = re.compile(
    r"referencia(?:\s+catastral)?[^0-9A-Z]{0,16}([0-9A-Z]{14,20})",
    re.IGNORECASE,
)


class TextHttpTransportProtocol(Protocol):
    """Transporte HTTP textual inyectable para pruebas offline."""

    def get_text(
        self,
        url: str,
        params: dict[str, str],
        timeout_s: float = 14.0,
    ) -> tuple[int, str]: ...


class UrllibTextTransport:
    """Transporte HTTP stdlib con guardia SSRF y tope seguro de lectura."""

    def get_text(
        self,
        url: str,
        params: dict[str, str],
        timeout_s: float = 14.0,
    ) -> tuple[int, str]:
        if not url_publica_segura(url):
            return 0, ""
        query = urllib.parse.urlencode(params)
        sep = "&" if "?" in url else "?"
        full_url = f"{url}{sep}{query}" if query else url
        if not url_publica_segura(full_url):
            return 0, ""
        req = urllib.request.Request(  # noqa: S310
            full_url,
            headers={
                "User-Agent": "LasCorrelativasMurcianas-ArchivoSalzillo/1.1 (+research)",
                "Accept": "application/xml, text/xml, text/html, text/plain, */*",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310
                raw = resp.read(_MAX_XML_BYTES + 1)
                if len(raw) > _MAX_XML_BYTES:
                    return 413, ""
                return int(resp.status), raw.decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            try:
                err_raw = exc.read(16384).decode("utf-8", errors="replace")
            except OSError:
                err_raw = ""
            return int(exc.code), redactar_secretos(err_raw)
        except (urllib.error.URLError, TimeoutError, OSError):
            return 0, ""


@dataclass(frozen=True, slots=True)
class ParcelaCatastral:
    """Parcela normalizada de Catastro INSPIRE WFS (o respaldo WMS GetFeatureInfo)."""

    ref_catastral: str
    superficie_m2: float | None
    geojson_polygon: dict[str, object]
    centroide_lat: float
    centroide_lon: float
    wms_catastro_url: str
    wms_cartomur_url: str
    wms_pnoa_url: str
    enlace_sede_catastro: str
    fuente_consulta: str
    origen_cache: bool = False

    def to_geojson_str(self) -> str:
        """Serializa en formato compatible con columna Q (`GeoJSON_Parcela`) de Salzillo_Propiedades."""
        payload: dict[str, object] = dict(self.geojson_polygon)
        payload["properties"] = {
            "ref_catastral": self.ref_catastral,
            "superficie_m2": self.superficie_m2,
            "fuente": self.fuente_consulta,
            "wms_catastro": self.wms_catastro_url,
            "wms_cartomur": self.wms_cartomur_url,
            "wms_pnoa": self.wms_pnoa_url,
            "sede_catastro": self.enlace_sede_catastro,
        }
        return json.dumps(payload, ensure_ascii=False)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def coord_en_murcia(lat: float, lon: float) -> bool:
    """Valida coordenadas finitas dentro del ámbito geográfico de Murcia."""
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return False
    return 37.70 <= lat <= 38.25 and -1.40 <= lon <= -0.85


def _parsear_float_seguro(valor: object) -> float | None:
    if isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        f = float(valor)
        return f if math.isfinite(f) else None
    try:
        f = float(str(valor or "").strip().replace(",", "."))
        return f if math.isfinite(f) else None
    except ValueError:
        return None


def _url_wms_getmap(
    base_url: str,
    layers: str,
    lat: float,
    lon: float,
    delta_deg: float = 0.0009,
    ancho_px: int = 800,
    alto_px: int = 800,
    fecha_catastro_hist: str = "",
) -> str:
    params: dict[str, str] = {
        "SERVICE": "WMS",
        "VERSION": "1.1.1",
        "REQUEST": "GetMap",
        "LAYERS": layers,
        "STYLES": "",
        "SRS": "EPSG:4326",
        "BBOX": (
            f"{lon - delta_deg:.6f},{lat - delta_deg:.6f},"
            f"{lon + delta_deg:.6f},{lat + delta_deg:.6f}"
        ),
        "WIDTH": str(ancho_px),
        "HEIGHT": str(alto_px),
        "FORMAT": "image/png",
    }
    if fecha_catastro_hist and re.fullmatch(r"\d{4}-\d{2}-\d{2}", fecha_catastro_hist):
        params["TIME"] = fecha_catastro_hist
    return f"{base_url}?{urllib.parse.urlencode(params)}"


def _url_sede_catastro(ref_catastral: str) -> str:
    rc = ref_catastral.strip().upper()
    if not rc or rc == "SIN_REF" or not re.fullmatch(r"[0-9A-Z]{14,20}", rc):
        return ""
    return f"{SEDE_CATASTRO_CONSULTA_URL}?rc={urllib.parse.quote(rc)}"


def parsear_getfeatureinfo_ref_catastral(texto: str) -> str:
    """Extrae Referencia Catastral oficial desde respuesta WMS GetFeatureInfo."""
    if not texto:
        return ""
    m_param = _REGEX_RC_PARAM.search(texto)
    if m_param is not None:
        return m_param.group(1).upper()
    m_txt = _REGEX_RC_TEXTO.search(texto)
    if m_txt is not None:
        return m_txt.group(1).upper()
    return ""


def parsear_respuesta_wfs_parcela(
    xml_text: str,
    lat_fallback: float,
    lon_fallback: float,
    fecha_catastro_hist: str = "",
) -> ParcelaCatastral | None:
    """Parsea GML de INSPIRE WFS CP.CadastralParcel en GeoJSON RFC 7946 [lon, lat]."""
    if not xml_text or "<" not in xml_text or _REGEX_XML_PELIGROSO.search(xml_text):
        return None
    if len(xml_text.encode("utf-8", errors="ignore")) > _MAX_XML_BYTES:
        return None
    try:
        # DTD/ENTITY bloqueados arriba y tamaño acotado a _MAX_XML_BYTES.
        root = ET.fromstring(xml_text)  # noqa: S314
    except ET.ParseError:
        return None

    ref_cat = ""
    area_val: float | None = None
    coords_geojson: list[list[float]] = []

    for elem in root.iter():
        tag = elem.tag.lower()
        texto = (elem.text or "").strip()
        if not texto:
            continue
        if not ref_cat and (
            tag.endswith("nationalcadastralreference") or tag.endswith("localid")
        ):
            ref_cat = texto.upper()
        elif area_val is None and tag.endswith("areavalue"):
            parsed_area = _parsear_float_seguro(texto)
            if parsed_area is not None and parsed_area >= 0.0:
                area_val = round(parsed_area, 2)
        elif not coords_geojson and tag.endswith("poslist"):
            dim_raw = elem.attrib.get("srsDimension", "2").strip()
            stride = 3 if dim_raw == "3" else 2
            nums: list[float] = []
            for tok in texto.split():
                v = _parsear_float_seguro(tok)
                if v is None:
                    nums = []
                    break
                nums.append(v)
            if len(nums) >= stride * 3 and len(nums) % stride == 0:
                pares: list[list[float]] = []
                for idx in range(0, len(nums), stride):
                    a, b = nums[idx], nums[idx + 1]
                    if coord_en_murcia(a, b):
                        pares.append([round(b, 6), round(a, 6)])
                    elif coord_en_murcia(b, a):
                        pares.append([round(a, 6), round(b, 6)])
                if len(pares) >= 3:
                    if pares[0] != pares[-1]:
                        pares.append(list(pares[0]))
                    if len(pares) >= 4:
                        coords_geojson = pares

    if not coords_geojson:
        return None

    anillo = coords_geojson[:-1]
    c_lon = round(sum(pt[0] for pt in anillo) / len(anillo), 6)
    c_lat = round(sum(pt[1] for pt in anillo) / len(anillo), 6)
    if not coord_en_murcia(c_lat, c_lon):
        c_lat, c_lon = round(lat_fallback, 6), round(lon_fallback, 6)

    rc_final = ref_cat or "SIN_REF"
    return ParcelaCatastral(
        ref_catastral=rc_final,
        superficie_m2=area_val,
        geojson_polygon={"type": "Polygon", "coordinates": [coords_geojson]},
        centroide_lat=c_lat,
        centroide_lon=c_lon,
        wms_catastro_url=_url_wms_getmap(
            CATASTRO_WMS_URL, "Catastro", c_lat, c_lon, fecha_catastro_hist=fecha_catastro_hist
        ),
        wms_cartomur_url=_url_wms_getmap(CARTOMUR_ORTOFOTOS_WMS_URL, "ORTOFOTOS", c_lat, c_lon),
        wms_pnoa_url=_url_wms_getmap(IGN_PNOA_WMS_URL, "OI.OrthoimageCoverage", c_lat, c_lon),
        enlace_sede_catastro=_url_sede_catastro(rc_final),
        fuente_consulta="catastro_inspire_wfs",
        origen_cache=False,
    )


def _cache_vigente(creado_en_iso: str, es_positivo: bool) -> bool:
    if not creado_en_iso:
        return False
    try:
        dt = datetime.fromisoformat(creado_en_iso.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return False
    ttl = timedelta(days=_TTL_POSITIVO_DIAS if es_positivo else _TTL_NEGATIVO_DIAS)
    return (datetime.now(timezone.utc) - dt) <= ttl


class CatastroCacheClient:
    """Cliente cacheado con TTL, rate-limit y circuit breaker."""

    def __init__(
        self,
        db_path: Path = Path("estado/ecosistema.db"),
        intervalo_min_s: float = 0.65,
        transport: TextHttpTransportProtocol | None = None,
    ) -> None:
        self._conn: sqlite3.Connection = inicializar_db_ecosistema(db_path)
        self._intervalo_min_s = max(0.0, intervalo_min_s)
        self._transport: TextHttpTransportProtocol = transport or UrllibTextTransport()
        self._ultima_llamada_mono: float = 0.0
        self._fallos_red_seguidos: int = 0
        self._circuito_abierto: bool = False
        self.stats: dict[str, int] = {"cache_hit": 0, "wfs_ok": 0, "wms_fallback": 0, "miss": 0}

    def __enter__(self) -> CatastroCacheClient:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._conn.close()

    def _esperar_rate_limit(self) -> None:
        if self._ultima_llamada_mono <= 0 or self._intervalo_min_s <= 0:
            return
        espera = self._intervalo_min_s - (time.monotonic() - self._ultima_llamada_mono)
        if espera > 0:
            time.sleep(espera)

    def _leer_cache(self, cache_key: str) -> ParcelaCatastral | None | bool:
        """Devuelve ParcelaCatastral, None (negativo vigente) o False (miss/caducado)."""
        row = self._conn.execute(
            "SELECT payload_json, creado_en FROM cache_ogc WHERE cache_key = ?",
            (cache_key,),
        ).fetchone()
        if row is None:
            return False
        raw = str(row["payload_json"])
        creado = str(row["creado_en"])
        es_positivo = raw != "{}"
        if not _cache_vigente(creado, es_positivo):
            return False
        if not es_positivo:
            self.stats["cache_hit"] += 1
            return None
        try:
            decoded: object = json.loads(raw)
        except json.JSONDecodeError:
            return False
        if not isinstance(decoded, dict):
            return False
        poly = decoded.get("geojson_polygon")
        if not isinstance(poly, dict):
            return False
        sup = _parsear_float_seguro(decoded.get("superficie_m2"))
        c_lat = _parsear_float_seguro(decoded.get("centroide_lat"))
        c_lon = _parsear_float_seguro(decoded.get("centroide_lon"))
        if c_lat is None or c_lon is None:
            return False
        rc = str(decoded.get("ref_catastral") or "SIN_REF")
        self.stats["cache_hit"] += 1
        return ParcelaCatastral(
            ref_catastral=rc,
            superficie_m2=sup,
            geojson_polygon=poly,
            centroide_lat=c_lat,
            centroide_lon=c_lon,
            wms_catastro_url=str(decoded.get("wms_catastro_url") or ""),
            wms_cartomur_url=str(decoded.get("wms_cartomur_url") or ""),
            wms_pnoa_url=str(decoded.get("wms_pnoa_url") or ""),
            enlace_sede_catastro=str(decoded.get("enlace_sede_catastro") or _url_sede_catastro(rc)),
            fuente_consulta=str(decoded.get("fuente_consulta") or "cache"),
            origen_cache=True,
        )

    def _guardar_cache(self, cache_key: str, parcela: ParcelaCatastral | None) -> None:
        payload = json.dumps(parcela.to_dict(), ensure_ascii=False) if parcela is not None else "{}"
        servicio = parcela.fuente_consulta if parcela is not None else "catastro_sin_resultado"
        self._conn.execute(
            """
            INSERT OR REPLACE INTO cache_ogc (cache_key, servicio, payload_json, creado_en)
            VALUES (?, ?, ?, ?)
            """,
            (cache_key, servicio, payload, utc_now_iso()),
        )
        self._conn.commit()

    def _registrar_status(self, status: int) -> None:
        if status == 200 or status == 404:
            self._fallos_red_seguidos = 0
            return
        self._fallos_red_seguidos += 1
        if self._fallos_red_seguidos >= _MAX_FALLOS_SEGUIDOS:
            self._circuito_abierto = True

    def _consultar_wms_getfeatureinfo(
        self,
        lat: float,
        lon: float,
        fecha_catastro_hist: str,
    ) -> ParcelaCatastral | None:
        if self._circuito_abierto:
            return None
        self._esperar_rate_limit()
        d = 0.0005
        params = {
            "SERVICE": "WMS",
            "VERSION": "1.1.1",
            "REQUEST": "GetFeatureInfo",
            "LAYERS": "Catastro",
            "QUERY_LAYERS": "Catastro",
            "STYLES": "",
            "SRS": "EPSG:4326",
            "BBOX": f"{lon - d:.6f},{lat - d:.6f},{lon + d:.6f},{lat + d:.6f}",
            "WIDTH": "201",
            "HEIGHT": "201",
            "X": "100",
            "Y": "100",
            "INFO_FORMAT": "text/html",
        }
        status, body = self._transport.get_text(CATASTRO_WMS_URL, params, timeout_s=12.0)
        self._ultima_llamada_mono = time.monotonic()
        self._registrar_status(status)
        if status != 200:
            return None
        ref = parsear_getfeatureinfo_ref_catastral(body)
        if not ref:
            return None
        self.stats["wms_fallback"] += 1
        return ParcelaCatastral(
            ref_catastral=ref,
            superficie_m2=None,
            geojson_polygon={"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
            centroide_lat=round(lat, 6),
            centroide_lon=round(lon, 6),
            wms_catastro_url=_url_wms_getmap(
                CATASTRO_WMS_URL, "Catastro", lat, lon, fecha_catastro_hist=fecha_catastro_hist
            ),
            wms_cartomur_url=_url_wms_getmap(CARTOMUR_ORTOFOTOS_WMS_URL, "ORTOFOTOS", lat, lon),
            wms_pnoa_url=_url_wms_getmap(IGN_PNOA_WMS_URL, "OI.OrthoimageCoverage", lat, lon),
            enlace_sede_catastro=_url_sede_catastro(ref),
            fuente_consulta="catastro_wms_getfeatureinfo",
            origen_cache=False,
        )

    def consultar_parcela(
        self,
        lat: float,
        lon: float,
        fecha_catastro_hist: str = "",
    ) -> ParcelaCatastral | None:
        """Flujo: caché TTL -> WFS INSPIRE CP -> respaldo WMS GetFeatureInfo."""
        if not coord_en_murcia(lat, lon):
            return None
        cache_key = hash_estable(f"catastro|{lat:.5f}|{lon:.5f}|{fecha_catastro_hist}", 24)
        cached = self._leer_cache(cache_key)
        if cached is not False:
            return cached if isinstance(cached, ParcelaCatastral) else None
        if self._circuito_abierto:
            self.stats["miss"] += 1
            return None

        self._esperar_rate_limit()
        d = 0.00018
        params = {
            "service": "WFS",
            "version": "2.0.0",
            "request": "GetFeature",
            "TYPENAMES": "CP.CadastralParcel",
            "SRSNAME": "EPSG:4326",
            "BBOX": f"{lat - d:.6f},{lon - d:.6f},{lat + d:.6f},{lon + d:.6f},EPSG:4326",
            "COUNT": "1",
        }
        status, body = self._transport.get_text(CATASTRO_INSPIRE_WFS_URL, params, timeout_s=12.0)
        self._ultima_llamada_mono = time.monotonic()
        self._registrar_status(status)

        parcela: ParcelaCatastral | None = None
        if status == 200:
            parcela = parsear_respuesta_wfs_parcela(body, lat, lon, fecha_catastro_hist)
            if parcela is not None:
                self.stats["wfs_ok"] += 1
        if parcela is None and not self._circuito_abierto:
            parcela = self._consultar_wms_getfeatureinfo(lat, lon, fecha_catastro_hist)

        # Solo cachea negativo si ni WFS ni el respaldo WMS sufrieron fallos de red/5xx.
        if parcela is not None or (
            status == 200 and not self._circuito_abierto and self._fallos_red_seguidos == 0
        ):
            self._guardar_cache(cache_key, parcela)
        if parcela is None:
            self.stats["miss"] += 1
        return parcela


def obtener_parcela_catastro_wfs_cacheado(
    lat_s: str,
    lon_s: str,
    db_path: Path = Path("estado/ecosistema.db"),
    fecha_catastro_hist: str = "",
) -> str:
    """Drop-in directo para reemplazar `obtener_parcela_catastro_wfs` en salzillo_bot.py."""
    lat = _parsear_float_seguro(lat_s)
    lon = _parsear_float_seguro(lon_s)
    if lat is None or lon is None:
        return ""
    with CatastroCacheClient(db_path=db_path) as cliente:
        parcela = cliente.consultar_parcela(lat, lon, fecha_catastro_hist=fecha_catastro_hist)
        return parcela.to_geojson_str() if parcela is not None else ""


def obtener_resumen_cache_catastro(db_path: Path = Path("estado/ecosistema.db")) -> dict[str, int]:
    """Estadísticas compactas de la caché OGC para auditor_sistema.py."""
    conn = inicializar_db_ecosistema(db_path)
    try:
        rows = conn.execute(
            "SELECT servicio, COUNT(*) AS total FROM cache_ogc GROUP BY servicio"
        ).fetchall()
        return {str(r["servicio"]): int(r["total"]) for r in rows}
    finally:
        conn.close()