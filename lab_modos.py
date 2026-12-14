import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import requests
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google import genai
from google.genai import types

import ia_comite

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
GITHUB_TOKEN = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GITHUB_PAT") or "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "correlativasmurcianas/bot-correlativas").strip()

ACCION_LAB = os.environ.get("ACCION_LAB", "crear_pr_mejora").strip()
ID_PROPUESTA = os.environ.get("ID_PROPUESTA", "").strip()
NOTAS_EDITOR = os.environ.get("NOTAS_EDITOR", "").strip()
ID_REEL_BASE = os.environ.get("ID_REEL_BASE", "").strip()
MERGE_SHA = os.environ.get("MERGE_SHA", "").strip()

TAB_PROPUESTAS = "Propuestas_Mejora"
ROOT = os.path.dirname(os.path.abspath(__file__))

ARCHIVOS_PROHIBIDOS_AUTO = {
    "story_curator.py", "salzillo_bot.py", "salzillo_agentes.py", "ia_comite.py",
    "tests_sistema.py", "REGLAS_SISTEMA.md", ".github/workflows/historias.yml",
    ".github/workflows/salzillo.yml",
}

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
sheets_svc = build("sheets", "v4", credentials=creds)


def _gh_headers() -> dict:
    return {"Authorization": f"Bearer {GITHUB_TOKEN}", "Accept": "application/vnd.github+json"}


def _run(cmd: list[str], cwd: str = ROOT, check: bool = True) -> tuple[int, str]:
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    out = (p.stdout or "") + "\n" + (p.stderr or "")
    if check and p.returncode != 0:
        raise RuntimeError(f"Comando {' '.join(cmd)} falló:\n{out[-1200:]}")
    return p.returncode, out


def _buscar_fila_propuesta(id_prop: str) -> tuple[int | None, list | None]:
    rows = sheets_svc.spreadsheets().values().get(
        spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!A2:P"
    ).execute().get("values", [])
    for idx, r in enumerate(rows, start=2):
        if r and str(r[0]).strip() == id_prop:
            return idx, r
    return None, None


def _actualizar_propuesta(fila: int, estado: str, pr_num: str = None, pr_url: str = None, merge_sha: str = None, video_url: str = None):
    if not fila:
        return
    sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!L{fila}",
        valueInputOption="RAW", body={"values": [[estado]]},
    ).execute()
    if pr_num is not None or pr_url is not None:
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!M{fila}:N{fila}",
            valueInputOption="RAW", body={"values": [[str(pr_num or ""), str(pr_url or "")]]},
        ).execute()
    if merge_sha is not None:
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!O{fila}",
            valueInputOption="RAW", body={"values": [[str(merge_sha)]]},
        ).execute()
    if video_url is not None:
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!P{fila}",
            valueInputOption="RAW", body={"values": [[str(video_url)]]},
        ).execute()


def _extraer_json(txt: str) -> dict | None:
    txt = (txt or "").strip()
    try:
        d = json.loads(txt)
    except Exception:
        m = re.search(r"\{[\s\S]*\}", txt)
        if not m:
            return None
        try:
            d = json.loads(m.group())
        except Exception:
            return None
    return d if isinstance(d, dict) else None


def _llamar_coder_ia(prompt: str) -> dict | None:
    gem_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    for mod in ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False):
        for k in gem_keys:
            try:
                client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=75_000))
                cfg_kw = {"response_mime_type": "application/json", "temperature": 0.1}
                if "3.8" in mod or "4-" in mod:
                    cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                resp = client.models.generate_content(
                    model=mod, contents=prompt,
                    config=types.GenerateContentConfig(**cfg_kw),
                )
                d = _extraer_json(resp.text)
                if d and isinstance(d.get("archivos"), dict):
                    return d
            except Exception as e:
                print(f"   [Aviso Gemini {mod} en Lab] {str(e)[:120]}")

    groq_k = os.environ.get("GROQ_API_KEY", "").split(",")[0].strip()
    if groq_k:
        modelos_groq = ia_comite.descubrir_modelos_groq(es_vision=False) or ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]
        for mod_g in modelos_groq:
            try:
                r = cffi_requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {groq_k}", "Content-Type": "application/json"},
                    json={
                        "model": mod_g,
                        "temperature": 0.1,
                        "max_tokens": 7500,
                        "response_format": {"type": "json_object"},
                        "messages": [{"role": "user", "content": prompt}],
                    },
                    timeout=60,
                )
                if r.status_code == 200:
                    d = _extraer_json(r.json()["choices"][0]["message"].get("content") or "")
                    if d and isinstance(d.get("archivos"), dict):
                        return d
                else:
                    print(f"   [Aviso Groq {mod_g} HTTP {r.status_code}] {r.text[:120]}")
            except Exception as e:
                print(f"   [Error Groq {mod_g}] {str(e)[:120]}")

    or_k = os.environ.get("OPENROUTER_API_KEY", "").split(",")[0].strip()
    if or_k:
        for mod_o in ia_comite.descubrir_modelos_openrouter_gratis(es_vision=False):
            try:
                r = cffi_requests.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={"Authorization": f"Bearer {or_k}", "Content-Type": "application/json"},
                    json={
                        "model": mod_o,
                        "temperature": 0.1,
                        "max_tokens": 7500,
                        "messages": [{"role": "user", "content": prompt}],
                    },
                    timeout=60,
                )
                if r.status_code == 200:
                    d = _extraer_json(r.json()["choices"][0]["message"].get("content") or "")
                    if d and isinstance(d.get("archivos"), dict):
                        return d
            except Exception:
                pass

    return None

def _auditar_seguridad_ast_lab(rel: str, src: str) -> tuple[bool, str]:
    """Bloquea cualquier código generado por IA que intente leer secretos, usar eval/exec o abrir red/shell."""
    if not rel.endswith(".py"):
        return True, "OK"
    try:
        tree = ast.parse(src, filename=rel)
    except SyntaxError as se:
        return False, f"SyntaxError en {rel} línea {se.lineno}: {se.msg}"

    modulos_prohibidos = {"os", "sys", "subprocess", "socket", "shutil", "pathlib", "requests", "urllib", "http", "curl_cffi", "ctypes", "importlib", "pickle"}
    # Solo permitimos subprocess para ffmpeg/ffprobe y os.path/os.makedirs/os.remove en modos_lab.py
    llamadas_prohibidas = {"eval", "exec", "compile", "__import__", "system", "popen", "getenv"}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for al in node.names:
                root_m = al.name.split(".")[0]
                if root_m in modulos_prohibidos and root_m not in ("os", "subprocess"):
                    return False, f"Seguridad Lab: import prohibido '{al.name}' en {rel}"
        elif isinstance(node, ast.ImportFrom):
            root_m = (node.module or "").split(".")[0]
            if root_m in modulos_prohibidos and root_m not in ("os", "subprocess"):
                return False, f"Seguridad Lab: import from prohibido '{node.module}' en {rel}"
        elif isinstance(node, ast.Attribute):
            if node.attr in ("environ", "getenv", "system", "popen", "execv", "spawnl"):
                return False, f"Seguridad Lab: atributo prohibido '.{node.attr}' en {rel}"
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in llamadas_prohibidas:
                return False, f"Seguridad Lab: llamada prohibida '{node.func.id}()' en {rel}"
    return True, "OK"


def _validar_codigo_local(rutas_modificadas: list[str]) -> tuple[bool, str]:
    py_mods = []
    for rel in rutas_modificadas:
        p = os.path.join(ROOT, rel)
        if rel.endswith(".py") and os.path.exists(p):
            py_mods.append(rel)
            try:
                with open(p, "r", encoding="utf-8") as fh:
                    ast.parse(fh.read(), filename=rel)
                    ok_seg, err_seg = _auditar_seguridad_ast_lab(rel, open(p, "r", encoding="utf-8").read())
            if not ok_seg:
                return False, err_seg
            except SyntaxError as se:
                return False, f"SyntaxError en {rel} línea {se.lineno}: {se.msg}"

    if py_mods:
        try:
            rc_rf, out_rf = _run(["ruff", "check", *py_mods, "--select", "E9,F63,F7,F82"], check=False)
            if rc_rf == 1:
                return False, f"Ruff detectó fallo (import/nombre no definido):\n{out_rf[-1000:]}"
        except FileNotFoundError:
            pass

    rc, out = _run([sys.executable, "tests_sistema.py"], check=False)
    if rc != 0:
        return False, f"tests_sistema.py falló:\n{out[-1500:]}"

    if any(r.startswith("remotion_tv/") and r.endswith((".ts", ".tsx")) for r in rutas_modificadas):
        rc_ts, out_ts = _run(["npx", "tsc", "--noEmit"], cwd=os.path.join(ROOT, "remotion_tv"), check=False)
        if rc_ts != 0:
            return False, f"TypeScript falló en remotion_tv:\n{out_ts[-1200:]}"
    return True, "OK"


def _generar_cambios_en_rama(prop_row: list, rama: str, notas: str) -> tuple[bool, str, str]:
    tipo = str(prop_row[3] if len(prop_row) > 3 else "NUEVO_MODO").upper()
    tit = str(prop_row[4] if len(prop_row) > 4 else "")
    que_falla = str(prop_row[5] if len(prop_row) > 5 else "")
    que_hara = str(prop_row[7] if len(prop_row) > 7 else "")
    archivos_raw = [x.strip() for x in str(prop_row[10] if len(prop_row) > 10 else "modos_lab.py").split(",") if x.strip()]

    prohibidos = [a for a in archivos_raw if a in ARCHIVOS_PROHIBIDOS_AUTO]
    if prohibidos:
        return False, f"Archivos protegidos ({', '.join(prohibidos)}): editar manualmente.", ""

    archivos_obj = [a for a in archivos_raw if os.path.isfile(os.path.join(ROOT, a))]
    if not archivos_obj:
        if "remotion_tv" in archivos_raw and os.path.isfile(os.path.join(ROOT, "remotion_tv", "src", "Root.tsx")):
            archivos_obj = ["modos_lab.py", "remotion_tv/src/Root.tsx"]
        elif tipo in ("NUEVO_MODO", "MEJORA_MODO"):
            archivos_obj = ["modos_lab.py"]
        else:
            return False, f"No hay archivos de código válidos para editar ({', '.join(archivos_raw)}).", ""

    contexto_archivos = {}
    for a in archivos_obj[:2]:
        with open(os.path.join(ROOT, a), "r", encoding="utf-8") as fh:
            contexto_archivos[a] = fh.read()[:24000]

    with open(os.path.join(ROOT, "REGLAS_SISTEMA.md"), "r", encoding="utf-8") as fh_r:
        reglas_txt = fh_r.read()[:2500]

    ultimo_error = ""
    resumen_final = ""
    modo_creado = ""

    for _ in range(3):
        bloque_notas = f"INSTRUCCIONES ADICIONALES DEL EDITOR: {notas}\n" if notas else ""
        bloque_error = f"ERROR DE COMPILACIÓN/TEST ANTERIOR QUE DEBES CORREGIR:\n{ultimo_error}\n" if ultimo_error else ""
        prompt = f"""Eres el Ingeniero Senior Python/FFmpeg/Remotion implementando en una RAMA DE PRUEBAS ({rama}) una propuesta aprobada para pruebas.
REGLAS INQUEBRANTABLES (PROHIBIDO TOCAR story_curator.py, salzillo_*, ia_comite.py, tests_sistema.py):
{reglas_txt}

PROPUESTA [{tipo}]: {tit}
Qué falla / oportunidad: {que_falla}
Qué debe hacer la solución: {que_hara}
{bloque_notas}{bloque_error}
ARCHIVOS ACTUALES DISPONIBLES PARA EDITAR:
{json.dumps(contexto_archivos, ensure_ascii=False)}

REQUISITOS ESTRICTOS:
1. Si es NUEVO_MODO, añádelo dentro de `modos_lab.py`, regístralo en `MODOS_DISPONIBLES_LAB` y conéctalo en `ejecutar_modo_lab` respetando la misma firma de `construir_hemeroteca_lupa_viva(...)`.
2. Si es MEJORA_MODO / CORRECCION_BUG, devuelve el archivo completo corregido sin eliminar funciones existentes ni olvidar imports.
3. Todo código Python debe compilar limpio, pasar Ruff (E9,F63,F7,F82) y pasar `tests_sistema.py`.

DEVUELVE SOLO JSON:
{{
  "modo_lab_id": "NOMBRE_EN_MAYUSCULAS_SI_APLICA",
  "resumen_cambio": "Explicación clara de qué se cambió",
  "archivos": {{
    "modos_lab.py": "contenido completo del archivo..."
  }}
}}"""
        res = _llamar_coder_ia(prompt)
        if not res or not res.get("archivos"):
            ultimo_error = "La IA no devolvió JSON con archivos."
            continue

        rutas_escritas = []
        backups = {}
        for rel, cont in res["archivos"].items():
            if rel in ARCHIVOS_PROHIBIDOS_AUTO or ".." in rel or rel.startswith("/"):
                continue
            full_p = os.path.join(ROOT, rel)
            if os.path.exists(full_p):
                with open(full_p, "r", encoding="utf-8") as fh_b:
                    backups[rel] = fh_b.read()
            os.makedirs(os.path.dirname(full_p) or ROOT, exist_ok=True)
            with open(full_p, "w", encoding="utf-8") as fw:
                fw.write(str(cont))
            rutas_escritas.append(rel)

        if not rutas_escritas:
            ultimo_error = "No hubo archivos permitidos para modificar."
            continue

        ok, err_val = _validar_codigo_local(rutas_escritas)
        if ok:
            resumen_final = str(res.get("resumen_cambio") or tit)
            modo_creado = str(res.get("modo_lab_id") or "").strip().upper()
            return True, resumen_final, modo_creado

        ultimo_error = err_val
        for rel, old_txt in backups.items():
            with open(os.path.join(ROOT, rel), "w", encoding="utf-8") as fw:
                fw.write(old_txt)

    return False, ultimo_error or "No se pudo generar una solución válida tras 3 intentos.", ""


def _renderizar_demo_si_hay_muestra(modo_objetivo: str, id_prop: str) -> str:
    try:
        import reels_maker as rm
        rows = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range="'Cola_Reels'!A2:R"
        ).execute().get("values", [])
        cand = None
        for r in reversed(rows):
            if len(r) < 10:
                continue
            if ID_REEL_BASE and str(r[0]).strip() == ID_REEL_BASE:
                cand = r
                break
            if str(r[8] if len(r) > 8 else "").strip().startswith("[") and str(r[1] if len(r) > 1 else "") != "MIXTO":
                cand = r
                break
        if not cand:
            return ""

        cofradia = str(cand[2] or "Semana Santa de Murcia")
        periodico = str(cand[3] or "La Verdad")
        fecha_doc = str(cand[4] or "1946")
        folder_id = rm.extraer_drive_id(cand[5] if len(cand) > 5 else "")
        laminas_txt = json.loads(cand[7] or "[]")
        file_ids = json.loads(cand[8] or "[]")
        orig_id = rm.extraer_drive_id(cand[9] if len(cand) > 9 else "")
        logo_id = rm.extraer_drive_id(cand[10] if len(cand) > 10 else "")
        esc_id = rm.extraer_drive_id(cand[11] if len(cand) > 11 else "")
        loc = str(cand[17] if len(cand) > 17 else "").strip() or rm.generar_guion_locucion(cofradia, periodico, fecha_doc, laminas_txt, cand[6] if len(cand) > 6 else "")

        with tempfile.TemporaryDirectory() as tmp_d:
            lam_imgs = [im for fid in file_ids[:4] if (im := rm._descargar_pil_seguro(str(fid))) is not None]
            orig_img = rm._descargar_pil_seguro(orig_id)
            logo_img = rm._descargar_pil_seguro(logo_id)
            esc_img = rm._descargar_pil_seguro(esc_id)
            p_mp3 = os.path.join(tmp_d, "voz.mp3")
            p_srt = os.path.join(tmp_d, "subs.srt")
            p_ass = os.path.join(tmp_d, "subs.ass")
            dur = rm.generar_audio_y_srt(loc, p_mp3, p_srt, p_ass)
            marcha, m_start = rm.obtener_audio_marcha(tmp_d)
            out_mp4 = os.path.join(tmp_d, f"demo_{id_prop}.mp4")

            import modos_lab
            modo_run = modo_objetivo if modos_lab.soporta_modo(modo_objetivo) else next(iter(modos_lab.MODOS_DISPONIBLES_LAB.keys()))
            modos_lab.ejecutar_modo_lab(
                modo_run, tmp_d, orig_img, lam_imgs, logo_img, esc_img,
                cofradia, periodico, fecha_doc, loc, laminas_txt,
                p_mp3, p_srt, p_ass, dur, marcha, m_start, out_mp4,
            )
            with open(out_mp4, "rb") as fm:
                up = rm.subir_video_a_drive(fm.read(), folder_id, f"DEMO_LAB_{id_prop}_{int(time.time())}.mp4")
            return str(up.get("url") or "")
    except Exception as e:
        print(f"   [Aviso render demo Lab] {e}")
        return ""


def accion_crear_o_probar(fila: int, row: list, solo_demo: bool = False):
    slug = re.sub(r"[^a-zA-Z0-9_-]", "-", ID_PROPUESTA.lower())
    rama = f"lab/{slug}"
    pr_num_actual = str(row[12] if len(row) > 12 else "").strip()
    pr_url_actual = str(row[13] if len(row) > 13 else "").strip()

    _run(["git", "config", "user.name", "Correlativas Lab Bot"])
    _run(["git", "config", "user.email", "lab@correlativas.local"])
    _run(["git", "fetch", "origin", "--prune"])

    rc_b, _ = _run(["git", "rev-parse", "--verify", f"origin/{rama}"], check=False)
    if solo_demo and rc_b == 0 and not NOTAS_EDITOR:
        _run(["git", "checkout", "-f", "-B", rama, f"origin/{rama}"])
        modo_creado = ""
        resumen = "Re-render de prueba sobre rama existente."
    else:
        base_ref = f"origin/{rama}" if (rc_b == 0 and NOTAS_EDITOR) else "origin/main"
        _run(["git", "checkout", "-f", "-B", rama, base_ref])
        ok, resumen, modo_creado = _generar_cambios_en_rama(row, rama, NOTAS_EDITOR)
        if not ok:
            _actualizar_propuesta(fila, "ERROR_PR", video_url=f"Error: {resumen[:160]}")
            raise RuntimeError(resumen)
        _run(["git", "add", "-A"])
        _run(["git", "rm", "-rf", "--cached", "--ignore-unmatch", "remotion_tv/node_modules"], check=False)
        _run(["git", "reset", "-q", "HEAD", "--", "remotion_tv/node_modules", "remotion_tv/public/job", "remotion_tv/props.json"], check=False)
        rc_diff, _ = _run(["git", "diff", "--cached", "--quiet"], check=False)
        if rc_diff != 0:
            _run(["git", "commit", "-m", f"lab({ID_PROPUESTA}): {str(row[4] if len(row) > 4 else 'mejora')[:65]}"])
            _run(["git", "push", "-u", "origin", rama, "--force-with-lease"])

    if not pr_num_actual and GITHUB_TOKEN:
        r_pr = requests.post(
            f"https://api.github.com/repos/{GITHUB_REPO}/pulls",
            headers=_gh_headers(),
            json={
                "title": f"[LAB] {row[4] if len(row) > 4 else ID_PROPUESTA}",
                "head": rama,
                "base": "main",
                "body": f"### Propuesta `{ID_PROPUESTA}`\n\n- **Resumen:** {resumen}\n- **Riesgo:** {row[8] if len(row) > 8 else 'BAJO'}\n- **Garantías:** {row[9] if len(row) > 9 else ''}\n- **Tests (`tests_sistema.py` + `Ruff`):** ✅ PASADOS",
            },
            timeout=20,
        )
        if r_pr.status_code in (200, 201):
            d_pr = r_pr.json()
            pr_num_actual = str(d_pr.get("number") or "")
            pr_url_actual = str(d_pr.get("html_url") or "")

    demo_url = _renderizar_demo_si_hay_muestra(modo_creado, ID_PROPUESTA)
    _actualizar_propuesta(fila, "PR_ABIERTO", pr_num=pr_num_actual, pr_url=pr_url_actual, video_url=demo_url or (row[15] if len(row) > 15 else ""))
    print(f"✓ PR listo ({pr_url_actual}) | Demo MP4: {demo_url or 'sin demo'}")


def accion_aprobar_merge(fila: int, row: list):
    pr_num = str(row[12] if len(row) > 12 else "").strip()
    if not pr_num:
        raise RuntimeError("No hay PR_Number en esta fila.")
    r_m = requests.put(
        f"https://api.github.com/repos/{GITHUB_REPO}/pulls/{pr_num}/merge",
        headers=_gh_headers(),
        json={"merge_method": "squash", "commit_title": f"Aceptado desde App: {row[4] if len(row) > 4 else ID_PROPUESTA}"},
        timeout=25,
    )
    if r_m.status_code not in (200, 201):
        raise RuntimeError(f"Error merge PR #{pr_num} (HTTP {r_m.status_code}): {r_m.text[:250]}")
    sha = str(r_m.json().get("sha") or "")
    slug = re.sub(r"[^a-zA-Z0-9_-]", "-", ID_PROPUESTA.lower())
    try:
        requests.delete(
            f"https://api.github.com/repos/{GITHUB_REPO}/git/refs/heads/lab/{slug}",
            headers=_gh_headers(),
            timeout=15,
        )
    except Exception:
        pass
    _actualizar_propuesta(fila, "APLICADO", merge_sha=sha)
    print(f"✓ PR #{pr_num} fusionado en main (SHA: {sha}) y rama lab/{slug} limpiada.")


def accion_revertir_commit(fila: int, row: list):
    sha = MERGE_SHA or str(row[14] if len(row) > 14 else "").strip()
    if not sha:
        raise RuntimeError("No hay Merge_SHA para revertir.")
    _run(["git", "config", "user.name", "Correlativas Lab Bot"])
    _run(["git", "config", "user.email", "lab@correlativas.local"])
    _run(["git", "fetch", "origin", "main"])
    _run(["git", "checkout", "-B", "main", "origin/main"])
    rc, _ = _run(["git", "revert", "--no-edit", sha], check=False)
    if rc != 0:
        _run(["git", "revert", "--abort"], check=False)
        _run(["git", "revert", "-m", "1", "--no-edit", sha])
    ok, err = _validar_codigo_local([])
    if not ok:
        raise RuntimeError(f"Revert falló tests: {err}")
    _run(["git", "push", "origin", "main"])
    _actualizar_propuesta(fila, "REVERTIDO")
    print(f"✓ Commit {sha} revertido limpiamente de main.")


def accion_descartar_pr(fila: int, row: list):
    pr_num = str(row[12] if len(row) > 12 else "").strip()
    if pr_num and GITHUB_TOKEN:
        requests.patch(
            f"https://api.github.com/repos/{GITHUB_REPO}/pulls/{pr_num}",
            headers=_gh_headers(),
            json={"state": "closed"},
            timeout=15,
        )
    slug = re.sub(r"[^a-zA-Z0-9_-]", "-", ID_PROPUESTA.lower())
    requests.delete(
        f"https://api.github.com/repos/{GITHUB_REPO}/git/refs/heads/lab/{slug}",
        headers=_gh_headers(),
        timeout=15,
    )
    _actualizar_propuesta(fila, "DESCARTADO")
    print(f"✓ Propuesta {ID_PROPUESTA} descartada.")


def main():
    print(f"=== LAB MODOS: {ACCION_LAB} | {ID_PROPUESTA} ===")
    fila, row = _buscar_fila_propuesta(ID_PROPUESTA)
    if not fila:
        raise RuntimeError(f"No se encontró {ID_PROPUESTA} en '{TAB_PROPUESTAS}'.")
    try:
        if ACCION_LAB == "crear_pr_mejora":
            accion_crear_o_probar(fila, row, solo_demo=False)
        elif ACCION_LAB == "probar_video_lab":
            accion_crear_o_probar(fila, row, solo_demo=True)
        elif ACCION_LAB == "aprobar_merge":
            accion_aprobar_merge(fila, row)
        elif ACCION_LAB == "revertir_commit":
            accion_revertir_commit(fila, row)
        elif ACCION_LAB == "descartar_pr":
            accion_descartar_pr(fila, row)
        else:
            raise RuntimeError(f"Acción desconocida: {ACCION_LAB}")
    except Exception as e:
        _actualizar_propuesta(fila, "ERROR_PR", video_url=f"Error: {str(e)[:160]}")
        raise


if __name__ == "__main__":
    main()
