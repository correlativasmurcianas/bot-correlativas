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

export interface PalabraLeyenda {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export interface CalloutLeyenda {
  puntoX: number;
  puntoY: number;
  etiquetaX: number;
  etiquetaY: number;
  titulo: string;
  subtitulo?: string;
}

export type TipoEscenaLeyenda =
  | 'cortejo_nocturno'
  | 'reloj_hito'
  | 'escena_accion'
  | 'escalera_balcon'
  | 'anios_tachados'
  | 'mapa_hitos'
  | 'amanecer_cierre';

export interface EscenaLeyenda {
  id: string;
  tipo: TipoEscenaLeyenda;
  duracionSeg: number;
  esDia?: boolean;
  tituloPortada?: string;
  subtituloPortada?: string;
  etiquetaSuperior?: string;
  subEtiquetaSuperior?: string;
  callouts?: CalloutLeyenda[];
  // Para reloj_hito / anios_tachados / escalera_balcon
  valorCentral?: string;
  subValorCentral?: string;
  aniosLista?: string[];
  // Para escena_accion (ej. dibujar círculo, entregar objeto, leer carta)
  dibujarCirculoSuelo?: boolean;
  textoCarta?: string;
  // Para mapa_hitos
  cifraMapa?: string;
  etiquetaMapa?: string;
  imagenFondoSrc?: string;
  ritmoPasoHz?: number;
}

export interface LeyendaAnimadaProps {
  serieTitulo: string;
  serieSubtitulo: string;
  regionMapa: string;
  tunicaHex: string;
  acentoHex: string;
  tunicaLarga?: boolean;
  escenas: EscenaLeyenda[];
  palabras: PalabraLeyenda[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
}

export const PROPS_DEMO_LEYENDA_ANIMADA: LeyendaAnimadaProps = {
  serieTitulo: 'HISTORIAS DE MURCIA',
  serieSubtitulo: 'Archivo y tradición documentada',
  regionMapa: 'MURCIA',
  tunicaHex: '#4B2668',
  acentoHex: '#D4B062',
  tunicaLarga: false,
  escenas: [
    {
      id: 'cortejo',
      tipo: 'cortejo_nocturno',
      duracionSeg: 5.5,
      tituloPortada: 'EL CORTEJO ANTIGUO',
      subtituloPortada: 'Crónica de Murcia',
      callouts: [
        { puntoX: 250, puntoY: 960, etiquetaX: 160, etiquetaY: 640, titulo: 'EL GUÍA', subtitulo: 'abre la fila' },
        { puntoX: 540, puntoY: 970, etiquetaX: 620, etiquetaY: 610, titulo: 'ESTANTES', subtitulo: 'túnica y capuz' },
      ],
    },
    {
      id: 'hora',
      tipo: 'reloj_hito',
      duracionSeg: 3.5,
      valorCentral: '00:00',
      subValorCentral: 'medianoche',
    },
    {
      id: 'accion',
      tipo: 'escena_accion',
      duracionSeg: 4.5,
      dibujarCirculoSuelo: true,
      textoCarta: 'Murcia · Archivo',
    },
    {
      id: 'tachados',
      tipo: 'anios_tachados',
      duracionSeg: 4.2,
      aniosLista: ['1913', '1926', '1938'],
      subValorCentral: 'Años en que no salió',
    },
    {
      id: 'mapa',
      tipo: 'mapa_hitos',
      duracionSeg: 4.0,
      cifraMapa: '+15 COFRADÍAS',
      etiquetaMapa: 'MURCIA CAPITAL',
    },
    {
      id: 'cierre',
      tipo: 'amanecer_cierre',
      duracionSeg: 4.5,
      esDia: true,
      tituloPortada: 'HISTORIA DE MURCIA',
      subtituloPortada: 'Síguenos para más crónicas reales',
    },
  ],
  palabras: [
    { texto: 'Si', inicioSeg: 0.1, finSeg: 0.35 },
    { texto: 'una', inicioSeg: 0.35, finSeg: 0.6 },
    { texto: 'noche', inicioSeg: 0.6, finSeg: 1.0 },
    { texto: 'en', inicioSeg: 1.0, finSeg: 1.2 },
    { texto: 'Murcia', inicioSeg: 1.2, finSeg: 1.75 },
    { texto: 'oyes', inicioSeg: 1.75, finSeg: 2.15 },
    { texto: 'el', inicioSeg: 2.15, finSeg: 2.35 },
    { texto: 'paso', inicioSeg: 2.35, finSeg: 2.85 },
    { texto: 'lento...', inicioSeg: 2.85, finSeg: 3.65 },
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

export const calcularFramesLeyendaAnimada = (
  escenas: EscenaLeyenda[],
  fps = 30,
): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

/**
 * Marioneta 2D articulada estilo @leyendas.espanolas con vestimenta murciana exacta.
 */
const MarionetaNazarenoSVG: React.FC<{
  x: number;
  y: number;
  scale?: number;
  tunicaHex: string;
  acentoHex: string;
  tunicaLarga: boolean;
  frame: number;
  fase?: number;
  ritmoHz?: number;
  conCirio?: boolean;
  conCruz?: boolean;
}> = ({
  x,
  y,
  scale = 1,
  tunicaHex,
  acentoHex,
  tunicaLarga,
  frame,
  fase = 0,
  ritmoHz = 0.7,
  conCirio = true,
  conCruz = false,
}) => {
  const t = (frame / 30) * Math.PI * 2 * ritmoHz + fase;
  const paso = Math.sin(t);
  const bob = Math.abs(paso) * -8;
  const fl = 0.86 + 0.22 * Math.sin(frame * 0.45 + fase * 3);

  return (
    <g transform={`translate(${x} ${y + bob}) scale(${scale})`}>
      {/* Piernas / esparteñas */}
      <g transform={`rotate(${paso * 11} -16 125)`}>
        <rect x="-24" y="122" width="16" height="62" rx="4" fill="#F2ECE0" stroke="#191410" strokeWidth="3.5" />
        <ellipse cx="-16" cy="186" rx="14" ry="7" fill="#BA9864" stroke="#191410" strokeWidth="3" />
      </g>
      <g transform={`rotate(${-paso * 11} 16 125)`}>
        <rect x="8" y="122" width="16" height="62" rx="4" fill="#F2ECE0" stroke="#191410" strokeWidth="3.5" />
        <ellipse cx="16" cy="186" rx="14" ry="7" fill="#BA9864" stroke="#191410" strokeWidth="3" />
      </g>

      {/* Enaguas blancas plisadas si es túnica corta huertana */}
      {!tunicaLarga && (
        <polygon points="-40,98 40,98 46,140 -46,140" fill="#F6F2E9" stroke="#191410" strokeWidth="3.5" />
      )}

      {/* Túnica */}
      <path
        d={
          tunicaLarga
            ? 'M-36,16 Q-46,85 -48,168 L48,168 Q46,85 36,16 Z'
            : 'M-36,16 Q-44,58 -46,108 L46,108 Q44,58 36,16 Z'
        }
        fill={tunicaHex}
        stroke="#191410"
        strokeWidth="4"
      />
      <rect x="-42" y="72" width="84" height="10" rx="4" fill={acentoHex} stroke="#191410" strokeWidth="2.5" />

      {/* Capuz con ojos expresivos */}
      <path d="M0,-116 L-28,22 L28,22 Z" fill={tunicaHex} stroke="#191410" strokeWidth="4" strokeLinejoin="round" />
      <rect x="-20" y="-26" width="40" height="18" rx="6" fill="#1C1410" />
      <circle cx="-8" cy="-17" r="5.5" fill="#FFFFFF" />
      <circle cx="8" cy="-17" r="5.5" fill="#FFFFFF" />
      <circle cx="-7" cy="-17" r="2.5" fill="#14100E" />
      <circle cx="9" cy="-17" r="2.5" fill="#14100E" />

      {/* Brazo articulado + Cirio o Cruz */}
      <g transform={`translate(34 36) rotate(${paso * 6})`}>
        <rect x="0" y="0" width="14" height="58" rx="7" fill={tunicaHex} stroke="#191410" strokeWidth="3" />
        {conCirio && !conCruz && (
          <g transform="translate(14 -36)">
            <line x1="0" y1="18" x2="0" y2="122" stroke="#F4ECD8" strokeWidth="8" strokeLinecap="round" />
            <circle cx="0" cy="4" r={28 * fl} fill="#FFCC55" opacity="0.28" />
            <ellipse cx="0" cy="6" rx={5.5 * fl} ry={13 * fl} fill="#FFE17D" />
          </g>
        )}
        {conCruz && (
          <g transform="translate(16 -125)">
            <rect x="-6" y="0" width="12" height="225" rx="3" fill="#6E4424" stroke="#1C1108" strokeWidth="3" />
            <rect x="-46" y="34" width="92" height="12" rx="3" fill="#6E4424" stroke="#1C1108" strokeWidth="3" />
          </g>
        )}
      </g>
    </g>
  );
};

const MarionetaPersonajeSVG: React.FC<{
  x: number;
  y: number;
  scale?: number;
  frame: number;
  fase?: number;
  colorChaqueta?: string;
  brazosArriba?: boolean;
  mirandoIzq?: boolean;
}> = ({
  x,
  y,
  scale = 1,
  frame,
  fase = 0,
  colorChaqueta = '#5C4332',
  brazosArriba = false,
  mirandoIzq = false,
}) => {
  const t = (frame / 30) * Math.PI * 2 * 1.1 + fase;
  const paso = Math.sin(t);
  const bob = Math.abs(paso) * -6;
  const armAngle = brazosArriba ? -125 + Math.sin(t * 1.5) * 18 : paso * 14;

  return (
    <g transform={`translate(${x} ${y + bob}) scale(${mirandoIzq ? -scale : scale} ${scale})`}>
      {/* Piernas */}
      <g transform={`rotate(${paso * 12} -14 110)`}>
        <rect x="-22" y="108" width="16" height="68" rx="5" fill="#2E3640" stroke="#151210" strokeWidth="3.5" />
        <ellipse cx="-14" cy="178" rx="14" ry="7" fill="#1F1916" />
      </g>
      <g transform={`rotate(${-paso * 12} 14 110)`}>
        <rect x="6" y="108" width="16" height="68" rx="5" fill="#2E3640" stroke="#151210" strokeWidth="3.5" />
        <ellipse cx="14" cy="178" rx="14" ry="7" fill="#1F1916" />
      </g>
      {/* Brazos */}
      <g transform={`translate(-34 26) rotate(${-armAngle})`}>
        <rect x="-7" y="0" width="14" height="62" rx="7" fill={colorChaqueta} stroke="#151210" strokeWidth="3" />
        <circle cx="0" cy="64" r="9" fill="#E8C29C" stroke="#151210" strokeWidth="3" />
      </g>
      <g transform={`translate(34 26) rotate(${armAngle})`}>
        <rect x="-7" y="0" width="14" height="62" rx="7" fill={colorChaqueta} stroke="#151210" strokeWidth="3" />
        <circle cx="0" cy="64" r="9" fill="#E8C29C" stroke="#151210" strokeWidth="3" />
      </g>
      {/* Torso */}
      <rect x="-34" y="18" width="68" height="94" rx="12" fill={colorChaqueta} stroke="#151210" strokeWidth="4" />
      <rect x="-14" y="20" width="28" height="88" fill="#E6D8C0" />
      {/* Cabeza rectangular redondeada característica */}
      <rect x="-26" y="-48" width="52" height="62" rx="12" fill="#E8C29C" stroke="#151210" strokeWidth="4" />
      {/* Boina / sombrero */}
      <path d="M-32,-38 Q0,-64 34,-36 Z" fill="#2A2420" stroke="#151210" strokeWidth="3.5" />
      {/* Ojos grandes */}
      <circle cx="-10" cy="-20" r="8" fill="#FFFFFF" stroke="#151210" strokeWidth="2.5" />
      <circle cx="10" cy="-20" r="8" fill="#FFFFFF" stroke="#151210" strokeWidth="2.5" />
      <circle cx="-8" cy="-20" r="3" fill="#151210" />
      <circle cx="12" cy="-20" r="3" fill="#151210" />
      <path d="M-12,-2 Q0,6 12,-2" fill="none" stroke="#151210" strokeWidth="3" strokeLinecap="round" />
    </g>
  );
};

const MiniMapaEsquina: React.FC<{ region: string }> = ({ region }) => {
  if (!region) return null;
  return (
    <div
      style={{
        position: 'absolute',
        top: 112,
        left: 38,
        backgroundColor: '#EFE0BD',
        border: '3px solid #2A1F14',
        borderRadius: 6,
        padding: '12px 16px',
        boxShadow: '0 10px 22px rgba(0,0,0,0.42)',
        transform: 'rotate(-2deg)',
        width: 190,
        textAlign: 'center',
      }}
    >
      <svg width="150" height="105" viewBox="0 0 150 105">
        <path
          d="M25,22 L76,12 L122,28 L108,68 L74,90 L38,82 L18,52 Z"
          fill="#CBB07E"
          stroke="#2A1F14"
          strokeWidth="3.5"
        />
        <circle cx="94" cy="64" r="9" fill="#9E2220" stroke="#EFE0BD" strokeWidth="3" />
      </svg>
      <div
        style={{
          color: '#2A1F14',
          fontSize: 19,
          fontWeight: 900,
          letterSpacing: '0.14em',
          fontFamily: 'system-ui, sans-serif',
        }}
      >
        {region}
      </div>
    </div>
  );
};

const CapaCallouts: React.FC<{ callouts?: CalloutLeyenda[] }> = ({ callouts }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (!callouts || !callouts.length) return null;

  return (
    <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
      {callouts.map((c, idx) => {
        const p = spring({ frame: Math.max(0, frame - idx * 8), fps, config: { damping: 14, stiffness: 120 } });
        return (
          <g key={idx} opacity={p}>
            <line
              x1={c.puntoX}
              y1={c.puntoY}
              x2={c.etiquetaX}
              y2={c.etiquetaY + 22}
              stroke="#EFE7D6"
              strokeWidth="3"
              strokeDasharray="6 4"
            />
            <circle cx={c.puntoX} cy={c.puntoY} r="7" fill="#FFFFFF" stroke="#1E140E" strokeWidth="2.5" />
            <text
              x={c.etiquetaX}
              y={c.etiquetaY - 6}
              textAnchor="middle"
              fill="#F7EEDB"
              fontSize="26"
              fontWeight="900"
              fontFamily="system-ui, sans-serif"
            >
              {c.titulo}
            </text>
            {c.subtitulo && (
              <text
                x={c.etiquetaX}
                y={c.etiquetaY + 22}
                textAnchor="middle"
                fill="#D8C8AA"
                fontSize="20"
                fontWeight="600"
                fontFamily="system-ui, sans-serif"
              >
                {c.subtitulo}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
};

const SubtitulosCintaPapel: React.FC<{ palabras: PalabraLeyenda[] }> = ({ palabras }) => {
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
        left: 72,
        right: 72,
        display: 'flex',
        justifyContent: 'center',
        pointerEvents: 'none',
      }}
    >
      <div
        style={{
          backgroundColor: '#F3E7CB',
          border: '3px solid #2A1E14',
          borderRadius: 6,
          padding: '14px 28px',
          boxShadow: '0 10px 24px rgba(0,0,0,0.45)',
          transform: 'rotate(-0.6deg)',
          display: 'flex',
          flexWrap: 'wrap',
          justifyContent: 'center',
          gap: '4px 10px',
        }}
      >
        {linea.map((p, i) => {
          const isAct = ini + i === act;
          return (
            <span
              key={`${ini}-${i}`}
              style={{
                fontSize: 40,
                fontWeight: isAct ? 900 : 700,
                fontFamily: 'system-ui, -apple-system, sans-serif',
                color: isAct ? '#8B1E1E' : '#241A12',
                textDecoration: isAct ? 'underline' : 'none',
              }}
            >
              {p.texto}
            </span>
          );
        })}
      </div>
    </div>
  );
};

const EscenaLeyendaRenderer: React.FC<{
  escena: EscenaLeyenda;
  props: LeyendaAnimadaProps;
}> = ({ escena, props }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const ent = spring({ frame, fps, config: { damping: 14, stiffness: 120 } });
  const ritmo = escena.ritmoPasoHz ?? 0.7;
  const esDia = Boolean(escena.esDia);

  // Barrido diagonal de papel al entrar en escena
  const wipe = interpolate(frame, [0, 12], [1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  return (
    <AbsoluteFill
      style={{
        background: esDia
          ? 'linear-gradient(180deg, #D9C396 0%, #B39667 100%)'
          : 'linear-gradient(180deg, #1E2429 0%, #2C3030 62%, #1D1A17 100%)',
        overflow: 'hidden',
      }}
    >
      {escena.imagenFondoSrc && (
        <Img
          src={resolveSrc(escena.imagenFondoSrc)}
          style={{
            position: 'absolute',
            inset: 0,
            width: '100%',
            height: '100%',
            objectFit: 'cover',
            opacity: 0.4,
          }}
        />
      )}

      {/* Luna / Sol de fondo */}
      <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
        {esDia ? (
          <g transform="translate(830 400)">
            <circle cx="0" cy="0" r="102" fill="#E8B948" stroke="#2B1F12" strokeWidth="5" />
            {Array.from({ length: 12 }).map((_, i) => (
              <line
                key={i}
                x1="0"
                y1="-122"
                x2="0"
                y2="-155"
                stroke="#E8B948"
                strokeWidth="8"
                strokeLinecap="round"
                transform={`rotate(${i * 30 + frame * 0.4})`}
              />
            ))}
          </g>
        ) : (
          <g transform="translate(790 360)">
            <circle cx="0" cy="0" r="78" fill="#EFE4C6" opacity="0.88" />
            <circle cx="-18" cy="-16" r="12" fill="#D4C7A6" />
            <circle cx="22" cy="18" r="16" fill="#D4C7A6" />
          </g>
        )}
        {/* Silueta de colinas y arbolado */}
        <path
          d="M0,1040 Q260,820 560,960 Q850,830 1080,980 L1080,1920 L0,1920 Z"
          fill={esDia ? '#7C6D4E' : '#191D1E'}
        />
        <rect x="0" y="1220" width="1080" height="700" fill={esDia ? '#8C7A58' : '#262320'} />
      </svg>

      {/* 1) CORTEJO NOCTURNO */}
      {escena.tipo === 'cortejo_nocturno' && (
        <>
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <MarionetaNazarenoSVG
              x={230}
              y={1045}
              scale={0.95}
              tunicaHex={props.tunicaHex}
              acentoHex={props.acentoHex}
              tunicaLarga={Boolean(props.tunicaLarga)}
              frame={frame}
              fase={0}
              ritmoHz={ritmo}
              conCruz
            />
            {[430, 620, 810].map((nx, i) => (
              <MarionetaNazarenoSVG
                key={i}
                x={nx}
                y={1055}
                scale={0.92}
                tunicaHex={props.tunicaHex}
                acentoHex={props.acentoHex}
                tunicaLarga={Boolean(props.tunicaLarga)}
                frame={frame}
                fase={(i + 1) * 0.7}
                ritmoHz={ritmo}
              />
            ))}
          </svg>
          {escena.tituloPortada && (
            <div style={{ position: 'absolute', top: 320, left: 64, right: 64, textAlign: 'center', opacity: ent }}>
              <div style={{ color: '#F5EBD2', fontSize: 64, fontWeight: 900, fontFamily: 'Georgia, serif', textShadow: '0 6px 18px rgba(0,0,0,0.6)' }}>
                {escena.tituloPortada}
              </div>
              {escena.subtituloPortada && (
                <div style={{ color: '#D9C7A2', fontSize: 30, marginTop: 10, fontFamily: 'Georgia, serif', fontStyle: 'italic' }}>
                  {escena.subtituloPortada}
                </div>
              )}
            </div>
          )}
        </>
      )}

      {/* 2) TARJETA RELOJ / HITO */}
      {escena.tipo === 'reloj_hito' && (
        <div
          style={{
            position: 'absolute',
            top: 390,
            left: 0,
            right: 0,
            display: 'flex',
            justifyContent: 'center',
            transform: `rotate(-2deg) scale(${0.8 + 0.2 * ent})`,
          }}
        >
          <div
            style={{
              backgroundColor: '#F1E3C2',
              border: '5px solid #2A1E14',
              borderRadius: 10,
              padding: '28px 68px',
              textAlign: 'center',
              boxShadow: '0 18px 36px rgba(0,0,0,0.55)',
            }}
          >
            <div style={{ color: '#241910', fontSize: 96, fontWeight: 900, fontFamily: 'system-ui, sans-serif' }}>
              {escena.valorCentral || '00:00'}
            </div>
            {escena.subValorCentral && (
              <div style={{ color: '#6E5233', fontSize: 32, fontWeight: 700, marginTop: 4 }}>
                {escena.subValorCentral}
              </div>
            )}
          </div>
        </div>
      )}

      {/* 3) ESCENA ACCIÓN CON PERSONAJES Y CÍRCULO EN SUELO */}
      {escena.tipo === 'escena_accion' && (() => {
        const drawCircle = interpolate(frame, [10, Math.max(24, durationInFrames - 18)], [0, 1], {
          extrapolateLeft: 'clamp',
          extrapolateRight: 'clamp',
        });
        return (
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            {escena.dibujarCirculoSuelo && (
              <ellipse
                cx="390"
                cy="1275"
                rx="160"
                ry="44"
                fill="none"
                stroke="#F4EBD6"
                strokeWidth="7"
                pathLength={100}
                strokeDasharray={100}
                strokeDashoffset={100 - drawCircle * 100}
              />
            )}
            <MarionetaPersonajeSVG x={390} y={1085} scale={1.05} frame={frame} />
            <MarionetaNazarenoSVG
              x={785}
              y={1075}
              scale={0.96}
              tunicaHex={props.tunicaHex}
              acentoHex={props.acentoHex}
              tunicaLarga={Boolean(props.tunicaLarga)}
              frame={frame}
              fase={0.9}
              ritmoHz={ritmo}
              conCruz
            />
          </svg>
        );
      })()}

      {/* 4) ESCALERA Y BALCÓN */}
      {escena.tipo === 'escalera_balcon' && (() => {
        const climb = interpolate(frame, [0, durationInFrames], [0, 1], {
          extrapolateLeft: 'clamp',
          extrapolateRight: 'clamp',
        });
        return (
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <rect x="120" y="380" width="840" height="1140" fill="#B57A54" stroke="#22150D" strokeWidth="6" />
            <rect x="340" y="540" width="400" height="440" fill="#2A2F35" stroke="#22150D" strokeWidth="6" />
            <rect x="290" y="960" width="500" height="90" fill="none" stroke="#18120E" strokeWidth="8" />
            {/* Escalera */}
            <g transform="translate(220 560) rotate(-10)">
              <line x1="0" y1="0" x2="0" y2="880" stroke="#5A391E" strokeWidth="14" />
              <line x1="95" y1="0" x2="95" y2="880" stroke="#5A391E" strokeWidth="14" />
              {Array.from({ length: 11 }).map((_, i) => (
                <line key={i} x1="0" y1={50 + i * 75} x2="95" y2={50 + i * 75} stroke="#5A391E" strokeWidth="10" />
              ))}
            </g>
            <MarionetaPersonajeSVG x={280 - climb * 20} y={1180 - climb * 340} scale={0.95} frame={frame} colorChaqueta="#9E2B25" />
          </svg>
        );
      })()}

      {/* 5) AÑOS TACHADOS CON X ROJA */}
      {escena.tipo === 'anios_tachados' && (() => {
        const lista = escena.aniosLista && escena.aniosLista.length ? escena.aniosLista : ['1913', '1926', '1938'];
        const step = Math.max(1, Math.floor(durationInFrames / lista.length));
        const idx = Math.min(lista.length - 1, Math.floor(frame / step));
        return (
          <div style={{ position: 'absolute', top: 520, left: 0, right: 0, display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
            <div
              style={{
                position: 'relative',
                backgroundColor: '#F1E3C2',
                border: '6px solid #2A1E14',
                borderRadius: 12,
                padding: '26px 88px',
                boxShadow: '0 22px 42px rgba(0,0,0,0.55)',
              }}
            >
              <div style={{ color: '#241910', fontSize: 108, fontWeight: 900, fontFamily: 'system-ui, sans-serif' }}>
                {lista[idx]}
              </div>
              <svg width="260" height="160" viewBox="0 0 260 160" style={{ position: 'absolute', inset: '10px auto auto 50%', transform: 'translateX(-50%)' }}>
                <line x1="20" y1="20" x2="240" y2="140" stroke="#B82420" strokeWidth="18" strokeLinecap="round" />
                <line x1="240" y1="20" x2="20" y2="140" stroke="#B82420" strokeWidth="18" strokeLinecap="round" />
              </svg>
            </div>
            {escena.subValorCentral && (
              <div style={{ marginTop: 28, color: '#F5E7C4', fontSize: 34, fontWeight: 800, fontFamily: 'system-ui, sans-serif' }}>
                {escena.subValorCentral}
              </div>
            )}
          </div>
        );
      })()}

      {/* 6) MAPA CON HITOS EN CASCADA */}
      {escena.tipo === 'mapa_hitos' && (
        <>
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <rect width="1080" height="1920" fill="#B59867" />
            <path
              d="M170,660 L540,560 L880,680 L830,1180 L520,1360 L210,1220 Z"
              fill="#8D6E46"
              stroke="#2A1E14"
              strokeWidth="8"
            />
            {Array.from({ length: 14 }).map((_, i) => {
              const show = frame > i * 4;
              if (!show) return null;
              const px = 290 + ((i * 137) % 480);
              const py = 700 + ((i * 193) % 480);
              return (
                <g key={i} transform={`translate(${px} ${py})`}>
                  <line x1="0" y1="-16" x2="0" y2="16" stroke="#2A1E14" strokeWidth="6" />
                  <line x1="-11" y1="-5" x2="11" y2="-5" stroke="#2A1E14" strokeWidth="6" />
                </g>
              );
            })}
          </svg>
          <div style={{ position: 'absolute', top: 380, left: 0, right: 0, display: 'flex', justifyContent: 'center' }}>
            <div style={{ backgroundColor: '#F3E7CB', border: '5px solid #2A1E14', borderRadius: 10, padding: '20px 52px', textAlign: 'center', boxShadow: '0 18px 34px rgba(0,0,0,0.45)' }}>
              <div style={{ color: '#8B1E1E', fontSize: 64, fontWeight: 900, fontFamily: 'system-ui, sans-serif' }}>
                {escena.cifraMapa || 'MURCIA'}
              </div>
              {escena.etiquetaMapa && (
                <div style={{ color: '#2A1E14', fontSize: 26, fontWeight: 700, marginTop: 4 }}>
                  {escena.etiquetaMapa}
                </div>
              )}
            </div>
          </div>
        </>
      )}

      {/* 7) CIERRE AMANECER */}
      {escena.tipo === 'amanecer_cierre' && (
        <>
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <MarionetaPersonajeSVG x={380} y={1080} scale={1.12} frame={frame} brazosArriba />
            <MarionetaNazarenoSVG
              x={740}
              y={1070}
              scale={1.04}
              tunicaHex={props.tunicaHex}
              acentoHex={props.acentoHex}
              tunicaLarga={Boolean(props.tunicaLarga)}
              frame={frame}
              fase={0.5}
              ritmoHz={ritmo}
            />
          </svg>
          <div style={{ position: 'absolute', top: 270, left: 60, right: 60, textAlign: 'center' }}>
            <div style={{ color: '#261A10', fontSize: 72, fontWeight: 900, fontFamily: 'Georgia, serif' }}>
              {escena.tituloPortada || props.serieTitulo}
            </div>
            <div
              style={{
                display: 'inline-block',
                marginTop: 18,
                backgroundColor: '#261A10',
                color: '#F3E7CB',
                padding: '12px 34px',
                borderRadius: 999,
                fontSize: 28,
                fontWeight: 700,
              }}
            >
              {escena.subtituloPortada || props.serieSubtitulo}
            </div>
          </div>
        </>
      )}

      <CapaCallouts callouts={escena.callouts} />
      <MiniMapaEsquina region={props.regionMapa} />

      {/* Cortinilla diagonal de papel al inicio de escena */}
      {wipe > 0.01 && (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            backgroundColor: '#EFE0BD',
            borderLeft: '8px solid #2A1E14',
            transform: `translateX(${(1 - wipe) * 1280}px) skewX(-12deg)`,
            pointerEvents: 'none',
          }}
        />
      )}
    </AbsoluteFill>
  );
};

export const LeyendaAnimada: React.FC<LeyendaAnimadaProps> = (props) => {
  const { fps } = useVideoConfig();
  let cursor = 0;

  return (
    <AbsoluteFill style={{ backgroundColor: '#1E2429' }}>
      {props.escenas.map((esc) => {
        const from = cursor;
        const dur = Math.max(Math.round(fps * 1.5), Math.round(esc.duracionSeg * fps));
        cursor += dur;
        return (
          <Sequence key={esc.id} from={from} durationInFrames={dur}>
            <EscenaLeyendaRenderer escena={esc} props={props} />
          </Sequence>
        );
      })}
      <SubtitulosCintaPapel palabras={props.palabras} />
      {props.audioVozSrc && <Audio src={resolveSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.16} loop />}
    </AbsoluteFill>
  );
};