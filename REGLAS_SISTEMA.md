# REGLAS INQUEBRANTABLES DEL ECOSISTEMA

Cualquier auditoría o propuesta de mejora DEBE respetar estrictamente estas reglas. Si un cambio viola una sola, queda rechazado automáticamente:

1. **Stories (`story_curator.py` + `.github/workflows/historias.yml`):**
   - `historias.yml` debe tener `default: "auto"` y `default: "false"` en `workflow_dispatch`.
   - Permitido publicar Story el mismo día que ya haya una publicación principal (Reel, Carrusel, Mixto) en `Programadas_IG` **solo si los auditores de IG (`Auditoria_IG` / evaluación de `story_curator.py`) lo autorizan explícitamente**. Prohibido publicar Story al día siguiente de otra Story (salvo `FORZAR_STORY=true`).
   - La alternancia `FOTOTECA` <-> `NORMAL` debe ignorar filas de métricas `"Captura 24h"` / `"STORY_IG"` añadidas por `auditor_ig.py`.
   - La deduplicación de fotos usadas debe comparar IDs y nombres en minúsculas y excluir siempre logos/escudos (`logo`, `escudo`, `lcm`).

2. **Bot Salzillo (`salzillo_bot.py` + `salzillo_agentes.py` + `.github/workflows/salzillo.yml`):**
   - `salzillo.yml` debe fijar `torch<=2.14` y `torchvision<=0.29` en índice CPU (nunca CUDA ni 2.15+, incompatible con `kraken`).
   - `salzillo_agentes.py` debe conservar íntegras `descifrar_folios_consejo_paleografico`, `geolocalizar_propiedad_con_agentes` y `generar_mapa_historico_html`.
   - Escrituras en Google Sheets siempre con `valueInputOption="RAW"`.

3. **Motor IA (`ia_comite.py` + `Code.gs`):**
   - Mantener auto-descubrimiento en vivo de modelos gratuitos con respaldo fijo (`gemini-4-hydrogen`, `gemini-3.8-flash`, `gemini-3.5-flash-lite`) y lectura previa de texto OCR con PyMuPDF antes de pasar a Visión.

4. **Despliegue seguro:**
   - Prohibido modificar directamente `main` o `Code.gs` sin explicar: (a) fallo/mejora, (b) causa raíz, (c) qué no se rompe, y (d) tener copia de seguridad previa de 7 días.
