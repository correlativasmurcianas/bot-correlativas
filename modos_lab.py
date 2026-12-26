from __future__ import annotations

import importlib
import inspect
import os
import pkgutil
import sys

_PLUGINS_PKG = "modos_lab_plugins"
_PLUGINS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), _PLUGINS_PKG)

# Poblados dinámicamente por autodescubrimiento (cero regex, cero registro manual)
MODOS_DISPONIBLES_LAB: dict[str, dict] = {}
_PLUGINS_LAB: dict[str, object] = {}
_ERRORES_CARGA_PLUGINS: dict[str, str] = {}


def _normalizar_modo(modo: str) -> str:
    return (modo or "").strip().upper()


def _validar_plugin(mod, slug: str) -> tuple[bool, str]:
    modo_id = _normalizar_modo(getattr(mod, "MODO_ID", ""))
    meta = getattr(mod, "MODO_META", None)
    construir = getattr(mod, "construir", None)
    if not modo_id or len(modo_id) < 4:
        return False, f"{slug}: falta MODO_ID válido."
    if not isinstance(meta, dict) or not meta.get("nombre"):
        return False, f"{slug}: falta MODO_META['nombre']."
    if not callable(construir):
        return False, f"{slug}: falta función callable construir(...)."
    try:
        sig = inspect.signature(construir)
        if len(sig.parameters) < 5:
            return False, f"{slug}: firma construir(...) demasiado corta ({len(sig.parameters)} args)."
    except Exception as e:
        return False, f"{slug}: no se pudo inspeccionar construir(...): {e}"
    return True, "OK"


def recargar_plugins() -> dict[str, dict]:
    """Escanea modos_lab_plugins/*.py, valida cada plugin y reconstruye el registro oficial."""
    MODOS_DISPONIBLES_LAB.clear()
    _PLUGINS_LAB.clear()
    _ERRORES_CARGA_PLUGINS.clear()

    importlib.invalidate_caches()
    if not os.path.isdir(_PLUGINS_DIR):
        return MODOS_DISPONIBLES_LAB

    # Asegurar que el paquete existe aunque falte __init__.py
    descubiertos: list[tuple[int, str, str, dict, object]] = []
    for _, mod_name, is_pkg in sorted(pkgutil.iter_modules([_PLUGINS_DIR])):
        if is_pkg or mod_name.startswith("_"):
            continue
        full_name = f"{_PLUGINS_PKG}.{mod_name}"
        try:
            if full_name in sys.modules:
                mod = importlib.reload(sys.modules[full_name])
            else:
                mod = importlib.import_module(full_name)
        except Exception as exc:
            _ERRORES_CARGA_PLUGINS[mod_name] = f"Error importando {full_name}: {exc}"
            continue

        ok, msg = _validar_plugin(mod, mod_name)
        if not ok:
            _ERRORES_CARGA_PLUGINS[mod_name] = msg
            continue

        modo_id = _normalizar_modo(getattr(mod, "MODO_ID"))
        meta = dict(getattr(mod, "MODO_META"))
        prio = int(meta.get("prioridad", 50) or 50)
        info = {
            "nombre": str(meta.get("nombre") or modo_id)[:64],
            "descripcion": str(meta.get("descripcion") or "")[:240],
            "plugin": mod_name,
            "estilo": str(meta.get("estilo") or "prensa_macro"),
            "prioridad": prio,
        }
        descubiertos.append((prio, modo_id, mod_name, info, getattr(mod, "construir")))

    # Orden estable por prioridad (menor = aparece antes en botones UI) y nombre
    descubiertos.sort(key=lambda item: (item[0], item[1]))
    for _, modo_id, mod_name, info, fn in descubiertos:
        if modo_id in _PLUGINS_LAB:
            _ERRORES_CARGA_PLUGINS[mod_name] = f"MODO_ID duplicado '{modo_id}' (ignorado)."
            continue
        MODOS_DISPONIBLES_LAB[modo_id] = info
        _PLUGINS_LAB[modo_id] = fn

    return MODOS_DISPONIBLES_LAB


def listar_modos_lab() -> list[dict]:
    if not MODOS_DISPONIBLES_LAB:
        recargar_plugins()
    return [
        {
            "id": k,
            "nombre": v["nombre"],
            "descripcion": v["descripcion"],
            "estilo": v.get("estilo", "prensa_macro"),
            "plugin": v.get("plugin", ""),
        }
        for k, v in MODOS_DISPONIBLES_LAB.items()
    ]


def obtener_estilo_de_modo(modo: str) -> str:
    m = _normalizar_modo(modo)
    return str((MODOS_DISPONIBLES_LAB.get(m) or {}).get("estilo") or "")


def obtener_errores_carga() -> dict[str, str]:
    return dict(_ERRORES_CARGA_PLUGINS)


def verificar_salud_plugins() -> dict:
    """Diagnostica plugins rotos o estilos visuales duplicados (anti-clon)."""
    if not MODOS_DISPONIBLES_LAB:
        recargar_plugins()
    estilos_map: dict[str, list[str]] = {}
    for mid, info in MODOS_DISPONIBLES_LAB.items():
        est = str(info.get("estilo") or "desconocido")
        estilos_map.setdefault(est, []).append(mid)
    duplicados = {est: mids for est, mids in estilos_map.items() if len(mids) > 1}
    return {
        "ok": len(_ERRORES_CARGA_PLUGINS) == 0 and len(MODOS_DISPONIBLES_LAB) > 0,
        "total_modos": len(MODOS_DISPONIBLES_LAB),
        "errores_carga": dict(_ERRORES_CARGA_PLUGINS),
        "estilos_duplicados": duplicados,
    }


def soporta_modo(modo: str) -> bool:
    m = _normalizar_modo(modo)
    if not MODOS_DISPONIBLES_LAB:
        recargar_plugins()
    return m in MODOS_DISPONIBLES_LAB and m in _PLUGINS_LAB


def ejecutar_modo_lab(modo: str, *args, **kwargs):
    m = _normalizar_modo(modo)
    if not _PLUGINS_LAB:
        recargar_plugins()
    fn = _PLUGINS_LAB.get(m)
    if fn is None:
        disponibles = ", ".join(sorted(MODOS_DISPONIBLES_LAB.keys())) or "NINGUNO"
        raise RuntimeError(f"Modo Lab no registrado: '{modo}'. Disponibles: {disponibles}")
    return fn(*args, **kwargs)


# Carga automática inicial al importar modos_lab
recargar_plugins()