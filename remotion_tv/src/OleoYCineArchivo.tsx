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

export interface PalabraOleo {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export type VarianteOleo = 'oleo_clasico' | 'novela_grafica';

export type TipoEscenaOleo =
  | 'portada_epica'
  | 'cuadro_historia'
  | 'altar_icono'
  | 'cierre_archivo';

export interface EscenaOleo {
  id: string;
  tipo: TipoEscenaOleo;
  duracionSeg: number;
  imagenSrc?: string;
  etiquetaKicker?: string;
  tituloGrande?: string;
  subtituloCinta?: string;
  mostrarVelas?: boolean;
  mostrarRayos?: boolean;
  paneoDir?: 'izq' | 'der' | 'zoom';
  palabraCta?: string;
}

export interface OleoYCineArchivoProps {
  variante: VarianteOleo;
  cintaSuperior: string;
  marcaNombre: string;
  logoSrc?: string;
  doradoHex: string;
  cremaHex: string;
  tunicaHex: string;
  escenas: EscenaOleo[];
  palabras: PalabraOleo[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
}

export const PROPS_DEMO_OLEO_CINE: OleoYCineArchivoProps = {
  variante: 'oleo_clasico',
  cintaSuperior: 'ESTO SUCEDIÓ · MURCIA 1763',
  marcaNombre: '@lascorrelativasmurcianas',
  doradoHex: '#E5BC66',
  cremaHex: '#F4EAD2',
  tunicaHex: '#4B2668',
  escenas: [
    {
      id: 'port',
      tipo: 'portada_epica',
      duracionSeg: 4.5,
      etiquetaKicker: 'ESTO SUCEDIÓ',
      tituloGrande: 'MARZO 1763',
      mostrarRayos: true,
      paneoDir: 'zoom',
    },
    {
      id: 'cuadro1',
      tipo: 'cuadro_historia',
      duracionSeg: 4.8,
      mostrarRayos: true,
      paneoDir: 'der',
    },
    {
      id: 'altar',
      tipo: 'altar_icono',
      duracionSeg: 4.5,
      mostrarVelas: true,
      paneoDir: 'izq',
    },
    {
      id: 'cierre',
      tipo: 'cierre_archivo',
      duracionSeg: 4.5,
      etiquetaKicker: 'ESCRIBE EN LOS COMENTARIOS',
      palabraCta: 'ARCHIVO',
      mostrarRayos: true,
      paneoDir: 'zoom',
    },
  ],
  palabras: [
    { texto: 'En', inicioSeg: 0.1, finSeg: 0.35 },
    { texto: 'marzo', inicioSeg: 0.35, finSeg: 0.8 },
    { texto: 'de', inicioSeg: 0.8, finSeg: 0.98 },
    { texto: 'mil', inicioSeg: 0.98, finSeg: 1.25 },
    { texto: 'setecientos', inicioSeg: 1.25, finSeg: 2.0 },
    { texto: 'sesenta', inicioSeg: 2.0, finSeg: 2.5 },
    { texto: 'y', inicioSeg: 2.5, finSeg: 2.68 },
    { texto: 'tres...', inicioSeg: 2.68, finSeg: 3.4 },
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

export const calcularFramesOleoYCine = (
  escenas: EscenaOleo[],
  fps = 30,
): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const MotasYRayosDorados: React.FC<{ frame: number; dorado: string; rayos: boolean }> = ({
  frame,
  dorado,
  rayos,
}) => (
  <svg
    width="1080"
    height="1920"
    viewBox="0 0 1080 1920"
    style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}
  >
    {rayos && (
      <g opacity={0.14}>
        <polygon points="180,0 440,0 920,1920 520,1920" fill={dorado} />
        <polygon points="560,0 740,0 1080,1520 840,1920" fill={dorado} />
      </g>
    )}
    {Array.from({ length: 24 }).map((_, i) => {
      const x = ((i * 139 + frame * (0.4 + (i % 3) * 0.25)) % 1080);
      const y = (1920 - ((i * 193 + frame * (0.6 + (i % 4) * 0.2)) % 1920));
      const op = 0.25 + 0.45 * Math.abs(Math.sin(frame / 18 + i));
      const r = 2.5 + (i % 3) * 1.8;
      return <circle key={i} cx={x} cy={y} r={r} fill={dorado} opacity={op} />;
    })}
  </svg>
);

const FondoPinturaRespaldo: React.FC<{
  dorado: string;
  tunicaHex: string;
  esAltar: boolean;
}> = ({ dorado, tunicaHex, esAltar }) => (
  <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
    <defs>
      <radialGradient id="respaldoOleo" cx="50%" cy="38%" r="68%">
        <stop offset="0%" stopColor={esAltar ? '#6A3820' : '#8A5D38'} />
        <stop offset="55%" stopColor="#3B2418" />
        <stop offset="100%" stopColor="#170E0A" />
      </radialGradient>
    </defs>
    <rect width="1080" height="1920" fill="url(#respaldoOleo)" />
    {/* Arco arquitectónico clásico */}
    <path
      d="M160,1700 L160,640 Q540,210 920,640 L920,1700"
      fill="none"
      stroke={dorado}
      strokeWidth="6"
      strokeOpacity="0.32"
    />
    {esAltar && (
      <g>
        <rect x="240" y="340" width="600" height="820" rx="18" fill="#1F120D" stroke={dorado} strokeWidth="10" />
        <path d="M540,460 L450,760 L630,760 Z" fill={tunicaHex} opacity="0.85" />
        <circle cx="540" cy="465" r="56" fill="none" stroke={dorado} strokeWidth="6" />
      </g>
    )}
  </svg>
);

const VelasAltarOverlay: React.FC<{ frame: number }> = ({ frame }) => {
  const xs = [180, 260, 820, 900];
  return (
    <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}>
      {xs.map((vx, i) => {
        const fl = 0.85 + 0.2 * Math.sin(frame * 0.45 + i * 1.9);
        const topY = 1210 + (i % 2) * 45;
        return (
          <g key={i}>
            <rect x={vx - 12} y={topY} width="24" height="220" rx="6" fill="#EFE4CB" />
            <circle cx={vx} cy={topY - 18} r={52 * fl} fill="#FFC14E" opacity="0.28" />
            <ellipse cx={vx} cy={topY - 16} rx={10 * fl} ry={22 * fl} fill="#FFE07D" />
          </g>
        );
      })}
    </svg>
  );
};

const SubtitulosOleo: React.FC<{
  palabras: PalabraOleo[];
  variante: VarianteOleo;
  dorado: string;
  crema: string;
}> = ({ palabras, variante, dorado, crema }) => {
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
  const esNovela = variante === 'novela_grafica';

  return (
    <div
      style={{
        position: 'absolute',
        bottom: esNovela ? 245 : 310,
        left: 78,
        right: 78,
        display: 'flex',
        flexWrap: 'wrap',
        justifyContent: 'center',
        gap: '8px 14px',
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
              fontSize: esNovela ? 52 : 50,
              lineHeight: 1.15,
              fontWeight: isAct ? 900 : 700,
              fontFamily: esNovela ? 'system-ui, -apple-system, sans-serif' : 'Georgia, serif',
              color: isAct ? dorado : crema,
              WebkitTextStroke: esNovela ? '2.5px #110C08' : undefined,
              textShadow: '0 4px 16px rgba(0,0,0,0.92), 0 0 28px rgba(0,0,0,0.75)',
            }}
          >
            {p.texto}
          </span>
        );
      })}
    </div>
  );
};

const EscenaOleoRenderer: React.FC<{
  escena: EscenaOleo;
  props: OleoYCineArchivoProps;
}> = ({ escena, props }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const p = interpolate(frame, [0, Math.max(1, durationInFrames - 1)], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const ent = spring({ frame, fps, config: { damping: 14, stiffness: 110 } });
  const fade = interpolate(
    frame,
    [0, 10, Math.max(11, durationInFrames - 10), Math.max(12, durationInFrames)],
    [0, 1, 1, 0],
    { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' },
  );

  const scaleKB = 1.02 + p * 0.07;
  const tx = escena.paneoDir === 'der' ? -24 + p * 48 : (escena.paneoDir === 'izq' ? 24 - p * 48 : 0);

  return (
    <AbsoluteFill style={{ opacity: fade, backgroundColor: '#140C08', overflow: 'hidden' }}>
      <div
        style={{
          position: 'absolute',
          inset: 0,
          transform: `scale(${scaleKB}) translateX(${tx}px)`,
        }}
      >
        {escena.imagenSrc ? (
          <Img
            src={resolveSrc(escena.imagenSrc)}
            style={{ width: '100%', height: '100%', objectFit: 'cover' }}
          />
        ) : (
          <FondoPinturaRespaldo
            dorado={props.doradoHex}
            tunicaHex={props.tunicaHex}
            esAltar={escena.tipo === 'altar_icono'}
          />
        )}
      </div>

      {/* Viñeta oscura superior e inferior para legibilidad cinematográfica */}
      <AbsoluteFill
        style={{
          background:
            'linear-gradient(180deg, rgba(16,10,6,0.68) 0%, rgba(16,10,6,0.08) 32%, rgba(16,10,6,0.16) 66%, rgba(16,10,6,0.88) 100%)',
        }}
      />

      <MotasYRayosDorados
        frame={frame}
        dorado={props.doradoHex}
        rayos={Boolean(escena.mostrarRayos)}
      />

      {escena.mostrarVelas && <VelasAltarOverlay frame={frame} />}

      {/* PORTADA ÉPICA (ESTO SUCEDIÓ / FECHA) */}
      {escena.tipo === 'portada_epica' && (
        <div
          style={{
            position: 'absolute',
            top: 255,
            left: 72,
            right: 72,
            textAlign: 'center',
            opacity: ent,
            transform: `scale(${0.92 + 0.08 * ent})`,
          }}
        >
          {escena.etiquetaKicker && (
            <div style={{ color: props.cremaHex, fontSize: 32, fontWeight: 700, letterSpacing: '0.24em', fontFamily: 'Georgia, serif', textShadow: '0 4px 16px rgba(0,0,0,0.8)' }}>
              {escena.etiquetaKicker}
            </div>
          )}
          {escena.tituloGrande && (
            <div style={{ color: props.doradoHex, fontSize: 88, fontWeight: 900, fontFamily: 'Georgia, serif', marginTop: 10, textShadow: '0 8px 26px rgba(0,0,0,0.85)' }}>
              {escena.tituloGrande}
            </div>
          )}
        </div>
      )}

      {/* CIERRE ARCHIVO / COMENTA PALABRA CLAVE */}
      {escena.tipo === 'cierre_archivo' && (
        <div
          style={{
            position: 'absolute',
            top: 470,
            left: 88,
            right: 88,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            opacity: ent,
            transform: `scale(${0.9 + 0.1 * ent})`,
          }}
        >
          <div
            style={{
              backgroundColor: 'rgba(235, 220, 186, 0.92)',
              border: `4px solid ${props.doradoHex}`,
              borderRadius: 10,
              padding: '28px 54px',
              textAlign: 'center',
              boxShadow: '0 20px 44px rgba(0,0,0,0.65)',
            }}
          >
            <div style={{ color: '#3A281A', fontSize: 24, fontWeight: 800, letterSpacing: '0.16em', fontFamily: 'Georgia, serif' }}>
              {escena.etiquetaKicker || 'ESCRIBE EN LOS COMENTARIOS'}
            </div>
            <div style={{ color: '#1E140E', fontSize: 72, fontWeight: 900, fontFamily: 'Georgia, serif', marginTop: 8, letterSpacing: 4 }}>
              {escena.palabraCta || 'ARCHIVO'}
            </div>
          </div>
          {props.logoSrc && (
            <Img
              src={resolveSrc(props.logoSrc)}
              style={{ width: 112, height: 112, objectFit: 'contain', borderRadius: 999, marginTop: 28, border: `3px solid ${props.doradoHex}` }}
            />
          )}
          <div style={{ marginTop: 14, color: props.doradoHex, fontSize: 26, fontWeight: 800, letterSpacing: 2, fontFamily: 'Georgia, serif', textShadow: '0 4px 12px rgba(0,0,0,0.9)' }}>
            {props.marcaNombre}
          </div>
        </div>
      )}
    </AbsoluteFill>
  );
};

export const OleoYCineArchivo: React.FC<OleoYCineArchivoProps> = (props) => {
  const { fps } = useVideoConfig();
  let cursor = 0;

  return (
    <AbsoluteFill style={{ backgroundColor: '#140C08' }}>
      {props.escenas.map((esc) => {
        const from = cursor;
        const dur = Math.max(Math.round(fps * 1.5), Math.round(esc.duracionSeg * fps));
        cursor += dur;
        return (
          <Sequence key={esc.id} from={from} durationInFrames={dur}>
            <EscenaOleoRenderer escena={esc} props={props} />
          </Sequence>
        );
      })}

      {/* Cinta archivística fija superior (variante oleo_clasico) */}
      {props.variante === 'oleo_clasico' && props.cintaSuperior && (
        <div
          style={{
            position: 'absolute',
            top: 175,
            left: 0,
            right: 0,
            display: 'flex',
            justifyContent: 'center',
            pointerEvents: 'none',
          }}
        >
          <div
            style={{
              backgroundColor: 'rgba(235, 222, 195, 0.86)',
              border: `2px solid ${props.doradoHex}`,
              padding: '8px 34px',
              borderRadius: 6,
              color: '#2A1D13',
              fontSize: 22,
              fontWeight: 800,
              letterSpacing: '0.18em',
              fontFamily: 'Georgia, serif',
            }}
          >
            {props.cintaSuperior}
          </div>
        </div>
      )}

      <SubtitulosOleo
        palabras={props.palabras}
        variante={props.variante}
        dorado={props.doradoHex}
        crema={props.cremaHex}
      />
      {props.audioVozSrc && <Audio src={resolveSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.16} loop />}
    </AbsoluteFill>
  );
};