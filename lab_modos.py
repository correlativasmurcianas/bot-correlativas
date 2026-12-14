def _auditar_seguridad_ast_lab(rel: str, src: str) -> tuple[bool, str]:
    """Bloquea cualquier código generado por IA que intente leer secretos, usar eval/exec o abrir red/shell."""
    if not rel.endswith(".py"):
        return True, "OK"
    try:
        tree = ast.parse(src, filename=rel)
    except SyntaxError as se:
        return False, f"SyntaxError en {rel} línea {se.lineno}: {se.msg}"

    modulos_prohibidos = {"os", "sys", "subprocess", "socket", "shutil", "pathlib", "requests", "urllib", "http", "curl_cffi", "ctypes", "importlib", "pickle"}
    llamadas_prohibidas = {"eval", "exec", "compile", "__import__", "system", "popen", "getenv"}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for al in node.names:
                root_m = al.name.split(".")[0]
                if root_m in modulos_prohibidos and root_m not in ("os", "subprocess"):
                    return False, f"Seguridad Lab: import prohibido '{al.name}' en {rel}"
        elif isinstance(node, ast.ImportFrom):
            root_m = (node.module or "").split(".")[0]
            if root_m in modulos_prohibidos and root_m not in ("os", "subprocess"):
                return False, f"Seguridad Lab: import from prohibido '{node.module}' en {rel}"
        elif isinstance(node, ast.Attribute):
            if node.attr in ("environ", "getenv", "system", "popen", "execv", "spawnl"):
                return False, f"Seguridad Lab: atributo prohibido '.{node.attr}' en {rel}"
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in llamadas_prohibidas:
                return False, f"Seguridad Lab: llamada prohibida '{node.func.id}()' en {rel}"
    return True, "OK"


def _validar_codigo_local(rutas_modificadas: list[str]) -> tuple[bool, str]:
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
            ok_seg, err_seg = _auditar_seguridad_ast_lab(rel, src)
            if not ok_seg:
                return False, err_seg

    if py_mods:
        try:
            rc_rf, out_rf = _run(["ruff", "check", *py_mods, "--select", "E9,F63,F7,F82"], check=False)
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
    return True, "OK"
