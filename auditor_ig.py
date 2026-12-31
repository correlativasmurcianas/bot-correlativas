from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import io
import json
import math
import os
import re
import statistics
import sys
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from PIL import Image, ImageDraw

from ecosistema_contratos import (
    DEFAULT_HTTP_USER_AGENT,
    abrir_url_segura,
    redactar_secretos,
    url_publica_segura,
)
import meta_api

ia_comite: Any = None
try:
    import ia_comite as _ia_comite

    ia_comite = _ia_comite
except Exception as e:
    print(f"   [auditor_ig L37] {type(e).__name__}: {str(e)[:60]}")

anti_slop_es: Any = None
try:
    import anti_slop_es as _anti_slop_es

    anti_slop_es = _anti_slop_es
except Exception as e:
    print(f"   [auditor_ig L45] {type(e).__name__}: {str(e)[:60]}")

if isinstance(sys.stdout, io.TextIOWrapper):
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
PESTANA_EXPERIMENTOS = "Experimentos_IG"
DIAS_ES = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]

_META_VER_LOCK = threading.Lock()
_META_SEMAPHORE = threading.BoundedSemaphore(5)
_THUMB_CACHE_LOCK = threading.Lock()
_THUMB_CACHE: dict[str, bytes] = {}
_MAX_THUMB_BYTES = 8_000_000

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
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
sheets_svc: Any = build("sheets", "v4", credentials=creds, cache_discovery=False)


def _sheets_exec(req: Any) -> Any:
    for intento in range(4):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 3:
                time.sleep(8 * (intento + 1))
                continue
            raise
    return {}


def meta_get(endpoint: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    global META_GRAPH_VERSION
    for intento in range(2):
        with _META_VER_LOCK:
            ver_actual = META_GRAPH_VERSION
        url = meta_api.meta_url(endpoint, ver_actual)
        q: dict[str, Any] = dict(params or {})
        q["access_token"] = META_TOKEN
        status_code = 0
        try:
            with _META_SEMAPHORE:
                r = cffi_requests.get(url, params=q, timeout=14)
            status_code = int(getattr(r, "status_code", 0) or 0)
            data = r.json()
        except Exception as e:
            if intento == 0:
                time.sleep(1.5)
                continue
            return {"error": {"message": f"Error Meta API: {redactar_secretos(str(e))[:160]}"}}

        if isinstance(data, dict) and meta_api.es_error_version_obsoleta(data) and intento == 0:
            nueva_ver = meta_api.resolver_version_meta(META_IG_ID, META_TOKEN, sheets_svc, SHEET_ID, forzar_probe=True)
            with _META_VER_LOCK:
                META_GRAPH_VERSION = nueva_ver
            continue
        if isinstance(data, dict) and "error" in data and status_code in (429, 500, 502, 503) and intento == 0:
            time.sleep(2.0)
            continue
        return data if isinstance(data, dict) else {"error": {"message": "Respuesta Meta no JSON"}}
    return {"error": {"message": "Fallo tras reintento Meta API"}}


def asegurar_pestana(nombre: str) -> None:
    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    sheets_raw = meta.get("sheets", []) if isinstance(meta, dict) else []
    existentes = {
        str(s["properties"]["title"])
        for s in sheets_raw
        if isinstance(s, dict) and isinstance(s.get("properties"), dict) and s["properties"].get("title")
    }
    if nombre not in existentes:
        _sheets_exec(
            sheets_svc.spreadsheets().batchUpdate(
                spreadsheetId=SHEET_ID,
                body={"requests": [{"addSheet": {"properties": {"title": nombre}}}]},
            )
        )


def _sanear_celda_aud(v: object) -> Any:
    if v is None:
        return ""
    if isinstance(v, (list, tuple, set)):
        return " | ".join(str(x).strip() for x in v if x is not None and str(x).strip())
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    return v if isinstance(v, (int, float, bool)) else str(v)


def escribir_hoja(nombre_pestana: str, filas: list[list[Any]]) -> None:
    asegurar_pestana(nombre_pestana)
    if filas:
        filas_limpias = [[_sanear_celda_aud(c) for c in fila] for fila in filas]
        resp_prev = _sheets_exec(
            sheets_svc.spreadsheets().values().get(
                spreadsheetId=SHEET_ID, range=f"'{nombre_pestana}'!A:A"
            )
        )
        prev_vals = resp_prev.get("values", []) if isinstance(resp_prev, dict) else []
        prev_n = len(prev_vals)
        _sheets_exec(
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{nombre_pestana}'!A1",
                valueInputOption="RAW",
                body={"values": filas_limpias},
            )
        )
        if prev_n > len(filas_limpias):
            _sheets_exec(
                sheets_svc.spreadsheets().values().clear(
                    spreadsheetId=SHEET_ID,
                    range=f"'{nombre_pestana}'!A{len(filas_limpias) + 1}:Z{prev_n}",
                )
            )


def llamar_ia_texto(
    prompt: str,
    etiqueta_agente: str = "Agente",
    img_jpg: bytes = b"",
    tarea: str = "auditar",
    nivel_razonamiento: str = "LOW",
    claves_requeridas: tuple[str, ...] = (),
    max_tokens: int = 1200,
) -> dict[str, Any] | None:
    if ia_comite is None:
        return None
    if img_jpg:
        res = ia_comite.analizar_documento_multimotor(
            img_jpg, "image/jpeg", prompt,
            max_seg=85, max_tokens=max_tokens, tarea=tarea,
            nivel_razonamiento=nivel_razonamiento, claves_requeridas=claves_requeridas,
        )
    else:
        res = ia_comite.analizar_texto_multimotor(
            prompt,
            max_seg=65, max_tokens=max_tokens, tarea=tarea,
            nivel_razonamiento=nivel_razonamiento, claves_requeridas=claves_requeridas,
        )
    if isinstance(res, dict):
        prov = ia_comite.obtener_ultimo_proveedor() or "cascada"
        print(f"   ✓ [{etiqueta_agente}] Respondido por {prov}" + (" [VISIÓN]" if img_jpg else ""))
        return res
    print(f"   ⚠️ [{etiqueta_agente}] Sin respuesta IA; activando respaldo determinista.")
    return None


def consultar_cuota_publicacion_ig() -> str:
    r = meta_get(f"{META_IG_ID}/content_publishing_limit", {"fields": "quota_usage,config"})
    if "error" in r:
        err = r["error"]
        msg = err.get("message", "") if isinstance(err, dict) else str(err)
        return f"No disponible ({str(msg)[:60]})"
    data = r.get("data")
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        return "Sin datos"
    row = data[0]
    usado = int(row.get("quota_usage") or 0)
    cfg = row.get("config")
    total = int((cfg.get("quota_total") if isinstance(cfg, dict) else None) or 50)
    libre = max(0, total - usado)
    return f"{usado}/{total} usados ({libre} libres en 24h)" + (" ⚠️ BAJA" if libre < 5 else "")


def obtener_colaboradores_reales_meta(media_id: str) -> list[dict[str, str]]:
    res = meta_get(f"{media_id}/collaborators")
    if "error" in res:
        return []
    items = res.get("data")
    if not isinstance(items, list):
        return []
    return [
        {"username": str(c.get("username") or "").strip(), "status": str(c.get("invite_status") or "").strip()}
        for c in items
        if isinstance(c, dict) and c.get("username")
    ]


def obtener_comentarios_post(media_id: str, limit: int = 15) -> list[str]:
    res = meta_get(f"{media_id}/comments", {"fields": "text,username", "limit": limit})
    items = res.get("data")
    if not isinstance(items, list):
        return []
    out: list[str] = []
    for c in items:
        if not isinstance(c, dict):
            continue
        u = str(c.get("username") or "").lower()
        t = re.sub(r"\s+", " ", str(c.get("text") or "")).strip()
        if not t or "correlativas" in u:
            continue
        if re.fullmatch(r"[\W_]*(archivo|documentos?|original|pdf)[\W_]*", t.lower()):
            continue
        out.append(f"@{u or 'usuario'}: {t[:140]}")
    return out[:6]


def _extraer_valores_insights(resp: dict[str, Any]) -> dict[str, Any]:
    datos: dict[str, Any] = {}
    items = resp.get("data")
    if not isinstance(items, list):
        return datos
    for item in items:
        if not isinstance(item, dict):
            continue
        name, vals = item.get("name"), item.get("values")
        if name and isinstance(vals, list) and vals and isinstance(vals[0], dict):
            datos[str(name)] = vals[0].get("value", 0)
    return datos


def extraer_insights_post(
    media_id: str, media_product_type: str, aviso_error_insights: list[str], err_lock: threading.Lock
) -> dict[str, Any]:
    res = meta_get(f"{media_id}/insights", {"metric": "views,reach,saved,shares,likes,comments,total_interactions,reposts"})
    if "error" in res:
        res = meta_get(f"{media_id}/insights", {"metric": "views,reach,saved,shares,likes,comments,total_interactions"})
    if "error" in res:
        with err_lock:
            if not aviso_error_insights:
                err_obj = res["error"]
                aviso_error_insights.append(str(err_obj.get("message", "") if isinstance(err_obj, dict) else err_obj)[:160])
        res = meta_get(f"{media_id}/insights", {"metric": "reach,saved,shares,total_interactions"})

    datos = _extraer_valores_insights(res)

    rx_batch = meta_get(f"{media_id}/insights", {"metric": "viewers,follows,profile_visits"})
    if "error" not in rx_batch:
        datos.update(_extraer_valores_insights(rx_batch))
    else:
        for m_ex in ("follows", "profile_visits"):
            rx = meta_get(f"{media_id}/insights", {"metric": m_ex})
            if "error" not in rx:
                datos.update(_extraer_valores_insights(rx))

    if media_product_type == "REELS":
        res_r = meta_get(f"{media_id}/insights", {"metric": "ig_reels_avg_watch_time,reels_skip_rate,ig_reels_video_view_total_time"})
        if "error" in res_r:
            res_r = meta_get(f"{media_id}/insights", {"metric": "ig_reels_avg_watch_time,reels_skip_rate"})
        datos.update(_extraer_valores_insights(res_r))
    return datos


def extraer_metricas_cuenta_28d() -> dict[str, Any]:
    ahora = int(time.time())
    hace_28d = ahora - (28 * 86400)
    resumen: dict[str, Any] = {
        "alcance_28d": 0, "views_28d": 0, "viewers_28d": 0, "total_views_28d": 0,
        "cuentas_interactuaron_28d": 0, "profile_links_taps_28d": 0, "reposts_28d": 0,
        "active_followers_ultimo": 0,
        "altas_seguidores_28d": 0, "bajas_seguidores_28d": 0, "neto_seguidores_28d": 0,
        "mejores_horas_seguidores": [], "curva_horaria_audiencia_es": {},
        "mejor_hora_por_dia_es": {}, "views_seguidores": 0, "views_no_seguidores": 0,
        "no_seguidores_pct": 0.0, "reach_seguidores": 0, "reach_no_seguidores": 0,
        "reach_no_seg_pct": 0.0, "views_por_formato": {}, "top_ciudades": [], "top_edades": [],
    }

    r_reach = meta_get(f"{META_IG_ID}/insights", {"metric": "reach", "period": "day", "since": hace_28d, "until": ahora})
    if "error" not in r_reach:
        for item in (r_reach.get("data") or []):
            if isinstance(item, dict) and item.get("name") == "reach":
                resumen["alcance_28d"] = sum(int(v.get("value", 0) or 0) for v in (item.get("values") or []) if isinstance(v, dict))

    r_tot = meta_get(
        f"{META_IG_ID}/insights",
        {"metric": "views,accounts_engaged", "metric_type": "total_value", "period": "day", "since": hace_28d, "until": ahora},
    )
    if "error" not in r_tot:
        for item in (r_tot.get("data") or []):
            if not isinstance(item, dict):
                continue
            n = item.get("name")
            tv_obj = item.get("total_value")
            tv = int(tv_obj.get("value", 0) or 0) if isinstance(tv_obj, dict) else 0
            if n == "views":
                resumen["views_28d"] = tv
            elif n == "accounts_engaged":
                resumen["cuentas_interactuaron_28d"] = tv

    for m_name, dest_key in (
        ("profile_links_taps", "profile_links_taps_28d"),
        ("reposts", "reposts_28d"),
        ("viewers", "viewers_28d"),
        ("total_views", "total_views_28d"),
    ):
        rm = meta_get(f"{META_IG_ID}/insights", {"metric": m_name, "metric_type": "total_value", "period": "day", "since": hace_28d, "until": ahora})
        if "error" not in rm:
            for item in (rm.get("data") or []):
                if isinstance(item, dict) and item.get("name") == m_name:
                    tv_obj = item.get("total_value")
                    resumen[dest_key] = int((tv_obj.get("value", 0) if isinstance(tv_obj, dict) else 0) or 0)

    r_af = meta_get(f"{META_IG_ID}/insights", {"metric": "active_follower_count", "period": "day", "since": ahora - 7 * 86400, "until": ahora})
    if "error" not in r_af:
        for item in (r_af.get("data") or []):
            if isinstance(item, dict):
                vals = item.get("values") or []
                if isinstance(vals, list) and vals and isinstance(vals[-1], dict):
                    resumen["active_followers_ultimo"] = int(vals[-1].get("value") or 0)

    for until_fu in (ahora, ahora - 2 * 86400):
        r_fu = meta_get(
            f"{META_IG_ID}/insights",
            {"metric": "follows_and_unfollows", "metric_type": "total_value", "breakdown": "follow_type", "period": "day", "since": hace_28d, "until": until_fu},
        )
        if "error" in r_fu:
            continue
        altas, bajas = 0, 0
        for item in (r_fu.get("data") or []):
            if not isinstance(item, dict):
                continue
            for bd in ((item.get("total_value") or {}).get("breakdowns") or []):
                if not isinstance(bd, dict):
                    continue
                for res in (bd.get("results") or []):
                    if not isinstance(res, dict):
                        continue
                    dims = [str(d).upper() for d in (res.get("dimension_values") or [])]
                    val = int(res.get("value") or 0)
                    if "NON_FOLLOWER" in dims:
                        bajas += val
                    elif "FOLLOWER" in dims:
                        altas += val
        if altas or bajas:
            resumen["altas_seguidores_28d"], resumen["bajas_seguidores_28d"], resumen["neto_seguidores_28d"] = altas, bajas, altas - bajas
            break

    for met_ft, k_seg, k_noseg, k_pct in (
        ("views", "views_seguidores", "views_no_seguidores", "no_seguidores_pct"),
        ("reach", "reach_seguidores", "reach_no_seguidores", "reach_no_seg_pct"),
    ):
        r_ft = meta_get(
            f"{META_IG_ID}/insights",
            {"metric": met_ft, "metric_type": "total_value", "breakdown": "follow_type", "period": "day", "since": hace_28d, "until": ahora},
        )
        if "error" in r_ft:
            continue
        for item in (r_ft.get("data") or []):
            if not isinstance(item, dict):
                continue
            for bd in ((item.get("total_value") or {}).get("breakdowns") or []):
                if not isinstance(bd, dict):
                    continue
                for res in (bd.get("results") or []):
                    if not isinstance(res, dict):
                        continue
                    dims = [str(d).upper() for d in (res.get("dimension_values") or [])]
                    val = int(res.get("value") or 0)
                    if "NON_FOLLOWER" in dims:
                        resumen[k_noseg] = int(resumen[k_noseg]) + val
                    elif "FOLLOWER" in dims:
                        resumen[k_seg] = int(resumen[k_seg]) + val
        tot_ft = int(resumen[k_seg]) + int(resumen[k_noseg])
        if tot_ft > 0:
            resumen[k_pct] = round((int(resumen[k_noseg]) / tot_ft) * 100, 1)

    r_fmt = meta_get(
        f"{META_IG_ID}/insights",
        {"metric": "views", "metric_type": "total_value", "breakdown": "media_product_type", "period": "day", "since": hace_28d, "until": ahora},
    )
    if "error" not in r_fmt:
        for item in (r_fmt.get("data") or []):
            if not isinstance(item, dict):
                continue
            for bd in ((item.get("total_value") or {}).get("breakdowns") or []):
                if not isinstance(bd, dict):
                    continue
                for res in (bd.get("results") or []):
                    if isinstance(res, dict):
                        dims = res.get("dimension_values") or []
                        if dims:
                            resumen["views_por_formato"][str(dims[0])] = int(res.get("value") or 0)

    for bd_dim, dest_list in (("city", "top_ciudades"), ("age", "top_edades")):
        r_dem = meta_get(
            f"{META_IG_ID}/insights",
            {"metric": "follower_demographics", "period": "lifetime", "metric_type": "total_value", "timeframe": "this_month", "breakdown": bd_dim},
        )
        if "error" in r_dem:
            continue
        pares: list[tuple[str, int]] = []
        for item in (r_dem.get("data") or []):
            if not isinstance(item, dict):
                continue
            for bd in ((item.get("total_value") or {}).get("breakdowns") or []):
                if not isinstance(bd, dict):
                    continue
                for res in (bd.get("results") or []):
                    if isinstance(res, dict):
                        dims, val = res.get("dimension_values") or [], int(res.get("value") or 0)
                        if dims and val > 0:
                            pares.append((str(dims[0]), val))
        pares.sort(key=lambda x: x[1], reverse=True)
        tot_d = sum(v for _, v in pares) or 1
        resumen[dest_list] = [f"{k} ({round(v * 100 / tot_d, 1)}%)" for k, v in pares[:5]]

    r_on = meta_get(f"{META_IG_ID}/insights", {"metric": "online_followers", "period": "lifetime", "since": hace_28d, "until": ahora})
    if "error" in r_on or not r_on.get("data"):
        r_on = meta_get(f"{META_IG_ID}/insights", {"metric": "online_followers", "period": "lifetime"})

    horas_sum: dict[int, int] = {}
    horas_cnt: dict[int, int] = {}
    por_dia_hora: dict[str, dict[int, list[int]]] = {}
    for item in (r_on.get("data") or []):
        if not isinstance(item, dict):
            continue
        for val_entry in (item.get("values") or []):
            if not isinstance(val_entry, dict):
                continue
            v_dict = val_entry.get("value")
            if not isinstance(v_dict, dict):
                continue
            try:
                base_date = (datetime.strptime(str(val_entry.get("end_time", "")), "%Y-%m-%dT%H:%M:%S%z").astimezone(TZ_META_PST) - timedelta(days=1)).date()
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


def construir_cruce_sheets_y_dms() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, int]]:
    mapa_modos_vid: dict[str, str] = {}
    mapa_dur_vid: dict[str, float] = {}
    dms_por_post: dict[str, int] = {}
    meta_por_post: dict[str, dict[str, Any]] = {}
    meta_por_cap: dict[str, dict[str, Any]] = {}
    try:
        resp_c = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Cola_Reels'!A2:R"))
        for rc in (resp_c.get("values", []) if isinstance(resp_c, dict) else []):
            if not isinstance(rc, list):
                continue
            modo_c = str(rc[1] if len(rc) > 1 else "CARRUSEL").upper()
            loc_c = str(rc[17] if len(rc) > 17 else "")
            dur_real = 0.0
            vid_raw = str(rc[13] if len(rc) > 13 else "")
            if vid_raw.startswith("{"):
                try:
                    j_v = json.loads(vid_raw)
                    if isinstance(j_v, dict):
                        dur_real = float(j_v.get("duracion_s") or j_v.get("duration_s") or 0.0)
                except Exception:
                    dur_real = 0.0
            if dur_real <= 0 and len(rc) > 16 and str(rc[16]).strip().startswith("{"):
                try:
                    j_q = json.loads(rc[16])
                    if isinstance(j_q, dict):
                        dur_real = float(j_q.get("duracion_real_s") or 0.0)
                except Exception:
                    dur_real = 0.0
            dur_est = dur_real if dur_real > 3.0 else (round(max(12.0, (len(loc_c.split()) / 2.55) + 1.8), 1) if len(loc_c.split()) >= 8 else 0.0)
            for vid in re.findall(r"[-\w]{25,}", vid_raw):
                mapa_modos_vid[vid] = modo_c
                if dur_est > 0:
                    mapa_dur_vid[vid] = dur_est
    except Exception as e:
        print(f"   [auditor_ig L553] {type(e).__name__}: {str(e)[:60]}")
    try:
        resp_d = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Historial_DM_Archivo'!A2:B"))
        for rd in (resp_d.get("values", []) if isinstance(resp_d, dict) else []):
            if isinstance(rd, list) and len(rd) >= 2 and rd[1]:
                pid = str(rd[1]).strip()
                dms_por_post[pid] = dms_por_post.get(pid, 0) + 1
    except Exception as e:
        print(f"   [auditor_ig L561] {type(e).__name__}: {str(e)[:60]}")
    try:
        resp_p = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Programadas_IG'!A2:K"))
        for rp in (resp_p.get("values", []) if isinstance(resp_p, dict) else []):
            if not isinstance(rp, list):
                continue
            if str(rp[8] if len(rp) > 8 else "").upper() not in ("PUBLICADO", "PUBLICADO_DIRECTO", "PROGRAMADO"):
                continue
            cof = re.sub(r"^(🎬 REEL|🧪 REEL TRIAL|🎭 MIXTO|📱 STORY)\s*:\s*", "", str(rp[1] if len(rp) > 1 else ""), flags=re.I).strip()
            raw_g, subfmt, es_trial, dur_est = str(rp[6] if len(rp) > 6 else ""), "CARRUSEL", False, 0.0
            if '"REEL"' in raw_g:
                vids = re.findall(r"[-\w]{25,}", raw_g)
                subfmt = next((f"REEL_{mapa_modos_vid[v]}" for v in vids if v in mapa_modos_vid), "REEL_ANIMADO")
                dur_est = next((mapa_dur_vid[v] for v in vids if v in mapa_dur_vid), 0.0)
                try:
                    parsed_g = json.loads(raw_g)
                    if isinstance(parsed_g, dict):
                        es_trial = bool(parsed_g.get("esTrial"))
                except Exception as e:
                    print(f"   [auditor_ig L580] {type(e).__name__}: {str(e)[:60]}")
            elif '"VIDEO"' in raw_g:
                subfmt = "MIXTO"
            coll = str(rp[10] if len(rp) > 10 else "").strip()
            info_obj: dict[str, Any] = {
                "cofradia": cof, "subformato": subfmt, "tiene_collab": bool(coll),
                "colaboradores": coll, "es_trial": es_trial, "duracion_est_s": dur_est,
            }
            pid = re.sub(r"^ID:\s*", "", str(rp[9] if len(rp) > 9 else ""), flags=re.I).strip()
            if pid and pid.isdigit():
                meta_por_post[pid] = info_obj
            cap_k = _norm_cap_cruce(str(rp[7] if len(rp) > 7 else ""))
            if len(cap_k) >= 18:
                meta_por_cap[cap_k] = info_obj
    except Exception as e:
        print(f"   [auditor_ig L595] {type(e).__name__}: {str(e)[:60]}")
    return meta_por_post, meta_por_cap, dms_por_post


def _descargar_miniatura(u: str) -> Image.Image | None:
    """Descarga miniatura con SSRF/DNS, MIME image/*, tope 8 MB y caché por URL."""
    url = str(u or "").strip()
    if not url or not url_publica_segura(url, verificar_dns=True):
        return None
    with _THUMB_CACHE_LOCK:
        cached = _THUMB_CACHE.get(url)
    if cached is not None:
        if not cached:
            return None
        try:
            with Image.open(io.BytesIO(cached)) as raw_c:
                return raw_c.convert("RGB").copy()
        except Exception:
            return None

    data = b""
    req = urllib.request.Request(  # noqa: S310
        url,
        headers={"User-Agent": DEFAULT_HTTP_USER_AGENT, "Accept": "image/*,*/*;q=0.8"},
        method="GET",
    )
    try:
        with abrir_url_segura(req, timeout_s=10.0, verificar_dns=True, permitir_redirects=True) as resp:
            if int(getattr(resp, "status", 0)) < 400:
                hdrs = getattr(resp, "headers", None)
                ct = str(hdrs.get("Content-Type") or "").split(";", 1)[0].strip().lower() if hdrs is not None else ""
                if not ct or ct.startswith("image/") or ct == "application/octet-stream":
                    buf = bytearray()
                    while True:
                        chunk = resp.read(131_072)
                        if not chunk:
                            break
                        buf.extend(chunk)
                        if len(buf) > _MAX_THUMB_BYTES:
                            buf.clear()
                            break
                    if len(buf) > 2000:
                        data = bytes(buf)
    except Exception:
        data = b""

    with _THUMB_CACHE_LOCK:
        if len(_THUMB_CACHE) < 120:
            _THUMB_CACHE[url] = data

    if not data:
        return None
    try:
        with Image.open(io.BytesIO(data)) as raw_im:
            return raw_im.convert("RGB").copy()
    except Exception:
        return None


def _recorte_3x4_centro(im: Image.Image, tw: int = 280, th: int = 373) -> Image.Image:
    w, h = im.size
    ratio_obj = tw / float(th)
    if (w / float(max(1, h))) > ratio_obj:
        nw = int(h * ratio_obj)
        x0 = (w - nw) // 2
        crop = im.crop((x0, 0, x0 + nw, h))
    else:
        nh = int(w / ratio_obj)
        y0 = (h - nh) // 2
        crop = im.crop((0, y0, w, y0 + nh))
    try:
        return crop.resize((tw, th), Image.Resampling.LANCZOS)
    finally:
        crop.close()


def _construir_grid_3x3_perfil(posts_recientes: list[dict[str, Any]]) -> tuple[bytes, int]:
    cw, ch = 280, 373
    lienzo = Image.new("RGB", (cw * 3 + 12, ch * 3 + 12), (245, 245, 245))
    cargadas = 0
    for idx, p in enumerate(posts_recientes[:9]):
        im = _descargar_miniatura(str(p.get("thumb_url") or p.get("media_url") or ""))
        if im is None:
            continue
        try:
            tile = _recorte_3x4_centro(im, cw, ch)
            try:
                col, row = idx % 3, idx // 3
                lienzo.paste(tile, (col * (cw + 6), row * (ch + 6)))
                cargadas += 1
            finally:
                tile.close()
        finally:
            im.close()
    with io.BytesIO() as buf:
        lienzo.save(buf, format="JPEG", quality=82)
        lienzo.close()
        return buf.getvalue(), cargadas


def _construir_collage_top_vs_peores(top_posts: list[dict[str, Any]], bottom_posts: list[dict[str, Any]]) -> tuple[bytes, int]:
    cel_w, cel_h = 340, 420
    lienzo = Image.new("RGB", (cel_w * 3, cel_h * 2 + 54), (24, 24, 24))
    draw = ImageDraw.Draw(lienzo)
    draw.rectangle([0, 0, cel_w * 3, 26], fill=(32, 92, 46))
    draw.text((12, 6), "FILA SUPERIOR: TOP 3 MEJORES (NORMALIZADO)", fill=(255, 255, 255))
    draw.rectangle([0, cel_h + 27, cel_w * 3, cel_h + 53], fill=(120, 30, 30))
    draw.text((12, cel_h + 33), "FILA INFERIOR: 3 PEORES (NORMALIZADO)", fill=(255, 255, 255))
    cargadas = 0

    def _pegar_fila(lista_p: list[dict[str, Any]], y_off: int, pref: str) -> None:
        nonlocal cargadas
        for idx, p in enumerate(lista_p[:3]):
            x_off = idx * cel_w
            im = _descargar_miniatura(str(p.get("thumb_url") or p.get("media_url") or ""))
            if im is not None:
                try:
                    im.thumbnail((cel_w - 8, cel_h - 32), Image.Resampling.LANCZOS)
                    lienzo.paste(im, (x_off + (cel_w - im.width) // 2, y_off + 28))
                    cargadas += 1
                finally:
                    im.close()
            else:
                draw.rectangle([x_off + 8, y_off + 32, x_off + cel_w - 8, y_off + cel_h - 8], outline=(100, 100, 100))
                draw.text((x_off + 80, y_off + 200), "CDN EXPIRADA", fill=(180, 180, 180))
            lbl = f"{pref}#{idx + 1} | {str(p.get('subformato', ''))[:12]} | R:{p.get('reach', 0)} S/1k:{p.get('saves_1k', 0)}"
            draw.rectangle([x_off, y_off, x_off + cel_w, y_off + 24], fill=(10, 10, 10))
            draw.text((x_off + 6, y_off + 5), lbl[:44], fill=(255, 220, 140))

    _pegar_fila(top_posts, 27, "TOP")
    _pegar_fila(bottom_posts, cel_h + 54, "PEOR")
    with io.BytesIO() as buf:
        lienzo.save(buf, format="JPEG", quality=82)
        lienzo.close()
        return buf.getvalue(), cargadas


def registrar_y_leer_tendencia_7d(
    hoy_solo_fecha: str, seguidores: int, cuenta_28d: dict[str, Any], prom_tasa_guard: float, prom_tasa_vir: float
) -> str:
    asegurar_pestana(PESTANA_HIST_AUD)
    try:
        resp_h = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_AUD}'!A1:K"))
        rows = resp_h.get("values", []) if isinstance(resp_h, dict) else []
    except Exception:
        rows = []
    cab = ["Fecha", "Seguidores", "Altas_28d", "Bajas_28d", "Alcance_28d", "Views_28d", "Reach_NoSeg_%", "Guardados_%", "Viralidad_%", "Reposts_28d", "Toques_Perfil_28d"]
    if not rows:
        _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_AUD}'!A1:K1", valueInputOption="USER_ENTERED", body={"values": [cab]}))
        rows = [cab]

    fila_hoy = [
        hoy_solo_fecha, seguidores, cuenta_28d["altas_seguidores_28d"], cuenta_28d["bajas_seguidores_28d"],
        cuenta_28d["alcance_28d"], cuenta_28d["views_28d"], cuenta_28d["reach_no_seg_pct"],
        prom_tasa_guard, prom_tasa_vir, cuenta_28d["reposts_28d"], cuenta_28d["profile_links_taps_28d"],
    ]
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
        return f"Vs {ref[0]}: Seguidores {seguidores - int(float(str(ref[1] or 0).replace(',', '.'))):+d} | Alcance 28d {int(cuenta_28d['alcance_28d']) - int(float(str(ref[4] or 0).replace(',', '.'))):+d} | Views 28d {int(cuenta_28d['views_28d']) - int(float(str(ref[5] or 0).replace(',', '.'))):+d}"
    except Exception:
        return f"Comparando con {ref[0]}"


def registrar_experimentos_ig(posts_maduros: list[dict[str, Any]], fecha_es: str) -> str:
    asegurar_pestana(PESTANA_EXPERIMENTOS)
    cab = [
        "ID_Post", "Fecha_Auditoria", "Subformato", "Duracion_Real_o_Est_S", "AvgWatch_S",
        "Retencion_Rel_%", "Skip_Rate_3s", "Shares_1K", "Saves_1K", "Follows_1K",
        "DMs_1K", "Hook_L1_Chars", "Tiene_Collab", "Score_Humano", "Score_Norm",
    ]
    resp_e = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_EXPERIMENTOS}'!A1:O"))
    rows = resp_e.get("values", []) if isinstance(resp_e, dict) else []
    if not rows:
        _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_EXPERIMENTOS}'!A1:O1", valueInputOption="RAW", body={"values": [cab]}))
        rows = [cab]

    ya_regs = {str(r[0]).strip() for r in rows[1:] if isinstance(r, list) and r}
    nuevas = [
        [
            str(p["id"]), fecha_es, p["subformato"], p.get("duracion_est_s") or "-",
            p.get("avg_watch_s") if p.get("avg_watch_s") is not None else "-",
            p.get("retencion_rel_pct") if p.get("retencion_rel_pct") is not None else "-",
            p.get("skip_rate") if p.get("skip_rate") != "" else "-",
            p["shares_1k"], p["saves_1k"], p["follows_por_1k_reach"],
            p["dms_por_1k_reach"], p["hook_l1_chars"],
            "SI" if p["tiene_collab"] else "NO", p["score_humano"], p["score_norm"],
        ]
        for p in posts_maduros
        if str(p["id"]) not in ya_regs
    ]
    if nuevas:
        _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_EXPERIMENTOS}'!A:O", valueInputOption="RAW", body={"values": nuevas}))

    stats: dict[str, list[float]] = {}
    for p in posts_maduros:
        sc = float(p["score_norm"])
        if math.isfinite(sc):
            stats.setdefault(str(p["subformato"]), []).append(sc)
    n_tot = max(1, len(posts_maduros))
    ucb: list[tuple[float, float, int, str]] = []
    for sf, vals in stats.items():
        med = statistics.median(vals)
        bonus_exp = 65.0 * math.sqrt(math.log(n_tot + 1.0) / float(len(vals)))
        ucb.append((round(med + bonus_exp, 1), round(med, 1), len(vals), sf))
    ucb.sort(reverse=True)
    return " | ".join(f"{sf}(n={n}, med={m}, UCB={u})" for u, m, n, sf in ucb[:4])


def extraer_y_guardar_stories_vivas() -> list[dict[str, Any]]:
    asegurar_pestana(PESTANA_HIST_STORIES)
    stories_resp = meta_get(f"{META_IG_ID}/stories", {"fields": "id,caption,timestamp,media_type"})
    stories_raw = stories_resp.get("data", []) if isinstance(stories_resp, dict) else []
    if not isinstance(stories_raw, list) or not stories_raw:
        return []
    try:
        resp_sh = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!A1:H"))
        rows_h = resp_sh.get("values", []) if isinstance(resp_sh, dict) else []
    except Exception:
        rows_h = []
    if not rows_h:
        _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!A1:H1", valueInputOption="USER_ENTERED", body={"values": [["ID_Post", "Fecha_Programada", "Titulo", "Estrategia", "Views_Story", "Reach_Story", "Shares_Story", "ID_Story_Meta"]]}))
        rows_h = [[]]
    capturadas: list[dict[str, Any]] = []
    for st in stories_raw:
        if not isinstance(st, dict):
            continue
        sid = str(st.get("id") or "")
        if not sid:
            continue
        r_ins = meta_get(f"{sid}/insights", {"metric": "views,reach,shares"})
        if "error" in r_ins:
            continue
        vals_st = _extraer_valores_insights(r_ins)
        vw, rc, sh = vals_st.get("views", 0), vals_st.get("reach", 0), vals_st.get("shares", 0)
        try:
            f_es = datetime.strptime(str(st.get("timestamp", "")), "%Y-%m-%dT%H:%M:%S%z").astimezone(TZ_ES).strftime("%d/%m/%Y %H:%M")
        except Exception:
            f_es = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")
        fila_upd = next((idx for idx, r in enumerate(rows_h[1:], start=2) if isinstance(r, list) and ((len(r) > 7 and str(r[7]) == sid) or (len(r) > 1 and f_es[:10] in str(r[1]) and not (len(r) > 7 and str(r[7]).strip())))), None)
        if fila_upd:
            _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!E{fila_upd}:H{fila_upd}", valueInputOption="USER_ENTERED", body={"values": [[vw, rc, sh, sid]]}))
        else:
            _sheets_exec(sheets_svc.spreadsheets().values().append(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!A:H", valueInputOption="USER_ENTERED", body={"values": [["STORY_IG", f_es, "Story activa", "Captura 24h", vw, rc, sh, sid]]}))
        capturadas.append({"id_story": sid, "fecha": f_es, "views": vw, "reach": rc, "shares": sh})
    return capturadas


def actualizar_y_analizar_trial_reels_lab() -> list[dict[str, Any]]:
    try:
        resp_t = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Trial_Reels_Lab'!A1:M"))
        rows = resp_t.get("values", []) if isinstance(resp_t, dict) else []
    except Exception:
        return []
    if len(rows) <= 1:
        return []
    resultados: list[dict[str, Any]] = []
    aviso: list[str] = []
    lock = threading.Lock()
    for idx, r in enumerate(rows[1:], start=2):
        if not isinstance(r, list):
            continue
        tid = str(r[0] if len(r) > 0 else "").strip()
        if not tid or not tid.isdigit():
            continue
        ins = extraer_insights_post(tid, "REELS", aviso, lock)
        views, reach = ins.get("views", 0) or 0, ins.get("reach", 0) or 0
        avg_w, skip_r = ins.get("ig_reels_avg_watch_time", ""), ins.get("reels_skip_rate", "")
        saved, shares = ins.get("saved", 0) or 0, ins.get("shares", 0) or 0
        try:
            _sheets_exec(sheets_svc.spreadsheets().values().update(spreadsheetId=SHEET_ID, range=f"'Trial_Reels_Lab'!G{idx}:L{idx}", valueInputOption="USER_ENTERED", body={"values": [[views, reach, avg_w, skip_r, saved, shares]]}))
        except Exception as e:
            print(f"   [auditor_ig L875] {type(e).__name__}: {str(e)[:60]}")
        resultados.append({"cofradia": r[2] if len(r) > 2 else "", "gancho": r[4] if len(r) > 4 else "", "views": views, "reach": reach, "avg_watch_ms": avg_w, "skip_rate": skip_r, "saved": saved, "shares": shares})
    return resultados


def _auditar_seo_caption(caption: str) -> dict[str, Any]:
    lineas = [l.strip() for l in (caption or "").splitlines() if l.strip()]
    l1 = lineas[0] if lineas else ""
    primeros_125 = re.sub(r"\s+", " ", caption or "")[:125].lower()
    tags = re.findall(r"#\w+", caption or "")
    cap_low = (caption or "").lower()
    kw_seo_hits = sum(1 for k in ("murcia", "semana santa", "salzillo", "cofrad", "hemeroteca", "archivo", "19", "18") if k in primeros_125)
    score_h = int((anti_slop_es.auditar_texto_es(caption, contexto="ig") or {}).get("score", 0)) if (anti_slop_es is not None and caption) else 0
    return {
        "hook_l1_chars": len(l1), "hook_ok": 12 <= len(l1) <= 105,
        "seo_hits_125": kw_seo_hits, "tiene_anio_o_preg": bool(re.search(r"(\b1[789]\d{2}\b|\b20[0-2]\d\b|\?)", l1)),
        "hashtags_count": len(tags), "hashtags_ok": 3 <= len(tags) <= 5,
        "tiene_cta": any(k in cap_low for k in ("comparte", "envía", "envia", "dm", "whatsapp", "archivo")),
        "score_humano": score_h, "gancho": " / ".join(lineas[:2])[:130],
    }


def _normalizar_fecha_dmy(fecha_txt: str) -> str:
    partes = str(fecha_txt or "").strip().split("/")
    return f"{int(partes[0])}/{int(partes[1])}/{int(partes[2])}" if len(partes) == 3 and all(p.isdigit() for p in partes) else str(fecha_txt or "").strip()


def leer_agenda_y_stories_recientes(ahora_es: datetime) -> dict[str, Any]:
    hoy_str, hoy_norm = ahora_es.strftime("%d/%m/%Y"), f"{ahora_es.day}/{ahora_es.month}/{ahora_es.year}"
    posts_hoy: list[str] = []
    prox_muro: list[str] = []
    ult_stories: list[str] = []
    try:
        resp_p = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Programadas_IG'!A2:I"))
        for r in (resp_p.get("values", []) if isinstance(resp_p, dict) else []):
            if not isinstance(r, list) or len(r) < 9:
                continue
            est = str(r[8]).strip().upper()
            if est not in ("PROGRAMADO", "REINTENTO_1", "REINTENTO_2", "PUBLICADO", "PUBLICADO_DIRECTO"):
                continue
            fec, cof = str(r[2]).strip(), str(r[1]).strip()
            if _normalizar_fecha_dmy(fec) == hoy_norm or fec == hoy_str:
                posts_hoy.append(f"{cof} ({r[3]} - {est})")
            elif est == "PROGRAMADO":
                prox_muro.append(f"{fec} {cof}")
    except Exception as e:
        print(f"   [auditor_ig L921] {type(e).__name__}: {str(e)[:60]}")
    try:
        resp_s = _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=f"'{PESTANA_HIST_STORIES}'!A2:G"))
        rows_s = resp_s.get("values", []) if isinstance(resp_s, dict) else []
        for r in rows_s[-7:]:
            if isinstance(r, list) and r:
                met_st = f" [Views:{r[4]} Reach:{r[5]}]" if len(r) > 5 and (r[4] or r[5]) else ""
                ult_stories.append(f"{r[1] if len(r) > 1 else ''}: {r[2] if len(r) > 2 else ''}{met_st}")
    except Exception as e:
        print(f"   [auditor_ig L930] {type(e).__name__}: {str(e)[:60]}")
    return {"hoy_es": f"{DIAS_ES[ahora_es.weekday()]} {hoy_str}", "publicaciones_hoy_muro": posts_hoy, "proximas_programadas": prox_muro[:6], "ultimas_stories": ult_stories}


def _sanear_hora_es_razonable(hora_raw: object, mejores_horas_seg: list[Any], ranking_horas: list[Any]) -> str:
    m = re.match(r"(\d{1,2}):(\d{2})", str(hora_raw or "").strip())
    if m and 10 <= int(m.group(1)) <= 22:
        return f"{int(m.group(1)):02d}:{int(m.group(2)):02d}"
    for h_str in (mejores_horas_seg or []):
        m2 = re.match(r"(\d{1,2})", str(h_str))
        if m2 and 10 <= int(m2.group(1)) <= 22:
            return f"{int(m2.group(1)):02d}:15"
    for item in (ranking_horas or []):
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            m3 = re.match(r"(\d{1,2})", str(item[0]))
            if m3 and 10 <= int(m3.group(1)) <= 22 and int(item[1]) >= 2:
                return f"{int(m3.group(1)):02d}:30"
    return "20:30"


def _unir_lista_segura(val: object, sep: str = ", ") -> str:
    if isinstance(val, (list, tuple, set)):
        return sep.join(str(x).strip() for x in val if x is not None and str(x).strip())
    return str(val or "").strip()


def _guardar_feedback_auto_loop(
    ahora_es: str, subfmt: str, hora_es: str, dias: object, kw_seo: str,
    inf_copy: dict[str, Any], inf_estr: dict[str, Any], dms_1k: float,
    fols_1k: float, score_top: float, temas_audiencia: str,
) -> None:
    asegurar_pestana(PESTANA_FEEDBACK_AUTO)
    ganchos_json = json.dumps(inf_copy.get("5_ganchos_recomendados") or [], ensure_ascii=False)
    evitar_txt = _unir_lista_segura(inf_estr.get("que_corregir") or [], " | ")
    potenciar_txt = _unir_lista_segura(inf_estr.get("que_potenciar") or [], " | ")
    filas = [
        ["Fecha_ES", "Subformato_Lider", "Mejor_Hora_ES", "Mejores_Dias", "Keywords_SEO", "Ganchos_Ganadores_JSON", "Que_Potenciar", "Que_Evitar", "DMs_Por_1K_Reach", "Follows_Por_1K_Reach", "Score_Humano_Top", "Preguntas_Audiencia"],
        [ahora_es, subfmt, hora_es, _unir_lista_segura(dias, ", "), kw_seo, ganchos_json, potenciar_txt, evitar_txt, dms_1k, fols_1k, score_top, temas_audiencia[:450]],
    ]
    escribir_hoja(PESTANA_FEEDBACK_AUTO, filas)


def _recolectar_post(
    p: dict[str, Any], ahora_es_dt: datetime, aviso_error: list[str], err_lock: threading.Lock,
    meta_por_post: dict[str, dict[str, Any]], meta_por_cap: dict[str, dict[str, Any]], dms_por_post: dict[str, int],
) -> dict[str, Any]:
    try:
        dt_es = datetime.strptime(str(p.get("timestamp", "")), "%Y-%m-%dT%H:%M:%S%z").astimezone(TZ_ES)
    except Exception:
        dt_es = ahora_es_dt
    edad_horas = max(0.0, (ahora_es_dt - dt_es).total_seconds() / 3600.0)
    m_type, m_prod = str(p.get("media_type", "")), str(p.get("media_product_type", p.get("media_type", "")))
    pid = str(p["id"])
    ins = extraer_insights_post(pid, m_prod, aviso_error, err_lock)
    likes = int(ins.get("likes", p.get("like_count", 0)) or 0)
    comments = int(ins.get("comments", p.get("comments_count", 0)) or 0)
    reach = int(ins.get("reach", 0) or 0)
    views = int(ins.get("views", 0) or 0)
    saved = int(ins.get("saved", 0) or 0)
    shares = int(ins.get("shares", 0) or 0)
    reposts = int(ins.get("reposts", 0) or 0)
    follows_post = int(ins.get("follows", 0) or 0)
    prof_vis_post = int(ins.get("profile_visits", 0) or 0)
    tot_int = int(ins.get("total_interactions", likes + comments + saved + shares + reposts) or 0)

    cap_full = str(p.get("caption") or "").strip()
    seo_diag = _auditar_seo_caption(cap_full)
    info_sh = meta_por_post.get(pid) or meta_por_cap.get(_norm_cap_cruce(cap_full)) or {}
    collabs_meta = obtener_colaboradores_reales_meta(pid) if (m_prod != "STORY" and (edad_horas <= 720 or reach >= 150)) else []
    dms_p = dms_por_post.get(pid, 0)

    denom = max(100, reach)
    saves_1k = round((saved * 1000.0) / denom, 2)
    shares_1k = round(((shares + reposts) * 1000.0) / denom, 2)
    dms_1k = round((dms_p * 1000.0) / reach, 2) if reach > 0 else 0.0
    fols_1k = round((follows_post * 1000.0) / reach, 2) if reach > 0 else 0.0
    visitas_1k = round((prof_vis_post * 1000.0) / reach, 2) if reach > 0 else 0.0
    conv_vis_fol = round((follows_post * 100.0) / prof_vis_post, 1) if prof_vis_post > 0 else 0.0

    avg_w_ms = ins.get("ig_reels_avg_watch_time", "")
    avg_w_s = round(int(avg_w_ms) / 1000.0, 1) if str(avg_w_ms).isdigit() else None
    dur_est = float(info_sh.get("duracion_est_s") or 0.0)
    retencion_pct = round(min(150.0, (avg_w_s / dur_est) * 100.0), 1) if (avg_w_s is not None and dur_est > 4.0) else None

    score_norm = round(
        (saves_1k * 1.4) + (shares_1k * 2.6) + (fols_1k * 3.8) + (dms_1k * 2.4)
        + (math.log10(max(1, reach) + 10.0) * 18.0)
        + ((retencion_pct or 0.0) * 0.35),
        1,
    )

    return {
        "id": pid, "fecha_es": dt_es.strftime("%d/%m/%Y"), "dia": DIAS_ES[dt_es.weekday()],
        "hora_es": dt_es.strftime("%H:%M"), "hora_int": dt_es.hour, "edad_horas": round(edad_horas, 1),
        "dias_edad": (ahora_es_dt - dt_es).days,
        "formato": m_prod or m_type, "subformato": str(info_sh.get("subformato") or m_prod or m_type),
        "cofradia": str(info_sh.get("cofradia") or ""), "dms_archivo": dms_p,
        "dms_por_1k_reach": dms_1k, "follows_por_1k_reach": fols_1k,
        "visitas_1k": visitas_1k, "conv_visita_seguidor_%": conv_vis_fol,
        "saves_1k": saves_1k, "shares_1k": shares_1k,
        "duracion_est_s": dur_est, "avg_watch_s": avg_w_s, "retencion_rel_pct": retencion_pct,
        "score_norm": score_norm,
        "views": views, "reach": reach, "saved": saved, "shares": shares,
        "reposts": reposts, "follows_post": follows_post, "profile_visits_post": prof_vis_post,
        "likes": likes, "comments": comments, "total_interactions": tot_int,
        "tasa_guardado": round((saved / reach) * 100, 2) if reach > 0 else 0.0,
        "tasa_viralidad": round((shares / reach) * 100, 2) if reach > 0 else 0.0,
        "tasa_eng": round((tot_int / reach) * 100, 2) if reach > 0 else 0.0,
        "avg_watch_ms": avg_w_ms, "skip_rate": ins.get("reels_skip_rate", ""),
        "gancho": str(seo_diag["gancho"]), "seo_hits_125": int(seo_diag["seo_hits_125"]),
        "tiene_anio_o_preg": bool(seo_diag["tiene_anio_o_preg"]),
        "hook_l1_chars": int(seo_diag["hook_l1_chars"]), "hashtags_count": int(seo_diag["hashtags_count"]),
        "tiene_cta": "SI" if seo_diag["tiene_cta"] else "NO", "score_humano": int(seo_diag["score_humano"]),
        "url": str(p.get("permalink", "")), "media_url": str(p.get("media_url", "")), "thumb_url": str(p.get("thumbnail_url", "")),
        "tiene_collab": any(c["status"].lower() == "accepted" for c in collabs_meta),
    }


def _compactar_post_ia(p: dict[str, Any]) -> dict[str, Any]:
    return {
        "subf": p["subformato"], "cof": str(p["cofradia"])[:28], "reach": p["reach"],
        "saves_1k": p["saves_1k"], "shares_1k": p["shares_1k"], "dms_1k": p["dms_por_1k_reach"],
        "vis_1k": p["visitas_1k"], "fols_1k": p["follows_por_1k_reach"],
        "conv_%": p["conv_visita_seguidor_%"], "watch_s": p["avg_watch_s"],
        "ret_%": p["retencion_rel_pct"], "skip": p["skip_rate"],
        "score_h": p["score_humano"], "seo125": p["seo_hits_125"],
        "collab": p["tiene_collab"], "hook": str(p["gancho"])[:95],
    }


def _calcular_precursores_ig(posts_maduros: list[dict[str, Any]], visitas_perfil_28d: int) -> dict[str, Any]:
    skips = [float(p["skip_rate"]) for p in posts_maduros if str(p.get("skip_rate") or "").replace(".", "", 1).isdigit()]
    watches = [float(p["avg_watch_s"]) for p in posts_maduros if isinstance(p.get("avg_watch_s"), (int, float))]
    saves_1k = [float(p["saves_1k"]) for p in posts_maduros if int(p["reach"]) > 0]
    shares_1k = [float(p["shares_1k"]) for p in posts_maduros if int(p["reach"]) > 0]
    fols_1k = [float(p["follows_por_1k_reach"]) for p in posts_maduros if int(p["reach"]) > 0]
    return {
        "mediana_skip_rate_3s": round(statistics.median(skips), 1) if skips else None,
        "mediana_avg_watch_s": round(statistics.median(watches), 1) if watches else None,
        "mediana_saves_1k": round(statistics.median(saves_1k), 2) if saves_1k else 0.0,
        "mediana_shares_1k": round(statistics.median(shares_1k), 2) if shares_1k else 0.0,
        "mediana_follows_1k": round(statistics.median(fols_1k), 2) if fols_1k else 0.0,
        "visitas_perfil_28d_posts": visitas_perfil_28d,
    }


def main() -> None:
    t0 = time.time()
    global META_GRAPH_VERSION
    print("==========================================================")
    print("  AUDITORÍA PROFUNDA IG v5.3 (TY + GRID 3x3 + PRECURSORES)")
    print("==========================================================")

    META_GRAPH_VERSION = meta_api.resolver_version_meta(META_IG_ID, META_TOKEN, sheets_svc, SHEET_ID)
    perfil = meta_get(META_IG_ID, {"fields": "id,username,name,biography,followers_count,follows_count,media_count"})
    if "error" in perfil:
        raise RuntimeError(f"Error conectando con Meta: {perfil['error']}")

    username = str(perfil.get("username", ""))
    seguidores = int(perfil.get("followers_count", 0) or 0)
    bio = str(perfil.get("biography", ""))
    cuota_pub_str = consultar_cuota_publicacion_ig()
    cuenta_28d = extraer_metricas_cuenta_28d()
    stories_vivas = extraer_y_guardar_stories_vivas()
    trial_lab = actualizar_y_analizar_trial_reels_lab()
    meta_por_post, meta_por_cap, dms_por_post = construir_cruce_sheets_y_dms()

    media_resp = meta_get(
        f"{META_IG_ID}/media",
        {"fields": "id,caption,media_type,media_product_type,media_url,thumbnail_url,timestamp,like_count,comments_count,permalink", "limit": 50},
    )
    if "error" in media_resp:
        raise RuntimeError(f"Error leyendo publicaciones: {media_resp['error']}")
    posts_raw = media_resp.get("data", [])
    if not isinstance(posts_raw, list) or not posts_raw:
        return

    ahora_es_dt = datetime.now(TZ_ES)
    aviso_error: list[str] = []
    err_lock = threading.Lock()
    posts_procesados: list[dict[str, Any]] = []

    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = [
            ex.submit(_recolectar_post, p, ahora_es_dt, aviso_error, err_lock, meta_por_post, meta_por_cap, dms_por_post)
            for p in posts_raw if isinstance(p, dict)
        ]
        for f in as_completed(futs):
            try:
                posts_procesados.append(f.result())
            except Exception as e_p:
                print(f"   [Aviso post] {str(e_p)[:100]}")

    if not posts_procesados:
        return
    posts_procesados.sort(key=lambda x: float(x["edad_horas"]))
    visitas_perfil_posts = sum(int(p["profile_visits_post"]) for p in posts_procesados if int(p["dias_edad"]) <= 28)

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

    posts_maduros = [p for p in posts_procesados if float(p["edad_horas"]) >= 30.0] or posts_procesados
    n = len(posts_maduros)
    posts_con_reach = [p for p in posts_maduros if int(p["reach"]) > 0]
    tot_reach_m = sum(int(p["reach"]) for p in posts_con_reach) or 1
    tot_prof_vis_m = sum(int(p["profile_visits_post"]) for p in posts_maduros)
    tot_fols_m = sum(int(p["follows_post"]) for p in posts_maduros)
    dms_1k_glob = round((sum(int(p["dms_archivo"]) for p in posts_con_reach) * 1000.0) / tot_reach_m, 2)
    fols_1k_glob = round((tot_fols_m * 1000.0) / tot_reach_m, 2)
    conv_vis_fol_glob = round((tot_fols_m * 100.0) / tot_prof_vis_m, 1) if tot_prof_vis_m > 0 else 0.0
    precursores_ig = _calcular_precursores_ig(posts_maduros, visitas_perfil_posts)

    sin_collab = [p for p in posts_maduros if not p["tiene_collab"]] or posts_maduros
    con_collab = [p for p in posts_maduros if p["tiene_collab"]]
    med_reach_nc = round(statistics.median([int(p["reach"]) for p in sin_collab]), 1)
    med_reach_c = round(statistics.median([int(p["reach"]) for p in con_collab]), 1) if con_collab else 0.0
    efecto_collab = f"Mediana Con Collab ({len(con_collab)}): {med_reach_c} vs Sin ({len(sin_collab)}): {med_reach_nc}" + (f" (x{round(med_reach_c / max(1.0, med_reach_nc), 2)})" if (med_reach_c and med_reach_nc) else "")

    prom_reach = round(sum(int(p["reach"]) for p in posts_maduros) / n, 1)
    prom_views = round(sum(int(p["views"]) for p in posts_maduros) / n, 1)
    prom_saved = round(sum(int(p["saved"]) for p in posts_maduros) / n, 1)
    prom_shares = round(sum(int(p["shares"]) for p in posts_maduros) / n, 1)
    prom_tasa_guard = round(sum(float(p["tasa_guardado"]) for p in posts_con_reach) / len(posts_con_reach), 2) if posts_con_reach else 0.0
    prom_tasa_vir = round(sum(float(p["tasa_viralidad"]) for p in posts_con_reach) / len(posts_con_reach), 2) if posts_con_reach else 0.0

    scores_org = [float(p["score_norm"]) for p in sin_collab]
    mediana_glob = statistics.median(scores_org) if scores_org else 50.0
    por_dia: dict[str, list[float]] = {}
    por_hora: dict[str, list[float]] = {}
    por_subfmt: dict[str, list[float]] = {}
    for p in sin_collab:
        por_dia.setdefault(str(p["dia"]), []).append(float(p["score_norm"]))
        if 9 <= int(p["hora_int"]) <= 23:
            por_hora.setdefault(f"{int(p['hora_int']):02d}:00h", []).append(float(p["score_norm"]))
        por_subfmt.setdefault(str(p["subformato"]), []).append(float(p["score_norm"]))

    def _bayes_med(vals: list[float], c_peso: int = 3) -> float:
        return round((statistics.median(vals) * len(vals) + mediana_glob * c_peso) / (len(vals) + c_peso), 1)

    ranking_dias = sorted([(d, len(v), _bayes_med(v, 3)) for d, v in por_dia.items()], key=lambda x: x[2], reverse=True)
    ranking_horas = sorted([(h, len(v), _bayes_med(v, 3)) for h, v in por_hora.items()], key=lambda x: x[2], reverse=True)
    ranking_subformatos = sorted([(sf, len(v), _bayes_med(v, 2)) for sf, v in por_subfmt.items()], key=lambda x: x[2], reverse=True)

    comentarios_pool: list[str] = []
    posts_con_com = [p for p in posts_procesados[:18] if int(p["comments"]) > 0]
    with ThreadPoolExecutor(max_workers=4) as ex_c:
        futs_c = {ex_c.submit(obtener_comentarios_post, str(p["id"]), 10): p for p in posts_con_com}
        for f in as_completed(futs_c):
            try:
                for c_txt in (f.result() or []):
                    comentarios_pool.append(c_txt)
            except Exception as e:
                print(f"   [auditor_ig L1191] {type(e).__name__}: {str(e)[:60]}")
    comentarios_pool = comentarios_pool[:30]

    hoy_solo_fecha = ahora_es_dt.strftime("%d/%m/%Y")
    ahora_es = ahora_es_dt.strftime("%d/%m/%Y %H:%M")
    tendencia_7d = registrar_y_leer_tendencia_7d(hoy_solo_fecha, seguidores, cuenta_28d, prom_tasa_guard, prom_tasa_vir)
    bandit_ucb_txt = registrar_experimentos_ig(posts_maduros, ahora_es)

    subformato_lider = ranking_subformatos[0][0] if ranking_subformatos else "-"
    vpf = cuenta_28d["views_por_formato"]
    formato_top_no_seg = max(vpf.items(), key=lambda x: x[1])[0] if isinstance(vpf, dict) and vpf else subformato_lider
    ordenados_norm = sorted(posts_maduros, key=lambda p: float(p["score_norm"]), reverse=True)
    top_5 = ordenados_norm[:5]
    bottom_5 = ordenados_norm[-5:] if len(ordenados_norm) >= 10 else ordenados_norm[-3:]
    score_top = round(sum(int(p["score_humano"]) for p in top_5) / max(1, len(top_5)), 1)

    top_dms = sorted([p for p in posts_procesados if int(p["dms_archivo"]) > 0], key=lambda x: int(x["dms_archivo"]), reverse=True)[:4]
    top_dms_str = ", ".join(f"{p['cofradia'] or str(p['gancho'])[:28]} ({p['dms_archivo']} DMs)" for p in top_dms) or "Acumulando registros"
    top_followers = sorted([p for p in posts_procesados if int(p["follows_post"]) > 0], key=lambda x: int(x["follows_post"]), reverse=True)[:3]
    top_fol_str = ", ".join(f"{p['cofradia'] or str(p['gancho'])[:25]} (+{p['follows_post']} seg)" for p in top_followers) or "Calculando"

    collage_jpg, n_thumbs = _construir_collage_top_vs_peores(top_5, bottom_5)
    grid_jpg, n_grid = _construir_grid_3x3_perfil(posts_procesados[:9])

    resumen_datos: dict[str, Any] = {
        "cuenta": f"@{username}", "seguidores": seguidores, "tendencia_7d": tendencia_7d, "cuota_24h": cuota_pub_str,
        "embudo": {"reach_total": tot_reach_m, "visitas_perfil": tot_prof_vis_m, "follows": tot_fols_m, "conv_visita_a_seguidor_%": conv_vis_fol_glob, "dms_1k": dms_1k_glob, "follows_1k": fols_1k_glob},
        "precursores_28d": precursores_ig,
        "28d": {k: cuenta_28d[k] for k in ("alcance_28d", "views_28d", "viewers_28d", "active_followers_ultimo", "neto_seguidores_28d", "reach_no_seg_pct", "reposts_28d", "curva_horaria_audiencia_es", "views_por_formato")},
        "collabs_medianas": efecto_collab, "dias_mediana": ranking_dias, "horas_mediana": ranking_horas,
        "subfmt_mediana": ranking_subformatos, "bandit_80_20": bandit_ucb_txt,
    }

    def _run_ag1() -> dict[str, Any] | None:
        return llamar_ia_texto(
            f"Analista Senior Algoritmo IG 2026 (@{username}, 400-5k etapa crecimiento, España).\n"
            f"Atiende a MEDIANAS sin collab, precursores (skip_rate_3s, avg_watch_s, saves/shares/follows por 1K), embudo visitas->seguidor y bandit_80_20.\n"
            f"Datos: {json.dumps(resumen_datos, ensure_ascii=False)}\n"
            'SOLO JSON: {"nota_salud_cuenta":8,"cuello_botella":"...","mejores_dias":["..."],"mejor_hora_es":"HH:MM","franja_test_alternativa":"HH:MM y motivo","analisis_formatos":"...","metricas_clave":"..."}',
            etiqueta_agente="Agente 1 (Algoritmo)", tarea="auditar", nivel_razonamiento="LOW",
            claves_requeridas=("nota_salud_cuenta", "cuello_botella", "mejor_hora_es"), max_tokens=900,
        )

    def _run_ag2() -> dict[str, Any] | None:
        pack = {"precursores": precursores_ig, "top": [_compactar_post_ia(p) for p in top_5], "peores": [_compactar_post_ia(p) for p in bottom_5], "trials": trial_lab[:4]}
        return llamar_ia_texto(
            f"Editor Jefe Visual, Social SEO y Retención (@lascorrelativasmurcianas; ciudades={cuenta_28d['top_ciudades']}).\n"
            + ("VES EL COLLAGE TOP 3 (ARRIBA) vs 3 PEORES (ABAJO).\n" if n_thumbs >= 2 else "")
            + f"Datos compactos: {json.dumps(pack, ensure_ascii=False)}\n"
            'SOLO JSON: {"por_que_funcionan_los_top":"...","por_que_fallan_los_peores":"...","palabras_clave_seo":["..."],"5_ganchos_recomendados":["..."]}',
            etiqueta_agente="Agente 2 (Top/Peor)", img_jpg=(collage_jpg if n_thumbs >= 2 else b""),
            tarea="auditar", nivel_razonamiento="LOW",
            claves_requeridas=("por_que_funcionan_los_top", "5_ganchos_recomendados"), max_tokens=950,
        )

    def _run_ag4() -> dict[str, Any] | None:
        return llamar_ia_texto(
            f"Especialista Conversión IG + Minería de Audiencia (@lascorrelativasmurcianas).\n"
            f"Bio:'{bio}' | Seg:{seguidores} | Neto28d:{int(cuenta_28d['neto_seguidores_28d']):+d} | Conv visita->seg:{conv_vis_fol_glob}% | DMs/1K:{dms_1k_glob} | Follows/1K:{fols_1k_glob} | {efecto_collab}.\n"
            f"Comentarios reales ({len(comentarios_pool)}): {json.dumps(comentarios_pool, ensure_ascii=False)[:1500]}\n"
            'SOLO JSON: {"diagnostico_conversion":"...","mejora_bio_sugerida":"...","temas_y_preguntas_audiencia":["..."]}',
            etiqueta_agente="Agente 4 (Conv+Coments)", tarea="auditar", nivel_razonamiento="LOW",
            claves_requeridas=("diagnostico_conversion", "mejora_bio_sugerida"), max_tokens=750,
        )

    def _run_ag5_grid() -> dict[str, Any] | None:
        if n_grid < 3:
            return None
        return llamar_ia_texto(
            f"Director de Escaparate IG (Perfil 3x3 en recorte 3:4 real). Bio:'{bio}' | Seg:{seguidores} | Conv visita->seg:{conv_vis_fol_glob}%.\n"
            "Evalúa las últimas 9 portadas juntas: legibilidad móvil, coherencia de marca, variedad visual y recortes cortados.\n"
            'SOLO JSON: {"nota_escaparate":7,"diagnostico_grid_3x3":"...","ajuste_portadas":"..."}',
            etiqueta_agente="Agente 5 (Grid 3x3)", img_jpg=grid_jpg,
            tarea="auditar", nivel_razonamiento="LOW",
            claves_requeridas=("nota_escaparate", "diagnostico_grid_3x3"), max_tokens=650,
        )

    with ThreadPoolExecutor(max_workers=4) as ex_ag:
        f1 = ex_ag.submit(_run_ag1)
        f2 = ex_ag.submit(_run_ag2)
        f4 = ex_ag.submit(_run_ag4)
        f5 = ex_ag.submit(_run_ag5_grid)
        r_ag1, r_ag2, r_ag4, r_ag5 = f1.result(), f2.result(), f4.result(), f5.result()

    inf_algoritmo: dict[str, Any] = r_ag1 if isinstance(r_ag1, dict) else {
        "nota_salud_cuenta": 7, "cuello_botella": f"Reach no seguidores {cuenta_28d['reach_no_seg_pct']}%, conv visita→seg {conv_vis_fol_glob}%.",
        "mejores_dias": [d[0] for d in ranking_dias[:4]],
        "mejor_hora_es": _sanear_hora_es_razonable("", cuenta_28d["mejores_horas_seguidores"], ranking_horas),
        "analisis_formatos": f"Líder orgánico (mediana): {subformato_lider}. {bandit_ucb_txt}",
        "metricas_clave": f"Conv visita→seg {conv_vis_fol_glob}%, DMs/1K {dms_1k_glob}.",
    }
    inf_copy: dict[str, Any] = r_ag2 if isinstance(r_ag2, dict) else {
        "por_que_funcionan_los_top": "Año exacto, cofradía de Murcia, portada contrastada y llamada a ARCHIVO.",
        "por_que_fallan_los_peores": "Ganchos lentos o bajo contraste visual.",
        "palabras_clave_seo": ["Semana Santa de Murcia", "Salzillo Murcia", "hemeroteca histórica Murcia", "cofradías Murcia", "archivo histórico Murcia"],
        "5_ganchos_recomendados": [str(p["gancho"])[:95] for p in top_5 if p.get("gancho")][:5],
    }
    inf_conversion: dict[str, Any] = r_ag4 if isinstance(r_ag4, dict) else {
        "diagnostico_conversion": f"{efecto_collab}. Conv visita→seg: {conv_vis_fol_glob}%.",
        "mejora_bio_sugerida": "Línea 1: Hemeroteca inédita de Murcia y su Semana Santa (comenta ARCHIVO).",
        "temas_y_preguntas_audiencia": [],
    }
    inf_grid: dict[str, Any] = r_ag5 if isinstance(r_ag5, dict) else {
        "nota_escaparate": "-", "diagnostico_grid_3x3": "Sin miniaturas suficientes.", "ajuste_portadas": "Comprobar recorte central 3:4.",
    }

    hora_final_es = _sanear_hora_es_razonable(inf_algoritmo.get("mejor_hora_es", ""), cuenta_28d["mejores_horas_seguidores"], ranking_horas)
    dias_finales = inf_algoritmo.get("mejores_dias") or [d[0] for d in ranking_dias[:4]]

    agenda_ctx = leer_agenda_y_stories_recientes(ahora_es_dt)
    ayer_es_str = (ahora_es_dt - timedelta(days=1)).strftime("%d/%m/%Y")
    hubo_story_ayer = any(ayer_es_str in str(s) for s in agenda_ctx["ultimas_stories"])

    r_ag3 = llamar_ia_texto(
        f"Estratega Jefe Crecimiento IG 400->5000 (@lascorrelativasmurcianas). 7d:{tendencia_7d}. Bandit:{bandit_ucb_txt}.\n"
        f"Precursores: {json.dumps(precursores_ig, ensure_ascii=False)}\n"
        f"Grid 3x3: {json.dumps(inf_grid, ensure_ascii=False)}\n"
        f"REGLA STORIES: Si hubo Story AYER ({ayer_es_str}), pon \"publicar_story_hoy\": false.\n"
        f"{json.dumps({'alg': inf_algoritmo, 'copy': inf_copy, 'conv': inf_conversion, 'agenda': agenda_ctx}, ensure_ascii=False)}\n"
        'SOLO JSON: {"resumen_ejecutivo":"...","que_potenciar":["..."],"que_corregir":["..."],"plan_semanal":"...","publicar_story_hoy":true,"motivo_story_hoy":"...","frecuencia_stories_recomendada":"...","aprendizajes_trial_reels":"...","mejoras_auto_implantadas":"...","cambios_sugeridos_editor":"..."}',
        etiqueta_agente="Agente 3 (Estratega)", tarea="estrategia", nivel_razonamiento="MEDIUM",
        claves_requeridas=("resumen_ejecutivo", "que_potenciar", "que_corregir"), max_tokens=1100,
    )
    inf_estratega: dict[str, Any] = r_ag3 if isinstance(r_ag3, dict) else {
        "resumen_ejecutivo": f"Priorizar {subformato_lider} a las {hora_final_es}; impulsar collabs locales + Reels espejo en Facebook.",
        "que_potenciar": ["Colaboraciones con cofradías", "Ganchos <100 car. con año", "Reels espejo en Página FB"],
        "que_corregir": ["Evitar inicios lentos", "Revisar portadas 3:4 del Grid"],
        "plan_semanal": f"80% {subformato_lider} / 20% modos nuevos Lab.",
        "publicar_story_hoy": (not hubo_story_ayer),
        "motivo_story_hoy": "No hubo Story ayer." if not hubo_story_ayer else "Descanso tras Story de ayer.",
        "frecuencia_stories_recomendada": "3-4 Stories/semana",
        "aprendizajes_trial_reels": "Acumulando datos.",
        "mejoras_auto_implantadas": f"Horario {hora_final_es} + Grid 3x3 + Mediana anti-collab.",
        "cambios_sugeridos_editor": str(inf_grid.get("ajuste_portadas") or "Validar portada en recorte 3:4."),
    }

    kw_seo = _unir_lista_segura(inf_copy.get("palabras_clave_seo", []), ", ") or "Semana Santa de Murcia, Salzillo Murcia, hemeroteca histórica Murcia"
    temas_aud = _unir_lista_segura(inf_conversion.get("temas_y_preguntas_audiencia") or [], " | ")
    _guardar_feedback_auto_loop(ahora_es, subformato_lider, hora_final_es, dias_finales, kw_seo, inf_copy, inf_estratega, dms_1k_glob, fols_1k_glob, score_top, temas_aud)

    no_seg_str = f"{cuenta_28d['no_seguidores_pct']}% views ({cuenta_28d['views_no_seguidores']})" if (cuenta_28d["views_no_seguidores"] or cuenta_28d["views_seguidores"]) else "-"
    reach_no_seg_str = f"{cuenta_28d['reach_no_seg_pct']}% cuentas ({cuenta_28d['reach_no_seguidores']})" if (cuenta_28d["reach_no_seg_pct"] or cuenta_28d["reach_seguidores"]) else "-"
    fu_str = f"Altas: +{cuenta_28d['altas_seguidores_28d']} | Bajas: -{cuenta_28d['bajas_seguidores_28d']} (Neto: {int(cuenta_28d['neto_seguidores_28d']):+d})"
    taps_rep_str = f"{cuenta_28d['profile_links_taps_28d']} toques / {cuenta_28d['reposts_28d']} reposts / {cuenta_28d['active_followers_ultimo']} seg. activos"
    curva_dict = cuenta_28d["curva_horaria_audiencia_es"]
    curva_str = " | ".join(f"{k}:{v}" for k, v in curva_dict.items()) if isinstance(curva_dict, dict) and curva_dict else "Sin datos"
    franja_test = str(inf_algoritmo.get("franja_test_alternativa") or "")

    filas_aud = [
        ["AUDITORÍA ESPECIALIZADA DE INSTAGRAM v5.3", f"@{username}", "Actualizado (ES)", ahora_es],
        ["Publicar Story hoy (SI/NO)", "SI" if inf_estratega.get("publicar_story_hoy") else "NO", "Cuota Publicación API 24h", cuota_pub_str],
        ["Motivo decisión Story hoy", inf_estratega.get("motivo_story_hoy", ""), "Frecuencia Stories recomendada", inf_estratega.get("frecuencia_stories_recomendada", "")],
        ["Seguidores", seguidores, "Posts Auditados (>=30h)", f"{n} (de {len(posts_procesados)})"],
        ["Altas / Bajas Seguidores 28d", fu_str, "Toques / Reposts / Activos", taps_rep_str],
        ["Tendencia vs hace 7d", tendencia_7d, "Subformato Líder (Mediana)", subformato_lider],
        ["Alcance 28 días", cuenta_28d["alcance_28d"], "Views / Viewers 28d", f"{cuenta_28d['views_28d']} / {cuenta_28d['viewers_28d'] or '-'}"],
        ["Embudo Visitas→Seguidor", f"{tot_prof_vis_m} visitas → {tot_fols_m} seg ({conv_vis_fol_glob}%)", "Cuentas Interactuaron 28d", cuenta_28d["cuentas_interactuaron_28d"]],
        ["Alcance Único No Seguidores", reach_no_seg_str, "Formato top No Seguidores", formato_top_no_seg],
        ["Alcance No Seguidores %", no_seg_str, "Top Posts Seguidores Nuevos", top_fol_str],
        ["Efecto Colaboradores (Mediana)", efecto_collab, "Top DMs ARCHIVO", top_dms_str],
        ["Top Ciudades Seguidores", ", ".join(cuenta_28d["top_ciudades"]) or "Calculando", "Edades Seguidores", ", ".join(cuenta_28d["top_edades"]) or "Calculando"],
        ["Stories Vivas (24h)", ", ".join(f"{s['views']}v/{s['reach']}r" for s in stories_vivas) or "Ninguna <24h", "Nota Salud / Escaparate 3x3", f"{inf_algoritmo.get('nota_salud_cuenta', '-')}/10 · Grid {inf_grid.get('nota_escaparate', '-')}/10"],
        ["Media Reach / Post", prom_reach, "Media Views / Post", prom_views],
        ["Media Guardados / Post", prom_saved, "Tasa Guardados %", f"{prom_tasa_guard}%"],
        ["Media Compartidos / Post", prom_shares, "Tasa Viralidad %", f"{prom_tasa_vir}%"],
        ["Horas Seguidores Activos", ", ".join(cuenta_28d["mejores_horas_seguidores"]) or "Calculando", "Curva Horaria Audiencia (ES)", curva_str],
        ["Asignación Bandit 80/20", bandit_ucb_txt, "Tiempo Auditoría (s)", round(time.time() - t0, 1)],
        ["AGENTE 1: ALGORITMO, MEDIANAS Y HORARIOS", "", "", ""],
        ["Cuello de botella actual", inf_algoritmo.get("cuello_botella", ""), "", ""],
        ["Mejores días reales (ES)", _unir_lista_segura(dias_finales, ", "), "Mejor hora real (ES)", hora_final_es],
        ["Análisis de formatos", str(inf_algoritmo.get("analisis_formatos", "")) + (f" | Test hora: {franja_test}" if franja_test else ""), "", ""],
        ["Embudo / DMs 1K / Follows 1K", f"{inf_algoritmo.get('metricas_clave', '')} | DMs/1K={dms_1k_glob} | Follows/1K={fols_1k_glob}", "", ""],
        ["", "", "", ""],
        ["AGENTE 2 & 5: EDITOR VISUAL, GRID 3x3, SEO Y COPY", "", "", ""],
        ["Palabras clave SEO recomendadas", kw_seo, "", ""],
        ["Auditoría Escaparate Grid 3x3", f"{inf_grid.get('diagnostico_grid_3x3', '')} | Ajuste: {inf_grid.get('ajuste_portadas', '')}", "", ""],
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
        ["AGENTE 4: CONVERSIÓN, COMENTARIOS Y BIO", "", "", ""],
        ["Diagnóstico Conversión", inf_conversion.get("diagnostico_conversion", ""), "", ""],
        ["Preguntas / Temas de la Audiencia", temas_aud or "Sin comentarios aún", "", ""],
        ["Sugerencia Bio IG", inf_conversion.get("mejora_bio_sugerida", ""), "", ""],
    ]

    escribir_hoja(PESTANA_AUDITORIA, filas_aud)
    print(f"-> Auditoría IG v5.3 OK en {round(time.time() - t0, 1)}s | Cuota: {cuota_pub_str} | Visita→Seg: {conv_vis_fol_glob}% | Grid3x3: {n_grid}/9")


if __name__ == "__main__":
    main()