# AGENTS.md — Reglas de trabajo del repositorio

Este archivo es de obligado cumplimiento para cualquier agente (humano o IA) que trabaje en
`correlativasmurcianas/bot-correlativas`.

## 1. REGLAS INQUEBRANTABLES (NUNCA SE TOCAN)

- **Siempre rama nueva + Pull Request**: prohibido hacer `git push` directo a `main` y prohibido
  auto-fusionar PRs. Todo cambio pasa primero por `Guardián CI` y por el Merge manual del propietario.
- **Modos de Reels de Instagram INTOCABLES (legados)**: `CARRUSEL`, `MIXTO`, `PERIODICO`,
  `CRONICA_HUERTA`, `DOCUMENTAL_TV`, `CINE_HUERTA`. Prohibido modificarlos o romper su funcionamiento.
- **Google Sheets y Drive**: solo lectura para investigar. Prohibido borrar, sobrescribir o modificar
  datos reales de las hojas o archivos de Drive sin permiso expreso del propietario.
- **Secretos y seguridad**: nunca mostrar, pedir ni guardar contraseñas, tokens ni API keys en el
  código ni en el chat. No tocar `.env`.
- **Apps Script**: si algún cambio toca `Code.gs` o `Index.html`, avisar siempre al final en un aviso
  claro para que el propietario los copie a `script.google.com` y publique una nueva versión.

## 2. CUÁNDO SE PUEDE ACTUAR SOLO Y CUÁNDO HAY QUE PEDIR PERMISO

Clasificar cada tarea antes de tocar código.

### NIVEL A — SIN RIESGO (hacer solo en rama + PR)

- Arreglar bugs claros, errores de `ruff`, `ty`, `actionlint`, sintaxis, recortes de texto, filtros
  anti-basura, mejoras de prompts u optimizaciones de tokens/tiempos que NO cambien la arquitectura
  ni publiquen nada externo.
- Limpiar código muerto comprobado y hacer mejoras internas seguras que pasen `tests_sistema.py` y
  `Guardián CI`.
- En el mensaje de resumen del PR, indicar en 3 líneas: qué problema se arregló, qué archivos se
  tocaron y qué pruebas pasaron.

### NIVEL B — IMPORTANTE O COMPROMETIDO (PARAR ANTES DE EDITAR Y PREGUNTAR)

- Cualquier cambio en seguridad, permisos, tokens, workflows que publican en Instagram, Facebook,
  YouTube, TikTok o Threads, borrados de archivos o modos, cambios de columnas o pestañas en Google
  Sheets o SQLite, nuevas dependencias o repositorios externos, o cambios grandes de arquitectura.
- Como el propietario no es informático, explicar la decisión en español cotidiano, sin tecnicismos:
  1. **Qué se quiere cambiar y para qué sirve** (qué problema real resuelve).
  2. **Qué podría salir mal o qué riesgo real tiene** (explicado sencillo: si puede parar un bot,
     publicar algo erróneo, gastar cuota, perder datos, etc.).
  3. **Cómo volver atrás rápido** si no gusta el resultado.
- Esperar un **"Sí, adelante"** explícito antes de escribir ese código.

## 3. VISIÓN GLOBAL DE PRINCIPIO A FIN (OBLIGATORIA EN CADA MEJORA)

Antes de dar por bueno cualquier cambio en un proceso, verificar la cadena completa:

1. **Qué función tiene exactamente** ese proceso dentro del ecosistema y si de verdad cumple su cometido.
2. **Comunicación real con el proceso anterior y el siguiente**: comprobar que coinciden exactamente
   los nombres de pestañas, columnas, estados (`PENDIENTE`, `BORRADOR_LISTO`, `LISTO`, etc.), campos
   JSON y rutas de archivos. Eliminar fallbacks silenciosos y errores tragados que oculten que dos
   módulos no se entienden.
3. **Validación obligatoria antes de abrir cada PR**:
   - `ruff check . --select E9,F63,F7,F82,F823`
   - `ty check` (sin añadir `# type: ignore`, `# ty: ignore`, `# noqa` ni `Any` nuevos)
   - `actionlint -ignore 'SC2086' -ignore 'SC2012' -ignore 'SC2034'` (si se toca algún YAML)
   - `python auditor_appsscript.py --check` (si se toca Apps Script)
   - `cd remotion_tv && npx tsc --noEmit` (si se toca TSX/TS)
   - `python tests_sistema.py`

## 4. Protocolo de Mapa Vivo y Mejora por Proceso (obligatorio en cada sesión)

- Al iniciar cada sesión, lee `MAPA_SISTEMA.md` y `ESTADO_PROYECTO.md` primero.
- Haz solo auditoría incremental desde `LAST_AUDITED_COMMIT` (no re-audites lo que no ha cambiado).
- Optimiza 1 único proceso por sesión buscando coste mínimo:
  * lógica determinista a código puro (0 tokens: scraping, deduplicación, regex, parsing, validaciones, caché, estado);
  * IA solo donde aporta valor real, con el modelo más barato/eficiente capaz, salida estructurada (JSON) validada y caché por hash.
- Prohibido eliminar ninguna herramienta, librería ni plugin existente sin leer primero su código completo y confirmar su uso real.
- Prohibido inventar herramientas, URLs, nombres o métricas externas: usa websearch real si está disponible o marca `[CANDIDATO A VERIFICAR WEB]`.
- Antes de abrir cualquier PR: muestra salida literal de `git diff --stat` y tests reales en verde.
- Al cerrar sesión: actualiza solo las secciones afectadas de `MAPA_SISTEMA.md`, las métricas antes/después en `ESTADO_PROYECTO.md` y fija el siguiente proceso a optimizar.

## Estándar de Misión — Cobertura Total y Cero Silencios

- **Misión Salzillo:** cobertura exhaustiva dentro y fuera de España de todo archivo, catálogo, referencia o pieza digitalizada (y registro explícito de lo NO digitalizado o inaccesible). Cero años con lagunas silenciosas en la cronología/libro de Salzillo: todo año sin fuente verificada debe quedar marcado explícitamente como `LAGUNA_ABIERTA` con causa real (403/429/sin digitalizar/sin consulta).
- **Procesamiento integral:** ningún archivo descargado (PDF, imagen, recorte, documento) puede quedar sin descifrar, transcribir o indexar; si falla OCR/HTR/lectura, debe registrarse en cola de reintento con causa exacta (nunca descartarse en silencio).
- **Semana Santa de Murcia ciudad:** búsqueda exhaustiva y deduplicada de anécdotas, sucesos, accidentes, curiosidades y esquelas de personas relevantes (priorizando fuentes hemerográficas y archivos locales/nacionales/internacionales).
- **Cero datos reciclados sin verificación:** si se usan logs o métricas de una sesión anterior, marcar `[DATO PREVIO NO RE-VERIFICADO]`.
- **Margen de fallo mínimo:** preferir siempre código determinista (0 tokens) para validación, deduplicación, control de años/lagunas y colas; reservar IA solo donde aporta juicio real, con salida estructurada y registro de coste/productividad.

## Formato Obligatorio de Entrega para Decisión Rápida del Propietario

Al final de cada plan o PR, incluir SIEMPRE este bloque corto (máx. 6 líneas) en español sencillo:

- SEMÁFORO: [VERDE | AMARILLO | ROJO] + motivo en 1 frase.
- RAMA: nombre exacto (nunca `main`).
- TOCA LEGADO / APPS SCRIPT / SECRETOS: Sí/No (si Sí, cuál).
- EVIDENCIA REAL: tests ejecutados y resultado literal (o "no ejecutado").
- SI SALE MAL: cómo revertir en 1 paso.
