import os
import re
import cv2
import numpy as np
from PIL import Image

import herramientas_lab as hl

MODO_ID = "HEMEROTECA_LUPA_VIVA"
MODO_META = {
    "nombre": "🔍 Hemeroteca Lupa Viva (Lab)",
    "descripcion": "Toma de archivo estabilizada con OpenCV (suavizado 10 frames), recuperación de highlights por LUT, enfoque nítido y renderizado dual en Remotion cronica_3d.",
}


def _crear_lut_recuperacion_highlights():
    lut = np.arange(256, dtype=np.uint8)
    for i in range(256):
        if i > 190:
            lut[i] = int(190 + (i - 190) * 0.55)
    return lut


def _estabilizar_y_enfocar_video(video_in: str, video_out: str, ventana_suavizado: int = 10):
    cap = cv2.VideoCapture(video_in)
    if not cap.isOpened():
        return False

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

    if total_frames < 2:
        cap.release()
        return False

    lut = _crear_lut_recuperacion_highlights()
    kernel_sharpen = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], dtype=np.float32)

    ret, prev_frame = cap.read()
    if not ret:
        cap.release()
        return False

    prev_gray = cv2.cvtColor(prev_frame, cv2.COLOR_BGR2GRAY)
    transforms = []

    for _ in range(total_frames - 1):
        ret, curr_frame = cap.read()
        if not ret:
            break
        curr_gray = cv2.cvtColor(curr_frame, cv2.COLOR_BGR2GRAY)
        prev_pts = cv2.goodFeaturesToTrack(prev_gray, maxCorners=200, qualityLevel=0.01, minDistance=30, blockSize=3)

        if prev_pts is not None and len(prev_pts) > 0:
            curr_pts, status, _ = cv2.calcOpticalFlowPyrLK(prev_gray, curr_gray, prev_pts, None)
            valid_prev = prev_pts[status == 1]
            valid_curr = curr_pts[status == 1]
            if len(valid_prev) >= 4:
                m, _ = cv2.estimateAffinePartial2D(valid_prev, valid_curr)
            else:
                m = None
        else:
            m = None

        if m is not None:
            dx = m[0, 2]
            dy = m[1, 2]
            da = np.arctan2(m[1, 0], m[0, 0])
        else:
            dx, dy, da = 0.0, 0.0, 0.0

        transforms.append([dx, dy, da])
        prev_gray = curr_gray

    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
    trayectoria = np.cumsum(transforms, axis=0)

    trayectoria_suave = np.copy(trayectoria)
    for i in range(len(trayectoria)):
        inicio = max(0, i - ventana_suavizado // 2)
        fin = min(len(trayectoria), i + ventana_suavizado // 2 + 1)
        trayectoria_suave[i] = np.mean(trayectoria[inicio:fin], axis=0)

    diferencia = trayectoria_suave - trayectoria
    transforms_suaves = transforms + diferencia

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    out = cv2.VideoWriter(video_out, fourcc, fps, (w, h))

    idx = 0
    while True:
        ret, frame = cap.read()
        if not ret:
            break

        if idx > 0 and idx - 1 < len(transforms_suaves):
            dx, dy, da = transforms_suaves[idx - 1]
            m_est = np.zeros((2, 3), dtype=np.float32)
            m_est[0, 0] = np.cos(da)
            m_est[0, 1] = -np.sin(da)
            m_est[1, 0] = np.sin(da)
            m_est[1, 1] = np.cos(da)
            m_est[0, 2] = dx
            m_est[1, 2] = dy
            frame = cv2.warpAffine(frame, m_est, (w, h), borderMode=cv2.BORDER_REFLECT)

        frame = cv2.LUT(frame, lut)
        frame = cv2.filter2D(frame, -1, kernel_sharpen)

        out.write(frame)
        idx += 1

    cap.release()
    out.release()
    return True


def construir(
    tmp_dir: str,
    orig_img: Image.Image | None,
    lamina_imgs: list,
    logo_img: Image.Image | None,
    escudo_img: Image.Image | None,
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    texto_locucion: str,
    laminas_texto: list,
    path_mp3: str,
    path_srt: str,
    path_ass: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
    video_archivo_in: str | None = None,
    **kwargs,
):
    citas = []
    for lt in (laminas_texto or []):
        m = re.search(r"«([^»]{12,110})»", str((lt or {}).get("cuerpo") or ""))
        if m:
            citas.append(m.group(1))

    path_video_estabilizado = None
    if video_archivo_in and os.path.isfile(video_archivo_in):
        video_out_temp = os.path.join(tmp_dir, "archivo_estabilizado.mp4")
        if _estabilizar_y_enfocar_video(video_archivo_in, video_out_temp, ventana_suavizado=10):
            path_video_estabilizado = video_out_temp

    return hl.renderizar_con_remotion_lab(
        tmp_dir=tmp_dir,
        estilo="cronica_3d",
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
        dur_audio=dur_audio,
        audio_marcha=audio_marcha,
        marcha_start=marcha_start,
        out_mp4=out_mp4,
        citas_resaltar=citas,
        video_archivo=path_video_estabilizado,
    )


construir_hemeroteca_lupa_viva = construir
