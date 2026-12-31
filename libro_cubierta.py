from __future__ import annotations

import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Literal

from PIL import Image, ImageEnhance, ImageOps

try:
    import typst as _typst_mod
except Exception:
    _typst_mod = None

GROSOR_PAPEL_MM: dict[str, float] = {
    "ahuesado_90g": 0.115,
    "ahuesado_80g": 0.105,
    "estucado_115g": 0.105,
    "estucado_135g": 0.120,
    "offset_80g": 0.100,
    "offset_90g": 0.110,
}

ANCHO_LIBRO_MM: float = 170.0
ALTO_LIBRO_MM: float = 240.0
SANGRADO_MM: float = 3.0
LOMO_MIN_TEXTO_MM: float = 8.0
DPI_MOSAICO_OBJETIVO: float = 300.0
MAX_PX_ANCHO_MOSAICO: int = 4600
HANDLE_DEFECTO: str = "@lascorrelativasmurcianas"

# ISO/IEC 15420 — EAN-13 (Bookland ISBN-13)
_EAN13_L: tuple[str, ...] = (
    "0001101",
    "0011001",
    "0010011",
    "0111101",
    "0100011",
    "0110001",
    "0101111",
    "0111011",
    "0110111",
    "0001011",
)
_EAN13_R: tuple[str, ...] = tuple(
    "".join("1" if b == "0" else "0" for b in pat) for pat in _EAN13_L
)
_EAN13_G: tuple[str, ...] = tuple(pat[::-1] for pat in _EAN13_R)
_EAN13_PARIDAD: tuple[str, ...] = (
    "LLLLLL",
    "LLGLGG",
    "LLGGLG",
    "LLGGGL",
    "LGLLGG",
    "LGGLLG",
    "LGGGLL",
    "LGLGLG",
    "LGLGGL",
    "LGGLGL",
)
_GUARD_INDICES: frozenset[int] = frozenset(
    (*range(0, 3), *range(45, 50), *range(92, 95))
)

EstadoIsbn = Literal["VACIO", "VALIDO", "INVALIDO"]


def calcular_lomo_mm(
    num_paginas: int,
    papel: str = "ahuesado_90g",
    tapa: str = "blanda",
) -> float:
    pags = max(24, int(num_paginas or 80))
    hojas = math.ceil(pags / 2.0)
    grosor = GROSOR_PAPEL_MM.get(papel.strip().lower(), 0.115)
    tapa_norm = tapa.strip().lower()
    extra_carton = 2.6 if tapa_norm == "dura" else 0.6
    return round(max(4.0, hojas * grosor + extra_carton), 2)


def _calcular_dc_ean13(doce_digitos: str) -> int:
    suma = sum(
        int(ch) * (1 if idx % 2 == 0 else 3)
        for idx, ch in enumerate(doce_digitos)
    )
    return (10 - (suma % 10)) % 10


def _validar_isbn10(diez_chars: str) -> bool:
    if len(diez_chars) != 10 or not diez_chars[:9].isdigit():
        return False
    ultimo = diez_chars[9]
    if ultimo == "X":
        val_ultimo = 10
    elif ultimo.isdigit():
        val_ultimo = int(ultimo)
    else:
        return False
    suma = sum(int(diez_chars[i]) * (10 - i) for i in range(9)) + val_ultimo
    return suma % 11 == 0


def normalizar_isbn_ean13(isbn_raw: str) -> tuple[EstadoIsbn, str, str]:
    """Valida ISBN-13 (o convierte ISBN-10 válido a 978-...).

    Devuelve ``(estado, digitos_13, etiqueta_formateada)``.
    """
    limpio = str(isbn_raw or "").strip().upper()
    if not limpio:
        return "VACIO", "", ""

    sin_prefijo = re.sub(r"^ISBN(?:-1[03])?[\s:]*", "", limpio).strip()
    candidato = re.sub(r"[\s\-–—]+", "", sin_prefijo)

    if len(candidato) == 10 and _validar_isbn10(candidato):
        cuerpo = "978" + candidato[:9]
        d13 = cuerpo + str(_calcular_dc_ean13(cuerpo))
        etiqueta = f"978-{candidato[:9]}-{d13[12]}"
        return "VALIDO", d13, etiqueta

    if len(candidato) == 13 and candidato.isdigit():
        if int(candidato[12]) != _calcular_dc_ean13(candidato[:12]):
            return "INVALIDO", "", ""
        if re.fullmatch(r"\d+(?:-\d+){2,5}", sin_prefijo):
            etiqueta = sin_prefijo
        else:
            etiqueta = f"{candidato[:3]}-{candidato[3:12]}-{candidato[12]}"
        return "VALIDO", candidato, etiqueta

    return "INVALIDO", "", ""


def generar_svg_ean13_barras(digitos_13: str) -> str:
    """Genera un código de barras EAN-13 vectorial puro (solo ``<rect>``)."""
    if len(digitos_13) != 13 or not digitos_13.isdigit():
        raise ValueError("Se requieren exactamente 13 dígitos numéricos para EAN-13.")
    if int(digitos_13[12]) != _calcular_dc_ean13(digitos_13[:12]):
        raise ValueError("Dígito de control EAN-13 inválido.")

    primero = int(digitos_13[0])
    patron_paridad = _EAN13_PARIDAD[primero]

    partes: list[str] = ["101"]
    for idx, ch in enumerate(digitos_13[1:7]):
        dig = int(ch)
        partes.append(_EAN13_L[dig] if patron_paridad[idx] == "L" else _EAN13_G[dig])
    partes.append("01010")
    for ch in digitos_13[7:13]:
        partes.append(_EAN13_R[int(ch)])
    partes.append("101")
    bits = "".join(partes)

    if len(bits) != 95:
        raise RuntimeError(f"Secuencia EAN-13 corrupta ({len(bits)} módulos).")

    # Quiet zones: 11 módulos a la izquierda + 95 barras + 7 a la derecha = 113
    margen_izq = 11
    alto_datos = 50
    alto_guarda = 55

    rects: list[str] = [
        '<rect x="0" y="0" width="113" height="55" fill="#FFFFFF"/>'
    ]

    run_start: int | None = None
    run_alto: int = 0
    for i, bit in enumerate(bits):
        if bit == "1":
            h_actual = alto_guarda if i in _GUARD_INDICES else alto_datos
            if run_start is None:
                run_start = i
                run_alto = h_actual
            elif h_actual != run_alto:
                rects.append(
                    f'<rect x="{margen_izq + run_start}" y="0" '
                    f'width="{i - run_start}" height="{run_alto}" fill="#000000"/>'
                )
                run_start = i
                run_alto = h_actual
        elif run_start is not None:
            rects.append(
                f'<rect x="{margen_izq + run_start}" y="0" '
                f'width="{i - run_start}" height="{run_alto}" fill="#000000"/>'
            )
            run_start = None

    if run_start is not None:
        rects.append(
            f'<rect x="{margen_izq + run_start}" y="0" '
            f'width="{len(bits) - run_start}" height="{run_alto}" fill="#000000"/>'
        )

    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 113 55" '
        'shape-rendering="crispEdges">'
        + "".join(rects)
        + "</svg>"
    )


def _guardar_portada_img(img_bytes: bytes, path_out: str, solo_bn: bool) -> bool:
    if not img_bytes:
        return False
    try:
        with Image.open(io.BytesIO(img_bytes)) as im:
            if im.size[0] < 300 or im.size[1] < 300:
                return False
            orientada = ImageOps.exif_transpose(im)
            base = orientada if orientada is not None else im
            out: Image.Image | None = None
            auto: Image.Image | None = None
            try:
                out = base.convert("L") if solo_bn else base.convert("RGB")
                img_guardar = out
                if solo_bn:
                    auto = ImageOps.autocontrast(out, cutoff=1)
                    img_guardar = auto
                img_guardar.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
                img_guardar.save(
                    path_out,
                    format="JPEG",
                    quality=93,
                    subsampling=0,
                    optimize=True,
                )
            finally:
                if auto is not None:
                    auto.close()
                if out is not None:
                    out.close()
                if orientada is not None and orientada is not im:
                    orientada.close()
            return True
    except Exception:
        return False


def _construir_mosaico_continuo(
    imgs_bytes: list[bytes],
    ancho_tot_mm: float,
    alto_tot_mm: float,
    out_path: str,
    solo_bn: bool = False,
    seed_txt: str = "",
) -> int:
    """Construye mosaico continuo edge-to-edge (incluye sangrado) y devuelve el DPI real."""
    validas: list[Image.Image] = []
    for raw in imgs_bytes:
        if not raw or len(raw) < 1200:
            continue
        try:
            with Image.open(io.BytesIO(raw)) as im:
                if im.size[0] >= 180 and im.size[1] >= 180:
                    orientada = ImageOps.exif_transpose(im)
                    base = orientada if orientada is not None else im
                    try:
                        validas.append(base.convert("RGB"))
                    finally:
                        if orientada is not None and orientada is not im:
                            orientada.close()
        except Exception:
            continue
        if len(validas) >= 64:
            break

    if not validas:
        return 0

    try:
        px_por_mm = DPI_MOSAICO_OBJETIVO / 25.4
        ancho_px = int(round(ancho_tot_mm * px_por_mm))
        if ancho_px > MAX_PX_ANCHO_MOSAICO:
            px_por_mm = MAX_PX_ANCHO_MOSAICO / max(1.0, ancho_tot_mm)
            ancho_px = MAX_PX_ANCHO_MOSAICO

        width_px = max(1800, ancho_px)
        height_px = max(1200, int(round(alto_tot_mm * px_por_mm)))
        dpi_real = int(round(px_por_mm * 25.4))

        rng = random.Random(seed_txt or "correlativas")
        rng.shuffle(validas)

        n_filas = 5
        gap = max(3, int(round(px_por_mm * 0.45)))
        row_h = max(120, (height_px - gap * (n_filas + 1)) // n_filas)
        fondo_rgb: tuple[int, int, int] = (14, 14, 14) if solo_bn else (32, 10, 10)
        canvas = Image.new("RGB", (width_px, height_px), fondo_rgb)

        try:
            idx_img = 0
            for r in range(n_filas):
                y = gap + r * (row_h + gap)
                x = -int((r % 2) * row_h * 0.48)
                while x < width_px:
                    im_src = validas[idx_img % len(validas)]
                    idx_img += 1
                    iw, ih = im_src.size
                    ratio = max(0.68, min(1.38, iw / max(1.0, float(ih))))
                    tile_w = max(int(row_h * 0.72), int(round(row_h * ratio)))
                    tile = ImageOps.fit(
                        im_src,
                        (tile_w, row_h),
                        method=Image.Resampling.LANCZOS,
                        centering=(0.5, 0.38),
                    )
                    try:
                        gray = tile.convert("L")
                        gray_auto: Image.Image | None = None
                        try:
                            gray_auto = ImageOps.autocontrast(gray, cutoff=1)
                            if solo_bn:
                                tile_final = gray_auto.convert("RGB")
                            else:
                                sep = ImageOps.colorize(
                                    gray_auto,
                                    black=(26, 12, 12),
                                    white=(236, 224, 204),
                                )
                                try:
                                    tile_final = Image.blend(tile, sep, 0.58)
                                finally:
                                    sep.close()
                        finally:
                            if gray_auto is not None:
                                gray_auto.close()
                            gray.close()
                        try:
                            canvas.paste(tile_final, (x, y))
                        finally:
                            tile_final.close()
                    finally:
                        tile.close()
                    x += tile_w + gap

            contrastada = ImageEnhance.Contrast(canvas).enhance(1.08)
            try:
                velo_col: tuple[int, int, int, int] = (
                    (14, 14, 14, 148) if solo_bn else (42, 10, 10, 142)
                )
                velo = Image.new("RGBA", (width_px, height_px), velo_col)
                base_rgba = contrastada.convert("RGBA")
                try:
                    comp_rgba = Image.alpha_composite(base_rgba, velo)
                    try:
                        comp_rgb = comp_rgba.convert("RGB")
                        try:
                            comp_rgb.save(
                                out_path,
                                format="JPEG",
                                quality=92,
                                subsampling=0,
                                optimize=True,
                                dpi=(dpi_real, dpi_real),
                            )
                        finally:
                            comp_rgb.close()
                    finally:
                        comp_rgba.close()
                finally:
                    base_rgba.close()
                    velo.close()
            finally:
                contrastada.close()
        finally:
            canvas.close()
    finally:
        for v in validas:
            try:
                v.close()
            except Exception as e:
                print(f"   [libro_cubierta L377] {type(e).__name__}: {str(e)[:60]}")

    return dpi_real


def _escribir_pdf_atomico(src_pdf: Path, out_pdf_path: str) -> None:
    destino = Path(out_pdf_path)
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp_final = destino.with_suffix(destino.suffix + ".tmp")
    try:
        tmp_final.write_bytes(src_pdf.read_bytes())
        tmp_final.replace(destino)
    except OSError:
        tmp_final.unlink(missing_ok=True)
        raise


def _compilar_typst_pdf_a2b(
    typ_path: str,
    out_pdf_path: str,
    root_dir: str,
) -> str:
    """Compila el documento Typst de forma atómica intentando PDF/A-2b con fallback."""
    tmp_pdf = Path(root_dir) / "cubierta_salida_tmp.pdf"
    errores: list[str] = []

    if _typst_mod is not None:
        compile_fn = getattr(_typst_mod, "compile", None)
        if callable(compile_fn):
            for etiqueta, stds in (("PDF/A-2b", ["a-2b"]), ("PDF-1.7", None)):
                tmp_pdf.unlink(missing_ok=True)
                try:
                    if stds is not None:
                        compile_fn(typ_path, output=str(tmp_pdf), root=root_dir, pdf_standards=stds)
                    else:
                        compile_fn(typ_path, output=str(tmp_pdf), root=root_dir)
                    if tmp_pdf.is_file() and tmp_pdf.stat().st_size > 1000:
                        _escribir_pdf_atomico(tmp_pdf, out_pdf_path)
                        return etiqueta
                    errores.append(f"python-typst {etiqueta}: PDF vacío")
                except Exception as exc:
                    errores.append(f"python-typst {etiqueta}: {str(exc)[:240]}")

    typst_bin = shutil.which("typst")
    if typst_bin is None:
        detalle = " | ".join(errores) or "ni paquete Python 'typst' ni binario CLI disponibles"
        raise RuntimeError(f"Error compilando cubierta Typst: {detalle}")

    intentos_cli: tuple[tuple[str, list[str]], ...] = (
        (
            "PDF/A-2b",
            [typst_bin, "compile", "--root", root_dir, "--pdf-standard", "a-2b", typ_path, str(tmp_pdf)],
        ),
        (
            "PDF-1.7",
            [typst_bin, "compile", "--root", root_dir, typ_path, str(tmp_pdf)],
        ),
    )
    for etiqueta, cmd in intentos_cli:
        tmp_pdf.unlink(missing_ok=True)
        res = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=120)
        if res.returncode == 0 and tmp_pdf.is_file() and tmp_pdf.stat().st_size > 1000:
            _escribir_pdf_atomico(tmp_pdf, out_pdf_path)
            return etiqueta
        err_cli = (res.stderr or res.stdout or "").strip()[:260]
        errores.append(f"cli {etiqueta} (rc={res.returncode}): {err_cli}")

    raise RuntimeError(f"Error compilando cubierta Typst: {' | '.join(errores)}")


def compilar_cubierta_desplegada(
    titulo_obra: str,
    subtitulo: str,
    num_paginas: int,
    out_pdf_path: str,
    sinopsis: str = "",
    bullets: list[str] | None = None,
    solo_bn: bool = False,
    papel: str = "ahuesado_90g",
    tapa: str = "blanda",
    isbn: str = "",
    autor: str = "Las Correlativas Murcianas",
    portada_img_bytes: bytes = b"",
    collage_imgs_bytes: list[bytes] | None = None,
    sangrado_mm: float = SANGRADO_MM,
    handle: str = "",
) -> dict[str, str | float | int | bool]:
    if _typst_mod is None and shutil.which("typst") is None:
        raise RuntimeError("Typst no está instalado para generar la cubierta desplegada.")

    sang_mm = max(2.0, min(25.0, float(sangrado_mm)))
    lomo_mm = calcular_lomo_mm(num_paginas, papel=papel, tapa=tapa)
    texto_lomo_visible = lomo_mm >= LOMO_MIN_TEXTO_MM
    if not texto_lomo_visible:
        print(
            f"   ⚠️ Lomo de {lomo_mm:.2f} mm (< {LOMO_MIN_TEXTO_MM:.1f} mm): "
            "se omite el texto en el lomo para evitar desbordes de encuadernación."
        )

    ancho_tot = round(sang_mm + ANCHO_LIBRO_MM + lomo_mm + ANCHO_LIBRO_MM + sang_mm, 2)
    alto_tot = round(sang_mm + ALTO_LIBRO_MM + sang_mm, 2)
    mark_len = round(max(0.5, sang_mm - 0.5), 2)

    estado_isbn, isbn_13, isbn_etiqueta = normalizar_isbn_ean13(isbn)
    if estado_isbn == "INVALIDO":
        print(
            f"   ⚠️ LIBRO_ISBN inválido ({isbn!r}): no se genera código de barras EAN-13 "
            "para impedir un código defectuoso en imprenta."
        )

    handle_efectivo = (
        handle.strip()
        or os.environ.get("LIBRO_HANDLE", "").strip()
        or HANDLE_DEFECTO
    )

    bg_hex = "#141414" if solo_bn else "#421111"
    velo_caja = "#121212d4" if solo_bn else "#290a0ad4"
    velo_lomo = "#101010df" if solo_bn else "#220808df"
    paper_hex = "#f6f6f6" if solo_bn else "#f4efe6"
    oro_hex = "#cccccc" if solo_bn else "#cfa95a"
    ink_hex = "#1a1817"
    err_hex = "#222222" if solo_bn else "#8b1e1e"

    sinopsis_txt = str(sinopsis or "").strip() or (
        "Obra de investigación histórica en fuente cerrada sobre la Semana Santa de Murcia capital. "
        "Cada hito cronológico está documentado en prensa antigua, actas capitulares y protocolos notariales, "
        "devolviendo a la luz hechos olvidados, acuerdos de cabildo y testimonios verificables."
    )
    bullets_lst = [str(b).strip() for b in (bullets or []) if str(b).strip()][:4]

    if lomo_mm >= 14.0:
        lomo_font_pt = 9.4
    elif lomo_mm >= 11.0:
        lomo_font_pt = 7.8
    else:
        lomo_font_pt = 6.2
    mostrar_autor_lomo = lomo_mm >= 12.0

    parent_dir = os.path.dirname(os.path.abspath(out_pdf_path))
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)

    with tempfile.TemporaryDirectory() as work_dir:
        mosaico_file = ""
        dpi_mosaico = 0
        if collage_imgs_bytes:
            dpi_mosaico = _construir_mosaico_continuo(
                collage_imgs_bytes,
                ancho_tot,
                alto_tot,
                os.path.join(work_dir, "mosaico.jpg"),
                solo_bn=solo_bn,
                seed_txt=titulo_obra,
            )
            if dpi_mosaico > 0:
                mosaico_file = "mosaico.jpg"

        img_file = ""
        if not mosaico_file and portada_img_bytes:
            if _guardar_portada_img(
                portada_img_bytes,
                os.path.join(work_dir, "cover_art.jpg"),
                solo_bn=solo_bn,
            ):
                img_file = "cover_art.jpg"

        barcode_svg_file = ""
        if estado_isbn == "VALIDO":
            svg_ean = generar_svg_ean13_barras(isbn_13)
            Path(work_dir, "ean13.svg").write_text(svg_ean, encoding="utf-8")
            barcode_svg_file = "ean13.svg"

        payload: dict[str, object] = {
            "titulo": titulo_obra,
            "subtitulo": subtitulo,
            "autor": autor,
            "handle": handle_efectivo,
            "sinopsis": sinopsis_txt,
            "bullets": bullets_lst,
            "isbn_estado": estado_isbn,
            "isbn_13": isbn_13,
            "isbn_etiqueta": isbn_etiqueta,
            "barcode_svg": barcode_svg_file,
            "d0": isbn_13[0] if len(isbn_13) == 13 else "",
            "d_izq": isbn_13[1:7] if len(isbn_13) == 13 else "",
            "d_der": isbn_13[7:13] if len(isbn_13) == 13 else "",
            "lomo_mm": lomo_mm,
            "texto_lomo_visible": texto_lomo_visible,
            "mostrar_autor_lomo": mostrar_autor_lomo,
            "num_paginas": int(num_paginas),
            "img_file": img_file,
            "mosaico_file": mosaico_file,
        }
        Path(work_dir, "cubierta.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )

        typ_code = f"""
#let D = json("cubierta.json")
#let C_BG = rgb("{bg_hex}")
#let C_VELO = rgb("{velo_caja}")
#let C_VELO_LOMO = rgb("{velo_lomo}")
#let C_CREMA = rgb("{paper_hex}")
#let C_ORO = rgb("{oro_hex}")
#let C_INK = rgb("{ink_hex}")
#let C_ERR = rgb("{err_hex}")

#let SANG = {sang_mm:.2f}mm
#let MARK = {mark_len:.2f}mm
#let W_LIB = {ANCHO_LIBRO_MM:.2f}mm
#let H_LIB = {ALTO_LIBRO_MM:.2f}mm
#let W_LOMO = {lomo_mm:.2f}mm
#let W_TOT = {ancho_tot:.2f}mm
#let H_TOT = {alto_tot:.2f}mm

#set document(
  title: D.titulo + " — Cubierta",
  author: D.autor,
  description: D.subtitulo,
  keywords: ("Semana Santa", "Murcia", "Historia", "Archivo"),
)
#set text(font: ("Liberation Serif", "DejaVu Serif"), lang: "es", hyphenate: true, fill: C_CREMA)
#set page(
  width: W_TOT,
  height: H_TOT,
  margin: 0mm,
  fill: C_BG,
  background: if D.mosaico_file != "" {{
    image(D.mosaico_file, width: 100%, height: 100%, fit: "cover")
  }} else {{ none }},
)

// Marcas de corte y plegado estrictamente dentro de la zona de sangrado
#let marca_v(x, y) = place(
  top + left,
  dx: x,
  dy: y,
  line(start: (0mm, 0mm), end: (0mm, MARK), stroke: 0.3pt + C_ORO),
)
#let marca_h(x, y) = place(
  top + left,
  dx: x,
  dy: y,
  line(start: (0mm, 0mm), end: (MARK, 0mm), stroke: 0.3pt + C_ORO),
)

// Corte exterior (esquinas)
#marca_v(SANG, 0mm)
#marca_v(W_TOT - SANG, 0mm)
#marca_v(SANG, H_TOT - MARK)
#marca_v(W_TOT - SANG, H_TOT - MARK)
#marca_h(0mm, SANG)
#marca_h(W_TOT - MARK, SANG)
#marca_h(0mm, H_TOT - SANG)
#marca_h(W_TOT - MARK, H_TOT - SANG)

// Plegado del lomo (solo en sangrado para evitar líneas desfasadas en corte)
#marca_v(SANG + W_LIB, 0mm)
#marca_v(SANG + W_LIB, H_TOT - MARK)
#marca_v(SANG + W_LIB + W_LOMO, 0mm)
#marca_v(SANG + W_LIB + W_LOMO, H_TOT - MARK)

#grid(
  columns: (SANG + W_LIB, W_LOMO, W_LIB + SANG),
  rows: (100%,),
  // 1. CONTRAPORTADA
  box(
    width: 100%,
    height: 100%,
    inset: (left: SANG + 16mm, right: 16mm, top: SANG + 20mm, bottom: SANG + 18mm),
  )[
    #rect(width: 100%, height: 100%, fill: C_VELO, stroke: 0.7pt + C_ORO, inset: 10mm)[
      #text(size: 7.8pt, weight: "bold", fill: C_ORO, tracking: 1.4pt)[HISTORIA DOCUMENTAL DE MURCIA]
      #v(4mm)
      #line(length: 26mm, stroke: 1.1pt + C_ORO)
      #v(6mm)
      #par(justify: true, leading: 0.64em)[
        #text(size: 9.4pt, fill: C_CREMA)[#D.sinopsis]
      ]
      #if D.bullets.len() > 0 [
        #v(6mm)
        #set text(size: 8.5pt, fill: C_ORO)
        #set par(justify: false, leading: 0.56em)
        #for b in D.bullets [• #text(fill: C_CREMA)[#b] \\ ]
      ]
      #v(1fr)
      #grid(
        columns: (1fr, 42mm),
        gutter: 4mm,
        align: (left + bottom, right + bottom),
        [
          #text(size: 8.0pt, weight: "bold", fill: C_ORO)[#D.autor] \\
          #text(size: 7.1pt, fill: C_CREMA)[#D.handle · #D.num_paginas págs.]
        ],
        if D.isbn_estado == "VALIDO" and D.barcode_svg != "" [
          #rect(
            width: 42mm,
            height: 27mm,
            fill: white,
            stroke: 0.35pt + C_ORO,
            inset: (x: 2.35mm, top: 1.5mm, bottom: 1.3mm),
          )[
            #set text(font: ("Liberation Sans", "DejaVu Sans"), fill: black, hyphenate: false)
            #align(center)[
              #text(size: 5.8pt, weight: "bold", tracking: 0.25pt)[ISBN #D.isbn_etiqueta]
              #v(0.7mm)
              #image(D.barcode_svg, width: 37.29mm, height: 18.15mm)
              #v(0.45mm)
              #box(width: 37.29mm)[
                #grid(
                  columns: (11fr, 3fr, 42fr, 5fr, 42fr, 10fr),
                  align: (center, center, center, center, center, center),
                  text(size: 6.4pt, weight: "bold")[#D.d0],
                  [],
                  text(size: 6.4pt, weight: "bold", tracking: 0.85pt)[#D.d_izq],
                  [],
                  text(size: 6.4pt, weight: "bold", tracking: 0.85pt)[#D.d_der],
                  [],
                )
              ]
            ]
          ]
        ] else if D.isbn_estado == "INVALIDO" [
          #rect(width: 42mm, height: 24mm, fill: white, stroke: 0.9pt + C_ERR, inset: 2.5mm)[
            #align(center + horizon)[
              #text(size: 6.0pt, weight: "bold", fill: C_ERR)[ISBN INVÁLIDO] \\
              #v(1mm)
              #text(size: 5.4pt, fill: C_INK)[Revisar dígito de control antes de imprenta]
            ]
          ]
        ] else [
          #rect(width: 42mm, height: 24mm, fill: white, stroke: 0.45pt + C_ORO, inset: 2.5mm)[
            #align(center + horizon)[
              #text(size: 5.8pt, fill: C_INK)[ESPACIO RESERVADO \\ ISBN / EAN-13]
            ]
          ]
        ],
      )
    ]
  ],
  // 2. LOMO CALCULADO (sin texto si < 8 mm para proteger de desvíos de plegado)
  box(width: 100%, height: 100%, fill: C_VELO_LOMO)[
    #if D.texto_lomo_visible [
      #align(center + horizon)[
        #rotate(-90deg, reflow: true)[
          #box(width: H_LIB - 34mm)[
            #if D.mostrar_autor_lomo [
              #grid(
                columns: (1fr, auto),
                gutter: 4mm,
                align: (left + horizon, right + horizon),
                text(size: {lomo_font_pt:.1f}pt, weight: "bold", fill: C_CREMA)[#upper(D.titulo)],
                text(size: 6.6pt, fill: C_ORO)[#D.autor],
              )
            ] else [
              #align(center + horizon)[
                #text(size: {lomo_font_pt:.1f}pt, weight: "bold", fill: C_CREMA)[#upper(D.titulo)]
              ]
            ]
          ]
        ]
      ]
    ]
  ],
  // 3. PORTADA
  box(
    width: 100%,
    height: 100%,
    inset: (left: 16mm, right: SANG + 16mm, top: SANG + 20mm, bottom: SANG + 18mm),
  )[
    #rect(width: 100%, height: 100%, stroke: 1.2pt + C_ORO, inset: 3.5mm)[
      #rect(width: 100%, height: 100%, fill: C_VELO, stroke: 0.45pt + C_ORO, inset: 10mm)[
        #align(center)[
          #v(4mm)
          #text(size: 8.2pt, weight: "bold", fill: C_ORO, tracking: 1.8pt)[LAS CORRELATIVAS MURCIANAS]
          #v(5mm)
          #line(length: 34mm, stroke: 1.1pt + C_ORO)
          #v(1fr)
          #par(justify: false, leading: 0.36em)[
            #text(size: 21pt, weight: "bold", fill: C_CREMA)[#upper(D.titulo)]
          ]
          #v(5mm)
          #text(size: 10.6pt, style: "italic", fill: C_ORO)[#D.subtitulo]
          #v(8mm)
          #if D.img_file != "" [
            #rect(width: 76mm, height: 76mm, stroke: 0.8pt + C_ORO, inset: 2pt, fill: C_BG)[
              #align(center + horizon, image(D.img_file, width: 100%, height: 100%, fit: "contain"))
            ]
          ] else [
            #line(length: 34mm, stroke: 1.1pt + C_ORO)
          ]
          #v(1fr)
          #text(size: 8.6pt, weight: "bold", fill: C_ORO, tracking: 1.2pt)[EDICIÓN HISTÓRICA Y DOCUMENTAL]
        ]
      ]
    ]
  ],
)
"""
        typ_path = os.path.join(work_dir, "cubierta.typ")
        Path(typ_path).write_text(typ_code, encoding="utf-8")
        pdf_standard = _compilar_typst_pdf_a2b(typ_path, out_pdf_path, work_dir)

    return {
        "out_pdf": out_pdf_path,
        "lomo_mm": lomo_mm,
        "texto_lomo_visible": texto_lomo_visible,
        "sangrado_mm": sang_mm,
        "ancho_total_mm": ancho_tot,
        "alto_total_mm": alto_tot,
        "num_paginas_interior": int(num_paginas),
        "papel": papel,
        "tapa": tapa,
        "mosaico_usado": bool(mosaico_file),
        "dpi_mosaico": dpi_mosaico,
        "isbn_estado": estado_isbn,
        "isbn_normalizado": isbn_etiqueta,
        "ean13_svg_generado": estado_isbn == "VALIDO",
        "pdf_standard": pdf_standard,
    }
