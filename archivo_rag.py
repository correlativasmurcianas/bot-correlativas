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

try:
    from rapidfuzz import fuzz as _rf_fuzz
except ImportError:
    _rf_fuzz = None

try:
    import sqlite_vec
    from fastembed import TextEmbedding

    _VEC_OK = True
except ImportError:
    sqlite_vec = None
    TextEmbedding = None
    _VEC_OK = False

from herramientas_respaldo import ranking_bm25s, reranking_flashrank

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)


def _parse_int_seguro(val: object, defecto: int, minimo: int, maximo: int) -> int:
    try:
        n = int(str(val or "").strip() or defecto)
    except ValueError:
        n = defecto
    return max(minimo, min(maximo, n))


RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()
WEBAPP_SECRET = os.environ.get("WEBAPP_SECRET", "").strip()

MODO_RAG = os.environ.get("MODO_RAG", "indexar").strip().lower()
PREGUNTA_RAG = os.environ.get("PREGUNTA_RAG", "").strip()
TOP_K_RAG = _parse_int_seguro(os.environ.get("TOP_K_RAG", "12"), 12, 3, 25)
_ORIGEN_RAW = os.environ.get("ORIGEN_FILTRO", "").strip().upper()
ORIGEN_FILTRO = "" if _ORIGEN_RAW in ("", "TODAS", "TODOS", "ALL") else _ORIGEN_RAW

RAG_DB_NOMBRE = "indice_rag_archivo.db.gz"
CACHE_OCR_NOMBRE = "cache_ocr_buscador.json.gz"
TAB_RAG_RES = "RAG_Consultas"
TAB_RAG_ESTADO = "RAG_Estado"
OUT_DIR = os.path.join(os.getcwd(), "out_rag")

RAG_EMBED_MODEL = os.environ.get(
    "RAG_EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
).strip()
RAG_EMBED_DIM = _parse_int_seguro(os.environ.get("RAG_EMBED_DIM", "384"), 384, 64, 4096)
RAG_MAX_NEW_EMBS = _parse_int_seguro(os.environ.get("RAG_MAX_NEW_EMBS", "6000"), 6000, 100, 20000)
RAG_EMB_MAX_SEG = _parse_int_seguro(os.environ.get("RAG_EMB_MAX_SEG", "360"), 360, 30, 500)
RAG_BM25S = os.environ.get("RAG_BM25S", "auto").strip().lower()
_RRF_K = 60.0

_STOP_ES = {
    "de", "la", "el", "en", "y", "a", "los", "las", "del", "se", "por", "un", "una",
    "unos", "unas", "con", "no", "su", "para", "al", "lo", "como", "mas", "pero",
    "sus", "le", "ya", "que", "sobre", "entre", "esta", "este", "estos", "estas",
    "esa", "eso", "esos", "esas", "fue", "fueron", "era", "son", "sin", "cuando",
    "donde", "quien", "cual", "hay", "todo", "todos", "ante", "bajo", "desde",
    "hasta", "tras",
}

try:
    TZ_ES = ZoneInfo("Europe/Madrid")
except Exception:
    TZ_ES = timezone(timedelta(hours=1))

_HTTP = requests.Session()
_EMBEDDER_CACHE = None


def _log_seguro(msg: object) -> str:
    s = str(msg)
    return s.replace(WEBAPP_SECRET, "***") if WEBAPP_SECRET else s


def _norm(txt: str) -> str:
    dehyph = re.sub(r"(\w)-\s*\n\s*(\w)", r"\1\2", str(txt or ""))
    return "".join(
        c for c in unicodedata.normalize("NFD", dehyph) if unicodedata.category(c) != "Mn"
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
        except (requests.exceptions.RequestException, TimeoutError, OSError):
            if intento < 3:
                time.sleep(5 * (intento + 1))
                continue
            raise


def _leer_rango(sheets_svc, rango: str) -> list[list]:
    try:
        return (
            _sheets_exec(
                sheets_svc.spreadsheets().values().get(spreadsheetId=SHEET_ID, range=rango)
            ).get("values", [])
        )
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
            corte = max(
                t.rfind(". ", ini + max_chars // 2, fin),
                t.rfind("\n", ini + max_chars // 2, fin),
            )
            if corte > ini:
                fin = corte + 1
        frag = t[ini:fin].strip()
        if frag:
            chunks.append(frag)
        if fin >= len(t):
            break
        ini = max(ini + 1, fin - solape)
    return chunks


def _buscar_drive_file_id(drive_svc, nombre: str) -> str:
    for intento in range(2):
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
            return str(files[0]["id"]) if files else ""
        except Exception:
            if intento == 0:
                time.sleep(2.0)
    return ""


def _descargar_drive_archivo(drive_svc, nombre: str) -> tuple[bytes, str, bool]:
    """Devuelve (bytes, file_id, existia_y_fallo_descarga)."""
    fid = _buscar_drive_file_id(drive_svc, nombre)
    if not fid:
        return b"", "", False
    for intento in range(2):
        try:
            with io.BytesIO() as fh:
                dl = MediaIoBaseDownload(
                    fh, drive_svc.files().get_media(fileId=fid, supportsAllDrives=True)
                )
                done = False
                while not done:
                    _, done = dl.next_chunk()
                return fh.getvalue(), fid, False
        except Exception:
            if intento == 0:
                time.sleep(2.5)
    return b"", fid, True


def _leer_estado_rag(sheets_svc) -> dict[str, str]:
    try:
        rows = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_RAG_ESTADO}'!A2:C",
        ).execute().get("values", [])
    except Exception:
        return {}
    estado: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, list) or len(row) < 2:
            continue
        clave = str(row[0]).strip()
        valor = str(row[1]).strip()
        if clave and valor:
            estado[clave] = valor
    return estado


def _guardar_estado_rag(sheets_svc, clave: str, valor: str) -> None:
    if not sheets_svc or not clave or not valor:
        return
    try:
        meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
        tabs = {str(s["properties"]["title"]) for s in meta.get("sheets", [])}
        if TAB_RAG_ESTADO not in tabs:
            _sheets_exec(
                sheets_svc.spreadsheets().batchUpdate(
                    spreadsheetId=SHEET_ID,
                    body={"requests": [{"addSheet": {"properties": {"title": TAB_RAG_ESTADO}}}]},
                )
            )
            _sheets_exec(
                sheets_svc.spreadsheets().values().update(
                    spreadsheetId=SHEET_ID,
                    range=f"'{TAB_RAG_ESTADO}'!A1:C1",
                    valueInputOption="RAW",
                    body={"values": [["Clave", "Valor", "Actualizado"]]},
                )
            )
        rows = _sheets_exec(
            sheets_svc.spreadsheets().values().get(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_RAG_ESTADO}'!A2:C",
            )
        ).get("values", [])
        fila = None
        for idx, row in enumerate(rows, start=2):
            if isinstance(row, list) and row and str(row[0]).strip() == clave:
                fila = idx
                break
        ahora = datetime.now(TZ_ES).strftime("%Y-%m-%d %H:%M:%S")
        vals = [[clave, valor, ahora]]
        if fila is not None:
            _sheets_exec(
                sheets_svc.spreadsheets().values().update(
                    spreadsheetId=SHEET_ID,
                    range=f"'{TAB_RAG_ESTADO}'!A{fila}:C{fila}",
                    valueInputOption="RAW",
                    body={"values": vals},
                )
            )
        else:
            _sheets_exec(
                sheets_svc.spreadsheets().values().append(
                    spreadsheetId=SHEET_ID,
                    range=f"'{TAB_RAG_ESTADO}'!A:C",
                    valueInputOption="RAW",
                    body={"values": vals},
                )
            )
    except Exception as e:
        print(f"   ⚠️ No se pudo guardar estado RAG en Sheets: {_log_seguro(e)[:160]}")


def _buscar_drive_personal_archivo(nombre: str) -> list[str]:
    """Busca en el Drive personal vía Apps Script (el service account no lista esos archivos)."""
    if not DRIVE_UPLOAD_URL or not nombre:
        return []
    pay: dict[str, str] = {"accion": "buscar_archivo_drive_personal", "nombre": nombre}
    if WEBAPP_SECRET:
        pay["secret"] = WEBAPP_SECRET
    try:
        r = _HTTP.post(DRIVE_UPLOAD_URL, json=pay, allow_redirects=False, timeout=18)
        texto = ""
        if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
            recho = _HTTP.get(r.headers["Location"], timeout=18)
            if recho.status_code == 200:
                texto = recho.text.strip()
        elif r.status_code == 200:
            texto = r.text.strip()
        if not texto.startswith("{"):
            return []
        data: object = json.loads(texto)
        if not isinstance(data, dict):
            return []
        files = data.get("files")
        if not isinstance(files, list):
            return []
        ids: list[str] = []
        for item in files:
            if not isinstance(item, dict):
                continue
            fid = str(item.get("id") or "").strip()
            if fid and fid not in ids:
                ids.append(fid)
        return ids
    except Exception as e:
        print(f"   ⚠️ No se pudo consultar Drive vía Apps Script: {_log_seguro(e)[:160]}")
        return []


def _descargar_publico_drive(fid: str) -> bytes:
    if not fid:
        return b""
    try:
        r = _HTTP.get(
            "https://drive.usercontent.google.com/download",
            params={"id": fid, "export": "download", "confirm": "t"},
            timeout=50,
        )
        if r.status_code != 200 or len(r.content) < 100:
            return b""
        ctype = str(r.headers.get("Content-Type") or "").lower()
        if "text/html" in ctype:
            return b""
        return r.content
    except Exception:
        return b""


def _descargar_drive_por_id(drive_svc, fid: str) -> bytes:
    if not fid:
        return b""
    try:
        with io.BytesIO() as fh:
            dl = MediaIoBaseDownload(
                fh, drive_svc.files().get_media(fileId=fid, supportsAllDrives=True)
            )
            done = False
            while not done:
                _, done = dl.next_chunk()
            return fh.getvalue()
    except Exception:
        return b""


def _descargar_recurso_drive(
    drive_svc,
    sheets_svc,
    nombre: str,
    clave_estado: str,
) -> tuple[bytes, str, bool]:
    """Descarga un recurso de Drive propio usando Sheets + Apps Script + enlace público como respaldo."""
    estado = _leer_estado_rag(sheets_svc) if sheets_svc is not None else {}
    fid = estado.get(clave_estado, "").strip()
    candidatos: list[str] = []
    if fid:
        candidatos.append(fid)
    try:
        res = drive_svc.files().list(
            q=f"name = '{nombre}' and trashed = false",
            orderBy="modifiedTime desc",
            pageSize=2,
            fields="files(id)",
            includeItemsFromAllDrives=True,
            supportsAllDrives=True,
        ).execute()
        for item in res.get("files") or []:
            fid_api = str(item.get("id") or "").strip()
            if fid_api and fid_api not in candidatos:
                candidatos.append(fid_api)
    except Exception as e:
        print(f"   [archivo_rag L372] {type(e).__name__}: {str(e)[:60]}")
    for fid_apps in _buscar_drive_personal_archivo(nombre):
        if fid_apps not in candidatos:
            candidatos.append(fid_apps)
    if not candidatos:
        return b"", "", False
    for f_cand in candidatos[:8]:
        raw = _descargar_drive_por_id(drive_svc, f_cand)
        if not raw:
            raw = _descargar_publico_drive(f_cand)
        if raw:
            if sheets_svc is not None and f_cand != fid:
                _guardar_estado_rag(sheets_svc, clave_estado, f_cand)
            return raw, f_cand, False
    return b"", candidatos[0], True


def _subir_gz_drive(
    data_bytes: bytes,
    nombre: str,
    old_fid: str,
    sheets_svc=None,
    clave_estado: str = "",
) -> str:
    if not DRIVE_UPLOAD_URL or not data_bytes:
        print("   ⚠️ No se sube el índice RAG: falta DRIVE_UPLOAD_URL o datos.")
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
        r = _HTTP.post(DRIVE_UPLOAD_URL, json=pay, timeout=60)
        new_id = ""
        if r.status_code == 200 and r.text.strip().startswith("{"):
            data_resp: object = json.loads(r.text)
            if isinstance(data_resp, dict):
                new_id = str(data_resp.get("id") or "").strip()
        if new_id:
            if old_fid and old_fid != new_id:
                dp = {"accion": "eliminar_archivo", "fileId": old_fid}
                if WEBAPP_SECRET:
                    dp["secret"] = WEBAPP_SECRET
                try:
                    _HTTP.post(DRIVE_UPLOAD_URL, json=dp, timeout=20)
                except Exception as e:
                    print(f"   [archivo_rag L422] {type(e).__name__}: {str(e)[:60]}")
            if sheets_svc is not None and clave_estado:
                _guardar_estado_rag(sheets_svc, clave_estado, new_id)
            return new_id
        print(f"   ⚠️ Drive no devolvió id al subir '{nombre}' (HTTP {r.status_code}); se conserva el anterior.")
    except Exception as e:
        print(f"   ⚠️ Error subiendo índice RAG a Drive: {_log_seguro(e)}")
    return old_fid


def _obtener_embedder():
    global _EMBEDDER_CACHE
    if not _VEC_OK or TextEmbedding is None:
        return None
    if _EMBEDDER_CACHE is None:
        kwargs: dict = {"model_name": RAG_EMBED_MODEL}
        cache_dir = os.environ.get("FASTEMBED_CACHE_PATH", "").strip()
        if not cache_dir and os.path.isdir("/opt/models_cache/fastembed") and os.access("/opt/models_cache/fastembed", os.R_OK):
            cache_dir = "/opt/models_cache/fastembed"
        if cache_dir:
            kwargs["cache_dir"] = cache_dir
        _EMBEDDER_CACHE = TextEmbedding(**kwargs)
    return _EMBEDDER_CACHE


def _cargar_sqlite_vec(conn: sqlite3.Connection) -> bool:
    if not _VEC_OK or sqlite_vec is None:
        return False
    try:
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        conn.enable_load_extension(False)
        return True
    except Exception as e:
        print(f"   [Aviso sqlite-vec] No se pudo cargar extensión vectorial: {e}")
        return False


def _vec_to_blob(vec) -> bytes:
    if hasattr(vec, "tolist"):
        vals = [float(x) for x in vec.tolist()]
    else:
        vals = [float(x) for x in vec]
    return sqlite_vec.serialize_float32(vals)


def _init_sqlite_db(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA journal_mode=OFF;")
    conn.execute("PRAGMA synchronous=OFF;")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS rag_info (
            k TEXT PRIMARY KEY,
            v TEXT
        )
    """)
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
    if _cargar_sqlite_vec(conn):
        conn.execute(
            f"CREATE VIRTUAL TABLE IF NOT EXISTS chunks_vec USING vec0("
            f"embedding float[{RAG_EMBED_DIM}] distance_metric=cosine)"
        )
    return conn


def _cargar_embeddings_previos(prev_db_path: str) -> dict[str, bytes]:
    if not _VEC_OK or not prev_db_path or not os.path.exists(prev_db_path):
        return {}
    conn = sqlite3.connect(prev_db_path)
    try:
        if not _cargar_sqlite_vec(conn):
            return {}
        tablas = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')").fetchall()
        }
        if "rag_info" not in tablas or "chunks_vec" not in tablas or "chunks_meta" not in tablas:
            return {}
        info = dict(conn.execute("SELECT k, v FROM rag_info").fetchall())
        if info.get("embed_model") != RAG_EMBED_MODEL or info.get("embed_dim") != str(RAG_EMBED_DIM):
            print("   -> Modelo/dimensión de embeddings cambió; se recalcularán vectores.")
            return {}
        hash_por_id = dict(conn.execute("SELECT id, chunk_hash FROM chunks_meta").fetchall())
        prev_map: dict[str, bytes] = {}
        for rowid, blob in conn.execute("SELECT rowid, embedding FROM chunks_vec").fetchall():
            h = hash_por_id.get(rowid)
            if h and blob:
                prev_map[h] = bytes(blob)
        return prev_map
    except Exception:
        return {}
    finally:
        conn.close()


def _insertar_chunk(
    conn: sqlite3.Connection,
    origen: str,
    sig: str,
    fecha: str,
    entidad: str,
    url: str,
    texto: str,
) -> int:
    m_y = re.search(r"\b(1[5-9]\d{2}|20\d{2})\b", f"{fecha} {sig}")
    anio = int(m_y.group(1)) if m_y else 0
    agregados = 0
    for idx, ch in enumerate(_trocear_texto(texto)):
        h = hashlib.md5(
            f"{origen}|{sig}|{idx}|{ch[:120]}".encode("utf-8"),
            usedforsecurity=False,
        ).hexdigest()[:16]
        cur = conn.execute(
            "INSERT OR IGNORE INTO chunks_meta "
            "(chunk_hash, origen, signatura, fecha, anio, entidad, drive_url, texto_original) "
            "VALUES (?,?,?,?,?,?,?,?)",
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


def _indexar_vectores_incremental(conn: sqlite3.Connection, prev_embs: dict[str, bytes]) -> dict:
    if not _VEC_OK:
        return {"activo": False, "reutilizados": 0, "nuevos": 0, "pendientes": 0}
    tablas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master").fetchall()}
    if "chunks_vec" not in tablas:
        return {"activo": False, "reutilizados": 0, "nuevos": 0, "pendientes": 0}

    reutilizados = 0
    faltantes: list[tuple[int, str]] = []
    for rowid, chash, sig, ent, fec, txt in conn.execute(
        "SELECT id, chunk_hash, signatura, entidad, fecha, texto_original FROM chunks_meta ORDER BY id"
    ).fetchall():
        blob = prev_embs.get(chash)
        if blob is not None:
            conn.execute("INSERT OR REPLACE INTO chunks_vec (rowid, embedding) VALUES (?, ?)", (rowid, blob))
            reutilizados += 1
        else:
            texto_emb = f"{ent} | {sig} | {fec}\n{txt}"[:900]
            faltantes.append((rowid, texto_emb))

    nuevos = 0
    pendientes = len(faltantes)
    if faltantes:
        try:
            embedder = _obtener_embedder()
        except Exception as e_emb:
            print(f"   [Aviso fastembed] No se pudo cargar '{RAG_EMBED_MODEL}': {e_emb}")
            embedder = None
        if embedder is not None:
            t_emb = time.time()
            lote_lim = faltantes[:RAG_MAX_NEW_EMBS]
            batch_size = 32
            for ini in range(0, len(lote_lim), batch_size):
                if (time.time() - t_emb) > RAG_EMB_MAX_SEG:
                    break
                sub = lote_lim[ini : ini + batch_size]
                vecs = list(embedder.embed([t for _, t in sub], batch_size=batch_size))
                for (rid, _), vec in zip(sub, vecs, strict=True):
                    conn.execute(
                        "INSERT OR REPLACE INTO chunks_vec (rowid, embedding) VALUES (?, ?)",
                        (rid, _vec_to_blob(vec)),
                    )
                    nuevos += 1
            pendientes = max(0, len(faltantes) - nuevos)

    conn.execute("INSERT OR REPLACE INTO rag_info (k, v) VALUES ('embed_model', ?)", (RAG_EMBED_MODEL,))
    conn.execute("INSERT OR REPLACE INTO rag_info (k, v) VALUES ('embed_dim', ?)", (str(RAG_EMBED_DIM),))
    return {"activo": True, "reutilizados": reutilizados, "nuevos": nuevos, "pendientes": pendientes}


def construir_indice_rag(sheets_svc, drive_svc, db_path: str, prev_db_path: str = "") -> dict:
    prev_embs = _cargar_embeddings_previos(prev_db_path) if prev_db_path else {}
    if prev_db_path:
        print(f"   -> Índice previo leído: {len(prev_embs)} vector(es) reutilizables.")
    if os.path.exists(db_path):
        os.remove(db_path)
    conn = _init_sqlite_db(db_path)
    conteos: dict[str, int] = {}
    ocr_fallo = False
    try:
        # 1) Hemeroteca
        n = 0
        for r in _leer_rango(sheets_svc, "'Hemeroteca'!A1:M")[1:]:
            arch = _cel(r, 0)
            if not arch or "descartad" in _norm(_cel(r, 7)):
                continue
            txt = "\n".join(filter(None, [_cel(r, 4), _cel(r, 5), _cel(r, 10), _cel(r, 11)]))
            n += _insertar_chunk(
                conn, "HEMEROTECA", f"{_cel(r, 2)} / {arch}", _cel(r, 1), _cel(r, 3), _cel(r, 9), txt
            )
        conteos["HEMEROTECA"] = n

        # 2) Libro_Paginas
        n = 0
        for r in _leer_rango(sheets_svc, "'Libro_Paginas'!A2:W"):
            if not _cel(r, 0) or _cel(r, 19).upper() == "DESCARTADA_LIBRO":
                continue
            txt = "\n".join(filter(None, [_cel(r, 7), _cel(r, 8), _cel(r, 9), _cel(r, 15)]))
            n += _insertar_chunk(
                conn, "LIBRO_SS", f"{_cel(r, 13)} / {_cel(r, 14)}", _cel(r, 5), _cel(r, 2), _cel(r, 16), txt
            )
        conteos["LIBRO_SS"] = n

        # 3) Salzillo_Documentos
        n = 0
        for r in _leer_rango(sheets_svc, "'Salzillo_Documentos'!A2:N"):
            if not _cel(r, 0):
                continue
            txt = "\n".join(filter(None, [_cel(r, 4), _cel(r, 6), _cel(r, 7), _cel(r, 8), _cel(r, 9)]))
            n += _insertar_chunk(
                conn, "SALZILLO_DOC", _cel(r, 3), _cel(r, 2) or _cel(r, 1), _cel(r, 5), _cel(r, 11), txt
            )
        conteos["SALZILLO_DOC"] = n

        # 4) Salzillo_Propiedades
        n = 0
        for r in _leer_rango(sheets_svc, "'Salzillo_Propiedades'!A2:Q"):
            if len(r) < 6:
                continue
            txt = (
                f"{_cel(r, 4)} | Ubicación: {_cel(r, 5)} ({_cel(r, 6)}) | Partes: {_cel(r, 3)} | "
                f"Ext: {_cel(r, 10)} | Importe: {_cel(r, 11)} | {_cel(r, 13)}"
            )
            n += _insertar_chunk(
                conn,
                "SALZILLO_PROP",
                _cel(r, 2),
                _cel(r, 1) or _cel(r, 0),
                _cel(r, 7) or _cel(r, 4),
                _cel(r, 14),
                txt,
            )
        conteos["SALZILLO_PROP"] = n

        # 5) Salzillo_Obras_Contratos
        n = 0
        for r in _leer_rango(sheets_svc, "'Salzillo_Obras_Contratos'!A2:L"):
            if len(r) < 5:
                continue
            txt = (
                f"Autor: {_cel(r, 3)} | Obra: {_cel(r, 4)} | Comitente: {_cel(r, 5)} | "
                f"Lugar: {_cel(r, 6)} | Precio: {_cel(r, 7)} | Condiciones: {_cel(r, 9)}"
            )
            n += _insertar_chunk(
                conn, "SALZILLO_OBRA", _cel(r, 2), _cel(r, 1) or _cel(r, 0), _cel(r, 4), _cel(r, 11), txt
            )
        conteos["SALZILLO_OBRA"] = n

        # 6) Salzillo_Hemeroteca_Cruce
        n = 0
        for r in _leer_rango(sheets_svc, "'Salzillo_Hemeroteca_Cruce'!A2:N"):
            if len(r) < 11 or _cel(r, 13).upper() == "DESCARTADO":
                continue
            txt = f"{_cel(r, 7)} | Tags: {_cel(r, 9)} | {_cel(r, 10)} | {_cel(r, 11)}"
            n += _insertar_chunk(
                conn,
                "SALZILLO_CRUCE",
                f"{_cel(r, 5)} / {_cel(r, 6)}",
                _cel(r, 4) or _cel(r, 3),
                _cel(r, 7),
                _cel(r, 12),
                txt,
            )
        conteos["SALZILLO_CRUCE"] = n

        # 7) Caché OCR cruda en Drive (510+ PDFs históricos ya escaneados)
        n = 0
        raw_ocr, _, fallo_dl = _descargar_recurso_drive(
            drive_svc, sheets_svc, CACHE_OCR_NOMBRE, "cache_ocr_file_id"
        )
        if fallo_dl:
            ocr_fallo = True
            print("   ⚠️ Fallo temporal descargando caché OCR de Drive.")
        elif raw_ocr:
            try:
                data_ocr = json.loads(gzip.decompress(raw_ocr).decode("utf-8"))
                for fid, pags_map in data_ocr.items() if isinstance(data_ocr, dict) else []:
                    if not isinstance(pags_map, dict):
                        continue
                    url_d = f"https://drive.google.com/file/d/{fid}/view"
                    for pnum, txt_p in pags_map.items():
                        n += _insertar_chunk(
                            conn,
                            "DRIVE_OCR",
                            f"{fid[:10]} p.{pnum}",
                            "",
                            "PDF Hemeroteca",
                            url_d,
                            str(txt_p or ""),
                        )
            except Exception as e_ocr:
                ocr_fallo = True
                print(f"   ⚠️ Aviso leyendo caché OCR: {e_ocr}")
        conteos["DRIVE_OCR"] = n

        conn.commit()
        conn.execute("INSERT INTO chunks_fts(chunks_fts) VALUES('optimize')")
        vec_stats = _indexar_vectores_incremental(conn, prev_embs)
        conn.commit()
        tot = conn.execute("SELECT COUNT(*) FROM chunks_meta").fetchone()[0]
        return {
            "total_fragmentos": tot,
            "desglose": conteos,
            "vectores": vec_stats,
            "ocr_fallo": ocr_fallo,
        }
    finally:
        conn.close()


def _preparar_queries_fts5(pregunta: str) -> tuple[str, str, list[str]]:
    norm_q = _norm(pregunta)
    toks = [w for w in re.findall(r"[a-z0-9]{2,}", norm_q) if w not in _STOP_ES]
    if not toks:
        toks = re.findall(r"[a-z0-9]{2,}", norm_q)[:6]
    if not toks:
        return "", "", []
    vistos: set[str] = set()
    toks_u = [t for t in toks if not (t in vistos or vistos.add(t))][:12]
    terminos_fts = [f'"{t}"*' if (len(t) >= 4 and not t.isdigit()) else f'"{t}"' for t in toks_u]
    expr_and = " AND ".join(terminos_fts[:6]) if len(terminos_fts) >= 2 else ""
    expr_or = " OR ".join(terminos_fts)
    return expr_and, expr_or, toks_u


def _ejecutar_fts_match(
    conn: sqlite3.Connection,
    fts_expr: str,
    origen_filtro: str,
    limite: int,
) -> list[tuple]:
    if not fts_expr:
        return []
    sql = """
        SELECT m.id, m.origen, m.signatura, m.fecha, m.anio, m.entidad, m.drive_url, m.texto_original,
               bm25(chunks_fts, 2.2, 1.8, 1.2, 1.0) AS rank_bm25
        FROM chunks_fts
        JOIN chunks_meta m ON m.id = chunks_fts.rowid
        WHERE chunks_fts MATCH ?
    """
    params: list = [fts_expr]
    if origen_filtro:
        sql += " AND m.origen = ?"
        params.append(origen_filtro)
    sql += " ORDER BY rank_bm25 LIMIT ?"
    params.append(limite)
    try:
        return conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return []


def _ejecutar_bm25s_match(
    conn: sqlite3.Connection,
    pregunta: str,
    origen_filtro: str,
    limite: int,
) -> list[tuple]:
    if RAG_BM25S == "off" or limite <= 0 or not pregunta.strip():
        return []
    sql = (
        "SELECT id, origen, signatura, fecha, anio, entidad, drive_url, texto_original "
        "FROM chunks_meta"
    )
    params: list = []
    if origen_filtro:
        sql += " WHERE origen = ?"
        params.append(origen_filtro)
    sql += " ORDER BY id LIMIT 12000"
    try:
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return []
    if not rows:
        return []
    docs = [_norm(f"{r[2]} {r[5]} {(str(r[7] or ''))[:4000]}") for r in rows]
    pares = ranking_bm25s(docs, _norm(pregunta), top_k=min(max(1, limite), len(rows)))
    out: list[tuple] = []
    for idx, sc in pares:
        r = rows[idx]
        out.append((int(r[0]), r[1], r[2], r[3], r[4], r[5], r[6], r[7], -max(0.0, sc)))
    return out


def _ejecutar_vec_match(
    conn: sqlite3.Connection,
    pregunta: str,
    origen_filtro: str,
    top_k: int,
) -> list[tuple[float, tuple]]:
    if not _VEC_OK:
        return []
    try:
        tablas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master").fetchall()}
        if "chunks_vec" not in tablas or "rag_info" not in tablas:
            return []
        info = dict(conn.execute("SELECT k, v FROM rag_info").fetchall())
        if info.get("embed_model") != RAG_EMBED_MODEL or info.get("embed_dim") != str(RAG_EMBED_DIM):
            return []
        n_vecs = conn.execute("SELECT COUNT(*) FROM chunks_vec").fetchone()[0]
        if n_vecs <= 0:
            return []
        embedder = _obtener_embedder()
        if embedder is None:
            return []
        q_vec = next(iter(embedder.embed([pregunta[:900]])))
        q_blob = _vec_to_blob(q_vec)
        k_req = min(n_vecs, max(60, top_k * (8 if origen_filtro else 4)))
        knn = conn.execute(
            "SELECT rowid, distance FROM chunks_vec WHERE embedding MATCH ? AND k = ? ORDER BY distance",
            (q_blob, k_req),
        ).fetchall()
        if not knn:
            return []
        dist_map = {int(rid): float(dist) for rid, dist in knn}
        ids = list(dist_map.keys())
        ph = ",".join("?" for _ in ids)
        sql = (
            f"SELECT id, origen, signatura, fecha, anio, entidad, drive_url, texto_original "
            f"FROM chunks_meta WHERE id IN ({ph})"
        )
        params: list = list(ids)
        if origen_filtro:
            sql += " AND origen = ?"
            params.append(origen_filtro)
        meta_rows = {int(r[0]): r for r in conn.execute(sql, params).fetchall()}
        out = []
        for rid, dist in knn:
            m = meta_rows.get(int(rid))
            if m is not None:
                sim = max(0.0, 1.0 - float(dist))
                out.append((sim, (*m, 0.0)))
        return out[: max(25, top_k * 3)]
    except Exception as e_v:
        print(f"   [Aviso búsqueda vectorial] {e_v}")
        return []


def _fallback_fuzzy_sqlite(
    conn: sqlite3.Connection,
    toks: list[str],
    origen_filtro: str,
    ya_ids: set[int],
    limite: int,
) -> list[tuple[float, tuple]]:
    if _rf_fuzz is None or not toks or limite <= 0:
        return []
    q_txt = " ".join(toks)
    sql = "SELECT id, origen, signatura, fecha, anio, entidad, drive_url, texto_original FROM chunks_meta"
    params: list = []
    if origen_filtro:
        sql += " WHERE origen = ?"
        params.append(origen_filtro)
    cands: list[tuple[float, tuple]] = []
    for row in conn.execute(sql, params):
        rid, _, sig, _, _, ent, _, txt = row
        if rid in ya_ids:
            continue
        blob = _norm(f"{sig} {ent} {txt[:600]}")
        sim = _rf_fuzz.partial_ratio(q_txt, blob)
        if sim >= 80:
            cands.append((sim / 100.0, (*row, 0.0)))
    cands.sort(key=lambda x: x[0], reverse=True)
    return cands[:limite]


def consultar_rag_db(
    db_path: str,
    pregunta: str,
    top_k: int = 12,
    origen_filtro: str = "",
) -> list[dict]:
    expr_and, expr_or, toks = _preparar_queries_fts5(pregunta)
    if not os.path.exists(db_path) or (not expr_or and not pregunta.strip()):
        return []
    origen_clean = "" if origen_filtro.upper() in ("", "TODAS", "TODOS", "ALL") else origen_filtro.upper()
    anios_q = {int(y) for y in re.findall(r"\b(1[5-9]\d{2}|20\d{2})\b", pregunta)}
    lim_busq = max(30, top_k * 4)

    conn = sqlite3.connect(db_path)
    try:
        _cargar_sqlite_vec(conn)
        rows_and = _ejecutar_fts_match(conn, expr_and, origen_clean, lim_busq)
        rows_or = _ejecutar_fts_match(conn, expr_or, origen_clean, lim_busq)
        rows_vec = _ejecutar_vec_match(conn, pregunta, origen_clean, top_k)
        rows_bm25s: list[tuple] = []
        if RAG_BM25S == "on" or (RAG_BM25S != "off" and not rows_and and not rows_or):
            rows_bm25s = _ejecutar_bm25s_match(conn, pregunta, origen_clean, lim_busq)

        # Fusión RRF: AND (1.8) + OR (1.0) + Vectores (1.5) + respaldo BM25S (1.4)
        rrf_scores: dict[int, float] = {}
        rows_map: dict[int, tuple] = {}
        vec_sim_map: dict[int, float] = {}
        bm25s_ids: set[int] = set()

        for rank, row in enumerate(rows_and, start=1):
            rid = int(row[0])
            rows_map[rid] = row
            rrf_scores[rid] = rrf_scores.get(rid, 0.0) + 1.8 / (_RRF_K + rank)
        for rank, row in enumerate(rows_or, start=1):
            rid = int(row[0])
            rows_map.setdefault(rid, row)
            rrf_scores[rid] = rrf_scores.get(rid, 0.0) + 1.0 / (_RRF_K + rank)
        for rank, (sim, row) in enumerate(rows_vec, start=1):
            rid = int(row[0])
            rows_map.setdefault(rid, row)
            vec_sim_map[rid] = sim
            rrf_scores[rid] = rrf_scores.get(rid, 0.0) + 1.5 / (_RRF_K + rank)
        for rank, row in enumerate(rows_bm25s, start=1):
            rid = int(row[0])
            rows_map.setdefault(rid, row)
            bm25s_ids.add(rid)
            rrf_scores[rid] = rrf_scores.get(rid, 0.0) + 1.4 / (_RRF_K + rank)

        fuzzy_extra: dict[int, float] = {}
        if len(rows_map) < top_k:
            for sim, row in _fallback_fuzzy_sqlite(
                conn, toks, origen_clean, set(rows_map.keys()), max(8, top_k - len(rows_map))
            ):
                rid = int(row[0])
                rows_map[rid] = row
                fuzzy_extra[rid] = sim
    finally:
        conn.close()

    # Reranking neuronal ligero (FlashRank) como refuerzo opcional
    flash_scores: dict[int, float] = {}
    try:
        if reranking_flashrank is not None and rows_map:
            rids = list(rows_map.keys())
            pasajes = [str(rows_map[rid][7] or "") for rid in rids]
            for idx, sc in (reranking_flashrank(pregunta, pasajes, top_k=len(pasajes)) or []):
                if 0 <= idx < len(rids):
                    flash_scores[rids[idx]] = float(sc)
    except Exception:
        flash_scores = {}

    scored: list[tuple[float, dict]] = []
    for rid, row in rows_map.items():
        _, orig, sig, fec, anio, ent, url, txt, b_score = row
        t_n = _norm(f"{sig} {ent} {fec} {txt}")
        cobertura = sum(1 for t in toks if t in t_n) / max(1, len(toks)) if toks else 0.0
        bonus_anio = 0.45 if (anios_q and anio in anios_q) else 0.0
        bm25_pos = max(0.0, -float(b_score))
        rrf_sc = rrf_scores.get(rid, 0.0) * 60.0
        vec_sc = vec_sim_map.get(rid, 0.0) * 1.4
        fuz_sc = fuzzy_extra.get(rid, 0.0) * 1.2
        fr_sc = flash_scores.get(rid, 0.0) * 0.5
        sc_final = bm25_pos * 0.30 + rrf_sc * 1.1 + vec_sc + cobertura * 2.0 + bonus_anio + fuz_sc + fr_sc
        canal = "+".join(
            c
            for c, cond in (
                ("FTS", rid not in bm25s_ids and (bm25_pos > 0 or (rid in rrf_scores and rid not in vec_sim_map))),
                ("BM25S", rid in bm25s_ids),
                ("VEC", rid in vec_sim_map),
                ("FUZ", rid in fuzzy_extra),
            )
            if cond
        )
        scored.append((
            sc_final,
            {
                "origen": orig,
                "signatura": sig,
                "fecha": fec,
                "anio": anio,
                "entidad": ent,
                "drive_url": url,
                "texto": txt,
                "canal": canal or "FTS",
                "score": round(sc_final, 3),
            },
        ))

    scored.sort(key=lambda x: x[0], reverse=True)

    elegidos: list[dict] = []
    sobrantes: list[dict] = []
    cont_doc: dict[tuple[str, str], int] = {}
    for _, it in scored:
        doc_k = (it["origen"], it["signatura"])
        if cont_doc.get(doc_k, 0) < 3 and len(elegidos) < top_k:
            elegidos.append(it)
            cont_doc[doc_k] = cont_doc.get(doc_k, 0) + 1
        else:
            sobrantes.append(it)
    if len(elegidos) < top_k:
        elegidos.extend(sobrantes[: top_k - len(elegidos)])
    return elegidos[:top_k]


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
    d = ia_comite.analizar_texto_multimotor(prompt, inicio=time.time(), max_seg=90, max_tokens=900)
    if not isinstance(d, dict):
        return "Sin respuesta IA; los fragmentos literales han quedado guardados abajo."
    resp = str(d.get("respuesta") or "").strip()
    lag = str(d.get("lagunas") or "").strip()
    return resp + (f"\n\nLagunas detectadas: {lag}" if lag else "")


def _guardar_consulta_sheet(sheets_svc, pregunta: str, respuesta: str, fragmentos: list[dict]) -> None:
    meta = _sheets_exec(sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID))
    tabs = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if TAB_RAG_RES not in tabs:
        _sheets_exec(
            sheets_svc.spreadsheets().batchUpdate(
                spreadsheetId=SHEET_ID,
                body={"requests": [{"addSheet": {"properties": {"title": TAB_RAG_RES}}}]},
            )
        )
        _sheets_exec(
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{TAB_RAG_RES}'!A1",
                valueInputOption="RAW",
                body={"values": [["Fecha_ES", "Pregunta", "Respuesta_RAG", "Num_Fuentes", "Fuentes_Resumen"]]},
            )
        )
    res_f = " | ".join(
        f"[S{i}] {f['origen']} {f['signatura']} ({f['fecha'] or 's/f'})"
        for i, f in enumerate(fragmentos[:8], start=1)
    )
    _sheets_exec(
        sheets_svc.spreadsheets().values().append(
            spreadsheetId=SHEET_ID,
            range=f"'{TAB_RAG_RES}'!A:E",
            valueInputOption="RAW",
            body={
                "values": [[
                    datetime.now(TZ_ES).strftime("%d/%m/%Y %H:%M"),
                    pregunta,
                    respuesta[:3500],
                    len(fragmentos),
                    res_f[:1000],
                ]]
            },
        )
    )


def main() -> int:
    t0 = time.time()
    os.makedirs(OUT_DIR, exist_ok=True)
    modo_vec = f"ON ({RAG_EMBED_MODEL})" if _VEC_OK else "OFF (solo FTS5+RapidFuzz)"
    print("==========================================================")
    print(f"  ARCHIVO RAG v2 (FTS5 AND/OR + RRF + VEC) | Modo: {MODO_RAG}")
    print(f"  Capa vectorial: {modo_vec} | Léxico respaldo BM25S: {RAG_BM25S}")
    print("==========================================================")

    sa_json = json.loads(SA_KEY_RAW)
    creds = service_account.Credentials.from_service_account_info(
        sa_json,
        scopes=[
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive.readonly",
        ],
    )
    sheets_svc = build("sheets", "v4", credentials=creds)
    drive_svc = build("drive", "v3", credentials=creds)

    with tempfile.TemporaryDirectory() as td:
        db_path = os.path.join(td, "archivo_rag.db")
        if MODO_RAG == "indexar":
            prev_db_path = ""
            raw_prev, old_fid, _ = _descargar_recurso_drive(
                drive_svc, sheets_svc, RAG_DB_NOMBRE, "indice_rag_file_id"
            )
            if _VEC_OK and raw_prev:
                try:
                    prev_db_path = os.path.join(td, "prev_rag.db")
                    with open(prev_db_path, "wb") as fp:
                        fp.write(gzip.decompress(raw_prev))
                except Exception:
                    prev_db_path = ""

            stats = construir_indice_rag(sheets_svc, drive_svc, db_path, prev_db_path=prev_db_path)
            if old_fid and (stats["ocr_fallo"] or stats["total_fragmentos"] < 10):
                print(
                    "   ⚠️ Se conserva el índice anterior en Drive "
                    f"(ocr_fallo={stats['ocr_fallo']}, total={stats['total_fragmentos']})."
                )
                return 1
            with open(db_path, "rb") as fb:
                gz_b = gzip.compress(fb.read())
            nuevo_id = _subir_gz_drive(
                gz_b, RAG_DB_NOMBRE, old_fid, sheets_svc, "indice_rag_file_id"
            )
            with open(os.path.join(OUT_DIR, "rag_stats.json"), "w", encoding="utf-8") as fj:
                json.dump(stats, fj, ensure_ascii=False, indent=2)
            print(
                f"   ✓ Índice RAG v2 ({'subido' if nuevo_id else 'NO subido'}): "
                f"{len(gz_b) // 1024} KB gzip | {stats['total_fragmentos']} fragmentos | "
                f"{stats['desglose']} | vec={stats['vectores']}"
            )
            return 0 if nuevo_id else 1

        if not PREGUNTA_RAG:
            print("❌ Indica una consulta en 'pregunta'.")
            return 1

        raw_gz, _, _ = _descargar_recurso_drive(
            drive_svc, sheets_svc, RAG_DB_NOMBRE, "indice_rag_file_id"
        )
        if not raw_gz:
            print("-> No había índice previo; construyendo índice por primera vez...")
            stats = construir_indice_rag(sheets_svc, drive_svc, db_path)
            with open(db_path, "rb") as fb:
                _subir_gz_drive(
                    gzip.compress(fb.read()), RAG_DB_NOMBRE, "", sheets_svc, "indice_rag_file_id"
                )
            print(f"   ✓ Índice inicial creado: {stats['total_fragmentos']} fragmentos | vec={stats['vectores']}.")
        else:
            with open(db_path, "wb") as fb:
                fb.write(gzip.decompress(raw_gz))

        hits = consultar_rag_db(db_path, PREGUNTA_RAG, top_k=TOP_K_RAG, origen_filtro=ORIGEN_FILTRO)
        print(f"   ⚡ Encontrados {len(hits)} fragmentos en {int((time.time() - t0) * 1000)}ms:")
        for i, h in enumerate(hits, start=1):
            resumen_h = h["texto"][:220].replace("\n", " ")
            print(
                f"   [S{i}] ({h['origen']} | {h['canal']} | {h['fecha'] or 's/f'} | {h['signatura']} | score={h['score']}) {resumen_h}"
            )
            if h["drive_url"]:
                print(f"        🔗 {h['drive_url']}")

        respuesta = ""
        if MODO_RAG == "preguntar":
            respuesta = responder_pregunta_rag(PREGUNTA_RAG, hits)
            print("\n=== RESPUESTA RAG (FUENTE CERRADA) ===\n" + respuesta)
            _guardar_consulta_sheet(sheets_svc, PREGUNTA_RAG, respuesta, hits)

        with open(os.path.join(OUT_DIR, "resultado_rag.json"), "w", encoding="utf-8") as fr:
            json.dump(
                {"pregunta": PREGUNTA_RAG, "respuesta": respuesta, "fuentes": hits},
                fr,
                ensure_ascii=False,
                indent=2,
            )

    print(f"[FIN RAG] Tiempo total: {time.time() - t0:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)