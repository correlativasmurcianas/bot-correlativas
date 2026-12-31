"""Piloto aislado: cerebro de agentes determinista.

No toca código de producción ni Sheets/Drive. Es un prototipo que muestra
cómo orquestar llamadas a ia_comite con presupuesto, trazas, juez separado,
paralelismo, caché y reintentos, sin frameworks conversacionales.

Uso:
    python cerebro_agentes.py --demo
    python cerebro_agentes.py --benchmark
"""

from __future__ import annotations

import argparse
import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any, Callable

# Integración opcional con ia_comite (no obligatoria para el piloto).
_IA_COMITE: Any = None
try:
    import ia_comite as _IA_COMITE  # type: ignore[import-not-found]
except Exception:
    _IA_COMITE = None


# ---------------------------------------------------------------------
# Presupuesto y trazas
# ---------------------------------------------------------------------


@dataclass
class PresupuestoLlamadas:
    max_llamadas: int = 8
    max_tokens: int = 12000
    max_segundos: float = 120.0
    llamadas_usadas: int = 0
    tokens_usados: int = 0
    inicio: float = field(default_factory=time.time)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def puede_llamar(self, tokens_estimados: int = 1000) -> bool:
        with self._lock:
            if self.llamadas_usadas >= self.max_llamadas:
                return False
            if self.tokens_usados + tokens_estimados > self.max_tokens:
                return False
            if time.time() - self.inicio > self.max_segundos:
                return False
            return True

    def registrar(self, tokens: int) -> None:
        with self._lock:
            self.llamadas_usadas += 1
            self.tokens_usados += tokens

    def resumen(self) -> dict[str, Any]:
        with self._lock:
            return {
                "llamadas": f"{self.llamadas_usadas}/{self.max_llamadas}",
                "tokens": f"{self.tokens_usados}/{self.max_tokens}",
                "tiempo_s": round(time.time() - self.inicio, 2),
            }


@dataclass
class TrazaPieza:
    pieza_id: str
    prompt_hash: str
    proveedor: str
    tiempo_ms: float
    tokens_estimados: int
    ok: bool
    intentos: int = 1
    error: str = ""

    def a_dict(self) -> dict[str, Any]:
        return {
            "pieza": self.pieza_id,
            "proveedor": self.proveedor,
            "tiempo_ms": round(self.tiempo_ms, 1),
            "tokens": self.tokens_estimados,
            "ok": self.ok,
            "intentos": self.intentos,
            "error": self.error[:120],
        }


# ---------------------------------------------------------------------
# Caché en memoria con TTL
# ---------------------------------------------------------------------


class CachePiezas:
    """Caché en memoria keyed por hash de (pieza_id, contexto). TTL configurable."""

    def __init__(self, ttl_s: float = 300.0, max_items: int = 256):
        self.ttl = ttl_s
        self.max_items = max_items
        self._data: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _clave(pieza_id: str, contexto: dict[str, Any]) -> str:
        h = hashlib.sha256()
        h.update(pieza_id.encode("utf-8"))
        try:
            h.update(json.dumps(contexto, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8"))
        except Exception:
            h.update(repr(contexto).encode("utf-8"))
        return h.hexdigest()

    def get(self, pieza_id: str, contexto: dict[str, Any]) -> Any:
        k = self._clave(pieza_id, contexto)
        with self._lock:
            hit = self._data.get(k)
            if hit is None:
                return None
            ts, val = hit
            if time.time() - ts > self.ttl:
                self._data.pop(k, None)
                return None
            return val

    def set(self, pieza_id: str, contexto: dict[str, Any], valor: Any) -> None:
        k = self._clave(pieza_id, contexto)
        with self._lock:
            if len(self._data) >= self.max_items:
                # Evict oldest
                oldest = min(self._data.items(), key=lambda kv: kv[1][0])[0]
                self._data.pop(oldest, None)
            self._data[k] = (time.time(), valor)

    def limpiar(self) -> None:
        with self._lock:
            self._data.clear()


# ---------------------------------------------------------------------
# Juez de calidad mejorado
# ---------------------------------------------------------------------


class JuezCalidad:
    """Juez separado: valida esquema, tipos, no-vacío y longitud mínima."""

    def __init__(
        self,
        umbral_minimo: float = 0.6,
        min_longitud_str: int = 1,
        tipos_esperados: dict[str, type] | None = None,
    ):
        self.umbral = umbral_minimo
        self.min_longitud_str = min_longitud_str
        self.tipos_esperados = tipos_esperados or {}

    def evaluar(
        self,
        respuesta: Any,
        claves_requeridas: tuple[str, ...] = (),
        validador: Callable[[dict[str, Any]], bool] | None = None,
    ) -> tuple[bool, str]:
        if not isinstance(respuesta, dict):
            return False, "no es dict"
        faltantes = [k for k in claves_requeridas if k not in respuesta or respuesta[k] is None]
        if faltantes:
            return False, f"faltan claves: {faltantes}"
        vacios = []
        for k in claves_requeridas:
            v = respuesta.get(k)
            if isinstance(v, str) and len(v.strip()) < self.min_longitud_str:
                vacios.append(k)
            elif v is None:
                vacios.append(k)
        if vacios:
            return False, f"claves vacías: {vacios}"
        # Tipos esperados
        for k, t in self.tipos_esperados.items():
            if k in respuesta and respuesta[k] is not None and not isinstance(respuesta[k], t):
                return False, f"tipo incorrecto en {k}: esperado {t.__name__}"
        if validador is not None:
            try:
                if not bool(validador(respuesta)):
                    return False, "validador falló"
            except Exception as exc:
                return False, f"validador excepción: {type(exc).__name__}"
        return True, "ok"


# ---------------------------------------------------------------------
# Reintento con backoff exponencial
# ---------------------------------------------------------------------


def _reintentar(
    fn: Callable[[dict[str, Any]], Any],
    contexto: dict[str, Any],
    max_intentos: int = 3,
    base_delay_s: float = 0.5,
) -> tuple[Any, int, str]:
    """Devuelve (resultado, intentos_usados, error_ultimo)."""
    ultimo_error = ""
    for intento in range(1, max_intentos + 1):
        try:
            res = fn(contexto)
            return res, intento, ""
        except Exception as exc:
            ultimo_error = f"{type(exc).__name__}: {str(exc)[:120]}"
            if intento < max_intentos:
                time.sleep(base_delay_s * (2 ** (intento - 1)))
    return None, max_intentos, ultimo_error


# ---------------------------------------------------------------------
# Orquestador determinista mejorado
# ---------------------------------------------------------------------


class OrquestadorDeterminista:
    """Orquestador determinista con presupuesto, trazas, juez, caché, paralelismo y reintentos.

    No usa frameworks conversacionales. Cada pieza es una función que
    recibe un contexto y devuelve un dict. El orquestador controla el
    orden, el presupuesto, la validación, el paralelismo y la caché.
    """

    def __init__(
        self,
        presupuesto: PresupuestoLlamadas | None = None,
        juez: JuezCalidad | None = None,
        cache: CachePiezas | None = None,
        max_workers: int = 4,
        max_intentos: int = 2,
    ):
        self.presupuesto = presupuesto or PresupuestoLlamadas()
        self.juez = juez or JuezCalidad()
        self.cache = cache or CachePiezas()
        self.max_workers = max(1, max_workers)
        self.max_intentos = max(1, max_intentos)
        self.trazas: list[TrazaPieza] = []
        self.estado: dict[str, Any] = {}
        self._lock = threading.Lock()
        self._proveedor_actual: str = "desconocido"

    def _registrar_traza(self, traza: TrazaPieza) -> None:
        with self._lock:
            self.trazas.append(traza)

    def ejecutar_pieza(
        self,
        pieza_id: str,
        fn: Callable[..., Any],
        contexto: dict[str, Any],
        claves_requeridas: tuple[str, ...] = (),
        tokens_estimados: int = 1000,
        usar_cache: bool = True,
        validador: Callable[[dict[str, Any]], bool] | None = None,
    ) -> Any:
        # Caché
        if usar_cache:
            cached = self.cache.get(pieza_id, contexto)
            if cached is not None:
                traza = TrazaPieza(
                    pieza_id=pieza_id,
                    prompt_hash="",
                    proveedor="cache",
                    tiempo_ms=0.0,
                    tokens_estimados=0,
                    ok=True,
                    intentos=0,
                    error="cache hit",
                )
                self._registrar_traza(traza)
                with self._lock:
                    self.estado[pieza_id] = cached
                return cached

        if not self.presupuesto.puede_llamar(tokens_estimados):
            self._registrar_traza(TrazaPieza(
                pieza_id=pieza_id,
                prompt_hash="",
                proveedor="",
                tiempo_ms=0.0,
                tokens_estimados=tokens_estimados,
                ok=False,
                error="presupuesto agotado",
            ))
            return None

        t0 = time.time()
        resultado, intentos, error = _reintentar(fn, contexto, max_intentos=self.max_intentos)
        dt = (time.time() - t0) * 1000.0

        if resultado is None and error:
            self._registrar_traza(TrazaPieza(
                pieza_id=pieza_id,
                prompt_hash="",
                proveedor=self._proveedor_actual,
                tiempo_ms=dt,
                tokens_estimados=tokens_estimados,
                ok=False,
                intentos=intentos,
                error=error,
            ))
            return None

        ok, motivo = self.juez.evaluar(resultado or {}, claves_requeridas, validador=validador)
        self.presupuesto.registrar(tokens_estimados)
        self._registrar_traza(TrazaPieza(
            pieza_id=pieza_id,
            prompt_hash="",
            proveedor=self._proveedor_actual,
            tiempo_ms=dt,
            tokens_estimados=tokens_estimados,
            ok=ok,
            intentos=intentos,
            error="" if ok else motivo,
        ))
        if ok:
            with self._lock:
                self.estado[pieza_id] = resultado
            if usar_cache:
                self.cache.set(pieza_id, contexto, resultado)
            return resultado
        return None

    def ejecutar_paralelo(
        self,
        piezas: list,
    ) -> dict[str, Any]:
        """Ejecuta una lista de piezas en paralelo. Cada tupla: (id, fn, ctx, claves, tokens)."""
        resultados: dict[str, Any] = {}
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futuros = {
                pool.submit(
                    self.ejecutar_pieza,
                    pid,
                    fn,
                    ctx,
                    claves,
                    tokens,
                ): pid
                for pid, fn, ctx, claves, tokens in piezas
            }
            for fut in as_completed(futuros):
                pid = futuros[fut]
                try:
                    resultados[pid] = fut.result()
                except Exception as exc:
                    resultados[pid] = None
                    self._registrar_traza(TrazaPieza(
                        pieza_id=pid,
                        prompt_hash="",
                        proveedor="",
                        tiempo_ms=0.0,
                        tokens_estimados=0,
                        ok=False,
                        error=f"{type(exc).__name__}: {str(exc)[:120]}",
                    ))
        return resultados

    def ejecutar_pipeline(
        self,
        pasos: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Ejecuta un pipeline con dependencias.

        Cada paso: {"id": str, "fn": callable, "deps": [str], "claves": tuple, "tokens": int}
        Los pasos sin dependencias (o cuyas deps ya están resueltas) se ejecutan en paralelo.
        """
        pendientes = {p["id"]: p for p in pasos}
        resultados: dict[str, Any] = {}
        # Resolver contexto dinámico: cada paso recibe self.estado como contexto
        while pendientes:
            listos = [
                p for p in pendientes.values()
                if all(dep in resultados for dep in p.get("deps", []))
            ]
            if not listos:
                # Dependencia circular o faltante
                for pid in list(pendientes):
                    self._registrar_traza(TrazaPieza(
                        pieza_id=pid,
                        prompt_hash="",
                        proveedor="",
                        tiempo_ms=0.0,
                        tokens_estimados=0,
                        ok=False,
                        error="dependencia no resuelta (ciclo o falta)",
                    ))
                    resultados[pid] = None
                    pendientes.pop(pid, None)
                break

            lote = [
                (p["id"], p["fn"], dict(self.estado), p.get("claves", ()), p.get("tokens", 1000))
                for p in listos
            ]
            res_lote = self.ejecutar_paralelo(lote)
            for pid, res in res_lote.items():
                resultados[pid] = res
                pendientes.pop(pid, None)
        return resultados

    def resumen(self) -> dict[str, Any]:
        with self._lock:
            trazas = [t.a_dict() for t in self.trazas]
        return {
            "presupuesto": self.presupuesto.resumen(),
            "trazas": trazas,
            "piezas_ok": sum(1 for t in self.trazas if t.ok),
            "piezas_total": len(self.trazas),
            "cache_items": len(self.cache._data),
            "estado_claves": list(self.estado.keys()),
        }

    def exportar_reporte(self, ruta: str) -> None:
        with open(ruta, "w", encoding="utf-8") as fh:
            json.dump(self.resumen(), fh, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------
# Fábricas de funciones reales (usando ia_comite si está disponible)
# ---------------------------------------------------------------------


def _crear_fn_ia_texto(
    prompt_base: str,
    claves: tuple[str, ...],
    tarea: str = "general",
    max_tokens: int = 1200,
) -> Callable[[dict[str, Any]], dict[str, Any] | None]:
    """Devuelve una función de pieza que llama a ia_comite si está disponible."""

    def fn(ctx: dict[str, Any]) -> dict[str, Any] | None:
        if _IA_COMITE is None:
            return None
        prompt = prompt_base
        # Inyectar contexto previo si existe
        if ctx:
            prompt = prompt + "\n\nCONTEXTO PREVIO:\n" + json.dumps(ctx, ensure_ascii=False, default=str)[:4000]
        try:
            fn_txt = getattr(_IA_COMITE, "analizar_texto_multimotor", None)
            if not callable(fn_txt):
                return None
            res = fn_txt(prompt, max_seg=60, max_tokens=max_tokens, tarea=tarea, claves_requeridas=claves)
            if isinstance(res, dict):
                return {str(k): v for k, v in res.items()}
        except Exception:
            return None
        return None

    return fn


def _crear_fn_ia_imagen(
    prompt_base: str,
    imagen_bytes: bytes,
    mime_type: str,
    claves: tuple[str, ...],
    tarea: str = "auditar",
    max_tokens: int = 900,
) -> Callable[[dict[str, Any]], dict[str, Any] | None]:
    def fn(ctx: dict[str, Any]) -> dict[str, Any] | None:
        if _IA_COMITE is None or not imagen_bytes:
            return None
        try:
            fn_img = getattr(_IA_COMITE, "analizar_documento_multimotor", None)
            if not callable(fn_img):
                return None
            res = fn_img(
                imagen_bytes,
                mime_type,
                prompt_base,
                max_seg=70,
                max_tokens=max_tokens,
                tarea=tarea,
                claves_requeridas=claves,
            )
            if isinstance(res, dict):
                return {str(k): v for k, v in res.items()}
        except Exception:
            return None
        return None

    return fn


# ---------------------------------------------------------------------
# Demos
# ---------------------------------------------------------------------


def _demo() -> None:
    """Demostración mínima con funciones simuladas."""
    orch = OrquestadorDeterminista(
        presupuesto=PresupuestoLlamadas(max_llamadas=6, max_tokens=6000, max_segundos=30),
        juez=JuezCalidad(umbral_minimo=0.5, min_longitud_str=1),
        max_workers=2,
    )

    def pieza_extraer(ctx: dict[str, Any]) -> dict[str, Any]:
        return {"texto": "transcripción de prueba", "calidad": 0.8}

    def pieza_clasificar(ctx: dict[str, Any]) -> dict[str, Any]:
        time.sleep(0.05)
        return {"categoria": "documento_histórico", "confianza": 0.9}

    def pieza_auditar(ctx: dict[str, Any]) -> dict[str, Any]:
        time.sleep(0.05)
        return {"aprobado": True, "notas": "sin problemas"}

    # Pipeline con dependencias: extraer -> clasificar -> auditar
    pasos = [
        {"id": "extraer", "fn": pieza_extraer, "deps": [], "claves": ("texto",), "tokens": 500},
        {"id": "clasificar", "fn": pieza_clasificar, "deps": ["extraer"], "claves": ("categoria",), "tokens": 300},
        {"id": "auditar", "fn": pieza_auditar, "deps": ["clasificar"], "claves": ("aprobado",), "tokens": 200},
    ]
    orch.ejecutar_pipeline(pasos)
    print(json.dumps(orch.resumen(), ensure_ascii=False, indent=2))


def _benchmark() -> None:
    """Benchmark de paralelismo vs secuencial."""
    def trabajo(ctx: dict[str, Any]) -> dict[str, Any]:
        time.sleep(0.2)
        return {"ok": True, "valor": 42}

    # Secuencial
    orch_seq = OrquestadorDeterminista(
        presupuesto=PresupuestoLlamadas(max_llamadas=10, max_tokens=100000, max_segundos=60),
        max_workers=1,
    )
    t0 = time.time()
    for i in range(4):
        orch_seq.ejecutar_pieza(f"p{i}", trabajo, {}, claves_requeridas=("ok",), tokens_estimados=100)
    t_seq = time.time() - t0

    # Paralelo
    orch_par = OrquestadorDeterminista(
        presupuesto=PresupuestoLlamadas(max_llamadas=10, max_tokens=100000, max_segundos=60),
        max_workers=4,
    )
    t0 = time.time()
    piezas = [(f"p{i}", trabajo, {}, ("ok",), 100) for i in range(4)]
    orch_par.ejecutar_paralelo(piezas)
    t_par = time.time() - t0

    print(json.dumps({
        "secuencial_s": round(t_seq, 3),
        "paralelo_s": round(t_par, 3),
        "speedup": round(t_seq / max(t_par, 0.001), 2),
    }, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Piloto cerebro de agentes determinista")
    parser.add_argument("--demo", action="store_true", help="Ejecutar demostración")
    parser.add_argument("--benchmark", action="store_true", help="Benchmark paralelismo vs secuencial")
    parser.add_argument("--reporte", default="", help="Ruta para exportar reporte JSON")
    args = parser.parse_args()

    if args.demo:
        _demo()
    elif args.benchmark:
        _benchmark()
    else:
        print("Usa --demo o --benchmark. Opcional: --reporte ruta.json")


if __name__ == "__main__":
    main()
