import os
import re
import sys
import json
import time
from datetime import datetime, timezone
import requests
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google import genai
from google.genai import types

import meta_api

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

GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
try:
    import ia_comite
    MODELOS_GEMINI = ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=True)
except Exception:
    MODELOS_GEMINI = ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite"]

KW_ARCHIVO = re.compile(
    r"\b(archivo|facsimil|facsímil|documento|original|pdf|recorte|ejemplar|enlace|link)\b",
    re.IGNORECASE,
)

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
sheets_svc = build("sheets", "v4", credentials=creds)


def _sanear_celda_sheet(val) -> str:
    s = str(val or "").strip()
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def obtener_page_access_token() -> tuple[str, str]:
    """Obtiene el Page Access Token exigido por Meta para enviar DMs a comentarios de IG."""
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


def asegurar_pestana_comentarios():
    meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if "Comentarios_Respondidos" not in existentes:
        sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": "Comentarios_Respondidos"}}}]},
        ).execute()
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range="'Comentarios_Respondidos'!A1:F1",
            valueInputOption="RAW",
            body={"values": [["Comment_ID", "Post_ID", "Usuario", "Texto", "Tipo_Respuesta", "Fecha"]]},
        ).execute()


def leer_hoja(nombre: str) -> list[list]:
    try:
        return sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1:N"
        ).execute().get("values", [])
    except Exception:
        return []


def llamar_ia_respuesta(comentario: str, caption_post: str, usuario: str) -> str:
    prompt = (
        f"Eres el archivero de '@{MI_USERNAME}' (Semana Santa e historia de Murcia).\n"
        f"Un seguidor (@{usuario}) ha comentado:\n\"{comentario}\"\n\n"
        f"Contexto de la publicación:\n{caption_post[:600]}\n\n"
        f"Responde con respeto, rigor cofrade y cercanía en MÁXIMO 22 palabras. "
        f"Si el usuario señala un error histórico o da una aclaración, agradécelo humildemente y di que lo revisaremos en el archivo. "
        f"NUNCA pidas que comente ARCHIVO. Sin comillas ni hashtags."
    )
    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=15_000))
        for mod in MODELOS_GEMINI:
            try:
                r = client.models.generate_content(model=mod, contents=prompt)
                if r.text and r.text.strip():
                    return r.text.strip().replace('"', "")[:240]
            except Exception:
                pass
    if GROQ_API_KEY:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={"model": "openai/gpt-oss-120b", "messages": [{"role": "user", "content": prompt}], "temperature": 0.3, "max_tokens": 120},
                timeout=15,
            )
            if r.status_code == 200:
                txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
                if txt:
                    return txt.replace('"', "")[:240]
        except Exception:
            pass
    return "¡Muchas gracias por tu aportación y por acompañarnos en la memoria de la Semana Santa de Murcia!"


def buscar_url_archivo_post(post_id: str, caption: str, prog_rows: list, hem_rows: list):
    if not DRIVE_UPLOAD_URL:
        return None, None

    folder_id = ""
    cap_norm = re.sub(r"\s+", " ", (caption or "").lower())[:70]
    for r in prog_rows[1:]:
        res_ig = str(r[9] if len(r) > 9 else "")
        cap_r = re.sub(r"\s+", " ", str(r[7] if len(r) > 7 else "").lower())[:70]
        if (post_id and post_id in res_ig) or (len(cap_norm) > 20 and cap_r == cap_norm):
            folder_id = str(r[5] if len(r) > 5 else "").strip()
            break

    if folder_id:
        try:
            resp_raw = requests.get(
                DRIVE_UPLOAD_URL,
                params={"cron": "buscar_original", "folderId": folder_id, **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {})},
                timeout=20,
            )
            if resp_raw.status_code == 200 and resp_raw.text.strip().startswith("{"):
                resp = resp_raw.json()
                if resp.get("encontrado") and resp.get("url"):
                    return resp["url"], resp.get("nombre", "documento")
        except Exception as e:
            print(f"   [Aviso Drive folderId] {e}")

    cap_low = (caption or "").lower()
    anios_cap = set(re.findall(r"\b(1[789]\d{2}|20[0-2]\d)\b", cap_low))
    palabras_cap = {w for w in re.findall(r"[a-záéíóúñ]{5,}", cap_low)}

    mejor_arch, mejor_score = "", 0
    for r in hem_rows[1:]:
        arch = str(r[0] if len(r) > 0 else "").strip()
        if not arch:
            continue
        texto_fila = " ".join(str(x) for x in r[1:6]).lower()
        score = sum(4 for a in anios_cap if a in texto_fila or a in arch)
        score += len(palabras_cap & {w for w in re.findall(r"[a-záéíóúñ]{5,}", texto_fila)})
        if score > mejor_score:
            mejor_score, mejor_arch = score, arch

    if mejor_score >= 4 and mejor_arch:
        try:
            resp_raw = requests.get(
                DRIVE_UPLOAD_URL,
                params={"cron": "buscar_original", "nombre": mejor_arch, **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {})},
                timeout=20,
            )
            if resp_raw.status_code == 200 and resp_raw.text.strip().startswith("{"):
                resp = resp_raw.json()
                if resp.get("encontrado") and resp.get("url"):
                    return resp["url"], resp.get("nombre", mejor_arch)
        except Exception:
            pass

    return None, None


def enviar_dm_privado(comment_id: str, texto_dm: str, page_id: str, page_token: str) -> tuple[bool, str]:
    err = ""
    for endpoint, tok in (
        (meta_api.meta_url(f"{page_id}/messages", META_GRAPH_VERSION), page_token),
        (meta_api.meta_url(f"{META_IG_ID}/messages", META_GRAPH_VERSION), META_TOKEN),
    ):
        try:
            r = requests.post(
                endpoint,
                params={"access_token": tok},
                json={"recipient": {"comment_id": str(comment_id)}, "message": {"text": texto_dm}},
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
    if r.status_code == 200:
        return True, "OK"
    return False, f"HTTP {r.status_code}: {r.text[:220]}"


def main():
    global META_GRAPH_VERSION
    print("==================================================")
    print("  BOT DE COMENTARIOS Y ENVÍO DE ARCHIVOS POR DM")
    print("==================================================")
    asegurar_pestana_comentarios()
    META_GRAPH_VERSION = meta_api.resolver_version_meta(META_IG_ID, META_TOKEN, sheets_svc, SHEET_ID)
    page_id, page_token = obtener_page_access_token()

    ya_rows = leer_hoja("Comentarios_Respondidos")
    dm_rows = leer_hoja("Historial_DM_Archivo")
    ya_ids = {r[0] for r in ya_rows[1:] if r} | {r[0] for r in dm_rows[1:] if r}
    prog_rows = leer_hoja("Programadas_IG")
    hem_rows = leer_hoja("Hemeroteca")

    media_resp = cffi_requests.get(
        meta_api.meta_url(f"{META_IG_ID}/media", META_GRAPH_VERSION),
        params={"fields": "id,caption,comments_count,permalink", "limit": 20, "access_token": META_TOKEN},
        timeout=15,
    ).json()
    if meta_api.es_error_version_obsoleta(media_resp):
        META_GRAPH_VERSION = meta_api.resolver_version_meta(META_IG_ID, META_TOKEN, sheets_svc, SHEET_ID, forzar_probe=True)
        media_resp = cffi_requests.get(
            meta_api.meta_url(f"{META_IG_ID}/media", META_GRAPH_VERSION),
            params={"fields": "id,caption,comments_count,permalink", "limit": 20, "access_token": META_TOKEN},
            timeout=15,
        ).json()
    if "error" in media_resp:
        raise RuntimeError(f"Error leyendo posts: {media_resp['error']}")

    posts = media_resp.get("data", [])
    ahora_utc = datetime.now(timezone.utc)
    atendidos = 0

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
            replies = (c.get("replies") or {}).get("data", [])
            if any(str(rp.get("username", "")).lower() == MI_USERNAME for rp in replies):
                ya_ids.add(cid)
                continue
            try:
                dt_c = datetime.strptime(c["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
                if (ahora_utc - dt_c).days > 6:
                    continue
            except Exception:
                pass

            if KW_ARCHIVO.search(txt):
                url_drive, nom_arch = buscar_url_archivo_post(post_id, caption, prog_rows, hem_rows)
                if url_drive:
                    dm_ok, dm_err = enviar_dm_privado(
                        cid,
                        f"¡Hola @{user}! Aquí tienes el documento histórico original ({nom_arch}) de @lascorrelativasmurcianas:\n\n{url_drive}",
                        page_id, page_token,
                    )
                    if dm_ok:
                        pub_txt = f"¡Enviado por mensaje privado, @{user}! Revisa tus solicitudes de mensajes 📩📜"
                        tipo = "DM+PUBLICO_OK"
                    else:
                        print(f"   [Aviso DM Meta] {dm_err}")
                        pub_txt = f"¡Hola @{user}! Aquí tienes el documento original ({nom_arch}): {url_drive}"
                        tipo = "PUBLICO_CON_ENLACE"
                else:
                    print(f"   [Aviso] No se localizó URL original en Drive para post {post_id}; omitido sin molestar al usuario.")
                    continue
            else:
                url_drive = ""
                if len(re.findall(r"[A-Za-záéíóúñÁÉÍÓÚÑ]", txt)) < 3:
                    continue
                pub_txt = llamar_ia_respuesta(txt, caption, user)
                tipo = "CONVERSACION_IA"

            ok_pub, pub_err = responder_comentario_publico(cid, pub_txt)
            if ok_pub:
                atendidos += 1
                ya_ids.add(cid)
                sheets_svc.spreadsheets().values().append(
                    spreadsheetId=SHEET_ID,
                    range="'Comentarios_Respondidos'!A:F",
                    valueInputOption="RAW",
                    body={"values": [[cid, post_id, _sanear_celda_sheet(user), _sanear_celda_sheet(txt[:150]), tipo, datetime.now().strftime("%Y-%m-%d %H:%M")]]},
                ).execute()
                if tipo in ("DM+PUBLICO_OK", "PUBLICO_CON_ENLACE"):
                    sheets_svc.spreadsheets().values().append(
                        spreadsheetId=SHEET_ID,
                        range="'Historial_DM_Archivo'!A:F",
                        valueInputOption="RAW",
                        body={"values": [[cid, post_id, _sanear_celda_sheet(user), datetime.now().strftime("%d/%m/%Y %H:%M:%S"), url_drive or "", "BOT_30M_" + tipo]]},
                    ).execute()
                time.sleep(1.5)
            if atendidos >= 8:
                break
        if atendidos >= 8:
            break

    print(f"-> Fin del ciclo: {atendidos} comentarios atendidos.")


if __name__ == "__main__":
    main()