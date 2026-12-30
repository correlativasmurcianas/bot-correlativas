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

export interface PalabraGeometrica {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export type TipoEscenaGeometrica =
  | 'sellos_rotura'
  | 'pergamino_cifra'
  | 'figura_geometrica'
  | 'duelo_interpretaciones'
  | 'progresion_tachado'
  | 'orbe_anillos';

export interface EscenaGeometrica {
  id: string;
  tipo: TipoEscenaGeometrica;
  duracionSeg: number;
  colorDisco?: string;
  tituloSuperior?: string;
  subtituloSuperior?: string;
  etiquetaRef?: string;
  cifraGigante?: string;
  numSellos?: number;
  etiquetaContador?: string;
  imagenSiluetaSrc?: string;
  tarjetas?: string[];
  etiquetaIzq?: string;
  etiquetaDer?: string;
  selloVeredicto?: 'MITO' | 'VERDAD' | '';
  concepto1?: string;
  concepto2?: string;
  tacharConcepto2?: boolean;
}

export interface SellosGeometricosProps {
  marcaNombre: string;
  doradoHex: string;
  carmesiHex: string;
  cremaHex: string;
  tunicaHex: string;
  escenas: EscenaGeometrica[];
  palabras: PalabraGeometrica[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
}

export const PROPS_DEMO_SELLOS_GEOMETRICOS: SellosGeometricosProps = {
  marcaNombre: 'LAS CORRELATIVAS MURCIANAS',
  doradoHex: '#E8BC5A',
  carmesiHex: '#B82924',
  cremaHex: '#EFE2C6',
  tunicaHex: '#4B2668',
  escenas: [
    { id: 'sellos', tipo: 'sellos_rotura', duracionSeg: 4.5, numSellos: 4, etiquetaContador: '4 de 7 documentos' },
    { id: 'cifra', tipo: 'pergamino_cifra', duracionSeg: 3.8, cifraGigante: '1763', etiquetaRef: 'Archivo de Murcia' },
    { id: 'figura', tipo: 'figura_geometrica', duracionSeg: 4.5, colorDisco: '#E8BC5A', tituloSuperior: 'EL ENIGMA HISTÓRICO', etiquetaRef: 'Archivo de Murcia' },
    { id: 'duelo', tipo: 'duelo_interpretaciones', duracionSeg: 4.5, tarjetas: ['Versión popular', 'Documento real'], selloVeredicto: 'MITO' },
    { id: 'tachado', tipo: 'progresion_tachado', duracionSeg: 4.0, concepto1: 'dato real', concepto2: 'leyenda sin prueba', tacharConcepto2: true },
    { id: 'orbe', tipo: 'orbe_anillos', duracionSeg: 4.0, colorDisco: '#C83E2B', tituloSuperior: 'MEMORIA DE MURCIA' },
  ],
  palabras: [
    { texto: 'Este', inicioSeg: 0.1, finSeg: 0.45 },
    { texto: 'documento', inicioSeg: 0.45, finSeg: 1.05 },
    { texto: 'guarda', inicioSeg: 1.05, finSeg: 1.45 },
    { texto: 'mucho', inicioSeg: 1.45, finSeg: 1.8 },
    { texto: 'más.', inicioSeg: 1.8, finSeg: 2.5 },
  ],
};

export const calcularFramesSellosGeometricos = (escenas: EscenaGeometrica[], fps = 30): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const RejillaFondo: React.FC<{ frame: number; dorado: string }> = ({ frame, dorado }) => {
  const waveShift = Math.sin(frame / 22) * 16;
  return (
    <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
      {Array.from({ length: 10 }).map((_, i) => (
        <line key={`v-${i}`} x1={i * 120} y1="0" x2={i * 120} y2="1920" stroke={dorado} strokeWidth="1" strokeOpacity="0.07" />
      ))}
      {Array.from({ length: 16 }).map((_, i) => (
        <line key={`h-${i}`} x1="0" y1={i * 120} x2="1080" y2={i * 120} stroke={dorado} strokeWidth="1" strokeOpacity="0.07" />
      ))}
      {[1290, 1345, 1400].map((wy, idx) => (
        <path
          key={idx}
          d={`M-40,${wy} Q${260 + waveShift},${wy - 26} ${540 + waveShift},${wy} T1120,${wy}`}
          fill="none"
          stroke={dorado}
          strokeWidth="2.5"
          strokeOpacity={0.26 - idx * 0.06}
        />
      ))}
    </svg>
  );
};

const TituloSuperiorGeometricoBlock: React.FC<{
  titulo?: string;
  etiquetaRef?: string;
  cremaHex: string;
  doradoHex: string;
}> = ({ titulo, etiquetaRef, cremaHex, doradoHex }) => {
  const fs = useFitTextSafe({
    text: titulo || '',
    withinWidth: 860,
    fontFamily: FONT_SANS,
    fontWeight: '900',
    maxFontSize: 36,
    minFontSize: 20,
    letterSpacing: '2px',
  });
  if (!titulo) return null;
  return (
    <div style={{ position: 'absolute', top: 1210, left: 68, right: 68, textAlign: 'center' }}>
      <div style={{ color: cremaHex, fontSize: fs, fontWeight: 900, letterSpacing: 2, fontFamily: FONT_SANS }}>
        <CinemaAnnotate type="underline" color={doradoHex} strokeWidth={4} startFrame={8} durFrames={18}>
          {titulo}
        </CinemaAnnotate>
      </div>
      {etiquetaRef && (
        <div style={{ color: doradoHex, fontSize: 24, marginTop: 10, fontFamily: FONT_SERIF, fontStyle: 'italic' }}>
          {etiquetaRef}
        </div>
      )}
    </div>
  );
};

const EscenaGeometricaRenderer: React.FC<{ escena: EscenaGeometrica; props: SellosGeometricosProps }> = ({
  escena,
  props,
}) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const ent = spring({ frame, fps, config: { damping: 15, stiffness: 120 } });
  const p = interpolate(frame, [0, Math.max(1, durationInFrames - 1)], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: CINEMA_EASE,
  });
  const disco = escena.colorDisco || props.doradoHex;

  return (
    <AbsoluteFill style={{ background: 'radial-gradient(circle at 50% 48%, #281B14 0%, #100B08 88%)', overflow: 'hidden' }}>
      <RejillaFondo frame={frame} dorado={props.doradoHex} />

      {escena.tipo === 'sellos_rotura' && (() => {
        const split = interpolate(frame, [10, 34], [0, 34], {
          extrapolateLeft: 'clamp',
          extrapolateRight: 'clamp',
          easing: CINEMA_EASE,
        });
        return (
          <>
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              <g transform={`translate(${-split} 0) rotate(${-split * 0.14} 540 880)`}>
                <path d="M540,660 A220,220 0 0 0 540,1100 L526,1020 L552,940 L524,860 L548,770 Z" fill={props.carmesiHex} stroke={props.cremaHex} strokeWidth="5" />
              </g>
              <g transform={`translate(${split} 0) rotate(${split * 0.14} 540 880)`}>
                <path d="M540,660 A220,220 0 0 1 540,1100 L526,1020 L552,940 L524,860 L548,770 Z" fill={props.carmesiHex} stroke={props.cremaHex} strokeWidth="5" />
              </g>
              <polyline points="540,620 524,740 554,840 520,960 542,1135" fill="none" stroke="#FFF3C4" strokeWidth="7" opacity={split > 2 ? 0.92 : 0} />
            </svg>
            {escena.etiquetaContador && (
              <div style={{ position: 'absolute', top: 1210, left: 68, right: 68, display: 'flex', justifyContent: 'center' }}>
                <div style={{ backgroundColor: props.cremaHex, border: `4px solid ${props.doradoHex}`, borderRadius: 12, padding: '16px 46px', color: '#20140E', fontSize: 32, fontWeight: 900, fontFamily: FONT_SERIF }}>
                  {escena.etiquetaContador}
                </div>
              </div>
            )}
          </>
        );
      })()}

      {escena.tipo === 'pergamino_cifra' && (
        <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <div style={{ width: 780, minHeight: 700, backgroundColor: props.cremaHex, border: `6px solid ${props.doradoHex}`, borderRadius: 12, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', padding: 48, boxShadow: '0 28px 60px rgba(0,0,0,0.65)', transform: `scale(${0.86 + 0.14 * ent})` }}>
            <CinemaAnnotate type="circle" color={props.carmesiHex} strokeWidth={6} startFrame={8} durFrames={20}>
              <div style={{ color: props.carmesiHex, fontSize: 160, fontWeight: 900, fontFamily: FONT_SERIF, lineHeight: 1, padding: '0 24px' }}>
                {escena.cifraGigante || '1763'}
              </div>
            </CinemaAnnotate>
            {escena.etiquetaRef && (
              <div style={{ marginTop: 28, backgroundColor: '#231710', color: props.cremaHex, padding: '12px 28px', borderRadius: 8, fontSize: 24, fontWeight: 700, fontFamily: FONT_SANS }}>
                {escena.etiquetaRef}
              </div>
            )}
          </div>
        </div>
      )}

      {escena.tipo === 'figura_geometrica' && (
        <>
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <circle cx="540" cy="870" r="285" fill={disco} opacity="0.90" />
            <circle cx="540" cy="870" r="350" fill="none" stroke={props.cremaHex} strokeWidth="2.5" strokeOpacity="0.25" />
            {!escena.imagenSiluetaSrc && (
              <g transform={`translate(540 940) scale(${0.92 + p * 0.08})`}>
                <path d="M0,-280 L-58,-55 L58,-55 Z" fill="#140E0B" stroke="#FFFFFF" strokeWidth="5" />
                <path d="M-76,-55 L76,-55 L112,210 L-112,210 Z" fill="#140E0B" stroke="#FFFFFF" strokeWidth="5" />
                <rect x="-86" y="75" width="172" height="18" rx="6" fill={props.doradoHex} />
              </g>
            )}
          </svg>
          {escena.imagenSiluetaSrc && (
            <div style={{ position: 'absolute', top: 530, left: 0, right: 0, display: 'flex', justifyContent: 'center', transform: `scale(${0.92 + p * 0.08})` }}>
              <Img src={resolveCinemaSrc(escena.imagenSiluetaSrc)} style={{ width: 620, height: 620, objectFit: 'contain' }} />
            </div>
          )}
          <TituloSuperiorGeometricoBlock titulo={escena.tituloSuperior} etiquetaRef={escena.etiquetaRef} cremaHex={props.cremaHex} doradoHex={props.doradoHex} />
        </>
      )}

      {escena.tipo === 'duelo_interpretaciones' && (() => {
        const tarjetas = escena.tarjetas && escena.tarjetas.length ? escena.tarjetas : ['Versión popular', 'Documento real'];
        const stampPop = spring({ frame: Math.max(0, frame - 18), fps, config: { damping: 11, stiffness: 165 } });
        return (
          <>
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              <circle cx="540" cy="870" r="245" fill={props.doradoHex} opacity="0.82" />
              <line x1="540" y1="390" x2="540" y2="1400" stroke={props.carmesiHex} strokeWidth="6" strokeDasharray="16 12" />
            </svg>
            <div style={{ position: 'absolute', top: 530, left: 88, right: 88, display: 'flex', flexDirection: 'column', gap: 28, alignItems: 'center' }}>
              {tarjetas.slice(0, 3).map((tTxt, idx) => (
                <div key={idx} style={{ backgroundColor: props.cremaHex, border: '4px solid #241812', borderRadius: 10, padding: '18px 42px', color: '#20140E', fontSize: 34, fontWeight: 900, fontFamily: FONT_SERIF, transform: `rotate(${idx % 2 === 0 ? -2 : 1.6}deg) scale(${0.88 + 0.12 * ent})`, boxShadow: '0 14px 30px rgba(0,0,0,0.48)' }}>
                  {tTxt}
                </div>
              ))}
            </div>
            {escena.selloVeredicto && (
              <div style={{ position: 'absolute', top: 1030, left: 0, right: 0, display: 'flex', justifyContent: 'center', transform: `rotate(-8deg) scale(${1.35 - 0.35 * stampPop})`, opacity: stampPop }}>
                <CinemaAnnotate type="box" color={escena.selloVeredicto === 'MITO' ? '#D63228' : '#2D8A4E'} strokeWidth={7} startFrame={18} durFrames={14}>
                  <div style={{ border: `8px solid ${escena.selloVeredicto === 'MITO' ? '#D63228' : '#2D8A4E'}`, color: escena.selloVeredicto === 'MITO' ? '#D63228' : '#2D8A4E', backgroundColor: 'rgba(16,10,8,0.92)', padding: '10px 54px', fontSize: 76, fontWeight: 900, letterSpacing: 8, fontFamily: FONT_SANS, borderRadius: 12 }}>
                    {escena.selloVeredicto}
                  </div>
                </CinemaAnnotate>
              </div>
            )}
          </>
        );
      })()}

      {escena.tipo === 'progresion_tachado' && (() => {
        const c1 = escena.concepto1 || 'dato real';
        const c2 = escena.concepto2 || 'mito';
        return (
          <div style={{ position: 'absolute', top: 610, left: 96, right: 96, display: 'flex', flexDirection: 'column', gap: 50, alignItems: 'center' }}>
            <div style={{ width: '100%', backgroundColor: props.cremaHex, border: `4px solid ${props.doradoHex}`, borderRadius: 10, padding: '26px 36px', textAlign: 'center', color: '#20140E', fontSize: 50, fontWeight: 900, fontFamily: FONT_SERIF }}>
              {c1}
            </div>
            <div style={{ position: 'relative', width: '100%', backgroundColor: props.cremaHex, border: `4px solid ${props.doradoHex}`, borderRadius: 10, padding: '26px 36px', textAlign: 'center', color: '#20140E', fontSize: 50, fontWeight: 900, fontFamily: FONT_SERIF }}>
              <CinemaAnnotate type="strike" color={props.carmesiHex} strokeWidth={16} startFrame={16} durFrames={14}>
                {c2}
              </CinemaAnnotate>
            </div>
          </div>
        );
      })()}

      {escena.tipo === 'orbe_anillos' && (
        <>
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <circle cx="540" cy="870" r="375" fill="none" stroke={disco} strokeWidth="8" opacity="0.55" />
            <circle cx="540" cy="870" r="305" fill="#18120F" stroke={props.doradoHex} strokeWidth="5" />
            <ellipse cx="540" cy="870" rx="305" ry="110" fill="none" stroke={props.doradoHex} strokeWidth="3" opacity="0.5" />
            <ellipse cx="540" cy="870" rx="135" ry="305" fill="none" stroke={props.doradoHex} strokeWidth="3" opacity="0.5" />
            <circle cx="540" cy="870" r={120 + Math.sin(frame / 10) * 16} fill={disco} opacity="0.45" />
          </svg>
          <TituloSuperiorGeometricoBlock titulo={escena.tituloSuperior} cremaHex={props.cremaHex} doradoHex={props.doradoHex} />
        </>
      )}

      <CinemaAtmosphere doradoHex={props.doradoHex} opacidadGrano={0.24} />
    </AbsoluteFill>
  );
};

export const SellosGeometricos: React.FC<SellosGeometricosProps> = (props) => {
  const { fps } = useVideoConfig();
  const { duracionesFrames, transFrames } = useMemo(
    () => calcularDuracionesTransicion(props.escenas.map((e) => e.duracionSeg), fps, 12),
    [props.escenas, fps],
  );

  return (
    <AbsoluteFill style={{ backgroundColor: '#100B08' }}>
      <TransitionSeries>
        {props.escenas.map((esc, idx) => (
          <React.Fragment key={esc.id}>
            <TransitionSeries.Sequence durationInFrames={duracionesFrames[idx]}>
              <EscenaGeometricaRenderer escena={esc} props={props} />
            </TransitionSeries.Sequence>
            {idx < props.escenas.length - 1 && transFrames > 0 && (
              <TransitionSeries.Transition
                presentation={idx % 2 === 0 ? fade() : slide({ direction: 'from-right' })}
                timing={
                  idx % 2 === 0
                    ? linearTiming({ durationInFrames: transFrames })
                    : springTiming({ config: { damping: 24, stiffness: 175 }, durationInFrames: transFrames })
                }
                motionBlur={idx % 2 === 0 ? undefined : CINEMA_SLIDE_BLUR}
              />
            )}
          </React.Fragment>
        ))}
      </TransitionSeries>

      <CinemaLightLeakFlash duracionesFrames={duracionesFrames} transFrames={transFrames} colorHex={props.doradoHex} />
      <CinemaKaraokeSafe palabras={props.palabras} doradoHex={props.doradoHex} cremaHex={props.cremaHex} estilo="seleccion_superior" topPx={192} />
      <CinemaProgressRail colorHex={props.doradoHex} bottomPx={208} marcaPie={props.marcaNombre} cremaHex={props.cremaHex} />
      {props.audioVozSrc && <Audio src={resolveCinemaSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveCinemaSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.14} loop />}
    </AbsoluteFill>
  );
};
