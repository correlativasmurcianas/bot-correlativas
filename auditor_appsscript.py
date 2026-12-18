import argparse
import html.parser
import os
import re
import shutil
import subprocess
import sys
import tempfile
from typing import List

ROOT = os.path.dirname(os.path.abspath(__file__))


class HTMLSyntaxChecker(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.errores = []
        self.tags_abiertas = []
        self.tags_autocierre = {
            "area", "base", "br", "col", "embed", "hr", "img", "input",
            "link", "meta", "param", "source", "track", "wbr",
        }

    def handle_starttag(self, tag, attrs):
        if tag.lower() not in self.tags_autocierre:
            self.tags_abiertas.append((tag.lower(), self.getpos()))

    def handle_endtag(self, tag):
        tag_l = tag.lower()
        if tag_l in self.tags_autocierre:
            return
        if not self.tags_abiertas:
            self.errores.append(f"Etiqueta de cierre </{tag}> sin etiqueta de apertura en línea {self.getpos()[0]}")
            return
        ultima, pos_u = self.tags_abiertas.pop()
        if ultima != tag_l:
            self.errores.append(
                f"Etiqueta </{tag}> en línea {self.getpos()[0]} no coincide con última abierta <{ultima}> de línea {pos_u[0]}"
            )


def _validar_js_con_node(js_code: str, nombre_archivo: str) -> list[str] | None:
    """Valida sintaxis JS real usando Node.js (--check). Devuelve None si node no está disponible."""
    node_bin = shutil.which("node")
    if not node_bin:
        return None
    tmp_path = ""
    try:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".js", encoding="utf-8", delete=False) as tf:
            tf.write(js_code)
            tmp_path = tf.name
        proc = subprocess.run([node_bin, "--check", tmp_path], capture_output=True, text=True, timeout=15)
        if proc.returncode == 0:
            return []
        detalle = (proc.stderr or proc.stdout or "error de sintaxis").strip().splitlines()
        resumen = " | ".join(detalle[:4])[:400]
        return [f"{nombre_archivo}: Error de sintaxis / delimitador JS (node --check): {resumen}"]
    except Exception:
        return None
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


def _auditar_delimitadores_js_fallback(js_code: str, nombre_archivo: str) -> list[str]:
    """Fallback sin Node: balancea (), {}, [] ignorando strings, comentarios y regex literals."""
    alertas = []
    stack_delims = []
    pares = {')': '(', '}': '{', ']': '['}
    prefijos_regex = {'', '(', ',', '=', ':', '[', '!', '&', '|', '?', '{', '}', ';', '\n', '~', '^', '+', '-', '*', '%'}

    en_string_simple = False
    en_string_doble = False
    en_template = False
    en_regex = False
    en_clase_regex = False
    en_comentario_linea = False
    en_comentario_bloque = False
    escape = False
    prev_non_ws = ''

    linea_num = 1
    col_num = 0
    n = len(js_code)

    for i, c in enumerate(js_code):
        col_num += 1
        if c == '\n':
            linea_num += 1
            col_num = 0
            en_comentario_linea = False
            escape = False
            if not (en_string_simple or en_string_doble or en_template):
                en_regex = False
                en_clase_regex = False
            prev_non_ws = '\n'
            continue

        if escape:
            escape = False
            continue

        if en_comentario_linea:
            continue

        if en_comentario_bloque:
            if c == '/' and i > 0 and js_code[i - 1] == '*':
                en_comentario_bloque = False
            continue

        if en_regex:
            if c == '\\':
                escape = True
            elif c == '[':
                en_clase_regex = True
            elif c == ']':
                en_clase_regex = False
            elif c == '/' and not en_clase_regex:
                en_regex = False
            continue

        if c == '\\' and (en_string_simple or en_string_doble or en_template):
            escape = True
            continue

        if not (en_string_simple or en_string_doble or en_template):
            if c == '/' and i + 1 < n and js_code[i + 1] == '/':
                en_comentario_linea = True
                continue
            if c == '/' and i + 1 < n and js_code[i + 1] == '*':
                en_comentario_bloque = True
                continue
            if c == '/' and prev_non_ws in prefijos_regex:
                en_regex = True
                en_clase_regex = False
                continue

        if c == "'" and not (en_string_doble or en_template):
            en_string_simple = not en_string_simple
            if not en_string_simple:
                prev_non_ws = "'"
            continue
        if c == '"' and not (en_string_simple or en_template):
            en_string_doble = not en_string_doble
            if not en_string_doble:
                prev_non_ws = '"'
            continue
        if c == '`' and not (en_string_simple or en_string_doble):
            en_template = not en_template
            if not en_template:
                prev_non_ws = '`'
            continue

        if en_string_simple or en_string_doble or en_template:
            continue

        if c in '({[':
            stack_delims.append((c, linea_num, col_num))
        elif c in ')}]':
            if not stack_delims:
                alertas.append(f"{nombre_archivo}:{linea_num}:{col_num}: Cierre inesperado '{c}'")
            else:
                top, l_top, _ = stack_delims.pop()
                esperado = pares[c]
                if top != esperado:
                    alertas.append(
                        f"{nombre_archivo}:{linea_num}:{col_num}: Se encontró '{c}' pero se esperaba cerrar '{top}' de línea {l_top}"
                    )

        if not c.isspace():
            prev_non_ws = c

    for top, l_top, c_top in stack_delims[-3:]:
        alertas.append(f"{nombre_archivo}:{l_top}:{c_top}: Delimitador '{top}' nunca fue cerrado")

    return alertas


def auditar_sintaxis_javascript_basica(js_code: str, nombre_archivo: str = "Code.gs") -> list[str]:
    """Audita sintaxis JS (node --check si está disponible, o fallback) y patrones anti-cuota de Apps Script."""
    res_node = _validar_js_con_node(js_code, nombre_archivo)
    alertas = list(res_node) if res_node is not None else _auditar_delimitadores_js_fallback(js_code, nombre_archivo)

    # Detección de patrones anti-cuota en Google Apps Script
    for num, lin in enumerate(js_code.splitlines(), start=1):
        if re.search(r"for\s*\(.*?\)\s*\{[^}]*(?:getRange|getValue|setValue|appendRow)\(", lin):
            alertas.append(f"{nombre_archivo}:{num}: Llamada a SpreadsheetApp dentro de for loop sin lote (riesgo de timeout 6 min)")
        if re.search(r"while\s*\(.*?\)\s*\{[^}]*(?:getRange|getValue|setValue)\(", lin):
            alertas.append(f"{nombre_archivo}:{num}: Llamada a SpreadsheetApp en while loop (riesgo de agotar cuota)")

    return alertas


def auditar_index_html(html_code: str, nombre_archivo: str = "Index.html") -> list[str]:
    """Audita etiquetas mal cerradas y scripts incrustados en Index.html."""
    alertas = []
    checker = HTMLSyntaxChecker()
    try:
        checker.feed(html_code)
        alertas.extend(checker.errores)
    except Exception as e:
        alertas.append(f"{nombre_archivo}: Error analizando HTML: {e}")

    for m in re.finditer(r"<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)</script>", html_code, re.I):
        script_txt = m.group(1)
        if not script_txt.strip():
            continue
        linea_offset = html_code[:m.start()].count("\n") + 1
        errs_js = auditar_sintaxis_javascript_basica(script_txt, f"{nombre_archivo}(script L{linea_offset})")
        alertas.extend(errs_js)

    return alertas


def empaquetar_arquitectura_para_ai_studio(output_path: str = "contexto_arquitectura_global.xml") -> str:
    """
    Empaqueta todo el repositorio en formato XML estructurado y limpio de secretos,
    ideal para subirlo a Google AI Studio y auditar el sistema con contexto masivo.
    """
    archivos_clave = [
        "REGLAS_SISTEMA.md", "Dockerfile", "requirements.txt",
        "remotion_tv/package.json", "Code.gs", "Index.html",
        "ia_comite.py", "main.py", "bot_laverdad_carm.py", "bot_hemerotecas_libros.py",
        "salzillo_bot.py", "salzillo_agentes.py",
        "reanalizador_alta_produccion.py", "reels_maker.py", "cine_huerta.py",
        "estudio_vivo.py", "herramientas_lab.py", "modos_lab.py",
        "modos_lab_plugins/hemeroteca_lupa_viva.py", "story_curator.py",
        "comment_bot.py", "legado_bot.py", "publicador_legado.py",
        "auditor_ig.py", "auditor_creativo.py", "auditor_sistema.py",
        "watchdog_autofix.py", "lab_modos.py", "meta_api.py", "radar_github_ia.py",
        "tests_sistema.py",
    ]

    wf_dir = os.path.join(ROOT, ".github", "workflows")
    if os.path.isdir(wf_dir):
        for w in sorted(os.listdir(wf_dir)):
            if w.endswith((".yml", ".yaml")):
                archivos_clave.append(f".github/workflows/{w}")

    patron_secreto = re.compile(r'(AIza[0-9A-Za-z-_]{35}|ghp_[0-9A-Za-z]{36}|github_pat_[0-9A-Za-z_]{40,}|gsk_[0-9A-Za-z]{32,}|sk-or-[0-9A-Za-z-_]{32,}|Bearer\s+[A-Za-z0-9_.\-=]+)')

    buf = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<proyecto_correlativas>',
        '  <instrucciones_auditoria>',
        '    Audita la arquitectura completa: concurrencia, límites de 6 min en Apps Script,',
        '    manejo de memoria en Remotion, seguridad de tokens y robustez en GitHub Actions.',
        '  </instrucciones_auditoria>',
    ]

    total_archivos = 0
    for rel in archivos_clave:
        abs_p = os.path.join(ROOT, rel)
        if not os.path.isfile(abs_p):
            continue
        try:
            with open(abs_p, "r", encoding="utf-8", errors="ignore") as fh:
                contenido = fh.read()
            contenido_saneado = patron_secreto.sub("[SECRET_ENMASCARADO]", contenido)
            buf.append(f'  <archivo ruta="{rel}">')
            buf.append('<![CDATA[')
            buf.append(contenido_saneado)
            buf.append(']]>')
            buf.append('  </archivo>')
            total_archivos += 1
        except Exception:
            pass

    buf.append('</proyecto_correlativas>')
    xml_final = "\n".join(buf)

    dest = os.path.join(ROOT, output_path)
    with open(dest, "w", encoding="utf-8") as fw:
        fw.write(xml_final)

    kb = os.path.getsize(dest) // 1024
    print(f"✓ Empaquetados {total_archivos} archivos en '{output_path}' ({kb} KB). Listo para arrastrar a Google AI Studio.")
    return dest


def auto_recuperar_fila(current_state: str, auditoria_log: List[str]) -> str:
    """Valida el estado antes de forzar la escritura de PROPUESTA.

    Si ``current_state`` no está en ['PROPUESTA'] se registra la acción en ``auditoria_log``
    y no se modifica el estado. En caso contrario se simula la escritura y se registra
    la recuperación.
    """
    if current_state not in ['PROPUESTA']:
        auditoria_log.append(f"Intento de auto‑recuperar fila con estado '{current_state}' bloqueado.")
        return current_state
    # Simular escritura del estado PROPUESTA
    auditoria_log.append("Auto‑recuperación ejecutada para estado PROPUESTA.")
    return 'PROPUESTA'


def main():
    parser = argparse.ArgumentParser(description="Auditor y empaquetador de Apps Script para Google AI Studio")
    parser.add_argument("--empaquetar", action="store_true", help="Generar XML estructurado para Google AI Studio")
    parser.add_argument("--check", action="store_true", help="Validar sintaxis de Code.gs e Index.html")
    args = parser.parse_args()

    if args.empaquetar or (len(sys.argv) == 1):
        empaquetar_arquitectura_para_ai_studio()

    if args.check or (len(sys.argv) == 1):
        total_errores = 0
        motor = "node --check" if shutil.which("node") else "fallback regex-safe"
        p_gs = os.path.join(ROOT, "Code.gs")
        if os.path.isfile(p_gs):
            with open(p_gs, "r", encoding="utf-8", errors="ignore") as fgs:
                errs_gs = auditar_sintaxis_javascript_basica(fgs.read(), "Code.gs")
                if errs_gs:
                    print(f"⚠️ Fallos detectados en Code.gs ({motor}):")
                    for e in errs_gs:
                        print(f"  - {e}")
                    total_errores += len(errs_gs)
                else:
                    print(f"✓ Code.gs validado sin fallos ({motor}).")

        p_html = os.path.join(ROOT, "Index.html")
        if os.path.isfile(p_html):
            with open(p_html, "r", encoding="utf-8", errors="ignore") as fhtml:
                errs_html = auditar_index_html(fhtml.read(), "Index.html")
                if errs_html:
                    print(f"⚠️ Fallos detectados en Index.html ({motor}):")
                    for e in errs_html:
                        print(f"  - {e}")
                    total_errores += len(errs_html)
                else:
                    print(f"✓ Index.html validado sin etiquetas ni scripts rotos ({motor}).")

        if total_errores > 0 and args.check:
            sys.exit(1)


if __name__ == "__main__":
    main()
