from __future__ import annotations

import re

from PIL import Image

import herramientas_lab as hl

MODO_ID = "DUELO_TITULARES"
MODO_META = {
    "nombre": "⚖️ Mito vs. Hemeroteca",
    "descripcion": "Pantalla dividida de alto contraste: arriba el relato popular y abajo la prueba literal impresa con impacto VS. Diseñado para compartidos y debate.",
    "estilo": "duelo_titulares",
    "prioridad": 50,
}


def _extraer_mito_y_citas(cofradia: str, laminas_texto: list, locucion: str) -> tuple[str, list[str]]:
    citas: list[str] = []
    mito = ""
    patrones_mito = ("se creía", "siempre se ha", "leyenda", "mito", "tradición oral", "muchos creen", "se decía")
    for lt in (laminas_texto or []):
        cuerpo = str((lt or {}).get("cuerpo") or "").strip()
        for f in re.split(r"[.!?\n]+", cuerpo):
            fs = f.strip()
            if not mito and len(fs) >= 18 and any(p in fs.lower() for p in patrones_mito):
                mito = fs[:116]
        for m in re.findall(r"[«\"]([^»\"]{12,125})[»\"]", cuerpo):
            citas.append(m.strip())
    if not mito:
        m_preg = re.search(r"([¿][^?]{12,95}\?)", str(locucion or ""))
        mito = m_preg.group(1) if m_preg else f"¿Qué se recuerda hoy de «{cofradia[:38]}» frente al papel original?"
    return mito[:118], citas[:4]


def construir(
    tmp_dir: str,
    orig_img: Image.Image | None,
    lamina_imgs: list,
    logo_img: Image.Image | None,
    escudo_img: Image.Image | None,
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    texto_locucion: str,
    laminas_texto: list,
    path_mp3: str,
    path_srt: str,
    path_ass: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
    **kwargs,
):
    mito, citas = _extraer_mito_y_citas(cofradia, laminas_texto, texto_locucion)

    return hl.renderizar_con_remotion_lab(
        tmp_dir=tmp_dir,
        estilo="duelo_titulares",
        orig_img=orig_img,
        lamina_imgs=lamina_imgs,
        logo_img=logo_img,
        escudo_img=escudo_img,
        cofradia=cofradia,
        periodico=periodico,
        fecha_doc=fecha_doc,
        laminas_texto=laminas_texto,
        path_mp3=path_mp3,
        path_srt=path_srt,
        dur_audio=max(float(dur_audio or 0.0), 12.0),
        audio_marcha=audio_marcha,
        marcha_start=marcha_start,
        out_mp4=out_mp4,
        citas_resaltar=citas,
        mito_texto=mito,
        hook_titulo="MITO VS. DOCUMENTO REAL",
        cta_texto="Comenta «ARCHIVO» si quieres leerlo entero",
    )


construir_duelo_titulares = construir