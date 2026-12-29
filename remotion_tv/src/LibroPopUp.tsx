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
  // Para pagina_cita
  tituloLibroPagina?: string;
  citaTexto?: string;
  citaRef?: string;
  // Para escena_popup / muralla_gigantes / misterio_play
  imagenFondoPopUpSrc?: string;
  imagenHeroSrc?: string;
  imagenSecundariaSrc?: string;
  numFiguras?: number;
  // Para cifra_popup
  cifraGigante?: string;
  numIconos?: number;
  // Para cierre_libro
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
    {
      id: 'cita',
      tipo: 'pagina_cita',
      duracionSeg: 4.2,
      tituloLibroPagina: 'PROTOCOLO NOTARIAL',
      citaTexto: '«Se asentó memoria cierta de la procesión y sus pasos»',
      citaRef: 'AGRM · Siglo XVIII',
    },
    {
      id: 'mult',
      tipo: 'multitud_popup',
      duracionSeg: 4.5,
      numFiguras: 8,
    },
    {
      id: 'mur',
      tipo: 'muralla_gigantes',
      duracionSeg: 4.5,
    },
    {
      id: 'cifra',
      tipo: 'cifra_popup',
      duracionSeg: 4.2,
      cifraGigante: '40',
      numIconos: 10,
    },
    {
      id: 'mist',
      tipo: 'misterio_play',
      duracionSeg: 3.8,
      esNoche: true,
    },
    {
      id: 'cierre',
      tipo: 'cierre_libro',
      duracionSeg: 3.5,
      tituloTapa: 'ARCHIVO DE MURCIA',
    },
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

const resolveSrc = (src?: string): string => {
  if (!src) return '';
  const t = src.trim();
  if (t.startsWith('http://') || t.startsWith('https://') || t.startsWith('data:')) {
    return t;
  }
  return staticFile(t.replace(/^\/+/, ''));
};

export const calcularFramesLibroPopUp = (
  escenas: EscenaPopUp[],
  fps = 30,
): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const MesaYVelasFondo: React.FC<{ frame: number }> = ({ frame }) => {
  const velas = [
    { x: 165, y: 235, w: 68, h: 250, p: 0.2 },
    { x: 268, y: 315, w: 54, h: 175, p: 1.6 },
    { x: 860, y: 215, w: 64, h: 210, p: 2.9 },
  ];
  return (
    <AbsoluteFill
      style={{
        background: 'radial-gradient(circle at 50% 62%, #3F2217 0%, #1F100A 68%, #100704 100%)',
      }}
    >
      <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
        {velas.map((v, i) => {
          const fl = 0.86 + 0.2 * Math.sin(frame * 0.42 + v.p * 3);
          return (
            <g key={i}>
              <circle cx={v.x + v.w / 2} cy={v.y - 24} r={115 * fl} fill="#FFBF52" opacity="0.22" />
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

const LibroAbiertoBase: React.FC<{ children?: React.ReactNode }> = ({ children }) => (
  <div
    style={{
      position: 'absolute',
      bottom: 345,
      left: 56,
      right: 56,
      height: 520,
      perspective: 1400,
    }}
  >
    {/* Cubierta inferior y hojas abiertas */}
    <div
      style={{
        position: 'relative',
        width: '100%',
        height: '100%',
        backgroundColor: '#5B2219',
        borderRadius: 16,
        padding: 18,
        boxShadow: '0 32px 64px rgba(0,0,0,0.72)',
        transform: 'rotateX(22deg)',
        transformOrigin: 'bottom center',
        display: 'flex',
        gap: 6,
      }}
    >
      <div
        style={{
          flex: 1,
          backgroundColor: '#F3E8CE',
          borderRadius: '10px 4px 4px 10px',
          boxShadow: 'inset -18px 0 28px rgba(72,42,18,0.22)',
          padding: 26,
          overflow: 'hidden',
        }}
      />
      <div
        style={{
          flex: 1,
          backgroundColor: '#EFE3C6',
          borderRadius: '4px 10px 10px 4px',
          boxShadow: 'inset 18px 0 28px rgba(72,42,18,0.22)',
          padding: 26,
          overflow: 'hidden',
        }}
      />
      {/* Cinta marcapáginas roja */}
      <div
        style={{
          position: 'absolute',
          left: '49.2%',
          bottom: -44,
          width: 18,
          height: 82,
          backgroundColor: '#A6231F',
          borderRadius: '0 0 4px 4px',
        }}
      />
      {children}
    </div>
  </div>
);

const FiguraCartonCofradeSVG: React.FC<{
  x: number;
  y: number;
  scale?: number;
  tunicaHex: string;
  acentoHex: string;
  tunicaLarga: boolean;
}> = ({ x, y, scale = 1, tunicaHex, acentoHex, tunicaLarga }) => (
  <g transform={`translate(${x} ${y}) scale(${scale})`}>
    {/* Borde blanco troquelado tipo cartón pop-up */}
    <path d="M0,-126 L-36,24 L-50,152 L50,152 L36,24 Z" fill="#FAF4E6" />
    {!tunicaLarga && <polygon points="-36,102 36,102 42,144 -42,144" fill="#F2ECE0" stroke="#281810" strokeWidth="3" />}
    <path
      d={tunicaLarga ? 'M-30,18 L30,18 L42,144 L-42,144 Z' : 'M-30,18 L30,18 L40,108 L-40,108 Z'}
      fill={tunicaHex}
      stroke="#281810"
      strokeWidth="3.5"
    />
    <rect x="-36" y="72" width="72" height="10" rx="4" fill={acentoHex} />
    <path d="M0,-116 L-25,22 L25,22 Z" fill={tunicaHex} stroke="#281810" strokeWidth="3.5" />
    <circle cx="-8" cy="-16" r="4" fill="#1E1410" />
    <circle cx="8" cy="-16" r="4" fill="#1E1410" />
  </g>
);

const SubtitulosPopUp: React.FC<{ palabras: PalabraPopUp[] }> = ({ palabras }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  if (!palabras.length) return null;

  const CHUNK = 4;
  let act = palabras.findIndex((p) => t >= p.inicioSeg && t <= p.finSeg);
  if (act === -1) {
    const prev = palabras.reduce((a, p, i) => (t >= p.inicioSeg ? i : a), -1);
    if (prev === -1 || t - palabras[prev].finSeg > 1.2) return null;
    act = prev;
  }
  const ini = Math.floor(act / CHUNK) * CHUNK;
  const bloque = palabras.slice(ini, ini + CHUNK);

  return (
    <div
      style={{
        position: 'absolute',
        bottom: 245,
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
      {bloque.map((p, i) => {
        const isAct = ini + i === act;
        return (
          <span
            key={`${ini}-${i}`}
            style={{
              fontSize: 56,
              fontWeight: 900,
              fontFamily: 'system-ui, -apple-system, sans-serif',
              color: isAct ? '#F5B841' : '#FFFFFF',
              WebkitTextStroke: '3px #1B0F08',
              textShadow: '0 7px 18px rgba(0,0,0,0.85)',
            }}
          >
            {p.texto}
          </span>
        );
      })}
    </div>
  );
};

const EscenaPopUpRenderer: React.FC<{
  escena: EscenaPopUp;
  props: LibroPopUpProps;
}> = ({ escena, props }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const popStage = spring({ frame, fps, config: { damping: 13, stiffness: 105 } });
  const popFront = spring({ frame: Math.max(0, frame - 8), fps, config: { damping: 12, stiffness: 115 } });
  const fade = interpolate(
    frame,
    [0, 6, Math.max(7, durationInFrames - 6), Math.max(8, durationInFrames)],
    [0, 1, 1, 0],
    { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' },
  );

  // 1) PÁGINA CON CITA ILUMINADA
  if (escena.tipo === 'pagina_cita') {
    const zoom = 1.0 + Math.min(0.08, frame * 0.0008);
    return (
      <AbsoluteFill style={{ opacity: fade }}>
        <MesaYVelasFondo frame={frame} />
        <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', transform: `scale(${zoom})` }}>
          <div
            style={{
              width: 860,
              minHeight: 740,
              backgroundColor: '#F3E7CC',
              border: '12px solid #5B2219',
              borderRadius: 18,
              padding: '64px 72px',
              boxShadow: '0 32px 68px rgba(0,0,0,0.72)',
              textAlign: 'center',
            }}
          >
            <div style={{ color: '#6E4C2D', fontSize: 28, fontWeight: 800, letterSpacing: 4, fontFamily: 'Georgia, serif' }}>
              {escena.tituloLibroPagina || 'ARCHIVO HISTÓRICO'}
            </div>
            <div
              style={{
                marginTop: 44,
                backgroundColor: '#F0C75E',
                borderRadius: 10,
                padding: '32px 36px',
                color: '#22150C',
                fontSize: 48,
                fontWeight: 900,
                lineHeight: 1.25,
                fontFamily: 'Georgia, serif',
                boxShadow: '0 10px 24px rgba(0,0,0,0.16)',
              }}
            >
              {escena.citaTexto || 'Documento histórico original de Murcia'}
            </div>
            {escena.citaRef && (
              <div style={{ marginTop: 32, color: '#4A3420', fontSize: 30, fontWeight: 700, fontFamily: 'Georgia, serif' }}>
                {escena.citaRef}
              </div>
            )}
          </div>
        </div>
      </AbsoluteFill>
    );
  }

  // 7) CIERRE DE LIBRO 3D
  if (escena.tipo === 'cierre_libro') {
    const closeAng = interpolate(frame, [0, 24], [-65, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
    return (
      <AbsoluteFill style={{ opacity: fade }}>
        <MesaYVelasFondo frame={frame} />
        <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', perspective: 1400 }}>
          <div
            style={{
              width: 680,
              height: 860,
              backgroundColor: '#691D19',
              border: '8px solid #D9B058',
              borderRadius: '14px 28px 28px 14px',
              boxShadow: '0 36px 72px rgba(0,0,0,0.8)',
              transform: `rotateY(${closeAng}deg)`,
              transformOrigin: 'left center',
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              padding: 48,
              textAlign: 'center',
            }}
          >
            <div style={{ color: '#E8C268', fontSize: 58, fontWeight: 900, fontFamily: 'Georgia, serif', letterSpacing: 3 }}>
              {escena.tituloTapa || props.tituloTapa}
            </div>
            <div style={{ marginTop: 42, width: 14, height: 140, backgroundColor: '#E8C268', borderRadius: 4, position: 'relative' }}>
              <div style={{ position: 'absolute', top: 38, left: -46, width: 106, height: 14, backgroundColor: '#E8C268', borderRadius: 4 }} />
            </div>
          </div>
        </div>
      </AbsoluteFill>
    );
  }

  // ESCENAS CON DIORAMA POP-UP LEVANTÁNDOSE DEL LOMO DEL LIBRO
  const tiltStage = (1 - popStage) * 86;
  const tiltFront = (1 - popFront) * 88;
  const nFigs = Math.min(8, Math.max(3, escena.numFiguras ?? 6));

  return (
    <AbsoluteFill style={{ opacity: fade }}>
      <MesaYVelasFondo frame={frame} />
      <LibroAbiertoBase />

      {/* Fondo pop-up de cartón levantándose en 3D */}
      <div
        style={{
          position: 'absolute',
          bottom: 580,
          left: 88,
          right: 88,
          height: 760,
          perspective: 1400,
        }}
      >
        <div
          style={{
            width: '100%',
            height: '100%',
            backgroundColor: escena.esNoche ? '#183354' : '#E5B460',
            border: '8px solid #FAF4E6',
            borderRadius: '380px 380px 18px 18px',
            overflow: 'hidden',
            boxShadow: '0 22px 46px rgba(0,0,0,0.58)',
            transformOrigin: 'bottom center',
            transform: `rotateX(${tiltStage}deg)`,
          }}
        >
          {escena.imagenFondoPopUpSrc ? (
            <Img src={resolveSrc(escena.imagenFondoPopUpSrc)} style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
          ) : (
            <svg width="904" height="760" viewBox="0 0 904 760">
              {!escena.esNoche ? (
                <>
                  <circle cx="560" cy="290" r="140" fill="#F8DC88" opacity="0.65" />
                  <path d="M0,480 Q240,360 480,450 Q700,370 904,470 L904,760 L0,760 Z" fill="#5D8A44" />
                  <path d="M0,560 Q320,470 640,560 Q800,520 904,570 L904,760 L0,760 Z" fill="#C97E3E" />
                </>
              ) : (
                Array.from({ length: 18 }).map((_, idx) => (
                  <circle key={idx} cx={80 + ((idx * 137) % 740)} cy={110 + ((idx * 89) % 340)} r={idx % 3 === 0 ? 7 : 4} fill="#FFE694" />
                ))
              )}

              {escena.tipo === 'muralla_gigantes' && (
                <>
                  <rect x="70" y="340" width="764" height="390" fill="#E8CFB0" stroke="#4D3520" strokeWidth="6" />
                  {[120, 412, 704].map((tx) => (
                    <rect key={tx} x={tx} y="220" width="96" height="480" fill="#F4DFC4" stroke="#4D3520" strokeWidth="6" />
                  ))}
                </>
              )}
            </svg>
          )}
        </div>
      </div>

      {/* Capa frontal pop-up (personajes / cifras / recortes) */}
      <div
        style={{
          position: 'absolute',
          bottom: 515,
          left: 88,
          right: 88,
          height: 540,
          perspective: 1400,
          pointerEvents: 'none',
        }}
      >
        <div
          style={{
            width: '100%',
            height: '100%',
            transformOrigin: 'bottom center',
            transform: `rotateX(${tiltFront}deg)`,
            display: 'flex',
            alignItems: 'flex-end',
            justifyContent: 'center',
          }}
        >
          {escena.imagenHeroSrc ? (
            <Img
              src={resolveSrc(escena.imagenHeroSrc)}
              style={{ width: 620, height: 520, objectFit: 'contain', filter: 'drop-shadow(0 16px 24px rgba(0,0,0,0.45))' }}
            />
          ) : escena.tipo === 'cifra_popup' ? (
            <div style={{ textAlign: 'center', paddingBottom: 42 }}>
              <div
                style={{
                  fontSize: 220,
                  fontWeight: 900,
                  fontFamily: 'Georgia, serif',
                  color: '#E8A83E',
                  WebkitTextStroke: '10px #FAF4E6',
                  filter: 'drop-shadow(0 18px 26px rgba(0,0,0,0.55))',
                  lineHeight: 0.95,
                }}
              >
                {escena.cifraGigante || '40'}
              </div>
              <div style={{ display: 'flex', gap: 10, justifyContent: 'center', marginTop: 18 }}>
                {Array.from({ length: Math.min(10, escena.numIconos ?? 8) }).map((_, i) => (
                  <div
                    key={i}
                    style={{
                      width: 34,
                      height: 34,
                      borderRadius: 999,
                      backgroundColor: frame > i * 4 ? '#F5C453' : 'rgba(255,255,255,0.2)',
                      border: '3px solid #FAF4E6',
                    }}
                  />
                ))}
              </div>
            </div>
          ) : escena.tipo === 'misterio_play' ? (
            <svg width="640" height="460" viewBox="0 0 640 460">
              <path d="M220,440 L220,210 Q220,120 320,120 Q420,120 420,210 L420,440 Z" fill="#5B443E" stroke="#FAF4E6" strokeWidth="8" />
              <circle cx="320" cy="82" r="46" fill="#5B443E" stroke="#FAF4E6" strokeWidth="8" />
              <text x="495" y="210" fill="#E8A83E" fontSize="148" fontWeight="900" fontFamily="Georgia, serif">
                ?
              </text>
            </svg>
          ) : (
            <svg width="880" height="420" viewBox="0 0 880 420">
              {Array.from({ length: nFigs }).map((_, idx) => {
                const fx = 140 + (idx * 600) / Math.max(1, nFigs - 1);
                const fy = idx % 2 === 0 ? 270 : 300;
                return (
                  <FiguraCartonCofradeSVG
                    key={idx}
                    x={fx}
                    y={fy}
                    scale={0.72}
                    tunicaHex={props.tunicaHex}
                    acentoHex={props.acentoHex}
                    tunicaLarga={Boolean(props.tunicaLarga)}
                  />
                );
              })}
            </svg>
          )}
        </div>
      </div>
    </AbsoluteFill>
  );
};

export const LibroPopUp: React.FC<LibroPopUpProps> = (props) => {
  const { fps } = useVideoConfig();
  let cursor = 0;

  return (
    <AbsoluteFill style={{ backgroundColor: '#100704' }}>
      {props.escenas.map((esc) => {
        const from = cursor;
        const dur = Math.max(Math.round(fps * 1.5), Math.round(esc.duracionSeg * fps));
        cursor += dur;
        return (
          <Sequence key={esc.id} from={from} durationInFrames={dur}>
            <EscenaPopUpRenderer escena={esc} props={props} />
          </Sequence>
        );
      })}
      <SubtitulosPopUp palabras={props.palabras} />
      {props.audioVozSrc && <Audio src={resolveSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.16} loop />}
    </AbsoluteFill>
  );
};