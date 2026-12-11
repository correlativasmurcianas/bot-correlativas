doc_largo = len(sub_folios) > 4
    for lote_idx, start_i in enumerate(range(0, len(sub_folios), 2)):
        if (time.time() - inicio) > (max_seg - 45):
            print("   ⏱️ Límite de tiempo cercano; cerrando lectura antes de agotar el turno.")
            cortado_por_tiempo = True
            break
        lote = sub_folios[start_i:start_i + 2]
        etqs = ", ".join(it["etiqueta"] for it in lote)
        bloques_htr = "\n\n".join(f"[{it['etiqueta']}]\nKraken HTR:\n{it['htr'] or '(sin lectura HTR)'}" for it in lote)

        p_a1 = f"""Eres Paleógrafo del s. XVIII experto en protocolos notariales de Murcia.
Signatura: {doc['signatura']} | Año: {doc['anio']} | Imágenes: {etqs}.
{glosario}
Apoyo Kraken HTR:
{bloques_htr}

Transcribe fielmente cada imagen con cabecera === FOLIO X ===. Extrae otorgantes, escribano, fecha exacta, objeto/obra/bien, calles/pagos/parroquias, LOS 4 LINDEROS (Levante/Poniente/Mediodía/Norte), acequias e importes literales (reales, maravedíes, tahúllas). Escribe [ilegible] si algo no se distingue; PROHIBIDO inventar."""
        lect_1 = ia_texto_fn(p_a1, [it["img_clahe"] for it in lote], json_mode=False, preferir_groq=(lote_idx % 2 == 1), turno_offset=lote_idx)

        lect_2 = ""
        if not doc_largo or lote_idx < 2:
            p_a2 = f"""Eres especialista en GEOGRAFÍA HISTÓRICA Y CIFRAS de Murcia del s. XVIII.
Inspecciona estas imágenes ({etqs}) y extrae ÚNICAMENTE lo que consta literalmente:
1. Calles, plazuelas, parroquias/colaciones, partidos/pagos de huerta, conventos o ermitas.
2. LOS 4 LINDEROS EXACTOS: Levante (Saliente), Poniente, Mediodía (Sur), Norte (Tramuntana).
3. ACEQUIAS, brazales, azarbes o caminos reales.
4. CIFRAS LITERALES: reales de vellón, maravedíes, ducados, tahúllas, ochavas, arrobas.
Marca [ilegible] si es dudoso."""
            lect_2 = ia_texto_fn(p_a2, [it["img_tinta"] for it in lote], json_mode=False, preferir_groq=(lote_idx % 2 == 0), turno_offset=lote_idx + 1)

        if lect_1 and lect_2:
            texto_lote = f"{lect_1.strip()}\n\n--- [VERIFICACIÓN LINDEROS, CALLES Y CIFRAS ({etqs})] ---\n{lect_2.strip()}"
        else:
            texto_lote = lect_1 or lect_2 or "\n".join(f"=== {it['etiqueta']} (HTR) ===\n{it['htr'] or '[Sin lectura]'}" for it in lote)

        transcripciones.append(texto_lote)
        print(f"   -> Consejo Paleógrafos [{etqs}] completado ({len(texto_lote)} chars).")
