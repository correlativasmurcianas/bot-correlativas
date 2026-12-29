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
  // Para figura_geometrica / duelo
  imagenSiluetaSrc?: string;
  tarjetas?: string[];
  etiquetaIzq?: string;
  etiquetaDer?: string;
  selloVeredicto?: 'MITO' | 'VERDAD' | '';
  // Para progresion_tachado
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
    {
      id: 'sellos',
      tipo: 'sellos_rotura',
      duracionSeg: 4.5,
      numSellos: 4,
      etiquetaContador: '4 de 7 documentos',
    },
    {
      id: 'cifra',
      tipo: 'pergamino_cifra',
      duracionSeg: 3.8,
      cifraGigante: '1763',
      etiquetaRef: 'Protocolo NOT,2418 · AGRM',
    },
    {
      id: 'figura',
      tipo: 'figura_geometrica',
      duracionSeg: 4.5,
      colorDisco: '#E8BC5A',
      tituloSuperior: 'EL ENIGMA HISTÓRICO',
      etiquetaRef: 'Archivo de Murcia',
    },
    {
      id: 'duelo',
      tipo: 'duelo_interpretaciones',
      duracionSeg: 4.5,
      tarjetas: ['Versión popular', 'Documento notarial'],
      selloVeredicto: 'MITO',
    },
    {
      id: 'tachado',
      tipo: 'progresion_tachado',
      duracionSeg: 4.0,
      concepto1: 'dato real',
      concepto2: 'leyenda sin prueba',
      tacharConcepto2: true,
    },
    {
      id: 'orbe',
      tipo: 'orbe_anillos',
      duracionSeg: 4.0,
      colorDisco: '#C83E2B',
      tituloSuperior: 'MEMORIA DE MURCIA',
    },
  ],
  palabras: [
    { texto: 'Este', inicioSeg: 0.1, finSeg: 0.45 },
    { texto: 'documento', inicioSeg: 0.45, finSeg: 1.05 },
    { texto: 'guarda', inicioSeg: 1.05, finSeg: 1.45 },
    { texto: 'mucho', inicioSeg: 1.45, finSeg: 1.8 },
    { texto: 'más', inicioSeg: 1.8, finSeg: 2.05 },
    { texto: 'de', inicioSeg: 2.05, finSeg: 2.2 },
    { texto: 'lo', inicioSeg: 2.2, finSeg: 2.35 },
    { texto: 'que', inicioSeg: 2.35, finSeg: 2.5 },
    { texto: 'parece.', inicioSeg: 2.5, finSeg: 3.3 },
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

export const calcularFramesSellosGeometricos = (
  escenas: EscenaGeometrica[],
  fps = 30,
): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const RejillaFondo: React.FC<{ frame: number; dorado: string }> = ({ frame, dorado }) => {
  const waveShift = Math.sin(frame / 20) * 16;
  return (
    <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
      {/* Rejilla editorial tenue */}
      {Array.from({ length: 10 }).map((_, i) => (
        <line key={`v-${i}`} x1={i * 120} y1="0" x2={i * 120} y2="1920" stroke={dorado} strokeWidth="1" strokeOpacity="0.08" />
      ))}
      {Array.from({ length: 16 }).map((_, i) => (
        <line key={`h-${i}`} x1="0" y1={i * 120} x2="1080" y2={i * 120} stroke={dorado} strokeWidth="1" strokeOpacity="0.08" />
      ))}
      {/* Ondas geométricas inferiores */}
      {[1290, 1345, 1400].map((wy, idx) => (
        <path
          key={idx}
          d={`M-40,${wy} Q${260 + waveShift},${wy - 28} ${540 + waveShift},${wy} T1120,${wy}`}
          fill="none"
          stroke={dorado}
          strokeWidth="2.5"
          strokeOpacity={0.28 - idx * 0.06}
        />
      ))}
    </svg>
  );
};

const SubtitulosEditorialTop: React.FC<{
  palabras: PalabraGeometrica[];
  crema: string;
  dorado: string;
}> = ({ palabras, crema, dorado }) => {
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
        top: 190,
        left: 72,
        right: 72,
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
              fontSize: 52,
              lineHeight: 1.12,
              fontWeight: isAct ? 900 : 700,
              fontFamily: 'Georgia, serif',
              color: isAct ? dorado : crema,
              borderBottom: isAct ? `4px solid ${dorado}` : '4px solid transparent',
              textShadow: '0 6px 18px rgba(0,0,0,0.82)',
            }}
          >
            {p.texto}
          </span>
        );
      })}
    </div>
  );
};

const EscenaGeometricaRenderer: React.FC<{
  escena: EscenaGeometrica;
  props: SellosGeometricosProps;
}> = ({ escena, props }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const ent = spring({ frame, fps, config: { damping: 14, stiffness: 120 } });
  const p = interpolate(frame, [0, Math.max(1, durationInFrames - 1)], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const fade = interpolate(
    frame,
    [0, 6, Math.max(7, durationInFrames - 6), Math.max(8, durationInFrames)],
    [0, 1, 1, 0],
    { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' },
  );
  const disco = escena.colorDisco || props.doradoHex;

  return (
    <AbsoluteFill
      style={{
        opacity: fade,
        background: 'radial-gradient(circle at 50% 48%, #281B14 0%, #100B08 88%)',
        overflow: 'hidden',
      }}
    >
      <RejillaFondo frame={frame} dorado={props.doradoHex} />

      {/* 1) SELLOS QUE SE PARTEN */}
      {escena.tipo === 'sellos_rotura' && (() => {
        const split = interpolate(frame, [10, 34], [0, 34], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
        return (
          <>
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              {/* Mitad izquierda */}
              <g transform={`translate(${-split} 0) rotate(${-split * 0.14} 540 880)`}>
                <path
                  d="M540,660 A220,220 0 0 0 540,1100 L526,1020 L552,940 L524,860 L548,770 Z"
                  fill={props.carmesiHex}
                  stroke={props.cremaHex}
                  strokeWidth="5"
                />
              </g>
              {/* Mitad derecha */}
              <g transform={`translate(${split} 0) rotate(${split * 0.14} 540 880)`}>
                <path
                  d="M540,660 A220,220 0 0 1 540,1100 L526,1020 L552,940 L524,860 L548,770 Z"
                  fill={props.carmesiHex}
                  stroke={props.cremaHex}
                  strokeWidth="5"
                />
              </g>
              {/* Grieta luminosa */}
              <polyline
                points="540,620 524,740 554,840 520,960 542,1135"
                fill="none"
                stroke="#FFF3C4"
                strokeWidth="7"
                opacity={split > 2 ? 0.92 : 0}
              />
            </svg>
            {escena.etiquetaContador && (
              <div style={{ position: 'absolute', top: 1230, left: 0, right: 0, display: 'flex', justifyContent: 'center' }}>
                <div
                  style={{
                    backgroundColor: props.cremaHex,
                    border: `4px solid ${props.doradoHex}`,
                    borderRadius: 12,
                    padding: '16px 48px',
                    color: '#20140E',
                    fontSize: 38,
                    fontWeight: 900,
                    fontFamily: 'Georgia, serif',
                  }}
                >
                  {escena.etiquetaContador}
                </div>
              </div>
            )}
          </>
        );
      })()}

      {/* 2) PERGAMINO + CIFRA GIGANTE */}
      {escena.tipo === 'pergamino_cifra' && (
        <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <div
            style={{
              position: 'relative',
              width: 790,
              minHeight: 740,
              backgroundColor: props.cremaHex,
              border: `6px solid ${props.doradoHex}`,
              borderRadius: 12,
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              padding: 48,
              boxShadow: '0 28px 60px rgba(0,0,0,0.65)',
              transform: `scale(${0.84 + 0.16 * ent})`,
            }}
          >
            <div style={{ color: props.carmesiHex, fontSize: 185, fontWeight: 900, fontFamily: 'Georgia, serif', lineHeight: 1 }}>
              {escena.cifraGigante || '1763'}
            </div>
            {escena.etiquetaRef && (
              <div
                style={{
                  marginTop: 28,
                  backgroundColor: '#231710',
                  color: props.cremaHex,
                  padding: '12px 30px',
                  borderRadius: 8,
                  fontSize: 28,
                  fontWeight: 700,
                  fontFamily: 'system-ui, sans-serif',
                }}
              >
                {escena.etiquetaRef}
              </div>
            )}
          </div>
        </div>
      )}

      {/* 3) FIGURA GEOMÉTRICA SOBRE DISCO SOLAR */}
      {escena.tipo === 'figura_geometrica' && (
        <>
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <circle cx="540" cy="870" r="285" fill={disco} opacity="0.92" />
            <circle cx="540" cy="870" r="350" fill="none" stroke={props.cremaHex} strokeWidth="2.5" strokeOpacity="0.25" />
            {!escena.imagenSiluetaSrc && (
              <g transform={`translate(540 940) scale(${0.92 + p * 0.08})`}>
                {/* Silueta nazareno/figura geométrica con borde blanco */}
                <path d="M0,-280 L-58,-55 L58,-55 Z" fill="#140E0B" stroke="#FFFFFF" strokeWidth="5" />
                <path d="M-76,-55 L76,-55 L112,210 L-112,210 Z" fill="#140E0B" stroke="#FFFFFF" strokeWidth="5" />
                <rect x="-86" y="75" width="172" height="18" rx="6" fill={props.doradoHex} />
                <line x1="125" y1="-210" x2="125" y2="230" stroke="#FFFFFF" strokeWidth="8" strokeLinecap="round" />
              </g>
            )}
          </svg>
          {escena.imagenSiluetaSrc && (
            <div style={{ position: 'absolute', top: 530, left: 0, right: 0, display: 'flex', justifyContent: 'center', transform: `scale(${0.92 + p * 0.08})` }}>
              <Img src={resolveSrc(escena.imagenSiluetaSrc)} style={{ width: 640, height: 640, objectFit: 'contain' }} />
            </div>
          )}
          {escena.tituloSuperior && (
            <div style={{ position: 'absolute', top: 1215, left: 64, right: 64, textAlign: 'center' }}>
              <div style={{ color: props.cremaHex, fontSize: 38, fontWeight: 900, letterSpacing: 3, fontFamily: 'system-ui, sans-serif' }}>
                {escena.tituloSuperior}
              </div>
              {escena.etiquetaRef && (
                <div style={{ color: props.doradoHex, fontSize: 26, marginTop: 8, fontFamily: 'Georgia, serif' }}>
                  {escena.etiquetaRef}
                </div>
              )}
            </div>
          )}
        </>
      )}

      {/* 4) DUELO DE INTERPRETACIONES + SELLO MITO / VERDAD */}
      {escena.tipo === 'duelo_interpretaciones' && (() => {
        const tarjetas = escena.tarjetas && escena.tarjetas.length ? escena.tarjetas : ['Versión popular', 'Documento real'];
        const stampPop = spring({ frame: Math.max(0, frame - 18), fps, config: { damping: 10, stiffness: 160 } });
        return (
          <>
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              <rect x="0" y="380" width="540" height="1040" fill="#EAE0CE" opacity="0.1" />
              <circle cx="540" cy="870" r="245" fill={props.doradoHex} opacity="0.85" />
              <line x1="540" y1="390" x2="540" y2="1420" stroke={props.carmesiHex} strokeWidth="6" strokeDasharray="16 12" />
            </svg>
            <div style={{ position: 'absolute', top: 530, left: 100, right: 100, display: 'flex', flexDirection: 'column', gap: 28, alignItems: 'center' }}>
              {tarjetas.slice(0, 3).map((tTxt, idx) => (
                <div
                  key={idx}
                  style={{
                    backgroundColor: props.cremaHex,
                    border: `4px solid #241812`,
                    borderRadius: 10,
                    padding: '18px 46px',
                    color: '#20140E',
                    fontSize: 44,
                    fontWeight: 900,
                    fontFamily: 'Georgia, serif',
                    transform: `rotate(${idx % 2 === 0 ? -2.2 : 1.8}deg) scale(${0.86 + 0.14 * ent})`,
                    boxShadow: '0 14px 30px rgba(0,0,0,0.48)',
                  }}
                >
                  {tTxt}
                </div>
              ))}
            </div>
            {escena.selloVeredicto && (
              <div
                style={{
                  position: 'absolute',
                  top: 1040,
                  left: 0,
                  right: 0,
                  display: 'flex',
                  justifyContent: 'center',
                  transform: `rotate(-8deg) scale(${1.4 - 0.4 * stampPop})`,
                  opacity: stampPop,
                }}
              >
                <div
                  style={{
                    border: `10px solid ${escena.selloVeredicto === 'MITO' ? '#D63228' : '#2D8A4E'}`,
                    color: escena.selloVeredicto === 'MITO' ? '#D63228' : '#2D8A4E',
                    backgroundColor: 'rgba(16,10,8,0.88)',
                    padding: '10px 54px',
                    fontSize: 82,
                    fontWeight: 900,
                    letterSpacing: 8,
                    fontFamily: 'system-ui, sans-serif',
                    borderRadius: 12,
                  }}
                >
                  {escena.selloVeredicto}
                </div>
              </div>
            )}
          </>
        );
      })()}

      {/* 5) PROGRESIÓN CON TACHADO X */}
      {escena.tipo === 'progresion_tachado' && (() => {
        const xProg = spring({ frame: Math.max(0, frame - 20), fps, config: { damping: 12, stiffness: 150 } });
        return (
          <div style={{ position: 'absolute', top: 610, left: 110, right: 110, display: 'flex', flexDirection: 'column', gap: 52, alignItems: 'center' }}>
            <div
              style={{
                width: '100%',
                backgroundColor: props.cremaHex,
                border: `4px solid ${props.doradoHex}`,
                borderRadius: 10,
                padding: '28px 40px',
                textAlign: 'center',
                color: '#20140E',
                fontSize: 64,
                fontWeight: 900,
                fontFamily: 'Georgia, serif',
              }}
            >
              {escena.concepto1 || 'conquista'}
            </div>
            <div
              style={{
                position: 'relative',
                width: '100%',
                backgroundColor: props.cremaHex,
                border: `4px solid ${props.doradoHex}`,
                borderRadius: 10,
                padding: '28px 40px',
                textAlign: 'center',
                color: '#20140E',
                fontSize: 64,
                fontWeight: 900,
                fontFamily: 'Georgia, serif',
              }}
            >
              {escena.concepto2 || 'mito'}
              {escena.tacharConcepto2 !== false && (
                <svg
                  width="540"
                  height="160"
                  viewBox="0 0 540 160"
                  style={{ position: 'absolute', inset: '0 auto auto 50%', transform: `translateX(-50%) scale(${0.4 + 0.6 * xProg})`, opacity: xProg }}
                >
                  <line x1="20" y1="20" x2="520" y2="140" stroke={props.carmesiHex} strokeWidth="22" strokeLinecap="round" />
                  <line x1="520" y1="20" x2="20" y2="140" stroke={props.carmesiHex} strokeWidth="22" strokeLinecap="round" />
                </svg>
              )}
            </div>
          </div>
        );
      })()}

      {/* 6) ORBE CON ANILLOS */}
      {escena.tipo === 'orbe_anillos' && (
        <>
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <circle cx="540" cy="870" r="375" fill="none" stroke={disco} strokeWidth="8" opacity="0.55" />
            <circle cx="540" cy="870" r="305" fill="#18120F" stroke={props.doradoHex} strokeWidth="5" />
            <ellipse cx="540" cy="870" rx="305" ry="110" fill="none" stroke={props.doradoHex} strokeWidth="3" opacity="0.5" />
            <ellipse cx="540" cy="870" rx="135" ry="305" fill="none" stroke={props.doradoHex} strokeWidth="3" opacity="0.5" />
            <circle cx="540" cy="870" r={120 + Math.sin(frame / 10) * 18} fill={disco} opacity="0.45" />
          </svg>
          {escena.tituloSuperior && (
            <div style={{ position: 'absolute', top: 1320, left: 64, right: 64, textAlign: 'center', color: props.cremaHex, fontSize: 40, fontWeight: 900, fontFamily: 'Georgia, serif' }}>
              {escena.tituloSuperior}
            </div>
          )}
        </>
      )}
    </AbsoluteFill>
  );
};

export const SellosGeometricos: React.FC<SellosGeometricosProps> = (props) => {
  const { fps } = useVideoConfig();
  let cursor = 0;

  return (
    <AbsoluteFill style={{ backgroundColor: '#100B08' }}>
      {props.escenas.map((esc) => {
        const from = cursor;
        const dur = Math.max(Math.round(fps * 1.5), Math.round(esc.duracionSeg * fps));
        cursor += dur;
        return (
          <Sequence key={esc.id} from={from} durationInFrames={dur}>
            <EscenaGeometricaRenderer escena={esc} props={props} />
          </Sequence>
        );
      })}
      <SubtitulosEditorialTop palabras={props.palabras} crema={props.cremaHex} dorado={props.doradoHex} />
      {props.audioVozSrc && <Audio src={resolveSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.16} loop />}
    </AbsoluteFill>
  );
};