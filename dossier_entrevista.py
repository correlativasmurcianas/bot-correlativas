import base64
import io
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pymupdf
import requests
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from PIL import Image

import ia_comite
from libro_agentes import _limpiar_recorte_texto_editorial

if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()
TOTAL_ANECDOTAS = max(5, min(25, int(os.environ.get("TOTAL_ANECDOTAS", "20") or 20)))

FONT_REG = "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"
FONT_ITAL = "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf"
FONT_FB = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"

COL_CREMA = (0.957, 0.937, 0.902)      # #F4EFE6
COL_CREMA_BOX = (0.925, 0.894, 0.839)  # #ECE4D6
COL_CREMA_ALT = (0.976, 0.961, 0.933)  # #F9F5EE
COL_BURDEOS = (0.416, 0.106, 0.102)    # #6A1B1A
COL_ORO = (0.710, 0.553, 0.239)        # #B58D3D
COL_TEXTO = (0.165, 0.141, 0.129)      # #2A2421
COL_MUTED = (0.353, 0.290, 0.259)      # #5A4A42
COL_BLANCO = (1.0, 1.0, 1.0)
COL_VERDE = (0.180, 0.376, 0.220)
COL_AZUL = (0.122, 0.306, 0.475)

ORDEN_COFRADIAS = [
    ("amparo", "Cristo del Amparo (San Nicolás)"),
    ("fe", "Cofradía de la Fe (Capuchinos)"),
    ("caridad", "Cristo de la Caridad"),
    ("esperanza", "Cristo de la Esperanza (San Pedro)"),
    ("perdon", "Cofradía del Perdón (San Antolín)"),
    ("salud", "Cristo de la Salud"),
    ("rescate", "Cristo del Rescate (San Juan)"),
    ("sangre", "Archicofradía de la Sangre (Coloraos)"),
    ("refugio", "Cristo del Refugio (El Silencio)"),
    ("jesus", "Cofradía de Jesús (Salzillos)"),
    ("misericordia", "Cofradía de la Misericordia (San Esteban)"),
    ("servitas", "Servitas (Angustias)"),
    ("sepulcro", "Santo Sepulcro (Santo Entierro)"),
    ("yacente", "Cristo Yacente (San Juan de Dios)"),
    ("resucitado", "Jesucristo Resucitado"),
    ("otros", "OTRAS (Cabildo, Pregones, crónicas generales)"),
]

LEXICO_MURCIANO = (
    "LÉXICO NAZARENO AUTÉNTICO DE MURCIA CAPITAL (USAR SOLO SI EL DOCUMENTO TRATA ESE ELEMENTO): "
    "estante, cabo de andas, capuz, enaguas, sená, cíngulo, medias de repizco, ligas, esparteñas, "
    "mayordomo, burlas, trono/paso, tarima."
)

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

_PROVS_AGOTADOS = set()
_PROVS_COOLDOWN = {}


def _limpiar(txt: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(txt or ""))
        if unicodedata.category(c) != "Mn"
    ).lower().strip()


def _clasificar_cofradia_idx(txt: str) -> int:
    t = _limpiar(re.sub(r"^(🎬 REEL|🧪 REEL TRIAL|🎭 MIXTO|📱 STORY)\s*:\s*", "", txt or "", flags=re.I))
    if not t:
        return 15
    if "amparo" in t or "san nicolas" in t or re.search(r"\bnicolas\b", t): return 0
    if "capuchino" in t or "cofradia de la fe" in t or re.search(r"\bfe\b", t): return 1
    if "caridad" in t: return 2
    if "esperanza" in t or "san pedro" in t: return 3
    if "perdon" in t or "antolin" in t or "malva" in t: return 4
    if "salud" in t: return 5
    if "yacente" in t or "soledad" in t or "san juan de dios" in t: return 13
    if "rescate" in t or "san juan" in t: return 6
    if "sangre" in t or "colorao" in t or "colorados" in t: return 7
    if "refugio" in t or "silencio" in t: return 8
    if "jesus" in t or "salzillo" in t or "nazareno" in t: return 9
    if "misericordia" in t or "san esteban" in t: return 10
    if "servitas" in t or "angustias" in t: return 11
    if "sepulcro" in t or "entierro" in t: return 12
    if "resucitado" in t or "resurreccion" in t: return 14
    return 15


def _extraer_drive_id(txt: str) -> str:
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", str(txt or "")) or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", str(txt or ""))
    return m.group(1) if m else ""


def _limpiar_cf_token(raw: str) -> str:
    s = (raw or "").strip()
    m = re.search(r"Bearer\s+([A-Za-z0-9_.\-=]+)", s)
    if m:
        return m.group(1).strip()
    return "" if ("\n" in s or "curl " in s or "{" in s) else s


def _claves_env(nombre: str) -> list[str]:
    return [k.strip() for k in os.environ.get(nombre, "").split(",") if len(k.strip()) > 8]


def _extraer_json(txt: str) -> dict | None:
    s = re.sub(r"<think>[\s\S]*?</think>", "", str(txt or "")).strip()
    s = re.sub(r"^```json\s*|^```\s*|```\s*$", "", s, flags=re.I | re.M).strip()
    try:
        d = json.loads(s)
        return d if isinstance(d, dict) else None
    except Exception:
        m = re.search(r"\{[\s\S]*\}", s)
        if m:
            try:
                d = json.loads(m.group())
                return d if isinstance(d, dict) else None
            except Exception:
                return None
    return None


def _llamar_ia_json_cascada_8(prompt: str) -> dict | None:
    gem_keys = _claves_env("GEMINI_API_KEY")
    if gem_keys:
        try:
            from google import genai
            from google.genai import types
            for mod in ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=True)[:3]:
                for k in gem_keys:
                    try:
                        cl = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=25_000))
                        resp = cl.models.generate_content(
                            model=mod,
                            contents=prompt,
                            config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.1),
                        )
                        d = _extraer_json(getattr(resp, "text", "") or "")
                        if d and d.get("narracion_oral"):
                            return d
                    except Exception:
                        continue
        except Exception as e:
            print(f"   [dossier_entrevista L166] {type(e).__name__}: {str(e)[:60]}")

    cf_acc = os.environ.get("CF_ACCOUNT_ID", "").strip()
    cf_tok = _limpiar_cf_token(os.environ.get("CF_API_TOKEN", ""))
    proveedores = [
        ("Groq", "https://api.groq.com/openai/v1/chat/completions", _claves_env("GROQ_API_KEY"), ia_comite.descubrir_modelos_groq(es_vision=False)[:2], True),
        ("Z.AI", "https://api.z.ai/api/paas/v4/chat/completions", _claves_env("ZAI_API_KEY"), ["glm-4.7-flash", "glm-4.5-flash"], True),
        ("Cerebras", "https://api.cerebras.ai/v1/chat/completions", _claves_env("CEREBRAS_API_KEY"), ["gpt-oss-120b", "qwen-3.8-27b"], False),
        ("SambaNova", "https://api.sambanova.ai/v1/chat/completions", _claves_env("SAMBANOVA_API_KEY"), ["gpt-oss-120b", "Meta-Llama-3.3-70B-Instruct"], False),
        ("Mistral", "https://api.mistral.ai/v1/chat/completions", _claves_env("MISTRAL_API_KEY"), ["mistral-small-latest", "mistral-medium-latest"], True),
        ("NVIDIA", "https://integrate.api.nvidia.com/v1/chat/completions", _claves_env("NVIDIA_API_KEY"), ia_comite.descubrir_modelos_nvidia()[:2], False),
        ("Cohere", "https://api.cohere.ai/compatibility/v1/chat/completions", _claves_env("COHERE_API_KEY"), ["command-a-03-2025"], False),
        ("Cloudflare", f"https://api.cloudflare.com/client/v4/accounts/{cf_acc}/ai/v1/chat/completions" if cf_acc else "", [cf_tok] if cf_tok else [], ["@cf/openai/gpt-oss-120b", "@cf/google/gemma-4-26b-a4b-it"], False),
        ("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", _claves_env("OPENROUTER_API_KEY"), ia_comite.descubrir_modelos_openrouter_gratis(es_vision=False)[:2], False),
    ]
    ahora = time.time()
    for prov, url, toks, mods, use_json_mode in proveedores:
        if not url or not toks or prov in _PROVS_AGOTADOS or ahora < _PROVS_COOLDOWN.get(prov, 0):
            continue
        for i_tok, tok in enumerate(toks):
            cortar_prov = False
            for mod in mods:
                try:
                    pay = {
                        "model": mod,
                        "temperature": 0.1,
                        "max_tokens": 1800,
                        "messages": [{"role": "user", "content": prompt}],
                    }
                    if use_json_mode:
                        pay["response_format"] = {"type": "json_object"}
                    r = cffi_requests.post(
                        url,
                        headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                        json=pay,
                        timeout=26,
                    )
                    if r.status_code == 200:
                        choices = (r.json() or {}).get("choices") or []
                        txt = (choices[0].get("message") or {}).get("content", "") if choices else ""
                        d = _extraer_json(txt)
                        if d and d.get("narracion_oral"):
                            return d
                    elif r.status_code in (401, 402, 403):
                        if i_tok == len(toks) - 1:
                            _PROVS_AGOTADOS.add(prov)
                        break
                    elif r.status_code in (429, 500, 502, 503):
                        _PROVS_COOLDOWN[prov] = time.time() + 45
                        cortar_prov = True
                        break
                except Exception:
                    _PROVS_COOLDOWN[prov] = time.time() + 30
                    cortar_prov = True
                    break
            if cortar_prov:
                break
    return None


def _depurar_lexico_murciano(texto: str, ref_original: str) -> str:
    orig_low = _limpiar(ref_original)
    reemplazos = (
        (r"\bcabos?\s+de\s+varas?\b", "cabo de andas"),
        (r"\bcapataces\b", "cabos de andas"),
        (r"\bcapataz\b", "cabo de andas"),
        (r"\bcostaleros\b", "estantes"),
        (r"\bcostalero\b", "estante"),
        (r"\bcargadores\b", "estantes"),
        (r"\bcargador\b", "estante"),
        (r"\bhombres?\s+de\s+trono\b", "estantes"),
        (r"\bcapirotes\b", "capuces"),
        (r"\bcapirote\b", "capuz"),
        (r"\benag[uü]illas?\b", "enaguas"),
        (r"\bhorquillas?\b", "estante"),
        (r"\bsenojiles\b", "cíngulos"),
        (r"\bsenojil\b", "cíngulo"),
        (r"\bpasos?\s+de\s+misterio\b", "trono"),
        (r"\bmadrug[aá]\b", "noche procesional"),
        (r"\b(?:chicot[aá]|levant[aá]|arri[aá])\b", "marcha del trono"),
    )
    partes = re.split(r"(«[^»]+»)", str(texto or ""))
    for i, seg in enumerate(partes):
        if seg.startswith("«") and seg.endswith("»"):
            if len(_limpiar(seg[1:-1])[:20]) >= 6 and _limpiar(seg[1:-1])[:20] in orig_low:
                continue
        s = seg
        for pat, rep in reemplazos:
            s = re.sub(pat, rep, s, flags=re.I)
        partes[i] = s
    return "".join(partes).strip()


def _verificar_citas_literales(citas: list, fuente: str) -> list[str]:
    src = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", _limpiar(fuente)))
    out = []
    for c in (citas or []):
        raw = str(c or "").strip(" «»\"'\n")
        if len(raw) < 8:
            continue
        cn = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", _limpiar(raw))).strip()
        if cn in src:
            out.append(f"«{raw}»")
            continue
        toks = [w for w in cn.split() if len(w) >= 4]
        if len(toks) >= 3 and (sum(1 for w in toks if w in src) / len(toks)) >= 0.85:
            out.append(f"«{raw}»")
    return out[:4]


def _descargar_recorte_hd(drive_svc, item: dict) -> bytes:
    fid = _extraer_drive_id(item.get("drive_url") or "")
    if not fid:
        return b""
    raw = b""
    try:
        fh = io.BytesIO()
        dl = MediaIoBaseDownload(fh, drive_svc.files().get_media(fileId=fid, supportsAllDrives=True))
        done = False
        while not done:
            _, done = dl.next_chunk()
        raw = fh.getvalue()
    except Exception as e:
        print(f"   [dossier_entrevista L289] {type(e).__name__}: {str(e)[:60]}")
    if not raw:
        s = cffi_requests.Session(impersonate="chrome")
        try:
            for u in (
                f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t",
                f"https://lh3.googleusercontent.com/d/{fid}=s2000",
            ):
                try:
                    r = s.get(u, timeout=25)
                    if r.status_code == 200 and len(r.content) > 1500 and "text/html" not in (r.headers.get("content-type") or "").lower():
                        raw = r.content
                        break
                except Exception as e:
                    print(f"   [dossier_entrevista L303] {type(e).__name__}: {str(e)[:60]}")
        finally:
            try:
                s.close()
            except Exception as e:
                print(f"   [dossier_entrevista L308] {type(e).__name__}: {str(e)[:60]}")
    if not raw:
        return b""
    try:
        pag = 1
        mp = re.search(r"P[aá]g\.?\s*(\d+)", item.get("ubicacion") or "", re.I)
        if mp:
            pag = max(1, int(mp.group(1)))
        if raw.startswith(b"%PDF-"):
            doc = pymupdf.open(stream=raw, filetype="pdf")
            pix = doc[max(0, min(len(doc) - 1, pag - 1))].get_pixmap(dpi=165, alpha=False)
            im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            doc.close()
        else:
            im = Image.open(io.BytesIO(raw)).convert("RGB")

        caja = item.get("caja_recorte")
        if isinstance(caja, list) and len(caja) == 4:
            vals = [float(v) for v in caja]
            esc = 1000.0 if max(vals) <= 1.0 else 1.0
            y1, x1, y2, x2 = [max(0, min(1000, int(round(v * esc)))) for v in vals]
            y1, x1 = max(0, y1 - 10), max(0, x1 - 10)
            y2, x2 = min(1000, y2 + 10), min(1000, x2 + 10)
            if y2 > y1 + 30 and x2 > x1 + 30:
                w, h = im.size
                im = im.crop((int(x1 * w / 1000), int(y1 * h / 1000), int(x2 * w / 1000), int(y2 * h / 1000)))

        im = _limpiar_recorte_texto_editorial(im)
        im.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=92, optimize=True)
        return buf.getvalue()
    except Exception:
        return b""


def _seleccionar_top_anecdotas(sheets_svc) -> list[dict]:
    hem = sheets_svc.spreadsheets().values().get(
        spreadsheetId=SHEET_ID, range="'Hemeroteca'!A1:M"
    ).execute().get("values", [])
    if len(hem) <= 1:
        raise RuntimeError("Hemeroteca vacía.")

    prog = []
    try:
        prog = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range="'Programadas_IG'!A2:I"
        ).execute().get("values", [])
    except Exception as e:
        print(f"   [dossier_entrevista L357] {type(e).__name__}: {str(e)[:60]}")
    prog_info = []
    for rp in prog:
        est = str(rp[8] if len(rp) > 8 else "").strip().upper()
        if est not in ("PUBLICADO", "PUBLICADO_DIRECTO", "PROGRAMADO"):
            continue
        if "STORY" in str(rp[1] if len(rp) > 1 else "").upper():
            continue
        prog_info.append((
            "PROGRAMADA" if est == "PROGRAMADO" else "PUBLICADA",
            _clasificar_cofradia_idx(rp[1] if len(rp) > 1 else ""),
            _limpiar(rp[7] if len(rp) > 7 else "")[:500],
        ))

    vistos = set()
    cands = []
    for i, r in enumerate(hem[1:], start=2):
        arch = str(r[0] if len(r) > 0 else "").strip()
        if not arch:
            continue
        est_h = _limpiar(r[7] if len(r) > 7 else "")
        if "descartad" in est_h:
            continue
        fecha = str(r[1] if len(r) > 1 else "").strip()
        periodico = str(r[2] if len(r) > 2 else "").strip() or "Archivo histórico"
        cofradia = str(r[3] if len(r) > 3 else "").strip() or "General"
        resumen = str(r[4] if len(r) > 4 else "").strip()
        anecdota = str(r[5] if len(r) > 5 else "").strip()
        try:
            nota = float(str(r[6] if len(r) > 6 else "0").replace(",", "."))
        except Exception:
            nota = 0.0
        origen = str(r[8] if len(r) > 8 else "").strip()
        drive_url = str(r[9] if len(r) > 9 else "").strip()
        ubic = str(r[10] if len(r) > 10 else "").strip() or "-"
        literal = str(r[11] if len(r) > 11 else "").strip()
        if len(resumen) + len(anecdota) + len(literal) < 70:
            continue

        cof_idx = _clasificar_cofradia_idx(cofradia)
        key = (re.sub(r"^\d+-", "", _limpiar(arch)), cof_idx)
        if key in vistos:
            continue
        vistos.add(key)

        jm = {}
        if len(r) > 12 and str(r[12]).strip().startswith("{"):
            try:
                jm = json.loads(r[12])
            except Exception as e:
                print(f"   [dossier_entrevista L407] {type(e).__name__}: {str(e)[:60]}")
        tags_raw: object = jm.get("etiquetas_interes")
        tags: list[object] = tags_raw if isinstance(tags_raw, list) else []
        tags_n = _limpiar(" ".join(str(t) for t in tags))

        score = nota * 10 + min(18, len(literal) // 90) + min(16, len(anecdota) // 35)
        if re.search(r"(accidente|suceso|pleito|insolito|curios|econom|contrato|estreno|patrimonio|cita_literaria)", tags_n):
            score += 14
        if re.search(r"(forense|blindado|desglose)", origen, re.I):
            score += 8
        if drive_url:
            score += 5
        if isinstance(jm.get("caja_recorte_norm"), list) and len(jm["caja_recorte_norm"]) == 4:
            score += 4
        if re.search(r"(volc|cay|incendi|multa|pleit|denunci|robad|pesetas|reales|maraved|accidente|prohib|suspend|lluvi)", _limpiar(f"{anecdota} {resumen}")):
            score += 10

        m_y = re.search(r"(17\d{2}|18\d{2}|19\d{2}|20\d{2})", fecha)
        anio = int(m_y.group(1)) if m_y else 0
        decada = f"{(anio // 10) * 10}s" if anio >= 1700 else "s/f"

        if "utilizado" in est_h or est_h == "usado":
            estado_ig = "PUBLICADA"
        elif "borrador" in est_h:
            estado_ig = "EN BORRADOR"
        else:
            estado_ig = next((e for e, ci, cn in prog_info if ci == cof_idx and anio > 1800 and str(anio) in cn), "INÉDITA")

        cands.append({
            "fila": i, "archivo": arch, "fecha": fecha, "anio": anio, "decada": decada,
            "periodico": periodico, "cofradia": cofradia, "cof_idx": cof_idx,
            "cof_grupo": ORDEN_COFRADIAS[cof_idx][1], "resumen": resumen, "anecdota": anecdota,
            "literal": literal[:6500], "nota": nota, "drive_url": drive_url,
            "ubicacion": ubic, "tags": tags, "caja_recorte": jm.get("caja_recorte_norm"),
            "estado_ig": estado_ig, "score": score,
        })

    buckets = {}
    for c in cands:
        buckets.setdefault(c["cof_idx"], []).append(c)
    for k in buckets:
        buckets[k].sort(key=lambda x: x["score"], reverse=True)

    elegidas, usadas, dec_cnt = [], set(), {}
    for c_i in range(len(ORDEN_COFRADIAS)):
        if len(elegidas) >= TOTAL_ANECDOTAS:
            break
        if buckets.get(c_i):
            pick = buckets[c_i].pop(0)
            elegidas.append(pick)
            usadas.add(pick["fila"])
            dec_cnt[pick["decada"]] = dec_cnt.get(pick["decada"], 0) + 1

    resto = [c for c in cands if c["fila"] not in usadas]
    while len(elegidas) < TOTAL_ANECDOTAS and resto:
        resto.sort(key=lambda x: x["score"] - dec_cnt.get(x["decada"], 0) * 14, reverse=True)
        pick = resto.pop(0)
        elegidas.append(pick)
        dec_cnt[pick["decada"]] = dec_cnt.get(pick["decada"], 0) + 1

    elegidas.sort(key=lambda x: (x["cof_idx"], x["anio"] or 9999))
    return elegidas


def _redactar_ficha_podcast(it: dict) -> dict:
    fuente = "\n\n".join(filter(None, [
        f"RESUMEN FICHA: {it['resumen']}" if it["resumen"] else "",
        f"ANÉCDOTA FICHA: {it['anecdota']}" if it["anecdota"] else "",
        f"TRANSCRIPCIÓN LITERAL:\n{it['literal']}" if it["literal"] else "",
    ]))
    prompt = (
        "Eres Historiador Documental y Guionista de Podcast de 'Las Correlativas Murcianas' (Murcia capital).\n"
        f"Prepara una ficha para leer AL MICRÓFONO basándote EXCLUSIVAMENTE en la FUENTE CERRADA inferior.\n"
        f"Cofradía: {it['cofradia']} | Fecha: {it['fecha']} | Estado IG: {it['estado_ig']}\n"
        f"{LEXICO_MURCIANO}\n"
        "REGLAS INQUEBRANTABLES:\n"
        "1. CERO INVENCIÓN: todo dato, fecha, nombre, templo, escultor, cifra, prenda o cita « » debe salir literalmente de la fuente.\n"
        "2. NARRACIÓN ORAL (125–175 palabras, ~60–85 s): fluida, atractiva y rigurosa. PROHIBIDO mencionar en la narración el nombre del periódico, página, columna o firma del periodista.\n"
        "3. PROHIBIDO comentar tono/estilo del articulista o añadir contexto externo.\n"
        "4. CITAS: hasta 3 frases literales exactas de la fuente.\n"
        "5. REMATE: 1–2 frases invitando a seguir @lascorrelativasmurcianas y pedir el original comentando ARCHIVO.\n\n"
        f"FUENTE CERRADA:\n{fuente[:7200]}\n\n"
        'SOLO JSON: {"titular_gancho":"...","narracion_oral":"...","datos_exactos":["..."],"citas_literales":["..."],"remate":"..."}'
    )
    res = _llamar_ia_json_cascada_8(prompt)
    if res and res.get("narracion_oral"):
        return {
            "titular_gancho": _depurar_lexico_murciano(str(res.get("titular_gancho") or it["cofradia"]), fuente),
            "narracion_oral": _depurar_lexico_murciano(str(res.get("narracion_oral") or ""), fuente),
            "datos_exactos": [_depurar_lexico_murciano(str(x), fuente) for x in (res.get("datos_exactos") or [])[:6] if str(x).strip()],
            "citas_literales": _verificar_citas_literales(res.get("citas_literales") or [], fuente),
            "remate": _depurar_lexico_murciano(str(res.get("remate") or ""), fuente),
        }
    return {
        "titular_gancho": f"{it['cofradia']} ({it['fecha'] or 's/f'})",
        "narracion_oral": _depurar_lexico_murciano(f"{it['resumen']} {it['anecdota']}".strip()[:950], fuente),
        "datos_exactos": [x for x in (it["cofradia"], it["fecha"], ", ".join(it["tags"])) if x],
        "citas_literales": [],
        "remate": "Sigue @lascorrelativasmurcianas y comenta ARCHIVO para recibir el documento original.",
    }


def _envolver_texto_pdf(texto: str, font_obj: pymupdf.Font, fontsize: float, max_w: float) -> list[str]:
    lineas = []
    for parrafo in str(texto or "").split("\n"):
        p = parrafo.strip()
        if not p:
            lineas.append("")
            continue
        act = ""
        for w in p.split():
            cand = f"{act} {w}" if act else w
            if font_obj.text_length(cand, fontsize=fontsize) > max_w and act:
                lineas.append(act)
                act = w
            else:
                act = cand
        if act:
            lineas.append(act)
    return lineas


def _dibujar_bloque_texto(page, x: float, y: float, w: float, y_max: float, texto: str, fname: str, fobj: pymupdf.Font, size: float, leading: float, color: tuple) -> float:
    cur_y = y
    for lin in _envolver_texto_pdf(texto, fobj, size, w):
        if cur_y + size > y_max:
            break
        if lin:
            page.insert_text((x, cur_y + size), lin, fontname=fname, fontsize=size, color=color)
        cur_y += leading
    return cur_y


def _preparar_pagina_base(doc: pymupdf.Document) -> tuple[pymupdf.Page, pymupdf.Font, pymupdf.Font, pymupdf.Font]:
    p = doc.new_page(width=595, height=842)
    p.draw_rect(p.rect, color=None, fill=COL_CREMA)
    p.draw_rect(pymupdf.Rect(24, 24, 571, 818), color=COL_BURDEOS, width=1.6)
    p.draw_rect(pymupdf.Rect(29, 29, 566, 813), color=COL_ORO, width=0.6)
    f_reg_path = FONT_REG if os.path.exists(FONT_REG) else FONT_FB
    f_bold_path = FONT_BOLD if os.path.exists(FONT_BOLD) else f_reg_path
    f_ital_path = FONT_ITAL if os.path.exists(FONT_ITAL) else f_reg_path
    p.insert_font(fontname="LSR", fontfile=f_reg_path)
    p.insert_font(fontname="LSB", fontfile=f_bold_path)
    p.insert_font(fontname="LSI", fontfile=f_ital_path)
    return p, pymupdf.Font(fontfile=f_reg_path), pymupdf.Font(fontfile=f_bold_path), pymupdf.Font(fontfile=f_ital_path)


def compilar_pdf_dossier(fichas: list[dict], out_pdf_path: str):
    doc = pymupdf.open()
    ahora_str = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")
    cofs = sorted({f["raw"]["cof_grupo"] for f in fichas})
    decs = sorted({f["raw"]["decada"] for f in fichas})

    # Pág. 1: Portada
    p, f_reg, f_bold, f_ital = _preparar_pagina_base(doc)
    p.insert_textbox(pymupdf.Rect(50, 145, 545, 175), "LAS CORRELATIVAS MURCIANAS  •  ARCHIVO HISTÓRICO", fontname="LSB", fontsize=10, color=COL_ORO, align=1)
    p.draw_line((210, 182), (385, 182), color=COL_ORO, width=1.6)
    p.insert_textbox(pymupdf.Rect(45, 225, 550, 325), "DOSSIER DE ENTREVISTA\nEN PODCAST", fontname="LSB", fontsize=31, color=COL_BURDEOS, align=1)
    p.insert_textbox(pymupdf.Rect(55, 340, 540, 395), f"Las {len(fichas)} mejores anécdotas documentales de nuestra Hemeroteca\n@lascorrelativasmurcianas  •  Murcia capital", fontname="LSI", fontsize=13.5, color=COL_MUTED, align=1)
    p.draw_line((210, 412), (385, 412), color=COL_ORO, width=1.6)
    p.draw_rect(pymupdf.Rect(85, 465, 510, 625), color=COL_MUTED, fill=COL_CREMA_BOX, width=0.8)
    resumen_port = (
        f"• Pág. 2: Chuleta de entrevista (presentación, rigor y sistema ARCHIVO).\n"
        f"• Pág. 3: Índice rápido de las {len(fichas)} anécdotas por cofradía y año.\n"
        f"• Págs. 4–{len(fichas) + 3}: Fichas individuales con recorte real (1 por página).\n\n"
        f"Cofradías / secciones cubiertas: {len(cofs)}\n"
        f"Décadas: {', '.join(decs)}\n"
        f"Generado: {ahora_str}"
    )
    _dibujar_bloque_texto(p, 105, 488, 385, 615, resumen_port, "LSR", f_reg, 10.5, 18, COL_TEXTO)

    # Pág. 2: Chuleta
    p, f_reg, f_bold, f_ital = _preparar_pagina_base(doc)
    y = 55
    p.insert_text((48, y + 10), "CHULETA RÁPIDA PARA EL MICRÓFONO", fontname="LSB", fontsize=9, color=COL_ORO)
    y += 18
    p.insert_text((48, y + 19), "Cómo presentar @lascorrelativasmurcianas", fontname="LSB", fontsize=20, color=COL_BURDEOS)
    y += 30
    p.draw_line((48, y), (118, y), color=COL_BURDEOS, width=2)
    y += 16

    bloques_ch = [
        ("3 FRASES DE PRESENTACIÓN", COL_BURDEOS,
         "1. Qué somos: «Las Correlativas Murcianas es un archivo vivo en Instagram donde recuperamos la historia real de la Semana Santa de Murcia capital directamente desde periódicos antiguos, libros y protocolos, siempre mostrando la prueba original».\n"
         "2. Enfoque: «No repetimos tópicos de memoria: buscamos crónicas olvidadas, sucesos curiosos, acuerdos de cabildo y detalles de calle de nuestras cofradías, y los contamos de forma clara y cercana».\n"
         "3. Transparencia: «Cada publicación nace de un documento verificable de hemeroteca, y cualquiera que lo quiera puede recibir el original para comprobarlo con sus propios ojos»."),
        ("MÉTODO DE RIGOR DOCUMENTAL", COL_ORO,
         "• Fuente cerrada: todo dato, fecha, nombre, templo, escultor, cifra, prenda y cita « » sale literalmente del documento archivado.\n"
         "• Verificación: transcribimos el recorte original y auditamos cada dato frente al texto y al calendario litúrgico real de aquel año.\n"
         "• Léxico de Murcia capital: estante, cabo de andas, capuz, enaguas, sená, cíngulo, medias de repizco, esparteñas, trono/paso o tarima — solo si el documento lo trata."),
        ("EL SISTEMA «ARCHIVO»", COL_BURDEOS,
         "«Quien quiera ver la plana completa solo tiene que comentar la palabra ARCHIVO en la publicación. Nuestro sistema detecta el comentario y envía automáticamente por mensaje privado el enlace al documento histórico original en Drive (o lo deja en respuesta pública si la persona tiene los privados cerrados)»."),
        ("RITMO RECOMENDADO EN EL PODCAST", COL_ORO,
         "Abre con el titular-gancho, narra los hechos de corrido (sin leer cabecera ni página dentro del relato), apóyate en 1–2 citas literales « » y cierra con el remate. La referencia exacta queda en el pie de cada página."),
    ]
    for tit_b, col_b, txt_b in bloques_ch:
        p.insert_text((48, y + 9), tit_b, fontname="LSB", fontsize=8.8, color=COL_ORO)
        y += 14
        lineas_b = _envolver_texto_pdf(txt_b, f_reg, 9.8, 474)
        alto_b = max(36, len(lineas_b) * 14.5 + 16)
        p.draw_rect(pymupdf.Rect(48, y, 547, y + alto_b), color=None, fill=COL_CREMA_BOX)
        p.draw_rect(pymupdf.Rect(48, y, 52, y + alto_b), color=None, fill=col_b)
        _dibujar_bloque_texto(p, 60, y + 8, 474, y + alto_b - 4, txt_b, "LSR", f_reg, 9.8, 14.5, COL_TEXTO)
        y += alto_b + 16

    # Pág. 3: Índice rápido
    p, f_reg, f_bold, f_ital = _preparar_pagina_base(doc)
    p.insert_text((48, 62), "ÍNDICE RÁPIDO DE REFERENCIA", fontname="LSB", fontsize=9, color=COL_ORO)
    p.insert_text((48, 86), f"Las {len(fichas)} anécdotas seleccionadas", fontname="LSB", fontsize=19, color=COL_BURDEOS)
    p.draw_line((48, 96), (118, 96), color=COL_BURDEOS, width=2)
    y_i = 116
    p.draw_rect(pymupdf.Rect(44, y_i, 551, y_i + 19), color=None, fill=COL_BURDEOS)
    p.insert_text((50, y_i + 13), "#    Año    Cofradía / Sección                       Titular                                                Estado      Pág.", fontname="LSB", fontsize=7.6, color=COL_BLANCO)
    y_i += 21
    for idx, f in enumerate(fichas, start=1):
        r, c = f["raw"], f["card"]
        if idx % 2 == 0:
            p.draw_rect(pymupdf.Rect(44, y_i, 551, y_i + 24), color=None, fill=COL_CREMA_BOX)
        p.insert_text((50, y_i + 15), f"{idx:02d}", fontname="LSB", fontsize=8, color=COL_BURDEOS)
        p.insert_text((70, y_i + 15), str(r["anio"] or "s/f"), fontname="LSR", fontsize=8, color=COL_TEXTO)
        p.insert_text((102, y_i + 15), r["cofradia"][:22], fontname="LSR", fontsize=7.8, color=COL_TEXTO)
        p.insert_text((215, y_i + 15), str(c["titular_gancho"])[:44], fontname="LSR", fontsize=7.6, color=COL_TEXTO)
        p.insert_text((462, y_i + 15), r["estado_ig"][:10], fontname="LSB", fontsize=7.2, color=COL_MUTED)
        p.insert_text((525, y_i + 15), str(idx + 3), fontname="LSB", fontsize=8, color=COL_BURDEOS)
        p.draw_line((44, y_i + 24), (551, y_i + 24), color=COL_ORO, width=0.25)
        y_i += 25

    # Págs. 4..N: 1 ficha por página con recorte real si existe
    for idx, f in enumerate(fichas, start=1):
        r, c, img_b = f["raw"], f["card"], f.get("recorte_jpg") or b""
        p, f_reg, f_bold, f_ital = _preparar_pagina_base(doc)

        # Cabecera superior + badge
        p.insert_text((46, 56), f"ANÉCDOTA {idx:02d}/{len(fichas)}  •  {r['cofradia'].upper()[:34]}  •  {r['anio'] or 's/f'}", fontname="LSB", fontsize=8.3, color=COL_MUTED)
        badge_col = COL_VERDE if "INÉDITA" in r["estado_ig"] else (COL_AZUL if "PROGRAMADA" in r["estado_ig"] else COL_BURDEOS)
        bw = max(66, f_bold.text_length(r["estado_ig"], fontsize=7.3) + 14)
        p.draw_rect(pymupdf.Rect(549 - bw, 44, 549, 60), color=None, fill=badge_col)
        p.insert_textbox(pymupdf.Rect(549 - bw, 45, 549, 60), r["estado_ig"], fontname="LSB", fontsize=7.3, color=COL_BLANCO, align=1)
        p.draw_line((46, 65), (549, 65), color=COL_MUTED, width=0.8)

        # Titular / gancho
        y = 75
        y = _dibujar_bloque_texto(p, 46, y, 503, 145, c["titular_gancho"], "LSB", f_bold, 15.5, 20, COL_BURDEOS)
        p.draw_line((46, y + 4), (108, y + 4), color=COL_BURDEOS, width=2)
        y += 14

        # Guion oral (+ recorte real a la derecha si está disponible)
        p.insert_text((46, y + 9), "GUION ORAL PARA EL MICRÓFONO (60–90 SEGUNDOS)", fontname="LSB", fontsize=8.3, color=COL_ORO)
        y += 14
        if img_b:
            oral_w = 318
            img_rect = pymupdf.Rect(376, y, 549, y + 235)
            p.draw_rect(img_rect, color=COL_MUTED, fill=COL_CREMA_BOX, width=0.8)
            try:
                p.insert_image(pymupdf.Rect(380, y + 4, 545, y + 220), stream=img_b, keep_proportion=True)
            except Exception as e:
                print(f"   [dossier_entrevista L663] {type(e).__name__}: {str(e)[:60]}")
            p.insert_textbox(pymupdf.Rect(380, y + 220, 545, y + 234), "Recorte del archivo original", fontname="LSI", fontsize=7.2, color=COL_MUTED, align=1)
            y_oral_fin = _dibujar_bloque_texto(p, 46, y, oral_w, y + 255, c["narracion_oral"], "LSR", f_reg, 10.2, 14.8, COL_TEXTO)
            y = max(y_oral_fin, y + 245) + 12
        else:
            y = _dibujar_bloque_texto(p, 46, y, 503, 450, c["narracion_oral"], "LSR", f_reg, 10.8, 16, COL_TEXTO) + 14

        # Caja datos exactos y citas literales
        bloque_datos_txt = ""
        if c.get("datos_exactos"):
            bloque_datos_txt += "\n".join(f"• {d}" for d in c["datos_exactos"])
        if c.get("citas_literales"):
            bloque_datos_txt += ("\n\n" if bloque_datos_txt else "") + "\n".join(c["citas_literales"])
        if not bloque_datos_txt:
            bloque_datos_txt = "Sin cita literal breve adicional; apóyate en la narración verificada superior."
        n_lin_d = len(_envolver_texto_pdf(bloque_datos_txt, f_reg, 9.2, 476))
        alto_d = max(56, min(200, n_lin_d * 13.4 + 26))
        p.draw_rect(pymupdf.Rect(46, y, 549, y + alto_d), color=None, fill=COL_CREMA_BOX)
        p.draw_rect(pymupdf.Rect(46, y, 50, y + alto_d), color=None, fill=COL_BURDEOS)
        p.insert_text((58, y + 13), "DATOS EXACTOS Y CITAS LITERALES « »", fontname="LSB", fontsize=8.0, color=COL_BURDEOS)
        _dibujar_bloque_texto(p, 58, y + 18, 476, y + alto_d - 6, bloque_datos_txt, "LSR", f_reg, 9.2, 13.4, COL_TEXTO)
        y += alto_d + 12

        # Caja remate
        if y < 650:
            n_lin_r = len(_envolver_texto_pdf(c["remate"], f_reg, 9.6, 476))
            alto_r = max(44, min(92, n_lin_r * 13.8 + 26))
            p.draw_rect(pymupdf.Rect(46, y, 549, y + alto_r), color=COL_CREMA_BOX, fill=COL_CREMA_ALT, width=0.6)
            p.draw_rect(pymupdf.Rect(46, y, 50, y + alto_r), color=None, fill=COL_ORO)
            p.insert_text((58, y + 13), "REMATE BREVE / INVITACIÓN A LA AUDIENCIA", fontname="LSB", fontsize=8.0, color=COL_ORO)
            _dibujar_bloque_texto(p, 58, y + 18, 476, y + alto_r - 4, c["remate"], "LSR", f_reg, 9.6, 13.8, COL_TEXTO)

        # Pie de cita exacto (estrictamente fuera del relato oral)
        y_pie = 720
        p.draw_line((46, y_pie), (549, y_pie), color=COL_MUTED, width=0.8)
        pie_txt = (
            f"Referencia exacta: {r['periodico']}  |  Fecha: {r['fecha'] or '-'}  |  Archivo: {r['archivo']}\n"
            f"Ubicación en plana: {r['ubicacion']}  |  Estado perfil: {r['estado_ig']}"
        )
        y_lnk = _dibujar_bloque_texto(p, 46, y_pie + 5, 495, 780, pie_txt, "LSR", f_reg, 8.2, 11.8, COL_MUTED)
        if r.get("drive_url") and r["drive_url"].startswith("http"):
            lnk_txt = f"Original en Drive: {r['drive_url']}"
            p.insert_text((46, y_lnk + 9), lnk_txt[:105], fontname="LSB", fontsize=7.8, color=COL_BURDEOS)
            p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(46, y_lnk, 520, y_lnk + 13), "uri": r["drive_url"]})

        p.insert_textbox(pymupdf.Rect(46, 792, 549, 808), f"Las Correlativas Murcianas  •  Dossier Podcast  •  Página {idx + 3} de {len(fichas) + 3}", fontname="LSB", fontsize=7.5, color=COL_MUTED, align=1)

    doc.save(out_pdf_path, deflate=True)
    doc.close()


def _subir_pdf_drive(pdf_bytes: bytes, nom_pdf: str) -> str:
    if not DRIVE_UPLOAD_URL:
        return ""
    payload = {
        "folderId": "PUBLICACIONES",
        "fileName": nom_pdf,
        "mimeType": "application/pdf",
        "fileBase64": base64.b64encode(pdf_bytes).decode("utf-8"),
        **({"secret": WEBAPP_SECRET} if WEBAPP_SECRET else {}),
    }
    try:
        r = requests.post(DRIVE_UPLOAD_URL, json=payload, allow_redirects=True, timeout=60)
        if r.status_code == 200 and r.text.strip().startswith("{"):
            d = r.json()
            return str(d.get("url") or "")
    except Exception as e:
        print(f"   [Aviso subida Drive PDF] {e}")
    return ""


def main():
    if not SA_KEY_RAW or not SHEET_ID:
        raise RuntimeError("Faltan GCP_SA_KEY o SHEET_ID.")
    creds = service_account.Credentials.from_service_account_info(
        json.loads(SA_KEY_RAW),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly", "https://www.googleapis.com/auth/drive.readonly"],
    )
    sheets_svc = build("sheets", "v4", credentials=creds)
    drive_svc = build("drive", "v3", credentials=creds)

    print(f"-> Seleccionando las {TOTAL_ANECDOTAS} mejores anécdotas diversas de Hemeroteca...")
    elegidas = _seleccionar_top_anecdotas(sheets_svc)
    print(f"   ✓ {len(elegidas)} anécdotas seleccionadas.")

    fichas = []
    for idx, it in enumerate(elegidas, start=1):
        print(f"-> [{idx}/{len(elegidas)}] {it['cofradia']} ({it['fecha']}) — {it['archivo']}")
        card = _redactar_ficha_podcast(it)
        rec_b = _descargar_recorte_hd(drive_svc, it)
        fichas.append({"raw": it, "card": card, "recorte_jpg": rec_b})
        time.sleep(0.4)

    fecha_f = datetime.now(TZ_ES).strftime("%Y-%m-%d")
    out_pdf = f"DOSSIER_ENTREVISTA_PODCAST_HD_{fecha_f}.pdf"
    compilar_pdf_dossier(fichas, out_pdf)
    print(f"✓ PDF generado localmente: {out_pdf} ({os.path.getsize(out_pdf) // 1024} KB)")

    with open(out_pdf, "rb") as fh:
        url_dr = _subir_pdf_drive(fh.read(), out_pdf)
    if url_dr:
        print(f"✓ Subido a Drive: {url_dr}")


if __name__ == "__main__":
    main()
