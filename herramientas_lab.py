import json
import math
import os
import re
import shutil
import subprocess
import unicodedata
import wave

import cv2
import numpy as np
from PIL import Image

import estudio_vivo as ev

try:
    import pytesseract
except Exception:
    pytesseract = None


def _norm_ocr(txt: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", str(txt or ""))
        if unicodedata.category(c) != "Mn"
    ).lower().strip()


def detector_zonas_texto_y_titular(img_rgb: np.ndarray) -> dict:
    """Detecta el titular superior y bloques de texto impreso en un documento histórico."""
    h, w = img_rgb.shape[:2]
    try:
        gray = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2GRAY)
        inv = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 12
        )
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(12, w // 42), max(4, h // 160)))
        dil = cv2.dilate(inv, kernel, iterations=2)
        cnts, _ = cv2.findContours(dil, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        cajas = []
        area_min = (w * h) * 0.0025
        for c in cnts:
            x, y, bw, bh = cv2.boundingRect(c)
            if bw * bh < area_min or bw < w * 0.14 or bh < 14:
                continue
            if y < int(h * 0.03) or y > int(h * 0.94):
                continue
            roi = gray[y:y + bh, x:x + bw]
            tinta = float(np.mean(roi < 140))
            if 0.03 < tinta < 0.65:
                cajas.append((y, x, y + bh, x + bw, bw * bh))

        cajas.sort(key=lambda b: (b[0], -b[4]))
        titular = cajas[0][:4] if cajas else (int(h * 0.08), int(w * 0.10), int(h * 0.22), int(w * 0.90))
        cuerpo = [b[:4] for b in sorted(cajas[1:], key=lambda z: -z[4])[:3]]
        if not cuerpo:
            cuerpo = [
                (int(h * 0.25), int(w * 0.12), int(h * 0.42), int(w * 0.88)),
                (int(h * 0.45), int(w * 0.12), int(h * 0.62), int(w * 0.88)),
                (int(h * 0.65), int(w * 0.12), int(h * 0.82), int(w * 0.88)),
            ]
        return {"titular": titular, "parrafos": sorted(cuerpo, key=lambda b: b[0])}
    except Exception:
        return {
            "titular": (int(h * 0.08), int(w * 0.10), int(h * 0.22), int(w * 0.90)),
            "parrafos": [
                (int(h * 0.25), int(w * 0.12), int(h * 0.42), int(w * 0.88)),
                (int(h * 0.45), int(w * 0.12), int(h * 0.62), int(w * 0.88)),
                (int(h * 0.65), int(w * 0.12), int(h * 0.82), int(w * 0.88)),
            ],
        }


def localizar_cajas_palabras_ocr(img_pil: Image.Image, citas_objetivo: list[str] | None = None) -> list[dict]:
    """
    Localiza coordenadas exactas (escala 0..1000) de las palabras de las citas en el documento
    mediante Tesseract OCR, con respaldo OpenCV por bloques reales de texto.
    """
    rgb = np.array(img_pil.convert("RGB"))
    h, w = rgb.shape[:2]
    tokens_obj = set()
    for c in (citas_objetivo or []):
        for tok in re.findall(r"[a-z0-9]{4,}", _norm_ocr(c)):
            tokens_obj.add(tok)

    if pytesseract is not None and shutil.which("tesseract"):
        try:
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            lang = "spa"
            try:
                langs = pytesseract.get_languages(config="")
                if "spa" not in langs:
                    lang = "eng"
            except Exception:
                lang = "eng"
            data = pytesseract.image_to_data(gray, lang=lang, output_type=pytesseract.Output.DICT)
            lineas_hits = {}
            n_items = len(data.get("text") or [])
            for i in range(n_items):
                txt = str(data["text"][i] or "").strip()
                if len(txt) < 3:
                    continue
                conf = int(float(data["conf"][i])) if str(data["conf"][i]).lstrip("-").isdigit() else 0
                if conf < 25:
                    continue
                norm_t = re.sub(r"[^a-z0-9]", "", _norm_ocr(txt))
                es_hit = bool(tokens_obj and any(tok in norm_t or norm_t in tok for tok in tokens_obj if len(norm_t) >= 4))
                if not es_hit and tokens_obj:
                    continue
                key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
                x, y, bw, bh = int(data["left"][i]), int(data["top"][i]), int(data["width"][i]), int(data["height"][i])
                ent = lineas_hits.setdefault(key, {"xmin": x, "ymin": y, "xmax": x + bw, "ymax": y + bh, "palabras": [], "hits": 0})
                ent["xmin"] = min(ent["xmin"], x)
                ent["ymin"] = min(ent["ymin"], y)
                ent["xmax"] = max(ent["xmax"], x + bw)
                ent["ymax"] = max(ent["ymax"], y + bh)
                ent["palabras"].append(txt)
                if es_hit:
                    ent["hits"] += 1

            cands = [v for v in lineas_hits.values() if (v["xmax"] - v["xmin"]) > 28 and (v["ymax"] - v["ymin"]) > 10]
            cands.sort(key=lambda v: (-v["hits"], v["ymin"]))
            if cands:
                return [
                    {
                        "ymin": max(0, min(1000, int((c["ymin"] / h) * 1000))),
                        "xmin": max(0, min(1000, int((c["xmin"] / w) * 1000))),
                        "ymax": max(0, min(1000, int((c["ymax"] / h) * 1000))),
                        "xmax": max(0, min(1000, int((c["xmax"] / w) * 1000))),
                        "texto": " ".join(c["palabras"])[:80],
                    }
                    for c in cands[:4]
                ]
        except Exception:
            pass

    zonas = detector_zonas_texto_y_titular(rgb)
    out = []
    for b in ([zonas["titular"]] + zonas["parrafos"])[:4]:
        y1, x1, y2, x2 = b
        out.append({
            "ymin": max(0, min(1000, int((y1 / max(1, h)) * 1000))),
            "xmin": max(0, min(1000, int((x1 / max(1, w)) * 1000))),
            "ymax": max(0, min(1000, int((min(y2, y1 + max(24, h // 18)) / max(1, h)) * 1000))),
            "xmax": max(0, min(1000, int((x2 / max(1, w)) * 1000))),
            "texto": "",
        })
    return out


def rack_focus_25d(img_rgb: np.ndarray, depth_map: np.ndarray, foco_profundidad: float = 0.75, blur_max: int = 19) -> np.ndarray:
    k = max(3, blur_max | 1)
    blurred = cv2.GaussianBlur(img_rgb, (k, k), 0)
    dist = np.abs(depth_map.astype(np.float32) - float(np.clip(foco_profundidad, 0.0, 1.0)))
    alpha_blur = np.clip((dist - 0.12) * 2.2, 0.0, 1.0)[:, :, None]
    out = img_rgb.astype(np.float32) * (1.0 - alpha_blur) + blurred.astype(np.float32) * alpha_blur
    return np.clip(out, 0, 255).astype(np.uint8)


def leer_bloques_srt(path_srt: str) -> list[dict]:
    bloques = []
    if not path_srt or not os.path.exists(path_srt):
        return bloques
    with open(path_srt, "r", encoding="utf-8") as f_srt:
        raw_srt = f_srt.read().strip()
    for blk in re.split(r"\n\s*\n", raw_srt):
        ls = [l.strip() for l in blk.splitlines() if l.strip()]
        if len(ls) < 3:
            continue
        m = re.match(r"(\d+):(\d+):(\d+),(\d+)\s*-->\s*(\d+):(\d+):(\d+),(\d+)", ls[1])
        if m:
            h1, m1, s1, ms1, h2, m2, s2, ms2 = [int(x) for x in m.groups()]
            bloques.append({
                "start": round(h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0, 3),
                "end": round(h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0, 3),
                "text": " ".join(ls[2:]),
            })
    return bloques


def generar_sfx_cinematograficos_wav(path_wav: str, dur_total: float, marcas_whoosh: list[float] | None = None, golpe_inicio: bool = True):
    sr = 44100
    n_samples = max(sr, int(round(dur_total * sr)))
    buf = np.zeros(n_samples, dtype=np.float32)
    rng = np.random.default_rng(1946)

    if golpe_inicio:
        dur_b = int(0.45 * sr)
        ts = np.arange(min(n_samples, dur_b), dtype=np.float32) / sr
        freq = 92.0 * np.exp(-ts * 4.5) + 36.0
        boom = np.sin(2.0 * math.pi * np.cumsum(freq) / sr) * np.exp(-ts * 6.5) * 0.55
        buf[:len(boom)] += boom

    for t_w in (marcas_whoosh or []):
        i0 = int(max(0.0, float(t_w) - 0.15) * sr)
        dur_w = int(0.36 * sr)
        i1 = min(n_samples, i0 + dur_w)
        if i1 > i0 + 100:
            L = i1 - i0
            env = np.sin(np.linspace(0.0, math.pi, L, dtype=np.float32)) ** 2
            noise = rng.normal(0.0, 1.0, L).astype(np.float32)
            suave = np.convolve(noise, np.ones(18, dtype=np.float32) / 18.0, mode="same")
            buf[i0:i1] += suave * env * 0.28

    os.makedirs(os.path.dirname(path_wav) or ".", exist_ok=True)
    peak = float(np.max(np.abs(buf))) or 1.0
    pcm = np.clip((buf / max(1.0, peak)) * 24000.0, -32767, 32767).astype(np.int16)
    with wave.open(path_wav, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def construir_filtro_audio_sidechain_broadcast(
    idx_voz: int,
    idx_marcha: int | None,
    idx_sfx: int | None,
    dur_total: float,
) -> str:
    """Mezcla profesional con sidechain compression (la música baja sola al hablar) + loudnorm -14 LUFS."""
    cadenas = [
        f"[{idx_voz}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
        f"adelay=200|200,apad,atrim=0:{dur_total:.2f},volume=1.35,asplit=2[voz_mix][voz_sc]"
    ]
    entradas = ["[voz_mix]"]

    if idx_marcha is not None:
        fade_out = max(0.5, dur_total - 1.8)
        cadenas.append(
            f"[{idx_marcha}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{dur_total:.2f},afade=t=in:st=0:d=0.6,afade=t=out:st={fade_out:.2f}:d=1.8,volume=0.30[mar_raw];"
            f"[mar_raw][voz_sc]sidechaincompress=threshold=0.03:ratio=4:attack=25:release=350[mar_duck]"
        )
        entradas.append("[mar_duck]")

    if idx_sfx is not None:
        cadenas.append(
            f"[{idx_sfx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"apad,atrim=0:{dur_total:.2f},volume=0.20[sfx]"
        )
        entradas.append("[sfx]")

    mix_in = "".join(entradas)
    if len(entradas) == 1:
        cadenas.append(f"{mix_in}loudnorm=I=-14:TP=-1.5:LRA=9[aout]")
    else:
        cadenas.append(f"{mix_in}amix=inputs={len(entradas)}:duration=longest:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=9[aout]")
    return ";".join(cadenas)


def renderizar_con_remotion_lab(
    tmp_dir: str,
    estilo: str,
    orig_img: Image.Image | None,
    lamina_imgs: list,
    logo_img: Image.Image | None,
    escudo_img: Image.Image | None,
    cofradia: str,
    periodico: str,
    fecha_doc: str,
    laminas_texto: list,
    path_mp3: str,
    path_srt: str,
    dur_audio: float,
    audio_marcha: str,
    marcha_start: int,
    out_mp4: str,
    citas_resaltar: list[str] | None = None,
):
    """Renderiza el vídeo en Remotion (LabEditorial: 3D + Rough.js + OCR real) y mezcla audio sidechain."""
    remotion_dir = os.path.abspath("remotion_tv")
    if not os.path.isfile(os.path.join(remotion_dir, "package.json")):
        raise RuntimeError("Falta remotion_tv/package.json en el repositorio.")

    dur_total = min(88.0, max(dur_audio + 2.2, 18.0))
    total_frames = int(math.ceil(dur_total * 30))
    job_dir = os.path.join(remotion_dir, "public", "job_lab")
    if os.path.exists(job_dir):
        shutil.rmtree(job_dir, ignore_errors=True)
    os.makedirs(job_dir, exist_ok=True)

    try:
        doc_base = orig_img or (lamina_imgs[-1] if lamina_imgs else None)
        orig_src = ""
        cajas_ocr = []
        if doc_base is not None:
            doc_base.convert("RGB").save(os.path.join(job_dir, "orig.jpg"), quality=92)
            orig_src = "job_lab/orig.jpg"
            citas_auto = list(citas_resaltar or [])
            for lt in (laminas_texto or []):
                m = re.search(r"«([^»]{12,120})»", str((lt or {}).get("cuerpo") or ""))
                if m:
                    citas_auto.append(m.group(1))
            cajas_ocr = localizar_cajas_palabras_ocr(doc_base, citas_auto)

        logo_src = ""
        if logo_img is not None:
            logo_img.save(os.path.join(job_dir, "logo.png"))
            logo_src = "job_lab/logo.png"

        escudo_src = ""
        if escudo_img is not None:
            escudo_img.save(os.path.join(job_dir, "escudo.png"))
            escudo_src = "job_lab/escudo.png"

        escenas = []
        fuentes_lam = lamina_imgs[:-1] if len(lamina_imgs) > 1 else lamina_imgs
        for idx, im in enumerate((fuentes_lam or [])[:4]):
            fn = f"esc_{idx}.jpg"
            im.convert("RGB").save(os.path.join(job_dir, fn), quality=92)
            lt = laminas_texto[idx] if (idx < len(laminas_texto) and isinstance(laminas_texto[idx], dict)) else {}
            mc = re.search(r"«([^»]{12,130})»", str(lt.get("cuerpo") or ""))
            escenas.append({
                "imgSrc": f"job_lab/{fn}",
                "titulo": str(lt.get("titulo") or cofradia).strip()[:72],
                "cita": f"«{mc.group(1)}»" if mc else "",
            })

        titular = str((laminas_texto[0] if laminas_texto else {}).get("titulo") or cofradia).strip()[:72]
        anio = ev.extraer_anio_documento(fecha_doc, cofradia, laminas_texto)
        props = {
            "durationInFrames": total_frames,
            "estilo": estilo or "prensa_macro",
            "cofradia": cofradia,
            "periodico": periodico,
            "fechaDoc": fecha_doc,
            "anio": anio,
            "titular": titular,
            "logoSrc": logo_src,
            "escudoSrc": escudo_src,
            "origSrc": orig_src,
            "cajasResaltado": cajas_ocr,
            "escenas": escenas,
            "subtitulos": leer_bloques_srt(path_srt),
        }
        props_path = os.path.join(remotion_dir, "props_lab.json")
        with open(props_path, "w", encoding="utf-8") as fp:
            json.dump(props, fp, ensure_ascii=False)

        raw_mp4 = os.path.join(tmp_dir, "remotion_lab_raw.mp4")
        subprocess.run(
            ["npx", "remotion", "render", "src/index.ts", "LabEditorial", raw_mp4, "--props=./props_lab.json"],
            cwd=remotion_dir,
            check=True,
        )

        path_sfx = os.path.join(tmp_dir, "sfx_lab.wav")
        marcas_w = [round(dur_total * 0.44, 2)] if escenas else []
        generar_sfx_cinematograficos_wav(path_sfx, dur_total, marcas_whoosh=marcas_w, golpe_inicio=True)

        inputs = ["-i", raw_mp4, "-i", path_mp3]
        idx_m = None
        if audio_marcha:
            idx_m = 2
            inputs.extend(["-ss", str(marcha_start), "-i", audio_marcha])
        idx_s = len(inputs) // 2
        inputs.extend(["-i", path_sfx])

        af = construir_filtro_audio_sidechain_broadcast(1, idx_m, idx_s, dur_total)
        subprocess.run(
            [
                "ffmpeg", "-y", *inputs,
                "-filter_complex", af,
                "-map", "0:v", "-map", "[aout]",
                "-t", f"{dur_total:.2f}", "-r", "30",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "96k",
                "-movflags", "+faststart", out_mp4,
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)
        p_json = os.path.join(remotion_dir, "props_lab.json")
        if os.path.exists(p_json):
            os.remove(p_json)