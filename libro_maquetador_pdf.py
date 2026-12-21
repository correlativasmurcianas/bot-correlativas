import html
import io
import json
import os
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pymupdf
from PIL import Image, ImageDraw, ImageFont

import libro_agentes as la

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
COL_OCRE = (0.640, 0.440, 0.120)

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))


def _fonts_paths() -> tuple[str, str, str]:
    reg = FONT_REG if os.path.exists(FONT_REG) else FONT_FB
    bold = FONT_BOLD if os.path.exists(FONT_BOLD) else reg
    ital = FONT_ITAL if os.path.exists(FONT_ITAL) else reg
    return reg, bold, ital


class _FuentesCache:
    def __init__(self):
        self.reg_p, self.bold_p, self.ital_p = _fonts_paths()
        self.reg = pymupdf.Font(fontfile=self.reg_p)
        self.bold = pymupdf.Font(fontfile=self.bold_p)
        self.ital = pymupdf.Font(fontfile=self.ital_p)


def _margenes_pagina(num_pag_1based: int, perfil: str) -> tuple[float, float]:
    """Devuelve (margen_izq, margen_der) en pt; en 'final' usa márgenes espejo para encuadernación."""
    if perfil == "final":
        # Pág impar (recto / derecha): lomo a la izquierda (más ancho)
        return (56.0, 40.0) if (num_pag_1based % 2 == 1) else (40.0, 56.0)
    return 46.0, 46.0


def _nueva_pagina(doc: pymupdf.Document, fc: _FuentesCache) -> pymupdf.Page:
    p = doc.new_page(width=595, height=842)
    p.draw_rect(p.rect, color=None, fill=COL_CREMA)
    p.draw_rect(pymupdf.Rect(24, 24, 571, 818), color=COL_BURDEOS, width=1.6)
    p.draw_rect(pymupdf.Rect(29, 29, 566, 813), color=COL_ORO, width=0.6)
    p.insert_font(fontname="LSR", fontfile=fc.reg_p)
    p.insert_font(fontname="LSB", fontfile=fc.bold_p)
    p.insert_font(fontname="LSI", fontfile=fc.ital_p)
    return p


def _partir_palabra_larga(word: str, fobj: pymupdf.Font, size: float, max_w: float) -> list[str]:
    if fobj.text_length(word, fontsize=size) <= max_w:
        return [word]
    chunks, buf = [], ""
    for ch in word:
        cand = buf + ch
        if fobj.text_length(cand, fontsize=size) > max_w and buf:
            chunks.append(buf)
            buf = ch
        else:
            buf = cand
    if buf:
        chunks.append(buf)
    return chunks


def _envolver(texto: str, fobj: pymupdf.Font, size: float, max_w: float) -> list[str]:
    lineas = []
    for par in str(texto or "").split("\n"):
        par = par.strip()
        if not par:
            lineas.append("")
            continue
        act = ""
        for w in par.split():
            for piece in _partir_palabra_larga(w, fobj, size, max_w):
                cand = f"{act} {piece}" if act else piece
                if fobj.text_length(cand, fontsize=size) > max_w and act:
                    lineas.append(act)
                    act = piece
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


def _dibujar_texto_flujo_recorte(
    page,
    x_left: float,
    y_ini: float,
    w_estrecho: float,
    w_completo: float,
    y_fin_recorte: float,
    y_max: float,
    texto: str,
    fname: str,
    fobj: pymupdf.Font,
    size: float,
    leading: float,
) -> tuple[float, str]:
    """Dibuja texto estrecho junto al recorte y se expande a ancho completo debajo; devuelve (y_fin, texto_restante)."""
    parrafos = [p.strip() for p in str(texto or "").split("\n")]
    palabras_cola = []
    for idx_p, par in enumerate(parrafos):
        if par:
            palabras_cola.extend(par.split())
        if idx_p < len(parrafos) - 1:
            palabras_cola.append("\n")

    cur = y_ini
    i = 0
    while i < len(palabras_cola) and cur + size <= y_max:
        w_act = w_estrecho if (w_estrecho < w_completo and cur < y_fin_recorte) else w_completo
        linea = ""
        salto = False
        while i < len(palabras_cola):
            tok = palabras_cola[i]
            if tok == "\n":
                i += 1
                salto = True
                break
            cand = f"{linea} {tok}" if linea else tok
            if fobj.text_length(cand, fontsize=size) <= w_act:
                linea = cand
                i += 1
            elif not linea:
                trozos = _partir_palabra_larga(tok, fobj, size, w_act)
                linea = trozos[0]
                if len(trozos) > 1:
                    palabras_cola[i] = "".join(trozos[1:])
                else:
                    i += 1
                break
            else:
                break
        if linea:
            page.insert_text((x_left, cur + size), linea, fontname=fname, fontsize=size, color=COL_TEXTO)
        cur += leading * (0.55 if salto and not linea else 1.0)

    restante = ""
    if i < len(palabras_cola):
        restante = " ".join(palabras_cola[i:]).replace(" \n ", "\n").strip()
    return cur, restante


def _truncar_a_ancho(texto: str, fobj: pymupdf.Font, size: float, max_w: float) -> str:
    s = str(texto or "").strip()
    if fobj.text_length(s, fontsize=size) <= max_w:
        return s
    while s and fobj.text_length(s + "…", fontsize=size) > max_w:
        s = s[:-1]
    return (s.rstrip() + "…") if s else ""


def _generar_qr_png(url: str) -> bytes:
    if qrcode is None or not url or not url.startswith("http"):
        return b""
    try:
        qr = qrcode.QRCode(box_size=3, border=1)
        qr.add_data(url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#2A2421", back_color="#F4EFE6")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        return b""


def _normalizar_foto_item(item) -> tuple[bytes, str]:
    """Acepta bytes crudos o dict {'bytes': ..., 'pie': ...}."""
    if isinstance(item, dict):
        return item.get("bytes") or b"", str(item.get("pie") or "").strip()
    return (item if isinstance(item, (bytes, bytearray)) else b""), ""


def _render_pie_cita(p, ent: dict, fc: _FuentesCache, m_izq: float, m_der: float) -> None:
    y_pie = 720
    x_fin = 595 - m_der
    p.draw_line((m_izq, y_pie), (x_fin, y_pie), color=COL_MUTED, width=0.8)
    url_orig = str(ent.get("original_drive_url") or "").strip()
    qr_b = _generar_qr_png(url_orig)
    w_total = x_fin - m_izq
    w_pie = (w_total - 66) if qr_b else w_total
    if qr_b:
        try:
            p.insert_image(pymupdf.Rect(x_fin - 56, y_pie + 6, x_fin, y_pie + 62), stream=qr_b)
        except Exception:
            pass
    paralelas = ent.get("fuentes_paralelas") or []
    txt_par = ""
    if paralelas:
        txt_par = "\nFuente paralela: " + ", ".join(f"{fp.get('periodico', '-')} ({fp.get('fecha_doc', '-')})" for fp in paralelas[:2])
    pie_txt = (
        f"Fuente documental: {ent.get('periodico') or '-'}  |  Fecha: {ent.get('fecha_doc') or '-'}\n"
        f"Archivo: {ent.get('archivo') or '-'}  |  Ubicación en plana: {ent.get('ubicacion_plana') or '-'}{txt_par}"
    )
    y_lnk = _dibujar_texto(p, m_izq, y_pie + 5, w_pie, 774, pie_txt, "LSR", fc.reg, 7.9, 11.2, COL_MUTED)
    if url_orig.startswith("http"):
        lbl = _truncar_a_ancho(f"Documento original: {url_orig}", fc.bold, 7.4, w_pie)
        p.insert_text((m_izq, min(784, y_lnk + 9)), lbl, fontname="LSB", fontsize=7.4, color=COL_BURDEOS)
        p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(m_izq, min(775, y_lnk), m_izq + w_pie, min(788, y_lnk + 13)), "uri": url_orig})


def _render_cabecera_entrada(p, ent: dict, idx_en_cap: int, total_en_cap: int, fc: _FuentesCache, m_izq: float, m_der: float, perfil: str, es_cont: bool) -> None:
    x_fin = 595 - m_der
    anio_txt = str(ent.get("anio") or "s/f")
    suf = "  •  (CONTINUACIÓN)" if es_cont else ""
    tit_top = _truncar_a_ancho(f"{ent['cofradia_nombre'].upper()}  •  {anio_txt}  •  HITO {idx_en_cap}/{total_en_cap}{suf}", fc.bold, 7.8, x_fin - m_izq - 76)
    p.insert_text((m_izq, 54), tit_top, fontname="LSB", fontsize=7.8, color=COL_MUTED)

    if perfil != "final":
        est = str(ent.get("estado_editorial") or "BORRADOR").upper()
        if est == "APROBADA":
            col_b, lbl_b = COL_VERDE, "APROBADA"
        elif est == "REVISAR_PERTENENCIA":
            col_b, lbl_b = COL_BURDEOS, "REVISAR"
        else:
            col_b, lbl_b = COL_OCRE, "BORRADOR"
        p.draw_rect(pymupdf.Rect(x_fin - 63, 43, x_fin, 58), color=None, fill=col_b)
        p.insert_textbox(pymupdf.Rect(x_fin - 63, 44, x_fin, 58), lbl_b, fontname="LSB", fontsize=6.8, color=COL_BLANCO, align=1)
    p.draw_line((m_izq, 63), (x_fin, 63), color=COL_MUTED, width=0.8)


def _render_bloque_fotos(p, fotos_items: list, x_ini: float, y: float, w_total: float, y_max: float, fc: _FuentesCache) -> float:
    """Dibuja hasta 3 fotos con pie de foto histórico bajo cada marco."""
    n = min(3, len(fotos_items))
    if n <= 0:
        return y
    gap = 12
    fw = (w_total - gap * (n - 1)) / n
    pie_h = 22
    fh = min(112, y_max - y - pie_h)
    if fh < 56:
        return y
    for fi in range(n):
        fb, pie_txt = _normalizar_foto_item(fotos_items[fi])
        fx = x_ini + fi * (fw + gap)
        p.draw_rect(pymupdf.Rect(fx, y, fx + fw, y + fh), color=COL_ORO, fill=COL_CREMA_BOX, width=0.8)
        if fb:
            try:
                p.insert_image(pymupdf.Rect(fx + 3, y + 3, fx + fw - 3, y + fh - 3), stream=fb, keep_proportion=True)
            except Exception:
                pass
        if pie_txt:
            _dibujar_texto(p, fx + 2, y + fh + 2, fw - 4, y + fh + pie_h + 2, pie_txt, "LSI", fc.ital, 6.8, 9.2, COL_MUTED)
    return y + fh + (pie_h if any(_normalizar_foto_item(it)[1] for it in fotos_items[:n]) else 4) + 8


def _render_pagina_entrada(
    doc: pymupdf.Document,
    ent: dict,
    idx_en_cap: int,
    total_en_cap: int,
    recorte_b: bytes,
    fotos_ent: list,
    fc: _FuentesCache,
    perfil: str = "borrador",
    qa_stats: dict | None = None,
) -> int:
    """Renderiza una entrada cronológica SIN truncar texto, citas ni fotos (con continuación automática)."""
    fotos_norm = [_normalizar_foto_item(f) for f in (fotos_ent or [])]
    fotos_norm = [(b, pie) for b, pie in fotos_norm if b]

    p = _nueva_pagina(doc, fc)
    m_izq, m_der = _margenes_pagina(len(doc), perfil)
    w_total = 595 - m_izq - m_der
    x_fin = 595 - m_der
    _render_cabecera_entrada(p, ent, idx_en_cap, total_en_cap, fc, m_izq, m_der, perfil, False)

    titulo = ent.get("titulo_pagina") or ent["cofradia_nombre"]
    y = _dibujar_texto(p, m_izq, 71, w_total, 134, titulo, "LSB", fc.bold, 15.6, 19.6, COL_BURDEOS)
    p.draw_line((m_izq, y + 3), (m_izq + 58, y + 3), color=COL_BURDEOS, width=2)
    y += 14

    citas = [str(c) for c in (ent.get("citas_literales") or [])[:4] if str(c).strip()]
    texto = str(ent.get("texto_libro") or "").strip()

    # Escala suave de tipografía solo si el texto es largo (10.3 -> 9.6 -> 9.1)
    n_pal = len(texto.split())
    if n_pal > 280:
        f_sz, lead = 9.1, 13.0
    elif n_pal > 210:
        f_sz, lead = 9.6, 13.9
    else:
        f_sz, lead = 10.3, 15.0

    y_max_cuerpo = 702
    if recorte_b:
        w_rec = 172
        h_rec = 228
        p.draw_rect(pymupdf.Rect(x_fin - w_rec, y, x_fin, y + h_rec), color=COL_MUTED, fill=COL_CREMA_BOX, width=0.8)
        try:
            p.insert_image(pymupdf.Rect(x_fin - w_rec + 4, y + 4, x_fin - 4, y + h_rec - 15), stream=recorte_b, keep_proportion=True)
        except Exception:
            pass
        p.insert_textbox(pymupdf.Rect(x_fin - w_rec + 4, y + h_rec - 15, x_fin - 4, y + h_rec - 1), "Documento original", fontname="LSI", fontsize=7.0, color=COL_MUTED, align=1)
        y_txt, restante = _dibujar_texto_flujo_recorte(
            p, m_izq, y, w_total - w_rec - 14, w_total, y + h_rec + 10, y_max_cuerpo, texto, "LSR", fc.reg, f_sz, lead,
        )
        y = max(y_txt, y + h_rec + 12) + 8
    else:
        y_txt, restante = _dibujar_texto_flujo_recorte(
            p, m_izq, y, w_total, w_total, 0, y_max_cuerpo, texto, "LSR", fc.reg, min(10.6, f_sz + 0.3), lead + 0.6,
        )
        y = y_txt + 10

    _render_pie_cita(p, ent, fc, m_izq, m_der)

    # Continuación automática si el texto superó la página 1
    seguridad = 0
    while restante and seguridad < 5:
        seguridad += 1
        if qa_stats is not None:
            qa_stats["continuaciones"] = qa_stats.get("continuaciones", 0) + 1
        p = _nueva_pagina(doc, fc)
        m_izq, m_der = _margenes_pagina(len(doc), perfil)
        w_total = 595 - m_izq - m_der
        _render_cabecera_entrada(p, ent, idx_en_cap, total_en_cap, fc, m_izq, m_der, perfil, True)
        y, restante = _dibujar_texto_flujo_recorte(
            p, m_izq, 76, w_total, w_total, 0, y_max_cuerpo, restante, "LSR", fc.reg, f_sz, lead,
        )
        y += 10
        _render_pie_cita(p, ent, fc, m_izq, m_der)

    # Citas literales (en la página actual o en nueva si no caben)
    if citas:
        c_txt = "\n".join(citas)
        n_c = len(_envolver(c_txt, fc.ital, 9.2, w_total - 24))
        alto_c = max(36, n_c * 13.0 + 16)
        if y + alto_c > 698:
            if qa_stats is not None:
                qa_stats["continuaciones"] = qa_stats.get("continuaciones", 0) + 1
            p = _nueva_pagina(doc, fc)
            m_izq, m_der = _margenes_pagina(len(doc), perfil)
            w_total = 595 - m_izq - m_der
            _render_cabecera_entrada(p, ent, idx_en_cap, total_en_cap, fc, m_izq, m_der, perfil, True)
            y = 78
            _render_pie_cita(p, ent, fc, m_izq, m_der)
        alto_c = min(alto_c, 698 - y)
        p.draw_rect(pymupdf.Rect(m_izq, y, m_izq + w_total, y + alto_c), color=None, fill=COL_CREMA_BOX)
        p.draw_rect(pymupdf.Rect(m_izq, y, m_izq + 4, y + alto_c), color=None, fill=COL_BURDEOS)
        _dibujar_texto(p, m_izq + 12, y + 6, w_total - 20, y + alto_c - 4, c_txt, "LSI", fc.ital, 9.2, 13.0, COL_TEXTO)
        y += alto_c + 10

    # Notas del Juez visibles SOLO en modo borrador si hay observación/alerta
    if perfil != "final" and str(ent.get("dictamen_juez") or "").upper() in ("OBSERVACIONES", "ALERTA"):
        nj = str(ent.get("notas_juez") or "").strip()
        if nj and y + 26 < 698:
            alto_n = min(38, len(_envolver(nj, fc.reg, 7.6, w_total - 16)) * 10.2 + 8)
            p.draw_rect(pymupdf.Rect(m_izq, y, m_izq + w_total, y + alto_n), color=COL_OCRE, fill=(0.98, 0.95, 0.88), width=0.5)
            _dibujar_texto(p, m_izq + 8, y + 3, w_total - 16, y + alto_n - 2, f"Nota del Juez ({ent.get('dictamen_juez')}): {nj}", "LSR", fc.reg, 7.4, 9.8, COL_MUTED)
            y += alto_n + 8

    # Fotos validadas (hasta 3 en esta página; el resto en galería contigua de 2 columnas)
    if fotos_norm:
        espacio_disp = 708 - y
        if espacio_disp >= 82:
            y = _render_bloque_fotos(p, fotos_norm[:3], m_izq, y, w_total, 706, fc)
            resto_fotos = fotos_norm[3:]
        else:
            resto_fotos = fotos_norm

        if resto_fotos:
            p = _nueva_pagina(doc, fc)
            m_izq, m_der = _margenes_pagina(len(doc), perfil)
            w_total = 595 - m_izq - m_der
            _render_cabecera_entrada(p, ent, idx_en_cap, total_en_cap, fc, m_izq, m_der, perfil, True)
            p.insert_text((m_izq, 82), "GALERÍA FOTOGRÁFICA HISTÓRICA", fontname="LSB", fontsize=9.0, color=COL_ORO)
            yf = 96
            col_w = (w_total - 16) / 2
            img_h = 175
            for gi, (fb, pie_txt) in enumerate(resto_fotos):
                col = gi % 2
                if gi > 0 and col == 0:
                    yf += img_h + 34
                if yf + img_h + 24 > 708:
                    p = _nueva_pagina(doc, fc)
                    m_izq, m_der = _margenes_pagina(len(doc), perfil)
                    w_total = 595 - m_izq - m_der
                    _render_cabecera_entrada(p, ent, idx_en_cap, total_en_cap, fc, m_izq, m_der, perfil, True)
                    yf = 82
                    col_w = (w_total - 16) / 2
                gx = m_izq + col * (col_w + 16)
                p.draw_rect(pymupdf.Rect(gx, yf, gx + col_w, yf + img_h), color=COL_ORO, fill=COL_CREMA_BOX, width=0.8)
                try:
                    p.insert_image(pymupdf.Rect(gx + 3, yf + 3, gx + col_w - 3, yf + img_h - 3), stream=fb, keep_proportion=True)
                except Exception:
                    pass
                if pie_txt:
                    _dibujar_texto(p, gx + 2, yf + img_h + 4, col_w - 4, yf + img_h + 28, pie_txt, "LSI", fc.ital, 7.6, 10.0, COL_MUTED)
            _render_pie_cita(p, ent, fc, m_izq, m_der)

    return 1


def _render_linea_temporal(doc: pymupdf.Document, titulo_cap: str, entradas: list[dict], fc: _FuentesCache) -> None:
    if not entradas:
        return
    p = _nueva_pagina(doc, fc)
    p.insert_text((48, 60), "LÍNEA DE TIEMPO CRONOLÓGICA (MÁS ANTIGUO → MÁS MODERNO)", fontname="LSB", fontsize=8.5, color=COL_ORO)
    p.insert_text((48, 84), _truncar_a_ancho(titulo_cap, fc.bold, 17, 495), fontname="LSB", fontsize=17, color=COL_BURDEOS)
    p.draw_line((48, 94), (118, 94), color=COL_BURDEOS, width=2)

    eje_x = 92
    y_ini = 122
    y_cur = y_ini
    nodos = []

    def cerrar_eje(page, yi, yf, pts):
        if len(pts) >= 2:
            page.draw_line((eje_x, yi + 6), (eje_x, yf), color=COL_ORO, width=2)
        for ny in pts:
            page.draw_circle(pymupdf.Point(eje_x, ny), 4.5, color=COL_BURDEOS, fill=COL_CREMA, width=1.6)
            page.draw_circle(pymupdf.Point(eje_x, ny), 2.1, color=None, fill=COL_BURDEOS)

    for e in entradas:
        if y_cur > 752:
            cerrar_eje(p, y_ini, nodos[-1] if nodos else y_ini, nodos)
            p = _nueva_pagina(doc, fc)
            p.insert_text((48, 60), "LÍNEA DE TIEMPO CRONOLÓGICA (CONT.)", fontname="LSB", fontsize=8.5, color=COL_ORO)
            y_ini = 92
            y_cur = y_ini
            nodos = []

        anio_s = str(e.get("anio") or "s/f")
        nodos.append(y_cur + 6)
        p.insert_text((44, y_cur + 10), anio_s, fontname="LSB", fontsize=9.0, color=COL_BURDEOS)
        p.insert_text((108, y_cur + 9), _truncar_a_ancho(str(e.get("titulo_pagina") or ""), fc.bold, 9.2, 435), fontname="LSB", fontsize=9.2, color=COL_TEXTO)
        p.insert_text((108, y_cur + 21), _truncar_a_ancho(f"{e.get('fecha_doc') or '-'}  •  {e.get('periodico') or '-'}", fc.ital, 7.9, 435), fontname="LSI", fontsize=7.9, color=COL_MUTED)
        y_cur += 32

    if nodos:
        cerrar_eje(p, y_ini, nodos[-1], nodos)


def _generar_grafico_decadas_png(entradas: list[dict]) -> bytes:
    """Genera gráfico de barras de densidad documental por década usando Pillow (sin matplotlib)."""
    conteo = {}
    for e in entradas:
        a = int(e.get("anio") or 0) if str(e.get("anio") or "").isdigit() else 0
        if 1500 <= a <= 2030:
            dec = (a // 10) * 10
            conteo[dec] = conteo.get(dec, 0) + 1
    if len(conteo) < 2:
        return b""

    decs = sorted(conteo.keys())
    max_v = max(conteo.values())
    w, h = 1100, 420
    img = Image.new("RGB", (w, h), (236, 228, 214))
    draw = ImageDraw.Draw(img)
    reg_p, bold_p, _ = _fonts_paths()
    try:
        f_tit = ImageFont.truetype(bold_p, 26)
        f_lbl = ImageFont.truetype(reg_p, 17)
        f_num = ImageFont.truetype(bold_p, 16)
    except Exception:
        f_tit = f_lbl = f_num = ImageFont.load_default()

    draw.rectangle([2, 2, w - 3, h - 3], outline=(106, 27, 26), width=3)
    draw.text((38, 22), "DISTRIBUCIÓN CRONOLÓGICA DEL ARCHIVO POR DÉCADA", fill=(106, 27, 26), font=f_tit)

    x0, y_base, plot_w, plot_h = 54, 348, w - 108, 240
    draw.line([(x0, y_base), (x0 + plot_w, y_base)], fill=(90, 74, 66), width=2)
    step = plot_w / len(decs)
    bw = max(14, min(58, int(step * 0.68)))

    for i, d in enumerate(decs):
        val = conteo[d]
        bh = max(6, int((val / max_v) * plot_h))
        bx = int(x0 + i * step + (step - bw) / 2)
        by = y_base - bh
        draw.rectangle([bx, by, bx + bw, y_base - 1], fill=(106, 27, 26), outline=(181, 141, 61), width=2)
        draw.text((bx + bw // 2 - 6, by - 22), str(val), fill=(42, 36, 33), font=f_num)
        lbl = f"{d}s"
        draw.text((bx + max(0, (bw - 42) // 2), y_base + 10), lbl, fill=(90, 74, 66), font=f_lbl)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _render_indice_onomastico_y_fuentes(
    doc: pymupdf.Document,
    entradas: list[dict],
    pag_real_por_id: dict[str, int],
    fc: _FuentesCache,
) -> None:
    """Índice onomástico y hemerográfico CON números de página exactos y paginación ilimitada."""
    def agregar(mapa: dict, clave: str, pag: int):
        c = str(clave or "").strip()
        if not c or len(c) < 2:
            return
        mapa.setdefault(c, set()).add(pag)

    escultores, templos, personajes, fuentes = {}, {}, {}, []
    for e in entradas:
        pag = pag_real_por_id.get(e["id_entrada"], 0)
        dk = e.get("datos_clave") or {}
        if isinstance(dk, dict) and pag > 0:
            for x in (dk.get("escultores_obras") or dk.get("imagineros_o_artistas") or []):
                agregar(escultores, x, pag)
            for x in (dk.get("templos_calles") or []):
                agregar(templos, x, pag)
            for x in (dk.get("personajes") or dk.get("personajes_y_cargos") or []):
                agregar(personajes, x, pag)
        fuentes.append(f"• [{e.get('anio') or 's/f'}] {e.get('periodico') or 'Archivo'} ({e.get('fecha_doc') or '-'}) — {e.get('archivo') or '-'} (pág. {pag or '-'})")

    def fmt_mapa(m: dict) -> list[str]:
        return [f"{k} (pág. {', '.join(str(n) for n in sorted(m[k])[:8])})" for k in sorted(m.keys(), key=la.limpiar_texto)]

    secciones = [
        ("ESCULTORES, IMAGINEROS Y OBRAS", fmt_mapa(escultores)),
        ("TEMPLOS, CAPILLAS Y CALLES DE MURCIA", fmt_mapa(templos)),
        ("PERSONAJES DOCUMENTADOS", fmt_mapa(personajes)),
        ("HEMEROGRAFÍA Y FUENTES CONSULTADAS (ORDEN CRONOLÓGICO)", fuentes),
    ]
    if not any(lst for _, lst in secciones):
        return

    p = _nueva_pagina(doc, fc)
    p.insert_text((48, 60), "APÉNDICE ARCHIVÍSTICO", fontname="LSB", fontsize=9, color=COL_ORO)
    p.insert_text((48, 84), "Índice Onomástico, Lugares y Hemerografía", fontname="LSB", fontsize=17, color=COL_BURDEOS)
    p.draw_line((48, 94), (118, 94), color=COL_BURDEOS, width=2)
    y = 114

    for tit, lista in secciones:
        if not lista:
            continue
        if y > 740:
            p = _nueva_pagina(doc, fc)
            p.insert_text((48, 60), "APÉNDICE ARCHIVÍSTICO (CONT.)", fontname="LSB", fontsize=9, color=COL_ORO)
            y = 82
        p.insert_text((48, y + 9), tit, fontname="LSB", fontsize=8.4, color=COL_ORO)
        y += 16
        for item in lista:
            lin_env = _envolver(item, fc.reg, 8.2, 496)
            for lin in lin_env:
                if y > 772:
                    p = _nueva_pagina(doc, fc)
                    p.insert_text((48, 60), f"{tit} (CONT.)", fontname="LSB", fontsize=8.2, color=COL_ORO)
                    y = 82
                p.insert_text((48, y + 8), lin, fontname="LSR", fontsize=8.2, color=COL_TEXTO)
                y += 11.2
        y += 10


def _render_glosario_murciano(doc: pymupdf.Document, entradas: list[dict], fc: _FuentesCache) -> None:
    """Añade glosario dinámico con SOLO los términos nazarenos murcianos presentes en el texto."""
    corpus = la.limpiar_texto(" ".join(str(e.get("texto_libro") or "") for e in entradas))
    usados = [item for item in la.GLOSARIO_MURCIANO if la.limpiar_texto(item[0]) in corpus]
    if len(usados) < 2:
        return
    p = _nueva_pagina(doc, fc)
    p.insert_text((48, 60), "LÉXICO PROPIO DE MURCIA CAPITAL", fontname="LSB", fontsize=9, color=COL_ORO)
    p.insert_text((48, 84), "Glosario de Términos Nazarenos", fontname="LSB", fontsize=17, color=COL_BURDEOS)
    p.draw_line((48, 94), (118, 94), color=COL_BURDEOS, width=2)
    y = 118
    for _, termino, defn in usados:
        if y > 735:
            p = _nueva_pagina(doc, fc)
            y = 78
        p.insert_text((48, y + 10), termino, fontname="LSB", fontsize=9.8, color=COL_BURDEOS)
        y = _dibujar_texto(p, 48, y + 14, 496, 775, defn, "LSR", fc.reg, 9.0, 13.0, COL_TEXTO) + 10


def _estampar_numeracion_final(doc: pymupdf.Document, pie_titulo: str) -> None:
    tot = len(doc)
    for idx in range(1, tot):
        p = doc[idx]
        p.insert_textbox(
            pymupdf.Rect(46, 792, 549, 808),
            f"{pie_titulo}  •  Página {idx + 1} de {tot}",
            fontname="LSB", fontsize=7.5, color=COL_MUTED, align=1,
        )


def _ejecutar_qa_entradas(entradas: list[dict], qa_stats: dict) -> dict:
    alertas_lex = []
    for e in entradas:
        h = la.auditar_lexico_prohibido(e.get("texto_libro") or "")
        if h:
            alertas_lex.append(f"{e.get('id_entrada')}: {','.join(h)}")
    qa_stats["lexico_alertas"] = alertas_lex
    qa_stats["entradas_renderizadas"] = len(entradas)
    return qa_stats


def compilar_pdf_capitulo(
    cofradia_key: str,
    cofradia_nombre: str,
    paginas: list[dict],
    fotos_por_entrada: dict | None,
    out_pdf_path: str,
    recorte_bytes_map: dict | None = None,
    perfil: str = "borrador",
) -> dict:
    """Compila capítulo cronológico (más antiguo → más moderno) y devuelve dict de QA."""
    fc = _FuentesCache()
    qa_stats = {"continuaciones": 0}
    activas = [e for e in paginas if str(e.get("estado_editorial") or "").upper() != "DESCARTADA_LIBRO"]
    if perfil == "final":
        solo_ap = [e for e in activas if str(e.get("estado_editorial") or "").upper() == "APROBADA"]
        if solo_ap:
            activas = solo_ap
    activas.sort(key=la.clave_orden_cronologico)

    doc_body = pymupdf.open()
    pag_rel_por_id = {}
    for idx, ent in enumerate(activas, start=1):
        pag_rel_por_id[ent["id_entrada"]] = len(doc_body)
        rec_b = (recorte_bytes_map or {}).get(ent["id_entrada"], b"")
        fots = (fotos_por_entrada or {}).get(ent["id_entrada"], [])
        _render_pagina_entrada(doc_body, ent, idx, len(activas), rec_b, fots, fc, perfil=perfil, qa_stats=qa_stats)

    doc_timeline = pymupdf.open()
    _render_linea_temporal(doc_timeline, cofradia_nombre, activas, fc)
    n_timeline = len(doc_timeline)

    n_toc = max(1, (len(activas) + 23) // 24)
    offset_cuerpo = 1 + n_toc + n_timeline
    pag_real_por_id = {eid: offset_cuerpo + rel + 1 for eid, rel in pag_rel_por_id.items()}

    doc_final = pymupdf.open()
    p = _nueva_pagina(doc_final, fc)
    anios = [int(e["anio"]) for e in activas if str(e.get("anio") or "").isdigit() and int(e["anio"]) > 0]
    rango_anios = f"{min(anios)} – {max(anios)}" if anios else "Archivo Histórico"
    sub_ed = "Edición Final Aprobada" if perfil == "final" else "Edición Documental de Revisión"
    p.insert_textbox(pymupdf.Rect(50, 145, 545, 175), "HISTORIA DE LA SEMANA SANTA DE MURCIA", fontname="LSB", fontsize=10.5, color=COL_ORO, align=1)
    p.draw_line((200, 182), (395, 182), color=COL_ORO, width=1.6)
    p.insert_textbox(pymupdf.Rect(45, 228, 550, 355), cofradia_nombre.upper(), fontname="LSB", fontsize=24, color=COL_BURDEOS, align=1)
    p.insert_textbox(pymupdf.Rect(55, 365, 540, 415), f"{sub_ed}  •  {rango_anios}", fontname="LSI", fontsize=12.5, color=COL_MUTED, align=1)
    p.draw_line((200, 425), (395, 425), color=COL_ORO, width=1.6)
    p.draw_rect(pymupdf.Rect(95, 470, 500, 600), color=COL_MUTED, fill=COL_CREMA_BOX, width=0.8)
    _dibujar_texto(
        p, 115, 492, 365, 590,
        f"• Hitos cronológicos (antiguo → moderno): {len(activas)}\n"
        f"• Fuente cerrada: cada dato procede literalmente de documentos originales.\n"
        f"• Proyecto @lascorrelativasmurcianas\n"
        f"• Compilado: {datetime.now(TZ_ES).strftime('%d/%m/%Y %H:%M')}",
        "LSR", fc.reg, 10.2, 17, COL_TEXTO,
    )

    for t_i in range(n_toc):
        ptoc = _nueva_pagina(doc_final, fc)
        ptoc.insert_text((48, 60), "ÍNDICE CRONOLÓGICO (MÁS ANTIGUO → MÁS MODERNO)", fontname="LSB", fontsize=8.5, color=COL_ORO)
        ptoc.insert_text((48, 84), _truncar_a_ancho(cofradia_nombre, fc.bold, 17, 495), fontname="LSB", fontsize=17, color=COL_BURDEOS)
        ptoc.draw_line((48, 94), (118, 94), color=COL_BURDEOS, width=2)
        yi = 114
        ptoc.draw_rect(pymupdf.Rect(44, yi, 551, yi + 19), color=None, fill=COL_BURDEOS)
        ptoc.insert_text((50, yi + 13), "Año    Fecha       Título del hito documental                                   Fuente                Pág.", fontname="LSB", fontsize=7.5, color=COL_BLANCO)
        yi += 21
        for k_idx, ent in enumerate(activas[t_i * 24:(t_i + 1) * 24]):
            if k_idx % 2 == 1:
                ptoc.draw_rect(pymupdf.Rect(44, yi, 551, yi + 24), color=None, fill=COL_CREMA_BOX)
            ptoc.insert_text((50, yi + 15), str(ent.get("anio") or "s/f"), fontname="LSB", fontsize=8, color=COL_BURDEOS)
            ptoc.insert_text((82, yi + 15), _truncar_a_ancho(str(ent.get("fecha_doc") or "-"), fc.reg, 7.6, 52), fontname="LSR", fontsize=7.6, color=COL_TEXTO)
            ptoc.insert_text((138, yi + 15), _truncar_a_ancho(str(ent.get("titulo_pagina") or ""), fc.reg, 7.8, 246), fontname="LSR", fontsize=7.8, color=COL_TEXTO)
            ptoc.insert_text((390, yi + 15), _truncar_a_ancho(str(ent.get("periodico") or "-"), fc.reg, 7.3, 126), fontname="LSR", fontsize=7.3, color=COL_MUTED)
            ptoc.insert_text((525, yi + 15), str(pag_real_por_id[ent["id_entrada"]]), fontname="LSB", fontsize=8, color=COL_BURDEOS)
            ptoc.draw_line((44, yi + 24), (551, yi + 24), color=COL_ORO, width=0.25)
            yi += 25

    doc_final.insert_pdf(doc_timeline)
    doc_final.insert_pdf(doc_body)
    _render_indice_onomastico_y_fuentes(doc_final, activas, pag_real_por_id, fc)
    _render_glosario_murciano(doc_final, activas, fc)
    _estampar_numeracion_final(doc_final, f"Las Correlativas Murcianas • {cofradia_nombre}")

    total_pags = len(doc_final)
    doc_timeline.close()
    doc_body.close()
    doc_final.save(out_pdf_path, deflate=True)
    doc_final.close()

    qa = _ejecutar_qa_entradas(activas, qa_stats)
    qa["paginas_totales"] = total_pags
    return qa


def compilar_tomo_global(
    capitulos_ordenados: list[tuple[str, str, list[dict]]],
    fotos_por_entrada: dict | None,
    out_pdf_path: str,
    recorte_bytes_map: dict | None = None,
    perfil: str = "borrador",
) -> dict:
    """Compila el Tomo Global completo con sumario dinámico, gráfico de décadas, índice con páginas y glosario."""
    fc = _FuentesCache()
    qa_stats = {"continuaciones": 0}
    doc_cuerpo = pymupdf.open()
    pag_cap_inicio = []
    pag_rel_por_id = {}
    todas_entradas = []

    for ckey, cnom, pags in capitulos_ordenados:
        activas = [e for e in pags if str(e.get("estado_editorial") or "").upper() != "DESCARTADA_LIBRO"]
        if perfil == "final":
            solo_ap = [e for e in activas if str(e.get("estado_editorial") or "").upper() == "APROBADA"]
            if solo_ap:
                activas = solo_ap
        activas.sort(key=la.clave_orden_cronologico)
        if not activas:
            continue

        pag_cap_inicio.append((cnom, len(activas), len(doc_cuerpo)))
        todas_entradas.extend(activas)

        pc = _nueva_pagina(doc_cuerpo, fc)
        pc.insert_textbox(pymupdf.Rect(50, 260, 545, 290), "CAPÍTULO MONOGRÁFICO", fontname="LSB", fontsize=11, color=COL_ORO, align=1)
        pc.draw_line((210, 298), (385, 298), color=COL_ORO, width=1.6)
        pc.insert_textbox(pymupdf.Rect(45, 330, 550, 440), cnom.upper(), fontname="LSB", fontsize=23, color=COL_BURDEOS, align=1)
        pc.insert_textbox(pymupdf.Rect(55, 450, 540, 490), f"{len(activas)} hitos documentales en orden cronológico", fontname="LSI", fontsize=12.5, color=COL_MUTED, align=1)

        _render_linea_temporal(doc_cuerpo, cnom, activas, fc)
        for idx, ent in enumerate(activas, start=1):
            pag_rel_por_id[ent["id_entrada"]] = len(doc_cuerpo)
            rec_b = (recorte_bytes_map or {}).get(ent["id_entrada"], b"")
            fots = (fotos_por_entrada or {}).get(ent["id_entrada"], [])
            _render_pagina_entrada(doc_cuerpo, ent, idx, len(activas), rec_b, fots, fc, perfil=perfil, qa_stats=qa_stats)

    chart_b = _generar_grafico_decadas_png(todas_entradas)
    n_toc = max(1, (len(pag_cap_inicio) + 21) // 22)
    n_chart = 1 if chart_b else 0
    offset_global = 1 + n_toc + n_chart
    pag_real_por_id = {eid: offset_global + rel + 1 for eid, rel in pag_rel_por_id.items()}

    doc_final = pymupdf.open()
    p = _nueva_pagina(doc_final, fc)
    sub_ed = "Edición Definitiva de Imprenta" if perfil == "final" else "A través de la Hemeroteca y Archivos Históricos"
    p.insert_textbox(pymupdf.Rect(50, 145, 545, 175), "LAS CORRELATIVAS MURCIANAS • OBRA HISTÓRICA", fontname="LSB", fontsize=10.5, color=COL_ORO, align=1)
    p.draw_line((195, 182), (400, 182), color=COL_ORO, width=1.6)
    p.insert_textbox(pymupdf.Rect(45, 225, 550, 355), "LIBRO DE LA HISTORIA DE LA\nSEMANA SANTA DE MURCIA", fontname="LSB", fontsize=25.5, color=COL_BURDEOS, align=1)
    p.insert_textbox(pymupdf.Rect(55, 365, 540, 415), f"{sub_ed}\n@lascorrelativasmurcianas", fontname="LSI", fontsize=13, color=COL_MUTED, align=1)
    p.draw_line((195, 425), (400, 425), color=COL_ORO, width=1.6)
    p.draw_rect(pymupdf.Rect(95, 470, 500, 600), color=COL_MUTED, fill=COL_CREMA_BOX, width=0.8)
    _dibujar_texto(
        p, 115, 492, 365, 588,
        f"• Capítulos compilados: {len(pag_cap_inicio)}\n"
        f"• Total de hitos cronológicos: {len(todas_entradas)}\n"
        f"• Orden interno: de más antiguo a más moderno\n"
        f"• Compilado: {datetime.now(TZ_ES).strftime('%d/%m/%Y %H:%M')}",
        "LSR", fc.reg, 10.2, 18, COL_TEXTO,
    )

    for t_i in range(n_toc):
        ptoc = _nueva_pagina(doc_final, fc)
        ptoc.insert_text((48, 60), "ÍNDICE GENERAL DE CAPÍTULOS", fontname="LSB", fontsize=9, color=COL_ORO)
        ptoc.insert_text((48, 84), "Sumario por Cofradías", fontname="LSB", fontsize=19, color=COL_BURDEOS)
        ptoc.draw_line((48, 94), (118, 94), color=COL_BURDEOS, width=2)
        yi = 118
        for idx_c, (cnom, cnt, p_rel) in enumerate(pag_cap_inicio[t_i * 22:(t_i + 1) * 22], start=t_i * 22 + 1):
            if idx_c % 2 == 0:
                ptoc.draw_rect(pymupdf.Rect(44, yi, 551, yi + 26), color=None, fill=COL_CREMA_BOX)
            ptoc.insert_text((50, yi + 17), _truncar_a_ancho(f"{idx_c:02d}. {cnom}", fc.bold, 9.2, 336), fontname="LSB", fontsize=9.2, color=COL_TEXTO)
            ptoc.insert_text((395, yi + 17), f"{cnt} hitos", fontname="LSI", fontsize=8.4, color=COL_MUTED)
            ptoc.insert_text((505, yi + 17), f"Pág. {offset_global + p_rel + 1}", fontname="LSB", fontsize=8.8, color=COL_BURDEOS)
            ptoc.draw_line((44, yi + 26), (551, yi + 26), color=COL_ORO, width=0.25)
            yi += 28

    if chart_b:
        pch = _nueva_pagina(doc_final, fc)
        pch.insert_text((48, 60), "PANORAMA ARCHIVÍSTICO", fontname="LSB", fontsize=9, color=COL_ORO)
        pch.insert_text((48, 84), "Evolución Temporal de las Fuentes", fontname="LSB", fontsize=18, color=COL_BURDEOS)
        pch.draw_line((48, 94), (118, 94), color=COL_BURDEOS, width=2)
        pch.insert_image(pymupdf.Rect(48, 128, 547, 326), stream=chart_b, keep_proportion=True)
        _dibujar_texto(
            pch, 48, 355, 496, 520,
            "Este gráfico muestra la distribución cronológica de los documentos verificados de la hemeroteca que integran este tomo, "
            "desde las crónicas y protocolos más antiguos hasta las publicaciones más recientes. Cada capítulo mantiene internamente "
            "orden estrictamente ascendente (de lo más antiguo a lo más moderno).",
            "LSR", fc.reg, 10.2, 15.8, COL_TEXTO,
        )

    doc_final.insert_pdf(doc_cuerpo)
    _render_indice_onomastico_y_fuentes(doc_final, todas_entradas, pag_real_por_id, fc)
    _render_glosario_murciano(doc_final, todas_entradas, fc)
    _estampar_numeracion_final(doc_final, "Libro de la Historia de la Semana Santa de Murcia")

    total_pags = len(doc_final)
    doc_cuerpo.close()
    doc_final.save(out_pdf_path, deflate=True)
    doc_final.close()

    qa = _ejecutar_qa_entradas(todas_entradas, qa_stats)
    qa["paginas_totales"] = total_pags
    return qa


def exportar_html_navegable(paginas: list[dict], out_html_path: str) -> str:
    """Genera edición web autónoma y buscable (coste IA 0) ordenada de más antigua a más moderna."""
    activas = [e for e in paginas if str(e.get("estado_editorial") or "").upper() != "DESCARTADA_LIBRO"]
    activas.sort(key=la.clave_orden_cronologico)

    datos_js = []
    for e in activas:
        datos_js.append({
            "id": e.get("id_entrada", ""),
            "ck": e.get("cofradia_key", "otros"),
            "cn": e.get("cofradia_nombre", ""),
            "ord": e.get("orden_capitulo", 0),
            "iso": e.get("fecha_iso", "9999-12-31"),
            "fec": e.get("fecha_doc", ""),
            "anio": e.get("anio", 0),
            "tit": e.get("titulo_pagina", ""),
            "txt": e.get("texto_libro", ""),
            "cit": e.get("citas_literales") or [],
            "per": e.get("periodico", ""),
            "arch": e.get("archivo", ""),
            "est": e.get("estado_editorial", "BORRADOR"),
            "url": e.get("original_drive_url", ""),
        })

    cofs_opts = "".join(
        f'<option value="{html.escape(k)}">{html.escape(n)}</option>'
        for k, n in la.ORDEN_COFRADIAS
    )
    payload = json.dumps(datos_js, ensure_ascii=False).replace("</", "<\\/")

    doc = f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Libro de la Historia de la Semana Santa de Murcia</title>
<style>
body{{margin:0;background:#F4EFE6;color:#2A2421;font-family:Georgia,'Times New Roman',serif}}
header{{background:#6A1B1A;color:#F4EFE6;padding:18px 20px;border-bottom:3px solid #B58D3D}}
header h1{{margin:0;font-size:1.35rem}} header p{{margin:4px 0 0;font-size:.86rem;opacity:.9}}
.bar{{display:flex;gap:8px;flex-wrap:wrap;padding:12px 16px;background:#ECE4D6;border-bottom:1px solid #d4c6b0;position:sticky;top:0}}
input,select,button{{font:inherit;font-size:.9rem;padding:7px 10px;border:1px solid #8C7369;border-radius:4px;background:#fff;color:#2A2421}}
input{{flex:1;min-width:190px}} button{{background:#6A1B1A;color:#F4EFE6;border:none;cursor:pointer}}
main{{max-width:920px;margin:0 auto;padding:16px}}
.card{{background:#F9F5EE;border:1px solid #d4c6b0;border-left:4px solid #6A1B1A;padding:14px 16px;margin-bottom:14px;border-radius:3px}}
.meta{{font-size:.78rem;color:#5A4A42;letter-spacing:.3px;margin-bottom:4px;display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap}}
.badge{{background:#2e6038;color:#fff;padding:1px 6px;border-radius:3px;font-size:.7rem}} .badge.b{{background:#a3701f}} .badge.r{{background:#6A1B1A}}
.card h2{{margin:4px 0 8px;color:#6A1B1A;font-size:1.15rem}}
.card p{{margin:0 0 8px;line-height:1.58;font-size:.97rem}}
.quote{{background:#ECE4D6;border-left:3px solid #B58D3D;padding:6px 10px;margin:6px 0;font-style:italic;font-size:.9rem}}
.foot{{font-size:.78rem;color:#5A4A42;border-top:1px solid #dfd3bf;padding-top:6px;margin-top:8px}}
a{{color:#6A1B1A}}
</style></head><body>
<header><h1>Libro de la Historia de la Semana Santa de Murcia</h1><p>@lascorrelativasmurcianas • {len(datos_js)} hitos documentales • Archivo navegable</p></header>
<div class="bar">
<input id="q" placeholder="Buscar persona, templo, escultor, año o cita...">
<select id="cof"><option value="">Todas las cofradías</option>{cofs_opts}</select>
<select id="ord"><option value="asc">Más antiguo → más moderno</option><option value="desc">Más moderno → más antiguo</option></select>
<span id="cnt" style="align-self:center;font-size:.82rem;color:#5A4A42"></span>
</div>
<main id="list"></main>
<script>
const DATA = {payload};
const elQ = document.getElementById('q'), elC = document.getElementById('cof'), elO = document.getElementById('ord'), elL = document.getElementById('list'), elCnt = document.getElementById('cnt');
function esc(s){{return String(s||'').replace(/[&<>"]/g,m=>({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}}[m]))}}
function render(){{
  const q = elQ.value.trim().toLowerCase(), c = elC.value, asc = elO.value==='asc';
  let rows = DATA.filter(r => (!c || r.ck===c) && (!q || (r.tit+' '+r.txt+' '+r.cn+' '+r.per+' '+r.fec+' '+r.cit.join(' ')).toLowerCase().includes(q)));
  rows.sort((a,b) => asc ? a.iso.localeCompare(b.iso) : b.iso.localeCompare(a.iso));
  elCnt.textContent = rows.length + ' hito(s)';
  elL.innerHTML = rows.map(r => {{
    const bc = r.est==='APROBADA' ? '' : (r.est==='REVISAR_PERTENENCIA' ? 'r' : 'b');
    const qh = (r.cit||[]).map(x => '<div class="quote">'+esc(x)+'</div>').join('');
    const lnk = r.url ? ' • <a target="_blank" href="'+esc(r.url)+'">Original Drive</a>' : '';
    return '<article class="card"><div class="meta"><span>'+esc(r.cn)+' • '+(r.anio||'s/f')+'</span><span class="badge '+bc+'">'+esc(r.est)+'</span></div>'
      +'<h2>'+esc(r.tit)+'</h2><p>'+esc(r.txt).replace(/\\n+/g,'<br>')+'</p>'+qh
      +'<div class="foot">'+esc(r.per)+' ('+esc(r.fec||'-')+') • '+esc(r.arch)+lnk+'</div></article>';
  }}).join('') || '<p>Sin resultados.</p>';
}}
elQ.oninput = render; elC.onchange = render; elO.onchange = render; render();
</script></body></html>"""

    with open(out_html_path, "w", encoding="utf-8") as f:
        f.write(doc)
    return out_html_path
