import atexit
import base64
import copy
import hashlib
import io
import json
import os
import re
import time

try:
    from google import genai
    from google.genai import types
except Exception:
    genai = None
    types = None

try:
    from PIL import Image, ImageOps
except Exception:
    Image = None
    ImageOps = None

try:
    import requests
except Exception:
    requests = None

try:
    import pymupdf
except Exception:
    pymupdf = None

MODELOS_GEMINI_RESPALDO_FIJO = [
    "gemini-helium",
    "gemini-4-hydrogen",
    "gemini-3.5-flash-lite",
]

_GEMINI_EXCLUIR_RE = re.compile(
    r"(?:pro|ultra|argon|carbon|neon|tts|image|imagen|veo|embed|decision|aqa|"
    r"robotics|computer|research|live|audio|nano|transcribe|lyria|learnlm|"
    r"customtools|latest|gemma|omni|antigravity|exp-|\b1\.0\b|\b1\.5\b|\b2\.0\b|\b2\.5\b|\b3\.[0-4]\b)"
)

_GEMINI_AGOTADOS: set[tuple[int, str]] = set()
_GEMINI_AGOTADOS_PERM: set[tuple[int, str]] = set()
_GEMINI_KEYS_PERM_BAD: set[int] = set()
_GEMINI_COOLDOWN: dict[tuple[int, str], float] = {}
_GEMINI_MOD_AGOTADO: set[str] = set()
_CLIENTES_GEMINI: dict[str, object] = {}
_PROVS_AGOTADOS: set[tuple[str, str]] = set()
_PROVS_COOLDOWN: dict[tuple[str, str], float] = {}
_CACHE_MODELOS: dict[str, list[str]] = {}
_CACHE_MODELOS_EXP: dict[str, float] = {}
_PROMPT_CACHE: dict[str, dict] = {}
_ULTIMO_PROVEEDOR = ""

_HTTP_SESSION = requests.Session() if requests is not None else None

MAX_INLINE_BYTES = 18 * 1024 * 1024
_DISCOVERY_FALLBACK_TTL = 600.0
_MAX_PROMPT_CACHE = 64

# Telemetría persistente y privada en Config_Sistema (Google Sheets)
_TEL_KEY = "IA_TELEMETRIA_JSON"
_TEL_TAB = "Config_Sistema"
_TEL_DATA: dict[str, dict] = {}
_TEL_LOADED = False
_TEL_DIRTY = False
_TEL_ROW_IDX: int | None = None
_TEL_ATEXIT_REG = False
_TEL_MAX_ENTRIES = 60
_TEL_RETENCION_S = 30 * 86400

_CUOTA_BIAS: dict[str, float] = {
    "Groq": 8.0,
    "Z.AI": 7.0,
    "Cloudflare": 6.0,
    "SambaNova": 5.0,
    "NVIDIA": 5.0,
    "Cohere": 3.0,
    "Mistral": 2.0,
    "OpenRouter": 0.0,
    "Gemini": 0.0,
}

_COOLDOWNS_PERSIST: dict[str, int] = {
    "402": 86400,
    "404": 43200,
    "429_day": 21600,
    "bad_json": 7200,
    "429_min": 900,
    "net": 600,
}


def obtener_ultimo_proveedor() -> str:
    return _ULTIMO_PROVEEDOR


def _sheet_id_limpio() -> str:
    raw = os.environ.get("SHEET_ID", "").strip()
    return raw.split("/d/")[1].split("/")[0] if "/d/" in raw else raw


def _build_sheets_tel():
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
            json.loads(sa_raw), scopes=["https://www.googleapis.com/auth/spreadsheets"]
        )
        return build("sheets", "v4", credentials=creds), sheet_id
    except Exception:
        return None, ""


def _cargar_telemetria_si_aplica() -> None:
    global _TEL_LOADED, _TEL_ROW_IDX, _TEL_ATEXIT_REG, _TEL_DATA
    if _TEL_LOADED:
        return
    _TEL_LOADED = True
    svc, sheet_id = _build_sheets_tel()
    if svc is None:
        return
    try:
        rows = (
            svc.spreadsheets()
            .values()
            .get(spreadsheetId=sheet_id, range=f"'{_TEL_TAB}'!A2:B60")
            .execute()
            .get("values", [])
        )
        for idx, r in enumerate(rows, start=2):
            if len(r) >= 2 and str(r[0]).strip() == _TEL_KEY:
                _TEL_ROW_IDX = idx
                parsed = json.loads(str(r[1] or "{}"))
                if isinstance(parsed, dict):
                    _TEL_DATA = {str(k): v for k, v in parsed.items() if isinstance(v, dict)}
                break
    except Exception:
        pass
    if not _TEL_ATEXIT_REG:
        atexit.register(_volcar_telemetria_si_dirty)
        _TEL_ATEXIT_REG = True


def _compactar_telemetria() -> dict[str, dict]:
    ahora = time.time()
    vivos = {
        k: v
        for k, v in _TEL_DATA.items()
        if (ahora - float(v.get("ts") or 0)) <= _TEL_RETENCION_S
    }
    if len(vivos) > _TEL_MAX_ENTRIES:
        ordenados = sorted(vivos.items(), key=lambda kv: float(kv[1].get("ts") or 0), reverse=True)
        vivos = dict(ordenados[:_TEL_MAX_ENTRIES])
    return vivos


def _volcar_telemetria_si_dirty() -> None:
    global _TEL_DIRTY
    if not _TEL_DIRTY:
        return
    svc, sheet_id = _build_sheets_tel()
    if svc is None:
        return
    try:
        payload = json.dumps(_compactar_telemetria(), separators=(",", ":"), ensure_ascii=True)
        if len(payload) > 45000:
            return
        if _TEL_ROW_IDX is not None:
            svc.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=f"'{_TEL_TAB}'!B{_TEL_ROW_IDX}",
                valueInputOption="RAW",
                body={"values": [[payload]]},
            ).execute()
        else:
            meta = svc.spreadsheets().get(spreadsheetId=sheet_id).execute()
            tabs = {s["properties"]["title"] for s in meta.get("sheets", [])}
            if _TEL_TAB not in tabs:
                return
            svc.spreadsheets().values().append(
                spreadsheetId=sheet_id,
                range=f"'{_TEL_TAB}'!A:C",
                valueInputOption="RAW",
                body={"values": [[_TEL_KEY, payload, "Telemetria persistente auto-optimizable (ia_comite.py)"]]},
            ).execute()
        _TEL_DIRTY = False
    except Exception:
        pass


def _registrar_tel(prov: str, mod: str, resultado: str, lat_ms: float = 0.0) -> None:
    global _TEL_DIRTY
    _cargar_telemetria_si_aplica()
    k = f"{prov}/{mod}"[:90]
    ahora = int(time.time())
    st = _TEL_DATA.setdefault(
        k,
        {"ok": 0, "bad": 0, "e429": 0, "e402": 0, "e404": 0, "enet": 0, "sb": 0, "s4": 0, "sn": 0, "lat": 0, "cool": 0, "ts": ahora, "err": ""},
    )
    st["ts"] = ahora
    if resultado == "ok":
        st["ok"] = int(st.get("ok") or 0) + 1
        st["sb"] = 0
        st["s4"] = 0
        st["sn"] = 0
        st["cool"] = 0
        st["err"] = ""
        if lat_ms > 0:
            old_lat = float(st.get("lat") or 0)
            st["lat"] = int(lat_ms if old_lat <= 0 else (old_lat * 0.7 + lat_ms * 0.3))
    elif resultado == "bad_json":
        st["bad"] = int(st.get("bad") or 0) + 1
        st["sb"] = int(st.get("sb") or 0) + 1
        st["err"] = "bad_json"
        if st["sb"] >= 3:
            st["cool"] = ahora + _COOLDOWNS_PERSIST["bad_json"]
    elif resultado == "402":
        st["e402"] = int(st.get("e402") or 0) + 1
        st["cool"] = ahora + _COOLDOWNS_PERSIST["402"]
        st["err"] = "402"
    elif resultado == "404":
        st["e404"] = int(st.get("e404") or 0) + 1
        st["cool"] = ahora + _COOLDOWNS_PERSIST["404"]
        st["err"] = "404"
    elif resultado == "429_day":
        st["e429"] = int(st.get("e429") or 0) + 1
        st["cool"] = ahora + _COOLDOWNS_PERSIST["429_day"]
        st["err"] = "429_day"
    elif resultado == "429_min":
        st["e429"] = int(st.get("e429") or 0) + 1
        st["s4"] = int(st.get("s4") or 0) + 1
        st["err"] = "429_min"
        if st["s4"] >= 3:
            st["cool"] = ahora + _COOLDOWNS_PERSIST["429_min"]
    elif resultado == "net":
        st["enet"] = int(st.get("enet") or 0) + 1
        st["sn"] = int(st.get("sn") or 0) + 1
        st["err"] = "net"
        if st["sn"] >= 3:
            st["cool"] = ahora + _COOLDOWNS_PERSIST["net"]
    _TEL_DIRTY = True


def _en_cooldown_persistente(prov: str, mod: str) -> bool:
    _cargar_telemetria_si_aplica()
    st = _TEL_DATA.get(f"{prov}/{mod}"[:90])
    if not st:
        return False
    return time.time() < float(st.get("cool") or 0)


def _score_modelo(prov: str, mod: str) -> float:
    _cargar_telemetria_si_aplica()
    bias = _CUOTA_BIAS.get(prov, 0.0)
    st = _TEL_DATA.get(f"{prov}/{mod}"[:90])
    if not st:
        return 70.0 + bias
    if time.time() < float(st.get("cool") or 0):
        return -1000.0 + bias
    ok = float(st.get("ok") or 0)
    bad = float(st.get("bad") or 0)
    fallos_duros = float(st.get("e429") or 0) * 0.5 + float(st.get("enet") or 0) * 0.4 + float(st.get("e402") or 0)
    total = ok + bad + fallos_duros
    tasa_ok = (ok + 2.0) / (total + 3.0)
    tasa_bad = bad / max(1.0, ok + bad)
    lat_pen = min(float(st.get("lat") or 0) / 300.0, 22.0)
    return tasa_ok * 100.0 - tasa_bad * 45.0 - lat_pen + bias


def obtener_resumen_telemetria(top_n: int = 8) -> str:
    """Devuelve resumen compacto de salud/latencia de modelos para auditor_sistema.py."""
    _cargar_telemetria_si_aplica()
    if not _TEL_DATA:
        return "Sin telemetría histórica aún"
    ahora = time.time()
    pares = []
    for k, st in _TEL_DATA.items():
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
        ("Cohere", len(_split_keys("COHERE_API_KEY"))),
        ("Cloudflare", cf_ok),
        ("OpenRouter", len(_split_keys("OPENROUTER_API_KEY"))),
        ("Mistral", len(_split_keys("MISTRAL_API_KEY"))),
    ]
    return " | ".join(f"{n}:{c}" for n, c in conteos if c > 0) or "NINGUNO"


def _get_cache_modelos(key: str) -> list[str] | None:
    if key not in _CACHE_MODELOS:
        return None
    exp = _CACHE_MODELOS_EXP.get(key)
    if exp is not None and time.time() > exp:
        return None
    return _CACHE_MODELOS[key]


def _set_cache_modelos(key: str, valor: list[str], ttl: float | None = None) -> list[str]:
    _CACHE_MODELOS[key] = valor
    if ttl is None:
        _CACHE_MODELOS_EXP.pop(key, None)
    else:
        _CACHE_MODELOS_EXP[key] = time.time() + ttl
    return valor


def _cache_get_prompt(cache_k: str) -> dict | None:
    hit = _PROMPT_CACHE.get(cache_k)
    return copy.deepcopy(hit) if hit is not None else None


def _cache_set_prompt(cache_k: str, data: dict) -> None:
    if len(_PROMPT_CACHE) >= _MAX_PROMPT_CACHE:
        primera = next(iter(_PROMPT_CACHE))
        _PROMPT_CACHE.pop(primera, None)
    _PROMPT_CACHE[cache_k] = copy.deepcopy(data)


def _hash_prompt_cache(modo: str, prompt: str, imgs_b64: list[str] | None = None) -> str:
    h = hashlib.sha256()
    h.update(modo.encode("utf-8"))
    h.update(b"|")
    h.update(re.sub(r"\s+", " ", prompt.strip()).encode("utf-8"))
    if imgs_b64:
        for b in imgs_b64:
            h.update(b"|")
            h.update(str(len(b)).encode("ascii"))
            h.update(b[:128].encode("ascii", errors="ignore"))
    return h.hexdigest()


def _tiempo_restante(inicio: float, max_seg: int) -> float:
    if inicio <= 0 or max_seg <= 0:
        return float("inf")
    return max_seg - (time.time() - inicio)


def _modelo_gemini_usa_thinking(modelo: str) -> bool:
    ml = str(modelo or "").lower()
    if "lite" in ml:
        return False
    return (
        any(v in ml for v in ("helium", "hydrogen", "3.8", "4-", "3.7", "3.6"))
        or not bool(re.search(r"gemini-\d", ml))
    )


def _asegurar_respaldo_gemini(mods: list[str], rapido_primero: bool = False) -> list[str]:
    out: list[str] = []
    fijos = (
        ["gemini-3.5-flash-lite", "gemini-helium", "gemini-4-hydrogen"]
        if rapido_primero
        else list(MODELOS_GEMINI_RESPALDO_FIJO)
    )
    for m in (mods or []) + fijos:
        m_s = str(m or "").strip()
        if m_s and m_s not in out:
            out.append(m_s)
    return out


def _safe_json_response(resp) -> dict | None:
    try:
        data = resp.json()
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _extraer_contenido_openai(resp) -> tuple[str, str]:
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
        ("gemma-4", "qwen3.8", "qwen3", "deepseek", "llama-4", "mistral", "glm", "helium")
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
            cands = []
            for m in (_safe_json_response(r) or {}).get("models", []):
                if not isinstance(m, dict):
                    continue
                mid = str(m.get("name") or "").replace("models/", "").strip()
                ml = mid.lower()
                if not ml.startswith("gemini-") or "generateContent" not in (
                    m.get("supportedGenerationMethods") or []
                ):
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
                    prio = (
                        95
                        if es_lite
                        else (
                            90
                            if es_helium
                            else (
                                82
                                if (es_sin_num and not es_hydrogen)
                                else (75 if es_hydrogen else 60 + min(ver, 20.0))
                            )
                        )
                    )
                else:
                    prio = (
                        95
                        if es_helium
                        else (
                            88
                            if (es_sin_num and not es_hydrogen)
                            else (
                                80
                                if es_hydrogen
                                else (70 + min(ver, 20.0) if not es_lite else 50 + min(ver, 20.0))
                            )
                        )
                    )
                if re.search(r"(?:preview|-\d{4}$)", ml):
                    prio -= 8
                cands.append((prio, mid))
            cands.sort(key=lambda x: x[0], reverse=True)
            out = _asegurar_respaldo_gemini(
                [mid for _, mid in cands[:5]], rapido_primero=rapido_primero
            )[:6]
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
            cands = []
            for m in (_safe_json_response(r) or {}).get("models", []):
                mid = str(m.get("name") or "").replace("models/", "").strip() if isinstance(m, dict) else ""
                ml = mid.lower()
                if "tts" in ml and not any(x in ml for x in ("pro", "ultra", "argon", "carbon", "neon")):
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
    cache_k = f"groq_{es_vision}"
    cached = _get_cache_modelos(cache_k)
    if cached is not None:
        return cached
    base = (
        ["qwen/qwen3.8-27b", "meta-llama/llama-4-scout-17b-16e-instruct"]
        if es_vision
        else ["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"]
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
                if not any(x in mid.lower() for x in ("whisper", "guard", "tts", "orpheus", "embed", "rerank"))
                and (
                    ("vision" in mid.lower() or "scout" in mid.lower() or "qwen3.8" in mid.lower() or "llama-4" in mid.lower())
                    if es_vision
                    else any(k in mid.lower() for k in ("gpt-oss", "qwen3", "llama-4", "llama-3.3"))
                )
            ]
            out = [b for b in base if b in activos] + [n for n in sorted(nuevos, reverse=True) if n not in base]
            if out:
                return _set_cache_modelos(cache_k, out[:4])
        except Exception:
            continue
    return _set_cache_modelos(cache_k, base, ttl=_DISCOVERY_FALLBACK_TTL)


def descubrir_modelos_openrouter_gratis(es_vision: bool = False) -> list[str]:
    cache_k = f"or_{es_vision}"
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
                if (
                    not mid.endswith(":free")
                    or str(pr.get("prompt", "1")) != "0"
                    or str(pr.get("completion", "1")) != "0"
                ):
                    continue
                if es_vision and "image" not in ((m.get("architecture") or {}).get("input_modalities") or []):
                    continue
                if any(k in mid.lower() for k in ("gemma-4", "qwen3.8", "qwen3", "llama-4", "mistral", "deepseek", "helium", "glm")):
                    out.append(mid)
            out.sort(key=_prio_openrouter, reverse=True)
            for b in base:
                if b not in out:
                    out.append(b)
            return _set_cache_modelos(cache_k, out[:4])
    except Exception:
        pass
    return _set_cache_modelos(cache_k, base, ttl=_DISCOVERY_FALLBACK_TTL)


def descubrir_modelos_nvidia() -> list[str]:
    cached = _get_cache_modelos("nvidia")
    if cached is not None:
        return cached
    base = ["google/gemma-4-31b-it"]
    keys = _split_keys("NVIDIA_API_KEY")
    if not keys or _HTTP_SESSION is None:
        return _set_cache_modelos("nvidia", base, ttl=_DISCOVERY_FALLBACK_TTL)
    for tok in keys:
        try:
            r = _HTTP_SESSION.get(
                "https://integrate.api.nvidia.com/v1/models",
                headers={"Authorization": f"Bearer {tok}"},
                timeout=6,
            )
            if r.status_code != 200:
                continue
            activos = []
            for m in (_safe_json_response(r) or {}).get("data", []):
                mid = str(m.get("id") or "").strip() if isinstance(m, dict) else ""
                ml = mid.lower()
                if not mid or any(
                    x in ml
                    for x in (
                        "embed", "rerank", "guard", "nemotron-parse", "cosmos", "reward",
                        "whisper", "tts", "safety", "shield", "clip", "2-instruct",
                    )
                ):
                    continue
                if any(k in ml for k in ("gemma-4", "qwen", "llama-4", "llama-3.3", "deepseek", "mistral-large")):
                    activos.append(mid)
            if activos:
                activos.sort(
                    key=lambda s: (
                        "gemma-4" in s.lower(),
                        "qwen" in s.lower(),
                        "mistral-large" in s.lower(),
                        "llama-4" in s.lower(),
                    ),
                    reverse=True,
                )
                return _set_cache_modelos("nvidia", activos[:3])
        except Exception:
            continue
    return _set_cache_modelos("nvidia", base, ttl=_DISCOVERY_FALLBACK_TTL)


def __getattr__(name: str):
    if name == "MODELOS_GEMINI":
        return descubrir_modelos_gemini_gratis(rapido_primero=False)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _obtener_cliente_gemini(k: str, forzar: bool = False):
    if genai is None:
        return None
    if forzar or k not in _CLIENTES_GEMINI:
        try:
            if types is not None:
                _CLIENTES_GEMINI[k] = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=34_000))
            else:
                _CLIENTES_GEMINI[k] = genai.Client(api_key=k)
        except Exception:
            _CLIENTES_GEMINI[k] = genai.Client(api_key=k)
    return _CLIENTES_GEMINI[k]


def _sanear_saltos_en_json(s: str) -> str:
    out, en_str, esc = [], False, False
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


def _extraer_json(texto: str):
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
        except Exception:
            pass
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


def extraer_texto_pdf_completo(contenido_bytes: bytes, max_pags: int = 8) -> str:
    if pymupdf is None or not contenido_bytes or not contenido_bytes.startswith(b"%PDF"):
        return ""
    try:
        doc = pymupdf.open(stream=contenido_bytes, filetype="pdf")
        try:
            partes = []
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
                doc[i].get_pixmap(dpi=dpi, alpha=False).tobytes("jpeg")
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
    contenido_bytes: bytes,
    mime_type: str,
    max_px: int = 1350,
    max_pags: int = 3,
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


def _llamar_gemini_rest_texto(k: str, mod: str, prompt: str, timeout_s: float) -> str:
    """Fallback REST puro si google-genai no estuviera instalado en un runner ligero."""
    if _HTTP_SESSION is None:
        return ""
    r = _HTTP_SESSION.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent",
        headers={"x-goog-api-key": k, "Content-Type": "application/json"},
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
        },
        timeout=(min(10.0, timeout_s), timeout_s),
    )
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:140]}")
    data = _safe_json_response(r) or {}
    cands = data.get("candidates") or []
    parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
    return "\n".join(str(p.get("text") or "") for p in parts if isinstance(p, dict)).strip()


def _intentar_gemini_multimotor(
    gemini_keys: list[str],
    modelos: list[str],
    contents_gemini: list,
    inicio: float,
    max_seg: int,
) -> dict | None:
    global _ULTIMO_PROVEEDOR
    modelos_ord = sorted(modelos, key=lambda m: _score_modelo("Gemini", m), reverse=True)
    for mod in modelos_ord:
        if mod in _GEMINI_MOD_AGOTADO or _en_cooldown_persistente("Gemini", mod):
            continue
        fallos_429_mod = 0
        for idx_k, k in enumerate(gemini_keys):
            if idx_k in _GEMINI_KEYS_PERM_BAD:
                continue
            if (idx_k, mod) in _GEMINI_AGOTADOS_PERM or (idx_k, mod) in _GEMINI_AGOTADOS:
                continue
            if time.time() < _GEMINI_COOLDOWN.get((idx_k, mod), 0):
                continue
            restante = _tiempo_restante(inicio, max_seg)
            if restante <= 1.0:
                return None
            t_req = time.time()
            try:
                if genai is not None and types is not None:
                    client = _obtener_cliente_gemini(k)
                    cfg_kw: dict = {"response_mime_type": "application/json", "temperature": 0.0}
                    usa_think = _modelo_gemini_usa_thinking(mod)
                    if usa_think and hasattr(types, "ThinkingConfig"):
                        cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                    try:
                        resp = client.models.generate_content(
                            model=mod,
                            contents=contents_gemini,
                            config=types.GenerateContentConfig(**cfg_kw),
                        )
                    except Exception as e_t:
                        msg_t = str(e_t).lower()
                        if usa_think and any(x in msg_t for x in ("thinking", "400", "invalid", "unsupported")):
                            cfg_kw.pop("thinking_config", None)
                            resp = client.models.generate_content(
                                model=mod,
                                contents=contents_gemini,
                                config=types.GenerateContentConfig(**cfg_kw),
                            )
                        else:
                            raise
                    txt_resp = getattr(resp, "text", "") or ""
                elif len(contents_gemini) == 1 and isinstance(contents_gemini[0], str):
                    to_rest = 28.0 if restante == float("inf") else max(5.0, min(28.0, restante - 0.5))
                    txt_resp = _llamar_gemini_rest_texto(k, mod, contents_gemini[0], to_rest)
                else:
                    return None

                lat_ms = (time.time() - t_req) * 1000.0
                datos = _extraer_json(txt_resp)
                if isinstance(datos, dict):
                    _ULTIMO_PROVEEDOR = f"Gemini/{mod}"
                    _registrar_tel("Gemini", mod, "ok", lat_ms)
                    return datos
                _registrar_tel("Gemini", mod, "bad_json", lat_ms)
                print(f"   [ia_comite] Gemini/{mod} sin JSON válido.")
            except Exception as e:
                err, err_l = str(e), str(e).lower()
                if any(c in err for c in ("401", "402", "403", "API_KEY_INVALID")):
                    _GEMINI_KEYS_PERM_BAD.add(idx_k)
                    for m_all in modelos:
                        _GEMINI_AGOTADOS_PERM.add((idx_k, m_all))
                    if "402" in err:
                        _registrar_tel("Gemini", mod, "402")
                    print(f"   [ia_comite] Gemini key #{idx_k + 1} inválida (HTTP 401/403).")
                elif any(c in err for c in ("404", "410", "NOT_FOUND")):
                    _GEMINI_AGOTADOS_PERM.add((idx_k, mod))
                    _GEMINI_MOD_AGOTADO.add(mod)
                    _registrar_tel("Gemini", mod, "404")
                    print(f"   [ia_comite] Gemini/{mod} no disponible (404), saltando.")
                    break
                elif any(c in err for c in ("429", "RESOURCE_EXHAUSTED")):
                    if any(x in err_l for x in ("perday", "per_day", "daily", "limit: 0", "exceeded your current quota")):
                        _GEMINI_AGOTADOS.add((idx_k, mod))
                        fallos_429_mod += 1
                        if fallos_429_mod >= len(gemini_keys):
                            _GEMINI_MOD_AGOTADO.add(mod)
                            _registrar_tel("Gemini", mod, "429_day")
                            print(f"   [ia_comite] Gemini/{mod} sin cuota diaria; pausado 6h.")
                            break
                    else:
                        _GEMINI_COOLDOWN[(idx_k, mod)] = time.time() + 65
                        _registrar_tel("Gemini", mod, "429_min")
                        print(f"   [ia_comite] Gemini/{mod} límite por minuto (cooldown 65s).")
                elif any(
                    c in err
                    for c in ("408", "500", "502", "503", "504", "UNAVAILABLE", "DEADLINE_EXCEEDED", "timed out", "timeout")
                ):
                    _GEMINI_COOLDOWN[(idx_k, mod)] = time.time() + 40
                    _registrar_tel("Gemini", mod, "net")
                    print(f"   [ia_comite] Gemini/{mod} saturado/timeout (cooldown 40s).")
                elif "closed" in err_l:
                    _obtener_cliente_gemini(k, forzar=True)
                else:
                    print(f"   [ia_comite] Gemini/{mod}: {err[:100]}")
    return None


def _normalizar_lista_b64(b64: str | list[str]) -> list[str]:
    if isinstance(b64, list):
        return [x for x in b64 if x]
    return [b64] if b64 else []


def _construir_content_openai(prompt: str, imgs_b64: list[str], es_vis: bool):
    if not es_vis:
        return prompt
    partes: list[dict] = [{"type": "text", "text": prompt}]
    for b in imgs_b64:
        partes.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b}"}})
    return partes


def _retry_after_seg(resp, default_seg: int = 45) -> int:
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
) -> dict | None:
    """Cascada externa auto-optimizable 100% gratuita (Groq, Z.AI, SambaNova, NVIDIA, Cohere, Cloudflare, OpenRouter, Mistral)."""
    global _ULTIMO_PROVEEDOR
    if _HTTP_SESSION is None:
        return None
    imgs_b64 = _normalizar_lista_b64(b64)
    es_vis = (not solo_texto) and bool(imgs_b64)
    if not solo_texto and not imgs_b64:
        return None

    cf_acc = os.environ.get("CF_ACCOUNT_ID", "").strip()
    proveedores = [
        ("Groq", "https://api.groq.com/openai/v1/chat/completions", _split_keys("GROQ_API_KEY"), descubrir_modelos_groq(es_vision=es_vis), True),
        ("Z.AI", "https://api.z.ai/api/paas/v4/chat/completions", _split_keys("ZAI_API_KEY"), ["glm-4.6v-flash"] if es_vis else ["glm-4.7-flash", "glm-4.5-flash"], True),
        ("SambaNova", "https://api.sambanova.ai/v1/chat/completions", _split_keys("SAMBANOVA_API_KEY"), ["gpt-oss-120b", "Meta-Llama-3.3-70B-Instruct"] if not es_vis else [], True),
        ("NVIDIA", "https://integrate.api.nvidia.com/v1/chat/completions", _split_keys("NVIDIA_API_KEY"), descubrir_modelos_nvidia() if not es_vis else ["google/gemma-4-31b-it"], False),
        ("Cohere", "https://api.cohere.ai/compatibility/v1/chat/completions", _split_keys("COHERE_API_KEY"), ["command-a-03-2025"] if not es_vis else ["command-a-vision-07-2025"], False),
        ("Cloudflare", f"https://api.cloudflare.com/client/v4/accounts/{cf_acc}/ai/v1/chat/completions" if cf_acc else "", _cf_tokens(), ["@cf/meta/llama-3.2-11b-vision-instruct"] if es_vis else ["@cf/openai/gpt-oss-120b", "@cf/meta/llama-3.3-70b-instruct-fp8-fast"], False),
        ("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", _split_keys("OPENROUTER_API_KEY"), descubrir_modelos_openrouter_gratis(es_vision=es_vis), False),
        ("Mistral", "https://api.mistral.ai/v1/chat/completions", _split_keys("MISTRAL_API_KEY"), ["pixtral-12b-2409"] if es_vis else ["mistral-small-latest", "mistral-medium-latest"], True),
    ]

    proveedores.sort(
        key=lambda item: max((_score_modelo(item[0], m) for m in item[3]), default=-9999.0),
        reverse=True,
    )

    max_read_to = 48 if es_vis else 28
    ahora = time.time()
    for prov, url, tokens, mods, use_j in proveedores:
        if not url or not tokens or not mods:
            continue
        mods_ord = sorted(mods, key=lambda m: _score_modelo(prov, m), reverse=True)
        for tok in tokens:
            restante = _tiempo_restante(inicio, max_seg)
            if restante <= 2.0:
                return None
            cred_id = (prov, hashlib.sha256(tok.encode("utf-8")).hexdigest()[:10])
            if cred_id in _PROVS_AGOTADOS or ahora < _PROVS_COOLDOWN.get(cred_id, 0):
                continue
            for mod in mods_ord:
                if _en_cooldown_persistente(prov, mod):
                    continue
                restante = _tiempo_restante(inicio, max_seg)
                if restante <= 2.0:
                    return None
                read_to = max_read_to if restante == float("inf") else max(5.0, min(float(max_read_to), restante - 1.0))
                conn_to = min(10.0, read_to)
                t_req = time.time()
                try:
                    content = _construir_content_openai(prompt, imgs_b64, es_vis)
                    payload: dict = {
                        "model": mod,
                        "temperature": 0.0,
                        "max_tokens": max_tokens,
                        "messages": [{"role": "user", "content": content}],
                    }
                    if use_j:
                        payload["response_format"] = {"type": "json_object"}
                    if prov == "Groq":
                        ml = mod.lower()
                        if "qwen" in ml and (es_vis or max_tokens <= 400):
                            payload["reasoning_effort"] = "none"
                        elif "gpt-oss" in ml and max_tokens <= 400:
                            payload["reasoning_effort"] = "low"

                    hdrs = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
                    if prov == "OpenRouter":
                        hdrs["X-Title"] = "Las Correlativas Murcianas"

                    r = _HTTP_SESSION.post(url, headers=hdrs, json=payload, timeout=(conn_to, read_to))
                    if r.status_code == 400 and (
                        "response_format" in payload or "reasoning_effort" in payload or len(imgs_b64) > 1
                    ):
                        payload.pop("response_format", None)
                        payload.pop("reasoning_effort", None)
                        if es_vis and len(imgs_b64) > 1:
                            payload["messages"] = [
                                {"role": "user", "content": _construir_content_openai(prompt, imgs_b64[:1], True)}
                            ]
                        r = _HTTP_SESSION.post(url, headers=hdrs, json=payload, timeout=(conn_to, read_to))

                    lat_ms = (time.time() - t_req) * 1000.0
                    if r.status_code == 200:
                        txt_out, finish_r = _extraer_contenido_openai(r)
                        datos = _extraer_json(txt_out)
                        if isinstance(datos, dict):
                            _ULTIMO_PROVEEDOR = f"{prov}/{mod}"
                            _registrar_tel(prov, mod, "ok", lat_ms)
                            return datos
                        _registrar_tel(prov, mod, "bad_json", lat_ms)
                        mot = "truncado (length)" if finish_r == "length" else "sin JSON válido"
                        print(f"   [ia_comite] {prov}/{mod} HTTP 200 {mot}.")
                    elif r.status_code in (401, 402, 403):
                        _PROVS_AGOTADOS.add(cred_id)
                        if r.status_code == 402:
                            _registrar_tel(prov, mod, "402")
                        print(f"   [ia_comite] {prov} HTTP {r.status_code} (clave desactivada).")
                        break
                    elif r.status_code in (404, 410):
                        _registrar_tel(prov, mod, "404")
                        print(f"   [ia_comite] {prov}/{mod} HTTP {r.status_code} (pausado 12h).")
                    elif r.status_code in (429, 500, 502, 503, 504):
                        espera = _retry_after_seg(r, 45) if r.status_code == 429 else 45
                        _PROVS_COOLDOWN[cred_id] = time.time() + espera
                        _registrar_tel(prov, mod, "429_min" if r.status_code == 429 else "net")
                        print(f"   [ia_comite] {prov}/{mod} HTTP {r.status_code} (cooldown {espera}s).")
                        break
                    else:
                        print(f"   [ia_comite] {prov}/{mod} HTTP {r.status_code}.")
                except Exception as e_ext:
                    _PROVS_COOLDOWN[cred_id] = time.time() + 30
                    _registrar_tel(prov, mod, "net")
                    print(f"   [ia_comite] {prov}/{mod} error: {str(e_ext)[:90]}")
                    break
    return None


def analizar_texto_multimotor(
    prompt_texto: str,
    inicio: float = 0.0,
    max_seg: int = 120,
    max_tokens: int = 2400,
) -> dict | None:
    global _ULTIMO_PROVEEDOR
    _ULTIMO_PROVEEDOR = ""
    if inicio <= 0 and max_seg > 0:
        inicio = time.time()

    ck = _hash_prompt_cache("txt", prompt_texto)
    cached = _cache_get_prompt(ck)
    if cached is not None:
        _ULTIMO_PROVEEDOR = "CACHE_RAM"
        return cached

    gemini_keys = _split_keys("GEMINI_API_KEY")
    max_seg_ext = max(8, int(max_seg * 0.55)) if (gemini_keys and max_seg > 0) else max_seg
    res_ext = _intentar_externos_openai(
        prompt_texto, "", solo_texto=True, inicio=inicio, max_seg=max_seg_ext, max_tokens=max_tokens
    )
    if res_ext is not None:
        _cache_set_prompt(ck, res_ext)
        return res_ext
    if gemini_keys:
        mods_gem = _asegurar_respaldo_gemini(
            descubrir_modelos_gemini_gratis(rapido_primero=True), rapido_primero=True
        )
        res_g = _intentar_gemini_multimotor(gemini_keys, mods_gem, [prompt_texto], inicio, max_seg)
        if res_g is not None:
            _cache_set_prompt(ck, res_g)
        return res_g
    return None


def analizar_documento_multimotor(
    contenido_bytes: bytes,
    mime_type: str,
    prompt_custom: str = "",
    inicio: float = 0.0,
    max_seg: int = 220,
    texto_extra: str = "",
    preferir_texto_externo: bool = False,
    max_tokens: int = 2400,
) -> dict | None:
    global _ULTIMO_PROVEEDOR
    _ULTIMO_PROVEEDOR = ""
    if inicio <= 0 and max_seg > 0:
        inicio = time.time()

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
            prompt_final, "", solo_texto=True, inicio=inicio, max_seg=max_ext_pref, max_tokens=max_tokens
        )
        if res_ext is not None:
            return res_ext

    imgs_b64 = _preparar_b64_imagenes(datos_bytes, mime_safe, max_pags=(1 if tiene_texto else 3)) if datos_bytes else []
    if not tiene_texto and imgs_b64 and (_split_keys("GROQ_API_KEY") or _split_keys("ZAI_API_KEY")):
        max_vis_rap = min(max(15, int(max_seg * 0.45)), 90) if (gemini_keys and max_seg > 0) else min(max_seg, 90)
        res_vis_rap = _intentar_externos_openai(
            prompt_final, imgs_b64, solo_texto=False, inicio=inicio, max_seg=max_vis_rap, max_tokens=max_tokens
        )
        if res_vis_rap is not None:
            return res_vis_rap

    contents_gemini = None
    if datos_bytes and len(datos_bytes) <= MAX_INLINE_BYTES and types is not None and not (preferir_texto_externo and tiene_texto):
        contents_gemini = [types.Part.from_bytes(data=datos_bytes, mime_type=mime_safe), prompt_final]
    elif tiene_texto:
        contents_gemini = [prompt_final]
    elif datos_bytes and types is not None:
        img_fb = _renderizar_portada_pdf_jpg(datos_bytes, dpi=150)
        if img_fb and len(img_fb) <= MAX_INLINE_BYTES:
            contents_gemini = [types.Part.from_bytes(data=img_fb, mime_type="image/jpeg"), prompt_final]

    if contents_gemini is not None and gemini_keys:
        mods_gem = _asegurar_respaldo_gemini(
            descubrir_modelos_gemini_gratis(rapido_primero=False), rapido_primero=False
        )
        res_g = _intentar_gemini_multimotor(gemini_keys, mods_gem, contents_gemini, inicio, max_seg)
        if res_g is not None:
            return res_g

    if tiene_texto and not preferir_texto_externo:
        res_ext = _intentar_externos_openai(
            prompt_final, "", solo_texto=True, inicio=inicio, max_seg=max_seg, max_tokens=max_tokens
        )
        if res_ext is not None:
            return res_ext

    if imgs_b64:
        return _intentar_externos_openai(
            prompt_final, imgs_b64, solo_texto=False, inicio=inicio, max_seg=max_seg, max_tokens=max_tokens
        )

    return None