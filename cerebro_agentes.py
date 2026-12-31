"""Piloto aislado: cerebro de agentes determinista.

No toca código de producción ni Sheets/Drive. Es un prototipo que muestra
cómo orquestar llamadas a ia_comite con presupuesto, trazas y juez separado.

Uso:
    python cerebro_agentes.py --demo
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class PresupuestoLlamadas:
    max_llamadas: int = 8
    max_tokens: int = 12000
    max_segundos: float = 120.0
    llamadas_usadas: int = 0
    tokens_usados: int = 0
    inicio: float = field(default_factory=time.time)

    def puede_llamar(self, tokens_estimados: int = 1000) -> bool:
        if self.llamadas_usadas >= self.max_llamadas:
            return False
        if self.tokens_usados + tokens_estimados > self.max_tokens:
            return False
        if time.time() - self.inicio > self.max_segundos:
            return False
        return True

    def registrar(self, tokens: int) -> None:
        self.llamadas_usadas += 1
        self.tokens_usados += tokens

    def resumen(self) -> dict[str, Any]:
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
    error: str = ""

    def a_dict(self) -> dict[str, Any]:
        return {
            "pieza": self.pieza_id,
            "proveedor": self.proveedor,
            "tiempo_ms": round(self.tiempo_ms, 1),
            "tokens": self.tokens_estimados,
            "ok": self.ok,
            "error": self.error[:120],
        }


class JuezCalidad:
    """Juez separado: evalúa la calidad de una respuesta IA."""

    def __init__(self, umbral_minimo: float = 0.6):
        self.umbral = umbral_minimo

    def evaluar(self, respuesta: dict[str, Any], claves_requeridas: tuple[str, ...]) -> tuple[bool, str]:
        if not isinstance(respuesta, dict):
            return False, "no es dict"
        faltantes = [k for k in claves_requeridas if k not in respuesta or respuesta[k] is None]
        if faltantes:
            return False, f"faltan claves: {faltantes}"
        # Verificar que los valores no sean vacíos
        vacios = [k for k in claves_requeridas if not str(respuesta.get(k, "")).strip()]
        if vacios:
            return False, f"claves vacías: {vacios}"
        return True, "ok"


class OrquestadorDeterminista:
    """Orquestador determinista con presupuesto, trazas y juez separado.

    No usa frameworks conversacionales. Cada pieza es una función que
    recibe un contexto y devuelve un dict. El orquestador controla el
    orden, el presupuesto y la validación.
    """

    def __init__(
        self,
        presupuesto: PresupuestoLlamadas | None = None,
        juez: JuezCalidad | None = None,
    ):
        self.presupuesto = presupuesto or PresupuestoLlamadas()
        self.juez = juez or JuezCalidad()
        self.trazas: list[TrazaPieza] = []
        self.estado: dict[str, Any] = {}

    def ejecutar_pieza(
        self,
        pieza_id: str,
        fn: Callable[[dict[str, Any]], dict[str, Any] | None],
        contexto: dict[str, Any],
        claves_requeridas: tuple[str, ...] = (),
        tokens_estimados: int = 1000,
    ) -> dict[str, Any] | None:
        if not self.presupuesto.puede_llamar(tokens_estimados):
            self.trazas.append(TrazaPieza(
                pieza_id=pieza_id,
                prompt_hash="",
                proveedor="",
                tiempo_ms=0,
                tokens_estimados=tokens_estimados,
                ok=False,
                error="presupuesto agotado",
            ))
            return None

        t0 = time.time()
        try:
            resultado = fn(contexto)
        except Exception as exc:
            dt = (time.time() - t0) * 1000.0
            self.trazas.append(TrazaPieza(
                pieza_id=pieza_id,
                prompt_hash="",
                proveedor="desconocido",
                tiempo_ms=dt,
                tokens_estimados=tokens_estimados,
                ok=False,
                error=f"{type(exc).__name__}: {str(exc)[:120]}",
            ))
            return None

        dt = (time.time() - t0) * 1000.0
        ok, motivo = self.juez.evaluar(resultado or {}, claves_requeridas)
        self.presupuesto.registrar(tokens_estimados)
        self.trazas.append(TrazaPieza(
            pieza_id=pieza_id,
            prompt_hash="",
            proveedor="ia_comite",
            tiempo_ms=dt,
            tokens_estimados=tokens_estimados,
            ok=ok,
            error="" if ok else motivo,
        ))
        if ok:
            self.estado[pieza_id] = resultado
        return resultado if ok else None

    def resumen(self) -> dict[str, Any]:
        return {
            "presupuesto": self.presupuesto.resumen(),
            "trazas": [t.a_dict() for t in self.trazas],
            "piezas_ok": sum(1 for t in self.trazas if t.ok),
            "piezas_total": len(self.trazas),
        }


def _demo() -> None:
    """Demostración mínima del orquestador."""
    orch = OrquestadorDeterminista(
        presupuesto=PresupuestoLlamadas(max_llamadas=4, max_tokens=4000, max_segundos=30),
        juez=JuezCalidad(umbral_minimo=0.5),
    )

    def pieza_extraer(ctx: dict[str, Any]) -> dict[str, Any]:
        return {"texto": "transcripción de prueba", "calidad": 0.8}

    def pieza_clasificar(ctx: dict[str, Any]) -> dict[str, Any]:
        return {"categoria": "documento_histórico", "confianza": 0.9}

    def pieza_auditar(ctx: dict[str, Any]) -> dict[str, Any]:
        return {"aprobado": True, "notas": "sin problemas"}

    orch.ejecutar_pieza("extraer", pieza_extraer, {}, claves_requeridas=("texto",), tokens_estimados=500)
    orch.ejecutar_pieza("clasificar", pieza_clasificar, {}, claves_requeridas=("categoria",), tokens_estimados=300)
    orch.ejecutar_pieza("auditar", pieza_auditar, {}, claves_requeridas=("aprobado",), tokens_estimados=200)

    print(json.dumps(orch.resumen(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Piloto cerebro de agentes determinista")
    parser.add_argument("--demo", action="store_true", help="Ejecutar demostración")
    args = parser.parse_args()
    if args.demo:
        _demo()
    else:
        print("Usa --demo para ejecutar la demostración.")
