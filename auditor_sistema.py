from __future__ import annotations

import gzip
import io
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Any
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
    import ecosistema_contratos as ec
except Exception:
    ec = None

try:
    from ddgs import DDGS
except Exception:
    DDGS = None

if isinstance(sys.stdout, io.TextIOWrapper):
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
GITHUB_API_VERSION = "2026-03-10"
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
FORZAR_RADAR = os.environ.get("FORZAR_RADAR", "false").strip().lower() == "true"

TAB_AUDITOR = "Auditor_Sistema"
TAB_PROPUESTAS = "Propuestas_Mejora"
TAB_RADAR = "Radar_Tecnologico"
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
    r"error TS\d{4}|error\[|TimeoutError|TIMEOUT|syntax-check|actionlint|invalid-syntax|"
    r"canceled|HTTP [45]\d\d|FAILED|GLIBC_|Process completed with exit code|Indica una consulta|❌|⛔)",
    re.I,
)

_PATRON_ERROR_INPUT_HUMANO = re.compile(
    r"(Indica una consulta en 'pregunta'|falta el input|empty input)",
    re.I,
)

# Patrones típicos de alucinaciones de esquema que no existen en este repo.
_PATRONES_ESQUEMA_FANTASMA: tuple[str, ...] = (
    "book_id",
    "page_id",
    "status='aprobado'",
    'status="aprobado"',
    "publicador_legado.py",
    "diccionario libros",
)

_PATRON_ARCHIVO_EN_TEXTO = re.compile(
    r"\b([A-Za-z0-9_./-]+\.(?:py|tsx|ts|yml|yaml|gs))\b"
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
sheets_svc: Any = None


def _get_sheets_svc() -> Any:
    global sheets_svc
    if sheets_svc is None:
        if not SA_KEY_RAW:
            raise RuntimeError("Falta la variable de entorno GCP_SA_KEY.")
        sa_key_json = json.loads(SA_KEY_RAW)
        creds = service_account.Credentials.from_service_account_info(
            sa_key_json, scopes=["https://www.googleapis.com/auth/spreadsheets"]
        )
        sheets_svc = build("sheets", "v4", credentials=creds, cache_discovery=False)
    return sheets_svc


def _sanear_secretos(msg: object) -> str:
    s = str(msg or "")
    if ec is not None and hasattr(ec, "redactar_secretos"):
        s = str(ec.redactar_secretos(s))
    if WEBAPP_SECRET and len(WEBAPP_SECRET) >= 6:
        s = s.replace(WEBAPP_SECRET, "***")
    if GITHUB_TOKEN and len(GITHUB_TOKEN) >= 8:
        s = s.replace(GITHUB_TOKEN, "***")
    return _PATRON_SECRETO.sub(
        lambda m: (str(m.group(2)) + "***") if m.group(2) else "[SECRET_ENMASCARADO]",
        s,
    )


def _avisar_seguro(titulo: str, cuerpo: str) -> None:
    try:
        notificador.enviar_aviso(titulo, _sanear_secretos(cuerpo))
    except Exception as e:
        print(f"   [Aviso notificador] {_sanear_secretos(e)[:120]}")


def _sheets_exec(req: Any) -> Any:
    for intento in range(4):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 3:
                time.sleep(8 * (intento + 1))
                continue
            raise
        except (requests.exceptions.RequestException, TimeoutError, OSError):
            if intento < 3:
                time.sleep(5 * (intento + 1))
                continue
            raise
    return {}


def _gh_headers() -> dict[str, str]:
    h = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": GITHUB_API_VERSION,
        "User-Agent": "Correlativas-Auditor/4.1",
    }
    if GITHUB_TOKEN:
        h["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return h


def _normalizar_lista_archivos(raw: object) -> list[str]:
    if isinstance(raw, list):
        return [re.sub(r"^(?:\./)+", "", str(x).strip().replace("\\", "/")) for x in raw if str(x).strip()]
    if isinstance(raw, str) and raw.strip():
        return [re.sub(r"^(?:\./)+", "", x.strip().replace("\\", "/")) for x in raw.split(",") if x.strip()]
    return []


def _listar_archivos_reales_repo() -> list[str]:
    wf_dir = os.path.join(ROOT, ".github", "workflows")
    plugins_dir = os.path.join(ROOT, "modos_lab_plugins")
    rem_src = os.path.join(ROOT, "remotion_tv", "src")
    return sorted(
        [f for f in os.listdir(ROOT) if f.endswith((".py", ".md", ".txt", ".gs", ".html"))]
        + ([f"modos_lab_plugins/{f}" for f in os.listdir(plugins_dir) if f.endswith(".py")] if os.path.isdir(plugins_dir) else [])
        + ([f".github/workflows/{f}" for f in os.listdir(wf_dir) if f.endswith((".yml", ".yaml"))] if os.path.isdir(wf_dir) else [])
        + ([f"remotion_tv/src/{f}" for f in os.listdir(rem_src) if f.endswith((".ts", ".tsx"))] if os.path.isdir(rem_src) else [])
    )


def _construir_resumen_contratos_reales() -> str:
    """Inyecta esquemas verificados reales de `ecosistema_contratos.py` para evitar alucinaciones."""
    if ec is None:
        return "Contratos no importables (NO inventes nombres de columnas ni tablas)."
    esquema: dict[str, object] = {
        "TABS_REALES": dict(getattr(ec, "TABS_REALES", {})),
        "IDX_LIBRO_PAGINAS": dict(getattr(ec, "IDX_LIBRO_PAGINAS", {})),
        "ESTADOS_LIBRO_PAGINAS": ["BORRADOR", "APROBADA", "REVISAR_PERTENENCIA", "DESCARTADA_LIBRO"],
        "IDX_COLA_REELS": dict(getattr(ec, "IDX_COLA_REELS", {})),
        "IDX_VIDEOTECA_INDICE": dict(getattr(ec, "IDX_VIDEOTECA_INDICE", {})),
        "IDX_VIDEOTECA_CLIPS": dict(getattr(ec, "IDX_VIDEOTECA_CLIPS", {})),
        "IDX_VIDEOTECA_PERMISOS": dict(getattr(ec, "IDX_VIDEOTECA_PERMISOS", {})),
        "IDX_SALZILLO_PROPS": dict(getattr(ec, "IDX_SALZILLO_PROPS", {})),
        "IDX_SALZILLO_OBRAS": dict(getattr(ec, "IDX_SALZILLO_OBRAS", {})),
        "NOTA_IMPORTANTE": (
            "REVISAR_PERTENENCIA en Libro_Paginas y ALERTA en Salzillo_Libro_Capitulos son "
            "estados editoriales humanos normales, NO errores de código ni duplicados de ID."
        ),
    }
    return json.dumps(esquema, ensure_ascii=False)[:4200]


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


def _es_propuesta_ruido_o_prohibida(p: dict[str, Any]) -> bool:
    txt = json.dumps(p, ensure_ascii=False).lower()
    archs = _normalizar_lista_archivos(p.get("archivos"))
    if "requirements.txt" in archs:
        return True
    if "salzillo" in txt and "torch" in txt:
        return True
    if "node.js 20" in txt or "deprecación de node" in txt or "deprecacion de node" in txt:
        return True
    if "revisar_pertenencia" in txt and "book_id" in txt:
        return True
    return False


def _archivos_mencionados_existen(texto: str, archivos_reales_set: set[str]) -> list[str]:
    """Detecta referencias a archivos `.py/.ts/.tsx/.yml/.gs` inexistentes (señal de alucinación)."""
    basenames = {os.path.basename(a).lower() for a in archivos_reales_set}
    fantasmas: list[str] = []
    for m in _PATRON_ARCHIVO_EN_TEXTO.findall(texto or ""):
        cand = re.sub(r"^(?:\./)+", "", m.strip().replace("\\", "/"))
        if cand in ("requirements.txt", "package.json"):
            continue
        if cand not in archivos_reales_set and os.path.basename(cand).lower() not in basenames:
            if cand not in fantasmas:
                fantasmas.append(cand)
    return fantasmas


def _validar_propuesta_grounded(
    p: dict[str, Any],
    archivos_reales_set: set[str],
    evidencia_base_low: str,
) -> tuple[bool, str]:
    """Rechaza propuestas alucinadas, sin evidencia literal o sobre archivos/campos fantasma."""
    if _es_propuesta_ruido_o_prohibida(p):
        return False, "ruido_o_prohibida"

    permitidos = archivos_reales_set | {"Code.gs", "Index.html"}
    archs = [a for a in _normalizar_lista_archivos(p.get("archivos")) if a in permitidos]
    if not archs:
        return False, "sin_archivos_reales"
    p["archivos"] = archs

    cuerpo_prop = " ".join(
        str(p.get(k) or "") for k in ("titulo", "que_falla", "causa_raiz", "que_hara")
    )
    cuerpo_low = cuerpo_prop.lower()

    fantasmas = _archivos_mencionados_existen(cuerpo_prop, permitidos)
    if fantasmas:
        return False, f"archivos_fantasma:{fantasmas[:3]}"

    codigo_obj_low = ""
    for rel in archs[:2]:
        fp = os.path.join(ROOT, rel)
        if os.path.isfile(fp):
            try:
                with open(fp, "r", encoding="utf-8") as fh:
                    codigo_obj_low += "\n" + fh.read().lower()
            except OSError:
                return False, f"archivo_ilegible:{rel}"
    for pat_f in _PATRONES_ESQUEMA_FANTASMA:
        if pat_f in cuerpo_low and pat_f not in evidencia_base_low and pat_f not in codigo_obj_low:
            return False, f"esquema_fantasma:{pat_f}"

    ev = str(p.get("evidencia_literal") or "").strip().lower()
    if str(p.get("tipo") or "CORRECCION_BUG").upper() == "CORRECCION_BUG" and evidencia_base_low:
        if ev and len(ev) >= 8:
            trozos = [t.strip() for t in re.split(r"[\n|]+", ev) if len(t.strip()) >= 8]
            if trozos and not any(t[:32] in evidencia_base_low for t in trozos):
                return False, "evidencia_no_coincide"

    return True, "OK"


def asegurar_hojas_auditor() -> None:
    svc = _get_sheets_svc()
    meta = _sheets_exec(svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    sheets_raw = meta.get("sheets", []) if isinstance(meta, dict) else []
    existentes = {
        str(s["properties"]["title"])
        for s in sheets_raw
        if isinstance(s, dict) and isinstance(s.get("properties"), dict) and s["properties"].get("title")
    }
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
            _sheets_exec(svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": nom}}}]}))
            _sheets_exec(svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{nom}'!A1", valueInputOption="RAW", body={"values": cab}))


def _leer_rango(rango: str) -> list[list[Any]]:
    try:
        svc = _get_sheets_svc()
        resp = _sheets_exec(svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=rango))
        vals = resp.get("values", []) if isinstance(resp, dict) else []
        return vals if isinstance(vals, list) else []
    except Exception:
        return []


def _descargar_extracto_error_run(run_id: int) -> str:
    if not GITHUB_TOKEN:
        return "(sin GITHUB_TOKEN para leer log)"
    try:
        rj = _HTTP.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/actions/runs/{run_id}/jobs",
            headers=_gh_headers(),
            allow_redirects=False,
            timeout=15,
        )
        if rj.status_code != 200:
            return f"(jobs HTTP {rj.status_code})"
        j_data = rj.json()
        jobs = j_data.get("jobs", []) if isinstance(j_data, dict) else []
        fallidos = [
            j for j in jobs
            if isinstance(j, dict) and j.get("conclusion") in ("failure", "timed_out", "cancelled")
        ]
        if not fallidos:
            return "(sin job fallido detallado)"
        job0 = fallidos[0]
        rl = _HTTP.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/actions/jobs/{job0['id']}/logs",
            headers=_gh_headers(),
            allow_redirects=False,
            timeout=20,
        )
        log_txt = ""
        if rl.status_code in (301, 302, 303, 307):
            loc = str(rl.headers.get("Location") or "").strip()
            url_ok = loc.startswith("https://") and (
                True
                if (ec is None or not hasattr(ec, "url_publica_segura"))
                else bool(ec.url_publica_segura(loc, verificar_dns=True))
            )
            if url_ok:
                # Descarga el log firmado SIN reenviar cabecera Authorization
                r_blob = requests.get(loc, allow_redirects=False, timeout=20)
                if r_blob.status_code == 200:
                    log_txt = r_blob.text
        elif rl.status_code == 200:
            log_txt = rl.text

        if not log_txt:
            pasos = [
                str(s.get("name") or "")
                for s in (job0.get("steps") or [])
                if isinstance(s, dict) and s.get("conclusion") == "failure"
            ]
            return f"Paso fallido: {', '.join(pasos) or 'desconocido'}"
        return _extraer_lineas_error_reales(log_txt[-250_000:], max_chars=1800)
    except Exception as e:
        return f"(error leyendo log: {_sanear_secretos(e)[:120]})"


def _hay_lab_modos_en_curso() -> bool:
    if not GITHUB_TOKEN:
        return False
    try:
        r = _HTTP.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/actions/workflows/lab_modos.yml/runs",
            params={"per_page": 5},
            headers=_gh_headers(),
            allow_redirects=False,
            timeout=10,
        )
        if r.status_code == 200:
            data = r.json()
            runs = data.get("workflow_runs", []) if isinstance(data, dict) else []
            return any(
                isinstance(run, dict) and run.get("status") in ("in_progress", "queued", "waiting")
                for run in runs
            )
    except Exception as e:
        print(f"   [auditor_sistema L443] {type(e).__name__}: {str(e)[:60]}")
    return False


def auditar_workflows_github(ahora_utc: datetime) -> dict[str, Any]:
    if not GITHUB_TOKEN:
        return {"ok": True, "fallos": [], "nota": "Sin GITHUB_TOKEN"}
    hace_36h = ahora_utc - timedelta(hours=36)
    fallos: list[dict[str, Any]] = []
    vistos_wf: set[Any] = set()
    try:
        r = _HTTP.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/actions/runs",
            params={"per_page": 50},
            headers=_gh_headers(),
            allow_redirects=False,
            timeout=18,
        )
        if r.status_code != 200:
            return {"ok": False, "fallos": [{"nombre": "GitHub API", "conclusion": f"HTTP {r.status_code}", "extracto": r.text[:200]}]}
        data = r.json()
        runs = data.get("workflow_runs", []) if isinstance(data, dict) else []
        for run in runs:
            if not isinstance(run, dict):
                continue
            head_branch = str(run.get("head_branch") or "")
            if head_branch.startswith(("lab/", "autofix/", "auto-update/")):
                continue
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
            created_at = str(run.get("created_at") or "")
            if not created_at:
                continue
            try:
                dt_r = datetime.strptime(created_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if dt_r < hace_36h:
                continue
            if conc in ("failure", "timed_out", "cancelled"):
                extracto = _descargar_extracto_error_run(int(run["id"]))
                if _PATRON_ERROR_INPUT_HUMANO.search(extracto):
                    print(f"   [Auditor] Ignorado fallo por input manual vacío en {wf_nom}.")
                    continue
                fallos.append({
                    "nombre": wf_nom, "path": str(run.get("path") or ""), "conclusion": conc,
                    "fecha_utc": created_at, "url": str(run.get("html_url") or ""), "extracto": extracto,
                })
    except Exception as e:
        fallos.append({"nombre": "GitHub API", "conclusion": "exception", "extracto": _sanear_secretos(e)[:200]})
    return {"ok": len(fallos) == 0, "fallos": fallos}


def _parsear_fecha_cola(raw: str) -> datetime | None:
    """Acepta fechas ISO o las que Sheets USER_ENTERED deja en es-ES (dd/mm/yyyy, hh:mm:ss)."""
    s = str(raw or "").strip()
    if not s:
        return None
    formatos = (
        "%d/%m/%Y, %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y, %H:%M", "%d/%m/%Y %H:%M",
        "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y", "%Y-%m-%d",
    )
    for fmt in formatos:
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=TZ_ES)
        except ValueError:
            continue
    return None


def _auto_desatascar_colas_colgadas(ahora_es: datetime) -> list[str]:
    svc = _get_sheets_svc()
    recuperadas: list[str] = []
    hace_2h = ahora_es - timedelta(hours=2)

    for idx, r in enumerate(_leer_rango("'Cola_Reels'!A2:P"), start=2):
        est = str(r[12] if len(r) > 12 else "").strip().upper()
        f_act = str(r[15] if len(r) > 15 else "").strip()
        if est == "PROCESANDO" and f_act:
            dt_act = _parsear_fecha_cola(f_act)
            if dt_act is None:
                print(f"   [auditor_sistema] Fecha no reconocida en Cola_Reels fila {idx}: {f_act[:24]!r}")
                continue
            try:
                if dt_act < hace_2h:
                    _sheets_exec(svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Cola_Reels'!M{idx}", valueInputOption="RAW", body={"values": [["PENDIENTE"]]}))
                    recuperadas.append(f"Cola_Reels fila {idx} ({r[0] if r else ''}) devuelta a PENDIENTE")
            except Exception as e:
                print(f"   [auditor_sistema L518] {type(e).__name__}: {str(e)[:60]}")

    if _hay_lab_modos_en_curso():
        return recuperadas

    for idx, r in enumerate(_leer_rango(f"'{TAB_PROPUESTAS}'!A2:L"), start=2):
        est = str(r[11] if len(r) > 11 else "").strip().upper()
        f_p = str(r[1] if len(r) > 1 else "").strip()
        if est in ("PROBANDO", "CREANDO_PR") and f_p:
            dt_p = _parsear_fecha_cola(f_p)
            if dt_p is None:
                continue
            try:
                if dt_p < hace_2h:
                    _sheets_exec(svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!L{idx}", valueInputOption="RAW", body={"values": [["PROPUESTA"]]}))
                    recuperadas.append(f"Propuestas_Mejora fila {idx} ({r[0] if r else ''}) devuelta a PROPUESTA")
            except Exception as e:
                print(f"   [auditor_sistema L532] {type(e).__name__}: {str(e)[:60]}")
    return recuperadas


def _auditar_salud_plugins_y_remotion() -> list[str]:
    alertas: list[str] = []
    try:
        import modos_lab

        sal = modos_lab.verificar_salud_plugins()
        if isinstance(sal, dict):
            if sal.get("errores_carga"):
                alertas.append(f"modos_lab errores carga: {sal['errores_carga']}")
            if sal.get("estilos_duplicados"):
                alertas.append(f"modos_lab estilos clonados: {sal['estilos_duplicados']}")
    except Exception as e_ml:
        alertas.append(f"modos_lab no importable: {str(e_ml)[:100]}")

    pkg_p = os.path.join(ROOT, "remotion_tv", "package.json")
    if os.path.isfile(pkg_p):
        try:
            with open(pkg_p, "r", encoding="utf-8") as fh:
                pkg = json.load(fh)
            if isinstance(pkg, dict):
                deps: dict[str, Any] = {}
                if isinstance(pkg.get("dependencies"), dict):
                    deps.update(pkg["dependencies"])
                if isinstance(pkg.get("devDependencies"), dict):
                    deps.update(pkg["devDependencies"])
                rem_vers = {k: str(v) for k, v in deps.items() if k == "remotion" or k.startswith("@remotion/")}
                if rem_vers and len(set(rem_vers.values())) > 1:
                    alertas.append(f"remotion_tv versiones desalineadas: {rem_vers}")
                elif any(v.startswith(("^", "~")) for v in rem_vers.values()):
                    alertas.append("remotion_tv usa ^/~ en @remotion/* (fijar versión exacta)")
        except Exception as e:
            print(f"   [auditor_sistema L567] {type(e).__name__}: {str(e)[:60]}")
    return alertas


_RE_ERROR_QA_COLA_REELS = re.compile(r"^ERROR:\s*(?:QA\b|Fallo higiene editorial)", re.IGNORECASE)


def _clasificar_errores_cola_reels(rows: list[list[str]]) -> tuple[list[str], list[str]]:
    """Separa errores técnicos de rechazos de QA (editoriales) en `Cola_Reels`.

    Un rechazo de QA no es un fallo del código actual: queda a la espera de que el
    propietario reencole o descarte la fila, así que va a notas editoriales.
    Devuelve `(alertas_tecnicas, notas_editoriales)`.
    """
    tecnicos: list[str] = []
    rechazos: list[tuple[int, str]] = []
    for idx, r in enumerate(rows, start=2):
        estado = str(r[12] if len(r) > 12 else "").strip()
        if "ERROR" not in estado.upper():
            continue
        if _RE_ERROR_QA_COLA_REELS.match(estado):
            fecha = str(r[15] if len(r) > 15 else "").strip()
            rechazos.append((idx, fecha))
        else:
            tecnicos.append(f"fila {idx}: {estado[:90]}")
    alertas: list[str] = []
    notas: list[str] = []
    if tecnicos:
        detalle = "; ".join(tecnicos[:3])
        alertas.append(f"Cola_Reels: {len(tecnicos)} reel(s) con ERROR técnico ({detalle})")
    if rechazos:
        filas_txt = ", ".join(str(i) for i, _ in rechazos[:8])
        fechas_dt: list[datetime] = []
        for _i, fecha_reel in rechazos:
            dt_reel = _parsear_fecha_cola(fecha_reel)
            if dt_reel is not None:
                fechas_dt.append(dt_reel)
        ultimo = max(fechas_dt).strftime("%d/%m/%Y") if fechas_dt else "fecha desconocida"
        notas.append(
            f"[Editorial] Cola_Reels: {len(rechazos)} reel(s) rechazados por QA pendientes de reencolar o descartar "
            f"(filas {filas_txt}; último {ultimo})"
        )
    return alertas, notas


def auditar_hojas_y_colas_detallado(ahora_es: datetime) -> tuple[list[str], list[str]]:
    """Separa alertas TÉCNICAS (van a IA/Issues) de notas EDITORIALES humanas (solo info)."""
    svc = _get_sheets_svc()
    alertas_tecnicas: list[str] = []
    notas_editoriales: list[str] = []

    recuperadas = _auto_desatascar_colas_colgadas(ahora_es)
    if recuperadas:
        notas_editoriales.append("Auto-recuperadas: " + "; ".join(recuperadas[:3]))

    alertas_tecnicas.extend(_auditar_salud_plugins_y_remotion())

    ok_tok, msg_tok = meta_api.verificar_salud_token_meta(sheets_svc=svc, sheet_id=SHEET_ID)
    if not ok_tok:
        alertas_tecnicas.append(f"TOKEN_META_CRITICO: {msg_tok}")
        _avisar_seguro("🔑 ALERTA META_ACCESS_TOKEN", str(msg_tok))

    rows_p = _leer_rango("'Programadas_IG'!A2:M")
    en_proc, err_p, fb_err_final = 0, 0, 0
    stories_por_dia: dict[str, int] = {}
    for r in rows_p:
        est = str(r[8] if len(r) > 8 else "").strip().upper()
        if est == "EN_PROCESO":
            en_proc += 1
        elif est in ("ERROR", "REINTENTO_2"):
            err_p += 1
        if len(r) > 12 and "FB_ERROR_FINAL:" in str(r[12]):
            fb_err_final += 1
        if est in ("PROGRAMADO", "PUBLICADO", "PUBLICADO_DIRECTO", "EN_PROCESO"):
            f_txt = str(r[2] if len(r) > 2 else "").strip()
            es_st = "STORY" in str(r[1] if len(r) > 1 else "").upper() or '"STORY"' in str(r[6] if len(r) > 6 else "").upper()
            if f_txt and es_st:
                stories_por_dia[f_txt] = stories_por_dia.get(f_txt, 0) + 1
    if en_proc:
        alertas_tecnicas.append(f"Programadas_IG: {en_proc} fila(s) en EN_PROCESO")
    if err_p:
        alertas_tecnicas.append(f"Programadas_IG: {err_p} fila(s) en ERROR/REINTENTO_2")
    if fb_err_final:
        alertas_tecnicas.append(f"Facebook espejo: {fb_err_final} Reel(s) con FB_ERROR_FINAL")
    hoy_es_str = ahora_es.strftime("%d/%m/%Y")
    if stories_por_dia.get(hoy_es_str, 0) > 1:
        alertas_tecnicas.append(f"Programadas_IG: {stories_por_dia[hoy_es_str]} Stories hoy ({hoy_es_str})")

    rows_r = _leer_rango("'Cola_Reels'!A2:P")
    alertas_reels, notas_reels = _clasificar_errores_cola_reels(rows_r)
    alertas_tecnicas.extend(alertas_reels)
    notas_editoriales.extend(notas_reels)

    rows_lc = _leer_rango("'Libro_Cola'!J2:J")
    err_lc = sum(1 for r in rows_lc if r and str(r[0]).strip().upper() == "ERROR")
    if err_lc >= 3:
        alertas_tecnicas.append(f"Libro_Cola: {err_lc} ficha(s) en ERROR")

    # Tareas editoriales humanas: NO son fallos técnicos ni deben disparar propuestas de código
    rows_lp = _leer_rango("'Libro_Paginas'!T2:T")
    ap_lp = sum(1 for r in rows_lp if r and str(r[0]).strip().upper() == "APROBADA")
    rev_lp = sum(1 for r in rows_lp if r and str(r[0]).strip().upper() == "REVISAR_PERTENENCIA")
    if rev_lp > 0:
        notas_editoriales.append(
            f"[Editorial] Libro_Paginas: {rev_lp} entrada(s) en REVISAR_PERTENENCIA ({ap_lp} aprobadas)"
        )

    rows_sc = _leer_rango("'Salzillo_Libro_Capitulos'!G2:G")
    al_sc = sum(1 for r in rows_sc if r and str(r[0]).strip().upper() == "ALERTA")
    if al_sc:
        notas_editoriales.append(f"[Editorial] Salzillo_Libro_Capitulos: {al_sc} capítulo(s) con dictamen ALERTA")

    rows_sz = _leer_rango("'Salzillo_Indice'!H2:H")
    falla_sz = sum(1 for r in rows_sz if r and "ERROR_IA_FALLA" in str(r[0]).upper())
    reint_sz = sum(1 for r in rows_sz if r and "ERROR_IA_REINTENTAR" in str(r[0]).upper())
    if falla_sz:
        alertas_tecnicas.append(f"Salzillo_Indice: {falla_sz} documentos en ERROR_IA_FALLA")
    if reint_sz:
        notas_editoriales.append(f"[IA] Salzillo_Indice: {reint_sz} documentos reintentarán automáticamente")

    fotos_vistas: set[str] = set()
    reps: list[str] = []
    for r in _leer_rango("'Historial_Historias_IG'!A2:D"):
        c0 = str(r[0] if len(r) > 0 else "").strip()
        if c0.upper().startswith("FOTO_"):
            fid = c0[5:].lower()
            if fid in fotos_vistas:
                reps.append(str(r[2] if len(r) > 2 else fid)[:40])
            fotos_vistas.add(fid)
    if reps:
        alertas_tecnicas.append(f"Historial_Historias_IG: {len(reps)} foto(s) repetidas")

    rows_au = _leer_rango("'Auditoria_IG'!A1:D2")
    act_str = str(rows_au[0][3] if rows_au and len(rows_au[0]) > 3 else "").strip()
    if act_str:
        try:
            dt_au = datetime.strptime(act_str[:16], "%d/%m/%Y %H:%M").replace(tzinfo=TZ_ES)
            if (ahora_es - dt_au) > timedelta(hours=36):
                alertas_tecnicas.append(f"Auditoria_IG desactualizada ({act_str})")
        except Exception as e:
            print(f"   [auditor_sistema L663] {type(e).__name__}: {str(e)[:60]}")

    return alertas_tecnicas, notas_editoriales


def auditar_hojas_y_colas(ahora_es: datetime) -> list[str]:
    """Compatibilidad con llamadores previos: devuelve solo alertas técnicas reales."""
    alertas_tecnicas, _ = auditar_hojas_y_colas_detallado(ahora_es)
    return alertas_tecnicas


def auditar_proveedores_ia() -> str:
    resumen = ia_comite.resumen_proveedores_activos()
    mods_g = ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False)
    mods_q = ia_comite.descubrir_modelos_groq(es_vision=False)
    extra = f" | Gem={mods_g[0] if mods_g else 'none'} | Groq={mods_q[0] if mods_q else 'none'}"
    if hasattr(ia_comite, "obtener_estado_circuitos"):
        circ = ia_comite.obtener_estado_circuitos()
        if isinstance(circ, dict):
            extra += (
                f" | Ckt(ag={circ.get('gemini_modelos_agotados', 0)},"
                f"cool={int(circ.get('gemini_cooldowns_activos', 0)) + int(circ.get('externos_cooldowns_activos', 0))})"
            )
    tel_str = ia_comite.obtener_resumen_telemetria(top_n=6) if hasattr(ia_comite, "obtener_resumen_telemetria") else ""
    if tel_str:
        extra += f" | Tel: {tel_str}"
    return (resumen + extra)[:650]


def ejecutar_backup_sheet_7d() -> str:
    if not DRIVE_UPLOAD_URL:
        return "Sin DRIVE_UPLOAD_URL"
    if not DRIVE_UPLOAD_URL.startswith("https://") or (
        ec is not None and hasattr(ec, "url_publica_segura") and not ec.url_publica_segura(DRIVE_UPLOAD_URL, verificar_dns=True)
    ):
        return "Bloqueado DRIVE_UPLOAD_URL insegura"
    try:
        params = {"cron": "backup7d"}
        if WEBAPP_SECRET:
            params["secret"] = WEBAPP_SECRET
        r = _HTTP.get(DRIVE_UPLOAD_URL, params=params, timeout=45)
        if r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            if isinstance(d, dict) and d.get("ok"):
                return f"OK ({d.get('archivo', 'copia')} | purg={d.get('eliminados', 0)})"
            return f"Aviso: {(d.get('error') if isinstance(d, dict) else '') or 'sin detalle'}"
        return f"HTTP {r.status_code}"
    except Exception as e:
        return f"Error: {_sanear_secretos(e)[:90]}"


def exportar_backup_json_local(ahora_es: datetime) -> str:
    svc = _get_sheets_svc()
    tabs = [
        "Hemeroteca", "Programadas_IG", "Cola_Reels", "Propuestas_Mejora",
        "Config_Sistema", "Historial_Historias_IG", "Memoria_Editorial_Humana",
        "Comentarios_Respondidos", "Historial_DM_Archivo", "Trial_Reels_Lab", "Estudios_Epocas",
        "Auditoria_IG", "Historial_Auditoria_IG", "Feedback_IG_Auto",
        "Metricas_Posts_FB", "Auditoria_FB", "Feedback_FB_Auto", "Historial_Auditoria_FB",
        "Metricas_YT", "Auditoria_YT", "Feedback_YT_Auto", "Historial_Auditoria_YT",
        "Metricas_TikTok", "Auditoria_TikTok", "Feedback_TikTok_Auto",
        "Metricas_Threads", "Auditoria_Threads", "Metricas_Funnel",
        "Tendencias_Reels", "Tendencias_FACEBOOK", "Tendencias_TIKTOK",
        "Tendencias_YOUTUBE_SHORTS", "Tendencias_YOUTUBE_LONG", "Tendencias_THREADS",
        "Videoteca_Indice", "Videoteca_Clips", "Videoteca_Permisos",
        "Experimentos_IG", "Auditoria_Creativa_Reels",
        "Libro_Cola", "Libro_Paginas", "Libro_Fotos", "Libro_Progreso",
        "Libro_Prologos", "Libro_Permisos", "Libro_Marketing",
        "Salzillo_Indice", "Salzillo_Documentos", "Salzillo_Propiedades",
        "Salzillo_Obras_Contratos", "Salzillo_Lagunas", "Salzillo_Hemeroteca_Cruce",
        "Salzillo_Biografias_Entorno", "Salzillo_Obras_Catalogo", "Salzillo_Libro_Capitulos",
        "Salzillo_Libro_Permisos", "Salzillo_Libro_Marketing", "RAG_Consultas",
    ]
    meta = _sheets_exec(svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    sheets_raw = meta.get("sheets", []) if isinstance(meta, dict) else []
    existentes = {
        str(s["properties"]["title"])
        for s in sheets_raw
        if isinstance(s, dict) and isinstance(s.get("properties"), dict) and s["properties"].get("title")
    }
    snapshot: dict[str, Any] = {"fecha_es": ahora_es.strftime("%d/%m/%Y %H:%M"), "tabs": {}}
    guardadas = 0
    # Primero las pestañas conocidas y después cualquier pestaña nueva del Sheet (antes se omitían)
    orden = [tb for tb in tabs if tb in existentes] + sorted(tb for tb in existentes if tb not in tabs)
    for tb in orden:
        try:
            snapshot["tabs"][tb] = _leer_rango(f"'{tb}'!A1:AZ")
            guardadas += 1
        except Exception as e:
            print(f"   [auditor_sistema backup] '{tb}' omitida: {type(e).__name__}: {str(e)[:60]}")
    out_p = os.path.join(ROOT, "backup_sheets_snapshot.json.gz")
    with gzip.open(out_p, "wt", encoding="utf-8") as gz:
        json.dump(snapshot, gz, ensure_ascii=False)
    return f"Snapshot {os.path.getsize(out_p) // 1024} KB ({guardadas} pestañas)"


def _llamar_ia_json_texto(prompt: str, claves_requeridas: tuple[str, ...] = ()) -> dict[str, Any] | None:
    res = ia_comite.analizar_texto_multimotor(
        prompt, inicio=time.time(), max_seg=90, max_tokens=1600,
        tarea="auditar", nivel_razonamiento="LOW", claves_requeridas=claves_requeridas,
    )
    return res if isinstance(res, dict) else None


def _radar_esta_en_cadencia_semanal(ahora_es: datetime) -> bool:
    if FORZAR_RADAR:
        return True
    rows = _leer_rango(f"'{TAB_RADAR}'!A2:A")
    if not rows or not rows[-1]:
        return True
    try:
        dt_ult = datetime.strptime(str(rows[-1][0] or "").strip()[:16], "%d/%m/%Y %H:%M").replace(tzinfo=TZ_ES)
        return (ahora_es - dt_ult) >= timedelta(days=7)
    except Exception:
        return True


def _sondear_meta_graph_api() -> dict[str, Any]:
    svc = _get_sheets_svc()
    ver_negociada = meta_api.resolver_version_meta(sheets_svc=svc, sheet_id=SHEET_ID, forzar_probe=True)
    versiones_repo: set[str] = set()
    for fn in ("auditor_ig.py", "auditor_facebook_v2.py", "comment_bot.py", "story_curator.py", "facebook_mirror.py", "fb_publicador_aprobado.py"):
        fp = os.path.join(ROOT, fn)
        if os.path.isfile(fp):
            with open(fp, "r", encoding="utf-8") as fh:
                for m in re.findall(r"graph\.facebook\.com/(v\d+\.\d+)", fh.read()):
                    versiones_repo.add(m)
    snippets: list[str] = []
    if DDGS is not None:
        try:
            for it in list(DDGS().text("Meta Graph API Instagram latest version changelog 2026", max_results=3) or []):
                if isinstance(it, dict):
                    snippets.append(f"{it.get('title', '')}: {str(it.get('body', ''))[:150]}")
        except Exception as e:
            print(f"   [auditor_sistema L793] {type(e).__name__}: {str(e)[:60]}")
    return {"version_config_sistema": ver_negociada, "versiones_detectadas_py": sorted(versiones_repo), "changelog_web": snippets}


def _sondear_pypi_clave() -> dict[str, str]:
    paquetes = [
        "google-genai", "groq", "opencv-python-headless", "mediapipe", "onnxruntime",
        "pymupdf", "curl-cffi", "edge-tts", "yt-dlp", "scenedetect",
        "typst", "segno", "rapidfuzz", "faster-whisper", "fastembed", "sqlite-vec", "deskew",
    ]
    versiones: dict[str, str] = {}
    for pkg in paquetes:
        try:
            r = _HTTP.get(f"https://pypi.org/pypi/{pkg}/json", timeout=6)
            if r.status_code == 200:
                info = r.json().get("info") if isinstance(r.json(), dict) else {}
                versiones[pkg] = str((info or {}).get("version") or "")
        except Exception as e:
            print(f"   [auditor_sistema L811] {type(e).__name__}: {str(e)[:60]}")
    versiones["torch"] = "PINNED_MAX_2.14 (regla salzillo.yml/Kraken)"
    return versiones


def _sondear_remotion() -> dict[str, str]:
    local_ver, npm_latest = "", ""
    pkg_p = os.path.join(ROOT, "remotion_tv", "package.json")
    if os.path.isfile(pkg_p):
        try:
            with open(pkg_p, "r", encoding="utf-8") as fp:
                raw_pkg = json.load(fp)
            deps = raw_pkg.get("dependencies") if isinstance(raw_pkg, dict) else {}
            if isinstance(deps, dict):
                local_ver = str(deps.get("remotion") or deps.get("@remotion/renderer") or "")
        except Exception as e:
            print(f"   [auditor_sistema L827] {type(e).__name__}: {str(e)[:60]}")
    try:
        r = _HTTP.get("https://registry.npmjs.org/remotion/latest", timeout=6)
        if r.status_code == 200:
            data_npm = r.json()
            if isinstance(data_npm, dict):
                npm_latest = str(data_npm.get("version") or "")
    except Exception as e:
        print(f"   [auditor_sistema L835] {type(e).__name__}: {str(e)[:60]}")
    return {"local": local_ver or "desconocida", "npm_latest": npm_latest or "desconocida"}


def _sondear_modelos_ia_novedades() -> dict[str, Any]:
    return {
        "activos_env": ia_comite.resumen_proveedores_activos(),
        "gemini": ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False)[:5],
        "groq": ia_comite.descubrir_modelos_groq(es_vision=False)[:4],
        "nvidia": ia_comite.descubrir_modelos_nvidia(tarea="programar")[:4] if hasattr(ia_comite, "descubrir_modelos_nvidia") else [],
        "openrouter": ia_comite.descubrir_modelos_openrouter_gratis(es_vision=False)[:4],
        "z_ai_free": ["glm-4.7-flash", "glm-4.6v-flash (vision)"],
    }


def _recopilar_repos_ya_evaluados() -> set[str]:
    vistos: set[str] = set()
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
    archivos_reales_set = set(_listar_archivos_reales_repo())

    prompt = f"""Arquitecto I+D evaluando el RADAR TECNOLÓGICO SEMANAL.
REGLAS ESTRICTAS:
1) NUNCA subas `torch` > 2.14 en `salzillo.yml`.
2) NUNCA toques defaults de `historias.yml`.
3) NUNCA edites `requirements.txt` a mano.
4) NUNCA bajes versiones de acciones GitHub.
5) Solo propón archivos que existan en el repo y máx 2 propuestas de alto impacto (sin tarjeta / 100% gratis).
Meta: {json.dumps(meta_info, ensure_ascii=False)}
PyPI: {json.dumps(pypi_info, ensure_ascii=False)}
IA: {json.dumps(ia_info, ensure_ascii=False)}
Remotion: {json.dumps(rem_info, ensure_ascii=False)}
SOLO JSON: {{"resumen_radar":"máx 260 car.","propuestas":[{{"tipo":"RADAR_TECH","titulo":"...","que_falla":"...","causa_raiz":"...","que_hara":"...","riesgo":"BAJO","garantias":"...","archivos":["herramientas_lab.py"]}}]}}"""

    res = _llamar_ia_json_texto(prompt, claves_requeridas=("resumen_radar",)) or {}
    resumen_radar = str(res.get("resumen_radar") or "Stack vigente sin alertas críticas.").strip()[:260]
    gh_res = radar_github_ia.sondear_repos_github_y_evaluar(GITHUB_TOKEN, _recopilar_repos_ya_evaluados(), ahora_es)
    gh_dict = gh_res if isinstance(gh_res, dict) else {}
    gh_str = f" | GitHub ({str(gh_dict.get('area') or 'GitHub')[:28]}): {gh_dict.get('resumen', '')}"

    _sheets_exec(svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID, range=f"'{TAB_RADAR}'!A:F", valueInputOption="RAW",
        body={"values": [[
            ahora_es.strftime("%d/%m/%Y %H:%M"),
            f"Config={meta_info['version_config_sistema']} | Py={','.join(meta_info.get('versiones_detectadas_py') or ['-'])}",
            json.dumps(pypi_info, ensure_ascii=False)[:350],
            json.dumps(ia_info, ensure_ascii=False)[:350],
            f"local={rem_info['local']} | latest={rem_info['npm_latest']}",
            (resumen_radar + gh_str)[:650],
        ]]},
    ))

    raw_props = res.get("propuestas")
    props: list[dict[str, Any]] = []
    for p in (raw_props if isinstance(raw_props, list) else [])[:2]:
        if isinstance(p, dict):
            ok_p, mot = _validar_propuesta_grounded(p, archivos_reales_set, "")
            if ok_p:
                props.append(p)
            else:
                print(f"   [Auditor Radar] Descartada propuesta alucinada ({mot}): {str(p.get('titulo') or '')[:60]}")
    if props:
        registrar_propuestas_en_sheet(props, "RADAR_TECNOLOGICO", ahora_es)

    raw_gh_props = gh_dict.get("propuestas")
    gh_props: list[dict[str, Any]] = []
    for p in raw_gh_props if isinstance(raw_gh_props, list) else []:
        if isinstance(p, dict):
            ok_g, mot_g = _validar_propuesta_grounded(p, archivos_reales_set, "")
            if ok_g:
                gh_props.append(p)
            else:
                print(f"   [Auditor GitHub] Descartada propuesta no aplicable ({mot_g}): {str(p.get('titulo') or '')[:60]}")
    if gh_props:
        registrar_propuestas_en_sheet(gh_props, "RADAR_GITHUB", ahora_es)
        _avisar_seguro(
            "🔭 Radar GitHub I+D encontró nueva herramienta",
            "\n".join(f"- {p.get('titulo')}: {str(p.get('que_falla', ''))[:180]}" for p in gh_props),
        )
    return f"Ejecutado ({resumen_radar[:75]} | GH={len(gh_props)})"


def generar_diagnostico_ia(
    wf_fallos: list[dict[str, Any]],
    alertas_colas: list[str],
    salud_ias: str,
) -> dict[str, Any]:
    if not wf_fallos and not alertas_colas:
        return {"estado": "OK", "resumen": "Todo el ecosistema opera con normalidad.", "detalle_issue": "", "propuestas": []}

    archivos_reales = _listar_archivos_reales_repo()
    archivos_reales_set = set(archivos_reales)
    contratos_txt = _construir_resumen_contratos_reales()

    wf_ctx = []
    for f in wf_fallos:
        fc = dict(f)
        p_raw = str(f.get("path") or "").lstrip("/")
        ap = os.path.join(ROOT, p_raw) if p_raw else ""
        if ap and os.path.isfile(ap):
            with open(ap, "r", encoding="utf-8") as fh:
                fc["yml_cabecera_real"] = "\n".join(fh.read().splitlines()[:45])
        wf_ctx.append(fc)

    evidencia_base_low = (
        json.dumps(wf_ctx, ensure_ascii=False) + "\n" + json.dumps(alertas_colas, ensure_ascii=False)
    ).lower()

    prompt = f"""Arquitecto Jefe auditando nuestro ecosistema EN MODO FUENTE CERRADA ESTRICTA.
Archivos reales existentes en disco: {json.dumps(archivos_reales, ensure_ascii=False)}
Esquemas y contratos REALES de Google Sheets (`ecosistema_contratos.py`):
{contratos_txt}
Workflows fallidos (36h): {json.dumps(wf_ctx, ensure_ascii=False)[:5200]}
Alertas TÉCNICAS reales: {json.dumps(alertas_colas, ensure_ascii=False)}
Salud IAs: {salud_ias}

REGLAS INQUEBRANTABLES (ZERO ALUCINACIONES):
1. NO inventes archivos, funciones, diccionarios ni columnas que no estén en la lista o contratos de arriba.
2. Si no hay un error de código demostrado en los logs, devuelve `propuestas_estructuradas: []`.
3. Toda propuesta debe incluir `evidencia_literal` copiada literalmente de `Workflows fallidos` o `Alertas TÉCNICAS reales`.
4. NUNCA culpes a deprecación de Node.js 20 ni warnings de onnxruntime/punycode. NUNCA bajes versiones ni edites requirements.txt.

SOLO JSON: {{"estado":"ALERTA|CRITICO","titulo_corto":"...","resumen_1_linea":"...","explicacion_detallada_markdown":"...","propuestas_estructuradas":[{{"tipo":"CORRECCION_BUG","titulo":"...","evidencia_literal":"fragmento exacto del log/alerta","que_falla":"...","causa_raiz":"...","que_hara":"...","riesgo":"BAJO","garantias":"...","archivos":["..."]}}]}}"""

    res = _llamar_ia_json_texto(prompt, claves_requeridas=("estado", "resumen_1_linea"))
    if res and res.get("resumen_1_linea"):
        props_limpias: list[dict[str, Any]] = []
        raw_props = res.get("propuestas_estructuradas")
        for p in raw_props if isinstance(raw_props, list) else []:
            if not isinstance(p, dict):
                continue
            ok_p, mot = _validar_propuesta_grounded(p, archivos_reales_set, evidencia_base_low)
            if ok_p:
                props_limpias.append(p)
            else:
                print(f"   [Auditor Anti-Alucinación] Rechazada propuesta ({mot}): {str(p.get('titulo') or '')[:70]}")

        detalle_md = str(res.get("explicacion_detallada_markdown") or "")
        fantasmas_issue = _archivos_mencionados_existen(detalle_md, archivos_reales_set | {"Code.gs", "Index.html"})
        if fantasmas_issue:
            print(f"   [Auditor Anti-Alucinación] Issue IA descartado por citar archivos inexistentes: {fantasmas_issue}")
            partes_f = [f"Workflow {f['nombre']} ({f['conclusion']}): {str(f['extracto'])[:240]}" for f in wf_fallos] + alertas_colas
            return {
                "estado": "CRITICO" if wf_fallos else "ALERTA",
                "resumen": " | ".join(partes_f)[:320],
                "detalle_issue": "### Evidencia literal verificada\n\n" + "\n\n".join(f"- {p}" for p in partes_f),
                "propuestas": props_limpias,
            }

        return {
            "estado": str(res.get("estado") or "ALERTA").upper(),
            "resumen": str(res.get("resumen_1_linea") or "")[:320],
            "detalle_issue": f"## {res.get('titulo_corto', 'Incidencia')}\n\n{detalle_md}",
            "propuestas": props_limpias,
        }

    partes = [f"Workflow {f['nombre']} ({f['conclusion']}): {str(f['extracto'])[:200]}" for f in wf_fallos] + alertas_colas
    return {
        "estado": "CRITICO" if wf_fallos else "ALERTA",
        "resumen": " | ".join(partes)[:320],
        "detalle_issue": "### Fallos detectados\n\n" + "\n\n".join(f"- {p}" for p in partes),
        "propuestas": [],
    }


def registrar_propuestas_en_sheet(propuestas: list[dict[str, Any]], origen: str, ahora_es: datetime) -> None:
    if not propuestas:
        return
    svc = _get_sheets_svc()
    activos_tit = {
        str(r[4]).strip().lower()
        for r in _leer_rango(f"'{TAB_PROPUESTAS}'!A2:L")
        if len(r) >= 12 and str(r[11]).strip().upper() in ("PROPUESTA", "CREANDO_PR", "PR_ABIERTO", "PROBANDO", "REVISION_MANUAL")
    }
    nuevas: list[list[str]] = []
    fecha_str = ahora_es.strftime("%d/%m/%Y %H:%M")
    for idx, p in enumerate(propuestas):
        tit = _sanear_secretos(str(p.get("titulo") or "")).strip()[:95]
        if not tit or tit.lower() in activos_tit or _es_propuesta_ruido_o_prohibida(p):
            continue
        activos_tit.add(tit.lower())
        archs_list = _normalizar_lista_archivos(p.get("archivos"))
        es_prot = bool(archs_list and any(a in ARCHIVOS_PROHIBIDOS_LEGADO or a == "modos_lab.py" for a in archs_list))
        estado_ini = "REVISION_MANUAL" if es_prot else "PROPUESTA"
        nuevas.append([
            f"PROP_{int(time.time())}_{idx}", fecha_str, origen,
            str(p.get("tipo") or "CORRECCION_BUG").upper(), tit,
            _sanear_secretos(p.get("que_falla") or "")[:650],
            _sanear_secretos(p.get("causa_raiz") or "")[:450],
            _sanear_secretos(p.get("que_hara") or "")[:650],
            str(p.get("riesgo") or "BAJO").upper(),
            str(p.get("garantias") or "Validado en rama lab/* con tests_sistema.py")[:400],
            ", ".join(archs_list)[:220], estado_ini, "", "", "", "",
        ])
    if nuevas:
        _sheets_exec(svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!A:P", valueInputOption="RAW", body={"values": nuevas}))


def intentar_auto_reparacion_en_legado(ahora_es: datetime, wf_fallos: list[dict[str, Any]]) -> str:
    if not GITHUB_TOKEN:
        return "Sin GITHUB_TOKEN para auto-reparación"
    svc = _get_sheets_svc()
    if any("deprecated" in str(f.get("extracto") or "").lower() or "2635" in str(f.get("extracto") or "") for f in wf_fallos):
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
            except Exception as e:
                print(f"   [auditor_sistema L1072] {type(e).__name__}: {str(e)[:60]}")

    archivos_reales_set = set(_listar_archivos_reales_repo())
    candidata = ""
    for r in reversed(rows_p):
        est = str(r[11] if len(r) > 11 else "").strip().upper()
        tipo = str(r[3] if len(r) > 3 else "").strip().upper()
        riesgo = str(r[8] if len(r) > 8 else "").strip().upper()
        origen = str(r[2] if len(r) > 2 else "").strip().upper()
        archs = _normalizar_lista_archivos(r[10] if len(r) > 10 else "")
        if (
            est == "PROPUESTA" and riesgo == "BAJO"
            and tipo in ("CORRECCION_BUG", "RADAR_TECH", "RADAR_GITHUB")
            and origen in ("AUDITOR_SISTEMA", "RADAR_TECNOLOGICO", "WATCHDOG_AUTO")
            and archs
            and all(a in archivos_reales_set for a in archs)
            and "requirements.txt" not in archs
            and "modos_lab.py" not in archs
            and not any(a in ARCHIVOS_PROHIBIDOS_LEGADO for a in archs)
        ):
            candidata = str(r[0]).strip()
            break
    if not candidata:
        return "Sin parches BAJO riesgo verificados elegibles"

    try:
        r_disp = _HTTP.post(
            f"https://api.github.com/repos/{GITHUB_REPO}/actions/workflows/lab_modos.yml/dispatches",
            headers=_gh_headers(),
            json={"ref": "main", "inputs": {"accion": "auto_reparar_seguro", "id_propuesta": candidata}},
            allow_redirects=False,
            timeout=15,
        )
        return f"Disparada auto-reparación segura para {candidata}" if r_disp.status_code in (200, 204) else f"Aviso dispatch HTTP {r_disp.status_code}"
    except Exception as e:
        return f"Aviso dispatch: {_sanear_secretos(e)[:90]}"


def gestionar_issue_github(estado: str, resumen: str, cuerpo_md: str) -> None:
    if not GITHUB_TOKEN or estado == "OK" or not cuerpo_md:
        return
    try:
        r = _HTTP.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/issues",
            params={"state": "open", "per_page": 15},
            headers=_gh_headers(),
            allow_redirects=False,
            timeout=15,
        )
        if r.status_code == 200:
            issues = r.json()
            if isinstance(issues, list):
                for iss in issues:
                    if isinstance(iss, dict) and "[AUDITOR]" in str(iss.get("title", "")) and resumen[:35] in str(iss.get("body", "")):
                        return
        rp = _HTTP.post(
            f"https://api.github.com/repos/{GITHUB_REPO}/issues",
            headers=_gh_headers(),
            json={"title": f"[AUDITOR] {resumen[:72]}", "body": _sanear_secretos(cuerpo_md) + "\n\n---\n*Generado por `auditor_sistema.py` v4.1 (grounded).*"},
            allow_redirects=False,
            timeout=15,
        )
        if rp.status_code not in (200, 201):
            print(f"   [Aviso Issue GitHub] HTTP {rp.status_code}")
    except Exception as e:
        print(f"   [Aviso Issue GitHub] {_sanear_secretos(e)[:100]}")


def main() -> None:
    t0 = time.time()
    ahora_utc = datetime.now(timezone.utc)
    ahora_es = ahora_utc.astimezone(TZ_ES)
    print("==========================================================")
    print("  AUDITOR GLOBAL DEL ECOSISTEMA v4.1 (GROUNDED ANTI-ALUCINACION)")
    print("==========================================================")

    svc = _get_sheets_svc()
    asegurar_hojas_auditor()
    wf_res = auditar_workflows_github(ahora_utc)
    fallos_list = wf_res["fallos"] if isinstance(wf_res.get("fallos"), list) else []
    alertas_tecnicas, notas_editoriales = auditar_hojas_y_colas_detallado(ahora_es)
    salud_ias = auditar_proveedores_ia()
    backup_res = ejecutar_backup_sheet_7d()
    snap_res = exportar_backup_json_local(ahora_es)
    radar_res = ejecutar_radar_tecnologico_semanal(ahora_es)

    # SOLO fallos técnicos y alertas técnicas entran al diagnóstico IA / Issues / Propuestas
    diag = generar_diagnostico_ia(fallos_list, alertas_tecnicas, salud_ias)
    wf_txt = ", ".join(f"{f['nombre']} ({f['conclusion']})" for f in fallos_list) or "Ninguno (Todos OK)"
    colas_txt = " | ".join(alertas_tecnicas + notas_editoriales) or "Sin incidencias"

    props_diag = diag.get("propuestas")
    if isinstance(props_diag, list) and props_diag:
        registrar_propuestas_en_sheet(props_diag, "AUDITOR_SISTEMA", ahora_es)
    auto_rep_res = intentar_auto_reparacion_en_legado(ahora_es, fallos_list)

    _sheets_exec(svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID, range=f"'{TAB_AUDITOR}'!A:G", valueInputOption="RAW",
        body={"values": [[
            ahora_es.strftime("%d/%m/%Y %H:%M"), str(diag["estado"]), wf_txt, colas_txt,
            salud_ias, f"{backup_res} | {snap_res}",
            f"{diag['resumen']} | Radar: {radar_res} | AutoRep: {auto_rep_res}",
        ]]},
    ))

    if diag["estado"] != "OK":
        gestionar_issue_github(str(diag["estado"]), str(diag["resumen"]), str(diag["detalle_issue"]))
        if diag["estado"] == "CRITICO":
            _avisar_seguro(f"🚨 Auditor Global: [{diag['estado']}]", f"WF: {wf_txt}\n{diag['resumen']}")

    print(
        f"-> Estado: [{diag['estado']}] | WF: {wf_txt} | Tech: {len(alertas_tecnicas)} "
        f"| Editorial: {len(notas_editoriales)} | Backup: {snap_res} | Tiempo: {int(time.time() - t0)}s"
    )


if __name__ == "__main__":
    main()