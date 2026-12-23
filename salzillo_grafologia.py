import base64
import difflib
import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import time
import unicodedata

import cv2
import numpy as np
import requests
from google import genai
from google.genai import types
from PIL import Image, ImageOps

try:
    import ia_comite
except Exception:
    ia_comite = None

try:
    from rapidfuzz import fuzz as rf_fuzz
except Exception:
    rf_fuzz = None


# ==============================================================================
# DICCIONARIO DE TRAMPAS PALEOGRÁFICAS Y VARIANTES MURCIANAS S. XVIII
# SOLO ALERTA PARA RELEER LA TINTA — PROHIBIDO SUSTITUIR SIN VER EL ORIGINAL
# ==============================================================================
TRAMPAS_PALEOGRAFICAS_MURCIA = (
    (r"\bdamicio\b", "Posible confusión cursiva de «Dionisio» (u otro hermano Salzillo). Verificar trazos de la 1ª sílaba en el facsímil."),
    (r"\bcrodes\b", "Posible mala lectura de «Herodes» (H enlazada confundida con C)."),
    (r"\bsalrillo\b|\bsaltillo\b|\bsalsillo\b|\bsarzillo\b|\bzarcillo\b|\bsalcillo\b|\bsarcillo\b", "Variante ortográfica/grafía de época o error OCR de «Salzillo» — conservar literal y verificar apellido en tinta."),
    (r"\bvrouenca\b|\bvadienca\b|\burdrenca\b|\burdienca\b|\bhurrenca\b|\bburdignia\b|\balurdinca\b|\bardienca\b|\bvidienca\b|\bhuendierca\b|\bvdienda\b", "Posible variante de pago «La Urdienca». Confirmar vocales iniciales y n/r en el facsímil."),
    (r"\btinader\b|\bbinaza\b", "Posible confusión V/T/B con «Vinader» (Plazuela de Vinader)."),
    (r"\bnorinca\b|\bcardenca\b", "Comprobar en la tinta si lee «Ñora», «Ñorica» o «Urdienca» (evitar confusión con Adorinca/El Palmar)."),
    (r"\balguaras\b|\balquazar\b", "Posible confusión de «Alguazas» (Pago de Alguazas) o «Alquázar». Verificar consonantes."),
    (r"\bcorarillas\b|\bcoratillas\b|\bportillas\b|\bcovatillar?\b", "Posible variante/error de «Cobatillas»."),
    (r"\bcathalica\b|\bchatalina\b|\bcachalina\b", "Grafía antigua o confusión de «Santa Catalina»."),
    (r"\bd\.?n?\s*juan\s+sal[czr]illo\b|\bjuan\s+sal[czr]illo\b", "ALERTA DE NOMBRE: comprobar en la tinta si pone realmente «Juan» o es abreviatura de «Fran.co» (Francisco) / «Dionisio» / «José»."),
    (r"\bnicol[aá]s\s+sal[czr]illo\b", "ALERTA CRONOLÓGICA: Nicolás Salzillo falleció en 1727; si el doc. es posterior, verificar si el trazo dice Francisco/otro o cita herencia/atribución."),
    (r"\btaivilla\b|\btaybilla\b|\btayuilla\b|\btaibilla\b", "Apellido de Juana Taibilla/Taivilla (esposa de Francisco Salzillo): respetar grafía exacta de la tinta."),
    (r"\blarahiche\b|\bzarayche\b|\bzarauche\b", "Variante s. XVIII de «Zaraíche» (acequia/pago)."),
)

GUIA_GRAFOLOGIA_XVIII = """GUÍA DE GRAFOLOGÍA Y ABREVIATURAS NOTARIALES ESPAÑOLAS (MURCIA, S. XVIII):
- Rasgos conflictivos en cursiva bastarda / procesal tardía:
  * 's' larga (ſ) puede parecer 'f' o 'l'; 'r' corta enlazada parece 'v'/'c'; 'u'/'v'/'n'/'m' en cadena se distinguen contando trazos verticales (mínimos).
  * 'b'/'v' intercambiables (betacismo: vellon/bellon, Cobatillas/Covatillas, Vinader/Binader).
  * 'c'/'ç'/'z' intercambiables (Salzillo/Salcillo/Zarcillo, Zaragoza/Çaragoça).
  * 'H' mayúscula fluida parece 'C' o 'F' (Herodes ≠ Crodes; Huerta ≠ Cuerta).
  * 'Fran.co' / 'Fr.co' / 'D.n Franco' = Francisco (NO confundir jamás con 'Juan' ni 'Fernando').
  * 'Jph' = Joseph | 'Ant.º' = Antonio | 'B.me' = Bartolomé | 'Mgl' = Miguel | 'Xptobal' = Cristóbal | 'D.ª' = Doña | 'Ju.ª' = Juana.
  * 'dho/dha' = dicho/dicha | 'fha' = fecha | 'es.no' = escribano | 'v.º' = vecino | 'p.r' = por | 'q.e' = que | 'n.ro/n.ra' = nuestro/a.
  * 'Rs vn / r.s v.on / R.s' = reales de vellón | 'mrs / mrv' = maravedíes (34 mrs = 1 real) | 'd.os' = ducados | 'th.as / tah.s' = tahúllas | 'och.s' = ochavas | 'b.s' = brazas.
  * 'morer.' = morerales/moreras | 'and.s' = andanas (camas de gusano de seda) | 'enlien.' = enlienzado/a.
- REGLA ABSOLUTA DE HONESTIDAD: NUNCA 'adivines' un nombre, fecha, cifra o linde para que cuadre. Si el trazo es ambiguo, escribe [dudoso: A/B] o [ilegible]."""

_CLIENTES_GEM = {}
_PROVS_AGOTADOS = set()
_PROVS_COOLDOWN = {}
_GEM_AGOTADOS = set()
_GEM_COOLDOWN = {}
_ULTIMO_PROVEEDOR = ""


def _limpiar(txt: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(txt or ""))
        if unicodedata.category(c) != "Mn"
    ).lower().strip()


def _split_keys(env_name: str) -> list[str]:
    if ia_comite is not None and hasattr(ia_comite, "_split_keys"):
        return ia_comite._split_keys(env_name)
    return [k.strip() for k in os.environ.get(env_name, "").split(",") if len(k.strip()) > 8]


def _cf_tokens() -> list[str]:
    if ia_comite is not None and hasattr(ia_comite, "_cf_tokens"):
        return ia_comite._cf_tokens()
    out = []
    for raw in os.environ.get("CF_API_TOKEN", "").split(","):
        s = raw.strip()
        m = re.search(r"Bearer\s+([A-Za-z0-9_.\-=]+)", s)
        tok = m.group(1).strip() if m else ("" if ("\n" in s or "{" in s) else s)
        if len(tok) > 8:
            out.append(tok)
    return out


def _descubrir_gemini(rapido: bool = False) -> list[str]:
    if ia_comite is not None and hasattr(ia_comite, "descubrir_modelos_gemini_gratis"):
        try:
            ms = ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=rapido)
            if ms:
                return list(ms)[:5]
        except Exception:
            pass
    return (
        ["gemini-3.5-flash-lite", "gemini-helium", "gemini-4-hydrogen"]
        if rapido
        else ["gemini-helium", "gemini-4-hydrogen", "gemini-3.5-flash-lite"]
    )


def _descubrir_groq(es_vision: bool) -> list[str]:
    if ia_comite is not None and hasattr(ia_comite, "descubrir_modelos_groq"):
        try:
            ms = ia_comite.descubrir_modelos_groq(es_vision=es_vision)
            if ms:
                return list(ms)[:3]
        except Exception:
            pass
    return ["qwen/qwen3.8-27b"] if es_vision else ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]


def _descubrir_nvidia() -> list[str]:
    if ia_comite is not None and hasattr(ia_comite, "descubrir_modelos_nvidia"):
        try:
            ms = ia_comite.descubrir_modelos_nvidia()
            if ms:
                return list(ms)[:2]
        except Exception:
            pass
    return ["google/gemma-4-31b-it"]


def _descubrir_openrouter(es_vision: bool) -> list[str]:
    if ia_comite is not None and hasattr(ia_comite, "descubrir_modelos_openrouter_gratis"):
        try:
            ms = ia_comite.descubrir_modelos_openrouter_gratis(es_vision=es_vision)
            if ms:
                return list(ms)[:3]
        except Exception:
            pass
    return ["google/gemma-4-31b-it:free", "openrouter/free"]


def _usa_thinking(modelo: str) -> bool:
    if ia_comite is not None and hasattr(ia_comite, "_modelo_gemini_usa_thinking"):
        return ia_comite._modelo_gemini_usa_thinking(modelo)
    ml = str(modelo or "").lower()
    return ("lite" not in ml) and (
        any(v in ml for v in ("helium", "hydrogen", "3.8", "4-", "3.7", "3.6"))
        or not bool(re.search(r"gemini-\d", ml))
    )


def _extraer_json(txt: str) -> dict | None:
    if ia_comite is not None and hasattr(ia_comite, "_extraer_json"):
        return ia_comite._extraer_json(txt)
    s = re.sub(r"<think>[\s\S]*?</think>", "", str(txt or "")).strip()
    s = re.sub(r"^```json\s*|^```\s*|```\s*$", "", s, flags=re.I | re.M).strip()
    try:
        d = json.loads(s)
        return d if isinstance(d, dict) else None
    except Exception:
        m = re.search(r"\{[\s\S]*\}", s)
        if not m:
            return None
        try:
            d = json.loads(re.sub(r",\s*([}\]])", r"\1", m.group()))
            return d if isinstance(d, dict) else None
        except Exception:
            return None


def _cliente_gem(k: str, forzar: bool = False):
    if forzar or k not in _CLIENTES_GEM:
        try:
            _CLIENTES_GEM[k] = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=45_000))
        except Exception:
            _CLIENTES_GEM[k] = genai.Client(api_key=k)
    return _CLIENTES_GEM[k]


def _extraer_texto_gemini_sin_thoughts(resp) -> str:
    txt = ""
    try:
        cands = getattr(resp, "candidates", None) or []
        if cands:
            parts = getattr(getattr(cands[0], "content", None), "parts", None) or []
            trozos = [p.text for p in parts if not getattr(p, "thought", False) and isinstance(getattr(p, "text", None), str)]
            txt = "".join(trozos).strip()
    except Exception:
        txt = ""
    if not txt:
        txt = (getattr(resp, "text", "") or "").strip()
    return txt


# ==============================================================================
# 1. LABORATORIO DE IMAGEN FORENSE PARA TINTA FERROGÁLICA (OPENCV + NUMPY)
# ==============================================================================
def _decodificar_bgr(img_bytes: bytes) -> np.ndarray | None:
    if not img_bytes:
        return None
    return cv2.imdecode(np.frombuffer(img_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)


def _codificar_jpg(mat: np.ndarray, max_lado: int = 2200, calidad: int = 92) -> bytes:
    h, w = mat.shape[:2]
    if max(h, w) > max_lado:
        esc = float(max_lado) / float(max(h, w))
        mat = cv2.resize(mat, (max(1, int(w * esc)), max(1, int(h * esc))), interpolation=cv2.INTER_AREA)
    ok, enc = cv2.imencode(".jpg", mat, [int(cv2.IMWRITE_JPEG_QUALITY), calidad])
    return enc.tobytes() if ok else b""


def corregir_inclinacion_folio(img_bgr: np.ndarray, max_grados: float = 5.5) -> np.ndarray:
    """Corrige inclinación de renglones manuscritos usando varianza de proyección horizontal."""
    try:
        h, w = img_bgr.shape[:2]
        esc = min(1.0, 900.0 / float(max(h, w)))
        small = cv2.resize(img_bgr, (max(1, int(w * esc)), max(1, int(h * esc))))
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        # Recorta bordes de encuadernación para no sesgar el ángulo
        g_crop = gray[int(gray.shape[0] * 0.08):int(gray.shape[0] * 0.92), int(gray.shape[1] * 0.08):int(gray.shape[1] * 0.92)]
        if g_crop.size < 400:
            return img_bgr
        bw = cv2.adaptiveThreshold(g_crop, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 12)
        # Conecta ligeramente letras en la misma línea
        bw = cv2.dilate(bw, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 1)), iterations=1)
        ch, cw = bw.shape
        centro = (cw / 2.0, ch / 2.0)

        mejor_ang, mejor_var = 0.0, float(np.var(np.sum(bw > 0, axis=1)))
        for ang in np.arange(-max_grados, max_grados + 0.01, 0.5):
            if abs(ang) < 0.25:
                continue
            M = cv2.getRotationMatrix2D(centro, float(ang), 1.0)
            rot = cv2.warpAffine(bw, M, (cw, ch), flags=cv2.INTER_NEAREST, borderValue=0)
            var = float(np.var(np.sum(rot > 0, axis=1)))
            if var > mejor_var * 1.005:
                mejor_var = var
                mejor_ang = float(ang)

        if abs(mejor_ang) >= 0.5:
            M_full = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), mejor_ang, 1.0)
            borde = tuple(int(x) for x in np.median(img_bgr.reshape(-1, 3), axis=0))
            return cv2.warpAffine(img_bgr, M_full, (w, h), flags=cv2.INTER_CUBIC, borderValue=borde)
    except Exception:
        pass
    return img_bgr


def suprimir_sangrado_y_amarilleo(img_bgr: np.ndarray) -> np.ndarray:
    """Aplana iluminación/amarilleo y atenúa sangrado del reverso preservando color de tinta."""
    try:
        lab = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        bg = cv2.GaussianBlur(l_ch, (0, 0), sigmaX=31, sigmaY=31)
        l_norm = cv2.divide(l_ch, np.maximum(bg, 95), scale=244)
        # Atenúa trazos muy tenues del reverso (muy cerca del blanco) sin tocar tinta real
        l_f = l_norm.astype(np.float32)
        l_f = np.where(l_f > 218.0, np.clip(218.0 + (l_f - 218.0) * 1.45, 0, 255), l_f)
        l_fin = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8)).apply(l_f.astype(np.uint8))
        # Desatura suavemente el papel amarillo para mejorar lectura visual
        a_soft = cv2.addWeighted(a_ch, 0.55, np.full_like(a_ch, 128), 0.45, 0)
        b_soft = cv2.addWeighted(b_ch, 0.50, np.full_like(b_ch, 128), 0.50, 0)
        return cv2.cvtColor(cv2.merge([l_fin, a_soft, b_soft]), cv2.COLOR_LAB2BGR)
    except Exception:
        return img_bgr


def binarizar_sauvola_suave(img_bgr: np.ndarray, window: int = 41, k: float = 0.20) -> np.ndarray:
    """Binarización local de Sauvola vectorizada + mezcla suave con gris normalizado para tinta ferrogálica."""
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if img_bgr.ndim == 3 else img_bgr.copy()
    try:
        den = cv2.fastNlMeansDenoising(gray, None, h=5, templateWindowSize=7, searchWindowSize=21)
        bg = cv2.morphologyEx(den, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (39, 39)))
        norm = cv2.divide(den, np.maximum(bg, 90), scale=250).astype(np.float32)

        w_odd = window if window % 2 == 1 else window + 1
        mean = cv2.boxFilter(norm, cv2.CV_32F, (w_odd, w_odd))
        sq_mean = cv2.boxFilter(norm * norm, cv2.CV_32F, (w_odd, w_odd))
        std = np.sqrt(np.maximum(sq_mean - mean * mean, 0.0))
        thresh = mean * (1.0 + k * ((std / 128.0) - 1.0))

        sauv = np.where(norm > thresh, 255.0, 0.0).astype(np.uint8)
        clahe_g = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8)).apply(norm.astype(np.uint8))
        # Conserva gradiente real de pluma (no convierte rasgos finos en manchas binarias)
        mezcla = cv2.addWeighted(clahe_g, 0.58, sauv, 0.42, 0)
        return cv2.cvtColor(mezcla, cv2.COLOR_GRAY2BGR)
    except Exception:
        return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def generar_tiras_hd_solapadas(img_bgr: np.ndarray, n_tiras: int = 3, max_ancho: int = 2200) -> list[tuple[str, bytes]]:
    """Corta el folio en tiras horizontales solapadas de alta resolución para no perder ligaduras ni cifras."""
    h, w = img_bgr.shape[:2]
    if h < 900:
        return [("folio completo", _codificar_jpg(img_bgr, max_lado=max_ancho, calidad=92))]
    if n_tiras == 3:
        franjas = [
            ("tira 1/3 cabecera", 0.0, 0.40),
            ("tira 2/3 cuerpo", 0.32, 0.72),
            ("tira 3/3 cierre/cifras", 0.62, 1.0),
        ]
    else:
        franjas = [
            ("tira 1/2 mitad superior", 0.0, 0.56),
            ("tira 2/2 mitad inferior", 0.44, 1.0),
        ]
    out = []
    for etq, r0, r1 in franjas:
        y0, y1 = max(0, int(h * r0)), min(h, int(h * r1))
        if y1 - y0 < 120:
            continue
        jb = _codificar_jpg(img_bgr[y0:y1, :], max_lado=max_ancho, calidad=92)
        if jb:
            out.append((etq, jb))
    return out


def preparar_paquete_forense_folio(img_bytes: bytes) -> dict:
    """Devuelve variantes forenses + tiras HD solapadas de un único sub-folio."""
    orig_bgr = _decodificar_bgr(img_bytes)
    if orig_bgr is None:
        return {"ok": False, "orig_jpg": img_bytes, "lab_jpg": img_bytes, "sauv_jpg": img_bytes, "tiras_lab": [("folio", img_bytes)], "tiras_sauv": [("folio", img_bytes)], "bgr_deskew": None}

    deskew_bgr = corregir_inclinacion_folio(orig_bgr)
    lab_bgr = suprimir_sangrado_y_amarilleo(deskew_bgr)
    sauv_bgr = binarizar_sauvola_suave(deskew_bgr)
    n_tiras = 3 if deskew_bgr.shape[0] >= 1350 else 2

    return {
        "ok": True,
        "bgr_deskew": deskew_bgr,
        "orig_jpg": _codificar_jpg(deskew_bgr, max_lado=2300, calidad=90),
        "lab_jpg": _codificar_jpg(lab_bgr, max_lado=2300, calidad=91),
        "sauv_jpg": _codificar_jpg(sauv_bgr, max_lado=2300, calidad=90),
        "tiras_lab": generar_tiras_hd_solapadas(lab_bgr, n_tiras=n_tiras, max_ancho=2200),
        "tiras_sauv": generar_tiras_hd_solapadas(sauv_bgr, n_tiras=n_tiras, max_ancho=2200),
    }


def ejecutar_kraken_con_lineas(img_bytes: bytes, modelo_path: str) -> tuple[str, list[dict]]:
    """Ejecuta Kraken HTR guardando cajas de línea para zoom selectivo en nombres, fechas y cifras."""
    if not modelo_path or not img_bytes:
        return "", []
    try:
        from kraken.lib import models as k_models
        from kraken import blla as k_blla, rpred as k_rpred
        net = getattr(ejecutar_kraken_con_lineas, "_net_cache", None)
        net_path = getattr(ejecutar_kraken_con_lineas, "_net_path", "")
        if net is None or net_path != modelo_path:
            net = k_models.load_any(modelo_path)
            ejecutar_kraken_con_lineas._net_cache = net
            ejecutar_kraken_con_lineas._net_path = modelo_path
        with Image.open(io.BytesIO(img_bytes)) as raw_im:
            im = ImageOps.exif_transpose(raw_im).convert("RGB")
        seg = k_blla.segment(im)
        lineas_info = []
        textos = []
        for rec in k_rpred.rpred(net, im, seg):
            pred = str(getattr(rec, "prediction", "") or "").strip()
            if not pred:
                continue
            textos.append(pred)
            poly = getattr(rec, "line", None) or getattr(rec, "boundary", None)
            bbox = None
            if poly:
                try:
                    xs = [p[0] for p in poly]
                    ys = [p[1] for p in poly]
                    bbox = (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys)))
                except Exception:
                    bbox = None
            lineas_info.append({"texto": pred, "bbox": bbox})
        return "\n".join(textos)[:6500], lineas_info
    except Exception:
        return "", []


def recortar_lineas_criticas_zoom(img_bgr: np.ndarray | None, lineas_info: list[dict], max_recortes: int = 3) -> list[tuple[str, bytes]]:
    """Recorta con lupa líneas que contengan cifras, nombres, linderos, seda o materiales escultóricos."""
    if img_bgr is None or not lineas_info:
        return []
    h, w = img_bgr.shape[:2]
    rx_crit = re.compile(
        r"(?:\d|sal[czr]ill|nicol|franc|juan|dionisi|damic|patric|taib|taiv|vallej|alcaraz|roque|"
        r"real|mrs|maraved|ducad|tah[uú]|ochav|var[ao]|palmo|linda|levant|ponient|mediod|nort|"
        r"acequi|urdienc|covatill|cobatill|churr|vinader|morer|seda|andan|barrac|enlien|vestir|t[uú]nic|mant|pean|herod|crod)",
        re.I,
    )
    cand = [li for li in lineas_info if li.get("bbox") and rx_crit.search(li.get("texto", ""))]
    # Agrupa líneas cercanas para dar contexto vertical (hasta 2–3 renglones por recorte)
    recortes = []
    for li in cand[:max_recortes * 2]:
        if len(recortes) >= max_recortes:
            break
        x0, y0, x1, y1 = li["bbox"]
        pad_y = max(28, int((y1 - y0) * 1.4))
        pad_x = max(24, int(w * 0.04))
        cy0, cy1 = max(0, y0 - pad_y), min(h, y1 + pad_y)
        cx0, cx1 = max(0, x0 - pad_x), min(w, x1 + pad_x)
        if cy1 - cy0 < 40 or cx1 - cx0 < 120:
            continue
        crop = img_bgr[cy0:cy1, cx0:cx1]
        if crop.shape[1] < 1100:
            esc = min(2.0, 1400.0 / float(crop.shape[1]))
            crop = cv2.resize(crop, (int(crop.shape[1] * esc), int(crop.shape[0] * esc)), interpolation=cv2.INTER_CUBIC)
        jb = _codificar_jpg(crop, max_lado=1800, calidad=93)
        if jb:
            recortes.append((li["texto"][:60], jb))
    return recortes


# ==============================================================================
# 2. CASCADA MULTI-IA DE 8 PROVEEDORES + GEMINI-HELIUM + MEDIA_RESOLUTION_HIGH
# ==============================================================================
def llamar_ia_forense(
    prompt: str,
    imagenes: list[bytes] | None = None,
    json_mode: bool = False,
    preferir_distinto_de: str = "",
    temperatura: float = 0.0,
    max_tokens: int = 4500,
    turno_offset: int = 0,
    rapido: bool = False,
) -> tuple[str, str]:
    """Llamada multi-imagen / texto usando los 8 proveedores gratuitos y gemini-helium."""
    global _ULTIMO_PROVEEDOR
    imgs = [b for b in (imagenes or []) if b][:4]
    es_vis = bool(imgs)

    def _intentar_gemini(excluir: str) -> tuple[str, str]:
        keys = _split_keys("GEMINI_API_KEY")
        if not keys:
            return "", ""
        mods = _descubrir_gemini(rapido=rapido)
        for mod in mods:
            tag = f"gemini/{mod}"
            if excluir and tag == excluir:
                continue
            for step in range(len(keys)):
                idx_k = (turno_offset + step) % len(keys)
                if (idx_k, mod) in _GEM_AGOTADOS or time.time() < _GEM_COOLDOWN.get((idx_k, mod), 0):
                    continue
                k = keys[idx_k]
                try:
                    cl = _cliente_gem(k)
                    parts = [types.Part.from_bytes(data=b, mime_type="image/jpeg") for b in imgs] + [prompt]
                    cfg_kw = {"temperature": temperatura, "max_output_tokens": max_tokens}
                    if json_mode:
                        cfg_kw["response_mime_type"] = "application/json"
                    usa_think = _usa_thinking(mod)
                    if usa_think and hasattr(types, "ThinkingConfig"):
                        cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                    if es_vis and (usa_think or any(v in mod.lower() for v in ("3.", "4-", "5-"))):
                        cfg_kw["media_resolution"] = "MEDIA_RESOLUTION_HIGH"
                    try:
                        resp = cl.models.generate_content(model=mod, contents=parts, config=types.GenerateContentConfig(**cfg_kw))
                    except Exception as e_in:
                        msg_in = str(e_in).lower()
                        if "closed" in msg_in:
                            resp = _cliente_gem(k, forzar=True).models.generate_content(model=mod, contents=parts, config=types.GenerateContentConfig(**cfg_kw))
                        elif any(x in msg_in for x in ("media_resolution", "mediaresolution", "thinking", "400", "unsupported", "invalid")):
                            cfg_kw.pop("media_resolution", None)
                            cfg_kw.pop("thinking_config", None)
                            resp = cl.models.generate_content(model=mod, contents=parts, config=types.GenerateContentConfig(**cfg_kw))
                        else:
                            raise
                    txt = _extraer_texto_gemini_sin_thoughts(resp)
                    if txt:
                        _ULTIMO_PROVEEDOR = tag
                        time.sleep(1.2)
                        return txt, tag
                except Exception as e:
                    err = str(e)
                    err_l = err.lower()
                    print(f"   [Grafología {tag} k{idx_k}] {err[:110]}")
                    if any(c in err for c in ("401", "402", "403", "API_KEY_INVALID")):
                        for m_all in mods:
                            _GEM_AGOTADOS.add((idx_k, m_all))
                    elif any(c in err for c in ("404", "410", "NOT_FOUND")):
                        _GEM_AGOTADOS.add((idx_k, mod))
                        break
                    elif any(c in err for c in ("429", "RESOURCE_EXHAUSTED")):
                        if any(x in err_l for x in ("perday", "per_day", "daily", "limit: 0")):
                            _GEM_AGOTADOS.add((idx_k, mod))
                        else:
                            _GEM_COOLDOWN[(idx_k, mod)] = time.time() + 60
                    elif any(c in err for c in ("408", "500", "502", "503", "504", "timeout", "unavailable")):
                        _GEM_COOLDOWN[(idx_k, mod)] = time.time() + 40
        return "", ""

    def _intentar_externos(excluir: str) -> tuple[str, str]:
        cf_acc = os.environ.get("CF_ACCOUNT_ID", "").strip()
        provs = [
            ("Groq", "https://api.groq.com/openai/v1/chat/completions", _split_keys("GROQ_API_KEY"), _descubrir_groq(es_vis), True),
            ("NVIDIA", "https://integrate.api.nvidia.com/v1/chat/completions", _split_keys("NVIDIA_API_KEY"), ["google/gemma-4-31b-it"] if es_vis else _descubrir_nvidia(), False),
            ("Cohere", "https://api.cohere.ai/compatibility/v1/chat/completions", _split_keys("COHERE_API_KEY"), ["command-a-vision-07-2025"] if es_vis else ["command-a-03-2025"], False),
            ("SambaNova", "https://api.sambanova.ai/v1/chat/completions", _split_keys("SAMBANOVA_API_KEY"), [] if es_vis else ["gpt-oss-120b", "Meta-Llama-3.3-70B-Instruct"], False),
            ("Mistral", "https://api.mistral.ai/v1/chat/completions", _split_keys("MISTRAL_API_KEY"), [] if es_vis else ["mistral-small-latest", "mistral-medium-latest"], True),
            ("Cloudflare", f"https://api.cloudflare.com/client/v4/accounts/{cf_acc}/ai/v1/chat/completions" if cf_acc else "", _cf_tokens(), [] if es_vis else ["@cf/openai/gpt-oss-120b", "@cf/meta/llama-3.3-70b-instruct-fp8-fast"], False),
            ("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", _split_keys("OPENROUTER_API_KEY"), _descubrir_openrouter(es_vis), False),
        ]
        ahora = time.time()
        imgs_ext = imgs[:2] if es_vis else []
        for prov, url, tokens, mods, use_j in provs:
            if not url or not tokens or not mods:
                continue
            for tok in tokens:
                kh = hashlib.md5(tok.encode("utf-8")).hexdigest()[:8]
                cid = (prov, kh)
                if cid in _PROVS_AGOTADOS or ahora < _PROVS_COOLDOWN.get(cid, 0):
                    continue
                for mod in mods:
                    tag = f"{prov.lower()}/{mod}"
                    if excluir and tag == excluir:
                        continue
                    try:
                        if es_vis:
                            content = [{"type": "text", "text": prompt}] + [
                                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64.b64encode(b).decode('utf-8')}"}}
                                for b in imgs_ext
                            ]
                        else:
                            content = prompt
                        pay = {
                            "model": mod,
                            "temperature": temperatura,
                            "max_tokens": min(max_tokens, 4096),
                            "messages": [{"role": "user", "content": content}],
                        }
                        if json_mode and use_j:
                            pay["response_format"] = {"type": "json_object"}
                        if prov == "Groq" and es_vis and "qwen" in mod.lower():
                            pay["reasoning_effort"] = "none"
                        hdrs = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
                        if prov == "OpenRouter":
                            hdrs["X-Title"] = "Estudio Salzillo Grafologia"
                        r = requests.post(url, headers=hdrs, json=pay, timeout=(10, 42))
                        if r.status_code == 400 and ("response_format" in pay or "reasoning_effort" in pay):
                            pay.pop("response_format", None)
                            pay.pop("reasoning_effort", None)
                            r = requests.post(url, headers=hdrs, json=pay, timeout=(10, 42))
                        if r.status_code == 200:
                            data = r.json() if (r.text or "").strip().startswith("{") else {}
                            ch = data.get("choices") or []
                            raw_c = ((ch[0].get("message") or {}).get("content") or "") if ch else ""
                            if isinstance(raw_c, list):
                                raw_c = "\n".join(str(x.get("text") or "") for x in raw_c if isinstance(x, dict))
                            txt = re.sub(r"<think>[\s\S]*?</think>", "", str(raw_c)).strip()
                            if txt:
                                _ULTIMO_PROVEEDOR = tag
                                return txt, tag
                        elif r.status_code in (401, 402, 403):
                            _PROVS_AGOTADOS.add(cid)
                            break
                        elif r.status_code in (429, 500, 502, 503, 504):
                            _PROVS_COOLDOWN[cid] = time.time() + 45
                            break
                    except Exception as e_ext:
                        print(f"   [Grafología {tag}] {str(e_ext)[:95]}")
                        _PROVS_COOLDOWN[cid] = time.time() + 30
                        break
        return "", ""

    orden = (
        (_intentar_externos, _intentar_gemini)
        if preferir_distinto_de.startswith("gemini/")
        else (_intentar_gemini, _intentar_externos)
    )
    for fn in orden:
        txt, tag = fn(preferir_distinto_de)
        if txt:
            return txt, tag
    if preferir_distinto_de:
        for fn in orden:
            txt, tag = fn("")
            if txt:
                return txt, tag
    return "", ""


# ==============================================================================
# 3. DETECCIÓN DE DISCREPANCIAS Y TRAMPAS PALEOGRÁFICAS
# ==============================================================================
def detectar_trampas_paleograficas(texto: str, anio_doc: int = 0) -> list[str]:
    norm = _limpiar(texto)
    alertas = []
    for pat, aviso in TRAMPAS_PALEOGRAFICAS_MURCIA:
        if re.search(pat, norm):
            if "nicol" in pat and 0 < anio_doc <= 1727:
                continue
            alertas.append(aviso)
    return alertas


def comparar_lecturas_ciegas(lect_a: str, lect_b: str, htr: str = "", anio_doc: int = 0) -> dict:
    """Detecta divergencias en cifras, fechas, nombres y palabras clave entre dos lecturas independientes."""
    def _tokens_criticos(s: str) -> dict:
        sn = _limpiar(s)
        return {
            "cifras": sorted(set(re.findall(r"\b\d{1,5}(?:[.,]\d{1,3})?\b", sn)))[:25],
            "fechas": sorted(set(re.findall(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{4}\b|\b1[678]\d{2}\b", sn)))[:12],
            "nombres_may": sorted(set(re.findall(r"\b(?:D\.?n?|D\.ª|Doña|Don|San|Santa|Pago\s+de|Calle\s+de|Parroquia\s+de)\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,}(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,})?", s or "")))[:20],
        }

    sim_ab = (
        round(rf_fuzz.token_set_ratio(_limpiar(lect_a), _limpiar(lect_b)) / 100.0, 2)
        if (rf_fuzz is not None and lect_a and lect_b)
        else (round(difflib.SequenceMatcher(None, _limpiar(lect_a), _limpiar(lect_b)).ratio(), 2) if (lect_a and lect_b) else 0.0)
    )
    ta, tb = _tokens_criticos(lect_a), _tokens_criticos(lect_b)
    dif_cifras = sorted(set(ta["cifras"]) ^ set(tb["cifras"]))[:10]
    dif_fechas = sorted(set(ta["fechas"]) ^ set(tb["fechas"]))[:8]
    dif_nombres = sorted(set(ta["nombres_may"]) ^ set(tb["nombres_may"]))[:10]

    # Líneas/frases con etiquetas de duda explícita
    dudas_explic = re.findall(r"\[(?:dudoso|ilegible|\?)[^\]]{0,60}\]", f"{lect_a}\n{lect_b}", re.I)[:12]
    trampas = detectar_trampas_paleograficas(f"{lect_a}\n{lect_b}\n{htr}", anio_doc=anio_doc)

    return {
        "similitud": sim_ab,
        "dif_cifras": dif_cifras,
        "dif_fechas": dif_fechas,
        "dif_nombres": dif_nombres,
        "dudas_explicitas": dudas_explic,
        "trampas": trampas,
        "requiere_arbitraje": bool(
            (lect_a and lect_b and sim_ab < 0.84)
            or dif_cifras
            or dif_fechas
            or dif_nombres
            or dudas_explic
            or trampas
        ),
    }


# ==============================================================================
# 4. CONSEJO DE 4 ESPECIALISTAS EN GRAFOLOGÍA Y PALEOGRAFÍA FORENSE
# ==============================================================================
def descifrar_folios_forense(doc: dict, imgs_raw: list[bytes], inicio: float, sb_ctx: dict) -> tuple[str, list[bytes]]:
    """
    Reemplazo avanzado compatible con salzillo_bot.py / salzillo_agentes.py:
    - Procesa 1 sub-folio a la vez en TIRAS HD SOLAPADAS (no mezcla 2 folios encogidos).
    - Ejecuta lectura ciega dual (LAB vs Sauvola+Kraken HTR) con proveedores distintos.
    - Detecta conflictos/trampas y convoca al Juez Grafólogo Arbitral CON VISIÓN (folio + zoom).
    - Deja metadatos estructurados en sb_ctx['ultimo_informe_grafologia'].
    """
    sb_ctx["ultimo_descifrado_completo"] = False
    sb_ctx["ultimo_informe_grafologia"] = {"folios": [], "requiere_revision_humana": False, "alertas": []}
    if not imgs_raw:
        return "", []

    dividir_fn = sb_ctx["dividir_si_doble_folio"]
    blanco_fn = sb_ctx["pagina_parece_en_blanco"]
    max_seg = int(sb_ctx.get("max_seg", 560))
    modelo_kraken = sb_ctx.get("modelo_kraken_path", "")
    glosario = sb_ctx.get("glosario", "")
    anio_doc = int(doc.get("anio") or 0) if str(doc.get("anio") or "").isdigit() else 0

    sub_folios = []
    imgs_muestra = []
    for idx, img_pag in enumerate(imgs_raw, start=1):
        for etq_sub, img_orig in dividir_fn(img_pag):
            if blanco_fn(img_orig):
                print(f"   -> [Grafología] Folio {idx}/{len(imgs_raw)} ({etq_sub}): en blanco, omitido.")
                continue
            paq = preparar_paquete_forense_folio(img_orig)
            if len(imgs_muestra) < 6:
                imgs_muestra.append(paq["lab_jpg"])
            htr_txt, htr_lineas = "", []
            if modelo_kraken and len(sub_folios) < 5 and (max_seg - (time.time() - inicio)) > 160:
                htr_txt, htr_lineas = ejecutar_kraken_con_lineas(paq["sauv_jpg"], modelo_kraken)
            elif "ejecutar_kraken_htr" in sb_ctx and len(sub_folios) < 4 and (max_seg - (time.time() - inicio)) > 160:
                htr_txt = sb_ctx["ejecutar_kraken_htr"](paq["sauv_jpg"])
            sub_folios.append({
                "etiqueta": f"FOLIO {idx}/{len(imgs_raw)} ({etq_sub})",
                "paq": paq,
                "htr_txt": htr_txt,
                "htr_lineas": htr_lineas,
            })

    if not sub_folios:
        sb_ctx["ultimo_descifrado_completo"] = True
        return "", imgs_muestra

    bloques_salida = []
    cortado = False
    es_doc_largo = len(sub_folios) > 4
    informe = sb_ctx["ultimo_informe_grafologia"]

    for f_idx, sf in enumerate(sub_folios):
        if (time.time() - inicio) > (max_seg - 55):
            print("   ⏱️ [Grafología] Margen de tiempo alcanzado; deteniendo antes de agotar el turno.")
            cortado = True
            break

        paq = sf["paq"]
        etq = sf["etiqueta"]
        htr_txt = sf["htr_txt"]

        # --- ESPECIALISTA 1: PALEÓGRAFO DIPLOMÁTICO (TIRAS HD LAB) ---
        imgs_e1 = [jb for _, jb in paq["tiras_lab"][:3]]
        p_e1 = (
            f"Eres el PALEÓGRAFO DIPLOMÁTICO #1 especialista en protocolos notariales de Murcia (s. XVIII).\n"
            f"Signatura: {doc['signatura']} | Año catálogo: {doc['anio']} | {etq}\n"
            f"Recibes {len(imgs_e1)} TIRAS HORIZONTALES SOLAPADAS EN ALTA RESOLUCIÓN (de arriba abajo).\n"
            f"{GUIA_GRAFOLOGIA_XVIII}\n{glosario}\n\n"
            "INSTRUCCIONES:\n"
            "1. Lee línea por línea respetando el orden de las tiras (omite el solapamiento repetido entre tiras).\n"
            "2. Produce TRANSCRIPCIÓN DIPLOMÁTICA LITERAL (conserva abreviaturas y ortografía original: dho, fha, rs vn, mrs, Salcillo/Salzillo).\n"
            "3. Presta máxima atención a: fecha exacta, escribano, nombres propios de otorgantes y parientes (Nicolás, Isabel Alcaraz, Francisco, Juana Taibilla/Taivilla/Vallejos, Patricio, José Antonio, Inés, Francisca, Dionisio, Roque López), ubicación literal, LOS 4 LINDEROS, acequias, cifras en reales/maravedíes/tahúllas, seda/morerales/andanas y materiales escultóricos (talla/de vestir/enlienzada/telas/colores/peana).\n"
            "4. Si un trazo es ambiguo escribe [dudoso: A/B] o [ilegible]. PROHIBIDO inventar."
        )
        lect_1, prov_1 = llamar_ia_forense(p_e1, imagenes=imgs_e1, json_mode=False, temperatura=0.0, max_tokens=4500, turno_offset=f_idx)
        print(f"   -> [Especialista 1 Diplomático] {etq}: {len(lect_1)} chars ({prov_1 or 'sin respuesta'})")

        # --- ESPECIALISTA 2: GRAFÓLOGO TINTA FERROGÁLICA (SAUVOLA + HTR, PROVEEDOR DISTINTO) ---
        lect_2, prov_2 = "", ""
        if (not es_doc_largo or f_idx < 3) and (max_seg - (time.time() - inicio)) > 95:
            imgs_e2 = [jb for _, jb in paq["tiras_sauv"][:2]] if (len(paq["tiras_sauv"]) > 2 and es_doc_largo) else [jb for _, jb in paq["tiras_sauv"][:3]]
            p_e2 = (
                f"Eres el GRAFÓLOGO #2 (lectura independiente sobre tinta ferrogálica realzada con Sauvola).\n"
                f"Signatura: {doc['signatura']} | Año: {doc['anio']} | {etq}\n"
                f"{GUIA_GRAFOLOGIA_XVIII}\n"
                + (f"Apoyo automático Kraken HTR (puede tener erratas, la tinta manda):\n{htr_txt[:2600]}\n\n" if htr_txt else "")
                + "Realiza una LECTURA CIEGA INDEPENDIENTE enfocada en:\n"
                "1) Nombres propios exactos (diferenciar Fran.co vs Juan, Dionisio vs Damicio, Nicolás vs otros).\n"
                "2) Calles, plazuelas, pagos, parroquias, acequias y LOS 4 LINDEROS.\n"
                "3) TODAS las fechas, cifras monetarias (reales/maravedíes/ducados) y medidas (tahúllas/ochavas/varas/palmos).\n"
                "4) Términos de seda/morerales (andanas, simiente, hoja) o escultura/vestimenta (talla, vestir, lienzo, seda, color, peana).\n"
                "Marca [dudoso: A/B] o [ilegible] ante cualquier duda."
            )
            lect_2, prov_2 = llamar_ia_forense(
                p_e2, imagenes=imgs_e2, json_mode=False,
                preferir_distinto_de=prov_1, temperatura=0.0, max_tokens=3600, turno_offset=f_idx + 1,
            )
            print(f"   -> [Especialista 2 Grafólogo] {etq}: {len(lect_2)} chars ({prov_2 or 'omitido/fallo'})")

        # --- ESPECIALISTA 3: RECONCILIADOR DE DISCREPANCIAS ---
        diag = comparar_lecturas_ciegas(lect_1, lect_2, htr=htr_txt, anio_doc=anio_doc)
        if diag["trampas"]:
            informe["alertas"].extend([f"{etq}: {t}" for t in diag["trampas"]])

        # --- ESPECIALISTA 4: JUEZ GRAFÓLOGO ARBITRAL (VISIÓN OBLIGATORIA SI HAY CONFLICTO O DUDA) ---
        texto_final_folio = lect_1 or lect_2 or htr_txt or "[Sin lectura]"
        confianza_folio = "MEDIA" if (lect_1 and not lect_2) else "ALTA"
        disputas_log = ""

        if diag["requiere_arbitraje"] and (max_seg - (time.time() - inicio)) > 80:
            recortes_zoom = recortar_lineas_criticas_zoom(paq["bgr_deskew"], sf["htr_lineas"], max_recortes=2)
            imgs_juez = [paq["lab_jpg"]] + [jb for _, jb in recortes_zoom]
            if not recortes_zoom and paq["tiras_lab"]:
                imgs_juez.append(paq["tiras_lab"][0][1])

            p_juez = (
                f"Eres el JUEZ GRAFÓLOGO ARBITRAL SUPREMO. Resuelve conflictos mirando DIRECTAMENTE la tinta del facsímil original"
                f"{' y sus recortes con lupa' if recortes_zoom else ''}.\n"
                f"Signatura: {doc['signatura']} | Año: {doc['anio']} | {etq}\n"
                f"{GUIA_GRAFOLOGIA_XVIII}\n\n"
                f"DISCREPANCIAS DETECTADAS:\n"
                f"- Similitud entre lecturas: {diag['similitud']}\n"
                f"- Cifras divergentes: {', '.join(diag['dif_cifras']) or 'ninguna'}\n"
                f"- Fechas divergentes: {', '.join(diag['dif_fechas']) or 'ninguna'}\n"
                f"- Nombres divergentes: {', '.join(diag['dif_nombres']) or 'ninguna'}\n"
                f"- Dudas marcadas: {', '.join(diag['dudas_explicitas'][:6]) or 'ninguna'}\n"
                f"- Alertas paleográficas históricas: {' | '.join(diag['trampas']) or 'ninguna'}\n\n"
                f"LECTURA #1 ({prov_1}):\n{lect_1[:4200]}\n\n"
                f"LECTURA #2 ({prov_2}):\n{lect_2[:3500]}\n\n"
                'DEVUELVE SOLO JSON VÁLIDO:\n'
                '{"transcripcion_diplomatica":"...","transcripcion_normalizada":"...","confianza_global":"ALTA|MEDIA|DUDOSA",'
                '"disputas_resueltas":[{"punto":"...","veredicto":"...","confianza":"ALTA|MEDIA|DUDOSA"}],'
                '"entidades_clave":{"nombres_propios":[],"toponimos":[],"acequias":[],"importes":[],"senales_seda":[],"senales_escultura":[]},'
                '"requiere_revision_humana":false}'
            )
            raw_j, prov_j = llamar_ia_forense(
                p_juez, imagenes=imgs_juez, json_mode=True,
                preferir_distinto_de=prov_2 or prov_1, temperatura=0.0, max_tokens=4500, turno_offset=f_idx + 2,
            )
            dj = _extraer_json(raw_j)
            if isinstance(dj, dict) and (dj.get("transcripcion_normalizada") or dj.get("transcripcion_diplomatica")):
                td = str(dj.get("transcripcion_diplomatica") or "").strip()
                tn = str(dj.get("transcripcion_normalizada") or "").strip()
                confianza_folio = str(dj.get("confianza_global") or "MEDIA").upper()
                res_disp = dj.get("disputas_resueltas") or []
                if isinstance(res_disp, list) and res_disp:
                    disputas_log = "\n".join(
                        f"- {d.get('punto','')}: {d.get('veredicto','')} [{d.get('confianza','?')}]"
                        for d in res_disp if isinstance(d, dict)
                    )
                texto_final_folio = (
                    (f"=== {etq} [CONSENSO GRAFOLÓGICO: {confianza_folio} | Juez: {prov_j}] ===\n")
                    + (f"[EDICIÓN NORMALIZADA]\n{tn}\n\n" if tn else "")
                    + (f"[TRANSCRIPCIÓN DIPLOMÁTICA LITERAL]\n{td}\n\n" if td else "")
                    + (f"[DICTAMEN ARBITRAL DE TRAZOS]\n{disputas_log}" if disputas_log else "")
                ).strip()
                if dj.get("requiere_revision_humana") or confianza_folio == "DUDOSA":
                    informe["requiere_revision_humana"] = True
                print(f"   -> [Juez Grafólogo] {etq}: {confianza_folio} ({prov_j}, disputas={len(res_disp)})")
            else:
                informe["requiere_revision_humana"] = True
                texto_final_folio = (
                    f"=== {etq} [SIN ARBITRAJE FINAL — REVISAR] ===\n{lect_1}\n\n"
                    + (f"--- [SEGUNDA LECTURA GRAFÓLOGO] ---\n{lect_2}" if lect_2 else "")
                ).strip()
        else:
            cab = f"=== {etq} [LECTURA CONSENSUADA sim={diag['similitud']} | {prov_1}" + (f" + {prov_2}" if prov_2 else "") + "] ==="
            texto_final_folio = f"{cab}\n{lect_1}" + (f"\n\n--- [COTEJO GRAFÓLOGO #2] ---\n{lect_2}" if (lect_2 and diag["similitud"] < 0.92) else "")

        informe["folios"].append({
            "etiqueta": etq,
            "prov_1": prov_1,
            "prov_2": prov_2,
            "similitud": diag["similitud"],
            "confianza": confianza_folio,
            "trampas": diag["trampas"],
        })
        bloques_salida.append(texto_final_folio)

    sb_ctx["ultimo_descifrado_completo"] = (not cortado) and bool(bloques_salida)
    return "\n\n".join(bloques_salida), imgs_muestra
