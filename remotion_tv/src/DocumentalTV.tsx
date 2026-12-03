import React from 'react';
import {
  AbsoluteFill,
  Img,
  Loop,
  OffthreadVideo,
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
  epocaNombre?: string;
  titular: string;
  logoSrc: string;
  escudoSrc: string;
  origSrc: string;
  estudioSrc?: string;
  ambienteImgSrc: string;
  ambienteVideoSrc: string;
  ambienteFrames: number;
  torreSrc: string;
  escenas: EscenaTV[];
  subtitulos: SubtituloTV[];
}

const OrnamentoBarroco: React.FC<{ pos: 'tl' | 'tr' | 'bl' | 'br' }> = ({ pos }) => {
  const rot = pos === 'tl' ? 0 : pos === 'tr' ? 90 : pos === 'br' ? 180 : 270;
  const stylePos: React.CSSProperties = {
    position: 'absolute',
    width: 48,
    height: 48,
    top: pos.startsWith('t') ? 10 : undefined,
    bottom: pos.startsWith('b') ? 10 : undefined,
    left: pos.endsWith('l') ? 10 : undefined,
    right: pos.endsWith('r') ? 10 : undefined,
    transform: `rotate(${rot}deg)`,
    pointerEvents: 'none',
  };
  return (
    <svg viewBox="0 0 64 64" style={stylePos}>
      <path d="M4 38 L4 4 L38 4" fill="none" stroke="#6E2625" strokeWidth="3.5" />
      <path d="M12 28 C12 14, 14 12, 28 12" fill="none" stroke="#D4AF37" strokeWidth="2.5" />
      <circle cx="12" cy="12" r="3.5" fill="#6E2625" />
    </svg>
  );
};

const AtmosferaInciensoYVelas: React.FC = () => {
  const frame = useCurrentFrame();
  const ySmoke1 = interpolate(frame % 240, [0, 240], [1650, 260]);
  const xSmoke1 = 190 + Math.sin(frame * 0.05) * 42;
  const ySmoke2 = interpolate((frame + 110) % 240, [0, 240], [1720, 320]);
  const xSmoke2 = 860 + Math.cos(frame * 0.045) * 38;
  const opCandle = 0.12 + 0.06 * Math.sin(frame * 0.25) + 0.03 * Math.cos(frame * 0.41);

  return (
    <AbsoluteFill style={{ pointerEvents: 'none' }}>
      {/* Resplandor cálido de cirios */}
      <div
        style={{
          position: 'absolute',
          inset: 0,
          background: `radial-gradient(circle at 20% 82%, rgba(255,175,85,${opCandle}) 0%, transparent 48%), radial-gradient(circle at 82% 76%, rgba(255,165,75,${opCandle * 0.85}) 0%, transparent 45%)`,
        }}
      />
      {/* Volutas suaves de incienso */}
      <div
        style={{
          position: 'absolute',
          left: xSmoke1,
          top: ySmoke1,
          width: 240,
          height: 240,
          borderRadius: '50%',
          background: 'radial-gradient(circle, rgba(244,239,230,0.11) 0%, transparent 70%)',
          filter: 'blur(18px)',
        }}
      />
      <div
        style={{
          position: 'absolute',
          left: xSmoke2,
          top: ySmoke2,
          width: 210,
          height: 210,
          borderRadius: '50%',
          background: 'radial-gradient(circle, rgba(244,239,230,0.09) 0%, transparent 70%)',
          filter: 'blur(16px)',
        }}
      />
    </AbsoluteFill>
  );
};

const FondoCasaHuertaMurciana: React.FC<{
  ambienteImgSrc: string;
  ambienteVideoSrc: string;
  ambienteFrames: number;
}> = ({ ambienteImgSrc, ambienteVideoSrc, ambienteFrames }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const scale = interpolate(frame, [0, durationInFrames], [1.02, 1.10], { extrapolateRight: 'clamp' });
  const panX = interpolate(frame, [0, durationInFrames], [-12, 12]);
  const pulso = 0.96 + 0.04 * Math.sin(frame * 0.16);
  const loopDur = Math.max(60, ambienteFrames || 150);

  return (
    <AbsoluteFill style={{ backgroundColor: '#1B120E' }}>
      {ambienteVideoSrc ? (
        <Loop durationInFrames={loopDur}>
          <OffthreadVideo
            src={staticFile(ambienteVideoSrc)}
            muted
            style={{
              width: '100%',
              height: '100%',
              objectFit: 'cover',
              transform: `scale(${scale})`,
              filter: `brightness(${pulso})`,
            }}
          />
        </Loop>
      ) : ambienteImgSrc ? (
        <Img
          src={staticFile(ambienteImgSrc)}
          style={{
            width: '100%',
            height: '100%',
            objectFit: 'cover',
            transform: `scale(${scale}) translateX(${panX}px)`,
            filter: `brightness(${pulso})`,
          }}
        />
      ) : null}

      <AtmosferaInciensoYVelas />
      <AbsoluteFill
        style={{
          background:
            'linear-gradient(180deg, rgba(18,11,9,0.52) 0%, rgba(22,14,11,0.18) 42%, rgba(16,10,8,0.72) 100%)',
        }}
      />
    </AbsoluteFill>
  );
};

const MarcoSolemnidadMurciana: React.FC<{
  logoSrc: string;
  escudoSrc: string;
  cofradia: string;
  periodico: string;
  fechaDoc: string;
}> = ({ logoSrc, escudoSrc, cofradia, periodico, fechaDoc }) => {
  return (
    <AbsoluteFill style={{ pointerEvents: 'none' }}>
      <div
        style={{
          position: 'absolute',
          inset: 28,
          border: '2px solid rgba(212, 175, 55, 0.72)',
          boxShadow: 'inset 0 0 0 2px rgba(110, 38, 37, 0.85)',
        }}
      />
      <div
        style={{
          position: 'absolute',
          top: 50,
          left: 52,
          right: 196,
          backgroundColor: 'rgba(244, 239, 230, 0.94)',
          border: '2px solid #6E2625',
          borderLeft: '9px solid #6E2625',
          borderRadius: '0 10px 10px 0',
          padding: '12px 18px',
          boxShadow: '0 10px 26px rgba(0,0,0,0.48)',
        }}
      >
        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 16,
            letterSpacing: 2,
            color: '#5A4A42',
            fontWeight: 700,
          }}
        >
          LAS CORRELATIVAS MURCIANAS • DOCUMENTAL HISTÓRICO
        </div>
        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 25,
            color: '#6A1B1A',
            fontWeight: 700,
            marginTop: 3,
          }}
        >
          {cofradia}
        </div>
        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 17,
            fontStyle: 'italic',
            color: '#3B322E',
            marginTop: 2,
          }}
        >
          {periodico} {fechaDoc ? `(${fechaDoc})` : ''}
        </div>
      </div>

      {logoSrc ? (
        <div
          style={{
            position: 'absolute',
            top: 50,
            right: 52,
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
            bottom: 50,
            left: 52,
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

const PrologoCatedralMurcia: React.FC<{
  cofradia: string;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  torreSrc: string;
  introFrames: number;
}> = ({ periodico, fechaDoc, anio, titular, torreSrc, introFrames }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const sCard = spring({ frame, fps, config: { damping: 16, stiffness: 105 } });
  const op = interpolate(frame, [0, 14, Math.max(15, introFrames - 12), introFrames], [0, 1, 1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const zoomTorre = interpolate(frame, [0, introFrames], [1.04, 1.18], { extrapolateRight: 'clamp' });

  const anioBase = anio > 1925 ? anio - 30 : 1865;
  const maxTickerFrame = Math.max(10, Math.min(56, introFrames - 14));
  const anioTicker = Math.round(
    interpolate(frame, [6, maxTickerFrame], [anioBase, anio || 1900], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    })
  );

  return (
    <AbsoluteFill style={{ opacity: op, justifyContent: 'center', alignItems: 'center', padding: '0 72px' }}>
      <div
        style={{
          transform: `scale(${0.92 + 0.08 * sCard})`,
          position: 'relative',
          width: '100%',
          backgroundColor: 'rgba(237, 225, 200, 0.95)',
          border: '3px solid #6E2625',
          borderRadius: 16,
          padding: '40px 36px',
          textAlign: 'center',
          boxShadow: '0 28px 70px rgba(0,0,0,0.82)',
          overflow: 'hidden',
        }}
      >
        {torreSrc ? (
          <div style={{ position: 'relative', width: 220, height: 220, margin: '0 auto 20px auto', borderRadius: '110px 110px 8px 8px', overflow: 'hidden', border: '3px solid #6E2625', boxShadow: '0 10px 25px rgba(0,0,0,0.35)' }}>
            <Img
              src={staticFile(torreSrc)}
              style={{
                width: '100%',
                height: '100%',
                objectFit: 'cover',
                transform: `scale(${zoomTorre})`,
                filter: 'sepia(0.35) contrast(1.08)',
              }}
            />
          </div>
        ) : null}

        <OrnamentoBarroco pos="tl" />
        <OrnamentoBarroco pos="tr" />
        <OrnamentoBarroco pos="bl" />
        <OrnamentoBarroco pos="br" />

        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 92,
            fontWeight: 700,
            color: '#6A1B1A',
            letterSpacing: 4,
            lineHeight: 1,
            marginBottom: 10,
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
            marginBottom: 16,
          }}
        >
          {periodico || 'Hemeroteca de Murcia'} {fechaDoc ? `• ${fechaDoc}` : ''}
        </div>
        <div style={{ width: 92, height: 3, backgroundColor: '#6E2625', margin: '0 auto 18px auto' }} />
        <div
          style={{
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 38,
            fontWeight: 700,
            color: '#2A2421',
            lineHeight: 1.24,
          }}
        >
          {titular}
        </div>
      </div>
    </AbsoluteFill>
  );
};

const EscenaCinematograficaMurcia: React.FC<{
  escena: EscenaTV;
  idx: number;
  totalEscenas: number;
  dur: number;
  anio: number;
  periodico: string;
  fechaDoc: string;
}> = ({ escena, idx, totalEscenas, dur, anio, periodico, fechaDoc }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const fade = interpolate(frame, [0, 14, Math.max(15, dur - 12), dur], [0, 1, 1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const sRotulo = spring({ frame: Math.max(0, frame - 6), fps, config: { damping: 14, stiffness: 115 } });
  const modoPlano = idx % 3;

  // 3 coreografías visuales bien diferenciadas
  let transformFoto = '';
  let borderRadiusFrame = 12;
  if (modoPlano === 0) {
    // Retablo 3D con inclinación solemne
    const tiltY = interpolate(frame, [0, dur], [-6, 6]);
    const scale3d = interpolate(frame, [0, dur], [1.02, 1.12], { extrapolateRight: 'clamp' });
    transformFoto = `perspective(1200px) rotateY(${tiltY}deg) scale(${scale3d})`;
  } else if (modoPlano === 1) {
    // Barrido panorámico horizontal con línea cronológica
    const panX = interpolate(frame, [0, dur], [-28, 28]);
    const zoomB = interpolate(frame, [0, dur], [1.14, 1.05], { extrapolateRight: 'clamp' });
    transformFoto = `scale(${zoomB}) translateX(${panX}px)`;
    borderRadiusFrame = 24;
  } else {
    // Claroscuro barroco con acercamiento lento
    const zoomC = interpolate(frame, [0, dur], [1.0, 1.18], { extrapolateRight: 'clamp' });
    const panY = interpolate(frame, [0, dur], [16, -16]);
    transformFoto = `scale(${zoomC}) translateY(${panY}px)`;
  }

  return (
    <AbsoluteFill style={{ opacity: fade }}>
      {/* Contenedor principal de fotografía/lámina histórica */}
      <div
        style={{
          position: 'absolute',
          top: 230,
          left: 58,
          right: 58,
          bottom: 515,
          backgroundColor: 'rgba(237, 225, 200, 0.94)',
          border: '3px solid #6E2625',
          borderRadius: borderRadiusFrame,
          padding: 18,
          boxShadow: '0 26px 65px rgba(0,0,0,0.8)',
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            position: 'relative',
            width: '100%',
            height: '100%',
            overflow: 'hidden',
            borderRadius: 6,
            border: '2px solid #8C7369',
            backgroundColor: '#1B1412',
          }}
        >
          <Img
            src={staticFile(escena.imgSrc)}
            style={{
              width: '100%',
              height: '100%',
              objectFit: 'contain',
              transform: transformFoto,
            }}
          />
          {modoPlano === 2 ? (
            <div
              style={{
                position: 'absolute',
                inset: 0,
                background: 'radial-gradient(circle at 50% 45%, transparent 45%, rgba(16,10,8,0.58) 100%)',
                pointerEvents: 'none',
              }}
            />
          ) : null}
        </div>
        <OrnamentoBarroco pos="tl" />
        <OrnamentoBarroco pos="tr" />
        <OrnamentoBarroco pos="bl" />
        <OrnamentoBarroco pos="br" />
      </div>

      {/* Línea cronológica documental (en plano 1) */}
      {modoPlano === 1 && anio > 1800 ? (
        <div
          style={{
            position: 'absolute',
            top: 256,
            left: 88,
            right: 88,
            backgroundColor: 'rgba(20, 13, 11, 0.88)',
            border: '1px solid #D4AF37',
            borderRadius: 8,
            padding: '8px 16px',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 18,
            color: '#E5D8BF',
          }}
        >
          <span>{Math.max(1850, anio - 25)}</span>
          <span style={{ color: '#D4AF37', fontWeight: 700, fontSize: 22 }}>✦ {anio} ✦</span>
          <span>HOY ({idx + 1}/{totalEscenas})</span>
        </div>
      ) : null}

      {/* Rótulo TV en pergamino */}
      <div
        style={{
          position: 'absolute',
          left: 58,
          right: 58,
          bottom: 392,
          transform: `translateX(${(1 - sRotulo) * -55}px)`,
          opacity: sRotulo,
          backgroundColor: 'rgba(244, 239, 230, 0.96)',
          border: '2px solid #6E2625',
          borderLeft: '10px solid #6E2625',
          borderRadius: '0 10px 10px 0',
          padding: '15px 22px',
          boxShadow: '0 12px 30px rgba(0,0,0,0.6)',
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
          {periodico || 'Archivo de Murcia'} {fechaDoc ? `• ${fechaDoc}` : ''}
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

const OutroPruebaDocumentalTV: React.FC<{
  origSrc: string;
  periodico: string;
  fechaDoc: string;
  dur: number;
}> = ({ origSrc, periodico, fechaDoc, dur }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const fade = interpolate(frame, [0, 15], [0, 1], { extrapolateRight: 'clamp' });
  const zoomDoc = interpolate(frame, [0, dur], [1.0, 1.11], { extrapolateRight: 'clamp' });
  const sCta = spring({ frame: Math.max(0, frame - 14), fps, config: { damping: 14, stiffness: 120 } });
  const scanY = interpolate(frame % 90, [0, 90], [-15, 115]);

  return (
    <AbsoluteFill style={{ opacity: fade }}>
      <div
        style={{
          position: 'absolute',
          top: 230,
          left: 58,
          right: 58,
          bottom: 455,
          backgroundColor: 'rgba(237, 225, 200, 0.96)',
          borderRadius: 12,
          border: '3px solid #6E2625',
          overflow: 'hidden',
          padding: 22,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          boxShadow: '0 24px 60px rgba(0,0,0,0.8)',
        }}
      >
        <OrnamentoBarroco pos="tl" />
        <OrnamentoBarroco pos="tr" />
        <OrnamentoBarroco pos="bl" />
        <OrnamentoBarroco pos="br" />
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
          TESTIMONIO ORIGINAL • {periodico.toUpperCase()} {fechaDoc ? `(${fechaDoc})` : ''}
        </div>
        {origSrc ? (
          <div
            style={{
              position: 'relative',
              flex: 1,
              width: '100%',
              overflow: 'hidden',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              border: '2px solid #8C7369',
              backgroundColor: '#F4EFE6',
            }}
          >
            <Img
              src={staticFile(origSrc)}
              style={{
                maxWidth: '100%',
                maxHeight: '100%',
                objectFit: 'contain',
                transform: `scale(${zoomDoc})`,
              }}
            />
            <div
              style={{
                position: 'absolute',
                left: 0,
                right: 0,
                top: `${scanY}%`,
                height: 60,
                background: 'linear-gradient(180deg, transparent 0%, rgba(212,175,55,0.22) 50%, transparent 100%)',
                pointerEvents: 'none',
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
          bottom: 294,
          transform: `scale(${0.88 + 0.12 * sCta})`,
          opacity: sCta,
          backgroundColor: '#6A1B1A',
          border: '2px solid #D4AF37',
          borderRadius: 10,
          padding: '18px 24px',
          textAlign: 'center',
          boxShadow: '0 14px 35px rgba(0,0,0,0.72)',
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

  const introFrames = Math.min(130, Math.floor(durationInFrames * 0.16));
  const outroFrames = Math.min(210, Math.floor(durationInFrames * 0.22));
  const bodyFrames = Math.max(60, durationInFrames - introFrames - outroFrames);

  const escenasValidas = (props.escenas && props.escenas.length > 0)
    ? props.escenas.slice(0, Math.max(1, Math.floor(bodyFrames / 45)))
    : [{ imgSrc: props.origSrc, titulo: props.titular, cita: '' }];

  const durPorEscena = Math.floor(bodyFrames / escenasValidas.length);
  const subActual = (props.subtitulos || []).find((s) => tSec >= s.start && tSec <= s.end);

  return (
    <AbsoluteFill>
      <FondoCasaHuertaMurciana
        ambienteImgSrc={props.ambienteImgSrc}
        ambienteVideoSrc={props.ambienteVideoSrc}
        ambienteFrames={props.ambienteFrames}
      />

      <Sequence from={0} durationInFrames={introFrames}>
        <PrologoCatedralMurcia
          cofradia={props.cofradia}
          periodico={props.periodico}
          fechaDoc={props.fechaDoc}
          anio={props.anio}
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
            <EscenaCinematograficaMurcia
              escena={esc}
              idx={i}
              totalEscenas={escenasValidas.length}
              dur={Math.max(30, dF)}
              anio={props.anio}
              periodico={props.periodico}
              fechaDoc={props.fechaDoc}
            />
          </Sequence>
        );
      })}

      <Sequence from={introFrames + bodyFrames} durationInFrames={outroFrames}>
        <OutroPruebaDocumentalTV
          origSrc={props.origSrc || escenasValidas[escenasValidas.length - 1]?.imgSrc || ''}
          periodico={props.periodico}
          fechaDoc={props.fechaDoc}
          dur={outroFrames}
        />
      </Sequence>

      <MarcoSolemnidadMurciana
        logoSrc={props.logoSrc}
        escudoSrc={props.escudoSrc}
        cofradia={props.cofradia}
        periodico={props.periodico}
        fechaDoc={props.fechaDoc}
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
              backgroundColor: 'rgba(22, 13, 11, 0.90)',
              border: '1px solid rgba(212, 175, 55, 0.72)',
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
