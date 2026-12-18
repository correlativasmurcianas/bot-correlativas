import base64
import json
import os
import re
from datetime import datetime, timedelta, timezone

import requests
from curl_cffi import requests as cffi_requests
from google import genai
from google.genai import types

import ia_comite

ROOT = os.path.dirname(os.path.abspath(__file__))

LICENCIAS_COMPATIBLES = {
    "mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause", "isc", "mpl-2.0", "unlicense",
}

AREAS_BUSQUEDA_SEMANAL = [
    {
        "area": "OCR histórico, paleografía y enderezado de documentos",
        "queries": [
            "document ocr deskew OR historical layout python language:Python stars:>120",
            "handwritten text recognition OR pdf layout analysis python language:Python stars:>150",
        ],
    },
    {
        "area": "Restauración fotográfica, súper-resolución y 2.5D en CPU",
        "queries": [
            "super resolution onnx cpu python language:Python stars:>120",
            "image restoration denoising opencv OR onnx language:Python stars:>150",
        ],
    },
    {
        "area": "Audio, TTS en español, alineación Whisper y FFmpeg",
        "queries": [
            "text to speech onnx cpu multilingual OR spanish stars:>150",
            "whisper word timestamps alignment OR ffmpeg audio python stars:>150",
        ],
    },
    {
        "area": "Remotion, gráficos documentales y seguridad/testing CI",
        "queries": [
            "remotion template OR documentary video language:TypeScript stars:>100",
            "python ast security OR github actions linter stars:>150",
        ],
    },
]


def _leer_archivo_seguro(rel: str, max_chars: int = 3000) -> str:
    p = os.path.join(ROOT, rel)
    if not os.path.isfile(p):
        return ""
    try:
        with open(p, "r", encoding="utf-8", errors="ignore") as fh:
            return fh.read()[:max_chars]
    except Exception:
        return ""


def _construir_contexto_sistema() -> str:
    req = _leer_archivo_seguro("requirements.txt", 1500)
    pkg = _leer_archivo_seguro(os.path.join("remotion_tv", "package.json"), 1200)
    dkf = _leer_archivo_seguro("Dockerfile", 1800)
    reglas = _leer_archivo_seguro("REGLAS_SISTEMA.md", 1600)
    py_mods = sorted(f for f in os.listdir(ROOT) if f.endswith(".py"))
    return (
        f"MÓDULOS PYTHON DEL REPO: {', '.join(py_mods)}\n\n"
        f"REQUIREMENTS.TXT:\n{req}\n\n"
        f"REMOTION PACKAGE.JSON:\n{pkg}\n\n"
        f"DOCKERFILE (CPU-ONLY DEBIAN 12, SIN GPU):\n{dkf}\n\n"
        f"REGLAS INQUEBRANTABLES:\n{reglas}"
    )


def _gh_headers(token: str) -> dict:
    h = {"Accept": "application/vnd.github+json"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def _extraer_json(txt: str) -> dict | None:
    txt = re.sub(r"<think>[\s\S]*?</think>", "", str(txt or "")).strip()
    txt = re.sub(r"^```json\s*|^```\s*|```\s*$", "", txt, flags=re.I | re.M).strip()
    try:
        d = json.loads(txt)
        return d if isinstance(d, dict) else None
    except Exception:
        m = re.search(r"\{[\s\S]*\}", txt)
        if m:
            try:
                d = json.loads(m.group())
                return d if isinstance(d, dict) else None
            except Exception:
                pass
    return None


def _llamar_ia_json(prompt: str) -> dict | None:
    gem_keys = [k.strip() for k in os.environ.get("GEMINI_API_KEY", "").split(",") if k.strip()]
    for mod in ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False)[:3]:
        for k in gem_keys:
            try:
                client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=28_000))
                cfg_kw = {"response_mime_type": "application/json", "temperature": 0.0}
                if "3.8" in mod or "4-" in mod:
                    cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                resp = client.models.generate_content(
                    model=mod, contents=prompt,
                    config=types.GenerateContentConfig(**cfg_kw),
                )
                d = _extraer_json(resp.text)
                if d:
                    return d
            except Exception:
                pass

    groq_k = os.environ.get("GROQ_API_KEY", "").split(",")[0].strip()
    if groq_k:
        for mod_g in ia_comite.descubrir_modelos_groq(es_vision=False)[:3]:
            try:
                pay = {
                    "model": mod_g, "temperature": 0.0, "max_tokens": 2400,
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": prompt}],
                }
                if "qwen" in mod_g.lower():
                    pay["reasoning_effort"] = "none"
                r = cffi_requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {groq_k}", "Content-Type": "application/json"},
                    json=pay, timeout=25,
                )
                if r.status_code == 200:
                    d = _extraer_json(r.json()["choices"][0]["message"].get("content") or "")
                    if d:
                        return d
            except Exception:
                pass

    or_k = os.environ.get("OPENROUTER_API_KEY", "").split(",")[0].strip()
    if or_k:
        for mod_o in ia_comite.descubrir_modelos_openrouter_gratis(es_vision=False)[:2]:
            try:
                r = cffi_requests.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={"Authorization": f"Bearer {or_k}", "Content-Type": "application/json"},
                    json={"model": mod_o, "temperature": 0.0, "max_tokens": 2400, "messages": [{"role": "user", "content": prompt}]},
                    timeout=25,
                )
                if r.status_code == 200:
                    d = _extraer_json(r.json()["choices"][0]["message"].get("content") or "")
                    if d:
                        return d
            except Exception:
                pass
    return None


def _descargar_readme_repo(full_name: str, token: str) -> str:
    try:
        r = requests.get(
            f"https://api.github.com/repos/{full_name}/readme",
            headers=_gh_headers(token), timeout=10,
        )
        if r.status_code == 200:
            data = r.json()
            b64 = str(data.get("content") or "").replace("\n", "")
            if b64:
                raw = base64.b64decode(b64).decode("utf-8", errors="ignore")
                limpio = re.sub(r"!\[[^\]]*\]\([^)]+\)|<img[^>]*>", "", raw)
                return re.sub(r"\s+\n", "\n", limpio).strip()[:3200]
    except Exception:
        pass
    return ""


def sondear_repos_github_y_evaluar(github_token: str, repos_ya_evaluados: set[str], ahora_dt: datetime) -> dict:
    """
    Busca repositorios reales en GitHub según el área rotatoria semanal,
    lee su README real y evalúa con criterio estricto si mejoran nuestro ecosistema.
    """
    idx_area = ahora_dt.isocalendar()[1] % len(AREAS_BUSQUEDA_SEMANAL)
    bloque = AREAS_BUSQUEDA_SEMANAL[idx_area]
    limite_fecha = (ahora_dt - timedelta(days=730)).replace(tzinfo=timezone.utc)

    candidatos = []
    vistos = set(repos_ya_evaluados)
    headers = _gh_headers(github_token)

    for q in bloque["queries"]:
        try:
            r = requests.get(
                "https://api.github.com/search/repositories",
                params={"q": q, "sort": "stars", "order": "desc", "per_page": 6},
                headers=headers, timeout=12,
            )
            if r.status_code != 200:
                continue
            for item in (r.json().get("items") or []):
                full_name = str(item.get("full_name") or "").strip()
                html_url = str(item.get("html_url") or "").strip()
                lic_key = str(((item.get("license") or {}).get("key")) or "").lower()
                if not full_name or not html_url:
                    continue
                if full_name.lower() in vistos or html_url.lower() in vistos:
                    continue
                if item.get("archived") or item.get("disabled"):
                    continue
                if lic_key not in LICENCIAS_COMPATIBLES:
                    continue
                if int(item.get("stargazers_count") or 0) < 100:
                    continue
                try:
                    dt_push = datetime.strptime(item["pushed_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                    if dt_push < limite_fecha:
                        continue
                except Exception:
                    pass

                vistos.add(full_name.lower())
                readme_txt = _descargar_readme_repo(full_name, github_token)
                candidatos.append({
                    "full_name": full_name,
                    "url": html_url,
                    "stars": int(item.get("stargazers_count") or 0),
                    "licencia": lic_key,
                    "pushed_at": str(item.get("pushed_at") or "")[:10],
                    "descripcion": str(item.get("description") or "")[:240],
                    "readme_extracto": readme_txt or "(sin README legible)",
                })
                if len(candidatos) >= 4:
                    break
        except Exception:
            pass
        if len(candidatos) >= 4:
            break

    if not candidatos:
        return {
            "area": bloque["area"],
            "resumen": f"Área '{bloque['area']}': sin candidatos nuevos sin evaluar hoy.",
            "propuestas": [],
            "evaluados": [],
        }

    ctx_sistema = _construir_contexto_sistema()
    prompt = f"""Eres el Director de I+D y Arquitecto de Sistemas de '@lascorrelativasmurcianas'.
Hoy analizas herramientas reales encontradas en GitHub para el área: "{bloque['area']}".

NUESTRO ECOSISTEMA ACTUAL:
{ctx_sistema}

REPOSITORIOS REALES CANDIDATOS ENCONTRADOS EN GITHUB (CON SU README REAL):
{json.dumps(candidatos, ensure_ascii=False)[:9500]}

REGLAS ANTI-HUMO (ESTRICTAS):
1. CERO INVENCIÓN: Evalúa SOLO los repositorios de la lista de arriba usando su `url` exacta.
2. RESTRICCIONES DE INFRAESTRUCTURA: Ejecutamos en GitHub Actions CPU-ONLY (sin tarjeta gráfica NVIDIA/CUDA), Python 3.11 Debian Bookworm, Node 20, coste 0€. Si un repo exige GPU CUDA obligatoria o API de pago, DESCÁRTALO.
3. NO DUPLICAR: Si ya tenemos algo equivalente o mejor (ej. ya usamos PyMuPDF, Tesseract, OpenCV, ONNX, Real-ESRGAN, Depth Anything V2, Remotion, Whisper, Ruff, Actionlint), NO lo propongas salvo ventaja técnica demostrada en el README.
4. Máximo 1 propuesta (solo si aporta una mejora clara y realista). Si ninguno supera claramente lo actual, devuelve `"propuestas": []`.
5. NUNCA propongas subir `torch` > 2.14 en `salzillo.yml` ni tocar defaults de `historias.yml`.

DEVUELVE SOLO JSON:
{{
  "resumen_evaluacion": "Resumen breve de los repos revisados (máx 240 car.)",
  "propuestas": [
    {{
      "tipo": "RADAR_GITHUB",
      "url_repo": "https://github.com/...",
      "titulo": "Máx 75 caracteres (ej: Integrar <repo> en <módulo>)",
      "que_falla": "Limitación actual que resuelve este repo (incluyendo URL, estrellas y licencia)",
      "causa_raiz": "Por qué supera a nuestra herramienta actual según su README",
      "que_hara": "Plan concreto de integración segura en nuestro código/Dockerfile",
      "riesgo": "MEDIO",
      "garantias": "Se prueba en rama lab/* pasando tests_sistema.py antes de fusionar en main",
      "archivos": ["herramientas_lab.py"]
    }}
  ]
}}"""

    res = _llamar_ia_json(prompt) or {}
    urls_reales = {c["url"]: c for c in candidatos}
    archivos_validos_repo = {
        f for f in os.listdir(ROOT)
        if f.endswith(".py") or f in ("Dockerfile", "requirements.txt")
    } | {"remotion_tv/package.json"}

    props_ok = []
    for p in (res.get("propuestas") if isinstance(res.get("propuestas"), list) else [])[:1]:
        if not isinstance(p, dict):
            continue
        u_repo = str(p.get("url_repo") or "").strip()
        if u_repo not in urls_reales:
            continue
        c_meta = urls_reales[u_repo]
        txt_chk = json.dumps(p, ensure_ascii=False).lower()
        if "salzillo" in txt_chk and "torch" in txt_chk:
            continue
        archs = [a for a in (p.get("archivos") or []) if a in archivos_validos_repo]
        if not archs:
            archs = ["herramientas_lab.py"]
        p["tipo"] = "RADAR_GITHUB"
        p["riesgo"] = "MEDIO"
        p["archivos"] = archs
        p["que_falla"] = f"[{c_meta['full_name']} ⭐{c_meta['stars']} · {c_meta['licencia']}] {u_repo} — {p.get('que_falla', '')}"[:650]
        props_ok.append(p)

    return {
        "area": bloque["area"],
        "resumen": str(res.get("resumen_evaluacion") or f"Evaluados {len(candidatos)} repos en {bloque['area']}.").strip()[:260],
        "propuestas": props_ok,
        "evaluados": [c["full_name"] for c in candidatos],
    }