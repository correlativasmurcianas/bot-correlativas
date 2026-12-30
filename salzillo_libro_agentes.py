"""Agentes editoriales del Libro 2 (Francisco Salzillo: Biografía y Catálogo Razonado) — v2.

Novedades v2:
- Especialista `AgenteCronologoReconciliador` (anacronismos, contradicciones de cifras/fechas
  entre capítulos, repeticiones narrativas, falsos «sin facsímil» y coherencia editorial).
- Integración explícita y SEPARADA de `BIBLIOGRAFIA_SECUNDARIA_CITADA` mediante marcas `[B#]`
  (jamás mezcladas con fuentes primarias de archivo `[S#]`).
- Frontera IA estricta con `ecosistema_contratos.construir_prompt_fuente_cerrada()`.
- Protección anti-recorte en el Juez Verificador y rigor estricto sobre la seda.
- Python 3.12+, ruff y Astral ty 1.0 (cero Any / cero # type: ignore).
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import logging
import re
import time
import unicodedata
from collections.abc import Callable, Sequence

import salzillo_grafologia as sg
from ecosistema_contratos import construir_prompt_fuente_cerrada

ETQ_BIBLIO_SECUNDARIA = "BIBLIOGRAFIA_SECUNDARIA_CITADA"

EQUIVALENCIAS_MEDIDAS_XVIII: list[tuple[str, str]] = [
    ("Real de vellón (rs. vn.)", "Unidad monetaria básica de cuenta en la Corona de Castilla en el s. XVIII."),
    ("Maravedí (mrs.)", "Fracción monetaria: 34 maravedíes equivalían a 1 real de vellón."),
    ("Ducado de vellón", "Unidad de cuenta equivalente a 11 reales y 1 maravedí."),
    ("Tahúlla", "Medida agraria tradicional de la huerta de Murcia (~1.118 m²), dividida en 8 ochavas."),
    ("Ochava", "Octava parte de una tahúlla (~140 m²)."),
    ("Braza", "Medida lineal/superficial de deslinde empleada en los repartos y compraventas de huerta."),
    ("Vara castellana", "Unidad lineal de longitud (~0,836 m), dividida en 3 pies o 4 palmos."),
    ("Onza de simiente de seda", "Unidad habitual para medir la semilla de gusano de seda y la hoja de morera comprometida para su cría."),
    ("Barraca con andanas de cama", "Construcción huertana equipada con bastidores superpuestos para la crianza del gusano de seda."),
    ("Censo al quitar / redimible", "Préstamo garantizado sobre casa o tierra con pensión anual perpetua hasta la devolución del principal."),
]

CAPITULOS_PARTE_I: list[tuple[str, str, tuple[int, int], tuple[str, ...]]] = [
    ("p1_origenes", "I. Orígenes y llegada a Murcia: Nicolás Salzillo e Isabel Alcaraz", (1698, 1727), ("nicolas", "alcaraz", "capua", "napoles", "bautismo", "1707", "1727", "particion 1727")),
    ("p1_familia", "II. La casa, el matrimonio y el círculo familiar", (1728, 1756), ("juana", "taibilla", "taivilla", "vallejo", "matrimonio", "dote", "hijas", "dorotea", "josefa", "maria", "hermanos", "patricio", "ines")),
    ("p1_taller", "III. El obrador: discípulos, aprendices y oficios", (1731, 1782), ("roque lopez", "aprendiz", "aprendizaje", "oficial", "taller", "escultor", "retablo", "tallista", "escultura")),
    ("p1_patrimonio_seda", "IV. Casas, huertos, morerales y el misterio de la seda", (1742, 1775), ("casa", "vinader", "santa catalina", "san pedro", "urdienca", "cobatillas", "arboleja", "belchi", "morera", "moreral", "seda", "andana", "barraca", "censo")),
    ("p1_legado", "V. Últimos años, testamento y destino de los bienes", (1776, 1835), ("testamento", "codicilo", "capellania", "herederos", "1783", "capuchinas", "almoneda", "muerte", "entierro", "bienes")),
]

_ABREVS_S18: tuple[tuple[str, str], ...] = (
    (r"\brs\.?\s*vn\.?\b", "reales de vellón"),
    (r"\bmrs\.?\b", "maravedíes"),
    (r"\btt[oº°]\.?\b", "testamento"),
    (r"\bYlle\.?\b", "Ilustre"),
    (r"\bSr\.?\s*D\.?\b", "Sr. D."),
    (r"\bfol\.?\s*v\.?\b", "folio vuelto"),
)

_PATRONES_TICS_IA: tuple[str, ...] = (
    r"\bcabe destacar\b", r"\ben el marco de\b", r"\bresulta revelador\b", r"\bsin lugar a dudas\b",
    r"\bno solo\b[^.]{4,80}\bsino tambien\b", r"\btestigo mudo\b", r"\bcrisol\b", r"\btejido social\b",
    r"\bmarco un antes y un despues\b", r"\b(?:enigm[aá]tic|fascinante|apasionante|imborrable)[oa]s?\b",
    r"\bpiedra angular\b", r"\ben definitiva\b", r"\bcomo no podia ser de otra manera\b",
    r"\bes importante senalar\b", r"\ba lo largo de los siglos\b", r"\bnos encontramos ante\b",
    r"\bpone de manifiesto\b", r"\buna muestra mas de\b", r"\bel tapiz\b", r"\ben resumen\b",
)

_DOCS_PRIORITARIOS_VISION: tuple[str, ...] = (
    "not,2887", "not,9230/3", "not,3961", "not,2785/1", "not,4222", "not,4007",
    "not,2995", "not,2789", "not,2932", "not,2673", "4109", "4107", "3121",
)

_MANUAL_ESTILO_BIOGRAFICO = """VOZ Y OFICIO DE ESCRITOR BIOGRÁFICO DE REFERENCIA:
- Escribe en español literario de alta cultura: sobrio, preciso, evocador y profundamente humano.
- Prosa extensa y documentada (1.200–1.800 palabras en 6–9 párrafos sustanciosos). Prohibido hacer resúmenes telegráficos o apresurados.
- Cada escena debe desplegar los nombres completos, cargos, escribanos, linderos exactos, maravedíes, reales, acequias, calles y fórmulas notariales del dossier.
- Prohibido arrancar párrafos con «En 17XX...» de forma repetitiva. Integra las fechas con naturalidad en el flujo narrativo.
- Prohibido disculparse repetidamente por los vacíos del archivo («el papel calla...», «tampoco existe facsímil...»). Si un documento no tiene imagen o es escueto, se sintetiza con sobriedad sin lamentaciones continuas.
- Jamás inventes sensaciones, pensamientos íntimos, diálogos ni intenciones que no figuren en los protocolos."""


def _mod_opcional(nombre: str) -> object | None:
    if importlib.util.find_spec(nombre) is None:
        return None
    try:
        return importlib.import_module(nombre)
    except Exception:
        return None


def _partial_ratio_seguro(a: str, b: str) -> float:
    rf_mod = _mod_opcional("rapidfuzz.fuzz")
    pr_fn = getattr(rf_mod, "partial_ratio", None) if rf_mod is not None else None
    if callable(pr_fn):
        try:
            return _safe_float(pr_fn(a, b), 0.0)
        except Exception:
            pass
    return 86.0 if (a and a in b) else (85.0 if (len(a) >= 18 and a[:18] in b) else 0.0)


def _safe_int(valor: object, default: int = 0) -> int:
    if isinstance(valor, bool):
        return default
    if isinstance(valor, (int, float)):
        return int(valor)
    m = re.search(r"-?\d+", str(valor or ""))
    return int(m.group(0)) if m is not None else default


def _safe_float(valor: object, default: float = 0.0) -> float:
    if isinstance(valor, bool):
        return default
    if isinstance(valor, (int, float)):
        return float(valor)
    try:
        return float(str(valor or "").replace(",", ".").strip())
    except ValueError:
        return default


def _normalizar_abreviaturas_s18(txt: str) -> str:
    s = str(txt or "")
    for pat, rep in _ABREVS_S18:
        s = re.sub(pat, rep, s, flags=re.I)
    return s


def _limpiar(txt: object) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn"
    ).lower().strip()


def _extraer_json(txt: str) -> dict[str, object] | None:
    return sg._extraer_json(txt)


def _verificar_citas_en_corpus(citas: Sequence[object], corpus_fuente: str) -> list[str]:
    norm_src = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", _limpiar(corpus_fuente)))
    if not norm_src:
        return []
    out: list[str] = []
    vistos: set[str] = set()
    for c in citas:
        raw = re.sub(r"^[«»\"'\s]+|[«»\"'\s]+$", "", str(c or "").strip())
        if len(raw) < 20:
            continue
        cn = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", _limpiar(raw))).strip()
        if not cn or cn in vistos:
            continue
        if (cn in norm_src) or (_partial_ratio_seguro(cn, norm_src) >= 86.0):
            vistos.add(cn)
            out.append(f"«{raw}»")
    return out[:6]


def _extraer_citas_de_prosa(texto: str, corpus_fuente: str) -> list[str]:
    return _verificar_citas_en_corpus(re.findall(r"«([^»]{20,260})»", str(texto or "")), corpus_fuente)


def _sanear_refs_fantasma(
    texto: str, refs_validas: set[str], refs_biblio_validas: set[str] | None = None
) -> str:
    validas_b = refs_biblio_validas or set()
    out = re.sub(
        r"\[([SB]\d{1,3})\]",
        lambda m: (
            m.group(0)
            if (m.group(1) in refs_validas or m.group(1) in validas_b)
            else ""
        ),
        str(texto or ""),
    )
    return re.sub(r"[ \t]{2,}", " ", re.sub(r"[ \t]+([.,;:])", r"\1", out)).strip()


def renumerar_fuentes_citadas(
    texto: str,
    fuentes: list[dict[str, object]],
    *,
    refs_biblio_validas: set[str] | None = None,
) -> tuple[str, list[dict[str, object]]]:
    citadas: list[str] = []
    for m_ref in re.finditer(r"\[(S\d{1,3})\]", str(texto or "")):
        if m_ref.group(1) not in citadas:
            citadas.append(m_ref.group(1))
    if not citadas:
        return texto, fuentes
    mapa_re = {old_r: f"S{ni}" for ni, old_r in enumerate(citadas, start=1)}
    validas_b = refs_biblio_validas or set()

    def _reemplazar(m: re.Match[str]) -> str:
        tag = m.group(1)
        if tag.startswith("S"):
            return f"[{mapa_re[tag]}]" if tag in mapa_re else ""
        if tag.startswith("B") and (not validas_b or tag in validas_b):
            return m.group(0)
        return ""

    prosa_re = re.sub(
        r"[ \t]+([.,;:])",
        r"\1",
        re.sub(r"\[([SB]\d{1,3})\]", _reemplazar, str(texto or "")),
    )
    fuentes_by_ref = {
        str(f["ref"]): f for f in fuentes if f.get("ref")
    }
    usadas = [
        dict(fuentes_by_ref[old_r], ref=mapa_re[old_r])
        for old_r in citadas
        if old_r in fuentes_by_ref
    ]
    return prosa_re.strip(), (usadas if usadas else fuentes)


def auditar_tics_ia(texto: str) -> dict[str, object]:
    t_norm = _limpiar(texto)
    tics = [m.group(0) for pat in _PATRONES_TICS_IA for m in re.finditer(pat, t_norm)]
    pars = [p.strip() for p in str(texto or "").split("\n") if len(p.strip()) > 30]
    arranques_anio = sum(1 for p in pars if re.match(r"^En\s+1[678]\d{2}\b", p))
    primeras_pal = [_limpiar(p.split()[0]) for p in pars if p.split()]
    rep_arr = len(primeras_pal) - len(set(primeras_pal))
    exceso_ger = (
        len(re.findall(r"\b\w{5,}(?:ando|iendo|yendo)\b", t_norm)) / max(1, len(t_norm.split()))
    ) > 0.028
    disculpas_rep = len(
        re.findall(
            r"(?:el papel calla|no existe facsimil|tampoco existe facsimil|tampoco ofrece imagen|"
            r"de nuevo,?\s+el nombre del escribano|guarda silencio)",
            t_norm,
        )
    )
    return {
        "tics": sorted(set(tics)),
        "arranques_anio": arranques_anio,
        "arranques_repetidos": rep_arr,
        "exceso_gerundios": exceso_ger,
        "disculpas_repetidas": disculpas_rep,
        "necesita_pulido": bool(
            tics or arranques_anio >= 3 or rep_arr >= 3 or exceso_ger or disculpas_rep >= 2
        ),
    }


def _detectar_afirmacion_seda_no_probada(texto: str, vinculo_seda_probado: bool) -> bool:
    if vinculo_seda_probado:
        return False
    return bool(
        re.search(
            r"\b(?:usaba|empleaba|utilizaba|destinaba|tej[ií]a|vest[ií]a)\b[^.]{0,90}"
            r"\bseda\b[^.]{0,90}\b(?:tunica|manto|escultur|imagen|paso|vestiment)",
            _limpiar(texto),
            re.I,
        )
    )


def _detectar_biblio_mezclada_como_primaria(texto: str) -> bool:
    """Detecta si el texto cita una referencia `[B#]` fingiendo que es facsímil o protocolo original."""
    return bool(
        re.search(
            r"(?:facs[ií]mil|transcripci[oó]n\s+literal\s+del\s+protocolo|original\s+notarial)\s*[^.]{0,60}\[B\d+\]",
            str(texto or ""),
            re.I,
        )
    )


# ==============================================================================
# BIBLIOGRAFÍA SECUNDARIA CITADA (BLOQUE SEPARADO [B#] — JAMÁS MEZCLADA CON [S#])
# ==============================================================================
def filtrar_biblio_secundaria_para_rango(
    biblio_rows: Sequence[Sequence[object]] | None,
    rango: tuple[int, int],
    keywords: tuple[str, ...] = (),
    max_refs: int = 10,
) -> list[dict[str, str]]:
    """Selecciona referencias etiquetadas `BIBLIOGRAFIA_SECUNDARIA_CITADA` relevantes al capítulo."""
    if not biblio_rows:
        return []
    a0, a1 = rango[0], rango[1]
    kws_norm = [_limpiar(k) for k in keywords if len(str(k).strip()) >= 4]
    out: list[dict[str, str]] = []
    vistas: set[str] = set()
    for r in biblio_rows:
        if len(r) < 10:
            continue
        etq = str(r[9] or "").strip().upper()
        if etq != ETQ_BIBLIO_SECUNDARIA:
            continue
        clave = str(r[0] or "").strip()
        if not clave or clave in vistas:
            continue
        anio_ref = _safe_int(r[1], 0)
        tit = str(r[4] or "").strip()
        resumen = str(r[5] or "").strip()
        sigs_cit = str(r[6] or "").strip()
        txt_norm = _limpiar(f"{tit} {resumen} {sigs_cit}")
        en_rango = (a0 - 2 <= anio_ref <= a1 + 2) if anio_ref > 0 else False
        por_kw = any(kw in txt_norm for kw in kws_norm[:8])
        if not (en_rango or por_kw):
            continue
        vistas.add(clave)
        out.append(
            {
                "ref": f"B{len(out) + 1}",
                "clave_doc": clave,
                "anio": str(anio_ref) if anio_ref > 0 else "s/f",
                "signatura_cita": str(r[2] or "").strip(),
                "fuente_academica": str(r[3] or "ACADEMICO").strip(),
                "titulo": tit[:320],
                "resumen_atribuido": resumen[:1100],
                "signaturas_citadas": sigs_cit[:220],
                "url": str(r[7] or "").strip(),
                "etiqueta": ETQ_BIBLIO_SECUNDARIA,
            }
        )
        if len(out) >= max_refs:
            break
    return out


def construir_bloque_biblio_secundaria(refs_biblio: Sequence[dict[str, str]]) -> str:
    """Genera un bloque editorial estrictamente separado para referencias secundarias `[B#]`."""
    if not refs_biblio:
        return ""
    lineas: list[str] = [
        f"[{ETQ_BIBLIO_SECUNDARIA} — Referencias académicas sobre fondos no digitalizados; NO son transcripción primaria]",
    ]
    for b in refs_biblio:
        sig_extra = f" | Legajos citados: {b['signaturas_citadas']}" if b.get("signaturas_citadas") else ""
        url_extra = f" ({b['url']})" if b.get("url") else ""
        lineas.append(
            f"- [{b['ref']}] [{b['anio']}] ({b['fuente_academica']}) {b['titulo']}{sig_extra}{url_extra}"
        )
    return "\n".join(lineas)


def construir_apendice_bibliografia_secundaria(
    biblio_rows: Sequence[Sequence[object]] | None,
) -> list[dict[str, str]]:
    """Prepara la lista maestra de `BIBLIOGRAFIA_SECUNDARIA_CITADA` para el anexo separado del PDF."""
    if not biblio_rows:
        return []
    out: list[dict[str, str]] = []
    vistos: set[str] = set()
    for r in biblio_rows:
        if len(r) < 10:
            continue
        if str(r[9] or "").strip().upper() != ETQ_BIBLIO_SECUNDARIA:
            continue
        clave = str(r[0] or "").strip()
        if not clave or clave in vistos:
            continue
        vistos.add(clave)
        out.append(
            {
                "anio": str(r[1] or "s/f"),
                "signatura": str(r[2] or "").strip(),
                "fuente": str(r[3] or "ACADEMICO").strip(),
                "titulo": str(r[4] or "").strip()[:300],
                "resumen": str(r[5] or "").strip()[:600],
                "signaturas_citadas": str(r[6] or "").strip()[:220],
                "url": str(r[7] or "").strip(),
                "etiqueta": ETQ_BIBLIO_SECUNDARIA,
            }
        )
    out.sort(key=lambda x: (str(x["anio"] or "9999"), str(x["titulo"])))
    return out


def construir_dossier_seda_y_economia(
    props_rows: Sequence[Sequence[object]],
    obras_rows: Sequence[Sequence[object]],
) -> dict[str, object]:
    casas = huertos = censos = seda_regs = 0
    evidencias_seda: list[dict[str, str]] = []
    tot_reales_props = 0.0
    tot_reales_obras = 0.0
    sigs_vistas: set[tuple[str, str, str, str, str]] = set()
    vistos_ob: set[tuple[str, str, str]] = set()

    for r in props_rows:
        if len(r) < 6:
            continue
        anio = str(r[0] or "").strip()
        sig = str(r[2] or "").strip()
        tb = str(r[4] or "").upper()
        ub = str(r[5] or "").strip()
        imp_lit = str(r[11] if len(r) > 11 else "").strip()
        imp_n = _safe_float(r[12] if len(r) > 12 else 0.0, 0.0)
        obs = str(r[13] if len(r) > 13 else "").strip()
        kp = (
            anio,
            re.sub(r"[^a-z0-9]", "", _limpiar(sig))[:20],
            tb[:10],
            _limpiar(ub)[:20],
            _limpiar(imp_lit)[:16],
        )
        if kp in sigs_vistas:
            continue
        sigs_vistas.add(kp)
        if "CASA" in tb:
            casas += 1
        elif "HUERTO" in tb or "MORERAL" in tb:
            huertos += 1
        elif "CENSO" in tb:
            censos += 1
        if "HERENCIA" not in tb and imp_n > 0:
            tot_reales_props += imp_n
        if any(k in _limpiar(f"{tb} {obs}") for k in ("seda", "hoja de morera", "andana", "simiente", "gusano", "barraca")):
            seda_regs += 1
            evidencias_seda.append(
                {
                    "anio": anio,
                    "sig": sig,
                    "tipo": tb,
                    "ubicacion": ub,
                    "importe": imp_lit,
                    "detalle": obs[:220],
                }
            )

    for r in obras_rows:
        if len(r) < 9:
            continue
        ko = (str(r[0]), str(r[2]), _limpiar(r[4])[:22])
        if ko in vistos_ob:
            continue
        vistos_ob.add(ko)
        tot_reales_obras += _safe_float(r[8], 0.0)

    vinc = any(
        any(x in _limpiar(ev["detalle"]) for x in ("tunica", "manto", "vestid", "imagen", "escultur", "enlienz"))
        for ev in evidencias_seda
    )
    nota = (
        "Los protocolos consultados documentan un vínculo directo entre la seda y las vestimentas escultóricas."
        if vinc
        else (
            "En el corpus notarial consultado consta la compra de hoja de morera para la cría de seda y el arrendamiento de barracas con «andanas de cama»; "
            "sin embargo, ningún protocolo revisado acredita literalmente que esa seda propia se destinara a las vestimentas de sus esculturas. "
            "La hipótesis permanece abierta a futuros inventarios."
        )
    )
    return {
        "casas": casas,
        "huertos_morerales": huertos,
        "censos": censos,
        "registros_seda": seda_regs,
        "reales_propiedades_sumados": round(tot_reales_props),
        "reales_obras_sumados": round(tot_reales_obras),
        "vinculo_seda_escultura_probado": vinc,
        "nota_rigor_seda": nota,
        "evidencias_seda": evidencias_seda,
    }


def extraer_biografias_entorno(
    docs_rows: Sequence[Sequence[object]],
    props_rows: Sequence[Sequence[object]],
    obras_rows: Sequence[Sequence[object]],
) -> list[list[str]]:
    personas_vistas: set[str] = set()
    bloq: list[str] = []
    for r in docs_rows:
        if len(r) >= 9:
            bloq.append(f"[{r[1]}] {r[3]} | Prot: {r[5]} | {r[7]} | {str(r[8])[:650]}")
    for r in props_rows:
        if len(r) >= 6:
            bloq.append(
                f"[{r[0]}] {r[2]} | Partes: {r[3]} | {r[4]} | {r[5]} | {r[13] if len(r) > 13 else ''}"
            )
    for r in obras_rows:
        if len(r) >= 7:
            bloq.append(f"[{r[0]}] {r[2]} | Autor: {r[3]} | Obra: {r[4]} | Comitente: {r[5]}")

    prompt = construir_prompt_fuente_cerrada(
        (
            "Eres historiador prosopográfico del s. XVIII murciano. Extrae con rigor todas las personas "
            "del círculo de Francisco Salzillo (padres, esposa, hijos, hermanos, aprendices, escribanos, comitentes).\n"
            "REGLAS: Cero invención. Marca 'VERIFICAR_FACSIMIL' si el nombre es ambiguo."
        ),
        [("CORPUS_SALZILLO", _normalizar_abreviaturas_s18("\n".join(bloq)), 26000)],
        'SOLO JSON: {"personas":[{"nombre":"...","rol":"PADRE|MADRE|ESPOSA|HIJO_A|HERMANO_A|DISCIPULO_APRENDIZ|ESCRIBANO|COMITENTE|OTRO","anios_documentados":"...","hechos_verificados":"...","signaturas":"...","estado_paleografico":"CONFIRMADO|VERIFICAR_FACSIMIL"}]}',
    )
    raw, prov = sg.llamar_ia_forense(
        prompt, json_mode=True, preferir_distinto_de="gemini/", temperatura=0.0, max_tokens=4200
    )
    filas: list[list[str]] = []
    datos = _extraer_json(raw) or {}
    personas_raw = datos.get("personas")
    for p in (personas_raw if isinstance(personas_raw, list) else []):
        if not isinstance(p, dict) or not str(p.get("nombre") or "").strip():
            continue
        nom = str(p["nombre"]).strip()
        k = _limpiar(nom)
        if k in personas_vistas:
            continue
        personas_vistas.add(k)
        filas.append(
            [
                "PER_" + hashlib.md5(k.encode("utf-8"), usedforsecurity=False).hexdigest()[:8].upper(),
                nom,
                str(p.get("rol") or "OTRO").upper(),
                str(p.get("anios_documentados") or "-"),
                str(p.get("hechos_verificados") or "")[:450],
                str(p.get("signaturas") or "")[:240],
                str(p.get("estado_paleografico") or "CONFIRMADO").upper(),
                prov,
            ]
        )
    return filas


def construir_catalogo_canonico_obras(
    obras_rows: Sequence[Sequence[object]],
    cruces_rows: Sequence[Sequence[object]],
    docs_rows: Sequence[Sequence[object]] | None = None,
) -> list[dict[str, object]]:
    """Construye el catálogo canónico uniendo contratos notariales, cruces hemerográficos y transcripciones."""
    transcripciones_por_sig: dict[str, str] = {}
    for r in docs_rows or ():
        if len(r) >= 9 and r[3]:
            sig_k = _limpiar(re.sub(r",?\s*fol\.?.*$", "", str(r[3]), flags=re.I))
            transcripciones_por_sig.setdefault(sig_k, str(r[8] or ""))

    catalogo: dict[tuple[str, str, str], dict[str, object]] = {}
    for r in obras_rows:
        if len(r) < 7:
            continue
        anio = str(r[0] or "").strip()
        fecha = str(r[1] or "").strip()
        sig = re.sub(r",?\s*fol\.?.*$", "", str(r[2] or "").strip(), flags=re.I).upper()
        autor = str(r[3] or "Francisco Salzillo").strip()
        obra = str(r[4] or "").strip()
        if not obra or _limpiar(obra) in ("[ilegible]", "ilegible"):
            continue
        comitente = str(r[5] or "").strip()
        lugar = str(r[6] or "Murcia").strip()
        imp_lit = str(r[7] if len(r) > 7 else "[ilegible]").strip()
        plazos = str(r[9] if len(r) > 9 else "").strip()
        estado_doc = str(r[10] if len(r) > 10 else "").strip()
        drive_u = str(r[11] if len(r) > 11 else "").strip()

        k_ob = (anio, sig, _limpiar(lugar)[:18])
        if k_ob not in catalogo:
            sig_base_clean = _limpiar(sig)
            contrato_completo = transcripciones_por_sig.get(sig_base_clean, "")
            catalogo[k_ob] = {
                "id_obra": "OBR_" + hashlib.md5(f"{anio}|{sig}|{lugar}".encode("utf-8"), usedforsecurity=False).hexdigest()[:8].upper(),
                "anio": anio,
                "fecha": fecha,
                "signatura": sig,
                "autor": autor,
                "obra": obra,
                "piezas": [obra],
                "comitente": comitente,
                "lugar": lugar,
                "importe_literal": imp_lit,
                "materiales_s18": plazos,
                "estado_doc": estado_doc,
                "drive_url": drive_u,
                "contrato_texto_completo": contrato_completo,
                "cruces_hem": [],
            }
        else:
            piezas_raw = catalogo[k_ob]["piezas"]
            if isinstance(piezas_raw, list) and obra not in piezas_raw:
                piezas_raw.append(obra)
                catalogo[k_ob]["obra"] = f"Conjunto ({len(piezas_raw)} piezas): {str(piezas_raw[0])[:60]}…"
            if not catalogo[k_ob]["drive_url"] and drive_u:
                catalogo[k_ob]["drive_url"] = drive_u

    cruces_ordenados = sorted(
        [
            x
            for x in cruces_rows
            if len(x) >= 11 and str(x[13] if len(x) > 13 else "").upper() != "DESCARTADO"
        ],
        key=lambda x: 0 if str(x[13] if len(x) > 13 else "").upper() == "VALIDADO" else 1,
    )
    for c in cruces_ordenados:
        match_txt = _limpiar(str(c[7] or ""))
        resumen = str(c[10] or "")
        cita = str(c[11] or "")
        norm_c = _limpiar(f"{match_txt} {resumen} {cita}")
        mejor_k: tuple[str, str, str] | None = None
        mejor_sc = 0
        for k_ob, entry in catalogo.items():
            o_norm = _limpiar(entry["obra"])
            sc = int(_partial_ratio_seguro(o_norm[:55], norm_c)) + (
                18 if (str(entry["anio"]) and str(entry["anio"]) in match_txt) else 0
            )
            if sc > mejor_sc:
                mejor_sc = sc
                mejor_k = k_ob
        if mejor_k is not None and mejor_sc >= 72:
            cruces_dst = catalogo[mejor_k]["cruces_hem"]
            if isinstance(cruces_dst, list):
                cruces_dst.append(
                    {
                        "origen": str(c[1]),
                        "anio": str(c[3]),
                        "fecha": str(c[4]),
                        "fuente": str(c[5]),
                        "archivo": str(c[6]),
                        "tags": str(c[9] or ""),
                        "resumen": resumen[:850],
                        "cita": cita[:400],
                        "url": str(c[12] if len(c) > 12 else ""),
                    }
                )

    return sorted(
        catalogo.values(),
        key=lambda x: (_safe_int(x["anio"], 9999), str(x["signatura"])),
    )


def _elegir_urls_facsimil_prioritarias(fuentes: Sequence[dict[str, object]], max_urls: int = 2) -> list[str]:
    cands = [
        f
        for f in fuentes
        if str(f.get("url") or "").startswith("http")
        and "drive.google.com" in str(f.get("url") or "")
    ]
    prios: list[str] = []
    resto: list[str] = []
    for f in cands:
        u = str(f["url"])
        if any(p in _limpiar(f.get("sig", "")) for p in _DOCS_PRIORITARIOS_VISION):
            if u not in prios:
                prios.append(u)
        elif u not in resto:
            resto.append(u)
    return (prios + resto)[:max_urls]


ESTADO_ERROR_IA_REINTENTAR = "ERROR_IA_REINTENTAR"
_LOGGER = logging.getLogger(__name__)


def reintentar_ia(
    documento: object,
    max_intentos: int = 3,
    *,
    procesador: Callable[[object], object] | None = None,
    backoff_base: float = 1.0,
) -> dict[str, object]:
    """Reintenta el procesamiento IA de un documento en ERROR_IA_REINTENTAR con back-off exponencial."""
    total_max = max(1, int(max_intentos))
    intentos: list[dict[str, object]] = []
    ultimo_error = ""

    for intento in range(1, total_max + 1):
        espera = round(backoff_base * (2 ** (intento - 1)), 3) if intento > 1 else 0.0
        if espera > 0.0:
            time.sleep(espera)

        _LOGGER.info(
            "Reintento IA %d/%d para documento (espera=%.3fs)",
            intento,
            total_max,
            espera,
        )

        if procesador is None:
            intentos.append(
                {
                    "intento": intento,
                    "espera_seg": espera,
                    "ok": False,
                    "error": "procesador_no_configurado",
                }
            )
            ultimo_error = "procesador_no_configurado"
            continue

        try:
            resultado = procesador(documento)
            exito = bool(resultado) if isinstance(resultado, bool) else resultado is not None
            intentos.append(
                {
                    "intento": intento,
                    "espera_seg": espera,
                    "ok": exito,
                    "error": "" if exito else "resultado_vacio",
                }
            )
            if exito:
                if isinstance(documento, dict):
                    documento["estado"] = "OK"
                    documento["intentos_ia"] = intentos
                return {
                    "ok": True,
                    "estado": "OK",
                    "intentos_realizados": intento,
                    "intentos": intentos,
                    "resultado": resultado,
                }
            ultimo_error = "resultado_vacio"
        except Exception as exc:
            ultimo_error = f"{type(exc).__name__}: {exc}"
            _LOGGER.warning(
                "Fallo en reintento IA %d/%d: %s",
                intento,
                total_max,
                ultimo_error,
            )
            intentos.append(
                {
                    "intento": intento,
                    "espera_seg": espera,
                    "ok": False,
                    "error": ultimo_error,
                }
            )

    if isinstance(documento, dict):
        documento["estado"] = ESTADO_ERROR_IA_REINTENTAR
        documento["intentos_ia"] = intentos

    return {
        "ok": False,
        "estado": ESTADO_ERROR_IA_REINTENTAR,
        "intentos_realizados": len(intentos),
        "intentos": intentos,
        "error": ultimo_error,
    }


def _asignar_documento_a_capitulo(anio: int, tipo_f: str, texto_clean: str, cat_doc: str) -> str:
    """Clasificación única determinista: evita que un mismo documento se cuente en 4 capítulos."""
    sin_avisos = re.sub(r"\[aviso_folios_pendientes:[^\]]*\]", " ", texto_clean, flags=re.I)
    if 0 < anio <= 1727:
        return "p1_origenes"
    if anio >= 1776 or "testamento" in sin_avisos or "codicilo" in cat_doc.lower() or "herederos" in cat_doc.lower():
        return "p1_legado"
    if any(
        k in sin_avisos
        for k in ("morera", "moreral", "seda", "andana", "barraca", "urdienca", "cobatillas", "belchi", "arboleja")
    ) or ("casa" in sin_avisos and any(k in sin_avisos for k in ("censo", "redimible", "almoneda"))):
        return "p1_patrimonio_seda"
    if any(k in sin_avisos for k in ("escultor", "retablo", "aprendiz", "aprendizaje", "oficial", "roque lopez")) or tipo_f == "OBRA":
        return "p1_taller"
    if any(
        k in sin_avisos
        for k in ("matrimonio", "dote", "arras", "taibilla", "taivilla", "vallejo", "hija", "dorotea", "josefa", "patricio", "ines")
    ):
        return "p1_familia"
    return "p1_familia" if anio <= 1756 else "p1_patrimonio_seda"


class AgenteNarradorSalzillo:
    """Narrador Biográfico de gran aliento (1.200–1.800 palabras) en fuente cerrada."""

    def _planificar_escenas(
        self,
        cap_titulo: str,
        dossier_txt: str,
        continuidad_previa: str,
        hechos_ya_narrados: list[str],
    ) -> str:
        hechos_prev_txt = "; ".join(hechos_ya_narrados[:12]) if hechos_ya_narrados else "Ninguno"
        prompt = construir_prompt_fuente_cerrada(
            (
                f"Eres el Director Editorial de la Biografía Documental de Francisco Salzillo. "
                f"Diseña la ESCALETA en 2 MOVIMIENTOS NARRATIVOS para «{cap_titulo}».\n"
                f"REGLA CRÍTICA DE NO-REPETICIÓN: NO repitas como novedad estos hechos ya contados:\n{hechos_prev_txt}\n\n"
                "Define: 1) Escena de apertura (lugar, escribano, fecha exacta). 2) Movimiento 1 (hechos centrales conectando [S#]). "
                "3) Movimiento 2 (detalles notariales, cifras, linderos o precios concretos). 4) Párrafo puente al siguiente capítulo."
            ),
            [
                ("CONTINUIDAD_PREVIA", continuidad_previa, 450),
                ("DOSSIER_DISPONIBLE", dossier_txt, 14000),
            ],
            "Devuelve únicamente la escaleta en texto claro.",
        )
        esc, _ = sg.llamar_ia_forense(
            prompt, json_mode=False, preferir_distinto_de="gemini/", temperatura=0.15, max_tokens=700
        )
        return esc.strip()

    def _pulir_estilo_humano(
        self, prosa: str, audit: dict[str, object], refs_validas: list[str]
    ) -> tuple[str, str]:
        probs: list[str] = []
        tics_raw = audit.get("tics")
        if isinstance(tics_raw, list) and tics_raw:
            probs.append("muletillas IA: " + ", ".join(str(t) for t in tics_raw))
        arr_a = _safe_int(audit.get("arranques_anio"), 0)
        if arr_a >= 3:
            probs.append(f"{arr_a} párrafos arrancan con 'En 17XX...'")
        if _safe_int(audit.get("arranques_repetidos"), 0) >= 3:
            probs.append("arranques repetitivos")
        if bool(audit.get("exceso_gerundios")):
            probs.append("exceso de gerundios")
        if _safe_int(audit.get("disculpas_repetidas"), 0) >= 2:
            probs.append("disculpas archivísticas repetitivas")

        pulido, prov = sg.llamar_ia_forense(
            f"Eres corrector de estilo de libros históricos de referencia. Elimina SOLO estos defectos de redacción: {'; '.join(probs)}.\n"
            f"Conserva intactas todas las fechas, cifras en reales/maravedíes, nombres, citas « » y etiquetas [{', '.join(refs_validas[:22])}]. "
            "Devuelve SOLO la prosa en párrafos continuos (sin títulos):\n\n" + prosa,
            json_mode=False,
            preferir_distinto_de="gemini/",
            temperatura=0.25,
            max_tokens=4200,
        )
        pulido = pulido.strip()
        ok_largo = len(pulido.split()) >= max(350, int(len(prosa.split()) * 0.78))
        return (pulido if ok_largo else prosa), prov

    def redactar_capitulo_biografico(
        self,
        cap_id: str,
        cap_titulo: str,
        rango: tuple[int, int],
        keywords: tuple[str, ...],
        docs_rows: Sequence[Sequence[object]],
        props_rows: Sequence[Sequence[object]],
        obras_rows: Sequence[Sequence[object]],
        dossier_seda: dict[str, object],
        continuidad_previa: str = "",
        personajes_ya_presentados: list[str] | None = None,
        hechos_ya_narrados: list[str] | None = None,
        biblio_secundaria_rows: Sequence[Sequence[object]] | None = None,
    ) -> dict[str, object]:
        fuentes: list[dict[str, object]] = []
        claves_f_vistas: set[tuple[str, str, str]] = set()
        a0, a1 = rango[0], rango[1]

        def _rec(tipo_f: str, anio: str, sig: str, txt: str, url: str = "") -> None:
            k_ded = (tipo_f, str(anio).strip(), _limpiar(sig)[:28])
            if k_ded in claves_f_vistas:
                return
            claves_f_vistas.add(k_ded)
            fuentes.append(
                {
                    "ref": f"S{len(fuentes) + 1}",
                    "tipo": tipo_f,
                    "anio": anio,
                    "sig": sig,
                    "url": url,
                    "texto": _normalizar_abreviaturas_s18(txt),
                }
            )

        for r in docs_rows:
            if len(r) < 9:
                continue
            # Salvaguarda extra: nunca incorporar bibliografía secundaria en [S#]
            grado_doc = str(r[12] if len(r) > 12 else "").upper()
            if ETQ_BIBLIO_SECUNDARIA in grado_doc:
                continue
            if any(ESTADO_ERROR_IA_REINTENTAR in str(c).upper() for c in r):
                res_reintento = reintentar_ia(r, max_intentos=3, backoff_base=0.0)
                _LOGGER.info(
                    "Documento %s en %s: intentos=%s estado=%s",
                    r[3] if len(r) > 3 else "sin_signatura",
                    ESTADO_ERROR_IA_REINTENTAR,
                    res_reintento.get("intentos_realizados"),
                    res_reintento.get("estado"),
                )
            y = _safe_int(r[1], 0)
            todo_txt = _limpiar(f"{r[5]} {r[6]} {r[7]} {str(r[8])[:2500]}")
            cat_doc = str(r[6] or "")
            cap_destino = _asignar_documento_a_capitulo(y, "PROTOCOLO", todo_txt, cat_doc)
            if cap_destino == cap_id or (a0 <= y <= a1 and any(kw in todo_txt for kw in keywords[:4])):
                url_d = str(r[11] if len(r) > 11 else "").strip()
                est_fac = (
                    "SÍ"
                    if url_d
                    else (
                        "NO_DISPONIBLE_SOLO_CATALOGO"
                        if "CATALOGO_SIN_IMAGEN" in grado_doc
                        else "PENDIENTE_DESCARGA"
                    )
                )
                _rec(
                    "PROTOCOLO",
                    str(r[1]),
                    str(r[3]),
                    f"Fecha: {r[2]} | Escribano: {r[4]} | Otorgantes: {r[5]} | FACSIMIL: {est_fac} | Asunto: {r[7]}\n"
                    f"TRANSCRIPCIÓN:\n{str(r[8])}\nCitas: {r[9] if len(r) > 9 else ''}",
                    url_d,
                )

        for r in props_rows:
            if len(r) < 12:
                continue
            y = _safe_int(r[0], 0)
            todo_txt = _limpiar(f"{r[3]} {r[4]} {r[5]} {r[6]} {r[13] if len(r) > 13 else ''}")
            cap_destino = _asignar_documento_a_capitulo(y, "PROPIEDAD", todo_txt, str(r[4] or ""))
            if cap_destino == cap_id or (a0 <= y <= a1 and cap_id in ("p1_patrimonio_seda", "p1_legado")):
                url_d = str(r[14] if len(r) > 14 else "").strip()
                _rec(
                    "PROPIEDAD",
                    str(r[0]),
                    str(r[2]),
                    f"Bien: {r[4]} | Ubicación: {r[5]} ({r[6]}) | Otorgantes: {r[3]} | Extensión: {r[10]} | "
                    f"Importe: {r[11]} | FACSIMIL: {'SÍ' if url_d else 'PENDIENTE'}\nDetalle: {r[13] if len(r) > 13 else ''}",
                    url_d,
                )

        for r in obras_rows:
            if len(r) < 8:
                continue
            y = _safe_int(r[0], 0)
            todo_txt = _limpiar(f"{r[3]} {r[4]} {r[5]} {r[6]}")
            cap_destino = _asignar_documento_a_capitulo(y, "OBRA", todo_txt, "")
            if cap_destino == cap_id or (a0 <= y <= a1 and cap_id == "p1_taller"):
                url_d = str(r[11] if len(r) > 11 else "").strip()
                _rec(
                    "OBRA",
                    str(r[0]),
                    str(r[2]),
                    f"Autor: {r[3]} | Obra: {r[4]} | Comitente: {r[5]} | Lugar: {r[6]} | Precio: {r[7]} | "
                    f"Condiciones: {r[9] if len(r) > 9 else ''}",
                    url_d,
                )

        refs_biblio = filtrar_biblio_secundaria_para_rango(biblio_secundaria_rows, rango, keywords=keywords)
        bloque_biblio = construir_bloque_biblio_secundaria(refs_biblio)
        refs_b_validas = {b["ref"] for b in refs_biblio}

        if not fuentes and not refs_biblio:
            return {
                "cap_id": cap_id,
                "titulo": cap_titulo,
                "texto": "",
                "citas": [],
                "fuentes": [],
                "biblio_secundaria": [],
                "bloque_biblio_secundaria": "",
                "prov": "",
                "sin_fuentes": True,
                "urls_facsimil_juez": [],
            }

        fuentes_sel = fuentes[:22]
        refs_validas = {str(f["ref"]) for f in fuentes_sel}
        dossier_txt = "\n\n".join(
            f"[{f['ref']} | {f['tipo']} | {f['anio']} | {f['sig']}]\n{f['texto']}" for f in fuentes_sel
        )
        biblio_prompt_txt = "\n\n".join(
            f"[{b['ref']} | {ETQ_BIBLIO_SECUNDARIA} | {b['anio']} | {b['fuente_academica']}]\n"
            f"Título: {b['titulo']}\nSignaturas citadas: {b['signaturas_citadas'] or 'no indicadas'}\n"
            f"Síntesis atribuida: {b['resumen_atribuido']}"
            for b in refs_biblio
        )
        escaleta = self._planificar_escenas(
            cap_titulo, dossier_txt or biblio_prompt_txt, continuidad_previa, hechos_ya_narrados or []
        )
        extra_seda = (
            f"\nDICTAMEN OBLIGATORIO SOBRE LA SEDA:\n{dossier_seda.get('nota_rigor_seda', '')}"
            if "seda" in cap_id
            else ""
        )
        ya_pres = ", ".join((personajes_ya_presentados or [])[:15])

        bloques_ext: list[tuple[str, str, int]] = []
        if dossier_txt:
            bloques_ext.append(("DOSSIER_FUENTES_PRIMARIAS_S", dossier_txt, 32000))
        if biblio_prompt_txt:
            bloques_ext.append(("BIBLIOGRAFIA_SECUNDARIA_CITADA_B", biblio_prompt_txt, 8000))
        if continuidad_previa:
            bloques_ext.append(("CONTINUIDAD_CAP_ANTERIOR", continuidad_previa, 500))
        if escaleta:
            bloques_ext.append(("ESCALETA", escaleta, 1800))

        regla_biblio = (
            "\n4. SEPARACIÓN BIBLIOGRÁFICA OBLIGATORIA: las etiquetas [B1], [B2]... pertenecen a BIBLIOGRAFIA_SECUNDARIA_CITADA "
            "(fondos no digitalizados o estudios académicos). Si mencionas un dato procedente de [B#], atribúyelo explícitamente "
            "(«según la bibliografía secundaria citada [B#]…»). JAMÁS presentes un dato [B#] como facsímil o transcripción primaria [S#]."
            if refs_biblio
            else ""
        )

        prompt_pluma = construir_prompt_fuente_cerrada(
            (
                f"Redacta el capítulo «{cap_titulo}» ({a0}–{a1}) de una biografía histórica documental de Francisco Salzillo.\n"
                f"{_MANUAL_ESTILO_BIOGRAFICO}\n"
                "EXTENSIÓN: 1.200–1.800 palabras en 6–9 párrafos continuos y densos. Prohibido hacer un resumen corto.\n"
                + (f"\nPERSONAJES YA PRESENTADOS (no repetir presentaciones):\n{ya_pres}\n" if ya_pres else "")
                + f"{extra_seda}\n"
                "REGLAS INQUEBRANTABLES:\n"
                "1. Cero invención: cada dato, fecha, nombre, cifra en reales/maravedíes, lindero o cita « » debe figurar en el DOSSIER.\n"
                "2. Cada dato primario importante debe llevar su marca de fuente discreta [S1], [S2]... en el texto.\n"
                "3. En materia de seda: no afirmes que su seda propia se usó en vestimentas escultóricas sin prueba literal expresa."
                + regla_biblio
            ),
            bloques_ext,
            "Devuelve ÚNICAMENTE la prosa narrativa completa y extensa (sin listas, sin títulos de sección, sin JSON).",
        )

        prosa, prov_w = sg.llamar_ia_forense(
            prompt_pluma, json_mode=False, temperatura=0.38, max_tokens=4400
        )
        prosa = _sanear_refs_fantasma(
            re.sub(r"^#+\s*.*$", "", prosa or "", flags=re.M).strip(),
            refs_validas,
            refs_b_validas,
        )
        audit = auditar_tics_ia(prosa)
        prov_pul = ""
        if prosa and bool(audit.get("necesita_pulido")):
            prosa, prov_pul = self._pulir_estilo_humano(
                prosa, audit, sorted(refs_validas | refs_b_validas)
            )
            prosa = _sanear_refs_fantasma(prosa, refs_validas, refs_b_validas)

        tics_raw = audit.get("tics")
        return {
            "cap_id": cap_id,
            "titulo": cap_titulo,
            "texto": prosa,
            "citas": _extraer_citas_de_prosa(prosa, dossier_txt),
            "fuentes": fuentes_sel,
            "biblio_secundaria": refs_biblio,
            "bloque_biblio_secundaria": bloque_biblio,
            "dossier_txt": dossier_txt,
            "prov": f"{prov_w}" + (f"→pulido:{prov_pul}" if prov_pul else ""),
            "sin_fuentes": False,
            "tics_detectados": list(tics_raw) if isinstance(tics_raw, list) else [],
            "urls_facsimil_juez": _elegir_urls_facsimil_prioritarias(fuentes_sel, max_urls=2),
        }


class AgenteCronologoReconciliador:
    """Especialista Cronólogo & Reconciliador Inter-Capítulos (Parte I completa)."""

    def auditar_y_reconciliar(
        self,
        capitulos: Sequence[dict[str, object]],
        *,
        vinculo_seda_probado: bool = False,
        usar_ia: bool = True,
    ) -> dict[str, object]:
        """Detecta anacronismos, contradicciones cruzadas, repeticiones y saltos cronológicos."""
        anacronismos: list[str] = []
        contradicciones: list[str] = []
        repeticiones: list[str] = []
        alertas_facsimil: list[str] = []
        alertas_biblio: list[str] = []

        # Índice cruzado de importes por signatura notarial citada en varios capítulos
        importes_por_sig: dict[str, list[tuple[str, str]]] = {}
        frases_vistas: dict[str, str] = {}

        for cap in capitulos:
            cid = str(cap.get("cap_id") or "")
            tit = str(cap.get("titulo") or cid)
            txt = str(cap.get("texto") or "").strip()
            if not txt:
                continue
            txt_l = _limpiar(txt)
            fuentes_raw = cap.get("fuentes")
            fuentes = [f for f in fuentes_raw if isinstance(f, dict)] if isinstance(fuentes_raw, list) else []

            # 1) Anacronismos biográficos deterministas
            for m_nic in re.finditer(
                r"\bnicol[aá]s\s+sal[czr]illo\b[^.]{0,100}\b(172[89]|17[3-9]\d|18\d{2})\b",
                txt_l,
            ):
                ctx = txt_l[max(0, m_nic.start() - 50) : min(len(txt_l), m_nic.end() + 50)]
                if not any(k in ctx for k in ("difunt", "muert", "fallec", "viud", "herenci", "particion", "testament", "hijo de")):
                    anacronismos.append(
                        f"[{cid}] Posible anacronismo Nicolás Salzillo (m. 1727) citado junto a {m_nic.group(1)} sin aclarar difunto/herencia."
                    )

            for m_fr_pre in re.finditer(
                r"\bfrancisco\s+sal[czr]illo\b[^.]{0,80}\b(170[7-9]|171\d|172[0-4])\b",
                txt_l,
            ):
                ctx = txt_l[max(0, m_fr_pre.start() - 45) : min(len(txt_l), m_fr_pre.end() + 45)]
                if any(k in ctx for k in ("contrato", "escritura", "otorgo", "escultor titular", "vendio", "compro")) and not any(
                    k in ctx for k in ("bautism", "naci", "menor", "hijo", "padre", "nicolas")
                ):
                    anacronismos.append(
                        f"[{cid}] Posible anacronismo: Francisco Salzillo (n. 1707) actuando como adulto en {m_fr_pre.group(1)}."
                    )

            for m_fr_post in re.finditer(
                r"\bfrancisco\s+sal[czr]illo\b[^.]{0,80}\b(178[4-9]|179\d|18[0-3]\d)\b",
                txt_l,
            ):
                ctx = txt_l[max(0, m_fr_post.start() - 50) : min(len(txt_l), m_fr_post.end() + 50)]
                if any(k in ctx for k in ("otorgo", "firmo", "escultio", "prometio", "comparecio")) and not any(
                    k in ctx for k in ("hereder", "difunt", "testament", "inventario", "almoneda", "post-mortem", "fallec")
                ):
                    anacronismos.append(
                        f"[{cid}] Posible anacronismo: Francisco Salzillo (m. 1783) otorgando acto en {m_fr_post.group(1)}."
                    )

            # 2) Falsas afirmaciones de "sin facsímil" cuando las fuentes citadas SÍ tienen Drive URL
            tiene_drive_citado = any("drive.google.com" in str(f.get("url") or "") for f in fuentes)
            if tiene_drive_citado and re.search(
                r"\b(?:no\s+existe\s+facs[ií]mil|carece\s+de\s+facs[ií]mil|sin\s+ning[uú]n\s+facs[ií]mil)\b",
                txt_l,
            ):
                alertas_facsimil.append(
                    f"[{cid}] «{tit}» niega la existencia de facsímil pero contiene fuente(s) con enlace Drive."
                )

            # 3) Control de seda no probada y mezcla indebida de [B#]
            if _detectar_afirmacion_seda_no_probada(txt, vinculo_seda_probado):
                contradicciones.append(
                    f"[{cid}] Afirmación no probada sobre uso de seda propia en esculturas."
                )
            if _detectar_biblio_mezclada_como_primaria(txt):
                alertas_biblio.append(
                    f"[{cid}] Referencia [B#] de {ETQ_BIBLIO_SECUNDARIA} presentada junto a fórmula de facsímil/original primario."
                )

            # 4) Índice cruzado de importes por signatura NOT,xxxx
            for m_sig in re.finditer(
                r"\b(NOT,\d+(?:/\d+)?)\b[^.\n]{0,120}?(\d{1,3}(?:[.,]\d{3})*|\d{2,6})\s*reales",
                txt,
                re.I,
            ):
                sig_k = m_sig.group(1).upper()
                val_norm = re.sub(r"[.,]", "", m_sig.group(2))
                importes_por_sig.setdefault(sig_k, []).append((cid, val_norm))

            # 5) Repetición de frases largas entre capítulos distintos
            for frase in re.split(r"[.!?;\n]+", txt):
                fn = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", _limpiar(frase))).strip()
                if len(fn) < 75:
                    continue
                if fn in frases_vistas and frases_vistas[fn] != cid:
                    repeticiones.append(
                        f"[{frases_vistas[fn]} ↔ {cid}] Frase repetida: «{frase.strip()[:120]}…»"
                    )
                else:
                    frases_vistas[fn] = cid

        # Verificar contradicciones de importe para la misma signatura entre capítulos
        for sig_k, entradas in importes_por_sig.items():
            valores = sorted({v for _, v in entradas})
            caps_env = sorted({c for c, _ in entradas})
            if len(valores) > 1 and len(caps_env) > 1:
                contradicciones.append(
                    f"Importes divergentes para {sig_k} entre capítulos {caps_env}: {valores} reales."
                )

        hallazgos_det = (
            anacronismos + contradicciones + repeticiones + alertas_facsimil + alertas_biblio
        )
        notas_ia = ""
        sugerencias_puente: list[dict[str, str]] = []
        dictamen = "COHERENTE" if not hallazgos_det else (
            "CONTRADICCION" if (anacronismos or contradicciones) else "OBSERVACIONES"
        )
        prov_reconc = "determinista"

        if usar_ia and capitulos:
            resumenes_caps = "\n\n".join(
                f"=== {c.get('cap_id')} | {c.get('titulo')} ===\n"
                f"Inicio: {str(c.get('texto') or '')[:900]}\n"
                f"Cierre: {str(c.get('texto') or '')[-650:]}"
                for c in capitulos
                if str(c.get("texto") or "").strip()
            )
            alerta_txt = "\n".join(f"- {h}" for h in hallazgos_det[:20]) or "(Ninguna alerta determinista)"
            prompt = construir_prompt_fuente_cerrada(
                (
                    "Eres el ESPECIALISTA CRONÓLOGO Y RECONCILIADOR INTER-CAPÍTULOS de una biografía documental de Francisco Salzillo.\n"
                    "Revisa la continuidad temporal, los saltos entre capítulos, las contradicciones de nombres/cifras/parentescos "
                    "y las repeticiones narrativas.\n"
                    "REGLA ABSOLUTA: Cero invención. Si dos capítulos discrepan, señálalo para cotejar con la signatura primaria [S#]."
                ),
                [
                    ("ALERTAS_DETERMINISTAS", alerta_txt, 3000),
                    ("CAPITULOS_INICIO_Y_CIERRE", resumenes_caps, 14000),
                ],
                'SOLO JSON: {"dictamen":"COHERENTE|OBSERVACIONES|CONTRADICCION","notas_editoriales":"...","conflictos_adicionales":["..."],"frases_puente":[{"desde":"p1_...","hacia":"p1_...","sugerencia":"..."}]}',
            )
            raw, prov_ia = sg.llamar_ia_forense(
                prompt,
                json_mode=True,
                preferir_distinto_de="gemini/",
                temperatura=0.0,
                max_tokens=2000,
            )
            if prov_ia:
                prov_reconc = f"determinista+{prov_ia}"
            di = _extraer_json(raw)
            if isinstance(di, dict):
                dic_ia = str(di.get("dictamen") or "").upper()
                if dic_ia == "CONTRADICCION" or (dic_ia == "OBSERVACIONES" and dictamen == "COHERENTE"):
                    dictamen = dic_ia
                notas_ia = str(di.get("notas_editoriales") or "").strip()
                conf_ad = di.get("conflictos_adicionales")
                if isinstance(conf_ad, list):
                    for cf in conf_ad[:10]:
                        cs = str(cf or "").strip()
                        if cs and cs not in contradicciones:
                            contradicciones.append(f"[IA] {cs}")
                fp_raw = di.get("frases_puente")
                if isinstance(fp_raw, list):
                    for fp in fp_raw[:6]:
                        if isinstance(fp, dict):
                            sugerencias_puente.append(
                                {
                                    "desde": str(fp.get("desde") or ""),
                                    "hacia": str(fp.get("hacia") or ""),
                                    "sugerencia": str(fp.get("sugerencia") or ""),
                                }
                            )

        return {
            "dictamen": dictamen,
            "anacronismos": anacronismos[:20],
            "contradicciones": contradicciones[:20],
            "repeticiones": repeticiones[:20],
            "alertas_facsimil": alertas_facsimil[:10],
            "alertas_biblio": alertas_biblio[:10],
            "notas_editoriales": notas_ia[:1200],
            "frases_puente": sugerencias_puente,
            "proveedor": prov_reconc,
        }


class AgenteHistoriadorMaterialObra:
    """Redacta la biografía material de cada escultura cruzando contrato s. XVIII con hemeroteca."""

    def redactar_ficha_obra(self, obra_cat: dict[str, object]) -> dict[str, object]:
        cruces_raw = obra_cat.get("cruces_hem")
        cruces_list = [c for c in cruces_raw if isinstance(c, dict)] if isinstance(cruces_raw, list) else []
        cruces_txt = (
            "\n".join(
                f"- [{c.get('anio') or 's/f'}] ({c.get('fuente')} / {c.get('archivo')}) Tags: {c.get('tags')}\n"
                f"  Extracto: {c.get('resumen')}\n  Cita: {c.get('cita')}"
                for c in cruces_list[:12]
            )
            or "(Sin noticias cruzadas aún en Hemeroteca.)"
        )
        contrato_full = (
            str(obra_cat.get("contrato_texto_completo") or obra_cat.get("materiales_s18") or "[no especificado]")
        )
        meta_obra = (
            f"Obra: {obra_cat['obra']}\nFecha: {obra_cat['fecha'] or obra_cat['anio']}\n"
            f"Autor: {obra_cat['autor']}\nComitente: {obra_cat['comitente']}\n"
            f"Lugar de destino: {obra_cat['lugar']}\nPrecio acordado: {obra_cat['importe_literal']}\n"
            f"Signatura: {obra_cat['signatura']}"
        )

        prompt = construir_prompt_fuente_cerrada(
            (
                f"Eres Historiador Material de Escultura Barroca.\n{_MANUAL_ESTILO_BIOGRAFICO}\n"
                "1. Cero invención: si un aspecto no consta, escribe «No documentado en el corpus consultado».\n"
                "2. En 'narrativa_material' redacta 3–4 párrafos ricos conectando su entrega en el s. XVIII con su devenir posterior."
            ),
            [
                ("METADATOS_OBRA", meta_obra, 1200),
                ("CONTRATO_S18", _normalizar_abreviaturas_s18(contrato_full), 14000),
                ("HEMEROTECA_POSTERIOR", cruces_txt, 12000),
            ],
            'SOLO JSON: {"narrativa_material":"...","entrega_original_s18":"...","transformaciones_posteriores":"...","incidentes_guerra_restauraciones":"...","paradero_actual":"...","citas_literales":["..."]}',
        )
        raw, prov = sg.llamar_ia_forense(prompt, json_mode=True, temperatura=0.20, max_tokens=3400)
        d = _extraer_json(raw) or {}
        narr = str(d.get("narrativa_material") or "").strip()
        audit = auditar_tics_ia(narr)
        tics_raw = audit.get("tics")
        if narr and isinstance(tics_raw, list) and tics_raw:
            n2, _ = sg.llamar_ia_forense(
                f"Elimina SOLO las muletillas IA ({', '.join(str(t) for t in tics_raw)}). Mantén todas las fechas, cifras, nombres y citas intactas:\n"
                + narr,
                json_mode=False,
                preferir_distinto_de="gemini/",
                temperatura=0.15,
                max_tokens=1800,
            )
            if len(n2.split()) >= max(60, int(len(narr.split()) * 0.75)):
                narr = n2.strip()

        citas_raw = d.get("citas_literales")
        citas_seq: list[object] = citas_raw if isinstance(citas_raw, list) else []
        return {
            "narrativa": narr,
            "entrega_s18": str(d.get("entrega_original_s18") or "No documentado en el corpus consultado.").strip(),
            "transformaciones": str(d.get("transformaciones_posteriores") or "No documentado en el corpus consultado.").strip(),
            "guerra_restauraciones": str(d.get("incidentes_guerra_restauraciones") or "No documentado en el corpus consultado.").strip(),
            "paradero": str(d.get("paradero_actual") or "No documentado en el corpus consultado.").strip(),
            "citas": _verificar_citas_en_corpus(
                citas_seq, f"{obra_cat['obra']} {contrato_full} {cruces_txt}"
            ),
            "prov": prov,
        }


class AgenteJuezSalzillo:
    """Juez Verificador Supremo con visión obligatoria, fuente cerrada y protección anti-recorte."""

    def auditar_texto(
        self,
        titulo: str,
        texto_borrador: str,
        dossier_fuentes: str,
        modelo_redactor: str = "",
        imgs_facsimil: list[bytes] | None = None,
        vinculo_seda_probado: bool = False,
        bloque_biblio_secundaria: str = "",
    ) -> dict[str, object]:
        if not texto_borrador.strip():
            return {"dictamen": "OBSERVACIONES", "notas": "Texto vacío.", "texto_corregido": "", "vision_usada": False}

        imgs_ok = [b for b in (imgs_facsimil or []) if b][:2]
        alerta_seda = _detectar_afirmacion_seda_no_probada(texto_borrador, vinculo_seda_probado)
        alerta_bib = _detectar_biblio_mezclada_como_primaria(texto_borrador)

        bloques_juez: list[tuple[str, str, int]] = [
            ("FUENTES_PRIMARIAS_VERIFICABLES", dossier_fuentes, 24000),
        ]
        if bloque_biblio_secundaria.strip():
            bloques_juez.append(("BIBLIOGRAFIA_SECUNDARIA_CITADA_SEPARADA", bloque_biblio_secundaria, 5000))
        bloques_juez.append(("BORRADOR_A_AUDITAR", texto_borrador, 9500))

        prompt = construir_prompt_fuente_cerrada(
            (
                f"Eres el JUEZ VERIFICADOR SUPREMO de la Obra Biográfica de Francisco Salzillo (100 % fuente cerrada).\n"
                f"Audita «{titulo}» contra las FUENTES LITERALES COMPLETAS"
                f"{' Y LAS IMÁGENES DEL FACSIMIL ORIGINAL ADJUNTAS (la tinta manda sobre el texto)' if imgs_ok else ''}.\n\n"
                "CRITERIOS DE JUICIO:\n"
                "1. Cero invención: corrige o elimina cualquier fecha, cifra en reales/maravedíes, tahúlla, parentesco o cita « » ausente del dossier/imagen.\n"
                "2. Prohibido decir que falta el facsímil si el dossier indica FACSIMIL: SÍ.\n"
                "3. Prohibido afirmar uso propio de seda en esculturas sin prueba literal.\n"
                "4. PRESERVA LA PROSA EXTENSA Y CONTINUA y todas sus referencias [S#] y [B#] válidas (prohibido resumir o recortar párrafos documentados).\n"
                "5. Si se cita [B#], debe constar claramente como bibliografía secundaria citada y JAMÁS como facsímil primario."
            ),
            bloques_juez,
            'SOLO JSON: {"dictamen":"APROBADO|OBSERVACIONES|ALERTA","notas":"...","texto_corregido":"..."}',
        )
        raw, prov_j = sg.llamar_ia_forense(
            prompt,
            imagenes=(imgs_ok or None),
            json_mode=True,
            preferir_distinto_de=modelo_redactor.split("→")[0],
            temperatura=0.0,
            max_tokens=4400,
        )
        d = _extraer_json(raw) or {}
        dic = str(d.get("dictamen") or "OBSERVACIONES").upper()
        if dic not in ("APROBADO", "OBSERVACIONES", "ALERTA"):
            dic = "OBSERVACIONES"
        txt_cand = str(d.get("texto_corregido") or texto_borrador).strip()
        notas = str(d.get("notas") or "").strip()

        pals_orig = len(texto_borrador.split())
        pals_cand = len(txt_cand.split())
        if pals_orig >= 400 and pals_cand < int(pals_orig * 0.40):
            txt_ok = texto_borrador.strip()
            dic = "OBSERVACIONES"
            notas = f"[PROTECCIÓN ANTI-RECORTE: juez devolvió {pals_cand}/{pals_orig} pal.] {notas}"
        else:
            txt_ok = txt_cand

        if alerta_seda and _detectar_afirmacion_seda_no_probada(txt_ok, vinculo_seda_probado):
            dic = "ALERTA"
            notas = f"[ALERTA SEDA NO PROBADA] {notas}"
        if alerta_bib and _detectar_biblio_mezclada_como_primaria(txt_ok):
            dic = "ALERTA"
            notas = f"[ALERTA BIBLIO_SECUNDARIA MEZCLADA CON PRIMARIA] {notas}"

        vis_tag = f"VISIÓN ({len(imgs_ok)} img)" if imgs_ok else "solo texto"
        return {
            "dictamen": dic,
            "notas": f"{notas} (Juez: {prov_j} | {vis_tag})".strip()[:420],
            "texto_corregido": txt_ok,
            "vision_usada": bool(imgs_ok),
        }


class AgenteMarketingSalzillo:
    def generar_kit(self, titulo_obra: str, resumen_hechos: str) -> dict[str, object]:
        prompt = construir_prompt_fuente_cerrada(
            (
                f"Eres Director Editorial y de Marketing en Murcia (@lascorrelativasmurcianas).\n"
                f"Prepara el kit comercial de lanzamiento para «{titulo_obra}» basándote SOLO en los hechos verificados."
            ),
            [("HECHOS_VERIFICADOS", resumen_hechos, 9000)],
            'SOLO JSON: {"propuestas_titulo":[{"coleccion":"...","titulo":"...","subtitulo":"..."}],"subtitulo":"...","sinopsis_contraportada":"140-175 palabras elegantes sin clichés IA","bullets":["3-4 puntos"],"nota_prensa":"~260 palabras para prensa de Murcia","guiones_preventa":["3 ganchos Reels/IG"]}',
        )
        raw, _ = sg.llamar_ia_forense(
            prompt, json_mode=True, preferir_distinto_de="gemini/", temperatura=0.25, max_tokens=2800
        )
        return _extraer_json(raw) or {}
