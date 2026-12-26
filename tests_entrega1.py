"""Pruebas unitarias offline de Entrega 1 (compatibles con tests_sistema.py)."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ecosistema_contratos import (
    IG_GRID_CROP_3_4,
    ZONAS_SEGURAS,
    CeldaGridIG,
    ComentarioAudiencia,
    MetricaPublicacionIG,
    ModoEditorial,
    RespuestaHttp,
    inicializar_db_ecosistema,
    validar_peticion_meta_v27,
)
from ig_crecimiento_bandit import (
    BanditEditorial8020,
    MetaGraphV27Client,
    auditar_grid_3x4,
    ejecutar_ciclo_ig,
    minar_comentarios_audiencia,
    resumen_embudo,
)


class FakeMetaTransport:
    """Transporte simulado para validar Meta Graph v27.0 sin red."""

    def __init__(self) -> None:
        self.urls_vistas: list[str] = []
        self.params_vistos: list[dict[str, str]] = []
        hace_72h = (datetime.now(timezone.utc) - timedelta(hours=72)).isoformat()
        hace_6h = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat()
        self._hace_72h = hace_72h
        self._hace_6h = hace_6h

    def get_json(
        self,
        url: str,
        params: dict[str, str],
        headers: dict[str, str] | None = None,
        timeout_s: float = 20.0,
    ) -> RespuestaHttp:
        del headers, timeout_s
        self.urls_vistas.append(url)
        self.params_vistos.append(dict(params))
        if url.endswith("/media"):
            return {
                "status": 200,
                "body": {
                    "data": [
                        {
                            "id": "m1",
                            "caption": "[dossier_salzillo] Firma desconocida de Francisco Salzillo",
                            "media_type": "VIDEO",
                            "media_product_type": "REELS",
                            "permalink": "https://instagram.com/reel/m1",
                            "timestamp": self._hace_72h,
                            "like_count": 120,
                            "comments_count": 2,
                        },
                        {
                            "id": "m2",
                            "caption": "[mapa_callejero] Calle Trapería en 1755",
                            "media_type": "VIDEO",
                            "media_product_type": "REELS",
                            "permalink": "https://instagram.com/reel/m2",
                            "timestamp": self._hace_6h,
                            "like_count": 40,
                            "comments_count": 0,
                        },
                    ]
                },
            }
        if url.endswith("/m1/insights"):
            return {
                "status": 200,
                "body": {
                    "data": [
                        {"name": "views", "values": [{"value": 4200}]},
                        {"name": "reach", "values": [{"value": 3100}]},
                        {"name": "profile_visits", "values": [{"value": 240}]},
                        {"name": "follows", "values": [{"value": 48}]},
                        {"name": "saved", "values": [{"value": 150}]},
                        {"name": "shares", "values": [{"value": 95}]},
                        {"name": "total_interactions", "values": [{"value": 367}]},
                    ]
                },
            }
        if url.endswith("/m2/insights"):
            return {
                "status": 200,
                "body": {
                    "data": [
                        {"name": "views", "values": [{"value": 900}]},
                        {"name": "reach", "values": [{"value": 700}]},
                        {"name": "profile_visits", "values": [{"value": 50}]},
                        {"name": "follows", "values": [{"value": 8}]},
                    ]
                },
            }
        if url.endswith("/m1/comments"):
            return {
                "status": 200,
                "body": {
                    "data": [
                        {
                            "id": "c1",
                            "username": "cofrade_murcia",
                            "text": "ARCHIVO por favor, ¿dónde estaba exactamente el taller de Salzillo?",
                            "timestamp": self._hace_72h,
                            "like_count": 7,
                        },
                        {
                            "id": "c2",
                            "username": "vecina_carmen",
                            "text": "Qué maravilla lo de los Colaos en el Barrio del Carmen",
                            "timestamp": self._hace_72h,
                            "like_count": 3,
                        },
                    ]
                },
            }
        return {"status": 404, "body": {"error": {"message": "not found", "code": 404}}}


class TestEntrega1(unittest.TestCase):
    def test_zonas_seguras_validas(self) -> None:
        self.assertTrue(IG_GRID_CROP_3_4.validar())
        for plataforma, zona in ZONAS_SEGURAS.items():
            with self.subTest(plataforma=plataforma.value):
                self.assertTrue(zona.validar())

    def test_guardrail_meta_v27_rechaza_legados(self) -> None:
        with self.assertRaises(ValueError):
            validar_peticion_meta_v27(
                "https://graph.facebook.com/v27.0/",
                {"ids": "1,2"},
            )
        with self.assertRaises(ValueError):
            validar_peticion_meta_v27(
                "https://graph.facebook.com/v27.0/123/insights",
                {"metric": "reach,total_video_consumption_rate"},
            )
        validar_peticion_meta_v27(
            "https://graph.facebook.com/v27.0/123/insights",
            {"metric": "views,reach,profile_visits,follows"},
        )

    def test_cliente_embudo_y_maduracion_48h(self) -> None:
        transport = FakeMetaTransport()
        cliente = MetaGraphV27Client("178414000", "tok_test", transport=transport)
        metricas = cliente.sincronizar_metricas(limit=10)
        self.assertEqual(len(metricas), 2)
        m1, m2 = metricas[0], metricas[1]
        self.assertFalse(m1.datos_parciales)
        self.assertTrue(m2.datos_parciales)
        self.assertAlmostEqual(m1.tasa_conversion_follow(), 48 / 240, places=5)
        embudo = resumen_embudo(metricas)
        self.assertEqual(embudo["alcance_total"], 3800)
        self.assertEqual(embudo["visitas_perfil_totales"], 290)
        self.assertEqual(embudo["nuevos_seguidores_totales"], 56)

    def test_bandit_80_20_idempotente(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            conn = inicializar_db_ecosistema(Path(tmp) / "test.db")
            try:
                bandit = BanditEditorial8020(conn, ratio_exploracion=0.20, seed=42)
                m_madura = MetricaPublicacionIG(
                    media_id="mm1",
                    permalink="https://instagram.com/reel/mm1",
                    media_type="VIDEO",
                    media_product_type="REELS",
                    timestamp_iso="2026-12-01T12:00:00+00:00",
                    modo_editorial=ModoEditorial.DOSSIER_SALZILLO,
                    subformato="zoom_obra_firma",
                    views=5000,
                    reach=3500,
                    profile_visits=300,
                    follows=70,
                    saved=210,
                    shares=120,
                    likes=350,
                    comments=25,
                    total_interactions=705,
                    datos_parciales=False,
                )
                m_parcial = MetricaPublicacionIG(
                    media_id="mp1",
                    permalink="https://instagram.com/reel/mp1",
                    media_type="VIDEO",
                    media_product_type="REELS",
                    timestamp_iso="2026-12-26T10:00:00+00:00",
                    modo_editorial=ModoEditorial.MAPA_CALLEJERO,
                    subformato="antes_despues_plano",
                    views=100,
                    reach=80,
                    profile_visits=1,
                    follows=0,
                    saved=0,
                    shares=0,
                    likes=5,
                    comments=0,
                    total_interactions=5,
                    datos_parciales=True,
                )
                self.assertEqual(bandit.actualizar_con_metricas([m_madura, m_parcial]), 1)
                self.assertEqual(bandit.actualizar_con_metricas([m_madura]), 0)
                rec = bandit.recomendar_siguiente()
                self.assertIn(rec.estrategia, {"explotacion", "exploracion"})
                self.assertEqual(len(rec.ranking_completo), 7)
            finally:
                conn.close()

    def test_mineria_y_auditoria_grid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            conn = inicializar_db_ecosistema(Path(tmp) / "test.db")
            try:
                coms = [
                    ComentarioAudiencia(
                        comment_id="x1",
                        media_id="m1",
                        username="lector1",
                        text="ARCHIVO! ¿Cuándo se construyó la Catedral de Murcia?",
                        timestamp_iso="2026-12-20T10:00:00+00:00",
                        like_count=9,
                    )
                ]
                res = minar_comentarios_audiencia(conn, coms)
                self.assertEqual(res["nuevos_leads_archivo"], 1)
                self.assertEqual(res["total_preguntas"], 1)
                res_dup = minar_comentarios_audiencia(conn, coms)
                self.assertEqual(res_dup["nuevos_leads_archivo"], 0)
            finally:
                conn.close()

        celdas = [
            CeldaGridIG(
                media_id=f"g{i}",
                modo_editorial=list(ModoEditorial)[i % 7],
                paleta_dominante=["sepia", "carmesi", "dorado"][i % 3],
                ancho_px=1080,
                alto_px=1920,
                tiene_titulo_en_zona_3_4=True,
                luminancia_media=0.45,
                fijada=i < 3,
            )
            for i in range(9)
        ]
        auditoria = auditar_grid_3x4(
            celdas,
            ["EMPIEZA AQUÍ", "SALZILLO", "COFRADÍAS", "HEMEROTECA", "LIBROS"],
        )
        self.assertTrue(auditoria["aprobado"])
        self.assertGreaterEqual(int(str(auditoria["score_escaparate"])), 90)

    def test_ejecutar_ciclo_ig_completo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            res = ejecutar_ciclo_ig(
                db_path=base / "estado.db",
                salida_dir=base / "out",
                ig_user_id="178414000",
                access_token="tok_test",
                transport=FakeMetaTransport(),
                highlights_actuales=["EMPIEZA AQUÍ", "SALZILLO"],
            )
            self.assertEqual(res["actualizaciones_bandit"], 1)
            self.assertTrue((base / "out" / "bandit_recomendacion.json").exists())
            self.assertTrue((base / "out" / "ig_embudo.json").exists())
            self.assertTrue((base / "out" / "ig_mineria_comentarios.json").exists())
            self.assertTrue((base / "out" / "ig_auditoria_grid.json").exists())


if __name__ == "__main__":
    unittest.main()