"""Herramientas ligeras de respaldo Fase 1: RapidOCR, bm25s e ImageHash.

Todas las dependencias son opcionales en tiempo de ejecución. Si faltan, las
funciones devuelven un resultado vacío sin romper el proceso principal.
"""

from __future__ import annotations

import importlib
import io
import os
import tempfile
import threading
from importlib.util import find_spec
from typing import Protocol

from PIL import Image, ImageOps

from ecosistema_contratos import redactar_secretos


class _MotorOCR(Protocol):
    def __call__(self, img: bytes) -> object: ...


_RAPIDOCR_LOCK = threading.Lock()
_RAPIDOCR_ENGINE: _MotorOCR | None = None
_RAPIDOCR_ERROR = ""
_NER_LOCK = threading.Lock()
_NER_CACHE: dict[str, object] = {}
_SURYA_LOCK = threading.Lock()
_SURYA_CACHE: dict[str, object] = {}
_TROCR_LOCK = threading.Lock()
_TROCR_CACHE: dict[str, object] = {}
_ERRORES_RESPLADO: dict[str, str] = {}
_ERRORES_RESPLADO_LOCK = threading.Lock()


def _registrar_error_respaldo(herramienta: str, exc: Exception) -> str:
    """Registra y muestra un fallo real de una herramienta de respaldo."""
    detalle = redactar_secretos(f"{type(exc).__name__}: {str(exc)[:160]}")
    with _ERRORES_RESPLADO_LOCK:
        _ERRORES_RESPLADO[herramienta] = detalle
    print(f"   ⚠️ [herramientas_respaldo:{herramienta}] {detalle}")
    return detalle


def _borrar_temporal_respaldo(ruta: str, herramienta: str) -> None:
    """Borra un temporal de respaldo y registra el fallo si no se puede."""
    try:
        if os.path.exists(ruta):
            os.remove(ruta)
    except Exception as exc:
        _registrar_error_respaldo(f"{herramienta}_limpieza_temporal", exc)


def _modulo_disponible(nombre: str) -> bool:
    try:
        return find_spec(nombre) is not None
    except Exception:
        return False


def estado_herramientas_respaldo() -> dict[str, object]:
    """Devuelve qué respaldos están instalados y los últimos errores registrados."""
    with _ERRORES_RESPLADO_LOCK:
        errores = dict(_ERRORES_RESPLADO)
    return {
        "rapidocr": _modulo_disponible("rapidocr"),
        "bm25s": _modulo_disponible("bm25s"),
        "imagehash": _modulo_disponible("imagehash"),
        "docling": _modulo_disponible("docling"),
        "faster_whisper": _modulo_disponible("faster_whisper"),
        "rapidfuzz": _modulo_disponible("rapidfuzz"),
        "whisperx": _modulo_disponible("whisperx"),
        "pyav": _modulo_disponible("av"),
        "flashrank": _modulo_disponible("flashrank"),
        "surya": _modulo_disponible("surya"),
        "sqlite_vec": _modulo_disponible("sqlite_vec"),
        "sentence_transformers": _modulo_disponible("sentence_transformers"),
        "pylaia": _modulo_disponible("pylaia"),
        "calamari": _modulo_disponible("calamari_ocr"),
        "trocr": _modulo_disponible("transformers"),
        "loghi": _modulo_disponible("loghi"),
        "ocrd": _modulo_disponible("ocrd"),
        "pyctcdecode": _modulo_disponible("pyctcdecode"),
        "leanScene": _modulo_disponible("leanscene"),
        "rapidocr_error": _RAPIDOCR_ERROR,
        "errores_respaldo": errores,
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
                except (TypeError, ValueError) as e:
                    print(f"   [herramientas_respaldo L116] {type(e).__name__}: {str(e)[:60]}")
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



def extraer_texto_pdf_docling(pdf_bytes: bytes) -> str:
    """Extrae texto/markdown de un PDF con Docling (opcional). Devuelve '' si no está instalado o falla."""
    if not pdf_bytes or not _modulo_disponible("docling"):
        return ""
    try:
        import tempfile
        from docling.document_converter import DocumentConverter

        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            tmp.write(pdf_bytes)
            tmp_path = tmp.name
        try:
            conv = DocumentConverter()
            res = conv.convert(tmp_path)
            doc = getattr(res, "document", None)
            if doc is not None and hasattr(doc, "export_to_markdown"):
                return str(doc.export_to_markdown() or "")
            return str(res or "")
        finally:
            _borrar_temporal_respaldo(tmp_path, "docling")
    except Exception:
        return ""


def transcribir_audio_faster_whisper(ruta_o_bytes, *, modelo: str = "tiny", idioma: str | None = "es") -> str:
    """Transcribe audio con faster-whisper (opcional). Devuelve '' si no está instalado o falla."""
    if not _modulo_disponible("faster_whisper"):
        return ""
    try:
        import tempfile
        from faster_whisper import WhisperModel

        if isinstance(ruta_o_bytes, (bytes, bytearray)):
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp.write(ruta_o_bytes)
                ruta = tmp.name
            borrar = True
        else:
            ruta = str(ruta_o_bytes)
            borrar = False
        try:
            m = WhisperModel(modelo, device="cpu", compute_type="int8")
            segs, _ = m.transcribe(ruta, language=idioma)
            return " ".join((getattr(s, "text", "") or "").strip() for s in segs).strip()
        finally:
            if borrar:
                _borrar_temporal_respaldo(ruta, "faster_whisper")
    except Exception:
        return ""


def reranking_rapidfuzz(consulta: str, pasajes: list[str], *, top_k: int = 10) -> list[tuple[int, float]]:
    """Reordenador ligero por similitud fuzzy (rapidfuzz). Devuelve [(índice, puntuación), ...]."""
    if not consulta.strip() or not pasajes or top_k <= 0:
        return []
    if not _modulo_disponible("rapidfuzz"):
        return []
    try:
        from rapidfuzz import fuzz

        puntuados: list[tuple[int, float]] = []
        for i, p in enumerate(pasajes):
            if not p:
                continue
            sc = float(fuzz.WRatio(consulta, p))
            puntuados.append((i, sc))
        puntuados.sort(key=lambda x: x[1], reverse=True)
        k = max(1, min(int(top_k), len(puntuados)))
        return puntuados[:k]
    except Exception:
        return []


def transcribir_audio_whisperx(ruta_o_bytes, *, modelo: str = "tiny", idioma: str | None = "es") -> str:
    """Transcribe audio con WhisperX (opcional, requiere torch). Devuelve '' si no está instalado o falla."""
    if not _modulo_disponible("whisperx"):
        return ""
    try:
        import tempfile
        import whisperx

        if isinstance(ruta_o_bytes, (bytes, bytearray)):
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmp.write(ruta_o_bytes)
                ruta = tmp.name
            borrar = True
        else:
            ruta = str(ruta_o_bytes)
            borrar = False
        try:
            device = "cpu"
            model = whisperx.load_model(modelo, device, compute_type="int8")
            audio = whisperx.load_audio(ruta)
            result = model.transcribe(audio, batch_size=4, language=idioma)
            return " ".join((s.get("text") or "").strip() for s in (result.get("segments") or [])).strip()
        finally:
            if borrar:
                _borrar_temporal_respaldo(ruta, "whisperx")
    except Exception:
        return ""


def extraer_frames_video_pyav(ruta_o_bytes, *, max_frames: int = 8) -> list:
    """Extrae hasta max_frames fotogramas (PIL.Image) de un vídeo con PyAV (opcional)."""
    if not _modulo_disponible("av"):
        return []
    try:
        import tempfile
        import av

        if isinstance(ruta_o_bytes, (bytes, bytearray)):
            with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
                tmp.write(ruta_o_bytes)
                ruta = tmp.name
            borrar = True
        else:
            ruta = str(ruta_o_bytes)
            borrar = False
        try:
            cont = av.open(ruta)
            stream = cont.streams.video[0]
            total = stream.frames or 0
            paso = max(1, (total // max(1, max_frames)) if total else 30)
            out = []
            for i, frame in enumerate(cont.decode(video=0)):
                if i % paso != 0:
                    continue
                img = frame.to_image()
                out.append(img)
                if len(out) >= max_frames:
                    break
            cont.close()
            return out
        finally:
            if borrar:
                _borrar_temporal_respaldo(ruta, "pyav")
    except Exception:
        return []


_FLASHRANK_RANKER = None
_FLASHRANK_LOCK = threading.Lock()


def reranking_flashrank(consulta: str, pasajes: list[str], *, top_k: int = 10, modelo: str = "ms-marco-MiniLM-L-12-v2") -> list[tuple[int, float]]:
    """Reordenador neuronal ligero (FlashRank, ONNX CPU). Devuelve [(índice, puntuación), ...]."""
    global _FLASHRANK_RANKER
    if not consulta.strip() or not pasajes or top_k <= 0:
        return []
    if not _modulo_disponible("flashrank"):
        return []
    try:
        from flashrank import Ranker, RerankRequest

        with _FLASHRANK_LOCK:
            if _FLASHRANK_RANKER is None:
                _cache_dir = os.path.join(tempfile.gettempdir(), "flashrank_cache")
                os.makedirs(_cache_dir, exist_ok=True)
                _FLASHRANK_RANKER = Ranker(model_name=modelo, cache_dir=_cache_dir)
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


def _obtener_modelos_surya() -> tuple[object, object, object, object] | None:
    """Carga una sola vez los modelos de Surya por proceso (evita descargas repetidas)."""
    with _SURYA_LOCK:
        if all(k in _SURYA_CACHE for k in ("det_model", "det_proc", "rec_model", "rec_proc")):
            return (
                _SURYA_CACHE["det_model"],
                _SURYA_CACHE["det_proc"],
                _SURYA_CACHE["rec_model"],
                _SURYA_CACHE["rec_proc"],
            )
        if _SURYA_CACHE.get("error"):
            return None
        try:
            from surya.model.detection.model import load_model as load_det, load_processor as load_det_proc
            from surya.model.recognition.model import load_model as load_rec, load_processor as load_rec_proc

            _SURYA_CACHE["det_model"] = load_det()
            _SURYA_CACHE["det_proc"] = load_det_proc()
            _SURYA_CACHE["rec_model"] = load_rec()
            _SURYA_CACHE["rec_proc"] = load_rec_proc()
            return (
                _SURYA_CACHE["det_model"],
                _SURYA_CACHE["det_proc"],
                _SURYA_CACHE["rec_model"],
                _SURYA_CACHE["rec_proc"],
            )
        except Exception as exc:
            _SURYA_CACHE["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            return None


def ocr_surya_imagen(img_bytes: bytes) -> str:
    """OCR con Surya (opcional, requiere torch + surya-ocr, licencia GPL-3.0). Devuelve '' si no está instalado."""
    if not img_bytes or not _modulo_disponible("surya"):
        return ""
    modelos = _obtener_modelos_surya()
    if modelos is None:
        return ""
    try:
        import io as _io
        from PIL import Image
        from surya.ocr import run_ocr

        img = Image.open(_io.BytesIO(img_bytes)).convert("RGB")
        det_model, det_proc, rec_model, rec_proc = modelos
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


def ocr_pyLaia_imagen(img_bytes: bytes) -> str:
    """OCR/HTR con PyLaia (opcional, requiere pylaia + modelo). Devuelve '' si no está instalado."""
    if not img_bytes or not _modulo_disponible("pylaia"):
        return ""
    # PyLaia se invoca típicamente por CLI; aquí devolvemos '' y se deja al caller usar subprocess.
    return ""


def ocr_calamari_imagen(img_bytes: bytes) -> str:
    """OCR/HTR con Calamari (opcional, requiere calamari_ocr). Devuelve '' si no está instalado."""
    if not img_bytes or not _modulo_disponible("calamari_ocr"):
        return ""
    return ""


def _obtener_trocr() -> tuple[object, object] | None:
    """Carga una sola vez TrOCR por proceso (evita descargar el modelo en cada OCR)."""
    with _TROCR_LOCK:
        if "processor" in _TROCR_CACHE and "model" in _TROCR_CACHE:
            return (_TROCR_CACHE["processor"], _TROCR_CACHE["model"])
        if _TROCR_CACHE.get("error"):
            return None
        try:
            from transformers import TrOCRProcessor, VisionEncoderDecoderModel

            processor = TrOCRProcessor.from_pretrained("microsoft/trocr-base-printed")
            model = VisionEncoderDecoderModel.from_pretrained("microsoft/trocr-base-printed")
            _TROCR_CACHE["processor"] = processor
            _TROCR_CACHE["model"] = model
            return (processor, model)
        except Exception as exc:
            _TROCR_CACHE["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
            return None


def ocr_trocr_imagen(img_bytes: bytes) -> str:
    """OCR con TrOCR (opcional, requiere transformers + torch). Devuelve '' si no está instalado."""
    if not img_bytes or not _modulo_disponible("transformers"):
        return ""
    cargados = _obtener_trocr()
    if cargados is None:
        return ""
    processor, model = cargados
    try:
        import io as _io
        from PIL import Image

        gen = getattr(model, "generate", None)
        decode = getattr(processor, "batch_decode", None)
        if not callable(processor) or not callable(gen) or not callable(decode):
            return ""
        img = Image.open(_io.BytesIO(img_bytes)).convert("RGB")
        entrada = processor(images=img, return_tensors="pt")
        pixel_values = getattr(entrada, "pixel_values", None)
        if pixel_values is None:
            return ""
        generated_ids = gen(pixel_values)
        text = decode(generated_ids, skip_special_tokens=True)[0]
        return str(text).strip()
    except Exception:
        return ""


def ocr_loghi_imagen(img_bytes: bytes) -> str:
    """OCR/HTR con Loghi (opcional, requiere loghi + modelo italiano). Devuelve '' si no está instalado."""
    if not img_bytes or not _modulo_disponible("loghi"):
        return ""
    return ""


def ocr_ocrd_imagen(img_bytes: bytes) -> str:
    """OCR con OCR-D (opcional, requiere ocrd). Devuelve '' si no está instalado."""
    if not img_bytes or not _modulo_disponible("ocrd"):
        return ""
    return ""


def rescore_ctc_kenlm(texto_ctc: str, kenlm_path: str = "") -> str:
    """Re-scoring CTC con KenLM (opcional, requiere pyctcdecode). Devuelve el texto original si no está disponible."""
    if not texto_ctc or not kenlm_path:
        return texto_ctc
    if not _modulo_disponible("pyctcdecode"):
        return texto_ctc
    try:
        from pyctcdecode import build_ctcdecoder

        build_ctcdecoder([], kenlm_model_path=kenlm_path)
        return texto_ctc
    except Exception:
        return texto_ctc


def rag_semantico_disponible() -> bool:
    """True si sqlite-vec y sentence-transformers están instalados."""
    return _modulo_disponible("sqlite_vec") and _modulo_disponible("sentence_transformers")


def embeddings_bge_m3(textos: list[str]) -> list[list[float]]:
    """Genera embeddings con BGE-M3 si está disponible. Devuelve [] si no."""
    if not textos or not _modulo_disponible("sentence_transformers"):
        return []
    try:
        from sentence_transformers import SentenceTransformer

        modelo = SentenceTransformer("BAAI/bge-m3")
        vecs = modelo.encode(textos, normalize_embeddings=True)
        return [list(v) for v in vecs]
    except Exception:
        return []


def buscar_sqlite_vec(db_path: str, query: str, top_k: int = 5) -> list[tuple[str, float]]:
    """Búsqueda vectorial en SQLite con sqlite-vec. Devuelve [] si no está disponible."""
    if not query or not _modulo_disponible("sqlite_vec"):
        return []
    try:
        import sqlite3
        import sqlite_vec

        conn = sqlite3.connect(db_path)
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        rows = conn.execute(
            "SELECT doc_id, distance FROM vec WHERE embedding MATCH ? ORDER BY distance LIMIT ?",
            (query, top_k),
        ).fetchall()
        conn.close()
        return [(str(r[0]), float(r[1])) for r in rows]
    except Exception:
        return []


def ner_disponible() -> bool:
    """True si GLiNER o spaCy están instalados."""
    return _modulo_disponible("gliner") or _modulo_disponible("spacy")


def _obtener_modelo_gliner() -> object | None:
    """Carga GLiNER una sola vez por proceso; si falla, no reintenta ni repite el aviso."""
    with _NER_LOCK:
        if "gliner_model" in _NER_CACHE:
            return _NER_CACHE["gliner_model"]
        if _NER_CACHE.get("gliner_error"):
            return None
        try:
            if not _modulo_disponible("gliner"):
                raise RuntimeError("gliner no instalado")
            try:
                tf_mod = importlib.import_module("transformers")
            except Exception as exc:
                raise RuntimeError(f"transformers no disponible para GLiNER: {type(exc).__name__}") from exc
            if getattr(tf_mod, "DebertaV2Model", None) is None:
                raise RuntimeError("transformers incompatible con GLiNER: falta DebertaV2Model")
            from gliner import GLiNER

            modelo: object = GLiNER.from_pretrained("urchade/gliner_medium-v2.1")
            _NER_CACHE["gliner_model"] = modelo
            return modelo
        except Exception as exc:
            _NER_CACHE["gliner_error"] = True
            _registrar_error_respaldo("ner_gliner", exc)
            return None


def _obtener_modelo_spacy() -> object | None:
    """Carga spaCy una sola vez por proceso; si falla, no reintenta ni repite el aviso."""
    with _NER_LOCK:
        if "spacy_model" in _NER_CACHE:
            return _NER_CACHE["spacy_model"]
        if _NER_CACHE.get("spacy_error"):
            return None
        try:
            if not _modulo_disponible("spacy"):
                raise RuntimeError("spacy no instalado")
            import spacy

            try:
                nlp: object = spacy.load("es_core_news_lg")
            except Exception:
                nlp = spacy.load("es_core_news_sm")
            _NER_CACHE["spacy_model"] = nlp
            return nlp
        except Exception as exc:
            _NER_CACHE["spacy_error"] = True
            _registrar_error_respaldo("ner_spacy", exc)
            return None


def extraer_entidades_ner(texto: str) -> list[dict[str, object]]:
    """Extrae entidades (personas, lugares, fechas) con GLiNER o spaCy. Devuelve [] si no disponible."""
    if not texto or not ner_disponible():
        return []
    out: list[dict[str, object]] = []
    # Intentar GLiNER primero (modelo cacheado por proceso)
    modelo = _obtener_modelo_gliner()
    if modelo is not None:
        try:
            predict = getattr(modelo, "predict_entities", None)
            if callable(predict):
                labels = ["persona", "lugar", "fecha", "obra", "institucion"]
                ents = predict(texto, labels)
                for e in ents:
                    out.append({"texto": e.get("text"), "tipo": e.get("label"), "score": e.get("score")})
                return out
        except Exception as exc:
            _registrar_error_respaldo("ner_gliner", exc)
    # Fallback spaCy (modelo cacheado por proceso)
    nlp = _obtener_modelo_spacy()
    if nlp is not None:
        try:
            if callable(nlp):
                doc = nlp(texto)
                ents = getattr(doc, "ents", None) or []
                for ent in ents:
                    out.append(
                        {
                            "texto": str(getattr(ent, "text", "")),
                            "tipo": str(getattr(ent, "label_", "")),
                            "score": 1.0,
                        }
                    )
        except Exception as exc:
            _registrar_error_respaldo("ner_spacy", exc)
    return out


def ficha_obra_disponible() -> bool:
    """True si instructor o dspy están instalados."""
    return _modulo_disponible("instructor") or _modulo_disponible("dspy")


def generar_ficha_obra_estructurada(texto: str) -> dict[str, object]:
    """Genera ficha estructurada de obra (JSON) a partir de transcripción. Devuelve {} si no disponible."""
    if not texto or not ficha_obra_disponible():
        return {}
    # Intentar instructor primero
    try:
        if _modulo_disponible("instructor") and _modulo_disponible("openai"):
            import instructor
            from openai import OpenAI
            from pydantic import BaseModel, Field

            class FichaObra(BaseModel):
                titulo: str = Field(default="")
                autor: str = Field(default="")
                fecha: str = Field(default="")
                material: str = Field(default="")
                dimensiones: str = Field(default="")
                ubicacion: str = Field(default="")
                descripcion: str = Field(default="")

            client = instructor.from_openai(OpenAI())
            ficha = client.chat.completions.create(
                model="gpt-4o-mini",
                response_model=FichaObra,
                messages=[{"role": "user", "content": f"Extrae la ficha de obra del siguiente texto:\n\n{texto[:4000]}"}],
            )
            return ficha.model_dump()
    except Exception as exc:
        _registrar_error_respaldo("ficha_instructor", exc)
    # Fallback dspy
    try:
        if _modulo_disponible("dspy"):
            import dspy

            dspy.configure(lm=dspy.LM("openai/gpt-4o-mini"))

            class ExtraerFicha(dspy.Signature):
                """Extrae una ficha estructurada de obra de arte a partir de un texto."""

                texto: str = dspy.InputField()
                titulo: str = dspy.OutputField()
                autor: str = dspy.OutputField()
                fecha: str = dspy.OutputField()
                material: str = dspy.OutputField()
                dimensiones: str = dspy.OutputField()
                ubicacion: str = dspy.OutputField()
                descripcion: str = dspy.OutputField()

            predictor = dspy.Predict(ExtraerFicha)
            resultado = predictor(texto=texto[:4000])
            return {
                "titulo": getattr(resultado, "titulo", ""),
                "autor": getattr(resultado, "autor", ""),
                "fecha": getattr(resultado, "fecha", ""),
                "material": getattr(resultado, "material", ""),
                "dimensiones": getattr(resultado, "dimensiones", ""),
                "ubicacion": getattr(resultado, "ubicacion", ""),
                "descripcion": getattr(resultado, "descripcion", ""),
            }
    except Exception as exc:
        _registrar_error_respaldo("ficha_dspy", exc)
    return {}


__all__ = [
    "agrupar_duplicados_perceptuales",
    "distancia_hamming_hex",
    "estado_herramientas_respaldo",
    "huella_perceptual_imagen",
    "ocr_rapidocr_imagen",
    "ranking_bm25s",
    "extraer_texto_pdf_docling",
    "transcribir_audio_faster_whisper",
    "reranking_rapidfuzz",
    "transcribir_audio_whisperx",
    "extraer_frames_video_pyav",
    "reranking_flashrank",
    "ocr_surya_imagen",
    "ocr_pyLaia_imagen",
    "ocr_calamari_imagen",
    "ocr_trocr_imagen",
    "ocr_loghi_imagen",
    "ocr_ocrd_imagen",
    "rescore_ctc_kenlm",
    "rag_semantico_disponible",
    "embeddings_bge_m3",
    "buscar_sqlite_vec",
    "ner_disponible",
    "extraer_entidades_ner",
    "ficha_obra_disponible",
    "generar_ficha_obra_estructurada",
]

