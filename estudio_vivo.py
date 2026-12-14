import os
import re
import io
import json
import math
import time
import wave
import random
import base64
import tempfile
import urllib.parse
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import requests
from curl_cffi import requests as cffi_requests

try:
    import onnxruntime as ort
except Exception:
    ort = None

try:
    import mediapipe as mp
except Exception:
    mp = None

try:
    from ddgs import DDGS
except Exception:
    try:
        from duckduckgo_search import DDGS
    except Exception:
        DDGS = None

FONT_SERIF_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf"
FONT_SERIF_ITALIC = "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf"
FONT_MONO = "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf"
FONT_FALLBACK = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"

DAV2_ONNX_URLS = [
    "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model_fp16.onnx",
    "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model_quantized.onnx",
]

MP_HAND_TASK_URL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task"

WIKIMEDIA_HEADERS = {
    "User-Agent": "CorrelativasMurcianasBot/1.0 (https://instagram.com/lascorrelativasmurcianas)"
}
WEB_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
}

EPOCAS_BLINDADAS = {"1985_crt_retro"}
ANIOS_CATALOGO_EPOCAS = [1840, 1880, 1905, 1940, 1972, 1990, 2000, 2009, 2020]

DOMINIOS_MARCA_AGUA = (
    "shutterstock", "alamy", "istockphoto", "gettyimages", "dreamstime",
    "123rf", "depositphotos", "vecteezy", "stock.adobe", "agefotostock",
    "vectorstock", "freepik", "canstockphoto", "bigstockphoto",
)

LUGARES_FORANEOS_PROHIBIDOS = (
    "peru", "perú", "lima", "cusco", "cuzco", "arequipa", "trujillo", "ayacucho",
    "mexico", "méxico", "colombia", "bogota", "bogotá", "barranquilla", "ecuador", "quito",
    "chile", "argentina", "bolivia", "venezuela", "guatemala", "honduras", "panama",
    "sevilla", "malaga", "málaga", "granada", "cordoba", "córdoba", "cadiz", "cádiz", "jerez",
    "valladolid", "zamora", "palencia", "toledo", "salamanca", "madrid", "barcelona",
    "valencia", "bilbao", "pamplona", "burgos", "cuenca", "la rioja", "galicia", "asturias",
    "austria", "bregenz", "alemania", "francia", "italia",
)

STOPWORDS_ES = {
    "de", "la", "el", "en", "los", "las", "del", "al", "un", "una", "unos",
    "unas", "por", "para", "con", "sin", "sobre", "san", "santa", "santo",
    "murcia", "semana", "iglesia", "paso", "foto", "imagen",
}

TORRE_CATEDRAL_MURCIA_FILES = [
    "File:Torre_Campanario_Catedral_de_Murcia.jpg",
    "File:Catedral_de_murcia-2.jpg",
    "File:Torre_Catedral_de_Murcia.JPG",
]

# Catálogo estricto y verificado de pasos e iglesias reales de MURCIA CAPITAL
PASOS_EXACTOS_MURCIA = [
    (["cristo de la sangre", "preciosísima sangre", "preciosima sangre", "bussy", "sangre"],
     ["File:Cristo_de_la_Sangre,_Nicolás_de_Bussy.jpg", "File:CristoSangre.jpg", "File:Iglesia del carmen murcia.JPG", "File:Estantecolorao.jpg"]),
    (["iglesia del carmen", "carmen"],
     ["File:Iglesia del carmen murcia.JPG", "File:Murcia - Iglesia Arciprestal de Nuestra Señora del Carmen 18.jpg"]),
    (["samaritana"],
     ["File:LasamaritanaColoraos.jpg", "File:Estantecolorao.jpg"]),
    (["colorao", "colorados"],
     ["File:Estantecolorao.jpg", "File:Cristo_de_la_Sangre,_Nicolás_de_Bussy.jpg", "File:Iglesia del carmen murcia.JPG"]),
    (["oracion en el huerto", "oración en el huerto", "salzillo", "jesus", "jesús", "nazareno", "moraos"],
     ["File:Laoraciondelhuertomurcia.JPG", "File:Procesion de los Salzillos (11).jpg", "File:Museo Salzillo (Murcia).jpg", "File:Penitenteymayordomomorao.JPG"]),
    (["san antolin", "san antolín", "perdon", "perdón"],
     ["File:Iglesia de San Antolín. Murcia.jpg", "File:Parroquia de San Antolín en Murcia 01.jpg"]),
    (["san pedro", "esperanza"],
     ["File:Iglesia de San Pedro (Murcia) - Fachada y torre.jpg"]),
    (["rescate", "san juan"],
     ["File:Nuestropadrejesusdelrescate.JPG", "File:Murcia - Iglesia de San Juan Bautista, interior 01.jpg"]),
    (["salud"],
     ["File:DSCFsanjuandelasalud.JPG", "File:Estantecolorao.jpg"]),
    (["san nicolas", "san nicolás", "amparo"],
     ["File:Iglesia de San Nicolás (Murcia).jpg", "File:Cristo de Burgos.jpg"]),
    (["san esteban", "misericordia"],
     ["File:Iglesia de San Esteban (Murcia).jpg", "File:InteriorSanEsteban.jpg"]),
    (["santa catalina", "caridad"],
     ["File:Iglesia de Santa Catalina, Murcia.jpg", "File:Estantecolorao.jpg"]),
    (["refugio", "silencio"],
     ["File:Penitentedelrefugio.JPG", "File:Iglesia de San Lorenzo (Murcia).jpg"]),
    (["yacente"],
     ["File:Penitentesdelyacente.JPG", "File:Penitenteymayordomomorao.JPG"]),
    (["resucitado", "resurreccion", "resurrección"],
     ["File:Nuestroseñorjesucristoresucitadomurcia.JPG", "File:Iglesia de Santa Eulalia (Murcia).jpg"]),
    (["catedral", "belluga", "santa maria", "santa maría"],
     ["File:Iglesia Catedral de Santa María de Murcia.JPG", "File:Torre_Campanario_Catedral_de_Murcia.jpg"]),
]

# Regla anatómica estricta para que las manos SIEMPRE miren hacia el escritorio (nunca del revés)
POV_MANOS_PRIMERA_PERSONA = (
    "first-person over-the-desk POV looking from behind the seated writer's shoulders: "
    "both adult male forearms enter directly from the bottom edge of the frame pointing AWAY from the camera toward the desk, "
    "with the BACKS of both hands facing UPWARD toward the viewer and both thumbs pointing INWARD toward each other "
    "(never palms facing the camera, never fingers pointing toward the viewer, anatomically natural 5 fingers each)"
)


def cargar_fuente(path: str, size: int):
    for p in (path, FONT_FALLBACK):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def extraer_anio_documento(fecha_doc: str, cofradia: str = "", laminas_texto: list | None = None) -> int:
    fuentes = [fecha_doc or "", cofradia or ""]
    if laminas_texto:
        for l in laminas_texto[:4]:
            fuentes.append(f"{l.get('titulo', '')} {l.get('cuerpo', '')}")
    for txt in fuentes:
        m = re.search(r"\b(18\d{2}|19\d{2}|20[0-2]\d)\b", str(txt))
        if m:
            return int(m.group(1))
    if "siglo xix" in (fecha_doc or "").lower():
        return 1865
    return 1925


def obtener_perfil_epoca(anio: int) -> dict:
    if anio <= 1864:
        return {
            "id": "1800_vela_pluma",
            "nombre": f"Siglo XIX ({anio}) • Vela y Pluma",
            "modo_texto": "cuaderno",
            "sonido": "pluma",
            "atmosfera": "vela",
            "tinte_luz": [1.10, 0.92, 0.72],
            "prompt_room": (
                f"Ultra-realistic 35mm photograph of an authentic {anio} 19th-century Murcian writer's study at dusk, slightly elevated 30-degree over-the-shoulder POV looking down at the desk. "
                "Upper half shows a dark study wall, a lit brass candlestick with warm candle flame on the left, and an open rustic dark wooden window on the upper right looking onto bright pale-blue sky. "
                "Lower foreground shows a flat open cream parchment ledger centered on an antique oak desk and a glass inkwell. "
                f"In the lower third foreground, {POV_MANOS_PRIMERA_PERSONA} in 19th-century dark frock coat sleeves and cream linen cuffs: "
                "right hand holding a white feather quill pen writing near the lower-right of the parchment, left hand resting on the lower-left desk margin. No text."
            ),
            "prompt_detect": "SOLO el área limpia superior e izquierda de la página blanca/crema del pliego abierto (sin incluir la mano ni la pluma)",
            "default_zona": [1010, 220, 1340, 700],
        }
    if anio <= 1894:
        return {
            "id": "1865_gas_pluma",
            "nombre": f"Finales s. XIX ({anio}) • Lámpara de Gas y Pluma",
            "modo_texto": "cuaderno",
            "sonido": "pluma",
            "atmosfera": "vela",
            "tinte_luz": [1.08, 0.94, 0.76],
            "prompt_room": (
                f"Ultra-realistic 35mm photograph of an authentic {anio} late 19th-century Murcian study at sunset, slightly elevated 30-degree over-the-shoulder POV looking down at the desk. "
                "Upper half shows a dark wall, a glowing antique brass gas lamp on the left, and an open wooden window frame on the upper right looking onto bright pale-blue sky. "
                "Lower foreground shows a flat open leather-bound journal centered on a mahogany desk and a brass inkwell. "
                f"In the lower third foreground, {POV_MANOS_PRIMERA_PERSONA} in 1880s dark wool coat sleeves and starched white cuffs: "
                "right hand holding a vintage dip pen writing near the lower-right of the page, left hand resting on the lower-left edge. No text."
            ),
            "prompt_detect": "SOLO el área limpia superior e izquierda de la página abierta del cuaderno (sin incluir la mano ni la pluma)",
            "default_zona": [1010, 220, 1340, 700],
        }
    if anio <= 1919:
        return {
            "id": "1895_edison_maquina_antigua",
            "nombre": f"Principios s. XX ({anio}) • Bombilla Edison y Máquina 1900",
            "modo_texto": "rodillo",
            "sonido": "maquina_antigua",
            "atmosfera": "polvo",
            "tinte_luz": [1.08, 0.94, 0.78],
            "prompt_room": (
                f"Ultra-realistic 35mm photograph of an authentic {anio} early 1900s Murcian newspaper desk at dusk, slightly elevated over-the-shoulder front POV so both the roller and entire keyboard are fully visible. "
                "Upper half shows a dark room wall, a vintage brass lamp with exposed-filament Edison bulb on the left, and an open dark wooden window on the upper right looking onto bright pale-blue sky. "
                "Lower foreground shows an early 1900s heavy cast-iron antique mechanical typewriter centered facing away from the writer on a walnut desk. "
                f"In the lower third foreground, {POV_MANOS_PRIMERA_PERSONA} in early-1900s dark suit sleeves and starched white cuffs resting over the round keys in natural typing position. No text."
            ),
            "prompt_detect": "el cilindro/rodillo negro horizontal superior de la máquina de escribir donde entra el papel (sin las perillas laterales)",
            "default_zona": [1230, 345, 1320, 735],
        }
    if anio <= 1959:
        return {
            "id": "1920_filamento_clasica",
            "nombre": f"Época Clásica ({anio}) • Lámpara Filamento y Máquina Clásica",
            "modo_texto": "rodillo",
            "sonido": "maquina_clasica",
            "atmosfera": "polvo",
            "tinte_luz": [1.07, 0.95, 0.79],
            "prompt_room": (
                f"Ultra-realistic 35mm photograph of an authentic {anio} 1930s-1950s Murcian writer's study at sunset, slightly elevated over-the-shoulder front POV so both the roller and entire keyboard are fully visible. "
                "Upper half shows a dark study wall, a classic green-shaded brass banker's lamp on the left, and an open wooden window on the upper right looking onto bright pale-blue sky. "
                "Lower foreground shows a classic black-and-chrome Underwood mechanical typewriter centered facing away from the writer on a walnut desk. "
                f"In the lower third foreground, {POV_MANOS_PRIMERA_PERSONA} in vintage wool jacket sleeves and cream shirt cuffs typing naturally on the typewriter keys. No text."
            ),
            "prompt_detect": "el cilindro/rodillo negro horizontal superior de la máquina de escribir donde entra el papel (sin las perillas laterales)",
            "default_zona": [1230, 345, 1320, 735],
        }
    if anio <= 1984:
        return {
            "id": "1960_flexo_electrica",
            "nombre": f"Años 60-80 ({anio}) • Flexo Clásico y Máquina Eléctrica",
            "modo_texto": "rodillo",
            "sonido": "maquina_electrica",
            "atmosfera": "polvo",
            "tinte_luz": [1.04, 0.97, 0.86],
            "prompt_room": (
                f"Ultra-realistic 35mm photograph of a {anio} 1970s Spanish journalist's study at dusk, slightly elevated over-the-shoulder front POV so both the roller and entire keyboard are fully visible. "
                "Upper half shows a study wall, a 1970s metal articulated desk lamp on the left, and an open window on the upper right looking onto bright pale-blue sky. "
                "Lower foreground shows a 1970s boxy electric typewriter centered on a wooden desk. "
                f"In the lower third foreground, {POV_MANOS_PRIMERA_PERSONA} in 1970s tailored jacket sleeves and dress shirt cuffs typing on the keyboard. No text."
            ),
            "prompt_detect": "el cilindro/rodillo horizontal superior de la máquina de escribir eléctrica donde sale el papel",
            "default_zona": [1230, 345, 1320, 735],
        }
    if anio <= 1996:
        return {
            "id": "1985_crt_retro",
            "nombre": f"Años 80-90 ({anio}) • Flexo Halógeno y PC CRT Antiguo",
            "modo_texto": "pantalla_crt",
            "sonido": "teclado_pc",
            "atmosfera": "crt",
            "tinte_luz": [1.02, 0.99, 0.92],
            "prompt_room": (
                f"Ultra-realistic 35mm photograph of a {anio} early-1990s Murcian writer's study at dusk, slightly elevated front POV facing the monitor squarely so both the screen and entire keyboard are fully visible. "
                "Upper half shows a dimly lit room wall, a 1990s black halogen desk lamp on the left, and an open classic window on the upper right looking onto bright pale-blue sky. "
                "Lower foreground shows a vintage bulky beige 1990s CRT computer monitor centered squarely facing the camera with a flat solid pitch-black blank screen, and a chunky beige mechanical keyboard directly in front of the monitor. "
                f"In the lower third foreground, {POV_MANOS_PRIMERA_PERSONA} in 1990s rolled-up sweater sleeves typing on the keyboard without blocking the screen. No text on screen."
            ),
            "prompt_detect": "SOLO el cristal oscuro interior de la pantalla del monitor CRT, excluyendo por completo el marco de plástico beige exterior",
            "default_zona": [975, 275, 1315, 805],
        }
    if anio <= 2004:
        return {
            "id": "1997_pc_nuevo",
            "nombre": f"Cambio de Siglo ({anio}) • Lámpara Moderna y PC Pantalla Plana",
            "modo_texto": "pantalla_lcd",
            "sonido": "teclado_pc",
            "atmosfera": "lcd",
            "tinte_luz": [1.01, 1.00, 0.96],
            "prompt_room": (
                f"Ultra-realistic 35mm photograph of a {anio} early-2000s Spanish study room at dusk, slightly elevated front POV facing the monitor squarely so both the screen and entire keyboard are fully visible. "
                "Upper half shows a room wall, a brushed-steel desk lamp on the left, and an open window on the upper right looking onto bright pale-blue sky. "
                "Lower foreground shows an early-2000s silver-grey flat LCD desktop monitor centered squarely facing the camera with a solid blank dark screen, and a black keyboard directly in front. "
                f"In the lower third foreground, {POV_MANOS_PRIMERA_PERSONA} in casual 2000s shirt sleeves typing on the keyboard without blocking the screen. No text."
            ),
            "prompt_detect": "SOLO el panel interior de la pantalla del monitor plano, sin incluir el marco exterior",
            "default_zona": [975, 275, 1325, 805],
        }
    if anio <= 2013:
        return {
            "id": "2005_portatil_antiguo",
            "nombre": f"Años 2005-2013 ({anio}) • Portátil Antiguo Grueso",
            "modo_texto": "pantalla_lcd",
            "sonido": "teclado_portatil",
            "atmosfera": "lcd",
            "tinte_luz": [1.00, 1.00, 0.98],
            "prompt_room": (
                f"Ultra-realistic 35mm photograph of a {anio} late-2000s modern Spanish study at sunset, slightly elevated front POV facing the laptop squarely so both the screen and laptop keyboard are fully visible. "
                "Upper half shows a room wall, a sleek desk lamp on the left, and an open modern wooden window on the upper right looking onto bright pale-blue sky. "
                "Lower foreground shows a thick chunky late-2000s silver-and-black vintage laptop computer centered open on the desk facing squarely (solid blank dark screen). "
                f"In the lower third foreground, {POV_MANOS_PRIMERA_PERSONA} in casual sleeves and wristwatch typing on the laptop keyboard without blocking the screen. No text."
            ),
            "prompt_detect": "SOLO el área interior del cristal de la pantalla del portátil, excluyendo por completo el marco de plástico alrededor",
            "default_zona": [985, 285, 1315, 795],
        }
    return {
        "id": "2014_portatil_led",
        "nombre": f"Época Actual ({anio}) • Foco LED y Portátil Moderno",
        "modo_texto": "pantalla_lcd",
        "sonido": "teclado_portatil",
        "atmosfera": "lcd",
        "tinte_luz": [1.00, 1.00, 1.00],
        "prompt_room": (
            f"Ultra-realistic photograph of a contemporary {anio} Murcian study at sunset, slightly elevated front POV facing the laptop squarely so both the screen and laptop keyboard are fully visible. "
            "Upper half shows a room wall, a minimalist modern LED desk lamp on the left, and a large modern open window on the upper right looking onto bright pale-blue sky. "
            "Lower foreground shows an ultra-thin modern aluminum laptop centered open on a clean wooden desk facing squarely (solid blank dark screen). "
            f"In the lower third foreground, {POV_MANOS_PRIMERA_PERSONA} in contemporary casual sleeves and modern watch typing on the aluminum laptop keyboard without blocking the screen. No text."
        ),
        "prompt_detect": "SOLO el rectángulo interior de la pantalla del portátil moderno, sin incluir el bisel ni la base del teclado",
        "default_zona": [985, 285, 1315, 795],
    }


# ========================================================
# RELIEVE 2.5D (DEPTH ANYTHING V2 SMALL)
# ========================================================
_DAV2_SESSION = None


def _obtener_sesion_depth_anything():
    global _DAV2_SESSION
    if _DAV2_SESSION is not None:
        return _DAV2_SESSION
    if ort is None:
        return None
    cache_path = os.path.join(tempfile.gettempdir(), "dav2_small_fp16.onnx")
    if not os.path.exists(cache_path) or os.path.getsize(cache_path) < 1_000_000:
        for url in DAV2_ONNX_URLS:
            try:
                print("   -> Descargando Depth Anything V2 Small ONNX...")
                r = requests.get(url, timeout=90, allow_redirects=True)
                if r.status_code == 200 and len(r.content) > 5_000_000:
                    with open(cache_path, "wb") as f_m:
                        f_m.write(r.content)
                    break
            except Exception as e:
                print(f"   [Aviso descarga DAV2] {e}")
    if not os.path.exists(cache_path) or os.path.getsize(cache_path) < 1_000_000:
        return None
    try:
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, os.cpu_count() or 2)
        _DAV2_SESSION = ort.InferenceSession(cache_path, sess_options=opts, providers=["CPUExecutionProvider"])
        return _DAV2_SESSION
    except Exception as e:
        print(f"   [Aviso inicializando ONNX Runtime] {e}")
        return None


def estimar_profundidad_25d(img_rgb: np.ndarray) -> np.ndarray:
    h, w = img_rgb.shape[:2]
    sess = _obtener_sesion_depth_anything()
    if sess is not None:
        try:
            in_name = sess.get_inputs()[0].name
            th = max(140, (min(364, h) // 14) * 14)
            tw = max(140, (int(round(th * (w / max(1, h)))) // 14) * 14)
            tw = min(518, max(140, tw))
            resized = cv2.resize(img_rgb, (tw, th), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255.0
            mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
            std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
            norm = (resized - mean) / std
            inp = np.transpose(norm, (2, 0, 1))[None, ...].astype(np.float32)
            depth = sess.run(None, {in_name: inp})[0][0]
            d_min, d_max = float(depth.min()), float(depth.max())
            d_norm = (depth - d_min) / max(1e-6, d_max - d_min)
            d_full = cv2.resize(d_norm.astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
            return cv2.GaussianBlur(d_full, (31, 31), 0)
        except Exception as e:
            print(f"   [Aviso inferencia DAV2] {e}")

    grad = np.linspace(0.15, 0.95, h, dtype=np.float32)[:, None]
    return np.repeat(grad, w, axis=1)


class Escena25D:
    def __init__(self, img_rgb: np.ndarray, depth: np.ndarray, out_w: int, out_h: int, base_zoom: float = 1.0):
        self.img = img_rgb
        self.h, self.w = img_rgb.shape[:2]
        self.out_w = out_w
        self.out_h = out_h
        self.base_zoom = base_zoom
        xs = np.linspace(0, self.w - 1, out_w, dtype=np.float32)
        ys = np.linspace(0, self.h - 1, out_h, dtype=np.float32)
        self.gx, self.gy = np.meshgrid(xs, ys)
        d_res = cv2.resize(depth, (out_w, out_h), interpolation=cv2.INTER_LINEAR)
        self.d_weight = (0.20 + 0.80 * d_res).astype(np.float32)
        self.cx = np.float32(self.w * 0.5)
        self.cy = np.float32(self.h * 0.5)

    def frame(self, prog: float, amp_x: float = 20.0, amp_y: float = 12.0, zoom_extra: float = 0.08) -> np.ndarray:
        zoom = np.float32(self.base_zoom + zoom_extra * prog)
        sx = np.float32(amp_x * math.sin(prog * math.pi * 1.5))
        sy = np.float32(amp_y * math.sin(prog * math.pi * 1.0))
        map_x = self.cx + (self.gx - self.cx) / zoom - sx * self.d_weight
        map_y = self.cy + (self.gy - self.cy) / zoom - sy * self.d_weight
        return cv2.remap(self.img, map_x, map_y, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)


# ========================================================
# MEDIAPIPE 21-POINT HAND LANDMARKER (VALIDACIÓN + ANIMACIÓN)
# ========================================================
_HAND_LANDMARKER = None


def _obtener_hand_landmarker():
    global _HAND_LANDMARKER
    if _HAND_LANDMARKER is not None:
        return _HAND_LANDMARKER
    if mp is None:
        return None
    try:
        if hasattr(mp, "tasks") and hasattr(mp.tasks, "vision"):
            task_path = os.path.join(tempfile.gettempdir(), "hand_landmarker.task")
            if not os.path.exists(task_path) or os.path.getsize(task_path) < 500_000:
                print("   -> Descargando modelo oficial MediaPipe HandLandmarker (21 puntos)...")
                r = requests.get(MP_HAND_TASK_URL, timeout=45, allow_redirects=True)
                if r.status_code == 200 and len(r.content) > 500_000:
                    with open(task_path, "wb") as ft:
                        ft.write(r.content)
            if os.path.exists(task_path) and os.path.getsize(task_path) > 500_000:
                opts = mp.tasks.vision.HandLandmarkerOptions(
                    base_options=mp.tasks.BaseOptions(model_asset_path=task_path),
                    running_mode=mp.tasks.vision.RunningMode.IMAGE,
                    num_hands=2,
                    min_hand_detection_confidence=0.22,
                    min_hand_presence_confidence=0.22,
                )
                _HAND_LANDMARKER = ("tasks", mp.tasks.vision.HandLandmarker.create_from_options(opts))
                return _HAND_LANDMARKER
        if hasattr(mp, "solutions") and hasattr(mp.solutions, "hands"):
            _HAND_LANDMARKER = ("solutions", mp.solutions.hands.Hands(static_image_mode=True, max_num_hands=2, min_detection_confidence=0.24))
            return _HAND_LANDMARKER
    except Exception as e:
        print(f"   [Aviso inicializando MediaPipe 21pt] {e}")
    return None


def _detectar_mp_en_recorte(lm_obj, img_crop: np.ndarray, ox: int, oy: int) -> list:
    ch, cw = img_crop.shape[:2]
    tipo, engine = lm_obj
    out = []
    if tipo == "tasks":
        mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(img_crop))
        res = engine.detect(mp_img)
        for hand_lms in (res.hand_landmarks or []):
            out.append(np.array([[lm.x * cw + ox, lm.y * ch + oy] for lm in hand_lms], dtype=np.float32))
    else:
        res = engine.process(np.ascontiguousarray(img_crop))
        for hand_lms in (res.multi_hand_landmarks or []):
            out.append(np.array([[lm.x * cw + ox, lm.y * ch + oy] for lm in hand_lms.landmark], dtype=np.float32))
    return out


def detectar_y_validar_manos_21pts(room_u8: np.ndarray, modo_texto: str) -> tuple[bool, list, str]:
    """
    Detecta los 21 puntos reales de cada mano (0=muñeca, 4=pulgar, 8=índice, 12=corazón, 16=anular, 20=meñique).
    Comprueba sin gastar tokens IA que las manos apuntan hacia el escritorio (muñeca más abajo que los nudillos).
    """
    lm_obj = _obtener_hand_landmarker()
    if lm_obj is None:
        return True, [], "sin_mediapipe"

    H, W = room_u8.shape[:2]
    y_ini = 850
    crop = np.ascontiguousarray(room_u8[y_ini:H, 0:W])

    pts_manos = []
    try:
        pts_manos = _detectar_mp_en_recorte(lm_obj, crop, 0, y_ini)
        req_hands = 1 if modo_texto == "cuaderno" else 2

        if len(pts_manos) < req_hands:
            mitad_l = crop[:, :620]
            mitad_r = crop[:, 460:]
            for sub_img, sx in ((mitad_l, 0), (mitad_r, 460)):
                lab = cv2.cvtColor(sub_img, cv2.COLOR_RGB2LAB)
                l_ch, a_ch, b_ch = cv2.split(lab)
                l_eq = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(l_ch)
                sub_eq = cv2.cvtColor(cv2.merge([l_eq, a_ch, b_ch]), cv2.COLOR_LAB2RGB)
                for cand in _detectar_mp_en_recorte(lm_obj, sub_eq, sx, y_ini):
                    duplicada = any(float(np.linalg.norm(cand[0] - ex[0])) < 95.0 for ex in pts_manos)
                    if not duplicada:
                        pts_manos.append(cand)
    except Exception as e:
        print(f"   [Aviso MediaPipe detect] {e}")
        return True, [], "error_mp"

    req_hands = 1 if modo_texto == "cuaderno" else 2
    if len(pts_manos) < req_hands:
        return False, pts_manos, f"Solo detectadas {len(pts_manos)}/{req_hands} manos válidas"

    for idx_h, arr in enumerate(pts_manos):
        wrist_y = float(arr[0, 1])
        mcp9_y = float(arr[9, 1])
        tip8_y = float(arr[8, 1])
        span = float(np.linalg.norm(arr[9] - arr[0]))
        min_x, max_x = float(np.min(arr[:, 0])), float(np.max(arr[:, 0]))
        if span < 34.0:
            return False, pts_manos, f"Mano {idx_h + 1} demasiado pequeña/parcial (span={span:.0f})"
        if min_x < 25.0 and max_x < 160.0:
            return False, pts_manos, f"Mano {idx_h + 1} recortada en el borde izquierdo"
        if max_x > (W - 25.0) and min_x > (W - 160.0):
            return False, pts_manos, f"Mano {idx_h + 1} recortada en el borde derecho"
        if wrist_y <= mcp9_y + 16.0:
            return False, pts_manos, f"Mano {idx_h + 1} invertida/al revés (wrist_y={wrist_y:.0f} <= mcp_y={mcp9_y:.0f})"
        if tip8_y >= wrist_y - 18.0:
            return False, pts_manos, f"Dedos de mano {idx_h + 1} apuntando hacia la cámara"

    pts_manos.sort(key=lambda a: float(a[0, 0]))
    print(f"   -> MediaPipe 21pt OK: {len(pts_manos)} mano(s) en postura natural hacia el escritorio.")
    return True, pts_manos, "ok"


def preparar_animador_manos_21pts(room_u8: np.ndarray, pts_manos: list) -> list:
    H, W = room_u8.shape[:2]
    canales = []
    dedos_idx = [(5, 6, 7, 8), (9, 10, 11, 12), (13, 14, 15, 16), (17, 18, 19, 20)]

    for h_i, arr in enumerate(pts_manos):
        wy = float(arr[0, 1])
        hx1 = max(0, int(np.min(arr[:, 0])) - 65)
        hy1 = max(780, int(np.min(arr[:, 1])) - 65)
        hx2 = min(W, int(np.max(arr[:, 0])) + 65)
        hy2 = min(H, int(np.max(arr[:, 1])) + 50)
        if (hx2 - hx1) < 50 or (hy2 - hy1) < 50:
            continue

        xs = np.arange(hx1, hx2, dtype=np.float32)
        ys = np.arange(hy1, hy2, dtype=np.float32)
        gx, gy = np.meshgrid(xs, ys)

        anchor = np.clip((wy - gy) / max(32.0, wy - float(arr[9, 1])), 0.0, 1.0)
        hand_scale = max(24.0, float(np.linalg.norm(arr[9] - arr[0])))

        finger_weights = []
        finger_tips_local = []
        for j_mcp, j_pip, j_dip, j_tip in dedos_idx:
            mx, my = float(arr[j_mcp, 0]), float(arr[j_mcp, 1])
            px, py = float(arr[j_pip, 0]), float(arr[j_pip, 1])
            tx, ty = float(arr[j_tip, 0]), float(arr[j_tip, 1])
            cx_f, cy_f = (px * 0.35 + tx * 0.65), (py * 0.35 + ty * 0.65)
            r_sig = max(14.0, hand_scale * 0.22)
            dist_knuckle = np.clip((my - gy) / max(18.0, my - ty + 8.0), 0.15, 1.25)
            w_f = np.exp(-(((gx - cx_f) ** 2 + (gy - cy_f) ** 2) / (2.0 * r_sig * r_sig))) * anchor * dist_knuckle
            finger_weights.append(np.clip(w_f, 0.0, 1.25).astype(np.float32))
            finger_tips_local.append((int(tx - hx1), int(ty - hy1)))

        palm_cx, palm_cy = float(arr[9, 0]), float(arr[9, 1])
        r_palm = max(36.0, hand_scale * 0.72)
        w_palm = np.exp(-(((gx - palm_cx) ** 2 + (gy - palm_cy) ** 2) / (2.0 * r_palm * r_palm))) * anchor

        canales.append({
            "box": (hy1, hx1, hy2, hx2),
            "gx": (gx - hx1).astype(np.float32),
            "gy": (gy - hy1).astype(np.float32),
            "finger_weights": finger_weights,
            "finger_tips": finger_tips_local,
            "palm_weight": w_palm.astype(np.float32),
            "es_der": (h_i == len(pts_manos) - 1),
        })
    return canales


def animar_manos_con_21_puntos(frame_src: np.ndarray, t_sec: float, pulsos: list, anim_manos: list, manos_fallback_boxes: dict, epoca: dict):
    if not anim_manos:
        return

    ultimo_t = -1.0
    ultimo_key = 0
    carro_norm = 0.0
    for pt, k_idx, c_val, _ in pulsos:
        if pt <= t_sec:
            ultimo_t = pt
            carro_norm = c_val
            if k_idx >= 0:
                ultimo_key = k_idx
        else:
            break

    dt = t_sec - ultimo_t
    golpe = math.exp(-dt * 22.0) if (0.0 <= dt < 0.28) else 0.0

    for h_idx, h_data in enumerate(anim_manos):
        hy1, hx1, hy2, hx2 = h_data["box"]
        roi = frame_src[hy1:hy2, hx1:hx2]
        gx, gy = h_data["gx"], h_data["gy"]

        dx_tot = np.zeros_like(gx)
        dy_tot = np.zeros_like(gy)

        if epoca["modo_texto"] == "cuaderno":
            if h_data["es_der"] or len(anim_manos) == 1:
                sweep_x = (carro_norm - 0.5) * 34.0
                vx = sweep_x + 12.0 * math.sin(t_sec * 4.2)
                vy = 7.0 * math.cos(t_sec * 2.8) - 3.5 * golpe
                dx_tot += vx * (0.65 * h_data["palm_weight"] + 0.65 * h_data["finger_weights"][0])
                dy_tot += vy * (0.65 * h_data["palm_weight"] + 0.65 * h_data["finger_weights"][0])
            else:
                dy_tot += (2.5 * math.sin(t_sec * 1.5)) * h_data["palm_weight"]
        else:
            es_mano_activa = (len(anim_manos) == 1) or ((ultimo_key % 2 == 0) == (h_idx == 0))
            dedo_activo = (ultimo_key // 2) % len(h_data["finger_weights"])
            if es_mano_activa:
                shift_x = 11.0 * math.sin(ultimo_key * 1.4)
                dx_tot += shift_x * h_data["palm_weight"]
                for f_i, fw in enumerate(h_data["finger_weights"]):
                    if f_i == dedo_activo:
                        dy_tot += (14.5 * golpe + 2.2 * math.sin(t_sec * 3.5 + f_i)) * fw
                    else:
                        dy_tot -= (3.2 * golpe) * fw
            else:
                dy_tot += (2.8 * math.sin(t_sec * 2.4 + h_idx)) * h_data["palm_weight"]

        map_x = gx - dx_tot
        map_y = gy - dy_tot
        remapped = cv2.remap(roi, map_x, map_y, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)

        if epoca["modo_texto"] != "cuaderno" and golpe > 0.25:
            es_mano_activa = (len(anim_manos) == 1) or ((ultimo_key % 2 == 0) == (h_idx == 0))
            if es_mano_activa and h_data.get("finger_tips"):
                dedo_activo = (ultimo_key // 2) % len(h_data["finger_tips"])
                fw_act = h_data["finger_weights"][dedo_activo]
                shade = 1.0 - (0.14 * golpe * np.clip(fw_act, 0.0, 1.0))[:, :, None]
                remapped = np.clip(remapped.astype(np.float32) * shade, 0, 255).astype(np.uint8)

        frame_src[hy1:hy2, hx1:hx2] = remapped


# ========================================================
# DETECCIÓN DE CUADRILÁTERO EN PERSPECTIVA + ATMÓSFERA REAL
# ========================================================
def detectar_quad_superficie(room_u8: np.ndarray, trabajo_box: tuple[int, int, int, int], modo_texto: str) -> np.ndarray | None:
    if modo_texto not in ("pantalla_crt", "pantalla_lcd", "cuaderno"):
        return None
    tx1, ty1, tx2, ty2 = trabajo_box
    if (tx2 - tx1) < 120 or (ty2 - ty1) < 80:
        return None

    w, h = tx2 - tx1, ty2 - ty1
    pad_x = max(6, int(w * 0.03))
    pad_y = max(6, int(h * 0.04))
    tl = [tx1 + pad_x, ty1 + pad_y]
    tr = [tx2 - pad_x, ty1 + pad_y]
    br = [tx2 - pad_x, ty2 - pad_y]
    bl = [tx1 + pad_x, ty2 - pad_y]

    try:
        roi = room_u8[max(0, ty1 - 18):min(1920, ty2 + 18), max(0, tx1 - 18):min(1080, tx2 + 18)]
        gray = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY)
        blur = cv2.GaussianBlur(gray, (5, 5), 0)
        edges = cv2.Canny(blur, 45, 140)
        edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=1)
        cnts, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        area_min = (w * h) * 0.42
        best_quad = None
        best_area = 0.0
        ox, oy = max(0, tx1 - 18), max(0, ty1 - 18)
        for c in cnts:
            peri = cv2.arcLength(c, True)
            approx = cv2.approxPolyDP(c, 0.03 * peri, True)
            if len(approx) == 4 and cv2.isContourConvex(approx):
                a = cv2.contourArea(approx)
                if a > area_min and a > best_area:
                    best_area = a
                    pts = approx.reshape(4, 2).astype(np.float32) + np.array([ox, oy], dtype=np.float32)
                    s = pts.sum(axis=1)
                    d = np.diff(pts, axis=1).reshape(4)
                    q = np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], dtype=np.float32)
                    c_pt = q.mean(axis=0)
                    best_quad = c_pt + (q - c_pt) * 0.94
        if best_quad is not None:
            return best_quad
    except Exception:
        pass

    return np.array([tl, tr, br, bl], dtype=np.float32)


def preparar_atmosfera_epoca(room_u8: np.ndarray, epoca: dict) -> dict:
    atm = epoca.get("atmosfera", "polvo")
    info = {"tipo": atm, "flame_pt": (195, 340), "motes": []}

    roi_lamp = room_u8[140:980, 40:520].astype(np.float32)
    warm_score = roi_lamp[:, :, 0] * 0.6 + roi_lamp[:, :, 1] * 0.4 - roi_lamp[:, :, 2] * 0.2
    warm_blur = cv2.GaussianBlur(warm_score, (25, 25), 0)
    _, max_val, _, max_loc = cv2.minMaxLoc(warm_blur)
    if max_val > 90:
        info["flame_pt"] = (int(max_loc[0] + 40), int(max_loc[1] + 140))

    if atm == "polvo":
        rng = np.random.default_rng(1920)
        for _ in range(42):
            info["motes"].append((
                float(rng.uniform(440, 1040)),
                float(rng.uniform(60, 720)),
                float(rng.uniform(1.5, 4.2)),
                float(rng.uniform(0.3, 1.0)),
                float(rng.uniform(0.0, math.tau)),
            ))
    return info


def aplicar_efectos_atmosfera_epoca(canvas: np.ndarray, f_idx: int, atm_info: dict, trabajo_box: tuple[int, int, int, int]):
    atm = atm_info["tipo"]
    fx, fy = atm_info["flame_pt"]

    if atm == "vela":
        smoke_h, smoke_w = 240, 130
        x1 = max(0, fx - smoke_w // 2)
        y1 = max(0, fy - smoke_h + 15)
        x2 = min(1080, x1 + smoke_w)
        y2 = min(1920, y1 + smoke_h)
        if (x2 - x1) > 40 and (y2 - y1) > 60:
            sh, sw = y2 - y1, x2 - x1
            ys = np.linspace(0.0, 1.0, sh, dtype=np.float32)[:, None]
            xs = np.arange(sw, dtype=np.float32)[None, :]
            cx_local = sw * 0.5
            wiggle = (10.0 * (1.0 - ys) + 4.0) * np.sin(ys * 7.5 - f_idx * 0.14)
            sigma = 5.0 + 18.0 * (1.0 - ys)
            smoke = np.exp(-((xs - (cx_local + wiggle)) ** 2) / (2.0 * sigma * sigma))
            fade_v = np.sin(np.clip(ys, 0.0, 1.0) * math.pi) * (0.20 + 0.06 * math.sin(f_idx * 0.19))
            smoke_alpha = np.clip(smoke * fade_v, 0.0, 0.24)[:, :, None]
            roi = canvas[y1:y2, x1:x2].astype(np.float32)
            smoke_col = np.array([218.0, 206.0, 190.0], dtype=np.float32)
            canvas[y1:y2, x1:x2] = np.clip(roi * (1.0 - smoke_alpha) + smoke_col * smoke_alpha, 0, 255).astype(np.uint8)

        pulse = 1.0 + 0.05 * math.sin(f_idx * 0.31) + 0.03 * math.cos(f_idx * 0.53)
        rx1, ry1 = max(0, fx - 140), max(0, fy - 140)
        rx2, ry2 = min(1080, fx + 140), min(1920, fy + 140)
        if rx2 > rx1 and ry2 > ry1:
            gy_g, gx_g = np.mgrid[ry1:ry2, rx1:rx2].astype(np.float32)
            bloom = np.exp(-(((gx_g - fx) ** 2 + (gy_g - fy) ** 2) / (2.0 * 68.0 * 68.0)))[:, :, None]
            bloom_col = np.array([255.0, 195.0, 95.0], dtype=np.float32) * (0.22 * pulse)
            canvas[ry1:ry2, rx1:rx2] = np.clip(canvas[ry1:ry2, rx1:rx2].astype(np.float32) + bloom * bloom_col, 0, 255).astype(np.uint8)

    elif atm == "polvo":
        t = f_idx / 30.0
        for mx, my, rad, alpha_m, phase in atm_info["motes"]:
            px = int((mx + 14.0 * math.sin(t * 0.45 + phase)) % 1070)
            py = int((my - t * 8.0 + 10.0 * math.cos(t * 0.35 + phase)) % 760)
            if 430 <= px <= 1045 and 40 <= py <= 750:
                cv2.circle(canvas, (px, py), int(max(1, rad * 0.7)), (248, 232, 196), -1)

    elif atm == "crt":
        tx1, ty1, tx2, ty2 = trabajo_box
        sy1, sy2 = max(0, ty1), min(1920, ty2)
        sx1, sx2 = max(0, tx1), min(1080, tx2)
        if sy2 > sy1 and sx2 > sx1:
            canvas[sy1:sy2:3, sx1:sx2] = (canvas[sy1:sy2:3, sx1:sx2].astype(np.float32) * 0.86).astype(np.uint8)
            glow_y1, glow_y2 = min(1920, sy2), min(1920, sy2 + 120)
            if glow_y2 > glow_y1:
                g_fall = np.linspace(0.14, 0.0, glow_y2 - glow_y1, dtype=np.float32)[:, None, None]
                canvas[glow_y1:glow_y2, sx1:sx2] = np.clip(
                    canvas[glow_y1:glow_y2, sx1:sx2].astype(np.float32) + g_fall * np.array([25.0, 120.0, 55.0]),
                    0, 255
                ).astype(np.uint8)


def animar_escritura_epoca_perspectiva(
    frame_src: np.ndarray,
    t_sec: float,
    pulsos: list,
    texto_muestra: str,
    zona_box: tuple[int, int, int, int],
    quad_pts: np.ndarray | None,
    screen_mask: np.ndarray | None,
    epoca: dict,
    f_idx: int,
):
    teclas = 0
    carro_norm = 0.0
    vib_y = 0
    for pt, k_idx, c_val, _ in pulsos:
        if pt <= t_sec:
            if k_idx >= 0:
                teclas += 1
            carro_norm = c_val
            if (t_sec - pt) <= 0.055:
                vib_y = -2
        else:
            break

    modo_txt = epoca["modo_texto"]
    zx1, zy1, zx2, zy2 = zona_box
    cur = "█" if (modo_txt == "pantalla_crt" and f_idx % 12 < 6) else ("_" if (f_idx % 12 < 6) else "")
    vis = texto_muestra[:max(1, teclas)]

    if modo_txt == "rodillo":
        cx_base = (zx1 + zx2) // 2
        pw = int(np.clip((zx2 - zx1) * 0.74, 240, 360))
        cx = int(np.clip(cx_base + (0.45 - carro_norm) * 24, pw // 2 + 40, 1080 - pw // 2 - 40))
        py_bot = int(np.clip(zy1 + 14 + vib_y, 1080, 1460))
        py_top = max(926, py_bot - 148)
        x1, x2 = cx - pw // 2, cx + pw // 2

        sy1, sy2 = max(0, py_top + 6), min(1920, py_bot + 6)
        sx1, sx2 = max(0, x1 + 6), min(1080, x2 + 6)
        if sy2 > sy1 and sx2 > sx1:
            frame_src[sy1:sy2, sx1:sx2] = cv2.convertScaleAbs(frame_src[sy1:sy2, sx1:sx2], alpha=0.55, beta=0)

        pil_c = Image.fromarray(frame_src)
        dc = ImageDraw.Draw(pil_c)
        dc.rectangle([(x1, py_top), (x2, py_bot)], fill="#EFE5CF", outline="#8C785E", width=2)
        chars_por_linea = max(18, (pw - 28) // 10)
        lineas = [vis[i:i + chars_por_linea] for i in range(0, len(vis), chars_por_linea)][-5:]
        f_mini = cargar_fuente(FONT_MONO, 16)
        for idx_l, lin in enumerate(lineas):
            txt_l = lin + (cur if idx_l == len(lineas) - 1 else "")
            dc.text((x1 + 14, py_top + 12 + idx_l * 23), txt_l, fill="#241915", font=f_mini)
        arr_p = np.array(pil_c)
        sh_y1 = max(py_top, py_bot - 22)
        if py_bot > sh_y1:
            grad_r = np.linspace(1.0, 0.72, py_bot - sh_y1, dtype=np.float32)[:, None, None]
            arr_p[sh_y1:py_bot, x1:x2] = np.clip(arr_p[sh_y1:py_bot, x1:x2].astype(np.float32) * grad_r, 0, 255).astype(np.uint8)
        frame_src[:] = arr_p
        return

    sx1 = max(100, min(zx1, 880))
    sx2 = min(980, max(zx2, sx1 + 140))
    sy1 = max(860, min(zy1, 1440))
    sy2 = min(1560, max(zy2, sy1 + 85))

    bw, bh = 520, 360
    es_crt = (modo_txt == "pantalla_crt")
    es_cuaderno = (modo_txt == "cuaderno")

    patch_gray = cv2.cvtColor(frame_src[sy1:sy2, sx1:sx2], cv2.COLOR_RGB2GRAY)
    cristal_claro = (not es_crt) and (not es_cuaderno) and (float(np.median(patch_gray)) > 140.0)

    txt_rgba = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    dc = ImageDraw.Draw(txt_rgba)

    if es_cuaderno:
        tint_rgb = None
        fg_col = (54, 28, 18, 225)
        chars_por_linea = 26
        max_lin = 10
        f_txt = cargar_fuente(FONT_SERIF_ITALIC, 26)
        line_h = 33
        top_pad = 20
    else:
        if es_crt:
            tint_rgb = np.array([8.0, 32.0, 16.0], dtype=np.float32)
            fg_col = (135, 255, 168, 250)
            dc.rectangle([(0, 0), (bw, 34)], fill=(20, 95, 45, 215))
            dc.text((16, 7), "ARCHIVO HISTÓRICO • MURCIA.TXT", fill=(215, 255, 225, 245), font=cargar_fuente(FONT_MONO, 17))
        elif cristal_claro:
            tint_rgb = np.array([242.0, 238.0, 228.0], dtype=np.float32)
            fg_col = (24, 22, 20, 248)
            dc.rectangle([(0, 0), (bw, 34)], fill=(110, 38, 37, 220))
            dc.text((16, 7), "CRÓNICA MURCIANA • EDICIÓN", fill=(244, 239, 230, 245), font=cargar_fuente(FONT_MONO, 17))
        else:
            tint_rgb = np.array([18.0, 26.0, 36.0], dtype=np.float32)
            fg_col = (232, 238, 246, 248)
            dc.rectangle([(0, 0), (bw, 34)], fill=(42, 56, 74, 225))
            dc.text((16, 7), "CRÓNICA MURCIANA • ARCHIVO", fill=(230, 236, 244, 245), font=cargar_fuente(FONT_MONO, 17))
        chars_por_linea = 32
        max_lin = 10
        f_txt = cargar_fuente(FONT_MONO, 21)
        line_h = 29
        top_pad = 48

    lineas = [vis[i:i + chars_por_linea] for i in range(0, len(vis), chars_por_linea)][-max_lin:]
    for idx_l, lin in enumerate(lineas):
        txt_l = lin + ("" if es_cuaderno else (cur if idx_l == len(lineas) - 1 else ""))
        dc.text((22, top_pad + idx_l * line_h), txt_l, fill=fg_col, font=f_txt)

    src_4 = np.array([[0, 0], [bw, 0], [bw, bh], [0, bh]], dtype=np.float32)
    dst_4 = quad_pts if quad_pts is not None else np.array([[sx1, sy1], [sx2, sy1], [sx2, sy2], [sx1, sy2]], dtype=np.float32)
    M = cv2.getPerspectiveTransform(src_4, dst_4)
    warped = cv2.warpPerspective(np.array(txt_rgba), M, (1080, 1920), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0))

    w_rgb = warped[:, :, :3].astype(np.float32)
    w_alp = (warped[:, :, 3].astype(np.float32) / 255.0)[:, :, None]

    if screen_mask is not None:
        m_full = screen_mask[:, :, None]
    else:
        m_full = np.zeros((1920, 1080, 1), dtype=np.float32)
        cv2.fillPoly(m_full[:, :, 0], [dst_4.astype(np.int32)], 1.0)

    if tint_rgb is not None:
        base_f = frame_src.astype(np.float32)
        base_tinted = base_f * (1.0 - 0.42 * m_full) + tint_rgb * (0.42 * m_full)
        out_f = base_tinted * (1.0 - w_alp * m_full) + w_rgb * (w_alp * m_full)
        frame_src[:] = np.clip(out_f, 0, 255).astype(np.uint8)
    else:
        base_f = frame_src.astype(np.float32)
        ink_blend = np.minimum(base_f, w_rgb)
        out_f = base_f * (1.0 - w_alp * m_full * 0.85) + ink_blend * (w_alp * m_full * 0.85)
        frame_src[:] = np.clip(out_f, 0, 255).astype(np.uint8)


# ========================================================
# PAPIRO, GRABADO, EMBLEMAS Y AUDIO DE ESCRITURA POR ÉPOCA
# ========================================================
def crear_mascara_papiro_envejecido(w: int = 860, h: int = 810) -> tuple[np.ndarray, np.ndarray]:
    """Genera lienzo de papiro #EDE1C8 con grano sutil y máscara orgánica sin marco beige exterior."""
    rng = np.random.default_rng(1840)
    base = np.full((h, w, 3), (237.0, 225.0, 200.0), dtype=np.float32)

    noise = rng.normal(0.0, 4.2, (h // 4, w // 4)).astype(np.float32)
    noise_up = cv2.resize(noise, (w, h), interpolation=cv2.INTER_LINEAR)[:, :, None]
    ys = np.linspace(-1.0, 1.0, h, dtype=np.float32)[:, None]
    xs = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
    vig = np.clip((xs * xs * 0.55 + ys * ys * 0.55), 0.0, 1.0)[:, :, None]
    papiro_rgb = np.clip(base + noise_up - vig * np.array([16.0, 18.0, 22.0], dtype=np.float32), 0, 255).astype(np.uint8)

    mask = np.zeros((h, w), dtype=np.float32)
    m = 16
    top_pts = [[x, m + int(4 * math.sin(x * 0.045) + 3 * math.cos(x * 0.11))] for x in range(m, w - m, 12)]
    right_pts = [[w - m - int(4 * math.sin(y * 0.05) + 3 * math.cos(y * 0.13)), y] for y in range(m, h - m, 12)]
    bot_pts = [[x, h - m - int(4 * math.cos(x * 0.04) + 3 * math.sin(x * 0.12))] for x in range(w - m, m, -12)]
    left_pts = [[m + int(4 * math.cos(y * 0.048) + 3 * math.sin(y * 0.10)), y] for y in range(h - m, m, -12)]
    poly = np.array(top_pts + right_pts + bot_pts + left_pts, dtype=np.int32)
    cv2.fillPoly(mask, [poly], 1.0)
    mask = cv2.GaussianBlur(mask, (9, 9), 0)
    return papiro_rgb, mask[:, :, None].astype(np.float32)


def convertir_a_grabado_pergamino(img_pil: Image.Image, size: tuple[int, int] = (600, 600)) -> Image.Image:
    """Convierte una foto o lámina en grabado de tinta sepia/granate integrado sobre papiro #EDE1C8 sin marco exterior."""
    tw, th = size
    src = img_pil.convert("RGB")
    ratio = src.width / max(1, src.height)
    nw = tw
    nh = int(round(nw / ratio))
    if nh > th:
        nh = th
        nw = max(1, int(round(nh * ratio)))
    ox, oy = (tw - nw) // 2, (th - nh) // 2

    lienzo = Image.new("RGB", (tw, th), (237, 225, 200))
    lienzo.paste(src.resize((nw, nh), Image.Resampling.LANCZOS), (ox, oy))
    arr_rgb = np.array(lienzo)

    gray = cv2.cvtColor(arr_rgb, cv2.COLOR_RGB2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8)).apply(gray)

    blur_s = cv2.GaussianBlur(clahe, (3, 3), 0)
    blur_l = cv2.GaussianBlur(clahe, (15, 15), 0).astype(np.float32)
    dog = np.clip((blur_l - blur_s.astype(np.float32)) * 2.8, 0, 255)
    edges = cv2.Canny(blur_s, 50, 135).astype(np.float32)

    ys, xs = np.mgrid[0:th, 0:tw]
    hatch = (((xs + ys) % 6) < 2).astype(np.float32) * np.clip((115.0 - clahe.astype(np.float32)) / 115.0, 0.0, 1.0)

    ink_intensity = np.clip(
        (dog / 255.0) * 0.75 + (edges / 255.0) * 0.65 + hatch * 0.45
        + np.clip((120.0 - clahe.astype(np.float32)) / 180.0, 0.0, 0.55),
        0.0, 1.0
    )

    bg_col = np.array([237.0, 225.0, 200.0], dtype=np.float32)
    ink_col = np.array([62.0, 26.0, 24.0], dtype=np.float32)
    maroon_wash = np.array([110.0, 38.0, 37.0], dtype=np.float32)
    wash_w = np.clip((165.0 - clahe.astype(np.float32)) / 220.0, 0.0, 0.35)[:, :, None]

    out = bg_col * (1.0 - wash_w) + maroon_wash * wash_w
    out = out * (1.0 - ink_intensity[:, :, None]) + ink_col * ink_intensity[:, :, None]

    fade_mask = np.zeros((th, tw), dtype=np.float32)
    pad_x = max(8, min(22, nw // 12))
    pad_y = max(8, min(22, nh // 12))
    cv2.rectangle(fade_mask, (ox + pad_x, oy + pad_y), (ox + nw - pad_x, oy + nh - pad_y), 1.0, -1)
    fade_mask = cv2.GaussianBlur(fade_mask, (31, 31), 0)[:, :, None]

    final = bg_col * (1.0 - fade_mask) + out * fade_mask
    return Image.fromarray(np.clip(final, 0, 255).astype(np.uint8))


def preparar_trazos_dibujo(img_pil: Image.Image, w: int = 600, h: int = 600, base_bg: tuple[int, int, int] = (237, 225, 200)) -> tuple[np.ndarray, list]:
    """Extrae contornos ordenados para animar el trazo a pluma antes de fundir el grabado."""
    rgb = np.array(img_pil.convert("RGB").resize((w, h), Image.Resampling.LANCZOS))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), 45, 130)
    cnts, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)

    filtrados = [c for c in cnts if len(c) >= 4 and cv2.arcLength(c, False) >= 14.0]
    filtrados.sort(key=lambda c: (int(np.min(c[:, 0, 1])) // 36, int(np.min(c[:, 0, 0]))))
    if not filtrados:
        filtrados = [np.array([[[w // 4, h // 2]], [[(3 * w) // 4, h // 2]]], dtype=np.int32)]

    bg_arr = np.array(base_bg, dtype=np.float32)
    diff = np.linalg.norm(rgb.astype(np.float32) - bg_arr, axis=2)
    rgb_clean = rgb.copy()
    rgb_clean[diff < 10.0] = np.array(base_bg, dtype=np.uint8)
    return rgb_clean, filtrados


def preparar_emblema_pergamino(img_pil: Image.Image | None, size: int = 180) -> tuple[np.ndarray | None, np.ndarray | None, list]:
    """Prepara Escudo/Logo proporcional con canal alfa y contornos para pintado final."""
    if img_pil is None:
        return None, None, []

    rgba = np.array(img_pil.convert("RGBA"))
    alp = rgba[:, :, 3]
    if int(np.min(alp)) > 240:
        lum = rgba[:, :, :3].mean(axis=2)
        alp = np.where(lum > 242, 0, 255).astype(np.uint8)
        rgba[:, :, 3] = alp

    ys, xs = np.where(alp > 20)
    if len(xs) > 10 and len(ys) > 10:
        x1, x2 = max(0, int(xs.min()) - 2), min(rgba.shape[1], int(xs.max()) + 3)
        y1, y2 = max(0, int(ys.min()) - 2), min(rgba.shape[0], int(ys.max()) + 3)
        rgba = rgba[y1:y2, x1:x2]

    crop_pil = Image.fromarray(rgba)
    max_inner = max(24, size - 12)
    ratio = crop_pil.width / max(1, crop_pil.height)
    nw = max_inner
    nh = int(round(nw / ratio))
    if nh > max_inner:
        nh = max_inner
        nw = max(1, int(round(nh * ratio)))

    res = crop_pil.resize((nw, nh), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(res, ((size - nw) // 2, (size - nh) // 2), res)

    arr = np.array(canvas)
    em_rgb = arr[:, :, :3].copy()
    em_alpha = (arr[:, :, 3].astype(np.float32) / 255.0)[:, :, None]

    gray = cv2.cvtColor(em_rgb, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (3, 3), 0), 50, 140)
    edges[arr[:, :, 3] < 30] = 0
    cnts, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    em_cnt = [c for c in cnts if len(c) >= 3 and cv2.arcLength(c, False) >= 8.0]
    em_cnt.sort(key=lambda c: (int(np.min(c[:, 0, 1])) // 20, int(np.min(c[:, 0, 0]))))
    return em_rgb, em_alpha, em_cnt


def generar_sonido_escritura_epoca(path_wav: str, dur_total: float, modo_sonido: str) -> list:
    """Sintetiza WAV de escritura/tecleo acorde a la época y devuelve lista de pulsos (t, k_idx, carro, tipo)."""
    sr = 44100
    n_samples = max(sr, int(round(dur_total * sr)))
    buf = np.zeros(n_samples, dtype=np.float32)
    rng = np.random.default_rng(1925)
    pulsos = []

    t = 0.25
    k_idx = 0
    col = 0
    max_cols = 34

    while t < dur_total - 0.5:
        if modo_sonido == "pluma":
            dt = float(rng.uniform(0.08, 0.16))
            if k_idx % 9 == 8:
                dt += float(rng.uniform(0.14, 0.28))
            dur_g = int(0.055 * sr)
            i0 = int(t * sr)
            i1 = min(n_samples, i0 + dur_g)
            if i1 > i0:
                L = i1 - i0
                env = np.sin(np.linspace(0.0, math.pi, L, dtype=np.float32))
                noise = rng.normal(0.0, 1.0, L).astype(np.float32)
                scratch = np.convolve(noise, np.array([0.2, -0.35, 0.35, -0.2], dtype=np.float32), mode="same")
                buf[i0:i1] += scratch * env * 0.28
            pulsos.append((t, k_idx, col / max_cols, "pluma"))
        else:
            dt = float(rng.uniform(0.085, 0.175))
            if k_idx % 7 == 6:
                dt += float(rng.uniform(0.12, 0.24))

            if col >= max_cols:
                i0 = int(t * sr)
                dur_cr = int(0.18 * sr)
                i1 = min(n_samples, i0 + dur_cr)
                if i1 > i0:
                    L = i1 - i0
                    ts = np.arange(L, dtype=np.float32) / sr
                    env = np.exp(-ts * 14.0)
                    if modo_sonido in ("maquina_antigua", "maquina_clasica"):
                        tone = np.sin(2.0 * math.pi * 2150.0 * ts) * 0.35 + rng.normal(0.0, 0.15, L).astype(np.float32)
                    else:
                        tone = np.sin(2.0 * math.pi * 320.0 * ts) * 0.25 + rng.normal(0.0, 0.12, L).astype(np.float32)
                    buf[i0:i1] += tone * env * 0.40
                pulsos.append((t, -1, 0.0, "cr"))
                col = 0
                t += 0.22
                continue

            i0 = int(t * sr)
            dur_k = int(0.032 * sr)
            i1 = min(n_samples, i0 + dur_k)
            if i1 > i0:
                L = i1 - i0
                ts = np.arange(L, dtype=np.float32) / sr
                if modo_sonido in ("maquina_antigua", "maquina_clasica"):
                    click = (
                        np.sin(2.0 * math.pi * (880.0 + rng.uniform(-90, 90)) * ts) * 0.45
                        + rng.normal(0.0, 0.55, L).astype(np.float32)
                    ) * np.exp(-ts * 120.0)
                elif modo_sonido == "maquina_electrica":
                    click = (
                        np.sin(2.0 * math.pi * 620.0 * ts) * 0.35
                        + rng.normal(0.0, 0.45, L).astype(np.float32)
                    ) * np.exp(-ts * 150.0)
                else:
                    click = (
                        np.sin(2.0 * math.pi * (380.0 + rng.uniform(-40, 40)) * ts) * 0.30
                        + rng.normal(0.0, 0.32, L).astype(np.float32)
                    ) * np.exp(-ts * 180.0)
                buf[i0:i1] += click * 0.45

            pulsos.append((t, k_idx, col / max_cols, "key"))

        k_idx += 1
        col = (col + 1) % (max_cols + 1)
        t += dt

    peak = float(np.max(np.abs(buf))) or 1.0
    pcm = np.clip((buf / max(1.0, peak)) * 28000.0, -32767, 32767).astype(np.int16)
    with wave.open(path_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())

    return pulsos


def preparar_estudios_epoca(
    sheets_svc,
    sheet_id: str,
    pestana_estudios: str,
    generar_imagen_ia_gratis,
    llamar_hf_space_wan_i2v,
    descargar_drive_por_id,
    subir_archivo_generico_a_drive,
    subir_video_a_drive,
    solo_epoca: str = "",
):
    ahora = time.strftime("%Y-%m-%d %H:%M")
    rows = sheets_svc.spreadsheets().values().get(
        spreadsheetId=sheet_id, range=f"'{pestana_estudios}'!A2:L"
    ).execute().get("values", [])
    existentes = {}
    for idx, r in enumerate(rows, start=2):
        if r and (r[0] or "").strip():
            existentes[r[0].strip()] = {
                "fila": idx,
                "imagen_id": r[2].strip() if len(r) > 2 else "",
                "video_id": r[3].strip() if len(r) > 3 else "",
                "aprobado": (r[10] if len(r) > 10 else "").strip().upper(),
            }

    for anio in ANIOS_CATALOGO_EPOCAS:
        epoca = obtener_perfil_epoca(anio)
        ep_id = epoca["id"]
        if solo_epoca and ep_id != solo_epoca:
            continue
        cur = existentes.get(ep_id)
        if not solo_epoca:
            if cur and cur["imagen_id"] and cur["aprobado"] != "RECHAZAR":
                continue
            if ep_id in EPOCAS_BLINDADAS and cur and cur["imagen_id"]:
                continue
        cur = existentes.get(ep_id)
        if cur and cur["imagen_id"] and cur["aprobado"] != "RECHAZAR":
            continue
        if ep_id in EPOCAS_BLINDADAS and cur and cur["imagen_id"]:
            continue

        img_pil = None
        for _ in range(2):
            cand = generar_imagen_ia_gratis(epoca["prompt_room"], 576, 1024)
            if cand is None:
                continue
            cand_hd = cand.resize((1080, 1920), Image.Resampling.LANCZOS)
            ok_m, _, _ = detectar_y_validar_manos_21pts(np.array(cand_hd), epoca["modo_texto"])
            img_pil = cand_hd
            if ok_m:
                break
        if img_pil is None:
            continue

        buf = io.BytesIO()
        img_pil.save(buf, format="JPEG", quality=92)
        up_i = subir_archivo_generico_a_drive(buf.getvalue(), "", f"estudio_{ep_id}.jpg", "image/jpeg")
        img_id = up_i.get("id", "")
        if not img_id:
            continue
        ver_img = f"https://drive.google.com/file/d/{img_id}/view"
        vid_id = (cur or {}).get("video_id", "")
        vals = [[
            ep_id, epoca["nombre"], img_id, vid_id,
            "", json.dumps(epoca["default_zona"]), 1140, epoca["modo_texto"],
            ahora, ver_img, "SI",
            f"https://drive.google.com/file/d/{vid_id}/view" if vid_id else "",
        ]]
        if cur:
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=sheet_id, range=f"'{pestana_estudios}'!A{cur['fila']}:L{cur['fila']}",
                valueInputOption="USER_ENTERED", body={"values": vals},
            ).execute()
        else:
            sheets_svc.spreadsheets().values().append(
                spreadsheetId=sheet_id, range=f"'{pestana_estudios}'!A:L",
                valueInputOption="USER_ENTERED", body={"values": vals},
            ).execute()
