import base64
import hashlib
import io
import json
import os
import re
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pymupdf
import requests
from curl_cffi import requests as cffi_requests
from googleapiclient.http import MediaIoBaseDownload
from PIL import Image

import herramientas_lab as hl
import ia_comite

FOTOTECA_FOLDER_ID_DEFAULT = os.environ.get("FOTOTECA_FOLDER_ID", "").strip() or "1iBxk5BPYGZdSQ9ne_HTAxX7lKKS4y-1E"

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

LEXICO_MURCIANO_POSITIVO = (
    "LÉXICO NAZARENO AUTÉNTICO DE MURCIA CAPITAL (USAR SOLO SI EL DOCUMENTO TRATA ESE ELEMENTO):\n"
    "- 'estante' / 'estantes': (1) nazareno que carga el trono al hombro; (2) vara con horqueta para calzar el trono.\n"
    "- 'cabo de andas': quien dirige a los estantes del paso.\n"
    "- 'capuz': capirote cónico de tela.\n"
    "- 'enaguas': prenda blanca almidonada bajo la túnica corta.\n"
    "- 'sená': buche de la túnica sujeta en la cintura con el 'cíngulo'.\n"
    "- 'medias de repizco', 'ligas', 'esparteñas', 'mayordomo', 'burlas', 'trono' / 'paso', 'tarima'."
)

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

_PROVS_AGOTADOS = set()
_PROVS_COOLDOWN = {}


def limpiar_texto(txt: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(txt or ""))
        if unicodedata.category(c) != "Mn"
    ).lower().strip()


def clasificar_cofradia(txt: str) -> tuple[str, str]:
    t = limpiar_texto(re.sub(r"^(🎬 REEL|🧪 REEL TRIAL|🎭 MIXTO|📱 STORY)\s*:\s*", "", txt or "", flags=re.I))
    reglas = (
        ("amparo", ("amparo", "san nicolas")),
        ("fe", ("capuchino", "cofradia de la fe")),
        ("caridad", ("caridad",)),
        ("esperanza", ("esperanza", "san pedro")),
        ("perdon", ("perdon", "antolin", "malva")),
        ("salud", ("salud",)),
        ("yacente", ("yacente", "soledad", "san juan de dios")),
        ("rescate", ("rescate", "san juan")),
        ("sangre", ("sangre", "colorao", "colorados")),
        ("refugio", ("refugio", "silencio")),
        ("jesus", ("jesus", "salzillo", "nazareno")),
        ("misericordia", ("misericordia", "san esteban")),
        ("servitas", ("servitas", "angustias")),
        ("sepulcro", ("sepulcro", "entierro")),
        ("resucitado", ("resucitado", "resurreccion")),
    )
    mapa_nom = dict(ORDEN_COFRADIAS)
    for key, pats in reglas:
        if any(p in t for p in pats) or (key == "fe" and re.search(r"\bfe\b", t)) or (key == "amparo" and re.search(r"\bnicolas\b", t)):
            return key, mapa_nom[key]
    return "otros", mapa_nom["otros"]


def parsear_fecha_iso(fecha_str: str) -> tuple[str, int]:
    s = str(fecha_str or "").strip()
    m1 = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](1[5-9]\d{2}|20\d{2})", s)
    if m1:
        d, mo, y = int(m1.group(1)), int(m1.group(2)), int(m1.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}", y
    m2 = re.search(r"(1[5-9]\d{2}|20\d{2})-(\d{1,2})-(\d{1,2})", s)
    if m2:
        y, mo, d = int(m2.group(1)), int(m2.group(2)), int(m2.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}", y
    my = re.search(r"\b(1[5-9]\d{2}|20\d{2})\b", s)
    if my:
        y = int(my.group(1))
        return f"{y:04d}-01-01", y
    return "9999-12-31", 0


def calcular_domingo_resurreccion(anio: int) -> date:
    a, b, c = anio % 19, anio // 100, anio % 100
    d, e, f = b // 4, b % 4, (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = ((h + l - 7 * m + 114) % 31) + 1
    return date(anio, mes, dia)


def contexto_liturgico(fecha_str: str) -> str:
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](18\d{2}|19\d{2}|20\d{2})", str(fecha_str or ""))
    if not m:
        return ""
    try:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        f_doc = date(y, mo, d)
        res = calcular_domingo_resurreccion(y)
        ramos = res - timedelta(days=7)
        if f_doc < ramos:
            dias = (ramos - f_doc).days
            est = f"ES {dias} DÍAS ANTERIOR AL DOMINGO DE RAMOS DE {y} (CUARESMA): NO narres la procesión de {y} en pasado como ya realizada."
        elif f_doc <= res:
            est = f"PERTENECE A LA SEMANA SANTA DE {y} ({f_doc.strftime('%d/%m/%Y')})."
        else:
            est = f"ES POSTERIOR A LA SEMANA SANTA DE {y}."
        return f"CALENDARIO LITÚRGICO {y}: Ramos={ramos.strftime('%d/%m/%Y')}, Resurrección={res.strftime('%d/%m/%Y')}. {est}"
    except Exception:
        return ""


def extraer_drive_id(txt: str) -> str:
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", str(txt or "")) or re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", str(txt or ""))
    return m.group(1) if m else (txt.strip() if re.match(r"^[a-zA-Z0-9_-]{15,}$", str(txt or "").strip()) else "")


def _limpiar_cf_token(raw: str) -> str:
    s = (raw or "").strip()
    m = re.search(r"Bearer\s+([A-Za-z0-9_.\-=]+)", s)
    if m:
        return m.group(1).strip()
    return "" if ("\n" in s or "curl " in s or "{" in s) else s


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


def llamar_ia_cascada(prompt: str, img_bytes: bytes = b"", img_mime: str = "image/jpeg", temperatura: float = 0.05) -> dict | None:
    """Cascada gratuita de 8 proveedores (Gemini -> Groq -> SambaNova -> Mistral -> NVIDIA -> Cohere -> Cloudflare -> OpenRouter)."""
    gem_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    if gem_keys:
        try:
            from google import genai
            from google.genai import types
            contents = [types.Part.from_bytes(data=img_bytes, mime_type=img_mime), prompt] if img_bytes else prompt
            for mod in ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False)[:3]:
                for k in gem_keys:
                    try:
                        cl = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=30_000))
                        cfg_kw = {"response_mime_type": "application/json", "temperature": temperatura}
                        if "3.8" in mod or "4-" in mod:
                            cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                        resp = cl.models.generate_content(model=mod, contents=contents, config=types.GenerateContentConfig(**cfg_kw))
                        d = _extraer_json(getattr(resp, "text", "") or "")
                        if d:
                            return d
                    except Exception:
                        continue
        except Exception:
            pass

    es_vis = bool(img_bytes)
    b64 = base64.b64encode(img_bytes).decode("utf-8") if es_vis else ""
    cf_acc = os.environ.get("CF_ACCOUNT_ID", "").strip()
    cf_tok = _limpiar_cf_token(os.environ.get("CF_API_TOKEN", ""))

    proveedores = [
        ("Groq", "https://api.groq.com/openai/v1/chat/completions", os.environ.get("GROQ_API_KEY", "").split(",")[0].strip(), ia_comite.descubrir_modelos_groq(es_vision=es_vis)[:2], True),
        ("SambaNova", "https://api.sambanova.ai/v1/chat/completions", os.environ.get("SAMBANOVA_API_KEY", "").split(",")[0].strip(), ["gpt-oss-120b", "Meta-Llama-3.3-70B-Instruct"] if not es_vis else [], False),
        ("Mistral", "https://api.mistral.ai/v1/chat/completions", os.environ.get("MISTRAL_API_KEY", "").split(",")[0].strip(), ["mistral-small-latest", "mistral-medium-latest"] if not es_vis else [], True),
        ("NVIDIA", "https://integrate.api.nvidia.com/v1/chat/completions", os.environ.get("NVIDIA_API_KEY", "").split(",")[0].strip(), ia_comite.descubrir_modelos_nvidia()[:2] if not es_vis else ["google/gemma-4-31b-it"], False),
        ("Cohere", "https://api.cohere.ai/compatibility/v1/chat/completions", os.environ.get("COHERE_API_KEY", "").split(",")[0].strip(), ["command-a-03-2025"] if not es_vis else [], False),
        ("Cloudflare", f"https://api.cloudflare.com/client/v4/accounts/{cf_acc}/ai/v1/chat/completions" if cf_acc else "", cf_tok, ["@cf/openai/gpt-oss-120b"] if not es_vis else [], False),
        ("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", os.environ.get("OPENROUTER_API_KEY", "").split(",")[0].strip(), ia_comite.descubrir_modelos_openrouter_gratis(es_vision=es_vis)[:2], False),
    ]

    ahora = time.time()
    for prov, url, tok, mods, use_j in proveedores:
        if not url or not tok or not mods or prov in _PROVS_AGOTADOS or ahora < _PROVS_COOLDOWN.get(prov, 0):
            continue
        for mod in mods:
            try:
                content = (
                    [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:{img_mime};base64,{b64}"}}]
                    if es_vis else prompt
                )
                pay = {"model": mod, "temperature": temperatura, "max_tokens": 2200, "messages": [{"role": "user", "content": content}]}
                if use_j:
                    pay["response_format"] = {"type": "json_object"}
                if prov == "Groq" and es_vis and "qwen" in mod.lower():
                    pay["reasoning_effort"] = "none"
                r = cffi_requests.post(url, headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, json=pay, timeout=28)
                if r.status_code == 200:
                    choices = (r.json() or {}).get("choices") or []
                    txt = (choices[0].get("message") or {}).get("content", "") if choices else ""
                    d = _extraer_json(txt)
                    if d:
                        return d
                elif r.status_code in (401, 402, 403):
                    _PROVS_AGOTADOS.add(prov)
                    break
                elif r.status_code in (429, 500, 502, 503):
                    _PROVS_COOLDOWN[prov] = time.time() + 45
                    break
            except Exception:
                _PROVS_COOLDOWN[prov] = time.time() + 30
    return None


def depurar_lexico_murciano(texto: str, fuente_ref: str = "") -> str:
    ref_low = limpiar_texto(fuente_ref)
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
        if seg.startswith("«") and seg.endswith("»") and ref_low:
            frag = limpiar_texto(seg[1:-1])[:20]
            if len(frag) >= 6 and frag in ref_low:
                continue
        s = seg
        for pat, rep in reemplazos:
            s = re.sub(pat, rep, s, flags=re.I)
        partes[i] = s
    return "".join(partes).strip()


def verificar_citas_en_fuente(citas: list, fuente: str) -> list[str]:
    src = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", limpiar_texto(fuente)))
    if not src:
        return []
    out = []
    for c in (citas or []):
        raw = str(c or "").strip(" «»\"'\n")
        if len(raw) < 8:
            continue
        cn = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", limpiar_texto(raw))).strip()
        if cn in src:
            out.append(f"«{raw}»")
            continue
        toks = [w for w in cn.split() if len(w) >= 4]
        if len(toks) >= 3 and (sum(1 for w in toks if w in src) / len(toks)) >= 0.85:
            out.append(f"«{raw}»")
    return out[:4]


# =====================================================================
# AGENTE 1: ARCHIVERO Y RECORTADOR (DESCARGA, RECORTE HD, LIMPIEZA FFT)
# =====================================================================
class AgenteArchiveroRecortador:
    def __init__(self, drive_svc=None, drive_upload_url: str = "", webapp_secret: str = ""):
        self.drive_svc = drive_svc
        self.drive_upload_url = drive_upload_url
        self.webapp_secret = webapp_secret

    def descargar_original_bytes(self, drive_url_or_id: str) -> bytes:
        fid = extraer_drive_id(drive_url_or_id)
        if not fid:
            return b""
        if self.drive_svc is not None:
            try:
                fh = io.BytesIO()
                dl = MediaIoBaseDownload(fh, self.drive_svc.files().get_media(fileId=fid, supportsAllDrives=True))
                done = False
                while not done:
                    _, done = dl.next_chunk()
                if fh.getvalue():
                    return fh.getvalue()
            except Exception:
                pass
        s = cffi_requests.Session(impersonate="chrome")
        for u in (
            f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t",
            f"https://lh3.googleusercontent.com/d/{fid}=s2200",
        ):
            try:
                r = s.get(u, timeout=28)
                if r.status_code == 200 and len(r.content) > 1500 and "text/html" not in (r.headers.get("content-type") or "").lower():
                    return r.content
            except Exception:
                pass
        return b""

    def procesar_recorte(self, raw_bytes: bytes, ubicacion: str = "", caja_norm: list | None = None, citas_obj: list[str] | None = None) -> tuple[bytes, str]:
        """Devuelve (recorte_jpg_bytes, texto_embebido_pdf_si_habia)."""
        if not raw_bytes:
            return b"", ""
        pag = 1
        mp = re.search(r"P[aá]g\.?\s*(\d+)", str(ubicacion or ""), re.I)
        if mp:
            pag = max(1, int(mp.group(1)))

        texto_pdf = ""
        try:
            if raw_bytes.startswith(b"%PDF-"):
                doc = pymupdf.open(stream=raw_bytes, filetype="pdf")
                idx = max(0, min(len(doc) - 1, pag - 1))
                texto_pdf = (doc[idx].get_text("text") or "").strip()
                pix = doc[idx].get_pixmap(dpi=175, alpha=False)
                im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                doc.close()
            else:
                im = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
        except Exception:
            return b"", texto_pdf

        caja = None
        if isinstance(caja_norm, list) and len(caja_norm) == 4:
            try:
                vals = [float(v) for v in caja_norm]
                esc = 1000.0 if max(vals) <= 1.0 else 1.0
                caja = [max(0, min(1000, int(round(v * esc)))) for v in vals]
            except Exception:
                caja = None

        # Si no había caja guardada, localiza localmente con Tesseract + OpenCV (0 tokens IA)
        if not caja:
            try:
                hits_ocr = hl.localizar_cajas_palabras_ocr(im, citas_obj or [])
                if hits_ocr:
                    ymin = max(0, min(x["ymin"] for x in hits_ocr) - 45)
                    xmin = max(0, min(x["xmin"] for x in hits_ocr) - 35)
                    ymax = min(1000, max(x["ymax"] for x in hits_ocr) + 85)
                    xmax = min(1000, max(x["xmax"] for x in hits_ocr) + 35)
                    if ymax > ymin + 60 and xmax > xmin + 80:
                        caja = [ymin, xmin, ymax, xmax]
            except Exception:
                pass

        if caja and caja[2] > caja[0] + 30 and caja[3] > caja[1] + 30:
            w, h = im.size
            y1 = max(0, caja[0] - 10)
            x1 = max(0, caja[1] - 10)
            y2 = min(1000, caja[2] + 10)
            x2 = min(1000, caja[3] + 10)
            im = im.crop((int(x1 * w / 1000), int(y1 * h / 1000), int(x2 * w / 1000), int(y2 * h / 1000)))

        try:
            im = hl.destramar_halftone_fft(im)
        except Exception:
            pass

        im.thumbnail((1400, 1400), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=86, optimize=True)
        return buf.getvalue(), texto_pdf

    def subir_archivo_drive(self, data_bytes: bytes, nombre: str, mime: str, folder_id: str = "PUBLICACIONES") -> tuple[str, str]:
        if not self.drive_upload_url or not data_bytes:
            return "", ""
        payload = {
            "folderId": folder_id,
            "fileName": nombre,
            "mimeType": mime,
            "fileBase64": base64.b64encode(data_bytes).decode("utf-8"),
            **({"secret": self.webapp_secret} if self.webapp_secret else {}),
        }
        try:
            r = requests.post(self.drive_upload_url, json=payload, allow_redirects=True, timeout=55)
            if r.status_code == 200 and r.text.strip().startswith("{"):
                d = r.json()
                return str(d.get("id") or ""), str(d.get("url") or "")
        except Exception:
            pass
        return "", ""


# =====================================================================
# AGENTE 2: DOCUMENTALISTA DE FOTOGRAFÍAS (ATRIBUCIÓN ESTRICTA, 0 AZAR)
# =====================================================================
class AgenteDocumentalistaFotos:
    def __init__(self, drive_svc, archivero: AgenteArchiveroRecortador):
        self.drive_svc = drive_svc
        self.archivero = archivero

    def listar_y_clasificar_nuevas(self, folder_id: str, ids_ya_indexados: set, max_vision_nuevas: int = 4) -> list[list]:
        if not self.drive_svc or not folder_id:
            return []
        excl = ("logo", "escudo", "marca", "watermark", "lcm", "cover", "portada", "lamina_")
        nuevas_filas = []
        vis_usadas = 0
        pt = None
        while True:
            res = self.drive_svc.files().list(
                q=f"'{folder_id}' in parents and trashed = false",
                pageSize=100, pageToken=pt, fields="nextPageToken, files(id, name, mimeType, description)",
                includeItemsFromAllDrives=True, supportsAllDrives=True,
            ).execute()
            for f in res.get("files", []):
                fid = str(f.get("id") or "").strip()
                nom = str(f.get("name") or "").strip()
                nl = nom.lower()
                mime = str(f.get("mimeType") or "").lower()
                if not fid or fid in ids_ya_indexados or any(p in nl for p in excl):
                    continue
                if "image" not in mime and not nl.endswith((".jpg", ".jpeg", ".png", ".webp")):
                    continue

                ids_ya_indexados.add(fid)
                url_dr = f"https://drive.google.com/file/d/{fid}/view"
                desc = str(f.get("description") or "").strip()
                txt_meta = f"{nom} {desc}"
                cof_k, _ = clasificar_cofradia(txt_meta)
                m_anio = re.search(r"\b(18\d{2}|19\d{2}|20[0-2]\d)\b", txt_meta)
                anio_dec = m_anio.group(1) if m_anio else ""
                paso_img = ""
                fuente_atr = "Nombre/Metadatos Drive"
                estado_val = "PENDIENTE_VALIDAR"
                notas = ""

                if cof_k != "otros" and anio_dec:
                    estado_val = "PENDIENTE_VALIDAR"
                    notas = "Atribución preliminar por nombre de archivo; pendiente de validar en panel."
                elif vis_usadas < max_vision_nuevas:
                    raw_b = self.archivero.descargar_original_bytes(fid)
                    if raw_b:
                        try:
                            im = Image.open(io.BytesIO(raw_b)).convert("RGB")
                            im.thumbnail((640, 640), Image.Resampling.LANCZOS)
                            buf = io.BytesIO()
                            im.save(buf, format="JPEG", quality=80)
                            prompt_f = (
                                "Eres documentalista fotográfico de la Semana Santa de Murcia capital.\n"
                                f"Nombre archivo: {nom}\n"
                                "Analiza esta foto histórica. Si NO puedes identificar con alta seguridad la cofradía o el paso, "
                                "pon confianza='DUDOSA' y cofradia='otros' (PROHIBIDO adivinar).\n"
                                'SOLO JSON: {"cofradia_texto":"...","paso_o_imagen":"...","anio_o_decada":"ej: años 50 o Indeterminado","confianza":"ALTA|DUDOSA","observacion":"..."}'
                            )
                            d_vis = llamar_ia_cascada(prompt_f, img_bytes=buf.getvalue(), temperatura=0.0)
                            vis_usadas += 1
                            if d_vis:
                                if str(d_vis.get("confianza") or "").upper() == "ALTA" and d_vis.get("cofradia_texto"):
                                    cof_k, _ = clasificar_cofradia(d_vis["cofradia_texto"])
                                paso_img = str(d_vis.get("paso_o_imagen") or "").strip()[:120]
                                anio_dec = anio_dec or str(d_vis.get("anio_o_decada") or "").strip()[:40]
                                fuente_atr = "Visión IA (Pendiente validar editor)"
                                notas = str(d_vis.get("observacion") or "")[:220]
                        except Exception:
                            pass

                nuevas_filas.append([
                    f"FOT_{fid[:12]}", fid, nom, url_dr, cof_k,
                    paso_img, anio_dec, fuente_atr, estado_val, "", notas,
                ])
            pt = res.get("nextPageToken")
            if not pt or len(nuevas_filas) >= 25:
                break
        return nuevas_filas


# =====================================================================
# AGENTE 3: CRONISTA DE CAPÍTULO (PROSA DE LIBRO EN FUENTE CERRADA)
# =====================================================================
class AgenteCronistaLibro:
    def redactar_pagina(self, doc: dict, texto_fuente: str, img_bytes: bytes = b"") -> dict:
        lit_ctx = contexto_liturgico(doc.get("fecha", ""))
        tiene_texto_denso = len((texto_fuente or "").strip()) >= 200
        img_envio = b"" if tiene_texto_denso else img_bytes

        prompt = "\n".join(filter(None, [
            "Eres el Historiador y Cronista Principal del 'Libro de la Historia de la Semana Santa de Murcia'.",
            f"Redacta UNA página/entrada cronológica para el capítulo '{doc['cofradia_nombre']}' (Fecha documento: {doc['fecha']}).",
            lit_ctx,
            LEXICO_MURCIANO_POSITIVO,
            "",
            "REGLAS INQUEBRANTABLES DE FUENTE CERRADA:",
            "1. CERO INVENCIÓN: todo dato, fecha, nombre, templo, escultor, prenda, cifra y cita « » debe figurar literalmente en la FUENTE.",
            "2. ESTILO DE LIBRO DE HISTORIA: prosa sobria, elegante y continua (145–230 palabras). Integra de 1 a 3 citas textuales breves entre «comillas latinas».",
            "3. PROHIBIDO mencionar dentro del cuerpo de la narración el nombre del periódico, número de página, columna o firma del periodista (esa cita archivística va exclusivamente en el pie editorial aparte).",
            "4. PROHIBIDO usar muletillas o comentarios sobre el 'tono del cronista', 'sentir popular' o contexto externo no escrito.",
            "5. Si el documento en realidad pertenece a OTRA cofradía distinta o es confuso, indícalo en 'cofradia_confirmada'.",
            "",
            f"FUENTE DOCUMENTAL:\n{texto_fuente[:8500]}" if texto_fuente else "Lee directamente la imagen documental adjunta.",
            "",
            'DEVUELVE SOLO JSON: {"titulo_pagina":"Título breve histórico (máx 85 car.)","cofradia_confirmada":"Nombre exacto","texto_libro":"...","citas_literales":["..."],"datos_clave":{"personajes":[],"templos_calles":[],"escultores_obras":[],"cifras":[]}}',
        ]))

        res = llamar_ia_cascada(prompt, img_bytes=img_envio, temperatura=0.08)
        if not res or not res.get("texto_libro"):
            resumo = " ".join(filter(None, [doc.get("resumen", ""), doc.get("anecdota", "")])).strip()
            return {
                "titulo_pagina": f"{doc['cofradia_nombre']} ({doc.get('fecha') or 's/f'})"[:85],
                "cofradia_confirmada": doc["cofradia_nombre"],
                "texto_libro": depurar_lexico_murciano(resumo, texto_fuente),
                "citas_literales": [],
                "datos_clave": {},
            }

        cuerpo = depurar_lexico_murciano(str(res.get("texto_libro") or "").strip(), texto_fuente)
        citas_ok = verificar_citas_en_fuente(res.get("citas_literales") or [], texto_fuente) if texto_fuente else list(res.get("citas_literales") or [])[:3]
        return {
            "titulo_pagina": depurar_lexico_murciano(str(res.get("titulo_pagina") or doc["cofradia_nombre"]).strip()[:85], texto_fuente),
            "cofradia_confirmada": str(res.get("cofradia_confirmada") or doc["cofradia_nombre"]).strip(),
            "texto_libro": cuerpo,
            "citas_literales": citas_ok,
            "datos_clave": res.get("datos_clave") if isinstance(res.get("datos_clave"), dict) else {},
        }


# =====================================================================
# AGENTE 4: JUEZ VERIFICADOR (AUDITORÍA ESTRICTA + PERTENENCIA)
# =====================================================================
class AgenteJuezLibro:
    def auditar_pagina(self, doc: dict, borrador: dict, texto_fuente: str) -> dict:
        if len((texto_fuente or "").strip()) < 80:
            return {
                "dictamen": "OBSERVACIONES",
                "cofradia_clara": True,
                "notas": "Transcripción original breve; revisar recorte visualmente antes de aprobar.",
                "texto_corregido": borrador["texto_libro"],
            }

        lit_ctx = contexto_liturgico(doc.get("fecha", ""))
        prompt = "\n".join(filter(None, [
            "Eres el Juez Verificador Supremo del 'Libro de la Historia de la Semana Santa de Murcia' (MODO FUENTE CERRADA).",
            f"Audita esta página del capítulo '{doc['cofradia_nombre']}' frente a la FUENTE ORIGINAL LITERAL.",
            lit_ctx,
            "REGLAS:",
            "1. Si algún nombre, templo, escultor, prenda, fecha o cifra en 'texto_libro' NO aparece en la FUENTE ORIGINAL, elimínalo o corrígelo en 'texto_corregido'.",
            "2. Verifica que NO mencione nombre de periódico/página/periodista dentro de 'texto_libro'.",
            "3. Verifica que use léxico murciano auténtico y sin anacronismos litúrgicos.",
            "4. Evalúa 'cofradia_clara': pon false si el documento trata principalmente de otra cofradía o no queda clara la pertenencia.",
            "",
            f"FUENTE ORIGINAL:\n{texto_fuente[:8500]}",
            f"\nBORRADOR A AUDITAR:\n{json.dumps(borrador, ensure_ascii=False)[:3200]}",
            "",
            'DEVUELVE SOLO JSON: {"dictamen":"OK"|"OBSERVACIONES"|"ALERTA","cofradia_clara":true,"notas":"Resumen conciso del dictamen","texto_corregido":"Texto final depurado"}',
        ]))

        res = llamar_ia_cascada(prompt, temperatura=0.0)
        if not res or not res.get("dictamen"):
            return {
                "dictamen": "OBSERVACIONES",
                "cofradia_clara": True,
                "notas": "Pendiente de validación humana del juez (sin respuesta IA).",
                "texto_corregido": borrador["texto_libro"],
            }

        dictamen = str(res.get("dictamen") or "OBSERVACIONES").upper()
        if dictamen not in ("OK", "OBSERVACIONES", "ALERTA"):
            dictamen = "OBSERVACIONES"
        txt_fin = depurar_lexico_murciano(str(res.get("texto_corregido") or borrador["texto_libro"]).strip(), texto_fuente)
        return {
            "dictamen": dictamen,
            "cofradia_clara": bool(res.get("cofradia_clara", True)),
            "notas": str(res.get("notas") or "").strip()[:450],
            "texto_corregido": txt_fin,
        }


def hash_entrada_hemeroteca(archivo: str, fecha: str, cofradia: str, resumen: str, literal: str) -> str:
    raw = f"{archivo}|{fecha}|{cofradia}|{resumen[:120]}|{len(literal)}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:12]
