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
import { evolvePath } from '@remotion/paths';
import { TransitionSeries, linearTiming, springTiming } from '@remotion/transitions';
import { fade } from '@remotion/transitions/fade';
import { slide } from '@remotion/transitions/slide';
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
  x: number;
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
  fotoRestauradaImgSrc?: string;
  fotoRestauradaVideoSrc?: string;
  videoClips?: string[];
  fotoCajaNorm?: CajaResaltadoPlataforma | null;
  mapaPuntos?: PuntoMapaPlataforma[];
  marcasCorte?: number[];
  anioInicio?: number;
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
// HELPERS DETERMINISTAS (cero dependencias externas extra)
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

function pseudoNoise2D(seedStr: string, t: number): number {
  let h = 0;
  for (let i = 0; i < seedStr.length; i++) {
    h = (h * 31 + seedStr.charCodeAt(i)) | 0;
  }
  const f1 = ((Math.abs(h) % 100) + 1) * 0.01;
  const f2 = ((Math.abs(h >> 4) % 100) + 1) * 0.01;
  return (
    Math.sin(t * 1.7 + f1) * 0.55 +
    Math.sin(t * 3.3 + f2 * 2.1) * 0.3 +
    Math.cos(t * 0.85 + f1 * 1.5) * 0.15
  );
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
  const safeAspect = Math.max(0.45, Math.min(2.1, aspect || 0.74));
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
// PRIMITIVAS VISUALES BROADCAST v2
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

const ParticulasArchivoDorado: React.FC<{ color: string; count?: number }> = ({
  color,
  count = 16,
}) => {
  const frame = useCurrentFrame();
  const particulas = useMemo(
    () =>
      Array.from({ length: count }, (_, i) => ({
        x: ((i * 67 + 19) % 100),
        y0: ((i * 43 + 7) % 100),
        size: 3 + (i % 4),
        speed: 0.04 + (i % 5) * 0.014,
        op: 0.14 + (i % 4) * 0.07,
      })),
    [count],
  );
  return (
    <AbsoluteFill style={{ pointerEvents: 'none', overflow: 'hidden' }}>
      {particulas.map((p, idx) => {
        const y = (p.y0 - frame * p.speed) % 100;
        const yPos = y < 0 ? y + 100 : y;
        const driftX = Math.sin(frame * 0.025 + idx) * 1.6;
        return (
          <div
            key={`pt-${idx}`}
            style={{
              position: 'absolute',
              left: `${p.x + driftX}%`,
              top: `${yPos}%`,
              width: p.size,
              height: p.size,
              borderRadius: 99,
              backgroundColor: color,
              opacity: p.op,
              boxShadow: `0 0 ${p.size * 3}px ${color}`,
            }}
          />
        );
      })}
    </AbsoluteFill>
  );
};

const FondoAtmosfericoImagen: React.FC<{ imgSrc: string; tinteHex: string }> = ({
  imgSrc,
  tinteHex,
}) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const scaleBg = safeInterp(frame, [0, Math.max(2, durationInFrames)], [1.14, 1.24], Easing.inOut(Easing.sin));
  if (!imgSrc) return null;
  return (
    <AbsoluteFill style={{ overflow: 'hidden', pointerEvents: 'none' }}>
      <Img
        src={staticFile(imgSrc)}
        style={{
          width: '100%',
          height: '100%',
          objectFit: 'cover',
          filter: 'blur(36px) saturate(0.62) brightness(0.32)',
          transform: `scale(${scaleBg})`,
        }}
      />
      <div
        style={{
          position: 'absolute',
          inset: 0,
          background: `radial-gradient(circle at 50% 35%, rgba(0,0,0,0.08) 0%, ${tinteHex}D6 72%, rgba(8,5,4,0.94) 100%)`,
        }}
      />
    </AbsoluteFill>
  );
};

const DestelloTransicionArchivo: React.FC<{
  duraciones: number[];
  transDur: number;
  color: string;
}> = ({ duraciones, transDur, color }) => {
  const frame = useCurrentFrame();
  let cursor = 0;
  let intensidad = 0;
  for (let i = 0; i < duraciones.length - 1; i++) {
    cursor += duraciones[i] - transDur;
    const dist = Math.abs(frame - cursor);
    if (dist <= 9) {
      intensidad = Math.max(intensidad, (1 - dist / 9) * 0.24);
    }
  }
  if (intensidad <= 0.01) return null;
  return (
    <AbsoluteFill
      style={{
        pointerEvents: 'none',
        zIndex: 50,
        background: `radial-gradient(circle at 50% 50%, ${color} 0%, transparent 72%)`,
        opacity: intensidad,
        mixBlendMode: 'screen',
      }}
    />
  );
};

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
            opacity={modo === 'marco' ? 0.88 : 0.46}
            strokeDasharray={it.len}
            strokeDashoffset={it.len * (1 - p)}
          />
        ));
      })}
    </svg>
  );
};

// Encuadre profesional: vídeo llena plano; foto usa fondo atmosférico + pieza completa sin recortar esculturas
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

  const zoom = safeInterp(frame, [0, Math.max(2, durationInFrames)], [1.0, 1.08], Easing.inOut(Easing.sin));
  const nx = pseudoNoise2D(`${noiseSeed}_x`, frame * 0.04) * 7;
  const ny = pseudoNoise2D(`${noiseSeed}_y`, frame * 0.04) * 5;

  if (videoSrc) {
    const loopLen = 180;
    const fLoop = frame % loopLen;
    const zLoop = safeInterp(fLoop, [0, loopLen * 0.5, loopLen], [1.0, 1.035, 1.0]);
    return (
      <div style={{ position: 'relative', width: '100%', height: '100%', overflow: 'hidden', backgroundColor: '#120D0B' }}>
        <div style={{ width: '100%', height: '100%', transform: `scale(${zLoop}) translate3d(${nx * 0.35}px, ${ny * 0.35}px, 0)` }}>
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
      <div style={{ position: 'relative', width: '100%', height: '100%', overflow: 'hidden', backgroundColor: '#140F0C' }}>
        {/* Capa trasera desenfocada para eliminar barras negras en fotos horizontales o panorámicas */}
        <Img
          src={staticFile(imgSrc)}
          style={{
            position: 'absolute',
            inset: 0,
            width: '100%',
            height: '100%',
            objectFit: 'cover',
            filter: 'blur(26px) brightness(0.42) saturate(0.75)',
            transform: 'scale(1.18)',
          }}
        />
        {/* Pieza completa nítida con Ken Burns orgánico respetando esculturas */}
        <Img
          src={staticFile(imgSrc)}
          style={{
            position: 'relative',
            width: '100%',
            height: '100%',
            objectFit: 'contain',
            transform: `translate3d(${nx}px, ${ny}px, 0) scale(${zoom})`,
            filter: 'contrast(1.07) sepia(0.06)',
            boxShadow: '0 14px 38px rgba(0,0,0,0.45)',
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
  const sPop = spring({ frame, fps, config: { damping: 14, stiffness: 120 } });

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
          opacity: safeInterp(sPop, [0, 1], [1, 0.28]),
          filter: 'brightness(0.58) sepia(0.14)',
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
            filter: 'contrast(1.11) sepia(0.05)',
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
    safeInterp(
      frame,
      [Math.round(fps * 0.35), Math.max(Math.round(fps * 1.2), Math.round(durationInFrames * 0.78))],
      [0, 1],
      Easing.inOut(Easing.cubic),
    ),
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
        {[200, 400, 600, 800].map((gx) => (
          <line key={`gx-${gx}`} x1={gx} y1="18" x2={gx} y2="702" stroke="rgba(110,82,54,0.12)" strokeWidth="1" />
        ))}
        {[180, 360, 540].map((gy) => (
          <line key={`gy-${gy}`} x1="18" y1={gy} x2="982" y2={gy} stroke="rgba(110,82,54,0.12)" strokeWidth="1" />
        ))}
        <path d={pathSegura} fill="none" stroke="#6E9BBC" strokeWidth="18" strokeLinecap="round" opacity="0.65" />
        <text x="740" y="612" fontFamily={SERIF_FONT} fontSize="22" fontStyle="italic" fill="#365A75">
          Río Segura
        </text>
        <path
          d={pathMuralla}
          fill="rgba(196,174,140,0.22)"
          stroke="#6E5242"
          strokeWidth="3.5"
          strokeDasharray={evoMuralla.strokeDasharray}
          strokeDashoffset={evoMuralla.strokeDashoffset}
        />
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
        {nodos.map((pt, idx) => {
          const fPop = Math.round((idx / Math.max(1, nodos.length)) * durationInFrames * 0.68);
          const sc = spring({ frame: Math.max(0, frame - fPop), fps, config: { damping: 12, stiffness: 170 } });
          return (
            <g key={pt.nombre} transform={`translate(${pt.x}, ${pt.y}) scale(${sc})`}>
              <circle r="22" fill={acentoHex} opacity="0.28" />
              <circle r="11" fill={tunicaHex} stroke="#FBF6ED" strokeWidth="3" />
              <rect x="-105" y="-44" width="210" height="28" rx="5" fill="#1C1411" opacity="0.90" />
              <text x="0" y="-25" textAnchor="middle" fontFamily={SANS_FONT} fontSize="15" fontWeight="bold" fill="#F7F1E5">
                {pt.nombre}
              </text>
            </g>
          );
        })}
      </svg>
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
// 1. COMPOSICIÓN NATIVA FACEBOOK v2 (35-65+ MURCIA, 1080x1920)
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
  }, [
    popBox,
    props.origSrc,
    props.titular,
    props.fotoRestauradaVideoSrc,
    props.fotoRestauradaImgSrc,
    props.videoClips,
    props.escenas,
  ]);

  const { duraciones, transDur } = calcularDuracionesConTransitionSeries(durationInFrames, beats.length, 12);
  const esCierre = frame >= durationInFrames - Math.round(fps * 4.4);
  const fCierre = Math.max(0, frame - (durationInFrames - Math.round(fps * 4.4)));
  const sCierre = spring({ frame: fCierre, fps, config: { damping: 14, stiffness: 130 } });
  const shimmerX = safeInterp(fCierre % 90, [0, 90], [-140, 140]);
  const sSello = spring({ frame, fps, config: { damping: 12, stiffness: 180 } });
  const pulsoBg = 22 + Math.sin(frame * 0.03) * 6;

  const subActivo = (props.subtitulos || []).find((s) => tSec >= s.start && tSec <= s.end);
  const stageW = 952;
  const stageH = 760;
  const docDim = calcularCajaContain(stageW - 36, stageH - 36, origAspect);
  const progPct = Math.min(100, (frame / Math.max(1, durationInFrames - 1)) * 100);

  return (
    <AbsoluteFill
      style={{
        background: `radial-gradient(circle at 50% ${pulsoBg}%, ${tunica} 0%, ${fondo} 58%, #0E0B0A 100%)`,
      }}
    >
      <FondoAtmosfericoImagen imgSrc={props.origSrc} tinteHex={fondo} />
      <TexturaGranoSutil oscuro />
      <ParticulasArchivoDorado color={acento} count={14} />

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
              boxShadow: '0 8px 22px rgba(0,0,0,0.4)',
            }}
          >
            <Img src={staticFile(props.logoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
          </div>
        ) : null}
      </div>

      {/* Barra fina de progreso de lectura */}
      <div
        style={{
          position: 'absolute',
          top: 374,
          left: 64,
          right: 64,
          height: 4,
          borderRadius: 99,
          backgroundColor: 'rgba(255,255,255,0.16)',
          overflow: 'hidden',
          zIndex: 25,
        }}
      >
        <div style={{ width: `${progPct}%`, height: '100%', backgroundColor: acento }} />
      </div>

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
                    presentation={i % 2 === 0 ? fade() : slide({ direction: 'from-bottom' })}
                    timing={springTiming({ config: { damping: 200 }, durationInFrames: transDur })}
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
              transform: `scale(${0.86 + 0.14 * sSello})`,
              boxShadow: '0 8px 22px rgba(0,0,0,0.45)',
            }}
          >
            {props.anio}
          </div>
        ) : null}
      </div>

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
            overflow: 'hidden',
          }}
        >
          <div
            style={{
              position: 'absolute',
              inset: 0,
              background: `linear-gradient(105deg, transparent 35%, ${acento}33 50%, transparent 65%)`,
              transform: `translateX(${shimmerX}%)`,
              pointerEvents: 'none',
            }}
          />
          <div style={{ position: 'relative', fontFamily: SERIF_FONT, fontSize: 30, fontWeight: 800, color: '#1F1814' }}>
            {props.preguntaDebate || '¿Lo recordabas tú o te hablaron de ello en casa?'}
          </div>
          <div style={{ position: 'relative', fontFamily: SANS_FONT, fontSize: 22, fontWeight: 800, color: tunica, marginTop: 8 }}>
            {props.ctaTexto || 'Comenta ARCHIVO para recibir la lámina completa'}
          </div>
        </div>
      ) : null}

      <DestelloTransicionArchivo duraciones={duraciones} transDur={transDur} color={acento} />
    </AbsoluteFill>
  );
};

// =============================================================================
// 2. COMPOSICIÓN NATIVA TIKTOK v2 (HOOK 0-1.5s + OPEN-LOOP + KARAOKE)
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
  }, [
    popBox,
    props.origSrc,
    props.fotoRestauradaVideoSrc,
    props.fotoRestauradaImgSrc,
    props.videoClips,
    props.escenas,
    props.titular,
  ]);

  const { duraciones, transDur } = calcularDuracionesConTransitionSeries(durationInFrames, beats.length, 8);
  const stageW = 840;
  const stageH = 920;

  // Cálculo del beat activo para contador visual open-loop (01/04)
  let acc = 0;
  let beatIdx = 0;
  for (let i = 0; i < duraciones.length; i++) {
    acc += duraciones[i] - (i < duraciones.length - 1 ? transDur : 0);
    if (frame < acc) {
      beatIdx = i;
      break;
    }
    beatIdx = i;
  }

  const hookEnd = Math.round(fps * 2.2);
  const sHook = spring({ frame, fps, config: { damping: 10, stiffness: 240 } });
  const punchShakeX = frame < 6 ? Math.sin(frame * 2.4) * (6 - frame) * 1.1 : 0;
  const flashObturador = frame < 4 ? (1 - frame / 4) * 0.34 : 0;
  const progPct = Math.min(100, (frame / Math.max(1, durationInFrames - 1)) * 100);
  const pulsoCta = 1 + Math.sin(frame * 0.14) * 0.035;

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
    <AbsoluteFill style={{ backgroundColor: fondo, transform: `translateX(${punchShakeX}px)` }}>
      <FondoAtmosfericoImagen imgSrc={props.origSrc} tinteHex={fondo} />
      <TexturaGranoSutil oscuro />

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
                  presentation={slide({ direction: i % 2 === 0 ? 'from-right' : 'from-bottom' })}
                  timing={springTiming({ config: { damping: 24, stiffness: 220 }, durationInFrames: transDur })}
                />
              ) : null}
            </React.Fragment>
          ))}
        </TransitionSeries>

        {/* Contador open-loop de escenas */}
        <div
          style={{
            position: 'absolute',
            bottom: 20,
            right: 20,
            backgroundColor: 'rgba(14,10,9,0.88)',
            border: `2px solid ${acento}`,
            borderRadius: 99,
            padding: '5px 14px',
            fontFamily: SANS_FONT,
            fontSize: 16,
            fontWeight: 900,
            color: acento,
            fontVariantNumeric: 'tabular-nums',
            zIndex: 28,
          }}
        >
          {String(beatIdx + 1).padStart(2, '0')} / {String(beats.length).padStart(2, '0')}
        </div>
      </div>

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

      {frame <= hookEnd + 6 ? (
        <div
          style={{
            position: 'absolute',
            top: 256,
            left: 88,
            right: 260,
            transform: `scale(${0.82 + 0.18 * sHook})`,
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
              lineHeight: 1.24,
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
                        config: { damping: 14, stiffness: 240 },
                      })
                    : 0;
                  return (
                    <span
                      key={`${i}-${w.text}`}
                      style={{
                        display: 'inline-block',
                        marginRight: 8,
                        padding: activa ? '0px 8px' : '0px 2px',
                        borderRadius: 6,
                        backgroundColor: activa ? tunica : 'transparent',
                        color: activa ? acento : '#FBF7F0',
                        transform: activa ? `scale(${1 + 0.08 * popW}) rotate(${i % 2 === 0 ? -1 : 1}deg)` : undefined,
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
              padding: '10px 24px',
              borderRadius: 99,
              transform: `scale(${pulsoCta})`,
              boxShadow: '0 10px 28px rgba(0,0,0,0.55)',
            }}
          >
            {props.ctaTexto || 'Guarda este documento · Enlace en bio'}
          </div>
        </div>
      ) : null}

      {flashObturador > 0.01 ? (
        <AbsoluteFill style={{ backgroundColor: '#FFF6E0', opacity: flashObturador, pointerEvents: 'none', zIndex: 60 }} />
      ) : null}
    </AbsoluteFill>
  );
};

// =============================================================================
// 3. COMPOSICIÓN NATIVA YOUTUBE DOCUMENTAL 16:9 v2 (1920x1080 YPP + TV)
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
    | { tipo: 'portada_doc'; label: string }
    | { tipo: 'lupa_ocr'; label: string }
    | { tipo: 'clip_video'; label: string; videoSrc?: string; imgSrc?: string; titulo: string; cita?: string }
    | { tipo: 'mapa_murcia'; label: string }
    | { tipo: 'cierre_fuentes'; label: string };

  const beats = useMemo<BeatYT[]>(() => {
    const out: BeatYT[] = [{ tipo: 'portada_doc', label: 'DOC' }];
    if (popBox && props.origSrc) out.push({ tipo: 'lupa_ocr', label: 'DETALLE' });
    const vid0 = props.fotoRestauradaVideoSrc || (props.videoClips && props.videoClips[0]) || '';
    const img0 = props.fotoRestauradaImgSrc || (props.escenas[0] ? props.escenas[0].imgSrc : '');
    if (vid0 || img0) {
      out.push({
        tipo: 'clip_video',
        label: 'ARCHIVO',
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
          label: 'ESCENA',
          videoSrc: esc.videoSrc,
          imgSrc: esc.imgSrc,
          titulo: esc.titulo,
          cita: esc.cita,
        });
      }
    }
    out.push({ tipo: 'mapa_murcia', label: 'MAPA' });
    out.push({ tipo: 'cierre_fuentes', label: 'FUENTES' });
    return out;
  }, [
    popBox,
    props.origSrc,
    props.fotoRestauradaVideoSrc,
    props.fotoRestauradaImgSrc,
    props.videoClips,
    props.escenas,
    props.titular,
  ]);

  const { duraciones, transDur } = calcularDuracionesConTransitionSeries(durationInFrames, beats.length, 14);
  const subActivo = (props.subtitulos || []).find((s) => tSec >= s.start && tSec <= s.end);
  const leftStageW = 980;
  const stageH = 740;

  // Odómetro broadcast para año
  const anioFin = props.anio > 1600 ? props.anio : 0;
  const anioIni = props.anioInicio && props.anioInicio > 1600 ? props.anioInicio : Math.max(1700, anioFin - 24);
  const anioAnim = anioFin > 0
    ? Math.round(safeInterp(frame, [0, Math.round(fps * 1.4)], [anioIni, anioFin], Easing.out(Easing.cubic)))
    : 0;

  // Barra superior segmentada por capítulo
  let acc = 0;
  let beatActivo = 0;
  for (let i = 0; i < duraciones.length; i++) {
    acc += duraciones[i] - (i < duraciones.length - 1 ? transDur : 0);
    if (frame < acc) {
      beatActivo = i;
      break;
    }
    beatActivo = i;
  }

  return (
    <AbsoluteFill
      style={{
        background: `linear-gradient(125deg, ${fondo} 0%, ${tunica} 115%)`,
      }}
    >
      <FondoAtmosfericoImagen imgSrc={props.origSrc} tinteHex={fondo} />
      <TexturaGranoSutil oscuro />
      <ParticulasArchivoDorado color={acento} count={10} />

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

          {/* Indicador broadcast de capítulos */}
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            {beats.map((b, idx) => {
              const activo = idx === beatActivo;
              return (
                <div
                  key={`yt-chip-${idx}`}
                  style={{
                    padding: '5px 12px',
                    borderRadius: 6,
                    fontFamily: SANS_FONT,
                    fontSize: 13,
                    fontWeight: 800,
                    letterSpacing: 1.2,
                    border: `1px solid ${activo ? acento : 'rgba(255,255,255,0.22)'}`,
                    backgroundColor: activo ? acento : 'rgba(14,10,9,0.5)',
                    color: activo ? '#160E0A' : '#E6DCCB',
                  }}
                >
                  {b.label}
                </div>
              );
            })}
            {props.logoSrc ? (
              <div style={{ width: 64, height: 64, marginLeft: 12, borderRadius: 10, backgroundColor: '#F6F0E6', padding: 5, border: `2px solid ${acento}` }}>
                <Img src={staticFile(props.logoSrc)} style={{ width: '100%', height: '100%', objectFit: 'contain' }} />
              </div>
            ) : null}
          </div>
        </div>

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
                            boxShadow: '0 12px 30px rgba(0,0,0,0.45)',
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
                            backgroundColor: '#1B1411',
                            border: `3px solid ${acento}`,
                            padding: 14,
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
                              boxW={leftStageW - 28}
                              boxH={stageH - 28}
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
                          {anioAnim > 1600 ? (
                            <div
                              style={{
                                fontFamily: SERIF_FONT,
                                fontSize: 96,
                                fontWeight: 900,
                                color: acento,
                                lineHeight: 1,
                                marginBottom: 14,
                                fontVariantNumeric: 'tabular-nums',
                              }}
                            >
                              {anioAnim}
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
                    presentation={fade()}
                    timing={linearTiming({ durationInFrames: transDur })}
                  />
                ) : null}
              </React.Fragment>
            ))}
          </TransitionSeries>
        </div>

        <div>
          {subActivo ? (
            <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 14 }}>
              <div
                style={{
                  backgroundColor: 'rgba(10,8,7,0.90)',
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
            <div style={{ width: `${Math.min(100, (frame / Math.max(1, durationInFrames - 1)) * 100)}%`, height: '100%', backgroundColor: acento }} />
          </div>
        </div>
      </div>

      <DestelloTransicionArchivo duraciones={duraciones} transDur={transDur} color={acento} />
    </AbsoluteFill>
  );
};
