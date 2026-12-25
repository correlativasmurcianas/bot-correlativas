import io
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from PIL import Image, ImageDraw

import meta_api

try:
    import ia_comite
except Exception:
    ia_comite = None

try:
    import anti_slop_es
except Exception:
    anti_slop_es = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()

META_IG_ID = os.environ.get("META_IG_ID", "").strip()
META_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()
META_GRAPH_VERSION = os.environ.get("META_GRAPH_VERSION", "v27.0").strip()

PESTANA_METRICAS = "Metricas_Posts_IG"
PESTANA_AUDITORIA = "Auditoria_IG"
PESTANA_HIST_AUD = "Historial_Auditoria_IG"
PESTANA_HIST_STORIES = "Historial_Historias_IG"
PESTANA_FEEDBACK_AUTO = "Feedback_IG_Auto"
DIAS_ES = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

try:
    TZ_META_PST = ZoneInfo("America/Los_Angeles")
except Exception:
    TZ_META_PST = timezone(timedelta(hours=-8))

if not META_IG_ID or not META_TOKEN:
    raise RuntimeError("Faltan META_IG_ID o META_ACCESS_TOKEN en GitHub Secrets.")

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"])
sheets_svc = build("sheets", "v4", credentials=creds)


def _sheets_exec(req):
    for intento in range(4):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 3:
                time.sleep(10 * (intento + 1))
                continue
            raise


def meta_get(endpoint: str, params: dict = None):
    global META_GRAPH_VERSION
    for intento in range(2):
        url = meta_api.meta_url(endpoint, META_GRAPH_VERSION)
        q = dict(params or {})
        q["access_token"] = META_TOKEN
        try:
            r = cffi_requests.get(url, params=q, timeout=16)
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
    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if nombre not in existentes:
        _sheets_exec(sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": nombre}}}]},
        ))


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
    if filas:
        filas_limpias = [[_sanear_celda_aud(c) for c in fila] for fila in filas]
        prev_n = len(_sheets_exec(sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{nombre_pestana}'!A:A"
        )).get("values", []))
        _sheets_exec(sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{nombre_pestana}'!A1",
            valueInputOption="RAW", body={"values": filas_limpias},
        ))
        if prev_n > len(filas_limpias):
            _sheets_exec(sheets_svc.spreadsheets().values().clear(
                spreadsheetId=SHEET_ID,
                range=f"'{nombre_pestana}'!A{len(filas_limpias) + 1}:Z{prev_n}",
            ))


def llamar_ia_texto(prompt: str, etiqueta_agente: str = "Agente", img_jpg: bytes = b""):
    if ia_comite is None:
        return None
    if img_jpg:
        res = ia_comite.analizar_documento_multimotor(img_jpg, "image/jpeg", prompt, max_seg=95)
    else:
        res = ia_comite.analizar_texto_multimotor(prompt, max_seg=75)
    if isinstance(res, dict):
        prov = ia_comite.obtener_ultimo_proveedor() or "cascada"
        print(f"   ✓ [{etiqueta_agente}] Respondido por {prov}" + (" [CON VISIÓN]" if img_jpg else ""))
        return res
    print(f"   ⚠️ [{etiqueta_agente}] Sin respuesta IA; activando respaldo determinista.")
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


def obtener_comentarios_post(media_id: str, limit: int = 15) -> list[str]:
    res = meta_get(f"{media_id}/comments", {"fields": "text,username", "limit": limit})
    out = []
    for c in (res.get("data") or []):
        u = str(c.get("username") or "").lower()
        t = re.sub(r"\s+", " ", str(c.get("text") or "")).strip()
        if not t or "correlativas" in u:
            continue
        if re.fullmatch(r"[\W_]*(archivo|documentos?|original|pdf)[\W_]*", t.lower()):
            continue
        out.append(f"@{u or 'usuario'}: {t[:120]}")
    return out[:5]


def extraer_insights_post(media_id: str, media_product_type: str, aviso_error_insights: list):
    res = meta_get(f"{media_id}/insights", {"metric": "views,reach,saved,shares,likes,comments,total_interactions"})
    if "error" in res:
        if not aviso_error_insights:
            aviso_error_insights.append(res["error"].get("message", ""))
        res = meta_get(f"{media_id}/insights", {"metric": "reach,saved,shares,total_interactions"})

    datos = {}
    for item in res.get("data", []):
        name, vals = item.get("name"), item.get("values") or []
        if name and vals:
            datos[name] = vals[0].get("value", 0)

    for met_extra in ("reposts", "follows", "profile_visits"):
        try:
            rx = meta_get(f"{media_id}/insights", {"metric": met_extra})
            for item in rx.get("data", []):
                vals = item.get("values") or []
                if item.get("name") == met_extra and vals:
                    datos[met_extra] = vals[0].get("value", 0)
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
        "mejores_horas_seguidores": [], "curva_horaria_audiencia_es": {},
        "mejor_hora_por_dia_es": {}, "views_seguidores": 0, "views_no_seguidores": 0,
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

    for until_fu in (ahora, ahora - 2 * 86400):
        try:
            r_fu = meta_get(f"{META_IG_ID}/insights", {"metric": "follows_and_unfollows", "metric_type": "total_value", "breakdown": "follow_type", "period": "day", "since": hace_28d, "until": until_fu})
            altas, bajas = 0, 0
            for item in r_fu.get("data", []):
                for bd in (item.get("total_value") or {}).get("breakdowns", []):
                    for res in bd.get("results", []):
                        dims = [str(d).upper() for d in (res.get("dimension_values") or [])]
                        val = int(res.get("value") or 0)
                        if "NON_FOLLOWER" in dims:
                            bajas += val
                        elif "FOLLOWER" in dims:
                            altas += val
            if altas or bajas:
                resumen["altas_seguidores_28d"], resumen["bajas_seguidores_28d"], resumen["neto_seguidores_28d"] = altas, bajas, altas - bajas
                break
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

    r_on = meta_get(f"{META_IG_ID}/insights", {"metric": "online_followers", "period": "lifetime", "since": hace_28d, "until": ahora})
    if "error" in r_on or not r_on.get("data"):
        r_on = meta_get(f"{META_IG_ID}/insights", {"metric": "online_followers", "period": "lifetime"})

    horas_sum, horas_cnt, por_dia_hora = {}, {}, {}
    for item in r_on.get("data", []):
        for val_entry in (item.get("values") or []):
            v_dict = val_entry.get("value")
            if not isinstance(v_dict, dict):
                continue
            try:
                base_date = (datetime.strptime(val_entry.get("end_time", ""), "%Y-%m-%dT%H:%M:%S%z").astimezone(TZ_META_PST) - timedelta(days=1)).date()
            except Exception:
                base_date = datetime.now(TZ_META_PST).date()
            for h_str, cant in v_dict.items():
                if not str(h_str).isdigit():
                    continue
                try:
                    dt_es = datetime(base_date.year, base_date.month, base_date.day, int(h_str), 0, tzinfo=TZ_META_PST).astimezone(TZ_ES)
                    h_es, dia_es, c_int = dt_es.hour, DIAS_ES[dt_es.weekday()], int(cant or 0)
                except Exception:
                    continue
                if 9 <= h_es <= 23:
                    horas_sum[h_es] = horas_sum.get(h_es, 0) + c_int
                    horas_cnt[h_es] = horas_cnt.get(h_es, 0) + 1
                    por_dia_hora.setdefault(dia_es, {}).setdefault(h_es, []).append(c_int)

    if horas_sum:
        prom_horas = {h: round(horas_sum[h] / max(1, horas_cnt[h])) for h in sorted(horas_sum.keys())}
        resumen["curva_horaria_audiencia_es"] = {f"{h:02d}:00h": prom_horas[h] for h in sorted(prom_horas.keys())}
        resumen["mejores_horas_seguidores"] = [f"{h:02d}:00h ({cnt} online)" for h, cnt in sorted(prom_horas.items(), key=lambda x: x[1], reverse=True)[:5]]
        for d_nom, h_map in por_dia_hora.items():
            best_h, best_vals = max(h_map.items(), key=lambda x: sum(x[1]) / max(1, len(x[1])))
            resumen["mejor_hora_por_dia_es"][d_nom] = f"{best_h:02d}:00h (~{round(sum(best_vals)/len(best_vals))} online)"

    return resumen


def _norm_cap_cruce(txt: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\sáéíóúüñ]", "", (txt or "").lower())).strip()[:50]


def construir_cruce_sheets_y_dms() -> tuple[dict, dict, dict]:
    mapa_modos_vid, dms_por_post, meta_por_post, meta_por_cap = {}, {}, {}, {}
    try:
        for rc in _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Cola_Reels'!A2:N")).get("values", []):
            for vid in re.findall(r"[-\w]{25,}", str(rc[13] if len(rc) > 13 else "")):
                mapa_modos_vid[vid] = str(rc[1] or "CARRUSEL").upper()
    except Exception:
        pass
    try:
        for rd in _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Historial_DM_Archivo'!A2:B")).get("values", []):
            if len(rd) >= 2 and rd[1]:
                pid = str(rd[1]).strip()
                dms_por_post[pid] = dms_por_post.get(pid, 0) + 1
    except Exception:
        pass
    try:
        for rp in _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Programadas_IG'!A2:K")).get("values", []):
            if str(rp[8] if len(rp) > 8 else "").upper() not in ("PUBLICADO", "PUBLICADO_DIRECTO", "PROGRAMADO"):
                continue
            cof = re.sub(r"^(🎬 REEL|🧪 REEL TRIAL|🎭 MIXTO|📱 STORY)\s*:\s*", "", str(rp[1] if len(rp) > 1 else ""), flags=re.I).strip()
            raw_g, subfmt, es_trial = str(rp[6] if len(rp) > 6 else ""), "CARRUSEL", False
            if '"REEL"' in raw_g:
                vids = re.findall(r"[-\w]{25,}", raw_g)
                subfmt = next((f"REEL_{mapa_modos_vid[v]}" for v in vids if v in mapa_modos_vid), "REEL_ANIMADO")
                try:
                    es_trial = bool(json.loads(raw_g).get("esTrial"))
                except Exception:
                    pass
            elif '"VIDEO"' in raw_g:
                subfmt = "MIXTO"
            coll = str(rp[10] if len(rp) > 10 else "").strip()
            info_obj = {"cofradia": cof, "subformato": subfmt, "tiene_collab": bool(coll), "colaboradores": coll, "es_trial": es_trial}
            pid = re.sub(r"^ID:\s*", "", str(rp[9] if len(rp) > 9 else ""), flags=re.I).strip()
            if pid and pid.isdigit():
                meta_por_post[pid] = info_obj
            cap_k = _norm_cap_cruce(str(rp[7] if len(rp) > 7 else ""))
            if len(cap_k) >= 18:
                meta_por_cap[cap_k] = info_obj
    except Exception:
        pass
    return meta_por_post, meta_por_cap, dms_por_post


def _construir_collage_top_vs_peores(top_posts: list[dict], bottom_posts: list[dict]) -> bytes:
    cel_w, cel_h = 340, 420
    lienzo = Image.new("RGB", (cel_w * 3, cel_h * 2 + 54), (24, 24, 24))
    draw = ImageDraw.Draw(lienzo)
    draw.rectangle([0, 0, cel_w * 3, 26], fill=(32, 92, 46))
    draw.text((12, 6), "FILA SUPERIOR: TOP 3 MEJORES POSTS", fill=(255, 255, 255))
    draw.rectangle([0, cel_h + 27, cel_w * 3, cel_h + 53], fill=(120, 30, 30))
    draw.text((12, cel_h + 33), "FILA INFERIOR: 3 PEORES POSTS", fill=(255, 255, 255))

    def _pegar_fila(lista_p: list[dict], y_off: int, pref: str):
        for idx, p in enumerate(lista_p[:3]):
            u, x_off = p.get("thumb_url") or p.get("media_url") or "", idx * cel_w
            if u:
                try:
                    r = requests.get(u, timeout=10)
                    if r.status_code == 200 and len(r.content) > 2000:
                        with Image.open(io.BytesIO(r.content)) as raw_im:
                            im = raw_im.convert("RGB")
                        try:
                            im.thumbnail((cel_w - 8, cel_h - 32), Image.Resampling.LANCZOS)
                            lienzo.paste(im, (x_off + (cel_w - im.width) // 2, y_off + 28))
                        finally:
                            im.close()
                except Exception:
                    pass
            lbl = f"{pref}#{idx+1} | {p.get('subformato','')[:14]} | R:{p.get('reach',0)} S:{p.get('saved',0)}"
            draw.rectangle([x_off, y_off, x_off + cel_w, y_off + 24], fill=(10, 10, 10))
            draw.text((x_off + 6, y_off + 5), lbl[:44], fill=(255, 220, 140))

    _pegar_fila(top_posts, 27, "TOP")
    _pegar_fila(bottom_posts, cel_h + 54, "PEOR")
    with io.BytesIO() as buf:
        lienzo.save(buf, format="JPEG", quality=82)
        lienzo.close()
        return buf.getvalue()


def registrar_y_leer_tendencia_7d(hoy_solo_fecha: str, seguidores: int, cuenta_28d: dict, prom_tasa_guard: float, prom_tasa_vir: float) -> str:
    asegurar_pestana(PESTANA_HIST_AUD)
    try:
        rows = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_AUD}'!A1:K")).get("values", [])
    except Exception:
        rows = []
    cab = ["Fecha", "Seguidores", "Altas_28d", "Bajas_28d", "Alcance_28d", "Views_28d", "Reach_NoSeg_%", "Guardados_%", "Viralidad_%", "Reposts_28d", "Toques_Perfil_28d"]
    if not rows:
        _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_AUD}'!A1:K1", valueInputOption="USER_ENTERED", body={"values": [cab]}))
        rows = [cab]

    fila_hoy = [hoy_solo_fecha, seguidores, cuenta_28d["altas_seguidores_28d"], cuenta_28d["bajas_seguidores_28d"], cuenta_28d["alcance_28d"], cuenta_28d["views_28d"], cuenta_28d["reach_no_seg_pct"], prom_tasa_guard, prom_tasa_vir, cuenta_28d["reposts_28d"], cuenta_28d["profile_links_taps_28d"]]
    idx_hoy = next((i + 1 for i, r in enumerate(rows) if i >= 1 and r and str(r[0]).strip() == hoy_solo_fecha), None)
    if idx_hoy:
        _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_AUD}'!A{idx_hoy}:K{idx_hoy}", valueInputOption="USER_ENTERED", body={"values": [fila_hoy]}))
    else:
        _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_AUD}'!A:K", valueInputOption="USER_ENTERED", body={"values": [fila_hoy]}))

    prevs = [r for r in rows[1:] if r and str(r[0]).strip() != hoy_solo_fecha]
    if not prevs:
        return "Primer registro histórico guardado hoy."
    ref = prevs[-7] if len(prevs) >= 7 else prevs[0]
    try:
        return f"Vs {ref[0]}: Seguidores {seguidores - int(float(str(ref[1] or 0).replace(',', '.'))):+d} | Alcance 28d {cuenta_28d['alcance_28d'] - int(float(str(ref[4] or 0).replace(',', '.'))):+d} | Views 28d {cuenta_28d['views_28d'] - int(float(str(ref[5] or 0).replace(',', '.'))):+d}"
    except Exception:
        return f"Comparando con {ref[0]}"


def extraer_y_guardar_stories_vivas() -> list[dict]:
    asegurar_pestana(PESTANA_HIST_STORIES)
    stories_raw = meta_get(f"{META_IG_ID}/stories", {"fields": "id,caption,timestamp,media_type"}).get("data", [])
    if not stories_raw:
        return []
    try:
        rows_h = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!A1:H")).get("values", [])
    except Exception:
        rows_h = []
    if not rows_h:
        _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!A1:H1", valueInputOption="USER_ENTERED", body={"values": [["ID_Post", "Fecha_Programada", "Titulo", "Estrategia", "Views_Story", "Reach_Story", "Shares_Story", "ID_Story_Meta"]]}))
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
            _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!E{fila_upd}:H{fila_upd}", valueInputOption="USER_ENTERED", body={"values": [[vw, rc, sh, sid]]}))
        else:
            _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!A:H", valueInputOption="USER_ENTERED", body={"values": [["STORY_IG", f_es, "Story activa", "Captura 24h", vw, rc, sh, sid]]}))
        capturadas.append({"id_story": sid, "fecha": f_es, "views": vw, "reach": rc, "shares": sh})
    return capturadas


def actualizar_y_analizar_trial_reels_lab() -> list[dict]:
    try:
        rows = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Trial_Reels_Lab'!A1:M")).get("values", [])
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
            _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Trial_Reels_Lab'!G{idx}:L{idx}", valueInputOption="USER_ENTERED", body={"values": [[views, reach, avg_w, skip_r, saved, shares]]}))
        except Exception:
            pass
        resultados.append({"cofradia": r[2] if len(r) > 2 else "", "gancho": r[4] if len(r) > 4 else "", "views": views, "reach": reach, "avg_watch_ms": avg_w, "skip_rate": skip_r, "saved": saved, "shares": shares})
    return resultados


def _auditar_seo_caption(caption: str) -> dict:
    lineas = [l.strip() for l in (caption or "").splitlines() if l.strip()]
    l1 = lineas[0] if lineas else ""
    tags = re.findall(r"#\w+", caption or "")
    cap_low = (caption or "").lower()
    score_h = anti_slop_es.auditar_texto_es(caption, contexto="ig")["score"] if (anti_slop_es is not None and caption) else 0
    return {
        "hook_l1_chars": len(l1), "hook_ok": 12 <= len(l1) <= 105,
        "hashtags_count": len(tags), "hashtags_ok": 3 <= len(tags) <= 5,
        "tiene_cta": any(k in cap_low for k in ("comparte", "envía", "envia", "dm", "whatsapp", "archivo")),
        "score_humano": score_h,
        "gancho": " / ".join(lineas[:2])[:140],
    }


def _normalizar_fecha_dmy(fecha_txt: str) -> str:
    partes = str(fecha_txt or "").strip().split("/")
    return f"{int(partes[0])}/{int(partes[1])}/{int(partes[2])}" if len(partes) == 3 and all(p.isdigit() for p in partes) else str(fecha_txt or "").strip()


def leer_agenda_y_stories_recientes(ahora_es: datetime) -> dict:
    hoy_str, hoy_norm = ahora_es.strftime("%d/%m/%Y"), f"{ahora_es.day}/{ahora_es.month}/{ahora_es.year}"
    posts_hoy, prox_muro, ult_stories = [], [], []
    try:
        for r in _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Programadas_IG'!A2:I")).get("values", []):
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
        for r in _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!A2:G")).get("values", [])[-7:]:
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
            return f"{int(m2.group(1)):02d}:15"
    for h_str, cnt, _ in (ranking_horas or []):
        m3 = re.match(r"(\d{1,2})", str(h_str))
        if m3 and 10 <= int(m3.group(1)) <= 22 and cnt >= 2:
            return f"{int(m3.group(1)):02d}:30"
    return "20:30"


def _unir_lista_segura(val, sep: str = ", ") -> str:
    if isinstance(val, (list, tuple, set)):
        return sep.join(str(x).strip() for x in val if x is not None and str(x).strip())
    return str(val or "").strip()


def _guardar_feedback_auto_loop(ahora_es: str, subfmt: str, hora_es: str, dias: list, kw_seo: str, inf_copy: dict, inf_estr: dict, dms_1k: float, fols_1k: float, score_top: float):
    """Cierra el bucle automejorable: deja reglas estructuradas vivas que reels_maker.py lee antes de escribir cada guion."""
    asegurar_pestana(PESTANA_FEEDBACK_AUTO)
    ganchos_json = json.dumps(inf_copy.get("5_ganchos_recomendados") or [], ensure_ascii=False)
    evitar_txt = _unir_lista_segura(inf_estr.get("que_corregir") or [], " | ")
    potenciar_txt = _unir_lista_segura(inf_estr.get("que_potenciar") or [], " | ")
    filas = [
        ["Fecha_ES", "Subformato_Lider", "Mejor_Hora_ES", "Mejores_Dias", "Keywords_SEO", "Ganchos_Ganadores_JSON", "Que_Potenciar", "Que_Evitar", "DMs_Por_1K_Reach", "Follows_Por_1K_Reach", "Score_Humano_Top"],
        [ahora_es, subfmt, hora_es, _unir_lista_segura(dias, ", "), kw_seo, ganchos_json, potenciar_txt, evitar_txt, dms_1k, fols_1k, score_top],
    ]
    escribir_hoja(PESTANA_FEEDBACK_AUTO, filas)


def main():
    global META_GRAPH_VERSION
    print("==========================================================")
    print("  AUDITORÍA PROFUNDA IG v3 (Z.AI + ANTI-SLOP + BUCLE AUTO)")
    print("==========================================================")

    META_GRAPH_VERSION = meta_api.resolver_version_meta(META_IG_ID, META_TOKEN, sheets_svc, SHEET_ID)
    perfil = meta_get(META_IG_ID, {"fields": "id,username,name,biography,followers_count,follows_count,media_count"})
    if "error" in perfil:
        raise RuntimeError(f"Error conectando con Meta: {perfil['error']}")

    username, seguidores, bio = perfil.get("username", ""), perfil.get("followers_count", 0), perfil.get("biography", "")
    cuenta_28d = extraer_metricas_cuenta_28d()
    stories_vivas = extraer_y_guardar_stories_vivas()
    trial_lab = actualizar_y_analizar_trial_reels_lab()
    meta_por_post, meta_por_cap, dms_por_post = construir_cruce_sheets_y_dms()

    media_resp = meta_get(f"{META_IG_ID}/media", {"fields": "id,caption,media_type,media_product_type,media_url,thumbnail_url,timestamp,like_count,comments_count,permalink", "limit": 50})
    if "error" in media_resp:
        raise RuntimeError(f"Error leyendo publicaciones: {media_resp['error']}")
    posts_raw = media_resp.get("data", [])
    if not posts_raw:
        return

    ahora_es_dt = datetime.now(TZ_ES)
    aviso_error, posts_procesados, visitas_perfil_posts = [], [], 0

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
        follows_post, prof_vis_post = int(ins.get("follows", 0) or 0), int(ins.get("profile_visits", 0) or 0)
        if (ahora_es_dt - dt_es).days <= 28:
            visitas_perfil_posts += prof_vis_post

        cap_full = (p.get("caption") or "").strip()
        seo_diag = _auditar_seo_caption(cap_full)
        info_sh = meta_por_post.get(p["id"]) or meta_por_cap.get(_norm_cap_cruce(cap_full)) or {}
        collabs_meta = obtener_colaboradores_reales_meta(p["id"]) if m_prod != "STORY" else []
        dms_p = dms_por_post.get(p["id"], 0)

        posts_procesados.append({
            "id": p["id"], "fecha_es": dt_es.strftime("%d/%m/%Y"), "dia": DIAS_ES[dt_es.weekday()],
            "hora_es": dt_es.strftime("%H:%M"), "hora_int": dt_es.hour, "edad_horas": round(edad_horas, 1),
            "formato": m_prod or m_type, "subformato": info_sh.get("subformato", m_prod or m_type),
            "cofradia": info_sh.get("cofradia", ""), "dms_archivo": dms_p,
            "dms_por_1k_reach": round((dms_p * 1000.0) / reach, 2) if reach > 0 else 0.0,
            "follows_por_1k_reach": round((follows_post * 1000.0) / reach, 2) if reach > 0 else 0.0,
            "views": views, "reach": reach, "saved": saved, "shares": shares,
            "reposts": reposts, "follows_post": follows_post, "profile_visits_post": prof_vis_post,
            "likes": likes, "comments": comments,
            "total_interactions": ins.get("total_interactions", likes + comments + saved + shares + reposts) or 0,
            "tasa_guardado": round((saved / reach) * 100, 2) if reach > 0 else 0.0,
            "tasa_viralidad": round((shares / reach) * 100, 2) if reach > 0 else 0.0,
            "tasa_eng": round(((ins.get("total_interactions", likes + comments + saved + shares + reposts) or 0) / reach) * 100, 2) if reach > 0 else 0.0,
            "avg_watch_ms": ins.get("ig_reels_avg_watch_time", ""), "skip_rate": ins.get("reels_skip_rate", ""),
            "gancho": seo_diag["gancho"], "caption_completo": cap_full[:950],
            "hook_l1_chars": seo_diag["hook_l1_chars"], "hashtags_count": seo_diag["hashtags_count"],
            "tiene_cta": "SI" if seo_diag["tiene_cta"] else "NO", "score_humano": seo_diag["score_humano"],
            "url": p.get("permalink", ""), "media_url": p.get("media_url", ""), "thumb_url": p.get("thumbnail_url", ""),
            "tiene_collab": any(c["status"].lower() == "accepted" for c in collabs_meta),
        })

    cab_metricas = [
        "ID_Post", "Fecha_ES", "Dia", "Hora_ES", "Formato", "Views", "Reach", "Saved", "Shares",
        "Likes", "Comments", "Total_Interacciones", "Tasa_Guardado_%", "Tasa_Compartidos_%",
        "Engagement_Alcance_%", "Reel_AvgWatch_ms", "Reel_Skip_Rate", "Gancho_Inicio", "Permalink",
        "Hook_L1_Chars", "Hashtags_Count", "Tiene_CTA_Envio", "Reposts", "Subformato_Real",
        "DMs_Archivo", "Tiene_Collab", "Follows_Post", "Profile_Visits_Post",
    ]
    escribir_hoja(PESTANA_METRICAS, [cab_metricas] + [
        [it["id"], it["fecha_es"], it["dia"], it["hora_es"], it["formato"], it["views"], it["reach"], it["saved"], it["shares"], it["likes"], it["comments"], it["total_interactions"], it["tasa_guardado"], it["tasa_viralidad"], it["tasa_eng"], it["avg_watch_ms"], it["skip_rate"], it["gancho"], it["url"], it["hook_l1_chars"], it["hashtags_count"], it["tiene_cta"], it["reposts"], it["subformato"], it["dms_archivo"], "SI" if it["tiene_collab"] else "NO", it["follows_post"], it["profile_visits_post"]]
        for it in posts_procesados
    ])

    posts_maduros = [p for p in posts_procesados if p["edad_horas"] >= 30.0] or posts_procesados
    n = len(posts_maduros)
    posts_con_reach = [p for p in posts_maduros if p["reach"] > 0]
    tot_reach_m = sum(p["reach"] for p in posts_con_reach) or 1
    dms_1k_glob = round((sum(p["dms_archivo"] for p in posts_con_reach) * 1000.0) / tot_reach_m, 2)
    fols_1k_glob = round((sum(p["follows_post"] for p in posts_con_reach) * 1000.0) / tot_reach_m, 2)

    prom_reach = round(sum(p["reach"] for p in posts_maduros) / n, 1)
    prom_views = round(sum(p["views"] for p in posts_maduros) / n, 1)
    prom_saved = round(sum(p["saved"] for p in posts_maduros) / n, 1)
    prom_shares = round(sum(p["shares"] for p in posts_maduros) / n, 1)
    prom_tasa_guard = round(sum(p["tasa_guardado"] for p in posts_con_reach) / len(posts_con_reach), 2) if posts_con_reach else 0.0
    prom_tasa_vir = round(sum(p["tasa_viralidad"] for p in posts_con_reach) / len(posts_con_reach), 2) if posts_con_reach else 0.0

    scores_tot = [p["reach"] + (p["saved"] * 12) + ((p["shares"] + p["reposts"]) * 22) + (p["comments"] * 8) + (p["dms_archivo"] * 25) + (p["follows_post"] * 35) for p in posts_maduros]
    media_global = (sum(scores_tot) / len(scores_tot)) if scores_tot else 100.0
    por_dia, por_hora, por_formato, por_subfmt, por_cof = {}, {}, {}, {}, {}
    reach_collab, reach_no_collab = [], []
    for p, sc in zip(posts_maduros, scores_tot):
        por_dia.setdefault(p["dia"], []).append(sc)
        if 9 <= p["hora_int"] <= 23:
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
    efecto_collab = f"Con Collab ({len(reach_collab)}): {avg_c} reach vs Sin Collab ({len(reach_no_collab)}): {avg_nc} reach" + (f" (x{round(avg_c / avg_nc, 2)})" if (avg_c and avg_nc) else "")

    top_dms = sorted([p for p in posts_procesados if p["dms_archivo"] > 0], key=lambda x: x["dms_archivo"], reverse=True)[:4]
    top_dms_str = ", ".join(f"{p['cofradia'] or p['gancho'][:28]} ({p['dms_archivo']} DMs)" for p in top_dms) or "Acumulando registros"

    hoy_solo_fecha = ahora_es_dt.strftime("%d/%m/%Y")
    tendencia_7d = registrar_y_leer_tendencia_7d(hoy_solo_fecha, seguidores, cuenta_28d, prom_tasa_guard, prom_tasa_vir)
    subformato_lider = ranking_subformatos[0][0] if ranking_subformatos else (ranking_formatos[0][0] if ranking_formatos else "-")
    formato_top_no_seg = max(cuenta_28d["views_por_formato"].items(), key=lambda x: x[1])[0] if cuenta_28d["views_por_formato"] else subformato_lider

    ordenados_valor = sorted(posts_maduros, key=lambda p: (p["saved"] * 12 + (p["shares"] + p["reposts"]) * 22 + p["reach"] * 0.25 + p["comments"] * 8 + p["dms_archivo"] * 25 + p["follows_post"] * 35), reverse=True)
    top_5 = ordenados_valor[:5]
    bottom_5 = ordenados_valor[-5:] if len(ordenados_valor) >= 10 else ordenados_valor[-3:]
    score_top = round(sum(p["score_humano"] for p in top_5) / max(1, len(top_5)), 1)

    for p_ext in top_5[:3] + bottom_5[:3]:
        if p_ext.get("comments", 0) > 0:
            p_ext["comentarios_reales"] = obtener_comentarios_post(p_ext["id"], limit=12)

    collage_jpg = _construir_collage_top_vs_peores(top_5, bottom_5)

    comp_subfmt = {}
    for p in posts_maduros:
        c = comp_subfmt.setdefault(p["subformato"], {"n": 0, "reach": 0, "views": 0, "saved": 0, "shares": 0, "dms": 0, "follows": 0, "watch_s": [], "skip": []})
        c["n"] += 1
        c["reach"] += p["reach"]
        c["views"] += p["views"]
        c["saved"] += p["saved"]
        c["shares"] += p["shares"]
        c["dms"] += p["dms_archivo"]
        c["follows"] += p["follows_post"]
        if str(p["avg_watch_ms"]).isdigit():
            c["watch_s"].append(int(p["avg_watch_ms"]) / 1000.0)
        try:
            if p["skip_rate"] != "":
                c["skip"].append(float(p["skip_rate"]))
        except Exception:
            pass
    comparativa_tipos_reel = {
        sf: {
            "posts": c["n"], "media_views": round(c["views"] / c["n"]),
            "media_guardados": round(c["saved"] / c["n"], 1), "media_compartidos": round(c["shares"] / c["n"], 1),
            "dms_por_1k_reach": round((c["dms"] * 1000.0) / max(1, c["reach"]), 2),
            "follows_por_1k_reach": round((c["follows"] * 1000.0) / max(1, c["reach"]), 2),
            "retencion_media_seg": round(sum(c["watch_s"]) / len(c["watch_s"]), 1) if c["watch_s"] else "-",
            "skip_rate_3s_pct": round(sum(c["skip"]) / len(c["skip"]), 1) if c["skip"] else "-",
        }
        for sf, c in comp_subfmt.items()
    }

    resumen_datos = {
        "cuenta": f"@{username}", "seguidores": seguidores, "tendencia_7d": tendencia_7d,
        "ultimos_28_dias": cuenta_28d, "efecto_colaboradores": efecto_collab,
        "dms_por_1k_reach": dms_1k_glob, "follows_por_1k_reach": fols_1k_glob,
        "ranking_dias_bayesiano_es": ranking_dias, "ranking_horas_publicacion_es": ranking_horas,
        "varianza_horaria_baja": len(por_hora) <= 2,
        "curva_online_followers_es": cuenta_28d["curva_horaria_audiencia_es"],
        "mejor_hora_online_por_dia_es": cuenta_28d["mejor_hora_por_dia_es"],
        "ranking_subformatos_reales": ranking_subformatos, "ranking_cofradias": ranking_cofradias,
        "comparativa_exacta_tipos_reel": comparativa_tipos_reel,
    }

    inf_algoritmo = llamar_ia_texto(
        f"""Eres Analista Senior del Algoritmo de Instagram 2026 (@{username}, España).
Mira 'curva_online_followers_es', 'dms_por_1k_reach', 'follows_por_1k_reach' y 'skip_rate_3s_pct'.
Si 'varianza_horaria_baja' es true, NO repitas ciegamente la hora habitual: elige según audiencia conectada real en España.
Datos: {json.dumps(resumen_datos, ensure_ascii=False)}
SOLO JSON: {{"nota_salud_cuenta":8,"cuello_botella":"...","mejores_dias":["..."],"mejor_hora_es":"HH:MM","franja_test_alternativa":"HH:MM y motivo","analisis_formatos":"...","metricas_clave":"..."}}""",
        etiqueta_agente="Agente 1",
    ) or {"nota_salud_cuenta": 7, "cuello_botella": f"Reach no seguidores {cuenta_28d['reach_no_seg_pct']}%.", "mejores_dias": [d[0] for d in ranking_dias[:4]], "mejor_hora_es": _sanear_hora_es_razonable("", cuenta_28d["mejores_horas_seguidores"], ranking_horas), "analisis_formatos": f"Subformato líder: {subformato_lider}.", "metricas_clave": f"Guardados {prom_tasa_guard}%, DMs/1K {dms_1k_glob}."}

    hora_final_es = _sanear_hora_es_razonable(inf_algoritmo.get("mejor_hora_es", ""), cuenta_28d["mejores_horas_seguidores"], ranking_horas)
    dias_finales = inf_algoritmo.get("mejores_dias") or [d[0] for d in ranking_dias[:4]]

    top_ag2 = [{k: v for k, v in p.items() if k not in ("media_url", "thumb_url", "gancho")} for p in top_5]
    bot_ag2 = [{k: v for k, v in p.items() if k not in ("media_url", "thumb_url", "gancho")} for p in bottom_5]
    inf_copy = llamar_ia_texto(
        f"""Eres Editor Jefe Visual, Social SEO y Retención para @lascorrelativasmurcianas (ciudades={cuenta_28d['top_ciudades']}, edades={cuenta_28d['top_edades']}).
ESTÁS VIENDO EL COLLAGE REAL: TOP 3 MEJORES POSTS (ARRIBA) vs 3 PEORES (ABAJO).
Analiza visualmente portadas, `score_humano`, comentarios reales, `dms_por_1k_reach` y `follows_por_1k_reach`:
{json.dumps({"top_5": top_ag2, "bottom": bot_ag2, "trial_lab": trial_lab}, ensure_ascii=False)[:11000]}
SOLO JSON: {{"por_que_funcionan_los_top":"...","por_que_fallan_los_peores":"...","palabras_clave_seo":["..."],"5_ganchos_recomendados":["..."]}}""",
        etiqueta_agente="Agente 2 (Visión)", img_jpg=collage_jpg,
    ) or {"por_que_funcionan_los_top": "Año exacto, cofradía de Murcia, portada contrastada y llamada a ARCHIVO.", "por_que_fallan_los_peores": "Ganchos lentos o portada poco legible.", "palabras_clave_seo": ["Semana Santa de Murcia", "Salzillo Murcia", "hemeroteca histórica Murcia", "cofradías Murcia capital", "archivo histórico Murcia"], "5_ganchos_recomendados": [p["gancho"][:95] for p in top_5 if p.get("gancho")][:5]}

    agenda_ctx = leer_agenda_y_stories_recientes(ahora_es_dt)
    ayer_es_str = (ahora_es_dt - timedelta(days=1)).strftime("%d/%m/%Y")
    hubo_story_ayer = any(ayer_es_str in str(s) for s in agenda_ctx["ultimas_stories"])

    inf_estratega = llamar_ia_texto(
        f"""Eres Estratega Jefe de Crecimiento Orgánico para @lascorrelativasmurcianas.
Tendencia 7d: {tendencia_7d}. Efecto Collabs: {efecto_collab}.
REGLA STORIES: Si ya hubo Story AYER ({ayer_es_str}), marca "publicar_story_hoy": false.
{json.dumps({"algoritmo": inf_algoritmo, "copy": inf_copy, "stories_vivas": stories_vivas, "agenda": agenda_ctx, "trial_lab": trial_lab}, ensure_ascii=False)}
SOLO JSON: {{"resumen_ejecutivo":"...","que_potenciar":["..."],"que_corregir":["..."],"plan_semanal":"...","publicar_story_hoy":true,"motivo_story_hoy":"...","frecuencia_stories_recomendada":"...","aprendizajes_trial_reels":"...","mejoras_auto_implantadas":"...","cambios_sugeridos_editor":"..."}}""",
        etiqueta_agente="Agente 3",
    ) or {"resumen_ejecutivo": f"Priorizar {subformato_lider} a las {hora_final_es}.", "que_potenciar": ["Colaboraciones con cofradías", "Ganchos <100 car."], "que_corregir": ["Evitar inicios lentos"], "plan_semanal": f"Alternar {subformato_lider} y MIXTO.", "publicar_story_hoy": (not hubo_story_ayer), "motivo_story_hoy": "No hubo Story ayer." if not hubo_story_ayer else "Descanso tras Story de ayer.", "frecuencia_stories_recomendada": "3-4 Stories/semana", "aprendizajes_trial_reels": "Pendiente.", "mejoras_auto_implantadas": f"Horario {hora_final_es} y bucle Feedback_IG_Auto.", "cambios_sugeridos_editor": "Seguir usando portadas de Reel."}

    top_followers = sorted([p for p in posts_procesados if p["follows_post"] > 0], key=lambda x: x["follows_post"], reverse=True)[:3]
    top_fol_str = ", ".join(f"{p['cofradia'] or p['gancho'][:25]} (+{p['follows_post']} seg)" for p in top_followers) or "Calculando"
    inf_conversion = llamar_ia_texto(
        f"""Eres Especialista en Conversión IG 2026 para @lascorrelativasmurcianas.
Bio: '{bio}' | Seguidores: {seguidores} | Neto 28d: {cuenta_28d['neto_seguidores_28d']:+d} | DMs/1K: {dms_1k_glob} | Follows/1K: {fols_1k_glob} | Top seguidores: {top_fol_str} | Collabs: {efecto_collab}.
SOLO JSON: {{"diagnostico_conversion":"...","mejora_bio_sugerida":"..."}}""",
        etiqueta_agente="Agente 4",
    ) or {"diagnostico_conversion": f"{efecto_collab}. DMs/1K: {dms_1k_glob}, Follows/1K: {fols_1k_glob}.", "mejora_bio_sugerida": "Línea 1: Archivo histórico inédito de Murcia y Semana Santa (comenta ARCHIVO)."}

    ahora_es = ahora_es_dt.strftime("%d/%m/%Y %H:%M")
    kw_seo = _unir_lista_segura(inf_copy.get("palabras_clave_seo", []), ", ") or "Semana Santa de Murcia, Salzillo Murcia, hemeroteca histórica Murcia"
    _guardar_feedback_auto_loop(ahora_es, subformato_lider, hora_final_es, dias_finales, kw_seo, inf_copy, inf_estratega, dms_1k_glob, fols_1k_glob, score_top)

    no_seg_str = f"{cuenta_28d['no_seguidores_pct']}% views ({cuenta_28d['views_no_seguidores']})" if (cuenta_28d["views_no_seguidores"] or cuenta_28d["views_seguidores"]) else "-"
    reach_no_seg_str = f"{cuenta_28d['reach_no_seg_pct']}% cuentas ({cuenta_28d['reach_no_seguidores']})" if (cuenta_28d["reach_no_seg_pct"] or cuenta_28d["reach_seguidores"]) else "-"
    fu_str = f"Altas: +{cuenta_28d['altas_seguidores_28d']} | Bajas: -{cuenta_28d['bajas_seguidores_28d']} (Neto: {cuenta_28d['neto_seguidores_28d']:+d})"
    taps_rep_str = f"{cuenta_28d['profile_links_taps_28d']} toques enlace / {cuenta_28d['reposts_28d']} reposts"
    curva_str = " | ".join(f"{k}:{v}" for k, v in cuenta_28d["curva_horaria_audiencia_es"].items()) or "Sin datos (<100 seg.)"
    franja_test = str(inf_algoritmo.get("franja_test_alternativa") or "")

    filas_aud = [
        ["AUDITORÍA ESPECIALIZADA DE INSTAGRAM", f"@{username}", "Actualizado (ES)", ahora_es],
        ["Publicar Story hoy (SI/NO)", "SI" if inf_estratega.get("publicar_story_hoy") else "NO", "Fecha decisión Story", hoy_solo_fecha],
        ["Motivo decisión Story hoy", inf_estratega.get("motivo_story_hoy", ""), "Frecuencia Stories recomendada", inf_estratega.get("frecuencia_stories_recomendada", "")],
        ["Seguidores", seguidores, "Posts Auditados (>=30h)", f"{n} (de {len(posts_procesados)})"],
        ["Altas / Bajas Seguidores 28d", fu_str, "Toques Enlace / Reposts 28d", taps_rep_str],
        ["Tendencia vs hace 7d", tendencia_7d, "Subformato Líder Real", subformato_lider],
        ["Alcance 28 días", cuenta_28d["alcance_28d"], "Visualizaciones (Views) 28 días", cuenta_28d["views_28d"]],
        ["Visitas Perfil 28d", visitas_perfil_posts + cuenta_28d["profile_links_taps_28d"], "Cuentas Interactuaron 28d", cuenta_28d["cuentas_interactuaron_28d"]],
        ["Alcance Único No Seguidores", reach_no_seg_str, "Formato top No Seguidores", formato_top_no_seg],
        ["Alcance No Seguidores %", no_seg_str, "Top Posts Seguidores Nuevos", top_fol_str],
        ["Efecto Colaboradores", efecto_collab, "Top DMs ARCHIVO", top_dms_str],
        ["Top Ciudades Seguidores", ", ".join(cuenta_28d["top_ciudades"]) or "Calculando", "Edades Seguidores", ", ".join(cuenta_28d["top_edades"]) or "Calculando"],
        ["Stories Vivas (24h)", ", ".join(f"{s['views']}v/{s['reach']}r" for s in stories_vivas) or "Ninguna <24h", "Nota Salud (1-10)", inf_algoritmo.get("nota_salud_cuenta", "-")],
        ["Media Reach / Post", prom_reach, "Media Views / Post", prom_views],
        ["Media Guardados / Post", prom_saved, "Tasa Guardados %", f"{prom_tasa_guard}%"],
        ["Media Compartidos / Post", prom_shares, "Tasa Viralidad %", f"{prom_tasa_vir}%"],
        ["Horas Seguidores Activos", ", ".join(cuenta_28d["mejores_horas_seguidores"]) or "Calculando", "Curva Horaria Audiencia (ES)", curva_str],
        ["", "", "", ""],
        ["AGENTE 1: ALGORITMO, SUBFORMATOS Y HORARIOS", "", "", ""],
        ["Cuello de botella actual", inf_algoritmo.get("cuello_botella", ""), "", ""],
        ["Mejores días reales (ES)", _unir_lista_segura(dias_finales, ", "), "Mejor hora real (ES)", hora_final_es],
        ["Análisis de formatos", inf_algoritmo.get("analisis_formatos", "") + (f" | Test hora: {franja_test}" if franja_test else ""), "", ""],
        ["Lectura Guardados / DMs 1K", f"{inf_algoritmo.get('metricas_clave', '')} | DMs/1K={dms_1k_glob} | Follows/1K={fols_1k_glob}", "", ""],
        ["", "", "", ""],
        ["AGENTE 2: EDITOR VISUAL, SEO, GANCHOS Y COPY", "", "", ""],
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
    print(f"-> Auditoría IG v3 guardada + bucle Feedback_IG_Auto | DMs/1K={dms_1k_glob} | Follows/1K={fols_1k_glob} | ScoreHumanoTop={score_top} | Hora ES: {hora_final_es}")


if __name__ == "__main__":
    main()