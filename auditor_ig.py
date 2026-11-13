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

MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"]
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
        data = r.json()
    except Exception:
        return {"error": {"message": f"HTTP {r.status_code}: {r.text[:180]}"}}
    return data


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
    # 1) Gemini Flash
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

    # 2) Groq GPT-OSS 120B
    if GROQ_API_KEY:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={
                    "model": "openai/gpt-oss-120b",
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.25,
                    "max_tokens": 2000,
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

    # 3) OpenRouter Free
    if OPENROUTER_API_KEY:
        try:
            r = cffi_requests.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": f"Bearer {OPENROUTER_API_KEY}", "Content-Type": "application/json"},
                json={
                    "model": "openrouter/free",
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.25,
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
        # Fallback por si alguna métrica puntual no aplica al tipo de post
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
    resumen = {"alcance_28d": 0, "views_28d": 0, "cuentas_interactuaron_28d": 0, "visitas_perfil_28d": 0, "mejores_horas_seguidores": []}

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

    # Horas activas de seguidores (requiere >=100 seguidores)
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


def main():
    print("==================================================")
    print("  AUDITORÍA REAL INSTAGRAM - @lascorrelativasmurcianas")
    print("==================================================")

    perfil = meta_get(META_IG_ID, {"fields": "id,username,name,followers_count,follows_count,media_count"})
    if "error" in perfil:
        raise RuntimeError(f"Error conectando con Meta: {perfil['error']}")

    username = perfil.get("username", "")
    seguidores = perfil.get("followers_count", 0)
    total_posts = perfil.get("media_count", 0)
    print(f"-> Cuenta: @{username} | Seguidores: {seguidores} | Posts totales: {total_posts}")

    print("-> Extrayendo métricas de cuenta (últimos 28 días)...")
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
        tasa_viralidad = round((shares / reach) * 100, 2) if reach > 0 else 0.0
        tasa_eng = round((total_int / reach) * 100, 2) if reach > 0 else 0.0

        caption = (p.get("caption") or "").strip()
        lineas_cap = [l.strip() for l in caption.splitlines() if l.strip()]
        gancho = " / ".join(lineas_cap[:2])[:140]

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
            "tasa_viralidad": tasa_viralidad,
            "tasa_eng": tasa_eng,
            "avg_watch_ms": ins.get("ig_reels_avg_watch_time", ""),
            "skip_rate": ins.get("reels_skip_rate", ""),
            "gancho": gancho,
            "caption_len": len(caption),
            "url": p.get("permalink", ""),
        })
        if idx % 10 == 0:
            print(f"   ... {idx}/{len(posts_raw)} publicaciones auditadas")

    # Guardar tabla cruda en Metricas_Posts_IG
    cab_metricas = [
        "ID_Post", "Fecha_ES", "Dia", "Hora_ES", "Formato",
        "Views", "Reach", "Saved", "Shares", "Likes", "Comments",
        "Total_Interacciones", "Tasa_Guardado_%", "Tasa_Viralidad_%",
        "Engagement_Alcance_%", "Reel_AvgWatch_ms", "Reel_Skip_Rate", "Gancho_Inicio", "Permalink"
    ]
    filas_metricas = [cab_metricas]
    for it in posts_procesados:
        filas_metricas.append([
            it["id"], it["fecha_es"], it["dia"], it["hora_es"], it["formato"],
            it["views"], it["reach"], it["saved"], it["shares"], it["likes"], it["comments"],
            it["total_interactions"], it["tasa_guardado"], it["tasa_viralidad"],
            it["tasa_eng"], it["avg_watch_ms"], it["skip_rate"], it["gancho"], it["url"],
        ])
    escribir_hoja(PESTANA_METRICAS, filas_metricas)
    print(f"-> Tabla de {len(posts_procesados)} posts guardada en '{PESTANA_METRICAS}'.")

    # --- RESÚMENES ESTADÍSTICOS PARA LOS 3 AGENTES ---
    n = len(posts_procesados)
    posts_con_reach = [p for p in posts_procesados if p["reach"] > 0]
    prom_reach = round(sum(p["reach"] for p in posts_procesados) / n, 1)
    prom_views = round(sum(p["views"] for p in posts_procesados) / n, 1)
    prom_saved = round(sum(p["saved"] for p in posts_procesados) / n, 1)
    prom_shares = round(sum(p["shares"] for p in posts_procesados) / n, 1)
    prom_tasa_guard = round(sum(p["tasa_guardado"] for p in posts_con_reach) / len(posts_con_reach), 2) if posts_con_reach else 0.0
    prom_tasa_vir = round(sum(p["tasa_viralidad"] for p in posts_con_reach) / len(posts_con_reach), 2) if posts_con_reach else 0.0

    # Rendimiento por día y por hora (ordenado por puntuación combinada de alcance + guardados + compartidos)
    por_dia = {}
    por_hora = {}
    por_formato = {}
    for p in posts_procesados:
        score = p["reach"] + (p["saved"] * 12) + (p["shares"] * 18) + (p["comments"] * 8)
        por_dia.setdefault(p["dia"], []).append(score)
        franja = f"{p['hora_int']:02d}:00h"
        por_hora.setdefault(franja, []).append(score)
        por_formato.setdefault(p["formato"], []).append(score)

    ranking_dias = sorted(
        [(d, len(v), round(sum(v) / len(v))) for d, v in por_dia.items()],
        key=lambda x: x[2], reverse=True
    )
    ranking_horas = sorted(
        [(h, len(v), round(sum(v) / len(v))) for h, v in por_hora.items()],
        key=lambda x: x[2], reverse=True
    )
    ranking_formatos = sorted(
        [(f, len(v), round(sum(v) / len(v))) for f, v in por_formato.items()],
        key=lambda x: x[2], reverse=True
    )

    ordenados_valor = sorted(
        posts_procesados,
        key=lambda p: (p["saved"] * 12 + p["shares"] * 18 + p["reach"] * 0.25 + p["comments"] * 8),
        reverse=True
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
            "tasa_viralidad_pct": prom_tasa_vir,
        },
        "ranking_dias_es": ranking_dias,
        "ranking_horas_es": ranking_horas,
        "ranking_formatos": ranking_formatos,
        "top_5_posts": top_5,
        "bottom_posts": bottom_5,
    }
    resumen_json = json.dumps(resumen_datos, ensure_ascii=False)

    # --- AGENTE 1: ANALISTA DE ALGORITMO Y HORARIOS ---
    print("-> Consultando Agente 1 (Analista de Algoritmo & Horarios)...")
    inf_algoritmo = llamar_ia_texto(
        f"""Eres Analista Senior del Algoritmo de Instagram para divulgación cultural/histórica (@{username}).
Analiza estos datos REALES (en hora local de España) y responde en JSON estricto:
{resumen_json}

Devuelve SOLO este JSON:
{{
  "nota_salud_cuenta": 8,
  "cuello_botella": "Diagnóstico directo: qué frena el crecimiento (alcance inicial, tasa de guardados, compartidos o falta de Reels)",
  "mejores_dias": ["Día 1", "Día 2", "Día 3"],
  "mejor_hora_es": "HH:MM",
  "analisis_formatos": "Comparativa clara entre carrusel, foto y reel según estos datos",
  "metricas_clave": "Interpretación concreta de tasa de guardados ({prom_tasa_guard}%) y viralidad ({prom_tasa_vir}%)"
}}""",
        esperar_json=True,
    ) or {}

    # --- AGENTE 2: EDITOR DE GANCHOS Y COPY ---
    print("-> Consultando Agente 2 (Editor de Ganchos y Copy)...")
    inf_copy = llamar_ia_texto(
        f"""Eres Editor Jefe de Retención y Copywriting para @lascorrelativasmurcianas (Semana Santa e historia de Murcia).
Compara los 'top_5_posts' contra los 'bottom_posts' en estos datos reales:
{json.dumps({"top_5": top_5, "bottom": bottom_5}, ensure_ascii=False)}

Devuelve SOLO este JSON:
{{
  "por_que_funcionan_los_top": "Patrón concreto de tema, cofradía o estructura del gancho que dispara guardados y compartidos",
  "por_que_fallan_los_peores": "Error común en los posts con menor alcance o guardados",
  "5_ganchos_recomendados": [
    "Gancho 1 listo para portada/caption",
    "Gancho 2",
    "Gancho 3",
    "Gancho 4",
    "Gancho 5"
  ]
}}""",
        esperar_json=True,
    ) or {}

    # --- AGENTE 3: ESTRATEGA COFRADE (PLAN SEMANAL) ---
    print("-> Consultando Agente 3 (Estratega Editorial Cofrade)...")
    inf_estratega = llamar_ia_texto(
        f"""Eres Estratega de Crecimiento Orgánico para @lascorrelativasmurcianas.
Sintetiza los hallazgos de tus dos especialistas:
- Algoritmo: {json.dumps(inf_algoritmo, ensure_ascii=False)}
- Copy/Ganchos: {json.dumps(inf_copy, ensure_ascii=False)}

Devuelve SOLO este JSON:
{{
  "resumen_ejecutivo": "Resumen claro en 3 frases de cómo está la cuenta hoy y su mayor oportunidad",
  "que_potenciar": ["Acción 1", "Acción 2", "Acción 3"],
  "que_corregir": ["Error 1 a evitar", "Error 2 a evitar"],
  "plan_semanal": "Parrilla concreta recomendada (ej. X carruseles + X reels en días/horas concretos)"
}}""",
        esperar_json=True,
    ) or {}

    # --- GUARDAR INFORME FINAL EN 'Auditoria_IG' ---
    ahora_es = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")
    filas_aud = [
        ["AUDITORÍA ESPECIALIZADA DE INSTAGRAM", f"@{username}", "Actualizado (ES)", ahora_es],
        ["Seguidores", seguidores, "Posts Auditados", n],
        ["Alcance 28 días", cuenta_28d["alcance_28d"], "Visualizaciones (Views) 28 días", cuenta_28d["views_28d"]],
        ["Visitas Perfil 28d", cuenta_28d["visitas_perfil_28d"], "Cuentas Interactuaron 28d", cuenta_28d["cuentas_interactuaron_28d"]],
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
        ["AGENTE 2: EDITOR DE GANCHOS Y COPY", "", "", ""],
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
    print(f"-> Auditoría completa de los 3 Agentes guardada en '{PESTANA_AUDITORIA}'.")
    print("==================================================")
    print("  FIN DE AUDITORÍA CON ÉXITO")
    print("==================================================")


if __name__ == "__main__":
    main()
