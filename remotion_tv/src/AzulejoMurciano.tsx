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
  FONT_SANS,
  FONT_SERIF,
  calcularDuracionesTransicion,
  resolveCinemaSrc,
  useFitTextSafe,
} from './CinemaKit';

export interface PalabraAzulejo {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export type TipoEscenaAzulejo =
  | 'tv_sonido'
  | 'calendario_hito'
  | 'sobre_encargo'
  | 'pareja_autores'
  | 'cifra_gigante'
  | 'objeto_tradicion'
  | 'cuatro_fichas'
  | 'trio_emblemas';

export interface EscenaAzulejo {
  id: string;
  tipo: TipoEscenaAzulejo;
  duracionSeg: number;
  etiquetaSuperior: string;
  textoTarjetaInferior: string;
  mesTexto?: string;
  cifraTexto?: string;
  subCifraTexto?: string;
  tituloSobre?: string;
  nombresLista?: string[];
  imagenCentralSrc?: string;
  notasMusicales?: boolean;
}

export interface AzulejoMurcianoProps {
  tituloSerie: string;
  subtituloSerie: string;
  colorAzulejoPrimario: string;
  colorAzulejoSecundario: string;
  colorOcre: string;
  colorTinta: string;
  escenas: EscenaAzulejo[];
  palabras: PalabraAzulejo[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
}

export const PROPS_DEMO_AZULEJO_MURCIANO: AzulejoMurcianoProps = {
  tituloSerie: 'TRADICIÓN MURCIANA',
  subtituloSerie: '1912 - 2026',
  colorAzulejoPrimario: '#1B4B72',
  colorAzulejoSecundario: '#276E50',
  colorOcre: '#D99B38',
  colorTinta: '#1E2A3A',
  escenas: [
    { id: 'tv', tipo: 'tv_sonido', duracionSeg: 4.5, etiquetaSuperior: 'TRADICIÓN MURCIANA', textoTarjetaInferior: 'ESTA HISTORIA LA CONOCES BIEN', notasMusicales: true },
    { id: 'cal', tipo: 'calendario_hito', duracionSeg: 4.0, etiquetaSuperior: 'MURCIA · HEMEROTECA', mesTexto: 'ABRIL', cifraTexto: '1912', textoTarjetaInferior: 'MURCIA, SEMANA SANTA DE 1912' },
    { id: 'sobre', tipo: 'sobre_encargo', duracionSeg: 3.8, etiquetaSuperior: 'ARCHIVO', tituloSobre: 'CRÓNICA ORIGINAL', textoTarjetaInferior: 'PUBLICADA EN LA PRENSA LOCAL' },
    { id: 'cifra', tipo: 'cifra_gigante', duracionSeg: 3.8, etiquetaSuperior: 'SIGLO DE HISTORIA', mesTexto: 'AÑOS', cifraTexto: '114', subCifraTexto: 'Y SIGUE EN LA MEMORIA', textoTarjetaInferior: 'MÁS DE UN SIGLO DESPUÉS SIGUE VIVA' },
    { id: 'trio', tipo: 'trio_emblemas', duracionSeg: 4.0, etiquetaSuperior: 'PATRIMONIO VIVO', nombresLista: ['TRONO', 'NAZARENO', 'CRÓNICA'], textoTarjetaInferior: 'HISTORIA REAL DE MURCIA' },
  ],
  palabras: [
    { texto: 'Esta', inicioSeg: 0.1, finSeg: 0.45 },
    { texto: 'historia', inicioSeg: 0.45, finSeg: 1.0 },
    { texto: 'de', inicioSeg: 1.0, finSeg: 1.2 },
    { texto: 'Murcia', inicioSeg: 1.2, finSeg: 1.8 },
    { texto: 'la', inicioSeg: 1.8, finSeg: 2.0 },
    { texto: 'conoces', inicioSeg: 2.0, finSeg: 2.6 },
    { texto: 'entera.', inicioSeg: 2.6, finSeg: 3.4 },
  ],
};

export const calcularFramesAzulejoMurciano = (escenas: EscenaAzulejo[], fps = 30): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const OrlaAzulejosSVG: React.FC<{ primario: string; secundario: string; ocre: string }> = ({
  primario,
  secundario,
  ocre,
}) => {
  const tileSz = 135;
  return (
    <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
      <defs>
        <pattern id="azulejoMurciaV3" width={tileSz} height={tileSz} patternUnits="userSpaceOnUse">
          <rect width={tileSz} height={tileSz} fill="#F3EDE0" stroke="#9B907E" strokeWidth="2.5" />
          <circle cx={tileSz / 2} cy={tileSz / 2} r="46" fill="none" stroke={primario} strokeWidth="6" />
          <polygon points={`${tileSz / 2},12 ${tileSz - 12},${tileSz / 2} ${tileSz / 2},${tileSz - 12} 12,${tileSz / 2}`} fill="none" stroke={secundario} strokeWidth="4.5" />
          <circle cx={tileSz / 2} cy={tileSz / 2} r="18" fill={ocre} stroke={primario} strokeWidth="3.5" />
          <circle cx="0" cy="0" r="18" fill={primario} />
          <circle cx={tileSz} cy="0" r="18" fill={primario} />
          <circle cx="0" cy={tileSz} r="18" fill={primario} />
          <circle cx={tileSz} cy={tileSz} r="18" fill={primario} />
        </pattern>
      </defs>
      <rect width={1080} height={1920} fill="url(#azulejoMurciaV3)" />
      <rect x="96" y="168" width="888" height="1450" rx="14" fill="#F6F1E7" stroke={primario} strokeWidth="8" />
      {Array.from({ length: 5 }).map((_, c) => <line key={`cv-${c}`} x1={96 + (c + 1) * 148} y1="168" x2={96 + (c + 1) * 148} y2="1618" stroke="#D5CBB8" strokeWidth="2" />)}
      {Array.from({ length: 9 }).map((_, r) => <line key={`ch-${r}`} x1="96" y1={168 + (r + 1) * 145} x2="984" y2={168 + (r + 1) * 145} stroke="#D5CBB8" strokeWidth="2" />)}
    </svg>
  );
};

const CortinaAzulejos3D: React.FC<{ frame: number; primario: string; ocre: string }> = ({
  frame,
  primario,
  ocre,
}) => {
  if (frame > 20) return null;
  const cols = 4;
  const rows = 5;
  const wTile = 888 / cols;
  const hTile = 840 / rows;
  return (
    <div style={{ position: 'absolute', top: 340, left: 96, width: 888, height: 840, perspective: 1200, pointerEvents: 'none' }}>
      {Array.from({ length: rows * cols }).map((_, idx) => {
        const c = idx % cols;
        const r = Math.floor(idx / cols);
        const delay = c * 1.1 + r * 0.9;
        const ang = interpolate(frame, [delay, delay + 8], [0, 90], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: CINEMA_EASE });
        if (ang >= 89) return null;
        return <div key={idx} style={{ position: 'absolute', left: c * wTile, top: r * hTile, width: wTile - 2, height: hTile - 2, backgroundColor: (c + r) % 2 === 0 ? '#E8DEC8' : primario, border: `2px solid ${ocre}`, transform: `rotateY(${ang}deg)`, backfaceVisibility: 'hidden' }} />;
      })}
    </div>
  );
};

const CartelaSuperiorBlock: React.FC<{ escena: EscenaAzulejo; props: AzulejoMurcianoProps }> = ({
  escena,
  props,
}) => {
  const fs = useFitTextSafe({ text: escena.etiquetaSuperior, withinWidth: 740, fontFamily: FONT_SERIF, fontWeight: '900', maxFontSize: 32, minFontSize: 18 });
  return (
    <div style={{ position: 'absolute', top: 202, left: 126, right: 126, display: 'flex', justifyContent: 'center' }}>
      <div style={{ backgroundColor: '#FAF5EA', border: `4px solid ${props.colorOcre}`, borderRadius: 12, padding: '14px 36px', textAlign: 'center', boxShadow: '0 8px 18px rgba(0,0,0,0.16)', maxWidth: 820 }}>
        <div style={{ color: props.colorTinta, fontSize: fs, fontWeight: 900, fontFamily: FONT_SERIF, letterSpacing: 1 }}>
          <CinemaAnnotate type="underline" color={props.colorOcre} strokeWidth={3} startFrame={6} durFrames={16}>
            {escena.etiquetaSuperior}
          </CinemaAnnotate>
        </div>
        {props.subtituloSerie && escena.tipo === 'tv_sonido' && <div style={{ color: '#6E5A44', fontSize: 21, fontWeight: 700, marginTop: 6, fontFamily: FONT_SANS }}>{props.subtituloSerie}</div>}
      </div>
    </div>
  );
};

const TarjetaInferiorBlock: React.FC<{ escena: EscenaAzulejo; props: AzulejoMurcianoProps }> = ({
  escena,
  props,
}) => {
  const fs = useFitTextSafe({ text: escena.textoTarjetaInferior, withinWidth: 740, fontFamily: FONT_SERIF, fontWeight: '900', maxFontSize: 32, minFontSize: 18, maxLines: 2 });
  return (
    <div style={{ position: 'absolute', bottom: 425, left: 128, right: 128, display: 'flex', justifyContent: 'center' }}>
      <div style={{ width: '100%', backgroundColor: '#FFFDF7', border: `4px solid ${props.colorAzulejoPrimario}`, borderRadius: 12, padding: '18px 26px', textAlign: 'center', color: props.colorTinta, fontSize: fs, fontWeight: 900, fontFamily: FONT_SERIF, boxShadow: '0 12px 24px rgba(0,0,0,0.16)' }}>
        {escena.textoTarjetaInferior}
      </div>
    </div>
  );
};

const CalendarioCifraBlock: React.FC<{ escena: EscenaAzulejo; props: AzulejoMurcianoProps }> = ({
  escena,
  props,
}) => {
  const frame = useCurrentFrame();
  const pulse = 1 + Math.sin(frame / 12) * 0.025;
  const mes = escena.mesTexto || 'ARCHIVO';
  const cifra = escena.cifraTexto || '1912';
  const fsMes = useFitTextSafe({ text: mes, withinWidth: 500, fontFamily: FONT_SERIF, fontWeight: '900', maxFontSize: 42, minFontSize: 22, letterSpacing: '4px' });
  const fsCifra = useFitTextSafe({ text: cifra, withinWidth: 500, fontFamily: FONT_SERIF, fontWeight: '900', maxFontSize: 130, minFontSize: 48 });

  return (
    <div style={{ width: 570, backgroundColor: '#FFFDF7', border: `7px solid ${props.colorTinta}`, borderRadius: 24, overflow: 'hidden', boxShadow: '0 22px 42px rgba(0,0,0,0.22)', textAlign: 'center', transform: `scale(${pulse})` }}>
      <div style={{ backgroundColor: '#A82622', color: '#FFFFFF', padding: '20px 18px', fontSize: fsMes, fontWeight: 900, fontFamily: FONT_SERIF, letterSpacing: 4 }}>{mes}</div>
      <div style={{ padding: '56px 22px' }}>
        <CinemaAnnotate type="circle" color={props.colorOcre} strokeWidth={5} startFrame={8} durFrames={20}>
          <div style={{ color: props.colorTinta, fontSize: fsCifra, fontWeight: 900, fontFamily: FONT_SERIF, lineHeight: 1, padding: '0 18px' }}>{cifra}</div>
        </CinemaAnnotate>
        {escena.subCifraTexto && <div style={{ marginTop: 22, backgroundColor: props.colorAzulejoPrimario, color: '#FFFFFF', display: 'inline-block', padding: '10px 26px', borderRadius: 10, fontSize: 22, fontWeight: 800, fontFamily: FONT_SANS }}>{escena.subCifraTexto}</div>}
      </div>
    </div>
  );
};

const EscenaAzulejoRenderer: React.FC<{ escena: EscenaAzulejo; props: AzulejoMurcianoProps }> = ({
  escena,
  props,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const ent = spring({ frame, fps, config: { damping: 15, stiffness: 122 } });

  return (
    <AbsoluteFill style={{ overflow: 'hidden' }}>
      <OrlaAzulejosSVG primario={props.colorAzulejoPrimario} secundario={props.colorAzulejoSecundario} ocre={props.colorOcre} />
      <CartelaSuperiorBlock escena={escena} props={props} />

      <div style={{ position: 'absolute', top: 355, left: 128, right: 128, height: 780, display: 'flex', alignItems: 'center', justifyContent: 'center', transform: `scale(${0.92 + 0.08 * ent})` }}>
        {escena.tipo === 'tv_sonido' && (
          <svg width="660" height="560" viewBox="0 0 680 580">
            <line x1="280" y1="115" x2="205" y2="28" stroke={props.colorTinta} strokeWidth="9" strokeLinecap="round" />
            <line x1="400" y1="115" x2="475" y2="28" stroke={props.colorTinta} strokeWidth="9" strokeLinecap="round" />
            <rect x="75" y="115" width="530" height="390" rx="28" fill="#8C522B" stroke={props.colorTinta} strokeWidth="8" />
            <rect x="115" y="152" width="365" height="316" rx="34" fill={props.colorAzulejoPrimario} stroke={props.colorTinta} strokeWidth="7" />
            <circle cx="540" cy="210" r="24" fill={props.colorOcre} stroke={props.colorTinta} strokeWidth="5" />
            <circle cx="540" cy="280" r="24" fill={props.colorOcre} stroke={props.colorTinta} strokeWidth="5" />
            {escena.notasMusicales && [185, 295, 400].map((nx, i) => (
              <g key={i} transform={`translate(${nx} ${350 + Math.sin(frame / 8 + i) * 16})`}>
                <circle cx="0" cy="0" r="18" fill={props.colorOcre} />
                <line x1="14" y1="0" x2="14" y2="-56" stroke={props.colorOcre} strokeWidth="8" />
              </g>
            ))}
          </svg>
        )}

        {(escena.tipo === 'calendario_hito' || escena.tipo === 'cifra_gigante') && <CalendarioCifraBlock escena={escena} props={props} />}

        {escena.tipo === 'sobre_encargo' && (
          <svg width="640" height="500" viewBox="0 0 640 520">
            <rect x="60" y="160" width="520" height="310" rx="14" fill="#FAF4E6" stroke={props.colorAzulejoPrimario} strokeWidth="7" />
            <polygon points="85,160 320,30 555,160" fill="#EAE0CA" stroke={props.colorAzulejoPrimario} strokeWidth="7" />
            <text x="320" y="255" textAnchor="middle" fill={props.colorOcre} fontSize="34" fontWeight="900" fontFamily={FONT_SERIF}>{escena.tituloSobre || 'DOCUMENTO'}</text>
            <circle cx="320" cy="355" r="24" fill="#B22424" />
          </svg>
        )}

        {escena.tipo === 'pareja_autores' && (() => {
          const nms = escena.nombresLista && escena.nombresLista.length >= 2 ? escena.nombresLista : ['FUENTE A', 'FUENTE B'];
          return (
            <div style={{ display: 'flex', justifyContent: 'space-around', width: '100%', gap: 26 }}>
              {[0, 1].map((idx) => (
                <div key={idx} style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 22 }}>
                  <div style={{ width: 280, height: 340, borderRadius: 18, border: `6px solid ${props.colorAzulejoPrimario}`, backgroundColor: '#FAF4E6', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                    <svg width="160" height="160" viewBox="0 0 160 160">
                      <circle cx="80" cy="58" r="34" fill={idx === 0 ? props.colorOcre : props.colorAzulejoSecundario} />
                      <path d="M26,144 Q80,96 134,144 Z" fill={props.colorAzulejoPrimario} />
                    </svg>
                  </div>
                  <div style={{ backgroundColor: '#FFFDF7', border: `4px solid ${props.colorAzulejoPrimario}`, borderRadius: 10, padding: '12px 22px', color: props.colorTinta, fontSize: 24, fontWeight: 900, fontFamily: FONT_SERIF }}>{nms[idx]}</div>
                </div>
              ))}
            </div>
          );
        })()}

        {escena.tipo === 'objeto_tradicion' && (
          escena.imagenCentralSrc ? (
            <div style={{ padding: 14, borderRadius: 18, backgroundColor: '#FFFDF7', border: `5px solid ${props.colorAzulejoPrimario}`, boxShadow: '0 20px 42px rgba(0,0,0,0.22)' }}>
              <CinemaPhotoStage src={escena.imagenCentralSrc} width={560} height={540} fit="contain" />
            </div>
          ) : (
            <svg width="520" height="440" viewBox="0 0 520 440">
              <ellipse cx="260" cy="340" rx="220" ry="56" fill="#E6ECF0" stroke={props.colorAzulejoPrimario} strokeWidth="6" />
              <rect x="115" y="185" width="290" height="145" rx="14" fill="#D49A48" stroke={props.colorTinta} strokeWidth="6" />
            </svg>
          )
        )}

        {escena.tipo === 'cuatro_fichas' && (() => {
          const nms = escena.nombresLista && escena.nombresLista.length ? escena.nombresLista : ['Archivo 1', 'Archivo 2', 'Archivo 3', 'Archivo 4'];
          return (
            <div style={{ width: '100%', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 24 }}>
              {nms.slice(0, 4).map((nom, idx) => (
                <div key={idx} style={{ backgroundColor: '#FFFDF7', border: `5px solid ${props.colorAzulejoPrimario}`, borderRadius: 14, padding: '32px 18px', textAlign: 'center', color: props.colorTinta, fontSize: 28, fontWeight: 900, fontFamily: FONT_SERIF, boxShadow: '0 10px 20px rgba(0,0,0,0.12)' }}>{nom}</div>
              ))}
            </div>
          );
        })()}

        {escena.tipo === 'trio_emblemas' && (() => {
          const nms = escena.nombresLista && escena.nombresLista.length ? escena.nombresLista : ['HISTORIA', 'ARTE', 'MURCIA'];
          return (
            <div style={{ display: 'flex', justifyContent: 'space-around', width: '100%', gap: 20 }}>
              {nms.slice(0, 3).map((nom, idx) => (
                <div key={idx} style={{ flex: 1, backgroundColor: '#FAF4E6', border: `5px solid ${props.colorOcre}`, borderRadius: 18, padding: '60px 12px', textAlign: 'center', transform: `translateY(${Math.sin(frame / 11 + idx) * 8}px)` }}>
                  <div style={{ color: props.colorAzulejoPrimario, fontSize: 24, fontWeight: 900, fontFamily: FONT_SERIF }}>{nom}</div>
                </div>
              ))}
            </div>
          );
        })()}
      </div>

      <TarjetaInferiorBlock escena={escena} props={props} />
      <CortinaAzulejos3D frame={frame} primario={props.colorAzulejoPrimario} ocre={props.colorOcre} />
      <CinemaAtmosphere claro opacidadGrano={0.20} />
    </AbsoluteFill>
  );
};

export const AzulejoMurciano: React.FC<AzulejoMurcianoProps> = (props) => {
  const { fps } = useVideoConfig();
  const { duracionesFrames, transFrames } = useMemo(
    () => calcularDuracionesTransicion(props.escenas.map((e) => e.duracionSeg), fps, 12),
    [props.escenas, fps],
  );

  return (
    <AbsoluteFill style={{ backgroundColor: '#F3EDE0' }}>
      <TransitionSeries>
        {props.escenas.map((esc, idx) => (
          <React.Fragment key={esc.id}>
            <TransitionSeries.Sequence durationInFrames={duracionesFrames[idx]}>
              <EscenaAzulejoRenderer escena={esc} props={props} />
            </TransitionSeries.Sequence>
            {idx < props.escenas.length - 1 && transFrames > 0 && (
              <TransitionSeries.Transition
                presentation={idx % 2 === 0 ? fade() : slide({ direction: 'from-left' })}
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

      <CinemaLightLeakFlash duracionesFrames={duracionesFrames} transFrames={transFrames} colorHex={props.colorOcre} />
      <CinemaKaraokeSafe palabras={props.palabras} doradoHex={props.colorOcre} cremaHex={props.colorTinta} colorActiva="#A82622" estilo="tinta_papel" bottomPx={292} />
      <CinemaProgressRail colorHex={props.colorAzulejoPrimario} bottomPx={208} marcaPie="@LASCORRELATIVASMURCIANAS" cremaHex={props.colorTinta} />
      {props.audioVozSrc && <Audio src={resolveCinemaSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveCinemaSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.14} loop />}
    </AbsoluteFill>
  );
};
