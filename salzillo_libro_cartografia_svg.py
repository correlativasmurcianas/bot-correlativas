"""Cartografía vectorial SVG histórica de Murcia s. XVIII y Huerta (Libro 2 — Salzillo).

- Planos vectoriales a escala con rosa de vientos, barra de escala (varas castellanas / km)
  y recolocación en espiral áurea para evitar solapes.
- Etiquetas `<title>` / `<desc>` para accesibilidad PDF/UA-1.
- Exportación a PNG 300 DPI mediante Typst + PyMuPDF con escritura atómica (`output="png"`).
- Incluye clave `parroquia` en el deduplicado para evitar `KeyError` en el plano de Huerta.
- Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore).
"""

from __future__ import annotations

import html
import importlib.util
import math
import os
import re
import tempfile
from collections.abc import Callable
from pathlib import Path

import salzillo_agentes as sa
from ecosistema_contratos import redactar_secretos

RECINTO_MURALLA_XVIII: list[tuple[float, float]] = [
    (37.9885, -1.1388), (37.9890, -1.1292), (37.9862, -1.1235),
    (37.9822, -1.1245), (37.9818, -1.1318), (37.9835, -1.1380),
]

RIO_SEGURA_CENTRO: list[tuple[float, float]] = [
    (37.9815, -1.1420), (37.9822, -1.1370), (37.9824, -1.1325),
    (37.9821, -1.1292), (37.9819, -1.1245), (37.9826, -1.1195),
]

RIO_SEGURA_HUERTA: list[tuple[float, float]] = [
    (37.9915, -1.2240), (37.9885, -1.2020), (37.9815, -1.1820),
    (37.9790, -1.1600), (37.9815, -1.1420), (37.9821, -1.1292),
    (37.9832, -1.1120), (37.9875, -1.0920), (37.9960, -1.0720),
    (38.0055, -1.0480), (38.0155, -1.0220), (38.0245, -0.9980),
]

EJES_VIARIOS_XVIII: list[tuple[str, list[tuple[float, float]]]] = [
    ("C/ Trapería", [(37.9843, -1.1291), (37.9873, -1.1293)]),
    ("C/ Platería", [(37.9857, -1.1292), (37.9856, -1.1315), (37.9849, -1.1323)]),
    ("C/ San Nicolás", [(37.9847, -1.1326), (37.9844, -1.1353), (37.9849, -1.1384)]),
    ("C/ de la Acequia", [(37.9866, -1.1385), (37.9868, -1.1342), (37.9876, -1.1318)]),
    ("C/ Frenería-Apóstoles", [(37.9841, -1.1298), (37.9835, -1.1293), (37.9835, -1.1280)]),
    ("C/ San Antolín", [(37.9849, -1.1384), (37.9866, -1.1388)]),
    ("C/ San Lorenzo", [(37.9875, -1.1292), (37.9873, -1.1277), (37.9856, -1.1243)]),
]

HITOS_BASE_CENTRO: list[tuple[float, float, str]] = [
    (37.9839, -1.1286, "Catedral"),
    (37.9875, -1.1292, "Sto. Domingo"),
    (37.9862, -1.1369, "Igl. de Jesús"),
    (37.9840, -1.1329, "San Pedro"),
    (37.9847, -1.1322, "Sta. Catalina"),
    (37.9844, -1.1353, "San Nicolás"),
    (37.9870, -1.1346, "San Miguel"),
    (37.9856, -1.1243, "Sta. Eulalia"),
    (37.9829, -1.1255, "San Juan"),
    (37.9873, -1.1307, "Sta. Clara"),
]

PAGOS_BASE_HUERTA: list[tuple[float, float, str]] = [
    (38.0382, -1.0804, "La Urdienca"),
    (38.0342, -1.0715, "Cobatillas"),
    (38.0215, -1.1338, "Churra"),
    (38.0020, -1.1260, "Santiago y Zaraíche"),
    (37.9972, -1.1160, "Zarandona"),
    (37.9810, -1.1510, "La Arboleja"),
    (37.9799, -1.1544, "Belchí"),
    (37.9885, -1.1904, "La Ñora"),
    (37.9722, -1.2134, "Alcantarilla"),
    (37.9658, -1.0762, "Beniaján"),
    (37.9390, -1.1642, "El Palmar"),
    (38.0155, -1.0974, "Monteagudo"),
    (38.0616, -1.0493, "Santomera"),
]

ProyectorFn = Callable[[float, float], tuple[float, float]]


def _esc(texto: object) -> str:
    return html.escape(str(texto or ""), quote=True)


def _escribir_texto_atomico(ruta: str, contenido: str) -> None:
    destino = Path(ruta)
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = destino.with_suffix(destino.suffix + ".tmp")
    try:
        tmp_path.write_text(contenido, encoding="utf-8")
        tmp_path.replace(destino)
    except OSError:
        tmp_path.unlink(missing_ok=True)
        raise


def _paleta(solo_bn: bool) -> dict[str, str]:
    if solo_bn:
        return {
            "bg": "#ffffff", "paper": "#f7f7f7", "frame": "#1a1a1a",
            "wall": "#2a2a2a", "wall_fill": "#ececec", "river": "#999999",
            "acequia": "#666666", "street": "#b8b8b8", "ink": "#141414",
            "muted": "#555555", "prop_casa": "#222222", "prop_tierra": "#555555",
            "obra": "#111111", "gate_fill": "#ffffff", "hito": "#444444",
        }
    return {
        "bg": "#faf6ee", "paper": "#f2eadb", "frame": "#5a3d28",
        "wall": "#6a1b1a", "wall_fill": "#eadfc9", "river": "#5b8fb9",
        "acequia": "#2b7ab0", "street": "#b89f80", "ink": "#231a14",
        "muted": "#5d4c3e", "prop_casa": "#b45309", "prop_tierra": "#1b7a3d",
        "obra": "#6a1b1a", "gate_fill": "#fffaf0", "hito": "#4b3621",
    }


def _crear_proyector(
    lat_min: float,
    lat_max: float,
    lon_min: float,
    lon_max: float,
    width: float,
    height: float,
    pad: float,
) -> tuple[ProyectorFn, float]:
    lat_ref = (lat_min + lat_max) / 2.0
    cos_lat = math.cos(math.radians(lat_ref))
    span_x = (lon_max - lon_min) * cos_lat
    span_y = lat_max - lat_min
    avail_w = width - 2 * pad
    avail_h = height - 2 * pad
    scale = min(avail_w / max(span_x, 1e-6), avail_h / max(span_y, 1e-6))
    used_w = span_x * scale
    used_h = span_y * scale
    off_x = pad + (avail_w - used_w) / 2.0
    off_y = pad + (avail_h - used_h) / 2.0

    def proj(lat: float, lon: float) -> tuple[float, float]:
        x = off_x + (lon - lon_min) * cos_lat * scale
        y = off_y + (lat_max - lat) * scale
        return x, y

    m_per_lon_deg = 111320.0 * cos_lat
    px_per_meter = scale / m_per_lon_deg * cos_lat
    return proj, px_per_meter


def _puntos_svg(coords: list[tuple[float, float]], proj: ProyectorFn) -> str:
    return " ".join(f"{proj(la, lo)[0]:.1f},{proj(la, lo)[1]:.1f}" for la, lo in coords)


def _deduplicar_props_para_plano(props_rows: list, callejero: list[dict]) -> list[dict]:
    """Reutiliza normalización de salzillo_agentes evitando falsos duplicados."""
    out: dict[tuple[str, str, str, str, str], dict] = {}
    for r in props_rows or []:
        if len(r) < 6:
            continue
        anio = str(r[0] or "").strip()
        fecha = str(r[1] or "").strip()
        sig = str(r[2] or "").strip()
        partes = str(r[3] or "").strip()
        tipo = str(r[4] or "BIEN").strip().upper()
        ub = str(r[5] or "").strip()
        par = str(r[6] or "").strip()
        match = str(r[7] or "").strip()
        lat = sa.parse_coord(r[8] if len(r) > 8 else "")
        lon = sa.parse_coord(r[9] if len(r) > 9 else "")
        imp = str(r[11] if len(r) > 11 else "").strip()
        obs = str(r[13] if len(r) > 13 else "").strip()

        if not sa._coord_valida_murcia(lat, lon):
            m, _ = sa.emparejar_texto_offline(f"{ub} {par} {obs}", callejero)
            if not m:
                continue
            lat = sa.parse_coord(m["lat"])
            lon = sa.parse_coord(m["lon"])
            match = str(m["toponimo"])

        if lat is None or lon is None:
            continue

        sig_n = re.sub(
            r"[^a-z0-9]", "", sa._limpiar(re.sub(r",?\s*fol\.?.*$", "", sig.rstrip("_"), flags=re.I))
        )
        fec_n = re.sub(r"\D", "", fecha) or anio
        k = (sig_n, fec_n, tipo[:12], sa.normalizar_toponimo_xviii(ub)[:24], sa._limpiar(imp)[:16])
        if k not in out or len(obs) > len(str(out[k]["obs"])):
            out[k] = {
                "anio": anio,
                "fecha": fecha,
                "sig": sig,
                "partes": partes,
                "tipo": tipo,
                "ubicacion": ub or par or match,
                "parroquia": par,
                "match": match,
                "importe": imp,
                "obs": obs,
                "lat": float(lat),
                "lon": float(lon),
            }
    return sorted(out.values(), key=lambda x: (str(x["anio"]), str(x["sig"]), str(x["ubicacion"])))


def _deduplicar_obras_para_plano(
    obras_rows: list, callejero: list[dict]
) -> tuple[list[dict], list[dict]]:
    """Separa obras en Murcia capital vs localidades exteriores."""
    grupos: dict[tuple[str, str, str], dict] = {}
    for r in obras_rows or []:
        if len(r) < 7:
            continue
        anio = str(r[0] or "").strip()
        sig = re.sub(r",?\s*fol\.?.*$", "", str(r[2] or "").strip(), flags=re.I).upper()
        obra = str(r[4] or "").strip()
        com = str(r[5] or "").strip()
        lug = str(r[6] or "Murcia").strip()
        imp = str(r[7] if len(r) > 7 else "").strip()
        k = (anio, sig, sa._limpiar(lug)[:20])
        if k not in grupos:
            grupos[k] = {
                "anio": anio,
                "sig": sig,
                "obra": obra,
                "comitente": com,
                "lugar": lug,
                "importe": imp,
                "piezas": 0,
            }
        grupos[k]["piezas"] = int(grupos[k]["piezas"]) + 1
        if int(grupos[k]["piezas"]) > 1 and "Conjunto" not in str(grupos[k]["obra"]):
            grupos[k]["obra"] = f"Conjunto ({grupos[k]['piezas']} piezas): {obra[:55]}…"

    en_murcia: list[dict] = []
    exteriores: list[dict] = []
    for g in sorted(grupos.values(), key=lambda x: (str(x["anio"]), str(x["sig"]))):
        lug_clean = sa._limpiar(g["lugar"])
        ext_hit: tuple[str, float, float] | None = None
        if lug_clean and (
            "murcia" not in lug_clean
            or re.search(r"\b(?:villa|ciudad|catedral|cathedral)\s+de\s+", lug_clean)
        ):
            for ck, coords in sa.CIUDADES_EXTERIORES_OBRAS.items():
                if re.search(rf"\b{re.escape(ck)}\b", lug_clean):
                    if (
                        ck == "molina"
                        and "molina de segura" not in lug_clean
                        and "villa de molina" not in lug_clean
                    ):
                        continue
                    ext_hit = (ck.title(), coords[0], coords[1])
                    break
        if ext_hit:
            g["ciudad_ext"] = ext_hit[0]
            g["lat"], g["lon"] = ext_hit[1], ext_hit[2]
            exteriores.append(g)
        else:
            m, _ = sa.emparejar_texto_offline(f"{g['comitente']} {g['lugar']}", callejero)
            if m:
                lat_m = sa.parse_coord(m.get("lat"))
                lon_m = sa.parse_coord(m.get("lon"))
                if lat_m is not None and lon_m is not None:
                    g["lat"], g["lon"] = float(lat_m), float(lon_m)
                    g["match"] = str(m["toponimo"])
                else:
                    g["lat"], g["lon"] = 37.9848, -1.1305
                    g["match"] = "Murcia (centro histórico)"
            else:
                g["lat"], g["lon"] = 37.9848, -1.1305
                g["match"] = "Murcia (centro histórico)"
            en_murcia.append(g)
    return en_murcia, exteriores


def _rosa_vientos_svg(cx: float, cy: float, r: float, col: str) -> str:
    return (
        f'<g transform="translate({cx:.1f},{cy:.1f})">'
        f'<circle cx="0" cy="0" r="{r:.1f}" fill="none" stroke="{col}" stroke-width="0.7" opacity="0.6"/>'
        f'<polygon points="0,{-r * 1.15:.1f} {r * 0.22:.1f},0 0,{r * 0.28:.1f} {-r * 0.22:.1f},0" fill="{col}"/>'
        f'<polygon points="0,{r * 1.05:.1f} {r * 0.18:.1f},0 0,{-r * 0.15:.1f} {-r * 0.18:.1f},0" fill="none" stroke="{col}" stroke-width="0.7"/>'
        f'<text x="0" y="{-r * 1.32:.1f}" text-anchor="middle" font-size="7.5" font-weight="bold" fill="{col}">N</text>'
        f'<text x="0" y="{r * 1.65:.1f}" text-anchor="middle" font-size="5.6" fill="{col}">M</text>'
        f'<text x="{r * 1.45:.1f}" y="2.2" text-anchor="middle" font-size="5.6" fill="{col}">L</text>'
        f'<text x="{-r * 1.45:.1f}" y="2.2" text-anchor="middle" font-size="5.6" fill="{col}">P</text>'
        "</g>"
    )


def _escala_svg(
    x: float,
    y: float,
    px_per_m: float,
    metros: float,
    etiqueta: str,
    col: str,
    bg: str,
) -> str:
    w_bar = metros * px_per_m
    return (
        "<g>"
        f'<rect x="{x - 5:.1f}" y="{y - 12:.1f}" width="{w_bar + 10:.1f}" height="22" rx="2" fill="{bg}" opacity="0.88"/>'
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{w_bar / 2:.1f}" height="4" fill="{col}"/>'
        f'<rect x="{x + w_bar / 2:.1f}" y="{y:.1f}" width="{w_bar / 2:.1f}" height="4" fill="none" stroke="{col}" stroke-width="0.8"/>'
        f'<text x="{x:.1f}" y="{y - 3:.1f}" font-size="6.0" fill="{col}">0</text>'
        f'<text x="{x + w_bar:.1f}" y="{y - 3:.1f}" text-anchor="end" font-size="6.0" fill="{col}">{_esc(etiqueta)}</text>'
        "</g>"
    )


def _colocar_marcador_sin_solape(
    x: float,
    y: float,
    usados: list[tuple[float, float]],
    min_d: float = 13.0,
) -> tuple[float, float]:
    """Desplaza en espiral áurea solo cuando dos números coinciden en el mismo solar/plaza."""
    if not any(math.hypot(x - ux, y - uy) < min_d for ux, uy in usados):
        usados.append((x, y))
        return x, y
    for step in range(1, 24):
        ang = step * 2.39996
        rad = min_d * 0.62 * math.sqrt(step)
        nx, ny = x + rad * math.cos(ang), y + rad * math.sin(ang)
        if not any(math.hypot(nx - ux, ny - uy) < min_d * 0.92 for ux, uy in usados):
            usados.append((nx, ny))
            return nx, ny
    usados.append((x, y))
    return x, y


def generar_plano_centro_murcia_svg(
    props_rows: list,
    obras_rows: list,
    callejero: list[dict],
    out_svg_path: str,
    solo_bn: bool = True,
) -> tuple[list[dict], list[dict]]:
    """Genera Plano 1 (Centro histórico de Murcia s. XVIII) en SVG vectorial para Typst 17×24 cm."""
    pal = _paleta(solo_bn)
    W, H, PAD = 720.0, 490.0, 26.0
    lat_min, lat_max, lon_min, lon_max = 37.9810, 37.9897, -1.1412, -1.1225
    proj, px_m = _crear_proyector(lat_min, lat_max, lon_min, lon_max, W, H, PAD)

    props = _deduplicar_props_para_plano(props_rows, callejero)
    obras_m, obras_ext = _deduplicar_obras_para_plano(obras_rows, callejero)
    props_centro = [p for p in props if lat_min <= float(p["lat"]) <= lat_max and lon_min <= float(p["lon"]) <= lon_max]
    obras_centro = [o for o in obras_m if lat_min <= float(o["lat"]) <= lat_max and lon_min <= float(o["lon"]) <= lon_max]

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.0f} {H:.0f}" font-family="Liberation Serif, DejaVu Serif, serif">',
        "<title>Murcia intramuros y arrabales (siglo XVIII)</title>",
        "<desc>Plano vectorial de casas, solares y templos documentados de la familia Salzillo en Murcia capital.</desc>",
        f'<rect x="0" y="0" width="{W:.0f}" height="{H:.0f}" fill="{pal["bg"]}"/>',
        f'<rect x="8" y="8" width="{W - 16:.0f}" height="{H - 16:.0f}" fill="{pal["paper"]}" stroke="{pal["frame"]}" stroke-width="1.4"/>',
        f'<rect x="12" y="12" width="{W - 24:.0f}" height="{H - 24:.0f}" fill="none" stroke="{pal["frame"]}" stroke-width="0.45"/>',
        f'<clipPath id="clipC"><rect x="14" y="14" width="{W - 28:.0f}" height="{H - 28:.0f}"/></clipPath>',
        '<g clip-path="url(#clipC)">',
        f'<polygon points="{_puntos_svg(RECINTO_MURALLA_XVIII, proj)}" fill="{pal["wall_fill"]}" stroke="{pal["wall"]}" stroke-width="1.7" stroke-dasharray="6,4" opacity="0.92"/>',
        f'<polyline points="{_puntos_svg(RIO_SEGURA_CENTRO, proj)}" fill="none" stroke="{pal["river"]}" stroke-width="10" stroke-linecap="round" opacity="0.72"/>',
        f'<line x1="{proj(37.9828, -1.1296)[0]:.1f}" y1="{proj(37.9828, -1.1296)[1]:.1f}" x2="{proj(37.9814, -1.1297)[0]:.1f}" y2="{proj(37.9814, -1.1297)[1]:.1f}" stroke="{pal["frame"]}" stroke-width="3.6"/>',
    ]

    for nom_v, traza in EJES_VIARIOS_XVIII:
        parts.append(
            f'<polyline points="{_puntos_svg(traza, proj)}" fill="none" stroke="{pal["street"]}" stroke-width="2.2" stroke-linecap="round" opacity="0.85"/>'
        )
        mx, my = proj(traza[len(traza) // 2][0], traza[len(traza) // 2][1])
        parts.append(
            f'<text x="{mx:.1f}" y="{my - 4:.1f}" text-anchor="middle" font-size="6.1" font-style="italic" fill="{pal["muted"]}">{_esc(nom_v)}</text>'
        )

    rx, ry = proj(37.9817, -1.1355)
    col_rio = pal["muted"] if solo_bn else "#2e5c82"
    parts.append(
        f'<text x="{rx:.1f}" y="{ry + 12:.1f}" font-size="6.8" font-style="italic" font-weight="bold" fill="{col_rio}">Río Segura</text>'
    )

    for pt in sa.PUERTAS_MURALLA_XVIII:
        px, py = proj(float(pt["lat"]), float(pt["lon"]))
        parts.append(
            f'<circle cx="{px:.1f}" cy="{py:.1f}" r="2.7" fill="{pal["gate_fill"]}" stroke="{pal["wall"]}" stroke-width="1.2"/>'
        )
        parts.append(
            f'<text x="{px:.1f}" y="{py - 4.5:.1f}" text-anchor="middle" font-size="5.6" fill="{pal["wall"]}">{_esc(str(pt["nom"]).replace("Puerta ", "Pta. "))}</text>'
        )

    for la, lo, nom in HITOS_BASE_CENTRO:
        hx, hy = proj(la, lo)
        parts.append(f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="1.8" fill="{pal["hito"]}" opacity="0.7"/>')
        parts.append(
            f'<text x="{hx + 3.5:.1f}" y="{hy + 2.5:.1f}" font-size="5.6" fill="{pal["muted"]}">{_esc(nom)}</text>'
        )

    usados: list[tuple[float, float]] = []
    leyenda: list[dict] = []
    num = 0

    for p in props_centro:
        num += 1
        bx, by = proj(float(p["lat"]), float(p["lon"]))
        mx, my = _colocar_marcador_sin_solape(bx, by, usados, min_d=14.0)
        if math.hypot(mx - bx, my - by) > 3.0:
            parts.append(
                f'<line x1="{bx:.1f}" y1="{by:.1f}" x2="{mx:.1f}" y2="{my:.1f}" stroke="{pal["muted"]}" stroke-width="0.6"/>'
            )
        col_m = pal["prop_casa"] if "CASA" in str(p["tipo"]) else pal["prop_tierra"]
        parts.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="6.4" fill="{col_m}" stroke="#ffffff" stroke-width="0.9"/>')
        parts.append(
            f'<text x="{mx:.1f}" y="{my + 2.2:.1f}" text-anchor="middle" font-size="6.4" font-weight="bold" fill="#ffffff">{num}</text>'
        )
        leyenda.append(
            {
                "num": num,
                "cat": "PROPIEDAD",
                "anio": p["anio"],
                "titulo": f"{p['tipo']} — {str(p['ubicacion'])[:50]}",
                "sig": p["sig"],
                "detalle": p["importe"],
            }
        )

    for o in obras_centro:
        num += 1
        bx, by = proj(float(o["lat"]), float(o["lon"]))
        mx, my = _colocar_marcador_sin_solape(bx, by, usados, min_d=14.0)
        if math.hypot(mx - bx, my - by) > 3.0:
            parts.append(
                f'<line x1="{bx:.1f}" y1="{by:.1f}" x2="{mx:.1f}" y2="{my:.1f}" stroke="{pal["obra"]}" stroke-width="0.6"/>'
            )
        r_d = 6.9
        parts.append(
            f'<polygon points="{mx:.1f},{my - r_d:.1f} {mx + r_d:.1f},{my:.1f} {mx:.1f},{my + r_d:.1f} {mx - r_d:.1f},{my:.1f}" fill="{pal["obra"]}" stroke="#ffffff" stroke-width="0.9"/>'
        )
        parts.append(
            f'<text x="{mx:.1f}" y="{my + 2.1:.1f}" text-anchor="middle" font-size="6.1" font-weight="bold" fill="#ffffff">{num}</text>'
        )
        leyenda.append(
            {
                "num": num,
                "cat": "OBRA",
                "anio": o["anio"],
                "titulo": f"{str(o['obra'])[:52]} ({o.get('match') or o['lugar']})",
                "sig": o["sig"],
                "detalle": o["importe"],
            }
        )

    parts.append("</g>")
    parts.append(
        f'<rect x="20" y="18" width="248" height="32" fill="{pal["bg"]}" stroke="{pal["frame"]}" stroke-width="0.7" opacity="0.94"/>'
    )
    parts.append(
        f'<text x="28" y="31" font-size="8.6" font-weight="bold" fill="{pal["ink"]}" letter-spacing="0.5">MURCIA INTRAMUROS Y ARRABALES (S. XVIII)</text>'
    )
    parts.append(
        f'<text x="28" y="42" font-size="6.4" font-style="italic" fill="{pal["muted"]}">Casas, solares y templos documentados de la familia Salzillo</text>'
    )
    parts.append(_rosa_vientos_svg(W - 44, 48, 16, pal["frame"]))
    parts.append(_escala_svg(28, H - 30, px_m, 250.0, "250 m (~300 varas)", pal["frame"], pal["bg"]))
    parts.append(
        f'<rect x="{W - 215:.1f}" y="{H - 42:.1f}" width="194" height="24" fill="{pal["bg"]}" stroke="{pal["frame"]}" stroke-width="0.6" opacity="0.94"/>'
    )
    parts.append(f'<circle cx="{W - 202:.1f}" cy="{H - 30:.1f}" r="4.5" fill="{pal["prop_casa"]}"/>')
    parts.append(f'<text x="{W - 193:.1f}" y="{H - 27.8:.1f}" font-size="6.4" fill="{pal["ink"]}">Casa / Solar</text>')
    parts.append(
        f'<polygon points="{W - 126:.1f},{H - 35:.1f} {W - 121:.1f},{H - 30:.1f} {W - 126:.1f},{H - 25:.1f} {W - 131:.1f},{H - 30:.1f}" fill="{pal["obra"]}"/>'
    )
    parts.append(f'<text x="{W - 116:.1f}" y="{H - 27.8:.1f}" font-size="6.4" fill="{pal["ink"]}">Obra / Templo</text>')
    parts.append("</svg>")

    _escribir_texto_atomico(out_svg_path, "".join(parts))
    return leyenda, obras_ext


def generar_plano_huerta_murcia_svg(
    props_rows: list,
    callejero: list[dict],
    acequias: list[dict],
    out_svg_path: str,
    solo_bn: bool = True,
) -> list[dict]:
    """Genera Plano 2 (Huerta de Murcia, acequias y pagos de morerales/seda) en SVG vectorial."""
    pal = _paleta(solo_bn)
    W, H, PAD = 720.0, 490.0, 26.0
    lat_min, lat_max, lon_min, lon_max = 37.928, 38.078, -1.228, -1.032
    proj, px_m = _crear_proyector(lat_min, lat_max, lon_min, lon_max, W, H, PAD)

    props = _deduplicar_props_para_plano(props_rows, callejero)
    props_huerta = [
        p
        for p in props
        if lat_min <= float(p["lat"]) <= lat_max
        and lon_min <= float(p["lon"]) <= lon_max
        and not (37.9810 <= float(p["lat"]) <= 37.9897 and -1.1412 <= float(p["lon"]) <= -1.1225)
    ]

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.0f} {H:.0f}" font-family="Liberation Serif, DejaVu Serif, serif">',
        "<title>Huerta de Murcia, acequias y pagos (siglo XVIII)</title>",
        "<desc>Plano vectorial de tierras de morerales, cría de seda, censos y arrendamientos documentados.</desc>",
        f'<rect x="0" y="0" width="{W:.0f}" height="{H:.0f}" fill="{pal["bg"]}"/>',
        f'<rect x="8" y="8" width="{W - 16:.0f}" height="{H - 16:.0f}" fill="{pal["paper"]}" stroke="{pal["frame"]}" stroke-width="1.4"/>',
        f'<rect x="12" y="12" width="{W - 24:.0f}" height="{H - 24:.0f}" fill="none" stroke="{pal["frame"]}" stroke-width="0.45"/>',
        f'<clipPath id="clipH"><rect x="14" y="14" width="{W - 28:.0f}" height="{H - 28:.0f}"/></clipPath>',
        '<g clip-path="url(#clipH)">',
    ]

    for ac in acequias or []:
        lin = ac.get("linea") or []
        if len(lin) < 2:
            continue
        pts_in = [
            (float(p[0]), float(p[1]))
            for p in lin
            if (lat_min - 0.02) <= float(p[0]) <= (lat_max + 0.02)
            and (lon_min - 0.02) <= float(p[1]) <= (lon_max + 0.02)
        ]
        if len(pts_in) >= 2:
            parts.append(
                f'<polyline points="{_puntos_svg(pts_in, proj)}" fill="none" stroke="{pal["acequia"]}" stroke-width="1.05" opacity="0.62"/>'
            )

    parts.append(
        f'<polyline points="{_puntos_svg(RIO_SEGURA_HUERTA, proj)}" fill="none" stroke="{pal["river"]}" stroke-width="3.6" stroke-linecap="round" opacity="0.82"/>'
    )
    parts.append(
        f'<polygon points="{_puntos_svg(RECINTO_MURALLA_XVIII, proj)}" fill="{pal["wall"]}" stroke="{pal["frame"]}" stroke-width="0.8" opacity="0.65"/>'
    )
    mx_c, my_c = proj(37.9852, -1.1310)
    parts.append(
        f'<text x="{mx_c:.1f}" y="{my_c + 12:.1f}" text-anchor="middle" font-size="7.2" font-weight="bold" fill="{pal["ink"]}">MURCIA</text>'
    )

    for la, lo, nom in PAGOS_BASE_HUERTA:
        px, py = proj(la, lo)
        parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="1.9" fill="{pal["muted"]}" opacity="0.7"/>')
        parts.append(
            f'<text x="{px + 4.0:.1f}" y="{py + 2.5:.1f}" font-size="6.1" font-style="italic" fill="{pal["muted"]}">{_esc(nom)}</text>'
        )

    usados: list[tuple[float, float]] = []
    leyenda: list[dict] = []
    for num, p in enumerate(props_huerta, start=1):
        bx, by = proj(float(p["lat"]), float(p["lon"]))
        mx, my = _colocar_marcador_sin_solape(bx, by, usados, min_d=14.0)
        if math.hypot(mx - bx, my - by) > 3.0:
            parts.append(
                f'<line x1="{bx:.1f}" y1="{by:.1f}" x2="{mx:.1f}" y2="{my:.1f}" stroke="{pal["muted"]}" stroke-width="0.6"/>'
            )
        col_p = pal["prop_casa"] if ("SEDA" in str(p["tipo"]) or "MORERA" in str(p["tipo"])) else pal["prop_tierra"]
        parts.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="6.3" fill="{col_p}" stroke="#ffffff" stroke-width="0.9"/>')
        parts.append(
            f'<text x="{mx:.1f}" y="{my + 2.1:.1f}" text-anchor="middle" font-size="6.3" font-weight="bold" fill="#ffffff">{num}</text>'
        )
        ref_loc = str(p.get("match") or p.get("parroquia") or "Huerta de Murcia")
        leyenda.append(
            {
                "num": num,
                "cat": p["tipo"],
                "anio": p["anio"],
                "titulo": f"{str(p['ubicacion'])[:50]} ({ref_loc})",
                "sig": p["sig"],
                "detalle": p["importe"],
            }
        )

    parts.append("</g>")
    parts.append(
        f'<rect x="20" y="18" width="265" height="32" fill="{pal["bg"]}" stroke="{pal["frame"]}" stroke-width="0.7" opacity="0.94"/>'
    )
    parts.append(
        f'<text x="28" y="31" font-size="8.6" font-weight="bold" fill="{pal["ink"]}" letter-spacing="0.5">HUERTA DE MURCIA, ACEQUIAS Y PAGOS (S. XVIII)</text>'
    )
    parts.append(
        f'<text x="28" y="42" font-size="6.4" font-style="italic" fill="{pal["muted"]}">Tierras de morerales, cría de seda, censos y arrendamientos documentados</text>'
    )
    parts.append(_rosa_vientos_svg(W - 44, 48, 16, pal["frame"]))
    parts.append(_escala_svg(28, H - 30, px_m, 3000.0, "3 km", pal["frame"], pal["bg"]))
    parts.append(
        f'<rect x="{W - 236:.1f}" y="{H - 42:.1f}" width="215" height="24" fill="{pal["bg"]}" stroke="{pal["frame"]}" stroke-width="0.6" opacity="0.94"/>'
    )
    parts.append(f'<circle cx="{W - 223:.1f}" cy="{H - 30:.1f}" r="4.5" fill="{pal["prop_tierra"]}"/>')
    parts.append(f'<text x="{W - 214:.1f}" y="{H - 27.8:.1f}" font-size="6.4" fill="{pal["ink"]}">Huerto / Censo</text>')
    parts.append(f'<circle cx="{W - 132:.1f}" cy="{H - 30:.1f}" r="4.5" fill="{pal["prop_casa"]}"/>')
    parts.append(f'<text x="{W - 123:.1f}" y="{H - 27.8:.1f}" font-size="6.4" fill="{pal["ink"]}">Seda / Hoja</text>')
    parts.append(
        f'<line x1="{W - 62:.1f}" y1="{H - 30:.1f}" x2="{W - 46:.1f}" y2="{H - 30:.1f}" stroke="{pal["acequia"]}" stroke-width="1.6"/>'
    )
    parts.append(f'<text x="{W - 42:.1f}" y="{H - 27.8:.1f}" font-size="6.4" fill="{pal["ink"]}">Acequia</text>')
    parts.append("</svg>")

    _escribir_texto_atomico(out_svg_path, "".join(parts))
    return leyenda


def exportar_svg_a_png_300dpi(svg_path: str, png_path: str) -> bool:
    """Renderiza el SVG a PNG 300 DPI usando Typst + PyMuPDF con escritura atómica segura."""
    if (
        not os.path.isfile(svg_path)
        or importlib.util.find_spec("typst") is None
        or importlib.util.find_spec("pymupdf") is None
    ):
        return False
    doc = None
    tmp_png: Path | None = None
    try:
        import pymupdf
        import typst

        with tempfile.TemporaryDirectory() as td:
            dst_svg = os.path.join(td, "mapa.svg")
            Path(dst_svg).write_bytes(Path(svg_path).read_bytes())
            typ_p = os.path.join(td, "map.typ")
            pdf_p = os.path.join(td, "map.pdf")
            Path(typ_p).write_text(
                '#set page(width: 240mm, height: 164mm, margin: 0mm)\n#image("mapa.svg", width: 100%, height: 100%)',
                encoding="utf-8",
            )
            typst.compile(typ_p, output=pdf_p, root=td)
            if not os.path.isfile(pdf_p) or os.path.getsize(pdf_p) < 200:
                print(f"   ⚠️ PDF intermedio vacío al renderizar {svg_path}")
                return False
            doc = pymupdf.open(pdf_p)
            pix = doc[0].get_pixmap(dpi=300, alpha=False)
            destino = Path(png_path)
            destino.parent.mkdir(parents=True, exist_ok=True)
            tmp_png = destino.with_suffix(".tmp.png")
            pix.save(str(tmp_png), output="png")
            if not tmp_png.is_file() or tmp_png.stat().st_size < 500:
                tmp_png.unlink(missing_ok=True)
                print(f"   ⚠️ PNG 300 DPI vacío al exportar {svg_path}")
                return False
            tmp_png.replace(destino)
            tmp_png = None
        return os.path.isfile(png_path) and os.path.getsize(png_path) >= 500
    except Exception as e:
        if tmp_png is not None:
            tmp_png.unlink(missing_ok=True)
        print(f"   ⚠️ No se pudo exportar PNG 300 DPI de {svg_path}: {redactar_secretos(str(e))}")
        return False
    finally:
        if doc is not None:
            doc.close()
