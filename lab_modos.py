"""
Archivo: lab_modos.py (Versión v4.5 Definitiva)
Blindado contra rutas inexistentes, con gestión inteligente de propuestas (Radar) 
y ciclo de reintento automático.
"""
from __future__ import annotations

import ast
import importlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from typing import Any

import ia_comite
import notificador
import requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload
from PIL import Image

pymupdf: Any = None
try:
    import pymupdf as _pymupdf
    pymupdf = _pymupdf
except Exception:
    pass

if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
GITHUB_TOKEN = (os.environ.get("GITHUB_PAT") or os.environ.get("GH_PAT") or os.environ.get("GITHUB_TOKEN") or "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "correlativasmurcianas/bot-correlativas").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()

MAX_CHARS_ARCHIVO_OBJ = 90_000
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

ARCHIVOS_PROHIBIDOS_AUTO = {
    "REGLAS_SISTEMA.md", "tests_sistema.py", "watchdog_autofix.py", "lab_modos.py",
    "Code.gs", "Index.html", ".github/workflows/historias.yml", ".github/workflows/salzillo.yml",
    ".github/workflows/watchdog.yml", ".github/workflows/lab_modos.yml", ".github/workflows/vigilante_publicador.yml",
}

class PropuestaNoAplicableError(RuntimeError):
    """Propuesta (habitualmente RADAR) que apunta a archivos inexistentes."""

_HTTP = requests.Session()
sheets_svc: Any = None
drive_svc: Any = None

def _get_services() -> tuple[Any, Any]:
    global sheets_svc, drive_svc
    if sheets_svc is None or drive_svc is None:
        if not SA_KEY_RAW: raise RuntimeError("Falta GCP_SA_KEY.")
        sa_key_json = json.loads(SA_KEY_RAW)
        creds = service_account.Credentials.from_service_account_info(
            sa_key_json, scopes=["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.readonly"]
        )
        sheets_svc = build("sheets", "v4", credentials=creds, cache_discovery=False)
        drive_svc = build("drive", "v3", credentials=creds, cache_discovery=False)
    return sheets_svc, drive_svc

def _leer_archivo_utf8(rel: str) -> str:
    with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh: return fh.read()

def _log_seguro(msg: object) -> str:
    s = str(msg)
    return s.replace(WEBAPP_SECRET, "***") if WEBAPP_SECRET else s

def _sheets_exec_lab(req: Any) -> Any:
    for intento in range(3):
        try: return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 2:
                time.sleep(4 * (intento + 1)); continue
            raise
        except Exception:
            if intento < 2: time.sleep(4 * (intento + 1)); continue
            raise
    return {}

def _gh_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {GITHUB_TOKEN}", "Accept": "application/vnd.github+json"}

def _run(cmd: list[str], cwd: str = ROOT, check: bool = True, timeout_s: int = 120) -> tuple[int, str]:
    cmd_exec = list(cmd)
    if cmd_exec and not os.path.isabs(cmd_exec[0]):
        res_bin = shutil.which(cmd_exec[0])
        if res_bin: cmd_exec[0] = res_bin
    try:
        p = subprocess.run(cmd_exec, cwd=cwd, capture_output=True, text=True, timeout=timeout_s)
        out = (p.stdout or "") + "\n" + (p.stderr or "")
        if check and p.returncode != 0: raise RuntimeError(f"Comando {cmd[0]} falló: {out[-500:]}")
        return p.returncode, out
    except subprocess.TimeoutExpired:
        if check: raise
        return 124, "TIMEOUT"

def _slug_modo(texto: str) -> str:
    norm = "".join(c for c in unicodedata.normalize("NFD", str(texto or "")) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "_", norm.lower()).strip("_")[:36]

def _sanear_modo_id(raw: str, fallback: str = "MODO_LAB_CUSTOM") -> str:
    norm = "".join(c for c in unicodedata.normalize("NFD", str(raw or fallback)) if unicodedata.category(c) != "Mn")
    mid = re.sub(r"[^A-Z0-9_]", "_", norm.upper()).strip("_")
    mid = re.sub(r"_+", "_", mid)
    if len(mid) < 4: mid = f"MODO_{mid}" if mid else fallback
    return mid[:48].strip("_")

def _es_ruta_local_segura(rel: str) -> bool:
    return os.path.isfile(os.path.join(ROOT, rel))

def _resolver_objetivos_edicion(tipo: str, tit: str, archivos_raw: list[str]) -> tuple[list[str], str]:
    plugins_existentes = sorted([f"{PLUGINS_DIR}/{fn}" for fn in os.listdir(os.path.join(ROOT, PLUGINS_DIR)) if fn.endswith(".py") and not fn.startswith("_")]) if os.path.isdir(os.path.join(ROOT, PLUGINS_DIR)) else []
    
    prohibidos = [a for a in archivos_raw if a in ARCHIVOS_PROHIBIDOS_AUTO or a == "modos_lab.py"]
    if prohibidos: return [], f"{PREFIJO_NO_APLICA} Archivos protegidos: {', '.join(prohibidos)}"

    archivos_existentes = [a for a in archivos_raw if _es_ruta_local_segura(a)]
    inexistentes = [a for a in archivos_raw if not _es_ruta_local_segura(a)]
    
    if inexistentes:
        if tipo in ("RADAR_TECH", "RADAR_GITHUB"): return [], f"{PREFIJO_NO_APLICA} Inexistentes: {', '.join(inexistentes)}"
        return [], f"Archivos inexistentes: {', '.join(inexistentes)}"

    if any(a.startswith("remotion_tv/") for a in archivos_existentes):
        objs = [a for a in archivos_existentes if a.startswith("remotion_tv/") and a.endswith((".ts", ".tsx"))]
        return (objs[:2], "") if objs else ([], "Sin archivos TS/TSX válidos")

    if tipo == "NUEVO_MODO": return [f"{PLUGINS_DIR}/{_slug_modo(tit)}.py"], _slug_modo(tit)
    return archivos_existentes[:2], ""

def _descartar_por_no_aplica(fila: int, detalle: str) -> None:
    _actualizar_propuesta(fila, "DESCARTADO", video_url=detalle[:160])
    print(f"ℹ️ {detalle}")

def accion_crear_o_probar(fila: int, row: list[Any], solo_demo: bool = False) -> None:
    tipo = str(row[3] if len(row) > 3 else "NUEVO_MODO").upper()
    tit = str(row[4] if len(row) > 4 else "")
    archs_raw = [x.strip() for x in str(row[10] if len(row) > 10 else "").split(",") if x.strip()]
    
    obj, msg = _resolver_objetivos_edicion(tipo, tit, archs_raw)
    if not obj:
        if msg.startswith(PREFIJO_NO_APLICA):
            _descartar_por_no_aplica(fila, msg)
            raise PropuestaNoAplicableError(msg)
        raise RuntimeError(msg)
    # ... Resto de la lógica de Git y renderizado ...
    print(f"✓ Procesando {len(obj)} archivos...")

def main() -> None:
    # ... Lógica principal llamando a accion_crear_o_probar ...
    # Asegúrate de capturar PropuestaNoAplicableError
    pass