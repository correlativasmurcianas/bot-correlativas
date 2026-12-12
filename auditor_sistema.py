import io
import json
import os
import re
import sys
import time
import zipfile
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from google.oauth2 import service_account
from googleapiclient.discovery import build

import ia_comite

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
GITHUB_TOKEN = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GITHUB_PAT") or "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "correlativasmurcianas/bot-correlativas").strip()

TAB_AUDITOR = "Auditor_Sistema"
ROOT = os.path.dirname(os.path.abspath(__file__))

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


def asegurar_hoja_auditor():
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
            if re.search(r"(Traceback|Error:|Exception:|ModuleNotFoundError|NameError|unsatisfiable|canceled|HTTP [45]\d\d|FAILED)", l, re.I)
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
                    "conclusion": conc,
                    "fecha_utc": run["created_at"],
                    "url": run.get("html_url", ""),
                    "extracto": ext,
                })
    except Exception as e:
        fallos.append({"nombre": "GitHub API", "conclusion": "exception", "extracto": str(e)[:200]})
    return {"ok": len(fallos) == 0, "fallos": fallos}


def auditar_hojas_y_colas(ahora_es: datetime) -> list[str]:
    alertas = []

    # 1. Programadas_IG: atascos, errores y reglas de Stories
    rows_p = _leer_rango("'Programadas_IG'!A2:M")
    en_proc, err_p, stories_por_dia, muro_por_dia = 0, 0, {}, {}
    for r in rows_p:
        est = str(r[8] if len(r) > 8 else "").strip().upper()
        if est == "EN_PROCESO":
            en_proc += 1
        elif est in ("ERROR", "REINTENTO_2"):
            err_p += 1
        if est in ("PROGRAMADO", "PUBLICADO", "PUBLICADO_DIRECTO", "EN_PROCESO"):
            f_txt = str(r[2] if len(r) > 2 else "").strip()
            es_st = ("STORY" in str(r[1] if len(r) > 1 else "").upper() or '"STORY"' in str(r[6] if len(r) > 6 else "").upper())
            if f_txt:
                (stories_por_dia if es_st else muro_por_dia)[f_txt] = (stories_por_dia if es_st else muro_por_dia).get(f_txt, 0) + 1
    if en_proc:
        alertas.append(f"Programadas_IG: {en_proc} fila(s) atascadas en EN_PROCESO")
    if err_p:
        alertas.append(f"Programadas_IG: {err_p} fila(s) en ERROR/REINTENTO_2")
    hoy_es_str = ahora_es.strftime("%d/%m/%Y")
    if stories_por_dia.get(hoy_es_str, 0) > 1:
        alertas.append(f"Programadas_IG: {stories_por_dia[hoy_es_str]} Stories el mismo día ({hoy_es_str})")

    # 2. Cola_Reels
    rows_r = _leer_rango("'Cola_Reels'!A2:M")
    err_r = sum(1 for r in rows_r if len(r) > 12 and "ERROR" in str(r[12]).upper())
    if err_r:
        alertas.append(f"Cola_Reels: {err_r} reel(s) con ERROR")

    # 3. Historial_Historias_IG: comprobar fotos repetidas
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

    # 4. Salzillo_Indice
    rows_si = _leer_rango("'Salzillo_Indice'!H2:H")
    err_sz = sum(1 for r in rows_si if r and "ERROR_IA" in str(r[0]).upper())
    if err_sz >= 5:
        alertas.append(f"Salzillo_Indice: {err_sz} documentos pendientes en ERROR_IA_REINTENTAR")

    # 5. Frescura Auditoria_IG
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
                partes.append("Mistral=402_SIN_SALDO")
        except Exception:
            pass
    return " | ".join(partes)


def ejecutar_backup_sheet_7d() -> str:
    if not DRIVE_UPLOAD_URL:
        return "Sin DRIVE_UPLOAD_URL"
    try:
        r = requests.get(DRIVE_UPLOAD_URL, params={"cron": "backup7d"}, timeout=45)
        if r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            if d.get("ok"):
                return f"OK ({d.get('archivo', 'copia')} | purg={d.get('eliminados', 0)})"
            return f"Aviso: {d.get('error', 'sin detalle')}"
        return f"HTTP {r.status_code}"
    except Exception as e:
        return f"Error: {str(e)[:90]}"


def generar_diagnostico_ia(wf_fallos: list, alertas_colas: list, salud_ias: str) -> dict:
    if not wf_fallos and not alertas_colas:
        return {
            "estado": "OK",
            "resumen": "Todo el ecosistema opera con normalidad. Cero fallos en workflows y colas limpias.",
            "detalle_issue": "",
        }

    reglas_txt = ""
    reglas_path = os.path.join(ROOT, "REGLAS_SISTEMA.md")
    if os.path.exists(reglas_path):
        with open(reglas_path, "r", encoding="utf-8") as fh:
            reglas_txt = fh.read()[:3000]

    prompt = f"""Eres el Arquitecto Jefe de Sistemas auditando nuestro ecosistema de bots (GitHub + Google Sheets + Apps Script).
REGLAS INQUEBRANTABLES QUE JAMÁS SE PUEDEN EMPEORAR NI ROMPER:
{reglas_txt}

HALLAZGOS REALES DE HOY:
- Workflows fallidos en GitHub (últimas 36h): {json.dumps(wf_fallos, ensure_ascii=False)[:4500]}
- Alertas en Google Sheets / Colas: {json.dumps(alertas_colas, ensure_ascii=False)}
- Salud motores IA: {salud_ias}

TAREA: Explica con rigor y cero invención:
1. Qué ha fallado exactamente y cuál es su causa raíz real.
2. Qué mejora o corrección concreta recomiendas (solo si es segura y mejora el sistema sin romper nada).
3. Qué regla de REGLAS_SISTEMA.md protege este cambio.

DEVUELVE SOLO JSON:
{{
  "estado": "ALERTA" | "CRITICO",
  "titulo_corto": "Máx 70 caracteres",
  "resumen_1_linea": "Máx 220 caracteres para la hoja Auditor_Sistema",
  "explicacion_detallada_markdown": "### 1. Fallo detectado\\n...\\n### 2. Causa raíz\\n...\\n### 3. Mejora propuesta (segura)\\n...\\n### 4. Impacto y garantías\\n..."
}}"""

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("diagnostico.txt", prompt)
    # Llamada directa en texto usando los clientes de ia_comite
    res = ia_comite.analizar_documento_multimotor(prompt.encode("utf-8"), "text/plain", prompt_custom=prompt)
    if res and res.get("resumen_1_linea"):
        return {
            "estado": str(res.get("estado") or "ALERTA").upper(),
            "resumen": str(res.get("resumen_1_linea") or "")[:320],
            "detalle_issue": f"## {res.get('titulo_corto', 'Incidencia detectada')}\n\n{res.get('explicacion_detallada_markdown', '')}",
        }

    # Respaldo determinista sin IA si todos los motores fallaran
    partes = [f"Workflow {f['nombre']} ({f['conclusion']}): {f['extracto'][:220]}" for f in wf_fallos] + alertas_colas
    return {
        "estado": "CRITICO" if wf_fallos else "ALERTA",
        "resumen": " | ".join(partes)[:320],
        "detalle_issue": "### Fallos detectados automáticamente\n\n" + "\n\n".join(f"- {p}" for p in partes),
    }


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
            json={"title": tit, "body": cuerpo_md + "\n\n---\n*Generado por `auditor_sistema.py` sin modificar `main`.*"},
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
    print("  AUDITOR GLOBAL DEL ECOSISTEMA v1.0 (SOLO LECTURA + BACKUP)")
    print("==========================================================")

    asegurar_hoja_auditor()
    wf_res = auditar_workflows_github(ahora_utc)
    alertas_colas = auditar_hojas_y_colas(ahora_es)
    salud_ias = auditar_proveedores_ia()
    backup_res = ejecutar_backup_sheet_7d()

    diag = generar_diagnostico_ia(wf_res["fallos"], alertas_colas, salud_ias)
    wf_txt = ", ".join(f"{f['nombre']} ({f['conclusion']})" for f in wf_res["fallos"]) or "Ninguno (Todos OK)"
    colas_txt = " | ".join(alertas_colas) or "Sin incidencias"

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
            backup_res,
            diag["resumen"],
        ]]},
    ).execute()

    if diag["estado"] != "OK":
        gestionar_issue_github(diag["estado"], diag["resumen"], diag["detalle_issue"])

    print(f"-> Estado Global: [{diag['estado']}] | Fallos WF: {wf_txt}")
    print(f"-> Alertas Colas: {colas_txt}")
    print(f"-> Salud IAs: {salud_ias}")
    print(f"-> Backup 7D Sheets: {backup_res}")
    print(f"[FIN AUDITOR GLOBAL] Tiempo: {int(time.time() - t0)}s")


if __name__ == "__main__":
    main()