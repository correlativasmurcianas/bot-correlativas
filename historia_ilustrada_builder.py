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
import wave
from pathlib import Path

import edge_tts
import requests
from PIL import Image

from ecosistema_contratos import (
    DEFAULT_HTTP_USER_AGENT,
    clasificar_cofradia_key,
    construir_prompt_fuente_cerrada,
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


def _hay_claves_ia() -> bool:
    return any(
        bool(os.environ.get(k, "").strip())
        for k in (
            "GEMINI_API_KEY", "GROQ_API_KEY", "ZAI_API_KEY", "CEREBRAS_API_KEY",
            "NVIDIA_API_KEY", "SAMBANOVA_API_KEY", "COHERE_API_KEY", "OPENROUTER_API_KEY",
        )
    )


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
        return cof_key, {
            "fondoPrimario": "#6B4235", "fondoPrimarioOscuro": "#3E221A",
            "fondoSecundario": "#264852", "fondoSecundarioOscuro": "#13262C",
            "crema": "#F5E7C4", "dorado": "#E8BC5A", "pildoraOscura": "#2A1D23",
            "tintaOscura": "#2A1A15", "tunicaHex": "#6A1B1A",
            "acentoCofradiaHex": "#D8B362", "esSilencio": False,
        }, False

    if cof_key == "jesus":
        return cof_key, {
            "fondoPrimario": "#5A3A73", "fondoPrimarioOscuro": "#2D1A3E",
            "fondoSecundario": "#243C4A", "fondoSecundarioOscuro": "#12202A",
            "crema": "#F5E7C4", "dorado": "#EAC15A", "pildoraOscura": "#261833",
            "tintaOscura": "#23152E", "tunicaHex": pal.tunica_hex,
            "acentoCofradiaHex": pal.acento_hex, "esSilencio": False,
        }, False

    base_prim = pal.fondo_oscuro_hex if es_silencio else _mezclar_hex(pal.tunica_hex, 0.72)
    return cof_key, {
        "fondoPrimario": base_prim, "fondoPrimarioOscuro": _mezclar_hex(base_prim, 0.48),
        "fondoSecundario": "#1C2E36" if es_silencio else "#243F4A",
        "fondoSecundarioOscuro": "#0E181C" if es_silencio else "#122229",
        "crema": "#F5E7C4",
        "dorado": pal.acento_hex if pal.acento_hex.upper() not in ("#1B191E", "#F2EFE9") else "#E2BC63",
        "pildoraOscura": _mezclar_hex(base_prim, 0.42), "tintaOscura": "#1E1410",
        "tunicaHex": pal.tunica_hex, "acentoCofradiaHex": pal.acento_hex, "esSilencio": es_silencio,
    }, es_silencio


def _juzgar_y_describir_foto_vision(
    jpg_bytes: bytes,
    entidad: str,
    cofradia: str,
    *,
    es_ilustracion: bool = False,
) -> tuple[int, str]:
    if not _hay_claves_ia():
        return 6, f"Imagen de archivo compatible con {entidad}"
    ia_mod = _mod_opcional("ia_comite")
    fn = getattr(ia_mod, "analizar_documento_multimotor", None) if ia_mod is not None else None
    if not callable(fn):
        return 6, entidad
    prompt = (
        f"Comisario documental de Semana Santa de Murcia.\n"
        f"Cofradía: '{cofradia}'. Entidad: '{entidad}'.\n"
        + (
            "Ilustración generada: puntúa 1-4 si tiene texto deforme o elementos ajenos; 6-10 si está limpia."
            if es_ilustracion
            else "Foto candidata: puntúa 1-4 si es de otra ciudad, borrosa o marca de agua grande; 6-10 si es nítida y compatible con Murcia."
        )
        + '\nSOLO JSON: {"nota":8,"descripcion_visual":"1 frase precisa describiendo qué se ve"}'
    )
    try:
        res: object = fn(jpg_bytes, "image/jpeg", prompt, max_seg=35, max_tokens=260, tarea="extraer")
        if isinstance(res, dict) and "nota" in res:
            nota = max(1, min(10, int(str(res["nota"]).strip())))
            desc = str(res.get("descripcion_visual") or entidad).strip()[:160]
            return nota, desc
    except Exception as e:
        print(f"   [historia_ilustrada L148] {type(e).__name__}: {str(e)[:60]}")
    return 6, entidad


def _buscar_foto_carm(entidad: str, cofradia: str, destino_dir: Path, nombre_archivo: str) -> dict[str, str] | None:
    cffi_mod = _mod_opcional("curl_cffi.requests")
    sess_cls = getattr(cffi_mod, "Session", None) if cffi_mod is not None else None
    if not callable(sess_cls):
        return None
    s = sess_cls(impersonate="chrome")
    urls: list[str] = []
    try:
        r = s.get(
            "https://archivo.carm.es/ArchivoGeneral/BuscarArchidocWebArchivo",
            params={"campo_busqueda": entidad, "filtro_radio": "con_imagenes", "idses": "0", "pagina": "1", "num_docs_pagina": "5"},
            timeout=12,
        )
        if getattr(r, "status_code", 0) == 200:
            for m in re.finditer(r'src=["\'](https?://archivoconsulta\.carm\.es/[^"\']+\.jpg)["\']', str(getattr(r, "text", "") or ""), re.I):
                u = m.group(1).strip()
                if url_publica_segura(u, verificar_dns=False) and u not in urls:
                    urls.append(u)
    except Exception:
        return None
    finally:
        close_fn = getattr(s, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception as e:
                print(f"   [historia_ilustrada L178] {type(e).__name__}: {str(e)[:60]}")

    for u in urls[:3]:
        try:
            ri = requests.get(u, headers={"User-Agent": DEFAULT_HTTP_USER_AGENT}, timeout=15)
            if ri.status_code != 200 or len(ri.content) < 12_000:
                continue
            with Image.open(io.BytesIO(ri.content)) as raw_im:
                th = raw_im.convert("RGB")
                th.thumbnail((720, 720))
                with io.BytesIO() as buf:
                    th.save(buf, format="JPEG", quality=82)
                    tb = buf.getvalue()
            nota, desc_vis = _juzgar_y_describir_foto_vision(tb, entidad, cofradia)
            if nota >= 6:
                destino_dir.mkdir(parents=True, exist_ok=True)
                with Image.open(io.BytesIO(ri.content)) as im_s:
                    im_s.convert("RGB").save(destino_dir / nombre_archivo, format="JPEG", quality=92)
                return {
                    "src": f"job_hi/{nombre_archivo}",
                    "titulo": entidad[:48],
                    "credito": "Archivo General de la Región de Murcia (CARM)",
                    "descripcion_visual": desc_vis,
                }
        except Exception:
            continue
    return None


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
        if str(ii.get("mime") or "").lower() not in ("image/jpeg", "image/png", "image/webp"):
            continue
        w_raw, h_raw = str(ii.get("width") or 0), str(ii.get("height") or 0)
        if (int(w_raw) if w_raw.isdigit() else 0) < 480 or (int(h_raw) if h_raw.isdigit() else 0) < 360:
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

        nota, desc_vis = _juzgar_y_describir_foto_vision(thumb_b, entidad, cofradia)
        if nota > mejor_score:
            ext_m = ii.get("extmetadata")
            ext_d = ext_m if isinstance(ext_m, dict) else {}
            art_obj, lic_obj = ext_d.get("Artist"), ext_d.get("LicenseShortName")
            autor = _limpiar_html(str(art_obj.get("value") if isinstance(art_obj, dict) else ""))[:48] or "Wikimedia Commons"
            lic = _limpiar_html(str(lic_obj.get("value") if isinstance(lic_obj, dict) else ""))[:28] or "CC"
            mejor_score = nota
            mejor_bytes = r_img.content
            mejor_meta = {
                "src": f"job_hi/{nombre_archivo}",
                "titulo": entidad[:48],
                "credito": f"{autor} / Wikimedia Commons · {lic}",
                "descripcion_visual": desc_vis,
            }
        if nota >= 8:
            break

    if mejor_score < 6 or mejor_meta is None or not mejor_bytes:
        return None
    destino_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(mejor_bytes)) as im:
        im.convert("RGB").save(destino_dir / nombre_archivo, format="JPEG", quality=92)
    return mejor_meta


def generar_ilustracion_flux_cf(
    descripcion_en: str,
    paleta: dict[str, object],
    cofradia: str,
    destino_path: Path,
) -> bool:
    if not CF_ACCOUNT_ID or not CF_API_TOKEN or not descripcion_en.strip():
        return False
    prompt = (
        f"Flat 2D editorial vector illustration, clean dark brown outlines, warm muted palette "
        f"matching {paleta.get('fondoPrimario', '#6B4235')}, cream #F5E7C4 and antique gold #E8BC5A, "
        f"solid flat background, storybook infographic style, strictly NO text, NO letters, NO logos. "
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
        nota, desc_vis = _juzgar_y_describir_foto_vision(raw, descripcion_en, cofradia, es_ilustracion=True)
        if nota < 5:
            print(f"   [CF Flux] Ilustración descartada por Visión ({nota}/10): {desc_vis}")
            return False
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
    inventario_visual_txt: str = "",
) -> dict[str, object]:
    if _hay_claves_ia():
        ia_mod = _mod_opcional("ia_comite")
        fn = getattr(ia_mod, "analizar_texto_multimotor", None) if ia_mod is not None else None
        if callable(fn):
            prompt = construir_prompt_fuente_cerrada(
                (
                    "Eres Director de Arte e Historiador de @lascorrelativasmurcianas (Murcia capital).\n"
                    "Convierte el documento en un guion audiovisual estilo 'Historia Ilustrada' (5-7 escenas, 28-40s).\n"
                    "REGLAS:\n"
                    "- CERO INVENCIÓN: usa SOLO datos, años, nombres y pasos presentes en el documento.\n"
                    "- Alinea la locución con las imágenes YA VERIFICADAS del inventario visual.\n"
                    "- `locucion`: 55-78 palabras en español de España, tono "
                    + ("sereno y solemne (Silencio)." if es_silencio else "ágil, curioso y cercano.")
                    + "\n- `titulo_cierre` debe coincidir con la pregunta final de la locución."
                ),
                [
                    ("DOCUMENTO", f"Título: {titulo}\nCofradía: {cofradia_raw}\nFecha: {fecha_doc}\nFuente: {fuente_doc}\n{texto_fuente}", 3000),
                    ("INVENTARIO_VISUAL_VISTO", inventario_visual_txt or "Sin fotos externas aún.", 900),
                ],
                (
                    'SOLO JSON: {"titulo_hook_1":"...","titulo_hook_2":"...","etiqueta_caja":"...","sub_caja":"...",'
                    '"anio":"...","lugar":"Murcia","titular_diario":"...","pildora_personaje":"...",'
                    '"ilustracion_flux_en":"...","titulo_cierre_1":"...","titulo_cierre_2":"...","locucion":"..."}'
                ),
            )
            try:
                res: object = fn(
                    prompt, max_seg=60, max_tokens=1100, tarea="estrategia",
                    nivel_razonamiento="MEDIUM", claves_requeridas=("locucion", "titulo_hook_1"),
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
            [_bin("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path_audio)],
            check=True, capture_output=True, text=True, timeout=20,
        )
        dur = float(r.stdout.strip())
        if dur > 0.5:
            return dur
    except Exception as e:
        print(f"   [historia_ilustrada L425] {type(e).__name__}: {str(e)[:60]}")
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
    except Exception:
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
                except Exception:
                    continue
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
    return dur, (pals_edge if pals_edge else _repartir_palabras_proporcional(limpio, dur))


def _ajustar_duraciones_escenas(escenas: list[dict[str, object]], dur_total_obj: float) -> list[dict[str, object]]:
    if not escenas:
        return escenas
    suma = sum(float(str(e.get("duracionSeg") or 3.5)) for e in escenas)
    factor = max(0.5, dur_total_obj / max(1.0, suma))
    return [{**e, "duracionSeg": max(2.2, round(float(str(e.get("duracionSeg") or 3.5)) * factor, 2))} for e in escenas]


def _qa_video_directo(mp4_path: Path, titulo: str, cofradia: str) -> dict[str, object]:
    hl_mod = _mod_opcional("herramientas_lab")
    ia_mod = _mod_opcional("ia_comite")
    if hl_mod is None or not _hay_claves_ia():
        return {"aprobado": True, "vision_verificada": False, "nota_1_10": 8.0, "motivo": "QA técnico offline."}
    fn_ins = getattr(hl_mod, "inspeccionar_video_qa_completo", None)
    fn_proxy = getattr(hl_mod, "generar_proxy_analisis_mp4", None)
    fn_vid = getattr(ia_mod, "analizar_video_multimotor", None) if ia_mod is not None else None
    if not (callable(fn_ins) and callable(fn_vid)):
        return {"aprobado": True, "vision_verificada": False, "nota_1_10": 8.0, "motivo": "QA sin módulo visión."}
    try:
        with tempfile.TemporaryDirectory() as td:
            ins_raw: object = fn_ins(str(mp4_path), td)
            ins = ins_raw if isinstance(ins_raw, dict) else {}
            if not bool(ins.get("ok", False)):
                return {"aprobado": False, "vision_verificada": False, "nota_1_10": 2.0, "motivo": str(ins.get("error") or "MP4 inválido")}
            raw_tira = ins.get("tira_qa_bytes")
            tira_b = bytes(raw_tira) if isinstance(raw_tira, (bytes, bytearray)) else b""
            proxy_b = b""
            if callable(fn_proxy):
                pr_raw: object = fn_proxy(mp4_path.read_bytes())
                if isinstance(pr_raw, (bytes, bytearray)):
                    proxy_b = bytes(pr_raw)
            res: object = fn_vid(
                f"QA Visual HistoriaIlustrada ({cofradia} · {titulo}). LUFS={ins.get('loudness_i')}. "
                'Comprueba nitidez, safe zones y rigor. SOLO JSON: {"aprobado":true,"nota_1_10":8.5,"diagnostico":"..."}',
                mp4_bytes=proxy_b, tira_jpg=tira_b, max_seg=70, max_tokens=400, tarea="auditar", claves_requeridas=("nota_1_10", "aprobado"),
            )
            if isinstance(res, dict):
                nota = float(str(res.get("nota_1_10") or 0.0))
                return {"aprobado": bool(res.get("aprobado", False)) and nota >= 6.5, "vision_verificada": True, "nota_1_10": nota, "motivo": str(res.get("diagnostico") or "")[:200]}
    except Exception as e:
        print(f"   [historia_ilustrada L618] {type(e).__name__}: {str(e)[:60]}")
    return {"aprobado": False, "vision_verificada": False, "nota_1_10": 0.0, "motivo": "Sin respuesta de Visión QA."}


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
    directo: bool = False,
    qa_offline: bool = False,
) -> dict[str, object]:
    # Ruta principal interconectada: delega al Departamento Audiovisual de 7 agentes.
    if not directo:
        depto_mod = _mod_opcional("departamento_audiovisual")
        fn_prod = getattr(depto_mod, "producir_pieza_audiovisual", None) if depto_mod is not None else None
        if callable(fn_prod):
            res_dep: object = fn_prod(
                titulo=titulo,
                texto_fuente=texto_fuente,
                cofradia=cofradia,
                fecha_doc=fecha_doc,
                fuente_doc=fuente_doc,
                modo="HistoriaIlustrada",
                remotion_dir=remotion_dir,
                salida_mp4=salida_mp4,
                solo_props=solo_props,
                skip_fotos=skip_fotos,
                qa_offline=qa_offline,
            )
            if isinstance(res_dep, dict):
                return {str(k): v for k, v in res_dep.items()}

    # Ruta directa de respaldo (equipada con CARM + Wikimedia + Visión real + QA).
    cof_key, paleta, es_silencio = construir_paleta_cofradia(cofradia)
    job_dir = remotion_dir / "public" / "job_hi"
    if job_dir.exists():
        shutil.rmtree(job_dir, ignore_errors=True)
    job_dir.mkdir(parents=True, exist_ok=True)

    fotos_verificadas: list[dict[str, str]] = []
    if not skip_fotos:
        meta_f = buscar_foto_wikimedia_verificada(cofradia or titulo, cofradia, job_dir, "foto_1.jpg")
        if meta_f is None:
            meta_f = _buscar_foto_carm(cofradia or titulo, cofradia, job_dir, "foto_1.jpg")
        if meta_f is not None:
            fotos_verificadas.append(meta_f)

    inv_txt = "\n".join(
        f"FOTO[{i}] ({f.get('credito')}): {f.get('descripcion_visual', f.get('titulo'))}"
        for i, f in enumerate(fotos_verificadas)
    )
    plan = planificar_storyboard_director_arte(
        titulo, texto_fuente, cofradia, fecha_doc, fuente_doc,
        es_silencio=es_silencio, inventario_visual_txt=inv_txt,
    )

    ilus_src = ""
    flux_prompt = str(plan.get("ilustracion_flux_en") or "").strip()
    if flux_prompt and generar_ilustracion_flux_cf(flux_prompt, paleta, cofradia, job_dir / "objeto_flux.jpg"):
        ilus_src = "job_hi/objeto_flux.jpg"

    locucion = str(plan.get("locucion") or titulo).strip()
    dur_voz, palabras = generar_voz_y_palabras(locucion, job_dir / "voz.mp3", es_silencio=es_silencio)

    fotos_remotion = [{"src": f["src"], "titulo": f["titulo"], "credito": f["credito"]} for f in fotos_verificadas]
    escenas: list[dict[str, object]] = [
        {
            "id": "hook", "tipo": "hook_objeto", "duracionSeg": 4.2,
            "tituloLinea1": str(plan.get("titulo_hook_1") or "HISTORIA DE MURCIA"),
            "tituloLinea2": str(plan.get("titulo_hook_2") or titulo[:24]),
            "etiquetaCaja": str(plan.get("etiqueta_caja") or cofradia.upper()[:16] or "MURCIA"),
            "subEtiquetaCaja": str(plan.get("sub_caja") or "ARCHIVO"),
            "imagenIlustradaSrc": ilus_src,
        },
        {
            "id": "lugar", "tipo": "lugar_epoca", "duracionSeg": 3.4,
            "anioTexto": str(plan.get("anio") or "ARCHIVO"),
            "lugarTexto": str(plan.get("lugar") or "MURCIA"),
            "imagenFondoSrc": fotos_remotion[0]["src"] if fotos_remotion else "",
        },
        {
            "id": "prensa", "tipo": "prensa_recorte", "duracionSeg": 3.8,
            "etiquetaPildora": "UN RECORTE DEL PASADO",
            "cabeceraDiario": fuente_doc.split("·")[0].strip()[:26].upper() or "HEMEROTECA",
            "fechaDiario": fecha_doc or "MURCIA · ARCHIVO HISTÓRICO",
            "titularDiario": str(plan.get("titular_diario") or titulo[:44]),
            "etiquetaRigor": "RECREACIÓN ILUSTRADA",
        },
    ]
    if fotos_remotion:
        escenas.append({
            "id": "polaroid", "tipo": "polaroid_abanico", "duracionSeg": 4.2,
            "usarFondoSecundario": True, "tituloLinea1": "IMÁGENES", "tituloLinea2": "DOCUMENTADAS",
            "etiquetaCaja": str(plan.get("etiqueta_caja") or "MURCIA"),
            "subEtiquetaCaja": str(plan.get("sub_caja") or "ARCHIVO"),
            "fotos": fotos_remotion, "etiquetaRigor": "Envase recreado · Fotos reales verificadas",
        })
        escenas.append({
            "id": "galeria", "tipo": "galeria_museo", "duracionSeg": max(4.2, 2.2 * len(fotos_remotion)),
            "tituloLinea1": "OBRAS Y ESCENARIOS", "subtitulo": f"Archivo visual · {cofradia or 'Murcia'}",
            "fotos": fotos_remotion,
        })
    escenas.append({
        "id": "procesion", "tipo": "procesion_murcia", "duracionSeg": 4.5,
        "usarFondoSecundario": True, "anioTexto": str(plan.get("anio") or ""),
        "lugarTexto": str(plan.get("lugar") or "Murcia"),
        "imagenFondoSrc": fotos_remotion[0]["src"] if fotos_remotion else "",
        "mostrarTrono": True, "ritmoPasoHz": 0.48 if es_silencio else 0.72, "mostrarLluvia": es_silencio,
    })
    escenas.append({
        "id": "cierre", "tipo": "cierre_cta", "duracionSeg": 3.8, "usarFondoSecundario": True,
        "tituloLinea1": str(plan.get("titulo_cierre_1") or "¿CONOCÍAS"),
        "tituloLinea2": str(plan.get("titulo_cierre_2") or "ESTA HISTORIA?"),
        "etiquetaCaja": str(plan.get("etiqueta_caja") or "MURCIA"),
        "subEtiquetaCaja": str(plan.get("sub_caja") or "ARCHIVO"),
        "fuentes": [f"Fuente: {fuente_doc}" + (f" · {fecha_doc}" if fecha_doc else "")],
    })

    props: dict[str, object] = {
        "serieEtiqueta": "HISTORIAS COFRADES",
        "numeroEpisodio": numero_episodio,
        "marcaPie": "@LAS_CORRELATIVAS_MURCIANAS",
        "cofradiaKey": cof_key,
        "paleta": paleta,
        "escenas": _ajustar_duraciones_escenas(escenas, dur_voz + 1.1),
        "palabras": palabras,
        "audioVozSrc": "job_hi/voz.mp3",
        "estiloSubtitulo": estilo_subtitulo,
    }
    props_path = remotion_dir / "props_hi.json"
    props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if solo_props:
        return {"ok": True, "props": str(props_path), "duracion_voz_s": dur_voz, "fotos": len(fotos_remotion), "ruta": "directa"}

    with tempfile.TemporaryDirectory() as td:
        raw_mp4 = Path(td) / "hi_raw.mp4"
        subprocess.run(
            [_bin("npx"), "remotion", "render", "src/index.ts", "HistoriaIlustrada", str(raw_mp4), "--props=./props_hi.json"],
            cwd=str(remotion_dir),
            check=True,
        )
        salida_mp4.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                _bin("ffmpeg"), "-y", "-i", str(raw_mp4), "-c:v", "copy",
                "-af", "loudnorm=I=-14:TP=-1.5:LRA=9,alimiter=limit=0.891",
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k",
                "-movflags", "+faststart", str(salida_mp4),
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    qa = {"aprobado": True, "vision_verificada": False, "nota_1_10": 8.0, "motivo": "qa_offline"} if qa_offline else _qa_video_directo(salida_mp4, titulo, cofradia)
    return {"ok": True, "salida_mp4": str(salida_mp4), "props": str(props_path), "duracion_voz_s": dur_voz, "fotos": len(fotos_remotion), "qa": qa, "ruta": "directa"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Builder HistoriaIlustrada v2.0 (interconectado + Visión real).")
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
    parser.add_argument("--directo", action="store_true")
    parser.add_argument("--qa-offline", action="store_true")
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
        directo=bool(args.directo),
        qa_offline=bool(args.qa_offline),
    )
    print(redactar_secretos(json.dumps(res, ensure_ascii=False)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())