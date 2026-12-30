import React, { useMemo } from 'react';
import {
  AbsoluteFill,
  Audio,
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

export interface PalabraLeyenda {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export interface CalloutLeyenda {
  puntoX: number;
  puntoY: number;
  etiquetaX: number;
  etiquetaY: number;
  titulo: string;
  subtitulo?: string;
}

export type TipoEscenaLeyenda =
  | 'cortejo_nocturno'
  | 'reloj_hito'
  | 'escena_accion'
  | 'escalera_balcon'
  | 'anios_tachados'
  | 'mapa_hitos'
  | 'amanecer_cierre';

export interface EscenaLeyenda {
  id: string;
  tipo: TipoEscenaLeyenda;
  duracionSeg: number;
  esDia?: boolean;
  tituloPortada?: string;
  subtituloPortada?: string;
  etiquetaSuperior?: string;
  subEtiquetaSuperior?: string;
  callouts?: CalloutLeyenda[];
  valorCentral?: string;
  subValorCentral?: string;
  aniosLista?: string[];
  dibujarCirculoSuelo?: boolean;
  textoCarta?: string;
  cifraMapa?: string;
  etiquetaMapa?: string;
  imagenFondoSrc?: string;
  ritmoPasoHz?: number;
}

export interface LeyendaAnimadaProps {
  serieTitulo: string;
  serieSubtitulo: string;
  regionMapa: string;
  tunicaHex: string;
  acentoHex: string;
  tunicaLarga?: boolean;
  escenas: EscenaLeyenda[];
  palabras: PalabraLeyenda[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
}

export const PROPS_DEMO_LEYENDA_ANIMADA: LeyendaAnimadaProps = {
  serieTitulo: 'HISTORIAS DE MURCIA',
  serieSubtitulo: 'Archivo y tradición documentada',
  regionMapa: 'MURCIA',
  tunicaHex: '#4B2668',
  acentoHex: '#D4B062',
  tunicaLarga: false,
  escenas: [
    { id: 'cortejo', tipo: 'cortejo_nocturno', duracionSeg: 5.5, tituloPortada: 'EL CORTEJO ANTIGUO', subtituloPortada: 'Crónica de Murcia', callouts: [{ puntoX: 250, puntoY: 960, etiquetaX: 160, etiquetaY: 640, titulo: 'EL GUÍA', subtitulo: 'abre la fila' }, { puntoX: 540, puntoY: 970, etiquetaX: 620, etiquetaY: 610, titulo: 'ESTANTES', subtitulo: 'túnica y capuz' }] },
    { id: 'hora', tipo: 'reloj_hito', duracionSeg: 3.5, valorCentral: '00:00', subValorCentral: 'medianoche' },
    { id: 'accion', tipo: 'escena_accion', duracionSeg: 4.5, dibujarCirculoSuelo: true },
    { id: 'mapa', tipo: 'mapa_hitos', duracionSeg: 4.0, cifraMapa: '+15 COFRADÍAS', etiquetaMapa: 'MURCIA CAPITAL' },
    { id: 'cierre', tipo: 'amanecer_cierre', duracionSeg: 4.5, esDia: true, tituloPortada: 'HISTORIA DE MURCIA', subtituloPortada: 'Síguenos para más crónicas reales' },
  ],
  palabras: [
    { texto: 'Si', inicioSeg: 0.1, finSeg: 0.35 },
    { texto: 'una', inicioSeg: 0.35, finSeg: 0.6 },
    { texto: 'noche', inicioSeg: 0.6, finSeg: 1.0 },
    { texto: 'en', inicioSeg: 1.0, finSeg: 1.2 },
    { texto: 'Murcia', inicioSeg: 1.2, finSeg: 1.75 },
    { texto: 'oyes', inicioSeg: 1.75, finSeg: 2.15 },
    { texto: 'el', inicioSeg: 2.15, finSeg: 2.35 },
    { texto: 'paso', inicioSeg: 2.35, finSeg: 2.85 },
    { texto: 'lento...', inicioSeg: 2.85, finSeg: 3.65 },
  ],
};

export const calcularFramesLeyendaAnimada = (escenas: EscenaLeyenda[], fps = 30): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const MarionetaNazarenoSVG: React.FC<{
  x: number; y: number; scale?: number; tunicaHex: string; acentoHex: string;
  tunicaLarga: boolean; frame: number; fase?: number; ritmoHz?: number; conCirio?: boolean; conCruz?: boolean;
}> = ({ x, y, scale = 1, tunicaHex, acentoHex, tunicaLarga, frame, fase = 0, ritmoHz = 0.7, conCirio = true, conCruz = false }) => {
  const t = (frame / 30) * Math.PI * 2 * ritmoHz + fase;
  const paso = Math.sin(t);
  const bob = Math.abs(paso) * -7;
  const fl = 0.86 + 0.22 * Math.sin(frame * 0.45 + fase * 3);

  return (
    <g transform={`translate(${x} ${y + bob}) scale(${scale})`}>
      <ellipse cx="0" cy="190" rx="44" ry="10" fill="#000000" opacity="0.42" />
      <g transform={`rotate(${paso * 11} -16 125)`}>
        <rect x="-24" y="122" width="16" height="62" rx="4" fill="#F2ECE0" stroke="#191410" strokeWidth="3.5" />
        <ellipse cx="-16" cy="186" rx="14" ry="7" fill="#BA9864" stroke="#191410" strokeWidth="3" />
      </g>
      <g transform={`rotate(${-paso * 11} 16 125)`}>
        <rect x="8" y="122" width="16" height="62" rx="4" fill="#F2ECE0" stroke="#191410" strokeWidth="3.5" />
        <ellipse cx="16" cy="186" rx="14" ry="7" fill="#BA9864" stroke="#191410" strokeWidth="3" />
      </g>
      {!tunicaLarga && <polygon points="-40,98 40,98 46,140 -46,140" fill="#F6F2E9" stroke="#191410" strokeWidth="3.5" />}
      <path d={tunicaLarga ? 'M-36,16 Q-46,85 -48,168 L48,168 Q46,85 36,16 Z' : 'M-36,16 Q-44,58 -46,108 L46,108 Q44,58 36,16 Z'} fill={tunicaHex} stroke="#191410" strokeWidth="4" />
      <rect x="-42" y="72" width="84" height="10" rx="4" fill={acentoHex} stroke="#191410" strokeWidth="2.5" />
      <path d="M0,-116 L-28,22 L28,22 Z" fill={tunicaHex} stroke="#191410" strokeWidth="4" strokeLinejoin="round" />
      <g transform={`translate(34 36) rotate(${paso * 6})`}>
        <rect x="0" y="0" width="14" height="58" rx="7" fill={tunicaHex} stroke="#191410" strokeWidth="3" />
        {conCirio && !conCruz && (
          <g transform="translate(14 -36)">
            <line x1="0" y1="18" x2="0" y2="122" stroke="#F4ECD8" strokeWidth="8" strokeLinecap="round" />
            <circle cx="0" cy="4" r={30 * fl} fill="#FFCC55" opacity="0.28" />
            <ellipse cx="0" cy="6" rx={5.5 * fl} ry={13 * fl} fill="#FFE17D" />
          </g>
        )}
        {conCruz && (
          <g transform="translate(16 -125)">
            <rect x="-6" y="0" width="12" height="225" rx="3" fill="#6E4424" stroke="#1C1108" strokeWidth="3" />
            <rect x="-46" y="34" width="92" height="12" rx="3" fill="#6E4424" stroke="#1C1108" strokeWidth="3" />
          </g>
        )}
      </g>
    </g>
  );
};

const MarionetaPersonajeSVG: React.FC<{
  x: number; y: number; scale?: number; frame: number; fase?: number; colorChaqueta?: string; brazosArriba?: boolean;
}> = ({ x, y, scale = 1, frame, fase = 0, colorChaqueta = '#5C4332', brazosArriba = false }) => {
  const t = (frame / 30) * Math.PI * 2 * 1.1 + fase;
  const paso = Math.sin(t);
  const armAngle = brazosArriba ? -125 + Math.sin(t * 1.5) * 16 : paso * 12;
  return (
    <g transform={`translate(${x} ${y + Math.abs(paso) * -6}) scale(${scale})`}>
      <ellipse cx="0" cy="182" rx="40" ry="9" fill="#000000" opacity="0.38" />
      <g transform={`rotate(${paso * 12} -14 110)`}><rect x="-22" y="108" width="16" height="68" rx="5" fill="#2E3640" stroke="#151210" strokeWidth="3.5" /></g>
      <g transform={`rotate(${-paso * 12} 14 110)`}><rect x="6" y="108" width="16" height="68" rx="5" fill="#2E3640" stroke="#151210" strokeWidth="3.5" /></g>
      <g transform={`translate(-34 26) rotate(${-armAngle})`}><rect x="-7" y="0" width="14" height="62" rx="7" fill={colorChaqueta} stroke="#151210" strokeWidth="3" /></g>
      <g transform={`translate(34 26) rotate(${armAngle})`}><rect x="-7" y="0" width="14" height="62" rx="7" fill={colorChaqueta} stroke="#151210" strokeWidth="3" /></g>
      <rect x="-34" y="18" width="68" height="94" rx="12" fill={colorChaqueta} stroke="#151210" strokeWidth="4" />
      <rect x="-26" y="-48" width="52" height="62" rx="12" fill="#E8C29C" stroke="#151210" strokeWidth="4" />
      <path d="M-32,-38 Q0,-64 34,-36 Z" fill="#2A2420" stroke="#151210" strokeWidth="3.5" />
    </g>
  );
};

const CapaCallouts: React.FC<{ callouts?: CalloutLeyenda[] }> = ({ callouts }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (!callouts || !callouts.length) return null;
  return (
    <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
      {callouts.map((c, idx) => {
        const p = spring({ frame: Math.max(0, frame - idx * 8), fps, config: { damping: 14, stiffness: 120 } });
        return (
          <g key={idx} opacity={p}>
            <line x1={c.puntoX} y1={c.puntoY} x2={c.etiquetaX} y2={c.etiquetaY + 22} stroke="#EFE7D6" strokeWidth="3" strokeDasharray="6 4" />
            <circle cx={c.puntoX} cy={c.puntoY} r="7" fill="#FFFFFF" stroke="#1E140E" strokeWidth="2.5" />
            <text x={c.etiquetaX} y={c.etiquetaY - 6} textAnchor="middle" fill="#F7EEDB" fontSize="24" fontWeight="900" fontFamily={FONT_SANS}>{c.titulo}</text>
            {c.subtitulo && <text x={c.etiquetaX} y={c.etiquetaY + 22} textAnchor="middle" fill="#D8C8AA" fontSize="19" fontWeight="600" fontFamily={FONT_SANS}>{c.subtitulo}</text>}
          </g>
        );
      })}
    </svg>
  );
};

const CortejoPortadaTitleBlock: React.FC<{ escena: EscenaLeyenda; acentoHex: string }> = ({
  escena,
  acentoHex,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const ent = spring({ frame, fps, config: { damping: 15, stiffness: 120 } });
  const tit = escena.tituloPortada || '';
  const fsTit = useFitTextSafe({ text: tit, withinWidth: 880, fontFamily: FONT_SERIF, fontWeight: '900', maxFontSize: 58, minFontSize: 28, maxLines: 2 });
  if (!tit) return null;

  return (
    <div style={{ position: 'absolute', top: 350, left: 68, right: 68, textAlign: 'center', opacity: ent }}>
      <div style={{ color: '#F5EBD2', fontSize: fsTit, fontWeight: 900, fontFamily: FONT_SERIF, lineHeight: 1.12, textShadow: '0 6px 18px rgba(0,0,0,0.65)' }}>
        <CinemaAnnotate type="underline" color={acentoHex} strokeWidth={4} startFrame={8} durFrames={18}>
          {tit}
        </CinemaAnnotate>
      </div>
      {escena.subtituloPortada && (
        <div style={{ color: '#D9C7A2', fontSize: 28, marginTop: 12, fontFamily: FONT_ITALIC, fontStyle: 'italic' }}>{escena.subtituloPortada}</div>
      )}
    </div>
  );
};

const MapaHitosBlock: React.FC<{ escena: EscenaLeyenda }> = ({ escena }) => {
  const cifra = escena.cifraMapa || 'MURCIA';
  const fsCifra = useFitTextSafe({ text: cifra, withinWidth: 740, fontFamily: FONT_SANS, fontWeight: '900', maxFontSize: 56, minFontSize: 26 });
  return (
    <>
      <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
        <rect width="1080" height="1920" fill="#B59867" />
        <path d="M170,660 L540,560 L880,680 L830,1180 L520,1360 L210,1220 Z" fill="#8D6E46" stroke="#2A1E14" strokeWidth="8" />
      </svg>
      <div style={{ position: 'absolute', top: 410, left: 68, right: 68, display: 'flex', justifyContent: 'center' }}>
        <div style={{ backgroundColor: '#F3E7CB', border: '5px solid #2A1E14', borderRadius: 10, padding: '20px 48px', textAlign: 'center', boxShadow: '0 18px 34px rgba(0,0,0,0.45)' }}>
          <div style={{ color: '#8B1E1E', fontSize: fsCifra, fontWeight: 900, fontFamily: FONT_SANS }}>{cifra}</div>
          {escena.etiquetaMapa && <div style={{ color: '#2A1E14', fontSize: 25, fontWeight: 700, marginTop: 4, fontFamily: FONT_SERIF }}>{escena.etiquetaMapa}</div>}
        </div>
      </div>
    </>
  );
};

const AmanecerCierreBlock: React.FC<{ escena: EscenaLeyenda; props: LeyendaAnimadaProps }> = ({
  escena,
  props,
}) => {
  const frame = useCurrentFrame();
  const ritmo = escena.ritmoPasoHz ?? 0.7;
  const tit = escena.tituloPortada || props.serieTitulo;
  const sub = escena.subtituloPortada || props.serieSubtitulo;
  const fsTit = useFitTextSafe({ text: tit, withinWidth: 880, fontFamily: FONT_SERIF, fontWeight: '900', maxFontSize: 62, minFontSize: 30, maxLines: 2 });
  const fsSub = useFitTextSafe({ text: sub, withinWidth: 800, fontFamily: FONT_SANS, fontWeight: '700', maxFontSize: 26, minFontSize: 16 });

  return (
    <>
      <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
        <MarionetaPersonajeSVG x={380} y={1080} scale={1.1} frame={frame} brazosArriba />
        <MarionetaNazarenoSVG x={740} y={1070} scale={1.02} tunicaHex={props.tunicaHex} acentoHex={props.acentoHex} tunicaLarga={Boolean(props.tunicaLarga)} frame={frame} fase={0.5} ritmoHz={ritmo} />
      </svg>
      <div style={{ position: 'absolute', top: 365, left: 64, right: 64, textAlign: 'center' }}>
        <div style={{ color: '#261A10', fontSize: fsTit, fontWeight: 900, fontFamily: FONT_SERIF, lineHeight: 1.12 }}>{tit}</div>
        <div style={{ display: 'inline-block', marginTop: 18, backgroundColor: '#261A10', color: '#F3E7CB', padding: '12px 32px', borderRadius: 999, fontSize: fsSub, fontWeight: 700, fontFamily: FONT_SANS }}>
          {sub}
        </div>
      </div>
    </>
  );
};

const EscenaLeyendaRenderer: React.FC<{ escena: EscenaLeyenda; props: LeyendaAnimadaProps }> = ({
  escena,
  props,
}) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const ent = spring({ frame, fps, config: { damping: 15, stiffness: 120 } });
  const ritmo = escena.ritmoPasoHz ?? 0.7;
  const esDia = Boolean(escena.esDia);

  return (
    <AbsoluteFill style={{ background: esDia ? 'linear-gradient(180deg, #D9C396 0%, #B39667 100%)' : 'linear-gradient(180deg, #1E2429 0%, #2C3030 62%, #1D1A17 100%)', overflow: 'hidden' }}>
      {escena.imagenFondoSrc && (
        <AbsoluteFill style={{ opacity: 0.42 }}>
          <CinemaPhotoStage src={escena.imagenFondoSrc} width="100%" height="100%" fit="cover" direccion="zoom" borderRadius={0} />
        </AbsoluteFill>
      )}
      <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
        {esDia ? (
          <circle cx="830" cy="400" r="96" fill="#E8B948" stroke="#2B1F12" strokeWidth="5" />
        ) : (
          <circle cx="790" cy="360" r="76" fill="#EFE4C6" opacity="0.88" />
        )}
        <path d="M0,1040 Q260,820 560,960 Q850,830 1080,980 L1080,1920 L0,1920 Z" fill={esDia ? '#7C6D4E' : '#191D1E'} />
        <rect x="0" y="1220" width="1080" height="700" fill={esDia ? '#8C7A58' : '#262320'} />
      </svg>

      {escena.tipo === 'cortejo_nocturno' && (
        <>
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <MarionetaNazarenoSVG x={230} y={1045} scale={0.94} tunicaHex={props.tunicaHex} acentoHex={props.acentoHex} tunicaLarga={Boolean(props.tunicaLarga)} frame={frame} fase={0} ritmoHz={ritmo} conCruz />
            {[430, 620, 810].map((nx, i) => (
              <MarionetaNazarenoSVG key={i} x={nx} y={1055} scale={0.92} tunicaHex={props.tunicaHex} acentoHex={props.acentoHex} tunicaLarga={Boolean(props.tunicaLarga)} frame={frame} fase={(i + 1) * 0.7} ritmoHz={ritmo} />
            ))}
          </svg>
          <CortejoPortadaTitleBlock escena={escena} acentoHex={props.acentoHex} />
        </>
      )}

      {escena.tipo === 'reloj_hito' && (
        <div style={{ position: 'absolute', top: 430, left: 0, right: 0, display: 'flex', justifyContent: 'center', transform: `rotate(-2deg) scale(${0.86 + 0.14 * ent})` }}>
          <CinemaAnnotate type="circle" color="#8B1E1E" strokeWidth={5} startFrame={8} durFrames={18}>
            <div style={{ backgroundColor: '#F1E3C2', border: '5px solid #2A1E14', borderRadius: 12, padding: '26px 64px', textAlign: 'center', boxShadow: '0 18px 38px rgba(0,0,0,0.55)' }}>
              <div style={{ color: '#241910', fontSize: 92, fontWeight: 900, fontFamily: FONT_SANS }}>{escena.valorCentral || '00:00'}</div>
              {escena.subValorCentral && <div style={{ color: '#6E5233', fontSize: 30, fontWeight: 700, marginTop: 4, fontFamily: FONT_SERIF }}>{escena.subValorCentral}</div>}
            </div>
          </CinemaAnnotate>
        </div>
      )}

      {escena.tipo === 'escena_accion' && (() => {
        const drawCircle = interpolate(frame, [10, Math.max(24, durationInFrames - 18)], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: CINEMA_EASE });
        return (
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            {escena.dibujarCirculoSuelo && <ellipse cx="390" cy="1275" rx="160" ry="44" fill="none" stroke="#F4EBD6" strokeWidth="7" pathLength={100} strokeDasharray={100} strokeDashoffset={100 - drawCircle * 100} />}
            <MarionetaPersonajeSVG x={390} y={1085} scale={1.04} frame={frame} />
            <MarionetaNazarenoSVG x={785} y={1075} scale={0.95} tunicaHex={props.tunicaHex} acentoHex={props.acentoHex} tunicaLarga={Boolean(props.tunicaLarga)} frame={frame} fase={0.9} ritmoHz={ritmo} conCruz />
          </svg>
        );
      })()}

      {escena.tipo === 'escalera_balcon' && (() => {
        const climb = interpolate(frame, [0, Math.max(2, durationInFrames)], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: CINEMA_EASE });
        return (
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <rect x="120" y="380" width="840" height="1140" fill="#B57A54" stroke="#22150D" strokeWidth="6" />
            <rect x="340" y="540" width="400" height="440" fill="#2A2F35" stroke="#22150D" strokeWidth="6" />
            <MarionetaPersonajeSVG x={280 - climb * 20} y={1180 - climb * 320} scale={0.95} frame={frame} colorChaqueta="#9E2B25" />
          </svg>
        );
      })()}

      {escena.tipo === 'anios_tachados' && (() => {
        const lista = escena.aniosLista && escena.aniosLista.length ? escena.aniosLista : ['1913', '1926', '1938'];
        const step = Math.max(1, Math.floor(durationInFrames / lista.length));
        const idx = Math.min(lista.length - 1, Math.floor(frame / step));
        return (
          <div style={{ position: 'absolute', top: 520, left: 0, right: 0, display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
            <div style={{ backgroundColor: '#F1E3C2', border: '6px solid #2A1E14', borderRadius: 12, padding: '26px 88px', boxShadow: '0 22px 42px rgba(0,0,0,0.55)' }}>
              <CinemaAnnotate type="strike" color="#B82420" strokeWidth={12} startFrame={6} durFrames={14}>
                <span style={{ color: '#241910', fontSize: 108, fontWeight: 900, fontFamily: FONT_SANS }}>{lista[idx]}</span>
              </CinemaAnnotate>
            </div>
            {escena.subValorCentral && <div style={{ marginTop: 28, color: '#F5E7C4', fontSize: 34, fontWeight: 800, fontFamily: FONT_SERIF }}>{escena.subValorCentral}</div>}
          </div>
        );
      })()}

      {escena.tipo === 'mapa_hitos' && <MapaHitosBlock escena={escena} />}
      {escena.tipo === 'amanecer_cierre' && <AmanecerCierreBlock escena={escena} props={props} />}

      <CapaCallouts callouts={escena.callouts} />
      <CinemaAtmosphere doradoHex={props.acentoHex} claro={esDia} opacidadGrano={0.22} />
    </AbsoluteFill>
  );
};

export const LeyendaAnimada: React.FC<LeyendaAnimadaProps> = (props) => {
  const { fps } = useVideoConfig();
  const { duracionesFrames, transFrames } = useMemo(
    () => calcularDuracionesTransicion(props.escenas.map((e) => e.duracionSeg), fps, 12),
    [props.escenas, fps],
  );

  return (
    <AbsoluteFill style={{ backgroundColor: '#1E2429' }}>
      <TransitionSeries>
        {props.escenas.map((esc, idx) => (
          <React.Fragment key={esc.id}>
            <TransitionSeries.Sequence durationInFrames={duracionesFrames[idx]}>
              <EscenaLeyendaRenderer escena={esc} props={props} />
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

      <CinemaLightLeakFlash duracionesFrames={duracionesFrames} transFrames={transFrames} colorHex={props.acentoHex} />
      <CinemaKaraokeSafe palabras={props.palabras} doradoHex={props.acentoHex} cremaHex="#F3E7CB" colorActiva="#8B1E1E" estilo="cartel_crema" topPx={148} />
      <CinemaProgressRail colorHex={props.acentoHex} bottomPx={208} marcaPie="@LASCORRELATIVASMURCIANAS" />
      {props.audioVozSrc && <Audio src={resolveCinemaSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveCinemaSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.14} loop />}
    </AbsoluteFill>
  );
};
