# ESTADO_PROYECTO.md — Estado vivo del proyecto `correlativasmurcianas/bot-correlativas`

**Última actualización:** 2027-01-02
**Sesión:** Arreglo Nivel B de GLiNER en el contenedor (rama `fix/gliner-contenedor-deps`)
**Commit base (LAST_AUDITED_COMMIT):** `b98b5e82` (`origin/main`, incluye PR #238, #240, #241, #242, #244 y #245)

---

## 1. Resumen de la sesión 2027-01-01 (auditoría inicial)

> **Reanálisis 2027-01-02:** estado al cierre de la sesión: PR #233, #234, #235, #236, #237, #238 y #240 fusionados; `main` en `5f3b8ec5`. Validaciones locales en verde (ruff 2/2, actionlint, compileall, `tests_sistema.py` 37 OK con 5 skipped, `tests_ecosistema_completo.py` 26 OK). De los 29 `except: pass` detectados, 26 están corregidos en `main` (PR #238, 12 pruebas nuevas) y 3 son fallbacks esperados sin cambio. `ty check .` mantiene 102 diagnósticos informativos (sin diagnósticos nuevos en los archivos tocados). Los runs fallidos #111/#112 del Ecosistema fueron anteriores a PR #233; los 21 usos de acciones (19 SHA únicos) responden HTTP 200 y no hay aún run posterior. Las 4 filas `ERROR` de `Cola_Reels` son rechazos QA del 30/12/2026 (filas 254, 255, 257, 258), no fallos técnicos; el Auditor las pasa a nota editorial. Detalle en `MAPA_SISTEMA.md` y en la tabla de métricas siguiente.

> **Sesión 2027-01-02 (Nivel A de búsqueda, rama `fix/nivel-a-busqueda-mejoras`):** sin tocar legado. Se cachean por proceso los modelos NER (GLiNER/spaCy) y OCR (Surya/TrOCR) y el fallo NER se avisa una sola vez; RegMurcia amplía la caché negativa a páginas con 0 documentos nuevos y la persiste en `RAG_Estado`; `_guardar_estado_rag` reintenta con `_sheets_exec`; `ia_comite` persiste cooldown 401/402 durante 24 h y mide el prompt de Groq con imágenes; Salzillo añade causa explícita y `LAGUNA_ABIERTA` en ICCU, `impacto_cooldown` por dominio/años y corrige los diagnósticos `ty` de `salzillo_grafologia.py`; el reanalizador separa `sin_archivo` de `final`. 7 pruebas nuevas (tests 27-33). PR #242 fusionado en `main` (`ccb5d94d`, Guardián CI en verde `53283432566`); run #113 del Ecosistema en verde y primera caché de prompts persistida (`prompt-cache-53281069972-1`). Nueva rama `fix/gliner-precheck-transformers`: evita que `GLiNER.from_pretrained` descargue 5 archivos (~47 s) si `transformers` no tiene `DebertaV2Model` (evidencia: run #78 del Cazador, SHA previo a #242).

> **Sesión 2027-01-02 (Nivel B GLiNER, rama `fix/gliner-contenedor-deps`):** aprobado por el propietario. `requirements.txt` fija `torch>=2.15,<2.16` (la 2.16 eliminó `torch.jit.script`, que `transformers` 4.x usa en DeBERTa-v2) y `gliner>=0.2.31,<0.3`; `sentence-transformers>=3.0,<4` mantiene `transformers` 4.57.x. El smoke test de `docker_base.yml` importa `DebertaV2Model`/`GLiNER` y carga `urchade/gliner_medium-v2.1` con una predicción corta. 1 prueba nueva (test 35). Tras fusionar, `Build Docker Base` reconstruye la imagen; el digest nuevo se actualizará en los 22 usos de 21 workflows en un PR posterior.

1. **Auditoría global inicial (Fase 0)** de los 31 workflows de GitHub Actions, ~90 scripts Python, Apps Script (Code.gs fuera del repo), Worker de Telegram (Cloudflare) y runner autoalojado. Evidencia completa en `MAPA_SISTEMA.md`.
2. **Causas raíz verificadas con logs reales** de los fallos de CI del 29-31 dic: pushes directos a `main` + `B905 zip()` en `salzillo_buscador_lagunas.py:2282` + conflicto `google-genai` vs `marker-pdf` en `Dockerfile:51` + parche `salzillo_agentes.py` no coincidente en `lab_modos.py:1257` + falta `actions/checkout` en `dependabot_automerge.yml`.
3. **Hallazgo de seguridad urgente:** `TG_WEBHOOK_SECRET` en texto plano en `wrangler.toml:12` (se corrige en este PR).
4. **Análisis "Facebook repite cofradía" (HIPÓTESIS, no confirmada con Sheets/DB):**
   - `clasificar_cofradia_key` mapea `salzill*` → `jesus` (`ecosistema_contratos.py:509-510`).
   - La rotación por cofradía solo reordena por carga previa en `cola_editorial_plataforma` + `programadas_plataforma` (`ecosistema_preparador.py:194-210`).
   - `sincronizador_plano_control.py:299,507` borra filas de esas tablas cuando el humano marca estados en `_ESTADOS_BORRAR` desde Sheets → el contador de rotación se resetea.
5. **Push del mapa histórico Salzillo falló** (run `53135123648`): 3 intentos rechazados por `GH013: Repository rule violations` (protección de rama `main`). El mapa quedó en Artifact y Drive.
6. **Decisiones del propietario:** PR 1 solo Nivel A; Nivel B en espera; no tocar `salzill*→jesus` hasta confirmar impacto en historiales; `wrangler.toml` es PR prioritario.

---

## 2. Métricas antes/después (actualizar en cada sesión)

| Métrica | Antes (2027-01-01) | Después (2027-01-02) | Notas |
|---------|--------------------|----------------------|-------|
| Runs con fallo de Ecosistema (7 días) | ~10 fallos 29-31 dic | último run #112 (`53216140675`) falló antes de #233 por SHA inválido `de08ba5...`; 21 usos / 19 SHA únicos HTTP 200 y workflow `active`; sin run posterior verificado a 2027-01-02 09:23Z | Lanzar `workflow_dispatch` para confirmar el run verde |
| Llamadas IA por run de Ecosistema | ~12-16 (estimación de código) | pendiente de medir | caché de prompts persistente entre runs fusionado en `main` (PR #237, `43fb1615`); falta verificar en run real |
| Documentos guardados por run (diario/hemeroteca) | 0 | 0 (sin cambios de fuentes) | Archivo Murcia 403; Hispana 429; PR #230 solo añade cortacircuitos/caché |
| Rotación de cofradía en FB | repite `jesus`/`salzillo` [HIPÓTESIS] | pendiente de medir | requiere Sheets/DB real; el sincronizador sigue borrando filas |
| Seguridad `wrangler.toml` | secreto en texto plano | corregido (valor en Secrets de Cloudflare) | falta rotar `TG_WEBHOOK_SECRET` |
| Validaciones locales (2027-01-02) | — | ruff 2/2 OK, actionlint OK, compileall OK, tests_sistema 37 OK (5 skipped), tests_ecosistema 26 OK (13 previos + 12 de excepciones silenciosas + 1 de clasificación Cola_Reels) | `ty check` devuelve 102 diagnósticos informativos (exit 1; el CI lo permite con `continue-on-error`); sin diagnósticos nuevos en los archivos tocados |
| Validaciones locales (Nivel A búsqueda) | `tests_ecosistema_completo.py` 26 OK; `ty check .` 102 diagnósticos | ruff 2/2 OK, compileall OK, `tests_sistema.py` 37 OK (5 skipped), `tests_ecosistema_completo.py` 33 OK (7 nuevos), `git diff --check` OK | PR #242 fusionado (`ccb5d94d`); Guardián CI del merge en verde (`53283432566`); `ty check .` 101 diagnósticos informativos en sandbox (sin nuevos en archivos tocados); `ty check salzillo_grafologia.py` OK |
| Validaciones locales (pre-check GLiNER) | `tests_ecosistema_completo.py` 33 OK | ruff 2/2 OK, compileall OK, `tests_sistema.py` 37 OK (5 skipped), `tests_ecosistema_completo.py` 34 OK (1 nuevo), `git diff --check` OK | `ty check .` sin nuevos en archivos tocados; actionlint no aplica (sin YAML); falta ver el CI del PR |
| GLiNER en contenedor | `GLiNER.from_pretrained` descarga 5 archivos (~47 s) y falla después por `DebertaV2Model` ausente (run #78, 2-ene 10:12Z) | `_obtener_modelo_gliner` comprueba `DebertaV2Model` en `transformers` antes de descargar; fallo con causa clara y una sola vez | 1 prueba nueva (test 34); sin cambio de dependencias |
| GLiNER en contenedor (Nivel B) | `torch 2.16` sin tope + `transformers 4.x` (por `sentence-transformers<4`) rompen DeBERTa-v2; GLiNER no carga | `requirements.txt` fija `torch>=2.15,<2.16` y `gliner>=0.2.31,<0.3`; smoke test del build carga el modelo y predice | 1 prueba nueva (test 35); el digest de workflows se actualiza tras el build |
| Validaciones locales (Nivel B GLiNER) | `tests_ecosistema_completo.py` 34 OK | ruff 2/2 OK, compileall OK, actionlint OK, `tests_sistema.py` 37 OK (5 skipped), `tests_ecosistema_completo.py` 35 OK (1 nueva), `git diff --check` OK | sin Docker en sandbox: la imagen y el smoke test real los valida `Build Docker Base` al fusionar; `ty check .` sin nuevos en archivos tocados |
| Ecosistema y caché de prompts (verificación real) | run #112 fallido (pre-#233); caché de prompts sin verificar | run #113 en verde (10:03:53Z, 22 pasos); `prompt-cache-53281069972-1` guardada (1956 bytes) y `ecosistema-db-53281069972` guardada | run #114 lanzado 10:10Z sobre `8cd68a42` (antes de fusionar #242), no valida aún los cambios nuevos |
| NER/HTR (GLiNER, spaCy, Surya, TrOCR) | modelos recargados en cada llamada; fallo GLiNER repetido por documento | modelos cacheados por proceso (locks + caché); fallo NER avisado 1 sola vez | 1 prueba nueva (test 27) |
| RegMurcia caché negativa | 227 peticiones/227 ok/0 guardados; sin caché si 0 docs nuevos | caché negativa también con 0 docs nuevos y persistida en `RAG_Estado` (`main_regmurcia_cache_negativa`, TTL 12 h, máx. 200 entradas) | 2 pruebas nuevas (tests 28 y 29) |
| RAG estado en Sheets | `HttpError 429` perdía el guardado | `_guardar_estado_rag` usa `_sheets_exec` (reintentos 429/500/503) | 1 prueba nueva (test 30) |
| IA proveedores | 401/402 repetían llamada cada run; Groq 413 por prompt con imágenes | cooldown persistente 24 h para 401/402; `_prompt_excede_groq` suma texto + imágenes | 1 prueba nueva (test 31) |
| Salzillo (ICCU/cooldown/ty) | ICCU OAI fallaba sin causa; cooldown sin impacto; 5 diagnósticos `ty` en `salzillo_grafologia.py` | causa explícita + `LAGUNA_ABIERTA`; `impacto_cooldown` por dominio/años; `types.Content` y `data=json.dumps(pay)` | 2 pruebas nuevas (test 32); `ty check salzillo_grafologia.py` OK |
| Reanalizador alta producción | saltos `sin_archivo` y `final` mezclados | `_motivo_salto_reanalizador` separa ambos y el resumen añade contadores `Sin archivo Drive` y `Finales` | 1 prueba nueva (test 33) |
| Cortacircuito RegMurcia | bucle enviaba hasta 3 consultas con el circuito abierto | corregido en `main.py` (corta al inicio del bucle); pruebas 10 y 11 en `tests_ecosistema_completo.py` | fusionado en PR #236 |
| Caché de prompts entre runs | solo duraba el run | `actions/cache/restore` + `actions/cache/save` para `estado/prompt_cache.json` con clave `prompt-cache-${{ github.run_id }}-${{ github.run_attempt }}`; 2 pruebas nuevas | fusionado en `main` (PR #237, `43fb1615`); falta verificar el primer run real |
| `except: pass` revisados | 29 en 10 archivos | 26 corregidos en 8 archivos con aviso visible/registro de error; 3 fallbacks esperados sin cambio (`comment_bot.py:335`, `lab_modos.py:241`, `legado_bot.py:503`) | PR #238 fusionado en `main` (`2d2b2d67`); 12 pruebas nuevas |
| Anclajes y contenedores | 1 SHA inválido (`upload-pages-artifact`), `setup-uv` a tag object | 66 usos anclados en 31 workflows; 19 SHA únicos HTTP 200 (recomprobado 2027-01-02); digest GHCR HTTP 200 | `Guardián CI` en `main` `5f3b8ec5` verde (run `53277575627`); SHA reparado en PR #233 (merge 23:47Z 2027-01-01); sin run posterior del Ecosistema |
| Cola_Reels (4 ERROR) | 4 filas en ERROR desde 30/12/2026 (`QA Departamento rechazó MP4` / higiene editorial) | Auditor las registra como nota editorial con filas (254, 255, 257, 258) y última fecha (30/12/2026); los ERROR técnicos siguen como alerta | leído en Google Sheets (solo lectura, 2027-01-02 09:23Z); pendiente reencolar o descartar (requiere permiso del propietario) |
| PR #234 Remotion 4.0.553 | 4.0.551 | run `53218694081` en verde; fusionado en `main` (`289dfa0d`) | `docker_base` se dispara al fusionar; rebuild posterior pendiente de verificar |

---

## 3. Cola priorizada de procesos (1 proceso por sesión)

| Prioridad | Proceso | Motivo |
|-----------|---------|--------|
| 1 | **P1 Ecosistema Omnicanal** | 4 runs/día, más fallos acumulados, 12 pasos, más secretos, cuota IA, estado SQLite volátil |
| 2 | P6 Bot Correlativas diario | 0 guardados; Archivo Murcia 403; Hispana 429 |
| 3 | P7 Bot Hemerotecas | 0 guardados; 45 candidatos saltados por memoria |
| 4 | P28/P17 Salzillo + Auditor | `ERROR_IA_REINTENTAR`; modelos vacíos; cooldown IA |
| 5 | P24/P3 Code.gs / Vigilante | espejo FB omitido; secreto fuera del repo |
| 6 | P10 Historias/TTS | 12 fallos TTS `400 INVALID_ARGUMENT` |
| 7 | P8 Cazador | Groq 429 / Cloudflare 401 / SambaNova 402 |
| 8 | P11 Legado | modos intocables; solo vigilancia |
| 9 | P29-P33 menores | dispatch manual, bajo impacto |

---

## 4. Qué toca en la próxima sesión

**Actualización 2027-01-02:** antes de abrir nuevos frentes:
1. ~~Corregir el cortacircuito de RegMurcia en `main.py:761-805` (el bucle de consultas debe respetar `_REG_CIRCUITO_HASTA`).~~ **Hecho y fusionado en `main` (`a8230ef3`, PR #236)**: el bucle corta si `_REG_CIRCUITO_HASTA` está abierto; 2 pruebas de regresión en `tests_ecosistema_completo.py`.
2. Verificar un run verde de «Ecosistema Omnicanal» en `main` tras el merge de PR #233 (`workflow_dispatch`, modo `completo` o `solo_auditorias`). Comprobado que los 21 usos de acciones (19 SHA únicos) responden HTTP 200; los runs #111/#112 fueron anteriores al merge de #233 y no hubo run posterior (último comprobado 2027-01-02 09:23Z).
3. ~~Revisar si se persiste `estado/prompt_cache.json` en `actions/cache` (hoy solo se guarda `estado/ecosistema.db`).~~ **Hecho y fusionado en `main` (`43fb1615`, PR #237)**: `actions/cache/restore` + `actions/cache/save` para `estado/prompt_cache.json`; 2 pruebas. Falta verificar el primer run real que restaure y guarde el archivo.
4. PR #234 (Remotion 4.0.553): fusionado en `main` (`289dfa0d`); falta comprobar el rebuild de `docker_base.yml` posterior al merge.
5. ~~Revisar los 29 `except: pass`...~~ **Revisado y fusionado en `main` (`2d2b2d67`, PR #238)**: 26 corregidos con aviso visible/registro y 12 pruebas nuevas; quedan 3 fallbacks esperados sin cambio. Los 102 diagnósticos informativos de `ty` siguen pendientes de revisar por proceso, sin tocar legado.
6. **Cola_Reels — 4 ERROR editoriales** (verificado en Sheets el 2027-01-02): las filas 254, 255, 257 y 258 (30/12/2026) son rechazos de QA, no fallos de API; el Auditor ya las separa como nota editorial (1 prueba nueva, tests_ecosistema 26 OK). Falta que el propietario las reencole (`PENDIENTE`) o las descarte.

**Proceso foco original: P1 Ecosistema Omnicanal — Nivel A (victorias rápidas, sin cambiar contratos):**

1. Añadir contadores por fuente y motivo de descarte al resumen público (`estado_publico/resumen_ecosistema.json`).
2. Caché negativa de Hispana SRU 429 + backoff exponencial en `videoteca_fuentes_y_buscador.py` y `main.py`.
3. Caché de prompts de `ia_comite.py` persistente por hash (no solo RAM TTL 3600s).
4. Deduplicación de cofradía en Facebook: añadir `usos_recientes_por_cofradia` a `_filtrar_nuevas_por_plataforma` para que `salzill*`→`jesus` no domine (SIN tocar el clasificador hasta confirmar impacto en historiales).
5. **Pendiente de investigar (próxima sesión):** APIs culturales/históricas abiertas de España/Murcia (alternativas más fiables que DDGS para los bots de hemeroteca): verificar con websearch real `datosabiertos.regiondemurcia.es` (CKAN API), `datos.gob.es`, y catálogos similares con API estable y gratuita.

**Anotación para el PR 2 (sincronizador_plano_control.py):**
> En `sincronizador_plano_control.py`, NO añadir `WHERE estado != 'ARCHIVADO'` si el objetivo es que Facebook no repita cofradía; al contrario, la rotación debe seguir contando los publicados/archivados recientes. El problema no es que cuenten los archivados, sino que las filas se BORRAN (`DELETE FROM cola_editorial_plataforma WHERE id_pieza = ?`, línea 299, y `DELETE FROM programadas_plataforma WHERE id_prog = ?`, línea 507) y el contador de rotación pierde ese historial. La solución correcta es NO borrar sino archivar (mantener la fila con estado `ARCHIVADO`) para que la carga por cofradía siga contando y las cofradías recién publicadas sigan siendo depriorizadas.

---

## 5. Estándar de Misión — criterio obligatorio de evaluación de TODOS los procesos

**Estándar de Misión (Cobertura Total y Cero Silencios):**

- **Misión Salzillo:** cobertura exhaustiva dentro y fuera de España de todo archivo, catálogo, referencia o pieza digitalizada (y registro explícito de lo NO digitalizado o inaccesible). Cero años con lagunas silenciosas en la cronología/libro de Salzillo: todo año sin fuente verificada debe quedar marcado explícitamente como `LAGUNA_ABIERTA` con causa real (403/429/sin digitalizar/sin consulta).
- **Procesamiento integral:** ningún archivo descargado (PDF, imagen, recorte, documento) puede quedar sin descifrar, transcribir o indexar; si falla OCR/HTR/lectura, debe registrarse en cola de reintento con causa exacta (nunca descartarse en silencio).
- **Semana Santa de Murcia ciudad:** búsqueda exhaustiva y deduplicada de anécdotas, sucesos, accidentes, curiosidades y esquelas de personas relevantes (priorizando fuentes hemerográficas y archivos locales/nacionales/internacionales).
- **Cero datos reciclados sin verificación:** si se usan logs o métricas de una sesión anterior, marcar `[DATO PREVIO NO RE-VERIFICADO]`.
- **Margen de fallo mínimo:** preferir siempre código determinista (0 tokens) para validación, deduplicación, control de años/lagunas y colas; reservar IA solo donde aporta juicio real, con salida estructurada y registro de coste/productividad.

**Aplicación obligatoria en procesos P1, P6, P7 y P28/P17:** cada sesión de mejora de estos procesos debe auditar explícitamente (a) años/lagunas sin cubrir, (b) archivos descargados pendientes de descifrar/OCR, (c) fuentes con 0 resultados o bloqueadas (403/429) y (d) incluir el bloque SEMÁFORO final.

---

## 6. Tabla fija de herramientas verificadas (no borrar entradas existentes)

| Herramienta / Versión | Qué hace | Para qué sirve aquí | Estado / Nota |
|----------------------|----------|---------------------|---------------|
| requests-cache 1.4.0 | Caché HTTP en SQLite (ligera) | Evitar repetir peticiones a APIs lentas | Evaluar para P1 | github.com/requests-cache/requests-cache (licencia BSD-2-Clause) |
| tenacity 9.2.1 (Apache-2.0) | Reintentos automáticos con backoff (Python 3.10+) | Evitar fallos puntuales de red/429 | Recomendada |
| instructor + Pydantic | Fuerza salida JSON válida con Gemini/Groq y reintenta si falla | Reducir fallos de parseo IA | Recomendada si solo hace falta JSON | github.com/instructor-ai/instructor (licencia MIT) |
| trafilatura 2.3.1 (GPL-3.0) | Extrae texto limpio de webs sin navegador (muy ligera) | Webs estáticas | GPL-3.0; en uso interno sin distribuir Docker no impone obligación de distribución | github.com/adbar/trafilatura |
| crawl4ai 0.9.7 (Apache-2.0 + atribución) | Descarga webs con JavaScript (Playwright/Chromium) | Solo webs JS dinámicas | Pesa bastante en Docker; usar >=0.9.7 por parches de seguridad de dic 2026 |
| docling v2.130.0 (MIT + pesos Apache-2.0) | OCR / PDFs complejos | Licencia más limpia frente a marker v2 (pesos OpenRAIL-M) y MinerU 4.0.7 | Recomendada para OCR/HTR de PDFs históricos | github.com/docling-project/docling |
| MinerU v4.x (Apache-2.0 + cláusula propia) | PDF → Markdown/JSON | PDFs históricos y documentos culturales | Se prioriza docling por ser más limpia; se mantiene como alternativa | github.com/opendatalab/mineru |
| scrapling 0.5.x (BSD-3-Clause) | Scraping ligero y adaptable de webs | Evaluar si hace falta scraping ligero sin GPL | Pendiente de evaluar | github.com/D4Vinci/Scrapling |
| actions/cache vs Sheets/SQLite | actions/cache es efímero (GitHub lo borra) | Usar Sheets o SQLite persistente como fuente de verdad; caché solo para ahorrar cuota | Recomendada para P1 |

---

## 6. Pendientes del propietario

1. **Rotar `TG_WEBHOOK_SECRET` en Cloudflare** (dashboard → Workers → Settings → Variables → Secret) tras fusionar este PR. El valor no se guarda en el repo.
2. **Verificar que el webhook de Telegram siga vivo** tras el cambio (`curl` al endpoint `/status` del Worker; debe responder `has_secret: true`).
3. **Crear pestaña `Config_Sistema` en Google Sheets** (Clave | Valor | Nota) para que `ia_comite` y `meta_api` persistan telemetría y versión (plan doc:101).
4. **Reencolar filas 254, 255, 257, 258 de `Cola_Reels`** (poner `PENDIENTE`) tras el despliegue de PR #225 para regenerar los reels rechazados por erratas. Verificado el 2027-01-02: siguen en `ERROR` (rechazo QA del 30/12/2026).
5. **Añadir secrets `META_PAGE_ID` y `FB_PAGE_ID`** si se quiere espejo en Facebook.
6. **Confirmar (con acceso a Sheets/DB) la HIPÓTESIS de "Facebook repite cofradía"** antes de tocar el clasificador `salzill*→jesus`.

---

## 7. Historial de sesiones

| Fecha | Sesión | PR | Estado |
|-------|--------|-----|--------|
| 2026-12-31 | Freebuff — Runner autoalojado (guía + workflow manual de comprobación) | `feat/runner-autoalojado` (PR #122) | MERGED |
| 2027-01-01 | Auditoría global inicial (Fase 0) + memoria viva + seguridad `wrangler.toml` | `chore/mapa-vivo-y-seguridad-pr1` | MERGED (#226) |
| 2027-01-01 | opencode (commits `Correlativas Bot`) — Mapa vivo, P1 Nivel A, hardening workflows, digest Docker, P6 Nivel A | PR #226–#230 | MERGED |
| 2027-01-01 | Freebuff — Anclajes SHA inválidos (`upload-pages-artifact`, `setup-uv`) | `fix/anclajes-actions-invalidos` | MERGED (#233) |
| 2027-01-02 | Freebuff — Reanálisis completo + coordinación agentes | `docs/reanalisis-2027-01-02` | MERGED (#235) |
| 2027-01-02 | Freebuff — Fix cortacircuito RegMurcia + pruebas de regresión | `fix/regmurcia-circuito-abierto` | MERGED (#236) |
| 2027-01-02 | Freebuff — Persistencia del caché de prompts de IA + pruebas | `feat/persistencia-cache-prompts` | MERGED (#237) |
| 2027-01-02 | Freebuff — Revisión de los 29 `except: pass`; 26 fallos silenciosos corregidos + 12 pruebas | `fix/excepciones-silenciosas-respaldo-salzillo` | MERGED (#238) |
| 2027-01-02 | Lab — manejo de errores en portadas de reels (`reels_maker.py`) | `lab/prop_1798858211_1` | MERGED (#240) |
| 2027-01-02 | Freebuff — Auditor separa rechazos QA de errores técnicos en Cola_Reels + 1 prueba | `fix/auditoria-cola-reels-qa` | MERGED (#241) |
| 2027-01-02 | Freebuff — Mejoras Nivel A de búsqueda (NER/HTR, RegMurcia, RAG, IA, Salzillo, reanalizador) + 7 pruebas | `fix/nivel-a-busqueda-mejoras` | MERGED (#242) |
| 2027-01-02 | Lab — manejo robusto de errores y reintentos en `reels_maker.py` | `lab/prop_1798884789_0` | MERGED (#244) |
| 2027-01-02 | Freebuff — Pre-check de `DebertaV2Model` antes de descargar GLiNER + 1 prueba | `fix/gliner-precheck-transformers` | MERGED (#245) |
| 2027-01-02 | Freebuff — Fijar `torch 2.15` y `GLiNER 0.2.31` + smoke test real de GLiNER en Build Docker Base + 1 prueba | `fix/gliner-contenedor-deps` | PR #246 (abierto) |

## 8. Coordinación entre agentes (Freebuff / opencode)

No hay chat directo entre agentes. La coordinación es asíncrona mediante este repositorio (archivos que ambos leemos al inicio de sesión y PRs/ramas en GitHub):

- **Fuente compartida:** `AGENTS.md`, `MAPA_SISTEMA.md` y `ESTADO_PROYECTO.md`; opencode además usa `.opencode/commands/proceso.md`.
- **Regla de traspaso:** al cerrar cada sesión, cada agente añade una fila en la tabla siguiente con fecha, agente, proceso, rama/PR, qué cambió y siguiente paso. Antes de abrir una rama, revisar los PR abiertos y esta tabla para no duplicar ni pisar el mismo archivo.
- **Prohibido:** push directo a `main`, auto-merge, tocar modos legados o escribir en Sheets/Drive sin permiso. Si dos agentes tocan el mismo archivo, gana la rama que se integre primero y la otra resuelve el conflicto.
- **Atribución observada:** los commits firmados como `Correlativas Bot` (PR #226–#230) y `.opencode/commands/proceso.md` corresponden a sesiones de opencode según el propietario; los de Freebuff llevan autor `Freebuff`.

| Fecha | Agente | Proceso / cambio | Rama / PR | Estado |
|-------|--------|------------------|-----------|--------|
| 2026-12-31 | Freebuff | Runner autoalojado: guía + workflow manual de comprobación | `feat/runner-autoalojado` (PR #122) | Fusionado |
| 2027-01-01 | opencode (commits `Correlativas Bot`) | Mapa vivo, P1 Nivel A, hardening de workflows, digest Docker, P6 Nivel A | PR #226–#230 | Fusionado |
| 2027-01-01 | Freebuff | Anclajes SHA de `upload-pages-artifact` y `setup-uv` | `fix/anclajes-actions-invalidos` (PR #233) | Fusionado |
| 2027-01-02 | Freebuff | Reanálisis completo 2027-01-02 y notas de coordinación | `docs/reanalisis-2027-01-02` | Fusionado |
| 2027-01-02 | Freebuff | Fix del cortacircuito RegMurcia en `main.py` + 2 pruebas de regresión | `fix/regmurcia-circuito-abierto` | Fusionado |
| 2027-01-02 | Freebuff | Persistencia de `estado/prompt_cache.json` con cache de Actions + 2 pruebas | `feat/persistencia-cache-prompts` | Fusionado (PR #237) |
| 2027-01-02 | Freebuff | Revisión de 29 `except: pass`: 26 corregidos en 8 archivos + 12 pruebas; 3 fallbacks esperados | `fix/excepciones-silenciosas-respaldo-salzillo` (PR #238) | Fusionado |
| 2027-01-02 | Lab | Manejo de errores en portadas de reels (`reels_maker.py`) | `lab/prop_1798858211_1` (PR #240) | Fusionado |
| 2027-01-02 | Freebuff | Auditor separa rechazos QA de errores técnicos en `Cola_Reels` + 1 prueba | `fix/auditoria-cola-reels-qa` | Fusionado (PR #241) |
| 2027-01-02 | Freebuff | Mejoras Nivel A de búsqueda: NER/HTR cacheados, RegMurcia caché negativa persistente, RAG con reintentos, IA cooldown 401/402 y Groq con imágenes, Salzillo ICCU/cooldown/ty, reanalizador `sin_archivo`/`final`; 7 pruebas | `fix/nivel-a-busqueda-mejoras` (PR #242) | Fusionado |
| 2027-01-02 | Lab | Manejo robusto de errores y reintentos en `reels_maker.py` | `lab/prop_1798884789_0` (PR #244) | Fusionado |
| 2027-01-02 | Freebuff | Pre-check de `DebertaV2Model` en `transformers` antes de `GLiNER.from_pretrained` para evitar descarga de 5 archivos (~47 s) + 1 prueba | `fix/gliner-precheck-transformers` (PR #245) | Fusionado |
| 2027-01-02 | Freebuff | Arreglo Nivel B GLiNER: `torch>=2.15,<2.16`, `gliner>=0.2.31,<0.3`, smoke test real en `docker_base.yml` + 1 prueba | `fix/gliner-contenedor-deps` (PR #246) | En revisión |
