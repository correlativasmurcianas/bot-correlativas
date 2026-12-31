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

# Paleta digital (pantalla) vs imprenta física (papel ahuesado aporta el tono)
COL_CREMA_DIG = (0.980, 0.969, 0.949)    # #FAF7F2
COL_CREMA_BOX = (0.945, 0.922, 0.878)    # #F1EBE0
COL_BLANCO = (1.0, 1.0, 1.0)
COL_GRIS_CAJA = (0.955, 0.955, 0.955)
COL_BURDEOS = (0.416, 0.106, 0.102)      # #6A1B1A
COL_ORO = (0.604, 0.482, 0.243)          # #9A7B3E
COL_TEXTO = (0.102, 0.094, 0.090)        # #1A1817 (negro tinta editorial)
COL_MUTED = (0.360, 0.310, 0.280)        # #5C4F47
COL_LINEA = (0.760, 0.710, 0.650)

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))


# =====================================================================
# CODIFICADOR QR VECTORIAL PURO EN PYTHON (ISO/IEC 18004 V1-V5, NIVEL L)
# =====================================================================
_QR_V_L = (
    (1, 21, 19, 7, 0, ()),
    (2, 25, 34, 10, 7, (6, 18)),
    (3, 29, 55, 15, 7, (6, 22)),
    (4, 33, 80, 20, 7, (6, 26)),
    (5, 37, 108, 26, 7, (6, 30)),
)
_QR_FMT_L = (0x77C4, 0x72F3, 0x7DAA, 0x789D, 0x662F, 0x6318, 0x6C41, 0x6976)


def _gf_tablas():
    exp = [0] * 512
    log = [0] * 256
    x = 1
    for i in range(255):
        exp[i] = x
        log[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    return exp, log


_GF_EXP, _GF_LOG = _gf_tablas()


def _gf_mul(a: int, b: int) -> int:
    return 0 if (a == 0 or b == 0) else _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_ec_bytes(data: list[int], n_ec: int) -> list[int]:
    gen = [1]
    for i in range(n_ec):
        nxt = [0] * (len(gen) + 1)
        for j, gj in enumerate(gen):
            nxt[j] ^= gj
            nxt[j + 1] ^= _gf_mul(gj, _GF_EXP[i])
        gen = nxt
    msg = list(data) + [0] * n_ec
    for i in range(len(data)):
        coef = msg[i]
        if coef != 0:
            for j in range(1, len(gen)):
                msg[i + j] ^= _gf_mul(gen[j], coef)
    return msg[len(data):]


def _qr_canonizar_url(url: str) -> str:
    u = str(url or "").strip()
    fid = la.extraer_drive_id(u)
    if fid and "drive.google.com" in u:
        return f"https://drive.google.com/file/d/{fid}/view"
    return u


def _generar_qr_matriz(url: str) -> list[list[int]] | None:
    """Devuelve matriz NxN de 0/1 sin depender de librerías externas."""
    txt = _qr_canonizar_url(url)
    if not txt or not txt.startswith("http"):
        return None
    raw = txt.encode("utf-8")
    if len(raw) > 106:
        return None

    spec = next((v for v in _QR_V_L if len(raw) <= v[2] - 2), None)
    if spec is None:
        return None
    _, n, data_cap, ec_cap, rem_bits, align_pts = spec

    bits = [0, 1, 0, 0]
    bits.extend((len(raw) >> b) & 1 for b in range(7, -1, -1))
    for byte in raw:
        bits.extend((byte >> b) & 1 for b in range(7, -1, -1))
    for _ in range(min(4, data_cap * 8 - len(bits))):
        bits.append(0)
    while len(bits) % 8 != 0:
        bits.append(0)

    cw = [sum(bits[i + b] << (7 - b) for b in range(8)) for i in range(0, len(bits), 8)]
    pad_t = 0
    while len(cw) < data_cap:
        cw.append(0xEC if pad_t % 2 == 0 else 0x11)
        pad_t += 1

    all_bytes = cw + _rs_ec_bytes(cw, ec_cap)
    stream = []
    for byte in all_bytes:
        stream.extend((byte >> b) & 1 for b in range(7, -1, -1))
    stream.extend([0] * rem_bits)

    mod = [[0] * n for _ in range(n)]
    res = [[False] * n for _ in range(n)]

    def set_fn(r: int, c: int, val: int) -> None:
        if 0 <= r < n and 0 <= c < n:
            mod[r][c] = val
            res[r][c] = True

    for fr, fc in ((0, 0), (0, n - 7), (n - 7, 0)):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                rr, cc = fr + dr, fc + dc
                if not (0 <= rr < n and 0 <= cc < n):
                    continue
                if dr in (-1, 7) or dc in (-1, 7):
                    set_fn(rr, cc, 0)
                elif dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4):
                    set_fn(rr, cc, 1)
                else:
                    set_fn(rr, cc, 0)

    for ar in align_pts:
        for ac in align_pts:
            if res[ar][ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = 1 if (abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0)) else 0
                    set_fn(ar + dr, ac + dc, val)

    for i in range(8, n - 8):
        if not res[6][i]:
            set_fn(6, i, 1 if i % 2 == 0 else 0)
        if not res[i][6]:
            set_fn(i, 6, 1 if i % 2 == 0 else 0)

    set_fn(n - 8, 8, 1)

    for i in range(9):
        if i != 6:
            res[8][i] = True
            res[i][8] = True
    for i in range(n - 8, n):
        res[8][i] = True
    for i in range(n - 7, n):
        res[i][8] = True

    idx = 0
    col = n - 1
    up = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(n - 1, -1, -1) if up else range(n)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not res[r][c]:
                    mod[r][c] = stream[idx] if idx < len(stream) else 0
                    idx += 1
        col -= 2
        up = not up

    masks = (
        lambda r, c: (r + c) % 2 == 0,
        lambda r, c: r % 2 == 0,
        lambda r, c: c % 3 == 0,
        lambda r, c: (r + c) % 3 == 0,
        lambda r, c: (r // 2 + c // 3) % 2 == 0,
        lambda r, c: (r * c) % 2 + (r * c) % 3 == 0,
        lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
        lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0,
    )

    def aplicar_fmt(mat, m_idx: int) -> None:
        fbits = _QR_FMT_L[m_idx]
        c1 = [(8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8), (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8)]
        c2 = [(n - 1, 8), (n - 2, 8), (n - 3, 8), (n - 4, 8), (n - 5, 8), (n - 6, 8), (n - 7, 8), (8, n - 8), (8, n - 7), (8, n - 6), (8, n - 5), (8, n - 4), (8, n - 3), (8, n - 2), (8, n - 1)]
        for k in range(15):
            b = (fbits >> (14 - k)) & 1
            mat[c1[k][0]][c1[k][1]] = b
            mat[c2[k][0]][c2[k][1]] = b

    def penalizacion(mat) -> int:
        pen = 0
        for r in range(n):
            run, prev = 1, mat[r][0]
            for c in range(1, n):
                if mat[r][c] == prev:
                    run += 1
                else:
                    if run >= 5:
                        pen += 3 + (run - 5)
                    run, prev = 1, mat[r][c]
            if run >= 5:
                pen += 3 + (run - 5)
        for c in range(n):
            run, prev = 1, mat[0][c]
            for r in range(1, n):
                if mat[r][c] == prev:
                    run += 1
                else:
                    if run >= 5:
                        pen += 3 + (run - 5)
                    run, prev = 1, mat[r][c]
            if run >= 5:
                pen += 3 + (run - 5)
        for r in range(n - 1):
            for c in range(n - 1):
                v = mat[r][c]
                if v == mat[r][c + 1] == mat[r + 1][c] == mat[r + 1][c + 1]:
                    pen += 3
        return pen

    mejor_mat, mejor_pen = None, 10**9
    for m_i, fn in enumerate(masks):
        cand = [[mod[r][c] ^ (1 if (not res[r][c] and fn(r, c)) else 0) for c in range(n)] for r in range(n)]
        aplicar_fmt(cand, m_i)
        sc = penalizacion(cand)
        if sc < mejor_pen:
            mejor_pen, mejor_mat = sc, cand
    return mejor_mat


def _dibujar_qr_vectorial(page: pymupdf.Page, url: str, x: float, y: float, lado: float, color_fg: tuple, color_bg: tuple) -> bool:
    """Dibuja un QR vectorial perfecto (sin pixelado); usa qrcode si existe y si no el motor puro."""
    mat = None
    if qrcode is not None and url and url.startswith("http"):
        try:
            qr = qrcode.QRCode(border=0)
            qr.add_data(_qr_canonizar_url(url))
            qr.make(fit=True)
            mat = [[1 if cell else 0 for cell in row] for row in qr.get_matrix()]
        except Exception:
            mat = None
    if mat is None:
        mat = _generar_qr_matriz(url)
    if not mat:
        return False

    n = len(mat)
    pad = max(2.0, lado * 0.06)
    page.draw_rect(pymupdf.Rect(x, y, x + lado, y + lado), color=None, fill=color_bg)
    mod_sz = (lado - 2 * pad) / n
    for r in range(n):
        for c in range(n):
            if mat[r][c]:
                rx = x + pad + c * mod_sz
                ry = y + pad + r * mod_sz
                page.draw_rect(pymupdf.Rect(rx, ry, rx + mod_sz + 0.15, ry + mod_sz + 0.15), color=None, fill=color_fg)
    return True


# =====================================================================
# PALETA, TIPOGRAFÍA Y REJILLA EDITORIAL
# =====================================================================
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


class _TemaEditorial:
    def __init__(self, perfil: str = "borrador", solo_bn: bool = False):
        self.perfil = perfil
        self.solo_bn = solo_bn
        self.bg = COL_BLANCO if (perfil == "final" or solo_bn) else COL_CREMA_DIG
        self.box = COL_GRIS_CAJA if solo_bn else COL_CREMA_BOX
        self.accent = (0.12, 0.12, 0.12) if solo_bn else COL_BURDEOS
        self.oro = (0.35, 0.35, 0.35) if solo_bn else COL_ORO
        self.ink = COL_TEXTO
        self.muted = (0.36, 0.36, 0.36) if solo_bn else COL_MUTED
        self.rule = (0.68, 0.68, 0.68) if solo_bn else COL_LINEA


def _margenes_pagina(num_pag_1based: int, perfil: str) -> tuple[float, float]:
    """Márgenes espejo con medianil para encuadernación en 'final'."""
    if perfil == "final":
        return (58.0, 42.0) if (num_pag_1based % 2 == 1) else (42.0, 58.0)
    return 48.0, 48.0


def _nueva_pagina(doc: pymupdf.Document, fc: _FuentesCache, tema: _TemaEditorial, con_marco_portada: bool = False) -> pymupdf.Page:
    p = doc.new_page(width=595, height=842)
    if tema.bg != COL_BLANCO:
        p.draw_rect(p.rect, color=None, fill=tema.bg)
    if con_marco_portada:
        p.draw_rect(pymupdf.Rect(24, 24, 571, 818), color=tema.accent, width=1.6)
        p.draw_rect(pymupdf.Rect(29, 29, 566, 813), color=tema.oro, width=0.6)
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


def _insertar_linea_justificada(page, x: float, y_base: float, w_disp: float, palabras: list[str], fname: str, fobj: pymupdf.Font, size: float, color: tuple, justificar: bool) -> None:
    if not palabras:
        return
    if not justificar or len(palabras) < 4 or w_disp < 220:
        page.insert_text((x, y_base), " ".join(palabras), fontname=fname, fontsize=size, color=color)
        return
    ancho_palabras = sum(fobj.text_length(w, fontsize=size) for w in palabras)
    gaps = len(palabras) - 1
    sp_normal = fobj.text_length(" ", fontsize=size)
    sp_calc = (w_disp - ancho_palabras) / gaps
    # Solo justifica si llena bien la línea sin crear "ríos" blancos
    if sp_calc < sp_normal * 0.85 or sp_calc > sp_normal * 2.35:
        page.insert_text((x, y_base), " ".join(palabras), fontname=fname, fontsize=size, color=color)
        return
    cur_x = x
    for idx, w in enumerate(palabras):
        page.insert_text((cur_x, y_base), w, fontname=fname, fontsize=size, color=color)
        if idx < gaps:
            cur_x += fobj.text_length(w, fontsize=size) + sp_calc


def _dibujar_texto_flujo(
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
    color: tuple,
) -> tuple[float, str]:
    """Dibuja texto justificado rodeando imagen lateral (si hay) y continuando a ancho completo debajo."""
    parrafos = [p.strip() for p in str(texto or "").split("\n") if p.strip()]
    tokens = []
    for idx_p, par in enumerate(parrafos):
        for w in par.split():
            tokens.append(w)
        if idx_p < len(parrafos) - 1:
            tokens.append("\n")

    cur = y_ini
    i = 0
    while i < len(tokens) and cur + size <= y_max:
        w_act = w_estrecho if (w_estrecho < w_completo and cur < y_fin_recorte) else w_completo
        pal_lin = []
        fin_parrafo = False
        while i < len(tokens):
            tok = tokens[i]
            if tok == "\n":
                i += 1
                fin_parrafo = True
                break
            cand_txt = " ".join(pal_lin + [tok])
            if fobj.text_length(cand_txt, fontsize=size) <= w_act:
                pal_lin.append(tok)
                i += 1
            elif not pal_lin:
                trozos = _partir_palabra_larga(tok, fobj, size, w_act)
                pal_lin.append(trozos[0])
                if len(trozos) > 1:
                    tokens[i] = "".join(trozos[1:])
                else:
                    i += 1
                break
            else:
                break

        es_ultima_global = i >= len(tokens)
        if pal_lin:
            _insertar_linea_justificada(
                page, x_left, cur + size, w_act, pal_lin, fname, fobj, size, color,
                justificar=(not fin_parrafo and not es_ultima_global),
            )
            cur += leading * (1.28 if fin_parrafo else 1.0)
        elif fin_parrafo:
            cur += leading * 0.45

    restante = ""
    if i < len(tokens):
        restante = " ".join(tokens[i:]).replace(" \n ", "\n").strip()
    return cur, restante


def _truncar_a_ancho(texto: str, fobj: pymupdf.Font, size: float, max_w: float) -> str:
    s = str(texto or "").strip()
    if fobj.text_length(s, fontsize=size) <= max_w:
        return s
    while s and fobj.text_length(s + "…", fontsize=size) > max_w:
        s = s[:-1]
    return (s.rstrip() + "…") if s else ""


def _normalizar_foto_item(item) -> tuple[bytes, str]:
    if isinstance(item, dict):
        return item.get("bytes") or b"", str(item.get("pie") or "").strip()
    return (item if isinstance(item, (bytes, bytearray)) else b""), ""


def _dimensiones_imagen(img_bytes: bytes) -> tuple[int, int]:
    if not img_bytes:
        return 0, 0
    try:
        with Image.open(io.BytesIO(img_bytes)) as im:
            return im.size
    except Exception:
        return 0, 0


def _render_cornisa_superior(p, titulo_izq: str, texto_der: str, fc: _FuentesCache, m_izq: float, m_der: float, tema: _TemaEditorial) -> None:
    x_fin = 595 - m_der
    w_tot = x_fin - m_izq
    p.insert_text((m_izq, 44), _truncar_a_ancho(titulo_izq.upper(), fc.bold, 7.6, w_tot * 0.72), fontname="LSB", fontsize=7.6, color=tema.muted)
    der_txt = _truncar_a_ancho(texto_der.upper(), fc.reg, 7.6, w_tot * 0.26)
    p.insert_textbox(pymupdf.Rect(x_fin - w_tot * 0.28, 36, x_fin, 48), der_txt, fontname="LSR", fontsize=7.6, color=tema.muted, align=2)
    p.draw_line((m_izq, 52), (x_fin, 52), color=tema.rule, width=0.55)


def _render_bloque_fuente_y_qr(p, ent: dict, y_ini: float, fc: _FuentesCache, m_izq: float, m_der: float, tema: _TemaEditorial) -> float:
    """Dibuja la ficha bibliográfica limpia + código QR vectorial clicable (sin URLs largas)."""
    x_fin = 595 - m_der
    w_tot = x_fin - m_izq
    p.draw_line((m_izq, y_ini), (x_fin, y_ini), color=tema.rule, width=0.6)

    url_orig = _qr_canonizar_url(str(ent.get("original_drive_url") or ""))
    qr_lado = 44.0
    tiene_qr = bool(url_orig.startswith("http"))
    w_txt = (w_tot - qr_lado - 12) if tiene_qr else w_tot

    if tiene_qr:
        qx = x_fin - qr_lado
        qy = y_ini + 5
        ok_qr = _dibujar_qr_vectorial(p, url_orig, qx, qy, qr_lado, tema.ink, tema.bg)
        if ok_qr:
            p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(qx, qy, qx + qr_lado, qy + qr_lado), "uri": url_orig})
        else:
            w_txt = w_tot

    paralelas = ent.get("fuentes_paralelas") or []
    txt_par = ""
    if paralelas:
        txt_par = " • Paralela: " + ", ".join(f"{fp.get('periodico', '-')} ({fp.get('fecha_doc', '-')})" for fp in paralelas[:2])
    ubic = str(ent.get("ubicacion_plana") or "").strip()
    pie_lineas = (
        f"Fuente: {ent.get('periodico') or '-'}  |  Fecha: {ent.get('fecha_doc') or '-'}{txt_par}\n"
        f"Signatura: {ent.get('archivo') or '-'}" + (f"  |  {ubic}" if ubic and ubic != "-" else "")
    )
    y_after = _dibujar_texto(p, m_izq, y_ini + 6, w_txt, y_ini + 50, pie_lineas, "LSR", fc.reg, 7.8, 10.6, tema.muted)
    if tiene_qr:
        lbl_lnk = "Archivo digital: consultar documento original ↗ (o escanear QR)"
        p.insert_text((m_izq, y_after + 8), lbl_lnk, fontname="LSB", fontsize=7.6, color=tema.accent)
        p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(m_izq, y_after, m_izq + w_txt, y_after + 12), "uri": url_orig})
        y_after += 14
    return max(y_after + 4, y_ini + qr_lado + 8 if tiene_qr else y_after + 4)


def _render_bloque_fotos(p, fotos_items: list, x_ini: float, y: float, w_total: float, y_max: float, fc: _FuentesCache, tema: _TemaEditorial) -> float:
    n = min(3, len(fotos_items))
    if n <= 0:
        return y
    gap = 12
    fw = (w_total - gap * (n - 1)) / n if n > 1 else min(280.0, w_total * 0.68)
    x_start = x_ini if n > 1 else x_ini + (w_total - fw) / 2
    pie_h = 22
    fh = min(130.0 if n == 1 else 112.0, y_max - y - pie_h)
    if fh < 56:
        return y
    for fi in range(n):
        fb, pie_txt = _normalizar_foto_item(fotos_items[fi])
        fx = x_start + fi * (fw + gap)
        p.draw_rect(pymupdf.Rect(fx, y, fx + fw, y + fh), color=tema.rule, fill=None, width=0.5)
        if fb:
            try:
                p.insert_image(pymupdf.Rect(fx + 2, y + 2, fx + fw - 2, y + fh - 2), stream=fb, keep_proportion=True)
            except Exception as e:
                print(f"   [libro_maquetador_pdf L566] {type(e).__name__}: {str(e)[:60]}")
        if pie_txt:
            _dibujar_texto(p, fx + 2, y + fh + 3, fw - 4, y + fh + pie_h + 2, pie_txt, "LSI", fc.ital, 7.2, 9.5, tema.muted)
    return y + fh + (pie_h if any(_normalizar_foto_item(it)[1] for it in fotos_items[:n]) else 4) + 10


def _render_entradas_flujo_editorial(
    doc: pymupdf.Document,
    activas: list[dict],
    recorte_bytes_map: dict | None,
    fotos_por_entrada: dict | None,
    fc: _FuentesCache,
    tema: _TemaEditorial,
    qa_stats: dict,
) -> dict[str, int]:
    """Maquetación continua de libro: hitos breves comparten página; recortes se adaptan por proporción."""
    pag_rel_por_id = {}
    if not activas:
        return pag_rel_por_id

    p = None
    y = 66.0
    y_limite_pagina = 772.0

    def abrir_nueva(ent_act: dict, cont: bool = False) -> tuple[pymupdf.Page, float, float, float, float]:
        pg = _nueva_pagina(doc, fc, tema, con_marco_portada=False)
        mi, md = _margenes_pagina(len(doc), tema.perfil)
        der_lbl = f"{ent_act.get('anio') or 's/f'}" + (" (cont.)" if cont else "")
        _render_cornisa_superior(pg, ent_act["cofradia_nombre"], der_lbl, fc, mi, md, tema)
        return pg, mi, md, 595 - mi - md, 66.0

    for idx, ent in enumerate(activas, start=1):
        rec_b = (recorte_bytes_map or {}).get(ent["id_entrada"], b"")
        fotos_norm = [_normalizar_foto_item(f) for f in ((fotos_por_entrada or {}).get(ent["id_entrada"], []) or [])]
        fotos_norm = [(b, pie) for b, pie in fotos_norm if b]

        # Decide si cabe empezar en la página actual (para evitar medias páginas vacías)
        if p is None:
            p, m_izq, m_der, w_total, y = abrir_nueva(ent, False)
        else:
            mi_cur, md_cur = _margenes_pagina(len(doc), tema.perfil)
            w_cur = 595 - mi_cur - md_cur
            # Necesita al menos ~255 pt libres para empezar un nuevo hito en la misma página
            if y > 515 or rec_b and y > 395:
                p, m_izq, m_der, w_total, y = abrir_nueva(ent, False)
            else:
                m_izq, m_der, w_total = mi_cur, md_cur, w_cur
                # Ornamento separador entre hitos en la misma página
                p.insert_textbox(pymupdf.Rect(m_izq, y + 2, m_izq + w_total, y + 16), "—  ❦  —", fontname="LSR", fontsize=9.0, color=tema.oro, align=1)
                y += 22

        pag_rel_por_id[ent["id_entrada"]] = len(doc) - 1
        x_fin = 595 - m_der

        # Epígrafe + Titular
        kicker = f"HITO {idx}  •  {ent.get('fecha_doc') or ent.get('anio') or 'Archivo histórico'}"
        p.insert_text((m_izq, y + 8), kicker.upper(), fontname="LSB", fontsize=7.8, color=tema.oro)
        y += 14
        titulo = ent.get("titulo_pagina") or ent["cofradia_nombre"]
        y = _dibujar_texto(p, m_izq, y, w_total, y + 72, titulo, "LSB", fc.bold, 15.2, 19.2, tema.accent)
        p.draw_line((m_izq, y + 3), (m_izq + 52, y + 3), color=tema.accent, width=1.6)
        y += 14

        texto = str(ent.get("texto_libro") or "").strip()
        n_pal = len(texto.split())
        f_sz, lead = (9.6, 14.0) if n_pal > 300 else (10.2, 14.9)

        iw, ih = _dimensiones_imagen(rec_b)
        es_apaisado = (iw > 0 and ih > 0 and (iw / ih) >= 1.12)
        citas = [str(c) for c in (ent.get("citas_literales") or [])[:4] if str(c).strip()]

        if rec_b and es_apaisado:
            # Recorte apaisado/ancho: a ancho completo para leer perfectamente el original
            h_rec = min(225.0, max(125.0, w_total * (ih / max(1, iw))))
            if y + h_rec + 90 > y_limite_pagina:
                p, m_izq, m_der, w_total, y = abrir_nueva(ent, True)
                x_fin = 595 - m_der
            p.draw_rect(pymupdf.Rect(m_izq, y, x_fin, y + h_rec), color=tema.rule, fill=None, width=0.55)
            try:
                p.insert_image(pymupdf.Rect(m_izq + 2, y + 2, x_fin - 2, y + h_rec - 2), stream=rec_b, keep_proportion=True)
            except Exception as e:
                print(f"   [libro_maquetador_pdf L647] {type(e).__name__}: {str(e)[:60]}")
            y += h_rec + 3
            p.insert_textbox(pymupdf.Rect(m_izq, y, x_fin, y + 12), f"Facsímil original: {ent.get('periodico') or 'Hemeroteca'} ({ent.get('fecha_doc') or '-'})", fontname="LSI", fontsize=7.4, color=tema.muted, align=1)
            y += 18
            y, restante = _dibujar_texto_flujo(p, m_izq, y, w_total, w_total, 0, y_limite_pagina - 72, texto, "LSR", fc.reg, f_sz, lead, tema.ink)
            y += 8
        elif rec_b:
            # Recorte vertical: 46% de ancho a la derecha, texto rodeando y expandiéndose debajo
            w_rec = min(226.0, w_total * 0.46)
            h_rec = min(268.0, max(150.0, w_rec * (ih / max(1, iw))))
            if y + h_rec + 65 > y_limite_pagina:
                p, m_izq, m_der, w_total, y = abrir_nueva(ent, True)
                x_fin = 595 - m_der
            p.draw_rect(pymupdf.Rect(x_fin - w_rec, y, x_fin, y + h_rec), color=tema.rule, fill=None, width=0.55)
            try:
                p.insert_image(pymupdf.Rect(x_fin - w_rec + 2, y + 2, x_fin - 2, y + h_rec - 2), stream=rec_b, keep_proportion=True)
            except Exception as e:
                print(f"   [libro_maquetador_pdf L664] {type(e).__name__}: {str(e)[:60]}")
            p.insert_textbox(pymupdf.Rect(x_fin - w_rec, y + h_rec + 2, x_fin, y + h_rec + 14), "Facsímil original", fontname="LSI", fontsize=7.2, color=tema.muted, align=1)
            y_txt, restante = _dibujar_texto_flujo(
                p, m_izq, y, w_total - w_rec - 14, w_total, y + h_rec + 16, y_limite_pagina - 72,
                texto, "LSR", fc.reg, f_sz, lead, tema.ink,
            )
            y = max(y_txt, y + h_rec + 18) + 8
        else:
            y, restante = _dibujar_texto_flujo(p, m_izq, y, w_total, w_total, 0, y_limite_pagina - 72, texto, "LSR", fc.reg, f_sz, lead, tema.ink)
            y += 8

        seg = 0
        while restante and seg < 5:
            seg += 1
            qa_stats["continuaciones"] = qa_stats.get("continuaciones", 0) + 1
            p, m_izq, m_der, w_total, y = abrir_nueva(ent, True)
            x_fin = 595 - m_der
            y, restante = _dibujar_texto_flujo(p, m_izq, y, w_total, w_total, 0, y_limite_pagina - 72, restante, "LSR", fc.reg, f_sz, lead, tema.ink)
            y += 8

        # Citas literales completas (pull-quote)
        if citas:
            c_txt = "\n".join(citas)
            n_c = len(_envolver(c_txt, fc.ital, 9.4, w_total - 24))
            alto_c = max(34, n_c * 13.4 + 14)
            if y + alto_c > y_limite_pagina - 68:
                qa_stats["continuaciones"] = qa_stats.get("continuaciones", 0) + 1
                p, m_izq, m_der, w_total, y = abrir_nueva(ent, True)
                x_fin = 595 - m_der
            alto_c = min(alto_c, y_limite_pagina - 68 - y)
            p.draw_rect(pymupdf.Rect(m_izq, y, x_fin, y + alto_c), color=None, fill=tema.box)
            p.draw_rect(pymupdf.Rect(m_izq, y, m_izq + 3.0, y + alto_c), color=None, fill=tema.accent)
            _dibujar_texto(p, m_izq + 12, y + 6, w_total - 20, y + alto_c - 4, c_txt, "LSI", fc.ital, 9.4, 13.4, tema.ink)
            y += alto_c + 10

        # Fotografías históricas validadas (si hay)
        if fotos_norm:
            if y_limite_pagina - 68 - y < 86:
                p, m_izq, m_der, w_total, y = abrir_nueva(ent, True)
                x_fin = 595 - m_der
            y = _render_bloque_fotos(p, fotos_norm[:3], m_izq, y, w_total, y_limite_pagina - 68, fc, tema)
            for chunk_idx in range(3, len(fotos_norm), 4):
                p, m_izq, m_der, w_total, y = abrir_nueva(ent, True)
                x_fin = 595 - m_der
                p.insert_text((m_izq, y + 10), "FOTOTECA HISTÓRICA", fontname="LSB", fontsize=8.5, color=tema.oro)
                y += 18
                for sub_i in range(chunk_idx, min(len(fotos_norm), chunk_idx + 4), 2):
                    y = _render_bloque_fotos(p, fotos_norm[sub_i:sub_i + 2], m_izq, y, w_total, y_limite_pagina - 68, fc, tema)

        # Ficha documental limpia + QR vectorial
        if y + 62 > y_limite_pagina:
            p, m_izq, m_der, w_total, y = abrir_nueva(ent, True)
        y = _render_bloque_fuente_y_qr(p, ent, y, fc, m_izq, m_der, tema) + 12

    return pag_rel_por_id


def _render_linea_temporal(doc: pymupdf.Document, titulo_cap: str, entradas: list[dict], fc: _FuentesCache, tema: _TemaEditorial) -> None:
    if not entradas:
        return
    p = _nueva_pagina(doc, fc, tema)
    p.insert_text((48, 60), "LÍNEA DE TIEMPO CRONOLÓGICA", fontname="LSB", fontsize=8.5, color=tema.oro)
    p.insert_text((48, 84), _truncar_a_ancho(titulo_cap, fc.bold, 17, 495), fontname="LSB", fontsize=17, color=tema.accent)
    p.draw_line((48, 94), (118, 94), color=tema.accent, width=2)

    eje_x = 92
    y_ini = 122
    y_cur = y_ini
    nodos = []

    def cerrar_eje(page, yi, yf, pts):
        if len(pts) >= 2:
            page.draw_line((eje_x, yi + 6), (eje_x, yf), color=tema.oro, width=2)
        for ny in pts:
            page.draw_circle(pymupdf.Point(eje_x, ny), 4.5, color=tema.accent, fill=tema.bg, width=1.6)
            page.draw_circle(pymupdf.Point(eje_x, ny), 2.1, color=None, fill=tema.accent)

    for e in entradas:
        if y_cur > 752:
            cerrar_eje(p, y_ini, nodos[-1] if nodos else y_ini, nodos)
            p = _nueva_pagina(doc, fc, tema)
            p.insert_text((48, 60), "LÍNEA DE TIEMPO CRONOLÓGICA (CONT.)", fontname="LSB", fontsize=8.5, color=tema.oro)
            y_ini = 92
            y_cur = y_ini
            nodos = []

        anio_s = str(e.get("anio") or "s/f")
        nodos.append(y_cur + 6)
        p.insert_text((44, y_cur + 10), anio_s, fontname="LSB", fontsize=9.0, color=tema.accent)
        p.insert_text((108, y_cur + 9), _truncar_a_ancho(str(e.get("titulo_pagina") or ""), fc.bold, 9.2, 435), fontname="LSB", fontsize=9.2, color=tema.ink)
        p.insert_text((108, y_cur + 21), _truncar_a_ancho(f"{e.get('fecha_doc') or '-'}  •  {e.get('periodico') or '-'}", fc.ital, 7.9, 435), fontname="LSI", fontsize=7.9, color=tema.muted)
        y_cur += 32

    if nodos:
        cerrar_eje(p, y_ini, nodos[-1], nodos)


def _generar_grafico_decadas_png(entradas: list[dict], solo_bn: bool = False) -> bytes:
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
    bg_rgb = (245, 245, 245) if solo_bn else (241, 235, 224)
    fg_rgb = (40, 40, 40) if solo_bn else (106, 27, 26)
    bd_rgb = (120, 120, 120) if solo_bn else (154, 123, 62)

    img = Image.new("RGB", (w, h), bg_rgb)
    draw = ImageDraw.Draw(img)
    reg_p, bold_p, _ = _fonts_paths()
    try:
        f_tit = ImageFont.truetype(bold_p, 26)
        f_lbl = ImageFont.truetype(reg_p, 17)
        f_num = ImageFont.truetype(bold_p, 16)
    except Exception:
        f_tit = f_lbl = f_num = ImageFont.load_default()

    draw.rectangle([2, 2, w - 3, h - 3], outline=fg_rgb, width=2)
    draw.text((38, 22), "DISTRIBUCIÓN CRONOLÓGICA DEL ARCHIVO POR DÉCADA", fill=fg_rgb, font=f_tit)

    x0, y_base, plot_w, plot_h = 54, 348, w - 108, 240
    draw.line([(x0, y_base), (x0 + plot_w, y_base)], fill=(90, 74, 66), width=2)
    step = plot_w / len(decs)
    bw = max(14, min(58, int(step * 0.68)))

    for i, d in enumerate(decs):
        val = conteo[d]
        bh = max(6, int((val / max_v) * plot_h))
        bx = int(x0 + i * step + (step - bw) / 2)
        by = y_base - bh
        draw.rectangle([bx, by, bx + bw, y_base - 1], fill=fg_rgb, outline=bd_rgb, width=2)
        draw.text((bx + bw // 2 - 6, by - 22), str(val), fill=(30, 30, 30), font=f_num)
        draw.text((bx + max(0, (bw - 42) // 2), y_base + 10), f"{d}s", fill=(80, 80, 80), font=f_lbl)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _render_indice_onomastico_y_fuentes(
    doc: pymupdf.Document,
    entradas: list[dict],
    pag_real_por_id: dict[str, int],
    fc: _FuentesCache,
    tema: _TemaEditorial,
) -> None:
    def agregar(mapa: dict, clave: str, pag: int):
        c = str(clave or "").strip()
        if len(c) >= 2:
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
        ("HEMEROGRAFÍA Y FUENTES CONSULTADAS", fuentes),
    ]
    if not any(lst for _, lst in secciones):
        return

    p = _nueva_pagina(doc, fc, tema)
    p.insert_text((48, 60), "APÉNDICE ARCHIVÍSTICO", fontname="LSB", fontsize=9, color=tema.oro)
    p.insert_text((48, 84), "Índice Onomástico, Lugares y Hemerografía", fontname="LSB", fontsize=17, color=tema.accent)
    p.draw_line((48, 94), (118, 94), color=tema.accent, width=2)
    y = 114

    for tit, lista in secciones:
        if not lista:
            continue
        if y > 740:
            p = _nueva_pagina(doc, fc, tema)
            p.insert_text((48, 60), "APÉNDICE ARCHIVÍSTICO (CONT.)", fontname="LSB", fontsize=9, color=tema.oro)
            y = 82
        p.insert_text((48, y + 9), tit, fontname="LSB", fontsize=8.4, color=tema.oro)
        y += 16
        for item in lista:
            for lin in _envolver(item, fc.reg, 8.2, 496):
                if y > 772:
                    p = _nueva_pagina(doc, fc, tema)
                    p.insert_text((48, 60), f"{tit} (CONT.)", fontname="LSB", fontsize=8.2, color=tema.oro)
                    y = 82
                p.insert_text((48, y + 8), lin, fontname="LSR", fontsize=8.2, color=tema.ink)
                y += 11.2
        y += 10


def _render_glosario_murciano(doc: pymupdf.Document, entradas: list[dict], fc: _FuentesCache, tema: _TemaEditorial) -> None:
    corpus = la.limpiar_texto(" ".join(str(e.get("texto_libro") or "") for e in entradas))
    usados = [item for item in la.GLOSARIO_MURCIANO if la.limpiar_texto(item[0]) in corpus]
    if len(usados) < 2:
        return
    p = _nueva_pagina(doc, fc, tema)
    p.insert_text((48, 60), "LÉXICO PROPIO DE MURCIA CAPITAL", fontname="LSB", fontsize=9, color=tema.oro)
    p.insert_text((48, 84), "Glosario de Términos Nazarenos", fontname="LSB", fontsize=17, color=tema.accent)
    p.draw_line((48, 94), (118, 94), color=tema.accent, width=2)
    y = 118
    for _, termino, defn in usados:
        if y > 735:
            p = _nueva_pagina(doc, fc, tema)
            y = 78
        p.insert_text((48, y + 10), termino, fontname="LSB", fontsize=9.8, color=tema.accent)
        y = _dibujar_texto(p, 48, y + 14, 496, 775, defn, "LSR", fc.reg, 9.0, 13.0, tema.ink) + 10


def _estampar_numeracion_final(doc: pymupdf.Document, pie_titulo: str, tema: _TemaEditorial) -> None:
    tot = len(doc)
    for idx in range(1, tot):
        p = doc[idx]
        p.insert_textbox(
            pymupdf.Rect(46, 796, 549, 812),
            f"{pie_titulo}  •  {idx + 1} / {tot}",
            fontname="LSB", fontsize=7.6, color=tema.muted, align=1,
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
    solo_bn: bool = False,
) -> dict:
    """Compila capítulo editorial continuo (sin insignias ni notas del juez) y devuelve dict QA."""
    fc = _FuentesCache()
    tema = _TemaEditorial(perfil=perfil, solo_bn=solo_bn)
    qa_stats = {"continuaciones": 0}
    activas = [e for e in paginas if str(e.get("estado_editorial") or "").upper() != "DESCARTADA_LIBRO"]
    if perfil == "final":
        solo_ap = [e for e in activas if str(e.get("estado_editorial") or "").upper() == "APROBADA"]
        if solo_ap:
            activas = solo_ap
    activas.sort(key=la.clave_orden_cronologico)

    doc_body = pymupdf.open()
    pag_rel_por_id = _render_entradas_flujo_editorial(doc_body, activas, recorte_bytes_map, fotos_por_entrada, fc, tema, qa_stats)

    doc_timeline = pymupdf.open()
    _render_linea_temporal(doc_timeline, cofradia_nombre, activas, fc, tema)
    n_timeline = len(doc_timeline)

    n_toc = max(1, (len(activas) + 23) // 24)
    offset_cuerpo = 1 + n_toc + n_timeline
    pag_real_por_id = {eid: offset_cuerpo + rel + 1 for eid, rel in pag_rel_por_id.items()}

    doc_final = pymupdf.open()
    p = _nueva_pagina(doc_final, fc, tema, con_marco_portada=True)
    anios = [int(e["anio"]) for e in activas if str(e.get("anio") or "").isdigit() and int(e["anio"]) > 0]
    rango_anios = f"{min(anios)} – {max(anios)}" if anios else "Archivo Histórico"
    sub_ed = "Historia Documental de la Semana Santa de Murcia"
    p.insert_textbox(pymupdf.Rect(50, 145, 545, 175), "LAS CORRELATIVAS MURCIANAS", fontname="LSB", fontsize=10.5, color=tema.oro, align=1)
    p.draw_line((200, 182), (395, 182), color=tema.oro, width=1.6)
    p.insert_textbox(pymupdf.Rect(45, 228, 550, 355), cofradia_nombre.upper(), fontname="LSB", fontsize=24, color=tema.accent, align=1)
    p.insert_textbox(pymupdf.Rect(55, 365, 540, 415), f"{sub_ed}  •  {rango_anios}", fontname="LSI", fontsize=12.5, color=tema.muted, align=1)
    p.draw_line((200, 425), (395, 425), color=tema.oro, width=1.6)
    p.draw_rect(pymupdf.Rect(95, 470, 500, 595), color=tema.muted, fill=tema.box, width=0.8)
    _dibujar_texto(
        p, 115, 492, 365, 585,
        f"• Hitos cronológicos documentados: {len(activas)}\n"
        f"• Investigación en fuente cerrada: prensa histórica, actas capitulares y protocolos.\n"
        f"• Edición: {datetime.now(TZ_ES).strftime('%d/%m/%Y')}",
        "LSR", fc.reg, 10.2, 17.5, tema.ink,
    )

    for t_i in range(n_toc):
        ptoc = _nueva_pagina(doc_final, fc, tema)
        ptoc.insert_text((48, 60), "ÍNDICE CRONOLÓGICO", fontname="LSB", fontsize=8.8, color=tema.oro)
        ptoc.insert_text((48, 84), _truncar_a_ancho(cofradia_nombre, fc.bold, 17, 495), fontname="LSB", fontsize=17, color=tema.accent)
        ptoc.draw_line((48, 94), (118, 94), color=tema.accent, width=2)
        yi = 114
        ptoc.draw_rect(pymupdf.Rect(44, yi, 551, yi + 19), color=None, fill=tema.accent)
        ptoc.insert_text((50, yi + 13), "Año    Fecha       Título del hito documental                                   Fuente                Pág.", fontname="LSB", fontsize=7.5, color=COL_BLANCO)
        yi += 21
        for k_idx, ent in enumerate(activas[t_i * 24:(t_i + 1) * 24]):
            if k_idx % 2 == 1:
                ptoc.draw_rect(pymupdf.Rect(44, yi, 551, yi + 24), color=None, fill=tema.box)
            ptoc.insert_text((50, yi + 15), str(ent.get("anio") or "s/f"), fontname="LSB", fontsize=8, color=tema.accent)
            ptoc.insert_text((82, yi + 15), _truncar_a_ancho(str(ent.get("fecha_doc") or "-"), fc.reg, 7.6, 52), fontname="LSR", fontsize=7.6, color=tema.ink)
            ptoc.insert_text((138, yi + 15), _truncar_a_ancho(str(ent.get("titulo_pagina") or ""), fc.reg, 7.8, 246), fontname="LSR", fontsize=7.8, color=tema.ink)
            ptoc.insert_text((390, yi + 15), _truncar_a_ancho(str(ent.get("periodico") or "-"), fc.reg, 7.3, 126), fontname="LSR", fontsize=7.3, color=tema.muted)
            ptoc.insert_text((525, yi + 15), str(pag_real_por_id[ent["id_entrada"]]), fontname="LSB", fontsize=8, color=tema.accent)
            ptoc.draw_line((44, yi + 24), (551, yi + 24), color=tema.rule, width=0.25)
            yi += 25

    doc_final.insert_pdf(doc_timeline)
    doc_final.insert_pdf(doc_body)
    _render_indice_onomastico_y_fuentes(doc_final, activas, pag_real_por_id, fc, tema)
    _render_glosario_murciano(doc_final, activas, fc, tema)
    _estampar_numeracion_final(doc_final, f"Las Correlativas Murcianas • {cofradia_nombre}", tema)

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
    solo_bn: bool = False,
) -> dict:
    """Compila el Tomo Global completo en calidad editorial de imprenta."""
    fc = _FuentesCache()
    tema = _TemaEditorial(perfil=perfil, solo_bn=solo_bn)
    qa_stats = {"continuaciones": 0}
    doc_cuerpo = pymupdf.open()
    pag_cap_inicio = []
    pag_rel_por_id = {}
    todas_entradas = []

    for _, cnom, pags in capitulos_ordenados:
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

        pc = _nueva_pagina(doc_cuerpo, fc, tema, con_marco_portada=True)
        pc.insert_textbox(pymupdf.Rect(50, 260, 545, 290), "CAPÍTULO MONOGRÁFICO", fontname="LSB", fontsize=11, color=tema.oro, align=1)
        pc.draw_line((210, 298), (385, 298), color=tema.oro, width=1.6)
        pc.insert_textbox(pymupdf.Rect(45, 330, 550, 440), cnom.upper(), fontname="LSB", fontsize=23, color=tema.accent, align=1)
        pc.insert_textbox(pymupdf.Rect(55, 450, 540, 490), f"{len(activas)} hitos documentales en orden cronológico", fontname="LSI", fontsize=12.5, color=tema.muted, align=1)

        _render_linea_temporal(doc_cuerpo, cnom, activas, fc, tema)
        rel_cap = _render_entradas_flujo_editorial(doc_cuerpo, activas, recorte_bytes_map, fotos_por_entrada, fc, tema, qa_stats)
        pag_rel_por_id.update(rel_cap)

    chart_b = _generar_grafico_decadas_png(todas_entradas, solo_bn=solo_bn)
    n_toc = max(1, (len(pag_cap_inicio) + 21) // 22)
    n_chart = 1 if chart_b else 0
    offset_global = 1 + n_toc + n_chart
    pag_real_por_id = {eid: offset_global + rel + 1 for eid, rel in pag_rel_por_id.items()}

    doc_final = pymupdf.open()
    p = _nueva_pagina(doc_final, fc, tema, con_marco_portada=True)
    sub_ed = "Edición Histórica y Documental"
    p.insert_textbox(pymupdf.Rect(50, 145, 545, 175), "LAS CORRELATIVAS MURCIANAS • OBRA HISTÓRICA", fontname="LSB", fontsize=10.5, color=tema.oro, align=1)
    p.draw_line((195, 182), (400, 182), color=tema.oro, width=1.6)
    p.insert_textbox(pymupdf.Rect(45, 225, 550, 355), "LIBRO DE LA HISTORIA DE LA\nSEMANA SANTA DE MURCIA", fontname="LSB", fontsize=25.5, color=tema.accent, align=1)
    p.insert_textbox(pymupdf.Rect(55, 365, 540, 415), f"{sub_ed}\n@lascorrelativasmurcianas", fontname="LSI", fontsize=13, color=tema.muted, align=1)
    p.draw_line((195, 425), (400, 425), color=tema.oro, width=1.6)
    p.draw_rect(pymupdf.Rect(95, 470, 500, 600), color=tema.muted, fill=tema.box, width=0.8)
    _dibujar_texto(
        p, 115, 492, 365, 588,
        f"• Capítulos compilados: {len(pag_cap_inicio)}\n"
        f"• Total de hitos cronológicos: {len(todas_entradas)}\n"
        f"• Rigor de fuente cerrada • Orden cronológico ascendente\n"
        f"• Compilado: {datetime.now(TZ_ES).strftime('%d/%m/%Y')}",
        "LSR", fc.reg, 10.2, 18, tema.ink,
    )

    for t_i in range(n_toc):
        ptoc = _nueva_pagina(doc_final, fc, tema)
        ptoc.insert_text((48, 60), "ÍNDICE GENERAL DE CAPÍTULOS", fontname="LSB", fontsize=9, color=tema.oro)
        ptoc.insert_text((48, 84), "Sumario por Cofradías", fontname="LSB", fontsize=19, color=tema.accent)
        ptoc.draw_line((48, 94), (118, 94), color=tema.accent, width=2)
        yi = 118
        for idx_c, (cnom, cnt, p_rel) in enumerate(pag_cap_inicio[t_i * 22:(t_i + 1) * 22], start=t_i * 22 + 1):
            if idx_c % 2 == 0:
                ptoc.draw_rect(pymupdf.Rect(44, yi, 551, yi + 26), color=None, fill=tema.box)
            ptoc.insert_text((50, yi + 17), _truncar_a_ancho(f"{idx_c:02d}. {cnom}", fc.bold, 9.2, 336), fontname="LSB", fontsize=9.2, color=tema.ink)
            ptoc.insert_text((395, yi + 17), f"{cnt} hitos", fontname="LSI", fontsize=8.4, color=tema.muted)
            ptoc.insert_text((505, yi + 17), f"Pág. {offset_global + p_rel + 1}", fontname="LSB", fontsize=8.8, color=tema.accent)
            ptoc.draw_line((44, yi + 26), (551, yi + 26), color=tema.rule, width=0.25)
            yi += 28

    if chart_b:
        pch = _nueva_pagina(doc_final, fc, tema)
        pch.insert_text((48, 60), "PANORAMA ARCHIVÍSTICO", fontname="LSB", fontsize=9, color=tema.oro)
        pch.insert_text((48, 84), "Evolución Temporal de las Fuentes", fontname="LSB", fontsize=18, color=tema.accent)
        pch.draw_line((48, 94), (118, 94), color=tema.accent, width=2)
        pch.insert_image(pymupdf.Rect(48, 128, 547, 326), stream=chart_b, keep_proportion=True)
        _dibujar_texto(
            pch, 48, 355, 496, 520,
            "Este gráfico muestra la distribución cronológica de los documentos verificados de la hemeroteca que integran este tomo, "
            "desde las crónicas y protocolos más antiguos hasta las publicaciones más recientes.",
            "LSR", fc.reg, 10.2, 15.8, tema.ink,
        )

    doc_final.insert_pdf(doc_cuerpo)
    _render_indice_onomastico_y_fuentes(doc_final, todas_entradas, pag_real_por_id, fc, tema)
    _render_glosario_murciano(doc_final, todas_entradas, fc, tema)
    _estampar_numeracion_final(doc_final, "Libro de la Historia de la Semana Santa de Murcia", tema)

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
body{{margin:0;background:#FAF7F2;color:#1A1817;font-family:Georgia,'Times New Roman',serif}}
header{{background:#6A1B1A;color:#FAF7F2;padding:18px 20px;border-bottom:3px solid #9A7B3E}}
header h1{{margin:0;font-size:1.35rem}} header p{{margin:4px 0 0;font-size:.86rem;opacity:.9}}
.bar{{display:flex;gap:8px;flex-wrap:wrap;padding:12px 16px;background:#F1EBE0;border-bottom:1px solid #d4c6b0;position:sticky;top:0}}
input,select,button{{font:inherit;font-size:.9rem;padding:7px 10px;border:1px solid #8C7369;border-radius:4px;background:#fff;color:#1A1817}}
input{{flex:1;min-width:190px}} button{{background:#6A1B1A;color:#FAF7F2;border:none;cursor:pointer}}
main{{max-width:920px;margin:0 auto;padding:16px}}
.card{{background:#fff;border:1px solid #dfd3bf;border-left:4px solid #6A1B1A;padding:16px 18px;margin-bottom:14px;border-radius:3px}}
.meta{{font-size:.78rem;color:#5C4F47;letter-spacing:.3px;margin-bottom:4px}}
.card h2{{margin:4px 0 8px;color:#6A1B1A;font-size:1.18rem}}
.card p{{margin:0 0 8px;line-height:1.62;font-size:.98rem;text-align:justify}}
.quote{{background:#F1EBE0;border-left:3px solid #9A7B3E;padding:8px 12px;margin:8px 0;font-style:italic;font-size:.92rem}}
.foot{{font-size:.78rem;color:#5C4F47;border-top:1px solid #dfd3bf;padding-top:6px;margin-top:8px}}
a{{color:#6A1B1A;font-weight:bold}}
</style></head><body>
<header><h1>Libro de la Historia de la Semana Santa de Murcia</h1><p>@lascorrelativasmurcianas • {len(datos_js)} hitos documentales • Edición de Archivo</p></header>
<div class="bar">
<input id="q" placeholder="Buscar persona, templo, escultor, año o cita...">
<select id="cof"><option value="">Todas las cofradías</option>{cofs_opts}</select>
<select id="ord"><option value="asc">Más antiguo → más moderno</option><option value="desc">Más moderno → más antiguo</option></select>
<span id="cnt" style="align-self:center;font-size:.82rem;color:#5C4F47"></span>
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
    const qh = (r.cit||[]).map(x => '<div class="quote">'+esc(x)+'</div>').join('');
    const lnk = r.url ? ' • <a target="_blank" href="'+esc(r.url)+'">Consultar original ↗</a>' : '';
    return '<article class="card"><div class="meta">'+esc(r.cn)+' • '+(r.anio||'s/f')+'</div>'
      +'<h2>'+esc(r.tit)+'</h2><p>'+esc(r.txt).replace(/\\n+/g,'<br>')+'</p>'+qh
      +'<div class="foot">'+esc(r.per)+' ('+esc(r.fec||'-')+') • '+esc(r.arch)+lnk+'</div></article>';
  }}).join('') || '<p>Sin resultados.</p>';
}}
elQ.oninput = render; elC.onchange = render; elO.onchange = render; render();
</script></body></html>"""

    with open(out_html_path, "w", encoding="utf-8") as f:
        f.write(doc)
    return out_html_path
