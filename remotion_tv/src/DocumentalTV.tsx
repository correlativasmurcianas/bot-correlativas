import React from 'react';
import {
  AbsoluteFill,
  Img,
  Sequence,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';

export interface EscenaTV {
  imgSrc: string;
  titulo: string;
  cita: string;
}

export interface SubtituloTV {
  start: number;
  end: number;
  text: string;
}

export interface DocumentalTVProps {
  durationInFrames: number;
  cofradia: string;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  logoSrc: string;
  escudoSrc: string;
  origSrc: string;
  escenas: EscenaTV[];
  subtitulos: SubtituloTV[];
}

const MarcoTV: React.FC<{ logoSrc: string; escudoSrc: string; cofradia: string }> = ({
  logoSrc,
  escudoSrc,
  cofradia,
}) => {
  return (
    <AbsoluteFill style={{ pointerEvents: 'none' }}>
      {/* Marco editorial exterior dorado/granate */}
      <div
        style={{
          position: 'absolute',
          inset: 34,
          border: '2px solid rgba(212, 175, 55, 0.55)',
          boxShadow: 'inset 0 0 0 1px rgba(106, 27, 26, 0.6)',
        }}
      />
      {/* Cabecera fija discreta */}
      <div
        style={{
          position: 'absolute',
          top: 58,
          left: 64,
          right: 210,
          display: 'flex',
          flexDirection: 'column',
          gap: 6,
        }}
      >
        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 20,
            letterSpacing: 3,
            color: '#D4AF37',
            fontWeight: 700,
          }}
        >
          LAS CORRELATIVAS MURCIANAS • DOCUMENTAL
        </div>
        <div style={{ width: 140, height: 2, backgroundColor: '#8B2524' }} />
        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 24,
            color: '#F5F0E6',
            fontWeight: 700,
            textShadow: '0 2px 10px rgba(0,0,0,0.85)',
          }}
        >
          {cofradia}
        </div>
      </div>

      {logoSrc ? (
        <div
          style={{
            position: 'absolute',
            top: 56,
            right: 60,
            width: 112,
            height: 112,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            backgroundColor: 'rgba(244, 239, 230, 0.92)',
            borderRadius: 12,
            padding: 8,
            border: '2px solid #D4AF37',
          }}
        >
          <Img src={staticFile(logoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
        </div>
      ) : null}

      {escudoSrc ? (
        <div
          style={{
            position: 'absolute',
            bottom: 58,
            left: 62,
            width: 84,
            height: 84,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            backgroundColor: 'rgba(244, 239, 230, 0.90)',
            borderRadius: 10,
            padding: 6,
            border: '2px solid #6A1B1A',
          }}
        >
          <Img src={staticFile(escudoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

const IntroTV: React.FC<{
  cofradia: string;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  escenaFondo: string;
  introFrames: number;
}> = ({ cofradia, periodico, fechaDoc, anio, titular, escenaFondo, introFrames }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const sCard = spring({ frame, fps, config: { damping: 16, stiffness: 110 } });
  const op = interpolate(frame, [0, 14, Math.max(15, introFrames - 12), introFrames], [0, 1, 1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const bgScale = interpolate(frame, [0, introFrames], [1.02, 1.12], { extrapolateRight: 'clamp' });

  const anioInicio = anio > 1920 ? anio - 35 : 1860;
  const anioActual = Math.round(
    interpolate(frame, [6, Math.min(55, introFrames - 15)], [anioInicio, anio || 1900], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    })
  );

  return (
    <AbsoluteFill style={{ opacity: op, backgroundColor: '#120E0D' }}>
      {escenaFondo ? (
        <Img
          src={staticFile(escenaFondo)}
          style={{
            width: '100%',
            height: '100%',
            objectFit: 'cover',
            opacity: 0.28,
            filter: 'sepia(0.45) contrast(1.1)',
            transform: `scale(${bgScale})`,
          }}
        />
      ) : null}
      <AbsoluteFill
        style={{
          background: 'radial-gradient(circle at 50% 42%, rgba(45,18,16,0.55) 0%, rgba(12,9,8,0.94) 80%)',
          justifyContent: 'center',
          alignItems: 'center',
          padding: '0 85px',
          textAlign: 'center',
        }}
      >
        <div
          style={{
            transform: `scale(${0.92 + 0.08 * sCard})`,
            backgroundColor: 'rgba(20, 15, 14, 0.86)',
            border: '2px solid #D4AF37',
            borderRadius: 14,
            padding: '44px 38px',
            boxShadow: '0 24px 60px rgba(0,0,0,0.75)',
            width: '100%',
          }}
        >
          <div
            style={{
              fontFamily: 'Georgia, "Times New Roman", serif',
              fontSize: 96,
              fontWeight: 700,
              color: '#D4AF37',
              letterSpacing: 6,
              lineHeight: 1,
              marginBottom: 18,
            }}
          >
            {anio > 1800 ? anioActual : 'ARCHIVO'}
          </div>
          <div
            style={{
              fontFamily: 'Georgia, "Times New Roman", serif',
              fontSize: 23,
              color: '#E0A96D',
              letterSpacing: 2,
              textTransform: 'uppercase',
              marginBottom: 18,
            }}
          >
            {periodico || 'Hemeroteca Histórica'} {fechaDoc ? `• ${fechaDoc}` : ''}
          </div>
          <div style={{ width: 90, height: 3, backgroundColor: '#8B2524', margin: '0 auto 22px auto' }} />
          <div
            style={{
              fontFamily: 'Georgia, "Times New Roman", serif',
              fontSize: 42,
              fontWeight: 700,
              color: '#F5F0E6',
              lineHeight: 1.24,
            }}
          >
            {titular || cofradia}
          </div>
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

const EscenaBloqueTV: React.FC<{ escena: EscenaTV; idx: number; dur: number; periodico: string; fechaDoc: string }> = ({
  escena,
  idx,
  dur,
  periodico,
  fechaDoc,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const fade = interpolate(frame, [0, 14, Math.max(15, dur - 12), dur], [0, 1, 1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const zoom =
    idx % 2 === 0
      ? interpolate(frame, [0, dur], [1.02, 1.14], { extrapolateRight: 'clamp' })
      : interpolate(frame, [0, dur], [1.14, 1.03], { extrapolateRight: 'clamp' });
  const panX = idx % 2 === 0 ? interpolate(frame, [0, dur], [-18, 18]) : interpolate(frame, [0, dur], [18, -18]);
  const sBanner = spring({ frame: Math.max(0, frame - 6), fps, config: { damping: 15, stiffness: 120 } });

  return (
    <AbsoluteFill style={{ opacity: fade, backgroundColor: '#120E0D' }}>
      {/* Marco central documental */}
      <div
        style={{
          position: 'absolute',
          top: 235,
          left: 60,
          right: 60,
          bottom: 500,
          borderRadius: 12,
          overflow: 'hidden',
          border: '3px solid #6E2625',
          boxShadow: '0 22px 55px rgba(0,0,0,0.8)',
          backgroundColor: '#EAE4D8',
        }}
      >
        <Img
          src={staticFile(escena.imgSrc)}
          style={{
            width: '100%',
            height: '100%',
            objectFit: 'contain',
            transform: `scale(${zoom}) translateX(${panX}px)`,
          }}
        />
        <div
          style={{
            position: 'absolute',
            inset: 0,
            background: 'linear-gradient(180deg, rgba(0,0,0,0.12) 0%, rgba(0,0,0,0) 35%, rgba(16,10,9,0.75) 100%)',
          }}
        />
      </div>

      {/* Rótulo TV Lower-Third */}
      <div
        style={{
          position: 'absolute',
          left: 60,
          right: 60,
          bottom: 430,
          transform: `translateX(${(1 - sBanner) * -60}px)`,
          opacity: sBanner,
          backgroundColor: 'rgba(22, 16, 15, 0.93)',
          borderLeft: '8px solid #D4AF37',
          borderRadius: '0 10px 10px 0',
          padding: '18px 24px',
          boxShadow: '0 12px 30px rgba(0,0,0,0.65)',
        }}
      >
        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 18,
            color: '#D4AF37',
            letterSpacing: 1.5,
            textTransform: 'uppercase',
            marginBottom: 4,
          }}
        >
          {periodico || 'Archivo Histórico'} {fechaDoc ? `• ${fechaDoc}` : ''}
        </div>
        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 30,
            fontWeight: 700,
            color: '#F5F0E6',
            lineHeight: 1.25,
          }}
        >
          {escena.titulo}
        </div>
        {escena.cita ? (
          <div
            style={{
              fontFamily: 'Georgia, "Times New Roman", serif',
              fontSize: 22,
              fontStyle: 'italic',
              color: '#E5D8BF',
              marginTop: 8,
              lineHeight: 1.35,
            }}
          >
            {escena.cita}
          </div>
        ) : null}
      </div>
    </AbsoluteFill>
  );
};

const OutroPruebaTV: React.FC<{ origSrc: string; periodico: string; fechaDoc: string; dur: number }> = ({
  origSrc,
  periodico,
  fechaDoc,
  dur,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const fade = interpolate(frame, [0, 15], [0, 1], { extrapolateRight: 'clamp' });
  const zoomDoc = interpolate(frame, [0, dur], [1.0, 1.09], { extrapolateRight: 'clamp' });
  const sCta = spring({ frame: Math.max(0, frame - 18), fps, config: { damping: 14, stiffness: 120 } });

  return (
    <AbsoluteFill style={{ opacity: fade, backgroundColor: '#120E0D' }}>
      <div
        style={{
          position: 'absolute',
          top: 235,
          left: 60,
          right: 60,
          bottom: 470,
          backgroundColor: '#F4EFE6',
          borderRadius: 12,
          border: '3px solid #D4AF37',
          overflow: 'hidden',
          padding: 20,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          boxShadow: '0 24px 60px rgba(0,0,0,0.85)',
        }}
      >
        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 21,
            fontWeight: 700,
            color: '#6A1B1A',
            letterSpacing: 2,
            marginBottom: 12,
          }}
        >
          PRUEBA DOCUMENTAL ORIGINAL • {periodico.toUpperCase()} {fechaDoc ? `(${fechaDoc})` : ''}
        </div>
        {origSrc ? (
          <div style={{ flex: 1, width: '100%', overflow: 'hidden', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <Img
              src={staticFile(origSrc)}
              style={{
                maxWidth: '100%',
                maxHeight: '100%',
                objectFit: 'contain',
                transform: `scale(${zoomDoc})`,
              }}
            />
          </div>
        ) : null}
      </div>

      <div
        style={{
          position: 'absolute',
          left: 85,
          right: 85,
          bottom: 295,
          transform: `scale(${0.88 + 0.12 * sCta})`,
          opacity: sCta,
          backgroundColor: '#6A1B1A',
          border: '2px solid #D4AF37',
          borderRadius: 12,
          padding: '18px 24px',
          textAlign: 'center',
          boxShadow: '0 14px 35px rgba(0,0,0,0.7)',
        }}
      >
        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 26,
            fontWeight: 700,
            color: '#F5F0E6',
          }}
        >
          📂 Comenta «ARCHIVO» y recibe el original
        </div>
      </div>
    </AbsoluteFill>
  );
};

export const DocumentalTV: React.FC<DocumentalTVProps> = (props) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const tSec = frame / fps;

  const introFrames = Math.min(125, Math.floor(durationInFrames * 0.15));
  const outroFrames = Math.min(200, Math.floor(durationInFrames * 0.22));
  const bodyFrames = Math.max(60, durationInFrames - introFrames - outroFrames);

  const escenasValidas = (props.escenas && props.escenas.length > 0)
    ? props.escenas.slice(0, Math.max(1, Math.floor(bodyFrames / 45)))
    : [{ imgSrc: props.origSrc, titulo: props.titular, cita: '' }];

  const durPorEscena = Math.floor(bodyFrames / escenasValidas.length);
  const subActual = (props.subtitulos || []).find((s) => tSec >= s.start && tSec <= s.end);

  return (
    <AbsoluteFill style={{ backgroundColor: '#120E0D' }}>
      <Sequence from={0} durationInFrames={introFrames}>
        <IntroTV
          cofradia={props.cofradia}
          periodico={props.periodico}
          fechaDoc={props.fechaDoc}
          anio={props.anio}
          titular={props.titular}
          escenaFondo={escenasValidas[0]?.imgSrc || props.origSrc}
          introFrames={introFrames}
        />
      </Sequence>

      {escenasValidas.map((esc, i) => {
        const startF = introFrames + i * durPorEscena;
        const dF = i === escenasValidas.length - 1 ? bodyFrames - i * durPorEscena : durPorEscena;
        return (
          <Sequence key={i} from={startF} durationInFrames={Math.max(30, dF)}>
            <EscenaBloqueTV
              escena={esc}
              idx={i}
              dur={Math.max(30, dF)}
              periodico={props.periodico}
              fechaDoc={props.fechaDoc}
            />
          </Sequence>
        );
      })}

      <Sequence from={introFrames + bodyFrames} durationInFrames={outroFrames}>
        <OutroPruebaTV
          origSrc={props.origSrc || escenasValidas[escenasValidas.length - 1]?.imgSrc || ''}
          periodico={props.periodico}
          fechaDoc={props.fechaDoc}
          dur={outroFrames}
        />
      </Sequence>

      <MarcoTV logoSrc={props.logoSrc} escudoSrc={props.escudoSrc} cofradia={props.cofradia} />

      {/* Subtítulos documentales sincronizados con Whisper */}
      {subActual ? (
        <div
          style={{
            position: 'absolute',
            left: 80,
            right: 80,
            bottom: 168,
            display: 'flex',
            justifyContent: 'center',
          }}
        >
          <div
            style={{
              backgroundColor: 'rgba(18, 13, 12, 0.88)',
              border: '1px solid rgba(212, 175, 55, 0.55)',
              borderRadius: 10,
              padding: '12px 22px',
              fontFamily: 'Georgia, "Times New Roman", serif',
              fontSize: 34,
              fontWeight: 700,
              color: '#F5F0E6',
              textAlign: 'center',
              lineHeight: 1.28,
              boxShadow: '0 8px 24px rgba(0,0,0,0.75)',
            }}
          >
            {subActual.text}
          </div>
        </div>
      ) : null}

      {/* Barra de progreso documental inferior */}
      <div
        style={{
          position: 'absolute',
          left: 165,
          right: 65,
          bottom: 84,
          height: 5,
          backgroundColor: 'rgba(245, 240, 230, 0.18)',
          borderRadius: 3,
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            width: `${Math.min(100, (frame / Math.max(1, durationInFrames - 1)) * 100)}%`,
            height: '100%',
            backgroundColor: '#D4AF37',
          }}
        />
      </div>
    </AbsoluteFill>
  );
};
