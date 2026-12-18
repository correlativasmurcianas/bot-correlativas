import os
import re
import sys
import json
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google import genai
from google.genai import types

import meta_api

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)


def _limpiar_cf_token(raw: str) -> str:
    s = (raw or "").strip()
    m = re.search(r"Bearer\s+([A-Za-z0-9_.\-=]+)", s)
    if m:
        tok = m.group(1).strip()
        return "" if ("{" in tok or "}" in tok) else tok
    return "" if ("\n" in s or "curl " in s or "{" in s) else s


def _limpiar_cf_account(raw: str) -> str:
    s = (raw or "").strip()
    m = re.search(r"/accounts/([a-f0-9]{32})", s) or re.search(r"\b([a-f0-9]{32})\b", s)
    return m.group(1) if m else ("" if ("\n" in s or " " in s) else s)


RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()

META_IG_ID = os.environ.get("META_IG_ID", "").strip()
META_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()
META_GRAPH_VERSION = os.environ.get("META_GRAPH_VERSION", "v27.0").strip()

GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
CF_ACCOUNT_ID = _limpiar_cf_account(os.environ.get("CF_ACCOUNT_ID", "")) or "efd1615872b59df3c81add2512c09392"
CF_API_TOKEN = _limpiar_cf_token(os.environ.get("CF_API_TOKEN", ""))
MISTRAL_API_KEY = os.environ.get("MISTRAL_API_KEY", "").strip()
NVIDIA_API_KEY = os.environ.get("NVIDIA_API_KEY", "").strip()
SAMBANOVA_API_KEY = os.environ.get("SAMBANOVA_API_KEY", "").strip()
COHERE_API_KEY = os.environ.get("COHERE_API_KEY", "").strip()
try:
    import ia_comite
    MODELOS_GEMINI = ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False)
    MODELOS_GROQ = ia_comite.descubrir_modelos_groq(es_vision=False)
    MODELOS_OPENROUTER = ia_comite.descubrir_modelos_openrouter_gratis(es_vision=False)
except Exception:
    ia_comite = None
    MODELOS_GEMINI = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]
    MODELOS_GROQ = ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]
    MODELOS_OPENROUTER = ["openrouter/free", "google/gemma-4-31b-it:free"]

if "gemini-3.5-flash-lite" not in MODELOS_GEMINI:
    MODELOS_GEMINI.append("gemini-3.5-flash-lite")

PESTANA_METRICAS = "Metricas_Posts_IG"
PESTANA_AUDITORIA = "Auditoria_IG"
PESTANA_HIST_AUD = "Historial_Auditoria_IG"
PESTANA_HIST_STORIES = "Historial_Historias_IG"
DIAS_ES = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

_GEMINI_AGOTADOS = set()
_GEMINI_COOLDOWN = {}
_GEMINI_COOLDOWN_MODELO = {}
_GEMINI_SAT_MODELO = {}
_PROVS_AGOTADOS = set()
_GEMINI_CLIENTES = {}

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

if not META_IG_ID or not META_TOKEN:
    raise RuntimeError("Faltan META_IG_ID o META_ACCESS_TOKEN en GitHub Secrets.")

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"])
sheets_svc = build("sheets", "v4", credentials=creds)


def meta_get(endpoint: str, params: dict = None):
    global META_GRAPH_VERSION
    for intento in range(2):
        url = meta_api.meta_url(endpoint, META_GRAPH_VERSION)
        q = dict(params or {})
        q["access_token"] = META_TOKEN
        try:
            r = cffi_requests.get(url, params=q, timeout=15)
            data = r.json()
        except Exception as e:
            if intento == 0:
                time.sleep(2)
                continue
            return {"error": {"message": f"Error Meta API: {str(e)[:180]}"}}

        if isinstance(data, dict) and meta_api.es_error_version_obsoleta(data) and intento == 0:
            META_GRAPH_VERSION = meta_api.resolver_version_meta(META_IG_ID, META_TOKEN, sheets_svc, SHEET_ID, forzar_probe=True)
            continue
        if isinstance(data, dict) and "error" in data and r.status_code in (429, 500, 502, 503) and intento == 0:
            time.sleep(2.5)
            continue
        return data
    return {"error": {"message": "Fallo tras reintento Meta API"}}


def asegurar_pestana(nombre: str):
    meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if nombre not in existentes:
        sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": nombre}}}]}).execute()


def _sanear_celda_aud(v):
    if v is None:
        return ""
    if isinstance(v, (list, tuple, set)):
        return " | ".join(str(x).strip() for x in v if x is not None and str(x).strip())
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    return v if isinstance(v, (int, float, bool)) else str(v)


def escribir_hoja(nombre_pestana: str, filas: list[list]):
    asegurar_pestana(nombre_pestana)
    sheets_svc.spreadsheets().values().clear(spreadsheetId=SHEET_ID, range=f"'{nombre_pestana}'!A:Z").execute()
    if filas:
        filas_limpias = [[_sanear_celda_aud(c) for c in fila] for fila in filas]
        sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{nombre_pestana}'!A1", valueInputOption="RAW", body={"values": filas_limpias}).execute()


def _extraer_json(texto: str):
    texto = (texto or "").strip()
    try:
        data = json.loads(texto)
    except Exception:
        m = re.search(r"\{[\s\S]*\}", texto)
        if not m:
            return None
        try:
            data = json.loads(m.group())
        except Exception:
            return None
    return data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else None)


def _obtener_cliente_gemini(k: str, forzar: bool = False):
    if forzar or k not in _GEMINI_CLIENTES:
        _GEMINI_CLIENTES[k] = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=14_000))
    return _GEMINI_CLIENTES[k]


def _llamar_openai_auditor(prov: str, url: str, token: str, modelos: list[str], prompt: str, esperar_json: bool):
    if not token or prov in _PROVS_AGOTADOS:
        return None, ""
    for mod in modelos:
        try:
            payload = {"model": mod, "messages": [{"role": "user", "content": prompt}], "temperature": 0.0, "max_tokens": 2200}
            if esperar_json and prov in ("Groq", "SambaNova", "Mistral"):
                payload["response_format"] = {"type": "json_object"}
            r = cffi_requests.post(url, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, json=payload, timeout=24)
            if r.status_code == 200:
                txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
                if esperar_json:
                    data = _extraer_json(txt)
                    if data:
                        return data, f"{prov} ({mod})"
                elif txt:
                    return txt, f"{prov} ({mod})"
            elif r.status_code in (401, 402, 403, 404, 410, 429):
                _PROVS_AGOTADOS.add(prov)
                break
        except Exception as e:
            print(f"   [{prov} {mod} ERR] {str(e)[:100]}")
    return None, ""


def llamar_ia_texto(prompt: str, esperar_json: bool = True, etiqueta_agente: str = "Agente"):
    t_inicio_gem = time.time()
    for mod in MODELOS_GEMINI:
        if (time.time() - t_inicio_gem) > 38:
            print(f"   ⏭️ [{etiqueta_agente}] Tope 38s en Gemini alcanzado; saltando a proveedores de respaldo.")
            break
        if time.time() < _GEMINI_COOLDOWN_MODELO.get(mod, 0):
            continue
        for idx_k, k in enumerate(GEMINI_KEYS):
            if (time.time() - t_inicio_gem) > 38:
                break
            if (idx_k, mod) in _GEMINI_AGOTADOS or time.time() < _GEMINI_COOLDOWN.get((idx_k, mod), 0):
                continue
            try:
                client = _obtener_cliente_gemini(k)
                cfg_kw = {"temperature": 0.0}
                if esperar_json:
                    cfg_kw["response_mime_type"] = "application/json"
                if "3.8" in mod or "4-" in mod:
                    cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                cfg = types.GenerateContentConfig(**cfg_kw)
                try:
                    resp = client.models.generate_content(model=mod, contents=prompt, config=cfg)
                except RuntimeError as e_rt:
                    if "closed" in str(e_rt).lower():
                        resp = _obtener_cliente_gemini(k, forzar=True).models.generate_content(model=mod, contents=prompt, config=cfg)
                    else:
                        raise
                if esperar_json:
                    data = _extraer_json(resp.text)
                    if data:
                        _GEMINI_SAT_MODELO[mod] = 0
                        print(f"   ✓ [{etiqueta_agente}] Respondido por Gemini ({mod}, clave {idx_k+1})")
                        return data
                elif resp.text and resp.text.strip():
                    _GEMINI_SAT_MODELO[mod] = 0
                    print(f"   ✓ [{etiqueta_agente}] Respondido por Gemini ({mod}, clave {idx_k+1})")
                    return resp.text.strip()
            except Exception as e:
                err = str(e)
                err_low = err.lower()
                print(f"   [Gemini {mod} clave {idx_k+1}] {err[:105]}")
                if any(c in err for c in ("429", "RESOURCE_EXHAUSTED")):
                    _GEMINI_AGOTADOS.add((idx_k, mod))
                elif any(c in err_low for c in ("503", "504", "unavailable", "deadline_exceeded", "timed out", "timeout")):
                    _GEMINI_COOLDOWN[(idx_k, mod)] = time.time() + 180
                    _GEMINI_SAT_MODELO[mod] = _GEMINI_SAT_MODELO.get(mod, 0) + 1
                    if _GEMINI_SAT_MODELO[mod] >= 2:
                        _GEMINI_COOLDOWN_MODELO[mod] = time.time() + 300
                        print(f"   ⏭️ Modelo {mod} saturado en Google; pausado 5 min para el resto de agentes.")
                        break
                elif any(c in err for c in ("403", "API_KEY_INVALID")):
                    for m_all in MODELOS_GEMINI:
                        _GEMINI_AGOTADOS.add((idx_k, m_all))

    cascada = []
    if GROQ_API_KEY:
        cascada.append(("Groq", "https://api.groq.com/openai/v1/chat/completions", GROQ_API_KEY, MODELOS_GROQ))
    if SAMBANOVA_API_KEY:
        cascada.append(("SambaNova", "https://api.sambanova.ai/v1/chat/completions", SAMBANOVA_API_KEY, ["gpt-oss-120b", "gemma-4-31B-it"]))
    if MISTRAL_API_KEY:
        cascada.append(("Mistral", "https://api.mistral.ai/v1/chat/completions", MISTRAL_API_KEY, ["mistral-small-latest", "mistral-medium-latest"]))
    if NVIDIA_API_KEY:
        cascada.append(("NVIDIA", "https://integrate.api.nvidia.com/v1/chat/completions", NVIDIA_API_KEY, ["mistralai/mistral-large-2-instruct", "google/gemma-4-31b-it"]))
    if COHERE_API_KEY:
        cascada.append(("Cohere", "https://api.cohere.ai/compatibility/v1/chat/completions", COHERE_API_KEY, ["command-a-03-2025"]))
    if CF_ACCOUNT_ID and CF_API_TOKEN:
        cascada.append(("Cloudflare", f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/v1/chat/completions", CF_API_TOKEN, ["@cf/openai/gpt-oss-120b", "@cf/google/gemma-4-26b-a4b-it"]))
    if OPENROUTER_API_KEY:
        cascada.append(("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", OPENROUTER_API_KEY, MODELOS_OPENROUTER))

    for prov, url, tok, mods in cascada:
        res, motor = _llamar_openai_auditor(prov, url, tok, mods, prompt, esperar_json)
        if res:
            print(f"   ✓ [{etiqueta_agente}] Respaldo exitoso por {motor}")
            return res

    print(f"   ⚠️ [{etiqueta_agente}] Ningún proveedor IA respondió; activando respaldo determinista.")
    return None


def obtener_colaboradores_reales_meta(media_id: str) -> list[dict]:
    res = meta_get(f"{media_id}/collaborators")
    if "error" in res:
        return []
    return [
        {"username": str(c.get("username") or "").strip(), "status": str(c.get("invite_status") or "").strip()}
        for c in (res.get("data") or [])
        if c.get("username")
    ]


def extraer_insights_post(media_id: str, media_product_type: str, aviso_error_insights: list):
    res = meta_get(f"{media_id}/insights", {"metric": "views,reach,saved,shares,likes,comments,total_interactions"})
    if "error" in res:
        msg = res["error"].get("message", "")
        if not aviso_error_insights:
            aviso_error_insights.append(msg)
        res = meta_get(f"{media_id}/insights", {"metric": "reach,saved,shares,total_interactions"})

    datos = {}
    for item in res.get("data", []):
        name, vals = item.get("name"), item.get("values") or []
        if name and vals:
            datos[name] = vals[0].get("value", 0)

    try:
        r_rep = meta_get(f"{media_id}/insights", {"metric": "reposts"})
        for item in r_rep.get("data", []):
            vals = item.get("values") or []
            if item.get("name") == "reposts" and vals:
                datos["reposts"] = vals[0].get("value", 0)
    except Exception:
        pass

    if media_product_type == "REELS":
        res_r = meta_get(f"{media_id}/insights", {"metric": "ig_reels_avg_watch_time,reels_skip_rate"})
        for item in res_r.get("data", []):
            name, vals = item.get("name"), item.get("values") or []
            if name and vals:
                datos[name] = vals[0].get("value", 0)
    return datos


def extraer_metricas_cuenta_28d():
    ahora = int(time.time())
    hace_28d = ahora - (28 * 86400)
    resumen = {
        "alcance_28d": 0, "views_28d": 0, "cuentas_interactuaron_28d": 0,
        "profile_links_taps_28d": 0, "reposts_28d": 0,
        "altas_seguidores_28d": 0, "bajas_seguidores_28d": 0, "neto_seguidores_28d": 0,
        "mejores_horas_seguidores": [], "views_seguidores": 0, "views_no_seguidores": 0,
        "no_seguidores_pct": 0.0, "reach_seguidores": 0, "reach_no_seguidores": 0,
        "reach_no_seg_pct": 0.0, "views_por_formato": {}, "top_ciudades": [], "top_edades": [],
    }

    r_reach = meta_get(f"{META_IG_ID}/insights", {"metric": "reach", "period": "day", "since": hace_28d, "until": ahora})
    for item in r_reach.get("data", []):
        if item.get("name") == "reach":
            resumen["alcance_28d"] = sum(v.get("value", 0) for v in item.get("values", []))

    r_tot = meta_get(f"{META_IG_ID}/insights", {"metric": "views,accounts_engaged", "metric_type": "total_value", "period": "day", "since": hace_28d, "until": ahora})
    for item in r_tot.get("data", []):
        n, tv = item.get("name"), (item.get("total_value") or {}).get("value", 0)
        if n == "views":
            resumen["views_28d"] = tv
        elif n == "accounts_engaged":
            resumen["cuentas_interactuaron_28d"] = tv

    for m_name, dest_key in (("profile_links_taps", "profile_links_taps_28d"), ("reposts", "reposts_28d")):
        try:
            rm = meta_get(f"{META_IG_ID}/insights", {"metric": m_name, "metric_type": "total_value", "period": "day", "since": hace_28d, "until": ahora})
            for item in rm.get("data", []):
                if item.get("name") == m_name:
                    resumen[dest_key] = int((item.get("total_value") or {}).get("value", 0) or 0)
        except Exception:
            pass

    try:
        r_fu = meta_get(f"{META_IG_ID}/insights", {"metric": "follows_and_unfollows", "metric_type": "total_value", "breakdown": "follow_type", "period": "day", "since": hace_28d, "until": ahora})
        for item in r_fu.get("data", []):
            tv_obj = item.get("total_value") or {}
            for bd in tv_obj.get("breakdowns", []):
                for res in bd.get("results", []):
                    dims = [str(d).upper() for d in (res.get("dimension_values") or [])]
                    val = int(res.get("value") or 0)
                    if "NON_FOLLOWER" in dims:
                        resumen["bajas_seguidores_28d"] += val
                    elif "FOLLOWER" in dims:
                        resumen["altas_seguidores_28d"] += val
            if not tv_obj.get("breakdowns") and tv_obj.get("value") is not None:
                resumen["neto_seguidores_28d"] = int(tv_obj.get("value") or 0)
        if resumen["altas_seguidores_28d"] or resumen["bajas_seguidores_28d"]:
            resumen["neto_seguidores_28d"] = resumen["altas_seguidores_28d"] - resumen["bajas_seguidores_28d"]
    except Exception:
        pass

    for met_ft, k_seg, k_noseg, k_pct in (("views", "views_seguidores", "views_no_seguidores", "no_seguidores_pct"), ("reach", "reach_seguidores", "reach_no_seguidores", "reach_no_seg_pct")):
        try:
            r_ft = meta_get(f"{META_IG_ID}/insights", {"metric": met_ft, "metric_type": "total_value", "breakdown": "follow_type", "period": "day", "since": hace_28d, "until": ahora})
            for item in r_ft.get("data", []):
                for bd in (item.get("total_value") or {}).get("breakdowns", []):
                    for res in bd.get("results", []):
                        dims = [str(d).upper() for d in (res.get("dimension_values") or [])]
                        val = int(res.get("value") or 0)
                        if "NON_FOLLOWER" in dims:
                            resumen[k_noseg] += val
                        elif "FOLLOWER" in dims:
                            resumen[k_seg] += val
            tot_ft = resumen[k_seg] + resumen[k_noseg]
            if tot_ft > 0:
                resumen[k_pct] = round((resumen[k_noseg] / tot_ft) * 100, 1)
        except Exception:
            pass

    try:
        r_fmt = meta_get(f"{META_IG_ID}/insights", {"metric": "views", "metric_type": "total_value", "breakdown": "media_product_type", "period": "day", "since": hace_28d, "until": ahora})
        for item in r_fmt.get("data", []):
            for bd in (item.get("total_value") or {}).get("breakdowns", []):
                for res in bd.get("results", []):
                    dims = res.get("dimension_values") or []
                    if dims:
                        resumen["views_por_formato"][str(dims[0])] = int(res.get("value") or 0)
    except Exception:
        pass

    for bd_dim, dest_list in (("city", "top_ciudades"), ("age", "top_edades")):
        try:
            r_dem = meta_get(f"{META_IG_ID}/insights", {"metric": "follower_demographics", "period": "lifetime", "metric_type": "total_value", "timeframe": "this_month", "breakdown": bd_dim})
            pares = []
            for item in r_dem.get("data", []):
                for bd in (item.get("total_value") or {}).get("breakdowns", []):
                    for res in bd.get("results", []):
                        dims, val = res.get("dimension_values") or [], int(res.get("value") or 0)
                        if dims and val > 0:
                            pares.append((str(dims[0]), val))
            pares.sort(key=lambda x: x[1], reverse=True)
            tot_d = sum(v for _, v in pares) or 1
            resumen[dest_list] = [f"{k} ({round(v * 100 / tot_d, 1)}%)" for k, v in pares[:5]]
        except Exception:
            pass

    r_on = meta_get(f"{META_IG_ID}/insights", {"metric": "online_followers", "period": "lifetime"})
    offset_es = int(datetime.now(TZ_ES).utcoffset().total_seconds() // 3600) if datetime.now(TZ_ES).utcoffset() else 1
    horas_acum_es = {}
    for item in r_on.get("data", []):
        vals = item.get("values") or []
        if vals and isinstance(vals[-1].get("value"), dict):
            base_utc_shift = 8 if "T08:" in str(vals[-1].get("end_time") or "") else 7
            for h_str, cant in vals[-1]["value"].items():
                if str(h_str).isdigit():
                    h_es = (int(h_str) + base_utc_shift + offset_es) % 24
                    if 9 <= h_es <= 23:
                        horas_acum_es[h_es] = horas_acum_es.get(h_es, 0) + int(cant or 0)
    if horas_acum_es:
        resumen["mejores_horas_seguidores"] = [f"{h:02d}:00h" for h, _ in sorted(horas_acum_es.items(), key=lambda x: x[1], reverse=True)[:5]]
    return resumen


def _norm_cap_cruce(txt: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\sáéíóúüñ]", "", (txt or "").lower())).strip()[:50]


def construir_cruce_sheets_y_dms() -> tuple[dict, dict, dict]:
    mapa_modos_vid = {}
    try:
        for rc in sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Cola_Reels'!A2:N").execute().get("values", []):
            for vid in re.findall(r"[-\w]{25,}", str(rc[13] if len(rc) > 13 else "")):
                mapa_modos_vid[vid] = str(rc[1] or "CARRUSEL").upper()
    except Exception:
        pass

    dms_por_post = {}
    try:
        for rd in sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Historial_DM_Archivo'!A2:B").execute().get("values", []):
            if len(rd) >= 2 and rd[1]:
                pid = str(rd[1]).strip()
                dms_por_post[pid] = dms_por_post.get(pid, 0) + 1
    except Exception:
        pass

    meta_por_post, meta_por_cap = {}, {}
    try:
        for rp in sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Programadas_IG'!A2:K").execute().get("values", []):
            est = str(rp[8] if len(rp) > 8 else "").upper()
            if est not in ("PUBLICADO", "PUBLICADO_DIRECTO", "PROGRAMADO"):
                continue
            cof = re.sub(r"^(🎬 REEL|🧪 REEL TRIAL|🎭 MIXTO|📱 STORY)\s*:\s*", "", str(rp[1] if len(rp) > 1 else ""), flags=re.I).strip()
            raw_g = str(rp[6] if len(rp) > 6 else "")
            subfmt = "CARRUSEL"
            if '"REEL"' in raw_g:
                vids = re.findall(r"[-\w]{25,}", raw_g)
                subfmt = next((f"REEL_{mapa_modos_vid[v]}" for v in vids if v in mapa_modos_vid), "REEL_ANIMADO")
            elif '"VIDEO"' in raw_g:
                subfmt = "MIXTO"
            coll = str(rp[10] if len(rp) > 10 else "").strip()
            info_obj = {"cofradia": cof, "subformato": subfmt, "tiene_collab": bool(coll), "colaboradores": coll}

            pid = re.sub(r"^ID:\s*", "", str(rp[9] if len(rp) > 9 else ""), flags=re.I).strip()
            if pid and pid.isdigit():
                meta_por_post[pid] = info_obj
            cap_k = _norm_cap_cruce(str(rp[7] if len(rp) > 7 else ""))
            if len(cap_k) >= 18:
                meta_por_cap[cap_k] = info_obj
    except Exception:
        pass
    return meta_por_post, meta_por_cap, dms_por_post


def registrar_y_leer_tendencia_7d(hoy_solo_fecha: str, seguidores: int, cuenta_28d: dict, prom_tasa_guard: float, prom_tasa_vir: float) -> str:
    asegurar_pestana(PESTANA_HIST_AUD)
    try:
        rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_AUD}'!A1:K").execute().get("values", [])
    except Exception:
        rows = []
    cab = ["Fecha", "Seguidores", "Altas_28d", "Bajas_28d", "Alcance_28d", "Views_28d", "Reach_NoSeg_%", "Guardados_%", "Viralidad_%", "Reposts_28d", "Toques_Perfil_28d"]
    if not rows:
        sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_AUD}'!A1:K1", valueInputOption="USER_ENTERED", body={"values": [cab]}).execute()
        rows = [cab]

    fila_hoy = [hoy_solo_fecha, seguidores, cuenta_28d["altas_seguidores_28d"], cuenta_28d["bajas_seguidores_28d"], cuenta_28d["alcance_28d"], cuenta_28d["views_28d"], cuenta_28d["reach_no_seg_pct"], prom_tasa_guard, prom_tasa_vir, cuenta_28d["reposts_28d"], cuenta_28d["profile_links_taps_28d"]]
    idx_hoy = next((i + 1 for i, r in enumerate(rows) if i >= 1 and r and str(r[0]).strip() == hoy_solo_fecha), None)
    if idx_hoy:
        sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_AUD}'!A{idx_hoy}:K{idx_hoy}", valueInputOption="USER_ENTERED", body={"values": [fila_hoy]}).execute()
    else:
        sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_AUD}'!A:K", valueInputOption="USER_ENTERED", body={"values": [fila_hoy]}).execute()

    prevs = [r for r in rows[1:] if r and str(r[0]).strip() != hoy_solo_fecha]
    if not prevs:
        return "Primer registro histórico guardado hoy (mañana empezará la comparativa de tendencia)."
    ref = prevs[-7] if len(prevs) >= 7 else prevs[0]
    try:
        d_seg = seguidores - int(float(str(ref[1] or 0).replace(",", ".")))
        d_alc = cuenta_28d["alcance_28d"] - int(float(str(ref[4] or 0).replace(",", ".")))
        d_vw = cuenta_28d["views_28d"] - int(float(str(ref[5] or 0).replace(",", ".")))
        return f"Vs {ref[0]}: Seguidores {d_seg:+d} | Alcance 28d {d_alc:+d} | Views 28d {d_vw:+d}"
    except Exception:
        return f"Comparando con {ref[0]}"


def extraer_y_guardar_stories_vivas() -> list[dict]:
    asegurar_pestana(PESTANA_HIST_STORIES)
    stories_raw = meta_get(f"{META_IG_ID}/stories", {"fields": "id,caption,timestamp,media_type"}).get("data", [])
    if not stories_raw:
        return []
    try:
        rows_h = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!A1:H").execute().get("values", [])
    except Exception:
        rows_h = []
    if not rows_h:
        sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!A1:H1", valueInputOption="USER_ENTERED", body={"values": [["ID_Post", "Fecha_Programada", "Titulo", "Estrategia", "Views_Story", "Reach_Story", "Shares_Story", "ID_Story_Meta"]]}).execute()
        rows_h = [[]]
    capturadas = []
    for st in stories_raw:
        sid = str(st.get("id") or "")
        if not sid:
            continue
        r_ins = meta_get(f"{sid}/insights", {"metric": "views,reach,shares"})
        if "error" in r_ins:
            continue
        vals_st = {it.get("name"): (it.get("values") or [{}])[0].get("value", 0) for it in r_ins.get("data", []) if it.get("name")}
        vw, rc, sh = vals_st.get("views", 0), vals_st.get("reach", 0), vals_st.get("shares", 0)
        try:
            f_es = datetime.strptime(st.get("timestamp", ""), "%Y-%m-%dT%H:%M:%S%z").astimezone(TZ_ES).strftime("%d/%m/%Y %H:%M")
        except Exception:
            f_es = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")
        fila_upd = next((idx for idx, r in enumerate(rows_h[1:], start=2) if (len(r) > 7 and str(r[7]) == sid) or (len(r) > 1 and f_es[:10] in str(r[1]) and not (len(r) > 7 and str(r[7]).strip()))), None)
        if fila_upd:
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!E{fila_upd}:H{fila_upd}", valueInputOption="USER_ENTERED", body={"values": [[vw, rc, sh, sid]]}).execute()
        else:
            sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!A:H", valueInputOption="USER_ENTERED", body={"values": [["STORY_IG", f_es, "Story activa", "Captura 24h", vw, rc, sh, sid]]}).execute()
        capturadas.append({"id_story": sid, "fecha": f_es, "views": vw, "reach": rc, "shares": sh})
    return capturadas


def actualizar_y_analizar_trial_reels_lab() -> list[dict]:
    try:
        rows = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Trial_Reels_Lab'!A1:M").execute().get("values", [])
    except Exception:
        return []
    if len(rows) <= 1:
        return []
    resultados, aviso = [], []
    for idx, r in enumerate(rows[1:], start=2):
        tid = str(r[0] if len(r) > 0 else "").strip()
        if not tid or not tid.isdigit():
            continue
        ins = extraer_insights_post(tid, "REELS", aviso)
        views, reach = ins.get("views", 0) or 0, ins.get("reach", 0) or 0
        avg_w, skip_r = ins.get("ig_reels_avg_watch_time", ""), ins.get("reels_skip_rate", "")
        saved, shares = ins.get("saved", 0) or 0, ins.get("shares", 0) or 0
        try:
            sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Trial_Reels_Lab'!G{idx}:L{idx}", valueInputOption="USER_ENTERED", body={"values": [[views, reach, avg_w, skip_r, saved, shares]]}).execute()
        except Exception:
            pass
        resultados.append({"cofradia": r[2] if len(r) > 2 else "", "gancho": r[4] if len(r) > 4 else "", "views": views, "reach": reach, "avg_watch_ms": avg_w, "skip_rate": skip_r, "saved": saved, "shares": shares})
    return resultados


def _auditar_seo_caption(caption: str) -> dict:
    lineas = [l.strip() for l in (caption or "").splitlines() if l.strip()]
    l1 = lineas[0] if lineas else ""
    tags = re.findall(r"#\w+", caption or "")
    cap_low = (caption or "").lower()
    return {"hook_l1_chars": len(l1), "hook_ok": 12 <= len(l1) <= 105, "hashtags_count": len(tags), "hashtags_ok": 3 <= len(tags) <= 5, "tiene_cta": any(k in cap_low for k in ("comparte", "envía", "envia", "dm", "whatsapp", "archivo")), "gancho": " / ".join(lineas[:2])[:140]}


def _normalizar_fecha_dmy(fecha_txt: str) -> str:
    partes = str(fecha_txt or "").strip().split("/")
    return f"{int(partes[0])}/{int(partes[1])}/{int(partes[2])}" if len(partes) == 3 and all(p.isdigit() for p in partes) else str(fecha_txt or "").strip()


def leer_agenda_y_stories_recientes(ahora_es: datetime) -> dict:
    hoy_str, hoy_norm = ahora_es.strftime("%d/%m/%Y"), f"{ahora_es.day}/{ahora_es.month}/{ahora_es.year}"
    posts_hoy, prox_muro, ult_stories = [], [], []
    try:
        for r in sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Programadas_IG'!A2:I").execute().get("values", []):
            if len(r) < 9:
                continue
            est = str(r[8]).strip().upper()
            if est not in ("PROGRAMADO", "REINTENTO_1", "REINTENTO_2", "PUBLICADO", "PUBLICADO_DIRECTO"):
                continue
            fec, cof = str(r[2]).strip(), str(r[1]).strip()
            if _normalizar_fecha_dmy(fec) == hoy_norm or fec == hoy_str:
                posts_hoy.append(f"{cof} ({r[3]} - {est})")
            elif est == "PROGRAMADO":
                prox_muro.append(f"{fec} {cof}")
    except Exception:
        pass
    try:
        for r in sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!A2:G").execute().get("values", [])[-7:]:
            if r:
                met_st = f" [Views:{r[4]} Reach:{r[5]}]" if len(r) > 5 and (r[4] or r[5]) else ""
                ult_stories.append(f"{r[1] if len(r) > 1 else ''}: {r[2] if len(r) > 2 else ''}{met_st}")
    except Exception:
        pass
    return {"hoy_es": f"{DIAS_ES[ahora_es.weekday()]} {hoy_str}", "publicaciones_hoy_muro": posts_hoy, "proximas_programadas": prox_muro[:6], "ultimas_stories": ult_stories}


def _sanear_hora_es_razonable(hora_raw: str, mejores_horas_seg: list, ranking_horas: list) -> str:
    m = re.match(r"(\d{1,2}):(\d{2})", str(hora_raw or "").strip())
    if m and 10 <= int(m.group(1)) <= 22:
        return f"{int(m.group(1)):02d}:{int(m.group(2)):02d}"
    for h_str in (mejores_horas_seg or []):
        m2 = re.match(r"(\d{1,2})", str(h_str))
        if m2 and 10 <= int(m2.group(1)) <= 22:
            return f"{int(m2.group(1)):02d}:30"
    for h_str, cnt, _ in (ranking_horas or []):
        m3 = re.match(r"(\d{1,2})", str(h_str))
        if m3 and 10 <= int(m3.group(1)) <= 22 and cnt >= 2:
            return f"{int(m3.group(1)):02d}:30"
    return "20:30"


def _unir_lista_segura(val, sep: str = ", ") -> str:
    if isinstance(val, (list, tuple, set)):
        return sep.join(str(x).strip() for x in val if x is not None and str(x).strip())
    return str(val or "").strip()


def main():
    global META_GRAPH_VERSION
    print("==================================================")
    print("  AUDITORÍA PROFUNDA IG (4 AGENTES + AUTO-MODELOS)")
    print("==================================================")

    META_GRAPH_VERSION = meta_api.resolver_version_meta(META_IG_ID, META_TOKEN, sheets_svc, SHEET_ID)
    perfil = meta_get(META_IG_ID, {"fields": "id,username,name,biography,followers_count,follows_count,media_count"})
    if "error" in perfil:
        raise RuntimeError(f"Error conectando con Meta: {perfil['error']}")

    username, seguidores, bio = perfil.get("username", ""), perfil.get("followers_count", 0), perfil.get("biography", "")
    print(f"-> Cuenta: @{username} | Seguidores: {seguidores} | Meta API: {META_GRAPH_VERSION}")

    cuenta_28d = extraer_metricas_cuenta_28d()
    stories_vivas = extraer_y_guardar_stories_vivas()
    trial_lab = actualizar_y_analizar_trial_reels_lab()
    meta_por_post, meta_por_cap, dms_por_post = construir_cruce_sheets_y_dms()

    media_resp = meta_get(f"{META_IG_ID}/media", {"fields": "id,caption,media_type,media_product_type,timestamp,like_count,comments_count,permalink", "limit": 50})
    if "error" in media_resp:
        raise RuntimeError(f"Error leyendo publicaciones: {media_resp['error']}")
    posts_raw = media_resp.get("data", [])
    if not posts_raw:
        return

    ahora_es_dt = datetime.now(TZ_ES)
    aviso_error, posts_procesados = [], []
    for p in posts_raw:
        try:
            dt_es = datetime.strptime(p.get("timestamp", ""), "%Y-%m-%dT%H:%M:%S%z").astimezone(TZ_ES)
        except Exception:
            dt_es = ahora_es_dt
        edad_horas = max(0.0, (ahora_es_dt - dt_es).total_seconds() / 3600.0)
        m_type, m_prod = p.get("media_type", ""), p.get("media_product_type", p.get("media_type", ""))
        ins = extraer_insights_post(p["id"], m_prod, aviso_error)
        likes, comments = ins.get("likes", p.get("like_count", 0)) or 0, ins.get("comments", p.get("comments_count", 0)) or 0
        reach, views = ins.get("reach", 0) or 0, ins.get("views", 0) or 0
        saved, shares, reposts = ins.get("saved", 0) or 0, ins.get("shares", 0) or 0, ins.get("reposts", 0) or 0
        total_int = ins.get("total_interactions", likes + comments + saved + shares + reposts) or 0
        seo_diag = _auditar_seo_caption((p.get("caption") or "").strip())
        info_sh = meta_por_post.get(p["id"]) or meta_por_cap.get(_norm_cap_cruce(p.get("caption", ""))) or {}
        collabs_meta = obtener_colaboradores_reales_meta(p["id"]) if m_prod != "STORY" else []
        tiene_collab_aceptado = any(c["status"].lower() == "accepted" for c in collabs_meta)
        posts_procesados.append({
            "id": p["id"], "fecha_es": dt_es.strftime("%d/%m/%Y"), "dia": DIAS_ES[dt_es.weekday()],
            "hora_es": dt_es.strftime("%H:%M"), "hora_int": dt_es.hour, "edad_horas": round(edad_horas, 1),
            "formato": m_prod or m_type, "subformato": info_sh.get("subformato", m_prod or m_type),
            "cofradia": info_sh.get("cofradia", ""),
            "dms_archivo": dms_por_post.get(p["id"], 0),
            "views": views, "reach": reach, "saved": saved, "shares": shares,
            "reposts": reposts, "likes": likes, "comments": comments, "total_interactions": total_int,
            "tasa_guardado": round((saved / reach) * 100, 2) if reach > 0 else 0.0,
            "tasa_viralidad": round((shares / reach) * 100, 2) if reach > 0 else 0.0,
            "tasa_eng": round((total_int / reach) * 100, 2) if reach > 0 else 0.0,
            "avg_watch_ms": ins.get("ig_reels_avg_watch_time", ""), "skip_rate": ins.get("reels_skip_rate", ""),
            "gancho": seo_diag["gancho"], "hook_l1_chars": seo_diag["hook_l1_chars"],
            "hashtags_count": seo_diag["hashtags_count"], "tiene_cta": "SI" if seo_diag["tiene_cta"] else "NO",
            "caption_len": len((p.get("caption") or "").strip()), "url": p.get("permalink", ""),
            "tiene_collab": tiene_collab_aceptado,
            "collabs_meta": ", ".join(f"@{c['username']}({c['status']})" for c in collabs_meta),
        })

    cab_metricas = ["ID_Post", "Fecha_ES", "Dia", "Hora_ES", "Formato", "Views", "Reach", "Saved", "Shares", "Likes", "Comments", "Total_Interacciones", "Tasa_Guardado_%", "Tasa_Compartidos_%", "Engagement_Alcance_%", "Reel_AvgWatch_ms", "Reel_Skip_Rate", "Gancho_Inicio", "Permalink", "Hook_L1_Chars", "Hashtags_Count", "Tiene_CTA_Envio", "Reposts", "Subformato_Real", "DMs_Archivo", "Tiene_Collab"]
    escribir_hoja(PESTANA_METRICAS, [cab_metricas] + [[it["id"], it["fecha_es"], it["dia"], it["hora_es"], it["formato"], it["views"], it["reach"], it["saved"], it["shares"], it["likes"], it["comments"], it["total_interactions"], it["tasa_guardado"], it["tasa_viralidad"], it["tasa_eng"], it["avg_watch_ms"], it["skip_rate"], it["gancho"], it["url"], it["hook_l1_chars"], it["hashtags_count"], it["tiene_cta"], it["reposts"], it["subformato"], it["dms_archivo"], "SI" if it["tiene_collab"] else "NO"] for it in posts_procesados])

    posts_maduros = [p for p in posts_procesados if p["edad_horas"] >= 30.0] or posts_procesados
    n = len(posts_maduros)
    posts_con_reach = [p for p in posts_maduros if p["reach"] > 0]
    prom_reach = round(sum(p["reach"] for p in posts_maduros) / n, 1)
    prom_views = round(sum(p["views"] for p in posts_maduros) / n, 1)
    prom_saved = round(sum(p["saved"] for p in posts_maduros) / n, 1)
    prom_shares = round(sum(p["shares"] for p in posts_maduros) / n, 1)
    prom_tasa_guard = round(sum(p["tasa_guardado"] for p in posts_con_reach) / len(posts_con_reach), 2) if posts_con_reach else 0.0
    prom_tasa_vir = round(sum(p["tasa_viralidad"] for p in posts_con_reach) / len(posts_con_reach), 2) if posts_con_reach else 0.0

    scores_tot = [p["reach"] + (p["saved"] * 12) + ((p["shares"] + p["reposts"]) * 22) + (p["comments"] * 8) + (p["dms_archivo"] * 25) for p in posts_maduros]
    media_global = (sum(scores_tot) / len(scores_tot)) if scores_tot else 100.0
    por_dia, por_hora, por_formato, por_subfmt, por_cof = {}, {}, {}, {}, {}
    reach_collab, reach_no_collab = [], []
    for p, sc in zip(posts_maduros, scores_tot):
        por_dia.setdefault(p["dia"], []).append(sc)
        if 10 <= p["hora_int"] <= 22:
            por_hora.setdefault(f"{p['hora_int']:02d}:00h", []).append(sc)
        por_formato.setdefault(p["formato"], []).append(sc)
        por_subfmt.setdefault(p["subformato"], []).append(sc)
        if p["cofradia"]:
            por_cof.setdefault(p["cofradia"], []).append(sc)
        (reach_collab if p["tiene_collab"] else reach_no_collab).append(p["reach"])

    def _bayes(vals: list, c_peso: int = 5) -> int:
        return round((sum(vals) + c_peso * media_global) / (len(vals) + c_peso))

    ranking_dias = sorted([(d, len(v), _bayes(v, 5)) for d, v in por_dia.items()], key=lambda x: x[2], reverse=True)
    ranking_horas = sorted([(h, len(v), _bayes(v, 5)) for h, v in por_hora.items()], key=lambda x: x[2], reverse=True)
    ranking_formatos = sorted([(f, len(v), _bayes(v, 4)) for f, v in por_formato.items()], key=lambda x: x[2], reverse=True)
    ranking_subformatos = sorted([(sf, len(v), _bayes(v, 3)) for sf, v in por_subfmt.items()], key=lambda x: x[2], reverse=True)
    ranking_cofradias = sorted([(cf, len(v), _bayes(v, 2)) for cf, v in por_cof.items()], key=lambda x: x[2], reverse=True)[:8]

    avg_c = round(sum(reach_collab) / len(reach_collab), 1) if reach_collab else 0
    avg_nc = round(sum(reach_no_collab) / len(reach_no_collab), 1) if reach_no_collab else 0
    efecto_collab = f"Con Collab ({len(reach_collab)} posts): {avg_c} reach vs Sin Collab ({len(reach_no_collab)}): {avg_nc} reach" + (f" (x{round(avg_c / avg_nc, 2)})" if (avg_c and avg_nc) else "")

    top_dms = sorted([p for p in posts_procesados if p["dms_archivo"] > 0], key=lambda x: x["dms_archivo"], reverse=True)[:4]
    top_dms_str = ", ".join(f"{p['cofradia'] or p['gancho'][:28]} ({p['dms_archivo']} DMs)" for p in top_dms) or "Acumulando registros en Historial_DM_Archivo"

    hoy_solo_fecha = ahora_es_dt.strftime("%d/%m/%Y")
    tendencia_7d = registrar_y_leer_tendencia_7d(hoy_solo_fecha, seguidores, cuenta_28d, prom_tasa_guard, prom_tasa_vir)
    subformato_lider = ranking_subformatos[0][0] if ranking_subformatos else (ranking_formatos[0][0] if ranking_formatos else "-")
    formato_top_no_seg = max(cuenta_28d["views_por_formato"].items(), key=lambda x: x[1])[0] if cuenta_28d["views_por_formato"] else subformato_lider

    ordenados_valor = sorted(posts_maduros, key=lambda p: (p["saved"] * 12 + (p["shares"] + p["reposts"]) * 22 + p["reach"] * 0.25 + p["comments"] * 8 + p["dms_archivo"] * 25), reverse=True)
    top_5, bottom_5 = ordenados_valor[:5], (ordenados_valor[-5:] if len(ordenados_valor) >= 10 else ordenados_valor[-3:])
    comp_subfmt = {}
    for p in posts_maduros:
        sf = p["subformato"]
        comp_subfmt.setdefault(sf, {"n": 0, "views": 0, "saved": 0, "shares": 0, "dms": 0, "watch_s": [], "skip": []})
        c = comp_subfmt[sf]
        c["n"] += 1
        c["views"] += p["views"]
        c["saved"] += p["saved"]
        c["shares"] += p["shares"]
        c["dms"] += p["dms_archivo"]
        if str(p["avg_watch_ms"]).isdigit():
            c["watch_s"].append(int(p["avg_watch_ms"]) / 1000.0)
        try:
            if p["skip_rate"] != "":
                c["skip"].append(float(p["skip_rate"]))
        except Exception:
            pass
    comparativa_tipos_reel = {
        sf: {
            "posts": c["n"],
            "media_views": round(c["views"] / c["n"]),
            "media_guardados": round(c["saved"] / c["n"], 1),
            "media_compartidos": round(c["shares"] / c["n"], 1),
            "dms_archivo": c["dms"],
            "retencion_media_seg": round(sum(c["watch_s"]) / len(c["watch_s"]), 1) if c["watch_s"] else "-",
            "skip_rate_3s_pct": round(sum(c["skip"]) / len(c["skip"]), 1) if c["skip"] else "-",
        }
        for sf, c in comp_subfmt.items()
    }

    resumen_datos = {
        "cuenta": f"@{username}", "seguidores": seguidores, "biografia": bio, "tendencia_7d": tendencia_7d,
        "ultimos_28_dias": cuenta_28d, "efecto_colaboradores": efecto_collab, "top_dms_archivo": top_dms,
        "stories_vivas_24h": stories_vivas, "trial_reels_lab": trial_lab,
        "promedios_por_post": {"views": prom_views, "reach": prom_reach, "saved": prom_saved, "shares": prom_shares, "tasa_guardados_pct": prom_tasa_guard, "tasa_compartidos_pct": prom_tasa_vir},
        "ranking_dias_bayesiano_es": ranking_dias, "ranking_horas_diurnas_es": ranking_horas,
        "ranking_subformatos_reales": ranking_subformatos, "ranking_cofradias": ranking_cofradias,
        "top_5_posts": top_5, "bottom_posts": bottom_5,
        "comparativa_exacta_tipos_reel": comparativa_tipos_reel,
    }
    resumen_json = json.dumps(resumen_datos, ensure_ascii=False)

    print("-> Consultando Agente 1 (Algoritmo, Subformatos Reales y Horarios España)...")
    inf_algoritmo = llamar_ia_texto(
        f"""Eres Analista Senior del Algoritmo de Instagram 2026 (@{username}, audiencia en España).
REGLAS: 1) Los mejores días se basan en 'ranking_dias_bayesiano_es'. 2) La mejor hora va entre 11:00 y 22:00 España. 3) Compara tus subformatos reales ('CINE_HUERTA', 'MIXTO', 'DOCUMENTAL_TV', 'PERIODICO', 'CARRUSEL') y cofradías top.
Datos: {resumen_json}
SOLO JSON: {{"nota_salud_cuenta":8,"cuello_botella":"...","mejores_dias":["..."],"mejor_hora_es":"HH:MM","analisis_formatos":"...","metricas_clave":"..."}}""",
        esperar_json=True, etiqueta_agente="Agente 1",
    ) or {"nota_salud_cuenta": 7, "cuello_botella": f"Reach no seguidores {cuenta_28d['reach_no_seg_pct']}%, saldo +{cuenta_28d['altas_seguidores_28d']}/-{cuenta_28d['bajas_seguidores_28d']}.", "mejores_dias": [d[0] for d in ranking_dias[:4]], "mejor_hora_es": _sanear_hora_es_razonable("", cuenta_28d["mejores_horas_seguidores"], ranking_horas), "analisis_formatos": f"Subformato líder: {subformato_lider}.", "metricas_clave": f"Guardados {prom_tasa_guard}%, compartidos {prom_tasa_vir}%."}

    hora_final_es = _sanear_hora_es_razonable(inf_algoritmo.get("mejor_hora_es", ""), cuenta_28d["mejores_horas_seguidores"], ranking_horas)
    dias_finales = inf_algoritmo.get("mejores_dias") or [d[0] for d in ranking_dias[:4]]

    print("-> Consultando Agente 2 (Editor SEO, Retención Reels y Ganchos <100 car.)...")
    inf_copy = llamar_ia_texto(
        f"""Eres Editor Jefe de Social SEO y Retención para @lascorrelativasmurcianas (ciudades={cuenta_28d['top_ciudades']}, edades={cuenta_28d['top_edades']}).
Analiza 'top_5', 'bottom', 'top_dms_archivo' y 'skip_rate'/'avg_watch_ms' de Reels:
{json.dumps({"top_5": top_5, "bottom": bottom_5, "top_dms": top_dms, "trial_lab": trial_lab}, ensure_ascii=False)}
SOLO JSON: {{"por_que_funcionan_los_top":"...","por_que_fallan_los_peores":"...","palabras_clave_seo":["Semana Santa de Murcia","Salzillo Murcia","hemeroteca histórica de Murcia","cofradías Murcia capital","archivo histórico Murcia"],"5_ganchos_recomendados":["..."]}}""",
        esperar_json=True, etiqueta_agente="Agente 2",
    ) or {"por_que_funcionan_los_top": "Año exacto, cofradía de Murcia y llamada a ARCHIVO.", "por_que_fallan_los_peores": "Ganchos iniciales lentos.", "palabras_clave_seo": ["Semana Santa de Murcia", "Salzillo Murcia", "hemeroteca histórica de Murcia", "cofradías Murcia capital", "archivo histórico Murcia"], "5_ganchos_recomendados": [p["gancho"][:95] for p in top_5 if p.get("gancho")][:5]}

    agenda_ctx = leer_agenda_y_stories_recientes(ahora_es_dt)
    ayer_es_str = (ahora_es_dt - timedelta(days=1)).strftime("%d/%m/%Y")
    hubo_story_ayer = any(ayer_es_str in str(s) for s in agenda_ctx["ultimas_stories"])

    print("-> Consultando Agente 3 (Estratega, Tendencia 7d y Stories)...")
    inf_estratega = llamar_ia_texto(
        f"""Eres Estratega Jefe de Crecimiento Orgánico para @lascorrelativasmurcianas.
Tendencia 7d: {tendencia_7d}. Efecto Colaboradores: {efecto_collab}.
REGLA DE STORIES: Si en 'ultimas_stories' ya hubo una Story AYER ({ayer_es_str}), marca "publicar_story_hoy": false para no publicar Stories dos días seguidos. Si ayer NO hubo Story, sí puedes marcar true incluso aunque hoy haya publicación en 'publicaciones_hoy_muro' si conviene reforzar el alcance.
Decide Story HOY ({agenda_ctx['hoy_es']}) y qué mejoras quedan auto-implantadas:
{json.dumps({"algoritmo": inf_algoritmo, "copy": inf_copy, "stories_vivas": stories_vivas, "agenda": agenda_ctx, "trial_lab": trial_lab}, ensure_ascii=False)}
SOLO JSON: {{"resumen_ejecutivo":"...","que_potenciar":["..."],"que_corregir":["..."],"plan_semanal":"...","publicar_story_hoy":true,"motivo_story_hoy":"...","frecuencia_stories_recomendada":"...","aprendizajes_trial_reels":"...","mejoras_auto_implantadas":"...","cambios_sugeridos_editor":"..."}}""",
        esperar_json=True, etiqueta_agente="Agente 3",
    ) or {"resumen_ejecutivo": f"Priorizar {subformato_lider} en {_unir_lista_segura(dias_finales[:3] if isinstance(dias_finales, list) else dias_finales)} a las {hora_final_es}.", "que_potenciar": ["Colaboraciones con cofradías", "Ganchos <100 car."], "que_corregir": ["Reducir textos largos en L1"], "plan_semanal": f"Alternar {subformato_lider} y MIXTO.", "publicar_story_hoy": (not hubo_story_ayer), "motivo_story_hoy": "No hubo Story ayer." if not hubo_story_ayer else "Descanso tras Story de ayer.", "frecuencia_stories_recomendada": "3-4 Stories/semana", "aprendizajes_trial_reels": "Pendiente de Trial Lab.", "mejoras_auto_implantadas": f"Horario {hora_final_es} y días {_unir_lista_segura(dias_finales[:3] if isinstance(dias_finales, list) else dias_finales)}.", "cambios_sugeridos_editor": "Seguir usando portadas de Reel."}

    print("-> Consultando Agente 4 (Comisario de Conversión, Bio y Colaboraciones)...")
    inf_conversion = llamar_ia_texto(
        f"""Eres Especialista en Conversión de Visitantes a Seguidores en Instagram 2026 para @lascorrelativasmurcianas.
Bio actual: '{bio}' | Seguidores: {seguidores} | Altas 28d: +{cuenta_28d['altas_seguidores_28d']} / Bajas 28d: -{cuenta_28d['bajas_seguidores_28d']} | Toques enlace: {cuenta_28d['profile_links_taps_28d']} | Efecto colaboradores: {efecto_collab} | Top DMs ARCHIVO: {top_dms_str}.
Da una recomendación concreta (máx 45 palabras) sobre bio, colaboraciones y temas que generan más seguidores y peticiones de ARCHIVO.
SOLO JSON: {{"diagnostico_conversion":"...","mejora_bio_sugerida":"..."}}""",
        esperar_json=True, etiqueta_agente="Agente 4",
    ) or {"diagnostico_conversion": f"{efecto_collab}. Top temas ARCHIVO: {top_dms_str}.", "mejora_bio_sugerida": "Destacar en línea 1: Archivo histórico inédito de Murcia + Semana Santa (comenta ARCHIVO para recibir los originales)."}

    ahora_es = ahora_es_dt.strftime("%d/%m/%Y %H:%M")
    pub_story_hoy = "SI" if inf_estratega.get("publicar_story_hoy") else "NO"
    kw_seo = _unir_lista_segura(inf_copy.get("palabras_clave_seo", []), ", ") or "Semana Santa de Murcia, hemeroteca histórica Murcia, Salzillo Murcia"
    no_seg_str = f"{cuenta_28d['no_seguidores_pct']}% views ({cuenta_28d['views_no_seguidores']})" if (cuenta_28d["views_no_seguidores"] or cuenta_28d["views_seguidores"]) else "-"
    reach_no_seg_str = f"{cuenta_28d['reach_no_seg_pct']}% cuentas ({cuenta_28d['reach_no_seguidores']})" if (cuenta_28d["reach_no_seg_pct"] or cuenta_28d["reach_seguidores"]) else "-"
    fu_str = f"Altas: +{cuenta_28d['altas_seguidores_28d']} | Bajas: -{cuenta_28d['bajas_seguidores_28d']} (Neto: {cuenta_28d['neto_seguidores_28d']:+d})"
    taps_rep_str = f"{cuenta_28d['profile_links_taps_28d']} toques enlace / {cuenta_28d['reposts_28d']} reposts"

    filas_aud = [
        ["AUDITORÍA ESPECIALIZADA DE INSTAGRAM", f"@{username}", "Actualizado (ES)", ahora_es],
        ["Publicar Story hoy (SI/NO)", pub_story_hoy, "Fecha decisión Story", hoy_solo_fecha],
        ["Motivo decisión Story hoy", inf_estratega.get("motivo_story_hoy", ""), "Frecuencia Stories recomendada", inf_estratega.get("frecuencia_stories_recomendada", "")],
        ["Seguidores", seguidores, "Posts Auditados (>=30h)", f"{n} (de {len(posts_procesados)})"],
        ["Altas / Bajas Seguidores 28d", fu_str, "Toques Enlace / Reposts 28d", taps_rep_str],
        ["Tendencia vs hace 7d", tendencia_7d, "Subformato Líder Real", subformato_lider],
        ["Alcance 28 días", cuenta_28d["alcance_28d"], "Visualizaciones (Views) 28 días", cuenta_28d["views_28d"]],
        ["Alcance Único No Seguidores", reach_no_seg_str, "Cuentas Interactuaron 28d", cuenta_28d["cuentas_interactuaron_28d"]],
        ["Alcance No Seguidores %", no_seg_str, "Formato top No Seguidores", formato_top_no_seg],
        ["Efecto Colaboradores", efecto_collab, "Top DMs ARCHIVO", top_dms_str],
        ["Top Ciudades Seguidores", ", ".join(cuenta_28d["top_ciudades"]) or "Calculando", "Edades Seguidores", ", ".join(cuenta_28d["top_edades"]) or "Calculando"],
        ["Stories Vivas (24h)", ", ".join(f"{s['views']}v/{s['reach']}r" for s in stories_vivas) or "Ninguna activa <24h", "Nota Salud (1-10)", inf_algoritmo.get("nota_salud_cuenta", "-")],
        ["Media Reach / Post", prom_reach, "Media Views / Post", prom_views],
        ["Media Guardados / Post", prom_saved, "Tasa Guardados %", f"{prom_tasa_guard}%"],
        ["Media Compartidos / Post", prom_shares, "Tasa Viralidad %", f"{prom_tasa_vir}%"],
        ["Horas Seguidores Activos", ", ".join(cuenta_28d["mejores_horas_seguidores"]) or "Calculando audiencia ES", "", ""],
        ["", "", "", ""],
        ["AGENTE 1: ALGORITMO, SUBFORMATOS Y HORARIOS", "", "", ""],
        ["Cuello de botella actual", inf_algoritmo.get("cuello_botella", ""), "", ""],
        ["Mejores días reales (ES)", _unir_lista_segura(dias_finales, ", "), "Mejor hora real (ES)", hora_final_es],
        ["Análisis de formatos", inf_algoritmo.get("analisis_formatos", ""), "", ""],
        ["Lectura Guardados y Viralidad", inf_algoritmo.get("metricas_clave", ""), "", ""],
        ["", "", "", ""],
        ["AGENTE 2: EDITOR SEO, GANCHOS Y COPY", "", "", ""],
        ["Palabras clave SEO recomendadas", kw_seo, "", ""],
        ["Qué funciona en tus Top 5", inf_copy.get("por_que_funcionan_los_top", ""), "", ""],
        ["Qué falla en los peores", inf_copy.get("por_que_fallan_los_peores", ""), "", ""],
        ["5 Ganchos listos para usar", _unir_lista_segura(inf_copy.get("5_ganchos_recomendados", []), "\n"), "", ""],
        ["", "", "", ""],
        ["AGENTE 3: ESTRATEGA Y LABORATORIO TRIAL REELS", "", "", ""],
        ["Resumen ejecutivo", inf_estratega.get("resumen_ejecutivo", ""), "", ""],
        ["Qué potenciar ya", _unir_lista_segura(inf_estratega.get("que_potenciar", []), " | "), "", ""],
        ["Qué corregir ya", _unir_lista_segura(inf_estratega.get("que_corregir", []), " | "), "", ""],
        ["Parrilla semanal óptima", inf_estratega.get("plan_semanal", ""), "", ""],
        ["Aprendizajes Trial Reels", inf_estratega.get("aprendizajes_trial_reels", "Sin pruebas aún"), "", ""],
        ["Mejoras Auto-Implantadas", inf_estratega.get("mejoras_auto_implantadas", ""), "", ""],
        ["Cambios Sugeridos al Editor", inf_estratega.get("cambios_sugeridos_editor", ""), "", ""],
        ["", "", "", ""],
        ["AGENTE 4: CONVERSIÓN A SEGUIDORES, BIO Y COLABORACIONES", "", "", ""],
        ["Diagnóstico Conversión", inf_conversion.get("diagnostico_conversion", ""), "", ""],
        ["Sugerencia Bio IG", inf_conversion.get("mejora_bio_sugerida", ""), "", ""],
    ]

    escribir_hoja(PESTANA_AUDITORIA, filas_aud)
    print(f"-> Auditoría 4 Agentes guardada en '{PESTANA_AUDITORIA}' | {fu_str} | Subformato líder: {subformato_lider} | Hora ES: {hora_final_es}")


if __name__ == "__main__":
    main()