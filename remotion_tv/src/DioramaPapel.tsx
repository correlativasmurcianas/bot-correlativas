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

export interface PalabraPapel {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export type TipoEscenaPapel =
  | 'portada_diorama'
  | 'decreto_lacrado'
  | 'escena_capas'
  | 'retrato_carton'
  | 'mapa_ruta'
  | 'cierre_libro';

export interface PuntoMapaPapel {
  x: number; // 0..1080
  y: number; // 0..1920
  etiqueta: string;
}

export interface EscenaPapel {
  id: string;
  tipo: TipoEscenaPapel;
  duracionSeg: number;
  imagenFondoSrc?: string;
  imagenHeroSrc?: string;
  imagenPortadaCentroSrc?: string;
  imagenPortadaIzqSrc?: string;
  imagenPortadaDerSrc?: string;
  etiquetaSuper?: string;
  tituloCartel?: string;
  etiquetaRigor?: string;
  // Para decreto_lacrado
  textoDecreto?: string;
  // Para mapa_ruta
  origenMapa?: PuntoMapaPapel;
  destinoMapa?: PuntoMapaPapel;
  // Para cierre_libro
  tituloLibro?: string;
  subtituloLibro?: string;
  ctaTexto?: string;
}

export interface DioramaPapelProps {
  marcaNombre: string;
  tunicaHex: string;
  acentoHex: string;
  tunicaLarga?: boolean;
  escenas: EscenaPapel[];
  palabras: PalabraPapel[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
}

export const PROPS_DEMO_DIORAMA_PAPEL: DioramaPapelProps = {
  marcaNombre: 'LAS CORRELATIVAS MURCIANAS',
  tunicaHex: '#B81D24',
  acentoHex: '#D8B362',
  tunicaLarga: false,
  escenas: [
    {
      id: 'portada',
      tipo: 'portada_diorama',
      duracionSeg: 5.0,
      etiquetaSuper: 'DE MURCIA AL MUNDO',
      tituloCartel: 'Crónica en papel',
    },
    {
      id: 'decreto',
      tipo: 'decreto_lacrado',
      duracionSeg: 5.0,
      textoDecreto:
        'En esta ciudad de Murcia, ante el escribano real, se registró el protocolo y memoria de la procesión conforme a costumbre antigua.',
      etiquetaRigor: 'Recreación tipográfica de archivo',
    },
    {
      id: 'capas',
      tipo: 'escena_capas',
      duracionSeg: 4.5,
      etiquetaSuper: 'SIGLO XVIII',
      tituloCartel: 'El obrador',
      etiquetaRigor: 'Recreación ilustrada',
    },
    {
      id: 'mapa',
      tipo: 'mapa_ruta',
      duracionSeg: 4.5,
      etiquetaSuper: 'RUTA HISTÓRICA',
      tituloCartel: 'Llega a Murcia',
      origenMapa: { x: 250, y: 1120, etiqueta: 'ORIGEN' },
      destinoMapa: { x: 790, y: 740, etiqueta: 'MURCIA' },
    },
    {
      id: 'cierre',
      tipo: 'cierre_libro',
      duracionSeg: 4.5,
      tituloLibro: 'Archivo de Murcia',
      subtituloLibro: 'Crónicas y protocolos',
      ctaTexto: '¿QUIERES LEER EL DOSSIER?',
    },
  ],
  palabras: [
    { texto: '¿Sabías', inicioSeg: 0.1, finSeg: 0.55 },
    { texto: 'que', inicioSeg: 0.55, finSeg: 0.72 },
    { texto: 'esta', inicioSeg: 0.72, finSeg: 0.98 },
    { texto: 'historia', inicioSeg: 0.98, finSeg: 1.55 },
    { texto: 'nació', inicioSeg: 1.55, finSeg: 1.95 },
    { texto: 'en', inicioSeg: 1.95, finSeg: 2.15 },
    { texto: 'un', inicioSeg: 2.15, finSeg: 2.35 },
    { texto: 'antiguo', inicioSeg: 2.35, finSeg: 2.85 },
    { texto: 'protocolo?', inicioSeg: 2.85, finSeg: 3.65 },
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

export const calcularFramesDioramaPapel = (
  escenas: EscenaPapel[],
  fps = 30,
): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

const TexturaPapelOverlay: React.FC = () => (
  <svg
    width="1080"
    height="1920"
    viewBox="0 0 1080 1920"
    style={{
      position: 'absolute',
      inset: 0,
      pointerEvents: 'none',
      opacity: 0.085,
      mixBlendMode: 'multiply',
    }}
  >
    <filter id="granoPapel">
      <feTurbulence type="fractalNoise" baseFrequency="0.82" numOctaves="3" stitchTiles="stitch" />
      <feColorMatrix type="saturate" values="0" />
    </filter>
    <rect width="1080" height="1920" filter="url(#granoPapel)" />
  </svg>
);

const CartelPapelRasgado: React.FC<{
  etiquetaSuper?: string;
  titulo?: string;
  tunicaHex: string;
  top?: number;
}> = ({ etiquetaSuper, titulo, tunicaHex, top = 228 }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  if (!etiquetaSuper && !titulo) return null;
  const pop = spring({ frame, fps, config: { damping: 14, stiffness: 125 } });

  return (
    <div
      style={{
        position: 'absolute',
        top,
        left: 66,
        display: 'inline-block',
        backgroundColor: '#F6E8CC',
        border: '3px solid #D3BC93',
        padding: '18px 36px 22px',
        borderRadius: 6,
        boxShadow: '0 14px 28px rgba(32,18,8,0.28)',
        transform: `rotate(-1.5deg) translateY(${(1 - pop) * -28}px) scale(${0.9 + 0.1 * pop})`,
        opacity: pop,
        maxWidth: 760,
      }}
    >
      {etiquetaSuper && (
        <div
          style={{
            color: tunicaHex,
            fontSize: 22,
            fontWeight: 900,
            letterSpacing: '0.16em',
            textTransform: 'uppercase',
            fontFamily: 'system-ui, -apple-system, sans-serif',
          }}
        >
          {etiquetaSuper}
        </div>
      )}
      {titulo && (
        <div
          style={{
            color: '#2B1B10',
            fontSize: 48,
            fontWeight: 900,
            fontFamily: 'Georgia, serif',
            marginTop: 4,
            lineHeight: 1.08,
          }}
        >
          {titulo}
        </div>
      )}
    </div>
  );
};

const FondoPapelBaseSVG: React.FC<{
  frame: number;
  tunicaHex: string;
  acentoHex: string;
}> = ({ frame, tunicaHex, acentoHex }) => {
  const waveShift = Math.sin(frame / 22) * 18;
  return (
    <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
      <defs>
        <filter id="sombraCapa" x="-10%" y="-10%" width="120%" height="125%">
          <feDropShadow dx="0" dy="10" stdDeviation="10" floodColor="#23140A" floodOpacity="0.32" />
        </filter>
      </defs>
      {/* Cielo papel */}
      <rect width="1080" height="1920" fill="#F0DFC1" />
      <circle cx="820" cy="440" r="108" fill={acentoHex} opacity="0.86" filter="url(#sombraCapa)" />
      {/* Nubes de papel */}
      <path d="M90,340 Q180,290 280,335 Q360,305 440,345 L440,395 L90,395 Z" fill="#FBF3E4" filter="url(#sombraCapa)" />
      <path d="M620,390 Q730,330 850,380 Q950,350 1040,395 L1040,445 L620,445 Z" fill="#FBF3E4" filter="url(#sombraCapa)" />
      {/* Colinas de papel */}
      <path d="M-20,960 Q280,740 580,860 Q850,740 1100,900 L1100,1920 L-20,1920 Z" fill="#C98A55" filter="url(#sombraCapa)" />
      <path d="M-20,1110 Q320,930 690,1060 Q910,980 1100,1090 L1100,1920 L-20,1920 Z" fill={tunicaHex} opacity="0.86" filter="url(#sombraCapa)" />
      {/* Olas/tierra recortada */}
      <path
        d={`M-40,1260 Q${260 + waveShift},1180 ${540 + waveShift},1260 Q${820 + waveShift},1340 1120,1240 L1120,1920 L-40,1920 Z`}
        fill="#396E7E"
        filter="url(#sombraCapa)"
      />
      <path
        d={`M-40,1410 Q${300 - waveShift},1340 ${620 - waveShift},1415 Q${860 - waveShift},1480 1120,1395 L1120,1920 L-40,1920 Z`}
        fill="#244E5B"
        filter="url(#sombraCapa)"
      />
    </svg>
  );
};

const SubtitulosPapel: React.FC<{ palabras: PalabraPapel[] }> = ({ palabras }) => {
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
        bottom: 265,
        left: 72,
        right: 72,
        display: 'flex',
        flexWrap: 'wrap',
        justifyContent: 'center',
        alignItems: 'center',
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
              fontSize: 54,
              lineHeight: 1.08,
              fontWeight: 900,
              textTransform: 'uppercase',
              fontFamily: 'system-ui, -apple-system, sans-serif',
              color: isAct ? '#F2C94C' : '#FFFFFF',
              WebkitTextStroke: '3px #1E130B',
              textShadow: '0 6px 0 rgba(22,12,6,0.75), 0 12px 24px rgba(0,0,0,0.45)',
            }}
          >
            {p.texto}
          </span>
        );
      })}
    </div>
  );
};

const EscenaPapelRenderer: React.FC<{
  escena: EscenaPapel;
  props: DioramaPapelProps;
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
  const ent = spring({ frame, fps, config: { damping: 14, stiffness: 115 } });

  return (
    <AbsoluteFill style={{ opacity: fade, backgroundColor: '#EAD7B5', overflow: 'hidden' }}>
      {/* FONDO DE ESCENA */}
      {escena.imagenFondoSrc && escena.tipo !== 'decreto_lacrado' ? (
        <Img
          src={resolveSrc(escena.imagenFondoSrc)}
          style={{
            position: 'absolute',
            inset: 0,
            width: '100%',
            height: '100%',
            objectFit: 'cover',
            transform: `scale(${1.02 + p * 0.08}) translateY(${-p * 18}px)`,
          }}
        />
      ) : (
        <FondoPapelBaseSVG frame={frame} tunicaHex={props.tunicaHex} acentoHex={props.acentoHex} />
      )}

      {/* 1) PORTADA DIORAMA / ESCENA EN CAPAS */}
      {(escena.tipo === 'portada_diorama' || escena.tipo === 'escena_capas') && (
        <>
          {escena.imagenHeroSrc && (
            <div
              style={{
                position: 'absolute',
                bottom: 240,
                left: 0,
                right: 0,
                display: 'flex',
                justifyContent: 'center',
                transform: `translateY(${(1 - ent) * 54 + Math.sin(frame / 16) * 6}px) scale(${0.9 + 0.1 * ent})`,
              }}
            >
              <Img
                src={resolveSrc(escena.imagenHeroSrc)}
                style={{
                  width: 780,
                  height: 980,
                  objectFit: 'contain',
                  filter: 'drop-shadow(0 24px 32px rgba(20,10,4,0.48))',
                }}
              />
            </div>
          )}
          <CartelPapelRasgado
            etiquetaSuper={escena.etiquetaSuper}
            titulo={escena.tituloCartel}
            tunicaHex={props.tunicaHex}
          />
          {escena.etiquetaRigor && (
            <div
              style={{
                position: 'absolute',
                top: 410,
                left: 72,
                backgroundColor: 'rgba(28,18,12,0.72)',
                color: '#F5E7C4',
                fontSize: 21,
                padding: '6px 16px',
                borderRadius: 6,
                fontFamily: 'system-ui, sans-serif',
              }}
            >
              {escena.etiquetaRigor}
            </div>
          )}
        </>
      )}

      {/* 2) DECRETO / PROTOCOLO CON SELLO DE LACRE */}
      {escena.tipo === 'decreto_lacrado' && (() => {
        const selloPop = spring({ frame: Math.max(0, frame - 14), fps, config: { damping: 10, stiffness: 150 } });
        return (
          <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <div
              style={{
                position: 'relative',
                width: 820,
                minHeight: 920,
                backgroundColor: '#EBD9B5',
                border: '6px solid #8A6A42',
                borderRadius: 12,
                padding: '90px 76px',
                boxShadow: '18px 24px 0 rgba(90,62,32,0.35), 0 30px 58px rgba(20,10,4,0.45)',
                transform: `rotate(${-1.4 + Math.sin(frame / 30) * 0.5}deg) scale(${0.88 + 0.12 * ent})`,
              }}
            >
              <div
                style={{
                  color: '#2A1B10',
                  fontSize: 40,
                  lineHeight: 1.48,
                  fontFamily: 'Georgia, serif',
                  fontStyle: 'italic',
                }}
              >
                {escena.textoDecreto}
              </div>
              {escena.etiquetaRigor && (
                <div
                  style={{
                    marginTop: 56,
                    color: '#6E5233',
                    fontSize: 22,
                    fontWeight: 700,
                    letterSpacing: 1,
                    fontFamily: 'system-ui, sans-serif',
                  }}
                >
                  {escena.etiquetaRigor}
                </div>
              )}
              {/* Sello de lacre rojo */}
              <svg
                width="170"
                height="170"
                viewBox="0 0 170 170"
                style={{
                  position: 'absolute',
                  right: 54,
                  bottom: 48,
                  transform: `scale(${0.2 + 0.8 * selloPop})`,
                  opacity: selloPop,
                }}
              >
                <path
                  d="M85,12 C112,8 134,26 149,51 C162,74 162,104 146,126 C130,148 106,162 79,157 C52,152 28,139 18,113 C8,87 14,56 32,36 C48,18 66,15 85,12 Z"
                  fill="#9E2220"
                  stroke="#5F100E"
                  strokeWidth="6"
                />
                <circle cx="85" cy="85" r="46" fill="#B52B28" stroke="#6E1513" strokeWidth="4" />
                <text x="85" y="96" textAnchor="middle" fill="#F2D0A4" fontSize="34" fontWeight="900" fontFamily="Georgia, serif">
                  M
                </text>
              </svg>
            </div>
          </div>
        );
      })()}

      {/* 3) RETRATO DE CARTÓN */}
      {escena.tipo === 'retrato_carton' && (
        <CartelPapelRasgado
          etiquetaSuper={escena.etiquetaSuper}
          titulo={escena.tituloCartel}
          tunicaHex={props.tunicaHex}
          top={260}
        />
      )}

      {/* 4) MAPA CON FLECHA CURVA ANIMADA */}
      {escena.tipo === 'mapa_ruta' && (() => {
        const orig = escena.origenMapa ?? { x: 240, y: 1120, etiqueta: 'ORIGEN' };
        const dest = escena.destinoMapa ?? { x: 800, y: 740, etiqueta: 'MURCIA' };
        const ctrlX = (orig.x + dest.x) * 0.5 - 120;
        const ctrlY = Math.min(orig.y, dest.y) - 180;
        const dPath = `M ${orig.x},${orig.y} Q ${ctrlX},${ctrlY} ${dest.x},${dest.y}`;
        const drawProg = interpolate(frame, [8, Math.max(20, durationInFrames - 18)], [0, 1], {
          extrapolateLeft: 'clamp',
          extrapolateRight: 'clamp',
        });
        const tCurve = drawProg;
        const inv = 1 - tCurve;
        const dotX = inv * inv * orig.x + 2 * inv * tCurve * ctrlX + tCurve * tCurve * dest.x;
        const dotY = inv * inv * orig.y + 2 * inv * tCurve * ctrlY + tCurve * tCurve * dest.y;

        return (
          <>
            {!escena.imagenFondoSrc && (
              <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
                <rect width="1080" height="1920" fill="#779AA8" />
                <path d="M80,960 Q220,860 360,1040 Q320,1260 220,1480 Q140,1280 80,960 Z" fill="#E6CFA8" stroke="#5A422B" strokeWidth="6" />
                <path d="M620,620 Q840,560 980,720 Q890,890 660,860 Z" fill="#E6CFA8" stroke="#5A422B" strokeWidth="6" />
              </svg>
            )}
            <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
              <path
                d={dPath}
                fill="none"
                stroke="#C13B2A"
                strokeWidth="22"
                strokeLinecap="round"
                pathLength={100}
                strokeDasharray={100}
                strokeDashoffset={100 - drawProg * 100}
                style={{ filter: 'drop-shadow(0 8px 14px rgba(30,10,6,0.4))' }}
              />
              {/* Pin origen */}
              <circle cx={orig.x} cy={orig.y} r="20" fill="#C13B2A" stroke="#F6E8CC" strokeWidth="6" />
              <text x={orig.x} y={orig.y + 58} textAnchor="middle" fill="#2A1B10" fontSize="28" fontWeight="900" fontFamily="system-ui, sans-serif">
                {orig.etiqueta}
              </text>
              {/* Pin destino */}
              <circle cx={dest.x} cy={dest.y} r="24" fill={props.acentoHex} stroke="#2A1B10" strokeWidth="6" opacity={drawProg > 0.85 ? 1 : 0.4} />
              <text x={dest.x} y={dest.y - 44} textAnchor="middle" fill="#2A1B10" fontSize="30" fontWeight="900" fontFamily="system-ui, sans-serif">
                {dest.etiqueta}
              </text>
              {/* Caja / sello viajero */}
              <g transform={`translate(${dotX} ${dotY})`}>
                <rect x="-26" y="-26" width="52" height="52" rx="8" fill="#8C5D34" stroke="#2A1B10" strokeWidth="5" />
                <circle cx="0" cy="0" r="10" fill="#2A1B10" />
              </g>
            </svg>
            <CartelPapelRasgado
              etiquetaSuper={escena.etiquetaSuper}
              titulo={escena.tituloCartel}
              tunicaHex={props.tunicaHex}
            />
          </>
        );
      })()}

      {/* 5) CIERRE LIBRO / DOSSIER */}
      {escena.tipo === 'cierre_libro' && (
        <>
          <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
            <rect width="1080" height="1920" fill="#EBD8B7" />
            {[460, 390, 320, 250].map((r, i) => (
              <path
                key={i}
                d={`M${540 - r},920 L${540 - r},580 A${r},${r} 0 0 1 ${540 + r},580 L${540 + r},920`}
                fill={i % 2 === 0 ? '#C8774E' : '#3C6D80'}
                stroke="#3A2516"
                strokeWidth="6"
              />
            ))}
          </svg>
          {/* Portadas laterales + central */}
          {[
            { left: 68, rot: -8, src: escena.imagenPortadaIzqSrc, sc: 0.84, delay: 8 },
            { left: 632, rot: 8, src: escena.imagenPortadaDerSrc, sc: 0.84, delay: 12 },
          ].map((bk, idx) => {
            const pBk = spring({ frame: Math.max(0, frame - bk.delay), fps, config: { damping: 14, stiffness: 120 } });
            return (
              <div
                key={idx}
                style={{
                  position: 'absolute',
                  top: 660,
                  left: bk.left,
                  width: 380,
                  height: 520,
                  borderRadius: 10,
                  backgroundColor: '#1E1A18',
                  border: `4px solid ${props.acentoHex}`,
                  boxShadow: '0 24px 44px rgba(0,0,0,0.48)',
                  transform: `rotate(${bk.rot}deg) scale(${bk.sc * pBk})`,
                  overflow: 'hidden',
                }}
              >
                {bk.src && <Img src={resolveSrc(bk.src)} style={{ width: '100%', height: '100%', objectFit: 'cover' }} />}
              </div>
            );
          })}
          <div
            style={{
              position: 'absolute',
              top: 560,
              left: 310,
              width: 460,
              height: 640,
              borderRadius: 12,
              backgroundColor: '#191614',
              border: `6px solid ${props.acentoHex}`,
              boxShadow: '0 32px 64px rgba(0,0,0,0.58)',
              transform: `scale(${0.86 + 0.14 * ent})`,
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              padding: 36,
              textAlign: 'center',
              overflow: 'hidden',
            }}
          >
            {escena.imagenPortadaCentroSrc ? (
              <Img src={resolveSrc(escena.imagenPortadaCentroSrc)} style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
            ) : (
              <>
                <div style={{ color: props.acentoHex, fontSize: 22, fontWeight: 700, letterSpacing: 4, fontFamily: 'system-ui, sans-serif' }}>
                  {props.marcaNombre}
                </div>
                <div style={{ color: '#F6EEDF', fontSize: 52, fontWeight: 900, fontFamily: 'Georgia, serif', marginTop: 28 }}>
                  {escena.tituloLibro || 'Archivo de Murcia'}
                </div>
                {escena.subtituloLibro && (
                  <div style={{ color: '#D8C8AA', fontSize: 26, marginTop: 18, fontFamily: 'system-ui, sans-serif' }}>
                    {escena.subtituloLibro}
                  </div>
                )}
              </>
            )}
          </div>
          {escena.ctaTexto && (
            <div style={{ position: 'absolute', top: 1255, left: 80, right: 80, textAlign: 'center' }}>
              <span
                style={{
                  backgroundColor: '#2B1B10',
                  color: '#F6E8CC',
                  padding: '14px 36px',
                  borderRadius: 999,
                  fontSize: 30,
                  fontWeight: 900,
                  fontFamily: 'system-ui, sans-serif',
                }}
              >
                {escena.ctaTexto}
              </span>
            </div>
          )}
        </>
      )}

      <TexturaPapelOverlay />
    </AbsoluteFill>
  );
};

export const DioramaPapel: React.FC<DioramaPapelProps> = (props) => {
  const { fps } = useVideoConfig();
  let cursor = 0;

  return (
    <AbsoluteFill style={{ backgroundColor: '#EAD7B5' }}>
      {props.escenas.map((esc) => {
        const from = cursor;
        const dur = Math.max(Math.round(fps * 1.5), Math.round(esc.duracionSeg * fps));
        cursor += dur;
        return (
          <Sequence key={esc.id} from={from} durationInFrames={dur}>
            <EscenaPapelRenderer escena={esc} props={props} />
          </Sequence>
        );
      })}
      <SubtitulosPapel palabras={props.palabras} />
      {props.audioVozSrc && <Audio src={resolveSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.16} loop />}
    </AbsoluteFill>
  );
};