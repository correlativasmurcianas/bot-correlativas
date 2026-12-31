"""Banco de pruebas local para medir OCR y recuperación RAG.

No toca Sheets, Drive ni servicios externos. Solo lee archivos locales y,
en modo RAG, una base SQLite del índice creada por `archivo_rag.py`.

Formatos de entrada:

- Manifiesto OCR (JSON):
  [{"imagen": "ruta/a/pagina.jpg", "texto_esperado": "texto correcto"}]

- Casos RAG (JSON):
  [{"pregunta": "Santa Cena Murcia 1932", "esperados": ["signatura o fragmento"]}]

Ejemplos:

  python banco_pruebas.py ocr --manifest paginas.json --salida ocr.json
  python banco_pruebas.py rag --db estado/rag.db --casos preguntas.json
"""

from __future__ import annotations

import argparse
import io
import json
import re
import time
import unicodedata
from pathlib import Path

from rapidfuzz.distance import Levenshtein

from herramientas_respaldo import ocr_rapidocr_imagen


def _normalizar_ocr(texto: object) -> str:
    t = unicodedata.normalize("NFC", str(texto or ""))
    t = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", t)
    return re.sub(r"\s+", " ", t).strip().casefold()


def _cer(esperado: str, obtenido: str) -> float:
    ref = _normalizar_ocr(esperado)
    hip = _normalizar_ocr(obtenido)
    if not ref:
        return 0.0 if not hip else 1.0
    return float(Levenshtein.distance(ref, hip)) / float(len(ref))


def _wer_tokens(esperado: str, obtenido: str) -> float:
    ref = _normalizar_ocr(esperado).split()
    hip = _normalizar_ocr(obtenido).split()
    if not ref:
        return 0.0 if not hip else 1.0
    prev = list(range(len(hip) + 1))
    for i, token_ref in enumerate(ref, start=1):
        cur = [i] + [0] * len(hip)
        for j, token_hip in enumerate(hip, start=1):
            coste = 0 if token_ref == token_hip else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + coste)
        prev = cur
    return float(prev[len(hip)]) / float(len(ref))


def calcular_metricas_ocr(pares: list[dict[str, str]]) -> dict[str, object]:
    """Calcula CER y WER medios a partir de pares esperado/obtenido."""
    if not pares:
        return {"documentos": 0, "cer": 0.0, "wer": 0.0, "peor_cer": 0.0}
    cers: list[float] = []
    wers: list[float] = []
    for fila in pares:
        esperado = str(fila.get("esperado", ""))
        obtenido = str(fila.get("obtenido", ""))
        cers.append(_cer(esperado, obtenido))
        wers.append(_wer_tokens(esperado, obtenido))
    return {
        "documentos": len(pares),
        "cer": round(sum(cers) / len(cers), 4),
        "wer": round(sum(wers) / len(wers), 4),
        "peor_cer": round(max(cers), 4),
    }


def _ocr_con_tesseract(img_bytes: bytes) -> str:
    import pytesseract
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(img_bytes)) as raw:
        im = ImageOps.exif_transpose(raw).convert("RGB")
    try:
        return str(pytesseract.image_to_string(im, lang="spa"))
    finally:
        im.close()


def _ocr_con_motor(motor: str, img_bytes: bytes) -> str:
    if motor == "tesseract":
        return _ocr_con_tesseract(img_bytes)
    if motor == "rapidocr":
        return ocr_rapidocr_imagen(img_bytes)
    raise ValueError(f"Motor OCR desconocido: {motor}")


def evaluar_ocr(
    manifest: list[dict[str, object]],
    *,
    motores: list[str] | None = None,
) -> dict[str, object]:
    """Ejecuta los motores indicados sobre un manifiesto de imágenes."""
    seleccion = motores or ["tesseract", "rapidocr"]
    resultados: dict[str, object] = {}
    for motor in seleccion:
        pares: list[dict[str, str]] = []
        tiempos: list[float] = []
        errores: list[str] = []
        for item in manifest:
            ruta = str(item.get("imagen") or "").strip()
            esperado = str(item.get("texto_esperado") or item.get("esperado") or "")
            if not ruta:
                continue
            try:
                img_bytes = Path(ruta).read_bytes()
            except OSError as exc:
                errores.append(f"{ruta}: {exc}")
                continue
            t0 = time.perf_counter()
            try:
                obtenido = _ocr_con_motor(motor, img_bytes)
            except Exception as exc:
                errores.append(f"{ruta}: {type(exc).__name__}: {str(exc)[:120]}")
                obtenido = ""
            tiempos.append(time.perf_counter() - t0)
            pares.append({"esperado": esperado, "obtenido": obtenido})
        metricas = calcular_metricas_ocr(pares)
        metricas["motor"] = motor
        metricas["tiempo_medio_s"] = round(sum(tiempos) / len(tiempos), 3) if tiempos else 0.0
        metricas["errores"] = errores[:10]
        resultados[motor] = metricas
    return resultados


def _blob_fragmento(frag: dict[str, object]) -> str:
    return _normalizar_ocr(
        f"{frag.get('signatura', '')} {frag.get('entidad', '')} {frag.get('texto', '')}"
    )


def evaluar_rag(
    db_path: str,
    casos: list[dict[str, object]],
    *,
    top_k: int = 12,
) -> dict[str, object]:
    """Mide aciertos y tiempo de `consultar_rag_db` sobre casos con respuesta esperada."""
    import archivo_rag as ar

    detalle: list[dict[str, object]] = []
    rangos: list[int] = []
    tiempos: list[float] = []
    errores: list[str] = []
    for caso in casos:
        pregunta = str(caso.get("pregunta") or "").strip()
        if not pregunta:
            continue
        esperados_raw = caso.get("esperados")
        esperados: list[str] = []
        if isinstance(esperados_raw, list):
            esperados = [_normalizar_ocr(x) for x in esperados_raw]
        t0 = time.perf_counter()
        try:
            fragmentos = ar.consultar_rag_db(db_path, pregunta, top_k=top_k)
        except Exception as exc:
            errores.append(f"{pregunta}: {type(exc).__name__}: {str(exc)[:120]}")
            fragmentos = []
        tiempos.append(time.perf_counter() - t0)
        rango = 0
        for pos, frag in enumerate(fragmentos, start=1):
            if not isinstance(frag, dict) or not esperados:
                continue
            blob = _blob_fragmento(frag)
            if any(exp and exp in blob for exp in esperados):
                rango = pos
                break
        rangos.append(rango)
        detalle.append(
            {
                "pregunta": pregunta,
                "rango": rango,
                "recuperados": len(fragmentos),
                "esperados": len(esperados),
            }
        )
    n = len(rangos)
    return {
        "casos": n,
        "hit@1": round(sum(1 for r in rangos if r == 1) / n, 4) if n else 0.0,
        "hit@k": round(sum(1 for r in rangos if r > 0) / n, 4) if n else 0.0,
        "mrr": round(sum(1.0 / r for r in rangos if r > 0) / n, 4) if n else 0.0,
        "tiempo_medio_s": round(sum(tiempos) / len(tiempos), 3) if tiempos else 0.0,
        "detalle": detalle,
        "errores": errores[:10],
    }


def _leer_json_lista(ruta: str) -> list[dict[str, object]]:
    with open(ruta, encoding="utf-8") as fh:
        datos = json.load(fh)
    if not isinstance(datos, list):
        raise ValueError("El JSON debe ser una lista de objetos.")
    return [dict(x) for x in datos if isinstance(x, dict)]


def _guardar_salida(resultado: dict[str, object], ruta: str) -> None:
    texto = json.dumps(resultado, ensure_ascii=False, indent=2)
    if ruta:
        Path(ruta).write_text(texto + "\n", encoding="utf-8")
    print(texto)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Banco de pruebas local de OCR y RAG")
    sub = parser.add_subparsers(dest="comando", required=True)

    p_ocr = sub.add_parser("ocr", help="Medir OCR sobre un manifiesto de imágenes")
    p_ocr.add_argument("--manifest", required=True, help="JSON con imagen y texto_esperado")
    p_ocr.add_argument(
        "--motor",
        action="append",
        choices=["tesseract", "rapidocr"],
        dest="motores",
        help="Motor a medir; repetir para varios. Por defecto: ambos.",
    )
    p_ocr.add_argument("--salida", default="", help="Archivo JSON de salida opcional")

    p_rag = sub.add_parser("rag", help="Medir recuperación sobre una base RAG SQLite")
    p_rag.add_argument("--db", required=True, help="Ruta a la base SQLite del RAG")
    p_rag.add_argument("--casos", required=True, help="JSON con pregunta y esperados")
    p_rag.add_argument("--top-k", type=int, default=12)
    p_rag.add_argument("--salida", default="", help="Archivo JSON de salida opcional")

    args = parser.parse_args(argv)
    try:
        if args.comando == "ocr":
            manifest = _leer_json_lista(str(args.manifest))
            resultado = evaluar_ocr(manifest, motores=args.motores)
        else:
            casos = _leer_json_lista(str(args.casos))
            resultado = evaluar_rag(str(args.db), casos, top_k=int(args.top_k))
        _guardar_salida(resultado, str(args.salida or ""))
        return 0
    except Exception as exc:
        print(f"Error: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
