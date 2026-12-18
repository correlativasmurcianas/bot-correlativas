import json
import os
import re
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google import genai
from google.genai import types

import notificador

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
GITHUB_TOKEN = (os.environ.get("GITHUB_PAT") or os.environ.get("GH_PAT") or os.environ.get("GITHUB_TOKEN") or "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "correlativasmurcianas/bot-correlativas").strip()

FAILED_RUN_ID = os.environ.get("FAILED_RUN_ID", "").strip()
FAILED_WF_NAME = os.environ.get("FAILED_WF_NAME", "").strip()
FAILED_HEAD_BRANCH = os.environ.get("FAILED_HEAD_BRANCH", "main").strip()
FAILED_RUN_ATTEMPT = int(os.environ.get("FAILED_RUN_ATTEMPT", "1") or "1")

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
    r"(429|502 Bad Gateway|503 Service Unavailable|504 Gateway|DEADLINE_EXCEEDED|timed out|ReadTimeout|"
    r"ConnectionResetError|RemoteDisconnected|Temporary failure in name resolution|"
    r"RESOURCE_EXHAUSTED|UNAVAILABLE|TLS connect error|rate limit exceeded|Could not resolve host)",
    re.I,
)

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    from datetime import timedelta
    TZ_ES = timezone(timedelta(hours=1))


def _gh_headers() -> dict:
    h = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        h["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return h


def _sheets_client():
    if not SA_KEY_RAW or not SHEET_ID:
        return None
    sa = json.loads(SA_KEY_RAW)
    creds = service_account.Credentials.from_service_account_info(
        sa, scopes=["https://www.googleapis.com/auth/spreadsheets"]
    )
    return build("sheets", "v4", credentials=creds)


def _es_workflow_interno_ignorable(wf_name: str, wf_path: str) -> bool:
    n = str(wf_name or "").lower()
    p = str(wf_path or "").lower().lstrip("/")
    if p.endswith(("lab_modos.yml", "watchdog.yml")):
        return True
    return any(t in n for t in ("watchdog", "laboratorio de modos", "lab modos", "lab_modos"))


def _obtener_run_objetivo() -> dict | None:
    if FAILED_RUN_ID:
        r = requests.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/actions/runs/{FAILED_RUN_ID}",
            headers=_gh_headers(), timeout=15,
        )
        return r.json() if r.status_code == 200 else None

    r = requests.get(
        f"https://api.github.com/repos/{GITHUB_REPO}/actions/runs",
        params={"status": "failure", "per_page": 10}, headers=_gh_headers(), timeout=15,
    )
    if r.status_code == 200:
        for run in r.json().get("workflow_runs", []):
            if _es_workflow_interno_ignorable(run.get("name", ""), run.get("path", "")):
                continue
            return run
    return None


def _descargar_log_fallido(run_id: int) -> tuple[str, str, str]:
    rj = requests.get(
        f"https://api.github.com/repos/{GITHUB_REPO}/actions/runs/{run_id}/jobs",
        headers=_gh_headers(), timeout=15,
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

    rl = requests.get(
        f"https://api.github.com/repos/{GITHUB_REPO}/actions/jobs/{job['id']}/logs",
        headers=_gh_headers(), allow_redirects=True, timeout=25,
    )
    if rl.status_code != 200:
        return job.get("name", ""), paso_txt, f"Paso fallido: {paso_txt}"

    lineas = rl.text.splitlines()
    relevantes = [
        l for l in lineas
        if re.search(r"(Traceback|Error:|Exception:|ModuleNotFoundError|NameError|SyntaxError|E: |Err:|HTTP [45]\d\d|FAILED|exit code|GLIBC_)", l, re.I)
    ]
    extracto = "\n".join(relevantes[-35:] if relevantes else lineas[-45:])
    return job.get("name", ""), paso_txt, extracto[-3500:]


def _extraer_contexto_codigo_traceback(extracto: str) -> str:
    """Extrae las líneas reales de código alrededor del error citado en el Traceback."""
    matches = re.findall(r'File "([^"]+\.py)", line (\d+)', extracto)
    if not matches:
        return ""
    bloques = []
    vistos = set()
    for archivo_match, linea_str in matches[-2:]:
        linea_num = int(linea_str)
        nombre_base = os.path.basename(archivo_match)
        rel_posibles = [
            archivo_match.lstrip("/"),
            nombre_base,
            os.path.join("modos_lab_plugins", nombre_base),
        ]
        ruta_real = None
        for cand in rel_posibles:
            p_abs = os.path.join(ROOT, cand)
            if os.path.isfile(p_abs):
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
            contexto = "\n".join(
                f"{i + 1:4d}: {lineas_arch[i]}" for i in range(ini, fin)
            )
            rel_mostrada = os.path.relpath(ruta_real, ROOT).replace("\\", "/")
            bloques.append(f"--- CÓDIGO REAL EN {rel_mostrada} (Líneas {ini + 1}-{fin}) ---\n{contexto}")
        except Exception:
            pass
    return "\n\n".join(bloques)


def _descubrir_gemini_live(gem_k: str) -> list[str]:
    base = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]
    try:
        r = requests.get(f"https://generativelanguage.googleapis.com/v1beta/models?key={gem_k}", timeout=8)
        if r.status_code == 200:
            cands = []
            for m in r.json().get("models", []):
                mid = str(m.get("name") or "").replace("models/", "")
                ml = mid.lower()
                if "generateContent" not in (m.get("supportedGenerationMethods") or []):
                    continue
                if any(x in ml for x in ("tts", "image", "veo", "embed", "live", "pro", "ultra", "latest")):
                    continue
                if re.search(r"gemini-(?:1\.0|1\.5|2\.0)\b", ml):
                    continue
                mv = re.search(r"gemini-(\d+(?:\.\d+)?)", ml)
                ver = float(mv.group(1)) if mv else 0.0
                if ver >= 3.5 and ("flash" in ml or "hydrogen" in ml or "lite" in ml):
                    cands.append((ver, mid))
            if cands:
                cands.sort(reverse=True)
                return [m for _, m in cands][:4]
    except Exception:
        pass
    return base


def _descubrir_groq_live(groq_k: str) -> list[str]:
    base = ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "llama-3.3-70b-versatile"]
    try:
        r = requests.get("https://api.groq.com/openai/v1/models", headers={"Authorization": f"Bearer {groq_k}"}, timeout=8)
        if r.status_code == 200:
            activos = [str(m.get("id") or "") for m in r.json().get("data", []) if m.get("active", True)]
            filt = [m for m in activos if any(t in m.lower() for t in ("gpt-oss", "qwen3", "llama-3.3"))]
            if filt:
                return sorted(filt, reverse=True)[:3]
    except Exception:
        pass
    return base


def _extraer_json_seguro(txt: str) -> dict | None:
    txt = re.sub(r"<think>[\s\S]*?</think>", "", str(txt or "")).strip()
    try:
        d = json.loads(txt)
        return d if isinstance(d, dict) else None
    except Exception:
        m = re.search(r"\{[\s\S]*\}", txt)
        if m:
            try:
                d = json.loads(m.group())
                return d if isinstance(d, dict) else None
            except Exception:
                pass
    return None


def _llamar_ia_diagnostico(prompt: str) -> dict | None:
    gem_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    if gem_keys:
        for mod in _descubrir_gemini_live(gem_keys[0]):
            for k in gem_keys:
                try:
                    client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=25_000))
                    resp = client.models.generate_content(
                        model=mod, contents=prompt,
                        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0),
                    )
                    d = _extraer_json_seguro(resp.text)
                    if d:
                        return d
                except Exception:
                    pass

    groq_k = os.environ.get("GROQ_API_KEY", "").split(",")[0].strip()
    if groq_k:
        for mod_g in _descubrir_groq_live(groq_k):
            try:
                r = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {groq_k}", "Content-Type": "application/json"},
                    json={"model": mod_g, "temperature": 0.0, "max_tokens": 1800, "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": prompt}]},
                    timeout=22,
                )
                if r.status_code == 200:
                    d = _extraer_json_seguro(r.json()["choices"][0]["message"]["content"])
                    if d:
                        return d
            except Exception:
                pass

    or_k = os.environ.get("OPENROUTER_API_KEY", "").split(",")[0].strip()
    if or_k:
        try:
            r = requests.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": f"Bearer {or_k}", "Content-Type": "application/json"},
                json={"model": "openrouter/free", "temperature": 0.0, "max_tokens": 1800, "messages": [{"role": "user", "content": prompt}]},
                timeout=25,
            )
            if r.status_code == 200:
                d = _extraer_json_seguro(r.json()["choices"][0]["message"]["content"])
                if d:
                    return d
        except Exception:
            pass
    return None


def main():
    run = _obtener_run_objetivo()
    if not run:
        print("No se encontró ningún workflow fallido que revisar.")
        return

    run_id = run["id"]
    wf_name = FAILED_WF_NAME or str(run.get("name") or "Workflow")
    wf_path = str(run.get("path") or "").lstrip("/")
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

    if attempt == 1 and PATRONES_TRANSITORIOS.search(extracto) and "packages.microsoft.com" not in extracto:
        r_re = requests.post(
            f"https://api.github.com/repos/{GITHUB_REPO}/actions/runs/{run_id}/rerun-failed-jobs",
            headers=_gh_headers(), timeout=15,
        )
        print(f"-> Fallo transitorio detectado. Reintento lanzado (HTTP {r_re.status_code}).")
        return

    archivos_repo = sorted(
        [f for f in os.listdir(ROOT) if f.endswith(".py")]
        + ([f"modos_lab_plugins/{f}" for f in os.listdir(os.path.join(ROOT, "modos_lab_plugins")) if f.endswith(".py")] if os.path.isdir(os.path.join(ROOT, "modos_lab_plugins")) else [])
        + [f".github/workflows/{f}" for f in os.listdir(os.path.join(ROOT, ".github", "workflows")) if f.endswith((".yml", ".yaml"))]
        + ([f"remotion_tv/src/{f}" for f in os.listdir(os.path.join(ROOT, "remotion_tv", "src")) if f.endswith((".ts", ".tsx"))] if os.path.isdir(os.path.join(ROOT, "remotion_tv", "src")) else [])
    )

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

DEVUELVE SOLO JSON:
{{
  "titulo": "Fix {wf_name}: motivo breve (máx 70 car.)",
  "que_falla": "Resumen claro del error (máx 300 car.)",
  "causa_raiz": "Causa técnica exacta basada en el código real (máx 300 car.)",
  "que_hara": "Cambio concreto que se aplicará en el archivo (máx 400 car.)",
  "riesgo": "BAJO" | "MEDIO" | "ALTO",
  "archivos": ["{wf_path or 'archivo.py'}"]
}}"""

    diag = _llamar_ia_diagnostico(prompt) or {
        "titulo": f"Fix {wf_name}: fallo en {paso_txt}"[:70],
        "que_falla": f"{wf_name} falló en '{paso_txt}': {extracto[:220]}",
        "causa_raiz": extracto[:280],
        "que_hara": f"Corregir el paso '{paso_txt}' en {wf_path or wf_name}.",
        "riesgo": "BAJO",
        "archivos": [wf_path] if wf_path else [],
    }

    archs = [a for a in (diag.get("archivos") or []) if a in archivos_repo or os.path.basename(a) in [os.path.basename(x) for x in archivos_repo]]
    if not archs and wf_path in archivos_repo:
        archs = [wf_path]

    svc = _sheets_client()
    if not svc:
        print("Sin acceso a Sheets; diagnóstico:", json.dumps(diag, ensure_ascii=False))
        return

    rows = svc.spreadsheets().values().get(
        spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!A2:L"
    ).execute().get("values", [])

    activos_tit = set()
    activos_arch = set()
    for r in rows:
        est = str(r[11] if len(r) > 11 else "").strip().upper()
        if est in ("PROPUESTA", "CREANDO_PR", "PR_ABIERTO", "PROBANDO", "REVISION_MANUAL"):
            if len(r) > 4 and r[4]:
                activos_tit.add(str(r[4]).strip().lower())
            if len(r) > 10 and r[10]:
                for a in str(r[10]).split(","):
                    if a.strip():
                        activos_arch.add(a.strip())

    tit = str(diag.get("titulo") or f"Fix {wf_name}")[:75]
    if tit.lower() in activos_tit or (archs and all(a in activos_arch for a in archs)):
        print(f"Propuesta equivalente ya activa en '{TAB_PROPUESTAS}': {tit}")
        return

    pid = f"WD_{run_id}"
    ahora_es = datetime.now(timezone.utc).astimezone(TZ_ES).strftime("%d/%m/%Y %H:%M")
    riesgo = str(diag.get("riesgo") or "BAJO").upper()
    if riesgo not in ("BAJO", "MEDIO", "ALTO"):
        riesgo = "MEDIO"

    es_protegido = not archs or any(a in ARCHIVOS_PROHIBIDOS for a in archs)
    estado_inicial = "REVISION_MANUAL" if es_protegido else "PROPUESTA"

    svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID,
        range=f"'{TAB_PROPUESTAS}'!A:P",
        valueInputOption="RAW",
        body={"values": [[
            pid, ahora_es, "WATCHDOG_AUTO", "CORRECCION_BUG", tit,
            str(diag.get("que_falla") or "")[:600],
            str(diag.get("causa_raiz") or "")[:400],
            str(diag.get("que_hara") or "")[:600],
            riesgo, "Validado en rama lab/* con Ruff + Actionlint + tests_sistema.py",
            ", ".join(archs)[:220], estado_inicial, "", "", "", "",
        ]]},
    ).execute()
    print(f"✓ Propuesta '{pid}' registrada en '{TAB_PROPUESTAS}' (estado: {estado_inicial}).")

    if es_protegido:
        notificador.enviar_aviso(
            f"⚠️ Watchdog: fallo en archivo protegido ({wf_name})",
            f"ID: {pid}\nArchivos: {', '.join(archs) or wf_path}\nError: {str(diag.get('que_falla') or '')[:220]}",
        )
        return

    if riesgo == "BAJO" and GITHUB_TOKEN:
        r_d = requests.post(
            f"https://api.github.com/repos/{GITHUB_REPO}/actions/workflows/lab_modos.yml/dispatches",
            headers=_gh_headers(),
            json={"ref": "main", "inputs": {"accion": "auto_reparar_seguro", "id_propuesta": pid}},
            timeout=15,
        )
        print(f"-> Auto-reparación segura disparada en lab_modos.yml (HTTP {r_d.status_code}).")


if __name__ == "__main__":
    main()
