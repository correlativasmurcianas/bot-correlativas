# Plan de implantación de mejoras — enero 2027

Fecha: 01/01/2027. Base: logs reales de workflows del 31/12/2026 17:30 UTC al 01/01/2027 09:30 UTC, código de `main` (6d87b369), lectura de la hoja real `Las Correlativas Murcianas` y comprobaciones HTTP desde el runner/sandbox.

## 0. Mapa de resultados y llamadas (últimas 16 h)

| Proceso | Run / hora UTC | Resultado | Llamadas / notas |
|---|---|---|---|
| Ecosistema diario | 108 (16:28) y 109 (22:40) | FAIL | QA ruff B905 (`zip()` sin `strict=`); corregido en `main` (6d87b369). Run 107 OK. Cron `15 8,12,17,20 * * *` con retraso habitual de 2-4 h. |
| Auditor Global | 01/01 04:00 | OK con incidencias | Backup 49/83 pestañas; 6 `ValueError` de fecha en desatasco de colas; 4 ERROR en Cola_Reels; 13 `ERROR_IA_REINTENTAR` en Salzillo_Indice. |
| Bot Correlativas (diario) | 07:58 | OK (0 guardados) | Archivo Murcia responde HTTP 403 a todas las consultas (confirmado también con `curl` desde el sandbox); resto de fuentes sin candidatos. |
| Bot Hemerotecas y Libros | 07:58 | OK (0 guardados) | 45 candidatos saltados por memoria; timeouts, errores SSL y DDGS sin resultados. |
| Cazador de sucesos | 07:58 | OK | 4 joyas, 11 llamadas IA en 139 s; Groq 429, Cloudflare 401, SambaNova 402. |
| La Verdad Carm | 07:58 | OK | 1 resultado. |
| Curador Historias | 07:59 | OK con fallo TTS | 1 story programada; TTS Gemini falló 12 veces (4 modelos × 3 claves) por `400 INVALID_ARGUMENT Unknown name "speechConfig"`. |
| Auditoría IG | 06:04 y 07:58 | OK | 143,9 s, cuota 1/100, grid 3×3 9/9. |
| Comentarios / Detector Telegram | 22:49 / 23:29 y 03:56 | OK | 0 comentarios, 0 DM, 0 pendientes. |
| Reanalizador | 09:23 | OK | 2 procesadas, 2 enriquecidas (filas 315 y 939 de 2144). |
| Vigilante Publicador | 02:24 y 21:42 | OK parcial | Espejo FB omitido: faltan `META_PAGE_ID`/`FB_PAGE_ID`. |
| Lab Modos / Dependabot | 03:01 / 18:58 | OK | Lab generó PR #217; Dependabot falló antes del fix de `GH_REPO` y luego OK. |

## 1. Arreglos aplicados en este PR (Nivel A, reversibles por revert)

1. `story_curator.py`: cliente `google-genai` fijado a API `v1beta` para TTS. La documentación oficial indica que `google-genai >=3` usa `v1` por defecto y Gemini TTS exige `v1beta` (causa exacta del 400).
2. `lexico_murciano.py`, `departamento_audiovisual.py` y `reels_maker.py`: validación y normalización reutilizable del léxico murciano antes de TTS y QA (sin dependencias nuevas). Corrige términos ajenos a Murcia capital y variantes/erratas por confusión ortográfica de términos canónicos (Salzillo, Semana Santa, devoción, cofradía, estante, cabo de andas, etc.) y respeta las citas «…». Se aplica en `_reparar_guion_higiene`, en `_validar_higiene_editorial_guion` (departamento) y en `validar_lexico_nazareno_murciano` (reels); el juez visual ya no dictamina ortografía.
3. `auditor_sistema.py`: `_parsear_fecha_cola` acepta fechas ISO y formato es-ES de Sheets (`30/12/2026, 16:20:00`); desatasca las filas `PROCESANDO` colgadas que antes se omitían por `ValueError`. El backup JSON exporta **todas** las pestañas existentes (antes solo una lista fija de 60 y 49 existían).
4. `ia_comite.py`: si falta la pestaña `Config_Sistema`, la telemetría sigue en RAM con un aviso único (sin 400 repetidos) y no intenta volcarla. `_extraer_json` deja de imprimir `JSONDecodeError` cuando recupera el JSON por otra vía (ruido que parecía fallo en Cazador).
5. `meta_api.py`: caché negativa de pestaña `Config_Sistema` ausente para no repetir lecturas 400; se invalida si se guarda la versión (creación de pestaña).
6. `main.py`: cortacircuitos de Archivo Murcia. Si portada o resultados devuelven 401/403/429/451/5xx, se omite el host 60 min y se registra un solo aviso; se sigue con RegMurcia, web y Hispana. Evita decenas de peticiones 403 por turno.
7. `bot_hemerotecas_libros.py`: si la consulta DDGS con `site:` no devuelve nada, hace dos reintentos abiertos (`hemeroteca pdf`, `pdf`) antes de rendirse.
8. `departamento_audiovisual.py`, `reels_maker.py`, `herramientas_lab.py`, `.github/workflows/reels.yml` y `.github/workflows/ecosistema_diario.yml`: registro persistente del guion generado por el departamento antes de TTS y QA (`estado/guiones_departamento/*.json`, línea `[Depto Guion IA]` en el log y artefacto `guiones-departamento-<run>`), con guion bruto, guion final para TTS/QA, cambios de reparación y validaciones; tras el QA, el mismo JSON se actualiza con el veredicto (`aprobado`, `nota`, `motivo`, `vision_verificada`), la ruta del vídeo, la marca `posible_lectura_erronea_juez` y las citas ausentes `citas_qa_ausentes` cuando el motivo cita palabras que no existen en el guion final, además de la línea `[Depto Guion IA][QA]`; en la fábrica de reels (`reels_maker.py`) y en `fb_reels_fabrica.py`, tras subir el vídeo a Drive, se añaden `video_drive_url` y `video_drive_file_id` con la línea `[Depto Guion IA][DRIVE]`; el registro viaja también en el borrador y en el dossier.

Validación ejecutada: `py_compile` OK, `ruff` (ambos selectores) OK, `python3 tests_sistema.py` OK (37 tests, 5 skipped), `ty check` sin diagnósticos nuevos en las líneas tocadas (el repo tiene diagnósticos previos por dependencias opcionales). No ejecutado: workflow real, TTS contra API, bot diario contra fuentes, Sheet real con credenciales.

## 2. Plan por procesos (orden por resultados cosechados)

### 2.1 Bot Correlativas diario — 0 guardados (prioridad 1)
- **Hecho:** cortacircuitos Archivo Murcia; se documenta el bloqueo por IP del runner.
- **Hecho (PR mejoras enero 2027):** contador por fuente (peticiones, ok, bloqueos, errores) y por motivo de descarte, publicado en log `[RESUMEN]` y en el resumen del workflow (`GITHUB_STEP_SUMMARY`); Hispana SRU con caché por consulta y cortacircuitos de 10 min ante HTTP 429/5xx; RegMurcia consulta sin comillas.
- **Siguiente:**
  - Explorar RegMurcia y su API/HTML real de páginas si el contador sigue en 0.
  - Sustituir la dependencia de Archivo Murcia por una ruta de descarga con navegador real si el propietario consigue acceso (Playwright con perfil) o retirarlo como fuente principal.
  - OCR/HTR de calidad para PDFs escaneados: **docling** (IBM, Apache-2.0) o **MinerU** (OpenDataLab, AGPL-3.0; revisar licencia) y **marker** (GPL-3.0 para modelo; revisar). Tesseract/Kraken como respaldo.
- **Criterio de éxito:** ≥1 documento guardado por run en 7 días consecutivos y 0 peticiones a hosts bloqueados.

### 2.2 Bot Hemerotecas y Libros — 0 guardados (prioridad 2)
- **Hecho:** reintentos DDGS abiertos.
- **Hecho (PR mejoras enero 2027):** fuente Europeana (requiere secreto `EUROPEANA_API_KEY`, se omite si falta); contadores por fuente y motivo de descarte publicados en log `[RESUMEN]` y resumen del workflow; timeout de descarga de PDF reducido a 15 s y bloqueo temporal por host tras 2 fallos HTTP/SSL en el mismo run.
- **Siguiente:**
  - Añadir más fuentes con API estable (Hispana/BVPH, Biblioteca Digital Hispánica, Galiciana) si los contadores muestran hueco.
  - Revisar cursores: no avanzar página si todos los candidatos vienen de memoria; evitar ciclos improductivos.
- **Herramientas candidatas:** `internetarchive` (cliente oficial), `openalex` API, `pymupdf`, `rapidfuzz`, `tenacity`.

### 2.3 Salzillo_Indice — 13 `ERROR_IA_REINTENTAR` (prioridad 3)
- Causa observada: respuestas vacías del proveedor (`groq/openai/gpt-oss-20b`) y fallo de inferencia; el reintento diario existe (`MAX_INTENTOS_DOC_IA=3`) y escala a `ERROR_IA_REINTENTAR_n` / `ERROR_IA_FALLA`.
- **Hecho (PR mejoras enero 2027):** `ia_comite` pausa 5 minutos el modelo que devuelve JSON vacío o inválido, de modo que el siguiente intento usa otro modelo/proveedor; el Auditor solo alerta de `ERROR_IA_FALLA` y deja los reintentos como nota.
- **Siguiente:** validar JSON con esquema (`pydantic`), registrar proveedor/modelo/latencia en la hoja y considerar salida estructurada (`response_schema` en Gemini).
- **Herramientas:** `pydantic`, `tenacity`, SDK de Groq/OpenAI-compatible, Gemini `response_schema`.

### 2.4 Reels — 4 ERROR en Cola_Reels (prioridad 4)
- Las filas 254, 255, 257 y 258 (30/12/2026) tienen `ERROR: QA Departamento rechazó MP4`: erratas en subtítulos (`seman asanta`, `deboción`, `Zarsillo`), `Salzillos` y `cierre_2` truncado.
- **Hecho:** validación/normalización de léxico murciano reutilizable (`lexico_murciano.py`) aplicada antes de TTS y QA; `_reparar_guion_higiene` ya sustituye `cierre_2` truncado antes de TTS/Remotion.
- **Comprobado en logs (30/12):** las filas 254 y 255 fueron rechazadas por el juez visual con motivos que no aparecen en el texto fuente (caption, láminas y `locucionManual` correctos); el guion generado por el departamento no se guardó, así que no hay prueba de errata real y los indicios apuntan a lectura errónea del juez visual.
- **Acción necesaria (propietario):** tras fusionar este PR, poner `PENDIENTE` en M254, M255, M257 y M258 (o autorizar que lo haga) para regenerarlas; si alguna no interesa, `DESCARTADO`.
- **Hecho:** registro persistente del guion del departamento antes de TTS y QA (`estado/guiones_departamento/*.json`, línea `[Depto Guion IA]` en el log y artefacto `guiones-departamento-<run>`), con referencia del reel, guion bruto, guion final para TTS/QA, cambios de reparación y validaciones; tras el QA, el mismo JSON se actualiza con el veredicto (`aprobado`, `nota`, `motivo`, `vision_verificada`), la ruta del vídeo, la marca `posible_lectura_erronea_juez` y las citas ausentes `citas_qa_ausentes` cuando el motivo cita palabras que no existen en el guion final, además de la línea `[Depto Guion IA][QA]`; en la fábrica de reels (`reels_maker.py`) y en `fb_reels_fabrica.py`, tras subir el vídeo a Drive, se añaden `video_drive_url` y `video_drive_file_id` con la línea `[Depto Guion IA][DRIVE]`; el registro viaja también en el borrador y en el dossier. Si el registro marca `posible_lectura_erronea_juez` en un QA rechazado, se repite el QA una vez; si el segundo intento vuelve a citar palabras ausentes, la pieza queda pendiente de revisión humana (`PENDIENTE_REVISION` en Cola_Reels y en la cola omnicanal; `PENDIENTE_VIDEO_ENVIO` con aviso en Telegram en la fábrica FB) en lugar de rechazada, y el registro guarda `pendiente_revision_humana`, `estado_qa`, `intentos_qa` y `motivo_primer_intento`; si el editor vuelve a aprobar la pieza en la cola omnicanal, pasa a `PROGRAMADO` sin re-renderizar.
- **Siguiente:** mantener el QA visual centrado en lo visual. Alinear karaoke con texto del guion (ya se hace en `reels_maker` y `departamento_audiovisual`; revisar `faster-whisper` tiny→small). Herramientas: `whisperX`/`aeneas` para alineación, `edge-tts` como respaldo, Piper offline.

### 2.5 Curador de Historias / TTS (prioridad 5)
- **Hecho:** `v1beta` en `story_curator.py`; `departamento_audiovisual.py` y `reels_maker.py` ya lo usaban.
- **Hecho (PR mejoras enero 2027):** corte inmediato del bucle ante 400 `INVALID_ARGUMENT`/`speechConfig` (en `story_curator.py` y `reels_maker.py`), prueba corta de TTS al inicio del turno antes de generar la Story y línea de log con el proveedor de voz usado.

### 2.6 Auditoría, backup y operación (transversal)
- **Hecho:** fechas flexibles y backup de todas las pestañas.
- **Hecho (PR mejoras enero 2027):** `meta_api.asegurar_tab_config` crea la pestaña `Config_Sistema` (Clave/Valor/Nota) si falta y la usan `meta_api` e `ia_comite`; `ci_tests.yml` ejecuta `zizmor` en modo informativo; la purga de tags `backup-*` solo borra fechas con formato `YYYY-MM-DD`.
- **Siguiente:** usar `gh run view --log-failed` en el diagnóstico y revisar avisos de `zizmor`.
- **Acciones del propietario:** añadir secretos `META_PAGE_ID`/`FB_PAGE_ID` y `EUROPEANA_API_KEY` si se quieren; cerrar el PR #212 obsoleto; relanzar M254, M255, M257 y M258.

### 2.7 Cazador, La Verdad, Auditoría IG y resto
- Cazador: 4 joyas con 11 llamadas IA; añadir política de proveedor preferente y presupuesto de tiempo; ruido JSON corregido.
- Auditoría IG: saludable (143,9 s, cuota 1/100); mantener y vigilar coste.
- Reanalizador: 2/2144 por ejecución; valorar más frecuencia o lotes mayores si la cuota lo permite.

## 3. Tabla de herramientas y agentes recomendados

| Necesidad | Herramienta / repo | Uso | Coste / riesgo |
|---|---|---|---|
| TTS | Gemini TTS (v1beta) + `edge-tts` + Piper | Narración y respaldo offline | Bajo; API de pago por uso |
| Alineación subtítulos | `faster-whisper`, `whisperX`, `aeneas` | Tiempos por palabra sin tocar el texto del guion | CPU; verificar en venv |
| OCR/HTR documentos | `docling`, `MinerU`, `marker`, Tesseract, Kraken | Extracción de PDFs históricos y prensa | Revisar licencia (AGPL/GPL) antes de producción |
| Búsqueda/ scraping web | `trafilatura`, `crawl4ai`, Playwright | Hemerotecas con HTML/JS | Medio; respetar robots y cuota |
| Validación JSON IA | `pydantic`, `instructor`, `outlines`, `tenacity` | Respuestas IA fiables y reintentos | Bajo |
| APIs culturales | Hispana SRU, Europeana, BVPH/BVPB, Internet Archive, OpenAlex | Fuentes documentales | Gratuitas, con rate limit |
| CI/CD GitHub | `actionlint`, `zizmor`, Dependabot, `gh` CLI | Calidad de workflows y seguridad | Bajo |
| Vídeo | Remotion (actual), FFmpeg, WhisperX | Render y subtítulos | Ya en uso |

## 4. Calendario y criterios
- **Semana 1:** desplegar este PR, crear `Config_Sistema`, relanzar 4 reels, verificar diario sin 403 y TTS OK.
- **Semana 2:** fuentes alternativas en diario y hemerotecas + contadores por fuente.
- **Semana 3:** robustez Salzillo y telemetría persistente; alertas solo de fallo definitivo.
- **Semana 4:** QA textual de subtítulos separado del VLM, revisión de cuotas y costes.

## 5. Acciones del propietario
1. Fusionar este PR (y cerrar #212).
2. Crear la pestaña `Config_Sistema` con cabecera `Clave | Valor | Nota` (o autorizar que el bot la cree).
3. Reencolar las filas 254, 255, 257 y 258 de `Cola_Reels` tras el despliegue.
4. Añadir secretos `META_PAGE_ID` y `FB_PAGE_ID` si se quiere espejo en Facebook.
