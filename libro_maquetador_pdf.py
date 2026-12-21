import os
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pymupdf

try:
    import qrcode
except Exception:
    qrcode = None

FONT_REG = "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"
FONT_ITAL = "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf"
FONT_FB = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"

COL_CREMA = (0.957, 0.937, 0.902)      # #F4EFE6
COL_CREMA_BOX = (0.925, 0.894, 0.839)  # #ECE4D6
COL_BURDEOS = (0.416, 0.106, 0.102)    # #6A1B1A
COL_ORO = (0.710, 0.553, 0.239)        # #B58D3D
COL_TEXTO = (0.165, 0.141, 0.129)      # #2A2421
COL_MUTED = (0.353, 0.290, 0.259)      # #5A4A42
COL_BLANCO = (1.0, 1.0, 1.0)
COL_VERDE = (0.180, 0.376, 0.220)

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))


def _fonts_paths() -> tuple[str, str, str]:
    reg = FONT_REG if os.path.exists(FONT_REG) else FONT_FB
    bold = FONT_BOLD if os.path.exists(FONT_BOLD) else reg
    ital = FONT_ITAL if os.path.exists(FONT_ITAL) else reg
    return reg, bold, ital


def _nueva_pagina(doc: pymupdf.Document) -> tuple[pymupdf.Page, pymupdf.Font, pymupdf.Font, pymupdf.Font]:
    p = doc.new_page(width=595, height=842)
    p.draw_rect(p.rect, color=None, fill=COL_CREMA)
    p.draw_rect(pymupdf.Rect(24, 24, 571, 818), color=COL_BURDEOS, width=1.6)
    p.draw_rect(pymupdf.Rect(29, 29, 566, 813), color=COL_ORO, width=0.6)
    reg, bold, ital = _fonts_paths()
    p.insert_font(fontname="LSR", fontfile=reg)
    p.insert_font(fontname="LSB", fontfile=bold)
    p.insert_font(fontname="LSI", fontfile=ital)
    return p, pymupdf.Font(fontfile=reg), pymupdf.Font(fontfile=bold), pymupdf.Font(fontfile=ital)


def _envolver(texto: str, fobj: pymupdf.Font, size: float, max_w: float) -> list[str]:
    lineas = []
    for par in str(texto or "").split("\n"):
        par = par.strip()
        if not par:
            lineas.append("")
            continue
        act = ""
        for w in par.split():
            cand = f"{act} {w}" if act else w
            if fobj.text_length(cand, fontsize=size) > max_w and act:
                lineas.append(act)
                act = w
            else:
                act = cand
        if act:
            lineas.append(act)
    return lineas


def _dibujar_texto(page, x: float, y: float, w: float, y_max: float, texto: str, fname: str, fobj: pymupdf.Font, size: float, leading: float, color: tuple) -> float:
    cur = y
    for lin in _envolver(texto, fobj, size, w):
        if cur + size > y_max:
            break
        if lin:
            page.insert_text((x, cur + size), lin, fontname=fname, fontsize=size, color=color)
        cur += leading
    return cur


def _generar_qr_png(url: str) -> bytes:
    if qrcode is None or not url or not url.startswith("http"):
        return b""
    try:
        import io
        qr = qrcode.QRCode(box_size=3, border=1)
        qr.add_data(url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#2A2421", back_color="#F4EFE6")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        return b""


def _render_pagina_entrada(doc: pymupdf.Document, ent: dict, idx_en_cap: int, total_en_cap: int, recorte_b: bytes, fotos_ent: list[bytes]) -> None:
    p, f_reg, f_bold, f_ital = _nueva_pagina(doc)
    est = str(ent.get("estado_editorial") or "BORRADOR").upper()
    anio_txt = str(ent.get("anio") or "s/f")

    p.insert_text((46, 54), f"{ent['cofradia_nombre'].upper()[:42]}  •  {anio_txt}  •  HITO {idx_en_cap}/{total_en_cap}", fontname="LSB", fontsize=8.0, color=COL_MUTED)
    if est == "APROBADA":
        p.draw_rect(pymupdf.Rect(486, 43, 549, 58), color=None, fill=COL_VERDE)
        p.insert_textbox(pymupdf.Rect(486, 44, 549, 58), "APROBADA", fontname="LSB", fontsize=7.0, color=COL_BLANCO, align=1)
    p.draw_line((46, 63), (549, 63), color=COL_MUTED, width=0.8)

    y = _dibujar_texto(p, 46, 72, 503, 138, ent.get("titulo_pagina") or ent["cofradia_nombre"], "LSB", f_bold, 16, 20.5, COL_BURDEOS)
    p.draw_line((46, y + 3), (105, y + 3), color=COL_BURDEOS, width=2)
    y += 14

    if recorte_b:
        p.draw_rect(pymupdf.Rect(376, y, 549, y + 230), color=COL_MUTED, fill=COL_CREMA_BOX, width=0.8)
        try:
            p.insert_image(pymupdf.Rect(380, y + 4, 545, y + 215), stream=recorte_b, keep_proportion=True)
        except Exception:
            pass
        p.insert_textbox(pymupdf.Rect(380, y + 215, 545, y + 229), "Documento original", fontname="LSI", fontsize=7.2, color=COL_MUTED, align=1)
        y_txt = _dibujar_texto(p, 46, y, 316, 560, ent.get("texto_libro") or "", "LSR", f_reg, 10.4, 15.2, COL_TEXTO)
        y = max(y_txt, y + 238) + 12
    else:
        y = _dibujar_texto(p, 46, y, 503, 520, ent.get("texto_libro") or "", "LSR", f_reg, 10.8, 16.0, COL_TEXTO) + 12

    citas = ent.get("citas_literales") or []
    if citas and y < 610:
        c_txt = "\n".join(str(c) for c in citas[:3])
        n_c = len(_envolver(c_txt, f_ital, 9.4, 476))
        alto_c = max(36, min(110, n_c * 13.5 + 16))
        p.draw_rect(pymupdf.Rect(46, y, 549, y + alto_c), color=None, fill=COL_CREMA_BOX)
        p.draw_rect(pymupdf.Rect(46, y, 50, y + alto_c), color=None, fill=COL_BURDEOS)
        _dibujar_texto(p, 58, y + 6, 476, y + alto_c - 4, c_txt, "LSI", f_ital, 9.4, 13.5, COL_TEXTO)
        y += alto_c + 10

    if fotos_ent and y < 615:
        fw = 158
        fh = min(115, 695 - y)
        if fh >= 60:
            for fi, fb in enumerate(fotos_ent[:3]):
                fx = 46 + fi * (fw + 14)
                p.draw_rect(pymupdf.Rect(fx, y, fx + fw, y + fh), color=COL_ORO, fill=COL_CREMA_BOX, width=0.8)
                try:
                    p.insert_image(pymupdf.Rect(fx + 3, y + 3, fx + fw - 3, y + fh - 3), stream=fb, keep_proportion=True)
                except Exception:
                    pass

    # Pie de cita exacto (estrictamente fuera del relato)
    y_pie = 720
    p.draw_line((46, y_pie), (549, y_pie), color=COL_MUTED, width=0.8)
    qr_b = _generar_qr_png(ent.get("original_drive_url") or "")
    w_pie = 435 if qr_b else 495
    if qr_b:
        try:
            p.insert_image(pymupdf.Rect(492, y_pie + 6, 548, y_pie + 62), stream=qr_b)
        except Exception:
            pass
    pie_txt = (
        f"Fuente documental: {ent.get('periodico') or '-'}  |  Fecha: {ent.get('fecha_doc') or '-'}\n"
        f"Archivo: {ent.get('archivo') or '-'}  |  Ubicación en plana: {ent.get('ubicacion_plana') or '-'}"
    )
    y_lnk = _dibujar_texto(p, 46, y_pie + 5, w_pie, 775, pie_txt, "LSR", f_reg, 8.1, 11.6, COL_MUTED)
    url_orig = str(ent.get("original_drive_url") or "").strip()
    if url_orig.startswith("http"):
        p.insert_text((46, y_lnk + 9), f"Documento original: {url_orig[:82]}", fontname="LSB", fontsize=7.6, color=COL_BURDEOS)
        p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(46, y_lnk, 480, y_lnk + 13), "uri": url_orig})


def _render_linea_temporal(doc: pymupdf.Document, titulo_cap: str, entradas: list[dict]) -> None:
    if not entradas:
        return
    p, f_reg, f_bold, f_ital = _nueva_pagina(doc)
    p.insert_text((48, 60), "LÍNEA DE TIEMPO DOCUMENTADA", fontname="LSB", fontsize=9, color=COL_ORO)
    p.insert_text((48, 84), titulo_cap[:46], fontname="LSB", fontsize=18, color=COL_BURDEOS)
    p.draw_line((48, 94), (118, 94), color=COL_BURDEOS, width=2)

    y_cur = 122
    eje_x = 92
    for idx, e in enumerate(entradas):
        if y_cur > 755:
            p.draw_line((eje_x, 122), (eje_x, y_cur - 10), color=COL_ORO, width=2)
            p, f_reg, f_bold, f_ital = _nueva_pagina(doc)
            p.insert_text((48, 60), "LÍNEA DE TIEMPO DOCUMENTADA (CONT.)", fontname="LSB", fontsize=9, color=COL_ORO)
            y_cur = 96

        anio_s = str(e.get("anio") or "s/f")
        p.draw_circle(pymupdf.Point(eje_x, y_cur + 6), 4.5, color=COL_BURDEOS, fill=COL_ORO, width=1.4)
        p.insert_text((44, y_cur + 10), anio_s, fontname="LSB", fontsize=9.2, color=COL_BURDEOS)
        p.insert_text((108, y_cur + 9), str(e.get("titulo_pagina") or "")[:64], fontname="LSB", fontsize=9.4, color=COL_TEXTO)
        p.insert_text((108, y_cur + 21), f"{e.get('fecha_doc') or '-'}  •  {e.get('periodico') or '-'}", fontname="LSI", fontsize=8.0, color=COL_MUTED)
        y_cur += 32
    p.draw_line((eje_x, 122 if doc.page_count == 1 else 96), (eje_x, y_cur - 16), color=COL_ORO, width=2)


def _render_indice_onomastico_y_fuentes(doc: pymupdf.Document, entradas: list[dict]) -> None:
    personajes, templos, escultores, fuentes = set(), set(), set(), set()
    for e in entradas:
        dk = e.get("datos_clave") or {}
        if isinstance(dk, dict):
            for x in (dk.get("personajes") or dk.get("personajes_y_cargos") or []):
                if str(x).strip():
                    personajes.add(str(x).strip())
            for x in (dk.get("templos_calles") or []):
                if str(x).strip():
                    templos.add(str(x).strip())
            for x in (dk.get("escultores_obras") or dk.get("imagineros_o_artistas") or []):
                if str(x).strip():
                    escultores.add(str(x).strip())
        fuentes.add(f"{e.get('periodico') or 'Archivo'} ({e.get('fecha_doc') or '-'}) — {e.get('archivo') or '-'}")

    p, f_reg, f_bold, f_ital = _nueva_pagina(doc)
    p.insert_text((48, 60), "APÉNDICE ARCHIVÍSTICO", fontname="LSB", fontsize=9, color=COL_ORO)
    p.insert_text((48, 84), "Índice Onomástico, Lugares y Hemerografía", fontname="LSB", fontsize=17, color=COL_BURDEOS)
    p.draw_line((48, 94), (118, 94), color=COL_BURDEOS, width=2)

    y = 114
    secciones = [
        ("ESCULTORES Y OBRAS", sorted(escultores)[:30]),
        ("TEMPLOS Y CALLES DE MURCIA", sorted(templos)[:30]),
        ("PERSONAJES DOCUMENTADOS", sorted(personajes)[:35]),
        ("HEMEROGRAFÍA Y FUENTES CONSULTADAS", sorted(fuentes)[:40]),
    ]
    for tit, lista in secciones:
        if not lista:
            continue
        if y > 720:
            p, f_reg, f_bold, f_ital = _nueva_pagina(doc)
            y = 65
        p.insert_text((48, y + 9), tit, fontname="LSB", fontsize=8.5, color=COL_ORO)
        y += 15
        txt_l = " • ".join(lista) if tit != "HEMEROGRAFÍA Y FUENTES CONSULTADAS" else "\n".join(f"• {f}" for f in lista)
        y = _dibujar_texto(p, 48, y, 498, 785, txt_l, "LSR", f_reg, 8.6, 12.2, COL_TEXTO) + 12


def _estampar_numeracion_final(doc: pymupdf.Document, pie_titulo: str) -> None:
    tot = len(doc)
    reg, bold, _ = _fonts_paths()
    for idx in range(tot):
        if idx == 0:
            continue
        p = doc[idx]
        p.insert_font(fontname="LSB_FOOT", fontfile=bold)
        p.insert_textbox(
            pymupdf.Rect(46, 792, 549, 808),
            f"{pie_titulo}  •  Página {idx + 1} de {tot}",
            fontname="LSB_FOOT", fontsize=7.5, color=COL_MUTED, align=1,
        )


def compilar_pdf_capitulo(
    cofradia_key: str,
    cofradia_nombre: str,
    paginas: list[dict],
    fotos_por_entrada: dict | None,
    out_pdf_path: str,
    recorte_bytes_map: dict | None = None,
) -> str:
    """Compila el PDF completo de un capítulo (cofradía) con portada, índice exacto, línea de tiempo y apéndice."""
    entradas = [e for e in paginas if str(e.get("estado_editorial") or "").upper() != "DESCARTADA_LIBRO"]
    entradas.sort(key=lambda e: (str(e.get("fecha_iso") or "9999-12-31"), int(e.get("orden_capitulo") or 999)))

    # Pasada 1: cuerpo de entradas + apéndice para conocer páginas exactas
    doc_body = pymupdf.open()
    pag_inicio_por_id = {}
    for idx, ent in enumerate(entradas, start=1):
        pag_inicio_por_id[ent["id_entrada"]] = len(doc_body)
        rec_b = (recorte_bytes_map or {}).get(ent["id_entrada"], b"")
        fots = (fotos_por_entrada or {}).get(ent["id_entrada"], [])
        _render_pagina_entrada(doc_body, ent, idx, len(entradas), rec_b, fots)

    doc_timeline = pymupdf.open()
    _render_linea_temporal(doc_timeline, cofradia_nombre, entradas)
    n_timeline = len(doc_timeline)

    n_toc = max(1, (len(entradas) + 23) // 24)
    offset_cuerpo = 1 + n_toc + n_timeline

    doc_final = pymupdf.open()
    # Portada (pág 1)
    p, f_reg, f_bold, f_ital = _nueva_pagina(doc_final)
    anios = [int(e["anio"]) for e in entradas if str(e.get("anio") or "").isdigit() and int(e["anio"]) > 0]
    rango_anios = f"{min(anios)} – {max(anios)}" if anios else "Archivo Histórico"
    p.insert_textbox(pymupdf.Rect(50, 145, 545, 175), "HISTORIA DE LA SEMANA SANTA DE MURCIA", fontname="LSB", fontsize=10.5, color=COL_ORO, align=1)
    p.draw_line((200, 182), (395, 182), color=COL_ORO, width=1.6)
    p.insert_textbox(pymupdf.Rect(45, 230, 550, 355), cofradia_nombre.upper(), fontname="LSB", fontsize=25, color=COL_BURDEOS, align=1)
    p.insert_textbox(pymupdf.Rect(55, 365, 540, 415), f"Edición Documental de Hemeroteca  •  {rango_anios}", fontname="LSI", fontsize=13, color=COL_MUTED, align=1)
    p.draw_line((200, 425), (395, 425), color=COL_ORO, width=1.6)
    p.draw_rect(pymupdf.Rect(95, 470, 500, 600), color=COL_MUTED, fill=COL_CREMA_BOX, width=0.8)
    ahora_s = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")
    _dibujar_texto(
        p, 115, 492, 365, 590,
        f"• Total de hitos cronológicos: {len(entradas)}\n"
        f"• Rigor de fuente cerrada: cada dato procede literalmente de los documentos originales citados.\n"
        f"• Proyecto @lascorrelativasmurcianas\n"
        f"• Compilado: {ahora_s}",
        "LSR", f_reg, 10.2, 17, COL_TEXTO,
    )

    # Índice cronológico con páginas exactas
    for t_i in range(n_toc):
        ptoc, f_r, f_b, _ = _nueva_pagina(doc_final)
        ptoc.insert_text((48, 60), "ÍNDICE CRONOLÓGICO", fontname="LSB", fontsize=9, color=COL_ORO)
        ptoc.insert_text((48, 84), cofradia_nombre[:44], fontname="LSB", fontsize=17, color=COL_BURDEOS)
        ptoc.draw_line((48, 94), (118, 94), color=COL_BURDEOS, width=2)
        yi = 114
        ptoc.draw_rect(pymupdf.Rect(44, yi, 551, yi + 19), color=None, fill=COL_BURDEOS)
        ptoc.insert_text((50, yi + 13), "Año    Fecha         Título del hito documental                                   Fuente                  Pág.", fontname="LSB", fontsize=7.6, color=COL_BLANCO)
        yi += 21
        lote = entradas[t_i * 24:(t_i + 1) * 24]
        for k_idx, ent in enumerate(lote):
            if k_idx % 2 == 1:
                ptoc.draw_rect(pymupdf.Rect(44, yi, 551, yi + 24), color=None, fill=COL_CREMA_BOX)
            pag_real = offset_cuerpo + pag_inicio_por_id[ent["id_entrada"]] + 1
            ptoc.insert_text((50, yi + 15), str(ent.get("anio") or "s/f"), fontname="LSB", fontsize=8, color=COL_BURDEOS)
            ptoc.insert_text((82, yi + 15), str(ent.get("fecha_doc") or "-")[:10], fontname="LSR", fontsize=7.8, color=COL_TEXTO)
            ptoc.insert_text((138, yi + 15), str(ent.get("titulo_pagina") or "")[:44], fontname="LSR", fontsize=7.8, color=COL_TEXTO)
            ptoc.insert_text((392, yi + 15), str(ent.get("periodico") or "-")[:22], fontname="LSR", fontsize=7.4, color=COL_MUTED)
            ptoc.insert_text((525, yi + 15), str(pag_real), fontname="LSB", fontsize=8, color=COL_BURDEOS)
            ptoc.draw_line((44, yi + 24), (551, yi + 24), color=COL_ORO, width=0.25)
            yi += 25

    doc_final.insert_pdf(doc_timeline)
    doc_final.insert_pdf(doc_body)
    _render_indice_onomastico_y_fuentes(doc_final, entradas)
    _estampar_numeracion_final(doc_final, f"Las Correlativas Murcianas • {cofradia_nombre}")

    doc_timeline.close()
    doc_body.close()
    doc_final.save(out_pdf_path, deflate=True)
    doc_final.close()
    return out_pdf_path


def compilar_tomo_global(
    capitulos_ordenados: list[tuple[str, str, list[dict]]],
    fotos_por_entrada: dict | None,
    out_pdf_path: str,
    recorte_bytes_map: dict | None = None,
) -> str:
    """Compila el Tomo Global completo del Libro de la Historia de la Semana Santa de Murcia."""
    doc_cuerpo = pymupdf.open()
    pag_cap_inicio = []
    todas_entradas = []

    for ckey, cnom, pags in capitulos_ordenados:
        activas = [e for e in pags if str(e.get("estado_editorial") or "").upper() != "DESCARTADA_LIBRO"]
        activas.sort(key=lambda e: (str(e.get("fecha_iso") or "9999-12-31"), int(e.get("orden_capitulo") or 999)))
        if not activas:
            continue
        pag_cap_inicio.append((cnom, len(activas), len(doc_cuerpo)))
        todas_entradas.extend(activas)

        # Portadilla de capítulo
        pc, _, f_b, f_i = _nueva_pagina(doc_cuerpo)
        pc.insert_textbox(pymupdf.Rect(50, 260, 545, 290), "CAPÍTULO MONOGRÁFICO", fontname="LSB", fontsize=11, color=COL_ORO, align=1)
        pc.draw_line((210, 298), (385, 298), color=COL_ORO, width=1.6)
        pc.insert_textbox(pymupdf.Rect(45, 330, 550, 440), cnom.upper(), fontname="LSB", fontsize=24, color=COL_BURDEOS, align=1)
        pc.insert_textbox(pymupdf.Rect(55, 450, 540, 490), f"{len(activas)} hitos documentales en orden cronológico", fontname="LSI", fontsize=12.5, color=COL_MUTED, align=1)

        _render_linea_temporal(doc_cuerpo, cnom, activas)
        for idx, ent in enumerate(activas, start=1):
            rec_b = (recorte_bytes_map or {}).get(ent["id_entrada"], b"")
            fots = (fotos_por_entrada or {}).get(ent["id_entrada"], [])
            _render_pagina_entrada(doc_cuerpo, ent, idx, len(activas), rec_b, fots)

    doc_final = pymupdf.open()
    p, f_reg, f_bold, f_ital = _nueva_pagina(doc_final)
    p.insert_textbox(pymupdf.Rect(50, 145, 545, 175), "LAS CORRELATIVAS MURCIANAS • OBRA HISTÓRICA", fontname="LSB", fontsize=10.5, color=COL_ORO, align=1)
    p.draw_line((195, 182), (400, 182), color=COL_ORO, width=1.6)
    p.insert_textbox(pymupdf.Rect(45, 225, 550, 355), "LIBRO DE LA HISTORIA DE LA\nSEMANA SANTA DE MURCIA", fontname="LSB", fontsize=26, color=COL_BURDEOS, align=1)
    p.insert_textbox(pymupdf.Rect(55, 365, 540, 415), "A través de la Hemeroteca y Archivos Históricos\n@lascorrelativasmurcianas", fontname="LSI", fontsize=13.5, color=COL_MUTED, align=1)
    p.draw_line((195, 425), (400, 425), color=COL_ORO, width=1.6)
    p.draw_rect(pymupdf.Rect(95, 470, 500, 595), color=COL_MUTED, fill=COL_CREMA_BOX, width=0.8)
    _dibujar_texto(
        p, 115, 492, 365, 585,
        f"• Capítulos compilados: {len(pag_cap_inicio)}\n"
        f"• Total de páginas documentales: {len(todas_entradas)}\n"
        f"• Compilado: {datetime.now(TZ_ES).strftime('%d/%m/%Y %H:%M')}",
        "LSR", f_reg, 10.5, 18, COL_TEXTO,
    )

    # Índice general del Tomo
    ptoc, _, _, _ = _nueva_pagina(doc_final)
    ptoc.insert_text((48, 60), "ÍNDICE GENERAL DE CAPÍTULOS", fontname="LSB", fontsize=9, color=COL_ORO)
    ptoc.insert_text((48, 84), "Sumario por Cofradías", fontname="LSB", fontsize=19, color=COL_BURDEOS)
    ptoc.draw_line((48, 94), (118, 94), color=COL_BURDEOS, width=2)
    yi = 118
    offset_global = 2
    for idx_c, (cnom, cnt, p_rel) in enumerate(pag_cap_inicio, start=1):
        if idx_c % 2 == 0:
            ptoc.draw_rect(pymupdf.Rect(44, yi, 551, yi + 26), color=None, fill=COL_CREMA_BOX)
        ptoc.insert_text((50, yi + 17), f"{idx_c:02d}. {cnom[:48]}", fontname="LSB", fontsize=9.5, color=COL_TEXTO)
        ptoc.insert_text((395, yi + 17), f"{cnt} hitos", fontname="LSI", fontsize=8.5, color=COL_MUTED)
        ptoc.insert_text((515, yi + 17), f"Pág. {offset_global + p_rel + 1}", fontname="LSB", fontsize=9, color=COL_BURDEOS)
        ptoc.draw_line((44, yi + 26), (551, yi + 26), color=COL_ORO, width=0.25)
        yi += 28

    doc_final.insert_pdf(doc_cuerpo)
    _render_indice_onomastico_y_fuentes(doc_final, todas_entradas)
    _estampar_numeracion_final(doc_final, "Libro de la Historia de la Semana Santa de Murcia")

    doc_cuerpo.close()
    doc_final.save(out_pdf_path, deflate=True)
    doc_final.close()
    return out_pdf_path
