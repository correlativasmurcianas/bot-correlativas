import hashlib
import json
import re
import unicodedata

import salzillo_grafologia as sg

try:
    from rapidfuzz import fuzz as rf_fuzz
except Exception:
    rf_fuzz = None


EQUIVALENCIAS_MEDIDAS_XVIII = [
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

CAPITULOS_PARTE_I = [
    ("p1_origenes", "I. Orígenes y llegada a Murcia: Nicolás Salzillo e Isabel Alcaraz", (1698, 1727), ("origen", "nicolas", "alcaraz", "1707", "1727", "herencia", "particion")),
    ("p1_familia", "II. La casa, el matrimonio y el círculo familiar", (1728, 1756), ("juana", "taibilla", "taivilla", "vallejo", "patricio", "dionisio", "damicio", "ines", "francisca", "jose antonio", "hija", "particion", "dote")),
    ("p1_taller", "III. El obrador: discípulos, aprendices y oficios", (1731, 1782), ("roque lopez", "aprendiz", "aprendizaje", "taller", "escultor", "retablo", "tallista", "pintor", "agrimensor")),
    ("p1_patrimonio_seda", "IV. Casas, huertos, morerales y el misterio de la seda", (1742, 1768), ("casa", "vinader", "santa catalina", "san pedro", "san lorenzo", "san antolin", "urdienca", "cobatillas", "churra", "arboleja", "belchi", "morera", "moreral", "seda", "andana", "barraca", "censo")),
    ("p1_legado", "V. Últimos años, testamento y destino de los bienes", (1769, 1835), ("testamento", "codicilo", "capellania", "herederos", "1781", "1783", "1800", "1816", "capuchinas", "vinculo")),
]

_PATRONES_TICS_IA = (
    r"\bcabe destacar\b",
    r"\ben el marco de\b",
    r"\bresulta revelador\b",
    r"\bsin lugar a dudas\b",
    r"\bno solo\b[^.]{4,80}\bsino tambien\b",
    r"\btestigo mudo\b",
    r"\bcrisol\b",
    r"\btejido social\b",
    r"\bmarco un antes y un despues\b",
    r"\b(?:enigm[aá]tic|fascinante|apasionante|imborrable)[oa]s?\b",
    r"\bpiedra angular\b",
    r"\ben definitiva\b",
    r"\bcomo no podia ser de otra manera\b",
    r"\bes importante senalar\b",
    r"\ba lo largo de los siglos\b",
    r"\bnos encontramos ante\b",
    r"\bpone de manifiesto\b",
    r"\buna muestra mas de\b",
    r"\bel tapiz\b",
    r"\ben resumen\b",
)

_DOCS_PRIORITARIOS_VISION = ("not,3961", "not,2785/1", "not,4222", "not,4007", "not,2995", "not,2789", "not,2932", "not,2673", "4109", "4107", "3121")

_MANUAL_ESTILO_BIOGRAFICO = """VOZ Y OFICIO DE ESCRITOR BIOGRÁFICO (EDITORIAL DE REFERENCIA):
- Escribe en español literario sobrio, cálido, preciso y profundamente humano (tradición de biografía documentada española: rigor de archivo con pulso narrativo).
- Arranca cada capítulo con una imagen concreta y verificable (una fecha, una calle, un escribano, un lindero, una cifra o un gesto contenido en el protocolo).
- Alterna frases breves y rotundas con periodos largos bien respirados. Evita enumeraciones secas o párrafos que parezcan fichas.
- PROHIBIDO empezar varios párrafos seguidos con «En 17XX...». Integra las fechas con naturalidad dentro de la acción.
- PROHIBIDO repetir disculpas archivísticas en párrafos sucesivos («el papel calla...», «tampoco existe facsímil...», «de nuevo el escribano es ilegible...»). Si varias escrituras tempranas son asientos breves sin imagen digitalizada (solo donde conste FACSIMIL_EN_DRIVE: NO_DISPONIBLE_SOLO_CATALOGO), agrúpalas con ritmo narrativo en lugar de disculparte en cada párrafo.
- NUNCA digas que falta un facsímil si el bloque dice FACSIMIL_EN_DRIVE: SÍ.
- PROHIBIDO usar muletillas de IA: 'cabe destacar', 'en el marco de', 'resulta revelador', 'no solo… sino también', 'tejido social', 'testigo mudo', 'crisol', 'piedra angular', 'fascinante', 'enigmático', 'imborrable', 'en definitiva', 'pone de manifiesto', 'nos encontramos ante'.
- NUNCA inventes sensaciones, climas, diálogos ni intenciones que no consten en la fuente."""


def _limpiar(txt: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(txt or ""))
        if unicodedata.category(c) != "Mn"
    ).lower().strip()


def _extraer_json(txt: str) -> dict | None:
    return sg._extraer_json(txt)


def _verificar_citas_en_corpus(citas: list, corpus_fuente: str) -> list[str]:
    norm_src = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", _limpiar(corpus_fuente)))
    if not norm_src:
        return []
    out, vistos = [], set()
    for c in (citas or []):
        raw = re.sub(r"^[«»\"'\s]+|[«»\"'\s]+$", "", str(c or "").strip())
        if len(raw) < 20:
            continue
        cn = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", _limpiar(raw))).strip()
        if not cn or cn in vistos:
            continue
        ok = (cn in norm_src) or (rf_fuzz is not None and rf_fuzz.partial_ratio(cn, norm_src) >= 86.0)
        if ok:
            vistos.add(cn)
            out.append(f"«{raw}»")
    return out[:6]


def _extraer_citas_de_prosa(texto: str, corpus_fuente: str) -> list[str]:
    cands = re.findall(r"«([^»]{20,260})»", str(texto or ""))
    return _verificar_citas_en_corpus(cands, corpus_fuente)


def _sanear_refs_fantasma(texto: str, refs_validas: set[str]) -> str:
    def _reemp(m):
        tag = m.group(1)
        return m.group(0) if tag in refs_validas else ""
    out = re.sub(r"\[(S\d{1,3})\]", _reemp, str(texto or ""))
    out = re.sub(r"[ \t]+([.,;:])", r"\1", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return out.strip()


def renumerar_fuentes_citadas(texto: str, fuentes: list[dict]) -> tuple[str, list[dict]]:
    """Renumera [S1], [S2], [S3]... consecutivamente según lo citado en la prosa final (cero huecos [S5]->[S8])."""
    citadas = []
    for m_ref in re.finditer(r"\[(S\d{1,3})\]", str(texto or "")):
        rf = m_ref.group(1)
        if rf not in citadas:
            citadas.append(rf)
    if not citadas:
        return texto, fuentes

    mapa_re = {old_r: f"S{ni}" for ni, old_r in enumerate(citadas, start=1)}
    prosa_re = re.sub(
        r"\[(S\d{1,3})\]",
        lambda m: f"[{mapa_re[m.group(1)]}]" if m.group(1) in mapa_re else "",
        str(texto or ""),
    )
    prosa_re = re.sub(r"[ \t]+([.,;:])", r"\1", prosa_re)
    fuentes_by_ref = {f["ref"]: f for f in (fuentes or []) if isinstance(f, dict) and f.get("ref")}
    usadas = []
    for old_r in citadas:
        if old_r in fuentes_by_ref:
            fn = dict(fuentes_by_ref[old_r])
            fn["ref"] = mapa_re[old_r]
            usadas.append(fn)
    return prosa_re.strip(), (usadas if usadas else fuentes)


def auditar_tics_ia(texto: str) -> dict:
    t_norm = _limpiar(texto)
    tics = []
    for pat in _PATRONES_TICS_IA:
        for m in re.finditer(pat, t_norm):
            tok = m.group(0)
            if tok not in tics:
                tics.append(tok)

    pars = [p.strip() for p in str(texto or "").split("\n") if len(p.strip()) > 30]
    arranques_anio = sum(1 for p in pars if re.match(r"^En\s+1[678]\d{2}\b", p))
    primeras_pal = [_limpiar(p.split()[0]) for p in pars if p.split()]
    rep_arr = len(primeras_pal) - len(set(primeras_pal))
    gerundios = len(re.findall(r"\b\w{5,}(?:ando|iendo|yendo)\b", t_norm))
    pal_tot = max(1, len(t_norm.split()))
    exceso_ger = (gerundios / pal_tot) > 0.028

    disculpas_rep = len(re.findall(r"(?:el papel calla|no existe facsimil|tampoco existe facsimil|tampoco ofrece imagen|de nuevo,?\s+el nombre del escribano|guarda silencio)", t_norm))
    return {
        "tics": tics,
        "arranques_anio": arranques_anio,
        "arranques_repetidos": rep_arr,
        "exceso_gerundios": exceso_ger,
        "disculpas_repetidas": disculpas_rep,
        "necesita_pulido": bool(tics or arranques_anio >= 2 or rep_arr >= 2 or exceso_ger or disculpas_rep >= 2),
    }


def _detectar_afirmacion_seda_no_probada(texto: str, vinculo_probado: bool) -> bool:
    if vinculo_probado:
        return False
    norm = _limpiar(texto)
    rx = re.compile(
        r"\b(?:usaba|empleaba|utilizaba|destinaba|tej[ií]a|vest[ií]a)\b[^.]{0,90}\bseda\b[^.]{0,90}\b(?:tunica|manto|escultur|imagen|paso|vestiment)",
        re.I,
    )
    return bool(rx.search(norm))


def construir_dossier_seda_y_economia(props_rows: list, obras_rows: list) -> dict:
    casas, huertos, censos, seda_regs = 0, 0, 0, 0
    evidencias_seda = []
    tot_reales_props = 0.0
    tot_reales_obras = 0.0
    sigs_vistas = set()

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
        except Exception:
            imp_n = 0.0
        obs = str(r[13] if len(r) > 13 else "").strip()
        key_p = (anio, re.sub(r"[^a-z0-9]", "", _limpiar(sig))[:20], tb[:10], _limpiar(ub)[:20], _limpiar(imp_lit)[:16])
        if key_p in sigs_vistas:
            continue
        sigs_vistas.add(key_p)

        if "CASA" in tb:
            casas += 1
        elif "HUERTO" in tb or "MORERAL" in tb:
            huertos += 1
        elif "CENSO" in tb:
            censos += 1
        if "HERENCIA" not in tb and imp_n > 0:
            tot_reales_props += imp_n

        txt_seda = _limpiar(f"{tb} {obs}")
        if any(k in txt_seda for k in ("seda", "hoja de morera", "andana", "simiente", "gusano", "barraca")):
            seda_regs += 1
            evidencias_seda.append({
                "anio": anio, "sig": sig, "tipo": tb, "ubicacion": ub,
                "importe": imp_lit, "detalle": obs[:220],
            })

    vistos_ob = set()
    for r in obras_rows or []:
        if len(r) < 9:
            continue
        key_o = (str(r[0]), str(r[2]), _limpiar(r[4])[:22])
        if key_o in vistos_ob:
            continue
        vistos_ob.add(key_o)
        try:
            tot_reales_obras += float(str(r[8] or "0").replace(",", "."))
        except Exception:
            pass

    vinculo_escultura_doc = any(
        any(x in _limpiar(ev["detalle"]) for x in ("tunica", "manto", "vestid", "imagen", "escultur", "enlienz"))
        for ev in evidencias_seda
    )
    nota_rigor = (
        "Los protocolos consultados documentan un vínculo directo entre la seda y las vestimentas escultóricas."
        if vinculo_escultura_doc
        else (
            "En el corpus notarial consultado consta la compra de hoja de morera para la cría de seda y el arrendamiento "
            "de barracas con «andanas de cama»; sin embargo, ningún protocolo revisado acredita literalmente que esa seda "
            "propia se destinara a las vestimentas de sus esculturas. La hipótesis permanece abierta a futuros inventarios."
        )
    )
    return {
        "casas": casas, "huertos_morerales": huertos, "censos": censos,
        "registros_seda": seda_regs,
        "reales_propiedades_sumados": round(tot_reales_props),
        "reales_obras_sumados": round(tot_reales_obras),
        "vinculo_seda_escultura_probado": vinculo_escultura_doc,
        "nota_rigor_seda": nota_rigor,
        "evidencias_seda": evidencias_seda,
    }


def extraer_biografias_entorno(docs_rows: list, props_rows: list, obras_rows: list) -> list[list]:
    personas_vistas = set()
    corpus_bloques = []
    for r in docs_rows or []:
        if len(r) >= 9:
            corpus_bloques.append(f"[{r[1]}] {r[3]} | Prot: {r[5]} | {r[7]} | {str(r[8])[:550]}")
    for r in props_rows or []:
        if len(r) >= 6:
            corpus_bloques.append(f"[{r[0]}] {r[2]} | Partes: {r[3]} | {r[4]} | {r[5]} | {r[13] if len(r) > 13 else ''}")
    for r in obras_rows or []:
        if len(r) >= 7:
            corpus_bloques.append(f"[{r[0]}] {r[2]} | Autor: {r[3]} | Obra: {r[4]} | Comitente: {r[5]}")

    corpus_txt = "\n".join(corpus_bloques)[:24000]
    prompt = (
        "Eres historiador prosopográfico especialista en Murcia (s. XVIII). "
        "Del corpus LITERAL siguiente, extrae las personas documentadas del círculo de Francisco Salzillo "
        "(padres, esposa, hijos/as, hermanos/as, discípulos, aprendices, escribanos relevantes, comitentes principales).\n"
        "REGLAS: 1) CERO INVENCIÓN. 2) Marca 'VERIFICAR_FACSIMIL' ante nombres dudosos (ej. Damicio/Dionisio, Xavera/Theresa, Juan Salzillo).\n\n"
        f"CORPUS:\n{corpus_txt}\n\n"
        'SOLO JSON: {"personas":[{"nombre":"...","rol":"PADRE|MADRE|ESPOSA|HIJO_A|HERMANO_A|DISCIPULO_APRENDIZ|ESCRIBANO|COMITENTE|OTRO",'
        '"anios_documentados":"ej. 1744–1765","hechos_verificados":"...","signaturas":"...","estado_paleografico":"CONFIRMADO|VERIFICAR_FACSIMIL"}]}'
    )
    raw, prov = sg.llamar_ia_forense(prompt, json_mode=True, preferir_distinto_de="gemini/", temperatura=0.0, max_tokens=4000)
    data = _extraer_json(raw)
    lista = (data.get("personas") if isinstance(data, dict) else None) or []
    filas = []
    for p in lista:
        if not isinstance(p, dict) or not str(p.get("nombre") or "").strip():
            continue
        nom = str(p["nombre"]).strip()
        k = _limpiar(nom)
        if k in personas_vistas:
            continue
        personas_vistas.add(k)
        pid = "PER_" + hashlib.md5(k.encode("utf-8")).hexdigest()[:8].upper()
        filas.append([
            pid, nom, str(p.get("rol") or "OTRO").upper(),
            str(p.get("anios_documentados") or "-"),
            str(p.get("hechos_verificados") or "")[:450],
            str(p.get("signaturas") or "")[:240],
            str(p.get("estado_paleografico") or "CONFIRMADO").upper(),
            prov,
        ])
    return filas


def construir_catalogo_canonico_obras(obras_rows: list, cruces_rows: list) -> list[dict]:
    catalogo = {}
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
            oid = "OBR_" + hashlib.md5(f"{anio}|{sig}|{lugar}".encode("utf-8")).hexdigest()[:8].upper()
            catalogo[k_ob] = {
                "id_obra": oid, "anio": anio, "fecha": fecha, "signatura": sig,
                "autor": autor, "obra": obra, "piezas": [obra],
                "comitente": comitente, "lugar": lugar, "importe_literal": imp_lit,
                "materiales_s18": plazos, "estado_doc": estado_doc, "drive_url": drive_u,
                "cruces_hem": [],
            }
        else:
            if obra not in catalogo[k_ob]["piezas"]:
                catalogo[k_ob]["piezas"].append(obra)
                catalogo[k_ob]["obra"] = f"Conjunto ({len(catalogo[k_ob]['piezas'])} piezas): {catalogo[k_ob]['piezas'][0][:60]}…"
            if not catalogo[k_ob]["drive_url"] and drive_u:
                catalogo[k_ob]["drive_url"] = drive_u

    # Respeta validación humana en Hemeroteca_Cruce: excluye DESCARTADO y prioriza VALIDADO
    cruces_ord = sorted(
        [c for c in (cruces_rows or []) if len(c) >= 11 and str(c[13] if len(c) > 13 else "").upper() != "DESCARTADO"],
        key=lambda c: (0 if str(c[13] if len(c) > 13 else "").upper() == "VALIDADO" else 1),
    )
    for c in cruces_ord:
        match_txt = _limpiar(str(c[7] or ""))
        resumen = str(c[10] or "")
        tags = str(c[9] or "")
        cita = str(c[11] or "")
        url_d = str(c[12] if len(c) > 12 else "")
        norm_c = _limpiar(f"{match_txt} {resumen} {cita}")
        mejor_k, mejor_sc = None, 0
        for k_ob, entry in catalogo.items():
            o_norm = _limpiar(entry["obra"])
            sc = rf_fuzz.partial_ratio(o_norm[:55], norm_c) if rf_fuzz is not None else (85 if o_norm[:18] in norm_c else 0)
            if entry["anio"] and entry["anio"] in match_txt:
                sc += 18
            if sc > mejor_sc:
                mejor_sc, mejor_k = sc, k_ob
        if mejor_k and mejor_sc >= 72:
            catalogo[mejor_k]["cruces_hem"].append({
                "origen": str(c[1]), "anio": str(c[3]), "fecha": str(c[4]),
                "fuente": str(c[5]), "archivo": str(c[6]), "tags": tags,
                "resumen": resumen[:320], "cita": cita[:260], "url": url_d,
            })

    return sorted(catalogo.values(), key=lambda x: (int(x["anio"]) if x["anio"].isdigit() else 9999, x["signatura"]))


def _elegir_urls_facsimil_prioritarias(fuentes: list[dict], max_urls: int = 2) -> list[str]:
    cands = [f for f in fuentes if str(f.get("url") or "").startswith("http") and "drive.google.com" in str(f.get("url") or "")]
    if not cands:
        return []
    prios, resto = [], []
    for f in cands:
        sl = _limpiar(f.get("sig", ""))
        u = f["url"]
        if any(p in sl for p in _DOCS_PRIORITARIOS_VISION):
            if u not in prios:
                prios.append(u)
        elif u not in resto:
            resto.append(u)
    return (prios + resto)[:max_urls]


class AgenteNarradorSalzillo:
    """
    Pipeline literario de 3 pasos:
    1) Arquitecto de Escena (externos gratis primero).
    2) Pluma Literaria en PROSA PURA (sin camisa de fuerza JSON, con continuidad entre capítulos).
    3) Pulidor Anti-IA condicional (elimina tics y disculpas archivísticas repetitivas).
    """

    def _planificar_escenas(self, cap_titulo: str, dossier_txt: str, continuidad_previa: str) -> str:
        prompt = (
            f"Eres editor jefe de una biografía histórica de Francisco Salzillo. Traza una ESCALETA breve (5 puntos) para «{cap_titulo}».\n"
            + (f"Hilo de cierre del capítulo anterior:\n{continuidad_previa[:450]}\n\n" if continuidad_previa else "")
            + "Indica: 1) Escena concreta de apertura (lugar/fecha/documento). 2) Tres movimientos narrativos conectando etiquetas [S#] y agrupando asientos breves de catálogo si los hay. "
            "3) Dudas o silencios que conviene señalar una sola vez con rigor. 4) Frase puente al siguiente capítulo.\n"
            "NO redactes el capítulo todavía; solo la escaleta telegráfica (máx 180 palabras).\n\n"
            f"DOSSIER:\n{dossier_txt[:11500]}"
        )
        esc, _ = sg.llamar_ia_forense(prompt, json_mode=False, preferir_distinto_de="gemini/", temperatura=0.15, max_tokens=600)
        return esc.strip()

    def _pulir_estilo_humano(self, prosa: str, audit: dict, refs_validas: list[str]) -> tuple[str, str]:
        problemas = []
        if audit["tics"]:
            problemas.append("muletillas IA: " + ", ".join(audit["tics"]))
        if audit["arranques_anio"] >= 2:
            problemas.append(f"{audit['arranques_anio']} párrafos arrancan con 'En 17XX...'")
        if audit["arranques_repetidos"] >= 2:
            problemas.append("arranques de párrafo repetitivos")
        if audit["exceso_gerundios"]:
            problemas.append("exceso de gerundios")
        if audit.get("disculpas_repetidas", 0) >= 2:
            problemas.append("repetición de fórmulas como 'el papel calla' o 'tampoco existe facsímil'")

        prompt = (
            "Eres corrector literario senior de una editorial de historia en España (Acantilado/Cátedra). "
            f"Reescribe suavemente este capítulo para eliminar SOLO estos defectos: {'; '.join(problemas)}.\n"
            "REGLAS INQUEBRANTABLES:\n"
            f"1. CONSERVA EXACTAMENTE cada fecha, cifra en reales/maravedíes, tahúlla, nombre propio, cita « » y referencia entre corchetes ({', '.join(refs_validas[:18])}).\n"
            "2. Prohibido añadir ningún dato nuevo o suposición.\n"
            "3. Devuelve SOLO la prosa continua final en párrafos separados por línea en blanco (sin títulos ni comentarios).\n\n"
            f"TEXTO A PULIR:\n{prosa}"
        )
        pulido, prov = sg.llamar_ia_forense(prompt, json_mode=False, preferir_distinto_de="gemini/", temperatura=0.28, max_tokens=3200)
        pulido = pulido.strip()
        return (pulido if len(pulido.split()) >= max(180, int(len(prosa.split()) * 0.72)) else prosa), prov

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
    ) -> dict:
        fuentes = []
        a0, a1 = rango
        idx_f = 0

        def _rec(tipo_f, anio, sig, txt, url=""):
            nonlocal idx_f
            idx_f += 1
            fuentes.append({"ref": f"S{idx_f}", "tipo": tipo_f, "anio": anio, "sig": sig, "url": url, "texto": txt[:2600]})

        for r in docs_rows or []:
            if len(r) < 9:
                continue
            y = int(r[1]) if str(r[1]).isdigit() else 0
            todo = _limpiar(f"{r[5]} {r[6]} {r[7]} {r[8][:1400]}")
            if (a0 <= y <= a1) or any(kw in todo for kw in keywords):
                url_d = str(r[11] if len(r) > 11 else "").strip()
                grado_r = str(r[12] if len(r) > 12 else "").upper()
                est_fac = "SÍ" if url_d else ("NO_DISPONIBLE_SOLO_CATALOGO" if "CATALOGO_SIN_IMAGEN" in grado_r else "PENDIENTE_DESCARGA")
                _rec(
                    "PROTOCOLO", str(r[1]), str(r[3]),
                    f"Fecha: {r[2]} | Escribano: {r[4]} | Prot.: {r[5]} | FACSIMIL_EN_DRIVE: {est_fac} | {r[7]}\n{str(r[8])[:2100]}\nCitas: {r[9] if len(r) > 9 else ''}",
                    url_d,
                )
        for r in props_rows or []:
            if len(r) < 12:
                continue
            y = int(r[0]) if str(r[0]).isdigit() else 0
            todo = _limpiar(f"{r[3]} {r[4]} {r[5]} {r[6]} {r[13] if len(r) > 13 else ''}")
            if (a0 <= y <= a1) or any(kw in todo for kw in keywords):
                url_d = str(r[14] if len(r) > 14 else "").strip()
                _rec("PROPIEDAD", str(r[0]), str(r[2]), f"{r[4]} | {r[5]} ({r[6]}) | Partes: {r[3]} | Ext: {r[10]} | Importe: {r[11]} | FACSIMIL_EN_DRIVE: {'SÍ' if url_d else 'PENDIENTE'} | {r[13] if len(r) > 13 else ''}", url_d)
        for r in obras_rows or []:
            if len(r) < 8:
                continue
            y = int(r[0]) if str(r[0]).isdigit() else 0
            todo = _limpiar(f"{r[3]} {r[4]} {r[5]} {r[6]}")
            if (a0 <= y <= a1) or any(kw in todo for kw in keywords):
                url_d = str(r[11] if len(r) > 11 else "").strip()
                _rec("OBRA", str(r[0]), str(r[2]), f"Autor: {r[3]} | Obra: {r[4]} | Comitente: {r[5]} | Lugar: {r[6]} | Importe: {r[7]} | FACSIMIL_EN_DRIVE: {'SÍ' if url_d else 'PENDIENTE'} | Condiciones: {r[9] if len(r) > 9 else ''}", url_d)

        if not fuentes:
            return {"cap_id": cap_id, "titulo": cap_titulo, "texto": "", "citas": [], "fuentes": [], "prov": "", "sin_fuentes": True, "urls_facsimil_juez": []}

        fuentes_sel = fuentes[:18]
        refs_validas = {f["ref"] for f in fuentes_sel}
        dossier_txt = "\n\n".join(f"[{f['ref']} | {f['tipo']} | {f['anio']} | {f['sig']}]\n{f['texto']}" for f in fuentes_sel)
        escaleta = self._planificar_escenas(cap_titulo, dossier_txt, continuidad_previa)
        extra_seda = f"\nNOTA OBLIGATORIA SOBRE LA SEDA:\n{dossier_seda['nota_rigor_seda']}" if "seda" in cap_id else ""
        ya_pres = ", ".join((personajes_ya_presentados or [])[:15])

        prompt_pluma = (
            f"Redacta el capítulo «{cap_titulo}» ({a0}–{a1}) de una gran biografía literaria documentada de Francisco Salzillo.\n"
            f"{_MANUAL_ESTILO_BIOGRAFICO}\n"
            + (f"\nCIERRE DEL CAPÍTULO ANTERIOR (continúa el hilo sin repetir):\n{continuidad_previa[:500]}\n" if continuidad_previa else "")
            + (f"\nPERSONAJES YA PRESENTADOS ANTES (no los vuelvas a presentar desde cero): {ya_pres}\n" if ya_pres else "")
            + (f"\nESCALETA DE ESCENAS:\n{escaleta}\n" if escaleta else "")
            + f"{extra_seda}\n\n"
            "REGLAS DE FUENTE CERRADA:\n"
            "1. Cada hecho, fecha, parentesco, calle, pago, cifra o cita « » debe figurar literalmente en el DOSSIER.\n"
            "2. Acredita cada dato con su marca entre corchetes ([S1], [S4]...) integrada con discreción.\n"
            "3. Si hay lecturas dudosas (ej. Damicio/Dionisio, Xavera/Theresa, Juan/Francisco, Nicolás post-1727), exprésalo con rigor crítico.\n"
            "4. En materia de seda: PROHIBIDO afirmar que su seda propia se usó en vestimentas de esculturas sin prueba literal.\n"
            "5. Extensión: 550–850 palabras en 5–7 párrafos. Devuelve SOLO la prosa continua (sin título, sin listas, sin JSON).\n\n"
            f"DOSSIER:\n{dossier_txt[:18000]}"
        )
        prosa, prov_w = sg.llamar_ia_forense(prompt_pluma, json_mode=False, temperatura=0.42, max_tokens=3600)
        prosa = _sanear_refs_fantasma(re.sub(r"^#+\s*.*$", "", prosa or "", flags=re.M).strip(), refs_validas)

        audit = auditar_tics_ia(prosa)
        prov_pul = ""
        if prosa and audit["necesita_pulido"]:
            prosa, prov_pul = self._pulir_estilo_humano(prosa, audit, sorted(refs_validas))
            prosa = _sanear_refs_fantasma(prosa, refs_validas)

        citas_ok = _extraer_citas_de_prosa(prosa, dossier_txt)
        return {
            "cap_id": cap_id, "titulo": cap_titulo, "texto": prosa,
            "citas": citas_ok, "fuentes": fuentes_sel,
            "dossier_txt": dossier_txt,
            "prov": f"{prov_w}" + (f"→pulido:{prov_pul}" if prov_pul else ""),
            "sin_fuentes": False,
            "tics_detectados": audit["tics"],
            "urls_facsimil_juez": _elegir_urls_facsimil_prioritarias(fuentes_sel, max_urls=2),
        }


class AgenteHistoriadorMaterialObra:
    """Redacta la biografía material de cada escultura (Parte II) en prosa viva + ficha estructurada."""

    def redactar_ficha_obra(self, obra_cat: dict) -> dict:
        cruces_txt = "\n".join(
            f"- [{c['anio'] or 's/f'}] ({c['fuente']} / {c['archivo']}) Tags: {c['tags']} | {c['resumen']} | {c['cita']}"
            for c in (obra_cat.get("cruces_hem") or [])[:10]
        ) or "(Sin noticias cruzadas aún en Hemeroteca/Libro_Paginas para esta obra.)"

        prompt = (
            "Eres Historiador Material de Escultura Barroca con gran pluma divulgativa. "
            "Redacta la biografía material de esta obra de Salzillo (s. XVIII → hoy).\n"
            f"{_MANUAL_ESTILO_BIOGRAFICO}\n\n"
            f"CONTRATO S. XVIII:\n"
            f"- Obra: {obra_cat['obra']}\n- Año/Fecha: {obra_cat['fecha'] or obra_cat['anio']}\n"
            f"- Autor registrado: {obra_cat['autor']}\n- Comitente: {obra_cat['comitente']}\n"
            f"- Lugar: {obra_cat['lugar']}\n- Precio literal: {obra_cat['importe_literal']}\n"
            f"- Materiales/vestimenta/condiciones: {obra_cat['materiales_s18'] or '[no especificado]'}\n"
            f"- Signatura: {obra_cat['signatura']} | Grado: {obra_cat['estado_doc']}\n\n"
            f"RASTRO POSTERIOR (ss. XIX–XXI):\n{cruces_txt[:6500]}\n\n"
            "REGLAS: 1) CERO INVENCIÓN: si un aspecto (enlienzado, talla vs vestir, daños 1936–1940, restauraciones o paradero actual) "
            "NO consta en el contrato ni en las noticias anteriores, escribe exactamente «No documentado en el corpus consultado». "
            "2) Diferencia claramente s. XVIII de ss. XIX–XXI.\n"
            'SOLO JSON: {"narrativa_material":"2–3 párrafos humanos y precisos","entrega_original_s18":"...","transformaciones_posteriores":"...","incidentes_guerra_restauraciones":"...","paradero_actual":"...","citas_literales":["..."]}'
        )
        raw, prov = sg.llamar_ia_forense(prompt, json_mode=True, temperatura=0.22, max_tokens=2800)
        d = _extraer_json(raw) or {}
        src_full = f"{obra_cat['obra']} {obra_cat['materiales_s18']} {cruces_txt}"
        narr = str(d.get("narrativa_material") or "").strip()
        audit = auditar_tics_ia(narr)
        if narr and audit["tics"]:
            p_clean = (
                "Reescribe brevemente este texto eliminando SOLO las muletillas IA ("
                + ", ".join(audit["tics"])
                + ") y manteniendo intactos fechas, cifras, nombres y citas « ». SOLO el texto corregido:\n"
                + narr
            )
            n2, _ = sg.llamar_ia_forense(p_clean, json_mode=False, preferir_distinto_de="gemini/", temperatura=0.15, max_tokens=1500)
            if len(n2.split()) >= max(50, int(len(narr.split()) * 0.72)):
                narr = n2.strip()

        return {
            "narrativa": narr,
            "entrega_s18": str(d.get("entrega_original_s18") or "No documentado en el corpus consultado.").strip(),
            "transformaciones": str(d.get("transformaciones_posteriores") or "No documentado en el corpus consultado.").strip(),
            "guerra_restauraciones": str(d.get("incidentes_guerra_restauraciones") or "No documentado en el corpus consultado.").strip(),
            "paradero": str(d.get("paradero_actual") or "No documentado en el corpus consultado.").strip(),
            "citas": _verificar_citas_en_corpus(d.get("citas_literales") or [], src_full),
            "prov": prov,
        }


class AgenteJuezSalzillo:
    """Juez Verificador Supremo con VISIÓN REAL obligatoria cuando hay facsímil descargado."""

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

        prompt = (
            "Eres el JUEZ VERIFICADOR SUPREMO de la Obra Biográfica de Francisco Salzillo (100 % fuente cerrada).\n"
            f"Audita «{titulo}» contra las FUENTES LITERALES"
            f"{' Y LAS IMÁGENES DEL FACSIMIL ORIGINAL ADJUNTAS (la tinta manda sobre el texto)' if imgs_ok else ''}.\n\n"
            "CRITERIOS OBLIGATORIOS:\n"
            "1. Cero invención: corrige o suprime cualquier fecha, cifra en reales/maravedíes, tahúlla, parentesco, calle o cita « » ausente del dossier/imagen.\n"
            "2. Prohibido decir que falta el facsímil si el dossier indica FACSIMIL_EN_DRIVE: SÍ.\n"
            "3. Prohibido afirmar que la seda de sus morerales se usó en vestimentas de esculturas sin prueba literal.\n"
            "4. Contradicciones paleográficas (Damicio/Dionisio, Xavera/Theresa, Juan/Francisco, Nicolás post-1727) deben quedar marcadas como dudosas o confirmadas en tinta.\n"
            "5. PRESERVA LA PROSA HUMANA CONTINUA y todas sus referencias [S#] válidas (no la conviertas en lista ni resumas párrafos válidos).\n\n"
            f"FUENTES:\n{dossier_fuentes[:11500]}\n\n"
            f"BORRADOR:\n{texto_borrador[:6500]}\n\n"
            'SOLO JSON: {"dictamen":"APROBADO|OBSERVACIONES|ALERTA","notas":"...","texto_corregido":"..."}'
        )
        raw, prov_j = sg.llamar_ia_forense(
            prompt,
            imagenes=imgs_ok if imgs_ok else None,
            json_mode=True,
            preferir_distinto_de=modelo_redactor.split("→")[0],
            temperatura=0.0,
            max_tokens=4200,
        )
        d = _extraer_json(raw) or {}
        dic = str(d.get("dictamen") or "OBSERVACIONES").upper()
        if dic not in ("APROBADO", "OBSERVACIONES", "ALERTA"):
            dic = "OBSERVACIONES"
        txt_ok = str(d.get("texto_corregido") or texto_borrador).strip()
        notas = str(d.get("notas") or "").strip()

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
        prompt = (
            "Eres Director Editorial y de Marketing de libros históricos de museo en Murcia (@lascorrelativasmurcianas).\n"
            f"Prepara el kit de lanzamiento para «{titulo_obra}» basándote SOLO en estos hechos verificados:\n"
            f"{resumen_hechos[:7500]}\n\n"
            'SOLO JSON: {"propuestas_titulo":[{"coleccion":"...","titulo":"...","subtitulo":"..."}],'
            '"subtitulo":"...","sinopsis_contraportada":"140-175 palabras elegantes sin clichés IA",'
            '"bullets":["3-4 puntos"],"nota_prensa":"~260 palabras para prensa de Murcia",'
            '"guiones_preventa":["3 ganchos cortos para Reels/IG"]}'
        )
        raw, _ = sg.llamar_ia_forense(prompt, json_mode=True, preferir_distinto_de="gemini/", temperatura=0.25, max_tokens=2800)
        return _extraer_json(raw) or {}
