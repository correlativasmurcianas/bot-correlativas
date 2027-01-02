from __future__ import annotations

import atexit
import base64
from collections.abc import Callable
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time
from typing import Any

genai: Any = None
types: Any = None
try:
    from google import genai as _genai
    from google.genai import types as _types

    genai = _genai
    types = _types
except Exception as e:
    print(f"   [ia_comite L25] {type(e).__name__}: {str(e)[:60]}")

Image: Any = None
ImageOps: Any = None
try:
    from PIL import Image as _Image, ImageOps as _ImageOps

    Image = _Image
    ImageOps = _ImageOps
except Exception as e:
    print(f"   [ia_comite L35] {type(e).__name__}: {str(e)[:60]}")

requests: Any = None
try:
    import requests as _requests

    requests = _requests
except Exception as e:
    print(f"   [ia_comite L43] {type(e).__name__}: {str(e)[:60]}")

pymupdf: Any = None
try:
    import pymupdf as _pymupdf

    pymupdf = _pymupdf
except Exception as e:
    print(f"   [ia_comite L51] {type(e).__name__}: {str(e)[:60]}")

MODELOS_GEMINI_RESPALDO_FIJO = [
    "gemini-helium",
    "gemini-4-hydrogen",
    "gemini-3.5-flash-lite",
]

_GEMINI_EXCLUIR_RE = re.compile(
    r"(?:pro|ultra|argon|carbon|neon|titanium|tts|image|imagen|veo|embed|decision|aqa|"
    r"robotics|computer|research|live|audio|nano|transcribe|lyria|learnlm|"
    r"customtools|latest|gemma|omni|antigravity|exp-|\b1\.0\b|\b1\.5\b|\b2\.0\b|\b2\.5\b|\b3\.[0-4]\b)"
)

_REGEX_SANITIZAR_QS = re.compile(
    r"(api_?key|access_token|refresh_token|client_secret|key|token|secret)=([^&\s\"']+)",
    re.IGNORECASE,
)
_REGEX_SANITIZAR_BEARER = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]{12,}", re.IGNORECASE)
_REGEX_SANITIZAR_PREFIJOS = re.compile(
    r"\b(?:AIza[0-9A-Za-z_-]{20,}|gsk_[0-9A-Za-z]{16,}|ghp_[0-9A-Za-z]{20,}|"
    r"gho_[0-9A-Za-z]{20,}|github_pat_[0-9A-Za-z_]{20,}|sk-[0-9A-Za-z_-]{20,}|"
    r"EA[A-Za-z0-9]{24,})\b"
)

_LOCK = threading.RLock()
_TLS = threading.local()

_GEMINI_AGOTADOS: set[tuple[int, str]] = set()
_GEMINI_AGOTADOS_PERM: set[tuple[int, str]] = set()
_GEMINI_KEYS_PERM_BAD: set[int] = set()
_GEMINI_COOLDOWN: dict[tuple[int, str], float] = {}
_GEMINI_MOD_AGOTADO: set[str] = set()
_CLIENTES_GEMINI: dict[tuple[str, int], Any] = {}

_PROVS_AGOTADOS: set[tuple[str, str]] = set()
_PROVS_PERM_DISABLED: set[str] = set()
_PROVS_MOD_COOLDOWN: dict[tuple[str, str, str], float] = {}
_PROVS_RED_COOLDOWN: dict[str, float] = {}
_CACHE_MODELOS: dict[str, list[str]] = {}
_CACHE_MODELOS_EXP: dict[str, float] = {}
_PROMPT_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_PROMPT_CACHE_TTL = 3600.0
_ULTIMO_PROVEEDOR_GLOBAL = ""

_HTTP_SESSION: Any = requests.Session() if requests is not None else None

MAX_INLINE_BYTES = 18 * 1024 * 1024
_DISCOVERY_FALLBACK_TTL = 600.0
_MAX_PROMPT_CACHE = 256

# Caché de prompts por hash en disco (persistencia entre runs; Nivel A: código listo,
# persistencia entre runs depende del workflow -> Nivel B)
_CACHE_DISCO_PATH = "estado/prompt_cache.json"
_CACHE_DISCO_TTL_S = 7 * 86400  # 7 días


def _cache_disco_leer() -> dict[str, tuple[float, dict[str, Any]]]:
    """Lee el caché de prompts desde disco. Devuelve {} si no existe o está corrupto."""
    try:
        p = Path(_CACHE_DISCO_PATH)
        if not p.is_file():
            return {}
        d = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            return {}
        ahora = time.time()
        salida: dict[str, tuple[float, dict[str, Any]]] = {}
        for k, v in d.items():
            if not isinstance(v, list) or len(v) != 2:
                continue
            ts, val = v
            if ahora - ts > _CACHE_DISCO_TTL_S:
                continue
            salida[k] = (float(ts), val)
        return salida
    except Exception:
        return {}


def _cache_disco_escribir(entrada: dict[str, tuple[float, dict[str, Any]]]) -> None:
    """Escribe el caché de prompts a disco (formato serializable)."""
    try:
        p = Path(_CACHE_DISCO_PATH)
        p.parent.mkdir(parents=True, exist_ok=True)
        serializable = {k: [ts, val] for k, (ts, val) in entrada.items()}
        p.write_text(json.dumps(serializable, ensure_ascii=False), encoding="utf-8")
    except Exception as exc:
        print(
            f"   ⚠️ [ia_comite] No se pudo guardar el caché de prompts en disco: "
            f"{type(exc).__name__}: {str(exc)[:120]}"
        )


# Telemetría persistente y merge-on-write en Config_Sistema (Google Sheets)
_TEL_KEY = "IA_TELEMETRIA_JSON"
_TEL_TAB = "Config_Sistema"
_TEL_DESACTIVADA = False
_TEL_DATA: dict[str, dict[str, Any]] = {}
_TEL_DELTAS: dict[str, dict[str, Any]] = {}
_TEL_LOADED = False
_TEL_DIRTY = False
_TEL_ROW_IDX: int | None = None
_TEL_ATEXIT_REG = False
_TEL_MAX_ENTRIES = 60
_TEL_RETENCION_S = 30 * 86400

_CUOTA_BIAS: dict[str, float] = {
    "Groq": 18.0,
    "Z.AI": 7.5,
    "NVIDIA": 6.5,
    "Cloudflare": 5.5,
    "SambaNova": 4.5,
    "Cohere": 4.0,
    "OpenRouter": 3.0,
    "Mistral": 0.5,
    "Gemini": 1.0,
}

_COOLDOWNS_PERSIST: dict[str, int] = {
    "401": 86400,
    "402": 86400,
    "404": 43200,
    "429_day": 21600,
    "bad_json": 7200,
    "429_min": 900,
    "net": 600,
}

_THINKING_POR_TAREA: dict[str, str] = {
    "extraer": "MINIMAL",
    "clasificar": "MINIMAL",
    "auditar": "LOW",
    "general": "LOW",
    "estrategia": "MEDIUM",
    "programar": "MEDIUM",
    "debug": "HIGH",
}


def _sanear_log(txt: object) -> str:
    s = str(txt or "")
    s = _REGEX_SANITIZAR_QS.sub(r"\1=***", s)
    s = _REGEX_SANITIZAR_BEARER.sub(r"\1***", s)
    s = _REGEX_SANITIZAR_PREFIJOS.sub("***", s)
    return s


def _set_ultimo_proveedor(prov: str) -> None:
    global _ULTIMO_PROVEEDOR_GLOBAL
    _TLS.ultimo_proveedor = prov
    with _LOCK:
        _ULTIMO_PROVEEDOR_GLOBAL = prov


def obtener_ultimo_proveedor() -> str:
    val = getattr(_TLS, "ultimo_proveedor", "")
    if val:
        return str(val)
    with _LOCK:
        return _ULTIMO_PROVEEDOR_GLOBAL


def reset_cache_ram() -> None:
    """Limpia cachés en RAM y estados de cooldown locales (útil para tests y recargas)."""
    with _LOCK:
        _PROMPT_CACHE.clear()
        _CACHE_MODELOS.clear()
        _CACHE_MODELOS_EXP.clear()
        _GEMINI_AGOTADOS.clear()
        _GEMINI_COOLDOWN.clear()
        _GEMINI_MOD_AGOTADO.clear()
        _PROVS_AGOTADOS.clear()
        _PROVS_PERM_DISABLED.clear()
        _PROVS_MOD_COOLDOWN.clear()
        _PROVS_RED_COOLDOWN.clear()
        _CLIENTES_GEMINI.clear()
    _set_ultimo_proveedor("")


def _sheet_id_limpio() -> str:
    raw = os.environ.get("SHEET_ID", "").strip()
    return raw.split("/d/")[1].split("/")[0] if "/d/" in raw else raw


def _build_sheets_tel() -> tuple[Any, str]:
    sa_raw = os.environ.get("GCP_SA_KEY", "").strip()
    sheet_id = _sheet_id_limpio()
    if not sa_raw or not sheet_id or sheet_id == "test_sheet":
        return None, ""
    if os.environ.get("IA_TELEMETRIA_DISABLE", "").strip() == "1":
        return None, ""
    try:
        from google.oauth2 import service_account
        from googleapiclient.discovery import build

        creds = service_account.Credentials.from_service_account_info(
            json.loads(sa_raw),
            scopes=["https://www.googleapis.com/auth/spreadsheets"],
        )
        return build("sheets", "v4", credentials=creds, cache_discovery=False), sheet_id
    except Exception:
        return None, ""


def _asegurar_config_sistema(svc: Any, sheet_id: str) -> bool:
    try:
        from meta_api import asegurar_tab_config

        return bool(asegurar_tab_config(svc, sheet_id))
    except Exception:
        return False


def _leer_tel_sheets(svc: Any, sheet_id: str) -> tuple[int | None, dict[str, dict[str, Any]]]:
    resp = (
        svc.spreadsheets()
        .values()
        .get(spreadsheetId=sheet_id, range=f"'{_TEL_TAB}'!A2:B200")
        .execute()
    )
    rows = resp.get("values", []) if isinstance(resp, dict) else []
    for idx, r in enumerate(rows, start=2):
        if isinstance(r, list) and len(r) >= 2 and str(r[0]).strip() == _TEL_KEY:
            try:
                parsed = json.loads(str(r[1] or "{}"))
                if isinstance(parsed, dict):
                    return idx, {str(k): v for k, v in parsed.items() if isinstance(v, dict)}
            except Exception:
                return idx, {}
    return None, {}


def _cargar_telemetria_si_aplica() -> None:
    global _TEL_LOADED, _TEL_ROW_IDX, _TEL_ATEXIT_REG, _TEL_DESACTIVADA
    with _LOCK:
        if _TEL_LOADED:
            return
        _TEL_LOADED = True
        if not _TEL_ATEXIT_REG:
            atexit.register(_volcar_telemetria_si_dirty)
            _TEL_ATEXIT_REG = True
    svc, sheet_id = _build_sheets_tel()
    if svc is None:
        return
    try:
        row_idx, data = _leer_tel_sheets(svc, sheet_id)
        with _LOCK:
            _TEL_ROW_IDX = row_idx
            for k, v in data.items():
                if k not in _TEL_DATA:
                    _TEL_DATA[k] = v
    except Exception as e:
        msg = str(e)
        if "Unable to parse range" in msg or "not found" in msg.lower():
            if _asegurar_config_sistema(svc, sheet_id):
                try:
                    row_idx, data = _leer_tel_sheets(svc, sheet_id)
                    with _LOCK:
                        _TEL_ROW_IDX = row_idx
                        for k, v in data.items():
                            if k not in _TEL_DATA:
                                _TEL_DATA[k] = v
                    print(f"   [ia_comite] Pestaña '{_TEL_TAB}' creada; telemetría persistente activada.")
                    return
                except Exception as e2:
                    print(f"   [ia_comite L246] {type(e2).__name__}: {str(e2)[:60]}")
            _TEL_DESACTIVADA = True
            print(f"   [ia_comite] Telemetría solo en RAM: falta la pestaña '{_TEL_TAB}' en el Sheet")
        else:
            print(f"   [ia_comite L246] {type(e).__name__}: {msg[:60]}")


def _compactar_telemetria(mapa: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    ahora = time.time()
    vivos = {
        k: v
        for k, v in mapa.items()
        if isinstance(v, dict) and (ahora - float(v.get("ts") or 0)) <= _TEL_RETENCION_S
    }
    if len(vivos) > _TEL_MAX_ENTRIES:
        ordenados = sorted(vivos.items(), key=lambda kv: float(kv[1].get("ts") or 0), reverse=True)
        vivos = dict(ordenados[:_TEL_MAX_ENTRIES])
    return vivos


def _merge_tel(
    remoto: dict[str, dict[str, Any]], deltas: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    merged = copy.deepcopy(remoto)
    for k, d in deltas.items():
        st = merged.setdefault(
            k,
            {
                "ok": 0, "bad": 0, "e429": 0, "e402": 0, "e404": 0, "enet": 0,
                "sb": 0, "s4": 0, "sn": 0, "lat": 0, "cool": 0, "ts": 0, "err": "",
            },
        )
        for campo in ("ok", "bad", "e429", "e402", "e404", "enet"):
            st[campo] = int(st.get(campo) or 0) + int(d.get(campo) or 0)
        if int(d.get("ts") or 0) >= int(st.get("ts") or 0):
            st["ts"] = int(d.get("ts") or st.get("ts") or 0)
            st["sb"] = int(d.get("sb") or 0)
            st["s4"] = int(d.get("s4") or 0)
            st["sn"] = int(d.get("sn") or 0)
            st["cool"] = int(d.get("cool") or 0)
            st["err"] = str(d.get("err") or "")
            lat_d = int(d.get("lat") or 0)
            if lat_d > 0:
                old_lat = float(st.get("lat") or 0)
                st["lat"] = int(lat_d if old_lat <= 0 else (old_lat * 0.65 + lat_d * 0.35))
    return _compactar_telemetria(merged)


def _volcar_telemetria_si_dirty() -> None:
    global _TEL_DIRTY, _TEL_ROW_IDX
    with _LOCK:
        if _TEL_DESACTIVADA or not _TEL_DIRTY or not _TEL_DELTAS:
            return
        deltas_snap = copy.deepcopy(_TEL_DELTAS)
    svc, sheet_id = _build_sheets_tel()
    if svc is None:
        return
    try:
        row_idx, remoto = _leer_tel_sheets(svc, sheet_id)
        fusionado = _merge_tel(remoto, deltas_snap)
        payload = json.dumps(fusionado, separators=(",", ":"), ensure_ascii=True)
        if len(payload) > 45000:
            top30 = dict(sorted(fusionado.items(), key=lambda kv: float(kv[1].get("ts") or 0), reverse=True)[:30])
            payload = json.dumps(top30, separators=(",", ":"), ensure_ascii=True)
            if len(payload) > 45000:
                return
        if row_idx is not None:
            svc.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=f"'{_TEL_TAB}'!B{row_idx}",
                valueInputOption="RAW",
                body={"values": [[payload]]},
            ).execute()
            with _LOCK:
                _TEL_ROW_IDX = row_idx
        else:
            meta = svc.spreadsheets().get(spreadsheetId=sheet_id).execute()
            tabs = {
                str(s["properties"]["title"])
                for s in (meta.get("sheets") or [])
                if isinstance(s, dict) and isinstance(s.get("properties"), dict)
            }
            if _TEL_TAB not in tabs and not _asegurar_config_sistema(svc, sheet_id):
                return
            svc.spreadsheets().values().append(
                spreadsheetId=sheet_id,
                range=f"'{_TEL_TAB}'!A:C",
                valueInputOption="RAW",
                body={"values": [[_TEL_KEY, payload, "Telemetria persistente merge-on-write (ia_comite.py)"]]},
            ).execute()
        with _LOCK:
            _TEL_DELTAS.clear()
            _TEL_DIRTY = False
    except Exception as e:
        print(f"   [ia_comite L336] {type(e).__name__}: {str(e)[:60]}")


def _registrar_tel(prov: str, mod: str, resultado: str, lat_ms: float = 0.0) -> None:
    global _TEL_DIRTY
    _cargar_telemetria_si_aplica()
    k = f"{prov}/{mod}"[:90]
    ahora = int(time.time())
    with _LOCK:
        st = _TEL_DATA.setdefault(
            k,
            {"ok": 0, "bad": 0, "e429": 0, "e402": 0, "e404": 0, "enet": 0, "sb": 0, "s4": 0, "sn": 0, "lat": 0, "cool": 0, "ts": ahora, "err": ""},
        )
        dl = _TEL_DELTAS.setdefault(
            k,
            {"ok": 0, "bad": 0, "e429": 0, "e402": 0, "e404": 0, "enet": 0, "sb": 0, "s4": 0, "sn": 0, "lat": 0, "cool": 0, "ts": ahora, "err": ""},
        )
        st["ts"] = ahora
        dl["ts"] = ahora
        if resultado == "ok":
            st["ok"] = int(st.get("ok") or 0) + 1
            dl["ok"] = int(dl.get("ok") or 0) + 1
            st["sb"] = st["s4"] = st["sn"] = st["cool"] = 0
            dl["sb"] = dl["s4"] = dl["sn"] = dl["cool"] = 0
            st["err"] = dl["err"] = ""
            if lat_ms > 0:
                old_lat = float(st.get("lat") or 0)
                st["lat"] = int(lat_ms if old_lat <= 0 else (old_lat * 0.7 + lat_ms * 0.3))
                dl["lat"] = int(lat_ms)
        elif resultado == "bad_json":
            st["bad"] = int(st.get("bad") or 0) + 1
            dl["bad"] = int(dl.get("bad") or 0) + 1
            st["sb"] = int(st.get("sb") or 0) + 1
            st["err"] = "bad_json"
            if st["sb"] >= 3:
                st["cool"] = ahora + _COOLDOWNS_PERSIST["bad_json"]
            dl["sb"], dl["cool"], dl["err"] = st["sb"], st["cool"], st["err"]
        elif resultado in ("401", "402"):
            st["e402"] = int(st.get("e402") or 0) + 1
            dl["e402"] = int(dl.get("e402") or 0) + 1
            st["cool"] = dl["cool"] = ahora + _COOLDOWNS_PERSIST["402"]
            st["err"] = dl["err"] = resultado
        elif resultado == "404":
            st["e404"] = int(st.get("e404") or 0) + 1
            dl["e404"] = int(dl.get("e404") or 0) + 1
            st["cool"] = dl["cool"] = ahora + _COOLDOWNS_PERSIST["404"]
            st["err"] = dl["err"] = "404"
        elif resultado == "429_day":
            st["e429"] = int(st.get("e429") or 0) + 1
            dl["e429"] = int(dl.get("e429") or 0) + 1
            st["cool"] = dl["cool"] = ahora + _COOLDOWNS_PERSIST["429_day"]
            st["err"] = dl["err"] = "429_day"
        elif resultado == "429_min":
            st["e429"] = int(st.get("e429") or 0) + 1
            dl["e429"] = int(dl.get("e429") or 0) + 1
            st["s4"] = int(st.get("s4") or 0) + 1
            st["err"] = "429_min"
            if st["s4"] >= 3:
                st["cool"] = ahora + _COOLDOWNS_PERSIST["429_min"]
            dl["s4"], dl["cool"], dl["err"] = st["s4"], st["cool"], st["err"]
        elif resultado == "net":
            st["enet"] = int(st.get("enet") or 0) + 1
            dl["enet"] = int(dl.get("enet") or 0) + 1
            st["sn"] = int(st.get("sn") or 0) + 1
            st["err"] = "net"
            if st["sn"] >= 3:
                st["cool"] = ahora + _COOLDOWNS_PERSIST["net"]
            dl["sn"], dl["cool"], dl["err"] = st["sn"], st["cool"], st["err"]
        _TEL_DIRTY = True


def _en_cooldown_persistente(prov: str, mod: str) -> bool:
    _cargar_telemetria_si_aplica()
    with _LOCK:
        st = _TEL_DATA.get(f"{prov}/{mod}"[:90])
        if not st:
            return False
        return time.time() < float(st.get("cool") or 0)


def _score_modelo(prov: str, mod: str, tarea: str = "general") -> float:
    _cargar_telemetria_si_aplica()
    bias = _CUOTA_BIAS.get(prov, 0.0)
    ml = mod.lower()
    if tarea == "programar":
        if any(x in ml for x in ("coder", "deepseek-v3", "helium", "hydrogen", "gpt-oss-120b", "glm-4.7", "glm-5.3")):
            bias += 10.0
        elif "lite" in ml or "20b" in ml:
            bias -= 8.0
    elif tarea in ("extraer", "clasificar"):
        if "helium" in ml or "lite" in ml or "gpt-oss-20b" in ml:
            bias += 6.0
    with _LOCK:
        st = _TEL_DATA.get(f"{prov}/{mod}"[:90])
        if not st:
            return 70.0 + bias
        if time.time() < float(st.get("cool") or 0):
            return -1000.0 + bias
        ok = float(st.get("ok") or 0)
        bad = float(st.get("bad") or 0)
        fallos_duros = float(st.get("e429") or 0) * 0.5 + float(st.get("enet") or 0) * 0.4 + float(st.get("e402") or 0)
        lat = float(st.get("lat") or 0)
    total = ok + bad + fallos_duros
    tasa_ok = (ok + 2.0) / (total + 3.0)
    tasa_bad = bad / max(1.0, ok + bad)
    lat_pen = min(lat / 300.0, 22.0)
    return tasa_ok * 100.0 - tasa_bad * 45.0 - lat_pen + bias


def obtener_resumen_telemetria(top_n: int = 8) -> str:
    _cargar_telemetria_si_aplica()
    with _LOCK:
        snap = copy.deepcopy(_TEL_DATA)
    if not snap:
        return "Sin telemetría histórica aún"
    ahora = time.time()
    pares: list[tuple[int, str]] = []
    for k, st in snap.items():
        ok = int(st.get("ok") or 0)
        tot = ok + int(st.get("bad") or 0) + int(st.get("e429") or 0) + int(st.get("enet") or 0) + int(st.get("e402") or 0)
        if tot == 0:
            continue
        if ahora < float(st.get("cool") or 0):
            rem_m = max(1, int((float(st["cool"]) - ahora) / 60))
            pares.append((-1, f"{k}:COOL({st.get('err', '')},{rem_m}m)"))
        else:
            pct = int(round(100.0 * ok / tot))
            lat = int(st.get("lat") or 0)
            pares.append((pct * 100 - min(lat // 50, 99), f"{k}:{pct}%/{lat}ms"))
    pares.sort(key=lambda x: x[0], reverse=True)
    return " | ".join(txt for _, txt in pares[:top_n]) or "Sin muestras"


def obtener_estado_circuitos() -> dict[str, int]:
    ahora = time.time()
    with _LOCK:
        return {
            "gemini_keys_invalidas": len(_GEMINI_KEYS_PERM_BAD),
            "gemini_modelos_agotados": len(_GEMINI_MOD_AGOTADO),
            "gemini_cooldowns_activos": sum(1 for v in _GEMINI_COOLDOWN.values() if ahora < v),
            "externos_agotados": len(_PROVS_AGOTADOS),
            "externos_perm_disabled": len(_PROVS_PERM_DISABLED),
            "externos_cooldowns_activos": sum(1 for v in _PROVS_MOD_COOLDOWN.values() if ahora < v),
            "externos_red_cooldowns": sum(1 for v in _PROVS_RED_COOLDOWN.values() if ahora < v),
            "cache_ram_items": len(_PROMPT_CACHE),
        }


def _split_keys(env_name: str) -> list[str]:
    return [k.strip() for k in os.environ.get(env_name, "").split(",") if len(k.strip()) > 8]


def _limpiar_cf_token(raw: str) -> str:
    s = (raw or "").strip()
    m = re.search(r"Bearer\s+([A-Za-z0-9_.\-=]+)", s)
    if m:
        return m.group(1).strip()
    return "" if ("\n" in s or "curl " in s or "{" in s) else s


def _cf_tokens() -> list[str]:
    return [
        t
        for t in (_limpiar_cf_token(raw) for raw in os.environ.get("CF_API_TOKEN", "").split(","))
        if len(t) > 8
    ]


def resumen_proveedores_activos() -> str:
    cf_ok = len(_cf_tokens()) if os.environ.get("CF_ACCOUNT_ID", "").strip() else 0
    conteos = [
        ("Gemini", len(_split_keys("GEMINI_API_KEY"))),
        ("Groq", len(_split_keys("GROQ_API_KEY"))),
        ("Z.AI", len(_split_keys("ZAI_API_KEY"))),
        ("SambaNova", len(_split_keys("SAMBANOVA_API_KEY"))),
        ("NVIDIA", len(_split_keys("NVIDIA_API_KEY"))),
        ("Cerebras", len(_split_keys("CEREBRAS_API_KEY"))),
        ("Cohere", len(_split_keys("COHERE_API_KEY"))),
        ("Cloudflare", cf_ok),
        ("OpenRouter", len(_split_keys("OPENROUTER_API_KEY"))),
        ("Mistral", len(_split_keys("MISTRAL_API_KEY"))),
    ]
    return " | ".join(f"{n}:{c}" for n, c in conteos if c > 0) or "NINGUNO"


def _get_cache_modelos(key: str) -> list[str] | None:
    with _LOCK:
        if key not in _CACHE_MODELOS:
            return None
        exp = _CACHE_MODELOS_EXP.get(key)
        if exp is not None and time.time() > exp:
            return None
        return list(_CACHE_MODELOS[key])


def _set_cache_modelos(key: str, valor: list[str], ttl: float | None = None) -> list[str]:
    with _LOCK:
        _CACHE_MODELOS[key] = list(valor)
        if ttl is None:
            _CACHE_MODELOS_EXP.pop(key, None)
        else:
            _CACHE_MODELOS_EXP[key] = time.time() + ttl
    return list(valor)


def _cache_get_prompt(cache_k: str) -> dict[str, Any] | None:
    with _LOCK:
        hit = _PROMPT_CACHE.get(cache_k)
        if hit is not None:
            ts, val = hit
            if time.time() - ts > _PROMPT_CACHE_TTL:
                _PROMPT_CACHE.pop(cache_k, None)
            else:
                # LRU: mover al final
                _PROMPT_CACHE.pop(cache_k, None)
                _PROMPT_CACHE[cache_k] = (time.time(), copy.deepcopy(val))
                return copy.deepcopy(val)
        # Fallback a disco
        disco = _cache_disco_leer()
        if cache_k in disco:
            ts, val = disco[cache_k]
            if time.time() - ts > _CACHE_DISCO_TTL_S:
                return None
            # Promover a RAM
            _PROMPT_CACHE[cache_k] = (time.time(), copy.deepcopy(val))
            return copy.deepcopy(val)
        return None


def _cache_set_prompt(cache_k: str, data: dict[str, Any]) -> None:
    with _LOCK:
        if len(_PROMPT_CACHE) >= _MAX_PROMPT_CACHE:
            # Evict expired first, then oldest
            ahora = time.time()
            expirados = [k for k, (ts, _) in _PROMPT_CACHE.items() if ahora - ts > _PROMPT_CACHE_TTL]
            for k in expirados:
                _PROMPT_CACHE.pop(k, None)
            if len(_PROMPT_CACHE) >= _MAX_PROMPT_CACHE:
                primera = next(iter(_PROMPT_CACHE))
                _PROMPT_CACHE.pop(primera, None)
        _PROMPT_CACHE[cache_k] = (time.time(), copy.deepcopy(data))
        # Escribir a disco (fuera del lock de RAM para no bloquear, pero dentro del lock general)
        disco = _cache_disco_leer()
        disco[cache_k] = (time.time(), copy.deepcopy(data))
        _cache_disco_escribir(disco)


def _hash_prompt_cache(
    modo: str,
    prompt: str,
    imgs_b64: list[str] | None = None,
    max_tokens: int = 2400,
    claves_requeridas: tuple[str, ...] = (),
    tarea: str = "general",
) -> str:
    h = hashlib.sha256()
    h.update(modo.encode("utf-8"))
    h.update(f"|t={tarea}|mt={max_tokens}|rk={','.join(sorted(claves_requeridas))}|".encode("utf-8"))
    h.update(re.sub(r"\s+", " ", prompt.strip()).encode("utf-8"))
    if imgs_b64:
        for b in imgs_b64:
            h.update(b"|img:")
            h.update(hashlib.sha256(b.encode("ascii", errors="ignore")).digest())
    return h.hexdigest()


def _tiempo_restante(inicio: float, max_seg: int) -> float:
    if inicio <= 0 or max_seg <= 0:
        return float("inf")
    return max_seg - (time.time() - inicio)


def _es_gemini_4_o_sin_temp(modelo: str) -> bool:
    ml = str(modelo or "").lower()
    return any(x in ml for x in ("helium", "hydrogen", "gemini-4", "gemini-3.8"))


def _modelo_gemini_usa_thinking(modelo: str) -> bool:
    ml = str(modelo or "").lower()
    if not ml or "lite" in ml:
        return False
    return any(v in ml for v in ("helium", "hydrogen", "3.8", "4-", "3.7", "3.6")) or not bool(
        re.search(r"gemini-\d", ml)
    )


def _resolver_thinking_level_gemini(modelo: str, tarea: str = "general", nivel_explicito: str = "auto") -> str | None:
    ml = str(modelo or "").lower()
    if not _modelo_gemini_usa_thinking(ml):
        return None
    raw = (nivel_explicito or "auto").strip().upper()
    nivel = _THINKING_POR_TAREA.get(tarea, "LOW") if raw == "AUTO" else raw
    if nivel not in ("MINIMAL", "LOW", "MEDIUM", "HIGH", "XHIGH"):
        nivel = "LOW"
    if nivel == "MINIMAL" and "helium" not in ml:
        nivel = "LOW"
    return nivel


def _asegurar_respaldo_gemini(mods: list[str], rapido_primero: bool = False) -> list[str]:
    out: list[str] = []
    fijos = (
        ["gemini-helium", "gemini-3.5-flash-lite", "gemini-4-hydrogen"]
        if rapido_primero
        else list(MODELOS_GEMINI_RESPALDO_FIJO)
    )
    for m in (mods or []) + fijos:
        m_s = str(m or "").strip()
        if m_s and m_s not in out:
            out.append(m_s)
    return out


def _safe_json_response(resp: Any) -> dict[str, Any] | None:
    try:
        data = resp.json()
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _extraer_contenido_openai(resp: Any) -> tuple[str, str]:
    data = _safe_json_response(resp)
    if not data:
        return "", ""
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return "", ""
    finish_reason = str(choices[0].get("finish_reason") or "")
    msg = choices[0].get("message")
    if not isinstance(msg, dict):
        return "", finish_reason
    content = msg.get("content")
    if isinstance(content, str):
        return content.strip(), finish_reason
    if isinstance(content, list):
        txt = "\n".join(
            str(it.get("text") or "")
            for it in content
            if isinstance(it, dict) and it.get("type") == "text"
        ).strip()
        return txt, finish_reason
    return "", finish_reason


def _prio_openrouter(mid: str) -> int:
    ml = mid.lower()
    for idx, pref in enumerate(
        ("qwen3-coder", "qwen3.8", "deepseek", "gemma-4", "helium", "qwen3", "llama-4", "glm", "mistral")
    ):
        if pref in ml:
            return 100 - idx
    return 10


def descubrir_modelos_gemini_gratis(rapido_primero: bool = False) -> list[str]:
    cache_k = f"gem_{rapido_primero}"
    cached = _get_cache_modelos(cache_k)
    if cached is not None:
        return cached
    base = _asegurar_respaldo_gemini([], rapido_primero=rapido_primero)
    keys = _split_keys("GEMINI_API_KEY")
    if not keys or _HTTP_SESSION is None:
        return _set_cache_modelos(cache_k, base, ttl=_DISCOVERY_FALLBACK_TTL)
    for k in keys:
        try:
            r = _HTTP_SESSION.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                headers={"x-goog-api-key": k},
                timeout=6,
            )
            if r.status_code != 200:
                continue
            cands: list[tuple[float, str]] = []
            models_raw = (_safe_json_response(r) or {}).get("models", [])
            for m in models_raw if isinstance(models_raw, list) else []:
                if not isinstance(m, dict):
                    continue
                mid = str(m.get("name") or "").replace("models/", "").strip()
                ml = mid.lower()
                if not ml.startswith("gemini-") or "generateContent" not in (m.get("supportedGenerationMethods") or []):
                    continue
                if _GEMINI_EXCLUIR_RE.search(ml) or re.match(r"^gemini-(?:3\.7|3\.6|3\.5)-flash$", ml):
                    continue
                mv = re.search(r"gemini-(\d+(?:\.\d+)?)", ml)
                ver = float(mv.group(1)) if mv else 0.0
                es_sin_num = ver == 0.0
                if not es_sin_num and ver < 3.5:
                    continue
                es_lite, es_helium, es_hydrogen = "lite" in ml, "helium" in ml, "hydrogen" in ml
                if rapido_primero:
                    prio = 98.0 if es_helium else (94.0 if es_lite else (88.0 if es_hydrogen else (84.0 if es_sin_num else 60.0 + min(ver, 20.0))))
                else:
                    prio = 98.0 if es_helium else (92.0 if es_hydrogen else (85.0 if es_sin_num else (70.0 + min(ver, 20.0) if not es_lite else 50.0 + min(ver, 20.0))))
                if re.search(r"(?:preview|-\d{4}$)", ml):
                    prio -= 8.0
                cands.append((prio, mid))
            cands.sort(key=lambda x: x[0], reverse=True)
            out = _asegurar_respaldo_gemini([mid for _, mid in cands[:5]], rapido_primero=rapido_primero)[:6]
            return _set_cache_modelos(cache_k, out)
        except Exception:
            continue
    return _set_cache_modelos(cache_k, base, ttl=_DISCOVERY_FALLBACK_TTL)


def descubrir_modelos_gemini_tts() -> list[str]:
    cached = _get_cache_modelos("gem_tts")
    if cached is not None:
        return cached
    base = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
    keys = _split_keys("GEMINI_API_KEY")
    if not keys or _HTTP_SESSION is None:
        return _set_cache_modelos("gem_tts", base, ttl=_DISCOVERY_FALLBACK_TTL)
    for k in keys:
        try:
            r = _HTTP_SESSION.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                headers={"x-goog-api-key": k},
                timeout=6,
            )
            if r.status_code != 200:
                continue
            cands: list[tuple[tuple[float, int], str]] = []
            for m in (_safe_json_response(r) or {}).get("models", []):
                mid = str(m.get("name") or "").replace("models/", "").strip() if isinstance(m, dict) else ""
                ml = mid.lower()
                if "gemini-" in ml and "tts" in ml and not any(x in ml for x in ("pro", "ultra", "argon", "carbon", "neon")):
                    mv = re.search(r"gemini-(\d+(?:\.\d+)?)", ml)
                    cands.append(((float(mv.group(1)) if mv else 99.0, 0 if "lite" in ml else 1), mid))
            cands.sort(key=lambda x: x[0], reverse=True)
            vistos = [mid for _, mid in cands]
            out = vistos + [b for b in base if b not in vistos]
            if out:
                return _set_cache_modelos("gem_tts", out[:4])
        except Exception:
            continue
    return _set_cache_modelos("gem_tts", base, ttl=_DISCOVERY_FALLBACK_TTL)


def descubrir_modelos_groq(es_vision: bool = False) -> list[str]:
    cache_k = f"groq_v2_{es_vision}"
    cached = _get_cache_modelos(cache_k)
    if cached is not None:
        return cached
    base = (
        ["qwen/qwen3.8-27b"]
        if es_vision
        else ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "moonshotai/kimi-k2-instruct", "openai/gpt-oss-20b"]
    )
    keys = _split_keys("GROQ_API_KEY")
    if not keys or _HTTP_SESSION is None:
        return _set_cache_modelos(cache_k, base, ttl=_DISCOVERY_FALLBACK_TTL)
    for tok in keys:
        try:
            r = _HTTP_SESSION.get(
                "https://api.groq.com/openai/v1/models",
                headers={"Authorization": f"Bearer {tok}"},
                timeout=6,
            )
            if r.status_code != 200:
                continue
            activos = {
                str(m.get("id") or "")
                for m in (_safe_json_response(r) or {}).get("data", [])
                if isinstance(m, dict) and m.get("active", True)
            }
            nuevos = [
                mid
                for mid in activos
                if not any(
                    x in mid.lower()
                    for x in ("whisper", "guard", "tts", "orpheus", "embed", "rerank", "qwen3.6", "llama-3.3-70b-versatile", "llama-3.1-8b-instant")
                )
                and (
                    ("vision" in mid.lower() or "scout" in mid.lower() or "qwen3.8" in mid.lower() or "llama-4" in mid.lower())
                    if es_vision
                    else any(k in mid.lower() for k in ("gpt-oss", "qwen3", "kimi-k2", "llama-4"))
                )
            ]
            out = [b for b in base if b in activos] + [n for n in sorted(nuevos, reverse=True) if n not in base]
            if out:
                return _set_cache_modelos(cache_k, out[:4])
        except Exception:
            continue
    return _set_cache_modelos(cache_k, base, ttl=_DISCOVERY_FALLBACK_TTL)


def descubrir_modelos_openrouter_gratis(es_vision: bool = False) -> list[str]:
    cache_k = f"or_v2_{es_vision}"
    cached = _get_cache_modelos(cache_k)
    if cached is not None:
        return cached
    base = ["google/gemma-4-31b-it:free", "openrouter/free"] if es_vision else ["openrouter/free"]
    if _HTTP_SESSION is None:
        return _set_cache_modelos(cache_k, base, ttl=_DISCOVERY_FALLBACK_TTL)
    try:
        r = _HTTP_SESSION.get("https://openrouter.ai/api/v1/models", timeout=7)
        if r.status_code == 200:
            out: list[str] = []
            for m in (_safe_json_response(r) or {}).get("data", []):
                if not isinstance(m, dict):
                    continue
                mid, pr = str(m.get("id") or ""), m.get("pricing") or {}
                if not mid.endswith(":free") or str(pr.get("prompt", "1")) != "0" or str(pr.get("completion", "1")) != "0":
                    continue
                if es_vision and "image" not in ((m.get("architecture") or {}).get("input_modalities") or []):
                    continue
                if any(k in mid.lower() for k in ("gemma-4", "qwen3", "llama-4", "mistral", "deepseek", "helium", "glm")):
                    out.append(mid)
            out.sort(key=_prio_openrouter, reverse=True)
            for b in base:
                if b not in out:
                    out.append(b)
            return _set_cache_modelos(cache_k, out[:5])
    except Exception as e:
        print(f"   [ia_comite L822] {type(e).__name__}: {str(e)[:60]}")
    return _set_cache_modelos(cache_k, base, ttl=_DISCOVERY_FALLBACK_TTL)


def descubrir_modelos_nvidia(tarea: str = "general") -> list[str]:
    cache_k = f"nvidia_v2_{'cod' if tarea == 'programar' else 'gen'}"
    cached = _get_cache_modelos(cache_k)
    if cached is not None:
        return cached
    base = (
        ["qwen/qwen3-coder-480b-a35b-instruct", "deepseek-ai/deepseek-v3.2", "z-ai/glm-5.3-flash", "google/gemma-4-31b-it"]
        if tarea == "programar"
        else ["z-ai/glm-5.3-flash", "google/gemma-4-31b-it", "deepseek-ai/deepseek-v3.2"]
    )
    keys = _split_keys("NVIDIA_API_KEY")
    if not keys or _HTTP_SESSION is None:
        return _set_cache_modelos(cache_k, base, ttl=_DISCOVERY_FALLBACK_TTL)
    for tok in keys:
        try:
            r = _HTTP_SESSION.get(
                "https://integrate.api.nvidia.com/v1/models",
                headers={"Authorization": f"Bearer {tok}"},
                timeout=6,
            )
            if r.status_code != 200:
                continue
            activos_set: set[str] = set()
            otros: list[str] = []
            for m in (_safe_json_response(r) or {}).get("data", []):
                mid = str(m.get("id") or "").strip() if isinstance(m, dict) else ""
                ml = mid.lower()
                if not mid or any(x in ml for x in ("embed", "rerank", "guard", "nemotron-parse", "cosmos", "reward", "whisper", "tts", "safety", "shield", "clip", "2-instruct")):
                    continue
                activos_set.add(mid)
                if any(k in ml for k in ("qwen3-coder", "deepseek-v3", "glm-5", "gemma-4", "qwen", "llama-4")):
                    otros.append(mid)
            priorizados = [b for b in base if b in activos_set]
            for o in otros:
                if o not in priorizados:
                    priorizados.append(o)
            if priorizados:
                return _set_cache_modelos(cache_k, priorizados[:4])
        except Exception:
            continue
    return _set_cache_modelos(cache_k, base, ttl=_DISCOVERY_FALLBACK_TTL)


def __getattr__(name: str) -> Any:
    if name == "MODELOS_GEMINI":
        return descubrir_modelos_gemini_gratis(rapido_primero=False)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _obtener_cliente_gemini(k: str, timeout_ms: int = 34_000, forzar: bool = False) -> Any:
    if genai is None:
        return None
    bucket_ms = int(max(15_000, min(120_000, ((int(timeout_ms) + 14_999) // 15_000) * 15_000)))
    ck = (k, bucket_ms)
    with _LOCK:
        if forzar or ck not in _CLIENTES_GEMINI:
            try:
                if types is not None:
                    _CLIENTES_GEMINI[ck] = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=bucket_ms))
                else:
                    _CLIENTES_GEMINI[ck] = genai.Client(api_key=k)
            except Exception:
                _CLIENTES_GEMINI[ck] = genai.Client(api_key=k)
        return _CLIENTES_GEMINI[ck]


def _sanear_saltos_en_json(s: str) -> str:
    out: list[str] = []
    en_str, esc = False, False
    for ch in s:
        if esc:
            out.append(ch)
            esc = False
            continue
        if ch == "\\":
            out.append(ch)
            esc = True
            continue
        if ch == '"':
            en_str = not en_str
            out.append(ch)
            continue
        if en_str and ch == "\n":
            out.append("\\n")
        elif en_str and ch == "\r":
            continue
        elif en_str and ch == "\t":
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def _extraer_json(texto: str) -> dict[str, Any] | None:
    txt = re.sub(
        r"^```json\s*|^```\s*|```\s*$",
        "",
        re.sub(r"<think>[\s\S]*?</think>", "", str(texto or "")),
        flags=re.I | re.M,
    ).strip()
    if not txt:
        return None
    limpio = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F]", "", txt)
    for cand_base in (txt, limpio):
        try:
            data = json.loads(cand_base)
            if isinstance(data, list) and data and isinstance(data[0], dict):
                return data[0]
            if isinstance(data, dict):
                return data
        except ValueError:
            continue
    decoder = json.JSONDecoder()
    for m in re.finditer(r"\{", limpio):
        frag = re.sub(r",\s*([}\]])", r"\1", limpio[m.start():])
        for intento in (frag, _sanear_saltos_en_json(frag)):
            try:
                obj, _ = decoder.raw_decode(intento)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                continue
    return None


def _cumple_esquema(
    datos: dict[str, Any] | None,
    claves_requeridas: tuple[str, ...] = (),
    validador: Callable[[dict[str, Any]], bool] | None = None,
) -> bool:
    if not isinstance(datos, dict):
        return False
    for rk in claves_requeridas:
        if rk not in datos or datos[rk] is None:
            return False
    if validador is not None:
        try:
            return bool(validador(datos))
        except Exception:
            return False
    return True


def extraer_texto_pdf_completo(contenido_bytes: bytes, max_pags: int = 8) -> str:
    if pymupdf is None or not contenido_bytes or not contenido_bytes.startswith(b"%PDF"):
        return ""
    try:
        doc = pymupdf.open(stream=contenido_bytes, filetype="pdf")
        try:
            partes: list[str] = []
            for i in range(min(len(doc), max_pags)):
                t = (doc[i].get_text("text") or "").strip()
                if t:
                    partes.append(re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", t))
            return "\n\n".join(partes).strip()
        finally:
            doc.close()
    except Exception:
        return ""


def _extraer_texto_pdf_si_existe(contenido_bytes: bytes, mime_type: str) -> str:
    if mime_type != "application/pdf":
        return ""
    txt = extraer_texto_pdf_completo(contenido_bytes, max_pags=6)
    return txt[:14000] if len(txt) >= 160 else ""


def _renderizar_paginas_pdf_jpg(contenido_bytes: bytes, dpi: int = 155, max_pags: int = 3) -> list[bytes]:
    if pymupdf is None or not contenido_bytes or not contenido_bytes.startswith(b"%PDF"):
        return []
    try:
        doc = pymupdf.open(stream=contenido_bytes, filetype="pdf")
        try:
            return [
                bytes(doc[i].get_pixmap(dpi=dpi, alpha=False).tobytes("jpeg"))
                for i in range(min(len(doc), max(1, max_pags)))
            ]
        finally:
            doc.close()
    except Exception:
        return []


def _renderizar_portada_pdf_jpg(contenido_bytes: bytes, dpi: int = 160) -> bytes:
    pags = _renderizar_paginas_pdf_jpg(contenido_bytes, dpi=dpi, max_pags=1)
    return pags[0] if pags else b""


def _codificar_imagen_b64(img_b: bytes, max_px: int = 1350) -> str:
    if not img_b or Image is None or ImageOps is None:
        return ""
    try:
        with Image.open(io.BytesIO(img_b)) as raw_im:
            im = ImageOps.exif_transpose(raw_im).convert("RGB")
        try:
            if max(im.size) > max_px:
                im.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
            with io.BytesIO() as buf:
                im.save(buf, format="JPEG", quality=82, optimize=True)
                return base64.b64encode(buf.getvalue()).decode("utf-8")
        finally:
            im.close()
    except Exception:
        return ""


def _preparar_b64_imagenes(
    contenido_bytes: bytes, mime_type: str, max_px: int = 1350, max_pags: int = 3
) -> list[str]:
    if not contenido_bytes or Image is None:
        return []
    if mime_type == "application/pdf":
        pags = _renderizar_paginas_pdf_jpg(contenido_bytes, dpi=150, max_pags=max_pags)
        return [b for b in (_codificar_imagen_b64(p, max_px=max_px) for p in pags) if b]
    b = _codificar_imagen_b64(contenido_bytes, max_px=max_px)
    return [b] if b else []


def _preparar_b64_imagen(contenido_bytes: bytes, mime_type: str, max_px: int = 1350) -> str:
    imgs = _preparar_b64_imagenes(contenido_bytes, mime_type, max_px=max_px, max_pags=1)
    return imgs[0] if imgs else ""


def _llamar_gemini_rest_texto(k: str, mod: str, prompt: str, timeout_s: float, max_tokens: int = 2400) -> str:
    if _HTTP_SESSION is None:
        return ""
    gen_cfg: dict[str, Any] = {"responseMimeType": "application/json", "maxOutputTokens": max_tokens}
    if not _es_gemini_4_o_sin_temp(mod):
        gen_cfg["temperature"] = 0.0
    r = _HTTP_SESSION.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent",
        headers={"x-goog-api-key": k, "Content-Type": "application/json"},
        json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": gen_cfg},
        timeout=(min(10.0, timeout_s), timeout_s),
    )
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {_sanear_log(str(r.text)[:140])}")
    data = _safe_json_response(r) or {}
    cands = data.get("candidates")
    if not isinstance(cands, list) or not cands or not isinstance(cands[0], dict):
        return ""
    content = cands[0].get("content")
    parts = content.get("parts") if isinstance(content, dict) else []
    if not isinstance(parts, list):
        return ""
    return "\n".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()


def _construir_cfg_gemini(mod: str, tarea: str, nivel_razonamiento: str, max_tokens: int) -> dict[str, Any]:
    cfg_kw: dict[str, Any] = {
        "response_mime_type": "application/json",
        "max_output_tokens": int(max(256, max_tokens)),
    }
    if not _es_gemini_4_o_sin_temp(mod):
        cfg_kw["temperature"] = 0.0
    think = _resolver_thinking_level_gemini(mod, tarea=tarea, nivel_explicito=nivel_razonamiento)
    if think and types is not None and hasattr(types, "ThinkingConfig"):
        cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level=think)
    return cfg_kw


def _manejar_error_gemini(e: Exception, idx_k: int, mod: str, modelos: list[str], num_keys: int) -> str:
    """Clasifica el error fuera de `_LOCK` para telemetría/logs (cero riesgo de stall en threads)."""
    err = _sanear_log(e)
    err_l = err.lower()
    accion = "next_key"
    tel_ev = ""
    log_msg = ""

    es_key_invalida = (
        any(c in err for c in ("401", "402", "API_KEY_INVALID"))
        or (
            "403" in err
            and any(w in err_l for w in ("api key", "invalid", "billing", "suspended", "disabled"))
        )
    )

    with _LOCK:
        if es_key_invalida:
            _GEMINI_KEYS_PERM_BAD.add(idx_k)
            for m_all in modelos:
                _GEMINI_AGOTADOS_PERM.add((idx_k, m_all))
            tel_ev = "402" if "402" in err else ""
            log_msg = f"   [ia_comite] Gemini key #{idx_k + 1} inválida (HTTP 401/402/403)."
            accion = "next_key"
        elif "403" in err:
            _GEMINI_AGOTADOS_PERM.add((idx_k, mod))
            log_msg = f"   [ia_comite] Gemini/{mod} denegado para key #{idx_k + 1} (403 modelo)."
            accion = "next_key"
        elif any(c in err for c in ("404", "410", "NOT_FOUND")):
            _GEMINI_AGOTADOS_PERM.add((idx_k, mod))
            _GEMINI_MOD_AGOTADO.add(mod)
            tel_ev = "404"
            log_msg = f"   [ia_comite] Gemini/{mod} no disponible (404), saltando."
            accion = "break_mod"
        elif any(c in err for c in ("429", "RESOURCE_EXHAUSTED")):
            if any(x in err_l for x in ("perday", "per_day", "daily", "limit: 0", "exceeded your current quota")):
                _GEMINI_AGOTADOS.add((idx_k, mod))
                agotadas = sum(1 for i in range(num_keys) if (i, mod) in _GEMINI_AGOTADOS or i in _GEMINI_KEYS_PERM_BAD)
                if agotadas >= num_keys:
                    _GEMINI_MOD_AGOTADO.add(mod)
                    tel_ev = "429_day"
                    log_msg = f"   [ia_comite] Gemini/{mod} sin cuota diaria; pausado 6h."
                    accion = "break_mod"
                else:
                    accion = "next_key"
            else:
                _GEMINI_COOLDOWN[(idx_k, mod)] = time.time() + 65
                tel_ev = "429_min"
                log_msg = f"   [ia_comite] Gemini/{mod} límite por minuto (cooldown 65s)."
                accion = "next_key"
        elif any(c in err for c in ("408", "500", "502", "503", "504", "UNAVAILABLE", "DEADLINE_EXCEEDED", "timed out", "timeout")):
            _GEMINI_COOLDOWN[(idx_k, mod)] = time.time() + 40
            tel_ev = "net"
            log_msg = f"   [ia_comite] Gemini/{mod} saturado/timeout (cooldown 40s)."
            accion = "next_key"
        else:
            log_msg = f"   [ia_comite] Gemini/{mod}: {err[:120]}"

    if tel_ev:
        _registrar_tel("Gemini", mod, tel_ev)
    if log_msg:
        print(log_msg)
    return accion


def _invocar_gemini_con_fallback_cfg(client: Any, mod: str, contents: list[Any], cfg_kw: dict[str, Any]) -> Any:
    try:
        return client.models.generate_content(
            model=mod, contents=contents, config=types.GenerateContentConfig(**cfg_kw)
        )
    except Exception as e_t:
        msg_t = str(e_t).lower()
        if ("400" in msg_t or "invalid" in msg_t or "unsupported" in msg_t) and (
            "thinking_config" in cfg_kw or int(cfg_kw.get("max_output_tokens", 0)) > 8192
        ):
            cfg_fb = dict(cfg_kw)
            if "thinking" in msg_t or "minimal" in msg_t:
                cfg_fb.pop("thinking_config", None)
            if int(cfg_fb.get("max_output_tokens", 0)) > 8192:
                cfg_fb["max_output_tokens"] = 8192
            if cfg_fb != cfg_kw:
                return client.models.generate_content(
                    model=mod, contents=contents, config=types.GenerateContentConfig(**cfg_fb)
                )
        raise


def _intentar_gemini_multimotor(
    gemini_keys: list[str],
    modelos: list[str],
    contents_gemini: list[Any],
    inicio: float,
    max_seg: int,
    max_tokens: int = 2400,
    tarea: str = "general",
    nivel_razonamiento: str = "auto",
    claves_requeridas: tuple[str, ...] = (),
    validador: Callable[[dict[str, Any]], bool] | None = None,
) -> dict[str, Any] | None:
    modelos_ord = sorted(modelos, key=lambda m: _score_modelo("Gemini", m, tarea=tarea), reverse=True)
    # Fast-fail: si ningún (key, modelo) está disponible, no iterar.
    _alguno_gemini = False
    for _m in modelos_ord:
        if _m in _GEMINI_MOD_AGOTADO:
            continue
        if _en_cooldown_persistente("Gemini", _m):
            continue
        for _ik in range(len(gemini_keys)):
            if _ik in _GEMINI_KEYS_PERM_BAD:
                continue
            if (_ik, _m) in _GEMINI_AGOTADOS_PERM or (_ik, _m) in _GEMINI_AGOTADOS:
                continue
            if time.time() < _GEMINI_COOLDOWN.get((_ik, _m), 0):
                continue
            _alguno_gemini = True
            break
        if _alguno_gemini:
            break
    if not _alguno_gemini:
        return None
    for mod in modelos_ord:
        with _LOCK:
            if mod in _GEMINI_MOD_AGOTADO:
                continue
        if _en_cooldown_persistente("Gemini", mod):
            continue
        for idx_k, k in enumerate(gemini_keys):
            with _LOCK:
                if (
                    idx_k in _GEMINI_KEYS_PERM_BAD
                    or (idx_k, mod) in _GEMINI_AGOTADOS_PERM
                    or (idx_k, mod) in _GEMINI_AGOTADOS
                    or time.time() < _GEMINI_COOLDOWN.get((idx_k, mod), 0)
                ):
                    continue
            restante = _tiempo_restante(inicio, max_seg)
            if restante <= 1.5:
                return None
            req_timeout_s = 32.0 if restante == float("inf") else max(6.0, min(35.0, restante - 1.0))
            t_req = time.time()
            try:
                if genai is not None and types is not None:
                    client = _obtener_cliente_gemini(k, timeout_ms=int(req_timeout_s * 1000))
                    if client is None:
                        continue
                    cfg_kw = _construir_cfg_gemini(mod, tarea=tarea, nivel_razonamiento=nivel_razonamiento, max_tokens=max_tokens)
                    resp = _invocar_gemini_con_fallback_cfg(client, mod, contents_gemini, cfg_kw)
                    txt_resp = str(getattr(resp, "text", "") or "")
                elif len(contents_gemini) == 1 and isinstance(contents_gemini[0], str):
                    txt_resp = _llamar_gemini_rest_texto(k, mod, contents_gemini[0], req_timeout_s, max_tokens=max_tokens)
                else:
                    return None

                lat_ms = (time.time() - t_req) * 1000.0
                datos = _extraer_json(txt_resp)
                if isinstance(datos, dict) and _cumple_esquema(datos, claves_requeridas=claves_requeridas, validador=validador):
                    _set_ultimo_proveedor(f"Gemini/{mod}")
                    _registrar_tel("Gemini", mod, "ok", lat_ms)
                    return datos
                _registrar_tel("Gemini", mod, "bad_json", lat_ms)
                with _LOCK:
                    _GEMINI_COOLDOWN[(idx_k, mod)] = time.time() + 300
                print(f"   [ia_comite] Gemini/{mod} JSON inválido o incompleto (len={len(txt_resp)}); pausado 5 min.")
            except Exception as e:
                if "closed" in str(e).lower():
                    _obtener_cliente_gemini(k, timeout_ms=int(req_timeout_s * 1000), forzar=True)
                    continue
                if _manejar_error_gemini(e, idx_k, mod, modelos_ord, len(gemini_keys)) == "break_mod":
                    break
    return None


def _normalizar_lista_b64(b64: str | list[str]) -> list[str]:
    if isinstance(b64, list):
        return [x for x in b64 if x]
    return [b64] if b64 else []


def _construir_content_openai(prompt: str, imgs_b64: list[str], es_vis: bool) -> Any:
    if not es_vis:
        return prompt
    partes: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for b in imgs_b64:
        partes.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b}"}})
    return partes


def _prompt_excede_groq(prompt: str, imgs_b64: list[str], max_prompt_chars_groq: int) -> bool:
    """True si el texto o las imágenes superan el límite de Groq (evita 413/TPM)."""
    if max_prompt_chars_groq <= 0:
        return False
    return (len(prompt) + sum(len(x) for x in imgs_b64)) > max_prompt_chars_groq


def _retry_after_seg(resp: Any, default_seg: int = 45) -> int:
    try:
        val = int(str(resp.headers.get("Retry-After") or "").strip())
        return min(max(val, 15), 120)
    except Exception:
        return default_seg


def _intentar_externos_openai(
    prompt: str,
    b64: str | list[str],
    solo_texto: bool,
    inicio: float,
    max_seg: int,
    max_tokens: int = 2400,
    tarea: str = "general",
    claves_requeridas: tuple[str, ...] = (),
    validador: Callable[[dict[str, Any]], bool] | None = None,
    max_prompt_chars_groq: int = 24_000,
) -> dict[str, Any] | None:
    if _HTTP_SESSION is None:
        return None
    imgs_b64 = _normalizar_lista_b64(b64)
    es_vis = (not solo_texto) and bool(imgs_b64)
    if not solo_texto and not imgs_b64:
        return None

    cf_acc = os.environ.get("CF_ACCOUNT_ID", "").strip()
    proveedores: list[tuple[str, str, list[str], list[str], bool]] = [
        ("Groq", "https://api.groq.com/openai/v1/chat/completions", _split_keys("GROQ_API_KEY"), descubrir_modelos_groq(es_vision=es_vis), True),
        ("Z.AI", "https://api.z.ai/api/paas/v4/chat/completions", _split_keys("ZAI_API_KEY"), ["glm-4.6v-flash"] if es_vis else ["glm-4.7-flash", "glm-4.5-flash"], True),
        ("NVIDIA", "https://integrate.api.nvidia.com/v1/chat/completions", _split_keys("NVIDIA_API_KEY"), descubrir_modelos_nvidia(tarea=tarea) if not es_vis else ["z-ai/glm-5.3-flash", "google/gemma-4-31b-it"], False),
        ("Cerebras", "https://api.cerebras.ai/v1/chat/completions", _split_keys("CEREBRAS_API_KEY"), ["qwen-3.8-27b"] if es_vis else ["gpt-oss-120b", "qwen-3.8-27b"], False),
        ("SambaNova", "https://api.sambanova.ai/v1/chat/completions", _split_keys("SAMBANOVA_API_KEY"), ["gpt-oss-120b", "gemma-4-31b"] if not es_vis else [], True),
        ("Cohere", "https://api.cohere.ai/compatibility/v1/chat/completions", _split_keys("COHERE_API_KEY"), ["command-a-03-2025"] if not es_vis else ["command-a-vision-07-2025"], False),
        ("Cloudflare", f"https://api.cloudflare.com/client/v4/accounts/{cf_acc}/ai/v1/chat/completions" if cf_acc else "", _cf_tokens(), ["@cf/meta/llama-3.2-11b-vision-instruct"] if es_vis else ["@cf/openai/gpt-oss-120b", "@cf/meta/llama-3.3-70b-instruct-fp8-fast"], False),
        ("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", _split_keys("OPENROUTER_API_KEY"), descubrir_modelos_openrouter_gratis(es_vision=es_vis), False),
        ("Mistral", "https://api.mistral.ai/v1/chat/completions", _split_keys("MISTRAL_API_KEY"), ["pixtral-12b-2409"] if es_vis else ["mistral-small-latest"], True),
    ]

    proveedores.sort(
        key=lambda item: max((_score_modelo(item[0], m, tarea=tarea) for m in item[3]), default=-9999.0),
        reverse=True,
    )

    max_read_to = 28 if tarea == "programar" else (38 if es_vis else 24)
    proveedores = [p for p in proveedores if p[0] not in _PROVS_PERM_DISABLED]
    if not proveedores:
        print("   [ia_comite] Sin proveedores externos disponibles (todos desactivados).")
        return None
    for prov, url, tokens, mods, use_j in proveedores:
        if not url or not tokens or not mods:
            continue
        if prov == "Groq" and _prompt_excede_groq(prompt, imgs_b64, max_prompt_chars_groq):
            tamano_groq = len(prompt) + sum(len(x) for x in imgs_b64)
            print(f"   [ia_comite] Groq omitido por longitud ({tamano_groq} > {max_prompt_chars_groq} car.).")
            continue
        mods_ord = sorted(mods, key=lambda m: _score_modelo(prov, m, tarea=tarea), reverse=True)
        for tok in tokens:
            restante = _tiempo_restante(inicio, max_seg)
            if restante <= 2.0:
                return None
            cred_id = hashlib.sha256(tok.encode("utf-8")).hexdigest()[:10]
            with _LOCK:
                if (prov, cred_id) in _PROVS_AGOTADOS:
                    continue
                if time.time() < _PROVS_RED_COOLDOWN.get(prov, 0.0):
                    continue
            for mod in mods_ord:
                with _LOCK:
                    if time.time() < _PROVS_RED_COOLDOWN.get(prov, 0.0):
                        break
                    if time.time() < _PROVS_MOD_COOLDOWN.get((prov, cred_id, mod), 0.0):
                        continue
                if _en_cooldown_persistente(prov, mod):
                    continue
                restante = _tiempo_restante(inicio, max_seg)
                if restante <= 2.0:
                    return None
                read_to = max_read_to if restante == float("inf") else max(5.0, min(float(max_read_to), restante - 1.0))
                conn_to = min(8.0, read_to)
                t_req = time.time()
                try:
                    content = _construir_content_openai(prompt, imgs_b64, es_vis)
                    eff_tokens = min(max_tokens, 8192 if tarea == "programar" else 4096) if prov == "Groq" else max_tokens
                    payload: dict[str, Any] = {
                        "model": mod,
                        "temperature": 0.0 if tarea != "programar" else 0.1,
                        "max_tokens": eff_tokens,
                        "messages": [{"role": "user", "content": content}],
                    }
                    if use_j:
                        payload["response_format"] = {"type": "json_object"}
                    if prov == "Groq":
                        ml = mod.lower()
                        if "qwen" in ml and (es_vis or eff_tokens <= 600 or tarea in ("extraer", "clasificar")):
                            payload["reasoning_effort"] = "none"
                        elif "gpt-oss" in ml and (eff_tokens <= 600 or tarea in ("extraer", "clasificar")):
                            payload["reasoning_effort"] = "low"

                    hdrs = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
                    if prov == "OpenRouter":
                        hdrs["X-Title"] = "Las Correlativas Murcianas"

                    r = _HTTP_SESSION.post(url, headers=hdrs, json=payload, timeout=(conn_to, read_to))
                    if r.status_code == 400 and (
                        "response_format" in payload
                        or "reasoning_effort" in payload
                        or len(imgs_b64) > 1
                        or int(payload.get("max_tokens", 0)) > 8192
                    ):
                        payload.pop("response_format", None)
                        payload.pop("reasoning_effort", None)
                        if int(payload.get("max_tokens", 0)) > 8192:
                            payload["max_tokens"] = 8192
                        if es_vis and len(imgs_b64) > 1:
                            payload["messages"] = [
                                {"role": "user", "content": _construir_content_openai(prompt, imgs_b64[:1], True)}
                            ]
                        r = _HTTP_SESSION.post(url, headers=hdrs, json=payload, timeout=(conn_to, read_to))

                    lat_ms = (time.time() - t_req) * 1000.0
                    if r.status_code == 200:
                        txt_out, finish_r = _extraer_contenido_openai(r)
                        datos = _extraer_json(txt_out)
                        if isinstance(datos, dict) and _cumple_esquema(datos, claves_requeridas=claves_requeridas, validador=validador):
                            _set_ultimo_proveedor(f"{prov}/{mod}")
                            _registrar_tel(prov, mod, "ok", lat_ms)
                            return datos
                        _registrar_tel(prov, mod, "bad_json", lat_ms)
                        with _LOCK:
                            _PROVS_MOD_COOLDOWN[(prov, cred_id, mod)] = time.time() + 300
                        mot = "truncado (length)" if finish_r == "length" else "JSON inválido/incompleto"
                        print(f"   [ia_comite] {prov}/{mod} HTTP 200 {mot}; pausado 5 min.")
                        continue
                    if r.status_code in (401, 402, 403):
                        with _LOCK:
                            _PROVS_AGOTADOS.add((prov, cred_id))
                            _PROVS_PERM_DISABLED.add(prov)
                        # Cooldown persistente (24 h): los próximos runs no gastan tiempo en esta clave
                        _registrar_tel(prov, mod, "401" if r.status_code == 401 else "402")
                        print(f"   [ia_comite] {prov} HTTP {r.status_code} (clave desactivada).")
                        break
                    if r.status_code in (404, 410):
                        with _LOCK:
                            _PROVS_MOD_COOLDOWN[(prov, cred_id, mod)] = time.time() + 43200
                        _registrar_tel(prov, mod, "404")
                        print(f"   [ia_comite] {prov}/{mod} HTTP {r.status_code} (pausado 12h).")
                        continue
                    err_body_l = str(getattr(r, "text", "")).lower()
                    if r.status_code == 413 or (r.status_code == 429 and "request too large" in err_body_l):
                        with _LOCK:
                            _PROVS_MOD_COOLDOWN[(prov, cred_id, mod)] = time.time() + 60
                        print(f"   [ia_comite] {prov}/{mod} prompt demasiado largo (413/TPM).")
                        continue
                    if r.status_code in (429, 500, 502, 503, 504):
                        es_diario = r.status_code == 429 and any(
                            w in err_body_l for w in ("per day", "per_day", "daily", "quota exceeded")
                        )
                        if es_diario:
                            espera = _COOLDOWNS_PERSIST["429_day"]
                            tel_tag = "429_day"
                        else:
                            espera = _retry_after_seg(r, 45) if r.status_code == 429 else 45
                            tel_tag = "429_min" if r.status_code == 429 else "net"
                        with _LOCK:
                            _PROVS_MOD_COOLDOWN[(prov, cred_id, mod)] = time.time() + espera
                        _registrar_tel(prov, mod, tel_tag)
                        print(f"   [ia_comite] {prov}/{mod} HTTP {r.status_code} (cooldown modelo {espera}s).")
                        continue
                    print(f"   [ia_comite] {prov}/{mod} HTTP {r.status_code}: {_sanear_log(str(getattr(r, 'text', ''))[:90])}")
                except Exception as e_ext:
                    err_txt = str(e_ext).lower()
                    es_red = any(
                        k in err_txt
                        for k in ("timed out", "timeout", "connection", "name resolution", "temporarily unavailable")
                    )
                    with _LOCK:
                        _PROVS_MOD_COOLDOWN[(prov, cred_id, mod)] = time.time() + (180 if es_red else 45)
                        if es_red:
                            _PROVS_RED_COOLDOWN[prov] = time.time() + 120
                    _registrar_tel(prov, mod, "net")
                    print(f"   [ia_comite] {prov}/{mod} error: {_sanear_log(e_ext)[:90]}")
                    if es_red:
                        break
                    continue
    return None


def analizar_texto_multimotor(
    prompt_texto: str,
    inicio: float = 0.0,
    max_seg: int = 120,
    max_tokens: int = 2400,
    tarea: str = "general",
    nivel_razonamiento: str = "auto",
    claves_requeridas: tuple[str, ...] | list[str] = (),
    validador: Callable[[dict[str, Any]], bool] | None = None,
    preferir_gemini: bool = False,
) -> dict[str, Any] | None:
    _set_ultimo_proveedor("")
    if inicio <= 0 and max_seg > 0:
        inicio = time.time()
    rk = tuple(claves_requeridas or ())

    ck = _hash_prompt_cache("txt", prompt_texto, max_tokens=max_tokens, claves_requeridas=rk, tarea=tarea)
    if validador is None:
        cached = _cache_get_prompt(ck)
        if cached is not None and _cumple_esquema(cached, claves_requeridas=rk):
            _set_ultimo_proveedor("CACHE_RAM")
            return cached

    gemini_keys = _split_keys("GEMINI_API_KEY")

    def _run_gem() -> dict[str, Any] | None:
        if not gemini_keys:
            return None
        rapido = tarea in ("extraer", "clasificar", "general")
        mods_gem = _asegurar_respaldo_gemini(descubrir_modelos_gemini_gratis(rapido_primero=rapido), rapido_primero=rapido)
        return _intentar_gemini_multimotor(
            gemini_keys, mods_gem, [prompt_texto], inicio, max_seg,
            max_tokens=max_tokens, tarea=tarea, nivel_razonamiento=nivel_razonamiento,
            claves_requeridas=rk, validador=validador,
        )

    def _run_ext(limite_seg: int) -> dict[str, Any] | None:
        return _intentar_externos_openai(
            prompt_texto, "", solo_texto=True, inicio=inicio, max_seg=limite_seg,
            max_tokens=max_tokens, tarea=tarea, claves_requeridas=rk, validador=validador,
        )

    if preferir_gemini and gemini_keys:
        res = _run_gem()
        if res is None:
            res = _run_ext(max_seg)
    else:
        max_seg_ext = max(8, int(max_seg * 0.55)) if (gemini_keys and max_seg > 0) else max_seg
        res = _run_ext(max_seg_ext)
        if res is None:
            res = _run_gem()

    if res is not None and validador is None:
        _cache_set_prompt(ck, res)
    return res


def generar_codigo_multimotor(
    prompt_codigo: str,
    inicio: float = 0.0,
    max_seg: int = 180,
    max_tokens: int = 8192,
    preferir_externos: bool = False,
    omitir_lite: bool = True,
    validador: Callable[[dict[str, Any]], bool] | None = None,
) -> dict[str, Any] | None:
    _set_ultimo_proveedor("")
    if inicio <= 0 and max_seg > 0:
        inicio = time.time()

    def _val_cod(d: dict[str, Any]) -> bool:
        arch = d.get("archivos")
        parc = d.get("parches")
        ok_base = (isinstance(arch, dict) and len(arch) > 0) or (isinstance(parc, dict) and len(parc) > 0)
        return ok_base and (True if validador is None else bool(validador(d)))

    gemini_keys = _split_keys("GEMINI_API_KEY")
    mods_all = _asegurar_respaldo_gemini(descubrir_modelos_gemini_gratis(rapido_primero=False), rapido_primero=False)
    mods_fuertes = [m for m in mods_all if "lite" not in m.lower()] or mods_all[:2]
    mods_lite = [m for m in mods_all if "lite" in m.lower()]

    def _run_gem(mods_lista: list[str], tope_seg: int) -> dict[str, Any] | None:
        if not gemini_keys or not mods_lista:
            return None
        return _intentar_gemini_multimotor(
            gemini_keys, mods_lista, [prompt_codigo], inicio, tope_seg,
            max_tokens=max_tokens, tarea="programar", nivel_razonamiento="MEDIUM", validador=_val_cod,
        )

    def _run_ext(tope_seg: int) -> dict[str, Any] | None:
        return _intentar_externos_openai(
            prompt_codigo, "", solo_texto=True, inicio=inicio, max_seg=tope_seg,
            max_tokens=max_tokens, tarea="programar", validador=_val_cod, max_prompt_chars_groq=42_000,
        )

    mitad = max(25, int(max_seg * 0.50)) if (gemini_keys and max_seg > 0) else max_seg
    if preferir_externos:
        res = _run_ext(mitad)
        if res is None:
            res = _run_gem(mods_fuertes, max_seg)
    else:
        res = _run_gem(mods_fuertes, mitad)
        if res is None:
            res = _run_ext(max_seg)

    if res is None and not omitir_lite and mods_lite and _tiempo_restante(inicio, max_seg) > 8.0:
        res = _run_gem(mods_lite, max_seg)
    if res is not None:
        print(f"   [ia_comite] ✓ Código recibido de {obtener_ultimo_proveedor() or 'IA'}")
    return res


def analizar_documento_multimotor(
    contenido_bytes: bytes,
    mime_type: str,
    prompt_custom: str = "",
    inicio: float = 0.0,
    max_seg: int = 220,
    texto_extra: str = "",
    preferir_texto_externo: bool = False,
    max_tokens: int = 2400,
    tarea: str = "auditar",
    nivel_razonamiento: str = "auto",
    claves_requeridas: tuple[str, ...] | list[str] = (),
    validador: Callable[[dict[str, Any]], bool] | None = None,
) -> dict[str, Any] | None:
    _set_ultimo_proveedor("")
    if inicio <= 0 and max_seg > 0:
        inicio = time.time()
    rk = tuple(claves_requeridas or ())

    datos_bytes = contenido_bytes or b""
    mime_safe = str(mime_type or "application/pdf").strip()

    texto_ocr = (texto_extra or "").strip()
    if len(texto_ocr) < 160 and datos_bytes:
        texto_ocr = _extraer_texto_pdf_si_existe(datos_bytes, mime_safe)
    tiene_texto = len(texto_ocr) >= 160

    prompt_final = prompt_custom
    if tiene_texto:
        prompt_final = f"{prompt_custom}\n\nTEXTO EXTRAÍDO / VENTANA DEL DOCUMENTO:\n\"\"\"\n{texto_ocr[:10000]}\n\"\"\""

    gemini_keys = _split_keys("GEMINI_API_KEY")
    if preferir_texto_externo and tiene_texto:
        max_ext_pref = max(15, int(max_seg * 0.55)) if (gemini_keys and max_seg > 0) else max_seg
        res_ext = _intentar_externos_openai(
            prompt_final, "", solo_texto=True, inicio=inicio, max_seg=max_ext_pref,
            max_tokens=max_tokens, tarea=tarea, claves_requeridas=rk, validador=validador,
        )
        if res_ext is not None:
            return res_ext

    imgs_b64 = _preparar_b64_imagenes(datos_bytes, mime_safe, max_pags=(1 if tiene_texto else 3)) if datos_bytes else []
    if not tiene_texto and imgs_b64 and (_split_keys("GROQ_API_KEY") or _split_keys("ZAI_API_KEY")):
        max_vis_rap = min(max(15, int(max_seg * 0.45)), 90) if (gemini_keys and max_seg > 0) else min(max_seg, 90)
        res_vis_rap = _intentar_externos_openai(
            prompt_final, imgs_b64, solo_texto=False, inicio=inicio, max_seg=max_vis_rap,
            max_tokens=max_tokens, tarea=tarea, claves_requeridas=rk, validador=validador,
        )
        if res_vis_rap is not None:
            return res_vis_rap

    contents_gemini: list[Any] | None = None
    if datos_bytes and len(datos_bytes) <= MAX_INLINE_BYTES and types is not None and not (preferir_texto_externo and tiene_texto):
        contents_gemini = [types.Part.from_bytes(data=datos_bytes, mime_type=mime_safe), prompt_final]
    elif tiene_texto:
        contents_gemini = [prompt_final]
    elif datos_bytes and types is not None:
        img_fb = _renderizar_portada_pdf_jpg(datos_bytes, dpi=150)
        if img_fb and len(img_fb) <= MAX_INLINE_BYTES:
            contents_gemini = [types.Part.from_bytes(data=img_fb, mime_type="image/jpeg"), prompt_final]

    if contents_gemini is not None and gemini_keys:
        mods_gem = _asegurar_respaldo_gemini(descubrir_modelos_gemini_gratis(rapido_primero=False), rapido_primero=False)
        res_g = _intentar_gemini_multimotor(
            gemini_keys, mods_gem, contents_gemini, inicio, max_seg,
            max_tokens=max_tokens, tarea=tarea, nivel_razonamiento=nivel_razonamiento,
            claves_requeridas=rk, validador=validador,
        )
        if res_g is not None:
            return res_g

    if tiene_texto and not preferir_texto_externo:
        res_ext = _intentar_externos_openai(
            prompt_final, "", solo_texto=True, inicio=inicio, max_seg=max_seg,
            max_tokens=max_tokens, tarea=tarea, claves_requeridas=rk, validador=validador,
        )
        if res_ext is not None:
            return res_ext

    if imgs_b64:
        return _intentar_externos_openai(
            prompt_final, imgs_b64, solo_texto=False, inicio=inicio, max_seg=max_seg,
            max_tokens=max_tokens, tarea=tarea, claves_requeridas=rk, validador=validador,
        )
    return None


def analizar_video_multimotor(
    prompt_video: str,
    mp4_bytes: bytes = b"",
    youtube_url: str = "",
    tira_jpg: bytes = b"",
    inicio: float = 0.0,
    max_seg: int = 160,
    max_tokens: int = 2200,
    tarea: str = "auditar",
    nivel_razonamiento: str = "LOW",
    claves_requeridas: tuple[str, ...] | list[str] = (),
    validador: Callable[[dict[str, Any]], bool] | None = None,
) -> dict[str, Any] | None:
    _set_ultimo_proveedor("")
    if inicio <= 0 and max_seg > 0:
        inicio = time.time()
    rk = tuple(claves_requeridas or ())

    gemini_keys = _split_keys("GEMINI_API_KEY")
    if gemini_keys and genai is not None and types is not None and (mp4_bytes or youtube_url):
        mods_gem = _asegurar_respaldo_gemini(descubrir_modelos_gemini_gratis(rapido_primero=False), rapido_primero=False)
        mods_ord = sorted(mods_gem, key=lambda m: _score_modelo("Gemini", m, tarea=tarea), reverse=True)[:4]
        tmp_path: str | None = None
        try:
            if mp4_bytes:
                with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
                    tf.write(mp4_bytes)
                    tmp_path = tf.name

            for idx_k, k in enumerate(gemini_keys):
                with _LOCK:
                    if idx_k in _GEMINI_KEYS_PERM_BAD:
                        continue
                restante = _tiempo_restante(inicio, max_seg)
                if restante <= 8.0:
                    break
                client = _obtener_cliente_gemini(k, timeout_ms=int(max(12_000, min(90_000, restante * 1000))))
                if client is None:
                    continue
                uploaded_file: Any = None
                try:
                    if youtube_url and not mp4_bytes:
                        part_v: Any = types.Part.from_uri(file_uri=youtube_url, mime_type="video/mp4")
                    elif tmp_path is not None:
                        uploaded_file = client.files.upload(file=tmp_path)
                        max_espera = min(32.0, max(6.0, _tiempo_restante(inicio, max_seg) * 0.35))
                        t_poll = time.time()
                        while getattr(getattr(uploaded_file, "state", None), "name", "") == "PROCESSING":
                            if (time.time() - t_poll) >= max_espera:
                                raise TimeoutError("Gemini Files API PROCESSING excedió presupuesto.")
                            time.sleep(2)
                            uploaded_file = client.files.get(name=uploaded_file.name)
                        if getattr(getattr(uploaded_file, "state", None), "name", "") == "FAILED":
                            raise RuntimeError("Gemini Files API devolvió estado FAILED.")
                        part_v = uploaded_file
                    else:
                        continue

                    for mod in mods_ord:
                        with _LOCK:
                            if (
                                mod in _GEMINI_MOD_AGOTADO
                                or (idx_k, mod) in _GEMINI_AGOTADOS_PERM
                                or (idx_k, mod) in _GEMINI_AGOTADOS
                                or time.time() < _GEMINI_COOLDOWN.get((idx_k, mod), 0)
                            ):
                                continue
                        if _en_cooldown_persistente("Gemini", mod):
                            continue
                        if _tiempo_restante(inicio, max_seg) <= 5.0:
                            break
                        t_req = time.time()
                        try:
                            cfg_kw = _construir_cfg_gemini(mod, tarea=tarea, nivel_razonamiento=nivel_razonamiento, max_tokens=max_tokens)
                            resp = _invocar_gemini_con_fallback_cfg(client, mod, [part_v, prompt_video], cfg_kw)
                            lat_ms = (time.time() - t_req) * 1000.0
                            datos = _extraer_json(str(getattr(resp, "text", "") or ""))
                            if isinstance(datos, dict) and _cumple_esquema(datos, claves_requeridas=rk, validador=validador):
                                _set_ultimo_proveedor(f"GeminiVideo/{mod}")
                                _registrar_tel("Gemini", mod, "ok", lat_ms)
                                return datos
                            _registrar_tel("Gemini", mod, "bad_json", lat_ms)
                        except Exception as e_m:
                            accion = _manejar_error_gemini(e_m, idx_k, mod, mods_ord, len(gemini_keys))
                            if idx_k in _GEMINI_KEYS_PERM_BAD:
                                break
                            if accion == "break_mod":
                                continue
                except Exception as e_up:
                    print(f"   [ia_comite] Upload/Vídeo Gemini key #{idx_k + 1}: {_sanear_log(e_up)[:120]}")
                finally:
                    if uploaded_file is not None:
                        try:
                            client.files.delete(name=uploaded_file.name)
                        except Exception as e:
                            print(f"   [ia_comite L1728] {type(e).__name__}: {str(e)[:60]}")
        finally:
            if tmp_path is not None and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception as e:
                    print(f"   [ia_comite L1734] {type(e).__name__}: {str(e)[:60]}")

    if tira_jpg and _tiempo_restante(inicio, max_seg) > 8.0:
        prompt_tira = (
            prompt_video
            + "\nNOTA: Estás analizando una tira de fotogramas clave secuenciales del vídeo "
            "(inicio 0-2s en alta densidad, desarrollo, punto medio y cierre). "
            "Evalúa encuadre 9:16, zonas seguras IG, nitidez, legibilidad, variedad de planos y posibles defectos."
        )
        return analizar_documento_multimotor(
            tira_jpg, "image/jpeg", prompt_tira,
            inicio=inicio, max_seg=max_seg, max_tokens=max_tokens,
            tarea=tarea, nivel_razonamiento=nivel_razonamiento,
            claves_requeridas=rk, validador=validador,
        )
    return None