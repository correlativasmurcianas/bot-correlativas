import os
import re
import sys
import time

import requests

META_VERSION_BASE = "v27.0"
TAB_CONFIG = "Config_Sistema"
_CACHE_VER_MEM = ""
_CACHE_SHEET_ID = ""
_CACHE_CONFIG_FALTA: set[str] = set()
_HTTP = requests.Session()
_VER_RE = re.compile(r"^v(\d+)\.(\d+)$")
_CODES_TRANSITORIOS = {1, 2, 4, 17, 32, 613}


def _log_fallo_silencioso(contexto: str, exc: Exception) -> None:
    """Deja traza del fallo sin volcar credenciales ni detalles sensibles."""
    print(
        f"[meta_api] {contexto}: {type(exc).__name__}: {str(exc)[:140]}",
        file=sys.stderr,
    )


def _extraer_num_version(ver: str) -> int:
    m = re.search(r"v(\d+)", str(ver or ""))
    return int(m.group(1)) if m else 27


def _es_version_valida(ver: str) -> bool:
    v = str(ver or "").strip()
    return bool(_VER_RE.fullmatch(v)) and _extraer_num_version(v) >= 27


def _resolver_account_id(account_id: str = "") -> str:
    return (
        account_id
        or os.environ.get("META_ACCOUNT_ID", "")
        or os.environ.get("META_IG_ID", "")
    ).strip()


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"} if token else {}


def _safe_json_obj(resp) -> dict:
    try:
        if resp.text.strip().startswith("{"):
            data = resp.json()
            return data if isinstance(data, dict) else {}
    except Exception as e:
        _log_fallo_silencioso("_safe_json_obj", e)
    return {}


def _sheets_exec(req):
    for intento in range(3):
        try:
            return req.execute()
        except Exception as e:
            status = getattr(getattr(e, "resp", None), "status", None)
            if status in (429, 500, 503) and intento < 2:
                time.sleep(3 * (intento + 1))
                continue
            raise


def asegurar_tab_config(sheets_svc, sheet_id: str) -> bool:
    """Crea la pestaña Config_Sistema con su cabecera si todavía no existe."""
    if not sheets_svc or not sheet_id:
        return False
    try:
        meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=sheet_id))
        existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
        if TAB_CONFIG not in existentes:
            _sheets_exec(
                sheets_svc.spreadsheets().batchUpdate(
                    spreadsheetId=sheet_id,
                    body={"requests": [{"addSheet": {"properties": {"title": TAB_CONFIG}}}]},
                )
            )
            _sheets_exec(
                sheets_svc.spreadsheets().values().update(
                    spreadsheetId=sheet_id,
                    range=f"'{TAB_CONFIG}'!A1:C1",
                    valueInputOption="RAW",
                    body={"values": [["Clave", "Valor", "Nota"]]},
                )
            )
            print(f"[meta_api] Pestaña '{TAB_CONFIG}' creada con cabecera Clave | Valor | Nota")
        _CACHE_CONFIG_FALTA.discard(sheet_id)
        return True
    except Exception as e:
        _log_fallo_silencioso("asegurar_tab_config", e)
        return False


def leer_version_meta_config(sheets_svc=None, sheet_id: str = "") -> str:
    global _CACHE_VER_MEM, _CACHE_SHEET_ID
    if _CACHE_VER_MEM and (not sheet_id or sheet_id == _CACHE_SHEET_ID):
        return _CACHE_VER_MEM
    if sheets_svc and sheet_id and sheet_id not in _CACHE_CONFIG_FALTA:
        for intento in range(2):
            try:
                res = _sheets_exec(
                    sheets_svc.spreadsheets().values().get(
                        spreadsheetId=sheet_id, range=f"'{TAB_CONFIG}'!A2:B30"
                    )
                ).get("values", [])
                for r in res:
                    if len(r) >= 2 and str(r[0]).strip() == "META_GRAPH_VERSION":
                        v = str(r[1]).strip()
                        if _es_version_valida(v):
                            _CACHE_VER_MEM = v
                            _CACHE_SHEET_ID = sheet_id
                            return v
                break
            except Exception as e:
                if "Unable to parse range" in str(e) or "not found" in str(e).lower():
                    if intento == 0 and asegurar_tab_config(sheets_svc, sheet_id):
                        continue
                    _CACHE_CONFIG_FALTA.add(sheet_id)
                    print(f"[meta_api] Pestaña '{TAB_CONFIG}' ausente; uso versión por entorno/base", file=sys.stderr)
                else:
                    _log_fallo_silencioso("leer_version_meta_config", e)
                break
    env_ver = os.environ.get("META_GRAPH_VERSION", "").strip()
    if _es_version_valida(env_ver):
        return env_ver
    return META_VERSION_BASE


def guardar_version_meta_config(version: str, sheets_svc=None, sheet_id: str = "") -> None:
    global _CACHE_VER_MEM, _CACHE_SHEET_ID
    if not _es_version_valida(version):
        return
    _CACHE_VER_MEM = version
    if not sheets_svc or not sheet_id:
        return
    _CACHE_SHEET_ID = sheet_id
    _CACHE_CONFIG_FALTA.discard(sheet_id)
    try:
        if not asegurar_tab_config(sheets_svc, sheet_id):
            return

        rows = _sheets_exec(
            sheets_svc.spreadsheets().values().get(
                spreadsheetId=sheet_id, range=f"'{TAB_CONFIG}'!A2:C"
            )
        ).get("values", [])
        for idx, r in enumerate(rows, start=2):
            if r and str(r[0]).strip() == "META_GRAPH_VERSION":
                _sheets_exec(
                    sheets_svc.spreadsheets().values().update(
                        spreadsheetId=sheet_id,
                        range=f"'{TAB_CONFIG}'!B{idx}",
                        valueInputOption="RAW",
                        body={"values": [[version]]},
                    )
                )
                return
        _sheets_exec(
            sheets_svc.spreadsheets().values().append(
                spreadsheetId=sheet_id,
                range=f"'{TAB_CONFIG}'!A:C",
                valueInputOption="RAW",
                body={
                    "values": [[
                        "META_GRAPH_VERSION",
                        version,
                        "Negociada automáticamente por meta_api.py",
                    ]]
                },
            )
        )
    except Exception as e:
        _log_fallo_silencioso("guardar_version_meta_config", e)


def es_error_version_obsoleta(resp_json: dict) -> bool:
    if not isinstance(resp_json, dict):
        return False
    err = resp_json.get("error") or {}
    if not isinstance(err, dict):
        return False
    code = err.get("code")
    msg = str(err.get("message") or "").lower()
    return (
        code == 2635
        or "deprecated" in msg
        or "unsupported version" in msg
        or "has been shut down" in msg
    )


def _probar_version_detalle(version: str, account_id: str, token: str) -> str:
    """Devuelve 'OK' | 'DEPRECATED' | 'TOKEN_INVALIDO' | 'TRANSIENT' | 'OTHER'."""
    if not account_id or not token or not _es_version_valida(version):
        return "OTHER"
    try:
        r = _HTTP.get(
            f"https://graph.facebook.com/{version}/{account_id}",
            params={"fields": "id"},
            headers=_auth_headers(token),
            timeout=12,
        )
        j = _safe_json_obj(r)
        if r.status_code == 200 and j.get("id"):
            return "OK"
        err_raw = j.get("error")
        err = err_raw if isinstance(err_raw, dict) else {}
        code = err.get("code")
        if code == 190:
            return "TOKEN_INVALIDO"
        if es_error_version_obsoleta(j):
            return "DEPRECATED"
        if r.status_code in (429, 500, 502, 503, 504) or code in _CODES_TRANSITORIOS:
            return "TRANSIENT"
        return "OTHER"
    except Exception:
        return "TRANSIENT"


def probar_version_viva(version: str, account_id: str, token: str) -> tuple[bool, bool]:
    """Devuelve (funciona_ok, es_error_deprecacion)."""
    estado = _probar_version_detalle(version, account_id, token)
    return estado == "OK", estado == "DEPRECATED"


def verificar_salud_token_meta(
    account_id: str = "",
    token: str = "",
    sheets_svc=None,
    sheet_id: str = "",
) -> tuple[bool, str]:
    acc = _resolver_account_id(account_id)
    tok = (token or os.environ.get("META_ACCESS_TOKEN", "")).strip()
    if not acc or not tok:
        return True, "Sin credenciales Meta configuradas en este workflow"
    ver = leer_version_meta_config(sheets_svc, sheet_id)
    try:
        r = _HTTP.get(
            f"https://graph.facebook.com/{ver}/{acc}",
            params={"fields": "id,username"},
            headers=_auth_headers(tok),
            timeout=12,
        )
        j = _safe_json_obj(r)
        if r.status_code == 200 and j.get("id"):
            return True, f"Token Meta OK (@{j.get('username') or acc}, {ver})"
        err_raw = j.get("error")
        err = err_raw if isinstance(err_raw, dict) else {}
        code = err.get("code")
        msg = str(err.get("message") or f"HTTP {r.status_code}")
        if code == 190:
            return False, f"META_ACCESS_TOKEN caducado o revocado (code 190): {msg[:140]}"
        if es_error_version_obsoleta(j):
            nueva_v = resolver_version_meta(acc, tok, sheets_svc, sheet_id, forzar_probe=True)
            if nueva_v != ver:
                return True, f"Versión Meta auto-actualizada a {nueva_v}"
            return False, f"Versión Meta obsoleta ({ver}) y sin versión superior disponible"
        return False, f"Error Meta API (code {code}): {msg[:140]}"
    except Exception as e:
        return True, f"Aviso red comprobando token Meta: {str(e)[:90]}"


def resolver_version_meta(
    account_id: str = "",
    token: str = "",
    sheets_svc=None,
    sheet_id: str = "",
    forzar_probe: bool = False,
) -> str:
    actual = leer_version_meta_config(sheets_svc, sheet_id)
    account_id = _resolver_account_id(account_id)
    token = (token or os.environ.get("META_ACCESS_TOKEN", "")).strip()
    if not account_id or not token:
        return actual

    estado_act = _probar_version_detalle(actual, account_id, token)
    if estado_act == "OK" and not forzar_probe:
        return actual
    if estado_act in ("TOKEN_INVALIDO", "TRANSIENT"):
        return actual

    n_base = _extraer_num_version(actual)
    mejor_viva = actual if estado_act == "OK" else ""
    fallos_seguidos = 0
    for nv in range(n_base + 1, n_base + 7):
        cand = f"v{nv}.0"
        est_c = _probar_version_detalle(cand, account_id, token)
        if est_c == "OK":
            mejor_viva = cand
            fallos_seguidos = 0
            if not forzar_probe:
                break
        elif est_c in ("TOKEN_INVALIDO", "TRANSIENT"):
            break
        else:
            fallos_seguidos += 1
            if fallos_seguidos >= 2:
                break

    if mejor_viva and mejor_viva != actual:
        guardar_version_meta_config(mejor_viva, sheets_svc, sheet_id)
        print(f"   ✓ [Meta Auto-Upgrade] Versión actualizada automáticamente: {actual} -> {mejor_viva}")
        return mejor_viva
    return actual


def meta_url(path: str, version: str = "") -> str:
    ver_raw = str(version or _CACHE_VER_MEM or META_VERSION_BASE).strip()
    ver = ver_raw if _es_version_valida(ver_raw) else META_VERSION_BASE
    return f"https://graph.facebook.com/{ver}/{str(path or '').lstrip('/')}"