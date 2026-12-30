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

export interface PalabraPapel {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export type TipoEscenaPapel =
  | 'portada_diorama'
  | 'decreto_lacrado'
  | 'escena_capas'
  | 'retrato_carton'
  | 'mapa_ruta'
  | 'cierre_libro';

export interface PuntoMapaPapel {
  x: number;
  y: number;
  etiqueta: string;
}

export interface EscenaPapel {
  id: string;
  tipo: TipoEscenaPapel;
  duracionSeg: number;
  imagenFondoSrc?: string;
  imagenHeroSrc?: string;
  imagenPortadaCentroSrc?: string;
  imagenPortadaIzqSrc?: string;
  imagenPortadaDerSrc?: string;
  etiquetaSuper?: string;
  tituloCartel?: string;
  etiquetaRigor?: string;
  textoDecreto?: string;
  origenMapa?: PuntoMapaPapel;
  destinoMapa?: PuntoMapaPapel;
  tituloLibro?: string;
  subtituloLibro?: string;
  ctaTexto?: string;
}

export interface DioramaPapelProps {
  marcaNombre: string;
  tunicaHex: string;
  acentoHex: string;
  tunicaLarga?: boolean;
  escenas: EscenaPapel[];
  palabras: PalabraPapel[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
}

export const PROPS_DEMO_DIORAMA_PAPEL: DioramaPapelProps = {
  marcaNombre: 'LAS CORRELATIVAS MURCIANAS',
  tunicaHex: '#B81D24',
  acentoHex: '#D8B362',
  tunicaLarga: false,
  escenas: [
    { id: 'portada', tipo: 'portada_diorama', duracionSeg: 5.0, etiquetaSuper: 'DE MURCIA AL MUNDO', tituloCartel: 'Crónica en papel' },
    { id: 'decreto', tipo: 'decreto_lacrado', duracionSeg: 5.0, textoDecreto: 'En esta ciudad de Murcia, ante el escribano real, se registró el protocolo y memoria de la procesión conforme a costumbre antigua.', etiquetaRigor: 'Fuente documental de archivo' },
    { id: 'capas', tipo: 'escena_capas', duracionSeg: 4.5, etiquetaSuper: 'SIGLO XVIII', tituloCartel: 'El obrador' },
    { id: 'mapa', tipo: 'mapa_ruta', duracionSeg: 4.5, etiquetaSuper: 'RUTA HISTÓRICA', tituloCartel: 'Llega a Murcia', origenMapa: { x: 250, y: 1120, etiqueta: 'ORIGEN' }, destinoMapa: { x: 790, y: 740, etiqueta: 'MURCIA' } },
    { id: 'cierre', tipo: 'cierre_libro', duracionSeg: 4.5, tituloLibro: 'Archivo de Murcia', subtituloLibro: 'Crónicas y protocolos', ctaTexto: '¿QUIERES LEER EL DOSSIER?' },
  ],
  palabras: [
    { texto: '¿Sabías', inicioSeg: 0.1, finSeg: 0.55 },
    { texto: 'que', inicioSeg: 0.55, finSeg: 0.72 },
    { texto: 'esta', inicioSeg: 0.72, finSeg: 0.98 },
    { texto: 'historia', inicioSeg: 0.98, finSeg: 1.55 },
    { texto: 'nació', inicioSeg: 1.55, finSeg: 1.95 },
    { texto: 'en', inicioSeg: 1.95, finSeg: 2.15 },
    { texto: 'un', inicioSeg: 2.15, finSeg: 2.35 },
    { texto: 'antiguo', inicioSeg: 2.35, finSeg: 2.85 },
    { texto: 'protocolo?', inicioSeg: 2.85, finSeg: 3.65 },
  ],
};

export const calcularFramesDioramaPapel = (escenas: EscenaPapel[], fps = 30): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const CartelPapelRasgado: React.FC<{
  etiquetaSuper?: string;
  titulo?: string;
  tunicaHex: string;
  top?: number;
}> = ({ etiquetaSuper, titulo, tunicaHex, top = 212 }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const pop = spring({ frame, fps, config: { damping: 15, stiffness: 128 } });
  const fsSuper = useFitTextSafe({
    text: etiquetaSuper || '',
    withinWidth: 720,
    fontFamily: FONT_SANS,
    fontWeight: '900',
    maxFontSize: 22,
    minFontSize: 15,
    letterSpacing: '0.16em',
  });
  const fsTit = useFitTextSafe({
    text: titulo || '',
    withinWidth: 720,
    fontFamily: FONT_SERIF,
    fontWeight: '900',
    maxFontSize: 46,
    minFontSize: 24,
    maxLines: 2,
  });

  if (!etiquetaSuper && !titulo) return null;

  return (
    <div style={{ position: 'absolute', top, left: 66, backgroundColor: '#F6E8CC', border: '3px solid #CBB286', padding: '16px 34px 20px', borderRadius: 6, boxShadow: '0 16px 32px rgba(32,18,8,0.32)', transform: `rotate(-1.3deg) translateY(${(1 - pop) * -24}px) scale(${0.92 + 0.08 * pop})`, opacity: pop, maxWidth: 820 }}>
      {etiquetaSuper && (
        <div style={{ color: tunicaHex, fontSize: fsSuper, fontWeight: 900, letterSpacing: '0.16em', textTransform: 'uppercase', fontFamily: FONT_SANS }}>{etiquetaSuper}</div>
      )}
      {titulo && (
        <div style={{ color: '#2B1B10', fontSize: fsTit, fontWeight: 900, fontFamily: FONT_SERIF, marginTop: 4, lineHeight: 1.12 }}>
          <CinemaAnnotate type="underline" color={tunicaHex} strokeWidth={4} startFrame={8} durFrames={18}>
            {titulo}
          </CinemaAnnotate>
        </div>
      )}
    </div>
  );
};

const DecretoLacradoBlock: React.FC<{ escena: EscenaPapel }> = ({ escena }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const ent = spring({ frame, fps, config: { damping: 15, stiffness: 118 } });
  const selloPop = spring({ frame: Math.max(0, frame - 14), fps, config: { damping: 11, stiffness: 155 } });
  const txt = escena.textoDecreto || '';
  const fsDec = useFitTextSafe({
    text: txt,
    withinWidth: 680,
    fontFamily: FONT_ITALIC,
    fontWeight: '700',
    maxFontSize: 38,
    minFontSize: 24,
    maxLines: 5,
  });

  return (
    <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', paddingBottom: 120 }}>
      <div style={{ position: 'relative', width: 820, minHeight: 780, backgroundColor: '#EBD9B5', border: '5px solid #8A6A42', borderRadius: 12, padding: '74px 68px 110px', boxShadow: '16px 22px 0 rgba(90,62,32,0.30), 0 30px 58px rgba(20,10,4,0.46)', transform: `rotate(${-1.2 + Math.sin(frame / 34) * 0.4}deg) scale(${0.90 + 0.10 * ent})` }}>
        <div style={{ color: '#2A1B10', fontSize: fsDec, lineHeight: 1.48, fontFamily: FONT_ITALIC, fontStyle: 'italic' }}>
          <CinemaAnnotate type="highlight" color="rgba(216, 179, 98, 0.34)" startFrame={10} durFrames={24}>
            {txt}
          </CinemaAnnotate>
        </div>
        {escena.etiquetaRigor && (
          <div style={{ marginTop: 44, color: '#6E5233', fontSize: 21, fontWeight: 700, fontFamily: FONT_SANS }}>{escena.etiquetaRigor}</div>
        )}
        <svg width="156" height="156" viewBox="0 0 170 170" style={{ position: 'absolute', right: 48, bottom: 40, transform: `scale(${0.25 + 0.75 * selloPop})`, opacity: selloPop }}>
          <path d="M85,12 C112,8 134,26 149,51 C162,74 162,104 146,126 C130,148 106,162 79,157 C52,152 28,139 18,113 C8,87 14,56 32,36 C48,18 66,15 85,12 Z" fill="#9E2220" stroke="#5F100E" strokeWidth="6" />
          <circle cx="85" cy="85" r="46" fill="#B52B28" stroke="#6E1513" strokeWidth="4" />
          <text x="85" y="96" textAnchor="middle" fill="#F2D0A4" fontSize="34" fontWeight="900" fontFamily={FONT_SERIF}>M</text>
        </svg>
      </div>
    </div>
  );
};

const CierreLibroBlock: React.FC<{ escena: EscenaPapel; props: DioramaPapelProps }> = ({
  escena,
  props,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const ent = spring({ frame, fps, config: { damping: 15, stiffness: 118 } });
  const tit = escena.tituloLibro || 'Archivo de Murcia';
  const cta = escena.ctaTexto || '';
  const fsLib = useFitTextSafe({
    text: tit,
    withinWidth: 390,
    fontFamily: FONT_SERIF,
    fontWeight: '900',
    maxFontSize: 48,
    minFontSize: 26,
    maxLines: 2,
  });
  const fsCta = useFitTextSafe({
    text: cta,
    withinWidth: 760,
    fontFamily: FONT_SANS,
    fontWeight: '900',
    maxFontSize: 28,
    minFontSize: 18,
  });

  return (
    <>
      <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
        <rect width="1080" height="1920" fill="#EBD8B7" />
        {[460, 390, 320, 250].map((r, i) => (
          <path key={i} d={`M${540 - r},920 L${540 - r},580 A${r},${r} 0 0 1 ${540 + r},580 L${540 + r},920`} fill={i % 2 === 0 ? '#C8774E' : '#3C6D80'} stroke="#3A2516" strokeWidth="6" />
        ))}
      </svg>
      <div style={{ position: 'absolute', top: 520, left: 300, width: 480, height: 640, borderRadius: 12, backgroundColor: '#191614', border: `6px solid ${props.acentoHex}`, boxShadow: '0 32px 64px rgba(0,0,0,0.58)', transform: `scale(${0.90 + 0.10 * ent})`, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', padding: 36, textAlign: 'center', overflow: 'hidden' }}>
        {escena.imagenPortadaCentroSrc ? (
          <CinemaPhotoStage src={escena.imagenPortadaCentroSrc} width="100%" height="100%" fit="cover" borderRadius={0} />
        ) : (
          <>
            <div style={{ color: props.acentoHex, fontSize: 19, fontWeight: 700, letterSpacing: 3, fontFamily: FONT_SANS }}>{props.marcaNombre}</div>
            <div style={{ color: '#F6EEDF', fontSize: fsLib, fontWeight: 900, fontFamily: FONT_SERIF, marginTop: 26 }}>{tit}</div>
            {escena.subtituloLibro && <div style={{ color: '#D8C8AA', fontSize: 23, marginTop: 18, fontFamily: FONT_SANS }}>{escena.subtituloLibro}</div>}
          </>
        )}
      </div>
      {cta && (
        <div style={{ position: 'absolute', top: 1205, left: 72, right: 72, textAlign: 'center' }}>
          <CinemaAnnotate type="box" color={props.tunicaHex} strokeWidth={4} startFrame={10} durFrames={18}>
            <span style={{ backgroundColor: '#2B1B10', color: '#F6E8CC', padding: '14px 34px', borderRadius: 999, fontSize: fsCta, fontWeight: 900, fontFamily: FONT_SANS, display: 'inline-block' }}>
              {cta}
            </span>
          </CinemaAnnotate>
        </div>
      )}
    </>
  );
};

const FondoPapelBaseSVG: React.FC<{ frame: number; tunicaHex: string; acentoHex: string }> = ({
  frame,
  tunicaHex,
  acentoHex,
}) => {
  const waveShift = Math.sin(frame / 24) * 16;
  return (
    <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
      <defs>
        <filter id="sombraCapaPapelV3" x="-10%" y="-10%" width="120%" height="125%">
          <feDropShadow dx="0" dy="10" stdDeviation="10" floodColor="#23140A" floodOpacity="0.28" />
        </filter>
      </defs>
      <rect width="1080" height="1920" fill="#F0DFC1" />
      <circle cx="820" cy="430" r="106" fill={acentoHex} opacity="0.86" filter="url(#sombraCapaPapelV3)" />
      <path d="M90,340 Q180,290 280,335 Q360,305 440,345 L440,395 L90,395 Z" fill="#FBF3E4" filter="url(#sombraCapaPapelV3)" />
      <path d="M-20,960 Q280,740 580,860 Q850,740 1100,900 L1100,1920 L-20,1920 Z" fill="#C98A55" filter="url(#sombraCapaPapelV3)" />
      <path d="M-20,1110 Q320,930 690,1060 Q910,980 1100,1090 L1100,1920 L-20,1920 Z" fill={tunicaHex} opacity="0.86" filter="url(#sombraCapaPapelV3)" />
      <path d={`M-40,1260 Q${260 + waveShift},1180 ${540 + waveShift},1260 Q${820 + waveShift},1340 1120,1240 L1120,1920 L-40,1920 Z`} fill="#396E7E" filter="url(#sombraCapaPapelV3)" />
      <path d={`M-40,1410 Q${300 - waveShift},1340 ${620 - waveShift},1415 Q${860 - waveShift},1480 1120,1395 L1120,1920 L-40,1920 Z`} fill="#244E5B" filter="url(#sombraCapaPapelV3)" />
    </svg>
  );
};

const EscenaPapelRenderer: React.FC<{ escena: EscenaPapel; props: DioramaPapelProps }> = ({
  escena,
  props,
}) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const ent = spring({ frame, fps, config: { damping: 15, stiffness: 118 } });

  return (
    <AbsoluteFill style={{ backgroundColor: '#EAD7B5', overflow: 'hidden' }}>
      {escena.imagenFondoSrc && escena.tipo !== 'decreto_lacrado' ? (
        <CinemaPhotoStage src={escena.imagenFondoSrc} width="100%" height="100%" fit="cover" direccion="zoom" borderRadius={0} sepia={0.12} />
      ) : (
        <FondoPapelBaseSVG frame={frame} tunicaHex={props.tunicaHex} acentoHex={props.acentoHex} />
      )}

      {(escena.tipo === 'portada_diorama' || escena.tipo === 'escena_capas') && (
        <>
          {escena.imagenHeroSrc && (
            <div style={{ position: 'absolute', bottom: 320, left: 0, right: 0, display: 'flex', justifyContent: 'center', transform: `translateY(${(1 - ent) * 48 + Math.sin(frame / 18) * 5}px) scale(${0.92 + 0.08 * ent})` }}>
              <Img src={resolveCinemaSrc(escena.imagenHeroSrc)} style={{ width: 720, height: 860, objectFit: 'contain', filter: 'drop-shadow(0 26px 34px rgba(20,10,4,0.48))' }} />
            </div>
          )}
          <CartelPapelRasgado etiquetaSuper={escena.etiquetaSuper} titulo={escena.tituloCartel} tunicaHex={props.tunicaHex} />
          {escena.etiquetaRigor && escena.imagenHeroSrc && (
            <div style={{ position: 'absolute', top: 382, left: 72, backgroundColor: 'rgba(28,18,12,0.78)', color: '#F5E7C4', fontSize: 19, padding: '6px 16px', borderRadius: 6, fontFamily: FONT_SANS }}>
              {escena.etiquetaRigor}
            </div>
          )}
        </>
      )}

      {escena.tipo === 'decreto_lacrado' && <DecretoLacradoBlock escena={escena} />}
      {escena.tipo === 'retrato_carton' && <CartelPapelRasgado etiquetaSuper={escena.etiquetaSuper} titulo={escena.tituloCartel} tunicaHex={props.tunicaHex} top={250} />}

      {escena.tipo === 'mapa_ruta' && (() => {
        const orig = escena.origenMapa ?? { x: 240, y: 1120, etiqueta: 'ORIGEN' };
        const dest = escena.destinoMapa ?? { x: 800, y: 740, etiqueta: 'MURCIA' };
        const ctrlX = (orig.x + dest.x) * 0.5 - 120;
        const ctrlY = Math.min(orig.y, dest.y) - 180;
        const dPath = `M ${orig.x},${orig.y} Q ${ctrlX},${ctrlY} ${dest.x},${dest.y}`;
        const drawProg = interpolate(frame, [8, Math.max(20, durationInFrames - 18)], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: CINEMA_EASE });
        const inv = 1 - drawProg;
        const dotX = inv * inv * orig.x + 2 * inv * drawProg * ctrlX + drawProg * drawProg * dest.x;
        const dotY = inv * inv * orig.y + 2 * inv * drawProg * ctrlY + drawProg * drawProg * dest.y;

        return (
          <>
            {!escena.imagenFondoSrc && (
              <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
                <rect width="1080" height="1920" fill="#779AA8" />
                <path d="M80,960 Q220,860 360,1040 Q320,1260 220,1480 Q140,1280 80,960 Z" fill="#E6CFA8" stroke="#5A422B" strokeWidth="6" />
                <path d="M620,620 Q840,560 980,720 Q890,890 660,860 Z" fill="#E6CFA8" stroke="#5A422B" strokeWidth="6" />
              </svg>
            )}
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              <path d={dPath} fill="none" stroke="#C13B2A" strokeWidth="20" strokeLinecap="round" pathLength={100} strokeDasharray={100} strokeDashoffset={100 - drawProg * 100} />
              <circle cx={orig.x} cy={orig.y} r="18" fill="#C13B2A" stroke="#F6E8CC" strokeWidth="6" />
              <text x={orig.x} y={orig.y + 56} textAnchor="middle" fill="#2A1B10" fontSize="26" fontWeight="900" fontFamily={FONT_SANS}>{orig.etiqueta}</text>
              <circle cx={dest.x} cy={dest.y} r="22" fill={props.acentoHex} stroke="#2A1B10" strokeWidth="6" opacity={drawProg > 0.85 ? 1 : 0.45} />
              <text x={dest.x} y={dest.y - 42} textAnchor="middle" fill="#2A1B10" fontSize="28" fontWeight="900" fontFamily={FONT_SANS}>{dest.etiqueta}</text>
              <g transform={`translate(${dotX} ${dotY})`}>
                <rect x="-24" y="-24" width="48" height="48" rx="8" fill="#8C5D34" stroke="#2A1B10" strokeWidth="5" />
                <circle cx="0" cy="0" r="9" fill="#2A1B10" />
              </g>
            </svg>
            <CartelPapelRasgado etiquetaSuper={escena.etiquetaSuper} titulo={escena.tituloCartel} tunicaHex={props.tunicaHex} />
          </>
        );
      })()}

      {escena.tipo === 'cierre_libro' && <CierreLibroBlock escena={escena} props={props} />}

      <CinemaAtmosphere claro opacidadGrano={0.22} />
    </AbsoluteFill>
  );
};

export const DioramaPapel: React.FC<DioramaPapelProps> = (props) => {
  const { fps } = useVideoConfig();
  const { duracionesFrames, transFrames } = useMemo(
    () => calcularDuracionesTransicion(props.escenas.map((e) => e.duracionSeg), fps, 12),
    [props.escenas, fps],
  );

  return (
    <AbsoluteFill style={{ backgroundColor: '#EAD7B5' }}>
      <TransitionSeries>
        {props.escenas.map((esc, idx) => (
          <React.Fragment key={esc.id}>
            <TransitionSeries.Sequence durationInFrames={duracionesFrames[idx]}>
              <EscenaPapelRenderer escena={esc} props={props} />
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

      <CinemaLightLeakFlash duracionesFrames={duracionesFrames} transFrames={transFrames} colorHex={props.acentoHex} />
      <CinemaKaraokeSafe palabras={props.palabras} doradoHex={props.acentoHex} cremaHex="#FAF3E3" bottomPx={292} />
      <CinemaProgressRail colorHex={props.tunicaHex} bottomPx={208} marcaPie={props.marcaNombre} cremaHex="#2B1B10" />
      {props.audioVozSrc && <Audio src={resolveCinemaSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveCinemaSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.14} loop />}
    </AbsoluteFill>
  );
};
