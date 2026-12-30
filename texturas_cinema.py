"""Generador automático de texturas cinematográficas reales (0 € / sin descargas rotas).

Crea en `remotion_tv/public/tex/` (solo si faltan):
- `paper_parchment.jpg`: papel verjurado antiguo (fibra multi-escala + líneas de corondel).
- `grain_0.png` .. `grain_3.png`: 4 láminas de grano orgánico 35 mm centrado en #808080
  para `mixBlendMode: overlay / soft-light`.
- `light_leak_warm.png`: fuga de luz ámbar orgánica RGBA para `mixBlendMode: screen`.
- `vignette_cinema.png`: viñeta óptica suave RGBA.

Compatible con Python 3.12+, Astral ty 1.0 (cero Any / cero # type: ignore) y ruff limpio.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

TEXTURAS_REQUERIDAS: tuple[str, ...] = (
    "paper_parchment.jpg",
    "grain_0.png",
    "grain_1.png",
    "grain_2.png",
    "grain_3.png",
    "light_leak_warm.png",
    "vignette_cinema.png",
)


def _ruido_multiescala(
    h: int,
    w: int,
    *,
    seed: int,
    octavas: tuple[tuple[int, float], ...],
) -> np.ndarray:
    rng = np.random.default_rng(seed)
    acum = np.zeros((h, w), dtype=np.float32)
    peso_tot = 0.0
    for div, peso in octavas:
        gh = max(4, h // max(1, div))
        gw = max(4, w // max(1, div))
        capa = rng.normal(0.0, 1.0, (gh, gw)).astype(np.float32)
        up = cv2.resize(capa, (w, h), interpolation=cv2.INTER_CUBIC)
        acum += up * float(peso)
        peso_tot += float(peso)
    if peso_tot > 0.0:
        acum /= peso_tot
    return acum


def _generar_papel_verjurado(dest_jpg: Path) -> None:
    w, h = 1080, 1920
    # Fibra orgánica en 4 escalas (manchas suaves + pasta de trapo + grano fino)
    nube = _ruido_multiescala(
        h,
        w,
        seed=1593,
        octavas=((120, 0.45), (42, 0.30), (14, 0.16), (3, 0.09)),
    )
    # Líneas horizontales finas de papel verjurado histórico + corondeles verticales sutiles
    ys = np.arange(h, dtype=np.float32)[:, None]
    xs = np.arange(w, dtype=np.float32)[None, :]
    verj = np.sin(ys * 0.92) * 0.016 + np.sin(xs * 0.075) * 0.012

    # Viñeta cálida en bordes del pliego
    nx = (xs / max(1, w - 1)) * 2.0 - 1.0
    ny = (ys / max(1, h - 1)) * 2.0 - 1.0
    rad = np.clip((nx * nx * 0.48 + ny * ny * 0.48), 0.0, 1.2)

    base_r = 240.0 + nube * 11.0 + verj * 180.0 - rad * 18.0
    base_g = 229.0 + nube * 10.5 + verj * 170.0 - rad * 22.0
    base_b = 205.0 + nube * 11.5 + verj * 155.0 - rad * 28.0

    rgb = np.stack(
        [
            np.clip(base_r, 175.0, 250.0),
            np.clip(base_g, 160.0, 242.0),
            np.clip(base_b, 135.0, 224.0),
        ],
        axis=2,
    ).astype(np.uint8)
    dest_jpg.parent.mkdir(parents=True, exist_ok=True)
    with Image.fromarray(rgb, mode="RGB") as im:
        im.save(dest_jpg, format="JPEG", quality=88, optimize=True)


def _generar_grano_35mm(dest_png: Path, seed: int) -> None:
    w, h = 540, 960
    rng = np.random.default_rng(seed)
    # Grano orgánico de emulsión: mezcla de grano fino + cúmulos medios suavizados
    fino = rng.normal(0.0, 13.0, (h, w)).astype(np.float32)
    medio_raw = rng.normal(0.0, 10.0, (h // 2, w // 2)).astype(np.float32)
    medio = cv2.resize(medio_raw, (w, h), interpolation=cv2.INTER_LINEAR)
    combinado = cv2.GaussianBlur(fino * 0.65 + medio * 0.35, (3, 3), 0.6)

    # Centrado en gris neutro 128 para blend `overlay` / `soft-light` sin oscurecer
    ch_r = np.clip(129.0 + combinado * 1.04, 72.0, 186.0)
    ch_g = np.clip(128.0 + combinado * 1.00, 72.0, 184.0)
    ch_b = np.clip(126.0 + combinado * 0.96, 70.0, 182.0)
    rgb = np.stack([ch_r, ch_g, ch_b], axis=2).astype(np.uint8)
    dest_png.parent.mkdir(parents=True, exist_ok=True)
    with Image.fromarray(rgb, mode="RGB") as im:
        im.save(dest_png, format="PNG", optimize=True)


def _generar_light_leak_calido(dest_png: Path) -> None:
    w, h = 540, 960
    ys = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    xs = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]

    # Dos focos orgánicos en borde derecho/superior típicos de óptica analógica
    d1 = np.sqrt(((xs - 0.88) / 0.42) ** 2 + ((ys - 0.24) / 0.34) ** 2)
    d2 = np.sqrt(((xs - 0.14) / 0.36) ** 2 + ((ys - 0.72) / 0.40) ** 2)
    glow1 = np.exp(-(d1 * d1) * 1.8)
    glow2 = np.exp(-(d2 * d2) * 2.2) * 0.65
    intens = np.clip(glow1 + glow2, 0.0, 1.0)

    r = np.clip(255.0 * (0.85 + 0.15 * glow1), 0.0, 255.0)
    g = np.clip(182.0 * glow1 + 128.0 * glow2, 0.0, 255.0)
    b = np.clip(78.0 * glow1 + 42.0 * glow2, 0.0, 255.0)
    a = np.clip(intens * 225.0, 0.0, 255.0)

    rgba = np.stack([r, g, b, a], axis=2).astype(np.uint8)
    dest_png.parent.mkdir(parents=True, exist_ok=True)
    with Image.fromarray(rgba, mode="RGBA") as im:
        im.save(dest_png, format="PNG", optimize=True)


def _generar_vineta_optica(dest_png: Path) -> None:
    w, h = 540, 960
    ys = np.linspace(-1.0, 1.0, h, dtype=np.float32)[:, None]
    xs = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
    dist = np.sqrt((xs * 0.92) ** 2 + (ys * 0.86) ** 2)
    alpha = np.clip(((dist - 0.46) / 0.78) ** 1.85, 0.0, 0.88) * 255.0

    zeros = np.full((h, w), 8, dtype=np.uint8)
    rgba = np.stack([zeros, zeros, zeros, alpha.astype(np.uint8)], axis=2)
    dest_png.parent.mkdir(parents=True, exist_ok=True)
    with Image.fromarray(rgba, mode="RGBA") as im:
        im.save(dest_png, format="PNG", optimize=True)


def asegurar_texturas_cinema(
    tex_dir: Path | str = Path("remotion_tv/public/tex"),
    *,
    forzar: bool = False,
) -> dict[str, str]:
    """Garantiza las 7 texturas físicas en `tex_dir` y devuelve rutas relativas `tex/...`."""
    base = Path(tex_dir)
    base.mkdir(parents=True, exist_ok=True)

    p_papel = base / "paper_parchment.jpg"
    if forzar or not p_papel.is_file() or p_papel.stat().st_size < 10_000:
        _generar_papel_verjurado(p_papel)

    for idx in range(4):
        p_g = base / f"grain_{idx}.png"
        if forzar or not p_g.is_file() or p_g.stat().st_size < 5_000:
            _generar_grano_35mm(p_g, seed=1900 + idx * 37)

    p_leak = base / "light_leak_warm.png"
    if forzar or not p_leak.is_file() or p_leak.stat().st_size < 5_000:
        _generar_light_leak_calido(p_leak)

    p_vig = base / "vignette_cinema.png"
    if forzar or not p_vig.is_file() or p_vig.stat().st_size < 3_000:
        _generar_vineta_optica(p_vig)

    return {
        "papel": "tex/paper_parchment.jpg",
        "grano_0": "tex/grain_0.png",
        "grano_1": "tex/grain_1.png",
        "grano_2": "tex/grain_2.png",
        "grano_3": "tex/grain_3.png",
        "light_leak": "tex/light_leak_warm.png",
        "vignette": "tex/vignette_cinema.png",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Genera texturas físicas reales para Remotion.")
    parser.add_argument("--tex-dir", type=Path, default=Path("remotion_tv/public/tex"))
    parser.add_argument("--forzar", action="store_true")
    args = parser.parse_args()
    res = asegurar_texturas_cinema(args.tex_dir, forzar=bool(args.forzar))
    print(json.dumps({"ok": True, "texturas": res}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
