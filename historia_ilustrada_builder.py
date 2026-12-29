"""Generador integral del modo Remotion `HistoriaIlustrada` (Director de Arte + Rigor Murcia).

Flujo:
1. Agente Director de Arte (fuente cerrada via `ia_comite`, con fallback literal offline).
2. Paleta oficial por `cofradia_key` (`ecosistema_contratos.PALETA_COFRADIAS_MURCIA`).
3. Búsqueda de fotografías reales CC0/CC-BY en Wikimedia Commons + Juez de Visión.
4. Ilustración plana opcional vía Cloudflare Workers AI (`flux-1-schnell`) para objetos/escenas
   no sagradas (NUNCA para sustituir tallas de Cristo/Virgen documentadas).
5. Voz es-ES (Gemini TTS + `faster-whisper` word timestamps, o `edge-tts` WordBoundary).
6. Generación de `props_hi.json`, render Remotion 1080x1920@30fps y normalización -14 LUFS.

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore) y ruff.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import importlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import wave
from pathlib import Path

import edge_tts
import requests
from PIL import Image

from ecosistema_contratos import (
    DEFAULT_HTTP_USER_AGENT,
    clasificar_cofradia_key,
    obtener_paleta_cofradia,
    redactar_secretos,
    url_publica_segura,
)

if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(line_buffering=True)

GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
CF_ACCOUNT_ID = os.environ.get("CF_ACCOUNT_ID", "").strip()
CF_API_TOKEN = os.environ.get("CF_API_TOKEN", "").strip()

COFRADIAS_SILENCIO: frozenset[str] = frozenset({"refugio", "sepulcro", "yacente"})
VOZ_EDGE_DEFAULT = "es-ES-AlvaroNeural"
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _mod_opcional(nombre: str) -> object | None:
    if importlib.util.find_spec(nombre) is None:
        return None
    try:
        return importlib.import_module(nombre)
    except Exception:
        return None


def _bin(nombre: str) -> str:
    return shutil.which(nombre) or nombre


def _limpiar_html(raw: str) -> str:
    return re.sub(r"\s+", " ", _HTML_TAG_RE.sub("", raw or "")).strip()


def _mezclar_hex(hex_color: str, factor: float) -> str:
    h = hex_color.strip().lstrip("#")
    if len(h) != 6:
        return "#2A1A15"
    try:
        r = max(0, min(255, int(round(int(h[0:2], 16) * factor))))
        g = max(0, min(255, int(round(int(h[2:4], 16) * factor))))
        b = max(0, min(255, int(round(int(h[4:6], 16) * factor))))
        return f"#{r:02X}{g:02X}{b:02X}"
    except ValueError:
        return "#2A1A15"


def construir_paleta_cofradia(cofradia_raw: str) -> tuple[str, dict[str, object], bool]:
    cof_key = clasificar_cofradia_key(cofradia_raw)
    pal = obtener_paleta_cofradia(cof_key)
    es_silencio = cof_key in COFRADIAS_SILENCIO

    if cof_key == "otros":
        tema: dict[str, object] = {
            "fondoPrimario": "#6B4235",
            "fondoPrimarioOscuro": "#3E221A",
            "fondoSecundario": "#264852",
            "fondoSecundarioOscuro": "#13262C",
            "crema": "#F5E7C4",
            "dorado": "#E8BC5A",
            "pildoraOscura": "#2A1D23",
            "tintaOscura": "#2A1A15",
            "tunicaHex": "#6A1B1A",
            "acentoCofradiaHex": "#D8B362",
            "esSilencio": False,
        }
        return cof_key, tema, False

    if cof_key == "jesus":
        tema = {
            "fondoPrimario": "#5A3A73",
            "fondoPrimarioOscuro": "#2D1A3E",
            "fondoSecundario": "#243C4A",
            "fondoSecundarioOscuro": "#12202A",
            "crema": "#F5E7C4",
            "dorado": "#EAC15A",
            "pildoraOscura": "#261833",
            "tintaOscura": "#23152E",
            "tunicaHex": pal.tunica_hex,
            "acentoCofradiaHex": pal.acento_hex,
            "esSilencio": False,
        }
        return cof_key, tema, False

    base_prim = pal.fondo_oscuro_hex if es_silencio else _mezclar_hex(pal.tunica_hex, 0.72)
    tema = {
        "fondoPrimario": base_prim,
        "fondoPrimarioOscuro": _mezclar_hex(base_prim, 0.48),
        "fondoSecundario": "#1C2E36" if es_silencio else "#243F4A",
        "fondoSecundarioOscuro": "#0E181C" if es_silencio else "#122229",
        "crema": "#F5E7C4",
        "dorado": pal.acento_hex if pal.acento_hex.upper() not in ("#1B191E", "#F2EFE9") else "#E2BC63",
        "pildoraOscura": _mezclar_hex(base_prim, 0.42),
        "tintaOscura": "#1E1410",
        "tunicaHex": pal.tunica_hex,
        "acentoCofradiaHex": pal.acento_hex,
        "esSilencio": es_silencio,
    }
    return cof_key, tema, es_silencio


def _juzgar_foto_vision(jpg_bytes: bytes, entidad: str, cofradia: str) -> int:
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "analizar_documento_multimotor", None) if ia_mod is not None else None
    if not callable(fn):
        return 6
    prompt = (
        f"Eres comisario documental de Semana Santa de Murcia.\n"
        f"Cofradía: '{cofradia}'. Entidad buscada: '{entidad}'.\n"
        "Puntúa 1-10: 1-4 si es de otra ciudad, borrosa o marca de agua grande; 6-10 si es foto nítida compatible con Murcia.\n"
        'SOLO JSON: {"nota":8,"que_ves":"..."}'
    )
    try:
        res: object = fn(jpg_bytes, "image/jpeg", prompt, max_seg=35, max_tokens=200, tarea="extraer")
        if isinstance(res, dict) and "nota" in res:
            return max(1, min(10, int(str(res["nota"]).strip())))
    except Exception:
        pass
    return 6


def buscar_foto_wikimedia_verificada(
    entidad: str,
    cofradia: str,
    destino_dir: Path,
    nombre_archivo: str,
) -> dict[str, str] | None:
    headers = {"User-Agent": DEFAULT_HTTP_USER_AGENT}
    query = f"{entidad} Murcia" if "murcia" not in entidad.lower() else entidad
    try:
        r = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": f"{query} filetype:bitmap",
                "gsrnamespace": "6",
                "gsrlimit": "6",
                "prop": "imageinfo",
                "iiprop": "url|size|mime|extmetadata",
                "iiurlwidth": "1200",
                "format": "json",
            },
            headers=headers,
            timeout=15,
        )
        if r.status_code != 200 or not r.text.strip().startswith("{"):
            return None
        data: object = r.json()
        query_obj = data.get("query") if isinstance(data, dict) else None
        pages = query_obj.get("pages") if isinstance(query_obj, dict) else None
        if not isinstance(pages, dict):
            return None
    except Exception as exc:
        print(f"   [Wikimedia] {redactar_secretos(str(exc))[:120]}")
        return None

    mejor_score = 0
    mejor_meta: dict[str, str] | None = None
    mejor_bytes = b""

    for page_obj in pages.values():
        if not isinstance(page_obj, dict):
            continue
        ii_list = page_obj.get("imageinfo")
        if not isinstance(ii_list, list) or not ii_list or not isinstance(ii_list[0], dict):
            continue
        ii = ii_list[0]
        mime = str(ii.get("mime") or "").lower()
        if mime not in ("image/jpeg", "image/png", "image/webp"):
            continue
        w_px = int(str(ii.get("width") or 0)) if str(ii.get("width") or "").isdigit() else 0
        h_px = int(str(ii.get("height") or 0)) if str(ii.get("height") or "").isdigit() else 0
        if w_px < 480 or h_px < 360:
            continue
        url = str(ii.get("thumburl") or ii.get("url") or "").strip()
        if not url or not url_publica_segura(url, verificar_dns=False):
            continue
        try:
            r_img = requests.get(url, headers=headers, timeout=18)
            if r_img.status_code != 200 or len(r_img.content) < 12_000:
                continue
            with Image.open(io.BytesIO(r_img.content)) as raw_im:
                thumb = raw_im.convert("RGB")
                thumb.thumbnail((720, 720))
                with io.BytesIO() as buf:
                    thumb.save(buf, format="JPEG", quality=82)
                    thumb_b = buf.getvalue()
        except Exception:
            continue

        nota = _juzgar_foto_vision(thumb_b, entidad, cofradia)
        if nota > mejor_score:
            ext_m = ii.get("extmetadata")
            ext_d = ext_m if isinstance(ext_m, dict) else {}
            art_obj = ext_d.get("Artist")
            lic_obj = ext_d.get("LicenseShortName")
            autor = _limpiar_html(str(art_obj.get("value") if isinstance(art_obj, dict) else ""))[:48] or "Wikimedia Commons"
            lic = _limpiar_html(str(lic_obj.get("value") if isinstance(lic_obj, dict) else ""))[:28] or "CC"
            mejor_score = nota
            mejor_bytes = r_img.content
            mejor_meta = {
                "src": f"job_hi/{nombre_archivo}",
                "titulo": entidad[:48],
                "credito": f"{autor} / Wikimedia Commons · {lic}",
            }
        if nota >= 8:
            break

    if mejor_score < 6 or mejor_meta is None or not mejor_bytes:
        return None
    destino_dir.mkdir(parents=True, exist_ok=True)
    ruta_out = destino_dir / nombre_archivo
    with Image.open(io.BytesIO(mejor_bytes)) as im:
        im.convert("RGB").save(ruta_out, format="JPEG", quality=92)
    return mejor_meta


def generar_ilustracion_flux_cf(
    descripcion_en: str,
    paleta: dict[str, object],
    destino_path: Path,
) -> bool:
    if not CF_ACCOUNT_ID or not CF_API_TOKEN:
        return False
    prompt = (
        f"Flat 2D editorial vector illustration, clean dark brown outlines, warm muted palette "
        f"matching {paleta.get('fondoPrimario', '#6B4235')}, cream #F5E7C4 and antique gold #E8BC5A, "
        f"solid flat background, storybook infographic style, NO text, NO letters, NO logos. "
        f"Subject: {descripcion_en}"
    )[:1100]
    url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/@cf/black-forest-labs/flux-1-schnell"
    if not url_publica_segura(url, verificar_dns=False):
        return False
    try:
        r = requests.post(
            url,
            headers={"Authorization": f"Bearer {CF_API_TOKEN}"},
            json={"prompt": prompt, "steps": 6},
            timeout=50,
        )
        if r.status_code != 200 or not r.text.strip().startswith("{"):
            return False
        body: object = r.json()
        res_obj = body.get("result") if isinstance(body, dict) else None
        b64 = str(res_obj.get("image") or "").strip() if isinstance(res_obj, dict) else ""
        if not b64:
            return False
        raw = base64.b64decode(b64)
        destino_path.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(io.BytesIO(raw)) as im:
            im.convert("RGB").resize((768, 768), Image.Resampling.LANCZOS).save(destino_path, format="JPEG", quality=92)
        return True
    except Exception as exc:
        print(f"   [CF Flux] {redactar_secretos(str(exc))[:120]}")
        return False


def planificar_storyboard_director_arte(
    titulo: str,
    texto_fuente: str,
    cofradia_raw: str,
    fecha_doc: str,
    fuente_doc: str,
    *,
    es_silencio: bool,
) -> dict[str, object]:
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "analizar_texto_multimotor", None) if ia_mod is not None else None
    if callable(fn):
        prompt = (
            "Eres Director de Arte e Historiador de @lascorrelativasmurcianas (Murcia capital).\n"
            "Convierte el documento en un guion audiovisual estilo 'Historia Ilustrada' (5-7 escenas, 28-40s).\n"
            "REGLAS ESTRICTAS:\n"
            "- CERO INVENCIÓN: usa SOLO datos, años, nombres y pasos presentes en el documento.\n"
            "- Si el documento cita un paso, escultura o iglesia REAL, ponlo en `entidades_foto_real` "
            "(máx 3) para buscar fotografía verificada (NUNCA dibujarlos inventados).\n"
            "- Opcionalmente indica 1 objeto/escena cotidiana en `ilustracion_flux_en` (en inglés, sin texto, sin imágenes sagradas).\n"
            "- `locucion`: 55-78 palabras en español de España, ritmo ágil/divulgativo "
            + ("(tono sereno y solemne por tratarse de Silencio)." if es_silencio else "(tono curioso y cercano).")
            + "\n- `titulo_cierre` debe coincidir con la pregunta final de la locución.\n"
            f"- TÍTULO: {titulo}\n- COFRADÍA: {cofradia_raw}\n- FECHA: {fecha_doc}\n- FUENTE: {fuente_doc}\n"
            f"- DOCUMENTO:\n{texto_fuente[:3200]}\n\n"
            "SOLO JSON:\n"
            '{"titulo_hook_1":"...","titulo_hook_2":"...","etiqueta_caja":"...","sub_caja":"...",'
            '"anio":"...","lugar":"Murcia","titular_diario":"...","pildora_personaje":"...",'
            '"entidades_foto_real":["..."],"ilustracion_flux_en":"...",'
            '"titulo_cierre_1":"...","titulo_cierre_2":"...","locucion":"..."}'
        )
        try:
            res: object = fn(
                prompt,
                max_seg=60,
                max_tokens=1100,
                tarea="estrategia",
                nivel_razonamiento="MEDIUM",
                claves_requeridas=("locucion", "titulo_hook_1"),
            )
            if isinstance(res, dict) and str(res.get("locucion") or "").strip():
                return {str(k): v for k, v in res.items()}
        except Exception as exc:
            print(f"   [Director de Arte IA] {redactar_secretos(str(exc))[:120]}")

    m_anio = re.search(r"\b(16\d{2}|17\d{2}|18\d{2}|19\d{2}|20\d{2})\b", f"{fecha_doc} {texto_fuente}")
    anio = m_anio.group(1) if m_anio is not None else ""
    limpio = re.sub(r"\s+", " ", texto_fuente or titulo).strip()
    extracto = limpio[:240].rstrip(" ,;:")
    return {
        "titulo_hook_1": "UN HALLAZGO",
        "titulo_hook_2": titulo.upper()[:22] or "DE MURCIA",
        "etiqueta_caja": cofradia_raw.upper()[:16] or "MURCIA",
        "sub_caja": "ARCHIVO",
        "anio": anio or "ARCHIVO",
        "lugar": "MURCIA",
        "titular_diario": titulo.upper()[:42] or "CRÓNICA DE ARCHIVO",
        "pildora_personaje": fuente_doc.upper()[:30] or "ARCHIVO HISTÓRICO",
        "entidades_foto_real": [cofradia_raw] if cofradia_raw else [],
        "ilustracion_flux_en": "",
        "titulo_cierre_1": "¿CONOCÍAS",
        "titulo_cierre_2": "ESTA HISTORIA?",
        "locucion": (
            f"Murcia{f', {anio}' if anio else ''}. {extracto}. "
            f"Un testimonio conservado en {fuente_doc or 'el archivo histórico'}. "
            "¿Conocías esta historia?"
        ),
    }


def _medir_duracion_audio(path_audio: Path, texto: str) -> float:
    try:
        r = subprocess.run(
            [
                _bin("ffprobe"), "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(path_audio),
            ],
            check=True, capture_output=True, text=True, timeout=20,
        )
        dur = float(r.stdout.strip())
        if dur > 0.5:
            return dur
    except Exception:
        pass
    return max(6.0, round(len(texto.split()) / 2.3, 2))


def _repartir_palabras_proporcional(texto: str, duracion: float) -> list[dict[str, object]]:
    palabras = [p for p in re.sub(r"\s+", " ", texto).strip().split(" ") if p]
    if not palabras:
        return []
    pesos = [max(2, len(p)) for p in palabras]
    total = float(sum(pesos))
    dur_util = max(1.0, duracion - 0.2)
    cur = 0.08
    out: list[dict[str, object]] = []
    for pal, peso in zip(palabras, pesos, strict=True):
        seg = dur_util * (float(peso) / total)
        out.append({"texto": pal, "inicioSeg": round(cur, 3), "finSeg": round(cur + seg, 3)})
        cur += seg
    return out


def _extraer_palabras_whisper(path_audio: Path) -> list[dict[str, object]]:
    fw_mod = _mod_opcional("faster_whisper")
    wm_cls = getattr(fw_mod, "WhisperModel", None) if fw_mod is not None else None
    if not callable(wm_cls):
        return []
    try:
        model = wm_cls("tiny", device="cpu", compute_type="int8")
        tr_fn = getattr(model, "transcribe", None)
        if not callable(tr_fn):
            return []
        segs, _ = tr_fn(str(path_audio), language="es", word_timestamps=True)
        out: list[dict[str, object]] = []
        for seg in segs:
            words = getattr(seg, "words", None)
            if not isinstance(words, list):
                continue
            for w in words:
                txt = str(getattr(w, "word", "") or "").strip()
                ini = float(getattr(w, "start", 0.0))
                fin = float(getattr(w, "end", ini + 0.12))
                if txt:
                    out.append({"texto": txt, "inicioSeg": round(ini, 3), "finSeg": round(max(ini + 0.08, fin), 3)})
        return out
    except Exception as exc:
        print(f"   [faster-whisper] Fallback proporcional: {redactar_secretos(str(exc))[:100]}")
        return []


def _generar_voz_gemini_tts(texto: str, out_mp3: Path, *, es_silencio: bool) -> bool:
    if not GEMINI_KEYS:
        return False
    genai_mod = _mod_opcional("google.genai")
    types_mod = _mod_opcional("google.genai.types")
    client_cls = getattr(genai_mod, "Client", None) if genai_mod is not None else None
    if not callable(client_cls) or types_mod is None:
        return False

    estilo_voz = (
        "Lee con voz masculina española serena, sobria y respetuosa, pausas medidas: "
        if es_silencio
        else "Lee con voz masculina española ágil, cercana y curiosa, como contando una anécdota histórica sorprendente: "
    )
    voz_name = "Charon" if es_silencio else "Puck"
    gen_cfg_cls = getattr(types_mod, "GenerateContentConfig", None)
    speech_cls = getattr(types_mod, "SpeechConfig", None)
    voice_cls = getattr(types_mod, "VoiceConfig", None)
    prebuilt_cls = getattr(types_mod, "PrebuiltVoiceConfig", None)
    if not (callable(gen_cfg_cls) and callable(speech_cls) and callable(voice_cls) and callable(prebuilt_cls)):
        return False

    with tempfile.TemporaryDirectory() as td:
        for key in GEMINI_KEYS:
            for modelo in ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"):
                try:
                    client = client_cls(api_key=key)
                    cfg = gen_cfg_cls(
                        response_modalities=["AUDIO"],
                        speech_config=speech_cls(voice_config=voice_cls(prebuilt_voice_config=prebuilt_cls(voice_name=voz_name))),
                    )
                    resp = client.models.generate_content(model=modelo, contents=f"{estilo_voz}{texto}", config=cfg)
                    cands = getattr(resp, "candidates", None)
                    if not isinstance(cands, list) or not cands:
                        continue
                    content = getattr(cands[0], "content", None)
                    parts = getattr(content, "parts", None) if content is not None else None
                    if not isinstance(parts, list) or not parts:
                        continue
                    inline = getattr(parts[0], "inline_data", None)
                    raw_data = getattr(inline, "data", None) if inline is not None else None
                    mime = str(getattr(inline, "mime_type", "") or "").lower() if inline is not None else ""
                    if raw_data is None:
                        continue
                    audio_b = bytes(raw_data) if isinstance(raw_data, (bytes, bytearray)) else base64.b64decode(str(raw_data))
                    if len(audio_b) < 1000:
                        continue
                    raw_p = Path(td) / ("g.wav" if "wav" in mime else ("g.mp3" if "mp3" in mime or "mpeg" in mime else "g_pcm.wav"))
                    if raw_p.name == "g_pcm.wav":
                        m_rate = re.search(r"rate=(\d+)", mime)
                        rate = int(m_rate.group(1)) if m_rate is not None else 24000
                        with wave.open(str(raw_p), "wb") as wf:
                            wf.setnchannels(1)
                            wf.setsampwidth(2)
                            wf.setframerate(rate)
                            wf.writeframes(audio_b)
                    else:
                        raw_p.write_bytes(audio_b)
                    out_mp3.parent.mkdir(parents=True, exist_ok=True)
                    subprocess.run(
                        [_bin("ffmpeg"), "-y", "-i", str(raw_p), "-vn", "-ac", "2", "-ar", "48000", "-b:a", "160k", str(out_mp3)],
                        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
                    )
                    if out_mp3.is_file() and out_mp3.stat().st_size > 2000:
                        return True
                except Exception as exc:
                    print(f"   [Gemini TTS {modelo}] {redactar_secretos(str(exc))[:100]}")
    return False


async def _generar_voz_edge_async(texto: str, out_mp3: Path, *, es_silencio: bool) -> list[dict[str, object]]:
    rate = "-6%" if es_silencio else "+6%"
    comm = edge_tts.Communicate(texto, VOZ_EDGE_DEFAULT, rate=rate)
    palabras: list[dict[str, object]] = []
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    with out_mp3.open("wb") as fh:
        async for chunk in comm.stream():
            if not isinstance(chunk, dict):
                continue
            ctype = str(chunk.get("type") or "")
            if ctype == "audio":
                data = chunk.get("data")
                if isinstance(data, (bytes, bytearray)):
                    fh.write(data)
            elif ctype == "WordBoundary":
                txt = str(chunk.get("text") or "").strip()
                off_s = float(str(chunk.get("offset") or 0)) / 10_000_000.0
                dur_s = float(str(chunk.get("duration") or 0)) / 10_000_000.0
                if txt and dur_s > 0.0:
                    palabras.append({"texto": txt, "inicioSeg": round(off_s, 3), "finSeg": round(off_s + dur_s, 3)})
    return palabras


def generar_voz_y_palabras(locucion: str, out_mp3: Path, *, es_silencio: bool) -> tuple[float, list[dict[str, object]]]:
    limpio = re.sub(r"\s+", " ", re.sub(r"[*_#`]+", "", locucion)).strip()
    if not limpio:
        raise RuntimeError("Locución vacía para HistoriaIlustrada.")
    if _generar_voz_gemini_tts(limpio, out_mp3, es_silencio=es_silencio):
        dur = _medir_duracion_audio(out_mp3, limpio)
        pals = _extraer_palabras_whisper(out_mp3) or _repartir_palabras_proporcional(limpio, dur)
        return dur, pals

    pals_edge = asyncio.run(_generar_voz_edge_async(limpio, out_mp3, es_silencio=es_silencio))
    dur = _medir_duracion_audio(out_mp3, limpio)
    pals = pals_edge if pals_edge else _repartir_palabras_proporcional(limpio, dur)
    return dur, pals


def _ajustar_duraciones_escenas(escenas: list[dict[str, object]], dur_total_obj: float) -> list[dict[str, object]]:
    if not escenas:
        return escenas
    suma = sum(float(str(e.get("duracionSeg") or 3.5)) for e in escenas)
    factor = max(0.5, dur_total_obj / max(1.0, suma))
    out: list[dict[str, object]] = []
    for e in escenas:
        d = max(2.2, round(float(str(e.get("duracionSeg") or 3.5)) * factor, 2))
        out.append({**e, "duracionSeg": d})
    return out


def construir_video_historia_ilustrada(
    *,
    titulo: str,
    texto_fuente: str,
    cofradia: str,
    fecha_doc: str,
    fuente_doc: str,
    remotion_dir: Path,
    salida_mp4: Path,
    numero_episodio: str = "01",
    solo_props: bool = False,
    skip_fotos: bool = False,
    estilo_subtitulo: str = "karaoke_inferior",
) -> dict[str, object]:
    cof_key, paleta, es_silencio = construir_paleta_cofradia(cofradia)
    plan = planificar_storyboard_director_arte(titulo, texto_fuente, cofradia, fecha_doc, fuente_doc, es_silencio=es_silencio)

    job_dir = remotion_dir / "public" / "job_hi"
    if job_dir.exists():
        shutil.rmtree(job_dir, ignore_errors=True)
    job_dir.mkdir(parents=True, exist_ok=True)

    fotos_verificadas: list[dict[str, str]] = []
    if not skip_fotos:
        raw_ents = plan.get("entidades_foto_real")
        entidades = [str(x).strip() for x in raw_ents if str(x).strip()] if isinstance(raw_ents, list) else []
        for idx, ent in enumerate(entidades[:3]):
            meta_f = buscar_foto_wikimedia_verificada(ent, cofradia, job_dir, f"foto_{idx + 1}.jpg")
            if meta_f is not None:
                fotos_verificadas.append(meta_f)

    ilus_src = ""
    flux_prompt = str(plan.get("ilustracion_flux_en") or "").strip()
    if flux_prompt and generar_ilustracion_flux_cf(flux_prompt, paleta, job_dir / "objeto_flux.jpg"):
        ilus_src = "job_hi/objeto_flux.jpg"

    locucion = str(plan.get("locucion") or titulo).strip()
    voz_path = job_dir / "voz.mp3"
    dur_voz, palabras = generar_voz_y_palabras(locucion, voz_path, es_silencio=es_silencio)

    escenas: list[dict[str, object]] = [
        {
            "id": "hook",
            "tipo": "hook_objeto",
            "duracionSeg": 4.2,
            "tituloLinea1": str(plan.get("titulo_hook_1") or "HISTORIA DE MURCIA"),
            "tituloLinea2": str(plan.get("titulo_hook_2") or titulo[:24]),
            "etiquetaCaja": str(plan.get("etiqueta_caja") or cofradia.upper()[:16] or "MURCIA"),
            "subEtiquetaCaja": str(plan.get("sub_caja") or "ARCHIVO"),
            "imagenIlustradaSrc": ilus_src,
        },
        {
            "id": "lugar",
            "tipo": "lugar_epoca",
            "duracionSeg": 3.4,
            "anioTexto": str(plan.get("anio") or "ARCHIVO"),
            "lugarTexto": str(plan.get("lugar") or "MURCIA"),
            "imagenFondoSrc": fotos_verificadas[0]["src"] if fotos_verificadas else "",
        },
        {
            "id": "prensa",
            "tipo": "prensa_recorte",
            "duracionSeg": 3.8,
            "etiquetaPildora": "UN RECORTE DEL PASADO",
            "cabeceraDiario": fuente_doc.split("·")[0].strip()[:26].upper() or "HEMEROTECA",
            "fechaDiario": fecha_doc or "MURCIA · ARCHIVO HISTÓRICO",
            "titularDiario": str(plan.get("titular_diario") or titulo[:44]),
            "etiquetaRigor": "RECREACIÓN ILUSTRADA",
        },
    ]

    if fotos_verificadas:
        escenas.append(
            {
                "id": "polaroid",
                "tipo": "polaroid_abanico",
                "duracionSeg": 4.2,
                "usarFondoSecundario": True,
                "tituloLinea1": "IMÁGENES",
                "tituloLinea2": "DOCUMENTADAS",
                "etiquetaCaja": str(plan.get("etiqueta_caja") or "MURCIA"),
                "subEtiquetaCaja": str(plan.get("sub_caja") or "ARCHIVO"),
                "fotos": fotos_verificadas,
                "etiquetaRigor": "Envase recreado · Fotos reales verificadas",
            }
        )
        escenas.append(
            {
                "id": "galeria",
                "tipo": "galeria_museo",
                "duracionSeg": max(4.2, 2.2 * len(fotos_verificadas)),
                "tituloLinea1": "OBRAS Y ESCENARIOS",
                "subtitulo": f"Archivo visual · {cofradia or 'Murcia'}",
                "fotos": fotos_verificadas,
            }
        )

    escenas.append(
        {
            "id": "procesion",
            "tipo": "procesion_murcia",
            "duracionSeg": 4.5,
            "usarFondoSecundario": True,
            "anioTexto": str(plan.get("anio") or ""),
            "lugarTexto": str(plan.get("lugar") or "Murcia"),
            "imagenFondoSrc": fotos_verificadas[0]["src"] if fotos_verificadas else "",
            "mostrarTrono": True,
            "ritmoPasoHz": 0.48 if es_silencio else 0.72,
            "mostrarLluvia": es_silencio,
        }
    )
    escenas.append(
        {
            "id": "cierre",
            "tipo": "cierre_cta",
            "duracionSeg": 3.8,
            "usarFondoSecundario": True,
            "tituloLinea1": str(plan.get("titulo_cierre_1") or "¿CONOCÍAS"),
            "tituloLinea2": str(plan.get("titulo_cierre_2") or "ESTA HISTORIA?"),
            "etiquetaCaja": str(plan.get("etiqueta_caja") or "MURCIA"),
            "subEtiquetaCaja": str(plan.get("sub_caja") or "ARCHIVO"),
            "fuentes": [f"Fuente: {fuente_doc}" + (f" · {fecha_doc}" if fecha_doc else "")],
        }
    )

    escenas_ok = _ajustar_duraciones_escenas(escenas, dur_voz + 1.1)
    props: dict[str, object] = {
        "serieEtiqueta": "HISTORIAS COFRADES",
        "numeroEpisodio": numero_episodio,
        "marcaPie": "@LAS_CORRELATIVAS_MURCIANAS",
        "cofradiaKey": cof_key,
        "paleta": paleta,
        "escenas": escenas_ok,
        "palabras": palabras,
        "audioVozSrc": "job_hi/voz.mp3",
        "estiloSubtitulo": estilo_subtitulo,
    }
    props_path = remotion_dir / "props_hi.json"
    props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if solo_props:
        return {"ok": True, "props": str(props_path), "duracion_voz_s": dur_voz, "fotos": len(fotos_verificadas)}

    with tempfile.TemporaryDirectory() as td:
        raw_mp4 = Path(td) / "hi_raw.mp4"
        subprocess.run(
            ["npx", "remotion", "render", "src/index.ts", "HistoriaIlustrada", str(raw_mp4), "--props=./props_hi.json"],
            cwd=str(remotion_dir),
            check=True,
        )
        salida_mp4.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                _bin("ffmpeg"), "-y", "-i", str(raw_mp4),
                "-c:v", "copy",
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=9,alimiter=limit=0.891",
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k",
                "-movflags", "+faststart",
                str(salida_mp4),
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    return {"ok": True, "salida_mp4": str(salida_mp4), "props": str(props_path), "duracion_voz_s": dur_voz, "fotos": len(fotos_verificadas)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Builder del modo Remotion HistoriaIlustrada.")
    parser.add_argument("--titulo", required=True)
    parser.add_argument("--texto", required=True)
    parser.add_argument("--cofradia", default="otros")
    parser.add_argument("--fecha", default="")
    parser.add_argument("--fuente", default="Archivo Histórico de Murcia")
    parser.add_argument("--episodio", default="01")
    parser.add_argument("--remotion-dir", type=Path, default=Path("remotion_tv"))
    parser.add_argument("--salida-mp4", type=Path, default=Path("estado/historia_ilustrada.mp4"))
    parser.add_argument("--estilo-subtitulo", choices=("karaoke_inferior", "seleccion_superior"), default="karaoke_inferior")
    parser.add_argument("--solo-props", action="store_true")
    parser.add_argument("--skip-fotos", action="store_true")
    args = parser.parse_args()

    res = construir_video_historia_ilustrada(
        titulo=str(args.titulo),
        texto_fuente=str(args.texto),
        cofradia=str(args.cofradia),
        fecha_doc=str(args.fecha),
        fuente_doc=str(args.fuente),
        remotion_dir=Path(args.remotion_dir),
        salida_mp4=Path(args.salida_mp4),
        numero_episodio=str(args.episodio),
        solo_props=bool(args.solo_props),
        skip_fotos=bool(args.skip_fotos),
        estilo_subtitulo=str(args.estilo_subtitulo),
    )
    print(redactar_secretos(json.dumps(res, ensure_ascii=False)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())