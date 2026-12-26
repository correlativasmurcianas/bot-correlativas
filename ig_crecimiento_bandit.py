"""Pilar 1: Techo técnico en Instagram (de 400 a 10.000+ seguidores).

Incluye:
- Cliente Meta Graph API v27.0 fail-closed (sin endpoints/métricas legadas).
- Cálculo del embudo real: Alcance -> Visitas al Perfil -> Nuevos Seguidores.
- Algoritmo Multi-Armed Bandit (80% explotación / 20% exploración) Thompson Sampling.
- Minería semántica de comentarios y captura de disparadores 'ARCHIVO'.
- Auditoría visual del Grid 3x3 en recorte vertical 3:4 y Stories destacadas.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ecosistema_contratos import (
    IG_GRID_CROP_3_4,
    META_GRAPH_BASE_URL,
    CeldaGridIG,
    ComentarioAudiencia,
    HttpTransportProtocol,
    LLMRouterProtocol,
    MetricaPublicacionIG,
    ModoEditorial,
    RecomendacionBandit,
    RespuestaHttp,
    escribir_json_atomico,
    inicializar_db_ecosistema,
    utc_now_iso,
    validar_peticion_meta_v27,
)

# Métricas primarias v27.0 (views reemplaza impressions/plays).
METRICAS_IG_REELS_PRIMARIAS: tuple[str, ...] = (
    "views",
    "reach",
    "saved",
    "shares",
    "total_interactions",
    "profile_visits",
    "follows",
    "likes",
    "comments",
)

# Fallback seguro para tipos de medio donde profile_visits/follows no estén expuestos.
METRICAS_IG_FALLBACK: tuple[str, ...] = (
    "views",
    "reach",
    "saved",
    "shares",
    "total_interactions",
    "likes",
    "comments",
)

HIGHLIGHTS_RECOMENDADOS: tuple[str, ...] = (
    "EMPIEZA AQUÍ",
    "SALZILLO",
    "COFRADÍAS",
    "HEMEROTECA",
    "LIBROS",
)

# Diccionario patrimonial de Murcia para extracción determinista sin coste de tokens.
PATRONES_ENTIDADES_MURCIA: dict[str, str] = {
    r"\bsalzillo\b": "Francisco Salzillo",
    r"\bcolaraos?\b|\bsangre\b": "Archicofradía de la Sangre (Colaos)",
    r"\bmarra?os?\b|\bnazareno\b|\bjes[uú]s\b": "Cofradía de Jesús",
    r"\bcatedral\b": "Catedral de Murcia",
    r"\bsan\s+andres\b|\bsan\s+andr[eé]s\b": "Parroquia de San Andrés",
    r"\bsan\s+bartolom[eé]\b": "Parroquia de San Bartolomé",
    r"\bsan\s+nicol[aá]s\b": "Parroquia de San Nicolás",
    r"\bel\s+carmen\b|\bcarmen\b": "Barrio del Carmen",
    r"\btraper[ií]a\b": "Calle Trapería",
    r"\bplater[ií]a\b": "Calle Platería",
    r"\bmalec[oó]n\b": "Paseo del Malecón",
    r"\bsegura\b|\bpuente\s+viejo\b": "Río Segura / Puente Viejo",
    r"\bperd[oó]n\b": "Cofradía del Perdón",
    r"\besperanza\b": "Cofradía de la Esperanza",
    r"\bcaridad\b": "Cofradía de la Caridad",
    r"\bsanto\s+sepulcro\b|\bsepulcro\b": "Cofradía del Santo Sepulcro",
    r"\barchivo\b": "Trigger ARCHIVO",
    r"\bprotocolos?\b|\bnotari[ao]s?\b": "Protocolos Notariales",
    r"\bprensa\b|\bperi[oó]dico\b|\bhemeroteca\b": "Hemeroteca Murciana",
    r"\blibre\b|\blibro\b|\bfacs[ií]mil\b": "Publicación / Facsímil",
}

REGEX_TRIGGER_ARCHIVO = re.compile(r"\barchivo[s]?\b", re.IGNORECASE)
REGEX_PREGUNTA = re.compile(
    r"(\?|¿|\b(d[oó]nde|cu[aá]ndo|c[oó]mo|qui[eé]n|por\s+qu[eé]|qu[eé]\s+calle|existe|ten[eé]is|sab[eé]is)\b)",
    re.IGNORECASE,
)


class UrllibJsonTransport:
    """Transporte HTTP stdlib resiliente y sin dependencias externas."""

    def get_json(
        self,
        url: str,
        params: dict[str, str],
        headers: dict[str, str] | None = None,
        timeout_s: float = 20.0,
    ) -> RespuestaHttp:
        query = urllib.parse.urlencode(params)
        full_url = f"{url}?{query}" if query else url
        req = urllib.request.Request(full_url, headers=headers or {}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                raw = resp.read().decode("utf-8")
                decoded: object = json.loads(raw)
                body = decoded if isinstance(decoded, dict) else {"data": decoded}
                return {"status": int(resp.status), "body": body}
        except urllib.error.HTTPError as exc:
            raw_err = exc.read().decode("utf-8", errors="replace")
            try:
                decoded_err: object = json.loads(raw_err)
                body_err = decoded_err if isinstance(decoded_err, dict) else {"raw": raw_err}
            except json.JSONDecodeError:
                body_err = {"error": {"message": raw_err, "code": exc.code}}
            return {"status": int(exc.code), "body": body_err}


def _extraer_int(valor: object) -> int:
    if isinstance(valor, bool):
        return int(valor)
    if isinstance(valor, int):
        return valor
    if isinstance(valor, float):
        return int(valor)
    if isinstance(valor, str) and valor.isdigit():
        return int(valor)
    return 0


def _extraer_str(valor: object, default: str = "") -> str:
    return valor if isinstance(valor, str) else default


def _parsear_timestamp_iso(ts: str) -> datetime:
    normalizado = ts.strip()
    if normalizado.endswith("Z"):
        normalizado = normalizado[:-1] + "+00:00"
    # Meta devuelve a veces "+0000" sin dos puntos.
    if re.search(r"[+-]\d{4}$", normalizado):
        normalizado = normalizado[:-2] + ":" + normalizado[-2:]
    try:
        dt = datetime.fromisoformat(normalizado)
    except ValueError:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _inferir_modo_y_subformato(caption: str) -> tuple[ModoEditorial, str]:
    """Asigna modo de LabEditorial.tsx a partir de etiquetas o contenido del pie."""
    lower = caption.lower()
    if "[dossier_salzillo]" in lower or "salzillo" in lower:
        return (ModoEditorial.DOSSIER_SALZILLO, "zoom_obra_firma")
    if "[mapa_callejero]" in lower or "calle " in lower or "lindero" in lower:
        return (ModoEditorial.MAPA_CALLEJERO, "antes_despues_plano")
    if "[detalle_policromia]" in lower or "policrom" in lower or "talla" in lower:
        return (ModoEditorial.DETALLE_POLICROMIA, "macro_escultura")
    if "[misterio_archivo]" in lower or "misterio" in lower or "sabías" in lower:
        return (ModoEditorial.MISTERIO_ARCHIVO, "hook_pregunta")
    if "[comparativa]" in lower or "antes y después" in lower:
        return (ModoEditorial.COMPARATIVA_ANTES_DESPUES, "split_temporal")
    if "[protocolo]" in lower or "notarial" in lower or "escritura" in lower:
        return (ModoEditorial.TESTIMONIO_PROTOCOLO, "lectura_paleografica")
    return (ModoEditorial.CRONICA_HEMEROTECA, "recorte_prensa")


class MetaGraphV27Client:
    """Cliente de lectura Instagram Graph API v27.0 con guardrails fail-closed."""

    def __init__(
        self,
        ig_user_id: str,
        access_token: str,
        transport: HttpTransportProtocol | None = None,
    ) -> None:
        self._ig_user_id = ig_user_id.strip()
        self._access_token = access_token.strip()
        self._transport: HttpTransportProtocol = transport or UrllibJsonTransport()

    def _get_v27(self, path: str, params: dict[str, str]) -> RespuestaHttp:
        clean_path = path.lstrip("/")
        url = f"{META_GRAPH_BASE_URL}/{clean_path}"
        req_params = dict(params)
        req_params["access_token"] = self._access_token
        validar_peticion_meta_v27(url, req_params)
        return self._transport.get_json(url, req_params)

    def listar_medios_recientes(self, limit: int = 25) -> list[dict[str, object]]:
        """Obtiene medios recientes evitando batching /?ids= deprecado."""
        safe_limit = max(1, min(limit, 100))
        resp = self._get_v27(
            f"{self._ig_user_id}/media",
            {
                "fields": (
                    "id,caption,media_type,media_product_type,"
                    "permalink,timestamp,like_count,comments_count"
                ),
                "limit": str(safe_limit),
            },
        )
        if resp["status"] >= 400:
            raise RuntimeError(f"Error listando medios IG v27.0 ({resp['status']}): {resp['body']}")
        raw_data = resp["body"].get("data")
        if not isinstance(raw_data, list):
            return []
        medios: list[dict[str, object]] = []
        for item in raw_data:
            if isinstance(item, dict):
                medios.append(item)
        return medios

    def obtener_insights_medio(
        self,
        media_id: str,
        media_type: str,
    ) -> dict[str, int]:
        """Recupera insights del medio padre (nunca de hijos de carrusel)."""
        solicitadas = (
            METRICAS_IG_REELS_PRIMARIAS
            if media_type.upper() in {"VIDEO", "REELS", "CAROUSEL_ALBUM", "IMAGE"}
            else METRICAS_IG_FALLBACK
        )
        resp = self._get_v27(
            f"{media_id}/insights",
            {"metric": ",".join(solicitadas), "period": "lifetime"},
        )
        # Error 100 suele indicar métrica no disponible en ese tipo concreto de post.
        if resp["status"] >= 400:
            err_obj = resp["body"].get("error")
            err_code = err_obj.get("code") if isinstance(err_obj, dict) else None
            if err_code == 100:
                resp = self._get_v27(
                    f"{media_id}/insights",
                    {"metric": ",".join(METRICAS_IG_FALLBACK), "period": "lifetime"},
                )
        if resp["status"] >= 400:
            raise RuntimeError(
                f"Error insights IG v27.0 medio {media_id} ({resp['status']}): {resp['body']}"
            )
        resultado: dict[str, int] = {}
        raw_data = resp["body"].get("data")
        if not isinstance(raw_data, list):
            return resultado
        for entry in raw_data:
            if not isinstance(entry, dict):
                continue
            nombre = _extraer_str(entry.get("name"))
            values = entry.get("values")
            if isinstance(values, list) and values and isinstance(values[0], dict):
                resultado[nombre] = _extraer_int(values[0].get("value"))
        return resultado

    def listar_comentarios_medio(
        self,
        media_id: str,
        limit: int = 50,
    ) -> list[ComentarioAudiencia]:
        """Extrae comentarios públicos de una publicación."""
        safe_limit = max(1, min(limit, 100))
        resp = self._get_v27(
            f"{media_id}/comments",
            {
                "fields": "id,username,text,timestamp,like_count",
                "limit": str(safe_limit),
            },
        )
        if resp["status"] >= 400:
            raise RuntimeError(
                f"Error comentarios IG v27.0 medio {media_id} ({resp['status']}): {resp['body']}"
            )
        raw_data = resp["body"].get("data")
        if not isinstance(raw_data, list):
            return []
        salida: list[ComentarioAudiencia] = []
        for entry in raw_data:
            if not isinstance(entry, dict):
                continue
            cid = _extraer_str(entry.get("id"))
            txt = _extraer_str(entry.get("text"))
            if not cid or not txt:
                continue
            salida.append(
                ComentarioAudiencia(
                    comment_id=cid,
                    media_id=media_id,
                    username=_extraer_str(entry.get("username"), "anonimo"),
                    text=txt,
                    timestamp_iso=_extraer_str(entry.get("timestamp"), utc_now_iso()),
                    like_count=_extraer_int(entry.get("like_count")),
                )
            )
        return salida

    def sincronizar_metricas(
        self,
        limit: int = 25,
        horas_maduracion: int = 48,
        ahora_utc: datetime | None = None,
    ) -> list[MetricaPublicacionIG]:
        """Construye snapshots normalizados marcando piezas <48h como parciales."""
        referencia = ahora_utc or datetime.now(timezone.utc)
        corte = referencia - timedelta(hours=horas_maduracion)
        medios = self.listar_medios_recientes(limit=limit)
        metricas: list[MetricaPublicacionIG] = []
        for item in medios:
            media_id = _extraer_str(item.get("id"))
            media_type = _extraer_str(item.get("media_type"), "VIDEO")
            product_type = _extraer_str(item.get("media_product_type"), "REELS")
            if not media_id:
                continue
            ts_iso = _extraer_str(item.get("timestamp"), utc_now_iso())
            caption = _extraer_str(item.get("caption"))
            modo, subformato = _inferir_modo_y_subformato(caption)
            insights = self.obtener_insights_medio(media_id, media_type)
            dt_pub = _parsear_timestamp_iso(ts_iso)
            likes = insights.get("likes", _extraer_int(item.get("like_count")))
            comments = insights.get("comments", _extraer_int(item.get("comments_count")))
            total_inter = insights.get(
                "total_interactions",
                likes + comments + insights.get("saved", 0) + insights.get("shares", 0),
            )
            metricas.append(
                MetricaPublicacionIG(
                    media_id=media_id,
                    permalink=_extraer_str(item.get("permalink")),
                    media_type=media_type,
                    media_product_type=product_type,
                    timestamp_iso=ts_iso,
                    modo_editorial=modo,
                    subformato=subformato,
                    views=insights.get("views", 0),
                    reach=insights.get("reach", 0),
                    profile_visits=insights.get("profile_visits", 0),
                    follows=insights.get("follows", 0),
                    saved=insights.get("saved", 0),
                    shares=insights.get("shares", 0),
                    likes=likes,
                    comments=comments,
                    total_interactions=total_inter,
                    datos_parciales=dt_pub > corte,
                    caption=caption,
                )
            )
        return metricas


@dataclass(frozen=True, slots=True)
class BrazoBandit:
    """Estado Beta-Bernoulli de un modo + subformato editorial."""

    arm_key: str
    modo_editorial: ModoEditorial
    subformato: str
    alpha: float
    beta: float
    pulls: int
    recompensa_acumulada: float

    def media_esperada(self) -> float:
        return self.alpha / max(self.alpha + self.beta, 1e-9)

    def ucb_score(self, total_pulls: int) -> float:
        return self.media_esperada() + math.sqrt(
            (2.0 * math.log(max(total_pulls, 2))) / max(self.pulls, 1)
        )


CATALOGO_BRAZOS_INICIAL: tuple[tuple[ModoEditorial, str], ...] = (
    (ModoEditorial.CRONICA_HEMEROTECA, "recorte_prensa"),
    (ModoEditorial.DOSSIER_SALZILLO, "zoom_obra_firma"),
    (ModoEditorial.MAPA_CALLEJERO, "antes_despues_plano"),
    (ModoEditorial.DETALLE_POLICROMIA, "macro_escultura"),
    (ModoEditorial.MISTERIO_ARCHIVO, "hook_pregunta"),
    (ModoEditorial.COMPARATIVA_ANTES_DESPUES, "split_temporal"),
    (ModoEditorial.TESTIMONIO_PROTOCOLO, "lectura_paleografica"),
)


class BanditEditorial8020:
    """Multi-Armed Bandit con regla 80% explotación / 20% exploración."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        ratio_exploracion: float = 0.20,
        seed: int | None = None,
    ) -> None:
        self._conn = conn
        self._ratio_exploracion = max(0.05, min(ratio_exploracion, 0.50))
        self._rng = random.Random(seed)
        self._asegurar_brazos_iniciales()

    @staticmethod
    def construir_key(modo: ModoEditorial, subformato: str) -> str:
        return f"{modo.value}::{subformato.strip().lower()}"

    def _asegurar_brazos_iniciales(self) -> None:
        ahora = utc_now_iso()
        for modo, subformato in CATALOGO_BRAZOS_INICIAL:
            key = self.construir_key(modo, subformato)
            self._conn.execute(
                """
                INSERT OR IGNORE INTO bandit_arms
                (arm_key, modo_editorial, subformato, alpha, beta, pulls, recompensa_acumulada, ultimo_update)
                VALUES (?, ?, ?, 1.5, 1.5, 0, 0.0, ?)
                """,
                (key, modo.value, subformato, ahora),
            )
        self._conn.commit()

    def listar_brazos(self) -> list[BrazoBandit]:
        rows = self._conn.execute(
            """
            SELECT arm_key, modo_editorial, subformato, alpha, beta, pulls, recompensa_acumulada
            FROM bandit_arms
            ORDER BY arm_key ASC
            """
        ).fetchall()
        brazos: list[BrazoBandit] = []
        for row in rows:
            brazos.append(
                BrazoBandit(
                    arm_key=str(row["arm_key"]),
                    modo_editorial=ModoEditorial(str(row["modo_editorial"])),
                    subformato=str(row["subformato"]),
                    alpha=float(row["alpha"]),
                    beta=float(row["beta"]),
                    pulls=int(row["pulls"]),
                    recompensa_acumulada=float(row["recompensa_acumulada"]),
                )
            )
        return brazos

    def actualizar_con_metricas(self, metricas: list[MetricaPublicacionIG]) -> int:
        """Aplica recompensas de forma idempotente ignorando posts <48h."""
        actualizados = 0
        ahora = utc_now_iso()
        for met in metricas:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO metricas_ig (
                    media_id, permalink, media_type, media_product_type, timestamp_iso,
                    modo_editorial, subformato, views, reach, profile_visits, follows,
                    saved, shares, likes, comments, total_interactions, datos_parciales,
                    caption, actualizado_en
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    met.media_id,
                    met.permalink,
                    met.media_type,
                    met.media_product_type,
                    met.timestamp_iso,
                    met.modo_editorial.value,
                    met.subformato,
                    met.views,
                    met.reach,
                    met.profile_visits,
                    met.follows,
                    met.saved,
                    met.shares,
                    met.likes,
                    met.comments,
                    met.total_interactions,
                    1 if met.datos_parciales else 0,
                    met.caption,
                    ahora,
                ),
            )
            if met.datos_parciales or met.reach <= 0:
                continue
            ya_aplicado = self._conn.execute(
                "SELECT 1 FROM bandit_aplicados WHERE media_id = ?",
                (met.media_id,),
            ).fetchone()
            if ya_aplicado is not None:
                continue
            key = self.construir_key(met.modo_editorial, met.subformato)
            recompensa = met.indice_rendimiento()
            # Asegura existencia incluso si aparece un subformato nuevo desde Sheets.
            self._conn.execute(
                """
                INSERT OR IGNORE INTO bandit_arms
                (arm_key, modo_editorial, subformato, alpha, beta, pulls, recompensa_acumulada, ultimo_update)
                VALUES (?, ?, ?, 1.5, 1.5, 0, 0.0, ?)
                """,
                (key, met.modo_editorial.value, met.subformato, ahora),
            )
            self._conn.execute(
                """
                UPDATE bandit_arms
                SET alpha = alpha + ?,
                    beta = beta + ?,
                    pulls = pulls + 1,
                    recompensa_acumulada = recompensa_acumulada + ?,
                    ultimo_update = ?
                WHERE arm_key = ?
                """,
                (recompensa, 1.0 - recompensa, recompensa, ahora, key),
            )
            self._conn.execute(
                """
                INSERT INTO bandit_aplicados (media_id, arm_key, recompensa, aplicado_en)
                VALUES (?, ?, ?, ?)
                """,
                (met.media_id, key, recompensa, ahora),
            )
            actualizados += 1
        self._conn.commit()
        return actualizados

    def recomendar_siguiente(self) -> RecomendacionBandit:
        """Selecciona el siguiente modo respetando 80% explotación / 20% exploración."""
        brazos = self.listar_brazos()
        if not brazos:
            raise RuntimeError("No hay brazos inicializados en el bandit editorial.")
        total_pulls = sum(b.pulls for b in brazos)
        muestras: list[tuple[BrazoBandit, float]] = [
            (b, self._rng.betavariate(b.alpha, b.beta)) for b in brazos
        ]
        explorar = total_pulls < len(brazos) or self._rng.random() < self._ratio_exploracion
        if explorar:
            elegido, score_muestra = max(
                muestras,
                key=lambda par: (
                    1 if par[0].pulls == 0 else 0,
                    par[0].ucb_score(total_pulls) * 0.5 + par[1] * 0.5,
                ),
            )
            estrategia = "exploracion"
            motivo = (
                "Fase 20% exploración: se prioriza subformato con menor muestra o mayor potencial UCB."
            )
        else:
            elegido, score_muestra = max(
                muestras,
                key=lambda par: (par[0].media_esperada(), par[1]),
            )
            estrategia = "explotacion"
            motivo = (
                "Fase 80% explotación: se selecciona el líder en conversión alcance->perfil->follow."
            )
        ranking: list[dict[str, object]] = [
            {
                "arm_key": b.arm_key,
                "modo_editorial": b.modo_editorial.value,
                "subformato": b.subformato,
                "pulls": b.pulls,
                "media_esperada": round(b.media_esperada(), 4),
                "muestra_thompson": round(muestra, 4),
            }
            for b, muestra in sorted(muestras, key=lambda par: par[0].media_esperada(), reverse=True)
        ]
        return RecomendacionBandit(
            fecha_iso=utc_now_iso(),
            estrategia=estrategia,
            modo_editorial=elegido.modo_editorial,
            subformato=elegido.subformato,
            puntuacion_muestreada=score_muestra,
            tasa_media_esperada=elegido.media_esperada(),
            motivo=motivo,
            ranking_completo=ranking,
        )


def _limpiar_texto_guion(texto: str) -> str:
    return re.sub(r"\s+", " ", texto).strip()


def minar_comentarios_audiencia(
    conn: sqlite3.Connection,
    comentarios: list[ComentarioAudiencia],
    llm_router: LLMRouterProtocol | None = None,
) -> dict[str, object]:
    """Extrae dudas reales, entidades murcianas y triggers ARCHIVO (Pilar 6)."""
    ahora = utc_now_iso()
    contador_entidades: Counter[str] = Counter()
    preguntas_destacadas: list[dict[str, object]] = []
    nuevos_leads_archivo = 0

    for com in comentarios:
        texto = _limpiar_texto_guion(com.text)
        es_archivo = bool(REGEX_TRIGGER_ARCHIVO.search(texto))
        es_pregunta = bool(REGEX_PREGUNTA.search(texto))
        entidades: list[str] = []
        for patron, etiqueta in PATRONES_ENTIDADES_MURCIA.items():
            if re.search(patron, texto, re.IGNORECASE):
                entidades.append(etiqueta)
                contador_entidades[etiqueta] += 1
        tema = entidades[0] if entidades else ("lead_archivo" if es_archivo else "general")
        conn.execute(
            """
            INSERT OR REPLACE INTO comentarios_minados (
                comment_id, media_id, username, text, timestamp_iso,
                es_trigger_archivo, es_pregunta, entidades_json, tema_detectado, procesado_en
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                com.comment_id,
                com.media_id,
                com.username,
                texto,
                com.timestamp_iso,
                1 if es_archivo else 0,
                1 if es_pregunta else 0,
                json.dumps(entidades, ensure_ascii=False),
                tema,
                ahora,
            ),
        )
        if es_archivo:
            digest = hashlib.sha256(
                f"instagram::{com.username.lower()}::{com.media_id}".encode("utf-8")
            ).hexdigest()[:20]
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO leads_archivo (
                    lead_key, plataforma, username, media_id, comment_id, estado_envio, creado_en
                ) VALUES (?, 'instagram', ?, ?, ?, 'pendiente', ?)
                """,
                (digest, com.username, com.media_id, com.comment_id, ahora),
            )
            if cursor.rowcount > 0:
                nuevos_leads_archivo += 1
        if es_pregunta and len(texto) >= 12:
            preguntas_destacadas.append(
                {
                    "comment_id": com.comment_id,
                    "media_id": com.media_id,
                    "pregunta": texto,
                    "tema": tema,
                    "likes": com.like_count,
                }
            )
    conn.commit()

    preguntas_destacadas.sort(key=lambda x: _extraer_int(x.get("likes")), reverse=True)
    ideas_guion: list[dict[str, object]] = []
    if llm_router is not None and preguntas_destacadas:
        prompt_usuario = json.dumps(
            {
                "preguntas_top": preguntas_destacadas[:10],
                "entidades_top": contador_entidades.most_common(8),
            },
            ensure_ascii=False,
        )
        try:
            llm_out = llm_router.generar_json(
                "Eres guionista documental de Semana Santa e historia de Murcia. "
                "Devuelve JSON con clave 'ideas_guion' (lista de objetos con titulo, hook, entidad).",
                prompt_usuario,
            )
            raw_ideas = llm_out.get("ideas_guion")
            if isinstance(raw_ideas, list):
                ideas_guion = [i for i in raw_ideas if isinstance(i, dict)]
        except RuntimeError:
            ideas_guion = []

    if not ideas_guion:
        for pregunta in preguntas_destacadas[:5]:
            tema_p = _extraer_str(pregunta.get("tema"), "Historia de Murcia")
            txt_p = _extraer_str(pregunta.get("pregunta"))
            ideas_guion.append(
                {
                    "titulo": f"Archivo responde: {tema_p}",
                    "hook": f"Nos preguntasteis: «{txt_p[:110]}» — esto dice el documento original.",
                    "entidad": tema_p,
                    "origen": "heuristica_local",
                }
            )

    return {
        "fecha_iso": ahora,
        "total_comentarios": len(comentarios),
        "nuevos_leads_archivo": nuevos_leads_archivo,
        "total_preguntas": len(preguntas_destacadas),
        "entidades_top": [
            {"entidad": ent, "menciones": cnt}
            for ent, cnt in contador_entidades.most_common(10)
        ],
        "preguntas_top": preguntas_destacadas[:10],
        "ideas_guion": ideas_guion,
    }


def auditar_grid_3x4(
    celdas: list[CeldaGridIG],
    highlights_actuales: list[str],
) -> dict[str, object]:
    """Audita el escaparate 3x3 en recorte vertical 3:4 y Stories destacadas."""
    recientes = celdas[:9]
    alertas: list[str] = []
    puntaje = 100
    crop_ratio_esperado = IG_GRID_CROP_3_4.safe_w / IG_GRID_CROP_3_4.safe_h  # 0.75

    for idx, celda in enumerate(recientes):
        pos = idx + 1
        if celda.ancho_px <= 0 or celda.alto_px <= 0:
            alertas.append(f"Celda {pos} ({celda.media_id}): dimensiones inválidas.")
            puntaje -= 10
            continue
        ratio = celda.ancho_px / celda.alto_px
        # Válidos: 9:16 (0.5625) con zona segura 3:4 o nativo 3:4 (0.75) / 4:5 (0.8).
        if not (0.52 <= ratio <= 0.85):
            alertas.append(
                f"Celda {pos} ({celda.media_id}): relación {ratio:.2f} incompatible con grid 3:4 ({crop_ratio_esperado:.2f})."
            )
            puntaje -= 10
        if not celda.tiene_titulo_en_zona_3_4:
            alertas.append(
                f"Celda {pos} ({celda.media_id}): texto principal fuera de zona segura 3:4 (y=240..1680)."
            )
            puntaje -= 10
        if not (0.18 <= celda.luminancia_media <= 0.78):
            alertas.append(
                f"Celda {pos} ({celda.media_id}): luminancia {celda.luminancia_media:.2f} extrema (riesgo de portada ilegible)."
            )
            puntaje -= 6
        # Comprobar alternancia con vecino horizontal (izquierda) y vertical (arriba).
        if idx % 3 != 0:
            vecino_izq = recientes[idx - 1]
            if vecino_izq.modo_editorial == celda.modo_editorial:
                alertas.append(
                    f"Celdas {idx}-{pos}: repiten modo editorial '{celda.modo_editorial.value}' en la misma fila."
                )
                puntaje -= 7
            if vecino_izq.paleta_dominante == celda.paleta_dominante:
                alertas.append(
                    f"Celdas {idx}-{pos}: repiten paleta dominante '{celda.paleta_dominante}' adyacente."
                )
                puntaje -= 5
        if idx >= 3:
            vecino_sup = recientes[idx - 3]
            if vecino_sup.paleta_dominante == celda.paleta_dominante:
                alertas.append(
                    f"Celdas {idx - 2}-{pos}: repiten paleta '{celda.paleta_dominante}' en la misma columna."
                )
                puntaje -= 4

    highlights_norm = {h.strip().upper() for h in highlights_actuales if h.strip()}
    faltantes = [h for h in HIGHLIGHTS_RECOMENDADOS if h not in highlights_norm]
    if faltantes:
        alertas.append(f"Stories destacadas ausentes recomendadas: {', '.join(faltantes)}.")
        puntaje -= min(len(faltantes) * 4, 16)

    fijadas = sum(1 for c in recientes if c.fijada)
    if fijadas < 3 and len(recientes) >= 3:
        alertas.append(f"Solo {fijadas}/3 publicaciones fijadas en la fila superior del perfil.")
        puntaje -= (3 - fijadas) * 3

    return {
        "fecha_iso": utc_now_iso(),
        "score_escaparate": max(0, puntaje),
        "recorte_objetivo": f"{IG_GRID_CROP_3_4.safe_w}x{IG_GRID_CROP_3_4.safe_h} (3:4)",
        "celdas_auditadas": len(recientes),
        "highlights_faltantes": faltantes,
        "publicaciones_fijadas": fijadas,
        "alertas": alertas,
        "aprobado": max(0, puntaje) >= 75,
    }


def resumen_embudo(metricas: list[MetricaPublicacionIG]) -> dict[str, object]:
    """Agrega el embudo global Alcance -> Visitas al Perfil -> Nuevos Seguidores."""
    alcance = sum(m.reach for m in metricas)
    visitas = sum(m.profile_visits for m in metricas)
    follows = sum(m.follows for m in metricas)
    views = sum(m.views for m in metricas)
    return {
        "fecha_iso": utc_now_iso(),
        "publicaciones_analizadas": len(metricas),
        "publicaciones_maduras": sum(1 for m in metricas if not m.datos_parciales),
        "views_totales": views,
        "alcance_total": alcance,
        "visitas_perfil_totales": visitas,
        "nuevos_seguidores_totales": follows,
        "cvr_visita_sobre_alcance": round(visitas / max(alcance, 1), 6),
        "cvr_follow_sobre_visita": round(follows / max(visitas, 1), 6),
        "cvr_follow_sobre_alcance": round(follows / max(alcance, 1), 6),
        "detalle_posts": [m.to_dict() for m in metricas],
    }


def ejecutar_ciclo_ig(
    db_path: Path,
    salida_dir: Path,
    ig_user_id: str,
    access_token: str,
    limit: int = 25,
    highlights_actuales: list[str] | None = None,
    transport: HttpTransportProtocol | None = None,
) -> dict[str, object]:
    """Ejecuta el ciclo completo del Pilar 1 y escribe artefactos JSON atómicos."""
    conn = inicializar_db_ecosistema(db_path)
    try:
        cliente = MetaGraphV27Client(ig_user_id, access_token, transport=transport)
        metricas = cliente.sincronizar_metricas(limit=limit)
        bandit = BanditEditorial8020(conn)
        nuevos_updates = bandit.actualizar_con_metricas(metricas)
        recomendacion = bandit.recomendar_siguiente()

        todos_comentarios: list[ComentarioAudiencia] = []
        for met in metricas[:10]:
            if met.comments > 0:
                todos_comentarios.extend(cliente.listar_comentarios_medio(met.media_id))
        mineria = minar_comentarios_audiencia(conn, todos_comentarios)
        embudo = resumen_embudo(metricas)

        celdas_inferidas: list[CeldaGridIG] = [
            CeldaGridIG(
                media_id=m.media_id,
                modo_editorial=m.modo_editorial,
                paleta_dominante=m.modo_editorial.value,
                ancho_px=1080,
                alto_px=1920 if m.media_product_type.upper() == "REELS" else 1350,
                tiene_titulo_en_zona_3_4=True,
                luminancia_media=0.45,
                es_reel=m.media_product_type.upper() == "REELS",
                fijada=False,
            )
            for m in metricas[:9]
        ]
        auditoria = auditar_grid_3x4(celdas_inferidas, highlights_actuales or [])

        escribir_json_atomico(salida_dir / "bandit_recomendacion.json", recomendacion.to_dict())
        escribir_json_atomico(salida_dir / "ig_embudo.json", embudo)
        escribir_json_atomico(salida_dir / "ig_mineria_comentarios.json", mineria)
        escribir_json_atomico(salida_dir / "ig_auditoria_grid.json", auditoria)

        return {
            "actualizaciones_bandit": nuevos_updates,
            "recomendacion": recomendacion.to_dict(),
            "embudo": embudo,
            "mineria": mineria,
            "auditoria_grid": auditoria,
        }
    finally:
        conn.close()


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Motor Pilar 1: Embudo IG v27.0, Bandit 80/20, minería y auditoría 3:4."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--salida-dir", type=Path, default=Path("estado"))
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument(
        "--highlights",
        type=str,
        default="",
        help="Lista separada por comas de Stories destacadas actuales.",
    )
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    ig_user_id = os.environ.get("IG_USER_ID", "").strip()
    access_token = os.environ.get("META_ACCESS_TOKEN", "").strip()
    if not ig_user_id or not access_token:
        raise SystemExit("Faltan variables de entorno IG_USER_ID y/o META_ACCESS_TOKEN.")
    highlights = [h.strip() for h in str(args.highlights).split(",") if h.strip()]
    resultado = ejecutar_ciclo_ig(
        db_path=Path(args.db),
        salida_dir=Path(args.salida_dir),
        ig_user_id=ig_user_id,
        access_token=access_token,
        limit=int(args.limit),
        highlights_actuales=highlights,
    )
    print(json.dumps({"ok": True, "actualizaciones_bandit": resultado["actualizaciones_bandit"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())