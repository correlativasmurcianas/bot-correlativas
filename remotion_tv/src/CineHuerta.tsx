import React from 'react';
import {
  AbsoluteFill,
  Img,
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
  cineBaseVideoSrc?: string;
  torreSrc: string;
  escenas: EscenaCine[];
  subtitulos: SubtituloCine[];
}

const CabeceraMinimalista: React.FC<{
  logoSrc: string;
  escudoSrc: string;
  cofradia: string;
  periodico: string;
  fechaDoc: string;
}> = ({ logoSrc, escudoSrc, cofradia, periodico, fechaDoc }) => {
  return (
    <AbsoluteFill style={{ pointerEvents: 'none' }}>
      <div style={{ position: 'absolute', top: 0, left: 0, right: 0, height: 155, background: 'linear-gradient(180deg, rgba(10,6,5,0.90) 0%, rgba(10,6,5,0) 100%)' }} />
      <div style={{ position: 'absolute', bottom: 0, left: 0, right: 0, height: 165, background: 'linear-gradient(0deg, rgba(10,6,5,0.92) 0%, rgba(10,6,5,0) 100%)' }} />

      <div style={{ position: 'absolute', top: 44, left: 54, right: 175 }}>
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 15, letterSpacing: 3, color: '#D4AF37', fontWeight: 700, textShadow: '0 2px 10px rgba(0,0,0,0.95)' }}>
          LAS CORRELATIVAS MURCIANAS • {periodico.toUpperCase()} {fechaDoc ? `(${fechaDoc})` : ''}
        </div>
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 28, color: '#F5F0E6', fontWeight: 700, marginTop: 4, textShadow: '0 2px 14px rgba(0,0,0,0.95)' }}>
          {cofradia}
        </div>
      </div>

      {logoSrc ? (
        <div style={{ position: 'absolute', top: 36, right: 48, width: 88, height: 88, display: 'flex', alignItems: 'center', justifyContent: 'center', backgroundColor: 'rgba(244,239,230,0.88)', borderRadius: 10, padding: 5, border: '1px solid rgba(212,175,55,0.75)' }}>
          <Img src={staticFile(logoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
        </div>
      ) : null}

      {escudoSrc ? (
        <div style={{ position: 'absolute', bottom: 40, left: 48, width: 76, height: 76, display: 'flex', alignItems: 'center', justifyContent: 'center', backgroundColor: 'rgba(244,239,230,0.88)', borderRadius: 10, padding: 5, border: '1px solid rgba(212,175,55,0.75)' }}>
          <Img src={staticFile(escudoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

const PrologoMinimalista: React.FC<{
  anio: number;
  periodico: string;
  fechaDoc: string;
  titular: string;
  torreSrc: string;
  introFrames: number;
}> = ({ anio, periodico, fechaDoc, titular, torreSrc, introFrames }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = spring({ frame, fps, config: { damping: 16, stiffness: 90 } });
  const op = interpolate(frame, [0, 14, Math.max(15, introFrames - 12), introFrames], [0, 1, 1, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  const zTorre = interpolate(frame, [0, introFrames], [1.04, 1.16], { extrapolateRight: 'clamp' });

  return (
    <AbsoluteFill style={{ opacity: op, justifyContent: 'center', alignItems: 'center', padding: '0 76px', textAlign: 'center' }}>
      <div style={{ transform: `scale(${0.94 + 0.06 * s})` }}>
        {torreSrc ? (
          <div style={{ width: 190, height: 190, margin: '0 auto 22px auto', borderRadius: '95px 95px 8px 8px', overflow: 'hidden', border: '1.5px solid rgba(212,175,55,0.8)', boxShadow: '0 18px 50px rgba(0,0,0,0.85)' }}>
            <Img src={staticFile(torreSrc)} style={{ width: '100%', height: '100%', objectFit: 'cover', transform: `scale(${zTorre})`, filter: 'grayscale(0.65) contrast(1.12)' }} />
          </div>
        ) : null}
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 88, fontWeight: 700, color: '#D4AF37', letterSpacing: 7, lineHeight: 1, textShadow: '0 6px 24px rgba(0,0,0,0.95)' }}>
          {anio > 1800 ? anio : 'MURCIA'}
        </div>
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 21, fontStyle: 'italic', color: '#E5D8BF', margin: '10px 0 16px 0', textShadow: '0 3px 12px rgba(0,0,0,0.95)' }}>
          {periodico} {fechaDoc ? `• ${fechaDoc}` : ''}
        </div>
        <div style={{ width: 70, height: 1.5, backgroundColor: '#D4AF37', margin: '0 auto 16px auto' }} />
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 36, fontWeight: 700, color: '#F5F0E6', lineHeight: 1.28, textShadow: '0 4px 18px rgba(0,0,0,0.95)' }}>
          {titular}
        </div>
      </div>
    </AbsoluteFill>
  );
};

const RotuloMinimalistaEnHumo: React.FC<{
  escena: EscenaCine;
  idx: number;
  dur: number;
  anio: number;
}> = ({ escena, idx, dur, anio }) => {
  const frame = useCurrentFrame();
  const fade = interpolate(frame, [0, 18, Math.max(19, dur - 14), dur], [0, 1, 1, 0], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp' });
  const driftY = interpolate(frame, [0, 20], [18, 0], { extrapolateRight: 'clamp' });

  return (
    <AbsoluteFill style={{ opacity: fade, pointerEvents: 'none' }}>
      <div style={{ position: 'absolute', left: 72, right: 72, bottom: 395, transform: `translateY(${driftY}px)`, textAlign: 'center' }}>
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 15, letterSpacing: 3.5, color: '#D4AF37', fontWeight: 700, marginBottom: 6, textShadow: '0 2px 12px rgba(0,0,0,0.95)' }}>
          CAPÍTULO {idx + 1} {anio > 1800 ? `• ${anio}` : ''}
        </div>
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 30, fontWeight: 700, color: '#F5F0E6', lineHeight: 1.24, textShadow: '0 4px 18px rgba(0,0,0,0.95)' }}>
          {escena.titulo}
        </div>
        {escena.cita ? (
          <div style={{ fontFamily: 'Georgia, serif', fontSize: 21, fontStyle: 'italic', color: '#E5D8BF', marginTop: 8, lineHeight: 1.32, textShadow: '0 3px 14px rgba(0,0,0,0.95)' }}>
            {escena.cita}
          </div>
        ) : null}
      </div>
    </AbsoluteFill>
  );
};

const OutroMinimalista: React.FC<{ periodico: string; fechaDoc: string; dur: number }> = ({ periodico, fechaDoc, dur }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const fade = interpolate(frame, [0, 16], [0, 1], { extrapolateRight: 'clamp' });
  const sCta = spring({ frame: Math.max(0, frame - 14), fps, config: { damping: 14, stiffness: 110 } });

  return (
    <AbsoluteFill style={{ opacity: fade, pointerEvents: 'none' }}>
      <div style={{ position: 'absolute', top: 185, left: 72, right: 72, textAlign: 'center' }}>
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 18, fontWeight: 700, color: '#D4AF37', letterSpacing: 2.5, textShadow: '0 3px 12px rgba(0,0,0,0.95)' }}>
          PRUEBA DOCUMENTAL ORIGINAL • {periodico.toUpperCase()} {fechaDoc ? `(${fechaDoc})` : ''}
        </div>
      </div>
      <div style={{ position: 'absolute', left: 100, right: 100, bottom: 305, transform: `scale(${0.92 + 0.08 * sCta})`, opacity: sCta, textAlign: 'center' }}>
        <div style={{ display: 'inline-block', backgroundColor: 'rgba(106, 27, 26, 0.88)', border: '1.5px solid rgba(212,175,55,0.85)', borderRadius: 30, padding: '12px 26px', fontFamily: 'Georgia, serif', fontSize: 23, fontWeight: 700, color: '#F5F0E6', boxShadow: '0 10px 28px rgba(0,0,0,0.7)' }}>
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

  const introFrames = Math.min(125, Math.floor(durationInFrames * 0.16));
  const outroFrames = Math.min(215, Math.floor(durationInFrames * 0.23));
  const bodyFrames = Math.max(60, durationInFrames - introFrames - outroFrames);

  const escenasValidas = (props.escenas && props.escenas.length > 0)
    ? props.escenas
    : [{ imgSrc: '', titulo: props.titular, cita: '' }];

  const durPorEscena = Math.floor(bodyFrames / escenasValidas.length);
  const subActual = (props.subtitulos || []).find((s) => tSec >= s.start && tSec <= s.end);

  return (
    <AbsoluteFill style={{ backgroundColor: '#120B08' }}>
      {props.cineBaseVideoSrc ? (
        <OffthreadVideo src={staticFile(props.cineBaseVideoSrc)} muted style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
      ) : null}

      <Sequence from={0} durationInFrames={introFrames}>
        <PrologoMinimalista anio={props.anio} periodico={props.periodico} fechaDoc={props.fechaDoc} titular={props.titular} torreSrc={props.torreSrc} introFrames={introFrames} />
      </Sequence>

      {escenasValidas.map((esc, i) => {
        const startF = introFrames + i * durPorEscena;
        const dF = i === escenasValidas.length - 1 ? bodyFrames - i * durPorEscena : durPorEscena;
        return (
          <Sequence key={i} from={startF} durationInFrames={Math.max(30, dF)}>
            <RotuloMinimalistaEnHumo escena={esc} idx={i} dur={Math.max(30, dF)} anio={props.anio} />
          </Sequence>
        );
      })}

      <Sequence from={introFrames + bodyFrames} durationInFrames={outroFrames}>
        <OutroMinimalista periodico={props.periodico} fechaDoc={props.fechaDoc} dur={outroFrames} />
      </Sequence>

      <CabeceraMinimalista logoSrc={props.logoSrc} escudoSrc={props.escudoSrc} cofradia={props.cofradia} periodico={props.periodico} fechaDoc={props.fechaDoc} />

      {subActual ? (
        <div style={{ position: 'absolute', left: 80, right: 80, bottom: 162, display: 'flex', justifyContent: 'center' }}>
          <div style={{ backgroundColor: 'rgba(12, 8, 6, 0.72)', borderBottom: '2px solid rgba(212, 175, 55, 0.8)', borderRadius: 8, padding: '10px 20px', fontFamily: 'Georgia, serif', fontSize: 34, fontWeight: 700, color: '#F5F0E6', textAlign: 'center', lineHeight: 1.28, textShadow: '0 2px 10px rgba(0,0,0,0.95)' }}>
            {subActual.text}
          </div>
        </div>
      ) : null}

      <div style={{ position: 'absolute', left: 150, right: 56, bottom: 78, height: 3, backgroundColor: 'rgba(237,225,200,0.20)', borderRadius: 2, overflow: 'hidden' }}>
        <div style={{ width: `${Math.min(100, (frame / Math.max(1, durationInFrames - 1)) * 100)}%`, height: '100%', backgroundColor: '#D4AF37' }} />
      </div>
    </AbsoluteFill>
  );
};
