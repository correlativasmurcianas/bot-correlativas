import re
import json
import math
import unicodedata
import xml.etree.ElementTree as ET
import numpy as np
import cv2
import requests

_CACHE_ACEQUIAS_CARM = None
_CACHE_OVERPASS_HITOS = {}


def _limpiar(txt: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn").lower().strip()


def _coord_valida_murcia(lat_s, lon_s) -> bool:
    try:
        lat, lon = float(lat_s), float(lon_s)
        return 37.70 <= lat <= 38.25 and -1.40 <= lon <= -0.85
    except Exception:
        return False


# ==============================================================================
# 1. REVELADO PALEOGRÁFICO DUAL + CONSEJO DE 3 AGENTES PALEÓGRAFOS
# ==============================================================================
def mejora_tinta_desvaida_adaptativa(img_bytes: bytes) -> bytes:
    """Segundo revelado complementario al CLAHE para tinta tenue o papel manchado del s. XVIII."""
    try:
        arr = np.frombuffer(img_bytes, dtype=np.uint8)
        gray = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
        if gray is None:
            return img_bytes
        if max(gray.shape[:2]) > 2100:
            esc = 2100.0 / max(gray.shape[:2])
            gray = cv2.resize(gray, (int(gray.shape[1] * esc), int(gray.shape[0] * esc)), interpolation=cv2.INTER_CUBIC)
        den = cv2.fastNlMeansDenoising(gray, None, h=7, templateWindowSize=7, searchWindowSize=21)
        adapt = cv2.adaptiveThreshold(den, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 35, 11)
        mezcla = cv2.addWeighted(den, 0.55, adapt, 0.45, 0)
        ok, enc = cv2.imencode(".jpg", mezcla, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        return enc.tobytes() if ok else img_bytes
    except Exception:
        return img_bytes


def descifrar_folios_consejo_paleografico(doc: dict, imgs_raw: list[bytes], inicio: float, sb_ctx: dict) -> tuple[str, list[bytes]]:
    """
    Lee en lotes de 2 sub-folios a alta resolución (2050px) usando 3 agentes:
    - Agente 1 (Visión A): Transcripción integral.
    - Agente 2 (Visión B independiente): Especialista en 4 linderos, acequias y cifras.
    - Agente 3 (Conciliador s. XVIII): Fusiona A + B + Kraken HTR marcando [dudoso] si discrepan.
    """
    if not imgs_raw:
        return "", []

    dividir_fn = sb_ctx["dividir_si_doble_folio"]
    blanco_fn = sb_ctx["pagina_parece_en_blanco"]
    clahe_fn = sb_ctx["mejorar_imagen_paleografica"]
    kraken_fn = sb_ctx["ejecutar_kraken_htr"]
    ia_texto_fn = sb_ctx["llamar_ia_texto_o_vision"]
    glosario = sb_ctx["glosario"]
    max_seg = sb_ctx.get("max_seg", 900)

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
            htr = kraken_fn(img_clahe) or kraken_fn(img_tinta)
            sub_folios.append({
                "etiqueta": f"FOLIO {idx}/{len(imgs_raw)} ({etq_sub})",
                "img_clahe": img_clahe,
                "img_tinta": img_tinta,
                "htr": htr,
            })

    if not sub_folios:
        return "", imgs_muestra

    transcripciones = []
    # Lotes pequeños de 2 folios para máxima nitidez paleográfica
    for start_i in range(0, len(sub_folios), 2):
        if (__import__("time").time() - inicio) > (max_seg - 55):
            print("   ⏱️ Límite de tiempo cercano; cerrando folios ya descifrados.")
            break
        lote = sub_folios[start_i:start_i + 2]
        etqs = ", ".join(it["etiqueta"] for it in lote)
        bloques_htr = "\n\n".join(f"[{it['etiqueta']}]\nKraken HTR:\n{it['htr'] or '(sin lectura HTR)'}" for it in lote)

        # AGENTE 1: Transcripción paleográfica integral (revelado CLAHE)
        p_a1 = f"""Eres el Agente Paleógrafo 1 (lectura integral s. XVIII en Murcia).
Signatura: {doc['signatura']} | Año: {doc['anio']} | Imágenes: {etqs}.
{glosario}
Apoyo Kraken HTR:
{bloques_htr}

Transcribe en orden cada imagen con cabecera === FOLIO X ===. Lee otorgantes, escribanos, fechas, objetos/obras/bienes, calles/pagos y precios. Usa [ilegible] donde no veas con claridad; PROHIBIDO inventar."""
        lect_1 = ia_texto_fn(p_a1, [it["img_clahe"] for it in lote], json_mode=False, preferir_groq=False)

        # AGENTE 2: Especialista en Linderos, Acequias, Toponimia y Cifras (revelado adaptativo + proveedor distinto)
        p_a2 = f"""Eres el Agente Paleógrafo 2, especialista en GEOGRAFÍA HISTÓRICA Y CIFRAS del s. XVIII de Murcia.
Inspecciona estas imágenes ({etqs}) y extrae ÚNICAMENTE si constan literalmente:
1. Calles, plazuelas, parroquias/colaciones, partidos/pagos de huerta, conventos o edificios colindantes.
2. LOS 4 LINDEROS EXACTOS: Levante (Saliente), Poniente, Mediodía (Sur), Norte (Tramuntana).
3. ACEQUIAS, brazales, azarbes o caminos citados.
4. CIFRAS LITERALES: reales de vellón, maravedíes, ducados, tahúllas, ochavas, brazas, arrobas de hoja/seda.
Marca [ilegible] en cualquier cifra o nombre dudoso."""
        lect_2 = ia_texto_fn(p_a2, [it["img_tinta"] for it in lote], json_mode=False, preferir_groq=True)

        # AGENTE 3: Conciliador filológico (cruza A1 + A2)
        if lect_1 and lect_2:
            p_conc = f"""Eres el Agente 3 Conciliador Filológico del s. XVIII.
Une estas dos lecturas independientes de {etqs} ({doc['signatura']}, {doc['anio']}):
--- LECTURA PALEÓGRAFO 1 ---
{lect_1[:5500]}
--- LECTURA PALEÓGRAFO 2 (LINDEROS Y CIFRAS) ---
{lect_2[:3500]}

REGLAS: 1) Conserva el texto íntegro del Paleógrafo 1 enriquecido con los linderos, acequias y cifras verificadas por el Paleógrafo 2.
2) Si ambos discrepan en un número o nombre propio, escribe [dudoso: A / B] en vez de elegir al azar.
3) Añade al final de cada folio una línea: [LINDEROS_FOLIO: Levante=... | Poniente=... | Mediodía=... | Norte=... | Acequia=...]."""
            conc = ia_texto_fn(p_conc, [], json_mode=False, preferir_groq=False)
            texto_lote = conc or (lect_1 + "\n\n[APORTE PALEÓGRAFO 2 - LINDEROS Y CIFRAS]\n" + lect_2)
        else:
            texto_lote = lect_1 or lect_2 or "\n".join(f"=== {it['etiqueta']} (HTR) ===\n{it['htr'] or '[Sin lectura]'}" for it in lote)

        transcripciones.append(texto_lote)
        print(f"   -> Consejo 3 Paleógrafos [{etqs}] completado ({len(texto_lote)} chars).")

    return "\n\n".join(transcripciones), imgs_muestra


# ==============================================================================
# 2. HERRAMIENTAS GIS HISTÓRICAS (ACEQUIAS CARM WFS + OVERPASS OSM MURCIA)
# ==============================================================================
def cargar_acequias_historicas_carm() -> list[dict]:
    """Descarga y cachea el trazado georreferenciado oficial de Acequias y Azarbes de la Huerta de Murcia (CARM WFS)."""
    global _CACHE_ACEQUIAS_CARM
    if _CACHE_ACEQUIAS_CARM is not None:
        return _CACHE_ACEQUIAS_CARM
    out = []
    try:
        r = requests.get(
            "https://mapas-gis-inter.carm.es/geoserver/SIT_HID_RED_RIEGO_MURCIA_CARM/ows",
            params={
                "service": "WFS", "version": "2.0.0", "request": "GetFeature",
                "typeNames": "SIT_HID_RED_RIEGO_MURCIA_CARM:acequias",
                "outputFormat": "application/json", "srsName": "EPSG:4326", "count": "250",
            },
            timeout=18,
        )
        if r.status_code == 200 and "json" in (r.headers.get("content-type") or "").lower():
            for feat in r.json().get("features", []):
                props = feat.get("properties") or {}
                geom = feat.get("geometry") or {}
                nombre = str(props.get("nombre") or props.get("NOMBRE") or props.get("denominacion") or "").strip()
                toma = str(props.get("toma") or props.get("TOMA") or "").strip()
                cola = str(props.get("cola") or props.get("COLA") or "").strip()
                coords_raw = geom.get("coordinates") or []
                pts = []
                if geom.get("type") == "LineString":
                    pts = coords_raw
                elif geom.get("type") == "MultiLineString" and coords_raw:
                    pts = [p for seg in coords_raw for p in seg]
                pts_validos = [[float(p[1]), float(p[0])] for p in pts if len(p) >= 2 and _coord_valida_murcia(p[1], p[0])]
                if nombre and pts_validos:
                    mid = pts_validos[len(pts_validos) // 2]
                    out.append({
                        "nombre": nombre, "nombre_clean": _limpiar(nombre),
                        "toma": toma, "cola": cola,
                        "lat": mid[0], "lon": mid[1],
                        "linea": pts_validos[::max(1, len(pts_validos) // 25)],
                    })
            print(f"   ✓ Red histórica de Acequias CARM cargada: {len(out)} acequias/azarbes reales.")
    except Exception as e:
        print(f"   [Aviso CARM WFS Acequias] {e}")
    _CACHE_ACEQUIAS_CARM = out
    return out


def buscar_acequias_en_texto(texto: str) -> list[dict]:
    acequias = cargar_acequias_historicas_carm()
    if not acequias or not texto:
        return []
    t_clean = _limpiar(texto)
    hits = []
    for ac in acequias:
        tokens = [w for w in re.findall(r"[a-z]{4,}", ac["nombre_clean"]) if w not in {"acequia", "azarbe", "brazal", "mayor", "menor", "riego", "nueva", "vieja"}]
        if tokens and all(re.search(rf"\b{re.escape(w)}\b", t_clean) for w in tokens):
            hits.append(ac)
    return hits[:3]


def buscar_hito_overpass_osm(nombre_hito: str) -> tuple[str, str, str]:
    """Busca iglesias, conventos, calles y acequias reales en Murcia dentro de OpenStreetMap Overpass API."""
    q_clean = re.sub(r"[^a-záéíóúñ0-9\s]", " ", _limpiar(nombre_hito)).strip()
    if len(q_clean) < 4:
        return "", "", ""
    if q_clean in _CACHE_OVERPASS_HITOS:
        return _CACHE_OVERPASS_HITOS[q_clean]

    tokens = [w for w in q_clean.split() if len(w) >= 4 and w not in {"calle", "plaza", "convento", "iglesia", "parroquia", "acequia", "partido", "camino", "real", "murcia"}]
    if not tokens:
        return "", "", ""
    patron = ".*".join(re.escape(w) for w in tokens[:3])
    query_ov = f"""[out:json][timeout:10];
(
  nwr["name"~"{patron}",i](37.90,-1.24,38.06,-0.98);
);
out center 5;"""
    res = ("", "", "")
    try:
        r = requests.post("https://overpass-api.de/api/interpreter", data={"data": query_ov}, timeout=12)
        if r.status_code == 200:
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


# ==============================================================================
# 3. CONSEJO DE 2 AGENTES CARTÓGRAFOS DE LINDES (TRIANGULACIÓN DE HACE 300 AÑOS)
# ==============================================================================
def geolocalizar_propiedad_con_agentes(prop: dict, callejero: list[dict], sb_ctx: dict) -> tuple[str, str, str, str, str, str]:
    """
    Devuelve: (match_callejero, lat, lon, precision_geo, geojson_str, nota_cartografica)
    Triangula propiedades del s. XVIII usando calle + parroquia + los 4 linderos + acequias CARM + Overpass OSM.
    """
    ub = str(prop.get("ubicacion_literal") or "").strip()
    par = str(prop.get("parroquia_partido") or "").strip()
    lind_raw = prop.get("linderos_estructurados") if isinstance(prop.get("linderos_estructurados"), dict) else {}
    lind_txt = str(prop.get("linderos") or "").strip()
    obs = str(prop.get("observaciones") or "").strip()
    texto_completo = " ".join([
        ub, par, lind_txt, obs,
        str(lind_raw.get("levante") or ""), str(lind_raw.get("poniente") or ""),
        str(lind_raw.get("mediodia") or ""), str(lind_raw.get("norte") or ""),
        str(lind_raw.get("acequia_riego") or ""), str(lind_raw.get("hito_cercano") or ""),
    ]).strip()

    if not texto_completo or len(_limpiar(texto_completo)) < 4:
        return "", "", "", "SIN_UBICAR", "", ""

    emparejar_base_fn = sb_ctx["emparejar_con_callejero"]
    ia_json_fn = sb_ctx["llamar_ia_json"]
    catastro_fn = sb_ctx["obtener_parcela_catastro_wfs"]
    ign_fn = sb_ctx["geocodificar_ign"]

    # 1. Emparejamiento base contra el callejero s. XVIII (63 vías/pagos + IGN + Catastro)
    match_cal, lat_base, lon_base, prec_base, geojson_base = emparejar_base_fn(ub, par, callejero)
    if prec_base == "EXACTA" and geojson_base:
        return match_cal, lat_base, lon_base, "EXACTA", geojson_base, "Parcela catastral por portal"

    # 2. Buscar todas las referencias geográficas reales en linderos/texto (acequias CARM + hitos OSM + callejero)
    anclas = []
    if _coord_valida_murcia(lat_base, lon_base):
        anclas.append({"tipo": "principal", "nombre": match_cal or ub or par, "lat": float(lat_base), "lon": float(lon_base)})

    acequias_hit = buscar_acequias_en_texto(texto_completo)
    for ac in acequias_hit:
        anclas.append({"tipo": "acequia", "nombre": ac["nombre"], "lat": ac["lat"], "lon": ac["lon"], "linea": ac["linea"]})

    # Buscar otros hitos/calles mencionados en los linderos
    for item in callejero:
        pal_t = [w for w in re.findall(r"[a-z]{4,}", _limpiar(item["toponimo"])) if w not in {"calle", "plaza", "partido", "pago", "barrio", "murcia"}]
        if pal_t and all(re.search(rf"\b{re.escape(w)}\b", _limpiar(texto_completo)) for w in pal_t[:2]):
            if _coord_valida_murcia(item["lat"], item["lon"]) and not any(a["nombre"] == item["toponimo"] for a in anclas):
                anclas.append({"tipo": "lindero_callejero", "nombre": item["toponimo"], "lat": float(item["lat"]), "lon": float(item["lon"])})

    hito_cerc = str(lind_raw.get("hito_cercano") or "").strip()
    if hito_cerc and "[ilegible]" not in _limpiar(hito_cerc):
        la_o, lo_o, nom_o = buscar_hito_overpass_osm(hito_cerc)
        if _coord_valida_murcia(la_o, lo_o):
            anclas.append({"tipo": "hito_osm", "nombre": nom_o, "lat": float(la_o), "lon": float(lo_o)})

    # 3. Si aún no hay anclas claras, el Agente Cartógrafo 1 deduce la mejor equivalencia real en Murcia s. XVIII
    if not anclas:
        p_cart1 = f"""Eres el Agente Cartógrafo 1 experto en Murcia del s. XVIII (urbano y huerta).
De un protocolo de hace 300 años solo tenemos esta descripción y linderos:
- Ubicación literal: {ub}
- Parroquia / Partido: {par}
- Linderos: {lind_txt} | {json.dumps(lind_raw, ensure_ascii=False)}

Sin inventar direcciones falsas, dime:
1) Nombre actual en Murcia (calle, iglesia, convento, pedanía o acequia) que permita situarlo aproximadamente.
2) Nivel de certeza posible: "CALLE_CON_REFERENCIA" | "ZONA_PARROQUIA_PARTIDO" | "IMP_UBICAR".
Devuelve SOLO JSON: {{"consulta_mapa": "...", "nivel": "...", "explicacion": "..."}}"""
        d_c1 = ia_json_fn(p_cart1, [], preferir_groq=False)
        if d_c1 and d_c1.get("consulta_mapa") and d_c1.get("nivel") != "IMP_UBICAR":
            q_m = str(d_c1["consulta_mapa"]).strip()
            la_i, lo_i = ign_fn(q_m)
            if not _coord_valida_murcia(la_i, lo_i):
                la_i, lo_i, _ = buscar_hito_overpass_osm(q_m)
            if _coord_valida_murcia(la_i, lo_i):
                anclas.append({"tipo": "cartografo_1", "nombre": q_m, "lat": float(la_i), "lon": float(lo_i), "expl": d_c1.get("explicacion", "")})

    if not anclas:
        return "", "", "", "SIN_UBICAR", "", ""

    # 4. Triangulación inteligente y honestidad cartográfica (Agente Cartógrafo 2 / Validador)
    # Filtrar anclas que estén razonablemente cerca (< 4.5 km de la principal) para no promediar un hito erróneo lejano
    base_a = anclas[0]
    anclas_coherentes = [base_a]
    for a in anclas[1:]:
        dist_km = math.hypot((a["lat"] - base_a["lat"]) * 111.0, (a["lon"] - base_a["lon"]) * 87.0)
        if dist_km <= 3.2:
            anclas_coherentes.append(a)

    if len(anclas_coherentes) >= 2:
        # Ponderación: principal/hito cercano pesa 1.2, linderos/acequias pesan 1.0
        w_sum, lat_acc, lon_acc = 0.0, 0.0, 0.0
        for a in anclas_coherentes:
            w = 1.3 if a["tipo"] in ("principal", "hito_osm") else 1.0
            lat_acc += a["lat"] * w
            lon_acc += a["lon"] * w
            w_sum += w
        lat_fin = round(lat_acc / w_sum, 6)
        lon_fin = round(lon_acc / w_sum, 6)
        prec_fin = "TRIANGULADA_LINDES"
        radio_m = 95 if any(a["tipo"] in ("hito_osm", "lindero_callejero") for a in anclas_coherentes) else 170
        refs_str = " + ".join(a["nombre"] for a in anclas_coherentes[:3])
        nota_geo = f"Triangulada por linderos ({refs_str}, radio ~{radio_m}m)"
    else:
        lat_fin = round(base_a["lat"], 6)
        lon_fin = round(base_a["lon"], 6)
        if prec_base == "CALLEJERO_VERIFICADO":
            prec_fin, radio_m = "CALLEJERO_VERIFICADO", 85
            nota_geo = f"Situada en vía s. XVIII ({base_a['nombre']})"
        else:
            prec_fin, radio_m = "APROXIMADA_ZONA", 260
            nota_geo = f"Zona aproximada por parroquia/pago ({base_a['nombre']}, radio ~{radio_m}m)"

    geo_obj = {"tipo": "zona_aprox", "radio_m": radio_m, "nota": nota_geo}
    for a in anclas_coherentes:
        if a.get("linea"):
            geo_obj["acequia_nombre"] = a["nombre"]
            geo_obj["acequia_coords"] = a["linea"]
            break

    if not match_cal:
        match_cal = base_a["nombre"]

    return match_cal, str(lat_fin), str(lon_fin), prec_fin, json.dumps(geo_obj, ensure_ascii=False), nota_geo
