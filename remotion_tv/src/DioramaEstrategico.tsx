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
  CinemaProgressRail,
  FONT_SANS,
  FONT_SERIF,
  calcularDuracionesTransicion,
  resolveCinemaSrc,
  useFitTextSafe,
} from './CinemaKit';

export interface PalabraEstrategica {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export type TipoEscenaEstrategica =
  | 'marcha_perspectiva'
  | 'isla_contador'
  | 'cita_impacto'
  | 'excavacion_hallazgo'
  | 'hielo_o_contraste'
  | 'amanecer_rayos'
  | 'cortejo_lateral';

export interface EscenaEstrategica {
  id: string;
  tipo: TipoEscenaEstrategica;
  duracionSeg: number;
  etiquetaPildora?: string;
  subPildora?: string;
  contadorObjetivo?: number;
  etiquetaContador?: string;
  etiquetaLugar?: string;
  citaGigante?: string;
  imagenHallazgoSrc?: string;
  mostrarCabo?: boolean;
  etiquetaCabo?: string;
  etiquetaEstantes?: string;
  esNoche?: boolean;
  ritmoPasoHz?: number;
}

export interface DioramaEstrategicoProps {
  tituloTimeline: string;
  timelineAnios: number[];
  anioActivo: number;
  colorAcento: string;
  tunicaHex: string;
  acentoCofradiaHex: string;
  tunicaLarga?: boolean;
  escenas: EscenaEstrategica[];
  palabras: PalabraEstrategica[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
}

export const PROPS_DEMO_DIORAMA_ESTRATEGICO: DioramaEstrategicoProps = {
  tituloTimeline: 'EFEMÉRIDE HISTÓRICA',
  timelineAnios: [1560, 1585, 1595],
  anioActivo: 1585,
  colorAcento: '#B82924',
  tunicaHex: '#4B2668',
  acentoCofradiaHex: '#D4B062',
  tunicaLarga: false,
  escenas: [
    { id: 'marcha', tipo: 'marcha_perspectiva', duracionSeg: 4.5, etiquetaPildora: '8 DE DICIEMBRE', esNoche: true },
    { id: 'isla', tipo: 'isla_contador', duracionSeg: 5.0, contadorObjetivo: 5000, etiquetaContador: 'ESTANTES', etiquetaLugar: 'MURCIA', esNoche: true },
    { id: 'cita', tipo: 'cita_impacto', duracionSeg: 3.5, citaGigante: '«MEMORIA VIVA DE MURCIA»', esNoche: true },
    { id: 'cortejo', tipo: 'cortejo_lateral', duracionSeg: 4.8, etiquetaPildora: 'CORTEJO HISTÓRICO', mostrarCabo: true, esNoche: true, ritmoPasoHz: 0.72 },
    { id: 'amanecer', tipo: 'amanecer_rayos', duracionSeg: 4.2, etiquetaPildora: 'ARCHIVO DE MURCIA', subPildora: 'SEMANA SANTA' },
  ],
  palabras: [
    { texto: '¿Sabes', inicioSeg: 0.1, finSeg: 0.45 },
    { texto: 'cómo', inicioSeg: 0.45, finSeg: 0.75 },
    { texto: 'salió', inicioSeg: 0.75, finSeg: 1.15 },
    { texto: 'este', inicioSeg: 1.15, finSeg: 1.55 },
    { texto: 'cortejo?', inicioSeg: 1.55, finSeg: 2.35 },
  ],
};

export const calcularFramesDioramaEstrategico = (escenas: EscenaEstrategica[], fps = 30): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const FocoCenitalVolumetrico: React.FC<{ amanecer?: boolean }> = ({ amanecer = false }) => (
  <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
    <defs>
      <linearGradient id="hazCenitalV3" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stopColor={amanecer ? '#FFE499' : '#CBE6FA'} stopOpacity={amanecer ? '0.40' : '0.24'} />
        <stop offset="100%" stopColor={amanecer ? '#FFBA47' : '#3C6A8C'} stopOpacity="0" />
      </linearGradient>
    </defs>
    <polygon points="455,0 625,0 980,1450 100,1450" fill="url(#hazCenitalV3)" />
  </svg>
);

const CitaImpactoBlock: React.FC<{ cita?: string }> = ({ cita }) => {
  const fs = useFitTextSafe({
    text: cita || 'MEMORIA DE MURCIA',
    withinWidth: 880,
    fontFamily: FONT_SERIF,
    fontWeight: '900',
    maxFontSize: 60,
    minFontSize: 30,
    maxLines: 3,
  });
  return (
    <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: '0 84px', textAlign: 'center' }}>
      <div style={{ color: '#FFFFFF', fontSize: fs, fontWeight: 900, lineHeight: 1.18, fontFamily: FONT_SERIF, textShadow: '0 10px 30px rgba(0,0,0,0.8)' }}>
        <CinemaAnnotate type="highlight" color="rgba(184, 41, 36, 0.45)" startFrame={8} durFrames={18}>
          {cita || 'MEMORIA HISTÓRICA DE MURCIA'}
        </CinemaAnnotate>
      </div>
    </div>
  );
};

const EscenaEstrategicaRenderer: React.FC<{ escena: EscenaEstrategica; props: DioramaEstrategicoProps }> = ({
  escena,
  props,
}) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const p = interpolate(frame, [0, Math.max(1, durationInFrames - 1)], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: CINEMA_EASE,
  });
  const ent = spring({ frame, fps, config: { damping: 15, stiffness: 120 } });
  const esAmanecer = escena.tipo === 'amanecer_rayos';

  return (
    <AbsoluteFill style={{ background: esAmanecer ? 'linear-gradient(180deg, #523026 0%, #9E5E36 56%, #2C221C 100%)' : 'linear-gradient(180deg, #061221 0%, #0A1D33 58%, #040B14 100%)', overflow: 'hidden' }}>
      <FocoCenitalVolumetrico amanecer={esAmanecer} />

      {escena.tipo === 'marcha_perspectiva' && (
        <>
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <rect x="0" y="1090" width="1080" height="830" fill="#0B1E33" />
            {[160, 320, 480, 640, 800, 960].map((fx, i) => {
              const paso = Math.sin((frame / 30) * Math.PI * 2 * 1.1 + i * 0.4);
              const shift = ((frame * 2.2 + fx) % 1160) - 60;
              return (
                <g key={i} transform={`translate(${shift} ${1010 + Math.abs(paso) * -7})`}>
                  <ellipse cx="0" cy="146" rx="28" ry="6" fill="#000000" opacity="0.4" />
                  <rect x="-18" y="0" width="36" height="82" rx="8" fill={props.colorAcento} stroke="#0B0E12" strokeWidth="3" />
                  <circle cx="0" cy="-24" r="18" fill="#E6C3A0" />
                  <line x1="-10" y1="82" x2={-10 + paso * 13} y2="145" stroke="#1E242B" strokeWidth="10" strokeLinecap="round" />
                  <line x1="10" y1="82" x2={10 - paso * 13} y2="145" stroke="#1E242B" strokeWidth="10" strokeLinecap="round" />
                </g>
              );
            })}
          </svg>
          {escena.etiquetaPildora && (
            <div style={{ position: 'absolute', top: 610, left: 68, right: 68, display: 'flex', justifyContent: 'center', transform: `scale(${0.88 + 0.12 * ent})` }}>
              <div style={{ backgroundColor: 'rgba(12,24,42,0.88)', border: '3px solid #A4B9CE', borderRadius: 999, padding: '14px 42px', color: '#FFFFFF', fontSize: 32, fontWeight: 900, letterSpacing: 3, fontFamily: FONT_SANS }}>
                {escena.etiquetaPildora}
              </div>
            </div>
          )}
        </>
      )}

      {escena.tipo === 'isla_contador' && (() => {
        const obj = escena.contadorObjetivo ?? 5000;
        const val = Math.round(interpolate(frame, [6, Math.max(18, durationInFrames - 18)], [0, obj], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: CINEMA_EASE }));
        const formatted = val.toString().replace(/\B(?=(\d{3})+(?!\d))/g, '.');
        return (
          <>
            <div style={{ position: 'absolute', top: 440, left: 0, right: 0, textAlign: 'center' }}>
              <div style={{ color: '#FFFFFF', fontSize: 104, fontWeight: 900, fontFamily: FONT_SANS, textShadow: '0 8px 24px rgba(0,0,0,0.8)' }}>
                {formatted}
              </div>
              {escena.etiquetaContador && <div style={{ color: '#A5C1DC', fontSize: 26, fontWeight: 800, letterSpacing: 5, fontFamily: FONT_SANS }}>{escena.etiquetaContador}</div>}
            </div>
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              <ellipse cx="540" cy="1080" rx="340" ry="190" fill="none" stroke="#8FB4D4" strokeWidth="4" strokeDasharray="12 10" opacity="0.65" />
              <ellipse cx="540" cy="1080" rx="280" ry="145" fill="#6E5A42" stroke="#2D2216" strokeWidth="8" />
              <ellipse cx="540" cy="1068" rx="255" ry="125" fill="#8C7354" />
            </svg>
            {escena.etiquetaLugar && (
              <div style={{ position: 'absolute', top: 1295, left: 68, right: 68, display: 'flex', justifyContent: 'center' }}>
                <div style={{ backgroundColor: 'rgba(12,24,42,0.88)', border: '3px solid #A4B9CE', borderRadius: 999, padding: '12px 40px', color: '#FFFFFF', fontSize: 26, fontWeight: 800, letterSpacing: 4, fontFamily: FONT_SANS }}>
                  {escena.etiquetaLugar}
                </div>
              </div>
            )}
          </>
        );
      })()}

      {escena.tipo === 'cita_impacto' && <CitaImpactoBlock cita={escena.citaGigante} />}

      {escena.tipo === 'excavacion_hallazgo' && (() => {
        const glowR = interpolate(frame, [10, 32], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: CINEMA_EASE });
        return (
          <>
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              <polygon points="0,1150 280,1150 380,1410 700,1410 800,1150 1080,1150 1080,1920 0,1920" fill="#4B3423" stroke="#1E140C" strokeWidth="6" />
              <circle cx="540" cy="1080" r={260 * glowR} fill="#FFCC55" opacity={0.28 * glowR} />
            </svg>
            {escena.imagenHallazgoSrc && (
              <div style={{ position: 'absolute', top: 650, left: 0, right: 0, display: 'flex', justifyContent: 'center', opacity: glowR }}>
                <Img src={resolveCinemaSrc(escena.imagenHallazgoSrc)} style={{ width: 460, height: 460, objectFit: 'contain', filter: 'drop-shadow(0 20px 36px rgba(0,0,0,0.65))' }} />
              </div>
            )}
          </>
        );
      })()}

      {escena.tipo === 'hielo_o_contraste' && (
        <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
          {Array.from({ length: 18 }).map((_, i) => {
            if (p * 1.15 <= i / 18) return null;
            const cx = (i % 6) * 185 + 75;
            const cy = 960 + Math.floor(i / 6) * 195;
            return <polygon key={i} points={`${cx},${cy - 95} ${cx + 105},${cy} ${cx},${cy + 95} ${cx - 105},${cy}`} fill={i % 2 === 0 ? '#9EC9E2' : '#73A6C8'} stroke="#E8F5FC" strokeWidth="3" opacity="0.68" />;
          })}
        </svg>
      )}

      {escena.tipo === 'cortejo_lateral' && (() => {
        const scrollX = -(frame * 1.6) % 540;
        const ritmo = escena.ritmoPasoHz ?? 0.72;
        const sway = Math.sin((frame / 30) * Math.PI * 2 * ritmo) * 5;
        return (
          <>
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              <g transform={`translate(${scrollX} 0)`}>
                {[0, 540, 1080].map((bx) => (
                  <g key={bx}>
                    <rect x={bx} y="560" width="540" height="720" fill="#2A2320" stroke="#14100E" strokeWidth="5" />
                    <rect x={bx + 80} y="660" width="120" height="200" fill="#181311" />
                    <rect x={bx + 320} y="660" width="120" height="200" fill="#181311" />
                  </g>
                ))}
              </g>
              <rect x="0" y="1280" width="1080" height="640" fill="#151210" />
              <g transform={`translate(0 ${sway})`}>
                <rect x="115" y="1010" width="690" height="32" rx="8" fill="#6E3B1D" stroke={props.acentoCofradiaHex} strokeWidth="3" />
                <rect x="190" y="925" width="540" height="85" rx="8" fill={props.acentoCofradiaHex} stroke="#1E1008" strokeWidth="4" />
              </g>
              {[180, 355, 530, 705].map((ex, i) => {
                const paso = Math.sin((frame / 30) * Math.PI * 2 * ritmo + i * 0.25);
                return (
                  <g key={i} transform={`translate(${ex} ${1055 + Math.abs(paso) * -5})`}>
                    <ellipse cx="0" cy="218" rx="34" ry="8" fill="#000000" opacity="0.45" />
                    {!props.tunicaLarga && <polygon points="-28,110 28,110 34,148 -34,148" fill="#F2ECE0" stroke="#18120E" strokeWidth="3" />}
                    <path d={props.tunicaLarga ? 'M-26,18 L26,18 L34,165 L-34,165 Z' : 'M-26,18 L26,18 L32,114 L-32,114 Z'} fill={props.tunicaHex} stroke="#18120E" strokeWidth="3.5" />
                    <path d="M0,-72 L-22,22 L22,22 Z" fill={props.tunicaHex} stroke="#18120E" strokeWidth="3.5" />
                    <line x1="-10" y1="148" x2={-10 + paso * 11} y2="215" stroke="#F2ECE0" strokeWidth="10" strokeLinecap="round" />
                    <line x1="10" y1="148" x2={10 - paso * 11} y2="215" stroke="#F2ECE0" strokeWidth="10" strokeLinecap="round" />
                  </g>
                );
              })}
              {escena.mostrarCabo && (
                <g transform="translate(895 1060)">
                  <rect x="-26" y="18" width="52" height="145" rx="10" fill="#1E1815" />
                  <circle cx="0" cy="-22" r="24" fill="#E8C29C" />
                  <path d="M-28,-36 L28,-36 L20,-52 L-20,-52 Z" fill="#1E1815" />
                </g>
              )}
            </svg>
            {escena.etiquetaPildora && (
              <div style={{ position: 'absolute', top: 430, left: 68, right: 68, display: 'flex', justifyContent: 'center' }}>
                <div style={{ backgroundColor: 'rgba(16,22,30,0.88)', border: `3px solid ${props.acentoCofradiaHex}`, borderRadius: 999, padding: '12px 38px', color: '#FFFFFF', fontSize: 26, fontWeight: 900, fontFamily: FONT_SANS }}>{escena.etiquetaPildora}</div>
              </div>
            )}
          </>
        );
      })()}

      {escena.tipo === 'amanecer_rayos' && (
        <>
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <circle cx="540" cy="1080" r="190" fill="#FFE280" opacity="0.88" />
            <g transform={`translate(540 1080) rotate(${frame * 0.16})`} opacity={0.18}>
              {Array.from({ length: 16 }).map((_, i) => <polygon key={i} points="0,0 -44,-950 44,-950" fill="#FFE280" transform={`rotate(${i * 22.5})`} />)}
            </g>
            <rect x="0" y="1140" width="1080" height="780" fill="#32231B" opacity="0.88" />
          </svg>
          <div style={{ position: 'absolute', top: 530, left: 68, right: 68, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 18, transform: `scale(${0.88 + 0.12 * ent})` }}>
            {escena.etiquetaPildora && (
              <CinemaAnnotate type="underline" color="#E8C266" strokeWidth={5} startFrame={8} durFrames={18}>
                <div style={{ backgroundColor: 'rgba(20,16,14,0.9)', border: '3px solid #E8C266', borderRadius: 999, padding: '16px 48px', color: '#FFFFFF', fontSize: 36, fontWeight: 900, fontFamily: FONT_SANS }}>
                  {escena.etiquetaPildora}
                </div>
              </CinemaAnnotate>
            )}
            {escena.subPildora && <div style={{ backgroundColor: 'rgba(20,16,14,0.88)', border: '2px solid #C8B48A', borderRadius: 999, padding: '10px 34px', color: '#E8C266', fontSize: 24, fontWeight: 800, fontFamily: FONT_SANS }}>{escena.subPildora}</div>}
          </div>
        </>
      )}

      <div style={{ position: 'absolute', bottom: 295, left: 100, right: 100, display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <div style={{ position: 'absolute', left: 14, right: 14, top: '50%', height: 3, backgroundColor: 'rgba(255,255,255,0.28)' }} />
        {props.timelineAnios.map((an) => {
          const act = an === props.anioActivo;
          return (
            <div key={an} style={{ position: 'relative', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 8 }}>
              <div style={{ width: act ? 20 : 12, height: act ? 20 : 12, borderRadius: 999, backgroundColor: act ? '#FFFFFF' : '#7A8C9E' }} />
              <span style={{ color: act ? '#FFFFFF' : '#7A8C9E', fontSize: act ? 24 : 20, fontWeight: act ? 900 : 700, fontFamily: FONT_SANS }}>{an}</span>
            </div>
          );
        })}
      </div>

      <CinemaAtmosphere doradoHex={props.acentoCofradiaHex} opacidadGrano={0.22} />
    </AbsoluteFill>
  );
};

export const DioramaEstrategico: React.FC<DioramaEstrategicoProps> = (props) => {
  const { fps } = useVideoConfig();
  const { duracionesFrames, transFrames } = useMemo(
    () => calcularDuracionesTransicion(props.escenas.map((e) => e.duracionSeg), fps, 12),
    [props.escenas, fps],
  );

  return (
    <AbsoluteFill style={{ backgroundColor: '#061221' }}>
      <TransitionSeries>
        {props.escenas.map((esc, idx) => (
          <React.Fragment key={esc.id}>
            <TransitionSeries.Sequence durationInFrames={duracionesFrames[idx]}>
              <EscenaEstrategicaRenderer escena={esc} props={props} />
            </TransitionSeries.Sequence>
            {idx < props.escenas.length - 1 && transFrames > 0 && (
              <TransitionSeries.Transition
                presentation={idx % 2 === 0 ? fade() : slide({ direction: 'from-right' })}
                timing={
                  idx % 2 === 0
                    ? linearTiming({ durationInFrames: transFrames })
                    : springTiming({ config: { damping: 24, stiffness: 170 }, durationInFrames: transFrames })
                }
                motionBlur={idx % 2 === 0 ? undefined : CINEMA_SLIDE_BLUR}
              />
            )}
          </React.Fragment>
        ))}
      </TransitionSeries>

      <CinemaLightLeakFlash duracionesFrames={duracionesFrames} transFrames={transFrames} colorHex={props.acentoCofradiaHex} />
      <CinemaKaraokeSafe palabras={props.palabras} doradoHex={props.acentoCofradiaHex} cremaHex="#DDE6F0" estilo="seleccion_superior" topPx={195} />
      <CinemaProgressRail colorHex={props.acentoCofradiaHex} bottomPx={208} marcaPie="@LASCORRELATIVASMURCIANAS" />
      {props.audioVozSrc && <Audio src={resolveCinemaSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveCinemaSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.14} loop />}
    </AbsoluteFill>
  );
};
