"""Módulo de Paleografía y Grafología Forense (Libro 2 — Francisco Salzillo).

Incluye:
- Laboratorio OpenCV (deskew con hook opcional `sbrunner/deskew`, supresión sangrado LAB,
  chroma ferrogálica, Sauvola).
- Cascada multi-IA actualizada (dic 2026): Gemini, Groq (sin modelos deprecados),
  Cerebras (opcional), Z.AI (sin doble espera), NVIDIA NIM (GLM-5.3-Flash / Qwen4 / Gemma-4),
  Cohere, SambaNova, Cloudflare Workers AI, OpenRouter y Mistral.
- Presupuesto de tiempo por llamada (`max_total_s`), cooldown escalonado real, descarte de
  modelos 404/410, reintento compacto ante HTTP 413 y logging HTTP completo redactado.
- Frontera IA anti prompt-injection (`ecosistema_contratos`) y consejo de 4 especialistas.
"""

from __future__ import annotations

import base64
import difflib
import hashlib
import importlib
import importlib.util
import io
import json
import os
import re
import time
import unicodedata

import cv2
import numpy as np
import requests
from google import genai
from google.genai import types
from PIL import Image, ImageOps

from ecosistema_contratos import (
    construir_prompt_fuente_cerrada,
    delimitar_datos_externos,
    redactar_secretos,
    url_publica_segura,
)

try:
    import ia_comite
except Exception:
    ia_comite = None

try:
    from rapidfuzz import fuzz as rf_fuzz
except Exception:
    rf_fuzz = None


TRAMPAS_PALEOGRAFICAS_MURCIA: tuple[tuple[str, str], ...] = (
    (r"\bdamicio\b", "Posible confusión cursiva de «Dionisio» (u otro hermano Salzillo). Verificar 1ª sílaba en el facsímil."),
    (r"\bxavera\b|\bjaviera\b|\btheresa\b|\bteresa\b", "Verificar en comparecencia/firmas si pone «Xavera/Javiera» o «Theresa/Teresa»."),
    (r"\bcrodes\b", "Posible mala lectura de «Herodes» (H enlazada confundida con C)."),
    (r"\bsalrillo\b|\bsaltillo\b|\bsalsillo\b|\bsarzillo\b|\bzarcillo\b|\bsalcillo\b|\bsarcillo\b", "Variante gráfica de época o errata OCR de «Salzillo» — verificar apellido en tinta."),
    (r"\bvrouenca\b|\bvadienca\b|\burdrenca\b|\burdienca\b|\bhurrenca\b|\bburdignia\b|\balurdinca\b|\bardienca\b|\bvidienca\b|\bhuendierca\b|\bvdienda\b", "Posible variante de pago «La Urdienca». Confirmar vocales iniciales en tinta."),
    (r"\btinader\b|\bbinaza\b", "Posible confusión V/T/B con «Vinader» (Plazuela de Vinader)."),
    (r"\bnorinca\b|\bcardenca\b", "Comprobar en la tinta si lee «Ñora», «Ñorica» o «Urdienca» (no confundir con El Palmar)."),
    (r"\balguaras\b|\balquazar\b", "Posible confusión de «Alguazas» o «Alquázar»."),
    (r"\bcorarillas\b|\bcoratillas\b|\bportillas\b|\bcovatillar?\b", "Posible variante/error de «Cobatillas»."),
    (r"\bcathalica\b|\bchatalina\b|\bcachalina\b", "Grafía antigua o confusión de «Santa Catalina»."),
    (r"\bd\.?n?\s*juan\s+sal[czr]illo\b|\bjuan\s+sal[czr]illo\b", "ALERTA DE NOMBRE: comprobar en tinta si pone «Juan» o abreviatura de «Fran.co» (Francisco) / «Dionisio»."),
    (r"\bnicol[aá]s\s+sal[czr]illo\b", "ALERTA CRONOLÓGICA: Nicolás Salzillo murió en 1727; verificar si el trazo dice Francisco o cita herencia."),
    (r"\btaivilla\b|\btaybilla\b|\btayuilla\b|\btaibilla\b", "Apellido de Juana Taibilla/Taivilla: respetar grafía exacta de la tinta."),
    (r"\blarahiche\b|\bzarayche\b|\bzarauche\b", "Variante s. XVIII de «Zaraíche» (acequia/pago)."),
)

GUIA_GRAFOLOGIA_XVIII = """GUÍA DE GRAFOLOGÍA Y ABREVIATURAS NOTARIALES (MURCIA, S. XVIII):
- Rasgos cursivos: 's' larga (ſ) ≠ 'f'/'l'; 'b'/'v' intercambiables; 'c'/'ç'/'z' intercambiables; 'H' mayúscula fluida ≠ 'C'.
- Abreviaturas: Fran.co/D.n Franco = Francisco (NO Juan); Jph = Joseph; Ant.º = Antonio; B.me = Bartolomé; Ju.ª = Juana; dho/dha = dicho/a; fha = fecha; es.no = escribano; v.º = vecino; ttº = testamento.
- FÓRMULA DE ESCRIBANO: busca siempre al inicio ('En la ciudad de Murcia...') o al pie ('Ante mí [Nombre]') el nombre real del escribano.
- Moneda/medidas: rs vn / R.s = reales de vellón; mrs = maravedíes (34 mrs = 1 real); d.os = ducados; tahúllas, ochavas, brazas, varas, palmos; andanas (camas gusano seda).
- HONESTIDAD ABSOLUTA: NO omitas ninguna línea ni cláusula. Si un trazo es ambiguo escribe [dudoso: A/B] o [ilegible], jamás inventes ni resumas."""

_CLIENTES_GEM: dict[str, genai.Client] = {}
_PROVS_AGOTADOS: set[tuple[str, str]] = set()
_PROVS_MOD_AGOTADOS: set[tuple[str, str, str]] = set()
_PROVS_MOD_COOLDOWN: dict[tuple[str, str, str], float] = {}
_PROVS_MOD_FALLOS: dict[tuple[str, str, str], int] = {}
_GEM_AGOTADOS: set[tuple[int, str]] = set()
_GEM_COOLDOWN: dict[tuple[int, str], float] = {}
_GEM_MOD_COOLDOWN: dict[str, float] = {}
_ULTIMO_PROVEEDOR: str = ""
_KRAKEN_CACHE: dict[str, object] = {"path": "", "net": None}

# Modelos retirados conocidos (filtro defensivo frente a cachés antiguas de ia_comite)
_GROQ_DEPREC_SUBS: tuple[str, ...] = ("llama-3.3-70b-versatile", "llama-3.1-8b-instant", "qwen3.6")


def _limpiar(txt: object) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn"
    ).lower().strip()


def _limpiar_bucles_consecutivos(texto: str, max_chars: int = 14000) -> str:
    """Elimina SOLO repeticiones consecutivas degeneradas del LLM, SIN cortar el centro del protocolo."""
    s = str(texto or "").strip()
    if not s:
        return ""
    lineas_ok: list[str] = []
    prev_k = ""
    rep_seg = 0
    for lin in s.splitlines():
        ln = lin.strip()
        if not ln:
            if lineas_ok and lineas_ok[-1] != "":
                lineas_ok.append("")
            continue
        k = _limpiar(ln)[:110]
        if k == prev_k:
            rep_seg += 1
            if rep_seg >= 2:
                continue
        else:
            prev_k = k
            rep_seg = 0
        lineas_ok.append(ln)
    res = "\n".join(lineas_ok).strip()
    return res[:max_chars] if len(res) > max_chars else res


def _split_keys(env_name: str) -> list[str]:
    if ia_comite is not None and hasattr(ia_comite, "_split_keys"):
        return list(ia_comite._split_keys(env_name))
    return [k.strip() for k in os.environ.get(env_name, "").split(",") if len(k.strip()) > 8]


def _cf_tokens() -> list[str]:
    if ia_comite is not None and hasattr(ia_comite, "_cf_tokens"):
        return list(ia_comite._cf_tokens())
    out: list[str] = []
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
    base = (
        ["qwen/qwen3.8-27b"]
        if es_vision
        else ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"]
    )
    if ia_comite is not None and hasattr(ia_comite, "descubrir_modelos_groq"):
        try:
            ms = [
                str(m).strip()
                for m in (ia_comite.descubrir_modelos_groq(es_vision=es_vision) or [])
                if str(m).strip()
                and not any(dep in str(m).lower() for dep in _GROQ_DEPREC_SUBS)
            ]
            if ms:
                for b in base:
                    if b not in ms:
                        ms.append(b)
                return ms[:3]
        except Exception:
            pass
    return base


def _descubrir_nvidia(es_vision: bool = False) -> list[str]:
    if es_vision:
        return ["z-ai/glm-5.3-flash", "google/gemma-4-31b-it", "qwen/qwen4-35b-a3b"]
    out: list[str] = ["z-ai/glm-5.3-flash", "google/gemma-4-31b-it", "qwen/qwen4-35b-a3b"]
    if ia_comite is not None and hasattr(ia_comite, "descubrir_modelos_nvidia"):
        try:
            ms = ia_comite.descubrir_modelos_nvidia()
            if ms:
                for m in ms:
                    ms_s = str(m).strip()
                    if ms_s and ms_s not in out:
                        out.append(ms_s)
        except Exception:
            pass
    return out[:3]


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
        return bool(ia_comite._modelo_gemini_usa_thinking(modelo))
    ml = str(modelo or "").lower()
    return ("lite" not in ml) and (
        any(v in ml for v in ("helium", "hydrogen", "3.8", "4-", "3.7", "3.6"))
        or not bool(re.search(r"gemini-\d", ml))
    )


def _extraer_json(txt: str) -> dict | None:
    if ia_comite is not None and hasattr(ia_comite, "_extraer_json"):
        res = ia_comite._extraer_json(txt)
        return res if isinstance(res, dict) else None
    sin_think = re.sub(r"<think>[\s\S]*?</think>", "", str(txt or ""))
    s = re.sub(r"^```json\s*|^```\s*|```\s*$", "", sin_think, flags=re.I | re.M).strip()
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


def _cliente_gem(k: str, forzar: bool = False) -> genai.Client:
    if forzar or k not in _CLIENTES_GEM:
        try:
            _CLIENTES_GEM[k] = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=25_000))
        except Exception:
            _CLIENTES_GEM[k] = genai.Client(api_key=k)
    return _CLIENTES_GEM[k]


def _extraer_texto_gemini_sin_thoughts(resp: object) -> str:
    txt = ""
    try:
        cands = getattr(resp, "candidates", None) or []
        if cands:
            parts = getattr(getattr(cands[0], "content", None), "parts", None) or []
            txt = "".join(
                str(p.text)
                for p in parts
                if not getattr(p, "thought", False) and isinstance(getattr(p, "text", None), str)
            ).strip()
    except Exception:
        txt = ""
    return txt or str(getattr(resp, "text", "") or "").strip()


# ==============================================================================
# 1. LABORATORIO DE IMAGEN FORENSE (DESKEW + LAB + CHROMA FERROGÁLICA + SAUVOLA)
# ==============================================================================
def _decodificar_bgr(img_bytes: bytes) -> np.ndarray | None:
    if not img_bytes:
        return None
    return cv2.imdecode(np.frombuffer(img_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)


def _codificar_jpg(mat: np.ndarray, max_lado: int = 1900, calidad: int = 88) -> bytes:
    h, w = mat.shape[:2]
    if max(h, w) > max_lado:
        esc = float(max_lado) / float(max(h, w))
        mat = cv2.resize(
            mat,
            (max(1, int(w * esc)), max(1, int(h * esc))),
            interpolation=cv2.INTER_AREA,
        )
    ok, enc = cv2.imencode(".jpg", mat, [int(cv2.IMWRITE_JPEG_QUALITY), calidad])
    return enc.tobytes() if ok else b""


def _rotar_folio_con_borde(img_bgr: np.ndarray, angulo: float) -> np.ndarray:
    h, w = img_bgr.shape[:2]
    med = np.median(img_bgr.reshape(-1, 3), axis=0)
    borde = (float(med[0]), float(med[1]), float(med[2]))
    return cv2.warpAffine(
        img_bgr,
        cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angulo, 1.0),
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderValue=borde,
    )


def corregir_inclinacion_folio(img_bgr: np.ndarray, max_grados: float = 5.5) -> np.ndarray:
    """Usa `sbrunner/deskew` si está instalado; si no, proyección de varianza OpenCV."""
    try:
        h, w = img_bgr.shape[:2]
        esc = min(1.0, 900.0 / float(max(h, w)))
        gray = cv2.cvtColor(
            cv2.resize(img_bgr, (max(1, int(w * esc)), max(1, int(h * esc)))),
            cv2.COLOR_BGR2GRAY,
        )
        # Hook opcional a `deskew` (MIT) para detección rápida multi-ángulo.
        if importlib.util.find_spec("deskew") is not None:
            deskew_mod = importlib.import_module("deskew")
            det_fn = getattr(deskew_mod, "determine_skew", None)
            if callable(det_fn):
                ang_det = det_fn(gray)
                if isinstance(ang_det, (int, float)) and abs(float(ang_det)) >= 0.4:
                    ang_clamp = max(-max_grados, min(max_grados, float(ang_det)))
                    return _rotar_folio_con_borde(img_bgr, ang_clamp)

        g_crop = gray[
            int(gray.shape[0] * 0.08) : int(gray.shape[0] * 0.92),
            int(gray.shape[1] * 0.08) : int(gray.shape[1] * 0.92),
        ]
        if g_crop.size < 400:
            return img_bgr
        bw = cv2.dilate(
            cv2.adaptiveThreshold(
                g_crop, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 25, 12
            ),
            cv2.getStructuringElement(cv2.MORPH_RECT, (9, 1)),
            iterations=1,
        )
        ch, cw = bw.shape
        mejor_ang = 0.0
        mejor_var = float(np.var(np.sum(bw > 0, axis=1)))
        for ang in np.arange(-max_grados, max_grados + 0.01, 0.5):
            if abs(ang) < 0.25:
                continue
            rot = cv2.warpAffine(
                bw,
                cv2.getRotationMatrix2D((cw / 2.0, ch / 2.0), float(ang), 1.0),
                (cw, ch),
                flags=cv2.INTER_NEAREST,
                borderValue=(0.0,),
            )
            var = float(np.var(np.sum(rot > 0, axis=1)))
            if var > mejor_var * 1.005:
                mejor_var = var
                mejor_ang = float(ang)
        if abs(mejor_ang) >= 0.5:
            return _rotar_folio_con_borde(img_bgr, mejor_ang)
    except Exception:
        pass
    return img_bgr


def suprimir_sangrado_y_amarilleo(img_bgr: np.ndarray) -> np.ndarray:
    try:
        lab = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        bg = cv2.GaussianBlur(l_ch, (0, 0), sigmaX=31, sigmaY=31)
        l_f = cv2.divide(l_ch, np.maximum(bg, 95), scale=244).astype(np.float32)
        l_f = np.where(l_f > 218.0, np.clip(218.0 + (l_f - 218.0) * 1.45, 0, 255), l_f)
        l_fin = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 8)).apply(l_f.astype(np.uint8))
        return cv2.cvtColor(
            cv2.merge(
                [
                    l_fin,
                    cv2.addWeighted(a_ch, 0.55, np.full_like(a_ch, 128), 0.45, 0),
                    cv2.addWeighted(b_ch, 0.50, np.full_like(b_ch, 128), 0.50, 0),
                ]
            ),
            cv2.COLOR_LAB2BGR,
        )
    except Exception:
        return img_bgr


def separar_tinta_ferrogalica_chroma(img_bgr: np.ndarray) -> np.ndarray:
    """Realza tinta ferrogálica oxidada (cálida a*/b*) frente al sangrado frío del reverso."""
    try:
        lab = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
        l_ch, a_ch, _ = cv2.split(lab)
        bg_l = cv2.GaussianBlur(l_ch, (0, 0), sigmaX=35, sigmaY=35)
        l_rel = np.clip(255.0 - (bg_l - l_ch) * 1.45, 0, 255)
        a_rel = np.clip(a_ch - np.median(a_ch), -8.0, 28.0)
        l_comb = np.clip(l_rel - np.maximum(0.0, a_rel) * 2.1, 0, 255).astype(np.uint8)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(l_comb)
        return cv2.cvtColor(clahe, cv2.COLOR_GRAY2BGR)
    except Exception:
        return img_bgr


def binarizar_sauvola_suave(img_bgr: np.ndarray, window: int = 41, k: float = 0.20) -> np.ndarray:
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if img_bgr.ndim == 3 else img_bgr.copy()
    try:
        den = cv2.fastNlMeansDenoising(gray, None, h=5, templateWindowSize=7, searchWindowSize=21)
        bg = cv2.morphologyEx(den, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (39, 39)))
        norm = cv2.divide(den, np.maximum(bg, 90), scale=250).astype(np.float32)
        w_odd = window if window % 2 == 1 else window + 1
        mean = cv2.boxFilter(norm, cv2.CV_32F, (w_odd, w_odd))
        std = np.sqrt(np.maximum(cv2.boxFilter(norm * norm, cv2.CV_32F, (w_odd, w_odd)) - mean * mean, 0.0))
        sauv = np.where(norm > mean * (1.0 + k * ((std / 128.0) - 1.0)), 255.0, 0.0).astype(np.uint8)
        clahe_g = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8)).apply(norm.astype(np.uint8))
        return cv2.cvtColor(cv2.addWeighted(clahe_g, 0.56, sauv, 0.44, 0), cv2.COLOR_GRAY2BGR)
    except Exception:
        return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def generar_tiras_hd_solapadas(
    img_bgr: np.ndarray, n_tiras: int = 3, max_ancho: int = 1650
) -> list[tuple[str, bytes]]:
    h, _ = img_bgr.shape[:2]
    if h < 900:
        return [("folio completo", _codificar_jpg(img_bgr, max_lado=max_ancho, calidad=88))]
    franjas = (
        [("tira 1/3 cabecera", 0.0, 0.42), ("tira 2/3 cuerpo", 0.32, 0.74), ("tira 3/3 cierre/firmas", 0.62, 1.0)]
        if n_tiras == 3
        else [("tira 1/2 superior", 0.0, 0.58), ("tira 2/2 inferior", 0.42, 1.0)]
    )
    out: list[tuple[str, bytes]] = []
    for etq, r0, r1 in franjas:
        y0, y1 = max(0, int(h * r0)), min(h, int(h * r1))
        if y1 - y0 >= 120:
            jb = _codificar_jpg(img_bgr[y0:y1, :], max_lado=max_ancho, calidad=86)
            if jb:
                out.append((etq, jb))
    return out


def recortar_zonas_estructurales_protocolo(img_bgr: np.ndarray | None) -> list[bytes]:
    if img_bgr is None:
        return []
    h, w = img_bgr.shape[:2]
    if h < 600 or w < 400:
        return []
    crops: list[bytes] = []
    for mat in (img_bgr[0 : int(h * 0.24), :], img_bgr[int(h * 0.72) : h, int(w * 0.18) : w]):
        if mat.shape[1] < 1200:
            esc = min(1.8, 1400.0 / float(mat.shape[1]))
            mat = cv2.resize(mat, (int(mat.shape[1] * esc), int(mat.shape[0] * esc)), interpolation=cv2.INTER_CUBIC)
        jb = _codificar_jpg(mat, max_lado=1550, calidad=88)
        if jb:
            crops.append(jb)
    return crops


def preparar_paquete_forense_folio(img_bytes: bytes) -> dict:
    orig_bgr = _decodificar_bgr(img_bytes)
    if orig_bgr is None:
        return {
            "ok": False,
            "orig_jpg": img_bytes,
            "lab_jpg": img_bytes,
            "sauv_jpg": img_bytes,
            "chroma_jpg": img_bytes,
            "tiras_lab": [("folio", img_bytes)],
            "tiras_sauv": [("folio", img_bytes)],
            "bgr_deskew": None,
            "lab_bgr": None,
        }
    deskew_bgr = corregir_inclinacion_folio(orig_bgr)
    lab_bgr = suprimir_sangrado_y_amarilleo(deskew_bgr)
    chroma_bgr = separar_tinta_ferrogalica_chroma(deskew_bgr)
    sauv_bgr = binarizar_sauvola_suave(deskew_bgr)
    n_tiras = 3 if deskew_bgr.shape[0] >= 1350 else 2
    alt_bgr = cv2.addWeighted(sauv_bgr, 0.55, chroma_bgr, 0.45, 0)
    return {
        "ok": True,
        "bgr_deskew": deskew_bgr,
        "lab_bgr": lab_bgr,
        "orig_jpg": _codificar_jpg(deskew_bgr, max_lado=1900, calidad=86),
        "lab_jpg": _codificar_jpg(lab_bgr, max_lado=1900, calidad=87),
        "sauv_jpg": _codificar_jpg(sauv_bgr, max_lado=1900, calidad=87),
        "chroma_jpg": _codificar_jpg(chroma_bgr, max_lado=1900, calidad=87),
        "tiras_lab": generar_tiras_hd_solapadas(lab_bgr, n_tiras=n_tiras, max_ancho=1650),
        "tiras_sauv": generar_tiras_hd_solapadas(alt_bgr, n_tiras=n_tiras, max_ancho=1650),
    }


def ejecutar_kraken_con_lineas(img_bytes: bytes, modelo_path: str) -> tuple[str, list[dict]]:
    """Extrae texto y confianza media por línea (rec.confidences) para apuntar la lupa a líneas dudosas."""
    if not modelo_path or not img_bytes:
        return "", []
    try:
        from kraken import blla as k_blla, rpred as k_rpred
        from kraken.lib import models as k_models

        net = _KRAKEN_CACHE["net"]
        if net is None or _KRAKEN_CACHE["path"] != modelo_path:
            net = k_models.load_any(modelo_path)
            _KRAKEN_CACHE["net"] = net
            _KRAKEN_CACHE["path"] = modelo_path

        lineas_info: list[dict] = []
        textos: list[str] = []
        with Image.open(io.BytesIO(img_bytes)) as raw_im:
            orientada = ImageOps.exif_transpose(raw_im)
            base = orientada if orientada is not None else raw_im
            im = base.convert("RGB")
            try:
                seg = k_blla.segment(im)
                for rec in k_rpred.rpred(net, im, seg):
                    pred = str(getattr(rec, "prediction", "") or "").strip()
                    if not pred:
                        continue
                    textos.append(pred)
                    poly = getattr(rec, "line", None) or getattr(rec, "boundary", None)
                    bbox: tuple[int, int, int, int] | None = None
                    if poly:
                        try:
                            xs = [p[0] for p in poly]
                            ys = [p[1] for p in poly]
                            bbox = (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys)))
                        except Exception:
                            bbox = None
                    confs = getattr(rec, "confidences", None) or []
                    conf_med = float(sum(confs) / len(confs)) if confs else 1.0
                    lineas_info.append({"texto": pred, "bbox": bbox, "conf": round(conf_med, 3)})
            finally:
                im.close()
                if orientada is not None and orientada is not raw_im:
                    orientada.close()
        return "\n".join(textos)[:9500], lineas_info
    except Exception:
        return "", []


def recortar_lineas_criticas_zoom(
    img_bgr: np.ndarray | None,
    lineas_info: list[dict],
    max_recortes: int = 3,
) -> list[tuple[str, bytes]]:
    if img_bgr is None or not lineas_info:
        return []
    h, w = img_bgr.shape[:2]
    rx_crit = re.compile(
        r"(?:\d|sal[czr]ill|nicol|franc|juan|dionisi|damic|patric|xaver|javier|theres|teres|taib|taiv|vallej|alcaraz|roque|"
        r"real|mrs|maraved|ducad|tah[uú]|ochav|var[ao]|palmo|linda|levant|ponient|mediod|nort|ante\s*mi|esno|escrib|"
        r"acequi|urdienc|covatill|cobatill|churr|vinader|morer|seda|andan|barrac|enlien|vestir|t[uú]nic|mant|pean|herod|crod)",
        re.I,
    )
    crit = [
        li
        for li in lineas_info
        if li.get("bbox") and (li.get("conf", 1.0) < 0.72 or rx_crit.search(li.get("texto", "")))
    ]
    crit.sort(key=lambda li: (0 if li.get("conf", 1.0) < 0.72 else 1, li.get("conf", 1.0)))
    recortes: list[tuple[str, bytes]] = []
    for li in crit[: max_recortes * 2]:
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
            esc = min(2.0, 1350.0 / float(crop.shape[1]))
            crop = cv2.resize(
                crop,
                (int(crop.shape[1] * esc), int(crop.shape[0] * esc)),
                interpolation=cv2.INTER_CUBIC,
            )
        jb = _codificar_jpg(crop, max_lado=1550, calidad=89)
        if jb:
            recortes.append((str(li["texto"])[:60], jb))
    return recortes


# ==============================================================================
# 2. CASCADA MULTI-IA ACTUALIZADA DIC 2026 (PRESUPUESTO + COOLDOWN + LOG HTTP)
# ==============================================================================
def _recompresion_externa(img_b: bytes, max_px: int = 1350, calidad: int = 82) -> str:
    try:
        with Image.open(io.BytesIO(img_b)) as raw_im:
            orientada = ImageOps.exif_transpose(raw_im)
            base = orientada if orientada is not None else raw_im
            im = base.convert("RGB")
            try:
                if max(im.size) > max_px:
                    im.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
                with io.BytesIO() as buf:
                    im.save(buf, format="JPEG", quality=calidad, optimize=True)
                    return base64.b64encode(buf.getvalue()).decode("utf-8")
            finally:
                im.close()
                if orientada is not None and orientada is not raw_im:
                    orientada.close()
    except Exception:
        return base64.b64encode(img_b).decode("utf-8")


def _registrar_cooldown_mod(key_mod: tuple[str, str, str], retry_after: float = 0.0) -> None:
    fallos = _PROVS_MOD_FALLOS.get(key_mod, 0) + 1
    _PROVS_MOD_FALLOS[key_mod] = fallos
    if retry_after > 0:
        espera = min(900.0, max(60.0, retry_after))
    else:
        espera = min(900.0, 150.0 * (2 ** min(fallos - 1, 2)))
    _PROVS_MOD_COOLDOWN[key_mod] = time.time() + espera


def _extraer_retry_after(resp: requests.Response) -> float:
    hdr = str(resp.headers.get("Retry-After") or "").strip()
    if hdr.isdigit():
        return min(300.0, float(hdr))
    return 0.0


def llamar_ia_forense(
    prompt: str,
    imagenes: list[bytes] | None = None,
    json_mode: bool = False,
    preferir_distinto_de: str = "",
    temperatura: float = 0.0,
    max_tokens: int = 3800,
    turno_offset: int = 0,
    rapido: bool = False,
    max_total_s: float = 95.0,
) -> tuple[str, str]:
    global _ULTIMO_PROVEEDOR
    t0_call = time.time()
    deadline = t0_call + max(20.0, float(max_total_s))
    imgs = [b for b in (imagenes or []) if b][:4]
    es_vis = bool(imgs)

    def _sin_tiempo() -> bool:
        return time.time() >= deadline

    def _intentar_gemini(excluir: str) -> tuple[str, str]:
        keys = _split_keys("GEMINI_API_KEY")
        if not keys or _sin_tiempo():
            return "", ""
        mods = _descubrir_gemini(rapido=rapido)
        for mod in mods:
            if _sin_tiempo():
                break
            tag = f"gemini/{mod}"
            if (excluir and tag == excluir) or time.time() < _GEM_MOD_COOLDOWN.get(mod, 0.0):
                continue
            fallos_sat_mod = 0
            for step in range(len(keys)):
                if _sin_tiempo():
                    break
                idx_k = (turno_offset + step) % len(keys)
                if (idx_k, mod) in _GEM_AGOTADOS or time.time() < _GEM_COOLDOWN.get((idx_k, mod), 0.0):
                    continue
                k = keys[idx_k]
                try:
                    cl = _cliente_gem(k)
                    parts = [types.Part.from_bytes(data=b, mime_type="image/jpeg") for b in imgs] + [prompt]
                    cfg_kw: dict = {"temperature": temperatura, "max_output_tokens": max_tokens}
                    if json_mode:
                        cfg_kw["response_mime_type"] = "application/json"
                    usa_think = _usa_thinking(mod)
                    if usa_think and hasattr(types, "ThinkingConfig"):
                        cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                    if es_vis and (usa_think or any(v in mod.lower() for v in ("3.", "4-", "5-"))):
                        cfg_kw["media_resolution"] = "MEDIA_RESOLUTION_HIGH"
                    try:
                        resp = cl.models.generate_content(
                            model=mod, contents=parts, config=types.GenerateContentConfig(**cfg_kw)
                        )
                    except Exception as e_in:
                        msg_in = str(e_in).lower()
                        if "closed" in msg_in:
                            resp = _cliente_gem(k, forzar=True).models.generate_content(
                                model=mod, contents=parts, config=types.GenerateContentConfig(**cfg_kw)
                            )
                        elif any(
                            x in msg_in
                            for x in ("media_resolution", "mediaresolution", "thinking", "400", "unsupported", "invalid")
                        ):
                            cfg_kw.pop("media_resolution", None)
                            cfg_kw.pop("thinking_config", None)
                            resp = cl.models.generate_content(
                                model=mod, contents=parts, config=types.GenerateContentConfig(**cfg_kw)
                            )
                        else:
                            raise
                    txt = _extraer_texto_gemini_sin_thoughts(resp)
                    if txt:
                        _ULTIMO_PROVEEDOR = tag
                        time.sleep(0.5)
                        return txt, tag
                except Exception as e:
                    err = redactar_secretos(str(e))
                    err_l = err.lower()
                    print(f"   [Grafología {tag} k{idx_k}] {err[:120]}")
                    if any(c in err for c in ("401", "402", "403", "API_KEY_INVALID")):
                        for m_all in mods:
                            _GEM_AGOTADOS.add((idx_k, m_all))
                    elif any(c in err for c in ("404", "410", "NOT_FOUND")):
                        _GEM_AGOTADOS.add((idx_k, mod))
                        break
                    elif any(c in err for c in ("429", "RESOURCE_EXHAUSTED")):
                        if any(
                            x in err_l
                            for x in ("perday", "per_day", "daily", "limit: 0", "exceeded your current quota")
                        ):
                            _GEM_AGOTADOS.add((idx_k, mod))
                        else:
                            _GEM_COOLDOWN[(idx_k, mod)] = time.time() + 180.0
                        fallos_sat_mod += 1
                    elif any(
                        c in err_l
                        for c in ("408", "500", "502", "503", "504", "timeout", "timed out", "unavailable", "deadline")
                    ):
                        _GEM_COOLDOWN[(idx_k, mod)] = time.time() + 180.0
                        fallos_sat_mod += 1
                        if fallos_sat_mod >= 2:
                            _GEM_MOD_COOLDOWN[mod] = time.time() + 420.0
                            break
        return "", ""

    def _intentar_externos(excluir: str) -> tuple[str, str]:
        if _sin_tiempo():
            return "", ""
        cf_acc = os.environ.get("CF_ACCOUNT_ID", "").strip()
        provs: list[tuple[str, str, list[str], list[str], bool, tuple[float, float]]] = [
            ("Groq", "https://api.groq.com/openai/v1/chat/completions", _split_keys("GROQ_API_KEY"), _descubrir_groq(es_vis), True, (8.0, 38.0 if es_vis else 22.0)),
            ("Cerebras", "https://api.cerebras.ai/v1/chat/completions", _split_keys("CEREBRAS_API_KEY"), ["qwen-3.8-27b"] if es_vis else ["gpt-oss-120b", "qwen-3.8-27b"], False, (8.0, 28.0 if es_vis else 18.0)),
            ("Z.AI", "https://api.z.ai/api/paas/v4/chat/completions", _split_keys("ZAI_API_KEY"), ["glm-4.6v-flash"] if es_vis else ["glm-4.7-flash", "glm-4.5-flash"], True, (8.0, 38.0 if es_vis else 22.0)),
            ("NVIDIA", "https://integrate.api.nvidia.com/v1/chat/completions", _split_keys("NVIDIA_API_KEY"), _descubrir_nvidia(es_vis), False, (8.0, 40.0 if es_vis else 24.0)),
            ("Cohere", "https://api.cohere.ai/compatibility/v1/chat/completions", _split_keys("COHERE_API_KEY"), ["command-a-vision-07-2025"] if es_vis else ["command-a-03-2025"], False, (8.0, 38.0 if es_vis else 22.0)),
            ("SambaNova", "https://api.sambanova.ai/v1/chat/completions", _split_keys("SAMBANOVA_API_KEY"), [] if es_vis else ["gpt-oss-120b", "gemma-4-31b"], False, (8.0, 22.0)),
            ("Cloudflare", f"https://api.cloudflare.com/client/v4/accounts/{cf_acc}/ai/v1/chat/completions" if cf_acc else "", _cf_tokens(), ["@cf/meta/llama-3.2-11b-vision-instruct"] if es_vis else ["@cf/openai/gpt-oss-120b", "@cf/meta/llama-3.3-70b-instruct-fp8-fast"], False, (8.0, 36.0 if es_vis else 22.0)),
            ("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", _split_keys("OPENROUTER_API_KEY"), _descubrir_openrouter(es_vis), False, (8.0, 40.0 if es_vis else 24.0)),
            ("Mistral", "https://api.mistral.ai/v1/chat/completions", _split_keys("MISTRAL_API_KEY"), ["pixtral-12b-2409"] if es_vis else ["mistral-small-latest"], True, (8.0, 36.0 if es_vis else 22.0)),
        ]
        ahora = time.time()
        imgs_b64_hd = [_recompresion_externa(b, 1350, 82) for b in imgs[:2]] if es_vis else []
        imgs_b64_lig: list[str] = []

        for prov, url, tokens, mods, use_j, req_to in provs:
            if _sin_tiempo():
                break
            if not url or not tokens or not mods or not url_publica_segura(url, verificar_dns=False):
                continue
            for tok in tokens:
                if _sin_tiempo():
                    break
                key_h = hashlib.md5(tok.encode("utf-8"), usedforsecurity=False).hexdigest()[:8]
                cid = (prov, key_h)
                if cid in _PROVS_AGOTADOS:
                    continue
                for mod in mods:
                    if _sin_tiempo():
                        break
                    tag = f"{prov.lower()}/{mod}"
                    key_mod = (prov, key_h, mod)
                    if (
                        (excluir and tag == excluir)
                        or key_mod in _PROVS_MOD_AGOTADOS
                        or ahora < _PROVS_MOD_COOLDOWN.get(key_mod, 0.0)
                    ):
                        continue
                    hdrs = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
                    if prov == "OpenRouter":
                        hdrs["X-Title"] = "Estudio Salzillo Grafologia"

                    for reintento_413 in range(2):
                        imgs_use = imgs_b64_lig if (es_vis and reintento_413 > 0) else imgs_b64_hd
                        content: str | list[dict[str, object]] = (
                            [{"type": "text", "text": prompt}]
                            + [{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}} for b64 in imgs_use]
                            if es_vis
                            else prompt
                        )
                        pay: dict[str, object] = {
                            "model": mod,
                            "temperature": temperatura,
                            "max_tokens": min(max_tokens, 3600),
                            "messages": [{"role": "user", "content": content}],
                        }
                        if json_mode and use_j:
                            pay["response_format"] = {"type": "json_object"}
                        if prov == "Groq" and es_vis and "qwen" in mod.lower():
                            pay["reasoning_effort"] = "none"

                        try:
                            r = requests.post(
                                url,
                                headers=hdrs,
                                json=pay,
                                timeout=req_to,
                                allow_redirects=False,
                            )
                            if r.status_code == 400 and ("response_format" in pay or "reasoning_effort" in pay):
                                pay.pop("response_format", None)
                                pay.pop("reasoning_effort", None)
                                r = requests.post(
                                    url,
                                    headers=hdrs,
                                    json=pay,
                                    timeout=req_to,
                                    allow_redirects=False,
                                )
                            if r.status_code == 200:
                                data = r.json() if (r.text or "").strip().startswith("{") else {}
                                ch = data.get("choices") or []
                                raw_c = ((ch[0].get("message") or {}).get("content") or "") if ch else ""
                                if isinstance(raw_c, list):
                                    raw_c = "\n".join(str(x.get("text") or "") for x in raw_c if isinstance(x, dict))
                                txt = re.sub(r"<think>[\s\S]*?</think>", "", str(raw_c)).strip()
                                if txt:
                                    _PROVS_MOD_FALLOS.pop(key_mod, None)
                                    _ULTIMO_PROVEEDOR = tag
                                    return txt, tag
                                print(f"   [Grafología {tag}] HTTP 200 respuesta vacía")
                                _registrar_cooldown_mod(key_mod)
                                break

                            err_body = redactar_secretos((r.text or "").replace("\n", " "))[:140]
                            print(f"   [Grafología {tag} HTTP {r.status_code}] {err_body}")

                            if r.status_code == 413 and es_vis and reintento_413 == 0:
                                if not imgs_b64_lig:
                                    imgs_b64_lig = [_recompresion_externa(b, 1080, 74) for b in imgs[:2]]
                                continue
                            if r.status_code in (401, 402, 403):
                                _PROVS_AGOTADOS.add(cid)
                                break
                            if r.status_code in (404, 410):
                                _PROVS_MOD_AGOTADOS.add(key_mod)
                                break
                            if r.status_code in (429, 500, 502, 503, 504):
                                _registrar_cooldown_mod(key_mod, retry_after=_extraer_retry_after(r))
                                break
                            _registrar_cooldown_mod(key_mod)
                            break
                        except requests.exceptions.Timeout as e_to:
                            print(f"   [Grafología {tag}] timeout: {redactar_secretos(str(e_to))[:90]}")
                            _registrar_cooldown_mod(key_mod)
                            break
                        except Exception as e_ext:
                            print(f"   [Grafología {tag}] {redactar_secretos(str(e_ext))[:110]}")
                            _registrar_cooldown_mod(key_mod)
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
    if preferir_distinto_de and not _sin_tiempo():
        for fn in orden:
            txt, tag = fn("")
            if txt:
                return txt, tag
    return "", ""


# ==============================================================================
# 3. JUEZ DE COBERTURA DE LÍNEAS + DETECCIÓN DE DISCREPANCIAS Y TRAMPAS
# ==============================================================================
def detectar_trampas_paleograficas(texto: str, anio_doc: int = 0) -> list[str]:
    norm = _limpiar(texto)
    return [
        aviso
        for pat, aviso in TRAMPAS_PALEOGRAFICAS_MURCIA
        if re.search(pat, norm) and not ("nicol" in pat and 0 < anio_doc <= 1727)
    ]


def auditar_cobertura_lineas(texto_transcrito: str, htr_lineas: list[dict]) -> dict:
    """Juez determinista (0 tokens): detecta líneas omitidas o cifras perdidas frente a Kraken blla."""
    if not htr_lineas:
        return {"ok": True, "ratio_lineas": 1.0, "cifras_faltantes": [], "lineas_baja_conf": 0}
    n_htr = len(htr_lineas)
    n_trans = len([x for x in str(texto_transcrito or "").splitlines() if len(x.strip()) >= 8])
    ratio = round(n_trans / max(1, n_htr), 2)
    htr_full = _limpiar(" ".join(str(li.get("texto", "")) for li in htr_lineas))
    trans_norm = _limpiar(texto_transcrito)
    cifras_htr = set(re.findall(r"\b(?:1[678]\d{2}|\d{2,5})\b", htr_full))
    cifras_faltantes = sorted(c for c in cifras_htr if c not in trans_norm)[:8]
    baja_conf = sum(1 for li in htr_lineas if float(li.get("conf", 1.0)) < 0.70)
    return {
        "ok": (ratio >= 0.70 and not cifras_faltantes),
        "ratio_lineas": ratio,
        "cifras_faltantes": cifras_faltantes,
        "lineas_baja_conf": baja_conf,
    }


def comparar_lecturas_ciegas(
    lect_a: str,
    lect_b: str,
    htr: str = "",
    anio_doc: int = 0,
    htr_lineas: list[dict] | None = None,
) -> dict:
    def _tokens_criticos(s: str) -> dict[str, list[str]]:
        sn = _limpiar(s)
        return {
            "cifras": sorted(set(re.findall(r"\b\d{1,5}(?:[.,]\d{1,3})?\b", sn)))[:25],
            "fechas": sorted(set(re.findall(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{4}\b|\b1[678]\d{2}\b", sn)))[:12],
            "nombres_may": sorted(
                set(
                    re.findall(
                        r"\b(?:D\.?n?|D\.ª|Doña|Don|San|Santa|Pago\s+de|Calle\s+de|Parroquia\s+de)\s+"
                        r"[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,}(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,})?",
                        s or "",
                    )
                )
            )[:20],
        }

    sim_ab = (
        round(rf_fuzz.token_set_ratio(_limpiar(lect_a), _limpiar(lect_b)) / 100.0, 2)
        if (rf_fuzz is not None and lect_a and lect_b)
        else (
            round(difflib.SequenceMatcher(None, _limpiar(lect_a), _limpiar(lect_b)).ratio(), 2)
            if (lect_a and lect_b)
            else 0.0
        )
    )
    ta, tb = _tokens_criticos(lect_a), _tokens_criticos(lect_b)
    dif_cifras = sorted(set(ta["cifras"]) ^ set(tb["cifras"]))[:10]
    dif_fechas = sorted(set(ta["fechas"]) ^ set(tb["fechas"]))[:8]
    dif_nombres = sorted(set(ta["nombres_may"]) ^ set(tb["nombres_may"]))[:10]
    dudas_explic = re.findall(r"\[(?:dudoso|ilegible|\?)[^\]]{0,60}\]", f"{lect_a}\n{lect_b}", re.I)[:12]
    trampas = detectar_trampas_paleograficas(f"{lect_a}\n{lect_b}\n{htr}", anio_doc=anio_doc)
    cobertura = auditar_cobertura_lineas(lect_a or lect_b, htr_lineas or [])
    sin_escribano = "escribano" in _limpiar(f"{lect_a}\n{lect_b}") and bool(
        re.search(r"escribano\s*:?\s*\[?ilegible\]?", _limpiar(f"{lect_a}\n{lect_b}"))
    )

    return {
        "similitud": sim_ab,
        "dif_cifras": dif_cifras,
        "dif_fechas": dif_fechas,
        "dif_nombres": dif_nombres,
        "dudas_explicitas": dudas_explic,
        "trampas": trampas,
        "sin_escribano": sin_escribano,
        "cobertura": cobertura,
        "requiere_arbitraje": bool(
            (lect_a and lect_b and sim_ab < 0.85)
            or dif_cifras
            or dif_fechas
            or dif_nombres
            or dudas_explic
            or trampas
            or sin_escribano
            or not cobertura["ok"]
        ),
    }


# ==============================================================================
# 4. CONSEJO DE 4 ESPECIALISTAS FORENSES (SIN FALSOS CONSENSOS)
# ==============================================================================
def descifrar_folios_forense(
    doc: dict, imgs_raw: list[bytes], inicio: float, sb_ctx: dict
) -> tuple[str, list[bytes]]:
    sb_ctx["ultimo_descifrado_completo"] = False
    sb_ctx["ultimo_informe_grafologia"] = {"folios": [], "requiere_revision_humana": False, "alertas": []}
    if not imgs_raw:
        return "", []

    dividir_fn = sb_ctx["dividir_si_doble_folio"]
    blanco_fn = sb_ctx["pagina_parece_en_blanco"]
    max_seg = int(sb_ctx.get("max_seg", 560))
    modelo_kraken = str(sb_ctx.get("modelo_kraken_path", ""))
    glosario = str(sb_ctx.get("glosario", ""))
    anio_doc = int(doc.get("anio") or 0) if str(doc.get("anio") or "").isdigit() else 0

    sub_folios: list[dict] = []
    imgs_muestra: list[bytes] = []
    for idx, img_pag in enumerate(imgs_raw, start=1):
        for etq_sub, img_orig in dividir_fn(img_pag):
            if blanco_fn(img_orig):
                print(f"   -> [Grafología] Folio {idx}/{len(imgs_raw)} ({etq_sub}): en blanco, omitido.")
                continue
            paq = preparar_paquete_forense_folio(img_orig)
            if len(imgs_muestra) < 6:
                imgs_muestra.append(paq["lab_jpg"])
            htr_txt, htr_lineas = "", []
            if modelo_kraken and len(sub_folios) < 6 and (max_seg - (time.time() - inicio)) > 160:
                htr_txt, htr_lineas = ejecutar_kraken_con_lineas(paq["sauv_jpg"], modelo_kraken)
            elif "ejecutar_kraken_htr" in sb_ctx and len(sub_folios) < 5 and (max_seg - (time.time() - inicio)) > 160:
                htr_txt = str(sb_ctx["ejecutar_kraken_htr"](paq["sauv_jpg"]) or "")
            sub_folios.append(
                {
                    "etiqueta": f"FOLIO {idx}/{len(imgs_raw)} ({etq_sub})",
                    "paq": paq,
                    "htr_txt": htr_txt,
                    "htr_lineas": htr_lineas,
                }
            )

    if not sub_folios:
        sb_ctx["ultimo_descifrado_completo"] = True
        return "", imgs_muestra

    bloques_salida: list[str] = []
    cortado = False
    es_doc_largo = len(sub_folios) > 4
    informe = sb_ctx["ultimo_informe_grafologia"]

    for f_idx, sf in enumerate(sub_folios):
        if (time.time() - inicio) > (max_seg - 55):
            cortado = True
            break
        paq = sf["paq"]
        etq = str(sf["etiqueta"])
        htr_txt = str(sf["htr_txt"])
        htr_lineas = list(sf["htr_lineas"])

        imgs_e1 = [jb for _, jb in paq["tiras_lab"][:3]]
        p_e1 = (
            f"PALEÓGRAFO DIPLOMÁTICO #1 (Murcia s. XVIII). Signatura: {doc['signatura']} | Año: {doc['anio']} | {etq}.\n"
            f"Recibes {len(imgs_e1)} tiras HD solapadas de arriba abajo. {GUIA_GRAFOLOGIA_XVIII}\n{glosario}\n"
            "INSTRUCCIÓN CRÍTICA: Transcribe ÍNTEGRAMENTE LÍNEA POR LÍNEA sin resumir NI omitir una sola línea o cláusula "
            "(solo omite el solapamiento repetido entre tiras). "
            "Presta especial atención a fecha, escribano ('Ante mí...'), nombres/parentescos, 4 linderos, acequias, cifras, seda/andanas y materiales."
        )
        lect_1, prov_1 = llamar_ia_forense(
            p_e1, imagenes=imgs_e1, json_mode=False, temperatura=0.0, max_tokens=4200, turno_offset=f_idx
        )
        lect_1 = _limpiar_bucles_consecutivos(lect_1, max_chars=14000)
        print(f"   -> [Especialista 1 Diplomático] {etq}: {len(lect_1)} chars ({prov_1 or 'sin respuesta'})")

        lect_2, prov_2 = "", ""
        if (not es_doc_largo or f_idx < 3) and (max_seg - (time.time() - inicio)) > 95:
            imgs_e2 = (
                [jb for _, jb in paq["tiras_sauv"][:2]]
                if (len(paq["tiras_sauv"]) > 2 and es_doc_largo)
                else [jb for _, jb in paq["tiras_sauv"][:3]]
            )
            bloque_htr = (
                f"\nHTR auxiliar (NO confiable; la tinta manda):\n{delimitar_datos_externos('HTR_AUX', htr_txt, max_chars=3500)}\n"
                if htr_txt
                else ""
            )
            p_e2 = (
                f"GRAFÓLOGO #2 (Sauvola + Chroma ferrogálica). Signatura: {doc['signatura']} | Año: {doc['anio']} | {etq}.\n"
                f"{GUIA_GRAFOLOGIA_XVIII}{bloque_htr}"
                "LECTURA CIEGA COMPLETA (sin omitir ninguna línea): 1) Escribano ('Ante mí...') y nombres/parentescos. "
                "2) Calles/pagos/acequias y 4 linderos. 3) Fechas, cifras y medidas literales. 4) Seda/morerales/andanas o escultura/vestimenta."
            )
            lect_2, prov_2 = llamar_ia_forense(
                p_e2,
                imagenes=imgs_e2,
                json_mode=False,
                preferir_distinto_de=prov_1,
                temperatura=0.0,
                max_tokens=3600,
                turno_offset=f_idx + 1,
            )
            lect_2 = _limpiar_bucles_consecutivos(lect_2, max_chars=14000)
            print(f"   -> [Especialista 2 Grafólogo] {etq}: {len(lect_2)} chars ({prov_2 or 'omitido/fallo'})")

        diag = comparar_lecturas_ciegas(lect_1, lect_2, htr=htr_txt, anio_doc=anio_doc, htr_lineas=htr_lineas)
        if diag["trampas"]:
            informe["alertas"].extend([f"{etq}: {t}" for t in diag["trampas"]])
        if not diag["cobertura"]["ok"]:
            informe["alertas"].append(
                f"{etq}: Posible línea/cifra omitida (ratio={diag['cobertura']['ratio_lineas']}, "
                f"cifras={diag['cobertura']['cifras_faltantes']})"
            )

        texto_final_folio = lect_1 or lect_2 or htr_txt or "[Sin lectura]"
        confianza_folio = "MEDIA" if (lect_1 and not lect_2) else "ALTA"

        if diag["requiere_arbitraje"]:
            if (max_seg - (time.time() - inicio)) > 80:
                recortes_zoom = recortar_lineas_criticas_zoom(paq["bgr_deskew"], htr_lineas, max_recortes=2)
                imgs_juez = [paq["lab_jpg"]] + [jb for _, jb in recortes_zoom]
                if len(imgs_juez) < 3:
                    for z in recortar_zonas_estructurales_protocolo(paq.get("lab_bgr")):
                        if len(imgs_juez) < 4:
                            imgs_juez.append(z)
                if len(imgs_juez) == 1 and paq["tiras_lab"]:
                    imgs_juez.append(paq["tiras_lab"][0][1])

                p_juez = construir_prompt_fuente_cerrada(
                    (
                        f"JUEZ GRAFÓLOGO ARBITRAL. Resuelve conflictos y recupera líneas omitidas mirando la TINTA del facsímil y lupas.\n"
                        f"Signatura: {doc['signatura']} | Año: {doc['anio']} | {etq}\n{GUIA_GRAFOLOGIA_XVIII}\n"
                        f"COBERTURA: ratio={diag['cobertura']['ratio_lineas']} | cifras_faltantes={diag['cobertura']['cifras_faltantes']} | "
                        f"baja_conf_kraken={diag['cobertura']['lineas_baja_conf']}\n"
                        f"DISCREPANCIAS: sim={diag['similitud']} | cifras={diag['dif_cifras']} | fechas={diag['dif_fechas']} | "
                        f"nombres={diag['dif_nombres']} | dudas={diag['dudas_explicitas'][:6]} | trampas={diag['trampas']}"
                    ),
                    [
                        (f"LECTURA_1_{prov_1 or 'A'}", lect_1, 6500),
                        (f"LECTURA_2_{prov_2 or 'B'}", lect_2, 5500),
                    ],
                    'SOLO JSON: {"transcripcion_diplomatica":"ÍNTEGRA sin omitir líneas","transcripcion_normalizada":"...","escribano_detectado":"...","confianza_global":"ALTA|MEDIA|DUDOSA","disputas_resueltas":[{"punto":"...","veredicto":"...","confianza":"ALTA|MEDIA|DUDOSA"}],"requiere_revision_humana":false}',
                )
                raw_j, prov_j = llamar_ia_forense(
                    p_juez,
                    imagenes=imgs_juez,
                    json_mode=True,
                    preferir_distinto_de=prov_2 or prov_1,
                    temperatura=0.0,
                    max_tokens=4400,
                    turno_offset=f_idx + 2,
                )
                dj = _extraer_json(raw_j)
                if isinstance(dj, dict) and (dj.get("transcripcion_normalizada") or dj.get("transcripcion_diplomatica")):
                    td = str(dj.get("transcripcion_diplomatica") or "").strip()
                    tn = str(dj.get("transcripcion_normalizada") or "").strip()
                    escr_d = str(dj.get("escribano_detectado") or "").strip()
                    confianza_folio = str(dj.get("confianza_global") or "MEDIA").upper()
                    disp_txt = "\n".join(
                        f"- {d.get('punto', '')}: {d.get('veredicto', '')} [{d.get('confianza', '?')}]"
                        for d in (dj.get("disputas_resueltas") or [])
                        if isinstance(d, dict)
                    )
                    texto_final_folio = (
                        f"=== {etq} [CONSENSO GRAFOLÓGICO: {confianza_folio} | Juez: {prov_j} | cob={diag['cobertura']['ratio_lineas']}] ===\n"
                        + (f"Escribano verificado: {escr_d}\n" if escr_d else "")
                        + (f"[EDICIÓN NORMALIZADA]\n{tn}\n\n" if tn else "")
                        + (f"[TRANSCRIPCIÓN DIPLOMÁTICA LITERAL]\n{td}\n\n" if td else "")
                        + (f"[DICTAMEN ARBITRAL]\n{disp_txt}" if disp_txt else "")
                    ).strip()
                    if dj.get("requiere_revision_humana") or confianza_folio == "DUDOSA" or not diag["cobertura"]["ok"]:
                        informe["requiere_revision_humana"] = True
                    print(
                        f"   -> [Juez Grafólogo] {etq}: {confianza_folio} ({prov_j}, cob={diag['cobertura']['ratio_lineas']})"
                    )
                else:
                    informe["requiere_revision_humana"] = True
                    texto_final_folio = (
                        f"=== {etq} [SIN ARBITRAJE FINAL — REVISAR] ===\n{lect_1}\n\n"
                        + (f"--- [COTEJO #2] ---\n{lect_2}" if lect_2 else "")
                    )
            else:
                informe["requiere_revision_humana"] = True
                confianza_folio = "DUDOSA"
                texto_final_folio = (
                    f"=== {etq} [PENDIENTE ARBITRAJE — TOPE TIEMPO | cob={diag['cobertura']['ratio_lineas']}] ===\n{lect_1}\n\n"
                    + (f"--- [COTEJO #2] ---\n{lect_2}" if lect_2 else "")
                )
        else:
            texto_final_folio = (
                f"=== {etq} [LECTURA CONSENSUADA sim={diag['similitud']} | cob={diag['cobertura']['ratio_lineas']} | {prov_1}] ===\n{lect_1}"
            )

        informe["folios"].append(
            {
                "etiqueta": etq,
                "prov_1": prov_1,
                "prov_2": prov_2,
                "similitud": diag["similitud"],
                "cobertura": diag["cobertura"]["ratio_lineas"],
                "confianza": confianza_folio,
                "trampas": diag["trampas"],
            }
        )
        bloques_salida.append(texto_final_folio)

    sb_ctx["ultimo_descifrado_completo"] = (not cortado) and bool(bloques_salida)
    return "\n\n".join(bloques_salida), imgs_muestra
