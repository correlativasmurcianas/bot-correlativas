import io
import os
import re
from PIL import Image, ImageDraw, ImageFont

import estudio_vivo as ev

try:
    import anti_slop_es
except Exception:
    anti_slop_es = None

FONT_SERIF_REGULAR = "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf"
FONT_SERIF_FALLBACK_REG = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"

_PALETA = {
    "bg": "#F6F0E4",
    "box": "#EDE3D0",
    "marco": "#6E2625",
    "oro": "#B6904B",
    "accent": "#6A1B1A",
    "ink": "#231B18",
    "muted": "#5A4A42",
    "sub": "#3B322E",
    "regla": "#C8B89E",
}


def _cargar_fuente_regular(size: int):
    for p in (FONT_SERIF_REGULAR, FONT_SERIF_FALLBACK_REG, ev.FONT_FALLBACK):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception as e:
                print(f"   [renderizador_laminas L34] {type(e).__name__}: {str(e)[:60]}")
    return ImageFont.load_default()


def _cargar_fuente_bold(size: int):
    return ev.cargar_fuente(ev.FONT_SERIF_BOLD, size)


def _cargar_fuente_italic(size: int):
    return ev.cargar_fuente(ev.FONT_SERIF_ITALIC, size)


def _limpiar_texto_editorial(txt: str) -> str:
    s = str(txt or "").strip()
    if not s:
        return ""
    if anti_slop_es is not None:
        return anti_slop_es.limpiar_tics_seguros_es(s, depurar_murcia=True)
    return s.replace("...", "…")


def _envolver_lineas(draw: ImageDraw.ImageDraw, texto: str, font, max_width: int) -> list[str]:
    lineas = []
    for parrafo in str(texto or "").split("\n"):
        p = parrafo.strip()
        if not p:
            if lineas and lineas[-1] != "":
                lineas.append("")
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
    while lineas and lineas[-1] == "":
        lineas.pop()
    return lineas


def _ajustar_lineas_limite_vertical(lineas: list[str], inicio_y: int, inter: int, lim_y: int) -> list[str]:
    if not lineas:
        return []
    max_l = max(1, ((lim_y - inicio_y) // max(1, inter)) + 1)
    if len(lineas) <= max_l:
        return lineas
    rec = lineas[:max_l]
    while rec and rec[-1] == "":
        rec.pop()
    if rec:
        rec[-1] = rec[-1].rstrip(".,;: ") + "…"
    return rec


def _pegar_imagen_proporcional(canvas: Image.Image, img: Image.Image | None, bx: int, by: int, bw: int, bh: int):
    if img is None:
        return
    src = img.convert("RGBA")
    try:
        r = src.width / max(1, src.height)
        w = bw
        h = int(round(w / r))
        if h > bh:
            h = bh
            w = max(1, int(round(h * r)))
        res = src.resize((max(1, w), max(1, h)), Image.Resampling.LANCZOS)
        try:
            canvas.paste(res, (bx + (bw - w) // 2, by + (bh - h) // 2), res)
        finally:
            res.close()
    finally:
        src.close()


def _separar_cuerpo_y_cita(texto: str) -> tuple[str, str]:
    """Extrae la cita literal «...» más relevante para destacarla en tarjeta editorial."""
    m = re.search(r"«([^»]{28,220})»", texto)
    if not m:
        return texto, ""
    cita = f"«{m.group(1).strip()}»"
    resto = (texto[:m.start()] + " " + texto[m.end():]).strip()
    resto = re.sub(r"\s+([.,;:])", r"\1", re.sub(r"[ \t]{2,}", " ", resto)).strip(" .,:;")
    if len(resto) < 35:
        return texto, ""
    return resto, cita


def renderizar_lamina_1080(
    num_lamina: int,
    datos_texto: dict,
    total_laminas: int,
    recorte_img: Image.Image | None = None,
    logo_img: Image.Image | None = None,
    escudo_img: Image.Image | None = None,
    formato: str = "4:5",
) -> bytes:
    """Genera una lámina PNG editorial (1080x1350 en 4:5 por defecto, o 1080x1080 en 1:1) con guard anti-desbordamiento."""
    W = 1080
    H = 1080 if str(formato).strip() == "1:1" else 1350
    es_ult = (num_lamina == total_laminas)
    es_portada = (num_lamina == 1 and not es_ult)
    lim_y = H - 185

    canvas = Image.new("RGBA", (W, H), _PALETA["bg"])
    try:
        draw = ImageDraw.Draw(canvas)

        # Doble marco editorial museográfico
        draw.rectangle([(36, 36), (W - 36, H - 36)], outline=_PALETA["marco"], width=3)
        draw.rectangle([(48, 48), (W - 48, H - 48)], outline=_PALETA["oro"], width=1)

        _pegar_imagen_proporcional(canvas, logo_img, W - 208, 64, 124, 124)
        _pegar_imagen_proporcional(canvas, escudo_img, 84, H - 154, 78, 78)

        # Antetítulo en píldora editorial
        f_ante = _cargar_fuente_bold(18)
        antetitulo = _limpiar_texto_editorial(datos_texto.get("antetitulo") or "ARCHIVO HISTÓRICO DE MURCIA").upper()[:54]
        pill_w = min(755, max(240, int(draw.textlength(antetitulo, font=f_ante)) + 34))
        draw.rounded_rectangle([(86, 82), (86 + pill_w, 120)], radius=6, fill=_PALETA["accent"])
        draw.text((103, 108), antetitulo, fill="#FAF6EE", font=f_ante, anchor="ls")
        draw.line([(86, 134), (W - 230, 134)], fill=_PALETA["regla"], width=2)

        # Titular y subtítulo
        y = 192
        f_tit = _cargar_fuente_bold(40 if es_portada else 35)
        titulo = _limpiar_texto_editorial(datos_texto.get("titulo") or "").upper()
        for lin in _envolver_lineas(draw, titulo, f_tit, 750)[:4]:
            if lin:
                draw.text((86, y), lin, fill=_PALETA["accent"], font=f_tit, anchor="ls")
                y += 48 if es_portada else 44

        f_sub = _cargar_fuente_italic(24)
        subtitulo = _limpiar_texto_editorial(datos_texto.get("subtitulo") or "")
        for lin in _envolver_lineas(draw, subtitulo, f_sub, 890)[:3]:
            if lin:
                draw.text((86, y), lin, fill=_PALETA["sub"], font=f_sub, anchor="ls")
                y += 33

        draw.line([(86, y + 6), (200, y + 6)], fill=_PALETA["oro"], width=3)

        if not es_ult:
            cuerpo_raw = _limpiar_texto_editorial(datos_texto.get("cuerpo") or "")
            cuerpo, cita_dest = _separar_cuerpo_y_cita(cuerpo_raw) if H >= 1250 else (cuerpo_raw, "")

            # Reserva inferior para tarjeta de cita destacada si hay espacio
            altura_cita = 0
            lin_cita = []
            f_cita = _cargar_fuente_italic(23)
            if cita_dest:
                lin_cita = _envolver_lineas(draw, cita_dest, f_cita, 845)[:4]
                if lin_cita:
                    altura_cita = len(lin_cita) * 32 + 44

            lim_cuerpo = lim_y - (altura_cita + 24 if altura_cita else 0)
            yc = y + 54
            tam = 28.0 if (H >= 1250 and len(cuerpo) < 340) else 25.5
            inter = int(round(tam * 1.50))
            lin_cuerpo, f_cpo = [], _cargar_fuente_regular(int(round(tam)))

            while tam >= 16.0:
                f_cpo = _cargar_fuente_regular(int(round(tam)))
                inter = int(round(tam * 1.48))
                lin_cuerpo = _envolver_lineas(draw, cuerpo, f_cpo, 904)
                n_vis = sum(1 for x in lin_cuerpo if x != "") + sum(0.55 for x in lin_cuerpo if x == "")
                if yc + max(0.0, n_vis - 1) * inter <= lim_cuerpo:
                    break
                tam -= 0.8

            for lin in _ajustar_lineas_limite_vertical(lin_cuerpo, yc, inter, lim_cuerpo):
                if lin == "":
                    yc += int(inter * 0.52)
                    continue
                draw.text((86, yc), lin, fill=_PALETA["ink"], font=f_cpo, anchor="ls")
                yc += inter

            if lin_cita and altura_cita:
                yc_box = max(yc + 10, lim_y - altura_cita)
                if yc_box + altura_cita <= lim_y + 12:
                    draw.rectangle([(86, yc_box), (W - 86, yc_box + altura_cita)], fill=_PALETA["box"], outline=_PALETA["regla"], width=1)
                    draw.rectangle([(86, yc_box), (93, yc_box + altura_cita)], fill=_PALETA["accent"])
                    yq = yc_box + 34
                    for lq in lin_cita:
                        draw.text((112, yq), lq, fill=_PALETA["accent"], font=f_cita, anchor="ls")
                        yq += 32
        else:
            # Lámina final: recorte documental HD + pie + CTA limpio
            by = y + 22
            bh = max(300, min(610 if H >= 1250 else 410, lim_y - 170 - by))
            draw.rectangle([(86, by), (W - 86, by + bh)], fill=_PALETA["box"], outline=_PALETA["marco"], width=2)
            _pegar_imagen_proporcional(canvas, recorte_img, 102, by + 16, W - 204, bh - 32)
            yf = by + bh + 44
            f_pie = _cargar_fuente_regular(20)
            lin_pie = _envolver_lineas(draw, _limpiar_texto_editorial(datos_texto.get("cuerpo") or ""), f_pie, 904)
            for lin in _ajustar_lineas_limite_vertical(lin_pie, yf, 29, lim_y - 46):
                if lin:
                    draw.text((86, yf), lin, fill=_PALETA["sub"], font=f_pie, anchor="ls")
                    yf += 29

            draw.rounded_rectangle([(86, lim_y - 38), (W - 86, lim_y + 8)], radius=8, fill=_PALETA["accent"])
            draw.text((W // 2, lim_y - 15), "Comenta ARCHIVO para recibir el documento original", fill="#FAF6EE", font=_cargar_fuente_bold(20), anchor="mm")

        # Barra de progreso editorial + pie institucional
        prog_y = H - 134
        draw.rectangle([(186, prog_y), (W - 186, prog_y + 7)], fill="#DFD5C2")
        ancho_fill = int((W - 372) * (num_lamina / max(1, total_laminas)))
        draw.rectangle([(186, prog_y), (186 + ancho_fill, prog_y + 7)], fill=_PALETA["accent"])

        f_num = _cargar_fuente_bold(17)
        draw.text((W // 2, H - 96), f"LÁMINA {num_lamina} / {total_laminas}  •  @lascorrelativasmurcianas", fill=_PALETA["muted"], font=f_num, anchor="ms")

        with io.BytesIO() as buf:
            rgb_out = canvas.convert("RGB")
            try:
                rgb_out.save(buf, format="PNG", optimize=True)
                return buf.getvalue()
            finally:
                rgb_out.close()
    finally:
        canvas.close()


def renderizar_carrusel_png(
    laminas_texto: list[dict],
    recorte_img: Image.Image | None = None,
    logo_img: Image.Image | None = None,
    escudo_img: Image.Image | None = None,
    formato: str = "4:5",
) -> list[tuple[str, bytes]]:
    total = len(laminas_texto)
    salida = []
    for idx, lam in enumerate(laminas_texto, start=1):
        nom = f"lamina_{idx:02d}.png"
        png_b = renderizar_lamina_1080(
            idx, lam, total,
            recorte_img=recorte_img, logo_img=logo_img, escudo_img=escudo_img,
            formato=formato,
        )
        salida.append((nom, png_b))
    return salida