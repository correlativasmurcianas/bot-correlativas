import ast
import os
import sys
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch
import yaml

ROOT = os.path.dirname(os.path.abspath(__file__))


def _leer_txt(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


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

    def test_sin_potencia_sobre_requests_en_py(self):
        py_files = [f for f in os.listdir(ROOT) if f.endswith(".py")]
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
        for fn in ("auditor_sistema.py", "auditor_creativo.py", "lab_modos.py"):
            fp = os.path.join(ROOT, fn)
            if os.path.exists(fp):
                funcs = {n.name for n in ast.parse(_leer_txt(fp)).body if isinstance(n, ast.FunctionDef)}
                self.assertIn("main", funcs, f"Falta main() en {fn}")

    def test_meta_api_no_usa_v21_obsoleta(self):
        for fn in ("auditor_ig.py", "comment_bot.py", "story_curator.py"):
            fp = os.path.join(ROOT, fn)
            if os.path.exists(fp):
                self.assertNotIn("graph.facebook.com/v21.0", _leer_txt(fp), f"{fn} sigue usando v21.0 (muere 21/01/2027)")

    def test_guardia_ast_lab_bloquea_exfiltracion_secretos(self):
        tree = ast.parse(_leer_txt(os.path.join(ROOT, "lab_modos.py")), filename="lab_modos.py")
        fn_node = next(
            (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_auditar_seguridad_ast_lab"),
            None,
        )
        self.assertIsNotNone(fn_node, "Falta _auditar_seguridad_ast_lab en lab_modos.py")
        mod_ast = ast.Module(body=[fn_node], type_ignores=[])
        ast.fix_missing_locations(mod_ast)
        ns = {"ast": ast}
        exec(compile(mod_ast, filename="lab_modos.py", mode="exec"), ns)
        ok, _ = ns["_auditar_seguridad_ast_lab"]("modos_lab.py", "import os\nx = os.environ.get('GITHUB_TOKEN')")
        self.assertFalse(ok)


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
