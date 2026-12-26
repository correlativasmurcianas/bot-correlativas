"""Archivo Actualizado #3 — Compilador editorial Typst 17×24 cm (Libro 2 — Salzillo).

Reemplazo completo y retrocompatible de `salzillo_libro_typst.py`.
- Compilación atómica reproducible PDF/A-2a + PDF/UA-1 (fallback escalonado loggeado a a-2b y estándar).
- QR vectoriales con soporte de URLs públicas verificadas (AGRM, Digitum UM, Sede Catastro).
- Inclusión de planos vectoriales SVG y registro maestro de fuentes y signaturas.

Compatible con Python 3.12+, Astral ty 1.0, ruff (E9,F63,F7,F82,F823) y tests_sistema.py.
Cero tokens IA consumidos.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pymupdf

import libro_derechos as ld
import salzillo_libro_agentes as sla

typst: Any = None
try:
    import typst as _typst

    typst = _typst
except Exception:
    pass

segno: Any = None
try:
    import segno as _segno

    segno = _segno
except Exception:
    pass

lmp_fb: Any = None
try:
    import libro_maquetador_pdf as _lmp_fb

    lmp_fb = _lmp_fb
except Exception:
    pass

try:
    TZ_ES: Any = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

ANCHO_MM = 170
ALTO_MM = 240
TIMESTAMP_REPRODUCIBLE_UTC = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)

GROSOR_HOJA_MM = {
    "ahuesado_90g": 0.115,
    "estucado_115g": 0.105,
    "offset_80g": 0.100,
}

LIBRO_AUTOR = os.environ.get("SALZILLO_AUTOR", "Las Correlativas Murcianas").strip()
LIBRO_ISBN = os.environ.get("SALZILLO_ISBN", "").strip()
LIBRO_DEPOSITO_LEGAL = os.environ.get("SALZILLO_DEPOSITO_LEGAL", "").strip()
LIBRO_IMPRENTA = os.environ.get("SALZILLO_IMPRENTA", "").strip()

_URLS_PUBLICAS_PERMITIDAS_RE = re.compile(
    r"(?:carm\.es|digitum\.um\.es|sedecatastro\.gob\.es|regmurcia\.com|archivodemurcia\.es|mcu\.es|bne\.es)",
    re.IGNORECASE,
)


def _sha256_archivo(ruta: Path) -> str:
    h = hashlib.sha256()
    with ruta.open("rb") as fh:
        for bloque in iter(lambda: fh.read(65536), b""):
            h.update(bloque)
    return h.hexdigest()


def _es_url_publica_verificada(url: str) -> bool:
    u = str(url or "").strip()
    return bool(u.startswith("https://") and _URLS_PUBLICAS_PERMITIDAS_RE.search(u))


def _guardar_qr_svg(url: str, path_svg: str, solo_bn: bool = True, bg_hex: str = "#ffffff") -> bool:
    u = str(url or "").strip()
    if not u.startswith("http"):
        return False
    dark_color = "#111111" if solo_bn else "#1a1817"
    if segno is not None:
        try:
            qr = segno.make_qr(u, error="m")
            qr.save(path_svg, kind="svg", scale=4, border=1, dark=dark_color, light=bg_hex)
            return True
        except Exception:
            pass
    if lmp_fb is not None and hasattr(lmp_fb, "_generar_qr_matriz"):
        mat = lmp_fb._generar_qr_matriz(u)
        if mat:
            n = len(mat)
            vb = n + 2
            rects = [f'<rect width="{vb}" height="{vb}" fill="{bg_hex}"/>']
            for r in range(n):
                for c in range(n):
                    if mat[r][c]:
                        rects.append(f'<rect x="{c + 1}" y="{r + 1}" width="1" height="1" fill="{dark_color}"/>')
            svg = (
                f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb} {vb}" '
                f'shape-rendering="crispEdges">{"".join(rects)}</svg>'
            )
            Path(path_svg).write_text(svg, encoding="utf-8")
            return True
    return False


def _pulir_es(texto: str) -> str:
    s = str(texto or "").strip()
    s = s.replace("...", "…")
    s = re.sub(r"[ \t]+([,.;:!?])", r"\1", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s


def _preambulo_typst(titulo: str, solo_bn: bool, perfil: str) -> str:
    bg = "#ffffff" if (solo_bn or perfil == "final") else "#faf7f2"
    accent = "#1a1a1a" if solo_bn else "#6a1b1a"
    oro = "#5a5a5a" if solo_bn else "#9a7b3e"
    box = "#f4f4f4" if solo_bn else "#f1ebe0"
    muted = "#4f4f4f" if solo_bn else "#5c4f47"
    rule = "#b8b8b8" if solo_bn else "#c8bca8"
    tit_json = json.dumps(titulo, ensure_ascii=False)
    aut_json = json.dumps(LIBRO_AUTOR, ensure_ascii=False)
    return f"""
#let C_BG = rgb("{bg}")
#let C_ACCENT = rgb("{accent}")
#let C_ORO = rgb("{oro}")
#let C_BOX = rgb("{box}")
#let C_MUTED = rgb("{muted}")
#let C_RULE = rgb("{rule}")
#let C_INK = rgb("#141414")
#let DATA = json("datos.json")
#let ST_HF = state("mostrar_hf", false)
#let ST_SEC = state("sec_actual", "")

#set document(title: {tit_json}, author: {aut_json}, keywords: ("Francisco Salzillo", "Murcia", "Protocolos Notariales", "Catastro", "Escultura Barroca"))
#set text(font: ("Liberation Serif", "Libertinus Serif", "DejaVu Serif"), size: 9.3pt, lang: "es", region: "ES", hyphenate: true, fill: C_INK)
#set par(justify: true, leading: 0.64em, spacing: 0.74em)

#set page(
  width: {ANCHO_MM}mm,
  height: {ALTO_MM}mm,
  binding: left,
  fill: C_BG,
  margin: (inside: 20mm, outside: 14mm, top: 19mm, bottom: 18mm),
  header: context {{
    if ST_HF.get() {{
      let pn = counter(page).get().first()
      let sc = ST_SEC.get()
      set text(size: 6.9pt, fill: C_MUTED, tracking: 0.4pt)
      if calc.odd(pn) {{
        grid(columns: (1fr, auto), align(left, upper(sc)), align(right, str(pn)))
      }} else {{
        grid(columns: (auto, 1fr), align(left, str(pn)), align(right, upper(DATA.titulo_corto)))
      }}
      v(-4pt)
      line(length: 100%, stroke: 0.4pt + C_RULE)
    }}
  }},
  footer: context {{
    if ST_HF.get() {{
      align(center, text(size: 6.8pt, fill: C_MUTED)[Las Correlativas Murcianas · Colección Salzillo])
    }}
  }},
)

#let portada(kicker, tit, sub, meta) = {{
  ST_HF.update(false)
  align(center + horizon)[
    #rect(width: 100%, height: 100%, stroke: 1.2pt + C_ACCENT, inset: 6mm)[
      #rect(width: 100%, height: 100%, stroke: 0.4pt + C_ORO, inset: 8mm)[
        #v(1fr)
        #text(size: 8.2pt, weight: "bold", fill: C_ORO, tracking: 1.8pt)[#upper(kicker)]
        #v(6mm)
        #line(length: 36mm, stroke: 1.1pt + C_ORO)
        #v(10mm)
        #par(justify: false, leading: 0.36em)[
          #text(size: 20pt, weight: "bold", fill: C_ACCENT)[#upper(tit)]
        ]
        #v(6mm)
        #par(justify: false)[#text(size: 10.6pt, style: "italic", fill: C_MUTED)[#sub]]
        #v(10mm)
        #line(length: 36mm, stroke: 1.1pt + C_ORO)
        #v(14mm)
        #block(width: 86%, fill: C_BOX, inset: 10pt, stroke: 0.4pt + C_RULE)[
          #set text(size: 8.1pt, fill: C_INK)
          #set par(justify: false, leading: 0.65em)
          #align(left)[#for m in meta [• #m \\ ]]
        ]
        #v(1fr)
      ]
    ]
  ]
  pagebreak()
}}

#let portada_parte(etq, tit, desc) = {{
  ST_HF.update(false)
  align(center + horizon)[
    #text(size: 8.5pt, weight: "bold", fill: C_ORO, tracking: 2pt)[#upper(etq)]
    #v(5mm)
    #line(length: 28mm, stroke: 1.0pt + C_ORO)
    #v(8mm)
    #par(justify: false)[#text(size: 18pt, weight: "bold", fill: C_ACCENT)[#tit]]
    #v(5mm)
    #block(width: 78%)[#par(justify: false)[#text(size: 9.8pt, style: "italic", fill: C_MUTED)[#desc]]]
  ]
  pagebreak()
}}

#let render_capitulo_p1(c) = {{
  ST_HF.update(true)
  ST_SEC.update(c.titulo)
  text(size: 7.2pt, weight: "bold", fill: C_ORO, tracking: 1.0pt)[CAPÍTULO BIOGRÁFICO]
  v(2pt)
  par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[#c.titulo]]
  v(3pt)
  line(length: 20mm, stroke: 1.2pt + C_ACCENT)
  v(6pt)
  for p_txt in c.parrafos {{
    par(p_txt)
  }}
  if c.citas.len() > 0 {{
    v(4pt)
    block(breakable: false, width: 100%, inset: (left: 8pt, right: 8pt, y: 6pt), fill: C_BOX, stroke: (left: 2.2pt + C_ACCENT))[
      #set text(size: 8.4pt, style: "italic")
      #for q in c.citas [«#q» #linebreak()]
    ]
  }}
  if c.fuentes.len() > 0 {{
    v(5pt)
    block(breakable: false, width: 100%, inset: (top: 4pt), stroke: (top: 0.4pt + C_RULE))[
      #set text(size: 6.7pt, fill: C_MUTED)
      #set par(justify: false, leading: 0.42em)
      *Fuentes de este capítulo:* \\
      #for f in c.fuentes [
        [#f.ref] #f.anio · *#f.sig* (#f.tipo) \\
      ]
    ]
  }}
  pagebreak()
}}

#let render_obra_p2(o) = {{
  ST_SEC.update("Catálogo material · " + o.anio)
  block(breakable: false, below: 8pt, width: 100%, inset: (bottom: 6pt), stroke: (bottom: 0.5pt + C_RULE))[
    #text(size: 6.9pt, weight: "bold", fill: C_ORO, tracking: 0.8pt)[#o.fecha · #o.signatura · #upper(o.autor)]
    #v(1.5pt)
    #par(justify: false)[#text(size: 12.2pt, weight: "bold", fill: C_ACCENT)[#o.obra]]
    #v(2pt)
    #text(size: 7.8pt, fill: C_MUTED)[*Comitente:* #o.comitente · *Lugar:* #o.lugar · *Precio:* #o.importe]
    #v(4pt)
    #for p_t in o.narrativa {{
      par(p_t)
    }}
    #block(width: 100%, fill: C_BOX, inset: 7pt, stroke: 0.35pt + C_RULE)[
      #set text(size: 7.5pt)
      #set par(justify: false, leading: 0.5em, spacing: 0.35em)
      *Entrega original (s. XVIII):* #o.entrega_s18 \\
      *Transformaciones (ss. XIX–XXI):* #o.transformaciones \\
      *Incidentes, 1936–1940 y restauraciones:* #o.guerra_rest \\
      *Paradero actual:* #o.paradero
    ]
    #if o.citas.len() > 0 [
      #v(3pt)
      #set text(size: 7.8pt, style: "italic", fill: C_INK)
      #for q in o.citas [«#q» #linebreak()]
    ]
    #if o.qr_file != "" [
      #v(3pt)
      #grid(columns: (1fr, 14mm), column-gutter: 3mm, align: (left + horizon, right + horizon),
        text(size: 6.8pt, fill: C_ACCENT, weight: "bold")[Consultar protocolo o fuente original ↗ (o escanear QR)],
        link(o.url, image(o.qr_file, width: 13.5mm, alt: "Código QR al expediente documental")),
      )
    ]
  ]
}}
"""


def _invocar_typst_compile_seguro(
    typ_path: str,
    tmp_pdf: str,
    root_dir: str,
    pdf_standards: list[str] | str | None,
) -> None:
    kwargs: dict[str, Any] = {"output": tmp_pdf, "root": root_dir}
    if pdf_standards is not None:
        kwargs["pdf_standards"] = pdf_standards
    try:
        typst.compile(typ_path, timestamp=TIMESTAMP_REPRODUCIBLE_UTC, **kwargs)
    except TypeError:
        typst.compile(typ_path, **kwargs)


def _compilar_typst_escalonado(
    work_dir: str,
    typ_code: str,
    payload: dict[str, Any],
    out_pdf_path: str,
    usar_pdfa: bool = False,
) -> tuple[bool, str]:
    if typst is None:
        return False, "typst_no_instalado"

    json_path = os.path.join(work_dir, "datos.json")
    typ_path = os.path.join(work_dir, "obra.typ")
    tmp_pdf = os.path.join(work_dir, "salida_tmp.pdf")
    Path(json_path).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    Path(typ_path).write_text(typ_code, encoding="utf-8")

    intentos: list[tuple[str, list[str] | str | None]] = (
        [
            ("a-2a+ua-1", ["a-2a", "ua-1"]),
            ("a-2b", "a-2b"),
            ("standard", None),
        ]
        if usar_pdfa
        else [("standard", None)]
    )

    for etiqueta, stds in intentos:
        try:
            _invocar_typst_compile_seguro(typ_path, tmp_pdf, work_dir, stds)
            if os.path.exists(tmp_pdf) and os.path.getsize(tmp_pdf) > 1000:
                destino = Path(out_pdf_path)
                destino.parent.mkdir(parents=True, exist_ok=True)
                tmp_final = destino.with_suffix(destino.suffix + ".tmp")
                tmp_final.write_bytes(Path(tmp_pdf).read_bytes())
                tmp_final.replace(destino)
                return True, etiqueta
        except Exception as exc:
            print(f"   ⚠️ Typst Salzillo intento [{etiqueta}] falló: {str(exc)[:180]}")
    return False, "typst_error"


def compilar_obra_salzillo_pdf(
    titulo_obra: str,
    subtitulo: str,
    caps_parte1: list[dict[str, Any]],
    obras_parte2: list[dict[str, Any]],
    dossier_seda: dict[str, Any],
    biografias_rows: list[list[Any]],
    svg_centro_path: str,
    leyenda_centro: list[dict[str, Any]],
    obras_exteriores: list[dict[str, Any]],
    svg_huerta_path: str,
    leyenda_huerta: list[dict[str, Any]],
    fuentes_maestras: list[dict[str, Any]],
    out_pdf_path: str,
    solo_bn: bool = True,
    perfil: str = "borrador",
    url_mapa_web: str = "",
) -> dict[str, Any]:
    if typst is None:
        raise RuntimeError("typst no está instalado en este entorno.")

    bg_hex = "#ffffff" if (solo_bn or perfil == "final") else "#faf7f2"
    with tempfile.TemporaryDirectory() as td:
        has_c = os.path.exists(svg_centro_path)
        has_h = os.path.exists(svg_huerta_path)
        if has_c:
            with open(svg_centro_path, "rb") as fs, open(os.path.join(td, "plano_centro.svg"), "wb") as fd:
                fd.write(fs.read())
        if has_h:
            with open(svg_huerta_path, "rb") as fs, open(os.path.join(td, "plano_huerta.svg"), "wb") as fd:
                fd.write(fs.read())

        qr_mapa = ""
        if url_mapa_web and _guardar_qr_svg(url_mapa_web, os.path.join(td, "qr_mapa.svg"), solo_bn=solo_bn, bg_hex=bg_hex):
            qr_mapa = "qr_mapa.svg"

        p1_json: list[dict[str, Any]] = []
        for idx, c in enumerate(caps_parte1, start=1):
            pars = [_pulir_es(str(p)) for p in str(c.get("texto") or "").split("\n") if str(p).strip()]
            if not pars:
                continue
            p1_json.append({
                "lbl": f"p1-{idx}",
                "titulo": _pulir_es(str(c.get("titulo") or f"Capítulo {idx}")),
                "parrafos": pars,
                "citas": [str(q).strip("«» ") for q in (c.get("citas") or [])[:4] if str(q).strip()],
                "fuentes": c.get("fuentes") or [],
            })

        p2_json: list[dict[str, Any]] = []
        for idx, o in enumerate(obras_parte2, start=1):
            qr_f = ""
            u_o = str(o.get("drive_url") or "").strip()
            # En perfil final se habilitan QRs de fuentes públicas verificadas (AGRM/CARM, Digitum, Catastro)
            if u_o and (perfil != "final" or _es_url_publica_verificada(u_o)):
                fn_q = f"qr_ob_{idx}.svg"
                if _guardar_qr_svg(u_o, os.path.join(td, fn_q), solo_bn=solo_bn, bg_hex=bg_hex):
                    qr_f = fn_q
            p2_json.append({
                "lbl": f"p2-{idx}",
                "anio": str(o.get("anio") or "s/f"),
                "fecha": str(o.get("fecha") or "-"),
                "autor": str(o.get("autor") or "Francisco Salzillo"),
                "obra": _pulir_es(str(o.get("obra") or "")),
                "comitente": _pulir_es(str(o.get("comitente") or "-")),
                "lugar": _pulir_es(str(o.get("lugar") or "Murcia")),
                "importe": str(o.get("importe_literal") or "[ilegible]"),
                "signatura": str(o.get("signatura") or "-"),
                "narrativa": [_pulir_es(str(p)) for p in str(o.get("narrativa") or "").split("\n") if str(p).strip()],
                "entrega_s18": _pulir_es(str(o.get("entrega_s18") or "No documentado en el corpus consultado.")),
                "transformaciones": _pulir_es(str(o.get("transformaciones") or "No documentado en el corpus consultado.")),
                "guerra_rest": _pulir_es(str(o.get("guerra_restauraciones") or "No documentado en el corpus consultado.")),
                "paradero": _pulir_es(str(o.get("paradero") or "No documentado en el corpus consultado.")),
                "citas": [str(q).strip("«» ") for q in (o.get("citas") or [])[:3] if str(q).strip()],
                "url": u_o if qr_f else "",
                "qr_file": qr_f,
            })

        bio_json = [
            {
                "nombre": str(r[1]),
                "rol": str(r[2]),
                "anios": str(r[3]),
                "hechos": _pulir_es(str(r[4])),
                "sigs": str(r[5]),
                "estado": str(r[6]),
            }
            for r in (biografias_rows or [])
            if len(r) >= 7 and str(r[1]).strip()
        ]

        payload: dict[str, Any] = {
            "titulo": titulo_obra,
            "titulo_corto": "Francisco Salzillo · Biografía y Catálogo Documental",
            "subtitulo": subtitulo,
            "anio_ed": datetime.now(TZ_ES).year,
            "creditos": {
                "autor": LIBRO_AUTOR,
                "isbn": LIBRO_ISBN,
                "dl": LIBRO_DEPOSITO_LEGAL or "En trámite (Región de Murcia)",
                "imprenta": LIBRO_IMPRENTA,
                "fecha": datetime.now(TZ_ES).strftime("%d/%m/%Y"),
            },
            "medidas": [{"t": t, "d": d} for t, d in sla.EQUIVALENCIAS_MEDIDAS_XVIII],
            "seda": dossier_seda,
            "parte1": p1_json,
            "parte2": p2_json,
            "biografias": bio_json,
            "leyenda_centro": leyenda_centro,
            "leyenda_huerta": leyenda_huerta,
            "obras_ext": obras_exteriores,
            "fuentes_maestras": fuentes_maestras[:350],
            "qr_mapa": qr_mapa,
            "url_mapa_web": url_mapa_web if qr_mapa else "",
        }

        bloque_p1 = "\n".join(
            f"#metadata(0) <{c['lbl']}>\n#render_capitulo_p1(DATA.parte1.at({i}))"
            for i, c in enumerate(p1_json)
        )
        bloque_p2 = "\n".join(
            f"#metadata(0) <{o['lbl']}>\n#render_obra_p2(DATA.parte2.at({i}))"
            for i, o in enumerate(p2_json)
        )
        bloque_plano_centro = '#image("plano_centro.svg", width: 100%, alt: "Plano del centro histórico de Murcia s. XVIII")' if has_c else '#text(style: "italic")[Plano no generado.]'
        bloque_plano_huerta = '#image("plano_huerta.svg", width: 100%, alt: "Plano de la huerta y acequias de Murcia s. XVIII")' if has_h else '#text(style: "italic")[Plano no generado.]'

        typ_code = _preambulo_typst(titulo_obra, solo_bn=solo_bn, perfil=perfil) + f"""
#portada(
  "Las Correlativas Murcianas · Monografía Documental",
  DATA.titulo,
  DATA.subtitulo,
  (
    "Parte I: Biografía narrativa documentada (" + str(DATA.parte1.len()) + " capítulos)",
    "Parte II: Vida posterior de cada escultura (" + str(DATA.parte2.len()) + " obras)",
    "Apéndice cartográfico vectorial (Murcia s. XVIII y Huerta)",
    "Edición {ANCHO_MM} × {ALTO_MM} mm · " + DATA.creditos.fecha,
  ),
)

// Créditos y Nota Metodológica
#ST_HF.update(false)
#v(1fr)
#block(width: 100%, inset: (top: 6mm), stroke: (top: 0.5pt + C_RULE))[
  #set text(size: 7.7pt, fill: C_MUTED)
  #set par(justify: false, leading: 0.56em)
  #text(size: 8.6pt, weight: "bold", fill: C_ACCENT)[#DATA.titulo] \\
  © #DATA.anio_ed, #DATA.creditos.autor. Todos los derechos reservados sobre textos originales, curaduría documental, planos vectoriales y maquetación. \\
  *Formato:* {ANCHO_MM} × {ALTO_MM} mm · *Edición:* #DATA.creditos.fecha \\
  #if DATA.creditos.isbn != "" [*ISBN:* #DATA.creditos.isbn · ] *Depósito Legal:* #DATA.creditos.dl \\
  #if DATA.creditos.imprenta != "" [*Impresión:* #DATA.creditos.imprenta \\ ]
  #v(3pt)
  *Nota de rigor y derechos (art. 32 TRLPI):* Obra redactada en régimen de fuente cerrada a partir de protocolos notariales del Archivo General de la Región de Murcia (AGRM), Digitum UM y fondos hemerográficos verificados. Las reproducciones y citas gráficas corresponden a documentación histórica de dominio público o con autorización de uso (Procedimiento 371 CARM cuando proceda). Ninguna laguna documental ha sido rellenada con suposiciones.
]
#pagebreak()

// Sumario General de Capítulos
#ST_HF.update(true)
#ST_SEC.update("Sumario General")
#text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[SUMARIO GENERAL]
#v(2pt)
#par(justify: false)[#text(size: 15pt, weight: "bold", fill: C_ACCENT)[Estructura de la Obra]]
#v(3pt)
#line(length: 22mm, stroke: 1.2pt + C_ACCENT)
#v(6pt)
#text(size: 8.5pt, weight: "bold", fill: C_ORO)[PARTE I — BIOGRAFÍA NARRATIVA DOCUMENTADA]
#v(3pt)
#for c in DATA.parte1 [
  #grid(columns: (1fr, auto), gutter: 4mm, text(size: 8.9pt, fill: C_INK)[#c.titulo], text(size: 8.5pt, weight: "bold", fill: C_ACCENT)[#context {{
    let ls = query(label(c.lbl))
    if ls.len() > 0 {{ str(counter(page).at(ls.first().location()).first()) }} else {{ "–" }}
  }}])
  #v(2pt)
]
#v(8pt)
#text(size: 8.5pt, weight: "bold", fill: C_ORO)[PARTE II — CATÁLOGO RAZONADO Y VIDA POSTERIOR DE CADA ESCULTURA]
#v(2pt)
#text(size: 8.0pt, fill: C_MUTED)[Catálogo completo de #str(DATA.parte2.len()) obras documentadas (véase índice detallado en la página siguiente).]
#v(8pt)
#text(size: 8.5pt, weight: "bold", fill: C_ORO)[APÉNDICES Y CARTOGRAFÍA]
#v(2pt)
#text(size: 8.0pt, fill: C_MUTED)[• Nota preliminar de monedas y medidas del s. XVIII \\ • Apéndice I: Índice onomástico y prosopográfico \\ • Apéndice II: Cartografía histórica vectorial de Murcia y su Huerta \\ • Apéndice III: Registro maestro de fuentes y signaturas]
#pagebreak()

// Índice Completo del Catálogo de Obras
#ST_SEC.update("Índice de Obras")
#text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[CATÁLOGO RAZONADO]
#v(2pt)
#par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[Índice Cronológico de Obras y Contratos]]
#v(3pt)
#line(length: 22mm, stroke: 1.2pt + C_ACCENT)
#v(6pt)
#table(
  columns: (13mm, 1fr, 11mm),
  stroke: (x, y) => (bottom: 0.3pt + C_RULE),
  inset: (x: 3pt, y: 3.8pt),
  align: (left + top, left + top, right + top),
  ..DATA.parte2.map(o => (
    text(size: 7.6pt, weight: "bold", fill: C_ACCENT)[#o.anio],
    [#text(size: 7.7pt, fill: C_INK)[#o.obra] #h(3pt) #text(size: 6.9pt, style: "italic", fill: C_MUTED)[(#o.lugar)]],
    text(size: 7.6pt, weight: "bold", fill: C_ACCENT)[#context {{
      let ls = query(label(o.lbl))
      if ls.len() > 0 {{ str(counter(page).at(ls.first().location()).first()) }} else {{ "–" }}
    }}],
  )).flatten()
)
#pagebreak()

// Tabla de medidas y moneda s. XVIII
#ST_SEC.update("Moneda y medidas s. XVIII")
#text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[NOTA PRELIMINAR]
#v(2pt)
#par(justify: false)[#text(size: 13.8pt, weight: "bold", fill: C_ACCENT)[Moneda, Agrimensura y Léxico Notarial (Murcia, s. XVIII)]]
#v(3pt)
#line(length: 22mm, stroke: 1.2pt + C_ACCENT)
#v(6pt)
#table(
  columns: (42mm, 1fr),
  stroke: (x, y) => (bottom: 0.35pt + C_RULE),
  inset: (x: 4pt, y: 4.5pt),
  ..DATA.medidas.map(m => (
    text(size: 8.2pt, weight: "bold", fill: C_ACCENT)[#m.t],
    text(size: 8.1pt, fill: C_INK)[#m.d],
  )).flatten()
)
#pagebreak()

// PARTE I
#portada_parte("Parte I", "Biografía Narrativa Documentada", "De los orígenes familiares previos a 1707 hasta el legado de sus herederos (1698–1835), construida en prosa continua estrictamente sobre protocolos y fuentes verificadas.")

{bloque_p1}

// Balance documental: Patrimonio y seda
#ST_HF.update(true)
#ST_SEC.update("Patrimonio y seda")
#text(size: 7.2pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[BALANCE DOCUMENTAL]
#v(2pt)
#par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[Casas, Morerales y el Misterio de la Seda]]
#v(3pt)
#line(length: 20mm, stroke: 1.2pt + C_ACCENT)
#v(6pt)
#grid(columns: (1fr, 1fr, 1fr, 1fr), column-gutter: 4mm,
  block(fill: C_BOX, inset: 7pt, stroke: 0.4pt + C_RULE)[#align(center)[#text(size: 12pt, weight: "bold", fill: C_ACCENT)[#DATA.seda.casas] #linebreak() #text(size: 6.8pt)[Casas/Solares]]],
  block(fill: C_BOX, inset: 7pt, stroke: 0.4pt + C_RULE)[#align(center)[#text(size: 12pt, weight: "bold", fill: C_ACCENT)[#DATA.seda.huertos_morerales] #linebreak() #text(size: 6.8pt)[Huertos/Morerales]]],
  block(fill: C_BOX, inset: 7pt, stroke: 0.4pt + C_RULE)[#align(center)[#text(size: 12pt, weight: "bold", fill: C_ACCENT)[#DATA.seda.registros_seda] #linebreak() #text(size: 6.8pt)[Reg. seda/hoja]]],
  block(fill: C_BOX, inset: 7pt, stroke: 0.4pt + C_RULE)[#align(center)[#text(size: 12pt, weight: "bold", fill: C_ACCENT)[#DATA.seda.censos] #linebreak() #text(size: 6.8pt)[Censos]]],
)
#v(6pt)
#block(fill: C_BOX, inset: 9pt, stroke: (left: 2.4pt + C_ACCENT))[
  #set text(size: 8.8pt)
  *Dictamen de rigor sobre la seda:* #DATA.seda.nota_rigor_seda
]
#v(6pt)
#if DATA.seda.evidencias_seda.len() > 0 [
  #text(size: 8.2pt, weight: "bold", fill: C_ORO)[REGISTROS DE SEDA, HOJA DE MORERA Y ANDANAS]
  #v(3pt)
  #table(
    columns: (12mm, 34mm, 1fr),
    stroke: (x, y) => (bottom: 0.3pt + C_RULE),
    inset: (x: 3pt, y: 3.5pt),
    ..DATA.seda.evidencias_seda.map(ev => (
      text(size: 7.4pt, weight: "bold", fill: C_ACCENT)[#ev.anio],
      text(size: 7.1pt, fill: C_MUTED)[#ev.sig],
      text(size: 7.2pt, fill: C_INK)[#ev.ubicacion — #ev.detalle],
    )).flatten()
  )
]
#pagebreak()

// PARTE II
#portada_parte("Parte II", "Vida Posterior de Cada Escultura", "Trazabilidad material desde el contrato original en el siglo XVIII hasta la prensa y documentación de los siglos XIX–XXI (enlienzados, accidentes, 1936–1940, restauraciones y paradero actual).")

#ST_HF.update(true)
{bloque_p2}

// APÉNDICE I: ÍNDICE ONOMÁSTICO
#if DATA.biografias.len() > 0 [
  #pagebreak()
  #ST_SEC.update("Apéndice I · Onomástico")
  #text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[APÉNDICE I]
  #v(2pt)
  #par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[Índice Onomástico y Prosopográfico]]
  #v(3pt)
  #line(length: 22mm, stroke: 1.2pt + C_ACCENT)
  #v(6pt)
  #for b in DATA.biografias [
    #block(breakable: false, below: 5pt)[
      #text(size: 8.6pt, weight: "bold", fill: C_ACCENT)[#b.nombre] #h(3pt)
      #text(size: 7.1pt, weight: "bold", fill: C_ORO)[(#b.rol · #b.anios)]
      #if b.estado != "CONFIRMADO" [ #text(size: 6.6pt, fill: C_MUTED)[#b.estado] ]
      #linebreak()
      #text(size: 7.8pt, fill: C_INK)[#b.hechos] #h(2pt)
      #text(size: 6.8pt, style: "italic", fill: C_MUTED)[#b.sigs]
    ]
  ]
]

// APÉNDICE II: CARTOGRAFÍA HISTÓRICA VECTORIAL
#pagebreak()
#ST_SEC.update("Apéndice II · Cartografía s. XVIII")
#text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[APÉNDICE II · CARTOGRAFÍA VECTORIAL]
#v(2pt)
#par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[Plano 1 — Centro Histórico de Murcia (s. XVIII)]]
#v(3pt)
#line(length: 22mm, stroke: 1.2pt + C_ACCENT)
#v(5pt)
{bloque_plano_centro}
#v(5pt)
#columns(2, gutter: 5mm)[
  #set text(size: 6.7pt, fill: C_INK)
  #set par(justify: false, leading: 0.43em, spacing: 0.25em)
  #for l in DATA.leyenda_centro [
    *#l.num.* [#l.anio] #l.titulo — #text(fill: C_MUTED)[#l.sig] \\
  ]
]
#if DATA.obras_ext.len() > 0 [
  #v(5pt)
  #text(size: 7.4pt, weight: "bold", fill: C_ORO)[OBRAS DOCUMENTADAS FUERA DE MURCIA CAPITAL]
  #v(2pt)
  #set text(size: 6.9pt, fill: C_INK)
  #for oe in DATA.obras_ext [
    • *#oe.ciudad_ext* ([#oe.anio]): #oe.obra — #text(fill: C_MUTED)[#oe.sig] \\
  ]
]

#pagebreak()
#par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[Plano 2 — La Huerta de Murcia, Acequias y Pagos (s. XVIII)]]
#v(3pt)
#line(length: 22mm, stroke: 1.2pt + C_ACCENT)
#v(5pt)
{bloque_plano_huerta}
#v(5pt)
#columns(2, gutter: 5mm)[
  #set text(size: 6.7pt, fill: C_INK)
  #set par(justify: false, leading: 0.43em, spacing: 0.25em)
  #for l in DATA.leyenda_huerta [
    *#l.num.* [#l.anio] #l.titulo — #text(fill: C_MUTED)[#l.sig] \\
  ]
]
#if DATA.qr_mapa != "" [
  #v(6pt)
  #grid(columns: (1fr, 16mm), column-gutter: 4mm, align: (left + horizon, right + horizon),
    text(size: 7.4pt, fill: C_MUTED)[*Mapa interactivo digital:* escanea el código QR para explorar el callejero s. XVIII, ortofotos históricas y protocolos completos.],
    link(DATA.url_mapa_web, image(DATA.qr_mapa, width: 15mm, alt: "Código QR al mapa interactivo de Salzillo")),
  )
]

// APÉNDICE III: FUENTES Y SIGNATURAS
#pagebreak()
#ST_SEC.update("Apéndice III · Fuentes")
#text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[APÉNDICE III]
#v(2pt)
#par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[Registro Maestro de Fuentes y Signaturas]]
#v(3pt)
#line(length: 22mm, stroke: 1.2pt + C_ACCENT)
#v(5pt)
#set text(size: 6.8pt, fill: C_MUTED)
#set par(justify: false, leading: 0.42em, spacing: 0.24em)
#for f in DATA.fuentes_maestras [
  • [#f.anio] *#f.sig* — #f.desc \\
]
"""

        ok, estandar = _compilar_typst_escalonado(
            td, typ_code, payload, out_pdf_path, usar_pdfa=(perfil == "final")
        )
        if not ok:
            raise RuntimeError(f"Error compilando libro Salzillo en Typst ({estandar}).")

    doc = pymupdf.open(out_pdf_path)
    n_pags = int(doc.page_count)
    doc.close()
    sha_pdf = _sha256_archivo(Path(out_pdf_path))
    return {
        "paginas": n_pags,
        "capitulos_p1": len(p1_json),
        "obras_p2": len(p2_json),
        "pdf_standard_usado": estandar,
        "sha256_pdf": sha_pdf,
    }


def compilar_cubierta_salzillo(
    titulo: str,
    subtitulo: str,
    num_paginas: int,
    out_pdf_path: str,
    sinopsis: str = "",
    bullets: list[str] | None = None,
    papel: str = "ahuesado_90g",
    solo_bn: bool = False,
) -> dict[str, Any]:
    if typst is None:
        raise RuntimeError("typst no está instalado.")

    bleed = 3.0
    grosor = GROSOR_HOJA_MM.get(papel, 0.115)
    lomo = max(4.5, round((max(20, num_paginas) / 2.0) * grosor + 0.6, 2))
    ancho_tot = round(bleed + ANCHO_MM + lomo + ANCHO_MM + bleed, 2)
    alto_tot = round(bleed + ALTO_MM + bleed, 2)
    tam_lomo = round(min(8.5, max(5.8, lomo * 0.55)), 1)

    bg = "#201e1c" if solo_bn else "#2b1915"
    oro = "#d2d2d2" if solo_bn else "#c8a35a"
    crema = "#f6f6f6" if solo_bn else "#f6efe2"

    payload = {
        "titulo": titulo,
        "subtitulo": subtitulo,
        "sinopsis": sinopsis or (
            "Edición documental de fuente cerrada basada en protocolos notariales del s. XVIII, "
            "hemeroteca histórica y cartografía vectorial de Murcia."
        ),
        "bullets": bullets or [
            "Biografía narrativa acreditada",
            "Vida posterior de cada escultura",
            "Planos vectoriales de Murcia y su Huerta (s. XVIII)",
        ],
        "autor": LIBRO_AUTOR,
        "isbn": LIBRO_ISBN,
    }
    typ_cov = f"""
#let DATA = json("cov.json")
#set page(width: {ancho_tot}mm, height: {alto_tot}mm, margin: 0mm, fill: rgb("{bg}"))
#set text(font: ("Liberation Serif", "Libertinus Serif", "DejaVu Serif"), fill: rgb("{crema}"), lang: "es", region: "ES")

#place(top + left, dx: {bleed}mm, dy: {bleed}mm)[
  #block(width: {ANCHO_MM}mm, height: {ALTO_MM}mm, inset: 16mm)[
    #v(22mm)
    #text(size: 8pt, weight: "bold", fill: rgb("{oro}"), tracking: 1.6pt)[SINOPSIS]
    #v(4mm)
    #line(length: 22mm, stroke: 0.9pt + rgb("{oro}"))
    #v(6mm)
    #par(justify: true, leading: 0.65em)[#text(size: 9.4pt)[#DATA.sinopsis]]
    #v(8mm)
    #for b in DATA.bullets [
      #text(size: 8.6pt, fill: rgb("{oro}"))[•] #h(2pt) #text(size: 8.6pt)[#b] \\ #v(2pt)
    ]
    #v(1fr)
    #line(length: 100%, stroke: 0.4pt + rgb("{oro}"))
    #v(3mm)
    #grid(columns: (1fr, auto),
      text(size: 7.6pt, fill: rgb("{oro}"))[#DATA.autor],
      if DATA.isbn != "" {{ text(size: 7.6pt)[ISBN #DATA.isbn] }} else {{ text(size: 7.4pt)[Edición documental] }},
    )
  ]
]

#place(top + left, dx: {bleed + ANCHO_MM}mm, dy: {bleed}mm)[
  #block(width: {lomo}mm, height: {ALTO_MM}mm)[
    #align(center + horizon)[
      #rotate(-90deg, reflow: true)[
        #text(size: {tam_lomo}pt, weight: "bold", fill: rgb("{oro}"), tracking: 0.8pt)[FRANCISCO SALZILLO · BIOGRAFÍA Y CATÁLOGO DOCUMENTAL]
      ]
    ]
  ]
]

#place(top + left, dx: {bleed + ANCHO_MM + lomo}mm, dy: {bleed}mm)[
  #block(width: {ANCHO_MM}mm, height: {ALTO_MM}mm, inset: 14mm)[
    #rect(width: 100%, height: 100%, stroke: 1.1pt + rgb("{oro}"), inset: 10mm)[
      #align(center + horizon)[
        #text(size: 8.2pt, weight: "bold", fill: rgb("{oro}"), tracking: 2pt)[LAS CORRELATIVAS MURCIANAS]
        #v(10mm)
        #line(length: 30mm, stroke: 0.9pt + rgb("{oro}"))
        #v(10mm)
        #par(justify: false, leading: 0.35em)[#text(size: 21pt, weight: "bold", fill: rgb("{crema}"))[#upper(DATA.titulo)]]
        #v(7mm)
        #par(justify: false)[#text(size: 10.2pt, style: "italic", fill: rgb("{oro}"))[#DATA.subtitulo]]
        #v(12mm)
        #line(length: 30mm, stroke: 0.9pt + rgb("{oro}"))
        #v(1fr)
        #text(size: 7.8pt, tracking: 1.2pt)[MURCIA · 1698–1835]
      ]
    ]
  ]
]
"""
    with tempfile.TemporaryDirectory() as td:
        json_cov = os.path.join(td, "cov.json")
        typ_cov_p = os.path.join(td, "cov.typ")
        tmp_pdf = os.path.join(td, "cov_tmp.pdf")
        Path(json_cov).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        Path(typ_cov_p).write_text(typ_cov, encoding="utf-8")
        _invocar_typst_compile_seguro(typ_cov_p, tmp_pdf, td, None)
        destino = Path(out_pdf_path)
        destino.parent.mkdir(parents=True, exist_ok=True)
        tmp_final = destino.with_suffix(destino.suffix + ".tmp")
        tmp_final.write_bytes(Path(tmp_pdf).read_bytes())
        tmp_final.replace(destino)

    return {
        "ancho_total_mm": ancho_tot,
        "alto_total_mm": alto_tot,
        "lomo_mm": lomo,
        "papel": papel,
        "sha256_cubierta": _sha256_archivo(Path(out_pdf_path)),
    }