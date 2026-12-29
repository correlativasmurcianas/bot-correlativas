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

// =============================================================================
// TIPOS ESTRICTOS (COMPATIBLE CON `npx tsc --noEmit`)
// =============================================================================

export interface PalabraTiempo {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export interface FotoVerificada {
  src: string;
  titulo: string;
  credito: string;
}

export interface PaletaTema {
  fondoPrimario: string;
  fondoPrimarioOscuro: string;
  fondoSecundario: string;
  fondoSecundarioOscuro: string;
  crema: string;
  dorado: string;
  pildoraOscura: string;
  tintaOscura: string;
  tunicaHex: string;
  acentoCofradiaHex: string;
  esSilencio?: boolean;
}

export type TipoEscenaIlustrada =
  | 'hook_objeto'
  | 'lugar_epoca'
  | 'prensa_recorte'
  | 'personaje_ilustrado'
  | 'polaroid_abanico'
  | 'galeria_museo'
  | 'comparativa_ayer_hoy'
  | 'procesion_murcia'
  | 'cierre_cta';

export interface EscenaIlustrada {
  id: string;
  tipo: TipoEscenaIlustrada;
  duracionSeg: number;
  usarFondoSecundario?: boolean;
  etiquetaPildora?: string;
  tituloLinea1?: string;
  tituloLinea2?: string;
  subtitulo?: string;
  etiquetaRigor?: string;
  // Para lugar_epoca / procesion_murcia
  anioTexto?: string;
  lugarTexto?: string;
  imagenFondoSrc?: string;
  mostrarTrono?: boolean;
  ritmoPasoHz?: number;
  mostrarLluvia?: boolean;
  // Para prensa_recorte
  cabeceraDiario?: string;
  fechaDiario?: string;
  titularDiario?: string;
  imagenFacsimilSrc?: string;
  // Para personaje_ilustrado / caja
  imagenIlustradaSrc?: string;
  etiquetaCaja?: string;
  subEtiquetaCaja?: string;
  // Para polaroid_abanico / galeria_museo
  fotos?: FotoVerificada[];
  // Para comparativa_ayer_hoy
  etiquetaIzq?: string;
  etiquetaDer?: string;
  etiquetaCentro?: string;
  // Para cierre_cta
  fuentes?: string[];
}

export interface HistoriaIlustradaProps {
  serieEtiqueta: string;
  numeroEpisodio: string;
  marcaPie: string;
  cofradiaKey: string;
  paleta: PaletaTema;
  escenas: EscenaIlustrada[];
  palabras: PalabraTiempo[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
  estiloSubtitulo?: 'karaoke_inferior' | 'seleccion_superior';
}

export const PALETA_DEFAULT_SALZILLO: PaletaTema = {
  fondoPrimario: '#6B4235',
  fondoPrimarioOscuro: '#3E221A',
  fondoSecundario: '#264852',
  fondoSecundarioOscuro: '#13262C',
  crema: '#F5E7C4',
  dorado: '#E8BC5A',
  pildoraOscura: '#2A1D23',
  tintaOscura: '#2A1A15',
  tunicaHex: '#B81D24',
  acentoCofradiaHex: '#D8B362',
  esSilencio: false,
};

export const PROPS_DEMO_HISTORIA_ILUSTRADA: HistoriaIlustradaProps = {
  serieEtiqueta: 'HISTORIAS COFRADES',
  numeroEpisodio: '01',
  marcaPie: 'ESTAMPAS DE LA PASIÓN',
  cofradiaKey: 'jesus',
  paleta: {
    fondoPrimario: '#5A3A73',
    fondoPrimarioOscuro: '#2D1A3E',
    fondoSecundario: '#243C4A',
    fondoSecundarioOscuro: '#12202A',
    crema: '#F5E7C4',
    dorado: '#EAC15A',
    pildoraOscura: '#261833',
    tintaOscura: '#23152E',
    tunicaHex: '#4B2668',
    acentoCofradiaHex: '#D4B062',
    esSilencio: false,
  },
  escenas: [
    {
      id: 'hook',
      tipo: 'hook_objeto',
      duracionSeg: 4.5,
      tituloLinea1: 'UNA CAJA',
      tituloLinea2: 'DE SALZILLOS',
      etiquetaCaja: 'SALZILLO',
      subEtiquetaCaja: 'CARAMELOS',
    },
    {
      id: 'lugar',
      tipo: 'lugar_epoca',
      duracionSeg: 3.5,
      anioTexto: '1912',
      lugarTexto: 'MURCIA',
    },
    {
      id: 'prensa',
      tipo: 'prensa_recorte',
      duracionSeg: 3.5,
      etiquetaPildora: 'UN RECORTE DEL PASADO',
      cabeceraDiario: 'EL TIEMPO',
      fechaDiario: 'MURCIA · 3 DE ABRIL DE 1912',
      titularDiario: 'LOS CARAMELOS DE SALZILLO',
      etiquetaRigor: 'RECREACIÓN ILUSTRADA',
    },
    {
      id: 'confitero',
      tipo: 'personaje_ilustrado',
      duracionSeg: 3.5,
      etiquetaPildora: 'JUAN BAUTISTA ALONSO',
      etiquetaRigor: 'Recreación ilustrada',
    },
    {
      id: 'procesion',
      tipo: 'procesion_murcia',
      duracionSeg: 5.0,
      usarFondoSecundario: true,
      anioTexto: '1912',
      lugarTexto: 'Iglesia de Jesús · Murcia',
      mostrarTrono: true,
      ritmoPasoHz: 0.65,
    },
    {
      id: 'cierre',
      tipo: 'cierre_cta',
      duracionSeg: 4.0,
      usarFondoSecundario: true,
      tituloLinea1: '¿TÚ LA HABRÍAS',
      tituloLinea2: 'GUARDADO?',
      etiquetaCaja: 'SALZILLO',
      subEtiquetaCaja: 'CARAMELOS',
      fuentes: ['Fuente: El Tiempo · 3/4/1912', 'Revista Nazarenos, n.º 8 (2005)'],
    },
  ],
  palabras: [
    { texto: '¿Sabías', inicioSeg: 0.1, finSeg: 0.55 },
    { texto: 'que', inicioSeg: 0.55, finSeg: 0.72 },
    { texto: 'hace', inicioSeg: 0.72, finSeg: 0.98 },
    { texto: 'más', inicioSeg: 0.98, finSeg: 1.2 },
    { texto: 'de', inicioSeg: 1.2, finSeg: 1.35 },
    { texto: 'cien', inicioSeg: 1.35, finSeg: 1.65 },
    { texto: 'años', inicioSeg: 1.65, finSeg: 2.0 },
    { texto: 'los', inicioSeg: 2.0, finSeg: 2.2 },
    { texto: 'salzillos', inicioSeg: 2.2, finSeg: 2.7 },
    { texto: 'cabían', inicioSeg: 2.7, finSeg: 3.1 },
    { texto: 'en', inicioSeg: 3.1, finSeg: 3.25 },
    { texto: 'una', inicioSeg: 3.25, finSeg: 3.45 },
    { texto: 'caja', inicioSeg: 3.45, finSeg: 3.78 },
    { texto: 'de', inicioSeg: 3.78, finSeg: 3.92 },
    { texto: 'caramelos?', inicioSeg: 3.92, finSeg: 4.4 },
  ],
};

// =============================================================================
// HELPERS
// =============================================================================

const resolveSrc = (src?: string): string => {
  if (!src) return '';
  const trimmed = src.trim();
  if (
    trimmed.startsWith('http://') ||
    trimmed.startsWith('https://') ||
    trimmed.startsWith('data:')
  ) {
    return trimmed;
  }
  return staticFile(trimmed.replace(/^\/+/, ''));
};

export const calcularFramesHistoriaIlustrada = (
  escenas: EscenaIlustrada[],
  fps = 30,
): number => {
  const totalSeg = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(totalSeg * fps));
};

// =============================================================================
// FONDOS, DESTELLOS Y MARCO DE MARCA
// =============================================================================

const FondoRadial: React.FC<{
  paleta: PaletaTema;
  secundario?: boolean;
  mostrarAnillos?: boolean;
  mostrarLluvia?: boolean;
}> = ({ paleta, secundario = false, mostrarAnillos = true, mostrarLluvia = false }) => {
  const frame = useCurrentFrame();
  const c1 = secundario ? paleta.fondoSecundario : paleta.fondoPrimario;
  const c2 = secundario ? paleta.fondoSecundarioOscuro : paleta.fondoPrimarioOscuro;
  const rot = frame * 0.08;

  const chispas = [
    { x: 165, y: 540, s: 22, phase: 0 },
    { x: 925, y: 490, s: 28, phase: 18 },
    { x: 195, y: 1090, s: 18, phase: 33 },
    { x: 895, y: 1020, s: 20, phase: 49 },
    { x: 540, y: 315, s: 14, phase: 10 },
  ];

  return (
    <AbsoluteFill
      style={{
        background: `radial-gradient(circle at 50% 44%, ${c1} 0%, ${c2} 92%)`,
        overflow: 'hidden',
      }}
    >
      {mostrarAnillos && (
        <svg
          width="1080"
          height="1920"
          viewBox="0 0 1080 1920"
          style={{ position: 'absolute', inset: 0 }}
        >
          {/* Rayos suaves de fondo */}
          <g transform={`translate(540 840) rotate(${rot})`} opacity={0.07}>
            {Array.from({ length: 16 }).map((_, i) => (
              <polygon
                key={i}
                points="0,0 -48,-950 48,-950"
                fill={paleta.crema}
                transform={`rotate(${i * 22.5})`}
              />
            ))}
          </g>
          {/* Anillos concéntricos */}
          <circle
            cx="540"
            cy="840"
            r="350"
            fill="none"
            stroke={paleta.crema}
            strokeWidth="2.5"
            strokeOpacity="0.16"
          />
          <circle
            cx="540"
            cy="840"
            r="435"
            fill="none"
            stroke={paleta.dorado}
            strokeWidth="2"
            strokeDasharray="10 14"
            strokeOpacity="0.22"
          />
          <circle
            cx="540"
            cy="840"
            r="530"
            fill="none"
            stroke={paleta.crema}
            strokeWidth="1.5"
            strokeOpacity="0.08"
          />
          {/* Destellos 4 puntas */}
          {chispas.map((ch, idx) => {
            const twinkle = 0.45 + 0.55 * Math.abs(Math.sin((frame + ch.phase) / 16));
            const s = ch.s * (0.75 + 0.35 * twinkle);
            return (
              <g
                key={idx}
                transform={`translate(${ch.x} ${ch.y}) scale(${s / 24})`}
                opacity={twinkle * 0.92}
              >
                <path
                  d="M0,-24 L5,-5 L24,0 L5,5 L0,24 L-5,5 L-24,0 L-5,-5 Z"
                  fill={idx % 2 === 0 ? paleta.dorado : paleta.crema}
                />
              </g>
            );
          })}
        </svg>
      )}

      {mostrarLluvia && (
        <svg
          width="1080"
          height="1920"
          viewBox="0 0 1080 1920"
          style={{ position: 'absolute', inset: 0, opacity: 0.28 }}
        >
          {Array.from({ length: 42 }).map((_, i) => {
            const x = ((i * 97) % 1160) - 40;
            const speed = 38 + (i % 5) * 9;
            const y = ((frame * speed + i * 131) % 2100) - 180;
            return (
              <line
                key={i}
                x1={x}
                y1={y}
                x2={x - 16}
                y2={y + 78}
                stroke={paleta.crema}
                strokeWidth="2"
                strokeLinecap="round"
              />
            );
          })}
        </svg>
      )}
    </AbsoluteFill>
  );
};

const MarcoMarca: React.FC<{
  serieEtiqueta: string;
  numeroEpisodio: string;
  marcaPie: string;
  paleta: PaletaTema;
}> = ({ serieEtiqueta, numeroEpisodio, marcaPie, paleta }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const progreso = interpolate(frame, [0, Math.max(1, durationInFrames - 1)], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  return (
    <AbsoluteFill style={{ pointerEvents: 'none' }}>
      {/* Píldora superior izquierda */}
      <div
        style={{
          position: 'absolute',
          top: 94,
          left: 64,
          display: 'flex',
          flexDirection: 'column',
          gap: 10,
        }}
      >
        <div
          style={{
            backgroundColor: paleta.pildoraOscura,
            border: `2px solid ${paleta.dorado}88`,
            color: paleta.crema,
            padding: '10px 26px',
            borderRadius: 999,
            fontSize: 22,
            fontWeight: 700,
            letterSpacing: '0.12em',
            fontFamily: 'system-ui, -apple-system, sans-serif',
            boxShadow: '0 6px 18px rgba(0,0,0,0.28)',
          }}
        >
          {serieEtiqueta}
        </div>
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 12,
            paddingLeft: 8,
            color: paleta.dorado,
            fontSize: 26,
            fontWeight: 800,
            fontFamily: 'system-ui, -apple-system, sans-serif',
          }}
        >
          <span>{numeroEpisodio}</span>
          <div style={{ width: 68, height: 3, backgroundColor: paleta.dorado }} />
        </div>
      </div>

      {/* Barra de progreso inferior + sello */}
      <div
        style={{
          position: 'absolute',
          bottom: 138,
          left: 68,
          right: 68,
        }}
      >
        <div
          style={{
            width: '100%',
            height: 6,
            borderRadius: 999,
            backgroundColor: `${paleta.crema}30`,
            overflow: 'hidden',
          }}
        >
          <div
            style={{
              width: `${progreso * 100}%`,
              height: '100%',
              borderRadius: 999,
              backgroundColor: paleta.dorado,
            }}
          />
        </div>
        <div
          style={{
            marginTop: 18,
            color: paleta.crema,
            fontSize: 20,
            fontWeight: 700,
            letterSpacing: '0.14em',
            opacity: 0.9,
            fontFamily: 'system-ui, -apple-system, sans-serif',
          }}
        >
          {marcaPie}
        </div>
      </div>
    </AbsoluteFill>
  );
};

// =============================================================================
// KIT SVG MURCIANO REUTILIZABLE (CAJA, TORRE, PERIÓDICO, NAZARENO, TRONO)
// =============================================================================

const CajaSalzilloSVG: React.FC<{
  paleta: PaletaTema;
  etiqueta?: string;
  subEtiqueta?: string;
  scale?: number;
}> = ({ paleta, etiqueta = 'SALZILLO', subEtiqueta = 'CARAMELOS', scale = 1 }) => (
  <svg
    width={720 * scale}
    height={460 * scale}
    viewBox="0 0 720 460"
    style={{ overflow: 'visible', filter: 'drop-shadow(0 24px 32px rgba(0,0,0,0.42))' }}
  >
    {/* Tapa abierta */}
    <g transform="rotate(-1.2 360 190)">
      <rect
        x="110"
        y="28"
        width="500"
        height="185"
        rx="14"
        fill={paleta.tunicaHex}
        stroke={paleta.tintaOscura}
        strokeWidth="7"
      />
      <rect
        x="128"
        y="46"
        width="464"
        height="149"
        rx="8"
        fill={paleta.crema}
        stroke={paleta.dorado}
        strokeWidth="5"
      />
      {/* Mini estampas de pasos en la tapa */}
      <g transform="translate(152 68)">
        <rect x="0" y="0" width="90" height="106" rx="6" fill={paleta.pildoraOscura} stroke={paleta.dorado} strokeWidth="3" />
        <path d="M22,90 L45,22 L68,90 Z" fill={paleta.dorado} opacity="0.88" />
        <circle cx="45" cy="24" r="7" fill={paleta.crema} />
      </g>
      <g transform="translate(478 68)">
        <rect x="0" y="0" width="90" height="106" rx="6" fill={paleta.pildoraOscura} stroke={paleta.dorado} strokeWidth="3" />
        <path d="M18,90 L30,44 L60,44 L72,90 Z" fill={paleta.acentoCofradiaHex} />
        <circle cx="45" cy="34" r="10" fill={paleta.crema} />
      </g>
      <text
        x="360"
        y="112"
        textAnchor="middle"
        fill={paleta.tintaOscura}
        fontSize="44"
        fontWeight="900"
        fontFamily="Georgia, serif"
        letterSpacing="2"
      >
        {etiqueta}
      </text>
      <text
        x="360"
        y="152"
        textAnchor="middle"
        fill={paleta.tunicaHex}
        fontSize="24"
        fontWeight="800"
        fontFamily="system-ui, sans-serif"
        letterSpacing="4"
      >
        {subEtiqueta}
      </text>
    </g>

    {/* Interior de la caja */}
    <polygon
      points="95,215 625,215 588,315 132,315"
      fill="#F3D8A8"
      stroke={paleta.tintaOscura}
      strokeWidth="7"
      strokeLinejoin="round"
    />

    {/* Caramelos envueltos */}
    {[
      { x: 205, y: 266, r: -20, col: '#D44A3D' },
      { x: 285, y: 262, r: 16, col: '#2E6E75' },
      { x: 365, y: 260, r: -8, col: '#E8BC5A' },
      { x: 445, y: 266, r: 22, col: paleta.tunicaHex },
      { x: 515, y: 262, r: -14, col: '#1D4D6B' },
    ].map((c, idx) => (
      <g key={idx} transform={`translate(${c.x} ${c.y}) rotate(${c.r})`}>
        <polygon points="-44,-14 -18,0 -44,14" fill={c.col} stroke={paleta.tintaOscura} strokeWidth="4" />
        <polygon points="44,-14 18,0 44,14" fill={c.col} stroke={paleta.tintaOscura} strokeWidth="4" />
        <ellipse cx="0" cy="0" rx="22" ry="16" fill={c.col} stroke={paleta.tintaOscura} strokeWidth="4" />
        <ellipse cx="-6" cy="-5" rx="7" ry="4" fill="#FFFFFF" opacity="0.35" />
      </g>
    ))}

    {/* Frente de la caja */}
    <polygon
      points="126,306 594,306 594,418 126,418"
      fill={paleta.tunicaHex}
      stroke={paleta.tintaOscura}
      strokeWidth="7"
      strokeLinejoin="round"
    />
    <rect
      x="148"
      y="324"
      width="424"
      height="76"
      rx="6"
      fill="none"
      stroke={paleta.dorado}
      strokeWidth="4"
    />
    <text
      x="360"
      y="374"
      textAnchor="middle"
      fill={paleta.crema}
      fontSize="36"
      fontWeight="800"
      fontFamily="Georgia, serif"
      letterSpacing="5"
    >
      {subEtiqueta}
    </text>
  </svg>
);

/**
 * Nazareno murciano auténtico (capuz cónico, túnica corta, enaguas blancas plisadas,
 * cíngulo, medias de repizco y esparteñas + cirio con llama orgánica).
 */
const NazarenoMurcianoSVG: React.FC<{
  x: number;
  y: number;
  scale?: number;
  tunicaHex: string;
  acentoHex: string;
  frame: number;
  fase?: number;
  ritmoHz?: number;
  conCirio?: boolean;
  esEstante?: boolean;
}> = ({
  x,
  y,
  scale = 1,
  tunicaHex,
  acentoHex,
  frame,
  fase = 0,
  ritmoHz = 0.65,
  conCirio = true,
  esEstante = false,
}) => {
  const t = (frame / 30) * Math.PI * 2 * ritmoHz + fase;
  const bobY = Math.sin(t) * 6;
  const swayDeg = Math.sin(t * 0.5) * 2.2;
  const llamaFlicker = 0.85 + 0.25 * Math.sin(frame * 0.45 + fase * 3);

  return (
    <g transform={`translate(${x} ${y + bobY}) rotate(${swayDeg}) scale(${scale})`}>
      {/* Esparteñas y medias blancas de repizco */}
      <rect x="-26" y="138" width="16" height="58" rx="4" fill="#F4F1EA" stroke="#1E1410" strokeWidth="3" />
      <rect x="10" y="138" width="16" height="58" rx="4" fill="#F4F1EA" stroke="#1E1410" strokeWidth="3" />
      {/* Ligas / cintas */}
      <line x1="-26" y1="158" x2="-10" y2="158" stroke="#1E1410" strokeWidth="3" />
      <line x1="10" y1="158" x2="26" y2="158" stroke="#1E1410" strokeWidth="3" />
      {/* Esparteñas */}
      <ellipse cx="-18" cy="198" rx="14" ry="7" fill="#C9AA78" stroke="#1E1410" strokeWidth="3" />
      <ellipse cx="18" cy="198" rx="14" ry="7" fill="#C9AA78" stroke="#1E1410" strokeWidth="3" />

      {/* Enaguas blancas plisadas (bajo la túnica corta) */}
      <polygon
        points="-42,102 42,102 48,144 -48,144"
        fill="#F7F4EE"
        stroke="#1E1410"
        strokeWidth="3.5"
        strokeLinejoin="round"
      />
      {[-28, -14, 0, 14, 28].map((px) => (
        <line
          key={px}
          x1={px}
          y1="104"
          x2={px * 1.12}
          y2="142"
          stroke="#C8C1B4"
          strokeWidth="2"
        />
      ))}

      {/* Túnica corta + sená */}
      <path
        d="M-38,20 Q-48,55 -52,110 L52,110 Q48,55 38,20 Z"
        fill={tunicaHex}
        stroke="#1E1410"
        strokeWidth="4"
        strokeLinejoin="round"
      />
      {/* Cíngulo */}
      <rect x="-46" y="74" width="92" height="11" rx="5" fill={acentoHex} stroke="#1E1410" strokeWidth="2.5" />
      <line x1="8" y1="84" x2="14" y2="128" stroke={acentoHex} strokeWidth="6" strokeLinecap="round" />

      {/* Capuz cónico tradicional murciano */}
      <path
        d="M0,-118 L-28,26 L28,26 Z"
        fill={tunicaHex}
        stroke="#1E1410"
        strokeWidth="4"
        strokeLinejoin="round"
      />
      {/* Antifaz / ojos discretos */}
      <ellipse cx="-8" cy="-14" rx="4.2" ry="2.6" fill="#1A120E" />
      <ellipse cx="8" cy="-14" rx="4.2" ry="2.6" fill="#1A120E" />

      {/* Estante (vara con horqueta) si es portador */}
      {esEstante && (
        <g transform="translate(-52 -42)">
          <line x1="0" y1="0" x2="0" y2="240" stroke="#7A4C2C" strokeWidth="9" strokeLinecap="round" />
          <path d="M-12,-14 Q0,6 12,-14" fill="none" stroke="#7A4C2C" strokeWidth="7" strokeLinecap="round" />
        </g>
      )}

      {/* Cirio encendido */}
      {conCirio && !esEstante && (
        <g transform="translate(52 -16)">
          <line x1="0" y1="18" x2="0" y2="152" stroke="#F4EBD6" strokeWidth="9" strokeLinecap="round" />
          <circle cx="0" cy="4" r={26 * llamaFlicker} fill="#FFCC55" opacity="0.24" />
          <ellipse cx="0" cy="6" rx={5.5 * llamaFlicker} ry={13 * llamaFlicker} fill="#FFE27A" />
          <ellipse cx="0" cy="9" rx={2.5} ry={6} fill="#FFFFFF" />
        </g>
      )}
    </g>
  );
};

// =============================================================================
// SUBTÍTULOS KARAOKE (PALABRA ACTIVA DORADA / MODO SELECCIÓN)
// =============================================================================

const SubtitulosSincronizados: React.FC<{
  palabras: PalabraTiempo[];
  paleta: PaletaTema;
  estilo: 'karaoke_inferior' | 'seleccion_superior';
}> = ({ palabras, paleta, estilo }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const tActual = frame / fps;

  if (!palabras.length) return null;

  const CHUNK_SIZE = 4;
  let activeIdx = palabras.findIndex((p) => tActual >= p.inicioSeg && tActual <= p.finSeg);
  if (activeIdx === -1) {
    // Mantener visible el último bloque mientras dura la pausa corta
    const prevIdx = palabras.reduce((acc, p, idx) => (tActual >= p.inicioSeg ? idx : acc), -1);
    if (prevIdx === -1) return null;
    if (tActual - palabras[prevIdx].finSeg > 1.2) return null;
    activeIdx = prevIdx;
  }

  const chunkStart = Math.floor(activeIdx / CHUNK_SIZE) * CHUNK_SIZE;
  const bloque = palabras.slice(chunkStart, chunkStart + CHUNK_SIZE);

  if (estilo === 'seleccion_superior') {
    return (
      <div
        style={{
          position: 'absolute',
          top: 235,
          left: 82,
          right: 82,
          display: 'flex',
          flexWrap: 'wrap',
          justifyContent: 'center',
          gap: '10px 14px',
          pointerEvents: 'none',
        }}
      >
        {bloque.map((p, i) => {
          const isAct = chunkStart + i === activeIdx;
          return (
            <span
              key={`${chunkStart}-${i}`}
              style={{
                fontSize: 52,
                fontWeight: 900,
                fontFamily: 'system-ui, -apple-system, sans-serif',
                color: isAct ? '#FFFFFF' : `${paleta.crema}99`,
                padding: isAct ? '4px 14px' : '4px 6px',
                borderRadius: 6,
                backgroundColor: isAct ? '#1C5ED6CC' : 'transparent',
                border: isAct ? '3px solid #9EC3FF' : '3px solid transparent',
                textShadow: '0 4px 14px rgba(0,0,0,0.85)',
              }}
            >
              {p.texto}
            </span>
          );
        })}
      </div>
    );
  }

  return (
    <div
      style={{
        position: 'absolute',
        bottom: 248,
        left: 72,
        right: 72,
        display: 'flex',
        flexWrap: 'wrap',
        justifyContent: 'center',
        alignItems: 'center',
        gap: '6px 16px',
        textAlign: 'center',
        pointerEvents: 'none',
      }}
    >
      {bloque.map((p, i) => {
        const isAct = chunkStart + i === activeIdx;
        return (
          <span
            key={`${chunkStart}-${i}`}
            style={{
              fontSize: 56,
              lineHeight: 1.08,
              fontWeight: 900,
              textTransform: 'uppercase',
              letterSpacing: '0.02em',
              fontFamily: 'system-ui, -apple-system, sans-serif',
              color: isAct ? paleta.dorado : paleta.crema,
              transform: isAct ? 'scale(1.06)' : 'scale(1)',
              transition: 'transform 0.08s ease',
              WebkitTextStroke: '2.5px #1E110C',
              textShadow: '0 7px 0 rgba(20,10,6,0.72), 0 12px 24px rgba(0,0,0,0.48)',
            }}
          >
            {p.texto}
          </span>
        );
      })}
    </div>
  );
};

// =============================================================================
// RENDERIZADORES POR TIPO DE ESCENA
// =============================================================================

const TituloDual: React.FC<{ linea1?: string; linea2?: string; paleta: PaletaTema; top?: number }> = ({
  linea1,
  linea2,
  paleta,
  top = 248,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const pop = spring({ frame, fps, config: { damping: 14, stiffness: 120 } });

  return (
    <div
      style={{
        position: 'absolute',
        top,
        left: 72,
        right: 72,
        textAlign: 'center',
        transform: `translateY(${(1 - pop) * -28}px) scale(${0.92 + 0.08 * pop})`,
        opacity: pop,
      }}
    >
      {linea1 && (
        <div
          style={{
            color: paleta.dorado,
            fontSize: 66,
            fontWeight: 900,
            fontFamily: 'Georgia, serif',
            letterSpacing: '0.04em',
            textShadow: '0 6px 18px rgba(0,0,0,0.42)',
          }}
        >
          {linea1}
        </div>
      )}
      {linea2 && (
        <div
          style={{
            color: paleta.crema,
            fontSize: 62,
            fontWeight: 900,
            fontFamily: 'Georgia, serif',
            letterSpacing: '0.04em',
            marginTop: 4,
            textShadow: '0 6px 18px rgba(0,0,0,0.42)',
          }}
        >
          {linea2}
        </div>
      )}
    </div>
  );
};

const PildoraContexto: React.FC<{ texto?: string; paleta: PaletaTema; top?: number }> = ({
  texto,
  paleta,
  top = 250,
}) => {
  if (!texto) return null;
  return (
    <div
      style={{
        position: 'absolute',
        top,
        left: 0,
        right: 0,
        display: 'flex',
        justifyContent: 'center',
      }}
    >
      <div
        style={{
          backgroundColor: paleta.pildoraOscura,
          border: `3px solid ${paleta.dorado}`,
          color: paleta.crema,
          padding: '14px 40px',
          borderRadius: 999,
          fontSize: 30,
          fontWeight: 800,
          letterSpacing: '0.08em',
          fontFamily: 'system-ui, -apple-system, sans-serif',
          boxShadow: '0 10px 24px rgba(0,0,0,0.34)',
        }}
      >
        {texto}
      </div>
    </div>
  );
};

const EscenaRenderer: React.FC<{
  escena: EscenaIlustrada;
  paleta: PaletaTema;
}> = ({ escena, paleta }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const ent = spring({ frame, fps, config: { damping: 13, stiffness: 115 } });
  const floatY = Math.sin(frame / 14) * 8;
  const fadeInOut = interpolate(
    frame,
    [0, 6, Math.max(7, durationInFrames - 6), Math.max(8, durationInFrames)],
    [0, 1, 1, 0],
    { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' },
  );

  return (
    <AbsoluteFill style={{ opacity: fadeInOut }}>
      <FondoRadial
        paleta={paleta}
        secundario={Boolean(escena.usarFondoSecundario)}
        mostrarAnillos={escena.tipo !== 'procesion_murcia'}
        mostrarLluvia={Boolean(escena.mostrarLluvia)}
      />

      {/* 1) HOOK / CIERRE CON CAJA O ARTEFACTO */}
      {(escena.tipo === 'hook_objeto' || escena.tipo === 'cierre_cta') && (
        <>
          <TituloDual linea1={escena.tituloLinea1} linea2={escena.tituloLinea2} paleta={paleta} />
          <div
            style={{
              position: 'absolute',
              top: 560,
              left: 0,
              right: 0,
              display: 'flex',
              justifyContent: 'center',
              transform: `translateY(${(1 - ent) * 60 + floatY}px) scale(${0.86 + 0.14 * ent})`,
            }}
          >
            {escena.imagenIlustradaSrc ? (
              <Img
                src={resolveSrc(escena.imagenIlustradaSrc)}
                style={{ width: 690, height: 690, objectFit: 'contain' }}
              />
            ) : (
              <CajaSalzilloSVG
                paleta={paleta}
                etiqueta={escena.etiquetaCaja}
                subEtiqueta={escena.subEtiquetaCaja}
                scale={1.08}
              />
            )}
          </div>
          {escena.fuentes && escena.fuentes.length > 0 && (
            <div
              style={{
                position: 'absolute',
                top: 1170,
                left: 80,
                right: 80,
                textAlign: 'center',
                color: `${paleta.crema}DD`,
                fontSize: 24,
                lineHeight: 1.45,
                fontFamily: 'system-ui, -apple-system, sans-serif',
              }}
            >
              {escena.fuentes.map((f, i) => (
                <div key={i}>{f}</div>
              ))}
            </div>
          )}
        </>
      )}

      {/* 2) LUGAR Y ÉPOCA (PLAZA MURCIANA / FOTO REAL + CARTEL AÑO) */}
      {escena.tipo === 'lugar_epoca' && (
        <>
          {escena.imagenFondoSrc ? (
            <Img
              src={resolveSrc(escena.imagenFondoSrc)}
              style={{
                position: 'absolute',
                inset: 0,
                width: '100%',
                height: '100%',
                objectFit: 'cover',
                opacity: 0.55,
                transform: `scale(${1.0 + frame * 0.0012})`,
              }}
            />
          ) : (
            <svg
              width="1080"
              height="1920"
              viewBox="0 0 1080 1920"
              style={{ position: 'absolute', inset: 0 }}
            >
              {/* Sol circular */}
              <circle cx="845" cy="480" r="92" fill={paleta.dorado} opacity="0.92" />
              {/* Suelo adoquinado */}
              <rect x="0" y="1060" width="1080" height="860" fill="#5D514B" />
              {Array.from({ length: 12 }).map((_, i) => (
                <line
                  key={`h-${i}`}
                  x1="0"
                  y1={1060 + i * 74}
                  x2="1080"
                  y2={1060 + i * 74}
                  stroke="#3E3530"
                  strokeWidth="3"
                />
              ))}
              {/* Torre barroca de la Catedral de Murcia */}
              <g transform="translate(410 300)">
                <rect x="0" y="160" width="260" height="600" fill={paleta.crema} stroke={paleta.tintaOscura} strokeWidth="6" />
                <rect x="40" y="60" width="180" height="100" fill="#E3CEAA" stroke={paleta.tintaOscura} strokeWidth="6" />
                <polygon points="130,-40 60,60 200,60" fill={paleta.tunicaHex} stroke={paleta.tintaOscura} strokeWidth="6" />
                <line x1="130" y1="-80" x2="130" y2="-40" stroke={paleta.tintaOscura} strokeWidth="8" />
                <line x1="112" y1="-64" x2="148" y2="-64" stroke={paleta.tintaOscura} strokeWidth="8" />
                <path d="M85,760 L85,595 Q130,545 175,595 L175,760 Z" fill={paleta.tintaOscura} />
                <rect x="92" y="250" width="76" height="106" rx="38" fill={paleta.tintaOscura} />
              </g>
              {/* Casas laterales */}
              <rect x="0" y="690" width="380" height="390" fill="#E6D2AF" stroke={paleta.tintaOscura} strokeWidth="6" />
              <rect x="700" y="640" width="380" height="440" fill="#DEC49B" stroke={paleta.tintaOscura} strokeWidth="6" />
              <polygon points="-20,690 390,690 350,620 0,620" fill="#A04B36" stroke={paleta.tintaOscura} strokeWidth="6" />
              <polygon points="690,640 1100,640 1100,570 730,570" fill="#A04B36" stroke={paleta.tintaOscura} strokeWidth="6" />
            </svg>
          )}
          {/* Cartel año */}
          <div
            style={{
              position: 'absolute',
              top: 390,
              left: 0,
              right: 0,
              display: 'flex',
              justifyContent: 'center',
              transform: `scale(${0.75 + 0.25 * ent})`,
            }}
          >
            <div
              style={{
                backgroundColor: paleta.pildoraOscura,
                border: `5px solid ${paleta.dorado}`,
                borderRadius: 22,
                padding: '18px 66px',
                color: paleta.crema,
                fontSize: 96,
                fontWeight: 900,
                fontFamily: 'Georgia, serif',
                boxShadow: '0 16px 32px rgba(0,0,0,0.45)',
              }}
            >
              {escena.anioTexto || '1912'}
            </div>
          </div>
          {escena.lugarTexto && (
            <PildoraContexto texto={escena.lugarTexto} paleta={paleta} top={1010} />
          )}
        </>
      )}

      {/* 3) RECORTE DE PRENSA / FACSÍMIL */}
      {escena.tipo === 'prensa_recorte' && (
        <>
          <PildoraContexto texto={escena.etiquetaPildora || 'UN RECORTE DEL PASADO'} paleta={paleta} />
          <div
            style={{
              position: 'absolute',
              top: 410,
              left: 0,
              right: 0,
              display: 'flex',
              justifyContent: 'center',
              transform: `translateY(${(1 - ent) * 80}px) rotate(${-3 + Math.sin(frame / 28) * 1.1}deg) scale(${0.88 + 0.12 * ent})`,
            }}
          >
            {escena.imagenFacsimilSrc ? (
              <div
                style={{
                  backgroundColor: paleta.crema,
                  padding: 18,
                  borderRadius: 12,
                  border: `6px solid ${paleta.tintaOscura}`,
                  boxShadow: '0 26px 46px rgba(0,0,0,0.48)',
                }}
              >
                <Img
                  src={resolveSrc(escena.imagenFacsimilSrc)}
                  style={{ width: 690, maxHeight: 820, objectFit: 'contain' }}
                />
              </div>
            ) : (
              <div
                style={{
                  width: 680,
                  backgroundColor: paleta.crema,
                  border: `6px solid ${paleta.tintaOscura}`,
                  borderRadius: 8,
                  padding: '44px 42px',
                  boxShadow: '-22px 26px 0 rgba(20,10,6,0.28), 0 26px 44px rgba(0,0,0,0.45)',
                  color: paleta.tintaOscura,
                  textAlign: 'center',
                }}
              >
                <div style={{ fontSize: 66, fontWeight: 900, fontFamily: 'Georgia, serif', letterSpacing: 3 }}>
                  {escena.cabeceraDiario || 'EL TIEMPO'}
                </div>
                <div
                  style={{
                    borderTop: `3px solid ${paleta.tintaOscura}`,
                    borderBottom: `3px solid ${paleta.tintaOscura}`,
                    margin: '16px 0 24px',
                    padding: '8px 0',
                    fontSize: 22,
                    fontWeight: 700,
                    letterSpacing: 3,
                    fontFamily: 'system-ui, sans-serif',
                  }}
                >
                  {escena.fechaDiario || 'MURCIA · ARCHIVO HISTÓRICO'}
                </div>
                <div style={{ fontSize: 44, fontWeight: 900, fontFamily: 'Georgia, serif', lineHeight: 1.15 }}>
                  {escena.titularDiario || 'CRÓNICA RECUPERADA'}
                </div>
                <div
                  style={{
                    marginTop: 28,
                    height: 220,
                    borderRadius: 6,
                    border: `4px solid ${paleta.tintaOscura}`,
                    backgroundColor: '#DCC9A4',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    fontSize: 26,
                    fontWeight: 700,
                    color: '#5C4430',
                  }}
                >
                  {escena.etiquetaRigor || 'RECREACIÓN ILUSTRADA'}
                </div>
              </div>
            )}
          </div>
        </>
      )}

      {/* 4) PERSONAJE ILUSTRADO (FLUX SCHNELL TRANSPARENTE O SVG BASE) */}
      {escena.tipo === 'personaje_ilustrado' && (
        <>
          <PildoraContexto texto={escena.etiquetaPildora} paleta={paleta} />
          {escena.etiquetaRigor && (
            <div
              style={{
                position: 'absolute',
                top: 340,
                left: 0,
                right: 0,
                textAlign: 'center',
                color: `${paleta.crema}CC`,
                fontSize: 24,
                fontFamily: 'system-ui, sans-serif',
              }}
            >
              {escena.etiquetaRigor}
            </div>
          )}
          <div
            style={{
              position: 'absolute',
              top: 410,
              left: 0,
              right: 0,
              display: 'flex',
              justifyContent: 'center',
              transform: `translateY(${(1 - ent) * 70 + floatY * 0.6}px) scale(${0.86 + 0.14 * ent})`,
            }}
          >
            {escena.imagenIlustradaSrc ? (
              <Img
                src={resolveSrc(escena.imagenIlustradaSrc)}
                style={{
                  width: 780,
                  height: 820,
                  objectFit: 'contain',
                  borderRadius: 24,
                  border: `6px solid ${paleta.tintaOscura}`,
                  backgroundColor: paleta.crema,
                }}
              />
            ) : (
              <svg width="780" height="720" viewBox="0 0 780 720">
                <rect x="30" y="40" width="720" height="580" rx="22" fill="#8C5D42" stroke={paleta.tintaOscura} strokeWidth="7" />
                {[120, 300, 480].map((sy, row) => (
                  <g key={row}>
                    <rect x="56" y={sy + 95} width="668" height="16" fill="#4A2E20" />
                    {[120, 270, 510, 660].map((jx, col) => (
                      <g key={col} transform={`translate(${jx} ${sy})`}>
                        <rect x="-32" y="18" width="64" height="78" rx="12" fill={paleta.crema} opacity="0.88" stroke={paleta.tintaOscura} strokeWidth="4" />
                        <rect x="-24" y="6" width="48" height="16" rx="4" fill={paleta.dorado} stroke={paleta.tintaOscura} strokeWidth="4" />
                      </g>
                    ))}
                  </g>
                ))}
                {/* Personaje confitero/artesano plano */}
                <g transform="translate(390 360)">
                  <rect x="-82" y="34" width="164" height="220" rx="34" fill={paleta.crema} stroke={paleta.tintaOscura} strokeWidth="6" />
                  <circle cx="0" cy="-36" r="68" fill="#F0C6A0" stroke={paleta.tintaOscura} strokeWidth="6" />
                  <path d="M-66,-86 Q-80,-168 0,-172 Q80,-168 66,-86 Z" fill="#FFFFFF" stroke={paleta.tintaOscura} strokeWidth="6" />
                  <circle cx="-22" cy="-38" r="6" fill={paleta.tintaOscura} />
                  <circle cx="22" cy="-38" r="6" fill={paleta.tintaOscura} />
                  <path d="M-28,-10 Q0,14 28,-10" fill="none" stroke={paleta.tintaOscura} strokeWidth="6" strokeLinecap="round" />
                </g>
                <rect x="6" y="600" width="768" height="90" rx="16" fill="#B5845E" stroke={paleta.tintaOscura} strokeWidth="7" />
              </svg>
            )}
          </div>
        </>
      )}

      {/* 5) POLAROID ABANICO (HÍBRIDO CAJA + FOTOS REALES CC0) */}
      {escena.tipo === 'polaroid_abanico' && (
        <>
          <TituloDual linea1={escena.tituloLinea1} linea2={escena.tituloLinea2} paleta={paleta} />
          <div style={{ position: 'absolute', top: 680, left: 0, right: 0, display: 'flex', justifyContent: 'center' }}>
            <CajaSalzilloSVG paleta={paleta} etiqueta={escena.etiquetaCaja} subEtiqueta={escena.subEtiquetaCaja} scale={0.95} />
          </div>
          {(escena.fotos || []).slice(0, 3).map((foto, idx) => {
            const p = spring({ frame: Math.max(0, frame - idx * 8), fps, config: { damping: 12, stiffness: 120 } });
            const xs = [130, 415, 695];
            const rots = [-12, 1, 11];
            return (
              <div
                key={idx}
                style={{
                  position: 'absolute',
                  left: xs[idx],
                  top: 525 + (1 - p) * 210,
                  width: 260,
                  backgroundColor: '#FFFFFF',
                  padding: '12px 12px 34px',
                  borderRadius: 6,
                  boxShadow: '0 22px 38px rgba(0,0,0,0.45)',
                  transform: `rotate(${rots[idx]}deg) scale(${0.7 + 0.3 * p})`,
                  opacity: p,
                }}
              >
                <Img
                  src={resolveSrc(foto.src)}
                  style={{ width: 236, height: 220, objectFit: 'cover', borderRadius: 2 }}
                />
              </div>
            );
          })}
          {escena.etiquetaRigor && (
            <div
              style={{
                position: 'absolute',
                top: 1140,
                left: 80,
                right: 80,
                textAlign: 'center',
                color: `${paleta.crema}DD`,
                fontSize: 22,
                fontFamily: 'system-ui, sans-serif',
              }}
            >
              {escena.etiquetaRigor}
            </div>
          )}
        </>
      )}

      {/* 6) GALERÍA DE MUSEO (ROTA TODAS LAS FOTOS REALES SIN OMITIR NINGUNA) */}
      {escena.tipo === 'galeria_museo' && (() => {
        const lista = escena.fotos && escena.fotos.length > 0 ? escena.fotos : [];
        const stepFrames = Math.max(1, Math.floor(durationInFrames / Math.max(1, lista.length)));
        const idxAct = Math.min(Math.max(0, lista.length - 1), Math.floor(frame / stepFrames));
        const foto = lista[idxAct];
        if (!foto) return null;
        const localF = frame - idxAct * stepFrames;
        const zoom = 1.0 + Math.min(0.06, localF * 0.0009);
        return (
          <>
            <div style={{ position: 'absolute', top: 260, left: 64, right: 64, textAlign: 'center' }}>
              <div style={{ color: paleta.dorado, fontSize: 38, fontWeight: 900, fontFamily: 'Georgia, serif', letterSpacing: 2 }}>
                {escena.tituloLinea1 || 'OBRAS DOCUMENTADAS'}
              </div>
              {escena.subtitulo && (
                <div style={{ color: paleta.crema, fontSize: 24, marginTop: 10, fontFamily: 'system-ui, sans-serif' }}>
                  {escena.subtitulo}
                </div>
              )}
            </div>
            <div
              style={{
                position: 'absolute',
                top: 405,
                left: 72,
                right: 72,
                backgroundColor: paleta.crema,
                padding: 18,
                borderRadius: 12,
                border: `5px solid ${paleta.dorado}`,
                boxShadow: '0 24px 48px rgba(0,0,0,0.48)',
              }}
            >
              <div style={{ width: '100%', height: 690, overflow: 'hidden', borderRadius: 6, backgroundColor: '#16110E' }}>
                <Img
                  src={resolveSrc(foto.src)}
                  style={{ width: '100%', height: '100%', objectFit: 'cover', transform: `scale(${zoom})` }}
                />
              </div>
              <div
                style={{
                  marginTop: 16,
                  backgroundColor: paleta.pildoraOscura,
                  color: paleta.crema,
                  padding: '14px 28px',
                  borderRadius: 999,
                  textAlign: 'center',
                  fontSize: 32,
                  fontWeight: 800,
                  fontFamily: 'Georgia, serif',
                }}
              >
                {foto.titulo}
              </div>
            </div>
            <div
              style={{
                position: 'absolute',
                top: 1225,
                left: 80,
                right: 80,
                textAlign: 'center',
                color: `${paleta.crema}CC`,
                fontSize: 21,
                fontFamily: 'system-ui, sans-serif',
              }}
            >
              {foto.credito}
            </div>
          </>
        );
      })()}

      {/* 7) COMPARATIVA AYER -> HOY */}
      {escena.tipo === 'comparativa_ayer_hoy' && (
        <>
          <div style={{ position: 'absolute', top: 340, left: 0, right: 0, display: 'flex', justifyContent: 'space-around' }}>
            <span style={{ color: paleta.dorado, fontSize: 48, fontWeight: 900, fontFamily: 'Georgia, serif' }}>
              {escena.etiquetaIzq || 'AYER'}
            </span>
            <span style={{ color: paleta.crema, fontSize: 48, fontWeight: 900, fontFamily: 'Georgia, serif' }}>
              {escena.etiquetaDer || 'HOY'}
            </span>
          </div>
          <div
            style={{
              position: 'absolute',
              top: 560,
              left: 56,
              right: 56,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
            }}
          >
            <div style={{ transform: `scale(${0.86 + 0.14 * ent})` }}>
              <CajaSalzilloSVG paleta={paleta} etiqueta={escena.etiquetaCaja} subEtiqueta={escena.subEtiquetaCaja} scale={0.58} />
            </div>
            <svg width="110" height="80" viewBox="0 0 110 80" style={{ opacity: ent }}>
              <line x1="8" y1="40" x2="88" y2="40" stroke={paleta.dorado} strokeWidth="9" strokeLinecap="round" />
              <polyline points="68,18 94,40 68,62" fill="none" stroke={paleta.dorado} strokeWidth="9" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            <div
              style={{
                width: 400,
                height: 310,
                backgroundColor: paleta.crema,
                border: `6px solid ${paleta.tintaOscura}`,
                borderRadius: 10,
                display: 'grid',
                gridTemplateColumns: '1fr 1fr 1fr',
                gap: 10,
                padding: 16,
                boxShadow: '0 18px 34px rgba(0,0,0,0.4)',
                transform: `scale(${0.86 + 0.14 * ent})`,
              }}
            >
              {Array.from({ length: 6 }).map((_, idx) => (
                <div
                  key={idx}
                  style={{
                    borderRadius: 6,
                    backgroundColor: paleta.pildoraOscura,
                    border: `2px solid ${paleta.dorado}`,
                  }}
                />
              ))}
            </div>
          </div>
          {escena.etiquetaCentro && (
            <PildoraContexto texto={escena.etiquetaCentro} paleta={paleta} top={1040} />
          )}
        </>
      )}

      {/* 8) PROCESIÓN MURCIANA AUTÉNTICA (FACHADA + PUERTA DORADA + NAZARENOS / TRONO) */}
      {escena.tipo === 'procesion_murcia' && (() => {
        const puertaOpen = interpolate(frame, [0, 38], [0, 1], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
        const ritmo = escena.ritmoPasoHz ?? (paleta.esSilencio ? 0.48 : 0.72);
        const tronoSway = Math.sin((frame / 30) * Math.PI * 2 * ritmo) * 5;
        return (
          <>
            {escena.imagenFondoSrc && (
              <Img
                src={resolveSrc(escena.imagenFondoSrc)}
                style={{
                  position: 'absolute',
                  inset: 0,
                  width: '100%',
                  height: '100%',
                  objectFit: 'cover',
                  opacity: 0.48,
                }}
              />
            )}
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              {/* Arco dorado que se abre */}
              <g transform="translate(365 560)">
                <path
                  d={`M ${175 - puertaOpen * 165},650 L ${175 - puertaOpen * 165},180 Q 175,${-10} ${175 + puertaOpen * 165},180 L ${175 + puertaOpen * 165},650 Z`}
                  fill="#F5C453"
                  opacity={0.78 * puertaOpen}
                />
              </g>
              {/* Fila de nazarenos murcianos auténticos */}
              <NazarenoMurcianoSVG
                x={200}
                y={1040}
                scale={0.92}
                tunicaHex={paleta.tunicaHex}
                acentoHex={paleta.acentoCofradiaHex}
                frame={frame}
                fase={0}
                ritmoHz={ritmo}
              />
              <NazarenoMurcianoSVG
                x={880}
                y={1040}
                scale={0.92}
                tunicaHex={paleta.tunicaHex}
                acentoHex={paleta.acentoCofradiaHex}
                frame={frame}
                fase={1.6}
                ritmoHz={ritmo}
              />
              {escena.mostrarTrono && (
                <g transform={`translate(0 ${tronoSway})`}>
                  {/* Tarima / varas del trono murciano apoyadas en estantes */}
                  <rect x="275" y="965" width="530" height="46" rx="8" fill="#6E3B1D" stroke="#221208" strokeWidth="5" />
                  <rect x="295" y="975" width="490" height="26" rx="4" fill="none" stroke={paleta.dorado} strokeWidth="3" />
                  <NazarenoMurcianoSVG
                    x={350}
                    y={1095}
                    scale={0.86}
                    tunicaHex={paleta.tunicaHex}
                    acentoHex={paleta.acentoCofradiaHex}
                    frame={frame}
                    fase={0.4}
                    ritmoHz={ritmo}
                    esEstante
                  />
                  <NazarenoMurcianoSVG
                    x={540}
                    y={1095}
                    scale={0.86}
                    tunicaHex={paleta.tunicaHex}
                    acentoHex={paleta.acentoCofradiaHex}
                    frame={frame}
                    fase={0.4}
                    ritmoHz={ritmo}
                    esEstante
                  />
                  <NazarenoMurcianoSVG
                    x={730}
                    y={1095}
                    scale={0.86}
                    tunicaHex={paleta.tunicaHex}
                    acentoHex={paleta.acentoCofradiaHex}
                    frame={frame}
                    fase={0.4}
                    ritmoHz={ritmo}
                    esEstante
                  />
                </g>
              )}
            </svg>
            {(escena.lugarTexto || escena.anioTexto) && (
              <PildoraContexto
                texto={[escena.anioTexto, escena.lugarTexto].filter(Boolean).join(' · ')}
                paleta={paleta}
                top={345}
              />
            )}
          </>
        );
      })()}
    </AbsoluteFill>
  );
};

// =============================================================================
// COMPOSICIÓN PRINCIPAL
// =============================================================================

export const HistoriaIlustrada: React.FC<HistoriaIlustradaProps> = ({
  serieEtiqueta,
  numeroEpisodio,
  marcaPie,
  paleta,
  escenas,
  palabras,
  audioVozSrc,
  audioMusicaSrc,
  volumenMusica = 0.14,
  estiloSubtitulo = 'karaoke_inferior',
}) => {
  const { fps } = useVideoConfig();
  let cursorFrames = 0;

  return (
    <AbsoluteFill style={{ backgroundColor: paleta.fondoPrimarioOscuro }}>
      {escenas.map((esc) => {
        const from = cursorFrames;
        const durF = Math.max(Math.round(fps * 1.5), Math.round(esc.duracionSeg * fps));
        cursorFrames += durF;
        return (
          <Sequence key={esc.id} from={from} durationInFrames={durF}>
            <EscenaRenderer escena={esc} paleta={paleta} />
          </Sequence>
        );
      })}

      <MarcoMarca
        serieEtiqueta={serieEtiqueta}
        numeroEpisodio={numeroEpisodio}
        marcaPie={marcaPie}
        paleta={paleta}
      />

      <SubtitulosSincronizados
        palabras={palabras}
        paleta={paleta}
        estilo={estiloSubtitulo}
      />

      {audioVozSrc && <Audio src={resolveSrc(audioVozSrc)} volume={1.0} />}
      {audioMusicaSrc && <Audio src={resolveSrc(audioMusicaSrc)} volume={volumenMusica} loop />}
    </AbsoluteFill>
  );
};