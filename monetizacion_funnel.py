"""Pilar 6A: Arquitectura blindada de monetización y embudo ARCHIVO.

Prioriza los canales activos de tracción e ingresos inmediatos:
1. Embudo orgánico ARCHIVO (`Historial_DM_Archivo` + `leads_archivo` SQLite IG/FB/Threads/YT/TikTok)
   con secuencias de valor hacia mecenazgo directo (Ko-fi / Stripe).
2. Apoyo a la monetización nativa (deriva tráfico al canal y documentales de YouTube YPP).
3. Patrocinios y colaboraciones locales con cofradías, museos y entidades culturales de Murcia.
4. Lista de espera futura para Libro 1 y Libro 2 (en creación automatizada vía Typst;
   no se clasifican donaciones generales como ventas de libros aún no publicados).

Incluye atribución UTM por plataforma, exportación CSV segura (anti formula injection)
y sincronización agregada sin PII hacia Google Sheets (`Metricas_Funnel`).

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore), ruff y tests_sistema.py.
Cero tokens IA consumidos.
"""

from __future__ import annotations

import argparse
import csv
import hmac
import json
import math
import os
import re
import sqlite3
import urllib.parse
from dataclasses import asdict, dataclass
from pathlib import Path

from ecosistema_contratos import (
    TABS_REALES,
    escribir_json_atomico,
    hash_estable,
    inicializar_db_ecosistema,
    redactar_secretos,
    sanitizar_celda_sheets,
    url_publica_segura,
    utc_now_iso,
)
from sheets_drive_seguro import SheetsClienteSeguro

_REGEX_EMAIL = re.compile(r"^[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ProductoEditorial:
    """Producto o vía de ingreso real del ecosistema @lascorrelativasmurcianas."""

    producto_id: str
    nombre: str
    tipo: str  # "lead_magnet" | "mecenazgo" | "patrocinio" | "preventa_fisica" | "facsimil_digital"
    precio_eur: float
    descripcion: str
    env_url_key: str
    ruta_url_defecto: str


CATALOGO_PRODUCTOS: tuple[ProductoEditorial, ...] = (
    ProductoEditorial(
        producto_id="lead_magnet_archivo",
        nombre="Expediente Muestra Gratuita + Dossier ARCHIVO",
        tipo="lead_magnet",
        precio_eur=0.0,
        descripcion="Selección comentada de crónicas de hemeroteca y protocolos notariales en PDF (activo hoy).",
        env_url_key="URL_LEAD_MAGNET_ARCHIVO",
        ruta_url_defecto="#archivo-gratis",
    ),
    ProductoEditorial(
        producto_id="donacion_digitalizacion_kofi",
        nombre="Mecenazgo para Digitalización de Archivos en Riesgo",
        tipo="mecenazgo",
        precio_eur=5.0,
        descripcion="Aportación directa activa hoy para rescatar legajos, fotografías y cintas históricas murcianas.",
        env_url_key="KOFI_PAGE_URL",
        ruta_url_defecto="#apoyar-archivo",
    ),
    ProductoEditorial(
        producto_id="patrocinio_local_cultural",
        nombre="Patrocinios y Colaboraciones Culturales (Murcia)",
        tipo="patrocinio",
        precio_eur=0.0,
        descripcion="Colaboración institucional y menciones documentales para cofradías, museos y entidades locales.",
        env_url_key="URL_PATROCINIOS_MURCIA",
        ruta_url_defecto="#archivo-gratis",
    ),
    ProductoEditorial(
        producto_id="libro1_cronica_fisico",
        nombre="Libro 1 (En preparación · Lista de espera): Crónica de la Semana Santa de Murcia",
        tipo="preventa_fisica",
        precio_eur=29.90,
        descripcion="Edición impresa 17×24 cm en desarrollo automatizado vía Typst. Publicación comercial futura.",
        env_url_key="STRIPE_LINK_LIBRO1_FISICO",
        ruta_url_defecto="#preventa-libro-1",
    ),
    ProductoEditorial(
        producto_id="libro1_cronica_pdf",
        nombre="Libro 1 (En preparación · Lista de espera): Facsímil Digital PDF/A",
        tipo="facsimil_digital",
        precio_eur=11.90,
        descripcion="Edición digital PDF/A de alta resolución en elaboración editorial. Publicación futura.",
        env_url_key="STRIPE_LINK_LIBRO1_PDF",
        ruta_url_defecto="#facsimil-libro-1",
    ),
    ProductoEditorial(
        producto_id="libro2_salzillo_fisico",
        nombre="Libro 2 (En preparación · Lista de espera): Francisco Salzillo, Biografía y Catálogo",
        tipo="preventa_fisica",
        precio_eur=34.90,
        descripcion="Protocolos notariales del s. XVIII y cartografía vectorial de Murcia. Publicación comercial futura.",
        env_url_key="STRIPE_LINK_LIBRO2_FISICO",
        ruta_url_defecto="#preventa-libro-2",
    ),
    ProductoEditorial(
        producto_id="libro2_salzillo_pdf",
        nombre="Libro 2 (En preparación · Lista de espera): Edición Digital PDF/A + Mapa s. XVIII",
        tipo="facsimil_digital",
        precio_eur=14.90,
        descripcion="Edición digital de Salzillo con planos vectoriales de Murcia y su Huerta. Publicación futura.",
        env_url_key="STRIPE_LINK_LIBRO2_PDF",
        ruta_url_defecto="#facsimil-libro-2",
    ),
)

MAPA_PRODUCTOS: dict[str, ProductoEditorial] = {p.producto_id: p for p in CATALOGO_PRODUCTOS}


def _importe_seguro(valor: object) -> float:
    try:
        num = float(str(valor if valor is not None else 0).replace(",", "."))
    except ValueError:
        return 0.0
    if not math.isfinite(num) or num < 0.0:
        return 0.0
    return round(num, 2)


def normalizar_email(email: str) -> str:
    limpio = str(email or "").strip().lower()
    return limpio if _REGEX_EMAIL.match(limpio) else ""


def resolver_url_producto(
    producto_id: str,
    *,
    landing_base_url: str = "",
    plataforma: str = "organico",
    utm_campaign: str = "archivo",
) -> str:
    """Construye URL real de checkout/landing verificada (SSRF-safe) con trazabilidad UTM."""
    prod = MAPA_PRODUCTOS.get(producto_id)
    if prod is None:
        raise ValueError(f"Producto editorial desconocido: {producto_id}")

    url_env = os.environ.get(prod.env_url_key, "").strip()
    if url_env.startswith("https://") and url_publica_segura(url_env, verificar_dns=False):
        base = url_env
    elif landing_base_url.strip().startswith("https://") and url_publica_segura(landing_base_url.strip(), verificar_dns=False):
        base = landing_base_url.strip().rstrip("/") + "/" + prod.ruta_url_defecto.lstrip("/")
    else:
        base = prod.ruta_url_defecto

    if not base.startswith(("http://", "https://")):
        return base
    sep = "&" if "?" in base else "?"
    qs = urllib.parse.urlencode(
        {
            "utm_source": plataforma[:30],
            "utm_medium": "funnel_cultural",
            "utm_campaign": utm_campaign[:40],
            "utm_content": prod.producto_id,
        }
    )
    return f"{base}{sep}{qs}"


def registrar_o_actualizar_lead(
    conn: sqlite3.Connection,
    *,
    plataforma: str,
    username: str,
    email: str = "",
    media_id: str = "",
    comment_id: str = "",
    utm_campaign: str = "archivo_organico",
) -> str:
    """Inserta o enriquece con email un lead en `leads_archivo` de forma idempotente."""
    email_ok = normalizar_email(email)
    user_clean = username.strip() or email_ok or "anonimo"
    clave_base = email_ok if email_ok else f"{plataforma.lower()}::{user_clean.lower()}::{media_id}"
    lead_key = hash_estable(clave_base, 20)
    ahora = utc_now_iso()

    existente = conn.execute(
        "SELECT email FROM leads_archivo WHERE lead_key = ?",
        (lead_key,),
    ).fetchone()
    if existente is None:
        conn.execute(
            """
            INSERT INTO leads_archivo (
                lead_key, plataforma, username, email, media_id, comment_id,
                utm_campaign, estado_envio, creado_en
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pendiente', ?)
            """,
            (
                lead_key,
                plataforma.strip().lower(),
                user_clean[:80],
                email_ok,
                media_id[:80],
                comment_id[:80],
                utm_campaign[:80],
                ahora,
            ),
        )
    elif email_ok and not str(existente["email"]):
        conn.execute(
            "UPDATE leads_archivo SET email = ? WHERE lead_key = ?",
            (email_ok, lead_key),
        )
    conn.commit()
    return lead_key


def registrar_evento_conversion(
    conn: sqlite3.Connection,
    *,
    evento_id: str,
    lead_key: str,
    tipo_evento: str,
    producto_id: str = "",
    importe_eur: float = 0.0,
    origen_utm: str = "",
) -> bool:
    """Registra eventos del embudo (dm_enviado, click_archivo, optin_email, mecenazgo, patrocinio, etc.)."""
    importe_ok = _importe_seguro(importe_eur)
    cur = conn.execute(
        """
        INSERT OR IGNORE INTO funnel_eventos (
            evento_id, lead_key, tipo_evento, producto, importe_eur, origen_utm, registrado_en
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            evento_id[:64],
            lead_key[:40],
            tipo_evento.strip().lower(),
            producto_id[:64],
            importe_ok,
            origen_utm[:64],
            utc_now_iso(),
        ),
    )
    conn.commit()
    return cur.rowcount > 0


def _inferir_producto_pago(payload: dict[str, object]) -> str:
    """Asigna producto explícito sin confundir donaciones >=25 € con ventas de libros futuros."""
    prod_explicito = str(payload.get("producto_id") or "").strip()
    if prod_explicito in MAPA_PRODUCTOS:
        return prod_explicito

    tipo_kofi = str(payload.get("type") or "").strip().lower()
    desc = str(payload.get("message") or payload.get("product_name") or "").strip().lower()
    if "patrocinio" in desc or "sponsor" in desc:
        return "patrocinio_local_cultural"
    if "shop" in tipo_kofi:
        if "salzillo" in desc or "libro 2" in desc:
            return "libro2_salzillo_pdf" if "pdf" in desc or "digital" in desc else "libro2_salzillo_fisico"
        if "libro 1" in desc or "cronica" in desc or "crónica" in desc:
            return "libro1_cronica_pdf" if "pdf" in desc or "digital" in desc else "libro1_cronica_fisico"
    return "donacion_digitalizacion_kofi"


def procesar_webhook_kofi_o_stripe(
    conn: sqlite3.Connection,
    payload: dict[str, object],
    *,
    origen_pasarela: str = "kofi",
    token_esperado: str = "",
) -> dict[str, object]:
    """Procesa pagos/mecenazgos/patrocinios de Ko-fi o Stripe de forma idempotente."""
    if token_esperado:
        recibido = str(payload.get("verification_token") or payload.get("signature_token") or "")
        if not hmac.compare_digest(recibido, token_esperado):
            raise PermissionError(f"Token de verificación {origen_pasarela} inválido.")

    email = normalizar_email(str(payload.get("email") or payload.get("customer_email") or ""))
    nombre = str(payload.get("from_name") or payload.get("customer_name") or email or "mecenas")
    raw_id = str(
        payload.get("kofi_transaction_id")
        or payload.get("id")
        or hash_estable(json.dumps(payload, sort_keys=True, default=str), 16)
    )
    importe = _importe_seguro(payload.get("amount") or payload.get("amount_total_eur") or 0)
    producto = _inferir_producto_pago(payload)
    prod_obj = MAPA_PRODUCTOS.get(producto)
    tipo_ev = prod_obj.tipo if prod_obj is not None else "mecenazgo"
    utm = str(payload.get("utm_source") or origen_pasarela).strip().lower()

    lead_key = registrar_o_actualizar_lead(
        conn,
        plataforma=utm,
        username=nombre,
        email=email,
        utm_campaign=f"pago_{origen_pasarela}",
    )
    nuevo = registrar_evento_conversion(
        conn,
        evento_id=f"{origen_pasarela}_{raw_id}",
        lead_key=lead_key,
        tipo_evento=tipo_ev,
        producto_id=producto,
        importe_eur=importe,
        origen_utm=utm,
    )
    return {
        "procesado": True,
        "nuevo": nuevo,
        "lead_key": lead_key,
        "producto": producto,
        "importe_eur": importe,
    }


def generar_secuencia_dm_y_email(
    username: str,
    *,
    plataforma: str = "instagram",
    landing_base_url: str = "",
) -> dict[str, str]:
    """Genera mensajes para 'ARCHIVO' priorizando tracción actual, mecenazgo y patrocinios."""
    u_muestra = resolver_url_producto(
        "lead_magnet_archivo", landing_base_url=landing_base_url, plataforma=plataforma, utm_campaign="dm_archivo"
    )
    u_kofi = resolver_url_producto(
        "donacion_digitalizacion_kofi", landing_base_url=landing_base_url, plataforma=plataforma, utm_campaign="mecenazgo"
    )
    u_patroc = resolver_url_producto(
        "patrocinio_local_cultural", landing_base_url=landing_base_url, plataforma=plataforma, utm_campaign="patrocinio_murcia"
    )

    yt_url_env = os.environ.get("YOUTUBE_CHANNEL_URL", "").strip()
    bloque_yt = (
        f"\n• Documentales largos y archivo en YouTube: {yt_url_env}"
        if (yt_url_env.startswith("https://") and url_publica_segura(yt_url_env, verificar_dns=False))
        else ""
    )

    saludo = f"Hola {username}" if username else "Hola"
    return {
        "dm_inmediato": (
            f"{saludo}, aquí tienes el acceso directo a la muestra del Archivo Histórico "
            f"(@lascorrelativasmurcianas): {u_muestra}\n\n"
            "Si dejas tu correo en la página, te enviaremos gratis nuevos recortes verificados "
            "y el aviso prioritario cuando abramos los futuros libros documentales."
        ),
        "email_dia_2": (
            "Asunto: Tu dossier de Murcia + el archivo que estamos rescatando esta semana\n\n"
            f"{saludo},\n\n"
            "Gracias por descargar la muestra de nuestro archivo. Todos los guiones nacen de "
            "prensa histórica, actas capitulares y protocolos notariales de Murcia.\n"
            f"{bloque_yt}\n"
            f"• Apoya directamente la digitalización (Ko-fi / mecenazgo): {u_kofi}\n\n"
            "Además, estamos maquetando nuestros dos tomos documentales (Semana Santa de Murcia "
            "y Francisco Salzillo) para lanzamiento futuro: por estar aquí te avisaremos primero.\n\n"
            "Un abrazo,\nLas Correlativas Murcianas"
        ),
        "email_dia_5": (
            "Asunto: Cómo nos ayudas a rescatar documentos en riesgo en Murcia\n\n"
            f"{saludo},\n\n"
            "Cada aportación de mecenazgo y cada colaboración cultural financia directamente "
            "la investigación, restauración digital y publicación abierta de crónicas murcianas.\n\n"
            f"• Mecenazgo directo (Ko-fi / aportación cultural): {u_kofi}\n"
            f"• Patrocinios o colaboraciones para cofradías, museos o entidades: {u_patroc}\n"
        ),
    }


def sincronizar_leads_desde_sheets(
    conn: sqlite3.Connection,
    *,
    cliente: SheetsClienteSeguro | None = None,
) -> int:
    """Importa registros reales de `Historial_DM_Archivo` vía `SheetsClienteSeguro`."""
    cli = cliente if cliente is not None else SheetsClienteSeguro.desde_entorno()
    if cli is None:
        return 0
    try:
        tab = TABS_REALES["historial_dm"]
        if tab not in cli.listar_pestanas():
            return 0
        rows = cli.leer_rango(tab, "A2:F10000")
        nuevos = 0
        for idx, r in enumerate(rows, start=2):
            if not r:
                continue
            username = r[0].strip()
            media_id = r[1].strip() if len(r) > 1 else ""
            email = r[3].strip() if len(r) > 3 else ""
            if not username:
                continue
            lk = registrar_o_actualizar_lead(
                conn,
                plataforma="instagram",
                username=username,
                email=email,
                media_id=media_id,
                comment_id=f"sheet_dm_{idx}",
                utm_campaign="ig_dm_archivo",
            )
            if registrar_evento_conversion(
                conn,
                evento_id=f"dm_sheet_{lk}",
                lead_key=lk,
                tipo_evento="dm_enviado",
                producto_id="lead_magnet_archivo",
                origen_utm="instagram",
            ):
                nuevos += 1
        return nuevos
    except Exception as exc:
        print(f"   [Aviso sync DM Sheets] {redactar_secretos(str(exc))[:140]}")
        return 0


def sincronizar_metricas_funnel_sheets(
    metricas: dict[str, object],
    *,
    cliente: SheetsClienteSeguro | None = None,
) -> bool:
    """Publica SOLO KPIs agregados (cero emails / cero PII) en `Metricas_Funnel`."""
    cli = cliente if cliente is not None else SheetsClienteSeguro.desde_entorno()
    if cli is None:
        return False
    try:
        cab = [
            "Fecha", "Leads_ARCHIVO", "Suscriptores_Email", "Tasa_Email_Pct",
            "Preventas_Fisicas", "Facsimiles_PDF", "Donaciones_Mecenazgo",
            "Ingresos_EUR", "Ingreso_Por_Lead_EUR", "Leads_Por_Red_JSON",
        ]
        cli.upsert_por_clave(
            "Metricas_Funnel",
            cab,
            [
                [
                    str(metricas.get("fecha_iso", ""))[:10],
                    metricas.get("total_leads_archivo", 0),
                    metricas.get("total_suscriptores_email", 0),
                    metricas.get("tasa_captacion_email_pct", 0.0),
                    metricas.get("ventas_preventa_fisica", 0),
                    metricas.get("ventas_facsimiles_pdf", 0),
                    metricas.get("aportaciones_mecenazgo", 0),
                    metricas.get("ingresos_totales_eur", 0.0),
                    metricas.get("ingreso_por_lead_eur", 0.0),
                    json.dumps(metricas.get("leads_por_plataforma", {}), ensure_ascii=False),
                ]
            ],
            col_clave=0,
        )
        return True
    except Exception as exc:
        print(f"   [Sheets Funnel] {redactar_secretos(str(exc))[:120]}")
        return False


def exportar_suscriptores_csv(conn: sqlite3.Connection, destino_csv: Path) -> int:
    """Exporta suscriptores válidos en CSV RFC 4180 protegido contra formula injection."""
    rows = conn.execute(
        """
        SELECT email, username, plataforma, utm_campaign, creado_en
        FROM leads_archivo
        WHERE email != ''
        ORDER BY creado_en ASC
        """
    ).fetchall()
    destino_csv.parent.mkdir(parents=True, exist_ok=True)
    tmp_csv = destino_csv.with_suffix(destino_csv.suffix + ".tmp")
    with tmp_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["email", "username", "plataforma", "utm_campaign", "fecha_registro"])
        for r in rows:
            writer.writerow(
                [
                    sanitizar_celda_sheets(r["email"], max_len=254),
                    sanitizar_celda_sheets(r["username"], max_len=80),
                    sanitizar_celda_sheets(r["plataforma"], max_len=40),
                    sanitizar_celda_sheets(r["utm_campaign"], max_len=80),
                    sanitizar_celda_sheets(r["creado_en"], max_len=40),
                ]
            )
    tmp_csv.replace(destino_csv)
    return len(rows)


def calcular_metricas_funnel(conn: sqlite3.Connection) -> dict[str, object]:
    """Calcula KPIs reales de conversión, precursores ARCHIVO, mecenazgo y patrocinios."""
    tot_leads_row = conn.execute("SELECT COUNT(*) AS n FROM leads_archivo").fetchone()
    tot_email_row = conn.execute("SELECT COUNT(*) AS n FROM leads_archivo WHERE email != ''").fetchone()
    total_leads = int(tot_leads_row["n"]) if tot_leads_row is not None else 0
    total_emails = int(tot_email_row["n"]) if tot_email_row is not None else 0

    rows_plat = conn.execute(
        "SELECT plataforma, COUNT(*) AS n FROM leads_archivo GROUP BY plataforma"
    ).fetchall()
    leads_por_red = {str(r["plataforma"]): int(r["n"]) for r in rows_plat}

    rows_ev = conn.execute(
        """
        SELECT tipo_evento, producto, origen_utm, COUNT(*) AS cnt, SUM(importe_eur) AS total_eur
        FROM funnel_eventos
        GROUP BY tipo_evento, producto, origen_utm
        """
    ).fetchall()

    ingresos_totales = 0.0
    ingresos_activos_hoy = 0.0
    ingresos_libros_futuros = 0.0
    ingresos_por_red: dict[str, float] = {}
    ingresos_por_producto: dict[str, float] = {}
    ventas_preventa = 0
    ventas_facsimil = 0
    donaciones = 0
    patrocinios = 0
    dm_enviados = 0
    clicks_archivo = 0

    for r in rows_ev:
        tipo = str(r["tipo_evento"])
        prod = str(r["producto"] or "sin_producto")
        utm = str(r["origen_utm"] or "directo")
        cnt = int(r["cnt"] or 0)
        eur = float(r["total_eur"] or 0.0)
        ingresos_totales += eur
        if eur > 0:
            ingresos_por_red[utm] = round(ingresos_por_red.get(utm, 0.0) + eur, 2)
            ingresos_por_producto[prod] = round(ingresos_por_producto.get(prod, 0.0) + eur, 2)
        if tipo == "preventa_fisica":
            ventas_preventa += cnt
            ingresos_libros_futuros += eur
        elif tipo == "facsimil_digital":
            ventas_facsimil += cnt
            ingresos_libros_futuros += eur
        elif tipo == "mecenazgo":
            donaciones += cnt
            ingresos_activos_hoy += eur
        elif tipo in ("patrocinio", "patrocinio_local"):
            patrocinios += cnt
            ingresos_activos_hoy += eur
        elif tipo == "dm_enviado":
            dm_enviados += cnt
        elif tipo in ("click_archivo", "visita_landing"):
            clicks_archivo += cnt

    return {
        "fecha_iso": utc_now_iso(),
        "total_leads_archivo": total_leads,
        "total_suscriptores_email": total_emails,
        "tasa_captacion_email_pct": round((total_emails * 100.0) / max(1, total_leads), 2),
        "dm_enviados": dm_enviados,
        "clicks_archivo": clicks_archivo,
        "tasa_conversion_email_sobre_dm_pct": round((total_emails * 100.0) / max(1, dm_enviados), 2),
        "ventas_preventa_fisica": ventas_preventa,
        "ventas_facsimiles_pdf": ventas_facsimil,
        "aportaciones_mecenazgo": donaciones,
        "patrocinios_locales": patrocinios,
        "ingresos_activos_hoy_eur": round(ingresos_activos_hoy, 2),
        "ingresos_libros_futuros_eur": round(ingresos_libros_futuros, 2),
        "ingresos_totales_eur": round(ingresos_totales, 2),
        "ingreso_por_lead_eur": round(ingresos_totales / max(1, total_leads), 2),
        "leads_por_plataforma": leads_por_red,
        "ingresos_por_plataforma_eur": ingresos_por_red,
        "ingresos_por_producto_eur": ingresos_por_producto,
        "catalogo_activo": [asdict(p) for p in CATALOGO_PRODUCTOS],
    }


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Motor Pilar 6A: Embudo ARCHIVO, mecenazgo Ko-fi/Stripe, patrocinios y lista de espera Libros 1-2."
    )
    parser.add_argument("--db", type=Path, default=Path("estado/ecosistema.db"))
    parser.add_argument("--salida-json", type=Path, default=Path("estado/funnel_metricas.json"))
    parser.add_argument("--salida-csv", type=Path, default=Path("estado/suscriptores_archivo.csv"))
    parser.add_argument("--sync-sheets", action="store_true")
    return parser


def main() -> int:
    args = _construir_parser().parse_args()
    conn = inicializar_db_ecosistema(Path(args.db))
    try:
        cli_sh = SheetsClienteSeguro.desde_entorno() if bool(args.sync_sheets) else None
        nuevos_sheets = sincronizar_leads_desde_sheets(conn, cliente=cli_sh) if bool(args.sync_sheets) else 0
        exportados_csv = exportar_suscriptores_csv(conn, Path(args.salida_csv))
        metricas = calcular_metricas_funnel(conn)
        metricas["nuevos_sincronizados_sheets"] = nuevos_sheets
        metricas["suscriptores_exportados_csv"] = exportados_csv
        if bool(args.sync_sheets):
            metricas["sync_metricas_sheets_ok"] = sincronizar_metricas_funnel_sheets(metricas, cliente=cli_sh)
    finally:
        conn.close()

    escribir_json_atomico(Path(args.salida_json), metricas)
    print(
        redactar_secretos(
            json.dumps(
                {
                    "ok": True,
                    "leads": metricas["total_leads_archivo"],
                    "emails": metricas["total_suscriptores_email"],
                    "ingresos_activos_hoy_eur": metricas["ingresos_activos_hoy_eur"],
                    "ingresos_eur": metricas["ingresos_totales_eur"],
                }
            )
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())