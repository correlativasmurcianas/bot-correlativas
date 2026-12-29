"""Equipo independiente de especialistas por plataforma (Fuente Cerrada + Visión + Tendencias).

Estándar de rigor clonado de Instagram (`Code.gs` + `auditor_ig.py` v5.x) de forma
autónoma para Facebook, YouTube Shorts, YouTube Largo 16:9, TikTok y Threads:
- Motor editorial compartido (`motor_editorial_rigor`):
  Paleógrafo [H1..Hn] -> Léxico murciano CONDICIONAL por familias -> Juez fail-closed.
- Ahorro de cuota IA: reutiliza el veredicto verificado del Juez evitando llamadas dobles.
- Medianas bayesianas, ranking UCB 80/20, Grid 3x3 y Collage Top 3 vs Peores 3 por red.
- Alcance protegido por plataforma:
  * Facebook (35-65+ Murcia): enlace UTM estrictamente en `primer_comentario_sugerido`
    (bloquea aprobación si se cuela URL en cuerpo), máx 4 hashtags y pregunta abierta.
  * TikTok: hook visual 0-1,5s, formato serie y aviso Creator Rewards (>=61s).
  * YouTube Shorts / Long 16:9: SEO por entidades locales + puente hacia suscripción y YPP.
  * Threads / X: foco en replies/reposts con pregunta patrimonial abierta.
- Observadores y piloto automático: acepta `memoria_editorial_prompt` por red y expone
  métricas estadísticas de confianza del Bandit para decidir `MANUAL | SEMIAUTOMATICO | PILOTO_AUTOMATICO`.

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore), ruff y tests_sistema.py.
"""

from __future__ import annotations

import importlib
import importlib.util
import io
import json
import math
import random
import re
import sqlite3
import statistics
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from ecosistema_contratos import (
    CTAS_POR_PLATAFORMA,
    PALETA_COFRADIAS_MURCIA,
    LLMRouterProtocol,
    PaletaCofradia,
    Plataforma,
    abrir_url_segura,
    construir_prompt_fuente_cerrada,
    crear_router_ia_comite,
    derechos_permite_imagen,
    derechos_permite_video_monetizable,
    hash_estable,
    obtener_paleta_cofradia,
    redactar_secretos,
    url_publica_segura,
    utc_now_iso,
)
from motor_editorial_rigor import (
    depurar_vocabulario_murciano_condicional,
    evaluar_reglas_deterministas,
    hay_texto_duplicado,
    limpiar_espacios_unicode,
    redactar_copy_plataforma_fuente_cerrada,
)
from radar_tendencias_y_visual_qa import obtener_tendencias_cache
from telegram_aprobacion_hub import (
    PropuestaAprobacion,
    crear_aprobacion_id,
    registrar_propuesta_para_revision,
)

TZ_MADRID = ZoneInfo("Europe/Madrid")

DIAS_SEMANA_ES: tuple[str, ...] = (
    "Lunes",
    "Martes",
    "Miércoles",
    "Jueves",
    "Viernes",
    "Sábado",
    "Domingo",
)

# Priors iniciales por plataforma (Europe/Madrid) hasta acumular métricas propias reales.
PRIORS_HORARIOS_PLATAFORMA: dict[Plataforma, tuple[tuple[int, int], ...]] = {
    Plataforma.FACEBOOK: ((1, 13), (2, 20), (3, 13), (6, 10), (6, 20), (0, 20)),
    Plataforma.YOUTUBE_SHORTS: ((1, 18), (3, 20), (4, 18), (5, 14), (6, 19), (0, 19)),
    Plataforma.YOUTUBE_LONG: ((4, 20), (5, 19), (6, 19), (2, 20)),
    Plataforma.TIKTOK: ((1, 19), (3, 21), (4, 19), (5, 14), (6, 21), (0, 19)),
    Plataforma.THREADS: ((0, 10), (1, 14), (2, 20), (3, 14), (4, 10), (6, 20)),
    Plataforma.X: ((0, 10), (2, 14), (4, 19), (6, 20)),
    Plataforma.INSTAGRAM: ((1, 20), (3, 20), (5, 19), (6, 20)),
}

_PATRONES_SLOP_LOCAL: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bcabe\s+destacar\b", re.IGNORECASE),
    re.compile(r"\btestigo\s+mudo\b", re.IGNORECASE),
    re.compile(r"\ben\s+el\s+marco\s+de\b", re.IGNORECASE),
    re.compile(r"\bmarc[oó]\s+un\s+antes\s+y\s+un\s+despu[eé]s\b", re.IGNORECASE),
    re.compile(r"\bsin\s+lugar\s+a\s+dudas\b", re.IGNORECASE),
    re.compile(r"\bpiedra\s+angular\b", re.IGNORECASE),
)

_REGEX_MARCADORES_SEMANA_SANTA = re.compile(
    r"\b(?:semana\s+santa|cofrad[ií]a|archicofrad[ií]a|hermandad|procesi[oó]n|procesional|"
    r"nazaren[oa]s?|penitent\w*|paso|trono|salzillo|colora[do]s?|moraos?|"
    r"viernes\s+de\s+dolores|s[aá]bado\s+de\s+pasi[oó]n|domingo\s+de\s+ramos|"
    r"lunes\s+santo|martes\s+santo|mi[eé]rcoles\s+santo|jueves\s+santo|viernes\s+santo|"
    r"s[aá]bado\s+santo|resurrecci[oó]n|cristo\s+del|virgen\s+de\s+las\s+angustias|"
    r"santo\s+sepulcro|dolorosa|ver[oó]nica|oraci[oó]n\s+en\s+el\s+huerto)\b",
    re.IGNORECASE,
)

_REGEX_OCR_SOSPECHOSO = re.compile(
    r"(?:\b(?:una|dos|tres|cuatro|cinco|seis|varias)\s+unidades\b|\[ilegible\]|\?\?\?)",
    re.IGNORECASE,
)

_REGEX_CTA_CLAVE = re.compile(
    r"(?:comenta\s+archivo|suscr[ií]bete\s+(?:para|al)|toca\s+el\s+enlace\s+de\s+la\s+bio|"
    r"sigue\s+el\s+hilo\s+para\s+ver|abre\s+el\s+hilo\s+completo)",
    re.IGNORECASE,
)

NOTA_MINIMA_AUDITOR_PLATAFORMA = 7.0
_MAX_THUMB_BYTES = 8_000_000


@dataclass(frozen=True, slots=True)
class PiezaBaseFuente:
    """Material fuente verificado procedente de Cola_Reels, Libro_Paginas, Salzillo o Videoteca."""

    origen_id: str
    origen_pestana: str
    titulo: str
    cofradia_o_tema: str
    fecha_doc: str
    fuente_documental: str
    texto_base: str
    derechos_uso: str
    es_video: bool = True
    duracion_s: float = 0.0
    preview_url: str = ""
    imagen_url: str = ""
    url_catalogo: str = ""


@dataclass(frozen=True, slots=True)
class SlotOptimo:
    """Día y hora propuestos por el Agente Analista propio de la plataforma."""

    slot_key: str
    weekday: int
    hora_bucket: int
    slot_utc_iso: str
    slot_madrid_str: str
    estrategia: str
    motivo: str


@dataclass(frozen=True, slots=True)
class ResultadoAuditoriaPlataforma:
    """Dictamen fail-closed del Agente Auditor."""

    aprobado: bool
    score_1_10: float
    motivo: str
    alertas: tuple[str, ...]


def _limpiar_espacios_unicode(texto: str) -> str:
    return limpiar_espacios_unicode(texto)


def _es_contexto_cofrade(pieza: PiezaBaseFuente) -> bool:
    """Distingue noticias de Semana Santa/Cofradías de fiestas parroquiales generales."""
    cuerpo = f"{pieza.titulo} {pieza.texto_base}"
    if _REGEX_MARCADORES_SEMANA_SANTA.search(cuerpo):
        return True
    cof = pieza.cofradia_o_tema.strip().lower()
    return any(
        k in cof
        for k in (
            "colorao", "salzillo", "moraos", "servitas", "sepulcro",
            "yacente", "resucitado", "rescate", "sangre", "misericordia",
            "esperanza", "perdon", "perdón", "caridad", "amparo", "refugio",
        )
    ) and any(
        tok in cuerpo.lower()
        for tok in ("cofrad", "hermandad", "procesi", "trono", "paso", "titular", "cristo", "virgen")
    )


def _resolver_paleta_segura(pieza: PiezaBaseFuente) -> tuple[PaletaCofradia, bool]:
    """Evita mapear fiestas patronales (ej. San Nicolás en diciembre) a Cristo del Amparo."""
    es_cofrade = _es_contexto_cofrade(pieza)
    if not es_cofrade:
        return PALETA_COFRADIAS_MURCIA["otros"], False
    paleta = obtener_paleta_cofradia(pieza.cofradia_o_tema)
    if paleta.key == "otros":
        paleta = obtener_paleta_cofradia(f"{pieza.titulo} {pieza.texto_base[:350]}")
    return paleta, True


def _hay_texto_duplicado(texto: str) -> bool:
    """Detecta párrafos o frases largas repetidas (como CTA duplicada)."""
    return hay_texto_duplicado(texto)


def mediana_bayesiana(valores: list[float], mediana_global: float, c_peso: int = 3) -> float:
    """Suavizado bayesiano idéntico al de auditor_ig.py v5.2 para evitar falsos líderes."""
    if not valores:
        return round(mediana_global, 2)
    med = statistics.median(valores)
    return round((med * len(valores) + mediana_global * c_peso) / (len(valores) + c_peso), 2)


def calcular_ucb_subformatos(metricas_por_subformato: dict[str, list[float]]) -> list[dict[str, object]]:
    """Ranking UCB 80/20 de subformatos propios de cada red."""
    todos = [v for vals in metricas_por_subformato.values() for v in vals]
    n_tot = max(1, len(todos))
    med_global = statistics.median(todos) if todos else 50.0
    salida: list[dict[str, object]] = []
    for subfmt, vals in metricas_por_subformato.items():
        if not vals:
            continue
        med_b = mediana_bayesiana(vals, med_global, c_peso=2)
        bonus = 65.0 * math.sqrt(math.log(n_tot + 1.0) / float(len(vals)))
        salida.append(
            {
                "subformato": subfmt,
                "muestras": len(vals),
                "mediana_bayesiana": med_b,
                "ucb": round(med_b + bonus, 2),
            }
        )
    salida.sort(key=lambda x: float(str(x["ucb"])), reverse=True)
    return salida


class BanditHorariosPlataforma:
    """Agente Analista: Bandit independiente de días y horas por plataforma."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        plataforma: Plataforma,
        *,
        ratio_exploracion: float = 0.20,
        seed: int | None = None,
    ) -> None:
        self._conn = conn
        self._plataforma = plataforma
        self._ratio_exploracion = max(0.05, min(ratio_exploracion, 0.50))
        self._rng = random.Random(seed)
        self._asegurar_priors()

    @staticmethod
    def construir_slot_key(plataforma: Plataforma, weekday: int, hora_bucket: int) -> str:
        return f"{plataforma.value}::d{weekday}::h{hora_bucket:02d}"

    def _asegurar_priors(self) -> None:
        ahora = utc_now_iso()
        priors = PRIORS_HORARIOS_PLATAFORMA.get(
            self._plataforma, PRIORS_HORARIOS_PLATAFORMA[Plataforma.FACEBOOK]
        )
        for weekday, hora in priors:
            key = self.construir_slot_key(self._plataforma, weekday, hora)
            self._conn.execute(
                """
                INSERT OR IGNORE INTO slot_bandit_plataforma
                (slot_key, plataforma, weekday, hora_bucket, alpha, beta, pulls, ultimo_update)
                VALUES (?, ?, ?, ?, 2.5, 1.5, 0, ?)
                """,
                (key, self._plataforma.value, weekday, hora, ahora),
            )
        for weekday in range(7):
            for hora in (10, 14, 19, 21):
                key = self.construir_slot_key(self._plataforma, weekday, hora)
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO slot_bandit_plataforma
                    (slot_key, plataforma, weekday, hora_bucket, alpha, beta, pulls, ultimo_update)
                    VALUES (?, ?, ?, ?, 1.2, 1.8, 0, ?)
                    """,
                    (key, self._plataforma.value, weekday, hora, ahora),
                )
        self._conn.commit()

    def resumen_confianza_piloto(self) -> dict[str, object]:
        """Mide cuánta evidencia real ha acumulado la plataforma antes de habilitar piloto automático."""
        rows = self._conn.execute(
            """
            SELECT alpha, beta, pulls
            FROM slot_bandit_plataforma
            WHERE plataforma = ?
            """,
            (self._plataforma.value,),
        ).fetchall()
        total_pulls = sum(int(r["pulls"]) for r in rows)
        tasas = [
            float(r["alpha"]) / max(float(r["alpha"]) + float(r["beta"]), 1e-9)
            for r in rows
            if int(r["pulls"]) > 0
        ]
        mejor_tasa = round(max(tasas), 4) if tasas else 0.0
        maduro = total_pulls >= 25 and len(tasas) >= 4 and mejor_tasa >= 0.55
        return {
            "plataforma": self._plataforma.value,
            "muestras_totales": total_pulls,
            "slots_observados": len(tasas),
            "mejor_tasa_esperada": mejor_tasa,
            "maduro_para_piloto": maduro,
        }

    def registrar_recompensa_slot(self, fecha_pub_utc: datetime, recompensa_0_1: float) -> None:
        """Actualiza día+hora real de esa plataforma con métricas propias (acotado 0..1)."""
        r_raw = float(recompensa_0_1)
        if not math.isfinite(r_raw):
            return
        r = max(0.0, min(r_raw, 1.0))
        dt_es = fecha_pub_utc.astimezone(TZ_MADRID)
        weekday = dt_es.weekday()
        hora_bucket = min(22, max(9, dt_es.hour))
        key = self.construir_slot_key(self._plataforma, weekday, hora_bucket)
        ahora = utc_now_iso()
        self._conn.execute(
            """
            INSERT OR IGNORE INTO slot_bandit_plataforma
            (slot_key, plataforma, weekday, hora_bucket, alpha, beta, pulls, ultimo_update)
            VALUES (?, ?, ?, ?, 1.5, 1.5, 0, ?)
            """,
            (key, self._plataforma.value, weekday, hora_bucket, ahora),
        )
        self._conn.execute(
            """
            UPDATE slot_bandit_plataforma
            SET alpha = alpha + ?, beta = beta + ?, pulls = pulls + 1, ultimo_update = ?
            WHERE slot_key = ?
            """,
            (r, 1.0 - r, ahora, key),
        )
        self._conn.commit()

    def elegir_slot_optimo(
        self,
        *,
        ahora_utc: datetime | None = None,
        separacion_min_horas: int = 12,
    ) -> SlotOptimo:
        """Elige mejor día+hora futuro sin colisiones (incluye estados de 1 y 2 fases)."""
        ref_utc = ahora_utc or datetime.now(timezone.utc)
        rows = self._conn.execute(
            """
            SELECT slot_key, weekday, hora_bucket, alpha, beta, pulls
            FROM slot_bandit_plataforma
            WHERE plataforma = ?
            ORDER BY slot_key ASC
            """,
            (self._plataforma.value,),
        ).fetchall()
        if not rows:
            raise RuntimeError(f"Sin slots en bandit para {self._plataforma.value}.")

        rows_ocup = self._conn.execute(
            """
            SELECT slot_propuesto_utc FROM telegram_aprobaciones
            WHERE plataforma = ? AND estado IN (
                'PENDIENTE_ENVIO', 'PENDIENTE_REVISION',
                'PENDIENTE_GUION_ENVIO', 'PENDIENTE_GUION', 'GUION_APROBADO',
                'PENDIENTE_VIDEO_ENVIO', 'PENDIENTE_VIDEO',
                'APROBADA', 'MODIFICADA_LISTA', 'PUBLICADA'
            )
            """,
            (self._plataforma.value,),
        ).fetchall()
        ocupados_ts: list[float] = []
        for ro in rows_ocup:
            try:
                dt_o = datetime.fromisoformat(str(ro["slot_propuesto_utc"]).replace("Z", "+00:00"))
                if dt_o.tzinfo is None:
                    dt_o = dt_o.replace(tzinfo=timezone.utc)
                ocupados_ts.append(dt_o.timestamp())
            except ValueError:
                continue

        explorar = self._rng.random() < self._ratio_exploracion
        puntuados: list[tuple[float, str, int, int, int]] = []
        for r in rows:
            alpha = max(0.1, float(r["alpha"]))
            beta = max(0.1, float(r["beta"]))
            pulls = int(r["pulls"])
            media = alpha / max(alpha + beta, 1e-9)
            muestra = self._rng.betavariate(alpha, beta)
            score = (muestra + (0.25 if pulls == 0 else 0.0)) if explorar else media
            puntuados.append((score, str(r["slot_key"]), int(r["weekday"]), int(r["hora_bucket"]), pulls))
        puntuados.sort(key=lambda x: x[0], reverse=True)

        ahora_es = ref_utc.astimezone(TZ_MADRID)
        for score, skey, wd, hb, pulls in puntuados:
            for delta_semana in range(0, 4):
                dias_hasta = (wd - ahora_es.weekday()) % 7 + delta_semana * 7
                fecha_es = (ahora_es + timedelta(days=dias_hasta)).date()
                cand_es = datetime(fecha_es.year, fecha_es.month, fecha_es.day, hb, 15, 0, tzinfo=TZ_MADRID)
                cand_utc = cand_es.astimezone(timezone.utc)
                if cand_utc <= ref_utc + timedelta(minutes=45):
                    continue
                cand_ts = cand_utc.timestamp()
                if any(abs(cand_ts - uts) < separacion_min_horas * 3600 for uts in ocupados_ts):
                    continue
                estrategia = "exploracion_20" if explorar else "explotacion_80"
                motivo = (
                    f"{DIAS_SEMANA_ES[wd]} {hb:02d}:15h ({self._plataforma.value}) · "
                    f"estrategia={estrategia} · score={score:.3f} (n={pulls})"
                )
                return SlotOptimo(
                    slot_key=skey,
                    weekday=wd,
                    hora_bucket=hb,
                    slot_utc_iso=cand_utc.replace(microsecond=0).isoformat(),
                    slot_madrid_str=cand_es.strftime("%Y-%m-%d %H:%M"),
                    estrategia=estrategia,
                    motivo=motivo,
                )

        fallback_es = (ahora_es + timedelta(days=1)).replace(hour=20, minute=15, second=0, microsecond=0)
        fallback_utc = fallback_es.astimezone(timezone.utc)
        return SlotOptimo(
            slot_key=self.construir_slot_key(self._plataforma, fallback_es.weekday(), 20),
            weekday=fallback_es.weekday(),
            hora_bucket=20,
            slot_utc_iso=fallback_utc.replace(microsecond=0).isoformat(),
            slot_madrid_str=fallback_es.strftime("%Y-%m-%d %H:%M"),
            estrategia="respaldo_seguro",
            motivo="Franja de respaldo por saturación temporal de cola.",
        )


def descargar_miniatura_segura_bytes(url: str, timeout_s: float = 12.0) -> bytes:
    """Descarga una miniatura real con SSRF/DNS, MIME image/* estricto y tope de 8 MB."""
    if not url or not url_publica_segura(url, verificar_dns=True):
        return b""
    req = urllib.request.Request(  # noqa: S310
        url,
        headers={"User-Agent": "LasCorrelativas-VisionAudit/2.0", "Accept": "image/*,*/*;q=0.8"},
        method="GET",
    )
    try:
        with abrir_url_segura(
            req,
            timeout_s=timeout_s,
            verificar_dns=True,
            permitir_redirects=True,
        ) as resp:
            if int(getattr(resp, "status", 0)) >= 400:
                return b""
            hdrs = getattr(resp, "headers", None)
            ctype = str(hdrs.get("Content-Type") or "").split(";", 1)[0].strip().lower() if hdrs is not None else ""
            if ctype and not ctype.startswith("image/") and ctype != "application/octet-stream":
                return b""
            buf = bytearray()
            while True:
                chunk = resp.read(131_072)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > _MAX_THUMB_BYTES:
                    return b""
            return bytes(buf) if len(buf) > 1500 else b""
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError):
        return b""


def _construir_collage_desde_bytes(
    top_imgs: list[tuple[bytes, str]],
    peores_imgs: list[tuple[bytes, str]],
) -> tuple[bytes, int]:
    """Construye collage 3x2 (Top 3 arriba / Peores 3 abajo) desde bytes reales."""
    if importlib.util.find_spec("PIL.Image") is None:
        return b"", 0
    try:
        pil_img = importlib.import_module("PIL.Image")
        pil_draw = importlib.import_module("PIL.ImageDraw")
    except Exception:
        return b"", 0
    new_fn = getattr(pil_img, "new", None)
    open_fn = getattr(pil_img, "open", None)
    draw_fn = getattr(pil_draw, "Draw", None)
    if not callable(new_fn) or not callable(open_fn) or not callable(draw_fn):
        return b"", 0

    cel_w, cel_h = 340, 420
    lienzo = new_fn("RGB", (cel_w * 3, cel_h * 2 + 54), (24, 24, 24))
    draw = draw_fn(lienzo)
    rect_fn = getattr(draw, "rectangle", None)
    text_fn = getattr(draw, "text", None)
    paste_fn = getattr(lienzo, "paste", None)
    save_fn = getattr(lienzo, "save", None)
    close_l = getattr(lienzo, "close", None)
    if not (callable(rect_fn) and callable(text_fn) and callable(paste_fn) and callable(save_fn)):
        return b"", 0

    cargadas = 0
    try:
        rect_fn([0, 0, cel_w * 3, 26], fill=(32, 92, 46))
        text_fn((12, 6), "TOP 3 MEJORES DE ESTA PLATAFORMA", fill=(255, 255, 255))
        rect_fn([0, cel_h + 27, cel_w * 3, cel_h + 53], fill=(120, 30, 30))
        text_fn((12, cel_h + 33), "3 PEORES DE ESTA PLATAFORMA", fill=(255, 255, 255))

        for fila_idx, grupo in enumerate((top_imgs[:3], peores_imgs[:3])):
            y_off = 27 if fila_idx == 0 else cel_h + 54
            for col_idx, (raw_b, etiqueta) in enumerate(grupo):
                x_off = col_idx * cel_w
                if raw_b:
                    try:
                        im_raw = open_fn(io.BytesIO(raw_b))
                        try:
                            conv_fn = getattr(im_raw, "convert", None)
                            if callable(conv_fn):
                                im = conv_fn("RGB")
                                th_fn = getattr(im, "thumbnail", None)
                                if callable(th_fn):
                                    th_fn((cel_w - 8, cel_h - 32))
                                sz = getattr(im, "size", (cel_w - 8, cel_h - 32))
                                iw = int(sz[0]) if isinstance(sz, tuple) and len(sz) >= 2 else cel_w - 8
                                paste_fn(im, (x_off + (cel_w - iw) // 2, y_off + 28))
                                cargadas += 1
                        finally:
                            c_i = getattr(im_raw, "close", None)
                            if callable(c_i):
                                c_i()
                    except Exception:
                        rect_fn([x_off + 8, y_off + 32, x_off + cel_w - 8, y_off + cel_h - 8], outline=(160, 80, 80))
                        text_fn((x_off + 64, y_off + 200), "MINIATURA NO LEGIBLE", fill=(220, 150, 150))
                else:
                    rect_fn([x_off + 8, y_off + 32, x_off + cel_w - 8, y_off + cel_h - 8], outline=(100, 100, 100))
                    text_fn((x_off + 80, y_off + 200), "SIN MINIATURA", fill=(180, 180, 180))
                rect_fn([x_off, y_off, x_off + cel_w, y_off + 24], fill=(10, 10, 10))
                text_fn((x_off + 6, y_off + 5), etiqueta[:44], fill=(255, 220, 140))

        buf = io.BytesIO()
        save_fn(buf, format="JPEG", quality=82)
        return buf.getvalue(), cargadas
    finally:
        if callable(close_l):
            close_l()


def construir_collage_top_vs_peores_bytes(
    rutas_top3: list[Path],
    rutas_peores3: list[Path],
) -> bytes:
    """Construye collage 3x2 desde rutas locales (retrocompatible)."""
    tops = [(rp.read_bytes() if rp.is_file() else b"", f"TOP#{i + 1}") for i, rp in enumerate(rutas_top3[:3])]
    peores = [(rp.read_bytes() if rp.is_file() else b"", f"PEOR#{i + 1}") for i, rp in enumerate(rutas_peores3[:3])]
    data, _ = _construir_collage_desde_bytes(tops, peores)
    return data


def construir_grid_3x3_bytes(
    imagenes_bytes: list[bytes],
    *,
    proporcion: str = "3:4",
) -> tuple[bytes, int]:
    """Monta escaparate Grid 3x3 real ('3:4' para IG/FB/TikTok o '16:9' para YT Long)."""
    if not imagenes_bytes:
        return b"", 0
    try:
        from PIL import Image
    except Exception:
        return b"", 0

    cw, ch = (360, 202) if proporcion == "16:9" else (280, 373)
    lienzo = Image.new("RGB", (cw * 3 + 12, ch * 3 + 12), (242, 238, 230))
    cargadas = 0
    ratio_obj = cw / float(ch)
    try:
        for idx, raw_b in enumerate(imagenes_bytes[:9]):
            if not raw_b:
                continue
            try:
                with Image.open(io.BytesIO(raw_b)) as im_raw:
                    im = im_raw.convert("RGB")
                    try:
                        w, h = im.size
                        if w <= 0 or h <= 0:
                            continue
                        if (w / float(h)) > ratio_obj:
                            nw = int(h * ratio_obj)
                            x0 = (w - nw) // 2
                            rec = im.crop((x0, 0, x0 + nw, h))
                        else:
                            nh = int(w / ratio_obj)
                            y0 = (h - nh) // 2
                            rec = im.crop((0, y0, w, y0 + nh))
                        try:
                            tile = rec.resize((cw, ch))
                            try:
                                col, row = idx % 3, idx // 3
                                lienzo.paste(tile, (col * (cw + 6), row * (ch + 6)))
                                cargadas += 1
                            finally:
                                tile.close()
                        finally:
                            rec.close()
                    finally:
                        im.close()
            except Exception:
                continue
        buf = io.BytesIO()
        lienzo.save(buf, format="JPEG", quality=82)
        return buf.getvalue(), cargadas
    finally:
        lienzo.close()


def _construir_url_utm(base_url: str, plataforma: Plataforma, origen_id: str, cofradia: str) -> str:
    txt = base_url.strip()
    if not txt or not url_publica_segura(txt, verificar_dns=False):
        return ""
    sep = "&" if "?" in txt else "?"
    slug_cof = re.sub(r"[^a-z0-9]+", "_", cofradia.lower()).strip("_")[:28] or "murcia"
    qs = urllib.parse.urlencode(
        {
            "utm_source": plataforma.value,
            "utm_medium": "organico",
            "utm_campaign": origen_id[:32],
            "utm_content": slug_cof,
        }
    )
    return f"{txt}{sep}{qs}"


def especialista_marketing_plataforma(
    pieza: PiezaBaseFuente,
    plataforma: Plataforma,
) -> dict[str, object]:
    """Agente Marketing/SEO: entidades, atribución UTM y ángulo específico de cada red."""
    paleta, es_cofrade = _resolver_paleta_segura(pieza)
    url_utm = _construir_url_utm(pieza.url_catalogo, plataforma, pieza.origen_id, paleta.key)
    tags_base = ["#Murcia", "#HistoriaDeMurcia", "#ArchivoMurciano"]
    if es_cofrade:
        tags_base.insert(1, "#SemanaSantaMurcia")
        if paleta.key != "otros":
            slug_tag = "#" + re.sub(r"[^A-Za-z0-9]", "", paleta.nombre.title())[:24]
            if len(slug_tag) > 4 and slug_tag not in tags_base:
                tags_base.append(slug_tag)
    else:
        tags_base.append("#PatrimonioMurcia")

    if "salzillo" in f"{pieza.cofradia_o_tema} {pieza.titulo} {pieza.texto_base}".lower():
        tags_base.append("#FranciscoSalzillo")

    etiqueta_tema = paleta.nombre if (es_cofrade and paleta.key != "otros") else "Patrimonio de Murcia"
    if plataforma == Plataforma.FACEBOOK:
        angulo = (
            f"Memoria local Murcia (35-65+): {etiqueta_tema} · enlace en primer comentario "
            "para proteger alcance orgánico."
        )
        max_tags = 4
    elif plataforma in (Plataforma.YOUTUBE_SHORTS, Plataforma.YOUTUBE_LONG):
        angulo = f"YouTube Search SEO: {etiqueta_tema} · {pieza.fecha_doc or 'Archivo'} · retención y suscripción YPP."
        max_tags = 6
    elif plataforma == Plataforma.TIKTOK:
        angulo = f"Retención rápida 0-1,5s + SEO entidades ({etiqueta_tema}, Murcia, {pieza.fecha_doc})."
        max_tags = 6
    else:
        angulo = f"Debate patrimonial en hilo documentado sobre {etiqueta_tema} ({pieza.fuente_documental})."
        max_tags = 6

    return {
        "angulo_marketing": angulo,
        "hashtags": tags_base[:max_tags],
        "cta": CTAS_POR_PLATAFORMA[plataforma],
        "url_utm": url_utm,
        "color_cofradia_hex": paleta.tunica_hex,
        "color_acento_hex": paleta.acento_hex,
        "color_fondo_hex": paleta.fondo_oscuro_hex,
        "es_contexto_semana_santa": es_cofrade,
    }


def _componer_copy_sin_duplicar_cta(
    hook: str,
    cuerpo: str,
    pregunta: str,
    cta: str,
    url_utm: str,
    tags_str: str,
    *,
    incluir_url_en_cuerpo: bool = True,
) -> str:
    hook_l = limpiar_espacios_unicode(hook)
    cuerpo_l = limpiar_espacios_unicode(cuerpo)
    pregunta_l = limpiar_espacios_unicode(pregunta)
    cta_l = limpiar_espacios_unicode(cta)

    if hook_l and cuerpo_l.lower().startswith(hook_l.lower()):
        hook_l = ""

    cuerpo_norm = re.sub(r"\s+", " ", cuerpo_l).lower()
    incluir_cta = bool(cta_l) and (
        cta_l.lower() not in cuerpo_norm and not _REGEX_CTA_CLAVE.search(cuerpo_norm)
    )
    if pregunta_l and pregunta_l.lower() in cuerpo_norm:
        pregunta_l = ""

    partes = [
        hook_l,
        cuerpo_l,
        pregunta_l,
        cta_l if incluir_cta else "",
        f"Más en: {url_utm}" if (incluir_url_en_cuerpo and url_utm) else "",
        tags_str,
    ]
    return "\n\n".join(p for p in partes if p)


def _resumir_tendencias_para_prompt(tendencias_dict: dict[str, object]) -> str:
    raw_v = tendencias_dict.get("videos_vistos")
    if not isinstance(raw_v, list) or not raw_v:
        return ""
    lineas: list[str] = []
    cambio_raw = str(tendencias_dict.get("cambio_detectado") or "").strip()
    if cambio_raw:
        lineas.append(f"CAMBIO_TENDENCIA: {cambio_raw[:160]}")
    for item in raw_v[:3]:
        if not isinstance(item, dict):
            continue
        hk = str(item.get("hook_0_2s") or "").strip()[:100]
        ret = str(item.get("mecanismo_retencion") or "").strip()[:120]
        ad = str(item.get("adaptacion_murcia") or "").strip()[:120]
        if hk or ret:
            lineas.append(f"- Hook:{hk} | Retención:{ret} | Adaptación:{ad}")
    return "\n".join(lineas)


def estratega_adaptar_pieza(
    pieza: PiezaBaseFuente,
    plataforma: Plataforma,
    marketing_info: dict[str, object],
    *,
    llm_router: LLMRouterProtocol | None = None,
    notas_editor: str = "",
    tendencias_resumen: str = "",
    memoria_editorial_prompt: str = "",
) -> dict[str, object]:
    """Redacta la adaptación usando `motor_editorial_rigor` (Paleógrafo + Léxico condicional + Juez)."""
    router = llm_router if llm_router is not None else crear_router_ia_comite()
    cta = str(marketing_info.get("cta") or CTAS_POR_PLATAFORMA[plataforma])
    tags = marketing_info.get("hashtags")
    tags_str = " ".join(str(t) for t in tags) if isinstance(tags, list) else "#Murcia #ArchivoMurciano"
    url_utm = str(marketing_info.get("url_utm") or "")
    # En Facebook, los enlaces externos en el feed penalizan el alcance orgánico.
    incluir_url = plataforma != Plataforma.FACEBOOK
    primer_comentario = (
        f"📂 Expediente completo, archivo gratuito y fuentes verificadas aquí: {url_utm}"
        if (plataforma == Plataforma.FACEBOOK and url_utm)
        else ""
    )

    if router is not None:
        res_ed = redactar_copy_plataforma_fuente_cerrada(
            plataforma=plataforma,
            titulo=pieza.titulo,
            cofradia_o_tema=pieza.cofradia_o_tema,
            fecha_doc=pieza.fecha_doc,
            fuente_documental=pieza.fuente_documental,
            texto_fuente=pieza.texto_base,
            notas_editor=notas_editor,
            tendencias_vistas=tendencias_resumen,
            memoria_editorial_prompt=memoria_editorial_prompt,
            nota_minima_juez=NOTA_MINIMA_AUDITOR_PLATAFORMA,
            llm_router=router,
        )
        if not res_ed.ok:
            return {
                "titulo": pieza.titulo[:140],
                "hook": "",
                "copy_cuerpo": "",
                "copy_completo": "",
                "primer_comentario_sugerido": primer_comentario,
                "origen_redaccion": f"rechazado_{res_ed.dictamen_juez.estado.lower()}",
                "dossier_fase1": res_ed.dossier_fase1,
                "lexico_condicional_activo": res_ed.lexico_condicional_activo,
                "dictamen_juez_estado": res_ed.dictamen_juez.estado,
                "dictamen_juez_motivo": res_ed.motivo_rechazo,
                "dictamen_juez_nota": res_ed.dictamen_juez.nota_1_10,
                "rechazado_fail_closed": True,
            }

        preg_extra = (
            "¿Conocías este episodio de la historia de Murcia? Cuéntanos en comentarios."
            if (
                plataforma in (Plataforma.FACEBOOK, Plataforma.THREADS)
                and "?" not in res_ed.copy_cuerpo
                and "¿" not in res_ed.copy_cuerpo
            )
            else ""
        )
        copy_full = _componer_copy_sin_duplicar_cta(
            res_ed.hook,
            res_ed.copy_cuerpo,
            preg_extra,
            cta,
            url_utm,
            tags_str,
            incluir_url_en_cuerpo=incluir_url,
        )
        return {
            "titulo": res_ed.titulo,
            "hook": res_ed.hook,
            "copy_cuerpo": res_ed.copy_cuerpo,
            "copy_completo": copy_full,
            "primer_comentario_sugerido": primer_comentario,
            "origen_redaccion": "ia_fuente_cerrada_verificada",
            "dossier_fase1": res_ed.dossier_fase1,
            "lexico_condicional_activo": res_ed.lexico_condicional_activo,
            "dictamen_juez_estado": res_ed.dictamen_juez.estado,
            "dictamen_juez_motivo": res_ed.dictamen_juez.motivo,
            "dictamen_juez_nota": res_ed.dictamen_juez.nota_1_10,
            "rechazado_fail_closed": False,
        }

    # Modo offline sin IA (tests/entornos sin claves): resumen literal sin invención.
    resumen_limpio = depurar_vocabulario_murciano_condicional(
        re.sub(r"\s+", " ", pieza.texto_base).strip()[:680],
        pieza.texto_base,
    )
    if plataforma == Plataforma.TIKTOK:
        hook_fb = f"MURCIA {pieza.fecha_doc[:4] or 'ARCHIVO'}: {pieza.titulo[:34].upper()}"[:50]
    elif plataforma == Plataforma.FACEBOOK:
        hook_fb = f"Un documento de {pieza.fecha_doc or 'Murcia'}: {pieza.titulo[:68]}"
    else:
        hook_fb = f"{pieza.titulo[:88]} ({pieza.fecha_doc or 'Archivo de Murcia'})"

    pregunta = (
        "¿Conocías este episodio de la historia de Murcia? Cuéntanos en comentarios."
        if plataforma in (Plataforma.FACEBOOK, Plataforma.THREADS, Plataforma.X)
        else ""
    )
    cuerpo_fb = (
        f"{resumen_limpio}\n\nFuente documental: {pieza.fuente_documental}"
        + (f" ({pieza.fecha_doc})." if pieza.fecha_doc else ".")
    )
    copy_full = _componer_copy_sin_duplicar_cta(
        hook_fb,
        cuerpo_fb,
        pregunta,
        cta,
        url_utm,
        tags_str,
        incluir_url_en_cuerpo=incluir_url,
    )
    return {
        "titulo": pieza.titulo[:140],
        "hook": hook_fb[:120],
        "copy_cuerpo": cuerpo_fb,
        "copy_completo": copy_full,
        "primer_comentario_sugerido": primer_comentario,
        "origen_redaccion": "determinista_fuente_cerrada",
        "dossier_fase1": "",
        "lexico_condicional_activo": False,
        "dictamen_juez_estado": "SIN_IA_OFFLINE",
        "dictamen_juez_motivo": "Resumen literal sin invención (modo offline sin router IA).",
        "rechazado_fail_closed": False,
    }


def auditar_pieza_plataforma(
    pieza: PiezaBaseFuente,
    adaptacion: dict[str, object],
    plataforma: Plataforma,
    *,
    llm_router: LLMRouterProtocol | None = None,
) -> ResultadoAuditoriaPlataforma:
    """Auditor fail-closed: derechos, duración, reglas deterministas y Juez de Fuente Cerrada."""
    if bool(adaptacion.get("rechazado_fail_closed", False)):
        mot_rej = str(adaptacion.get("dictamen_juez_motivo") or "Rechazado por motor de fuente cerrada.")
        return ResultadoAuditoriaPlataforma(
            aprobado=False,
            score_1_10=float(str(adaptacion.get("dictamen_juez_nota") or 0.0)),
            motivo=mot_rej,
            alertas=(mot_rej,),
        )

    alertas: list[str] = []
    bloqueo_duro = False
    score = 10.0

    if pieza.es_video and not derechos_permite_video_monetizable(pieza.derechos_uso):
        alertas.append(f"Derechos de vídeo insuficientes ({pieza.derechos_uso}).")
        bloqueo_duro = True
        score -= 6.0
    if not pieza.es_video and pieza.imagen_url and not derechos_permite_imagen(pieza.derechos_uso):
        alertas.append(f"Imagen protegida sin permiso ({pieza.derechos_uso}).")
        bloqueo_duro = True
        score -= 5.0

    if pieza.es_video and pieza.duracion_s > 0:
        if plataforma == Plataforma.YOUTUBE_SHORTS and pieza.duracion_s >= 60.0:
            alertas.append(f"Short excede 60s ({pieza.duracion_s:.1f}s).")
            bloqueo_duro = True
            score -= 5.0
        elif plataforma == Plataforma.FACEBOOK and (pieza.duracion_s < 3.0 or pieza.duracion_s > 90.0):
            alertas.append(f"Reel FB fuera de rango 3-90s ({pieza.duracion_s:.1f}s).")
            bloqueo_duro = True
            score -= 4.0
        elif plataforma == Plataforma.YOUTUBE_LONG and pieza.duracion_s < 480.0:
            alertas.append(f"Documental largo <8 min ({pieza.duracion_s:.1f}s).")
            bloqueo_duro = True
            score -= 4.0
        elif plataforma == Plataforma.TIKTOK and 55.0 <= pieza.duracion_s < 60.0:
            # Aviso no bloqueante: 4-5s más habilitan TikTok Creator Rewards.
            alertas.append(
                f"Aviso Creator Rewards: duración {pieza.duracion_s:.1f}s; alargar a >=61s para monetización nativa."
            )

    hook = str(adaptacion.get("hook") or "")
    copy_full = str(adaptacion.get("copy_completo") or "")
    if len(copy_full.strip()) < 40:
        alertas.append("Copy demasiado corto (<40 car.).")
        bloqueo_duro = True
        score -= 4.0
    if plataforma == Plataforma.TIKTOK and len(hook) > 55:
        alertas.append(f"Hook TikTok demasiado largo ({len(hook)} > 55 car.).")
        score -= 2.0

    dossier_f1 = str(adaptacion.get("dossier_fase1") or "")
    fuente_ref = f"{dossier_f1}\n\n{pieza.texto_base}".strip() if dossier_f1 else pieza.texto_base
    alertas_det, _, _ = evaluar_reglas_deterministas(
        copy_full,
        fuente_ref,
        fecha_doc=pieza.fecha_doc,
        contexto=plataforma.value,
        plataforma=plataforma,
    )
    if alertas_det:
        alertas.extend(alertas_det)
        bloqueo_duro = True
        score -= min(6.0, 2.5 * len(alertas_det))

    if bloqueo_duro:
        score_fin = round(max(0.0, min(score, 6.0)), 2)
        return ResultadoAuditoriaPlataforma(
            aprobado=False,
            score_1_10=score_fin,
            motivo=" | ".join(alertas[:5]),
            alertas=tuple(alertas),
        )

    ya_verificado_juez = str(adaptacion.get("dictamen_juez_estado") or "") == "VERIFICADO_OK"
    if ya_verificado_juez:
        raw_nj = adaptacion.get("dictamen_juez_nota")
        if isinstance(raw_nj, (int, float)) and not isinstance(raw_nj, bool):
            score = min(score, float(raw_nj))
    elif llm_router is None:
        score = min(score, 8.0)
    else:
        try:
            prompt_aud_usr = construir_prompt_fuente_cerrada(
                "Evalúa fidelidad documental, tono natural humano y pertinencia de hashtags.",
                [
                    ("FUENTE_REAL", fuente_ref, 3000),
                    ("COPY_GENERADO", copy_full, 1800),
                ],
                'SOLO JSON: {"aprobado":true,"nota_1_10":8.0,"motivo":"..."}',
            )
            vered = llm_router.generar_json(
                (
                    f"Auditor editorial estricto de {plataforma.value} en FUENTE CERRADA. "
                    "Penaliza cualquier invención, prenda/portador ausente en la fuente, dato raro de OCR, "
                    "frase repetida, tono robótico o hashtag ajeno al documento."
                ),
                prompt_aud_usr,
                tarea="auditar",
                max_tokens=500,
            )
            raw_n = vered.get("nota_1_10")
            nota_ia = float(raw_n) if isinstance(raw_n, (int, float)) and not isinstance(raw_n, bool) else 0.0
            if not bool(vered.get("aprobado", False)) or nota_ia < NOTA_MINIMA_AUDITOR_PLATAFORMA:
                alertas.append(str(vered.get("motivo") or f"Auditor IA rechazó el borrador ({nota_ia}/10)."))
                score = min(score, nota_ia if nota_ia > 0 else 5.0)
                bloqueo_duro = True
            else:
                score = min(score, nota_ia)
        except RuntimeError as exc_aud:
            alertas.append(
                f"FAIL-CLOSED: Juez IA sin respuesta ({redactar_secretos(str(exc_aud))[:100]})."
            )
            return ResultadoAuditoriaPlataforma(
                aprobado=False,
                score_1_10=0.0,
                motivo=" | ".join(alertas),
                alertas=tuple(alertas),
            )

    score_fin = round(max(0.0, min(score, 10.0)), 2)
    aprobado = (not bloqueo_duro) and score_fin >= NOTA_MINIMA_AUDITOR_PLATAFORMA
    motivo = "OK" if aprobado else (" | ".join(alertas[:5]) or f"Nota inferior al umbral {NOTA_MINIMA_AUDITOR_PLATAFORMA}")
    return ResultadoAuditoriaPlataforma(
        aprobado=aprobado,
        score_1_10=score_fin,
        motivo=motivo,
        alertas=tuple(alertas),
    )


def evaluar_y_enviar_a_telegram(
    conn: sqlite3.Connection,
    pieza: PiezaBaseFuente,
    plataforma: Plataforma,
    *,
    llm_router: LLMRouterProtocol | None = None,
    ahora_utc: datetime | None = None,
    notas_editor: str = "",
    memoria_editorial_prompt: str = "",
) -> dict[str, object]:
    """Ejecuta los especialistas independientes (Fuente Cerrada + Tendencias) y encola."""
    analista = BanditHorariosPlataforma(conn, plataforma)
    slot = analista.elegir_slot_optimo(ahora_utc=ahora_utc)
    marketing = especialista_marketing_plataforma(pieza, plataforma)
    tendencias_resumen = _resumir_tendencias_para_prompt(obtener_tendencias_cache(conn, plataforma))
    adaptacion = estratega_adaptar_pieza(
        pieza,
        plataforma,
        marketing,
        llm_router=llm_router,
        notas_editor=notas_editor,
        tendencias_resumen=tendencias_resumen,
        memoria_editorial_prompt=memoria_editorial_prompt,
    )
    auditoria = auditar_pieza_plataforma(pieza, adaptacion, plataforma, llm_router=llm_router)

    if not auditoria.aprobado:
        return {
            "aprobada_por_auditor": False,
            "plataforma": plataforma.value,
            "origen_id": pieza.origen_id,
            "score": auditoria.score_1_10,
            "motivo_rechazo": auditoria.motivo,
            "encolada_telegram": False,
        }

    aprobacion_id = crear_aprobacion_id(plataforma.value, pieza.origen_id)
    payload_completo: dict[str, object] = {
        "origen_pestana": pieza.origen_pestana,
        "origen_id": pieza.origen_id,
        "cofradia_o_tema": pieza.cofradia_o_tema,
        "fecha_doc": pieza.fecha_doc,
        "fuente_documental": pieza.fuente_documental,
        "es_video": pieza.es_video,
        "duracion_s": pieza.duracion_s,
        "imagen_url": pieza.imagen_url,
        "url_catalogo": pieza.url_catalogo,
        "titulo": adaptacion["titulo"],
        "hook": adaptacion["hook"],
        "copy_cuerpo": adaptacion["copy_cuerpo"],
        "copy_completo": adaptacion["copy_completo"],
        "primer_comentario_sugerido": adaptacion.get("primer_comentario_sugerido", ""),
        "origen_redaccion": adaptacion.get("origen_redaccion", ""),
        "dossier_fase1": adaptacion.get("dossier_fase1", ""),
        "lexico_condicional_activo": bool(adaptacion.get("lexico_condicional_activo", False)),
        "dictamen_juez_estado": adaptacion.get("dictamen_juez_estado", ""),
        "dictamen_juez_motivo": adaptacion.get("dictamen_juez_motivo", ""),
        "motivo_horario": slot.motivo,
        "slot_key": slot.slot_key,
        **marketing,
    }
    propuesta = PropuestaAprobacion(
        aprobacion_id=aprobacion_id,
        plataforma=plataforma.value,
        origen_id=pieza.origen_id,
        titulo=str(adaptacion["titulo"]),
        slot_propuesto_utc=slot.slot_utc_iso,
        slot_propuesto_madrid=slot.slot_madrid_str,
        preview_url=pieza.preview_url,
        derechos_uso=pieza.derechos_uso,
        score_auditor=auditoria.score_1_10,
        payload=payload_completo,
    )
    insertada = registrar_propuesta_para_revision(conn, propuesta)
    return {
        "aprobada_por_auditor": True,
        "aprobacion_id": aprobacion_id,
        "plataforma": plataforma.value,
        "origen_id": pieza.origen_id,
        "slot_propuesto_madrid": slot.slot_madrid_str,
        "motivo_horario": slot.motivo,
        "score": auditoria.score_1_10,
        "encolada_telegram": insertada,
        "payload": payload_completo,
        "hash_control": hash_estable(f"{aprobacion_id}|{slot.slot_utc_iso}", 12),
    }


def resumen_horarios_plataforma(conn: sqlite3.Connection, plataforma: Plataforma) -> list[dict[str, object]]:
    """Devuelve el ranking aprendido de días y horas propios de una plataforma."""
    rows = conn.execute(
        """
        SELECT weekday, hora_bucket, alpha, beta, pulls
        FROM slot_bandit_plataforma
        WHERE plataforma = ?
        """,
        (plataforma.value,),
    ).fetchall()
    ranking: list[dict[str, object]] = []
    for r in rows:
        alpha, beta = float(r["alpha"]), float(r["beta"])
        ranking.append(
            {
                "dia": DIAS_SEMANA_ES[int(r["weekday"])],
                "hora": f"{int(r['hora_bucket']):02d}:15",
                "tasa_esperada": round(alpha / max(alpha + beta, 1e-9), 4),
                "muestras": int(r["pulls"]),
            }
        )
    ranking.sort(key=lambda x: (float(str(x["tasa_esperada"])), int(str(x["muestras"]))), reverse=True)
    return ranking[:8]
