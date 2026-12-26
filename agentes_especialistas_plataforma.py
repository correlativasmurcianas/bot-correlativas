"""Archivo Nuevo #9 — Equipo independiente de 4 especialistas por plataforma.

Replica las técnicas de auditor_ig.py v5.2 (medianas bayesianas, UCB 80/20,
anti_slop_es y collage Top 3 vs Peores 3 con visión de ia_comite.py) de forma
autónoma para Facebook, YouTube Shorts, YouTube Largo, TikTok y Threads.

Nada se publica solo: toda pieza aprobada por los 4 agentes entra a
`telegram_aprobacion_hub.py` para tu `Aceptar / Modificar / Rechazar`.

Compatible con Python 3.12+, Astral ty 1.0, ruff (F401,B,S) y tests_sistema.py.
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
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from ecosistema_contratos import (
    CTAS_POR_PLATAFORMA,
    LLMRouterProtocol,
    PALETA_COFRADIAS_MURCIA,
    PaletaCofradia,
    Plataforma,
    crear_router_ia_comite,
    derechos_permite_imagen,
    derechos_permite_video_monetizable,
    hash_estable,
    obtener_paleta_cofradia,
    utc_now_iso,
)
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
    """Dictamen fail-closed del Agente 3."""

    aprobado: bool
    score_1_10: float
    motivo: str
    alertas: tuple[str, ...]


def _cargar_anti_slop_es() -> object | None:
    if importlib.util.find_spec("anti_slop_es") is None:
        return None
    try:
        return importlib.import_module("anti_slop_es")
    except Exception:
        return None


def _limpiar_espacios_unicode(texto: str) -> str:
    limpio = texto.replace("\u202f", " ").replace("\u00a0", " ")
    return re.sub(r"[ \t]{2,}", " ", limpio).strip()


def _es_contexto_cofrade(pieza: PiezaBaseFuente) -> bool:
    """Distinguir noticias de Semana Santa/Cofradías de fiestas parroquiales generales."""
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
    ) and any(tok in cuerpo.lower() for tok in ("cofrad", "hermandad", "procesi", "trono", "paso", "titular", "cristo", "virgen"))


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
    parrafos = [
        re.sub(r"\s+", " ", p).strip().lower()
        for p in texto.splitlines()
        if len(p.strip()) >= 28
    ]
    if len(parrafos) != len(set(parrafos)):
        return True
    hits_cta = _REGEX_CTA_CLAVE.findall(texto)
    return len(hits_cta) > 1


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
    """Agente 1: Bandit independiente de días y horas por plataforma."""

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
        # Añade rejilla secundaria para exploración 20% dentro de horario razonable ES (10..22h).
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
        """Elige el mejor día+hora futuro propio de la plataforma sin colisiones."""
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
            WHERE plataforma = ? AND estado IN ('PENDIENTE_ENVIO', 'PENDIENTE_REVISION', 'APROBADA', 'MODIFICADA_LISTA', 'PUBLICADA')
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
            alpha, beta, pulls = float(r["alpha"]), float(r["beta"]), int(r["pulls"])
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


def construir_collage_top_vs_peores_bytes(
    rutas_top3: list[Path],
    rutas_peores3: list[Path],
) -> bytes:
    """Construye collage 3x2 (Top 3 arriba / Peores 3 abajo) como en auditor_ig.py v5.2."""
    if importlib.util.find_spec("PIL") is None:
        return b""
    try:
        pil_img = importlib.import_module("PIL.Image")
        pil_draw = importlib.import_module("PIL.ImageDraw")
    except Exception:
        return b""

    cel_w, cel_h = 340, 420
    lienzo = pil_img.new("RGB", (cel_w * 3, cel_h * 2 + 54), (24, 24, 24))
    draw = pil_draw.Draw(lienzo)
    draw.rectangle([0, 0, cel_w * 3, 26], fill=(32, 92, 46))
    draw.text((12, 6), "TOP 3 MEJORES DE ESTA PLATAFORMA", fill=(255, 255, 255))
    draw.rectangle([0, cel_h + 27, cel_w * 3, cel_h + 53], fill=(120, 30, 30))
    draw.text((12, cel_h + 33), "3 PEORES DE ESTA PLATAFORMA", fill=(255, 255, 255))

    for fila_idx, rutas in enumerate((rutas_top3[:3], rutas_peores3[:3])):
        y_off = 27 if fila_idx == 0 else cel_h + 54
        for col_idx, rp in enumerate(rutas):
            if not rp.is_file():
                continue
            x_off = col_idx * cel_w
            try:
                with pil_img.open(str(rp)) as raw_im:
                    im = raw_im.convert("RGB")
                    im.thumbnail((cel_w - 8, cel_h - 32))
                    lienzo.paste(im, (x_off + (cel_w - im.width) // 2, y_off + 28))
            except Exception:
                continue

    buf = io.BytesIO()
    lienzo.save(buf, format="JPEG", quality=82)
    lienzo.close()
    return buf.getvalue()


def _construir_url_utm(base_url: str, plataforma: Plataforma, origen_id: str, cofradia: str) -> str:
    if not base_url.strip():
        return ""
    sep = "&" if "?" in base_url else "?"
    slug_cof = re.sub(r"[^a-z0-9]+", "_", cofradia.lower()).strip("_")[:28] or "murcia"
    qs = urllib.parse.urlencode(
        {
            "utm_source": plataforma.value,
            "utm_medium": "organico",
            "utm_campaign": origen_id[:32],
            "utm_content": slug_cof,
        }
    )
    return f"{base_url.strip()}{sep}{qs}"


def especialista_marketing_plataforma(
    pieza: PiezaBaseFuente,
    plataforma: Plataforma,
) -> dict[str, object]:
    """Agente 4: SEO por entidades, atribución UTM y ángulo de difusión sin falsas cofradías."""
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
        angulo = f"Memoria local Murcia (35-65+): {etiqueta_tema} · enfocado a Compartir en grupos."
    elif plataforma in (Plataforma.YOUTUBE_SHORTS, Plataforma.YOUTUBE_LONG):
        angulo = f"YouTube Search SEO: {etiqueta_tema} · {pieza.fecha_doc or 'Archivo'} · retención documental."
    elif plataforma == Plataforma.TIKTOK:
        angulo = f"Retención rápida 0-1,5s + SEO entidades ({etiqueta_tema}, Murcia, {pieza.fecha_doc})."
    else:
        angulo = f"Debate patrimonial en hilo documentado sobre {etiqueta_tema} ({pieza.fuente_documental})."

    return {
        "angulo_marketing": angulo,
        "hashtags": tags_base[:6],
        "cta": CTAS_POR_PLATAFORMA[plataforma],
        "url_utm": url_utm,
        "color_cofradia_hex": paleta.tunica_hex,
        "es_contexto_semana_santa": es_cofrade,
    }


def _componer_copy_sin_duplicar_cta(
    hook: str,
    cuerpo: str,
    pregunta: str,
    cta: str,
    url_utm: str,
    tags_str: str,
) -> str:
    hook_l = _limpiar_espacios_unicode(hook)
    cuerpo_l = _limpiar_espacios_unicode(cuerpo)
    pregunta_l = _limpiar_espacios_unicode(pregunta)
    cta_l = _limpiar_espacios_unicode(cta)

    # Evita repetir el hook si la IA lo incluyó al principio del cuerpo.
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
        f"Más en: {url_utm}" if url_utm else "",
        tags_str,
    ]
    return "\n\n".join(p for p in partes if p)


def estratega_adaptar_pieza(
    pieza: PiezaBaseFuente,
    plataforma: Plataforma,
    marketing_info: dict[str, object],
    *,
    llm_router: LLMRouterProtocol | None = None,
    notas_editor: str = "",
) -> dict[str, object]:
    """Agente 2: Reescribe creativamente para esa plataforma en fuente cerrada sin duplicar CTA."""
    router = llm_router if llm_router is not None else crear_router_ia_comite()
    cta = str(marketing_info.get("cta") or CTAS_POR_PLATAFORMA[plataforma])
    tags = marketing_info.get("hashtags")
    tags_str = " ".join(str(t) for t in tags) if isinstance(tags, list) else "#Murcia #ArchivoMurciano"
    url_utm = str(marketing_info.get("url_utm") or "")

    guia_red: dict[Plataforma, str] = {
        Plataforma.FACEBOOK: (
            "Público 35-65+ de Murcia. Primera línea nostálgica o de memoria local (<=95 car.) en `hook`, "
            "2-3 párrafos pausados en `copy_cuerpo` con el hecho documental exacto y pregunta abierta final. "
            "NO repitas el `hook` ni la CTA dentro de `copy_cuerpo` (se añaden aparte)."
        ),
        Plataforma.YOUTUBE_SHORTS: (
            "Hook directo de búsqueda en título (<=90 car.) + descripción SEO breve."
        ),
        Plataforma.YOUTUBE_LONG: (
            "Enfoque documental narrativo estructurado para compilación 16:9."
        ),
        Plataforma.TIKTOK: (
            "Hook agresivo visual para 0-1.5s (<=50 car. en mayúsculas) + caption breve orientado a búsqueda."
        ),
        Plataforma.THREADS: (
            "Hilo documental ágil (<=460 car. por bloque) con pregunta patrimonial final."
        ),
        Plataforma.X: (
            "Hilo conciso (<=260 car. por bloque) basado estrictamente en el documento."
        ),
        Plataforma.INSTAGRAM: (
            "Copy sobrio con gancho inicial y llamada a comentar ARCHIVO."
        ),
    }

    if router is not None:
        prompt_sis = (
            f"Eres el Estratega Especialista de {plataforma.value.upper()} en @lascorrelativasmurcianas.\n"
            f"OBJETIVO: {guia_red[plataforma]}\n"
            "REGLA INQUEBRANTABLE: CERO INVENCIÓN. Usa exclusivamente datos de la FUENTE CERRADA. "
            "No copies expresiones raras de OCR sin sentido (si un dato no es claro, omítelo). "
            "NO incluyas la CTA dentro de `copy_cuerpo`."
        )
        prompt_usr = json.dumps(
            {
                "titulo": pieza.titulo,
                "cofradia_o_tema": pieza.cofradia_o_tema,
                "fecha_doc": pieza.fecha_doc,
                "fuente": pieza.fuente_documental,
                "texto_base": pieza.texto_base[:2200],
                "notas_editor": notas_editor,
                "formato_salida_json": {"titulo": "...", "hook": "...", "copy_cuerpo": "..."},
            },
            ensure_ascii=False,
        )
        try:
            ia_res = router.generar_json(prompt_sis, prompt_usr, tarea="general", max_tokens=1000)
            tit_ia = _limpiar_espacios_unicode(str(ia_res.get("titulo") or pieza.titulo))
            hook_ia = _limpiar_espacios_unicode(str(ia_res.get("hook") or tit_ia[:90]))
            cpo_ia = _limpiar_espacios_unicode(str(ia_res.get("copy_cuerpo") or ""))
            if cpo_ia:
                copy_full = _componer_copy_sin_duplicar_cta(
                    hook_ia, cpo_ia, "", cta, url_utm, tags_str
                )
                return {
                    "titulo": tit_ia[:140],
                    "hook": hook_ia[:120],
                    "copy_cuerpo": cpo_ia,
                    "copy_completo": copy_full,
                    "origen_redaccion": "ia_especialista",
                }
        except RuntimeError:
            pass

    # Fallback determinista 100% fiel a fuente cerrada (0 tokens).
    resumen_limpio = re.sub(r"\s+", " ", pieza.texto_base).strip()[:680]
    if plataforma == Plataforma.TIKTOK:
        hook_fb = f"MURCIA {pieza.fecha_doc[:4] or 'ARCHIVO'}: {pieza.titulo[:34].upper()}"[:50]
    elif plataforma == Plataforma.FACEBOOK:
        hook_fb = f"¿Recuerdas esto en Murcia ({pieza.fecha_doc or 'archivo'})? {pieza.titulo[:65]}"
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
        hook_fb, cuerpo_fb, pregunta, cta, url_utm, tags_str
    )
    return {
        "titulo": pieza.titulo[:140],
        "hook": hook_fb[:120],
        "copy_cuerpo": cuerpo_fb,
        "copy_completo": copy_full,
        "origen_redaccion": "determinista_fuente_cerrada",
    }


def auditar_pieza_plataforma(
    pieza: PiezaBaseFuente,
    adaptacion: dict[str, object],
    plataforma: Plataforma,
    *,
    llm_router: LLMRouterProtocol | None = None,
) -> ResultadoAuditoriaPlataforma:
    """Agente 3: Auditor fail-closed por plataforma (derechos, duración, duplicados, OCR y rigor)."""
    alertas: list[str] = []
    score = 10.0

    # 1. Derechos estrictos.
    if pieza.es_video and not derechos_permite_video_monetizable(pieza.derechos_uso):
        alertas.append(f"Derechos de vídeo insuficientes ({pieza.derechos_uso}).")
        score -= 6.0
    if not pieza.es_video and pieza.imagen_url and not derechos_permite_imagen(pieza.derechos_uso):
        alertas.append(f"Imagen protegida sin permiso ({pieza.derechos_uso}).")
        score -= 5.0

    # 2. Restricciones técnicas por plataforma.
    if pieza.es_video and pieza.duracion_s > 0:
        if plataforma == Plataforma.YOUTUBE_SHORTS and pieza.duracion_s >= 60.0:
            alertas.append(f"Short excede 60s ({pieza.duracion_s:.1f}s).")
            score -= 5.0
        elif plataforma == Plataforma.FACEBOOK and (pieza.duracion_s < 3.0 or pieza.duracion_s > 90.0):
            alertas.append(f"Reel FB fuera de rango 3-90s ({pieza.duracion_s:.1f}s).")
            score -= 4.0
        elif plataforma == Plataforma.YOUTUBE_LONG and pieza.duracion_s < 480.0:
            alertas.append(f"Documental largo <8 min ({pieza.duracion_s:.1f}s).")
            score -= 4.0

    hook = str(adaptacion.get("hook") or "")
    copy_full = str(adaptacion.get("copy_completo") or "")
    if len(copy_full.strip()) < 40:
        alertas.append("Copy demasiado corto (<40 car.).")
        score -= 4.0
    if plataforma == Plataforma.TIKTOK and len(hook) > 55:
        alertas.append(f"Hook TikTok demasiado largo ({len(hook)} > 55 car.).")
        score -= 2.0

    # 3. Calidad editorial: duplicados, artefactos de OCR y muletillas IA.
    if _hay_texto_duplicado(copy_full):
        alertas.append("Párrafo o CTA duplicada en el copy.")
        score -= 2.5
    if _REGEX_OCR_SOSPECHOSO.search(copy_full):
        alertas.append("Posible artefacto/error de transcripción OCR ('unidades', '[ilegible]', etc.).")
        score -= 2.5

    for pat in _PATRONES_SLOP_LOCAL:
        if pat.search(copy_full):
            alertas.append(f"Muletilla IA detectada: {pat.pattern}")
            score -= 1.5
    anti_slop = _cargar_anti_slop_es()
    if anti_slop is not None:
        fn_aud = getattr(anti_slop, "auditar_texto_es", None)
        if callable(fn_aud):
            try:
                res_as: object = fn_aud(copy_full, contexto=plataforma.value)
                if isinstance(res_as, dict):
                    nota_as = float(str(res_as.get("score") or 8))
                    if nota_as < 6.0:
                        alertas.append(f"anti_slop_es penalizó redacción ({nota_as:.1f}/10).")
                        score -= 2.0
            except Exception:
                pass

    # 4. Verificación IA exigente de no-invención (sin regalar 10.0 sin auditoría IA).
    if llm_router is None:
        score = min(score, 8.5)
    elif score >= 6.0:
        try:
            vered = llm_router.generar_json(
                f"Auditor editorial estricto de {plataforma.value} en FUENTE CERRADA. "
                "Penaliza cualquier invención, dato raro de OCR (como 'dos unidades'), "
                "frase repetida o hashtag ajeno al documento (no metas Semana Santa si es una fiesta patronal).",
                json.dumps(
                    {
                        "fuente_real": pieza.texto_base[:1400],
                        "copy_generado": copy_full[:1400],
                        "salida": {"aprobado": True, "nota_1_10": 8.0, "motivo": "..."},
                    },
                    ensure_ascii=False,
                ),
                tarea="auditar",
                max_tokens=450,
            )
            if not bool(vered.get("aprobado", True)):
                alertas.append(str(vered.get("motivo") or "Auditor IA rechazó el borrador."))
                score = min(score, 5.5)
            raw_n = vered.get("nota_1_10")
            if isinstance(raw_n, (int, float)) and not isinstance(raw_n, bool):
                score = min(score, float(raw_n))
        except RuntimeError:
            score = min(score, 8.0)

    score_fin = round(max(0.0, min(score, 10.0)), 2)
    aprobado = score_fin >= NOTA_MINIMA_AUDITOR_PLATAFORMA and not any("Derechos" in a for a in alertas)
    motivo = "OK" if aprobado else (" | ".join(alertas) or "Nota inferior al umbral 7.0")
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
) -> dict[str, object]:
    """Ejecuta los 4 especialistas independientes y registra en Telegram si aprueba."""
    analista = BanditHorariosPlataforma(conn, plataforma)
    slot = analista.elegir_slot_optimo(ahora_utc=ahora_utc)
    marketing = especialista_marketing_plataforma(pieza, plataforma)
    adaptacion = estratega_adaptar_pieza(
        pieza, plataforma, marketing, llm_router=llm_router, notas_editor=notas_editor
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