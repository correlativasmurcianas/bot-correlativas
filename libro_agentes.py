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
from PIL import Image, ImageOps

try:
    import herramientas_lab as hl
except Exception:
    hl = None

try:
    import ia_comite
except Exception:
    ia_comite = None

try:
    from rapidfuzz import fuzz as rf_fuzz
except Exception:
    rf_fuzz = None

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
ORDEN_COF_MAP = {k: idx for idx, (k, _) in enumerate(ORDEN_COFRADIAS)}
NOMBRES_COF_MAP = dict(ORDEN_COFRADIAS)

LEXICO_MURCIANO_POSITIVO = (
    "LÉXICO NAZARENO AUTÉNTICO DE MURCIA CAPITAL (USAR SOLO SI EL DOCUMENTO TRATA ESE ELEMENTO):\n"
    "- 'estante' / 'estantes': (1) nazareno que carga el trono al hombro; (2) vara con horqueta para calzar el trono.\n"
    "- 'cabo de andas': quien dirige a los estantes del paso.\n"
    "- 'capuz': capirote cónico de tela.\n"
    "- 'enaguas': prenda blanca almidonada bajo la túnica corta.\n"
    "- 'sená': buche de la túnica sujeta en la cintura con el 'cíngulo'.\n"
    "- 'medias de repizco', 'ligas', 'esparteñas', 'mayordomo', 'burlas', 'trono' / 'paso', 'tarima'."
)

GLOSARIO_MURCIANO = [
    ("estante", "Estante", "Nazareno que porta el trono sobre el hombro y, por extensión, vara con horqueta metálica empleada para descansar el trono durante las paradas."),
    ("cabo de andas", "Cabo de andas", "Nazareno que dirige a los estantes de un paso golpeando la placa del trono para marcar el inicio y alto de la marcha."),
    ("capuz", "Capuz", "Prenda cónica de tela que cubre la cabeza del nazareno; corto y romo con la cara descubierta en los estantes tradicionales o alto de penitente."),
    ("enaguas", "Enaguas", "Prenda interior blanca y almidonada que visten los estantes bajo la túnica corta para darle vuelo."),
    ("sená", "Sená", "Pliegue o buche amplio de la túnica ceñida a la cintura con el cíngulo, donde los nazarenos llevan caramelos, habas o monas."),
    ("cíngulo", "Cíngulo", "Cordón anudado a la cintura que sujeta la túnica y sostiene la sená."),
    ("medias de repizco", "Medias de repizco", "Medias blancas caladas tradicionales de la vestimenta nazarena huertana."),
    ("esparteñas", "Esparteñas", "Calzado tradicional de esparto atado con cintas utilizado por los estantes murcianos."),
    ("burlas", "Burlas", "Brazos o varales salientes del trono sobre los que apoyan los estantes el hombro para cargarlo."),
    ("mayordomo", "Mayordomo", "Miembro de la junta o cargo directivo encargado del gobierno, orden y protocolo de la cofradía o paso."),
    ("trono", "Trono / Paso", "Andas procesionales sobre las que se disponen las imágenes escultóricas durante el desfile."),
    ("tarima", "Tarima", "Base estructural del trono donde descansan las peanas de las imágenes."),
]

_MESES_ES = {
    "enero": 1, "ene": 1,
    "febrero": 2, "feb": 2,
    "marzo": 3, "mar": 3,
    "abril": 4, "abr": 4,
    "mayo": 5, "may": 5,
    "junio": 6, "jun": 6,
    "julio": 7, "jul": 7,
    "agosto": 8, "ago": 8,
    "septiembre": 9, "setiembre": 9, "sep": 9, "sept": 9, "set": 9,
    "octubre": 10, "oct": 10,
    "noviembre": 11, "nov": 11,
    "diciembre": 12, "dic": 12,
}

_ROMANOS = {"i": 1, "v": 5, "x": 10, "l": 50}

_GEMINI_EXCLUIR_RE = re.compile(
    r"(?:pro|ultra|argon|carbon|neon|tts|image|imagen|veo|embed|decision|aqa|"
    r"robotics|computer|research|live|audio|nano|transcribe|lyria|learnlm|"
    r"customtools|latest|gemma|omni|antigravity|exp-|\b1\.0\b|\b1\.5\b|\b2\.0\b|\b2\.5\b|\b3\.[0-4]\b)"
)

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

_PROVS_AGOTADOS = set()
_PROVS_COOLDOWN = {}
_GEM_MODS_PAUSA = {}


def limpiar_texto(txt: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(txt or ""))
        if unicodedata.category(c) != "Mn"
    ).lower().strip()


def _romano_a_int(s: str) -> int:
    total, prev = 0, 0
    for ch in reversed(s.lower().strip()):
        val = _ROMANOS.get(ch, 0)
        if not val:
            return 0
        if val < prev:
            total -= val
        else:
            total += val
            prev = val
    return total


def _validar_ymd(y: int, mo: int, d: int) -> str:
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return ""


def _parsear_una_fecha(s: str) -> tuple[str, int, int]:
    """Devuelve (fecha_iso, anio, precision): 3=día, 2=mes, 1=año/siglo, 0=sin fecha."""
    raw = str(s or "").strip()
    if not raw:
        return "9999-12-31", 0, 0
    norm = limpiar_texto(raw)

    m = re.search(r"\b(1[4-9]\d{2}|20\d{2})[./-](\d{1,2})[./-](\d{1,2})\b", norm)
    if m:
        iso = _validar_ymd(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if iso:
            return iso, int(m.group(1)), 3

    m = re.search(r"(?<!\d)(\d{1,2})[./-](\d{1,2})[./-](1[4-9]\d{2}|20\d{2})(?!\d)", norm)
    if m:
        iso = _validar_ymd(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        if iso:
            return iso, int(m.group(3)), 3

    m = re.search(r"(?<!\d)(1[8-9]\d{2}|20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)", norm)
    if m:
        iso = _validar_ymd(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if iso:
            return iso, int(m.group(1)), 3

    meses_pat = "|".join(sorted(_MESES_ES.keys(), key=len, reverse=True))
    m = re.search(rf"\b(\d{{1,2}})\s+(?:de\s+)?({meses_pat})\.?\s+(?:de[l]?\s+)?(1[4-9]\d{{2}}|20\d{{2}})\b", norm)
    if m:
        mo = _MESES_ES.get(m.group(2), 0)
        iso = _validar_ymd(int(m.group(3)), mo, int(m.group(1)))
        if iso:
            return iso, int(m.group(3)), 3

    m = re.search(rf"\b({meses_pat})\.?\s+(?:de[l]?\s+)?(1[4-9]\d{{2}}|20\d{{2}})\b", norm)
    if m:
        mo = _MESES_ES.get(m.group(1), 0)
        iso = _validar_ymd(int(m.group(2)), mo, 1)
        if iso:
            return iso, int(m.group(2)), 2

    m = re.search(r"(?<!\d)(\d{1,2})[./-](1[4-9]\d{2}|20\d{2})(?!\d)", norm)
    if m:
        iso = _validar_ymd(int(m.group(2)), int(m.group(1)), 1)
        if iso:
            return iso, int(m.group(2)), 2

    m = re.search(r"(?<!\d)(1[4-9]\d{2}|20\d{2})(?!\d)", norm)
    if m:
        y = int(m.group(1))
        return f"{y:04d}-01-01", y, 1

    m = re.search(r"\b(?:siglo|s\.?)\s*([ivxl]{1,6})\b", norm)
    if m:
        sig = _romano_a_int(m.group(1))
        if 14 <= sig <= 21:
            y_ini = (sig - 1) * 100 + 1
            return f"{y_ini:04d}-01-01", y_ini, 1

    return "9999-12-31", 0, 0


def parsear_fecha_iso(fecha_str: str, fallback_archivo: str = "") -> tuple[str, int]:
    """Parsea fechas numéricas, compactas YYYYMMDD y español natural; rescata precisión del nombre de archivo."""
    f1, y1, p1 = _parsear_una_fecha(fecha_str)
    if p1 >= 3 or not fallback_archivo:
        return f1, y1
    f2, y2, p2 = _parsear_una_fecha(fallback_archivo)
    if p2 > p1 and (y1 == 0 or y2 == y1):
        return f2, y2
    if p1 == 0 and p2 > 0:
        return f2, y2
    return f1, y1


def clave_orden_cronologico(entrada: dict) -> tuple:
    """Orden determinista: capítulo -> más antiguo a más moderno -> sin fecha al final."""
    ck = str(entrada.get("cofradia_key") or "otros").strip().lower()
    f_iso = str(entrada.get("fecha_iso") or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", f_iso):
        f_iso, _ = parsear_fecha_iso(entrada.get("fecha_doc") or "", entrada.get("archivo") or "")
    sin_fecha = 1 if (not f_iso or f_iso >= "9999-01-01") else 0
    return (
        ORDEN_COF_MAP.get(ck, 99),
        sin_fecha,
        f_iso or "9999-12-31",
        limpiar_texto(entrada.get("archivo") or ""),
        limpiar_texto(entrada.get("titulo_pagina") or ""),
        str(entrada.get("id_entrada") or ""),
    )


def clasificar_cofradia(txt: str) -> tuple[str, str]:
    raw = str(txt or "").strip()
    low_key = raw.lower()
    if low_key in NOMBRES_COF_MAP:
        return low_key, NOMBRES_COF_MAP[low_key]

    t = limpiar_texto(re.sub(r"^(🎬 REEL|🧪 REEL TRIAL|🎭 MIXTO|📱 STORY)\s*:\s*", "", raw, flags=re.I))
    if not t:
        return "otros", NOMBRES_COF_MAP["otros"]

    t_limpio_fe = re.sub(
        r"\b(?:dar|buena|mala|de|acto\s+de|publica)\s+fe\b|\bfe\s+(?:publica|notarial|de\s+vida|de\s+erratas|ciega)\b",
        " ", t,
    )
    t_limpio_sal = re.sub(
        r"\b(?:estado\s+de|buena|mala|problemas?\s+de|por|en)\s+salud\b|\bsalud\s+(?:publica|del|de\s+su|del\s+enfermo|quebrantada)\b",
        " ", t,
    )

    reglas_especificas = (
        ("yacente", ("yacente", "soledad", "san juan de dios")),
        ("sepulcro", ("sepulcro", "santo entierro", "entierro")),
        ("servitas", ("servitas", "angustias")),
        ("misericordia", ("misericordia", "san esteban")),
        ("resucitado", ("resucitado", "resurreccion")),
        ("amparo", ("amparo", "san nicolas")),
        ("fe", ("capuchino", "cofradia de la fe", "hermandad de la fe", "santisimo cristo de la fe", "de la fe")),
        ("caridad", ("caridad",)),
        ("esperanza", ("esperanza", "san pedro")),
        ("perdon", ("perdon", "antolin", "malva")),
        ("salud", ("cristo de la salud", "cofradia de la salud", "hermandad de la salud", "santisimo de la salud")),
        ("rescate", ("rescate", "san juan")),
        ("sangre", ("sangre", "colorao", "colorados")),
        ("refugio", ("refugio", "silencio")),
        ("jesus", ("cofradia de jesus", "nuestro padre jesus", "los salzillos", "nazareno", "paso de jesus")),
    )
    for key, pats in reglas_especificas:
        if any(p in t for p in pats):
            return key, NOMBRES_COF_MAP[key]

    if re.search(r"\b(?:jesus|salzillo|salzillos)\b", t):
        return "jesus", NOMBRES_COF_MAP["jesus"]
    if re.search(r"\bfe\b", t_limpio_fe) and ("cofrad" in t or "capuch" in t or "proces" in t or len(t.split()) <= 2):
        return "fe", NOMBRES_COF_MAP["fe"]
    if re.search(r"\bsalud\b", t_limpio_sal) and ("cristo" in t or "cofrad" in t or "paso" in t or "trono" in t or len(t.split()) <= 2):
        return "salud", NOMBRES_COF_MAP["salud"]
    if re.search(r"\bnicolas\b", t):
        return "amparo", NOMBRES_COF_MAP["amparo"]
    return "otros", NOMBRES_COF_MAP["otros"]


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
    f_iso, y, prec = _parsear_una_fecha(fecha_str)
    if prec < 3 or y < 1800 or y > 2099:
        return ""
    try:
        f_doc = date.fromisoformat(f_iso)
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


def _split_keys(env_name: str) -> list[str]:
    return [k.strip() for k in os.environ.get(env_name, "").split(",") if len(k.strip()) > 8]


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
        if not m:
            return None
        cand = re.sub(r",\s*([}\]])", r"\1", m.group())
        cand = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F]", "", cand)
        try:
            d = json.loads(cand)
            return d if isinstance(d, dict) else None
        except Exception:
            return None


def _modelo_gemini_usa_thinking(modelo: str) -> bool:
    ml = str(modelo or "").lower()
    if "lite" in ml:
        return False
    return (
        any(v in ml for v in ("helium", "hydrogen", "3.8", "4-", "3.7", "3.6"))
        or not bool(re.search(r"gemini-\d", ml))
    )


def _descubrir_gemini(rapido: bool = False) -> list[str]:
    if ia_comite is not None and hasattr(ia_comite, "descubrir_modelos_gemini_gratis"):
        try:
            ms = ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=rapido)
            if ms:
                return [m for m in ms if not _GEMINI_EXCLUIR_RE.search(str(m).lower())][:5]
        except Exception:
            pass
    return (
        ["gemini-3.5-flash-lite", "gemini-helium", "gemini-4-hydrogen"]
        if rapido
        else ["gemini-helium", "gemini-4-hydrogen", "gemini-3.5-flash-lite"]
    )


def _descubrir_groq(es_vision: bool) -> list[str]:
    if ia_comite is not None and hasattr(ia_comite, "descubrir_modelos_groq"):
        try:
            ms = ia_comite.descubrir_modelos_groq(es_vision=es_vision)
            if ms:
                return list(ms)[:2]
        except Exception:
            pass
    return ["qwen/qwen3.8-27b"] if es_vision else ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]


def _descubrir_nvidia() -> list[str]:
    if ia_comite is not None and hasattr(ia_comite, "descubrir_modelos_nvidia"):
        try:
            ms = ia_comite.descubrir_modelos_nvidia()
            if ms:
                return list(ms)[:2]
        except Exception:
            pass
    return ["mistralai/mistral-large-2-instruct", "google/gemma-4-31b-it"]


def _descubrir_openrouter(es_vision: bool) -> list[str]:
    if ia_comite is not None and hasattr(ia_comite, "descubrir_modelos_openrouter_gratis"):
        try:
            ms = ia_comite.descubrir_modelos_openrouter_gratis(es_vision=es_vision)
            if ms:
                return list(ms)[:2]
        except Exception:
            pass
    return ["google/gemma-4-31b-it:free", "openrouter/free"]


def _gemini_en_pausa(modelo: str) -> bool:
    return time.time() < _GEM_MODS_PAUSA.get(modelo, 0)


def _pausar_gemini(modelo: str, segs: int = 90) -> None:
    _GEM_MODS_PAUSA[modelo] = time.time() + segs


def llamar_ia_cascada_meta(
    prompt: str,
    img_bytes: bytes = b"",
    img_mime: str = "image/jpeg",
    temperatura: float = 0.05,
    preferir_distinto_de: str = "",
    max_segundos: int = 120,
) -> tuple[dict | None, str]:
    """Cascada de 8 proveedores usando requests puro, gemini-helium y tope de tiempo."""
    t_inicio = time.time()
    es_vis = bool(img_bytes)
    b64 = base64.b64encode(img_bytes).decode("utf-8") if es_vis else ""
    cf_acc = os.environ.get("CF_ACCOUNT_ID", "").strip()
    cf_tokens = [_limpiar_cf_token(t) for t in os.environ.get("CF_API_TOKEN", "").split(",")]
    cf_tokens = [t for t in cf_tokens if len(t) > 8]

    def _sin_tiempo() -> bool:
        return (time.time() - t_inicio) >= max_segundos

    def intentar_gemini(excluir: str) -> tuple[dict | None, str]:
        gem_keys = _split_keys("GEMINI_API_KEY")
        if not gem_keys or _sin_tiempo():
            return None, ""
        try:
            from google import genai
            from google.genai import types
        except Exception:
            return None, ""
        contents = [types.Part.from_bytes(data=img_bytes, mime_type=img_mime), prompt] if es_vis else prompt
        for mod in _descubrir_gemini(rapido=False):
            if _sin_tiempo():
                break
            tag = f"gemini/{mod}"
            if excluir and tag == excluir:
                continue
            if _gemini_en_pausa(mod):
                continue
            fallos_sat = 0
            for k in gem_keys:
                if _sin_tiempo():
                    break
                try:
                    try:
                        cl = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=28_000))
                    except Exception:
                        cl = genai.Client(api_key=k)
                    cfg_kw = {"response_mime_type": "application/json", "temperature": temperatura}
                    usa_think = _modelo_gemini_usa_thinking(mod)
                    if usa_think and hasattr(types, "ThinkingConfig"):
                        cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                    try:
                        resp = cl.models.generate_content(model=mod, contents=contents, config=types.GenerateContentConfig(**cfg_kw))
                    except Exception as e_t:
                        msg_t = str(e_t).lower()
                        if usa_think and ("thinking" in msg_t or "400" in msg_t or "invalid" in msg_t or "unsupported" in msg_t):
                            cfg_kw.pop("thinking_config", None)
                            resp = cl.models.generate_content(model=mod, contents=contents, config=types.GenerateContentConfig(**cfg_kw))
                        else:
                            raise
                    d = _extraer_json(getattr(resp, "text", "") or "")
                    if d:
                        _GEM_MODS_PAUSA.pop(mod, None)
                        return d, tag
                except Exception as e_g:
                    msg = str(e_g).lower()
                    if any(x in msg for x in ("429", "quota", "resource_exhausted", "exceeded your current quota")):
                        fallos_sat += 1
                    elif any(x in msg for x in ("503", "timeout", "504", "unavailable")):
                        fallos_sat += 1
                    elif "404" in msg or "not_found" in msg:
                        _pausar_gemini(mod, 600)
                        break
            if fallos_sat >= max(1, len(gem_keys)):
                _pausar_gemini(mod, 180)
        return None, ""

    def intentar_externos(excluir: str) -> tuple[dict | None, str]:
        if _sin_tiempo():
            return None, ""
        proveedores = [
            ("Groq", "https://api.groq.com/openai/v1/chat/completions", _split_keys("GROQ_API_KEY"), _descubrir_groq(es_vis), True),
            ("SambaNova", "https://api.sambanova.ai/v1/chat/completions", _split_keys("SAMBANOVA_API_KEY"), ["gpt-oss-120b", "Meta-Llama-3.3-70B-Instruct"] if not es_vis else [], False),
            ("Mistral", "https://api.mistral.ai/v1/chat/completions", _split_keys("MISTRAL_API_KEY"), ["mistral-small-latest", "mistral-medium-latest"] if not es_vis else [], True),
            ("NVIDIA", "https://integrate.api.nvidia.com/v1/chat/completions", _split_keys("NVIDIA_API_KEY"), _descubrir_nvidia() if not es_vis else ["google/gemma-4-31b-it"], False),
            ("Cohere", "https://api.cohere.ai/compatibility/v1/chat/completions", _split_keys("COHERE_API_KEY"), ["command-a-03-2025"] if not es_vis else [], False),
            ("Cloudflare", f"https://api.cloudflare.com/client/v4/accounts/{cf_acc}/ai/v1/chat/completions" if cf_acc else "", cf_tokens, ["@cf/openai/gpt-oss-120b", "@cf/meta/llama-3.3-70b-instruct-fp8-fast"] if not es_vis else [], False),
            ("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", _split_keys("OPENROUTER_API_KEY"), _descubrir_openrouter(es_vis), False),
        ]
        ahora = time.time()
        for prov, url, tokens, mods, use_j in proveedores:
            if _sin_tiempo():
                break
            if not url or not tokens or not mods:
                continue
            for tok in tokens:
                if _sin_tiempo():
                    break
                cred_id = f"{prov}:{hashlib.md5(tok.encode()).hexdigest()[:8]}"
                if cred_id in _PROVS_AGOTADOS or ahora < _PROVS_COOLDOWN.get(cred_id, 0):
                    continue
                for mod in mods:
                    if _sin_tiempo():
                        break
                    tag = f"{prov.lower()}/{mod}"
                    if excluir and tag == excluir:
                        continue
                    try:
                        content = (
                            [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:{img_mime};base64,{b64}"}}]
                            if es_vis else prompt
                        )
                        pay = {"model": mod, "temperature": temperatura, "max_tokens": 3000, "messages": [{"role": "user", "content": content}]}
                        if use_j:
                            pay["response_format"] = {"type": "json_object"}
                        if prov == "Groq" and es_vis and "qwen" in mod.lower():
                            pay["reasoning_effort"] = "none"
                        hdrs = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
                        if prov == "OpenRouter":
                            hdrs["X-Title"] = "Las Correlativas Murcianas"
                        r = requests.post(url, headers=hdrs, json=pay, timeout=(8, 28))
                        if r.status_code == 400 and ("response_format" in pay or "reasoning_effort" in pay):
                            pay.pop("response_format", None)
                            pay.pop("reasoning_effort", None)
                            r = requests.post(url, headers=hdrs, json=pay, timeout=(8, 28))
                        if r.status_code == 200:
                            choices = (r.json() or {}).get("choices") or []
                            txt = (choices[0].get("message") or {}).get("content", "") if choices else ""
                            d = _extraer_json(txt)
                            if d:
                                return d, tag
                        elif r.status_code in (401, 402, 403):
                            _PROVS_AGOTADOS.add(cred_id)
                            break
                        elif r.status_code in (429, 500, 502, 503, 504):
                            _PROVS_COOLDOWN[cred_id] = time.time() + 45
                            break
                    except Exception:
                        _PROVS_COOLDOWN[cred_id] = time.time() + 30
        return None, ""

    orden = (intentar_externos, intentar_gemini) if preferir_distinto_de.startswith("gemini/") else (intentar_gemini, intentar_externos)
    for fn in orden:
        d, t = fn(preferir_distinto_de)
        if d:
            return d, t

    if preferir_distinto_de and not _sin_tiempo():
        for fn in orden:
            d, t = fn("")
            if d:
                return d, t
    return None, ""


def llamar_ia_cascada(prompt: str, img_bytes: bytes = b"", img_mime: str = "image/jpeg", temperatura: float = 0.05) -> dict | None:
    d, _ = llamar_ia_cascada_meta(prompt, img_bytes=img_bytes, img_mime=img_mime, temperatura=temperatura)
    return d


# =====================================================================
# BARRERAS DE RIGOR: TÍTULOS, FIRMAS, METADISCURSO, CITAS Y LÉXICO
# =====================================================================
_RE_PROTEGIDAS_FIRMA = re.compile(
    r"\b(cofrad|iglesia|parroqui|plaza|calle|avenida|virgen|cristo|san|santa|santo|"
    r"nuestra\s+senora|hermandad|archicofrad|salzillo|gonzalez\s+moreno|domingo\s+beltran|"
    r"roque\s+lopez|bussy|sanchez\s+lozano|capuz|roses|hernandez\s+navarro|lizarza|dorado|"
    r"orfeon|archiduque|franciscan|capuchin|servita|viernes|lunes|martes|miercoles|jueves|"
    r"sabado|domingo|semana\s+santa|murcia|cartagena|lorca|cieza|linea|la\s+verdad|pagina|"
    r"itinerario|procesion|sepulcro|misericordia|soledad|amargura|angustias|glorieta|"
    r"traperia|plateria|belluga|veronicas|cabildo|ayuntamiento|obispado|catedral|convento)\b",
    re.I,
)

_RE_META_SLOP = re.compile(
    r"\b(sin precisar horarios|sin precisar recorridos|sin invenciones|conserva la voz del cronista|"
    r"cierra la exposicion|mantiene la carga espiritual|se alude a su presencia|tono del cronista|"
    r"tono literario|pulso del cronista|carga emotiva|clima devocional|pone de relieve la importancia|"
    r"refleja el sentir|testimonio de fe de la epoca|el articulo destaca|la cronica recuerda)\b",
    re.I,
)

_RE_ARTICULISTA = re.compile(
    r"\b(el articulista|la articulista|el columnista|la columnista|el firmante|la firmante|"
    r"el periodista|la periodista|firma el articulo|firma la cronica|firmado por|"
    r"el autor del articulo|el autor de la cronica|el autor senala|el autor destaca|"
    r"el cronista senala|el cronista destaca|el redactor del)\b",
    re.I,
)

_RE_LEXICO_FORANEO = (
    (r"\bcabos?\s+de\s+varas?\b", "cabo de andas"),
    (r"\bcapataces\b", "cabos de andas"),
    (r"\bcapataz\b", "cabo de andas"),
    (r"\bcontragu[ií]as?\b", "cabo de andas"),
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


def _truncar_titulo_palabra(titulo: str, max_len: int = 115) -> str:
    """Recorta SOLO por palabra completa (jamás parte palabras como '...San Nic')."""
    s = re.sub(r"\s+", " ", str(titulo or "")).strip(" .,:;")
    if len(s) <= max_len:
        return s
    corte = s[:max_len].rsplit(" ", 1)[0]
    return (corte if len(corte) >= 25 else s[:max_len]).rstrip(" ,.;:")


def _regex_flexible_tildes(s: str) -> str:
    mapa = {"a": "[aá]", "e": "[eé]", "i": "[ií]", "o": "[oó]", "u": "[uúü]", "n": "[nñ]"}
    out = []
    for ch in limpiar_texto(s):
        if ch in mapa:
            out.append(mapa[ch])
        elif ch.isspace():
            out.append(r"\s+")
        else:
            out.append(re.escape(ch))
    return "".join(out)


def limpiar_firma_en_dossier(texto: str) -> tuple[str, list[str]]:
    """Elimina firmas de periodistas (mín. 2 palabras, insensible a tildes) sin tocar artistas ni cargos."""
    t = str(texto or "")
    t_norm = limpiar_texto(t)
    firmas = []

    def es_persona_del_hecho(f_low: str) -> bool:
        f_esc = re.escape(f_low).replace(r"\ ", r"\s+")
        rx = re.compile(
            rf"(?:obra\s+de|talla\s+de|tallad[oa]\s+por|esculpid[oa]\s+por|realizad[oa]\s+por|"
            rf"atribuid[oa]\s+a|escultor|imaginero|pintor|orfebre|bordad[oa]\s+por|imagen\s+de|"
            rf"trono\s+de|paso\s+de|hermano\s+mayor|mayordomo|cabo\s+de\s+andas|presidente|dono|presidio)\s+{f_esc}",
            re.I,
        )
        return bool(rx.search(t_norm))

    def registrar(raw: str, explicita: bool) -> None:
        firma = re.sub(r"\([^)]*\)|[\[\]]", "", str(raw or "")).strip(" .\"«»'")
        f_low = limpiar_texto(firma)
        if not f_low or f_low in ("ninguna", "ninguno", "no", "n/a", "sin firma", "desconocida", "-"):
            return
        if len(firma) < 6 or len(firma.split()) < 2 or _RE_PROTEGIDAS_FIRMA.search(f_low):
            return
        if not explicita and es_persona_del_hecho(f_low):
            return
        if firma not in firmas:
            firmas.append(firma)

    for m in re.finditer(r"^\s*FIRMA_ARTICULISTA_EXCLUIDA:\s*(.+)$", t, flags=re.I | re.M):
        for part in re.split(r"[,;|/]+", m.group(1)):
            registrar(part, True)
    t = re.sub(r"^\s*FIRMA_ARTICULISTA_EXCLUIDA:.*$", "", t, flags=re.I | re.M)

    for mp in re.finditer(r"(?:^|\n|[.!?][ \t]+)(?:fdo\.?|firma(?:do\s+por)?|autor|redactor|articulista|columnista)\s*:?[ \t]*([A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,}(?:[ \t]+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,}){1,2})\.?[ \t]*(?=\n|$)", t, flags=re.I):
        registrar(mp.group(1), True)

    for mc in re.finditer(r"[.!?][ \t]+([A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,}(?:[ \t]+[A-ZÁÉÍÓÚÑ][a-záéíóúñ]{2,}){1,2})\.?[ \t]*(?=\n(?:===|---|$)|$)", t):
        registrar(mc.group(1), False)

    for firma in firmas:
        rx = re.compile(r"[ \t]*(?:(?:fdo\.?|firma(?:do\s+por)?|autor|redactor)\s*:?\s*)?" + _regex_flexible_tildes(firma) + r"\.?", re.I)
        t = rx.sub("", t)

    t = re.sub(r"^\s*[-*]?\s*(?:autor|firma(?:do\s+por)?|redactor|articulista|columnista)\s*:.*$", "", t, flags=re.I | re.M)
    t = re.sub(r"\s+([.,;:])", r"\1", t)
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    return t, firmas


def _sanear_datos_clave(dk, firmas_excl: list[str] | None = None) -> dict:
    if not isinstance(dk, dict):
        return {}
    f_low_set = {limpiar_texto(x) for x in (firmas_excl or []) if x}
    out = {}
    for k in ("personajes", "templos_calles", "escultores_obras", "cifras"):
        raw_lst = dk.get(k)
        if not isinstance(raw_lst, list):
            continue
        vistos = set()
        limpia = []
        for x in raw_lst:
            s = re.sub(r"\s+", " ", str(x or "")).strip(" ,.;:")
            sl = limpiar_texto(s)
            if len(s) < 2 or sl in vistos:
                continue
            if k == "personajes" and sl in f_low_set:
                continue
            vistos.add(sl)
            limpia.append(s[:90])
            if len(limpia) >= 12:
                break
        if limpia:
            out[k] = limpia
    return out


def tiene_meta_slop(texto: str) -> bool:
    return bool(_RE_META_SLOP.search(limpiar_texto(texto)))


def tiene_contexto_articulista(texto: str) -> bool:
    return bool(_RE_ARTICULISTA.search(limpiar_texto(texto)))


def depurar_lexico_murciano(texto: str, fuente_ref: str = "") -> str:
    ref_low = limpiar_texto(fuente_ref)
    partes = re.split(r"(«[^»]+»)", str(texto or ""))
    for i, seg in enumerate(partes):
        if seg.startswith("«") and seg.endswith("»") and ref_low:
            frag = limpiar_texto(seg[1:-1])[:20]
            if len(frag) >= 6 and frag in ref_low:
                continue
        s = seg
        for pat, rep in _RE_LEXICO_FORANEO:
            s = re.sub(pat, rep, s, flags=re.I)
        partes[i] = s
    return "".join(partes).strip()


def auditar_lexico_prohibido(texto: str) -> list[str]:
    """Detecta términos foráneos residuales FUERA de citas literales «...»."""
    sin_citas = re.sub(r"«[^»]*»", " ", str(texto or ""))
    hallados = []
    for pat, _ in _RE_LEXICO_FORANEO:
        for m in re.finditer(pat, sin_citas, flags=re.I):
            tok = m.group(0).lower()
            if tok not in hallados:
                hallados.append(tok)
    return hallados


def _normalizar_para_citas(s: str) -> str:
    t = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", str(s or ""))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", limpiar_texto(t))).strip()


def _es_cita_completa(raw: str) -> bool:
    """Rechaza fragmentos truncados o acéfalos sin sujeto/sentido propio."""
    s = re.sub(r"\s+", " ", str(raw or "")).strip(" «»\"'\n")
    if len(s) < 42 or len(s.split()) < 7:
        return False
    if s[0].islower():
        return False
    if re.match(r"^(?:Y|Pero|Aunque|Porque|Pues|Que|Cuyo|Cuya|Quien|Donde|Cuando|Al\s+que|Del\s+que)\b", s):
        return False
    if re.search(r"(?:\b(?:de|del|y|o|que|en|con|por|para|el|la|los|las|un|una)|[,;:\-])$", s, re.I):
        return False
    return True


def verificar_citas_en_fuente(citas: list, fuente: str) -> list[str]:
    """Valida citas completas con limpieza de comillas anidadas y tolerancia OCR vía RapidFuzz."""
    src = _normalizar_para_citas(fuente)
    if not src:
        return []
    out = []
    vistos = set()
    for c in (citas or []):
        raw = re.sub(r"\s+", " ", str(c or "")).strip()
        raw = re.sub(r"^[«»\"'\s]+|[«»\"'\s]+$", "", raw).strip()
        if raw.count("«") != raw.count("»"):
            raw = raw.replace("«", "'").replace("»", "'")
        if not _es_cita_completa(raw):
            continue
        cn = _normalizar_para_citas(raw)
        if not cn or cn in vistos:
            continue
        if cn in src:
            vistos.add(cn)
            out.append(f"«{raw}»")
            continue
        if rf_fuzz is not None and rf_fuzz.partial_ratio(cn, src) >= 88.0:
            vistos.add(cn)
            out.append(f"«{raw}»")
            continue
        toks = [w for w in cn.split() if len(w) >= 4]
        if len(toks) >= 4 and (sum(1 for w in toks if w in src) / len(toks)) >= 0.85:
            vistos.add(cn)
            out.append(f"«{raw}»")
    return out[:3]


def similitud_bigramas(a: str, b: str) -> float:
    def bg(s: str) -> set[tuple[str, str]]:
        ws = [w for w in re.sub(r"[^a-z0-9\s]", " ", limpiar_texto(s)).split() if len(w) > 1]
        return {(ws[i], ws[i + 1]) for i in range(len(ws) - 1)} if len(ws) >= 2 else set()
    ba, bb = bg(a), bg(b)
    if not ba or not bb:
        return 0.0
    return len(ba & bb) / max(len(ba), len(bb))


def detectar_fuente_paralela(nueva: dict, existentes_cof: list[dict]) -> dict | None:
    """Detecta si otro periódico narra el mismo hecho en ±3 días (RapidFuzz + bigramas)."""
    f_n = str(nueva.get("fecha_iso") or "")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", f_n) or f_n >= "9999-01-01":
        return None
    try:
        d_n = date.fromisoformat(f_n)
    except ValueError:
        return None
    txt_n = f"{nueva.get('titulo_pagina', '')} {nueva.get('texto_libro', '')}"
    txt_n_low = limpiar_texto(txt_n)
    for ex in existentes_cof:
        if ex.get("id_entrada") == nueva.get("id_entrada") or ex.get("estado_editorial") == "DESCARTADA_LIBRO":
            continue
        if limpiar_texto(ex.get("archivo", "")) == limpiar_texto(nueva.get("archivo", "")):
            continue
        f_e = str(ex.get("fecha_iso") or "")
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", f_e) or f_e >= "9999-01-01":
            continue
        try:
            d_e = date.fromisoformat(f_e)
        except ValueError:
            continue
        if abs((d_n - d_e).days) > 3:
            continue
        txt_e = f"{ex.get('titulo_pagina', '')} {ex.get('texto_libro', '')}"
        if rf_fuzz is not None:
            sim = rf_fuzz.token_sort_ratio(txt_n_low, limpiar_texto(txt_e)) / 100.0
            umbral = 0.62
        else:
            sim = similitud_bigramas(txt_n, txt_e)
            umbral = 0.38
        if sim >= umbral:
            return {
                "id_entrada": ex.get("id_entrada"),
                "periodico": ex.get("periodico"),
                "fecha_doc": ex.get("fecha_doc"),
                "archivo": ex.get("archivo"),
                "similitud": round(sim, 2),
            }
    return None


def _texto_ocr_parece_ruidoso(texto: str) -> bool:
    t = str(texto or "").strip()
    if len(t) < 200:
        return True
    raros = len(re.findall(r"[|~^`¤§¦¬_]{1}|[a-z][0-9][a-z]|\b[bcdfghjklmnpqrstvwxyz]{5,}\b", t, re.I))
    return (raros / max(1, len(t.split()))) > 0.06


def filtrar_memoria_humana(memoria_rows: list[dict], cofradia: str, periodico: str = "", tipos: tuple = ()) -> str:
    if not memoria_rows:
        return ""
    c_norm = limpiar_texto(cofradia)
    p_norm = limpiar_texto(periodico)
    puntuadas = []
    for idx, m in enumerate(memoria_rows):
        if tipos and m.get("tipo") not in tipos:
            continue
        sc = idx * 0.01
        mc = m.get("cof_norm", "")
        mp = m.get("per_norm", "")
        if c_norm and mc and (c_norm in mc or mc in c_norm):
            sc += 10
        if p_norm and mp and (p_norm in mp or mp in p_norm):
            sc += 8
        puntuadas.append((sc, f"- [{m.get('tipo')}] {m.get('leccion')}"))
    puntuadas.sort(key=lambda x: x[0], reverse=True)
    top = [txt for _, txt in puntuadas[:7]]
    if not top:
        return ""
    return "CRITERIO APRENDIDO DEL EDITOR HUMANO:\n" + "\n".join(top)


# =====================================================================
# AGENTE 1: ARCHIVERO Y RECORTADOR (DESCARGA SEGURA, EXIF, REALCE LIMPIO)
# =====================================================================
def _limpiar_recorte_texto_editorial(im: Image.Image) -> Image.Image:
    """Realce limpio para recortes de prensa con texto (sin FFT ni artefactos de cuadrícula)."""
    try:
        import cv2
        import numpy as np
        rgb = np.array(im.convert("RGB"))
        lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)
        bg = cv2.GaussianBlur(l_ch, (0, 0), sigmaX=25, sigmaY=25)
        bg_safe = np.maximum(bg, 100)
        l_norm = cv2.divide(l_ch, bg_safe, scale=242)
        l_blend = cv2.addWeighted(l_ch, 0.40, l_norm, 0.60, 0)
        p_lo, p_hi = np.percentile(l_blend, (1.0, 99.0))
        if p_hi > p_lo + 10:
            l_fin = np.clip((l_blend.astype(np.float32) - p_lo) * (250.0 / (p_hi - p_lo)), 0, 255).astype(np.uint8)
        else:
            l_fin = l_blend
        return Image.fromarray(cv2.cvtColor(cv2.merge([l_fin, a_ch, b_ch]), cv2.COLOR_LAB2RGB))
    except Exception:
        return im.convert("RGB")


class AgenteArchiveroRecortador:
    def __init__(self, drive_svc=None, drive_upload_url: str = "", webapp_secret: str = ""):
        self.drive_svc = drive_svc
        self.drive_upload_url = drive_upload_url
        self.webapp_secret = webapp_secret

    @staticmethod
    def _es_binario_valido(content: bytes, content_type: str = "") -> bool:
        if not content or len(content) < 500:
            return False
        ct = (content_type or "").lower()
        if "text/html" in ct:
            return False
        head = content[:64].lstrip().lower()
        if head.startswith((b"<!doctype", b"<html")):
            return False
        return True

    def descargar_original_bytes(self, drive_url_or_id: str) -> bytes:
        fid = extraer_drive_id(drive_url_or_id)
        if not fid:
            return b""
        if self.drive_svc is not None:
            try:
                with io.BytesIO() as fh:
                    dl = MediaIoBaseDownload(fh, self.drive_svc.files().get_media(fileId=fid, supportsAllDrives=True))
                    done = False
                    while not done:
                        _, done = dl.next_chunk()
                    val = fh.getvalue()
                    if self._es_binario_valido(val):
                        return val
            except Exception:
                pass

        urls = (
            f"https://drive.usercontent.google.com/download?id={fid}&export=download&confirm=t",
            f"https://lh3.googleusercontent.com/d/{fid}=s2200",
        )
        for u in urls:
            try:
                r = requests.get(u, timeout=28, headers={"User-Agent": "Mozilla/5.0"})
                if r.status_code == 200 and self._es_binario_valido(r.content, r.headers.get("content-type", "")):
                    return r.content
            except Exception:
                pass

        s = cffi_requests.Session(impersonate="chrome")
        try:
            for u in urls:
                try:
                    r = s.get(u, timeout=28)
                    if r.status_code == 200 and self._es_binario_valido(r.content, r.headers.get("content-type", "")):
                        return r.content
                except Exception:
                    pass
        finally:
            try:
                s.close()
            except Exception:
                pass
        return b""

    def procesar_recorte(
        self,
        raw_bytes: bytes,
        ubicacion: str = "",
        caja_norm: list | None = None,
        citas_obj: list[str] | None = None,
    ) -> tuple[bytes, str]:
        """Devuelve (recorte_jpg_bytes, texto_embebido_pdf_si_habia) preservando fotos y sin artefactos FFT."""
        if not raw_bytes:
            return b"", ""
        pag = 1
        mp = re.search(r"P[aá]g\.?\s*(\d+)", str(ubicacion or ""), re.I)
        if mp:
            pag = max(1, int(mp.group(1)))

        es_pdf = raw_bytes.startswith(b"%PDF-")
        texto_pdf = ""
        es_pdf_digital = False
        im = None
        try:
            if es_pdf:
                doc = pymupdf.open(stream=raw_bytes, filetype="pdf")
                try:
                    idx = max(0, min(len(doc) - 1, pag - 1))
                    texto_pdf = (doc[idx].get_text("text") or "").strip()
                    es_pdf_digital = len(texto_pdf) >= 600 and not _texto_ocr_parece_ruidoso(texto_pdf)
                    pix = doc[idx].get_pixmap(dpi=180, alpha=False)
                    im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                finally:
                    doc.close()
            else:
                with Image.open(io.BytesIO(raw_bytes)) as raw_im:
                    im = ImageOps.exif_transpose(raw_im).convert("RGB")
        except Exception:
            if im is not None:
                im.close()
            return b"", texto_pdf

        try:
            if im.size[0] < 40 or im.size[1] < 40:
                return b"", texto_pdf

            caja = None
            if isinstance(caja_norm, list) and len(caja_norm) == 4:
                try:
                    vals = [float(v) for v in caja_norm]
                    esc = 1000.0 if max(vals) <= 1.0 else 1.0
                    y1, x1, y2, x2 = [max(0, min(1000, int(round(v * esc)))) for v in vals]
                    if y2 < y1:
                        y1, y2 = y2, y1
                    if x2 < x1:
                        x1, x2 = x2, x1
                    # Descarta cajas minúsculas heredadas de Instagram que decapitan la foto o el titular
                    if (y2 - y1) >= 140 and (x2 - x1) >= 160:
                        caja = [y1, x1, y2, x2]
                except Exception:
                    caja = None

            if not caja and (es_pdf or max(im.size) >= 1800) and hl is not None and hasattr(hl, "localizar_cajas_palabras_ocr"):
                try:
                    hits_ocr = hl.localizar_cajas_palabras_ocr(im, citas_obj or [])
                    if hits_ocr:
                        ymin = max(0, min(x["ymin"] for x in hits_ocr) - 60)
                        xmin = max(0, min(x["xmin"] for x in hits_ocr) - 40)
                        ymax = min(1000, max(x["ymax"] for x in hits_ocr) + 95)
                        xmax = min(1000, max(x["xmax"] for x in hits_ocr) + 40)
                        if ymax > ymin + 90 and xmax > xmin + 120:
                            caja = [ymin, xmin, ymax, xmax]
                except Exception:
                    pass

            if caja and caja[2] > caja[0] + 30 and caja[3] > caja[1] + 30:
                w, h = im.size
                y1, x1 = max(0, caja[0] - 12), max(0, caja[1] - 12)
                y2, x2 = min(1000, caja[2] + 12), min(1000, caja[3] + 12)
                px1, py1, px2, py2 = int(x1 * w / 1000), int(y1 * h / 1000), int(x2 * w / 1000), int(y2 * h / 1000)
                if px2 - px1 >= 40 and py2 - py1 >= 40:
                    im_crop = im.crop((px1, py1, px2, py2))
                    im.close()
                    im = im_crop

            if not es_pdf_digital:
                im_clean = _limpiar_recorte_texto_editorial(im)
                if im_clean is not im:
                    im.close()
                    im = im_clean

            im.thumbnail((1700, 1700), Image.Resampling.LANCZOS)
            with io.BytesIO() as buf:
                im.save(buf, format="JPEG", quality=92, optimize=True)
                return buf.getvalue(), texto_pdf
        finally:
            if im is not None:
                try:
                    im.close()
                except Exception:
                    pass

    def eliminar_archivo_drive(self, file_id: str) -> bool:
        fid = extraer_drive_id(file_id)
        if not self.drive_upload_url or not fid:
            return False
        payload = {
            "accion": "eliminar_archivo",
            "fileId": fid,
            **({"secret": self.webapp_secret} if self.webapp_secret else {}),
        }
        try:
            r = requests.post(self.drive_upload_url, json=payload, allow_redirects=True, timeout=30)
            return r.status_code == 200 and '"ok":true' in r.text.replace(" ", "").lower()
        except Exception:
            return False

    def subir_archivo_drive(
        self,
        data_bytes: bytes,
        nombre: str,
        mime: str,
        folder_id: str = "LIBRO_MURCIA",
        reemplazar_file_id: str = "",
    ) -> tuple[str, str]:
        if not self.drive_upload_url or not data_bytes:
            return "", ""
        mb = len(data_bytes) / (1024 * 1024)
        if mb > 34:
            print(f"   ⚠️ AVISO: {nombre} pesa {mb:.1f} MB (cerca del límite POST base64 de Apps Script).")
        payload = {
            "folderId": folder_id or "LIBRO_MURCIA",
            "fileName": nombre,
            "mimeType": mime,
            "fileBase64": base64.b64encode(data_bytes).decode("utf-8"),
            **({"secret": self.webapp_secret} if self.webapp_secret else {}),
        }
        for intento in range(2):
            try:
                r = requests.post(self.drive_upload_url, json=payload, allow_redirects=True, timeout=90)
                if r.status_code in (500, 502, 503, 504) and intento == 0:
                    time.sleep(4)
                    continue
                if r.status_code == 200 and r.text.strip().startswith("{"):
                    try:
                        d = r.json()
                    except ValueError:
                        print(f"   ❌ Respuesta JSON inválida subiendo {nombre}: {r.text[:160]}")
                        return "", ""
                    new_id = str(d.get("id") or "").strip()
                    new_url = str(d.get("url") or "").strip()
                    if new_id and new_url:
                        old_id = extraer_drive_id(reemplazar_file_id)
                        if old_id and old_id != new_id:
                            self.eliminar_archivo_drive(old_id)
                        return new_id, new_url
                    print(f"   ❌ Apps Script respondió error subiendo {nombre}: {d.get('error', r.text[:180])}")
                else:
                    print(f"   ❌ HTTP {r.status_code} subiendo {nombre}: {r.text[:180]}")
                return "", ""
            except Exception as e:
                if intento == 0:
                    time.sleep(4)
                    continue
                print(f"   ❌ Excepción subiendo {nombre}: {e}")
        return "", ""


# =====================================================================
# AGENTE 2: DOCUMENTALISTA DE FOTOGRAFÍAS (RECURSIVO, DEDUP MD5)
# =====================================================================
class AgenteDocumentalistaFotos:
    def __init__(self, drive_svc, archivero: AgenteArchiveroRecortador):
        self.drive_svc = drive_svc
        self.archivero = archivero

    @staticmethod
    def _sugerir_entrada_para_foto(cof_k: str, anio_dec: str, paginas: list[dict]) -> str:
        if not paginas or cof_k == "otros":
            return ""
        _, anio_f, prec = _parsear_una_fecha(anio_dec)
        cands = [p for p in paginas if p.get("cofradia_key") == cof_k and p.get("estado_editorial") != "DESCARTADA_LIBRO"]
        if not cands:
            return ""
        if prec >= 1 and anio_f > 0:
            cands.sort(key=lambda p: abs((int(p.get("anio") or 9999)) - anio_f))
            if abs((int(cands[0].get("anio") or 9999)) - anio_f) <= 12:
                return f"{cands[0]['id_entrada']} ({cands[0].get('anio') or 's/f'})"
        return ""

    def listar_y_clasificar_nuevas(
        self,
        folder_id: str,
        ids_ya_indexados: set,
        md5_ya_indexados: set | None = None,
        paginas_ref: list[dict] | None = None,
        max_vision_nuevas: int = 4,
        max_nuevas_turno: int = 25,
    ) -> list[list]:
        if not self.drive_svc or not folder_id:
            return []
        excl = ("logo", "escudo", "marca", "watermark", "lcm", "cover", "portada", "lamina_")
        vistos_md5 = set(md5_ya_indexados or set())
        nuevas_filas = []
        vis_usadas = 0
        cola_carpetas = [(folder_id, "", 0)]
        carpetas_vistas = {folder_id}

        while cola_carpetas and len(nuevas_filas) < max_nuevas_turno:
            cur_fid, cur_ruta, prof = cola_carpetas.pop(0)
            pt = None
            while len(nuevas_filas) < max_nuevas_turno:
                res = self.drive_svc.files().list(
                    q=f"'{cur_fid}' in parents and trashed = false",
                    pageSize=100,
                    pageToken=pt,
                    fields="nextPageToken, files(id, name, mimeType, description, md5Checksum)",
                    includeItemsFromAllDrives=True,
                    supportsAllDrives=True,
                ).execute()
                for f in res.get("files", []):
                    if len(nuevas_filas) >= max_nuevas_turno:
                        break
                    fid = str(f.get("id") or "").strip()
                    nom = str(f.get("name") or "").strip()
                    nl = nom.lower()
                    mime = str(f.get("mimeType") or "").lower()
                    if not fid:
                        continue
                    if mime == "application/vnd.google-apps.folder":
                        if prof < 3 and fid not in carpetas_vistas:
                            carpetas_vistas.add(fid)
                            ruta_sub = f"{cur_ruta} {nom}".strip()
                            cola_carpetas.append((fid, ruta_sub, prof + 1))
                        continue
                    if fid in ids_ya_indexados or any(p in nl for p in excl):
                        continue
                    if "image" not in mime and not nl.endswith((".jpg", ".jpeg", ".png", ".webp")):
                        continue

                    md5 = str(f.get("md5Checksum") or "").strip()
                    ids_ya_indexados.add(fid)
                    if md5 and md5 in vistos_md5:
                        continue
                    if md5:
                        vistos_md5.add(md5)

                    url_dr = f"https://drive.google.com/file/d/{fid}/view"
                    desc = str(f.get("description") or "").strip()
                    txt_meta = f"{cur_ruta} {nom} {desc}"
                    cof_k, _ = clasificar_cofradia(txt_meta)
                    m_anio = re.search(r"\b(18\d{2}|19\d{2}|20[0-2]\d)\b", txt_meta)
                    anio_dec = m_anio.group(1) if m_anio else ""
                    paso_img = ""
                    fuente_atr = f"Drive/{cur_ruta}" if cur_ruta else "Nombre/Metadatos Drive"
                    estado_val = "PENDIENTE_VALIDAR"
                    notas = ""

                    if cof_k != "otros" and anio_dec:
                        notas = "Atribución preliminar por nombre/carpeta; pendiente de validar en panel."
                    elif vis_usadas < max_vision_nuevas:
                        raw_b = self.archivero.descargar_original_bytes(fid)
                        if raw_b:
                            try:
                                with Image.open(io.BytesIO(raw_b)) as raw_im:
                                    im = ImageOps.exif_transpose(raw_im).convert("RGB")
                                try:
                                    if im.size[0] < 120 or im.size[1] < 120:
                                        continue
                                    im.thumbnail((640, 640), Image.Resampling.LANCZOS)
                                    with io.BytesIO() as buf:
                                        im.save(buf, format="JPEG", quality=80)
                                        jpg_b = buf.getvalue()
                                finally:
                                    im.close()
                                prompt_f = (
                                    "Eres documentalista fotográfico de la Semana Santa de Murcia capital.\n"
                                    f"Archivo: {nom} | Carpeta: {cur_ruta or '-'}\n"
                                    "Analiza esta foto histórica. Si NO puedes identificar con alta seguridad la cofradía o el paso, "
                                    "pon confianza='DUDOSA' y cofradia_texto='otros' (PROHIBIDO adivinar).\n"
                                    'SOLO JSON: {"cofradia_texto":"...","paso_o_imagen":"...","anio_o_decada":"ej: años 50 o Indeterminado","confianza":"ALTA|DUDOSA","observacion":"..."}'
                                )
                                d_vis = llamar_ia_cascada(prompt_f, img_bytes=jpg_b, temperatura=0.0)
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

                    sug = self._sugerir_entrada_para_foto(cof_k, anio_dec, paginas_ref or [])
                    nuevas_filas.append([
                        f"FOT_{fid[:12]}", fid, nom, url_dr, cof_k,
                        paso_img, anio_dec, fuente_atr, estado_val, "", notas, md5, sug,
                    ])
                pt = res.get("nextPageToken")
                if not pt:
                    break
        return nuevas_filas


# =====================================================================
# AGENTE 3: CRONISTA DE CAPÍTULO (PROSA RICA, FOCO EXCLUSIVO, TÍTULOS LIMPIOS)
# =====================================================================
class AgenteCronistaLibro:
    def redactar_pagina(
        self,
        doc: dict,
        texto_fuente: str,
        img_bytes: bytes = b"",
        memoria_humana: str = "",
    ) -> dict:
        lit_ctx = contexto_liturgico(doc.get("fecha", ""))
        foco_exclusivo = str(doc.get("foco_exclusivo") or "").strip()
        fuente_limpia, firmas_excl = limpiar_firma_en_dossier(texto_fuente)
        img_envio = img_bytes if (img_bytes and (_texto_ocr_parece_ruidoso(fuente_limpia) or foco_exclusivo)) else b""

        prompt = "\n".join(filter(None, [
            "Eres el Historiador y Cronista Principal del 'Libro de la Historia de la Semana Santa de Murcia'.",
            f"Redacta UNA crónica histórica de libro para el capítulo '{doc['cofradia_nombre']}' (Fecha documento: {doc['fecha']}).",
            f"FOCO EXCLUSIVO OBLIGATORIO: extrae y redacta ÚNICAMENTE lo relativo a '{foco_exclusivo}'. Ignora noticias vecinas, otros municipios y otras cofradías de la misma plana." if foco_exclusivo else "",
            lit_ctx,
            LEXICO_MURCIANO_POSITIVO,
            memoria_humana,
            "",
            "REGLAS INQUEBRANTABLES DE FUENTE CERRADA:",
            "1. CERO INVENCIÓN: todo dato, fecha, hora, nombre, cargo, templo, calle, escultor, prenda, cifra y cita « » debe figurar literalmente en la FUENTE (si hay imagen adjunta, la imagen manda sobre el OCR).",
            "2. RIQUEZA DOCUMENTAL Y EXTENSIÓN DE LIBRO: redacta en 2 o 3 párrafos fluidos y sobrios (260–390 palabras siempre que la fuente tenga datos suficientes, sin relleno ni repeticiones). Extrae TODOS los detalles concretos del documento: nombres completos, cargos, acuerdos, calles, horarios, imagineros, precios y anécdotas.",
            "3. PROHIBIDO mencionar dentro del cuerpo el nombre del periódico, número de página, columna o firma del periodista (la referencia archivística va en el pie editorial aparte).",
            "4. PROHIBIDO comentar el 'tono del cronista' o añadir contexto histórico externo no escrito.",
            "5. CITAS LITERALES COMPLETAS: incluye de 1 a 3 oraciones completas copiadas LITERALMENTE de la fuente. CADA cita debe empezar con mayúscula y tener sujeto y sentido pleno por sí sola (mínimo 10 palabras; PROHIBIDO cortar frases por la mitad).",
            "6. Si el documento pertenece realmente a OTRA cofradía o es dudoso, indícalo en 'cofradia_confirmada'.",
            f"7. FIRMAS EXCLUIDAS (NO las menciones ni las metas en 'personajes'): {', '.join(firmas_excl)}" if firmas_excl else "",
            "",
            "Si se adjunta imagen recortada, úsala para contrastar horas, fechas, nombres propios y cifras directamente sobre el papel impreso." if img_envio else "",
            f"FUENTE DOCUMENTAL:\n{fuente_limpia[:8500]}" if fuente_limpia else "Lee directamente la imagen documental adjunta.",
            "",
            'DEVUELVE SOLO JSON: {"titulo_pagina":"Título completo e impactante (máx 75 car., sin cortar palabras)","cofradia_confirmada":"Nombre exacto","texto_libro":"...","citas_literales":["..."],"datos_clave":{"personajes":[],"templos_calles":[],"escultores_obras":[],"cifras":[]}}',
        ]))

        res, modelo_usado = llamar_ia_cascada_meta(prompt, img_bytes=img_envio, temperatura=0.08)
        if not res or not res.get("texto_libro"):
            resumo = " ".join(filter(None, [doc.get("resumen", ""), doc.get("anecdota", "")])).strip()
            resumo_limp, _ = limpiar_firma_en_dossier(resumo)
            return {
                "titulo_pagina": _truncar_titulo_palabra(f"{doc['cofradia_nombre']} ({doc.get('fecha') or 's/f'})", 115),
                "cofradia_confirmada": doc["cofradia_nombre"],
                "texto_libro": depurar_lexico_murciano(resumo_limp, fuente_limpia),
                "citas_literales": [],
                "datos_clave": {},
                "_modelo_usado": "",
                "_firmas_excluidas": firmas_excl,
            }

        cuerpo, _ = limpiar_firma_en_dossier(str(res.get("texto_libro") or "").strip())
        cuerpo = depurar_lexico_murciano(cuerpo, fuente_limpia)
        tit, _ = limpiar_firma_en_dossier(str(res.get("titulo_pagina") or doc["cofradia_nombre"]).strip())
        tit = _truncar_titulo_palabra(depurar_lexico_murciano(tit, fuente_limpia), 115)
        citas_raw = res.get("citas_literales") or []
        citas_ok = (
            verificar_citas_en_fuente(citas_raw, fuente_limpia)
            if fuente_limpia
            else [f"«{str(c).strip(' «»')}»" for c in citas_raw if _es_cita_completa(c)][:3]
        )
        dk = _sanear_datos_clave(res.get("datos_clave"), firmas_excl)

        return {
            "titulo_pagina": tit,
            "cofradia_confirmada": str(res.get("cofradia_confirmada") or doc["cofradia_nombre"]).strip(),
            "texto_libro": cuerpo,
            "citas_literales": citas_ok,
            "datos_clave": dk,
            "_modelo_usado": modelo_usado,
            "_firmas_excluidas": firmas_excl,
        }


# =====================================================================
# AGENTE 4: JUEZ VERIFICADOR (VISIÓN OBLIGATORIA SOBRE EL PAPEL IMPRESO)
# =====================================================================
class AgenteJuezLibro:
    def auditar_pagina(
        self,
        doc: dict,
        borrador: dict,
        texto_fuente: str,
        img_bytes: bytes = b"",
        memoria_humana: str = "",
    ) -> dict:
        fuente_limpia, _ = limpiar_firma_en_dossier(texto_fuente)
        if len((fuente_limpia or "").strip()) < 80 and not img_bytes:
            return {
                "dictamen": "OBSERVACIONES",
                "cofradia_clara": True,
                "notas": "Transcripción original breve; revisar recorte visualmente antes de aprobar.",
                "titulo_corregido": borrador["titulo_pagina"],
                "texto_corregido": borrador["texto_libro"],
                "citas_corregidas": borrador.get("citas_literales") or [],
            }

        lit_ctx = contexto_liturgico(doc.get("fecha", ""))
        foco_exclusivo = str(doc.get("foco_exclusivo") or "").strip()
        modelo_cron = str(borrador.get("_modelo_usado") or "")
        firmas_excl = borrador.get("_firmas_excluidas") or []
        # SIEMPRE envía la imagen al Juez si existe (evita fallos OCR como 'ocho y cuarto' vs 'nueve menos cuarto')
        img_envio = img_bytes

        borrador_pub = {
            "titulo_pagina": borrador.get("titulo_pagina"),
            "cofradia_confirmada": borrador.get("cofradia_confirmada"),
            "texto_libro": borrador.get("texto_libro"),
            "citas_literales": borrador.get("citas_literales"),
        }

        prompt = "\n".join(filter(None, [
            "Eres el Juez Verificador Supremo del 'Libro de la Historia de la Semana Santa de Murcia' (MODO FUENTE CERRADA).",
            f"Audita esta página del capítulo '{doc['cofradia_nombre']}' frente a la FUENTE ORIGINAL LITERAL.",
            f"FOCO EXCLUSIVO: verifica que el texto se centre ÚNICAMENTE en '{foco_exclusivo}' (sin mezclar noticias vecinas)." if foco_exclusivo else "",
            "0. AUTORIDAD VISUAL: Si se adjunta la imagen del documento, CONTRASTA OBLIGATORIAMENTE en ella TODAS las horas, fechas, cifras y nombres propios. La imagen manda sobre el OCR." if img_envio else "",
            lit_ctx,
            memoria_humana,
            "REGLAS:",
            "1. Si algún nombre, templo, escultor, prenda, fecha, hora o cifra en 'titulo_pagina' o 'texto_libro' NO coincide con la FUENTE ORIGINAL / IMAGEN, corrígelo.",
            "2. Mantén toda la riqueza documental de datos reales del borrador (no lo resumas si es fiel al original).",
            "3. Verifica que NO mencione nombre de periódico, página ni periodista/articulista dentro del texto ni del título.",
            "4. Verifica léxico murciano auténtico ('estante', 'cabo de andas', 'capuz', 'enaguas', 'sená', 'cíngulo', 'trono') y cero anacronismos litúrgicos.",
            "5. En 'citas_corregidas', conserva o extrae SOLO oraciones completas literales con sentido pleno por sí solas (descarta fragmentos truncados).",
            "6. Evalúa 'cofradia_clara': pon false si el documento trata principalmente de otra cofradía o no queda clara la pertenencia.",
            f"7. Firmas de prensa prohibidas: {', '.join(firmas_excl)}" if firmas_excl else "",
            "",
            f"FUENTE ORIGINAL:\n{fuente_limpia[:8500]}",
            f"\nBORRADOR A AUDITAR:\n{json.dumps(borrador_pub, ensure_ascii=False)[:4800]}",
            "",
            'DEVUELVE SOLO JSON: {"dictamen":"OK"|"OBSERVACIONES"|"ALERTA","cofradia_clara":true,"notas":"Resumen conciso","titulo_corregido":"...","texto_corregido":"Texto final depurado","citas_corregidas":["..."]}',
        ]))

        res, modelo_juez = llamar_ia_cascada_meta(
            prompt,
            img_bytes=img_envio,
            temperatura=0.0,
            preferir_distinto_de=modelo_cron,
        )
        if not res or not res.get("dictamen"):
            return {
                "dictamen": "OBSERVACIONES",
                "cofradia_clara": True,
                "notas": "Pendiente de validación humana del juez (sin respuesta IA).",
                "titulo_corregido": borrador["titulo_pagina"],
                "texto_corregido": borrador["texto_libro"],
                "citas_corregidas": borrador.get("citas_literales") or [],
            }

        dictamen = str(res.get("dictamen") or "OBSERVACIONES").upper()
        if dictamen not in ("OK", "OBSERVACIONES", "ALERTA"):
            dictamen = "OBSERVACIONES"

        txt_fin, _ = limpiar_firma_en_dossier(str(res.get("texto_corregido") or borrador["texto_libro"]).strip())
        txt_fin = depurar_lexico_murciano(txt_fin, fuente_limpia)
        tit_fin, _ = limpiar_firma_en_dossier(str(res.get("titulo_corregido") or borrador["titulo_pagina"]).strip())
        tit_fin = _truncar_titulo_palabra(depurar_lexico_murciano(tit_fin, fuente_limpia), 115)

        citas_cand = res.get("citas_corregidas") if isinstance(res.get("citas_corregidas"), list) else (borrador.get("citas_literales") or [])
        citas_fin = (
            verificar_citas_en_fuente(citas_cand, fuente_limpia)
            if fuente_limpia
            else [f"«{str(c).strip(' «»')}»" for c in citas_cand if _es_cita_completa(c)][:3]
        )

        cofradia_clara = bool(res.get("cofradia_clara", True))
        notas_txt = str(res.get("notas") or "").strip()

        cof_conf = str(borrador.get("cofradia_confirmada") or "").strip()
        if cof_conf and not foco_exclusivo:
            ck_conf, _ = clasificar_cofradia(cof_conf)
            if ck_conf != "otros" and ck_conf != doc.get("cofradia_key"):
                cofradia_clara = False
                notas_txt += f" [Posible pertenencia real: {NOMBRES_COF_MAP.get(ck_conf, cof_conf)}]"

        alertas_loc = auditar_lexico_prohibido(txt_fin)
        if alertas_loc:
            if dictamen == "OK":
                dictamen = "OBSERVACIONES"
            notas_txt += f" [Léxico revisado: {', '.join(alertas_loc)}]"
        if tiene_meta_slop(txt_fin) or tiene_contexto_articulista(txt_fin):
            if dictamen == "OK":
                dictamen = "OBSERVACIONES"
            notas_txt += " [Posible metadiscurso/articulista]"
        if modelo_juez:
            notas_txt = f"{notas_txt} (Juez: {modelo_juez})".strip()

        return {
            "dictamen": dictamen,
            "cofradia_clara": cofradia_clara,
            "notas": notas_txt[:450],
            "titulo_corregido": tit_fin,
            "texto_corregido": txt_fin,
            "citas_corregidas": citas_fin,
        }


def hash_entrada_hemeroteca(archivo: str, fecha: str, cofradia: str, resumen: str, literal: str) -> str:
    raw = f"{archivo}|{fecha}|{cofradia}|{resumen[:120]}|{len(literal)}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:12]