import os
import re
import requests

META_VERSION_BASE = "v27.0"
TAB_CONFIG = "Config_Sistema"
_CACHE_VER_MEM = ""


def _extraer_num_version(ver: str) -> int:
    m = re.search(r"v(\d+)", str(ver or ""))
    return int(m.group(1)) if m else 27


def _resolver_account_id(account_id: str = "") -> str:
    return (
        account_id
        or os.environ.get("META_ACCOUNT_ID", "")
        or os.environ.get("META_IG_ID", "")
    ).strip()


def leer_version_meta_config(sheets_svc=None, sheet_id: str = "") -> str:
    global _CACHE_VER_MEM
    if _CACHE_VER_MEM:
        return _CACHE_VER_MEM
    if sheets_svc and sheet_id:
        try:
            res = sheets_svc.spreadsheets().values().get(
                spreadsheetId=sheet_id, range=f"'{TAB_CONFIG}'!A2:B30"
            ).execute().get("values", [])
            for r in res:
                if len(r) >= 2 and str(r[0]).strip() == "META_GRAPH_VERSION":
                    v = str(r[1]).strip()
                    if re.match(r"^v\d+\.\d+$", v) and _extraer_num_version(v) >= 27:
                        _CACHE_VER_MEM = v
                        return v
        except Exception:
            pass
    return META_VERSION_BASE


def guardar_version_meta_config(version: str, sheets_svc=None, sheet_id: str = ""):
    global _CACHE_VER_MEM
    if not re.match(r"^v\d+\.\d+$", str(version or "")):
        return
    _CACHE_VER_MEM = version
    if not sheets_svc or not sheet_id:
        return
    try:
        meta = sheets_svc.spreadsheets().get(spreadsheetId=sheet_id).execute()
        existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
        if TAB_CONFIG not in existentes:
            sheets_svc.spreadsheets().batchUpdate(
                spreadsheetId=sheet_id,
                body={"requests": [{"addSheet": {"properties": {"title": TAB_CONFIG}}}]},
            ).execute()
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=f"'{TAB_CONFIG}'!A1:C1",
                valueInputOption="RAW",
                body={"values": [["Clave", "Valor", "Nota"]]},
            ).execute()

        rows = sheets_svc.spreadsheets().values().get(
            spreadsheetId=sheet_id, range=f"'{TAB_CONFIG}'!A2:C"
        ).execute().get("values", [])
        for idx, r in enumerate(rows, start=2):
            if r and str(r[0]).strip() == "META_GRAPH_VERSION":
                sheets_svc.spreadsheets().values().update(
                    spreadsheetId=sheet_id,
                    range=f"'{TAB_CONFIG}'!B{idx}",
                    valueInputOption="RAW",
                    body={"values": [[version]]},
                ).execute()
                return
        sheets_svc.spreadsheets().values().append(
            spreadsheetId=sheet_id,
            range=f"'{TAB_CONFIG}'!A:C",
            valueInputOption="RAW",
            body={"values": [["META_GRAPH_VERSION", version, "Negociada automáticamente por meta_api.py"]]},
        ).execute()
    except Exception:
        pass


def es_error_version_obsoleta(resp_json: dict) -> bool:
    err = (resp_json or {}).get("error") or {}
    code = err.get("code")
    msg = str(err.get("message") or "").lower()
    return code == 2635 or "deprecated" in msg or "unsupported version" in msg or "has been shut down" in msg


def probar_version_viva(version: str, account_id: str, token: str) -> tuple[bool, bool]:
    """Devuelve (funciona_ok, es_error_deprecacion)."""
    if not account_id or not token:
        return False, False
    try:
        r = requests.get(
            f"https://graph.facebook.com/{version}/{account_id}",
            params={"fields": "id", "access_token": token},
            timeout=12,
        )
        j = r.json() if r.text.strip().startswith("{") else {}
        if r.status_code == 200 and j.get("id"):
            return True, False
        return False, es_error_version_obsoleta(j)
    except Exception:
        return False, False


def verificar_salud_token_meta(account_id: str = "", token: str = "", sheets_svc=None, sheet_id: str = "") -> tuple[bool, str]:
    acc = _resolver_account_id(account_id)
    tok = (token or os.environ.get("META_ACCESS_TOKEN", "")).strip()
    if not acc or not tok:
        return True, "Sin credenciales Meta configuradas en este workflow"
    ver = leer_version_meta_config(sheets_svc, sheet_id)
    try:
        r = requests.get(
            f"https://graph.facebook.com/{ver}/{acc}",
            params={"fields": "id,username", "access_token": tok},
            timeout=12,
        )
        j = r.json() if r.text.strip().startswith("{") else {}
        if r.status_code == 200 and j.get("id"):
            return True, f"Token Meta OK (@{j.get('username') or acc}, {ver})"
        err = j.get("error") or {}
        code = err.get("code")
        msg = str(err.get("message") or f"HTTP {r.status_code}")
        if code == 190:
            return False, f"META_ACCESS_TOKEN caducado o revocado (code 190): {msg[:140]}"
        if es_error_version_obsoleta(j):
            nueva_v = resolver_version_meta(acc, tok, sheets_svc, sheet_id, forzar_probe=True)
            return True, f"Versión Meta auto-actualizada a {nueva_v}"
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

    ok_act, depr = probar_version_viva(actual, account_id, token)
    if ok_act and not forzar_probe:
        return actual

    n_base = _extraer_num_version(actual)
    rango = range(n_base + 1, n_base + 7) if (depr or not ok_act or forzar_probe) else ()
    mejor_viva = actual if ok_act else ""
    for nv in rango:
        cand = f"v{nv}.0"
        ok_c, _ = probar_version_viva(cand, account_id, token)
        if ok_c:
            mejor_viva = cand
            if not forzar_probe:
                break

    if mejor_viva and mejor_viva != actual:
        guardar_version_meta_config(mejor_viva, sheets_svc, sheet_id)
        print(f"   ✓ [Meta Auto-Upgrade] Versión actualizada automáticamente: {actual} -> {mejor_viva}")
        return mejor_viva
    return actual


def meta_url(path: str, version: str = "") -> str:
    ver = version or _CACHE_VER_MEM or META_VERSION_BASE
    return f"https://graph.facebook.com/{ver}/{str(path or '').lstrip('/')}"