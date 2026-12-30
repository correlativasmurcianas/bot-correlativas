import React, { useEffect, useMemo, useState } from 'react';
import {
  AbsoluteFill,
  Easing,
  Img,
  continueRender,
  delayRender,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import { loadFont as loadPlayfair } from '@remotion/google-fonts/PlayfairDisplay';
import { loadFont as loadInter } from '@remotion/google-fonts/Inter';
import { loadFont as loadCormorant } from '@remotion/google-fonts/CormorantGaramond';
import { fitText, fitTextOnNLines } from '@remotion/layout-utils';
import {
  Box,
  Circle,
  Highlight,
  StrikeThrough,
  Underline,
} from '@remotion/rough-notation';

const playfair = loadPlayfair('normal', {
  weights: ['700', '900'],
  subsets: ['latin'],
});
const inter = loadInter('normal', {
  weights: ['700', '800', '900'],
  subsets: ['latin'],
});
const cormorant = loadCormorant('italic', {
  weights: ['600', '700'],
  subsets: ['latin'],
});

export const FONT_SERIF = playfair.fontFamily;
export const FONT_SANS = inter.fontFamily;
export const FONT_ITALIC = cormorant.fontFamily;

export const CINEMA_EASE = Easing.bezier(0.22, 1, 0.36, 1);
export const CINEMA_SLIDE_BLUR = { shutterAngle: 180, samples: 8 } as const;

let _texCheckPromise: Promise<boolean> | null = null;
let _texDisponibles: boolean | null = null;

const comprobarTexturasDisponibles = (): Promise<boolean> => {
  if (_texDisponibles !== null) {
    return Promise.resolve(_texDisponibles);
  }
  if (_texCheckPromise === null) {
    _texCheckPromise = fetch(staticFile('tex/grain_0.png'), { method: 'HEAD' })
      .then((res) => {
        _texDisponibles = res.ok;
        return res.ok;
      })
      .catch(() => {
        _texDisponibles = false;
        return false;
      });
  }
  return _texCheckPromise;
};

const useTexturasDisponibles = (): boolean => {
  const [disponibles, setDisponibles] = useState<boolean>(
    _texDisponibles ?? false,
  );

  useEffect(() => {
    if (_texDisponibles !== null) {
      setDisponibles(_texDisponibles);
      return;
    }
    const handle = delayRender('Comprobando texturas CinemaKit');
    let activo = true;
    comprobarTexturasDisponibles()
      .then((ok) => {
        if (activo) setDisponibles(ok);
      })
      .finally(() => {
        continueRender(handle);
      });
    return () => {
      activo = false;
    };
  }, []);

  return disponibles;
};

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

export const useFitTextSafe = (opts: {
  text: string;
  withinWidth: number;
  fontFamily: string;
  fontWeight?: string | number;
  maxFontSize: number;
  minFontSize?: number;
  maxLines?: number;
  textTransform?: 'uppercase' | 'lowercase' | 'capitalize' | 'none';
  letterSpacing?: string;
}): number => {
  const {
    text,
    withinWidth,
    fontFamily,
    fontWeight = '900',
    maxFontSize,
    minFontSize = 20,
    maxLines = 1,
    textTransform,
    letterSpacing,
  } = opts;

  const fallback = autoFitFontSize(
    text,
    maxFontSize,
    withinWidth * (maxLines > 1 ? 1.55 : 1.0),
    0.58,
    minFontSize,
  );
  const [measured, setMeasured] = useState<number>(fallback);

  useEffect(() => {
    const clean = (text || '').trim();
    if (!clean || withinWidth <= 20) {
      setMeasured(fallback);
      return;
    }
    let activo = true;
    Promise.all([
      playfair.waitUntilDone(),
      inter.waitUntilDone(),
      cormorant.waitUntilDone(),
    ])
      .then(() => {
        if (!activo) return;
        try {
          const fsRaw =
            maxLines > 1
              ? fitTextOnNLines({
                  text: clean,
                  maxBoxWidth: withinWidth,
                  maxLines,
                  fontFamily,
                  fontWeight,
                  maxFontSize,
                  textTransform,
                  letterSpacing,
                  validateFontIsLoaded: false,
                }).fontSize
              : fitText({
                  text: clean,
                  withinWidth,
                  fontFamily,
                  fontWeight,
                  textTransform,
                  letterSpacing,
                  validateFontIsLoaded: false,
                }).fontSize;
          if (Number.isFinite(fsRaw) && fsRaw > 0) {
            setMeasured(
              Math.max(minFontSize, Math.min(maxFontSize, Math.floor(fsRaw))),
            );
          }
        } catch {
          setMeasured(fallback);
        }
      })
      .catch(() => {
        if (activo) setMeasured(fallback);
      });
    return () => {
      activo = false;
    };
  }, [
    text,
    withinWidth,
    fontFamily,
    fontWeight,
    maxFontSize,
    minFontSize,
    maxLines,
    textTransform,
    letterSpacing,
    fallback,
  ]);

  return measured;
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

export const CinemaAtmosphere: React.FC<{
  doradoHex?: string;
  opacidadGrano?: number;
  mostrarHaces?: boolean;
  mostrarMotas?: boolean;
  claro?: boolean;
}> = ({
  doradoHex = '#E8BC5A',
  opacidadGrano = 0.22,
  mostrarHaces = true,
  mostrarMotas = true,
  claro = false,
}) => {
  const frame = useCurrentFrame();
  const hayTex = useTexturasDisponibles();
  const motas = useMemo(
    () =>
      Array.from({ length: 26 }, (_, i) => ({
        x: (i * 53 + 17) % 100,
        y0: (i * 37 + 11) % 100,
        r: i % 5 === 0 ? 4.2 : 1.7 + (i % 3) * 0.9,
        spd: i % 5 === 0 ? 0.072 : 0.03 + (i % 4) * 0.012,
        phase: i * 1.37,
        blur: i % 5 === 0,
      })),
    [],
  );

  const sweepX = -45 + ((frame * 0.14) % 190);
  const grainIdx = frame % 4;

  return (
    <AbsoluteFill style={{ pointerEvents: 'none', overflow: 'hidden' }}>
      {claro && hayTex && (
        <Img
          src={staticFile('tex/paper_parchment.jpg')}
          style={{
            position: 'absolute',
            inset: 0,
            width: '100%',
            height: '100%',
            objectFit: 'cover',
            opacity: 0.36,
            mixBlendMode: 'multiply',
          }}
        />
      )}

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
            const op =
              (m.blur ? 0.16 : 0.24) +
              0.28 * Math.abs(Math.sin(frame * 0.035 + m.phase));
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

      {hayTex ? (
        <Img
          src={staticFile(`tex/grain_${grainIdx}.png`)}
          style={{
            position: 'absolute',
            inset: 0,
            width: '100%',
            height: '100%',
            objectFit: 'cover',
            opacity: Math.min(0.45, Math.max(0.10, opacidadGrano * 2.2)),
            mixBlendMode: 'overlay',
          }}
        />
      ) : (
        <div
          style={{
            position: 'absolute',
            inset: -4,
            opacity: 0.05,
            backgroundImage: claro
              ? 'repeating-linear-gradient(0deg, rgba(48,32,18,0.11) 0px, rgba(48,32,18,0.11) 1px, transparent 1px, transparent 4px)'
              : 'repeating-linear-gradient(0deg, rgba(255,244,225,0.11) 0px, rgba(255,244,225,0.11) 1px, transparent 1px, transparent 4px)',
            transform: `translate3d(${(frame % 3) - 1}px, ${((frame * 2) % 3) - 1}px, 0)`,
          }}
        />
      )}

      {hayTex ? (
        <Img
          src={staticFile('tex/vignette_cinema.png')}
          style={{
            position: 'absolute',
            inset: 0,
            width: '100%',
            height: '100%',
            objectFit: 'cover',
            opacity: claro ? 0.34 : 0.88,
          }}
        />
      ) : (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            background: claro
              ? 'radial-gradient(circle at 50% 44%, transparent 56%, rgba(44,28,16,0.28) 100%)'
              : 'radial-gradient(circle at 50% 42%, transparent 42%, rgba(5,3,2,0.78) 100%)',
          }}
        />
      )}
    </AbsoluteFill>
  );
};

export const CinemaLightLeakFlash: React.FC<{
  duracionesFrames: number[];
  transFrames: number;
  colorHex?: string;
}> = ({ duracionesFrames, transFrames, colorHex = '#F5C453' }) => {
  const frame = useCurrentFrame();
  const hayTex = useTexturasDisponibles();
  if (transFrames <= 0 || duracionesFrames.length <= 1) return null;
  let cursor = 0;
  let peak = 0;
  for (let i = 0; i < duracionesFrames.length - 1; i++) {
    cursor += duracionesFrames[i] - transFrames;
    const dist = Math.abs(frame - cursor);
    if (dist <= transFrames + 5) {
      peak = Math.max(peak, Math.pow(1 - dist / (transFrames + 5), 1.5) * 0.55);
    }
  }
  if (peak <= 0.01) return null;
  return (
    <AbsoluteFill
      style={{
        pointerEvents: 'none',
        zIndex: 45,
        opacity: peak,
        mixBlendMode: 'screen',
      }}
    >
      {hayTex && (
        <Img
          src={staticFile('tex/light_leak_warm.png')}
          style={{
            width: '100%',
            height: '100%',
            objectFit: 'cover',
            transform: `scale(${1.04 + peak * 0.12})`,
          }}
        />
      )}
      <div
        style={{
          position: 'absolute',
          inset: 0,
          background: `radial-gradient(circle at 68% 36%, ${colorHex}55 0%, transparent 68%)`,
        }}
      />
    </AbsoluteFill>
  );
};

export const CinemaAnnotate: React.FC<{
  type: 'highlight' | 'underline' | 'circle' | 'box' | 'strike';
  color?: string;
  strokeWidth?: number;
  startFrame?: number;
  durFrames?: number;
  children: React.ReactNode;
}> = ({
  type,
  color = 'rgba(232, 188, 90, 0.45)',
  strokeWidth = 6,
  startFrame = 6,
  durFrames = 18,
  children,
}) => {
  const frame = useCurrentFrame();
  const progress = interpolate(
    frame,
    [startFrame, startFrame + Math.max(2, durFrames)],
    [0, 1],
    {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
      easing: CINEMA_EASE,
    },
  );
  if (type === 'highlight') {
    return (
      <Highlight progress={progress} color={color} strokeWidth={strokeWidth}>
        {children}
      </Highlight>
    );
  }
  if (type === 'circle') {
    return (
      <Circle progress={progress} color={color} strokeWidth={strokeWidth}>
        {children}
      </Circle>
    );
  }
  if (type === 'box') {
    return (
      <Box progress={progress} color={color} strokeWidth={strokeWidth}>
        {children}
      </Box>
    );
  }
  if (type === 'strike') {
    return (
      <StrikeThrough progress={progress} color={color} strokeWidth={strokeWidth}>
        {children}
      </StrikeThrough>
    );
  }
  return (
    <Underline progress={progress} color={color} strokeWidth={strokeWidth}>
      {children}
    </Underline>
  );
};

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
            fontFamily: FONT_SANS,
          }}
        >
          {marcaPie}
        </div>
      )}
    </div>
  );
};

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
  maxWidth = 780,
}) => {
  const titUpper = (titulo || 'SEMANA SANTA DE MURCIA').toUpperCase();
  const fsTit = useFitTextSafe({
    text: titUpper,
    withinWidth: maxWidth - 130,
    fontFamily: FONT_SERIF,
    fontWeight: '900',
    maxFontSize: 56,
    minFontSize: 28,
    maxLines: 2,
    letterSpacing: '0.04em',
  });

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
            fontFamily: FONT_SANS,
          }}
        >
          {anio}
        </div>
      )}
      <div
        style={{
          color: cremaHex,
          fontSize: fsTit,
          lineHeight: 1.16,
          fontWeight: 900,
          fontFamily: FONT_SERIF,
          letterSpacing: '0.04em',
          textShadow: '0 4px 18px rgba(0,0,0,0.65)',
        }}
      >
        <CinemaAnnotate type="underline" color={doradoHex} strokeWidth={4} startFrame={10} durFrames={20}>
          {titUpper}
        </CinemaAnnotate>
      </div>
      <div
        style={{
          marginTop: 22,
          color: doradoHex,
          fontSize: 22,
          fontWeight: 800,
          letterSpacing: '0.24em',
          fontFamily: FONT_SANS,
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
                  fontFamily: FONT_SANS,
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
        ...(esSup ? { top: topPx ?? 210 } : { bottom: bottomPx ?? 292 }),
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
              padding: esSup ? '4px 12px' : '2px 8px',
              borderRadius: 8,
              fontSize: esSup ? fsBase : esTinta ? fsBase - 2 : fsBase,
              lineHeight: 1.18,
              fontWeight: esTinta && !isAct ? 700 : 900,
              textTransform: esSup || esTinta ? 'none' : 'uppercase',
              letterSpacing: '0.02em',
              fontFamily: esTinta ? FONT_SERIF : FONT_SANS,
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
              WebkitTextStroke:
                esSup || esTinta ? '0px transparent' : '4px #180E0A',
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
