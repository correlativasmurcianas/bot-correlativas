import React, { useMemo } from 'react';
import {
  AbsoluteFill,
  Audio,
  Easing,
  Img,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import { TransitionSeries, linearTiming, springTiming } from '@remotion/transitions';
import { fade } from '@remotion/transitions/fade';
import { slide } from '@remotion/transitions/slide';
import {
  CINEMA_EASE,
  CINEMA_SLIDE_BLUR,
  CinemaAnnotate,
  CinemaAtmosphere,
  CinemaKaraokeSafe,
  CinemaLightLeakFlash,
  CinemaPhotoStage,
  CinemaProgressRail,
  CinemaRainLayer,
  FONT_SANS,
  FONT_SERIF,
  calcularDuracionesTransicion,
  resolveCinemaSrc,
  useFitTextSafe,
} from './CinemaKit';

export interface PalabraAtmosferica {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export type TipoEscenaAtmosferica =
  | 'edificio_lluvia'
  | 'pasillo_linterna'
  | 'escalera_cenital'
  | 'silueta_dato'
  | 'bosque_pullback'
  | 'escalera_lateral'
  | 'carro_silueta'
  | 'magnetofono_ondas'
  | 'pozo_cenital'
  | 'cierre_medallon';

export interface EscenaAtmosferica {
  id: string;
  tipo: TipoEscenaAtmosferica;
  duracionSeg: number;
  imagenFondoSrc?: string;
  imagenIconoSrc?: string;
  anioTexto?: string;
  etiquetaInferior?: string;
  mostrarLluvia?: boolean;
  mostrarRec?: boolean;
}

export interface CronicaAtmosfericaProps {
  marcaNombre: string;
  marcaSubtitulo: string;
  logoSrc?: string;
  colorCartelCrema: string;
  colorPalabraActiva: string;
  doradoHex: string;
  tunicaHex: string;
  acentoHex: string;
  tunicaLarga?: boolean;
  escenas: EscenaAtmosferica[];
  palabras: PalabraAtmosferica[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
}

export const PROPS_DEMO_CRONICA_ATMOSFERICA: CronicaAtmosfericaProps = {
  marcaNombre: 'LAS CORRELATIVAS',
  marcaSubtitulo: 'MURCIANAS',
  colorCartelCrema: '#E5D3AD',
  colorPalabraActiva: '#8B1E1E',
  doradoHex: '#E0B45A',
  tunicaHex: '#1B191E',
  acentoHex: '#5C3478',
  tunicaLarga: true,
  escenas: [
    { id: 'ed', tipo: 'edificio_lluvia', duracionSeg: 4.5, mostrarLluvia: true },
    { id: 'pas', tipo: 'pasillo_linterna', duracionSeg: 4.5 },
    { id: 'bos', tipo: 'bosque_pullback', duracionSeg: 4.5, mostrarLluvia: true },
    { id: 'mag', tipo: 'magnetofono_ondas', duracionSeg: 4.5, mostrarRec: true },
    { id: 'cie', tipo: 'cierre_medallon', duracionSeg: 4.0, mostrarLluvia: true },
  ],
  palabras: [
    { texto: '¿Sabías', inicioSeg: 0.1, finSeg: 0.55 },
    { texto: 'que', inicioSeg: 0.55, finSeg: 0.72 },
    { texto: 'en', inicioSeg: 0.72, finSeg: 0.88 },
    { texto: 'Sierra', inicioSeg: 0.88, finSeg: 1.3 },
    { texto: 'Espuña', inicioSeg: 1.3, finSeg: 1.78 },
    { texto: 'hay', inicioSeg: 1.78, finSeg: 2.0 },
    { texto: 'un', inicioSeg: 2.0, finSeg: 2.18 },
    { texto: 'antiguo', inicioSeg: 2.18, finSeg: 2.68 },
    { texto: 'sanatorio?', inicioSeg: 2.68, finSeg: 3.55 },
  ],
};

export const calcularFramesCronicaAtmosferica = (
  escenas: EscenaAtmosferica[],
  fps = 30,
): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const SiluetaEdificioSVG: React.FC<{ frame: number; yOffset?: number; scale?: number }> = ({
  frame,
  yOffset = 0,
  scale = 1,
}) => {
  const glow = 0.72 + 0.18 * Math.sin(frame / 22);
  return (
    <g transform={`translate(540 ${940 + yOffset}) scale(${scale}) translate(-540 -940)`}>
      <rect x="60" y="760" width="960" height="390" fill="#2A2422" stroke="#110E0D" strokeWidth="6" />
      <rect x="42" y="736" width="996" height="32" fill="#171413" />
      <rect x="415" y="455" width="250" height="695" fill="#352D29" stroke="#110E0D" strokeWidth="6" />
      <rect x="395" y="432" width="290" height="28" fill="#171413" />
      {[530, 665, 815].map((vy, row) => (
        <g key={row}>
          {[465, 555].map((vx, col) => {
            const lit = (row === 1 && col === 0) || (row === 0 && col === 1);
            return (
              <rect
                key={`${row}-${col}`}
                x={vx}
                y={vy}
                width="56"
                height="92"
                fill={lit ? '#F6CA6A' : '#120F0E'}
                opacity={lit ? glow : 1}
                stroke="#161210"
                strokeWidth="4"
              />
            );
          })}
        </g>
      ))}
      {[120, 210, 300, 720, 810, 900].map((vx, idx) => (
        <React.Fragment key={idx}>
          <rect
            x={vx}
            y="815"
            width="52"
            height="86"
            fill={idx === 2 || idx === 4 ? '#F0BE59' : '#110E0E'}
            opacity={idx === 2 || idx === 4 ? glow : 1}
            stroke="#151210"
            strokeWidth="3"
          />
          <rect x={vx} y="960" width="52" height="92" fill="#110E0E" stroke="#151210" strokeWidth="3" />
        </React.Fragment>
      ))}
    </g>
  );
};

const SiluetaDatoBlock: React.FC<{
  escena: EscenaAtmosferica;
  props: CronicaAtmosfericaProps;
}> = ({ escena, props }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const pop = spring({ frame, fps, config: { damping: 14, stiffness: 120 } });
  const etq = escena.etiquetaInferior || '';
  const fsEtq = useFitTextSafe({
    text: etq,
    withinWidth: 820,
    fontFamily: FONT_SERIF,
    fontWeight: '900',
    maxFontSize: 38,
    minFontSize: 22,
    maxLines: 2,
  });

  return (
    <div style={{ position: 'absolute', top: 510, left: 68, right: 68, display: 'flex', flexDirection: 'column', alignItems: 'center', transform: `scale(${0.86 + 0.14 * pop})` }}>
      {escena.imagenIconoSrc ? (
        <CinemaPhotoStage src={escena.imagenIconoSrc} width={520} height={640} fit="contain" />
      ) : (
        <svg width="460" height="680" viewBox="0 0 460 680">
          <circle cx="230" cy="140" r="78" fill="#0D0A09" stroke={props.doradoHex} strokeWidth="6" />
          <path d="M120,245 Q230,210 340,245 L385,640 L75,640 Z" fill="#0D0A09" stroke={props.doradoHex} strokeWidth="6" />
        </svg>
      )}
      {etq && (
        <div style={{ marginTop: 26, color: props.colorCartelCrema, fontSize: fsEtq, fontWeight: 900, fontFamily: FONT_SERIF, textAlign: 'center' }}>
          <CinemaAnnotate type="underline" color={props.doradoHex} strokeWidth={4} startFrame={8} durFrames={18}>
            {etq}
          </CinemaAnnotate>
        </div>
      )}
    </div>
  );
};

const CierreMedallonBlock: React.FC<{ props: CronicaAtmosfericaProps }> = ({ props }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const pop = spring({ frame, fps, config: { damping: 15, stiffness: 120 } });
  const fsMarca = useFitTextSafe({
    text: props.marcaNombre,
    withinWidth: 360,
    fontFamily: FONT_SERIF,
    fontWeight: '900',
    maxFontSize: 40,
    minFontSize: 24,
    maxLines: 2,
  });

  return (
    <div style={{ position: 'absolute', top: 680, left: 0, right: 0, display: 'flex', justifyContent: 'center', transform: `scale(${0.88 + 0.12 * pop})`, opacity: pop }}>
      <div style={{ width: 440, height: 440, borderRadius: 999, backgroundColor: props.colorCartelCrema, border: `10px solid ${props.colorPalabraActiva}`, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', textAlign: 'center', padding: 28, boxShadow: '0 24px 60px rgba(0,0,0,0.72)' }}>
        {props.logoSrc ? (
          <Img src={resolveCinemaSrc(props.logoSrc)} style={{ width: 280, height: 280, objectFit: 'contain', borderRadius: 999 }} />
        ) : (
          <>
            <div style={{ color: props.colorPalabraActiva, fontSize: fsMarca, fontWeight: 900, fontFamily: FONT_SERIF, lineHeight: 1.12 }}>{props.marcaNombre}</div>
            <div style={{ color: '#241B14', fontSize: 24, fontWeight: 800, marginTop: 14, letterSpacing: 3, fontFamily: FONT_SANS }}>{props.marcaSubtitulo}</div>
          </>
        )}
      </div>
    </div>
  );
};

const EscenaAtmosfericaRenderer: React.FC<{
  escena: EscenaAtmosferica;
  props: CronicaAtmosfericaProps;
}> = ({ escena, props }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const p = interpolate(frame, [0, Math.max(1, durationInFrames - 1)], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: Easing.inOut(Easing.sin),
  });

  return (
    <AbsoluteFill style={{ backgroundColor: '#0A0D10', overflow: 'hidden' }}>
      <AbsoluteFill style={{ background: 'linear-gradient(180deg, #0D1419 0%, #1F2224 46%, #100E0D 100%)' }} />

      {escena.imagenFondoSrc && (
        <AbsoluteFill style={{ opacity: 0.48 }}>
          <CinemaPhotoStage src={escena.imagenFondoSrc} width="100%" height="100%" fit="cover" direccion="zoom" borderRadius={0} sepia={0.14} />
        </AbsoluteFill>
      )}

      {escena.tipo === 'edificio_lluvia' && (
        <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
          <circle cx="880" cy="490" r="64" fill="#EFE4CC" opacity="0.86" />
          <path d="M0,1040 Q260,820 540,940 Q820,820 1080,1020 L1080,1920 L0,1920 Z" fill="#131618" />
          <SiluetaEdificioSVG frame={frame} yOffset={80} scale={1 + p * 0.06} />
          <rect x="0" y="1230" width="1080" height="690" fill="#101112" />
        </svg>
      )}

      {escena.tipo === 'pasillo_linterna' && (() => {
        const beamX = 560 + Math.sin(frame / 18) * 185 + Math.cos(frame / 7) * 14;
        const beamY = 930 + Math.cos(frame / 26) * 65 + Math.sin(frame / 9) * 10;
        return (
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <defs>
              <radialGradient id="hazLinternaV3" cx="50%" cy="50%" r="50%">
                <stop offset="0%" stopColor="#FFEFA8" stopOpacity="0.82" />
                <stop offset="100%" stopColor="#FFEFA8" stopOpacity="0" />
              </radialGradient>
            </defs>
            <polygon points="0,300 410,690 410,1180 0,1640" fill="#131919" />
            <polygon points="1080,300 670,690 670,1180 1080,1640" fill="#131919" />
            <polygon points="0,1640 410,1180 670,1180 1080,1640" fill="#1C1A16" />
            <rect x="410" y="690" width="260" height="490" fill="#0B0F0F" />
            <rect x="480" y="760" width="120" height="180" fill="#293E3F" />
            <polygon points={`410,1120 ${beamX - 180},${beamY - 170} ${beamX + 180},${beamY + 170}`} fill="#FFEFA8" opacity="0.22" />
            <circle cx={beamX} cy={beamY} r="245" fill="url(#hazLinternaV3)" />
          </svg>
        );
      })()}

      {escena.tipo === 'escalera_cenital' && (
        <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
          <g transform={`translate(540 960) rotate(${frame * 0.7}) scale(${1.0 + p * 0.5})`}>
            {Array.from({ length: 12 }).map((_, i) => {
              const sz = 920 - i * 68;
              return <rect key={i} x={-sz / 2} y={-sz / 2} width={sz} height={sz} fill={i % 2 === 0 ? '#181E24' : '#262F38'} stroke="#0C1013" strokeWidth="6" />;
            })}
            <rect x="-92" y="-92" width="184" height="184" fill="#698599" opacity="0.82" />
          </g>
        </svg>
      )}

      {escena.tipo === 'silueta_dato' && <SiluetaDatoBlock escena={escena} props={props} />}

      {escena.tipo === 'bosque_pullback' && (
        <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
          <path d="M0,780 Q280,540 540,690 Q830,520 1080,740 L1080,1920 L0,1920 Z" fill="#172026" />
          <g transform={`translate(0 ${p * -90})`}>
            <SiluetaEdificioSVG frame={frame} yOffset={-180} scale={0.46} />
          </g>
          <g transform={`translate(0 ${-p * 300})`}>
            {Array.from({ length: 16 }).map((_, i) => (
              <g key={i} transform={`translate(${i * 85 - 60} ${1120 + (i % 3) * 145})`}>
                <rect x="-8" y="0" width="16" height={240 + (i % 4) * 55} fill="#080A0B" />
                <ellipse cx="0" cy="-10" rx="88" ry="30" fill="#0A0E0E" />
              </g>
            ))}
          </g>
        </svg>
      )}

      {escena.tipo === 'escalera_lateral' && (
        <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
          <polygon points="0,1920 1080,1920 1080,860 0,1520" fill="#151210" />
          {Array.from({ length: 10 }).map((_, i) => (
            <rect key={i} x={i * 112} y={1440 - i * 62} width="120" height="68" fill="#2A221C" stroke="#0C0908" strokeWidth="4" />
          ))}
        </svg>
      )}

      {escena.tipo === 'carro_silueta' && (() => {
        const cartX = interpolate(frame, [0, Math.max(1, durationInFrames - 1)], [-160, 1080], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: CINEMA_EASE });
        return (
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <circle cx="210" cy="490" r="56" fill="#E6DAC0" opacity="0.72" />
            <rect x="0" y="1180" width="1080" height="740" fill="#2A1F16" />
            <g transform={`translate(${cartX} 1085)`}>
              <rect x="-280" y="-42" width="320" height="90" rx="8" fill="#17110D" />
              <g transform={`translate(-120 72) rotate(${frame * 4.2})`}>
                <circle cx="0" cy="0" r="88" fill="none" stroke="#0D0907" strokeWidth="16" />
              </g>
            </g>
          </svg>
        );
      })()}

      {escena.tipo === 'magnetofono_ondas' && (() => {
        const rot = frame * 3.8;
        const vuDeg = -28 + Math.sin(frame * 0.6) * 24 + Math.cos(frame * 1.1) * 10;
        const wavePts = Array.from({ length: 48 })
          .map((_, i) => `${60 + i * 20},${780 + Math.sin(frame * 0.5 + i * 0.8) * (14 + Math.abs(Math.sin(frame * 0.35 + i * 0.55)) * 78)}`)
          .join(' ');
        return (
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <polyline points={wavePts} fill="none" stroke={props.colorCartelCrema} strokeWidth="6" opacity="0.88" />
            <g transform="translate(170 960)">
              <rect x="0" y="0" width="740" height="470" rx="34" fill="#2A2622" stroke="#110E0C" strokeWidth="10" />
              {[220, 520].map((cx) => (
                <g key={cx} transform={`translate(${cx} 150) rotate(${rot})`}>
                  <circle cx="0" cy="0" r="82" fill="#2E2924" stroke="#8E8170" strokeWidth="8" />
                  {[0, 120, 240].map((a) => (
                    <circle key={a} cx={Math.cos((a * Math.PI) / 180) * 44} cy={Math.sin((a * Math.PI) / 180) * 44} r="14" fill="#0F0D0C" />
                  ))}
                </g>
              ))}
              <rect x="190" y="270" width="230" height="118" rx="12" fill="#E8D8B5" stroke="#4D4236" strokeWidth="6" />
              <g transform={`translate(305 372) rotate(${vuDeg})`}>
                <line x1="0" y1="0" x2="0" y2="-84" stroke="#8B1E1E" strokeWidth="6" strokeLinecap="round" />
              </g>
              {escena.mostrarRec && (
                <g>
                  <circle cx="520" cy="322" r="18" fill="#E63946" opacity={0.45 + 0.55 * Math.abs(Math.sin(frame / 10))} />
                  <text x="554" y="332" fill="#E8D8B5" fontSize="30" fontWeight="900" fontFamily={FONT_SANS}>REC</text>
                </g>
              )}
            </g>
          </svg>
        );
      })()}

      {escena.tipo === 'pozo_cenital' && (
        <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
          <g transform={`translate(540 960) scale(${1.0 + p * 0.9})`}>
            {[460, 390, 320, 250, 180].map((r, i) => (
              <circle key={i} cx="0" cy="0" r={r} fill="none" stroke={i % 2 === 0 ? '#46423D' : '#2C2926'} strokeWidth="68" />
            ))}
            <circle cx="0" cy="0" r="165" fill="#050607" />
          </g>
        </svg>
      )}

      {escena.tipo === 'cierre_medallon' && (
        <>
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <SiluetaEdificioSVG frame={frame} yOffset={-120} scale={0.62} />
            <rect x="0" y="1060" width="1080" height="860" fill="#090D0E" />
          </svg>
          <CierreMedallonBlock props={props} />
        </>
      )}

      {escena.mostrarLluvia && <CinemaRainLayer intensidad={54} />}
      <CinemaAtmosphere doradoHex={props.doradoHex} opacidadGrano={0.24} />
    </AbsoluteFill>
  );
};

export const CronicaAtmosferica: React.FC<CronicaAtmosfericaProps> = (props) => {
  const { fps } = useVideoConfig();
  const { duracionesFrames, transFrames } = useMemo(
    () => calcularDuracionesTransicion(props.escenas.map((e) => e.duracionSeg), fps, 12),
    [props.escenas, fps],
  );

  return (
    <AbsoluteFill style={{ backgroundColor: '#0A0D10' }}>
      <TransitionSeries>
        {props.escenas.map((esc, idx) => (
          <React.Fragment key={esc.id}>
            <TransitionSeries.Sequence durationInFrames={duracionesFrames[idx]}>
              <EscenaAtmosfericaRenderer escena={esc} props={props} />
            </TransitionSeries.Sequence>
            {idx < props.escenas.length - 1 && transFrames > 0 && (
              <TransitionSeries.Transition
                presentation={idx % 2 === 0 ? fade() : slide({ direction: 'from-bottom' })}
                timing={
                  idx % 2 === 0
                    ? linearTiming({ durationInFrames: transFrames })
                    : springTiming({ config: { damping: 24, stiffness: 160 }, durationInFrames: transFrames })
                }
                motionBlur={idx % 2 === 0 ? undefined : CINEMA_SLIDE_BLUR}
              />
            )}
          </React.Fragment>
        ))}
      </TransitionSeries>

      <CinemaLightLeakFlash duracionesFrames={duracionesFrames} transFrames={transFrames} colorHex={props.doradoHex} />
      <CinemaKaraokeSafe
        palabras={props.palabras}
        doradoHex={props.doradoHex}
        cremaHex={props.colorCartelCrema}
        colorActiva={props.colorPalabraActiva}
        estilo="cartel_crema"
        topPx={188}
      />
      <CinemaProgressRail colorHex={props.doradoHex} bottomPx={208} marcaPie="@LASCORRELATIVASMURCIANAS" cremaHex={props.colorCartelCrema} />
      {props.audioVozSrc && <Audio src={resolveCinemaSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveCinemaSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.13} loop />}
    </AbsoluteFill>
  );
};
