"""Cliente compartido seguro para Google Sheets v4 y Drive v3 / Apps Script.

Características clave:
- Google Sheets v4:
  * Siempre `valueInputOption="RAW"` + `sanitizar_celda_sheets()` (anti formula injection).
  * Auto-creación idempotente de pestañas con fila 1 congelada (ej. Videoteca_*).
  * Upsert por columna clave (evita duplicados entre ejecuciones concurrentes).
  * Reintentos con backoff exponencial + jitter en 429/500/502/503/504.
- Google Drive (doble respaldo real):
  * Vía 1: Resumable Upload API v3 (múltiplos exactos de 256 KiB + supportsAllDrives=true)
    para archivos >32 MB cuando hay OAuth refresh token o Unidad Compartida.
  * Vía 2: Apps Script Web App (`DRIVE_UPLOAD_URL`) con tope seguro de 32 MB binarios
    (Base64 ~43 MB < límite 50 MB), allowlist estricta de redirección
    `script.google.com` -> `script.googleusercontent.com` y validación SSRF/DNS.
"""

from __future__ import annotations

import base64
import importlib
import importlib.util
import io
import json
import os
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from http.client import HTTPMessage
from pathlib import Path
from typing import IO

from ecosistema_contratos import (
    redactar_secretos,
    sanitizar_celda_sheets,
    url_publica_segura,
)

MAX_BYTES_APPS_SCRIPT_BIN: int = 32_000_000  # ~42.7 MB en Base64 (< 50 MB límite oficial).
DRIVE_RESUMABLE_CHUNK_BYTES: int = 8 * 256 * 1024  # 2 MiB (múltiplo estricto de 256 KiB).
_MAX_RESP_JSON_BYTES: int = 1_000_000

_HOSTS_APPS_SCRIPT_ORIG: frozenset[str] = frozenset({"script.google.com"})
_HOSTS_APPS_SCRIPT_REDIR: frozenset[str] = frozenset({"script.googleusercontent.com"})
_HOSTS_DRIVE_RETORNO: frozenset[str] = frozenset({"drive.google.com", "docs.google.com"})
_DRIVE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{12,120}$")
_MIME_SEGURO_RE = re.compile(r"^[a-zA-Z0-9.+_-]+/[a-zA-Z0-9.+_-]+$")


def obtener_sheet_id_limpio(raw_sheet_id: str = "") -> str:
    """Extrae el ID real de Google Sheets si se pasó una URL completa."""
    raw = (raw_sheet_id or os.environ.get("SHEET_ID", "")).strip()
    if "/d/" in raw:
        return raw.split("/d/", 1)[1].split("/", 1)[0].split("?", 1)[0].strip()
    return raw


def obtener_drive_folder_id_limpio(raw_folder_id: str = "") -> str:
    """Extrae el ID real de carpeta Drive si se pasó una URL de carpeta."""
    raw = (raw_folder_id or os.environ.get("DRIVE_FOLDER_ID", "")).strip()
    if "folders/" in raw:
        return raw.split("folders/", 1)[1].split("?", 1)[0].split("/", 1)[0].strip()
    return raw


def hay_credenciales_sheets() -> bool:
    """True si SHEET_ID y GCP_SA_KEY están definidos en el entorno."""
    return bool(obtener_sheet_id_limpio() and os.environ.get("GCP_SA_KEY", "").strip())


def _columna_a1(idx_zero: int) -> str:
    """Convierte índice base 0 en letra A1 (0->A, 25->Z, 26->AA)."""
    n = max(0, idx_zero) + 1
    letras: list[str] = []
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letras.append(chr(65 + rem))
    return "".join(reversed(letras))


def _escape_sheet_title(nombre: str) -> str:
    return "'" + str(nombre).replace("'", "''") + "'"


def _status_http_error(exc: BaseException) -> int:
    resp = getattr(exc, "resp", None)
    status_raw = getattr(resp, "status", 0)
    try:
        return int(status_raw or 0)
    except (TypeError, ValueError):
        return 0


def _exec_api_dict(req: object, max_reintentos: int = 4) -> dict[str, object]:
    """Ejecuta una petición googleapiclient con backoff exponencial y jitter."""
    exec_fn = getattr(req, "execute", None)
    if not callable(exec_fn):
        raise RuntimeError("Petición Google API inválida (sin método execute).")
    for intento in range(max(1, max_reintentos)):
        try:
            res: object = exec_fn()
            if isinstance(res, dict):
                return {str(k): v for k, v in res.items()}
            return {}
        except Exception as exc:
            status = _status_http_error(exc)
            if status in (429, 500, 502, 503, 504) and intento + 1 < max_reintentos:
                espera = min(45.0, (2.5 * (2**intento)) + random.uniform(0.2, 1.4))
                time.sleep(espera)
                continue
            raise
    return {}


def _crear_creds_sa(scopes: list[str]) -> object | None:
    sa_raw = os.environ.get("GCP_SA_KEY", "").strip()
    if not sa_raw:
        return None
    if importlib.util.find_spec("google.oauth2.service_account") is None:
        return None
    try:
        sa_info: object = json.loads(sa_raw)
        if not isinstance(sa_info, dict):
            return None
        sa_mod = importlib.import_module("google.oauth2.service_account")
        creds_cls = getattr(sa_mod, "Credentials", None)
        factory = getattr(creds_cls, "from_service_account_info", None)
        if not callable(factory):
            return None
        return factory(sa_info, scopes=scopes)
    except (json.JSONDecodeError, ValueError, OSError, RuntimeError):
        return None


def _construir_servicio_google(api: str, version: str, creds: object) -> object | None:
    if importlib.util.find_spec("googleapiclient.discovery") is None:
        return None
    try:
        disc_mod = importlib.import_module("googleapiclient.discovery")
        build_fn = getattr(disc_mod, "build", None)
        if not callable(build_fn):
            return None
        return build_fn(api, version, credentials=creds, cache_discovery=False)
    except Exception:
        return None


def _extraer_filas_str(resp: dict[str, object]) -> list[list[str]]:
    raw_vals = resp.get("values")
    if not isinstance(raw_vals, list):
        return []
    salida: list[list[str]] = []
    for row in raw_vals:
        if isinstance(row, list):
            salida.append([str(c) if c is not None else "" for c in row])
    return salida


class SheetsClienteSeguro:
    """Wrapper endurecido e idempotente sobre Google Sheets API v4."""

    def __init__(self, sheets_svc: object, sheet_id: str) -> None:
        self._svc = sheets_svc
        self._sheet_id = sheet_id
        self._tabs_cache: set[str] | None = None

    @classmethod
    def desde_entorno(cls, *, sheet_id_override: str = "") -> SheetsClienteSeguro | None:
        """Crea cliente desde SHEET_ID + GCP_SA_KEY; devuelve None si faltan credenciales."""
        sid = obtener_sheet_id_limpio(sheet_id_override)
        if not sid or sid == "test_sheet":
            return None
        creds = _crear_creds_sa(["https://www.googleapis.com/auth/spreadsheets"])
        if creds is None:
            return None
        svc = _construir_servicio_google("sheets", "v4", creds)
        if svc is None:
            return None
        return cls(svc, sid)

    def _spreadsheets(self) -> object:
        fn = getattr(self._svc, "spreadsheets", None)
        if not callable(fn):
            raise RuntimeError("Servicio Google Sheets no expone spreadsheets().")
        return fn()

    def _values(self) -> object:
        ss = self._spreadsheets()
        fn = getattr(ss, "values", None)
        if not callable(fn):
            raise RuntimeError("Servicio Google Sheets no expone values().")
        return fn()

    def listar_pestanas(self, *, forzar: bool = False) -> set[str]:
        if self._tabs_cache is not None and not forzar:
            return set(self._tabs_cache)
        ss = self._spreadsheets()
        get_fn = getattr(ss, "get", None)
        if not callable(get_fn):
            return set()
        req = get_fn(spreadsheetId=self._sheet_id, fields="sheets.properties.title")
        meta = _exec_api_dict(req)
        tabs: set[str] = set()
        sheets_raw = meta.get("sheets")
        if isinstance(sheets_raw, list):
            for sh in sheets_raw:
                if not isinstance(sh, dict):
                    continue
                props = sh.get("properties")
                if isinstance(props, dict) and props.get("title"):
                    tabs.add(str(props["title"]))
        self._tabs_cache = tabs
        return set(tabs)

    def asegurar_pestana(self, nombre: str, cabeceras: list[str]) -> bool:
        """Crea la pestaña si no existe, congela fila 1 y asegura cabeceras."""
        if not nombre.strip() or not cabeceras:
            return False
        tabs = self.listar_pestanas()
        creada = False
        if nombre not in tabs:
            ss = self._spreadsheets()
            batch_fn = getattr(ss, "batchUpdate", None)
            if not callable(batch_fn):
                return False
            cuerpo = {
                "requests": [
                    {
                        "addSheet": {
                            "properties": {
                                "title": nombre,
                                "gridProperties": {
                                    "frozenRowCount": 1,
                                    "rowCount": 1000,
                                    "columnCount": max(len(cabeceras) + 2, 12),
                                },
                            }
                        }
                    }
                ]
            }
            _exec_api_dict(batch_fn(spreadsheetId=self._sheet_id, body=cuerpo))
            if self._tabs_cache is None:
                self._tabs_cache = set()
            self._tabs_cache.add(nombre)
            creada = True

        fila_1 = self.leer_rango(nombre, f"A1:{_columna_a1(len(cabeceras) - 1)}1")
        actual = fila_1[0] if fila_1 else []
        if creada or len(actual) < len(cabeceras) or any(
            (actual[i] if i < len(actual) else "").strip() == "" for i in range(len(cabeceras))
        ):
            vals = self._values()
            upd_fn = getattr(vals, "update", None)
            if not callable(upd_fn):
                return False
            end_col = _columna_a1(len(cabeceras) - 1)
            hdr_limpias = [sanitizar_celda_sheets(h, max_len=120) for h in cabeceras]
            _exec_api_dict(
                upd_fn(
                    spreadsheetId=self._sheet_id,
                    range=f"{_escape_sheet_title(nombre)}!A1:{end_col}1",
                    valueInputOption="RAW",
                    body={"values": [hdr_limpias]},
                )
            )
        return True

    def leer_rango(self, nombre: str, rango_a1: str = "A1:Z5000") -> list[list[str]]:
        vals = self._values()
        get_fn = getattr(vals, "get", None)
        if not callable(get_fn):
            return []
        req = get_fn(
            spreadsheetId=self._sheet_id,
            range=f"{_escape_sheet_title(nombre)}!{rango_a1}",
        )
        return _extraer_filas_str(_exec_api_dict(req))

    def append_filas_seguras(
        self,
        nombre: str,
        cabeceras: list[str],
        filas: list[list[object]],
        *,
        max_lote: int = 200,
    ) -> int:
        if not filas:
            return 0
        self.asegurar_pestana(nombre, cabeceras)
        end_col = _columna_a1(len(cabeceras) - 1)
        vals = self._values()
        app_fn = getattr(vals, "append", None)
        if not callable(app_fn):
            return 0
        total = 0
        paso = max(1, min(max_lote, 500))
        for i in range(0, len(filas), paso):
            lote_raw = filas[i : i + paso]
            lote_ok = [
                [
                    sanitizar_celda_sheets(r[j] if j < len(r) else "")
                    for j in range(len(cabeceras))
                ]
                for r in lote_raw
            ]
            _exec_api_dict(
                app_fn(
                    spreadsheetId=self._sheet_id,
                    range=f"{_escape_sheet_title(nombre)}!A:{end_col}",
                    valueInputOption="RAW",
                    insertDataOption="INSERT_ROWS",
                    body={"values": lote_ok},
                )
            )
            total += len(lote_ok)
        return total

    def upsert_por_clave(
        self,
        nombre: str,
        cabeceras: list[str],
        filas: list[list[object]],
        *,
        col_clave: int = 0,
        max_lote: int = 200,
        preservar_estado_cols: tuple[int, ...] = (),
    ) -> dict[str, int]:
        """Inserta o actualiza filas según `col_clave` sin duplicados ni formula injection.

        Si una fila ya existe y `preservar_estado_cols` indica columnas editadas por
        humanos (ej. estado='APROBADA' o notas), conserva el valor actual si no está vacío.
        """
        stats = {"insertadas": 0, "actualizadas": 0, "sin_cambio": 0}
        if not filas:
            self.asegurar_pestana(nombre, cabeceras)
            return stats

        self.asegurar_pestana(nombre, cabeceras)
        n_cols = len(cabeceras)
        end_col = _columna_a1(n_cols - 1)
        existentes_rows = self.leer_rango(nombre, f"A2:{end_col}10000")

        indice_filas: dict[str, tuple[int, list[str]]] = {}
        for offset, row_act in enumerate(existentes_rows, start=2):
            if col_clave >= len(row_act):
                continue
            k = row_act[col_clave].strip()
            if k:
                pad_row = [row_act[j] if j < len(row_act) else "" for j in range(n_cols)]
                indice_filas[k] = (offset, pad_row)

        updates: list[dict[str, object]] = []
        inserts: list[list[str]] = []

        for fila_raw in filas:
            limpia = [
                sanitizar_celda_sheets(fila_raw[j] if j < len(fila_raw) else "")
                for j in range(n_cols)
            ]
            clave = limpia[col_clave].strip()
            if not clave:
                continue
            if clave in indice_filas:
                row_num, row_prev = indice_filas[clave]
                for c_idx in preservar_estado_cols:
                    if 0 <= c_idx < n_cols and row_prev[c_idx].strip():
                        limpia[c_idx] = row_prev[c_idx]
                if limpia == row_prev:
                    stats["sin_cambio"] += 1
                else:
                    updates.append(
                        {
                            "range": f"{_escape_sheet_title(nombre)}!A{row_num}:{end_col}{row_num}",
                            "values": [limpia],
                        }
                    )
                    indice_filas[clave] = (row_num, limpia)
                    stats["actualizadas"] += 1
            else:
                inserts.append(limpia)
                stats["insertadas"] += 1

        vals = self._values()
        if updates:
            bupd_fn = getattr(vals, "batchUpdate", None)
            if callable(bupd_fn):
                paso = max(1, min(max_lote, 300))
                for i in range(0, len(updates), paso):
                    _exec_api_dict(
                        bupd_fn(
                            spreadsheetId=self._sheet_id,
                            body={
                                "valueInputOption": "RAW",
                                "data": updates[i : i + paso],
                            },
                        )
                    )

        if inserts:
            app_fn = getattr(vals, "append", None)
            if callable(app_fn):
                paso = max(1, min(max_lote, 500))
                for i in range(0, len(inserts), paso):
                    _exec_api_dict(
                        app_fn(
                            spreadsheetId=self._sheet_id,
                            range=f"{_escape_sheet_title(nombre)}!A:{end_col}",
                            valueInputOption="RAW",
                            insertDataOption="INSERT_ROWS",
                            body={"values": inserts[i : i + paso]},
                        )
                    )
        return stats


class _AppsScriptRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Permite SOLO el 302 oficial script.google.com -> script.googleusercontent.com."""

    def __init__(self) -> None:
        super().__init__()
        self._hops = 0

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        self._hops += 1
        if self._hops > 3:
            raise urllib.error.URLError("Demasiadas redirecciones desde Apps Script.")
        parsed = urllib.parse.urlsplit(newurl)
        host = (parsed.hostname or "").lower()
        if parsed.scheme.lower() != "https" or host not in _HOSTS_APPS_SCRIPT_REDIR:
            raise urllib.error.URLError("Redirección de Apps Script fuera de allowlist.")
        if not url_publica_segura(newurl, verificar_dns=True):
            raise urllib.error.URLError("Destino de Apps Script bloqueado por SSRF/DNS.")
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is None:
            return None
        for hdr_name in list(new_req.headers.keys()):
            if hdr_name.lower() in ("authorization", "cookie", "x-goog-api-key"):
                del new_req.headers[hdr_name]
        return new_req


def _validar_url_drive_retorno(url_raw: str, file_id_raw: str) -> str:
    """Valida que la URL devuelta por Drive/Apps Script sea HTTPS y de dominio oficial."""
    cand = str(url_raw or "").strip()
    if cand:
        try:
            parsed = urllib.parse.urlsplit(cand)
        except ValueError:
            cand = ""
        else:
            host = (parsed.hostname or "").lower()
            if (
                parsed.scheme.lower() == "https"
                and host in _HOSTS_DRIVE_RETORNO
                and url_publica_segura(cand, verificar_dns=False)
            ):
                return cand
    fid = str(file_id_raw or "").strip()
    if _DRIVE_ID_RE.match(fid):
        return f"https://drive.google.com/file/d/{fid}/view"
    return ""


def _subir_drive_resumable_api_v3(
    ruta_archivo: Path,
    nombre_archivo: str,
    *,
    mime_type: str,
    folder_id: str,
    creds: object,
) -> str:
    """Sube archivos (incluso >32 MB) usando Drive API v3 resumable + supportsAllDrives."""
    if importlib.util.find_spec("googleapiclient.http") is None:
        return ""
    drive_svc = _construir_servicio_google("drive", "v3", creds)
    if drive_svc is None:
        return ""
    http_mod = importlib.import_module("googleapiclient.http")
    media_cls = getattr(http_mod, "MediaFileUpload", None)
    if not callable(media_cls):
        return ""
    files_fn = getattr(drive_svc, "files", None)
    if not callable(files_fn):
        return ""

    media = media_cls(
        str(ruta_archivo),
        mimetype=mime_type,
        resumable=True,
        chunksize=DRIVE_RESUMABLE_CHUNK_BYTES,
    )
    meta: dict[str, object] = {"name": nombre_archivo}
    if folder_id and _DRIVE_ID_RE.match(folder_id):
        meta["parents"] = [folder_id]

    files_res = files_fn()
    create_fn = getattr(files_res, "create", None)
    if not callable(create_fn):
        return ""

    req = create_fn(
        body=meta,
        media_body=media,
        fields="id,webViewLink",
        supportsAllDrives=True,
    )
    next_chunk_fn = getattr(req, "next_chunk", None)
    if not callable(next_chunk_fn):
        return ""

    response: object = None
    reintentos = 0
    while response is None:
        try:
            _, response = next_chunk_fn()
            reintentos = 0
        except Exception as exc:
            status = _status_http_error(exc)
            if status in (429, 500, 502, 503, 504) and reintentos < 4:
                reintentos += 1
                time.sleep(min(30.0, 2.0**reintentos + random.uniform(0.1, 0.9)))
                continue
            raise
    if isinstance(response, dict):
        return _validar_url_drive_retorno(
            str(response.get("webViewLink") or ""),
            str(response.get("id") or ""),
        )
    return ""


def _crear_creds_oauth_drive() -> object | None:
    """Credenciales OAuth opcionales (si se configuran) para subir a Mi Unidad >32 MB."""
    refresh = (
        os.environ.get("DRIVE_OAUTH_REFRESH_TOKEN", "").strip()
        or os.environ.get("GOOGLE_OAUTH_REFRESH_TOKEN", "").strip()
    )
    cid = (
        os.environ.get("DRIVE_OAUTH_CLIENT_ID", "").strip()
        or os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    )
    csec = (
        os.environ.get("DRIVE_OAUTH_CLIENT_SECRET", "").strip()
        or os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    )
    if not (refresh and cid and csec):
        return None
    if importlib.util.find_spec("google.oauth2.credentials") is None:
        return None
    try:
        oauth_mod = importlib.import_module("google.oauth2.credentials")
        creds_cls = getattr(oauth_mod, "Credentials", None)
        if not callable(creds_cls):
            return None
        return creds_cls(
            token=None,
            refresh_token=refresh,
            token_uri="https://oauth2.googleapis.com/token",  # noqa: S106
            client_id=cid,
            client_secret=csec,
            scopes=["https://www.googleapis.com/auth/drive.file"],
        )
    except Exception:
        return None


def _subir_apps_script_webapp(
    ruta_archivo: Path,
    nombre_archivo: str,
    *,
    mime_type: str,
    folder_id: str,
    drive_upload_url: str,
    webapp_secret: str,
) -> str:
    """Subida segura a tu Apps Script Web App (`DRIVE_UPLOAD_URL`, tope 32 MB binario)."""
    parsed = urllib.parse.urlsplit(drive_upload_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() != "https" or host not in _HOSTS_APPS_SCRIPT_ORIG:
        print("   [Drive WebApp] DRIVE_UPLOAD_URL bloqueada (debe ser HTTPS en script.google.com).")
        return ""
    if not url_publica_segura(drive_upload_url, verificar_dns=True):
        print("   [Drive WebApp] DRIVE_UPLOAD_URL bloqueada por política SSRF/DNS.")
        return ""

    tam = ruta_archivo.stat().st_size
    if tam <= 0 or tam > MAX_BYTES_APPS_SCRIPT_BIN:
        print(
            f"   [Drive WebApp] Tamaño {tam} bytes excede techo seguro Base64 "
            f"({MAX_BYTES_APPS_SCRIPT_BIN} bytes)."
        )
        return ""

    payload: dict[str, str] = {
        "folderId": folder_id or "VIDEOTECA_CLIPS_MURCIA",
        "fileName": re.sub(r"[^a-zA-Z0-9._-]", "_", nombre_archivo)[:120] or "clip.mp4",
        "mimeType": mime_type,
        "fileBase64": base64.b64encode(ruta_archivo.read_bytes()).decode("ascii"),
    }
    if webapp_secret:
        payload["secret"] = webapp_secret

    req = urllib.request.Request(  # noqa: S310
        drive_upload_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    opener = urllib.request.build_opener(_AppsScriptRedirectHandler())
    try:
        with opener.open(req, timeout=150.0) as resp:
            status_code = int(getattr(resp, "status", 0))
            if status_code >= 400:
                print(f"   [Drive WebApp] HTTP {status_code}.")
                return ""
            raw = resp.read(_MAX_RESP_JSON_BYTES).decode("utf-8", errors="replace")
            if not raw.strip().startswith("{"):
                return ""
            decoded: object = json.loads(raw)
            if not isinstance(decoded, dict):
                return ""
            return _validar_url_drive_retorno(
                str(decoded.get("url") or ""),
                str(decoded.get("id") or ""),
            )
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"   [Drive WebApp] Error: {redactar_secretos(str(exc))[:140]}")
        return ""


def subir_archivo_drive_seguro(
    ruta_archivo: Path,
    nombre_archivo: str,
    *,
    mime_type: str = "video/mp4",
    folder_id: str = "",
    drive_upload_url: str = "",
    webapp_secret: str = "",
) -> tuple[str, str]:
    """Sube un archivo a Google Drive con doble vía (Resumable v3 -> WebApp <=32 MB).

    Devuelve `(url_drive_validada, metodo_usado)` o `("", "")` si falla.
    """
    if not ruta_archivo.is_file():
        return "", ""
    mime_ok = mime_type.strip() if _MIME_SEGURO_RE.match(mime_type.strip()) else "application/octet-stream"
    fid_limpio = obtener_drive_folder_id_limpio(folder_id)

    # Vía 1A: OAuth personal (Mi Unidad, sin límite de 32 MB ni problema de cuota SA).
    creds_oauth = _crear_creds_oauth_drive()
    if creds_oauth is not None:
        try:
            url_v3 = _subir_drive_resumable_api_v3(
                ruta_archivo,
                nombre_archivo,
                mime_type=mime_ok,
                folder_id=fid_limpio,
                creds=creds_oauth,
            )
            if url_v3:
                return url_v3, "drive_v3_resumable_oauth"
        except Exception as exc:
            print(f"   [Drive OAuth v3] Falló, probando respaldo: {redactar_secretos(str(exc))[:120]}")

    # Vía 1B: Service Account SOLO si se declara explícitamente Unidad Compartida.
    if os.environ.get("DRIVE_SHARED_DRIVE", "").strip().lower() in ("1", "true", "si", "yes"):
        creds_sa = _crear_creds_sa(["https://www.googleapis.com/auth/drive.file"])
        if creds_sa is not None:
            try:
                url_sa = _subir_drive_resumable_api_v3(
                    ruta_archivo,
                    nombre_archivo,
                    mime_type=mime_ok,
                    folder_id=fid_limpio,
                    creds=creds_sa,
                )
                if url_sa:
                    return url_sa, "drive_v3_resumable_sa_shared"
            except Exception as exc:
                print(f"   [Drive SA Shared v3] Falló, probando respaldo: {redactar_secretos(str(exc))[:120]}")

    # Vía 2: Apps Script Web App existente (`DRIVE_UPLOAD_URL`, tope seguro 32 MB binario).
    url_webapp = (drive_upload_url or os.environ.get("DRIVE_UPLOAD_URL", "")).strip()
    sec_webapp = webapp_secret if webapp_secret else os.environ.get("WEBAPP_SECRET", "").strip()
    if url_webapp:
        url_ok = _subir_apps_script_webapp(
            ruta_archivo,
            nombre_archivo,
            mime_type=mime_ok,
            folder_id=fid_limpio,
            drive_upload_url=url_webapp,
            webapp_secret=sec_webapp,
        )
        if url_ok:
            return url_ok, "apps_script_webapp"

    return "", ""


def leer_bytes_archivo_buffer(datos: bytes) -> io.BytesIO:
    """Utilidad auxiliar mínima para mantener consistencia en flujos en memoria."""
    return io.BytesIO(datos)
