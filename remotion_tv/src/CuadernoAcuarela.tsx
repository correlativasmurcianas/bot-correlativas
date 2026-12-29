import React from 'react';
import {
  AbsoluteFill,
  Audio,
  Img,
  Sequence,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';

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
    {
      id: 'intro',
      tipo: 'vigneta_doble',
      duracionSeg: 4.5,
      etiquetaSup: 'Murcia, siglo XIX',
      etiquetaInf: 'Crónica de prensa',
      mostrarFlechaCurva: true,
    },
    {
      id: 'tiempo',
      tipo: 'escena_temporal',
      duracionSeg: 4.5,
      anioTinta: '1882',
      etiquetaSup: 'Puerta de San Nicolás',
      mostrarMapaRuta: true,
    },
    {
      id: 'campana',
      tipo: 'lista_calendario',
      duracionSeg: 4.5,
      mostrarCampana: true,
      itemsNumerados: ['1', '2', '3', '4', '5', '6', '7', '8', '9', '10', '11', '12'],
    },
    {
      id: 'comp',
      tipo: 'comparativa_boceto',
      duracionSeg: 4.0,
      etiquetaSup: 'crónica de 1882',
      etiquetaInf: 'tradición murciana',
    },
    {
      id: 'cierre',
      tipo: 'cierre_pregunta',
      duracionSeg: 3.5,
      preguntaCierre: '¿Cómo se recuerda esta costumbre en tu casa?',
    },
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

const resolveSrc = (src?: string): string => {
  if (!src) return '';
  const t = src.trim();
  if (t.startsWith('http://') || t.startsWith('https://') || t.startsWith('data:')) {
    return t;
  }
  return staticFile(t.replace(/^\/+/, ''));
};

export const calcularFramesCuadernoAcuarela = (
  escenas: EscenaAcuarela[],
  fps = 30,
): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const FlechaManuscritaSVG: React.FC<{
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  color: string;
  prog: number;
}> = ({ x1, y1, x2, y2, color, prog }) => {
  const cx = (x1 + x2) * 0.5 - 40;
  const cy = (y1 + y2) * 0.5 - 55;
  const d = `M ${x1},${y1} Q ${cx},${cy} ${x2},${y2}`;
  return (
    <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
      <path
        d={d}
        fill="none"
        stroke={color}
        strokeWidth="6"
        strokeLinecap="round"
        pathLength={100}
        strokeDasharray={100}
        strokeDashoffset={100 - prog * 100}
      />
      {prog > 0.85 && (
        <polyline
          points={`${x2 - 20},${y2 - 14} ${x2},${y2} ${x2 - 8},${y2 + 22}`}
          fill="none"
          stroke={color}
          strokeWidth="6"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      )}
    </svg>
  );
};

const BocetoTorreMurciaInkSVG: React.FC<{
  tinta: string;
  acento: string;
  revealPct: number;
}> = ({ tinta, acento, revealPct }) => (
  <svg width="520" height="440" viewBox="0 0 520 440" style={{ opacity: revealPct }}>
    {/* Acuarela suave detrás */}
    <ellipse cx="260" cy="240" rx="190" ry="130" fill="#E4C892" opacity="0.45" />
    <ellipse cx="190" cy="180" rx="110" ry="70" fill={acento} opacity="0.16" />
    {/* Tinta */}
    <rect x="175" y="130" width="170" height="250" fill="none" stroke={tinta} strokeWidth="5" />
    <rect x="200" y="70" width="120" height="60" fill="none" stroke={tinta} strokeWidth="5" />
    <polygon points="260,18 212,70 308,70" fill="none" stroke={tinta} strokeWidth="5" />
    <path d="M225,380 L225,285 Q260,250 295,285 L295,380" fill="none" stroke={tinta} strokeWidth="5" />
    <rect x="235" y="175" width="50" height="70" rx="24" fill="none" stroke={tinta} strokeWidth="4.5" />
    <circle cx="260" cy="100" r="14" fill="none" stroke={tinta} strokeWidth="4" />
    <line x1="60" y1="380" x2="460" y2="380" stroke={tinta} strokeWidth="5" strokeLinecap="round" />
  </svg>
);

const SubtitulosTintaPapel: React.FC<{
  palabras: PalabraAcuarela[];
  tinta: string;
  acento: string;
}> = ({ palabras, tinta, acento }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  if (!palabras.length) return null;

  const CHUNK = 5;
  let act = palabras.findIndex((p) => t >= p.inicioSeg && t <= p.finSeg);
  if (act === -1) {
    const prev = palabras.reduce((a, p, i) => (t >= p.inicioSeg ? i : a), -1);
    if (prev === -1 || t - palabras[prev].finSeg > 1.2) return null;
    act = prev;
  }
  const ini = Math.floor(act / CHUNK) * CHUNK;
  const linea = palabras.slice(ini, ini + CHUNK);

  return (
    <div
      style={{
        position: 'absolute',
        bottom: 245,
        left: 76,
        right: 76,
        display: 'flex',
        flexWrap: 'wrap',
        justifyContent: 'center',
        gap: '6px 14px',
        textAlign: 'center',
        pointerEvents: 'none',
      }}
    >
      {linea.map((p, i) => {
        const isAct = ini + i === act;
        return (
          <span
            key={`${ini}-${i}`}
            style={{
              fontSize: 44,
              lineHeight: 1.15,
              fontWeight: isAct ? 900 : 700,
              fontFamily: 'Georgia, serif',
              color: isAct ? acento : tinta,
              backgroundColor: isAct ? 'rgba(232,188,90,0.34)' : 'transparent',
              padding: '2px 8px',
              borderRadius: 6,
            }}
          >
            {p.texto}
          </span>
        );
      })}
    </div>
  );
};

const EscenaAcuarelaRenderer: React.FC<{
  escena: EscenaAcuarela;
  props: CuadernoAcuarelaProps;
}> = ({ escena, props }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const reveal1 = interpolate(frame, [0, 18], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  const reveal2 = interpolate(frame, [16, 36], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  const arrowP = interpolate(frame, [12, 30], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  const ent = spring({ frame, fps, config: { damping: 14, stiffness: 115 } });
  const fade = interpolate(
    frame,
    [0, 6, Math.max(7, durationInFrames - 6), Math.max(8, durationInFrames)],
    [0, 1, 1, 0],
    { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' },
  );

  return (
    <AbsoluteFill style={{ opacity: fade, backgroundColor: props.colorPapel, overflow: 'hidden' }}>
      {/* 1) VIÑETA DOBLE EN TINTA/ACUARELA */}
      {escena.tipo === 'vigneta_doble' && (
        <>
          <div
            style={{
              position: 'absolute',
              top: 210,
              left: 90,
              right: 90,
              display: 'flex',
              justifyContent: 'center',
              clipPath: `inset(0 ${Math.round((1 - reveal1) * 100)}% 0 0)`,
            }}
          >
            {escena.imagenSupSrc ? (
              <Img
                src={resolveSrc(escena.imagenSupSrc)}
                style={{ width: 640, height: 470, objectFit: 'contain', mixBlendMode: 'multiply' }}
              />
            ) : (
              <BocetoTorreMurciaInkSVG tinta={props.colorTinta} acento={props.tunicaHex} revealPct={reveal1} />
            )}
          </div>
          {escena.etiquetaSup && (
            <div
              style={{
                position: 'absolute',
                top: 660,
                left: 110,
                right: 110,
                textAlign: 'right',
                color: props.colorTinta,
                fontSize: 34,
                fontStyle: 'italic',
                fontFamily: 'Georgia, serif',
                opacity: reveal1,
              }}
            >
              {escena.etiquetaSup}
            </div>
          )}
          <div
            style={{
              position: 'absolute',
              top: 830,
              left: 90,
              right: 90,
              display: 'flex',
              justifyContent: 'center',
              clipPath: `inset(0 ${Math.round((1 - reveal2) * 100)}% 0 0)`,
            }}
          >
            {escena.imagenInfSrc ? (
              <Img
                src={resolveSrc(escena.imagenInfSrc)}
                style={{ width: 780, height: 490, objectFit: 'contain', mixBlendMode: 'multiply' }}
              />
            ) : (
              <svg width="760" height="420" viewBox="0 0 760 420">
                <ellipse cx="380" cy="240" rx="280" ry="110" fill={props.tunicaHex} opacity="0.14" />
                <rect x="90" y="90" width="580" height="260" rx="8" fill="none" stroke={props.colorTinta} strokeWidth="5" />
                <line x1="140" y1="160" x2="620" y2="160" stroke={props.colorTinta} strokeWidth="4" />
                <line x1="140" y1="220" x2="540" y2="220" stroke={props.colorTinta} strokeWidth="4" />
                <line x1="140" y1="280" x2="460" y2="280" stroke={props.colorTinta} strokeWidth="4" />
              </svg>
            )}
          </div>
          {escena.etiquetaInf && (
            <div
              style={{
                position: 'absolute',
                top: 1320,
                left: 110,
                right: 110,
                textAlign: 'center',
                color: props.colorAcento,
                fontSize: 34,
                fontStyle: 'italic',
                fontFamily: 'Georgia, serif',
                opacity: reveal2,
              }}
            >
              {escena.etiquetaInf}
            </div>
          )}
          {escena.mostrarFlechaCurva && (
            <FlechaManuscritaSVG x1={620} y1={540} x2={740} y2={640} color={props.colorTinta} prog={arrowP} />
          )}
        </>
      )}

      {/* 2) ESCENA TEMPORAL CON AÑO CALIGRAFIADO Y MAPA */}
      {escena.tipo === 'escena_temporal' && (
        <>
          {escena.anioTinta && (
            <div
              style={{
                position: 'absolute',
                top: 230,
                right: 100,
                color: props.colorTinta,
                fontSize: 78,
                fontWeight: 900,
                fontFamily: 'Georgia, serif',
                transform: `rotate(-3deg) scale(${0.86 + 0.14 * ent})`,
              }}
            >
              {escena.anioTinta}
            </div>
          )}
          <div style={{ position: 'absolute', top: 340, left: 80, right: 80, display: 'flex', justifyContent: 'center' }}>
            {escena.imagenSupSrc ? (
              <Img
                src={resolveSrc(escena.imagenSupSrc)}
                style={{ width: 840, height: 640, objectFit: 'contain', mixBlendMode: 'multiply' }}
              />
            ) : (
              <BocetoTorreMurciaInkSVG tinta={props.colorTinta} acento={props.tunicaHex} revealPct={reveal1} />
            )}
          </div>
          {escena.mostrarMapaRuta && (
            <svg width="1080" height="620" viewBox="0 0 1080 620" style={{ position: 'absolute', top: 930, left: 0, opacity: reveal2 }}>
              <path
                d="M300,260 L530,170 L740,210 L700,430 L520,520 L340,460 Z"
                fill="#E3CE9E"
                stroke={props.colorTinta}
                strokeWidth="5"
              />
              <circle cx="645" cy="405" r="14" fill={props.colorAcento} />
              <path
                d="M420,250 Q550,240 645,405"
                fill="none"
                stroke={props.colorTinta}
                strokeWidth="5"
                strokeDasharray="10 8"
              />
            </svg>
          )}
        </>
      )}

      {/* 3) CAMPANA TOCANDO + TARJETAS NUMERADAS */}
      {escena.tipo === 'lista_calendario' && (() => {
        const swing = Math.sin(frame * 0.45) * 14;
        const items = escena.itemsNumerados && escena.itemsNumerados.length ? escena.itemsNumerados : ['1', '2', '3', '4', '5', '6'];
        const visibles = Math.max(1, Math.min(items.length, Math.floor((frame / Math.max(1, durationInFrames - 18)) * items.length) + 1));
        return (
          <>
            {escena.mostrarCampana && (
              <svg width="460" height="460" viewBox="0 0 460 460" style={{ position: 'absolute', top: 210, left: 310 }}>
                <g transform={`translate(230 80) rotate(${swing})`}>
                  <path
                    d="M-95,210 Q-80,140 -68,70 Q-56,12 0,12 Q56,12 68,70 Q80,140 95,210 Z"
                    fill="#DFB653"
                    stroke={props.colorTinta}
                    strokeWidth="7"
                  />
                  <ellipse cx="0" cy="212" rx="95" ry="18" fill="#C49838" stroke={props.colorTinta} strokeWidth="6" />
                  <circle cx="0" cy="232" r="18" fill={props.colorTinta} />
                </g>
              </svg>
            )}
            <div
              style={{
                position: 'absolute',
                top: 760,
                left: 88,
                right: 88,
                display: 'flex',
                flexWrap: 'wrap',
                justifyContent: 'center',
                gap: 16,
              }}
            >
              {items.slice(0, visibles).map((it, idx) => (
                <div
                  key={idx}
                  style={{
                    width: 118,
                    height: 142,
                    backgroundColor: '#FAF3E3',
                    border: `4px solid ${props.colorTinta}`,
                    borderRadius: 8,
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    fontSize: 38,
                    fontWeight: 900,
                    color: idx === visibles - 1 ? props.colorAcento : props.colorTinta,
                    fontFamily: 'Georgia, serif',
                    boxShadow: '4px 6px 0 rgba(36,27,20,0.18)',
                  }}
                >
                  {it}
                </div>
              ))}
            </div>
          </>
        );
      })()}

      {/* 4) COMPARATIVA DOS BOCETOS */}
      {escena.tipo === 'comparativa_boceto' && (
        <div
          style={{
            position: 'absolute',
            top: 430,
            left: 56,
            right: 56,
            display: 'flex',
            justifyContent: 'space-between',
            gap: 24,
          }}
        >
          {[
            { img: escena.imagenSupSrc, txt: escena.etiquetaSup || 'Fuente A', rev: reveal1 },
            { img: escena.imagenInfSrc, txt: escena.etiquetaInf || 'Fuente B', rev: reveal2 },
          ].map((col, idx) => (
            <div key={idx} style={{ flex: 1, textAlign: 'center', opacity: col.rev }}>
              <div
                style={{
                  height: 490,
                  border: `4px solid ${props.colorTinta}`,
                  borderRadius: 10,
                  backgroundColor: '#FAF3E3',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                  padding: 16,
                }}
              >
                {col.img ? (
                  <Img src={resolveSrc(col.img)} style={{ width: '100%', height: '100%', objectFit: 'contain', mixBlendMode: 'multiply' }} />
                ) : (
                  <BocetoTorreMurciaInkSVG tinta={props.colorTinta} acento={props.tunicaHex} revealPct={col.rev} />
                )}
              </div>
              <div style={{ marginTop: 22, color: props.colorTinta, fontSize: 32, fontStyle: 'italic', fontFamily: 'Georgia, serif' }}>
                {col.txt}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* 5) CIERRE BOCADILLO PREGUNTA */}
      {escena.tipo === 'cierre_pregunta' && (
        <div style={{ position: 'absolute', top: 480, left: 100, right: 100, textAlign: 'center', transform: `scale(${0.86 + 0.14 * ent})` }}>
          <svg width="320" height="270" viewBox="0 0 320 270" style={{ margin: '0 auto' }}>
            <ellipse cx="160" cy="115" rx="132" ry="92" fill="#FAF3E3" stroke={props.colorTinta} strokeWidth="7" strokeDasharray="16 8" />
            <text x="160" y="148" textAnchor="middle" fill={props.colorTinta} fontSize="112" fontWeight="900" fontFamily="Georgia, serif">
              ?
            </text>
          </svg>
          {escena.preguntaCierre && (
            <div style={{ marginTop: 34, color: props.colorTinta, fontSize: 44, fontWeight: 800, fontFamily: 'Georgia, serif', lineHeight: 1.25 }}>
              {escena.preguntaCierre}
            </div>
          )}
        </div>
      )}
    </AbsoluteFill>
  );
};

export const CuadernoAcuarela: React.FC<CuadernoAcuarelaProps> = (props) => {
  const { fps } = useVideoConfig();
  let cursor = 0;

  return (
    <AbsoluteFill style={{ backgroundColor: props.colorPapel }}>
      {props.escenas.map((esc) => {
        const from = cursor;
        const dur = Math.max(Math.round(fps * 1.5), Math.round(esc.duracionSeg * fps));
        cursor += dur;
        return (
          <Sequence key={esc.id} from={from} durationInFrames={dur}>
            <EscenaAcuarelaRenderer escena={esc} props={props} />
          </Sequence>
        );
      })}
      <SubtitulosTintaPapel palabras={props.palabras} tinta={props.colorTinta} acento={props.colorAcento} />
      {props.audioVozSrc && <Audio src={resolveSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.14} loop />}
    </AbsoluteFill>
  );
};