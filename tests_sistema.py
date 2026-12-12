import ast
import os
import sys
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch
import yaml

ROOT = os.path.dirname(os.path.abspath(__file__))


class TestIntegridadCodigoYWorkflows(unittest.TestCase):
    def test_todos_los_py_compilan_sin_errores_sintaxis(self):
        py_files = [f for f in os.listdir(ROOT) if f.endswith(".py")]
        self.assertGreater(len(py_files), 5)
        for fn in py_files:
            path = os.path.join(ROOT, fn)
            with open(path, "r", encoding="utf-8") as fh:
                src = fh.read()
            ast.parse(src, filename=fn)

    def test_todos_los_workflows_yaml_son_validos(self):
        wf_dir = os.path.join(ROOT, ".github", "workflows")
        if not os.path.isdir(wf_dir):
            self.skipTest("Sin carpeta .github/workflows")
        for fn in os.listdir(wf_dir):
            if fn.endswith((".yml", ".yaml")):
                path = os.path.join(wf_dir, fn)
                with open(path, "r", encoding="utf-8") as fh:
                    data = yaml.safe_load(fh)
                self.assertIsInstance(data, dict, f"Workflow inválido: {fn}")
                self.assertIn("jobs", data, f"Falta 'jobs' en {fn}")

    def test_regla_salzillo_yml_cpu_y_torch_compatible(self):
        p = os.path.join(ROOT, ".github", "workflows", "salzillo.yml")
        if not os.path.exists(p):
            self.skipTest("salzillo.yml no presente")
        txt = open(p, "r", encoding="utf-8").read()
        self.assertIn("torch<=2.14", txt)
        self.assertIn("download.pytorch.org/whl/cpu", txt)

    def test_regla_historias_yml_defaults_seguros(self):
        p = os.path.join(ROOT, ".github", "workflows", "historias.yml")
        if not os.path.exists(p):
            self.skipTest("historias.yml no presente")
        data = yaml.safe_load(open(p, "r", encoding="utf-8").read())
        on_block = data.get("on") or data.get(True) or {}
        inputs = (on_block.get("workflow_dispatch") or {}).get("inputs") or {}
        self.assertEqual((inputs.get("modo_story") or {}).get("default"), "auto")
        self.assertEqual((inputs.get("forzar_story") or {}).get("default"), "false")

    def test_salzillo_agentes_completo_no_truncado(self):
        p = os.path.join(ROOT, "salzillo_agentes.py")
        if not os.path.exists(p):
            self.skipTest("salzillo_agentes.py no presente")
        src = open(p, "r", encoding="utf-8").read()
        tree = ast.parse(src)
        funcs = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
        for req in ("descifrar_folios_consejo_paleografico", "geolocalizar_propiedad_con_agentes", "generar_mapa_historico_html", "emparejar_texto_offline"):
            self.assertIn(req, funcs, f"Falta {req} en salzillo_agentes.py (¿archivo truncado?)")

    def test_ia_comite_conserva_ocr_y_autodescubrimiento(self):
        p = os.path.join(ROOT, "ia_comite.py")
        if not os.path.exists(p):
            self.skipTest("ia_comite.py no presente")
        src = open(p, "r", encoding="utf-8").read()
        tree = ast.parse(src)
        funcs = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
        for req in ("_extraer_texto_pdf_si_existe", "analizar_documento_multimotor", "descubrir_modelos_gemini_gratis"):
            self.assertIn(req, funcs, f"Falta {req} en ia_comite.py")


class TestReglasStoryCurator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("GCP_SA_KEY", '{"type":"service_account","project_id":"test","private_key_id":"1","private_key":"k","client_email":"t@t.iam.gserviceaccount.com","client_id":"1"}')
        os.environ.setdefault("SHEET_ID", "test_sheet")
        with patch("google.oauth2.service_account.Credentials.from_service_account_info", return_value=MagicMock()), \
             patch("googleapiclient.discovery.build", return_value=MagicMock()):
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
        usados = {"1m0pxvzw42zdhipkl7bf7bwrro_2y26wm"}  # en minúsculas, como viene de Sheets
        cands = self.sc.listar_fotos_disponibles_fototeca("folder_test", usados)
        nombres = [c["nombre"] for c in cands]
        self.assertEqual(nombres, ["FOT_NEG-047_045.jpg"])

    def test_bloqueo_si_hay_reel_hoy_o_story_ayer(self):
        ahora = datetime(2026, 12, 12, 8, 5, tzinfo=self.sc.TZ_ES)
        prog_con_reel_hoy = [
            ["ID", "Cof", "Fecha", "Hora", "ISO", "Fid", "JSON", "Cap", "Estado"],
            ["REEL_1", "🎬 REEL: Jesús", "12/12/2026", "20:30", "", "", '{"tipo":"REEL"}', "", "PROGRAMADO"],
        ]
        with patch.dict(os.environ, {"FORZAR_STORY": "false"}), \
             patch.object(self.sc, "leer_hoja", side_effect=[prog_con_reel_hoy, []]), \
             patch.object(self.sc, "_leer_mapa_auditoria", return_value={}):
            ok, _ = self.sc.comprobar_autorizacion_especialistas_ig(ahora)
            self.assertFalse(ok)

        prog_con_story_ayer = [
            ["ID", "Cof", "Fecha", "Hora", "ISO", "Fid", "JSON", "Cap", "Estado"],
            ["STORY_1", "📱 STORY: Pasado", "11/12/2026", "20:30", "", "", '{"tipo":"STORY"}', "", "PUBLICADO"],
        ]
        with patch.dict(os.environ, {"FORZAR_STORY": "false"}), \
             patch.object(self.sc, "leer_hoja", side_effect=[prog_con_story_ayer, []]), \
             patch.object(self.sc, "_leer_mapa_auditoria", return_value={}):
            ok, _ = self.sc.comprobar_autorizacion_especialistas_ig(ahora)
            self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main(verbosity=2)