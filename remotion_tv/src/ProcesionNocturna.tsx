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

export interface PalabraNocturna {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export type TipoEscenaNocturna =
  | 'hero_nocturno'
  | 'puerta_templo'
  | 'cortejo_cirios'
  | 'tambor_pulso'
  | 'detalle_espartenas'
  | 'detalle_escultura'
  | 'siluetas_epoca'
  | 'trono_hombro'
  | 'cita_documental'
  | 'cierre_sello';

export interface EscenaNocturna {
  id: string;
  tipo: TipoEscenaNocturna;
  duracionSeg: number;
  imagenFondoSrc?: string;
  imagenPasoSrc?: string;
  tituloInsignia?: string;
  subtituloInsignia?: string;
  anioGrande?: string;
  citaTexto?: string;
  citaRef?: string;
  mostrarCadenas?: boolean;
  ritmoPasoHz?: number;
  golpesTamborHz?: number;
}

export interface ProcesionNocturnaProps {
  marcaNombre: string;
  marcaSubtitulo: string;
  logoSrc?: string;
  tunicaHex: string;
  acentoHex: string;
  colorInsignia: string;
  doradoHex: string;
  escenas: EscenaNocturna[];
  palabras: PalabraNocturna[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
}

export const PROPS_DEMO_PROCESION_NOCTURNA: ProcesionNocturnaProps = {
  marcaNombre: 'LAS CORRELATIVAS',
  marcaSubtitulo: 'MURCIANAS',
  tunicaHex: '#1B191E',
  acentoHex: '#5C3478',
  colorInsignia: '#6E1D1A',
  doradoHex: '#E0B45A',
  escenas: [
    {
      id: 'hero',
      tipo: 'hero_nocturno',
      duracionSeg: 5.0,
      tituloInsignia: 'Cristo del Refugio',
    },
    {
      id: 'puerta',
      tipo: 'puerta_templo',
      duracionSeg: 5.0,
      tituloInsignia: 'Noche del Jueves Santo',
      subtituloInsignia: 'Iglesia de San Lorenzo · Murcia',
    },
    {
      id: 'cortejo',
      tipo: 'cortejo_cirios',
      duracionSeg: 4.0,
      ritmoPasoHz: 0.48,
    },
    {
      id: 'tambor',
      tipo: 'tambor_pulso',
      duracionSeg: 2.5,
      golpesTamborHz: 1.0,
    },
    {
      id: 'pies',
      tipo: 'detalle_espartenas',
      duracionSeg: 2.8,
      mostrarCadenas: true,
      ritmoPasoHz: 0.52,
    },
    {
      id: 'epoca',
      tipo: 'siluetas_epoca',
      duracionSeg: 4.5,
      anioGrande: '1942',
      tituloInsignia: 'SILENCIO ABSOLUTO',
    },
    {
      id: 'trono',
      tipo: 'trono_hombro',
      duracionSeg: 4.5,
      tituloInsignia: 'Estantes',
      ritmoPasoHz: 0.5,
    },
    {
      id: 'cita',
      tipo: 'cita_documental',
      duracionSeg: 4.0,
      citaTexto: '«Pero Jesús callaba»',
      citaRef: 'Mateo 26, 63',
    },
    {
      id: 'cierre',
      tipo: 'cierre_sello',
      duracionSeg: 5.0,
      tituloInsignia: 'LAS CORRELATIVAS MURCIANAS',
    },
  ],
  palabras: [
    { texto: 'En', inicioSeg: 0.2, finSeg: 0.42 },
    { texto: 'Murcia', inicioSeg: 0.42, finSeg: 0.9 },
    { texto: 'se', inicioSeg: 0.9, finSeg: 1.08 },
    { texto: 'apagan', inicioSeg: 1.08, finSeg: 1.55 },
    { texto: 'las', inicioSeg: 1.55, finSeg: 1.78 },
    { texto: 'luces', inicioSeg: 1.78, finSeg: 2.28 },
    { texto: 'en', inicioSeg: 2.28, finSeg: 2.45 },
    { texto: 'pleno', inicioSeg: 2.45, finSeg: 2.85 },
    { texto: 'silencio.', inicioSeg: 2.85, finSeg: 3.65 },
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

export const calcularFramesProcesionNocturna = (
  escenas: EscenaNocturna[],
  fps = 30,
): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const VelasLateralesSVG: React.FC<{ frame: number }> = ({ frame }) => {
  const velas = [
    { x: 96, y: 1520, h: 170, p: 0.0 },
    { x: 162, y: 1590, h: 130, p: 1.4 },
    { x: 918, y: 1590, h: 130, p: 2.7 },
    { x: 984, y: 1520, h: 170, p: 0.8 },
  ];
  return (
    <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
      {velas.map((v, i) => {
        const fl = 0.86 + 0.22 * Math.sin(frame * 0.42 + v.p * 3);
        const topY = v.y - v.h;
        return (
          <g key={i}>
            <rect x={v.x - 10} y={topY} width="20" height={v.h + 180} rx="4" fill="#EAE0C8" opacity="0.9" />
            <rect x={v.x - 10} y={topY} width="7" height={v.h + 180} rx="2" fill="#FFFDF6" opacity="0.45" />
            <circle cx={v.x} cy={topY - 18} r={54 * fl} fill="#FFB944" opacity="0.24" />
            <ellipse cx={v.x} cy={topY - 16} rx={11 * fl} ry={24 * fl} fill="#FFD36B" />
            <ellipse cx={v.x} cy={topY - 11} rx={5} ry={12} fill="#FFFFFF" />
          </g>
        );
      })}
    </svg>
  );
};

const NazarenoMurciaNocturnoSVG: React.FC<{
  x: number;
  y: number;
  scale: number;
  tunicaHex: string;
  acentoHex: string;
  frame: number;
  fase: number;
  ritmoHz: number;
  conCirio?: boolean;
}> = ({ x, y, scale, tunicaHex, acentoHex, frame, fase, ritmoHz, conCirio = true }) => {
  const t = (frame / 30) * Math.PI * 2 * ritmoHz + fase;
  const bob = Math.sin(t) * 5;
  const sway = Math.sin(t * 0.5) * 1.8;
  const fl = 0.88 + 0.2 * Math.sin(frame * 0.48 + fase * 4);
  return (
    <g transform={`translate(${x} ${y + bob}) rotate(${sway}) scale(${scale})`}>
      {/* Enaguas blancas plisadas + medias + esparteñas */}
      <polygon points="-38,105 38,105 44,145 -44,145" fill="#ECE6D9" stroke="#0E0B0A" strokeWidth="3" />
      <rect x="-24" y="142" width="14" height="52" rx="4" fill="#ECE6D9" />
      <rect x="10" y="142" width="14" height="52" rx="4" fill="#ECE6D9" />
      <ellipse cx="-17" cy="196" rx="13" ry="6" fill="#B59668" />
      <ellipse cx="17" cy="196" rx="13" ry="6" fill="#B59668" />
      {/* Túnica corta */}
      <path d="M-36,22 Q-46,60 -48,112 L48,112 Q46,60 36,22 Z" fill={tunicaHex} stroke="#0E0B0A" strokeWidth="3.5" />
      <rect x="-43" y="74" width="86" height="10" rx="4" fill={acentoHex} />
      {/* Capuz cónico murciano */}
      <path d="M0,-120 L-27,26 L27,26 Z" fill={tunicaHex} stroke="#0E0B0A" strokeWidth="3.5" />
      <ellipse cx="-8" cy="-14" rx="3.8" ry="2.4" fill="#0B0908" />
      <ellipse cx="8" cy="-14" rx="3.8" ry="2.4" fill="#0B0908" />
      {conCirio && (
        <g transform="translate(46 -18)">
          <line x1="0" y1="20" x2="0" y2="150" stroke="#F0E6CE" strokeWidth="8" strokeLinecap="round" />
          <circle cx="0" cy="4" r={28 * fl} fill="#FFBD47" opacity="0.28" />
          <ellipse cx="0" cy="6" rx={5.5 * fl} ry={13 * fl} fill="#FFE280" />
        </g>
      )}
    </g>
  );
};

const PlacaInsignia: React.FC<{
  texto?: string;
  subtexto?: string;
  bg: string;
  dorado: string;
  top?: number;
}> = ({ texto, subtexto, bg, dorado, top = 1230 }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (!texto) return null;
  const pop = spring({ frame, fps, config: { damping: 14, stiffness: 130 } });
  return (
    <div
      style={{
        position: 'absolute',
        top,
        left: 90,
        right: 90,
        display: 'flex',
        justifyContent: 'center',
        transform: `scale(${0.86 + 0.14 * pop})`,
        opacity: pop,
      }}
    >
      <div
        style={{
          backgroundColor: bg,
          border: `4px solid ${dorado}`,
          borderRadius: 18,
          padding: '18px 46px',
          textAlign: 'center',
          boxShadow: '0 18px 36px rgba(0,0,0,0.6)',
        }}
      >
        <div style={{ color: '#F6EEDF', fontSize: 44, fontWeight: 900, fontFamily: 'Georgia, serif' }}>
          {texto}
        </div>
        {subtexto && (
          <div style={{ color: dorado, fontSize: 28, fontWeight: 700, marginTop: 6, fontFamily: 'system-ui, sans-serif' }}>
            {subtexto}
          </div>
        )}
      </div>
    </div>
  );
};

const SubtitulosSeleccionNocturna: React.FC<{
  palabras: PalabraNocturna[];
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
        top: 230,
        left: 88,
        right: 88,
        display: 'flex',
        flexWrap: 'wrap',
        justifyContent: 'center',
        alignItems: 'center',
        gap: '10px 16px',
        pointerEvents: 'none',
      }}
    >
      {linea.map((p, i) => {
        const isAct = ini + i === act;
        return (
          <span
            key={`${ini}-${i}`}
            style={{
              position: 'relative',
              fontSize: 54,
              fontWeight: 900,
              fontFamily: 'system-ui, -apple-system, sans-serif',
              color: isAct ? '#FFFFFF' : '#F4EFE688',
              backgroundColor: isAct ? '#1D5CD4CC' : 'transparent',
              border: isAct ? '3px solid #A8CAFF' : '3px solid transparent',
              padding: isAct ? '4px 16px' : '4px 4px',
              borderRadius: 4,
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

const FondoFotoNocturna: React.FC<{ src?: string; opacidad?: number; blurPx?: number }> = ({
  src,
  opacidad = 0.85,
  blurPx = 0,
}) => {
  const frame = useCurrentFrame();
  const zoom = 1.0 + Math.min(0.08, frame * 0.0008);
  return (
    <AbsoluteFill style={{ backgroundColor: '#0A0706', overflow: 'hidden' }}>
      {src ? (
        <Img
          src={resolveSrc(src)}
          style={{
            width: '100%',
            height: '100%',
            objectFit: 'cover',
            opacity: opacidad,
            filter: blurPx > 0 ? `blur(${blurPx}px)` : undefined,
            transform: `scale(${zoom})`,
          }}
        />
      ) : (
        <AbsoluteFill
          style={{
            background: 'radial-gradient(circle at 50% 38%, #2B201C 0%, #0C0908 78%)',
          }}
        />
      )}
      <AbsoluteFill
        style={{
          background:
            'linear-gradient(180deg, rgba(6,4,4,0.82) 0%, rgba(6,4,4,0.18) 38%, rgba(6,4,4,0.32) 72%, rgba(6,4,4,0.92) 100%)',
        }}
      />
    </AbsoluteFill>
  );
};

const EscenaNocturnaRenderer: React.FC<{
  escena: EscenaNocturna;
  props: ProcesionNocturnaProps;
}> = ({ escena, props }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const fade = interpolate(
    frame,
    [0, 8, Math.max(9, durationInFrames - 8), Math.max(10, durationInFrames)],
    [0, 1, 1, 0],
    { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' },
  );
  const ritmo = escena.ritmoPasoHz ?? 0.5;

  return (
    <AbsoluteFill style={{ opacity: fade }}>
      <FondoFotoNocturna
        src={escena.imagenFondoSrc}
        opacidad={escena.tipo === 'siluetas_epoca' ? 0.46 : 0.86}
        blurPx={escena.tipo === 'siluetas_epoca' ? 4 : 0}
      />

      {escena.tipo === 'hero_nocturno' && (
        <>
          <VelasLateralesSVG frame={frame} />
          <PlacaInsignia texto={escena.tituloInsignia} subtexto={escena.subtituloInsignia} bg={props.colorInsignia} dorado={props.doradoHex} />
        </>
      )}

      {escena.tipo === 'puerta_templo' && (() => {
        const open = interpolate(frame, [0, 40], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
        return (
          <>
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              <defs>
                <linearGradient id="luzPuerta" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#FFE79E" />
                  <stop offset="100%" stopColor="#C97F28" />
                </linearGradient>
              </defs>
              <g transform="translate(360 720)">
                <path
                  d={`M ${180 - open * 170},640 L ${180 - open * 170},190 Q 180,0 ${180 + open * 170},190 L ${180 + open * 170},640 Z`}
                  fill="url(#luzPuerta)"
                  opacity={open * 0.92}
                />
                {open > 0.25 && (
                  <>
                    <NazarenoMurciaNocturnoSVG x={115} y={405} scale={0.78} tunicaHex={props.tunicaHex} acentoHex={props.acentoHex} frame={frame} fase={0} ritmoHz={ritmo} />
                    <NazarenoMurciaNocturnoSVG x={245} y={405} scale={0.78} tunicaHex={props.tunicaHex} acentoHex={props.acentoHex} frame={frame} fase={1.1} ritmoHz={ritmo} />
                  </>
                )}
              </g>
            </svg>
            <PlacaInsignia texto={escena.tituloInsignia} subtexto={escena.subtituloInsignia} bg={props.colorInsignia} dorado={props.doradoHex} top={1180} />
          </>
        );
      })()}

      {escena.tipo === 'cortejo_cirios' && (
        <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
          {[0.58, 0.72, 0.88, 1.05].map((sc, i) => (
            <React.Fragment key={i}>
              <NazarenoMurciaNocturnoSVG x={280 - i * 48} y={960 + i * 110} scale={sc} tunicaHex={props.tunicaHex} acentoHex={props.acentoHex} frame={frame} fase={i * 0.9} ritmoHz={ritmo} />
              <NazarenoMurciaNocturnoSVG x={800 + i * 48} y={960 + i * 110} scale={sc} tunicaHex={props.tunicaHex} acentoHex={props.acentoHex} frame={frame} fase={i * 0.9 + 1.5} ritmoHz={ritmo} />
            </React.Fragment>
          ))}
        </svg>
      )}

      {escena.tipo === 'tambor_pulso' && (() => {
        const hz = escena.golpesTamborHz ?? 1.0;
        const hit = Math.pow(Math.abs(Math.sin((frame / 30) * Math.PI * hz)), 8);
        const sc = 1 + hit * 0.1;
        return (
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <circle cx="540" cy="1120" r={190 + hit * 210} fill="none" stroke={props.doradoHex} strokeWidth="6" opacity={(1 - hit) * 0.65} />
            <g transform={`translate(540 1120) scale(${sc})`}>
              <rect x="-170" y="-85" width="340" height="185" rx="18" fill={props.colorInsignia} stroke="#1B0E0C" strokeWidth="10" />
              <ellipse cx="0" cy="-85" rx="170" ry="38" fill="#EFE4CC" stroke={props.doradoHex} strokeWidth="8" />
              <polyline
                points="-150,-62 -100,90 -50,-56 0,90 50,-56 100,90 150,-62"
                fill="none"
                stroke="#F5EBD6"
                strokeWidth="7"
                strokeLinejoin="round"
              />
              <ellipse cx="0" cy="100" rx="170" ry="30" fill="none" stroke={props.doradoHex} strokeWidth="8" />
            </g>
          </svg>
        );
      })()}

      {escena.tipo === 'detalle_espartenas' && (() => {
        const step = Math.sin((frame / 30) * Math.PI * 2 * ritmo);
        return (
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <rect x="0" y="1020" width="1080" height="900" fill="#2A221E" />
            {Array.from({ length: 18 }).map((_, i) => (
              <ellipse key={i} cx={60 + (i % 6) * 190} cy={1180 + Math.floor(i / 6) * 140} rx="78" ry="42" fill="#4B4039" stroke="#181310" strokeWidth="4" />
            ))}
            <g transform={`translate(0 ${step * 18})`}>
              <rect x="260" y="680" width="94" height="470" rx="18" fill="#EFE8DA" stroke="#181310" strokeWidth="6" />
              <ellipse cx="320" cy="1160" rx="115" ry="44" fill="#C9A875" stroke="#181310" strokeWidth="6" />
              <line x1="255" y1="1095" x2="365" y2="1125" stroke="#5A3F20" strokeWidth="10" strokeLinecap="round" />
              <line x1="255" y1="1035" x2="365" y2="1065" stroke="#5A3F20" strokeWidth="10" strokeLinecap="round" />
            </g>
            <g transform={`translate(0 ${-step * 18})`}>
              <rect x="520" y="680" width="94" height="470" rx="18" fill="#EFE8DA" stroke="#181310" strokeWidth="6" />
              <ellipse cx="580" cy="1160" rx="115" ry="44" fill="#C9A875" stroke="#181310" strokeWidth="6" />
              <line x1="515" y1="1095" x2="625" y2="1125" stroke="#5A3F20" strokeWidth="10" strokeLinecap="round" />
              <line x1="515" y1="1035" x2="625" y2="1065" stroke="#5A3F20" strokeWidth="10" strokeLinecap="round" />
            </g>
            {escena.mostrarCadenas && (
              <path
                d={`M 240,1220 Q 430,${1340 + Math.abs(step) * 26} 620,1210`}
                fill="none"
                stroke="#9EA4AA"
                strokeWidth="18"
                strokeDasharray="24 14"
                strokeLinecap="round"
              />
            )}
          </svg>
        );
      })()}

      {escena.tipo === 'detalle_escultura' && (
        <PlacaInsignia texto={escena.tituloInsignia} subtexto={escena.subtituloInsignia} bg={props.colorInsignia} dorado={props.doradoHex} />
      )}

      {escena.tipo === 'siluetas_epoca' && (
        <>
          <div style={{ position: 'absolute', top: 480, left: 0, right: 0, display: 'flex', justifyContent: 'center' }}>
            <div
              style={{
                backgroundColor: props.colorInsignia,
                border: `5px solid ${props.doradoHex}`,
                borderRadius: 20,
                padding: '20px 72px',
                color: '#F8F1E3',
                fontSize: 108,
                fontWeight: 900,
                fontFamily: 'Georgia, serif',
                boxShadow: '0 20px 44px rgba(0,0,0,0.6)',
              }}
            >
              {escena.anioGrande || '1942'}
            </div>
          </div>
          <PlacaInsignia texto={escena.tituloInsignia} subtexto={escena.subtituloInsignia} bg={props.colorInsignia} dorado={props.doradoHex} top={760} />
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            {[170, 390, 690, 910].map((sx, i) => (
              <g key={i} transform={`translate(${sx} ${1380 - (i === 1 || i === 2 ? 25 : 0)})`}>
                <rect x="-78" y="0" width="156" height="420" rx="58" fill="#120E0D" />
                <circle cx="0" cy="-42" r="46" fill="#120E0D" />
                <rect x="-70" y="-66" width="140" height="14" rx="7" fill="#120E0D" />
                <rect x="-42" y="-104" width="84" height="42" rx="8" fill="#120E0D" />
              </g>
            ))}
          </svg>
        </>
      )}

      {escena.tipo === 'trono_hombro' && (() => {
        const swayY = Math.sin((frame / 30) * Math.PI * 2 * ritmo) * 9;
        return (
          <>
            <div
              style={{
                position: 'absolute',
                top: 430 + swayY,
                left: 190,
                right: 190,
                display: 'flex',
                justifyContent: 'center',
              }}
            >
              {escena.imagenPasoSrc && (
                <Img
                  src={resolveSrc(escena.imagenPasoSrc)}
                  style={{ width: 640, height: 640, objectFit: 'contain' }}
                />
              )}
            </div>
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              <g transform={`translate(0 ${swayY})`}>
                <rect x="110" y="1060" width="860" height="72" rx="14" fill="#5D331B" stroke={props.doradoHex} strokeWidth="6" />
                {[250, 440, 640, 830].map((cx) => (
                  <circle key={cx} cx={cx} cy="1096" r="18" fill="none" stroke={props.doradoHex} strokeWidth="5" />
                ))}
              </g>
              {[220, 420, 660, 860].map((ex, idx) => (
                <NazarenoMurciaNocturnoSVG
                  key={idx}
                  x={ex}
                  y={1280}
                  scale={0.95}
                  tunicaHex={props.tunicaHex}
                  acentoHex={props.acentoHex}
                  frame={frame}
                  fase={idx * 0.2}
                  ritmoHz={ritmo}
                  conCirio={false}
                />
              ))}
            </svg>
            <PlacaInsignia texto={escena.tituloInsignia} subtexto={escena.subtituloInsignia} bg={props.colorInsignia} dorado={props.doradoHex} top={1055} />
          </>
        );
      })()}

      {escena.tipo === 'cita_documental' && (
        <PlacaInsignia texto={escena.citaTexto} subtexto={escena.citaRef} bg={props.colorInsignia} dorado={props.doradoHex} top={1060} />
      )}

      {escena.tipo === 'cierre_sello' && (
        <>
          <VelasLateralesSVG frame={frame} />
          <div style={{ position: 'absolute', top: 960, left: 0, right: 0, display: 'flex', justifyContent: 'center' }}>
            <div
              style={{
                width: 380,
                height: 380,
                borderRadius: 999,
                backgroundColor: '#160E0C',
                border: `7px solid ${props.doradoHex}`,
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
                textAlign: 'center',
                padding: 26,
                boxShadow: '0 24px 50px rgba(0,0,0,0.68)',
              }}
            >
              {props.logoSrc ? (
                <Img
                  src={resolveSrc(props.logoSrc)}
                  style={{ width: 220, height: 220, objectFit: 'contain', borderRadius: 999 }}
                />
              ) : (
                <>
                  <div style={{ color: props.doradoHex, fontSize: 34, fontWeight: 900, fontFamily: 'Georgia, serif' }}>
                    {props.marcaNombre}
                  </div>
                  <div style={{ color: '#F5EBD6', fontSize: 24, fontWeight: 700, marginTop: 10, letterSpacing: 3 }}>
                    {props.marcaSubtitulo}
                  </div>
                </>
              )}
            </div>
          </div>
        </>
      )}
    </AbsoluteFill>
  );
};

export const ProcesionNocturna: React.FC<ProcesionNocturnaProps> = (props) => {
  const { fps } = useVideoConfig();
  let cursor = 0;

  return (
    <AbsoluteFill style={{ backgroundColor: '#0A0706' }}>
      {props.escenas.map((esc) => {
        const from = cursor;
        const dur = Math.max(Math.round(fps * 1.5), Math.round(esc.duracionSeg * fps));
        cursor += dur;
        return (
          <Sequence key={esc.id} from={from} durationInFrames={dur}>
            <EscenaNocturnaRenderer escena={esc} props={props} />
          </Sequence>
        );
      })}
      <SubtitulosSeleccionNocturna palabras={props.palabras} />
      {props.audioVozSrc && <Audio src={resolveSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.16} loop />}
    </AbsoluteFill>
  );
};