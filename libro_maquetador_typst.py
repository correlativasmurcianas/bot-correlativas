import io
import json
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pymupdf
from PIL import Image

import libro_agentes as la
import libro_maquetador_pdf as lmp_fb

try:
    import typst
except Exception:
    typst = None

try:
    import segno
except Exception:
    segno = None

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

# Tamaño clásico de libro histórico ilustrado español (17 x 24 cm)
ANCHO_MM = 170
ALTO_MM = 240


def _canonizar_url_drive(url: str) -> str:
    u = str(url or "").strip()
    fid = la.extraer_drive_id(u)
    if fid and "drive.google.com" in u:
        return f"https://drive.google.com/file/d/{fid}/view"
    return u


def _guardar_qr_svg(url: str, path_svg: str, solo_bn: bool = True, bg_hex: str = "#ffffff") -> bool:
    u = _canonizar_url_drive(url)
    if not u.startswith("http"):
        return False
    dark = "#111111" if solo_bn else "#1a1817"
    if segno is not None:
        try:
            qr = segno.make_qr(u, error="m")
            qr.save(path_svg, kind="svg", scale=4, border=1, dark=dark, light=bg_hex)
            return True
        except Exception:
            pass
    # Fallback con nuestro generador vectorial puro si segno aún no está instalado
    mat = lmp_fb._generar_qr_matriz(u)
    if not mat:
        return False
    n = len(mat)
    vb = n + 2
    rects = [f'<rect width="{vb}" height="{vb}" fill="{bg_hex}"/>']
    for r in range(n):
        for c in range(n):
            if mat[r][c]:
                rects.append(f'<rect x="{c + 1}" y="{r + 1}" width="1" height="1" fill="{dark}"/>')
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb} {vb}" shape-rendering="crispEdges">{"".join(rects)}</svg>'
    with open(path_svg, "w", encoding="utf-8") as f:
        f.write(svg)
    return True


def _guardar_imagen_normalizada(img_bytes: bytes, out_path: str, solo_bn: bool = True) -> tuple[bool, float]:
    """Guarda imagen optimizada (escala de grises real en B&N de imprenta) y devuelve (ok, aspect_w_div_h)."""
    if not img_bytes:
        return False, 1.0
    try:
        with Image.open(io.BytesIO(img_bytes)) as im:
            w, h = im.size
            if w < 30 or h < 30:
                return False, 1.0
            ratio = w / max(1.0, float(h))
            if solo_bn:
                out_im = im.convert("L")
            else:
                out_im = im.convert("RGB")
            out_im.thumbnail((1700, 1700), Image.Resampling.LANCZOS)
            out_im.save(out_path, format="JPEG", quality=91, optimize=True)
            out_im.close()
            return True, ratio
    except Exception:
        return False, 1.0


def _normalizar_foto_item(item) -> tuple[bytes, str]:
    if isinstance(item, dict):
        return item.get("bytes") or b"", str(item.get("pie") or "").strip()
    return (item if isinstance(item, (bytes, bytearray)) else b""), ""


def _limpiar_cita_display(c: str) -> str:
    s = re.sub(r"\s+", " ", str(c or "")).strip()
    s = re.sub(r"^[«»\"'\s]+|[«»\"'\s]+$", "", s).strip()
    return s


def _preambulo_typst(tema_bn: bool, perfil: str, titulo_obra: str, es_tomo: bool) -> str:
    # En imprenta física ('final' o 'bn'), papel ahuesado aporta calidez -> fondo blanco puro (#ffffff)
    bg_hex = "#ffffff" if (tema_bn or perfil == "final") else "#faf7f2"
    accent_hex = "#1a1a1a" if tema_bn else "#6a1b1a"
    oro_hex = "#5a5a5a" if tema_bn else "#9a7b3e"
    box_hex = "#f4f4f4" if tema_bn else "#f1ebe0"
    muted_hex = "#4f4f4f" if tema_bn else "#5c4f47"
    rule_hex = "#b8b8b8" if tema_bn else "#c8bca8"
    ink_hex = "#141414"
    tit_esc = json.dumps(titulo_obra, ensure_ascii=False)
    pie_obra = json.dumps("Historia de la Semana Santa de Murcia" if es_tomo else titulo_obra, ensure_ascii=False)

    return f"""
#let C_BG = rgb("{bg_hex}")
#let C_ACCENT = rgb("{accent_hex}")
#let C_ORO = rgb("{oro_hex}")
#let C_BOX = rgb("{box_hex}")
#let C_MUTED = rgb("{muted_hex}")
#let C_RULE = rgb("{rule_hex}")
#let C_INK = rgb("{ink_hex}")
#let TIT_OBRA = {pie_obra}
#let DATA = json("datos.json")
#let ST_HF = state("mostrar_hf", false)
#let ST_CAP = state("cap_actual", "")

#set document(title: {tit_esc}, author: "Las Correlativas Murcianas")
#set text(font: ("Liberation Serif", "DejaVu Serif"), size: 9.3pt, lang: "es", hyphenate: true, fill: C_INK)
#set par(justify: true, leading: 0.62em, spacing: 0.72em)

#set page(
  width: {ANCHO_MM}mm,
  height: {ALTO_MM}mm,
  binding: left,
  fill: C_BG,
  margin: (inside: 20mm, outside: 14mm, top: 19mm, bottom: 18mm),
  header: context {{
    if ST_HF.get() {{
      let pn = counter(page).get().first()
      let cap = ST_CAP.get()
      set text(size: 7.1pt, fill: C_MUTED, tracking: 0.4pt)
      if calc.odd(pn) {{
        grid(columns: (1fr, auto), align(left, upper(cap)), align(right, str(pn)))
      }} else {{
        grid(columns: (auto, 1fr), align(left, str(pn)), align(right, upper(TIT_OBRA)))
      }}
      v(-4pt)
      line(length: 100%, stroke: 0.4pt + C_RULE)
    }}
  }},
  footer: context {{
    if ST_HF.get() {{
      set text(size: 7pt, fill: C_MUTED)
      align(center, [Las Correlativas Murcianas])
    }}
  }},
)

#let separador_editorial() = {{
  v(7pt)
  align(center, text(size: 8.5pt, fill: C_ORO)[— #sym.lozenge —])
  v(7pt)
}}

#let render_fuente_qr(e) = {{
  v(4pt)
  line(length: 100%, stroke: 0.45pt + C_RULE)
  v(3pt)
  let tiene_qr = e.qr_file != ""
  let txt_par = if e.paralelas != "" {{ " · Paralela: " + e.paralelas }} else {{ "" }}
  let info = [
    #set text(size: 7.2pt, fill: C_MUTED)
    #set par(justify: false, leading: 0.45em)
    *Fuente:* #e.periodico · *Fecha:* #e.fecha_doc #txt_par \\
    *Signatura:* #e.archivo #if e.ubicacion != "" [ · #e.ubicacion]
    #if e.url != "" [ \\ #link(e.url)[#text(fill: C_ACCENT, weight: "bold")[Consultar original en el Archivo Digital ↗]] #if tiene_qr [ (o escanear QR)] ]
  ]
  if tiene_qr {{
    grid(
      columns: (1fr, 16mm),
      column-gutter: 4mm,
      align: (left + horizon, right + horizon),
      info,
      if e.url != "" {{ link(e.url, image(e.qr_file, width: 15.5mm)) }} else {{ image(e.qr_file, width: 15.5mm) }},
    )
  }} else {{
    info
  }}
}}

#let render_hito(e) = {{
  block(breakable: false, below: 5pt)[
    #text(size: 6.9pt, weight: "bold", fill: C_ORO, tracking: 0.7pt)[HITO #e.num_cap · #upper(e.fecha_kicker)]
    #v(2pt)
    #par(justify: false, leading: 0.42em)[
      #text(size: 13.0pt, weight: "bold", fill: C_ACCENT)[#e.titulo]
    ]
    #v(3pt)
    #line(length: 18mm, stroke: 1.3pt + C_ACCENT)
  ]

  if e.recorte_file != "" and e.es_apaisado {{
    block(breakable: false, width: 100%, above: 3pt, below: 7pt)[
      #rect(width: 100%, inset: 1.5pt, stroke: 0.45pt + C_RULE, fill: C_BG)[
        #align(center, image(e.recorte_file, width: 100%, height: 64mm, fit: "contain"))
      ]
      #v(2pt)
      #align(center, text(size: 6.9pt, style: "italic", fill: C_MUTED)[Facsímil de #e.periodico (#e.fecha_doc)])
    ]
    for p_txt in e.parrafos {{
      p_txt
    }}
  }} else if e.recorte_file != "" {{
    let p_ini = if e.parrafos.len() > 0 {{ e.parrafos.slice(0, 1) }} else {{ () }}
    let p_rest = if e.parrafos.len() > 1 {{ e.parrafos.slice(1) }} else {{ () }}
    grid(
      columns: (1fr, 58mm),
      column-gutter: 5mm,
      align: (left + top, right + top),
      [
        #for p_txt in p_ini {{ p_txt }}
      ],
      block(breakable: false)[
        #rect(width: 100%, inset: 1.5pt, stroke: 0.45pt + C_RULE, fill: C_BG)[
          #align(center, image(e.recorte_file, width: 100%, height: 74mm, fit: "contain"))
        ]
        #v(2pt)
        #align(center, text(size: 6.7pt, style: "italic", fill: C_MUTED)[Facsímil original])
      ],
    )
    for p_txt in p_rest {{
      p_txt
    }}
  }} else {{
    for p_txt in e.parrafos {{
      p_txt
    }}
  }}

  if e.citas.len() > 0 {{
    v(4pt)
    block(
      breakable: false,
      width: 100%,
      inset: (left: 8pt, right: 8pt, y: 6pt),
      fill: C_BOX,
      stroke: (left: 2.2pt + C_ACCENT),
    )[
      #set text(size: 8.6pt, style: "italic", fill: C_INK)
      #set par(justify: true, leading: 0.55em, spacing: 0.55em)
      #for q in e.citas [«#q» #linebreak()]
    ]
  }}

  if e.fotos.len() > 0 {{
    v(5pt)
    let n_col = if e.fotos.len() == 1 {{ 1 }} else if e.fotos.len() == 2 {{ 2 }} else {{ 3 }}
    grid(
      columns: (1fr,) * n_col,
      column-gutter: 4mm,
      row-gutter: 4mm,
      ..e.fotos.map(f => block(breakable: false)[
        #rect(width: 100%, inset: 1.5pt, stroke: 0.4pt + C_RULE, fill: C_BG)[
          #align(center, image(f.file, width: 100%, height: if n_col == 1 {{ 56mm }} else {{ 38mm }}, fit: "contain"))
        ]
        #if f.pie != "" [
          #v(1.5pt)
          #align(center, text(size: 6.7pt, style: "italic", fill: C_MUTED)[#f.pie])
        ]
      ]),
    )
  }}

  block(breakable: false, above: 3pt, below: 8pt)[#render_fuente_qr(e)]
}}

#let render_portada(kicker, titulo, subtitulo, lineas_meta) = {{
  ST_HF.update(false)
  align(center + horizon)[
    #rect(width: 100%, height: 100%, stroke: 1.2pt + C_ACCENT, inset: 6mm)[
      #rect(width: 100%, height: 100%, stroke: 0.4pt + C_ORO, inset: 8mm)[
        #v(1fr)
        #text(size: 8.5pt, weight: "bold", fill: C_ORO, tracking: 1.8pt)[#upper(kicker)]
        #v(6mm)
        #line(length: 36mm, stroke: 1.1pt + C_ORO)
        #v(10mm)
        #par(justify: false, leading: 0.35em)[
          #text(size: 20pt, weight: "bold", fill: C_ACCENT)[#upper(titulo)]
        ]
        #v(6mm)
        #text(size: 10.5pt, style: "italic", fill: C_MUTED)[#subtitulo]
        #v(10mm)
        #line(length: 36mm, stroke: 1.1pt + C_ORO)
        #v(14mm)
        #block(width: 88%, fill: C_BOX, inset: 10pt, stroke: 0.4pt + C_RULE)[
          #set text(size: 8.4pt, fill: C_INK)
          #set par(justify: false, leading: 0.65em)
          #align(left)[
            #for lm in lineas_meta [• #lm \\ ]
          ]
        ]
        #v(1fr)
      ]
    ]
  ]
  pagebreak()
}}

#let render_linea_tiempo(cap_nombre, items) = {{
  ST_HF.update(true)
  ST_CAP.update(cap_nombre)
  text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[LÍNEA DE TIEMPO CRONOLÓGICA]
  v(2pt)
  par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[#cap_nombre]]
  v(3pt)
  line(length: 22mm, stroke: 1.3pt + C_ACCENT)
  v(6pt)
  table(
    columns: (13mm, 1fr),
    stroke: (x, y) => if x == 1 {{ (left: 1.2pt + C_ORO) }} else {{ none }},
    inset: (x: 5pt, y: 4pt),
    align: (right + top, left + top),
    ..items.map(e => (
      text(size: 8.2pt, weight: "bold", fill: C_ACCENT)[#e.anio_txt],
      [
        #text(size: 8.2pt, weight: "bold", fill: C_INK)[#e.titulo]
        #linebreak()
        #text(size: 7.0pt, style: "italic", fill: C_MUTED)[#e.fecha_doc · #e.periodico]
      ],
    )).flatten()
  )
  pagebreak()
}}
"""


def _preparar_payload_capitulo(
    ck: str,
    cnom: str,
    activas: list[dict],
    recorte_bytes_map: dict | None,
    fotos_por_entrada: dict | None,
    work_dir: str,
    solo_bn: bool,
    bg_hex: str,
    prefijo_archivo: str,
) -> dict:
    entradas_json = []
    for idx, ent in enumerate(activas, start=1):
        eid = ent["id_entrada"]
        lbl = f"h-{prefijo_archivo}-{idx}"
        rec_file = ""
        es_apaisado = False
        rec_b = (recorte_bytes_map or {}).get(eid, b"")
        if rec_b:
            fn = f"rec_{prefijo_archivo}_{idx}.jpg"
            ok_img, ratio = _guardar_imagen_normalizada(rec_b, os.path.join(work_dir, fn), solo_bn=solo_bn)
            if ok_img:
                rec_file = fn
                es_apaisado = ratio >= 1.12

        url_canon = _canonizar_url_drive(str(ent.get("original_drive_url") or ""))
        qr_file = ""
        if url_canon.startswith("http"):
            qfn = f"qr_{prefijo_archivo}_{idx}.svg"
            if _guardar_qr_svg(url_canon, os.path.join(work_dir, qfn), solo_bn=solo_bn, bg_hex=bg_hex):
                qr_file = qfn

        fotos_json = []
        for fi, f_item in enumerate(((fotos_por_entrada or {}).get(eid, []) or [])[:6]):
            fb, pie_f = _normalizar_foto_item(f_item)
            if not fb:
                continue
            ffn = f"fot_{prefijo_archivo}_{idx}_{fi}.jpg"
            ok_f, _ = _guardar_imagen_normalizada(fb, os.path.join(work_dir, ffn), solo_bn=solo_bn)
            if ok_f:
                fotos_json.append({"file": ffn, "pie": pie_f})

        parrafos = [p.strip() for p in str(ent.get("texto_libro") or "").split("\n") if p.strip()]
        citas_clean = []
        for c in (ent.get("citas_literales") or [])[:3]:
            cs = _limpiar_cita_display(c)
            if cs and la._es_cita_completa(cs):
                citas_clean.append(cs)

        paralelas = ent.get("fuentes_paralelas") or []
        par_txt = ", ".join(f"{fp.get('periodico', '-')} ({fp.get('fecha_doc', '-')})" for fp in paralelas[:2])

        entradas_json.append({
            "id": eid,
            "lbl": lbl,
            "num_cap": idx,
            "anio_txt": str(ent.get("anio") or "s/f"),
            "fecha_doc": str(ent.get("fecha_doc") or "-"),
            "fecha_kicker": str(ent.get("fecha_doc") or ent.get("anio") or "Archivo"),
            "titulo": str(ent.get("titulo_pagina") or cnom).strip(),
            "parrafos": parrafos,
            "citas": citas_clean,
            "recorte_file": rec_file,
            "es_apaisado": es_apaisado,
            "qr_file": qr_file,
            "fotos": fotos_json,
            "periodico": str(ent.get("periodico") or "-"),
            "archivo": str(ent.get("archivo") or "-"),
            "ubicacion": str(ent.get("ubicacion_plana") or "").strip(),
            "paralelas": par_txt,
            "url": url_canon,
            "datos_clave": ent.get("datos_clave") or {},
        })

    anios = [int(e["anio"]) for e in activas if str(e.get("anio") or "").isdigit() and int(e["anio"]) > 0]
    return {
        "key": ck,
        "nombre": cnom,
        "lbl_cap": f"cap-{prefijo_archivo}",
        "rango": f"{min(anios)} – {max(anios)}" if anios else "Archivo Histórico",
        "entradas": entradas_json,
    }


def _construir_indice_y_glosario_data(capitulos_json: list[dict], entradas_raw: list[dict]) -> tuple[list[dict], list[dict]]:
    def add_ref(m: dict, k: str, lbl: str):
        ks = str(k or "").strip()
        if len(ks) >= 2:
            m.setdefault(ks, [])
            if lbl not in m[ks]:
                m[ks].append(lbl)

    esc, tem, per = {}, {}, {}
    fuentes = []
    for cap in capitulos_json:
        for e in cap["entradas"]:
            dk = e.get("datos_clave") or {}
            if isinstance(dk, dict):
                for x in (dk.get("escultores_obras") or []):
                    add_ref(esc, x, e["lbl"])
                for x in (dk.get("templos_calles") or []):
                    add_ref(tem, x, e["lbl"])
                for x in (dk.get("personajes") or []):
                    add_ref(per, x, e["lbl"])
            fuentes.append({"anio": e["anio_txt"], "per": e["periodico"], "fec": e["fecha_doc"], "arch": e["archivo"], "lbl": e["lbl"]})

    def to_list(m: dict) -> list[dict]:
        return [{"nombre": k, "lbls": m[k][:8]} for k in sorted(m.keys(), key=la.limpiar_texto)]

    secciones = [
        {"titulo": "Escultores, Imagineros y Obras", "items": to_list(esc)},
        {"titulo": "Templos, Capillas y Calles de Murcia", "items": to_list(tem)},
        {"titulo": "Personajes Documentados", "items": to_list(per)},
    ]
    secciones = [s for s in secciones if s["items"]]

    corpus = la.limpiar_texto(" ".join(str(e.get("texto_libro") or "") for e in entradas_raw))
    glos = [{"termino": t, "def": d} for k, t, d in la.GLOSARIO_MURCIANO if la.limpiar_texto(k) in corpus]
    return secciones, glos


def _bloque_apendice_typst(incluye_fuentes: bool = True) -> str:
    return f"""
#if DATA.indices.len() > 0 or DATA.fuentes.len() > 0 {{
  pagebreak()
  ST_CAP.update("Apéndice Archivístico")
  text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[APÉNDICE ARCHIVÍSTICO]
  v(2pt)
  par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[Índice Onomástico, Lugares y Fuentes]]
  v(3pt)
  line(length: 22mm, stroke: 1.3pt + C_ACCENT)
  v(6pt)
  for sec in DATA.indices {{
    text(size: 8.0pt, weight: "bold", fill: C_ORO, tracking: 0.6pt)[#upper(sec.titulo)]
    v(3pt)
    columns(2, gutter: 6mm)[
      #set par(justify: false, leading: 0.45em, spacing: 0.35em)
      #set text(size: 7.4pt, fill: C_INK)
      #for it in sec.items [
        #it.nombre (#context {{
          let ps = ()
          for lb in it.lbls {{
            let locs = query(label(lb))
            if locs.len() > 0 {{
              let pn = str(counter(page).at(locs.first().location()).first())
              if pn not in ps {{ ps.push(pn) }}
            }}
          }}
          ps.join(", ")
        }}) \\
      ]
    ]
    v(6pt)
  }}
  {'''
  if DATA.fuentes.len() > 0 {
    text(size: 8.0pt, weight: "bold", fill: C_ORO, tracking: 0.6pt)[HEMEROGRAFÍA Y FUENTES CONSULTADAS]
    v(3pt)
    set par(justify: false, leading: 0.42em, spacing: 0.28em)
    set text(size: 7.0pt, fill: C_MUTED)
    for f in DATA.fuentes [
      • [#f.anio] *#f.per* (#f.fec) — #f.arch (pág. #context {
        let locs = query(label(f.lbl))
        if locs.len() > 0 { str(counter(page).at(locs.first().location()).first()) } else { "–" }
      }) \\
    ]
  }
  ''' if incluye_fuentes else ''}
}}

#if DATA.glosario.len() >= 2 {{
  pagebreak()
  ST_CAP.update("Glosario Nazareno")
  text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[LÉXICO PROPIO DE MURCIA CAPITAL]
  v(2pt)
  par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[Glosario de Términos Nazarenos]]
  v(3pt)
  line(length: 22mm, stroke: 1.3pt + C_ACCENT)
  v(7pt)
  for g in DATA.glosario {{
    block(breakable: false, below: 6pt)[
      #text(size: 9.0pt, weight: "bold", fill: C_ACCENT)[#g.termino.] #text(size: 8.6pt, fill: C_INK)[#g.def]
    ]
  }}
}}
"""


def _ejecutar_qa(entradas: list[dict], out_pdf_path: str) -> dict:
    alertas_lex = []
    for e in entradas:
        h = la.auditar_lexico_prohibido(e.get("texto_libro") or "")
        if h:
            alertas_lex.append(f"{e.get('id_entrada')}: {','.join(h)}")
    total_pags = 0
    try:
        d = pymupdf.open(out_pdf_path)
        total_pags = d.page_count
        d.close()
    except Exception:
        pass
    return {
        "entradas_renderizadas": len(entradas),
        "paginas_totales": total_pags,
        "continuaciones": 0,
        "lexico_alertas": alertas_lex,
    }


def _compilar_typst_seguro(work_dir: str, typ_code: str, payload: dict, out_pdf_path: str) -> bool:
    if typst is None:
        return False
    json_path = os.path.join(work_dir, "datos.json")
    typ_path = os.path.join(work_dir, "libro.typ")
    with open(json_path, "w", encoding="utf-8") as fj:
        json.dump(payload, fj, ensure_ascii=False)
    with open(typ_path, "w", encoding="utf-8") as ft:
        ft.write(typ_code)
    try:
        typst.compile(typ_path, output=out_pdf_path, root=work_dir)
        return os.path.exists(out_pdf_path) and os.path.getsize(out_pdf_path) > 1000
    except Exception as e:
        print(f"   ⚠️ Error compilando Typst (fallback a PyMuPDF): {e}")
        return False


def _bloque_label_hito(lbl: str) -> str:
    return f"#metadata(0) <{lbl}>"


def compilar_pdf_capitulo(
    cofradia_key: str,
    cofradia_nombre: str,
    paginas: list[dict],
    fotos_por_entrada: dict | None,
    out_pdf_path: str,
    recorte_bytes_map: dict | None = None,
    perfil: str = "borrador",
    solo_bn: bool = True,
) -> dict:
    if typst is None:
        return lmp_fb.compilar_pdf_capitulo(
            cofradia_key, cofradia_nombre, paginas, fotos_por_entrada, out_pdf_path,
            recorte_bytes_map=recorte_bytes_map, perfil=perfil, solo_bn=solo_bn,
        )

    activas = [e for e in paginas if str(e.get("estado_editorial") or "").upper() != "DESCARTADA_LIBRO"]
    if perfil == "final":
        solo_ap = [e for e in activas if str(e.get("estado_editorial") or "").upper() == "APROBADA"]
        if solo_ap:
            activas = solo_ap
    activas.sort(key=la.clave_orden_cronologico)

    bg_hex = "#ffffff" if (solo_bn or perfil == "final") else "#faf7f2"
    with tempfile.TemporaryDirectory() as work_dir:
        cap_j = _preparar_payload_capitulo(
            cofradia_key, cofradia_nombre, activas, recorte_bytes_map, fotos_por_entrada,
            work_dir, solo_bn=solo_bn, bg_hex=bg_hex, prefijo_archivo="c0",
        )
        indices, glos = _construir_indice_y_glosario_data([cap_j], activas)
        fuentes = [{"anio": e["anio_txt"], "per": e["periodico"], "fec": e["fecha_doc"], "arch": e["archivo"], "lbl": e["lbl"]} for e in cap_j["entradas"]]
        payload = {
            "titulo_obra": cofradia_nombre,
            "rango": cap_j["rango"],
            "fecha_ed": datetime.now(TZ_ES).strftime("%d/%m/%Y"),
            "capitulos": [cap_j],
            "indices": indices,
            "fuentes": fuentes,
            "glosario": glos,
        }

        hitos_markup = []
        for idx, e in enumerate(cap_j["entradas"]):
            if idx > 0:
                hitos_markup.append("#separador_editorial()")
            hitos_markup.append(_bloque_label_hito(e["lbl"]))
            hitos_markup.append(f"#render_hito(DATA.capitulos.at(0).entradas.at({idx}))")

        typ_code = (
            _preambulo_typst(solo_bn, perfil, cofradia_nombre, es_tomo=False)
            + f"""
#render_portada(
  "Las Correlativas Murcianas",
  {json.dumps(cofradia_nombre, ensure_ascii=False)},
  "Historia Documental · " + DATA.rango,
  (
    "Hitos cronológicos documentados: " + str(DATA.capitulos.at(0).entradas.len()),
    "Investigación en fuente cerrada: prensa histórica, actas y protocolos.",
    "Formato editorial 17 × 24 cm · Edición: " + DATA.fecha_ed,
  ),
)

#ST_HF.update(true)
#ST_CAP.update("Índice Cronológico")
#text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[ÍNDICE CRONOLÓGICO]
#v(2pt)
#par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[#DATA.titulo_obra]]
#v(3pt)
#line(length: 22mm, stroke: 1.3pt + C_ACCENT)
#v(6pt)
#table(
  columns: (11mm, 1fr, 10mm),
  stroke: (x, y) => (bottom: 0.3pt + C_RULE),
  inset: (x: 3pt, y: 4pt),
  align: (left + top, left + top, right + top),
  ..DATA.capitulos.at(0).entradas.map(e => (
    text(size: 7.6pt, weight: "bold", fill: C_ACCENT)[#e.anio_txt],
    [#text(size: 7.7pt, fill: C_INK)[#e.titulo] #h(4pt) #text(size: 6.9pt, style: "italic", fill: C_MUTED)[(#e.periodico)]],
    text(size: 7.7pt, weight: "bold", fill: C_ACCENT)[#context {{
      let locs = query(label(e.lbl))
      if locs.len() > 0 {{ str(counter(page).at(locs.first().location()).first()) }} else {{ "–" }}
    }}],
  )).flatten()
)
#pagebreak()

#render_linea_tiempo(DATA.titulo_obra, DATA.capitulos.at(0).entradas)

#ST_HF.update(true)
#ST_CAP.update(DATA.titulo_obra)
{chr(10).join(hitos_markup)}

{_bloque_apendice_typst(incluye_fuentes=True)}
"""
        )
        ok = _compilar_typst_seguro(work_dir, typ_code, payload, out_pdf_path)
        if not ok:
            return lmp_fb.compilar_pdf_capitulo(
                cofradia_key, cofradia_nombre, paginas, fotos_por_entrada, out_pdf_path,
                recorte_bytes_map=recorte_bytes_map, perfil=perfil, solo_bn=solo_bn,
            )
    return _ejecutar_qa(activas, out_pdf_path)


def compilar_tomo_global(
    capitulos_ordenados: list[tuple[str, str, list[dict]]],
    fotos_por_entrada: dict | None,
    out_pdf_path: str,
    recorte_bytes_map: dict | None = None,
    perfil: str = "borrador",
    solo_bn: bool = True,
) -> dict:
    if typst is None:
        return lmp_fb.compilar_tomo_global(
            capitulos_ordenados, fotos_por_entrada, out_pdf_path,
            recorte_bytes_map=recorte_bytes_map, perfil=perfil, solo_bn=solo_bn,
        )

    bg_hex = "#ffffff" if (solo_bn or perfil == "final") else "#faf7f2"
    caps_json = []
    todas_activas = []
    with tempfile.TemporaryDirectory() as work_dir:
        for ci, (ck, cnom, pags) in enumerate(capitulos_ordenados):
            activas = [e for e in pags if str(e.get("estado_editorial") or "").upper() != "DESCARTADA_LIBRO"]
            if perfil == "final":
                solo_ap = [e for e in activas if str(e.get("estado_editorial") or "").upper() == "APROBADA"]
                if solo_ap:
                    activas = solo_ap
            activas.sort(key=la.clave_orden_cronologico)
            if not activas:
                continue
            todas_activas.extend(activas)
            caps_json.append(_preparar_payload_capitulo(
                ck, cnom, activas, recorte_bytes_map, fotos_por_entrada,
                work_dir, solo_bn=solo_bn, bg_hex=bg_hex, prefijo_archivo=f"c{ci}",
            ))

        indices, glos = _construir_indice_y_glosario_data(caps_json, todas_activas)
        fuentes = [
            {"anio": e["anio_txt"], "per": e["periodico"], "fec": e["fecha_doc"], "arch": e["archivo"], "lbl": e["lbl"]}
            for cap in caps_json for e in cap["entradas"]
        ]
        payload = {
            "titulo_obra": "Libro de la Historia de la Semana Santa de Murcia",
            "fecha_ed": datetime.now(TZ_ES).strftime("%d/%m/%Y"),
            "capitulos": caps_json,
            "indices": indices,
            "fuentes": fuentes,
            "glosario": glos,
        }

        cuerpo_caps = []
        for ci, cap in enumerate(caps_json):
            hitos_m = []
            for hi, e in enumerate(cap["entradas"]):
                if hi > 0:
                    hitos_m.append("#separador_editorial()")
                hitos_m.append(_bloque_label_hito(e["lbl"]))
                hitos_m.append(f"#render_hito(DATA.capitulos.at({ci}).entradas.at({hi}))")
            cuerpo_caps.append(f"""
#pagebreak()
{_bloque_label_hito(cap["lbl_cap"])}
#render_portada(
  "Capítulo {ci + 1}",
  {json.dumps(cap["nombre"], ensure_ascii=False)},
  {json.dumps(f"{len(cap['entradas'])} hitos documentales · {cap['rango']}", ensure_ascii=False)},
  (
    "Orden cronológico ascendente (de más antiguo a más moderno).",
    "Archivo @lascorrelativasmurcianas",
  ),
)
#render_linea_tiempo(DATA.capitulos.at({ci}).nombre, DATA.capitulos.at({ci}).entradas)
#ST_HF.update(true)
#ST_CAP.update(DATA.capitulos.at({ci}).nombre)
{chr(10).join(hitos_m)}
""")

        typ_code = (
            _preambulo_typst(solo_bn, perfil, "Libro de la Historia de la Semana Santa de Murcia", es_tomo=True)
            + f"""
#render_portada(
  "Las Correlativas Murcianas · Obra Histórica",
  "Libro de la Historia de la Semana Santa de Murcia",
  "Edición Documental de Hemeroteca y Archivos",
  (
    "Capítulos monográficos: " + str(DATA.capitulos.len()),
    "Total de hitos verificados: {len(todas_activas)}",
    "Formato editorial 17 × 24 cm · Edición: " + DATA.fecha_ed,
  ),
)

#ST_HF.update(true)
#ST_CAP.update("Sumario General")
#text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[SUMARIO POR COFRADÍAS]
#v(2pt)
#par(justify: false)[#text(size: 15pt, weight: "bold", fill: C_ACCENT)[Índice General de Capítulos]]
#v(3pt)
#line(length: 22mm, stroke: 1.3pt + C_ACCENT)
#v(8pt)
#table(
  columns: (8mm, 1fr, 20mm, 12mm),
  stroke: (x, y) => (bottom: 0.35pt + C_RULE),
  inset: (x: 3pt, y: 6pt),
  align: (right + top, left + top, right + top, right + top),
  ..DATA.capitulos.enumerate().map(((i, cap)) => (
    text(size: 8.6pt, weight: "bold", fill: C_ORO)[#(i + 1).],
    text(size: 9.0pt, weight: "bold", fill: C_INK)[#cap.nombre],
    text(size: 7.8pt, style: "italic", fill: C_MUTED)[#cap.entradas.len() hitos],
    text(size: 8.6pt, weight: "bold", fill: C_ACCENT)[#context {{
      let locs = query(label(cap.lbl_cap))
      if locs.len() > 0 {{ str(counter(page).at(locs.first().location()).first()) }} else {{ "–" }}
    }}],
  )).flatten()
)

{chr(10).join(cuerpo_caps)}

{_bloque_apendice_typst(incluye_fuentes=True)}
"""
        )
        ok = _compilar_typst_seguro(work_dir, typ_code, payload, out_pdf_path)
        if not ok:
            return lmp_fb.compilar_tomo_global(
                capitulos_ordenados, fotos_por_entrada, out_pdf_path,
                recorte_bytes_map=recorte_bytes_map, perfil=perfil, solo_bn=solo_bn,
            )
    return _ejecutar_qa(todas_activas, out_pdf_path)


def exportar_html_navegable(paginas: list[dict], out_html_path: str) -> str:
    return lmp_fb.exportar_html_navegable(paginas, out_html_path)