import io
import json
import math
import os
import random
import tempfile

from PIL import Image, ImageEnhance, ImageOps

try:
    import typst
except Exception:
    typst = None

GROSOR_PAPEL_MM = {
    "ahuesado_90g": 0.115,
    "estucado_115g": 0.105,
    "offset_80g": 0.100,
}

ANCHO_LIBRO_MM = 170.0
ALTO_LIBRO_MM = 240.0
SANGRADO_MM = 3.0


def calcular_lomo_mm(num_paginas: int, papel: str = "ahuesado_90g", tapa: str = "blanda") -> float:
    pags = max(24, int(num_paginas or 80))
    hojas = math.ceil(pags / 2.0)
    grosor = GROSOR_PAPEL_MM.get(papel, 0.115)
    extra_carton = 2.6 if tapa == "dura" else 0.6
    return round(max(5.0, hojas * grosor + extra_carton), 2)


def _guardar_portada_img(img_bytes: bytes, path_out: str, solo_bn: bool) -> bool:
    if not img_bytes:
        return False
    try:
        with Image.open(io.BytesIO(img_bytes)) as im:
            if im.size[0] < 300 or im.size[1] < 300:
                return False
            out = im.convert("L") if solo_bn else im.convert("RGB")
            out.thumbnail((2200, 2200), Image.Resampling.LANCZOS)
            out.save(path_out, format="JPEG", quality=93, optimize=True)
            out.close()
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
) -> bool:
    """Construye un mosaico continuo (Contraportada + Lomo + Portada) en ladrillo con velo editorial."""
    validas = []
    for raw in (imgs_bytes or []):
        if not raw or len(raw) < 1200:
            continue
        try:
            with Image.open(io.BytesIO(raw)) as im:
                if im.size[0] >= 180 and im.size[1] >= 180:
                    validas.append(ImageOps.exif_transpose(im).convert("RGB"))
        except Exception:
            continue
        if len(validas) >= 60:
            break

    if not validas:
        return False

    # ~215 DPI reales sobre la cubierta desplegada (~3050 x 2090 px)
    px_por_mm = 8.5
    W = max(1600, int(round(ancho_tot_mm * px_por_mm)))
    H = max(1100, int(round(alto_tot_mm * px_por_mm)))

    rng = random.Random(seed_txt or "correlativas")
    rng.shuffle(validas)

    n_filas = 5
    gap = 4
    row_h = (H - gap * (n_filas + 1)) // n_filas
    canvas = Image.new("RGB", (W, H), (14, 14, 14) if solo_bn else (32, 10, 10))

    idx_img = 0
    for r in range(n_filas):
        y = gap + r * (row_h + gap)
        x = -int((r % 2) * row_h * 0.48)  # desplazamiento en ladrillo para romper líneas rectas
        while x < W:
            im_src = validas[idx_img % len(validas)]
            idx_img += 1
            iw, ih = im_src.size
            ratio = max(0.68, min(1.38, iw / max(1.0, float(ih))))
            tile_w = max(int(row_h * 0.72), int(round(row_h * ratio)))
            tile = ImageOps.fit(im_src, (tile_w, row_h), method=Image.Resampling.LANCZOS, centering=(0.5, 0.38))
            if solo_bn:
                tile = tile.convert("L").convert("RGB")
            else:
                # Duotono cálido sutil para dar unidad editorial a fotos de distintas épocas
                gray = tile.convert("L")
                sep = ImageOps.colorize(gray, black=(26, 12, 12), white=(236, 224, 204))
                tile = Image.blend(tile, sep, 0.58)
                gray.close()
                sep.close()
            canvas.paste(tile, (x, y))
            tile.close()
            x += tile_w + gap

    for v in validas:
        try:
            v.close()
        except Exception:
            pass

    # Velo editorial suave para que los títulos contrasten sin tapar las fotografías
    canvas = ImageEnhance.Contrast(canvas).enhance(1.08)
    velo_col = (14, 14, 14, 148) if solo_bn else (42, 10, 10, 142)
    velo = Image.new("RGBA", (W, H), velo_col)
    comp = Image.alpha_composite(canvas.convert("RGBA"), velo).convert("RGB")
    canvas.close()
    velo.close()
    comp.save(out_path, format="JPEG", quality=92, optimize=True)
    comp.close()
    return True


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
) -> dict:
    if typst is None:
        raise RuntimeError("Typst no está instalado para generar la cubierta desplegada.")

    lomo_mm = calcular_lomo_mm(num_paginas, papel=papel, tapa=tapa)
    ancho_tot = round(SANGRADO_MM + ANCHO_LIBRO_MM + lomo_mm + ANCHO_LIBRO_MM + SANGRADO_MM, 2)
    alto_tot = round(SANGRADO_MM + ALTO_LIBRO_MM + SANGRADO_MM, 2)

    bg_hex = "#141414" if solo_bn else "#421111"
    velo_caja = "#121212d4" if solo_bn else "#290a0ad4"
    velo_lomo = "#101010df" if solo_bn else "#220808df"
    paper_hex = "#f4efe6" if not solo_bn else "#f6f6f6"
    oro_hex = "#cccccc" if solo_bn else "#cfa95a"
    ink_hex = "#1a1817"

    sinopsis_txt = str(sinopsis or "").strip() or (
        "Obra de investigación histórica en fuente cerrada sobre la Semana Santa de Murcia capital. "
        "Cada hito cronológico está documentado en prensa antigua, actas capitulares y protocolos notariales, "
        "devolviendo a la luz hechos olvidados, acuerdos de cabildo y testimonios verificables."
    )
    bullets_lst = [str(b).strip() for b in (bullets or []) if str(b).strip()][:4]

    with tempfile.TemporaryDirectory() as work_dir:
        mosaico_file = ""
        if collage_imgs_bytes and _construir_mosaico_continuo(
            collage_imgs_bytes, ancho_tot, alto_tot, os.path.join(work_dir, "mosaico.jpg"),
            solo_bn=solo_bn, seed_txt=titulo_obra,
        ):
            mosaico_file = "mosaico.jpg"

        img_file = ""
        if not mosaico_file and portada_img_bytes and _guardar_portada_img(portada_img_bytes, os.path.join(work_dir, "cover_art.jpg"), solo_bn):
            img_file = "cover_art.jpg"

        payload = {
            "titulo": titulo_obra,
            "subtitulo": subtitulo,
            "autor": autor,
            "sinopsis": sinopsis_txt,
            "bullets": bullets_lst,
            "isbn": isbn or "ESPACIO RESERVADO ISBN / CÓDIGO DE BARRAS",
            "lomo_mm": lomo_mm,
            "num_paginas": num_paginas,
            "img_file": img_file,
            "mosaico_file": mosaico_file,
        }
        with open(os.path.join(work_dir, "cubierta.json"), "w", encoding="utf-8") as fj:
            json.dump(payload, fj, ensure_ascii=False)

        typ_code = f"""
#let D = json("cubierta.json")
#let C_BG = rgb("{bg_hex}")
#let C_VELO = rgb("{velo_caja}")
#let C_VELO_LOMO = rgb("{velo_lomo}")
#let C_CREMA = rgb("{paper_hex}")
#let C_ORO = rgb("{oro_hex}")
#let C_INK = rgb("{ink_hex}")
#let SANG = {SANGRADO_MM}mm
#let W_LIB = {ANCHO_LIBRO_MM}mm
#let H_LIB = {ALTO_LIBRO_MM}mm
#let W_LOMO = {lomo_mm}mm

#set document(title: D.titulo + " — Cubierta", author: D.autor)
#set text(font: ("Liberation Serif", "DejaVu Serif"), lang: "es", hyphenate: true, fill: C_CREMA)
#set page(
  width: {ancho_tot}mm,
  height: {alto_tot}mm,
  margin: 0mm,
  fill: C_BG,
  background: if D.mosaico_file != "" {{
    image(D.mosaico_file, width: 100%, height: 100%, fit: "cover")
  }} else {{ none }},
)

// Guías discretas de plegado del lomo en zona de sangrado
#place(top + left, dx: SANG + W_LIB, dy: 0mm, line(angle: 90deg, length: SANG, stroke: 0.35pt + C_ORO))
#place(bottom + left, dx: SANG + W_LIB, dy: 0mm, line(angle: 90deg, length: SANG, stroke: 0.35pt + C_ORO))
#place(top + left, dx: SANG + W_LIB + W_LOMO, dy: 0mm, line(angle: 90deg, length: SANG, stroke: 0.35pt + C_ORO))
#place(bottom + left, dx: SANG + W_LIB + W_LOMO, dy: 0mm, line(angle: 90deg, length: SANG, stroke: 0.35pt + C_ORO))

#grid(
  columns: (SANG + W_LIB, W_LOMO, W_LIB + SANG),
  rows: (100%,),
  // 1. CONTRAPORTADA
  box(width: 100%, height: 100%, inset: (left: SANG + 16mm, right: 16mm, top: SANG + 20mm, bottom: SANG + 18mm))[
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
        #set text(size: 8.6pt, fill: C_ORO)
        #set par(justify: false, leading: 0.55em)
        #for b in D.bullets [• #text(fill: C_CREMA)[#b] \\ ]
      ]
      #v(1fr)
      #grid(
        columns: (1fr, 40mm),
        align: (left + bottom, right + bottom),
        [
          #text(size: 8.0pt, weight: "bold", fill: C_ORO)[#D.autor] \\
          #text(size: 7.2pt, fill: C_CREMA)[@lascorrelativasmurcianas · #D.num_paginas págs.]
        ],
        rect(width: 38mm, height: 22mm, fill: white, stroke: 0.4pt + C_ORO, inset: 3pt)[
          #align(center + horizon, text(size: 6.4pt, fill: C_INK)[#D.isbn])
        ],
      )
    ]
  ],
  // 2. LOMO CALCULADO (fondo translúcido para continuidad del mosaico y lectura nítida)
  box(width: 100%, height: 100%, fill: C_VELO_LOMO, stroke: (x: 0.35pt + C_ORO))[
    #align(center + horizon)[
      #rotate(-90deg, reflow: true)[
        #box(width: H_LIB - 32mm)[
          #grid(
            columns: (1fr, auto),
            align: (left + horizon, right + horizon),
            text(size: if W_LOMO >= 14mm {{ 9.2pt }} else {{ 7.2pt }}, weight: "bold", fill: C_CREMA)[#upper(D.titulo)],
            text(size: 6.8pt, fill: C_ORO)[#D.autor],
          )
        ]
      ]
    ]
  ],
  // 3. PORTADA
  box(width: 100%, height: 100%, inset: (left: 16mm, right: SANG + 16mm, top: SANG + 20mm, bottom: SANG + 18mm))[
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
        with open(typ_path, "w", encoding="utf-8") as ft:
            ft.write(typ_code)
        typst.compile(typ_path, output=out_pdf_path, root=work_dir)

    return {
        "out_pdf": out_pdf_path,
        "lomo_mm": lomo_mm,
        "ancho_total_mm": ancho_tot,
        "alto_total_mm": alto_tot,
        "num_paginas_interior": num_paginas,
        "papel": papel,
        "mosaico_usado": bool(mosaico_file),
    }
