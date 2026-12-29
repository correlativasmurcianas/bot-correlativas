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

export interface PalabraAtmosferica {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export type TipoEscenaAtmosferica =
  | 'edificio_lluvia'
  | 'pasillo_linterna'
  | 'escalera_cenital'
  | 'silueta_dato'
  | 'bosque_pullback'
  | 'escalera_lateral'
  | 'carro_silueta'
  | 'magnetofono_ondas'
  | 'pozo_cenital'
  | 'cierre_medallon';

export interface EscenaAtmosferica {
  id: string;
  tipo: TipoEscenaAtmosferica;
  duracionSeg: number;
  imagenFondoSrc?: string;
  imagenIconoSrc?: string;
  anioTexto?: string;
  etiquetaInferior?: string;
  mostrarLluvia?: boolean;
  mostrarRec?: boolean;
}

export interface CronicaAtmosfericaProps {
  marcaNombre: string;
  marcaSubtitulo: string;
  logoSrc?: string;
  colorCartelCrema: string;
  colorPalabraActiva: string;
  doradoHex: string;
  tunicaHex: string;
  acentoHex: string;
  tunicaLarga?: boolean;
  escenas: EscenaAtmosferica[];
  palabras: PalabraAtmosferica[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
}

export const PROPS_DEMO_CRONICA_ATMOSFERICA: CronicaAtmosfericaProps = {
  marcaNombre: 'LAS CORRELATIVAS',
  marcaSubtitulo: 'MURCIANAS',
  colorCartelCrema: '#E5D3AD',
  colorPalabraActiva: '#8B1E1E',
  doradoHex: '#E0B45A',
  tunicaHex: '#1B191E',
  acentoHex: '#5C3478',
  tunicaLarga: true,
  escenas: [
    { id: 'ed', tipo: 'edificio_lluvia', duracionSeg: 4.5, mostrarLluvia: true },
    { id: 'pas', tipo: 'pasillo_linterna', duracionSeg: 4.5, mostrarLluvia: false },
    { id: 'esc_c', tipo: 'escalera_cenital', duracionSeg: 3.5 },
    { id: 'bos', tipo: 'bosque_pullback', duracionSeg: 4.5, mostrarLluvia: true },
    { id: 'esc_l', tipo: 'escalera_lateral', duracionSeg: 4.0 },
    { id: 'car', tipo: 'carro_silueta', duracionSeg: 4.5 },
    { id: 'mag', tipo: 'magnetofono_ondas', duracionSeg: 4.5, mostrarRec: true },
    { id: 'poz', tipo: 'pozo_cenital', duracionSeg: 4.0, mostrarLluvia: true },
    { id: 'cie', tipo: 'cierre_medallon', duracionSeg: 4.0, mostrarLluvia: true },
  ],
  palabras: [
    { texto: '¿Sabías', inicioSeg: 0.1, finSeg: 0.55 },
    { texto: 'que', inicioSeg: 0.55, finSeg: 0.72 },
    { texto: 'en', inicioSeg: 0.72, finSeg: 0.88 },
    { texto: 'Sierra', inicioSeg: 0.88, finSeg: 1.3 },
    { texto: 'Espuña', inicioSeg: 1.3, finSeg: 1.78 },
    { texto: 'hay', inicioSeg: 1.78, finSeg: 2.0 },
    { texto: 'un', inicioSeg: 2.0, finSeg: 2.18 },
    { texto: 'antiguo', inicioSeg: 2.18, finSeg: 2.68 },
    { texto: 'sanatorio?', inicioSeg: 2.68, finSeg: 3.55 },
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

export const calcularFramesCronicaAtmosferica = (
  escenas: EscenaAtmosferica[],
  fps = 30,
): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const CapaLluvia: React.FC<{ frame: number; intensidad?: number }> = ({
  frame,
  intensidad = 52,
}) => (
  <svg
    width="1080"
    height="1920"
    viewBox="0 0 1080 1920"
    style={{ position: 'absolute', inset: 0, pointerEvents: 'none', opacity: 0.34 }}
  >
    {Array.from({ length: intensidad }).map((_, i) => {
      const x = ((i * 89) % 1200) - 60;
      const spd = 42 + (i % 6) * 8;
      const y = ((frame * spd + i * 157) % 2140) - 180;
      return (
        <line
          key={i}
          x1={x}
          y1={y}
          x2={x - 18}
          y2={y + 84}
          stroke="#DCE6ED"
          strokeWidth={i % 3 === 0 ? 2.6 : 1.6}
          strokeLinecap="round"
        />
      );
    })}
  </svg>
);

const CartelSubtitulosTop: React.FC<{
  palabras: PalabraAtmosferica[];
  crema: string;
  acento: string;
}> = ({ palabras, crema, acento }) => {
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
  const bloque = palabras.slice(ini, ini + CHUNK);

  return (
    <div
      style={{
        position: 'absolute',
        top: 196,
        left: 74,
        right: 74,
        display: 'flex',
        justifyContent: 'center',
        pointerEvents: 'none',
      }}
    >
      <div
        style={{
          width: '100%',
          minHeight: 168,
          background: `linear-gradient(180deg, ${crema} 0%, #CFB98E 100%)`,
          border: '4px solid #2A1F14',
          borderRadius: 6,
          padding: '22px 32px',
          display: 'flex',
          flexWrap: 'wrap',
          justifyContent: 'center',
          alignItems: 'center',
          gap: '6px 14px',
          boxShadow: '0 16px 32px rgba(0,0,0,0.58)',
        }}
      >
        {bloque.map((p, i) => {
          const isAct = ini + i === act;
          return (
            <span
              key={`${ini}-${i}`}
              style={{
                fontSize: 50,
                lineHeight: 1.08,
                fontWeight: 900,
                textTransform: 'uppercase',
                fontFamily: 'system-ui, -apple-system, sans-serif',
                letterSpacing: '0.015em',
                color: isAct ? acento : '#221B14',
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

const SiluetaEdificioSVG: React.FC<{ frame: number; yOffset?: number; scale?: number }> = ({
  frame,
  yOffset = 0,
  scale = 1,
}) => {
  const glow = 0.72 + 0.18 * Math.sin(frame / 22);
  return (
    <g transform={`translate(540 ${940 + yOffset}) scale(${scale}) translate(-540 -940)`}>
      {/* Alas laterales */}
      <rect x="60" y="760" width="960" height="390" fill="#2A2422" stroke="#110E0D" strokeWidth="6" />
      <rect x="42" y="736" width="996" height="32" fill="#171413" />
      {/* Torre central */}
      <rect x="415" y="455" width="250" height="695" fill="#352D29" stroke="#110E0D" strokeWidth="6" />
      <rect x="395" y="432" width="290" height="28" fill="#171413" />
      {/* Ventanas torre */}
      {[530, 665, 815].map((vy, row) => (
        <g key={row}>
          {[465, 555].map((vx, col) => {
            const lit = (row === 1 && col === 0) || (row === 0 && col === 1);
            return (
              <rect
                key={`${row}-${col}`}
                x={vx}
                y={vy}
                width="56"
                height="92"
                fill={lit ? '#F6CA6A' : '#120F0E'}
                opacity={lit ? glow : 1}
                stroke="#161210"
                strokeWidth="4"
              />
            );
          })}
        </g>
      ))}
      {/* Ventanas alas */}
      {[120, 210, 300, 720, 810, 900].map((vx, idx) => (
        <React.Fragment key={idx}>
          <rect
            x={vx}
            y="815"
            width="52"
            height="86"
            fill={idx === 2 || idx === 4 ? '#F0BE59' : '#110E0E'}
            opacity={idx === 2 || idx === 4 ? glow : 1}
            stroke="#151210"
            strokeWidth="3"
          />
          <rect x={vx} y="960" width="52" height="92" fill="#110E0E" stroke="#151210" strokeWidth="3" />
        </React.Fragment>
      ))}
      {/* Silueta en ventana encendida */}
      <g transform="translate(493 692)" opacity={0.85}>
        <circle cx="0" cy="14" r="11" fill="#17120F" />
        <rect x="-12" y="26" width="24" height="40" rx="8" fill="#17120F" />
      </g>
    </g>
  );
};

const EscenaAtmosfericaRenderer: React.FC<{
  escena: EscenaAtmosferica;
  props: CronicaAtmosfericaProps;
}> = ({ escena, props }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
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

  return (
    <AbsoluteFill style={{ opacity: fade, backgroundColor: '#0A0D10', overflow: 'hidden' }}>
      {/* Cielo nocturno degradado */}
      <AbsoluteFill
        style={{
          background: 'linear-gradient(180deg, #0D1419 0%, #1F2224 46%, #131110 100%)',
        }}
      />

      {escena.imagenFondoSrc && (
        <Img
          src={resolveSrc(escena.imagenFondoSrc)}
          style={{
            position: 'absolute',
            inset: 0,
            width: '100%',
            height: '100%',
            objectFit: 'cover',
            opacity: 0.42,
            transform: `scale(${1.02 + p * 0.06})`,
          }}
        />
      )}

      {/* 1) EDIFICIO BAJO LA LLUVIA */}
      {escena.tipo === 'edificio_lluvia' && (
        <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
          <circle cx="880" cy="490" r="64" fill="#EFE4CC" opacity="0.88" />
          <path d="M0,1040 Q260,820 540,940 Q820,820 1080,1020 L1080,1920 L0,1920 Z" fill="#131618" />
          <SiluetaEdificioSVG frame={frame} yOffset={80} scale={1 + p * 0.05} />
          <rect x="0" y="1230" width="1080" height="690" fill="#101112" />
        </svg>
      )}

      {/* 2) PASILLO CON LINTERNA MÓVIL */}
      {escena.tipo === 'pasillo_linterna' && (() => {
        const beamX = 560 + Math.sin(frame / 18) * 185;
        const beamY = 930 + Math.cos(frame / 26) * 65;
        return (
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <defs>
              <radialGradient id="hazLinterna" cx="50%" cy="50%" r="50%">
                <stop offset="0%" stopColor="#FFEFA8" stopOpacity="0.85" />
                <stop offset="100%" stopColor="#FFEFA8" stopOpacity="0" />
              </radialGradient>
            </defs>
            <polygon points="0,300 410,690 410,1180 0,1640" fill="#131919" />
            <polygon points="1080,300 670,690 670,1180 1080,1640" fill="#131919" />
            <polygon points="0,1640 410,1180 670,1180 1080,1640" fill="#1C1A16" />
            <rect x="410" y="690" width="260" height="490" fill="#0B0F0F" />
            {/* Ventana al fondo */}
            <rect x="480" y="760" width="120" height="180" fill="#293E3F" />
            {/* Haz y foco de linterna */}
            <polygon points={`410,1120 ${beamX - 180},${beamY - 170} ${beamX + 180},${beamY + 170}`} fill="#FFEFA8" opacity="0.24" />
            <circle cx={beamX} cy={beamY} r="230" fill="url(#hazLinterna)" />
            {/* Silueta investigador / testigo */}
            <g transform="translate(275 1130)">
              <path d="M-110,60 Q-145,250 -150,790 L140,790 Q135,250 100,60 Z" fill="#463325" stroke="#120C08" strokeWidth="8" />
              <line x1="-10" y1="60" x2="-10" y2="790" stroke="#1F150E" strokeWidth="6" />
              <rect x="-85" y="-58" width="170" height="120" rx="52" fill="#2A1E15" />
              <ellipse cx="0" cy="-58" rx="115" ry="22" fill="#1A120D" />
              <rect x="-56" y="-128" width="112" height="72" rx="12" fill="#241911" />
            </g>
          </svg>
        );
      })()}

      {/* 3) ESCALERA CENITAL GIRATORIA */}
      {escena.tipo === 'escalera_cenital' && (
        <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
          <g transform={`translate(540 960) rotate(${frame * 0.9}) scale(${1.0 + p * 0.55})`}>
            {Array.from({ length: 12 }).map((_, i) => {
              const sz = 920 - i * 68;
              return (
                <rect
                  key={i}
                  x={-sz / 2}
                  y={-sz / 2}
                  width={sz}
                  height={sz}
                  fill={i % 2 === 0 ? '#181E24' : '#262F38'}
                  stroke="#0C1013"
                  strokeWidth="6"
                />
              );
            })}
            <rect x="-92" y="-92" width="184" height="184" fill="#698599" opacity="0.82" />
            <line x1="-92" y1="0" x2="92" y2="0" stroke="#0C1013" strokeWidth="6" />
            <line x1="0" y1="-92" x2="0" y2="92" stroke="#0C1013" strokeWidth="6" />
          </g>
        </svg>
      )}

      {/* 4) SILUETA DE DATO / RELIQUIA */}
      {escena.tipo === 'silueta_dato' && (() => {
        const pop = spring({ frame, fps, config: { damping: 14, stiffness: 120 } });
        return (
          <div style={{ position: 'absolute', top: 520, left: 0, right: 0, display: 'flex', flexDirection: 'column', alignItems: 'center', transform: `scale(${0.82 + 0.18 * pop})` }}>
            {escena.imagenIconoSrc ? (
              <Img src={resolveSrc(escena.imagenIconoSrc)} style={{ width: 520, height: 680, objectFit: 'contain' }} />
            ) : (
              <svg width="460" height="720" viewBox="0 0 460 720">
                <circle cx="230" cy="150" r="78" fill="#0D0A09" stroke={props.doradoHex} strokeWidth="6" />
                <path d="M120,255 Q230,220 340,255 L385,680 L75,680 Z" fill="#0D0A09" stroke={props.doradoHex} strokeWidth="6" />
                <rect x="170" y="340" width="120" height="150" rx="18" fill={props.colorCartelCrema} />
                <circle cx="230" cy="415" r="24" fill={props.colorPalabraActiva} />
              </svg>
            )}
            {escena.etiquetaInferior && (
              <div style={{ marginTop: 28, color: props.colorCartelCrema, fontSize: 38, fontWeight: 800, fontFamily: 'Georgia, serif' }}>
                {escena.etiquetaInferior}
              </div>
            )}
          </div>
        );
      })()}

      {/* 5) PULLBACK POR EL PINAR (SIERRA ESPUÑA) */}
      {escena.tipo === 'bosque_pullback' && (
        <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
          <path d="M0,780 Q280,540 540,690 Q830,520 1080,740 L1080,1920 L0,1920 Z" fill="#172026" />
          <g transform={`translate(0 ${p * -90})`}>
            <SiluetaEdificioSVG frame={frame} yOffset={-180} scale={0.46} />
          </g>
          {/* Capas de pinos mediterráneos */}
          <g transform={`translate(0 ${-p * 340})`}>
            {Array.from({ length: 16 }).map((_, i) => {
              const px = (i * 85) - 60;
              const py = 1120 + (i % 3) * 145;
              const h = 240 + (i % 4) * 55;
              return (
                <g key={i} transform={`translate(${px} ${py})`}>
                  <rect x="-8" y="0" width="16" height={h} fill="#080A0B" />
                  <ellipse cx="0" cy="-10" rx="88" ry="30" fill="#0A0E0E" />
                  <ellipse cx="-24" cy="-34" rx="58" ry="20" fill="#0D1212" />
                </g>
              );
            })}
          </g>
        </svg>
      )}

      {/* 6) ESCALERA LATERAL CON SILUETAS SUBIENDO */}
      {escena.tipo === 'escalera_lateral' && (
        <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
          <polygon points="0,1920 1080,1920 1080,860 0,1520" fill="#151210" />
          {Array.from({ length: 10 }).map((_, i) => (
            <rect
              key={i}
              x={i * 112}
              y={1440 - i * 62}
              width="120"
              height="68"
              fill="#2A221C"
              stroke="#0C0908"
              strokeWidth="4"
            />
          ))}
          {[0, 0.35, 0.7].map((off, idx) => {
            const prog = (p * 0.9 + off) % 1;
            const sx = 120 + prog * 820;
            const sy = 1320 - prog * 470;
            return (
              <g key={idx} transform={`translate(${sx} ${sy})`}>
                <path
                  d={props.tunicaLarga ? 'M-30,-40 Q-42,60 -48,165 L48,165 Q42,60 30,-40 Z' : 'M-30,-40 L30,-40 L44,115 L-44,115 Z'}
                  fill={props.tunicaHex}
                  stroke="#0A0706"
                  strokeWidth="4"
                />
                <circle cx="0" cy="-70" r="24" fill={props.tunicaHex} />
                <circle cx="28" cy="20" r="18" fill={props.doradoHex} opacity="0.28" />
                <circle cx="28" cy="20" r="5" fill="#FFE8A6" />
              </g>
            );
          })}
        </svg>
      )}

      {/* 7) CARRO CON RUEDAS GIRATORIAS */}
      {escena.tipo === 'carro_silueta' && (() => {
        const cartX = -160 + p * 1240;
        const wheelRot = frame * 4.2;
        return (
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <circle cx="210" cy="490" r="56" fill="#E6DAC0" opacity="0.72" />
            <SiluetaEdificioSVG frame={frame} yOffset={-140} scale={0.42} />
            <rect x="0" y="1180" width="1080" height="740" fill="#2A1F16" />
            <g transform={`translate(${cartX} 1085)`}>
              {/* Carro de madera */}
              <rect x="-280" y="-42" width="320" height="90" rx="8" fill="#17110D" stroke="#080604" strokeWidth="5" />
              <line x1="40" y1="22" x2="185" y2="38" stroke="#120D0A" strokeWidth="14" strokeLinecap="round" />
              {/* Rueda giratoria */}
              <g transform={`translate(-120 72) rotate(${wheelRot})`}>
                <circle cx="0" cy="0" r="88" fill="none" stroke="#0D0907" strokeWidth="16" />
                {[0, 45, 90, 135].map((ang) => (
                  <line key={ang} x1="-84" y1="0" x2="84" y2="0" stroke="#0D0907" strokeWidth="8" transform={`rotate(${ang})`} />
                ))}
              </g>
              {/* Silueta mula */}
              <rect x="175" y="-6" width="135" height="62" rx="26" fill="#0F0B09" />
              <rect x="275" y="-58" width="54" height="70" rx="18" fill="#0F0B09" transform="rotate(18 295 -20)" />
              <rect x="190" y="48" width="16" height="106" fill="#0F0B09" />
              <rect x="274" y="48" width="16" height="106" fill="#0F0B09" />
              {/* Farol */}
              <circle cx="54" cy="-6" r="24" fill="#FFD166" opacity="0.45" />
              <rect x="44" y="-18" width="20" height="24" fill="#FFE8A6" />
            </g>
          </svg>
        );
      })()}

      {/* 8) MAGNETÓFONO + ONDAS EN VIVO */}
      {escena.tipo === 'magnetofono_ondas' && (() => {
        const rot = frame * 3.8;
        const vuDeg = -28 + Math.sin(frame * 0.6) * 24 + Math.cos(frame * 1.1) * 10;
        const wavePts = Array.from({ length: 48 })
          .map((_, i) => {
            const x = 60 + i * 20;
            const amp = 14 + Math.abs(Math.sin(frame * 0.35 + i * 0.55)) * 78;
            const y = 780 + Math.sin(frame * 0.5 + i * 0.8) * amp;
            return `${x},${y}`;
          })
          .join(' ');
        return (
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <polyline points={wavePts} fill="none" stroke={props.colorCartelCrema} strokeWidth="6" opacity="0.88" />
            <g transform="translate(170 960)">
              <rect x="0" y="0" width="740" height="470" rx="34" fill="#2A2622" stroke="#110E0C" strokeWidth="10" />
              <rect x="34" y="34" width="672" height="402" rx="22" fill="#181513" />
              {/* Bobinas giratorias */}
              {[220, 520].map((cx) => (
                <g key={cx} transform={`translate(${cx} 150) rotate(${rot})`}>
                  <circle cx="0" cy="0" r="82" fill="#2E2924" stroke="#8E8170" strokeWidth="8" />
                  {[0, 120, 240].map((a) => (
                    <circle key={a} cx={Math.cos((a * Math.PI) / 180) * 44} cy={Math.sin((a * Math.PI) / 180) * 44} r="14" fill="#0F0D0C" />
                  ))}
                </g>
              ))}
              {/* Vúmetro */}
              <rect x="190" y="270" width="230" height="118" rx="12" fill="#E8D8B5" stroke="#4D4236" strokeWidth="6" />
              <g transform={`translate(305 372) rotate(${vuDeg})`}>
                <line x1="0" y1="0" x2="0" y2="-84" stroke="#8B1E1E" strokeWidth="6" strokeLinecap="round" />
              </g>
              {/* LED REC */}
              {escena.mostrarRec && (
                <g>
                  <circle cx="520" cy="322" r="18" fill="#E63946" opacity={0.45 + 0.55 * Math.abs(Math.sin(frame / 10))} />
                  <text x="554" y="332" fill="#E8D8B5" fontSize="30" fontWeight="900" fontFamily="system-ui, sans-serif">
                    REC
                  </text>
                </g>
              )}
            </g>
          </svg>
        );
      })()}

      {/* 9) POZO CENITAL CON ONDA */}
      {escena.tipo === 'pozo_cenital' && (
        <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
          <g transform={`translate(540 960) scale(${1.0 + p * 0.9})`}>
            {[460, 390, 320, 250, 180].map((r, i) => (
              <circle key={i} cx="0" cy="0" r={r} fill="none" stroke={i % 2 === 0 ? '#46423D' : '#2C2926'} strokeWidth="68" />
            ))}
            <circle cx="0" cy="0" r="165" fill="#050607" />
            <circle cx="0" cy="0" r={24 + p * 145} fill="none" stroke="#DCE8EE" strokeWidth="5" opacity={Math.max(0, 0.9 - p * 0.9)} />
            <circle cx="0" cy="0" r={10} fill="#FFFFFF" opacity={Math.max(0.15, 0.85 - p * 0.6)} />
          </g>
        </svg>
      )}

      {/* 10) CIERRE CON MEDALLÓN */}
      {escena.tipo === 'cierre_medallon' && (
        <>
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <SiluetaEdificioSVG frame={frame} yOffset={-120} scale={0.62} />
            <rect x="0" y="1060" width="1080" height="860" fill="#090D0E" />
          </svg>
          <div style={{ position: 'absolute', top: 680, left: 0, right: 0, display: 'flex', justifyContent: 'center' }}>
            <div
              style={{
                width: 440,
                height: 440,
                borderRadius: 999,
                backgroundColor: props.colorCartelCrema,
                border: `10px solid ${props.colorPalabraActiva}`,
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                justifyContent: 'center',
                textAlign: 'center',
                padding: 28,
                boxShadow: '0 24px 60px rgba(0,0,0,0.72)',
              }}
            >
              {props.logoSrc ? (
                <Img src={resolveSrc(props.logoSrc)} style={{ width: 280, height: 280, objectFit: 'contain', borderRadius: 999 }} />
              ) : (
                <>
                  <div style={{ color: props.colorPalabraActiva, fontSize: 42, fontWeight: 900, fontFamily: 'Georgia, serif' }}>
                    {props.marcaNombre}
                  </div>
                  <div style={{ color: '#241B14', fontSize: 28, fontWeight: 800, marginTop: 12, letterSpacing: 3 }}>
                    {props.marcaSubtitulo}
                  </div>
                </>
              )}
            </div>
          </div>
        </>
      )}

      {escena.mostrarLluvia && <CapaLluvia frame={frame} />}
    </AbsoluteFill>
  );
};

export const CronicaAtmosferica: React.FC<CronicaAtmosfericaProps> = (props) => {
  const { fps } = useVideoConfig();
  let cursor = 0;

  return (
    <AbsoluteFill style={{ backgroundColor: '#0A0D10' }}>
      {props.escenas.map((esc) => {
        const from = cursor;
        const dur = Math.max(Math.round(fps * 1.5), Math.round(esc.duracionSeg * fps));
        cursor += dur;
        return (
          <Sequence key={esc.id} from={from} durationInFrames={dur}>
            <EscenaAtmosfericaRenderer escena={esc} props={props} />
          </Sequence>
        );
      })}
      <CartelSubtitulosTop
        palabras={props.palabras}
        crema={props.colorCartelCrema}
        acento={props.colorPalabraActiva}
      />
      {props.audioVozSrc && <Audio src={resolveSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.14} loop />}
    </AbsoluteFill>
  );
};