import gzip
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google import genai
from google.genai import types

import ia_comite
import meta_api
import notificador
import radar_github_ia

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
GITHUB_TOKEN = (os.environ.get("GITHUB_PAT") or os.environ.get("GH_PAT") or os.environ.get("GITHUB_TOKEN") or "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "correlativasmurcianas/bot-correlativas").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
FORZAR_RADAR = os.environ.get("FORZAR_RADAR", "false").strip().lower() == "true"

TAB_AUDITOR = "Auditor_Sistema"
TAB_PROPUESTAS = "Propuestas_Mejora"
TAB_RADAR = "Radar_Tecnologico"
TAB_CONTROL_LEGADO = "Control_Legado"
ROOT = os.path.dirname(os.path.abspath(__file__))

ARCHIVOS_PROHIBIDOS_LEGADO = {
    "story_curator.py", "salzillo_bot.py", "salzillo_agentes.py", "ia_comite.py",
    "tests_sistema.py", "REGLAS_SISTEMA.md", "Code.gs", "Index.html",
    ".github/workflows/historias.yml", ".github/workflows/salzillo.yml",
    "watchdog_autofix.py", ".github/workflows/watchdog.yml", ".github/workflows/lab_modos.yml",
    ".github/workflows/vigilante_publicador.yml",
    "main.py", "bot_laverdad_carm.py", "bot_hemerotecas_libros.py",
    "reels_maker.py", "legado_bot.py", "comment_bot.py",
    "auditor_ig.py", "auditor_sistema.py", "auditor_creativo.py",
    "estudio_vivo.py", "herramientas_lab.py", "meta_api.py",
    "publicador_legado.py", "renderizador_laminas.py", "lab_modos.py",
}

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
sheets_svc = build("sheets", "v4", credentials=creds)


def _gh_headers() -> dict:
    h = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        h["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return h


def asegurar_hojas_auditor():
    meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if TAB_AUDITOR not in existentes:
        sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": TAB_AUDITOR}}}]},
        ).execute()
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_AUDITOR}'!A1:G1",
            valueInputOption="RAW",
            body={"values": [["Fecha_ES", "Estado_Global", "Workflows_Fallo", "Alertas_Colas", "Salud_IAs", "Backup_7D", "Diagnostico_y_Propuesta"]]},
        ).execute()
    if TAB_PROPUESTAS not in existentes:
        sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": TAB_PROPUESTAS}}}]},
        ).execute()
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_PROPUESTAS}'!A1:P1",
            valueInputOption="RAW",
            body={"values": [[
                "ID_Propuesta", "Fecha_ES", "Origen", "Tipo", "Titulo",
                "Que_Falla_O_Mejora", "Causa_Raiz", "Que_Hara_Solucion",
                "Riesgo_Nivel", "Garantias_No_Rompe", "Archivos_Afectados",
                "Estado", "PR_Number", "PR_Url", "Merge_SHA", "Video_Demo_Url",
            ]]},
        ).execute()
    if TAB_RADAR not in existentes:
        sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": TAB_RADAR}}}]},
        ).execute()
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_RADAR}'!A1:F1",
            valueInputOption="RAW",
            body={"values": [["Fecha_ES", "Meta_API", "PyPI_Versiones", "Modelos_IA", "Remotion", "Novedades_y_Recomendaciones"]]},
        ).execute()


def _leer_rango(rango: str) -> list[list]:
    try:
        return sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=rango
        ).execute().get("values", [])
    except Exception:
        return []


def _descargar_extracto_error_run(run_id: int) -> str:
    if not GITHUB_TOKEN:
        return "(sin GITHUB_TOKEN para leer log)"
    try:
        rj = requests.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/actions/runs/{run_id}/jobs",
            headers=_gh_headers(), timeout=15,
        )
        if rj.status_code != 200:
            return f"(jobs HTTP {rj.status_code})"
        jobs = rj.json().get("jobs", [])
        fallidos = [j for j in jobs if j.get("conclusion") in ("failure", "timed_out", "cancelled")]
        if not fallidos:
            return "(sin job fallido detallado)"
        job_id = fallidos[0]["id"]
        rl = requests.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/actions/jobs/{job_id}/logs",
            headers=_gh_headers(), allow_redirects=True, timeout=20,
        )
        if rl.status_code != 200:
            pasos = [s.get("name", "") for s in fallidos[0].get("steps", []) if s.get("conclusion") == "failure"]
            return f"Paso fallido: {', '.join(pasos) or 'desconocido'}"
        lineas = rl.text.splitlines()
        claves = [
            l for l in lineas
            if re.search(r"(Traceback|Error:|Exception:|ModuleNotFoundError|NameError|unsatisfiable|canceled|HTTP [45]\d\d|FAILED|GLIBC_)", l, re.I)
        ]
        extracto = "\n".join((claves[-12:] if claves else lineas[-20:]))
        return extracto[-1500:]
    except Exception as e:
        return f"(error leyendo log: {str(e)[:120]})"


def auditar_workflows_github(ahora_utc: datetime) -> dict:
    if not GITHUB_TOKEN:
        return {"ok": True, "fallos": [], "nota": "Sin GITHUB_TOKEN"}
    hace_36h = ahora_utc - timedelta(hours=36)
    fallos, vistos_wf = [], set()
    try:
        r = requests.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/actions/runs",
            params={"per_page": 40}, headers=_gh_headers(), timeout=18,
        )
        if r.status_code != 200:
            return {"ok": False, "fallos": [{"nombre": "GitHub API", "conclusion": f"HTTP {r.status_code}", "extracto": r.text[:200]}]}
        for run in r.json().get("workflow_runs", []):
            wf_id = run.get("workflow_id")
            if wf_id in vistos_wf:
                continue
            status = str(run.get("status") or "").lower()
            if status != "completed":
                continue
            vistos_wf.add(wf_id)
            wf_nom = str(run.get("name") or "Workflow")
            if "auditor global" in wf_nom.lower():
                continue
            dt_r = datetime.strptime(run["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            if dt_r < hace_36h:
                continue
            conc = str(run.get("conclusion") or "").lower()
            if conc in ("failure", "timed_out", "cancelled"):
                ext = _descargar_extracto_error_run(run["id"])
                fallos.append({
                    "nombre": wf_nom,
                    "path": str(run.get("path") or ""),
                    "conclusion": conc,
                    "fecha_utc": run["created_at"],
                    "url": run.get("html_url", ""),
                    "extracto": ext,
                })
    except Exception as e:
        fallos.append({"nombre": "GitHub API", "conclusion": "exception", "extracto": str(e)[:200]})
    return {"ok": len(fallos) == 0, "fallos": fallos}


def _auto_desatascar_colas_colgadas(ahora_es: datetime) -> list[str]:
    """Devuelve a PENDIENTE/PROPUESTA filas atascadas >2h en PROCESANDO/PROBANDO (no toca Programadas_IG para evitar duplicados IG)."""
    recuperadas = []
    hace_2h = ahora_es - timedelta(hours=2)

    rows_r = _leer_rango("'Cola_Reels'!A2:P")
    for idx, r in enumerate(rows_r, start=2):
        est = str(r[12] if len(r) > 12 else "").strip().upper()
        f_act = str(r[15] if len(r) > 15 else "").strip()
        if est == "PROCESANDO" and f_act:
            try:
                dt_f = datetime.strptime(f_act[:16], "%Y-%m-%d %H:%M").replace(tzinfo=TZ_ES)
                if dt_f < hace_2h:
                    sheets_svc.spreadsheets().values().update(
                        spreadsheetId=SHEET_ID, range=f"'Cola_Reels'!M{idx}",
                        valueInputOption="RAW", body={"values": [["PENDIENTE"]]},
                    ).execute()
                    recuperadas.append(f"Cola_Reels fila {idx} ({r[0]}) devuelta a PENDIENTE")
            except Exception:
                pass

    rows_p = _leer_rango(f"'{TAB_PROPUESTAS}'!A2:L")
    for idx, r in enumerate(rows_p, start=2):
        est = str(r[11] if len(r) > 11 else "").strip().upper()
        f_p = str(r[1] if len(r) > 1 else "").strip()
        if est in ("PROBANDO", "CREANDO_PR") and f_p:
            try:
                dt_p = datetime.strptime(f_p[:16], "%d/%m/%Y %H:%M").replace(tzinfo=TZ_ES)
                if dt_p < hace_2h:
                    sheets_svc.spreadsheets().values().update(
                        spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!L{idx}",
                        valueInputOption="RAW", body={"values": [["PROPUESTA"]]},
                    ).execute()
                    recuperadas.append(f"Propuestas_Mejora fila {idx} ({r[0]}) devuelta a PROPUESTA")
            except Exception:
                pass
    return recuperadas


def auditar_hojas_y_colas(ahora_es: datetime) -> list[str]:
    alertas = []

    recuperadas = _auto_desatascar_colas_colgadas(ahora_es)
    if recuperadas:
        alertas.append("Auto-recuperadas: " + "; ".join(recuperadas[:3]))

    ok_tok, msg_tok = meta_api.verificar_salud_token_meta(sheets_svc=sheets_svc, sheet_id=SHEET_ID)
    if not ok_tok:
        alertas.append(f"TOKEN_META_CRITICO: {msg_tok}")
        notificador.enviar_aviso("🔑 ALERTA META_ACCESS_TOKEN", msg_tok)

    rows_p = _leer_rango("'Programadas_IG'!A2:M")
    en_proc, err_p, stories_por_dia = 0, 0, {}
    for r in rows_p:
        est = str(r[8] if len(r) > 8 else "").strip().upper()
        if est == "EN_PROCESO":
            en_proc += 1
        elif est in ("ERROR", "REINTENTO_2"):
            err_p += 1
        if est in ("PROGRAMADO", "PUBLICADO", "PUBLICADO_DIRECTO", "EN_PROCESO"):
            f_txt = str(r[2] if len(r) > 2 else "").strip()
            es_st = ("STORY" in str(r[1] if len(r) > 1 else "").upper() or '"STORY"' in str(r[6] if len(r) > 6 else "").upper())
            if f_txt and es_st:
                stories_por_dia[f_txt] = stories_por_dia.get(f_txt, 0) + 1
    if en_proc:
        alertas.append(f"Programadas_IG: {en_proc} fila(s) atascadas en EN_PROCESO")
    if err_p:
        alertas.append(f"Programadas_IG: {err_p} fila(s) en ERROR/REINTENTO_2")
    hoy_es_str = ahora_es.strftime("%d/%m/%Y")
    if stories_por_dia.get(hoy_es_str, 0) > 1:
        alertas.append(f"Programadas_IG: {stories_por_dia[hoy_es_str]} Stories el mismo día ({hoy_es_str})")

    rows_r = _leer_rango("'Cola_Reels'!A2:M")
    err_r = sum(1 for r in rows_r if len(r) > 12 and "ERROR" in str(r[12]).upper())
    if err_r:
        alertas.append(f"Cola_Reels: {err_r} reel(s) con ERROR")

    rows_h = _leer_rango("'Historial_Historias_IG'!A2:D")
    fotos_vistas, reps = set(), []
    for r in rows_h:
        c0 = str(r[0] if len(r) > 0 else "").strip()
        if c0.upper().startswith("FOTO_"):
            fid = c0[5:].lower()
            if fid in fotos_vistas:
                reps.append(str(r[2] if len(r) > 2 else fid)[:40])
            fotos_vistas.add(fid)
    if reps:
        alertas.append(f"Historial_Historias_IG: fotos repetidas detectadas ({len(reps)}: {', '.join(reps[:2])})")

    rows_si = _leer_rango("'Salzillo_Indice'!H2:H")
    err_sz = sum(1 for r in rows_si if r and "ERROR_IA" in str(r[0]).upper())
    if err_sz >= 5:
        alertas.append(f"Salzillo_Indice: {err_sz} documentos pendientes en ERROR_IA_REINTENTAR")

    rows_au = _leer_rango("'Auditoria_IG'!A1:D2")
    act_str = str(rows_au[0][3] if rows_au and len(rows_au[0]) > 3 else "").strip()
    if act_str:
        try:
            dt_au = datetime.strptime(act_str[:16], "%d/%m/%Y %H:%M").replace(tzinfo=TZ_ES)
            if (ahora_es - dt_au) > timedelta(hours=36):
                alertas.append(f"Auditoria_IG desactualizada (última: {act_str})")
        except Exception:
            pass

    return alertas


def auditar_proveedores_ia() -> str:
    mods_g = ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False)
    mods_q = ia_comite.descubrir_modelos_groq(es_vision=False)
    mods_o = ia_comite.descubrir_modelos_openrouter_gratis(es_vision=False)
    partes = [
        f"Gemini={mods_g[0]}",
        f"Groq={mods_q[0] if os.environ.get('GROQ_API_KEY') else 'sin_clave'}",
        f"OpenRouter={mods_o[0] if os.environ.get('OPENROUTER_API_KEY') else 'sin_clave'}",
    ]
    mistral_k = os.environ.get("MISTRAL_API_KEY", "").strip()
    if mistral_k:
        try:
            rm = requests.post(
                "https://api.mistral.ai/v1/chat/completions",
                headers={"Authorization": f"Bearer {mistral_k}"},
                json={"model": "mistral-small-latest", "messages": [{"role": "user", "content": "ok"}], "max_tokens": 2},
                timeout=8,
            )
            if rm.status_code == 402:
                partes.append("Mistral=inactivo(sin_saldo)")
        except Exception:
            pass
    return " | ".join(partes)


def ejecutar_backup_sheet_7d() -> str:
    if not DRIVE_UPLOAD_URL:
        return "Sin DRIVE_UPLOAD_URL"
    try:
        params = {"cron": "backup7d"}
        if WEBAPP_SECRET:
            params["secret"] = WEBAPP_SECRET
        r = requests.get(DRIVE_UPLOAD_URL, params=params, timeout=45)
        if r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            if d.get("ok"):
                return f"OK ({d.get('archivo', 'copia')} | purg={d.get('eliminados', 0)})"
            return f"Aviso: {d.get('error', 'sin detalle')}"
        return f"HTTP {r.status_code}"
    except Exception as e:
        return f"Error: {str(e)[:90]}"


def exportar_backup_json_local(ahora_es: datetime) -> str:
    """Genera snapshot comprimido local para Artifact de GitHub (30 días) como respaldo adicional."""
    tabs = [
        "Hemeroteca", "Salzillo_Indice", "Salzillo_Documentos",
        "Salzillo_Propiedades", "Salzillo_Obras_Contratos",
        "Programadas_IG", "Cola_Reels", "Propuestas_Mejora",
        "Config_Sistema", "Historial_Historias_IG",
    ]
    snapshot = {"fecha_es": ahora_es.strftime("%d/%m/%Y %H:%M"), "tabs": {}}
    for tb in tabs:
        try:
            snapshot["tabs"][tb] = _leer_rango(f"'{tb}'!A1:Z")
        except Exception:
            pass
    out_p = os.path.join(ROOT, "backup_sheets_snapshot.json.gz")
    with gzip.open(out_p, "wt", encoding="utf-8") as gz:
        json.dump(snapshot, gz, ensure_ascii=False)
    kb = os.path.getsize(out_p) // 1024
    return f"Snapshot {kb} KB"


def _extraer_json_txt(texto: str) -> dict | None:
    texto = (texto or "").strip()
    try:
        d = json.loads(texto)
    except Exception:
        m = re.search(r"\{[\s\S]*\}", texto)
        if not m:
            return None
        try:
            d = json.loads(m.group())
        except Exception:
            return None
    return d[0] if isinstance(d, list) and d else (d if isinstance(d, dict) else None)


def _llamar_ia_json_texto(prompt: str) -> dict | None:
    gem_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    for mod in ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False):
        for k in gem_keys:
            try:
                client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=28_000))
                cfg_kw = {"response_mime_type": "application/json", "temperature": 0.0}
                if "3.8" in mod or "4-" in mod:
                    cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                resp = client.models.generate_content(
                    model=mod, contents=prompt,
                    config=types.GenerateContentConfig(**cfg_kw),
                )
                d = _extraer_json_txt(resp.text)
                if d:
                    return d
            except Exception:
                pass
    groq_k = os.environ.get("GROQ_API_KEY", "").split(",")[0].strip()
    if groq_k:
        for mod_g in ia_comite.descubrir_modelos_groq(es_vision=False):
            try:
                r = cffi_requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {groq_k}", "Content-Type": "application/json"},
                    json={"model": mod_g, "temperature": 0.0, "max_tokens": 2200, "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": prompt}]},
                    timeout=24,
                )
                if r.status_code == 200:
                    d = _extraer_json_txt((r.json()["choices"][0]["message"].get("content") or ""))
                    if d:
                        return d
            except Exception:
                pass
    or_k = os.environ.get("OPENROUTER_API_KEY", "").split(",")[0].strip()
    if or_k:
        for mod_o in ia_comite.descubrir_modelos_openrouter_gratis(es_vision=False):
            try:
                r = cffi_requests.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={"Authorization": f"Bearer {or_k}", "Content-Type": "application/json"},
                    json={"model": mod_o, "temperature": 0.0, "max_tokens": 2200, "messages": [{"role": "user", "content": prompt}]},
                    timeout=24,
                )
                if r.status_code == 200:
                    d = _extraer_json_txt((r.json()["choices"][0]["message"].get("content") or ""))
                    if d:
                        return d
            except Exception:
                pass
    return None


def _radar_esta_en_cadencia_semanal(ahora_es: datetime) -> bool:
    if FORZAR_RADAR:
        return True
    rows = _leer_rango(f"'{TAB_RADAR}'!A2:A")
    if not rows:
        return True
    ultima = str(rows[-1][0] if rows[-1] else "").strip()
    if not ultima:
        return True
    try:
        dt_ult = datetime.strptime(ultima[:16], "%d/%m/%Y %H:%M").replace(tzinfo=TZ_ES)
        return (ahora_es - dt_ult) >= timedelta(days=7)
    except Exception:
        return True


def _sondear_meta_graph_api() -> dict:
    ver_negociada = meta_api.resolver_version_meta(sheets_svc=sheets_svc, sheet_id=SHEET_ID, forzar_probe=True)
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
            for it in list(DDGS().text("Meta Graph API Instagram Graph API latest version changelog deprecations 2026", max_results=3)):
                snippets.append(f"{it.get('title','')}: {it.get('body','')[:150]}")
        except Exception:
            pass
    return {
        "version_config_sistema": ver_negociada,
        "versiones_detectadas_py": sorted(versiones_repo),
        "changelog_web": snippets,
    }


def _sondear_pypi_clave() -> dict:
    paquetes = ["google-genai", "groq", "opencv-python-headless", "mediapipe", "onnxruntime", "pymupdf", "curl-cffi", "edge-tts"]
    versiones_pypi = {}
    for pkg in paquetes:
        try:
            r = requests.get(f"https://pypi.org/pypi/{pkg}/json", timeout=6)
            if r.status_code == 200:
                versiones_pypi[pkg] = str(r.json().get("info", {}).get("version") or "")
        except Exception:
            pass
    versiones_pypi["torch"] = "PINNED_MAX_2.14 (regla salzillo.yml/Kraken - NO subir)"
    return versiones_pypi


def _sondear_remotion() -> dict:
    local_ver = ""
    pkg_p = os.path.join(ROOT, "remotion_tv", "package.json")
    if os.path.isfile(pkg_p):
        try:
            with open(pkg_p, "r", encoding="utf-8") as fp:
                deps = json.load(fp).get("dependencies") or {}
                local_ver = str(deps.get("remotion") or deps.get("@remotion/renderer") or "")
        except Exception:
            pass
    npm_latest = ""
    try:
        r = requests.get("https://registry.npmjs.org/remotion/latest", timeout=6)
        if r.status_code == 200:
            npm_latest = str(r.json().get("version") or "")
    except Exception:
        pass
    return {"local": local_ver or "desconocida", "npm_latest": npm_latest or "desconocida"}


def _sondear_modelos_ia_novedades() -> dict:
    info = {
        "gemini_activos": ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False)[:6],
        "groq_activos": ia_comite.descubrir_modelos_groq(es_vision=False)[:4],
        "openrouter_activos": ia_comite.descubrir_modelos_openrouter_gratis(es_vision=False)[:4],
    }
    gem_k = os.environ.get("GEMINI_API_KEY", "").split(",")[0].strip()
    if gem_k:
        try:
            r = requests.get(f"https://generativelanguage.googleapis.com/v1beta/models?key={gem_k}", timeout=8)
            if r.status_code == 200:
                avanzados = []
                for m in r.json().get("models", []):
                    mid = str(m.get("name") or "").replace("models/", "")
                    if any(t in mid.lower() for t in ("veo", "imagen", "gemini-4", "gemini-3.8", "tts", "live")):
                        avanzados.append(mid)
                info["gemini_avanzados_live"] = sorted(set(avanzados))[:12]
        except Exception:
            pass
    return info


def _recopilar_repos_ya_evaluados() -> set[str]:
    vistos = set()
    for r in _leer_rango(f"'{TAB_RADAR}'!F2:F"):
        if r and r[0]:
            for m in re.findall(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", str(r[0])):
                vistos.add(m.lower())
            for m2 in re.findall(r"Evaluados:\s*([^\n|]+)", str(r[0])):
                for tok in m2.split(","):
                    if "/" in tok:
                        vistos.add(tok.strip().lower())
    for r in _leer_rango(f"'{TAB_PROPUESTAS}'!F2:F"):
        if r and r[0]:
            for m in re.findall(r"github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", str(r[0])):
                vistos.add(m.lower())
    return vistos


def ejecutar_radar_tecnologico_semanal(ahora_es: datetime) -> str:
    if not _radar_esta_en_cadencia_semanal(ahora_es):
        return "Radar semanal en cooldown (<7d)"

    print("-> Ejecutando Radar Tecnológico Semanal (Meta API, PyPI, IA, Remotion + GitHub I+D)...")
    meta_info = _sondear_meta_graph_api()
    pypi_info = _sondear_pypi_clave()
    rem_info = _sondear_remotion()
    ia_info = _sondear_modelos_ia_novedades()

    prompt = f"""Eres el Arquitecto de I+D de '@lascorrelativasmurcianas' evaluando el RADAR TECNOLÓGICO SEMANAL.
REGLAS INQUEBRANTABLES DEL REPOSITORIO:
1. NUNCA propongas subir `torch` por encima de `2.14` en `salzillo.yml` (Kraken es incompatible).
2. NUNCA propongas tocar los defaults de `historias.yml` (`auto`, `false`).
3. Solo sugiere propuestas REALES y de alto impacto (máximo 2) si detectas un cambio útil o riesgo real de deprecación. Si todo está al día, devuelve `propuestas: []`.

DATOS REALES RECOGIDOS HOY:
- Meta Graph API: {json.dumps(meta_info, ensure_ascii=False)}
- PyPI últimas versiones: {json.dumps(pypi_info, ensure_ascii=False)}
- Modelos IA descubiertos en vivo: {json.dumps(ia_info, ensure_ascii=False)}
- Remotion: {json.dumps(rem_info, ensure_ascii=False)}

DEVUELVE SOLO JSON:
{{
  "resumen_radar": "Resumen breve (máx 260 car.) de qué hay nuevo o vigente hoy",
  "propuestas": [
    {{
      "tipo": "RADAR_TECH",
      "titulo": "Máx 75 caracteres",
      "que_falla": "Oportunidad o versión nueva detectada",
      "causa_raiz": "Versión actual vs versión nueva / modelo detectado",
      "que_hara": "Cambio seguro sugerido (y dónde)",
      "riesgo": "BAJO" | "MEDIO",
      "garantias": "Validado en rama aparte sin afectar salzillo.yml ni historias.yml",
      "archivos": ["remotion_tv/package.json"]
    }}
  ]
}}"""

    res = _llamar_ia_json_texto(prompt) or {}
    resumen_radar = str(res.get("resumen_radar") or "Radar ejecutado; stack vigente sin alertas críticas.").strip()[:260]

    repos_vistos = _recopilar_repos_ya_evaluados()
    gh_res = radar_github_ia.sondear_repos_github_y_evaluar(GITHUB_TOKEN, repos_vistos, ahora_es)
    gh_eval_str = f" | GitHub ({gh_res['area'][:28]}): {gh_res['resumen']}"
    if gh_res.get("evaluados"):
        gh_eval_str += f" | Evaluados: {', '.join(gh_res['evaluados'])}"

    sheets_svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID,
        range=f"'{TAB_RADAR}'!A:F",
        valueInputOption="RAW",
        body={"values": [[
            ahora_es.strftime("%d/%m/%Y %H:%M"),
            f"Config={meta_info['version_config_sistema']} | Py={','.join(meta_info.get('versiones_detectadas_py') or ['-'])}",
            json.dumps(pypi_info, ensure_ascii=False)[:350],
            json.dumps(ia_info.get("gemini_activos", [])[:3] + ia_info.get("groq_activos", [])[:2], ensure_ascii=False)[:350],
            f"local={rem_info['local']} | latest={rem_info['npm_latest']}",
            (resumen_radar + gh_eval_str)[:650],
        ]]},
    ).execute()

    props = []
    for p in (res.get("propuestas") if isinstance(res.get("propuestas"), list) else [])[:2]:
        txt_chk = json.dumps(p, ensure_ascii=False).lower()
        if "salzillo" in txt_chk and "torch" in txt_chk:
            continue
        props.append(p)
    if props:
        registrar_propuestas_en_sheet(props, "RADAR_TECNOLOGICO", ahora_es)

    if gh_res.get("propuestas"):
        registrar_propuestas_en_sheet(gh_res["propuestas"], "RADAR_GITHUB", ahora_es)
        notificador.enviar_aviso(
            "🔭 Radar GitHub I+D encontró nueva herramienta",
            "\n".join(f"- {p.get('titulo')}: {p.get('que_falla', '')[:180]}" for p in gh_res["propuestas"]),
        )

    return f"Ejecutado ({resumen_radar[:75]} | GH={len(gh_res.get('propuestas') or [])})"


def generar_diagnostico_ia(wf_fallos: list, alertas_colas: list, salud_ias: str) -> dict:
    if not wf_fallos and not alertas_colas:
        return {
            "estado": "OK",
            "resumen": "Todo el ecosistema opera con normalidad. Cero fallos en workflows y colas limpias.",
            "detalle_issue": "",
            "propuestas": [],
        }

    wf_dir = os.path.join(ROOT, ".github", "workflows")
    archivos_reales = sorted(
        [f for f in os.listdir(ROOT) if f.endswith((".py", ".md", ".txt"))]
        + ([f"modos_lab_plugins/{f}" for f in os.listdir(os.path.join(ROOT, "modos_lab_plugins")) if f.endswith(".py")] if os.path.isdir(os.path.join(ROOT, "modos_lab_plugins")) else [])
        + ([f".github/workflows/{f}" for f in os.listdir(wf_dir) if f.endswith((".yml", ".yaml"))] if os.path.isdir(wf_dir) else [])
    )

    wf_contexto = []
    for f in wf_fallos:
        f_copia = dict(f)
        rel_path = str(f.get("path") or "").lstrip("/")
        abs_path = os.path.join(ROOT, rel_path) if rel_path else ""
        if abs_path and os.path.isfile(abs_path):
            with open(abs_path, "r", encoding="utf-8") as fh:
                f_copia["yml_cabecera_real"] = "\n".join(fh.read().splitlines()[:45])
        wf_contexto.append(f_copia)

    reglas_txt = ""
    reglas_path = os.path.join(ROOT, "REGLAS_SISTEMA.md")
    if os.path.exists(reglas_path):
        with open(reglas_path, "r", encoding="utf-8") as fh:
            reglas_txt = fh.read()[:3000]

    prompt = f"""Eres el Arquitecto Jefe de Sistemas auditando nuestro ecosistema.
ARCHIVOS REALES DEL REPOSITORIO (PROHIBIDO citar o inventar nombres de archivo que no estén aquí o sean Code.gs/Index.html):
{json.dumps(archivos_reales, ensure_ascii=False)}

REGLAS DEL REPOSITORIO (cada regla aplica EXCLUSIVAMENTE al archivo nombrado en ella; NUNCA pidas añadir defaults de historias.yml ni pines de torch de salzillo.yml a otros workflows):
{reglas_txt}

HALLAZGOS REALES DE HOY:
- Workflows fallidos o cancelados (36h): {json.dumps(wf_contexto, ensure_ascii=False)[:5500]}
- Alertas reales en Google Sheets / Colas: {json.dumps(alertas_colas, ensure_ascii=False)}
- Salud motores IA: {salud_ias}

REGLAS DE RIGOR ANTI-ALUCINACIÓN:
1. En GitHub Actions, un workflow en estado 'cancelled' suele deberse a `concurrency: cancel-in-progress: true` (dos ejecuciones solapadas) o a alcanzar `timeout-minutes`. Revisa `yml_cabecera_real` antes de opinar.
2. Si un workflow lleva un archivo que NO está fallando (ej. salzillo.yml o story_curator.py), NO inventes fallos en él.
3. Si una alerta es de datos en Sheets (ej. fila EN_PROCESO en Programadas_IG), di claramente si se arregla revisando/desatascando la fila en Sheets y no inventando cambios de código innecesarios.

DEVUELVE SOLO JSON:
{{
  "estado": "ALERTA" | "CRITICO",
  "titulo_corto": "Máx 70 caracteres",
  "resumen_1_linea": "Máx 220 caracteres para la hoja Auditor_Sistema",
  "explicacion_detallada_markdown": "### 1. Fallo detectado\\n...\\n### 2. Causa raíz\\n...\\n### 3. Mejora propuesta (segura)\\n...\\n### 4. Impacto y garantías\\n...",
  "propuestas_estructuradas": [
    {{
      "tipo": "CORRECCION_BUG",
      "titulo": "Título breve claro (máx 75 car.)",
      "que_falla": "Qué fallo o cuello de botella se detectó",
      "causa_raiz": "Causa raíz técnica real verificada en el log/yml",
      "que_hara": "Qué cambio concreto hará la solución",
      "riesgo": "BAJO" | "MEDIO" | "ALTO",
      "garantias": "Qué módulos NO toca y qué tests pasa",
      "archivos": [".github/workflows/ejemplo.yml"]
    }}
  ]
}}"""

    res = _llamar_ia_json_texto(prompt)
    if res and res.get("resumen_1_linea"):
        permitidos = set(archivos_reales) | {"Code.gs", "Index.html"}
        props_limpias = []
        for p in (res.get("propuestas_estructuradas") if isinstance(res.get("propuestas_estructuradas"), list) else []):
            archs = p.get("archivos") or []
            if isinstance(archs, list):
                p["archivos"] = [a for a in archs if a in permitidos or os.path.basename(str(a)) in permitidos]
            props_limpias.append(p)
        return {
            "estado": str(res.get("estado") or "ALERTA").upper(),
            "resumen": str(res.get("resumen_1_linea") or "")[:320],
            "detalle_issue": f"## {res.get('titulo_corto', 'Incidencia detectada')}\n\n{res.get('explicacion_detallada_markdown', '')}",
            "propuestas": props_limpias,
        }

    partes = [f"Workflow {f['nombre']} ({f['conclusion']}): {f['extracto'][:220]}" for f in wf_fallos] + alertas_colas
    props_def = []
    for f in wf_fallos:
        props_def.append({
            "tipo": "CORRECCION_BUG",
            "titulo": f"Revisar {f['nombre']} ({f['conclusion']})"[:75],
            "que_falla": f"{f['nombre']} terminó en {f['conclusion']}: {f['extracto'][:160]}",
            "causa_raiz": f['extracto'][:220],
            "que_hara": "Revisar concurrencia, timeout o log exacto antes de tocar código.",
            "riesgo": "BAJO",
            "garantias": "Se prueba en rama aparte y pasa tests_sistema.py; main intacto hasta tu aprobación.",
            "archivos": [str(f.get("path") or "").lstrip("/") or "workflow"],
        })
    return {
        "estado": "CRITICO" if wf_fallos else "ALERTA",
        "resumen": " | ".join(partes)[:320],
        "detalle_issue": "### Fallos detectados automáticamente\n\n" + "\n\n".join(f"- {p}" for p in partes),
        "propuestas": props_def,
    }


def registrar_propuestas_en_sheet(propuestas: list, origen: str, ahora_es: datetime):
    if not propuestas:
        return
    rows = _leer_rango(f"'{TAB_PROPUESTAS}'!A2:L")
    activos_tit = {
        str(r[4]).strip().lower()
        for r in rows
        if len(r) >= 12 and str(r[11]).strip().upper() in ("PROPUESTA", "CREANDO_PR", "PR_ABIERTO", "PROBANDO", "REVISION_MANUAL")
    }
    nuevas = []
    fecha_str = ahora_es.strftime("%d/%m/%Y %H:%M")
    for idx, p in enumerate(propuestas):
        tit = str(p.get("titulo") or "").strip()[:95]
        if not tit or tit.lower() in activos_tit:
            continue
        activos_tit.add(tit.lower())
        pid = f"PROP_{int(time.time())}_{idx}"
        archs_list = [str(x).strip() for x in (p.get("archivos") or []) if str(x).strip()] if isinstance(p.get("archivos"), list) else [a.strip() for a in str(p.get("archivos") or "").split(",") if a.strip()]
        archs_str = ", ".join(archs_list)
        es_protegido = bool(archs_list and any(a in ARCHIVOS_PROHIBIDOS_LEGADO for a in archs_list))
        estado_ini = "REVISION_MANUAL" if es_protegido else "PROPUESTA"
        nuevas.append([
            pid, fecha_str, origen,
            str(p.get("tipo") or "CORRECCION_BUG").upper(),
            tit,
            str(p.get("que_falla") or "")[:650],
            str(p.get("causa_raiz") or "")[:450],
            str(p.get("que_hara") or "")[:650],
            str(p.get("riesgo") or "BAJO").upper(),
            str(p.get("garantias") or "Validado en rama lab/* con tests_sistema.py")[:400],
            archs_str[:220],
            estado_ini, "", "", "", "",
        ])
    if nuevas:
        sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_PROPUESTAS}'!A:P",
            valueInputOption="RAW",
            body={"values": nuevas},
        ).execute()
        print(f"   ✓ Registradas {len(nuevas)} propuesta(s) en '{TAB_PROPUESTAS}'.")


def intentar_auto_reparacion_en_legado(ahora_es: datetime, wf_fallos: list) -> str:
    if not GITHUB_TOKEN:
        return "Sin GITHUB_TOKEN para auto-reparación"

    if any("deprecated" in str(f.get("extracto") or "").lower() or "2635" in str(f.get("extracto") or "") for f in wf_fallos):
        meta_api.resolver_version_meta(sheets_svc=sheets_svc, sheet_id=SHEET_ID, forzar_probe=True)

    rows_p = _leer_rango(f"'{TAB_PROPUESTAS}'!A2:P")
    hace_24h = ahora_es - timedelta(hours=24)
    for r in reversed(rows_p):
        est_p = str(r[11] if len(r) > 11 else "").strip().upper()
        tipo_p = str(r[3] if len(r) > 3 else "").strip().upper()
        origen_p = str(r[2] if len(r) > 2 else "").strip().upper()
        f_p = str(r[1] if len(r) > 1 else "").strip()
        es_auto_parche = (
            est_p == "APLICADO_AUTO_LEGADO"
            or (est_p in ("APLICADO", "CREANDO_PR", "ERROR_PR") and tipo_p in ("CORRECCION_BUG", "RADAR_TECH") and origen_p in ("AUDITOR_SISTEMA", "RADAR_TECNOLOGICO", "WATCHDOG_AUTO"))
        )
        if es_auto_parche and f_p:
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
        if est != "PROPUESTA" or riesgo != "BAJO" or tipo not in ("CORRECCION_BUG", "RADAR_TECH"):
            continue
        if origen not in ("AUDITOR_SISTEMA", "RADAR_TECNOLOGICO", "WATCHDOG_AUTO"):
            continue
        if not archs or any(a in ARCHIVOS_PROHIBIDOS_LEGADO for a in archs):
            continue
        candidata = str(r[0]).strip()
        break

    if not candidata:
        return "Sin parches BAJO riesgo elegibles"

    r_disp = requests.post(
        f"https://api.github.com/repos/{GITHUB_REPO}/actions/workflows/lab_modos.yml/dispatches",
        headers=_gh_headers(),
        json={"ref": "main", "inputs": {"accion": "auto_reparar_seguro", "id_propuesta": candidata}},
        timeout=15,
    )
    if r_disp.status_code in (200, 204):
        return f"Disparada auto-reparación segura para {candidata}"
    return f"Aviso dispatch HTTP {r_disp.status_code}"


def gestionar_issue_github(estado: str, resumen: str, cuerpo_md: str):
    if not GITHUB_TOKEN or estado == "OK" or not cuerpo_md:
        return
    try:
        r = requests.get(
            f"https://api.github.com/repos/{GITHUB_REPO}/issues",
            params={"state": "open", "per_page": 15}, headers=_gh_headers(), timeout=15,
        )
        if r.status_code == 200:
            for iss in r.json():
                if "[AUDITOR]" in str(iss.get("title", "")) and resumen[:35] in str(iss.get("body", "")):
                    print("   -> Issue de diagnóstico ya abierto; evitando duplicados.")
                    return
        tit = f"[AUDITOR] {resumen[:72]}"
        requests.post(
            f"https://api.github.com/repos/{GITHUB_REPO}/issues",
            headers=_gh_headers(),
            json={"title": tit, "body": cuerpo_md + "\n\n---\n*Generado por `auditor_sistema.py`.*"},
            timeout=15,
        )
        print(f"   ✓ Issue de diagnóstico creado en GitHub: {tit}")
    except Exception as e:
        print(f"   [Aviso Issue GitHub] {e}")


def main():
    t0 = time.time()
    ahora_utc = datetime.now(timezone.utc)
    ahora_es = ahora_utc.astimezone(TZ_ES)
    print("==========================================================")
    print("  AUDITOR GLOBAL DEL ECOSISTEMA v2.6 (RADAR GITHUB + SALUD)")
    print("==========================================================")

    asegurar_hojas_auditor()
    wf_res = auditar_workflows_github(ahora_utc)
    alertas_colas = auditar_hojas_y_colas(ahora_es)
    salud_ias = auditar_proveedores_ia()
    backup_res = ejecutar_backup_sheet_7d()
    snap_res = exportar_backup_json_local(ahora_es)
    radar_res = ejecutar_radar_tecnologico_semanal(ahora_es)

    diag = generar_diagnostico_ia(wf_res["fallos"], alertas_colas, salud_ias)
    wf_txt = ", ".join(f"{f['nombre']} ({f['conclusion']})" for f in wf_res["fallos"]) or "Ninguno (Todos OK)"
    colas_txt = " | ".join(alertas_colas) or "Sin incidencias"

    if diag.get("propuestas"):
        registrar_propuestas_en_sheet(diag["propuestas"], "AUDITOR_SISTEMA", ahora_es)

    auto_rep_res = intentar_auto_reparacion_en_legado(ahora_es, wf_res["fallos"])

    sheets_svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID,
        range=f"'{TAB_AUDITOR}'!A:G",
        valueInputOption="RAW",
        body={"values": [[
            ahora_es.strftime("%d/%m/%Y %H:%M"),
            diag["estado"],
            wf_txt,
            colas_txt,
            salud_ias,
            f"{backup_res} | {snap_res}",
            f"{diag['resumen']} | Radar: {radar_res} | AutoRep: {auto_rep_res}",
        ]]},
    ).execute()

    if diag["estado"] != "OK":
        gestionar_issue_github(diag["estado"], diag["resumen"], diag["detalle_issue"])
        if diag["estado"] == "CRITICO":
            notificador.enviar_aviso(f"🚨 Auditor Global: [{diag['estado']}]", f"WF: {wf_txt}\n{diag['resumen']}")

    print(f"-> Estado Global: [{diag['estado']}] | Fallos WF: {wf_txt}")
    print(f"-> Alertas Colas: {colas_txt}")
    print(f"-> Salud IAs: {salud_ias}")
    print(f"-> Backup 7D Sheets: {backup_res} | {snap_res}")
    print(f"-> Radar Semanal: {radar_res}")
    print(f"-> Autocuidado / Auto-reparación: {auto_rep_res}")
    print(f"[FIN AUDITOR GLOBAL] Tiempo: {int(time.time() - t0)}s")


if __name__ == "__main__":
    main()

