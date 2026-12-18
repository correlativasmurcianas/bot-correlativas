import cv2
import numpy as np
import herramientas_lab as hl

MODO_ID = "CONTRAST_TEXT_FIX"
MODO_META = {
    "nombre_ui": "🎬 Contraste y Texto",
    "descripcion": "Mejora contraste y legibilidad de textos en cada frame.",
    "resumen_cambio": "Aplica CLAHE, ajuste gamma y resalta subtítulos con borde blanco."
}

def construir(clip, fps=30, **kwargs):
    # Obtener frames del clip
    frames = hl.obtener_frames(clip)
    processed_frames = []
    for frame in frames:
        img = frame
        # Aplicar CLAHE
        lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8,8))
        cl = clahe.apply(l)
        limg = cv2.merge((cl,a,b))
        img_clahe = cv2.cvtColor(limg, cv2.COLOR_LAB2BGR)
        # Ajuste gamma
        gray = cv2.cvtColor(img_clahe, cv2.COLOR_BGR2GRAY)
        mean_lum = np.mean(gray)
        gamma = 1.0
        if mean_lum < 80:
            gamma = 0.8
        elif mean_lum > 180:
            gamma = 1.2
        img_gamma = np.power(img_clahe / 255.0, gamma) * 255
        img_gamma = img_gamma.astype(np.uint8)
        # Resaltar textos
        boxes = hl.localizar_cajas_palabras_ocr(img_gamma)
        for box in boxes:
            x, y, w, h = box
            cv2.rectangle(img_gamma, (x,y), (x+w, y+h), (255,255,255), 2)
        processed_frames.append(img_gamma)
    # Renderizar clip
    return hl.renderizar_con_remotion_lab(processed_frames, fps)
