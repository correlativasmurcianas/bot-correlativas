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

GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
CF_ACCOUNT_ID = _limpiar_cf_account(os.environ.get("CF_ACCOUNT_ID", "")) or "efd1615872b59df3c81add2512c09392"
CF_API_TOKEN = _limpiar_cf_token(os.environ.get("CF_API_TOKEN", ""))
MISTRAL_API_KEY = os.environ.get("MISTRAL_API_KEY", "").strip()
NVIDIA_API_KEY = os.environ.get("NVIDIA_API_KEY", "").strip()
SAMBANOVA_API_KEY = os.environ.get("SAMBANOVA_API_KEY", "").strip()
COHERE_API_KEY = os.environ.get("COHERE_API_KEY", "").strip()

MODELOS_GEMINI = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
PESTANA_METRICAS = "Metricas_Posts_IG"
PESTANA_AUDITORIA = "Auditoria_IG"
PESTANA_HIST_STORIES = "Historial_Historias_IG"
DIAS_ES = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

_GEMINI_AGOTADOS = set()
_PROVS_AGOTADOS = set()

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

if not META_IG_ID or not META_TOKEN:
    raise RuntimeError("Faltan META_IG_ID o META_ACCESS_TOKEN en GitHub Secrets.")

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
sheets_svc = build("sheets", "v4", credentials=creds)


def meta_get(endpoint: str, params: dict = None):
    url = f"https://graph.facebook.com/v21.0/{endpoint.lstrip('/')}"
    q = dict(params or {})
    q["access_token"] = META_TOKEN
    r = cffi_requests.get(url, params=q, timeout=15)
    try:
        return r.json()
    except Exception:
        return {"error": {"message": f"HTTP {r.status_code}: {r.text[:180]}"}}


def asegurar_pestana(nombre: str):
    meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if nombre not in existentes:
        sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": nombre}}}]},
        ).execute()


def escribir_hoja(nombre_pestana: str, filas: list[list]):
    asegurar_pestana(nombre_pestana)
    sheets_svc.spreadsheets().values().clear(
        spreadsheetId=SHEET_ID, range=f"'{nombre_pestana}'!A:Z"
    ).execute()
    if filas:
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{nombre_pestana}'!A1",
            valueInputOption="USER_ENTERED",
            body={"values": filas},
        ).execute()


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
            else:
                print(f"   [{prov} {mod} HTTP {r.status_code}] {r.text[:100]}")
                if r.status_code in (401, 402, 403, 429):
                    _PROVS_AGOTADOS.add(prov)
                    break
        except Exception as e:
            print(f"   [{prov} {mod} ERR] {str(e)[:100]}")
    return None, ""


def llamar_ia_texto(prompt: str, esperar_json: bool = True, etiqueta_agente: str = "Agente"):
    for mod in MODELOS_GEMINI:
        for idx_k, k in enumerate(GEMINI_KEYS):
            if (idx_k, mod) in _GEMINI_AGOTADOS:
                continue
            try:
                client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=22_000))
                cfg = types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0) if esperar_json else types.GenerateContentConfig(temperature=0.0)
                resp = client.models.generate_content(model=mod, contents=prompt, config=cfg)
                if esperar_json:
                    data = _extraer_json(resp.text)
                    if data:
                        print(f"   ✓ [{etiqueta_agente}] Respondido por Gemini ({mod}, clave {idx_k+1})")
                        return data
                elif resp.text and resp.text.strip():
                    print(f"   ✓ [{etiqueta_agente}] Respondido por Gemini ({mod}, clave {idx_k+1})")
                    return resp.text.strip()
            except Exception as e:
                err = str(e)
                print(f"   [Gemini {mod} clave {idx_k+1}] {err[:105]}")
                if any(c in err for c in ("429", "RESOURCE_EXHAUSTED")):
                    _GEMINI_AGOTADOS.add((idx_k, mod))
                elif any(c in err for c in ("403", "API_KEY_INVALID")):
                    for m_all in MODELOS_GEMINI:
                        _GEMINI_AGOTADOS.add((idx_k, m_all))

    cascada = []
    if GROQ_API_KEY:
        cascada.append(("Groq", "https://api.groq.com/openai/v1/chat/completions", GROQ_API_KEY, ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]))
    if SAMBANOVA_API_KEY:
        cascada.append(("SambaNova", "https://api.sambanova.ai/v1/chat/completions", SAMBANOVA_API_KEY, ["gpt-oss-120b", "gemma-4-31B-it"]))
    if MISTRAL_API_KEY:
        cascada.append(("Mistral", "https://api.mistral.ai/v1/chat/completions", MISTRAL_API_KEY, ["mistral-large-latest", "mistral-small-latest"]))
    if NVIDIA_API_KEY:
        cascada.append(("NVIDIA", "https://integrate.api.nvidia.com/v1/chat/completions", NVIDIA_API_KEY, ["meta/llama-3.3-70b-instruct", "deepseek-ai/deepseek-v4.1-flash"]))
    if COHERE_API_KEY:
        cascada.append(("Cohere", "https://api.cohere.ai/compatibility/v1/chat/completions", COHERE_API_KEY, ["command-a-03-2025"]))
    if CF_ACCOUNT_ID and CF_API_TOKEN:
        cascada.append(("Cloudflare", f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/v1/chat/completions", CF_API_TOKEN, ["@cf/openai/gpt-oss-120b", "@cf/meta/llama-3.3-70b-instruct-fp8-fast"]))
    if OPENROUTER_API_KEY:
        cascada.append(("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", OPENROUTER_API_KEY, ["openrouter/free", "google/gemma-4-31b-it:free"]))

    for prov, url, tok, mods in cascada:
        res, motor = _llamar_openai_auditor(prov, url, tok, mods, prompt, esperar_json)
        if res:
            print(f"   ✓ [{etiqueta_agente}] Respaldo exitoso por {motor}")
            return res

    print(f"   ⚠️ [{etiqueta_agente}] Ningún proveedor IA respondió; activando respaldo determinista.")
    return None


def extraer_insights_post(media_id: str, media_product_type: str, aviso_error_insights: list):
    res = meta_get(f"{media_id}/insights", {"metric": "views,reach,saved,shares,likes,comments,total_interactions"})
    if "error" in res:
        msg = res["error"].get("message", "")
        if not aviso_error_insights:
            aviso_error_insights.append(msg)
            print(f"   [AVISO META INSIGHTS] {msg}")
        res = meta_get(f"{media_id}/insights", {"metric": "reach,saved,shares,total_interactions"})

    datos = {}
    for item in res.get("data", []):
        name = item.get("name")
        vals = item.get("values") or []
        if name and vals:
            datos[name] = vals[0].get("value", 0)

    # Sensor nuevo: Reposts por publicación (2026)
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
            name = item.get("name")
            vals = item.get("values") or []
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
        "reach_no_seg_pct": 0.0, "views_por_formato": {},
        "top_ciudades": [], "top_edades": [],
    }

    r_reach = meta_get(f"{META_IG_ID}/insights", {"metric": "reach", "period": "day", "since": hace_28d, "until": ahora})
    for item in r_reach.get("data", []):
        if item.get("name") == "reach":
            resumen["alcance_28d"] = sum(v.get("value", 0) for v in item.get("values", []))

    r_tot = meta_get(f"{META_IG_ID}/insights", {"metric": "views,accounts_engaged", "metric_type": "total_value", "period": "day", "since": hace_28d, "until": ahora})
    for item in r_tot.get("data", []):
        n = item.get("name")
        tv = (item.get("total_value") or {}).get("value", 0)
        if n == "views": resumen["views_28d"] = tv
        elif n == "accounts_engaged": resumen["cuentas_interactuaron_28d"] = tv

    # Sensor 1: Toques en enlace del perfil + Reposts en 28d (métricas separadas para evitar fallos mixtos)
    for m_name, dest_key in (("profile_links_taps", "profile_links_taps_28d"), ("reposts", "reposts_28d")):
        try:
            rm = meta_get(f"{META_IG_ID}/insights", {"metric": m_name, "metric_type": "total_value", "period": "day", "since": hace_28d, "until": ahora})
            for item in rm.get("data", []):
                if item.get("name") == m_name:
                    resumen[dest_key] = int((item.get("total_value") or {}).get("value", 0) or 0)
        except Exception:
            pass

    # Sensor 2: Altas vs Bajas de seguidores en 28d (follows_and_unfollows)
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

    # Sensor 3: Alcance ÚNICO (reach) por follow_type + Views por follow_type
    for met_ft, k_seg, k_noseg, k_pct in (
        ("views", "views_seguidores", "views_no_seguidores", "no_seguidores_pct"),
        ("reach", "reach_seguidores", "reach_no_seguidores", "reach_no_seg_pct"),
    ):
        try:
            r_ft = meta_get(f"{META_IG_ID}/insights", {"metric": met_ft, "metric_type": "total_value", "breakdown": "follow_type", "period": "day", "since": hace_28d, "until": ahora})
            for item in r_ft.get("data", []):
                for bd in (item.get("total_value") or {}).get("breakdowns", []):
                    for res in bd.get("results", []):
                        dims = [str(d).upper() for d in (res.get("dimension_values") or [])]
                        val = int(res.get("value") or 0)
                        if "NON_FOLLOWER" in dims: resumen[k_noseg] += val
                        elif "FOLLOWER" in dims: resumen[k_seg] += val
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

    # Sensor 4: Demografía real de tus seguidores (ciudades y franjas de edad)
    for bd_dim, dest_list in (("city", "top_ciudades"), ("age", "top_edades")):
        try:
            r_dem = meta_get(f"{META_IG_ID}/insights", {"metric": "follower_demographics", "period": "lifetime", "metric_type": "total_value", "timeframe": "this_month", "breakdown": bd_dim})
            pares = []
            for item in r_dem.get("data", []):
                for bd in (item.get("total_value") or {}).get("breakdowns", []):
                    for res in bd.get("results", []):
                        dims = res.get("dimension_values") or []
                        val = int(res.get("value") or 0)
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
            end_str = str(vals[-1].get("end_time") or "")
            base_utc_shift = 8 if "T08:" in end_str else 7
            for h_str, cant in vals[-1]["value"].items():
                if str(h_str).isdigit():
                    h_es = (int(h_str) + base_utc_shift + offset_es) % 24
                    if 9 <= h_es <= 23:
                        horas_acum_es[h_es] = horas_acum_es.get(h_es, 0) + int(cant or 0)
    if horas_acum_es:
        resumen["mejores_horas_seguidores"] = [f"{h:02d}:00h" for h, _ in sorted(horas_acum_es.items(), key=lambda x: x[1], reverse=True)[:5]]
    return resumen


def extraer_y_guardar_stories_vivas() -> list[dict]:
    """Sensor 5: Captura métricas de Stories activas (<24h) antes de que Meta las elimine y las registra en Historial_Historias_IG."""
    asegurar_pestana(PESTANA_HIST_STORIES)
    st_resp = meta_get(f"{META_IG_ID}/stories", {"fields": "id,caption,timestamp,media_type"})
    stories_raw = st_resp.get("data", [])
    if not stories_raw:
        return []

    try:
        rows_h = sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!A1:H").execute().get("values", [])
    except Exception:
        rows_h = []
    if not rows_h:
        sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!A1:H1", valueInputOption="USER_ENTERED", body={"values": [["ID_Post", "Fecha_Programada", "Titulo", "Estrategia", "Views_Story", "Reach_Story", "Shares_Story", "ID_Story_Meta"]]}).execute()
        rows_h = [[]]
    elif len(rows_h[0]) < 8:
        sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!E1:H1", valueInputOption="USER_ENTERED", body={"values": [["Views_Story", "Reach_Story", "Shares_Story", "ID_Story_Meta"]]}).execute()

    capturadas = []
    for st in stories_raw:
        sid = str(st.get("id") or "")
        if not sid:
            continue
        r_ins = meta_get(f"{sid}/insights", {"metric": "views,reach,shares"})
        if "error" in r_ins:
            continue
        vals_st = {}
        for it in r_ins.get("data", []):
            v = it.get("values") or []
            if it.get("name") and v:
                vals_st[it["name"]] = v[0].get("value", 0)
        vw, rc, sh = vals_st.get("views", 0), vals_st.get("reach", 0), vals_st.get("shares", 0)
        try: f_es = datetime.strptime(st.get("timestamp", ""), "%Y-%m-%dT%H:%M:%S%z").astimezone(TZ_ES).strftime("%d/%m/%Y %H:%M")
        except Exception: f_es = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")

        # Actualizar última fila del mismo día si existe o añadir nueva
        fila_upd = None
        for idx, r in enumerate(rows_h[1:], start=2):
            if (len(r) > 7 and str(r[7]) == sid) or (len(r) > 1 and f_es[:10] in str(r[1]) and not (len(r) > 7 and str(r[7]).strip())):
                fila_upd = idx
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
    tiene_cta = any(k in cap_low for k in ("comparte", "envía", "envia", "dm", "whatsapp", "archivo"))
    return {"hook_l1_chars": len(l1), "hook_ok": 12 <= len(l1) <= 105, "hashtags_count": len(tags), "hashtags_ok": 3 <= len(tags) <= 5, "tiene_cta": tiene_cta, "gancho": " / ".join(lineas[:2])[:140]}


def _normalizar_fecha_dmy(fecha_txt: str) -> str:
    partes = str(fecha_txt or "").strip().split("/")
    if len(partes) == 3 and all(p.isdigit() for p in partes):
        return f"{int(partes[0])}/{int(partes[1])}/{int(partes[2])}"
    return str(fecha_txt or "").strip()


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


def main():
    print("==================================================")
    print("  AUDITORÍA PROFUNDA IG (8 IAs + 6 SENSORES 2026)")
    print("==================================================")

    perfil = meta_get(META_IG_ID, {"fields": "id,username,name,followers_count,follows_count,media_count"})
    if "error" in perfil:
        raise RuntimeError(f"Error conectando con Meta: {perfil['error']}")

    username, seguidores = perfil.get("username", ""), perfil.get("followers_count", 0)
    print(f"-> Cuenta: @{username} | Seguidores: {seguidores}")

    cuenta_28d = extraer_metricas_cuenta_28d()
    stories_vivas = extraer_y_guardar_stories_vivas()
    trial_lab = actualizar_y_analizar_trial_reels_lab()

    media_resp = meta_get(f"{META_IG_ID}/media", {"fields": "id,caption,media_type,media_product_type,timestamp,like_count,comments_count,permalink", "limit": 50})
    if "error" in media_resp:
        raise RuntimeError(f"Error leyendo publicaciones: {media_resp['error']}")
    posts_raw = media_resp.get("data", [])
    if not posts_raw:
        return

    ahora_es_dt = datetime.now(TZ_ES)
    aviso_error, posts_procesados = [], []
    for p in posts_raw:
        try: dt_es = datetime.strptime(p.get("timestamp", ""), "%Y-%m-%dT%H:%M:%S%z").astimezone(TZ_ES)
        except Exception: dt_es = ahora_es_dt
        edad_horas = max(0.0, (ahora_es_dt - dt_es).total_seconds() / 3600.0)
        m_type, m_prod = p.get("media_type", ""), p.get("media_product_type", p.get("media_type", ""))
        ins = extraer_insights_post(p["id"], m_prod, aviso_error)
        likes, comments = ins.get("likes", p.get("like_count", 0)) or 0, ins.get("comments", p.get("comments_count", 0)) or 0
        reach, views = ins.get("reach", 0) or 0, ins.get("views", 0) or 0
        saved, shares, reposts = ins.get("saved", 0) or 0, ins.get("shares", 0) or 0, ins.get("reposts", 0) or 0
        total_int = ins.get("total_interactions", likes + comments + saved + shares + reposts) or 0
        seo_diag = _auditar_seo_caption((p.get("caption") or "").strip())
        posts_procesados.append({
            "id": p["id"], "fecha_es": dt_es.strftime("%d/%m/%Y"), "dia": DIAS_ES[dt_es.weekday()],
            "hora_es": dt_es.strftime("%H:%M"), "hora_int": dt_es.hour, "edad_horas": round(edad_horas, 1),
            "formato": m_prod or m_type, "views": views, "reach": reach, "saved": saved, "shares": shares,
            "reposts": reposts, "likes": likes, "comments": comments, "total_interactions": total_int,
            "tasa_guardado": round((saved / reach) * 100, 2) if reach > 0 else 0.0,
            "tasa_viralidad": round((shares / reach) * 100, 2) if reach > 0 else 0.0,
            "tasa_eng": round((total_int / reach) * 100, 2) if reach > 0 else 0.0,
            "avg_watch_ms": ins.get("ig_reels_avg_watch_time", ""), "skip_rate": ins.get("reels_skip_rate", ""),
            "gancho": seo_diag["gancho"], "hook_l1_chars": seo_diag["hook_l1_chars"],
            "hashtags_count": seo_diag["hashtags_count"], "tiene_cta": "SI" if seo_diag["tiene_cta"] else "NO",
            "caption_len": len((p.get("caption") or "").strip()), "url": p.get("permalink", ""),
        })

    cab_metricas = ["ID_Post", "Fecha_ES", "Dia", "Hora_ES", "Formato", "Views", "Reach", "Saved", "Shares", "Likes", "Comments", "Total_Interacciones", "Tasa_Guardado_%", "Tasa_Compartidos_%", "Engagement_Alcance_%", "Reel_AvgWatch_ms", "Reel_Skip_Rate", "Gancho_Inicio", "Permalink", "Hook_L1_Chars", "Hashtags_Count", "Tiene_CTA_Envio", "Reposts"]
    escribir_hoja(PESTANA_METRICAS, [cab_metricas] + [[it["id"], it["fecha_es"], it["dia"], it["hora_es"], it["formato"], it["views"], it["reach"], it["saved"], it["shares"], it["likes"], it["comments"], it["total_interactions"], it["tasa_guardado"], it["tasa_viralidad"], it["tasa_eng"], it["avg_watch_ms"], it["skip_rate"], it["gancho"], it["url"], it["hook_l1_chars"], it["hashtags_count"], it["tiene_cta"], it["reposts"]] for it in posts_procesados])

    # Sensor 6: Filtro de maduración (>= 30h) para no contaminar promedios/rankings con posts recién publicados
    posts_maduros = [p for p in posts_procesados if p["edad_horas"] >= 30.0] or posts_procesados
    n = len(posts_maduros)
    posts_con_reach = [p for p in posts_maduros if p["reach"] > 0]
    prom_reach = round(sum(p["reach"] for p in posts_maduros) / n, 1)
    prom_views = round(sum(p["views"] for p in posts_maduros) / n, 1)
    prom_saved = round(sum(p["saved"] for p in posts_maduros) / n, 1)
    prom_shares = round(sum(p["shares"] for p in posts_maduros) / n, 1)
    prom_tasa_guard = round(sum(p["tasa_guardado"] for p in posts_con_reach) / len(posts_con_reach), 2) if posts_con_reach else 0.0
    prom_tasa_vir = round(sum(p["tasa_viralidad"] for p in posts_con_reach) / len(posts_con_reach), 2) if posts_con_reach else 0.0

    scores_tot = [p["reach"] + (p["saved"] * 12) + ((p["shares"] + p["reposts"]) * 22) + (p["comments"] * 8) for p in posts_maduros]
    media_global = (sum(scores_tot) / len(scores_tot)) if scores_tot else 100.0
    por_dia, por_hora, por_formato = {}, {}, {}
    for p, sc in zip(posts_maduros, scores_tot):
        por_dia.setdefault(p["dia"], []).append(sc)
        if 10 <= p["hora_int"] <= 22:
            por_hora.setdefault(f"{p['hora_int']:02d}:00h", []).append(sc)
        por_formato.setdefault(p["formato"], []).append(sc)

    def _bayes(vals: list, c_peso: int = 5) -> int:
        return round((sum(vals) + c_peso * media_global) / (len(vals) + c_peso))

    ranking_dias = sorted([(d, len(v), _bayes(v, 5)) for d, v in por_dia.items()], key=lambda x: x[2], reverse=True)
    ranking_horas = sorted([(h, len(v), _bayes(v, 5)) for h, v in por_hora.items()], key=lambda x: x[2], reverse=True)
    ranking_formatos = sorted([(f, len(v), _bayes(v, 4)) for f, v in por_formato.items()], key=lambda x: x[2], reverse=True)

    formato_top_no_seg = max(cuenta_28d["views_por_formato"].items(), key=lambda x: x[1])[0] if cuenta_28d["views_por_formato"] else (ranking_formatos[0][0] if ranking_formatos else "-")
    ordenados_valor = sorted(posts_maduros, key=lambda p: (p["saved"] * 12 + (p["shares"] + p["reposts"]) * 22 + p["reach"] * 0.25 + p["comments"] * 8), reverse=True)
    top_5 = ordenados_valor[:5]
    bottom_5 = ordenados_valor[-5:] if len(ordenados_valor) >= 10 else ordenados_valor[-3:]

    resumen_datos = {
        "cuenta": f"@{username}", "seguidores": seguidores, "posts_maduros_analizados": n,
        "ultimos_28_dias": cuenta_28d, "stories_vivas_24h": stories_vivas, "trial_reels_lab": trial_lab,
        "promedios_por_post": {"views": prom_views, "reach": prom_reach, "saved": prom_saved, "shares": prom_shares, "tasa_guardados_pct": prom_tasa_guard, "tasa_compartidos_pct": prom_tasa_vir},
        "ranking_dias_bayesiano_es": ranking_dias, "ranking_horas_diurnas_es": ranking_horas,
        "ranking_formatos": ranking_formatos, "top_5_posts": top_5, "bottom_posts": bottom_5,
    }
    resumen_json = json.dumps(resumen_datos, ensure_ascii=False)

    print("-> Consultando Agente 1 (Analista de Algoritmo, Demografía y Conversión)...")
    inf_algoritmo = llamar_ia_texto(
        f"""Eres Analista Senior del Algoritmo de Instagram 2026 (@{username}, audiencia en España).
Tienes datos completos de 28 días (incluyendo Altas/Bajas de seguidores, Reach único a No Seguidores, Toques en enlace, Reposts, Demografía por ciudad/edad y posts maduros >=30h).
REGLA DE ESTABILIDAD: Los mejores días deben basarse EXCLUSIVAMENTE en 'ranking_dias_bayesiano_es'. La mejor hora debe estar entre 11:00 y 22:00 España.
Datos:
{resumen_json}

Devuelve SOLO JSON:
{{
  "nota_salud_cuenta": 8,
  "cuello_botella": "Diagnóstico directo integrando % reach no seguidores, altas vs bajas (+{cuenta_28d['altas_seguidores_28d']}/-{cuenta_28d['bajas_seguidores_28d']}) y demografía Murcia",
  "mejores_dias": ["Día 1", "Día 2", "Día 3", "Día 4"],
  "mejor_hora_es": "HH:MM",
  "analisis_formatos": "Comparativa clara entre Reels, Carruseles y Mixtos",
  "metricas_clave": "Lectura de guardados ({prom_tasa_guard}%), compartidos ({prom_tasa_vir}%), reposts y toques perfil"
}}""",
        esperar_json=True, etiqueta_agente="Agente 1",
    ) or {
        "nota_salud_cuenta": 7,
        "cuello_botella": f"Reach único no seguidores {cuenta_28d['reach_no_seg_pct']}%, saldo seguidores 28d: {cuenta_28d['neto_seguidores_28d']}.",
        "mejores_dias": [d[0] for d in ranking_dias[:4]],
        "mejor_hora_es": _sanear_hora_es_razonable("", cuenta_28d["mejores_horas_seguidores"], ranking_horas),
        "analisis_formatos": f"Formato líder en no seguidores: {formato_top_no_seg}.",
        "metricas_clave": f"Guardados {prom_tasa_guard}%, compartidos {prom_tasa_vir}%, reposts {cuenta_28d['reposts_28d']}.",
    }

    hora_final_es = _sanear_hora_es_razonable(inf_algoritmo.get("mejor_hora_es", ""), cuenta_28d["mejores_horas_seguidores"], ranking_horas)
    dias_finales = inf_algoritmo.get("mejores_dias") or [d[0] for d in ranking_dias[:4]]

    print("-> Consultando Agente 2 (Editor SEO, Demografía y Ganchos <100 car.)...")
    inf_copy = llamar_ia_texto(
        f"""Eres Editor Jefe de Social SEO y Retención para @lascorrelativasmurcianas (Murcia capital).
Demografía real seguidores: ciudades={cuenta_28d['top_ciudades']}, edades={cuenta_28d['top_edades']}.
Compara 'top_5' contra 'bottom' y revisa 'trial_reels_lab':
{json.dumps({"top_5": top_5, "bottom": bottom_5, "trial_reels_lab": trial_lab}, ensure_ascii=False)}

Devuelve SOLO JSON:
{{
  "por_que_funcionan_los_top": "Patrón concreto que dispara envíos por DM, guardados y seguimiento",
  "por_que_fallan_los_peores": "Error SEO o de gancho en los posts con menor alcance",
  "palabras_clave_seo": ["Semana Santa de Murcia", "Salzillo Murcia", "hemeroteca histórica de Murcia", "cofradías Murcia capital", "archivo histórico Murcia"],
  "5_ganchos_recomendados": ["Gancho 1", "Gancho 2", "Gancho 3", "Gancho 4", "Gancho 5"]
}}""",
        esperar_json=True, etiqueta_agente="Agente 2",
    ) or {
        "por_que_funcionan_los_top": "Documentos con año exacto, cofradía de Murcia y llamada clara a ARCHIVO.",
        "por_que_fallan_los_peores": "Primeras líneas descriptivas sin gancho de curiosidad <100 caracteres.",
        "palabras_clave_seo": ["Semana Santa de Murcia", "Salzillo Murcia", "hemeroteca histórica de Murcia", "cofradías Murcia capital", "archivo histórico Murcia"],
        "5_ganchos_recomendados": [p["gancho"][:95] for p in top_5 if p.get("gancho")][:5],
    }

    agenda_ctx = leer_agenda_y_stories_recientes(ahora_es_dt)

    print("-> Consultando Agente 3 (Estratega + Stories 24h + Trial Lab)...")
    inf_estratega = llamar_ia_texto(
        f"""Eres Estratega Jefe de Crecimiento Orgánico para @lascorrelativasmurcianas.
Sintetiza todo (incluyendo métricas reales de últimas Stories, Altas/Bajas de seguidores y Trial Reels) y decide:
1) Si HOY ({agenda_ctx['hoy_es']}) conviene publicar Story de rescate.
2) Qué aprendizajes reales salen de 'trial_reels_lab'.
3) Qué mejoras concretas quedan auto-implantadas y qué cambios recomiendas al editor humano.

Datos:
- Algoritmo: {json.dumps(inf_algoritmo, ensure_ascii=False)}
- SEO/Ganchos: {json.dumps(inf_copy, ensure_ascii=False)}
- Trial Reels Lab: {json.dumps(trial_lab, ensure_ascii=False)}
- Stories vivas y recientes: {json.dumps({"vivas": stories_vivas, "agenda": agenda_ctx}, ensure_ascii=False)}

Devuelve SOLO JSON:
{{
  "resumen_ejecutivo": "...",
  "que_potenciar": ["...", "...", "..."],
  "que_corregir": ["...", "..."],
  "plan_semanal": "...",
  "publicar_story_hoy": true,
  "motivo_story_hoy": "...",
  "frecuencia_stories_recomendada": "...",
  "aprendizajes_trial_reels": "...",
  "mejoras_auto_implantadas": "...",
  "cambios_sugeridos_editor": "..."
}}""",
        esperar_json=True, etiqueta_agente="Agente 3",
    ) or {
        "resumen_ejecutivo": f"Priorizar {formato_top_no_seg} con ganchos <100 car. en días {', '.join(dias_finales[:3])} a las {hora_final_es}.",
        "que_potenciar": ["Reels con portada custom", "Ganchos históricos cortos", "CTA a compartir y ARCHIVO"],
        "que_corregir": ["Evitar textos planos sin gancho inicial"],
        "plan_semanal": f"Alternar Reels y Mixtos en {', '.join(dias_finales[:4])} a las {hora_final_es}.",
        "publicar_story_hoy": (len(agenda_ctx["publicaciones_hoy_muro"]) == 0),
        "motivo_story_hoy": "Respaldo matemático: Story en días sin publicación principal en el muro.",
        "frecuencia_stories_recomendada": "3-4 Stories/semana en días sin publicación principal",
        "aprendizajes_trial_reels": "Pendiente de acumular métricas en Trial_Reels_Lab.",
        "mejoras_auto_implantadas": f"Horario España {hora_final_es} y días {', '.join(dias_finales[:3])}.",
        "cambios_sugeridos_editor": "Seguir usando portadas de Reel con año y escudo.",
    }

    ahora_es, hoy_solo_fecha = ahora_es_dt.strftime("%d/%m/%Y %H:%M"), ahora_es_dt.strftime("%d/%m/%Y")
    pub_story_hoy = "SI" if inf_estratega.get("publicar_story_hoy") else "NO"
    kw_seo = ", ".join(inf_copy.get("palabras_clave_seo", [])) or "Semana Santa de Murcia, hemeroteca histórica Murcia, Salzillo Murcia"
    no_seg_str = f"{cuenta_28d['no_seguidores_pct']}% views ({cuenta_28d['views_no_seguidores']})" if (cuenta_28d["views_no_seguidores"] or cuenta_28d["views_seguidores"]) else "-"
    reach_no_seg_str = f"{cuenta_28d['reach_no_seg_pct']}% cuentas ({cuenta_28d['reach_no_seguidores']})" if (cuenta_28d["reach_no_seguidores"] or cuenta_28d["reach_seguidores"]) else "-"
    fu_str = f"+{cuenta_28d['altas_seguidores_28d']} / -{cuenta_28d['bajas_seguidores_28d']} (Neto {cuenta_28d['neto_seguidores_28d']})"
    taps_rep_str = f"{cuenta_28d['profile_links_taps_28d']} toques enlace / {cuenta_28d['reposts_28d']} reposts"
    ciudades_str = ", ".join(cuenta_28d["top_ciudades"]) or "Sin datos suficientes aún"
    edades_str = ", ".join(cuenta_28d["top_edades"]) or "Sin datos suficientes aún"
    st_vivas_str = ", ".join(f"{s['views']}v/{s['reach']}r" for s in stories_vivas) or "Ninguna activa <24h en este momento"

    filas_aud = [
        ["AUDITORÍA ESPECIALIZADA DE INSTAGRAM", f"@{username}", "Actualizado (ES)", ahora_es],
        ["Publicar Story hoy (SI/NO)", pub_story_hoy, "Fecha decisión Story", hoy_solo_fecha],
        ["Motivo decisión Story hoy", inf_estratega.get("motivo_story_hoy", ""), "Frecuencia Stories recomendada", inf_estratega.get("frecuencia_stories_recomendada", "")],
        ["Seguidores", seguidores, "Posts Auditados (>=30h)", f"{n} (de {len(posts_procesados)})"],
        ["Altas / Bajas Seguidores 28d", fu_str, "Toques Enlace / Reposts 28d", taps_rep_str],
        ["Alcance 28 días", cuenta_28d["alcance_28d"], "Visualizaciones (Views) 28 días", cuenta_28d["views_28d"]],
        ["Alcance Único No Seguidores", reach_no_seg_str, "Cuentas Interactuaron 28d", cuenta_28d["cuentas_interactuaron_28d"]],
        ["Alcance No Seguidores %", no_seg_str, "Formato top No Seguidores", formato_top_no_seg],
        ["Top Ciudades Seguidores", ciudades_str, "Edades Seguidores", edades_str],
        ["Stories Vivas (24h)", st_vivas_str, "Nota Salud (1-10)", inf_algoritmo.get("nota_salud_cuenta", "-")],
        ["Media Reach / Post", prom_reach, "Media Views / Post", prom_views],
        ["Media Guardados / Post", prom_saved, "Tasa Guardados %", f"{prom_tasa_guard}%"],
        ["Media Compartidos / Post", prom_shares, "Tasa Viralidad %", f"{prom_tasa_vir}%"],
        ["Horas Seguidores Activos", ", ".join(cuenta_28d["mejores_horas_seguidores"]) or "Calculando audiencia ES", "", ""],
        ["", "", "", ""],
        ["AGENTE 1: ALGORITMO Y HORARIOS", "", "", ""],
        ["Cuello de botella actual", inf_algoritmo.get("cuello_botella", ""), "", ""],
        ["Mejores días reales (ES)", ", ".join(dias_finales), "Mejor hora real (ES)", hora_final_es],
        ["Análisis de formatos", inf_algoritmo.get("analisis_formatos", ""), "", ""],
        ["Lectura Guardados y Viralidad", inf_algoritmo.get("metricas_clave", ""), "", ""],
        ["", "", "", ""],
        ["AGENTE 2: EDITOR SEO, GANCHOS Y COPY", "", "", ""],
        ["Palabras clave SEO recomendadas", kw_seo, "", ""],
        ["Qué funciona en tus Top 5", inf_copy.get("por_que_funcionan_los_top", ""), "", ""],
        ["Qué falla en los peores", inf_copy.get("por_que_fallan_los_peores", ""), "", ""],
        ["5 Ganchos listos para usar", "\n".join(inf_copy.get("5_ganchos_recomendados", [])), "", ""],
        ["", "", "", ""],
        ["AGENTE 3: ESTRATEGA Y LABORATORIO TRIAL REELS", "", "", ""],
        ["Resumen ejecutivo", inf_estratega.get("resumen_ejecutivo", ""), "", ""],
        ["Qué potenciar ya", " | ".join(inf_estratega.get("que_potenciar", [])), "", ""],
        ["Qué corregir ya", " | ".join(inf_estratega.get("que_corregir", [])), "", ""],
        ["Parrilla semanal óptima", inf_estratega.get("plan_semanal", ""), "", ""],
        ["Aprendizajes Trial Reels", inf_estratega.get("aprendizajes_trial_reels", "Sin pruebas aún"), "", ""],
        ["Mejoras Auto-Implantadas", inf_estratega.get("mejoras_auto_implantadas", ""), "", ""],
        ["Cambios Sugeridos al Editor", inf_estratega.get("cambios_sugeridos_editor", ""), "", ""],
    ]

    escribir_hoja(PESTANA_AUDITORIA, filas_aud)
    print(f"-> Auditoría con 6 sensores guardada en '{PESTANA_AUDITORIA}' | Mejor hora ES: {hora_final_es} | Días: {', '.join(dias_finales)}")


if __name__ == "__main__":
    main()
