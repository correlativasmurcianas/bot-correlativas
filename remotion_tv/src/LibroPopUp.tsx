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
  FONT_SERIF,
  calcularDuracionesTransicion,
  resolveCinemaSrc,
  useFitTextSafe,
} from './CinemaKit';

export interface PalabraPopUp {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export type TipoEscenaPopUp =
  | 'pagina_cita'
  | 'escena_popup'
  | 'multitud_popup'
  | 'muralla_gigantes'
  | 'cifra_popup'
  | 'misterio_play'
  | 'cierre_libro';

export interface EscenaPopUp {
  id: string;
  tipo: TipoEscenaPopUp;
  duracionSeg: number;
  esNoche?: boolean;
  tituloLibroPagina?: string;
  citaTexto?: string;
  citaRef?: string;
  imagenFondoPopUpSrc?: string;
  imagenHeroSrc?: string;
  imagenSecundariaSrc?: string;
  numFiguras?: number;
  cifraGigante?: string;
  numIconos?: number;
  tituloTapa?: string;
}

export interface LibroPopUpProps {
  tituloTapa: string;
  tunicaHex: string;
  acentoHex: string;
  tunicaLarga?: boolean;
  escenas: EscenaPopUp[];
  palabras: PalabraPopUp[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
}

export const PROPS_DEMO_LIBRO_POPUP: LibroPopUpProps = {
  tituloTapa: 'ARCHIVO DE MURCIA',
  tunicaHex: '#4B2668',
  acentoHex: '#D4B062',
  tunicaLarga: false,
  escenas: [
    { id: 'cita', tipo: 'pagina_cita', duracionSeg: 4.2, tituloLibroPagina: 'PROTOCOLO NOTARIAL', citaTexto: '«Se asentó memoria cierta de la procesión y sus pasos»', citaRef: 'Archivo de Murcia · s. XVIII' },
    { id: 'mult', tipo: 'multitud_popup', duracionSeg: 4.5, numFiguras: 8 },
    { id: 'cifra', tipo: 'cifra_popup', duracionSeg: 4.2, cifraGigante: '40', numIconos: 8 },
    { id: 'cierre', tipo: 'cierre_libro', duracionSeg: 3.5, tituloTapa: 'ARCHIVO DE MURCIA' },
  ],
  palabras: [
    { texto: 'En', inicioSeg: 0.1, finSeg: 0.35 },
    { texto: 'este', inicioSeg: 0.35, finSeg: 0.65 },
    { texto: 'antiguo', inicioSeg: 0.65, finSeg: 1.15 },
    { texto: 'libro', inicioSeg: 1.15, finSeg: 1.55 },
    { texto: 'quedó', inicioSeg: 1.55, finSeg: 1.95 },
    { texto: 'escrita', inicioSeg: 1.95, finSeg: 2.45 },
    { texto: 'la', inicioSeg: 2.45, finSeg: 2.65 },
    { texto: 'crónica', inicioSeg: 2.65, finSeg: 3.25 },
    { texto: 'real.', inicioSeg: 3.25, finSeg: 3.9 },
  ],
};

export const calcularFramesLibroPopUp = (escenas: EscenaPopUp[], fps = 30): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const MesaYVelasFondo: React.FC<{ frame: number }> = ({ frame }) => {
  const velas = [
    { x: 155, y: 235, w: 66, h: 250, p: 0.2 },
    { x: 258, y: 315, w: 54, h: 175, p: 1.6 },
    { x: 860, y: 215, w: 64, h: 210, p: 2.9 },
  ];
  return (
    <AbsoluteFill style={{ background: 'radial-gradient(circle at 50% 62%, #3F2217 0%, #1F100A 68%, #100704 100%)' }}>
      <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
        <defs>
          <radialGradient id="velaPopHaloV3" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#FFCF66" stopOpacity="0.56" />
            <stop offset="100%" stopColor="#FF9E2C" stopOpacity="0" />
          </radialGradient>
        </defs>
        {velas.map((v, i) => {
          const fl = 0.86 + 0.16 * Math.sin(frame * 0.42 + v.p * 3) + 0.06 * Math.cos(frame * 0.72 + v.p);
          return (
            <g key={i}>
              <circle cx={v.x + v.w / 2} cy={v.y - 24} r={145 * fl} fill="url(#velaPopHaloV3)" />
              <rect x={v.x} y={v.y} width={v.w} height={v.h} rx="10" fill="#EFE4CC" />
              <ellipse cx={v.x + v.w / 2} cy={v.y} rx={v.w / 2} ry="10" fill="#FAF4E6" />
              <ellipse cx={v.x + v.w / 2} cy={v.y - 26} rx={12 * fl} ry={28 * fl} fill="#FFD56B" />
              <ellipse cx={v.x + v.w / 2} cy={v.y - 18} rx={5} ry={13} fill="#FFFFFF" />
            </g>
          );
        })}
      </svg>
    </AbsoluteFill>
  );
};

const LibroAbiertoBase: React.FC = () => (
  <div style={{ position: 'absolute', bottom: 370, left: 56, right: 56, height: 500, perspective: 1400 }}>
    <div style={{ position: 'relative', width: '100%', height: '100%', backgroundColor: '#5B2219', borderRadius: 16, padding: 18, boxShadow: '0 32px 64px rgba(0,0,0,0.72)', transform: 'rotateX(22deg)', transformOrigin: 'bottom center', display: 'flex', gap: 6 }}>
      <div style={{ flex: 1, backgroundColor: '#F3E8CE', borderRadius: '10px 4px 4px 10px', boxShadow: 'inset -18px 0 28px rgba(72,42,18,0.22)' }} />
      <div style={{ flex: 1, backgroundColor: '#EFE3C6', borderRadius: '4px 10px 10px 4px', boxShadow: 'inset 18px 0 28px rgba(72,42,18,0.22)' }} />
      <div style={{ position: 'absolute', left: '49.2%', bottom: -40, width: 18, height: 76, backgroundColor: '#A6231F', borderRadius: '0 0 4px 4px' }} />
    </div>
  </div>
);

const FiguraCartonCofradeSVG: React.FC<{
  x: number; y: number; scale?: number; tunicaHex: string; acentoHex: string; tunicaLarga: boolean;
}> = ({ x, y, scale = 1, tunicaHex, acentoHex, tunicaLarga }) => (
  <g transform={`translate(${x} ${y}) scale(${scale})`}>
    <path d="M0,-126 L-36,24 L-50,152 L50,152 L36,24 Z" fill="#FAF4E6" />
    {!tunicaLarga && <polygon points="-36,102 36,102 42,144 -42,144" fill="#F2ECE0" stroke="#281810" strokeWidth="3" />}
    <path d={tunicaLarga ? 'M-30,18 L30,18 L42,144 L-42,144 Z' : 'M-30,18 L30,18 L40,108 L-40,108 Z'} fill={tunicaHex} stroke="#281810" strokeWidth="3.5" />
    <rect x="-36" y="72" width="72" height="10" rx="4" fill={acentoHex} />
    <path d="M0,-116 L-25,22 L25,22 Z" fill={tunicaHex} stroke="#281810" strokeWidth="3.5" />
  </g>
);

const PaginaCitaBlock: React.FC<{ escena: EscenaPopUp; props: LibroPopUpProps }> = ({
  escena,
  props,
}) => {
  const frame = useCurrentFrame();
  const zoom = 1.0 + Math.min(0.06, frame * 0.0007);
  const tit = escena.tituloLibroPagina || 'ARCHIVO HISTÓRICO';
  const cita = escena.citaTexto || 'Documento histórico original de Murcia';
  const fsTit = useFitTextSafe({ text: tit, withinWidth: 690, fontFamily: FONT_SERIF, fontWeight: '800', maxFontSize: 28, minFontSize: 18, letterSpacing: '4px' });
  const fsCita = useFitTextSafe({ text: cita, withinWidth: 660, fontFamily: FONT_ITALIC, fontWeight: '700', maxFontSize: 44, minFontSize: 26, maxLines: 3 });

  return (
    <AbsoluteFill>
      <MesaYVelasFondo frame={frame} />
      <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', paddingBottom: 120, transform: `scale(${zoom})` }}>
        <div style={{ width: 860, minHeight: 680, backgroundColor: '#F3E7CC', border: '10px solid #5B2219', borderRadius: 18, padding: '58px 66px', boxShadow: '0 32px 68px rgba(0,0,0,0.72)', textAlign: 'center' }}>
          <div style={{ color: '#6E4C2D', fontSize: fsTit, fontWeight: 800, letterSpacing: 4, fontFamily: FONT_SERIF }}>{tit}</div>
          <div style={{ marginTop: 40, backgroundColor: '#F6E8CC', borderRadius: 10, padding: '28px 32px', color: '#22150C', fontSize: fsCita, fontWeight: 700, lineHeight: 1.28, fontFamily: FONT_ITALIC, fontStyle: 'italic', boxShadow: '0 10px 24px rgba(0,0,0,0.12)' }}>
            <CinemaAnnotate type="highlight" color="rgba(240, 199, 94, 0.65)" startFrame={8} durFrames={20}>
              {cita}
            </CinemaAnnotate>
          </div>
          {escena.citaRef && (
            <div style={{ marginTop: 28, color: '#4A3420', fontSize: 26, fontWeight: 700, fontFamily: FONT_SERIF }}>{escena.citaRef}</div>
          )}
        </div>
      </div>
      <CinemaAtmosphere doradoHex={props.acentoHex} opacidadGrano={0.22} />
    </AbsoluteFill>
  );
};

const CierreLibroPopUpBlock: React.FC<{ escena: EscenaPopUp; props: LibroPopUpProps }> = ({
  escena,
  props,
}) => {
  const frame = useCurrentFrame();
  const closeAng = interpolate(frame, [0, 26], [-62, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: CINEMA_EASE });
  const tit = escena.tituloTapa || props.tituloTapa;
  const fsTapa = useFitTextSafe({ text: tit, withinWidth: 540, fontFamily: FONT_SERIF, fontWeight: '900', maxFontSize: 54, minFontSize: 28, maxLines: 2, letterSpacing: '3px' });

  return (
    <AbsoluteFill>
      <MesaYVelasFondo frame={frame} />
      <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', paddingBottom: 120, perspective: 1400 }}>
        <div style={{ width: 660, height: 800, backgroundColor: '#691D19', border: `7px solid ${props.acentoHex}`, borderRadius: '14px 28px 28px 14px', boxShadow: '0 36px 72px rgba(0,0,0,0.82)', transform: `rotateY(${closeAng}deg)`, transformOrigin: 'left center', display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', padding: 48, textAlign: 'center' }}>
          <div style={{ color: '#E8C268', fontSize: fsTapa, fontWeight: 900, fontFamily: FONT_SERIF, letterSpacing: 3, padding: '8px 18px' }}>
            <CinemaAnnotate type="box" color={props.acentoHex} strokeWidth={4} startFrame={10} durFrames={18}>
              {tit}
            </CinemaAnnotate>
          </div>
          <div style={{ marginTop: 40, width: 14, height: 132, backgroundColor: '#E8C268', borderRadius: 4, position: 'relative' }}>
            <div style={{ position: 'absolute', top: 36, left: -44, width: 102, height: 14, backgroundColor: '#E8C268', borderRadius: 4 }} />
          </div>
        </div>
      </div>
      <CinemaAtmosphere doradoHex={props.acentoHex} opacidadGrano={0.22} />
    </AbsoluteFill>
  );
};

const EscenaPopUpRenderer: React.FC<{ escena: EscenaPopUp; props: LibroPopUpProps }> = ({
  escena,
  props,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const popStage = spring({ frame, fps, config: { damping: 14, stiffness: 108 } });
  const popFront = spring({ frame: Math.max(0, frame - 8), fps, config: { damping: 13, stiffness: 118 } });

  if (escena.tipo === 'pagina_cita') return <PaginaCitaBlock escena={escena} props={props} />;
  if (escena.tipo === 'cierre_libro') return <CierreLibroPopUpBlock escena={escena} props={props} />;

  const tiltStage = (1 - popStage) * 86;
  const tiltFront = (1 - popFront) * 88;
  const nFigs = Math.min(8, Math.max(3, escena.numFiguras ?? 6));

  return (
    <AbsoluteFill>
      <MesaYVelasFondo frame={frame} />
      <LibroAbiertoBase />
      <div style={{ position: 'absolute', bottom: 590, left: 88, right: 88, height: 740, perspective: 1400 }}>
        <div style={{ width: '100%', height: '100%', backgroundColor: escena.esNoche ? '#183354' : '#E5B460', border: '8px solid #FAF4E6', borderRadius: '380px 380px 18px 18px', overflow: 'hidden', boxShadow: '0 22px 46px rgba(0,0,0,0.58)', transformOrigin: 'bottom center', transform: `rotateX(${tiltStage}deg)` }}>
          {escena.imagenFondoPopUpSrc ? (
            <CinemaPhotoStage src={escena.imagenFondoPopUpSrc} width="100%" height="100%" fit="cover" borderRadius={0} />
          ) : (
            <svg width="904" height="740" viewBox="0 0 904 760">
              {!escena.esNoche ? (
                <>
                  <circle cx="560" cy="290" r="140" fill="#F8DC88" opacity="0.65" />
                  <path d="M0,480 Q240,360 480,450 Q700,370 904,470 L904,760 L0,760 Z" fill="#5D8A44" />
                  <path d="M0,560 Q320,470 640,560 Q800,520 904,570 L904,760 L0,760 Z" fill="#C97E3E" />
                </>
              ) : (
                Array.from({ length: 18 }).map((_, idx) => <circle key={idx} cx={80 + ((idx * 137) % 740)} cy={110 + ((idx * 89) % 340)} r={idx % 3 === 0 ? 7 : 4} fill="#FFE694" />)
              )}
            </svg>
          )}
        </div>
      </div>

      <div style={{ position: 'absolute', bottom: 530, left: 88, right: 88, height: 520, perspective: 1400, pointerEvents: 'none' }}>
        <div style={{ width: '100%', height: '100%', transformOrigin: 'bottom center', transform: `rotateX(${tiltFront}deg)`, display: 'flex', alignItems: 'flex-end', justifyContent: 'center' }}>
          {escena.imagenHeroSrc ? (
            <Img src={resolveCinemaSrc(escena.imagenHeroSrc)} style={{ width: 600, height: 500, objectFit: 'contain', filter: 'drop-shadow(0 16px 24px rgba(0,0,0,0.45))' }} />
          ) : escena.tipo === 'cifra_popup' ? (
            <div style={{ textAlign: 'center', paddingBottom: 40 }}>
              <CinemaAnnotate type="circle" color={props.acentoHex} strokeWidth={6} startFrame={10} durFrames={20}>
                <div style={{ fontSize: 195, fontWeight: 900, fontFamily: FONT_SERIF, color: '#E8A83E', WebkitTextStroke: '10px #FAF4E6', paintOrder: 'stroke fill', filter: 'drop-shadow(0 18px 26px rgba(0,0,0,0.55))', lineHeight: 0.95, padding: '0 28px' }}>
                  {escena.cifraGigante || '40'}
                </div>
              </CinemaAnnotate>
            </div>
          ) : (
            <svg width="880" height="420" viewBox="0 0 880 420">
              {Array.from({ length: nFigs }).map((_, idx) => (
                <FiguraCartonCofradeSVG key={idx} x={140 + (idx * 600) / Math.max(1, nFigs - 1)} y={idx % 2 === 0 ? 270 : 300} scale={0.72} tunicaHex={props.tunicaHex} acentoHex={props.acentoHex} tunicaLarga={Boolean(props.tunicaLarga)} />
              ))}
            </svg>
          )}
        </div>
      </div>

      <CinemaAtmosphere doradoHex={props.acentoHex} opacidadGrano={0.22} />
    </AbsoluteFill>
  );
};

export const LibroPopUp: React.FC<LibroPopUpProps> = (props) => {
  const { fps } = useVideoConfig();
  const { duracionesFrames, transFrames } = useMemo(
    () => calcularDuracionesTransicion(props.escenas.map((e) => e.duracionSeg), fps, 14),
    [props.escenas, fps],
  );

  return (
    <AbsoluteFill style={{ backgroundColor: '#100704' }}>
      <TransitionSeries>
        {props.escenas.map((esc, idx) => (
          <React.Fragment key={esc.id}>
            <TransitionSeries.Sequence durationInFrames={duracionesFrames[idx]}>
              <EscenaPopUpRenderer escena={esc} props={props} />
            </TransitionSeries.Sequence>
            {idx < props.escenas.length - 1 && transFrames > 0 && (
              <TransitionSeries.Transition
                presentation={idx % 2 === 0 ? fade() : slide({ direction: 'from-bottom' })}
                timing={
                  idx % 2 === 0
                    ? linearTiming({ durationInFrames: transFrames })
                    : springTiming({ config: { damping: 24, stiffness: 155 }, durationInFrames: transFrames })
                }
                motionBlur={idx % 2 === 0 ? undefined : CINEMA_SLIDE_BLUR}
              />
            )}
          </React.Fragment>
        ))}
      </TransitionSeries>

      <CinemaLightLeakFlash duracionesFrames={duracionesFrames} transFrames={transFrames} colorHex={props.acentoHex} />
      <CinemaKaraokeSafe palabras={props.palabras} doradoHex="#F5B841" cremaHex="#FFFFFF" bottomPx={292} />
      <CinemaProgressRail colorHex={props.acentoHex} bottomPx={208} marcaPie="@LASCORRELATIVASMURCIANAS" />
      {props.audioVozSrc && <Audio src={resolveCinemaSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveCinemaSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.14} loop />}
    </AbsoluteFill>
  );
};
