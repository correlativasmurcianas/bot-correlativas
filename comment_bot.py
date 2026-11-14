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

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()

META_IG_ID = os.environ.get("META_IG_ID", "").strip()
META_TOKEN = os.environ.get("META_ACCESS_TOKEN", "").strip()
MI_USERNAME = "lascorrelativasmurcianas"

GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"]

KW_ARCHIVO = re.compile(
    r"\b(archivo|facsimil|facsímil|documento|original|pdf|recorte|ejemplar|enlace|link|manda|envia|envía|pasa|quiero)\b",
    re.IGNORECASE,
)

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
sheets_svc = build("sheets", "v4", credentials=creds)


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
            valueInputOption="USER_ENTERED",
            body={"values": [["Comment_ID", "Post_ID", "Usuario", "Texto", "Tipo_Respuesta", "Fecha"]]},
        ).execute()


def leer_hoja(nombre: str) -> list[list]:
    try:
        return sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{nombre}'!A1:K"
        ).execute().get("values", [])
    except Exception:
        return []


def llamar_ia_respuesta(comentario: str, caption_post: str, usuario: str) -> str:
    prompt = (
        f"Eres el archivero y veterano nazareno de '@{MI_USERNAME}' (Semana Santa e historia de Murcia).\n"
        f"Un seguidor (@{usuario}) ha comentado en nuestra publicación:\n\"{comentario}\"\n\n"
        f"Contexto de la publicación:\n{caption_post[:600]}\n\n"
        f"Responde con calidez, rigor cofrade y cercanía en MÁXIMO 22 palabras. "
        f"Si procede, añade una pregunta breve para seguir conversando. Sin comillas ni hashtags."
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
                json={"model": "openai/gpt-oss-120b", "messages": [{"role": "user", "content": prompt}], "temperature": 0.4, "max_tokens": 120},
                timeout=15,
            )
            if r.status_code == 200:
                txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
                if txt:
                    return txt.replace('"', "")[:240]
        except Exception:
            pass
    return "¡Muchas gracias por acompañarnos en la memoria de nuestra Semana Santa, hermano! Un abrazo nazareno."


def buscar_url_archivo_post(post_id: str, caption: str, prog_rows: list, hem_rows: list):
    if not DRIVE_UPLOAD_URL:
        return None, None

    folder_id = ""
    for r in prog_rows[1:]:
        res_ig = str(r[9] if len(r) > 9 else "")
        if post_id and post_id in res_ig:
            folder_id = str(r[5] if len(r) > 5 else "").strip()
            break

    if folder_id:
        try:
            resp = requests.get(
                DRIVE_UPLOAD_URL,
                params={"cron": "buscar_original", "folderId": folder_id},
                timeout=20,
            ).json()
            if resp.get("encontrado") and resp.get("url"):
                return resp["url"], resp.get("nombre", "documento")
        except Exception as e:
            print(f"   [Aviso Drive folderId] {e}")

    cap_low = (caption or "").lower()
    anios_cap = set(re.findall(r"\b(1[789]\d{2}|20[0-2]\d)\b", cap_low))
    palabras_cap = {w for w in re.findall(r"[a-záéíóúñ]{5,}", cap_low)}

    mejor_arch = ""
    mejor_score = 0
    for r in hem_rows[1:]:
        arch = str(r[0] if len(r) > 0 else "").strip()
        if not arch:
            continue
        texto_fila = " ".join(str(x) for x in r[1:6]).lower()
        score = 0
        for a in anios_cap:
            if a in texto_fila or a in arch:
                score += 4
        palabras_fila = {w for w in re.findall(r"[a-záéíóúñ]{5,}", texto_fila)}
        score += len(palabras_cap & palabras_fila)
        if score > mejor_score:
            mejor_score = score
            mejor_arch = arch

    if mejor_score >= 4 and mejor_arch:
        try:
            resp = requests.get(
                DRIVE_UPLOAD_URL,
                params={"cron": "buscar_original", "nombre": mejor_arch},
                timeout=20,
            ).json()
            if resp.get("encontrado") and resp.get("url"):
                return resp["url"], resp.get("nombre", mejor_arch)
        except Exception as e:
            print(f"   [Aviso Drive nombre] {e}")

    return None, None


def enviar_dm_privado(comment_id: str, texto_dm: str) -> tuple[bool, str]:
    url = f"https://graph.facebook.com/v21.0/{META_IG_ID}/messages"
    r = requests.post(
        url,
        params={"access_token": META_TOKEN},
        json={"recipient": {"comment_id": str(comment_id)}, "message": {"text": texto_dm}},
        timeout=15,
    )
    if r.status_code == 200 and "message_id" in r.text:
        return True, "OK"
    return False, f"HTTP {r.status_code}: {r.text[:220]}"


def responder_comentario_publico(comment_id: str, texto: str) -> tuple[bool, str]:
    url = f"https://graph.facebook.com/v21.0/{comment_id}/replies"
    r = requests.post(
        url,
        data={"message": texto, "access_token": META_TOKEN},
        timeout=15,
    )
    if r.status_code == 200:
        return True, "OK"
    return False, f"HTTP {r.status_code}: {r.text[:220]}"


def main():
    print("==================================================")
    print("  BOT DE COMENTARIOS Y ENVÍO DE ARCHIVOS POR DM")
    print("==================================================")
    asegurar_pestana_comentarios()

    ya_rows = leer_hoja("Comentarios_Respondidos")
    ya_ids = {r[0] for r in ya_rows[1:] if r}
    prog_rows = leer_hoja("Programadas_IG")
    hem_rows = leer_hoja("Hemeroteca")

    media_resp = cffi_requests.get(
        f"https://graph.facebook.com/v21.0/{META_IG_ID}/media",
        params={"fields": "id,caption,comments_count,permalink", "limit": 20, "access_token": META_TOKEN},
        timeout=15,
    ).json()

    if "error" in media_resp:
        raise RuntimeError(f"Error leyendo posts: {media_resp['error']}")

    posts = media_resp.get("data", [])
    print(f"-> Posts inspeccionados: {len(posts)}")
    ahora_utc = datetime.now(timezone.utc)
    atendidos = 0

    for post in posts:
        post_id = post["id"]
        caption = post.get("caption") or ""
        c_count = post.get("comments_count", 0)
        if c_count == 0:
            continue

        c_resp = cffi_requests.get(
            f"https://graph.facebook.com/v21.0/{post_id}/comments",
            params={"fields": "id,text,username,from{id,username},timestamp,replies{username}", "limit": 25, "access_token": META_TOKEN},
            timeout=15,
        ).json()

        if "error" in c_resp:
            print(f"   [ERROR META /comments post {post_id}] {c_resp['error']}")
            continue

        comentarios = c_resp.get("data", [])
        print(f"-> Post {post_id} (comments_count={c_count}, devueltos por API={len(comentarios)})")

        for c in comentarios:
            cid = str(c.get("id", ""))
            user = str(c.get("username") or (c.get("from") or {}).get("username") or "hermano").strip()
            txt = str(c.get("text", "")).strip()

            if not cid or cid in ya_ids:
                continue
            if user.lower() == MI_USERNAME:
                continue

            replies = (c.get("replies") or {}).get("data", [])
            if any(str(rp.get("username", "")).lower() == MI_USERNAME for rp in replies):
                ya_ids.add(cid)
                continue

            try:
                dt_c = datetime.strptime(c["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
                dias_ant = (ahora_utc - dt_c).days
                if dias_ant > 6:
                    print(f"   [Omitido por antigüedad {dias_ant}d] @{user}: {txt[:40]}")
                    continue
            except Exception:
                pass

            print(f"   -> Nuevo comentario de @{user}: \"{txt}\"")

            if KW_ARCHIVO.search(txt):
                url_drive, nom_arch = buscar_url_archivo_post(post_id, caption, prog_rows, hem_rows)
                if url_drive:
                    dm_ok, dm_err = enviar_dm_privado(
                        cid,
                        f"¡Hola @{user}! Aquí tienes el acceso al documento histórico original ({nom_arch}) de @lascorrelativasmurcianas:\n\n{url_drive}\n\n¡Gracias por conservar nuestra historia!"
                    )
                    if dm_ok:
                        pub_txt = f"¡Enviado por mensaje privado, @{user}! Revisa tus solicitudes de mensajes 📩📜"
                        tipo = "DM+PUBLICO_OK"
                    else:
                        print(f"   [Aviso DM Meta] {dm_err}")
                        pub_txt = f"¡Aquí tienes el documento original ({nom_arch}), @{user}! Escríbenos por privado si no se abre: {url_drive}"
                        tipo = "PUBLICO_CON_ENLACE"
                else:
                    pub_txt = f"¡Gracias por tu interés, @{user}! Escríbenos un mensaje directo indicando esta publicación y te pasamos el documento original de nuestro archivo 📩"
                    tipo = "AVISO_DM_MANUAL"
            else:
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
                    valueInputOption="USER_ENTERED",
                    body={"values": [[cid, post_id, user, txt[:150], tipo, datetime.now().strftime("%Y-%m-%d %H:%M")]]},
                ).execute()
                print(f"   ✓ Respondido @{user} ({tipo}): {pub_txt[:80]}")
                time.sleep(2)
            else:
                print(f"   [ERROR RESPUESTA PÚBLICA @{user}] {pub_err}")

            if atendidos >= 8:
                break
        if atendidos >= 8:
            break

    print(f"-> Fin del ciclo: {atendidos} comentarios atendidos.")


if __name__ == "__main__":
    main()
