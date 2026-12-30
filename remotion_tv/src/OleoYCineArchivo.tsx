import React, { useMemo } from 'react';
import {
  AbsoluteFill,
  Audio,
  Img,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import { TransitionSeries, linearTiming, springTiming } from '@remotion/transitions';
import { fade } from '@remotion/transitions/fade';
import { slide } from '@remotion/transitions/slide';
import {
  CINEMA_SLIDE_BLUR,
  CinemaAnnotate,
  CinemaAtmosphere,
  CinemaKaraokeSafe,
  CinemaLightLeakFlash,
  CinemaPhotoStage,
  CinemaProgressRail,
  FONT_SANS,
  FONT_SERIF,
  calcularDuracionesTransicion,
  resolveCinemaSrc,
  useFitTextSafe,
} from './CinemaKit';

export interface PalabraOleo {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export type VarianteOleo = 'oleo_clasico' | 'novela_grafica';

export type TipoEscenaOleo =
  | 'portada_epica'
  | 'cuadro_historia'
  | 'altar_icono'
  | 'cierre_archivo';

export interface EscenaOleo {
  id: string;
  tipo: TipoEscenaOleo;
  duracionSeg: number;
  imagenSrc?: string;
  etiquetaKicker?: string;
  tituloGrande?: string;
  subtituloCinta?: string;
  mostrarVelas?: boolean;
  mostrarRayos?: boolean;
  paneoDir?: 'izq' | 'der' | 'zoom';
  palabraCta?: string;
}

export interface OleoYCineArchivoProps {
  variante: VarianteOleo;
  cintaSuperior: string;
  marcaNombre: string;
  logoSrc?: string;
  doradoHex: string;
  cremaHex: string;
  tunicaHex: string;
  escenas: EscenaOleo[];
  palabras: PalabraOleo[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
}

export const PROPS_DEMO_OLEO_CINE: OleoYCineArchivoProps = {
  variante: 'oleo_clasico',
  cintaSuperior: 'ESTO SUCEDIÓ · MURCIA 1763',
  marcaNombre: '@lascorrelativasmurcianas',
  doradoHex: '#E5BC66',
  cremaHex: '#F4EAD2',
  tunicaHex: '#4B2668',
  escenas: [
    { id: 'port', tipo: 'portada_epica', duracionSeg: 4.5, etiquetaKicker: 'ESTO SUCEDIÓ', tituloGrande: 'MARZO 1763', mostrarRayos: true, paneoDir: 'zoom' },
    { id: 'cuadro1', tipo: 'cuadro_historia', duracionSeg: 4.8, mostrarRayos: true, paneoDir: 'der' },
    { id: 'altar', tipo: 'altar_icono', duracionSeg: 4.5, mostrarVelas: true, paneoDir: 'izq' },
    { id: 'cierre', tipo: 'cierre_archivo', duracionSeg: 4.5, etiquetaKicker: 'ESCRIBE EN LOS COMENTARIOS', palabraCta: 'ARCHIVO', mostrarRayos: true, paneoDir: 'zoom' },
  ],
  palabras: [
    { texto: 'En', inicioSeg: 0.1, finSeg: 0.35 },
    { texto: 'marzo', inicioSeg: 0.35, finSeg: 0.8 },
    { texto: 'de', inicioSeg: 0.8, finSeg: 0.98 },
    { texto: 'mil', inicioSeg: 0.98, finSeg: 1.25 },
    { texto: 'setecientos', inicioSeg: 1.25, finSeg: 2.0 },
    { texto: 'sesenta', inicioSeg: 2.0, finSeg: 2.5 },
    { texto: 'y', inicioSeg: 2.5, finSeg: 2.68 },
    { texto: 'tres...', inicioSeg: 2.68, finSeg: 3.4 },
  ],
};

export const calcularFramesOleoYCine = (
  escenas: EscenaOleo[],
  fps = 30,
): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const FondoPinturaRespaldo: React.FC<{
  dorado: string;
  tunicaHex: string;
  esAltar: boolean;
}> = ({ dorado, tunicaHex, esAltar }) => (
  <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
    <defs>
      <radialGradient id="respaldoOleoV3" cx="50%" cy="38%" r="68%">
        <stop offset="0%" stopColor={esAltar ? '#6A3820' : '#8A5D38'} />
        <stop offset="55%" stopColor="#3B2418" />
        <stop offset="100%" stopColor="#140C08" />
      </radialGradient>
    </defs>
    <rect width="1080" height="1920" fill="url(#respaldoOleoV3)" />
    <path d="M160,1700 L160,640 Q540,210 920,640 L920,1700" fill="none" stroke={dorado} strokeWidth="5" strokeOpacity="0.28" />
    {esAltar && (
      <g>
        <rect x="240" y="340" width="600" height="820" rx="18" fill="#1F120D" stroke={dorado} strokeWidth="8" />
        <path d="M540,460 L450,760 L630,760 Z" fill={tunicaHex} opacity="0.82" />
        <circle cx="540" cy="465" r="56" fill="none" stroke={dorado} strokeWidth="5" />
      </g>
    )}
  </svg>
);

const VelasAltarOverlay: React.FC<{ frame: number }> = ({ frame }) => (
  <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
    <defs>
      <radialGradient id="haloVelaOleoV3" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stopColor="#FFD270" stopOpacity="0.58" />
        <stop offset="100%" stopColor="#FF9E2C" stopOpacity="0" />
      </radialGradient>
    </defs>
    {[175, 260, 820, 905].map((vx, i) => {
      const fl = 0.86 + 0.18 * Math.sin(frame * 0.42 + i * 1.9);
      const topY = 1220 + (i % 2) * 44;
      return (
        <g key={i}>
          <circle cx={vx} cy={topY - 16} r={96 * fl} fill="url(#haloVelaOleoV3)" />
          <rect x={vx - 12} y={topY} width="24" height="220" rx="6" fill="#EFE4CB" />
          <ellipse cx={vx} cy={topY - 16} rx={10 * fl} ry={22 * fl} fill="#FFE07D" />
          <ellipse cx={vx} cy={topY - 11} rx={4.5} ry={11} fill="#FFFFFF" />
        </g>
      );
    })}
  </svg>
);

const PortadaEpicaBlock: React.FC<{
  escena: EscenaOleo;
  props: OleoYCineArchivoProps;
}> = ({ escena, props }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const ent = spring({ frame, fps, config: { damping: 16, stiffness: 112 } });
  const tit = escena.tituloGrande || '';
  const fsTit = useFitTextSafe({
    text: tit,
    withinWidth: 880,
    fontFamily: FONT_SERIF,
    fontWeight: '900',
    maxFontSize: 82,
    minFontSize: 40,
    maxLines: 2,
  });

  return (
    <div style={{ position: 'absolute', top: 255, left: 72, right: 72, textAlign: 'center', opacity: ent, transform: `translateY(${(1 - ent) * -18}px) scale(${0.94 + 0.06 * ent})` }}>
      {escena.etiquetaKicker && (
        <div style={{ color: props.cremaHex, fontSize: 28, fontWeight: 700, letterSpacing: '0.24em', fontFamily: FONT_SERIF, textShadow: '0 4px 16px rgba(0,0,0,0.8)' }}>
          {escena.etiquetaKicker}
        </div>
      )}
      {tit && (
        <div style={{ color: props.doradoHex, fontSize: fsTit, fontWeight: 900, fontFamily: FONT_SERIF, marginTop: 12, lineHeight: 1.12, textShadow: '0 10px 30px rgba(0,0,0,0.85)' }}>
          <CinemaAnnotate type="underline" color={props.doradoHex} strokeWidth={5} startFrame={10} durFrames={18}>
            {tit}
          </CinemaAnnotate>
        </div>
      )}
    </div>
  );
};

const CierreArchivoBlock: React.FC<{
  escena: EscenaOleo;
  props: OleoYCineArchivoProps;
}> = ({ escena, props }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const ent = spring({ frame, fps, config: { damping: 16, stiffness: 112 } });
  const ctaWord = escena.palabraCta || 'ARCHIVO';
  const fsCta = useFitTextSafe({
    text: ctaWord,
    withinWidth: 640,
    fontFamily: FONT_SERIF,
    fontWeight: '900',
    maxFontSize: 68,
    minFontSize: 32,
    letterSpacing: '4px',
  });

  return (
    <div style={{ position: 'absolute', top: 440, left: 84, right: 84, display: 'flex', flexDirection: 'column', alignItems: 'center', opacity: ent, transform: `scale(${0.92 + 0.08 * ent})` }}>
      <div style={{ backgroundColor: 'rgba(235, 220, 186, 0.95)', border: `4px solid ${props.doradoHex}`, borderRadius: 12, padding: '28px 54px', textAlign: 'center', boxShadow: '0 24px 52px rgba(0,0,0,0.72)' }}>
        <div style={{ color: '#3A281A', fontSize: 22, fontWeight: 800, letterSpacing: '0.16em', fontFamily: FONT_SANS }}>
          {escena.etiquetaKicker || 'ESCRIBE EN LOS COMENTARIOS'}
        </div>
        <div style={{ color: '#1E140E', fontSize: fsCta, fontWeight: 900, fontFamily: FONT_SERIF, marginTop: 14, letterSpacing: 4, display: 'inline-block', padding: '4px 18px' }}>
          <CinemaAnnotate type="box" color="#6E1D1A" strokeWidth={5} startFrame={10} durFrames={20}>
            {ctaWord}
          </CinemaAnnotate>
        </div>
      </div>
      {props.logoSrc && (
        <Img src={resolveCinemaSrc(props.logoSrc)} style={{ width: 108, height: 108, objectFit: 'contain', borderRadius: 999, marginTop: 26, border: `3px solid ${props.doradoHex}` }} />
      )}
      <div style={{ marginTop: 14, color: props.doradoHex, fontSize: 24, fontWeight: 800, letterSpacing: 2, fontFamily: FONT_SERIF, textShadow: '0 4px 12px rgba(0,0,0,0.9)' }}>
        {props.marcaNombre}
      </div>
    </div>
  );
};

const CintaSuperiorBlock: React.FC<{ cinta: string; doradoHex: string }> = ({
  cinta,
  doradoHex,
}) => {
  const fs = useFitTextSafe({
    text: cinta,
    withinWidth: 780,
    fontFamily: FONT_SERIF,
    fontWeight: '800',
    maxFontSize: 21,
    minFontSize: 15,
    letterSpacing: '0.16em',
  });
  return (
    <div style={{ position: 'absolute', top: 158, left: 68, right: 68, display: 'flex', justifyContent: 'center', pointerEvents: 'none', zIndex: 48 }}>
      <div style={{ backgroundColor: 'rgba(235, 222, 195, 0.92)', border: `2px solid ${doradoHex}`, padding: '8px 30px', borderRadius: 6, color: '#2A1D13', fontSize: fs, fontWeight: 800, letterSpacing: '0.16em', fontFamily: FONT_SERIF }}>
        {cinta}
      </div>
    </div>
  );
};

const EscenaOleoRenderer: React.FC<{
  escena: EscenaOleo;
  props: OleoYCineArchivoProps;
}> = ({ escena, props }) => {
  const frame = useCurrentFrame();
  const dir = escena.paneoDir || 'zoom';

  return (
    <AbsoluteFill style={{ backgroundColor: '#140C08', overflow: 'hidden' }}>
      {escena.imagenSrc ? (
        <CinemaPhotoStage src={escena.imagenSrc} width="100%" height="100%" fit="cover" direccion={dir} borderRadius={0} sepia={props.variante === 'oleo_clasico' ? 0.16 : 0.04} />
      ) : (
        <FondoPinturaRespaldo dorado={props.doradoHex} tunicaHex={props.tunicaHex} esAltar={escena.tipo === 'altar_icono'} />
      )}

      <AbsoluteFill style={{ background: 'linear-gradient(180deg, rgba(16,10,6,0.72) 0%, rgba(16,10,6,0.10) 32%, rgba(16,10,6,0.18) 64%, rgba(16,10,6,0.90) 100%)' }} />

      {escena.mostrarVelas && <VelasAltarOverlay frame={frame} />}
      {escena.tipo === 'portada_epica' && <PortadaEpicaBlock escena={escena} props={props} />}
      {escena.tipo === 'cierre_archivo' && <CierreArchivoBlock escena={escena} props={props} />}

      <CinemaAtmosphere doradoHex={props.doradoHex} opacidadGrano={0.24} mostrarHaces={Boolean(escena.mostrarRayos)} />
    </AbsoluteFill>
  );
};

export const OleoYCineArchivo: React.FC<OleoYCineArchivoProps> = (props) => {
  const { fps } = useVideoConfig();
  const { duracionesFrames, transFrames } = useMemo(
    () => calcularDuracionesTransicion(props.escenas.map((e) => e.duracionSeg), fps, 16),
    [props.escenas, fps],
  );

  return (
    <AbsoluteFill style={{ backgroundColor: '#140C08' }}>
      <TransitionSeries>
        {props.escenas.map((esc, idx) => (
          <React.Fragment key={esc.id}>
            <TransitionSeries.Sequence durationInFrames={duracionesFrames[idx]}>
              <EscenaOleoRenderer escena={esc} props={props} />
            </TransitionSeries.Sequence>
            {idx < props.escenas.length - 1 && transFrames > 0 && (
              <TransitionSeries.Transition
                presentation={idx % 2 === 0 ? fade() : slide({ direction: 'from-right' })}
                timing={
                  idx % 2 === 0
                    ? linearTiming({ durationInFrames: transFrames })
                    : springTiming({ config: { damping: 24, stiffness: 165 }, durationInFrames: transFrames })
                }
                motionBlur={idx % 2 === 0 ? undefined : CINEMA_SLIDE_BLUR}
              />
            )}
          </React.Fragment>
        ))}
      </TransitionSeries>

      {props.variante === 'oleo_clasico' && props.cintaSuperior && (
        <CintaSuperiorBlock cinta={props.cintaSuperior} doradoHex={props.doradoHex} />
      )}

      <CinemaLightLeakFlash duracionesFrames={duracionesFrames} transFrames={transFrames} colorHex={props.doradoHex} />
      <CinemaKaraokeSafe palabras={props.palabras} doradoHex={props.doradoHex} cremaHex={props.cremaHex} bottomPx={298} />
      <CinemaProgressRail colorHex={props.doradoHex} bottomPx={208} marcaPie={props.marcaNombre.toUpperCase()} cremaHex={props.cremaHex} />
      {props.audioVozSrc && <Audio src={resolveCinemaSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveCinemaSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.14} loop />}
    </AbsoluteFill>
  );
};
