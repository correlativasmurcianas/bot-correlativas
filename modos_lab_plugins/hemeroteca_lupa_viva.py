from __future__ import annotations

import os
import re

import cv2
import numpy as np
from PIL import Image

import herramientas_lab as hl

MODO_ID = "HEMEROTECA_LUPA_VIVA"
MODO_META = {
    "nombre": "🔍 Crónica 3D Split-Screen",
    "descripcion": "Ventana superior viva 2.5D (o vídeo de archivo estabilizado con recuperación de luces) + tablero documental inferior recorriendo todas las escenas.",
    "estilo": "cronica_3d",
    "prioridad": 20,
}


def _crear_lut_recuperacion_highlights() -> np.ndarray:
    lut = np.arange(256, dtype=np.uint8)
    for i in range(191, 256):
        lut[i] = int(190 + (i - 190) * 0.55)
    return lut


def _estabilizar_y_enfocar_video(video_in: str, video_out: str, ventana_suavizado: int = 10) -> bool:
    cap = cv2.VideoCapture(video_in)
    if not cap.isOpened():
        return False
    out = None
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if w <= 0 or h <= 0 or total_frames < 5:
            return False

        ret, prev_frame = cap.read()
        if not ret or prev_frame is None:
            return False
        prev_gray = cv2.cvtColor(prev_frame, cv2.COLOR_BGR2GRAY)
        transforms: list[list[float]] = []

        for _ in range(total_frames - 1):
            ret, curr_frame = cap.read()
            if not ret or curr_frame is None:
                break
            curr_gray = cv2.cvtColor(curr_frame, cv2.COLOR_BGR2GRAY)
            prev_pts = cv2.goodFeaturesToTrack(
                prev_gray, maxCorners=180, qualityLevel=0.01, minDistance=28, blockSize=3
            )
            m = None
            if prev_pts is not None and len(prev_pts) >= 4:
                curr_pts, status, _ = cv2.calcOpticalFlowPyrLK(prev_gray, curr_gray, prev_pts, None)
                if curr_pts is not None and status is not None:
                    valid_prev = prev_pts[status == 1]
                    valid_curr = curr_pts[status == 1]
                    if len(valid_prev) >= 4:
                        m, _ = cv2.estimateAffinePartial2D(valid_prev, valid_curr)
            if m is not None:
                transforms.append([float(m[0, 2]), float(m[1, 2]), float(np.arctan2(m[1, 0], m[0, 0]))])
            else:
                transforms.append([0.0, 0.0, 0.0])
            prev_gray = curr_gray

        if not transforms:
            return False

        arr_t = np.array(transforms, dtype=np.float32)
        trayectoria = np.cumsum(arr_t, axis=0)
        trayectoria_suave = np.copy(trayectoria)
        mitad = max(1, ventana_suavizado // 2)
        for i in range(len(trayectoria)):
            ini = max(0, i - mitad)
            fin = min(len(trayectoria), i + mitad + 1)
            trayectoria_suave[i] = np.mean(trayectoria[ini:fin], axis=0)
        transforms_suaves = arr_t + (trayectoria_suave - trayectoria)

        lut = _crear_lut_recuperacion_highlights()
        kernel_sharpen = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], dtype=np.float32)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        out = cv2.VideoWriter(video_out, fourcc, fps, (w, h))
        if not out.isOpened():
            return False

        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        idx = 0
        while True:
            ret, frame = cap.read()
            if not ret or frame is None:
                break
            if 0 < idx <= len(transforms_suaves):
                dx, dy, da = transforms_suaves[idx - 1]
                cos_a, sin_a = float(np.cos(da)), float(np.sin(da))
                m_est = np.array([[cos_a, -sin_a, float(dx)], [sin_a, cos_a, float(dy)]], dtype=np.float32)
                frame = cv2.warpAffine(frame, m_est, (w, h), borderMode=cv2.BORDER_REFLECT)
            frame = cv2.LUT(frame, lut)
            frame = cv2.filter2D(frame, -1, kernel_sharpen)
            out.write(frame)
            idx += 1
        return idx >= 5 and os.path.exists(video_out) and os.path.getsize(video_out) > 10_000
    except Exception:
        return False
    finally:
        cap.release()
        if out is not None:
            out.release()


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
        m = re.search(r"[«\"]([^»\"]{12,120})[»\"]", str((lt or {}).get("cuerpo") or ""))
        if m:
            citas.append(m.group(1))

    path_video_estabilizado = None
    if video_archivo_in and os.path.isfile(video_archivo_in):
        video_out_temp = os.path.join(tmp_dir, "archivo_estabilizado.mp4")
        if _estabilizar_y_enfocar_video(video_archivo_in, video_out_temp, ventana_suavizado=10):
            path_video_estabilizado = video_out_temp

    dur_efectiva = max(float(dur_audio or 0.0), 12.0)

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
        dur_audio=dur_efectiva,
        audio_marcha=audio_marcha,
        marcha_start=marcha_start,
        out_mp4=out_mp4,
        citas_resaltar=citas,
        video_archivo=path_video_estabilizado,
    )


construir_hemeroteca_lupa_viva = construir