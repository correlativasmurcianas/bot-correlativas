"""Agentes editoriales del Libro 2 (Francisco Salzillo: Biografía y Catálogo Razonado).

Características clave:
- Frontera IA estricta con `ecosistema_contratos.construir_prompt_fuente_cerrada()`.
- Protección anti-recorte en el Juez Verificador y rigor estricto sobre la seda.
- IDs `PER_` y `OBR_` deterministas y compatibles con las pestañas existentes de Sheets.
- Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore).
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata

import salzillo_grafologia as sg
from ecosistema_contratos import construir_prompt_fuente_cerrada

try:
    from rapidfuzz import fuzz as rf_fuzz
except Exception:
    rf_fuzz = None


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
    "not,3961", "not,2785/1", "not,4222", "not,4007", "not,2995",
    "not,2789", "not,2932", "not,2673", "4109", "4107", "3121",
)

_MANUAL_ESTILO_BIOGRAFICO = """VOZ Y OFICIO DE ESCRITOR BIOGRÁFICO DE REFERENCIA:
- Escribe en español literario de alta cultura: sobrio, preciso, evocador y profundamente humano.
- Prosa extensa y documentada (1.200–1.800 palabras en 6–9 párrafos sustanciosos). Prohibido hacer resúmenes telegráficos o apresurados.
- Cada escena debe desplegar los nombres completos, cargos, escribanos, linderos exactos, maravedíes, reales, acequias, calles y fórmulas notariales del dossier.
- Prohibido arrancar párrafos con «En 17XX...» de forma repetitiva. Integra las fechas con naturalidad en el flujo narrativo.
- Prohibido disculparse repetidamente por los vacíos del archivo («el papel calla...», «tampoco existe facsímil...»). Si un documento no tiene imagen o es escueto, se sintetiza con sobriedad sin lamentaciones continuas.
- Jamás inventes sensaciones, pensamientos íntimos, diálogos ni intenciones que no figuren en los protocolos."""


def _safe_int(valor: object, default: int = 0) -> int:
    s = str(valor or "").strip()
    return int(s) if s.isdigit() else default


def _normalizar_abreviaturas_s18(txt: str) -> str:
    s = str(txt or "")
    for pat, rep in _ABREVS_S18:
        s = re.sub(pat, rep, s, flags=re.I)
    return s


def _limpiar(txt: object) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn"
    ).lower().strip()


def _extraer_json(txt: str) -> dict | None:
    return sg._extraer_json(txt)


def _verificar_citas_en_corpus(citas: list, corpus_fuente: str) -> list[str]:
    norm_src = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", _limpiar(corpus_fuente)))
    if not norm_src:
        return []
    out: list[str] = []
    vistos: set[str] = set()
    for c in citas or []:
        raw = re.sub(r"^[«»\"'\s]+|[«»\"'\s]+$", "", str(c or "").strip())
        if len(raw) < 20:
            continue
        cn = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", _limpiar(raw))).strip()
        if not cn or cn in vistos:
            continue
        if (cn in norm_src) or (rf_fuzz is not None and rf_fuzz.partial_ratio(cn, norm_src) >= 86.0):
            vistos.add(cn)
            out.append(f"«{raw}»")
    return out[:6]


def _extraer_citas_de_prosa(texto: str, corpus_fuente: str) -> list[str]:
    return _verificar_citas_en_corpus(re.findall(r"«([^»]{20,260})»", str(texto or "")), corpus_fuente)


def _sanear_refs_fantasma(texto: str, refs_validas: set[str]) -> str:
    out = re.sub(
        r"\[(S\d{1,3})\]",
        lambda m: m.group(0) if m.group(1) in refs_validas else "",
        str(texto or ""),
    )
    return re.sub(r"[ \t]{2,}", " ", re.sub(r"[ \t]+([.,;:])", r"\1", out)).strip()


def renumerar_fuentes_citadas(texto: str, fuentes: list[dict]) -> tuple[str, list[dict]]:
    citadas: list[str] = []
    for m_ref in re.finditer(r"\[(S\d{1,3})\]", str(texto or "")):
        if m_ref.group(1) not in citadas:
            citadas.append(m_ref.group(1))
    if not citadas:
        return texto, fuentes
    mapa_re = {old_r: f"S{ni}" for ni, old_r in enumerate(citadas, start=1)}
    prosa_re = re.sub(
        r"[ \t]+([.,;:])",
        r"\1",
        re.sub(
            r"\[(S\d{1,3})\]",
            lambda m: f"[{mapa_re[m.group(1)]}]" if m.group(1) in mapa_re else "",
            str(texto or ""),
        ),
    )
    fuentes_by_ref = {
        str(f["ref"]): f for f in (fuentes or []) if isinstance(f, dict) and f.get("ref")
    }
    usadas = [
        dict(fuentes_by_ref[old_r], ref=mapa_re[old_r])
        for old_r in citadas
        if old_r in fuentes_by_ref
    ]
    return prosa_re.strip(), (usadas if usadas else fuentes)


def auditar_tics_ia(texto: str) -> dict:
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


def construir_dossier_seda_y_economia(props_rows: list, obras_rows: list) -> dict:
    casas = huertos = censos = seda_regs = 0
    evidencias_seda: list[dict] = []
    tot_reales_props = 0.0
    tot_reales_obras = 0.0
    sigs_vistas: set[tuple[str, str, str, str, str]] = set()
    vistos_ob: set[tuple[str, str, str]] = set()

    for r in props_rows or []:
        if len(r) < 6:
            continue
        anio = str(r[0] or "").strip()
        sig = str(r[2] or "").strip()
        tb = str(r[4] or "").upper()
        ub = str(r[5] or "").strip()
        imp_lit = str(r[11] if len(r) > 11 else "").strip()
        try:
            imp_n = float(str(r[12] if len(r) > 12 else "0").replace(",", "."))
        except ValueError:
            imp_n = 0.0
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

    for r in obras_rows or []:
        if len(r) < 9:
            continue
        ko = (str(r[0]), str(r[2]), _limpiar(r[4])[:22])
        if ko in vistos_ob:
            continue
        vistos_ob.add(ko)
        try:
            tot_reales_obras += float(str(r[8] or "0").replace(",", "."))
        except ValueError:
            pass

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
    docs_rows: list, props_rows: list, obras_rows: list
) -> list[list[str]]:
    personas_vistas: set[str] = set()
    bloq: list[str] = []
    for r in docs_rows or []:
        if len(r) >= 9:
            bloq.append(f"[{r[1]}] {r[3]} | Prot: {r[5]} | {r[7]} | {str(r[8])[:650]}")
    for r in props_rows or []:
        if len(r) >= 6:
            bloq.append(
                f"[{r[0]}] {r[2]} | Partes: {r[3]} | {r[4]} | {r[5]} | {r[13] if len(r) > 13 else ''}"
            )
    for r in obras_rows or []:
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
    for p in datos.get("personas") or []:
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
    obras_rows: list,
    cruces_rows: list,
    docs_rows: list | None = None,
) -> list[dict]:
    """Construye el catálogo canónico uniendo contratos notariales, cruces hemerográficos y transcripciones."""
    transcripciones_por_sig: dict[str, str] = {}
    for r in docs_rows or []:
        if len(r) >= 9 and r[3]:
            sig_k = _limpiar(re.sub(r",?\s*fol\.?.*$", "", str(r[3]), flags=re.I))
            transcripciones_por_sig.setdefault(sig_k, str(r[8] or ""))

    catalogo: dict[tuple[str, str, str], dict] = {}
    for r in obras_rows or []:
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
            piezas_lst = catalogo[k_ob]["piezas"]
            if obra not in piezas_lst:
                piezas_lst.append(obra)
                catalogo[k_ob]["obra"] = f"Conjunto ({len(piezas_lst)} piezas): {str(piezas_lst[0])[:60]}…"
            if not catalogo[k_ob]["drive_url"] and drive_u:
                catalogo[k_ob]["drive_url"] = drive_u

    cruces_ordenados = sorted(
        [
            x
            for x in (cruces_rows or [])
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
            sc = int(
                rf_fuzz.partial_ratio(o_norm[:55], norm_c)
                if rf_fuzz is not None
                else (85 if o_norm[:18] in norm_c else 0)
            ) + (18 if (entry["anio"] and entry["anio"] in match_txt) else 0)
            if sc > mejor_sc:
                mejor_sc = sc
                mejor_k = k_ob
        if mejor_k is not None and mejor_sc >= 72:
            catalogo[mejor_k]["cruces_hem"].append(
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


def _elegir_urls_facsimil_prioritarias(fuentes: list[dict], max_urls: int = 2) -> list[str]:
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


def _asignar_documento_a_capitulo(anio: int, tipo_f: str, texto_clean: str, cat_doc: str) -> str:
    """Clasificación única determinista: evita que un mismo documento se cuente en 4 capítulos."""
    if 0 < anio <= 1727:
        return "p1_origenes"
    if anio >= 1776 or "testamento" in texto_clean or "codicilo" in cat_doc.lower() or "herederos" in cat_doc.lower():
        return "p1_legado"
    if any(
        k in texto_clean
        for k in ("morera", "moreral", "seda", "andana", "barraca", "urdienca", "cobatillas", "belchi", "arboleja")
    ) or ("casa" in texto_clean and any(k in texto_clean for k in ("censo", "redimible", "almoneda"))):
        return "p1_patrimonio_seda"
    if any(k in texto_clean for k in ("escultor", "retablo", "aprendiz", "aprendizaje", "oficial", "roque lopez")) or tipo_f == "OBRA":
        return "p1_taller"
    if any(
        k in texto_clean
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
        self, prosa: str, audit: dict, refs_validas: list[str]
    ) -> tuple[str, str]:
        probs: list[str] = []
        if audit["tics"]:
            probs.append("muletillas IA: " + ", ".join(audit["tics"]))
        if audit["arranques_anio"] >= 3:
            probs.append(f"{audit['arranques_anio']} párrafos arrancan con 'En 17XX...'")
        if audit["arranques_repetidos"] >= 3:
            probs.append("arranques repetitivos")
        if audit["exceso_gerundios"]:
            probs.append("exceso de gerundios")
        if audit.get("disculpas_repetidas", 0) >= 2:
            probs.append("disculpas archivísticas repetitivas")

        pulido, prov = sg.llamar_ia_forense(
            f"Eres corrector de estilo de libros históricos de referencia. Elimina SOLO estos defectos de redacción: {'; '.join(probs)}.\n"
            f"Conserva intactas todas las fechas, cifras en reales/maravedíes, nombres, citas « » y etiquetas [{', '.join(refs_validas[:18])}]. "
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
        docs_rows: list,
        props_rows: list,
        obras_rows: list,
        dossier_seda: dict,
        continuidad_previa: str = "",
        personajes_ya_presentados: list[str] | None = None,
        hechos_ya_narrados: list[str] | None = None,
    ) -> dict:
        fuentes: list[dict] = []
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

        for r in docs_rows or []:
            if len(r) < 9:
                continue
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
                        if "CATALOGO_SIN_IMAGEN" in str(r[12] if len(r) > 12 else "").upper()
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

        for r in props_rows or []:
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

        for r in obras_rows or []:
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

        if not fuentes:
            return {
                "cap_id": cap_id,
                "titulo": cap_titulo,
                "texto": "",
                "citas": [],
                "fuentes": [],
                "prov": "",
                "sin_fuentes": True,
                "urls_facsimil_juez": [],
            }

        fuentes_sel = fuentes[:22]
        refs_validas = {str(f["ref"]) for f in fuentes_sel}
        dossier_txt = "\n\n".join(
            f"[{f['ref']} | {f['tipo']} | {f['anio']} | {f['sig']}]\n{f['texto']}" for f in fuentes_sel
        )
        escaleta = self._planificar_escenas(
            cap_titulo, dossier_txt, continuidad_previa, hechos_ya_narrados or []
        )
        extra_seda = (
            f"\nDICTAMEN OBLIGATORIO SOBRE LA SEDA:\n{dossier_seda['nota_rigor_seda']}"
            if "seda" in cap_id
            else ""
        )
        ya_pres = ", ".join((personajes_ya_presentados or [])[:15])

        bloques_ext: list[tuple[str, str, int]] = [("DOSSIER_DOCUMENTAL", dossier_txt, 34000)]
        if continuidad_previa:
            bloques_ext.append(("CONTINUIDAD_CAP_ANTERIOR", continuidad_previa, 500))
        if escaleta:
            bloques_ext.append(("ESCALETA", escaleta, 1800))

        prompt_pluma = construir_prompt_fuente_cerrada(
            (
                f"Redacta el capítulo «{cap_titulo}» ({a0}–{a1}) de una biografía histórica documental de Francisco Salzillo.\n"
                f"{_MANUAL_ESTILO_BIOGRAFICO}\n"
                "EXTENSIÓN: 1.200–1.800 palabras en 6–9 párrafos continuos y densos. Prohibido hacer un resumen corto.\n"
                + (f"\nPERSONAJES YA PRESENTADOS (no repetir presentaciones):\n{ya_pres}\n" if ya_pres else "")
                + f"{extra_seda}\n"
                "REGLAS INQUEBRANTABLES:\n"
                "1. Cero invención: cada dato, fecha, nombre, cifra en reales/maravedíes, lindero o cita « » debe figurar en el DOSSIER.\n"
                "2. Cada dato importante debe llevar su marca de fuente discreta [S1], [S2]... en el texto.\n"
                "3. En materia de seda: no afirmes que su seda propia se usó en vestimentas escultóricas sin prueba literal expresa."
            ),
            bloques_ext,
            "Devuelve ÚNICAMENTE la prosa narrativa completa y extensa (sin listas, sin títulos de sección, sin JSON).",
        )

        prosa, prov_w = sg.llamar_ia_forense(
            prompt_pluma, json_mode=False, temperatura=0.38, max_tokens=4400
        )
        prosa = _sanear_refs_fantasma(
            re.sub(r"^#+\s*.*$", "", prosa or "", flags=re.M).strip(), refs_validas
        )
        audit = auditar_tics_ia(prosa)
        prov_pul = ""
        if prosa and audit["necesita_pulido"]:
            prosa, prov_pul = self._pulir_estilo_humano(prosa, audit, sorted(refs_validas))
            prosa = _sanear_refs_fantasma(prosa, refs_validas)

        return {
            "cap_id": cap_id,
            "titulo": cap_titulo,
            "texto": prosa,
            "citas": _extraer_citas_de_prosa(prosa, dossier_txt),
            "fuentes": fuentes_sel,
            "dossier_txt": dossier_txt,
            "prov": f"{prov_w}" + (f"→pulido:{prov_pul}" if prov_pul else ""),
            "sin_fuentes": False,
            "tics_detectados": audit["tics"],
            "urls_facsimil_juez": _elegir_urls_facsimil_prioritarias(fuentes_sel, max_urls=2),
        }


class AgenteHistoriadorMaterialObra:
    """Redacta la biografía material de cada escultura cruzando contrato s. XVIII con hemeroteca."""

    def redactar_ficha_obra(self, obra_cat: dict) -> dict:
        cruces_txt = (
            "\n".join(
                f"- [{c['anio'] or 's/f'}] ({c['fuente']} / {c['archivo']}) Tags: {c['tags']}\n"
                f"  Extracto: {c['resumen']}\n  Cita: {c['cita']}"
                for c in (obra_cat.get("cruces_hem") or [])[:12]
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
        if narr and audit["tics"]:
            n2, _ = sg.llamar_ia_forense(
                f"Elimina SOLO las muletillas IA ({', '.join(audit['tics'])}). Mantén todas las fechas, cifras, nombres y citas intactas:\n"
                + narr,
                json_mode=False,
                preferir_distinto_de="gemini/",
                temperatura=0.15,
                max_tokens=1800,
            )
            if len(n2.split()) >= max(60, int(len(narr.split()) * 0.75)):
                narr = n2.strip()

        return {
            "narrativa": narr,
            "entrega_s18": str(d.get("entrega_original_s18") or "No documentado en el corpus consultado.").strip(),
            "transformaciones": str(d.get("transformaciones_posteriores") or "No documentado en el corpus consultado.").strip(),
            "guerra_restauraciones": str(d.get("incidentes_guerra_restauraciones") or "No documentado en el corpus consultado.").strip(),
            "paradero": str(d.get("paradero_actual") or "No documentado en el corpus consultado.").strip(),
            "citas": _verificar_citas_en_corpus(
                d.get("citas_literales") or [], f"{obra_cat['obra']} {contrato_full} {cruces_txt}"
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
    ) -> dict:
        if not texto_borrador.strip():
            return {"dictamen": "OBSERVACIONES", "notas": "Texto vacío.", "texto_corregido": "", "vision_usada": False}

        imgs_ok = [b for b in (imgs_facsimil or []) if b][:2]
        alerta_seda = _detectar_afirmacion_seda_no_probada(texto_borrador, vinculo_seda_probado)

        prompt = construir_prompt_fuente_cerrada(
            (
                f"Eres el JUEZ VERIFICADOR SUPREMO de la Obra Biográfica de Francisco Salzillo (100 % fuente cerrada).\n"
                f"Audita «{titulo}» contra las FUENTES LITERALES COMPLETAS"
                f"{' Y LAS IMÁGENES DEL FACSIMIL ORIGINAL ADJUNTAS (la tinta manda sobre el texto)' if imgs_ok else ''}.\n\n"
                "CRITERIOS DE JUICIO:\n"
                "1. Cero invención: corrige o elimina cualquier fecha, cifra en reales/maravedíes, tahúlla, parentesco o cita « » ausente del dossier/imagen.\n"
                "2. Prohibido decir que falta el facsímil si el dossier indica FACSIMIL: SÍ.\n"
                "3. Prohibido afirmar uso propio de seda en esculturas sin prueba literal.\n"
                "4. PRESERVA LA PROSA EXTENSA Y CONTINUA y todas sus referencias [S#] válidas (prohibido resumir o recortar párrafos documentados)."
            ),
            [
                ("FUENTES_VERIFICABLES", dossier_fuentes, 26000),
                ("BORRADOR_A_AUDITAR", texto_borrador, 9500),
            ],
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

        # Protección anti-recorte: nunca aceptar que el juez borre >60% de un capítulo extenso.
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

        vis_tag = f"VISIÓN ({len(imgs_ok)} img)" if imgs_ok else "solo texto"
        return {
            "dictamen": dic,
            "notas": f"{notas} (Juez: {prov_j} | {vis_tag})".strip()[:420],
            "texto_corregido": txt_ok,
            "vision_usada": bool(imgs_ok),
        }


class AgenteMarketingSalzillo:
    def generar_kit(self, titulo_obra: str, resumen_hechos: str) -> dict:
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
