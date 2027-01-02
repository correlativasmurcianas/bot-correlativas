from __future__ import annotations

import ast
import importlib
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.parse
from typing import Any

import ia_comite
import notificador
import requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload
from PIL import Image

try:
    from ecosistema_contratos import redactar_secretos as _redactar_secretos_ec
except Exception:
    _redactar_secretos_ec = None

pymupdf: Any = None
try:
    import pymupdf as _pymupdf

    pymupdf = _pymupdf
except Exception as e:
    print(f"   [lab_modos L38] {type(e).__name__}: {str(e)[:60]}")

if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
GITHUB_TOKEN = (
    os.environ.get("GITHUB_PAT")
    or os.environ.get("GH_PAT")
    or os.environ.get("GITHUB_TOKEN")
    or ""
).strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "correlativasmurcianas/bot-correlativas").strip()
GITHUB_API_VERSION = "2026-03-10"
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()

MAX_CHARS_ARCHIVO_OBJ = 180_000
MAX_CHARS_CONTEXTO_TOTAL = 11_500
MAX_CHARS_ARCHIVO_ENTERO_PROMPT = 10_000
UMBRAL_MODO_PARCHES_CHARS = 10_000
MAX_TIEMPO_JOB_S = 780

ACCION_LAB = os.environ.get("ACCION_LAB", "crear_pr_mejora").strip()
ID_PROPUESTA = os.environ.get("ID_PROPUESTA", "").strip()
NOTAS_EDITOR = os.environ.get("NOTAS_EDITOR", "").strip()
ID_REEL_BASE = os.environ.get("ID_REEL_BASE", "").strip()
MERGE_SHA = os.environ.get("MERGE_SHA", "").strip()

TAB_PROPUESTAS = "Propuestas_Mejora"
TAB_CONTROL_LEGADO = "Control_Legado"
ROOT = os.path.dirname(os.path.abspath(__file__))
PLUGINS_DIR = "modos_lab_plugins"
PLANTILLA_LIMPIA_PLUGIN = "prensa_macro_doc.py"
CARPETA_SANDBOX = "LAB_SANDBOX_PRUEBAS"
PREFIJO_NO_APLICA = "NO_APLICA_ARCHIVOS:"

_APPS_SCRIPT_HOSTS_OK = frozenset({"script.google.com", "script.googleusercontent.com"})
_STOP_TOKENS_SLICE = frozenset(
    {
        "para", "como", "esta", "este", "esto", "pero", "sobre", "entre", "desde",
        "hasta", "solo", "todo", "toda", "todos", "todas", "tiene", "hacer", "puede",
        "error", "fallo", "mejora", "propuesta", "archivo", "codigo", "funcion",
        "true", "false", "none", "self", "return", "import", "from", "with", "async",
    }
)

# NO modificar sin sincronizar exactamente con auditor_sistema.py y watchdog_autofix.py (tests_sistema.py)
ARCHIVOS_PROHIBIDOS_AUTO = {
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

_HTTP = requests.Session()
sheets_svc: Any = None
drive_svc: Any = None


class PropuestaNoAplicableError(RuntimeError):
    """Propuesta RADAR_* que apunta a archivos inexistentes en este repositorio."""


def _normalizar_lista_archivos(raw: object) -> list[str]:
    salida: list[str] = []
    for item in str(raw or "").split(","):
        limpio = re.sub(r"^(?:\./)+", "", item.strip().replace("\\", "/"))
        if limpio and limpio not in salida:
            salida.append(limpio)
    return salida


def _es_ruta_local_segura(rel: str) -> bool:
    if not rel or rel.startswith("/") or ".." in rel.split("/"):
        return False
    return os.path.isfile(os.path.join(ROOT, rel))


def _es_url_apps_script_segura(url: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(str(url or "").strip())
    except ValueError:
        return False
    return (
        parsed.scheme.lower() == "https"
        and (parsed.hostname or "").lower() in _APPS_SCRIPT_HOSTS_OK
        and parsed.username is None
        and parsed.password is None
    )


def _extraer_tokens_busqueda(*textos: str) -> set[str]:
    tokens: set[str] = set()
    for txt in textos:
        norm = "".join(
            c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn"
        ).lower()
        for tok in re.findall(r"[a-z0-9_]{4,}", norm):
            if tok not in _STOP_TOKENS_SLICE and not tok.isdigit():
                tokens.add(tok)
                for sub in tok.split("_"):
                    if len(sub) >= 4 and sub not in _STOP_TOKENS_SLICE:
                        tokens.add(sub)
    return tokens


def _lineas_citadas_en_consulta(consulta_txt: str) -> set[int]:
    """Extrae números de línea citados en el error ('line 183', 'línea 183', '.py:183', 'L183')."""
    nums: set[int] = set()
    for m in re.finditer(r"(?:\bl[ií]nea\s+|\bline\s+|\.py:|\bL)(\d{1,5})\b", consulta_txt, re.I):
        n = int(m.group(1))
        if 1 <= n <= 100_000:
            nums.add(n)
    return nums


def _construir_vista_archivo_inteligente(
    rel: str, raw: str, consulta_txt: str, budget_chars: int
) -> str:
    """Devuelve archivo entero si cabe o solo cabecera + índice + bloques AST/ventanas relevantes."""
    if len(raw) <= min(budget_chars, MAX_CHARS_ARCHIVO_ENTERO_PROMPT):
        return raw

    lineas = raw.splitlines()
    tokens = _extraer_tokens_busqueda(consulta_txt, os.path.basename(rel))
    lineas_citadas = _lineas_citadas_en_consulta(consulta_txt)
    partes: list[str] = []
    usado = 0

    def _agregar(etiqueta: str, bloque: str) -> bool:
        nonlocal usado
        trozo = f"# --- {etiqueta} ---\n{bloque}\n"
        if usado + len(trozo) > budget_chars:
            libre = budget_chars - usado - 80
            if libre < 250:
                return False
            trozo = f"# --- {etiqueta} (recortado) ---\n{bloque[:libre]}\n"
        partes.append(trozo)
        usado += len(trozo)
        return True

    # 1) Cabecera (imports / constantes globales)
    cab = "\n".join(lineas[:85])[: min(2600, budget_chars // 4)]
    _agregar(f"CABECERA L1-L{min(85, len(lineas))}", cab)

    if rel.endswith(".py"):
        try:
            tree = ast.parse(raw, filename=rel)
            outline: list[str] = []
            bloques: list[tuple[int, int, int, str]] = []
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    ini = max(1, int(getattr(node, "lineno", 1)))
                    fin = max(ini, int(getattr(node, "end_lineno", ini)))
                    outline.append(f"L{ini}-L{fin}: {type(node).__name__.replace('Def', '')} {node.name}")
                    seg = "\n".join(lineas[ini - 1 : fin])
                    seg_low = seg.lower()
                    nom_low = node.name.lower()
                    score = sum(8 for t in tokens if t in nom_low) + sum(1 for t in tokens if t in seg_low)
                    # Bonus si el bloque coincide con una línea citada en el error anterior
                    if any(ini <= ln <= fin for ln in lineas_citadas):
                        score += 60
                    if f"line {ini}" in consulta_txt.lower() or node.name in consulta_txt:
                        score += 20
                    bloques.append((score, ini, fin, seg))

            if outline:
                _agregar("INDICE DE SIMBOLOS", "\n".join(outline)[:1800])

            bloques.sort(key=lambda x: (-x[0], x[1]))
            elegidos: list[tuple[int, int, str]] = []
            for sc, ini, fin, seg in bloques:
                if sc <= 0 and elegidos:
                    continue
                if usado >= budget_chars - 300:
                    break
                ini_mostrado = ini
                if len(seg) > max(1200, budget_chars - usado):
                    seg_lineas = seg.splitlines()
                    citadas_bloque = [ln for ln in lineas_citadas if ini <= ln <= fin]
                    if citadas_bloque:
                        ln_ref = min(citadas_bloque, key=lambda x: abs(x - ini))
                        offset = max(0, min(ln_ref - ini - 15, len(seg_lineas) - 1))
                        seg_lineas = seg_lineas[offset:]
                        ini_mostrado = ini + offset
                    seg = "\n".join(seg_lineas)[: max(800, budget_chars - usado - 120)]
                if _agregar(f"BLOQUE L{ini_mostrado}-L{fin} (score={sc})", seg):
                    elegidos.append((ini, fin, seg))
                if len(elegidos) >= 6:
                    break
            if elegidos:
                return "\n".join(partes)
        except SyntaxError:
            pass

    # Fallback para TSX / TS / YAML / HTML o Python con sintaxis rota
    puntuadas: list[tuple[int, int]] = []
    for idx, lin in enumerate(lineas):
        ll = lin.lower()
        sc = sum(1 for t in tokens if t in ll)
        if sc > 0:
            puntuadas.append((sc, idx))
    for ln in lineas_citadas:
        if 1 <= ln <= len(lineas):
            puntuadas.append((999, ln - 1))
    puntuadas.sort(key=lambda x: (-x[0], x[1]))

    rangos: list[tuple[int, int]] = []
    for _, idx in puntuadas[:12]:
        a = max(0, idx - 40)
        b = min(len(lineas), idx + 45)
        if any(a <= rb and b >= ra for ra, rb in rangos):
            continue
        rangos.append((a, b))
        _agregar(f"VENTANA L{a + 1}-L{b}", "\n".join(lineas[a:b]))
        if usado >= budget_chars - 300:
            break

    if not rangos:
        _agregar("FINAL DEL ARCHIVO", "\n".join(lineas[-110:]))
    return "\n".join(partes)


def _get_services() -> tuple[Any, Any]:
    global sheets_svc, drive_svc
    if sheets_svc is None or drive_svc is None:
        if not SA_KEY_RAW:
            raise RuntimeError("Falta la variable de entorno GCP_SA_KEY.")
        sa_key_json = json.loads(SA_KEY_RAW)
        creds = service_account.Credentials.from_service_account_info(
            sa_key_json,
            scopes=[
                "https://www.googleapis.com/auth/spreadsheets",
                "https://www.googleapis.com/auth/drive.readonly",
            ],
        )
        sheets_svc = build("sheets", "v4", credentials=creds, cache_discovery=False)
        drive_svc = build("drive", "v3", credentials=creds, cache_discovery=False)
    return sheets_svc, drive_svc


def _leer_archivo_utf8(rel: str) -> str:
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh:
        return fh.read()


def _log_seguro(msg: object) -> str:
    s = str(msg)
    if _redactar_secretos_ec is not None:
        s = _redactar_secretos_ec(s)
    if WEBAPP_SECRET and len(WEBAPP_SECRET) >= 6:
        s = s.replace(WEBAPP_SECRET, "***")
    if GITHUB_TOKEN and len(GITHUB_TOKEN) >= 8:
        s = s.replace(GITHUB_TOKEN, "***")
    return s


def _avisar_seguro(titulo: str, cuerpo: str) -> None:
    try:
        notificador.enviar_aviso(titulo, _log_seguro(cuerpo))
    except Exception as e:
        print(f"   [Aviso notificador] {_log_seguro(e)[:120]}")


def _sheets_exec_lab(req: Any) -> Any:
    for intento in range(3):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 2:
                espera = 4 * (intento + 1)
                print(f"   [Sheets Lab HTTP {e.resp.status}] Reintentando en {espera}s...")
                time.sleep(espera)
                continue
            raise
        except (requests.exceptions.RequestException, TimeoutError, OSError):
            if intento < 2:
                time.sleep(4 * (intento + 1))
                continue
            raise
    return {}


def _gh_headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": GITHUB_API_VERSION,
        "User-Agent": "Correlativas-Lab-Modos/4.6",
    }


def _validar_repo_github() -> str:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", GITHUB_REPO):
        raise RuntimeError(f"GITHUB_REPOSITORY inválido: {GITHUB_REPO!r}")
    return GITHUB_REPO


def _run(cmd: list[str], cwd: str = ROOT, check: bool = True, timeout_s: int = 120) -> tuple[int, str]:
    cmd_exec = list(cmd)
    if cmd_exec and not os.path.isabs(cmd_exec[0]):
        res_bin = shutil.which(cmd_exec[0])
        if res_bin:
            cmd_exec[0] = res_bin
    try:
        p = subprocess.run(cmd_exec, cwd=cwd, capture_output=True, text=True, timeout=timeout_s)
        out = (p.stdout or "") + "\n" + (p.stderr or "")
        if check and p.returncode != 0:
            raise RuntimeError(f"Comando {' '.join(cmd)} falló:\n{_log_seguro(out[-1200:])}")
        return p.returncode, out
    except subprocess.TimeoutExpired as exc:
        msg = f"TIMEOUT ({timeout_s}s) en comando: {' '.join(cmd)}"
        if check:
            raise RuntimeError(msg) from exc
        return 124, msg


def _slug_modo(texto: str) -> str:
    norm = "".join(c for c in unicodedata.normalize("NFD", str(texto or "")) if unicodedata.category(c) != "Mn")
    slug = re.sub(r"[^a-z0-9]+", "_", norm.lower()).strip("_")
    return slug[:36].strip("_") or "modo_lab_custom"


def _sanear_modo_id(raw: str, fallback: str = "MODO_LAB_CUSTOM") -> str:
    norm = "".join(c for c in unicodedata.normalize("NFD", str(raw or fallback)) if unicodedata.category(c) != "Mn")
    mid = re.sub(r"[^A-Z0-9_]", "_", norm.upper()).strip("_")
    mid = re.sub(r"_+", "_", mid)
    if len(mid) < 4:
        mid = f"MODO_{mid}" if mid else fallback
    return mid[:48].strip("_")


def _leer_modo_id_de_plugin(ruta_plugin: str) -> str:
    if not ruta_plugin or not os.path.isfile(ruta_plugin):
        return ""
    try:
        with open(ruta_plugin, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=ruta_plugin)
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if (
                        isinstance(tgt, ast.Name)
                        and tgt.id == "MODO_ID"
                        and isinstance(node.value, ast.Constant)
                        and isinstance(node.value.value, str)
                    ):
                        return node.value.value.strip()
    except Exception as e:
        print(f"   [lab_modos L397] {type(e).__name__}: {str(e)[:60]}")
    return ""


def _es_modo_legado_activo() -> bool:
    try:
        s_svc, _ = _get_services()
        resp = _sheets_exec_lab(
            s_svc.spreadsheets().values().get(
                spreadsheetId=SHEET_ID, range=f"'{TAB_CONTROL_LEGADO}'!A2:G"
            )
        )
        rows = resp.get("values", []) if isinstance(resp, dict) else []
        if not rows or not isinstance(rows[-1], list):
            return False
        return str(rows[-1][2] if len(rows[-1]) > 2 else "").strip().upper() == "LEGADO_ACTIVO"
    except Exception:
        return False


def _buscar_fila_propuesta(id_prop: str) -> tuple[int | None, list[Any] | None]:
    s_svc, _ = _get_services()
    resp = _sheets_exec_lab(
        s_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!A2:P"
        )
    )
    rows = resp.get("values", []) if isinstance(resp, dict) else []
    for idx, r in enumerate(rows, start=2):
        if isinstance(r, list) and r and str(r[0]).strip() == id_prop:
            return idx, r
    return None, None


def _buscar_primera_propuesta_pendiente() -> tuple[str, int | None, list[Any] | None]:
    s_svc, _ = _get_services()
    resp = _sheets_exec_lab(
        s_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!A2:P"
        )
    )
    rows = resp.get("values", []) if isinstance(resp, dict) else []
    for idx, r in enumerate(rows, start=2):
        if not isinstance(r, list) or not r:
            continue
        pid = str(r[0]).strip()
        if not pid:
            continue
        est = str(r[11] if len(r) > 11 else "PROPUESTA").strip().upper()
        if est in ("", "PROPUESTA"):
            return pid, idx, r
    return "", None, None


def _actualizar_propuesta(
    fila: int,
    estado: str,
    pr_num: str | None = None,
    pr_url: str | None = None,
    merge_sha: str | None = None,
    video_url: str | None = None,
) -> None:
    if not fila:
        return
    s_svc, _ = _get_services()
    _sheets_exec_lab(
        s_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_PROPUESTAS}'!L{fila}",
            valueInputOption="RAW",
            body={"values": [[estado]]},
        )
    )
    if pr_num is not None or pr_url is not None:
        _sheets_exec_lab(
            s_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_PROPUESTAS}'!M{fila}:N{fila}",
                valueInputOption="RAW",
                body={"values": [[str(pr_num or ""), str(pr_url or "")]]},
            )
        )
    if merge_sha is not None:
        _sheets_exec_lab(
            s_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_PROPUESTAS}'!O{fila}",
                valueInputOption="RAW",
                body={"values": [[str(merge_sha)]]},
            )
        )
    if video_url is not None:
        _sheets_exec_lab(
            s_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_PROPUESTAS}'!P{fila}",
                valueInputOption="RAW",
                body={"values": [[str(video_url)]]},
            )
        )


def _eliminar_demo_drive(url_o_id: object) -> None:
    val = str(url_o_id or "").strip()
    if not val or not DRIVE_UPLOAD_URL or "http" not in val:
        return
    if not _es_url_apps_script_segura(DRIVE_UPLOAD_URL):
        print("   [Aviso autolimpieza Drive] DRIVE_UPLOAD_URL fuera de allowlist Apps Script.")
        return
    try:
        pay: dict[str, str] = {"accion": "eliminar_archivo", "url": val}
        if WEBAPP_SECRET:
            pay["secret"] = WEBAPP_SECRET
        resp = _HTTP.post(DRIVE_UPLOAD_URL, json=pay, allow_redirects=False, timeout=20)
        if resp.status_code in (301, 302, 303):
            loc = str(resp.headers.get("Location") or "").strip()
            if _es_url_apps_script_segura(loc):
                _HTTP.get(loc, allow_redirects=False, timeout=15)
        print(f"   🗑️ Autolimpieza Drive: borrado demo anterior ({val[:60]})")
    except Exception as e:
        print(f"   [Aviso autolimpieza Drive] {_log_seguro(e)[:120]}")


def _respuesta_ia_valida(d: dict[str, Any] | None) -> bool:
    if not isinstance(d, dict):
        return False
    arch = d.get("archivos")
    parc = d.get("parches")
    return (isinstance(arch, dict) and len(arch) > 0) or (isinstance(parc, dict) and len(parc) > 0)


def _desescapar_saltos_parche(texto: str) -> str:
    """Convierte saltos escapados literalmente (\\n, \\r, \\t) en saltos reales."""
    return (
        texto.replace("\\r\\n", "\n")
        .replace("\\n", "\n")
        .replace("\\r", "\r")
        .replace("\\t", "\t")
    )


def _aplicar_parches_texto(original: str, parches: object) -> tuple[bool, str, str]:
    if not isinstance(parches, list) or not parches:
        return False, "", "Lista de parches vacía o inválida."
    nuevo = original
    for idx, p in enumerate(parches, start=1):
        if not isinstance(p, dict):
            return False, "", f"Parche #{idx} no es un objeto."
        buscar = p.get("buscar")
        reemplazar = p.get("reemplazar")
        if not isinstance(buscar, str) or not buscar or not isinstance(reemplazar, str):
            return False, "", f"Parche #{idx} requiere 'buscar' (no vacío) y 'reemplazar' (string)."
        # Primero se prueba la coincidencia exacta (puede contener \\n legítimos dentro de un string Python).
        # Si no coincide, se prueba con las secuencias escapadas convertidas en saltos reales.
        candidatos = [buscar]
        buscar_unesc = _desescapar_saltos_parche(buscar)
        if buscar_unesc != buscar:
            candidatos.append(buscar_unesc)
        usar_buscar = ""
        for cand in candidatos:
            occ = nuevo.count(cand)
            if occ > 1:
                return False, "", f"Parche #{idx} es ambiguo ({occ} coincidencias): {buscar[:80]!r}"
            if occ == 1:
                usar_buscar = cand
                break
        if not usar_buscar:
            return False, "", f"Parche #{idx} no coincide con el archivo: {buscar[:80]!r}"
        reemplazar_ok = reemplazar if usar_buscar == buscar else _desescapar_saltos_parche(reemplazar)
        nuevo = nuevo.replace(usar_buscar, reemplazar_ok, 1)
    if nuevo == original:
        return False, "", "Los parches no producen ningún cambio real (buscar == reemplazar)."
    return True, nuevo, "OK"


def _auditar_seguridad_ast_lab(rel: str, src: str) -> tuple[bool, str]:
    if not rel.endswith(".py"):
        return True, "OK"
    try:
        tree = ast.parse(src, filename=rel)
    except SyntaxError as se:
        return False, f"SyntaxError en {rel} línea {se.lineno}: {se.msg}"

    es_plugin = rel.startswith(f"{PLUGINS_DIR}/") or rel == "modos_lab.py"
    modulos_prohibidos = {
        "socket", "shutil", "pathlib", "requests", "urllib", "http",
        "httpx", "aiohttp", "dotenv", "ftplib", "smtplib", "paramiko", "pty", "signal",
        "curl_cffi", "ctypes", "importlib", "pickle", "subprocess", "builtins",
    }
    llamadas_prohibidas = {
        "eval", "exec", "compile", "__import__", "system", "popen",
        "getenv", "getattr", "setattr", "delattr", "globals", "locals", "vars", "breakpoint",
    }
    atributos_prohibidos = {
        "environ", "environb", "getenv", "getenvb", "putenv", "unsetenv",
        "system", "popen", "execv", "execve", "execl", "spawnl", "spawnv",
        "__subclasses__", "__builtins__", "__globals__", "__dict__",
    }

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for al in node.names:
                root_m = al.name.split(".")[0]
                if root_m in modulos_prohibidos and (es_plugin or root_m != "subprocess"):
                    return False, f"Seguridad Lab: import prohibido '{al.name}' en {rel}"
        elif isinstance(node, ast.ImportFrom):
            root_m = (node.module or "").split(".")[0]
            if root_m in modulos_prohibidos and (es_plugin or root_m != "subprocess"):
                return False, f"Seguridad Lab: import from prohibido '{node.module}' en {rel}"
            for al in node.names:
                if al.name == "*" or al.name in atributos_prohibidos or al.name in llamadas_prohibidas:
                    return False, f"Seguridad Lab: import from prohibido '{node.module}.{al.name}' en {rel}"
        elif isinstance(node, ast.Attribute):
            if node.attr in atributos_prohibidos:
                return False, f"Seguridad Lab: atributo prohibido '.{node.attr}' en {rel}"
        elif isinstance(node, ast.Call):
            fn_name = ""
            if isinstance(node.func, ast.Name):
                fn_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                fn_name = node.func.attr
            if isinstance(node.func, ast.Name) and node.func.id in llamadas_prohibidas:
                return False, f"Seguridad Lab: llamada prohibida '{node.func.id}()' en {rel}"
            if fn_name == "open" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                ruta_op = node.args[0].value.lower()
                if any(s in ruta_op for s in ("/proc/", "/etc/", "/root/", ".env")):
                    return False, f"Seguridad Lab: lectura prohibida '{ruta_op}' en {rel}"
    return True, "OK"


def _contar_any_py(src: str) -> int:
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return 0
    total = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "Any":
            total += 1
        elif isinstance(node, ast.Attribute) and node.attr == "Any":
            total += 1
        elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "typing":
            total += sum(1 for al in node.names if al.name == "Any")
    return total


def _auditar_marcadores_nuevos(rel: str, original: str, nuevo: str) -> tuple[bool, str]:
    """Rechaza si la IA añade supresiones de tipos o 'Any' nuevos respecto al original."""
    for etiqueta, patron in (
        ("# type: ignore", r"#\s*type\s*:\s*ignore\b"),
        ("# ty: ignore", r"#\s*ty\s*:\s*ignore\b"),
        ("# noqa", r"#\s*noqa\b"),
    ):
        antes = len(re.findall(patron, original, re.I))
        ahora = len(re.findall(patron, nuevo, re.I))
        if ahora > antes:
            return False, f"Seguridad Lab: no se permite añadir '{etiqueta}' en {rel}."
    if _contar_any_py(nuevo) > _contar_any_py(original):
        return False, f"Seguridad Lab: no se permite añadir 'Any' nuevo en {rel}."
    return True, "OK"


def _validar_codigo_local(rutas_modificadas: list[str], permitir_red_en_sistema: bool = False) -> tuple[bool, str]:
    py_mods: list[str] = []
    for rel in rutas_modificadas:
        p = os.path.join(ROOT, rel)
        if rel.endswith(".py") and os.path.exists(p):
            py_mods.append(rel)
            try:
                src = _leer_archivo_utf8(rel)
                ast.parse(src, filename=rel)
            except SyntaxError as se:
                return False, f"SyntaxError en {rel} línea {se.lineno}: {se.msg}"
            if not permitir_red_en_sistema or rel.startswith(f"{PLUGINS_DIR}/") or rel == "modos_lab.py":
                ok_seg, err_seg = _auditar_seguridad_ast_lab(rel, src)
                if not ok_seg:
                    return False, err_seg

    if py_mods:
        try:
            rc_rf, out_rf = _run(["ruff", "check", *py_mods, "--select", "E9,F63,F7,F82,F823"], check=False, timeout_s=45)
            if rc_rf == 1:
                return False, f"Ruff detectó fallo:\n{_log_seguro(out_rf[-1000:])}"
        except FileNotFoundError:
            print("   ⚠️ [Lab] ruff no está instalado; se omite la validación estática local.")

    if any(r.startswith(f"{PLUGINS_DIR}/") for r in rutas_modificadas):
        try:
            ml = _recargar_modulos_lab()
            errs = ml.obtener_errores_carga()
            if errs:
                return False, f"Error cargando plugins vía autodescubrimiento: {errs}"
        except Exception as e_ml:
            return False, f"modos_lab.recargar_plugins() falló: {e_ml}"

    if os.path.isfile(os.path.join(ROOT, "tests_sistema.py")):
        rc, out = _run([sys.executable, "tests_sistema.py"], check=False, timeout_s=120)
        if rc != 0:
            return False, f"tests_sistema.py falló:\n{_log_seguro(out[-1500:])}"

    if any(r.startswith("remotion_tv/") and r.endswith((".ts", ".tsx")) for r in rutas_modificadas):
        rem_dir = os.path.join(ROOT, "remotion_tv")
        rc_ts, out_ts = _run(["npx", "tsc", "--noEmit"], cwd=rem_dir, check=False, timeout_s=90)
        if rc_ts != 0:
            return False, f"TypeScript falló en remotion_tv:\n{_log_seguro(out_ts[-1200:])}"
        rc_comp, out_comp = _run(["npx", "remotion", "compositions", "src/index.ts"], cwd=rem_dir, check=False, timeout_s=90)
        if rc_comp != 0:
            return False, f"Remotion compositions falló:\n{_log_seguro(out_comp[-1000:])}"

    yml_mods = [r for r in rutas_modificadas if r.endswith((".yml", ".yaml")) and os.path.exists(os.path.join(ROOT, r))]
    if yml_mods:
        try:
            import yaml
            for yr in yml_mods:
                yaml.safe_load(_leer_archivo_utf8(yr))
        except Exception as ey:
            return False, f"YAML inválido en {yml_mods}: {ey}"
        try:
            rc_al, out_al = _run(
                ["actionlint", "-ignore", "SC2086", "-ignore", "SC2012", "-ignore", "SC2034", *yml_mods],
                check=False, timeout_s=45,
            )
            if rc_al == 1:
                return False, f"Actionlint falló:\n{_log_seguro(out_al[-1000:])}"
        except FileNotFoundError:
            print("   ⚠️ [Lab] actionlint no está instalado; se omite la validación de workflows.")

    for jr in [r for r in rutas_modificadas if r.endswith(".json") and os.path.exists(os.path.join(ROOT, r))]:
        try:
            json.loads(_leer_archivo_utf8(jr))
        except Exception as ej:
            return False, f"JSON inválido en {jr}: {ej}"

    return True, "OK"


def _resolver_objetivos_edicion(tipo: str, tit: str, archivos_raw: list[str]) -> tuple[list[str], str]:
    plugins_existentes: list[str] = []
    p_dir = os.path.join(ROOT, PLUGINS_DIR)
    if os.path.isdir(p_dir):
        plugins_existentes = sorted(
            f"{PLUGINS_DIR}/{fn}"
            for fn in os.listdir(p_dir)
            if fn.endswith(".py") and not fn.startswith("_")
        )

    prohibidos = [a for a in archivos_raw if a in ARCHIVOS_PROHIBIDOS_AUTO or a == "modos_lab.py"]
    if prohibidos and any(a in ARCHIVOS_PROHIBIDOS_AUTO for a in prohibidos):
        return [], f"Archivos protegidos ({', '.join(prohibidos)}): requieren revisión manual."

    if any(a.startswith("remotion_tv/") for a in archivos_raw):
        objs = [
            a for a in archivos_raw
            if a.startswith("remotion_tv/")
            and a.endswith((".ts", ".tsx"))
            and (tipo == "NUEVO_MODO" or _es_ruta_local_segura(a))
        ]
        if objs:
            return objs[:2], ""

    if "remotion_tv" in archivos_raw and os.path.isfile(os.path.join(ROOT, "remotion_tv", "src", "LabEditorial.tsx")):
        return ["remotion_tv/src/LabEditorial.tsx"], ""

    explicitos_plugin = [a for a in archivos_raw if a.startswith(f"{PLUGINS_DIR}/") and a.endswith(".py")]
    if explicitos_plugin:
        slug_exp = os.path.splitext(os.path.basename(explicitos_plugin[0]))[0]
        return explicitos_plugin[:2], slug_exp

    if tipo == "NUEVO_MODO":
        slug = _slug_modo(tit)
        return [f"{PLUGINS_DIR}/{slug}.py"], slug

    if tipo == "MEJORA_MODO":
        tit_slug = _slug_modo(tit)
        for pl in plugins_existentes:
            base = os.path.splitext(os.path.basename(pl))[0]
            if base in tit_slug or any(tok in base for tok in tit_slug.split("_") if len(tok) >= 4):
                return [pl], base
        if os.path.isfile(os.path.join(ROOT, "remotion_tv", "src", "LabEditorial.tsx")):
            return ["remotion_tv/src/LabEditorial.tsx"], ""
        if plugins_existentes:
            return [plugins_existentes[0]], os.path.splitext(os.path.basename(plugins_existentes[0]))[0]
        return [f"{PLUGINS_DIR}/{PLANTILLA_LIMPIA_PLUGIN}"], os.path.splitext(PLANTILLA_LIMPIA_PLUGIN)[0]

    validos = [
        a for a in archivos_raw
        if _es_ruta_local_segura(a) and a not in ARCHIVOS_PROHIBIDOS_AUTO and a != "modos_lab.py"
    ]
    if not validos:
        lista_txt = ", ".join(archivos_raw) if archivos_raw else "(vacío)"
        if tipo in ("RADAR_TECH", "RADAR_GITHUB"):
            return [], f"{PREFIJO_NO_APLICA} No existen en este repo ({lista_txt})."
        return [], f"No hay archivos válidos para editar ({lista_txt})."
    return validos[:2], ""


def _restaurar_backups(backups: dict[str, str], rutas_escritas: list[str]) -> None:
    for rel, old_txt in backups.items():
        with open(os.path.join(ROOT, rel), "w", encoding="utf-8") as fw:
            fw.write(old_txt)
    for rel in rutas_escritas:
        if rel not in backups and os.path.exists(os.path.join(ROOT, rel)):
            try:
                os.remove(os.path.join(ROOT, rel))
            except Exception as e:
                print(f"   [lab_modos L802] {type(e).__name__}: {str(e)[:60]}")


def _generar_cambios_en_rama(
    prop_row: list[Any], rama: str, notas: str, t_inicio_global: float
) -> tuple[bool, str, str, list[str]]:
    tipo = str(prop_row[3] if len(prop_row) > 3 else "NUEVO_MODO").upper()
    tit = str(prop_row[4] if len(prop_row) > 4 else "")
    que_falla = str(prop_row[5] if len(prop_row) > 5 else "")
    que_hara = str(prop_row[7] if len(prop_row) > 7 else "")
    archivos_raw = _normalizar_lista_archivos(
        prop_row[10] if len(prop_row) > 10 else "remotion_tv/src/LabEditorial.tsx"
    )

    archivos_obj, plugin_slug_obj = _resolver_objetivos_edicion(tipo, tit, archivos_raw)
    if not archivos_obj:
        return False, plugin_slug_obj or "Sin archivos válidos.", "", []

    archivos_permitidos = set(archivos_obj)
    contexto_archivos: dict[str, str] = {}
    for a in archivos_obj[:2]:
        if _es_ruta_local_segura(a):
            raw_a = _leer_archivo_utf8(a)
            if len(raw_a) > MAX_CHARS_ARCHIVO_OBJ:
                return False, f"Archivo demasiado grande ({a}: {len(raw_a)} car.).", "", []
            contexto_archivos[a] = raw_a

    plantilla_ref = ""
    ruta_plantilla = os.path.join(ROOT, PLUGINS_DIR, PLANTILLA_LIMPIA_PLUGIN)
    if plugin_slug_obj and tipo == "NUEVO_MODO" and os.path.isfile(ruta_plantilla):
        with open(ruta_plantilla, "r", encoding="utf-8") as fp:
            plantilla_ref = fp.read()[:3500]

    es_plugin = bool(plugin_slug_obj)
    es_tsx = any(a.startswith("remotion_tv/") for a in archivos_obj)
    usar_parches = (
        len(contexto_archivos) > 0
        and sum(len(v) for v in contexto_archivos.values()) > UMBRAL_MODO_PARCHES_CHARS
    )
    max_out_ia = 6144 if usar_parches else 8192
    ultimo_error = ""

    for intento_cod in range(3):
        restante = MAX_TIEMPO_JOB_S - (time.time() - t_inicio_global)
        if restante < 70:
            return False, "Presupuesto global de tiempo agotado antes de generar código.", "", []

        consulta_slice = f"{tit}\n{que_falla}\n{que_hara}\n{notas}\n{ultimo_error}"
        n_files = max(1, len(contexto_archivos))
        budget_por_archivo = max(
            1, min(MAX_CHARS_ARCHIVO_ENTERO_PROMPT, MAX_CHARS_CONTEXTO_TOTAL // n_files)
        )
        bloques_ctx: list[str] = []
        for rel_a, raw_a in contexto_archivos.items():
            vista = _construir_vista_archivo_inteligente(rel_a, raw_a, consulta_slice, budget_por_archivo)
            bloques_ctx.append(f"=== ARCHIVO: {rel_a} (total={len(raw_a)} car., mostrado={len(vista)} car.) ===\n{vista}")
        texto_ctx = "\n\n".join(bloques_ctx)

        bloque_notas = f"CRÍTICAS/NOTAS:\n{notas[:1200]}\n" if notas else ""
        bloque_error = f"ERROR ANTERIOR A CORREGIR:\n{ultimo_error[:1200]}\n" if ultimo_error else ""
        bloque_plantilla = f"\nPLANTILLA LIMPIA ({PLUGINS_DIR}/{PLANTILLA_LIMPIA_PLUGIN}):\n{plantilla_ref}\n" if plantilla_ref else ""

        if es_plugin:
            reglas_dom = (
                f"1. Plugin aislado en `{PLUGINS_DIR}/<slug>.py` (NO toques `modos_lab.py`: hay autodescubrimiento `pkgutil`).\n"
                "2. Exporta `MODO_ID`, `MODO_META` (con `nombre`, `descripcion`, `estilo`, `prioridad`) y `def construir(...)`.\n"
                "3. Llama a `hl.renderizar_con_remotion_lab(...)` SIN truncar la duración real de `dur_audio`.\n"
                "4. PROHIBIDO importar `requests`, `sys`, `subprocess`, `importlib`, `socket`, `urllib`, usar `getattr` o `os.environ`.\n"
                "5. No añadas `# type: ignore`, `# ty: ignore`, `# noqa` ni `Any` nuevos."
            )
        elif es_tsx:
            reglas_dom = (
                "1. Usa SOLO imports ya instalados (`react`, `remotion`, `roughjs`).\n"
                "2. Mantén 100% retrocompatibilidad de `LabEditorialProps`, zonas seguras IG 2026 (y>=248, hero<=1148, right>=148 en subtítulos), apertura nítida en frame 0 y `safeInterp`.\n"
                "3. Debe pasar `npx tsc --noEmit` y `npx remotion compositions src/index.ts`."
            )
        else:
            reglas_dom = (
                "1. Modifica SOLO lo necesario sin eliminar funciones existentes.\n"
                "2. Debe pasar AST, Ruff (E9,F63,F7,F82,F823) y `tests_sistema.py`.\n"
                "3. No añadas `# type: ignore`, `# ty: ignore`, `# noqa` ni `Any` nuevos."
            )

        if usar_parches:
            esquema_salida = (
                "DEVUELVE SOLO JSON con PARCHES EXACTOS (copia 'buscar' literalmente del bloque mostrado):\n"
                f'{{"modo_lab_id":"...","resumen_cambio":"...","parches":{{"{archivos_obj[0]}":[{{"buscar":"fragmento único exacto","reemplazar":"fragmento nuevo"}}]}}}}'
            )
        else:
            esquema_salida = (
                "DEVUELVE SOLO JSON:\n"
                f'{{"modo_lab_id":"...","resumen_cambio":"...","archivos":{{"{archivos_obj[0]}":"contenido completo..."}}}}'
            )

        prompt = (
            f"Ingeniero Senior Python/FFmpeg/Remotion en rama `{rama}`.\n"
            f"PROPUESTA [{tipo}]: {tit}\nFallo/Oportunidad: {que_falla[:500]}\nSolución: {que_hara[:900]}\n"
            f"{bloque_notas}{bloque_error}"
            f"ARCHIVOS OBJETIVO: {json.dumps(archivos_obj, ensure_ascii=False)}\n"
            f"{texto_ctx}\n"
            f"{bloque_plantilla}"
            f"REQUISITOS:\n{reglas_dom}\n{esquema_salida}"
        )
        print(f"   [Intento {intento_cod + 1}/3] Prompt optimizado: {len(prompt)} car. ({'parches' if usar_parches else 'completo'})")

        res = ia_comite.generar_codigo_multimotor(
            prompt,
            max_seg=int(min(170, max(45, restante - 40))),
            max_tokens=max_out_ia,
            preferir_externos=(intento_cod == 1),
            omitir_lite=(intento_cod == 0),
            validador=_respuesta_ia_valida,
        )
        if not isinstance(res, dict) or not _respuesta_ia_valida(res):
            ultimo_error = "Ningún proveedor devolvió JSON válido con 'archivos' o 'parches'."
            print(f"   [Intento {intento_cod + 1}/3] {ultimo_error}")
            time.sleep(6)
            continue

        rutas_escritas: list[str] = []
        backups: dict[str, str] = {}
        error_parche = ""
        raw_parches = res.get("parches")
        raw_archivos = res.get("archivos")

        if isinstance(raw_parches, dict) and raw_parches:
            for rel, lista_parches in raw_parches.items():
                rel_norm = re.sub(r"^(?:\./)+", "", str(rel or "").strip().replace("\\", "/"))
                if (
                    rel_norm not in archivos_permitidos
                    or rel_norm in ARCHIVOS_PROHIBIDOS_AUTO
                    or rel_norm == "modos_lab.py"
                    or ".." in rel_norm
                    or rel_norm.startswith("/")
                ):
                    continue
                if rel_norm not in contexto_archivos:
                    error_parche = f"No hay base para parchear '{rel_norm}'."
                    break
                ok_p, texto_nuevo, msg_p = _aplicar_parches_texto(contexto_archivos[rel_norm], lista_parches)
                if not ok_p:
                    error_parche = f"Error parche en {rel_norm}: {msg_p}"
                    break
                backups[rel_norm] = contexto_archivos[rel_norm]
                with open(os.path.join(ROOT, rel_norm), "w", encoding="utf-8") as fw:
                    fw.write(texto_nuevo)
                rutas_escritas.append(rel_norm)
            if error_parche:
                _restaurar_backups(backups, rutas_escritas)
                ultimo_error = error_parche
                print(f"   [Parche fallido {intento_cod + 1}/3] {error_parche[:240]}")
                continue
        elif isinstance(raw_archivos, dict):
            for rel, cont in raw_archivos.items():
                rel_norm = re.sub(r"^(?:\./)+", "", str(rel or "").strip().replace("\\", "/"))
                if (
                    rel_norm not in archivos_permitidos
                    or rel_norm in ARCHIVOS_PROHIBIDOS_AUTO
                    or rel_norm == "modos_lab.py"
                    or ".." in rel_norm
                    or rel_norm.startswith("/")
                ):
                    continue
                full_p = os.path.join(ROOT, rel_norm)
                if os.path.exists(full_p):
                    backups[rel_norm] = _leer_archivo_utf8(rel_norm)
                os.makedirs(os.path.dirname(full_p) or ROOT, exist_ok=True)
                texto_archivo = json.dumps(cont, indent=2, ensure_ascii=False) + "\n" if isinstance(cont, (dict, list)) else str(cont)
                with open(full_p, "w", encoding="utf-8") as fw:
                    fw.write(texto_archivo)
                rutas_escritas.append(rel_norm)

        if not rutas_escritas:
            ultimo_error = "Ningún archivo válido dentro del objetivo fue devuelto."
            continue

        hubo_cambio = any((rel not in backups) or _leer_archivo_utf8(rel) != backups[rel] for rel in rutas_escritas)
        if not hubo_cambio:
            _restaurar_backups(backups, rutas_escritas)
            ultimo_error = "La IA devolvió código idéntico al actual (sin cambios reales)."
            continue

        ok_mk, err_mk = True, "OK"
        for rel_m in rutas_escritas:
            if rel_m.endswith(".py"):
                ok_mk, err_mk = _auditar_marcadores_nuevos(
                    rel_m, backups.get(rel_m, ""), _leer_archivo_utf8(rel_m)
                )
                if not ok_mk:
                    break
        if not ok_mk:
            ultimo_error = err_mk
            print(f"   [Validación fallida {intento_cod + 1}/3] {_log_seguro(err_mk[:300])}")
            _restaurar_backups(backups, rutas_escritas)
            continue

        ok, err_val = _validar_codigo_local(rutas_escritas, permitir_red_en_sistema=not es_plugin)
        if ok:
            modo_creado = ""
            if es_plugin:
                pl_rel = next((r for r in rutas_escritas if r.startswith(f"{PLUGINS_DIR}/")), "")
                if pl_rel:
                    modo_creado = _sanear_modo_id(
                        _leer_modo_id_de_plugin(os.path.join(ROOT, pl_rel))
                        or str(res.get("modo_lab_id") or "")
                        or os.path.splitext(os.path.basename(pl_rel))[0]
                    )
            return True, str(res.get("resumen_cambio") or tit), modo_creado, sorted(set(rutas_escritas))

        ultimo_error = err_val
        print(f"   [Validación fallida {intento_cod + 1}/3] {_log_seguro(err_val[:300])}")
        _restaurar_backups(backups, rutas_escritas)

    return False, ultimo_error or "No se pudo generar solución válida tras 3 intentos.", "", []


def _recargar_modulos_lab() -> Any:
    importlib.invalidate_caches()
    if "herramientas_lab" in sys.modules:
        importlib.reload(sys.modules["herramientas_lab"])
    import modos_lab

    importlib.reload(modos_lab)
    modos_lab.recargar_plugins()
    return modos_lab


def _aplicar_caja_recorte_norm(orig_img: Image.Image, caja: object, num_fila: int) -> Image.Image:
    """Recorta según la caja normalizada; si es inválida, devuelve la original con aviso."""
    if not (isinstance(caja, list) and len(caja) == 4):
        return orig_img
    try:
        vals_c = [float(v) for v in caja]
        esc = 1000.0 if max(vals_c) <= 1.0 else 1.0
        y1, x1, y2, x2 = [max(0, min(1000, int(round(v * esc)))) for v in vals_c]
        if y2 > y1 + 30 and x2 > x1 + 30:
            w_o, h_o = orig_img.size
            return orig_img.crop((int(x1 * w_o / 1000), int(y1 * h_o / 1000), int(x2 * w_o / 1000), int(y2 * h_o / 1000)))
    except (ValueError, TypeError) as exc:
        print(f"   [Aviso Sandbox fila {num_fila}] Caja de recorte inválida ({type(exc).__name__}): {caja!r}")
    return orig_img


def _cargar_muestra_sandbox(rm: Any) -> dict[str, Any] | None:
    s_svc, d_svc = _get_services()
    fila_hem = 0
    if ID_REEL_BASE.startswith("HEM_FILA:"):
        try:
            fila_hem = int(ID_REEL_BASE.split(":", 1)[1])
        except Exception:
            fila_hem = 0

    rh_resp = _sheets_exec_lab(s_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Hemeroteca'!A2:M"))
    rows_h = rh_resp.get("values", []) if isinstance(rh_resp, dict) else []
    candidatos_h: list[tuple[int, list[Any]]] = []
    if fila_hem >= 2 and (fila_hem - 2) < len(rows_h) and isinstance(rows_h[fila_hem - 2], list):
        candidatos_h.append((fila_hem, rows_h[fila_hem - 2]))
    if not ID_REEL_BASE or ID_REEL_BASE.startswith("HEM_FILA:"):
        cands_alt: list[tuple[int, float, int, list[Any]]] = []
        for idx_r, r in enumerate(rows_h, start=2):
            if not isinstance(r, list) or idx_r == fila_hem:
                continue
            est = str(r[7] if len(r) > 7 else "").strip().lower()
            durl = str(r[9] if len(r) > 9 else "").strip()
            if est in ("", "sin usar", "no usado", "disponible") and durl:
                try:
                    nota = float(str(r[6] if len(r) > 6 else "0").replace(",", "."))
                except Exception:
                    nota = 0.0
                cands_alt.append((1 if len(r) > 11 and r[11] else 0, nota, idx_r, r))
        if cands_alt:
            cands_alt.sort(key=lambda x: (x[0], x[1]), reverse=True)
            top_cands = [(c[2], c[3]) for c in cands_alt[: min(8, len(cands_alt))]]
            random.shuffle(top_cands)
            candidatos_h.extend(top_cands[:3])

    for num_fila_h, fila_elegida in candidatos_h:
        cofradia = str(fila_elegida[3] if len(fila_elegida) > 3 else "Semana Santa de Murcia").strip()
        periodico = str(fila_elegida[2] if len(fila_elegida) > 2 else "Hemeroteca de Murcia").strip()
        fecha_doc = str(fila_elegida[1] if len(fila_elegida) > 1 else "1940").strip()
        orig_id = rm.extraer_drive_id(fila_elegida[9] if len(fila_elegida) > 9 else "")
        resumen = str(fila_elegida[4] if len(fila_elegida) > 4 else "").strip()
        anecdota = str(fila_elegida[5] if len(fila_elegida) > 5 else "").strip()
        trans = str(fila_elegida[11] if len(fila_elegida) > 11 else "").strip()
        ubic = str(fila_elegida[10] if len(fila_elegida) > 10 else "").strip()
        nom_arch = str(fila_elegida[0] if len(fila_elegida) > 0 and fila_elegida[0] else f"fila {num_fila_h}").strip()
        if not orig_id:
            continue
        jm: dict[str, Any] = {}
        try:
            parsed_jm = json.loads(fila_elegida[12] if len(fila_elegida) > 12 else "{}")
            if isinstance(parsed_jm, dict):
                jm = parsed_jm
        except Exception as e:
            print(f"   [lab_modos L1080] {type(e).__name__}: {str(e)[:60]}")

        b_orig = rm.descargar_drive_por_id(orig_id)
        if not b_orig and d_svc is not None and orig_id:
            try:
                fh = io.BytesIO()
                dl = MediaIoBaseDownload(fh, d_svc.files().get_media(fileId=orig_id, supportsAllDrives=True))
                done = False
                while not done:
                    _, done = dl.next_chunk()
                b_orig = fh.getvalue()
            except Exception as e:
                print(f"   [lab_modos L1092] {type(e).__name__}: {str(e)[:60]}")
        if not b_orig:
            continue

        try:
            pag = 1
            mp = re.search(r"P[aá]g\.?\s*(\d+)", ubic, re.I)
            if mp:
                pag = max(1, int(mp.group(1)))
            if b_orig.startswith(b"%PDF-") and pymupdf is not None:
                doc = pymupdf.open(stream=b_orig, filetype="pdf")
                try:
                    pix = doc[max(0, min(len(doc) - 1, pag - 1))].get_pixmap(dpi=190, alpha=False)
                    orig_img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                finally:
                    doc.close()
            else:
                orig_img = rm.bytes_a_imagen_pil(b_orig).convert("RGB")
        except Exception as e_img:
            print(f"   [Aviso Sandbox fila {num_fila_h}] {_log_seguro(e_img)[:140]}")
            continue

        orig_img = _aplicar_caja_recorte_norm(orig_img, jm.get("caja_recorte_norm"), num_fila_h)

        laminas_txt = [
            {"numero": 1, "titulo": cofradia, "cuerpo": f"{resumen} {anecdota}".strip()[:350]},
            {"numero": 2, "titulo": f"{periodico} ({fecha_doc})", "cuerpo": trans[:350] or resumen[:300]},
        ]
        logo_img: Any = None
        rr_resp = _sheets_exec_lab(s_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Cola_Reels'!K2:K"))
        rows_r = rr_resp.get("values", []) if isinstance(rr_resp, dict) else []
        for rr in reversed(rows_r):
            if isinstance(rr, list) and rr and rr[0]:
                logo_img = rm._descargar_pil_seguro(rm.extraer_drive_id(rr[0]))
                if logo_img is not None:
                    break
        loc = rm.generar_guion_locucion(cofradia, periodico, fecha_doc, laminas_txt, resumen)
        return {
            "cofradia": cofradia, "periodico": periodico, "fecha_doc": fecha_doc,
            "laminas_txt": laminas_txt, "lam_imgs": [orig_img], "orig_img": orig_img,
            "logo_img": logo_img, "escudo_img": None, "loc": loc,
            "origen_sandbox": f"Hemeroteca ({nom_arch}, fila {num_fila_h})",
        }

    rc_resp = _sheets_exec_lab(s_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Cola_Reels'!A2:R"))
    rows_c = rc_resp.get("values", []) if isinstance(rc_resp, dict) else []
    cand: list[Any] | None = None
    for r in reversed(rows_c):
        if not isinstance(r, list) or len(r) < 10:
            continue
        if ID_REEL_BASE and str(r[0]).strip() == ID_REEL_BASE:
            cand = r
            break
        if str(r[8] if len(r) > 8 else "").strip().startswith("[") and str(r[1] if len(r) > 1 else "") != "MIXTO":
            cand = r
            break
    if cand is None:
        return None
    cofradia = str(cand[2] or "Semana Santa de Murcia")
    periodico = str(cand[3] or "La Verdad")
    fecha_doc = str(cand[4] or "1946")
    raw_lt = json.loads(cand[7] or "[]")
    laminas_txt = raw_lt if isinstance(raw_lt, list) else []
    raw_fids = json.loads(cand[8] or "[]")
    file_ids = raw_fids if isinstance(raw_fids, list) else []
    loc = str(cand[17] if len(cand) > 17 else "").strip() or rm.generar_guion_locucion(
        cofradia, periodico, fecha_doc, laminas_txt, cand[6] if len(cand) > 6 else ""
    )
    lam_imgs = []
    for fid in file_ids[:4]:
        im_d = rm._descargar_pil_seguro(str(fid))
        if im_d is not None:
            lam_imgs.append(im_d)
    return {
        "cofradia": cofradia, "periodico": periodico, "fecha_doc": fecha_doc,
        "laminas_txt": laminas_txt, "lam_imgs": lam_imgs,
        "orig_img": rm._descargar_pil_seguro(rm.extraer_drive_id(cand[9] if len(cand) > 9 else "")),
        "logo_img": rm._descargar_pil_seguro(rm.extraer_drive_id(cand[10] if len(cand) > 10 else "")),
        "escudo_img": rm._descargar_pil_seguro(rm.extraer_drive_id(cand[11] if len(cand) > 11 else "")),
        "loc": loc, "origen_sandbox": f"Cola_Reels ({cand[0]})",
    }


def _renderizar_demo_y_reauditar(modo_objetivo: str, id_prop: str, prop_row: list[Any]) -> tuple[str, dict[str, Any]]:
    try:
        import auditor_creativo as ac
        import reels_maker as rm

        tipo_prop = str(prop_row[3] if len(prop_row) > 3 else "").upper()
        modos_lab = _recargar_modulos_lab()

        if modo_objetivo and modos_lab.soporta_modo(modo_objetivo):
            modo_run = modo_objetivo
        elif tipo_prop == "NUEVO_MODO" and "remotion_tv" not in str(prop_row[10] if len(prop_row) > 10 else ""):
            msg_err = (
                f"El nuevo modo '{modo_objetivo}' no fue autodescubierto por modos_lab.py "
                f"(disponibles: {list(modos_lab.MODOS_DISPONIBLES_LAB.keys())} | errores: {modos_lab.obtener_errores_carga()})."
            )
            print(f"   ⚠️ {msg_err}")
            return "", {"aprobado": False, "nota_1_10": 0, "diagnostico_duro": msg_err}
        else:
            if not modos_lab.MODOS_DISPONIBLES_LAB:
                return "", {"aprobado": False, "nota_1_10": 0, "diagnostico_duro": "Sin modos registrados en modos_lab.py."}
            modo_run = next(iter(modos_lab.MODOS_DISPONIBLES_LAB.keys()))

        muestra = _cargar_muestra_sandbox(rm)
        if muestra is None:
            return "", {"aprobado": False, "nota_1_10": 0, "diagnostico_duro": "FAIL-CLOSED: Sin muestra real de Hemeroteca/Cola_Reels."}

        print(f"   -> Sandbox renderizando modo [{modo_run}] sobre: {muestra['origen_sandbox']}")
        with tempfile.TemporaryDirectory() as tmp_d:
            p_mp3 = os.path.join(tmp_d, "voz.mp3")
            p_srt = os.path.join(tmp_d, "subs.srt")
            p_ass = os.path.join(tmp_d, "subs.ass")
            dur = rm.generar_audio_y_srt(muestra["loc"], p_mp3, p_srt, p_ass)
            marcha, m_start = rm.obtener_audio_marcha(tmp_d)
            out_mp4 = os.path.join(tmp_d, f"demo_{id_prop}.mp4")

            modos_lab.ejecutar_modo_lab(
                modo_run, tmp_d, muestra["orig_img"], muestra["lam_imgs"],
                muestra["logo_img"], muestra["escudo_img"], muestra["cofradia"],
                muestra["periodico"], muestra["fecha_doc"], muestra["loc"],
                muestra["laminas_txt"], p_mp3, p_srt, p_ass, dur,
                marcha, m_start, out_mp4,
            )
            if not os.path.exists(out_mp4) or os.path.getsize(out_mp4) < 30_000:
                return "", {"aprobado": False, "nota_1_10": 0, "diagnostico_duro": "FAIL-CLOSED: Render no produjo MP4 válido."}

            with open(out_mp4, "rb") as fm:
                mp4_bytes = fm.read()

            tit = str(prop_row[4] if len(prop_row) > 4 else "")
            que_hara = str(prop_row[7] if len(prop_row) > 7 else "")
            nota_ctx = (
                f"\n[SANDBOX: locución real (~{dur:.1f}s), ficha '{muestra['cofradia']}' ({muestra['fecha_doc']}). "
                f"Evalúa nitidez frame 0, ritmo cortes, safe zones IG, audio EBU R128 y estética real.]"
            )
            if NOTAS_EDITOR:
                nota_ctx += f"\n[NOTAS DEL EDITOR: {NOTAS_EDITOR}]"

            audit_res = ac.reauditar_video_demo_lab(mp4_bytes, modo_run, muestra["cofradia"], tit, que_hara + nota_ctx)
            if not isinstance(audit_res, dict):
                return "", {"aprobado": False, "nota_1_10": 0, "diagnostico_duro": "FAIL-CLOSED: reauditar_video_demo_lab no devolvió dict válido."}

            print(
                f"   [Re-auditoría Demo {modo_run}] aprobado={audit_res.get('aprobado')} | "
                f"nota={audit_res.get('nota_1_10')}/10 | {str(audit_res.get('diagnostico_duro', ''))[:140]}"
            )
            if not audit_res.get("aprobado", False):
                return "", audit_res

            old_demo_url = str(prop_row[15] if len(prop_row) > 15 else "").strip()
            if old_demo_url:
                _eliminar_demo_drive(old_demo_url)

            up = rm.subir_video_a_drive(mp4_bytes, CARPETA_SANDBOX, f"DEMO_LAB_{id_prop}_{int(time.time())}.mp4")
            url_up = str(up.get("url") or "") if isinstance(up, dict) else ""
            return url_up, audit_res
    except Exception as e:
        msg = f"FAIL-CLOSED: Crash en render/re-auditoría demo: {_log_seguro(e)[:260]}"
        print(f"   ❌ {msg}")
        return "", {"aprobado": False, "nota_1_10": 0, "diagnostico_duro": msg}


def _comentar_pr_existente(pr_num: str, texto_md: str) -> None:
    if not pr_num or not GITHUB_TOKEN:
        return
    try:
        repo = _validar_repo_github()
        _HTTP.post(
            f"https://api.github.com/repos/{repo}/issues/{pr_num}/comments",
            headers=_gh_headers(),
            json={"body": texto_md},
            allow_redirects=False,
            timeout=15,
        )
    except Exception as e:
        print(f"   [Aviso comentario PR #{pr_num}] {_log_seguro(e)[:100]}")


def _sync_rama_con_main() -> None:
    rc_m, _ = _run(["git", "merge", "origin/main", "-m", "sync con main"], check=False, timeout_s=60)
    if rc_m != 0:
        _run(["git", "merge", "--abort"], check=False, timeout_s=30)
        raise RuntimeError("Conflicto al sincronizar rama lab con origin/main.")


def _descartar_por_no_aplica(fila: int, detalle: str) -> None:
    motivo = detalle.removeprefix(PREFIJO_NO_APLICA).strip()
    nota = f"No aplica: {motivo}"[:160]
    _actualizar_propuesta(fila, "DESCARTADO", video_url=nota)
    print(f"   ℹ️ Propuesta {ID_PROPUESTA} cerrada como DESCARTADO (no reintentable): {nota}")


def accion_crear_o_probar(fila: int, row: list[Any], solo_demo: bool = False) -> None:
    t_inicio = time.time()
    slug = re.sub(r"[^a-zA-Z0-9_-]", "-", ID_PROPUESTA.lower())
    rama = f"lab/{slug}"
    pr_num_actual = str(row[12] if len(row) > 12 else "").strip()
    pr_url_actual = str(row[13] if len(row) > 13 else "").strip()
    tipo = str(row[3] if len(row) > 3 else "").upper()
    tit_prop = str(row[4] if len(row) > 4 else "")
    archivos_raw = _normalizar_lista_archivos(
        row[10] if len(row) > 10 else "remotion_tv/src/LabEditorial.tsx"
    )
    es_modo_video = tipo in ("NUEVO_MODO", "MEJORA_MODO")

    if not solo_demo:
        objetivos_pre, msg_pre = _resolver_objetivos_edicion(tipo, tit_prop, archivos_raw)
        if not objetivos_pre and msg_pre.startswith(PREFIJO_NO_APLICA):
            _descartar_por_no_aplica(fila, msg_pre)
            raise PropuestaNoAplicableError(msg_pre)

    notas_act = NOTAS_EDITOR
    if not notas_act:
        prev_p = str(row[15] if len(row) > 15 else "").strip()
        if prev_p.startswith(("Error:", "Rechazado", "FAIL-CLOSED")):
            notas_act = f"CORREGIR FALLO ANTERIOR: {prev_p}"

    _actualizar_propuesta(fila, "PROBANDO", video_url="")

    _run(["git", "config", "user.name", "Correlativas Lab Bot"], timeout_s=15)
    _run(["git", "config", "user.email", "lab@correlativas.local"], timeout_s=15)
    _run(["git", "fetch", "origin", "--prune"], timeout_s=60)

    rc_b, _ = _run(["git", "rev-parse", "--verify", f"origin/{rama}"], check=False, timeout_s=15)
    modo_creado = ""
    resumen = "Re-render de prueba sobre rama existente."
    demo_url = ""
    audit_res: dict[str, Any] | None = None
    rutas_totales: set[str] = set()

    max_intentos_visuales = 1 if ((solo_demo and rc_b == 0 and not notas_act) or not es_modo_video) else 2
    for intento in range(max_intentos_visuales):
        if (time.time() - t_inicio) > MAX_TIEMPO_JOB_S:
            raise RuntimeError("Tiempo límite global alcanzado.")
        if solo_demo and rc_b == 0 and not notas_act and intento == 0:
            _run(["git", "checkout", "-f", "-B", rama, f"origin/{rama}"], timeout_s=30)
            _sync_rama_con_main()
        else:
            base_ref = f"origin/{rama}" if (rc_b == 0 and (notas_act or intento > 0)) else "origin/main"
            _run(["git", "checkout", "-f", "-B", rama, base_ref], timeout_s=30)
            if rc_b == 0:
                _sync_rama_con_main()
            ok, resumen, modo_creado, rutas_iter = _generar_cambios_en_rama(row, rama, notas_act, t_inicio)
            if not ok:
                if resumen.startswith(PREFIJO_NO_APLICA):
                    _descartar_por_no_aplica(fila, resumen)
                    raise PropuestaNoAplicableError(resumen)
                _actualizar_propuesta(fila, "ERROR_PR", video_url=f"Error: {resumen[:160]}")
                raise RuntimeError(resumen)
            rutas_totales.update(rutas_iter)

        if es_modo_video:
            demo_url, audit_res = _renderizar_demo_y_reauditar(modo_creado, ID_PROPUESTA, row)
            if isinstance(audit_res, dict) and audit_res.get("aprobado", False):
                break
            info_aud = audit_res if isinstance(audit_res, dict) else {}
            critica = str(info_aud.get("diagnostico_duro") or "Demo no superó re-auditoría fail-closed.")
            nota_aud = info_aud.get("nota_1_10", "-")
            if intento + 1 >= max_intentos_visuales or info_aud.get("pendiente_vision"):
                _actualizar_propuesta(fila, "ERROR_PR", video_url=f"Rechazado ({nota_aud}/10): {critica[:120]}")
                raise RuntimeError(f"Demo bloqueada (fail-closed): {critica}")
            notas_act = (f"{notas_act}\n" if notas_act else "") + f"CORREGIR TRAS RE-AUDITORÍA ({nota_aud}/10): {critica}"

    if rutas_totales:
        _run(["git", "add", "--", *sorted(rutas_totales)], timeout_s=30)
    rc_diff, _ = _run(["git", "diff", "--cached", "--quiet"], check=False, timeout_s=15)
    if rc_diff != 0:
        _run(["git", "commit", "-m", f"lab({ID_PROPUESTA}): {str(row[4] if len(row) > 4 else 'mejora')[:65]}"], timeout_s=30)
        _run(["git", "push", "-u", "origin", rama, "--force-with-lease"], timeout_s=60)
    elif rc_b != 0:
        raise RuntimeError("Sin cambios reales respecto a main (diff vacío); no se creó PR.")

    bloque_audit_pr = ""
    if isinstance(audit_res, dict):
        bloque_audit_pr = (
            f"\n- **Re-auditoría Demo MP4 (FAIL-CLOSED):** ✅ Aprobado ({audit_res.get('nota_1_10', '-')}/10 | "
            f"dur={audit_res.get('duracion_s', '-')}s | cortes/10s={audit_res.get('cortes_por_10s', '-')} | "
            f"LUFS={audit_res.get('lufs_i', '-')})\n"
            f"- **Dictamen Demo:** {str(audit_res.get('diagnostico_duro', ''))[:320]}"
        )

    if not pr_num_actual:
        if not GITHUB_TOKEN:
            raise RuntimeError("Falta GITHUB_PAT/GH_PAT/GITHUB_TOKEN para crear PR.")
        repo = _validar_repo_github()
        r_pr = _HTTP.post(
            f"https://api.github.com/repos/{repo}/pulls",
            headers=_gh_headers(),
            json={
                "title": f"[LAB] {row[4] if len(row) > 4 else ID_PROPUESTA}",
                "head": rama, "base": "main",
                "body": (
                    f"### Propuesta `{ID_PROPUESTA}`\n\n"
                    f"- **Resumen:** {resumen}\n"
                    f"- **Riesgo:** {row[8] if len(row) > 8 else 'BAJO'}\n"
                    f"- **Garantías:** {row[9] if len(row) > 9 else ''}\n"
                    f"- **Archivos:** {', '.join(sorted(rutas_totales)) or '(sin cambios)'}\n"
                    f"- **Checks (AST + Ruff + plugins pkgutil + tsc + tests):** ✅ PASADOS"
                    f"{bloque_audit_pr}"
                ),
            },
            allow_redirects=False,
            timeout=20,
        )
        if r_pr.status_code in (200, 201):
            d_pr = r_pr.json()
            if isinstance(d_pr, dict):
                pr_num_actual = str(d_pr.get("number") or "")
                pr_url_actual = str(d_pr.get("html_url") or "")
        elif r_pr.status_code == 422:
            owner = repo.split("/")[0]
            r_ex = _HTTP.get(
                f"https://api.github.com/repos/{repo}/pulls",
                headers=_gh_headers(),
                params={"head": f"{owner}:{rama}", "base": "main", "state": "open"},
                allow_redirects=False,
                timeout=15,
            )
            prs_abiertos = r_ex.json() if r_ex.status_code == 200 else []
            if isinstance(prs_abiertos, list) and prs_abiertos and isinstance(prs_abiertos[0], dict):
                pr_num_actual = str(prs_abiertos[0].get("number") or "")
                pr_url_actual = str(prs_abiertos[0].get("html_url") or "")
            else:
                raise RuntimeError(f"GitHub rechazó PR (HTTP 422): {_log_seguro(r_pr.text[:250])}")
        else:
            raise RuntimeError(f"Error creando PR (HTTP {r_pr.status_code}): {_log_seguro(r_pr.text[:250])}")
    else:
        _comentar_pr_existente(
            pr_num_actual,
            f"🔄 **Actualización automática `{ID_PROPUESTA}`**\n- **Resumen:** {resumen}\n- **Demo MP4:** {demo_url or 'sin demo'}{bloque_audit_pr}",
        )

    if not pr_num_actual:
        raise RuntimeError("No se obtuvo número de PR tras creación en GitHub.")

    _actualizar_propuesta(fila, "PR_ABIERTO", pr_num=pr_num_actual, pr_url=pr_url_actual, video_url=demo_url or "")
    _avisar_seguro(
        f"✅ PR #{pr_num_actual} listo para aprobar ({ID_PROPUESTA})",
        f"Título: {row[4] if len(row) > 4 else ID_PROPUESTA}\nPR: {pr_url_actual}\nDemo MP4: {demo_url or 'sin demo'}",
    )
    print(f"✓ PR listo (#{pr_num_actual} - {pr_url_actual}) | Demo MP4: {demo_url or 'sin demo'}")


def accion_aprobar_merge(fila: int, row: list[Any], estado_final: str = "APLICADO") -> None:
    pr_num = str(row[12] if len(row) > 12 else "").strip()
    if not pr_num:
        raise RuntimeError("No hay PR_Number en esta fila.")
    repo = _validar_repo_github()
    r_m = _HTTP.put(
        f"https://api.github.com/repos/{repo}/pulls/{pr_num}/merge",
        headers=_gh_headers(),
        json={"merge_method": "squash", "commit_title": f"Aceptado ({estado_final}): {row[4] if len(row) > 4 else ID_PROPUESTA}"},
        allow_redirects=False,
        timeout=25,
    )
    if r_m.status_code not in (200, 201):
        raise RuntimeError(f"Error merge PR #{pr_num} (HTTP {r_m.status_code}): {_log_seguro(r_m.text[:250])}")
    d_m = r_m.json()
    sha = str(d_m.get("sha") or "") if isinstance(d_m, dict) else ""
    slug = re.sub(r"[^a-zA-Z0-9_-]", "-", ID_PROPUESTA.lower())
    try:
        _HTTP.delete(
            f"https://api.github.com/repos/{repo}/git/refs/heads/lab/{slug}",
            headers=_gh_headers(),
            allow_redirects=False,
            timeout=15,
        )
    except Exception as e:
        print(f"   [lab_modos L1472] {type(e).__name__}: {str(e)[:60]}")
    _eliminar_demo_drive(row[15] if len(row) > 15 else "")
    _actualizar_propuesta(fila, estado_final, merge_sha=sha, video_url="")
    print(f"✓ PR #{pr_num} fusionado en main (SHA: {sha}, estado: {estado_final}).")


def accion_auto_reparar_seguro(fila: int, row: list[Any]) -> None:
    tipo = str(row[3] if len(row) > 3 else "").strip().upper()
    riesgo = str(row[8] if len(row) > 8 else "").strip().upper()
    archs = _normalizar_lista_archivos(row[10] if len(row) > 10 else "")
    if tipo not in ("CORRECCION_BUG", "RADAR_TECH", "RADAR_GITHUB"):
        raise RuntimeError(f"Seguridad: auto_reparar_seguro no admite '{tipo}'.")
    if riesgo != "BAJO":
        raise RuntimeError(f"Seguridad: solo admite Riesgo BAJO (recibido: {riesgo}).")
    if not archs or any(a in ARCHIVOS_PROHIBIDOS_AUTO or a == "modos_lab.py" for a in archs):
        raise RuntimeError(f"Seguridad: archivos protegidos en {archs}.")

    if tipo in ("RADAR_TECH", "RADAR_GITHUB") and not any(_es_ruta_local_segura(a) for a in archs):
        _descartar_por_no_aplica(fila, f"{PREFIJO_NO_APLICA} Ninguno existe en este repo ({', '.join(archs)}).")
        return

    try:
        accion_crear_o_probar(fila, row, solo_demo=False)
    except PropuestaNoAplicableError:
        return

    _, row_act = _buscar_fila_propuesta(ID_PROPUESTA)
    pr_num_act = str(row_act[12] if row_act and len(row_act) > 12 else "").strip()
    if row_act is None or str(row_act[11] if len(row_act) > 11 else "") != "PR_ABIERTO" or not pr_num_act:
        raise RuntimeError("El PR no alcanzó estado PR_ABIERTO válido.")
    print(f"✓ PR #{pr_num_act} validado y dejado en PR_ABIERTO.")


def accion_auto_reparar_legado(fila: int, row: list[Any]) -> None:
    if not _es_modo_legado_activo():
        raise RuntimeError("Seguridad: Control_Legado NO está en LEGADO_ACTIVO.")
    riesgo = str(row[8] if len(row) > 8 else "").strip().upper()
    if riesgo != "BAJO":
        raise RuntimeError(f"Seguridad: solo admite Riesgo BAJO (recibido: {riesgo}).")

    try:
        accion_crear_o_probar(fila, row, solo_demo=False)
    except PropuestaNoAplicableError:
        return

    _, row_act = _buscar_fila_propuesta(ID_PROPUESTA)
    pr_num_act = str(row_act[12] if row_act and len(row_act) > 12 else "").strip()
    if row_act is None or str(row_act[11] if len(row_act) > 11 else "") != "PR_ABIERTO" or not pr_num_act:
        raise RuntimeError("El PR no alcanzó estado PR_ABIERTO válido.")
    accion_aprobar_merge(fila, row_act, estado_final="APLICADO_AUTO_LEGADO")


def accion_revertir_commit(fila: int, row: list[Any]) -> None:
    sha = MERGE_SHA or str(row[14] if len(row) > 14 else "").strip()
    if not sha:
        raise RuntimeError("No hay Merge_SHA para revertir.")
    _run(["git", "config", "user.name", "Correlativas Lab Bot"], timeout_s=15)
    _run(["git", "config", "user.email", "lab@correlativas.local"], timeout_s=15)
    _run(["git", "fetch", "origin", "main"], timeout_s=60)
    _run(["git", "checkout", "-B", "main", "origin/main"], timeout_s=30)
    rc, _ = _run(["git", "revert", "--no-edit", sha], check=False, timeout_s=45)
    if rc != 0:
        _run(["git", "revert", "--abort"], check=False, timeout_s=20)
        _run(["git", "revert", "-m", "1", "--no-edit", sha], timeout_s=45)
    ok, err = _validar_codigo_local([], permitir_red_en_sistema=True)
    if not ok:
        raise RuntimeError(f"Revert falló tests: {err}")
    _run(["git", "push", "origin", "main"], timeout_s=60)
    _actualizar_propuesta(fila, "REVERTIDO")
    print(f"✓ Commit {sha} revertido limpiamente de main.")


def accion_descartar_pr(fila: int, row: list[Any]) -> None:
    pr_num = str(row[12] if len(row) > 12 else "").strip()
    if pr_num and GITHUB_TOKEN:
        try:
            repo = _validar_repo_github()
            _HTTP.patch(
                f"https://api.github.com/repos/{repo}/pulls/{pr_num}",
                headers=_gh_headers(),
                json={"state": "closed"},
                allow_redirects=False,
                timeout=15,
            )
        except Exception as e:
            print(f"   [Aviso cerrando PR] {_log_seguro(e)[:100]}")
    slug = re.sub(r"[^a-zA-Z0-9_-]", "-", ID_PROPUESTA.lower())
    try:
        if GITHUB_TOKEN:
            repo = _validar_repo_github()
            _HTTP.delete(
                f"https://api.github.com/repos/{repo}/git/refs/heads/lab/{slug}",
                headers=_gh_headers(),
                allow_redirects=False,
                timeout=15,
            )
    except Exception as e:
        print(f"   [lab_modos L1569] {type(e).__name__}: {str(e)[:60]}")
    _eliminar_demo_drive(row[15] if len(row) > 15 else "")
    _actualizar_propuesta(fila, "DESCARTADO", video_url="")
    print(f"✓ Propuesta {ID_PROPUESTA} descartada y demo eliminada de Drive.")


def accion_reintentar_fallidas(max_por_run: int = 3) -> None:
    global ID_PROPUESTA
    s_svc, _ = _get_services()
    resp = _sheets_exec_lab(s_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!A2:P"))
    rows = resp.get("values", []) if isinstance(resp, dict) else []

    fallidas = [
        (idx, r)
        for idx, r in enumerate(rows, start=2)
        if isinstance(r, list) and r and str(r[0]).strip()
        and str(r[11] if len(r) > 11 else "").strip().upper() == "ERROR_PR"
        and (not ID_PROPUESTA or str(r[0]).strip() == ID_PROPUESTA)
    ]
    if not fallidas:
        print("✓ No hay propuestas ERROR_PR para reintentar.")
        return

    print(f"-> Encontradas {len(fallidas)} propuesta(s) ERROR_PR. Reintentando hasta {max_por_run}...")
    ok_cnt, desc_cnt, err_cnt = 0, 0, 0
    seleccionadas = fallidas[:max_por_run]
    for pos, (fila_f, row_f) in enumerate(seleccionadas):
        pid = str(row_f[0]).strip()
        ID_PROPUESTA = pid
        print(f"\n=== REINTENTO AUTOMÁTICO: {pid} ===")
        try:
            accion_crear_o_probar(fila_f, row_f, solo_demo=False)
            ok_cnt += 1
        except PropuestaNoAplicableError:
            desc_cnt += 1
        except Exception as e_f:
            err_cnt += 1
            msg_ef = _log_seguro(e_f)[:200]
            print(f"   ❌ Falló reintento de {pid}: {msg_ef}")
            _actualizar_propuesta(fila_f, "ERROR_PR", video_url=f"Error: {msg_ef[:160]}")
            _run(["git", "reset", "--hard", "HEAD"], check=False, timeout_s=20)
            _run(["git", "clean", "-fd", PLUGINS_DIR], check=False, timeout_s=20)
        if pos + 1 < len(seleccionadas):
            time.sleep(5)

    print(f"\n-> Resumen reintentos: {ok_cnt} OK | {desc_cnt} descartadas (no aplica) | {err_cnt} con error.")
    if ok_cnt == 0 and desc_cnt == 0 and err_cnt > 0:
        raise RuntimeError(f"Ninguna propuesta fallida pudo completarse ({err_cnt} error(es)).")


def main() -> None:
    global ID_PROPUESTA
    print(f"=== LAB MODOS v4.6 (AST-SLICER + GH-API 2026-03-10 + REDIRECT-GUARD): {ACCION_LAB} | {ID_PROPUESTA or '(automático)'} ===")
    if ACCION_LAB == "reintentar_fallidas":
        accion_reintentar_fallidas()
        return

    fila: int | None = None
    row: list[Any] | None = None
    if not ID_PROPUESTA and ACCION_LAB == "crear_pr_mejora":
        pid_auto, fila, row = _buscar_primera_propuesta_pendiente()
        if not pid_auto or fila is None or row is None:
            print("✓ No hay propuestas en estado PROPUESTA pendientes de PR.")
            return
        ID_PROPUESTA = pid_auto
        print(f"-> Auto-seleccionada primera propuesta pendiente: {ID_PROPUESTA} (fila {fila})")
    elif not ID_PROPUESTA:
        raise RuntimeError(f"Falta ID_PROPUESTA para la acción '{ACCION_LAB}'.")
    else:
        fila, row = _buscar_fila_propuesta(ID_PROPUESTA)

    if fila is None or row is None:
        raise RuntimeError(f"No se encontró {ID_PROPUESTA} en '{TAB_PROPUESTAS}'.")
    try:
        if ACCION_LAB == "crear_pr_mejora":
            accion_crear_o_probar(fila, row, solo_demo=False)
        elif ACCION_LAB == "probar_video_lab":
            accion_crear_o_probar(fila, row, solo_demo=True)
        elif ACCION_LAB == "aprobar_merge":
            accion_aprobar_merge(fila, row)
        elif ACCION_LAB == "auto_reparar_seguro":
            accion_auto_reparar_seguro(fila, row)
        elif ACCION_LAB == "auto_reparar_legado":
            accion_auto_reparar_legado(fila, row)
        elif ACCION_LAB == "revertir_commit":
            accion_revertir_commit(fila, row)
        elif ACCION_LAB == "descartar_pr":
            accion_descartar_pr(fila, row)
        else:
            raise RuntimeError(f"Acción desconocida: {ACCION_LAB}")
    except PropuestaNoAplicableError:
        return
    except Exception as e:
        _actualizar_propuesta(fila, "ERROR_PR", video_url=f"Error: {_log_seguro(e)[:160]}")
        raise


if __name__ == "__main__":
    main()