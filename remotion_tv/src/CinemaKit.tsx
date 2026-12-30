import React, { useMemo } from 'react';
import {
  AbsoluteFill,
  Easing,
  Img,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';

export const CINEMA_EASE = Easing.bezier(0.22, 1, 0.36, 1);

export const resolveCinemaSrc = (src?: string): string => {
  if (!src) return '';
  const trimmed = src.trim();
  if (
    trimmed.startsWith('http://') ||
    trimmed.startsWith('https://') ||
    trimmed.startsWith('data:')
  ) {
    return trimmed;
  }
  return staticFile(trimmed.replace(/^\/+/, ''));
};

export const autoFitFontSize = (
  texto: string,
  baseSize: number,
  maxWidthPx: number,
  charFactor = 0.56,
  minSize = 20,
): number => {
  const len = Math.max(1, (texto || '').trim().length);
  const est = maxWidthPx / (len * charFactor);
  return Math.max(minSize, Math.min(baseSize, Math.floor(est)));
};

export const calcularDuracionesTransicion = (
  duracionesSeg: number[],
  fps: number,
  transDeseadaFrames = 12,
): { duracionesFrames: number[]; transFrames: number } => {
  const raw = duracionesSeg.map((s) =>
    Math.max(Math.round(fps * 1.5), Math.round(s * fps)),
  );
  if (raw.length <= 1) {
    return { duracionesFrames: raw, transFrames: 0 };
  }
  const minDur = Math.min(...raw);
  const transFrames = Math.max(
    4,
    Math.min(transDeseadaFrames, Math.floor(minDur / 4)),
  );
  const expandidas = raw.map((d, idx) =>
    idx < raw.length - 1 ? d + transFrames : d,
  );
  return { duracionesFrames: expandidas, transFrames };
};

/**
 * Grano cinematográfico rápido en CPU (cero <feTurbulence> pesado) + viñeta óptica
 * + barrido de proyector + polvo dorado flotando en dos planos de profundidad.
 */
export const CinemaAtmosphere: React.FC<{
  doradoHex?: string;
  opacidadGrano?: number;
  mostrarHaces?: boolean;
  mostrarMotas?: boolean;
  claro?: boolean;
}> = ({
  doradoHex = '#E8BC5A',
  opacidadGrano = 0.048,
  mostrarHaces = true,
  mostrarMotas = true,
  claro = false,
}) => {
  const frame = useCurrentFrame();
  const motas = useMemo(
    () =>
      Array.from({ length: 28 }, (_, i) => ({
        x: (i * 53 + 17) % 100,
        y0: (i * 37 + 11) % 100,
        r: i % 5 === 0 ? 4.4 : 1.8 + (i % 3) * 0.9,
        spd: i % 5 === 0 ? 0.075 : 0.032 + (i % 4) * 0.012,
        phase: i * 1.37,
        blur: i % 5 === 0,
      })),
    [],
  );

  const sweepX = -45 + ((frame * 0.14) % 190);

  return (
    <AbsoluteFill style={{ pointerEvents: 'none', overflow: 'hidden' }}>
      {mostrarHaces && !claro && (
        <div
          style={{
            position: 'absolute',
            inset: '-25%',
            background: `linear-gradient(114deg, transparent 34%, ${doradoHex}1A 50%, transparent 66%)`,
            transform: `translateX(${sweepX * 0.42}%)`,
            mixBlendMode: 'screen',
          }}
        />
      )}

      {mostrarMotas && !claro && (
        <svg
          width="1080"
          height="1920"
          viewBox="0 0 1080 1920"
          style={{ position: 'absolute', inset: 0 }}
        >
          {motas.map((m, i) => {
            const y = (((m.y0 - frame * m.spd) % 100) + 100) % 100;
            const x = m.x + Math.sin(frame * 0.02 + m.phase) * 2.1;
            const op = (m.blur ? 0.16 : 0.24) + 0.28 * Math.abs(Math.sin(frame * 0.035 + m.phase));
            return (
              <circle
                key={i}
                cx={(x / 100) * 1080}
                cy={(y / 100) * 1920}
                r={m.r}
                fill={doradoHex}
                opacity={op}
              />
            );
          })}
        </svg>
      )}

      {/* Grano fino de celuloide animado */}
      <div
        style={{
          position: 'absolute',
          inset: -4,
          opacity: opacidadGrano,
          backgroundImage: claro
            ? 'repeating-linear-gradient(0deg, rgba(48,32,18,0.11) 0px, rgba(48,32,18,0.11) 1px, transparent 1px, transparent 4px),' +
              'repeating-linear-gradient(90deg, rgba(90,64,40,0.06) 0px, rgba(90,64,40,0.06) 1px, transparent 1px, transparent 5px)'
            : 'repeating-linear-gradient(0deg, rgba(255,244,225,0.11) 0px, rgba(255,244,225,0.11) 1px, transparent 1px, transparent 4px),' +
              'repeating-linear-gradient(90deg, rgba(0,0,0,0.32) 0px, rgba(0,0,0,0.32) 1px, transparent 1px, transparent 5px)',
          transform: `translate3d(${(frame % 3) - 1}px, ${((frame * 2) % 3) - 1}px, 0)`,
        }}
      />

      {/* Viñeta óptica */}
      <div
        style={{
          position: 'absolute',
          inset: 0,
          background: claro
            ? 'radial-gradient(circle at 50% 44%, transparent 56%, rgba(44,28,16,0.28) 100%)'
            : 'radial-gradient(circle at 50% 42%, transparent 42%, rgba(5,3,2,0.78) 100%)',
        }}
      />
    </AbsoluteFill>
  );
};

/**
 * Destello cálido tipo *film burn / light leak* sincronizado en cada corte de TransitionSeries.
 */
export const CinemaLightLeakFlash: React.FC<{
  duracionesFrames: number[];
  transFrames: number;
  colorHex?: string;
}> = ({ duracionesFrames, transFrames, colorHex = '#F5C453' }) => {
  const frame = useCurrentFrame();
  if (transFrames <= 0 || duracionesFrames.length <= 1) return null;
  let cursor = 0;
  let peak = 0;
  for (let i = 0; i < duracionesFrames.length - 1; i++) {
    cursor += duracionesFrames[i] - transFrames;
    const dist = Math.abs(frame - cursor);
    if (dist <= transFrames + 4) {
      peak = Math.max(peak, Math.pow(1 - dist / (transFrames + 4), 1.6) * 0.34);
    }
  }
  if (peak <= 0.01) return null;
  return (
    <AbsoluteFill
      style={{
        pointerEvents: 'none',
        zIndex: 45,
        background: `radial-gradient(circle at 68% 36%, ${colorHex} 0%, ${colorHex}55 34%, transparent 72%)`,
        opacity: peak,
        mixBlendMode: 'screen',
      }}
    />
  );
};

/**
 * Lluvia atmosférica en 2 planos de profundidad (lejano fino + cercano rápido).
 */
export const CinemaRainLayer: React.FC<{
  intensidad?: number;
  colorHex?: string;
}> = ({ intensidad = 48, colorHex = '#DCE6ED' }) => {
  const frame = useCurrentFrame();
  return (
    <svg
      width="1080"
      height="1920"
      viewBox="0 0 1080 1920"
      style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}
    >
      {Array.from({ length: intensidad }).map((_, i) => {
        const esCerca = i % 3 === 0;
        const x = ((i * 89) % 1200) - 60;
        const spd = esCerca ? 58 + (i % 4) * 10 : 34 + (i % 5) * 6;
        const y = ((frame * spd + i * 157) % 2180) - 200;
        return (
          <line
            key={i}
            x1={x}
            y1={y}
            x2={x - (esCerca ? 22 : 12)}
            y2={y + (esCerca ? 112 : 64)}
            stroke={colorHex}
            strokeWidth={esCerca ? 2.6 : 1.3}
            strokeOpacity={esCerca ? 0.34 : 0.16}
            strokeLinecap="round"
          />
        );
      })}
    </svg>
  );
};

/**
 * Barra superior/inferior mínima de progreso con tono editorial.
 */
export const CinemaProgressRail: React.FC<{
  colorHex: string;
  bottomPx?: number;
  topPx?: number;
  marcaPie?: string;
  cremaHex?: string;
}> = ({ colorHex, bottomPx, topPx, marcaPie, cremaHex = '#F5E7C4' }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const prog = Math.min(100, (frame / Math.max(1, durationInFrames - 1)) * 100);
  return (
    <div
      style={{
        position: 'absolute',
        ...(topPx !== undefined ? { top: topPx } : { bottom: bottomPx ?? 206 }),
        left: 72,
        right: 72,
        pointerEvents: 'none',
        zIndex: 52,
      }}
    >
      <div
        style={{
          width: '100%',
          height: 4,
          borderRadius: 999,
          backgroundColor: 'rgba(255,255,255,0.18)',
          overflow: 'hidden',
        }}
      >
        <div style={{ width: `${prog}%`, height: '100%', backgroundColor: colorHex }} />
      </div>
      {marcaPie && (
        <div
          style={{
            marginTop: 10,
            color: `${cremaHex}C4`,
            fontSize: 17,
            fontWeight: 700,
            letterSpacing: '0.16em',
            fontFamily: 'system-ui, -apple-system, sans-serif',
          }}
        >
          {marcaPie}
        </div>
      )}
    </div>
  );
};

/**
 * Escenario fotográfico 2.5D con Ken Burns suave y fondo desenfocado sin barras negras.
 */
export const CinemaPhotoStage: React.FC<{
  src: string;
  width: number | string;
  height: number | string;
  direccion?: 'zoom' | 'izq' | 'der';
  borderRadius?: number;
  fit?: 'contain' | 'cover';
  sepia?: number;
}> = ({
  src,
  width,
  height,
  direccion = 'zoom',
  borderRadius = 10,
  fit = 'contain',
  sepia = 0.05,
}) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const p = interpolate(frame, [0, Math.max(2, durationInFrames - 1)], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: Easing.inOut(Easing.sin),
  });
  const scale = direccion === 'zoom' ? 1.0 + p * 0.085 : 1.06;
  const tx = direccion === 'der' ? -20 + p * 40 : direccion === 'izq' ? 20 - p * 40 : 0;
  const url = resolveCinemaSrc(src);
  if (!url) return null;

  return (
    <div
      style={{
        position: 'relative',
        width,
        height,
        borderRadius,
        overflow: 'hidden',
        backgroundColor: '#120D0A',
      }}
    >
      {fit === 'contain' && (
        <Img
          src={url}
          style={{
            position: 'absolute',
            inset: 0,
            width: '100%',
            height: '100%',
            objectFit: 'cover',
            filter: 'blur(28px) brightness(0.36) saturate(0.7)',
            transform: 'scale(1.18)',
          }}
        />
      )}
      <Img
        src={url}
        style={{
          position: 'relative',
          width: '100%',
          height: '100%',
          objectFit: fit,
          transform: `translate3d(${tx}px, 0, 0) scale(${scale})`,
          filter: `contrast(1.07) saturate(1.04) sepia(${sepia})`,
        }}
      />
    </div>
  );
};

export const PlacaArchivoMuseografica: React.FC<{
  titulo: string;
  subtitulo?: string;
  anio?: string;
  tunicaHex: string;
  doradoHex: string;
  cremaHex: string;
  fondoOscuroHex: string;
  maxWidth?: number;
}> = ({
  titulo,
  subtitulo = 'ARCHIVO HISTÓRICO',
  anio,
  tunicaHex,
  doradoHex,
  cremaHex,
  fondoOscuroHex,
  maxWidth = 760,
}) => {
  const titUpper = (titulo || 'SEMANA SANTA DE MURCIA').toUpperCase();
  const fsTit = autoFitFontSize(titUpper, 56, maxWidth - 130, 0.62, 30);

  return (
    <div
      style={{
        position: 'relative',
        width: maxWidth,
        padding: '44px 56px 40px',
        borderRadius: 16,
        background: `linear-gradient(160deg, ${fondoOscuroHex}F2 0%, #110B08F6 100%)`,
        border: `4px solid ${doradoHex}`,
        boxShadow: `0 28px 64px rgba(0,0,0,0.68), inset 0 0 0 2px ${cremaHex}24`,
        textAlign: 'center',
      }}
    >
      {[
        { top: 14, left: 14 },
        { top: 14, right: 14 },
        { bottom: 14, left: 14 },
        { bottom: 14, right: 14 },
      ].map((pos, idx) => (
        <div
          key={idx}
          style={{
            position: 'absolute',
            width: 24,
            height: 24,
            ...pos,
            borderTop: idx < 2 ? `3px solid ${doradoHex}` : undefined,
            borderBottom: idx >= 2 ? `3px solid ${doradoHex}` : undefined,
            borderLeft: idx % 2 === 0 ? `3px solid ${doradoHex}` : undefined,
            borderRight: idx % 2 === 1 ? `3px solid ${doradoHex}` : undefined,
            opacity: 0.85,
          }}
        />
      ))}
      {anio && (
        <div
          style={{
            display: 'inline-block',
            marginBottom: 18,
            padding: '6px 22px',
            borderRadius: 999,
            backgroundColor: tunicaHex,
            border: `2px solid ${doradoHex}`,
            color: cremaHex,
            fontSize: 22,
            fontWeight: 800,
            letterSpacing: '0.18em',
            fontFamily: 'system-ui, -apple-system, sans-serif',
          }}
        >
          {anio}
        </div>
      )}
      <div
        style={{
          color: cremaHex,
          fontSize: fsTit,
          lineHeight: 1.14,
          fontWeight: 900,
          fontFamily: 'Georgia, serif',
          letterSpacing: '0.04em',
          textShadow: '0 4px 18px rgba(0,0,0,0.65)',
          wordWrap: 'break-word',
        }}
      >
        {titUpper}
      </div>
      <div
        style={{
          width: 140,
          height: 3,
          margin: '20px auto 16px',
          background: `linear-gradient(90deg, transparent, ${doradoHex}, transparent)`,
        }}
      />
      <div
        style={{
          color: doradoHex,
          fontSize: 22,
          fontWeight: 800,
          letterSpacing: '0.24em',
          fontFamily: 'system-ui, -apple-system, sans-serif',
        }}
      >
        {subtitulo.toUpperCase()}
      </div>
    </div>
  );
};

export interface PalabraKaraokeItem {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

/**
 * Karaoke anticolisión universal (`paintOrder: stroke fill`, `columnGap: 20px`, `paddingInline: 8px`).
 */
export const CinemaKaraokeSafe: React.FC<{
  palabras: PalabraKaraokeItem[];
  doradoHex: string;
  cremaHex: string;
  estilo?: 'karaoke_inferior' | 'seleccion_superior' | 'cartel_crema' | 'tinta_papel';
  colorActiva?: string;
  topPx?: number;
  bottomPx?: number;
}> = ({
  palabras,
  doradoHex,
  cremaHex,
  estilo = 'karaoke_inferior',
  colorActiva,
  topPx,
  bottomPx,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const tActual = frame / fps;

  if (!palabras.length) return null;

  const CHUNK_SIZE = estilo === 'cartel_crema' || estilo === 'tinta_papel' ? 5 : 4;
  let activeIdx = palabras.findIndex(
    (p) => tActual >= p.inicioSeg && tActual <= p.finSeg,
  );
  if (activeIdx === -1) {
    const prevIdx = palabras.reduce(
      (acc, p, idx) => (tActual >= p.inicioSeg ? idx : acc),
      -1,
    );
    if (prevIdx === -1 || tActual - palabras[prevIdx].finSeg > 1.2) return null;
    activeIdx = prevIdx;
  }

  const chunkStart = Math.floor(activeIdx / CHUNK_SIZE) * CHUNK_SIZE;
  const bloque = palabras.slice(chunkStart, chunkStart + CHUNK_SIZE);
  const totalChars = bloque.reduce((a, b) => a + b.texto.length, 0);
  const fsBase = totalChars > 30 ? 38 : totalChars > 24 ? 42 : 46;

  if (estilo === 'cartel_crema') {
    return (
      <div
        style={{
          position: 'absolute',
          top: topPx ?? 188,
          left: 68,
          right: 68,
          display: 'flex',
          justifyContent: 'center',
          pointerEvents: 'none',
          zIndex: 44,
        }}
      >
        <div
          style={{
            width: '100%',
            minHeight: 152,
            background: `linear-gradient(180deg, ${cremaHex} 0%, #CFB98E 100%)`,
            border: '4px solid #2A1F14',
            borderRadius: 8,
            padding: '20px 30px',
            display: 'flex',
            flexWrap: 'wrap',
            justifyContent: 'center',
            alignItems: 'center',
            rowGap: 8,
            columnGap: 18,
            boxShadow: '0 18px 38px rgba(0,0,0,0.62)',
          }}
        >
          {bloque.map((p, i) => {
            const isAct = chunkStart + i === activeIdx;
            return (
              <span
                key={`${chunkStart}-${i}`}
                style={{
                  display: 'inline-block',
                  padding: '2px 6px',
                  fontSize: fsBase,
                  lineHeight: 1.12,
                  fontWeight: 900,
                  textTransform: 'uppercase',
                  fontFamily: 'system-ui, -apple-system, sans-serif',
                  color: isAct ? colorActiva || '#8B1E1E' : '#221B14',
                  whiteSpace: 'nowrap',
                }}
              >
                {p.texto.trim()}
              </span>
            );
          })}
        </div>
      </div>
    );
  }

  const esSup = estilo === 'seleccion_superior';
  const esTinta = estilo === 'tinta_papel';

  return (
    <div
      style={{
        position: 'absolute',
        ...(esSup
          ? { top: topPx ?? 210 }
          : { bottom: bottomPx ?? 292 }),
        left: 72,
        right: 72,
        display: 'flex',
        flexWrap: 'wrap',
        justifyContent: 'center',
        alignItems: 'center',
        rowGap: 10,
        columnGap: 20,
        textAlign: 'center',
        pointerEvents: 'none',
        zIndex: 44,
      }}
    >
      {bloque.map((p, i) => {
        const isAct = chunkStart + i === activeIdx;
        const pop = isAct
          ? spring({
              frame: Math.max(0, frame - Math.round(p.inicioSeg * fps)),
              fps,
              config: { damping: 14, stiffness: 220 },
            })
          : 0;
        return (
          <span
            key={`${chunkStart}-${i}`}
            style={{
              display: 'inline-block',
              padding: esSup ? '4px 12px' : esTinta ? '2px 8px' : '2px 8px',
              borderRadius: 8,
              fontSize: esSup ? fsBase : esTinta ? fsBase - 2 : fsBase,
              lineHeight: 1.18,
              fontWeight: esTinta && !isAct ? 700 : 900,
              textTransform: esSup || esTinta ? 'none' : 'uppercase',
              letterSpacing: '0.02em',
              fontFamily: esTinta ? 'Georgia, serif' : 'system-ui, -apple-system, sans-serif',
              color: esTinta
                ? isAct
                  ? colorActiva || '#8B1E1E'
                  : '#241B14'
                : isAct
                  ? esSup
                    ? '#FFFFFF'
                    : colorActiva || doradoHex
                  : esSup
                    ? `${cremaHex}B8`
                    : cremaHex,
              backgroundColor: isAct
                ? esSup
                  ? '#1C5ED6CC'
                  : esTinta
                    ? `${doradoHex}55`
                    : 'transparent'
                : 'transparent',
              border: isAct && esSup ? '3px solid #9EC3FF' : 'none',
              transform: isAct ? `scale(${1 + 0.03 * pop})` : 'scale(1)',
              WebkitTextStroke: esSup || esTinta ? '0px transparent' : '4px #180E0A',
              paintOrder: 'stroke fill',
              textShadow: esTinta ? 'none' : '0 6px 18px rgba(0,0,0,0.78)',
              whiteSpace: 'nowrap',
            }}
          >
            {p.texto.trim()}
          </span>
        );
      })}
    </div>
  );
};
