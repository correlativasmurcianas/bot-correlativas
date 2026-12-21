import ast
import json
import os
import re
import sys
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch
import yaml

ROOT = os.path.dirname(os.path.abspath(__file__))


def _leer_txt(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def _extraer_set_constante(rel_path: str, nombre_const: str) -> set:
    tree = ast.parse(_leer_txt(os.path.join(ROOT, rel_path)), filename=rel_path)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == nombre_const:
                    return set(ast.literal_eval(node.value))
    return set()


class TestIntegridadCodigoYWorkflows(unittest.TestCase):
    def test_todos_los_py_compilan_sin_errores_sintaxis(self):
        py_files = [f for f in os.listdir(ROOT) if f.endswith(".py")]
        plugins_dir = os.path.join(ROOT, "modos_lab_plugins")
        if os.path.isdir(plugins_dir):
            py_files.extend(
                os.path.join("modos_lab_plugins", f)
                for f in os.listdir(plugins_dir)
                if f.endswith(".py")
            )
        self.assertGreater(len(py_files), 5)
        for fn in py_files:
            ast.parse(_leer_txt(os.path.join(ROOT, fn)), filename=fn)

    def test_modulos_libro_cazador_y_dossier_intactos(self):
        for fn, reqs in (
            ("libro_agentes.py", ("clasificar_cofradia", "parsear_fecha_iso", "llamar_ia_cascada")),
            ("libro_maquetador_pdf.py", ("compilar_pdf_capitulo", "compilar_tomo_global")),
            ("libro_bot.py", ("sincronizar_hemeroteca_a_cola", "main")),
            ("bot_cazador_sucesos.py", ("main",)),
            ("dossier_entrevista.py", ("compilar_pdf_dossier", "main")),
        ):
            fp = os.path.join(ROOT, fn)
            if not os.path.exists(fp):
                continue
            funcs = {n.name for n in ast.parse(_leer_txt(fp)).body if isinstance(n, ast.FunctionDef)}
            for rq in reqs:
                self.assertIn(rq, funcs, f"Falta {rq} en {fn}")
    
    def test_sin_potencia_sobre_requests_en_py(self):
        py_files = [f for f in os.listdir(ROOT) if f.endswith(".py")]
        plugins_dir = os.path.join(ROOT, "modos_lab_plugins")
        if os.path.isdir(plugins_dir):
            py_files.extend(
                os.path.join("modos_lab_plugins", f)
                for f in os.listdir(plugins_dir)
                if f.endswith(".py")
            )
        for fn in py_files:
            tree = ast.parse(_leer_txt(os.path.join(ROOT, fn)), filename=fn)
            for node in ast.walk(tree):
                if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow) and isinstance(node.left, ast.Call):
                    call_txt = ast.unparse(node.left) if hasattr(ast, "unparse") else ""
                    if "requests." in call_txt or "cffi_requests." in call_txt:
                        self.fail(f"Bug crítico '**' sobre llamada HTTP en {fn} línea {node.lineno}: {call_txt}")

    def test_todos_los_workflows_yaml_son_validos(self):
        wf_dir = os.path.join(ROOT, ".github", "workflows")
        if not os.path.isdir(wf_dir):
            self.skipTest("Sin carpeta .github/workflows")
        for fn in os.listdir(wf_dir):
            if fn.endswith((".yml", ".yaml")):
                data = yaml.safe_load(_leer_txt(os.path.join(wf_dir, fn)))
                self.assertIsInstance(data, dict, f"Workflow inválido: {fn}")
                self.assertIn("jobs", data, f"Falta 'jobs' en {fn}")

    def test_workflows_no_usan_secrets_github_pat(self):
        wf_dir = os.path.join(ROOT, ".github", "workflows")
        if not os.path.isdir(wf_dir):
            self.skipTest("Sin carpeta .github/workflows")
        for fn in os.listdir(wf_dir):
            if fn.endswith((".yml", ".yaml")):
                txt = _leer_txt(os.path.join(wf_dir, fn))
                self.assertNotIn("secrets.GITHUB_PAT", txt, f"{fn} usa secrets.GITHUB_PAT (prohibido por GitHub; usar secrets.GH_PAT)")

    def test_regla_salzillo_yml_cpu_y_torch_compatible(self):
        p = os.path.join(ROOT, ".github", "workflows", "salzillo.yml")
        if not os.path.exists(p):
            self.skipTest("salzillo.yml no presente")
        txt = _leer_txt(p)
        self.assertIn("torch<=2.14", txt)
        self.assertIn("download.pytorch.org/whl/cpu", txt)

    def test_regla_historias_yml_defaults_seguros(self):
        p = os.path.join(ROOT, ".github", "workflows", "historias.yml")
        if not os.path.exists(p):
            self.skipTest("historias.yml no presente")
        data = yaml.safe_load(_leer_txt(p))
        on_block = data.get("on") or data.get(True) or {}
        inputs = (on_block.get("workflow_dispatch") or {}).get("inputs") or {}
        self.assertEqual((inputs.get("modo_story") or {}).get("default"), "auto")
        self.assertEqual((inputs.get("forzar_story") or {}).get("default"), "false")

    def test_salzillo_agentes_completo_no_truncado(self):
        p = os.path.join(ROOT, "salzillo_agentes.py")
        if not os.path.exists(p):
            self.skipTest("salzillo_agentes.py no presente")
        tree = ast.parse(_leer_txt(p))
        funcs = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
        for req in ("descifrar_folios_consejo_paleografico", "geolocalizar_propiedad_con_agentes", "generar_mapa_historico_html", "emparejar_texto_offline"):
            self.assertIn(req, funcs, f"Falta {req} en salzillo_agentes.py (¿archivo truncado?)")

    def test_ia_comite_conserva_ocr_y_autodescubrimiento(self):
        p = os.path.join(ROOT, "ia_comite.py")
        if not os.path.exists(p):
            self.skipTest("ia_comite.py no presente")
        tree = ast.parse(_leer_txt(p))
        funcs = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
        for req in ("_extraer_texto_pdf_si_existe", "analizar_documento_multimotor", "descubrir_modelos_gemini_gratis"):
            self.assertIn(req, funcs, f"Falta {req} en ia_comite.py")

    def test_bots_hemeroteca_sanean_env_y_evitan_bucle_pagina_1(self):
        for fn in ("main.py", "bot_laverdad_carm.py", "bot_hemerotecas_libros.py"):
            fp = os.path.join(ROOT, fn)
            if not os.path.exists(fp):
                continue
            txt = _leer_txt(fp)
            self.assertIn("def _sanear_env_input", txt, f"Falta _sanear_env_input en {fn}")
            self.assertIn("semana santa de murcia", txt, f"Falta bypass carrusel en {fn}")
            self.assertIn("AVANZANDO_VISTOS", txt, f"Falta avance de página con vistos en {fn}")

    def test_modos_lab_y_auditores_intactos(self):
        p_ml = os.path.join(ROOT, "modos_lab.py")
        if os.path.exists(p_ml):
            funcs_ml = {n.name for n in ast.parse(_leer_txt(p_ml)).body if isinstance(n, ast.FunctionDef)}
            for req in ("listar_modos_lab", "soporta_modo", "ejecutar_modo_lab"):
                self.assertIn(req, funcs_ml, f"Falta {req} en modos_lab.py")
        for fn in ("auditor_sistema.py", "auditor_creativo.py", "lab_modos.py", "radar_github_ia.py", "auditor_appsscript.py"):
            fp = os.path.join(ROOT, fn)
            if os.path.exists(fp):
                tree = ast.parse(_leer_txt(fp))
                funcs = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
                req_fn = "sondear_repos_github_y_evaluar" if fn == "radar_github_ia.py" else "main"
                self.assertIn(req_fn, funcs, f"Falta {req_fn}() en {fn}")
                if fn == "auditor_creativo.py":
                    for req_ac in ("reauditar_video_demo_lab", "auditar_video_nativo_gemini"):
                        self.assertIn(req_ac, funcs, f"Falta {req_ac}() en auditor_creativo.py")

    def test_lab_modos_sin_lstrip_peligroso_ni_truncado_24000(self):
        fp = os.path.join(ROOT, "lab_modos.py")
        if not os.path.exists(fp):
            self.skipTest("lab_modos.py no presente")
        txt = _leer_txt(fp)
        self.assertNotIn('.lstrip("./")', txt, "No usar .lstrip('./') en lab_modos.py: elimina el punto inicial de .github/")
        self.assertNotIn(".lstrip('./')", txt, "No usar .lstrip('./') en lab_modos.py: elimina el punto inicial de .github/")
        self.assertNotIn("fh.read()[:24000]", txt, "No truncar archivos objetivo a 24000 caracteres en lab_modos.py")

    def test_audio_reels_sin_saturacion_ni_64k(self):
        p_rm = os.path.join(ROOT, "reels_maker.py")
        if os.path.exists(p_rm):
            txt_rm = _leer_txt(p_rm)
            self.assertNotIn('"-b:a", "64k"', txt_rm, "reels_maker.py no debe codificar audio a 64k")
            self.assertNotIn("volume=2.0", txt_rm, "reels_maker.py no debe multiplicar la mezcla por volume=2.0")
            self.assertIn("alimiter=limit=", txt_rm, "Falta alimiter en reels_maker.py")
            self.assertIn("normalize=0", txt_rm, "Falta normalize=0 en amix de reels_maker.py")
        p_ch = os.path.join(ROOT, "cine_huerta.py")
        if os.path.exists(p_ch):
            txt_ch = _leer_txt(p_ch)
            self.assertNotIn('"-b:a", "64k"', txt_ch, "cine_huerta.py no debe codificar audio a 64k")

    def test_code_gs_sin_registrar_fallo_mal_pegado(self):
        p_gs = os.path.join(ROOT, "Code.gs")
        if not os.path.isfile(p_gs):
            self.skipTest("Code.gs no presente")
        txt = _leer_txt(p_gs)
        hits = re.findall(r"registrarFalloSaturacionGemini_\(\s*mod\s*,\s*res\.codigo\s*,\s*geminiKeys\.length\s*\)", txt)
        self.assertLessEqual(
            len(hits), 1,
            f"Se detectaron {len(hits)} llamadas copiadas literalmente con (mod, res.codigo, geminiKeys.length) en Code.gs; solo sintetizarJsonConRespaldo_ usa esos nombres",
        )

    def test_listas_archivos_prohibidos_sincronizadas(self):
        s_lab = _extraer_set_constante("lab_modos.py", "ARCHIVOS_PROHIBIDOS_AUTO")
        s_aud = _extraer_set_constante("auditor_sistema.py", "ARCHIVOS_PROHIBIDOS_LEGADO")
        s_wd = _extraer_set_constante("watchdog_autofix.py", "ARCHIVOS_PROHIBIDOS")
        self.assertTrue(s_lab, "ARCHIVOS_PROHIBIDOS_AUTO vacío")
        self.assertEqual(s_lab, s_aud, "Desajuste entre lab_modos.py y auditor_sistema.py")
        self.assertEqual(s_lab, s_wd, "Desajuste entre lab_modos.py y watchdog_autofix.py")

    def test_meta_api_no_usa_v21_obsoleta_y_esta_conectada(self):
        for fn in ("auditor_ig.py", "comment_bot.py", "story_curator.py", "publicador_legado.py"):
            fp = os.path.join(ROOT, fn)
            if os.path.exists(fp):
                txt = _leer_txt(fp)
                self.assertNotIn("graph.facebook.com/v21.0", txt, f"{fn} sigue usando v21.0")
                self.assertIn("import meta_api", txt, f"{fn} debe usar meta_api")

    def test_comment_bot_no_usa_user_entered_en_comentarios(self):
        fp = os.path.join(ROOT, "comment_bot.py")
        if os.path.exists(fp):
            txt = _leer_txt(fp)
            self.assertNotIn('range="\'Comentarios_Respondidos\'!A:F",\n                    valueInputOption="USER_ENTERED"', txt)
            self.assertIn("def _sanear_celda_sheet", txt)

    def test_apps_script_e_index_html_sin_errores(self):
        import auditor_appsscript
        p_gs = os.path.join(ROOT, "Code.gs")
        if os.path.isfile(p_gs):
            with open(p_gs, "r", encoding="utf-8", errors="ignore") as fg:
                errs = auditor_appsscript.auditar_sintaxis_javascript_basica(fg.read(), "Code.gs")
                self.assertFalse([e for e in errs if "delimitador" in e.lower() or "cierre" in e.lower()], f"Sintaxis rota en Code.gs: {errs}")
        p_html = os.path.join(ROOT, "Index.html")
        if os.path.isfile(p_html):
            with open(p_html, "r", encoding="utf-8", errors="ignore") as fh:
                errs_h = auditor_appsscript.auditar_index_html(fh.read(), "Index.html")
                self.assertFalse(errs_h, f"HTML roto en Index.html: {errs_h}")

    def test_remotion_package_json_valido(self):
        p = os.path.join(ROOT, "remotion_tv", "package.json")
        if not os.path.exists(p):
            self.skipTest("remotion_tv/package.json no presente")
        with open(p, "r", encoding="utf-8") as fh:
            pkg = json.load(fh)
        deps = pkg.get("dependencies") or {}
        self.assertEqual(deps.get("remotion"), deps.get("@remotion/cli"), "Versiones de remotion y @remotion/cli deben coincidir")

    def test_guardia_ast_lab_bloquea_exfiltracion_secretos(self):
        tree = ast.parse(_leer_txt(os.path.join(ROOT, "lab_modos.py")), filename="lab_modos.py")
        fn_node = next(
            (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_auditar_seguridad_ast_lab"),
            None,
        )
        self.assertIsNotNone(fn_node, "Falta _auditar_seguridad_ast_lab en lab_modos.py")
        mod_ast = ast.Module(body=[fn_node], type_ignores=[])
        ast.fix_missing_locations(mod_ast)
        ns = {"ast": ast, "PLUGINS_DIR": "modos_lab_plugins"}
        exec(compile(mod_ast, filename="lab_modos.py", mode="exec"), ns)
        auditar = ns["_auditar_seguridad_ast_lab"]
        self.assertFalse(auditar("modos_lab.py", "import os\nx = os.environ.get('GITHUB_TOKEN')")[0])
        self.assertFalse(auditar("modos_lab_plugins/test.py", "import subprocess\nsubprocess.run(['env'])")[0])
        self.assertFalse(auditar("modos_lab_plugins/test.py", "import os\nx = getattr(os, 'environ')")[0])
        self.assertFalse(auditar("modos_lab_plugins/test.py", "import requests\nrequests.get('https://example.com')")[0])
        self.assertFalse(auditar("modos_lab_plugins/test.py", "f = open('/etc/passwd')")[0])
        self.assertTrue(auditar("modos_lab_plugins/test.py", "import os\np = os.path.join('a', 'b')")[0])

    def test_llamadas_index_html_existen_en_code_gs(self):
        p_html = os.path.join(ROOT, "Index.html")
        p_gs = os.path.join(ROOT, "Code.gs")
        if not os.path.isfile(p_html) or not os.path.isfile(p_gs):
            self.skipTest("Falta Index.html o Code.gs")
        html_txt = _leer_txt(p_html)
        gs_txt = _leer_txt(p_gs)
        llamadas = set(re.findall(r"llamarServidor\s*\(\s*['\"]([a-zA-Z0-9_]+)['\"]", html_txt))
        for fn in llamadas:
            self.assertRegex(
                gs_txt,
                rf"\bfunction\s+{re.escape(fn)}\s*\(",
                f"La función '{fn}' llamada desde Index.html mediante llamarServidor no está definida en Code.gs",
            )


class TestReglasStoryCurator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GCP_SA_KEY", '{"type":"service_account","project_id":"test","private_key_id":"1","private_key":"k","client_email":"t@t.iam.gserviceaccount.com","client_id":"1"}')
        os.environ.setdefault("SHEET_ID", "test_sheet")
        g_mod = MagicMock()
        oauth2_mod = MagicMock()
        sa_mod = MagicMock()
        genai_mod = MagicMock()
        g_mod.oauth2 = oauth2_mod
        oauth2_mod.service_account = sa_mod
        g_mod.genai = genai_mod

        fake_mods = {
            "numpy": MagicMock(),
            "PIL": MagicMock(),
            "edge_tts": MagicMock(),
            "requests": MagicMock(),
            "curl_cffi": MagicMock(),
            "curl_cffi.requests": MagicMock(),
            "google": g_mod,
            "google.oauth2": oauth2_mod,
            "google.oauth2.service_account": sa_mod,
            "google.genai": genai_mod,
            "google.genai.types": MagicMock(),
            "googleapiclient": MagicMock(),
            "googleapiclient.discovery": MagicMock(),
            "googleapiclient.http": MagicMock(),
        }
        with patch.dict(sys.modules, fake_mods):
            if "story_curator" in sys.modules:
                del sys.modules["story_curator"]
            import story_curator
            cls.sc = story_curator

    def test_alternancia_ignora_captura_24h(self):
        hoja_fake = [
            ["ID_Post", "Fecha", "Titulo", "Estrategia"],
            ["FOTO_abc123", "11/12/2026 20:30", "Imágenes de nuestro pasado: f1.jpg", "FOTOTECA_HISTORICA"],
            ["STORY_IG", "12/12/2026 07:00", "Story activa", "Captura 24h"],
        ]
        with patch.object(self.sc, "leer_hoja", return_value=hoja_fake):
            self.sc.MODO_STORY = "auto"
            self.assertEqual(self.sc.determinar_turno_story(), "NORMAL")

    def test_dedup_fototeca_case_insensitive_y_excluye_logo(self):
        fake_resp = {
            "files": [
                {"id": "1LogoIdABC", "name": "logo_corporativo_fijo.jpeg", "mimeType": "image/jpeg"},
                {"id": "1m0pxVzW42zdhiPkl7Bf7BWrro_2y26wm", "name": "FOT_NEG-047_044.jpg", "mimeType": "image/jpeg"},
                {"id": "2NuevoIdXYZ", "name": "FOT_NEG-047_045.jpg", "mimeType": "image/jpeg"},
            ]
        }
        self.sc.drive_svc.files.return_value.list.return_value.execute.return_value = fake_resp
        usados = {"1m0pxvzw42zdhipkl7bf7bwrro_2y26wm"}
        cands = self.sc.listar_fotos_disponibles_fototeca("folder_test", usados)
        self.assertEqual([c["nombre"] for c in cands], ["FOT_NEG-047_045.jpg"])

    def test_permite_story_si_auditores_autorizan_con_reel_hoy_y_bloquea_story_ayer(self):
        ahora = datetime(2026, 12, 12, 8, 5, tzinfo=self.sc.TZ_ES)
        prog_con_reel_hoy = [
            ["ID", "Cof", "Fecha", "Hora", "ISO", "Fid", "JSON", "Cap", "Estado"],
            ["REEL_1", "🎬 REEL: Jesús", "12/12/2026", "20:30", "", "", '{"tipo":"REEL"}', "", "PROGRAMADO"],
        ]
        mapa_si = {"Fecha decisión Story": "12/12/2026", "Publicar Story hoy (SI/NO)": "SI", "Motivo decisión Story hoy": "Refuerzo recomendado"}
        with patch.dict(os.environ, {"FORZAR_STORY": "false"}), \
             patch.object(self.sc, "leer_hoja", side_effect=[prog_con_reel_hoy, []]), \
             patch.object(self.sc, "_leer_mapa_auditoria", return_value=mapa_si):
            ok, _ = self.sc.comprobar_autorizacion_especialistas_ig(ahora)
            self.assertTrue(ok)

        prog_con_story_ayer = [
            ["ID", "Cof", "Fecha", "Hora", "ISO", "Fid", "JSON", "Cap", "Estado"],
            ["STORY_1", "📱 STORY: Pasado", "11/12/2026", "20:30", "", "", '{"tipo":"STORY"}', "", "PUBLICADO"],
        ]
        with patch.dict(os.environ, {"FORZAR_STORY": "false"}), \
             patch.object(self.sc, "leer_hoja", side_effect=[prog_con_story_ayer, []]), \
             patch.object(self.sc, "_leer_mapa_auditoria", return_value=mapa_si):
            ok, _ = self.sc.comprobar_autorizacion_especialistas_ig(ahora)
            self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main(verbosity=2)
