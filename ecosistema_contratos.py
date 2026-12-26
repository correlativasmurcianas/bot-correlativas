"""Contratos estrictos compartidos para @lascorrelativasmurcianas.

Compatible con Python 3.12+, Astral ty 1.0 y tests_sistema.py.
Sin dependencias obligatorias fuera de la biblioteca estándar.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Protocol, TypedDict

META_GRAPH_VERSION: str = "v27.0"
META_GRAPH_BASE_URL: str = f"https://graph.facebook.com/{META_GRAPH_VERSION}"

# Parámetros y métricas prohibidos en Graph API v27.0 (deprecados/retirados).
META_V27_METRICAS_PROHIBIDAS: frozenset[str] = frozenset(
    {
        "total_video_consumption_rate",
        "impressions",
        "plays",
        "page_impressions_unique",
        "post_impressions_unique",
    }
)

META_V27_PARAMS_PROHIBIDOS: frozenset[str] = frozenset(
    {
        "ids",
        "date_format",
        "pretty",
        "debug",
        "method",
    }
)


class Plataforma(StrEnum):
    """Plataformas soportadas por el ecosistema omnicanal."""

    INSTAGRAM = "instagram"
    FACEBOOK = "facebook"
    YOUTUBE_SHORTS = "youtube_shorts"
    YOUTUBE_LONG = "youtube_long"
    TIKTOK = "tiktok"
    THREADS = "threads"


class ModoEditorial(StrEnum):
    """Los 7 estilos cinematográficos activos de LabEditorial.tsx."""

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
        """Comprueba coherencia geométrica del rectángulo seguro."""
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


# Recorte vertical 3:4 centrado dentro de 1080x1920 para la cuadrícula de Instagram.
IG_GRID_CROP_3_4 = ZonaSegura(
    lienzo_w=1080,
    lienzo_h=1920,
    safe_x=0,
    safe_y=240,
    safe_w=1080,
    safe_h=1440,
    aspecto=AspectoDestino.GRID_IG_3_4,
)

ZONAS_SEGURAS: dict[Plataforma, ZonaSegura] = {
    Plataforma.INSTAGRAM: ZonaSegura(
        lienzo_w=1080,
        lienzo_h=1920,
        safe_x=64,
        safe_y=270,
        safe_w=952,
        safe_h=1260,
        aspecto=AspectoDestino.VERTICAL_9_16,
    ),
    Plataforma.FACEBOOK: ZonaSegura(
        lienzo_w=1080,
        lienzo_h=1920,
        safe_x=64,
        safe_y=250,
        safe_w=952,
        safe_h=1280,
        aspecto=AspectoDestino.VERTICAL_9_16,
    ),
    Plataforma.YOUTUBE_SHORTS: ZonaSegura(
        lienzo_w=1080,
        lienzo_h=1920,
        safe_x=60,
        safe_y=220,
        safe_w=870,
        safe_h=1300,
        aspecto=AspectoDestino.VERTICAL_9_16,
    ),
    Plataforma.YOUTUBE_LONG: ZonaSegura(
        lienzo_w=1920,
        lienzo_h=1080,
        safe_x=96,
        safe_y=54,
        safe_w=1728,
        safe_h=972,
        aspecto=AspectoDestino.HORIZONTAL_16_9,
    ),
    Plataforma.TIKTOK: ZonaSegura(
        lienzo_w=1080,
        lienzo_h=1920,
        safe_x=72,
        safe_y=230,
        safe_w=840,
        safe_h=1240,
        aspecto=AspectoDestino.VERTICAL_9_16,
    ),
    Plataforma.THREADS: ZonaSegura(
        lienzo_w=1080,
        lienzo_h=1350,
        safe_x=64,
        safe_y=64,
        safe_w=952,
        safe_h=1222,
        aspecto=AspectoDestino.FEED_4_5,
    ),
}

CTAS_POR_PLATAFORMA: dict[Plataforma, str] = {
    Plataforma.INSTAGRAM: "Comenta ARCHIVO y te envío la ficha y el recorte en alta resolución por privado.",
    Plataforma.FACEBOOK: "Comenta ARCHIVO para recibir la lámina completa y compártelo con quien vivió esta Murcia.",
    Plataforma.YOUTUBE_SHORTS: "Suscríbete para la crónica completa. Enlace al expediente fijado en el primer comentario.",
    Plataforma.YOUTUBE_LONG: "Suscríbete al archivo, activa la campana y accede al catálogo de facsímiles en la descripción.",
    Plataforma.TIKTOK: "Guarda este documento y toca el enlace de la bio para descargar la serie histórica completa.",
    Plataforma.THREADS: "Sigue el hilo para ver los recortes originales de prensa y responde qué edificio reconoces.",
}


class RespuestaHttp(TypedDict):
    """Contrato normalizado de respuesta HTTP JSON."""

    status: int
    body: dict[str, object]


class HttpTransportProtocol(Protocol):
    """Abstracción inyectable para llamadas HTTP (facilita tests offline)."""

    def get_json(
        self,
        url: str,
        params: dict[str, str],
        headers: dict[str, str] | None = None,
        timeout_s: float = 20.0,
    ) -> RespuestaHttp: ...


class LLMRouterProtocol(Protocol):
    """Contrato mínimo compatible con ia_comite.py (opcional en ejecución)."""

    def generar_json(self, prompt_sistema: str, prompt_usuario: str) -> dict[str, object]: ...


@dataclass(frozen=True, slots=True)
class MetricaPublicacionIG:
    """Snapshot normalizado de métricas de una publicación de Instagram (v27.0)."""

    media_id: str
    permalink: str
    media_type: str
    media_product_type: str
    timestamp_iso: str
    modo_editorial: ModoEditorial
    subformato: str
    views: int
    reach: int
    profile_visits: int
    follows: int
    saved: int
    shares: int
    likes: int
    comments: int
    total_interactions: int
    datos_parciales: bool = False
    caption: str = ""

    def tasa_visita_perfil(self) -> float:
        """Proporción de cuentas alcanzadas que visitaron el perfil."""
        return self.profile_visits / max(self.reach, 1)

    def tasa_conversion_follow(self) -> float:
        """Conversión real del embudo: follows_post / profile_visits_post."""
        if self.profile_visits <= 0:
            return 0.0
        return min(self.follows / self.profile_visits, 1.0)

    def tasa_conversion_global(self) -> float:
        """Conversión total desde alcance hasta nuevo seguidor."""
        return self.follows / max(self.reach, 1)

    def tasa_guardados_compartidos(self) -> float:
        """Señal de retención cultural y distribución orgánica."""
        return (self.saved + self.shares) / max(self.reach, 1)

    def indice_rendimiento(self) -> float:
        """Puntuación compuesta acotada [0.0, 1.0] para alimentar el bandit."""
        if self.reach <= 0:
            return 0.0
        cvr_follow = self.tasa_conversion_follow()
        visita_rate = min(self.tasa_visita_perfil() / 0.12, 1.0)
        ss_rate = min(self.tasa_guardados_compartidos() / 0.08, 1.0)
        global_rate = min(self.tasa_conversion_global() / 0.03, 1.0)
        score = (
            0.35 * global_rate
            + 0.25 * cvr_follow
            + 0.25 * ss_rate
            + 0.15 * visita_rate
        )
        return max(0.0, min(score, 1.0))

    def to_dict(self) -> dict[str, object]:
        """Serializa la métrica de forma determinista para JSON/Sheets."""
        data = asdict(self)
        data["modo_editorial"] = self.modo_editorial.value
        data["cvr_visita_perfil"] = round(self.tasa_visita_perfil(), 6)
        data["cvr_follow_sobre_visita"] = round(self.tasa_conversion_follow(), 6)
        data["indice_rendimiento"] = round(self.indice_rendimiento(), 6)
        return data


@dataclass(frozen=True, slots=True)
class ComentarioAudiencia:
    """Comentario extraído para minería semántica y cola de captación ARCHIVO."""

    comment_id: str
    media_id: str
    username: str
    text: str
    timestamp_iso: str
    like_count: int = 0


@dataclass(frozen=True, slots=True)
class CeldaGridIG:
    """Representación de una portada en el escaparate 3x3 de Instagram."""

    media_id: str
    modo_editorial: ModoEditorial
    paleta_dominante: str
    ancho_px: int
    alto_px: int
    tiene_titulo_en_zona_3_4: bool
    luminancia_media: float
    ruta_imagen: str = ""
    es_reel: bool = True
    fijada: bool = False


@dataclass(frozen=True, slots=True)
class RecomendacionBandit:
    """Decisión emitida hacia lab_modos.py con trazabilidad 80/20."""

    fecha_iso: str
    estrategia: str  # "explotacion" | "exploracion"
    modo_editorial: ModoEditorial
    subformato: str
    puntuacion_muestreada: float
    tasa_media_esperada: float
    motivo: str
    ranking_completo: list[dict[str, object]] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "fecha_iso": self.fecha_iso,
            "estrategia": self.estrategia,
            "modo_editorial": self.modo_editorial.value,
            "subformato": self.subformato,
            "puntuacion_muestreada": round(self.puntuacion_muestreada, 6),
            "tasa_media_esperada": round(self.tasa_media_esperada, 6),
            "motivo": self.motivo,
            "ranking_completo": self.ranking_completo,
        }


def utc_now_iso() -> str:
    """Devuelve timestamp UTC en formato ISO 8601 sin microsegundos."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def validar_peticion_meta_v27(url: str, params: dict[str, str]) -> None:
    """Guardrail fail-closed contra endpoints o métricas prohibidas en v27.0."""
    if f"/{META_GRAPH_VERSION}/" not in url and not url.endswith(f"/{META_GRAPH_VERSION}"):
        raise ValueError(f"URL fuera de Meta Graph {META_GRAPH_VERSION}: {url}")
    for key in params:
        if key in META_V27_PARAMS_PROHIBIDOS:
            raise ValueError(f"Parámetro legado prohibido en Meta Graph v27.0: {key}")
    metric_raw = params.get("metric", "")
    if metric_raw:
        solicitadas = {m.strip() for m in metric_raw.split(",") if m.strip()}
        prohibidas = solicitadas.intersection(META_V27_METRICAS_PROHIBIDAS)
        if prohibidas:
            lista = ", ".join(sorted(prohibidas))
            raise ValueError(f"Métricas deprecadas en Meta Graph v27.0: {lista}")


def inicializar_db_ecosistema(db_path: Path) -> sqlite3.Connection:
    """Crea o abre la base SQLite local con esquema idempotente del ecosistema."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        PRAGMA journal_mode = WAL;
        PRAGMA foreign_keys = ON;

        CREATE TABLE IF NOT EXISTS metricas_ig (
            media_id TEXT PRIMARY KEY,
            permalink TEXT NOT NULL,
            media_type TEXT NOT NULL,
            media_product_type TEXT NOT NULL,
            timestamp_iso TEXT NOT NULL,
            modo_editorial TEXT NOT NULL,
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
            modo_editorial TEXT NOT NULL,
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
            media_id TEXT NOT NULL,
            comment_id TEXT NOT NULL,
            estado_envio TEXT NOT NULL DEFAULT 'pendiente',
            creado_en TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS cache_ogc (
            cache_key TEXT PRIMARY KEY,
            servicio TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            creado_en TEXT NOT NULL
        );
        """
    )
    conn.commit()
    return conn


def escribir_json_atomico(destino: Path, payload: dict[str, object]) -> None:
    """Escritura atómica para evitar JSON truncados en GitHub Actions."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = destino.with_suffix(destino.suffix + ".tmp")
    contenido = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
    tmp_path.write_text(contenido + "\n", encoding="utf-8")
    tmp_path.replace(destino)