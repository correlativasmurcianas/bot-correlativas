# Comando `/proceso` — Sesión de mejora de un proceso (Mapa Vivo)

Uso: escribir `/proceso` al iniciar una sesión de mejora.

## Objetivo
Optimizar **un único proceso por sesión** siguiendo el Protocolo de Mapa Vivo (AGENTS.md sección 4), buscando coste mínimo (lógica determinista a código 0 tokens, IA solo donde aporta valor con JSON validado y caché).

## Pasos obligatorios (en orden)

1. **Leer `MAPA_SISTEMA.md` y `ESTADO_PROYECTO.md`** al iniciar sesión. Verificar `LAST_AUDITED_COMMIT`.
2. **Hacer auditoría incremental** desde `LAST_AUDITED_COMMIT` (`git log <commit>..HEAD --stat` y `gh run list --limit 15`). Solo revisar lo que ha cambiado.
3. **Elegir el proceso foco** de la cola priorizada de `ESTADO_PROYECTO.md` (o el asignado como siguiente sesión).
4. **Línea base cuantificada con logs reales:** tasa de éxito/fallo, tiempo de ejecución, qué busca/encuentra/descarta/analiza/guarda/duplica, gasto de llamadas API/tokens/reintentos por ejecución y dónde se malgasta cuota.
5. **Principio de coste mínimo:** lógica determinista a código puro (0 tokens); IA solo donde aporta valor real, modelo más barato/eficiente, salida JSON validada, caché por hash.
6. **No eliminar ninguna herramienta, librería ni plugin** sin leer primero su código completo y confirmar su uso real.
7. **No inventar herramientas/URLs externas:** usar websearch real si está disponible o marcar `[CANDIDATO A VERIFICAR WEB]`.
8. **Antes de abrir PR:** mostrar salida literal de `git diff --stat` y tests reales en verde (`tests_sistema.py`, `ruff`, `ty`, `actionlint`, `auditor_appsscript.py --check` si toca Apps Script).
9. **Nunca tocar modos LEGADOS** (`CARRUSEL`, `MIXTO`, `PERIODICO`, `CRONICA_HUERTA`, `DOCUMENTAL_TV`, `CINE_HUERTA`) ni `Code.gs`/`Index.html` sin aviso de despliegue manual al propietario.
10. **Al cerrar sesión:** actualizar solo las secciones afectadas de `MAPA_SISTEMA.md`, métricas antes/después en `ESTADO_PROYECTO.md`, fijar `LAST_AUDITED_COMMIT` y anotar el siguiente proceso.

## Rama y PR

- Rama nueva (`git checkout -b <nombre>`), nunca `main`.
- Commit solo tras verificación en verde y OK explícito del propietario.
- Push y apertura de PR tras OK del propietario. No auto-fusionar.

## Formato del mensaje de commit/PR (3 líneas)

1. Qué problema se arregló.
2. Qué archivos se tocaron.
3. Qué pruebas pasaron.
