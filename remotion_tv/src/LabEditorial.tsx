import React, { useMemo } from 'react';
import {
  AbsoluteFill,
  Easing,
  Img,
  Loop,
  OffthreadVideo,
  Sequence,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import rough from 'roughjs';

// =============================================================================
// TIPOS (100% retrocompatibles con LabEditorialProps anteriores)
// =============================================================================
export type CajaResaltadoOCR = {
  ymin: number;
  xmin: number;
  ymax: number;
  xmax: number;
  texto?: string;
};

export type EscenaLabEditorial = {
  imgSrc: string;
  titulo: string;
  cita: string;
};

export type SubtituloLab = {
  start: number;
  end: number;
  text: string;
};

export type PalabraLab = {
  start: number;
  end: number;
  text: string;
};

export type EstiloLabEditorial =
  | 'prensa_macro'
  | 'cronica_3d'
  | 'comparativa_archivo'
  | 'dossier_citas'
  | 'expediente_censurado'
  | 'duelo_titulares'
  | 'cronologia_acelerada';

export type LabEditorialProps = {
  durationInFrames: number;
  estilo: EstiloLabEditorial;
  cofradia: string;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  logoSrc: string;
  escudoSrc: string;
  origSrc: string;
  origAspect?: number;
  fotoRestauradaImgSrc?: string;
  fotoRestauradaVideoSrc?: string;
  fotoCajaNorm?: CajaResaltadoOCR | null;
  cajasResaltado: CajaResaltadoOCR[];
  escenas: EscenaLabEditorial[];
  subtitulos: SubtituloLab[];
  // Campos nuevos opcionales (retrocompatibles)
  palabras?: PalabraLab[];
  hookTitulo?: string;
  mitoTexto?: string;
  ctaTexto?: string;
  marcasCorte?: number[];
  anioInicio?: number;
  mostrarGuiaSafeZone?: boolean;
};

// =============================================================================
// CONSTANTES DE ZONA SEGURA INSTAGRAM 2026 (1080x1920 + feed 4:5 + grid 3:4)
// =============================================================================
const CANVAS_W = 1080;
const CANVAS_H = 1920;
const SAFE_LEFT = 66;
const SAFE_RIGHT = 66;
const SAFE_RIGHT_RAIL = 148; // despeja iconos like/coment/share en Reels
const MASTHEAD_TOP = 248; // sobrevive recorte 3:4 perfil (240px) y header Reels
const STAGE_TOP = 344;
const STAGE_H = 804; // y: 344..1148 (banda dorada universal)
const CAP_TOP = 1176; // y: 1176..1346 (libre de caption/audio en orgánico)
const CTA_TOP = 1072; // y: 1072..1144 (<= 1248, sobrevive los 3 recortes)

const SERIF_STACK =
  "'Playfair Display', 'EB Garamond', 'Libre Baskerville', Georgia, 'Times New Roman', serif";
const SANS_STACK =
  "'Inter', 'Helvetica Neue', Arial, system-ui, -apple-system, sans-serif";

// =============================================================================
// HELPERS DETERMINISTAS Y ANTI-CRASH
// =============================================================================
function clamp01(v: number): number {
  return Math.max(0, Math.min(1, v));
}

function safeInterp(
  val: number,
  inRange: readonly number[],
  outRange: readonly number[],
  easing?: (t: number) => number,
): number {
  if (inRange.length < 2 || outRange.length !== inRange.length) {
    return outRange[0] ?? 0;
  }
  const sane: number[] = [inRange[0]];
  for (let i = 1; i < inRange.length; i++) {
    sane.push(Math.max(sane[i - 1] + 0.001, inRange[i]));
  }
  return interpolate(val, sane, outRange as number[], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing,
  });
}

function calcularCajaContain(
  boxW: number,
  boxH: number,
  aspect: number,
): { w: number; h: number } {
  const safeAspect = Math.max(0.45, Math.min(1.9, aspect || 0.74));
  if (boxW / boxH > safeAspect) {
    const h = Math.round(boxH);
    return { w: Math.round(h * safeAspect), h };
  }
  const w = Math.round(boxW);
  return { w, h: Math.round(w / safeAspect) };
}

function obtenerCitaPrincipal(
  cajas: CajaResaltadoOCR[],
  escenas: EscenaLabEditorial[],
  fallback: string,
): string {
  const cHit = (cajas || []).find((x) => (x.texto || '').trim().length >= 16);
  if (cHit && cHit.texto) {
    return cHit.texto.trim().slice(0, 145);
  }
  const eHit = (escenas || []).find((x) => (x.cita || '').trim().length >= 16);
  if (eHit && eHit.cita) {
    return eHit.cita.replace(/^[«"]+|[»"]+$/g, '').trim().slice(0, 145);
  }
  return (fallback || 'Documento histórico de Murcia').trim().slice(0, 145);
}

function agruparPalabras(palabras: PalabraLab[], porBloque = 4): SubtituloLab[] {
  if (!palabras || palabras.length === 0) return [];
  const grupos: SubtituloLab[] = [];
  for (let i = 0; i < palabras.length; i += porBloque) {
    const slice = palabras.slice(i, i + porBloque);
    if (!slice.length) continue;
    grupos.push({
      start: slice[0].start,
      end: Math.max(slice[slice.length - 1].end, slice[0].start + 0.25),
      text: slice.map((w) => w.text).join(' '),
    });
  }
  return grupos;
}

function calcularRangosCortes(
  durFrames: number,
  fps: number,
  nItems: number,
  marcasCorte?: number[],
): Array<{ start: number; end: number }> {
  const safeN = Math.max(1, nItems);
  if (safeN === 1) return [{ start: 0, end: durFrames }];
  if (marcasCorte && marcasCorte.length >= safeN - 1) {
    const puntos = [0];
    for (let i = 0; i < safeN - 1; i++) {
      const f = Math.round(marcasCorte[i] * fps);
      const prev = puntos[puntos.length - 1];
      const clamped = Math.max(prev + Math.round(fps * 1.4), Math.min(durFrames - Math.round(fps * 1.2), f));
      puntos.push(clamped);
    }
    puntos.push(durFrames);
    const out: Array<{ start: number; end: number }> = [];
    for (let i = 0; i < safeN; i++) {
      out.push({ start: puntos[i], end: puntos[i + 1] });
    }
    return out;
  }
  const paso = Math.floor(durFrames / safeN);
  return Array.from({ length: safeN }, (_, i) => ({
    start: i * paso,
    end: i === safeN - 1 ? durFrames : (i + 1) * paso,
  }));
}

function calcularPopBoxUnida(cajas: CajaResaltadoOCR[]): CajaResaltadoOCR | null {
  const validas = (cajas || []).filter(
    (c) =>
      Number.isFinite(c.xmin) &&
      Number.isFinite(c.xmax) &&
      Number.isFinite(c.ymin) &&
      Number.isFinite(c.ymax) &&
      c.xmax > c.xmin + 10 &&
      c.ymax > c.ymin + 8,
  );
  if (!validas.length) return null;
  // Tomar el clúster vertical más denso (evita unir titular arriba con pie de página abajo)
  const ordenadas = [...validas].sort((a, b) => a.ymin - b.ymin);
  const grupo: CajaResaltadoOCR[] = [ordenadas[0]];
  for (let i = 1; i < ordenadas.length && grupo.length < 4; i++) {
    if (ordenadas[i].ymin - grupo[grupo.length - 1].ymax <= 140) {
      grupo.push(ordenadas[i]);
    }
  }
  return {
    ymin: Math.max(0, Math.min(...grupo.map((g) => g.ymin)) - 42),
    xmin: Math.max(0, Math.min(...grupo.map((g) => g.xmin)) - 38),
    ymax: Math.min(1000, Math.max(...grupo.map((g) => g.ymax)) + 52),
    xmax: Math.min(1000, Math.max(...grupo.map((g) => g.xmax)) + 38),
  };
}

// =============================================================================
// TEXTURA LIGERA CPU (cero SVG <feTurbulence> pesado por frame)
// =============================================================================
const TexturaPapelRapida: React.FC<{ opacity?: number; oscuro?: boolean }> = ({
  opacity = 0.08,
  oscuro = false,
}) => (
  <div
    style={{
      position: 'absolute',
      inset: 0,
      pointerEvents: 'none',
      opacity,
      backgroundImage: oscuro
        ? 'repeating-linear-gradient(0deg, rgba(255,244,225,0.08) 0px, rgba(255,244,225,0.08) 1px, transparent 1px, transparent 4px), repeating-linear-gradient(90deg, rgba(0,0,0,0.22) 0px, rgba(0,0,0,0.22) 1px, transparent 1px, transparent 5px)'
        : 'repeating-linear-gradient(0deg, rgba(64,44,30,0.08) 0px, rgba(64,44,30,0.08) 1px, transparent 1px, transparent 4px), repeating-linear-gradient(90deg, rgba(110,82,54,0.05) 0px, rgba(110,82,54,0.05) 1px, transparent 1px, transparent 6px)',
    }}
  />
);

// =============================================================================
// TRAZOS ROUGH.JS ALINEADOS EXACTAMENTE AL CONTENEDOR DEL DOCUMENTO
// =============================================================================
const TrazosRoughOCR: React.FC<{
  cajas: CajaResaltadoOCR[];
  docWidth: number;
  docHeight: number;
  offsetX?: number;
  offsetY?: number;
  frameLocal: number;
  fps: number;
  startDelaySec?: number;
  color?: string;
  opacity?: number;
  modoEstilo?: 'subrayado' | 'marco';
}> = ({
  cajas,
  docWidth,
  docHeight,
  offsetX = 0,
  offsetY = 0,
  frameLocal,
  fps,
  startDelaySec = 0.35,
  color = '#B92B27',
  opacity = 0.46,
  modoEstilo = 'subrayado',
}) => {
  const pathsPorCaja = useMemo(() => {
    if (docWidth <= 0 || docHeight <= 0) return [];
    const gen = rough.generator();
    return (cajas || []).slice(0, 4).map((c, idx) => {
      const x = (Math.max(0, Math.min(1000, c.xmin)) / 1000) * docWidth - offsetX;
      const y = (Math.max(0, Math.min(1000, c.ymin)) / 1000) * docHeight - offsetY;
      const w = Math.max(24, ((Math.min(1000, c.xmax) - Math.max(0, c.xmin)) / 1000) * docWidth);
      const h = Math.max(14, ((Math.min(1000, c.ymax) - Math.max(0, c.ymin)) / 1000) * docHeight);

      const drawable =
        modoEstilo === 'marco'
          ? gen.rectangle(x - 6, y - 4, w + 12, h + 8, {
              stroke: color,
              strokeWidth: 3.5,
              roughness: 1.4,
              seed: Math.round(x + y) + idx + 11,
            })
          : gen.line(x, y + h * 0.56, x + w, y + h * 0.56, {
              stroke: color,
              strokeWidth: Math.max(12, Math.min(34, h * 0.88)),
              roughness: 1.45,
              bowing: 0.7,
              seed: Math.round(x + y) + idx + 19,
            });
      return {
        paths: gen.toPaths(drawable),
        len: modoEstilo === 'marco' ? 2 * (w + h) + 60 : w + 50,
      };
    });
  }, [cajas, docWidth, docHeight, offsetX, offsetY, color, modoEstilo]);

  if (!pathsPorCaja.length) return null;

  return (
    <svg
      width={docWidth}
      height={docHeight}
      viewBox={`0 0 ${docWidth} ${docHeight}`}
      style={{
        position: 'absolute',
        inset: 0,
        pointerEvents: 'none',
        mixBlendMode: modoEstilo === 'marco' ? 'normal' : 'multiply',
      }}
    >
      {pathsPorCaja.map((item, idx) => {
        const startF = Math.round(fps * (startDelaySec + idx * 0.65));
        const prog = safeInterp(
          frameLocal,
          [startF, startF + Math.round(fps * 0.45)],
          [0, 1],
          Easing.out(Easing.cubic),
        );
        if (prog <= 0.01) return null;
        return item.paths.map((p, pIdx) => (
          <path
            key={`${idx}-${pIdx}`}
            d={p.d}
            stroke={p.stroke || color}
            strokeWidth={p.strokeWidth || 16}
            fill="none"
            strokeLinecap="round"
            strokeLinejoin="round"
            opacity={opacity}
            strokeDasharray={item.len}
            strokeDashoffset={item.len * (1 - prog)}
          />
        ));
      })}
    </svg>
  );
};

// =============================================================================
// REPRODUCTOR DE FOTO/VÍDEO 2.5D CON CROSSFADE SUAVE EN LOOP
// =============================================================================
const VentanaFotoViva: React.FC<{
  videoSrc?: string;
  imgSrc?: string;
  durFrames: number;
  style?: React.CSSProperties;
  zoomBase?: [number, number];
}> = ({ videoSrc, imgSrc, durFrames, style, zoomBase = [1.02, 1.12] }) => {
  const frame = useCurrentFrame();
  const zoom = safeInterp(frame, [0, Math.max(2, durFrames)], zoomBase);
  const panX = safeInterp(frame, [0, Math.max(2, durFrames)], [-10, 10]);

  if (videoSrc) {
    const loopLen = 180;
    const fLoop = frame % loopLen;
    // Pequeño pulso óptico para suavizar la costura del loop de 6s
    const zoomLoop = safeInterp(fLoop, [0, loopLen * 0.5, loopLen], [1.0, 1.035, 1.0]);
    return (
      <div style={{ position: 'relative', overflow: 'hidden', ...style }}>
        <div
          style={{
            width: '100%',
            height: '100%',
            transform: `scale(${zoomLoop})`,
            transformOrigin: 'center center',
          }}
        >
          <Loop durationInFrames={loopLen}>
            <OffthreadVideo
              src={staticFile(videoSrc)}
              muted
              toneMapped={false}
              style={{ width: '100%', height: '100%', objectFit: 'cover' }}
            />
          </Loop>
        </div>
      </div>
    );
  }
  if (!imgSrc) return null;
  return (
    <div style={{ position: 'relative', overflow: 'hidden', ...style }}>
      <Img
        src={staticFile(imgSrc)}
        style={{
          width: '100%',
          height: '100%',
          objectFit: 'cover',
          transform: `translate3d(${panX}px, 0, 0) scale(${zoom})`,
          transformOrigin: 'center center',
          filter: 'contrast(1.06) sepia(0.10)',
        }}
      />
    </div>
  );
};

// =============================================================================
// HOOK DE IMPACTO INICIAL (0.0s..2.1s, nítido desde frame 0)
// =============================================================================
const HookBannerInicial: React.FC<{
  texto: string;
  anio: number;
  esClaro?: boolean;
}> = ({ texto, anio, esClaro = false }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const finF = Math.round(fps * 2.2);
  if (frame > finF + 8) return null;
  const ent = spring({ frame, fps, config: { damping: 14, stiffness: 170 } });
  const opOut = safeInterp(frame, [finF - 8, finF + 6], [1, 0]);
  return (
    <div
      style={{
        position: 'absolute',
        top: STAGE_TOP - 8,
        left: SAFE_LEFT,
        right: SAFE_RIGHT,
        display: 'flex',
        justifyContent: 'center',
        zIndex: 35,
        opacity: opOut,
        pointerEvents: 'none',
        transform: `translateY(${(1 - ent) * -18}px) scale(${0.92 + 0.08 * ent})`,
      }}
    >
      <div
        style={{
          backgroundColor: esClaro ? '#7B1E1C' : '#D4AF37',
          color: esClaro ? '#FBF7F0' : '#160E0A',
          padding: '9px 22px',
          borderRadius: 6,
          fontFamily: SANS_STACK,
          fontSize: 22,
          fontWeight: 900,
          letterSpacing: 1.4,
          textTransform: 'uppercase',
          boxShadow: '0 10px 26px rgba(0,0,0,0.45)',
        }}
      >
        {anio > 1700 ? `${anio} · ` : ''}
        {texto.slice(0, 44)}
      </div>
    </div>
  );
};

// =============================================================================
// ESTILO 1: PRENSA MACRO MULTI-BEAT (HOOK NÍTIDO + FOTO VIVA + POP-OUT OCR)
// =============================================================================
const EscenaPrensaMacro: React.FC<{
  origSrc: string;
  origAspect: number;
  fotoVideoSrc?: string;
  fotoImgSrc?: string;
  fotoCaja?: CajaResaltadoOCR | null;
  cajas: CajaResaltadoOCR[];
  durFrames: number;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  escenas: EscenaLabEditorial[];
  marcasCorte?: number[];
}> = ({
  origSrc,
  origAspect,
  fotoVideoSrc,
  fotoImgSrc,
  fotoCaja,
  cajas,
  durFrames,
  periodico,
  fechaDoc,
  anio,
  titular,
  escenas,
  marcasCorte,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const tieneFotoViva = Boolean(fotoVideoSrc || fotoImgSrc);
  const popBox = useMemo(() => calcularPopBoxUnida(cajas), [cajas]);

  // Beats reales: nunca una sola toma quieta de 40s
  const beats = useMemo(() => {
    const lista: Array<'hook_doc' | 'pop_ocr' | 'foto_25d' | 'cierre_doc'> = ['hook_doc'];
    if (popBox && origSrc) lista.push('pop_ocr');
    if (tieneFotoViva) lista.push('foto_25d');
    if (escenas.length > 1 || lista.length < 3) lista.push('cierre_doc');
    return lista;
  }, [popBox, origSrc, tieneFotoViva, escenas.length]);

  const rangos = useMemo(
    () => calcularRangosCortes(durFrames, fps, beats.length, marcasCorte),
    [durFrames, fps, beats.length, marcasCorte],
  );

  let idxBeat = rangos.findIndex((r) => frame >= r.start && frame < r.end);
  if (idxBeat < 0) idxBeat = beats.length - 1;
  const beatActual = beats[idxBeat];
  const rango = rangos[idxBeat];
  const fLocal = frame - rango.start;
  const durBeat = Math.max(2, rango.end - rango.start);

  const stageW = CANVAS_W - SAFE_LEFT - SAFE_RIGHT;
  const docDim = calcularCajaContain(stageW - 28, STAGE_H - 28, origAspect);
  const sPop = spring({ frame: fLocal, fps, config: { damping: 16, stiffness: 120 } });
  const punch0 = safeInterp(frame, [0, Math.round(fps * 0.35)], [1.08, 1.0], Easing.out(Easing.cubic));
  const driftZ = safeInterp(fLocal, [0, durBeat], [1.0, 1.07]);
  const fadeFlash = idxBeat > 0 ? safeInterp(fLocal, [0, 7], [0.25, 0]) : 0;

  return (
    <AbsoluteFill>
      <div
        style={{
          position: 'absolute',
          top: STAGE_TOP,
          left: SAFE_LEFT,
          width: stageW,
          height: STAGE_H,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        {beatActual === 'foto_25d' && tieneFotoViva ? (
          <div
            style={{
              width: '100%',
              height: '100%',
              borderRadius: 14,
              overflow: 'hidden',
              border: '2px solid rgba(212,175,55,0.78)',
              boxShadow: '0 28px 65px rgba(0,0,0,0.78)',
              position: 'relative',
              transform: `scale(${0.95 + 0.05 * sPop})`,
            }}
          >
            <VentanaFotoViva
              videoSrc={fotoVideoSrc}
              imgSrc={fotoImgSrc}
              durFrames={durBeat}
              style={{ width: '100%', height: '100%' }}
            />
            <div
              style={{
                position: 'absolute',
                left: 20,
                right: 20,
                bottom: 20,
                backgroundColor: 'rgba(18,12,9,0.82)',
                borderLeft: '5px solid #D4AF37',
                padding: '10px 16px',
                borderRadius: 6,
                color: '#F5EFE6',
                fontFamily: SERIF_STACK,
                fontSize: 22,
                fontWeight: 700,
              }}
            >
              {titular}
            </div>
          </div>
        ) : beatActual === 'pop_ocr' && popBox && origSrc ? (
          (() => {
            const pX = (popBox.xmin / 1000) * docDim.w;
            const pY = (popBox.ymin / 1000) * docDim.h;
            const pW = Math.max(160, ((popBox.xmax - popBox.xmin) / 1000) * docDim.w);
            const pH = Math.max(96, ((popBox.ymax - popBox.ymin) / 1000) * docDim.h);
            const targetScale = Math.min(2.15, Math.min((stageW - 24) / pW, (STAGE_H - 40) / pH));
            const curScale = safeInterp(sPop, [0, 1], [1.0, Math.max(1.05, targetScale)]);
            const moveX = (docDim.w * 0.5 - (pX + pW * 0.5)) * sPop;
            const moveY = (docDim.h * 0.5 - (pY + pH * 0.5)) * sPop;

            return (
              <div style={{ position: 'relative', width: docDim.w, height: docDim.h }}>
                {/* Fondo oscurecido sin tapar la ventana pop-out */}
                <div
                  style={{
                    width: docDim.w,
                    height: docDim.h,
                    backgroundColor: '#EFE6D5',
                    borderRadius: 8,
                    overflow: 'hidden',
                    opacity: safeInterp(sPop, [0, 1], [1, 0.34]),
                    filter: 'brightness(0.65) contrast(1.06) sepia(0.14)',
                    boxShadow: '0 24px 60px rgba(0,0,0,0.75)',
                  }}
                >
                  <Img
                    src={staticFile(origSrc)}
                    style={{ width: '100%', height: '100%', objectFit: 'contain' }}
                  />
                </div>

                {/* Recorte pop-out 3D perfectamente alineado */}
                <div
                  style={{
                    position: 'absolute',
                    top: pY,
                    left: pX,
                    width: pW,
                    height: pH,
                    overflow: 'hidden',
                    backgroundColor: '#F6EEE0',
                    borderRadius: 5,
                    border: '2px solid rgba(158,34,32,0.78)',
                    boxShadow: '0 28px 65px rgba(0,0,0,0.86)',
                    transform: `translate3d(${moveX}px, ${moveY}px, 0) scale(${curScale * safeInterp(fLocal, [0, durBeat], [1.0, 1.05])})`,
                    transformOrigin: 'center center',
                  }}
                >
                  <Img
                    src={staticFile(origSrc)}
                    style={{
                      position: 'absolute',
                      top: -pY,
                      left: -pX,
                      width: docDim.w,
                      height: docDim.h,
                      objectFit: 'contain',
                      filter: 'contrast(1.10) sepia(0.08)',
                    }}
                  />
                  <TrazosRoughOCR
                    cajas={cajas}
                    docWidth={docDim.w}
                    docHeight={docDim.h}
                    offsetX={pX}
                    offsetY={pY}
                    frameLocal={fLocal}
                    fps={fps}
                    startDelaySec={0.22}
                    color="#B92B27"
                    opacity={0.42}
                  />
                  <TexturaPapelRapida opacity={0.07} />
                </div>
              </div>
            );
          })()
        ) : (
          /* Beat de apertura nítido (frame 0 = 100% legible) o plano de cierre con foto integrada */
          <div
            style={{
              width: docDim.w + 24,
              height: docDim.h + 24,
              padding: 12,
              backgroundColor: '#EFE6D5',
              borderRadius: 8,
              border: '1px solid #C8B89E',
              boxShadow: '0 30px 70px rgba(0,0,0,0.82)',
              transform: `perspective(1400px) rotateX(${safeInterp(fLocal, [0, durBeat], [beatActual === 'hook_doc' ? 4 : 1, -1])}deg) scale(${punch0 * driftZ})`,
              position: 'relative',
              overflow: 'hidden',
            }}
          >
            {origSrc ? (
              <div style={{ position: 'relative', width: docDim.w, height: docDim.h }}>
                <Img
                  src={staticFile(origSrc)}
                  style={{
                    width: '100%',
                    height: '100%',
                    objectFit: 'contain',
                    filter: 'contrast(1.08) sepia(0.11)',
                  }}
                />
                {beatActual === 'hook_doc' && fotoCaja && tieneFotoViva ? (
                  <div
                    style={{
                      position: 'absolute',
                      top: `${(fotoCaja.ymin / 10).toFixed(2)}%`,
                      left: `${(fotoCaja.xmin / 10).toFixed(2)}%`,
                      width: `${((fotoCaja.xmax - fotoCaja.xmin) / 10).toFixed(2)}%`,
                      height: `${((fotoCaja.ymax - fotoCaja.ymin) / 10).toFixed(2)}%`,
                      border: '2px solid rgba(158,34,32,0.72)',
                      overflow: 'hidden',
                    }}
                  >
                    <VentanaFotoViva
                      videoSrc={fotoVideoSrc}
                      imgSrc={fotoImgSrc}
                      durFrames={durBeat}
                      style={{ width: '100%', height: '100%' }}
                    />
                  </div>
                ) : null}
                <TrazosRoughOCR
                  cajas={cajas}
                  docWidth={docDim.w}
                  docHeight={docDim.h}
                  frameLocal={fLocal}
                  fps={fps}
                  startDelaySec={beatActual === 'hook_doc' ? 0.55 : 0.25}
                  modoEstilo={beatActual === 'cierre_doc' ? 'marco' : 'subrayado'}
                  color="#9E2220"
                  opacity={beatActual === 'cierre_doc' ? 0.68 : 0.36}
                />
                <TexturaPapelRapida opacity={0.07} />
              </div>
            ) : (
              <div style={{ padding: 40, fontFamily: SERIF_STACK, color: '#2A2421' }}>
                <div style={{ fontSize: 20, color: '#7B1E1C', fontWeight: 700 }}>
                  {periodico} {fechaDoc ? `• ${fechaDoc}` : ''}
                </div>
                <div style={{ fontSize: 40, fontWeight: 800, marginTop: 14 }}>{titular}</div>
              </div>
            )}
            {beatActual === 'cierre_doc' && anio > 1700 ? (
              <div
                style={{
                  position: 'absolute',
                  top: 22,
                  right: 22,
                  backgroundColor: 'rgba(123,30,28,0.92)',
                  color: '#FBF5EA',
                  border: '2px solid #D4AF37',
                  borderRadius: 6,
                  padding: '6px 14px',
                  fontFamily: SANS_STACK,
                  fontSize: 22,
                  fontWeight: 900,
                  letterSpacing: 1.5,
                }}
              >
                {anio}
              </div>
            ) : null}
          </div>
        )}
      </div>

      {/* Micro flash cálido de corte entre beats */}
      {fadeFlash > 0.01 ? (
        <AbsoluteFill
          style={{
            backgroundColor: '#F5E6C8',
            opacity: fadeFlash,
            pointerEvents: 'none',
          }}
        />
      ) : null}
    </AbsoluteFill>
  );
};

// =============================================================================
// ESTILO 2: CRÓNICA 3D IMMERSIVA (Profundidad virtual real + Real-ESRGAN x2 simulation)
// =============================================================================
const EscenaCronica3DImmersiva: React.FC<{
  origSrc: string;
  origAspect: number;
  escenas: EscenaLabEditorial[];
  fotoImgSrc?: string;
  durFrames: number;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  cajas: CajaResaltadoOCR[];
  marcasCorte?: number[];
}> = ({ origSrc, origAspect, escenas, fotoImgSrc, durFrames, periodico, fechaDoc, anio, titular, cajas, marcasCorte }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const items = escenas.length > 0 ? escenas : [{ imgSrc: fotoImgSrc || origSrc, titulo: titular, cita: '' }];
  const rangos = useMemo(
    () => calcularRangosCortes(durFrames, fps, items.length, marcasCorte),
    [durFrames, fps, items.length, marcasCorte],
  );
  let idx = rangos.findIndex((r) => frame >= r.start && frame < r.end);
  if (idx < 0) idx = items.length - 1;
  const r = rangos[idx];
  const fLoc = frame - r.start;
  const durLoc = Math.max(2, r.end - r.start);
  const esc = items[idx];

  // Cámara virtual orbitando en 3D simulando depth_anything_v2 (parallax multicapa)
  const camPitch = safeInterp(fLoc, [0, durLoc], [3, -2]);
  const camYaw = safeInterp(fLoc, [0, durLoc], [-2, 2]);
  const camZ = safeInterp(fLoc, [0, durLoc], [1.0, 1.14]);
  const layerDepth1 = safeInterp(fLoc, [0, durLoc], [0, 35]);
  const layerDepth2 = safeInterp(fLoc, [0, durLoc], [15, -25]);

  const stageW = CANVAS_W - SAFE_LEFT - SAFE_RIGHT;
  const docDim = calcularCajaContain(stageW - 24, STAGE_H - 120, origAspect);

  return (
    <div
      style={{
        position: 'absolute',
        top: STAGE_TOP,
        left: SAFE_LEFT,
        right: SAFE_RIGHT,
        height: STAGE_H,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        perspective: '1200px',
      }}
    >
      {/* Escena 3D con parallax multicapa y Real-ESRGAN sharpness */}
      <div
        style={{
          width: docDim.w + 24,
          height: docDim.h + 24,
          padding: 12,
          backgroundColor: '#EFE6D5',
          borderRadius: 12,
          border: '2px solid #D4AF37',
          boxShadow: '0 32px 75px rgba(0,0,0,0.85)',
          transform: `perspective(1400px) rotateX(${camPitch}deg) rotateY(${camYaw}deg) scale(${camZ})`,
          transformStyle: 'preserve-3d',
          position: 'relative',
          overflow: 'hidden',
        }}
      >
        {/* Capa de fondo (Documento histórico con upscale simulado) */}
        <div
          style={{
            position: 'absolute',
            inset: 12,
            transform: `translateZ(${-layerDepth1}px)`,
            filter: 'contrast(1.12) brightness(0.95) saturate(1.05)',
          }}
        >
          <Img
            src={staticFile(esc.imgSrc || origSrc)}
            style={{ width: '100%', height: '100%', objectFit: 'contain' }}
          />
          <TexturaPapelRapida opacity={0.08} />
        </div>

        {/* Capa intermedia: Recortes históricos destacados flotando en profundidad */}
        <div
          style={{
            position: 'absolute',
            bottom: 24,
            left: 20,
            right: 20,
            backgroundColor: 'rgba(28,20,16,0.92)',
            borderLeft: '6px solid #D4AF37',
            borderRadius: 8,
            padding: '16px 20px',
            color: '#F9F4EC',
            boxShadow: '0 20px 48px rgba(0,0,0,0.75)',
            transform: `translateZ(${layerDepth2}px)`,
            transformStyle: 'preserve-3d',
          }}
        >
          <div style={{ fontFamily: SANS_STACK, fontSize: 13, letterSpacing: 2, color: '#D4AF37', fontWeight: 900 }}>
            {periodico.toUpperCase()} {fechaDoc ? `· ${fechaDoc}` : ''} {items.length > 1 ? `· CAPA ${idx + 1}/${items.length}` : ''}
          </div>
          <div style={{ fontFamily: SERIF_STACK, fontSize: 26, fontWeight: 800, marginTop: 6, lineHeight: 1.2 }}>
            {esc.titulo || titular}
          </div>
          {esc.cita ? (
            <div style={{ fontFamily: SERIF_STACK, fontSize: 18, fontStyle: 'italic', color: '#D5C7B0', marginTop: 6 }}>
              «{esc.cita}»
            </div>
          ) : null}
        </div>

        {/* Etiqueta de año inmersiva */}
        <div
          style={{
            position: 'absolute',
            top: 20,
            right: 20,
            backgroundColor: '#7B1E1C',
            color: '#FBF5EA',
            border: '2px solid #D4AF37',
            borderRadius: 6,
            padding: '6px 14px',
            fontFamily: SANS_STACK,
            fontSize: 18,
            fontWeight: 900,
            letterSpacing: 1.5,
            transform: `translateZ(50px)`,
            boxShadow: '0 10px 25px rgba(0,0,0,0.5)',
          }}
        >
          {anio > 1700 ? `${anio}` : '3D IMMERSIVE'}
        </div>
      </div>
    </div>
  );
};

// =============================================================================
// ESTILO 3: EXPEDIENTE DE ARCHIVO MULTI-ESCENA (estampilla 0.3s + legajos)
// =============================================================================
const EscenaExpedienteArchivo: React.FC<{
  origSrc: string;
  escenas: EscenaLabEditorial[];
  durFrames: number;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  marcasCorte?: number[];
}> = ({ origSrc, escenas, durFrames, periodico, fechaDoc, anio, titular, marcasCorte }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const items = escenas.length > 0 ? escenas : [{ imgSrc: origSrc, titulo: titular, cita: '' }];
  const rangos = useMemo(
    () => calcularRangosCortes(durFrames, fps, items.length, marcasCorte),
    [durFrames, fps, items.length, marcasCorte],
  );
  let idx = rangos.findIndex((r) => frame >= r.start && frame < r.end);
  if (idx < 0) idx = items.length - 1;
  const r = rangos[idx];
  const fLoc = frame - r.start;
  const durLoc = Math.max(2, r.end - r.start);
  const esc = items[idx];

  const sSello = spring({ frame, fps, config: { damping: 11, stiffness: 200 } });
  const rotDoc = safeInterp(fLoc, [0, durLoc], [idx % 2 === 0 ? -2.2 : 2.2, idx % 2 === 0 ? 1.5 : -1.5]);

  return (
    <div
      style={{
        position: 'absolute',
        top: STAGE_TOP,
        left: SAFE_LEFT,
        right: SAFE_RIGHT,
        height: STAGE_H,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
      }}
    >
      {/* Sello notarial con impacto instantáneo */}
      <div
        style={{
          position: 'absolute',
          top: -12,
          left: 10,
          backgroundColor: '#7B1E1C',
          color: '#F4EFE6',
          border: '2px solid #D4AF37',
          padding: '8px 20px',
          borderRadius: 6,
          fontFamily: SANS_STACK,
          fontSize: 28,
          fontWeight: 900,
          letterSpacing: 2.4,
          boxShadow: '0 10px 26px rgba(0,0,0,0.72)',
          transform: `scale(${1.28 - 0.28 * sSello}) rotate(-3deg)`,
          zIndex: 15,
        }}
      >
        {anio > 1700 ? `AÑO ${anio}` : 'LEGAJO'}
      </div>

      <div
        style={{
          width: '100%',
          height: '94%',
          backgroundColor: '#EBE2D0',
          border: '3px solid #6E2625',
          borderRadius: 10,
          padding: 18,
          boxShadow: '0 28px 65px rgba(0,0,0,0.85)',
          transform: `perspective(1200px) rotateY(${rotDoc}deg)`,
          position: 'relative',
          display: 'flex',
          flexDirection: 'column',
          gap: 14,
          overflow: 'hidden',
        }}
      >
        <div style={{ flex: 1, overflow: 'hidden', borderRadius: 6, border: '1px solid #8C7369', backgroundColor: '#1A120E' }}>
          <Img
            src={staticFile(esc.imgSrc || origSrc)}
            style={{
              width: '100%',
              height: '100%',
              objectFit: 'contain',
              transform: `scale(${safeInterp(fLoc, [0, durLoc], [1.0, 1.07])})`,
              filter: 'contrast(1.09) sepia(0.18)',
            }}
          />
        </div>
        <div style={{ backgroundColor: '#F6F0E4', padding: '14px 18px', borderRadius: 6, border: '1px solid #C4B59E' }}>
          <div style={{ fontFamily: SANS_STACK, fontSize: 14, letterSpacing: 1.5, color: '#7B1E1C', fontWeight: 800 }}>
            {periodico.toUpperCase()} {fechaDoc ? `· ${fechaDoc}` : ''} {items.length > 1 ? `· DOC ${idx + 1}/${items.length}` : ''}
          </div>
          <div style={{ fontFamily: SERIF_STACK, fontSize: 25, fontWeight: 800, color: '#241E1B', marginTop: 4, lineHeight: 1.2 }}>
            {esc.titulo || titular}
          </div>
          {esc.cita ? (
            <div style={{ fontFamily: SERIF_STACK, fontSize: 18, fontStyle: 'italic', color: '#53433B', marginTop: 6 }}>
              {esc.cita}
            </div>
          ) : null}
        </div>
        <TexturaPapelRapida opacity={0.10} />
      </div>
    </div>
  );
};

// =============================================================================
// ESTILO 4: DOSSIER DE CITAS CLARO (subrayado OCR alineado al píxel real!)
// =============================================================================
const EscenaDossierCitasClaro: React.FC<{
  origSrc: string;
  origAspect: number;
  durFrames: number;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  cajas: CajaResaltadoOCR[];
  escenas: EscenaLabEditorial[];
}> = ({ origSrc, origAspect, durFrames, periodico, fechaDoc, anio, titular, cajas, escenas }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const citasLista = useMemo(() => {
    const raw = (cajas || []).map((c) => (c.texto || '').trim()).filter((t) => t.length >= 16);
    if (raw.length > 0) return raw.slice(0, 3);
    const eCitas = (escenas || []).map((e) => (e.cita || '').replace(/^[«"]+|[»"]+$/g, '').trim()).filter((t) => t.length >= 16);
    if (eCitas.length > 0) return eCitas.slice(0, 3);
    return [titular];
  }, [cajas, escenas, titular]);

  const idxCita = Math.min(
    citasLista.length - 1,
    Math.floor((frame / Math.max(1, durFrames)) * citasLista.length),
  );
  const frameCita = frame - Math.floor((idxCita * durFrames) / citasLista.length);
  const sDoc = spring({ frame, fps, config: { damping: 16, stiffness: 120 } });
  const sTxt = spring({ frame: Math.max(0, frameCita), fps, config: { damping: 14, stiffness: 130 } });

  const stageW = CANVAS_W - SAFE_LEFT - SAFE_RIGHT;
  const imgBoxH = 490;
  const docDim = calcularCajaContain(stageW - 20, imgBoxH - 20, origAspect);

  return (
    <div
      style={{
        position: 'absolute',
        top: STAGE_TOP,
        left: SAFE_LEFT,
        width: stageW,
        height: STAGE_H,
        display: 'flex',
        flexDirection: 'column',
        gap: 20,
        justifyContent: 'center',
        alignItems: 'center',
      }}
    >
      {/* Plana histórica con dimensiones EXACTAS -> Rough.js encaja al milímetro */}
      <div
        style={{
          width: docDim.w + 16,
          height: docDim.h + 16,
          padding: 8,
          backgroundColor: '#FFFFFF',
          border: '1px solid #C8B8A0',
          borderRadius: 10,
          boxShadow: '0 22px 48px rgba(44,28,20,0.24)',
          transform: `scale(${0.95 + 0.05 * sDoc}) rotate(-1deg)`,
          position: 'relative',
          overflow: 'hidden',
        }}
      >
        {origSrc ? (
          <div style={{ position: 'relative', width: docDim.w, height: docDim.h }}>
            <Img
              src={staticFile(origSrc)}
              style={{ width: '100%', height: '100%', objectFit: 'contain' }}
            />
            <TrazosRoughOCR
              cajas={cajas}
              docWidth={docDim.w}
              docHeight={docDim.h}
              frameLocal={frame}
              fps={fps}
              startDelaySec={0.25}
              color="#8B1E1D"
              opacity={0.44}
            />
          </div>
        ) : null}
        <div
          style={{
            position: 'absolute',
            bottom: 12,
            right: 14,
            backgroundColor: 'rgba(244,239,230,0.95)',
            border: '1px solid #8C7369',
            padding: '4px 10px',
            borderRadius: 4,
            fontFamily: SANS_STACK,
            fontSize: 13,
            fontWeight: 700,
            color: '#3B322E',
          }}
        >
          {periodico} {fechaDoc ? `· ${fechaDoc}` : ''}
        </div>
      </div>

      {/* Cita tipográfica gigante sobre tarjeta editorial limpia */}
      <div
        style={{
          width: '100%',
          backgroundColor: '#FFFFFF',
          borderRadius: 12,
          border: '1px solid #D5C7B0',
          borderLeft: '10px solid #8B1E1D',
          padding: '22px 26px',
          boxShadow: '0 14px 36px rgba(44,28,20,0.16)',
          transform: `translateY(${(1 - sTxt) * 24}px)`,
        }}
      >
        <div style={{ fontFamily: SANS_STACK, fontSize: 14, letterSpacing: 1.8, color: '#8B1E1D', fontWeight: 800 }}>
          {anio > 1700 ? `TESTIMONIO DE ${anio}` : 'TRANSCRIPCIÓN EXACTA'}{' '}
          {citasLista.length > 1 ? `· ${idxCita + 1}/${citasLista.length}` : ''}
        </div>
        <div style={{ fontFamily: SERIF_STACK, fontSize: 30, fontWeight: 800, color: '#1A1412', marginTop: 8, lineHeight: 1.24 }}>
          «{citasLista[idxCita]}»
        </div>
      </div>
    </div>
  );
};

// =============================================================================
// ESTILO 5 (NUEVO): EXPEDIENTE CENSURADO / DESCLASIFICADO (open-loop brutal)
// =============================================================================
const EscenaExpedienteCensurado: React.FC<{
  origSrc: string;
  origAspect: number;
  durFrames: number;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  cajas: CajaResaltadoOCR[];
  escenas: EscenaLabEditorial[];
}> = ({ origSrc, origAspect, durFrames, periodico, fechaDoc, anio, titular, cajas, escenas }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const cita = useMemo(
    () => obtenerCitaPrincipal(cajas, escenas, titular),
    [cajas, escenas, titular],
  );
  // Retira las barras negras en el 38% del vídeo para disparar la retención
  const revealFrame = Math.round(durFrames * 0.36);
  const revealProg = safeInterp(frame, [revealFrame, revealFrame + Math.round(fps * 0.65)], [0, 1], Easing.out(Easing.cubic));
  const sStamp = spring({ frame: Math.max(0, frame - revealFrame - 6), fps, config: { damping: 10, stiffness: 210 } });

  const stageW = CANVAS_W - SAFE_LEFT - SAFE_RIGHT;
  const docDim = calcularCajaContain(stageW - 24, 415, origAspect);

  return (
    <div
      style={{
        position: 'absolute',
        top: STAGE_TOP,
        left: SAFE_LEFT,
        width: stageW,
        height: STAGE_H,
        display: 'flex',
        flexDirection: 'column',
        gap: 20,
        justifyContent: 'center',
        alignItems: 'center',
      }}
    >
      {/* Documento superior */}
      <div
        style={{
          width: docDim.w + 18,
          height: docDim.h + 18,
          padding: 9,
          backgroundColor: '#E9E0CE',
          borderRadius: 8,
          border: '2px solid #5B4B3F',
          boxShadow: '0 22px 52px rgba(0,0,0,0.75)',
          position: 'relative',
          transform: `scale(${safeInterp(frame, [0, durFrames], [1.0, 1.05])})`,
        }}
      >
        {origSrc ? (
          <div style={{ position: 'relative', width: docDim.w, height: docDim.h }}>
            <Img src={staticFile(origSrc)} style={{ width: '100%', height: '100%', objectFit: 'contain', filter: 'contrast(1.12) grayscale(0.28)' }} />
            <TrazosRoughOCR cajas={cajas} docWidth={docDim.w} docHeight={docDim.h} frameLocal={Math.max(0, frame - revealFrame)} fps={fps} startDelaySec={0.05} color="#C92A2A" opacity={0.5} />
          </div>
        ) : null}
        <div
          style={{
            position: 'absolute',
            top: 16,
            right: 16,
            padding: '5px 14px',
            borderRadius: 4,
            border: `2px solid ${revealProg > 0.7 ? '#D4AF37' : '#C92A2A'}`,
            backgroundColor: revealProg > 0.7 ? 'rgba(20,46,28,0.92)' : 'rgba(123,20,20,0.92)',
            color: '#FBF5EA',
            fontFamily: SANS_STACK,
            fontSize: 16,
            fontWeight: 900,
            letterSpacing: 1.8,
            transform: `rotate(-4deg) scale(${revealProg > 0.7 ? 0.92 + 0.08 * sStamp : 1})`,
          }}
        >
          {revealProg > 0.7 ? 'DESCLASIFICADO' : 'CONFIDENCIAL'}
        </div>
      </div>

      {/* Tarjeta con barras de censura animadas */}
      <div
        style={{
          width: '100%',
          backgroundColor: '#F3EBDC',
          borderRadius: 10,
          border: '2px solid #3E332C',
          padding: '22px 26px',
          boxShadow: '0 20px 46px rgba(0,0,0,0.68)',
          position: 'relative',
          overflow: 'hidden',
        }}
      >
        <div style={{ fontFamily: SANS_STACK, fontSize: 14, letterSpacing: 2, color: '#7B1E1C', fontWeight: 900 }}>
          EXPEDIENTE {anio > 1700 ? anio : 'HISTÓRICO'} · {periodico.toUpperCase()} {fechaDoc ? `(${fechaDoc})` : ''}
        </div>
        <div style={{ position: 'relative', marginTop: 12, fontFamily: SERIF_STACK, fontSize: 28, fontWeight: 800, color: '#1E1815', lineHeight: 1.32 }}>
          «{cita}»
          {/* 3 barras de censura que se retraen hacia la derecha */}
          {[0.08, 0.40, 0.70].map((topPct, i) => {
            const pBarra = clamp01((revealProg - i * 0.14) / 0.55);
            if (pBarra >= 0.99) return null;
            return (
              <div
                key={i}
                style={{
                  position: 'absolute',
                  top: `${topPct * 100}%`,
                  left: 0,
                  right: 0,
                  height: '24%',
                  backgroundColor: '#171312',
                  borderRadius: 3,
                  transformOrigin: 'right center',
                  transform: `scaleX(${1 - pBarra})`,
                }}
              />
            );
          })}
        </div>
        <TexturaPapelRapida opacity={0.10} />
      </div>
    </div>
  );
};

// =============================================================================
// ESTILO 6 (NUEVO): DUELO DE TITULARES / MITO VS. DOCUMENTO (máx. shares)
// =============================================================================
const EscenaDueloTitulares: React.FC<{
  origSrc: string;
  origAspect: number;
  durFrames: number;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  mitoTexto?: string;
  cajas: CajaResaltadoOCR[];
  escenas: EscenaLabEditorial[];
}> = ({ origSrc, origAspect, durFrames, periodico, fechaDoc, anio, titular, mitoTexto, cajas, escenas }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const prueba = useMemo(() => obtenerCitaPrincipal(cajas, escenas, titular), [cajas, escenas, titular]);
  const mito = (mitoTexto || `Lo que muchos creían sobre ${titular}`).slice(0, 120);
  const sTop = spring({ frame, fps, config: { damping: 14, stiffness: 150 } });
  const hitFrame = Math.round(fps * 1.15);
  const sBot = spring({ frame: Math.max(0, frame - hitFrame), fps, config: { damping: 13, stiffness: 160 } });
  const stageW = CANVAS_W - SAFE_LEFT - SAFE_RIGHT;
  const miniDim = calcularCajaContain(220, 260, origAspect);

  return (
    <div
      style={{
        position: 'absolute',
        top: STAGE_TOP,
        left: SAFE_LEFT,
        width: stageW,
        height: STAGE_H,
        display: 'flex',
        flexDirection: 'column',
        gap: 18,
        justifyContent: 'center',
      }}
    >
      {/* Bloque A: Mito / Creencia popular */}
      <div
        style={{
          flex: '0 0 36%',
          backgroundColor: '#251E1C',
          borderRadius: 14,
          border: '2px solid #7E6A60',
          padding: '22px 26px',
          display: 'flex',
          flexDirection: 'column',
          justifyContent: 'center',
          transform: `translateX(${(1 - sTop) * -40}px)`,
          boxShadow: '0 18px 42px rgba(0,0,0,0.6)',
        }}
      >
        <div style={{ fontFamily: SANS_STACK, fontSize: 15, letterSpacing: 2, color: '#D19A66', fontWeight: 900 }}>
          LO QUE SE REPITE HOY
        </div>
        <div style={{ fontFamily: SERIF_STACK, fontSize: 31, fontWeight: 700, color: '#E8DFD3', marginTop: 10, lineHeight: 1.25 }}>
          {mito}
        </div>
      </div>

      {/* Separador VS */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', height: 26 }}>
        <div
          style={{
            backgroundColor: '#D4AF37',
            color: '#17100C',
            fontFamily: SANS_STACK,
            fontSize: 18,
            fontWeight: 900,
            letterSpacing: 2.2,
            padding: '5px 18px',
            borderRadius: 99,
            transform: `scale(${0.8 + 0.2 * sBot})`,
          }}
        >
          VS · HEMEROTECA REAL
        </div>
      </div>

      {/* Bloque B: Prueba documental impresa */}
      <div
        style={{
          flex: '1',
          backgroundColor: '#F5EDE0',
          borderRadius: 14,
          border: '2px solid #7B1E1C',
          borderLeft: '11px solid #7B1E1C',
          padding: '20px 22px',
          display: 'flex',
          alignItems: 'center',
          gap: 18,
          transform: `translateX(${(1 - sBot) * 44}px)`,
          boxShadow: '0 22px 52px rgba(0,0,0,0.72)',
          overflow: 'hidden',
          position: 'relative',
        }}
      >
        <div style={{ flex: 1, zIndex: 2 }}>
          <div style={{ fontFamily: SANS_STACK, fontSize: 14, letterSpacing: 1.6, color: '#7B1E1C', fontWeight: 900 }}>
            {periodico.toUpperCase()} {anio > 1700 ? `· ${anio}` : fechaDoc ? `· ${fechaDoc}` : ''}
          </div>
          <div style={{ fontFamily: SERIF_STACK, fontSize: 27, fontWeight: 800, color: '#1E1815', marginTop: 8, lineHeight: 1.26 }}>
            «{prueba}»
          </div>
        </div>
        {origSrc ? (
          <div
            style={{
              width: miniDim.w,
              height: miniDim.h,
              flexShrink: 0,
              borderRadius: 6,
              overflow: 'hidden',
              border: '1px solid #8C7369',
              boxShadow: '0 10px 24px rgba(0,0,0,0.3)',
              transform: `rotate(2deg) scale(${safeInterp(frame, [0, durFrames], [1.0, 1.05])})`,
            }}
          >
            <Img src={staticFile(origSrc)} style={{ width: '100%', height: '100%', objectFit: 'contain' }} />
          </div>
        ) : null}
        <TexturaPapelRapida opacity={0.09} />
      </div>
    </div>
  );
};

// =============================================================================
// ESTILO 7 (NUEVO): CRONOLOGÍA ACELERADA (odómetro mecánico + recortes)
// =============================================================================
const EscenaCronologiaAcelerada: React.FC<{
  origSrc: string;
  escenas: EscenaLabEditorial[];
  durFrames: number;
  periodico: string;
  fechaDoc: string;
  anio: number;
  anioInicio?: number;
  titular: string;
  marcasCorte?: number[];
}> = ({ origSrc, escenas, durFrames, periodico, fechaDoc, anio, anioInicio, titular, marcasCorte }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const anioFinal = anio > 1700 ? anio : 1940;
  const anioBase = anioInicio && anioInicio > 1700 ? anioInicio : Math.max(1800, anioFinal - 28);
  const fCountEnd = Math.min(Math.round(fps * 1.4), Math.round(durFrames * 0.25));
  const anioMostrar = Math.round(
    safeInterp(frame, [0, fCountEnd], [anioBase, anioFinal], Easing.out(Easing.exp)),
  );
  const items = escenas.length > 0 ? escenas : [{ imgSrc: origSrc, titulo: titular, cita: '' }];
  const rangos = useMemo(
    () => calcularRangosCortes(durFrames, fps, items.length, marcasCorte),
    [durFrames, fps, items.length, marcasCorte],
  );
  let idx = rangos.findIndex((r) => frame >= r.start && frame < r.end);
  if (idx < 0) idx = items.length - 1;
  const r = rangos[idx];
  const fLoc = frame - r.start;
  const durLoc = Math.max(2, r.end - r.start);
  const esc = items[idx];

  const whipBlur = idx > 0 ? safeInterp(fLoc, [0, 5], [6, 0]) : 0;
  const slideY = idx > 0 ? safeInterp(fLoc, [0, 7], [46, 0], Easing.out(Easing.cubic)) : 0;

  return (
    <div
      style={{
        position: 'absolute',
        top: STAGE_TOP,
        left: SAFE_LEFT,
        right: SAFE_RIGHT,
        height: STAGE_H,
        display: 'flex',
        flexDirection: 'column',
        gap: 18,
      }}
    >
      {/* Odómetro mecánico superior */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          backgroundColor: '#140C09',
          borderRadius: 12,
          border: '2px solid #D4AF37',
          padding: '14px 26px',
          boxShadow: '0 14px 36px rgba(0,0,0,0.72)',
        }}
      >
        <div>
          <div style={{ fontFamily: SANS_STACK, fontSize: 13, letterSpacing: 2.2, color: '#D4AF37', fontWeight: 800 }}>
            LÍNEA DEL TIEMPO
          </div>
          <div style={{ fontFamily: SANS_STACK, fontSize: 17, color: '#DFD5C5', fontWeight: 700, marginTop: 2 }}>
            {periodico} {fechaDoc ? `· ${fechaDoc}` : ''}
          </div>
        </div>
        <div
          style={{
            fontFamily: SERIF_STACK,
            fontSize: 66,
            fontWeight: 900,
            color: '#FBF5EA',
            letterSpacing: 3,
            lineHeight: 1,
            fontVariantNumeric: 'tabular-nums',
          }}
        >
          {anioMostrar}
        </div>
      </div>

      {/* Carrusel vertical rápido con whip corto */}
      <div
        style={{
          flex: 1,
          backgroundColor: '#F3EBDC',
          borderRadius: 12,
          border: '2px solid #8C7369',
          padding: 16,
          display: 'flex',
          flexDirection: 'column',
          gap: 12,
          overflow: 'hidden',
          boxShadow: '0 24px 58px rgba(0,0,0,0.78)',
          transform: `translateY(${slideY}px)`,
          filter: whipBlur > 0.2 ? `blur(${whipBlur.toFixed(1)}px)` : undefined,
        }}
      >
        <div style={{ flex: 1, overflow: 'hidden', borderRadius: 6, backgroundColor: '#1D1510' }}>
          <Img
            src={staticFile(esc.imgSrc || origSrc)}
            style={{
              width: '100%',
              height: '100%',
              objectFit: 'contain',
              transform: `scale(${safeInterp(fLoc, [0, durLoc], [1.02, 1.09])})`,
            }}
          />
        </div>
        <div style={{ fontFamily: SERIF_STACK, fontSize: 26, fontWeight: 800, color: '#211B18', lineHeight: 1.18 }}>
          {esc.titulo || titular}
        </div>
        <TexturaPapelRapida opacity={0.08} />
      </div>
    </div>
  );
};

// =============================================================================
// SUBTÍTULOS CINÉTICOS PALABRA A PALABRA (con fallback limpio SRT)
// =============================================================================
const SubtitulosBroadcast: React.FC<{
  palabras?: PalabraLab[];
  subtitulos: SubtituloLab[];
  tSec: number;
  esClaro: boolean;
}> = ({ palabras, subtitulos, tSec, esClaro }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const gruposPal = useMemo(() => agruparPalabras(palabras || [], 4), [palabras]);
  const usarPalabras = Boolean(palabras && palabras.length > 0);
  const bloqueActivo = usarPalabras
    ? gruposPal.find((g) => tSec >= g.start - 0.04 && tSec <= g.end + 0.08)
    : (subtitulos || []).find((s) => tSec >= s.start && tSec <= s.end);

  if (!bloqueActivo) return null;

  const palabrasDelBloque = usarPalabras
    ? (palabras || []).filter((w) => w.start >= bloqueActivo.start - 0.04 && w.end <= bloqueActivo.end + 0.08)
    : [];

  return (
    <div
      style={{
        position: 'absolute',
        top: CAP_TOP,
        left: SAFE_LEFT,
        right: SAFE_RIGHT_RAIL,
        display: 'flex',
        justifyContent: 'center',
        zIndex: 30,
        pointerEvents: 'none',
      }}
    >
      <div
        style={{
          backgroundColor: esClaro ? 'rgba(255,255,255,0.95)' : 'rgba(18,12,9,0.90)',
          border: esClaro ? '1px solid #D5C7B0' : '1px solid rgba(212,175,55,0.34)',
          borderLeft: `5px solid ${esClaro ? '#8B1E1D' : '#D4AF37'}`,
          borderRadius: 8,
          padding: '11px 20px',
          fontFamily: SANS_STACK,
          fontSize: 32,
          fontWeight: 800,
          color: esClaro ? '#1A1412' : '#F8F2E7',
          textAlign: 'center',
          lineHeight: 1.24,
          boxShadow: '0 10px 26px rgba(0,0,0,0.42)',
        }}
      >
        {usarPalabras && palabrasDelBloque.length > 0 ? (
          palabrasDelBloque.map((w, i) => {
            const activa = tSec >= w.start - 0.03 && tSec <= w.end + 0.06;
            const popW = activa
              ? spring({
                  frame: Math.max(0, frame - Math.round(w.start * fps)),
                  fps,
                  config: { damping: 14, stiffness: 220 },
                })
              : 0;
            return (
              <span
                key={`${i}-${w.text}`}
                style={{
                  display: 'inline-block',
                  marginRight: 9,
                  color: activa ? (esClaro ? '#8B1E1D' : '#E8C55B') : undefined,
                  transform: activa ? `scale(${1 + 0.07 * popW})` : undefined,
                }}
              >
                {w.text}
              </span>
            );
          })
        ) : (
          bloqueActivo.text
        )}
      </div>
    </div>
  );
};

// =============================================================================
// OVERLAY OPCIONAL DE ZONAS SEGURAS (solo para auditoría visual QA)
// =============================================================================
const GuiaSafeZoneOverlay: React.FC = () => (
  <AbsoluteFill style={{ pointerEvents: 'none', zIndex: 99 }}>
    <div style={{ position: 'absolute', top: 0, left: 0, right: 0, height: 240, borderBottom: '2px dashed #FF4D4F', backgroundColor: 'rgba(255,77,79,0.09)' }} />
    <div style={{ position: 'absolute', bottom: 0, left: 0, right: 0, height: 550, borderTop: '2px dashed #FF4D4F', backgroundColor: 'rgba(255,77,79,0.09)' }} />
    <div style={{ position: 'absolute', top: 240, bottom: 550, left: 0, width: SAFE_LEFT, borderRight: '2px dashed #FAAD14' }} />
    <div style={{ position: 'absolute', top: 240, bottom: 550, right: 0, width: SAFE_RIGHT_RAIL, borderLeft: '2px dashed #FAAD14' }} />
  </AbsoluteFill>
);

// =============================================================================
// COMPONENTE PRINCIPAL: LAB EDITORIAL v2
// =============================================================================
export const LabEditorial: React.FC<LabEditorialProps> = (props) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const tSec = frame / fps;

  const estilo: EstiloLabEditorial = props.estilo || 'prensa_macro';
  const esClaro = estilo === 'dossier_citas';
  const esCierre = frame >= durationInFrames - Math.round(fps * 3.6);
  const sCta = spring({
    frame: Math.max(0, frame - (durationInFrames - Math.round(fps * 3.6))),
    fps,
    config: { damping: 14, stiffness: 160 },
  });

  const bgStyle: React.CSSProperties = esClaro
    ? { background: 'linear-gradient(160deg, #F5EFE4 0%, #EAE0CC 52%, #DDD1B8 100%)' }
    : estilo === 'comparativa_archivo' || estilo === 'expediente_censurado'
      ? { background: 'radial-gradient(circle at 50% 24%, #2B1312 0%, #160909 64%, #0B0404 100%)' }
      : estilo === 'cronologia_acelerada'
        ? { background: 'linear-gradient(180deg, #1E1712 0%, #140F0B 56%, #0C0906 100%)' }
        : estilo === 'duelo_titulares'
          ? { background: 'radial-gradient(circle at 50% 42%, #241916 0%, #140D0B 72%, #0A0605 100%)' }
          : estilo === 'cronica_3d'
            ? { background: 'linear-gradient(180deg, #1C120D 0%, #120A07 52%, #0D0705 100%)' }
            : { background: 'radial-gradient(circle at 50% 34%, #2E2019 0%, #19120E 65%, #100B09 100%)' };

  const escenas = props.escenas || [];
  const origAspect = props.origAspect || 0.74;
  const hookLabel = (props.hookTitulo || props.titular || '').trim();
  const ctaTxt = props.ctaTexto || 'Comenta «ARCHIVO» para el documento completo';

  return (
    <AbsoluteFill style={bgStyle}>
      {/* Grano ambiente sutil único en fondo */}
      <TexturaPapelRapida opacity={esClaro ? 0.06 : 0.05} oscuro={!esClaro} />

      {/* 1. LENGUAJE VISUAL REAL SEGÚN props.estilo */}
      <Sequence from={0} durationInFrames={durationInFrames}>
        {estilo === 'cronica_3d' ? (
          <EscenaCronica3DImmersiva
            origSrc={props.origSrc}
            origAspect={origAspect}
            escenas={escenas}
            fotoImgSrc={props.fotoRestauradaImgSrc}
            durFrames={durationInFrames}
            periodico={props.periodico}
            fechaDoc={props.fechaDoc}
            anio={props.anio}
            titular={props.titular}
            cajas={props.cajasResaltado || []}
            marcasCorte={props.marcasCorte}
          />
        ) : estilo === 'comparativa_archivo' ? (
          <EscenaExpedienteArchivo
            origSrc={props.origSrc}
            escenas={escenas}
            durFrames={durationInFrames}
            periodico={props.periodico}
            fechaDoc={props.fechaDoc}
            anio={props.anio}
            titular={props.titular}
            marcasCorte={props.marcasCorte}
          />
        ) : estilo === 'dossier_citas' ? (
          <EscenaDossierCitasClaro
            origSrc={props.origSrc}
            origAspect={origAspect}
            durFrames={durationInFrames}
            periodico={props.periodico}
            fechaDoc={props.fechaDoc}
            anio={props.anio}
            titular={props.titular}
            cajas={props.cajasResaltado || []}
            escenas={escenas}
          />
        ) : estilo === 'expediente_censurado' ? (
          <EscenaExpedienteCensurado
            origSrc={props.origSrc}
            origAspect={origAspect}
            durFrames={durationInFrames}
            periodico={props.periodico}
            fechaDoc={props.fechaDoc}
            anio={props.anio}
            titular={props.titular}
            cajas={props.cajasResaltado || []}
            escenas={escenas}
          />
        ) : estilo === 'duelo_titulares' ? (
          <EscenaDueloTitulares
            origSrc={props.origSrc}
            origAspect={origAspect}
            durFrames={durationInFrames}
            periodico={props.periodico}
            fechaDoc={props.fechaDoc}
            anio={props.anio}
            titular={props.titular}
            mitoTexto={props.mitoTexto}
            cajas={props.cajasResaltado || []}
            escenas={escenas}
          />
        ) : estilo === 'cronologia_acelerada' ? (
          <EscenaCronologiaAcelerada
            origSrc={props.origSrc}
            escenas={escenas}
            durFrames={durationInFrames}
            periodico={props.periodico}
            fechaDoc={props.fechaDoc}
            anio={props.anio}
            anioInicio={props.anioInicio}
            titular={props.titular}
            marcasCorte={props.marcasCorte}
          />
        ) : (
          <EscenaPrensaMacro
            origSrc={props.origSrc}
            origAspect={origAspect}
            fotoVideoSrc={props.fotoRestauradaVideoSrc}
            fotoImgSrc={props.fotoRestauradaImgSrc}
            fotoCaja={props.fotoCajaNorm}
            cajas={props.cajasResaltado || []}
            durFrames={durationInFrames}
            periodico={props.periodico}
            fechaDoc={props.fechaDoc}
            anio={props.anio}
            titular={props.titular}
            escenas={escenas}
            marcasCorte={props.marcasCorte}
          />
        )}
      </Sequence>

      {/* Viñeta oscura cinematográfica en modos oscuros */}
      {!esClaro ? (
        <AbsoluteFill
          style={{
            background:
              'radial-gradient(circle at 50% 42%, transparent 52%, rgba(8,5,4,0.68) 100%)',
            pointerEvents: 'none',
          }}
        />
      ) : null}

      {/* Barra de progreso en zona superior segura (jamás tapada por barra de audio IG) */}
      <div
        style={{
          position: 'absolute',
          top: MASTHEAD_TOP - 14,
          left: SAFE_LEFT,
          right: SAFE_RIGHT,
          height: 4,
          borderRadius: 99,
          backgroundColor: esClaro ? 'rgba(110,38,37,0.18)' : 'rgba(244,239,230,0.22)',
          overflow: 'hidden',
          zIndex: 25,
        }}
      >
        <div
          style={{
            width: `${Math.min(100, (frame / Math.max(1, durationInFrames - 1)) * 100)}%`,
            height: '100%',
            backgroundColor: esClaro ? '#8B1E1D' : '#D4AF37',
          }}
        />
      </div>

      {/* Cabecera editorial dentro de zona segura 9:16 + 3:4 perfil */}
      <div
        style={{
          position: 'absolute',
          top: MASTHEAD_TOP,
          left: SAFE_LEFT,
          right: props.logoSrc ? 166 : SAFE_RIGHT,
          pointerEvents: 'none',
          zIndex: 25,
        }}
      >
        <div
          style={{
            fontFamily: SANS_STACK,
            fontSize: 15,
            letterSpacing: 2.0,
            color: esClaro ? '#8B1E1D' : '#D4AF37',
            fontWeight: 800,
          }}
        >
          LAS CORRELATIVAS MURCIANAS · {props.periodico.toUpperCase()} {props.fechaDoc ? `(${props.fechaDoc})` : ''}
        </div>
        <div
          style={{
            fontFamily: SERIF_STACK,
            fontSize: 27,
            fontWeight: 800,
            color: esClaro ? '#231D1A' : '#F6F0E5',
            marginTop: 4,
            lineHeight: 1.16,
          }}
        >
          {props.cofradia}
        </div>
      </div>

      {props.logoSrc ? (
        <div
          style={{
            position: 'absolute',
            top: MASTHEAD_TOP,
            right: SAFE_RIGHT,
            width: 78,
            height: 78,
            backgroundColor: '#F4EFE6',
            borderRadius: 10,
            padding: 5,
            border: '1px solid #8C7369',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            boxShadow: '0 6px 18px rgba(0,0,0,0.3)',
            zIndex: 25,
          }}
        >
          <Img src={staticFile(props.logoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
        </div>
      ) : null}

      {/* Gancho nítido en los primeros 2.2s */}
      {hookLabel ? <HookBannerInicial texto={hookLabel} anio={props.anio} esClaro={esClaro} /> : null}

      {/* CTA de cierre estrictamente dentro de la banda universal (<= 1248px) */}
      {esCierre ? (
        <div
          style={{
            position: 'absolute',
            top: CTA_TOP,
            left: SAFE_LEFT,
            right: SAFE_RIGHT,
            display: 'flex',
            justifyContent: 'center',
            zIndex: 40,
            transform: `translateY(${(1 - sCta) * 16}px) scale(${0.92 + 0.08 * sCta})`,
          }}
        >
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 12,
              backgroundColor: esClaro ? '#7B1E1C' : '#D4AF37',
              color: esClaro ? '#FBF7F0' : '#160E0A',
              padding: '12px 24px',
              borderRadius: 99,
              fontFamily: SANS_STACK,
              fontSize: 22,
              fontWeight: 900,
              boxShadow: '0 12px 30px rgba(0,0,0,0.48)',
            }}
          >
            {props.escudoSrc ? (
              <Img
                src={staticFile(props.escudoSrc)}
                style={{ width: 32, height: 32, objectFit: 'contain', borderRadius: 4 }}
              />
            ) : null}
            <span>{ctaTxt}</span>
          </div>
        </div>
      ) : null}

      {/* Subtítulos cinéticos palabra a palabra (o fallback SRT) */}
      <SubtitulosBroadcast
        palabras={props.palabras}
        subtitulos={props.subtitulos || []}
        tSec={tSec}
        esClaro={esClaro}
      />

      {props.mostrarGuiaSafeZone ? <GuiaSafeZoneOverlay /> : null}
    </AbsoluteFill>
  );
};