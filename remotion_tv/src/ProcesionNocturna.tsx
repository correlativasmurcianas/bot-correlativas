import React, { useMemo } from 'react';
import {
  AbsoluteFill,
  Audio,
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
  FONT_ITALIC,
  FONT_SANS,
  FONT_SERIF,
  calcularDuracionesTransicion,
  resolveCinemaSrc,
  useFitTextSafe,
} from './CinemaKit';

export interface PalabraNocturna {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export type TipoEscenaNocturna =
  | 'hero_nocturno'
  | 'puerta_templo'
  | 'cortejo_cirios'
  | 'tambor_pulso'
  | 'detalle_espartenas'
  | 'detalle_escultura'
  | 'siluetas_epoca'
  | 'trono_hombro'
  | 'cita_documental'
  | 'cierre_sello';

export interface EscenaNocturna {
  id: string;
  tipo: TipoEscenaNocturna;
  duracionSeg: number;
  imagenFondoSrc?: string;
  imagenPasoSrc?: string;
  tituloInsignia?: string;
  subtituloInsignia?: string;
  anioGrande?: string;
  citaTexto?: string;
  citaRef?: string;
  mostrarCadenas?: boolean;
  ritmoPasoHz?: number;
  golpesTamborHz?: number;
}

export interface ProcesionNocturnaProps {
  marcaNombre: string;
  marcaSubtitulo: string;
  logoSrc?: string;
  tunicaHex: string;
  acentoHex: string;
  colorInsignia: string;
  doradoHex: string;
  escenas: EscenaNocturna[];
  palabras: PalabraNocturna[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
}

export const PROPS_DEMO_PROCESION_NOCTURNA: ProcesionNocturnaProps = {
  marcaNombre: 'LAS CORRELATIVAS',
  marcaSubtitulo: 'MURCIANAS',
  tunicaHex: '#1B191E',
  acentoHex: '#5C3478',
  colorInsignia: '#6E1D1A',
  doradoHex: '#E0B45A',
  escenas: [
    { id: 'hero', tipo: 'hero_nocturno', duracionSeg: 5.0, tituloInsignia: 'Cristo del Refugio' },
    { id: 'puerta', tipo: 'puerta_templo', duracionSeg: 5.0, tituloInsignia: 'Noche del Jueves Santo', subtituloInsignia: 'Iglesia de San Lorenzo · Murcia' },
    { id: 'cortejo', tipo: 'cortejo_cirios', duracionSeg: 4.0, ritmoPasoHz: 0.48 },
    { id: 'tambor', tipo: 'tambor_pulso', duracionSeg: 2.5, golpesTamborHz: 1.0 },
    { id: 'pies', tipo: 'detalle_espartenas', duracionSeg: 2.8, mostrarCadenas: true, ritmoPasoHz: 0.52 },
    { id: 'epoca', tipo: 'siluetas_epoca', duracionSeg: 4.5, anioGrande: '1942', tituloInsignia: 'SILENCIO ABSOLUTO' },
    { id: 'trono', tipo: 'trono_hombro', duracionSeg: 4.5, tituloInsignia: 'Estantes', ritmoPasoHz: 0.5 },
    { id: 'cita', tipo: 'cita_documental', duracionSeg: 4.0, citaTexto: '«Pero Jesús callaba»', citaRef: 'Mateo 26, 63' },
    { id: 'cierre', tipo: 'cierre_sello', duracionSeg: 5.0, tituloInsignia: 'LAS CORRELATIVAS MURCIANAS' },
  ],
  palabras: [
    { texto: 'En', inicioSeg: 0.2, finSeg: 0.42 },
    { texto: 'Murcia', inicioSeg: 0.42, finSeg: 0.9 },
    { texto: 'se', inicioSeg: 0.9, finSeg: 1.08 },
    { texto: 'apagan', inicioSeg: 1.08, finSeg: 1.55 },
    { texto: 'las', inicioSeg: 1.55, finSeg: 1.78 },
    { texto: 'luces', inicioSeg: 1.78, finSeg: 2.28 },
    { texto: 'en', inicioSeg: 2.28, finSeg: 2.45 },
    { texto: 'pleno', inicioSeg: 2.45, finSeg: 2.85 },
    { texto: 'silencio.', inicioSeg: 2.85, finSeg: 3.65 },
  ],
};

export const calcularFramesProcesionNocturna = (
  escenas: EscenaNocturna[],
  fps = 30,
): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const VelasLateralesSVG: React.FC<{ frame: number }> = ({ frame }) => {
  const velas = [
    { x: 94, y: 1520, h: 185, p: 0.0 },
    { x: 162, y: 1595, h: 135, p: 1.4 },
    { x: 918, y: 1595, h: 135, p: 2.7 },
    { x: 986, y: 1520, h: 185, p: 0.8 },
  ];
  return (
    <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
      <defs>
        <radialGradient id="haloVelaNocV3" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stopColor="#FFD270" stopOpacity="0.62" />
          <stop offset="100%" stopColor="#FF9F2E" stopOpacity="0" />
        </radialGradient>
      </defs>
      {velas.map((v, i) => {
        const fl = 0.86 + 0.16 * Math.sin(frame * 0.42 + v.p * 3) + 0.08 * Math.cos(frame * 0.71 + v.p);
        const topY = v.y - v.h;
        return (
          <g key={i}>
            <circle cx={v.x} cy={topY - 18} r={118 * fl} fill="url(#haloVelaNocV3)" />
            <rect x={v.x - 11} y={topY} width="22" height={v.h + 190} rx="5" fill="#E8DEC6" opacity="0.92" />
            <rect x={v.x - 11} y={topY} width="7" height={v.h + 190} rx="3" fill="#FFFDF6" opacity="0.52" />
            <ellipse cx={v.x} cy={topY - 18} rx={11 * fl} ry={26 * fl} fill="#FFD36B" />
            <ellipse cx={v.x} cy={topY - 12} rx={5} ry={13} fill="#FFFFFF" />
          </g>
        );
      })}
    </svg>
  );
};

const NazarenoMurciaNocturnoSVG: React.FC<{
  x: number; y: number; scale: number; tunicaHex: string; acentoHex: string;
  frame: number; fase: number; ritmoHz: number; conCirio?: boolean;
}> = ({ x, y, scale, tunicaHex, acentoHex, frame, fase, ritmoHz, conCirio = true }) => {
  const t = (frame / 30) * Math.PI * 2 * ritmoHz + fase;
  const bob = Math.sin(t) * 4.5;
  const sway = Math.sin(t * 0.5) * 1.5;
  const fl = 0.86 + 0.2 * Math.sin(frame * 0.48 + fase * 4);
  return (
    <g transform={`translate(${x} ${y + bob}) rotate(${sway}) scale(${scale})`}>
      <ellipse cx="0" cy="202" rx="46" ry="11" fill="#000000" opacity="0.5" />
      <polygon points="-38,105 38,105 44,145 -44,145" fill="#ECE6D9" stroke="#0E0B0A" strokeWidth="3" />
      <rect x="-24" y="142" width="14" height="52" rx="4" fill="#ECE6D9" />
      <rect x="10" y="142" width="14" height="52" rx="4" fill="#ECE6D9" />
      <ellipse cx="-17" cy="196" rx="13" ry="6" fill="#B59668" />
      <ellipse cx="17" cy="196" rx="13" ry="6" fill="#B59668" />
      <path d="M-36,22 Q-46,60 -48,112 L48,112 Q46,60 36,22 Z" fill={tunicaHex} stroke="#D4B06244" strokeWidth="2.4" />
      <rect x="-43" y="74" width="86" height="10" rx="4" fill={acentoHex} />
      <path d="M0,-120 L-27,26 L27,26 Z" fill={tunicaHex} stroke="#D4B06244" strokeWidth="2.4" />
      {conCirio && (
        <g transform="translate(46 -18)">
          <line x1="0" y1="20" x2="0" y2="150" stroke="#F0E6CE" strokeWidth="8" strokeLinecap="round" />
          <circle cx="0" cy="4" r={36 * fl} fill="#FFBD47" opacity="0.28" />
          <ellipse cx="0" cy="6" rx={5.5 * fl} ry={13 * fl} fill="#FFE280" />
        </g>
      )}
    </g>
  );
};

const PlacaInsignia: React.FC<{
  texto?: string;
  subtexto?: string;
  bg: string;
  dorado: string;
  top?: number;
  destacarCita?: boolean;
}> = ({ texto, subtexto, bg, dorado, top = 1165, destacarCita = false }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const pop = spring({ frame, fps, config: { damping: 16, stiffness: 130 } });
  const fsMain = useFitTextSafe({
    text: texto || '',
    withinWidth: 780,
    fontFamily: destacarCita ? FONT_ITALIC : FONT_SERIF,
    fontWeight: destacarCita ? '700' : '900',
    maxFontSize: 42,
    minFontSize: 22,
    maxLines: 2,
  });
  const fsSub = useFitTextSafe({
    text: subtexto || '',
    withinWidth: 760,
    fontFamily: FONT_SANS,
    fontWeight: '700',
    maxFontSize: 25,
    minFontSize: 16,
  });

  if (!texto) return null;

  return (
    <div style={{ position: 'absolute', top, left: 72, right: 72, display: 'flex', justifyContent: 'center', transform: `translateY(${(1 - pop) * 24}px) scale(${0.92 + 0.08 * pop})`, opacity: pop }}>
      <div style={{ backgroundColor: `${bg}EE`, border: `3.5px solid ${dorado}`, borderRadius: 16, padding: '20px 44px', textAlign: 'center', boxShadow: '0 22px 48px rgba(0,0,0,0.68)', maxWidth: 880 }}>
        <div style={{ color: '#F6EEDF', fontSize: fsMain, fontWeight: destacarCita ? 700 : 900, fontFamily: destacarCita ? FONT_ITALIC : FONT_SERIF, fontStyle: destacarCita ? 'italic' : 'normal', lineHeight: 1.18 }}>
          <CinemaAnnotate type={destacarCita ? 'highlight' : 'underline'} color={destacarCita ? `${dorado}44` : dorado} strokeWidth={destacarCita ? 34 : 4} startFrame={8} durFrames={18}>
            {texto}
          </CinemaAnnotate>
        </div>
        {subtexto && (
          <div style={{ color: dorado, fontSize: fsSub, fontWeight: 700, marginTop: 10, fontFamily: FONT_SANS }}>
            {subtexto}
          </div>
        )}
      </div>
    </div>
  );
};

const FondoFotoNocturna: React.FC<{
  src?: string;
  opacidad?: number;
  dir?: 'zoom' | 'izq' | 'der';
}> = ({ src, opacidad = 0.85, dir = 'zoom' }) => (
  <AbsoluteFill style={{ backgroundColor: '#0A0706', overflow: 'hidden' }}>
    {src ? (
      <AbsoluteFill style={{ opacity: opacidad }}>
        <CinemaPhotoStage src={src} width="100%" height="100%" fit="cover" direccion={dir} borderRadius={0} sepia={0.14} />
      </AbsoluteFill>
    ) : (
      <AbsoluteFill style={{ background: 'radial-gradient(circle at 50% 38%, #2B201C 0%, #0A0706 78%)' }} />
    )}
    <AbsoluteFill style={{ background: 'linear-gradient(180deg, rgba(6,4,4,0.84) 0%, rgba(6,4,4,0.20) 38%, rgba(6,4,4,0.34) 70%, rgba(6,4,4,0.92) 100%)' }} />
  </AbsoluteFill>
);

const EscenaNocturnaRenderer: React.FC<{
  escena: EscenaNocturna;
  props: ProcesionNocturnaProps;
  idx: number;
}> = ({ escena, props, idx }) => {
  const frame = useCurrentFrame();
  const ritmo = escena.ritmoPasoHz ?? 0.5;
  const dir = idx % 3 === 0 ? 'zoom' : idx % 3 === 1 ? 'der' : 'izq';

  return (
    <AbsoluteFill>
      <FondoFotoNocturna src={escena.imagenFondoSrc} opacidad={escena.tipo === 'siluetas_epoca' ? 0.44 : 0.82} dir={dir} />

      {escena.tipo === 'hero_nocturno' && (
        <>
          <VelasLateralesSVG frame={frame} />
          <PlacaInsignia texto={escena.tituloInsignia} subtexto={escena.subtituloInsignia} bg={props.colorInsignia} dorado={props.doradoHex} />
        </>
      )}

      {escena.tipo === 'puerta_templo' && (() => {
        const open = interpolate(frame, [0, 42], [0.06, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: CINEMA_EASE });
        return (
          <>
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              <defs>
                <linearGradient id="luzPuertaV3" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#FFE79E" />
                  <stop offset="100%" stopColor="#C97F28" />
                </linearGradient>
              </defs>
              <g transform="translate(360 660)">
                <path d={`M ${180 - open * 170},640 L ${180 - open * 170},190 Q 180,0 ${180 + open * 170},190 L ${180 + open * 170},640 Z`} fill="url(#luzPuertaV3)" opacity={open * 0.85} />
                {open > 0.25 && (
                  <>
                    <NazarenoMurciaNocturnoSVG x={115} y={405} scale={0.78} tunicaHex={props.tunicaHex} acentoHex={props.acentoHex} frame={frame} fase={0} ritmoHz={ritmo} />
                    <NazarenoMurciaNocturnoSVG x={245} y={405} scale={0.78} tunicaHex={props.tunicaHex} acentoHex={props.acentoHex} frame={frame} fase={1.1} ritmoHz={ritmo} />
                  </>
                )}
              </g>
            </svg>
            <PlacaInsignia texto={escena.tituloInsignia} subtexto={escena.subtituloInsignia} bg={props.colorInsignia} dorado={props.doradoHex} top={1160} />
          </>
        );
      })()}

      {escena.tipo === 'cortejo_cirios' && (
        <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
          {[0.58, 0.72, 0.88, 1.05].map((sc, i) => (
            <React.Fragment key={i}>
              <NazarenoMurciaNocturnoSVG x={280 - i * 48} y={920 + i * 108} scale={sc} tunicaHex={props.tunicaHex} acentoHex={props.acentoHex} frame={frame} fase={i * 0.9} ritmoHz={ritmo} />
              <NazarenoMurciaNocturnoSVG x={800 + i * 48} y={920 + i * 108} scale={sc} tunicaHex={props.tunicaHex} acentoHex={props.acentoHex} frame={frame} fase={i * 0.9 + 1.5} ritmoHz={ritmo} />
            </React.Fragment>
          ))}
        </svg>
      )}

      {escena.tipo === 'tambor_pulso' && (() => {
        const hz = escena.golpesTamborHz ?? 1.0;
        const hit = Math.pow(Math.abs(Math.sin((frame / 30) * Math.PI * hz)), 8);
        return (
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <circle cx="540" cy="1080" r={190 + hit * 220} fill="none" stroke={props.doradoHex} strokeWidth="6" opacity={(1 - hit) * 0.65} />
            <g transform={`translate(540 1080) scale(${1 + hit * 0.09})`}>
              <rect x="-170" y="-85" width="340" height="185" rx="18" fill={props.colorInsignia} stroke="#1B0E0C" strokeWidth="10" />
              <ellipse cx="0" cy="-85" rx="170" ry="38" fill="#EFE4CC" stroke={props.doradoHex} strokeWidth="8" />
              <polyline points="-150,-62 -100,90 -50,-56 0,90 50,-56 100,90 150,-62" fill="none" stroke="#F5EBD6" strokeWidth="7" strokeLinejoin="round" />
              <ellipse cx="0" cy="100" rx="170" ry="30" fill="none" stroke={props.doradoHex} strokeWidth="8" />
            </g>
          </svg>
        );
      })()}

      {escena.tipo === 'detalle_espartenas' && (() => {
        const step = Math.sin((frame / 30) * Math.PI * 2 * ritmo);
        return (
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <rect x="0" y="1020" width="1080" height="900" fill="#2A221E" />
            {Array.from({ length: 18 }).map((_, i) => (
              <ellipse key={i} cx={60 + (i % 6) * 190} cy={1180 + Math.floor(i / 6) * 140} rx="78" ry="42" fill="#4B4039" stroke="#181310" strokeWidth="4" />
            ))}
            <g transform={`translate(0 ${step * 18})`}>
              <rect x="260" y="680" width="94" height="470" rx="18" fill="#EFE8DA" stroke="#181310" strokeWidth="6" />
              <ellipse cx="320" cy="1160" rx="115" ry="44" fill="#C9A875" stroke="#181310" strokeWidth="6" />
            </g>
            <g transform={`translate(0 ${-step * 18})`}>
              <rect x="520" y="680" width="94" height="470" rx="18" fill="#EFE8DA" stroke="#181310" strokeWidth="6" />
              <ellipse cx="580" cy="1160" rx="115" ry="44" fill="#C9A875" stroke="#181310" strokeWidth="6" />
            </g>
            {escena.mostrarCadenas && (
              <path d={`M 240,1220 Q 430,${1340 + Math.abs(step) * 26} 620,1210`} fill="none" stroke="#9EA4AA" strokeWidth="18" strokeDasharray="24 14" strokeLinecap="round" />
            )}
          </svg>
        );
      })()}

      {escena.tipo === 'detalle_escultura' && (
        <PlacaInsignia texto={escena.tituloInsignia} subtexto={escena.subtituloInsignia} bg={props.colorInsignia} dorado={props.doradoHex} />
      )}

      {escena.tipo === 'siluetas_epoca' && (
        <>
          <div style={{ position: 'absolute', top: 470, left: 0, right: 0, display: 'flex', justifyContent: 'center' }}>
            <CinemaAnnotate type="circle" color={props.doradoHex} strokeWidth={5} startFrame={8} durFrames={20}>
              <div style={{ backgroundColor: `${props.colorInsignia}EE`, border: `4px solid ${props.doradoHex}`, borderRadius: 20, padding: '18px 68px', color: '#F8F1E3', fontSize: 102, fontWeight: 900, fontFamily: FONT_SERIF, boxShadow: '0 22px 48px rgba(0,0,0,0.65)' }}>
                {escena.anioGrande || '1942'}
              </div>
            </CinemaAnnotate>
          </div>
          <PlacaInsignia texto={escena.tituloInsignia} subtexto={escena.subtituloInsignia} bg={props.colorInsignia} dorado={props.doradoHex} top={740} />
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            {[170, 390, 690, 910].map((sx, i) => (
              <g key={i} transform={`translate(${sx} ${1340 - (i === 1 || i === 2 ? 24 : 0)})`}>
                <rect x="-78" y="0" width="156" height="420" rx="58" fill="#120E0D" />
                <circle cx="0" cy="-42" r="46" fill="#120E0D" />
                <rect x="-70" y="-66" width="140" height="14" rx="7" fill="#120E0D" />
                <rect x="-42" y="-104" width="84" height="42" rx="8" fill="#120E0D" />
              </g>
            ))}
          </svg>
        </>
      )}

      {escena.tipo === 'trono_hombro' && (() => {
        const swayY = Math.sin((frame / 30) * Math.PI * 2 * ritmo) * 7;
        return (
          <>
            {escena.imagenPasoSrc && (
              <div style={{ position: 'absolute', top: 430 + swayY, left: 160, right: 160, display: 'flex', justifyContent: 'center' }}>
                <CinemaPhotoStage src={escena.imagenPasoSrc} width={680} height={580} fit="contain" direccion="zoom" borderRadius={14} />
              </div>
            )}
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              <g transform={`translate(0 ${swayY})`}>
                <rect x="110" y="1060" width="860" height="66" rx="14" fill="#5D331B" stroke={props.doradoHex} strokeWidth="5" />
              </g>
              {[220, 420, 660, 860].map((ex, idx) => (
                <NazarenoMurciaNocturnoSVG key={idx} x={ex} y={1255} scale={0.92} tunicaHex={props.tunicaHex} acentoHex={props.acentoHex} frame={frame} fase={idx * 0.2} ritmoHz={ritmo} conCirio={false} />
              ))}
            </svg>
            <PlacaInsignia texto={escena.tituloInsignia} subtexto={escena.subtituloInsignia} bg={props.colorInsignia} dorado={props.doradoHex} top={1040} />
          </>
        );
      })()}

      {escena.tipo === 'cita_documental' && (
        <PlacaInsignia texto={escena.citaTexto} subtexto={escena.citaRef} bg={props.colorInsignia} dorado={props.doradoHex} top={980} destacarCita />
      )}

      {escena.tipo === 'cierre_sello' && (
        <>
          <VelasLateralesSVG frame={frame} />
          <div style={{ position: 'absolute', top: 880, left: 0, right: 0, display: 'flex', justifyContent: 'center' }}>
            <div style={{ width: 390, height: 390, borderRadius: 999, backgroundColor: '#160E0C', border: `6px solid ${props.doradoHex}`, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', textAlign: 'center', padding: 28, boxShadow: '0 28px 60px rgba(0,0,0,0.74)' }}>
              {props.logoSrc ? (
                <Img src={resolveCinemaSrc(props.logoSrc)} style={{ width: 230, height: 230, objectFit: 'contain', borderRadius: 999 }} />
              ) : (
                <>
                  <div style={{ color: props.doradoHex, fontSize: 34, fontWeight: 900, fontFamily: FONT_SERIF }}>{props.marcaNombre}</div>
                  <div style={{ color: '#F5EBD6', fontSize: 22, fontWeight: 700, marginTop: 10, letterSpacing: 3, fontFamily: FONT_SANS }}>{props.marcaSubtitulo}</div>
                </>
              )}
            </div>
          </div>
        </>
      )}

      <CinemaAtmosphere doradoHex={props.doradoHex} opacidadGrano={0.24} />
    </AbsoluteFill>
  );
};

export const ProcesionNocturna: React.FC<ProcesionNocturnaProps> = (props) => {
  const { fps } = useVideoConfig();
  const { duracionesFrames, transFrames } = useMemo(
    () => calcularDuracionesTransicion(props.escenas.map((e) => e.duracionSeg), fps, 14),
    [props.escenas, fps],
  );

  return (
    <AbsoluteFill style={{ backgroundColor: '#0A0706' }}>
      <TransitionSeries>
        {props.escenas.map((esc, idx) => (
          <React.Fragment key={esc.id}>
            <TransitionSeries.Sequence durationInFrames={duracionesFrames[idx]}>
              <EscenaNocturnaRenderer escena={esc} props={props} idx={idx} />
            </TransitionSeries.Sequence>
            {idx < props.escenas.length - 1 && transFrames > 0 && (
              <TransitionSeries.Transition
                presentation={idx % 3 === 0 ? fade() : slide({ direction: 'from-bottom' })}
                timing={
                  idx % 3 === 0
                    ? linearTiming({ durationInFrames: transFrames })
                    : springTiming({ config: { damping: 24, stiffness: 150 }, durationInFrames: transFrames })
                }
                motionBlur={idx % 3 === 0 ? undefined : CINEMA_SLIDE_BLUR}
              />
            )}
          </React.Fragment>
        ))}
      </TransitionSeries>

      <CinemaLightLeakFlash duracionesFrames={duracionesFrames} transFrames={transFrames} colorHex={props.doradoHex} />
      <CinemaKaraokeSafe palabras={props.palabras} doradoHex={props.doradoHex} cremaHex="#F4EFE6" estilo="seleccion_superior" topPx={215} />
      <CinemaProgressRail colorHex={props.doradoHex} bottomPx={208} marcaPie="@LASCORRELATIVASMURCIANAS" />
      {props.audioVozSrc && <Audio src={resolveCinemaSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveCinemaSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.14} loop />}
    </AbsoluteFill>
  );
};
