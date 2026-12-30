import React, { useMemo } from 'react';
import {
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {
  CINEMA_EASE,
  CinemaAnnotate,
  CinemaAtmosphere,
  CinemaKaraokeSafe,
  CinemaProgressRail,
  FONT_SANS,
  FONT_SERIF,
  useFitTextSafe,
} from './CinemaKit';

export interface CuriosidadItem {
  numero: number;
  titulo: string;
  cuerpo: string;
  badgeTexto?: string;
  numeroContadorFinal?: number;
  unidadContador?: string;
  iconoTipo?: 'paso' | 'estantes' | 'cama' | 'reloj' | 'encuentro' | 'general';
}

export interface CuriosidadesCofradesProps {
  durationInFrames: number;
  cofradiaKey?: string;
  cofradiaNombre: string;
  colorTunica?: string;
  colorAcento?: string;
  colorFondo?: string;
  colorTexto?: string;
  tituloIntro?: string;
  subtituloIntro?: string;
  curiosidades: CuriosidadItem[];
  subtitulos?: Array<{ start: number; end: number; text: string }>;
  palabras?: Array<{ start: number; end: number; text: string }>;
  preguntaFinal?: string;
  ctaTexto?: string;
  logoSrc?: string;
  escudoSrc?: string;
}

const PALETA_FALLBACK = {
  tunica: '#B81D24',
  acento: '#D4B062',
  fondo: '#141210',
};

const NazarenosFilaSVG: React.FC<{ tunicaColor: string; acentoColor: string; cantidad?: number }> = ({
  tunicaColor,
  acentoColor,
  cantidad = 5,
}) => {
  const frame = useCurrentFrame();
  const indices = useMemo(() => Array.from({ length: cantidad }, (_, i) => i), [cantidad]);
  return (
    <svg viewBox={`0 0 ${cantidad * 110} 220`} style={{ width: '100%', height: '100%', overflow: 'visible' }}>
      {indices.map((idx) => {
        const bob = Math.sin(frame * 0.1 + idx * 0.8) * 3.5;
        return (
          <g key={idx} transform={`translate(${idx * 110 + 20}, ${bob})`}>
            <polygon points="35,30 10,140 60,140" fill={tunicaColor} stroke="#0a0a0a" strokeWidth="2" />
            <polygon points="10,140 60,140 68,210 2,210" fill={tunicaColor} stroke="#0a0a0a" strokeWidth="2" />
            <path d="M12,152 Q35,160 58,152" stroke={acentoColor} strokeWidth="4" fill="none" />
            <rect x="52" y="55" width="5" height="150" fill="#E8D8B8" />
            <circle cx="54.5" cy="48" r="5" fill="#FFE082" />
          </g>
        );
      })}
    </svg>
  );
};

const PasoTronoSVG: React.FC<{ tunicaColor: string; acentoColor: string }> = ({
  tunicaColor,
  acentoColor,
}) => {
  const frame = useCurrentFrame();
  const sway = Math.sin(frame * 0.08) * 3;
  return (
    <svg viewBox="0 0 460 300" style={{ width: '100%', height: '100%', transform: `translateY(${sway}px)` }}>
      <rect x="218" y="20" width="24" height="150" fill="#3D2010" />
      <rect x="180" y="55" width="100" height="20" fill="#3D2010" />
      <circle cx="230" cy="45" r="14" fill="#E0A96D" />
      <polygon points="216,70 244,70 256,160 204,160" fill={tunicaColor} />
      <rect x="65" y="115" width="14" height="30" fill="#FFF4D0" stroke={acentoColor} strokeWidth="3" />
      <rect x="381" y="115" width="14" height="30" fill="#FFF4D0" stroke={acentoColor} strokeWidth="3" />
      <polygon points="50,170 410,170 430,225 30,225" fill="#2D1508" stroke={acentoColor} strokeWidth="3.5" />
      <path d="M70,198 Q230,215 390,198" stroke={acentoColor} strokeWidth="4" fill="none" />
      <rect x="40" y="225" width="380" height="45" fill={tunicaColor} />
      <rect x="10" y="215" width="440" height="12" rx="3" fill="#6A3B18" stroke="#120B06" strokeWidth="2" />
    </svg>
  );
};

const CristoYacenteCamaSVG: React.FC<{ acentoColor: string }> = ({ acentoColor }) => (
  <svg viewBox="0 0 460 240" style={{ width: '100%', height: '100%' }}>
    <rect x="50" y="30" width="8" height="140" fill={acentoColor} />
    <circle cx="54" cy="22" r="7" fill="#FFCA28" />
    <rect x="402" y="30" width="8" height="140" fill={acentoColor} />
    <circle cx="406" cy="22" r="7" fill="#FFCA28" />
    <rect x="75" y="110" width="310" height="22" rx="3" fill="#EFE8D8" stroke="#3E2723" strokeWidth="2" />
    <path d="M85,125 Q230,138 375,125 L375,155 L85,155 Z" fill="#FAFAFA" />
    <rect x="80" y="155" width="300" height="42" fill="#1C1816" stroke={acentoColor} strokeWidth="2" />
  </svg>
);

const BarraSegmentada: React.FC<{
  totalSegmentos: number; segmentoActivo: number; colorAcento: string;
}> = ({ totalSegmentos, segmentoActivo, colorAcento }) => {
  const items = useMemo(() => Array.from({ length: totalSegmentos }, (_, i) => i), [totalSegmentos]);
  return (
    <div style={{ display: 'flex', gap: 8, width: '100%', paddingLeft: 72, paddingRight: 72, boxSizing: 'border-box' }}>
      {items.map((idx) => (
        <div
          key={idx}
          style={{
            flex: 1,
            height: 7,
            borderRadius: 4,
            backgroundColor: idx <= segmentoActivo ? colorAcento : 'rgba(255,255,255,0.22)',
            opacity: idx < segmentoActivo ? 1 : idx === segmentoActivo ? 0.92 : 0.36,
          }}
        />
      ))}
    </div>
  );
};

export const CuriosidadesCofrades: React.FC<CuriosidadesCofradesProps> = ({
  durationInFrames,
  cofradiaNombre,
  colorTunica,
  colorAcento,
  colorFondo,
  curiosidades,
  subtitulos = [],
  palabras = [],
  preguntaFinal = '¿Cuál te ha sorprendido más?',
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const cTunica = colorTunica || PALETA_FALLBACK.tunica;
  const cAcento = colorAcento || PALETA_FALLBACK.acento;
  const cFondo = colorFondo || PALETA_FALLBACK.fondo;

  const totalCuriosidades = Math.max(1, curiosidades.length);
  const framesIntro = Math.round(durationInFrames * 0.14);
  const framesFinal = Math.round(durationInFrames * 0.14);
  const framesPorCuriosidad = Math.max(1, Math.round((durationInFrames - framesIntro - framesFinal) / totalCuriosidades));
  const enIntro = frame < framesIntro;
  const enFinal = frame >= durationInFrames - framesFinal;
  const indexCuriosidad = enIntro
    ? 0
    : enFinal
      ? totalCuriosidades - 1
      : Math.min(totalCuriosidades - 1, Math.floor((frame - framesIntro) / framesPorCuriosidad));

  const curiosidadActiva = curiosidades[indexCuriosidad] || { numero: 1, titulo: cofradiaNombre, cuerpo: '' };
  const frameRel = enIntro ? frame : enFinal ? frame - (durationInFrames - framesFinal) : (frame - framesIntro) % framesPorCuriosidad;
  const animEntrada = spring({ frame: frameRel, fps, config: { damping: 14, stiffness: 120 } });

  const valorContador = useMemo(() => {
    if (!curiosidadActiva.numeroContadorFinal) return null;
    return Math.round(
      interpolate(frameRel, [6, Math.max(12, Math.min(45, framesPorCuriosidad - 10))], [0, curiosidadActiva.numeroContadorFinal], {
        extrapolateLeft: 'clamp',
        extrapolateRight: 'clamp',
        easing: CINEMA_EASE,
      }),
    );
  }, [curiosidadActiva, frameRel, framesPorCuriosidad]);

  const fsTituloCur = useFitTextSafe({
    text: curiosidadActiva.titulo,
    withinWidth: 860,
    fontFamily: FONT_SERIF,
    fontWeight: '900',
    maxFontSize: 50,
    minFontSize: 26,
    maxLines: 2,
  });

  const palabrasKaraoke = useMemo(() => {
    if (palabras.length > 0) {
      return palabras.map((p) => ({ texto: p.text, inicioSeg: p.start, finSeg: p.end }));
    }
    const out: Array<{ texto: string; inicioSeg: number; finSeg: number }> = [];
    for (const blk of subtitulos) {
      const toks = blk.text.trim().split(/\s+/).filter(Boolean);
      const step = Math.max(0.08, (blk.end - blk.start) / Math.max(1, toks.length));
      toks.forEach((tok, i) => {
        out.push({ texto: tok, inicioSeg: blk.start + i * step, finSeg: blk.start + (i + 1) * step });
      });
    }
    return out;
  }, [palabras, subtitulos]);

  return (
    <div style={{ position: 'relative', width: 1080, height: 1920, backgroundColor: cFondo, overflow: 'hidden' }}>
      <div
        style={{
          position: 'absolute',
          top: '-50%',
          left: '-50%',
          width: '200%',
          height: '200%',
          transform: `rotate(${(frame * 0.14) % 360}deg)`,
          background: 'repeating-conic-gradient(from 0deg, transparent 0deg 10deg, rgba(255,255,255,0.028) 10deg 20deg)',
          pointerEvents: 'none',
        }}
      />

      <div style={{ position: 'absolute', top: 198, left: 0, width: 1080, display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div style={{ textAlign: 'center', fontFamily: FONT_SANS, fontSize: 20, fontWeight: 800, letterSpacing: 3, color: cAcento, textTransform: 'uppercase' }}>
          {enIntro ? 'SEMANA SANTA DE MURCIA' : enFinal ? 'PARTICIPA CON TU ARCHIVO' : `CURIOSIDAD ${indexCuriosidad + 1} DE ${totalCuriosidades}`}
        </div>
        <BarraSegmentada totalSegmentos={totalCuriosidades} segmentoActivo={enIntro ? 0 : indexCuriosidad} colorAcento={cAcento} />
      </div>

      {enFinal ? (
        <div style={{ position: 'absolute', inset: 0, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', padding: '0 84px', boxSizing: 'border-box' }}>
          <h2 style={{ fontFamily: FONT_SERIF, fontSize: 46, fontWeight: 900, color: '#FAF7F2', textAlign: 'center', textTransform: 'uppercase', margin: '0 0 36px', lineHeight: 1.18, textShadow: '0 4px 18px rgba(0,0,0,0.8)' }}>
            <CinemaAnnotate type="underline" color={cAcento} strokeWidth={4} startFrame={6} durFrames={16}>
              {preguntaFinal}
            </CinemaAnnotate>
          </h2>
          <div style={{ display: 'flex', gap: 18, flexWrap: 'wrap', justifyContent: 'center', marginBottom: 40 }}>
            {Array.from({ length: totalCuriosidades }, (_, i) => i + 1).map((num, i) => {
              const esc = spring({ frame: Math.max(0, frameRel - i * 4), fps, config: { damping: 12, stiffness: 145 } });
              return (
                <div key={num} style={{ width: 90, height: 90, borderRadius: '50%', backgroundColor: i % 2 === 0 ? cTunica : '#2C221C', border: `3px solid ${cAcento}`, display: 'flex', alignItems: 'center', justifyContent: 'center', color: '#FFF8E7', fontSize: 42, fontWeight: 900, fontFamily: FONT_SANS, transform: `scale(${esc})`, boxShadow: '0 8px 24px rgba(0,0,0,0.5)' }}>
                  {num}
                </div>
              );
            })}
          </div>
          <div style={{ backgroundColor: cAcento, color: '#1A1208', padding: '14px 30px', borderRadius: 999, fontSize: 24, fontWeight: 900, fontFamily: FONT_SANS, textTransform: 'uppercase', letterSpacing: 1 }}>
            Cuéntamelo en comentarios
          </div>
        </div>
      ) : enIntro ? (
        <div style={{ position: 'absolute', top: 380, left: 72, right: 72, display: 'flex', flexDirection: 'column', alignItems: 'center', textAlign: 'center' }}>
          <div style={{ fontSize: 24, fontWeight: 800, fontFamily: FONT_SANS, letterSpacing: 4, color: '#FFF8E7', marginBottom: 16, opacity: 0.9 }}>MURCIA CAPITAL</div>
          <h1 style={{ fontFamily: FONT_SERIF, fontSize: 62, fontWeight: 900, lineHeight: 1.08, color: cAcento, textTransform: 'uppercase', margin: '0 0 28px', textShadow: '0 6px 24px rgba(0,0,0,0.8)' }}>
            {cofradiaNombre}
          </h1>
          <div style={{ backgroundColor: cTunica, color: '#FFFFFF', padding: '12px 28px', borderRadius: 999, fontSize: 22, fontWeight: 800, fontFamily: FONT_SANS, letterSpacing: 2, textTransform: 'uppercase', border: `2px solid ${cAcento}`, marginBottom: 56 }}>
            {totalCuriosidades} CURIOSIDADES DOCUMENTADAS
          </div>
          <div style={{ width: 560, height: 240 }}>
            <NazarenosFilaSVG tunicaColor={cTunica} acentoColor={cAcento} cantidad={5} />
          </div>
        </div>
      ) : (
        <div style={{ position: 'absolute', top: 360, left: 72, right: 72, display: 'flex', flexDirection: 'column', alignItems: 'center', textAlign: 'center', transform: `scale(${0.92 + 0.08 * animEntrada})`, opacity: animEntrada }}>
          <h2 style={{ fontFamily: FONT_SERIF, fontSize: fsTituloCur, fontWeight: 900, lineHeight: 1.14, color: '#FFFFFF', textTransform: 'uppercase', margin: '0 0 20px', textShadow: '0 4px 20px rgba(0,0,0,0.85)' }}>
            {curiosidadActiva.titulo}
          </h2>
          {valorContador !== null ? (
            <div style={{ margin: '24px 0' }}>
              <div style={{ width: 240, height: 240, borderRadius: '50%', backgroundColor: cAcento, color: '#1B120A', display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', boxShadow: '0 12px 36px rgba(0,0,0,0.6)', border: '6px solid #FFF8E7' }}>
                <span style={{ fontFamily: FONT_SANS, fontSize: 88, fontWeight: 900, lineHeight: 1 }}>{valorContador}</span>
                {curiosidadActiva.unidadContador && <span style={{ fontFamily: FONT_SANS, fontSize: 18, fontWeight: 800, textTransform: 'uppercase', letterSpacing: 1.5, marginTop: 4 }}>{curiosidadActiva.unidadContador}</span>}
              </div>
            </div>
          ) : (
            <div style={{ width: 440, height: 250, margin: '14px 0' }}>
              {curiosidadActiva.iconoTipo === 'cama' ? (
                <CristoYacenteCamaSVG acentoColor={cAcento} />
              ) : curiosidadActiva.iconoTipo === 'estantes' ? (
                <NazarenosFilaSVG tunicaColor={cTunica} acentoColor={cAcento} cantidad={4} />
              ) : (
                <PasoTronoSVG tunicaColor={cTunica} acentoColor={cAcento} />
              )}
            </div>
          )}
          {curiosidadActiva.badgeTexto && (
            <div style={{ backgroundColor: 'rgba(26, 20, 16, 0.92)', color: cAcento, border: `2.5px solid ${cAcento}`, borderRadius: 999, padding: '12px 28px', fontFamily: FONT_SANS, fontSize: 22, fontWeight: 800, textTransform: 'uppercase', letterSpacing: 1.5, boxShadow: '0 8px 24px rgba(0,0,0,0.4)', marginTop: 10 }}>
              {curiosidadActiva.badgeTexto}
            </div>
          )}
        </div>
      )}

      {!enFinal && <CinemaKaraokeSafe palabras={palabrasKaraoke} doradoHex={cAcento} cremaHex="#FFFFFF" bottomPx={292} />}
      <CinemaProgressRail colorHex={cAcento} bottomPx={208} marcaPie="@LASCORRELATIVASMURCIANAS" />
      <CinemaAtmosphere doradoHex={cAcento} opacidadGrano={0.22} />
    </div>
  );
};

export const defaultCuriosidadesProps: CuriosidadesCofradesProps = {
  durationInFrames: 900,
  cofradiaNombre: 'Cofradía de Jesús',
  colorTunica: '#4B2668',
  colorAcento: '#D4B062',
  colorFondo: '#140E1B',
  curiosidades: [
    { numero: 1, titulo: 'Los Salzillos en la Mañana', cuerpo: 'El Viernes Santo procesionan nueve pasos de Francisco Salzillo.', badgeTexto: 'VIERNES SANTO · 9 PASOS', iconoTipo: 'paso' },
    { numero: 2, titulo: 'Los Nazarenos y la Sená', cuerpo: 'Reparten habas tiernas, monas y caramelos desde el buche de la túnica.', badgeTexto: 'HABAS Y MONAS DE PASCUA', iconoTipo: 'estantes' },
    { numero: 3, titulo: 'Más de 100 Años de Historia', cuerpo: 'Conserva la misma devoción y solemnidad documentada desde el s. XVIII.', badgeTexto: 'SIGLOS DE DEVOCIÓN', numeroContadorFinal: 100, unidadContador: 'AÑOS' },
  ],
  preguntaFinal: '¿Cuál te ha sorprendido más?',
};
