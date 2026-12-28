"""Motor compartido de Tendencias Vivas, Visión Anti-Error y Marca Corporativa.

Sirve por igual a Facebook, YouTube (Shorts + Largos 16:9), TikTok y Threads:
1. Radar real de tendencias por plataforma (RSS YouTube sin XXE + DDG + respaldo
   `yt-dlp --flat-playlist` + análisis de vídeo real vía `ia_comite.analizar_video_multimotor`).
2. Verificador visual FAIL-CLOSED de imágenes de apoyo con detección real de MIME por
   magic bytes (JPEG/PNG/WebP): bloquea fotos de otra ciudad, otra cofradía o relleno.
3. Cargador real de activos de marca (logo corporativo + escudo EXACTO de la cofradía)
   desde `Cola_Reels` / Drive.
4. Validador de guion y voz humana alineado con Instagram (`anti_slop_es` + léxico murciano).

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore), ruff y tests_sistema.py.
"""

from __future__ import annotations

import html as html_lib
import importlib
import importlib.util
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from ecosistema_contratos import (
    IDX_COLA_REELS,
    IaComiteRouterAdapter,
    Plataforma,
    TABS_REALES,
    UrllibJsonTransport,
    abrir_url_segura,
    clasificar_cofradia_key,
    construir_prompt_fuente_cerrada,
    crear_router_ia_comite,
    kv_get,
    kv_set,
    redactar_secretos,
    url_publica_segura,
    utc_now_iso,
)
from sheets_drive_seguro import SheetsClienteSeguro

_MAX_IMG_BYTES = 12_000_000
_MIN_IMG_PX = 480
_MAX_YT_PROXY_BYTES = 18_000_000
_YT_URL_RE = re.compile(
    r"https?://(?:www\.|m\.)?(?:youtube\.com/(?:shorts/|watch\?v=)|youtu\.be/)([A-Za-z0-9_-]{8,15})"
)
_YT_CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{20,26}$")
_DRIVE_ID_RE = re.compile(r"(?:/d/|[?&]id=)([A-Za-z0-9_-]{15,})")

_QUERIES_TENDENCIAS_PLATAFORMA: dict[Plataforma, tuple[str, ...]] = {
    Plataforma.FACEBOOK: (
        "site:youtube.com/shorts historia españa archivo periodico antiguo documental",
        "site:youtube.com/shorts semana santa historia curiosidades patrimonio",
    ),
    Plataforma.YOUTUBE_SHORTS: (
        "site:youtube.com/shorts historia documental archivo mapa animado",
        "site:youtube.com/shorts vox johnny harris newspaper editing",
    ),
    Plataforma.YOUTUBE_LONG: (
        "site:youtube.com/watch documental historia archivo españa siglo XVIII",
        "site:youtube.com/watch visual investigation historical map documentary",
    ),
    Plataforma.TIKTOK: (
        "site:youtube.com/shorts hook historia misterio archivo rapido",
        "site:youtube.com/shorts editing archival photos documentary style",
    ),
    Plataforma.THREADS: (
        "site:youtube.com/shorts hilo historia arte barroco españa",
    ),
    Plataforma.INSTAGRAM: (
        "site:youtube.com/shorts historia documental periodico archivo edicion",
    ),
    Plataforma.X: (
        "site:youtube.com/shorts historia españa archivo curioso",
    ),
}

_OTROS_MUNICIPIOS_EXCL: frozenset[str] = frozenset(
    {
        "cartagena", "lorca", "sevilla", "malaga", "zamora", "valladolid",
        "cuenca", "toledo", "granada", "cordoba", "alicante", "orihuela",
        "elche", "albacete", "cieza", "jumilla", "yecla", "totana", "caravaca",
        "mula", "marrajos", "californios", "paso azul", "paso blanco",
    }
)

_PLANTILLAS_ROBOTICAS_PROHIBIDAS: tuple[re.Pattern[str], ...] = (
    re.compile(r"¿sab[ií]as\s+qu[eé]\s+secreto\s+guardan\s+los\s+archivos\s+de\s+murcia", re.I),
    re.compile(r"en\s+el\s+coraz[oó]n\s+de\s+nuestra\s+ciudad,\s+un\s+antiguo\s+documento", re.I),
    re.compile(r"este\s+testimonio\s+devuelve\s+la\s+vida\s+a\s+nuestras\s+ra[ií]ces", re.I),
)


def _norm_ascii(texto: str) -> str:
    n = unicodedata.normalize("NFD", str(texto or ""))
    return re.sub(r"\s+", " ", "".join(c for c in n if unicodedata.category(c) != "Mn")).lower().strip()


def _detectar_mime_imagen(img_bytes: bytes) -> str:
    if img_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(img_bytes) >= 12 and img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP":
        return "image/webp"
    if img_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    return "image/jpeg"


def _extraer_drive_id(raw: str) -> str:
    txt = str(raw or "").strip()
    m = _DRIVE_ID_RE.search(txt)
    if m is not None:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{15,}", txt):
        return txt
    return ""


def _es_ciudad_ajena(texto: str, contexto_doc: str) -> bool:
    t = _norm_ascii(texto)
    c = _norm_ascii(contexto_doc)
    t_eval = re.sub(r"diocesis de cartagena|obispado de cartagena|region de murcia", " ", t)
    return any(
        bool(re.search(rf"\b{re.escape(m)}\b", t_eval)) and m not in c
        for m in _OTROS_MUNICIPIOS_EXCL
    )


def _es_otra_cofradia(texto: str, cofradia_esperada_key: str) -> bool:
    if not cofradia_esperada_key or cofradia_esperada_key == "otros":
        return False
    detectada = clasificar_cofradia_key(texto)
    return detectada != "otros" and detectada != cofradia_esperada_key


def _descargar_bytes_imagen_segura(url: str) -> bytes:
    if not url_publica_segura(url, verificar_dns=True):
        return b""
    req = urllib.request.Request(  # noqa: S310
        url,
        headers={
            "User-Agent": "LasCorrelativasMurcianas-VisualQA/1.0 (+https://github.com/correlativasmurcianas)",
            "Accept": "image/*,*/*;q=0.8",
        },
        method="GET",
    )
    try:
        with abrir_url_segura(
            req,
            timeout_s=20.0,
            verificar_dns=True,
            permitir_redirects=True,
        ) as resp:
            if int(getattr(resp, "status", 0)) >= 400:
                return b""
            hdrs = getattr(resp, "headers", None)
            ctype = str(hdrs.get("Content-Type") or "").split(";", 1)[0].strip().lower() if hdrs is not None else ""
            if ctype and not ctype.startswith("image/") and ctype != "application/octet-stream":
                return b""
            buf = bytearray()
            while True:
                chunk = resp.read(262_144)
                if not chunk:
                    break
                buf.extend(chunk)
                if len(buf) > _MAX_IMG_BYTES:
                    return b""
            return bytes(buf) if len(buf) > 5000 else b""
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, ValueError):
        return b""


def _firma_perceptual_bytes(img_bytes: bytes) -> tuple[bool, int, int, list[int]]:
    """Valida imagen decodificable, dimensiones mínimas y hash perceptual simple."""
    if not img_bytes or importlib.util.find_spec("PIL.Image") is None:
        return False, 0, 0, []
    try:
        pil_img = importlib.import_module("PIL.Image")
        open_fn = getattr(pil_img, "open", None)
        if not callable(open_fn):
            return False, 0, 0, []
        im = open_fn(io.BytesIO(img_bytes))
        try:
            size_obj = getattr(im, "size", (0, 0))
            w = int(size_obj[0]) if isinstance(size_obj, tuple) and len(size_obj) >= 2 else 0
            h = int(size_obj[1]) if isinstance(size_obj, tuple) and len(size_obj) >= 2 else 0
            if w < _MIN_IMG_PX or h < _MIN_IMG_PX:
                return False, w, h, []
            conv_fn = getattr(im, "convert", None)
            if not callable(conv_fn):
                return True, w, h, []
            im_g = conv_fn("L")
            res_fn = getattr(im_g, "resize", None)
            data_fn = getattr(res_fn((9, 8)) if callable(res_fn) else im_g, "getdata", None)
            if not callable(data_fn):
                return True, w, h, []
            px = [int(p) for p in list(data_fn())]
            bits: list[int] = []
            for row in range(8):
                off = row * 9
                for col in range(8):
                    bits.append(1 if px[off + col] > px[off + col + 1] else 0)
            return True, w, h, bits
        finally:
            close_fn = getattr(im, "close", None)
            if callable(close_fn):
                close_fn()
    except Exception:
        return False, 0, 0, []


def _es_firma_duplicada(bits: list[int], vistas: list[list[int]], max_hamming: int = 8) -> bool:
    if not bits:
        return False
    for prev in vistas:
        if len(prev) != len(bits):
            continue
        dist = sum(1 for a, b in zip(bits, prev, strict=True) if a != b)
        if dist <= max_hamming:
            return True
    return False


def verificar_imagen_apoyo_con_vision(
    img_bytes: bytes,
    *,
    entidad_esperada: str,
    cofradia_o_tema: str,
    es_cofrade: bool,
    contexto_doc: str,
    ia_mod: object | None = None,
) -> tuple[bool, float, str]:
    """Gate FAIL-CLOSED por visión real: bloquea fotos de otra cosa, ciudad o cofradía."""
    if not img_bytes:
        return False, 0.0, "Imagen vacía."
    if ia_mod is not None:
        adapter: IaComiteRouterAdapter | None = (
            ia_mod if isinstance(ia_mod, IaComiteRouterAdapter) else IaComiteRouterAdapter(ia_mod)
        )
    else:
        adapter = crear_router_ia_comite()
    if adapter is None:
        return False, 0.0, "FAIL-CLOSED: sin IA visual para verificar autenticidad de imagen de apoyo."

    cof_key = clasificar_cofradia_key(cofradia_o_tema) if es_cofrade else "otros"
    prompt = construir_prompt_fuente_cerrada(
        (
            "Eres el Verificador Visual Histórico ESTRICTO de @lascorrelativasmurcianas (MURCIA CAPITAL).\n"
            "Tu trabajo es IMPEDIR que se publique una foto equivocada, de otra ciudad, de otra cofradía o de relleno.\n"
            f"Se busca imagen de: '{entidad_esperada}' (cofradía/tema clave: '{cof_key}', semana_santa={es_cofrade}).\n"
            "REGLAS INQUEBRANTABLES:\n"
            "1. Si ves otra ciudad (Sevilla, Cartagena, Lorca, Málaga, etc.) -> ciudad_correcta=false.\n"
            "2. Si es otra cofradía distinta (ej. túnica/escudo/paso diferente) -> cofradia_correcta=false.\n"
            "3. Si hay marcas de agua, capturas de móvil, memes, collage feo, logos de bancos de stock o borrosidad -> sin_ruido=false.\n"
            "4. Si NO puedes confirmar con alta confianza que encaja con la escena -> coincide_sujeto=false."
        ),
        [("CONTEXTO_DOCUMENTO", contexto_doc, 700)],
        (
            'SOLO JSON: {"coincide_sujeto":true,"ciudad_correcta":true,'
            '"cofradia_correcta":true,"sin_ruido":true,"calidad_1_10":8,"motivo":"..."}'
        ),
    )
    mime_real = _detectar_mime_imagen(img_bytes)
    try:
        res = adapter.analizar_imagen_json(
            img_bytes,
            mime_real,
            prompt,
            max_seg=55,
            max_tokens=360,
            tarea="auditar",
            nivel_razonamiento="LOW",
            claves_requeridas=("coincide_sujeto", "calidad_1_10"),
        )
    except Exception as exc:
        return False, 0.0, f"Error verificador visual: {redactar_secretos(str(exc))[:120]}"

    if not isinstance(res, dict):
        return False, 0.0, "FAIL-CLOSED: IA visual no devolvió dictamen válido."

    ok_sujeto = bool(res.get("coincide_sujeto", False))
    ok_ciudad = bool(res.get("ciudad_correcta", False))
    ok_cof = bool(res.get("cofradia_correcta", False))
    ok_ruido = bool(res.get("sin_ruido", False))
    try:
        nota = float(str(res.get("calidad_1_10") or 0))
    except (ValueError, TypeError):
        nota = 0.0
    motivo = str(res.get("motivo") or "")[:200]
    aprobada = ok_sujeto and ok_ciudad and ok_cof and ok_ruido and nota >= 7.0
    return aprobada, round(max(0.0, min(10.0, nota)), 2), motivo or ("OK" if aprobada else "Descartada por visión")


def _buscar_candidatas_wikimedia(
    query: str,
    limit: int = 8,
    *,
    transport: UrllibJsonTransport | None = None,
) -> list[tuple[str, str]]:
    tr = transport or UrllibJsonTransport(max_reintentos=2, verificar_dns=True)
    resp = tr.get_json(
        "https://commons.wikimedia.org/w/api.php",
        {
            "action": "query",
            "generator": "search",
            "gsrnamespace": "6",
            "gsrsearch": f"filetype:bitmap {query}",
            "gsrlimit": str(max(1, min(limit, 15))),
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": "1280",
            "format": "json",
        },
        timeout_s=14.0,
    )
    if resp["status"] != 200:
        return []
    q_obj = resp["body"].get("query")
    pages = q_obj.get("pages") if isinstance(q_obj, dict) else None
    if not isinstance(pages, dict):
        return []
    out: list[tuple[str, str]] = []
    for pv in pages.values():
        if not isinstance(pv, dict):
            continue
        titulo = str(pv.get("title") or "").replace("File:", "")
        info_l = pv.get("imageinfo")
        if not isinstance(info_l, list) or not info_l or not isinstance(info_l[0], dict):
            continue
        ii = info_l[0]
        mime = str(ii.get("mime") or "").lower()
        if "jpeg" not in mime and "png" not in mime and "webp" not in mime:
            continue
        url = str(ii.get("thumburl") or ii.get("url") or "").strip()
        if not url or not url_publica_segura(url, verificar_dns=False):
            continue
        ext_m = ii.get("extmetadata")
        desc = ""
        if isinstance(ext_m, dict):
            d_obj = ext_m.get("ImageDescription")
            if isinstance(d_obj, dict):
                desc = re.sub(r"<[^>]+>", " ", html_lib.unescape(str(d_obj.get("value") or "")))
        out.append((url, f"{titulo} {desc[:220]}".strip()))
    return out


def _buscar_candidatas_wikipedia_es(
    query: str,
    limit: int = 5,
    *,
    transport: UrllibJsonTransport | None = None,
) -> list[tuple[str, str]]:
    tr = transport or UrllibJsonTransport(max_reintentos=2, verificar_dns=True)
    resp = tr.get_json(
        "https://es.wikipedia.org/w/api.php",
        {
            "action": "query",
            "generator": "search",
            "gsrsearch": query,
            "gsrlimit": str(max(1, min(limit, 10))),
            "prop": "pageimages|extracts",
            "piprop": "thumbnail|original",
            "pithumbsize": "1280",
            "exintro": "1",
            "explaintext": "1",
            "format": "json",
        },
        timeout_s=12.0,
    )
    if resp["status"] != 200:
        return []
    q_obj = resp["body"].get("query")
    pages = q_obj.get("pages") if isinstance(q_obj, dict) else None
    if not isinstance(pages, dict):
        return []
    out: list[tuple[str, str]] = []
    for pv in pages.values():
        if not isinstance(pv, dict):
            continue
        tit = str(pv.get("title") or "")
        ext = str(pv.get("extract") or "")[:240]
        if "murcia" not in _norm_ascii(f"{tit} {ext}"):
            continue
        th = pv.get("thumbnail")
        orig = pv.get("original")
        u = str(
            (th.get("source") if isinstance(th, dict) else "")
            or (orig.get("source") if isinstance(orig, dict) else "")
        ).strip()
        if u and url_publica_segura(u, verificar_dns=False):
            out.append((u, f"{tit} {ext}".strip()))
    return out


def buscar_imagenes_apoyo_verificadas(
    queries_entidades: list[tuple[str, str]],
    *,
    cofradia_o_tema: str,
    es_cofrade: bool,
    contexto_doc: str,
    max_fotos: int = 3,
    salida_dir: Path | None = None,
    urls_usadas: set[str] | None = None,
) -> list[dict[str, object]]:
    """Devuelve SOLO fotos reales verificadas por visión IA (cero fotos equivocadas)."""
    vistos = urls_usadas if urls_usadas is not None else set()
    firmas: list[list[int]] = []
    cof_key = clasificar_cofradia_key(cofradia_o_tema) if es_cofrade else "otros"
    aprobadas: list[dict[str, object]] = []
    tr = UrllibJsonTransport(max_reintentos=2, verificar_dns=True)

    for idx_q, (entidad, query_raw) in enumerate(queries_entidades):
        if len(aprobadas) >= max_fotos:
            break
        query = query_raw.strip() or entidad.strip()
        if "murcia" not in _norm_ascii(query):
            query = f"{query} Murcia"

        cands = _buscar_candidatas_wikimedia(query, transport=tr) + _buscar_candidatas_wikipedia_es(query, transport=tr)
        for url, meta_txt in cands:
            if len(aprobadas) >= max_fotos:
                break
            if url in vistos:
                continue
            if _es_ciudad_ajena(meta_txt, contexto_doc):
                continue
            if _es_otra_cofradia(meta_txt, cof_key):
                continue
            vistos.add(url)

            raw = _descargar_bytes_imagen_segura(url)
            if not raw:
                continue
            ok_img, w, h, bits = _firma_perceptual_bytes(raw)
            if not ok_img or _es_firma_duplicada(bits, firmas):
                continue

            ok_vis, nota_vis, motivo = verificar_imagen_apoyo_con_vision(
                raw,
                entidad_esperada=entidad,
                cofradia_o_tema=cofradia_o_tema,
                es_cofrade=es_cofrade,
                contexto_doc=contexto_doc,
            )
            if not ok_vis:
                print(f"   [VisualQA] Descartada '{entidad[:30]}' ({nota_vis}/10): {motivo[:90]}")
                continue

            firmas.append(bits)
            ruta_guardada = ""
            if salida_dir is not None:
                salida_dir.mkdir(parents=True, exist_ok=True)
                fp = salida_dir / f"apoyo_{idx_q}_{len(aprobadas)}.jpg"
                fp.write_bytes(raw)
                ruta_guardada = str(fp)
            aprobadas.append(
                {
                    "url": url,
                    "entidad": entidad,
                    "titulo_meta": meta_txt[:140],
                    "resolucion": f"{w}x{h}",
                    "nota_vision": nota_vis,
                    "motivo": motivo,
                    "ruta_local": ruta_guardada,
                }
            )
            print(f"   [VisualQA] ✓ Verificada '{entidad[:30]}' ({nota_vis}/10, {w}x{h})")
            break  # 1 foto verificada sólida por entidad antes de pasar a la siguiente.

    return aprobadas


def cargar_activos_marca_corporativos(
    cofradia_o_tema: str,
    *,
    es_cofrade: bool = True,
    cliente_sheets: SheetsClienteSeguro | None = None,
) -> tuple[str, str]:
    """Devuelve `(logo_url_o_id, escudo_url_o_id)` reales desde `Cola_Reels` K/L."""
    env_logo = os.environ.get("LOGO_CORPORATIVO_DRIVE_ID", "").strip()
    cli = cliente_sheets if cliente_sheets is not None else SheetsClienteSeguro.desde_entorno()
    logo_id = env_logo
    escudo_id = ""
    cof_target = clasificar_cofradia_key(cofradia_o_tema) if es_cofrade else "otros"

    if cli is None:
        return logo_id, escudo_id
    try:
        rows = cli.leer_rango(TABS_REALES["cola_reels"], "A2:L250")
    except Exception:
        return logo_id, escudo_id

    for row in reversed(rows):
        if len(row) <= IDX_COLA_REELS["logo_url"]:
            continue
        if not logo_id:
            cand_logo = _extraer_drive_id(row[IDX_COLA_REELS["logo_url"]])
            if cand_logo:
                logo_id = cand_logo
        if es_cofrade and cof_target != "otros" and not escudo_id and len(row) > IDX_COLA_REELS["escudo_url"]:
            cof_row = clasificar_cofradia_key(row[IDX_COLA_REELS["cofradia"]] if len(row) > IDX_COLA_REELS["cofradia"] else "")
            if cof_row == cof_target:
                cand_esc = _extraer_drive_id(row[IDX_COLA_REELS["escudo_url"]])
                if cand_esc:
                    escudo_id = cand_esc
        if logo_id and (escudo_id or not es_cofrade or cof_target == "otros"):
            break
    return logo_id, escudo_id


def validar_voz_y_guion_humano(texto: str, *, contexto: str = "reel") -> tuple[str, int, list[str]]:
    """Limpia muletillas robóticas, aplica léxico murciano y verifica naturalidad."""
    alertas: list[str] = []
    limpio = re.sub(r"\s+", " ", str(texto or "")).strip()
    if not limpio:
        return "", 0, ["Guion vacío."]

    for pat in _PLANTILLAS_ROBOTICAS_PROHIBIDAS:
        if pat.search(limpio):
            alertas.append("Detectada plantilla robótica prohibida.")
            return limpio, 25, alertas

    # Respeta citas literales «...» al aplicar léxico nazareno murciano.
    partes = re.split(r"(«[^»]+»)", limpio)
    reemplazos = (
        (r"\bcabos?\s+de\s+varas?\b", "cabo de andas"),
        (r"\bcapataz\b", "cabo de andas"),
        (r"\bcostaleros\b", "estantes"),
        (r"\bcostalero\b", "estante"),
        (r"\bcapirotes\b", "capuces"),
        (r"\bcapirote\b", "capuz"),
    )
    for idx, seg in enumerate(partes):
        if not (seg.startswith("«") and seg.endswith("»")):
            for pat_r, rep in reemplazos:
                seg = re.sub(pat_r, rep, seg, flags=re.IGNORECASE)
            partes[idx] = seg
    limpio = "".join(partes)

    score_h = 78
    if importlib.util.find_spec("anti_slop_es") is not None:
        try:
            as_mod = importlib.import_module("anti_slop_es")
            fn_clean = getattr(as_mod, "limpiar_tics_seguros_es", None)
            if callable(fn_clean):
                limpio = str(fn_clean(limpio, depurar_murcia=True))
            fn_aud = getattr(as_mod, "auditar_texto_es", None)
            if callable(fn_aud):
                res_a: object = fn_aud(limpio, contexto=contexto)
                if isinstance(res_a, dict):
                    raw_sc = res_a.get("score")
                    if isinstance(raw_sc, (int, float)) and not isinstance(raw_sc, bool):
                        score_h = int(round(raw_sc))
                    if score_h < 65:
                        alertas.append(f"anti_slop_es detectó tono artificial ({score_h}/100).")
        except Exception as exc_as:
            print(f"   [anti_slop_es] Fallback local: {redactar_secretos(str(exc_as))[:100]}")
    return limpio, score_h, alertas


def _parsear_feed_youtube_sin_xxe(xml_txt: str) -> list[tuple[int, str, str]]:
    entradas: list[tuple[int, str, str]] = []
    for bloque in re.findall(r"<entry\b[^>]*>([\s\S]*?)</entry>", xml_txt or "", re.I):
        m_lk = re.search(r'<link[^>]+href=["\']([^"\']+)["\']', bloque, re.I)
        m_tit = re.search(r"<title[^>]*>([\s\S]*?)</title>", bloque, re.I)
        m_st = re.search(r'media:statistics[^>]+views=["\'](\d+)["\']', bloque, re.I)
        raw_lk = m_lk.group(1) if m_lk else ""
        m_yt = _YT_URL_RE.search(raw_lk)
        if m_yt is None:
            continue
        url = f"https://www.youtube.com/watch?v={m_yt.group(1)}"
        tit = html_lib.unescape(re.sub(r"<[^>]+>", "", m_tit.group(1))).strip() if m_tit else ""
        views = int(m_st.group(1)) if m_st else 0
        entradas.append((views, url, tit))
    return entradas


def _buscar_tendencias_ytdlp_fallback(
    plataforma: Plataforma,
    limite: int = 5,
) -> list[tuple[int, str, str]]:
    yt_bin = shutil.which("yt-dlp")
    if yt_bin is None:
        return []
    queries = _QUERIES_TENDENCIAS_PLATAFORMA.get(plataforma, ())
    if not queries:
        return []
    q_clean = re.sub(r"site:\S+\s*", "", queries[0]).strip()
    if not q_clean:
        return []
    try:
        pr = subprocess.run(
            [
                yt_bin,
                "--flat-playlist",
                "--dump-single-json",
                "--no-warnings",
                "--ignore-errors",
                "--socket-timeout", "10",
                f"ytsearch{max(3, min(limite, 8))}:{q_clean}",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=25,
        )
        if not pr.stdout.strip().startswith("{"):
            return []
        dec: object = json.loads(pr.stdout)
        entries = dec.get("entries") if isinstance(dec, dict) else None
        if not isinstance(entries, list):
            return []
        out: list[tuple[int, str, str]] = []
        for ent in entries:
            if not isinstance(ent, dict):
                continue
            yid = str(ent.get("id") or "").strip()
            tit = str(ent.get("title") or "").strip()
            raw_v = ent.get("view_count")
            views = int(raw_v) if isinstance(raw_v, (int, float)) and not isinstance(raw_v, bool) else 0
            if yid and re.fullmatch(r"[A-Za-z0-9_-]{8,15}", yid):
                out.append((views, f"https://www.youtube.com/watch?v={yid}", tit))
        return out
    except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError):
        return []


def _descargar_proxy_ytdlp(yt_url: str, max_dur_s: int = 75) -> bytes:
    yt_bin = shutil.which("yt-dlp")
    m = _YT_URL_RE.search(yt_url)
    if yt_bin is None or m is None:
        return b""
    safe_url = f"https://www.youtube.com/watch?v={m.group(1)}"
    with tempfile.TemporaryDirectory(prefix="trend_proxy_") as td:
        out_tmpl = str(Path(td) / "ref.%(ext)s")
        try:
            subprocess.run(
                [
                    yt_bin, "--no-playlist", "--quiet", "--no-warnings",
                    "--socket-timeout", "10",
                    "--max-filesize", "18M",
                    "--match-filter", f"duration <= {max_dur_s}",
                    "-f", "mp4[height<=480]/worst[ext=mp4]/worst",
                    "-o", out_tmpl,
                    "--",
                    safe_url,
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=45,
            )
            for p in Path(td).iterdir():
                if p.is_file() and 20_000 < p.stat().st_size <= _MAX_YT_PROXY_BYTES:
                    return p.read_bytes()
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
            return b""
    return b""


def escanear_tendencias_plataforma(
    conn: sqlite3.Connection,
    plataforma: Plataforma,
    *,
    canales_yt_ids: list[str] | None = None,
    max_videos_vistos: int = 2,
    sincronizar_sheets: bool = False,
    cliente_sheets: SheetsClienteSeguro | None = None,
    forzar: bool = False,
    ttl_horas: int = 18,
) -> dict[str, object]:
    """Escanea tendencias reales con VISIÓN de vídeo para una plataforma independiente."""
    kv_key = f"tendencias::{plataforma.value}"
    raw_cache = kv_get(conn, kv_key, "")
    if raw_cache and not forzar:
        try:
            dec: object = json.loads(raw_cache)
            if isinstance(dec, dict):
                ts_str = str(dec.get("generado_en") or "")
                if ts_str:
                    dt_prev = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                    if dt_prev.tzinfo is None:
                        dt_prev = dt_prev.replace(tzinfo=timezone.utc)
                    edad_h = (datetime.now(timezone.utc) - dt_prev.astimezone(timezone.utc)).total_seconds() / 3600.0
                    if edad_h < ttl_horas and dec.get("videos_vistos"):
                        return {str(k): v for k, v in dec.items()}
        except (json.JSONDecodeError, ValueError) as exc_c:
            print(f"   [Radar Tendencias Cache {plataforma.value}] Cache inválida: {redactar_secretos(str(exc_c))[:80]}")

    candidatos_yt: list[tuple[int, str, str]] = []
    web_refs: list[dict[str, str]] = []
    vistos: set[str] = set()

    for ch_id in (canales_yt_ids or [])[:4]:
        if not _YT_CHANNEL_ID_RE.fullmatch(ch_id.strip()):
            continue
        feed_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={urllib.parse.quote(ch_id.strip(), safe='')}"
        if not url_publica_segura(feed_url, verificar_dns=True):
            continue
        try:
            req = urllib.request.Request(feed_url, headers={"User-Agent": "LasCorrelativasTendencias/1.0"})  # noqa: S310
            with abrir_url_segura(req, timeout_s=12.0, verificar_dns=True, permitir_redirects=True) as resp:
                xml_txt = resp.read(2_000_000).decode("utf-8", errors="replace")
            for views, u, tit in sorted(_parsear_feed_youtube_sin_xxe(xml_txt), reverse=True)[:2]:
                if u not in vistos:
                    vistos.add(u)
                    candidatos_yt.append((views, u, tit))
                    web_refs.append({"url": u, "titulo": f"{tit} ({views} views)", "fuente": "YouTube_RSS"})
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError):
            continue

    if len(candidatos_yt) < max_videos_vistos + 1 and importlib.util.find_spec("ddgs") is not None:
        try:
            ddgs_mod = importlib.import_module("ddgs")
            ddgs_cls = getattr(ddgs_mod, "DDGS", None)
            if callable(ddgs_cls):
                for q in _QUERIES_TENDENCIAS_PLATAFORMA.get(plataforma, ()):
                    inst = ddgs_cls()
                    text_fn = getattr(inst, "text", None)
                    if not callable(text_fn):
                        continue
                    items_raw: object = text_fn(q, max_results=4)
                    if not isinstance(items_raw, list):
                        continue
                    for it in items_raw:
                        if not isinstance(it, dict):
                            continue
                        u_raw = str(it.get("href") or it.get("url") or "").strip()
                        m_yt = _YT_URL_RE.search(u_raw)
                        if m_yt is not None:
                            u_norm = f"https://www.youtube.com/watch?v={m_yt.group(1)}"
                            if u_norm not in vistos:
                                vistos.add(u_norm)
                                tit_d = str(it.get("title") or "")
                                candidatos_yt.append((0, u_norm, tit_d))
                                web_refs.append({"url": u_norm, "titulo": tit_d[:140], "fuente": "DDG"})
        except Exception as exc_d:
            print(f"   [Radar Tendencias DDG] {redactar_secretos(str(exc_d))[:100]}")

    if len(candidatos_yt) < max_videos_vistos:
        for views, u_yt, tit_yt in _buscar_tendencias_ytdlp_fallback(plataforma, limite=6):
            if u_yt not in vistos:
                vistos.add(u_yt)
                candidatos_yt.append((views, u_yt, tit_yt))
                web_refs.append({"url": u_yt, "titulo": f"{tit_yt[:120]} ({views} views)", "fuente": "yt-dlp"})

    candidatos_yt.sort(key=lambda x: x[0], reverse=True)
    videos_vistos: list[dict[str, object]] = []
    if importlib.util.find_spec("ia_comite") is not None:
        try:
            ia_mod = importlib.import_module("ia_comite")
            fn_vid = getattr(ia_mod, "analizar_video_multimotor", None)
            if callable(fn_vid):
                for views, yt_u, tit_yt in candidatos_yt[:max_videos_vistos]:
                    proxy = _descargar_proxy_ytdlp(yt_u, max_dur_s=(120 if plataforma == Plataforma.YOUTUBE_LONG else 75))
                    prompt_t = construir_prompt_fuente_cerrada(
                        (
                            f"Eres el Radar de Tendencias Audiovisuales de @lascorrelativasmurcianas para {plataforma.value.upper()}.\n"
                            "Haz ingeniería inversa REAL de este vídeo de referencia: ritmo, hook visual/sonoro, "
                            "subtítulos, encuadre y cómo adaptarlo con estética documental histórica de Murcia (sin neones)."
                        ),
                        [("META_REF", f"Título: {tit_yt} | Views: {views} | Plataforma destino: {plataforma.value}", 300)],
                        (
                            'SOLO JSON: {"hook_0_2s":"...","cortes_ritmo":"...","tipografia_subtitulos":"...",'
                            '"audio_y_sfx":"...","mecanismo_retencion":"...","adaptacion_murcia":"...",'
                            '"idea_modo_nuevo":"..."}'
                        ),
                    )
                    dg: object = fn_vid(
                        prompt_t,
                        mp4_bytes=proxy,
                        youtube_url="" if proxy else yt_u,
                        max_seg=75,
                        max_tokens=900,
                        tarea="auditar",
                        nivel_razonamiento="LOW",
                        claves_requeridas=("hook_0_2s", "mecanismo_retencion"),
                    )
                    if isinstance(dg, dict):
                        dg_limpio: dict[str, object] = {str(k): v for k, v in dg.items()}
                        dg_limpio["url_real"] = yt_u
                        dg_limpio["views"] = views
                        dg_limpio["verificado"] = "MP4_VISTO" if proxy else "URL_VISTA"
                        videos_vistos.append(dg_limpio)
        except Exception as exc:
            print(f"   [Radar Tendencias {plataforma.value}] {redactar_secretos(str(exc))[:120]}")

    resultado: dict[str, object] = {
        "generado_en": utc_now_iso(),
        "plataforma": plataforma.value,
        "videos_vistos": videos_vistos,
        "web_refs": web_refs[:8],
    }
    kv_set(conn, kv_key, json.dumps(resultado, ensure_ascii=False), namespace="tendencias")

    if sincronizar_sheets and videos_vistos:
        cli = cliente_sheets if cliente_sheets is not None else SheetsClienteSeguro.desde_entorno()
        if cli is not None:
            tab_t = f"Tendencias_{plataforma.value.upper()}"
            cab_t = [
                "ID_Tendencia", "Fecha_UTC", "Verificado", "URL_Fuente",
                "Hook_0_2s", "Cortes_Ritmo", "Tipografia_Subtitulos",
                "Audio_SFX", "Mecanismo_Retencion", "Adaptacion_Murcia", "Idea_Modo_Nuevo",
            ]
            filas_t: list[list[object]] = []
            for idx_t, v in enumerate(videos_vistos):
                filas_t.append(
                    [
                        f"TEND_{plataforma.value.upper()}_{int(time.time())}_{idx_t}",
                        resultado["generado_en"],
                        v.get("verificado", ""),
                        v.get("url_real", ""),
                        v.get("hook_0_2s", ""),
                        v.get("cortes_ritmo", ""),
                        v.get("tipografia_subtitulos", ""),
                        v.get("audio_y_sfx", ""),
                        v.get("mecanismo_retencion", ""),
                        v.get("adaptacion_murcia", ""),
                        v.get("idea_modo_nuevo", ""),
                    ]
                )
            try:
                cli.append_filas_seguras(tab_t, cab_t, filas_t)
            except Exception as exc_s:
                print(f"   [Tendencias Sheets {plataforma.value}] {redactar_secretos(str(exc_s))[:120]}")
    return resultado


def obtener_tendencias_cache(conn: sqlite3.Connection, plataforma: Plataforma) -> dict[str, object]:
    """Lee el último radar de tendencias guardado en SQLite para inyectarlo en guionistas."""
    raw = kv_get(conn, f"tendencias::{plataforma.value}", "")
    if not raw:
        return {}
    try:
        dec: object = json.loads(raw)
        return {str(k): v for k, v in dec.items()} if isinstance(dec, dict) else {}
    except json.JSONDecodeError:
        return {}