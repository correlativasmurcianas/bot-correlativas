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

export interface PalabraAcuarela {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export type TipoEscenaAcuarela =
  | 'vigneta_doble'
  | 'escena_temporal'
  | 'lista_calendario'
  | 'comparativa_boceto'
  | 'cierre_pregunta';

export interface EscenaAcuarela {
  id: string;
  tipo: TipoEscenaAcuarela;
  duracionSeg: number;
  imagenSupSrc?: string;
  imagenInfSrc?: string;
  etiquetaSup?: string;
  etiquetaInf?: string;
  anioTinta?: string;
  mostrarFlechaCurva?: boolean;
  mostrarMapaRuta?: boolean;
  mostrarCampana?: boolean;
  itemsNumerados?: string[];
  preguntaCierre?: string;
}

export interface CuadernoAcuarelaProps {
  colorPapel: string;
  colorTinta: string;
  colorAcento: string;
  tunicaHex: string;
  escenas: EscenaAcuarela[];
  palabras: PalabraAcuarela[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
}

export const PROPS_DEMO_CUADERNO_ACUARELA: CuadernoAcuarelaProps = {
  colorPapel: '#F3ECD8',
  colorTinta: '#241B14',
  colorAcento: '#8B1E1E',
  tunicaHex: '#4B2668',
  escenas: [
    { id: 'intro', tipo: 'vigneta_doble', duracionSeg: 4.5, etiquetaSup: 'Murcia, siglo XIX', etiquetaInf: 'Crónica de prensa', mostrarFlechaCurva: true },
    { id: 'tiempo', tipo: 'escena_temporal', duracionSeg: 4.5, anioTinta: '1882', etiquetaSup: 'Puerta de San Nicolás', mostrarMapaRuta: true },
    { id: 'campana', tipo: 'lista_calendario', duracionSeg: 4.5, mostrarCampana: true, itemsNumerados: ['1', '2', '3', '4', '5', '6'] },
    { id: 'comp', tipo: 'comparativa_boceto', duracionSeg: 4.0, etiquetaSup: 'crónica de 1882', etiquetaInf: 'tradición murciana' },
    { id: 'cierre', tipo: 'cierre_pregunta', duracionSeg: 3.5, preguntaCierre: '¿Cómo se recuerda esta costumbre en tu casa?' },
  ],
  palabras: [
    { texto: '¿Sabes', inicioSeg: 0.1, finSeg: 0.5 },
    { texto: 'de', inicioSeg: 0.5, finSeg: 0.7 },
    { texto: 'dónde', inicioSeg: 0.7, finSeg: 1.0 },
    { texto: 'viene', inicioSeg: 1.0, finSeg: 1.35 },
    { texto: 'esta', inicioSeg: 1.35, finSeg: 1.7 },
    { texto: 'costumbre', inicioSeg: 1.7, finSeg: 2.35 },
    { texto: 'de', inicioSeg: 2.35, finSeg: 2.5 },
    { texto: 'Murcia?', inicioSeg: 2.5, finSeg: 3.3 },
  ],
};

export const calcularFramesCuadernoAcuarela = (escenas: EscenaAcuarela[], fps = 30): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const FlechaManuscritaSVG: React.FC<{
  x1: number; y1: number; x2: number; y2: number; color: string; prog: number;
}> = ({ x1, y1, x2, y2, color, prog }) => {
  const d = `M ${x1},${y1} Q ${(x1 + x2) * 0.5 - 40},${(y1 + y2) * 0.5 - 55} ${x2},${y2}`;
  return (
    <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
      <path d={d} fill="none" stroke={color} strokeWidth="6" strokeLinecap="round" pathLength={100} strokeDasharray={100} strokeDashoffset={100 - prog * 100} />
      {prog > 0.85 && <polyline points={`${x2 - 20},${y2 - 14} ${x2},${y2} ${x2 - 8},${y2 + 22}`} fill="none" stroke={color} strokeWidth="6" strokeLinecap="round" strokeLinejoin="round" />}
    </svg>
  );
};

const BocetoTorreMurciaInkSVG: React.FC<{ tinta: string; acento: string; revealPct: number }> = ({
  tinta,
  acento,
  revealPct,
}) => (
  <svg width="520" height="440" viewBox="0 0 520 440" style={{ opacity: revealPct }}>
    <ellipse cx="260" cy="240" rx="190" ry="130" fill="#E4C892" opacity="0.45" />
    <ellipse cx="190" cy="180" rx="110" ry="70" fill={acento} opacity="0.16" />
    <rect x="175" y="130" width="170" height="250" fill="none" stroke={tinta} strokeWidth="5" />
    <rect x="200" y="70" width="120" height="60" fill="none" stroke={tinta} strokeWidth="5" />
    <polygon points="260,18 212,70 308,70" fill="none" stroke={tinta} strokeWidth="5" />
    <path d="M225,380 L225,285 Q260,250 295,285 L295,380" fill="none" stroke={tinta} strokeWidth="5" />
    <rect x="235" y="175" width="50" height="70" rx="24" fill="none" stroke={tinta} strokeWidth="4.5" />
    <circle cx="260" cy="100" r="14" fill="none" stroke={tinta} strokeWidth="4" />
    <line x1="60" y1="380" x2="460" y2="380" stroke={tinta} strokeWidth="5" strokeLinecap="round" />
  </svg>
);

const VignetaDobleBlock: React.FC<{ escena: EscenaAcuarela; props: CuadernoAcuarelaProps }> = ({
  escena,
  props,
}) => {
  const frame = useCurrentFrame();
  const reveal1 = interpolate(frame, [0, 20], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: CINEMA_EASE });
  const reveal2 = interpolate(frame, [14, 34], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: CINEMA_EASE });
  const arrowP = interpolate(frame, [10, 30], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: CINEMA_EASE });
  const fsSup = useFitTextSafe({ text: escena.etiquetaSup || '', withinWidth: 760, fontFamily: FONT_ITALIC, fontWeight: '700', maxFontSize: 34, minFontSize: 20 });
  const fsInf = useFitTextSafe({ text: escena.etiquetaInf || '', withinWidth: 820, fontFamily: FONT_ITALIC, fontWeight: '700', maxFontSize: 34, minFontSize: 20 });

  return (
    <>
      <div style={{ position: 'absolute', top: 205, left: 90, right: 90, display: 'flex', justifyContent: 'center', clipPath: `inset(0 ${Math.round((1 - reveal1) * 100)}% 0 0)` }}>
        {escena.imagenSupSrc ? (
          <div style={{ width: 620, height: 440, borderRadius: 12, overflow: 'hidden', border: `3px solid ${props.colorTinta}` }}>
            <CinemaPhotoStage src={escena.imagenSupSrc} width="100%" height="100%" fit="contain" direccion="zoom" borderRadius={0} />
          </div>
        ) : (
          <BocetoTorreMurciaInkSVG tinta={props.colorTinta} acento={props.tunicaHex} revealPct={reveal1} />
        )}
      </div>
      {escena.etiquetaSup && (
        <div style={{ position: 'absolute', top: 655, left: 100, right: 100, textAlign: 'right', color: props.colorTinta, fontSize: fsSup, fontStyle: 'italic', fontFamily: FONT_ITALIC, opacity: reveal1 }}>
          <CinemaAnnotate type="underline" color={props.colorAcento} strokeWidth={3} startFrame={12} durFrames={18}>
            {escena.etiquetaSup}
          </CinemaAnnotate>
        </div>
      )}
      <div style={{ position: 'absolute', top: 775, left: 90, right: 90, display: 'flex', justifyContent: 'center', clipPath: `inset(0 ${Math.round((1 - reveal2) * 100)}% 0 0)` }}>
        {escena.imagenInfSrc ? (
          <div style={{ width: 760, height: 420, borderRadius: 12, overflow: 'hidden', border: `3px solid ${props.colorTinta}` }}>
            <CinemaPhotoStage src={escena.imagenInfSrc} width="100%" height="100%" fit="contain" direccion="der" borderRadius={0} />
          </div>
        ) : (
          <svg width="720" height="380" viewBox="0 0 760 420">
            <ellipse cx="380" cy="240" rx="280" ry="110" fill={props.tunicaHex} opacity="0.14" />
            <rect x="90" y="90" width="580" height="260" rx="8" fill="none" stroke={props.colorTinta} strokeWidth="5" />
            <line x1="140" y1="160" x2="620" y2="160" stroke={props.colorTinta} strokeWidth="4" />
            <line x1="140" y1="220" x2="540" y2="220" stroke={props.colorTinta} strokeWidth="4" />
            <line x1="140" y1="280" x2="460" y2="280" stroke={props.colorTinta} strokeWidth="4" />
          </svg>
        )}
      </div>
      {escena.etiquetaInf && (
        <div style={{ position: 'absolute', top: 1215, left: 90, right: 90, textAlign: 'center', color: props.colorAcento, fontSize: fsInf, fontStyle: 'italic', fontFamily: FONT_ITALIC, opacity: reveal2 }}>
          {escena.etiquetaInf}
        </div>
      )}
      {escena.mostrarFlechaCurva && <FlechaManuscritaSVG x1={620} y1={540} x2={740} y2={640} color={props.colorTinta} prog={arrowP} />}
    </>
  );
};

const ComparativaBocetoBlock: React.FC<{ escena: EscenaAcuarela; props: CuadernoAcuarelaProps }> = ({
  escena,
  props,
}) => {
  const frame = useCurrentFrame();
  const reveal1 = interpolate(frame, [0, 20], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: CINEMA_EASE });
  const reveal2 = interpolate(frame, [14, 34], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: CINEMA_EASE });
  const txtA = escena.etiquetaSup || 'Fuente A';
  const txtB = escena.etiquetaInf || 'Fuente B';
  const fsA = useFitTextSafe({ text: txtA, withinWidth: 420, fontFamily: FONT_ITALIC, fontWeight: '700', maxFontSize: 32, minFontSize: 18, maxLines: 2 });
  const fsB = useFitTextSafe({ text: txtB, withinWidth: 420, fontFamily: FONT_ITALIC, fontWeight: '700', maxFontSize: 32, minFontSize: 18, maxLines: 2 });

  return (
    <div style={{ position: 'absolute', top: 410, left: 60, right: 60, display: 'flex', gap: 24 }}>
      {[
        { img: escena.imagenSupSrc, txt: txtA, fs: fsA, rev: reveal1 },
        { img: escena.imagenInfSrc, txt: txtB, fs: fsB, rev: reveal2 },
      ].map((col, idx) => (
        <div key={idx} style={{ flex: 1, textAlign: 'center', opacity: col.rev }}>
          <div style={{ height: 470, border: `4px solid ${props.colorTinta}`, borderRadius: 10, backgroundColor: '#FAF3E3', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 14, overflow: 'hidden' }}>
            {col.img ? (
              <Img src={resolveCinemaSrc(col.img)} style={{ width: '100%', height: '100%', objectFit: 'contain', mixBlendMode: 'multiply' }} />
            ) : (
              <BocetoTorreMurciaInkSVG tinta={props.colorTinta} acento={props.tunicaHex} revealPct={col.rev} />
            )}
          </div>
          <div style={{ marginTop: 20, color: props.colorTinta, fontSize: col.fs, fontStyle: 'italic', fontFamily: FONT_ITALIC }}>{col.txt}</div>
        </div>
      ))}
    </div>
  );
};

const CierrePreguntaBlock: React.FC<{ escena: EscenaAcuarela; props: CuadernoAcuarelaProps }> = ({
  escena,
  props,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const ent = spring({ frame, fps, config: { damping: 15, stiffness: 118 } });
  const preg = escena.preguntaCierre || '';
  const fsPreg = useFitTextSafe({
    text: preg,
    withinWidth: 820,
    fontFamily: FONT_SERIF,
    fontWeight: '900',
    maxFontSize: 44,
    minFontSize: 26,
    maxLines: 3,
  });

  return (
    <div style={{ position: 'absolute', top: 450, left: 90, right: 90, textAlign: 'center', transform: `scale(${0.88 + 0.12 * ent})` }}>
      <CinemaAnnotate type="circle" color={props.colorAcento} strokeWidth={5} startFrame={8} durFrames={20}>
        <svg width="280" height="230" viewBox="0 0 320 270" style={{ margin: '0 auto' }}>
          <ellipse cx="160" cy="115" rx="132" ry="92" fill="#FAF3E3" stroke={props.colorTinta} strokeWidth="7" strokeDasharray="16 8" />
          <text x="160" y="148" textAnchor="middle" fill={props.colorTinta} fontSize="112" fontWeight="900" fontFamily={FONT_SERIF}>?</text>
        </svg>
      </CinemaAnnotate>
      {preg && (
        <div style={{ marginTop: 32, color: props.colorTinta, fontSize: fsPreg, fontWeight: 900, fontFamily: FONT_SERIF, lineHeight: 1.24 }}>
          {preg}
        </div>
      )}
    </div>
  );
};

const EscenaAcuarelaRenderer: React.FC<{ escena: EscenaAcuarela; props: CuadernoAcuarelaProps }> = ({
  escena,
  props,
}) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const reveal1 = interpolate(frame, [0, 20], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: CINEMA_EASE });
  const reveal2 = interpolate(frame, [14, 34], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: CINEMA_EASE });
  const ent = spring({ frame, fps, config: { damping: 15, stiffness: 118 } });

  return (
    <AbsoluteFill style={{ backgroundColor: props.colorPapel, overflow: 'hidden' }}>
      {escena.tipo === 'vigneta_doble' && <VignetaDobleBlock escena={escena} props={props} />}

      {escena.tipo === 'escena_temporal' && (
        <>
          {escena.anioTinta && (
            <div style={{ position: 'absolute', top: 215, right: 88, color: props.colorTinta, fontSize: 78, fontWeight: 900, fontFamily: FONT_SERIF, transform: `rotate(-3deg) scale(${0.88 + 0.12 * ent})` }}>
              <CinemaAnnotate type="circle" color={props.colorAcento} strokeWidth={5} startFrame={8} durFrames={20}>
                {escena.anioTinta}
              </CinemaAnnotate>
            </div>
          )}
          <div style={{ position: 'absolute', top: 330, left: 80, right: 80, display: 'flex', justifyContent: 'center' }}>
            {escena.imagenSupSrc ? (
              <Img src={resolveCinemaSrc(escena.imagenSupSrc)} style={{ width: 820, height: 590, objectFit: 'contain', mixBlendMode: 'multiply' }} />
            ) : (
              <BocetoTorreMurciaInkSVG tinta={props.colorTinta} acento={props.tunicaHex} revealPct={reveal1} />
            )}
          </div>
          {escena.mostrarMapaRuta && (
            <svg width="1080" height="580" viewBox="0 0 1080 620" style={{ position: 'absolute', top: 900, left: 0, opacity: reveal2 }}>
              <path d="M300,260 L530,170 L740,210 L700,430 L520,520 L340,460 Z" fill="#E3CE9E" stroke={props.colorTinta} strokeWidth="5" />
              <circle cx="645" cy="405" r="14" fill={props.colorAcento} />
              <path d="M420,250 Q550,240 645,405" fill="none" stroke={props.colorTinta} strokeWidth="5" strokeDasharray="10 8" />
            </svg>
          )}
        </>
      )}

      {escena.tipo === 'lista_calendario' && (() => {
        const swing = Math.sin(frame * 0.42) * 12;
        const items = escena.itemsNumerados && escena.itemsNumerados.length ? escena.itemsNumerados : ['1', '2', '3'];
        const visibles = Math.max(1, Math.min(items.length, Math.floor((frame / Math.max(1, durationInFrames - 18)) * items.length) + 1));
        return (
          <>
            {escena.mostrarCampana && (
              <svg width="440" height="440" viewBox="0 0 460 460" style={{ position: 'absolute', top: 205, left: 320 }}>
                <g transform={`translate(230 80) rotate(${swing})`}>
                  <path d="M-95,210 Q-80,140 -68,70 Q-56,12 0,12 Q56,12 68,70 Q80,140 95,210 Z" fill="#DFB653" stroke={props.colorTinta} strokeWidth="7" />
                  <ellipse cx="0" cy="212" rx="95" ry="18" fill="#C49838" stroke={props.colorTinta} strokeWidth="6" />
                  <circle cx="0" cy="232" r="18" fill={props.colorTinta} />
                </g>
              </svg>
            )}
            <div style={{ position: 'absolute', top: 730, left: 72, right: 72, display: 'flex', flexWrap: 'wrap', justifyContent: 'center', gap: 18 }}>
              {items.slice(0, visibles).map((it, idx) => (
                <div key={idx} style={{ minWidth: 160, padding: '24px 22px', backgroundColor: '#FAF3E3', border: `4px solid ${props.colorTinta}`, borderRadius: 10, textAlign: 'center', fontSize: 32, fontWeight: 900, color: idx === visibles - 1 ? props.colorAcento : props.colorTinta, fontFamily: FONT_SERIF, boxShadow: '4px 6px 0 rgba(36,27,20,0.18)' }}>
                  {it}
                </div>
              ))}
            </div>
          </>
        );
      })()}

      {escena.tipo === 'comparativa_boceto' && <ComparativaBocetoBlock escena={escena} props={props} />}
      {escena.tipo === 'cierre_pregunta' && <CierrePreguntaBlock escena={escena} props={props} />}

      <CinemaAtmosphere claro opacidadGrano={0.22} />
    </AbsoluteFill>
  );
};

export const CuadernoAcuarela: React.FC<CuadernoAcuarelaProps> = (props) => {
  const { fps } = useVideoConfig();
  const { duracionesFrames, transFrames } = useMemo(
    () => calcularDuracionesTransicion(props.escenas.map((e) => e.duracionSeg), fps, 12),
    [props.escenas, fps],
  );

  return (
    <AbsoluteFill style={{ backgroundColor: props.colorPapel }}>
      <TransitionSeries>
        {props.escenas.map((esc, idx) => (
          <React.Fragment key={esc.id}>
            <TransitionSeries.Sequence durationInFrames={duracionesFrames[idx]}>
              <EscenaAcuarelaRenderer escena={esc} props={props} />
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
      <CinemaLightLeakFlash duracionesFrames={duracionesFrames} transFrames={transFrames} colorHex="#E8BC5A" />
      <CinemaKaraokeSafe palabras={props.palabras} doradoHex="#E8BC5A" cremaHex={props.colorTinta} colorActiva={props.colorAcento} estilo="tinta_papel" bottomPx={292} />
      <CinemaProgressRail colorHex={props.colorAcento} bottomPx={208} marcaPie="@LASCORRELATIVASMURCIANAS" cremaHex={props.colorTinta} />
      {props.audioVozSrc && <Audio src={resolveCinemaSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveCinemaSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.13} loop />}
    </AbsoluteFill>
  );
};
