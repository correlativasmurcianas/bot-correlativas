import gzip
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import ia_comite
import meta_api
import notificador
import radar_github_ia
import requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

try:
    from ddgs import DDGS
except Exception:
    DDGS = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
GITHUB_TOKEN = (
    os.environ.get("GITHUB_PAT")
    or os.environ.get("GH_PAT")
    or os.environ.get("GITHUB_TOKEN")
    or ""
).strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "correlativasmurcianas/bot-correlativas").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
FORZAR_RADAR = os.environ.get("FORZAR_RADAR", "false").strip().lower() == "true"

TAB_AUDITOR = "Auditor_Sistema"
TAB_PROPUESTAS = "Propuestas_Mejora"
TAB_RADAR = "Radar_Tecnologico"
TAB_CONTROL_LEGADO = "Control_Legado"
ROOT = os.path.dirname(os.path.abspath(__file__))

# NO modificar sin sincronizar exactamente con lab_modos.py y watchdog_autofix.py (tests_sistema.py)
ARCHIVOS_PROHIBIDOS_LEGADO = {
    "REGLAS_SISTEMA.md",
    "tests_sistema.py",
    "watchdog_autofix.py",
    "lab_modos.py",
    "Code.gs",
    "Index.html",
    ".github/workflows/historias.yml",
    ".github/workflows/salzillo.yml",
    ".github/workflows/watchdog.yml",
    ".github/workflows/lab_modos.yml",
    ".github/workflows/vigilante_publicador.yml",
}

_PATRON_RUIDO_LOG = re.compile(
    r"(Node\.js 20 is deprecated|The following actions target Node\.js 20|"
    r"GetPciBusId|Skipping pci_bus_id|DEP0040|punycode|"
    r"Post job cleanup|Stop and remove container|Cleaning up orphan processes|"
    r"Evaluate and set container options|##\[group\]Clean)",
    re.I,
)

_PATRON_ERROR_LOG = re.compile(
    r"(Traceback|Error:|Exception:|ModuleNotFoundError|NameError|SyntaxError|"
    r"TypeError|KeyError|AttributeError|ImportError|IndentationError|ZeroDivisionError|"
    r"AssertionError|ResolutionImpossible|No matching distribution|F821|F823|"
    r"syntax-check|actionlint|invalid-syntax|canceled|HTTP [45]\d\d|FAILED|GLIBC_|"
    r"Process completed with exit code|Indica una consulta|❌|⛔)",
    re.I,
)

_PATRON_ERROR_INPUT_HUMANO = re.compile(
    r"(Indica una consulta en 'pregunta'|falta el input|empty input)",
    re.I,
)

_PATRON_SECRETO = re.compile(
    r"("
    r"AIza[0-9A-Za-z\-_]{35}"
    r"|ghp_[0-9A-Za-z]{36}"
    r"|github_pat_[0-9A-Za-z_]{40,}"
    r"|gsk_[0-9A-Za-z]{32,}"
    r"|sk-or-[0-9A-Za-z\-_]{32,}"
    r"|sk-[0-9A-Za-z\-_]{20,}"
    r"|nvapi-[0-9A-Za-z\-_]{20,}"
    r"|EAA[0-9A-Za-z]{40,}"
    r"|\b\d{8,10}:[A-Za-z0-9_\-]{35}\b"
    r"|https://discord(?:app)?\.com/api/webhooks/\d+/[A-Za-z0-9_\-]+"
    r"|Bearer\s+[A-Za-z0-9_.\-=]+"
    r"|([?&]secret=)[^&\s\"']+"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
    r")"
)

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

_HTTP = requests.Session()
sheets_svc = None


def _get_sheets_svc():
    global sheets_svc
    if sheets_svc is None:
        if not SA_KEY_RAW:
            raise RuntimeError("Falta la variable de entorno GCP_SA_KEY.")
        sa_key_json = json.loads(SA_KEY_RAW)
        creds = service_account.Credentials.from_service_account_info(
            sa_key_json, scopes=["https://www.googleapis.com/auth/spreadsheets"]
        )
        sheets_svc = build("sheets", "v4", credentials=creds)
    return sheets_svc


def _sanear_secretos(msg: object) -> str:
    s = str(msg or "")
    if WEBAPP_SECRET:
        s = s.replace(WEBAPP_SECRET, "***")
    return _PATRON_SECRETO.sub(
        lambda m: (m.group(2) + "***") if m.group(2) else "[SECRET_ENMASCARADO]",
        s,
    )


def _avisar_seguro(titulo: str, cuerpo: str) -> None:
    try:
        notificador.enviar_aviso(titulo, _sanear_secretos(cuerpo))
    except Exception as e:
        print(f"   [Aviso notificador] {str(e)[:120]}")


def _sheets_exec(req):
    for intento in range(4):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 3:
                time.sleep(10 * (intento + 1))
                continue
            raise
        except (requests.exceptions.RequestException, TimeoutError, OSError):
            if intento < 3:
                time.sleep(5 * (intento + 1))
                continue
            raise


def _gh_headers() -> dict[str, str]:
    h = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        h["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return h


def _extraer_lineas_error_reales(texto_log: str, max_chars: int = 1800) -> str:
    lineas_crudas = str(texto_log or "").splitlines()
    lineas = [lin for lin in lineas_crudas if lin.strip() and not _PATRON_RUIDO_LOG.search(lin)]
    if not lineas:
        lineas = lineas_crudas
    indices: set[int] = set()
    for i, lin in enumerate(lineas):
        if _PATRON_ERROR_LOG.search(lin):
            indices.add(i)
            if "exit code" in lin.lower() or "process completed" in lin.lower():
                for j in range(max(0, i - 3), i):
                    indices.add(j)
    sel = [lineas[i] for i in sorted(indices)] if indices else lineas[-20:]
    return _sanear_secretos("\n".join(sel[-24:])[-max_chars:])


def _es_propuesta_ruido_o_prohibida(p: dict) -> bool:
    txt = json.dumps(p, ensure_ascii=False).lower()
    archs = [str(x).strip() for x in (p.get("archivos") or [])]
    if "requirements.txt" in archs:
        return True
    if "salzillo" in txt and "torch" in txt:
        return True
    if "node.js 20" in txt or "deprecación de node" in txt or "deprecacion de node" in txt:
        return True
    return False


def asegurar_hojas_auditor() -> None:
    svc = _get_sheets_svc()
    meta = _sheets_exec(svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    esquemas = {
        TAB_AUDITOR: [[
            "Fecha_ES", "Estado_Global", "Workflows_Fallo", "Alertas_Colas",
            "Salud_IAs", "Backup_7D", "Diagnostico_y_Propuesta",
        ]],
        TAB_PROPUESTAS: [[
            "ID_Propuesta", "Fecha_ES", "Origen", "Tipo", "Titulo",
            "Que_Falla_O_Mejora", "Causa_Raiz", "Que_Hara_Solucion",
            "Riesgo_Nivel", "Garantias_No_Rompe", "Archivos_Afectados",
            "Estado", "PR_Number", "PR_Url", "Merge_SHA", "Video_Demo_Url",
        ]],
        TAB_RADAR: [[
            "Fecha_ES", "Meta_API", "PyPI_Versiones", "Modelos_IA",
            "Remotion", "Novedades_y_Recomendaciones",
        ]],
    }
    for nom, cab in esquemas.items():
        if nom not in existentes:
            _sheets_exec(
                svc.spreadsheets().batchUpdate(
                    spreadsheetId=SHEET_ID,
                    body={"requests": [{"addSheet": {"properties": {"title": nom}}}]},
                )
            )
            _sheets_exec(
                svc.spreadsheets().values().update(
                    spreadsheetId=SHEET_ID,
                    range=f"'{nom}'!A1",
                    valueInputOption="RAW",
                    body={"values": cab},
                )
            )


def _leer_rango(rango: str) -> list[list]:
    try:
        svc = _get_sheets_svc()
        return (
            _sheets_exec(
                svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=rango)
            ).get("values", [])
        )
    except Exception:
        return []


def _descargar_extracto_error_run(run_id: int) -> str:
    if not GITHUB_TOKEN:
        return "(sin GITHUB_TOKEN para leer log)"
    try:
        rj = _HTTP.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/actions/runs/{run_id}/jobs",
            headers=_gh_headers(),
            timeout=15,
        )
        if rj.status_code != 200:
            return f"(jobs HTTP {rj.status_code})"
        fallidos = [
            j
            for j in rj.json().get("jobs", [])
            if j.get("conclusion") in ("failure", "timed_out", "cancelled")
        ]
        if not fallidos:
            return "(sin job fallido detallado)"
        rl = _HTTP.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/actions/jobs/{fallidos[0]['id']}/logs",
            headers=_gh_headers(),
            allow_redirects=True,
            timeout=20,
        )
        if rl.status_code != 200:
            pasos = [
                s.get("name", "")
                for s in fallidos[0].get("steps", [])
                if s.get("conclusion") == "failure"
            ]
            return f"Paso fallido: {', '.join(pasos) or 'desconocido'}"
        return _extraer_lineas_error_reales(rl.text, max_chars=1800)
    except Exception as e:
        return f"(error leyendo log: {_sanear_secretos(e)[:120]})"


def auditar_workflows_github(ahora_utc: datetime) -> dict:
    if not GITHUB_TOKEN:
        return {"ok": True, "fallos": [], "nota": "Sin GITHUB_TOKEN"}
    hace_36h = ahora_utc - timedelta(hours=36)
    fallos, vistos_wf = [], set()
    try:
        r = _HTTP.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/actions/runs",
            params={"per_page": 50},
            headers=_gh_headers(),
            timeout=18,
        )
        if r.status_code != 200:
            return {
                "ok": False,
                "fallos": [{
                    "nombre": "GitHub API",
                    "conclusion": f"HTTP {r.status_code}",
                    "extracto": r.text[:200],
                }],
            }
        for run in r.json().get("workflow_runs", []):
            wf_id = run.get("workflow_id")
            if wf_id in vistos_wf or str(run.get("status") or "").lower() != "completed":
                continue
            conc = str(run.get("conclusion") or "").lower()
            if conc not in ("success", "failure", "timed_out", "cancelled"):
                continue
            vistos_wf.add(wf_id)
            wf_nom = str(run.get("name") or "Workflow")
            if "auditor global" in wf_nom.lower():
                continue
            dt_r = datetime.strptime(run["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc
            )
            if dt_r < hace_36h:
                continue
            if conc in ("failure", "timed_out", "cancelled"):
                extracto = _descargar_extracto_error_run(run["id"])
                if _PATRON_ERROR_INPUT_HUMANO.search(extracto):
                    print(f"   [Auditor] Ignorado fallo por input manual vacío en {wf_nom}.")
                    continue
                fallos.append({
                    "nombre": wf_nom,
                    "path": str(run.get("path") or ""),
                    "conclusion": conc,
                    "fecha_utc": run["created_at"],
                    "url": run.get("html_url", ""),
                    "extracto": extracto,
                })
    except Exception as e:
        fallos.append({"nombre": "GitHub API", "conclusion": "exception", "extracto": str(e)[:200]})
    return {"ok": len(fallos) == 0, "fallos": fallos}


def _auto_desatascar_colas_colgadas(ahora_es: datetime) -> list[str]:
    svc = _get_sheets_svc()
    recuperadas = []
    hace_2h = ahora_es - timedelta(hours=2)

    for idx, r in enumerate(_leer_rango("'Cola_Reels'!A2:P"), start=2):
        est = str(r[12] if len(r) > 12 else "").strip().upper()
        f_act = str(r[15] if len(r) > 15 else "").strip()
        if est == "PROCESANDO" and f_act:
            try:
                if datetime.strptime(f_act[:16], "%Y-%m-%d %H:%M").replace(tzinfo=TZ_ES) < hace_2h:
                    _sheets_exec(
                        svc.spreadsheets().values().update(
                            spreadsheetId=SHEET_ID,
                            range=f"'Cola_Reels'!M{idx}",
                            valueInputOption="RAW",
                            body={"values": [["PENDIENTE"]]},
                        )
                    )
                    recuperadas.append(f"Cola_Reels fila {idx} ({r[0]}) devuelta a PENDIENTE")
            except Exception:
                pass

    for idx, r in enumerate(_leer_rango(f"'{TAB_PROPUESTAS}'!A2:L"), start=2):
        est = str(r[11] if len(r) > 11 else "").strip().upper()
        f_p = str(r[1] if len(r) > 1 else "").strip()
        if est in ("PROBANDO", "CREANDO_PR") and f_p:
            try:
                if datetime.strptime(f_p[:16], "%d/%m/%Y %H:%M").replace(tzinfo=TZ_ES) < hace_2h:
                    _sheets_exec(
                        svc.spreadsheets().values().update(
                            spreadsheetId=SHEET_ID,
                            range=f"'{TAB_PROPUESTAS}'!L{idx}",
                            valueInputOption="RAW",
                            body={"values": [["PROPUESTA"]]},
                        )
                    )
                    recuperadas.append(f"Propuestas_Mejora fila {idx} ({r[0]}) devuelta a PROPUESTA")
            except Exception:
                pass
    return recuperadas


def auditar_hojas_y_colas(ahora_es: datetime) -> list[str]:
    svc = _get_sheets_svc()
    alertas = []

    recuperadas = _auto_desatascar_colas_colgadas(ahora_es)
    if recuperadas:
        alertas.append("Auto-recuperadas: " + "; ".join(recuperadas[:3]))

    ok_tok, msg_tok = meta_api.verificar_salud_token_meta(sheets_svc=svc, sheet_id=SHEET_ID)
    if not ok_tok:
        alertas.append(f"TOKEN_META_CRITICO: {msg_tok}")
        _avisar_seguro("🔑 ALERTA META_ACCESS_TOKEN", msg_tok)

    rows_p = _leer_rango("'Programadas_IG'!A2:M")
    en_proc, err_p = 0, 0
    stories_por_dia: dict[str, int] = {}
    for r in rows_p:
        est = str(r[8] if len(r) > 8 else "").strip().upper()
        if est == "EN_PROCESO":
            en_proc += 1
        elif est in ("ERROR", "REINTENTO_2"):
            err_p += 1
        if est in ("PROGRAMADO", "PUBLICADO", "PUBLICADO_DIRECTO", "EN_PROCESO"):
            f_txt = str(r[2] if len(r) > 2 else "").strip()
            es_st = (
                "STORY" in str(r[1] if len(r) > 1 else "").upper()
                or '"STORY"' in str(r[6] if len(r) > 6 else "").upper()
            )
            if f_txt and es_st:
                stories_por_dia[f_txt] = stories_por_dia.get(f_txt, 0) + 1
    if en_proc:
        alertas.append(f"Programadas_IG: {en_proc} fila(s) en EN_PROCESO")
    if err_p:
        alertas.append(f"Programadas_IG: {err_p} fila(s) en ERROR/REINTENTO_2")
    hoy_es_str = ahora_es.strftime("%d/%m/%Y")
    if stories_por_dia.get(hoy_es_str, 0) > 1:
        alertas.append(f"Programadas_IG: {stories_por_dia[hoy_es_str]} Stories hoy ({hoy_es_str})")

    rows_r = _leer_rango("'Cola_Reels'!A2:M")
    err_r = sum(1 for r in rows_r if len(r) > 12 and "ERROR" in str(r[12]).upper())
    if err_r:
        alertas.append(f"Cola_Reels: {err_r} reel(s) con ERROR")

    rows_lc = _leer_rango("'Libro_Cola'!J2:J")
    err_lc = sum(1 for r in rows_lc if r and str(r[0]).strip().upper() == "ERROR")
    if err_lc >= 3:
        alertas.append(f"Libro_Cola: {err_lc} ficha(s) en ERROR")

    rows_lp = _leer_rango("'Libro_Paginas'!T2:T")
    ap_lp = sum(1 for r in rows_lp if r and str(r[0]).strip().upper() == "APROBADA")
    rev_lp = sum(1 for r in rows_lp if r and str(r[0]).strip().upper() == "REVISAR_PERTENENCIA")
    if rev_lp >= 5:
        alertas.append(f"Libro_Paginas: {rev_lp} entradas por revisar pertenencia ({ap_lp} aprobadas)")

    rows_sc = _leer_rango("'Salzillo_Libro_Capitulos'!G2:G")
    al_sc = sum(1 for r in rows_sc if r and str(r[0]).strip().upper() == "ALERTA")
    if al_sc:
        alertas.append(f"Salzillo_Libro_Capitulos: {al_sc} capítulo(s) con dictamen ALERTA")

    rows_sz = _leer_rango("'Salzillo_Indice'!H2:H")
    err_sz = sum(1 for r in rows_sz if r and "ERROR_IA" in str(r[0]).upper())
    if err_sz >= 5:
        alertas.append(f"Salzillo_Indice: {err_sz} documentos en ERROR_IA_REINTENTAR")

    fotos_vistas, reps = set(), []
    for r in _leer_rango("'Historial_Historias_IG'!A2:D"):
        c0 = str(r[0] if len(r) > 0 else "").strip()
        if c0.upper().startswith("FOTO_"):
            fid = c0[5:].lower()
            if fid in fotos_vistas:
                reps.append(str(r[2] if len(r) > 2 else fid)[:40])
            fotos_vistas.add(fid)
    if reps:
        alertas.append(f"Historial_Historias_IG: {len(reps)} foto(s) repetidas")

    rows_au = _leer_rango("'Auditoria_IG'!A1:D2")
    act_str = str(rows_au[0][3] if rows_au and len(rows_au[0]) > 3 else "").strip()
    if act_str:
        try:
            dt_au = datetime.strptime(act_str[:16], "%d/%m/%Y %H:%M").replace(tzinfo=TZ_ES)
            if (ahora_es - dt_au) > timedelta(hours=36):
                alertas.append(f"Auditoria_IG desactualizada ({act_str})")
        except Exception:
            pass

    return alertas


def auditar_proveedores_ia() -> str:
    resumen = ia_comite.resumen_proveedores_activos()
    mods_g = ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False)
    mods_q = ia_comite.descubrir_modelos_groq(es_vision=False)
    gem_lbl = mods_g[0] if mods_g else "none"
    groq_lbl = mods_q[0] if mods_q else "none"
    extra = f" | Gem={gem_lbl} | Groq={groq_lbl}"
    mistral_keys = [k.strip() for k in os.environ.get("MISTRAL_API_KEY", "").split(",") if len(k.strip()) > 8]
    if mistral_keys:
        try:
            rm = _HTTP.post(
                "https://api.mistral.ai/v1/chat/completions",
                headers={"Authorization": f"Bearer {mistral_keys[0]}"},
                json={
                    "model": "mistral-small-latest",
                    "messages": [{"role": "user", "content": "ok"}],
                    "max_tokens": 2,
                },
                timeout=8,
            )
            if rm.status_code == 402:
                extra += " | Mistral=sin_saldo"
        except Exception:
            pass
    tel_str = (
        ia_comite.obtener_resumen_telemetria(top_n=6)
        if hasattr(ia_comite, "obtener_resumen_telemetria")
        else ""
    )
    if tel_str:
        extra += f" | Tel: {tel_str}"
    return (resumen + extra)[:650]


def ejecutar_backup_sheet_7d() -> str:
    if not DRIVE_UPLOAD_URL:
        return "Sin DRIVE_UPLOAD_URL"
    try:
        params = {"cron": "backup7d"}
        if WEBAPP_SECRET:
            params["secret"] = WEBAPP_SECRET
        r = _HTTP.get(DRIVE_UPLOAD_URL, params=params, timeout=45)
        if r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            if d.get("ok"):
                return f"OK ({d.get('archivo', 'copia')} | purg={d.get('eliminados', 0)})"
            return f"Aviso: {d.get('error', 'sin detalle')}"
        return f"HTTP {r.status_code}"
    except Exception as e:
        return f"Error: {_sanear_secretos(e)[:90]}"


def exportar_backup_json_local(ahora_es: datetime) -> str:
    """Respalda absolutamente TODAS las bases de Hemeroteca, IG, Libro Semana Santa y Libro Salzillo."""
    svc = _get_sheets_svc()
    tabs = [
        "Hemeroteca", "Programadas_IG", "Cola_Reels", "Propuestas_Mejora",
        "Config_Sistema", "Historial_Historias_IG", "Memoria_Editorial_Humana",
        "Libro_Cola", "Libro_Paginas", "Libro_Fotos", "Libro_Progreso",
        "Libro_Prologos", "Libro_Permisos", "Libro_Marketing",
        "Salzillo_Indice", "Salzillo_Documentos", "Salzillo_Propiedades",
        "Salzillo_Obras_Contratos", "Salzillo_Lagunas", "Salzillo_Hemeroteca_Cruce",
        "Salzillo_Biografias_Entorno", "Salzillo_Obras_Catalogo", "Salzillo_Libro_Capitulos",
        "Salzillo_Libro_Permisos", "Salzillo_Libro_Marketing",
        "RAG_Consultas",
    ]
    meta = _sheets_exec(svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    snapshot: dict = {"fecha_es": ahora_es.strftime("%d/%m/%Y %H:%M"), "tabs": {}}
    guardadas = 0
    for tb in tabs:
        if tb in existentes:
            snapshot["tabs"][tb] = _leer_rango(f"'{tb}'!A1:AZ")
            guardadas += 1
    out_p = os.path.join(ROOT, "backup_sheets_snapshot.json.gz")
    with gzip.open(out_p, "wt", encoding="utf-8") as gz:
        json.dump(snapshot, gz, ensure_ascii=False)
    kb = os.path.getsize(out_p) // 1024
    return f"Snapshot {kb} KB ({guardadas} pestañas)"


def _llamar_ia_json_texto(prompt: str) -> dict | None:
    return ia_comite.analizar_texto_multimotor(prompt, inicio=time.time(), max_seg=95)


def _radar_esta_en_cadencia_semanal(ahora_es: datetime) -> bool:
    if FORZAR_RADAR:
        return True
    rows = _leer_rango(f"'{TAB_RADAR}'!A2:A")
    if not rows or not rows[-1]:
        return True
    ultima = str(rows[-1][0] or "").strip()
    try:
        dt_ult = datetime.strptime(ultima[:16], "%d/%m/%Y %H:%M").replace(tzinfo=TZ_ES)
        return (ahora_es - dt_ult) >= timedelta(days=7)
    except Exception:
        return True


def _sondear_meta_graph_api() -> dict:
    svc = _get_sheets_svc()
    ver_negociada = meta_api.resolver_version_meta(sheets_svc=svc, sheet_id=SHEET_ID, forzar_probe=True)
    versiones_repo = set()
    for fn in ("auditor_ig.py", "comment_bot.py", "story_curator.py"):
        fp = os.path.join(ROOT, fn)
        if os.path.isfile(fp):
            with open(fp, "r", encoding="utf-8") as fh:
                for m in re.findall(r"graph\.facebook\.com/(v\d+\.\d+)", fh.read()):
                    versiones_repo.add(m)
    snippets = []
    if DDGS is not None:
        try:
            for it in list(DDGS().text("Meta Graph API Instagram latest version changelog 2026", max_results=3) or []):
                snippets.append(f"{it.get('title', '')}: {it.get('body', '')[:150]}")
        except Exception:
            pass
    return {
        "version_config_sistema": ver_negociada,
        "versiones_detectadas_py": sorted(versiones_repo),
        "changelog_web": snippets,
    }


def _sondear_pypi_clave() -> dict[str, str]:
    paquetes = [
        "google-genai", "groq", "opencv-python-headless", "mediapipe", "onnxruntime",
        "pymupdf", "curl-cffi", "edge-tts", "typst", "segno", "rapidfuzz", "faster-whisper",
        "fastembed", "sqlite-vec",
    ]
    versiones: dict[str, str] = {}
    for pkg in paquetes:
        try:
            r = _HTTP.get(f"https://pypi.org/pypi/{pkg}/json", timeout=6)
            if r.status_code == 200:
                versiones[pkg] = str(r.json().get("info", {}).get("version") or "")
        except Exception:
            pass
    versiones["torch"] = "PINNED_MAX_2.14 (regla salzillo.yml/Kraken)"
    return versiones


def _sondear_remotion() -> dict[str, str]:
    local_ver, npm_latest = "", ""
    pkg_p = os.path.join(ROOT, "remotion_tv", "package.json")
    if os.path.isfile(pkg_p):
        try:
            with open(pkg_p, "r", encoding="utf-8") as fp:
                deps = json.load(fp).get("dependencies") or {}
                local_ver = str(deps.get("remotion") or deps.get("@remotion/renderer") or "")
        except Exception:
            pass
    try:
        r = _HTTP.get("https://registry.npmjs.org/remotion/latest", timeout=6)
        if r.status_code == 200:
            npm_latest = str(r.json().get("version") or "")
    except Exception:
        pass
    return {"local": local_ver or "desconocida", "npm_latest": npm_latest or "desconocida"}


def _sondear_modelos_ia_novedades() -> dict:
    return {
        "activos_env": ia_comite.resumen_proveedores_activos(),
        "gemini": ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False)[:5],
        "groq": ia_comite.descubrir_modelos_groq(es_vision=False)[:4],
        "openrouter": ia_comite.descubrir_modelos_openrouter_gratis(es_vision=False)[:4],
        "z_ai_free": ["glm-4.7-flash", "glm-4.6v-flash (vision)"],
    }


def _recopilar_repos_ya_evaluados() -> set[str]:
    vistos = set()
    for rng in (f"'{TAB_RADAR}'!F2:F", f"'{TAB_PROPUESTAS}'!F2:F"):
        for r in _leer_rango(rng):
            if r and r[0]:
                for m in re.findall(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", str(r[0])):
                    vistos.add(m.lower())
    return vistos


def ejecutar_radar_tecnologico_semanal(ahora_es: datetime) -> str:
    if not _radar_esta_en_cadencia_semanal(ahora_es):
        return "Radar semanal en cooldown (<7d)"

    svc = _get_sheets_svc()
    meta_info = _sondear_meta_graph_api()
    pypi_info = _sondear_pypi_clave()
    rem_info = _sondear_remotion()
    ia_info = _sondear_modelos_ia_novedades()

    prompt = f"""Eres Arquitecto de I+D evaluando el RADAR TECNOLÓGICO SEMANAL.
REGLAS: 1) NUNCA propongas subir `torch` > 2.14 en `salzillo.yml`. 2) NUNCA propongas tocar defaults de `historias.yml`. 3) NUNCA edites `requirements.txt` a mano (eso lo gestiona Dependabot automáticamente). 4) NUNCA propongas bajar versiones de acciones GitHub. 5) Máx 2 propuestas reales de alto impacto.
Meta API: {json.dumps(meta_info, ensure_ascii=False)}
PyPI: {json.dumps(pypi_info, ensure_ascii=False)}
Modelos IA: {json.dumps(ia_info, ensure_ascii=False)}
Remotion: {json.dumps(rem_info, ensure_ascii=False)}
SOLO JSON: {{"resumen_radar":"máx 260 car.","propuestas":[{{"tipo":"RADAR_TECH","titulo":"...","que_falla":"...","causa_raiz":"...","que_hara":"...","riesgo":"BAJO","garantias":"...","archivos":["herramientas_lab.py"]}}]}}"""

    res = _llamar_ia_json_texto(prompt) or {}
    resumen_radar = str(res.get("resumen_radar") or "Stack vigente sin alertas críticas.").strip()[:260]
    gh_res = radar_github_ia.sondear_repos_github_y_evaluar(
        GITHUB_TOKEN, _recopilar_repos_ya_evaluados(), ahora_es
    )
    gh_area = str(gh_res.get("area") or "GitHub")[:28]
    gh_str = f" | GitHub ({gh_area}): {gh_res.get('resumen', '')}"

    _sheets_exec(
        svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_RADAR}'!A:F",
            valueInputOption="RAW",
            body={
                "values": [[
                    ahora_es.strftime("%d/%m/%Y %H:%M"),
                    f"Config={meta_info['version_config_sistema']} | Py={','.join(meta_info.get('versiones_detectadas_py') or ['-'])}",
                    json.dumps(pypi_info, ensure_ascii=False)[:350],
                    json.dumps(ia_info, ensure_ascii=False)[:350],
                    f"local={rem_info['local']} | latest={rem_info['npm_latest']}",
                    (resumen_radar + gh_str)[:650],
                ]]
            },
        )
    )

    props = [
        p
        for p in (res.get("propuestas") or [])[:2]
        if isinstance(p, dict) and not _es_propuesta_ruido_o_prohibida(p)
    ]
    if props:
        registrar_propuestas_en_sheet(props, "RADAR_TECNOLOGICO", ahora_es)
    gh_props = gh_res.get("propuestas") or []
    if gh_props:
        registrar_propuestas_en_sheet(gh_props, "RADAR_GITHUB", ahora_es)
        _avisar_seguro(
            "🔭 Radar GitHub I+D encontró nueva herramienta",
            "\n".join(
                f"- {p.get('titulo')}: {p.get('que_falla', '')[:180]}" for p in gh_props
            ),
        )
    return f"Ejecutado ({resumen_radar[:75]} | GH={len(gh_props)})"


def generar_diagnostico_ia(wf_fallos: list, alertas_colas: list, salud_ias: str) -> dict:
    if not wf_fallos and not alertas_colas:
        return {
            "estado": "OK",
            "resumen": "Todo el ecosistema opera con normalidad.",
            "detalle_issue": "",
            "propuestas": [],
        }

    wf_dir = os.path.join(ROOT, ".github", "workflows")
    plugins_dir = os.path.join(ROOT, "modos_lab_plugins")
    archivos_reales = sorted(
        [f for f in os.listdir(ROOT) if f.endswith((".py", ".md", ".txt"))]
        + (
            [f"modos_lab_plugins/{f}" for f in os.listdir(plugins_dir) if f.endswith(".py")]
            if os.path.isdir(plugins_dir)
            else []
        )
        + (
            [f".github/workflows/{f}" for f in os.listdir(wf_dir) if f.endswith((".yml", ".yaml"))]
            if os.path.isdir(wf_dir)
            else []
        )
    )

    wf_ctx = []
    for f in wf_fallos:
        fc = dict(f)
        ap = os.path.join(ROOT, str(f.get("path") or "").lstrip("/")) if f.get("path") else ""
        if ap and os.path.isfile(ap):
            with open(ap, "r", encoding="utf-8") as fh:
                fc["yml_cabecera_real"] = "\n".join(fh.read().splitlines()[:45])
        wf_ctx.append(fc)

    prompt = f"""Eres Arquitecto Jefe auditando nuestro ecosistema.
Archivos reales: {json.dumps(archivos_reales, ensure_ascii=False)}
Workflows fallidos (36h): {json.dumps(wf_ctx, ensure_ascii=False)[:5500]}
Alertas Sheets / Colas / Libros: {json.dumps(alertas_colas, ensure_ascii=False)}
Salud IAs: {salud_ias}
REGLAS ESTRICTAS:
- NO inventes archivos ni pidas tocar reglas de otros workflows.
- NUNCA atribuyas un fallo a advertencias de deprecación de Node.js 20 ni a warnings de onnxruntime/punycode.
- NUNCA propongas bajar versiones de acciones GitHub (ej. @v7 -> @v5) ni editar requirements.txt a mano (eso lo gestiona Dependabot).
SOLO JSON: {{"estado":"ALERTA"|"CRITICO","titulo_corto":"...","resumen_1_linea":"...","explicacion_detallada_markdown":"...","propuestas_estructuradas":[{{"tipo":"CORRECCION_BUG","titulo":"...","que_falla":"...","causa_raiz":"...","que_hara":"...","riesgo":"BAJO","garantias":"...","archivos":["..."]}}]}}"""

    res = _llamar_ia_json_texto(prompt)
    if res and res.get("resumen_1_linea"):
        permitidos = set(archivos_reales) | {"Code.gs", "Index.html"}
        props_limpias = []
        raw_props = res.get("propuestas_estructuradas")
        for p in raw_props if isinstance(raw_props, list) else []:
            if not isinstance(p, dict):
                continue
            p["archivos"] = [str(a).strip() for a in (p.get("archivos") or []) if str(a).strip() in permitidos]
            if not p["archivos"] or _es_propuesta_ruido_o_prohibida(p):
                continue
            props_limpias.append(p)
        return {
            "estado": str(res.get("estado") or "ALERTA").upper(),
            "resumen": str(res.get("resumen_1_linea") or "")[:320],
            "detalle_issue": (
                f"## {res.get('titulo_corto', 'Incidencia')}\n\n"
                f"{res.get('explicacion_detallada_markdown', '')}"
            ),
            "propuestas": props_limpias,
        }

    partes = [
        f"Workflow {f['nombre']} ({f['conclusion']}): {f['extracto'][:200]}" for f in wf_fallos
    ] + alertas_colas
    return {
        "estado": "CRITICO" if wf_fallos else "ALERTA",
        "resumen": " | ".join(partes)[:320],
        "detalle_issue": "### Fallos detectados\n\n" + "\n\n".join(f"- {p}" for p in partes),
        "propuestas": [],
    }


def registrar_propuestas_en_sheet(propuestas: list, origen: str, ahora_es: datetime) -> None:
    if not propuestas:
        return
    svc = _get_sheets_svc()
    activos_tit = {
        str(r[4]).strip().lower()
        for r in _leer_rango(f"'{TAB_PROPUESTAS}'!A2:L")
        if len(r) >= 12
        and str(r[11]).strip().upper()
        in ("PROPUESTA", "CREANDO_PR", "PR_ABIERTO", "PROBANDO", "REVISION_MANUAL")
    }
    nuevas, fecha_str = [], ahora_es.strftime("%d/%m/%Y %H:%M")
    for idx, p in enumerate(propuestas):
        tit = _sanear_secretos(str(p.get("titulo") or "")).strip()[:95]
        if not tit or tit.lower() in activos_tit or _es_propuesta_ruido_o_prohibida(p):
            continue
        activos_tit.add(tit.lower())
        raw_arch = p.get("archivos")
        if isinstance(raw_arch, list):
            archs_list = [str(x).strip() for x in raw_arch if str(x).strip()]
        else:
            archs_list = [a.strip() for a in str(raw_arch or "").split(",") if a.strip()]
        estado_ini = (
            "REVISION_MANUAL"
            if (archs_list and any(a in ARCHIVOS_PROHIBIDOS_LEGADO for a in archs_list))
            else "PROPUESTA"
        )
        nuevas.append([
            f"PROP_{int(time.time())}_{idx}",
            fecha_str,
            origen,
            str(p.get("tipo") or "CORRECCION_BUG").upper(),
            tit,
            _sanear_secretos(p.get("que_falla") or "")[:650],
            _sanear_secretos(p.get("causa_raiz") or "")[:450],
            _sanear_secretos(p.get("que_hara") or "")[:650],
            str(p.get("riesgo") or "BAJO").upper(),
            str(p.get("garantias") or "Validado en rama lab/* con tests_sistema.py")[:400],
            ", ".join(archs_list)[:220],
            estado_ini,
            "",
            "",
            "",
            "",
        ])
    if nuevas:
        _sheets_exec(
            svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_PROPUESTAS}'!A:P",
                valueInputOption="RAW",
                body={"values": nuevas},
            )
        )


def intentar_auto_reparacion_en_legado(ahora_es: datetime, wf_fallos: list) -> str:
    if not GITHUB_TOKEN:
        return "Sin GITHUB_TOKEN para auto-reparación"
    svc = _get_sheets_svc()
    if any(
        "deprecated" in str(f.get("extracto") or "").lower()
        or "2635" in str(f.get("extracto") or "")
        for f in wf_fallos
    ):
        meta_api.resolver_version_meta(sheets_svc=svc, sheet_id=SHEET_ID, forzar_probe=True)

    rows_p = _leer_rango(f"'{TAB_PROPUESTAS}'!A2:P")
    hace_24h = ahora_es - timedelta(hours=24)
    for r in reversed(rows_p):
        est_p = str(r[11] if len(r) > 11 else "").strip().upper()
        tipo_p = str(r[3] if len(r) > 3 else "").strip().upper()
        origen_p = str(r[2] if len(r) > 2 else "").strip().upper()
        f_p = str(r[1] if len(r) > 1 else "").strip()
        en_cooldown = est_p == "APLICADO_AUTO_LEGADO" or (
            est_p in ("APLICADO", "CREANDO_PR", "ERROR_PR")
            and tipo_p in ("CORRECCION_BUG", "RADAR_TECH", "RADAR_GITHUB")
            and origen_p in ("AUDITOR_SISTEMA", "RADAR_TECNOLOGICO", "WATCHDOG_AUTO")
        )
        if en_cooldown and f_p:
            try:
                if datetime.strptime(f_p[:16], "%d/%m/%Y %H:%M").replace(tzinfo=TZ_ES) > hace_24h:
                    return "Cooldown 24h auto-reparación segura"
            except Exception:
                pass

    candidata = None
    for r in reversed(rows_p):
        est = str(r[11] if len(r) > 11 else "").strip().upper()
        tipo = str(r[3] if len(r) > 3 else "").strip().upper()
        riesgo = str(r[8] if len(r) > 8 else "").strip().upper()
        origen = str(r[2] if len(r) > 2 else "").strip().upper()
        archs = [a.strip() for a in str(r[10] if len(r) > 10 else "").split(",") if a.strip()]
        if (
            est == "PROPUESTA"
            and riesgo == "BAJO"
            and tipo in ("CORRECCION_BUG", "RADAR_TECH", "RADAR_GITHUB")
            and origen in ("AUDITOR_SISTEMA", "RADAR_TECNOLOGICO", "WATCHDOG_AUTO")
            and archs
            and "requirements.txt" not in archs
            and not any(a in ARCHIVOS_PROHIBIDOS_LEGADO for a in archs)
        ):
            candidata = str(r[0]).strip()
            break
    if not candidata:
        return "Sin parches BAJO riesgo elegibles"

    try:
        r_disp = _HTTP.post(
            f"https://api.github.com/repos/{GITHUB_REPO}/actions/workflows/lab_modos.yml/dispatches",
            headers=_gh_headers(),
            json={"ref": "main", "inputs": {"accion": "auto_reparar_seguro", "id_propuesta": candidata}},
            timeout=15,
        )
        if r_disp.status_code in (200, 204):
            return f"Disparada auto-reparación segura para {candidata}"
        return f"Aviso dispatch HTTP {r_disp.status_code}"
    except Exception as e:
        return f"Aviso dispatch: {str(e)[:90]}"


def gestionar_issue_github(estado: str, resumen: str, cuerpo_md: str) -> None:
    if not GITHUB_TOKEN or estado == "OK" or not cuerpo_md:
        return
    try:
        r = _HTTP.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/issues",
            params={"state": "open", "per_page": 15},
            headers=_gh_headers(),
            timeout=15,
        )
        if r.status_code == 200:
            for iss in r.json():
                if "[AUDITOR]" in str(iss.get("title", "")) and resumen[:35] in str(iss.get("body", "")):
                    return
        rp = _HTTP.post(
            f"https://api.github.com/repos/{GITHUB_REPO}/issues",
            headers=_gh_headers(),
            json={
                "title": f"[AUDITOR] {resumen[:72]}",
                "body": _sanear_secretos(cuerpo_md) + "\n\n---\n*Generado por `auditor_sistema.py`.*",
            },
            timeout=15,
        )
        if rp.status_code not in (200, 201):
            print(f"   [Aviso Issue GitHub] HTTP {rp.status_code}")
    except Exception as e:
        print(f"   [Aviso Issue GitHub] {str(e)[:100]}")


def main() -> None:
    t0 = time.time()
    ahora_utc = datetime.now(timezone.utc)
    ahora_es = ahora_utc.astimezone(TZ_ES)
    print("==========================================================")
    print("  AUDITOR GLOBAL DEL ECOSISTEMA v3.3 (FILTRO REAL LOGS)")
    print("==========================================================")

    svc = _get_sheets_svc()
    asegurar_hojas_auditor()
    wf_res = auditar_workflows_github(ahora_utc)
    alertas_colas = auditar_hojas_y_colas(ahora_es)
    salud_ias = auditar_proveedores_ia()
    backup_res = ejecutar_backup_sheet_7d()
    snap_res = exportar_backup_json_local(ahora_es)
    radar_res = ejecutar_radar_tecnologico_semanal(ahora_es)

    diag = generar_diagnostico_ia(wf_res["fallos"], alertas_colas, salud_ias)
    wf_txt = (
        ", ".join(f"{f['nombre']} ({f['conclusion']})" for f in wf_res["fallos"])
        or "Ninguno (Todos OK)"
    )
    colas_txt = " | ".join(alertas_colas) or "Sin incidencias"

    if diag.get("propuestas"):
        registrar_propuestas_en_sheet(diag["propuestas"], "AUDITOR_SISTEMA", ahora_es)
    auto_rep_res = intentar_auto_reparacion_en_legado(ahora_es, wf_res["fallos"])

    _sheets_exec(
        svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_AUDITOR}'!A:G",
            valueInputOption="RAW",
            body={
                "values": [[
                    ahora_es.strftime("%d/%m/%Y %H:%M"),
                    diag["estado"],
                    wf_txt,
                    colas_txt,
                    salud_ias,
                    f"{backup_res} | {snap_res}",
                    f"{diag['resumen']} | Radar: {radar_res} | AutoRep: {auto_rep_res}",
                ]]
            },
        )
    )

    if diag["estado"] != "OK":
        gestionar_issue_github(diag["estado"], diag["resumen"], diag["detalle_issue"])
        if diag["estado"] == "CRITICO":
            _avisar_seguro(
                f"🚨 Auditor Global: [{diag['estado']}]",
                f"WF: {wf_txt}\n{diag['resumen']}",
            )

    print(
        f"-> Estado: [{diag['estado']}] | WF: {wf_txt} | Backup: {snap_res} | Tiempo: {int(time.time() - t0)}s"
    )


if __name__ == "__main__":
    main()