from modos_lab_plugins import archivo_narrado_con_voz_y_kinetic_ty
from modos_lab_plugins import hemeroteca_lupa_viva

# Registro oficial consumido por Code.gs (obtenerModosLabDisponibles) y el Laboratorio.
MODOS_DISPONIBLES_LAB = {
    "ARCHIVO_NARRADO_CON_VOZ_Y_KINETIC_TY": {
        "nombre": "🎬 Narrado Kinetic",
        "descripcion": "Reel de 15 s con fotos, zoom, tipografía cinética y voz en off",
        "plugin": "archivo_narrado_con_voz_y_kinetic_ty",
    },
    "HEMEROTECA_LUPA_VIVA": {
        "nombre": "🔍 Hemeroteca Lupa Viva (Lab)",
        "descripcion": "Apertura rápida 0.3s con recorte ampliado, barrido de subrayado rojo sobre líneas reales de tinta, logo corporativo y subtítulos sin solape.",
        "plugin": "hemeroteca_lupa_viva",
    },
}

_PLUGINS_LAB = {
    "ARCHIVO_NARRADO_CON_VOZ_Y_KINETIC_TY": archivo_narrado_con_voz_y_kinetic_ty.construir,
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
