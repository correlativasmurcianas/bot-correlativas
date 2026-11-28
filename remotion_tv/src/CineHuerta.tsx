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

export interface EscenaCine {
  imgSrc: string;
  videoSrc?: string;
  titulo: string;
  cita: string;
}

export interface SubtituloCine {
  start: number;
  end: number;
  text: string;
}

export interface CineHuertaProps {
  durationInFrames: number;
  cofradia: string;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  logoSrc: string;
  escudoSrc: string;
  origSrc: string;
  ambienteImgSrc: string;
  ambienteVideoSrc: string;
  ambienteFrames: number;
  torreSrc: string;
  escenas: EscenaCine[];
  subtitulos: SubtituloCine[];
}

const HumoInciensoYCirios: React.FC = () => {
  const frame = useCurrentFrame();
  const wisps = [0, 1, 2, 3].map((i) => {
    const f = (frame + i * 75) % 300;
    const y = interpolate(f, [0, 300], [1760, 140]);
    const x = 180 + i * 210 + Math.sin((frame + i * 40) * 0.04) * 55;
    const op = interpolate(f, [0, 50, 240, 300], [0, 0.20, 0.14, 0]);
    return { x, y, op, size: 220 + i * 35 };
  });
  const opCandle = 0.14 + 0.06 * Math.sin(frame * 0.24) + 0.03 * Math.cos(frame * 0.39);

  return (
    <AbsoluteFill style={{ pointerEvents: 'none' }}>
      <div
        style={{
          position: 'absolute',
          inset: 0,
          background: `radial-gradient(circle at 18% 82%, rgba(255,172,78,${opCandle}) 0%, transparent 50%), radial-gradient(circle at 84% 76%, rgba(255,160,70,${opCandle * 0.85}) 0%, transparent 46%)`,
        }}
      />
      {wisps.map((w, idx) => (
        <div
          key={idx}
          style={{
            position: 'absolute',
            left: w.x,
            top: w.y,
            width: w.size,
            height: w.size,
            borderRadius: '50%',
            opacity: w.op,
            background: 'radial-gradient(circle, rgba(244,239,230,0.9) 0%, rgba(212,175,55,0.22) 45%, transparent 72%)',
            filter: 'blur(26px)',
          }}
        />
      ))}
    </AbsoluteFill>
  );
};

const FondoCasaHuerta: React.FC<{
  ambienteImgSrc: string;
  ambienteVideoSrc: string;
  ambienteFrames: number;
}> = ({ ambienteImgSrc, ambienteVideoSrc, ambienteFrames }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const scale = interpolate(frame, [0, durationInFrames], [1.02, 1.09], { extrapolateRight: 'clamp' });
  const pulso = 0.95 + 0.05 * Math.sin(frame * 0.16);
  const loopDur = Math.max(60, ambienteFrames || 150);

  return (
    <AbsoluteFill style={{ backgroundColor: '#120B08' }}>
      {ambienteVideoSrc ? (
        <Loop durationInFrames={loopDur}>
          <OffthreadVideo
            src={staticFile(ambienteVideoSrc)}
            muted
            style={{ width: '100%', height: '100%', objectFit: 'cover', transform: `scale(${scale})`, filter: `brightness(${pulso})` }}
          />
        </Loop>
      ) : ambienteImgSrc ? (
        <Img
          src={staticFile(ambienteImgSrc)}
          style={{ width: '100%', height: '100%', objectFit: 'cover', transform: `scale(${scale})`, filter: `brightness(${pulso})` }}
        />
      ) : null}
      <HumoInciensoYCirios />
      <AbsoluteFill
        style={{
          background: 'linear-gradient(180deg, rgba(12,7,5,0.72) 0%, rgba(16,10,8,0.22) 38%, rgba(10,6,5,0.86) 100%)',
        }}
      />
    </AbsoluteFill>
  );
};

const CabeceraCinematografica: React.FC<{
  logoSrc: string;
  escudoSrc: string;
  cofradia: string;
  periodico: string;
  fechaDoc: string;
}> = ({ logoSrc, escudoSrc, cofradia, periodico, fechaDoc }) => {
  return (
    <AbsoluteFill style={{ pointerEvents: 'none' }}>
      {/* Bandas cinematográficas superior e inferior */}
      <div style={{ position: 'absolute', top: 0, left: 0, right: 0, height: 155, background: 'linear-gradient(180deg, rgba(10,6,5,0.95) 0%, rgba(10,6,5,0) 100%)', borderBottom: '1px solid rgba(212,175,55,0.38)' }} />
      <div style={{ position: 'absolute', bottom: 0, left: 0, right: 0, height: 165, background: 'linear-gradient(0deg, rgba(10,6,5,0.96) 0%, rgba(10,6,5,0) 100%)', borderTop: '1px solid rgba(212,175,55,0.35)' }} />

      <div style={{ position: 'absolute', top: 44, left: 54, right: 185 }}>
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 16, letterSpacing: 3, color: '#D4AF37', fontWeight: 700 }}>
          CINE DE HUERTA MURCIANA • {periodico.toUpperCase()} {fechaDoc ? `(${fechaDoc})` : ''}
        </div>
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 30, color: '#F5F0E6', fontWeight: 700, marginTop: 4, textShadow: '0 2px 12px rgba(0,0,0,0.9)' }}>
          {cofradia}
        </div>
      </div>

      {logoSrc ? (
        <div style={{ position: 'absolute', top: 36, right: 48, width: 96, height: 96, display: 'flex', alignItems: 'center', justifyContent: 'center', backgroundColor: 'rgba(244,239,230,0.94)', borderRadius: 10, padding: 6, border: '2px solid #D4AF37' }}>
          <Img src={staticFile(logoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
        </div>
      ) : null}

      {escudoSrc ? (
        <div style={{ position: 'absolute', bottom: 40, left: 48, width: 82, height: 82, display: 'flex', alignItems: 'center', justifyContent: 'center', backgroundColor: 'rgba(244,239,230,0.94)', borderRadius: 10, padding: 5, border: '2px solid #D4AF37' }}>
          <Img src={staticFile(escudoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

const PrologoSolemnidad: React.FC<{
  anio: number;
  periodico: string;
  fechaDoc: string;
  titular: string;
  torreSrc: string;
  introFrames: number;
}> = ({ anio, periodico, fechaDoc, titular, torreSrc, introFrames }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = spring({ frame, fps, config: { damping: 16, stiffness: 95 } });
  const op = interpolate(frame, [0, 14, Math.max(15, introFrames - 12), introFrames], [0, 1, 1, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  const zTorre = interpolate(frame, [0, introFrames], [1.04, 1.18], { extrapolateRight: 'clamp' });

  return (
    <AbsoluteFill style={{ opacity: op, justifyContent: 'center', alignItems: 'center', padding: '0 64px' }}>
      <div style={{ transform: `scale(${0.93 + 0.07 * s})`, width: '100%', backgroundColor: 'rgba(18, 11, 9, 0.88)', border: '2px solid #D4AF37', borderRadius: 14, padding: '38px 32px', textAlign: 'center', boxShadow: '0 28px 80px rgba(0,0,0,0.9)' }}>
        {torreSrc ? (
          <div style={{ width: 210, height: 210, margin: '0 auto 20px auto', borderRadius: '105px 105px 8px 8px', overflow: 'hidden', border: '2px solid #D4AF37' }}>
            <Img src={staticFile(torreSrc)} style={{ width: '100%', height: '100%', objectFit: 'cover', transform: `scale(${zTorre})`, filter: 'sepia(0.28) contrast(1.08)' }} />
          </div>
        ) : null}
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 84, fontWeight: 700, color: '#D4AF37', letterSpacing: 6, lineHeight: 1 }}>
          {anio > 1800 ? anio : 'MURCIA'}
        </div>
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 21, fontStyle: 'italic', color: '#E5D8BF', margin: '10px 0 18px 0' }}>
          {periodico} {fechaDoc ? `• ${fechaDoc}` : ''}
        </div>
        <div style={{ width: 88, height: 2, backgroundColor: '#6E2625', margin: '0 auto 18px auto' }} />
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 36, fontWeight: 700, color: '#F5F0E6', lineHeight: 1.26 }}>
          {titular}
        </div>
      </div>
    </AbsoluteFill>
  );
};

const Escena25DCinematografica: React.FC<{
  escena: EscenaCine;
  idx: number;
  dur: number;
  anio: number;
}> = ({ escena, idx, dur, anio }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const fade = interpolate(frame, [0, 14, Math.max(15, dur - 12), dur], [0, 1, 1, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  const sRot = spring({ frame: Math.max(0, frame - 6), fps, config: { damping: 14, stiffness: 110 } });
  const fallbackZoom = interpolate(frame, [0, dur], [1.01, 1.12], { extrapolateRight: 'clamp' });

  return (
    <AbsoluteFill style={{ opacity: fade }}>
      {/* Ventana cinematográfica oscura con vídeo real 2.5D DepthAnything */}
      <div style={{ position: 'absolute', top: 215, left: 60, right: 60, bottom: 530, borderRadius: 12, border: '2px solid #D4AF37', boxShadow: '0 28px 75px rgba(0,0,0,0.9)', overflow: 'hidden', backgroundColor: '#120B08' }}>
        {escena.videoSrc ? (
          <OffthreadVideo src={staticFile(escena.videoSrc)} muted style={{ width: '100%', height: '100%', objectFit: 'contain' }} />
        ) : (
          <Img src={staticFile(escena.imgSrc)} style={{ width: '100%', height: '100%', objectFit: 'contain', transform: `scale(${fallbackZoom})` }} />
        )}
        <div style={{ position: 'absolute', inset: 0, background: 'radial-gradient(circle at 50% 45%, transparent 52%, rgba(12,7,5,0.55) 100%)', pointerEvents: 'none' }} />
        <div style={{ position: 'absolute', top: 14, left: 16, backgroundColor: 'rgba(18,11,9,0.85)', border: '1px solid #D4AF37', borderRadius: 4, padding: '4px 10px', fontFamily: 'Georgia, serif', fontSize: 15, color: '#D4AF37', letterSpacing: 1.5 }}>
          CAPÍTULO {idx + 1} {anio > 1800 ? `• ${anio}` : ''}
        </div>
      </div>

      {/* Rótulo cinematográfico solemne */}
      <div style={{ position: 'absolute', left: 60, right: 60, bottom: 400, transform: `translateY(${(1 - sRot) * 28}px)`, opacity: sRot, backgroundColor: 'rgba(18, 11, 9, 0.92)', border: '1px solid rgba(212,175,55,0.6)', borderLeft: '8px solid #D4AF37', borderRadius: '0 10px 10px 0', padding: '14px 20px', boxShadow: '0 14px 34px rgba(0,0,0,0.75)' }}>
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 27, fontWeight: 700, color: '#F5F0E6', lineHeight: 1.24 }}>
          {escena.titulo}
        </div>
        {escena.cita ? (
          <div style={{ fontFamily: 'Georgia, serif', fontSize: 20, fontStyle: 'italic', color: '#E5D8BF', marginTop: 6, lineHeight: 1.32 }}>
            {escena.cita}
          </div>
        ) : null}
      </div>
    </AbsoluteFill>
  );
};

const OutroArchivoSolemne: React.FC<{ origSrc: string; periodico: string; fechaDoc: string; dur: number }> = ({ origSrc, periodico, fechaDoc, dur }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const fade = interpolate(frame, [0, 14], [0, 1], { extrapolateRight: 'clamp' });
  const zoomDoc = interpolate(frame, [0, dur], [1.0, 1.10], { extrapolateRight: 'clamp' });
  const sCta = spring({ frame: Math.max(0, frame - 12), fps, config: { damping: 14, stiffness: 115 } });

  return (
    <AbsoluteFill style={{ opacity: fade }}>
      <div style={{ position: 'absolute', top: 215, left: 60, right: 60, bottom: 455, backgroundColor: 'rgba(20, 13, 11, 0.94)', borderRadius: 12, border: '2px solid #D4AF37', padding: 18, display: 'flex', flexDirection: 'column', alignItems: 'center', boxShadow: '0 24px 65px rgba(0,0,0,0.88)' }}>
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 19, fontWeight: 700, color: '#D4AF37', letterSpacing: 2, marginBottom: 10 }}>
          TESTIMONIO DE HEMEROTECA • {periodico.toUpperCase()} {fechaDoc ? `(${fechaDoc})` : ''}
        </div>
        {origSrc ? (
          <div style={{ flex: 1, width: '100%', overflow: 'hidden', display: 'flex', alignItems: 'center', justifyContent: 'center', backgroundColor: '#EDE1C8', borderRadius: 6 }}>
            <Img src={staticFile(origSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain', transform: `scale(${zoomDoc})` }} />
          </div>
        ) : null}
      </div>
      <div style={{ position: 'absolute', left: 82, right: 82, bottom: 294, transform: `scale(${0.88 + 0.12 * sCta})`, opacity: sCta, backgroundColor: '#6A1B1A', border: '2px solid #D4AF37', borderRadius: 10, padding: '16px 22px', textAlign: 'center', boxShadow: '0 14px 36px rgba(0,0,0,0.75)' }}>
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 25, fontWeight: 700, color: '#F5F0E6' }}>
          📂 Comenta «ARCHIVO» y recibe el original
        </div>
      </div>
    </AbsoluteFill>
  );
};

export const CineHuerta: React.FC<CineHuertaProps> = (props) => {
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
      <FondoCasaHuerta ambienteImgSrc={props.ambienteImgSrc} ambienteVideoSrc={props.ambienteVideoSrc} ambienteFrames={props.ambienteFrames} />

      <Sequence from={0} durationInFrames={introFrames}>
        <PrologoSolemnidad anio={props.anio} periodico={props.periodico} fechaDoc={props.fechaDoc} titular={props.titular} torreSrc={props.torreSrc} introFrames={introFrames} />
      </Sequence>

      {escenasValidas.map((esc, i) => {
        const startF = introFrames + i * durPorEscena;
        const dF = i === escenasValidas.length - 1 ? bodyFrames - i * durPorEscena : durPorEscena;
        return (
          <Sequence key={i} from={startF} durationInFrames={Math.max(30, dF)}>
            <Escena25DCinematografica escena={esc} idx={i} dur={Math.max(30, dF)} anio={props.anio} />
          </Sequence>
        );
      })}

      <Sequence from={introFrames + bodyFrames} durationInFrames={outroFrames}>
        <OutroArchivoSolemne origSrc={props.origSrc || escenasValidas[escenasValidas.length - 1]?.imgSrc || ''} periodico={props.periodico} fechaDoc={props.fechaDoc} dur={outroFrames} />
      </Sequence>

      <CabeceraCinematografica logoSrc={props.logoSrc} escudoSrc={props.escudoSrc} cofradia={props.cofradia} periodico={props.periodico} fechaDoc={props.fechaDoc} />

      {subActual ? (
        <div style={{ position: 'absolute', left: 80, right: 80, bottom: 162, display: 'flex', justifyContent: 'center' }}>
          <div style={{ backgroundColor: 'rgba(16, 10, 8, 0.90)', border: '1px solid rgba(212, 175, 55, 0.72)', borderRadius: 10, padding: '12px 22px', fontFamily: 'Georgia, serif', fontSize: 34, fontWeight: 700, color: '#EDE1C8', textAlign: 'center', lineHeight: 1.28, boxShadow: '0 8px 24px rgba(0,0,0,0.8)' }}>
            {subActual.text}
          </div>
        </div>
      ) : null}

      <div style={{ position: 'absolute', left: 155, right: 56, bottom: 80, height: 4, backgroundColor: 'rgba(237,225,200,0.22)', borderRadius: 2, overflow: 'hidden' }}>
        <div style={{ width: `${Math.min(100, (frame / Math.max(1, durationInFrames - 1)) * 100)}%`, height: '100%', backgroundColor: '#D4AF37' }} />
      </div>
    </AbsoluteFill>
  );
};
