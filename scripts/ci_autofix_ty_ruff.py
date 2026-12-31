"""Auto-fixer transaccional fail-closed para ruff + ty + tests_sistema.py (Gemini gratuito).

Garantías anti-regresión:
- Solo edita archivos `.py` existentes fuera de `.github/`, ocultos y de este propio script.
- Aplica primero arreglos deterministas seguros (`sys.stdout.reconfigure`, `Image.frombytes` tupla).
- Después usa Gemini con ediciones quirúrgicas exactas (`search` único) sin `# type: ignore`, `# noqa` ni `Any` nuevos.
- Tras cada archivo verifica: `ast.parse`, `py_compile`, `ruff` global y `ty --python` global.
- Exige mejora estricta (`total` baja y ningún archivo empeora); si no, revierte al instante.
- Al finalizar ejecuta `tests_sistema.py` (si pasaba al inicio); si se rompe, revierte todo el lote.
- Exporta `autofix.patch` (sin punto inicial para compatibilidad con `actions/upload-artifact@v4`).
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

import requests

if isinstance(sys.stdout, io.TextIOWrapper):
    sys.stdout.reconfigure(line_buffering=True)

RUFF_SELECT = "E9,F63,F7,F82,F823"
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_SECRET_RE = re.compile(r"AIza[0-9A-Za-z_\-]{20,}")
_TY_LINE_RE = re.compile(r"^(?:\./)?([^:\n]+\.py):(\d+):(\d+):\s*(error|warning)\[([^\]]+)\]\s*(.+)$")
_RECONF_RE = re.compile(r'^([ \t]*)if\s+hasattr\(sys\.stdout,\s*"reconfigure"\)\s*:', re.MULTILINE)
_FROMBYTES_LIST_RE = re.compile(
    r'(Image\.frombytes\(\s*["\'][^"\']+["\']\s*,\s*)\[\s*([^\[\],]+?)\s*,\s*([^\[\],]+?)\s*\](\s*,)'
)
_MODEL_EXCLUIDOS: tuple[str, ...] = (
    "tts", "image", "imagen", "embedding", "live", "audio", "veo", "aqa",
    "robotics", "computer-use", "whisper", "transcribe", "lyria", "moderation",
)
_MARCADORES_PROHIBIDOS: tuple[str, ...] = (
    "# type: ignore",
    "# ty: ignore",
    "# noqa",
)
_FALLBACK_MODELS: tuple[str, ...] = (
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-2.5-flash",
)
_SYSTEM_PROMPT = """Eres un ingeniero senior especialista en Python 3.11+, Ruff y Astral ty.
Tu misión es reparar los diagnósticos reportados en UN archivo Python usando cambios MÍNIMOS y SEGUROS.

REGLAS ESTRICTAS:
1. PROHIBIDO usar `# type: ignore`, `# ty: ignore`, `# noqa` o añadir `Any` nuevo.
2. PROHIBIDO cambiar la lógica de negocio o eliminar funcionalidad.
3. Devuelve SOLO un objeto JSON con este formato exacto:
   {"edits": [{"search": "fragmento literal exacto del archivo", "replace": "fragmento corregido"}]}
4. Cada `search` debe ser copia LITERAL y ÚNICA en el archivo (incluye 1-2 líneas de contexto si hace falta).
5. Convenciones exactas del repositorio `bot-correlativas`:
   - `hasattr(sys.stdout, "reconfigure")` -> `isinstance(sys.stdout, io.TextIOWrapper)` (añadiendo `import io` si falta).
   - `Image.frombytes("RGB", [pix.width, pix.height], ...)` -> `(pix.width, pix.height)`.
   - `types.GenerateContentConfig(**cfg_kw)` -> argumentos nominales explícitos.
   - BeautifulSoup `a["href"]` / `img["src"]` / `tag.get(...)` -> envolver con `str(...)`; estrechar `h1 = soup.find("h1")`.
   - Parámetros `dict = None` / `set = None` -> `dict | None = None` / `set | None = None`.
   - `dict` invariante (`dict[str, str]` pasado a `dict[str, object]`) -> usar `Mapping[str, object]` (con `from collections.abc import Mapping`) o anotar el dict como `dict[str, object]`.
   - Imports opcionales ausentes (`anti_slop_es`, `duckduckgo_search`, `qrcode`) -> carga dinámica con `importlib.util.find_spec` + `importlib.import_module`.
   - Estrechar siempre `None` (`isinstance(...)`, `or {}`, `or ""`, `if x is None: ...`) antes de operar, indexar o llamar a `len(...)`.
   - `cv2.VideoWriter_fourcc` -> `getattr(cv2, "VideoWriter_fourcc")`.
   - `requests.post(..., json=pay)` cuando `pay: dict[str, object]` -> `data=json.dumps(pay)` + cabecera `"Content-Type": "application/json"`.
   - `google.genai` `contents` -> usar `types.Content(role="user", parts=[...])` con `types.Part.from_text(text=...)`.
   - `gradio_client` `client.predict(**kwargs, api_name=ep)` -> `getattr(client, "predict")(**kwargs, api_name=ep)`.
"""


@dataclass(frozen=True, slots=True)
class Diagnostic:
    tool: str
    path: str
    line: int
    col: int
    severity: str
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class Snapshot:
    ruff_errors: list[Diagnostic]
    ty_errors: list[Diagnostic]

    @property
    def ruff_count(self) -> int:
        return len(self.ruff_errors)

    @property
    def ty_count(self) -> int:
        return len(self.ty_errors)

    @property
    def total(self) -> int:
        return self.ruff_count + self.ty_count

    def counts_for_file(self, rel_path: str) -> tuple[int, int]:
        r = sum(1 for d in self.ruff_errors if d.path == rel_path)
        t = sum(1 for d in self.ty_errors if d.path == rel_path)
        return r, t


class GeminiPool:
    def __init__(self, api_keys: list[str], models: list[str]) -> None:
        self.api_keys = api_keys
        self.models = models
        self._cooldowns: dict[tuple[int, str], float] = {}
        self._last_good: tuple[int, str] | None = None

    def _ordered_pairs(self) -> list[tuple[int, str]]:
        now = time.time()
        pairs: list[tuple[int, str]] = []
        if self._last_good is not None and self._cooldowns.get(self._last_good, 0.0) <= now:
            pairs.append(self._last_good)
        for model in self.models:
            for k_idx in range(len(self.api_keys)):
                pair = (k_idx, model)
                if pair == self._last_good:
                    continue
                if self._cooldowns.get(pair, 0.0) <= now:
                    pairs.append(pair)
        return pairs

    def call_json(self, prompt: str) -> tuple[dict[str, object] | None, str]:
        payload = {
            "system_instruction": {"parts": [{"text": _SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.0,
                "maxOutputTokens": 4096,
                "responseMimeType": "application/json",
            },
        }
        body = json.dumps(payload).encode("utf-8")
        pairs = self._ordered_pairs()
        if not pairs:
            # Si todos entraron en cooldown, espera breve y reintenta el mejor par.
            time.sleep(5.0)
            pairs = [(0, self.models[0])] if self.models else []
        last_err = "sin respuesta"

        for k_idx, model in pairs:
            key = self.api_keys[k_idx]
            url = f"{GEMINI_BASE_URL}/models/{urllib.parse.quote(model, safe='')}:generateContent"
            headers = {
                "x-goog-api-key": key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
            try:
                resp = requests.post(url, data=body, headers=headers, timeout=35)
                if resp.status_code >= 400:
                    err_body = _redact(resp.text[:140]).replace("\n", " ")
                    last_err = f"{model}: HTTP {resp.status_code} {err_body}"
                    print(f"   [skip] {model}: HTTP {resp.status_code}")
                    if resp.status_code == 429:
                        self._cooldowns[(k_idx, model)] = time.time() + 90.0
                    elif resp.status_code in (400, 403, 404):
                        self._cooldowns[(k_idx, model)] = time.time() + 3600.0
                    else:
                        self._cooldowns[(k_idx, model)] = time.time() + 30.0
                    continue
                raw: object = json.loads(resp.text)
                cands = raw.get("candidates") if isinstance(raw, dict) else None
                if not isinstance(cands, list) or not cands or not isinstance(cands[0], dict):
                    last_err = f"{model}: sin candidates"
                    print(f"   [skip] {last_err}")
                    continue
                content = cands[0].get("content")
                parts = content.get("parts") if isinstance(content, dict) else None
                if not isinstance(parts, list) or not parts or not isinstance(parts[0], dict):
                    last_err = f"{model}: sin parts"
                    print(f"   [skip] {last_err}")
                    continue
                parsed = _extract_json_obj(str(parts[0].get("text") or ""))
                if parsed is not None:
                    self._last_good = (k_idx, model)
                    return parsed, model
                last_err = f"{model}: JSON inválido"
                print(f"   [skip] {last_err}")
            except requests.RequestException as exc:
                last_err = f"{model}: {_redact(str(exc))[:110]}"
                print(f"   [skip] {last_err}")
                self._cooldowns[(k_idx, model)] = time.time() + 40.0
                continue
            except Exception as exc:
                last_err = f"{model}: {_redact(str(exc))[:110]}"
                print(f"   [skip] {last_err}")
                self._cooldowns[(k_idx, model)] = time.time() + 90.0
                continue
        return None, last_err


def _bin(name: str) -> str:
    return shutil.which(name) or name


def _api_keys() -> list[str]:
    raw = os.environ.get("GEMINI_API_KEY", "")
    return [k.strip() for k in raw.split(",") if k.strip()]


def _redact(texto: str) -> str:
    out = _SECRET_RE.sub("[REDACTED_KEY]", texto)
    for k in _api_keys():
        if len(k) >= 8:
            out = out.replace(k, "[REDACTED_KEY]")
    return out


def _norm_rel(repo_root: Path, raw_path: str) -> str:
    p = Path(raw_path.strip())
    if p.is_absolute():
        try:
            return p.resolve().relative_to(repo_root.resolve()).as_posix()
        except ValueError:
            return p.as_posix()
    return p.as_posix().lstrip("./")


def _is_editable_py(repo_root: Path, rel_path: str) -> bool:
    if not rel_path.endswith(".py"):
        return False
    parts = Path(rel_path).parts
    if not parts or ".." in parts:
        return False
    if any(part.startswith(".") for part in parts):
        return False
    if parts[0] in ("venv", ".venv", "node_modules", "__pycache__", "remotion_tv"):
        return False
    if rel_path == "scripts/ci_autofix_ty_ruff.py":
        return False
    return (repo_root / rel_path).is_file()


def _resolve_ty_cmd(python_bin: str) -> list[str]:
    if shutil.which("ty") is not None:
        return [_bin("ty"), "check", ".", "--output-format", "concise", "--python", python_bin]
    return [_bin("uvx"), "ty", "check", ".", "--output-format", "concise", "--python", python_bin]


def _run_ruff(repo_root: Path) -> list[Diagnostic]:
    proc = subprocess.run(
        [_bin("ruff"), "check", "--output-format=json", "--select", RUFF_SELECT, "."],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    txt = (proc.stdout or "").strip()
    if not txt or not txt.startswith("["):
        return []
    try:
        raw: object = json.loads(txt)
    except json.JSONDecodeError:
        return []
    if not isinstance(raw, list):
        return []
    out: list[Diagnostic] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        fn = _norm_rel(repo_root, str(item.get("filename") or ""))
        loc = item.get("location")
        line = int(loc.get("row") or 1) if isinstance(loc, dict) else 1
        col = int(loc.get("column") or 1) if isinstance(loc, dict) else 1
        code = str(item.get("code") or "RUFF")
        msg = str(item.get("message") or "").strip()
        if fn:
            out.append(Diagnostic("ruff", fn, line, col, "error", code, msg))
    return out


def _run_ty(repo_root: Path, ty_cmd: list[str]) -> list[Diagnostic]:
    proc = subprocess.run(
        ty_cmd,
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )
    combined = _ANSI_RE.sub("", f"{proc.stdout or ''}\n{proc.stderr or ''}")
    out: list[Diagnostic] = []
    for raw_line in combined.splitlines():
        m = _TY_LINE_RE.match(raw_line.strip())
        if m is None:
            continue
        rel = _norm_rel(repo_root, m.group(1))
        out.append(
            Diagnostic(
                tool="ty",
                path=rel,
                line=int(m.group(2)),
                col=int(m.group(3)),
                severity=m.group(4),
                code=m.group(5),
                message=m.group(6).strip(),
            )
        )
    return out


def _run_tests_reglas(repo_root: Path, python_bin: str) -> tuple[bool, str]:
    test_file = repo_root / "tests_sistema.py"
    if not test_file.is_file():
        return True, "tests_sistema.py no presente"
    proc = subprocess.run(
        [python_bin, str(test_file)],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )
    if proc.returncode == 0:
        return True, "OK"
    cola = _redact(f"{proc.stdout or ''}\n{proc.stderr or ''}")[-300:].strip()
    return False, cola or f"exit={proc.returncode}"


def _take_snapshot(repo_root: Path, ty_cmd: list[str]) -> Snapshot:
    return Snapshot(ruff_errors=_run_ruff(repo_root), ty_errors=_run_ty(repo_root, ty_cmd))


def _check_syntax(file_path: Path, source: str) -> str | None:
    try:
        ast.parse(source, filename=str(file_path))
    except SyntaxError as exc:
        return f"SyntaxError en línea {exc.lineno}: {exc.msg}"
    try:
        py_compile.compile(str(file_path), doraise=True)
    except py_compile.PyCompileError as exc:
        return f"PyCompileError: {exc.msg}"
    return None


def _ensure_import_io(source: str) -> str:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname == "io" or (alias.name == "io" and alias.asname is None):
                    return source
    insert_after_line = 0
    for idx, node in enumerate(tree.body):
        es_doc = (
            idx == 0
            and isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        )
        es_future = isinstance(node, ast.ImportFrom) and node.module == "__future__"
        if es_doc or es_future:
            insert_after_line = node.end_lineno or node.lineno
            continue
        break
    lines = source.splitlines(keepends=True)
    eol = "\r\n" if "\r\n" in source else "\n"
    lines.insert(insert_after_line, f"import io{eol}")
    return "".join(lines)


def _aplicar_fixes_deterministas(source: str, diags: list[Diagnostic]) -> tuple[str, list[str]]:
    updated = source
    reglas: list[str] = []

    if any(d.code == "not-callable" and "reconfigure" in d.message for d in diags):
        nuevo, n = _RECONF_RE.subn(r"\1if isinstance(sys.stdout, io.TextIOWrapper):", updated)
        if n > 0:
            updated = _ensure_import_io(nuevo)
            reglas.append(f"stdout_reconfigure({n})")

    if any(d.code == "invalid-argument-type" and "frombytes" in d.message for d in diags):
        nuevo, n = _FROMBYTES_LIST_RE.subn(r"\1(\2, \3)\4", updated)
        if n > 0:
            updated = nuevo
            reglas.append(f"pil_frombytes_tuple({n})")

    return updated, reglas


def _score_model(name: str) -> float:
    low = name.lower()
    if not low.startswith("gemini-") or any(bad in low for bad in _MODEL_EXCLUIDOS):
        return -1.0
    m = re.search(r"gemini-(\d+(?:\.\d+)?)", low)
    ver = float(m.group(1)) if m is not None else 0.0
    if ver < 2.0:
        return -1.0
    score = ver * 10.0
    if "flash" in low:
        score += 4.0
    if "pro" in low:
        score += 2.5
    if "lite" in low:
        score -= 3.0
    if "preview" in low:
        score -= 1.0
    if "exp" in low:
        score -= 2.0
    return score


def _discover_models(api_key: str) -> list[str]:
    ranked: list[tuple[float, str]] = []
    try:
        resp = requests.get(
            f"{GEMINI_BASE_URL}/models",
            headers={"x-goog-api-key": api_key, "Accept": "application/json"},
            timeout=20,
        )
        if resp.status_code >= 400:
            raise RuntimeError(f"HTTP {resp.status_code}")
        raw: object = json.loads(resp.text)
        models = raw.get("models") if isinstance(raw, dict) else None
        if isinstance(models, list):
            for m in models:
                if not isinstance(m, dict):
                    continue
                methods = m.get("supportedGenerationMethods")
                if not isinstance(methods, list) or "generateContent" not in methods:
                    continue
                short = str(m.get("name") or "").removeprefix("models/").strip()
                sc = _score_model(short)
                if sc > 0.0:
                    ranked.append((sc, short))
    except Exception as exc:
        print(f"   [Gemini list] fallback a modelos base ({_redact(str(exc))[:120]})")
    ranked.sort(key=lambda pair: (-pair[0], pair[1]))
    seen: set[str] = set()
    ordered: list[str] = []
    for _, name in ranked:
        if name not in seen:
            seen.add(name)
            ordered.append(name)
    for fb in _FALLBACK_MODELS:
        if fb not in seen:
            seen.add(fb)
            ordered.append(fb)
    return ordered[:6]


def _extract_json_obj(text: str) -> dict[str, object] | None:
    s = text.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.I)
        s = re.sub(r"\s*```$", "", s)
    start = s.find("{")
    end = s.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        parsed: object = json.loads(s[start : end + 1])
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, dict):
        return {str(k): v for k, v in parsed.items()}
    return None


def _build_file_context(source: str, diags: list[Diagnostic]) -> str:
    lines = source.splitlines()
    total = len(lines)
    if total <= 260:
        return "\n".join(f"{idx + 1}: {ln}" for idx, ln in enumerate(lines))

    ranges: list[tuple[int, int]] = [(1, min(total, 70))]
    for d in diags:
        ranges.append((max(1, d.line - 18), min(total, d.line + 18)))
    ranges.sort()
    merged: list[tuple[int, int]] = []
    for lo, hi in ranges:
        if not merged or lo > merged[-1][1] + 3:
            merged.append((lo, hi))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))

    chunks: list[str] = []
    for lo, hi in merged:
        snippet = "\n".join(f"{i}: {lines[i - 1]}" for i in range(lo, hi + 1))
        chunks.append(f"--- Líneas {lo}-{hi} ---\n{snippet}")
    return "\n\n".join(chunks)[:26000]


def _apply_safe_edits(original: str, edits_raw: object) -> tuple[str | None, str]:
    if not isinstance(edits_raw, list) or not edits_raw:
        return None, "lista `edits` vacía o inválida"
    if len(edits_raw) > 25:
        return None, "demasiados edits en un solo intento (>25)"

    updated = original
    applied = 0
    for idx, edit in enumerate(edits_raw, start=1):
        if not isinstance(edit, dict):
            return None, f"edit #{idx} no es objeto JSON"
        search = edit.get("search")
        replace = edit.get("replace")
        if not isinstance(search, str) or not isinstance(replace, str) or not search:
            return None, f"edit #{idx} sin `search`/`replace` válidos"
        if search == replace:
            continue
        for marker in _MARCADORES_PROHIBIDOS:
            if marker in replace.lower() and marker not in search.lower():
                return None, f"edit #{idx} introduce marcador prohibido `{marker}`"
        if re.search(r"\bAny\b", replace) and not re.search(r"\bAny\b", search):
            return None, f"edit #{idx} introduce `Any` prohibido"
        count = updated.count(search)
        if count != 1:
            return None, f"edit #{idx}: `search` aparece {count} veces (debe ser exactamente 1)"
        updated = updated.replace(search, replace, 1)
        applied += 1

    if applied == 0:
        return None, "ningún cambio efectivo"
    orig_lines = len(original.splitlines())
    new_lines = len(updated.splitlines())
    max_del = max(45, int(orig_lines * 0.15))
    if (orig_lines - new_lines) > max_del:
        return None, f"demasiadas líneas eliminadas ({orig_lines - new_lines} > {max_del})"
    return updated, f"{applied} edit(s) aplicados"


def _write_patch(repo_root: Path, files: list[str], patch_out: Path) -> bool:
    if not files:
        return False
    proc = subprocess.run(
        [_bin("git"), "diff", "--", *files],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    diff_txt = proc.stdout or ""
    if not diff_txt.strip():
        return False
    patch_out.parent.mkdir(parents=True, exist_ok=True)
    patch_out.write_text(diff_txt, encoding="utf-8")
    return True


def _write_report(
    report_json: Path,
    report_md: Path,
    before: Snapshot,
    after: Snapshot,
    accepted: list[dict[str, object]],
    skipped: list[dict[str, str]],
    tests_estado: str,
) -> None:
    payload: dict[str, object] = {
        "before_ruff": before.ruff_count,
        "after_ruff": after.ruff_count,
        "before_ty": before.ty_count,
        "after_ty": after.ty_count,
        "accepted_count": len(accepted),
        "accepted": accepted,
        "skipped": skipped,
        "tests_reglas": tests_estado,
    }
    report_json.parent.mkdir(parents=True, exist_ok=True)
    report_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    md_lines: list[str] = [
        "## Auto-Fix Guardián CI (`ruff` + `ty` + `tests_sistema.py`)",
        "",
        "| Métrica | Antes | Después |",
        "|---|---:|---:|",
        f"| `ruff` (`{RUFF_SELECT}`) | {before.ruff_count} | {after.ruff_count} |",
        f"| `ty check` | {before.ty_count} | {after.ty_count} |",
        f"| **Total** | **{before.total}** | **{after.total}** |",
        "",
        f"**Tests de reglas (`tests_sistema.py`):** {tests_estado}",
        "",
    ]
    if accepted:
        md_lines.append("### Archivos reparados (verificados sin regresiones)")
        for item in accepted:
            md_lines.append(
                f"- `{item['file']}` ({item['model']}): "
                f"ruff {item['ruff_before']}->{item['ruff_after']}, "
                f"ty {item['ty_before']}->{item['ty_after']}"
            )
    else:
        md_lines.append("### Sin cambios aceptados en esta ejecución")
    if skipped:
        md_lines.append("")
        md_lines.append("### Archivos revertidos/omitidos por seguridad")
        for sk in skipped:
            md_lines.append(f"- `{sk['file']}`: {sk['reason']}")
    report_md.parent.mkdir(parents=True, exist_ok=True)
    report_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")


def _validar_y_aceptar_parche(
    *,
    repo_root: Path,
    rel_file: str,
    original: str,
    patched: str,
    current: Snapshot,
    ty_cmd: list[str],
    etiqueta: str,
    accepted: list[dict[str, object]],
    originals: dict[str, str],
) -> tuple[bool, Snapshot, str]:
    file_path = repo_root / rel_file
    r_before, t_before = current.counts_for_file(rel_file)
    file_path.write_text(patched, encoding="utf-8")
    syn_err = _check_syntax(file_path, patched)
    if syn_err is not None:
        file_path.write_text(original, encoding="utf-8")
        return False, current, syn_err

    candidate = _take_snapshot(repo_root, ty_cmd)
    r_after, t_after = candidate.counts_for_file(rel_file)
    mejora_estricta = (
        candidate.ruff_count <= current.ruff_count
        and candidate.ty_count <= current.ty_count
        and candidate.total < current.total
        and r_after <= r_before
        and t_after <= t_before
    )
    if mejora_estricta:
        print(
            f"   ✓ ACEPTADO ({etiqueta}): "
            f"archivo ruff {r_before}->{r_after}, ty {t_before}->{t_after} | "
            f"global {current.total}->{candidate.total}"
        )
        originals.setdefault(rel_file, original)
        accepted.append(
            {
                "file": rel_file,
                "model": etiqueta,
                "ruff_before": r_before,
                "ruff_after": r_after,
                "ty_before": t_before,
                "ty_after": t_after,
            }
        )
        return True, candidate, ""

    file_path.write_text(original, encoding="utf-8")
    nuevos = [
        f"[{d.tool}:{d.code}] {d.path}:{d.line}: {d.message}"
        for d in (*candidate.ruff_errors, *candidate.ty_errors)
        if d.path == rel_file
    ][:15]
    feedback = (
        f"Sin mejora estricta (global {current.total}->{candidate.total}, "
        f"ruff {current.ruff_count}->{candidate.ruff_count}, "
        f"ty {current.ty_count}->{candidate.ty_count}). "
        f"Errores: {' | '.join(nuevos)}"
    )
    return False, current, feedback


def main() -> int:
    parser = argparse.ArgumentParser(description="Auto-fixer fail-closed ruff + ty + tests_sistema.py.")
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument("--python", dest="python_bin", default=sys.executable)
    parser.add_argument("--max-files", type=int, default=12)
    parser.add_argument("--max-attempts", type=int, default=2)
    parser.add_argument("--max-seconds", type=int, default=660)
    parser.add_argument("--run-tests", action="store_true")
    parser.add_argument("--patch-out", type=Path, default=Path("autofix.patch"))
    parser.add_argument("--report-json", type=Path, default=Path("autofix_report.json"))
    parser.add_argument("--report-md", type=Path, default=Path("autofix_report.md"))
    args = parser.parse_args()

    inicio = time.time()
    repo_root = args.repo_root.resolve()
    python_bin = str(args.python_bin or sys.executable)
    api_keys = _api_keys()
    if not api_keys:
        print("ERROR: Falta GEMINI_API_KEY en el entorno.", file=sys.stderr)
        return 1

    ty_cmd = _resolve_ty_cmd(python_bin)
    baseline = _take_snapshot(repo_root, ty_cmd)
    print(f"Baseline -> ruff: {baseline.ruff_count} | ty: {baseline.ty_count} | total: {baseline.total}")
    if baseline.total == 0:
        _write_report(args.report_json, args.report_md, baseline, baseline, [], [], "sin cambios necesarios")
        print("✓ Sin errores pendientes.")
        return 0

    baseline_tests_ok = False
    tests_estado = "omitido"
    if args.run_tests:
        baseline_tests_ok, base_msg = _run_tests_reglas(repo_root, python_bin)
        tests_estado = f"baseline={'PASS' if baseline_tests_ok else 'FAIL'} ({base_msg[:120]})"
        print(f"Tests baseline -> {tests_estado}")

    current = baseline
    accepted: list[dict[str, object]] = []
    skipped: list[dict[str, str]] = []
    originals: dict[str, str] = {}

    # 1. Pasada determinista ultrarrápida (0 tokens IA, misma validación estricta)
    diags_base: dict[str, list[Diagnostic]] = {}
    for d in (*current.ruff_errors, *current.ty_errors):
        if _is_editable_py(repo_root, d.path):
            diags_base.setdefault(d.path, []).append(d)

    det_files_fixed = 0
    for rel_file, f_diags in sorted(diags_base.items()):
        fp = repo_root / rel_file
        orig_txt = fp.read_text(encoding="utf-8")
        patched_det, reglas = _aplicar_fixes_deterministas(orig_txt, f_diags)
        if not reglas or patched_det == orig_txt:
            continue
        ok_det, current, msg_det = _validar_y_aceptar_parche(
            repo_root=repo_root,
            rel_file=rel_file,
            original=orig_txt,
            patched=patched_det,
            current=current,
            ty_cmd=ty_cmd,
            etiqueta=f"determinista:{','.join(reglas)}",
            accepted=accepted,
            originals=originals,
        )
        if ok_det:
            det_files_fixed += 1
        else:
            print(f"   ↩️ determinista revertido en {rel_file}: {msg_det[:120]}")
    if det_files_fixed:
        print(f"✓ Pasada determinista: {det_files_fixed} archivo(s) reparados sin gastar IA.")

    # 2. Pasada especialista Gemini (con cooldown por modelo/clave y promoción del último bueno)
    models = _discover_models(api_keys[0])
    print(f"Modelos Gemini seleccionados: {', '.join(models)}")
    pool = GeminiPool(api_keys, models)

    diags_by_file: dict[str, list[Diagnostic]] = {}
    for d in (*current.ruff_errors, *current.ty_errors):
        if _is_editable_py(repo_root, d.path):
            diags_by_file.setdefault(d.path, []).append(d)

    ordered_files = sorted(
        diags_by_file.keys(),
        key=lambda f: (
            0 if any(d.tool == "ruff" for d in diags_by_file[f]) else 1,
            len(diags_by_file[f]),
            f,
        ),
    )

    ia_files_procesados = 0
    for rel_file in ordered_files:
        if ia_files_procesados >= max(1, args.max_files):
            break
        if (time.time() - inicio) >= args.max_seconds:
            print("⏱️ Límite de tiempo alcanzado; deteniendo turno de forma segura.")
            break

        file_path = repo_root / rel_file
        original = file_path.read_text(encoding="utf-8")
        cur_diags = [d for d in (*current.ruff_errors, *current.ty_errors) if d.path == rel_file]
        if not cur_diags:
            continue

        ia_files_procesados += 1
        r_before, t_before = current.counts_for_file(rel_file)
        print(f"\n-> Reparando {rel_file} (ruff={r_before}, ty={t_before})")
        feedback = ""
        file_ok = False

        for attempt in range(1, max(1, args.max_attempts) + 1):
            if (time.time() - inicio) >= args.max_seconds:
                feedback = "Límite de tiempo del turno alcanzado"
                break
            diag_lines = "\n".join(
                f"- [{d.tool}:{d.code}] línea {d.line}:{d.col} ({d.severity}): {d.message}"
                for d in cur_diags[:40]
            )
            ctx = _build_file_context(original, cur_diags)
            extra = f"\nINTENTO PREVIO RECHAZADO POR:\n{feedback}\nCorrige evitando ese fallo.\n" if feedback else ""
            prompt = (
                f"Archivo: {rel_file}\n"
                f"Diagnósticos actuales ({len(cur_diags)}):\n{diag_lines}\n"
                f"{extra}\n"
                "Fragmentos exactos (SIN números de línea en `search`/`replace`):\n"
                f"{ctx}\n\n"
                'Devuelve SOLO JSON: {"edits": [{"search": "...", "replace": "..."}]}'
            )

            resp, model_or_err = pool.call_json(prompt)
            if resp is None:
                feedback = f"Fallo API Gemini: {model_or_err}"
                print(f"   ⚠️ intento {attempt}: {feedback[:150]}")
                continue

            patched, msg_edit = _apply_safe_edits(original, resp.get("edits"))
            if patched is None:
                feedback = f"Parche inválido: {msg_edit}"
                print(f"   ⚠️ intento {attempt}: {feedback}")
                continue

            ok_ia, current, feedback = _validar_y_aceptar_parche(
                repo_root=repo_root,
                rel_file=rel_file,
                original=original,
                patched=patched,
                current=current,
                ty_cmd=ty_cmd,
                etiqueta=f"{model_or_err}, {msg_edit}",
                accepted=accepted,
                originals=originals,
            )
            if ok_ia:
                file_ok = True
                break
            print(f"   ↩️ intento {attempt} revertido ({feedback[:140]})")

        if not file_ok:
            skipped.append({"file": rel_file, "reason": feedback[:220]})

    if accepted and args.run_tests and baseline_tests_ok:
        ok_after, msg_after = _run_tests_reglas(repo_root, python_bin)
        if not ok_after:
            print(f"   ↩️ tests_sistema.py falló tras parches; revirtiendo lote completo: {msg_after}")
            for rel_f, orig_txt in originals.items():
                (repo_root / rel_f).write_text(orig_txt, encoding="utf-8")
            skipped.append({"file": "LOTE_COMPLETO", "reason": f"tests_sistema.py falló: {msg_after[:180]}"})
            accepted = []
            current = baseline
            tests_estado = "FAIL tras parches (lote revertido)"
        else:
            tests_estado = "PASS"

    patch_generado = False
    if accepted:
        files_ok = sorted({str(item["file"]) for item in accepted})
        patch_generado = _write_patch(repo_root, files_ok, args.patch_out)

    _write_report(args.report_json, args.report_md, baseline, current, accepted, skipped, tests_estado)
    print(
        f"\nRESUMEN FINAL -> ruff: {baseline.ruff_count}->{current.ruff_count} | "
        f"ty: {baseline.ty_count}->{current.ty_count} | "
        f"aceptados: {len(accepted)} | patch: {patch_generado}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
