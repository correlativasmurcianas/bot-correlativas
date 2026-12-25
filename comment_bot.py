import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests
from curl_cffi import requests as cffi_requests
from google import genai
from google.genai import types
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

import meta_api

try:
    import ia_comite
    MODELOS_GEMINI = ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=True)
except Exception:
    ia_comite = None
    MODELOS_GEMINI = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()

META_IG_ID = os.environ.get("META_IG_ID", "").strip()
META_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()
META_PAGE_ID = os.environ.get("META_PAGE_ID", "").strip() or "1398033763392280"
META_GRAPH_VERSION = os.environ.get("META_GRAPH_VERSION", "v27.0").strip()
MI_USERNAME = "lascorrelativasmurcianas"
GEMINI_KEYS = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]

KW_ARCHIVO = re.compile(
    r"\b(archivo|facsimil|facsímil|documento|original|pdf|recorte|ejemplar|enlace|link)\b",
    re.IGNORECASE,
)

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1)) if False else timezone.utc

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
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


def _norm(txt: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(txt or "")) if unicodedata.category(c) != "Mn").lower().strip()


def _clave_cof(txt: str) -> str:
    t = _norm(txt)
    for k, pats in (
        ("amparo", ("amparo", "san nicolas")),
        ("fe", ("capuchin", "cofradia de la fe")),
        ("caridad", ("caridad",)),
        ("esperanza", ("esperanza", "san pedro")),
        ("perdon", ("perdon", "antolin")),
        ("salud", ("cristo de la salud", "cofradia de la salud")),
        ("yacente", ("yacente", "soledad", "san juan de dios")),
        ("rescate", ("rescate", "san juan")),
        ("sangre", ("sangre", "colorao")),
        ("refugio", ("refugio", "silencio")),
        ("jesus", ("cofradia de jesus", "salzillo", "nazareno", "moraos")),
        ("misericordia", ("misericordia", "san esteban")),
        ("servitas", ("servitas", "angustias")),
        ("sepulcro", ("sepulcro", "entierro")),
        ("resucitado", ("resucitado", "resurreccion")),
    ):
        if any(p in t for p in pats):
            return k
    return ""


def _sanear_celda_sheet(val) -> str:
    s = str(val or "").strip()
    return ("'" + s) if (s and s[0] in ("=", "+", "-", "@", "\t", "\r")) else s


def obtener_page_access_token() -> tuple[str, str]:
    try:
        r = cffi_requests.get(
            meta_api.meta_url(META_PAGE_ID, META_GRAPH_VERSION),
            params={"fields": "access_token", "access_token": META_TOKEN},
            timeout=15,
        ).json()
        if r.get("access_token"):
            return META_PAGE_ID, r["access_token"]
    except Exception:
        pass
    try:
        acc = cffi_requests.get(
            meta_api.meta_url("me/accounts", META_GRAPH_VERSION),
            params={"access_token": META_TOKEN},
            timeout=15,
        ).json()
        for p in (acc.get("data") or []):
            if p.get("id") and p.get("access_token"):
                return str(p["id"]), str(p["access_token"])
    except Exception:
        pass
    return META_PAGE_ID, META_TOKEN


def asegurar_pestanas():
    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if "Comentarios_Respondidos" not in existentes:
        _sheets_exec(sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": "Comentarios_Respondidos"}}}]},
        ))
        _sheets_exec(sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range="'Comentarios_Respondidos'!A1:F1", valueInputOption="RAW",
            body={"values": [["Comment_ID", "Post_ID", "Usuario", "Texto", "Tipo_Respuesta", "Fecha"]]},
        ))
    if "Historial_DM_Archivo" not in existentes:
        _sheets_exec(sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": "Historial_DM_Archivo"}}}]},
        ))
        _sheets_exec(sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range="'Historial_DM_Archivo'!A1:I1", valueInputOption="RAW",
            body={"values": [["ID_Evento", "Post_ID", "Usuario", "Fecha_Envio_ES", "URL_Drive_Enviada", "Canal_Estado", "Archivo_Enviado", "Latencia_Seg", "Post_Origen"]]},
        ))


def leer_hoja(nombre: str) -> list[list]:
    try:
        return _sheets_exec(sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1:R"
        )).get("values", [])
    except Exception:
        return []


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
    if ia_comite is not None:
        d = ia_comite.analizar_texto_multimotor(prompt, max_seg=35)
        if isinstance(d, dict) and str(d.get("respuesta") or "").strip():
            return str(d["respuesta"]).strip().replace('"', "")[:240]
    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=15_000))
        for mod in MODELOS_GEMINI:
            try:
                r = client.models.generate_content(model=mod, contents=prompt)
                if r.text and r.text.strip():
                    d = ia_comite._extraer_json(r.text) if ia_comite else None
                    txt_r = (d.get("respuesta") if isinstance(d, dict) else r.text) or ""
                    if str(txt_r).strip():
                        return str(txt_r).strip().replace('"', "")[:240]
            except Exception:
                pass
    return "¡Muchas gracias por tu aportación y por acompañarnos en la memoria de la Semana Santa de Murcia!"


def _buscar_original_en_drive_por_folder(folder_id: str) -> tuple[str | None, str | None, bool]:
    """Devuelve (url, nombre, hubo_error_red)."""
    if not DRIVE_UPLOAD_URL or not folder_id:
        return None, None, False
    fid = folder_id.split("folders/")[1].split("?")[0].split("/")[0] if "folders/" in folder_id else folder_id
    for intento in range(2):
        try:
            resp_raw = requests.get(
                DRIVE_UPLOAD_URL,
                params={"cron": "buscar_original", "folderId": fid, **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {})},
                timeout=22,
            )
            if resp_raw.status_code == 200 and resp_raw.text.strip().startswith("{"):
                resp = resp_raw.json()
                if resp.get("encontrado") and resp.get("url"):
                    return str(resp["url"]), str(resp.get("nombre") or "documento"), False
                return None, None, False
        except Exception as e:
            print(f"   [Aviso Drive folderId intento {intento + 1}] {e}")
            time.sleep(1.5)
    return None, None, True


def buscar_url_archivo_post(
    post_id: str,
    caption: str,
    prog_rows: list,
    hem_rows: list,
    cola_reels_rows: list,
    hist_stories_rows: list,
    post_url: str = "",
) -> tuple[str | None, str | None, str]:
    """
    Búsqueda de precisión 4 niveles (cero envíos falsos):
    1) Programadas_IG exacto -> Drive folder -> archivo original.
    2) Cola_Reels exacto -> Original_File_Id o Drive folder.
    3) Historial_Historias_IG (si responde a Story de Fototeca FOTO_ID).
    4) Hemeroteca solo si cofradía coincide, año + >=4 palabras (score>=8) y SIN empates.
    """
    if not DRIVE_UPLOAD_URL:
        return None, None, "SIN_WEBAPP"

    cap_norm = re.sub(r"\s+", " ", (caption or "").lower())[:70]
    hubo_err_red = False

    # Nivel 1: Programadas_IG
    for r in prog_rows[1:]:
        res_ig = str(r[9] if len(r) > 9 else "")
        cap_r = re.sub(r"\s+", " ", str(r[7] if len(r) > 7 else "").lower())[:70]
        if (post_id and post_id in res_ig) or (post_url and post_url in res_ig) or (len(cap_norm) > 20 and cap_r == cap_norm):
            folder_id = str(r[5] if len(r) > 5 else "").strip()
            if folder_id:
                u, nom, err_red = _buscar_original_en_drive_por_folder(folder_id)
                if u:
                    return u, nom, "EXACTO_PROGRAMADAS"
                hubo_err_red = hubo_err_red or err_red

    # Nivel 2: Cola_Reels (Original_File_Id en Col J o folder_id en Col F)
    for r in cola_reels_rows[1:]:
        cap_c = re.sub(r"\s+", " ", str(r[6] if len(r) > 6 else "").lower())[:70]
        url_r = str(r[14] if len(r) > 14 else "")
        if (post_id and post_id in url_r) or (len(cap_norm) > 20 and cap_c == cap_norm):
            orig_fid = str(r[9] if len(r) > 9 else "").strip()
            if orig_fid:
                m_id = re.search(r"/d/([a-zA-Z0-9_-]{15,})", orig_fid) or re.search(r"([a-zA-Z0-9_-]{15,})", orig_fid)
                if m_id:
                    return f"https://drive.google.com/file/d/{m_id.group(1)}/view", "documento_original", "EXACTO_COLA_REELS"
            f_id = str(r[5] if len(r) > 5 else "").strip()
            if f_id:
                u, nom, err_red = _buscar_original_en_drive_por_folder(f_id)
                if u:
                    return u, nom, "EXACTO_REELS_FOLDER"
                hubo_err_red = hubo_err_red or err_red

    # Nivel 3: Story de Fototeca inédita (si post_id es un ID de Story o coincide con texto de Story)
    for r in hist_stories_rows[1:]:
        id_st = str(r[0] if len(r) > 0 else "").strip()
        id_meta = str(r[7] if len(r) > 7 else "").strip()
        if post_id and post_id == id_meta and id_st.upper().startswith("FOTO_"):
            fid = id_st[5:].strip()
            return f"https://drive.google.com/file/d/{fid}/view", str(r[2] if len(r) > 2 else "fotografia_historica"), "EXACTO_STORY_FOTO"

    # Nivel 4: Hemeroteca estricta (cofradía compatible + año + >=4 palabras + sin empate)
    cap_low = _norm(caption)
    cof_cap = _clave_cof(caption)
    anios_cap = set(re.findall(r"\b(1[789]\d{2}|20[0-2]\d)\b", cap_low))
    pals_cap = {w for w in re.findall(r"[a-z]{5,}", cap_low) if w not in {"murcia", "semana", "santa", "archivo", "documento", "cofradia", "procesion", "comenta"}}

    cands_hem = []
    for r in hem_rows[1:]:
        arch = str(r[0] if len(r) > 0 else "").strip()
        if not arch or "descartad" in _norm(r[7] if len(r) > 7 else ""):
            continue
        cof_row = _clave_cof(r[3] if len(r) > 3 else "")
        if cof_cap and cof_row and cof_cap != cof_row:
            continue
        texto_fila = _norm(" ".join(str(x) for x in r[1:6]))
        if anios_cap and not any(a in texto_fila or a in arch for a in anios_cap):
            continue
        score = sum(4 for a in anios_cap if a in texto_fila or a in arch)
        score += len(pals_cap & {w for w in re.findall(r"[a-z]{5,}", texto_fila)})
        if cof_cap and cof_cap == cof_row:
            score += 3
        if score >= 8:
            cands_hem.append((score, arch, str(r[9] if len(r) > 9 else "").strip()))

    cands_hem.sort(key=lambda x: x[0], reverse=True)
    if cands_hem:
        # Bloquea empates dudosos para no enviar jamás el archivo equivocado
        if len(cands_hem) >= 2 and cands_hem[0][0] == cands_hem[1][0]:
            return None, None, "EMPATE_HEMEROTECA_INSEGURO"
        _, best_arch, best_url_hem = cands_hem[0]
        if best_url_hem.startswith("http"):
            return best_url_hem, best_arch, "EXACTO_HEMEROTECA_URL"
        try:
            resp_raw = requests.get(
                DRIVE_UPLOAD_URL,
                params={"cron": "buscar_original", "nombre": best_arch, **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {})},
                timeout=20,
            )
            if resp_raw.status_code == 200 and resp_raw.text.strip().startswith("{"):
                resp = resp_raw.json()
                if resp.get("encontrado") and resp.get("url"):
                    return str(resp["url"]), str(resp.get("nombre") or best_arch), "EXACTO_HEMEROTECA_DRIVE"
        except Exception:
            hubo_err_red = True

    return None, None, ("ERROR_WEBAPP" if hubo_err_red else "SIN_ARCHIVO_EN_BASE")


def _buscar_info_post_por_url_o_id(media_id: str, media_url: str, posts_cache: dict) -> tuple[str, str, str]:
    if media_id and media_id in posts_cache:
        p = posts_cache[media_id]
        return media_id, str(p.get("caption") or ""), str(p.get("permalink") or media_url)
    if media_id:
        try:
            r = cffi_requests.get(
                meta_api.meta_url(media_id, META_GRAPH_VERSION),
                params={"fields": "id,caption,permalink", "access_token": META_TOKEN},
                timeout=12,
            ).json()
            if r.get("id") and "error" not in r:
                posts_cache[str(r["id"])] = r
                return str(r["id"]), str(r.get("caption") or ""), str(r.get("permalink") or media_url)
        except Exception:
            pass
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
            r = requests.post(
                endpoint,
                params={"access_token": tok},
                json={"recipient": recipient_obj, "message": {"text": texto_dm}},
                timeout=15,
            )
            if r.status_code == 200 and ("message_id" in r.text or "recipient_id" in r.text):
                return True, "OK"
            err = f"HTTP {r.status_code}: {r.text[:180]}"
        except Exception as e:
            err = str(e)
    return False, err


def responder_comentario_publico(comment_id: str, texto: str) -> tuple[bool, str]:
    r = requests.post(
        meta_api.meta_url(f"{comment_id}/replies", META_GRAPH_VERSION),
        data={"message": texto, "access_token": META_TOKEN},
        timeout=15,
    )
    return (True, "OK") if r.status_code == 200 else (False, f"HTTP {r.status_code}: {r.text[:220]}")


def _registrar_envio_dm(ev_id: str, post_id: str, user: str, url_drive: str, canal_estado: str, nom_arch: str, lat_seg: int, post_tit: str):
    ahora_es_str = datetime.now(ZoneInfo("Europe/Madrid")).strftime("%d/%m/%Y %H:%M:%S")
    _sheets_exec(sheets_svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID,
        range="'Historial_DM_Archivo'!A:I",
        valueInputOption="RAW",
        body={"values": [[
            ev_id, post_id, _sanear_celda_sheet(user), ahora_es_str,
            url_drive or "", canal_estado, _sanear_celda_sheet(nom_arch or ""),
            lat_seg, _sanear_celda_sheet((post_tit or "")[:75]),
        ]]},
    ))


def _extraer_post_compartido_de_msg(msg: dict) -> tuple[str, str, str]:
    for att in ((msg.get("attachments") or {}).get("data") or []):
        tp = str(att.get("type") or "").lower()
        pay = att.get("payload") or {}
        if tp in ("ig_post", "ig_reel", "share", "post", "reel", "media_share"):
            mid = str(pay.get("ig_post_media_id") or pay.get("id") or "")
            murl = str(pay.get("url") or att.get("url") or "")
            mtit = str(pay.get("title") or "")
            if mid or murl or mtit:
                return mid, murl, mtit
    for sh in ((msg.get("shares") or {}).get("data") or []):
        mid = str(sh.get("id") or "")
        murl = str(sh.get("link") or sh.get("url") or "")
        mtit = str(sh.get("description") or sh.get("name") or "")
        if mid or murl or mtit:
            return mid, murl, mtit
    st = msg.get("story") or {}
    if isinstance(st, dict) and (st.get("id") or st.get("url")):
        return str(st.get("id") or ""), str(st.get("url") or ""), ""
    return "", "", ""


def atender_mensajes_privados_dm(page_id: str, page_token: str, ya_ids: set, pares_enviados: set, prog_rows: list, hem_rows: list, cola_reels_rows: list, hist_stories_rows: list, posts_cache: dict, ahora_utc: datetime) -> int:
    convs = []
    for base_id, tok in ((page_id, page_token), (META_IG_ID, META_TOKEN)):
        try:
            r = cffi_requests.get(
                meta_api.meta_url(f"{base_id}/conversations", META_GRAPH_VERSION),
                params={"platform": "instagram", "fields": "id,updated_time,messages.limit(10){id,created_time,from,message,attachments,shares,story}", "limit": 15, "access_token": tok},
                timeout=16,
            ).json()
            if "error" not in r and r.get("data"):
                convs = r["data"]
                break
        except Exception:
            pass

    if not convs:
        return 0

    atendidos_dm = 0
    for conv in convs:
        if atendidos_dm >= 6:
            break
        msgs = ((conv.get("messages") or {}).get("data") or [])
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
            if (frm_id in (page_id, META_IG_ID)) or (frm_user.lower() == MI_USERNAME):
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

        pid_real, cap_real, link_real = _buscar_info_post_por_url_o_id(ultimo_post_id, ultimo_post_url, posts_cache)
        if pid_real and (pid_real, user.lower()) in pares_enviados:
            ya_ids.add(mid)
            continue

        cap_busq = cap_real or ultimo_post_tit
        url_drive, nom_arch, mot_b = buscar_url_archivo_post(pid_real, cap_busq, prog_rows, hem_rows, cola_reels_rows, hist_stories_rows, post_url=link_real)
        if not url_drive:
            print(f"   [ALERTA DM INBOX] No se envió archivo para '{pid_real or cap_busq[:45]}' ({mot_b})")
            continue

        dm_ok, dm_err = enviar_dm_privado(
            {"id": str(sender_igsid)},
            f"¡Hola @{user}! Aquí tienes el documento histórico original ({nom_arch}) de la publicación que nos enviaste:\n\n{url_drive}",
            page_id, page_token,
        )
        if dm_ok:
            lat_seg = max(1, int((datetime.now(timezone.utc) - dt_m).total_seconds()))
            atendidos_dm += 1
            ya_ids.add(mid)
            if pid_real:
                pares_enviados.add((pid_real, user.lower()))
            _sheets_exec(sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID, range="'Comentarios_Respondidos'!A:F", valueInputOption="RAW",
                body={"values": [[mid, pid_real or "-", _sanear_celda_sheet(user), _sanear_celda_sheet(txt_m[:150]), f"DM_INBOX_OK({mot_b})", datetime.now(ZoneInfo("Europe/Madrid")).strftime("%Y-%m-%d %H:%M")]]},
            ))
            _registrar_envio_dm(mid, pid_real or "-", user, url_drive, f"DM_INBOX_OK({mot_b})", nom_arch, lat_seg, cap_busq)
            print(f"   ✓ [DM INBOX OK {lat_seg}s] @{user} -> {nom_arch} ({mot_b})")
            time.sleep(1.2)
        else:
            print(f"   [Aviso DM Inbox Meta] {dm_err}")

    return atendidos_dm


def main():
    global META_GRAPH_VERSION
    print("==================================================")
    print("  BOT COMENTARIOS Y DM INBOX v2.1 (CERO ERRORES)")
    print("==================================================")
    asegurar_pestanas()
    META_GRAPH_VERSION = meta_api.resolver_version_meta(META_IG_ID, META_TOKEN, sheets_svc, SHEET_ID)
    page_id, page_token = obtener_page_access_token()

    ya_rows = leer_hoja("Comentarios_Respondidos")
    dm_rows = leer_hoja("Historial_DM_Archivo")
    ya_ids = {r[0] for r in ya_rows[1:] if r} | {r[0] for r in dm_rows[1:] if r}
    pares_enviados = {(str(r[1]).strip(), str(r[2]).strip().lower()) for r in dm_rows[1:] if len(r) >= 3 and r[1] and r[2]}

    prog_rows = leer_hoja("Programadas_IG")
    hem_rows = leer_hoja("Hemeroteca")
    cola_reels_rows = leer_hoja("Cola_Reels")
    hist_stories_rows = leer_hoja("Historial_Historias_IG")

    media_resp = cffi_requests.get(
        meta_api.meta_url(f"{META_IG_ID}/media", META_GRAPH_VERSION),
        params={"fields": "id,caption,comments_count,permalink", "limit": 25, "access_token": META_TOKEN},
        timeout=15,
    ).json()
    if meta_api.es_error_version_obsoleta(media_resp):
        META_GRAPH_VERSION = meta_api.resolver_version_meta(META_IG_ID, META_TOKEN, sheets_svc, SHEET_ID, forzar_probe=True)
        media_resp = cffi_requests.get(
            meta_api.meta_url(f"{META_IG_ID}/media", META_GRAPH_VERSION),
            params={"fields": "id,caption,comments_count,permalink", "limit": 25, "access_token": META_TOKEN},
            timeout=15,
        ).json()
    if "error" in media_resp:
        raise RuntimeError(f"Error leyendo posts: {media_resp['error']}")

    posts = media_resp.get("data", [])
    posts_cache = {str(p["id"]): p for p in posts if p.get("id")}
    ahora_utc = datetime.now(timezone.utc)
    atendidos_com = 0

    for post in posts:
        post_id = post["id"]
        caption = post.get("caption") or ""
        if (post.get("comments_count") or 0) == 0:
            continue

        c_resp = cffi_requests.get(
            meta_api.meta_url(f"{post_id}/comments", META_GRAPH_VERSION),
            params={"fields": "id,text,username,from{id,username},timestamp,replies{username}", "limit": 25, "access_token": META_TOKEN},
            timeout=15,
        ).json()
        if "error" in c_resp:
            continue

        for c in (c_resp.get("data") or []):
            cid = str(c.get("id", ""))
            user = str(c.get("username") or (c.get("from") or {}).get("username") or "hermano").strip()
            txt = str(c.get("text", "")).strip()

            if not cid or cid in ya_ids or user.lower() == MI_USERNAME or "correlativas" in user.lower():
                continue
            if any(str(rp.get("username", "")).lower() == MI_USERNAME for rp in ((c.get("replies") or {}).get("data") or [])):
                ya_ids.add(cid)
                continue
            try:
                dt_c = datetime.strptime(c["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
                if (ahora_utc - dt_c).days > 6:
                    continue
            except Exception:
                dt_c = ahora_utc

            url_drive = nom_arch = mot_b = ""
            if KW_ARCHIVO.search(txt):
                if (post_id, user.lower()) in pares_enviados:
                    ya_ids.add(cid)
                    continue
                url_drive, nom_arch, mot_b = buscar_url_archivo_post(post_id, caption, prog_rows, hem_rows, cola_reels_rows, hist_stories_rows, post_url=str(post.get("permalink") or ""))
                if not url_drive:
                    print(f"   [ALERTA COMENTARIO] Sin URL exacta para post {post_id} ({mot_b}); no se envía nada falso.")
                    continue
                dm_ok, dm_err = enviar_dm_privado(
                    {"comment_id": str(cid)},
                    f"¡Hola @{user}! Aquí tienes el documento histórico original ({nom_arch}) de @lascorrelativasmurcianas:\n\n{url_drive}",
                    page_id, page_token,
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
                    _sheets_exec(sheets_svc.spreadsheets().values().append(
                        spreadsheetId=SHEET_ID, range="'Comentarios_Respondidos'!A:F", valueInputOption="RAW",
                        body={"values": [[cid, post_id, _sanear_celda_sheet(user), _sanear_celda_sheet(txt[:150]), tipo, datetime.now(ZoneInfo("Europe/Madrid")).strftime("%Y-%m-%d %H:%M")]]},
                    ))
                    _registrar_envio_dm(cid, post_id, user, url_drive, "BOT_5M_" + tipo, nom_arch or "", lat_seg, caption)
                    print(f"   ✓ [COMENTARIO->DM {lat_seg}s] @{user} -> {nom_arch} | {tipo}")
            else:
                if len(re.findall(r"[A-Za-záéíóúñÁÉÍÓÚÑ]", txt)) < 3:
                    continue
                pub_txt = llamar_ia_respuesta(txt, caption, user)
                ok_pub, _ = responder_comentario_publico(cid, pub_txt)
                if ok_pub:
                    atendidos_com += 1
                    ya_ids.add(cid)
                    _sheets_exec(sheets_svc.spreadsheets().values().append(
                        spreadsheetId=SHEET_ID, range="'Comentarios_Respondidos'!A:F", valueInputOption="RAW",
                        body={"values": [[cid, post_id, _sanear_celda_sheet(user), _sanear_celda_sheet(txt[:150]), "CONVERSACION_IA", datetime.now(ZoneInfo("Europe/Madrid")).strftime("%Y-%m-%d %H:%M")]]},
                    ))
            time.sleep(1.0)
            if atendidos_com >= 10:
                break
        if atendidos_com >= 10:
            break

    atendidos_dm = atender_mensajes_privados_dm(page_id, page_token, ya_ids, pares_enviados, prog_rows, hem_rows, cola_reels_rows, hist_stories_rows, posts_cache, ahora_utc)
    print(f"-> Fin ciclo 5m: {atendidos_com} comentarios | {atendidos_dm} DMs directos con post compartido atendidos.")


if __name__ == "__main__":
    main()