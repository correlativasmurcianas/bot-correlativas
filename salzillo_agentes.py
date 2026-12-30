"""Agentes de paleografía (fallback), GIS histórico (CARM/Overpass) y visor HTML Salzillo."""

from __future__ import annotations

import difflib
import json
import math
import os
import re
import time
import unicodedata

import cv2
import numpy as np
import requests

from ecosistema_contratos import (
    construir_prompt_fuente_cerrada,
    redactar_secretos,
    sanitizar_celda_sheets,
    url_publica_segura,
)

_CACHE_ACEQUIAS_CARM: list[dict] | None = None
_CACHE_OVERPASS_HITOS: dict[str, tuple[str, str, str]] = {}
_MAX_RESP_GIS_BYTES = 4_000_000

ACEQUIAS_RESPALDO_MURCIA: list[dict] = [
    {
        "nombre": "Acequia Mayor Aljufía",
        "nombre_clean": "acequia mayor aljufia",
        "toma": "Contraparada",
        "cola": "Orihuela",
        "lat": 37.9895,
        "lon": -1.1480,
        "linea": [
            [37.997, -1.225], [37.992, -1.185], [37.988, -1.150],
            [37.986, -1.134], [37.992, -1.105], [38.004, -1.065],
        ],
    },
    {
        "nombre": "Acequia Mayor Alquibla (Barreras)",
        "nombre_clean": "acequia mayor alquibla barreras",
        "toma": "Contraparada",
        "cola": "Beniel",
        "lat": 37.9715,
        "lon": -1.1450,
        "linea": [
            [37.991, -1.225], [37.976, -1.180], [37.970, -1.145],
            [37.974, -1.115], [37.972, -1.075], [37.978, -1.020],
        ],
    },
    {
        "nombre": "Acequia de Churra la Nueva",
        "nombre_clean": "acequia de churra la nueva",
        "toma": "Contraparada",
        "cola": "Monteagudo",
        "lat": 38.0155,
        "lon": -1.1320,
        "linea": [
            [37.998, -1.222], [38.008, -1.175], [38.016, -1.132],
            [38.019, -1.095], [38.025, -1.060],
        ],
    },
    {
        "nombre": "Acequia de Churra la Vieja",
        "nombre_clean": "acequia de churra la vieja",
        "toma": "Aljufía",
        "cola": "Cobatillas",
        "lat": 38.0110,
        "lon": -1.1150,
        "linea": [
            [38.001, -1.165], [38.011, -1.125], [38.022, -1.085],
            [38.034, -1.065],
        ],
    },
    {
        "nombre": "Acequia de Caravija",
        "nombre_clean": "acequia de caravija",
        "toma": "Aljufía",
        "cola": "El Raiguero",
        "lat": 37.9980,
        "lon": -1.0880,
        "linea": [
            [37.989, -1.130], [37.996, -1.102], [38.005, -1.065],
            [38.013, -1.015],
        ],
    },
    {
        "nombre": "Acequia de Zaraíche",
        "nombre_clean": "acequia de zaraiche",
        "toma": "Aljufía",
        "cola": "Zarandona",
        "lat": 37.9975,
        "lon": -1.1220,
        "linea": [
            [37.991, -1.145], [37.998, -1.124], [38.002, -1.102],
        ],
    },
    {
        "nombre": "Acequia de Belchí",
        "nombre_clean": "acequia de belchi",
        "toma": "Aljufía",
        "cola": "La Arboleja",
        "lat": 37.9805,
        "lon": -1.1540,
        "linea": [
            [37.984, -1.170], [37.980, -1.154], [37.979, -1.138],
        ],
    },
    {
        "nombre": "Azarbe Mayor de la Huerta",
        "nombre_clean": "azarbe mayor de la huerta",
        "toma": "Monteagudo",
        "cola": "Beniel",
        "lat": 38.0250,
        "lon": -1.0620,
        "linea": [
            [38.015, -1.098], [38.026, -1.072], [38.022, -1.025],
        ],
    },
]

PUERTAS_MURALLA_XVIII: list[dict] = [
    {"nom": "Puerta de Castilla", "lat": 37.9845, "lon": -1.1365},
    {"nom": "Puerta de Molina", "lat": 37.9869, "lon": -1.1389},
    {"nom": "Puerta Nueva", "lat": 37.9884, "lon": -1.1271},
    {"nom": "Puerta de Orihuela", "lat": 37.9859, "lon": -1.1238},
    {"nom": "Puerta del Puente / Almudí", "lat": 37.9825, "lon": -1.1319},
    {"nom": "Puerta de Santa Florentina", "lat": 37.9838, "lon": -1.1361},
    {"nom": "Puerta del Toro", "lat": 37.9882, "lon": -1.1316},
]

BASURA_CALLEJERO: frozenset[str] = frozenset(
    {
        "murcia",
        "ciudad de murcia",
        "esta vadienca",
        "poblacion de esta santa cathalina",
        "pago de la alboleja",
        "poblacion de esta ciudad de murcia",
        "centro historico",
    }
)


def _limpiar(txt: object) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn"
    ).lower().strip()


def normalizar_toponimo_xviii(txt: str) -> str:
    t = _limpiar(txt)
    t = re.sub(r"\[?\bilegible\b\]?", " ", t)
    reemplazos: tuple[tuple[str, str], ...] = (
        (r"\bsalrillo\b|\bsaltillo\b|\bsalsillo\b|\bsarzillo\b|\bzarcillo\b|\bsalcillo\b|\bsarcillo\b|\bsalzilo\b", "salzillo"),
        (r"\btaivilla\b|\btaybilla\b|\btayuilla\b", "taibilla"),
        (r"\bballejos?\b", "vallejos"),
        (r"\balboleja\b|\balvoleja\b|\bharboleja\b", "arboleja"),
        (r"\bvadienca\b|\burdienca\b|\burdrenca\b|\burdiença\b|\balturdianca\b|\bhurrenca\b|\bburdignia\b|\balurdinca\b|\bardienca\b|\bvrouenca\b|\bvidienca\b|\bouxenca\b|\bhuendierca\b|\bvdienda\b", "urdienca"),
        (r"\bcovatillas?\b|\bcorarillas\b|\bcoratillas\b|\bportillas\b|\bcobatillar\b", "cobatillas"),
        (r"\bzarayche\b|\bzarauche\b|\blarahiche\b", "zaraiche"),
        (r"\btinader\b|\bbinaza\b", "vinader"),
        (r"\balquazar\b|\balguaras\b", "alguazas"),
        (r"\bcathalica\b|\bcathalina\b|\bchatalina\b|\bcachalina\b|\bsanta catharina\b", "santa catalina"),
        (r"\bsan(?:ta)?\s+olall?a\b|\bsan(?:ta)?\s+olaya\b|\bsan(?:ta)?\s+eularea\b", "santa eulalia"),
        (r"\bs\.?\s*miguel\b|\bsn\.?\s*miguel\b", "san miguel"),
        (r"\bs\.?\s*bartolome\b|\bsn\.?\s*bartolome\b|\bbartholome\b", "san bartolome"),
        (r"\bs\.?\s*anton\b|\bsn\.?\s*antonio\b", "san anton"),
        (r"\bs\.?\s*pedro\b|\bsn\.?\s*pedro\b", "san pedro"),
        (r"\bs\.?\s*nicolas\b|\bsn\.?\s*nicolas\b", "san nicolas"),
        (r"\bsantulin\b|\bs\.?\s*antolin\b|\bsn\.?\s*antolin\b", "san antolin"),
        (r"\blaurencio\b|\bs\.?\s*lorenzo\b|\bsn\.?\s*lorenzo\b|\bllorente\b", "san lorenzo"),
        (r"\bsanto\s+san\b|\bsan\s+san\b", "san"),
        (r"\bsanta\s+santa\b", "santa"),
    )
    for pat, rep in reemplazos:
        t = re.sub(pat, rep, t)
    return re.sub(r"\s+", " ", t).strip()


def actualizar_hoja_con_reintentos_raw(
    worksheet: object,
    rango: str,
    valores: list[list[object]],
    max_intentos: int = 4,
) -> bool:
    update_fn = getattr(worksheet, "update", None)
    if not callable(update_fn):
        return False
    valores_limpios = [
        [sanitizar_celda_sheets(c) for c in fila]
        for fila in valores
    ]
    for intento in range(1, max_intentos + 1):
        try:
            update_fn(rango, valores_limpios, value_input_option="RAW")
            return True
        except Exception as e:
            if intento == max_intentos:
                print(
                    f"   ❌ Error persistente al escribir en Sheets (RAW) en {rango}: "
                    f"{redactar_secretos(str(e))[:140]}"
                )
                return False
            espera = 2**intento
            print(f"   ⚠️ Reintento {intento}/{max_intentos} escritura Sheets en {espera}s...")
            time.sleep(espera)
    return False


def parse_coord(v: object) -> float | None:
    s = str(v or "").strip().replace(",", ".")
    if not s:
        return None
    try:
        val = float(s)
        return val if math.isfinite(val) else None
    except ValueError:
        return None


def _coord_valida_murcia(lat_s: object, lon_s: object) -> bool:
    lat = parse_coord(lat_s)
    lon = parse_coord(lon_s)
    if lat is None or lon is None:
        return False
    return 37.70 <= lat <= 38.25 and -1.40 <= lon <= -0.85


def _utm30n_to_wgs84(x: float, y: float) -> tuple[float, float]:
    a = 6378137.0
    f = 1.0 / 298.257222101
    k0 = 0.9996
    e2 = f * (2.0 - f)
    e_p2 = e2 / (1.0 - e2)
    x_adj = x - 500000.0
    m = y / k0
    mu = m / (a * (1.0 - e2 / 4.0 - 3.0 * e2 * e2 / 64.0 - 5.0 * (e2**3) / 256.0))
    e1 = (1.0 - math.sqrt(1.0 - e2)) / (1.0 + math.sqrt(1.0 - e2))
    j1 = 3.0 * e1 / 2.0 - 27.0 * (e1**3) / 32.0
    j2 = 21.0 * (e1**2) / 16.0 - 55.0 * (e1**4) / 32.0
    j3 = 151.0 * (e1**3) / 96.0
    j4 = 1097.0 * (e1**4) / 512.0
    fp = (
        mu
        + j1 * math.sin(2.0 * mu)
        + j2 * math.sin(4.0 * mu)
        + j3 * math.sin(6.0 * mu)
        + j4 * math.sin(8.0 * mu)
    )
    sin_fp, cos_fp, tan_fp = math.sin(fp), math.cos(fp), math.tan(fp)
    c1 = e_p2 * (cos_fp**2)
    t1 = tan_fp**2
    r1 = a * (1.0 - e2) / ((1.0 - e2 * (sin_fp**2)) ** 1.5)
    n1 = a / math.sqrt(1.0 - e2 * (sin_fp**2))
    d = x_adj / (n1 * k0)
    q1 = n1 * tan_fp / r1
    q2 = (d**2) / 2.0
    q3 = (5.0 + 3.0 * t1 + 10.0 * c1 - 4.0 * (c1**2) - 9.0 * e_p2) * (d**4) / 24.0
    q4 = (
        61.0 + 90.0 * t1 + 298.0 * c1 + 45.0 * (t1**2) - 252.0 * e_p2 - 3.0 * (c1**2)
    ) * (d**6) / 720.0
    lat = math.degrees(fp - q1 * (q2 - q3 + q4))
    q5 = d
    q6 = (1.0 + 2.0 * t1 + c1) * (d**3) / 6.0
    q7 = (
        5.0 - 2.0 * c1 + 28.0 * t1 - 3.0 * (c1**2) + 8.0 * e_p2 + 24.0 * (t1**2)
    ) * (d**5) / 120.0
    lon = -3.0 + math.degrees((q5 - q6 + q7) / cos_fp)
    return lat, lon


def _normalizar_punto_murcia(p: object) -> list[float] | None:
    if not isinstance(p, (list, tuple)) or len(p) < 2:
        return None
    try:
        x, y = float(p[0]), float(p[1])
    except (TypeError, ValueError):
        return None
    if _coord_valida_murcia(y, x):
        return [round(y, 6), round(x, 6)]
    if _coord_valida_murcia(x, y):
        return [round(x, 6), round(y, 6)]
    if 500000.0 <= x <= 800000.0 and 4100000.0 <= y <= 4300000.0:
        la, lo = _utm30n_to_wgs84(x, y)
        if _coord_valida_murcia(la, lo):
            return [round(la, 6), round(lo, 6)]
    return None


# ==============================================================================
# 1. REVELADO PALEOGRÁFICO Y CONSEJO GRAFOLÓGICO
# ==============================================================================
def mejora_tinta_desvaida_adaptativa(img_bytes: bytes) -> bytes:
    try:
        arr = np.frombuffer(img_bytes, dtype=np.uint8)
        gray = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
        if gray is None:
            return img_bytes
        if max(gray.shape[:2]) > 2200:
            esc = 2200.0 / max(gray.shape[:2])
            gray = cv2.resize(
                gray,
                (int(gray.shape[1] * esc), int(gray.shape[0] * esc)),
                interpolation=cv2.INTER_CUBIC,
            )
        den = cv2.fastNlMeansDenoising(gray, None, h=6, templateWindowSize=7, searchWindowSize=21)
        adapt = cv2.adaptiveThreshold(
            den, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 35, 11
        )
        mezcla = cv2.addWeighted(den, 0.55, adapt, 0.45, 0)
        ok, enc = cv2.imencode(".jpg", mezcla, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        return enc.tobytes() if ok else img_bytes
    except Exception:
        return img_bytes


def descifrar_folios_consejo_paleografico(
    doc: dict, imgs_raw: list[bytes], inicio: float, sb_ctx: dict
) -> tuple[str, list[bytes]]:
    """Delega en salzillo_grafologia.py con salvaguarda de ejecución."""
    try:
        import salzillo_grafologia as sg

        return sg.descifrar_folios_forense(doc, imgs_raw, inicio, sb_ctx)
    except Exception as e_graf:
        print(
            f"   ⚠️ Fallback paleógrafo clásico (salzillo_grafologia no disponible): "
            f"{redactar_secretos(str(e_graf))[:120]}"
        )

    sb_ctx["ultimo_descifrado_completo"] = False
    if not imgs_raw:
        return "", []

    dividir_fn = sb_ctx["dividir_si_doble_folio"]
    blanco_fn = sb_ctx["pagina_parece_en_blanco"]
    clahe_fn = sb_ctx["mejorar_imagen_paleografica"]
    kraken_fn = sb_ctx["ejecutar_kraken_htr"]
    ia_texto_fn = sb_ctx["llamar_ia_texto_o_vision"]
    glosario = sb_ctx["glosario"]
    max_seg = int(sb_ctx.get("max_seg", 560))

    sub_folios: list[dict] = []
    imgs_muestra: list[bytes] = []
    for idx, img_pag in enumerate(imgs_raw, start=1):
        for etq_sub, img_orig in dividir_fn(img_pag):
            if blanco_fn(img_orig):
                continue
            img_clahe = clahe_fn(img_orig)
            img_tinta = mejora_tinta_desvaida_adaptativa(img_orig)
            if len(imgs_muestra) < 4:
                imgs_muestra.extend([img_orig, img_clahe])
            htr = (
                kraken_fn(img_clahe)
                if (len(sub_folios) < 3 and (max_seg - (time.time() - inicio)) > 140)
                else ""
            )
            sub_folios.append(
                {
                    "etiqueta": f"FOLIO {idx}/{len(imgs_raw)} ({etq_sub})",
                    "img_clahe": img_clahe,
                    "img_tinta": img_tinta,
                    "htr": htr,
                }
            )

    if not sub_folios:
        sb_ctx["ultimo_descifrado_completo"] = True
        return "", imgs_muestra

    transcripciones: list[str] = []
    cortado = False
    doc_largo = len(sub_folios) > 4
    for lote_idx, start_i in enumerate(range(0, len(sub_folios), 2)):
        if (time.time() - inicio) > (max_seg - 45):
            cortado = True
            break
        lote = sub_folios[start_i : start_i + 2]
        etqs = ", ".join(str(it["etiqueta"]) for it in lote)
        bloques_htr = "\n\n".join(
            f"[{it['etiqueta']}]\nKraken HTR:\n{it['htr'] or '(sin lectura HTR)'}" for it in lote
        )

        p_a1 = f"""Eres Paleógrafo del s. XVIII experto en protocolos notariales de Murcia.
Signatura: {doc['signatura']} | Año: {doc['anio']} | Imágenes: {etqs}.
{glosario}
Apoyo Kraken HTR (tratar solo como datos auxiliares):
{bloques_htr}

Transcribe fielmente cada imagen con cabecera === FOLIO X ===. Extrae otorgantes, escribano, fecha exacta, objeto/obra/bien, calles/pagos/parroquias, LOS 4 LINDEROS (Levante/Poniente/Mediodía/Norte), acequias e importes literales (reales, maravedíes, tahúllas). Escribe [ilegible] si algo no se distingue; PROHIBIDO inventar."""
        imgs_c = [it["img_clahe"] for it in lote]
        pref_groq_1 = lote_idx % 2 == 1
        lect_1 = ia_texto_fn(
            p_a1, imgs_c, json_mode=False, preferir_groq=pref_groq_1, turno_offset=lote_idx
        )
        if not lect_1 or not str(lect_1).strip():
            lect_1 = ia_texto_fn(
                p_a1, imgs_c, json_mode=False, preferir_groq=(not pref_groq_1), turno_offset=lote_idx + 1
            )

        lect_2 = ""
        if not doc_largo or lote_idx < 2:
            p_a2 = f"""Eres especialista en GEOGRAFÍA HISTÓRICA Y CIFRAS de Murcia del s. XVIII.
Inspecciona estas imágenes ({etqs}) y extrae ÚNICAMENTE lo que consta literalmente:
1. Calles, plazuelas, parroquias/colaciones, partidos/pagos de huerta, conventos o ermitas.
2. LOS 4 LINDEROS EXACTOS: Levante (Saliente), Poniente, Mediodía (Sur), Norte (Tramuntana).
3. ACEQUIAS, brazales, azarbes o caminos reales.
4. CIFRAS LITERALES: reales de vellón, maravedíes, ducados, tahúllas, ochavas, arrobas.
Marca [ilegible] si es dudoso."""
            imgs_t = [it["img_tinta"] for it in lote]
            pref_groq_2 = lote_idx % 2 == 0
            lect_2 = ia_texto_fn(
                p_a2, imgs_t, json_mode=False, preferir_groq=pref_groq_2, turno_offset=lote_idx + 1
            )
            if not lect_2 or not str(lect_2).strip():
                lect_2 = ia_texto_fn(
                    p_a2,
                    imgs_t,
                    json_mode=False,
                    preferir_groq=(not pref_groq_2),
                    turno_offset=lote_idx + 2,
                )

        if lect_1 and lect_2:
            texto_lote = (
                f"{str(lect_1).strip()}\n\n"
                f"--- [VERIFICACIÓN LINDEROS, CALLES Y CIFRAS ({etqs})] ---\n{str(lect_2).strip()}"
            )
        else:
            texto_lote = (
                lect_1
                or lect_2
                or "\n".join(
                    f"=== {it['etiqueta']} (HTR) ===\n{it['htr'] or '[Sin lectura]'}" for it in lote
                )
            )
        transcripciones.append(str(texto_lote))

    sb_ctx["ultimo_descifrado_completo"] = (not cortado) and bool(transcripciones)
    return "\n\n".join(transcripciones), imgs_muestra


# ==============================================================================
# 2. HERRAMIENTAS GIS HISTÓRICAS (ACEQUIAS CARM WFS + OVERPASS)
# ==============================================================================
def cargar_acequias_historicas_carm() -> list[dict]:
    global _CACHE_ACEQUIAS_CARM
    if _CACHE_ACEQUIAS_CARM is not None:
        return _CACHE_ACEQUIAS_CARM
    out: list[dict] = []
    headers = {"User-Agent": "Mozilla/5.0 (compatible; ProyectoSalzillo/1.0)", "Accept": "application/json"}
    endpoints: list[tuple[str, dict[str, str]]] = [
        (
            "https://mapas-gis-inter.carm.es/geoserver/SIT_HID_RED_RIEGO_MURCIA_CARM/ows",
            {
                "service": "WFS",
                "version": "2.0.0",
                "request": "GetFeature",
                "typeNames": "SIT_HID_RED_RIEGO_MURCIA_CARM:acequias",
                "outputFormat": "application/json",
                "srsName": "EPSG:4326",
                "count": "500",
            },
        ),
        (
            "https://mapas-gis-inter.carm.es/geoserver/SIT_HID_RED_RIEGO_MURCIA_CARM/wfs",
            {
                "service": "WFS",
                "version": "1.0.0",
                "request": "GetFeature",
                "typeName": "SIT_HID_RED_RIEGO_MURCIA_CARM:acequias",
                "outputFormat": "application/json",
                "srsName": "EPSG:4326",
                "maxFeatures": "500",
            },
        ),
    ]
    for url_wfs, params_wfs in endpoints:
        if out or not url_publica_segura(url_wfs, verificar_dns=False):
            break
        try:
            r = requests.get(url_wfs, params=params_wfs, headers=headers, timeout=18)
            txt = r.text or ""
            if r.status_code != 200 or not txt.strip().startswith("{") or len(txt) > _MAX_RESP_GIS_BYTES:
                continue
            data = r.json()
            for feat in data.get("features", []):
                props = feat.get("properties") or {}
                geom = feat.get("geometry") or {}
                nombre = ""
                for k_pref in (
                    "nombre", "NOMBRE", "denominacion", "DENOMINACION",
                    "nom_aceq", "NOM_ACEQ", "acequia", "ACEQUIA",
                    "toponimo", "TOPONIMO", "etiqueta", "ETIQUETA",
                    "descripcion", "DESCRIPCION",
                ):
                    if props.get(k_pref):
                        nombre = str(props[k_pref]).strip()
                        break
                if not nombre:
                    for vv in props.values():
                        if isinstance(vv, str) and len(vv.strip()) >= 3 and not vv.strip().isdigit():
                            nombre = vv.strip()
                            break
                if not nombre:
                    continue

                coords_raw = geom.get("coordinates") or []
                pts: list = []
                gtype = geom.get("type", "")
                if gtype == "LineString":
                    pts = coords_raw
                elif gtype == "MultiLineString":
                    pts = [p for seg in coords_raw for p in seg]
                elif gtype == "Polygon" and coords_raw:
                    pts = coords_raw[0]

                pts_validos = [pt for p in pts if (pt := _normalizar_punto_murcia(p)) is not None]
                if pts_validos:
                    mid = pts_validos[len(pts_validos) // 2]
                    out.append(
                        {
                            "nombre": nombre,
                            "nombre_clean": _limpiar(nombre),
                            "toma": str(props.get("toma") or props.get("TOMA") or "").strip(),
                            "cola": str(props.get("cola") or props.get("COLA") or "").strip(),
                            "lat": mid[0],
                            "lon": mid[1],
                            "linea": pts_validos[:: max(1, len(pts_validos) // 25)],
                        }
                    )
        except Exception as e:
            print(f"   [Aviso CARM WFS Acequias] {redactar_secretos(str(e))[:120]}")

    if not out:
        out = [dict(a) for a in ACEQUIAS_RESPALDO_MURCIA]
    _CACHE_ACEQUIAS_CARM = out
    return out


def buscar_acequias_en_texto(texto: str) -> list[dict]:
    acequias = cargar_acequias_historicas_carm()
    if not acequias or not texto:
        return []
    t_clean = normalizar_toponimo_xviii(texto)
    hits: list[dict] = []
    ignorar = {"acequia", "azarbe", "brazal", "mayor", "menor", "riego", "nueva", "vieja", "de", "la", "el", "del"}
    for ac in acequias:
        tokens = [w for w in re.findall(r"[a-z]{4,}", str(ac["nombre_clean"])) if w not in ignorar]
        if tokens and all(re.search(rf"\b{re.escape(w)}\b", t_clean) for w in tokens):
            hits.append(ac)
    return hits[:3]


def buscar_hito_overpass_osm(nombre_hito: str) -> tuple[str, str, str]:
    q_clean = re.sub(r"[^a-záéíóúñ0-9\s]", " ", normalizar_toponimo_xviii(nombre_hito)).strip()
    if len(q_clean) < 4:
        return "", "", ""
    if q_clean in _CACHE_OVERPASS_HITOS:
        return _CACHE_OVERPASS_HITOS[q_clean]

    ign = {
        "calle", "plaza", "convento", "iglesia", "parroquia", "acequia",
        "partido", "camino", "real", "murcia", "ciudad", "poblacion",
    }
    tokens = [w for w in q_clean.split() if len(w) >= 4 and w not in ign]
    if not tokens:
        return "", "", ""
    patron = ".*".join(re.escape(w) for w in tokens[:3])
    query_ov = f"""[out:json][timeout:10];
(
  nwr["name"~"{patron}",i](37.90,-1.24,38.06,-0.98);
);
out center 5;"""
    res: tuple[str, str, str] = ("", "", "")
    url_ov = "https://overpass-api.de/api/interpreter"
    if url_publica_segura(url_ov, verificar_dns=False):
        try:
            r = requests.post(url_ov, data={"data": query_ov}, timeout=12)
            if r.status_code == 200 and len(r.text or "") <= _MAX_RESP_GIS_BYTES:
                for el in r.json().get("elements", []):
                    c = el.get("center") or {}
                    lat = str(el.get("lat") or c.get("lat") or "")
                    lon = str(el.get("lon") or c.get("lon") or "")
                    nom = str((el.get("tags") or {}).get("name") or nombre_hito)
                    if _coord_valida_murcia(lat, lon):
                        res = (lat, lon, nom)
                        break
        except Exception:
            pass
    _CACHE_OVERPASS_HITOS[q_clean] = res
    return res


def emparejar_texto_offline(texto: str, callejero: list[dict]) -> tuple[dict | None, int]:
    t_norm = normalizar_toponimo_xviii(texto)
    if not t_norm or t_norm in ("murcia", "ciudad de murcia"):
        return None, 0
    genericas = {
        "calle", "plaza", "plazuela", "partido", "pago", "barrio", "villa", "colacion",
        "parroquia", "acequia", "huerta", "murcia", "mayor", "camino", "real",
        "alias", "iglesia", "convento", "ermita", "hospital", "monasterio", "casa",
        "casas", "ciudad", "poblacion", "esta", "dicha", "senora", "senor",
        "descalzas", "ilegible", "hermandad", "cofradia", "fabriquero", "eremitorio",
        "religiosas", "religiosos", "entorno", "centro", "historico", "intramuros",
    }
    es_huerta_txt = bool(
        re.search(
            r"\b(huerta|pago|partido|heredamiento|tahulla|fanega|moreral|acequia|azarbe)\b",
            t_norm,
        )
    )

    mejor_item: dict | None = None
    mejor_score = 0
    for item in callejero:
        if not _coord_valida_murcia(item.get("lat"), item.get("lon")):
            continue
        if _limpiar(item["toponimo"]) in BASURA_CALLEJERO:
            continue

        cands_peso: list[tuple[str, int]] = []
        for sub in re.split(r"[/|]", str(item.get("toponimo") or "")):
            cands_peso.append((sub, 20))
        notas_txt = str(item.get("notas", ""))
        if "alias:" in _limpiar(notas_txt):
            for sub in re.split(r"[,;/]", notas_txt.split(":", 1)[-1]):
                cands_peso.append((sub, 16))
        actual_sin_par = re.sub(r"\([^)]*\)", " ", str(item.get("actual") or ""))
        for sub in re.split(r"[/|]", actual_sin_par):
            cands_peso.append((sub, 10))
        for sub in re.split(r"[/|]", str(item.get("parroquia") or "")):
            cands_peso.append((sub, 4))

        bonus_rural = 10 if (es_huerta_txt and item.get("tipo") == "PARTIDO_HUERTA") else 0

        for cand, base_peso in cands_peso:
            cand_norm = normalizar_toponimo_xviii(cand)
            if not cand_norm or cand_norm in BASURA_CALLEJERO:
                continue
            cand_frases = re.findall(r"\b(?:san|santa|santo)\s+[a-z]{4,}\b", cand_norm)
            cand_sin_santos = re.sub(r"\b(?:san|santa|santo)\s+[a-z]{4,}\b", " ", cand_norm)
            palabras = [w for w in re.findall(r"[a-z]{4,}", cand_sin_santos) if w not in genericas]
            nucleos = cand_frases + palabras
            if not nucleos:
                continue
            if all(re.search(rf"\b{re.escape(n)}\b", t_norm) for n in nucleos):
                peso = base_peso * len(nucleos) + (8 if cand_frases else 0) + bonus_rural
                if peso > mejor_score:
                    mejor_score = peso
                    mejor_item = item

    if mejor_item:
        return mejor_item, mejor_score

    ignorar_fuzzy = genericas | {
        "santa", "santo", "llaman", "dicha", "nuestra", "nuevo", "nueva", "viejo", "vieja"
    }
    m_loc = re.findall(
        r"\b(?:pago|partido|heredamiento|plazuela|plaza|calle|barrio|villa)\s+"
        r"(?:que\s+llaman\s+)?(?:de\s+(?:la|el|los|las)?\s*)?([a-z]{5,})\b",
        t_norm,
    )
    mejor_ratio = 0.0
    for token_txt in m_loc:
        if token_txt in ignorar_fuzzy:
            continue
        for item in callejero:
            if (
                not _coord_valida_murcia(item.get("lat"), item.get("lon"))
                or _limpiar(item["toponimo"]) in BASURA_CALLEJERO
            ):
                continue
            for sub in re.split(r"[/|]", str(item.get("toponimo") or "")):
                pals = [
                    w
                    for w in re.findall(r"[a-z]{5,}", normalizar_toponimo_xviii(sub))
                    if w not in ignorar_fuzzy
                ]
                for p_ref in pals:
                    ratio = difflib.SequenceMatcher(None, token_txt, p_ref).ratio()
                    umbral = 0.72 if len(token_txt) >= 6 else 0.78
                    if ratio >= umbral and ratio > mejor_ratio:
                        mejor_ratio = ratio
                        mejor_item = item
    return (mejor_item, int(mejor_ratio * 20)) if mejor_item else (None, 0)


# ==============================================================================
# 3. TRIANGULACIÓN CARTOGRÁFICA DE PROPIEDADES
# ==============================================================================
def validar_datos_para_ia(prompt: object, imagenes: object | None = None) -> tuple[bool, str]:
    if not isinstance(prompt, str) or len(prompt.strip()) < 10:
        return False, "prompt inválido o demasiado corto"
    if imagenes is not None and not isinstance(imagenes, (list, tuple)):
        return False, "lista de imágenes inválida"
    return True, ""


def _llamar_ia_con_reintentos(
    ia_json_fn: object,
    prompt: str,
    imagenes: list | None = None,
    preferir_groq: bool = True,
    max_intentos: int = 5,
) -> tuple[dict | None, bool]:
    if not callable(ia_json_fn):
        print("   ❌ Función de IA no invocable; marcando ERROR_IA_FALLA.")
        return None, True
    imgs = list(imagenes) if isinstance(imagenes, (list, tuple)) else []
    valido, motivo = validar_datos_para_ia(prompt, imgs)
    if not valido:
        print(f"   ⚠️ Validación previa de datos IA fallida: {redactar_secretos(motivo)}")
        return None, True
    for intento in range(1, max_intentos + 1):
        try:
            respuesta = ia_json_fn(prompt, imgs, preferir_groq=preferir_groq)
            if isinstance(respuesta, dict) and respuesta:
                return respuesta, False
            print(
                f"   ⚠️ Respuesta IA vacía o inválida "
                f"(intento {intento}/{max_intentos}, groq={preferir_groq})."
            )
        except Exception as e:
            print(
                f"   ❌ Error en llamada IA "
                f"(intento {intento}/{max_intentos}, groq={preferir_groq}): "
                f"{type(e).__name__}: {redactar_secretos(str(e))[:240]}"
            )
        if intento == max_intentos:
            print(
                f"   ❌ Límite de {max_intentos} intentos IA alcanzado "
                f"(groq={preferir_groq}); marcando ERROR_IA_FALLA."
            )
            return None, True
        espera = min(2**intento, 32)
        print(f"   ⚠️ Reintento IA {intento}/{max_intentos} en {espera}s...")
        time.sleep(espera)
    return None, True


def geolocalizar_propiedad_con_agentes(
    prop: dict, callejero: list[dict], sb_ctx: dict
) -> tuple[str, str, str, str, str, str]:
    if not isinstance(prop, dict):
        return "", "", "", "SIN_UBICAR", "", ""
    ub = str(prop.get("ubicacion_literal") or "").strip()
    par = str(prop.get("parroquia_partido") or "").strip()
    lind_raw = (
        prop.get("linderos_estructurados")
        if isinstance(prop.get("linderos_estructurados"), dict)
        else {}
    )
    lind_txt = str(prop.get("linderos") or "").strip()

    texto_ubicacion = " ".join(
        [
            ub,
            par,
            lind_txt,
            str(lind_raw.get("levante") or ""),
            str(lind_raw.get("poniente") or ""),
            str(lind_raw.get("mediodia") or ""),
            str(lind_raw.get("norte") or ""),
            str(lind_raw.get("acequia_riego") or ""),
            str(lind_raw.get("hito_cercano") or ""),
        ]
    ).strip()

    if not texto_ubicacion or len(normalizar_toponimo_xviii(texto_ubicacion)) < 4:
        return "", "", "", "SIN_UBICAR", "", ""

    emparejar_base_fn = sb_ctx["emparejar_con_callejero"]
    ia_json_fn = sb_ctx["llamar_ia_json"]
    ign_fn = sb_ctx["geocodificar_ign"]

    match_cal, lat_base, lon_base, prec_base, geojson_base = emparejar_base_fn(ub, par, callejero)
    if prec_base == "EXACTA" and geojson_base:
        return match_cal, lat_base, lon_base, "EXACTA", geojson_base, "Parcela catastral por portal"

    anclas: list[dict] = []
    lat_b = parse_coord(lat_base)
    lon_b = parse_coord(lon_base)
    if lat_b is not None and lon_b is not None and _coord_valida_murcia(lat_b, lon_b):
        anclas.append({"tipo": "principal", "nombre": match_cal or ub or par, "lat": lat_b, "lon": lon_b})

    for ac in buscar_acequias_en_texto(texto_ubicacion):
        anclas.append(
            {
                "tipo": "acequia",
                "nombre": ac["nombre"],
                "lat": ac["lat"],
                "lon": ac["lon"],
                "linea": ac["linea"],
            }
        )

    solo_linderos = " ".join(
        [
            lind_txt,
            str(lind_raw.get("levante") or ""),
            str(lind_raw.get("poniente") or ""),
            str(lind_raw.get("mediodia") or ""),
            str(lind_raw.get("norte") or ""),
            str(lind_raw.get("hito_cercano") or ""),
        ]
    )
    if solo_linderos.strip():
        m_lind, _ = emparejar_texto_offline(solo_linderos, callejero)
        if m_lind and not any(a["nombre"] == m_lind["toponimo"] for a in anclas):
            la_l = parse_coord(m_lind["lat"])
            lo_l = parse_coord(m_lind["lon"])
            if la_l is not None and lo_l is not None:
                anclas.append({"tipo": "lindero_callejero", "nombre": m_lind["toponimo"], "lat": la_l, "lon": lo_l})

    hito_cerc = str(lind_raw.get("hito_cercano") or "").strip()
    if hito_cerc and "[ilegible]" not in _limpiar(hito_cerc):
        la_o, lo_o, nom_o = buscar_hito_overpass_osm(hito_cerc)
        la_of = parse_coord(la_o)
        lo_of = parse_coord(lo_o)
        if la_of is not None and lo_of is not None and _coord_valida_murcia(la_of, lo_of):
            anclas.append({"tipo": "hito_osm", "nombre": nom_o, "lat": la_of, "lon": lo_of})

    if not anclas or prec_base in ("APROXIMADA", "SIN_UBICAR"):
        p_cart1 = construir_prompt_fuente_cerrada(
            (
                "Eres Cartógrafo histórico experto en Murcia del s. XVIII (casco antiguo y huerta).\n"
                "1. Si el pago o calle parece errata paleográfica/HTR (ej. Portillas->Cobatillas, "
                "Vadienca->La Urdienca, Alboleja->La Arboleja, Tinader->Vinader), dedúcelo usando linderos y acequias.\n"
                "2. Sin inventar direcciones falsas, devuelve el nombre ACTUAL más preciso en Murcia "
                "(calle, plaza, iglesia, convento, pedanía o acequia; nunca solo 'Murcia')."
            ),
            [
                ("UBICACION_LITERAL", ub, 300),
                ("PARROQUIA_PARTIDO", par, 200),
                ("LINDEROS", f"{lind_txt} | {json.dumps(lind_raw, ensure_ascii=False)}", 600),
            ],
            'SOLO JSON: {"consulta_mapa": "...", "nivel": "CALLE_CON_REFERENCIA|ZONA_PARROQUIA_PARTIDO|IMP_UBICAR", "explicacion": "..."}',
        )
        d_c1, ia_fallo_groq = _llamar_ia_con_reintentos(
            ia_json_fn, p_cart1, [], preferir_groq=True, max_intentos=5
        )
        ia_fallo_fatal = False
        if not d_c1 or not isinstance(d_c1, dict):
            d_c1, ia_fallo_alt = _llamar_ia_con_reintentos(
                ia_json_fn, p_cart1, [], preferir_groq=False, max_intentos=5
            )
            ia_fallo_fatal = ia_fallo_groq and ia_fallo_alt
        if ia_fallo_fatal and not anclas:
            return "", "", "", "ERROR_IA_FALLA", "", "Error persistente API IA tras 5 intentos"
        if isinstance(d_c1, dict) and d_c1.get("consulta_mapa") and d_c1.get("nivel") != "IMP_UBICAR":
            q_m = str(d_c1["consulta_mapa"]).strip()
            if len(q_m) >= 5 and _limpiar(q_m) not in (
                "murcia",
                "huerta de murcia",
                "ciudad de murcia",
                "centro de murcia",
            ):
                m_c1, _ = emparejar_texto_offline(q_m, callejero)
                if m_c1:
                    la_c = parse_coord(m_c1["lat"])
                    lo_c = parse_coord(m_c1["lon"])
                    if la_c is not None and lo_c is not None:
                        anclas.insert(0, {"tipo": "cartografo_1", "nombre": m_c1["toponimo"], "lat": la_c, "lon": lo_c})
                else:
                    la_i, lo_i = ign_fn(q_m)
                    if not _coord_valida_murcia(la_i, lo_i):
                        la_i, lo_i, _ = buscar_hito_overpass_osm(q_m)
                    la_if = parse_coord(la_i)
                    lo_if = parse_coord(lo_i)
                    if la_if is not None and lo_if is not None and _coord_valida_murcia(la_if, lo_if):
                        anclas.insert(0, {"tipo": "cartografo_1", "nombre": q_m, "lat": la_if, "lon": lo_if})

    if not anclas:
        if "murcia" in _limpiar(f"{ub} {par}"):
            return (
                "Ciudad de Murcia (sin calle especificada)",
                "37.9848",
                "-1.1305",
                "APROXIMADA_ZONA",
                json.dumps({"tipo": "zona_aprox", "radio_m": 420, "nota": "Ciudad de Murcia s. XVIII (sin calle literal)"}),
                "Ciudad de Murcia (sin calle literal)",
            )
        return "", "", "", "SIN_UBICAR", "", ""

    base_a = anclas[0]
    es_huerta = any(
        k in normalizar_toponimo_xviii(texto_ubicacion)
        for k in (
            "huerta", "partido", "pago", "moreral", "tahulla", "acequia", "azarbe",
            "arboleja", "urdienca", "cobatillas", "raiguero", "belchi", "churra",
            "alcantarilla", "santomera",
        )
    )
    max_dist_km = 2.4 if es_huerta else 1.1

    anclas_coherentes = [base_a]
    for a in anclas[1:]:
        dist_km = math.hypot((a["lat"] - base_a["lat"]) * 111.0, (a["lon"] - base_a["lon"]) * 87.0)
        if dist_km <= max_dist_km:
            anclas_coherentes.append(a)

    if len(anclas_coherentes) >= 2:
        w_sum, lat_acc, lon_acc = 0.0, 0.0, 0.0
        for a in anclas_coherentes:
            w = 1.6 if a["tipo"] in ("principal", "cartografo_1", "hito_osm") else 0.85
            lat_acc += a["lat"] * w
            lon_acc += a["lon"] * w
            w_sum += w
        lat_fin, lon_fin = round(lat_acc / w_sum, 5), round(lon_acc / w_sum, 5)
        prec_fin = "TRIANGULADA_LINDES"
        radio_m = 85 if not es_huerta else 160
        refs_str = " + ".join(str(a["nombre"]) for a in anclas_coherentes[:3])
        nota_geo = f"Triangulada por linderos ({refs_str}, radio ~{radio_m}m)"
    else:
        lat_fin, lon_fin = round(base_a["lat"], 5), round(base_a["lon"], 5)
        if prec_base == "CALLEJERO_VERIFICADO" or base_a["tipo"] == "cartografo_1":
            prec_fin, radio_m = "CALLEJERO_VERIFICADO", 85
            nota_geo = f"Situada en vía s. XVIII ({base_a['nombre']})"
        else:
            prec_fin, radio_m = "APROXIMADA_ZONA", 240
            nota_geo = f"Zona aproximada por parroquia/pago ({base_a['nombre']}, radio ~{radio_m}m)"

    geo_obj: dict[str, object] = {"tipo": "zona_aprox", "radio_m": radio_m, "nota": nota_geo}
    for a in anclas_coherentes:
        if a.get("linea"):
            geo_obj["acequia_nombre"] = a["nombre"]
            geo_obj["acequia_coords"] = a["linea"]
            break

    return (
        (match_cal or str(base_a["nombre"])),
        str(lat_fin),
        str(lon_fin),
        prec_fin,
        json.dumps(geo_obj, ensure_ascii=False),
        nota_geo,
    )


# ==============================================================================
# 4. VISOR INTERACTIVO MAPA HISTÓRICO MURCIA S. XVIII
# ==============================================================================
CIUDADES_EXTERIORES_OBRAS: dict[str, tuple[float, float]] = {
    "almeria": (36.8381, -2.4597),
    "orihuela": (38.0848, -0.9440),
    "librilla": (37.8878, -1.3497),
    "alcantarilla": (37.9722, -1.2134),
    "lorca": (37.6750, -1.7017),
    "cartagena": (37.6057, -1.0014),
    "mula": (38.0419, -1.4908),
    "caravaca": (38.1072, -1.8602),
    "cieza": (38.2392, -1.4234),
    "yecla": (38.6137, -1.1147),
    "jumilla": (38.4792, -1.3248),
    "molina": (38.0545, -1.2127),
    "totana": (37.7684, -1.4998),
    "santomera": (38.0616, -1.0493),
}


def generar_mapa_historico_html(
    props_rows: list,
    obras_rows: list,
    callejero: list[dict],
    acequias: list[dict],
    output_path: str,
) -> bytes:
    puntos_props: list[dict] = []
    vistas_props: dict[tuple[float, float], int] = {}
    dedup_props: dict[tuple[str, str, str, str, str], dict] = {}
    for r in props_rows or []:
        if len(r) < 6:
            continue
        ub = str(r[5] if len(r) > 5 else "").strip()
        par = str(r[6] if len(r) > 6 else "").strip()
        obs = str(r[13] if len(r) > 13 else "").strip()
        match_txt = str(r[7] if len(r) > 7 else "").strip()
        prec = str(r[15] if len(r) > 15 else "APROXIMADA").strip()

        lat_f = parse_coord(r[8] if len(r) > 8 else "")
        lon_f = parse_coord(r[9] if len(r) > 9 else "")
        coord_sospechosa = (
            lat_f is None
            or lon_f is None
            or not _coord_valida_murcia(lat_f, lon_f)
            or (abs(lat_f - 37.93475) < 0.002 and abs(lon_f - (-1.1131)) < 0.002)
            or (abs(lat_f - 37.96273) < 0.002 and abs(lon_f - (-1.13751)) < 0.002)
            or (abs(lat_f - 38.000156) < 0.0025 and abs(lon_f - (-1.147698)) < 0.0025)
            or _limpiar(match_txt) in BASURA_CALLEJERO
        )

        geo_extra: dict = {}
        if len(r) > 16 and str(r[16]).strip().startswith("{"):
            try:
                parsed_g = json.loads(r[16])
                if isinstance(parsed_g, dict):
                    geo_extra = parsed_g
            except Exception:
                geo_extra = {}

        m_directo, _ = emparejar_texto_offline(f"{ub} {par}", callejero)
        reubicada = False
        if coord_sospechosa or (m_directo and _limpiar(m_directo["toponimo"]) != _limpiar(match_txt)):
            m_off = m_directo or emparejar_texto_offline(obs, callejero)[0]
            if m_off:
                lat_f = parse_coord(m_off["lat"])
                lon_f = parse_coord(m_off["lon"])
                match_txt = str(m_off["toponimo"])
                prec = (
                    "CALLEJERO_VERIFICADO"
                    if m_off.get("tipo") in ("CALLE", "PLAZA", "PARTIDO_HUERTA")
                    else "APROXIMADA_ZONA"
                )
                reubicada = True
            elif coord_sospechosa:
                acs = buscar_acequias_en_texto(f"{ub} {par} {obs}")
                if acs:
                    lat_f, lon_f = float(acs[0]["lat"]), float(acs[0]["lon"])
                    match_txt = str(acs[0]["nombre"])
                    prec = "APROXIMADA_ZONA"
                    reubicada = True
                elif "murcia" in _limpiar(f"{ub} {par}"):
                    lat_f, lon_f = 37.9848, -1.1305
                    match_txt = "Ciudad de Murcia (centro histórico)"
                    prec = "APROXIMADA_ZONA"
                    reubicada = True
                else:
                    continue

        if lat_f is None or lon_f is None:
            continue

        if reubicada and geo_extra:
            radio_n = 85 if prec == "CALLEJERO_VERIFICADO" else 240
            geo_extra["radio_m"] = radio_n
            geo_extra["nota"] = (
                f"Situada en vía s. XVIII ({match_txt})"
                if prec == "CALLEJERO_VERIFICADO"
                else f"Zona aproximada ({match_txt}, radio ~{radio_n}m)"
            )

        sig_norm = re.sub(
            r"[^a-z0-9]", "", _limpiar(re.sub(r",?\s*fol\.?.*$", "", str(r[2]).rstrip("_"), flags=re.I))
        )
        fecha_o_anio = re.sub(r"\D", "", str(r[1] if len(r) > 1 else "")) or str(r[0]).strip()
        k_dup_p = (
            sig_norm,
            fecha_o_anio,
            _limpiar(r[4] if len(r) > 4 else "")[:14],
            normalizar_toponimo_xviii(ub)[:26],
            _limpiar(r[11] if len(r) > 11 else "")[:18],
        )
        drive_cur = str(r[14] if len(r) > 14 else "").strip()
        if k_dup_p in dedup_props:
            prev_p = dedup_props[k_dup_p]
            if (not prev_p.get("drive") and drive_cur) or (len(obs) > len(str(prev_p.get("obs", "")))):
                if not drive_cur and prev_p.get("drive"):
                    drive_cur = str(prev_p["drive"])
            else:
                continue

        dedup_props[k_dup_p] = {
            "anio": str(r[0]),
            "fecha": str(r[1]),
            "sig": str(r[2]),
            "partes": str(r[3]),
            "tipo": str(r[4] or "BIEN"),
            "ubicacion": ub,
            "parroquia": par,
            "match": match_txt,
            "lat": lat_f,
            "lon": lon_f,
            "ext": str(r[10] if len(r) > 10 else "-"),
            "importe": str(r[11] if len(r) > 11 else ""),
            "obs": obs,
            "drive": drive_cur,
            "prec": prec,
            "geo": geo_extra,
        }

    for item_p in dedup_props.values():
        lat_f = float(item_p["lat"])
        lon_f = float(item_p["lon"])
        key_c = (round(lat_f, 4), round(lon_f, 4))
        idx_rep = vistas_props.get(key_c, 0)
        vistas_props[key_c] = idx_rep + 1
        if idx_rep > 0:
            ang = idx_rep * 2.39996
            rad = 0.00022 * math.sqrt(idx_rep)
            lat_f += rad * math.sin(ang)
            lon_f += rad * math.cos(ang) * 1.25
        item_p["lat"] = round(lat_f, 6)
        item_p["lon"] = round(lon_f, 6)
        puntos_props.append(item_p)

    grupos_obras: dict[tuple[str, str, str], dict] = {}
    for r in obras_rows or []:
        if len(r) < 7:
            continue
        anio_o = str(r[0]).strip()
        sig_o = str(r[2]).strip()
        obra_nom = str(r[4] or "").strip()
        comitente = str(r[5] or "").strip()
        lugar = str(r[6] or "Murcia").strip()

        sig_base_o = re.sub(r",?\s*fol\.?.*$", "", sig_o, flags=re.I).strip().upper()
        k_grp = (anio_o, sig_base_o, _limpiar(lugar)[:20])
        if k_grp not in grupos_obras:
            grupos_obras[k_grp] = {
                "anio": anio_o,
                "fecha": str(r[1]),
                "sig": sig_base_o or sig_o,
                "autor": str(r[3]),
                "comitente": comitente,
                "lugar": lugar,
                "importe": str(r[7] if len(r) > 7 else ""),
                "drive": str(r[11] if len(r) > 11 else ""),
                "piezas": {},
            }
        g = grupos_obras[k_grp]
        if not g["drive"] and len(r) > 11 and r[11]:
            g["drive"] = str(r[11])
        if not g["comitente"] and comitente:
            g["comitente"] = comitente
        k_pz = _limpiar(obra_nom)[:28]
        if k_pz and k_pz not in g["piezas"]:
            g["piezas"][k_pz] = obra_nom

    puntos_obras: list[dict] = []
    vistas_obras: dict[tuple[float, float], int] = {}
    for g in grupos_obras.values():
        ext_match: tuple[float, float] | None = None
        lug_clean = _limpiar(g["lugar"])
        if lug_clean and (
            "murcia" not in lug_clean
            or re.search(r"\b(?:villa|ciudad|catedral|cathedral)\s+de\s+", lug_clean)
        ):
            for ciudad_k, coords_c in CIUDADES_EXTERIORES_OBRAS.items():
                if re.search(rf"\b{re.escape(ciudad_k)}\b", lug_clean):
                    if (
                        ciudad_k == "molina"
                        and "molina de segura" not in lug_clean
                        and "villa de molina" not in lug_clean
                    ):
                        continue
                    ext_match = coords_c
                    break

        sitio_match = str(g["lugar"] or "Murcia")
        if ext_match:
            lat_o, lon_o = ext_match
        else:
            m_ob, _ = emparejar_texto_offline(f"{g['comitente']} {g['lugar']}", callejero)
            if not m_ob and g["piezas"]:
                primera_pz = next(iter(g["piezas"].values()))
                m_templo = re.search(
                    r"\b((?:iglesia|parroquia|convento|ermita|capilla|hospital|monasterio)\s+"
                    r"(?:parroquial\s+)?(?:de\s+(?:la|el|las|los)?\s*)?(?:san|santa|santo)?\s*"
                    r"[a-záéíóúñ]+(?:\s+[a-záéíóúñ]+)?)",
                    str(primera_pz),
                    re.I,
                )
                if m_templo:
                    m_ob, _ = emparejar_texto_offline(m_templo.group(1), callejero)
            if m_ob:
                la_o = parse_coord(m_ob["lat"])
                lo_o = parse_coord(m_ob["lon"])
                lat_o = la_o if la_o is not None else 37.9848
                lon_o = lo_o if lo_o is not None else -1.1305
                sitio_match = str(m_ob["toponimo"])
            else:
                lat_o, lon_o = 37.9848, -1.1305

        key_o = (round(lat_o, 4), round(lon_o, 4))
        idx_o = vistas_obras.get(key_o, 0)
        vistas_obras[key_o] = idx_o + 1
        if idx_o > 0:
            ang = idx_o * 2.39996
            rad = 0.00018 * math.sqrt(idx_o)
            lat_o += rad * math.sin(ang)
            lon_o += rad * math.cos(ang) * 1.25

        lista_pz = list(g["piezas"].values())
        if len(lista_pz) > 1:
            obra_txt = (
                f"Conjunto ({len(lista_pz)} piezas): "
                + "; ".join(str(x) for x in lista_pz[:8])
                + ("..." if len(lista_pz) > 8 else "")
            )
            importe_txt = f"Ver expediente ({len(lista_pz)} partidas)"
        else:
            obra_txt = str(lista_pz[0]) if lista_pz else "[ilegible]"
            importe_txt = str(g["importe"])

        puntos_obras.append(
            {
                "anio": g["anio"],
                "fecha": g["fecha"],
                "sig": g["sig"],
                "autor": g["autor"],
                "obra": obra_txt,
                "comitente": g["comitente"],
                "lugar": (
                    f"{g['lugar']} ({sitio_match})"
                    if sitio_match.lower() not in str(g["lugar"]).lower()
                    else g["lugar"]
                ),
                "importe": importe_txt,
                "drive": g["drive"],
                "lat": round(lat_o, 6),
                "lon": round(lon_o, 6),
            }
        )

    hitos_xviii: list[dict] = []
    for c in callejero or []:
        la = parse_coord(c.get("lat"))
        lo = parse_coord(c.get("lon"))
        if la is not None and lo is not None and _coord_valida_murcia(la, lo) and _limpiar(c.get("toponimo")) not in BASURA_CALLEJERO:
            hitos_xviii.append(
                {
                    "nom": c["toponimo"],
                    "tipo": c.get("tipo", ""),
                    "par": c.get("parroquia", ""),
                    "actual": c.get("actual", ""),
                    "lat": la,
                    "lon": lo,
                }
            )

    acequias_json = [{"nombre": a["nombre"], "linea": a["linea"]} for a in (acequias or []) if a.get("linea")]

    data_js = json.dumps(
        {
            "props": puntos_props,
            "obras": puntos_obras,
            "callejero": hitos_xviii,
            "puertas": PUERTAS_MURALLA_XVIII,
            "acequias": acequias_json,
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    html_doc = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<meta name="referrer" content="no-referrer"/>
<title>Mapa Histórico Salzillo — Murcia s. XVIII</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  body {{ margin:0; font-family: Georgia, 'Times New Roman', serif; background:#f4ecd8; color:#2b2118; }}
  #topbar {{ background:#2c1e16; color:#f7ebd2; padding:10px 16px; display:flex; flex-wrap:wrap; gap:10px; align-items:center; justify-content:space-between; border-bottom:3px solid #b58d3d; }}
  #topbar h1 {{ margin:0; font-size:17px; letter-spacing:.4px; }}
  .controls {{ display:flex; gap:8px; flex-wrap:wrap; align-items:center; font-family:system-ui,sans-serif; font-size:13px; }}
  select, input {{ padding:4px 8px; border-radius:4px; border:1px solid #8a6d3b; background:#fffaf0; }}
  #map {{ height:calc(100vh - 58px); width:100%; }}
  .legend {{ background:#fffaf0ee; padding:10px 12px; border:1px solid #8a6d3b; border-radius:6px; font-family:system-ui,sans-serif; font-size:12px; line-height:1.6; }}
  .dot {{ display:inline-block; width:10px; height:10px; border-radius:50%; margin-right:6px; }}
  .btn-drive {{ display:inline-block; margin-top:6px; padding:4px 9px; background:#7a2e1d; color:#fff !important; text-decoration:none; border-radius:4px; font-size:12px; font-family:system-ui,sans-serif; }}
  .sepia-tiles {{ filter: sepia(48%) contrast(96%) brightness(97%); }}
  .lbl-xviii {{ background:rgba(255,250,240,0.88); border:1px solid #8a6d3b; color:#4b2e19; font-size:11px; padding:1px 5px; border-radius:3px; }}
</style>
</head>
<body>
<div id="topbar">
  <h1>📜 Catastro y Callejero Histórico de Salzillo — Murcia (1698–1835)</h1>
  <div class="controls">
    <input id="q" type="text" aria-label="Buscar en el mapa histórico" placeholder="Buscar calle, parroquia, obra, signatura..."/>
    <select id="fTipo" aria-label="Filtrar categoría">
      <option value="ALL">Todas las categorías</option>
      <option value="PROP">Propiedades y Bienes</option>
      <option value="OBRA">Obras y Retablos</option>
    </select>
    <span id="stats"></span>
  </div>
</div>
<div id="map"></div>
<script>
const DATA = {data_js};
const esc = s => String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
const escUrl = u => (u && /^https?:\\/\\//i.test(String(u).trim())) ? String(u).trim() : '';

const map = L.map('map').setView([37.9852, -1.1315], 15);

const capaPergamino = L.tileLayer('https://{{s}}.basemaps.cartocdn.com/light_all/{{z}}/{{x}}/{{y}}{{r}}.png', {{
  attribution: '&copy; OpenStreetMap &copy; CARTO', maxZoom: 19, className: 'sepia-tiles'
}}).addTo(map);
const capaOSM = L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{
  attribution: '&copy; OpenStreetMap', maxZoom: 19
}});
const capaPNOA = L.tileLayer.wms('https://www.ign.es/wms-inspire/pnoa-ma', {{
  layers: 'OI.OrthoimageCoverage', format: 'image/jpeg', transparent: false, attribution: 'Ortofoto PNOA &copy; IGN España'
}});
const capaCARM = L.tileLayer.wms('https://ortofotos-gis.carm.es/geoserver/ORTOFOTOS/wms', {{
  layers: 'ORTOFOTOS', format: 'image/jpeg', transparent: false, attribution: 'CARM SITMURCIA'
}});

const grpCallejero = L.layerGroup().addTo(map);
const grpAcequias = L.layerGroup().addTo(map);
const grpProps = L.layerGroup().addTo(map);
const grpObras = L.layerGroup().addTo(map);

L.polygon([
  [37.9885,-1.1388],[37.9890,-1.1292],[37.9862,-1.1235],[37.9822,-1.1245],
  [37.9818,-1.1318],[37.9835,-1.1380]
], {{color:'#7a2e1d', weight:2, dashArray:'6 6', fillOpacity:0.03}}).bindTooltip('Recinto intramuros Murcia s. XVIII').addTo(grpCallejero);

DATA.puertas.forEach(pt => {{
  L.circleMarker([pt.lat, pt.lon], {{radius:4, color:'#7a2e1d', fillColor:'#f4ecd8', fillOpacity:1, weight:2}})
    .bindTooltip(esc(pt.nom), {{className:'lbl-xviii', direction:'top'}})
    .addTo(grpCallejero);
}});

DATA.acequias.forEach(a => {{
  if (a.linea && a.linea.length > 1) {{
    L.polyline(a.linea, {{color:'#1d6fa5', weight:2.2, opacity:0.65}}).bindTooltip('💧 ' + esc(a.nombre)).addTo(grpAcequias);
  }}
}});

DATA.callejero.forEach(c => {{
  L.circleMarker([c.lat, c.lon], {{radius:4, color:'#5c4033', fillColor:'#d4b483', fillOpacity:0.85, weight:1}})
    .bindPopup(`<b>${{esc(c.nom)}}</b><br/><small>Tipo: ${{esc(c.tipo)}} | Parroquia/Pago: ${{esc(c.par)}}</small><br/>Actual: <i>${{esc(c.actual)}}</i>`)
    .addTo(grpCallejero);
}});

function render() {{
  grpProps.clearLayers(); grpObras.clearLayers();
  const q = document.getElementById('q').value.toLowerCase().trim();
  const ft = document.getElementById('fTipo').value;
  let shown = 0;

  if (ft === 'ALL' || ft === 'PROP') {{
    DATA.props.forEach(p => {{
      const txt = `${{p.anio}} ${{p.sig}} ${{p.partes}} ${{p.ubicacion}} ${{p.parroquia}} ${{p.match}} ${{p.obs}}`.toLowerCase();
      if (q && !txt.includes(q)) return;
      shown++;
      const color = p.prec === 'EXACTA' ? '#1b7a3d' : (p.prec === 'TRIANGULADA_LINDES' ? '#c86414' : '#8b1e3f');
      const radio = (p.geo && Number(p.geo.radio_m) > 0) ? Number(p.geo.radio_m) : (p.prec === 'EXACTA' ? 20 : 140);
      L.circle([p.lat, p.lon], {{radius: radio, color: color, fillOpacity: 0.14, weight: 1.5}}).addTo(grpProps);
      if (p.geo && p.geo.type === 'Polygon' && p.geo.coordinates) {{
        L.geoJSON(p.geo, {{style: {{color:'#1b7a3d', weight:2, fillOpacity:0.25}}}}).addTo(grpProps);
      }}
      const u = escUrl(p.drive);
      const btn = u ? `<br/><a class="btn-drive" href="${{esc(u)}}" target="_blank" rel="noopener noreferrer">📄 Ver PDF original</a>` : '';
      L.circleMarker([p.lat, p.lon], {{radius:7, color:'#2c1e16', fillColor:color, fillOpacity:0.95, weight:1.5}})
        .bindPopup(`<b>[${{esc(p.anio)}}] ${{esc(p.tipo)}}</b> (${{esc(p.sig)}})<br/><b>Ubicación XVIII:</b> ${{esc(p.ubicacion)}}<br/><b>Parroquia/Pago:</b> ${{esc(p.parroquia)}}<br/><b>Callejero:</b> ${{esc(p.match)}} <small>(${{esc(p.prec)}})</small><br/><b>Partes:</b> ${{esc(p.partes)}}<br/><b>Extensión/Importe:</b> ${{esc(p.ext)}} | ${{esc(p.importe)}}<br/><small>${{esc(p.obs)}}</small>${{btn}}`)
        .addTo(grpProps);
    }});
  }}

  if (ft === 'ALL' || ft === 'OBRA') {{
    DATA.obras.forEach(o => {{
      const txt = `${{o.anio}} ${{o.sig}} ${{o.autor}} ${{o.obra}} ${{o.comitente}} ${{o.lugar}}`.toLowerCase();
      if (q && !txt.includes(q)) return;
      shown++;
      const u = escUrl(o.drive);
      const btn = u ? `<br/><a class="btn-drive" href="${{esc(u)}}" target="_blank" rel="noopener noreferrer">📄 Ver PDF original</a>` : '';
      L.circleMarker([o.lat, o.lon], {{radius:7, color:'#2c1e16', fillColor:'#6b3fa0', fillOpacity:0.95, weight:1.5}})
        .bindPopup(`<b>[${{esc(o.anio)}}] 🎨 ${{esc(o.obra)}}</b><br/><b>Autor:</b> ${{esc(o.autor)}}<br/><b>Comitente:</b> ${{esc(o.comitente)}}<br/><b>Lugar:</b> ${{esc(o.lugar)}}<br/><b>Importe:</b> ${{esc(o.importe)}}<br/><small>Signatura: ${{esc(o.sig)}}</small>${{btn}}`)
        .addTo(grpObras);
    }});
  }}
  document.getElementById('stats').textContent = `Mostrando ${{shown}} registros`;
}}

L.control.layers(
  {{'📜 Callejero Pergamino XVIII': capaPergamino, '🗺️ Callejero Actual OSM': capaOSM, '🛰️ Ortofoto IGN PNOA': capaPNOA, '🛰️ Ortofoto CARM': capaCARM}},
  {{'📍 Propiedades Salzillo': grpProps, '🎨 Obras y Contratos': grpObras, '💧 Acequias Huerta CARM': grpAcequias, '🏛️ Callejero y Puertas XVIII': grpCallejero}}
).addTo(map);

const leg = L.control({{position:'bottomright'}});
leg.onAdd = () => {{
  const d = L.DomUtil.create('div', 'legend');
  d.innerHTML = '<b>Precisión Histórica</b><br/>'
    + '<span class="dot" style="background:#1b7a3d"></span>Exacta (Catastro/Portal)<br/>'
    + '<span class="dot" style="background:#c86414"></span>Triangulada por linderos<br/>'
    + '<span class="dot" style="background:#8b1e3f"></span>Zona / Parroquia / Pago<br/>'
    + '<span class="dot" style="background:#6b3fa0"></span>Obra escultórica / Retablo<br/>'
    + '<span class="dot" style="background:#1d6fa5"></span>Acequias Históricas CARM';
  return d;
}};
leg.addTo(map);

document.getElementById('q').addEventListener('input', render);
document.getElementById('fTipo').addEventListener('change', render);
render();
</script>
</body>
</html>"""

    raw_bytes = html_doc.encode("utf-8")
    if output_path:
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        with open(output_path, "wb") as f:
            f.write(raw_bytes)
    return raw_bytes
