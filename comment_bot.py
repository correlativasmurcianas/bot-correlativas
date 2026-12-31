"""Bot de comentarios y DM Inbox para Instagram + comentarios ARCHIVO en Facebook (v2.3).

Variables opcionales:
- FACEBOOK_AUTO_REPLY_ENABLED: "1" (por defecto) para responder comentarios ARCHIVO en Facebook Page.
- URL_LEAD_MAGNET_ARCHIVO / LANDING_BASE_URL: respaldo HTTPS seguro para entregar el Dossier ARCHIVO
  en Facebook cuando no hay enlace directo exacto del recorte.
"""

import inspect
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ecosistema_contratos import redactar_secretos, url_publica_segura
import ia_comite
import meta_api
import requests
from curl_cffi import requests as cffi_requests
from google import genai
from google.genai import types
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

try:
    from rapidfuzz import fuzz as _rf_fuzz
except ImportError:
    _rf_fuzz = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
URL_LEAD_MAGNET_ARCHIVO = os.environ.get("URL_LEAD_MAGNET_ARCHIVO", "").strip()
LANDING_BASE_URL = os.environ.get("LANDING_BASE_URL", "").strip()
FB_AUTO_REPLY_ENABLED = os.environ.get("FACEBOOK_AUTO_REPLY_ENABLED", "1").strip() != "0"

META_IG_ID = os.environ.get("META_IG_ID", "").strip()
META_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()
META_PAGE_ID = os.environ.get("META_PAGE_ID", "").strip() or "1398033763392280"
META_GRAPH_VERSION = os.environ.get("META_GRAPH_VERSION", "v27.0").strip()
MI_USERNAME = "lascorrelativasmurcianas"
IGNORAR_USERNAMES = {MI_USERNAME} | {
    u.strip().lower() for u in os.environ.get("IGNORAR_USERNAMES", "").split(",") if u.strip()
}
GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if len(k.strip()) > 8]

KW_ARCHIVO = re.compile(
    r"\b(archivo|facsimil|facsímil|documento|original|pdf|recorte|ejemplar|enlace|link)\b",
    re.IGNORECASE,
)

STOP_WORDS_CAP = {
    "murcia",
    "semana",
    "santa",
    "archivo",
    "documento",
    "cofradia",
    "procesion",
    "comenta",
}

_REGLAS_COFRADIAS: tuple[tuple[str, tuple[str, ...]], ...] = (
    # Orden estricto: reglas específicas antes que genéricas (Rescate vs Esperanza/Jesús)
    ("rescate", ("rescate", "maria santisima de la esperanza", "virgen de la esperanza")),
    ("esperanza", ("cristo de la esperanza", "cofradia de la esperanza", "esperanza")),
    ("perdon", ("perdon",)),
    ("salud", ("salud",)),
    ("caridad", ("caridad",)),
    ("amparo", ("amparo",)),
    ("fe", ("cristo de la fe", "cofradia de la fe", "hermandad de la fe", "capuchinos")),
    ("sangre", ("sangre", "coloraos", "colorao", "preciosisima sangre")),
    ("refugio", ("refugio", "procesion del silencio", "del silencio")),
    ("misericordia", ("misericordia",)),
    ("servitas", ("servitas", "angustias")),
    ("sepulcro", ("santo sepulcro", "santo entierro", "sepulcro")),
    ("yacente", ("yacente", "virgen de la luz", "nuestra senora de la luz")),
    ("resucitado", ("resucitado", "resurreccion")),
    (
        "jesus",
        (
            "salzillos",
            "nuestro padre jesus nazareno",
            "cofradia de nuestro padre jesus",
            "cofradia de jesus",
            "padre jesus",
        ),
    ),
)

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

_HTTP = requests.Session()
sheets_svc = None


def _get_sheets_svc():
    global sheets_svc
    if sheets_svc is None:
        if not SA_KEY_RAW:
            raise RuntimeError("Falta la variable de entorno GCP_SA_KEY.")
        sa_key_json = json.loads(SA_KEY_RAW)
        creds = service_account.Credentials.from_service_account_info(
            sa_key_json, scopes=["https://www.googleapis.com/auth/spreadsheets"]
        )
        sheets_svc = build("sheets", "v4", credentials=creds)
    return sheets_svc


def _log_seguro(msg: object) -> str:
    s = redactar_secretos(str(msg or ""))
    for sec in (WEBAPP_SECRET, META_TOKEN):
        if sec and len(sec) >= 8:
            s = s.replace(sec, "***")
    for k in GEMINI_KEYS:
        if len(k) >= 10:
            s = s.replace(k, "***")
    return s


def _norm(texto: object) -> str:
    if texto is None:
        return ""
    s = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", str(texto))
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", s.lower()).strip()


def _clave_cof(texto: object) -> str:
    n = _norm(texto)
    if not n or n in ("general", "otros"):
        return ""
    if n in ("fe", "la fe"):
        return "fe"
    if n in ("jesus", "salzillo", "salzillos", "nuestro padre jesus"):
        return "jesus"
    if n in ("silencio", "el silencio"):
        return "refugio"
    if n in ("soledad", "la soledad"):
        return "yacente"
    for clave, alias in _REGLAS_COFRADIAS:
        if any(re.search(rf"\b{re.escape(a)}\b", n) for a in alias):
            return clave
    return ""


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"} if token else {}


def _sheets_exec(req):
    for intento in range(4):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 3:
                time.sleep(10 * (intento + 1))
                continue
            raise
        except (requests.exceptions.RequestException, TimeoutError, OSError):
            if intento < 3:
                time.sleep(5 * (intento + 1))
                continue
            raise


def _sanear_celda_sheet(val: object) -> str:
    s = str(val or "").strip()
    return ("'" + s) if (s and s[0] in ("=", "+", "-", "@", "\t", "\r")) else s


def _ahora_es(fmt: str) -> str:
    return datetime.now(TZ_ES).strftime(fmt)


def _url_respaldo_archivo_fb() -> str:
    for raw in (URL_LEAD_MAGNET_ARCHIVO, LANDING_BASE_URL):
        u = raw.strip()
        if u.startswith("https://") and url_publica_segura(u, verificar_dns=False):
            return u
    return ""


def _registrar_comentario_respondido(
    comment_id: str,
    post_id: str,
    user: str,
    texto: str,
    tipo: str,
) -> None:
    svc = _get_sheets_svc()
    _sheets_exec(
        svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID,
            range="'Comentarios_Respondidos'!A:F",
            valueInputOption="RAW",
            body={
                "values": [[
                    comment_id,
                    post_id or "-",
                    _sanear_celda_sheet(user),
                    _sanear_celda_sheet(texto[:150]),
                    tipo,
                    _ahora_es("%Y-%m-%d %H:%M"),
                ]]
            },
        )
    )


def obtener_page_access_token() -> tuple[str, str]:
    try:
        r = cffi_requests.get(
            meta_api.meta_url(META_PAGE_ID, META_GRAPH_VERSION),
            params={"fields": "access_token"},
            headers=_auth_headers(META_TOKEN),
            timeout=15,
        ).json()
        if r.get("access_token"):
            return META_PAGE_ID, str(r["access_token"])
    except Exception as e:
        print(f"   [comment_bot L235] {type(e).__name__}: {str(e)[:60]}")
    try:
        acc = cffi_requests.get(
            meta_api.meta_url("me/accounts", META_GRAPH_VERSION),
            headers=_auth_headers(META_TOKEN),
            timeout=15,
        ).json()
        for p in acc.get("data") or []:
            if p.get("id") and p.get("access_token"):
                return str(p["id"]), str(p["access_token"])
    except Exception as e:
        print(f"   [comment_bot L246] {type(e).__name__}: {str(e)[:60]}")
    return META_PAGE_ID, META_TOKEN


def asegurar_pestanas() -> None:
    svc = _get_sheets_svc()
    meta = _sheets_exec(svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if "Comentarios_Respondidos" not in existentes:
        _sheets_exec(
            svc.spreadsheets().batchUpdate(
                spreadsheetId=SHEET_ID,
                body={"requests": [{"addSheet": {"properties": {"title": "Comentarios_Respondidos"}}}]},
            )
        )
        _sheets_exec(
            svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range="'Comentarios_Respondidos'!A1:F1",
                valueInputOption="RAW",
                body={"values": [["Comment_ID", "Post_ID", "Usuario", "Texto", "Tipo_Respuesta", "Fecha"]]},
            )
        )
    if "Historial_DM_Archivo" not in existentes:
        _sheets_exec(
            svc.spreadsheets().batchUpdate(
                spreadsheetId=SHEET_ID,
                body={"requests": [{"addSheet": {"properties": {"title": "Historial_DM_Archivo"}}}]},
            )
        )
        _sheets_exec(
            svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range="'Historial_DM_Archivo'!A1:I1",
                valueInputOption="RAW",
                body={
                    "values": [[
                        "ID_Evento",
                        "Post_ID",
                        "Usuario",
                        "Fecha_Envio_ES",
                        "URL_Drive_Enviada",
                        "Canal_Estado",
                        "Archivo_Enviado",
                        "Latencia_Seg",
                        "Post_Origen",
                    ]]
                },
            )
        )


def leer_hoja(nombre: str) -> list[list]:
    try:
        svc = _get_sheets_svc()
        return (
            _sheets_exec(
                svc.spreadsheets().values().get(
                    spreadsheetId=SHEET_ID,
                    range=f"'{nombre}'!A1:P",
                )
            ).get("values", [])
        )
    except Exception:
        return []


def _obtener_hojas_archivo(cache: dict) -> tuple[list, list, list, list]:
    if not cache:
        cache["prog"] = leer_hoja("Programadas_IG")
        cache["hem"] = leer_hoja("Hemeroteca")
        cache["reels"] = leer_hoja("Cola_Reels")
        cache["stories"] = leer_hoja("Historial_Historias_IG")
    return cache["prog"], cache["hem"], cache["reels"], cache["stories"]


def _limpiar_respuesta_ia(txt: object) -> str:
    return str(txt or "").strip().replace('"', "")[:240]


def _llamar_ia_comite_texto(prompt: str, max_seg: int = 35, max_tokens: int = 220) -> dict | None:
    if ia_comite is None:
        return None
    fn = ia_comite.analizar_texto_multimotor
    kwargs: dict = {"inicio": time.time(), "max_seg": max_seg}
    try:
        if "max_tokens" in inspect.signature(fn).parameters:
            kwargs["max_tokens"] = max_tokens
    except (TypeError, ValueError):
        pass
    return fn(prompt, **kwargs)


def llamar_ia_respuesta(comentario: str, caption_post: str, usuario: str) -> str:
    prompt = (
        f"Eres el archivero de '@{MI_USERNAME}' (Semana Santa e historia de Murcia).\n"
        f"Un seguidor (@{usuario}) ha comentado:\n\"{comentario}\"\n\n"
        f"Contexto de la publicación:\n{caption_post[:600]}\n\n"
        "Responde con respeto, rigor cofrade y cercanía en MÁXIMO 22 palabras. "
        "Si señala un error histórico o da un dato, agradécelo y di que lo revisaremos en el archivo. "
        "NUNCA pidas que comente ARCHIVO. Sin comillas ni hashtags.\n"
        'SOLO JSON: {"respuesta": "..."}'
    )
    d = _llamar_ia_comite_texto(prompt, max_seg=35, max_tokens=220)
    if isinstance(d, dict) and str(d.get("respuesta") or "").strip():
        return _limpiar_respuesta_ia(d["respuesta"])

    modelos_gemini = (
        ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=True)
        if ia_comite is not None
        else ["gemini-3.5-flash-lite", "gemini-helium", "gemini-4-hydrogen"]
    )
    for k in GEMINI_KEYS:
        try:
            client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=15_000))
        except Exception:
            continue
        for mod in modelos_gemini:
            try:
                resp = client.models.generate_content(
                    model=mod,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.2,
                    ),
                )
                txt_raw = getattr(resp, "text", "") or ""
                if txt_raw.strip():
                    parsed = ia_comite._extraer_json(txt_raw) if ia_comite is not None else None
                    txt_r = (parsed.get("respuesta") if isinstance(parsed, dict) else txt_raw) or ""
                    if str(txt_r).strip():
                        return _limpiar_respuesta_ia(txt_r)
            except Exception:
                continue
    return "¡Muchas gracias por tu aportación y por acompañarnos en la memoria de la Semana Santa de Murcia!"


def _buscar_original_en_drive_por_folder(folder_id: str) -> tuple[str | None, str | None, bool]:
    if not DRIVE_UPLOAD_URL or not folder_id:
        return None, None, False
    if not DRIVE_UPLOAD_URL.startswith("https://") or not url_publica_segura(DRIVE_UPLOAD_URL, verificar_dns=True):
        return None, None, True
    fid = folder_id.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in folder_id else folder_id
    params = {"cron": "buscar_original", "folderId": fid}
    if WEBAPP_SECRET:
        params["secret"] = WEBAPP_SECRET
    for intento in range(2):
        try:
            resp_raw = _HTTP.get(DRIVE_UPLOAD_URL, params=params, timeout=22)
            if resp_raw.status_code == 200 and resp_raw.text.strip().startswith("{"):
                resp = resp_raw.json()
                u_resp = str(resp.get("url") or "").strip()
                if resp.get("encontrado") and u_resp and url_publica_segura(u_resp, verificar_dns=False):
                    return u_resp, str(resp.get("nombre") or "documento"), False
                return None, None, False
        except Exception as e:
            print(f"   [Aviso Drive folderId intento {intento + 1}] {_log_seguro(e)}")
            time.sleep(1.5)
    return None, None, True


def _extraer_drive_id_seguro(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", s) or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", s)
    if m:
        return m.group(1)
    if re.fullmatch(r"[a-zA-Z0-9_-]{25,}", s):
        return s
    return ""


def _puntuar_fila_hemeroteca(
    cap_low: str,
    cof_cap: str,
    anios_cap: set[str],
    pals_cap: set[str],
    r: list,
) -> tuple[int, str, str] | None:
    arch = str(r[0] if len(r) > 0 else "").strip()
    if not arch or "descartad" in _norm(r[7] if len(r) > 7 else ""):
        return None
    cof_row = _clave_cof(r[3] if len(r) > 3 else "")
    if cof_cap and cof_row and cof_cap != cof_row:
        return None
    texto_fila = _norm(" ".join(str(x) for x in r[1:6]))
    if anios_cap and not any(a in texto_fila or a in arch for a in anios_cap):
        return None
    score = sum(4 for a in anios_cap if a in texto_fila or a in arch)
    pals_row = set(re.findall(r"[a-z]{5,}", texto_fila))
    coinc_exactas = pals_cap & pals_row
    score += len(coinc_exactas)
    if _rf_fuzz is not None:
        restantes_cap = pals_cap - coinc_exactas
        restantes_row = pals_row - coinc_exactas
        for wc in restantes_cap:
            if len(wc) >= 6 and any(
                len(wr) >= 6 and _rf_fuzz.ratio(wc, wr) >= 88 for wr in restantes_row
            ):
                score += 1
    if cof_cap and cof_cap == cof_row:
        score += 3
    if score < 8:
        return None
    url_hem = str(r[9] if len(r) > 9 else "").strip()
    return score, arch, url_hem


def buscar_url_archivo_post(
    post_id: str,
    caption: str,
    prog_rows: list,
    hem_rows: list,
    cola_reels_rows: list,
    hist_stories_rows: list,
    post_url: str = "",
) -> tuple[str | None, str | None, str]:
    cap_norm = re.sub(r"\s+", " ", (caption or "").lower())[:70]
    hubo_err_red = False

    for r in prog_rows[1:]:
        res_ig = str(r[9] if len(r) > 9 else "")
        cap_r = re.sub(r"\s+", " ", str(r[7] if len(r) > 7 else "").lower())[:70]
        if (
            (post_id and post_id in res_ig)
            or (post_url and post_url in res_ig)
            or (len(cap_norm) > 20 and cap_r == cap_norm)
        ):
            folder_id = str(r[5] if len(r) > 5 else "").strip()
            if folder_id:
                u, nom, err_red = _buscar_original_en_drive_por_folder(folder_id)
                if u:
                    return u, nom, "EXACTO_PROGRAMADAS"
                hubo_err_red = hubo_err_red or err_red

    for r in cola_reels_rows[1:]:
        cap_c = re.sub(r"\s+", " ", str(r[6] if len(r) > 6 else "").lower())[:70]
        url_r = str(r[14] if len(r) > 14 else "")
        if (post_id and post_id in url_r) or (len(cap_norm) > 20 and cap_c == cap_norm):
            orig_fid = _extraer_drive_id_seguro(str(r[9] if len(r) > 9 else ""))
            if orig_fid:
                return (
                    f"https://drive.google.com/file/d/{orig_fid}/view",
                    "documento_original",
                    "EXACTO_COLA_REELS",
                )
            f_id = str(r[5] if len(r) > 5 else "").strip()
            if f_id:
                u, nom, err_red = _buscar_original_en_drive_por_folder(f_id)
                if u:
                    return u, nom, "EXACTO_REELS_FOLDER"
                hubo_err_red = hubo_err_red or err_red

    for r in hist_stories_rows[1:]:
        id_st = str(r[0] if len(r) > 0 else "").strip()
        id_meta = str(r[7] if len(r) > 7 else "").strip()
        if post_id and post_id == id_meta and id_st.upper().startswith("FOTO_"):
            fid = id_st[5:].strip()
            if fid:
                return (
                    f"https://drive.google.com/file/d/{fid}/view",
                    str(r[2] if len(r) > 2 else "fotografia_historica"),
                    "EXACTO_STORY_FOTO",
                )

    cap_low = _norm(caption)
    cof_cap = _clave_cof(caption)
    anios_cap = set(re.findall(r"\b(1[789]\d{2}|20[0-3]\d)\b", cap_low))
    pals_cap = {w for w in re.findall(r"[a-z]{5,}", cap_low) if w not in STOP_WORDS_CAP}

    cands_hem = []
    for r in hem_rows[1:]:
        hit = _puntuar_fila_hemeroteca(cap_low, cof_cap, anios_cap, pals_cap, r)
        if hit is not None:
            cands_hem.append(hit)

    cands_hem.sort(key=lambda x: x[0], reverse=True)
    if cands_hem:
        if len(cands_hem) >= 2 and cands_hem[0][0] == cands_hem[1][0]:
            return None, None, "EMPATE_HEMEROTECA_INSEGURO"
        _, best_arch, best_url_hem = cands_hem[0]
        if best_url_hem.startswith("https://") and url_publica_segura(best_url_hem, verificar_dns=False):
            return best_url_hem, best_arch, "EXACTO_HEMEROTECA_URL"
        if not DRIVE_UPLOAD_URL:
            return None, None, "SIN_WEBAPP"
        params = {"cron": "buscar_original", "nombre": best_arch}
        if WEBAPP_SECRET:
            params["secret"] = WEBAPP_SECRET
        try:
            resp_raw = _HTTP.get(DRIVE_UPLOAD_URL, params=params, timeout=20)
            if resp_raw.status_code == 200 and resp_raw.text.strip().startswith("{"):
                resp = resp_raw.json()
                u_resp = str(resp.get("url") or "").strip()
                if resp.get("encontrado") and u_resp and url_publica_segura(u_resp, verificar_dns=False):
                    return u_resp, str(resp.get("nombre") or best_arch), "EXACTO_HEMEROTECA_DRIVE"
        except Exception as e:
            print(f"   [Aviso Drive Hemeroteca] {_log_seguro(e)}")
            hubo_err_red = True

    if hubo_err_red:
        return None, None, "ERROR_WEBAPP"
    return None, None, ("SIN_WEBAPP" if not DRIVE_UPLOAD_URL else "SIN_ARCHIVO_EN_BASE")


def _buscar_info_post_por_url_o_id(media_id: str, media_url: str, posts_cache: dict) -> tuple[str, str, str]:
    if media_id and media_id in posts_cache:
        p = posts_cache[media_id]
        return media_id, str(p.get("caption") or ""), str(p.get("permalink") or media_url)
    if media_id:
        try:
            r = cffi_requests.get(
                meta_api.meta_url(media_id, META_GRAPH_VERSION),
                params={"fields": "id,caption,permalink"},
                headers=_auth_headers(META_TOKEN),
                timeout=12,
            ).json()
            if r.get("id") and "error" not in r:
                posts_cache[str(r["id"])] = r
                return str(r["id"]), str(r.get("caption") or ""), str(r.get("permalink") or media_url)
        except Exception as e:
            print(f"   [comment_bot L568] {type(e).__name__}: {str(e)[:60]}")
    if media_url:
        u_clean = media_url.split("?")[0].rstrip("/")
        for pid, p in posts_cache.items():
            if u_clean and u_clean in str(p.get("permalink") or ""):
                return pid, str(p.get("caption") or ""), str(p.get("permalink") or media_url)
    return media_id, "", media_url


def enviar_dm_privado(recipient_obj: dict, texto_dm: str, page_id: str, page_token: str) -> tuple[bool, str]:
    err = ""
    for endpoint, tok in (
        (meta_api.meta_url(f"{page_id}/messages", META_GRAPH_VERSION), page_token),
        (meta_api.meta_url(f"{META_IG_ID}/messages", META_GRAPH_VERSION), META_TOKEN),
    ):
        try:
            r = _HTTP.post(
                endpoint,
                headers=_auth_headers(tok),
                json={"recipient": recipient_obj, "message": {"text": texto_dm}},
                timeout=15,
            )
            if r.status_code == 200 and ("message_id" in r.text or "recipient_id" in r.text):
                return True, "OK"
            err = f"HTTP {r.status_code}: {_log_seguro(r.text[:180])}"
        except Exception as e:
            err = _log_seguro(e)
    return False, err


def responder_comentario_publico(comment_id: str, texto: str) -> tuple[bool, str]:
    err = ""
    for intento in range(2):
        try:
            r = _HTTP.post(
                meta_api.meta_url(f"{comment_id}/replies", META_GRAPH_VERSION),
                headers=_auth_headers(META_TOKEN),
                data={"message": texto},
                timeout=15,
            )
            if r.status_code == 200:
                return True, "OK"
            err = f"HTTP {r.status_code}: {_log_seguro(r.text[:220])}"
            if r.status_code in (429, 500, 502, 503, 504) and intento == 0:
                time.sleep(2.0)
                continue
            return False, err
        except Exception as e:
            err = _log_seguro(e)
            if intento == 0:
                time.sleep(2.0)
                continue
    return False, err


def responder_comentario_facebook(comment_id: str, texto: str, page_token: str) -> tuple[bool, str]:
    err = ""
    for intento in range(2):
        try:
            r = _HTTP.post(
                meta_api.meta_url(f"{comment_id}/comments", META_GRAPH_VERSION),
                headers=_auth_headers(page_token),
                data={"message": texto[:1800]},
                timeout=15,
            )
            if r.status_code == 200:
                return True, "OK"
            err = f"HTTP {r.status_code}: {_log_seguro(r.text[:200])}"
            if r.status_code in (429, 500, 502, 503, 504) and intento == 0:
                time.sleep(2.0)
                continue
            return False, err
        except Exception as e:
            err = _log_seguro(e)
            if intento == 0:
                time.sleep(2.0)
                continue
    return False, err


def _registrar_envio_dm(
    ev_id: str,
    post_id: str,
    user: str,
    url_drive: str,
    canal_estado: str,
    nom_arch: str,
    lat_seg: int,
    post_tit: str,
) -> None:
    svc = _get_sheets_svc()
    _sheets_exec(
        svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID,
            range="'Historial_DM_Archivo'!A:I",
            valueInputOption="RAW",
            body={
                "values": [[
                    ev_id,
                    post_id,
                    _sanear_celda_sheet(user),
                    _ahora_es("%d/%m/%Y %H:%M:%S"),
                    url_drive or "",
                    canal_estado,
                    _sanear_celda_sheet(nom_arch or ""),
                    lat_seg,
                    _sanear_celda_sheet((post_tit or "")[:75]),
                ]]
            },
        )
    )


def _extraer_post_compartido_de_msg(msg: dict) -> tuple[str, str, str]:
    for att in (msg.get("attachments") or {}).get("data") or []:
        tp = str(att.get("type") or "").lower()
        pay = att.get("payload") or {}
        if tp in ("ig_post", "ig_reel", "share", "post", "reel", "media_share"):
            mid = str(pay.get("ig_post_media_id") or pay.get("id") or "")
            murl = str(pay.get("url") or att.get("url") or "")
            mtit = str(pay.get("title") or "")
            if mid or murl or mtit:
                return mid, murl, mtit
    for sh in (msg.get("shares") or {}).get("data") or []:
        mid = str(sh.get("id") or "")
        murl = str(sh.get("link") or sh.get("url") or "")
        mtit = str(sh.get("description") or sh.get("name") or "")
        if mid or murl or mtit:
            return mid, murl, mtit
    st = msg.get("story") or {}
    if isinstance(st, dict) and (st.get("id") or st.get("url")):
        return str(st.get("id") or ""), str(st.get("url") or ""), ""
    return "", "", ""


def atender_comentarios_facebook(
    page_id: str,
    page_token: str,
    ya_ids: set,
    pares_enviados: set,
    hojas_cache: dict,
    ahora_utc: datetime,
    max_respuestas: int = 5,
) -> int:
    """Responde comentarios ARCHIVO en Facebook Page v27.0 sin inventar enlaces."""
    if not FB_AUTO_REPLY_ENABLED or not page_id or not page_token:
        return 0
    try:
        r_posts = cffi_requests.get(
            meta_api.meta_url(f"{page_id}/published_posts", META_GRAPH_VERSION),
            params={
                "fields": "id,message,created_time,permalink_url,comments.summary(total_count)",
                "limit": 10,
            },
            headers=_auth_headers(page_token),
            timeout=15,
        ).json()
    except Exception as exc:
        print(f"   [Aviso FB posts] {_log_seguro(exc)[:140]}")
        return 0
    if not isinstance(r_posts, dict) or "error" in r_posts:
        if isinstance(r_posts, dict) and "error" in r_posts:
            print(f"   [Aviso FB posts API] {_log_seguro(r_posts['error'])[:160]}")
        return 0

    url_respaldo = _url_respaldo_archivo_fb()
    atendidos_fb = 0
    for post in r_posts.get("data") or []:
        if atendidos_fb >= max_respuestas:
            break
        if not isinstance(post, dict):
            continue
        post_id = str(post.get("id") or "").strip()
        if not post_id:
            continue
        total_coms = int((((post.get("comments") or {}).get("summary") or {}).get("total_count")) or 0)
        if total_coms <= 0:
            continue
        mensaje_post = str(post.get("message") or "")
        permalink_post = str(post.get("permalink_url") or "")

        try:
            r_coms = cffi_requests.get(
                meta_api.meta_url(f"{post_id}/comments", META_GRAPH_VERSION),
                params={
                    "fields": "id,message,from,created_time,comments{from}",
                    "limit": 20,
                },
                headers=_auth_headers(page_token),
                timeout=15,
            ).json()
        except Exception:
            continue
        if not isinstance(r_coms, dict) or "error" in r_coms:
            continue

        for c in r_coms.get("data") or []:
            if atendidos_fb >= max_respuestas:
                break
            if not isinstance(c, dict):
                continue
            cid_raw = str(c.get("id") or "").strip()
            cid_key = f"fb_{cid_raw}"
            txt = str(c.get("message") or "").strip()
            if not cid_raw or cid_key in ya_ids or not KW_ARCHIVO.search(txt):
                continue
            frm = c.get("from") or {}
            frm_id = str(frm.get("id") or "").strip() if isinstance(frm, dict) else ""
            if frm_id and frm_id == page_id:
                ya_ids.add(cid_key)
                continue
            respuestas_prev = (c.get("comments") or {}).get("data") or []
            if any(
                isinstance(rp, dict)
                and isinstance(rp.get("from"), dict)
                and str(rp["from"].get("id") or "") == page_id
                for rp in respuestas_prev
            ):
                ya_ids.add(cid_key)
                continue
            try:
                ts_raw = str(c.get("created_time") or "")
                if ts_raw.endswith("Z"):
                    ts_raw = ts_raw[:-1] + "+00:00"
                if re.search(r"[+-]\d{4}$", ts_raw):
                    ts_raw = ts_raw[:-2] + ":" + ts_raw[-2:]
                dt_c = datetime.fromisoformat(ts_raw)
                if dt_c.tzinfo is None:
                    dt_c = dt_c.replace(tzinfo=timezone.utc)
                if (ahora_utc - dt_c).days > 6:
                    continue
            except Exception:
                dt_c = ahora_utc

            user = str((frm.get("name") if isinstance(frm, dict) else "") or "seguidor").strip()
            if (post_id, user.lower()) in pares_enviados:
                ya_ids.add(cid_key)
                continue

            prog_rows, hem_rows, cola_reels_rows, hist_stories_rows = _obtener_hojas_archivo(hojas_cache)
            url_arch, nom_arch, mot_b = buscar_url_archivo_post(
                post_id,
                mensaje_post,
                prog_rows,
                hem_rows,
                cola_reels_rows,
                hist_stories_rows,
                post_url=permalink_post,
            )
            if not url_arch and url_respaldo:
                url_arch = url_respaldo
                nom_arch = "Dossier ARCHIVO gratuito"
                mot_b = "LANDING_RESPALDO_FB"
            if not url_arch:
                print(f"   [ALERTA FB COMENTARIO] Sin URL exacta ni respaldo para {post_id} ({mot_b}).")
                continue

            reply_txt = (
                f"¡Hola {user}! Gracias por tu interés. Aquí tienes acceso a {nom_arch} "
                f"de @lascorrelativasmurcianas: {url_arch}"
            )
            ok_fb, err_fb = responder_comentario_facebook(cid_raw, reply_txt, page_token)
            if ok_fb:
                lat_seg = max(1, int((datetime.now(timezone.utc) - dt_c).total_seconds()))
                atendidos_fb += 1
                ya_ids.add(cid_key)
                pares_enviados.add((post_id, user.lower()))
                tipo_fb = f"FB_ARCHIVO_OK({mot_b})"
                _registrar_comentario_respondido(cid_key, post_id, user, txt, tipo_fb)
                _registrar_envio_dm(cid_key, post_id, user, url_arch, "BOT_5M_" + tipo_fb, nom_arch or "", lat_seg, mensaje_post)
                print(f"   ✓ [FB ARCHIVO {lat_seg}s] {user} -> {nom_arch} ({mot_b})")
                time.sleep(1.0)
            else:
                print(f"   [Aviso FB reply] {err_fb}")
    return atendidos_fb


def atender_mensajes_privados_dm(
    page_id: str,
    page_token: str,
    ya_ids: set,
    pares_enviados: set,
    hojas_cache: dict,
    posts_cache: dict,
    ahora_utc: datetime,
) -> int:
    convs = []
    for base_id, tok in ((page_id, page_token), (META_IG_ID, META_TOKEN)):
        try:
            r = cffi_requests.get(
                meta_api.meta_url(f"{base_id}/conversations", META_GRAPH_VERSION),
                params={
                    "platform": "instagram",
                    "fields": "id,updated_time,messages.limit(10){id,created_time,from,message,attachments,shares,story}",
                    "limit": 15,
                },
                headers=_auth_headers(tok),
                timeout=16,
            ).json()
            if "error" not in r and r.get("data"):
                convs = r["data"]
                break
        except Exception as e:
            print(f"   [comment_bot L871] {type(e).__name__}: {str(e)[:60]}")

    if not convs:
        return 0

    atendidos_dm = 0
    for conv in convs:
        if atendidos_dm >= 6:
            break
        msgs = (conv.get("messages") or {}).get("data") or []
        if not msgs:
            continue

        msgs_ord = sorted(msgs, key=lambda m: str(m.get("created_time") or ""))
        ultimo_post_id = ultimo_post_url = ultimo_post_tit = ""
        ultimo_pedido_kw = None

        for m in msgs_ord:
            mid = str(m.get("id") or "")
            frm = m.get("from") or {}
            frm_id = str(frm.get("id") or "")
            frm_user = str(frm.get("username") or frm.get("name") or frm_id or "seguidor").strip()
            if (frm_id in (page_id, META_IG_ID)) or (frm_user.lower() in IGNORAR_USERNAMES):
                ultimo_pedido_kw = None
                continue
            try:
                dt_m = datetime.strptime(m.get("created_time", ""), "%Y-%m-%dT%H:%M:%S%z")
                if (ahora_utc - dt_m).total_seconds() > 86400:
                    continue
            except Exception:
                dt_m = ahora_utc

            p_id, p_url, p_tit = _extraer_post_compartido_de_msg(m)
            if p_id or p_url or p_tit:
                ultimo_post_id, ultimo_post_url, ultimo_post_tit = p_id, p_url, p_tit

            txt_m = str(m.get("message") or "").strip()
            if mid and mid not in ya_ids and KW_ARCHIVO.search(txt_m):
                ultimo_pedido_kw = (mid, frm_id, frm_user, txt_m, dt_m)

        if not ultimo_pedido_kw or not (ultimo_post_id or ultimo_post_url or ultimo_post_tit):
            continue

        mid, sender_igsid, user, txt_m, dt_m = ultimo_pedido_kw
        if not sender_igsid:
            continue

        pid_real, cap_real, link_real = _buscar_info_post_por_url_o_id(
            ultimo_post_id, ultimo_post_url, posts_cache
        )
        if pid_real and (pid_real, user.lower()) in pares_enviados:
            ya_ids.add(mid)
            continue

        cap_busq = cap_real or ultimo_post_tit
        prog_rows, hem_rows, cola_reels_rows, hist_stories_rows = _obtener_hojas_archivo(hojas_cache)
        url_drive, nom_arch, mot_b = buscar_url_archivo_post(
            pid_real, cap_busq, prog_rows, hem_rows, cola_reels_rows, hist_stories_rows, post_url=link_real
        )
        if not url_drive:
            print(f"   [ALERTA DM INBOX] No se envió archivo para '{pid_real or cap_busq[:45]}' ({mot_b})")
            if mot_b in ("SIN_ARCHIVO_EN_BASE", "EMPATE_HEMEROTECA_INSEGURO"):
                ya_ids.add(mid)
                _registrar_comentario_respondido(mid, pid_real or "-", user, txt_m, f"DM_PENDIENTE_MANUAL({mot_b})")
            continue

        dm_ok, dm_err = enviar_dm_privado(
            {"id": str(sender_igsid)},
            f"¡Hola @{user}! Aquí tienes el documento histórico original ({nom_arch}) de @{MI_USERNAME}:\n\n{url_drive}",
            page_id,
            page_token,
        )
        if dm_ok:
            lat_seg = max(1, int((datetime.now(timezone.utc) - dt_m).total_seconds()))
            atendidos_dm += 1
            ya_ids.add(mid)
            if pid_real:
                pares_enviados.add((pid_real, user.lower()))
            _registrar_comentario_respondido(mid, pid_real or "-", user, txt_m, f"DM_INBOX_OK({mot_b})")
            _registrar_envio_dm(
                mid, pid_real or "-", user, url_drive, f"DM_INBOX_OK({mot_b})", nom_arch or "", lat_seg, cap_busq
            )
            print(f"   ✓ [DM INBOX OK {lat_seg}s] @{user} -> {nom_arch} ({mot_b})")
            time.sleep(1.2)
        else:
            print(f"   [Aviso DM Inbox Meta] {dm_err}")

    return atendidos_dm


def _fetch_media(version: str) -> dict:
    return cffi_requests.get(
        meta_api.meta_url(f"{META_IG_ID}/media", version),
        params={"fields": "id,caption,comments_count,permalink", "limit": 25},
        headers=_auth_headers(META_TOKEN),
        timeout=15,
    ).json()


def main() -> None:
    global META_GRAPH_VERSION
    print("==================================================")
    print("  BOT COMENTARIOS IG/FB Y DM INBOX v2.3")
    print("==================================================")
    svc = _get_sheets_svc()
    asegurar_pestanas()
    META_GRAPH_VERSION = meta_api.resolver_version_meta(META_IG_ID, META_TOKEN, svc, SHEET_ID)
    page_id, page_token = obtener_page_access_token()

    ya_rows = leer_hoja("Comentarios_Respondidos")
    dm_rows = leer_hoja("Historial_DM_Archivo")
    ya_ids = {r[0] for r in ya_rows[1:] if r} | {r[0] for r in dm_rows[1:] if r}
    pares_enviados = {
        (str(r[1]).strip(), str(r[2]).strip().lower())
        for r in dm_rows[1:]
        if len(r) >= 3 and r[1] and r[2]
    }

    media_resp = _fetch_media(META_GRAPH_VERSION)
    if meta_api.es_error_version_obsoleta(media_resp):
        META_GRAPH_VERSION = meta_api.resolver_version_meta(
            META_IG_ID, META_TOKEN, svc, SHEET_ID, forzar_probe=True
        )
        media_resp = _fetch_media(META_GRAPH_VERSION)
    if "error" in media_resp:
        err_meta = media_resp["error"]
        if isinstance(err_meta, dict) and err_meta.get("code") == 190:
            raise RuntimeError(f"META_ACCESS_TOKEN caducado o revocado (code 190): {err_meta.get('message', '')}")
        raise RuntimeError(f"Error leyendo posts: {err_meta}")

    posts = media_resp.get("data", [])
    posts_cache = {str(p["id"]): p for p in posts if p.get("id")}
    hojas_cache: dict = {}
    ahora_utc = datetime.now(timezone.utc)
    atendidos_com = 0

    for post in posts:
        post_id = post["id"]
        caption = post.get("caption") or ""
        if (post.get("comments_count") or 0) == 0:
            continue

        try:
            c_resp = cffi_requests.get(
                meta_api.meta_url(f"{post_id}/comments", META_GRAPH_VERSION),
                params={
                    "fields": "id,text,username,from{id,username},timestamp,replies{username}",
                    "limit": 25,
                },
                headers=_auth_headers(META_TOKEN),
                timeout=15,
            ).json()
        except Exception:
            continue
        if "error" in c_resp:
            continue

        for c in c_resp.get("data") or []:
            cid = str(c.get("id", ""))
            user = str(c.get("username") or (c.get("from") or {}).get("username") or "hermano").strip()
            txt = str(c.get("text", "")).strip()

            if not cid or cid in ya_ids or user.lower() in IGNORAR_USERNAMES:
                continue
            if any(
                str(rp.get("username", "")).lower() == MI_USERNAME
                for rp in (c.get("replies") or {}).get("data") or []
            ):
                ya_ids.add(cid)
                continue
            try:
                dt_c = datetime.strptime(c["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
                if (ahora_utc - dt_c).days > 6:
                    continue
            except Exception:
                dt_c = ahora_utc

            if KW_ARCHIVO.search(txt):
                if (post_id, user.lower()) in pares_enviados:
                    ya_ids.add(cid)
                    continue
                prog_rows, hem_rows, cola_reels_rows, hist_stories_rows = _obtener_hojas_archivo(hojas_cache)
                url_drive, nom_arch, mot_b = buscar_url_archivo_post(
                    post_id,
                    caption,
                    prog_rows,
                    hem_rows,
                    cola_reels_rows,
                    hist_stories_rows,
                    post_url=str(post.get("permalink") or ""),
                )
                if not url_drive:
                    print(f"   [ALERTA COMENTARIO] Sin URL exacta para post {post_id} ({mot_b}); no se envía nada falso.")
                    if mot_b in ("SIN_ARCHIVO_EN_BASE", "EMPATE_HEMEROTECA_INSEGURO"):
                        ya_ids.add(cid)
                        _registrar_comentario_respondido(cid, post_id, user, txt, f"PENDIENTE_MANUAL({mot_b})")
                    continue
                dm_ok, dm_err = enviar_dm_privado(
                    {"comment_id": str(cid)},
                    f"¡Hola @{user}! Aquí tienes el documento histórico original ({nom_arch}) de @{MI_USERNAME}:\n\n{url_drive}",
                    page_id,
                    page_token,
                )
                if dm_ok:
                    pub_txt = f"¡Enviado por mensaje privado, @{user}! Revisa tus solicitudes de mensajes 📩📜"
                    tipo = f"DM+PUBLICO_OK({mot_b})"
                else:
                    print(f"   [Aviso DM Meta] {dm_err}")
                    pub_txt = f"¡Hola @{user}! Aquí tienes el documento original ({nom_arch}): {url_drive}"
                    tipo = f"PUBLICO_ENLACE({mot_b})"

                ok_pub, _ = responder_comentario_publico(cid, pub_txt)
                if dm_ok or ok_pub:
                    lat_seg = max(1, int((datetime.now(timezone.utc) - dt_c).total_seconds()))
                    atendidos_com += 1
                    ya_ids.add(cid)
                    pares_enviados.add((post_id, user.lower()))
                    _registrar_comentario_respondido(cid, post_id, user, txt, tipo)
                    _registrar_envio_dm(cid, post_id, user, url_drive, "BOT_5M_" + tipo, nom_arch or "", lat_seg, caption)
                    print(f"   ✓ [COMENTARIO->DM {lat_seg}s] @{user} -> {nom_arch} | {tipo}")
            else:
                if len(re.findall(r"[A-Za-záéíóúüñÁÉÍÓÚÜÑ]", txt)) < 3:
                    continue
                pub_txt = llamar_ia_respuesta(txt, caption, user)
                ok_pub, _ = responder_comentario_publico(cid, pub_txt)
                if ok_pub:
                    atendidos_com += 1
                    ya_ids.add(cid)
                    _registrar_comentario_respondido(cid, post_id, user, txt, "CONVERSACION_IA")

            time.sleep(1.0)
            if atendidos_com >= 10:
                break
        if atendidos_com >= 10:
            break

    atendidos_dm = atender_mensajes_privados_dm(
        page_id, page_token, ya_ids, pares_enviados, hojas_cache, posts_cache, ahora_utc
    )
    atendidos_fb = atender_comentarios_facebook(
        page_id, page_token, ya_ids, pares_enviados, hojas_cache, ahora_utc
    )
    print(
        f"-> Fin ciclo 5m: {atendidos_com} comentarios IG | {atendidos_dm} DMs directos IG | "
        f"{atendidos_fb} comentarios ARCHIVO FB | Hojas archivo cargadas: {'SÍ' if hojas_cache else 'NO (ahorro Sheets)'}"
    )


if __name__ == "__main__":
    main()