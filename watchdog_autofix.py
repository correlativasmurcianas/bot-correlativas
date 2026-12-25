import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import ia_comite
import notificador
import requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)


def _parse_int_positivo(raw: object, defecto: int = 1) -> int:
    try:
        return max(1, int(str(raw or "").strip() or defecto))
    except ValueError:
        return defecto


RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
GITHUB_TOKEN = (
    os.environ.get("GITHUB_PAT")
    or os.environ.get("GH_PAT")
    or os.environ.get("GITHUB_TOKEN")
    or ""
).strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "correlativasmurcianas/bot-correlativas").strip()

FAILED_RUN_ID = os.environ.get("FAILED_RUN_ID", "").strip()
FAILED_WF_NAME = os.environ.get("FAILED_WF_NAME", "").strip()
FAILED_HEAD_BRANCH = os.environ.get("FAILED_HEAD_BRANCH", "main").strip()
FAILED_RUN_ATTEMPT = _parse_int_positivo(os.environ.get("FAILED_RUN_ATTEMPT", "1"), 1)

TAB_PROPUESTAS = "Propuestas_Mejora"
ROOT = os.path.dirname(os.path.abspath(__file__))

ARCHIVOS_PROHIBIDOS = {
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

PATRONES_TRANSITORIOS = re.compile(
    r"(429|HTTP 50[0234]|500 Internal Server Error|502 Bad Gateway|503 Service Unavailable|"
    r"504 Gateway|DEADLINE_EXCEEDED|timed out|ReadTimeout|socket\.timeout|ConnectionError|"
    r"ConnectionResetError|ECONNRESET|RemoteDisconnected|RemoteProtocolError|SSLError|"
    r"ServerError|Temporary failure in name resolution|RESOURCE_EXHAUSTED|UNAVAILABLE|"
    r"TLS connect error|rate limit exceeded|Could not resolve host)",
    re.I,
)

_PATRON_RUIDO_LOG = re.compile(
    r"(Node\.js 20 is deprecated|The following actions target Node\.js 20|"
    r"GetPciBusId|Skipping pci_bus_id|DEP0040|punycode|"
    r"Post job cleanup|Stop and remove container|Cleaning up orphan processes|"
    r"Evaluate and set container options|##\[group\]Clean)",
    re.I,
)

_PATRON_LOG_ERROR = re.compile(
    r"(Traceback|Error:|Exception:|ModuleNotFoundError|NameError|SyntaxError|"
    r"TypeError|KeyError|AttributeError|ImportError|IndentationError|ZeroDivisionError|"
    r"AssertionError|ResolutionImpossible|No matching distribution|F821|F823|"
    r"syntax-check|actionlint|E: |Err:|HTTP [45]\d\d|FAILED|GLIBC_|"
    r"Process completed with exit code|exit code|Indica una consulta|❌|⛔)",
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


def _sanear_secretos(texto: object) -> str:
    s = str(texto or "")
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


def _gh_headers() -> dict[str, str]:
    h = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        h["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return h


def _sheets_exec(req):
    for intento in range(3):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 2:
                time.sleep(5 * (intento + 1))
                continue
            raise
        except (requests.exceptions.RequestException, TimeoutError, OSError):
            if intento < 2:
                time.sleep(4 * (intento + 1))
                continue
            raise


def _sheets_client():
    if not SA_KEY_RAW or not SHEET_ID:
        return None
    sa = json.loads(SA_KEY_RAW)
    creds = service_account.Credentials.from_service_account_info(
        sa, scopes=["https://www.googleapis.com/auth/spreadsheets"]
    )
    return build("sheets", "v4", credentials=creds)


def _norm_rel(ruta: str) -> str:
    return re.sub(r"^(?:\./)+", "", str(ruta or "").strip().replace("\\", "/"))


def _es_workflow_interno_ignorable(wf_name: str, wf_path: str) -> bool:
    n = str(wf_name or "").lower()
    p = _norm_rel(wf_path).lower()
    if p.endswith(("lab_modos.yml", "watchdog.yml")):
        return True
    return any(t in n for t in ("watchdog", "laboratorio de modos", "lab modos", "lab_modos"))


def _obtener_run_objetivo() -> dict | None:
    if FAILED_RUN_ID:
        r = _HTTP.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/actions/runs/{FAILED_RUN_ID}",
            headers=_gh_headers(),
            timeout=15,
        )
        return r.json() if r.status_code == 200 else None

    r = _HTTP.get(
        f"https://api.github.com/repos/{GITHUB_REPO}/actions/runs",
        params={"status": "failure", "per_page": 10},
        headers=_gh_headers(),
        timeout=15,
    )
    if r.status_code == 200:
        for run in r.json().get("workflow_runs", []):
            if _es_workflow_interno_ignorable(run.get("name", ""), run.get("path", "")):
                continue
            return run
    return None


def _descargar_log_fallido(run_id: int) -> tuple[str, str, str]:
    rj = _HTTP.get(
        f"https://api.github.com/repos/{GITHUB_REPO}/actions/runs/{run_id}/jobs",
        headers=_gh_headers(),
        timeout=15,
    )
    if rj.status_code != 200:
        return "", "", f"(jobs HTTP {rj.status_code})"
    jobs = rj.json().get("jobs", [])
    fallidos = [j for j in jobs if j.get("conclusion") in ("failure", "timed_out")]
    if not fallidos:
        return "", "", "(sin job fallido)"
    job = fallidos[0]
    pasos = [s.get("name", "") for s in job.get("steps", []) if s.get("conclusion") == "failure"]
    paso_txt = ", ".join(pasos) or "desconocido"

    rl = _HTTP.get(
        f"https://api.github.com/repos/{GITHUB_REPO}/actions/jobs/{job['id']}/logs",
        headers=_gh_headers(),
        allow_redirects=True,
        timeout=25,
    )
    if rl.status_code != 200:
        return job.get("name", ""), paso_txt, f"Paso fallido: {paso_txt}"

    lineas_crudas = rl.text.splitlines()
    lineas = [lin for lin in lineas_crudas if lin.strip() and not _PATRON_RUIDO_LOG.search(lin)]
    if not lineas:
        lineas = lineas_crudas
    indices: set[int] = set()
    for i, lin in enumerate(lineas):
        if _PATRON_LOG_ERROR.search(lin):
            indices.add(i)
            if "exit code" in lin.lower() or "process completed" in lin.lower():
                for j in range(max(0, i - 3), i):
                    indices.add(j)
    sel = [lineas[i] for i in sorted(indices)] if indices else lineas[-40:]
    return job.get("name", ""), paso_txt, _sanear_secretos("\n".join(sel[-35:])[-3500:])


def _extraer_contexto_codigo_traceback(extracto: str) -> str:
    """Extrae las líneas reales de código alrededor del error citado en el Traceback."""
    matches = re.findall(r'File "([^"]+\.py)", line (\d+)', extracto)
    if not matches:
        return ""
    root_real = os.path.realpath(ROOT)
    bloques: list[str] = []
    vistos: set[str] = set()
    for archivo_match, linea_str in matches[-2:]:
        linea_num = int(linea_str)
        nombre_base = os.path.basename(archivo_match)
        rel_posibles = [
            _norm_rel(archivo_match.lstrip("/")),
            nombre_base,
            os.path.join("modos_lab_plugins", nombre_base),
        ]
        ruta_real = None
        for cand in rel_posibles:
            p_abs = os.path.realpath(os.path.join(ROOT, cand))
            if p_abs.startswith(root_real + os.sep) and os.path.isfile(p_abs):
                ruta_real = p_abs
                break
        if not ruta_real or ruta_real in vistos:
            continue
        vistos.add(ruta_real)
        try:
            with open(ruta_real, "r", encoding="utf-8", errors="ignore") as fh:
                lineas_arch = fh.read().splitlines()
            ini = max(0, linea_num - 25)
            fin = min(len(lineas_arch), linea_num + 25)
            contexto = _sanear_secretos(
                "\n".join(f"{i + 1:4d}: {lineas_arch[i]}" for i in range(ini, fin))
            )
            rel_mostrada = os.path.relpath(ruta_real, ROOT).replace("\\", "/")
            bloques.append(f"--- CÓDIGO REAL EN {rel_mostrada} (Líneas {ini + 1}-{fin}) ---\n{contexto}")
        except Exception:
            pass
    return "\n\n".join(bloques)


def _listar_archivos_repo() -> list[str]:
    plugins_dir = os.path.join(ROOT, "modos_lab_plugins")
    wf_dir = os.path.join(ROOT, ".github", "workflows")
    rem_src = os.path.join(ROOT, "remotion_tv", "src")
    return sorted(
        [f for f in os.listdir(ROOT) if f.endswith(".py")]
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
        + (
            [f"remotion_tv/src/{f}" for f in os.listdir(rem_src) if f.endswith((".ts", ".tsx"))]
            if os.path.isdir(rem_src)
            else []
        )
    )


def main() -> None:
    run = _obtener_run_objetivo()
    if not run:
        print("No se encontró ningún workflow fallido que revisar.")
        return

    run_id = run["id"]
    wf_name = FAILED_WF_NAME or str(run.get("name") or "Workflow")
    wf_path = _norm_rel(str(run.get("path") or ""))
    branch = FAILED_HEAD_BRANCH or str(run.get("head_branch") or "main")
    attempt = max(FAILED_RUN_ATTEMPT, int(run.get("run_attempt") or 1))

    print(f"=== WATCHDOG: {wf_name} (run={run_id}, rama={branch}, intento={attempt}) ===")

    if branch.startswith(("lab/", "autofix/")):
        print("Rama experimental; ignorado para evitar bucles.")
        return

    if _es_workflow_interno_ignorable(wf_name, wf_path):
        print(f"Workflow interno protegido ({wf_name} / {wf_path}); no se re-dispara propuesta para evitar bucles.")
        return

    job_name, paso_txt, extracto = _descargar_log_fallido(run_id)
    print(f"Job: {job_name} | Paso: {paso_txt}")

    if _PATRON_ERROR_INPUT_HUMANO.search(extracto):
        print("-> Fallo por input manual vacío (no es un bug de código); omitiendo propuesta.")
        return

    if attempt == 1 and PATRONES_TRANSITORIOS.search(extracto) and "packages.microsoft.com" not in extracto:
        try:
            r_re = _HTTP.post(
                f"https://api.github.com/repos/{GITHUB_REPO}/actions/runs/{run_id}/rerun-failed-jobs",
                headers=_gh_headers(),
                timeout=15,
            )
            if r_re.status_code in (200, 201):
                print(f"-> Fallo transitorio detectado. Reintento lanzado (HTTP {r_re.status_code}).")
                return
            print(f"   [Aviso rerun-failed-jobs] HTTP {r_re.status_code}; continuando con diagnóstico.")
        except Exception as e_re:
            print(f"   [Aviso rerun-failed-jobs] {str(e_re)[:100]}; continuando con diagnóstico.")

    archivos_repo = _listar_archivos_repo()
    archivos_set = set(archivos_repo)
    contexto_codigo = _extraer_contexto_codigo_traceback(extracto)
    bloque_codigo = f"\n\n{contexto_codigo}\n" if contexto_codigo else ""

    prompt = f"""Analiza este fallo REAL de GitHub Actions y propón el arreglo mínimo exacto.
Workflow fallido: {wf_name} ({wf_path})
Paso fallido: {paso_txt}
Archivos reales del repo: {json.dumps(archivos_repo)}

Extracto del log del fallo:
\"\"\"
{extracto}
\"\"\"{bloque_codigo}

REGLAS ESTRICTAS:
- NUNCA atribuyas el fallo a advertencias de deprecación de Node.js 20 ni a avisos de onnxruntime/punycode.
- NUNCA propongas bajar versiones de acciones GitHub (ej. @v7 -> @v5) ni editar requirements.txt a mano (eso lo gestiona Dependabot).

DEVUELVE SOLO JSON:
{{
  "titulo": "Fix {wf_name}: motivo breve (máx 70 car.)",
  "que_falla": "Resumen claro del error (máx 300 car.)",
  "causa_raiz": "Causa técnica exacta basada en el código real (máx 300 car.)",
  "que_hara": "Cambio concreto que se aplicará en el archivo (máx 400 car.)",
  "riesgo": "BAJO" | "MEDIO" | "ALTO",
  "archivos": ["{wf_path or 'archivo.py'}"]
}}"""

    diag = ia_comite.analizar_texto_multimotor(prompt, inicio=time.time(), max_seg=90) or {
        "titulo": f"Fix {wf_name}: fallo en {paso_txt}"[:70],
        "que_falla": f"{wf_name} falló en '{paso_txt}': {extracto[:220]}",
        "causa_raiz": extracto[:280],
        "que_hara": f"Corregir el paso '{paso_txt}' en {wf_path or wf_name}.",
        "riesgo": "BAJO",
        "archivos": [wf_path] if wf_path else [],
    }

    diag_txt = json.dumps(diag, ensure_ascii=False).lower()
    if "node.js 20" in diag_txt or "deprecación de node" in diag_txt or "deprecacion de node" in diag_txt:
        print("-> Diagnóstico descartado por culpar a advertencia cosmética de Node.js 20.")
        _avisar_seguro(
            f"⚠️ Watchdog: fallo real por revisar en {wf_name}",
            f"Paso: {paso_txt}\nExtracto:\n{extracto[:300]}",
        )
        return

    archs = [
        a_n
        for a_n in (_norm_rel(str(a)) for a in (diag.get("archivos") or []))
        if a_n in archivos_set
    ]
    if not archs and wf_path in archivos_set:
        archs = [wf_path]

    svc = _sheets_client()
    if not svc:
        print("Sin acceso a Sheets; diagnóstico:", _sanear_secretos(json.dumps(diag, ensure_ascii=False)))
        return

    rows = _sheets_exec(
        svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!A2:L"
        )
    ).get("values", [])

    activos_tit: set[str] = set()
    activos_arch: set[str] = set()
    for r in rows:
        est = str(r[11] if len(r) > 11 else "").strip().upper()
        if est in ("PROPUESTA", "CREANDO_PR", "PR_ABIERTO", "PROBANDO", "REVISION_MANUAL"):
            if len(r) > 4 and r[4]:
                activos_tit.add(str(r[4]).strip().lower())
            if len(r) > 10 and r[10]:
                for a in str(r[10]).split(","):
                    a_n = _norm_rel(a)
                    if a_n:
                        activos_arch.add(a_n)

    tit = _sanear_secretos(str(diag.get("titulo") or f"Fix {wf_name}"))[:75]
    if tit.lower() in activos_tit or (archs and all(a in activos_arch for a in archs)):
        print(f"Propuesta equivalente ya activa en '{TAB_PROPUESTAS}': {tit}")
        return

    pid = f"WD_{run_id}"
    ahora_es = datetime.now(timezone.utc).astimezone(TZ_ES).strftime("%d/%m/%Y %H:%M")
    riesgo = str(diag.get("riesgo") or "BAJO").upper()
    if riesgo not in ("BAJO", "MEDIO", "ALTO"):
        riesgo = "MEDIO"

    es_protegido = not archs or "requirements.txt" in archs or any(a in ARCHIVOS_PROHIBIDOS for a in archs)
    estado_inicial = "REVISION_MANUAL" if es_protegido else "PROPUESTA"

    que_falla_s = _sanear_secretos(diag.get("que_falla") or "")[:600]
    causa_s = _sanear_secretos(diag.get("causa_raiz") or "")[:400]
    que_hara_s = _sanear_secretos(diag.get("que_hara") or "")[:600]

    _sheets_exec(
        svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_PROPUESTAS}'!A:P",
            valueInputOption="RAW",
            body={
                "values": [[
                    pid, ahora_es, "WATCHDOG_AUTO", "CORRECCION_BUG", tit,
                    que_falla_s, causa_s, que_hara_s, riesgo,
                    "Validado en rama lab/* con Ruff (E9,F63,F7,F82,F823) + Actionlint + tests_sistema.py",
                    ", ".join(archs)[:220], estado_inicial, "", "", "", "",
                ]]
            },
        )
    )
    print(f"✓ Propuesta '{pid}' registrada en '{TAB_PROPUESTAS}' (estado: {estado_inicial}).")

    if es_protegido:
        _avisar_seguro(
            f"⚠️ Watchdog: fallo en archivo protegido ({wf_name})",
            f"ID: {pid}\nArchivos: {', '.join(archs) or wf_path}\nError: {que_falla_s[:220]}",
        )
        return

    if riesgo == "BAJO" and GITHUB_TOKEN:
        try:
            r_d = _HTTP.post(
                f"https://api.github.com/repos/{GITHUB_REPO}/actions/workflows/lab_modos.yml/dispatches",
                headers=_gh_headers(),
                json={"ref": "main", "inputs": {"accion": "auto_reparar_seguro", "id_propuesta": pid}},
                timeout=15,
            )
            print(f"-> Auto-reparación segura disparada en lab_modos.yml (HTTP {r_d.status_code}).")
            if r_d.status_code not in (200, 204):
                _avisar_seguro(
                    f"⚠️ Watchdog no pudo lanzar auto-reparación ({pid})",
                    f"Workflow: {wf_name} | HTTP {r_d.status_code}\nError: {que_falla_s[:220]}",
                )
        except Exception as e_d:
            print(f"   [Aviso dispatch lab_modos] {str(e_d)[:120]}")
            _avisar_seguro(
                f"⚠️ Watchdog no pudo lanzar auto-reparación ({pid})",
                f"Workflow: {wf_name}\nExcepción: {str(e_d)[:160]}",
            )


if __name__ == "__main__":
    main()