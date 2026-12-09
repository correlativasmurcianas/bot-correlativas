import os
import re
import json
import time
from google import genai
from google.genai import types

MODELOS_GEMINI = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
_GEMINI_AGOTADOS = set()
_CLIENTES_GEMINI = {}

PROMPT_COMITE_MAESTRO = """
Actúa como el Comité de Archiveros e Historiadores Veteranos de 'Las Correlativas Murcianas' especializados en la Semana Santa, cofradías, gremios e historia de la CIUDAD DE MURCIA (Murcia capital).

Término buscado: "{termino}"
Pista del archivo: "{pista_archivo}"

APLICA LA TÉCNICA DE "MARCAJE DE PÁRRAFOS CON LUPA" Y ANÁLISIS METICULOSO:
1. BARRIDO DE RELEVANCIA Y CATEGORIZACIÓN DE PÁRRAFOS: Lee el documento completo buscando:
   - 📜 CRÓNICA Y CULTO: Detalles únicos de cultos, besapiés, recorridos o estrenos de tronos.
   - 💀 SUCESOS, ACCIDENTES Y CURIOSIDADES: Tronos que volcaron, caídas de estantes, incidentes con cirios o anécdotas callejeras insólitas (¡oro puro para la audiencia!).
   - 💰 PATRIMONIO Y ECONOMÍA: Costes exactos, pujas, dotes, contratos de imagineros (Salzillo, Bussy, Sánchez Lozano, etc.) en reales de vellón, maravedíes o pesetas.
   - 💬 CITAS LITERARIAS (GANCHOS): Frases redactadas con el sabor clásico de la época listas para destacar entre « ».
2. ÁMBITO GEOGRÁFICO ESTRICTO — SOLO MURCIA CAPITAL: Si el documento trata sobre OTRO municipio (Fortuna, Cartagena, Lorca, Cieza, Jumilla, Yecla, Mula, Totana, Caravaca, etc.), responde "es_relevante": false indicando el municipio real.
3. VALORACIÓN OBJETIVA DE INTERÉS (0 AL 10):
   - 0-3: Burocracia vacía, listados sin contexto o crónicas genéricas.
   - 4-6: Crónicas de cultos correctas pero ordinarias.
   - 7-8: Datos patrimoniales notables, estrenos importantes o mención a imagineros cumbre.
   - 9-10: Joyas históricas absolutas (accidentes insólitos, testamentos sorprendentes, pleitos cofrades colosales o crónicas literarias brillantes).
4. CERO INVENCIÓN: Todo lo extraído debe estar literalmente sustentado en el texto del documento.
{regla_cofradia_objetivo}

Devuelve ESTRICTAMENTE este JSON:
{
  "es_relevante": true,
  "motivo_descarte": "",
  "periodico": "Nombre de la cabecera, libro o revista",
  "fecha_publicacion": "DD/MM/AAAA",
  "analisis": [
    {
      "cofradia": "Nombre de Cofradía o 'General'",
      "resumen": "Resumen riguroso y académico basado en los párrafos clave detectados",
      "anecdota": "Curiosidad, suceso, accidente o detalle pintoresco y literal hallado en el texto",
      "valoracion": 9
    }
  ]
}
"""


def _obtener_cliente_gemini(k: str, forzar: bool = False):
    if forzar or k not in _CLIENTES_GEMINI:
        _CLIENTES_GEMINI[k] = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=25_000))
    return _CLIENTES_GEMINI[k]


def _extraer_json(texto: str):
    texto = (texto or "").strip()
    try:
        data = json.loads(texto)
    except Exception:
        m = re.search(r"\{[\s\S]*\}", texto)
        if not m:
            return None
        try:
            data = json.loads(m.group())
        except Exception:
            return None
    return data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else None)


def analizar_documento_multimotor(contenido_bytes: bytes, mime_type: str, prompt_custom: str = "", inicio: float = 0.0, max_seg: int = 220) -> dict | None:
    gemini_keys_raw = os.environ.get("GEMINI_API_KEY", "").strip()
    gemini_keys = [k.strip() for k in gemini_keys_raw.split(",") if k.strip()]
    if not gemini_keys:
        return None

    prompt_final = prompt_custom or PROMPT_COMITE_MAESTRO.replace("{termino}", "Investigación general").replace("{pista_archivo}", "Archivo histórico").replace("{regla_cofradia_objetivo}", "")
    
    part = types.Part.from_bytes(data=contenido_bytes, mime_type=mime_type)

    for mod in MODELOS_GEMINI:
        for idx_k, k in enumerate(gemini_keys):
            if (idx_k, mod) in _GEMINI_AGOTADOS:
                continue
            if inicio > 0 and (time.time() - inicio) > max_seg:
                return None
            try:
                client = _obtener_cliente_gemini(k)
                resp = client.models.generate_content(
                    model=mod,
                    contents=[part, prompt_final],
                    config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0)
                )
                if resp.text and resp.text.strip():
                    datos = _extraer_json(resp.text)
                    if datos and isinstance(datos, dict):
                        return datos
            except Exception as e:
                err = str(e)
                if any(c in err for c in ("429", "RESOURCE_EXHAUSTED")):
                    _GEMINI_AGOTADOS.add((idx_k, mod))
                elif "closed" in err.lower():
                    try:
                        client = _obtener_cliente_gemini(k, forzar=True)
                        resp = client.models.generate_content(
                            model=mod,
                            contents=[part, prompt_final],
                            config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0)
                        )
                        datos = _extraer_json(resp.text)
                        if datos and isinstance(datos, dict):
                            return datos
                    except Exception:
                        pass
    return None