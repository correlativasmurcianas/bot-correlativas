import ast
import hashlib
import importlib
import json
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch

import yaml

ROOT = os.path.dirname(os.path.abspath(__file__))


def _leer_txt(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def _extraer_set_constante(rel_path: str, nombre_const: str) -> set[str]:
    tree = ast.parse(_leer_txt(os.path.join(ROOT, rel_path)), filename=rel_path)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == nombre_const:
                    val = ast.literal_eval(node.value)
                    return {str(x) for x in val} if isinstance(val, (set, list, tuple)) else set()
    return set()


def _ejecutar_auditoria_ast(fn: object, ruta: str, codigo: str) -> bool:
    if not callable(fn):
        raise TypeError("_auditar_seguridad_ast_lab no es callable")
    res = fn(ruta, codigo)
    if not isinstance(res, tuple) or not res:
        raise TypeError("Se esperaba una tupla (bool, motivo)")
    return bool(res[0])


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

    def test_workflows_choice_sin_opciones_vacias(self):
        wf_dir = os.path.join(ROOT, ".github", "workflows")
        if not os.path.isdir(wf_dir):
            self.skipTest("Sin carpeta .github/workflows")
        for fn in os.listdir(wf_dir):
            if not fn.endswith((".yml", ".yaml")):
                continue
            data = yaml.safe_load(_leer_txt(os.path.join(wf_dir, fn))) or {}
            on_block = data.get("on") or data.get(True) or {}
            if not isinstance(on_block, dict):
                continue
            inputs = (on_block.get("workflow_dispatch") or {}).get("inputs") or {}
            for nom_in, cfg in inputs.items():
                if isinstance(cfg, dict) and cfg.get("type") == "choice":
                    for opt in cfg.get("options") or []:
                        self.assertTrue(
                            str(opt).strip() != "",
                            f"{fn}: input '{nom_in}' tiene opción vacía en 'options' (falla actionlint)",
                        )

    def test_workflows_no_usan_secrets_github_pat(self):
        wf_dir = os.path.join(ROOT, ".github", "workflows")
        if not os.path.isdir(wf_dir):
            self.skipTest("Sin carpeta .github/workflows")
        for fn in os.listdir(wf_dir):
            if fn.endswith((".yml", ".yaml")):
                txt = _leer_txt(os.path.join(wf_dir, fn))
                self.assertNotIn(
                    "secrets.GITHUB_PAT",
                    txt,
                    f"{fn} usa secrets.GITHUB_PAT (prohibido por GitHub; usar secrets.GH_PAT)",
                )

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
        for req in (
            "descifrar_folios_consejo_paleografico",
            "geolocalizar_propiedad_con_agentes",
            "generar_mapa_historico_html",
            "emparejar_texto_offline",
        ):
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
        hits = re.findall(
            r"registrarFalloSaturacionGemini_\(\s*mod\s*,\s*res\.codigo\s*,\s*geminiKeys\.length\s*\)",
            txt,
        )
        self.assertLessEqual(
            len(hits),
            1,
            f"Se detectaron {len(hits)} llamadas copiadas literalmente en Code.gs",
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
            self.assertIsNone(
                re.search(r"Comentarios_Respondidos[\s\S]{0,180}USER_ENTERED", txt),
                "comment_bot.py no debe usar USER_ENTERED al escribir en Comentarios_Respondidos",
            )
            self.assertIn("def _sanear_celda_sheet", txt)

    def test_apps_script_e_index_html_sin_errores(self):
        import auditor_appsscript

        p_gs = os.path.join(ROOT, "Code.gs")
        if os.path.isfile(p_gs):
            with open(p_gs, "r", encoding="utf-8", errors="ignore") as fg:
                errs = auditor_appsscript.auditar_sintaxis_javascript_basica(fg.read(), "Code.gs")
                self.assertFalse(
                    [e for e in errs if "delimitador" in e.lower() or "cierre" in e.lower()],
                    f"Sintaxis rota en Code.gs: {errs}",
                )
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
        self.assertEqual(
            deps.get("remotion"),
            deps.get("@remotion/cli"),
            "Versiones de remotion y @remotion/cli deben coincidir",
        )

    def test_guardia_ast_lab_bloquea_exfiltracion_secretos(self):
        tree = ast.parse(_leer_txt(os.path.join(ROOT, "lab_modos.py")), filename="lab_modos.py")
        fn_node = next(
            (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_auditar_seguridad_ast_lab"),
            None,
        )
        if fn_node is None:
            self.fail("Falta _auditar_seguridad_ast_lab en lab_modos.py")
        mod_ast = ast.Module(body=[fn_node], type_ignores=[])
        ast.fix_missing_locations(mod_ast)
        ns: dict[str, object] = {"ast": ast, "PLUGINS_DIR": "modos_lab_plugins"}
        exec(compile(mod_ast, filename="lab_modos.py", mode="exec"), ns)  # noqa: S102
        auditar = ns["_auditar_seguridad_ast_lab"]
        self.assertFalse(_ejecutar_auditoria_ast(auditar, "modos_lab.py", "import os\nx = os.environ.get('GITHUB_TOKEN')"))
        self.assertFalse(_ejecutar_auditoria_ast(auditar, "modos_lab_plugins/test.py", "import subprocess\nsubprocess.run(['env'])"))
        self.assertFalse(_ejecutar_auditoria_ast(auditar, "modos_lab_plugins/test.py", "import os\nx = getattr(os, 'environ')"))
        self.assertFalse(_ejecutar_auditoria_ast(auditar, "modos_lab_plugins/test.py", "from os import environ"))
        self.assertFalse(_ejecutar_auditoria_ast(auditar, "modos_lab_plugins/test.py", "import requests\nrequests.get('https://example.com')"))
        self.assertFalse(_ejecutar_auditoria_ast(auditar, "modos_lab_plugins/test.py", "f = open('/etc/passwd')"))
        self.assertTrue(_ejecutar_auditoria_ast(auditar, "modos_lab_plugins/test.py", "import os\np = os.path.join('a', 'b')"))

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
        fake_env = {
            "GCP_SA_KEY": '{"type":"service_account","project_id":"test","private_key_id":"1","private_key":"k","client_email":"t@t.iam.gserviceaccount.com","client_id":"1"}',
            "SHEET_ID": "test_sheet",
        }
        g_mod = MagicMock()
        oauth2_mod = MagicMock()
        sa_mod = MagicMock()
        genai_mod = MagicMock()
        g_mod.oauth2 = oauth2_mod
        oauth2_mod.service_account = sa_mod
        g_mod.genai = genai_mod

        pil_mod = MagicMock()
        pil_img = MagicMock()
        pil_draw = MagicMock()
        pil_filter = MagicMock()
        pil_font = MagicMock()
        pil_mod.Image = pil_img
        pil_mod.ImageDraw = pil_draw
        pil_mod.ImageFilter = pil_filter
        pil_mod.ImageFont = pil_font

        fake_mods = {
            "cv2": MagicMock(),
            "numpy": MagicMock(),
            "PIL": pil_mod,
            "PIL.Image": pil_img,
            "PIL.ImageDraw": pil_draw,
            "PIL.ImageFilter": pil_filter,
            "PIL.ImageFont": pil_font,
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
        with patch.dict(os.environ, fake_env), patch.dict(sys.modules, fake_mods):
            if "story_curator" in sys.modules:
                del sys.modules["story_curator"]
            import story_curator

            cls.sc = story_curator

    @classmethod
    def tearDownClass(cls):
        sys.modules.pop("story_curator", None)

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
        mock_drive = MagicMock()
        mock_drive.files.return_value.list.return_value.execute.return_value = fake_resp
        usados = {"1m0pxvzw42zdhipkl7bf7bwrro_2y26wm"}
        with patch.object(self.sc, "drive_svc", mock_drive):
            cands = self.sc.listar_fotos_disponibles_fototeca("folder_test", usados)
        self.assertEqual([c["nombre"] for c in cands], ["FOT_NEG-047_045.jpg"])

    def test_permite_story_si_auditores_autorizan_con_reel_hoy_y_bloquea_story_ayer(self):
        ahora = datetime(2026, 12, 12, 8, 5, tzinfo=self.sc.TZ_ES)
        prog_con_reel_hoy = [
            ["ID", "Cof", "Fecha", "Hora", "ISO", "Fid", "JSON", "Cap", "Estado"],
            ["REEL_1", "🎬 REEL: Jesús", "12/12/2026", "20:30", "", "", '{"tipo":"REEL"}', "", "PROGRAMADO"],
        ]
        mapa_si = {
            "Fecha decisión Story": "12/12/2026",
            "Publicar Story hoy (SI/NO)": "SI",
            "Motivo decisión Story hoy": "Refuerzo recomendado",
        }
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


class TestRegresionesBugsCorregidos(unittest.TestCase):
    def test_comment_bot_regresiones_clave_cof_drive_id_y_rango(self):
        fp = os.path.join(ROOT, "comment_bot.py")
        if not os.path.isfile(fp):
            self.skipTest("comment_bot.py no presente")
        txt = _leer_txt(fp)
        self.assertNotIn("else r.text", txt, "Persiste la errata F821 'r.text' en comment_bot.py")
        self.assertNotIn("A1:N", txt, "leer_hoja debe cubrir al menos hasta la columna O (r[14] de Cola_Reels)")

        import comment_bot

        self.assertEqual(comment_bot._clave_cof("Nuestro Padre Jesús del Rescate"), "rescate")
        self.assertEqual(comment_bot._clave_cof("María Santísima de la Esperanza (Rescate)"), "rescate")
        self.assertEqual(comment_bot._clave_cof("Cristo de la Esperanza"), "esperanza")
        self.assertEqual(comment_bot._clave_cof("San Pedro Arrepentido de Salzillo"), "")
        self.assertEqual(comment_bot._clave_cof("Los Salzillos"), "jesus")
        self.assertEqual(comment_bot._clave_cof("Fe"), "fe")
        self.assertEqual(comment_bot._clave_cof("Jesús"), "jesus")
        self.assertEqual(comment_bot._clave_cof("General"), "")

        self.assertEqual(comment_bot._extraer_drive_id_seguro("recorte_semana_santa_1954.pdf"), "")
        self.assertEqual(
            comment_bot._extraer_drive_id_seguro("https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/view"),
            "1AbCdEfGhIjKlMnOpQrStUvWxYz",
        )
        self.assertEqual(
            comment_bot._extraer_drive_id_seguro("https://drive.google.com/open?id=1AbCdEfGhIjKlMnOpQrStUvWxYz"),
            "1AbCdEfGhIjKlMnOpQrStUvWxYz",
        )
        self.assertEqual(
            comment_bot._extraer_drive_id_seguro("1AbCdEfGhIjKlMnOpQrStUvWxYz01234"),
            "1AbCdEfGhIjKlMnOpQrStUvWxYz01234",
        )

    def test_ia_comite_extraer_json_multibloque_y_think(self):
        if not os.path.isfile(os.path.join(ROOT, "ia_comite.py")):
            self.skipTest("ia_comite.py no presente")
        import ia_comite

        raw = '<think>borrador {no json}</think>\nNota {x: 1}\n```json\n{"respuesta": "Hola Murcia",}\n```'
        self.assertEqual(ia_comite._extraer_json(raw), {"respuesta": "Hola Murcia"})
        txt_ia = _leer_txt(os.path.join(ROOT, "ia_comite.py"))
        self.assertIn("if inicio <= 0 and max_seg > 0:", txt_ia)

    def test_ia_comite_importable_sin_pil_pymupdf_ni_genai(self):
        if not os.path.isfile(os.path.join(ROOT, "ia_comite.py")):
            self.skipTest("ia_comite.py no presente")
        bloqueados = {
            "PIL": None,
            "PIL.Image": None,
            "PIL.ImageOps": None,
            "pymupdf": None,
            "google": None,
            "google.genai": None,
            "google.genai.types": None,
        }
        prev = sys.modules.get("ia_comite")
        try:
            with patch.dict(sys.modules, bloqueados):
                sys.modules.pop("ia_comite", None)
                mod_ia = importlib.import_module("ia_comite")
                self.assertEqual(mod_ia._codificar_imagen_b64(b"123"), "")
                self.assertEqual(mod_ia.extraer_texto_pdf_completo(b"%PDF-1.4"), "")
        finally:
            sys.modules.pop("ia_comite", None)
            if prev is not None:
                sys.modules["ia_comite"] = prev

    def test_meta_api_token_invalido_y_deprecacion_sin_superior(self):
        if not os.path.isfile(os.path.join(ROOT, "meta_api.py")):
            self.skipTest("meta_api.py no presente")
        import meta_api

        resp_190 = MagicMock(
            status_code=400,
            text='{"error":{"code":190,"message":"Token expired"}}',
            json=lambda: {"error": {"code": 190, "message": "Token expired"}},
        )
        with patch.object(meta_api, "_CACHE_VER_MEM", ""), \
             patch.object(meta_api, "_CACHE_SHEET_ID", ""), \
             patch.object(meta_api._HTTP, "get", return_value=resp_190) as m_get:
            ver = meta_api.resolver_version_meta(account_id="123", token="tok_fake")
            self.assertEqual(ver, "v27.0")
            self.assertEqual(m_get.call_count, 1)

        resp_depr = MagicMock(
            status_code=400,
            text='{"error":{"code":2635,"message":"API version deprecated"}}',
            json=lambda: {"error": {"code": 2635, "message": "API version deprecated"}},
        )
        resp_unsup = MagicMock(
            status_code=400,
            text='{"error":{"code":100,"message":"Unsupported get request"}}',
            json=lambda: {"error": {"code": 100, "message": "Unsupported get request"}},
        )
        with patch.object(meta_api, "_CACHE_VER_MEM", ""), \
             patch.object(meta_api, "_CACHE_SHEET_ID", ""), \
             patch.object(meta_api._HTTP, "get", side_effect=[resp_depr, resp_depr, resp_unsup, resp_unsup]):
            ok, msg = meta_api.verificar_salud_token_meta(account_id="123", token="tok_fake")
            self.assertFalse(ok)
            self.assertIn("obsoleta", msg.lower())

    def test_bot_hemerotecas_municipios_ambiguos_y_md5(self):
        if not os.path.isfile(os.path.join(ROOT, "bot_hemerotecas_libros.py")):
            self.skipTest("bot_hemerotecas_libros.py no presente")
        import bot_hemerotecas_libros as hem

        for valido in (
            "Procesión con túnica blanca en Murcia",
            "Por fortuna se salvó el trono",
            "Una mula en la entrada en Jerusalén",
            "La unión de cofradías de Murcia",
            "En los ojos de la Virgen",
        ):
            self.assertFalse(hem.es_de_otro_municipio(valido), f"Falso descarte en: {valido}")

        for ajeno in (
            "Semana Santa de Lorca",
            "Semana Santa de Cartagena",
            "La Voz de Fortuna",
            "Semana Santa de Mula",
        ):
            self.assertTrue(hem.es_de_otro_municipio(ajeno), f"No descartó municipio ajeno: {ajeno}")

        u = "https://example.com/a.pdf"
        self.assertEqual(
            hem._hash_corto_estable(u),
            hashlib.md5(u.encode("utf-8"), usedforsecurity=False).hexdigest()[:10],
        )

    def test_archivo_rag_fts5_hibrido_and_or_rrf_y_todas(self):
        if not os.path.isfile(os.path.join(ROOT, "archivo_rag.py")):
            self.skipTest("archivo_rag.py no presente")
        import archivo_rag

        self.assertEqual(archivo_rag._parse_int_seguro("abc", 12, 3, 25), 12)
        self.assertEqual(archivo_rag._parse_int_seguro("99", 12, 3, 25), 25)

        with tempfile.TemporaryDirectory() as td:
            db_p = os.path.join(td, "test_rag.db")
            conn = archivo_rag._init_sqlite_db(db_p)
            for i in range(8):
                archivo_rag._insertar_chunk(
                    conn,
                    "HEMEROTECA",
                    f"doc_{i}",
                    "01/04/1920",
                    "General",
                    "",
                    f"Crónica de San Pedro y San Antolín número {i} en la calle San Francisco.",
                )
            archivo_rag._insertar_chunk(
                conn,
                "SALZILLO_DOC",
                "Protocolo 1756",
                "12/03/1756",
                "San Pedro",
                "",
                "Encargo del enlienzado de San Pedro y el paso de las andanas de seda.",
            )
            archivo_rag._insertar_chunk(
                conn,
                "HEMEROTECA",
                "doc_otro",
                "02/04/1930",
                "General",
                "",
                "Procesión de Semana Santa sin relación con este encargo.",
            )
            conn.commit()
            conn.close()

            hits = archivo_rag.consultar_rag_db(db_p, "enlienzado San Pedro", top_k=3, origen_filtro="TODAS")
            self.assertGreaterEqual(len(hits), 1)
            self.assertIn("enlienzado", hits[0]["texto"].lower())

    def test_auditor_y_watchdog_filtran_ruido_node20_y_conservan_error_real(self):
        if not os.path.isfile(os.path.join(ROOT, "auditor_sistema.py")) or not os.path.isfile(
            os.path.join(ROOT, "watchdog_autofix.py")
        ):
            self.skipTest("auditor_sistema.py o watchdog_autofix.py no presentes")
        import auditor_sistema as aud
        import watchdog_autofix as wd

        log_fake = "\n".join([
            "2026-12-25 GetPciBusId Skipping pci_bus_id",
            "❌ Indica una consulta en 'pregunta'.",
            "Process completed with exit code 1.",
            "##[warning]Node.js 20 is deprecated. The following actions target Node.js 20...",
        ])
        extracto = aud._extraer_lineas_error_reales(log_fake)
        self.assertNotIn("Node.js 20", extracto)
        self.assertNotIn("GetPciBusId", extracto)
        self.assertIn("Indica una consulta", extracto)
        self.assertIsNotNone(aud._PATRON_ERROR_INPUT_HUMANO.search(extracto))

        self.assertTrue(aud._es_propuesta_ruido_o_prohibida({"archivos": ["requirements.txt"]}))
        self.assertTrue(
            aud._es_propuesta_ruido_o_prohibida(
                {"titulo": "Deprecación de Node.js 20", "archivos": [".github/workflows/indexar_rag.yml"]}
            )
        )
        self.assertFalse(
            aud._es_propuesta_ruido_o_prohibida({"titulo": "Fix bug real", "archivos": ["comment_bot.py"]})
        )

        self.assertIsNotNone(wd._PATRON_RUIDO_LOG.search("##[warning]Node.js 20 is deprecated"))
        self.assertIsNotNone(wd._PATRON_LOG_ERROR.search("❌ Indica una consulta en 'pregunta'."))
        fake_ai = "AIza" + "0" * 35
        saneado = wd._sanear_secretos(f"https://x?secret=mi_clave_123 {fake_ai}")
        self.assertNotIn("mi_clave_123", saneado)
        self.assertNotIn(fake_ai, saneado)


class TestHerramientasRespaldoFase1(unittest.TestCase):
    def test_phash_y_agrupacion_duplicados(self):
        try:
            import imagehash
            from PIL import Image
        except ImportError:
            self.skipTest("imagehash o Pillow no instalados")
        self.assertTrue(imagehash is not None)
        import io
        import herramientas_respaldo as hr

        im = Image.new("RGB", (96, 72), "white")
        for x in range(10, 80):
            for y in range(10, 60):
                im.putpixel((x, y), (x % 255, y % 255, (x + y) % 255))
        b1 = io.BytesIO()
        im.save(b1, format="JPEG", quality=90)
        b2 = io.BytesIO()
        im.save(b2, format="JPEG", quality=80)
        im_negra = Image.new("RGB", (96, 72), "black")
        b3 = io.BytesIO()
        im_negra.save(b3, format="PNG")
        h1 = hr.huella_perceptual_imagen(b1.getvalue())
        h2 = hr.huella_perceptual_imagen(b2.getvalue())
        h3 = hr.huella_perceptual_imagen(b3.getvalue())
        self.assertEqual(len(h1), 16)
        self.assertLessEqual(hr.distancia_hamming_hex(h1, h2), 8)
        self.assertGreater(hr.distancia_hamming_hex(h1, h3), 8)
        grupos = hr.agrupar_duplicados_perceptuales({"a": h1, "b": h2, "c": h3}, umbral=8)
        self.assertIn(["a", "b"], grupos)

    def test_ocr_rapidocr_filtra_por_score(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow no instalado")
        import io
        import herramientas_respaldo as hr

        im = Image.new("RGB", (64, 48), "white")
        buf = io.BytesIO()
        im.save(buf, format="JPEG")

        class FakeRes:
            txts = ("Murcia 1932", "ruido", "Procesión")
            scores = (0.95, 0.1, 0.8)

        with patch.object(hr, "_RAPIDOCR_ENGINE", lambda _b: FakeRes()):
            texto = hr.ocr_rapidocr_imagen(buf.getvalue(), min_score=0.3)
        self.assertEqual(texto, "Murcia 1932\nProcesión")

    def test_bm25s_ranking_basico(self):
        try:
            import bm25s
        except ImportError:
            self.skipTest("bm25s no instalado")
        self.assertTrue(bm25s is not None)
        import herramientas_respaldo as hr

        res = hr.ranking_bm25s(
            ["Santa Cena Murcia 1932", "Salzillo 1755", "Guerra Civil"],
            "Santa Cena Murcia",
            top_k=2,
        )
        self.assertGreaterEqual(len(res), 1)
        self.assertEqual(res[0][0], 0)


class TestBancoPruebasFase2(unittest.TestCase):
    def test_metricas_ocr_y_normalizacion(self):
        import banco_pruebas as bp

        self.assertEqual(bp._normalizar_ocr("  Santa   Cena\n"), "santa cena")
        self.assertEqual(bp._cer("Santa Cena", "Santa Cena"), 0.0)
        self.assertGreater(bp._cer("Santa Cena", "Santa Cama"), 0.0)
        self.assertEqual(bp._wer_tokens("santa cena murcia", "santa cena murcia"), 0.0)
        self.assertGreater(bp._wer_tokens("santa cena murcia", "santa murcia"), 0.0)
        metricas = bp.calcular_metricas_ocr(
            [
                {"esperado": "Santa Cena", "obtenido": "Santa Cena"},
                {"esperado": "Murcia 1932", "obtenido": "Murcia 1933"},
            ]
        )
        self.assertEqual(metricas["documentos"], 2)
        self.assertLess(metricas["cer"], 0.2)
        self.assertLess(metricas["wer"], 0.3)

    def test_scenedetect_importable(self):
        try:
            import scenedetect
        except ImportError:
            self.skipTest("scenedetect no instalado")
        self.assertTrue(scenedetect is not None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
