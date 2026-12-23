import hashlib
import json
import re
import time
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


def construir_dossier_seda_y_economia(props_rows: list, obras_rows: list) -> dict:
    """Resumen cuantitativo 100 % fuente cerrada (sin sumar '[ilegible]' ni inventar destinos de la seda)."""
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
        imp_n = 0.0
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

    # Comprueba literalmente si algún protocolo vincula seda propia a vestimentas de esculturas
    vinculo_escultura_doc = False
    for ev in evidencias_seda:
        t_ev = _limpiar(ev["detalle"])
        if any(x in t_ev for x in ("tunica", "manto", "vestid", "imagen", "escultur", "enlienz")):
            vinculo_escultura_doc = True
            break

    nota_rigor = (
        "Los protocolos consultados documentan un vínculo directo entre la seda y las vestimentas escultóricas."
        if vinculo_escultura_doc
        else (
            "En el corpus notarial consultado hasta la fecha consta de forma documental la compra de hoja de morera "
            "para la cría de seda y el arrendamiento de barracas con «andanas de cama»; sin embargo, ningún protocolo "
            "del corpus revisado acredita literalmente que dicha seda se destinara a las vestimentas de las esculturas. "
            "La hipótesis permanece abierta a verificación en futuros inventarios o cuentas de taller."
        )
    )
    return {
        "casas": casas,
        "huertos_morerales": huertos,
        "censos": censos,
        "registros_seda": seda_regs,
        "reales_propiedades_sumados": round(tot_reales_props),
        "reales_obras_sumados": round(tot_reales_obras),
        "vinculo_seda_escultura_probado": vinculo_escultura_doc,
        "nota_rigor_seda": nota_rigor,
        "evidencias_seda": evidencias_seda,
    }


def extraer_biografias_entorno(docs_rows: list, props_rows: list, obras_rows: list) -> list[list]:
    """Agente Prosopográfico: extrae personas documentadas literalmente con roles y signaturas."""
    personas_base = {}
    corpus_bloques = []

    for r in docs_rows or []:
        if len(r) < 9:
            continue
        anio, sig, prot, tit, trans = str(r[1]), str(r[3]), str(r[5]), str(r[7]), str(r[8])[:900]
        corpus_bloques.append(f"[{anio}] {sig} | Prot: {prot} | {tit} | {trans[:350]}")
    for r in props_rows or []:
        if len(r) < 6:
            continue
        corpus_bloques.append(f"[{r[0]}] {r[2]} | Partes: {r[3]} | {r[4]} | {r[5]} | {r[13] if len(r) > 13 else ''}")
    for r in obras_rows or []:
        if len(r) < 7:
            continue
        corpus_bloques.append(f"[{r[0]}] {r[2]} | Autor: {r[3]} | Obra: {r[4]} | Comitente: {r[5]}")

    corpus_txt = "\n".join(corpus_bloques)[:22000]
    prompt = (
        "Eres historiador prosopográfico especialista en Murcia (s. XVIII). "
        "Del corpus LITERAL siguiente, extrae las personas documentadas del círculo de Francisco Salzillo "
        "(padres, esposa, hijos/as, hermanos/as, discípulos, aprendices, escribanos relevantes, comitentes principales).\n"
        "REGLAS: 1) CERO INVENCIÓN: solo personas que aparezcan escritas en el corpus.\n"
        "2) Si un nombre parece lectura dudosa (ej. 'Damicio' junto a 'Dionisio', 'Juan Salzillo'), márcalo en 'estado_paleografico': 'VERIFICAR_FACSIMIL'.\n"
        "3) Incluye signaturas exactas y citas literales breves si constan.\n\n"
        f"CORPUS:\n{corpus_txt}\n\n"
        'SOLO JSON: {"personas":[{"nombre":"...","rol":"PADRE|MADRE|ESPOSA|HIJO_A|HERMANO_A|DISCIPULO_APRENDIZ|ESCRIBANO|COMITENTE|OTRO",'
        '"anios_documentados":"ej. 1744–1765","hechos_verificados":"...","signaturas":"...","estado_paleografico":"CONFIRMADO|VERIFICAR_FACSIMIL"}]}'
    )
    raw, prov = sg.llamar_ia_forense(prompt, json_mode=True, temperatura=0.0, max_tokens=4500)
    data = _extraer_json(raw)
    lista = (data.get("personas") if isinstance(data, dict) else None) or []
    filas = []
    for p in lista:
        if not isinstance(p, dict) or not str(p.get("nombre") or "").strip():
            continue
        nom = str(p["nombre"]).strip()
        k = _limpiar(nom)
        if k in personas_base:
            continue
        personas_base[k] = 1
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
    """Cruza contratos del s. XVIII con Hemeroteca/Libro_Paginas (ss. XIX–XXI) para Parte II."""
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
                if len(catalogo[k_ob]["piezas"]) == 2:
                    catalogo[k_ob]["obra"] = f"Conjunto ({len(catalogo[k_ob]['piezas'])} piezas): {catalogo[k_ob]['piezas'][0][:60]}…"
                else:
                    catalogo[k_ob]["obra"] = f"Conjunto ({len(catalogo[k_ob]['piezas'])} piezas): {catalogo[k_ob]['piezas'][0][:60]}…"
            if not catalogo[k_ob]["drive_url"] and drive_u:
                catalogo[k_ob]["drive_url"] = drive_u

    # Vincular noticias s. XIX–XXI desde Salzillo_Hemeroteca_Cruce
    for c in cruces_rows or []:
        if len(c) < 11:
            continue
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


class AgenteNarradorSalzillo:
    """Redacta la Parte I como prosa biográfica literaria y documentada (100 % fuente cerrada)."""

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
    ) -> dict:
        fuentes = []
        a0, a1 = rango
        idx_f = 0

        def _rec(tipo_f, anio, sig, txt, url=""):
            nonlocal idx_f
            idx_f += 1
            fuentes.append({
                "ref": f"S{idx_f}", "tipo": tipo_f, "anio": anio, "sig": sig,
                "url": url, "texto": txt[:1400],
            })

        for r in docs_rows or []:
            if len(r) < 9:
                continue
            y = int(r[1]) if str(r[1]).isdigit() else 0
            todo = _limpiar(f"{r[5]} {r[6]} {r[7]} {r[8][:1200]}")
            if (a0 <= y <= a1) or any(kw in todo for kw in keywords):
                _rec("PROTOCOLO", str(r[1]), str(r[3]), f"Fecha: {r[2]} | Escribano: {r[4]} | Prot.: {r[5]} | {r[7]}\n{str(r[8])[:950]}\nCitas: {r[9] if len(r) > 9 else ''}", str(r[11] if len(r) > 11 else ""))
        for r in props_rows or []:
            if len(r) < 12:
                continue
            y = int(r[0]) if str(r[0]).isdigit() else 0
            todo = _limpiar(f"{r[3]} {r[4]} {r[5]} {r[6]} {r[13] if len(r) > 13 else ''}")
            if (a0 <= y <= a1) or any(kw in todo for kw in keywords):
                _rec("PROPIEDAD", str(r[0]), str(r[2]), f"{r[4]} | {r[5]} ({r[6]}) | Partes: {r[3]} | Ext: {r[10]} | Importe: {r[11]} | {r[13] if len(r) > 13 else ''}", str(r[14] if len(r) > 14 else ""))
        for r in obras_rows or []:
            if len(r) < 8:
                continue
            y = int(r[0]) if str(r[0]).isdigit() else 0
            todo = _limpiar(f"{r[3]} {r[4]} {r[5]} {r[6]}")
            if (a0 <= y <= a1) or any(kw in todo for kw in keywords):
                _rec("OBRA", str(r[0]), str(r[2]), f"Autor: {r[3]} | Obra: {r[4]} | Comitente: {r[5]} | Lugar: {r[6]} | Importe: {r[7]} | Condiciones: {r[9] if len(r) > 9 else ''}", str(r[11] if len(r) > 11 else ""))

        if not fuentes:
            return {"cap_id": cap_id, "titulo": cap_titulo, "texto": "", "citas": [], "fuentes": [], "prov": "", "sin_fuentes": True}

        fuentes_sel = fuentes[:18]
        dossier_txt = "\n\n".join(f"[{f['ref']} | {f['tipo']} | {f['anio']} | {f['sig']}]\n{f['texto']}" for f in fuentes_sel)
        extra_seda = f"\nNOTA OBLIGATORIA SOBRE LA SEDA:\n{dossier_seda['nota_rigor_seda']}" if "seda" in cap_id else ""

        prompt = (
            "Eres Biógrafo Historiador del Barroco murciano. Redacta UN capítulo en PROSA NARRATIVA CONTINUA "
            "(como una gran biografía literaria de librería y museo, que atrape al lector; NO listas ni fichas secas) "
            f"titulado: «{cap_titulo}» ({a0}–{a1}).\n"
            f"{extra_seda}\n\n"
            "REGLAS INQUEBRANTABLES DE FUENTE CERRADA:\n"
            "1. CERO INVENCIÓN: cada hecho, fecha, parentesco, calle, pago, cifra en reales/maravedíes, tahúlla o cita « » debe salir LITERALMENTE del DOSSIER.\n"
            "2. Acredita cada dato con su etiqueta entre corchetes (ej. [S1], [S4]) directamente en la narración.\n"
            "3. Si existen lagunas o dudas paleográficas marcadas en el dossier (p. ej. [dudoso] o [ilegible] o nombres contradictorios como Damicio/Dionisio o Nicolás en 1800), decláralas con elegancia crítica en lugar de adivinar.\n"
            "4. En materia de seda: PROHIBIDO afirmar que la seda de sus morerales se usó en las vestimentas de sus esculturas salvo que una fuente del dossier lo diga textualmente.\n"
            "5. Extensión: 450–700 palabras en 4–6 párrafos bien hilados.\n\n"
            f"DOSSIER VERIFICADO:\n{dossier_txt[:15500]}\n\n"
            'SOLO JSON: {"texto_narrativo":"...","citas_literales":["..."]}'
        )
        raw, prov = sg.llamar_ia_forense(prompt, json_mode=True, temperatura=0.22, max_tokens=4500)
        d = _extraer_json(raw) or {}
        texto = str(d.get("texto_narrativo") or "").strip()
        citas_ok = _verificar_citas_en_corpus(d.get("citas_literales") or [], dossier_txt)
        return {
            "cap_id": cap_id, "titulo": cap_titulo, "texto": texto,
            "citas": citas_ok, "fuentes": fuentes_sel, "prov": prov, "sin_fuentes": False,
        }


class AgenteHistoriadorMaterialObra:
    """Redacta cada entrada de Parte II ('Vida posterior de cada escultura': s. XVIII -> hoy)."""

    def redactar_ficha_obra(self, obra_cat: dict) -> dict:
        cruces_txt = "\n".join(
            f"- [{c['anio'] or 's/f'}] ({c['fuente']} / {c['archivo']}) Tags: {c['tags']} | {c['resumen']} | {c['cita']}"
            for c in (obra_cat.get("cruces_hem") or [])[:10]
        ) or "(Sin noticias cruzadas aún en Hemeroteca/Libro_Paginas para esta obra.)"

        prompt = (
            "Eres Historiador Material de Escultura Barroca. Redacta la 'BIOGRAFÍA MATERIAL' de esta obra de Salzillo "
            "(desde su entrega original en el s. XVIII hasta hoy) en 2–3 párrafos fluidos + 4 campos estructurados.\n\n"
            f"CONTRATO S. XVIII:\n"
            f"- Obra: {obra_cat['obra']}\n- Año/Fecha: {obra_cat['fecha'] or obra_cat['anio']}\n"
            f"- Autor registrado: {obra_cat['autor']}\n- Comitente: {obra_cat['comitente']}\n"
            f"- Lugar: {obra_cat['lugar']}\n- Precio literal: {obra_cat['importe_literal']}\n"
            f"- Condiciones/materiales literales: {obra_cat['materiales_s18'] or '[no especificado en el contrato]'}\n"
            f"- Signatura: {obra_cat['signatura']} | Estado documental: {obra_cat['estado_doc']}\n\n"
            f"RASTRO POSTERIOR EN HEMEROTECA / LIBRO (ss. XIX–XXI):\n{cruces_txt[:6500]}\n\n"
            "REGLAS INQUEBRANTABLES:\n"
            "1. CERO INVENCIÓN: si un aspecto (ej. enlienzado posterior, talla completa vs de vestir, daños en 1936–1940, restauraciones o paradero actual) NO consta en el contrato ni en las noticias anteriores, escribe literalmente «No documentado en el corpus consultado».\n"
            "2. Diferencia claramente qué pertenece al siglo XVIII y qué ocurre en siglos XIX–XXI.\n"
            'SOLO JSON: {"narrativa_material":"...","entrega_original_s18":"...","transformaciones_posteriores":"...","incidentes_guerra_restauraciones":"...","paradero_actual":"...","citas_literales":["..."]}'
        )
        raw, prov = sg.llamar_ia_forense(prompt, json_mode=True, temperatura=0.1, max_tokens=3200)
        d = _extraer_json(raw) or {}
        src_full = f"{obra_cat['obra']} {obra_cat['materiales_s18']} {cruces_txt}"
        return {
            "narrativa": str(d.get("narrativa_material") or "").strip(),
            "entrega_s18": str(d.get("entrega_original_s18") or "No documentado en el corpus consultado.").strip(),
            "transformaciones": str(d.get("transformaciones_posteriores") or "No documentado en el corpus consultado.").strip(),
            "guerra_restauraciones": str(d.get("incidentes_guerra_restauraciones") or "No documentado en el corpus consultado.").strip(),
            "paradero": str(d.get("paradero_actual") or "No documentado en el corpus consultado.").strip(),
            "citas": _verificar_citas_en_corpus(d.get("citas_literales") or [], src_full),
            "prov": prov,
        }


class AgenteJuezSalzillo:
    """Juez Verificador de fuente cerrada con VISIÓN obligatoria cuando hay facsímil accesible."""

    def auditar_texto(
        self,
        titulo: str,
        texto_borrador: str,
        dossier_fuentes: str,
        modelo_redactor: str = "",
        img_facsimil: bytes = b"",
    ) -> dict:
        if not texto_borrador.strip():
            return {"dictamen": "OBSERVACIONES", "notas": "Texto vacío.", "texto_corregido": ""}
        prompt = (
            "Eres el JUEZ VERIFICADOR SUPREMO de la Obra Biográfica de Francisco Salzillo (100 % fuente cerrada).\n"
            f"Audita «{titulo}» contra las FUENTES LITERALES"
            f"{' Y LA IMAGEN DEL DOCUMENTO ORIGINAL ADJUNTA (la tinta manda)' if img_facsimil else ''}.\n\n"
            "COMPRUEBA:\n"
            "1. Ninguna fecha, cifra en reales/maravedíes, tahúlla, parentesco, nombre o cita « » ausente del dossier.\n"
            "2. Prohibido afirmar que la seda de sus morerales se destinó a las vestimentas de sus esculturas sin prueba literal.\n"
            "3. Contradicciones paleográficas (Damicio/Dionisio, Juan/Francisco, Nicolás post-1727, Crodes/Herodes) deben quedar señaladas como dudosas o verificadas en tinta, nunca afirmadas ciegamente.\n"
            "4. Conserva la calidad narrativa continua (no resumas en lista).\n\n"
            f"FUENTES:\n{dossier_fuentes[:10500]}\n\n"
            f"BORRADOR:\n{texto_borrador[:6000]}\n\n"
            'SOLO JSON: {"dictamen":"APROBADO|OBSERVACIONES|ALERTA","notas":"...","texto_corregido":"..."}'
        )
        raw, prov_j = sg.llamar_ia_forense(
            prompt,
            imagenes=[img_facsimil] if img_facsimil else None,
            json_mode=True,
            preferir_distinto_de=modelo_redactor,
            temperatura=0.0,
            max_tokens=4500,
        )
        d = _extraer_json(raw) or {}
        dic = str(d.get("dictamen") or "OBSERVACIONES").upper()
        if dic not in ("APROBADO", "OBSERVACIONES", "ALERTA"):
            dic = "OBSERVACIONES"
        txt_ok = str(d.get("texto_corregido") or texto_borrador).strip()
        notas = f"{str(d.get('notas') or '').strip()} (Juez: {prov_j})".strip()[:420]
        return {"dictamen": dic, "notas": notas, "texto_corregido": txt_ok, "vision_usada": bool(img_facsimil)}


class AgenteMarketingSalzillo:
    def generar_kit(self, titulo_obra: str, resumen_hechos: str) -> dict:
        prompt = (
            "Eres Director Editorial y de Marketing de libros históricos de museo en Murcia (@lascorrelativasmurcianas).\n"
            f"Prepara el kit de lanzamiento para «{titulo_obra}» basándote SOLO en estos hechos verificados:\n"
            f"{resumen_hechos[:7500]}\n\n"
            'SOLO JSON: {"propuestas_titulo":[{"coleccion":"...","titulo":"...","subtitulo":"..."}],'
            '"subtitulo":"...","sinopsis_contraportada":"140-175 palabras elegantes",'
            '"bullets":["3-4 puntos"],"nota_prensa":"~260 palabras para prensa de Murcia",'
            '"guiones_preventa":["3 ganchos cortos para Reels/IG"]}'
        )
        raw, _ = sg.llamar_ia_forense(prompt, json_mode=True, temperatura=0.25, max_tokens=3200)
        return _extraer_json(raw) or {}
