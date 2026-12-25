import ast
import hashlib
import importlib
import io
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import unicodedata

import ia_comite
import notificador
import requests
from curl_cffi import requests as cffi_requests
from google import genai
from google.genai import types
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload
from PIL import Image

try:
    import pymupdf
except Exception:
    pymupdf = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
GITHUB_TOKEN = (
    os.environ.get("GITHUB_PAT")
    or os.environ.get("GH_PAT")
    or os.environ.get("GITHUB_TOKEN")
    or ""
).strip()
GITHUB_REPO = os.environ.get("GITHUB_REPOSITORY", "correlativasmurcianas/bot-correlativas").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()

MODELOS_GEMINI_RESPALDO = ("gemini-helium", "gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.5-flash-lite")

MAX_CHARS_ARCHIVO_OBJ = 90000
UMBRAL_MODO_PARCHES_CHARS = 12000
MAX_PROMPT_CHARS_GROQ = 18000
TIMEOUT_OPENAI_S = 120
TIMEOUT_GROQ_S = 90
TIMEOUT_GEMINI_MS = 120_000

ACCION_LAB = os.environ.get("ACCION_LAB", "crear_pr_mejora").strip()
ID_PROPUESTA = os.environ.get("ID_PROPUESTA", "").strip()
NOTAS_EDITOR = os.environ.get("NOTAS_EDITOR", "").strip()
ID_REEL_BASE = os.environ.get("ID_REEL_BASE", "").strip()
MERGE_SHA = os.environ.get("MERGE_SHA", "").strip()

TAB_PROPUESTAS = "Propuestas_Mejora"
TAB_CONTROL_LEGADO = "Control_Legado"
ROOT = os.path.dirname(os.path.abspath(__file__))
PLUGINS_DIR = "modos_lab_plugins"
CARPETA_SANDBOX = "LAB_SANDBOX_PRUEBAS"

ARCHIVOS_PROHIBIDOS_AUTO = {
    "REGLAS_SISTEMA.md",
    "tests_sistema.py",
    "watchdog_autofix.py",
    "lab_modos.py",
    "Code.gs",
    "Index.html",
    ".github/workflows/historias.yml",
    ".github/workflows/salzillo.yml",
    ".github/workflows/watchdog.yml",
    ".github/workflows/lab_modos.yml",
    ".github/workflows/vigilante_publicador.yml",
}

_PROVS_LAB_AGOTADOS: set[tuple[str, str]] = set()
_GEMINI_LAB_AGOTADOS: set[tuple[str, str]] = set()
_GEMINI_LAB_PERM: set[tuple[str, str]] = set()
_GEMINI_LAB_KEYS_BAD: set[str] = set()
_GEMINI_LAB_COOLDOWN: dict[str, float] = {}

_HTTP = requests.Session()
sheets_svc = None
drive_svc = None


def _get_services():
    global sheets_svc, drive_svc
    if sheets_svc is None or drive_svc is None:
        if not SA_KEY_RAW:
            raise RuntimeError("Falta la variable de entorno GCP_SA_KEY.")
        sa_key_json = json.loads(SA_KEY_RAW)
        creds = service_account.Credentials.from_service_account_info(
            sa_key_json,
            scopes=[
                "https://www.googleapis.com/auth/spreadsheets",
                "https://www.googleapis.com/auth/drive.readonly",
            ],
        )
        sheets_svc = build("sheets", "v4", credentials=creds)
        drive_svc = build("drive", "v3", credentials=creds)
    return sheets_svc, drive_svc


def _log_seguro(msg: object) -> str:
    s = str(msg)
    return s.replace(WEBAPP_SECRET, "***") if WEBAPP_SECRET else s


def _avisar_seguro(titulo: str, cuerpo: str) -> None:
    try:
        notificador.enviar_aviso(titulo, cuerpo)
    except Exception as e:
        print(f"   [Aviso notificador] {str(e)[:120]}")


def _key_hash(tok: str) -> str:
    return hashlib.sha256(tok.encode("utf-8")).hexdigest()[:10]


def _split_keys(env_name: str) -> list[str]:
    return [k.strip() for k in os.environ.get(env_name, "").split(",") if len(k.strip()) > 8]


def _sheets_exec_lab(req):
    for intento in range(3):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 2:
                espera = 4 * (intento + 1)
                print(f"   [Sheets Lab HTTP {e.resp.status}] Reintentando en {espera}s...")
                time.sleep(espera)
                continue
            raise
        except (requests.exceptions.RequestException, TimeoutError, OSError):
            if intento < 2:
                time.sleep(4 * (intento + 1))
                continue
            raise


def _gh_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {GITHUB_TOKEN}", "Accept": "application/vnd.github+json"}


def _run(cmd: list[str], cwd: str = ROOT, check: bool = True) -> tuple[int, str]:
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    out = (p.stdout or "") + "\n" + (p.stderr or "")
    if check and p.returncode != 0:
        raise RuntimeError(f"Comando {' '.join(cmd)} falló:\n{out[-1200:]}")
    return p.returncode, out


def _slug_modo(texto: str) -> str:
    norm = "".join(c for c in unicodedata.normalize("NFD", str(texto or "")) if unicodedata.category(c) != "Mn")
    slug = re.sub(r"[^a-z0-9]+", "_", norm.lower()).strip("_")
    return slug[:36].strip("_") or "modo_lab_custom"


def _sanear_modo_id(raw: str, fallback: str = "MODO_LAB_CUSTOM") -> str:
    norm = "".join(c for c in unicodedata.normalize("NFD", str(raw or fallback)) if unicodedata.category(c) != "Mn")
    mid = re.sub(r"[^A-Z0-9_]", "_", norm.upper()).strip("_")
    mid = re.sub(r"_+", "_", mid)
    if len(mid) < 4:
        mid = f"MODO_{mid}" if mid else fallback
    return mid[:48].strip("_")


def _leer_modo_id_de_plugin(ruta_plugin: str) -> str:
    if not ruta_plugin or not os.path.isfile(ruta_plugin):
        return ""
    try:
        with open(ruta_plugin, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=ruta_plugin)
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if (
                        isinstance(tgt, ast.Name)
                        and tgt.id == "MODO_ID"
                        and isinstance(node.value, ast.Constant)
                        and isinstance(node.value.value, str)
                    ):
                        return node.value.value.strip()
    except Exception:
        pass
    return ""


def _es_modo_legado_activo() -> bool:
    try:
        s_svc, _ = _get_services()
        rows = _sheets_exec_lab(
            s_svc.spreadsheets().values().get(
                spreadsheetId=SHEET_ID, range=f"'{TAB_CONTROL_LEGADO}'!A2:G"
            )
        ).get("values", [])
        if not rows:
            return False
        return str(rows[-1][2] if len(rows[-1]) > 2 else "").strip().upper() == "LEGADO_ACTIVO"
    except Exception:
        return False


def _buscar_fila_propuesta(id_prop: str) -> tuple[int | None, list | None]:
    s_svc, _ = _get_services()
    rows = _sheets_exec_lab(
        s_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!A2:P"
        )
    ).get("values", [])
    for idx, r in enumerate(rows, start=2):
        if r and str(r[0]).strip() == id_prop:
            return idx, r
    return None, None


def _actualizar_propuesta(
    fila: int,
    estado: str,
    pr_num: str | None = None,
    pr_url: str | None = None,
    merge_sha: str | None = None,
    video_url: str | None = None,
) -> None:
    if not fila:
        return
    s_svc, _ = _get_services()
    _sheets_exec_lab(
        s_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_PROPUESTAS}'!L{fila}",
            valueInputOption="RAW",
            body={"values": [[estado]]},
        )
    )
    if pr_num is not None or pr_url is not None:
        _sheets_exec_lab(
            s_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_PROPUESTAS}'!M{fila}:N{fila}",
                valueInputOption="RAW",
                body={"values": [[str(pr_num or ""), str(pr_url or "")]]},
            )
        )
    if merge_sha is not None:
        _sheets_exec_lab(
            s_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_PROPUESTAS}'!O{fila}",
                valueInputOption="RAW",
                body={"values": [[str(merge_sha)]]},
            )
        )
    if video_url is not None:
        _sheets_exec_lab(
            s_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_PROPUESTAS}'!P{fila}",
                valueInputOption="RAW",
                body={"values": [[str(video_url)]]},
            )
        )


def _eliminar_demo_drive(url_o_id: str) -> None:
    val = str(url_o_id or "").strip()
    if not val or not DRIVE_UPLOAD_URL or "http" not in val:
        return
    try:
        pay = {"accion": "eliminar_archivo", "url": val}
        if WEBAPP_SECRET:
            pay["secret"] = WEBAPP_SECRET
        _HTTP.post(DRIVE_UPLOAD_URL, json=pay, allow_redirects=True, timeout=20)
        print(f"   🗑️ Autolimpieza Drive: borrado demo anterior ({val[:60]})")
    except Exception as e:
        print(f"   [Aviso autolimpieza Drive] {_log_seguro(e)[:120]}")


def _extraer_json(txt: str) -> dict | None:
    limpio = re.sub(
        r"^```json\s*|^```\s*|```\s*$",
        "",
        re.sub(r"<think>[\s\S]*?</think>", "", str(txt or "")),
        flags=re.I | re.M,
    ).strip()
    if not limpio:
        return None
    limpio = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F]", "", limpio)
    try:
        d = json.loads(limpio)
        if isinstance(d, dict):
            return d
    except Exception:
        pass
    decoder = json.JSONDecoder()
    for m in re.finditer(r"\{", limpio):
        frag = re.sub(r",\s*([}\]])", r"\1", limpio[m.start():])
        try:
            obj, _ = decoder.raw_decode(frag)
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return None


def _respuesta_ia_valida(d: dict | None) -> bool:
    if not isinstance(d, dict):
        return False
    return (
        (isinstance(d.get("archivos"), dict) and len(d["archivos"]) > 0)
        or (isinstance(d.get("parches"), dict) and len(d["parches"]) > 0)
    )


def _aplicar_parches_texto(original: str, parches: list) -> tuple[bool, str, str]:
    if not isinstance(parches, list) or not parches:
        return False, "", "Lista de parches vacía o inválida."
    nuevo = original
    for idx, p in enumerate(parches, start=1):
        if not isinstance(p, dict):
            return False, "", f"Parche #{idx} no es un objeto."
        buscar = p.get("buscar")
        reemplazar = p.get("reemplazar")
        if not isinstance(buscar, str) or not buscar or not isinstance(reemplazar, str):
            return False, "", f"Parche #{idx} requiere 'buscar' (no vacío) y 'reemplazar' (string)."
        ocurrencias = nuevo.count(buscar)
        if ocurrencias == 0:
            return False, "", f"Parche #{idx} no coincide con el archivo: {buscar[:80]!r}"
        if ocurrencias > 1:
            return False, "", f"Parche #{idx} es ambiguo ({ocurrencias} coincidencias): {buscar[:80]!r}"
        nuevo = nuevo.replace(buscar, reemplazar, 1)
    if nuevo == original:
        return False, "", "Los parches no producen ningún cambio real (buscar == reemplazar)."
    return True, nuevo, "OK"


def _extraer_contenido_openai_seguro(resp) -> str:
    try:
        j = resp.json()
    except Exception:
        return ""
    if not isinstance(j, dict):
        return ""
    choices = j.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return ""
    msg = choices[0].get("message")
    if not isinstance(msg, dict):
        return ""
    content = msg.get("content")
    return content.strip() if isinstance(content, str) else ""


def _llamar_openai_coder(
    prov: str,
    url: str,
    token: str,
    modelos: list[str],
    prompt: str,
    json_mode: bool = False,
    timeout_s: int = TIMEOUT_OPENAI_S,
    max_tokens: int = 8192,
    max_prompt_chars: int = 0,
):
    cred_key = (prov, _key_hash(token))
    if not token or cred_key in _PROVS_LAB_AGOTADOS:
        return None
    if max_prompt_chars > 0 and len(prompt) > max_prompt_chars:
        print(f"   [Salto {prov}] Prompt demasiado largo ({len(prompt)} > {max_prompt_chars} car.)")
        return None

    for mod in modelos:
        try:
            pay: dict = {
                "model": mod,
                "temperature": 0.1,
                "max_tokens": max_tokens,
                "messages": [{"role": "user", "content": prompt}],
            }
            if json_mode:
                pay["response_format"] = {"type": "json_object"}
            if prov == "Groq" and "qwen" in mod.lower():
                pay["reasoning_effort"] = "none"

            hdrs = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
            if prov == "OpenRouter":
                hdrs["X-Title"] = "Las Correlativas Murcianas Lab"

            r = cffi_requests.post(url, headers=hdrs, json=pay, timeout=timeout_s)
            if r.status_code == 400 and (
                "response_format" in pay
                or "reasoning_effort" in pay
                or pay.get("max_tokens", 0) > 8192
            ):
                pay.pop("response_format", None)
                pay.pop("reasoning_effort", None)
                if pay.get("max_tokens", 0) > 8192:
                    pay["max_tokens"] = 8192
                r = cffi_requests.post(url, headers=hdrs, json=pay, timeout=timeout_s)
            if r.status_code == 400 and pay.get("max_tokens", 0) > 4096 and any(
                w in str(getattr(r, "text", "")).lower() for w in ("token", "max_", "limit", "range")
            ):
                pay["max_tokens"] = 4096
                r = cffi_requests.post(url, headers=hdrs, json=pay, timeout=timeout_s)

            if r.status_code == 200:
                txt = _extraer_contenido_openai_seguro(r)
                d = _extraer_json(txt)
                if _respuesta_ia_valida(d):
                    print(f"   ✓ Código generado con {prov} ({mod})")
                    return d
                print(f"   [Aviso {prov} {mod}] Respuesta 200 sin JSON válido ({len(txt)} car.)")
            else:
                r_txt = str(getattr(r, "text", ""))
                print(f"   [Aviso {prov} {mod}] HTTP {r.status_code}: {r_txt[:140]}")
                if r.status_code in (401, 402, 403):
                    _PROVS_LAB_AGOTADOS.add(cred_key)
                    break
                if r.status_code == 413 or (r.status_code == 429 and "request too large" in r_txt.lower()):
                    break
                if r.status_code in (404, 410, 429):
                    continue
        except Exception as e:
            print(f"   [Error {prov} {mod}] {str(e)[:120]}")
    return None


def _intentar_gemini_coder(
    gem_keys: list[str],
    mods_gem: list[str],
    prompt: str,
    ignorar_cooldown: bool = False,
    omitir_lite: bool = False,
    max_output_tokens: int = 8192,
) -> dict | None:
    ahora = time.time()
    for mod in mods_gem:
        ml = mod.lower()
        if omitir_lite and "lite" in ml:
            continue
        if not ignorar_cooldown and ahora < _GEMINI_LAB_COOLDOWN.get(mod, 0):
            continue
        for k in gem_keys:
            kh = _key_hash(k)
            if kh in _GEMINI_LAB_KEYS_BAD or (kh, mod) in _GEMINI_LAB_PERM or (kh, mod) in _GEMINI_LAB_AGOTADOS:
                continue
            try:
                client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=TIMEOUT_GEMINI_MS))
                cfg_kw: dict = {
                    "response_mime_type": "application/json",
                    "temperature": 0.1,
                    "max_output_tokens": max_output_tokens,
                }
                usa_think = "lite" not in ml and any(
                    v in ml for v in ("helium", "hydrogen", "3.6", "3.7", "3.8", "4-")
                )
                if usa_think and hasattr(types, "ThinkingConfig"):
                    cfg_kw["thinking_config"] = types.ThinkingConfig(thinking_level="LOW")
                try:
                    resp = client.models.generate_content(
                        model=mod,
                        contents=prompt,
                        config=types.GenerateContentConfig(**cfg_kw),
                    )
                except Exception as e_in:
                    if "400" in str(e_in) and (
                        "thinking_config" in cfg_kw or cfg_kw.get("max_output_tokens", 0) > 8192
                    ):
                        cfg_kw.pop("thinking_config", None)
                        cfg_kw["max_output_tokens"] = min(cfg_kw.get("max_output_tokens", 8192), 8192)
                        resp = client.models.generate_content(
                            model=mod,
                            contents=prompt,
                            config=types.GenerateContentConfig(**cfg_kw),
                        )
                    else:
                        raise

                raw_txt = getattr(resp, "text", "") or ""
                d = _extraer_json(raw_txt)
                if _respuesta_ia_valida(d):
                    print(f"   ✓ Código generado con Gemini ({mod})")
                    return d

                fin = ""
                cands = getattr(resp, "candidates", None) or []
                if cands:
                    fin = str(getattr(cands[0], "finish_reason", "") or "")
                print(
                    f"   [Aviso Gemini {mod}] Respuesta sin JSON 'archivos'/'parches' válido "
                    f"(len={len(raw_txt)}, finish={fin}, cola={raw_txt[-140:]!r})"
                )
                break
            except Exception as e:
                err = str(e)
                print(f"   [Aviso Gemini {mod} en Lab] {err[:120]}")
                if any(c in err for c in ("401", "402", "403", "API_KEY_INVALID")):
                    _GEMINI_LAB_KEYS_BAD.add(kh)
                    for m_all in mods_gem:
                        _GEMINI_LAB_PERM.add((kh, m_all))
                elif any(c in err for c in ("404", "410", "NOT_FOUND")):
                    _GEMINI_LAB_PERM.add((kh, mod))
                elif any(c in err for c in ("429", "RESOURCE_EXHAUSTED")):
                    _GEMINI_LAB_AGOTADOS.add((kh, mod))
                elif any(
                    c in err
                    for c in (
                        "408", "500", "502", "503", "504",
                        "UNAVAILABLE", "DEADLINE_EXCEEDED", "timed out", "timeout",
                    )
                ):
                    _GEMINI_LAB_COOLDOWN[mod] = time.time() + 180
                    break
    return None


def _llamar_coder_ia(
    prompt: str,
    preferir_externos: bool = False,
    omitir_lite: bool = False,
    max_out: int = 8192,
) -> dict | None:
    gem_keys = _split_keys("GEMINI_API_KEY")
    mods_gem: list[str] = []
    for m in list(ia_comite.descubrir_modelos_gemini_gratis(rapido_primero=False) or []) + list(MODELOS_GEMINI_RESPALDO):
        if m and m not in mods_gem:
            mods_gem.append(m)

    def _probar_externos() -> dict | None:
        groq_keys = _split_keys("GROQ_API_KEY")
        if groq_keys:
            modelos_groq = ia_comite.descubrir_modelos_groq(es_vision=False) or [
                "openai/gpt-oss-120b",
                "qwen/qwen3.8-27b",
                "openai/gpt-oss-20b",
            ]
            for gk in groq_keys:
                d = _llamar_openai_coder(
                    "Groq",
                    "https://api.groq.com/openai/v1/chat/completions",
                    gk,
                    modelos_groq[:4],
                    prompt,
                    json_mode=True,
                    timeout_s=TIMEOUT_GROQ_S,
                    max_tokens=min(max_out, 4096),
                    max_prompt_chars=MAX_PROMPT_CHARS_GROQ,
                )
                if d:
                    return d

        cf_acc = os.environ.get("CF_ACCOUNT_ID", "").strip()
        cf_toks = ia_comite._cf_tokens() if hasattr(ia_comite, "_cf_tokens") else _split_keys("CF_API_TOKEN")
        cascada = [
            ("Z.AI", "https://api.z.ai/api/paas/v4/chat/completions", _split_keys("ZAI_API_KEY"), ["glm-4.7-flash", "glm-4.5-flash"], True, TIMEOUT_OPENAI_S),
            ("SambaNova", "https://api.sambanova.ai/v1/chat/completions", _split_keys("SAMBANOVA_API_KEY"), ["gpt-oss-120b", "Meta-Llama-3.3-70B-Instruct"], True, TIMEOUT_OPENAI_S),
            ("NVIDIA", "https://integrate.api.nvidia.com/v1/chat/completions", _split_keys("NVIDIA_API_KEY"), ia_comite.descubrir_modelos_nvidia(), False, TIMEOUT_OPENAI_S),
            ("Cohere", "https://api.cohere.ai/compatibility/v1/chat/completions", _split_keys("COHERE_API_KEY"), ["command-a-03-2025"], False, TIMEOUT_OPENAI_S),
            ("Cloudflare", f"https://api.cloudflare.com/client/v4/accounts/{cf_acc}/ai/v1/chat/completions" if cf_acc else "", cf_toks, ["@cf/openai/gpt-oss-120b", "@cf/meta/llama-3.3-70b-instruct-fp8-fast"], False, TIMEOUT_OPENAI_S),
            ("OpenRouter", "https://openrouter.ai/api/v1/chat/completions", _split_keys("OPENROUTER_API_KEY"), ia_comite.descubrir_modelos_openrouter_gratis(es_vision=False)[:4], False, TIMEOUT_OPENAI_S),
            ("Mistral", "https://api.mistral.ai/v1/chat/completions", _split_keys("MISTRAL_API_KEY"), ["mistral-small-latest", "mistral-medium-latest"], True, TIMEOUT_OPENAI_S),
        ]
        for prov, url, toks, mods, j_mode, t_s in cascada:
            if not url or not toks or not mods:
                continue
            for tok in toks:
                d = _llamar_openai_coder(prov, url, tok, mods, prompt, json_mode=j_mode, timeout_s=t_s, max_tokens=max_out)
                if d:
                    return d
        return None

    gem_probados = mods_gem[:6]
    if preferir_externos:
        d_ext = _probar_externos()
        if d_ext:
            return d_ext
        if gem_keys:
            d_gem = _intentar_gemini_coder(gem_keys, gem_probados, prompt, omitir_lite=omitir_lite, max_output_tokens=max_out)
            if d_gem:
                return d_gem
    else:
        if gem_keys:
            d_gem = _intentar_gemini_coder(gem_keys, gem_probados, prompt, omitir_lite=omitir_lite, max_output_tokens=max_out)
            if d_gem:
                return d_gem
        d_ext = _probar_externos()
        if d_ext:
            return d_ext

    if gem_keys:
        cands_extra = [
            m for m in MODELOS_GEMINI_RESPALDO
            if m not in gem_probados and not (omitir_lite and "lite" in m.lower())
        ]
        if cands_extra:
            return _intentar_gemini_coder(gem_keys, cands_extra, prompt, ignorar_cooldown=False, omitir_lite=omitir_lite, max_output_tokens=max_out)
    return None


def _auditar_seguridad_ast_lab(rel: str, src: str) -> tuple[bool, str]:
    if not rel.endswith(".py"):
        return True, "OK"
    try:
        tree = ast.parse(src, filename=rel)
    except SyntaxError as se:
        return False, f"SyntaxError en {rel} línea {se.lineno}: {se.msg}"

    es_plugin = rel.startswith(f"{PLUGINS_DIR}/") or rel == "modos_lab.py"
    modulos_prohibidos = {
        "socket",
        "shutil",
        "pathlib",
        "requests",
        "urllib",
        "http",
        "curl_cffi",
        "ctypes",
        "importlib",
        "pickle",
        "subprocess",
        "builtins",
    }
    llamadas_prohibidas = {
        "eval",
        "exec",
        "compile",
        "__import__",
        "system",
        "popen",
        "getenv",
        "getattr",
        "setattr",
        "globals",
        "locals",
        "vars",
        "breakpoint",
    }
    atributos_prohibidos = {
        "environ",
        "getenv",
        "system",
        "popen",
        "execv",
        "execve",
        "execl",
        "spawnl",
        "spawnv",
        "putenv",
        "__subclasses__",
        "__builtins__",
    }

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for al in node.names:
                root_m = al.name.split(".")[0]
                if root_m in modulos_prohibidos and (es_plugin or root_m != "subprocess"):
                    return False, f"Seguridad Lab: import prohibido '{al.name}' en {rel}"
        elif isinstance(node, ast.ImportFrom):
            root_m = (node.module or "").split(".")[0]
            if root_m in modulos_prohibidos and (es_plugin or root_m != "subprocess"):
                return False, f"Seguridad Lab: import from prohibido '{node.module}' en {rel}"
            for al in node.names:
                if al.name == "*" or al.name in atributos_prohibidos or al.name in llamadas_prohibidas:
                    return False, f"Seguridad Lab: import from prohibido '{node.module}.{al.name}' en {rel}"
        elif isinstance(node, ast.Attribute):
            if node.attr in atributos_prohibidos:
                return False, f"Seguridad Lab: atributo prohibido '.{node.attr}' en {rel}"
        elif isinstance(node, ast.Call):
            fn_name = ""
            if isinstance(node.func, ast.Name):
                fn_name = node.func.id
            elif isinstance(node.func, ast.Attribute):
                fn_name = node.func.attr
            if isinstance(node.func, ast.Name) and node.func.id in llamadas_prohibidas:
                return False, f"Seguridad Lab: llamada prohibida '{node.func.id}()' en {rel}"
            if fn_name == "open" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                ruta_op = node.args[0].value.lower()
                if any(s in ruta_op for s in ("/proc/", "/etc/", "/root/", ".env")):
                    return False, f"Seguridad Lab: lectura prohibida '{ruta_op}' en {rel}"
    return True, "OK"


def _validar_codigo_local(rutas_modificadas: list[str], permitir_red_en_sistema: bool = False) -> tuple[bool, str]:
    py_mods = []
    for rel in rutas_modificadas:
        p = os.path.join(ROOT, rel)
        if rel.endswith(".py") and os.path.exists(p):
            py_mods.append(rel)
            try:
                with open(p, "r", encoding="utf-8") as fh:
                    src = fh.read()
                ast.parse(src, filename=rel)
            except SyntaxError as se:
                return False, f"SyntaxError en {rel} línea {se.lineno}: {se.msg}"
            if not permitir_red_en_sistema or rel.startswith(f"{PLUGINS_DIR}/") or rel == "modos_lab.py":
                ok_seg, err_seg = _auditar_seguridad_ast_lab(rel, src)
                if not ok_seg:
                    return False, err_seg

    if py_mods:
        try:
            rc_rf, out_rf = _run(["ruff", "check", *py_mods, "--select", "E9,F63,F7,F82,F823"], check=False)
            if rc_rf == 1:
                return False, f"Ruff detectó fallo (import/nombre no definido):\n{out_rf[-1000:]}"
        except FileNotFoundError:
            pass

    rc, out = _run([sys.executable, "tests_sistema.py"], check=False)
    if rc != 0:
        return False, f"tests_sistema.py falló:\n{out[-1500:]}"

    if any(r.startswith("remotion_tv/") and r.endswith((".ts", ".tsx")) for r in rutas_modificadas):
        rc_ts, out_ts = _run(["npx", "tsc", "--noEmit"], cwd=os.path.join(ROOT, "remotion_tv"), check=False)
        if rc_ts != 0:
            return False, f"TypeScript falló en remotion_tv:\n{out_ts[-1200:]}"

    yml_mods = [r for r in rutas_modificadas if r.endswith((".yml", ".yaml")) and os.path.exists(os.path.join(ROOT, r))]
    if yml_mods:
        try:
            import yaml
            for yr in yml_mods:
                with open(os.path.join(ROOT, yr), "r", encoding="utf-8") as fy:
                    yaml.safe_load(fy)
        except Exception as ey:
            return False, f"YAML inválido en {yml_mods}: {ey}"
        try:
            rc_al, out_al = _run(["actionlint", "-ignore", "SC2086", "-ignore", "SC2012", "-ignore", "SC2034", *yml_mods], check=False)
            if rc_al == 1:
                return False, f"Actionlint falló:\n{out_al[-1000:]}"
        except FileNotFoundError:
            pass

    for jr in [r for r in rutas_modificadas if r.endswith(".json") and os.path.exists(os.path.join(ROOT, r))]:
        try:
            with open(os.path.join(ROOT, jr), "r", encoding="utf-8") as fj:
                json.load(fj)
        except Exception as ej:
            return False, f"JSON inválido en {jr}: {ej}"

    return True, "OK"


def _registrar_plugin_en_modos_lab(plugin_slug: str, modo_id: str, nombre_ui: str, descripcion: str) -> str:
    ruta_ml = os.path.join(ROOT, "modos_lab.py")
    if not os.path.exists(ruta_ml):
        return ""
    with open(ruta_ml, "r", encoding="utf-8") as fh:
        src = fh.read()

    modo_id = _sanear_modo_id(modo_id, fallback=_sanear_modo_id(plugin_slug))

    import_line = f"from {PLUGINS_DIR} import {plugin_slug}"
    if import_line not in src:
        lines_ml = src.splitlines(keepends=True)
        ins_idx = 0
        if lines_ml and lines_ml[0].lstrip().startswith(('"""', "'''")):
            delim = lines_ml[0].lstrip()[:3]
            if lines_ml[0].count(delim) >= 2:
                ins_idx = 1
            else:
                for li in range(1, len(lines_ml)):
                    if delim in lines_ml[li]:
                        ins_idx = li + 1
                        break
        while ins_idx < len(lines_ml) and (
            lines_ml[ins_idx].strip().startswith("from __future__")
            or lines_ml[ins_idx].strip() == ""
            or lines_ml[ins_idx].strip().startswith("#")
        ):
            ins_idx += 1
        lines_ml.insert(ins_idx, import_line + "\n")
        src = "".join(lines_ml)

    nom_s = json.dumps(str(nombre_ui or f"🧪 {modo_id}")[:60], ensure_ascii=False)
    des_s = json.dumps(str(descripcion or "Modo experimental del Laboratorio.")[:220], ensure_ascii=False)
    entrada_dict = (
        f'    "{modo_id}": {{\n'
        f'        "nombre": {nom_s},\n'
        f'        "descripcion": {des_s},\n'
        f'        "plugin": "{plugin_slug}",\n'
        f'    }},\n'
    )
    linea_plugin = f'    "{modo_id}": {plugin_slug}.construir,\n'

    if f'"{modo_id}"' not in src:
        src, n1 = re.subn(r"(MODOS_DISPONIBLES_LAB\s*=\s*\{[ \t]*\r?\n)", lambda m: m.group(1) + entrada_dict, src, count=1)
        src, n2 = re.subn(r"(_PLUGINS_LAB\s*=\s*\{[ \t]*\r?\n)", lambda m: m.group(1) + linea_plugin, src, count=1)
        if n1 == 0 or n2 == 0:
            print(f"   ⚠️ No se pudo inyectar '{modo_id}' en MODOS_DISPONIBLES_LAB/_PLUGINS_LAB (n1={n1}, n2={n2}).")
            return ""
    elif f"{plugin_slug}.construir" not in src:
        src, n2 = re.subn(r"(_PLUGINS_LAB\s*=\s*\{[ \t]*\r?\n)", lambda m: m.group(1) + linea_plugin, src, count=1)
        if n2 == 0:
            return ""

    with open(ruta_ml, "w", encoding="utf-8") as fw:
        fw.write(src)
    return modo_id if f'"{modo_id}"' in src else ""


def _resolver_objetivos_edicion(tipo: str, tit: str, archivos_raw: list[str]) -> tuple[list[str], str]:
    plugins_existentes = []
    p_dir = os.path.join(ROOT, PLUGINS_DIR)
    if os.path.isdir(p_dir):
        plugins_existentes = sorted(
            f"{PLUGINS_DIR}/{fn}"
            for fn in os.listdir(p_dir)
            if fn.endswith(".py") and fn != "__init__.py"
        )

    prohibidos = [a for a in archivos_raw if a in ARCHIVOS_PROHIBIDOS_AUTO]
    if prohibidos:
        return [], f"Archivos protegidos ({', '.join(prohibidos)}): editar manualmente o revisar PR."

    if any(a.startswith("remotion_tv/") for a in archivos_raw):
        objs = [a for a in archivos_raw if os.path.isfile(os.path.join(ROOT, a))]
        if objs:
            return objs, ""

    if "remotion_tv" in archivos_raw and os.path.isfile(os.path.join(ROOT, "remotion_tv", "src", "LabEditorial.tsx")):
        return ["remotion_tv/src/LabEditorial.tsx"], ""

    explicitos_plugin = [a for a in archivos_raw if a.startswith(f"{PLUGINS_DIR}/") and a.endswith(".py")]
    if explicitos_plugin:
        slug_exp = os.path.splitext(os.path.basename(explicitos_plugin[0]))[0]
        return explicitos_plugin[:2], slug_exp

    if tipo == "NUEVO_MODO":
        slug = _slug_modo(tit)
        return [f"{PLUGINS_DIR}/{slug}.py"], slug

    if tipo == "MEJORA_MODO" or "modos_lab.py" in archivos_raw:
        tit_slug = _slug_modo(tit)
        for pl in plugins_existentes:
            base = os.path.splitext(os.path.basename(pl))[0]
            if base in tit_slug or any(tok in base for tok in tit_slug.split("_") if len(tok) >= 4):
                return [pl], base
        if plugins_existentes:
            return [plugins_existentes[0]], os.path.splitext(os.path.basename(plugins_existentes[0]))[0]
        return [f"{PLUGINS_DIR}/hemeroteca_lupa_viva.py"], "hemeroteca_lupa_viva"

    validos = [a for a in archivos_raw if os.path.isfile(os.path.join(ROOT, a)) and a != "modos_lab.py"]
    if not validos:
        return [], f"No hay archivos de código válidos para editar ({', '.join(archivos_raw)})."
    return validos[:2], ""


def _generar_cambios_en_rama(prop_row: list, rama: str, notas: str) -> tuple[bool, str, str, list[str]]:
    tipo = str(prop_row[3] if len(prop_row) > 3 else "NUEVO_MODO").upper()
    tit = str(prop_row[4] if len(prop_row) > 4 else "")
    que_falla = str(prop_row[5] if len(prop_row) > 5 else "")
    que_hara = str(prop_row[7] if len(prop_row) > 7 else "")
    archivos_raw = [
        re.sub(r"^(?:\./)+", "", x.strip().replace("\\", "/"))
        for x in str(prop_row[10] if len(prop_row) > 10 else "modos_lab.py").split(",")
        if x.strip()
    ]

    archivos_obj, plugin_slug_obj = _resolver_objetivos_edicion(tipo, tit, archivos_raw)
    if not archivos_obj:
        return False, plugin_slug_obj or "Sin archivos válidos.", "", []

    archivos_permitidos = set(archivos_obj)
    contexto_archivos: dict[str, str] = {}
    for a in archivos_obj[:2]:
        full_a = os.path.join(ROOT, a)
        if os.path.isfile(full_a):
            with open(full_a, "r", encoding="utf-8") as fh:
                raw_a = fh.read()
            if len(raw_a) > MAX_CHARS_ARCHIVO_OBJ:
                return False, f"Archivo demasiado grande para auto-edición segura ({a}: {len(raw_a)} car.).", "", []
            contexto_archivos[a] = raw_a

    plantilla_ref = ""
    ruta_plantilla = os.path.join(ROOT, PLUGINS_DIR, "hemeroteca_lupa_viva.py")
    if tipo == "NUEVO_MODO" and os.path.isfile(ruta_plantilla):
        with open(ruta_plantilla, "r", encoding="utf-8") as fp:
            plantilla_ref = fp.read()[:12000]

    reglas_txt = ""
    ruta_reglas = os.path.join(ROOT, "REGLAS_SISTEMA.md")
    if os.path.isfile(ruta_reglas):
        with open(ruta_reglas, "r", encoding="utf-8") as fh_r:
            reglas_txt = fh_r.read()[:2500]

    es_modo_video = tipo in ("NUEVO_MODO", "MEJORA_MODO") or bool(plugin_slug_obj)
    usar_parches = (
        len(contexto_archivos) > 0
        and sum(len(v) for v in contexto_archivos.values()) > UMBRAL_MODO_PARCHES_CHARS
    )
    max_out_ia = 8192 if usar_parches else 12000
    ultimo_error = ""
    fallos_sin_respuesta = 0

    for intento_cod in range(3):
        if intento_cod > 0 and ultimo_error and "La IA no devolvió" in ultimo_error:
            if fallos_sin_respuesta >= 1:
                break
            time.sleep(15)

        bloque_notas = f"INSTRUCCIONES / CRÍTICAS A CORREGIR DEL EDITOR O AUDITOR:\n{notas}\n" if notas else ""
        bloque_error = f"ERROR DE COMPILACIÓN/TEST/PARCHE ANTERIOR QUE DEBES CORREGIR:\n{ultimo_error}\n" if ultimo_error else ""
        bloque_plantilla = f"\nPLANTILLA DE PLUGIN DE REFERENCIA ({PLUGINS_DIR}/hemeroteca_lupa_viva.py):\n{plantilla_ref}\n" if plantilla_ref else ""

        reglas_plugin = (
            f"1. Cada modo vive en su propio plugin `{PLUGINS_DIR}/<slug>.py` (NO edites `modos_lab.py`).\n"
            f"2. El plugin DEBE exportar: `MODO_ID`, `MODO_META` y `def construir(...)` con la misma firma de `hemeroteca_lupa_viva.construir(...)`.\n"
            f"3. USA `import herramientas_lab as hl` eligiendo entre los 4 estilos de Remotion ('prensa_macro', 'cronica_3d', 'comparativa_archivo', 'dossier_citas').\n"
            f"4. Adapta siempre el ritmo a la duración real de la locución del sandbox (NO fijes duraciones rígidas de 6s ni años fijos de ejemplo como 1971; usa los datos de la ficha recibida).\n"
            f"5. PROHIBIDO importar `requests`, `sys`, `subprocess`, `importlib`, `socket`, `urllib`, usar `getattr` o leer `os.environ` dentro del plugin."
            if es_modo_video
            else "1. Modifica SOLO lo necesario para arreglar el problema sin eliminar funciones existentes (especialmente `main()`).\n2. Todo código debe compilar limpio, pasar Ruff (E9,F63,F7,F82,F823), Actionlint (si es YAML), ser JSON válido y pasar `tests_sistema.py`."
        )

        if usar_parches:
            esquema_salida = f"""DEVUELVE SOLO JSON con PARCHES EXACTOS (NO devuelvas el archivo entero):
{{
  "modo_lab_id": "NOMBRE_EN_MAYUSCULAS_SI_APLICA",
  "nombre_ui": "🎬 Nombre corto para botón",
  "descripcion": "Descripción breve del modo",
  "resumen_cambio": "Explicación clara de qué se creó o corrigió",
  "parches": {{
    "{archivos_obj[0]}": [
      {{"buscar": "fragmento exacto y único del archivo actual", "reemplazar": "fragmento nuevo"}}
    ]
  }}
}}"""
        else:
            esquema_salida = f"""DEVUELVE SOLO JSON:
{{
  "modo_lab_id": "NOMBRE_EN_MAYUSCULAS_SI_APLICA",
  "nombre_ui": "🎬 Nombre corto para botón",
  "descripcion": "Descripción breve del modo",
  "resumen_cambio": "Explicación clara de qué se creó o corrigió",
  "archivos": {{
    "{archivos_obj[0]}": "contenido completo del archivo..."
  }}
}}"""

        prompt = f"""Eres el Ingeniero Senior Python/FFmpeg/Remotion implementando en una RAMA DE PRUEBAS ({rama}) una propuesta aprobada para pruebas.
REGLAS INQUEBRANTABLES:
{reglas_txt}

PROPUESTA [{tipo}]: {tit}
Qué falla / oportunidad: {que_falla}
Qué debe hacer la solución: {que_hara}
{bloque_notas}{bloque_error}
ARCHIVO(S) OBJETIVO (SOLO puedes devolver estas rutas exactas):
{json.dumps(archivos_obj, ensure_ascii=False)}

CONTENIDO ACTUAL COMPLETO DEL ARCHIVO OBJETIVO:
{json.dumps(contexto_archivos, ensure_ascii=False)}
{bloque_plantilla}
REQUISITOS ESTRICTOS:
{reglas_plugin}

{esquema_salida}"""

        res = _llamar_coder_ia(
            prompt,
            preferir_externos=(intento_cod == 1),
            omitir_lite=(intento_cod >= 1),
            max_out=max_out_ia,
        )
        if not _respuesta_ia_valida(res):
            fallos_sin_respuesta += 1
            ultimo_error = "La IA no devolvió JSON con archivos/parches."
            print(f"   [Intento {intento_cod + 1}/3] {ultimo_error}")
            continue

        rutas_escritas: list[str] = []
        backups: dict[str, str] = {}
        ruta_ml = os.path.join(ROOT, "modos_lab.py")
        backup_ml = ""
        if os.path.exists(ruta_ml):
            with open(ruta_ml, "r", encoding="utf-8") as fml:
                backup_ml = fml.read()

        error_parche = ""
        if isinstance(res.get("parches"), dict) and res["parches"]:
            for rel, lista_parches in res["parches"].items():
                rel_norm = re.sub(r"^(?:\./)+", "", str(rel or "").strip().replace("\\", "/"))
                if (
                    rel_norm not in archivos_permitidos
                    or rel_norm in ARCHIVOS_PROHIBIDOS_AUTO
                    or rel_norm == "modos_lab.py"
                    or ".." in rel_norm
                    or rel_norm.startswith("/")
                ):
                    continue
                if rel_norm not in contexto_archivos:
                    error_parche = f"No hay contenido base para parchear '{rel_norm}'."
                    break
                ok_p, texto_nuevo, msg_p = _aplicar_parches_texto(contexto_archivos[rel_norm], lista_parches)
                if not ok_p:
                    error_parche = f"Error aplicando parche en {rel_norm}: {msg_p}"
                    break
                full_p = os.path.join(ROOT, rel_norm)
                backups[rel_norm] = contexto_archivos[rel_norm]
                with open(full_p, "w", encoding="utf-8") as fw:
                    fw.write(texto_nuevo)
                rutas_escritas.append(rel_norm)

            if error_parche:
                for rel, old_txt in backups.items():
                    with open(os.path.join(ROOT, rel), "w", encoding="utf-8") as fw:
                        fw.write(old_txt)
                if backup_ml:
                    with open(ruta_ml, "w", encoding="utf-8") as fw_ml:
                        fw_ml.write(backup_ml)
                ultimo_error = error_parche
                print(f"   [Parche fallido intento {intento_cod + 1}/3] {error_parche[:300]}")
                continue
        else:
            for rel, cont in res["archivos"].items():
                rel_norm = re.sub(r"^(?:\./)+", "", str(rel or "").strip().replace("\\", "/"))
                if (
                    rel_norm not in archivos_permitidos
                    or rel_norm in ARCHIVOS_PROHIBIDOS_AUTO
                    or rel_norm == "modos_lab.py"
                    or ".." in rel_norm
                    or rel_norm.startswith("/")
                ):
                    continue
                full_p = os.path.join(ROOT, rel_norm)
                if os.path.exists(full_p):
                    with open(full_p, "r", encoding="utf-8") as fh_b:
                        backups[rel_norm] = fh_b.read()
                os.makedirs(os.path.dirname(full_p) or ROOT, exist_ok=True)
                texto_archivo = (
                    json.dumps(cont, indent=2, ensure_ascii=False) + "\n"
                    if isinstance(cont, (dict, list))
                    else str(cont)
                )
                with open(full_p, "w", encoding="utf-8") as fw:
                    fw.write(texto_archivo)
                rutas_escritas.append(rel_norm)

        if not rutas_escritas:
            ultimo_error = "No hubo archivos permitidos dentro del objetivo para modificar."
            print(f"   [Intento {intento_cod + 1}/3] {ultimo_error}")
            continue

        hubo_cambio_real = False
        for rel in rutas_escritas:
            if rel == "modos_lab.py":
                continue
            if rel not in backups:
                hubo_cambio_real = True
                break
            with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh_chk:
                if fh_chk.read() != backups[rel]:
                    hubo_cambio_real = True
                    break
        if not hubo_cambio_real:
            if backup_ml:
                with open(ruta_ml, "w", encoding="utf-8") as fw_ml:
                    fw_ml.write(backup_ml)
            ultimo_error = "La IA devolvió código idéntico al actual (sin cambios reales respecto al archivo base)."
            print(f"   [Sin cambios intento {intento_cod + 1}/3] {ultimo_error}")
            continue

        modo_creado = str(res.get("modo_lab_id") or "").strip().upper()
        if plugin_slug_obj and any(r.startswith(f"{PLUGINS_DIR}/") for r in rutas_escritas):
            ruta_pl_real = next(r for r in rutas_escritas if r.startswith(f"{PLUGINS_DIR}/"))
            slug_real = os.path.splitext(os.path.basename(ruta_pl_real))[0]
            modo_ast = _leer_modo_id_de_plugin(os.path.join(ROOT, ruta_pl_real))
            modo_candidato = modo_ast or modo_creado or slug_real.upper()
            modo_reg = _registrar_plugin_en_modos_lab(
                slug_real,
                modo_candidato,
                str(res.get("nombre_ui") or tit[:48]),
                str(res.get("descripcion") or que_hara[:180]),
            )
            if modo_reg:
                modo_creado = modo_reg
                rutas_escritas.append("modos_lab.py")
                print(f"   ✓ Plugin registrado en modos_lab.py: {modo_reg} -> {slug_real}.py")
            else:
                modo_creado = _sanear_modo_id(modo_candidato)
        elif modo_creado:
            modo_creado = _sanear_modo_id(modo_creado)

        ok, err_val = _validar_codigo_local(rutas_escritas, permitir_red_en_sistema=not es_modo_video)
        if ok:
            return True, str(res.get("resumen_cambio") or tit), modo_creado, sorted(set(rutas_escritas))

        ultimo_error = err_val
        print(f"   [Validación fallida intento {intento_cod + 1}/3] {err_val[:350]}")
        for rel, old_txt in backups.items():
            with open(os.path.join(ROOT, rel), "w", encoding="utf-8") as fw:
                fw.write(old_txt)
        for rel in rutas_escritas:
            if rel not in backups and rel != "modos_lab.py" and os.path.exists(os.path.join(ROOT, rel)):
                os.remove(os.path.join(ROOT, rel))
        if backup_ml:
            with open(ruta_ml, "w", encoding="utf-8") as fw_ml:
                fw_ml.write(backup_ml)

    return False, ultimo_error or "No se pudo generar una solución válida tras 3 intentos.", "", []


def _recargar_modulos_lab():
    importlib.invalidate_caches()
    if "herramientas_lab" in sys.modules:
        importlib.reload(sys.modules["herramientas_lab"])
    for mod_name in sorted(list(sys.modules.keys())):
        if mod_name.startswith(f"{PLUGINS_DIR}."):
            try:
                importlib.reload(sys.modules[mod_name])
            except Exception:
                sys.modules.pop(mod_name, None)
    import modos_lab

    importlib.reload(modos_lab)
    return modos_lab


def _cargar_muestra_sandbox(rm) -> dict | None:
    s_svc, d_svc = _get_services()
    fila_hem = 0
    if ID_REEL_BASE.startswith("HEM_FILA:"):
        try:
            fila_hem = int(ID_REEL_BASE.split(":", 1)[1])
        except Exception:
            fila_hem = 0

    rows_h = _sheets_exec_lab(
        s_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range="'Hemeroteca'!A2:M"
        )
    ).get("values", [])

    candidatos_h = []
    if fila_hem >= 2 and (fila_hem - 2) < len(rows_h):
        candidatos_h.append((fila_hem, rows_h[fila_hem - 2]))
    elif fila_hem >= 2:
        print(f"   [Aviso Sandbox] HEM_FILA:{fila_hem} fuera de rango (filas={len(rows_h) + 1}); eligiendo alternativa.")

    if not ID_REEL_BASE or ID_REEL_BASE.startswith("HEM_FILA:"):
        cands_alt = []
        for idx_r, r in enumerate(rows_h, start=2):
            if idx_r == fila_hem:
                continue
            est = str(r[7] if len(r) > 7 else "").strip().lower()
            durl = str(r[9] if len(r) > 9 else "").strip()
            if est in ("", "sin usar", "no usado", "disponible") and durl:
                try:
                    nota = float(str(r[6] if len(r) > 6 else "0").replace(",", "."))
                except Exception:
                    nota = 0.0
                cands_alt.append((1 if len(r) > 11 and r[11] else 0, nota, idx_r, r))
        if cands_alt:
            cands_alt.sort(key=lambda x: (x[0], x[1]), reverse=True)
            top_cands = [(c[2], c[3]) for c in cands_alt[: min(8, len(cands_alt))]]
            random.shuffle(top_cands)
            candidatos_h.extend(top_cands[:3])

    for num_fila_h, fila_elegida in candidatos_h:
        cofradia = str(fila_elegida[3] if len(fila_elegida) > 3 else "Semana Santa de Murcia").strip()
        periodico = str(fila_elegida[2] if len(fila_elegida) > 2 else "Hemeroteca de Murcia").strip()
        fecha_doc = str(fila_elegida[1] if len(fila_elegida) > 1 else "1940").strip()
        orig_id = rm.extraer_drive_id(fila_elegida[9] if len(fila_elegida) > 9 else "")
        resumen = str(fila_elegida[4] if len(fila_elegida) > 4 else "").strip()
        anecdota = str(fila_elegida[5] if len(fila_elegida) > 5 else "").strip()
        trans = str(fila_elegida[11] if len(fila_elegida) > 11 else "").strip()
        ubic = str(fila_elegida[10] if len(fila_elegida) > 10 else "").strip()
        nom_arch = str(fila_elegida[0] if len(fila_elegida) > 0 and fila_elegida[0] else f"fila {num_fila_h}").strip()
        if not orig_id:
            continue
        jm = {}
        try:
            jm = json.loads(fila_elegida[12] if len(fila_elegida) > 12 else "{}")
        except Exception:
            pass

        b_orig = rm.descargar_drive_por_id(orig_id)
        if not b_orig and d_svc and orig_id:
            try:
                fh = io.BytesIO()
                req = d_svc.files().get_media(fileId=orig_id, supportsAllDrives=True)
                dl = MediaIoBaseDownload(fh, req)
                done = False
                while not done:
                    _, done = dl.next_chunk()
                b_orig = fh.getvalue()
            except Exception:
                pass
        if not b_orig:
            continue

        try:
            pag = 1
            mp = re.search(r"P[aá]g\.?\s*(\d+)", ubic, re.I)
            if mp:
                pag = max(1, int(mp.group(1)))
            if b_orig.startswith(b"%PDF-") and pymupdf is not None:
                doc = pymupdf.open(stream=b_orig, filetype="pdf")
                pix = doc[max(0, min(len(doc) - 1, pag - 1))].get_pixmap(dpi=190, alpha=False)
                orig_img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                doc.close()
            else:
                orig_img = rm.bytes_a_imagen_pil(b_orig).convert("RGB")
        except Exception as e_img:
            print(f"   [Aviso Sandbox fila {num_fila_h}] Imagen no legible: {e_img}")
            continue

        caja = jm.get("caja_recorte_norm") if isinstance(jm, dict) else None
        if isinstance(caja, list) and len(caja) == 4:
            try:
                vals_c = [float(v) for v in caja]
                esc = 1000.0 if max(vals_c) <= 1.0 else 1.0
                y1, x1, y2, x2 = [max(0, min(1000, int(round(v * esc)))) for v in vals_c]
                if y2 > y1 + 30 and x2 > x1 + 30:
                    w_o, h_o = orig_img.size
                    orig_img = orig_img.crop(
                        (int(x1 * w_o / 1000), int(y1 * h_o / 1000), int(x2 * w_o / 1000), int(y2 * h_o / 1000))
                    )
            except (ValueError, TypeError):
                pass

        laminas_txt = [
            {"numero": 1, "titulo": cofradia, "cuerpo": f"{resumen} {anecdota}".strip()[:350]},
            {"numero": 2, "titulo": f"{periodico} ({fecha_doc})", "cuerpo": trans[:350] or resumen[:300]},
        ]
        logo_img = None
        rows_r = _sheets_exec_lab(
            s_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Cola_Reels'!K2:K")
        ).get("values", [])
        for rr in reversed(rows_r):
            if rr and rr[0]:
                logo_img = rm._descargar_pil_seguro(rm.extraer_drive_id(rr[0]))
                if logo_img is not None:
                    break
        loc = rm.generar_guion_locucion(cofradia, periodico, fecha_doc, laminas_txt, resumen)
        return {
            "cofradia": cofradia,
            "periodico": periodico,
            "fecha_doc": fecha_doc,
            "laminas_txt": laminas_txt,
            "lam_imgs": [orig_img],
            "orig_img": orig_img,
            "logo_img": logo_img,
            "escudo_img": None,
            "loc": loc,
            "origen_sandbox": f"Hemeroteca SIN USAR ({nom_arch}, fila {num_fila_h})",
        }

    rows_c = _sheets_exec_lab(
        s_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range="'Cola_Reels'!A2:R")
    ).get("values", [])
    cand = None
    for r in reversed(rows_c):
        if len(r) < 10:
            continue
        if ID_REEL_BASE and str(r[0]).strip() == ID_REEL_BASE:
            cand = r
            break
        if str(r[8] if len(r) > 8 else "").strip().startswith("[") and str(r[1] if len(r) > 1 else "") != "MIXTO":
            cand = r
            break
    if not cand:
        return None
    cofradia = str(cand[2] or "Semana Santa de Murcia")
    periodico = str(cand[3] or "La Verdad")
    fecha_doc = str(cand[4] or "1946")
    laminas_txt = json.loads(cand[7] or "[]")
    file_ids = json.loads(cand[8] or "[]")
    loc = str(cand[17] if len(cand) > 17 else "").strip() or rm.generar_guion_locucion(
        cofradia, periodico, fecha_doc, laminas_txt, cand[6] if len(cand) > 6 else ""
    )
    return {
        "cofradia": cofradia,
        "periodico": periodico,
        "fecha_doc": fecha_doc,
        "laminas_txt": laminas_txt,
        "lam_imgs": [im for fid in file_ids[:4] if (im := rm._descargar_pil_seguro(str(fid))) is not None],
        "orig_img": rm._descargar_pil_seguro(rm.extraer_drive_id(cand[9] if len(cand) > 9 else "")),
        "logo_img": rm._descargar_pil_seguro(rm.extraer_drive_id(cand[10] if len(cand) > 10 else "")),
        "escudo_img": rm._descargar_pil_seguro(rm.extraer_drive_id(cand[11] if len(cand) > 11 else "")),
        "loc": loc,
        "origen_sandbox": f"Cola_Reels ({cand[0]})",
    }


def _renderizar_demo_y_reauditar(modo_objetivo: str, id_prop: str, prop_row: list) -> tuple[str, dict | None]:
    try:
        import reels_maker as rm

        tipo_prop = str(prop_row[3] if len(prop_row) > 3 else "").upper()
        modos_lab = _recargar_modulos_lab()

        if modo_objetivo and modos_lab.soporta_modo(modo_objetivo):
            modo_run = modo_objetivo
        elif tipo_prop == "NUEVO_MODO":
            msg_err = (
                f"El nuevo modo '{modo_objetivo}' no quedó registrado en modos_lab.py "
                f"(disponibles: {list(modos_lab.MODOS_DISPONIBLES_LAB.keys())})."
            )
            print(f"   ⚠️ {msg_err}")
            return "", {"aprobado": False, "nota_1_10": 0, "diagnostico_duro": msg_err}
        else:
            print(f"   [Aviso Sandbox] Modo '{modo_objetivo}' no encontrado; usando respaldo principal.")
            modo_run = next(iter(modos_lab.MODOS_DISPONIBLES_LAB.keys()))

        muestra = _cargar_muestra_sandbox(rm)
        if not muestra:
            return "", None

        print(f"   -> Sandbox renderizando modo [{modo_run}] sobre: {muestra['origen_sandbox']}")
        with tempfile.TemporaryDirectory() as tmp_d:
            p_mp3 = os.path.join(tmp_d, "voz.mp3")
            p_srt = os.path.join(tmp_d, "subs.srt")
            p_ass = os.path.join(tmp_d, "subs.ass")
            dur = rm.generar_audio_y_srt(muestra["loc"], p_mp3, p_srt, p_ass)
            marcha, m_start = rm.obtener_audio_marcha(tmp_d)
            out_mp4 = os.path.join(tmp_d, f"demo_{id_prop}.mp4")

            modos_lab.ejecutar_modo_lab(
                modo_run,
                tmp_d,
                muestra["orig_img"],
                muestra["lam_imgs"],
                muestra["logo_img"],
                muestra["escudo_img"],
                muestra["cofradia"],
                muestra["periodico"],
                muestra["fecha_doc"],
                muestra["loc"],
                muestra["laminas_txt"],
                p_mp3,
                p_srt,
                p_ass,
                dur,
                marcha,
                m_start,
                out_mp4,
            )
            with open(out_mp4, "rb") as fm:
                mp4_bytes = fm.read()

            audit_res = None
            try:
                import auditor_creativo as ac

                tit = str(prop_row[4] if len(prop_row) > 4 else "")
                que_hara = str(prop_row[7] if len(prop_row) > 7 else "")
                nota_ctx = (
                    f"\n[CONTEXTO DEL SANDBOX REAL: La demo se renderiza SIEMPRE con la locución completa "
                    f"del artículo elegido (~{dur:.1f}s) sobre la ficha '{muestra['cofradia']}' ({muestra['fecha_doc']}). "
                    f"NO penalices la duración de {dur:.1f}s frente a duraciones teóricas cortas como '6s' ni "
                    f"que el año/titular sea el de la ficha real en vez de un ejemplo de tendencia; "
                    f"evalúa la calidad visual, ritmo, encuadre 9:16, audio y estética real del vídeo.]"
                )
                if NOTAS_EDITOR:
                    nota_ctx += f"\n[NOTAS DEL EDITOR: {NOTAS_EDITOR}]"
                cand_aud = ac.reauditar_video_demo_lab(mp4_bytes, modo_run, muestra["cofradia"], tit, que_hara + nota_ctx)
                if isinstance(cand_aud, dict):
                    audit_res = cand_aud
                    print(
                        f"   [Re-auditoría Demo {modo_run}] aprobado={audit_res.get('aprobado')} | "
                        f"nota={audit_res.get('nota_1_10')}/10 | {audit_res.get('diagnostico_duro', '')[:140]}"
                    )
            except Exception as e_aud:
                print(f"   [Aviso re-auditoría demo] {e_aud}")

            if audit_res is not None and not audit_res.get("aprobado", True):
                return "", audit_res

            old_demo_url = str(prop_row[15] if len(prop_row) > 15 else "").strip()
            if old_demo_url:
                _eliminar_demo_drive(old_demo_url)

            up = rm.subir_video_a_drive(mp4_bytes, CARPETA_SANDBOX, f"DEMO_LAB_{id_prop}_{int(time.time())}.mp4")
            return str(up.get("url") or ""), audit_res
    except Exception as e:
        print(f"   [Aviso render demo Lab] {e}")
        return "", None


def _sync_rama_con_main() -> None:
    rc_m, _ = _run(["git", "merge", "origin/main", "-m", "sync con main"], check=False)
    if rc_m != 0:
        _run(["git", "merge", "--abort"], check=False)
        raise RuntimeError("Conflicto al sincronizar la rama lab con origin/main; abortado para revisión manual.")


def accion_crear_o_probar(fila: int, row: list, solo_demo: bool = False) -> None:
    t_inicio = time.time()
    slug = re.sub(r"[^a-zA-Z0-9_-]", "-", ID_PROPUESTA.lower())
    rama = f"lab/{slug}"
    pr_num_actual = str(row[12] if len(row) > 12 else "").strip()
    pr_url_actual = str(row[13] if len(row) > 13 else "").strip()
    tipo = str(row[3] if len(row) > 3 else "").upper()
    es_modo_video = tipo in ("NUEVO_MODO", "MEJORA_MODO")

    notas_act = NOTAS_EDITOR
    if not notas_act:
        prev_p = str(row[15] if len(row) > 15 else "").strip()
        if prev_p.startswith(("Error:", "Rechazado re-auditoría")):
            notas_act = f"CORREGIR FALLO ANTERIOR: {prev_p}"

    _actualizar_propuesta(fila, "PROBANDO", video_url="")

    _run(["git", "config", "user.name", "Correlativas Lab Bot"])
    _run(["git", "config", "user.email", "lab@correlativas.local"])
    _run(["git", "fetch", "origin", "--prune"])

    rc_b, _ = _run(["git", "rev-parse", "--verify", f"origin/{rama}"], check=False)
    modo_creado = ""
    resumen = "Re-render de prueba sobre rama existente."
    demo_url = ""
    audit_res = None
    rutas_totales: set[str] = set()

    max_intentos_visuales = 1 if ((solo_demo and rc_b == 0 and not notas_act) or not es_modo_video) else 2
    for intento in range(max_intentos_visuales):
        if (time.time() - t_inicio) > 840:
            raise RuntimeError("Tiempo límite de seguridad alcanzado antes de finalizar reintentos.")
        if solo_demo and rc_b == 0 and not notas_act and intento == 0:
            _run(["git", "checkout", "-f", "-B", rama, f"origin/{rama}"])
            _sync_rama_con_main()
        else:
            base_ref = f"origin/{rama}" if (rc_b == 0 and (notas_act or intento > 0)) else "origin/main"
            _run(["git", "checkout", "-f", "-B", rama, base_ref])
            if rc_b == 0:
                _sync_rama_con_main()
            ok, resumen, modo_creado, rutas_iter = _generar_cambios_en_rama(row, rama, notas_act)
            if not ok:
                _actualizar_propuesta(fila, "ERROR_PR", video_url=f"Error: {resumen[:160]}")
                raise RuntimeError(resumen)
            rutas_totales.update(rutas_iter)

        if es_modo_video:
            demo_url, audit_res = _renderizar_demo_y_reauditar(modo_creado, ID_PROPUESTA, row)
            if audit_res is None or audit_res.get("aprobado", True):
                break
            critica = str(audit_res.get("diagnostico_duro") or "El vídeo demo no superó la re-auditoría visual/audio.")
            if intento + 1 >= max_intentos_visuales:
                _actualizar_propuesta(
                    fila,
                    "ERROR_PR",
                    video_url=f"Rechazado re-auditoría ({audit_res.get('nota_1_10', '-')}/10): {critica[:120]}",
                )
                raise RuntimeError(f"Demo no superó la re-auditoría automática: {critica}")
            notas_act = (
                (f"{notas_act}\n" if notas_act else "")
                + f"CORREGIR TRAS RE-AUDITORÍA DEL VÍDEO DEMO ({audit_res.get('nota_1_10', '-')}/10): {critica}"
            )

    # Stagear únicamente las rutas validadas (nunca git add -A ciego)
    if rutas_totales:
        _run(["git", "add", "--", *sorted(rutas_totales)])
    rc_diff, _ = _run(["git", "diff", "--cached", "--quiet"], check=False)
    if rc_diff != 0:
        _run(["git", "commit", "-m", f"lab({ID_PROPUESTA}): {str(row[4] if len(row) > 4 else 'mejora')[:65]}"])
        _run(["git", "push", "-u", "origin", rama, "--force-with-lease"])
    elif rc_b != 0:
        raise RuntimeError("La IA generó el código sin cambios respecto a main (diff vacío); no se creó rama ni PR.")

    bloque_audit_pr = ""
    if audit_res:
        bloque_audit_pr = (
            f"\n- **Re-auditoría Demo MP4:** ✅ Aprobado ({audit_res.get('nota_1_10', '-')}/10 | "
            f"dur={audit_res.get('duracion_s', '-')}s | mov={audit_res.get('mov_global', '-')} | "
            f"vol={audit_res.get('vol_medio_db', '-')}dB)\n"
            f"- **Dictamen Demo:** {audit_res.get('diagnostico_duro', '')[:300]}"
        )

    if not pr_num_actual:
        if not GITHUB_TOKEN:
            raise RuntimeError("Falta GITHUB_PAT/GH_PAT/GITHUB_TOKEN para crear el PR en GitHub.")
        r_pr = _HTTP.post(
            f"https://api.github.com/repos/{GITHUB_REPO}/pulls",
            headers=_gh_headers(),
            json={
                "title": f"[LAB] {row[4] if len(row) > 4 else ID_PROPUESTA}",
                "head": rama,
                "base": "main",
                "body": (
                    f"### Propuesta `{ID_PROPUESTA}`\n\n"
                    f"- **Resumen:** {resumen}\n"
                    f"- **Riesgo:** {row[8] if len(row) > 8 else 'BAJO'}\n"
                    f"- **Garantías:** {row[9] if len(row) > 9 else ''}\n"
                    f"- **Archivos:** {', '.join(sorted(rutas_totales)) or '(sin cambios)'}\n"
                    f"- **Tests (`tests_sistema.py` + `Ruff E9,F63,F7,F82,F823` + AST):** ✅ PASADOS"
                    f"{bloque_audit_pr}"
                ),
            },
            timeout=20,
        )
        if r_pr.status_code in (200, 201):
            d_pr = r_pr.json()
            pr_num_actual = str(d_pr.get("number") or "")
            pr_url_actual = str(d_pr.get("html_url") or "")
        elif r_pr.status_code == 422:
            owner = GITHUB_REPO.split("/")[0]
            r_ex = _HTTP.get(
                f"https://api.github.com/repos/{GITHUB_REPO}/pulls",
                headers=_gh_headers(),
                params={"head": f"{owner}:{rama}", "base": "main", "state": "open"},
                timeout=15,
            )
            prs_abiertos = r_ex.json() if r_ex.status_code == 200 else []
            if prs_abiertos:
                pr_num_actual = str(prs_abiertos[0].get("number") or "")
                pr_url_actual = str(prs_abiertos[0].get("html_url") or "")
            else:
                raise RuntimeError(f"GitHub rechazó crear PR (HTTP 422): {r_pr.text[:250]}")
        else:
            raise RuntimeError(f"Error creando PR en GitHub (HTTP {r_pr.status_code}): {r_pr.text[:250]}")

    if not pr_num_actual:
        raise RuntimeError("No se obtuvo número de PR tras la creación en GitHub.")

    _actualizar_propuesta(fila, "PR_ABIERTO", pr_num=pr_num_actual, pr_url=pr_url_actual, video_url=demo_url or "")
    _avisar_seguro(
        f"✅ PR #{pr_num_actual} listo para aprobar ({ID_PROPUESTA})",
        f"Título: {row[4] if len(row) > 4 else ID_PROPUESTA}\nPR: {pr_url_actual}\nDemo MP4: {demo_url or 'sin demo'}",
    )
    print(f"✓ PR listo (#{pr_num_actual} - {pr_url_actual}) | Demo MP4: {demo_url or 'sin demo'}")


def accion_aprobar_merge(fila: int, row: list, estado_final: str = "APLICADO") -> None:
    pr_num = str(row[12] if len(row) > 12 else "").strip()
    if not pr_num:
        raise RuntimeError("No hay PR_Number en esta fila.")
    r_m = _HTTP.put(
        f"https://api.github.com/repos/{GITHUB_REPO}/pulls/{pr_num}/merge",
        headers=_gh_headers(),
        json={
            "merge_method": "squash",
            "commit_title": f"Aceptado ({estado_final}): {row[4] if len(row) > 4 else ID_PROPUESTA}",
        },
        timeout=25,
    )
    if r_m.status_code not in (200, 201):
        raise RuntimeError(f"Error merge PR #{pr_num} (HTTP {r_m.status_code}): {r_m.text[:250]}")
    sha = str(r_m.json().get("sha") or "")
    slug = re.sub(r"[^a-zA-Z0-9_-]", "-", ID_PROPUESTA.lower())
    try:
        _HTTP.delete(
            f"https://api.github.com/repos/{GITHUB_REPO}/git/refs/heads/lab/{slug}",
            headers=_gh_headers(),
            timeout=15,
        )
    except Exception:
        pass
    _eliminar_demo_drive(row[15] if len(row) > 15 else "")
    _actualizar_propuesta(fila, estado_final, merge_sha=sha, video_url="")
    print(f"✓ PR #{pr_num} fusionado en main (SHA: {sha}, estado: {estado_final}).")


def accion_auto_reparar_seguro(fila: int, row: list) -> None:
    tipo = str(row[3] if len(row) > 3 else "").strip().upper()
    riesgo = str(row[8] if len(row) > 8 else "").strip().upper()
    archs = [a.strip() for a in str(row[10] if len(row) > 10 else "").split(",") if a.strip()]
    if tipo not in ("CORRECCION_BUG", "RADAR_TECH", "RADAR_GITHUB"):
        raise RuntimeError(f"Seguridad: auto_reparar_seguro no admite propuestas '{tipo}'.")
    if riesgo != "BAJO":
        raise RuntimeError(f"Seguridad: auto_reparar_seguro solo admite Riesgo BAJO (recibido: {riesgo}).")
    if not archs or any(a in ARCHIVOS_PROHIBIDOS_AUTO for a in archs):
        raise RuntimeError(f"Seguridad: archivos protegidos en {archs}.")

    accion_crear_o_probar(fila, row, solo_demo=False)
    _, row_act = _buscar_fila_propuesta(ID_PROPUESTA)
    pr_num_act = str(row_act[12] if row_act and len(row_act) > 12 else "").strip()
    if not row_act or str(row_act[11] if len(row_act) > 11 else "") != "PR_ABIERTO" or not pr_num_act:
        raise RuntimeError("El PR no alcanzó estado PR_ABIERTO con número de PR válido tras las validaciones.")
    print(f"✓ PR #{pr_num_act} validado y dejado en PR_ABIERTO para tu revisión con 1 clic.")


def accion_auto_reparar_legado(fila: int, row: list) -> None:
    if not _es_modo_legado_activo():
        raise RuntimeError("Seguridad: auto_reparar_legado rechazado porque Control_Legado NO está en LEGADO_ACTIVO.")
    riesgo = str(row[8] if len(row) > 8 else "").strip().upper()
    if riesgo != "BAJO":
        raise RuntimeError(f"Seguridad: auto_reparar_legado solo admite Riesgo BAJO (recibido: {riesgo}).")

    accion_crear_o_probar(fila, row, solo_demo=False)
    _, row_act = _buscar_fila_propuesta(ID_PROPUESTA)
    pr_num_act = str(row_act[12] if row_act and len(row_act) > 12 else "").strip()
    if not row_act or str(row_act[11] if len(row_act) > 11 else "") != "PR_ABIERTO" or not pr_num_act:
        raise RuntimeError("El PR no alcanzó estado PR_ABIERTO con número de PR válido tras las validaciones.")
    accion_aprobar_merge(fila, row_act, estado_final="APLICADO_AUTO_LEGADO")


def accion_revertir_commit(fila: int, row: list) -> None:
    sha = MERGE_SHA or str(row[14] if len(row) > 14 else "").strip()
    if not sha:
        raise RuntimeError("No hay Merge_SHA para revertir.")
    _run(["git", "config", "user.name", "Correlativas Lab Bot"])
    _run(["git", "config", "user.email", "lab@correlativas.local"])
    _run(["git", "fetch", "origin", "main"])
    _run(["git", "checkout", "-B", "main", "origin/main"])
    rc, _ = _run(["git", "revert", "--no-edit", sha], check=False)
    if rc != 0:
        _run(["git", "revert", "--abort"], check=False)
        _run(["git", "revert", "-m", "1", "--no-edit", sha])
    ok, err = _validar_codigo_local([], permitir_red_en_sistema=True)
    if not ok:
        raise RuntimeError(f"Revert falló tests: {err}")
    _run(["git", "push", "origin", "main"])
    _actualizar_propuesta(fila, "REVERTIDO")
    print(f"✓ Commit {sha} revertido limpiamente de main.")


def accion_descartar_pr(fila: int, row: list) -> None:
    pr_num = str(row[12] if len(row) > 12 else "").strip()
    if pr_num and GITHUB_TOKEN:
        try:
            _HTTP.patch(
                f"https://api.github.com/repos/{GITHUB_REPO}/pulls/{pr_num}",
                headers=_gh_headers(),
                json={"state": "closed"},
                timeout=15,
            )
        except Exception as e:
            print(f"   [Aviso cerrando PR] {str(e)[:100]}")
    slug = re.sub(r"[^a-zA-Z0-9_-]", "-", ID_PROPUESTA.lower())
    try:
        _HTTP.delete(
            f"https://api.github.com/repos/{GITHUB_REPO}/git/refs/heads/lab/{slug}",
            headers=_gh_headers(),
            timeout=15,
        )
    except Exception:
        pass
    _eliminar_demo_drive(row[15] if len(row) > 15 else "")
    _actualizar_propuesta(fila, "DESCARTADO", video_url="")
    print(f"✓ Propuesta {ID_PROPUESTA} descartada y demo eliminada de Drive.")


def accion_reintentar_fallidas(max_por_run: int = 3) -> None:
    global ID_PROPUESTA
    s_svc, _ = _get_services()
    rows = _sheets_exec_lab(
        s_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{TAB_PROPUESTAS}'!A2:P"
        )
    ).get("values", [])

    fallidas = []
    for idx, r in enumerate(rows, start=2):
        if not r or not str(r[0]).strip():
            continue
        est = str(r[11] if len(r) > 11 else "").strip().upper()
        if est == "ERROR_PR":
            if ID_PROPUESTA and str(r[0]).strip() != ID_PROPUESTA:
                continue
            fallidas.append((idx, r))

    if not fallidas:
        print("✓ No hay propuestas en estado ERROR_PR para reintentar.")
        return

    print(f"-> Encontradas {len(fallidas)} propuesta(s) en ERROR_PR. Reintentando hasta {max_por_run}...")
    ok_cnt, err_cnt = 0, 0
    seleccionadas = fallidas[:max_por_run]
    for pos, (fila_f, row_f) in enumerate(seleccionadas):
        pid = str(row_f[0]).strip()
        ID_PROPUESTA = pid
        print(f"\n=== REINTENTO AUTOMÁTICO: {pid} ===")
        try:
            accion_crear_o_probar(fila_f, row_f, solo_demo=False)
            ok_cnt += 1
        except Exception as e_f:
            err_cnt += 1
            print(f"   ❌ Falló reintento de {pid}: {str(e_f)[:200]}")
            _actualizar_propuesta(fila_f, "ERROR_PR", video_url=f"Error: {str(e_f)[:160]}")
            _run(["git", "clean", "-fd", PLUGINS_DIR], check=False)
        if pos + 1 < len(seleccionadas):
            time.sleep(5)

    print(f"\n-> Resumen reintentos: {ok_cnt} OK | {err_cnt} con error.")
    if ok_cnt == 0 and err_cnt > 0:
        raise RuntimeError(f"Ninguna propuesta fallida pudo completarse ({err_cnt} error(es)).")


def main() -> None:
    print(f"=== LAB MODOS: {ACCION_LAB} | {ID_PROPUESTA or '(automático)'} ===")
    if ACCION_LAB == "reintentar_fallidas":
        accion_reintentar_fallidas()
        return
    if not ID_PROPUESTA:
        raise RuntimeError(f"Falta ID_PROPUESTA para la acción '{ACCION_LAB}'.")
    fila, row = _buscar_fila_propuesta(ID_PROPUESTA)
    if not fila:
        raise RuntimeError(f"No se encontró {ID_PROPUESTA} en '{TAB_PROPUESTAS}'.")
    try:
        if ACCION_LAB == "crear_pr_mejora":
            accion_crear_o_probar(fila, row, solo_demo=False)
        elif ACCION_LAB == "probar_video_lab":
            accion_crear_o_probar(fila, row, solo_demo=True)
        elif ACCION_LAB == "aprobar_merge":
            accion_aprobar_merge(fila, row)
        elif ACCION_LAB == "auto_reparar_seguro":
            accion_auto_reparar_seguro(fila, row)
        elif ACCION_LAB == "auto_reparar_legado":
            accion_auto_reparar_legado(fila, row)
        elif ACCION_LAB == "revertir_commit":
            accion_revertir_commit(fila, row)
        elif ACCION_LAB == "descartar_pr":
            accion_descartar_pr(fila, row)
        else:
            raise RuntimeError(f"Acción desconocida: {ACCION_LAB}")
    except Exception as e:
        _actualizar_propuesta(fila, "ERROR_PR", video_url=f"Error: {str(e)[:160]}")
        raise


if __name__ == "__main__":
    main()