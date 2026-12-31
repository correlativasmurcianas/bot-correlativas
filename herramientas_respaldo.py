"""Herramientas ligeras de respaldo Fase 1: RapidOCR, bm25s e ImageHash.

Todas las dependencias son opcionales en tiempo de ejecución. Si faltan, las
funciones devuelven un resultado vacío sin romper el proceso principal.
"""

from __future__ import annotations

import importlib
import io
import threading
from importlib.util import find_spec
from typing import Protocol

from PIL import Image, ImageOps


class _MotorOCR(Protocol):
    def __call__(self, img: bytes) -> object: ...


_RAPIDOCR_LOCK = threading.Lock()
_RAPIDOCR_ENGINE: _MotorOCR | None = None
_RAPIDOCR_ERROR = ""


def _modulo_disponible(nombre: str) -> bool:
    try:
        return find_spec(nombre) is not None
    except Exception:
        return False


def estado_herramientas_respaldo() -> dict[str, object]:
    """Devuelve qué respaldos están instalados y el último error de RapidOCR."""
    return {
        "rapidocr": _modulo_disponible("rapidocr"),
        "bm25s": _modulo_disponible("bm25s"),
        "imagehash": _modulo_disponible("imagehash"),
        "flashrank": _modulo_disponible("flashrank"),
        "leanScene": _modulo_disponible("leanscene"),
        "rapidocr_error": _RAPIDOCR_ERROR,
    }


def _obtener_motor_rapidocr() -> _MotorOCR | None:
    global _RAPIDOCR_ENGINE, _RAPIDOCR_ERROR
    with _RAPIDOCR_LOCK:
        if _RAPIDOCR_ENGINE is not None:
            return _RAPIDOCR_ENGINE
        if _RAPIDOCR_ERROR:
            return None
        try:
            mod = importlib.import_module("rapidocr")
            cls = getattr(mod, "RapidOCR", None)
            if not callable(cls):
                raise RuntimeError("rapidocr.RapidOCR no está disponible")
            motor = cls()
            if not callable(motor):
                raise RuntimeError("RapidOCR no devolvió un motor invocable")

            def _llamar(img: bytes, _motor: object = motor) -> object:
                if callable(_motor):
                    return _motor(img)
                return None

            _RAPIDOCR_ENGINE = _llamar
            _RAPIDOCR_ERROR = ""
            return _RAPIDOCR_ENGINE
        except Exception as exc:
            _RAPIDOCR_ERROR = f"{type(exc).__name__}: {str(exc)[:160]}"
            return None


def _abrir_imagen_rgb(img_bytes: bytes) -> Image.Image | None:
    try:
        with Image.open(io.BytesIO(img_bytes)) as raw:
            return ImageOps.exif_transpose(raw).convert("RGB")
    except Exception:
        return None


def ocr_rapidocr_imagen(
    img_bytes: bytes,
    *,
    max_lado: int = 2000,
    min_score: float = 0.30,
) -> str:
    """Ejecuta OCR de respaldo con RapidOCR sobre bytes de imagen."""
    if not img_bytes:
        return ""
    motor = _obtener_motor_rapidocr()
    if motor is None:
        return ""
    im = _abrir_imagen_rgb(img_bytes)
    if im is None:
        return ""
    try:
        if max_lado > 0 and max(im.size) > max_lado:
            im.thumbnail((max_lado, max_lado), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=90)
        res = motor(buf.getvalue())
        txts = getattr(res, "txts", None)
        scores = getattr(res, "scores", None)
        if not isinstance(txts, (list, tuple)):
            return ""
        salida: list[str] = []
        for i, t in enumerate(txts):
            txt = str(t).strip()
            if not txt:
                continue
            if isinstance(scores, (list, tuple)) and i < len(scores):
                try:
                    if float(scores[i]) < min_score:
                        continue
                except (TypeError, ValueError):
                    pass
            salida.append(txt)
        return "\n".join(salida).strip()
    except Exception as exc:
        global _RAPIDOCR_ERROR
        with _RAPIDOCR_LOCK:
            _RAPIDOCR_ERROR = f"{type(exc).__name__}: {str(exc)[:160]}"
        return ""
    finally:
        im.close()


def huella_perceptual_imagen(img_bytes: bytes, *, hash_size: int = 8) -> str:
    """Devuelve un hash perceptual pHash en hexadecimal, o cadena vacía si falla."""
    if not img_bytes or not _modulo_disponible("imagehash"):
        return ""
    im = _abrir_imagen_rgb(img_bytes)
    if im is None:
        return ""
    try:
        imagehash = importlib.import_module("imagehash")
        phash = getattr(imagehash, "phash", None)
        if not callable(phash):
            return ""
        lado = max(4, min(16, int(hash_size)))
        return str(phash(im, hash_size=lado))
    except Exception:
        return ""
    finally:
        im.close()


def distancia_hamming_hex(a: str, b: str) -> int:
    """Distancia de Hamming entre dos hashes hexadecimales; 999 si no son válidos."""
    if not a or not b:
        return 999
    try:
        return bin(int(a, 16) ^ int(b, 16)).count("1")
    except ValueError:
        return 999


def agrupar_duplicados_perceptuales(
    huellas: dict[str, str],
    *,
    umbral: int = 5,
) -> list[list[str]]:
    """Agrupa claves cuyo pHash tenga distancia Hamming <= umbral."""
    claves = [k for k, v in huellas.items() if v]
    padre = {k: k for k in claves}

    def _raiz(x: str) -> str:
        while padre[x] != x:
            padre[x] = padre[padre[x]]
            x = padre[x]
        return x

    for i, k1 in enumerate(claves):
        for k2 in claves[i + 1 :]:
            if distancia_hamming_hex(huellas[k1], huellas[k2]) <= umbral:
                r1, r2 = _raiz(k1), _raiz(k2)
                if r1 != r2:
                    padre[r2] = r1

    grupos: dict[str, list[str]] = {}
    for k in claves:
        grupos.setdefault(_raiz(k), []).append(k)
    return sorted((sorted(g) for g in grupos.values() if len(g) > 1), key=lambda g: g[0])


def ranking_bm25s(
    documentos: list[str],
    consulta: str,
    *,
    top_k: int = 10,
) -> list[tuple[int, float]]:
    """Ranking léxico BM25 con bm25s. Devuelve [(índice, puntuación), ...]."""
    if not documentos or not consulta.strip() or top_k <= 0:
        return []
    if not _modulo_disponible("bm25s"):
        return []
    try:
        bm25s = importlib.import_module("bm25s")
        tokenize = getattr(bm25s, "tokenize", None)
        bm25_cls = getattr(bm25s, "BM25", None)
        if not callable(tokenize) or not callable(bm25_cls):
            return []
        tokens_docs = tokenize(documentos, stopwords="es", show_progress=False)
        ret = bm25_cls()
        index = getattr(ret, "index", None)
        retrieve = getattr(ret, "retrieve", None)
        if not callable(index) or not callable(retrieve):
            return []
        index(tokens_docs, show_progress=False)
        tokens_q = tokenize([consulta], stopwords="es", show_progress=False)
        k = max(1, min(int(top_k), len(documentos)))
        res, scores = retrieve(tokens_q, k=k, show_progress=False, return_as="tuple")
        try:
            filas = list(res[0])
            vals = list(scores[0])
        except Exception:
            return []
        out: list[tuple[int, float]] = []
        for idx_raw, sc_raw in zip(filas, vals, strict=False):
            try:
                idx = int(idx_raw)
                sc = float(sc_raw)
            except (TypeError, ValueError):
                continue
            if 0 <= idx < len(documentos):
                out.append((idx, sc))
        return out
    except Exception:
        return []



_FLASHRANK_RANKER = None
_FLASHRANK_LOCK = threading.Lock()


def reranking_flashrank(consulta: str, pasajes: list[str], *, top_k: int = 10, modelo: str = "ms-marco-MiniLM-L-12-v2") -> list[tuple[int, float]]:
    """Reordenador neuronal ligero (FlashRank, ONNX CPU). Devuelve [(índice, puntuación), ...].
    Requiere flashrank instalado (y tokenizers < 1.0). Devuelve [] si no está disponible."""
    global _FLASHRANK_RANKER
    if not consulta.strip() or not pasajes or top_k <= 0:
        return []
    if not _modulo_disponible("flashrank"):
        return []
    try:
        from flashrank import Ranker, RerankRequest

        with _FLASHRANK_LOCK:
            if _FLASHRANK_RANKER is None:
                _FLASHRANK_RANKER = Ranker(model_name=modelo, cache_dir="/tmp/flashrank_cache")
            ranker = _FLASHRANK_RANKER
        req = RerankRequest(query=consulta, passages=[{"id": i, "text": p or ""} for i, p in enumerate(pasajes)])
        res = ranker.rerank(req)
        out: list[tuple[int, float]] = []
        for r in res:
            try:
                idx = int(r.get("id", -1))
                sc = float(r.get("score", 0.0))
            except (TypeError, ValueError):
                continue
            if 0 <= idx < len(pasajes):
                out.append((idx, sc))
        out.sort(key=lambda x: x[1], reverse=True)
        k = max(1, min(int(top_k), len(out)))
        return out[:k]
    except Exception:
        return []




def ocr_surya_imagen(img_bytes: bytes) -> str:
    """OCR con Surya (opcional, requiere torch + surya-ocr, licencia GPL-3.0). Devuelve '' si no está instalado."""
    if not img_bytes or not _modulo_disponible("surya"):
        return ""
    try:
        import io as _io
        from PIL import Image
        from surya.ocr import run_ocr
        from surya.model.detection.model import load_model as load_det, load_processor as load_det_proc
        from surya.model.recognition.model import load_model as load_rec, load_processor as load_rec_proc

        img = Image.open(_io.BytesIO(img_bytes)).convert("RGB")
        det_model, det_proc = load_det(), load_det_proc()
        rec_model, rec_proc = load_rec(), load_rec_proc()
        langs = ["es"]
        res = run_ocr([img], [langs], det_model, det_proc, rec_model, rec_proc)
        out_lines = []
        for page in (res or []):
            for line in (getattr(page, "text_lines", None) or []):
                t = getattr(line, "text", None)
                if t:
                    out_lines.append(str(t))
        return "\n".join(out_lines).strip()
    except Exception:
        return ""



__all__ = [
    "agrupar_duplicados_perceptuales",
    "distancia_hamming_hex",
    "estado_herramientas_respaldo",
    "huella_perceptual_imagen",
    "ocr_rapidocr_imagen",
    "ranking_bm25s",
    "reranking_flashrank",
]
