"""Módulo de Paleografía y Grafología Forense v2 (Libro 2 — Francisco Salzillo).

Incluye:
- Laboratorio OpenCV con 4 revelados forenses complementarios:
  1) LAB con supresión de sangrado y amarilleo.
  2) Chroma ferrogálica (tinta oxidada frente al sangrado del reverso).
  3) Sauvola híbrido (binarización adaptativa + CLAHE).
  4) Black-Hat morfológico + gamma suave + enfoque (tinta tenue desvaída).
- Zoom 2.5× selectivo sobre líneas críticas Kraken o franjas/cierres notariales.
- Detector determinista de `[ilegible]` y folios finales faltantes (ej. 4..N en NOT,2887).
- Especialista Rescatador Forense de `[ilegible]` y Folios Finales con doble lectura ciega
  en proveedores distintos y freno anti-invención (mantiene `[ilegible]` si la tinta no se distingue).
- Cascada multi-IA actualizada (dic 2026) con presupuesto de tiempo, cooldown escalonado real,
  descarte de modelos 404/410, reintento compacto ante HTTP 413 y logging redactado.
- Compatible con Python 3.12+, ruff y Astral ty 1.0 (cero Any y cero # type: ignore).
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
from collections.abc import Callable, Iterable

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

_RE_ILEGIBLE_EXPLICITO = re.compile(r"\[(?:ilegible|dudoso|\?)[^\]]{0,80}\]", re.IGNORECASE)
_RE_FOLIO_CABECERA = re.compile(
    r"===\s*FOLIO\s+(\d+)\s*/\s*(\d+)(?:\s*\(([^)]*)\))?",
    re.IGNORECASE,
)
_RE_MARCA_FALLO_FOLIO = re.compile(
    r"\[(?:Sin lectura|PENDIENTE ARBITRAJE|SIN ARBITRAJE FINAL)",
    re.IGNORECASE,
)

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


def _mod_opcional(nombre: str) -> object | None:
    if importlib.util.find_spec(nombre) is None:
        return None
    try:
        return importlib.import_module(nombre)
    except Exception:
        return None


def _safe_int(valor: object, default: int = 0) -> int:
    if isinstance(valor, bool):
        return default
    if isinstance(valor, (int, float)):
        return int(valor)
    m = re.search(r"-?\d+", str(valor or ""))
    return int(m.group(0)) if m is not None else default


def _safe_float(valor: object, default: float = 0.0) -> float:
    if isinstance(valor, bool):
        return default
    if isinstance(valor, (int, float)):
        return float(valor)
    try:
        return float(str(valor or "").replace(",", ".").strip())
    except ValueError:
        return default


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
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "_split_keys", None) if ia_mod is not None else None
    if callable(fn):
        res: object = fn(env_name)
        if isinstance(res, list):
            return [str(x).strip() for x in res if str(x).strip()]
    return [k.strip() for k in os.environ.get(env_name, "").split(",") if len(k.strip()) > 8]


def _cf_tokens() -> list[str]:
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "_cf_tokens", None) if ia_mod is not None else None
    if callable(fn):
        res: object = fn()
        if isinstance(res, list):
            return [str(x).strip() for x in res if str(x).strip()]
    out: list[str] = []
    for raw in os.environ.get("CF_API_TOKEN", "").split(","):
        s = raw.strip()
        m = re.search(r"Bearer\s+([A-Za-z0-9_.\-=]+)", s)
        tok = m.group(1).strip() if m is not None else ("" if ("\n" in s or "{" in s) else s)
        if len(tok) > 8:
            out.append(tok)
    return out


def _descubrir_gemini(rapido: bool = False) -> list[str]:
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "descubrir_modelos_gemini_gratis", None) if ia_mod is not None else None
    if callable(fn):
        try:
            ms: object = fn(rapido_primero=rapido)
            if isinstance(ms, list) and ms:
                return [str(x).strip() for x in ms if str(x).strip()][:5]
        except Exception as e:
            print(f"   [salzillo_grafologia L193] {type(e).__name__}: {str(e)[:60]}")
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
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "descubrir_modelos_groq", None) if ia_mod is not None else None
    if callable(fn):
        try:
            ms_raw: object = fn(es_vision=es_vision)
            if isinstance(ms_raw, list):
                ms = [
                    str(m).strip()
                    for m in ms_raw
                    if str(m).strip() and not any(dep in str(m).lower() for dep in _GROQ_DEPREC_SUBS)
                ]
                if ms:
                    for b in base:
                        if b not in ms:
                            ms.append(b)
                    return ms[:3]
        except Exception as e:
            print(f"   [salzillo_grafologia L224] {type(e).__name__}: {str(e)[:60]}")
    return base


def _descubrir_nvidia(es_vision: bool = False) -> list[str]:
    out: list[str] = ["z-ai/glm-5.3-flash", "google/gemma-4-31b-it", "qwen/qwen4-35b-a3b"]
    if es_vision:
        return out
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "descubrir_modelos_nvidia", None) if ia_mod is not None else None
    if callable(fn):
        try:
            ms_raw: object = fn()
            if isinstance(ms_raw, list):
                for m in ms_raw:
                    ms_s = str(m).strip()
                    if ms_s and ms_s not in out:
                        out.append(ms_s)
        except Exception as e:
            print(f"   [salzillo_grafologia L243] {type(e).__name__}: {str(e)[:60]}")
    return out[:3]


def _descubrir_openrouter(es_vision: bool) -> list[str]:
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "descubrir_modelos_openrouter_gratis", None) if ia_mod is not None else None
    if callable(fn):
        try:
            ms_raw: object = fn(es_vision=es_vision)
            if isinstance(ms_raw, list) and ms_raw:
                return [str(m).strip() for m in ms_raw if str(m).strip()][:3]
        except Exception as e:
            print(f"   [salzillo_grafologia L256] {type(e).__name__}: {str(e)[:60]}")
    return ["google/gemma-4-31b-it:free", "openrouter/free"]


def _usa_thinking(modelo: str) -> bool:
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "_modelo_gemini_usa_thinking", None) if ia_mod is not None else None
    if callable(fn):
        try:
            return bool(fn(modelo))
        except Exception as e:
            print(f"   [salzillo_grafologia L267] {type(e).__name__}: {str(e)[:60]}")
    ml = str(modelo or "").lower()
    return ("lite" not in ml) and (
        any(v in ml for v in ("helium", "hydrogen", "3.8", "4-", "3.7", "3.6"))
        or not bool(re.search(r"gemini-\d", ml))
    )


def _extraer_json(txt: str) -> dict[str, object] | None:
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "_extraer_json", None) if ia_mod is not None else None
    if callable(fn):
        try:
            res: object = fn(txt)
            if isinstance(res, dict):
                return {str(k): v for k, v in res.items()}
        except Exception as e:
            print(f"   [salzillo_grafologia L284] {type(e).__name__}: {str(e)[:60]}")
    sin_think = re.sub(r"<think>[\s\S]*?</think>", "", str(txt or ""))
    s = re.sub(r"^```json\s*|^```\s*|```\s*$", "", sin_think, flags=re.I | re.M).strip()
    try:
        d: object = json.loads(s)
        return {str(k): v for k, v in d.items()} if isinstance(d, dict) else None
    except Exception:
        m = re.search(r"\{[\s\S]*\}", s)
        if m is None:
            return None
        try:
            d2: object = json.loads(re.sub(r",\s*([}\]])", r"\1", m.group()))
            return {str(k): v for k, v in d2.items()} if isinstance(d2, dict) else None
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
        cands = getattr(resp, "candidates", None)
        if isinstance(cands, list) and cands:
            content = getattr(cands[0], "content", None)
            parts = getattr(content, "parts", None)
            if isinstance(parts, list):
                txt = "".join(
                    str(getattr(p, "text", ""))
                    for p in parts
                    if not getattr(p, "thought", False) and isinstance(getattr(p, "text", None), str)
                ).strip()
    except Exception:
        txt = ""
    return txt or str(getattr(resp, "text", "") or "").strip()


# ==============================================================================
# 1. LABORATORIO DE IMAGEN FORENSE (4 REVELADOS + DESKEW + ZOOM 2.5×)
# ==============================================================================
def _decodificar_bgr(img_bytes: bytes) -> np.ndarray | None:
    if not img_bytes:
        return None
    arr = np.frombuffer(img_bytes, dtype=np.uint8)
    decoded = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    return decoded if isinstance(decoded, np.ndarray) else None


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
    """Usa `deskew` si está instalado; si no, proyección de varianza OpenCV."""
    try:
        h, w = img_bgr.shape[:2]
        esc = min(1.0, 900.0 / float(max(h, w)))
        gray = cv2.cvtColor(
            cv2.resize(img_bgr, (max(1, int(w * esc)), max(1, int(h * esc)))),
            cv2.COLOR_BGR2GRAY,
        )
        deskew_mod = _mod_opcional("deskew")
        det_fn = getattr(deskew_mod, "determine_skew", None) if deskew_mod is not None else None
        if callable(det_fn):
            ang_det: object = det_fn(gray)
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
            if abs(float(ang)) < 0.25:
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
    except Exception as e:
        print(f"   [salzillo_grafologia L415] {type(e).__name__}: {str(e)[:60]}")
    return img_bgr


def suprimir_sangrado_y_amarilleo(img_bgr: np.ndarray) -> np.ndarray:
    """Revelado #1: normalización LAB con supresión de sangrado y amarilleo."""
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
    """Revelado #2: realza tinta ferrogálica oxidada (cálida a*) frente al sangrado frío del reverso."""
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
    """Revelado #3: binarización adaptativa Sauvola mezclada con CLAHE."""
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


def realzar_tinta_tenue_blackhat(img_bgr: np.ndarray) -> np.ndarray:
    """Revelado #4: morfología Black-Hat + gamma suave + máscara de enfoque para trazos desvaídos."""
    try:
        gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if img_bgr.ndim == 3 else img_bgr.copy()
        kernel_bh = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (29, 29))
        bh = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, kernel_bh)
        bh_norm = np.empty_like(bh)
        cv2.normalize(bh, bh_norm, 0, 255, cv2.NORM_MINMAX)
        inv_bh = cv2.subtract(np.full_like(bh_norm, 255), bh_norm)
        norm_f = np.clip(inv_bh.astype(np.float32) / 255.0, 0.0, 1.0)
        gamma_u8 = np.clip(np.power(norm_f, 1.28) * 255.0, 0.0, 255.0).astype(np.uint8)
        bg = cv2.GaussianBlur(gray, (0, 0), sigmaX=27, sigmaY=27)
        base_norm = cv2.divide(gray, np.maximum(bg, 85), scale=248)
        blend = cv2.addWeighted(gamma_u8, 0.62, base_norm, 0.38, 0)
        blur_s = cv2.GaussianBlur(blend, (0, 0), sigmaX=1.1, sigmaY=1.1)
        sharp = cv2.addWeighted(blend, 1.38, blur_s, -0.38, 0)
        return cv2.cvtColor(sharp, cv2.COLOR_GRAY2BGR)
    except Exception:
        return img_bgr


def generar_cuatro_revelados_forenses(
    img_bgr: np.ndarray, *, max_lado: int = 1850, calidad: int = 87
) -> list[tuple[str, bytes]]:
    """Devuelve los 4 revelados ópticos complementarios de un folio o recorte."""
    lab_bgr = suprimir_sangrado_y_amarilleo(img_bgr)
    chroma_bgr = separar_tinta_ferrogalica_chroma(img_bgr)
    sauv_bgr = binarizar_sauvola_suave(img_bgr)
    bh_bgr = realzar_tinta_tenue_blackhat(img_bgr)
    return [
        ("1_lab_desangrado", _codificar_jpg(lab_bgr, max_lado=max_lado, calidad=calidad)),
        ("2_chroma_ferrogalica", _codificar_jpg(chroma_bgr, max_lado=max_lado, calidad=calidad)),
        ("3_sauvola_hibrido", _codificar_jpg(sauv_bgr, max_lado=max_lado, calidad=calidad)),
        ("4_blackhat_tinta_tenue", _codificar_jpg(bh_bgr, max_lado=max_lado, calidad=calidad)),
    ]


def ampliar_recorte_zoom_bgr(
    img_bgr: np.ndarray,
    y0_frac: float,
    y1_frac: float,
    x0_frac: float = 0.0,
    x1_frac: float = 1.0,
    *,
    factor: float = 2.5,
    max_lado: int = 1800,
) -> np.ndarray:
    """Recorta una región relativa y la amplía (por defecto 2.5×) con interpolación bicúbica y nitidez."""
    h, w = img_bgr.shape[:2]
    y0 = max(0, min(h - 1, int(h * y0_frac)))
    y1 = max(y0 + 1, min(h, int(h * y1_frac)))
    x0 = max(0, min(w - 1, int(w * x0_frac)))
    x1 = max(x0 + 1, min(w, int(w * x1_frac)))
    crop = img_bgr[y0:y1, x0:x1]
    ch, cw = crop.shape[:2]
    if ch < 8 or cw < 8:
        return img_bgr
    esc = min(float(factor), float(max_lado) / float(max(ch, cw)))
    if esc > 1.02:
        crop = cv2.resize(
            crop,
            (max(1, int(cw * esc)), max(1, int(ch * esc))),
            interpolation=cv2.INTER_CUBIC,
        )
    blur = cv2.GaussianBlur(crop, (0, 0), sigmaX=1.0, sigmaY=1.0)
    return cv2.addWeighted(crop, 1.28, blur, -0.28, 0)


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
            esc = min(2.5, 1450.0 / float(mat.shape[1]))
            mat = cv2.resize(mat, (int(mat.shape[1] * esc), int(mat.shape[0] * esc)), interpolation=cv2.INTER_CUBIC)
        jb = _codificar_jpg(mat, max_lado=1550, calidad=88)
        if jb:
            crops.append(jb)
    return crops


def preparar_paquete_forense_folio(img_bytes: bytes) -> dict[str, object]:
    orig_bgr = _decodificar_bgr(img_bytes)
    if orig_bgr is None:
        return {
            "ok": False,
            "orig_jpg": img_bytes,
            "lab_jpg": img_bytes,
            "sauv_jpg": img_bytes,
            "chroma_jpg": img_bytes,
            "blackhat_jpg": img_bytes,
            "tiras_lab": [("folio", img_bytes)],
            "tiras_sauv": [("folio", img_bytes)],
            "tiras_blackhat": [("folio", img_bytes)],
            "bgr_deskew": None,
            "lab_bgr": None,
            "blackhat_bgr": None,
        }
    deskew_bgr = corregir_inclinacion_folio(orig_bgr)
    lab_bgr = suprimir_sangrado_y_amarilleo(deskew_bgr)
    chroma_bgr = separar_tinta_ferrogalica_chroma(deskew_bgr)
    sauv_bgr = binarizar_sauvola_suave(deskew_bgr)
    blackhat_bgr = realzar_tinta_tenue_blackhat(deskew_bgr)
    n_tiras = 3 if deskew_bgr.shape[0] >= 1350 else 2
    alt_bgr = cv2.addWeighted(sauv_bgr, 0.55, chroma_bgr, 0.45, 0)
    return {
        "ok": True,
        "bgr_deskew": deskew_bgr,
        "lab_bgr": lab_bgr,
        "blackhat_bgr": blackhat_bgr,
        "orig_jpg": _codificar_jpg(deskew_bgr, max_lado=1900, calidad=86),
        "lab_jpg": _codificar_jpg(lab_bgr, max_lado=1900, calidad=87),
        "sauv_jpg": _codificar_jpg(sauv_bgr, max_lado=1900, calidad=87),
        "chroma_jpg": _codificar_jpg(chroma_bgr, max_lado=1900, calidad=87),
        "blackhat_jpg": _codificar_jpg(blackhat_bgr, max_lado=1900, calidad=87),
        "tiras_lab": generar_tiras_hd_solapadas(lab_bgr, n_tiras=n_tiras, max_ancho=1650),
        "tiras_sauv": generar_tiras_hd_solapadas(alt_bgr, n_tiras=n_tiras, max_ancho=1650),
        "tiras_blackhat": generar_tiras_hd_solapadas(blackhat_bgr, n_tiras=n_tiras, max_ancho=1650),
    }


def _paq_bytes(paq: dict[str, object], clave: str) -> bytes:
    val = paq.get(clave)
    return val if isinstance(val, bytes) else b""


def _paq_tiras(paq: dict[str, object], clave: str) -> list[tuple[str, bytes]]:
    raw = paq.get(clave)
    if not isinstance(raw, list):
        return []
    out: list[tuple[str, bytes]] = []
    for item in raw:
        if isinstance(item, tuple) and len(item) == 2 and isinstance(item[1], bytes):
            out.append((str(item[0]), item[1]))
    return out


def _paq_mat(paq: dict[str, object], clave: str) -> np.ndarray | None:
    val = paq.get(clave)
    return val if isinstance(val, np.ndarray) else None


def ejecutar_kraken_con_lineas(img_bytes: bytes, modelo_path: str) -> tuple[str, list[dict[str, object]]]:
    """Extrae texto y confianza media por línea (rec.confidences) para apuntar la lupa a líneas dudosas."""
    if not modelo_path or not img_bytes:
        return "", []
    blla_mod = _mod_opcional("kraken.blla")
    rpred_mod = _mod_opcional("kraken.rpred")
    models_mod = _mod_opcional("kraken.lib.models")
    seg_fn = getattr(blla_mod, "segment", None) if blla_mod is not None else None
    rpred_fn = getattr(rpred_mod, "rpred", None) if rpred_mod is not None else None
    load_fn = getattr(models_mod, "load_any", None) if models_mod is not None else None
    if not (callable(seg_fn) and callable(rpred_fn) and callable(load_fn)):
        return "", []

    try:
        net = _KRAKEN_CACHE["net"]
        if net is None or _KRAKEN_CACHE["path"] != modelo_path:
            net = load_fn(modelo_path)
            _KRAKEN_CACHE["net"] = net
            _KRAKEN_CACHE["path"] = modelo_path

        lineas_info: list[dict[str, object]] = []
        textos: list[str] = []
        with Image.open(io.BytesIO(img_bytes)) as raw_im:
            orientada = ImageOps.exif_transpose(raw_im)
            base = orientada if orientada is not None else raw_im
            im = base.convert("RGB")
            try:
                seg: object = seg_fn(im)
                preds: object = rpred_fn(net, im, seg)
                if isinstance(preds, Iterable):
                    for rec in preds:
                        pred = str(getattr(rec, "prediction", "") or "").strip()
                        if not pred:
                            continue
                        textos.append(pred)
                        poly = getattr(rec, "line", None) or getattr(rec, "boundary", None)
                        bbox: tuple[int, int, int, int] | None = None
                        if isinstance(poly, (list, tuple)) and poly:
                            try:
                                xs = [int(p[0]) for p in poly if isinstance(p, (list, tuple)) and len(p) >= 2]
                                ys = [int(p[1]) for p in poly if isinstance(p, (list, tuple)) and len(p) >= 2]
                                if xs and ys:
                                    bbox = (min(xs), min(ys), max(xs), max(ys))
                            except Exception:
                                bbox = None
                        confs_raw = getattr(rec, "confidences", None)
                        confs = (
                            [float(c) for c in confs_raw if isinstance(c, (int, float))]
                            if isinstance(confs_raw, list)
                            else []
                        )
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
    lineas_info: list[dict[str, object]],
    max_recortes: int = 3,
    factor_zoom: float = 2.5,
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
    crit: list[dict[str, object]] = [
        li
        for li in lineas_info
        if isinstance(li.get("bbox"), tuple)
        and (_safe_float(li.get("conf"), 1.0) < 0.72 or rx_crit.search(str(li.get("texto", ""))))
    ]
    crit.sort(
        key=lambda li: (
            0 if _safe_float(li.get("conf"), 1.0) < 0.72 else 1,
            _safe_float(li.get("conf"), 1.0),
        )
    )
    recortes: list[tuple[str, bytes]] = []
    for li in crit[: max_recortes * 2]:
        if len(recortes) >= max_recortes:
            break
        bbox_raw = li.get("bbox")
        if not isinstance(bbox_raw, tuple) or len(bbox_raw) != 4:
            continue
        x0, y0, x1, y1 = int(bbox_raw[0]), int(bbox_raw[1]), int(bbox_raw[2]), int(bbox_raw[3])
        pad_y = max(28, int((y1 - y0) * 1.4))
        pad_x = max(24, int(w * 0.04))
        cy0, cy1 = max(0, y0 - pad_y), min(h, y1 + pad_y)
        cx0, cx1 = max(0, x0 - pad_x), min(w, x1 + pad_x)
        if cy1 - cy0 < 40 or cx1 - cx0 < 120:
            continue
        crop = img_bgr[cy0:cy1, cx0:cx1]
        if crop.shape[1] < 1300:
            esc = min(float(factor_zoom), 1650.0 / float(crop.shape[1]))
            crop = cv2.resize(
                crop,
                (int(crop.shape[1] * esc), int(crop.shape[0] * esc)),
                interpolation=cv2.INTER_CUBIC,
            )
        jb = _codificar_jpg(crop, max_lado=1650, calidad=89)
        if jb:
            recortes.append((str(li.get("texto", ""))[:60], jb))
    return recortes


def generar_recortes_zoom_forense(
    img_bgr: np.ndarray | None,
    *,
    factor_zoom: float = 2.5,
    lineas_info: list[dict[str, object]] | None = None,
    max_recortes: int = 4,
) -> list[tuple[str, bytes]]:
    """Genera ampliaciones a 2.5× de líneas dudosas (Kraken) o bandas solapadas del folio."""
    if img_bgr is None:
        return []
    out: list[tuple[str, bytes]] = []
    if lineas_info:
        out.extend(
            recortar_lineas_criticas_zoom(
                img_bgr, lineas_info, max_recortes=min(2, max_recortes), factor_zoom=factor_zoom
            )
        )
    bandas: tuple[tuple[str, float, float, float, float], ...] = (
        ("zoom_2.5x_cabecera", 0.02, 0.30, 0.02, 0.98),
        ("zoom_2.5x_centro_sup", 0.25, 0.56, 0.02, 0.98),
        ("zoom_2.5x_centro_inf", 0.50, 0.80, 0.02, 0.98),
        ("zoom_2.5x_cierre_firmas", 0.72, 0.99, 0.05, 0.98),
    )
    for etq, y0, y1, x0, x1 in bandas:
        if len(out) >= max_recortes:
            break
        z_bgr = ampliar_recorte_zoom_bgr(img_bgr, y0, y1, x0, x1, factor=factor_zoom, max_lado=1750)
        jb = _codificar_jpg(z_bgr, max_lado=1750, calidad=88)
        if jb:
            out.append((etq, jb))
    return out[:max_recortes]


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


def _build_gemini_config(
    *,
    temperatura: float,
    max_tokens: int,
    json_mode: bool,
    usa_think: bool,
    es_vis: bool,
    mod: str,
    modo_compatible: bool = False,
) -> types.GenerateContentConfig:
    mime_json = "application/json" if json_mode else None
    think_cfg: types.ThinkingConfig | None = None
    media_res: types.MediaResolution | None = None
    if not modo_compatible:
        if usa_think and hasattr(types, "ThinkingConfig") and hasattr(types, "ThinkingLevel"):
            think_cfg = types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)
        if es_vis and (usa_think or any(v in mod.lower() for v in ("3.", "4-", "5-"))):
            if hasattr(types, "MediaResolution"):
                media_res = types.MediaResolution.MEDIA_RESOLUTION_HIGH
    return types.GenerateContentConfig(
        temperature=temperatura,
        max_output_tokens=max_tokens,
        response_mime_type=mime_json,
        thinking_config=think_cfg,
        media_resolution=media_res,
    )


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
                    parts: list[types.Part] = [
                        types.Part.from_bytes(data=b, mime_type="image/jpeg") for b in imgs
                    ]
                    parts.append(types.Part.from_text(text=prompt))
                    contenido_user = types.Content(role="user", parts=parts)
                    usa_think = _usa_thinking(mod)
                    cfg = _build_gemini_config(
                        temperatura=temperatura,
                        max_tokens=max_tokens,
                        json_mode=json_mode,
                        usa_think=usa_think,
                        es_vis=es_vis,
                        mod=mod,
                        modo_compatible=False,
                    )
                    try:
                        resp = cl.models.generate_content(model=mod, contents=contenido_user, config=cfg)
                    except Exception as e_in:
                        msg_in = str(e_in).lower()
                        if "closed" in msg_in:
                            resp = _cliente_gem(k, forzar=True).models.generate_content(
                                model=mod, contents=contenido_user, config=cfg
                            )
                        elif any(
                            x in msg_in
                            for x in ("media_resolution", "mediaresolution", "thinking", "400", "unsupported", "invalid")
                        ):
                            cfg_min = _build_gemini_config(
                                temperatura=temperatura,
                                max_tokens=max_tokens,
                                json_mode=json_mode,
                                usa_think=False,
                                es_vis=False,
                                mod=mod,
                                modo_compatible=True,
                            )
                            resp = cl.models.generate_content(model=mod, contents=contenido_user, config=cfg_min)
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
                                data=json.dumps(pay),
                                timeout=req_to,
                                allow_redirects=False,
                            )
                            if r.status_code == 400 and ("response_format" in pay or "reasoning_effort" in pay):
                                pay.pop("response_format", None)
                                pay.pop("reasoning_effort", None)
                                r = requests.post(
                                    url,
                                    headers=hdrs,
                                    data=json.dumps(pay),
                                    timeout=req_to,
                                    allow_redirects=False,
                                )
                            if r.status_code == 200:
                                data: object = r.json() if (r.text or "").strip().startswith("{") else {}
                                ch = data.get("choices") if isinstance(data, dict) else None
                                raw_c: object = ""
                                if isinstance(ch, list) and ch and isinstance(ch[0], dict):
                                    msg = ch[0].get("message")
                                    if isinstance(msg, dict):
                                        raw_c = msg.get("content") or ""
                                if isinstance(raw_c, list):
                                    raw_c = "\n".join(
                                        str(x.get("text") or "") for x in raw_c if isinstance(x, dict)
                                    )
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

    orden: tuple[Callable[[str], tuple[str, str]], Callable[[str], tuple[str, str]]] = (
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
# 3. DETECCIÓN DE [ilegible], FOLIOS TRUNCADOS, COBERTURA Y TRAMPAS
# ==============================================================================
def detectar_trampas_paleograficas(texto: str, anio_doc: int = 0) -> list[str]:
    norm = _limpiar(texto)
    return [
        aviso
        for pat, aviso in TRAMPAS_PALEOGRAFICAS_MURCIA
        if re.search(pat, norm) and not ("nicol" in pat and 0 < anio_doc <= 1727)
    ]


def parsear_folios_desde_transcripcion(texto: str) -> dict[int, str]:
    """Separa una transcripción por sus cabeceras `=== FOLIO X/Y (...) ===`."""
    s = str(texto or "").strip()
    if not s:
        return {}
    matches = list(_RE_FOLIO_CABECERA.finditer(s))
    if not matches:
        return {}
    out: dict[int, str] = {}
    for idx, m in enumerate(matches):
        f_num = _safe_int(m.group(1), 0)
        if f_num <= 0:
            continue
        ini = m.start()
        fin = matches[idx + 1].start() if (idx + 1 < len(matches)) else len(s)
        bloque = s[ini:fin].strip()
        prev = out.get(f_num, "")
        out[f_num] = f"{prev}\n\n{bloque}".strip() if prev else bloque
    return out


def detectar_zonas_ilegibles_y_truncado(texto: str, total_folios: int = 0) -> dict[str, object]:
    """Detecta de forma determinista marcas `[ilegible]`, fallos de lectura y folios faltantes."""
    s = str(texto or "")
    fragmentos = [m.group(0) for m in _RE_ILEGIBLE_EXPLICITO.finditer(s)][:40]
    folios_map = parsear_folios_desde_transcripcion(s)
    folios_leidos = sorted(folios_map.keys())
    max_visto = max(folios_leidos) if folios_leidos else 0
    total_ef = max(total_folios, max_visto)
    folios_faltantes: list[int] = []
    if total_ef > 0:
        for num in range(1, total_ef + 1):
            blk = folios_map.get(num, "")
            if not blk or _RE_MARCA_FALLO_FOLIO.search(blk):
                folios_faltantes.append(num)
    escribano_ilegible = bool(
        re.search(
            r"escribano\s*(?:verificado|detectado|notario)?\s*:\s*\[?(?:ilegible|sin lectura|dudoso)",
            _limpiar(s),
        )
    )
    return {
        "n_ilegibles": len(fragmentos),
        "fragmentos_ilegibles": fragmentos[:20],
        "folios_leidos": folios_leidos,
        "folios_faltantes": folios_faltantes,
        "total_folios": total_ef,
        "escribano_ilegible": escribano_ilegible,
        "requiere_rescate": bool(fragmentos or folios_faltantes or escribano_ilegible),
    }


def auditar_cobertura_lineas(texto_transcrito: str, htr_lineas: list[dict[str, object]]) -> dict[str, object]:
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
    baja_conf = sum(1 for li in htr_lineas if _safe_float(li.get("conf"), 1.0) < 0.70)
    return {
        "ok": (ratio >= 0.70 and not cifras_faltantes),
        "ratio_lineas": ratio,
        "cifras_faltantes": cifras_faltantes,
        "lineas_baja_conf": baja_conf,
    }


def _similitud_textos(lect_a: str, lect_b: str) -> float:
    if not (lect_a and lect_b):
        return 0.0
    na, nb = _limpiar(lect_a), _limpiar(lect_b)
    rf_mod = _mod_opcional("rapidfuzz.fuzz")
    tsr_fn = getattr(rf_mod, "token_set_ratio", None) if rf_mod is not None else None
    if callable(tsr_fn):
        try:
            return round(_safe_float(tsr_fn(na, nb), 0.0) / 100.0, 2)
        except Exception as e:
            print(f"   [salzillo_grafologia L1216] {type(e).__name__}: {str(e)[:60]}")
    return round(difflib.SequenceMatcher(None, na, nb).ratio(), 2)


def comparar_lecturas_ciegas(
    lect_a: str,
    lect_b: str,
    htr: str = "",
    anio_doc: int = 0,
    htr_lineas: list[dict[str, object]] | None = None,
) -> dict[str, object]:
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

    sim_ab = _similitud_textos(lect_a, lect_b)
    ta, tb = _tokens_criticos(lect_a), _tokens_criticos(lect_b)
    dif_cifras = sorted(set(ta["cifras"]) ^ set(tb["cifras"]))[:10]
    dif_fechas = sorted(set(ta["fechas"]) ^ set(tb["fechas"]))[:8]
    dif_nombres = sorted(set(ta["nombres_may"]) ^ set(tb["nombres_may"]))[:10]
    dudas_explic = _RE_ILEGIBLE_EXPLICITO.findall(f"{lect_a}\n{lect_b}")[:12]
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
            or not bool(cobertura["ok"])
        ),
    }


def _dividir_subfolios_paquetes(
    imgs_raw: list[bytes],
    inicio: float,
    sb_ctx: dict[str, object],
    *,
    con_htr: bool = True,
) -> tuple[list[dict[str, object]], list[bytes]]:
    dividir_raw = sb_ctx.get("dividir_si_doble_folio")
    blanco_raw = sb_ctx.get("pagina_parece_en_blanco")
    htr_raw = sb_ctx.get("ejecutar_kraken_htr")
    max_seg = _safe_int(sb_ctx.get("max_seg"), 560)
    modelo_kraken = str(sb_ctx.get("modelo_kraken_path") or "")

    sub_folios: list[dict[str, object]] = []
    imgs_muestra: list[bytes] = []
    for idx, img_pag in enumerate(imgs_raw, start=1):
        pares: list[tuple[str, bytes]] = []
        if callable(dividir_raw):
            res_d: object = dividir_raw(img_pag)
            if isinstance(res_d, list):
                for el in res_d:
                    if isinstance(el, tuple) and len(el) == 2 and isinstance(el[1], bytes):
                        pares.append((str(el[0]), el[1]))
        if not pares:
            pares = [("folio único", img_pag)]

        for etq_sub, img_orig in pares:
            es_bl = bool(blanco_raw(img_orig)) if callable(blanco_raw) else False
            if es_bl:
                print(f"   -> [Grafología] Folio {idx}/{len(imgs_raw)} ({etq_sub}): en blanco, omitido.")
                continue
            paq = preparar_paquete_forense_folio(img_orig)
            lab_jpg = _paq_bytes(paq, "lab_jpg")
            if len(imgs_muestra) < 6 and lab_jpg:
                imgs_muestra.append(lab_jpg)
            htr_txt = ""
            htr_lineas: list[dict[str, object]] = []
            if con_htr and (max_seg - (time.time() - inicio)) > 160:
                sauv_jpg = _paq_bytes(paq, "sauv_jpg")
                if modelo_kraken and len(sub_folios) < 6:
                    htr_txt, htr_lineas = ejecutar_kraken_con_lineas(sauv_jpg, modelo_kraken)
                    if not str(htr_txt or "").strip():
                        try:
                            import herramientas_respaldo as _hr
                            htr_txt = _hr.ocr_surya_imagen(sauv_jpg)
                        except Exception:
                            htr_txt = ""
                elif callable(htr_raw) and len(sub_folios) < 5:
                    htr_txt = str(htr_raw(sauv_jpg) or "")
                    if not htr_txt.strip():
                        try:
                            import herramientas_respaldo as _hr
                            htr_txt = _hr.ocr_surya_imagen(sauv_jpg)
                        except Exception:
                            htr_txt = ""
            sub_folios.append(
                {
                    "indice_pag": idx,
                    "etiqueta": f"FOLIO {idx}/{len(imgs_raw)} ({etq_sub})",
                    "paq": paq,
                    "htr_txt": htr_txt,
                    "htr_lineas": htr_lineas,
                }
            )
    return sub_folios, imgs_muestra


# ==============================================================================
# 4. CONSEJO DE 4 ESPECIALISTAS FORENSES (SIN FALSOS CONSENSOS)
# ==============================================================================
def descifrar_folios_forense(
    doc: dict[str, object],
    imgs_raw: list[bytes],
    inicio: float,
    sb_ctx: dict[str, object],
) -> tuple[str, list[bytes]]:
    sb_ctx["ultimo_descifrado_completo"] = False
    folios_informe: list[dict[str, object]] = []
    alertas_informe: list[str] = []
    informe: dict[str, object] = {
        "folios": folios_informe,
        "requiere_revision_humana": False,
        "alertas": alertas_informe,
        "folios_no_leidos": [],
    }
    sb_ctx["ultimo_informe_grafologia"] = informe
    if not imgs_raw:
        return "", []

    max_seg = _safe_int(sb_ctx.get("max_seg"), 560)
    glosario = str(sb_ctx.get("glosario") or "")
    anio_doc = _safe_int(doc.get("anio"), 0)
    sig_doc = str(doc.get("signatura") or "")

    sub_folios, imgs_muestra = _dividir_subfolios_paquetes(imgs_raw, inicio, sb_ctx, con_htr=True)
    if not sub_folios:
        sb_ctx["ultimo_descifrado_completo"] = True
        return "", imgs_muestra

    bloques_salida: list[str] = []
    cortado = False
    es_doc_largo = len(sub_folios) > 4
    folios_no_leidos: list[int] = []

    for f_idx, sf in enumerate(sub_folios):
        if (time.time() - inicio) > (max_seg - 55):
            cortado = True
            folios_no_leidos.extend(_safe_int(x.get("indice_pag"), 0) for x in sub_folios[f_idx:])
            break
        paq_raw = sf.get("paq")
        paq = paq_raw if isinstance(paq_raw, dict) else {}
        etq = str(sf.get("etiqueta") or "")
        htr_txt = str(sf.get("htr_txt") or "")
        htr_raw_list = sf.get("htr_lineas")
        htr_lineas: list[dict[str, object]] = (
            [x for x in htr_raw_list if isinstance(x, dict)] if isinstance(htr_raw_list, list) else []
        )

        tiras_lab = _paq_tiras(paq, "tiras_lab")
        imgs_e1 = [jb for _, jb in tiras_lab[:3]]
        p_e1 = (
            f"PALEÓGRAFO DIPLOMÁTICO #1 (Murcia s. XVIII). Signatura: {sig_doc} | Año: {anio_doc} | {etq}.\n"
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
        if (not es_doc_largo or f_idx < 3 or f_idx >= len(sub_folios) - 2) and (max_seg - (time.time() - inicio)) > 95:
            tiras_sauv = _paq_tiras(paq, "tiras_sauv")
            imgs_e2 = (
                [jb for _, jb in tiras_sauv[:2]]
                if (len(tiras_sauv) > 2 and es_doc_largo)
                else [jb for _, jb in tiras_sauv[:3]]
            )
            bloque_htr = (
                f"\nHTR auxiliar (NO confiable; la tinta manda):\n{delimitar_datos_externos('HTR_AUX', htr_txt, max_chars=3500)}\n"
                if htr_txt
                else ""
            )
            p_e2 = (
                f"GRAFÓLOGO #2 (Sauvola + Chroma ferrogálica). Signatura: {sig_doc} | Año: {anio_doc} | {etq}.\n"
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
        trampas_raw = diag.get("trampas")
        trampas_list = [str(t) for t in trampas_raw] if isinstance(trampas_raw, list) else []
        for t in trampas_list:
            alertas_informe.append(f"{etq}: {t}")
        cob_raw = diag.get("cobertura")
        cob = (
            cob_raw
            if isinstance(cob_raw, dict)
            else {"ok": True, "ratio_lineas": 1.0, "cifras_faltantes": [], "lineas_baja_conf": 0}
        )
        if not bool(cob.get("ok")):
            alertas_informe.append(
                f"{etq}: Posible línea/cifra omitida (ratio={cob.get('ratio_lineas')}, "
                f"cifras={cob.get('cifras_faltantes')})"
            )

        texto_final_folio = lect_1 or lect_2 or htr_txt or "[Sin lectura]"
        confianza_folio = "MEDIA" if (lect_1 and not lect_2) else "ALTA"

        if bool(diag.get("requiere_arbitraje")):
            if (max_seg - (time.time() - inicio)) > 80:
                recortes_zoom = recortar_lineas_criticas_zoom(_paq_mat(paq, "bgr_deskew"), htr_lineas, max_recortes=2)
                imgs_juez = [_paq_bytes(paq, "lab_jpg")] + [jb for _, jb in recortes_zoom]
                if len(imgs_juez) < 3:
                    for z in recortar_zonas_estructurales_protocolo(_paq_mat(paq, "lab_bgr")):
                        if len(imgs_juez) < 4:
                            imgs_juez.append(z)
                if len(imgs_juez) == 1 and tiras_lab:
                    imgs_juez.append(tiras_lab[0][1])

                dudas_raw = diag.get("dudas_explicitas")
                dudas_lst = [str(d) for d in dudas_raw][:6] if isinstance(dudas_raw, list) else []
                p_juez = construir_prompt_fuente_cerrada(
                    (
                        f"JUEZ GRAFÓLOGO ARBITRAL. Resuelve conflictos y recupera líneas omitidas mirando la TINTA del facsímil y lupas.\n"
                        f"Signatura: {sig_doc} | Año: {anio_doc} | {etq}\n{GUIA_GRAFOLOGIA_XVIII}\n"
                        f"COBERTURA: ratio={cob.get('ratio_lineas')} | cifras_faltantes={cob.get('cifras_faltantes')} | "
                        f"baja_conf_kraken={cob.get('lineas_baja_conf')}\n"
                        f"DISCREPANCIAS: sim={diag.get('similitud')} | cifras={diag.get('dif_cifras')} | fechas={diag.get('dif_fechas')} | "
                        f"nombres={diag.get('dif_nombres')} | dudas={dudas_lst} | trampas={trampas_list}\n"
                        "REGLA DE ORO: Si una palabra NO se distingue claramente en la tinta, mantén [ilegible]."
                    ),
                    [
                        (f"LECTURA_1_{prov_1 or 'A'}", lect_1, 6500),
                        (f"LECTURA_2_{prov_2 or 'B'}", lect_2, 5500),
                    ],
                    'SOLO JSON: {"transcripcion_diplomatica":"ÍNTEGRA sin omitir líneas","transcripcion_normalizada":"...","escribano_detectado":"...","confianza_global":"ALTA|MEDIA|DUDOSA","disputas_resueltas":[{"punto":"...","veredicto":"...","confianza":"ALTA|MEDIA|DUDOSA"}],"requiere_revision_humana":false}',
                )
                raw_j, prov_j = llamar_ia_forense(
                    p_juez,
                    imagenes=[b for b in imgs_juez if b],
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
                    disputas_raw = dj.get("disputas_resueltas")
                    disp_txt = "\n".join(
                        f"- {d.get('punto', '')}: {d.get('veredicto', '')} [{d.get('confianza', '?')}]"
                        for d in (disputas_raw if isinstance(disputas_raw, list) else [])
                        if isinstance(d, dict)
                    )
                    texto_final_folio = (
                        f"=== {etq} [CONSENSO GRAFOLÓGICO: {confianza_folio} | Juez: {prov_j} | cob={cob.get('ratio_lineas')}] ===\n"
                        + (f"Escribano verificado: {escr_d}\n" if escr_d else "")
                        + (f"[EDICIÓN NORMALIZADA]\n{tn}\n\n" if tn else "")
                        + (f"[TRANSCRIPCIÓN DIPLOMÁTICA LITERAL]\n{td}\n\n" if td else "")
                        + (f"[DICTAMEN ARBITRAL]\n{disp_txt}" if disp_txt else "")
                    ).strip()
                    if dj.get("requiere_revision_humana") or confianza_folio == "DUDOSA" or not bool(cob.get("ok")):
                        informe["requiere_revision_humana"] = True
                    print(
                        f"   -> [Juez Grafólogo] {etq}: {confianza_folio} ({prov_j}, cob={cob.get('ratio_lineas')})"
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
                    f"=== {etq} [PENDIENTE ARBITRAJE — TOPE TIEMPO | cob={cob.get('ratio_lineas')}] ===\n{lect_1}\n\n"
                    + (f"--- [COTEJO #2] ---\n{lect_2}" if lect_2 else "")
                )
        else:
            texto_final_folio = (
                f"=== {etq} [LECTURA CONSENSUADA sim={diag.get('similitud')} | cob={cob.get('ratio_lineas')} | {prov_1}] ===\n{lect_1}"
            )

        folios_informe.append(
            {
                "etiqueta": etq,
                "prov_1": prov_1,
                "prov_2": prov_2,
                "similitud": diag.get("similitud"),
                "cobertura": cob.get("ratio_lineas"),
                "confianza": confianza_folio,
                "trampas": trampas_list,
            }
        )
        bloques_salida.append(texto_final_folio)

    if folios_no_leidos:
        informe["folios_no_leidos"] = sorted(set(folios_no_leidos))
        bloques_salida.append(
            f"[AVISO_FOLIOS_PENDIENTES: folios {sorted(set(folios_no_leidos))} de {len(imgs_raw)} requieren Rescatador Forense]"
        )

    sb_ctx["ultimo_descifrado_completo"] = (not cortado) and bool(bloques_salida)
    return "\n\n".join(bloques_salida), imgs_muestra


# ==============================================================================
# 5. ESPECIALISTA RESCATADOR FORENSE DE [ilegible] Y FOLIOS FINALES (v2)
# ==============================================================================
def rescatar_ilegibles_y_folios_finales(
    doc: dict[str, object],
    imgs_raw: list[bytes],
    texto_previo: str,
    inicio: float,
    sb_ctx: dict[str, object],
    *,
    max_folios_rescate: int = 16,
    forzar_rescate_completo: bool = False,
) -> tuple[str, list[bytes]]:
    """Rescatador Forense de `[ilegible]` y Folios Finales (ej. NOT,2887 folios 4..N, NOT,9230/3, NOT,3961).

    Estrategia de máximo rigor:
    - Reutiliza los folios previos ya limpios y SOLO re-lee los folios faltantes o marcados `[ilegible]`/`[dudoso]`.
    - En folios finales (especialmente últimos 2 del protocolo), añade lupa 2.5× al bloque de cierre/firmas (`Ante mí`).
    - En folios con `[ilegible]` o en `forzar_rescate_completo=True`, aplica los 4 revelados + zoom 2.5×
      con doble lectura ciega en proveedores distintos y árbitro estricto.
    - Si la tinta sigue sin distinguirse con certeza, CONSERVA `[ilegible]` (cero invención).
    """
    sig_doc = str(doc.get("signatura") or "")
    anio_doc = _safe_int(doc.get("anio"), 0)
    glosario = str(sb_ctx.get("glosario") or "")
    max_seg = _safe_int(sb_ctx.get("max_seg"), 560)

    diag_prev = detectar_zonas_ilegibles_y_truncado(texto_previo, total_folios=len(imgs_raw))
    ileg_antes = _safe_int(diag_prev.get("n_ilegibles"), 0)
    folios_prev_map = parsear_folios_desde_transcripcion(texto_previo)

    folios_rescatados_zoom: list[int] = []
    folios_finales_recuperados: list[int] = []
    escribano_recuperado = ""

    informe_rescate: dict[str, object] = {
        "signatura": sig_doc,
        "ilegibles_antes": ileg_antes,
        "ilegibles_despues": ileg_antes,
        "folios_finales_recuperados": folios_finales_recuperados,
        "folios_rescatados_zoom": folios_rescatados_zoom,
        "escribano_recuperado": "",
        "requiere_revision_humana": False,
        "completo": False,
    }
    sb_ctx["ultimo_informe_rescate"] = informe_rescate

    if not imgs_raw:
        return texto_previo, []

    sub_folios, imgs_muestra = _dividir_subfolios_paquetes(imgs_raw, inicio, sb_ctx, con_htr=True)
    if not sub_folios:
        informe_rescate["completo"] = True
        return texto_previo, imgs_muestra

    # Determinar qué sub-folios necesitan rescate forense (faltantes 4..N o con [ilegible] / fallo previo)
    cola_trabajo: list[tuple[int, dict[str, object], str]] = []
    total_sub = len(sub_folios)
    for idx_sf, sf in enumerate(sub_folios):
        f_num = _safe_int(sf.get("indice_pag"), idx_sf + 1)
        blk_prev = folios_prev_map.get(f_num, "")
        es_final = idx_sf >= max(0, total_sub - 2)
        if not blk_prev or _RE_MARCA_FALLO_FOLIO.search(blk_prev):
            cola_trabajo.append((idx_sf, sf, "FOLIO_FALTANTE"))
        elif (
            forzar_rescate_completo
            or _RE_ILEGIBLE_EXPLICITO.search(blk_prev)
            or len(blk_prev) < 320
            or (bool(diag_prev.get("escribano_ilegible")) and (idx_sf == 0 or es_final))
        ):
            cola_trabajo.append((idx_sf, sf, "RESCATE_ILEGIBLE"))

    # Prioridad: folios faltantes (ej. 4..N) primero; después rescates con zoom 2.5×
    cola_trabajo.sort(key=lambda item: (0 if item[2] == "FOLIO_FALTANTE" else 1, item[0]))

    resultados_por_pag: dict[int, str] = dict(folios_prev_map)
    procesados = 0
    cortado = False

    for idx_sf, sf, motivo in cola_trabajo:
        if procesados >= max_folios_rescate:
            cortado = True
            break
        if (time.time() - inicio) > (max_seg - 65):
            cortado = True
            break

        f_num = _safe_int(sf.get("indice_pag"), idx_sf + 1)
        etq = str(sf.get("etiqueta") or f"FOLIO {f_num}/{len(imgs_raw)}")
        paq_raw = sf.get("paq")
        paq = paq_raw if isinstance(paq_raw, dict) else {}
        deskew_bgr = _paq_mat(paq, "bgr_deskew")
        htr_raw_list = sf.get("htr_lineas")
        htr_lineas: list[dict[str, object]] = (
            [x for x in htr_raw_list if isinstance(x, dict)] if isinstance(htr_raw_list, list) else []
        )

        # 4 revelados ópticos complementarios
        lab_jpg = _paq_bytes(paq, "lab_jpg")
        chroma_jpg = _paq_bytes(paq, "chroma_jpg")
        sauv_jpg = _paq_bytes(paq, "sauv_jpg")
        blackhat_jpg = _paq_bytes(paq, "blackhat_jpg")

        # Zoom 2.5× enfocado a líneas críticas o franjas + bloque cierre/firmas
        recortes_z = generar_recortes_zoom_forense(
            deskew_bgr,
            factor_zoom=2.5,
            lineas_info=htr_lineas,
            max_recortes=4,
        )
        zoom_imgs = [jb for _, jb in recortes_z if jb]

        # Lectura Ciega A: LAB + Black-Hat + lupa 2.5× cabecera/centro
        imgs_a = [b for b in (lab_jpg, blackhat_jpg) if b] + zoom_imgs[:2]
        p_a = (
            f"RESCATADOR FORENSE — LECTURA CIEGA A (Murcia s. XVIII | motivo={motivo}).\n"
            f"Signatura: {sig_doc} | Año: {anio_doc} | {etq}\n"
            "Recibes revelados LAB desangrado + Black-Hat tinta tenue + ampliaciones 2.5×.\n"
            f"{GUIA_GRAFOLOGIA_XVIII}\n{glosario}\n"
            "INSTRUCCIÓN INQUEBRANTABLE: Transcribe ÍNTEGRAMENTE línea por línea mirando únicamente la tinta. "
            "Si un trazo está roto, manchado o realmente NO se distingue, ESCRIBE [ilegible]. "
            "JAMÁS inventes nombres, fechas ni importes. Busca con lupa la fórmula de escribano ('Ante mí...')."
        )
        lect_a, prov_a = llamar_ia_forense(
            p_a,
            imagenes=imgs_a[:4],
            json_mode=False,
            temperatura=0.0,
            max_tokens=4200,
            turno_offset=idx_sf,
            max_total_s=85.0,
        )
        lect_a = _limpiar_bucles_consecutivos(lect_a, max_chars=14000)

        # Lectura Ciega B (proveedor distinto, ciega a A): Chroma + Sauvola + lupa 2.5× centro_inf/cierre
        imgs_b = [b for b in (chroma_jpg, sauv_jpg) if b] + zoom_imgs[2:4]
        if len(imgs_b) < 2:
            imgs_b = [b for b in (sauv_jpg, chroma_jpg, lab_jpg) if b]
        lect_b, prov_b = "", ""
        if (max_seg - (time.time() - inicio)) > 85:
            p_b = (
                f"RESCATADOR FORENSE — LECTURA CIEGA B (Murcia s. XVIII | revelados Chroma ferrogálica + Sauvola + lupa 2.5×).\n"
                f"Signatura: {sig_doc} | Año: {anio_doc} | {etq}\n"
                f"{GUIA_GRAFOLOGIA_XVIII}\n"
                "Lectura COMPLETAMENTE INDEPENDIENTE. Transcribe todas las líneas visibles, prestando máxima atención "
                "a palabras desvaídas, nombres, cifras en reales/maravedíes, fechas, linderos y firmas/escribano al pie. "
                "Si un trazo NO es legible con seguridad, mantén [ilegible]."
            )
            lect_b, prov_b = llamar_ia_forense(
                p_b,
                imagenes=imgs_b[:4],
                json_mode=False,
                preferir_distinto_de=prov_a,
                temperatura=0.0,
                max_tokens=4000,
                turno_offset=idx_sf + 1,
                max_total_s=85.0,
            )
            lect_b = _limpiar_bucles_consecutivos(lect_b, max_chars=14000)

        # Si no hay ni A ni B, se preserva el bloque previo sin degradarlo
        if not lect_a and not lect_b:
            informe_rescate["requiere_revision_humana"] = True
            procesados += 1
            continue

        # Árbitro estricto de rescate con lupa 2.5×
        diag = comparar_lecturas_ciegas(lect_a, lect_b, anio_doc=anio_doc, htr_lineas=htr_lineas)
        imgs_arb = [b for b in (blackhat_jpg, lab_jpg) if b] + zoom_imgs[:2]
        texto_bloque = lect_a or lect_b
        confianza = "MEDIA" if (lect_a and not lect_b) else "ALTA"

        if (max_seg - (time.time() - inicio)) > 75:
            dudas_raw = diag.get("dudas_explicitas")
            dudas_lst = [str(d) for d in dudas_raw][:8] if isinstance(dudas_raw, list) else []
            p_arb = construir_prompt_fuente_cerrada(
                (
                    f"JUEZ RESCATADOR FORENSE ANTI-INVENCIÓN (4 revelados + zoom 2.5×).\n"
                    f"Signatura: {sig_doc} | Año: {anio_doc} | {etq} | Motivo: {motivo}\n"
                    f"{GUIA_GRAFOLOGIA_XVIII}\n"
                    f"DISCREPANCIAS: sim={diag.get('similitud')} | cifras={diag.get('dif_cifras')} | "
                    f"fechas={diag.get('dif_fechas')} | nombres={diag.get('dif_nombres')} | dudas={dudas_lst}\n"
                    "REGLA SUPREMA DE RIGOR HISTÓRICO:\n"
                    "1) Resuelve SOLO lo que los trazos ampliados 2.5× confirmen con claridad.\n"
                    "2) Si Lectura A y Lectura B chocan en una palabra/cifra y la tinta NO desempata, ESCRIBE EXACTAMENTE [ilegible].\n"
                    "3) Si solo difiere 1 letra plausible, puedes escribir [dudoso: A/B].\n"
                    "4) Extrae escribano_detectado solo si se lee con seguridad ('Ante mí...')."
                ),
                [
                    (f"LECTURA_CIEGA_A_{prov_a or 'A'}", lect_a, 7000),
                    (f"LECTURA_CIEGA_B_{prov_b or 'B'}", lect_b, 7000),
                    ("TRANSCRIPCION_PREVIA_REFERENCIA", folios_prev_map.get(f_num, ""), 3500),
                ],
                'SOLO JSON: {"transcripcion_diplomatica":"...","escribano_detectado":"","confianza_global":"ALTA|MEDIA|DUDOSA","rescatados":["..."],"mantenidos_ilegibles":["..."],"requiere_revision_humana":false}',
            )
            raw_arb, prov_arb = llamar_ia_forense(
                p_arb,
                imagenes=imgs_arb[:4],
                json_mode=True,
                preferir_distinto_de=prov_b or prov_a,
                temperatura=0.0,
                max_tokens=4400,
                turno_offset=idx_sf + 2,
                max_total_s=90.0,
            )
            da = _extraer_json(raw_arb)
            if isinstance(da, dict) and str(da.get("transcripcion_diplomatica") or "").strip():
                td_ok = str(da.get("transcripcion_diplomatica") or "").strip()
                escr_d = str(da.get("escribano_detectado") or "").strip()
                confianza = str(da.get("confianza_global") or "MEDIA").upper()
                rescatados_raw = da.get("rescatados")
                mant_raw = da.get("mantenidos_ilegibles")
                n_resc = len(rescatados_raw) if isinstance(rescatados_raw, list) else 0
                n_mant = len(mant_raw) if isinstance(mant_raw, list) else 0
                if escr_d and "ilegible" not in _limpiar(escr_d) and not escribano_recuperado:
                    escribano_recuperado = escr_d
                texto_bloque = (
                    f"=== {etq} [RESCATE_FORENSE_V2: {motivo} | {confianza} | 4rev+2.5x | "
                    f"Juez: {prov_arb} | rescatados={n_resc} | mantenidos_ileg={n_mant}] ===\n"
                    + (f"Escribano verificado: {escr_d}\n" if escr_d else "")
                    + td_ok
                ).strip()
                if bool(da.get("requiere_revision_humana")) or confianza == "DUDOSA" or n_mant > 0:
                    informe_rescate["requiere_revision_humana"] = True
            else:
                informe_rescate["requiere_revision_humana"] = True
                texto_bloque = (
                    f"=== {etq} [RESCATE_FORENSE_V2: {motivo} | SIN ARBITRAJE | 4rev+2.5x] ===\n"
                    f"{lect_a or lect_b}"
                )
        else:
            informe_rescate["requiere_revision_humana"] = True
            texto_bloque = (
                f"=== {etq} [RESCATE_FORENSE_V2: {motivo} | PARCIAL_TIEMPO | 4rev+2.5x] ===\n"
                f"{lect_a or lect_b}"
            )

        resultados_por_pag[f_num] = texto_bloque
        if motivo == "FOLIO_FALTANTE":
            folios_finales_recuperados.append(f_num)
        else:
            folios_rescatados_zoom.append(f_num)
        procesados += 1
        print(
            f"   -> [Rescatador Forense v2] {etq} ({motivo}): {confianza} | "
            f"{len(texto_bloque)} chars | provA={prov_a or '-'} provB={prov_b or '-'}"
        )

    # Reconstruir la transcripción completa ordenada por folio
    claves_ord = sorted(resultados_por_pag.keys())
    if claves_ord:
        texto_final = "\n\n".join(resultados_por_pag[k] for k in claves_ord if resultados_por_pag[k].strip())
    else:
        texto_final = texto_previo

    diag_post = detectar_zonas_ilegibles_y_truncado(texto_final, total_folios=len(imgs_raw))
    informe_rescate["ilegibles_despues"] = _safe_int(diag_post.get("n_ilegibles"), 0)
    informe_rescate["escribano_recuperado"] = escribano_recuperado
    informe_rescate["completo"] = (not cortado) and (not bool(diag_post.get("folios_faltantes")))
    falt_post = diag_post.get("folios_faltantes")
    if isinstance(falt_post, list) and falt_post:
        texto_final += (
            f"\n\n[AVISO_FOLIOS_PENDIENTES: folios {falt_post} de {len(imgs_raw)} requieren siguiente turno de rescate]"
        )

    sb_ctx["ultimo_descifrado_completo"] = bool(informe_rescate["completo"])
    sb_ctx["ultimo_informe_grafologia"] = {
        "folios": [{"rescate_v2": True, "procesados": procesados}],
        "requiere_revision_humana": bool(informe_rescate["requiere_revision_humana"]),
        "alertas": [],
        "folios_no_leidos": falt_post if isinstance(falt_post, list) else [],
    }
    return texto_final, imgs_muestra
