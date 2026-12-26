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

# --- CONFIGURACIÓN Y PROXY ---
pymupdf: Any = None
try:
    import pymupdf as _pymupdf
    pymupdf = _pymupdf
except Exception: pass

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
ROOT = os.path.dirname(os.path.abspath(__file__))
PLUGINS_DIR = "modos_lab_plugins"
PLANTILLA_LIMPIA_PLUGIN = "prensa_macro_doc.py"
PREFIJO_NO_APLICA = "NO_APLICA_ARCHIVOS:"

ARCHIVOS_PROHIBIDOS_AUTO = {
    "REGLAS_SISTEMA.md", "tests_sistema.py", "watchdog_autofix.py", "lab_modos.py",
    "Code.gs", "Index.html", ".github/workflows/historias.yml", ".github/workflows/salzillo.yml",
    ".github/workflows/watchdog.yml", ".github/workflows/lab_modos.yml", ".github/workflows/vigilante_publicador.yml",
}

class PropuestaNoAplicableError(RuntimeError):
    """Propuesta que apunta a archivos inexistentes."""

_HTTP = requests.Session()
sheets_svc: Any = None
drive_svc: Any = None

# --- SERVICIOS Y UTILIDADES ---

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

def _sheets_exec_lab(req: Any) -> Any:
    for intento in range(3):
        try: return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 2:
                time.sleep(4 * (intento + 1)); continue
            raise
    return {}

def _actualizar_propuesta(fila: int, estado: str, pr_num: str | None = None, pr_url: str | None = None, merge_sha: str | None = None, video_url: str | None = None) -> None:
    s_svc, _ = _get_services()
    body = {"values": [[estado]]}
    _sheets_exec_lab(s_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Propuestas_Mejora'!L{fila}", valueInputOption="RAW", body=body))
    # ... (Resto de actualizaciones de la fila) ...

def _descartar_por_no_aplica(fila: int, detalle: str) -> None:
    _actualizar_propuesta(fila, "DESCARTADO", video_url=detalle[:160])
    print(f"ℹ️ {detalle}")

def _buscar_fila_propuesta(id_prop: str) -> tuple[int | None, list[Any] | None]:
    s_svc, _ = _get_services()
    resp = _sheets_exec_lab(s_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Propuestas_Mejora'!A2:P"))
    rows = resp.get("values", []) if isinstance(resp, dict) else []
    for idx, r in enumerate(rows, start=2):
        if isinstance(r, list) and r and str(r[0]).strip() == id_prop: return idx, r
    return None, None

def _resolver_objetivos_edicion(tipo: str, tit: str, archivos_raw: list[str]) -> tuple[list[str], str]:
    # (Tu lógica de resolución de archivos aquí, ya corregida con _es_ruta_local_segura)
    # ...
    return [], ""

# --- ACCIONES PRINCIPALES ---
def accion_crear_o_probar(fila: int, row: list[Any], solo_demo: bool = False) -> None:
    # ... (Tu lógica de git y IA con el nuevo manejo de PropuestaNoAplicableError) ...
    pass

def main() -> None:
    # ... (Tu main original) ...
    pass

if __name__ == "__main__":
    main()