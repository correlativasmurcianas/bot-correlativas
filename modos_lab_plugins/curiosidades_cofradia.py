from __future__ import annotations

import re
from typing import Any
import unicodedata

from PIL import Image

import herramientas_lab as hl

MODO_ID = "CURIOSIDADES_COFRADIA"
MODO_META = {
    "nombre": "🎭 Curiosidades Cofrades Murcia",
    "descripcion": "Estilo infográfico viral con paletas oficiales de las 15 cofradías, nazarenos y tronos vectoriales, barra segmentada, contadores animados y pantalla interactiva final.",
    "estilo": "curiosidades_cofradia",
    "prioridad": 12,
}

PALETAS_COFRADIAS_MURCIA: dict[str, dict[str, str]] = {
    "amparo": {"tunica": "#1E4D8C", "acento": "#D4B062", "fondo": "#0F1B2E"},
    "fe": {"tunica": "#6B4226", "acento": "#C8A35A", "fondo": "#1C130D"},
    "caridad": {"tunica": "#8C1D2C", "acento": "#D4AF5F", "fondo": "#1E0E11"},
    "esperanza": {"tunica": "#1F6B43", "acento": "#D4B062", "fondo": "#0F2117"},
    "perdon": {"tunica": "#9E1F63", "acento": "#D9B86C", "fondo": "#210E18"},
    "salud": {"tunica": "#B32428", "acento": "#D4B062", "fondo": "#1E1214"},
    "rescate": {"tunica": "#5A2D82", "acento": "#F2EFE9", "fondo": "#170F21"},
    "sangre": {"tunica": "#B81D24", "acento": "#D8B362", "fondo": "#220D0F"},
    "refugio": {"tunica": "#1B191E", "acento": "#5C3478", "fondo": "#0E0D11"},
    "jesus": {"tunica": "#4B2668", "acento": "#D4B062", "fondo": "#160E1F"},
    "misericordia": {"tunica": "#8A1C2A", "acento": "#D4B062", "fondo": "#1A0D10"},
    "servitas": {"tunica": "#3B7EB8", "acento": "#D4B062", "fondo": "#101A24"},
    "sepulcro": {"tunica": "#161618", "acento": "#C8A35A", "fondo": "#0B0B0D"},
    "yacente": {"tunica": "#F4F1EA", "acento": "#B8974E", "fondo": "#1B1916"},
    "resucitado": {"tunica": "#F4F1EA", "acento": "#C8A35A", "fondo": "#1E1912"},
    "otros": {"tunica": "#6A1B1A", "acento": "#C8A35A", "fondo": "#1B1512"},
}


def _norm(txt: str) -> str:
    s = unicodedata.normalize("NFD", str(txt or ""))
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower().strip()


def _resolver_paleta(cofradia_raw: str) -> tuple[str, dict[str, str]]:
    t = _norm(cofradia_raw)
    reglas: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("yacente", ("yacente", "soledad", "san juan de dios")),
        ("sepulcro", ("sepulcro", "santo entierro")),
        ("servitas", ("servitas", "angustias")),
        ("misericordia", ("misericordia", "san esteban")),
        ("resucitado", ("resucitado", "resurreccion")),
        ("amparo", ("amparo", "san nicolas")),
        ("fe", ("capuchino", "de la fe")),
        ("caridad", ("caridad",)),
        ("esperanza", ("esperanza", "san pedro")),
        ("perdon", ("perdon", "antolin")),
        ("salud", ("de la salud", "cristo de la salud")),
        ("rescate", ("rescate", "san juan")),
        ("sangre", ("sangre", "colorao", "colorados")),
        ("refugio", ("refugio", "silencio")),
        ("jesus", ("salzillo", "jesus", "moraos", "nazareno")),
    )
    for key, pats in reglas:
        if any(p in t for p in pats):
            return key, PALETAS_COFRADIAS_MURCIA[key]
    return "otros", PALETAS_COFRADIAS_MURCIA["otros"]


def _extraer_numero_contador(texto: str) -> tuple[int | None, str]:
    # Busca números como "100 vecinos", "9 pasos", "50 años"
    m_num = re.search(r"\b(\d{1,4})\s+([a-zA-ZáéíóúÁÉÍÓÚñÑ]{3,15})\b", texto)
    if m_num:
        val = int(m_num.group(1))
        unidad = m_num.group(2).upper()
        if 2 <= val <= 2500 and unidad not in ("HORAS", "MINUTOS", "DIAS", "DE"):
            return val, unidad
    return None, ""


def _determinar_icono(texto: str) -> str:
    t = _norm(texto)
    if any(k in t for k in ("cama", "yacente", "lecho", "mortaja", "sepulcro")):
        return "cama"
    if any(k in t for k in ("estante", "nazareno", "cabo de andas", "capuz", "enaguas", "sena")):
        return "estantes"
    if any(k in t for k in ("paso", "trono", "talla", "escultura", "salzillo", "cruz")):
        return "paso"
    return "general"


def _generar_curiosidades(
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    laminas_texto: list[Any],
    texto_locucion: str,
) -> list[dict[str, Any]]:
    curiosidades: list[dict[str, Any]] = []

    # 1. Si vienen láminas estructuradas desde Sheets / Cola_Reels
    for idx, lt in enumerate(laminas_texto or [], start=1):
        if not isinstance(lt, dict):
            continue
        tit = str(lt.get("titulo") or f"Curiosidad {idx}").strip()
        cpo = str(lt.get("cuerpo") or "").strip()
        if not cpo:
            continue

        num_cnt, unid_cnt = _extraer_numero_contador(cpo)
        icono = _determinar_icono(f"{tit} {cpo}")

        # Genera badge conciso
        badge = ""
        m_hora = re.search(r"\b(\d{1,2}:\d{2})\b", cpo)
        if m_hora:
            badge = f"HORARIO · {m_hora.group(1)}"
        elif fecha_doc and fecha_doc.strip() != "1900":
            badge = f"ARCHIVO · {fecha_doc.strip()}"
        else:
            badge = tit[:28].upper()

        curiosidades.append({
            "numero": idx,
            "titulo": tit[:50],
            "cuerpo": cpo[:220],
            "badgeTexto": badge,
            "numeroContadorFinal": num_cnt,
            "unidadContador": unid_cnt,
            "iconoTipo": icono,
        })
        if len(curiosidades) >= 5:
            break

    # 2. Fallback si no hay láminas o solo hay 1: dividir locución en oraciones
    if len(curiosidades) < 2 and texto_locucion:
        oraciones = [
            s.strip()
            for s in re.split(r"[.!?\n]+", texto_locucion)
            if len(s.strip()) >= 24
        ]
        for idx, ora in enumerate(oraciones[:4], start=len(curiosidades) + 1):
            num_cnt, unid_cnt = _extraer_numero_contador(ora)
            icono = _determinar_icono(ora)
            tit_ora = ora[:42].rsplit(" ", 1)[0] + "…"
            curiosidades.append({
                "numero": idx,
                "titulo": tit_ora,
                "cuerpo": ora[:220],
                "badgeTexto": cofradia[:26].upper(),
                "numeroContadorFinal": num_cnt,
                "unidadContador": unid_cnt,
                "iconoTipo": icono,
            })

    # 3. Garantía mínima: al menos 3 items bien formados
    if not curiosidades:
        curiosidades = [
            {
                "numero": 1,
                "titulo": f"El Origen de {cofradia[:30]}",
                "cuerpo": f"Tradición documental conservada en las crónicas de {periodico}.",
                "badgeTexto": "ARCHIVO HISTÓRICO",
                "iconoTipo": "paso",
            },
            {
                "numero": 2,
                "titulo": "Estantes y Túnicas Tradicionales",
                "cuerpo": "El color característico y la vestimenta propia de Murcia capital.",
                "badgeTexto": "IDENTIDAD MURCIANA",
                "iconoTipo": "estantes",
            },
            {
                "numero": 3,
                "titulo": f"Memoria de {fecha_doc or 'Murcia'}",
                "cuerpo": "Hechos singulares rescatados de la prensa y actas históricas.",
                "badgeTexto": f"AÑO {fecha_doc or 'HISTÓRICO'}",
                "iconoTipo": "general",
            },
        ]
    return curiosidades[:5]


def construir(
    tmp_dir: str,
    orig_img: Image.Image | None,
    lamina_imgs: list[Any],
    logo_img: Image.Image | None,
    escudo_img: Image.Image | None,
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    texto_locucion: str,
    laminas_texto: list[Any],
    path_mp3: str,
    path_srt: str,
    path_ass: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
    **kwargs: Any,
) -> str:
    dur_efectiva = max(float(dur_audio or 0.0), 15.0)
    cof_key, paleta = _resolver_paleta(cofradia)
    curiosidades = _extraer_curiosidades(cofradia, periodico, fecha_doc, laminas_texto, texto_locucion)

    return hl.renderizar_con_remotion_lab(
        tmp_dir=tmp_dir,
        estilo="curiosidades_cofradia",
        orig_img=orig_img,
        lamina_imgs=lamina_imgs,
        logo_img=logo_img,
        escudo_img=escudo_img,
        cofradia=cofradia,
        periodico=periodico,
        fecha_doc=fecha_doc,
        laminas_texto=laminas_texto,
        path_mp3=path_mp3,
        path_srt=path_srt,
        dur_audio=dur_efectiva,
        audio_marcha=audio_marcha,
        marcha_start=marcha_start,
        out_mp4=out_mp4,
        # Argumentos para el nuevo modo CuriosidadesCofrades
        composicion_id="CuriosidadesCofrades",
        cofradiaKey=cof_key,
        colorTunica=paleta["tunica"],
        colorAcento=paleta["acento"],
        colorFondo=paleta["fondo"],
        curiosidades=curiosidades,
        preguntaFinal="¿Cuál te ha sorprendido más?",
        ctaTexto="Cuéntamelo en comentarios ✍️",
    )


construir_curiosidades_cofradia = construir