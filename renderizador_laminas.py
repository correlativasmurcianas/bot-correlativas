import io
import os
from PIL import Image, ImageDraw, ImageFont

import estudio_vivo as ev

FONT_SERIF_REGULAR = "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf"
FONT_SERIF_FALLBACK_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"


def _cargar_fuente_regular(size: int):
    for p in (FONT_SERIF_REGULAR, FONT_SERIF_FALLBACK_REG, ev.FONT_FALLBACK):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _cargar_fuente_bold(size: int):
    return ev.cargar_fuente(ev.FONT_SERIF_BOLD, size)


def _cargar_fuente_italic(size: int):
    return ev.cargar_fuente(ev.FONT_SERIF_ITALIC, size)


def _envolver_lineas(draw: ImageDraw.ImageDraw, texto: str, font, max_width: int) -> list[str]:
    lineas = []
    for parrafo in str(texto or "").split("\n"):
        p = parrafo.strip()
        if not p:
            continue
        act = ""
        for w in p.split():
            pr = f"{act} {w}".strip() if act else w
            if draw.textlength(pr, font=font) > max_width and act:
                lineas.append(act)
                act = w
            else:
                act = pr
        if act:
            lineas.append(act)
    return lineas


def _ajustar_lineas_limite_vertical(lineas: list[str], inicio_y: int, inter: int, lim_y: int) -> list[str]:
    if not lineas:
        return []
    max_l = max(1, ((lim_y - inicio_y) // max(1, inter)) + 1)
    if len(lineas) <= max_l:
        return lineas
    rec = lineas[:max_l]
    rec[-1] = rec[-1].rstrip(".,;: ") + "..."
    return rec


def _pegar_imagen_proporcional(canvas: Image.Image, img: Image.Image | None, bx: int, by: int, bw: int, bh: int):
    if img is None:
        return
    src = img.convert("RGBA")
    r = src.width / max(1, src.height)
    w = bw
    h = int(round(w / r))
    if h > bh:
        h = bh
        w = max(1, int(round(h * r)))
    res = src.resize((max(1, w), max(1, h)), Image.Resampling.LANCZOS)
    ox = bx + (bw - w) // 2
    oy = by + (bh - h) // 2
    canvas.paste(res, (ox, oy), res)


def renderizar_lamina_1080(
    num_lamina: int,
    datos_texto: dict,
    total_laminas: int,
    recorte_img: Image.Image | None = None,
    logo_img: Image.Image | None = None,
    escudo_img: Image.Image | None = None,
) -> bytes:
    """Genera una lámina PNG 1080x1080 idéntica al canvas editorial de Index.html."""
    W = 1080
    es_ult = (num_lamina == total_laminas)
    LIM = 885

    canvas = Image.new("RGBA", (W, W), "#F4EFE6")
    draw = ImageDraw.Draw(canvas)

    draw.rectangle([(46, 46), (1034, 1034)], outline="#6E2625", width=2)
    _pegar_imagen_proporcional(canvas, logo_img, 868, 66, 124, 124)
    _pegar_imagen_proporcional(canvas, escudo_img, 86, 916, 82, 82)

    f_ante = _cargar_fuente_bold(18)
    antetitulo = str(datos_texto.get("antetitulo") or "").upper()[:62]
    draw.text((90, 114), antetitulo, fill="#5A4A42", font=f_ante, anchor="ls")
    draw.line([(90, 129), (846, 129)], fill="#8C7369", width=2)

    y = 188
    f_tit = _cargar_fuente_bold(34)
    titulo = str(datos_texto.get("titulo") or "").upper()
    for lin in _envolver_lineas(draw, titulo, f_tit, 755):
        draw.text((90, y), lin, fill="#6A1B1A", font=f_tit, anchor="ls")
        y += 43

    f_sub = _cargar_fuente_italic(23)
    subtitulo = str(datos_texto.get("subtitulo") or "")
    for lin in _envolver_lineas(draw, subtitulo, f_sub, 885):
        draw.text((90, y), lin, fill="#3B322E", font=f_sub, anchor="ls")
        y += 31

    if not es_ult:
        draw.line([(90, y + 6), (166, y + 6)], fill="#6A1B1A", width=3)
        yc = y + 48
        tam = 24.5
        inter = 40
        lin_cuerpo = []
        f_cpo = _cargar_fuente_regular(24)
        cuerpo = str(datos_texto.get("cuerpo") or "")
        while tam >= 14.5:
            f_cpo = _cargar_fuente_regular(int(round(tam)))
            inter = int(round(tam * 1.54))
            lin_cuerpo = _envolver_lineas(draw, cuerpo, f_cpo, 900)
            if yc + max(0, len(lin_cuerpo) - 1) * inter <= LIM:
                break
            tam -= 0.8
        for lin in _ajustar_lineas_limite_vertical(lin_cuerpo, yc, inter, LIM):
            draw.text((90, yc), lin, fill="#2A2421", font=f_cpo, anchor="ls")
            yc += inter
    else:
        by = y + 12
        bh = max(250, min(410, 740 - by))
        draw.rectangle([(90, by), (990, by + bh)], fill="#EAE4D8", outline="#8C7369", width=2)
        _pegar_imagen_proporcional(canvas, recorte_img, 104, by + 14, 872, bh - 28)
        yf = by + bh + 48
        f_pie = _cargar_fuente_regular(18)
        lin_pie = _envolver_lineas(draw, str(datos_texto.get("cuerpo") or ""), f_pie, 900)
        for lin in _ajustar_lineas_limite_vertical(lin_pie, yf, 26, LIM):
            draw.text((90, yf), lin, fill="#3A312D", font=f_pie, anchor="ls")
            yf += 26

    f_num = _cargar_fuente_bold(15)
    draw.text((540, 1002), f"LÁMINA {num_lamina} / {total_laminas}  •  LAS CORRELATIVAS MURCIANAS", fill="#5A4A42", font=f_num, anchor="ms")

    buf = io.BytesIO()
    canvas.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def renderizar_carrusel_png(
    laminas_texto: list[dict],
    recorte_img: Image.Image | None = None,
    logo_img: Image.Image | None = None,
    escudo_img: Image.Image | None = None,
) -> list[tuple[str, bytes]]:
    total = len(laminas_texto)
    salida = []
    for idx, lam in enumerate(laminas_texto, start=1):
        nom = f"lamina_{idx:02d}.png"
        png_b = renderizar_lamina_1080(idx, lam, total, recorte_img=recorte_img, logo_img=logo_img, escudo_img=escudo_img)
        salida.append((nom, png_b))
    return salida
