import React, { useMemo } from 'react';
import {
  AbsoluteFill,
  Easing,
  Img,
  Loop,
  OffthreadVideo,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import { noise2D } from '@remotion/noise';
import { evolvePath } from '@remotion/paths';
import { TransitionSeries, linearTiming } from '@remotion/transitions';
import { fade } from '@remotion/transitions/fade';
import { slide } from '@remotion/transitions/slide';
import { wipe } from '@remotion/transitions/wipe';
import rough from 'roughjs';

// =============================================================================
// TIPOS ESTRICTOS (cero `any`, 100% retrocompatible con Root.tsx)
// =============================================================================

export type SubtituloPlataforma = {
  start: number;
  end: number;
  text: string;
};

export type PalabraPlataforma = {
  start: number;
  end: number;
  text: string;
};

export type EscenaApoyoPlataforma = {
  imgSrc: string;
  titulo: string;
  cita?: string;
  videoSrc?: string;
};

export type CajaResaltadoPlataforma = {
  ymin: number;
  xmin: number;
  ymax: number;
  xmax: number;
  texto?: string;
};

export type PuntoMapaPlataforma = {
  nombre: string;
  x: number; // 0..1000 en coordenadas normalizadas del lienzo SVG
  y: number;
};

export type PlataformaVideoProps = {
  durationInFrames: number;
  cofradia: string;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  hookTitulo: string;
  preguntaDebate?: string;
  capituloLabel?: string;
  ctaTexto?: string;
  tunicaHex: string;
  acentoHex: string;
  fondoOscuroHex: string;
  logoSrc: string;
  escudoSrc: string;
  origSrc: string;
  origAspect?: number;
  escenas: EscenaApoyoPlataforma[];
  cajasResaltado?: CajaResaltadoPlataforma[];
  subtitulos: SubtituloPlataforma[];
  palabras?: PalabraPlataforma[];
  // Campos broadcast opcionales
  fotoRestauradaImgSrc?: string;
  fotoRestauradaVideoSrc?: string;
  videoClips?: string[];
  fotoCajaNorm?: CajaResaltadoPlataforma | null;
  mapaPuntos?: PuntoMapaPlataforma[];
  marcasCorte?: number[];
};

const SERIF_FONT =
  "'Playfair Display', 'EB Garamond', 'Libre Baskerville', Georgia, 'Times New Roman', serif";
const SANS_FONT =
  "'Inter', 'Helvetica Neue', Arial, system-ui, -apple-system, sans-serif";

// =============================================================================
// DEFAULTS VERIFICADOS
// =============================================================================

export const defaultFacebookMemoriaProps: PlataformaVideoProps = {
  durationInFrames: 900,
  cofradia: 'Semana Santa de Murcia',
  periodico: 'Hemeroteca de Murcia',
  fechaDoc: '1948',
  anio: 1948,
  titular: 'Documento Histórico de Murcia',
  hookTitulo: 'Un episodio olvidado de Murcia',
  preguntaDebate: '¿Lo recordabas o te lo contaron en casa?',
  ctaTexto: 'Comenta ARCHIVO y recibe la lámina',
  tunicaHex: '#6A1B1A',
  acentoHex: '#C8A35A',
  fondoOscuroHex: '#1B1512',
  logoSrc: '',
  escudoSrc: '',
  origSrc: '',
  origAspect: 0.74,
  escenas: [],
  cajasResaltado: [],
  subtitulos: [],
  palabras: [],
};

export const defaultTikTokHookProps: PlataformaVideoProps = {
  ...defaultFacebookMemoriaProps,
  hookTitulo: 'MURCIA 1948: DATO DE ARCHIVO',
  ctaTexto: 'Guárdalo · Enlace en bio',
};

export const defaultDocumentalYT16x9Props: PlataformaVideoProps = {
  ...defaultFacebookMemoriaProps,
  durationInFrames: 1800,
  capituloLabel: 'CAPÍTULO I · ARCHIVO DOCUMENTAL',
  ctaTexto: 'Suscríbete y consulta las fuentes en la descripción',
  origAspect: 1.4,
};

// =============================================================================
// HELPERS DETERMINISTAS
// =============================================================================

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
  return interpolate(val, sane, [...outRange], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing,
  });
}

function hexOrFallback(val: string | undefined, fb: string): string {
  const s = (val || '').trim();
  return /^#[0-9a-fA-F]{6}$/.test(s) ? s : fb;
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

function calcularPopBoxUnida(
  cajas: CajaResaltadoPlataforma[] | undefined,
): CajaResaltadoPlataforma | null {
  const validas = (cajas || []).filter(
    (c) =>
      Number.isFinite(c.xmin) &&
      Number.isFinite(c.xmax) &&
      Number.isFinite(c.ymin) &&
      Number.isFinite(c.ymax) &&
      c.xmax > c.xmin + 10 &&
      c.ymax > c.ymin + 8,
  );
  if (validas.length === 0) return null;
  const ordenadas = [...validas].sort((a, b) => a.ymin - b.ymin);
  const grupo: CajaResaltadoPlataforma[] = [ordenadas[0]];
  for (let i = 1; i < ordenadas.length && grupo.length < 4; i++) {
    if (ordenadas[i].ymin - grupo[grupo.length - 1].ymax <= 150) {
      grupo.push(ordenadas[i]);
    }
  }
  return {
    ymin: Math.max(0, Math.min(...grupo.map((g) => g.ymin)) - 40),
    xmin: Math.max(0, Math.min(...grupo.map((g) => g.xmin)) - 36),
    ymax: Math.min(1000, Math.max(...grupo.map((g) => g.ymax)) + 48),
    xmax: Math.min(1000, Math.max(...grupo.map((g) => g.xmax)) + 36),
  };
}

function agruparPalabras(palabras: PalabraPlataforma[], size = 4): SubtituloPlataforma[] {
  if (palabras.length === 0) return [];
  const grupos: SubtituloPlataforma[] = [];
  for (let i = 0; i < palabras.length; i += size) {
    const slice = palabras.slice(i, i + size);
    if (slice.length === 0) continue;
    grupos.push({
      start: slice[0].start,
      end: Math.max(slice[slice.length - 1].end, slice[0].start + 0.25),
      text: slice.map((w) => w.text).join(' '),
    });
  }
  return grupos;
}

function calcularDuracionesConTransitionSeries(
  durationInFrames: number,
  nBeats: number,
  transFramesDeseado = 10,
): { duraciones: number[]; transDur: number } {
  const k = Math.max(1, nBeats);
  if (k === 1) {
    return { duraciones: [Math.max(30, durationInFrames)], transDur: 0 };
  }
  const minPosible = Math.floor(durationInFrames / k);
  const transDur = Math.max(4, Math.min(transFramesDeseado, Math.floor(minPosible / 3)));
  const totalSolapado = durationInFrames + (k - 1) * transDur;
  const base = Math.floor(totalSolapado / k);
  const duraciones = Array.from({ length: k }, (_, i) =>
    i === k - 1 ? totalSolapado - base * (k - 1) : base,
  );
  return { duraciones, transDur };
}

function obtenerCitaPrincipal(props: PlataformaVideoProps): string {
  const cHit = (props.cajasResaltado || []).find((c) => (c.texto || '').trim().length >= 16);
  if (cHit && cHit.texto) return cHit.texto.trim().slice(0, 145);
  const eHit = (props.escenas || []).find((e) => (e.cita || '').trim().length >= 16);
  if (eHit && eHit.cita) {
    return eHit.cita.replace(/^[«"]+|[»"]+$/g, '').trim().slice(0, 145);
  }
  return props.titular.slice(0, 145);
}

// =============================================================================
// PRIMITIVAS VISUALES COMPARTIDAS (TEXTURA, ROUGHJS, VIDEO, MAPA MURCIA)
// =============================================================================

const TexturaGranoSutil: React.FC<{ oscuro?: boolean }> = ({ oscuro = true }) => (
  <div
    style={{
      position: 'absolute',
      inset: 0,
      pointerEvents: 'none',
      opacity: oscuro ? 0.055 : 0.07,
      backgroundImage: oscuro
        ? 'repeating-linear-gradient(0deg, rgba(255,244,225,0.08) 0px, rgba(255,244,225,0.08) 1px, transparent 1px, transparent 4px),' +
          'repeating-linear-gradient(90deg, rgba(0,0,0,0.22) 0px, rgba(0,0,0,0.22) 1px, transparent 1px, transparent 5px)'
        : 'repeating-linear-gradient(0deg, rgba(64,44,30,0.08) 0px, rgba(64,44,30,0.08) 1px, transparent 1px, transparent 4px)',
    }}
  />
);

const TrazosSubrayadoRough: React.FC<{
  cajas: CajaResaltadoPlataforma[];
  w: number;
  h: number;
  offsetX?: number;
  offsetY?: number;
  frame: number;
  fps: number;
  acentoHex: string;
  modo?: 'subrayado' | 'marco';
}> = ({ cajas, w, h, offsetX = 0, offsetY = 0, frame, fps, acentoHex, modo = 'subrayado' }) => {
  const rutas = useMemo(() => {
    if (cajas.length === 0 || w <= 0 || h <= 0) return [];
    const gen = rough.generator();
    return cajas.slice(0, 3).map((c, idx) => {
      const x = (Math.max(0, Math.min(1000, c.xmin)) / 1000) * w - offsetX;
      const y = (Math.max(0, Math.min(1000, c.ymin)) / 1000) * h - offsetY;
      const rw = Math.max(24, ((Math.min(1000, c.xmax) - Math.max(0, c.xmin)) / 1000) * w);
      const rh = Math.max(16, ((Math.min(1000, c.ymax) - Math.max(0, c.ymin)) / 1000) * h);
      const dr =
        modo === 'marco'
          ? gen.rectangle(x - 5, y - 4, rw + 10, rh + 8, {
              stroke: acentoHex,
              strokeWidth: 4,
              roughness: 1.35,
              seed: idx + 17,
            })
          : gen.line(x, y + rh * 0.58, x + rw, y + rh * 0.58, {
              stroke: acentoHex,
              strokeWidth: Math.max(10, Math.min(28, rh * 0.85)),
              roughness: 1.35,
              bowing: 0.65,
              seed: idx + 23,
            });
      return {
        paths: gen.toPaths(dr),
        len: modo === 'marco' ? 2 * (rw + rh) + 50 : rw + 40,
      };
    });
  }, [cajas, w, h, offsetX, offsetY, acentoHex, modo]);

  if (rutas.length === 0) return null;

  return (
    <svg
      width={w}
      height={h}
      viewBox={`0 0 ${w} ${h}`}
      style={{
        position: 'absolute',
        inset: 0,
        pointerEvents: 'none',
        mixBlendMode: modo === 'marco' ? 'normal' : 'multiply',
      }}
    >
      {rutas.map((it, i) => {
        const startF = Math.round(fps * (0.25 + i * 0.55));
        const p = safeInterp(
          frame,
          [startF, startF + Math.round(fps * 0.45)],
          [0, 1],
          Easing.out(Easing.cubic),
        );
        if (p <= 0.01) return null;
        return it.paths.map((seg, sIdx) => (
          <path
            key={`${i}-${sIdx}`}
            d={seg.d}
            stroke={seg.stroke || acentoHex}
            strokeWidth={seg.strokeWidth || 12}
            fill="none"
            strokeLinecap="round"
            opacity={modo === 'marco' ? 0.85 : 0.45}
            strokeDasharray={it.len}
            strokeDashoffset={it.len * (1 - p)}
          />
        ));
      })}
    </svg>
  );
};

const VisorMediaVivo: React.FC<{
  videoSrc?: string;
  imgSrc?: string;
  tituloFallback: string;
  subtituloFallback: string;
  tunicaHex: string;
  acentoHex: string;
  noiseSeed: string;
}> = ({
  videoSrc,
  imgSrc,
  tituloFallback,
  subtituloFallback,
  tunicaHex,
  acentoHex,
  noiseSeed,
}) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();

  const zoom = safeInterp(frame, [0, Math.max(2, durationInFrames)], [1.02, 1.11], Easing.inOut(Easing.sin));
  const nx = noise2D(`${noiseSeed}_x`, frame * 0.012, 0) * 10;
  const ny = noise2D(`${noiseSeed}_y`, 0, frame * 0.012) * 7;

  if (videoSrc) {
    const loopLen = 180;
    const fLoop = frame % loopLen;
    const zLoop = safeInterp(fLoop, [0, loopLen * 0.5, loopLen], [1.0, 1.035, 1.0]);
    return (
      <div style={{ position: 'relative', width: '100%', height: '100%', overflow: 'hidden', backgroundColor: '#120D0B' }}>
        <div style={{ width: '100%', height: '100%', transform: `scale(${zLoop}) translate3d(${nx * 0.4}px, ${ny * 0.4}px, 0)` }}>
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

  if (imgSrc) {
    return (
      <div style={{ position: 'relative', width: '100%', height: '100%', overflow: 'hidden', backgroundColor: '#1A1310' }}>
        <Img
          src={staticFile(imgSrc)}
          style={{
            width: '100%',
            height: '100%',
            objectFit: 'contain',
            transform: `translate3d(${nx}px, ${ny}px, 0) scale(${zoom})`,
            filter: 'contrast(1.07) sepia(0.08)',
          }}
        />
      </div>
    );
  }

  return (
    <div
      style={{
        width: '100%',
        height: '100%',
        backgroundColor: '#EFE6D5',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        padding: 42,
        textAlign: 'center',
      }}
    >
      <div style={{ fontFamily: SANS_FONT, fontSize: 22, fontWeight: 800, color: tunicaHex, letterSpacing: 1.6 }}>
        {subtituloFallback}
      </div>
      <div style={{ fontFamily: SERIF_FONT, fontSize: 42, fontWeight: 800, color: '#221A15', marginTop: 14, lineHeight: 1.18 }}>
        {tituloFallback}
      </div>
      <div style={{ width: 96, height: 4, backgroundColor: acentoHex, marginTop: 22 }} />
    </div>
  );
};

const EscenaLupaPopOutDocumento: React.FC<{
  origSrc: string;
  origAspect: number;
  cajas: CajaResaltadoPlataforma[];
  boxW: number;
  boxH: number;
  acentoHex: string;
  tunicaHex: string;
}> = ({ origSrc, origAspect, cajas, boxW, boxH, acentoHex, tunicaHex }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();

  const popBox = useMemo(() => calcularPopBoxUnida(cajas), [cajas]);
  const docDim = calcularCajaContain(boxW - 24, boxH - 24, origAspect);
  const sPop = spring({ frame, fps, config: { damping: 15, stiffness: 118 } });

  if (!origSrc || !popBox) {
    return (
      <div
        style={{
          width: docDim.w + 16,
          height: docDim.h + 16,
          padding: 8,
          backgroundColor: '#EFE6D5',
          borderRadius: 10,
          border: `2px solid ${acentoHex}`,
          overflow: 'hidden',
          position: 'relative',
        }}
      >
        {origSrc ? (
          <Img
            src={staticFile(origSrc)}
            style={{
              width: docDim.w,
              height: docDim.h,
              objectFit: 'contain',
              transform: `scale(${safeInterp(frame, [0, Math.max(2, durationInFrames)], [1.0, 1.12])})`,
            }}
          />
        ) : null}
      </div>
    );
  }

  const pX = (popBox.xmin / 1000) * docDim.w;
  const pY = (popBox.ymin / 1000) * docDim.h;
  const pW = Math.max(150, ((popBox.xmax - popBox.xmin) / 1000) * docDim.w);
  const pH = Math.max(84, ((popBox.ymax - popBox.ymin) / 1000) * docDim.h);
  const targetScale = Math.min(2.15, Math.min((boxW - 36) / pW, (boxH - 36) / pH));
  const curScale = safeInterp(sPop, [0, 1], [1.0, Math.max(1.06, targetScale)]);
  const moveX = (docDim.w * 0.5 - (pX + pW * 0.5)) * sPop;
  const moveY = (docDim.h * 0.5 - (pY + pH * 0.5)) * sPop;
  const drift = safeInterp(frame, [0, Math.max(2, durationInFrames)], [1.0, 1.05]);

  return (
    <div style={{ position: 'relative', width: docDim.w, height: docDim.h }}>
      <div
        style={{
          width: docDim.w,
          height: docDim.h,
          backgroundColor: '#EFE6D5',
          borderRadius: 8,
          overflow: 'hidden',
          opacity: safeInterp(sPop, [0, 1], [1, 0.30]),
          filter: 'brightness(0.62) sepia(0.14)',
        }}
      >
        <Img src={staticFile(origSrc)} style={{ width: '100%', height: '100%', objectFit: 'contain' }} />
      </div>

      <div
        style={{
          position: 'absolute',
          top: pY,
          left: pX,
          width: pW,
          height: pH,
          overflow: 'hidden',
          backgroundColor: '#F6EEE0',
          borderRadius: 6,
          border: `3px solid ${tunicaHex}`,
          boxShadow: '0 28px 65px rgba(0,0,0,0.85)',
          transform: `translate3d(${moveX}px, ${moveY}px, 0) scale(${curScale * drift})`,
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
            filter: 'contrast(1.10) sepia(0.06)',
          }}
        />
        <TrazosSubrayadoRough
          cajas={cajas}
          w={docDim.w}
          h={docDim.h}
          offsetX={pX}
          offsetY={pY}
          frame={frame}
          fps={fps}
          acentoHex={acentoHex}
          modo="subrayado"
        />
      </div>
    </div>
  );
};

const MapaRutaMurciaAnimado: React.FC<{
  puntos?: PuntoMapaPlataforma[];
  cofradia: string;
  acentoHex: string;
  tunicaHex: string;
  widthPx: number;
  heightPx: number;
}> = ({ puntos, cofradia, acentoHex, tunicaHex, widthPx, heightPx }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();

  const nodos: PuntoMapaPlataforma[] = useMemo(() => {
    if (puntos && puntos.length >= 2) return puntos.slice(0, 5);
    return [
      { nombre: 'San Nicolás', x: 240, y: 420 },
      { nombre: 'Igl. de Jesús', x: 210, y: 310 },
      { nombre: 'San Pedro', x: 430, y: 455 },
      { nombre: 'Catedral · Belluga', x: 640, y: 485 },
      { nombre: 'Puente Viejo · Carmen', x: 540, y: 635 },
    ];
  }, [puntos]);

  const pathRuta = useMemo(() => {
    if (nodos.length < 2) return '';
    return nodos.map((pt, i) => `${i === 0 ? 'M' : 'L'} ${pt.x} ${pt.y}`).join(' ');
  }, [nodos]);

  const pathMuralla = 'M 180 265 L 480 235 L 785 335 L 800 545 L 540 570 L 210 500 Z';
  const pathSegura = 'M 40 610 Q 340 570 550 585 T 960 565';

  const evoRuta = evolvePath(
    safeInterp(frame, [Math.round(fps * 0.35), Math.max(Math.round(fps * 1.2), Math.round(durationInFrames * 0.78))], [0, 1], Easing.inOut(Easing.cubic)),
    pathRuta,
  );
  const evoMuralla = evolvePath(
    safeInterp(frame, [0, Math.round(fps * 0.8)], [0, 1], Easing.out(Easing.cubic)),
    pathMuralla,
  );
  const zoomMap = safeInterp(frame, [0, Math.max(2, durationInFrames)], [1.0, 1.07]);

  return (
    <div
      style={{
        width: widthPx,
        height: heightPx,
        backgroundColor: '#F2E7D2',
        borderRadius: 14,
        border: `3px solid ${acentoHex}`,
        boxShadow: '0 24px 60px rgba(0,0,0,0.72)',
        overflow: 'hidden',
        position: 'relative',
      }}
    >
      <svg
        width="100%"
        height="100%"
        viewBox="0 0 1000 720"
        style={{ transform: `scale(${zoomMap})`, transformOrigin: 'center center' }}
      >
        <rect x="0" y="0" width="1000" height="720" fill="#EFE4CC" />
        <rect x="18" y="18" width="964" height="684" fill="none" stroke="#8C7369" strokeWidth="2.5" />
        {/* Cuadrícula cartográfica s. XVIII */}
        {[200, 400, 600, 800].map((gx) => (
          <line key={`gx-${gx}`} x1={gx} y1="18" x2={gx} y2="702" stroke="rgba(110,82,54,0.12)" strokeWidth="1" />
        ))}
        {[180, 360, 540].map((gy) => (
          <line key={`gy-${gy}`} x1="18" y1={gy} x2="982" y2={gy} stroke="rgba(110,82,54,0.12)" strokeWidth="1" />
        ))}

        {/* Río Segura */}
        <path d={pathSegura} fill="none" stroke="#6E9BBC" strokeWidth="18" strokeLinecap="round" opacity="0.65" />
        <text x="740" y="612" fontFamily={SERIF_FONT} fontSize="22" fontStyle="italic" fill="#365A75">
          Río Segura
        </text>

        {/* Recinto muralla s. XVIII dibujado con evolvePath */}
        <path
          d={pathMuralla}
          fill="rgba(196,174,140,0.22)"
          stroke="#6E5242"
          strokeWidth="3.5"
          strokeDasharray={evoMuralla.strokeDasharray}
          strokeDashoffset={evoMuralla.strokeDashoffset}
        />

        {/* Ruta animada entre hitos */}
        {pathRuta ? (
          <path
            d={pathRuta}
            fill="none"
            stroke={tunicaHex}
            strokeWidth="7"
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeDasharray={evoRuta.strokeDasharray}
            strokeDashoffset={evoRuta.strokeDashoffset}
          />
        ) : null}

        {/* Nodos con aparición secuencial */}
        {nodos.map((pt, idx) => {
          const fPop = Math.round((idx / Math.max(1, nodos.length)) * durationInFrames * 0.68);
          const sc = spring({ frame: Math.max(0, frame - fPop), fps, config: { damping: 12, stiffness: 170 } });
          return (
            <g key={pt.nombre} transform={`translate(${pt.x}, ${pt.y}) scale(${sc})`}>
              <circle r="22" fill={acentoHex} opacity="0.28" />
              <circle r="11" fill={tunicaHex} stroke="#FBF6ED" strokeWidth="3" />
              <rect x="-105" y="-44" width="210" height="28" rx="5" fill="#1C1411" opacity="0.90" />
              <text
                x="0"
                y="-25"
                textAnchor="middle"
                fontFamily={SANS_FONT}
                fontSize="15"
                fontWeight="bold"
                fill="#F7F1E5"
              >
                {pt.nombre}
              </text>
            </g>
          );
        })}
      </svg>

      {/* Cartela histórica */}
      <div
        style={{
          position: 'absolute',
          top: 26,
          left: 28,
          backgroundColor: 'rgba(24,16,13,0.92)',
          border: `2px solid ${acentoHex}`,
          borderRadius: 8,
          padding: '8px 18px',
        }}
      >
        <div style={{ fontFamily: SANS_FONT, fontSize: 13, fontWeight: 800, color: acentoHex, letterSpacing: 1.8 }}>
          CARTOGRAFÍA DE MURCIA CAPITAL
        </div>
        <div style={{ fontFamily: SERIF_FONT, fontSize: 22, fontWeight: 800, color: '#F7F1E5' }}>
          {cofradia}
        </div>
      </div>
    </div>
  );
};

// =============================================================================
// 1. COMPOSICIÓN NATIVA FACEBOOK (35-65+ MURCIA, 1080x1920)
// =============================================================================

export const FacebookMemoria: React.FC<PlataformaVideoProps> = (props) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const tSec = frame / fps;

  const tunica = hexOrFallback(props.tunicaHex, '#6A1B1A');
  const acento = hexOrFallback(props.acentoHex, '#C8A35A');
  const fondo = hexOrFallback(props.fondoOscuroHex, '#1B1512');
  const origAspect = props.origAspect || 0.74;
  const popBox = useMemo(() => calcularPopBoxUnida(props.cajasResaltado), [props.cajasResaltado]);

  type BeatFB =
    | { tipo: 'doc'; titulo: string }
    | { tipo: 'lupa' }
    | { tipo: 'media'; imgSrc: string; videoSrc?: string; titulo: string }
    | { tipo: 'mapa' };

  const beats = useMemo<BeatFB[]>(() => {
    const out: BeatFB[] = [{ tipo: 'doc', titulo: props.titular }];
    if (popBox && props.origSrc) out.push({ tipo: 'lupa' });
    const vid0 = props.fotoRestauradaVideoSrc || (props.videoClips && props.videoClips[0]) || '';
    const img0 = props.fotoRestauradaImgSrc || (props.escenas[0] ? props.escenas[0].imgSrc : '');
    if (vid0 || img0) {
      out.push({
        tipo: 'media',
        imgSrc: img0,
        videoSrc: vid0 || undefined,
        titulo: props.escenas[0]?.titulo || props.titular,
      });
    }
    for (const esc of props.escenas.slice(img0 ? 1 : 0, 3)) {
      if (esc.imgSrc || esc.videoSrc) {
        out.push({ tipo: 'media', imgSrc: esc.imgSrc, videoSrc: esc.videoSrc, titulo: esc.titulo });
      }
    }
    if (out.length < 3) out.push({ tipo: 'mapa' });
    return out;
  }, [popBox, props.origSrc, props.titular, props.fotoRestauradaVideoSrc, props.fotoRestauradaImgSrc, props.videoClips, props.escenas]);

  const { duraciones, transDur } = calcularDuracionesConTransitionSeries(durationInFrames, beats.length, 10);
  const esCierre = frame >= durationInFrames - Math.round(fps * 4.2);
  const sCierre = spring({
    frame: Math.max(0, frame - (durationInFrames - Math.round(fps * 4.2))),
    fps,
    config: { damping: 14, stiffness: 130 },
  });
  const subActivo = (props.subtitulos || []).find((s) => tSec >= s.start && tSec <= s.end);
  const stageW = 952;
  const stageH = 760;
  const docDim = calcularCajaContain(stageW - 36, stageH - 36, origAspect);

  return (
    <AbsoluteFill
      style={{
        background: `radial-gradient(circle at 50% 24%, ${tunica} 0%, ${fondo} 58%, #0E0B0A 100%)`,
      }}
    >
      <TexturaGranoSutil oscuro />

      {/* Banda superior con identidad de cofradía */}
      <div
        style={{
          position: 'absolute',
          top: 236,
          left: 64,
          right: 64,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          borderBottom: `3px solid ${acento}`,
          paddingBottom: 14,
          zIndex: 20,
        }}
      >
        <div style={{ flex: 1, paddingRight: 18 }}>
          <div style={{ fontFamily: SANS_FONT, fontSize: 18, fontWeight: 800, letterSpacing: 2, color: acento }}>
            MEMORIA DE MURCIA · {props.fechaDoc.toUpperCase()}
          </div>
          <div style={{ fontFamily: SERIF_FONT, fontSize: 34, fontWeight: 800, color: '#F7F2E8', marginTop: 4, lineHeight: 1.15 }}>
            {props.cofradia}
          </div>
        </div>
        {props.logoSrc ? (
          <div
            style={{
              width: 84,
              height: 84,
              borderRadius: 12,
              backgroundColor: '#F6F0E6',
              border: `2px solid ${acento}`,
              padding: 6,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            <Img src={staticFile(props.logoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
          </div>
        ) : null}
      </div>

      {/* Escenario principal con TransitionSeries */}
      <div
        style={{
          position: 'absolute',
          top: 392,
          left: 64,
          width: stageW,
          height: stageH,
          borderRadius: 16,
          backgroundColor: '#EFE6D5',
          border: `3px solid ${acento}`,
          boxShadow: '0 28px 65px rgba(0,0,0,0.72)',
          overflow: 'hidden',
        }}
      >
        <TransitionSeries>
          {beats.map((b, i) => {
            const dBeat = duraciones[i];
            return (
              <React.Fragment key={`fb-beat-${i}`}>
                <TransitionSeries.Sequence durationInFrames={dBeat}>
                  <AbsoluteFill style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 18 }}>
                    {b.tipo === 'lupa' ? (
                      <EscenaLupaPopOutDocumento
                        origSrc={props.origSrc}
                        origAspect={origAspect}
                        cajas={props.cajasResaltado || []}
                        boxW={stageW - 36}
                        boxH={stageH - 36}
                        acentoHex={acento}
                        tunicaHex={tunica}
                      />
                    ) : b.tipo === 'mapa' ? (
                      <MapaRutaMurciaAnimado
                        puntos={props.mapaPuntos}
                        cofradia={props.cofradia}
                        acentoHex={acento}
                        tunicaHex={tunica}
                        widthPx={stageW - 36}
                        heightPx={stageH - 36}
                      />
                    ) : b.tipo === 'media' ? (
                      <VisorMediaVivo
                        videoSrc={b.videoSrc}
                        imgSrc={b.imgSrc}
                        tituloFallback={b.titulo}
                        subtituloFallback={`${props.periodico} (${props.fechaDoc})`}
                        tunicaHex={tunica}
                        acentoHex={acento}
                        noiseSeed={`fb_${i}`}
                      />
                    ) : (
                      <div style={{ position: 'relative', width: docDim.w, height: docDim.h }}>
                        <VisorMediaVivo
                          imgSrc={props.origSrc}
                          tituloFallback={props.titular}
                          subtituloFallback={`${props.periodico} (${props.fechaDoc})`}
                          tunicaHex={tunica}
                          acentoHex={acento}
                          noiseSeed="fb_doc0"
                        />
                        {props.origSrc && (props.cajasResaltado || []).length > 0 ? (
                          <TrazosSubrayadoRough
                            cajas={props.cajasResaltado || []}
                            w={docDim.w}
                            h={docDim.h}
                            frame={frame}
                            fps={fps}
                            acentoHex={tunica}
                            modo="marco"
                          />
                        ) : null}
                      </div>
                    )}
                  </AbsoluteFill>
                </TransitionSeries.Sequence>
                {i < beats.length - 1 ? (
                  <TransitionSeries.Transition
                    presentation={i % 2 === 0 ? fade() : slide({ direction: 'from-right' })}
                    timing={linearTiming({ durationInFrames: transDur })}
                  />
                ) : null}
              </React.Fragment>
            );
          })}
        </TransitionSeries>

        {props.escudoSrc ? (
          <div
            style={{
              position: 'absolute',
              bottom: 20,
              left: 20,
              width: 78,
              height: 78,
              borderRadius: 10,
              backgroundColor: 'rgba(247,242,232,0.95)',
              border: `2px solid ${acento}`,
              padding: 6,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              zIndex: 25,
            }}
          >
            <Img src={staticFile(props.escudoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
          </div>
        ) : null}

        {props.anio > 1600 ? (
          <div
            style={{
              position: 'absolute',
              top: 20,
              right: 20,
              backgroundColor: tunica,
              color: '#FAF5EC',
              border: `2px solid ${acento}`,
              padding: '6px 18px',
              borderRadius: 8,
              fontFamily: SERIF_FONT,
              fontSize: 32,
              fontWeight: 900,
              zIndex: 25,
            }}
          >
            {props.anio}
          </div>
        ) : null}
      </div>

      {/* Subtítulo grande y sereno */}
      {subActivo ? (
        <div
          style={{
            position: 'absolute',
            top: 1185,
            left: 64,
            right: 64,
            display: 'flex',
            justifyContent: 'center',
            zIndex: 30,
          }}
        >
          <div
            style={{
              backgroundColor: 'rgba(16,12,10,0.92)',
              border: `2px solid ${acento}`,
              borderRadius: 12,
              padding: '16px 26px',
              color: '#FAF6EE',
              fontFamily: SERIF_FONT,
              fontSize: 35,
              fontWeight: 700,
              lineHeight: 1.28,
              textAlign: 'center',
              boxShadow: '0 12px 30px rgba(0,0,0,0.55)',
            }}
          >
            {subActivo.text}
          </div>
        </div>
      ) : null}

      {/* Pregunta de debate y CTA */}
      {esCierre ? (
        <div
          style={{
            position: 'absolute',
            top: 1380,
            left: 64,
            right: 64,
            transform: `translateY(${(1 - sCierre) * 20}px)`,
            backgroundColor: '#F5EFE4',
            borderLeft: `10px solid ${tunica}`,
            borderRadius: 12,
            padding: '18px 24px',
            boxShadow: '0 14px 36px rgba(0,0,0,0.5)',
            zIndex: 35,
          }}
        >
          <div style={{ fontFamily: SERIF_FONT, fontSize: 30, fontWeight: 800, color: '#1F1814' }}>
            {props.preguntaDebate || '¿Lo recordabas tú o te hablaron de ello en casa?'}
          </div>
          <div style={{ fontFamily: SANS_FONT, fontSize: 22, fontWeight: 800, color: tunica, marginTop: 8 }}>
            {props.ctaTexto || 'Comenta ARCHIVO para recibir la lámina completa'}
          </div>
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

// =============================================================================
// 2. COMPOSICIÓN NATIVA TIKTOK (HOOK 0-1.5s + CORTES 2.8s + LUPA + MAPA + VIDEO)
// =============================================================================

export const TikTokArchivoHook: React.FC<PlataformaVideoProps> = (props) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const tSec = frame / fps;

  const tunica = hexOrFallback(props.tunicaHex, '#6A1B1A');
  const acento = hexOrFallback(props.acentoHex, '#D4B062');
  const fondo = hexOrFallback(props.fondoOscuroHex, '#120E0C');
  const origAspect = props.origAspect || 0.74;
  const popBox = useMemo(() => calcularPopBoxUnida(props.cajasResaltado), [props.cajasResaltado]);

  type BeatTK =
    | { tipo: 'doc' }
    | { tipo: 'lupa' }
    | { tipo: 'media'; imgSrc: string; videoSrc?: string; titulo: string }
    | { tipo: 'mapa' };

  const beats = useMemo<BeatTK[]>(() => {
    const out: BeatTK[] = [{ tipo: 'doc' }];
    if (popBox && props.origSrc) out.push({ tipo: 'lupa' });
    const vid0 = props.fotoRestauradaVideoSrc || (props.videoClips && props.videoClips[0]) || '';
    const img0 = props.fotoRestauradaImgSrc || (props.escenas[0] ? props.escenas[0].imgSrc : '');
    if (vid0 || img0) {
      out.push({
        tipo: 'media',
        imgSrc: img0,
        videoSrc: vid0 || undefined,
        titulo: props.escenas[0]?.titulo || props.titular,
      });
    }
    for (const esc of props.escenas.slice(img0 ? 1 : 0, 4)) {
      if (esc.imgSrc || esc.videoSrc) {
        out.push({ tipo: 'media', imgSrc: esc.imgSrc, videoSrc: esc.videoSrc, titulo: esc.titulo });
      }
    }
    if (out.length < 4) out.push({ tipo: 'mapa' });
    return out;
  }, [popBox, props.origSrc, props.fotoRestauradaVideoSrc, props.fotoRestauradaImgSrc, props.videoClips, props.escenas, props.titular]);

  const { duraciones, transDur } = calcularDuracionesConTransitionSeries(durationInFrames, beats.length, 8);
  const stageW = 840; // 1080 - 72 - 168 (safe-zone TikTok estricto)
  const stageH = 920;

  const hookEnd = Math.round(fps * 2.2);
  const sHook = spring({ frame, fps, config: { damping: 11, stiffness: 220 } });
  const progPct = Math.min(100, (frame / Math.max(1, durationInFrames - 1)) * 100);

  const gruposPal = useMemo(() => agruparPalabras(props.palabras || [], 3), [props.palabras]);
  const usarPal = Boolean(props.palabras && props.palabras.length > 0);
  const bloqueActivo = usarPal
    ? gruposPal.find((g) => tSec >= g.start - 0.04 && tSec <= g.end + 0.08)
    : (props.subtitulos || []).find((s) => tSec >= s.start && tSec <= s.end);
  const palabrasVisibles =
    usarPal && bloqueActivo
      ? (props.palabras || []).filter(
          (w) => w.start >= bloqueActivo.start - 0.04 && w.end <= bloqueActivo.end + 0.08,
        )
      : [];

  return (
    <AbsoluteFill style={{ backgroundColor: fondo }}>
      <TexturaGranoSutil oscuro />

      {/* Barra progreso superior segura */}
      <div
        style={{
          position: 'absolute',
          top: 205,
          left: 72,
          right: 168,
          height: 6,
          borderRadius: 99,
          backgroundColor: 'rgba(255,255,255,0.2)',
          overflow: 'hidden',
          zIndex: 25,
        }}
      >
        <div style={{ width: `${progPct}%`, height: '100%', backgroundColor: acento }} />
      </div>

      {/* Escenario principal TikTok con TransitionSeries */}
      <div
        style={{
          position: 'absolute',
          top: 230,
          left: 72,
          width: stageW,
          height: stageH,
          borderRadius: 18,
          overflow: 'hidden',
          border: `3px solid ${acento}`,
          backgroundColor: '#1E1713',
          boxShadow: '0 24px 60px rgba(0,0,0,0.8)',
        }}
      >
        <TransitionSeries>
          {beats.map((b, i) => (
            <React.Fragment key={`tk-beat-${i}`}>
              <TransitionSeries.Sequence durationInFrames={duraciones[i]}>
                <AbsoluteFill style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 14 }}>
                  {b.tipo === 'lupa' ? (
                    <EscenaLupaPopOutDocumento
                      origSrc={props.origSrc}
                      origAspect={origAspect}
                      cajas={props.cajasResaltado || []}
                      boxW={stageW - 28}
                      boxH={stageH - 28}
                      acentoHex={acento}
                      tunicaHex={tunica}
                    />
                  ) : b.tipo === 'mapa' ? (
                    <MapaRutaMurciaAnimado
                      puntos={props.mapaPuntos}
                      cofradia={props.cofradia}
                      acentoHex={acento}
                      tunicaHex={tunica}
                      widthPx={stageW - 28}
                      heightPx={stageH - 28}
                    />
                  ) : b.tipo === 'media' ? (
                    <VisorMediaVivo
                      videoSrc={b.videoSrc}
                      imgSrc={b.imgSrc}
                      tituloFallback={b.titulo}
                      subtituloFallback={props.cofradia}
                      tunicaHex={tunica}
                      acentoHex={acento}
                      noiseSeed={`tk_${i}`}
                    />
                  ) : (
                    <VisorMediaVivo
                      imgSrc={props.origSrc}
                      tituloFallback={props.titular}
                      subtituloFallback={`${props.periodico} · ${props.fechaDoc}`}
                      tunicaHex={tunica}
                      acentoHex={acento}
                      noiseSeed="tk_doc0"
                    />
                  )}
                </AbsoluteFill>
              </TransitionSeries.Sequence>
              {i < beats.length - 1 ? (
                <TransitionSeries.Transition
                  presentation={
                    i % 2 === 0
                      ? wipe({ direction: 'from-bottom' })
                      : slide({ direction: 'from-right' })
                  }
                  timing={linearTiming({ durationInFrames: transDur })}
                />
              ) : null}
            </React.Fragment>
          ))}
        </TransitionSeries>
      </div>

      {/* Logo + escudo discretos dentro de zona segura */}
      {props.logoSrc ? (
        <div
          style={{
            position: 'absolute',
            top: 248,
            right: 184,
            width: 64,
            height: 64,
            borderRadius: 10,
            backgroundColor: '#F6F0E6',
            padding: 4,
            border: `2px solid ${acento}`,
            zIndex: 30,
          }}
        >
          <Img src={staticFile(props.logoSrc)} style={{ width: '100%', height: '100%', objectFit: 'contain' }} />
        </div>
      ) : null}
      {props.escudoSrc ? (
        <div
          style={{
            position: 'absolute',
            top: 1068,
            left: 88,
            width: 62,
            height: 62,
            borderRadius: 10,
            backgroundColor: 'rgba(246,240,230,0.95)',
            padding: 4,
            border: `2px solid ${acento}`,
            zIndex: 30,
          }}
        >
          <Img src={staticFile(props.escudoSrc)} style={{ width: '100%', height: '100%', objectFit: 'contain' }} />
        </div>
      ) : null}

      {/* Hook explosivo 0 - 2.2s */}
      {frame <= hookEnd + 6 ? (
        <div
          style={{
            position: 'absolute',
            top: 256,
            left: 88,
            right: 260,
            transform: `scale(${0.86 + 0.14 * sHook})`,
            opacity: safeInterp(frame, [hookEnd - 6, hookEnd + 5], [1, 0]),
            backgroundColor: tunica,
            border: `2px solid ${acento}`,
            color: '#FFF9F0',
            padding: '12px 18px',
            borderRadius: 10,
            fontFamily: SANS_FONT,
            fontSize: 30,
            fontWeight: 900,
            textTransform: 'uppercase',
            lineHeight: 1.15,
            boxShadow: '0 14px 32px rgba(0,0,0,0.65)',
            zIndex: 35,
          }}
        >
          {(props.hookTitulo || props.titular).slice(0, 52)}
        </div>
      ) : null}

      {/* Subtítulos cinéticos palabra a palabra con pop */}
      {bloqueActivo ? (
        <div style={{ position: 'absolute', top: 1185, left: 72, right: 168, display: 'flex', justifyContent: 'center', zIndex: 30 }}>
          <div
            style={{
              backgroundColor: 'rgba(12,10,9,0.92)',
              borderLeft: `6px solid ${acento}`,
              borderRadius: 10,
              padding: '14px 20px',
              fontFamily: SANS_FONT,
              fontSize: 36,
              fontWeight: 900,
              color: '#FBF7F0',
              textAlign: 'center',
              lineHeight: 1.2,
              textTransform: 'uppercase',
            }}
          >
            {usarPal && palabrasVisibles.length > 0
              ? palabrasVisibles.map((w, i) => {
                  const activa = tSec >= w.start - 0.03 && tSec <= w.end + 0.05;
                  const popW = activa
                    ? spring({
                        frame: Math.max(0, frame - Math.round(w.start * fps)),
                        fps,
                        config: { damping: 14, stiffness: 230 },
                      })
                    : 0;
                  return (
                    <span
                      key={`${i}-${w.text}`}
                      style={{
                        display: 'inline-block',
                        marginRight: 10,
                        color: activa ? acento : '#FBF7F0',
                        transform: activa ? `scale(${1 + 0.08 * popW})` : undefined,
                      }}
                    >
                      {w.text}
                    </span>
                  );
                })
              : bloqueActivo.text}
          </div>
        </div>
      ) : null}

      {/* CTA compacto cierre */}
      {frame >= durationInFrames - Math.round(fps * 3.0) ? (
        <div
          style={{
            position: 'absolute',
            top: 1365,
            left: 72,
            right: 168,
            display: 'flex',
            justifyContent: 'center',
            zIndex: 35,
          }}
        >
          <div
            style={{
              backgroundColor: acento,
              color: '#140F0C',
              fontFamily: SANS_FONT,
              fontSize: 22,
              fontWeight: 900,
              padding: '10px 22px',
              borderRadius: 99,
            }}
          >
            {props.ctaTexto || 'Guarda este documento · Enlace en bio'}
          </div>
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

// =============================================================================
// 3. COMPOSICIÓN NATIVA YOUTUBE DOCUMENTAL 16:9 (1920x1080 YPP + TV TCL C855)
// =============================================================================

export const DocumentalYT16x9: React.FC<PlataformaVideoProps> = (props) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const tSec = frame / fps;

  const tunica = hexOrFallback(props.tunicaHex, '#6A1B1A');
  const acento = hexOrFallback(props.acentoHex, '#C8A35A');
  const fondo = hexOrFallback(props.fondoOscuroHex, '#14100E');
  const origAspect = props.origAspect || 1.35;
  const popBox = useMemo(() => calcularPopBoxUnida(props.cajasResaltado), [props.cajasResaltado]);
  const citaPrincipal = useMemo(() => obtenerCitaPrincipal(props), [props]);

  type BeatYT =
    | { tipo: 'portada_doc' }
    | { tipo: 'lupa_ocr' }
    | { tipo: 'clip_video'; videoSrc?: string; imgSrc?: string; titulo: string; cita?: string }
    | { tipo: 'mapa_murcia' }
    | { tipo: 'cierre_fuentes' };

  const beats = useMemo<BeatYT[]>(() => {
    const out: BeatYT[] = [{ tipo: 'portada_doc' }];
    if (popBox && props.origSrc) out.push({ tipo: 'lupa_ocr' });
    const vid0 = props.fotoRestauradaVideoSrc || (props.videoClips && props.videoClips[0]) || '';
    const img0 = props.fotoRestauradaImgSrc || (props.escenas[0] ? props.escenas[0].imgSrc : '');
    if (vid0 || img0) {
      out.push({
        tipo: 'clip_video',
        videoSrc: vid0 || undefined,
        imgSrc: img0,
        titulo: props.escenas[0]?.titulo || props.titular,
        cita: props.escenas[0]?.cita,
      });
    }
    for (const esc of props.escenas.slice(img0 ? 1 : 0, 3)) {
      if (esc.imgSrc || esc.videoSrc) {
        out.push({
          tipo: 'clip_video',
          videoSrc: esc.videoSrc,
          imgSrc: esc.imgSrc,
          titulo: esc.titulo,
          cita: esc.cita,
        });
      }
    }
    out.push({ tipo: 'mapa_murcia' });
    out.push({ tipo: 'cierre_fuentes' });
    return out;
  }, [popBox, props.origSrc, props.fotoRestauradaVideoSrc, props.fotoRestauradaImgSrc, props.videoClips, props.escenas, props.titular]);

  const { duraciones, transDur } = calcularDuracionesConTransitionSeries(durationInFrames, beats.length, 14);
  const subActivo = (props.subtitulos || []).find((s) => tSec >= s.start && tSec <= s.end);
  const progPct = Math.min(100, (frame / Math.max(1, durationInFrames - 1)) * 100);
  const leftStageW = 980;
  const stageH = 740;

  return (
    <AbsoluteFill
      style={{
        background: `linear-gradient(125deg, ${fondo} 0%, ${tunica} 115%)`,
      }}
    >
      <TexturaGranoSutil oscuro />

      <div
        style={{
          position: 'absolute',
          top: 54,
          left: 96,
          right: 96,
          bottom: 54,
          display: 'flex',
          flexDirection: 'column',
          justifyContent: 'space-between',
        }}
      >
        {/* Cabecera widescreen */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', borderBottom: `2px solid ${acento}`, paddingBottom: 14 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 18 }}>
            {props.escudoSrc ? (
              <div style={{ width: 60, height: 60, borderRadius: 8, backgroundColor: '#F6F0E6', padding: 5, border: `2px solid ${acento}` }}>
                <Img src={staticFile(props.escudoSrc)} style={{ width: '100%', height: '100%', objectFit: 'contain' }} />
              </div>
            ) : null}
            <div>
              <div style={{ fontFamily: SANS_FONT, fontSize: 16, fontWeight: 800, letterSpacing: 2.2, color: acento }}>
                {props.capituloLabel || `ARCHIVO DOCUMENTAL · ${props.periodico.toUpperCase()}`}
              </div>
              <div style={{ fontFamily: SERIF_FONT, fontSize: 30, fontWeight: 800, color: '#FAF5EC' }}>
                {props.cofradia} · {props.fechaDoc}
              </div>
            </div>
          </div>
          {props.logoSrc ? (
            <div style={{ width: 70, height: 70, borderRadius: 10, backgroundColor: '#F6F0E6', padding: 5, border: `2px solid ${acento}` }}>
              <Img src={staticFile(props.logoSrc)} style={{ width: '100%', height: '100%', objectFit: 'contain' }} />
            </div>
          ) : null}
        </div>

        {/* Escenario central 16:9 con TransitionSeries multi-plano */}
        <div style={{ position: 'relative', flex: 1, marginTop: 22, marginBottom: 18, overflow: 'hidden' }}>
          <TransitionSeries>
            {beats.map((b, i) => (
              <React.Fragment key={`yt-beat-${i}`}>
                <TransitionSeries.Sequence durationInFrames={duraciones[i]}>
                  <AbsoluteFill>
                    {b.tipo === 'mapa_murcia' ? (
                      <div style={{ display: 'flex', width: '100%', height: '100%', gap: 36, alignItems: 'center' }}>
                        <MapaRutaMurciaAnimado
                          puntos={props.mapaPuntos}
                          cofradia={props.cofradia}
                          acentoHex={acento}
                          tunicaHex={tunica}
                          widthPx={1040}
                          heightPx={stageH}
                        />
                        <div style={{ flex: 1 }}>
                          <div style={{ fontFamily: SANS_FONT, fontSize: 18, fontWeight: 800, color: acento, letterSpacing: 2 }}>
                            CONTEXTO GEOGRÁFICO
                          </div>
                          <div style={{ fontFamily: SERIF_FONT, fontSize: 44, fontWeight: 800, color: '#FAF5EC', marginTop: 12, lineHeight: 1.15 }}>
                            {props.cofradia} en la Murcia Histórica
                          </div>
                          <div style={{ fontFamily: SERIF_FONT, fontSize: 26, fontStyle: 'italic', color: '#E8DFD0', marginTop: 18, borderLeft: `5px solid ${acento}`, paddingLeft: 18, lineHeight: 1.38 }}>
                            «{citaPrincipal}»
                          </div>
                        </div>
                      </div>
                    ) : b.tipo === 'cierre_fuentes' ? (
                      <div
                        style={{
                          width: '100%',
                          height: '100%',
                          display: 'flex',
                          flexDirection: 'column',
                          alignItems: 'center',
                          justifyContent: 'center',
                          textAlign: 'center',
                          padding: '0 120px',
                        }}
                      >
                        <div style={{ fontFamily: SANS_FONT, fontSize: 20, fontWeight: 800, color: acento, letterSpacing: 2.5 }}>
                          FUENTE VERIFICADA · {props.periodico.toUpperCase()} ({props.fechaDoc})
                        </div>
                        <div style={{ fontFamily: SERIF_FONT, fontSize: 54, fontWeight: 800, color: '#FAF5EC', marginTop: 20, lineHeight: 1.2 }}>
                          «{citaPrincipal}»
                        </div>
                        <div
                          style={{
                            marginTop: 34,
                            backgroundColor: acento,
                            color: '#140F0C',
                            fontFamily: SANS_FONT,
                            fontSize: 24,
                            fontWeight: 900,
                            padding: '14px 32px',
                            borderRadius: 99,
                          }}
                        >
                          {props.ctaTexto || 'Suscríbete y consulta el expediente completo'}
                        </div>
                      </div>
                    ) : (
                      <div style={{ display: 'flex', width: '100%', height: '100%', gap: 38, alignItems: 'stretch' }}>
                        <div
                          style={{
                            flex: `0 0 ${leftStageW}px`,
                            borderRadius: 14,
                            backgroundColor: '#EFE6D5',
                            border: `3px solid ${acento}`,
                            padding: 16,
                            overflow: 'hidden',
                            boxShadow: '0 24px 60px rgba(0,0,0,0.65)',
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                          }}
                        >
                          {b.tipo === 'lupa_ocr' ? (
                            <EscenaLupaPopOutDocumento
                              origSrc={props.origSrc}
                              origAspect={origAspect}
                              cajas={props.cajasResaltado || []}
                              boxW={leftStageW - 32}
                              boxH={stageH - 32}
                              acentoHex={acento}
                              tunicaHex={tunica}
                            />
                          ) : b.tipo === 'clip_video' ? (
                            <VisorMediaVivo
                              videoSrc={b.videoSrc}
                              imgSrc={b.imgSrc}
                              tituloFallback={b.titulo}
                              subtituloFallback={props.periodico}
                              tunicaHex={tunica}
                              acentoHex={acento}
                              noiseSeed={`yt_${i}`}
                            />
                          ) : (
                            <VisorMediaVivo
                              imgSrc={props.origSrc}
                              tituloFallback={props.titular}
                              subtituloFallback={`${props.periodico} · ${props.fechaDoc}`}
                              tunicaHex={tunica}
                              acentoHex={acento}
                              noiseSeed="yt_portada"
                            />
                          )}
                        </div>

                        <div style={{ flex: 1, display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
                          {props.anio > 1600 ? (
                            <div style={{ fontFamily: SERIF_FONT, fontSize: 92, fontWeight: 900, color: acento, lineHeight: 1, marginBottom: 14 }}>
                              {props.anio}
                            </div>
                          ) : null}
                          <div style={{ fontFamily: SERIF_FONT, fontSize: 44, fontWeight: 800, color: '#FAF5EC', lineHeight: 1.18 }}>
                            {b.tipo === 'clip_video' ? b.titulo : props.titular}
                          </div>
                          <div
                            style={{
                              fontFamily: SERIF_FONT,
                              fontSize: 27,
                              fontStyle: 'italic',
                              color: '#E8DFD0',
                              marginTop: 22,
                              borderLeft: `5px solid ${acento}`,
                              paddingLeft: 20,
                              lineHeight: 1.35,
                            }}
                          >
                            {b.tipo === 'clip_video' && b.cita ? b.cita : `«${citaPrincipal}»`}
                          </div>
                          <div style={{ fontFamily: SANS_FONT, fontSize: 18, color: acento, fontWeight: 700, marginTop: 24, letterSpacing: 1.2 }}>
                            Fuente: {props.periodico} · {props.fechaDoc}
                          </div>
                        </div>
                      </div>
                    )}
                  </AbsoluteFill>
                </TransitionSeries.Sequence>
                {i < beats.length - 1 ? (
                  <TransitionSeries.Transition
                    presentation={
                      i % 3 === 0
                        ? wipe({ direction: 'from-left' })
                        : i % 3 === 1
                          ? slide({ direction: 'from-right' })
                          : fade()
                    }
                    timing={linearTiming({ durationInFrames: transDur })}
                  />
                ) : null}
              </React.Fragment>
            ))}
          </TransitionSeries>
        </div>

        {/* Subtítulo widescreen + barra de progreso */}
        <div>
          {subActivo ? (
            <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 14 }}>
              <div
                style={{
                  backgroundColor: 'rgba(10,8,7,0.88)',
                  border: `1px solid ${acento}`,
                  borderRadius: 8,
                  padding: '10px 26px',
                  fontFamily: SANS_FONT,
                  fontSize: 30,
                  fontWeight: 700,
                  color: '#FAF5EC',
                  textAlign: 'center',
                }}
              >
                {subActivo.text}
              </div>
            </div>
          ) : null}
          <div style={{ height: 5, backgroundColor: 'rgba(255,255,255,0.18)', borderRadius: 99, overflow: 'hidden' }}>
            <div style={{ width: `${progPct}%`, height: '100%', backgroundColor: acento }} />
          </div>
        </div>
      </div>
    </AbsoluteFill>
  );
};
