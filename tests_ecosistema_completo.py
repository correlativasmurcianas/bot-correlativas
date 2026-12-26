"""Archivo Nuevo #18 — Suite offline integral del ecosistema @lascorrelativasmurcianas.

Valida sin llamadas reales de red ni gasto de tokens IA:
- Contratos base, paleta real 15 cofradías, SSRF y Meta Graph API v27.0.
- Derechos unificados (`libro_derechos.py`) y cierre de lagunas (`salzillo_buscador_lagunas.py`).
- Catastro WFS/WMS cacheado (`salzillo_catastro_cache.py`).
- Buscador y editor efímero de videoteca (`videoteca_fuentes_y_buscador.py`, `videoteca_editor_identificador.py`).
- Hub Telegram Aceptar/Modificar/Rechazar (`telegram_aprobacion_hub.py`).
- Agentes independientes por plataforma (`agentes_especialistas_plataforma.py`).
- Facebook, Re-adaptación -14 LUFS, YouTube Shorts/Doc 16:9, TikTok, Threads, Monetización y Landing.

Compatible con Python 3.12+, Astral ty 1.0, ruff (F401,B,S) y tests_sistema.py.
"""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from agentes_especialistas_plataforma import (
    BanditHorariosPlataforma,
    PiezaBaseFuente,
    calcular_ucb_subformatos,
    evaluar_y_enviar_a_telegram,
    mediana_bayesiana,
)
from auditor_facebook_v2 import ejecutar_auditoria_facebook
from ecosistema_contratos import (
    IG_GRID_CROP_3_4,
    PALETA_COFRADIAS_MURCIA,
    ZONAS_SEGURAS,
    Plataforma,
    RespuestaHttp,
    inicializar_db_ecosistema,
    obtener_paleta_cofradia,
    url_publica_segura,
    validar_peticion_meta_v27,
)
from fb_publicador_aprobado import (
    piezas_desde_cola_reels,
    piezas_desde_libro_paginas,
    piezas_desde_salzillo_obras,
    preparar_propuestas_fb,
    publicar_aprobadas_facebook,
)
from landing_generador_static import construir_sitio_statico_pages
from libro_derechos import (
    clasificar_derechos_entrada,
    clasificar_derechos_video,
    exportar_dossier_permisos_md,
    generar_solicitudes_permiso_videos,
    identificar_titular_key,
)
from monetizacion_funnel import (
    calcular_metricas_funnel,
    exportar_suscriptores_csv,
    generar_secuencia_dm_y_email,
    procesar_webhook_kofi_o_stripe,
)
from repurpose_omnicanal import (
    construir_cmd_loudnorm_pass1,
    construir_plan_omnicanal,
    ejecutar_plan_omnicanal,
    parsear_loudnorm_pass1,
    verificar_zonas_seguras_texto,
)
from salzillo_buscador_lagunas import (
    _url_externa_segura,
    analizar_lagunas_cronologicas,
)
from salzillo_catastro_cache import (
    CatastroCacheClient,
    parsear_getfeatureinfo_ref_catastral,
    parsear_respuesta_wfs_parcela,
)
from telegram_aprobacion_hub import (
    TelegramAprobacionHub,
    listar_aprobadas_en_ventana,
    marcar_publicada,
)
from tiktok_threads_especialistas import (
    construir_hilo_editorial,
    construir_hook_tiktok,
    ejecutar_auditoria_threads,
    ejecutar_auditoria_tiktok,
    preparar_hilo_threads_con_agentes,
    preparar_tiktok_con_agentes,
    publicar_aprobadas_threads,
    publicar_aprobadas_tiktok,
)
from videoteca_editor_identificador import SegmentoCandidato, identificar_y_juzgar_clip
from videoteca_fuentes_y_buscador import (
    BuscadorVideotecas,
    obtener_cola_cronologica,
    persistir_hallazgos_sqlite,
)
from youtube_especialista_y_docs import (
    CapituloVideo,
    ejecutar_auditoria_youtube,
    preparar_documental_largo_y_enviar_telegram,
    preparar_short_youtube,
    publicar_aprobadas_youtube,
)

SAMPLE_WFS_GML = """<?xml version="1.0" encoding="UTF-8"?>
<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0"
  xmlns:cp="http://inspire.ec.europa.eu/schemas/cp/4.0"
  xmlns:gml="http://www.opengis.net/gml/3.2">
  <wfs:member>
    <cp:CadastralParcel>
      <cp:areaValue>142.5</cp:areaValue>
      <cp:nationalCadastralReference>30030A001000230000AB</cp:nationalCadastralReference>
      <cp:geometry>
        <gml:MultiSurface><gml:surfaceMember><gml:Polygon><gml:exterior><gml:LinearRing>
          <gml:posList>37.9860 -1.1342 37.9862 -1.1342 37.9862 -1.1340 37.9860 -1.1340 37.9860 -1.1342</gml:posList>
        </gml:LinearRing></gml:exterior></gml:Polygon></gml:surfaceMember></gml:MultiSurface>
      </cp:geometry>
    </cp:CadastralParcel>
  </wfs:member>
</wfs:FeatureCollection>
"""


class FakeCatastroHttp:
    def __init__(self) -> None:
        self.calls: int = 0

    def get_text(self, url: str, params: dict[str, str], timeout_s: float = 14.0) -> tuple[int, str]:
        del url, params, timeout_s
        self.calls += 1
        return 200, SAMPLE_WFS_GML


class FakeOmniHttp:
    """Simula Meta Graph v27, RTVE, Archive.org, Wikimedia, YouTube, TikTok y Threads."""

    def __init__(self) -> None:
        self.posts_enviados: list[tuple[str, dict[str, object]]] = []
        self.hace_72h = (datetime.now(timezone.utc) - timedelta(hours=72)).replace(microsecond=0).isoformat()

    def get_json(
        self,
        url: str,
        params: dict[str, str],
        headers: dict[str, str] | None = None,
        timeout_s: float = 20.0,
    ) -> RespuestaHttp:
        del headers, timeout_s
        if "rtve.es/api/videos.json" in url:
            return {
                "status": 200,
                "body": {
                    "page": {
                        "items": [
                            {
                                "id": "rtve_1948",
                                "longTitle": "Murcia y Salzillo (NO-DO 1948)",
                                "shortDescription": "Semana Santa de Murcia y pasos de Salzillo.",
                                "broadcastDate": "1948-01-01",
                                "duration": 660000,
                                "htmlUrl": "https://www.rtve.es/v/1948",
                                "programInfo": {"title": "NO-DO"},
                            },
                            {
                                "id": "rtve_cartagena",
                                "longTitle": "Procesión de Marrajos en Cartagena 1985",
                                "shortDescription": "Cartagena Semana Santa.",
                                "broadcastDate": "1985-04-04",
                                "duration": 180000,
                                "htmlUrl": "https://www.rtve.es/v/1985",
                                "programInfo": {"title": "Noticias"},
                            },
                        ]
                    }
                },
            }
        if "archive.org/advancedsearch.php" in url:
            return {
                "status": 200,
                "body": {
                    "response": {
                        "docs": [
                            {
                                "identifier": "murcia_1932_film",
                                "title": "Procesiones de Semana Santa de Murcia (1932)",
                                "year": 1932,
                                "description": "Salida en la ciudad de Murcia de los Coloraos.",
                                "licenseurl": "http://creativecommons.org/publicdomain/zero/1.0/",
                            }
                        ]
                    }
                },
            }
        if "archive.org/metadata/" in url:
            return {
                "status": 200,
                "body": {"files": [{"name": "murcia_1932.mp4", "width": 1280, "height": 720, "length": "45"}]},
            }
        if "commons.wikimedia.org" in url:
            return {"status": 200, "body": {"query": {"pages": {}}}}
        if "graph.facebook.com" in url and "/insights" in url:
            if "post_1" in url:
                return {"status": 200, "body": {"data": [{"name": "post_media_view", "values": [{"value": 2400}]}]}}
            return {
                "status": 200,
                "body": {
                    "data": [
                        {"name": "page_media_view", "values": [{"value": 15000}]},
                        {"name": "page_total_media_view_unique", "values": [{"value": 9800}]},
                        {"name": "page_post_engagements", "values": [{"value": 1100}]},
                        {"name": "page_follows", "values": [{"value": 640}]},
                    ]
                },
            }
        if "graph.facebook.com" in url and "/published_posts" in url:
            return {
                "status": 200,
                "body": {
                    "data": [
                        {
                            "id": "post_1",
                            "message": "Los Coloraos en el Puente Viejo (1954)",
                            "created_time": self.hace_72h,
                            "permalink_url": "https://facebook.com/reel/1",
                            "shares": {"count": 44},
                            "reactions": {"summary": {"total_count": 180}},
                            "comments": {"summary": {"total_count": 12}},
                        }
                    ]
                },
            }
        if "graph.facebook.com" in url and "/comments" in url:
            return {
                "status": 200,
                "body": {
                    "data": [
                        {
                            "id": "c_fb_1",
                            "from": {"name": "Antonio Murcia"},
                            "message": "ARCHIVO por favor, ¿qué año fue exactamente esa lluvia?",
                            "created_time": self.hace_72h,
                            "like_count": 5,
                        }
                    ]
                },
            }
        if "googleapis.com/youtube/v3/search" in url:
            return {
                "status": 200,
                "body": {
                    "items": [
                        {"id": {"videoId": "yt_1"}, "snippet": {"title": "Salzillo Murcia #Shorts", "publishedAt": self.hace_72h}}
                    ]
                },
            }
        if "googleapis.com/youtube/v3/videos" in url:
            return {
                "status": 200,
                "body": {
                    "items": [
                        {"id": "yt_1", "contentDetails": {"duration": "PT42S"}, "statistics": {"viewCount": "3100", "likeCount": "190", "commentCount": "14"}}
                    ]
                },
            }
        if "youtubeanalytics.googleapis.com" in url:
            return {
                "status": 200,
                "body": {"rows": [["yt_1", 3100, 1200, 31.0, 74.0, 19, 190, 28, 14]]},
            }
        if "graph.threads.net" in url and "/me/threads" in url:
            return {
                "status": 200,
                "body": {"data": [{"id": "th_1", "text": "Hilo Salzillo 1763", "timestamp": self.hace_72h}]},
            }
        if "graph.threads.net" in url and "/insights" in url:
            return {
                "status": 200,
                "body": {
                    "data": [
                        {"name": "views", "values": [{"value": 1800}]},
                        {"name": "likes", "values": [{"value": 75}]},
                        {"name": "replies", "values": [{"value": 16}]},
                        {"name": "reposts", "values": [{"value": 22}]},
                        {"name": "quotes", "values": [{"value": 5}]},
                    ]
                },
            }
        del params
        return {"status": 404, "body": {}}

    def post_json(
        self,
        url: str,
        payload: dict[str, object],
        headers: dict[str, str] | None = None,
        timeout_s: float = 25.0,
    ) -> RespuestaHttp:
        del headers, timeout_s
        self.posts_enviados.append((url, payload))
        if "open.tiktokapis.com/v2/video/list/" in url:
            ts_unix = int((datetime.now(timezone.utc) - timedelta(hours=72)).timestamp())
            return {
                "status": 200,
                "body": {
                    "data": {
                        "videos": [
                            {
                                "id": "tk_1",
                                "title": "Salzillo 1763",
                                "create_time": ts_unix,
                                "duration": 32,
                                "view_count": 4800,
                                "like_count": 310,
                                "comment_count": 24,
                                "share_count": 51,
                            }
                        ]
                    }
                },
            }
        if "open.tiktokapis.com/v2/post/publish/video/init/" in url:
            return {"status": 200, "body": {"data": {"publish_id": "pub_tk_99"}}}
        if "graph.threads.net" in url and url.endswith("/threads"):
            return {"status": 200, "body": {"id": f"crea_{len(self.posts_enviados)}"}}
        if "graph.threads.net" in url and url.endswith("/threads_publish"):
            return {"status": 200, "body": {"id": f"pub_{len(self.posts_enviados)}"}}
        return {"status": 200, "body": {"ok": True}}


class FakeTelegramTransport:
    """Simula envío de tarjeta y clic ACEPTAR del editor autorizado."""

    def __init__(self, chat_id: str, aprobacion_id_a_aprobar: str = "") -> None:
        self.chat_id = chat_id
        self.aid = aprobacion_id_a_aprobar
        self.llamadas: list[tuple[str, dict[str, object]]] = []

    def post_json(
        self,
        url: str,
        payload: dict[str, object],
        timeout_s: float = 20.0,
    ) -> tuple[int, dict[str, object]]:
        del timeout_s
        self.llamadas.append((url, payload))
        if url.endswith("/sendMessage"):
            return 200, {"ok": True, "result": {"message_id": 701}}
        if url.endswith("/getUpdates"):
            if not self.aid:
                return 200, {"ok": True, "result": []}
            return 200, {
                "ok": True,
                "result": [
                    {
                        "update_id": 100,
                        "callback_query": {
                            "id": "cb_ok",
                            "data": f"APROBAR:{self.aid}",
                            "message": {"message_id": 701, "chat": {"id": int(self.chat_id)}},
                        },
                    },
                    {
                        # Intento no autorizado de otro chat: debe ignorarse.
                        "update_id": 101,
                        "callback_query": {
                            "id": "cb_intruder",
                            "data": f"RECHAZAR:{self.aid}",
                            "message": {"message_id": 701, "chat": {"id": 999999}},
                        },
                    },
                ],
            }
        return 200, {"ok": True, "result": True}


class FakeIaComite:
    """Simula ia_comite.analizar_documento_multimotor para test offline."""

    def __init__(self, dictamen: str = "APROBADO") -> None:
        self.dictamen = dictamen

    def analizar_documento_multimotor(self, *args: Any, **kwargs: Any) -> dict[str, object]:
        del args, kwargs
        return {
            "es_util": True,
            "es_murcia_capital": True,
            "cofradia_key": "sangre",
            "anio_verificado": "1932",
            "paso_o_lugar": "Puente Viejo de Murcia",
            "hecho_verificado": "Salida procesional de los Coloraos en 1932.",
            "calidad_1_10": 8.5,
            "dictamen": self.dictamen,
            "hecho_corregido": "Salida procesional de los Coloraos documentada en 1932.",
        }


class TestEcosistemaCompleto(unittest.TestCase):
    def test_01_contratos_paleta_ssrf_y_v27(self) -> None:
        self.assertTrue(IG_GRID_CROP_3_4.validar())
        self.assertEqual(len(PALETA_COFRADIAS_MURCIA), 16)
        for plat, z in ZONAS_SEGURAS.items():
            with self.subTest(plat=plat.value):
                self.assertTrue(z.validar())
        pal = obtener_paleta_cofradia("Archicofradía de la Sangre (Coloraos)")
        self.assertEqual(pal.key, "sangre")
        self.assertEqual(pal.tunica_hex, "#B81D24")

        self.assertFalse(url_publica_segura("http://127.0.0.1/admin"))
        self.assertFalse(url_publica_segura("http://[::ffff:127.0.0.1]/"))
        self.assertFalse(url_publica_segura("http://metadata.google.internal/"))
        self.assertFalse(url_publica_segura("file:///etc/passwd"))
        self.assertTrue(url_publica_segura("https://archivo.carm.es/test"))

        with self.assertRaises(ValueError):
            validar_peticion_meta_v27("https://graph.facebook.com/v27.0/", {"ids": "1,2"})
        with self.assertRaises(ValueError):
            validar_peticion_meta_v27(
                "https://graph.facebook.com/v27.0/1/insights",
                {"metric": "page_impressions_unique"},
            )
        with self.assertRaises(ValueError):
            validar_peticion_meta_v27(
                "https://graph.facebook.com/v27.0/1/media",
                {"fields": "alias1:id,caption"},
            )
        validar_peticion_meta_v27(
            "https://graph.facebook.com/v27.0/1/insights",
            {"metric": "page_media_view,page_total_media_view_unique"},
        )

    def test_02_derechos_lagunas_y_catastro(self) -> None:
        self.assertEqual(
            clasificar_derechos_entrada({"periodico": "La Verdad", "anio": 1935}),
            "SOLO_CITA_TEXTO",
        )
        self.assertEqual(
            clasificar_derechos_entrada({"periodico": "Protocolos AGRM", "anio": 1763}),
            "DOMINIO_PUBLICO_OK",
        )
        self.assertEqual(
            identificar_titular_key({"periodico": "Publicación en línea", "archivo": "AMM_12"}),
            "AMM_CARMESI",
        )
        self.assertEqual(
            clasificar_derechos_video("rtve_noticias_murcia", "RTVE"),
            "LICENCIA_RTVE_NO_DO",
        )
        self.assertEqual(
            clasificar_derechos_video("internet_archive", "CC0 PublicDomain"),
            "DOMINIO_PUBLICO_OK",
        )

        self.assertFalse(_url_externa_segura("http://192.168.1.1/test"))
        self.assertIsNone(parsear_respuesta_wfs_parcela("<!DOCTYPE foo><x/>", 37.98, -1.13))
        lags = analizar_lagunas_cronologicas(
            docs_rows=[["k1", 1700]], props_rows=[], obras_rows=[], indice_rows=[]
        )
        self.assertTrue(any(lag["anio_fin"] == 1785 for lag in lags))

        sols_v = generar_solicitudes_permiso_videos(
            [
                {
                    "video_key": "v1",
                    "fuente": "rtve_noticias_murcia",
                    "id_externo": "rtve_1948",
                    "anio": 1948,
                    "titulo": "NO-DO Murcia",
                    "derechos_video": "LICENCIA_RTVE_NO_DO",
                    "url_ficha": "https://rtve.es/v/1",
                }
            ]
        )
        self.assertEqual(len(sols_v), 1)
        with tempfile.TemporaryDirectory() as tmp:
            md_path = Path(tmp) / "permisos.md"
            exportar_dossier_permisos_md(sols_v, str(md_path))
            self.assertTrue(md_path.is_file())

            http = FakeCatastroHttp()
            cat = CatastroCacheClient(db_path=Path(tmp) / "db.db", intervalo_min_s=0.0, transport=http)
            try:
                p1 = cat.consultar_parcela(37.9861, -1.1341, fecha_catastro_hist="2020-01-01")
                p2 = cat.consultar_parcela(37.9861, -1.1341, fecha_catastro_hist="2020-01-01")
                self.assertIsNotNone(p1)
                self.assertIsNotNone(p2)
                if p1 is None or p2 is None:
                    self.fail("Se esperaban ambas parcelas catastrales no nulas.")
                self.assertEqual(p1.ref_catastral, "30030A001000230000AB")
                self.assertTrue(p2.origen_cache)
                self.assertEqual(http.calls, 1)
            finally:
                cat.close()
        self.assertEqual(
            parsear_getfeatureinfo_ref_catastral("Referencia catastral: 4567801XH6046N"),
            "4567801XH6046N",
        )

    def test_03_videoteca_buscador_y_juez_identificador(self) -> None:
        http = FakeOmniHttp()
        buscador = BuscadorVideotecas(transport=http)
        hallazgos = buscador.ejecutar_barrido(
            misiones=(("anecdotas_hitos_archivo", ("Semana Santa Murcia",)),)
        )
        self.assertEqual(len(hallazgos), 2)
        # Orden estricto: 1932 antes que 1948; Cartagena rechazada.
        self.assertEqual(hallazgos[0].anio, 1932)
        self.assertEqual(hallazgos[0].duracion_s, 45)
        self.assertTrue(hallazgos[0].apto_descarga_auto())
        self.assertEqual(hallazgos[1].anio, 1948)
        self.assertFalse(hallazgos[1].apto_descarga_auto())

        with tempfile.TemporaryDirectory() as tmp:
            conn = inicializar_db_ecosistema(Path(tmp) / "db.db")
            try:
                self.assertEqual(persistir_hallazgos_sqlite(conn, hallazgos), 2)
                cola = obtener_cola_cronologica(conn, solo_descargables=True)
                self.assertEqual(len(cola), 1)
                self.assertEqual(cola[0]["anio"], 1932)
            finally:
                conn.close()

            col = Path(tmp) / "col.jpg"
            col.write_bytes(b"\xff\xd8\xff\xe0dummy_jpeg")
            seg = SegmentoCandidato(inicio_s=2.0, fin_s=14.0, luminancia=0.45, nitidez=0.30, ruta_collage=str(col))
            ver_ok = identificar_y_juzgar_clip(
                {"titulo": "Procesiones Murcia 1932", "anio": 1932, "fuente": "archive.org"},
                seg,
                ia_mod=FakeIaComite("APROBADO"),
            )
            self.assertIsNotNone(ver_ok)
            ver_bad = identificar_y_juzgar_clip(
                {"titulo": "Procesiones Murcia 1932", "anio": 1932, "fuente": "archive.org"},
                seg,
                ia_mod=FakeIaComite("RECHAZADO"),
            )
            self.assertIsNone(ver_bad)

    def test_04_telegram_hub_y_agentes_independientes(self) -> None:
        self.assertEqual(mediana_bayesiana([100.0], 40.0, c_peso=3), 55.0)
        ucb = calcular_ucb_subformatos({"REEL": [80.0, 90.0], "ALBUM": [40.0]})
        self.assertEqual(len(ucb), 2)

        with tempfile.TemporaryDirectory() as tmp:
            conn = inicializar_db_ecosistema(Path(tmp) / "db.db")
            try:
                # Bandit independiente por red + colisión horaria >= 12h.
                b_fb = BanditHorariosPlataforma(conn, Plataforma.FACEBOOK, seed=1)
                b_yt = BanditHorariosPlataforma(conn, Plataforma.YOUTUBE_LONG, seed=1)
                ahora = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)
                s_fb = b_fb.elegir_slot_optimo(ahora_utc=ahora)
                s_yt = b_yt.elegir_slot_optimo(ahora_utc=ahora)
                self.assertIn("facebook", s_fb.slot_key)
                self.assertIn("youtube_long", s_yt.slot_key)

                # Pieza con derechos insuficientes es bloqueada por el Auditor fail-closed.
                pieza_bad = PiezaBaseFuente(
                    origen_id="BAD_1",
                    origen_pestana="Libro_Paginas",
                    titulo="Foto protegida",
                    cofradia_o_tema="sangre",
                    fecha_doc="1980",
                    fuente_documental="La Verdad",
                    texto_base="Texto breve histórico de prueba sobre Murcia.",
                    derechos_uso="SOLO_CITA_TEXTO",
                    es_video=True,
                )
                res_bad = evaluar_y_enviar_a_telegram(conn, pieza_bad, Plataforma.FACEBOOK, ahora_utc=ahora)
                self.assertFalse(res_bad["aprobada_por_auditor"])

                # Pieza válida entra a Telegram.
                pieza_ok = PiezaBaseFuente(
                    origen_id="OK_1",
                    origen_pestana="Cola_Reels",
                    titulo="Coloraos en el Puente Viejo",
                    cofradia_o_tema="sangre",
                    fecha_doc="1954",
                    fuente_documental="Hemeroteca de Murcia",
                    texto_base="Crónica verificada de la Archicofradía de la Sangre cruzando el Puente Viejo de Murcia.",
                    derechos_uso="PROPIO_CEDIDO",
                    es_video=True,
                    duracion_s=35.0,
                    preview_url="https://drive.google.com/file/d/abc1234567890123/view",
                )
                res_ok = evaluar_y_enviar_a_telegram(conn, pieza_ok, Plataforma.FACEBOOK, ahora_utc=ahora)
                self.assertTrue(res_ok["aprobada_por_auditor"])
                self.assertTrue(res_ok["encolada_telegram"])
                aid = str(res_ok["aprobacion_id"])

                tg_tr = FakeTelegramTransport(chat_id="12345", aprobacion_id_a_aprobar=aid)
                hub = TelegramAprobacionHub(conn, "tok_tg", "12345", transport=tg_tr)
                enviados = hub.enviar_pendientes_revision()
                self.assertEqual(enviados, [aid])
                resp_tg = hub.sincronizar_respuestas_telegram()
                self.assertEqual(resp_tg["aprobadas"], 1)
                self.assertEqual(resp_tg["rechazadas"], 0)  # chat intruso 999999 ignorado

                # Antes de su franja óptima no se libera; al llegar su hora sí se libera.
                antes = listar_aprobadas_en_ventana(conn, "facebook", ahora_utc=ahora)
                self.assertEqual(len(antes), 0)
                en_hora = listar_aprobadas_en_ventana(
                    conn, "facebook", ahora_utc=ahora + timedelta(days=8)
                )
                self.assertEqual(len(en_hora), 1)
                marcar_publicada(conn, aid, url_publicada="https://facebook.com/reel/1")
            finally:
                conn.close()

    def test_05_facebook_repurpose_youtube_tiktok_threads(self) -> None:
        http = FakeOmniHttp()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            db = base / "eco.db"
            aud_fb = ejecutar_auditoria_facebook(db, base / "out", "1001", "tok_fb", transport=http)
            self.assertEqual(aud_fb["page_media_view_28d"], 15000)
            self.assertEqual(aud_fb["nuevos_leads_archivo"], 1)

            aud_yt = ejecutar_auditoria_youtube(db, base / "out", "tok_yt", transport=http)
            self.assertEqual(aud_yt["horas_visualizacion_90d"], 20.0)

            aud_tk = ejecutar_auditoria_tiktok(db, base / "out", "tok_tk", post_transport=http)
            self.assertEqual(aud_tk["videos_analizados"], 1)

            aud_th = ejecutar_auditoria_threads(db, base / "out", "tok_th", get_transport=http)
            self.assertEqual(aud_th["threads_analizados"], 1)

            # Adaptadores de filas reales + dry_run.
            p_reels = piezas_desde_cola_reels(
                [["R1", "REEL", "Coloraos", "La Verdad", "1954", "", "Resumen", "[]", "[]", "https://drive.google.com/file/d/abc1234567890123/view"]]
            )
            p_lib = piezas_desde_libro_paginas(
                [["L1", "sangre", "Sangre", 1, "1954-04-14", "1954", 1954, "Tit", "Texto verificado", "[]", "{}", "", "https://img", "La Verdad", "arch", "", "", "", "", "APROBADA", "", "[]", "SOLO_CITA_TEXTO"]]
            )
            p_sal = piezas_desde_salzillo_obras(
                [["1763", "14/03/1763", "NOT,2418", "Francisco Salzillo", "Santa Cena", "Jesús", "Murcia", "3000 rs"]]
            )
            self.assertEqual(len(p_reels), 1)
            self.assertEqual(p_lib[0].imagen_url, "")  # protege imagen sin derechos
            self.assertEqual(len(p_sal), 1)

            conn = inicializar_db_ecosistema(db)
            try:
                prep_fb = preparar_propuestas_fb(conn, p_sal, max_propuestas=1)
                self.assertEqual(len(prep_fb), 1)

                # Short >60s rechazado; documental 8-15 min aprobado hacia Telegram.
                sh_bad = preparar_short_youtube(
                    conn,
                    PiezaBaseFuente("S1", "Cola_Reels", "Largo", "jesus", "1763", "AGRM", "Texto", "DOMINIO_PUBLICO_OK", True, 65.0),
                )
                self.assertFalse(sh_bad["aprobada_por_auditor"])

                caps = [
                    CapituloVideo("Cap 1", "c1.mp4", 190.0, "jesus", "AGRM"),
                    CapituloVideo("Cap 2", "c2.mp4", 200.0, "sangre", "AMM"),
                    CapituloVideo("Cap 3", "c3.mp4", 180.0, "perdon", "BRMU"),
                ]
                doc = preparar_documental_largo_y_enviar_telegram(
                    conn, "Murcia Barroca", "Documental histórico.", caps, base / "yt", banda_sonora_mp3=Path("bgm.mp3")
                )
                self.assertEqual(doc["duracion_total_s"], 570.0)
                cmd_ff = doc["comando_ffmpeg"]
                if not isinstance(cmd_ff, list):
                    self.fail("comando_ffmpeg debe ser una lista.")
                self.assertIn("sidechaincompress", " ".join(str(x) for x in cmd_ff))

                # Verifica que la ruta local MP4 se conserve en SQLite para YouTube.
                doc_row = conn.execute(
                    "SELECT preview_url, payload_json FROM telegram_aprobaciones WHERE aprobacion_id = ?",
                    (str(doc["aprobacion_id"]),),
                ).fetchone()
                self.assertIsNotNone(doc_row)
                if doc_row is not None:
                    self.assertTrue(str(doc_row["preview_url"]).endswith("doc_murcia_16_9.mp4"))
                    self.assertIn("doc_murcia_16_9.mp4", str(doc_row["payload_json"]))

                tk_hook = construir_hook_tiktok("Santa Cena", "Salzillo", "1763")
                self.assertLessEqual(len(tk_hook), 52)
                tk_res = preparar_tiktok_con_agentes(conn, p_reels[0])
                self.assertTrue(tk_res["aprobada_por_auditor"])
                tk_payload = tk_res.get("payload")
                if isinstance(tk_payload, dict):
                    self.assertTrue(bool(tk_payload.get("es_video")))

                hilo_th = construir_hilo_editorial(
                    "Protocolo 1763",
                    " ".join(["documento"] * 80),
                    "AGRM",
                    red="threads",
                    derechos_uso="DOMINIO_PUBLICO_OK",
                    imagenes_hd=["https://archivo.carm.es/f1.jpg"],
                )
                self.assertTrue(all(len(p.texto) <= 500 for p in hilo_th))
                self.assertEqual(hilo_th[0].imagen_url, "https://archivo.carm.es/f1.jpg")
                self.assertTrue(preparar_hilo_threads_con_agentes(conn, p_sal[0])["aprobada_por_auditor"])

                # Simula aprobación de las piezas y ejecuta dry_run publicadores.
                conn.execute("UPDATE telegram_aprobaciones SET estado = 'APROBADA'")
                conn.commit()
                futuro = datetime.now(timezone.utc) + timedelta(days=10)
                self.assertGreaterEqual(len(publicar_aprobadas_facebook(conn, dry_run=True, ahora_utc=futuro)), 1)
                self.assertGreaterEqual(len(publicar_aprobadas_youtube(conn, dry_run=True, ahora_utc=futuro)), 1)
                self.assertGreaterEqual(len(publicar_aprobadas_tiktok(conn, "tok", dry_run=True, ahora_utc=futuro)), 1)
                self.assertGreaterEqual(len(publicar_aprobadas_threads(conn, "u", "tok", dry_run=True, ahora_utc=futuro)), 1)
            finally:
                conn.close()

            # Repurpose multi-aspecto + -14 LUFS.
            cmd1 = construir_cmd_loudnorm_pass1(Path("m.mp4"))
            self.assertIn("print_format=json", " ".join(cmd1))
            stats = parsear_loudnorm_pass1(
                '{"input_i":"-18.0","input_tp":"-2.0","input_lra":"6.0","input_thresh":"-28.0","target_offset":"0.1"}'
            )
            planes = construir_plan_omnicanal(
                Path("m.mp4"), base / "rep", "pieza1", loudnorm_stats=stats, hook_tiktok="SALZILLO 1763"
            )
            self.assertEqual(len(planes), 8)
            self.assertTrue(verificar_zonas_seguras_texto(Plataforma.TIKTOK, 90, 260, 700, 400))
            res_rep = ejecutar_plan_omnicanal(
                Path("m.mp4"), base / "rep", "pieza1", dry_run=True, manifiesto_path=base / "rep_m.json"
            )
            self.assertEqual(res_rep["total_variantes"], 8)

    def test_06_monetizacion_funnel_y_landing_pages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            conn = inicializar_db_ecosistema(base / "db.db")
            try:
                with self.assertRaises(PermissionError):
                    procesar_webhook_kofi_o_stripe(
                        conn,
                        {"verification_token": "malo", "email": "a@b.es", "amount": "5.00"},
                        origen_pasarela="kofi",
                        token_esperado="secreto_real",  # noqa: S106
                    )
                res_k = procesar_webhook_kofi_o_stripe(
                    conn,
                    {
                        "verification_token": "secreto_real",
                        "kofi_transaction_id": "tx_1",
                        "email": "lector@murcia.es",
                        "from_name": "Lector Murcia",
                        "amount": "34.90",
                        "producto_id": "libro2_salzillo_fisico",
                        "utm_source": "facebook",
                    },
                    origen_pasarela="kofi",
                    token_esperado="secreto_real",  # noqa: S106
                )
                self.assertTrue(res_k["nuevo"])
                # Idempotencia ante reenvío del mismo webhook.
                res_dup = procesar_webhook_kofi_o_stripe(
                    conn,
                    {
                        "verification_token": "secreto_real",
                        "kofi_transaction_id": "tx_1",
                        "email": "lector@murcia.es",
                        "amount": "34.90",
                    },
                    origen_pasarela="kofi",
                    token_esperado="secreto_real",  # noqa: S106
                )
                self.assertFalse(res_dup["nuevo"])
                self.assertEqual(exportar_suscriptores_csv(conn, base / "subs.csv"), 1)
                kpi = calcular_metricas_funnel(conn)
                self.assertEqual(kpi["ingresos_totales_eur"], 34.9)
                self.assertEqual(kpi["ventas_preventa_fisica"], 1)
            finally:
                conn.close()

            sec = generar_secuencia_dm_y_email("lector_ig", landing_base_url="https://ejemplo.github.io")
            self.assertIn("utm_source=instagram", sec["dm_inmediato"])

            mapa_fake = base / "mapa_salzillo_xviii.html"
            mapa_fake.write_text("<html><body>Mapa</body></html>", encoding="utf-8")
            land = construir_sitio_statico_pages(
                base / "docs",
                landing_base_url="https://correlativas.github.io",
                mapa_salzillo_origen=mapa_fake,
                manifiesto_path=base / "land.json",
            )
            self.assertTrue(land["tiene_mapa_salzillo"])
            self.assertTrue((base / "docs" / "index.html").is_file())
            self.assertTrue((base / "docs" / "mapa_salzillo_xviii.html").is_file())
            self.assertTrue((base / "docs" / "sitemap.xml").is_file())


if __name__ == "__main__":
    unittest.main()