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

/**
 * Calcula tamaño de fuente seguro para que NUNCA se desborde ni corte una palabra.
 */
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

/**
 * Reparte duraciones para <TransitionSeries> compensando exactamente el solape
 * de las transiciones, de modo que la duración total coincida con el audio.
 */
export const calcularDuracionesTransicion = (
  duracionesSeg: number[],
  fps: number,
  transDeseadaFrames = 12,
): { duracionesFrames: number[]; transFrames: number } => {
  const raw = duracionesSeg.map((s) => Math.max(Math.round(fps * 1.5), Math.round(s * fps)));
  if (raw.length <= 1) {
    return { duracionesFrames: raw, transFrames: 0 };
  }
  const minDur = Math.min(...raw);
  const transFrames = Math.max(4, Math.min(transDeseadaFrames, Math.floor(minDur / 4)));
  const expandidas = raw.map((d, idx) =>
    idx < raw.length - 1 ? d + transFrames : d,
  );
  return { duracionesFrames: expandidas, transFrames };
};

/**
 * Grano cinematográfico ultraligero (CSS puro, rápido en CPU) + viñeta óptica +
 * barrido sutil de luz de proyector.
 */
export const CinemaAtmosphere: React.FC<{
  doradoHex?: string;
  opacidadGrano?: number;
  mostrarHaces?: boolean;
  mostrarMotas?: boolean;
  claro?: boolean;
}> = ({
  doradoHex = '#E8BC5A',
  opacidadGrano = 0.045,
  mostrarHaces = true,
  mostrarMotas = true,
  claro = false,
}) => {
  const frame = useCurrentFrame();
  const motas = useMemo(
    () =>
      Array.from({ length: 22 }, (_, i) => ({
        x: (i * 53 + 17) % 100,
        y0: (i * 37 + 11) % 100,
        r: 2 + (i % 4) * 1.2,
        spd: 0.03 + (i % 5) * 0.014,
        phase: i * 1.3,
      })),
    [],
  );

  const sweepX = -35 + ((frame * 0.16) % 170);

  return (
    <AbsoluteFill style={{ pointerEvents: 'none', overflow: 'hidden' }}>
      {mostrarHaces && !claro && (
        <div
          style={{
            position: 'absolute',
            inset: '-20%',
            background: `linear-gradient(112deg, transparent 36%, ${doradoHex}14 50%, transparent 64%)`,
            transform: `translateX(${sweepX * 0.45}%)`,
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
            const y = ((m.y0 - frame * m.spd) % 100 + 100) % 100;
            const x = m.x + Math.sin(frame * 0.02 + m.phase) * 1.8;
            const op = 0.16 + 0.30 * Math.abs(Math.sin(frame * 0.035 + m.phase));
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

      {/* Grano sutil de película (sin feTurbulence pesado) */}
      <div
        style={{
          position: 'absolute',
          inset: 0,
          opacity: opacidadGrano,
          backgroundImage: claro
            ? 'repeating-linear-gradient(0deg, rgba(48,32,18,0.10) 0px, rgba(48,32,18,0.10) 1px, transparent 1px, transparent 4px),' +
              'repeating-linear-gradient(90deg, rgba(90,64,40,0.06) 0px, rgba(90,64,40,0.06) 1px, transparent 1px, transparent 5px)'
            : 'repeating-linear-gradient(0deg, rgba(255,244,225,0.10) 0px, rgba(255,244,225,0.10) 1px, transparent 1px, transparent 4px),' +
              'repeating-linear-gradient(90deg, rgba(0,0,0,0.28) 0px, rgba(0,0,0,0.28) 1px, transparent 1px, transparent 5px)',
          transform: `translate3d(${(frame % 3) - 1}px, ${((frame * 2) % 3) - 1}px, 0)`,
        }}
      />

      {/* Viñeta óptica */}
      <div
        style={{
          position: 'absolute',
          inset: 0,
          background: claro
            ? 'radial-gradient(circle at 50% 44%, transparent 56%, rgba(44,28,16,0.26) 100%)'
            : 'radial-gradient(circle at 50% 42%, transparent 46%, rgba(6,4,3,0.72) 100%)',
        }}
      />
    </AbsoluteFill>
  );
};

/**
 * Escenario fotográfico 2.5D con Ken Burns suave (ease-in-out) y fondo desenfocado
 * que elimina barras negras en fotos horizontales o cuadradas.
 */
export const CinemaPhotoStage: React.FC<{
  src: string;
  width: number | string;
  height: number | string;
  direccion?: 'zoom' | 'izq' | 'der';
  borderRadius?: number;
  fit?: 'contain' | 'cover';
}> = ({
  src,
  width,
  height,
  direccion = 'zoom',
  borderRadius = 10,
  fit = 'contain',
}) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const p = interpolate(frame, [0, Math.max(2, durationInFrames - 1)], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: Easing.inOut(Easing.sin),
  });
  const scale = direccion === 'zoom' ? 1.0 + p * 0.08 : 1.06;
  const tx = direccion === 'der' ? -18 + p * 36 : direccion === 'izq' ? 18 - p * 36 : 0;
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
            filter: 'blur(26px) brightness(0.38) saturate(0.7)',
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
          filter: 'contrast(1.06) saturate(1.03)',
        }}
      />
    </div>
  );
};

/**
 * Placa museográfica barroca (sustituye la caja de caramelos en cofradías solemnes
 * o cualquier historia no relacionada con dulces). CERO solapes, texto auto-ajustado.
 */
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
      {/* Ornamentos de esquina (fuera del área de texto) */}
      {[
        { top: 14, left: 14, br: '0' },
        { top: 14, right: 14, br: '0' },
        { bottom: 14, left: 14, br: '0' },
        { bottom: 14, right: 14, br: '0' },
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
 * Karaoke anticolisión: `paintOrder: stroke fill`, `gap` amplio y `paddingInline`
 * para que JAMÁS se peguen dos palabras (`PENITENCIALESDE`, `CÓRDOBAY`, etc.).
 */
export const CinemaKaraokeSafe: React.FC<{
  palabras: PalabraKaraokeItem[];
  doradoHex: string;
  cremaHex: string;
  estilo?: 'karaoke_inferior' | 'seleccion_superior';
}> = ({ palabras, doradoHex, cremaHex, estilo = 'karaoke_inferior' }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const tActual = frame / fps;

  if (!palabras.length) return null;

  const CHUNK_SIZE = 4;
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
  const esSup = estilo === 'seleccion_superior';

  return (
    <div
      style={{
        position: 'absolute',
        ...(esSup ? { top: 215 } : { bottom: 292 }),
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
        zIndex: 40,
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
        const fs = bloque.join('').length > 26 ? 42 : 46;
        return (
          <span
            key={`${chunkStart}-${i}`}
            style={{
              display: 'inline-block',
              padding: esSup ? '4px 12px' : '2px 8px',
              borderRadius: 8,
              fontSize: esSup ? 46 : fs,
              lineHeight: 1.18,
              fontWeight: 900,
              textTransform: esSup ? 'none' : 'uppercase',
              letterSpacing: '0.02em',
              fontFamily: 'system-ui, -apple-system, sans-serif',
              color: esAct ? (esSup ? '#FFFFFF' : doradoHex) : esSup ? `${cremaHex}B8` : cremaHex,
              backgroundColor: isAct && esSup ? '#1C5ED6CC' : 'transparent',
              border: isAct && esSup ? '3px solid #9EC3FF' : 'none',
              transform: isAct ? `scale(${1 + 0.03 * pop})` : 'scale(1)',
              WebkitTextStroke: esSup ? '0px transparent' : '4px #180E0A',
              paintOrder: 'stroke fill',
              textShadow: '0 6px 18px rgba(0,0,0,0.72)',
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
