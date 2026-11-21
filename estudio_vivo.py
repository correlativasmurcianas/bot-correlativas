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

        # Escaneo complementario izquierda / derecha con realce suave si alguna mano quedó oculta en sombra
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
        if wrist_y <= mcp9_y + 12.0:
            return False, pts_manos, f"Mano {idx_h + 1} invertida/al revés (wrist_y={wrist_y:.0f} <= mcp_y={mcp9_y:.0f})"
        if tip8_y >= wrist_y - 10.0:
            return False, pts_manos, f"Dedos de mano {idx_h + 1} apuntando hacia la cámara"

    pts_manos.sort(key=lambda a: float(a[0, 0]))
    print(f"   -> MediaPipe 21pt OK: {len(pts_manos)} mano(s) en postura natural hacia el escritorio.")
    return True, pts_manos, "ok"


def preparar_animador_manos_21pts(room_u8: np.ndarray, pts_manos: list) -> list:
    """
    Precalcula máscaras articulares dedo a dedo alrededor de los 21 puntos de MediaPipe
    para animar tecleo/escritura fotorrealista con anclaje real en muñeca y nudillos.
    """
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
            # Gradiente desde nudillo (0) a punta (1.15) para flexión real del dedo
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
                sweep_x = (carro_norm - 0.5) * 28.0
                vx = sweep_x + 11.0 * math.sin(t_sec * 5.2) + 4.5 * math.sin(t_sec * 14.0)
                vy = 6.5 * math.cos(t_sec * 3.8) - 4.0 * golpe
                dx_tot += vx * (0.62 * h_data["palm_weight"] + 0.65 * h_data["finger_weights"][0])
                dy_tot += vy * (0.62 * h_data["palm_weight"] + 0.65 * h_data["finger_weights"][0])
            else:
                dy_tot += (3.0 * math.sin(t_sec * 1.7)) * h_data["palm_weight"]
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

        # Sombra sutil bajo la yema del dedo que pulsa la tecla para mayor realismo 3D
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
    """Detecta las 4 esquinas reales [TL, TR, BR, BL] del monitor o cuaderno dentro de trabajo_box."""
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
    """Prepara foco de vela/lámpara, humo o motas de polvo según la época."""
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
        # Sombra cilíndrica realista donde la hoja entra en el rodillo de la máquina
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

    noise = rng.normal(0.0, 4.2, (h // 4, w // 4, 1)).astype(np.float32)
    noise_up = cv2.resize(noise, (w, h), interpolation=cv2.INTER_LINEAR)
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
```

---

#### 2. `reels_maker.py`

```python
import os
import re
import io
import sys
import json
import math
import time
import wave
import random
import base64
import asyncio
import difflib
import tempfile
import subprocess
import urllib.parse
from datetime import datetime
import cv2
import numpy as np
from PIL import Image, ImageDraw
import edge_tts
import pypdfium2 as pdfium
import requests
from curl_cffi import requests as cffi_requests
from google.oauth2 import service_account
from googleapiclient.discovery import build
from google import genai
from google.genai import types

import estudio_vivo as ev

try:
    from faster_whisper import WhisperModel
except Exception:
    WhisperModel = None

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True)

# --- 1. CONFIGURACIÓN ---
RAW_SHEET_ID = os.environ.get("SHEET_ID", "").strip()
SHEET_ID = RAW_SHEET_ID.split("/d/")[1].split("/")[0] if "/d/" in RAW_SHEET_ID else RAW_SHEET_ID
SA_KEY_RAW = os.environ.get("GCP_SA_KEY", "").strip()
DRIVE_UPLOAD_URL = os.environ.get("DRIVE_UPLOAD_URL", "").strip()

GEMINI_KEYS_RAW = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_KEYS = [k.strip() for k in GEMINI_KEYS_RAW.split(",") if k.strip()]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()


def _limpiar_cf_token(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    m = re.search(r"Bearer\s+([A-Za-z0-9_.\-=]+)", s)
    if m:
        tok = m.group(1).strip()
        return "" if ("{" in tok or "}" in tok) else tok
    if "\n" in s or "curl " in s or "{" in s:
        return ""
    return s


def _limpiar_cf_account(raw: str) -> str:
    s = (raw or "").strip()
    m = re.search(r"/accounts/([a-f0-9]{32})", s)
    if m:
        return m.group(1)
    m2 = re.search(r"\b([a-f0-9]{32})\b", s)
    return m2.group(1) if m2 else ("" if ("\n" in s or " " in s) else s)


CF_ACCOUNT_ID = _limpiar_cf_account(os.environ.get("CF_ACCOUNT_ID", "")) or "efd1615872b59df3c81add2512c09392"
CF_API_TOKEN = _limpiar_cf_token(os.environ.get("CF_API_TOKEN", ""))
POLLINATIONS_API_KEY = os.environ.get("POLLINATIONS_API_KEY", "").strip()
HF_TOKEN = os.environ.get("HF_TOKEN", "").strip()
FORZAR_REGENERAR_ESTUDIOS = os.environ.get("FORZAR_REGENERAR_ESTUDIOS", "").strip() == "1"
ACCION_REELS = os.environ.get("ACCION_REELS", "generar_reels").strip().lower()
SOLO_EPOCA = os.environ.get("SOLO_EPOCA", "").strip()

MODELOS_GEMINI = ["gemini-3.5-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash"]
MODELOS_GEMINI_TTS = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]
PESTANA_REELS = "Cola_Reels"
PESTANA_ESTUDIOS = "Estudios_Epocas"
VOZ_NARRACION_RESPALDO = "es-ES-AlvaroNeural"

MARCHAS_LIBRES = [
    (
        "marcha_metal_procesional.ogg",
        "https://commons.wikimedia.org/wiki/Special:FilePath/Kevin_MacLeod_-_Funeral_March_for_Brass.ogg",
        0,
    ),
    (
        "marcha_banda_marine.ogg",
        "https://commons.wikimedia.org/wiki/Special:FilePath/Siegfrieds_funeral_march_and_finale.ogg",
        185,
    ),
]

SA_KEY_JSON = json.loads(SA_KEY_RAW)
creds = service_account.Credentials.from_service_account_info(
    SA_KEY_JSON, scopes=["https://www.googleapis.com/auth/spreadsheets"]
)
sheets_svc = build("sheets", "v4", credentials=creds)


def extraer_drive_id(valor: str) -> str:
    v = (valor or "").strip()
    if not v:
        return ""
    m = re.search(r"/d/([a-zA-Z0-9_-]{15,})", v)
    if m:
        return m.group(1)
    m = re.search(r"[?&]id=([a-zA-Z0-9_-]{15,})", v)
    if m:
        return m.group(1)
    return v


def asegurar_pestana_reels():
    meta = sheets_svc.spreadsheets().get(spreadsheetId=SHEET_ID).execute()
    existentes = {s["properties"]["title"] for s in meta.get("sheets", [])}
    if PESTANA_REELS not in existentes:
        sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": PESTANA_REELS}}}]},
        ).execute()
        cabecera = [[
            "ID_Reel", "Modo", "Cofradia", "Periodico", "Fecha_Doc",
            "Drive_Folder_Id", "Caption", "Guion_JSON", "File_IDs_JSON",
            "Original_File_Id", "Logo_File_Id", "Escudo_File_Id",
            "Estado", "Reel_File_Id", "Reel_Url", "Fecha_Actualizacion"
        ]]
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{PESTANA_REELS}'!A1:P1",
            valueInputOption="USER_ENTERED",
            body={"values": cabecera},
        ).execute()

    if PESTANA_ESTUDIOS not in existentes:
        sheets_svc.spreadsheets().batchUpdate(
            spreadsheetId=SHEET_ID,
            body={"requests": [{"addSheet": {"properties": {"title": PESTANA_ESTUDIOS}}}]},
        ).execute()
        cab_est = [[
            "Epoca_Id", "Nombre", "Imagen_Drive_Id", "Video_Manos_Drive_Id",
            "Ventana_JSON", "Trabajo_JSON", "Y_Corte_Wan", "Modo_Texto", "Fecha_Creacion",
            "Ver_Imagen", "Aprobado", "Ver_Video"
        ]]
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{PESTANA_ESTUDIOS}'!A1:L1",
            valueInputOption="USER_ENTERED",
            body={"values": cab_est},
        ).execute()
    else:
        try:
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_ESTUDIOS}'!L1",
                valueInputOption="USER_ENTERED",
                body={"values": [["Ver_Video"]]},
            ).execute()
        except Exception:
            pass


def leer_estudio_epoca_sheet(epoca_id: str) -> tuple[int, dict] | tuple[None, None]:
    try:
        res = sheets_svc.spreadsheets().values().get(
            spreadsheetId=SHEET_ID, range=f"'{PESTANA_ESTUDIOS}'!A2:L"
        ).execute()
        for idx, r in enumerate(res.get("values", [])):
            if r and (r[0] or "").strip() == epoca_id:
                return idx + 2, {
                    "epoca_id": r[0].strip(),
                    "nombre": r[1] if len(r) > 1 else "",
                    "imagen_id": r[2].strip() if len(r) > 2 else "",
                    "video_id": r[3].strip() if len(r) > 3 else "",
                    "ventana_json": r[4] if len(r) > 4 else "",
                    "trabajo_json": r[5] if len(r) > 5 else "",
                    "y_corte_wan": int(r[6]) if len(r) > 6 and str(r[6]).strip().isdigit() else 1140,
                    "modo_texto": r[7] if len(r) > 7 else "",
                    "ver_url": r[9] if len(r) > 9 else "",
                    "aprobado": (r[10] if len(r) > 10 else "").strip().upper(),
                    "ver_video": r[11] if len(r) > 11 else "",
                }
    except Exception as e:
        print(f"   [Aviso leyendo {PESTANA_ESTUDIOS}] {e}")
    return None, None


def guardar_estudio_epoca_sheet(fila: int | None, epoca: dict, img_id: str, vid_id: str, ventana: list, trabajo: list, y_corte: int, aprobado: str = "PENDIENTE_REVISION"):
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    url_ver = f"https://drive.google.com/file/d/{img_id}/view" if img_id else ""
    url_vid = f"https://drive.google.com/file/d/{vid_id}/view" if vid_id else ""
    valores = [[
        epoca["id"], epoca["nombre"], img_id, vid_id,
        json.dumps(ventana), json.dumps(trabajo), str(y_corte),
        epoca["modo_texto"], ahora, url_ver, aprobado, url_vid
    ]]
    try:
        if fila is not None:
            sheets_svc.spreadsheets().values().update(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_ESTUDIOS}'!A{fila}:L{fila}",
                valueInputOption="USER_ENTERED",
                body={"values": valores},
            ).execute()
        else:
            sheets_svc.spreadsheets().values().append(
                spreadsheetId=SHEET_ID,
                range=f"'{PESTANA_ESTUDIOS}'!A:L",
                valueInputOption="USER_ENTERED",
                body={"values": valores},
            ).execute()
    except Exception as e:
        print(f"   [Aviso guardando {PESTANA_ESTUDIOS}] {e}")


def actualizar_video_estudio_sheet(epoca_id: str, vid_id: str):
    if not vid_id:
        return
    fila, _ = leer_estudio_epoca_sheet(epoca_id)
    if fila is None:
        return
    url_vid = f"https://drive.google.com/file/d/{vid_id}/view"
    try:
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{PESTANA_ESTUDIOS}'!D{fila}",
            valueInputOption="USER_ENTERED",
            body={"values": [[vid_id]]},
        ).execute()
        sheets_svc.spreadsheets().values().update(
            spreadsheetId=SHEET_ID,
            range=f"'{PESTANA_ESTUDIOS}'!L{fila}",
            valueInputOption="USER_ENTERED",
            body={"values": [[url_vid]]},
        ).execute()
    except Exception as e:
        print(f"   [Aviso actualizando vídeo en {PESTANA_ESTUDIOS}] {e}")


def actualizar_fila_reel(fila: int, estado: str, reel_id: str = "", reel_url: str = ""):
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    sheets_svc.spreadsheets().values().update(
        spreadsheetId=SHEET_ID,
        range=f"'{PESTANA_REELS}'!M{fila}:P{fila}",
        valueInputOption="USER_ENTERED",
        body={"values": [[estado, reel_id, reel_url, ahora]]},
    ).execute()


def descargar_drive_por_id(file_id: str) -> bytes:
    file_id = extraer_drive_id(file_id)
    if not file_id:
        return b""
    s = cffi_requests.Session(impersonate="chrome")
    urls = [
        f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t",
        f"https://drive.google.com/uc?export=download&id={file_id}",
        f"https://lh3.googleusercontent.com/d/{file_id}=s2400",
    ]
    for url in urls:
        try:
            r = s.get(url, timeout=25)
            if r.status_code == 200 and len(r.content) > 300:
                ct = (r.headers.get("content-type") or "").lower()
                if "text/html" not in ct:
                    return r.content
                m = re.search(r'confirm=([0-9A-Za-z_]+)', r.text)
                if m:
                    r2 = s.get(f"https://drive.google.com/uc?export=download&confirm={m.group(1)}&id={file_id}", timeout=25)
                    if r2.status_code == 200 and len(r2.content) > 300:
                        ct2 = (r2.headers.get("content-type") or "").lower()
                        if "text/html" not in ct2:
                            return r2.content
        except Exception as e:
            print(f"   [Drive Download ERROR {file_id}] {e}")
    return b""


def bytes_a_imagen_pil(contenido: bytes) -> Image.Image:
    if contenido.startswith(b"%PDF"):
        pdf = pdfium.PdfDocument(contenido)
        page = pdf[0]
        return page.render(scale=2.5).to_pil().convert("RGB")
    return Image.open(io.BytesIO(contenido)).convert("RGBA")


def subir_archivo_generico_a_drive(data_bytes: bytes, folder_id: str, filename: str, mime_type: str) -> dict:
    if not DRIVE_UPLOAD_URL:
        raise RuntimeError("Falta DRIVE_UPLOAD_URL en GitHub Secrets.")

    b64 = base64.b64encode(data_bytes).decode("utf-8")
    payload = {
        "folderId": folder_id or "HISTORIAS_IG",
        "fileName": filename,
        "mimeType": mime_type,
        "fileBase64": b64,
    }
    r = requests.post(DRIVE_UPLOAD_URL, json=payload, allow_redirects=False, timeout=(15, 90))
    if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
        echo_url = r.headers["Location"]
        for intento in range(3):
            time.sleep(1.2 + intento * 1.0)
            r_echo = requests.get(echo_url, timeout=20)
            if r_echo.status_code == 200 and r_echo.text.strip().startswith("{"):
                data = r_echo.json()
                if data.get("error"):
                    raise RuntimeError("Error en Apps Script doPost: " + data["error"])
                return data
    elif r.status_code == 200 and r.text.strip().startswith("{"):
        data = r.json()
        if data.get("error"):
            raise RuntimeError("Error en Apps Script doPost: " + data["error"])
        return data

    time.sleep(2.0)
    r_find = requests.get(
        DRIVE_UPLOAD_URL,
        params={"buscarArchivo": filename, "folderId": folder_id or ""},
        timeout=20,
    )
    if r_find.status_code == 200 and r_find.text.strip().startswith("{"):
        data_find = r_find.json()
        if data_find.get("id"):
            print(f"   -> Archivo recuperado en Drive: {data_find['id']}")
            return data_find

    raise RuntimeError(f"Error subiendo archivo a Drive (HTTP {r.status_code}, {len(data_bytes)//1024} KB): {r.text[:250]}")


def subir_video_a_drive(mp4_bytes: bytes, folder_id: str, filename: str) -> dict:
    if len(mp4_bytes) > 3_400_000:
        print(f"   -> Recomprimiendo vídeo ({len(mp4_bytes)//1024} KB) para subida segura...")
        p_in = None
        p_out = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf_in:
                tf_in.write(mp4_bytes)
                p_in = tf_in.name
            p_out = p_in + ".small.mp4"
            subprocess.run([
                "ffmpeg", "-y", "-i", p_in,
                "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
                "-crf", "28", "-maxrate", "460k", "-bufsize", "920k",
                "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", p_out
            ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with open(p_out, "rb") as f_s:
                mp4_bytes = f_s.read()
            print(f"   -> Tamaño optimizado: {len(mp4_bytes)//1024} KB")
        finally:
            if p_in and os.path.exists(p_in):
                os.remove(p_in)
            if p_out and os.path.exists(p_out):
                os.remove(p_out)

    return subir_archivo_generico_a_drive(mp4_bytes, folder_id, filename, "video/mp4")


def obtener_audio_marcha(tmp_dir: str) -> tuple[str, int]:
    if os.path.isdir("musica"):
        locales = [os.path.join("musica", f) for f in os.listdir("musica") if f.lower().endswith((".mp3", ".ogg", ".wav", ".m4a"))]
        if locales:
            elegido = random.choice(locales)
            print(f"   -> Usando marcha local de musica/: {elegido}")
            return elegido, 0

    candidatas = list(MARCHAS_LIBRES)
    random.shuffle(candidatas)

    for nombre, url, start_sec in candidatas:
        dest = os.path.join(tmp_dir, nombre)
        for metodo in ("requests", "curl_cffi"):
            try:
                if metodo == "requests":
                    r = requests.get(url, headers=ev.WIKIMEDIA_HEADERS, timeout=30, allow_redirects=True)
                else:
                    r = cffi_requests.get(url, headers=ev.WIKIMEDIA_HEADERS, impersonate="chrome", timeout=30)
                if r.status_code == 200 and len(r.content) > 50_000:
                    with open(dest, "wb") as f:
                        f.write(r.content)
                    print(f"   -> Marcha libre descargada ({len(r.content)//1024} KB): {nombre}")
                    return dest, start_sec
            except Exception as e:
                print(f"   [Aviso descargando {nombre} con {metodo}] {e}")

    return "", 0


def _llamar_ia_guion(prompt: str, temp: float = 0.05) -> str:
    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options=types.HttpOptions(timeout=20_000))
        for mod in MODELOS_GEMINI:
            try:
                resp = client.models.generate_content(
                    model=mod,
                    contents=prompt,
                    config=types.GenerateContentConfig(temperature=temp),
                )
                if resp.text and len(resp.text.strip()) > 30:
                    return resp.text.strip()
            except Exception as e:
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    break

    if GROQ_API_KEY:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={"model": "openai/gpt-oss-120b", "messages": [{"role": "user", "content": prompt}], "temperature": temp, "max_tokens": 1100},
                timeout=20,
            )
            if r.status_code == 200:
                txt = (r.json()["choices"][0]["message"].get("content") or "").strip()
                if len(txt) > 30:
                    return txt
        except Exception:
            pass
    return ""


def generar_guion_locucion(cofradia: str, periodico: str, fecha_doc: str, laminas: list, caption: str, palabras_objetivo: str = "80 y 94 palabras exactas (33 a 37 segundos)") -> str:
    resumen_laminas = []
    for idx, lam in enumerate(laminas, 1):
        tit = str(lam.get("titulo", "")).strip()
        cpo = str(lam.get("cuerpo", "")).strip()
        if tit or cpo:
            resumen_laminas.append(f"Lámina {idx}: {tit}. {cpo}")
    base_laminas = "\n".join(resumen_laminas)[:4200]
    base_caption = (caption or "").strip()[:1400]
    base_editorial = (base_laminas + ("\n\nCAPTION VERIFICADO:\n" + base_caption if base_caption else "")).strip()

    prompt = (
        f"Eres el narrador documental de 'Las Correlativas Murcianas'. "
        f"Redacta el guion de locución para un Reel sobre {cofradia} ({periodico}, {fecha_doc}) "
        f"de entre {palabras_objetivo}.\n"
        f"REGLAS INQUEBRANTABLES (CERO INVENCIÓN):\n"
        f"- PROHIBIDO INVENTAR o añadir cualquier dato, fecha, año, nombre, calle, cifra, iglesia o anécdota que NO aparezca literalmente en el TEXTO BASE.\n"
        f"- Si un dato no está escrito abajo, NO lo menciones ni lo supongas.\n"
        f"- Terminología murciana obligatoria: estantes (nunca costaleros), cabo de andas/varas (nunca capataz), mayordomo, capuz, enagüilla, senojil, paso, trono.\n"
        f"- Escribe en castellano correcto CON TODAS SUS TILDES y signos ¿ ¡.\n"
        f"- Empieza con una frase gancho fiel al documento (máximo 12 palabras) y termina invitando brevemente a guardar o comentar ARCHIVO.\n"
        f"- Sin asteriscos, emojis, corchetes ni acotaciones; SOLO texto corrido para leer.\n\n"
        f"TEXTO BASE VERIFICADO:\n{base_editorial}"
    )
    guion = _llamar_ia_guion(prompt, temp=0.05)
    if guion:
        guion = re.sub(r"[*_#\[\]@]", "", guion)
        guion = re.sub(r"\s+", " ", guion).strip()
        return guion

    partes = [f"{str(l.get('titulo', '')).strip()}. {str(l.get('cuerpo', '')).strip()}" for l in laminas[:5]]
    return re.sub(r"\s+", " ", " ".join(partes))[:750]


def _formato_tiempo_srt(segundos: float) -> str:
    ms_total = max(0, int(round(segundos * 1000)))
    h = ms_total // 3600000
    m = (ms_total % 3600000) // 60000
    s = (ms_total % 60000) // 1000
    ms = ms_total % 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _formato_tiempo_ass(segundos: float) -> str:
    cs_total = max(0, int(round(segundos * 100)))
    h = cs_total // 360000
    m = (cs_total % 360000) // 6000
    s = (cs_total % 6000) // 100
    cs = cs_total % 100
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def obtener_duracion_audio(path_audio: str) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", path_audio
    ]).decode().strip()
    return float(out)


def _guardar_bytes_audio_a_mp3(audio_bytes: bytes, path_mp3: str) -> str:
    path_wav = path_mp3 + ".src.wav"
    if audio_bytes.startswith(b"RIFF"):
        with open(path_wav, "wb") as fw:
            fw.write(audio_bytes)
    else:
        with wave.open(path_wav, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(audio_bytes)

    subprocess.run([
        "ffmpeg", "-y", "-i", path_wav, "-ar", "48000", "-ac", "2", "-b:a", "128k", path_mp3
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return path_wav


# --- VOZ BLINDADA (NO MODIFICAR) ---
def _sintetizar_gemini_tts(texto: str, path_mp3: str) -> tuple[bool, str]:
    estilo_doc = (
        "Mature adult male Spanish documentary narrator from Spain (authentic European Castilian "
        "accent, never Latin American). Deep warm baritone voice, natural breathing, solemn, "
        "authoritative yet engaging historical storytelling, clear diction and unhurried cadence."
    )
    for k in GEMINI_KEYS:
        client = genai.Client(api_key=k, http_options={"api_version": "v1beta", "timeout": 60_000})
        for mod in MODELOS_GEMINI_TTS:
            try:
                inter = client.interactions.create(
                    model=mod,
                    input=[{
                        "type": "user_input",
                        "content": [{
                            "type": "text",
                            "text": texto,
                            "annotations": [{"type": "speech_metadata", "style": estilo_doc}],
                        }],
                    }],
                    response_format={"type": "audio"},
                    generation_config={"speech_config": [{"voice": "Charon"}]},
                )
                out_aud = getattr(inter, "output_audio", None)
                raw_data = getattr(out_aud, "data", None) if out_aud is not None else None
                if raw_data:
                    audio_bytes = base64.b64decode(raw_data) if isinstance(raw_data, str) else bytes(raw_data)
                    if len(audio_bytes) > 8000:
                        pw = _guardar_bytes_audio_a_mp3(audio_bytes, path_mp3)
                        print(f"   -> Locución humana realista generada con {mod} (Interactions/Charon es-ES)")
                        return True, pw
            except Exception as e1:
                if "429" in str(e1) or "RESOURCE_EXHAUSTED" in str(e1):
                    break

            try:
                try:
                    sc = types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")
                        ),
                        language_code="es-ES",
                    )
                except Exception:
                    sc = types.SpeechConfig(
                        voice_config=types.VoiceConfig(
                            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")
                        )
                    )
                resp = client.models.generate_content(
                    model=mod,
                    contents=[{
                        "role": "user",
                        "parts": [{"text": texto, "speech_metadata": {"style": estilo_doc}}],
                    }],
                    config=types.GenerateContentConfig(response_modalities=["AUDIO"], speech_config=sc),
                )
                for cand in (getattr(resp, "candidates", None) or []):
                    for part in (getattr(getattr(cand, "content", None), "parts", None) or []):
                        inl = getattr(part, "inline_data", None)
                        if inl and getattr(inl, "data", None):
                            pw = _guardar_bytes_audio_a_mp3(bytes(inl.data), path_mp3)
                            print(f"   -> Locución humana realista generada con {mod} (GenerateContent/Charon es-ES)")
                            return True, pw
            except Exception:
                try:
                    resp2 = client.models.generate_content(
                        model=mod,
                        contents=texto,
                        config=types.GenerateContentConfig(
                            response_modalities=["AUDIO"],
                            speech_config=types.SpeechConfig(
                                voice_config=types.VoiceConfig(
                                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Charon")
                                )
                            ),
                        ),
                    )
                    for cand in (getattr(resp2, "candidates", None) or []):
                        for part in (getattr(getattr(cand, "content", None), "parts", None) or []):
                            inl = getattr(part, "inline_data", None)
                            if inl and getattr(inl, "data", None):
                                pw = _guardar_bytes_audio_a_mp3(bytes(inl.data), path_mp3)
                                print(f"   -> Locución humana realista generada con {mod} (Charon)")
                                return True, pw
                except Exception as e3:
                    print(f"   [Aviso Gemini TTS {mod}] {str(e3)[:140]}")
                    if "429" in str(e3) or "RESOURCE_EXHAUSTED" in str(e3):
                        break
    return False, ""


def _extraer_timestamps_whisper(path_audio: str, texto_guia: str) -> list:
    if WhisperModel is None or not os.path.exists(path_audio):
        return []
    for m_name in ("small", "base"):
        try:
            model = WhisperModel(m_name, device="cpu", compute_type="int8")
            segments, _ = model.transcribe(
                path_audio,
                language="es",
                word_timestamps=True,
                vad_filter=True,
                condition_on_previous_text=False,
                initial_prompt=texto_guia[:350],
            )
            eventos = []
            for seg in segments:
                for w in (getattr(seg, "words", None) or []):
                    wt = (w.word or "").strip()
                    if wt:
                        st = float(w.start)
                        en = max(st + 0.06, min(float(w.end), st + max(0.30, len(wt) * 0.12)))
                        eventos.append((st, en, wt))
            if len(eventos) >= 4:
                print(f"   -> Timestamps Whisper ({m_name}): {len(eventos)} palabras ({eventos[0][0]:.2f}s..{eventos[-1][1]:.2f}s)")
                return eventos
        except Exception as e:
            print(f"   [Aviso alineación Whisper {m_name}] {e}")
    return []


def _alinear_guion_con_timestamps(texto: str, eventos_raw: list, duracion: float) -> list:
    orig_words = [w for w in texto.split() if w.strip()]
    n = len(orig_words)
    if n == 0:
        return []

    def _norm_w(w: str) -> str:
        return re.sub(r"[^\wáéíóúüñ]", "", w.lower())

    pesos = [max(2.0, float(len(_norm_w(w)) or 2) + (1.4 if w.endswith((".", "!", "?")) else (0.7 if w.endswith((",", ";", ":")) else 0.0))) for w in orig_words]

    anchors = {}
    if len(eventos_raw) >= max(5, int(n * 0.40)):
        orig_norm = [_norm_w(w) for w in orig_words]
        wh_norm = [_norm_w(ev_w[2]) for ev_w in eventos_raw]
        sm = difflib.SequenceMatcher(None, orig_norm, wh_norm, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    anchors[i1 + k] = (eventos_raw[j1 + k][0], eventos_raw[j1 + k][1])
            elif tag == "replace" and (i2 - i1) == (j2 - j1):
                for k in range(i2 - i1):
                    if difflib.SequenceMatcher(None, orig_norm[i1 + k], wh_norm[j1 + k]).ratio() >= 0.72:
                        anchors[i1 + k] = (eventos_raw[j1 + k][0], eventos_raw[j1 + k][1])

    print(f"   -> Anclas de voz alineadas: {len(anchors)}/{n} palabras")

    if len(anchors) >= max(4, int(n * 0.30)):
        idx_sorted = sorted(anchors.keys())
        t_first = max(0.0, anchors[idx_sorted[0]][0] - 0.10)
        t_last = min(duracion, max(anchors[idx_sorted[-1]][1] + 0.12, duracion * 0.85))
        anchors_ext = dict(anchors)
        if 0 not in anchors_ext:
            anchors_ext[0] = (max(0.0, t_first - 0.15 * idx_sorted[0]), t_first + 0.12)
        if (n - 1) not in anchors_ext:
            anchors_ext[n - 1] = (max(anchors[idx_sorted[-1]][1], t_last - 0.30), t_last)

        keys = sorted(anchors_ext.keys())
        for k_i in range(1, len(keys)):
            p_k, c_k = keys[k_i - 1], keys[k_i]
            if anchors_ext[c_k][0] <= anchors_ext[p_k][0]:
                anchors_ext[c_k] = (anchors_ext[p_k][0] + 0.08, max(anchors_ext[c_k][1], anchors_ext[p_k][0] + 0.18))

        word_times = [None] * n
        for k_i in range(len(keys) - 1):
            a, b = keys[k_i], keys[k_i + 1]
            t_a = anchors_ext[a][0]
            t_b = anchors_ext[b][0]
            span = max(0.05 * (b - a), t_b - t_a)
            tot_w = sum(pesos[a:b]) or 1.0
            cur_t = t_a
            for idx_w in range(a, b):
                dw = span * (pesos[idx_w] / tot_w)
                word_times[idx_w] = (cur_t, cur_t + dw)
                cur_t += dw
        prev_end = word_times[n - 2][1] if n > 1 else 0.0
        word_times[n - 1] = (max(prev_end, anchors_ext[n - 1][0]), max(anchors_ext[n - 1][1], prev_end + 0.25))
    else:
        t0 = max(0.0, eventos_raw[0][0] if eventos_raw else 0.05)
        t1 = min(duracion, max(eventos_raw[-1][1] if eventos_raw else duracion - 0.08, duracion * 0.90))
        span = max(1.0, t1 - t0)
        tot_w = sum(pesos) or 1.0
        word_times = []
        cur_t = t0
        for idx_w in range(n):
            dw = span * (pesos[idx_w] / tot_w)
            word_times.append((cur_t, cur_t + dw))
            cur_t += dw

    bloques = []
    grupo_w = []
    grupo_t = []
    for w, (ws, we) in zip(orig_words, word_times):
        grupo_w.append(w)
        grupo_t.append((ws, we))
        linea_actual = " ".join(grupo_w)
        corta_puntuacion = w.endswith((".", ",", ";", ":", "!", "?")) and len(grupo_w) >= 2
        if len(grupo_w) >= 5 or len(linea_actual) >= 34 or corta_puntuacion:
            bloques.append([grupo_t[0][0] + 0.25, grupo_t[-1][1] + 0.25, linea_actual])
            grupo_w, grupo_t = [], []
    if grupo_w:
        bloques.append([grupo_t[0][0] + 0.25, max(grupo_t[-1][1] + 0.25, duracion + 0.25), " ".join(grupo_w)])

    for i in range(len(bloques)):
        if i > 0 and bloques[i][0] < bloques[i - 1][1] + 0.01:
            bloques[i - 1][1] = max(bloques[i - 1][0] + 0.18, bloques[i][0] - 0.01)
            if bloques[i][0] < bloques[i - 1][1] + 0.01:
                bloques[i][0] = bloques[i - 1][1] + 0.01
        if bloques[i][1] <= bloques[i][0] + 0.15:
            bloques[i][1] = bloques[i][0] + 0.25

    return [(b[0], b[1], b[2]) for b in bloques]


async def _sintetizar_edge_tts(texto: str, path_mp3: str):
    communicate = edge_tts.Communicate(texto, VOZ_NARRACION_RESPALDO, rate="-5%", pitch="-10Hz", boundary="WordBoundary")
    eventos_palabras = []
    with open(path_mp3, "wb") as f_out:
        async for chunk in communicate.stream():
            tipo = chunk.get("type")
            if tipo == "audio":
                f_out.write(chunk["data"])
            elif tipo in ("WordBoundary", "SentenceBoundary"):
                offset_s = chunk.get("offset", 0) / 10_000_000.0
                dur_s = chunk.get("duration", 0) / 10_000_000.0
                txt = (chunk.get("text") or "").strip()
                if txt:
                    eventos_palabras.append((offset_s, offset_s + max(dur_s, 0.15), txt))
    return eventos_palabras


def generar_audio_y_srt(texto: str, path_mp3: str, path_srt: str, path_ass: str = "") -> float:
    ok_gemini, path_wav_tmp = _sintetizar_gemini_tts(texto, path_mp3)
    if ok_gemini:
        eventos = _extraer_timestamps_whisper(path_wav_tmp or path_mp3, texto)
        if path_wav_tmp and os.path.exists(path_wav_tmp):
            try:
                os.remove(path_wav_tmp)
            except Exception:
                pass
    else:
        print("   -> Respaldo TTS: usando Edge-TTS AlvaroNeural (tono adulto pausado)...")
        eventos = asyncio.run(_sintetizar_edge_tts(texto, path_mp3))

    duracion = obtener_duracion_audio(path_mp3)
    bloques = _alinear_guion_con_timestamps(texto, eventos, duracion)
    if bloques:
        muestra = " | ".join(f"{b[0]:.2f}-{b[1]:.2f}" for b in bloques[:4])
        print(f"   -> Subtítulos alineados ({len(bloques)} bloques, dur={duracion:.2f}s): [{muestra} ...]")

    with open(path_srt, "w", encoding="utf-8") as f_srt:
        for i, (ini, fin, txt) in enumerate(bloques, 1):
            f_srt.write(f"{i}\n{_formato_tiempo_srt(ini)} --> {_formato_tiempo_srt(fin)}\n{txt}\n\n")

    if path_ass:
        ass_header = (
            "[Script Info]\n"
            "ScriptType: v4.00+\n"
            "PlayResX: 1080\n"
            "PlayResY: 1920\n"
            "WrapStyle: 0\n\n"
            "[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,Liberation Serif,42,&H00F5F0E6,&H000000FF,&H00140E0C,&HBB140E0C,1,0,0,0,100,100,0,0,4,14,0,2,65,65,335,1\n\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        )
        with open(path_ass, "w", encoding="utf-8") as f_ass:
            f_ass.write(ass_header)
            for ini, fin, txt in bloques:
                txt_clean = txt.replace("\n", " ").replace("{", "(").replace("}", ")")
                f_ass.write(f"Dialogue: 0,{_formato_tiempo_ass(ini)},{_formato_tiempo_ass(fin)},Default,,0,0,0,,{txt_clean}\n")

    return duracion


def _pegar_imagen_proporcional(canvas: Image.Image, img: Image.Image, box_x: int, box_y: int, box_w: int, box_h: int):
    if img is None:
        return
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    ratio = img.width / img.height
    w = box_w
    h = int(w / ratio)
    if h > box_h:
        h = box_h
        w = int(h * ratio)
    resized = img.resize((max(1, w), max(1, h)), Image.Resampling.LANCZOS)
    dx = box_x + (box_w - w) // 2
    dy = box_y + (box_h - h) // 2
    canvas.paste(resized, (dx, dy), resized)


def _dibujar_cabecera_vertical(draw: ImageDraw.ImageDraw, cofradia: str, periodico: str, fecha_doc: str):
    f_kicker = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 24)
    f_tit = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 34)
    f_sub = ev.cargar_fuente(ev.FONT_SERIF_ITALIC, 24)

    draw.text((88, 92), "LAS CORRELATIVAS MURCIANAS  •  REEL DE ARCHIVO", fill="#5A4A42", font=f_kicker)
    draw.line([(88, 132), (835, 132)], fill="#8C7369", width=2)
    titulo = (cofradia or "SEMANA SANTA DE MURCIA").upper()[:36]
    draw.text((88, 152), titulo, fill="#6A1B1A", font=f_tit)
    sub = f"{periodico} ({fecha_doc})".strip(" ()")
    if sub:
        draw.text((88, 200), sub[:52], fill="#3B322E", font=f_sub)


def _construir_filtro_audio_mezcla(idx_voz: int, idx_marcha: int | None, dur_total: float) -> str:
    if idx_marcha is not None:
        fade_out_st = max(0.5, dur_total - 1.6)
        return (
            f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=1.25[voz];"
            f"[{idx_marcha}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,"
            f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_out_st:.2f}:d=1.6,volume=0.20[mar];"
            f"[voz][mar]amix=inputs=2:duration=longest:dropout_transition=0,volume=2.0[aout]"
        )
    return (
        f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS[aout]"
    )


def construir_clip_mixto_1x1(tmp_dir: str, lam_img: Image.Image, es_portada: bool, audio_path: str, audio_start: int, out_mp4: str):
    dur = 5.0 if es_portada else 6.5
    frames = int(round(dur * 30))

    png_path = os.path.join(tmp_dir, f"mix_src_{'1' if es_portada else 'fin'}.png")
    lam_img.convert("RGB").resize((1080, 1080), Image.Resampling.LANCZOS).save(png_path, quality=95)

    if es_portada:
        zp = f"z='1.0+0.16*(on/{frames})':x='(iw-iw/zoom)*0.45':y='(ih-ih/zoom)*0.22'"
    else:
        zp = f"z='1.0+0.24*(on/{frames})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.48'"

    vf = f"scale=2160:2160,zoompan={zp}:d={frames}:s=1080x1080:fps=30,format=yuv420p"

    if audio_path:
        af = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,"
            f"afade=t=in:st=0:d=0.6,afade=t=out:st={dur-1.0:.2f}:d=1.0,volume=0.65[aout]"
        )
        subprocess.run([
            "ffmpeg", "-y", "-loop", "1", "-i", png_path, "-ss", str(audio_start), "-i", audio_path,
            "-filter_complex", f"[0:v]{vf}[vout];{af}",
            "-map", "[vout]", "-map", "[aout]",
            "-t", f"{dur:.2f}", "-r", "30", "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
            "-c:v", "libx264", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
            "-crf", "24", "-maxrate", "1200k", "-bufsize", "2400k",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "96k",
            "-movflags", "+faststart", out_mp4
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.run([
            "ffmpeg", "-y", "-loop", "1", "-i", png_path, "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
            "-vf", vf, "-t", f"{dur:.2f}", "-r", "30", "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
            "-c:v", "libx264", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
            "-crf", "24", "-maxrate", "1200k", "-bufsize", "2400k",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "96k",
            "-movflags", "+faststart", out_mp4
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def construir_reel_carrusel(
    tmp_dir: str,
    lamina_imgs: list,
    logo_img,
    escudo_img,
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    path_mp3: str,
    path_srt: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
):
    n = len(lamina_imgs)
    dur_total = min(39.2, max(dur_audio + 0.9, 16.0))
    trans_dur = 0.40 if n > 1 else 0.0
    dur_clip = max(2.2, (dur_total + (n - 1) * trans_dur) / n)
    frames_clip = int(round(dur_clip * 30))

    clips = []
    for idx, lam in enumerate(lamina_imgs):
        overlay = Image.new("RGBA", (1080, 1920), "#F4EFE6")
        draw = ImageDraw.Draw(overlay)
        draw.rectangle([(40, 40), (1040, 1880)], outline="#6E2625", width=4)

        _dibujar_cabecera_vertical(draw, cofradia, periodico, fecha_doc)
        _pegar_imagen_proporcional(overlay, logo_img, 868, 70, 126, 126)
        _pegar_imagen_proporcional(overlay, escudo_img, 82, 1756, 86, 86)

        draw.rectangle([(50, 278), (1030, 1258)], fill=(0, 0, 0, 0), outline="#6E2625", width=4)

        bar_x1, bar_y1, bar_x2, bar_y2 = 110, 1296, 970, 1308
        draw.rectangle([(bar_x1, bar_y1), (bar_x2, bar_y2)], fill="#DED4C3")
        progreso_w = int((bar_x2 - bar_x1) * ((idx + 1) / n))
        draw.rectangle([(bar_x1, bar_y1), (bar_x1 + progreso_w, bar_y2)], fill="#6E2625")

        f_ind = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 20)
        draw.text((540, 1336), f"LÁMINA {idx + 1} DE {n}  •  @lascorrelativasmurcianas", fill="#5A4A42", font=f_ind, anchor="mm")

        overlay_path = os.path.join(tmp_dir, f"ov_{idx:02d}.png")
        overlay.save(overlay_path)

        slide_path = os.path.join(tmp_dir, f"lam_{idx:02d}.png")
        lam.convert("RGB").save(slide_path, quality=95)

        if idx == 0:
            zp = f"z='1.0+0.20*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.22'"
        elif idx == n - 1:
            zp = f"z='1.0+0.28*(on/{frames_clip})':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*0.48'"
        elif idx % 2 == 1:
            zp = f"z='1.15':x='(iw-iw/zoom)*0.5':y='(ih-ih/zoom)*(0.14+0.68*(on/{frames_clip}))'"
        else:
            zp = f"z='1.18-0.14*(on/{frames_clip})':x='(iw-iw/zoom)*(0.25+0.50*(on/{frames_clip}))':y='(ih-ih/zoom)*0.42'"

        clip_path = os.path.join(tmp_dir, f"clip_{idx:02d}.mp4")
        vf_clip = (
            f"[0:v]scale=2160:2160,zoompan={zp}:d={frames_clip}:s=980x980:fps=30,vignette=PI/7[slide];"
            f"color=c=#F4EFE6:s=1080x1920:d={dur_clip:.3f}:r=30[base];"
            f"[base][slide]overlay=50:278[with_slide];"
            f"[with_slide][1:v]overlay=0:0,format=yuv420p[v]"
        )

        subprocess.run([
            "ffmpeg", "-y", "-loop", "1", "-i", slide_path, "-i", overlay_path,
            "-filter_complex", vf_clip, "-map", "[v]",
            "-t", f"{dur_clip:.3f}", "-r", "30",
            "-c:v", "libx264", "-preset", "fast", "-crf", "23", clip_path
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        clips.append(clip_path)

    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F5F0E6,BackColour=&HAA1D1D1D,BorderStyle=4,Outline=0,Shadow=0,MarginV=125,Alignment=2"

    inputs_cmd = []
    for c in clips:
        inputs_cmd.extend(["-i", c])
    inputs_cmd.extend(["-i", path_mp3])
    idx_voz = len(clips)
    idx_marcha = None
    if audio_marcha:
        inputs_cmd.extend(["-ss", str(marcha_start), "-i", audio_marcha])
        idx_marcha = len(clips) + 1

    if len(clips) == 1:
        filter_v = f"[0:v]subtitles='{srt_esc}':force_style='{estilo}'[vout]"
    else:
        transiciones = ["slideleft", "dissolve", "slideright", "smoothup"]
        partes = [f"[{i}:v]settb=AVTB[s{i}]" for i in range(len(clips))]
        prev = "s0"
        for k in range(len(clips) - 1):
            offset = max(0.2, (k + 1) * dur_clip - (k + 1) * trans_dur)
            tr = transiciones[k % len(transiciones)]
            out_lbl = f"xf{k}"
            partes.append(f"[{prev}][s{k + 1}]xfade=transition={tr}:duration={trans_dur:.2f}:offset={offset:.3f}[{out_lbl}]")
            prev = out_lbl
        partes.append(f"[{prev}]subtitles='{srt_esc}':force_style='{estilo}'[vout]")
        filter_v = ";".join(partes)

    filter_a = _construir_filtro_audio_mezcla(idx_voz, idx_marcha, dur_total)

    subprocess.run(
        ["ffmpeg", "-y"] + inputs_cmd + [
            "-filter_complex", f"{filter_v};{filter_a}",
            "-map", "[vout]", "-map", "[aout]",
            "-t", f"{dur_total:.2f}", "-r", "30", "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
            "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
            "-crf", "26", "-maxrate", "520k", "-bufsize", "1040k",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "64k",
            "-movflags", "+faststart", out_mp4
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


def construir_reel_periodico(
    tmp_dir: str,
    orig_img: Image.Image,
    logo_img,
    escudo_img,
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    path_mp3: str,
    path_srt: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
):
    dur_total = min(39.2, max(dur_audio + 0.9, 16.0))
    total_frames = int(round(dur_total * 30))

    overlay = Image.new("RGBA", (1080, 1920), "#F4EFE6")
    draw = ImageDraw.Draw(overlay)
    draw.rectangle([(42, 42), (1038, 1878)], outline="#6E2625", width=4)

    _dibujar_cabecera_vertical(draw, cofradia, periodico, fecha_doc)
    _pegar_imagen_proporcional(overlay, logo_img, 868, 70, 126, 126)
    _pegar_imagen_proporcional(overlay, escudo_img, 82, 1756, 86, 86)

    draw.rectangle([(70, 285), (1010, 1385)], fill=(0, 0, 0, 0), outline="#6E2625", width=4)
    f_pie = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 22)
    draw.text((540, 1810), "DOCUMENTO HISTÓRICO ORIGINAL  •  LAS CORRELATIVAS MURCIANAS", fill="#5A4A42", font=f_pie, anchor="mm")

    overlay_path = os.path.join(tmp_dir, "overlay.png")
    overlay.save(overlay_path)

    paper_bg = Image.new("RGB", (1880, 2200), "#EAE4D8")
    orig_rgb = orig_img.convert("RGB")
    ratio = orig_rgb.width / orig_rgb.height
    pw = 1820
    ph = int(pw / ratio)
    if ph > 2140:
        ph = 2140
        pw = int(ph * ratio)
    orig_res = orig_rgb.resize((pw, ph), Image.Resampling.LANCZOS)
    paper_bg.paste(orig_res, ((1880 - pw) // 2, (2200 - ph) // 2))

    orig_path = os.path.join(tmp_dir, "periodico_hd.png")
    paper_bg.save(orig_path, quality=95)

    srt_esc = path_srt.replace("\\", "/").replace(":", "\\:")
    estilo = "FontName=Liberation Serif,FontSize=15,Bold=1,PrimaryColour=&H00F5F0E6,BackColour=&HAA1D1D1D,BorderStyle=4,Outline=0,Shadow=0,MarginV=125,Alignment=2"

    vf_complex = (
        f"[0:v]scale=2820:3300,"
        f"zoompan=z='1.0+0.65*(on/{total_frames})':"
        f"x='(iw-iw/zoom)*(0.5+0.12*sin(on/90))':"
        f"y='(ih-ih/zoom)*(0.12+0.65*(on/{total_frames}))':"
        f"d={total_frames}:s=940x1100:fps=30[paper];"
        f"color=c=#F4EFE6:s=1080x1920:d={dur_total:.2f}:r=30[base];"
        f"[base][paper]overlay=70:285[with_paper];"
        f"[with_paper][1:v]overlay=0:0,subtitles='{srt_esc}':force_style='{estilo}'[vout]"
    )

    inputs = ["-loop", "1", "-i", orig_path, "-i", overlay_path, "-i", path_mp3]
    idx_marcha = None
    if audio_marcha:
        inputs.extend(["-ss", str(marcha_start), "-i", audio_marcha])
        idx_marcha = 3

    af_complex = _construir_filtro_audio_mezcla(2, idx_marcha, dur_total)

    subprocess.run(
        ["ffmpeg", "-y"] + inputs + [
            "-filter_complex", f"{vf_complex};{af_complex}",
            "-map", "[vout]", "-map", "[aout]",
            "-t", f"{dur_total:.2f}", "-r", "30", "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
            "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
            "-crf", "26", "-maxrate", "520k", "-bufsize", "1040k",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "64k",
            "-movflags", "+faststart", out_mp4
        ],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


# ==============================================================================
# 4º MODO: CRÓNICA EN PAPIRO + AMBIENTACIÓN REALISTA POR ÉPOCA + MEDIAPIPE 21 PTS
# ==============================================================================
def _descargar_archivo_wikimedia(titulo_archivo: str) -> dict | None:
    try:
        r = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "titles": titulo_archivo,
                "prop": "imageinfo",
                "iiprop": "url|extmetadata",
                "iiurlwidth": 1024,
                "format": "json",
            },
            headers=ev.WIKIMEDIA_HEADERS,
            timeout=20,
        )
        if r.status_code != 200:
            return None
        pages = (r.json().get("query") or {}).get("pages") or {}
        for _, p in pages.items():
            ii = (p.get("imageinfo") or [{}])[0]
            img_url = ii.get("thumburl") or ii.get("url")
            if not img_url:
                continue
            r_img = requests.get(img_url, headers=ev.WIKIMEDIA_HEADERS, timeout=25)
            if r_img.status_code == 200 and len(r_img.content) > 5000:
                pil_ref = Image.open(io.BytesIO(r_img.content)).convert("RGB")
                desc_meta = (((ii.get("extmetadata") or {}).get("ImageDescription") or {}).get("value") or "")
                cats_meta = (((ii.get("extmetadata") or {}).get("Categories") or {}).get("value") or "")
                desc_clean = re.sub(r"<[^>]+>", " ", f"{desc_meta} {cats_meta}").strip()[:350]
                return {"titulo": titulo_archivo, "url": img_url, "pil": pil_ref, "desc": desc_clean}
    except Exception as e:
        print(f"   [Aviso descargando ref Wikimedia {titulo_archivo}] {e}")
    return None


def descargar_torre_catedral_murcia() -> Image.Image | None:
    for tit in ev.TORRE_CATEDRAL_MURCIA_FILES:
        item = _descargar_archivo_wikimedia(tit)
        if item and item.get("pil") is not None:
            print(f"   -> Torre REAL de la Catedral de Murcia descargada: {tit}")
            return item["pil"]
    return None


def _contiene_lugar_foraneo(texto: str, contexto_permitido: str = "") -> bool:
    t_low = (texto or "").lower()
    ctx_low = (contexto_permitido or "").lower()
    for lug in ev.LUGARES_FORANEOS_PROHIBIDOS:
        if re.search(rf"\b{re.escape(lug)}\b", t_low) and lug not in ctx_low:
            return True
    if "cartagena" in t_low and "cartagena" not in ctx_low:
        return True
    if "lorca" in t_low and "lorca" not in ctx_low:
        return True
    return False


def _parsear_json_vision(txt: str) -> dict | None:
    try:
        limpio = txt.replace("```json", "").replace("```", "").strip()
        p, u = limpio.find("{"), limpio.rfind("}")
        if p != -1 and u > p:
            return json.loads(limpio[p:u + 1])
    except Exception:
        pass
    return None


def _verificar_foto_web_escena(pil_img: Image.Image, query_foto: str, contexto: str) -> bool:
    if not GEMINI_KEYS and not GROQ_API_KEY:
        return False
    buf = io.BytesIO()
    pil_img.convert("RGB").resize((480, 480), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=80)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    prompt = (
        f"Eres un verificador histórico de la ciudad de MURCIA (España). Inspecciona esta fotografía descargada para: '{query_foto}' ({contexto[:160]}).\n"
        f"1) Escribe en 'que_ves' exactamente qué aparece en la imagen (máx 10 palabras).\n"
        f"2) Devuelve valido: true ÚNICAMENTE si corresponde a arquitectura española/murciana, paso o escultura de la Semana Santa de Murcia o personaje español relacionado, "
        f"SIN marcas de agua ni texto grande encima.\n"
        f"RECHAZA (valido: false) si parece arquitectura colonial hispanoamericana (Perú, México, Andes), si muestra animales/objetos ajenos, carteles modernos, mapas o si tienes dudas de que sea de Murcia.\n"
        f"Responde SOLO JSON: {{\"que_ves\": \"...\", \"valido\": true/false}}"
    )
    for k in GEMINI_KEYS[:1]:
        for mod in ("gemini-3.8-flash", "gemini-3.5-flash-lite"):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent",
                    headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                    json={
                        "contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 120},
                    },
                    timeout=14,
                )
                if r.status_code == 200:
                    res = _parsear_json_vision(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                    if res is not None and "valido" in res:
                        ok = bool(res["valido"])
                        print(f"   [Filtro Web '{query_foto}'] vio='{res.get('que_ves', '')}' -> valido={ok}")
                        return ok
            except Exception:
                pass
    if GROQ_API_KEY:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={
                    "model": "qwen/qwen3.8-27b", "temperature": 0.0, "max_tokens": 120,
                    "reasoning_effort": "none", "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}],
                },
                timeout=14,
            )
            if r.status_code == 200:
                res = _parsear_json_vision(r.json()["choices"][0]["message"]["content"])
                if res is not None and "valido" in res:
                    ok = bool(res["valido"])
                    print(f"   [Filtro Web Groq '{query_foto}'] vio='{res.get('que_ves', '')}' -> valido={ok}")
                    return ok
        except Exception:
            pass
    return False


def buscar_foto_real_web_escena(query_foto: str, contexto: str, urls_usadas: set) -> Image.Image | None:
    q = (query_foto or "").strip()
    if not q:
        return None
    if "murcia" not in q.lower():
        q = f"{q} Murcia"
    candidatos = []

    try:
        r_wp = requests.get(
            "https://es.wikipedia.org/w/api.php",
            params={"action": "query", "generator": "search", "gsrsearch": q, "gsrlimit": 5, "prop": "pageimages|extracts", "piprop": "original|thumbnail", "pithumbsize": 1024, "exintro": 1, "explaintext": 1, "exchars": 350, "format": "json"},
            headers=ev.WIKIMEDIA_HEADERS, timeout=12,
        )
        if r_wp.status_code == 200:
            for _, p in ((r_wp.json().get("query") or {}).get("pages") or {}).items():
                wp_title = p.get("title", "")
                texto_wp = f"{wp_title} {p.get('extract', '')}"
                if _contiene_lugar_foraneo(texto_wp, contexto) or "murcia" not in texto_wp.lower():
                    continue
                u_best = (p.get("thumbnail") or {}).get("source") or (p.get("original") or {}).get("source") or ""
                if u_best and u_best not in urls_usadas and not _contiene_lugar_foraneo(u_best, contexto):
                    candidatos.append(([u_best], f"Wikipedia-ES:{wp_title}"))
    except Exception:
        pass

    try:
        r_cm = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={"action": "query", "generator": "search", "gsrnamespace": 6, "gsrsearch": f"filetype:bitmap {q}", "gsrlimit": 8, "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": 1024, "format": "json"},
            headers=ev.WIKIMEDIA_HEADERS, timeout=12,
        )
        if r_cm.status_code == 200:
            for _, p in ((r_cm.json().get("query") or {}).get("pages") or {}).items():
                cm_title = p.get("title", "")
                ii = (p.get("imageinfo") or [{}])[0]
                ext = ii.get("extmetadata") or {}
                meta_txt = f"{cm_title} {(ext.get('ImageDescription') or {}).get('value', '')} {(ext.get('Categories') or {}).get('value', '')}"
                if _contiene_lugar_foraneo(meta_txt, contexto) or "murcia" not in meta_txt.lower():
                    continue
                u_c = ii.get("thumburl") or ii.get("url") or ""
                if u_c and u_c not in urls_usadas:
                    candidatos.append(([u_c], f"Wikimedia:{cm_title}"))
    except Exception:
        pass

    if ev.DDGS is not None and len(candidatos) < 4:
        for q_try in (f'"{q}" España', q):
            for backend_opt in ("bing", "duckduckgo", "auto"):
                try:
                    ddgs = ev.DDGS(timeout=12)
                    try:
                        res = list(ddgs.images(query=q_try, region="es-es", safesearch="moderate", max_results=10, backend=backend_opt))
                    except TypeError:
                        res = list(ddgs.images(q_try, region="es-es", max_results=10))
                    for item in res:
                        img_u = item.get("image") or ""
                        th_u = item.get("thumbnail") or ""
                        tit = f"{item.get('title') or ''} {item.get('source') or ''} {img_u}"
                        if img_u and img_u not in urls_usadas and not _contiene_lugar_foraneo(tit, contexto) and "murcia" in tit.lower():
                            candidatos.append(([img_u, th_u], f"Web/{backend_opt}"))
                    if candidatos:
                        break
                except Exception:
                    continue
            if len(candidatos) >= 6:
                break

    revisados = 0
    for url_pair, fuente in candidatos:
        main_u = url_pair[0]
        if main_u in urls_usadas:
            continue
        im = None
        for u in url_pair:
            if not u or not u.startswith("http") or any(dom in u.lower() for dom in ev.DOMINIOS_MARCA_AGUA):
                continue
            try:
                r = requests.get(u, headers=ev.WEB_HEADERS, timeout=12, allow_redirects=True)
                if r.status_code == 200 and len(r.content) > 14_000 and "image" in (r.headers.get("content-type") or "").lower():
                    tmp_im = Image.open(io.BytesIO(r.content)).convert("RGB")
                    if tmp_im.width >= 320 and tmp_im.height >= 240 and 0.45 <= (tmp_im.width / max(1, tmp_im.height)) <= 2.3:
                        im = tmp_im
                        break
            except Exception:
                pass
        if im is None:
            continue
        revisados += 1
        if _verificar_foto_web_escena(im, q, contexto):
            urls_usadas.add(main_u)
            print(f"   -> Foto real VERIFICADA ({fuente}) para '{q}'")
            return im
        urls_usadas.add(main_u)
        if revisados >= 5:
            break
    return None


def buscar_referencias_reales_murcia(cofradia: str, texto_locucion: str) -> list:
    txt_norm = (cofradia + " " + texto_locucion).lower()
    candidatos_titulos = []
    for keywords, files in ev.PASOS_EXACTOS_MURCIA:
        if any(kw in txt_norm for kw in keywords):
            candidatos_titulos.extend(files)
    candidatos_titulos.extend(["File:Estantecolorao.jpg", "File:Penitenteymayordomomorao.JPG"])

    vistos = set()
    refs = []
    for tit in candidatos_titulos:
        if tit in vistos:
            continue
        vistos.add(tit)
        item = _descargar_archivo_wikimedia(tit)
        if item:
            refs.append(item)
        if len(refs) >= 4:
            break
    return refs


def generar_imagen_img2img_ref(ref_item: dict, prompt_en: str, width: int = 860, height: int = 860) -> Image.Image | None:
    ref_pil = ref_item.get("pil")
    ref_url = ref_item.get("url", "")
    if CF_ACCOUNT_ID and CF_API_TOKEN and ref_pil is not None:
        buf = io.BytesIO()
        ref_pil.convert("RGB").resize((width, height), Image.Resampling.LANCZOS).save(buf, format="PNG")
        png_bytes = buf.getvalue()
        seed_val = random.randint(1, 2_147_483_647)
        for cf_mod in ("@cf/black-forest-labs/flux-2-klein-9b", "@cf/black-forest-labs/flux-2-klein-4b"):
            try:
                url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{cf_mod}"
                r = requests.post(
                    url,
                    headers={"Authorization": f"Bearer {CF_API_TOKEN}"},
                    files={"input_image_0": ("ref.png", png_bytes, "image/png")},
                    data={"prompt": prompt_en[:1200], "width": str(width), "height": str(height), "seed": str(seed_val), "guidance": "4.5"},
                    timeout=55,
                )
                if r.status_code == 200:
                    b64 = ((r.json().get("result") or {}).get("image") or "").strip()
                    if b64:
                        return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
            except Exception as e:
                print(f"   [CF img2img ERR] {e}")

    if POLLINATIONS_API_KEY and ref_url:
        for p_mod in ("flux-2-klein-4b", "flux"):
            try:
                q_p = urllib.parse.quote(prompt_en[:550])
                q_img = urllib.parse.quote(ref_url, safe="")
                url = f"https://gen.pollinations.ai/image/{q_p}?model={p_mod}&width={width}&height={height}&nologo=true&image={q_img}"
                r = requests.get(url, headers={"Authorization": f"Bearer {POLLINATIONS_API_KEY}"}, timeout=55)
                if r.status_code == 200 and len(r.content) > 5000 and "image" in (r.headers.get("content-type") or "").lower():
                    return Image.open(io.BytesIO(r.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
            except Exception:
                pass
    return None


def generar_imagen_ia_gratis(prompt_en: str, width: int = 860, height: int = 860, seed: int | None = None) -> Image.Image | None:
    seed_val = seed if seed is not None else random.randint(1, 2_147_483_647)
    if CF_ACCOUNT_ID and CF_API_TOKEN:
        for cf_mod in ("@cf/black-forest-labs/flux-2-klein-9b", "@cf/black-forest-labs/flux-2-klein-4b"):
            try:
                url = f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/run/{cf_mod}"
                r = requests.post(
                    url,
                    headers={"Authorization": f"Bearer {CF_API_TOKEN}"},
                    files={"prompt": (None, prompt_en[:1400]), "width": (None, str(width)), "height": (None, str(height)), "seed": (None, str(seed_val)), "guidance": (None, "4.5")},
                    timeout=55,
                )
                if r.status_code == 200:
                    b64 = ((r.json().get("result") or {}).get("image") or "").strip()
                    if b64:
                        return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
            except Exception as e:
                print(f"   [CF {cf_mod} ERR] {e}")

    if POLLINATIONS_API_KEY:
        try:
            q = urllib.parse.quote(prompt_en[:600])
            url = f"https://gen.pollinations.ai/image/{q}?model=flux&width={width}&height={height}&seed={seed_val}&nologo=true"
            r = requests.get(url, headers={"Authorization": f"Bearer {POLLINATIONS_API_KEY}"}, timeout=50)
            if r.status_code == 200 and len(r.content) > 5000 and "image" in (r.headers.get("content-type") or "").lower():
                return Image.open(io.BytesIO(r.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        except Exception:
            pass

    if HF_TOKEN:
        try:
            r = requests.post(
                "https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell",
                headers={"Authorization": f"Bearer {HF_TOKEN}"},
                json={"inputs": prompt_en}, timeout=50,
            )
            if r.status_code == 200 and len(r.content) > 5000:
                return Image.open(io.BytesIO(r.content)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        except Exception:
            pass
    return None


def _reparar_manos_en_estudio(cand_pil: Image.Image, epoca: dict) -> Image.Image | None:
    if epoca["modo_texto"] == "cuaderno":
        accion = f"{ev.POV_MANOS_PRIMERA_PERSONA} in 19th-century sleeves and cuffs, right hand holding feather quill writing on lower-right parchment"
    elif epoca["modo_texto"] == "rodillo":
        accion = f"{ev.POV_MANOS_PRIMERA_PERSONA} in period sleeves and cuffs, fingers curved naturally over the typewriter keys"
    else:
        accion = f"{ev.POV_MANOS_PRIMERA_PERSONA} in period sleeves, fingers resting naturally on the keyboard keys without covering the monitor"
    prompt_edit = f"Keep the exact room, window, lamp, desk, and device from image 0 unchanged. Replace the hands in the lower third foreground with {accion}. Photorealistic 35mm lighting, no text."
    return generar_imagen_img2img_ref({"pil": cand_pil}, prompt_edit, width=576, height=1024)


def _verificar_estudio_con_manos(room_pil: Image.Image, epoca: dict) -> tuple[bool, list]:
    room_u8 = np.array(room_pil.convert("RGB").resize((1080, 1920), Image.Resampling.LANCZOS))
    ok_mp, pts_manos, mot_mp = ev.detectar_y_validar_manos_21pts(room_u8, epoca["modo_texto"])
    if not ok_mp:
        print(f"   [MediaPipe 21pt RECHAZÓ estudio] {mot_mp}")
        return False, pts_manos

    if not GEMINI_KEYS and not GROQ_API_KEY:
        return True, pts_manos

    buf = io.BytesIO()
    room_pil.convert("RGB").resize((432, 768), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=80)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

    modo = epoca["modo_texto"]
    req_txt = (
        "un pliego/cuaderno claro abierto sobre la mesa" if modo == "cuaderno"
        else ("una máquina de escribir antigua con rodillo y teclas" if modo == "rodillo"
              else "la pantalla rectangular del ordenador/portátil vista de frente y su teclado")
    )
    prompt = (
        f"Inspecciona esta foto de estudio de época ({epoca['nombre']}).\n"
        f"RECHAZA (ok: false) si:\n"
        f"1) No se ve claramente {req_txt}.\n"
        f"2) Las manos están AL REVÉS (palmas mirando a la cámara o dedos entrando desde arriba/lados), deformes o tienen dedos de más.\n"
        f"3) La mano tapa la pantalla o el centro del cuaderno.\n"
        f"Responde SOLO JSON: {{\"ok\": true/false, \"motivo\": \"breve\"}}"
    )
    for k in GEMINI_KEYS[:1]:
        try:
            r = requests.post(
                "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent",
                headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                json={"contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 90}},
                timeout=12,
            )
            if r.status_code == 200:
                res = _parsear_json_vision(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                if res is not None and "ok" in res:
                    if not res["ok"]:
                        print(f"   [Auditor IA RECHAZÓ estudio] {res.get('motivo', '')}")
                    return bool(res["ok"]), pts_manos
        except Exception:
            pass
    return True, pts_manos


def _detectar_zonas_estudio_epoca(room_pil: Image.Image, epoca: dict) -> tuple[dict, np.ndarray | None, np.ndarray | None]:
    default = {"ventana": [30, 500, 560, 1070], "trabajo": list(epoca["default_zona"])}
    buf = io.BytesIO()
    room_pil.convert("RGB").resize((540, 960), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=85)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")
    prompt = (
        "Detecta en esta imagen dos cajas delimitadoras normalizadas 0..1000 [ymin, xmin, ymax, xmax]:\n"
        "1) 'ventana': el área de los cristales/cielo de la ventana en la parte superior derecha.\n"
        f"2) 'trabajo': {epoca['prompt_detect']}.\n"
        "Responde SOLO JSON válido: {\"ventana\": [ymin, xmin, ymax, xmax], \"trabajo\": [ymin, xmin, ymax, xmax]}"
    )

    res = None
    for k in GEMINI_KEYS[:1]:
        for mod in ("gemini-3.8-flash", "gemini-3.5-flash-lite"):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent",
                    headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                    json={"contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 150}},
                    timeout=15,
                )
                if r.status_code == 200:
                    res = _parsear_json_vision(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                    if res:
                        break
            except Exception:
                pass
        if res:
            break

    if res is None and GROQ_API_KEY:
        try:
            r = cffi_requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
                json={"model": "qwen/qwen3.8-27b", "temperature": 0.0, "max_tokens": 150, "reasoning_effort": "none", "response_format": {"type": "json_object"}, "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}]},
                timeout=15,
            )
            if r.status_code == 200:
                res = _parsear_json_vision(r.json()["choices"][0]["message"]["content"])
        except Exception:
            pass

    out = dict(default)
    if res:
        for clave in ("ventana", "trabajo"):
            box = res.get(clave)
            if isinstance(box, list) and len(box) == 4:
                y1, x1, y2, x2 = [int(v) for v in box]
                if 0 <= y1 < y2 <= 1000 and 0 <= x1 < x2 <= 1000:
                    out[clave] = [int(y1 * 1.920), int(x1 * 1.080), int(y2 * 1.920), int(x2 * 1.080)]

    room_np = np.array(room_pil.convert("RGB"))
    ty1, tx1, ty2, tx2 = out["trabajo"]
    quad_pts = ev.detectar_quad_superficie(room_np, (tx1, ty1, tx2, ty2), epoca["modo_texto"])
    screen_mask = None
    if quad_pts is not None:
        m_u8 = np.zeros((1920, 1080), dtype=np.uint8)
        cv2.fillPoly(m_u8, [quad_pts.astype(np.int32)], 255)
        screen_mask = cv2.GaussianBlur(m_u8, (5, 5), 0).astype(np.float32) / 255.0
        xs_q, ys_q = quad_pts[:, 0], quad_pts[:, 1]
        out["trabajo"] = [int(np.min(ys_q)), int(np.min(xs_q)), int(np.max(ys_q)), int(np.max(xs_q))]

    print(f"   -> Zonas estudio: ventana={out['ventana']} | trabajo={out['trabajo']} | quad={'SI' if quad_pts is not None else 'NO'}")
    return out, screen_mask, quad_pts


def construir_habitacion_realista_con_catedral(torre_pil: Image.Image | None, epoca: dict, tmp_dir: str, folder_id_cache: str = "", forzar_esta: bool = False):
    W, H = 1080, 1920
    ruta_fija = f"assets/estudio_{epoca['id']}.png"

    fila_cache, cache = leer_estudio_epoca_sheet(epoca["id"])
    es_blindada = (epoca["id"] in ev.EPOCAS_BLINDADAS) and not (ACCION_REELS == "regenerar_epoca" and SOLO_EPOCA == epoca["id"])
    rechazada = (cache is not None and cache.get("aprobado") == "RECHAZAR" and not es_blindada)
    usar_cache = (cache is not None and cache.get("imagen_id") and not forzar_esta and not rechazada and not FORZAR_REGENERAR_ESTUDIOS) or (es_blindada and cache and cache.get("imagen_id"))

    if not os.path.exists(ruta_fija) and usar_cache:
        img_bytes = descargar_drive_por_id(cache["imagen_id"])
        if img_bytes:
            try:
                room_u8 = np.array(bytes_a_imagen_pil(img_bytes).convert("RGB").resize((W, H), Image.Resampling.LANCZOS))
                trabajo = json.loads(cache["trabajo_json"]) if cache.get("trabajo_json") else list(epoca["default_zona"])
                ty1, tx1, ty2, tx2 = trabajo
                tx1 = max(40, min(int(tx1), 880))
                tx2 = min(1040, max(int(tx2), tx1 + 140))
                ty1 = max(600, min(int(ty1), 1500))
                ty2 = min(1680, max(int(ty2), ty1 + 70))

                quad_pts = ev.detectar_quad_superficie(room_u8, (tx1, ty1, tx2, ty2), epoca["modo_texto"])
                screen_mask = None
                if quad_pts is not None:
                    m_u8 = np.zeros((1920, 1080), dtype=np.uint8)
                    cv2.fillPoly(m_u8, [quad_pts.astype(np.int32)], 255)
                    screen_mask = cv2.GaussianBlur(m_u8, (5, 5), 0).astype(np.float32) / 255.0

                _, pts_manos, _ = ev.detectar_y_validar_manos_21pts(room_u8, epoca["modo_texto"])
                anim_manos = ev.preparar_animador_manos_21pts(room_u8, pts_manos)
                depth = ev.estimar_profundidad_25d(room_u8)
                atm_info = ev.preparar_atmosfera_epoca(room_u8, epoca)
                print(f"   -> Estudio FIJO cacheado [{epoca['nombre']}] | MediaPipe 21pt manos={len(anim_manos)}")
                return room_u8, depth, (tx1, ty1, tx2, ty2), screen_mask, quad_pts, anim_manos, atm_info
            except Exception as e_c:
                print(f"   [Aviso cargando caché de época {epoca['id']}] {e_c}")

    room_pil = None
    verificado_ok = False
    pts_manos = []
    if os.path.exists(ruta_fija):
        print(f"   -> Cargando estudio fijo local: {ruta_fija}")
        room_pil = Image.open(ruta_fija).convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
        _, pts_manos, _ = ev.detectar_y_validar_manos_21pts(np.array(room_pil), epoca["modo_texto"])
        verificado_ok = True
    else:
        print(f"   -> Generando estudio histórico [{epoca['nombre']}]...")
        for intento in range(3):
            gen = generar_imagen_ia_gratis(epoca["prompt_room"], width=576, height=1024, seed=random.randint(1, 2_147_483_647))
            if gen is None:
                continue
            cand = gen.resize((W, H), Image.Resampling.LANCZOS)
            room_pil = cand
            ok_v, pts_v = _verificar_estudio_con_manos(cand, epoca)
            if ok_v:
                pts_manos = pts_v
                verificado_ok = True
                break

        if room_pil is not None and not verificado_ok:
            print("   -> Aplicando reparación de manos en 1ª persona con flux-2-klein-9b...")
            rep = _reparar_manos_en_estudio(room_pil, epoca)
            if rep is not None:
                cand_rep = rep.resize((W, H), Image.Resampling.LANCZOS)
                ok_v, pts_v = _verificar_estudio_con_manos(cand_rep, epoca)
                if ok_v:
                    room_pil = cand_rep
                    pts_manos = pts_v
                    verificado_ok = True

    if room_pil is None:
        room_pil = Image.new("RGB", (W, H), "#221813")
        zonas = {"ventana": [30, 500, 560, 1070], "trabajo": list(epoca["default_zona"])}
        screen_mask, quad_pts = None, None
        generacion_real = False
    else:
        zonas, screen_mask, quad_pts = _detectar_zonas_estudio_epoca(room_pil, epoca)
        generacion_real = True

    wy1, wx1, wy2, wx2 = zonas["ventana"]
    wy1, wx1 = max(0, wy1), max(100, wx1)
    wy2, wx2 = min(900, wy2), min(W, wx2)
    if (wx2 - wx1) < 220 or (wy2 - wy1) < 220:
        wy1, wx1, wy2, wx2 = 30, 500, 560, 1070

    arr_room = np.array(room_pil).astype(np.float32)

    if torre_pil is not None:
        ww, wh = wx2 - wx1, wy2 - wy1
        t_res = torre_pil.convert("RGB")
        ratio_t = t_res.width / max(1, t_res.height)
        nw = ww
        nh = int(nw / ratio_t)
        if nh < wh:
            nh = wh
            nw = int(nh * ratio_t)
        t_fit = t_res.resize((nw, nh), Image.Resampling.LANCZOS)
        left = max(0, (nw - ww) // 2)
        top = max(0, int((nh - wh) * 0.16))
        t_crop = t_fit.crop((left, top, left + ww, top + wh))

        tinte = np.array(epoca["tinte_luz"], dtype=np.float32)
        arr_t = cv2.GaussianBlur(np.array(t_crop), (5, 5), 0).astype(np.float32)
        arr_t = np.clip(arr_t * tinte + np.array([12, 8, 4]), 0, 255)

        roi_u8 = np.clip(arr_room[wy1:wy2, wx1:wx2], 0, 255).astype(np.uint8)
        gray_win = cv2.cvtColor(roi_u8, cv2.COLOR_RGB2GRAY).astype(np.float32)
        sky_mask = np.clip((gray_win - 95.0) / 60.0, 0.0, 1.0)

        pad = max(10, min(20, min(ww, wh) // 10))
        edge_mask = np.zeros((wh, ww), dtype=np.float32)
        cv2.rectangle(edge_mask, (pad, pad), (ww - pad, wh - pad), 1.0, -1)
        edge_mask = cv2.GaussianBlur(edge_mask, (27, 27), 0)

        final_mask = cv2.GaussianBlur(sky_mask * edge_mask, (7, 7), 0)[:, :, None]
        if float(np.mean(final_mask)) < 0.08:
            final_mask = edge_mask[:, :, None]

        roi = arr_room[wy1:wy2, wx1:wx2]
        arr_room[wy1:wy2, wx1:wx2] = roi * (1.0 - final_mask) + arr_t * final_mask

    room_u8 = np.ascontiguousarray(np.clip(arr_room, 0, 255).astype(np.uint8))
    depth = ev.estimar_profundidad_25d(room_u8)
    anim_manos = ev.preparar_animador_manos_21pts(room_u8, pts_manos)
    atm_info = ev.preparar_atmosfera_epoca(room_u8, epoca)
    ty1, tx1, ty2, tx2 = zonas["trabajo"]

    if generacion_real and not os.path.exists(ruta_fija) and DRIVE_UPLOAD_URL:
        try:
            buf_jpg = io.BytesIO()
            Image.fromarray(room_u8).save(buf_jpg, format="JPEG", quality=93)
            up_img = subir_archivo_generico_a_drive(buf_jpg.getvalue(), folder_id_cache, f"cache_estudio_{epoca['id']}.jpg", "image/jpeg")
            img_id_saved = up_img.get("id", "")
            if img_id_saved:
                estado_ap = "SI" if verificado_ok else "REVISAR_MANOS"
                vid_prev = (cache.get("video_id", "") if cache else "")
                guardar_estudio_epoca_sheet(fila_cache, epoca, img_id_saved, vid_prev, [wy1, wx1, wy2, wx2], [ty1, tx1, ty2, tx2], 1140, aprobado=estado_ap)
                print(f"   -> Estudio [{epoca['id']}] guardado en Drive: https://drive.google.com/file/d/{img_id_saved}/view")
        except Exception as e_save:
            print(f"   [Aviso guardando caché de época] {e_save}")

    return room_u8, depth, (tx1, ty1, tx2, ty2), screen_mask, quad_pts, anim_manos, atm_info


def generar_preview_estudio_mp4(
    tmp_dir: str,
    epoca: dict,
    room_rgb: np.ndarray,
    room_depth: np.ndarray,
    trabajo_box: tuple[int, int, int, int],
    screen_mask: np.ndarray | None,
    quad_pts: np.ndarray | None,
    anim_manos: list,
    atm_info: dict,
    folder_id_cache: str,
) -> str:
    """Renderiza un clip MP4 de 5s con manos MediaPipe 21pt, texto en perspectiva y atmósfera real para revisión visual."""
    if not DRIVE_UPLOAD_URL:
        return ""

    dur = 5.0
    fps = 30
    total_frames = int(round(dur * fps))
    path_keys = os.path.join(tmp_dir, f"prev_keys_{epoca['id']}.wav")
    pulsos = ev.generar_sonido_escritura_epoca(path_keys, dur, epoca["sonido"])
    out_mp4 = os.path.join(tmp_dir, f"preview_{epoca['id']}.mp4")

    cmd_ff = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24", "-s", "1080x1920", "-r", str(fps), "-i", "-",
        "-i", path_keys,
        "-filter_complex", f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,atrim=0:{dur:.2f},volume=0.85[aout]",
        "-map", "0:v", "-map", "[aout]",
        "-t", f"{dur:.2f}", "-r", str(fps),
        "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
        "-crf", "26", "-maxrate", "700k", "-bufsize", "1400k",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "64k",
        "-movflags", "+faststart", out_mp4
    ]

    escena_25d = ev.Escena25D(room_rgb, room_depth, 1080, 1920, base_zoom=1.03)
    texto_demo = (
        f"ARCHIVO HISTÓRICO DE MURCIA • {epoca['nombre'].upper()} • "
        "SEMANA SANTA DE MURCIA • LOS ESTANTES Y CABOS DE ANDAS EN LA CRÓNICA ANTIGUA..."
    )
    f_badge = ev.cargar_fuente(ev.FONT_MONO, 20)

    print(f"   -> Generando preview animado 5s [{epoca['id']}] (manos={len(anim_manos)})...")
    proc = subprocess.Popen(cmd_ff, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for f_idx in range(total_frames):
            t_sec = f_idx / fps
            t_glob = f_idx / max(1, total_frames - 1)
            frame_src = room_rgb.copy()
            ev.animar_manos_con_21_puntos(frame_src, t_sec, pulsos, anim_manos, {}, epoca)
            ev.animar_escritura_epoca_perspectiva(frame_src, t_sec, pulsos, texto_demo, trabajo_box, quad_pts, screen_mask, epoca, f_idx)
            ev.aplicar_efectos_atmosfera_epoca(frame_src, f_idx, atm_info, trabajo_box)

            escena_25d.img = frame_src
            canvas = escena_25d.frame(t_glob, amp_x=11.0, amp_y=6.0, zoom_extra=0.04)

            pil_b = Image.fromarray(canvas)
            db = ImageDraw.Draw(pil_b)
            db.rectangle([(26, 28), (560, 74)], fill="#1B1412", outline="#E5D8BF", width=2)
            db.text((40, 51), f"PREVIEW • {epoca['id']} • manos={len(anim_manos)}", fill="#F4EFE6", font=f_badge, anchor="lm")
            proc.stdin.write(np.array(pil_b).tobytes())

        proc.stdin.close()
        stderr_out = proc.stderr.read().decode("utf-8", errors="ignore")
        ret = proc.wait()
        if ret != 0:
            print(f"   [Aviso preview FFmpeg {epoca['id']}] {stderr_out[-250:]}")
            return ""
    finally:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()

    try:
        with open(out_mp4, "rb") as fv:
            up_vid = subir_video_a_drive(fv.read(), folder_id_cache, f"preview_estudio_{epoca['id']}.mp4")
        vid_id = up_vid.get("id", "")
        if vid_id:
            actualizar_video_estudio_sheet(epoca["id"], vid_id)
            print(f"   -> Vídeo preview [{epoca['id']}] listo: https://drive.google.com/file/d/{vid_id}/view")
        return vid_id
    except Exception as e_up:
        print(f"   [Aviso subiendo preview {epoca['id']}] {e_up}")
        return ""


def generar_storyboard_huerta(cofradia: str, periodico: str, fecha_doc: str, texto_locucion: str, laminas: list) -> dict:
    resumen = "\n".join(f"- {str(l.get('titulo','')).strip()}: {str(l.get('cuerpo','')).strip()}" for l in laminas[:5])[:2400]

    prompt = (
        f"Eres el Director de Arte Historiador de 'Las Correlativas Murcianas'.\n"
        f"Cofradía/Tema: {cofradia} ({periodico}, {fecha_doc}).\n"
        f"Locución verificada: {texto_locucion}\n"
        f"Hechos reales del documento:\n{resumen}\n\n"
        f"REGLA ESTRICTA DE FIDELIDAD: cíñete EXCLUSIVAMENTE a las iglesias, pasos, escultores y hechos reales que aparecen arriba. "
        f"NO inventes lugares, NO cambies de advocación y ubica SIEMPRE la búsqueda en Murcia (España).\n"
        f"Genera JSON con EXACTAMENTE 3 escenas visuales concretas fieles a los hechos del documento.\n"
        f"Cada objeto en 'dibujos' tendrá:\n"
        f"- 'titulo_breve': titular solemne en español (máx 5 palabras).\n"
        f"- 'query_foto': consulta CORTA (3-6 palabras) en español incluyendo 'Murcia' para buscar una FOTOGRAFÍA REAL de ese lugar, iglesia, escultor o paso de Murcia.\n"
        f"- 'usa_ref_cofrade': boolean (true si muestra el paso/cofradía, false si muestra iglesia/escultor/calle/prensa).\n"
        f"- 'prompt_en': prompt de respaldo en INGLÉS (50 palabras) para grabado sobre papiro #EDE1C8 tinta sepia y granate, sin texto.\n"
        f"DEVUELVE SOLO JSON VÁLIDO: {{\"dibujos\": [...]}}"
    )
    raw = _llamar_ia_guion(prompt, temp=0.05)
    if raw:
        try:
            limpio = raw.replace("```json", "").replace("```", "").strip()
            p, u = limpio.find("{"), limpio.rfind("}")
            if p != -1 and u > p:
                data = json.loads(limpio[p:u + 1])
                if isinstance(data.get("dibujos"), list) and len(data["dibujos"]) >= 2:
                    return data
        except Exception as e:
            print(f"   [Aviso parseando storyboard] {e}")

    return {
        "dibujos": [
            {
                "titulo_breve": f"Crónica en {periodico or 'Murcia'}",
                "query_foto": f"{cofradia} Murcia Semana Santa",
                "usa_ref_cofrade": False,
                "prompt_en": "19th-century Spanish copperplate ink engraving and sepia-maroon wash isolated on aged cream papyrus #EDE1C8, antique cast-iron printing press and historic parchment sheets, no text"
            },
            {
                "titulo_breve": f"{cofradia[:28]}",
                "query_foto": f"Paso {cofradia} Murcia",
                "usa_ref_cofrade": True,
                "prompt_en": f"19th-century Spanish copperplate ink engraving with sepia and deep maroon #6E2625 wash on aged cream papyrus #EDE1C8 background, {cofradia} Murcia procession, no text"
            },
            {
                "titulo_breve": f"Tradición de {fecha_doc or 'Murcia'}",
                "query_foto": "Semana Santa Murcia procesión estantes",
                "usa_ref_cofrade": True,
                "prompt_en": "19th-century Spanish copperplate ink engraving with sepia and deep maroon #6E2625 wash on aged cream papyrus #EDE1C8 background, authentic Murcian estantes short tunics and wooden poles, no text"
            },
        ],
    }


def verificar_rigor_visual_ia(pil_img: Image.Image, contexto: str) -> bool:
    if not GEMINI_KEYS and not GROQ_API_KEY:
        return True
    buf = io.BytesIO()
    pil_img.convert("RGB").resize((512, 512), Image.Resampling.LANCZOS).save(buf, format="JPEG", quality=82)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

    prompt = (
        f"Eres un historiador estricto de la Semana Santa de Murcia capital. Inspecciona este grabado.\n"
        f"Tema EXACTO exigido: {contexto[:250]}.\n"
        f"RECHÁZALO (valido: false) SI DETECTAS:\n"
        f"1) Un paso, edificio o escena que NO corresponde al tema pedido (ni arquitectura colonial hispanoamericana, ni animales ni escenas ajenas).\n"
        f"2) Objetos absurdos, depósitos metálicos o indumentaria andaluza oculta bajo faldones largos.\n"
        f"3) Texto moderno o deformado.\n"
        f"Responde SOLO JSON válido: {{\"valido\": true/false, \"motivo\": \"breve\"}}"
    )
    for k in GEMINI_KEYS[:1]:
        try:
            r = requests.post(
                "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent",
                headers={"x-goog-api-key": k, "Content-Type": "application/json"},
                json={"contents": [{"role": "user", "parts": [{"inlineData": {"mimeType": "image/jpeg", "data": b64}}, {"text": prompt}]}], "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0, "maxOutputTokens": 120}},
                timeout=16,
            )
            if r.status_code == 200:
                res = _parsear_json_vision(r.json()["candidates"][0]["content"]["parts"][0]["text"])
                if res is not None and "valido" in res:
                    return bool(res["valido"])
        except Exception:
            pass
    return True


def encajar_documento_proporcional_en_papiro(doc_pil: Image.Image, box_w: int = 740, box_h: int = 440) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """Encaja el recorte original SIN DEFORMARLO dentro de (box_w x box_h) y devuelve (img_np, rect_marco_documento)."""
    src = doc_pil.convert("RGB")
    ratio = src.width / max(1, src.height)
    pw = box_w
    ph = int(round(pw / ratio))
    if ph > box_h:
        ph = box_h
        pw = max(1, int(round(ph * ratio)))
    ox = (box_w - pw) // 2
    oy = (box_h - ph) // 2

    lienzo = Image.new("RGB", (box_w, box_h), (237, 225, 200))
    lienzo.paste(src.resize((pw, ph), Image.Resampling.LANCZOS), (ox, oy))
    return np.array(lienzo), (ox, oy, ox + pw, oy + ph)


def construir_reel_cronica_huerta(
    tmp_dir: str,
    orig_img: Image.Image | None,
    lamina_imgs: list,
    logo_img,
    escudo_img,
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    texto_locucion: str,
    laminas_texto: list,
    path_mp3: str,
    path_ass: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
    folder_id: str = "",
):
    dur_total = min(54.0, max(dur_audio + 4.5, 38.0))
    fps = 30
    total_frames = int(round(dur_total * fps))

    anio_doc = ev.extraer_anio_documento(fecha_doc, cofradia, laminas_texto)
    epoca = ev.obtener_perfil_epoca(anio_doc)
    print(f"   -> Época histórica detectada: {epoca['nombre']}")

    torre_pil = descargar_torre_catedral_murcia()
    refs = buscar_referencias_reales_murcia(cofradia, texto_locucion)
    sb = generar_storyboard_huerta(cofradia, periodico, fecha_doc, texto_locucion, laminas_texto)

    room_rgb, room_depth, trabajo_box, screen_mask, quad_pts, anim_manos, atm_info = construir_habitacion_realista_con_catedral(
        torre_pil, epoca, tmp_dir, folder_id_cache=folder_id
    )
    escena_room_25d = ev.Escena25D(room_rgb, room_depth, 1080, 1920, base_zoom=1.03)

    papiro_base_rgb, papiro_mask = ev.crear_mascara_papiro_envejecido(860, 810)

    dibujos_data = []
    urls_usadas = set()
    ref_idx = 0
    for idx_d, d_info in enumerate(sb.get("dibujos", [])[:3]):
        p_en = d_info.get("prompt_en", "")
        tit_b = d_info.get("titulo_breve", cofradia)[:34]
        q_foto = d_info.get("query_foto") or f"{tit_b} {cofradia} Murcia"
        usa_ref = bool(d_info.get("usa_ref_cofrade", True))
        im_d = None

        foto_web = buscar_foto_real_web_escena(q_foto, f"{cofradia} - {tit_b}", urls_usadas)
        if foto_web is not None:
            im_d = ev.convertir_a_grabado_pergamino(foto_web, (600, 600))

        if im_d is None and refs:
            ref_actual = refs[ref_idx % len(refs)]
            ref_idx += 1
            if usa_ref:
                im_cand = generar_imagen_img2img_ref(ref_actual, p_en, 600, 600)
                if im_cand is not None and verificar_rigor_visual_ia(im_cand, f"{cofradia} - {tit_b} ({ref_actual['titulo']})"):
                    im_d = ev.convertir_a_grabado_pergamino(im_cand, (600, 600))
            if im_d is None:
                print(f"   -> Grabado directo fiel de catálogo real Murcia: {ref_actual['titulo']}")
                im_d = ev.convertir_a_grabado_pergamino(ref_actual["pil"], (600, 600))

        if im_d is None and p_en:
            im_cand = generar_imagen_ia_gratis(p_en, 600, 600)
            if im_cand is not None and verificar_rigor_visual_ia(im_cand, f"{cofradia} - {tit_b}"):
                im_d = ev.convertir_a_grabado_pergamino(im_cand, (600, 600))

        if im_d is None:
            src_fb = lamina_imgs[min(idx_d, len(lamina_imgs) - 1)] if lamina_imgs else orig_img
            im_d = ev.convertir_a_grabado_pergamino(src_fb, (600, 600)) if src_fb is not None else Image.new("RGB", (600, 600), "#EDE1C8")

        rgb_d, cnt_d = ev.preparar_trazos_dibujo(im_d, 600, 600, base_bg=(237, 225, 200))
        depth_d = ev.estimar_profundidad_25d(rgb_d)
        escena_d_25d = ev.Escena25D(rgb_d, depth_d, 600, 600, base_zoom=1.00)
        dibujos_data.append((tit_b, rgb_d, cnt_d, escena_d_25d))

    doc_src = orig_img if orig_img is not None else (lamina_imgs[-1] if lamina_imgs else Image.new("RGB", (740, 440), "#EDE1C8"))
    doc_np, doc_rect_local = encajar_documento_proporcional_en_papiro(doc_src, 740, 440)
    escena_doc_25d = ev.Escena25D(doc_np, ev.estimar_profundidad_25d(doc_np), 740, 440, base_zoom=1.00)

    logo_rgb, logo_alpha, logo_cnt = ev.preparar_emblema_pergamino(logo_img, 180)
    escudo_rgb, escudo_alpha, escudo_cnt = ev.preparar_emblema_pergamino(escudo_img, 180)
    print(f"   -> Emblemas listos: escudo_trazos={len(escudo_cnt)} | logo_trazos={len(logo_cnt)}")

    path_keys = os.path.join(tmp_dir, "escritura.wav")
    pulsos = ev.generar_sonido_escritura_epoca(path_keys, dur_total, epoca["sonido"])

    ass_esc = path_ass.replace("\\", "/").replace(":", "\\:")
    inputs_ff = ["-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24", "-s", "1080x1920", "-r", str(fps), "-i", "-"]
    inputs_ff.extend(["-i", path_mp3, "-i", path_keys])
    if audio_marcha:
        inputs_ff.extend(["-ss", str(marcha_start), "-i", audio_marcha])

    fade_st = max(0.5, dur_total - 2.2)
    if audio_marcha:
        af = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=1.30[voz];"
            f"[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=0.12[keys];"
            f"[3:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,dynaudnorm=f=150:g=15,"
            f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_st:.2f}:d=2.2,volume=0.18[mar];"
            f"[voz][keys][mar]amix=inputs=3:duration=longest:dropout_transition=0,volume=2.0[aout]"
        )
    else:
        af = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"adelay=250|250,apad,atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=1.25[voz];"
            f"[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},asetpts=PTS-STARTPTS,volume=0.12[keys];"
            f"[voz][keys]amix=inputs=2:duration=longest:dropout_transition=0,volume=1.8[aout]"
        )

    cmd_ff = [
        "ffmpeg", "-y", *inputs_ff,
        "-filter_complex", f"[0:v]ass='{ass_esc}'[vout];{af}",
        "-map", "[vout]", "-map", "[aout]",
        "-t", f"{dur_total:.2f}", "-r", str(fps), "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
        "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
        "-crf", "26", "-maxrate", "460k", "-bufsize", "920k",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "64k",
        "-movflags", "+faststart", out_mp4
    ]

    f_type = ev.cargar_fuente(ev.FONT_MONO, 24)
    f_hook = ev.cargar_fuente(ev.FONT_SERIF_BOLD, 34)
    f_pie = ev.cargar_fuente(ev.FONT_SERIF_ITALIC, 20)

    f_hook_end = int(4.2 * fps)
    f_doc_start = max(f_hook_end + 120, total_frames - int(9.5 * fps))
    n_dib = max(1, len(dibujos_data))
    frames_por_dib = max(60, (f_doc_start - f_hook_end) // n_dib)
    frames_respiro = int(0.65 * fps)

    def _componer_papiro(canvas_dst: np.ndarray, papiro_contenido: np.ndarray, x: int = 110, y: int = 105):
        h_p, w_p = papiro_contenido.shape[:2]
        sx1, sy1 = min(1080, x + 12), min(1920, y + 16)
        sx2, sy2 = min(1080, x + w_p + 18), min(1920, y + h_p + 20)
        canvas_dst[sy1:sy2, sx1:sx2] = cv2.convertScaleAbs(canvas_dst[sy1:sy2, sx1:sx2], alpha=0.42, beta=0)
        roi = canvas_dst[y:y + h_p, x:x + w_p].astype(np.float32)
        blended = roi * (1.0 - papiro_mask) + papiro_contenido.astype(np.float32) * papiro_mask
        canvas_dst[y:y + h_p, x:x + w_p] = np.clip(blended, 0, 255).astype(np.uint8)

    texto_maquina = (f"{cofradia} • {periodico} ({fecha_doc}) • " + texto_locucion).upper()
    print(f"   -> Renderizando {total_frames} frames ({dur_total:.1f}s): {epoca['nombre']} (escena final={((total_frames - f_doc_start) / fps):.1f}s)...")
    proc = subprocess.Popen(cmd_ff, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for f_idx in range(total_frames):
            t_sec = f_idx / fps
            t_glob = f_idx / max(1, total_frames - 1)

            frame_src = room_rgb.copy()
            ev.animar_manos_con_21_puntos(frame_src, t_sec, pulsos, anim_manos, {}, epoca)
            ev.animar_escritura_epoca_perspectiva(frame_src, t_sec, pulsos, texto_maquina, trabajo_box, quad_pts, screen_mask, epoca, f_idx)
            ev.aplicar_efectos_atmosfera_epoca(frame_src, f_idx, atm_info, trabajo_box)

            escena_room_25d.img = frame_src
            canvas = escena_room_25d.frame(t_glob, amp_x=12.0, amp_y=6.0, zoom_extra=0.04)
            luz_var = 0.97 + 0.03 * math.sin(f_idx * 0.22)
            canvas = cv2.convertScaleAbs(canvas, alpha=luz_var, beta=0)

            if f_idx < f_hook_end:
                p_loc = f_idx / max(1, f_hook_end)
                pil_c = Image.fromarray(canvas)
                dc = ImageDraw.Draw(pil_c)
                dc.rectangle([(80, 745), (1000, 910)], fill="#EDE1C8", outline="#6E2625", width=4)
                l1 = cofradia[:32].upper()
                l2 = f"{periodico} • {fecha_doc or 'ARCHIVO HISTÓRICO'}".strip(" •")
                c1 = max(1,
