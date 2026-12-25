import base64
import gzip
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

try:
    import ia_comite
except Exception:
    ia_comite = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()

MODO_RAG = os.environ.get("MODO_RAG", "indexar").strip().lower()
PREGUNTA_RAG = os.environ.get("PREGUNTA_RAG", "").strip()
TOP_K_RAG = max(3, min(25, int(os.environ.get("TOP_K_RAG", "12") or 12)))
ORIGEN_FILTRO = os.environ.get("ORIGEN_FILTRO", "").strip().upper()

RAG_DB_NOMBRE = "indice_rag_archivo.db.gz"
CACHE_OCR_NOMBRE = "cache_ocr_buscador.json.gz"
TAB_RAG_RES = "RAG_Consultas"
OUT_DIR = os.path.join(os.getcwd(), "out_rag")

_STOP_ES = {
    "de", "la", "el", "en", "y", "a", "los", "las", "del", "se", "por", "un", "una",
    "con", "no", "su", "para", "al", "lo", "como", "mas", "pero", "sus", "le", "ya",
    "que", "sobre", "entre", "esta", "este", "estos", "estas", "fue", "fueron", "era",
    "son", "sin", "cuando", "donde", "quien", "cual", "como", "hay", "todo", "todos",
}

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))


def _norm(txt: str) -> str:
    dehyph = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", str(txt or ""))
    return "".join(
        c for c in unicodedata.normalize("NFD", dehyph)
        if unicodedata.category(c) != "Mn"
    ).lower().strip()


def _sheets_exec(req):
    for intento in range(4):
        try:
            return req.execute()
        except HttpError as e:
            if getattr(e.resp, "status", None) in (429, 500, 503) and intento < 3:
                time.sleep(10 * (intento + 1))
                continue
            raise


def _leer_rango(sheets_svc, rango: str) -> list[list]:
    try:
        return _sheets_exec(sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=rango)).get("values", [])
    except Exception:
        return []


def _cel(r: list, idx: int) -> str:
    return str(r[idx]).strip() if 0 <= idx < len(r) and r[idx] is not None else ""


def _trocear_texto(texto: str, max_chars: int = 1100, solape: int = 180) -> list[str]:
    t = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", str(texto or "")).strip()
    t = re.sub(r"[ \t]{2,}", " ", t)
    if not t:
        return []
    if len(t) <= max_chars:
        return [t]
    chunks, ini = [], 0
    while ini < len(t) and len(chunks) < 28:
        fin = min(len(t), ini + max_chars)
        if fin < len(t):
            corte = max(t.rfind(". ", ini + max_chars // 2, fin), t.rfind("\n", ini + max_chars // 2, fin))
            if corte > ini:
                fin = corte + 1
        frag = t[ini:fin].strip()
        if frag:
            chunks.append(frag)
        if fin >= len(t):
            break
        ini = max(ini + 1, fin - solape)
    return chunks


def _descargar_drive_archivo(drive_svc, nombre: str) -> tuple[bytes, str]:
    try:
        res = drive_svc.files().list(
            q=f"name = '{nombre}' and trashed = false",
            orderBy="modifiedTime desc",
            pageSize=2,
            fields="files(id)",
            includeItemsFromAllDrives=True,
            supportsAllDrives=True,
        ).execute()
        files = res.get("files") or []
        if not files:
            return b"", ""
        fid = files[0]["id"]
        with io.BytesIO() as fh:
            dl = MediaIoBaseDownload(fh, drive_svc.files().get_media(fileId=fid, supportsAllDrives=True))
            done = False
            while not done:
                _, done = dl.next_chunk()
            return fh.getvalue(), fid
    except Exception:
        return b"", ""


def _subir_gz_drive(data_bytes: bytes, nombre: str, old_fid: str) -> str:
    if not DRIVE_UPLOAD_URL or not data_bytes:
        return old_fid
    pay = {
        "folderId": "PUBLICACIONES",
        "fileName": nombre,
        "mimeType": "application/gzip",
        "fileBase64": base64.b64encode(data_bytes).decode("utf-8"),
    }
    if WEBAPP_SECRET:
        pay["secret"] = WEBAPP_SECRET
    try:
        r = requests.post(DRIVE_UPLOAD_URL, json=pay, timeout=60)
        if r.status_code == 200 and r.text.strip().startswith("{"):
            new_id = str(r.json().get("id") or "")
            if new_id:
                if old_fid and old_fid != new_id:
                    dp = {"accion": "eliminar_archivo", "fileId": old_fid}
                    if WEBAPP_SECRET:
                        dp["secret"] = WEBAPP_SECRET
                    try:
                        requests.post(DRIVE_UPLOAD_URL, json=dp, timeout=20)
                    except Exception:
                        pass
                return new_id
    except Exception as e:
        print(f"   ⚠️ Error subiendo índice RAG a Drive: {e}")
    return old_fid


def _init_sqlite_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=OFF;")
    conn.execute("PRAGMA synchronous=OFF;")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS chunks_meta (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chunk_hash TEXT UNIQUE,
            origen TEXT,
            signatura TEXT,
            fecha TEXT,
            anio INTEGER,
            entidad TEXT,
            drive_url TEXT,
            texto_original TEXT
        )
    """)
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
            signatura,
            entidad,
            fecha,
            texto_norm,
            content='',
            tokenize='unicode61 remove_diacritics 2'
        )
    """)
    return conn


def _insertar_chunk(conn: sqlite3.Connection, origen: str, sig: str, fecha: str, entidad: str, url: str, texto: str) -> int:
    m_y = re.search(r"\b(1[5-9]\d{2}|20\d{2})\b", f"{fecha} {sig}")
    anio = int(m_y.group(1)) if m_y else 0
    agregados = 0
    for idx, ch in enumerate(_trocear_texto(texto)):
        h = hashlib.md5(f"{origen}|{sig}|{idx}|{ch[:120]}".encode("utf-8")).hexdigest()[:16]
        cur = conn.execute(
            "INSERT OR IGNORE INTO chunks_meta (chunk_hash, origen, signatura, fecha, anio, entidad, drive_url, texto_original) VALUES (?,?,?,?,?,?,?,?)",
            (h, origen, sig[:120], fecha[:40], anio, entidad[:120], url[:280], ch),
        )
        if cur.rowcount > 0:
            rowid = cur.lastrowid
            conn.execute(
                "INSERT INTO chunks_fts (rowid, signatura, entidad, fecha, texto_norm) VALUES (?,?,?,?,?)",
                (rowid, _norm(sig), _norm(entidad), _norm(fecha), _norm(ch)),
            )
            agregados += 1
    return agregados


def construir_indice_rag(sheets_svc, drive_svc, db_path: str) -> dict:
    if os.path.exists(db_path):
        os.remove(db_path)
    conn = _init_sqlite_db(db_path)
    conteos = {}
    try:
        # 1) Hemeroteca
        n = 0
        rows_h = _leer_rango(sheets_svc, "'Hemeroteca'!A1:M")
        for r in rows_h[1:]:
            arch = _cel(r, 0)
            if not arch or "descartad" in _norm(_cel(r, 7)):
                continue
            txt = "\n".join(filter(None, [_cel(r, 4), _cel(r, 5), _cel(r, 10), _cel(r, 11)]))
            n += _insertar_chunk(conn, "HEMEROTECA", f"{_cel(r, 2)} / {arch}", _cel(r, 1), _cel(r, 3), _cel(r, 9), txt)
        conteos["HEMEROTECA"] = n

        # 2) Libro_Paginas
        n = 0
        for r in _leer_rango(sheets_svc, "'Libro_Paginas'!A2:W"):
            if not _cel(r, 0) or _cel(r, 19).upper() == "DESCARTADA_LIBRO":
                continue
            txt = "\n".join(filter(None, [_cel(r, 7), _cel(r, 8), _cel(r, 9), _cel(r, 15)]))
            n += _insertar_chunk(conn, "LIBRO_SS", f"{_cel(r, 13)} / {_cel(r, 14)}", _cel(r, 5), _cel(r, 2), _cel(r, 16), txt)
        conteos["LIBRO_SS"] = n

        # 3) Salzillo_Documentos
        n = 0
        for r in _leer_rango(sheets_svc, "'Salzillo_Documentos'!A2:N"):
            if not _cel(r, 0):
                continue
            txt = "\n".join(filter(None, [_cel(r, 4), _cel(r, 6), _cel(r, 7), _cel(r, 8), _cel(r, 9)]))
            n += _insertar_chunk(conn, "SALZILLO_DOC", _cel(r, 3), _cel(r, 2) or _cel(r, 1), _cel(r, 5), _cel(r, 11), txt)
        conteos["SALZILLO_DOC"] = n

        # 4) Salzillo_Propiedades
        n = 0
        for r in _leer_rango(sheets_svc, "'Salzillo_Propiedades'!A2:Q"):
            if len(r) < 6:
                continue
            txt = f"{_cel(r, 4)} | Ubicación: {_cel(r, 5)} ({_cel(r, 6)}) | Partes: {_cel(r, 3)} | Ext: {_cel(r, 10)} | Importe: {_cel(r, 11)} | {_cel(r, 13)}"
            n += _insertar_chunk(conn, "SALZILLO_PROP", _cel(r, 2), _cel(r, 1) or _cel(r, 0), _cel(r, 7) or _cel(r, 4), _cel(r, 14), txt)
        conteos["SALZILLO_PROP"] = n

        # 5) Salzillo_Obras_Contratos
        n = 0
        for r in _leer_rango(sheets_svc, "'Salzillo_Obras_Contratos'!A2:L"):
            if len(r) < 5:
                continue
            txt = f"Autor: {_cel(r, 3)} | Obra: {_cel(r, 4)} | Comitente: {_cel(r, 5)} | Lugar: {_cel(r, 6)} | Precio: {_cel(r, 7)} | Condiciones: {_cel(r, 9)}"
            n += _insertar_chunk(conn, "SALZILLO_OBRA", _cel(r, 2), _cel(r, 1) or _cel(r, 0), _cel(r, 4), _cel(r, 11), txt)
        conteos["SALZILLO_OBRA"] = n

        # 6) Salzillo_Hemeroteca_Cruce
        n = 0
        for r in _leer_rango(sheets_svc, "'Salzillo_Hemeroteca_Cruce'!A2:N"):
            if len(r) < 11 or _cel(r, 13).upper() == "DESCARTADO":
                continue
            txt = f"{_cel(r, 7)} | Tags: {_cel(r, 9)} | {_cel(r, 10)} | {_cel(r, 11)}"
            n += _insertar_chunk(conn, "SALZILLO_CRUCE", f"{_cel(r, 5)} / {_cel(r, 6)}", _cel(r, 4) or _cel(r, 3), _cel(r, 7), _cel(r, 12), txt)
        conteos["SALZILLO_CRUCE"] = n

        # 7) Caché OCR cruda en Drive (510+ PDFs históricos ya escaneados)
        n = 0
        raw_ocr, _ = _descargar_drive_archivo(drive_svc, CACHE_OCR_NOMBRE)
        if raw_ocr:
            try:
                data_ocr = json.loads(gzip.decompress(raw_ocr).decode("utf-8"))
                for fid, pags_map in (data_ocr.items() if isinstance(data_ocr, dict) else []):
                    if not isinstance(pags_map, dict):
                        continue
                    url_d = f"https://drive.google.com/file/d/{fid}/view"
                    for pnum, txt_p in pags_map.items():
                        n += _insertar_chunk(conn, "DRIVE_OCR", f"{fid[:10]} p.{pnum}", "", "PDF Hemeroteca", url_d, str(txt_p or ""))
            except Exception as e_ocr:
                print(f"   ⚠️ Aviso leyendo caché OCR: {e_ocr}")
        conteos["DRIVE_OCR"] = n

        conn.commit()
        conn.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('optimize')")
        conn.commit()
        tot = conn.execute("SELECT COUNT(*) FROM chunks_meta").fetchone()[0]
        return {"total_fragmentos": tot, "desglose": conteos}
    finally:
        conn.close()


def _preparar_query_fts5(pregunta: str) -> tuple[str, list[str]]:
    norm_q = _norm(pregunta)
    toks = [w for w in re.findall(r"[a-z0-9]{2,}", norm_q) if w not in _STOP_ES]
    if not toks:
        toks = re.findall(r"[a-z0-9]{2,}", norm_q)[:6]
    if not toks:
        return "", []
    expr_or = " OR ".join(f'"{t}"*' if len(t) >= 4 else f'"{t}"' for t in toks[:12])
    return expr_or, toks


def consultar_rag_db(db_path: str, pregunta: str, top_k: int = 12, origen_filtro: str = "") -> list[dict]:
    fts_q, toks = _preparar_query_fts5(pregunta)
    if not fts_q or not os.path.exists(db_path):
        return []
    anios_q = [int(y) for y in re.findall(r"\b(1[5-9]\d{2}|20\d{2})\b", pregunta)]
    conn = sqlite3.connect(db_path)
    try:
        sql = """
            SELECT m.origen, m.signatura, m.fecha, m.anio, m.entidad, m.drive_url, m.texto_original,
                   bm25(chunks_fts, 2.2, 1.8, 1.2, 1.0) AS rank_bm25
            FROM chunks_fts
            JOIN chunks_meta m ON m.id = chunks_fts.rowid
            WHERE chunks_fts MATCH ?
        """
        params = [fts_q]
        if origen_filtro:
            sql += " AND m.origen = ?"
            params.append(origen_filtro)
        sql += " ORDER BY rank_bm25 LIMIT ?"
        params.append(max(20, top_k * 3))
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        rows = []
    finally:
        conn.close()

    # Re-ranking ligero por cobertura de términos y coincidencia exacta de año
    scored = []
    for orig, sig, fec, anio, ent, url, txt, b_score in rows:
        t_n = _norm(f"{sig} {ent} {fec} {txt}")
        cobertura = sum(1 for t in toks if t in t_n) / max(1, len(toks))
        bonus_anio = 0.45 if (anios_q and anio in anios_q) else 0.0
        sc_final = (-float(b_score)) * 0.6 + cobertura * 2.5 + bonus_anio
        scored.append((sc_final, {
            "origen": orig, "signatura": sig, "fecha": fec, "anio": anio,
            "entidad": ent, "drive_url": url, "texto": txt, "score": round(sc_final, 3),
        }))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [it for _, it in scored[:top_k]]


def responder_pregunta_rag(pregunta: str, fragmentos: list[dict]) -> str:
    if not fragmentos:
        return "No hay fragmentos coincidentes en el índice actual."
    if ia_comite is None:
        return "ia_comite no disponible; revisa los fragmentos recuperados."
    dossier = "\n\n".join(
        f"[S{i} | {f['origen']} | {f['fecha'] or 's/f'} | {f['signatura']} | {f['entidad']}]\n{f['texto']}"
        for i, f in enumerate(fragmentos, start=1)
    )
    prompt = (
        "Eres Historiador Archivero de 'Las Correlativas Murcianas' en modo RAG DE FUENTE CERRADA.\n"
        f"Pregunta del investigador: «{pregunta}»\n\n"
        "REGLAS INQUEBRANTABLES:\n"
        "1. Responde ÚNICAMENTE con los hechos, cifras, fechas, nombres y citas « » presentes en [S1..SN].\n"
        "2. Cita cada afirmación con su etiqueta exacta ([S1], [S3]...).\n"
        "3. Si un dato NO consta en los fragmentos, dilo claramente sin inventar.\n\n"
        f"FRAGMENTOS RECUPERADOS:\n{dossier[:14000]}\n\n"
        'SOLO JSON: {"respuesta":"Respuesta clara y rigurosa con citas [S#]","lagunas":"Qué falta por confirmar si procede"}'
    )
    d = ia_comite.analizar_texto_multimotor(prompt, max_seg=90)
    if not isinstance(d, dict):
        return "Sin respuesta IA; los fragmentos literales han quedado guardados abajo."
    resp = str(d.get("respuesta") or "").strip()
    lag = str(d.get("lagunas") or "").strip()
    return f"{resp}" + (f"\n\nLagunas detectadas: {lag}" if lag else "")


def _guardar_consulta_sheet(sheets_svc, pregunta: str, respuesta: str, fragmentos: list[dict]):
    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    tabs = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if TAB_RAG_RES not in tabs:
        _sheets_exec(sheets_svc.spreadsheets().batchUpdate(spreadsheetId=SHEET_ID, body={"requests": [{"addSheet": {"properties": {"title": TAB_RAG_RES}}}]}))
        _sheets_exec(sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID, range=f"'{TAB_RAG_RES}'!A1", valueInputOption="RAW",
            body={"values": [["Fecha_ES", "Pregunta", "Respuesta_RAG", "Num_Fuentes", "Fuentes_Resumen"]]},
        ))
    res_f = " | ".join(f"[S{i}] {f['origen']} {f['signatura']} ({f['fecha'] or 's/f'})" for i, f in enumerate(fragmentos[:8], start=1))
    _sheets_exec(sheets_svc.spreadsheets().values().append(
        spreadsheetId=SHEET_ID, range=f"'{TAB_RAG_RES}'!A:E", valueInputOption="RAW",
        body={"values": [[datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M"), pregunta, respuesta[:3500], len(fragmentos), res_f[:1000]]]},
    ))


def main() -> int:
    t0 = time.time()
    os.makedirs(OUT_DIR, exist_ok=True)
    print("==========================================================")
    print(f"  ARCHIVO RAG HÍBRIDO (SQLite FTS5 + BM25) | Modo: {MODO_RAG}")
    print("==========================================================")

    sa_json = json.loads(SA_KEY_RAW)
    creds = service_account.Credentials.from_service_account_info(
        sa_json, scopes=["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.readonly"],
    )
    sheets_svc = build("sheets", "v4", credentials=creds)
    drive_svc = build("drive", "v3", credentials=creds)

    with tempfile.TemporaryDirectory() as td:
        db_path = os.path.join(td, "archivo_rag.db")
        if MODO_RAG == "indexar":
            _, old_fid = _descargar_drive_archivo(drive_svc, RAG_DB_NOMBRE)
            stats = construir_indice_rag(sheets_svc, drive_svc, db_path)
            with open(db_path, "rb") as fb:
                gz_b = gzip.compress(fb.read())
            _subir_gz_drive(gz_b, RAG_DB_NOMBRE, old_fid)
            with open(os.path.join(OUT_DIR, "rag_stats.json"), "w", encoding="utf-8") as fj:
                json.dump(stats, fj, ensure_ascii=False, indent=2)
            print(f"   ✓ Índice RAG construido y subido ({len(gz_b) // 1024} KB gzip): {stats['total_fragmentos']} fragmentos | {stats['desglose']}")
            return 0

        if not PREGUNTA_RAG:
            print("❌ Indica una consulta en 'pregunta'.")
            return 1

        raw_gz, _ = _descargar_drive_archivo(drive_svc, RAG_DB_NOMBRE)
        if not raw_gz:
            print("-> No había índice previo; construyendo índice por primera vez...")
            stats = construir_indice_rag(sheets_svc, drive_svc, db_path)
            with open(db_path, "rb") as fb:
                _subir_gz_drive(gzip.compress(fb.read()), RAG_DB_NOMBRE, "")
            print(f"   ✓ Índice inicial creado: {stats['total_fragmentos']} fragmentos.")
        else:
            with open(db_path, "wb") as fb:
                fb.write(gzip.decompress(raw_gz))

        hits = consultar_rag_db(db_path, PREGUNTA_RAG, top_k=TOP_K_RAG, origen_filtro=ORIGEN_FILTRO)
        print(f"   ⚡ Encontrados {len(hits)} fragmentos en {int((time.time() - t0) * 1000)}ms:")
        for i, h in enumerate(hits, start=1):
            print(f"   [S{i}] ({h['origen']} | {h['fecha'] or 's/f'} | {h['signatura']} | score={h['score']}) {h['texto'][:220].replace(chr(10), ' ')}")
            if h["drive_url"]:
                print(f"        🔗 {h['drive_url']}")

        respuesta = ""
        if MODO_RAG == "preguntar":
            respuesta = responder_pregunta_rag(PREGUNTA_RAG, hits)
            print("\n=== RESPUESTA RAG (FUENTE CERRADA) ===\n" + respuesta)
            _guardar_consulta_sheet(sheets_svc, PREGUNTA_RAG, respuesta, hits)

        with open(os.path.join(OUT_DIR, "resultado_rag.json"), "w", encoding="utf-8") as fr:
            json.dump({"pregunta": PREGUNTA_RAG, "respuesta": respuesta, "fuentes": hits}, fr, ensure_ascii=False, indent=2)

    print(f"[FIN RAG] Tiempo total: {time.time() - t0:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)