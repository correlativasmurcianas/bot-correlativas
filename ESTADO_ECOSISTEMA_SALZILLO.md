# Estado del ecosistema «Las Correlativas Murcianas» — Salzillo

Fecha: 2026-12-31.

## Dónde estamos

- **PRs fusionados (main):** #182-#193, #196, #198, #199, #202, #203.
- **PRs cerrados sin fusionar:** #189, #191, #194, #195, #197, #200, #201 (dirty o superseded).
- **Estado de main:** estable, build de Docker pasa (requirements.txt con deps esenciales).

## Lo que ya hace el sistema Salzillo

1. Buscador multi-archivo de lagunas (`salzillo_buscador_lagunas.py`): 28+ fuentes (regional, nacional, internacional, italianas, tesis, académicas).
2. RAG semántico (sqlite-vec + BGE-M3) para encontrar documentos similares no digitalizados.
3. Descifrado forense con IA (Grafología, `salzillo_grafologia.py`): Kraken HTR + Surya fallback.
4. Análisis y verificación de documentos (`salzillo_bot.py`): extracción de propiedades, obras, hechos biográficos, citas literales.
5. NER (GLiNER + spaCy) para prosopografía: personas, lugares, fechas.
6. Extracción estructurada (instructor) de fichas de obra en JSON.
7. Mapa histórico, callejero, geocodificación, catastro.
8. Cruce hemeroteca/libro.

## Próximo foco

**Wikimedia Commons + Wikidata**: imágenes de obras de Salzillo, datos estructurados (dimensiones, material, ubicación) y SPARQL. Fuente gratuita, sin API key, con imágenes utilizables en el libro biográfico.
