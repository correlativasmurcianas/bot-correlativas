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
  epocaNombre: string;
  titular: string;
  logoSrc: string;
  escudoSrc: string;
  origSrc: string;
  estudioSrc: string;
  torreSrc: string;
  escenas: EscenaTV[];
  subtitulos: SubtituloTV[];
}

const OrnamentoEsquina: React.FC<{ pos: 'tl' | 'tr' | 'bl' | 'br' }> = ({ pos }) => {
  const rot = pos === 'tl' ? 0 : pos === 'tr' ? 90 : pos === 'br' ? 180 : 270;
  const stylePos: React.CSSProperties = {
    position: 'absolute',
    width: 44,
    height: 44,
    top: pos.startsWith('t') ? 10 : undefined,
    bottom: pos.startsWith('b') ? 10 : undefined,
    left: pos.endsWith('l') ? 10 : undefined,
    right: pos.endsWith('r') ? 10 : undefined,
    transform: `rotate(${rot}deg)`,
    pointerEvents: 'none',
  };
  return (
    <svg viewBox="0 0 64 64" style={stylePos}>
      <path d="M4 36 L4 4 L36 4" fill="none" stroke="#6E2625" strokeWidth="3.5" />
      <path d="M12 26 C12 14, 14 12, 26 12" fill="none" stroke="#D4AF37" strokeWidth="2.5" />
      <circle cx="12" cy="12" r="3.5" fill="#6E2625" />
    </svg>
  );
};

const FondoEstudioEpoca: React.FC<{ estudioSrc: string }> = ({ estudioSrc }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const scale = interpolate(frame, [0, durationInFrames], [1.03, 1.11], { extrapolateRight: 'clamp' });
  const panX = interpolate(frame, [0, durationInFrames], [-14, 14]);
  const pulsoLuz = 0.96 + 0.04 * Math.sin(frame * 0.14);

  return (
    <AbsoluteFill style={{ backgroundColor: '#1E1512' }}>
      {estudioSrc ? (
        <Img
          src={staticFile(estudioSrc)}
          style={{
            width: '100%',
            height: '100%',
            objectFit: 'cover',
            transform: `scale(${scale}) translateX(${panX}px)`,
            filter: `brightness(${pulsoLuz}) saturate(0.95)`,
          }}
        />
      ) : null}
      <AbsoluteFill
        style={{
          background:
            'linear-gradient(180deg, rgba(22,14,11,0.58) 0%, rgba(28,18,14,0.28) 38%, rgba(20,12,10,0.72) 100%)',
        }}
      />
    </AbsoluteFill>
  );
};

const MarcoMurciano: React.FC<{
  logoSrc: string;
  escudoSrc: string;
  cofradia: string;
  epocaNombre: string;
}> = ({ logoSrc, escudoSrc, cofradia, epocaNombre }) => {
  return (
    <AbsoluteFill style={{ pointerEvents: 'none' }}>
      <div
        style={{
          position: 'absolute',
          inset: 30,
          border: '2px solid rgba(212, 175, 55, 0.7)',
          boxShadow: 'inset 0 0 0 2px rgba(110, 38, 37, 0.85)',
        }}
      />
      <div
        style={{
          position: 'absolute',
          top: 52,
          left: 56,
          right: 200,
          backgroundColor: 'rgba(244, 239, 230, 0.93)',
          border: '2px solid #6E2625',
          borderLeft: '8px solid #6E2625',
          borderRadius: '0 10px 10px 0',
          padding: '12px 18px',
          boxShadow: '0 10px 26px rgba(0,0,0,0.45)',
        }}
      >
        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 17,
            letterSpacing: 2,
            color: '#5A4A42',
            fontWeight: 700,
          }}
        >
          LAS CORRELATIVAS MURCIANAS {epocaNombre ? `• ${epocaNombre.toUpperCase()}` : ''}
        </div>
        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 24,
            color: '#6A1B1A',
            fontWeight: 700,
            marginTop: 4,
          }}
        >
          {cofradia}
        </div>
      </div>

      {logoSrc ? (
        <div
          style={{
            position: 'absolute',
            top: 52,
            right: 54,
            width: 112,
            height: 112,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            backgroundColor: '#F4EFE6',
            borderRadius: 10,
            padding: 8,
            border: '2px solid #6E2625',
            boxShadow: '0 8px 20px rgba(0,0,0,0.45)',
          }}
        >
          <Img src={staticFile(logoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
        </div>
      ) : null}

      {escudoSrc ? (
        <div
          style={{
            position: 'absolute',
            bottom: 52,
            left: 56,
            width: 88,
            height: 88,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            backgroundColor: '#F4EFE6',
            borderRadius: 10,
            padding: 6,
            border: '2px solid #6E2625',
            boxShadow: '0 8px 20px rgba(0,0,0,0.45)',
          }}
        >
          <Img src={staticFile(escudoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

const IntroBarrocoTV: React.FC<{
  cofradia: string;
  periodico: string;
  fechaDoc: string;
  anio: number;
  epocaNombre: string;
  titular: string;
  torreSrc: string;
  introFrames: number;
}> = ({ periodico, fechaDoc, anio, epocaNombre, titular, torreSrc, introFrames }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const sCard = spring({ frame, fps, config: { damping: 16, stiffness: 110 } });
  const op = interpolate(frame, [0, 14, Math.max(15, introFrames - 12), introFrames], [0, 1, 1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  const anioBase = anio > 1920 ? anio - 30 : 1860;
  const anioTicker = Math.round(
    interpolate(frame, [6, Math.min(54, introFrames - 14)], [anioBase, anio || 1900], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    })
  );

  return (
    <AbsoluteFill style={{ opacity: op, justifyContent: 'center', alignItems: 'center', padding: '0 76px' }}>
      <div
        style={{
          transform: `scale(${0.92 + 0.08 * sCard})`,
          position: 'relative',
          width: '100%',
          backgroundColor: '#EDE1C8',
          border: '3px solid #6E2625',
          borderRadius: 14,
          padding: '44px 36px',
          textAlign: 'center',
          boxShadow: '0 28px 65px rgba(0,0,0,0.75)',
          overflow: 'hidden',
        }}
      >
        {torreSrc ? (
          <Img
            src={staticFile(torreSrc)}
            style={{
              position: 'absolute',
              inset: 0,
              width: '100%',
              height: '100%',
              objectFit: 'cover',
              opacity: 0.16,
              filter: 'sepia(0.85) contrast(1.1)',
            }}
          />
        ) : null}
        <OrnamentoEsquina pos="tl" />
        <OrnamentoEsquina pos="tr" />
        <OrnamentoEsquina pos="bl" />
        <OrnamentoEsquina pos="br" />

        <div style={{ position: 'relative' }}>
          <div
            style={{
              fontFamily: 'Georgia, "Times New Roman", serif',
              fontSize: 20,
              fontWeight: 700,
              color: '#5A4A42',
              letterSpacing: 2.5,
              textTransform: 'uppercase',
              marginBottom: 10,
            }}
          >
            MURCIA • {epocaNombre || 'CRÓNICA HISTÓRICA'}
          </div>
          <div
            style={{
              fontFamily: 'Georgia, "Times New Roman", serif',
              fontSize: 96,
              fontWeight: 700,
              color: '#6A1B1A',
              letterSpacing: 4,
              lineHeight: 1,
              marginBottom: 14,
            }}
          >
            {anio > 1800 ? anioTicker : 'MURCIA'}
          </div>
          <div
            style={{
              fontFamily: 'Georgia, "Times New Roman", serif',
              fontSize: 22,
              fontStyle: 'italic',
              color: '#3B322E',
              marginBottom: 18,
            }}
          >
            {periodico || 'Hemeroteca Murciana'} {fechaDoc ? `• ${fechaDoc}` : ''}
          </div>
          <div style={{ width: 92, height: 3, backgroundColor: '#6E2625', margin: '0 auto 20px auto' }} />
          <div
            style={{
              fontFamily: 'Georgia, "Times New Roman", serif',
              fontSize: 38,
              fontWeight: 700,
              color: '#2A2421',
              lineHeight: 1.25,
            }}
          >
            {titular}
          </div>
        </div>
      </div>
    </AbsoluteFill>
  );
};

const EscenaBarrocaTV: React.FC<{
  escena: EscenaTV;
  idx: number;
  dur: number;
  periodico: string;
  fechaDoc: string;
}> = ({ escena, idx, dur, periodico, fechaDoc }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const fade = interpolate(frame, [0, 14, Math.max(15, dur - 12), dur], [0, 1, 1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const zoom =
    idx % 2 === 0
      ? interpolate(frame, [0, dur], [1.02, 1.13], { extrapolateRight: 'clamp' })
      : interpolate(frame, [0, dur], [1.13, 1.03], { extrapolateRight: 'clamp' });
  const panX = idx % 2 === 0 ? interpolate(frame, [0, dur], [-14, 14]) : interpolate(frame, [0, dur], [14, -14]);
  const sRotulo = spring({ frame: Math.max(0, frame - 6), fps, config: { damping: 15, stiffness: 120 } });

  return (
    <AbsoluteFill style={{ opacity: fade }}>
      {/* Marco de papiro y granate sobre el escritorio histórico */}
      <div
        style={{
          position: 'absolute',
          top: 215,
          left: 58,
          right: 58,
          bottom: 510,
          backgroundColor: '#EDE1C8',
          border: '3px solid #6E2625',
          borderRadius: 12,
          padding: 18,
          boxShadow: '0 24px 55px rgba(0,0,0,0.7)',
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            width: '100%',
            height: '100%',
            overflow: 'hidden',
            borderRadius: 6,
            border: '2px solid #8C7369',
            backgroundColor: '#F4EFE6',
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
        </div>
        <OrnamentoEsquina pos="tl" />
        <OrnamentoEsquina pos="tr" />
        <OrnamentoEsquina pos="bl" />
        <OrnamentoEsquina pos="br" />
      </div>

      {/* Rótulo documental en pergamino */}
      <div
        style={{
          position: 'absolute',
          left: 58,
          right: 58,
          bottom: 390,
          transform: `translateX(${(1 - sRotulo) * -55}px)`,
          opacity: sRotulo,
          backgroundColor: 'rgba(244, 239, 230, 0.96)',
          border: '2px solid #6E2625',
          borderLeft: '10px solid #6E2625',
          borderRadius: '0 10px 10px 0',
          padding: '16px 22px',
          boxShadow: '0 12px 30px rgba(0,0,0,0.55)',
        }}
      >
        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 17,
            color: '#5A4A42',
            letterSpacing: 1.5,
            fontWeight: 700,
            textTransform: 'uppercase',
            marginBottom: 4,
          }}
        >
          {periodico || 'Archivo Histórico'} {fechaDoc ? `• ${fechaDoc}` : ''}
        </div>
        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 28,
            fontWeight: 700,
            color: '#6A1B1A',
            lineHeight: 1.22,
          }}
        >
          {escena.titulo}
        </div>
        {escena.cita ? (
          <div
            style={{
              fontFamily: 'Georgia, "Times New Roman", serif',
              fontSize: 21,
              fontStyle: 'italic',
              color: '#2A2421',
              marginTop: 7,
              lineHeight: 1.32,
            }}
          >
            {escena.cita}
          </div>
        ) : null}
      </div>
    </AbsoluteFill>
  );
};

const OutroPruebaBarroca: React.FC<{ origSrc: string; periodico: string; fechaDoc: string; dur: number }> = ({
  origSrc,
  periodico,
  fechaDoc,
  dur,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const fade = interpolate(frame, [0, 15], [0, 1], { extrapolateRight: 'clamp' });
  const zoomDoc = interpolate(frame, [0, dur], [1.0, 1.09], { extrapolateRight: 'clamp' });
  const sCta = spring({ frame: Math.max(0, frame - 16), fps, config: { damping: 14, stiffness: 120 } });

  return (
    <AbsoluteFill style={{ opacity: fade }}>
      <div
        style={{
          position: 'absolute',
          top: 215,
          left: 58,
          right: 58,
          bottom: 450,
          backgroundColor: '#EDE1C8',
          borderRadius: 12,
          border: '3px solid #6E2625',
          overflow: 'hidden',
          padding: 22,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          boxShadow: '0 24px 60px rgba(0,0,0,0.78)',
        }}
      >
        <OrnamentoEsquina pos="tl" />
        <OrnamentoEsquina pos="tr" />
        <OrnamentoEsquina pos="bl" />
        <OrnamentoEsquina pos="br" />
        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 21,
            fontWeight: 700,
            color: '#6A1B1A',
            letterSpacing: 1.8,
            marginBottom: 12,
          }}
        >
          PRUEBA DOCUMENTAL ORIGINAL • {periodico.toUpperCase()} {fechaDoc ? `(${fechaDoc})` : ''}
        </div>
        {origSrc ? (
          <div style={{ flex: 1, width: '100%', overflow: 'hidden', display: 'flex', alignItems: 'center', justifyContent: 'center', border: '2px solid #8C7369', backgroundColor: '#F4EFE6' }}>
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
          left: 82,
          right: 82,
          bottom: 292,
          transform: `scale(${0.88 + 0.12 * sCta})`,
          opacity: sCta,
          backgroundColor: '#6A1B1A',
          border: '2px solid #D4AF37',
          borderRadius: 10,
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
    <AbsoluteFill>
      <FondoEstudioEpoca estudioSrc={props.estudioSrc} />

      <Sequence from={0} durationInFrames={introFrames}>
        <IntroBarrocoTV
          cofradia={props.cofradia}
          periodico={props.periodico}
          fechaDoc={props.fechaDoc}
          anio={props.anio}
          epocaNombre={props.epocaNombre}
          titular={props.titular}
          torreSrc={props.torreSrc}
          introFrames={introFrames}
        />
      </Sequence>

      {escenasValidas.map((esc, i) => {
        const startF = introFrames + i * durPorEscena;
        const dF = i === escenasValidas.length - 1 ? bodyFrames - i * durPorEscena : durPorEscena;
        return (
          <Sequence key={i} from={startF} durationInFrames={Math.max(30, dF)}>
            <EscenaBarrocaTV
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
        <OutroPruebaBarroca
          origSrc={props.origSrc || escenasValidas[escenasValidas.length - 1]?.imgSrc || ''}
          periodico={props.periodico}
          fechaDoc={props.fechaDoc}
          dur={outroFrames}
        />
      </Sequence>

      <MarcoMurciano
        logoSrc={props.logoSrc}
        escudoSrc={props.escudoSrc}
        cofradia={props.cofradia}
        epocaNombre={props.epocaNombre}
      />

      {subActual ? (
        <div
          style={{
            position: 'absolute',
            left: 80,
            right: 80,
            bottom: 162,
            display: 'flex',
            justifyContent: 'center',
          }}
        >
          <div
            style={{
              backgroundColor: 'rgba(24, 15, 13, 0.90)',
              border: '1px solid rgba(212, 175, 55, 0.7)',
              borderRadius: 10,
              padding: '12px 22px',
              fontFamily: 'Georgia, "Times New Roman", serif',
              fontSize: 34,
              fontWeight: 700,
              color: '#EDE1C8',
              textAlign: 'center',
              lineHeight: 1.28,
              boxShadow: '0 8px 24px rgba(0,0,0,0.75)',
            }}
          >
            {subActual.text}
          </div>
        </div>
      ) : null}

      <div
        style={{
          position: 'absolute',
          left: 165,
          right: 60,
          bottom: 84,
          height: 5,
          backgroundColor: 'rgba(237, 225, 200, 0.25)',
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
