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
  // Para isla_contador
  contadorObjetivo?: number;
  etiquetaContador?: string;
  etiquetaLugar?: string;
  // Para cita_impacto
  citaGigante?: string;
  // Para excavacion_hallazgo
  imagenHallazgoSrc?: string;
  // Para cortejo_lateral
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
    {
      id: 'marcha',
      tipo: 'marcha_perspectiva',
      duracionSeg: 4.5,
      etiquetaPildora: '8 DE DICIEMBRE',
      esNoche: true,
    },
    {
      id: 'isla',
      tipo: 'isla_contador',
      duracionSeg: 5.0,
      contadorObjetivo: 5000,
      etiquetaContador: 'SOLDADOS',
      etiquetaLugar: 'EMPEL · 1585',
      esNoche: true,
    },
    {
      id: 'cita',
      tipo: 'cita_impacto',
      duracionSeg: 3.5,
      citaGigante: '«PREFIEREN LA MUERTE A LA DESHONRA»',
      esNoche: true,
    },
    {
      id: 'excav',
      tipo: 'excavacion_hallazgo',
      duracionSeg: 4.2,
      esNoche: true,
    },
    {
      id: 'hielo',
      tipo: 'hielo_o_contraste',
      duracionSeg: 4.0,
      esNoche: true,
    },
    {
      id: 'cortejo',
      tipo: 'cortejo_lateral',
      duracionSeg: 4.8,
      etiquetaPildora: 'CORTEJO HISTÓRICO',
      mostrarCabo: true,
      etiquetaCabo: 'Cabo de andas',
      etiquetaEstantes: 'Estantes',
      esNoche: true,
      ritmoPasoHz: 0.72,
    },
    {
      id: 'amanecer',
      tipo: 'amanecer_rayos',
      duracionSeg: 4.2,
      etiquetaPildora: 'MILAGRO DE EMPEL',
      subPildora: '8 DE DICIEMBRE',
    },
  ],
  palabras: [
    { texto: '¿Sabes', inicioSeg: 0.1, finSeg: 0.45 },
    { texto: 'por', inicioSeg: 0.45, finSeg: 0.68 },
    { texto: 'qué', inicioSeg: 0.68, finSeg: 0.92 },
    { texto: 'es', inicioSeg: 0.92, finSeg: 1.15 },
    { texto: 'festivo', inicioSeg: 1.15, finSeg: 1.65 },
    { texto: 'el', inicioSeg: 1.65, finSeg: 1.82 },
    { texto: 'ocho', inicioSeg: 1.82, finSeg: 2.15 },
    { texto: 'de', inicioSeg: 2.15, finSeg: 2.35 },
    { texto: 'diciembre?', inicioSeg: 2.35, finSeg: 3.25 },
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

export const calcularFramesDioramaEstrategico = (
  escenas: EscenaEstrategica[],
  fps = 30,
): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const FocoCenitalVolumetrico: React.FC<{ amanecer?: boolean }> = ({ amanecer = false }) => (
  <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
    <defs>
      <linearGradient id="hazCenital" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stopColor={amanecer ? '#FFE499' : '#CBE6FA'} stopOpacity={amanecer ? '0.42' : '0.28'} />
        <stop offset="100%" stopColor={amanecer ? '#FFBA47' : '#3C6A8C'} stopOpacity="0" />
      </linearGradient>
    </defs>
    <polygon points="455,0 625,0 980,1450 100,1450" fill="url(#hazCenital)" />
  </svg>
);

const SubtitulosSeleccionEstrategica: React.FC<{
  palabras: PalabraEstrategica[];
}> = ({ palabras }) => {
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
        top: 195,
        left: 72,
        right: 72,
        display: 'flex',
        flexWrap: 'wrap',
        justifyContent: 'center',
        alignItems: 'center',
        gap: '8px 14px',
        pointerEvents: 'none',
      }}
    >
      {linea.map((p, i) => {
        const isAct = ini + i === act;
        return (
          <span
            key={`${ini}-${i}`}
            style={{
              fontSize: 50,
              fontWeight: 900,
              fontFamily: 'system-ui, -apple-system, sans-serif',
              color: isAct ? '#FFFFFF' : '#DDE6F0AA',
              backgroundColor: isAct ? '#1C5ED6CC' : 'transparent',
              border: isAct ? '3px solid #A3C6FF' : '3px solid transparent',
              padding: isAct ? '4px 14px' : '4px 4px',
              borderRadius: 5,
              textShadow: '0 4px 14px rgba(0,0,0,0.85)',
            }}
          >
            {p.texto}
          </span>
        );
      })}
    </div>
  );
};

const EscenaEstrategicaRenderer: React.FC<{
  escena: EscenaEstrategica;
  props: DioramaEstrategicoProps;
}> = ({ escena, props }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const p = interpolate(frame, [0, Math.max(1, durationInFrames - 1)], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const ent = spring({ frame, fps, config: { damping: 14, stiffness: 120 } });
  const fade = interpolate(
    frame,
    [0, 6, Math.max(7, durationInFrames - 6), Math.max(8, durationInFrames)],
    [0, 1, 1, 0],
    { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' },
  );

  const esAmanecer = escena.tipo === 'amanecer_rayos';

  return (
    <AbsoluteFill
      style={{
        opacity: fade,
        background: esAmanecer
          ? 'linear-gradient(180deg, #523026 0%, #9E5E36 56%, #2C221C 100%)'
          : 'linear-gradient(180deg, #061221 0%, #0A1D33 58%, #040B14 100%)',
        overflow: 'hidden',
      }}
    >
      <FocoCenitalVolumetrico amanecer={esAmanecer} />

      {/* 1) MARCHA EN PERSPECTIVA */}
      {escena.tipo === 'marcha_perspectiva' && (
        <>
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <rect x="0" y="1090" width="1080" height="830" fill="#0B1E33" />
            {[160, 320, 480, 640, 800, 960].map((fx, i) => {
              const paso = Math.sin((frame / 30) * Math.PI * 2 * 1.1 + i * 0.4);
              const shift = (frame * 2.2 + fx) % 1160 - 60;
              return (
                <g key={i} transform={`translate(${shift} ${1010 + Math.abs(paso) * -8})`}>
                  <rect x="-18" y="0" width="36" height="82" rx="8" fill={props.colorAcento} stroke="#0B0E12" strokeWidth="3" />
                  <circle cx="0" cy="-24" r="18" fill="#E6C3A0" />
                  <path d="M-24,-34 L24,-34 L14,-48 L-14,-48 Z" fill="#3D4652" />
                  <line x1="-10" y1="82" x2={-10 + paso * 14} y2="145" stroke="#1E242B" strokeWidth="10" strokeLinecap="round" />
                  <line x1="10" y1="82" x2={10 - paso * 14} y2="145" stroke="#1E242B" strokeWidth="10" strokeLinecap="round" />
                  <line x1="22" y1="-85" x2="22" y2="95" stroke="#D8DCE2" strokeWidth="4" />
                </g>
              );
            })}
          </svg>
          {escena.etiquetaPildora && (
            <div style={{ position: 'absolute', top: 610, left: 0, right: 0, display: 'flex', justifyContent: 'center', transform: `scale(${0.86 + 0.14 * ent})` }}>
              <div style={{ backgroundColor: 'rgba(12,24,42,0.88)', border: '3px solid #A4B9CE', borderRadius: 999, padding: '16px 46px', color: '#FFFFFF', fontSize: 36, fontWeight: 900, letterSpacing: 3 }}>
                {escena.etiquetaPildora}
              </div>
            </div>
          )}
        </>
      )}

      {/* 2) ISLA / PLAZA CON CONTADOR ANIMADO */}
      {escena.tipo === 'isla_contador' && (() => {
        const obj = escena.contadorObjetivo ?? 5000;
        const val = Math.round(
          interpolate(frame, [6, Math.max(18, durationInFrames - 18)], [0, obj], {
            extrapolateLeft: 'clamp',
            extrapolateRight: 'clamp',
          }),
        );
        const formatted = val.toString().replace(/\B(?=(\d{3})+(?!\d))/g, '.');
        return (
          <>
            <div style={{ position: 'absolute', top: 440, left: 0, right: 0, textAlign: 'center' }}>
              <div style={{ color: '#FFFFFF', fontSize: 108, fontWeight: 900, fontFamily: 'system-ui, sans-serif', textShadow: '0 8px 24px rgba(0,0,0,0.8)' }}>
                {formatted}
              </div>
              {escena.etiquetaContador && (
                <div style={{ color: '#A5C1DC', fontSize: 28, fontWeight: 800, letterSpacing: 5, marginTop: -8 }}>
                  {escena.etiquetaContador}
                </div>
              )}
            </div>
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              {/* Isla isométrica */}
              <ellipse cx="540" cy="1080" rx="340" ry="190" fill="none" stroke="#8FB4D4" strokeWidth="4" strokeDasharray="12 10" opacity="0.65" />
              <ellipse cx="540" cy="1080" rx="280" ry="145" fill="#6E5A42" stroke="#2D2216" strokeWidth="8" />
              <ellipse cx="540" cy="1068" rx="255" ry="125" fill="#8C7354" />
              {/* Puntos / figuras sobre la isla */}
              {Array.from({ length: Math.min(28, Math.max(4, Math.floor((val / Math.max(1, obj)) * 28))) }).map((_, i) => (
                <circle
                  key={i}
                  cx={380 + ((i * 89) % 320)}
                  cy={995 + ((i * 53) % 130)}
                  r="6"
                  fill="#EFE5D0"
                />
              ))}
            </svg>
            {escena.etiquetaLugar && (
              <div style={{ position: 'absolute', top: 1320, left: 0, right: 0, display: 'flex', justifyContent: 'center' }}>
                <div style={{ backgroundColor: 'rgba(12,24,42,0.88)', border: '3px solid #A4B9CE', borderRadius: 999, padding: '12px 42px', color: '#FFFFFF', fontSize: 28, fontWeight: 800, letterSpacing: 4 }}>
                  {escena.etiquetaLugar}
                </div>
              </div>
            )}
          </>
        );
      })()}

      {/* 3) CITA DE IMPACTO GIGANTE */}
      {escena.tipo === 'cita_impacto' && (
        <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: '0 84px', textAlign: 'center', transform: `scale(${0.9 + 0.1 * ent})` }}>
          <div style={{ color: '#FFFFFF', fontSize: 66, fontWeight: 900, lineHeight: 1.15, fontFamily: 'system-ui, sans-serif', textShadow: '0 10px 30px rgba(0,0,0,0.8)' }}>
            {escena.citaGigante || 'MEMORIA HISTÓRICA DE MURCIA'}
          </div>
        </div>
      )}

      {/* 4) EXCAVACIÓN / HALLAZGO DORADO */}
      {escena.tipo === 'excavacion_hallazgo' && (() => {
        const glowR = interpolate(frame, [10, 32], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
        return (
          <>
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              {/* Corte transversal de tierra */}
              <polygon points="0,1150 280,1150 380,1410 700,1410 800,1150 1080,1150 1080,1920 0,1920" fill="#4B3423" stroke="#1E140C" strokeWidth="6" />
              {/* Resplandor dorado del hallazgo */}
              <circle cx="670" cy="1180" r={230 * glowR} fill="#FFCC55" opacity={0.32 * glowR} />
              <g transform={`translate(670 1180) scale(${0.6 + 0.4 * glowR})`}>
                <path d="M-95,120 L-95,-85 Q0,-155 95,-85 L95,120 Z" fill="#D9A844" stroke="#2D1C0E" strokeWidth="8" />
                <rect x="-65" y="-55" width="130" height="145" fill="#1C3F6E" />
                <path d="M0,-35 L-38,75 L38,75 Z" fill="#F2EAD8" />
              </g>
            </svg>
            {escena.imagenHallazgoSrc && (
              <Img
                src={resolveSrc(escena.imagenHallazgoSrc)}
                style={{ position: 'absolute', top: 960, left: 530, width: 280, height: 280, objectFit: 'contain', opacity: glowR }}
              />
            )}
          </>
        );
      })()}

      {/* 5) HIELO / FRACTURA POLIGONAL */}
      {escena.tipo === 'hielo_o_contraste' && (
        <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
          {Array.from({ length: 18 }).map((_, i) => {
            const show = p * 1.15 > i / 18;
            if (!show) return null;
            const cx = (i % 6) * 185 + 75;
            const cy = 960 + Math.floor(i / 6) * 195;
            return (
              <polygon
                key={i}
                points={`${cx},${cy - 95} ${cx + 105},${cy} ${cx},${cy + 95} ${cx - 105},${cy}`}
                fill={i % 2 === 0 ? '#9EC9E2' : '#73A6C8'}
                stroke="#E8F5FC"
                strokeWidth="3"
                opacity="0.72"
              />
            );
          })}
        </svg>
      )}

      {/* 6) CORTEJO LATERAL MURCIANO (@smartcofrade mejorado con estantes y cabo de andas) */}
      {escena.tipo === 'cortejo_lateral' && (() => {
        const scrollX = -(frame * 1.8) % 540;
        const ritmo = escena.ritmoPasoHz ?? 0.72;
        const sway = Math.sin((frame / 30) * Math.PI * 2 * ritmo) * 6;
        return (
          <>
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              {/* Fachadas en scroll */}
              <g transform={`translate(${scrollX} 0)`}>
                {[0, 540, 1080].map((bx) => (
                  <g key={bx}>
                    <rect x={bx} y="560" width="540" height="720" fill="#B88E68" stroke="#241810" strokeWidth="5" />
                    <rect x={bx + 80} y="660" width="120" height="200" fill="#2A2018" />
                    <rect x={bx + 320} y="660" width="120" height="200" fill="#2A2018" />
                  </g>
                ))}
              </g>
              <rect x="0" y="1280" width="1080" height="640" fill="#2D2520" />
              {/* Trono / varas al hombro de 4 estantes murcianos */}
              <g transform={`translate(0 ${sway})`}>
                <rect x="115" y="1010" width="690" height="32" rx="8" fill="#6E3B1D" stroke="#1E1008" strokeWidth="4" />
                <rect x="190" y="925" width="540" height="85" rx="8" fill={props.acentoCofradiaHex} stroke="#1E1008" strokeWidth="4" />
              </g>
              {[180, 355, 530, 705].map((ex, i) => {
                const paso = Math.sin((frame / 30) * Math.PI * 2 * ritmo + i * 0.25);
                return (
                  <g key={i} transform={`translate(${ex} ${1055 + Math.abs(paso) * -6})`}>
                    {!props.tunicaLarga && <polygon points="-28,110 28,110 34,148 -34,148" fill="#F2ECE0" stroke="#18120E" strokeWidth="3" />}
                    <path d={props.tunicaLarga ? 'M-26,18 L26,18 L34,165 L-34,165 Z' : 'M-26,18 L26,18 L32,114 L-32,114 Z'} fill={props.tunicaHex} stroke="#18120E" strokeWidth="3.5" />
                    <path d="M0,-72 L-22,22 L22,22 Z" fill={props.tunicaHex} stroke="#18120E" strokeWidth="3.5" />
                    <line x1="-10" y1="148" x2={-10 + paso * 12} y2="215" stroke="#F2ECE0" strokeWidth="10" strokeLinecap="round" />
                    <line x1="10" y1="148" x2={10 - paso * 12} y2="215" stroke="#F2ECE0" strokeWidth="10" strokeLinecap="round" />
                  </g>
                );
              })}
              {/* Cabo de andas dirigiendo el trono */}
              {escena.mostrarCabo && (
                <g transform="translate(895 1060)">
                  <rect x="-26" y="18" width="52" height="145" rx="10" fill="#1E1815" />
                  <circle cx="0" cy="-22" r="24" fill="#E8C29C" />
                  <path d="M-28,-36 L28,-36 L20,-52 L-20,-52 Z" fill="#1E1815" />
                  <line x1="-24" y1="45" x2="-66" y2="-16" stroke="#1E1815" strokeWidth="12" strokeLinecap="round" />
                </g>
              )}
            </svg>
            {escena.etiquetaPildora && (
              <div style={{ position: 'absolute', top: 440, left: 0, right: 0, display: 'flex', justifyContent: 'center' }}>
                <div style={{ backgroundColor: 'rgba(16,22,30,0.88)', border: `3px solid ${props.acentoCofradiaHex}`, borderRadius: 999, padding: '12px 40px', color: '#FFFFFF', fontSize: 28, fontWeight: 900 }}>
                  {escena.etiquetaPildora}
                </div>
              </div>
            )}
          </>
        );
      })()}

      {/* 7) AMANECER CON RAYOS Y DOBLE PÍLDORA */}
      {escena.tipo === 'amanecer_rayos' && (
        <>
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <circle cx="540" cy="1080" r="190" fill="#FFE280" opacity="0.88" />
            <g transform="translate(540 1080) rotate(${frame * 0.2})" opacity={0.22}>
              {Array.from({ length: 16 }).map((_, i) => (
                <polygon key={i} points="0,0 -44,-950 44,-950" fill="#FFE280" transform={`rotate(${i * 22.5})`} />
              ))}
            </g>
            <rect x="0" y="1140" width="1080" height="780" fill="#32231B" opacity="0.88" />
          </svg>
          <div style={{ position: 'absolute', top: 530, left: 0, right: 0, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 18, transform: `scale(${0.86 + 0.14 * ent})` }}>
            {escena.etiquetaPildora && (
              <div style={{ backgroundColor: 'rgba(20,16,14,0.9)', border: '3px solid #E8C266', borderRadius: 999, padding: '16px 52px', color: '#FFFFFF', fontSize: 40, fontWeight: 900 }}>
                {escena.etiquetaPildora}
              </div>
            )}
            {escena.subPildora && (
              <div style={{ backgroundColor: 'rgba(20,16,14,0.88)', border: '2px solid #C8B48A', borderRadius: 999, padding: '10px 36px', color: '#E8C266', fontSize: 28, fontWeight: 800 }}>
                {escena.subPildora}
              </div>
            )}
          </div>
        </>
      )}

      {/* Línea temporal inferior */}
      <div style={{ position: 'absolute', bottom: 265, left: 100, right: 100, display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
        <div style={{ position: 'absolute', left: 14, right: 14, top: '50%', height: 3, backgroundColor: 'rgba(255,255,255,0.28)' }} />
        {props.timelineAnios.map((an) => {
          const act = an === props.anioActivo;
          return (
            <div key={an} style={{ position: 'relative', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 8 }}>
              <div style={{ width: act ? 20 : 12, height: act ? 20 : 12, borderRadius: 999, backgroundColor: act ? '#FFFFFF' : '#7A8C9E' }} />
              <span style={{ color: act ? '#FFFFFF' : '#7A8C9E', fontSize: act ? 24 : 20, fontWeight: act ? 900 : 700 }}>
                {an}
              </span>
            </div>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};

export const DioramaEstrategico: React.FC<DioramaEstrategicoProps> = (props) => {
  const { fps } = useVideoConfig();
  let cursor = 0;

  return (
    <AbsoluteFill style={{ backgroundColor: '#061221' }}>
      {props.escenas.map((esc) => {
        const from = cursor;
        const dur = Math.max(Math.round(fps * 1.5), Math.round(esc.duracionSeg * fps));
        cursor += dur;
        return (
          <Sequence key={esc.id} from={from} durationInFrames={dur}>
            <EscenaEstrategicaRenderer escena={esc} props={props} />
          </Sequence>
        );
      })}
      <SubtitulosSeleccionEstrategica palabras={props.palabras} />
      {props.audioVozSrc && <Audio src={resolveSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.16} loop />}
    </AbsoluteFill>
  );
};