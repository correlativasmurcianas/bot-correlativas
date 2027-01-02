# MAPA_SISTEMA.md — Mapa real de `correlativasmurcianas/bot-correlativas`

**Última auditoría completa:** 2027-01-02
**Commit base (LAST_AUDITED_COMMIT):** `43fb1615` (`origin/main`, merge del PR #237 con la persistencia del caché de prompts)
**Estado del clon local:** `origin/main` en `43fb1615`; rama de trabajo `fix/excepciones-silenciosas-respaldo-salzillo` con cambios sin commitear. No rastreados: `Guia_Runner_ASUS_X101CH.pdf`, `INFORME_HERRAMIENTAS_Y_REPOSITORIOS.md`.

---

## 1. Inventario de procesos (fichas obligatorias)

Convención de puntuación: **Fiabilidad / Productividad / Eficiencia cuota** (0–10).

### Procesos de alta frecuencia (cron)

#### P1 — Ecosistema Omnicanal, Videoteca y Monetización
- **ID y archivo(s):línea:** `.github/workflows/ecosistema_diario.yml:1`
- **Función real:** Orquestador de 12 pasos: importar Sheets → Telegram → auditores (FB/YT/TikTok/Threads) → videoteca histórica → preparador de guiones → fábrica de reels FB → publicar piezas → sincronizador plano de control → embudo monetización → desplegar GitHub Pages.
- **Qué ve / lee:** `SHEET_ID`, `GCP_SA_KEY` (Sheets); `META_ACCESS_TOKEN`, `FB_PAGE_TOKEN`, `YOUTUBE_*`, `TIKTOK_*`, `THREADS_*` (APIs sociales); `estado/ecosistema.db` (SQLite); secretos de IA (`GEMINI_API_KEY`, `GROQ_API_KEY`, etc.).
- **Qué analiza / transforma:** lee filas pendientes de la Suite Web, las califica por plataforma, encola guiones, renderiza vídeos con Remotion, publica en redes, sincroniza estado bidireccional con Sheets.
- **Con quién se comunica y para qué:** Google Sheets/Drive, Meta (IG/FB), YouTube, TikTok, Threads, Telegram, GitHub Pages, Drive (videos).
- **Qué guarda y dónde:** `estado/ecosistema.db` (solo en `actions/cache` con clave `run_id` → **volátil, sin SLA**), `estado_publico/resumen_ecosistema.json` (artifact 7 días), Sheets, Drive, GitHub Pages.
- **¿Lo logra de verdad?** PARCIAL. Run `53168038117` (2027-01-01, 21m14s): `encontrados=89, nuevos=2, renders FB=0, suite=0, preparador=6 procesadas / 5 rechazadas rigor / 2 encoladas`. Espejo FB omitido por faltar `META_PAGE_ID`/`FB_PAGE_ID` (run `53180087901`).
- **Cuello de botella / punto ciego:** paso "Auditores Independientes + Radar" = 584s (~9m44s), el más lento de los 12 pasos; `estado/ecosistema.db` volátil → si falla la restauración de cache, se parte de cero (pierde rotación de cofradías).
- **Eficiencia de cuota/tokens:** ~8-16 llamadas IA por ejecución (preparador hasta 8 piezas + auditores 4 redes + radar 4 plataformas). Caché de prompts solo en RAM TTL 3600s (`ia_comite.py:93-94`).
- **Productividad real:** busca candidatos en videoteca/Sheets, encuentra ~89 por run, guarda ~2 nuevos, analiza con IA, entrega 0-2 renders FB.
- **Puntuación técnica:** Fiabilidad 4 | Productividad 6 | Eficiencia cuota 4
- **Reanálisis 2027-01-02:** PR #227 añadió contadores por fuente, caché negativa Hispana y desempate por usos recientes de cofradía. El caché de prompts en disco (`estado/prompt_cache.json`, `ia_comite.py:106`) se persiste entre runs con `actions/cache/restore` + `actions/cache/save` en `ecosistema_diario.yml` (fusionado en PR #237, `43fb1615`; pendiente de verificar en un run real). La dedup de cofradía sigue limitada porque el sincronizador borra filas publicadas/archivadas (ver ESTADO_PROYECTO §4).

#### P2 — Detector Rápido Telegram (dispara Ecosistema)
- **ID y archivo(s):línea:** `.github/workflows/telegram_sync.yml:1`
- **Función real:** cada 5 min hace `getUpdates` al bot de Telegram o consulta el Worker Cloudflare (`TG_WORKER_URL/updates`); si hay clics pendientes, dispara `repository_dispatch` a P1 (modo `solo_telegram_y_publicar`).
- **Qué ve / lee:** `TELEGRAM_BOT_TOKEN`, `TG_WORKER_URL`, `TG_WEBHOOK_SECRET`, `GH_PAT`.
- **Qué analiza / transforma:** cuenta updates pendientes; verifica si ya hay un run de P1 en cola (queued/waiting) antes de disparar otro.
- **Con quién se comunica y para qué:** Telegram API, Cloudflare Worker KV (`TG_UPDATES`), GitHub Actions API (dispatch).
- **Qué guarda y dónde:** nada persistente.
- **¿Lo logra de verdad?** OK (0 clics en últimos runs).
- **Cuello de botella / punto ciego:** si el webhook de Telegram está activo (HTTP 409 en getUpdates), depende totalmente del Worker Cloudflare (`tg_webhook_worker.js`).
- **Eficiencia de cuota/tokens:** 0 IA.
- **Productividad real:** despacho instantáneo de clics de Telegram a P1.
- **Puntuación técnica:** Fiabilidad 8 | Productividad 9 | Eficiencia cuota 9

#### P3 — Vigilante Publicador Instagram
- **ID y archivo(s):línea:** `.github/workflows/vigilante_publicador.yml:1`
- **Función real:** cada 30 min invoca `DRIVE_UPLOAD_URL?cron=publicar` (webhook Apps Script `Code.gs`); luego espeja Reels publicados en IG hacia Página FB espejo (`publicador_legado.py --solo-espejo-fb-reels`).
- **Qué ve / lee:** `DRIVE_UPLOAD_URL`, `WEBAPP_SECRET`, `META_PAGE_ID`, `META_ACCESS_TOKEN`, `SHEET_ID`, `GCP_SA_KEY`.
- **Qué analiza / transforma:** comprueba respuesta HTTP del webhook; si faltan `META_PAGE_ID`/`FB_PAGE_ID` omite espejo FB.
- **Con quién se comunica y para qué:** Apps Script webhook (Code.gs), Meta Graph API, Google Sheets.
- **Qué guarda y dónde:** estado de publicación en Sheets (vía Code.gs).
- **¿Lo logra de verdad?** PARCIAL. Run `53180087901`: `"publicadas":0,"errores":0`; espejo FB omitido por faltar secretos (`META_PAGE_ID` vacío).
- **Cuello de botella / punto ciego:** `Code.gs` no está versionado en el repo (desplegado externamente en script.google.com) → cambios no reversibles desde git.
- **Eficiencia de cuota/tokens:** 0 IA.
- **Productividad real:** despierta el publicador de Apps Script cada 30 min.
- **Puntuación técnica:** Fiabilidad 6 | Productividad 5 | Eficiencia cuota 8

#### P4 — Bot Comentarios y Envío Archivo DM
- **ID y archivo(s):línea:** `.github/workflows/comentarios.yml:1`
- **Función real:** cada 5 min revisa comentarios IG y envía archivos solicitados vía Drive webapp.
- **Qué ve / lee:** `SHEET_ID`, `GCP_SA_KEY`, `DRIVE_UPLOAD_URL`, `META_IG_ID`, `META_ACCESS_TOKEN`, secretos de IA.
- **Qué analiza / transforma:** detecta comentarios pendientes, genera respuestas, gestiona envío de archivos.
- **Con quién se comunica y para qué:** Meta IG API, Google Drive (vía webapp), Sheets.
- **Qué guarda y dónde:** estado de comentarios en Sheets.
- **¿Lo logra de verdad?** OK. Run `53183974059`: 0 comentarios, 0 DMs, 0 archivos FB.
- **Cuello de botella / punto ciego:** ahorro de Sheets ("Hojas archivo cargadas: NO") → posible subaprovechamiento de datos.
- **Eficiencia de cuota/tokens:** 0 IA.
- **Productividad real:** ciclo de 5 min, volumen bajo (0 comentarios recientes).
- **Puntuación técnica:** Fiabilidad 8 | Productividad 8 | Eficiencia cuota 9

#### P5 — Auditoría Diaria Instagram
- **ID y archivo(s):línea:** `.github/workflows/auditoria.yml:1`
- **Función real:** cada día a las 05:00 UTC ejecuta `auditor_ig.py`: métricas de publicaciones IG, grid 3×3, alternancia FOTOTECA/NORMAL, deduplicación de fotos.
- **Qué ve / lee:** `META_IG_ID`, `META_ACCESS_TOKEN`, `SHEET_ID`, `GCP_SA_KEY`, secretos de IA.
- **Qué analiza / transforma:** métricas de IG, validación de reglas de historias (REGLAS_SISTEMA.md).
- **Con quién se comunica y para qué:** Meta Graph API, Sheets.
- **Qué guarda y dónde:** métricas en Sheets.
- **¿Lo logra de verdad?** OK. 143,9 s, cuota 1/100 (99 libres en 24h), grid 9/9.
- **Cuello de botella / punto ciego:** pestaña `Config_Sistema` ausente → uso de versión por entorno/base (ruido en logs).
- **Eficiencia de cuota/tokens:** 1/100 cuota IG por día.
- **Productividad real:** auditoría diaria completa de IG.
- **Puntuación técnica:** Fiabilidad 7 | Productividad 8 | Eficiencia cuota 8

#### P6 — Bot Correlativas Murcianas (diario)
- **ID y archivo(s):línea:** `.github/workflows/diario.yml:1`
- **Función real:** cada día a las 23:00 UTC ejecuta `main.py`: scraping de Archivo Murcia, RegMurcia, Hispana/BVPH y web; guarda documentos relevantes.
- **Qué ve / lee:** fuentes web (Archivo Murcia, RegMurcia, Hispana), `SHEET_ID`, `GCP_SA_KEY`, `DRIVE_UPLOAD_URL`, secretos de IA.
- **Qué analiza / transforma:** busca noticias/documentos de Semana Santa de Murcia, filtra, guarda.
- **Con quién se comunica y para qué:** fuentes web externas, Sheets, Drive.
- **Qué guarda y dónde:** documentos en Sheets/Drive.
- **¿Lo logra de verdad?** FALLA en producto (0 guardados). Archivo Murcia devuelve HTTP 403 a todas las consultas (confirmado con `curl` desde sandbox, plan doc:11). Hispana devuelve 429 desde el sandbox.
- **Cuello de botella / punto ciego:** Archivo Murcia bloqueado por IP del runner; sin backoff exponencial ni caché por consulta en Hispana.
- **Eficiencia de cuota/tokens:** 0 IA (determinista).
- **Productividad real:** 0 documentos guardados por run.
- **Puntuación técnica:** Fiabilidad 3 | Productividad 2 | Eficiencia cuota 10
- **Reanálisis 2027-01-02 (PR #230):** añade cortacircuito y caché negativa para Archivo Murcia y RegMurcia. Archivo Murcia corta bien. **RegMurcia tenía un fallo de lógica (corregido en `main`, PR #236):** si el circuito estaba abierto (o el índice devolvía 403/429/5xx), el bucle `for q_reg in consultas[:3]` (`main.py:761-805`) seguía enviando hasta 3 peticiones; ahora corta con `if time.time() < _REG_CIRCUITO_HASTA: break` y las pruebas 10 y 11 de `tests_ecosistema_completo.py` lo cubren. Sigue pendiente resolver el bloqueo real de las fuentes (0 guardados).
- **Mejoras Nivel A 2027-01-02 (rama `fix/nivel-a-busqueda-mejoras`):** caché negativa RegMurcia también cuando la página solo trae documentos ya vistos (0 docs nuevos), persistida en `RAG_Estado` (`main_regmurcia_cache_negativa`, TTL 12 h, máx. 200 entradas); `_guardar_estado_rag` reintenta 429/500/503 con `_sheets_exec`; NER/HTR (GLiNER, spaCy, Surya, TrOCR) cachean el modelo por proceso y el fallo NER se avisa una sola vez.

#### P7 — Bot Hemerotecas Nacionales, Libros y Revistas
- **ID y archivo(s):línea:** `.github/workflows/bot_hemerotecas_libros.yml:1`
- **Función real:** cada día a las 05:45 UTC ejecuta `bot_hemerotecas_libros.py`: búsqueda DDGS con `site:` en hemerotecas, descarga de PDFs, guardado.
- **Qué ve / lee:** DDGS, web, `SHEET_ID`, `GCP_SA_KEY`, `DRIVE_UPLOAD_URL`, secretos de IA.
- **Qué analiza / transforma:** candidatos de hemeroteca, descarga, extrae texto, guarda.
- **Con quién se comunica y para qué:** motores de búsqueda DDGS, sitios de hemeroteca, Sheets, Drive.
- **Qué guarda y dónde:** documentos en Sheets/Drive.
- **¿Lo logra de verdad?** FALLA en producto (0 guardados). 45 candidatos saltados por memoria; timeouts; errores SSL; DDGS sin resultados (plan doc:12).
- **Cuello de botella / punto ciego:** sin backoff ni caché por consulta; cursores que no avanzan si todos vienen de memoria.
- **Eficiencia de cuota/tokens:** 0 IA.
- **Productividad real:** 0 guardados por run.
- **Puntuación técnica:** Fiabilidad 2 | Productividad 2 | Eficiencia cuota 9

#### P8 — Bot Cazador de Sucesos, Accidentes y Emociones
- **ID y archivo(s):línea:** `.github/workflows/bot_cazador_sucesos.yml:1`
- **Función real:** cada día a las 09:20 UTC ejecuta `bot_cazador_sucesos.py`: búsqueda de sucesos, NER, dedup por título, enriquecimiento con IA.
- **Qué ve / lee:** La Opinión de Murcia, DDGS, web, `SHEET_ID`, `DRIVE_UPLOAD_URL`, secretos de IA.
- **Qué analiza / transforma:** detecta sucesos/accidentes, extrae entidades (personas, lugares, fechas), deduplica.
- **Con quién se comunica y para qué:** fuentes de noticias, Sheets, Drive, proveedores IA.
- **Qué guarda y dónde:** eventos en Sheets/Drive.
- **¿Lo logra de verdad?** PARCIAL. 4 joyas, 11 llamadas IA en 139 s. Groq 429, Cloudflare 401, SambaNova 402; ruido JSON en logs.
- **Cuello de botella / punto ciego:** dependencia de proveedores IA gratuitos inestables; sin cooldown por modelo que devuelve vacío.
- **Eficiencia de cuota/tokens:** 11 llamadas IA por ejecución.
- **Productividad real:** ~4 joyas por run.
- **Puntuación técnica:** Fiabilidad 6 | Productividad 5 | Eficiencia cuota 4
- **Mejoras Nivel A 2027-01-02 (rama `fix/nivel-a-busqueda-mejoras`, PR #242 fusionado):** cooldown persistente de 24 h para HTTP 401/402 en proveedores externos de `ia_comite` y `_prompt_excede_groq` suma el tamaño de las imágenes al límite de Groq; modelos NER cacheados por proceso. En `fix/gliner-precheck-transformers` (PR #245 fusionado), `_obtener_modelo_gliner` comprueba `DebertaV2Model` en `transformers` antes de `GLiNER.from_pretrained` para no descargar 5 archivos (~47 s) si es incompatible (run #78 del Cazador). La rama `fix/gliner-contenedor-deps` fija `torch>=2.15,<2.16` y `gliner>=0.2.31,<0.3` en `requirements.txt` y añade una carga real de GLiNER (`DebertaV2Model` + `predict_entities`) al smoke test de `docker_base.yml`.

#### P9 — Bot La Verdad y Archivo CARM
- **ID y archivo(s):línea:** `.github/workflows/laverdad_carm.yml:1`
- **Función real:** cada día a las 04:15 UTC ejecuta `bot_laverdad_carm.py`: noticias de La Verdad y Archivo CARM.
- **Qué ve / lee:** web de La Verdad, Archivo CARM, `SHEET_ID`, `DRIVE_UPLOAD_URL`, secretos de IA.
- **Qué analiza / transforma:** busca noticias relevantes, filtra, guarda.
- **Con quién se comunica y para qué:** web externa, Sheets, Drive.
- **Qué guarda y dónde:** noticias en Sheets/Drive.
- **¿Lo logra de verdad?** OK. 1 resultado (plan doc:14).
- **Cuello de botella / punto ciego:** volumen bajo (1 resultado).
- **Eficiencia de cuota/tokens:** baja.
- **Productividad real:** 1 noticia por run.
- **Puntuación técnica:** Fiabilidad 7 | Productividad 6 | Eficiencia cuota 8

#### P10 — Curador de Historias Instagram
- **ID y archivo(s):línea:** `.github/workflows/historias.yml:1`
- **Función real:** genera Stories de Instagram (foto/normal), TTS con Gemini `v1beta`, respeta reglas de alternancia (no Story al día siguiente de otra salvo `FORZAR_STORY=true`).
- **Qué ve / lee:** `SHEET_ID`, `DRIVE_FOLDER_ID`, `FOTOTECA_FOLDER_ID`, `GCP_SA_KEY`, `META_IG_ID`, `META_ACCESS_TOKEN`, `GEMINI_API_KEY`, secretos de IA.
- **Qué analiza / transforma:** selecciona foto de la fototeca, genera locución TTS, programa story.
- **Con quién se comunica y para qué:** Meta IG API, Google Drive, Sheets, Gemini TTS.
- **Qué guarda y dónde:** stories programadas en Sheets.
- **¿Lo logra de verdad?** PARCIAL. Run `53130419003`: story programada (modo foto, sin TTS). Run `07:59`: TTS falló 12× con `400 INVALID_ARGUMENT Unknown name "speechConfig"` (fix `v1beta` aplicado en `story_curator.py` pero no verificado en run real con TTS).
- **Cuello de botella / punto ciego:** TTS Gemini inestable (4 modelos × 3 claves fallando); no hay detección de 400 para abortar el bucle de modelos/claves.
- **Eficiencia de cuota/tokens:** TTS Gemini (pago por uso).
- **Productividad real:** 1 story por run cuando funciona.
- **Puntuación técnica:** Fiabilidad 5 | Productividad 5 | Eficiencia cuota 5

#### P11 — Modo Legado (Dead Man's Switch)
- **ID y archivo(s):línea:** `.github/workflows/legado.yml:1`
- **Función real:** cada día a las 09:00 UTC ejecuta `legado_bot.py`: publicación de respaldo si hay inactividad; modos `CARRUSEL`, `MIXTO`, `PERIODICO`, `CRONICA_HUERTA`, `DOCUMENTAL_TV`, `CINE_HUERTA` — **INTOCABLES** (legado).
- **Qué ve / lee:** `SHEET_ID`, `GCP_SA_KEY`, `DRIVE_UPLOAD_URL`, `DRIVE_FOLDER_ID`, secretos de IA y Meta, `GITHUB_TOKEN`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `DISCORD_WEBHOOK_URL`.
- **Qué analiza / transforma:** detecta inactividad, publica contenido de respaldo.
- **Con quién se comunica y para qué:** Meta, Sheets, Drive, GitHub (issues), Telegram, Discord.
- **Qué guarda y dónde:** estado de publicaciones en Sheets.
- **¿Lo logra de verdad?** OK (run `53169601209`, 2m34s).
- **Cuello de botella / punto ciego:** ninguno activo (vigilancia pasiva).
- **Eficiencia de cuota/tokens:** 0 IA.
- **Productividad real:** solo si se activa el dead man's switch.
- **Puntuación técnica:** Fiabilidad 9 | Productividad 6 | Eficiencia cuota 9

#### P12 — Reanalizador Forense Alta Producción
- **ID y archivo(s):línea:** `.github/workflows/alta_produccion_hemeroteca.yml:1`
- **Función real:** 3 veces/día (02:00, 09:30, 16:00 UTC) ejecuta `reanalizador_alta_produccion.py`: reprocesa filas de hemeroteca (lote 45, 2 enriquecidas por ejecución).
- **Qué ve / lee:** `SHEET_ID`, `GCP_SA_KEY`, `DRIVE_FOLDER_ID`, `DRIVE_UPLOAD_URL`, secretos de IA.
- **Qué analiza / transforma:** reanaliza filas pendientes de hemeroteca con visión/texto, enriquece metadatos.
- **Con quién se comunica y para qué:** Sheets, Drive, proveedores IA (Gemini, Groq, Z.AI, SambaNova, NVIDIA, Cohere, Cloudflare, OpenRouter, Mistral).
- **Qué guarda y dónde:** filas enriquecidas en Sheets.
- **¿Lo logra de verdad?** OK. Run `53174482155`: `Procesadas: 2 | Enriquecidas: 2 | Desgloses: 0 | Descartadas: 0 | Fallidas: 0` de 2144 filas totales.
- **Cuello de botella / punto ciego:** lotes pequeños (2/ejecución de 2144); tardaría ~1072 ejecuciones en cubrir todo.
- **Eficiencia de cuota/tokens:** IA por fila procesada.
- **Productividad real:** 2 filas enriquecidas por run.
- **Puntuación técnica:** Fiabilidad 7 | Productividad 4 | Eficiencia cuota 6
- **Mejoras Nivel A 2027-01-02 (rama `fix/nivel-a-busqueda-mejoras`):** `_motivo_salto_reanalizador` separa `sin_archivo` (sin `file_id` de Drive) de `final` (ya `UTILIZADO`), y el resumen añade los contadores `Sin archivo Drive` y `Finales`.

#### P13 — Archivo RAG Híbrido (SQLite FTS5 + Vectores)
- **ID y archivo(s):línea:** `.github/workflows/indexar_rag.yml:1`
- **Función real:** cada día a las 05:40 UTC ejecuta `archivo_rag.py`: indexa documentos en SQLite FTS5 + sqlite-vec + fastembed; resultados cifrados antes de subir.
- **Qué ve / lee:** `SHEET_ID`, `GCP_SA_KEY`, `DRIVE_UPLOAD_URL`, `WEBAPP_SECRET`, secretos de IA.
- **Qué analiza / transforma:** extrae texto de documentos, genera embeddings, indexa para búsqueda semántica.
- **Con quién se comunica y para qué:** Sheets, Drive, modelos de embeddings locales (fastembed).
- **Qué guarda y dónde:** `out_rag/` cifrado (artifact 14 días), índice SQLite.
- **¿Lo logra de verdad?** OK.
- **Cuello de botella / punto ciego:** cifrado antes de subir (protege repo público), pero sin métricas visibles de cobertura.
- **Eficiencia de cuota/tokens:** 0 IA (embeddings locales).
- **Productividad real:** indexación semántica de documentos.
- **Puntuación técnica:** Fiabilidad 8 | Productividad 7 | Eficiencia cuota 8
- **Mejoras Nivel A 2027-01-02 (rama `fix/nivel-a-busqueda-mejoras`):** `_guardar_estado_rag` usa `_sheets_exec` para reintentar `HttpError` 429/500/503 (prueba 30).

### Procesos de calidad, CI y ops

#### P14 — Guardián CI
- **Archivo:** `.github/workflows/ci_tests.yml:1`
- **Trigger:** push/PR en `main` + `workflow_dispatch`
- **Qué hace:** `ruff check . --select E9,F63,F7,F82,F823` + `ruff check . --select F401,B,S --ignore S110,S112,S311,S603` + `actionlint` + `npx tsc --noEmit` + `npx remotion compositions` + `python auditor_appsscript.py --check` + `python tests_sistema.py` + `trufflehog` (seguridad).
- **Nota clave:** rompió en pushes directos a `main` (29-30 dic) por `salzillo_bot.py` y `departamento_audiovisual.py` (sin PR).
- **Reanálisis 2027-01-02:** 66 usos de acciones en 31 workflows, todos anclados a SHA de 40 caracteres (19 SHA únicos, todos HTTP 200 en GitHub; `actions/cache/restore` y `actions/cache/save` existen en el SHA fijado); 21 contenedores usan el digest `sha256:62b596a2...` (GHCR HTTP 200). `Guardián CI` en `main` `5f3b8ec5` en verde (run `53277575627`, tras PR #240). `ty check` devuelve 102 diagnósticos informativos (código de salida 1; el CI lo permite con `continue-on-error`).

#### P15 — Auto-Fix Guardián CI
- **Archivo:** `.github/workflows/ci_autofix.yml:1`
- **Trigger:** `workflow_run` fallo en `main` + `workflow_dispatch`
- **Qué hace:** `scripts/ci_autofix_ty_ruff.py` (IA, max 12 archivos, 2 intentos, 660 s) para auto-reparar fallos de CI.
- **Nota clave:** falló 2 veces el 30-dic.

#### P16 — Watchdog Auto-Reparación
- **Archivo:** `.github/workflows/watchdog.yml:1`
- **Trigger:** `workflow_run completed` de 19 workflows + `workflow_dispatch`
- **Qué hace:** `watchdog_autofix.py`: diagnostica, reintenta o abre PR de reparación.
- **Nota clave:** se dispara en cascada; group `watchdog-<id>`.

#### P17 — Auditor Global del Ecosistema
- **Archivo:** `.github/workflows/auditor_sistema.yml:1`
- **Trigger:** `30 22 * * *` + `workflow_dispatch`
- **Qué hace:** backup 7 días (tags `backup-*`), backup de Sheets, radar tecnológico, alertas TG/Discord/Healthchecks.
- **Hallazgos del run `53079068550` (2027-01-01 02:57:53Z):** backup 49 pestañas (2837 KB), 6 `ValueError` de fecha en `auditor_sistema.py:518`, `HttpError 400` en `Config_Sistema` ausente. **No se verificaron** `Cola_Reels`, `Salzillo_Indice`, `ERROR_IA`, `PROCESANDO` en el log (0 coincidencias).
- **Revisión 2027-01-02 (logs reales):** los runs fallidos `53211510913` (#111) y `53216140675` (#112) del Ecosistema son anteriores al merge de PR #233 (`313563b2`, 23:47Z) y fallaron por el SHA inválido `actions/upload-pages-artifact@de08ba5...`; en `main` está anclado a `184611a9...` (v5.0.1) y los 21 usos de acciones (19 SHA únicos) responden HTTP 200. El workflow sigue `active`; no hubo run posterior al merge (último comprobado 2027-01-02 09:23Z).
- **Cola_Reels (Sheets, solo lectura, 2027-01-02 09:23Z):** las 4 filas en `ERROR` (254, 255, 257, 258; 30/12/2026) son rechazos de QA (`ERROR: QA Departamento rechazó MP4` / `Fallo higiene editorial`), no fallos técnicos de API. `auditor_sistema.py` ahora las registra como nota editorial con filas y última fecha, separadas de los `ERROR` técnicos; siguen pendientes de reencolar o descartar por el propietario.

#### P18 — Auditor Creativo Reels
- **Archivo:** `.github/workflows/auditor_creativo.yml:1`
- **Trigger:** `30 6 * * 1` + `workflow_dispatch`

#### P19 — Laboratorio Modos Reels
- **Archivo:** `.github/workflows/lab_modos.yml:1`
- **Trigger:** `workflow_dispatch` (sin schedule)
- **Qué hace:** `lab_modos.py`: crea PRs de mejora en sandbox, acciona `ia_comite`, acciones de reparación automática.
- **Nota clave:** falló 31-dic 02:54 (parche en `salzillo_agentes.py` no coincide, modelos saturados, Groq 429).

#### P20 — Auto-Update Stack (Remotion + Video Tools)
- **Archivo:** `.github/workflows/auto_update_stack.yml:1`
- **Trigger:** `15 5 * * 1` + `workflow_dispatch`
- **Qué hace:** bump de versiones Remotion + PR automático.
- **Nota clave:** usa `git push -f` (línea 131).

#### P21 — Build Docker Base
- **Archivo:** `.github/workflows/docker_base.yml:1`
- **Trigger:** `0 1 * * 0` + push a `Dockerfile`/`requirements.txt`/`remotion_tv/package.json`
- **Qué hace:** construye imagen `ghcr.io/correlativasmurcianas/correlativas-base` con tags :sha/:prev/:latest; smoke test con `tests_sistema.py`; rollback a :prev disponible.
- **Nota clave:** falló 31-dic 17:32 por conflicto `google-genai` vs `marker-pdf`/`torch` en `Dockerfile:51` (`ResolutionImpossible`).
- **Reanálisis 2027-01-02:** últimos builds en `main` en verde (`53216001213` 23:25Z y `53206489846` 22:03Z); el fallo de `Dockerfile:51` está resuelto.

#### P22 — Dependabot Auto-Merge
- **Archivo:** `.github/workflows/dependabot_automerge.yml:1`
- **Trigger:** `35 * * * *` + `workflow_dispatch`
- **Qué hace:** auto-merge squash de PRs de Dependabot minor/patch (excluye `torch`).
- **Nota clave:** falló 31-dic 18:58 por `fatal: not a git repository`; corregido en `8146d7d1` (31-dic 19:01) usando `gh` con `GH_REPO` sin checkout. Sin run posterior verificado.

#### P23 — Deploy GitHub Pages
- **Archivo:** `.github/workflows/ecosistema_diario.yml:507`
- **Trigger:** tras éxito del orquestador P1 (modo completo/landing/schedule)
- **Qué hace:** `actions/deploy-pages` con `pages: write`, `id-token: write`.

### Apps Script / Worker / Apps externos

#### P24 — Apps Script Code.gs
- **Ubicación:** fuera del repo (script.google.com, no versionado en git)
- **Qué hace:** webapp `cron=publicar` (invocado por P3), `?cron=tg_updates` (cola Telegram, usado por P25/P4), Drive uploads.
- **Nota clave:** cambios no reversibles desde el repo.

#### P25 — Cloudflare Worker Telegram
- **Archivos:** `tg_webhook_worker.js:1` + `wrangler.toml`
- **Qué hace:** `/webhook` (guarda updates en KV `TG_UPDATES`), `/status`.
- **Nota clave [RIESGO]:** `TG_WHOOK_SECRET` en texto plano en `wrangler.toml:12`.

#### P26 — Runner autoalojado
- **Archivo:** `.github/workflows/runner_autoalojado_check.yml:1`
- **Qué hace:** comprobación de salud del runner `[self-hosted, murcia-local]`.
- **Autoría y estado:** creado por Freebuff en el commit `80810ca8` (31-dic 2026), rama `feat/runner-autoalojado`, fusionado en el PR #122. Solo `workflow_dispatch`, sin secretos ni `pull_request`; guía en `RUNNER_AUTOALOJADO.md`. No verificado si el runner está registrado/conectado.

#### P27 — Libro Historia Semana Santa de Murcia
- **Archivo:** `.github/workflows/libro_murcia.yml:1`
- **Trigger:** `10 6 * * *` + `workflow_dispatch`
- **Qué hace:** `libro_bot.py` + Typst; genera capítulos del libro.
- **Hallazgo:** run `53154453753` (2027-01-01, 8m45s): capítulo PERDÓN (68 hitos, 78 págs), 1 PDF subido a Drive.

#### P28 — Obra Biográfica y Catálogo Salzillo (Typst)
- **Archivo:** `.github/workflows/libro_salzillo.yml:1`
- **Trigger:** `30 5 * * 0` (domingos) + `workflow_dispatch`
- **Qué hace:** `salzillo_libro_bot.py`; venv HTR CPU (torch≤2.14, torchvision≤0.29 por REGLAS_SISTEMA.md:12).
- **Hallazgo:** run fallido `52773574908` (30-dic): `HttpError 429` quota Sheets `ReadRequestsPerMinutePerUser` (límite 60/min). No hay runs hoy (viernes, cron solo domingos).
- **Mejoras Nivel A 2027-01-02 (rama `fix/nivel-a-busqueda-mejoras`):** ICCU OAI devuelve la causa real y marca `LAGUNA_ABIERTA` si falla; `obtener_resumen_circuitos` añade `impacto_cooldown` por dominio y rango de años; corregidos los 5 diagnósticos `ty` de `salzillo_grafologia.py` (`types.Content`/`from_text`, `data=json.dumps(pay)`); `ty check salzillo_grafologia.py` OK.

#### P29-P33 — Menores (buscar nombre, purgar duplicados, dossier, test Telegram)
- `buscar_nombre.yml`, `purgar_hemeroteca.yml`, `dossier_entrevista.yml`, `test_telegram.yml`: `workflow_dispatch`, bajo impacto.

---

## 2. Mapa de conexiones entre procesos

```mermaid
flowchart TD
    TG[Telegram Usuario] -->|clics| TW[(Cloudflare Worker<br/>tg_webhook_worker.js + KV TG_UPDATES)]
    TW -->|getUpdates / /updates| D[Detector Rápido P2<br/>cada 5 min]
    D -->|repository_dispatch| E[Ecosistema P1<br/>cron 4x/día]
    GS[Google Sheets<br/>Plano de Control] -->|importar| E
    E -->|auditar| FB[Auditor FB YT TikTok Threads]
    E -->|videoteca| V[Videoteca Histórica]
    E -->|preparar guiones| PR[ecosistema_preparador P1]
    PR -->|encolar| TGH[telegram_aprobacion_hub]
    PR -->|render FB reels| FR[fb_reels_fabrica]
    FR -->|publicar| FP[fb_publicador_aprobado]
    E -->|publicar YT/TikTok/Threads| YT[youtube/tiktok_threads_especialistas]
    E -->|landing/funnel| MF[monetizacion_funnel + landing]
    E -->|resumen público| PS[estado_publico/resumen_ecosistema.json]
    GS <-->|sincronizador bidireccional| SC[sincronizador_plano_control]
    AS[Apps Script Code.gs<br/>fuera del repo] -->|webhook cron=publicar| VP[Vigilante P3]
    AS -->|cola tg_updates| TW
    AS -->|Drive uploads| PR & FP & comment_bot
    CI[Guardián CI P14] -->|fallo| AF[Auto-Fix P15]
    CI -->|fallo| WD[Watchdog P16]
    E & Fábrica Reels & Historias & ... --> WD
    WD -->|PR de reparación| CI
    BOTS[Bots diarios P6-P12] -->|guardan en Sheets/Drive| GS
    AG[Auditor Global P17] -->|backup 7d| BT[tags backup-*]
    BM[Modo Legado P11] -->|Dead Man's Switch| FP
```

### Tabla de dependencias y puntos únicos de fallo

| Proceso | Depende de | Punto único de fallo |
|---------|-----------|---------------------|
| P1 Ecosistema | P2 (despacho), GS (Sheets), contenedor `correlativas-base`, secretos Meta/YT/TikTok/Threads | `estado/ecosistema.db` solo en `actions/cache` (clave `run_id`, sin SLA) → si falla restauración, se parte de cero |
| P2 Detector TG | `TELEGRAM_BOT_TOKEN`, `TG_WORKER_URL`, `GH_PAT` | Worker Cloudflare (fuera del repo); si falla getUpdates (409), depende del Worker |
| P3 Vigilante | `DRIVE_UPLOAD_URL` + `WEBAPP_SECRET` (Code.gs) | Code.gs no versionado en git → cambio no reversible desde el repo |
| P14 Guardián CI | contenedor base, ruff/ty/actionlint | Pushes directos a `main` rompen CI (histórico 29-30 dic, contra flujo git AGENTS.md) |
| P28 Salzillo | torch CPU ≤2.14, modelos HTR (Ticha/McCATMuS), `GEMINI_API_KEY` | `MAX_SEGUNDOS_TURNO=900`; 13 `ERROR_IA_REINTENTAR` observados (plan doc) |
| P17 Auditor | `GITHUB_PAT`, Sheets, `BACKUP_ENC_KEY` | Sin `BACKUP_ENC_KEY` no se sube snapshot cifrado (`auditor_sistema.yml:99`) |

---

## 3. Fallos reales de CI y errores recientes (verificados con logs)

| Run ID | Workflow | Fecha UTC | Error real (evidencia literal) | Estado |
|--------|----------|-----------|-------------------------------|--------|
| 53009074534 | Build Docker Base | 31-dic 17:32 | `ResolutionImpossible: google-genai<4,>=3.12` vs `marker-pdf 1.10.2` depende `google-genai<2.0.0`; `Dockerfile:51` | HECHO VERIFICADO |
| 52889807079 | Laboratorio Modos Reels | 31-dic 02:54 | `RuntimeError: Error parche en salzillo_agentes.py: Parche #1 no coincide` (`lab_modos.py:1257,1399,1555,1572`); modelos saturados, Groq 429 | HECHO VERIFICADO |
| 53021212135 | Dependabot Auto-Merge | 31-dic 18:58 | `fatal: not a git repository` (job sin `actions/checkout`) | HECHO VERIFICADO |
| 53050017001 / 52999661612 | Ecosistema | 31-dic 22:40 / 16:28 | `B905 zip() without strict=` en `salzillo_buscador_lagunas.py:2282` (QA Fail-Closed) | HECHO VERIFICADO |
| Pushes directos 29-30 dic | Guardián CI | 29-30 dic | ruff/ty fallos en `salzillo_bot.py`, `departamento_audiovisual.py` (pushes directos a `main`) | HECHO VERIFICADO |

**Causa raíz verificada de la ruptura CI del 30-dic:** pushes directos a `main` (contra el flujo git de AGENTS.md) sin PR → Guardián CI falló. Corregido vía PRs #223/#224/#225.

---

## 4. Tabla de poda de `modos_lab_plugins/`

| Modo | Archivo | Último uso / refs | Acción | Riesgo | Evidencia |
|------|---------|-------------------|--------|--------|-----------|
| Plantilla limpia | `prensa_macro_doc.py` | `PLANTILLA_LIMPIA_PLUGIN` en `lab_modos.py:74` | MANTENER | bajo | `lab_modos.py:74` |
| Paquete | `__init__.py` | actualizado 2026-12-26 | MANTENER | nulo | `git log` |
| curiosidades_cofradía | `curiosidades_cofradia.py` | creado 2026-12-26, sin refs en flows | RETIRAR o UNIFICAR | bajo | `git log -- modos_lab_plugins/` |
| comparativa_legajos | `comparativa_legajos.py` | creado 2026-12-26 | RETIRAR o UNIFICAR | bajo | idem |
| cronología_acelerada | `cronologia_acelerada.py` | creado 2026-12-26 | RETIRAR o UNIFICAR | bajo | idem |
| duelo_titulares | `duelo_titulares.py` | creado 2026-12-26 | RETIRAR o UNIFICAR | bajo | idem |
| expediente_censurado | `expediente_censurado.py` | creado 2026-12-26 | RETIRAR o UNIFICAR | bajo | idem |
| hemeroteca_lupa_viva | `hemeroteca_lupa_viva.py` | creado 2026-12-14, act. 2026-12-26 | RETIRAR o UNIFICAR | bajo | idem |
| modo_1797681671847 | `modo_1797681671847.py` | creado 2026-12-20 (LAB_TEND) | RETIRAR o UNIFICAR | bajo | idem |

Ningún plugin aparece en los 31 workflows. Los modos **legados reales** (`CARRUSEL`, `MIXTO`, `PERIODICO`, `CRONICA_HUERTA`, `DOCUMENTAL_TV`, `CINE_HUERTA`) viven en `reels_maker.py:1952-2032` y `legado_bot.py:88-91` — **INTOCABLES**.

---

## 5. Cola priorizada de procesos (1 proceso por sesión)

| Prioridad | Proceso | Motivo |
|-----------|---------|--------|
| 1 | **P1 Ecosistema Omnicanal** | 4 runs/día, más fallos acumulados (29-31 dic), 12 pasos, más secretos, cuota IA en auditores+preparador+fábrica, estado SQLite volátil |
| 2 | P6 Bot Correlativas diario | 0 guardados; Archivo Murcia 403; Hispana 429 |
| 3 | P7 Bot Hemerotecas | 0 guardados; 45 candidatos saltados por memoria; timeouts SSL |
| 4 | P28/P17 Salzillo + Auditor | 13 `ERROR_IA_REINTENTAR`; modelos vacíos; cooldown IA |
| 5 | P24/P3 Code.gs / Vigilante | espejo FB omitido por faltar `META_PAGE_ID`; secreto fuera del repo |
| 6 | P10 Historias/TTS | 12 fallos TTS `400 INVALID_ARGUMENT` (fix v1beta aplicado; verificar en run real) |
| 7 | P8 Cazador | Groq 429 / Cloudflare 401 / SambaNova 402; ruido JSON |
| 8 | P11 Legado | modos intocables; solo vigilancia |
| 9 | P29-P33 menores | dispatch manual, bajo impacto |

**PROCESO FOCO recomendado para la próxima sesión: P1 Ecosistema Omnicanal.**

---

## 6. Reanálisis completo 2027-01-02 (evidencia)

- **Validaciones locales:** ruff bloqueante y de calidad OK; actionlint OK (31 workflows); compileall OK; `tests_sistema.py` 37 OK (5 skipped); `tests_ecosistema_completo.py` 25 OK (13 previos + 12 nuevos de excepciones silenciosas); `auditor_appsscript.py --check` OK. `ty check .` devuelve 102 diagnósticos informativos (código de salida 1; el CI lo permite con `continue-on-error`), repartidos sobre todo en `herramientas_respaldo.py` 17, `bot_cazador_sucesos.py` 13, `bot_laverdad_carm.py` 10, `main.py` 5, etc.; sin diagnósticos nuevos en los archivos tocados.
- **Workflows y seguridad:** 66 usos de acciones en 31 workflows, todos anclados a SHA de 40 caracteres; 19 SHA únicos comprobados (HTTP 200 en GitHub). 21 contenedores usan el digest `sha256:62b596a2...` (manifiesto GHCR HTTP 200). Solo `runner_autoalojado_check.yml` usa self-hosted (manual y sin secretos). Sin secretos en texto plano detectados en el repo; `wrangler.toml` sin secreto. `Guardián CI` en `main` `313563b2` en verde (run `53218509646`).
- **Último run de Ecosistema:** #112 (`53216140675`, 1-ene 23:26Z) falló antes del merge de #233; no hay run posterior verificado. Próximo cron 08:15 UTC; conviene lanzar uno manual tras el merge.
- **Hallazgos abiertos:** cortacircuito RegMurcia corregido y fusionado (PR #236); caché de prompts persistente entre runs fusionado (PR #237, pendiente de verificar el primer run real); `landing_y_pwa_pages.py` ausente pero opcional (`ecosistema_diario.yml:349-351` usa `landing_generador_static.py`); **29 `except: pass` revisados el 2027-01-02:** 26 corregidos con aviso visible/registro en 8 archivos (rama `fix/excepciones-silenciosas-respaldo-salzillo`, PR abierto) y 3 fallbacks esperados sin cambio (`comment_bot.py:335` introspección de firma, `lab_modos.py:241` SyntaxError para TSX/TS/HTML/YAML, `legado_bot.py:503` caja de recorte legacy inválida); comentarios `TODO` obsoletos sobre `:latest` en 21 workflows aunque ya usan digest; `ty` con 102 diagnósticos informativos.
- **PR #234 (Remotion 4.0.551 → 4.0.553):** fusionado en `main` (`289dfa0d`); solo cambia `remotion_tv/package.json` (11 versiones exact-pin, sin lock). Run `53218694081` en verde con todos los pasos (incluye tsc, compositions, ruff, tests) y los 11 paquetes `4.0.553` existen en npm. `Guardián CI` del PR (`53219091071`) estaba en `action_required`; el merge se hizo igualmente. Falta verificar el rebuild de `docker_base.yml` posterior al merge (candidato con backup `:prev`; builds previos en verde: `53216001213`, `53206489846`).
- **PR #241 (Auditor separa rechazos QA en Cola_Reels):** fusionado en `main` (`8cd68a42`); 1 prueba nueva. Base de la rama `fix/nivel-a-busqueda-mejoras`.
- **Mejoras Nivel A de búsqueda (2027-01-02, rama `fix/nivel-a-busqueda-mejoras`, PR #242):** NER/HTR cacheados por proceso y aviso único de fallo NER; RegMurcia con caché negativa ampliada y persistida en `RAG_Estado`; `_guardar_estado_rag` con `_sheets_exec`; `ia_comite` con cooldown persistente 401/402 (24 h) y `_prompt_excede_groq` con imágenes; ICCU con causa y `LAGUNA_ABIERTA`, `impacto_cooldown` en Salzillo y fixes `ty` de `salzillo_grafologia.py`; reanalizador separa `sin_archivo` de `final`. Validaciones locales: ruff 2/2 OK, compileall OK, `git diff --check` OK, `tests_sistema.py` 37 OK (5 skipped), `tests_ecosistema_completo.py` 33 OK (7 nuevas); `ty check .` 101 diagnósticos informativos en sandbox (sin nuevos en archivos tocados) y `ty check salzillo_grafologia.py` OK. Sin tocar legado, apps script, secretos ni YAML.
- **Verificación real tras PR #242:** Guardián CI del merge `53283432566` en verde (10:18Z); run #113 del Ecosistema en verde (10:03:53Z, 22 pasos) con `prompt-cache-53281069972-1` guardada (1956 bytes) y `ecosistema-db-53281069972` guardada; run #114 iniciado 10:10Z sobre `8cd68a42` (antes de fusionar #242), no valida los cambios nuevos. El run #78 del Cazador (10:12Z, SHA `8cd68a42`) mostró `GLiNER.from_pretrained` descargando 5 archivos (~47 s) y fallando por `DebertaV2Model` ausente; la rama `fix/gliner-precheck-transformers` (PR #245) evita esa descarga y añade la prueba 34.
- **PR #244 (Lab, `reels_maker.py`):** fusionado en `main` (`147eb097`, 10:18Z); base de la rama `fix/gliner-precheck-transformers`.
- **PR #245 (pre-check GLiNER):** fusionado en `main` (`b98b5e82`); añade el pre-check de `DebertaV2Model` y la prueba 34.
- **Nivel B GLiNER (2027-01-02, rama `fix/gliner-contenedor-deps`, PR abierto):** `requirements.txt` fija `torch>=2.15,<2.16` y `gliner>=0.2.31,<0.3`; `sentence-transformers>=3.0,<4` mantiene `transformers` 4.57.x. El smoke test de `docker_base.yml` importa `DebertaV2Model` y `GLiNER` y carga `urchade/gliner_medium-v2.1` con una predicción corta. Validaciones locales: ruff 2/2 OK, actionlint OK, compileall OK, `git diff --check` OK, `tests_sistema.py` 37 OK (5 skipped), `tests_ecosistema_completo.py` 35 OK (prueba 35 nueva); `ty check .` sin nuevos en archivos tocados. Sin Docker en sandbox: la imagen y el smoke test real los valida `Build Docker Base` al fusionar; después hay que actualizar el digest en los 22 usos de 21 workflows.

## 7. Metadatos de auditoría

- **LAST_AUDITED_COMMIT:** `b98b5e82`
- **Hash de commit base para futuras sesiones incrementales:** `b98b5e82`
- **Archivos no trackeados en el momento de la auditoría:** `Guia_Runner_ASUS_X101CH.pdf`, `INFORME_HERRAMIENTAS_Y_REPOSITORIOS.md`
- **Herramientas candidatas a verificar web (no verificadas en esta sesión):** `requests-cache`, `tenacity`, `instructor`, `pydantic`, `trafilatura`, `crawl4ai`, `docling` (ver `ESTADO_PROYECTO.md` para tabla fija).
