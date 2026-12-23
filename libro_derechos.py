import hashlib
import os
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import libro_agentes as la

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

LIBRO_AUTOR = os.environ.get("LIBRO_AUTOR", "Las Correlativas Murcianas").strip()
LIBRO_TITULO_OBRA = os.environ.get("LIBRO_TITULO_OBRA", "Libro de la Historia de la Semana Santa de Murcia").strip()
LIBRO_TIRADA = os.environ.get("LIBRO_TIRADA", "[indicar tirada prevista, ej. 500 ejemplares]").strip()
LIBRO_EMAIL_RESPUESTA = os.environ.get("LIBRO_EMAIL_RESPUESTA", "[tu correo de contacto]").strip()

_CANALES_OFICIALES = {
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
}


def clasificar_derechos_entrada(ent: dict) -> str:
    """Devuelve DOMINIO_PUBLICO_OK | AUTORIZADO_ARCHIVO | PROPIO_CEDIDO | SOLO_CITA_TEXTO."""
    exp = str(ent.get("derechos_uso") or "").strip().upper()
    if exp in ("DOMINIO_PUBLICO_OK", "AUTORIZADO_ARCHIVO", "PROPIO_CEDIDO", "SOLO_CITA_TEXTO"):
        return exp

    per = la.limpiar_texto(ent.get("periodico") or "")
    try:
        anio = int(ent.get("anio") or 0)
    except Exception:
        anio = 0

    # Prensa comercial activa o moderna: siempre cautela por defecto (regla 80 años en España para <=1987)
    if any(x in per for x in ("la verdad", "la opinion", "hoja del lunes", "linea", "murcia 20", "abc", "el mundo", "el pais")):
        return "SOLO_CITA_TEXTO"
    if 1400 <= anio <= 1945:
        return "DOMINIO_PUBLICO_OK"
    if any(x in per for x in ("actas capitulares", "protocolos", "ahpm", "amm", "archivo municipal", "carmesi", "agrm")):
        return "DOMINIO_PUBLICO_OK"
    return "SOLO_CITA_TEXTO"


def identificar_titular_key(ent: dict) -> str:
    per = la.limpiar_texto(ent.get("periodico") or "")
    arch = la.limpiar_texto(ent.get("archivo") or "")
    todo = f"{per} {arch}"

    if "la verdad" in todo or "laverdad-" in todo:
        return "LA_VERDAD"
    if "la opinion" in todo or "laopinion" in todo:
        return "LA_OPINION"
    if "hoja del lunes" in todo or "hoja-del-lunes" in todo:
        return "COLEGIO_PERIODISTAS_HOJA_LUNES"
    if "linea" in todo:
        return "LINEA_PRENSA"
    if any(x in todo for x in ("protocolos", "ahpm", "jta-", "sdpan-", "agrm", "archivo general")):
        return "AGRM"
    if any(x in todo for x in ("actas capitulares", "amm", "archivo municipal", "carmesi", "regmurcia")):
        return "AMM_CARMESI"
    if any(x in todo for x in ("el segura", "correo murciano", "heraldo de murcia", "la paz", "diario de murcia", "el tiempo", "el liberal", "provincias de levante")):
        return "BRMU_HEMEROTECA"
    return "AMM_CARMESI"


def _construir_carta_formal(titular_info: dict, items: list[dict], fecha_hoy: str) -> tuple[str, str]:
    tipo = titular_info["tipo"]
    nom_t = titular_info["nombre"]
    cofs = sorted({it["cofradia"] for it in items if it.get("cofradia")})
    asunto = f"Solicitud de autorización de reproducción editorial — {LIBRO_TITULO_OBRA} ({len(items)} documento/s)"

    lineas_lista = []
    for i, it in enumerate(items[:80], start=1):
        ubic = f" | {it['ubicacion']}" if it.get("ubicacion") and it["ubicacion"] != "-" else ""
        lineas_lista.append(f"  {i}. [{it['fecha'] or 's/f'}] {it['archivo']}{ubic} — {it['cofradia']} ({it['titulo'][:65]})")
    if len(items) > 80:
        lineas_lista.append(f"  ... y {len(items) - 80} documento(s) adicional(es) detallados en el anexo.")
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
    else:
        marco = (
            "Con pleno respeto a la normativa de Propiedad Intelectual (RDL 1/1996, TRLPI), "
            "les escribimos para consultar la situación de derechos y solicitar autorización de reproducción editorial "
            "para los materiales relacionados a continuación."
        )

    cuerpo = (
        f"A la atención de {nom_t}\n"
        f"Murcia, {fecha_hoy}\n\n"
        "Estimados responsables:\n\n"
        f"Me dirijo a ustedes como editor responsable del proyecto cultural de divulgación histórica "
        f"«{LIBRO_AUTOR}», dedicado a recuperar de forma rigurosa la historia documental de la Semana Santa "
        f"de Murcia capital.\n\n"
        f"Actualmente preparamos la edición impresa y digital de la obra «{LIBRO_TITULO_OBRA}» "
        f"(formato editorial 17 × 24 cm; tirada prevista: {LIBRO_TIRADA}; capítulos implicados: {', '.join(cofs[:8])}{'…' if len(cofs) > 8 else ''}).\n\n"
        f"{marco}\n\n"
        f"RELACIÓN EXACTA DE DOCUMENTOS SOLICITADOS ({len(items)}):\n"
        f"{bloque_docs}\n\n"
        "COMPROMISOS EDITORIALES:\n"
        "  • Citación exacta de la procedencia, signatura/fecha y crédito de la institución o autor junto a cada imagen.\n"
        "  • No alterar ni descontextualizar el contenido histórico del documento original.\n"
        "  • Entrega gratuita de un ejemplar de cortesía (y/o PDF definitivo) a su archivo o redacción tras la publicación.\n"
        "  • Uso estrictamente limitado a la edición indicada.\n\n"
        "Quedo a su entera disposición para remitirles muestra maquetada, ampliar cualquier dato técnico (ISBN, "
        "condiciones de edición o modelo de convenio) o realizar la tramitación telemática que consideren oportuna.\n\n"
        "Agradeciendo de antemano su atención y su labor en la conservación del patrimonio documental murciano,\n"
        "reciban un cordial saludo.\n\n"
        f"{LIBRO_AUTOR}\n"
        f"Contacto: {LIBRO_EMAIL_RESPUESTA}\n"
    )
    return asunto, cuerpo


def generar_solicitudes_permiso(paginas: list[dict], fotos: list[dict] | None = None) -> list[dict]:
    """Agrupa todos los documentos/fotos pendientes de permiso por titular y redacta 1 carta formal por cada uno."""
    ahora_es = datetime.now(TZ_ES).strftime("%d/%m/%Y")
    grupos = {}

    for p in paginas:
        if str(p.get("estado_editorial") or "").upper() == "DESCARTADA_LIBRO":
            continue
        der = clasificar_derechos_entrada(p)
        if der in ("AUTORIZADO_ARCHIVO", "PROPIO_CEDIDO"):
            continue
        t_key = identificar_titular_key(p)
        # Los archivos públicos en dominio público (AGRM/AMM/Carmesí) igualmente requieren autorización administrativa para publicar copias
        if der == "DOMINIO_PUBLICO_OK" and t_key not in ("AGRM", "AMM_CARMESI", "BRMU_HEMEROTECA"):
            continue
        grupos.setdefault(t_key, []).append({
            "tipo_item": "PAGINA",
            "id_item": p.get("id_entrada") or "",
            "archivo": p.get("archivo") or "",
            "fecha": p.get("fecha_doc") or "",
            "ubicacion": p.get("ubicacion_plana") or "",
            "cofradia": p.get("cofradia_nombre") or "",
            "titulo": p.get("titulo_pagina") or "",
            "derechos": der,
        })

    for f in (fotos or []):
        if str(f.get("estado_validacion") or "").upper() != "VALIDADA":
            continue
        der_f = str(f.get("derechos_uso") or "").strip().upper()
        if der_f in ("AUTORIZADO_ARCHIVO", "PROPIO_CEDIDO", "DOMINIO_PUBLICO_OK"):
            continue
        grupos.setdefault("FOTOTECA_COFRADIA", []).append({
            "tipo_item": "FOTO",
            "id_item": f.get("id_foto") or "",
            "archivo": f.get("nombre") or "",
            "fecha": f.get("anio_decada") or "",
            "ubicacion": f.get("paso_imagen") or "",
            "cofradia": f.get("cofradia_key") or "",
            "titulo": f.get("paso_imagen") or f.get("nombre") or "",
            "derechos": "SOLO_CITA_TEXTO",
        })

    solicitudes = []
    for t_key, items in sorted(grupos.items()):
        info = _CANALES_OFICIALES.get(t_key) or _CANALES_OFICIALES["FOTOTECA_COFRADIA"]
        asunto, cuerpo = _construir_carta_formal(info, items, ahora_es)
        cofs_txt = ", ".join(sorted({it["cofradia"] for it in items if it.get("cofradia")}))
        resumen_sigs = "; ".join(f"{it['archivo']} ({it['fecha'] or 's/f'})" for it in items[:25])
        if len(items) > 25:
            resumen_sigs += f"; ... (+{len(items) - 25} más)"
        id_sol = "PERM_" + t_key + "_" + hashlib.md5(resumen_sigs.encode("utf-8")).hexdigest()[:6].upper()
        solicitudes.append({
            "id_solicitud": id_sol,
            "titular_key": t_key,
            "titular_nombre": info["nombre"],
            "email_o_portal": info["email"] or info["portal"],
            "email_directo": info["email"],
            "tipo_tramite": info["tipo"],
            "cofradias": cofs_txt[:220],
            "num_documentos": len(items),
            "signaturas_resumen": resumen_sigs[:1200],
            "estado": "BORRADOR_REVISAR",
            "asunto": asunto,
            "cuerpo_carta": cuerpo,
            "borrador_gmail_id": "",
            "actualizado_es": datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M"),
        })
    return solicitudes


def exportar_dossier_permisos_md(solicitudes: list[dict], out_path: str) -> str:
    partes = [
        f"# Dossier de Solicitudes de Permiso Editorial — {LIBRO_TITULO_OBRA}\n",
        f"Generado: {datetime.now(TZ_ES).strftime('%d/%m/%Y %H:%M')}\n",
        f"Total titulares/archivos agrupados: **{len(solicitudes)}**\n\n---\n",
    ]
    for s in solicitudes:
        partes.append(
            f"## {s['titular_nombre']} (`{s['id_solicitud']}`)\n"
            f"- **Tipo de trámite:** `{s['tipo_tramite']}`\n"
            f"- **Destino:** {s['email_o_portal']}\n"
            f"- **Documentos incluidos:** {s['num_documentos']} ({s['cofradias']})\n"
            f"- **Asunto:** {s['asunto']}\n\n"
            f"```text\n{s['cuerpo_carta']}\n```\n\n---\n"
        )
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(partes))
    return out_path