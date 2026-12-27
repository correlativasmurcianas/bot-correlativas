"""Motor único de derechos, licencias y cartas formales (Libros + Videoteca + Redes).

Reemplazo completo y retrocompatible con `libro_builder.py` y `libro_maquetador_typst.py`.
Actúa como fuente única de verdad legal (TRLPI RDL 1/1996, art. 32 derecho de cita y
gestión de autorizaciones ante AGRM, BRMU, AMM, prensa, RTVE/NO-DO, Filmoteca Regional,
Fundación Integra / Cine Patrimonio Digital y canales de YouTube).

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore), ruff y tests_sistema.py.
Cero tokens IA consumidos.
"""

from __future__ import annotations

import hashlib
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    TZ_ES: timezone | ZoneInfo = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

LIBRO_AUTOR = os.environ.get("LIBRO_AUTOR", "Las Correlativas Murcianas").strip()
LIBRO_TITULO_OBRA = os.environ.get(
    "LIBRO_TITULO_OBRA",
    "Libro de la Historia de la Semana Santa de Murcia",
).strip()
LIBRO_TIRADA = os.environ.get(
    "LIBRO_TIRADA",
    "[indicar tirada prevista, ej. 500 ejemplares]",
).strip()
LIBRO_EMAIL_RESPUESTA = os.environ.get(
    "LIBRO_EMAIL_RESPUESTA",
    "[tu correo de contacto]",
).strip()

ESTADOS_DERECHOS_GRAFICOS_OK: frozenset[str] = frozenset(
    {
        "DOMINIO_PUBLICO_OK",
        "AUTORIZADO_ARCHIVO",
        "PROPIO_CEDIDO",
    }
)

ESTADOS_DERECHOS_VIDEO_MONETIZABLE: frozenset[str] = frozenset(
    {
        "DOMINIO_PUBLICO_OK",
        "CC_BY_OK",
        "AUTORIZADO_ARCHIVO",
        "PROPIO_CEDIDO",
    }
)

_REGEX_PRENSA_COMERCIAL = re.compile(
    r"\b(?:la\s+verdad|la\s+opini[oó]n|hoja\s+del\s+lunes|diario\s+l[ií]nea|"
    r"l[ií]nea\s+(?:de\s+)?murcia|murcia\s+20|abc|el\s+mundo|el\s+pa[ií]s)\b",
    re.IGNORECASE,
)
_REGEX_DIARIO_LINEA = re.compile(
    r"\b(?:diario\s+l[ií]nea|peri[oó]dico\s+l[ií]nea|fondo\s+l[ií]nea|linea-\d{4}|l[ií]nea_\d{4})\b",
    re.IGNORECASE,
)
_REGEX_ARCHIVO_PUBLICO_HIST = re.compile(
    r"\b(?:actas?\s+capitulares?|protocolos?|ahpm|amm|archivo\s+municipal|"
    r"carmes[ií]|agrm|archivo\s+general)\b",
    re.IGNORECASE,
)
_REGEX_HEMEROTECA_HISTORICA = re.compile(
    r"\b(?:el\s+segura|correo\s+murciano|heraldo\s+de\s+murcia|la\s+paz|"
    r"diario\s+de\s+murcia|el\s+tiempo|el\s+liberal|provincias\s+de\s+levante)\b",
    re.IGNORECASE,
)

_CANALES_OFICIALES: dict[str, dict[str, object]] = {
    "AGRM": {
        "nombre": "Archivo General de la Región de Murcia (AGRM)",
        "email": "archivo.general@carm.es",
        "portal": "https://archivogeneral.carm.es (Procedimiento electrónico 371 — Sede CARM)",
        "tipo": "AUTORIZACION_PUBLICACION_ARCHIVO",
        "requiere_tramite": True,
    },
    "BRMU_HEMEROTECA": {
        "nombre": "Biblioteca Regional de Murcia — Hemeroteca",
        "email": "hemeroteca-brmu@listas.carm.es",
        "portal": "https://bibliotecaregional.carm.es",
        "tipo": "CONSULTA_REPRODUCCION_HEMEROTECA",
        "requiere_tramite": True,
    },
    "AMM_CARMESI": {
        "nombre": "Archivo Municipal de Murcia (Palacio Almudí) / Proyecto Carmesí",
        "email": "",
        "portal": "https://www.archivodemurcia.es / https://www.regmurcia.com (Fundación Integra)",
        "tipo": "AUTORIZACION_PUBLICACION_ARCHIVO",
        "requiere_tramite": True,
    },
    "COLEGIO_PERIODISTAS_HOJA_LUNES": {
        "nombre": "Colegio Oficial de Periodistas / Asociación de la Prensa de la Región de Murcia (Hoja del Lunes)",
        "email": "",
        "portal": "https://periodistasrm.es",
        "tipo": "LICENCIA_EDITORIAL_PRENSA",
        "requiere_tramite": True,
    },
    "LA_VERDAD": {
        "nombre": "La Verdad de Murcia (Grupo Vocento) — Archivo / Derechos",
        "email": "",
        "portal": "https://www.laverdad.es (Aviso legal / Contacto)",
        "tipo": "LICENCIA_EDITORIAL_PRENSA",
        "requiere_tramite": True,
    },
    "LA_OPINION": {
        "nombre": "La Opinión de Murcia (Prensa Ibérica) — Archivo / Derechos",
        "email": "",
        "portal": "https://www.laopiniondemurcia.es (Contacto / Aviso legal)",
        "tipo": "LICENCIA_EDITORIAL_PRENSA",
        "requiere_tramite": True,
    },
    "LINEA_PRENSA": {
        "nombre": "Fondo Histórico Diario Línea / Prensa Antigua de Murcia (titularidad sucesoria / archivo)",
        "email": "archivo.general@carm.es",
        "portal": "https://www.archivodemurcia.es / https://archivogeneral.carm.es",
        "tipo": "VERIFICACION_TITULARIDAD_PRENSA",
        "requiere_tramite": True,
    },
    "FOTOTECA_COFRADIA": {
        "nombre": "Archivo Fotográfico / Cofradías y Fotógrafos Particulares",
        "email": "",
        "portal": "Contacto directo con hermandad o autor/herederos",
        "tipo": "CESION_DERECHOS_IMAGEN",
        "requiere_tramite": True,
    },
    "RTVE_NODO": {
        "nombre": "RTVE Archivo (Noticias de Murcia / NO-DO / Filmoteca Española)",
        "email": "",
        "portal": "https://www.rtve.es/filmoteca/ / Servicios Comerciales RTVE Archivo",
        "tipo": "LICENCIA_AUDIOVISUAL_RTVE",
        "requiere_tramite": True,
    },
    "FILMOTECA_REGIONAL_MURCIA": {
        "nombre": "Filmoteca Regional de Murcia Francisco Rabal (ICA)",
        "email": "",
        "portal": "https://www.filmotecaregiondemurcia.com",
        "tipo": "LICENCIA_AUDIOVISUAL_ARCHIVO",
        "requiere_tramite": True,
    },
    "FUNDACION_INTEGRA_MEDIATECA": {
        "nombre": "Fundación Integra — Mediateca RegMurcia / Cine Patrimonio Digital",
        "email": "",
        "portal": "https://cine.patrimonio.digital / https://mediateca.regmurcia.com",
        "tipo": "VERIFICACION_LICENCIA_AUDIOVISUAL",
        "requiere_tramite": True,
    },
    "YOUTUBE_CREATOR": {
        "nombre": "Canales y Creadores de Archivo en YouTube",
        "email": "",
        "portal": "Contacto en la pestaña Información del canal o mensaje en la ficha del vídeo",
        "tipo": "LICENCIA_AUDIOVISUAL_YOUTUBE",
        "requiere_tramite": True,
    },
}


def _limpiar_texto(txt: object) -> str:
    norm = unicodedata.normalize("NFD", str(txt or ""))
    return "".join(c for c in norm if unicodedata.category(c) != "Mn").lower().strip()


def _anio_seguro(valor: object) -> int:
    if isinstance(valor, bool):
        return 0
    if isinstance(valor, (int, float)):
        return int(valor)
    m = re.search(r"\b(14\d{2}|15\d{2}|16\d{2}|17\d{2}|18\d{2}|19\d{2}|20[0-2]\d)\b", str(valor or ""))
    return int(m.group(1)) if m is not None else 0


def clasificar_derechos_entrada(ent: dict[str, object]) -> str:
    """Devuelve DOMINIO_PUBLICO_OK | AUTORIZADO_ARCHIVO | PROPIO_CEDIDO | SOLO_CITA_TEXTO.

    Fuente única de verdad compartida por libro_builder, libro_maquetador_typst y redes.
    """
    exp = str(ent.get("derechos_uso") or "").strip().upper()
    if exp in ESTADOS_DERECHOS_GRAFICOS_OK or exp == "SOLO_CITA_TEXTO":
        return exp

    per_raw = str(ent.get("periodico") or "")
    per_clean = _limpiar_texto(per_raw)
    anio = _anio_seguro(ent.get("anio") or ent.get("fecha_doc") or ent.get("fecha_historica"))

    if _REGEX_PRENSA_COMERCIAL.search(per_clean) or _REGEX_DIARIO_LINEA.search(per_clean):
        return "SOLO_CITA_TEXTO"

    if _REGEX_ARCHIVO_PUBLICO_HIST.search(per_clean) and (anio == 0 or anio <= 1945):
        return "DOMINIO_PUBLICO_OK"

    if 1400 <= anio <= 1925:
        return "DOMINIO_PUBLICO_OK"

    if 1926 <= anio <= 1945 and _REGEX_HEMEROTECA_HISTORICA.search(per_clean):
        tiene_autor_firmado = bool(str(ent.get("autor_firma") or "").strip())
        return "SOLO_CITA_TEXTO" if tiene_autor_firmado else "DOMINIO_PUBLICO_OK"

    return "SOLO_CITA_TEXTO"


def permite_reproduccion_grafica(ent: dict[str, object]) -> bool:
    """True si la pieza admite reproducir recorte/foto en libro o redes."""
    return clasificar_derechos_entrada(ent) in ESTADOS_DERECHOS_GRAFICOS_OK


def clasificar_derechos_video(fuente: str, licencia_raw: str) -> str:
    """Clasifica derechos de videografía histórica antes de descarga o monetización."""
    f_low = _limpiar_texto(fuente)
    l_low = _limpiar_texto(licencia_raw)

    if any(k in l_low for k in ("autorizado", "cesion expresa", "permiso concedido")):
        return "AUTORIZADO_ARCHIVO"
    if any(k in l_low for k in ("propio", "rodaje propio", "cedido")):
        return "PROPIO_CEDIDO"
    if any(k in l_low for k in ("publicdomain", "public domain", "zero/1.0", "cc0", "pdm")):
        return "DOMINIO_PUBLICO_OK"
    if any(k in l_low for k in ("creativecommons.org/licenses/by", "cc-by", "cc by", "creative commons attribution")):
        if "nc" not in l_low and "nd" not in l_low:
            return "CC_BY_OK"
    if "rtve" in f_low or "no-do" in f_low or "nodo" in f_low:
        return "LICENCIA_RTVE_NO_DO"
    if "filmoteca" in f_low:
        return "LICENCIA_FILMOTECA"
    if "mediateca" in f_low or "integra" in f_low or "cine" in f_low or "patrimonio" in f_low:
        return "VERIFICAR_LICENCIA_INTEGRA"
    if "youtube" in f_low:
        return "SOLICITAR_CESION"
    return "REFERENCIA_EXTERNA"


def permite_monetizacion_video(derechos_video: str) -> bool:
    """True si el clip es apto para edición/monetización sin riesgo de strike YPP/Meta."""
    return derechos_video.strip().upper() in ESTADOS_DERECHOS_VIDEO_MONETIZABLE


def identificar_titular_key(ent: dict[str, object]) -> str:
    """Asigna clave de titular/archivo evitando falsos positivos como 'en línea'."""
    per = _limpiar_texto(ent.get("periodico") or "")
    arch = _limpiar_texto(ent.get("archivo") or "")
    todo = f"{per} {arch}"

    if "la verdad" in todo or "laverdad-" in todo:
        return "LA_VERDAD"
    if "la opinion" in todo or "laopinion" in todo:
        return "LA_OPINION"
    if "hoja del lunes" in todo or "hoja-del-lunes" in todo:
        return "COLEGIO_PERIODISTAS_HOJA_LUNES"
    if _REGEX_DIARIO_LINEA.search(todo) or re.fullmatch(r"linea", per):
        return "LINEA_PRENSA"
    if any(x in todo for x in ("protocolos", "ahpm", "jta-", "sdpan-", "agrm", "archivo general")):
        return "AGRM"
    if any(x in todo for x in ("actas capitulares", "amm", "archivo municipal", "carmesi", "regmurcia")):
        return "AMM_CARMESI"
    if _REGEX_HEMEROTECA_HISTORICA.search(todo):
        return "BRMU_HEMEROTECA"
    return "AMM_CARMESI"


def _identificar_titular_video(fuente: str) -> str:
    f = _limpiar_texto(fuente)
    if "rtve" in f or "nodo" in f or "no-do" in f:
        return "RTVE_NODO"
    if "filmoteca" in f:
        return "FILMOTECA_REGIONAL_MURCIA"
    if "mediateca" in f or "integra" in f or "cine" in f or "patrimonio" in f:
        return "FUNDACION_INTEGRA_MEDIATECA"
    if "youtube" in f:
        return "YOUTUBE_CREATOR"
    return "AMM_CARMESI"


def _hash_items_solicitud(items: list[dict[str, str]]) -> str:
    claves = sorted(
        f"{it.get('tipo_item','')}|{it.get('id_item','')}|{it.get('archivo','')}|{it.get('fecha','')}"
        for it in items
    )
    return hashlib.sha256("\n".join(claves).encode("utf-8")).hexdigest()[:6].upper()


def _construir_carta_formal(
    titular_info: dict[str, object],
    items: list[dict[str, str]],
    fecha_hoy: str,
) -> tuple[str, str]:
    tipo = str(titular_info["tipo"])
    nom_t = str(titular_info["nombre"])
    cofs = sorted({it["cofradia"] for it in items if it.get("cofradia")})
    es_audiovisual = "AUDIOVISUAL" in tipo
    unidad = "pieza(s) audiovisual(es)" if es_audiovisual else "documento/s"
    asunto = f"Solicitud de autorización de reproducción editorial — {LIBRO_TITULO_OBRA} ({len(items)} {unidad})"

    lineas_lista: list[str] = []
    for i, it in enumerate(items[:80], start=1):
        ubic = f" | {it['ubicacion']}" if it.get("ubicacion") and it["ubicacion"] != "-" else ""
        lineas_lista.append(
            f"  {i}. [{it.get('fecha') or 's/f'}] {it.get('archivo', '')}{ubic} — "
            f"{it.get('cofradia', '')} ({it.get('titulo', '')[:65]})"
        )
    if len(items) > 80:
        lineas_lista.append(f"  ... y {len(items) - 80} elemento(s) adicional(es) detallados en el anexo.")
    bloque_docs = "\n".join(lineas_lista)

    if tipo == "AUTORIZACION_PUBLICACION_ARCHIVO":
        marco = (
            "Conforme a las normas de reproducción y divulgación de documentos históricos del centro "
            "(y, en el caso del AGRM, del Procedimiento electrónico 371 de la Sede de la CARM), "
            "solicito autorización expresa para la reproducción gráfica con fines de edición histórica y divulgativa."
        )
    elif tipo == "LICENCIA_EDITORIAL_PRENSA":
        marco = (
            "Con pleno respeto a la normativa de Propiedad Intelectual vigente (RDL 1/1996, TRLPI), "
            "solicito presupuesto o autorización expresa de licencia no exclusiva para reproducir los recortes/facsímiles "
            "indicados (o, en caso de fotografías firmadas, orientación sobre el titular de los derechos). "
            "En cualquier caso, nuestro texto narrativo es de redacción propia y cita rigurosamente su cabecera, fecha y página."
        )
    elif tipo == "LICENCIA_AUDIOVISUAL_YOUTUBE":
        marco = (
            "Con pleno respeto a los derechos de autor de su canal/archivo, le escribimos para solicitar autorización "
            "expresa para utilizar fragmentos breves del material audiovisual indicado, debidamente acreditados en pantalla "
            "y enlazando directamente a su vídeo/canal original en la descripción."
        )
    elif es_audiovisual:
        marco = (
            "Con pleno respeto a la normativa de Propiedad Intelectual (RDL 1/1996, TRLPI), "
            "solicito información de tarifas/condiciones y autorización expresa de licencia no exclusiva para emplear "
            "fragmentos históricos breves (debidamente acreditados y contextualizados históricamente) en piezas "
            "documentales divulgativas sobre la Semana Santa de Murcia."
        )
    else:
        marco = (
            "Con pleno respeto a la normativa de Propiedad Intelectual (RDL 1/1996, TRLPI), "
            "les escribimos para consultar la situación de derechos y solicitar autorización de reproducción editorial "
            "para los materiales relacionados a continuación."
        )

    alcance_edicion = (
        "divulgación histórica documental (YouTube / Instagram / Facebook / TikTok) y archivo del proyecto"
        if es_audiovisual
        else (
            f"edición impresa y digital de la obra «{LIBRO_TITULO_OBRA}» "
            f"(formato 17 × 24 cm; tirada prevista: {LIBRO_TIRADA}; "
            f"capítulos implicados: {', '.join(cofs[:8])}{'…' if len(cofs) > 8 else ''})"
        )
    )

    cuerpo = (
        f"A la atención de {nom_t}\n"
        f"Murcia, {fecha_hoy}\n\n"
        "Estimados responsables:\n\n"
        f"Me dirijo a ustedes como editor responsable del proyecto cultural de divulgación histórica "
        f"«{LIBRO_AUTOR}», dedicado a recuperar de forma rigurosa la historia documental de la Semana Santa "
        f"de Murcia capital.\n\n"
        f"Actualmente preparamos la {alcance_edicion}.\n\n"
        f"{marco}\n\n"
        f"RELACIÓN EXACTA DE MATERIALES SOLICITADOS ({len(items)}):\n"
        f"{bloque_docs}\n\n"
        "COMPROMISOS EDITORIALES:\n"
        "  • Citación exacta de la procedencia, signatura/fecha y crédito de la institución o autor.\n"
        "  • No alterar ni descontextualizar el contenido histórico del documento original.\n"
        "  • Entrega gratuita de copia/ejemplar de cortesía o enlace de atribución tras la publicación.\n"
        "  • Uso estrictamente limitado al alcance indicado.\n\n"
        "Quedo a su entera disposición para remitir muestra, ampliar datos técnicos o realizar "
        "la tramitación telemática que consideren oportuna.\n\n"
        "Agradeciendo de antemano su atención y su labor en la conservación del patrimonio documental murciano,\n"
        "reciban un cordial saludo.\n\n"
        f"{LIBRO_AUTOR}\n"
        f"Contacto: {LIBRO_EMAIL_RESPUESTA}\n"
    )
    return asunto, cuerpo


def generar_solicitudes_permiso(
    paginas: list[dict[str, object]],
    fotos: list[dict[str, object]] | None = None,
) -> list[dict[str, object]]:
    """Agrupa documentos y fotos pendientes de permiso y genera 1 carta formal por titular."""
    ahora_es = datetime.now(TZ_ES).strftime("%d/%m/%Y")
    grupos: dict[str, list[dict[str, str]]] = {}

    for p in paginas:
        if str(p.get("estado_editorial") or "").upper() == "DESCARTADA_LIBRO":
            continue
        der = clasificar_derechos_entrada(p)
        if der in ("AUTORIZADO_ARCHIVO", "PROPIO_CEDIDO"):
            continue
        t_key = identificar_titular_key(p)
        if der == "DOMINIO_PUBLICO_OK" and t_key not in ("AGRM", "AMM_CARMESI", "BRMU_HEMEROTECA"):
            continue
        grupos.setdefault(t_key, []).append(
            {
                "tipo_item": "PAGINA",
                "id_item": str(p.get("id_entrada") or ""),
                "archivo": str(p.get("archivo") or ""),
                "fecha": str(p.get("fecha_doc") or ""),
                "ubicacion": str(p.get("ubicacion_plana") or ""),
                "cofradia": str(p.get("cofradia_nombre") or ""),
                "titulo": str(p.get("titulo_pagina") or ""),
                "derechos": der,
            }
        )

    for f in fotos or []:
        if str(f.get("estado_validacion") or "").upper() != "VALIDADA":
            continue
        der_f = str(f.get("derechos_uso") or "").strip().upper()
        if der_f in ESTADOS_DERECHOS_GRAFICOS_OK:
            continue
        grupos.setdefault("FOTOTECA_COFRADIA", []).append(
            {
                "tipo_item": "FOTO",
                "id_item": str(f.get("id_foto") or ""),
                "archivo": str(f.get("nombre") or ""),
                "fecha": str(f.get("anio_decada") or ""),
                "ubicacion": str(f.get("paso_imagen") or ""),
                "cofradia": str(f.get("cofradia_key") or ""),
                "titulo": str(f.get("paso_imagen") or f.get("nombre") or ""),
                "derechos": "SOLO_CITA_TEXTO",
            }
        )

    return _construir_lista_solicitudes(grupos, ahora_es)


def generar_solicitudes_permiso_videos(videos: list[dict[str, object]]) -> list[dict[str, object]]:
    """Genera cartas formales para piezas de RTVE/NO-DO, Mediateca, Filmoteca y YouTube."""
    ahora_es = datetime.now(TZ_ES).strftime("%d/%m/%Y")
    grupos: dict[str, list[dict[str, str]]] = {}

    for v in videos:
        derechos = str(v.get("derechos_video") or "").strip().upper()
        if derechos in ESTADOS_DERECHOS_VIDEO_MONETIZABLE:
            continue
        if derechos == "REFERENCIA_EXTERNA":
            continue
        t_key = _identificar_titular_video(str(v.get("fuente") or ""))
        grupos.setdefault(t_key, []).append(
            {
                "tipo_item": "VIDEO",
                "id_item": str(v.get("video_key") or v.get("id_externo") or ""),
                "archivo": str(v.get("id_externo") or v.get("url_ficha") or ""),
                "fecha": str(v.get("fecha_doc") or v.get("anio") or ""),
                "ubicacion": str(v.get("url_ficha") or ""),
                "cofradia": str(v.get("cofradia_key") or "Semana Santa de Murcia"),
                "titulo": str(v.get("titulo") or ""),
                "derechos": derechos,
            }
        )

    return _construir_lista_solicitudes(grupos, ahora_es)


def _construir_lista_solicitudes(
    grupos: dict[str, list[dict[str, str]]],
    fecha_hoy: str,
) -> list[dict[str, object]]:
    solicitudes: list[dict[str, object]] = []
    marca_ts = datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M")
    for t_key, items in sorted(grupos.items()):
        info = _CANALES_OFICIALES.get(t_key) or _CANALES_OFICIALES["FOTOTECA_COFRADIA"]
        asunto, cuerpo = _construir_carta_formal(info, items, fecha_hoy)
        cofs_txt = ", ".join(sorted({it["cofradia"] for it in items if it.get("cofradia")}))
        resumen_sigs = "; ".join(
            f"{it['archivo']} ({it['fecha'] or 's/f'})" for it in items[:25]
        )
        if len(items) > 25:
            resumen_sigs += f"; ... (+{len(items) - 25} más)"
        id_sol = f"PERM_{t_key}_{_hash_items_solicitud(items)}"
        solicitudes.append(
            {
                "id_solicitud": id_sol,
                "titular_key": t_key,
                "titular_nombre": str(info["nombre"]),
                "email_o_portal": str(info["email"] or info["portal"]),
                "email_directo": str(info["email"]),
                "tipo_tramite": str(info["tipo"]),
                "cofradias": cofs_txt[:220],
                "num_documentos": len(items),
                "signaturas_resumen": resumen_sigs[:1200],
                "estado": "BORRADOR_REVISAR",
                "asunto": asunto,
                "cuerpo_carta": cuerpo,
                "borrador_gmail_id": "",
                "actualizado_es": marca_ts,
            }
        )
    return solicitudes


def exportar_dossier_permisos_md(solicitudes: list[dict[str, object]], out_path: str) -> str:
    """Exporta dossier legible en Markdown de forma atómica."""
    partes: list[str] = [
        f"# Dossier de Solicitudes de Permiso Editorial — {LIBRO_TITULO_OBRA}\n",
        f"Generado: {datetime.now(TZ_ES).strftime('%d/%m/%Y %H:%M')}\n",
        f"Total titulares/archivos agrupados: **{len(solicitudes)}**\n\n---\n",
    ]
    for s in solicitudes:
        partes.append(
            f"## {s['titular_nombre']} (`{s['id_solicitud']}`)\n"
            f"- **Tipo de trámite:** `{s['tipo_tramite']}`\n"
            f"- **Destino:** {s['email_o_portal']}\n"
            f"- **Elementos incluidos:** {s['num_documentos']} ({s['cofradias']})\n"
            f"- **Asunto:** {s['asunto']}\n\n"
            f"```text\n{s['cuerpo_carta']}\n```\n\n---\n"
        )
    destino = Path(out_path)
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = destino.with_suffix(destino.suffix + ".tmp")
    try:
        tmp_path.write_text("\n".join(partes), encoding="utf-8")
        tmp_path.replace(destino)
    except OSError:
        tmp_path.unlink(missing_ok=True)
        raise
    return out_path