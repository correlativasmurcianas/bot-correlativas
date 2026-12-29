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

export interface PalabraAzulejo {
  texto: string;
  inicioSeg: number;
  finSeg: number;
}

export type TipoEscenaAzulejo =
  | 'tv_sonido'
  | 'calendario_hito'
  | 'sobre_encargo'
  | 'pareja_autores'
  | 'cifra_gigante'
  | 'objeto_tradicion'
  | 'cuatro_fichas'
  | 'trio_emblemas';

export interface EscenaAzulejo {
  id: string;
  tipo: TipoEscenaAzulejo;
  duracionSeg: number;
  etiquetaSuperior: string;
  textoTarjetaInferior: string;
  // Para calendario_hito / cifra_gigante
  mesTexto?: string;
  cifraTexto?: string;
  subCifraTexto?: string;
  // Para sobre_encargo
  tituloSobre?: string;
  // Para pareja_autores / cuatro_fichas / trio_emblemas
  nombresLista?: string[];
  imagenCentralSrc?: string;
  notasMusicales?: boolean;
}

export interface AzulejoMurcianoProps {
  tituloSerie: string;
  subtituloSerie: string;
  colorAzulejoPrimario: string;
  colorAzulejoSecundario: string;
  colorOcre: string;
  colorTinta: string;
  escenas: EscenaAzulejo[];
  palabras: PalabraAzulejo[];
  audioVozSrc?: string;
  audioMusicaSrc?: string;
  volumenMusica?: number;
}

export const PROPS_DEMO_AZULEJO_MURCIANO: AzulejoMurcianoProps = {
  tituloSerie: 'TRADICIÓN MURCIANA',
  subtituloSerie: '1912 - 2026',
  colorAzulejoPrimario: '#1B4B72',
  colorAzulejoSecundario: '#276E50',
  colorOcre: '#D99B38',
  colorTinta: '#1E2A3A',
  escenas: [
    {
      id: 'tv',
      tipo: 'tv_sonido',
      duracionSeg: 4.5,
      etiquetaSuperior: 'TRADICIÓN MURCIANA',
      textoTarjetaInferior: 'ESTA HISTORIA LA CONOCES BIEN',
      notasMusicales: true,
    },
    {
      id: 'cal',
      tipo: 'calendario_hito',
      duracionSeg: 4.0,
      etiquetaSuperior: 'MURCIA · HEMEROTECA',
      mesTexto: 'ABRIL',
      cifraTexto: '1912',
      textoTarjetaInferior: 'MURCIA, SEMANA SANTA DE 1912',
    },
    {
      id: 'sobre',
      tipo: 'sobre_encargo',
      duracionSeg: 3.8,
      etiquetaSuperior: 'ARCHIVO',
      tituloSobre: 'CRÓNICA ORIGINAL',
      textoTarjetaInferior: 'SE PUBLICÓ EN LA PRENSA LOCAL',
    },
    {
      id: 'pareja',
      tipo: 'pareja_autores',
      duracionSeg: 4.2,
      etiquetaSuperior: 'PROTAGONISTAS',
      nombresLista: ['CRONISTA', 'ARTESANO'],
      textoTarjetaInferior: 'DOS NOMBRES CLAVE EN LA HISTORIA',
    },
    {
      id: 'cifra',
      tipo: 'cifra_gigante',
      duracionSeg: 3.8,
      etiquetaSuperior: 'SIGLO DE HISTORIA',
      mesTexto: 'AÑOS',
      cifraTexto: '114',
      subCifraTexto: 'Y SIGUE EN LA MEMORIA',
      textoTarjetaInferior: 'MÁS DE UN SIGLO DESPUÉS SIGUE VIVA',
    },
    {
      id: 'fichas',
      tipo: 'cuatro_fichas',
      duracionSeg: 4.2,
      etiquetaSuperior: 'LAS FUENTES',
      nombresLista: ['El Tiempo', 'La Verdad', 'AGRM', 'AMM'],
      textoTarjetaInferior: 'DOCUMENTADA EN CUATRO ARCHIVOS',
    },
    {
      id: 'trio',
      tipo: 'trio_emblemas',
      duracionSeg: 4.0,
      etiquetaSuperior: 'PATRIMONIO VIVO',
      nombresLista: ['TRONO', 'NAZARENO', 'CRÓNICA'],
      textoTarjetaInferior: 'SÍGUENOS PARA MÁS HISTORIA DE MURCIA',
    },
  ],
  palabras: [
    { texto: 'Esta', inicioSeg: 0.1, finSeg: 0.45 },
    { texto: 'historia', inicioSeg: 0.45, finSeg: 1.0 },
    { texto: 'de', inicioSeg: 1.0, finSeg: 1.2 },
    { texto: 'Murcia', inicioSeg: 1.2, finSeg: 1.8 },
    { texto: 'la', inicioSeg: 1.8, finSeg: 2.0 },
    { texto: 'conoces', inicioSeg: 2.0, finSeg: 2.6 },
    { texto: 'entera.', inicioSeg: 2.6, finSeg: 3.4 },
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

export const calcularFramesAzulejoMurciano = (
  escenas: EscenaAzulejo[],
  fps = 30,
): number => {
  const total = escenas.reduce((acc, e) => acc + Math.max(1.5, e.duracionSeg), 0);
  return Math.max(fps * 4, Math.ceil(total * fps));
};

/**
 * Orla cerámica barroca murciana en azulejos repetidos en los bordes.
 */
const OrlaAzulejosSVG: React.FC<{
  primario: string;
  secundario: string;
  ocre: string;
}> = ({ primario, secundario, ocre }) => {
  const tileSz = 135;
  const cols = 8;
  const rows = 14;
  return (
    <svg width="1080" height="1920" viewBox="0 0 1080 1920" style={{ position: 'absolute', inset: 0 }}>
      <defs>
        <pattern id="azulejoMurcia" width={tileSz} height={tileSz} patternUnits="userSpaceOnUse">
          <rect width={tileSz} height={tileSz} fill="#F3EDE0" stroke="#9B907E" strokeWidth="2.5" />
          <circle cx={tileSz / 2} cy={tileSz / 2} r="46" fill="none" stroke={primario} strokeWidth="6" />
          <polygon
            points={`${tileSz / 2},12 ${tileSz - 12},${tileSz / 2} ${tileSz / 2},${tileSz - 12} 12,${tileSz / 2}`}
            fill="none"
            stroke={secundario}
            strokeWidth="4.5"
          />
          <circle cx={tileSz / 2} cy={tileSz / 2} r="18" fill={ocre} stroke={primario} strokeWidth="3.5" />
          <circle cx="0" cy="0" r="18" fill={primario} />
          <circle cx={tileSz} cy="0" r="18" fill={primario} />
          <circle cx="0" cy={tileSz} r="18" fill={primario} />
          <circle cx={tileSz} cy={tileSz} r="18" fill={primario} />
        </pattern>
      </defs>
      <rect width={cols * tileSz} height={rows * tileSz} fill="url(#azulejoMurcia)" />
      {/* Ventana central de azulejos blancos limpios */}
      <rect
        x="110"
        y="175"
        width="860"
        height="1430"
        rx="12"
        fill="#F6F1E7"
        stroke={primario}
        strokeWidth="8"
      />
      {/* Rejilla sutil sobre la pared blanca central */}
      {Array.from({ length: 5 }).map((_, c) => (
        <line key={`cv-${c}`} x1={110 + (c + 1) * 143} y1="175" x2={110 + (c + 1) * 143} y2="1605" stroke="#D5CBB8" strokeWidth="2" />
      ))}
      {Array.from({ length: 9 }).map((_, r) => (
        <line key={`ch-${r}`} x1="110" y1={175 + (r + 1) * 143} x2="970" y2={175 + (r + 1) * 143} stroke="#D5CBB8" strokeWidth="2" />
      ))}
    </svg>
  );
};

/**
 * Transición 3D de cuadrícula de azulejos girando al entrar cada escena.
 */
const CortinaAzulejos3D: React.FC<{
  frame: number;
  primario: string;
  ocre: string;
}> = ({ frame, primario, ocre }) => {
  if (frame > 24) return null;
  const cols = 5;
  const rows = 6;
  const wTile = 860 / cols;
  const hTile = 920 / rows;

  return (
    <div
      style={{
        position: 'absolute',
        top: 340,
        left: 110,
        width: 860,
        height: 920,
        perspective: 1200,
        pointerEvents: 'none',
      }}
    >
      {Array.from({ length: rows * cols }).map((_, idx) => {
        const c = idx % cols;
        const r = Math.floor(idx / cols);
        const delay = c * 1.4 + r * 1.2;
        const ang = interpolate(frame, [delay, delay + 9], [0, 90], {
          extrapolateLeft: 'clamp',
          extrapolateRight: 'clamp',
        });
        if (ang >= 89) return null;
        return (
          <div
            key={idx}
            style={{
              position: 'absolute',
              left: c * wTile,
              top: r * hTile,
              width: wTile - 2,
              height: hTile - 2,
              backgroundColor: (c + r) % 2 === 0 ? '#E8DEC8' : primario,
              border: `2px solid ${ocre}`,
              transform: `rotateY(${ang}deg)`,
              backfaceVisibility: 'hidden',
            }}
          />
        );
      })}
    </div>
  );
};

const EscenaAzulejoRenderer: React.FC<{
  escena: EscenaAzulejo;
  props: AzulejoMurcianoProps;
}> = ({ escena, props }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const ent = spring({ frame, fps, config: { damping: 14, stiffness: 120 } });
  const pulse = 1 + Math.sin(frame / 10) * 0.03;

  return (
    <AbsoluteFill style={{ overflow: 'hidden' }}>
      <OrlaAzulejosSVG
        primario={props.colorAzulejoPrimario}
        secundario={props.colorAzulejoSecundario}
        ocre={props.colorOcre}
      />

      {/* Cartela superior de cerámica */}
      <div style={{ position: 'absolute', top: 205, left: 155, right: 155, display: 'flex', justifyContent: 'center' }}>
        <div
          style={{
            backgroundColor: '#FAF5EA',
            border: `4px solid ${props.colorOcre}`,
            borderRadius: 12,
            padding: '16px 40px',
            textAlign: 'center',
            boxShadow: '0 8px 18px rgba(0,0,0,0.16)',
          }}
        >
          <div style={{ color: props.colorTinta, fontSize: 34, fontWeight: 900, fontFamily: 'Georgia, serif', letterSpacing: 1 }}>
            {escena.etiquetaSuperior}
          </div>
          {props.subtituloSerie && escena.tipo === 'tv_sonido' && (
            <div style={{ color: '#6E5A44', fontSize: 22, fontWeight: 700, marginTop: 4 }}>
              {props.subtituloSerie}
            </div>
          )}
        </div>
      </div>

      {/* CONTENIDO CENTRAL EN AZULEJO */}
      <div
        style={{
          position: 'absolute',
          top: 380,
          left: 135,
          right: 135,
          height: 820,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          transform: `scale(${0.9 + 0.1 * ent})`,
        }}
      >
        {escena.tipo === 'tv_sonido' && (
          <svg width="680" height="580" viewBox="0 0 680 580">
            <line x1="280" y1="115" x2="205" y2="28" stroke={props.colorTinta} strokeWidth="9" strokeLinecap="round" />
            <line x1="400" y1="115" x2="475" y2="28" stroke={props.colorTinta} strokeWidth="9" strokeLinecap="round" />
            <rect x="75" y="115" width="530" height="390" rx="28" fill="#8C522B" stroke={props.colorTinta} strokeWidth="8" />
            <rect x="115" y="152" width="365" height="316" rx="34" fill={props.colorAzulejoPrimario} stroke={props.colorTinta} strokeWidth="7" />
            <circle cx="540" cy="210" r="24" fill={props.colorOcre} stroke={props.colorTinta} strokeWidth="5" />
            <circle cx="540" cy="280" r="24" fill={props.colorOcre} stroke={props.colorTinta} strokeWidth="5" />
            {/* Notas musicales flotando */}
            {escena.notasMusicales && [185, 295, 400].map((nx, i) => (
              <g key={i} transform={`translate(${nx} ${350 + Math.sin(frame / 8 + i) * 18})`}>
                <circle cx="0" cy="0" r="18" fill={props.colorOcre} />
                <line x1="14" y1="0" x2="14" y2="-56" stroke={props.colorOcre} strokeWidth="8" />
              </g>
            ))}
          </svg>
        )}

        {(escena.tipo === 'calendario_hito' || escena.tipo === 'cifra_gigante') && (
          <div
            style={{
              width: 580,
              backgroundColor: '#FFFDF7',
              border: `7px solid ${props.colorTinta}`,
              borderRadius: 24,
              overflow: 'hidden',
              boxShadow: '0 22px 42px rgba(0,0,0,0.22)',
              textAlign: 'center',
              transform: `scale(${pulse})`,
            }}
          >
            <div style={{ backgroundColor: '#A82622', color: '#FFFFFF', padding: '22px 0', fontSize: 44, fontWeight: 900, fontFamily: 'Georgia, serif', letterSpacing: 4 }}>
              {escena.mesTexto || 'ARCHIVO'}
            </div>
            <div style={{ padding: '64px 20px' }}>
              <div style={{ color: props.colorTinta, fontSize: 136, fontWeight: 900, fontFamily: 'Georgia, serif', lineHeight: 1 }}>
                {escena.cifraTexto || '1912'}
              </div>
              {escena.subCifraTexto && (
                <div style={{ marginTop: 22, backgroundColor: props.colorAzulejoPrimario, color: '#FFFFFF', display: 'inline-block', padding: '10px 28px', borderRadius: 10, fontSize: 26, fontWeight: 800 }}>
                  {escena.subCifraTexto}
                </div>
              )}
            </div>
          </div>
        )}

        {escena.tipo === 'sobre_encargo' && (
          <svg width="640" height="520" viewBox="0 0 640 520">
            <rect x="60" y="160" width="520" height="310" rx="14" fill="#FAF4E6" stroke={props.colorAzulejoPrimario} strokeWidth="7" />
            <polygon points="85,160 320,30 555,160" fill="#EAE0CA" stroke={props.colorAzulejoPrimario} strokeWidth="7" />
            <text x="320" y="255" textAnchor="middle" fill={props.colorOcre} fontSize="42" fontWeight="900" fontFamily="Georgia, serif">
              {escena.tituloSobre || 'DOCUMENTO'}
            </text>
            <circle cx="320" cy="355" r="24" fill="#B22424" />
          </svg>
        )}

        {escena.tipo === 'pareja_autores' && (() => {
          const nms = escena.nombresLista && escena.nombresLista.length >= 2 ? escena.nombresLista : ['FUENTE A', 'FUENTE B'];
          return (
            <div style={{ display: 'flex', justifyContent: 'space-around', width: '100%', gap: 28 }}>
              {[0, 1].map((idx) => (
                <div key={idx} style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 24 }}>
                  <div
                    style={{
                      width: 280,
                      height: 360,
                      borderRadius: 18,
                      border: `6px solid ${props.colorAzulejoPrimario}`,
                      backgroundColor: '#FAF4E6',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      padding: 20,
                    }}
                  >
                    <svg width="160" height="160" viewBox="0 0 160 160">
                      <circle cx="80" cy="58" r="34" fill={idx === 0 ? props.colorOcre : props.colorAzulejoSecundario} />
                      <path d="M26,144 Q80,96 134,144 Z" fill={props.colorAzulejoPrimario} />
                    </svg>
                  </div>
                  <div style={{ backgroundColor: '#FFFDF7', border: `4px solid ${props.colorAzulejoPrimario}`, borderRadius: 10, padding: '12px 24px', color: props.colorTinta, fontSize: 28, fontWeight: 900, fontFamily: 'Georgia, serif' }}>
                    {nms[idx]}
                  </div>
                </div>
              ))}
            </div>
          );
        })()}

        {escena.tipo === 'objeto_tradicion' && (
          <div style={{ textAlign: 'center' }}>
            {escena.imagenCentralSrc ? (
              <Img src={resolveSrc(escena.imagenCentralSrc)} style={{ width: 580, height: 580, objectFit: 'contain' }} />
            ) : (
              <svg width="520" height="440" viewBox="0 0 520 440">
                <ellipse cx="260" cy="340" rx="220" ry="56" fill="#E6ECF0" stroke={props.colorAzulejoPrimario} strokeWidth="6" />
                <rect x="115" y="185" width="290" height="145" rx="14" fill="#D49A48" stroke={props.colorTinta} strokeWidth="6" />
              </svg>
            )}
          </div>
        )}

        {escena.tipo === 'cuatro_fichas' && (() => {
          const nms = escena.nombresLista && escena.nombresLista.length ? escena.nombresLista : ['Archivo 1', 'Archivo 2', 'Archivo 3', 'Archivo 4'];
          return (
            <div style={{ width: '100%', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 28 }}>
              {nms.slice(0, 4).map((nom, idx) => (
                <div
                  key={idx}
                  style={{
                    backgroundColor: '#FFFDF7',
                    border: `5px solid ${props.colorAzulejoPrimario}`,
                    borderRadius: 14,
                    padding: '34px 18px',
                    textAlign: 'center',
                    color: props.colorTinta,
                    fontSize: 32,
                    fontWeight: 900,
                    fontFamily: 'Georgia, serif',
                    boxShadow: '0 10px 20px rgba(0,0,0,0.12)',
                  }}
                >
                  {nom}
                </div>
              ))}
            </div>
          );
        })()}

        {escena.tipo === 'trio_emblemas' && (() => {
          const nms = escena.nombresLista && escena.nombresLista.length ? escena.nombresLista : ['HISTORIA', 'ARTE', 'MURCIA'];
          return (
            <div style={{ display: 'flex', justifyContent: 'space-around', width: '100%', gap: 20 }}>
              {nms.slice(0, 3).map((nom, idx) => (
                <div
                  key={idx}
                  style={{
                    flex: 1,
                    backgroundColor: '#FAF4E6',
                    border: `5px solid ${props.colorOcre}`,
                    borderRadius: 18,
                    padding: '64px 12px',
                    textAlign: 'center',
                    transform: `translateY(${Math.sin(frame / 10 + idx) * 10}px)`,
                  }}
                >
                  <div style={{ color: props.colorAzulejoPrimario, fontSize: 30, fontWeight: 900, fontFamily: 'Georgia, serif' }}>
                    {nom}
                  </div>
                </div>
              ))}
            </div>
          );
        })()}
      </div>

      {/* Tarjeta inferior de subtítulo fijo / narración */}
      <div style={{ position: 'absolute', bottom: 265, left: 145, right: 145, display: 'flex', justifyContent: 'center' }}>
        <div
          style={{
            width: '100%',
            backgroundColor: '#FFFDF7',
            border: `4px solid ${props.colorAzulejoPrimario}`,
            borderRadius: 12,
            padding: '22px 30px',
            textAlign: 'center',
            color: props.colorTinta,
            fontSize: 36,
            fontWeight: 900,
            fontFamily: 'Georgia, serif',
            boxShadow: '0 12px 24px rgba(0,0,0,0.18)',
          }}
        >
          {escena.textoTarjetaInferior}
        </div>
      </div>

      <CortinaAzulejos3D frame={frame} primario={props.colorAzulejoPrimario} ocre={props.colorOcre} />
    </AbsoluteFill>
  );
};

export const AzulejoMurciano: React.FC<AzulejoMurcianoProps> = (props) => {
  const { fps } = useVideoConfig();
  let cursor = 0;

  return (
    <AbsoluteFill style={{ backgroundColor: '#F3EDE0' }}>
      {props.escenas.map((esc) => {
        const from = cursor;
        const dur = Math.max(Math.round(fps * 1.5), Math.round(esc.duracionSeg * fps));
        cursor += dur;
        return (
          <Sequence key={esc.id} from={from} durationInFrames={dur}>
            <EscenaAzulejoRenderer escena={esc} props={props} />
          </Sequence>
        );
      })}
      {props.audioVozSrc && <Audio src={resolveSrc(props.audioVozSrc)} volume={1.0} />}
      {props.audioMusicaSrc && <Audio src={resolveSrc(props.audioMusicaSrc)} volume={props.volumenMusica ?? 0.16} loop />}
    </AbsoluteFill>
  );
};