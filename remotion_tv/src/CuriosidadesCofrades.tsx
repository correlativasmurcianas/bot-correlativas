import React, { useMemo } from 'react';
import {
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';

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
  tunica: '#B81D24', // Coloraos por defecto
  acento: '#D4B062',
  fondo: '#141210',
  texto: '#FAF7F2',
};

// ============================================================================
// 1. ILUSTRACIONES VECTORIALES NATIVAS (TALLA / ESTANTES / PASO / CIRIOS)
// ============================================================================

const NazarenosFilaSVG: React.FC<{
  tunicaColor: string;
  acentoColor: string;
  cantidad?: number;
}> = ({ tunicaColor, acentoColor, cantidad = 5 }) => {
  const indices = useMemo(
    () => Array.from({ length: cantidad }, (_, i) => i),
    [cantidad]
  );
  const anchoTotal = cantidad * 110;

  return (
    <svg
      viewBox={`0 0 ${anchoTotal} 220`}
      style={{ width: '100%', height: '100%', overflow: 'visible' }}
    >
      <defs>
        <linearGradient id="cirioGrad" x1="0%" y1="0%" x2="100%" y2="0%">
          <stop offset="0%" stopColor="#FFF8E7" />
          <stop offset="50%" stopColor="#FFE082" />
          <stop offset="100%" stopColor="#FFA000" />
        </linearGradient>
      </defs>
      {indices.map((idx) => {
        const x = idx * 110 + 20;
        return (
          <g key={idx} transform={`translate(${x}, 0)`}>
            {/* Capuz romo tradicional murciano */}
            <polygon
              points="35,30 10,140 60,140"
              fill={tunicaColor}
              stroke="#0a0a0a"
              strokeWidth="2"
            />
            {/* Abertura cara / capuz de estante */}
            <ellipse cx="35" cy="88" rx="8" ry="12" fill="#D7A17A" />
            {/* Túnica y enaguas almidonadas */}
            <polygon
              points="10,140 60,140 68,210 2,210"
              fill={tunicaColor}
              stroke="#0a0a0a"
              strokeWidth="2"
            />
            {/* Cíngulo / sená */}
            <path
              d="M12,152 Q35,160 58,152"
              stroke={acentoColor}
              strokeWidth="4"
              fill="none"
            />
            {/* Cirio o vara de estante */}
            <rect x="52" y="55" width="5" height="150" fill="#E8D8B8" />
            <circle cx="54.5" cy="48" r="5" fill="url(#cirioGrad)" />
          </g>
        );
      })}
    </svg>
  );
};

const PasoTronoSVG: React.FC<{
  tunicaColor: string;
  acentoColor: string;
}> = ({ tunicaColor, acentoColor }) => {
  return (
    <svg viewBox="0 0 460 300" style={{ width: '100%', height: '100%' }}>
      <defs>
        <linearGradient id="maderaTrono" x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stopColor="#4A2612" />
          <stop offset="50%" stopColor="#2D1508" />
          <stop offset="100%" stopColor="#1B0C04" />
        </linearGradient>
      </defs>
      {/* Cruz / Talla */}
      <rect x="218" y="20" width="24" height="150" fill="#3D2010" />
      <rect x="180" y="55" width="100" height="20" fill="#3D2010" />
      <circle cx="230" cy="45" r="14" fill="#E0A96D" />
      {/* Túnica imagen */}
      <polygon points="216,70 244,70 256,160 204,160" fill={tunicaColor} />
      {/* Faroles de esquina */}
      <rect x="65" y="115" width="14" height="30" fill="#FFF4D0" stroke={acentoColor} strokeWidth="3" />
      <line x1="72" y1="145" x2="72" y2="175" stroke={acentoColor} strokeWidth="4" />
      <rect x="381" y="115" width="14" height="30" fill="#FFF4D0" stroke={acentoColor} strokeWidth="3" />
      <line x1="388" y1="145" x2="388" y2="175" stroke={acentoColor} strokeWidth="4" />
      {/* Canastilla / Tarima del trono tallada */}
      <polygon points="50,170 410,170 430,225 30,225" fill="url(#maderaTrono)" stroke={acentoColor} strokeWidth="3.5" />
      {/* Relieve tallado dorado */}
      <path d="M70,198 Q230,215 390,198" stroke={acentoColor} strokeWidth="4" fill="none" />
      {/* Faldones */}
      <rect x="40" y="225" width="380" height="45" fill={tunicaColor} />
      {/* Burlas / varales salientes */}
      <rect x="10" y="215" width="440" height="12" rx="3" fill="#6A3B18" stroke="#120B06" strokeWidth="2" />
    </svg>
  );
};

const CristoYacenteCamaSVG: React.FC<{
  tunicaColor: string;
  acentoColor: string;
}> = ({ acentoColor }) => {
  return (
    <svg viewBox="0 0 460 240" style={{ width: '100%', height: '100%' }}>
      {/* Candelabros de cabecera y pie */}
      <rect x="50" y="30" width="8" height="140" fill={acentoColor} />
      <circle cx="54" cy="22" r="7" fill="#FFCA28" />
      <rect x="402" y="30" width="8" height="140" fill={acentoColor} />
      <circle cx="406" cy="22" r="7" fill="#FFCA28" />
      {/* Lecho / Cama procesional */}
      <rect x="75" y="110" width="310" height="22" rx="3" fill="#EFE8D8" stroke="#3E2723" strokeWidth="2" />
      {/* Sábana tallada / sudario */}
      <path d="M85,125 Q230,138 375,125 L375,155 L85,155 Z" fill="#FAFAFA" />
      {/* Silueta del Cristo yacente */}
      <path d="M125,110 Q145,95 165,110 L345,110 Q355,104 365,110" stroke="#8D6E63" strokeWidth="6" fill="none" />
      {/* Faldones de la cama */}
      <rect x="80" y="155" width="300" height="42" fill="#1C1816" stroke={acentoColor} strokeWidth="2" />
    </svg>
  );
};

// ============================================================================
// 2. FONDO RADIAL CINÉTICO CON ROTACIÓN CONTINUA SUAVE
// ============================================================================

const FondoRadialKinetico: React.FC<{
  colorFondo: string;
  colorAcento: string;
}> = ({ colorFondo, colorAcento }) => {
  const frame = useCurrentFrame();
  const rotacion = (frame * 0.18) % 360;

  return (
    <div
      style={{
        position: 'absolute',
        inset: 0,
        backgroundColor: colorFondo,
        overflow: 'hidden',
      }}
    >
      <div
        style={{
          position: 'absolute',
          top: '-50%',
          left: '-50%',
          width: '200%',
          height: '200%',
          transform: `rotate(${rotacion}deg)`,
          background: `repeating-conic-gradient(from 0deg, transparent 0deg 9deg, rgba(255,255,255,0.038) 9deg 18deg)`,
          pointerEvents: 'none',
        }}
      />
      {/* Viñeta oscura radial broadcast */}
      <div
        style={{
          position: 'absolute',
          inset: 0,
          background: `radial-gradient(circle at center, transparent 35%, rgba(0,0,0,0.72) 100%)`,
        }}
      />
    </div>
  );
};

// ============================================================================
// 3. BARRA DE PROGRESO SEGMENTADA (SEGURA ANTE OVERLAPS)
// ============================================================================

const BarraSegmentada: React.FC<{
  totalSegmentos: number;
  segmentoActivo: number;
  colorAcento: string;
  colorInactivo?: string;
}> = ({ totalSegmentos, segmentoActivo, colorAcento, colorInactivo = 'rgba(255,255,255,0.22)' }) => {
  const items = useMemo(
    () => Array.from({ length: totalSegmentos }, (_, i) => i),
    [totalSegmentos]
  );

  return (
    <div
      style={{
        display: 'flex',
        gap: 8,
        width: '100%',
        paddingLeft: 64,
        paddingRight: 64,
        boxSizing: 'border-box',
      }}
    >
      {items.map((idx) => {
        const estaLleno = idx < segmentoActivo;
        const esActual = idx === segmentoActivo;
        return (
          <div
            key={idx}
            style={{
              flex: 1,
              height: 7,
              borderRadius: 4,
              backgroundColor: estaLleno || esActual ? colorAcento : colorInactivo,
              opacity: estaLleno ? 1 : esActual ? 0.95 : 0.4,
              transition: 'all 0.2s ease',
            }}
          />
        );
      })}
    </div>
  );
};

// ============================================================================
// 4. SUBTÍTULOS KARAOKE EN ZONA SEGURA (y: 1320..1580, right >= 160)
// ============================================================================

const SubtitulosZonaSegura: React.FC<{
  bloques?: Array<{ start: number; end: number; text: string }>;
  colorAcento: string;
  segundoActual: number;
}> = ({ bloques = [], colorAcento, segundoActual }) => {
  const bloqueActivo = useMemo(() => {
    return bloques.find(
      (b) => segundoActual >= b.start && segundoActual <= b.end
    );
  }, [bloques, segundoActual]);

  if (!bloqueActivo) return null;

  return (
    <div
      style={{
        position: 'absolute',
        top: 1320,
        left: 64,
        right: 160, // Protegido contra iconos de Instagram Reels
        minHeight: 180,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        textAlign: 'center',
        pointerEvents: 'none',
      }}
    >
      <div
        style={{
          backgroundColor: 'rgba(12, 10, 9, 0.88)',
          padding: '14px 22px',
          borderRadius: 14,
          border: `1.5pt solid ${colorAcento}`,
          boxShadow: '0 8px 32px rgba(0,0,0,0.6)',
        }}
      >
        <span
          style={{
            fontFamily: 'system-ui, -apple-system, sans-serif',
            fontSize: 34,
            fontWeight: 800,
            lineHeight: 1.28,
            color: '#FFFFFF',
            textTransform: 'uppercase',
            letterSpacing: 0.5,
          }}
        >
          {bloqueActivo.text}
        </span>
      </div>
    </div>
  );
};

// ============================================================================
// 5. PANTALLA FINAL INTERACTIVA (CÍRCULOS 1..N PARA DETONAR COMENTARIOS)
// ============================================================================

const PantallaFinalInteractiva: React.FC<{
  totalOpciones: number;
  pregunta: string;
  colorAcento: string;
  tunicaColor: string;
}> = ({ totalOpciones, pregunta, colorAcento, tunicaColor }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const opciones = useMemo(
    () => Array.from({ length: totalOpciones }, (_, i) => i + 1),
    [totalOpciones]
  );

  return (
    <div
      style={{
        position: 'absolute',
        inset: 0,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        paddingLeft: 64,
        paddingRight: 160,
        boxSizing: 'border-box',
      }}
    >
      <h2
        style={{
          fontFamily: 'system-ui, sans-serif',
          fontSize: 48,
          fontWeight: 900,
          color: '#FAF7F2',
          textAlign: 'center',
          textTransform: 'uppercase',
          margin: 0,
          marginBottom: 36,
          lineHeight: 1.18,
          textShadow: '0 4px 18px rgba(0,0,0,0.8)',
        }}
      >
        {pregunta}
      </h2>

      {/* Círculos numerados interactivos estilo viral */}
      <div
        style={{
          display: 'flex',
          gap: 18,
          flexWrap: 'wrap',
          justifyContent: 'center',
          marginBottom: 44,
        }}
      >
        {opciones.map((num, i) => {
          const escala = spring({
            frame: frame - i * 4,
            fps,
            config: { damping: 12, stiffness: 140 },
          });

          return (
            <div
              key={num}
              style={{
                width: 90,
                height: 90,
                borderRadius: '50%',
                backgroundColor: i % 2 === 0 ? tunicaColor : '#2C221C',
                border: `3px solid ${colorAcento}`,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                color: '#FFF8E7',
                fontSize: 42,
                fontWeight: 900,
                fontFamily: 'system-ui, sans-serif',
                transform: `scale(${Math.max(0, escala)})`,
                boxShadow: '0 8px 24px rgba(0,0,0,0.5)',
              }}
            >
              {num}
            </div>
          );
        })}
      </div>

      <div
        style={{
          backgroundColor: colorAcento,
          color: '#1A1208',
          padding: '14px 28px',
          borderRadius: 999,
          fontSize: 26,
          fontWeight: 800,
          fontFamily: 'system-ui, sans-serif',
          textTransform: 'uppercase',
          letterSpacing: 1,
        }}
      >
        Cuéntamelo en comentarios ✍️
      </div>
    </div>
  );
};

// ============================================================================
// COMPONENTE PRINCIPAL: CuriosidadesCofrades
// ============================================================================

export const CuriosidadesCofrades: React.FC<CuriosidadesCofradesProps> = ({
  durationInFrames,
  cofradiaNombre,
  colorTunica,
  colorAcento,
  colorFondo,
  curiosidades,
  subtitulos = [],
  preguntaFinal = '¿Cuál te ha sorprendido más?',
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const cTunica = colorTunica || PALETA_FALLBACK.tunica;
  const cAcento = colorAcento || PALETA_FALLBACK.acento;
  const cFondo = colorFondo || PALETA_FALLBACK.fondo;

  const totalCuriosidades = Math.max(1, curiosidades.length);
  // Distribución del tiempo: 14% intro, 72% curiosidades divididas, 14% final interactivo
  const framesIntro = Math.round(durationInFrames * 0.14);
  const framesFinal = Math.round(durationInFrames * 0.14);
  const framesCuerpo = durationInFrames - framesIntro - framesFinal;
  const framesPorCuriosidad = Math.round(framesCuerpo / totalCuriosidades);

  const segundoActual = frame / fps;

  // Estado del segmento activo
  const enIntro = frame < framesIntro;
  const enFinal = frame >= durationInFrames - framesFinal;
  const indexCuriosidad = enIntro
    ? 0
    : enFinal
    ? totalCuriosidades - 1
    : Math.min(
        totalCuriosidades - 1,
        Math.floor((frame - framesIntro) / framesPorCuriosidad)
      );

  const curiosidadActiva = curiosidades[indexCuriosidad] || {
    numero: 1,
    titulo: cofradiaNombre,
    cuerpo: '',
    badgeTexto: '',
  };

  const frameRelativoCuriosidad = enIntro
    ? frame
    : enFinal
    ? frame - (durationInFrames - framesFinal)
    : (frame - framesIntro) % framesPorCuriosidad;

  // Animación suave de entrada de cada escena
  const animEntrada = spring({
    frame: frameRelativoCuriosidad,
    fps,
    config: { damping: 14, stiffness: 120 },
  });

  // Animación del contador numérico (si existe)
  const valorContador = useMemo(() => {
    if (!curiosidadActiva.numeroContadorFinal) return null;
    const progreso = interpolate(
      frameRelativoCuriosidad,
      [6, Math.min(45, framesPorCuriosidad - 10)],
      [0, curiosidadActiva.numeroContadorFinal],
      { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' }
    );
    return Math.round(progreso);
  }, [curiosidadActiva, frameRelativoCuriosidad, framesPorCuriosidad]);

  return (
    <div
      style={{
        position: 'relative',
        width: 1080,
        height: 1920,
        backgroundColor: cFondo,
        overflow: 'hidden',
      }}
    >
      {/* 1. Fondo radial cinético continuo */}
      <FondoRadialKinetico colorFondo={cFondo} colorAcento={cAcento} />

      {/* 2. Marca de agua permanente en zona segura */}
      <div
        style={{
          position: 'absolute',
          top: 252,
          right: 70,
          fontFamily: 'system-ui, sans-serif',
          fontSize: 18,
          fontWeight: 700,
          letterSpacing: 1.5,
          color: 'rgba(255, 255, 255, 0.45)',
          textTransform: 'uppercase',
          pointerEvents: 'none',
        }}
      >
        @lascorrelativasmurcianas
      </div>

      {/* 3. Cabecera y barra segmentada (y: 248..360) */}
      <div
        style={{
          position: 'absolute',
          top: 252,
          left: 0,
          width: 1080,
          display: 'flex',
          flexDirection: 'column',
          gap: 12,
        }}
      >
        <div
          style={{
            textAlign: 'center',
            fontFamily: 'system-ui, sans-serif',
            fontSize: 20,
            fontWeight: 800,
            letterSpacing: 3,
            color: cAcento,
            textTransform: 'uppercase',
          }}
        >
          {enIntro
            ? 'SEMANA SANTA DE MURCIA'
            : enFinal
            ? 'PARTICIPA CON TU ARCHIVO'
            : `CURIOSIDAD ${indexCuriosidad + 1} DE ${totalCuriosidades}`}
        </div>
        <BarraSegmentada
          totalSegmentos={totalCuriosidades}
          segmentoActivo={enIntro ? 0 : indexCuriosidad}
          colorAcento={cAcento}
        />
      </div>

      {/* 4. Escena central: Intro, Curiosidades o Final */}
      {enFinal ? (
        <PantallaFinalInteractiva
          totalOpciones={totalCuriosidades}
          pregunta={preguntaFinal}
          colorAcento={cAcento}
          tunicaColor={cTunica}
        />
      ) : enIntro ? (
        /* ESCENA INTRO */
        <div
          style={{
            position: 'absolute',
            top: 420,
            left: 64,
            right: 64,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            textAlign: 'center',
          }}
        >
          <div
            style={{
              fontSize: 26,
              fontWeight: 800,
              fontFamily: 'system-ui, sans-serif',
              letterSpacing: 4,
              color: '#FFF8E7',
              marginBottom: 16,
              opacity: 0.9,
            }}
          >
            REGIÓN DE MURCIA
          </div>
          <h1
            style={{
              fontFamily: 'system-ui, sans-serif',
              fontSize: 66,
              fontWeight: 900,
              lineHeight: 1.08,
              color: cAcento,
              textTransform: 'uppercase',
              margin: 0,
              marginBottom: 28,
              textShadow: '0 6px 24px rgba(0,0,0,0.8)',
            }}
          >
            {cofradiaNombre}
          </h1>
          <div
            style={{
              backgroundColor: cTunica,
              color: '#FFFFFF',
              padding: '12px 26px',
              borderRadius: 999,
              fontSize: 22,
              fontWeight: 800,
              fontFamily: 'system-ui, sans-serif',
              letterSpacing: 2,
              textTransform: 'uppercase',
              border: `2px solid ${cAcento}`,
              marginBottom: 60,
            }}
          >
            {totalCuriosidades} CURIOSIDADES QUE NO ESPERAS
          </div>
          <div style={{ width: 560, height: 260 }}>
            <NazarenosFilaSVG
              tunicaColor={cTunica}
              acentoColor={cAcento}
              cantidad={5}
            />
          </div>
        </div>
      ) : (
        /* ESCENA CURIOSIDAD ACTIVA (y: 380..1200) */
        <div
          style={{
            position: 'absolute',
            top: 380,
            left: 64,
            right: 64,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            textAlign: 'center',
            transform: `scale(${Math.max(0.85, Math.min(1, animEntrada))})`,
            opacity: Math.max(0, Math.min(1, animEntrada)),
          }}
        >
          {/* Titular de la curiosidad */}
          <h2
            style={{
              fontFamily: 'system-ui, sans-serif',
              fontSize: 54,
              fontWeight: 900,
              lineHeight: 1.12,
              color: '#FFFFFF',
              textTransform: 'uppercase',
              margin: 0,
              marginBottom: 18,
              textShadow: '0 4px 20px rgba(0,0,0,0.85)',
            }}
          >
            {curiosidadActiva.titulo}
          </h2>

          {/* Contador grande o ilustración según datos */}
          {valorContador !== null ? (
            <div style={{ margin: '24px 0' }}>
              <div
                style={{
                  width: 240,
                  height: 240,
                  borderRadius: '50%',
                  backgroundColor: cAcento,
                  color: '#1B120A',
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  justifyContent: 'center',
                  boxShadow: '0 12px 36px rgba(0,0,0,0.6)',
                  border: '6px solid #FFF8E7',
                }}
              >
                <span
                  style={{
                    fontFamily: 'system-ui, sans-serif',
                    fontSize: 88,
                    fontWeight: 900,
                    lineHeight: 1,
                  }}
                >
                  {valorContador}
                </span>
                {curiosidadActiva.unidadContador && (
                  <span
                    style={{
                      fontFamily: 'system-ui, sans-serif',
                      fontSize: 18,
                      fontWeight: 800,
                      textTransform: 'uppercase',
                      letterSpacing: 1.5,
                      marginTop: 4,
                    }}
                  >
                    {curiosidadActiva.unidadContador}
                  </span>
                )}
              </div>
            </div>
          ) : (
            <div style={{ width: 440, height: 260, margin: '14px 0' }}>
              {curiosidadActiva.iconoTipo === 'cama' ? (
                <CristoYacenteCamaSVG
                  tunicaColor={cTunica}
                  acentoColor={cAcento}
                />
              ) : curiosidadActiva.iconoTipo === 'estantes' ? (
                <NazarenosFilaSVG
                  tunicaColor={cTunica}
                  acentoColor={cAcento}
                  cantidad={4}
                />
              ) : (
                <PasoTronoSVG tunicaColor={cTunica} acentoColor={cAcento} />
              )}
            </div>
          )}

          {/* Píldora de dato clave destacada */}
          {curiosidadActiva.badgeTexto && (
            <div
              style={{
                backgroundColor: 'rgba(26, 20, 16, 0.92)',
                color: cAcento,
                border: `2.5px solid ${cAcento}`,
                borderRadius: 999,
                padding: '12px 28px',
                fontFamily: 'system-ui, sans-serif',
                fontSize: 24,
                fontWeight: 800,
                textTransform: 'uppercase',
                letterSpacing: 1.5,
                boxShadow: '0 8px 24px rgba(0,0,0,0.4)',
                marginTop: 6,
              }}
            >
              {curiosidadActiva.badgeTexto}
            </div>
          )}
        </div>
      )}

      {/* 5. Subtítulos dinámicos protegidos de solapamiento */}
      {!enFinal && (
        <SubtitulosZonaSegura
          bloques={subtitulos}
          colorAcento={cAcento}
          segundoActual={segundoActual}
        />
      )}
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
    {
      numero: 1,
      titulo: 'Los Salzillos en la Mañana',
      cuerpo: 'El Viernes Santo procesionan nueve pasos de Francisco Salzillo.',
      badgeTexto: 'VIERNES SANTO · 9 PASOS',
      iconoTipo: 'paso',
    },
    {
      numero: 2,
      titulo: 'Los Nazarenos y la Sená',
      cuerpo: 'Reparten habas tiernas, monas y caramelos desde el buche de la túnica.',
      badgeTexto: 'HABAS Y MONAS DE PASCUA',
      iconoTipo: 'estantes',
    },
    {
      numero: 3,
      titulo: 'Más de 100 Años de Historia',
      cuerpo: 'Conserva la misma devoción y solemnidad documentada desde el s. XVIII.',
      badgeTexto: 'SIGLOS DE DEVOCIÓN',
      numeroContadorFinal: 100,
      unidadContador: 'AÑOS',
    },
  ],
  preguntaFinal: '¿Cuál te ha sorprendido más?',
};