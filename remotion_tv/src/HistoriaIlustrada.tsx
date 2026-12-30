import React, { useMemo } from 'react';
import {
  AbsoluteFill,
  Audio,
  Easing,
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
  CinemaAtmosphere,
  CinemaKaraokeSafe,
  CinemaPhotoStage,
  PlacaArchivoMuseografica,
  autoFitFontSize,
  calcularDuracionesTransicion,
  resolveCinemaSrc,
} from './CinemaKit';

// =============================================================================
// TIPOS ESTRICTOS (100% retrocompatible con Root.tsx)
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
  anioTexto?: string;
  lugarTexto?: string;
  imagenFondoSrc?: string;
  mostrarTrono?: boolean;
  ritmoPasoHz?: number;
  mostrarLluvia?: boolean;
  cabeceraDiario?: string;
  fechaDiario?: string;
  titularDiario?: string;
  imagenFacsimilSrc?: string;
  imagenIlustradaSrc?: string;
  etiquetaCaja?: string;
  subEtiquetaCaja?: string;
  fotos?: FotoVerificada[];
  etiquetaIzq?: string;
  etiquetaDer?: string;
  etiquetaCentro?: string;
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
  marcaPie: '@LASCORRELATIVASMURCIANAS',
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
      fuentes: ['Fuente: El Tiempo · 3/4/1912'],
    },
  ],
  palabras: [
    { texto: '¿Sabías', inicioSeg: 0.1, finSeg: 0.55 },
    { texto: 'que', inicioSeg: 0.55, finSeg: 0.72 },
    { texto: 'hace', inicioSeg: 0.72, finSeg: 0.98 },
    { texto: 'más', inicioSeg: 0.98, finSeg: 1.2 },
    { texto: 'de', inicioSeg: 1.2, finSeg: 1.35 },
    { texto: 'cien', inicioSeg: 1.35, finSeg: 1.65 },
    { texto: 'años?', inicioSeg: 1.65, finSeg: 2.3 },
  ],
};

export const calcularFramesHistoriaIlustrada = (
  escenas: EscenaIlustrada[],
  fps = 30,
): number => {
  const totalSeg = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(totalSeg * fps));
};

const COFRADIAS_SOLEMNES = new Set(['yacente', 'refugio', 'sepulcro', 'servitas']);

const esContextoCaramelo = (
  cofradiaKey: string,
  paleta: PaletaTema,
  subEtiqueta?: string,
  etiqueta?: string,
): boolean => {
  if (paleta.esSilencio || COFRADIAS_SOLEMNES.has((cofradiaKey || '').toLowerCase())) {
    return false;
  }
  const combo = `${subEtiqueta || ''} ${etiqueta || ''}`.toLowerCase();
  return combo.includes('caramel') || combo.includes('dulce') || combo.includes('confite');
};

// =============================================================================
// FONDO + MARCO DE MARCA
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
  const rot = frame * 0.04;

  return (
    <AbsoluteFill
      style={{
        background: `radial-gradient(circle at 50% 42%, ${c1} 0%, ${c2} 90%)`,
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
          <g transform={`translate(540 840) rotate(${rot})`} opacity={0.04}>
            {Array.from({ length: 12 }).map((_, i) => (
              <polygon
                key={i}
                points="0,0 -44,-950 44,-950"
                fill={paleta.crema}
                transform={`rotate(${i * 30})`}
              />
            ))}
          </g>
          <circle cx="540" cy="840" r="355" fill="none" stroke={paleta.crema} strokeWidth="2" strokeOpacity="0.11" />
          <circle cx="540" cy="840" r="445" fill="none" stroke={paleta.dorado} strokeWidth="1.5" strokeDasharray="8 16" strokeOpacity="0.16" />
        </svg>
      )}
      {mostrarLluvia && (
        <svg
          width="1080"
          height="1920"
          viewBox="0 0 1080 1920"
          style={{ position: 'absolute', inset: 0, opacity: 0.24 }}
        >
          {Array.from({ length: 38 }).map((_, i) => {
            const x = ((i * 97) % 1160) - 40;
            const y = ((frame * (36 + (i % 5) * 9) + i * 131) % 2100) - 180;
            return (
              <line
                key={i}
                x1={x}
                y1={y}
                x2={x - 14}
                y2={y + 72}
                stroke={paleta.crema}
                strokeWidth="1.8"
                strokeLinecap="round"
              />
            );
          })}
        </svg>
      )}
      <CinemaAtmosphere doradoHex={paleta.dorado} opacidadGrano={0.04} />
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
    <AbsoluteFill style={{ pointerEvents: 'none', zIndex: 50 }}>
      <div style={{ position: 'absolute', top: 152, left: 68, display: 'flex', alignItems: 'center', gap: 16 }}>
        <div
          style={{
            backgroundColor: `${paleta.pildoraOscura}E6`,
            border: `2px solid ${paleta.dorado}99`,
            color: paleta.crema,
            padding: '8px 22px',
            borderRadius: 999,
            fontSize: 20,
            fontWeight: 700,
            letterSpacing: '0.14em',
            fontFamily: 'system-ui, -apple-system, sans-serif',
          }}
        >
          {serieEtiqueta}
        </div>
        <div style={{ color: paleta.dorado, fontSize: 22, fontWeight: 800, fontFamily: 'system-ui, -apple-system, sans-serif' }}>
          {numeroEpisodio}
        </div>
      </div>

      {/* Barra de progreso y sello separados claramente de subtítulos y UI inferior */}
      <div style={{ position: 'absolute', bottom: 208, left: 72, right: 72 }}>
        <div
          style={{
            width: '100%',
            height: 4,
            borderRadius: 999,
            backgroundColor: `${paleta.crema}26`,
            overflow: 'hidden',
          }}
        >
          <div style={{ width: `${progreso * 100}%`, height: '100%', backgroundColor: paleta.dorado }} />
        </div>
        <div
          style={{
            marginTop: 12,
            color: `${paleta.crema}C8`,
            fontSize: 18,
            fontWeight: 700,
            letterSpacing: '0.16em',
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
// CAJA DE CARAMELOS CORREGIDA (SOLO cuando aplica; texto auto-ajustado, 0 solapes)
// =============================================================================

const CajaSalzilloSVG: React.FC<{
  paleta: PaletaTema;
  etiqueta?: string;
  subEtiqueta?: string;
  scale?: number;
}> = ({ paleta, etiqueta = 'SALZILLO', subEtiqueta = 'CARAMELOS', scale = 1 }) => {
  const etq = (etiqueta || 'SALZILLO').toUpperCase();
  const fsEtq = autoFitFontSize(etq, 42, 410, 0.65, 22);
  const sub = (subEtiqueta || 'CARAMELOS').toUpperCase();
  const fsSub = autoFitFontSize(sub, 24, 380, 0.68, 16);

  return (
    <svg
      width={720 * scale}
      height={460 * scale}
      viewBox="0 0 720 460"
      style={{ overflow: 'visible', filter: 'drop-shadow(0 28px 36px rgba(0,0,0,0.48))' }}
    >
      <g transform="rotate(-1 360 190)">
        <rect x="100" y="28" width="520" height="185" rx="14" fill={paleta.tunicaHex} stroke={paleta.tintaOscura} strokeWidth="7" />
        <rect x="118" y="46" width="484" height="149" rx="8" fill={paleta.crema} stroke={paleta.dorado} strokeWidth="5" />
        <text x="360" y="114" textAnchor="middle" fill={paleta.tintaOscura} fontSize={fsEtq} fontWeight="900" fontFamily="Georgia, serif" letterSpacing="2">
          {etq}
        </text>
        <text x="360" y="156" textAnchor="middle" fill={paleta.tunicaHex} fontSize={fsSub} fontWeight="800" fontFamily="system-ui, sans-serif" letterSpacing="4">
          {sub}
        </text>
      </g>
      <polygon points="88,215 632,215 592,315 128,315" fill="#F3D8A8" stroke={paleta.tintaOscura} strokeWidth="7" strokeLinejoin="round" />
      {[
        { x: 205, y: 266, r: -18, col: '#D44A3D' },
        { x: 285, y: 262, r: 14, col: '#2E6E75' },
        { x: 365, y: 260, r: -8, col: '#E8BC5A' },
        { x: 445, y: 266, r: 20, col: paleta.tunicaHex },
        { x: 515, y: 262, r: -12, col: '#1D4D6B' },
      ].map((c, idx) => (
        <g key={idx} transform={`translate(${c.x} ${c.y}) rotate(${c.r})`}>
          <polygon points="-44,-14 -18,0 -44,14" fill={c.col} stroke={paleta.tintaOscura} strokeWidth="4" />
          <polygon points="44,-14 18,0 44,14" fill={c.col} stroke={paleta.tintaOscura} strokeWidth="4" />
          <ellipse cx="0" cy="0" rx="22" ry="16" fill={c.col} stroke={paleta.tintaOscura} strokeWidth="4" />
        </g>
      ))}
      <polygon points="122,306 598,306 598,418 122,418" fill={paleta.tunicaHex} stroke={paleta.tintaOscura} strokeWidth="7" strokeLinejoin="round" />
      <rect x="144" y="324" width="432" height="76" rx="6" fill="none" stroke={paleta.dorado} strokeWidth="4" />
      <text x="360" y="374" textAnchor="middle" fill={paleta.crema} fontSize={autoFitFontSize(sub, 34, 380, 0.72, 18)} fontWeight="800" fontFamily="Georgia, serif" letterSpacing="5">
        {sub}
      </text>
    </svg>
  );
};

// =============================================================================
// TÍTULOS Y PÍLDORAS (auto-fit sin recortes)
// =============================================================================

const TituloDual: React.FC<{ linea1?: string; linea2?: string; paleta: PaletaTema; top?: number }> = ({
  linea1,
  linea2,
  paleta,
  top = 248,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const pop = spring({ frame, fps, config: { damping: 16, stiffness: 130 } });

  return (
    <div
      style={{
        position: 'absolute',
        top,
        left: 72,
        right: 72,
        textAlign: 'center',
        transform: `translateY(${(1 - pop) * -22}px)`,
        opacity: pop,
      }}
    >
      {linea1 && (
        <div
          style={{
            color: paleta.dorado,
            fontSize: autoFitFontSize(linea1, 60, 910, 0.58, 32),
            fontWeight: 900,
            fontFamily: 'Georgia, serif',
            letterSpacing: '0.04em',
            lineHeight: 1.12,
            textShadow: '0 6px 20px rgba(0,0,0,0.48)',
          }}
        >
          {linea1}
        </div>
      )}
      {linea2 && (
        <div
          style={{
            color: paleta.crema,
            fontSize: autoFitFontSize(linea2, 54, 900, 0.56, 28),
            fontWeight: 900,
            fontFamily: 'Georgia, serif',
            letterSpacing: '0.03em',
            marginTop: 8,
            lineHeight: 1.16,
            textShadow: '0 6px 20px rgba(0,0,0,0.48)',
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
    <div style={{ position: 'absolute', top, left: 68, right: 68, display: 'flex', justifyContent: 'center' }}>
      <div
        style={{
          backgroundColor: `${paleta.pildoraOscura}F0`,
          border: `2.5px solid ${paleta.dorado}`,
          color: paleta.crema,
          padding: '12px 34px',
          borderRadius: 999,
          fontSize: autoFitFontSize(texto, 28, 820, 0.60, 18),
          fontWeight: 800,
          letterSpacing: '0.09em',
          fontFamily: 'system-ui, -apple-system, sans-serif',
          boxShadow: '0 10px 26px rgba(0,0,0,0.42)',
        }}
      >
        {texto}
      </div>
    </div>
  );
};

// =============================================================================
// SILUETA PROCESIONAL EDITORIAL MULTICAPA (adiós clipart rígido)
// =============================================================================

const SiluetaEstanteEditorial: React.FC<{
  x: number;
  y: number;
  scale: number;
  tunicaLarga: boolean;
  frame: number;
  fase: number;
  ritmoHz: number;
  doradoHex: string;
}> = ({ x, y, scale, tunicaLarga, frame, fase, ritmoHz, doradoHex }) => {
  const t = (frame / 30) * Math.PI * 2 * ritmoHz + fase;
  const bob = Math.sin(t) * 4;
  const sway = Math.sin(t * 0.5) * 1.4;
  const fl = 0.85 + 0.25 * Math.sin(frame * 0.38 + fase * 2.3);

  return (
    <g transform={`translate(${x} ${y + bob}) rotate(${sway}) scale(${scale})`}>
      <ellipse cx="0" cy="196" rx="46" ry="10" fill="#000000" opacity="0.45" />
      <path
        d={
          tunicaLarga
            ? 'M0,-122 L-24,18 Q-44,68 -48,192 L48,192 Q44,68 24,18 Z'
            : 'M0,-122 L-24,18 Q-42,60 -44,122 L44,122 Q42,60 24,18 Z'
        }
        fill="#120E0D"
        stroke={doradoHex}
        strokeWidth="2.2"
        strokeOpacity="0.42"
      />
      {!tunicaLarga && (
        <>
          <polygon points="-38,120 38,120 44,158 -44,158" fill="#DCD4C4" opacity="0.88" />
          <rect x="-20" y="156" width="12" height="38" rx="3" fill="#CFC6B4" opacity="0.8" />
          <rect x="8" y="156" width="12" height="38" rx="3" fill="#CFC6B4" opacity="0.8" />
        </>
      )}
      <line x1="42" y1="-8" x2="42" y2="148" stroke="#E8DFC8" strokeWidth="5.5" strokeLinecap="round" opacity="0.85" />
      <circle cx="42" cy="-20" r={30 * fl} fill="#FFCC55" opacity="0.22" />
      <ellipse cx="42" cy="-18" rx={5 * fl} ry={12 * fl} fill="#FFE280" />
    </g>
  );
};

// =============================================================================
// RENDERIZADOR DE ESCENAS
// =============================================================================

const EscenaRenderer: React.FC<{
  escena: EscenaIlustrada;
  paleta: PaletaTema;
  cofradiaKey: string;
}> = ({ escena, paleta, cofradiaKey }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const ent = spring({ frame, fps, config: { damping: 16, stiffness: 118 } });
  const driftY = Math.sin(frame / 18) * 5;
  const usaCaramelo = esContextoCaramelo(cofradiaKey, paleta, escena.subEtiquetaCaja, escena.etiquetaCaja);
  const imgPrensa = resolveCinemaSrc(escena.imagenFacsimilSrc || escena.imagenIlustradaSrc);

  return (
    <AbsoluteFill>
      <FondoRadial
        paleta={paleta}
        secundario={Boolean(escena.usarFondoSecundario)}
        mostrarAnillos={escena.tipo !== 'procesion_murcia'}
        mostrarLluvia={Boolean(escena.mostrarLluvia)}
      />

      {/* 1) HOOK / CIERRE */}
      {(escena.tipo === 'hook_objeto' || escena.tipo === 'cierre_cta') && (
        <>
          <TituloDual linea1={escena.tituloLinea1} linea2={escena.tituloLinea2} paleta={paleta} top={258} />
          <div
            style={{
              position: 'absolute',
              top: 520,
              left: 68,
              right: 68,
              display: 'flex',
              justifyContent: 'center',
              transform: `translateY(${(1 - ent) * 44 + driftY}px) scale(${0.92 + 0.08 * ent})`,
            }}
          >
            {escena.imagenIlustradaSrc ? (
              <div
                style={{
                  borderRadius: 16,
                  padding: 12,
                  backgroundColor: `${paleta.pildoraOscura}DD`,
                  border: `3px solid ${paleta.dorado}CC`,
                  boxShadow: '0 28px 60px rgba(0,0,0,0.58)',
                }}
              >
                <CinemaPhotoStage src={escena.imagenIlustradaSrc} width={660} height={600} />
              </div>
            ) : usaCaramelo ? (
              <CajaSalzilloSVG
                paleta={paleta}
                etiqueta={escena.etiquetaCaja}
                subEtiqueta={escena.subEtiquetaCaja}
                scale={1.06}
              />
            ) : (
              <PlacaArchivoMuseografica
                titulo={escena.etiquetaCaja || 'SEMANA SANTA DE MURCIA'}
                subtitulo={escena.subEtiquetaCaja || 'ARCHIVO HISTÓRICO'}
                anio={escena.anioTexto}
                tunicaHex={paleta.tunicaHex}
                doradoHex={paleta.dorado}
                cremaHex={paleta.crema}
                fondoOscuroHex={paleta.pildoraOscura}
                maxWidth={790}
              />
            )}
          </div>
          {escena.fuentes && escena.fuentes.length > 0 && (
            <div
              style={{
                position: 'absolute',
                top: 1090,
                left: 88,
                right: 88,
                textAlign: 'center',
                color: `${paleta.crema}D8`,
                fontSize: 22,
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

      {/* 2) LUGAR Y ÉPOCA */}
      {escena.tipo === 'lugar_epoca' && (
        <>
          {escena.imagenFondoSrc ? (
            <AbsoluteFill style={{ opacity: 0.62 }}>
              <CinemaPhotoStage src={escena.imagenFondoSrc} width="100%" height="100%" fit="cover" direccion="zoom" borderRadius={0} />
              <AbsoluteFill style={{ background: 'linear-gradient(180deg, rgba(12,8,6,0.58) 0%, rgba(12,8,6,0.22) 50%, rgba(12,8,6,0.82) 100%)' }} />
            </AbsoluteFill>
          ) : (
            <AbsoluteFill
              style={{
                background: `radial-gradient(circle at 50% 45%, ${paleta.fondoPrimario} 0%, #140D0A 92%)`,
              }}
            />
          )}
          <div
            style={{
              position: 'absolute',
              top: 430,
              left: 0,
              right: 0,
              display: 'flex',
              justifyContent: 'center',
              transform: `scale(${0.82 + 0.18 * ent})`,
              opacity: ent,
            }}
          >
            <div
              style={{
                backgroundColor: `${paleta.pildoraOscura}F0`,
                border: `4px solid ${paleta.dorado}`,
                borderRadius: 20,
                padding: '20px 68px',
                color: paleta.crema,
                fontSize: 94,
                fontWeight: 900,
                fontFamily: 'Georgia, serif',
                boxShadow: '0 22px 46px rgba(0,0,0,0.58)',
              }}
            >
              {escena.anioTexto || 'ARCHIVO'}
            </div>
          </div>
          {escena.lugarTexto && <PildoraContexto texto={escena.lugarTexto} paleta={paleta} top={985} />}
        </>
      )}

      {/* 3) RECORTE DE PRENSA (CERO CAJA VACÍA `RECREACIÓN ILUSTRADA`) */}
      {escena.tipo === 'prensa_recorte' && (
        <>
          <PildoraContexto texto={escena.etiquetaPildora || 'UN RECORTE DEL PASADO'} paleta={paleta} top={250} />
          <div
            style={{
              position: 'absolute',
              top: 420,
              left: 88,
              right: 88,
              display: 'flex',
              justifyContent: 'center',
              transform: `translateY(${(1 - ent) * 60}px) rotate(${-1.8 + Math.sin(frame / 36) * 0.7}deg) scale(${0.92 + 0.08 * ent})`,
            }}
          >
            <div
              style={{
                width: 780,
                backgroundColor: paleta.crema,
                border: `5px solid ${paleta.tintaOscura}`,
                borderRadius: 10,
                padding: '44px 48px',
                boxShadow: '-18px 22px 0 rgba(16,8,5,0.28), 0 28px 54px rgba(0,0,0,0.54)',
                color: paleta.tintaOscura,
                textAlign: 'center',
              }}
            >
              <div
                style={{
                  fontSize: autoFitFontSize(escena.cabeceraDiario || 'ARCHIVO DE MURCIA', 48, 660, 0.65, 24),
                  fontWeight: 900,
                  fontFamily: 'Georgia, serif',
                  letterSpacing: 2,
                  lineHeight: 1.12,
                }}
              >
                {escena.cabeceraDiario || 'ARCHIVO DE MURCIA'}
              </div>
              <div
                style={{
                  borderTop: `3px solid ${paleta.tintaOscura}`,
                  borderBottom: `3px solid ${paleta.tintaOscura}`,
                  margin: '18px 0 24px',
                  padding: '8px 0',
                  fontSize: 22,
                  fontWeight: 700,
                  letterSpacing: 2.5,
                  fontFamily: 'system-ui, sans-serif',
                }}
              >
                {escena.fechaDiario || 'MURCIA · ARCHIVO HISTÓRICO'}
              </div>
              <div
                style={{
                  fontSize: autoFitFontSize(escena.titularDiario || 'CRÓNICA RECUPERADA', 40, 650, 0.56, 26),
                  fontWeight: 900,
                  fontFamily: 'Georgia, serif',
                  lineHeight: 1.22,
                }}
              >
                {escena.titularDiario || 'CRÓNICA RECUPERADA'}
              </div>
              {imgPrensa && (
                <div
                  style={{
                    marginTop: 26,
                    borderRadius: 6,
                    overflow: 'hidden',
                    border: `3px solid ${paleta.tintaOscura}`,
                  }}
                >
                  <CinemaPhotoStage src={imgPrensa} width="100%" height={300} fit="cover" direccion="der" borderRadius={0} />
                </div>
              )}
              {imgPrensa && escena.etiquetaRigor && (
                <div style={{ marginTop: 12, fontSize: 18, fontWeight: 700, color: '#5C4430', letterSpacing: 1.5, fontFamily: 'system-ui, sans-serif' }}>
                  {escena.etiquetaRigor}
                </div>
              )}
            </div>
          </div>
        </>
      )}

      {/* 4) PERSONAJE ILUSTRADO */}
      {escena.tipo === 'personaje_ilustrado' && (
        <>
          <PildoraContexto texto={escena.etiquetaPildora} paleta={paleta} top={250} />
          <div
            style={{
              position: 'absolute',
              top: 410,
              left: 88,
              right: 88,
              display: 'flex',
              justifyContent: 'center',
              transform: `translateY(${(1 - ent) * 48 + driftY * 0.6}px) scale(${0.9 + 0.1 * ent})`,
            }}
          >
            {escena.imagenIlustradaSrc ? (
              <div style={{ padding: 14, borderRadius: 18, backgroundColor: paleta.crema, border: `4px solid ${paleta.dorado}`, boxShadow: '0 26px 56px rgba(0,0,0,0.55)' }}>
                <CinemaPhotoStage src={escena.imagenIlustradaSrc} width={720} height={700} />
              </div>
            ) : (
              <PlacaArchivoMuseografica
                titulo={escena.etiquetaPildora || 'CRÓNICA MURCIANA'}
                subtitulo={escena.etiquetaRigor || 'DOCUMENTACIÓN VERIFICADA'}
                tunicaHex={paleta.tunicaHex}
                doradoHex={paleta.dorado}
                cremaHex={paleta.crema}
                fondoOscuroHex={paleta.pildoraOscura}
              />
            )}
          </div>
        </>
      )}

      {/* 5) POLAROID ABANICO (SIN CAJA DE CARAMELOS DETRÁS, CERO SOLAPES) */}
      {escena.tipo === 'polaroid_abanico' && (
        <>
          <TituloDual linea1={escena.tituloLinea1} linea2={escena.tituloLinea2} paleta={paleta} top={258} />
          {(escena.fotos || []).slice(0, 3).map((foto, idx) => {
            const p = spring({ frame: Math.max(0, frame - idx * 8), fps, config: { damping: 14, stiffness: 118 } });
            const n = Math.min(3, (escena.fotos || []).length);
            const xs = n === 1 ? [340] : n === 2 ? [175, 515] : [76, 365, 654];
            const ys = n === 1 ? [540] : n === 2 ? [560, 520] : [575, 505, 590];
            const rots = n === 1 ? [0] : n === 2 ? [-6, 6] : [-9, 1, 9];
            return (
              <div
                key={idx}
                style={{
                  position: 'absolute',
                  left: xs[idx],
                  top: ys[idx] + (1 - p) * 140,
                  width: n === 1 ? 400 : 350,
                  backgroundColor: '#FAF7F0',
                  padding: '14px 14px 44px',
                  borderRadius: 6,
                  boxShadow: '0 26px 46px rgba(0,0,0,0.55)',
                  transform: `rotate(${rots[idx]}deg) scale(${0.78 + 0.22 * p})`,
                  opacity: p,
                }}
              >
                <CinemaPhotoStage
                  src={foto.src}
                  width="100%"
                  height={n === 1 ? 400 : 340}
                  fit="cover"
                  direccion={idx % 2 === 0 ? 'zoom' : 'der'}
                  borderRadius={2}
                />
                <div
                  style={{
                    marginTop: 12,
                    textAlign: 'center',
                    color: '#2A2018',
                    fontSize: 18,
                    fontWeight: 700,
                    fontFamily: 'Georgia, serif',
                  }}
                >
                  {foto.titulo.slice(0, 28)}
                </div>
              </div>
            );
          })}
          {escena.etiquetaRigor && (
            <div style={{ position: 'absolute', top: 1090, left: 80, right: 80, textAlign: 'center', color: `${paleta.crema}DD`, fontSize: 23, fontWeight: 700, letterSpacing: '0.08em', fontFamily: 'system-ui, sans-serif' }}>
              {escena.etiquetaRigor}
            </div>
          )}
        </>
      )}

      {/* 6) GALERÍA DE MUSEO */}
      {escena.tipo === 'galeria_museo' && (() => {
        const lista = escena.fotos && escena.fotos.length > 0 ? escena.fotos : [];
        const stepFrames = Math.max(1, Math.floor(durationInFrames / Math.max(1, lista.length)));
        const idxAct = Math.min(Math.max(0, lista.length - 1), Math.floor(frame / stepFrames));
        const foto = lista[idxAct];
        if (!foto) return null;
        return (
          <>
            <div style={{ position: 'absolute', top: 248, left: 72, right: 72, textAlign: 'center' }}>
              <div style={{ color: paleta.dorado, fontSize: autoFitFontSize(escena.tituloLinea1 || 'OBRAS DOCUMENTADAS', 38, 860, 0.62, 24), fontWeight: 900, fontFamily: 'Georgia, serif', letterSpacing: 2 }}>
                {escena.tituloLinea1 || 'OBRAS DOCUMENTADAS'}
              </div>
              {escena.subtitulo && (
                <div style={{ color: paleta.crema, fontSize: 24, marginTop: 8, fontFamily: 'system-ui, sans-serif' }}>
                  {escena.subtitulo}
                </div>
              )}
            </div>
            <div
              style={{
                position: 'absolute',
                top: 390,
                left: 72,
                right: 72,
                backgroundColor: paleta.crema,
                padding: 18,
                borderRadius: 12,
                border: `4px solid ${paleta.dorado}`,
                boxShadow: '0 26px 56px rgba(0,0,0,0.58)',
              }}
            >
              <CinemaPhotoStage src={foto.src} width="100%" height={660} fit="contain" direccion={idxAct % 2 === 0 ? 'zoom' : 'izq'} borderRadius={6} />
              <div
                style={{
                  marginTop: 14,
                  backgroundColor: paleta.pildoraOscura,
                  color: paleta.crema,
                  padding: '12px 24px',
                  borderRadius: 999,
                  textAlign: 'center',
                  fontSize: autoFitFontSize(foto.titulo, 30, 820, 0.56, 20),
                  fontWeight: 800,
                  fontFamily: 'Georgia, serif',
                }}
              >
                {foto.titulo}
              </div>
            </div>
            <div style={{ position: 'absolute', top: 1185, left: 80, right: 80, textAlign: 'center', color: `${paleta.crema}CC`, fontSize: 20, fontFamily: 'system-ui, sans-serif' }}>
              {foto.credito}
            </div>
          </>
        );
      })()}

      {/* 7) COMPARATIVA AYER / HOY */}
      {escena.tipo === 'comparativa_ayer_hoy' && (
        <>
          <div style={{ position: 'absolute', top: 320, left: 72, right: 72, display: 'flex', justifyContent: 'space-around' }}>
            <span style={{ color: paleta.dorado, fontSize: 44, fontWeight: 900, fontFamily: 'Georgia, serif' }}>
              {escena.etiquetaIzq || 'AYER'}
            </span>
            <span style={{ color: paleta.crema, fontSize: 44, fontWeight: 900, fontFamily: 'Georgia, serif' }}>
              {escena.etiquetaDer || 'HOY'}
            </span>
          </div>
          <div style={{ position: 'absolute', top: 470, left: 72, right: 72, display: 'flex', gap: 28, alignItems: 'stretch' }}>
            <div style={{ flex: 1, padding: 28, borderRadius: 14, backgroundColor: `${paleta.pildoraOscura}EE`, border: `3px solid ${paleta.dorado}`, textAlign: 'center', color: paleta.crema, fontFamily: 'Georgia, serif', fontSize: 32, fontWeight: 800, display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: 360 }}>
              {escena.etiquetaCaja || 'Crónica'}
            </div>
            <div style={{ flex: 1, padding: 28, borderRadius: 14, backgroundColor: paleta.crema, border: `3px solid ${paleta.tintaOscura}`, textAlign: 'center', color: paleta.tintaOscura, fontFamily: 'Georgia, serif', fontSize: 32, fontWeight: 800, display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: 360 }}>
              {escena.subEtiquetaCaja || 'Memoria viva'}
            </div>
          </div>
          {escena.etiquetaCentro && <PildoraContexto texto={escena.etiquetaCentro} paleta={paleta} top={985} />}
        </>
      )}

      {/* 8) PROCESIÓN MURCIANA ATMOSFÉRICA (contraluz, profundidad, sombras reales) */}
      {escena.tipo === 'procesion_murcia' && (() => {
        const puertaOpen = interpolate(frame, [0, 36], [0.08, 1], {
          extrapolateLeft: 'clamp',
          extrapolateRight: 'clamp',
          easing: CINEMA_EASE,
        });
        const ritmo = escena.ritmoPasoHz ?? (paleta.esSilencio ? 0.48 : 0.68);
        const tunicaLarga = Boolean(paleta.esSilencio || COFRADIAS_SOLEMNES.has(cofradiaKey.toLowerCase()));
        return (
          <>
            {escena.imagenFondoSrc && (
              <AbsoluteFill style={{ opacity: 0.56 }}>
                <CinemaPhotoStage src={escena.imagenFondoSrc} width="100%" height="100%" fit="cover" direccion="izq" borderRadius={0} />
                <AbsoluteFill style={{ background: 'linear-gradient(180deg, rgba(8,5,4,0.82) 0%, rgba(8,5,4,0.28) 44%, rgba(8,5,4,0.92) 100%)' }} />
              </AbsoluteFill>
            )}
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              <defs>
                <radialGradient id="haloArco" cx="50%" cy="62%" r="55%">
                  <stop offset="0%" stopColor="#F5C453" stopOpacity={0.58 * puertaOpen} />
                  <stop offset="100%" stopColor="#F5C453" stopOpacity="0" />
                </radialGradient>
              </defs>
              <circle cx="540" cy="960" r={420 * puertaOpen} fill="url(#haloArco)" />
              <rect x="0" y="1210" width="1080" height="710" fill="#0B0807" opacity="0.78" />
              <SiluetaEstanteEditorial x={210} y={1020} scale={0.94} tunicaLarga={tunicaLarga} frame={frame} fase={0} ritmoHz={ritmo} doradoHex={paleta.dorado} />
              <SiluetaEstanteEditorial x={375} y={1045} scale={1.0} tunicaLarga={tunicaLarga} frame={frame} fase={0.8} ritmoHz={ritmo} doradoHex={paleta.dorado} />
              <SiluetaEstanteEditorial x={540} y={1055} scale={1.04} tunicaLarga={tunicaLarga} frame={frame} fase={1.4} ritmoHz={ritmo} doradoHex={paleta.dorado} />
              <SiluetaEstanteEditorial x={705} y={1045} scale={1.0} tunicaLarga={tunicaLarga} frame={frame} fase={0.6} ritmoHz={ritmo} doradoHex={paleta.dorado} />
              <SiluetaEstanteEditorial x={870} y={1020} scale={0.94} tunicaLarga={tunicaLarga} frame={frame} fase={1.9} ritmoHz={ritmo} doradoHex={paleta.dorado} />
            </svg>
            {(escena.lugarTexto || escena.anioTexto) && (
              <PildoraContexto
                texto={[escena.anioTexto, escena.lugarTexto].filter(Boolean).join(' · ')}
                paleta={paleta}
                top={325}
              />
            )}
          </>
        );
      })()}
    </AbsoluteFill>
  );
};

// =============================================================================
// COMPOSICIÓN PRINCIPAL CON <TransitionSeries>
// =============================================================================

export const HistoriaIlustrada: React.FC<HistoriaIlustradaProps> = ({
  serieEtiqueta,
  numeroEpisodio,
  marcaPie,
  cofradiaKey,
  paleta,
  escenas,
  palabras,
  audioVozSrc,
  audioMusicaSrc,
  volumenMusica = 0.12,
  estiloSubtitulo = 'karaoke_inferior',
}) => {
  const { fps } = useVideoConfig();
  const { duracionesFrames, transFrames } = useMemo(
    () => calcularDuracionesTransicion(escenas.map((e) => e.duracionSeg), fps, 12),
    [escenas, fps],
  );

  return (
    <AbsoluteFill style={{ backgroundColor: paleta.fondoPrimarioOscuro }}>
      <TransitionSeries>
        {escenas.map((esc, idx) => (
          <React.Fragment key={esc.id}>
            <TransitionSeries.Sequence durationInFrames={duracionesFrames[idx]}>
              <EscenaRenderer escena={esc} paleta={paleta} cofradiaKey={cofradiaKey} />
            </TransitionSeries.Sequence>
            {idx < escenas.length - 1 && transFrames > 0 && (
              <TransitionSeries.Transition
                presentation={idx % 2 === 0 ? fade() : slide({ direction: 'from-right' })}
                timing={
                  idx % 2 === 0
                    ? linearTiming({ durationInFrames: transFrames })
                    : springTiming({ config: { damping: 24, stiffness: 180 }, durationInFrames: transFrames })
                }
              />
            )}
          </React.Fragment>
        ))}
      </TransitionSeries>

      <MarcoMarca
        serieEtiqueta={serieEtiqueta}
        numeroEpisodio={numeroEpisodio}
        marcaPie={marcaPie}
        paleta={paleta}
      />

      <CinemaKaraokeSafe
        palabras={palabras}
        doradoHex={paleta.dorado}
        cremaHex={paleta.crema}
        estilo={estiloSubtitulo}
      />

      {audioVozSrc && <Audio src={resolveCinemaSrc(audioVozSrc)} volume={1.0} />}
      {audioMusicaSrc && <Audio src={resolveCinemaSrc(audioMusicaSrc)} volume={volumenMusica} loop />}
    </AbsoluteFill>
  );
};
