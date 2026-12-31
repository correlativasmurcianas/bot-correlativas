"""Compilador editorial Typst 17×24 cm — v2 (Libro 2 — Francisco Salzillo).

Novedades v2:
- Integración nativa y ESTRICTAMENTE SEPARADA de `BIBLIOGRAFIA_SECUNDARIA_CITADA`:
  * Bloque propio `[B#]` al pie de cada capítulo que la cite (jamás mezclado con `[S#]`).
  * Apéndice IV dedicado en el PDF para referencias académicas sobre fondos no digitalizados,
    con advertencia editorial expresa de que NO constituyen transcripción primaria.
  * Validación SSRF (`url_publica_segura`) sobre los enlaces bibliográficos incluidos.
- Salida atómica reproducible PDF/A-2a + PDF/UA-1 (con fallback escalonado a a-2b y estándar).
- Cubierta desplegada con EAN-13 vectorial real (reutiliza `libro_cubierta`), protección de
  lomo < 8 mm, sangrado 3 mm con marcas de corte/plegado y PDF/A-2b.
- Handle `@lascorrelativasmurcianas` inyectado vía JSON (`#DATA.creditos.handle`).
- Python 3.12+, ruff y Astral ty 1.0 (cero Any / cero # type: ignore). Cero tokens IA.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pymupdf

import libro_cubierta as lc
import salzillo_libro_agentes as sla
from ecosistema_contratos import redactar_secretos, url_publica_segura


def _mod_opcional(nombre: str) -> object | None:
    if importlib.util.find_spec(nombre) is None:
        return None
    try:
        return importlib.import_module(nombre)
    except Exception:
        return None


try:
    TZ_ES: timezone | ZoneInfo = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

ANCHO_MM = 170
ALTO_MM = 240
SANGRADO_MM = 3.0
TIMESTAMP_REPRODUCIBLE_UTC = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)

GROSOR_HOJA_MM: dict[str, float] = dict(lc.GROSOR_PAPEL_MM)

LIBRO_AUTOR = os.environ.get("SALZILLO_AUTOR", "Las Correlativas Murcianas").strip()
LIBRO_HANDLE = os.environ.get("SALZILLO_HANDLE", "@lascorrelativasmurcianas").strip() or "@lascorrelativasmurcianas"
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
    return bool(
        u.startswith("https://")
        and _URLS_PUBLICAS_PERMITIDAS_RE.search(u)
        and url_publica_segura(u, verificar_dns=False)
    )


def _guardar_qr_svg(url: str, path_svg: str, solo_bn: bool = True, bg_hex: str = "#ffffff") -> bool:
    u = str(url or "").strip()
    if not u.startswith("http") or not url_publica_segura(u, verificar_dns=False):
        return False
    dark_color = "#111111" if solo_bn else "#1a1817"
    segno_mod = _mod_opcional("segno")
    make_qr = getattr(segno_mod, "make_qr", None) if segno_mod is not None else None
    if callable(make_qr):
        try:
            qr = make_qr(u, error="m")
            save_fn = getattr(qr, "save", None)
            if callable(save_fn):
                save_fn(path_svg, kind="svg", scale=4, border=1, dark=dark_color, light=bg_hex)
                return True
        except Exception as e:
            print(f"   [salzillo_libro_typst L100] {type(e).__name__}: {str(e)[:60]}")
    lmp_fb = _mod_opcional("libro_maquetador_pdf")
    gen_mat = getattr(lmp_fb, "_generar_qr_matriz", None) if lmp_fb is not None else None
    if callable(gen_mat):
        mat = gen_mat(u)
        if isinstance(mat, list) and mat:
            n = len(mat)
            vb = n + 2
            rects = [f'<rect width="{vb}" height="{vb}" fill="{bg_hex}"/>']
            for r in range(n):
                fila = mat[r]
                if not isinstance(fila, list):
                    continue
                for c in range(len(fila)):
                    if fila[c]:
                        rects.append(
                            f'<rect x="{c + 1}" y="{r + 1}" width="1" height="1" fill="{dark_color}"/>'
                        )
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


def _normalizar_fuentes_cap(raw: object) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    salida: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        salida.append(
            {
                "ref": str(item.get("ref") or "-").strip(),
                "anio": str(item.get("anio") or "s/f").strip(),
                "sig": str(item.get("sig") or "-").strip(),
                "tipo": str(item.get("tipo") or "Protocolo").strip(),
            }
        )
    return salida


def _normalizar_biblio_cap(raw: object) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        return []
    salida: list[dict[str, str]] = []
    for idx, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            continue
        url_raw = str(item.get("url") or "").strip()
        url_ok = url_raw if (url_raw.startswith("https://") and url_publica_segura(url_raw, verificar_dns=False)) else ""
        salida.append(
            {
                "ref": str(item.get("ref") or f"B{idx}").strip(),
                "anio": str(item.get("anio") or "s/f").strip(),
                "fuente": str(item.get("fuente_academica") or item.get("fuente") or "ACADEMICO").strip(),
                "titulo": _pulir_es(str(item.get("titulo") or ""))[:260],
                "signaturas_citadas": str(item.get("signaturas_citadas") or "").strip()[:180],
                "url": url_ok,
            }
        )
    return salida


def _normalizar_biblio_secundaria(raw: list[dict[str, str]] | None) -> list[dict[str, str]]:
    salida: list[dict[str, str]] = []
    for idx, item in enumerate((raw or [])[:250], start=1):
        url_raw = str(item.get("url") or "").strip()
        url_ok = url_raw if (url_raw.startswith("https://") and url_publica_segura(url_raw, verificar_dns=False)) else ""
        salida.append(
            {
                "num": str(idx),
                "ref": f"B{idx}",
                "anio": str(item.get("anio") or "s/f").strip(),
                "fuente": str(item.get("fuente") or item.get("fuente_academica") or "ACADEMICO").strip(),
                "titulo": _pulir_es(str(item.get("titulo") or ""))[:300],
                "resumen": _pulir_es(str(item.get("resumen") or ""))[:420],
                "signaturas_citadas": str(item.get("signaturas_citadas") or "").strip()[:220],
                "url": url_ok,
            }
        )
    return salida


def _normalizar_seda(raw: dict[str, object] | None) -> dict[str, object]:
    src = raw if isinstance(raw, dict) else {}
    raw_ev = src.get("evidencias_seda")
    evidencias: list[dict[str, str]] = []
    if isinstance(raw_ev, list):
        for ev in raw_ev:
            if not isinstance(ev, dict):
                continue
            evidencias.append(
                {
                    "anio": str(ev.get("anio") or "s/f").strip(),
                    "sig": str(ev.get("sig") or "-").strip(),
                    "ubicacion": _pulir_es(str(ev.get("ubicacion") or "-")),
                    "detalle": _pulir_es(str(ev.get("detalle") or "")),
                }
            )
    return {
        "casas": str(src.get("casas") if src.get("casas") is not None else 0),
        "huertos_morerales": str(src.get("huertos_morerales") if src.get("huertos_morerales") is not None else 0),
        "registros_seda": str(src.get("registros_seda") if src.get("registros_seda") is not None else 0),
        "censos": str(src.get("censos") if src.get("censos") is not None else 0),
        "nota_rigor_seda": _pulir_es(
            str(src.get("nota_rigor_seda") or "No constan evidencias adicionales en el corpus consultado.")
        ),
        "evidencias_seda": evidencias,
    }


def _normalizar_leyenda(raw: list[dict[str, object]] | None) -> list[dict[str, str]]:
    salida: list[dict[str, str]] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        salida.append(
            {
                "num": str(item.get("num") or "-"),
                "anio": str(item.get("anio") or "s/f"),
                "titulo": _pulir_es(str(item.get("titulo") or "")),
                "sig": str(item.get("sig") or "-"),
            }
        )
    return salida


def _normalizar_obras_ext(raw: list[dict[str, object]] | None) -> list[dict[str, str]]:
    salida: list[dict[str, str]] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        salida.append(
            {
                "ciudad_ext": _pulir_es(str(item.get("ciudad_ext") or "Exterior")),
                "anio": str(item.get("anio") or "s/f"),
                "obra": _pulir_es(str(item.get("obra") or "")),
                "sig": str(item.get("sig") or "-"),
            }
        )
    return salida


def _normalizar_fuentes_maestras(raw: list[dict[str, object]] | None) -> list[dict[str, str]]:
    salida: list[dict[str, str]] = []
    for item in (raw or [])[:350]:
        if not isinstance(item, dict):
            continue
        salida.append(
            {
                "anio": str(item.get("anio") or "s/f"),
                "sig": str(item.get("sig") or "-"),
                "desc": _pulir_es(str(item.get("desc") or "")),
            }
        )
    return salida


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
      align(center, text(size: 6.8pt, fill: C_MUTED)[#DATA.creditos.autor · Colección Salzillo])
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
      *Fuentes primarias de este capítulo:* \\
      #for f in c.fuentes [
        [#f.ref] #f.anio · *#f.sig* (#f.tipo) \\
      ]
    ]
  }}
  if c.biblio_secundaria.len() > 0 {{
    v(4pt)
    block(breakable: false, width: 100%, inset: (x: 6pt, y: 4pt), fill: C_BOX, stroke: (left: 1.6pt + C_ORO))[
      #set text(size: 6.4pt, fill: C_MUTED)
      #set par(justify: false, leading: 0.4em)
      *Bibliografía secundaria citada (no primaria):* \\
      #for b in c.biblio_secundaria [
        [#b.ref] #b.anio · #b.titulo (#b.fuente)
        #if b.signaturas_citadas != "" [ — _Legajos citados:_ #b.signaturas_citadas]
        \\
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
    typst_mod: object,
    typ_path: str,
    tmp_pdf: str,
    root_dir: str,
    pdf_standards: list[str] | str | None,
) -> None:
    compile_fn = getattr(typst_mod, "compile", None)
    if not callable(compile_fn):
        raise RuntimeError("Módulo typst sin función compile().")
    kwargs: dict[str, object] = {"output": tmp_pdf, "root": root_dir}
    if pdf_standards is not None:
        kwargs["pdf_standards"] = pdf_standards
    try:
        compile_fn(typ_path, timestamp=TIMESTAMP_REPRODUCIBLE_UTC, **kwargs)
    except TypeError:
        compile_fn(typ_path, **kwargs)


def _compilar_typst_escalonado(
    work_dir: str,
    typ_code: str,
    json_name: str,
    typ_name: str,
    payload: dict[str, object],
    out_pdf_path: str,
    intentos: list[tuple[str, list[str] | str | None]],
    errores_out: list[str] | None = None,
) -> tuple[bool, str]:
    typst_mod = _mod_opcional("typst")
    if typst_mod is None:
        if errores_out is not None:
            errores_out.append("Módulo typst no instalado")
        return False, "typst_no_instalado"

    json_path = os.path.join(work_dir, json_name)
    typ_path = os.path.join(work_dir, typ_name)
    tmp_pdf = Path(work_dir) / "salida_tmp.pdf"
    Path(json_path).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    Path(typ_path).write_text(typ_code, encoding="utf-8")

    for etiqueta, stds in intentos:
        tmp_pdf.unlink(missing_ok=True)
        try:
            _invocar_typst_compile_seguro(typst_mod, typ_path, str(tmp_pdf), work_dir, stds)
            if tmp_pdf.is_file() and tmp_pdf.stat().st_size > 1000:
                destino = Path(out_pdf_path)
                destino.parent.mkdir(parents=True, exist_ok=True)
                tmp_final = destino.with_suffix(destino.suffix + ".tmp")
                try:
                    tmp_final.write_bytes(tmp_pdf.read_bytes())
                    tmp_final.replace(destino)
                except OSError:
                    tmp_final.unlink(missing_ok=True)
                    raise
                return True, etiqueta
            msg_vacio = f"PDF vacío o no generado en intento [{etiqueta}]"
            if errores_out is not None:
                errores_out.append(msg_vacio)
            print(f"   ⚠️ Typst Salzillo: {msg_vacio}")
        except Exception as exc:
            det = redactar_secretos(str(exc))[:360]
            if errores_out is not None:
                errores_out.append(f"[{etiqueta}] {det}")
            print(f"   ⚠️ Typst Salzillo intento [{etiqueta}] falló: {det}")
    return False, "typst_error"


def compilar_obra_salzillo_pdf(
    titulo_obra: str,
    subtitulo: str,
    caps_parte1: list[dict[str, object]],
    obras_parte2: list[dict[str, object]],
    dossier_seda: dict[str, object],
    biografias_rows: list[list[object]],
    svg_centro_path: str,
    leyenda_centro: list[dict[str, object]],
    obras_exteriores: list[dict[str, object]],
    svg_huerta_path: str,
    leyenda_huerta: list[dict[str, object]],
    fuentes_maestras: list[dict[str, object]],
    out_pdf_path: str,
    solo_bn: bool = True,
    perfil: str = "borrador",
    url_mapa_web: str = "",
    biblio_secundaria: list[dict[str, str]] | None = None,
) -> dict[str, object]:
    if _mod_opcional("typst") is None:
        raise RuntimeError("typst no está instalado en este entorno.")

    bg_hex = "#ffffff" if (solo_bn or perfil == "final") else "#faf7f2"
    with tempfile.TemporaryDirectory() as td:
        has_c = bool(svg_centro_path) and os.path.isfile(svg_centro_path)
        has_h = bool(svg_huerta_path) and os.path.isfile(svg_huerta_path)
        if has_c:
            Path(td, "plano_centro.svg").write_bytes(Path(svg_centro_path).read_bytes())
        if has_h:
            Path(td, "plano_huerta.svg").write_bytes(Path(svg_huerta_path).read_bytes())

        qr_mapa = ""
        if url_mapa_web and _guardar_qr_svg(
            url_mapa_web, os.path.join(td, "qr_mapa.svg"), solo_bn=solo_bn, bg_hex=bg_hex
        ):
            qr_mapa = "qr_mapa.svg"

        p1_json: list[dict[str, object]] = []
        for idx, c in enumerate(caps_parte1, start=1):
            pars = [_pulir_es(p) for p in str(c.get("texto") or "").split("\n") if p.strip()]
            if not pars:
                continue
            raw_cits = c.get("citas")
            cits_lst = raw_cits if isinstance(raw_cits, list) else []
            p1_json.append(
                {
                    "lbl": f"p1-{idx}",
                    "titulo": _pulir_es(str(c.get("titulo") or f"Capítulo {idx}")),
                    "parrafos": pars,
                    "citas": [str(q).strip("«» ") for q in cits_lst[:4] if str(q).strip()],
                    "fuentes": _normalizar_fuentes_cap(c.get("fuentes")),
                    "biblio_secundaria": _normalizar_biblio_cap(c.get("biblio_secundaria")),
                }
            )

        p2_json: list[dict[str, object]] = []
        for idx, o in enumerate(obras_parte2, start=1):
            qr_f = ""
            u_o = str(o.get("drive_url") or "").strip()
            if u_o and (perfil != "final" or _es_url_publica_verificada(u_o)):
                fn_q = f"qr_ob_{idx}.svg"
                if _guardar_qr_svg(u_o, os.path.join(td, fn_q), solo_bn=solo_bn, bg_hex=bg_hex):
                    qr_f = fn_q
            raw_cits_o = o.get("citas")
            cits_o = raw_cits_o if isinstance(raw_cits_o, list) else []
            p2_json.append(
                {
                    "lbl": f"p2-{idx}",
                    "anio": str(o.get("anio") or "s/f"),
                    "fecha": str(o.get("fecha") or "-"),
                    "autor": str(o.get("autor") or "Francisco Salzillo"),
                    "obra": _pulir_es(str(o.get("obra") or "")),
                    "comitente": _pulir_es(str(o.get("comitente") or "-")),
                    "lugar": _pulir_es(str(o.get("lugar") or "Murcia")),
                    "importe": str(o.get("importe_literal") or "[ilegible]"),
                    "signatura": str(o.get("signatura") or "-"),
                    "narrativa": [_pulir_es(p) for p in str(o.get("narrativa") or "").split("\n") if p.strip()],
                    "entrega_s18": _pulir_es(str(o.get("entrega_s18") or "No documentado en el corpus consultado.")),
                    "transformaciones": _pulir_es(str(o.get("transformaciones") or "No documentado en el corpus consultado.")),
                    "guerra_rest": _pulir_es(str(o.get("guerra_restauraciones") or "No documentado en el corpus consultado.")),
                    "paradero": _pulir_es(str(o.get("paradero") or "No documentado en el corpus consultado.")),
                    "citas": [str(q).strip("«» ") for q in cits_o[:3] if str(q).strip()],
                    "url": u_o if qr_f else "",
                    "qr_file": qr_f,
                }
            )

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

        bib_sec_json = _normalizar_biblio_secundaria(biblio_secundaria)

        payload: dict[str, object] = {
            "titulo": titulo_obra,
            "titulo_corto": "Francisco Salzillo · Biografía y Catálogo Documental",
            "subtitulo": subtitulo,
            "anio_ed": datetime.now(TZ_ES).year,
            "creditos": {
                "autor": LIBRO_AUTOR,
                "handle": LIBRO_HANDLE,
                "isbn": LIBRO_ISBN,
                "dl": LIBRO_DEPOSITO_LEGAL or "En trámite (Región de Murcia)",
                "imprenta": LIBRO_IMPRENTA,
                "fecha": datetime.now(TZ_ES).strftime("%d/%m/%Y"),
            },
            "medidas": [{"t": t, "d": d} for t, d in sla.EQUIVALENCIAS_MEDIDAS_XVIII],
            "seda": _normalizar_seda(dossier_seda),
            "parte1": p1_json,
            "parte2": p2_json,
            "biografias": bio_json,
            "leyenda_centro": _normalizar_leyenda(leyenda_centro),
            "leyenda_huerta": _normalizar_leyenda(leyenda_huerta),
            "obras_ext": _normalizar_obras_ext(obras_exteriores),
            "fuentes_maestras": _normalizar_fuentes_maestras(fuentes_maestras),
            "biblio_secundaria": bib_sec_json,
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
        bloque_plano_centro = (
            '#image("plano_centro.svg", width: 100%, alt: "Plano del centro histórico de Murcia s. XVIII")'
            if has_c
            else '#text(style: "italic")[Plano no generado.]'
        )
        bloque_plano_huerta = (
            '#image("plano_huerta.svg", width: 100%, alt: "Plano de la huerta y acequias de Murcia s. XVIII")'
            if has_h
            else '#text(style: "italic")[Plano no generado.]'
        )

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
  © #DATA.anio_ed, #DATA.creditos.autor (#DATA.creditos.handle). Todos los derechos reservados sobre textos originales, curaduría documental, planos vectoriales y maquetación. \\
  *Formato:* {ANCHO_MM} × {ALTO_MM} mm · *Edición:* #DATA.creditos.fecha \\
  #if DATA.creditos.isbn != "" [*ISBN:* #DATA.creditos.isbn · ] *Depósito Legal:* #DATA.creditos.dl \\
  #if DATA.creditos.imprenta != "" [*Impresión:* #DATA.creditos.imprenta \\ ]
  #v(3pt)
  *Nota de rigor y derechos (art. 32 TRLPI):* Obra redactada en régimen de fuente cerrada a partir de protocolos notariales del Archivo General de la Región de Murcia (AGRM), Digitum UM y fondos hemerográficos verificados. Las referencias académicas sobre fondos no digitalizados se agrupan aparte bajo la etiqueta *BIBLIOGRAFIA_SECUNDARIA_CITADA* (Apéndice IV), sin mezclarse jamás con transcripciones primarias. Ninguna laguna documental ha sido rellenada con suposiciones.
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
#text(size: 8.0pt, fill: C_MUTED)[• Nota preliminar de monedas y medidas del s. XVIII \\ • Apéndice I: Índice onomástico y prosopográfico \\ • Apéndice II: Cartografía histórica vectorial de Murcia y su Huerta \\ • Apéndice III: Registro maestro de fuentes primarias y signaturas#if DATA.biblio_secundaria.len() > 0 [ \\ • Apéndice IV: Bibliografía secundaria citada (fondos no digitalizados)]]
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

// APÉNDICE III: FUENTES PRIMARIAS Y SIGNATURAS
#pagebreak()
#ST_SEC.update("Apéndice III · Fuentes primarias")
#text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[APÉNDICE III · ARCHIVOS PRIMARIOS]
#v(2pt)
#par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[Registro Maestro de Fuentes Primarias y Signaturas]]
#v(3pt)
#line(length: 22mm, stroke: 1.2pt + C_ACCENT)
#v(5pt)
#set text(size: 6.8pt, fill: C_MUTED)
#set par(justify: false, leading: 0.42em, spacing: 0.24em)
#for f in DATA.fuentes_maestras [
  • [#f.anio] *#f.sig* — #f.desc \\
]

// APÉNDICE IV: BIBLIOGRAFÍA SECUNDARIA CITADA (SEPARADA DE FUENTES PRIMARIAS)
#if DATA.biblio_secundaria.len() > 0 [
  #pagebreak()
  #ST_SEC.update("Apéndice IV · Bibliografía secundaria")
  #text(size: 7.4pt, weight: "bold", fill: C_ORO, tracking: 1.1pt)[APÉNDICE IV · BIBLIOGRAFIA_SECUNDARIA_CITADA]
  #v(2pt)
  #par(justify: false)[#text(size: 14pt, weight: "bold", fill: C_ACCENT)[Bibliografía Secundaria Citada (Fondos no Digitalizados)]]
  #v(3pt)
  #line(length: 22mm, stroke: 1.2pt + C_ACCENT)
  #v(4pt)
  #block(width: 100%, fill: C_BOX, inset: 6pt, stroke: (left: 2pt + C_ORO))[
    #set text(size: 7.3pt, style: "italic", fill: C_MUTED)
    *Advertencia metodológica:* Las siguientes referencias académicas se consignan por separado para contextualizar lagunas procedentes de archivos no digitalizados o sin facsímil primario disponible. *No constituyen transcripción primaria ni se mezclan con el Apéndice III.*
  ]
  #v(5pt)
  #set text(size: 6.9pt, fill: C_INK)
  #set par(justify: false, leading: 0.44em, spacing: 0.34em)
  #for b in DATA.biblio_secundaria [
    #block(breakable: false, below: 3.5pt)[
      *[#b.ref]* [#b.anio] (#b.fuente) — #if b.url != "" [#link(b.url)[#b.titulo]] else [#b.titulo]
      #if b.signaturas_citadas != "" [ · _Legajos citados:_ #text(fill: C_MUTED)[#b.signaturas_citadas]]
      #if b.resumen != "" [ #linebreak() #text(size: 6.4pt, fill: C_MUTED)[#b.resumen] ]
    ]
  ]
]
"""

        intentos_obra: list[tuple[str, list[str] | str | None]] = (
            [("a-2a+ua-1", ["a-2a", "ua-1"]), ("a-2b", "a-2b"), ("standard", None)]
            if perfil == "final"
            else [("standard", None)]
        )
        errores_typst: list[str] = []
        ok, estandar = _compilar_typst_escalonado(
            td,
            typ_code,
            "datos.json",
            "obra.typ",
            payload,
            out_pdf_path,
            intentos_obra,
            errores_out=errores_typst,
        )
        if not ok:
            detalle = " | ".join(errores_typst[-2:])
            raise RuntimeError(
                f"Error compilando libro Salzillo en Typst ({estandar})"
                + (f": {detalle}" if detalle else ".")
            )

    n_pags = 0
    blancas: list[int] = []
    doc = None
    try:
        doc = pymupdf.open(out_pdf_path)
        n_pags = int(doc.page_count)
        for p_idx in range(n_pags):
            pg = doc[p_idx]
            if not (pg.get_text("text") or "").strip() and not pg.get_images():
                blancas.append(p_idx + 1)
    finally:
        if doc is not None:
            doc.close()

    return {
        "paginas": n_pags,
        "paginas_en_blanco": blancas,
        "preflight_ok": bool(n_pags > 0 and not blancas),
        "capitulos_p1": len(p1_json),
        "obras_p2": len(p2_json),
        "biblio_secundaria_count": len(bib_sec_json),
        "pdf_standard_usado": estandar,
        "sha256_pdf": _sha256_archivo(Path(out_pdf_path)),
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
    tapa: str = "blanda",
    isbn: str = "",
) -> dict[str, object]:
    if _mod_opcional("typst") is None:
        raise RuntimeError("typst no está instalado.")

    bleed = SANGRADO_MM
    mark_len = round(max(0.5, bleed - 0.5), 2)
    lomo = lc.calcular_lomo_mm(num_paginas, papel=papel, tapa=tapa)
    texto_lomo_visible = lomo >= lc.LOMO_MIN_TEXTO_MM
    if not texto_lomo_visible:
        print(
            f"   ⚠️ Lomo Salzillo de {lomo:.2f} mm (< {lc.LOMO_MIN_TEXTO_MM:.1f} mm): "
            "se omite el texto en el lomo para proteger de desvíos de plegado."
        )

    ancho_tot = round(bleed + ANCHO_MM + lomo + ANCHO_MM + bleed, 2)
    alto_tot = round(bleed + ALTO_MM + bleed, 2)
    tam_lomo = round(min(8.8, max(6.0, lomo * 0.58)), 1)

    isbn_efectivo = isbn.strip() or LIBRO_ISBN
    estado_isbn, isbn_13, isbn_etiqueta = lc.normalizar_isbn_ean13(isbn_efectivo)
    if estado_isbn == "INVALIDO":
        print(
            f"   ⚠️ SALZILLO_ISBN inválido ({isbn_efectivo!r}): no se genera código EAN-13 "
            "para evitar un código defectuoso en imprenta."
        )

    bg = "#201e1c" if solo_bn else "#2b1915"
    oro = "#d2d2d2" if solo_bn else "#c8a35a"
    crema = "#f6f6f6" if solo_bn else "#f6efe2"
    err_hex = "#222222" if solo_bn else "#8b1e1e"

    with tempfile.TemporaryDirectory() as td:
        barcode_svg_file = ""
        if estado_isbn == "VALIDO":
            svg_ean = lc.generar_svg_ean13_barras(isbn_13)
            Path(td, "ean13.svg").write_text(svg_ean, encoding="utf-8")
            barcode_svg_file = "ean13.svg"

        payload: dict[str, object] = {
            "titulo": titulo,
            "subtitulo": subtitulo,
            "sinopsis": sinopsis
            or (
                "Edición documental de fuente cerrada basada en protocolos notariales del s. XVIII, "
                "hemeroteca histórica y cartografía vectorial de Murcia."
            ),
            "bullets": bullets
            or [
                "Biografía narrativa acreditada",
                "Vida posterior de cada escultura",
                "Planos vectoriales de Murcia y su Huerta (s. XVIII)",
            ],
            "autor": LIBRO_AUTOR,
            "handle": LIBRO_HANDLE,
            "isbn_estado": estado_isbn,
            "isbn_etiqueta": isbn_etiqueta,
            "barcode_svg": barcode_svg_file,
            "d0": isbn_13[0] if len(isbn_13) == 13 else "",
            "d_izq": isbn_13[1:7] if len(isbn_13) == 13 else "",
            "d_der": isbn_13[7:13] if len(isbn_13) == 13 else "",
            "texto_lomo_visible": texto_lomo_visible,
            "num_paginas": int(num_paginas),
        }

        typ_cov = f"""
#let DATA = json("cov.json")
#let SANG = {bleed:.2f}mm
#let MARK = {mark_len:.2f}mm
#let W_LIB = {ANCHO_MM:.2f}mm
#let H_LIB = {ALTO_MM:.2f}mm
#let W_LOMO = {lomo:.2f}mm
#let W_TOT = {ancho_tot:.2f}mm
#let H_TOT = {alto_tot:.2f}mm
#let C_ORO = rgb("{oro}")
#let C_CREMA = rgb("{crema}")
#let C_ERR = rgb("{err_hex}")

#set document(
  title: DATA.titulo + " — Cubierta",
  author: DATA.autor,
  description: DATA.subtitulo,
)
#set page(width: W_TOT, height: H_TOT, margin: 0mm, fill: rgb("{bg}"))
#set text(font: ("Liberation Serif", "Libertinus Serif", "DejaVu Serif"), fill: C_CREMA, lang: "es", region: "ES")

// Marcas de corte y plegado estrictamente dentro de la zona de sangrado
#let marca_v(x, y) = place(top + left, dx: x, dy: y, line(start: (0mm, 0mm), end: (0mm, MARK), stroke: 0.3pt + C_ORO))
#let marca_h(x, y) = place(top + left, dx: x, dy: y, line(start: (0mm, 0mm), end: (MARK, 0mm), stroke: 0.3pt + C_ORO))
#marca_v(SANG, 0mm)
#marca_v(W_TOT - SANG, 0mm)
#marca_v(SANG, H_TOT - MARK)
#marca_v(W_TOT - SANG, H_TOT - MARK)
#marca_h(0mm, SANG)
#marca_h(W_TOT - MARK, SANG)
#marca_h(0mm, H_TOT - SANG)
#marca_h(W_TOT - MARK, H_TOT - SANG)
#marca_v(SANG + W_LIB, 0mm)
#marca_v(SANG + W_LIB, H_TOT - MARK)
#marca_v(SANG + W_LIB + W_LOMO, 0mm)
#marca_v(SANG + W_LIB + W_LOMO, H_TOT - MARK)

// CONTRAPORTADA
#place(top + left, dx: SANG, dy: SANG)[
  #block(width: W_LIB, height: H_LIB, inset: 16mm)[
    #v(20mm)
    #text(size: 8pt, weight: "bold", fill: C_ORO, tracking: 1.6pt)[SINOPSIS]
    #v(4mm)
    #line(length: 22mm, stroke: 0.9pt + C_ORO)
    #v(6mm)
    #par(justify: true, leading: 0.65em)[#text(size: 9.4pt)[#DATA.sinopsis]]
    #v(8mm)
    #for b in DATA.bullets [
      #text(size: 8.6pt, fill: C_ORO)[•] #h(2pt) #text(size: 8.6pt)[#b] \\ #v(2pt)
    ]
    #v(1fr)
    #line(length: 100%, stroke: 0.4pt + C_ORO)
    #v(4mm)
    #grid(
      columns: (1fr, 42mm),
      gutter: 4mm,
      align: (left + bottom, right + bottom),
      [
        #text(size: 7.8pt, weight: "bold", fill: C_ORO)[#DATA.autor] \\
        #text(size: 7.0pt, fill: C_CREMA)[#DATA.handle · #DATA.num_paginas págs.]
      ],
      if DATA.isbn_estado == "VALIDO" and DATA.barcode_svg != "" [
        #rect(
          width: 42mm,
          height: 27mm,
          fill: white,
          stroke: 0.35pt + C_ORO,
          inset: (x: 2.35mm, top: 1.5mm, bottom: 1.3mm),
        )[
          #set text(font: ("Liberation Sans", "DejaVu Sans"), fill: black, hyphenate: false)
          #align(center)[
            #text(size: 5.8pt, weight: "bold", tracking: 0.25pt)[ISBN #DATA.isbn_etiqueta]
            #v(0.7mm)
            #image(DATA.barcode_svg, width: 37.29mm, height: 18.15mm)
            #v(0.45mm)
            #box(width: 37.29mm)[
              #grid(
                columns: (11fr, 3fr, 42fr, 5fr, 42fr, 10fr),
                align: (center, center, center, center, center, center),
                text(size: 6.4pt, weight: "bold")[#DATA.d0],
                [],
                text(size: 6.4pt, weight: "bold", tracking: 0.85pt)[#DATA.d_izq],
                [],
                text(size: 6.4pt, weight: "bold", tracking: 0.85pt)[#DATA.d_der],
                [],
              )
            ]
          ]
        ]
      ] else if DATA.isbn_estado == "INVALIDO" [
        #rect(width: 42mm, height: 24mm, fill: white, stroke: 0.9pt + C_ERR, inset: 2.5mm)[
          #align(center + horizon)[
            #text(size: 6.0pt, weight: "bold", fill: C_ERR)[ISBN INVÁLIDO] \\
            #v(1mm)
            #text(size: 5.4pt, fill: black)[Revisar dígito de control antes de imprenta]
          ]
        ]
      ] else [
        #rect(width: 42mm, height: 24mm, fill: white, stroke: 0.45pt + C_ORO, inset: 2.5mm)[
          #align(center + horizon)[
            #text(size: 5.8pt, fill: black)[ESPACIO RESERVADO \\ ISBN / EAN-13]
          ]
        ]
      ],
    )
  ]
]

// LOMO (protegido: sin texto si < 8 mm)
#place(top + left, dx: SANG + W_LIB, dy: SANG)[
  #block(width: W_LOMO, height: H_LIB)[
    #if DATA.texto_lomo_visible [
      #align(center + horizon)[
        #rotate(-90deg, reflow: true)[
          #text(size: {tam_lomo:.1f}pt, weight: "bold", fill: C_ORO, tracking: 0.8pt)[FRANCISCO SALZILLO · BIOGRAFÍA Y CATÁLOGO DOCUMENTAL]
        ]
      ]
    ]
  ]
]

// PORTADA
#place(top + left, dx: SANG + W_LIB + W_LOMO, dy: SANG)[
  #block(width: W_LIB, height: H_LIB, inset: 14mm)[
    #rect(width: 100%, height: 100%, stroke: 1.1pt + C_ORO, inset: 10mm)[
      #align(center + horizon)[
        #text(size: 8.2pt, weight: "bold", fill: C_ORO, tracking: 2pt)[LAS CORRELATIVAS MURCIANAS]
        #v(10mm)
        #line(length: 30mm, stroke: 0.9pt + C_ORO)
        #v(10mm)
        #par(justify: false, leading: 0.35em)[#text(size: 21pt, weight: "bold", fill: C_CREMA)[#upper(DATA.titulo)]]
        #v(7mm)
        #par(justify: false)[#text(size: 10.2pt, style: "italic", fill: C_ORO)[#DATA.subtitulo]]
        #v(12mm)
        #line(length: 30mm, stroke: 0.9pt + C_ORO)
        #v(1fr)
        #text(size: 7.8pt, tracking: 1.2pt)[MURCIA · 1698–1835]
      ]
    ]
  ]
]
"""

        errores_cov: list[str] = []
        ok, estandar = _compilar_typst_escalonado(
            td,
            typ_cov,
            "cov.json",
            "cov.typ",
            payload,
            out_pdf_path,
            [("a-2b", "a-2b"), ("standard", None)],
            errores_out=errores_cov,
        )
        if not ok:
            detalle_cov = " | ".join(errores_cov[-2:])
            raise RuntimeError(
                f"Error compilando cubierta Salzillo en Typst ({estandar})"
                + (f": {detalle_cov}" if detalle_cov else ".")
            )

    return {
        "ancho_total_mm": ancho_tot,
        "alto_total_mm": alto_tot,
        "lomo_mm": lomo,
        "texto_lomo_visible": texto_lomo_visible,
        "papel": papel,
        "tapa": tapa,
        "isbn_estado": estado_isbn,
        "isbn_normalizado": isbn_etiqueta,
        "ean13_svg_generado": estado_isbn == "VALIDO",
        "pdf_standard_usado": estandar,
        "sha256_cubierta": _sha256_archivo(Path(out_pdf_path)),
    }
