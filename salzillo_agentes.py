import re
import time
import json
import math
import unicodedata
import numpy as np
import cv2
import requests

_CACHE_ACEQUIAS_CARM = None
_CACHE_OVERPASS_HITOS = {}

# Respaldo curado de acequias y azarbes reales de la Huerta de Murcia (por si falla temporalmente el WFS CARM)
ACEQUIAS_RESPALDO_XVIII = [
    {"nombre": "Acequia Mayor Aljufía", "lat": 37.9895, "lon": -1.1480, "linea": [[37.9830, -1.2150], [37.9875, -1.1750], [37.9895, -1.1480], [37.9872, -1.1320], [37.9910, -1.1100]]},
    {"nombre": "Acequia Mayor Alquibla (Barreras)", "lat": 37.9755, "lon": -1.1450, "linea": [[37.9790, -1.2150], [37.9755, -1.1750], [37.9755, -1.1450], [37.9735, -1.1250], [37.9700, -1.0950]]},
    {"nombre": "Acequia de Churra la Nueva", "lat": 38.0185, "lon": -1.1380, "linea": [[37.9920, -1.1700], [38.0120, -1.1500], [38.0185, -1.1380], [38.0250, -1.1100]]},
    {"nombre": "Acequia de Churra la Vieja", "lat": 38.0080, "lon": -1.1290, "linea": [[37.9950, -1.1520], [38.0080, -1.1290], [38.0130, -1.1020]]},
    {"nombre": "Acequia de Zaraíche", "lat": 37.9985, "lon": -1.1220, "linea": [[37.9900, -1.1380], [37.9985, -1.1220], [38.0040, -1.1050]]},
    {"nombre": "Acequia de Caravija", "lat": 37.9875, "lon": -1.1150, "linea": [[37.9860, -1.1300], [37.9875, -1.1150], [37.9920, -1.0950]]},
    {"nombre": "Acequia de Beniscornia", "lat": 37.9845, "lon": -1.1570, "linea": [[37.9840, -1.1700], [37.9845, -1.1570], [37.9835, -1.1450]]},
    {"nombre": "Acequia de Belchí", "lat": 37.9805, "lon": -1.1540, "linea": [[37.9810, -1.1640], [37.9805, -1.1540], [37.9795, -1.1450]]},
    {"nombre": "Azarbe Mayor del Norte", "lat": 38.0220, "lon": -1.0880, "linea": [[38.0080, -1.1180], [38.0220, -1.0880], [38.0340, -1.0620]]},
    {"nombre": "Azarbe de Monteagudo", "lat": 38.0145, "lon": -1.0950, "linea": [[38.0040, -1.1100], [38.0145, -1.0950], [38.0260, -1.0750]]},
    {"nombre": "Acequia de Benetúcer", "lat": 37.9740, "lon": -1.0920, "linea": [[37.9770, -1.1100], [37.9740, -1.0920], [37.9710, -1.0740]]},
    {"nombre": "Acequia de Casteliche", "lat": 37.9885, "lon": -1.1020, "linea": [[37.9865, -1.1150], [37.9885, -1.1020], [37.9915, -1.0850]]},
]


def _limpiar(txt: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn").lower().strip()


def _coord_valida_murcia(lat_s, lon_s) -> bool:
    try:
        lat, lon = float(lat_s), float(lon_s)
        return 37.70 <= lat <= 38.25 and -1.40 <= lon <= -0.85
    except Exception:
        return False


def _utm30n_a_wgs84(easting: float, northing: float) -> tuple[float, float]:
    """Convierte coordenadas ETRS89 / UTM Huso 30N (metros) a (lat, lon) WGS84 sin dependencias externas."""
    a = 6378137.0
    e2 = 0.00669438002290
    k0 = 0.9996
    x = easting - 500000.0
    y = northing
    m = y / k0
    mu = m / (a * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    j1 = 3 * e1 / 2 - 27 * e1 ** 3 / 32
    j2 = 21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32
    j3 = 151 * e1 ** 3 / 96
    j4 = 1097 * e1 ** 4 / 512
    fp = mu + j1 * math.sin(2 * mu) + j2 * math.sin(4 * mu) + j3 * math.sin(6 * mu) + j4 * math.sin(8 * mu)
    ep2 = e2 / (1 - e2)
    c1 = ep2 * math.cos(fp) ** 2
    t1 = math.tan(fp) ** 2
    r1 = a * (1 - e2) / ((1 - e2 * math.sin(fp) ** 2) ** 1.5)
    n1 = a / math.sqrt(1 - e2 * math.sin(fp) ** 2)
    d = x / (n1 * k0)
    lat = fp - (n1 * math.tan(fp) / r1) * (
        d ** 2 / 2
        - (5 + 3 * t1 + 10 * c1 - 4 * c1 ** 2 - 9 * ep2) * d ** 4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1 ** 2 - 252 * ep2 - 3 * c1 ** 2) * d ** 6 / 720
    )
    lon = math.radians(-3.0) + (
        d - (1 + 2 * t1 + c1) * d ** 3 / 6
        + (5 - 2 * c1 + 28 * t1 - 3 * c1 ** 2 + 8 * ep2 + 24 * t1 ** 2) * d ** 5 / 120
    ) / math.cos(fp)
    return round(math.degrees(lat), 6), round(math.degrees(lon), 6)


def _normalizar_punto_wgs84(p0: float, p1: float) -> list[float] | None:
    if _coord_valida_murcia(p1, p0):
        return [round(float(p1), 6), round(float(p0), 6)]
    if _coord_valida_murcia(p0, p1):
        return [round(float(p0), 6), round(float(p1), 6)]
    if 550000 <= p0 <= 750000 and 4150000 <= p1 <= 4280000:
        la, lo = _utm30n_a_wgs84(float(p0), float(p1))
        if _coord_valida_murcia(la, lo):
            return [la, lo]
    if 550000 <= p1 <= 750000 and 4150000 <= p0 <= 4280000:
        la, lo = _utm30n_a_wgs84(float(p1), float(p0))
        if _coord_valida_murcia(la, lo):
            return [la, lo]
    return None


# ==============================================================================
# 1. REVELADO PALEOGRÁFICO DUAL + CONSEJO DE AGENTES OPTIMIZADO
# ==============================================================================
def mejora_tinta_desvaida_adaptativa(img_bytes: bytes) -> bytes:
    """Segundo revelado complementario al CLAHE para tinta tenue o papel manchado del s. XVIII."""
    try:
        arr = np.frombuffer(img_bytes, dtype=np.uint8)
        gray = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
        if gray is None:
            return img_bytes
        if max(gray.shape[:2]) > 2000:
            esc = 2000.0 / max(gray.shape[:2])
            gray = cv2.resize(gray, (int(gray.shape[1] * esc), int(gray.shape[0] * esc)), interpolation=cv2.INTER_CUBIC)
        den = cv2.fastNlMeansDenoising(gray, None, h=6, templateWindowSize=7, searchWindowSize=21)
        adapt = cv2.adaptiveThreshold(den, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 35, 11)
        mezcla = cv2.addWeighted(den, 0.55, adapt, 0.45, 0)
        ok, enc = cv2.imencode(".jpg", mezcla, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
        return enc.tobytes() if ok else img_bytes
    except Exception:
        return img_bytes


def descifrar_folios_consejo_paleografico(doc: dict, imgs_raw: list[bytes], inicio: float, sb_ctx: dict) -> tuple[str, list[bytes]]:
    """
    Lee en lotes de 2 sub-folios:
    - Agente 1 (Visión principal CLAHE): Transcripción integral + apoyo HTR.
    - Agente 2 (Visión especialista tinta adaptativa): Solo si el lote es denso/tiene dudas, extrae 4 linderos, acequias y cifras.
    - Agente 3 (Conciliador TEXTO puro): Fusiona en 1 segundo usando Groq/NVIDIA sin gastar cuota de visión.
    """
    if not imgs_raw:
        return "", []

    dividir_fn = sb_ctx["dividir_si_doble_folio"]
    blanco_fn = sb_ctx["pagina_parece_en_blanco"]
    clahe_fn = sb_ctx["mejorar_imagen_paleografica"]
    kraken_fn = sb_ctx["ejecutar_kraken_htr"]
    ia_texto_fn = sb_ctx["llamar_ia_texto_o_vision"]
    glosario = sb_ctx["glosario"]
    max_seg = sb_ctx.get("max_seg", 650)

    sub_folios, imgs_muestra = [], []
    for idx, img_pag in enumerate(imgs_raw, start=1):
        for etq_sub, img_orig in dividir_fn(img_pag):
            if blanco_fn(img_orig):
                print(f"   -> Folio {idx}/{len(imgs_raw)} ({etq_sub}): en blanco, omitido.")
                continue
            img_clahe = clahe_fn(img_orig)
            img_tinta = mejora_tinta_desvaida_adaptativa(img_orig)
            if len(imgs_muestra) < 4:
                imgs_muestra.extend([img_orig, img_clahe])
            # Limitar Kraken en CPU a los primeros 6 sub-folios para no agotar tiempo
            htr = kraken_fn(img_clahe) if len(sub_folios) < 6 and (time.time() - inicio) < (max_seg - 180) else ""
            sub_folios.append({
                "etiqueta": f"FOLIO {idx}/{len(imgs_raw)} ({etq_sub})",
                "img_clahe": img_clahe,
                "img_tinta": img_tinta,
                "htr": htr,
            })

    if not sub_folios:
        return "", imgs_muestra

    transcripciones = []
    for start_i in range(0, len(sub_folios), 2):
        if (time.time() - inicio) > (max_seg - 80):
            print("   ⏱️ Límite de tiempo cercano; cerrando folios ya descifrados.")
            break
        lote = sub_folios[start_i:start_i + 2]
        etqs = ", ".join(it["etiqueta"] for it in lote)
        bloques_htr = "\n\n".join(f"[{it['etiqueta']}]\nHTR:\n{it['htr'] or '(sin lectura HTR)'}" for it in lote)

        # AGENTE 1: Transcripción paleográfica integral (revelado CLAHE)
        p_a1 = f"""Eres el Agente Paleógrafo 1 (lectura integral manuscritos s. XVIII Murcia).
Signatura: {doc['signatura']} | Año: {doc['anio']} | Imágenes: {etqs}.
{glosario}
Apoyo HTR:
{bloques_htr}

Transcribe fielmente en orden cada imagen con cabecera === FOLIO X ===. Lee otorgantes, escribanos, fechas exactas, bienes/casas/morerales, obras escultóricas, calles/pagos/acequias, 4 linderos y precios (reales, maravedíes, ducados, tahúllas). Usa [ilegible] si no se distingue; PROHIBIDO inventar."""
        lect_1 = ia_texto_fn(p_a1, [it["img_clahe"] for it in lote], json_mode=False, preferir_groq=False)

        # AGENTE 2: Verificación visual independiente sobre revelado de tinta desvaída (solo linderos, topónimos y cifras)
        lect_2 = ""
        if (time.time() - inicio) < (max_seg - 100):
            p_a2 = f"""Eres el Agente Paleógrafo 2 (geografía histórica y cifras s. XVIII Murcia).
Inspecciona {etqs} ({doc['signatura']}) y extrae ÚNICAMENTE si los ves literalmente:
1. Calles, plazuelas, colaciones/parroquias, pagos/partidos de huerta, conventos, iglesias.
2. LOS 4 LINDEROS: Levante (Saliente), Poniente, Mediodía (Sur), Norte (Tramuntana).
3. ACEQUIAS, brazales, azarbes o caminos reales citados.
4. CIFRAS EXACTAS: reales de vellón, maravedíes, ducados, tahúllas, ochavas, arrobas de seda/hoja, fechas.
Marca [ilegible] si no está claro."""
            lect_2 = ia_texto_fn(p_a2, [it["img_tinta"] for it in lote], json_mode=False, preferir_groq=True)

        # AGENTE 3: Conciliador filológico (TEXTO PURO -> rápido y sin gastar visión)
        if lect_1 and lect_2:
            p_conc = f"""Eres el Agente 3 Conciliador Filológico del s. XVIII.
Fusiona estas dos lecturas de {etqs} ({doc['signatura']}, {doc['anio']}):
--- LECTURA 1 (INTEGRAL) ---
{lect_1[:5500]}
--- LECTURA 2 (TOPONIMIA, LINDEROS Y CIFRAS) ---
{lect_2[:3000]}

REGLAS: 1) Conserva la transcripción completa de la Lectura 1 corrigiendo o completando topónimos, linderos, acequias y cifras con la Lectura 2.
2) Si discrepan en un número o nombre propio, indica [dudoso: A / B].
3) Añade al final: [LINDEROS_FOLIO: Levante=... | Poniente=... | Mediodía=... | Norte=... | Acequia=...]."""
            conc = ia_texto_fn(p_conc, [], json_mode=False, preferir_groq=True)
            texto_lote = conc or (lect_1 + "\n\n[APORTE PALEÓGRAFO 2]\n" + lect_2)
        else:
            texto_lote = lect_1 or lect_2 or "\n".join(f"=== {it['etiqueta']} (HTR) ===\n{it['htr'] or '[Sin lectura]'}" for it in lote)

        transcripciones.append(texto_lote)
        print(f"   -> Consejo Paleógrafos [{etqs}] completado ({len(texto_lote)} chars).")

    return "\n\n".join(transcripciones), imgs_muestra


# ==============================================================================
# 2. HERRAMIENTAS GIS HISTÓRICAS (ACEQUIAS CARM WFS + OVERPASS OSM MURCIA)
# ==============================================================================
def cargar_acequias_historicas_carm() -> list[dict]:
    """Descarga el trazado oficial de Acequias/Azarbes CARM con detección automática de eje/CRS y respaldo."""
    global _CACHE_ACEQUIAS_CARM
    if _CACHE_ACEQUIAS_CARM is not None:
        return _CACHE_ACEQUIAS_CARM
    out = []
    urls_wfs = [
        ("https://mapas-gis-inter.carm.es/geoserver/SIT_HID_RED_RIEGO_MURCIA_CARM/ows", "2.0.0"),
        ("https://mapas-gis-inter.carm.es/geoserver/SIT_HID_RED_RIEGO_MURCIA_CARM/wfs", "1.1.0"),
    ]
    for url_wfs, ver in urls_wfs:
        if out:
            break
        try:
            params = {
                "service": "WFS", "version": ver, "request": "GetFeature",
                "outputFormat": "application/json", "srsName": "EPSG:4326",
            }
            if ver == "2.0.0":
                params["typeNames"] = "SIT_HID_RED_RIEGO_MURCIA_CARM:acequias"
                params["count"] = "500"
            else:
                params["typeName"] = "SIT_HID_RED_RIEGO_MURCIA_CARM:acequias"
                params["maxFeatures"] = "500"

            r = requests.get(url_wfs, params=params, timeout=16)
            if r.status_code == 200 and "json" in (r.headers.get("content-type") or "").lower():
                feats = r.json().get("features", [])
                for feat in feats:
                    props = feat.get("properties") or {}
                    geom = feat.get("geometry") or {}
                    nombre = ""
                    for k_cand in ("nombre", "NOMBRE", "denominacion", "DENOMINACION", "DENOMINACI", "nom_aceq", "NOM_ACEQ", "acequia", "ACEQUIA", "texto", "TEXTO", "name"):
                        if props.get(k_cand):
                            nombre = str(props[k_cand]).strip()
                            break
                    if not nombre:
                        for v in props.values():
                            if isinstance(v, str) and len(v.strip()) >= 4 and not v.strip().isdigit():
                                nombre = v.strip()
                                break
                    toma = str(props.get("toma") or props.get("TOMA") or "").strip()
                    cola = str(props.get("cola") or props.get("COLA") or "").strip()
                    coords_raw = geom.get("coordinates") or []
                    pts = []
                    gtype = geom.get("type", "")
                    if gtype == "LineString":
                        pts = coords_raw
                    elif gtype == "MultiLineString" and coords_raw:
                        pts = [p for seg in coords_raw for p in seg]
                    elif gtype == "Point" and len(coords_raw) >= 2:
                        pts = [coords_raw]

                    pts_validos = []
                    for p in pts:
                        if isinstance(p, (list, tuple)) and len(p) >= 2:
                            norm = _normalizar_punto_wgs84(float(p[0]), float(p[1]))
                            if norm:
                                pts_validos.append(norm)

                    if nombre and pts_validos:
                        mid = pts_validos[len(pts_validos) // 2]
                        paso = max(1, len(pts_validos) // 24)
                        out.append({
                            "nombre": nombre, "nombre_clean": _limpiar(nombre),
                            "toma": toma, "cola": cola,
                            "lat": mid[0], "lon": mid[1],
                            "linea": pts_validos[::paso],
                        })
        except Exception as e:
            print(f"   [Aviso CARM WFS Acequias {ver}] {e}")

    if not out:
        for ac in ACEQUIAS_RESPALDO_XVIII:
            out.append({
                "nombre": ac["nombre"], "nombre_clean": _limpiar(ac["nombre"]),
                "toma": "", "cola": "",
                "lat": ac["lat"], "lon": ac["lon"],
                "linea": ac["linea"],
            })
        print(f"   ✓ Red de Acequias cargada con respaldo histórico ({len(out)} acequias principales).")
    else:
        print(f"   ✓ Red histórica de Acequias CARM cargada: {len(out)} acequias/azarbes reales.")

    _CACHE_ACEQUIAS_CARM = out
    return out


def buscar_acequias_en_texto(texto: str) -> list[dict]:
    acequias = cargar_acequias_historicas_carm()
    if not acequias or not texto:
        return []
    t_clean = _limpiar(texto)
    hits = []
    vistas = set()
    for ac in acequias:
        tokens = [w for w in re.findall(r"[a-z]{4,}", ac["nombre_clean"]) if w not in {"acequia", "azarbe", "brazal", "mayor", "menor", "riego", "nueva", "vieja", "murcia"}]
        if tokens and all(re.search(rf"\b{re.escape(w)}\b", t_clean) for w in tokens):
            if ac["nombre_clean"] not in vistas:
                vistas.add(ac["nombre_clean"])
                hits.append(ac)
    return hits[:3]


def buscar_hito_overpass_osm(nombre_hito: str) -> tuple[str, str, str]:
    """Busca iglesias, conventos, calles y acequias reales en Murcia priorizando proximidad al casco histórico."""
    q_clean = re.sub(r"[^a-záéíóúñ0-9\s]", " ", _limpiar(nombre_hito)).strip()
    if len(q_clean) < 4:
        return "", "", ""
    if q_clean in _CACHE_OVERPASS_HITOS:
        return _CACHE_OVERPASS_HITOS[q_clean]

    tokens = [w for w in q_clean.split() if len(w) >= 4 and w not in {"calle", "plaza", "plazuela", "convento", "iglesia", "parroquia", "acequia", "partido", "camino", "real", "murcia", "ermita"}]
    if not tokens:
        return "", "", ""
    patron = ".*".join(re.escape(w) for w in tokens[:3])
    query_ov = f"""[out:json][timeout:10];
(
  nwr["name"~"{patron}",i](37.93,-1.22,38.05,-1.02);
);
out center 12;"""
    res = ("", "", "")
    try:
        r = requests.post("https://overpass-api.de/api/interpreter", data={"data": query_ov}, timeout=12)
        if r.status_code == 200:
            mejor_sc, mejor_res = -1e9, None
            for el in r.json().get("elements", []):
                c = el.get("center") or {}
                lat = str(el.get("lat") or c.get("lat") or "")
                lon = str(el.get("lon") or c.get("lon") or "")
                if not _coord_valida_murcia(lat, lon):
                    continue
                tags = el.get("tags") or {}
                nom = str(tags.get("name") or nombre_hito)
                # Priorizar hitos históricos / calles / templos / acequias cerca del centro histórico de Murcia
                dist_centro = math.hypot(float(lat) - 37.9850, float(lon) + 1.1310)
                bonus = 0.0
                if tags.get("amenity") == "place_of_worship" or tags.get("historic") or tags.get("highway") or tags.get("waterway"):
                    bonus += 0.04
                sc = bonus - dist_centro
                if sc > mejor_sc:
                    mejor_sc, mejor_res = sc, (lat, lon, nom)
            if mejor_res:
                res = mejor_res
    except Exception:
        pass
    _CACHE_OVERPASS_HITOS[q_clean] = res
    return res


# ==============================================================================
# 3. CONSEJO CARTÓGRAFOS DE LINDES (TRIANGULACIÓN HISTÓRICA)
# ==============================================================================
def geolocalizar_propiedad_con_agentes(prop: dict, callejero: list[dict], sb_ctx: dict) -> tuple[str, str, str, str, str, str]:
    ub = str(prop.get("ubicacion_literal") or "").strip()
    par = str(prop.get("parroquia_partido") or "").strip()
    lind_raw = prop.get("linderos_estructurados") if isinstance(prop.get("linderos_estructurados"), dict) else {}
    lind_txt = str(prop.get("linderos") or "").strip()

    texto_ubicacion = " ".join([
        ub, par, lind_txt,
        str(lind_raw.get("levante") or ""), str(lind_raw.get("poniente") or ""),
        str(lind_raw.get("mediodia") or ""), str(lind_raw.get("norte") or ""),
        str(lind_raw.get("acequia_riego") or ""), str(lind_raw.get("hito_cercano") or ""),
    ]).strip()

    if not texto_ubicacion or len(_limpiar(texto_ubicacion)) < 4:
        return "", "", "", "SIN_UBICAR", "", ""

    emparejar_base_fn = sb_ctx["emparejar_con_callejero"]
    ia_json_fn = sb_ctx["llamar_ia_json"]
    ign_fn = sb_ctx["geocodificar_ign"]

    match_cal, lat_base, lon_base, prec_base, geojson_base = emparejar_base_fn(ub, par, callejero)
    if prec_base == "EXACTA" and geojson_base:
        return match_cal, lat_base, lon_base, "EXACTA", geojson_base, "Parcela catastral por portal"

    anclas = []
    if _coord_valida_murcia(lat_base, lon_base):
        anclas.append({"tipo": "principal", "nombre": match_cal or ub or par, "lat": float(lat_base), "lon": float(lon_base)})

    for ac in buscar_acequias_en_texto(texto_ubicacion):
        anclas.append({"tipo": "acequia", "nombre": ac["nombre"], "lat": ac["lat"], "lon": ac["lon"], "linea": ac["linea"]})

    solo_linderos = _limpiar(" ".join([
        lind_txt, str(lind_raw.get("levante") or ""), str(lind_raw.get("poniente") or ""),
        str(lind_raw.get("mediodia") or ""), str(lind_raw.get("norte") or ""), str(lind_raw.get("hito_cercano") or ""),
    ]))
    if solo_linderos:
        for item in callejero:
            pal_t = [w for w in re.findall(r"[a-z]{4,}", _limpiar(item["toponimo"])) if w not in {"calle", "plaza", "partido", "pago", "barrio", "murcia"}]
            if pal_t and all(re.search(rf"\b{re.escape(w)}\b", solo_linderos) for w in pal_t[:2]):
                if _coord_valida_murcia(item["lat"], item["lon"]) and not any(a["nombre"] == item["toponimo"] for a in anclas):
                    anclas.append({"tipo": "lindero_callejero", "nombre": item["toponimo"], "lat": float(item["lat"]), "lon": float(item["lon"])})

    hito_cerc = str(lind_raw.get("hito_cercano") or "").strip()
    if hito_cerc and "[ilegible]" not in _limpiar(hito_cerc):
        la_o, lo_o, nom_o = buscar_hito_overpass_osm(hito_cerc)
        if _coord_valida_murcia(la_o, lo_o):
            anclas.append({"tipo": "hito_osm", "nombre": nom_o, "lat": float(la_o), "lon": float(lo_o)})

    # Si no hubo ancla en callejero ni acequias, pedir equivalente moderno al Agente Cartógrafo (TEXTO)
    if not anclas:
        p_cart1 = f"""Eres el Agente Cartógrafo experto en Murcia del s. XVIII (urbano y huerta).
De un protocolo notarial tenemos esta ubicación y linderos:
- Ubicación literal: {ub}
- Parroquia / Partido: {par}
- Linderos: {lind_txt} | {json.dumps(lind_raw, ensure_ascii=False)}

Sin inventar, indica el topónimo o calle equivalente actual en Murcia para situarlo en un mapa.
Devuelve SOLO JSON: {{"consulta_mapa": "...", "nivel": "CALLE_CON_REFERENCIA|ZONA_PARROQUIA_PARTIDO|IMP_UBICAR", "explicacion": "..."}}"""
        d_c1 = ia_json_fn(p_cart1, [], preferir_groq=True)
        if d_c1 and d_c1.get("consulta_mapa") and d_c1.get("nivel") != "IMP_UBICAR":
            q_m = str(d_c1["consulta_mapa"]).strip()
            la_i, lo_i = ign_fn(q_m)
            if not _coord_valida_murcia(la_i, lo_i):
                la_i, lo_i, _ = buscar_hito_overpass_osm(q_m)
            if _coord_valida_murcia(la_i, lo_i):
                anclas.append({"tipo": "cartografo_1", "nombre": q_m, "lat": float(la_i), "lon": float(lo_i)})

    if not anclas:
        return "", "", "", "SIN_UBICAR", "", ""

    base_a = anclas[0]
    es_huerta = any(k in _limpiar(texto_ubicacion) for k in ("huerta", "partido", "pago", "moreral", "tahulla", "acequia", "azarbe"))
    max_dist_km = 2.6 if es_huerta else 1.1

    anclas_coherentes = [base_a]
    for a in anclas[1:]:
        dist_km = math.hypot((a["lat"] - base_a["lat"]) * 111.0, (a["lon"] - base_a["lon"]) * 87.0)
        if dist_km <= max_dist_km:
            anclas_coherentes.append(a)

    if len(anclas_coherentes) >= 2:
        w_sum, lat_acc, lon_acc = 0.0, 0.0, 0.0
        for a in anclas_coherentes:
            w = 1.6 if a["tipo"] in ("principal", "hito_osm") else 0.85
            lat_acc += a["lat"] * w
            lon_acc += a["lon"] * w
            w_sum += w
        lat_fin, lon_fin = round(lat_acc / w_sum, 5), round(lon_acc / w_sum, 5)
        prec_fin = "TRIANGULADA_LINDES"
        radio_m = 85 if not es_huerta else 160
        refs_str = " + ".join(a["nombre"] for a in anclas_coherentes[:3])
        nota_geo = f"Triangulada por linderos ({refs_str}, radio ~{radio_m}m)"
    else:
        lat_fin, lon_fin = round(base_a["lat"], 5), round(base_a["lon"], 5)
        if prec_base == "CALLEJERO_VERIFICADO":
            prec_fin, radio_m = "CALLEJERO_VERIFICADO", 85
            nota_geo = f"Situada en vía s. XVIII ({base_a['nombre']})"
        else:
            prec_fin, radio_m = "APROXIMADA_ZONA", 230
            nota_geo = f"Zona aproximada por parroquia/pago ({base_a['nombre']}, radio ~{radio_m}m)"

    geo_obj = {"tipo": "zona_aprox", "radio_m": radio_m, "nota": nota_geo}
    for a in anclas_coherentes:
        if a.get("linea"):
            geo_obj["acequia_nombre"] = a["nombre"]
            geo_obj["acequia_coords"] = a["linea"]
            break

    return (match_cal or base_a["nombre"]), str(lat_fin), str(lon_fin), prec_fin, json.dumps(geo_obj, ensure_ascii=False), nota_geo