from modos_lab_plugins import micro_documental_archivo_split_split
from modos_lab_plugins import hemeroteca_lupa_viva

# Registro oficial consumido por Code.gs (obtenerModosLabDisponibles) y el Laboratorio.
MODOS_DISPONIBLES_LAB = {
    "MICRO_DOCUMENTAL_ARCHIVO_SPLIT_SPLIT": {
        "nombre": "📽️ Split‑Screen Kinetic",
        "descripcion": "Video 9:16 con parallax superior y escaneo tipográfico inferior.",
        "plugin": "micro_documental_archivo_split_split",
    },
    "HEMEROTECA_LUPA_VIVA": {
        "nombre": "🔍 Hemeroteca Lupa Viva (Lab)",
        "descripcion": "Apertura rápida 0.3s con recorte ampliado, barrido de subrayado rojo sobre líneas reales de tinta, logo corporativo y subtítulos sin solape.",
        "plugin": "hemeroteca_lupa_viva",
    },
}

_PLUGINS_LAB = {
    "MICRO_DOCUMENTAL_ARCHIVO_SPLIT_SPLIT": micro_documental_archivo_split_split.construir,
    "HEMEROTECA_LUPA_VIVA": hemeroteca_lupa_viva.construir,
}


def listar_modos_lab() -> list[dict]:
    return [
        {"id": k, "nombre": v["nombre"], "descripcion": v["descripcion"]}
        for k, v in MODOS_DISPONIBLES_LAB.items()
    ]


def soporta_modo(modo: str) -> bool:
    m = (modo or "").strip().upper()
    return m in MODOS_DISPONIBLES_LAB and m in _PLUGINS_LAB


def ejecutar_modo_lab(modo: str, *args, **kwargs):
    m = (modo or "").strip().upper()
    fn = _PLUGINS_LAB.get(m)
    if fn is None:
        raise RuntimeError(f"Modo Lab no registrado: {modo}")
    return fn(*args, **kwargs)
