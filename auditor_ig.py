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

# --- 1. CONFIGURACIÓN ---
RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()

META_IG_ID = os.environ.get("META_IG_ID", "").strip()
META_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()

GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()

MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
PESTANA_METRICAS = "Metricas_Posts_IG"
PESTANA_AUDITORIA = "Auditoria_IG"
DIAS_ES = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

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


def llamar_ia_texto(prompt: str, esperar_json: bool = True):
    for idx_k, k in enumerate(GEMINI_KEYS):
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=22_000))
        for mod in MODELOS_GEMINI:
            try:
                cfg = types.GenerateContentConfig(response_mime_type="application/json") if esperar_json else None
                resp = client.models.generate_content(model=mod, contents=prompt, config=cfg)
                if esperar_json:
                    data = _extraer_json(resp.text)
                    if data:
                        return data
                elif resp.text:
                    return resp.text.strip()
            except Exception as e:
                print(f"   [Gemini {mod} clave {idx_k+1}] {str(e)[:120]}")
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    break

    if GROQ_API_KEY:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={
                    "model": "openai/gpt-oss-120b",
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2,
                    "max_tokens": 2200,
                },
                timeout=22,
            )
            if r.status_code == 200:
                txt = r.json()["choices"][0]["message"].get("content") or ""
                if esperar_json:
                    data = _extraer_json(txt)
                    if data:
                        return data
                elif txt.strip():
                    return txt.strip()
        except Exception as e:
            print(f"   [Groq ERROR] {e}")

    if OPENROUTER_API_KEY:
        try:
            r = cffi_requests.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": f"Bearer {OPENROUTER_API_KEY}", "Content-Type": "application/json"},
                json={
                    "model": "openrouter/free",
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2,
                    "max_tokens": 1800,
                },
                timeout=22,
            )
            if r.status_code == 200:
                txt = r.json()["choices"][0]["message"].get("content") or ""
                if esperar_json:
                    data = _extraer_json(txt)
                    if data:
                        return data
                elif txt.strip():
                    return txt.strip()
        except Exception as e:
            print(f"   [OpenRouter ERROR] {e}")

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
        "alcance_28d": 0,
        "views_28d": 0,
        "cuentas_interactuaron_28d": 0,
        "visitas_perfil_28d": 0,
        "mejores_horas_seguidores": [],
        "views_seguidores": 0,
        "views_no_seguidores": 0,
        "no_seguidores_pct": 0.0,
        "views_por_formato": {},
    }

    r_reach = meta_get(f"{META_IG_ID}/insights", {"metric": "reach", "period": "day", "since": hace_28d, "until": ahora})
    for item in r_reach.get("data", []):
        if item.get("name") == "reach":
            resumen["alcance_28d"] = sum(v.get("value", 0) for v in item.get("values", []))

    r_tot = meta_get(
        f"{META_IG_ID}/insights",
        {
            "metric": "views,accounts_engaged,profile_views",
            "metric_type": "total_value",
            "period": "day",
            "since": hace_28d,
            "until": ahora,
        },
    )
    for item in r_tot.get("data", []):
        n = item.get("name")
        tv = (item.get("total_value") or {}).get("value", 0)
        if n == "views":
            resumen["views_28d"] = tv
        elif n == "accounts_engaged":
            resumen["cuentas_interactuaron_28d"] = tv
        elif n == "profile_views":
            resumen["visitas_perfil_28d"] = tv

    try:
        r_ft = meta_get(
            f"{META_IG_ID}/insights",
            {
                "metric": "views",
                "metric_type": "total_value",
                "breakdown": "follow_type",
                "period": "day",
                "since": hace_28d,
                "until": ahora,
            },
        )
        for item in r_ft.get("data", []):
            for bd in (item.get("total_value") or {}).get("breakdowns", []):
                for res in bd.get("results", []):
                    dims = [str(d).upper() for d in (res.get("dimension_values") or [])]
                    val = int(res.get("value") or 0)
                    if "NON_FOLLOWER" in dims:
                        resumen["views_no_seguidores"] += val
                    elif "FOLLOWER" in dims:
                        resumen["views_seguidores"] += val
        tot_ft = resumen["views_seguidores"] + resumen["views_no_seguidores"]
        if tot_ft > 0:
            resumen["no_seguidores_pct"] = round((resumen["views_no_seguidores"] / tot_ft) * 100, 1)
    except Exception as e:
        print(f"   [AVISO follow_type] {e}")

    try:
        r_fmt = meta_get(
            f"{META_IG_ID}/insights",
            {
                "metric": "views",
                "metric_type": "total_value",
                "breakdown": "media_product_type",
                "period": "day",
                "since": hace_28d,
                "until": ahora,
            },
        )
        for item in r_fmt.get("data", []):
            for bd in (item.get("total_value") or {}).get("breakdowns", []):
                for res in bd.get("results", []):
                    dims = res.get("dimension_values") or []
                    if dims:
                        resumen["views_por_formato"][str(dims[0])] = int(res.get("value") or 0)
    except Exception as e:
        print(f"   [AVISO media_product_type] {e}")

    r_on = meta_get(f"{META_IG_ID}/insights", {"metric": "online_followers", "period": "lifetime"})
    horas_acum = {}
    for item in r_on.get("data", []):
        vals = item.get("values") or []
        if vals and isinstance(vals[-1].get("value"), dict):
            for h_str, cant in vals[-1]["value"].items():
                horas_acum[int(h_str)] = horas_acum.get(int(h_str), 0) + cant
    if horas_acum:
        top_h = sorted(horas_acum.items(), key=lambda x: x[1], reverse=True)[:5]
        resumen["mejores_horas_seguidores"] = [f"{h:02d}:00h" for h, _ in top_h]

    return resumen


def _auditar_seo_caption(caption: str) -> dict:
    lineas = [l.strip() for l in (caption or "").splitlines() if l.strip()]
    l1 = lineas[0] if lineas else ""
    tags = re.findall(r"#\w+", caption or "")
    cap_low = (caption or "").lower()
    tiene_cta = any(k in cap_low for k in ("comparte", "envía", "envia", "dm", "whatsapp", "archivo"))
    return {
        "hook_l1_chars": len(l1),
        "hook_ok": 12 <= len(l1) <= 105,
        "hashtags_count": len(tags),
        "hashtags_ok": 3 <= len(tags) <= 5,
        "tiene_cta": tiene_cta,
        "gancho": " / ".join(lineas[:2])[:140],
    }


def _normalizar_fecha_dmy(fecha_txt: str) -> str:
    partes = str(fecha_txt or "").strip().split("/")
    if len(partes) == 3 and all(p.isdigit() for p in partes):
        return f"{int(partes[0])}/{int(partes[1])}/{int(partes[2])}"
    return str(fecha_txt or "").strip()


def leer_agenda_y_stories_recientes(ahora_es: datetime) -> dict:
    hoy_str = ahora_es.strftime("%d/%m/%Y")
    hoy_norm = f"{ahora_es.day}/{ahora_es.month}/{ahora_es.year}"
    posts_hoy, prox_muro, ult_stories = [], [], []
    try:
        rows_p = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range="'Programadas_IG'!A2:I"
        ).execute().get("values", [])
        for r in rows_p:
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
        rows_h = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range="'Historial_Historias_IG'!A2:D"
        ).execute().get("values", [])
        for r in rows_h[-7:]:
            if r:
                ult_stories.append(f"{r[1] if len(r) > 1 else ''}: {r[2] if len(r) > 2 else ''}")
    except Exception:
        pass
    return {
        "hoy_es": f"{DIAS_ES[ahora_es.weekday()]} {hoy_str}",
        "publicaciones_hoy_muro": posts_hoy,
        "proximas_programadas": prox_muro[:6],
        "ultimas_stories": ult_stories,
    }


def main():
    print("==================================================")
    print("  AUDITORÍA REAL INSTAGRAM + SEO 2026 - @lascorrelativasmurcianas")
    print("==================================================")

    perfil = meta_get(META_IG_ID, {"fields": "id,username,name,followers_count,follows_count,media_count"})
    if "error" in perfil:
        raise RuntimeError(f"Error conectando con Meta: {perfil['error']}")

    username = perfil.get("username", "")
    seguidores = perfil.get("followers_count", 0)
    total_posts = perfil.get("media_count", 0)
    print(f"-> Cuenta: @{username} | Seguidores: {seguidores} | Posts totales: {total_posts}")

    print("-> Extrayendo métricas 28d + desglose No Seguidores + formatos...")
    cuenta_28d = extraer_metricas_cuenta_28d()

    print("-> Descargando últimas 50 publicaciones y sus Insights reales...")
    media_resp = meta_get(
        f"{META_IG_ID}/media",
        {"fields": "id,caption,media_type,media_product_type,timestamp,like_count,comments_count,permalink", "limit": 50},
    )
    if "error" in media_resp:
        raise RuntimeError(f"Error leyendo publicaciones: {media_resp['error']}")

    posts_raw = media_resp.get("data", [])
    if not posts_raw:
        print("[AVISO] No hay publicaciones en la cuenta todavía.")
        return

    aviso_error = []
    posts_procesados = []

    for idx, p in enumerate(posts_raw, 1):
        ts_str = p.get("timestamp", "")
        try:
            dt_utc = datetime.strptime(ts_str, "%Y-%m-%dT%H:%M:%S%z")
            dt_es = dt_utc.astimezone(TZ_ES)
        except Exception:
            dt_es = datetime.now(TZ_ES)

        m_type = p.get("media_type", "")
        m_prod = p.get("media_product_type", m_type)
        ins = extraer_insights_post(p["id"], m_prod, aviso_error)

        likes = ins.get("likes", p.get("like_count", 0)) or 0
        comments = ins.get("comments", p.get("comments_count", 0)) or 0
        reach = ins.get("reach", 0) or 0
        views = ins.get("views", 0) or 0
        saved = ins.get("saved", 0) or 0
        shares = ins.get("shares", 0) or 0
        total_int = ins.get("total_interactions", likes + comments + saved + shares) or 0

        tasa_guardado = round((saved / reach) * 100, 2) if reach > 0 else 0.0
        tasa_compartidos = round((shares / reach) * 100, 2) if reach > 0 else 0.0
        tasa_eng = round((total_int / reach) * 100, 2) if reach > 0 else 0.0

        caption = (p.get("caption") or "").strip()
        seo_diag = _auditar_seo_caption(caption)

        posts_procesados.append({
            "id": p["id"],
            "fecha_es": dt_es.strftime("%d/%m/%Y"),
            "dia": DIAS_ES[dt_es.weekday()],
            "hora_es": dt_es.strftime("%H:%M"),
            "hora_int": dt_es.hour,
            "formato": m_prod if m_prod else m_type,
            "views": views,
            "reach": reach,
            "saved": saved,
            "shares": shares,
            "likes": likes,
            "comments": comments,
            "total_interactions": total_int,
            "tasa_guardado": tasa_guardado,
            "tasa_viralidad": tasa_compartidos,
            "tasa_eng": tasa_eng,
            "avg_watch_ms": ins.get("ig_reels_avg_watch_time", ""),
            "skip_rate": ins.get("reels_skip_rate", ""),
            "gancho": seo_diag["gancho"],
            "hook_l1_chars": seo_diag["hook_l1_chars"],
            "hashtags_count": seo_diag["hashtags_count"],
            "tiene_cta": "SI" if seo_diag["tiene_cta"] else "NO",
            "caption_len": len(caption),
            "url": p.get("permalink", ""),
        })
        if idx % 10 == 0:
            print(f"   ... {idx}/{len(posts_raw)} publicaciones auditadas")

    cab_metricas = [
        "ID_Post", "Fecha_ES", "Dia", "Hora_ES", "Formato",
        "Views", "Reach", "Saved", "Shares", "Likes", "Comments",
        "Total_Interacciones", "Tasa_Guardado_%", "Tasa_Compartidos_%",
        "Engagement_Alcance_%", "Reel_AvgWatch_ms", "Reel_Skip_Rate", "Gancho_Inicio", "Permalink",
        "Hook_L1_Chars", "Hashtags_Count", "Tiene_CTA_Envio"
    ]
    filas_metricas = [cab_metricas]
    for it in posts_procesados:
        filas_metricas.append([
            it["id"], it["fecha_es"], it["dia"], it["hora_es"], it["formato"],
            it["views"], it["reach"], it["saved"], it["shares"], it["likes"], it["comments"],
            it["total_interactions"], it["tasa_guardado"], it["tasa_viralidad"],
            it["tasa_eng"], it["avg_watch_ms"], it["skip_rate"], it["gancho"], it["url"],
            it["hook_l1_chars"], it["hashtags_count"], it["tiene_cta"],
        ])
    escribir_hoja(PESTANA_METRICAS, filas_metricas)
    print(f"-> Tabla de {len(posts_procesados)} posts guardada en '{PESTANA_METRICAS}'.")

    n = len(posts_procesados)
    posts_con_reach = [p for p in posts_procesados if p["reach"] > 0]
    prom_reach = round(sum(p["reach"] for p in posts_procesados) / n, 1)
    prom_views = round(sum(p["views"] for p in posts_procesados) / n, 1)
    prom_saved = round(sum(p["saved"] for p in posts_procesados) / n, 1)
    prom_shares = round(sum(p["shares"] for p in posts_procesados) / n, 1)
    prom_tasa_guard = round(sum(p["tasa_guardado"] for p in posts_con_reach) / len(posts_con_reach), 2) if posts_con_reach else 0.0
    prom_tasa_vir = round(sum(p["tasa_viralidad"] for p in posts_con_reach) / len(posts_con_reach), 2) if posts_con_reach else 0.0

    por_dia, por_hora, por_formato = {}, {}, {}
    for p in posts_procesados:
        score = p["reach"] + (p["saved"] * 12) + (p["shares"] * 22) + (p["comments"] * 8)
        por_dia.setdefault(p["dia"], []).append(score)
        por_hora.setdefault(f"{p['hora_int']:02d}:00h", []).append(score)
        por_formato.setdefault(p["formato"], []).append(score)

    ranking_dias = sorted([(d, len(v), round(sum(v) / len(v))) for d, v in por_dia.items()], key=lambda x: x[2], reverse=True)
    ranking_horas = sorted([(h, len(v), round(sum(v) / len(v))) for h, v in por_hora.items()], key=lambda x: x[2], reverse=True)
    ranking_formatos = sorted([(f, len(v), round(sum(v) / len(v))) for f, v in por_formato.items()], key=lambda x: x[2], reverse=True)

    formato_top_no_seg = "-"
    if cuenta_28d["views_por_formato"]:
        formato_top_no_seg = max(cuenta_28d["views_por_formato"].items(), key=lambda x: x[1])[0]
    elif ranking_formatos:
        formato_top_no_seg = ranking_formatos[0][0]

    ordenados_valor = sorted(
        posts_procesados,
        key=lambda p: (p["saved"] * 12 + p["shares"] * 22 + p["reach"] * 0.25 + p["comments"] * 8),
        reverse=True,
    )
    top_5 = ordenados_valor[:5]
    bottom_5 = ordenados_valor[-5:] if len(ordenados_valor) >= 10 else ordenados_valor[-3:]

    resumen_datos = {
        "cuenta": f"@{username}",
        "seguidores": seguidores,
        "posts_analizados": n,
        "ultimos_28_dias": cuenta_28d,
        "promedios_por_post": {
            "views": prom_views,
            "reach": prom_reach,
            "saved": prom_saved,
            "shares": prom_shares,
            "tasa_guardados_pct": prom_tasa_guard,
            "tasa_compartidos_pct": prom_tasa_vir,
        },
        "ranking_dias_es": ranking_dias,
        "ranking_horas_es": ranking_horas,
        "ranking_formatos": ranking_formatos,
        "top_5_posts": top_5,
        "bottom_posts": bottom_5,
    }
    resumen_json = json.dumps(resumen_datos, ensure_ascii=False)

    print("-> Consultando Agente 1 (Analista de Algoritmo, No Seguidores & Horarios)...")
    inf_algoritmo = llamar_ia_texto(
        f"""Eres Analista Senior del Algoritmo de Instagram 2026 para divulgación histórica (@{username}).
Señales clave de Instagram hoy: Watch time, Likes/reach y Sends/reach (compartidos por DM para llegar a NO seguidores); límite oficial de 5 hashtags; SEO en captions y Alt Text.
Analiza estos datos REALES (en hora local de España):
{resumen_json}

Devuelve SOLO este JSON:
{{
  "nota_salud_cuenta": 8,
  "cuello_botella": "Diagnóstico directo de por qué se estancan los seguidores (Sends/reach={prom_tasa_vir}%, % no seguidores={cuenta_28d['no_seguidores_pct']}%)",
  "mejores_dias": ["Día 1", "Día 2", "Día 3"],
  "mejor_hora_es": "HH:MM",
  "analisis_formatos": "Comparativa clara entre Reels, Carruseles (con/sin audio) y Posts según alcance y compartidos",
  "metricas_clave": "Lectura concreta de guardados ({prom_tasa_guard}%) y tasa de compartidos ({prom_tasa_vir}%)"
}}""",
        esperar_json=True,
    ) or {}

    print("-> Consultando Agente 2 (Editor SEO, Keywords IG y Ganchos <100 car.)...")
    inf_copy = llamar_ia_texto(
        f"""Eres Editor Jefe de Social SEO y Retención para @lascorrelativasmurcianas (Semana Santa e historia de Murcia capital).
Compara los 'top_5_posts' contra los 'bottom_posts':
{json.dumps({"top_5": top_5, "bottom": bottom_5}, ensure_ascii=False)}

Devuelve SOLO este JSON:
{{
  "por_que_funcionan_los_top": "Patrón concreto de tema, gancho o formato que dispara envíos por DM y guardados",
  "por_que_fallan_los_peores": "Error SEO o de gancho en los posts con menor alcance",
  "palabras_clave_seo": ["Semana Santa de Murcia", "Salzillo Murcia", "hemeroteca histórica de Murcia", "cofradías Murcia capital", "archivo histórico Murcia"],
  "5_ganchos_recomendados": [
    "Gancho <100 caracteres 1",
    "Gancho <100 caracteres 2",
    "Gancho <100 caracteres 3",
    "Gancho <100 caracteres 4",
    "Gancho <100 caracteres 5"
  ]
}}""",
        esperar_json=True,
    ) or {}

    ahora_es_dt = datetime.now(TZ_ES)
    agenda_ctx = leer_agenda_y_stories_recientes(ahora_es_dt)

    print("-> Consultando Agente 3 (Estratega de Crecimiento Orgánico + Decisión de Stories)...")
    inf_estratega = llamar_ia_texto(
        f"""Eres Estratega de Crecimiento Orgánico para @lascorrelativasmurcianas (3-5 posts/semana, Trial Reels para no seguidores, carruseles con audio, CTA a compartir por DM y ARCHIVO).
Sintetiza los hallazgos y DECIDE estratégicamente si HOY ({agenda_ctx['hoy_es']}) conviene o no publicar una Story de rescate:
- Algoritmo: {json.dumps(inf_algoritmo, ensure_ascii=False)}
- SEO/Ganchos: {json.dumps(inf_copy, ensure_ascii=False)}
- Agenda muro HOY y próximos días: {json.dumps(agenda_ctx, ensure_ascii=False)}

Criterio estratégico para Stories: NO publiques Story automáticamente todos los días para evitar fatiga; prioriza publicar Story en días sin post principal en el muro o tras un post con alto potencial de rescate/guardados, dejando 1-2 días de respiro entre Stories salvo necesidad estratégica.

Devuelve SOLO este JSON:
{{
  "resumen_ejecutivo": "Resumen claro en 3 frases de cómo romper el estancamiento hacia No Seguidores",
  "que_potenciar": ["Acción 1", "Acción 2", "Acción 3"],
  "que_corregir": ["Error 1 a evitar", "Error 2 a evitar"],
  "plan_semanal": "Parrilla concreta semanal (ej. X Reels + X Carruseles con audio en días/horas óptimos + Trial Reels)",
  "publicar_story_hoy": true,
  "motivo_story_hoy": "Razón concreta basada en agenda de hoy, últimas Stories y métricas",
  "frecuencia_stories_recomendada": "Ej: 3-4 Stories/semana en días sin publicación principal"
}}""",
        esperar_json=True,
    ) or {}

    ahora_es = ahora_es_dt.strftime("%d/%m/%Y %H:%M")
    hoy_solo_fecha = ahora_es_dt.strftime("%d/%m/%Y")
    pub_story_hoy = "SI" if inf_estratega.get("publicar_story_hoy") else "NO"
    motivo_story = inf_estratega.get("motivo_story_hoy", "Evaluado según agenda y métricas de la auditoría.")
    freq_story = inf_estratega.get("frecuencia_stories_recomendada", "3-4 Stories/semana según descanso del muro")
    kw_seo = ", ".join(inf_copy.get("palabras_clave_seo", [])) or "Semana Santa de Murcia, hemeroteca histórica Murcia, Salzillo Murcia"
    no_seg_str = f"{cuenta_28d['no_seguidores_pct']}% ({cuenta_28d['views_no_seguidores']} views)" if (cuenta_28d["views_no_seguidores"] or cuenta_28d["views_seguidores"]) else "-"

    filas_aud = [
        ["AUDITORÍA ESPECIALIZADA DE INSTAGRAM", f"@{username}", "Actualizado (ES)", ahora_es],
        ["Publicar Story hoy (SI/NO)", pub_story_hoy, "Fecha decisión Story", hoy_solo_fecha],
        ["Motivo decisión Story hoy", motivo_story, "Frecuencia Stories recomendada", freq_story],
        ["Seguidores", seguidores, "Posts Auditados", n],
        ["Alcance 28 días", cuenta_28d["alcance_28d"], "Visualizaciones (Views) 28 días", cuenta_28d["views_28d"]],
        ["Visitas Perfil 28d", cuenta_28d["visitas_perfil_28d"], "Cuentas Interactuaron 28d", cuenta_28d["cuentas_interactuaron_28d"]],
        ["Alcance No Seguidores %", no_seg_str, "Formato top No Seguidores", formato_top_no_seg],
        ["Media Reach / Post", prom_reach, "Media Views / Post", prom_views],
        ["Media Guardados / Post", prom_saved, "Tasa Guardados %", f"{prom_tasa_guard}%"],
        ["Media Compartidos / Post", prom_shares, "Tasa Viralidad %", f"{prom_tasa_vir}%"],
        ["Horas Seguidores Activos", ", ".join(cuenta_28d["mejores_horas_seguidores"]) or "Datos insuficientes (<100 seg.)", "Nota Salud (1-10)", inf_algoritmo.get("nota_salud_cuenta", "-")],
        ["", "", "", ""],
        ["AGENTE 1: ALGORITMO Y HORARIOS", "", "", ""],
        ["Cuello de botella actual", inf_algoritmo.get("cuello_botella", ""), "", ""],
        ["Mejores días reales (ES)", ", ".join(inf_algoritmo.get("mejores_dias", [])), "Mejor hora real (ES)", inf_algoritmo.get("mejor_hora_es", "")],
        ["Análisis de formatos", inf_algoritmo.get("analisis_formatos", ""), "", ""],
        ["Lectura Guardados y Viralidad", inf_algoritmo.get("metricas_clave", ""), "", ""],
        ["", "", "", ""],
        ["AGENTE 2: EDITOR SEO, GANCHOS Y COPY", "", "", ""],
        ["Palabras clave SEO recomendadas", kw_seo, "", ""],
        ["Qué funciona en tus Top 5", inf_copy.get("por_que_funcionan_los_top", ""), "", ""],
        ["Qué falla en los peores", inf_copy.get("por_que_fallan_los_peores", ""), "", ""],
        ["5 Ganchos listos para usar", "\n".join(inf_copy.get("5_ganchos_recomendados", [])), "", ""],
        ["", "", "", ""],
        ["AGENTE 3: ESTRATEGA COFRADE (PLAN SEMANAL)", "", "", ""],
        ["Resumen ejecutivo", inf_estratega.get("resumen_ejecutivo", ""), "", ""],
        ["Qué potenciar ya", " | ".join(inf_estratega.get("que_potenciar", [])), "", ""],
        ["Qué corregir ya", " | ".join(inf_estratega.get("que_corregir", [])), "", ""],
        ["Parrilla semanal óptima", inf_estratega.get("plan_semanal", ""), "", ""],
    ]

    escribir_hoja(PESTANA_AUDITORIA, filas_aud)
    print(f"-> Auditoría completa + decisión Stories ('{pub_story_hoy}') guardada en '{PESTANA_AUDITORIA}'.")
    print("==================================================")
    print("  FIN DE AUDITORÍA CON ÉXITO")
    print("==================================================")


if __name__ == "__main__":
    main()
