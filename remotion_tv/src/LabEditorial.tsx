import React, { useMemo } from 'react';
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
import rough from 'roughjs';

export interface CajaResaltadoOCR {
  ymin: number;
  xmin: number;
  ymax: number;
  xmax: number;
  texto?: string;
}

export interface EscenaLabEditorial {
  imgSrc: string;
  titulo: string;
  cita: string;
}

export interface SubtituloLab {
  start: number;
  end: number;
  text: string;
}

export interface LabEditorialProps {
  durationInFrames: number;
  estilo: 'prensa_macro' | 'cronica_3d' | 'comparativa_archivo' | 'dossier_citas';
  cofradia: string;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  logoSrc: string;
  escudoSrc: string;
  origSrc: string;
  origAspect?: number;
  fotoRestauradaImgSrc?: string;
  fotoRestauradaVideoSrc?: string;
  fotoCajaNorm?: CajaResaltadoOCR | null;
  cajasResaltado: CajaResaltadoOCR[];
  escenas: EscenaLabEditorial[];
  subtitulos: SubtituloLab[];
}

const TexturaPapelArchivo: React.FC = () => (
  <svg
    style={{
      position: 'absolute',
      inset: 0,
      width: '100%',
      height: '100%',
      opacity: 0.085,
      pointerEvents: 'none',
      mixBlendMode: 'multiply',
    }}
  >
    <filter id="archival-grain">
      <feTurbulence type="fractalNoise" baseFrequency="0.78" numOctaves="3" stitchTiles="stitch" />
      <feColorMatrix type="saturate" values="0" />
    </filter>
    <rect width="100%" height="100%" filter="url(#archival-grain)" />
  </svg>
);

const TrazosRoughOCR: React.FC<{
  cajas: CajaResaltadoOCR[];
  docWidth: number;
  docHeight: number;
  offsetX?: number;
  offsetY?: number;
  frameLocal: number;
  fps: number;
}> = ({ cajas, docWidth, docHeight, offsetX = 0, offsetY = 0, frameLocal, fps }) => {
  const pathsPorCaja = useMemo(() => {
    const gen = rough.generator();
    return (cajas || []).slice(0, 4).map((c) => {
      const x = (Math.max(0, Math.min(1000, c.xmin)) / 1000) * docWidth - offsetX;
      const y = (Math.max(0, Math.min(1000, c.ymin)) / 1000) * docHeight - offsetY;
      const w = Math.max(24, ((c.xmax - c.xmin) / 1000) * docWidth);
      const h = Math.max(16, ((c.ymax - c.ymin) / 1000) * docHeight);

      const drawable = gen.line(x, y + h * 0.56, x + w, y + h * 0.56, {
        stroke: '#B92B27',
        strokeWidth: Math.max(14, Math.min(34, h * 0.85)),
        roughness: 1.6,
        bowing: 0.9,
        seed: Math.round(x + y) || 19,
      });
      return { paths: gen.toPaths(drawable), len: w + 40 };
    });
  }, [cajas, docWidth, docHeight, offsetX, offsetY]);

  if (!pathsPorCaja.length) return null;

  return (
    <svg
      width={docWidth}
      height={docHeight}
      viewBox={`0 0 ${docWidth} ${docHeight}`}
      style={{ position: 'absolute', inset: 0, pointerEvents: 'none', mixBlendMode: 'multiply' }}
    >
      {pathsPorCaja.map((item, idx) => {
        const startF = Math.round(fps * (1.2 + idx * 1.1));
        const prog = interpolate(frameLocal, [startF, startF + Math.round(fps * 0.6)], [0, 1], {
          extrapolateLeft: 'clamp',
          extrapolateRight: 'clamp',
        });
        if (prog <= 0.01) return null;
        return item.paths.map((p, pIdx) => (
          <path
            key={`${idx}-${pIdx}`}
            d={p.d}
            stroke={p.stroke}
            strokeWidth={p.strokeWidth}
            fill="none"
            strokeLinecap="round"
            opacity={0.44}
            strokeDasharray={item.len}
            strokeDashoffset={item.len * (1 - prog)}
          />
        ));
      })}
    </svg>
  );
};

const EscenaPrensa3D: React.FC<{
  origSrc: string;
  origAspect: number;
  fotoVideoSrc?: string;
  fotoImgSrc?: string;
  fotoCaja?: CajaResaltadoOCR | null;
  cajas: CajaResaltadoOCR[];
  durFrames: number;
  periodico: string;
  fechaDoc: string;
  titular: string;
}> = ({ origSrc, origAspect, fotoVideoSrc, fotoImgSrc, fotoCaja, cajas, durFrames, periodico, fechaDoc, titular }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const innerW = 876;
  const aspectSafe = Math.max(0.5, Math.min(1.5, origAspect || 0.74));
  const innerH = Math.min(1180, Math.round(innerW / aspectSafe));
  const docW = innerW + 44;
  const docH = innerH + 44;

  // Rack-focus inicial de la plana completa (0.0s -> 0.7s)
  const blurInicial = interpolate(frame, [0, Math.round(fps * 0.7)], [7, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  // Caja del párrafo que se despega del periódico y viene al frente (estilo El Profeta)
  const popBox = useMemo<CajaResaltadoOCR | null>(() => {
    if (!cajas || cajas.length === 0) return null;
    const c0 = cajas[0];
    const cLast = cajas[Math.min(cajas.length - 1, 2)];
    return {
      ymin: Math.max(0, Math.min(c0.ymin, cLast.ymin) - 42),
      xmin: Math.max(0, Math.min(c0.xmin, cLast.xmin) - 36),
      ymax: Math.min(1000, Math.max(c0.ymax, cLast.ymax) + 65),
      xmax: Math.min(1000, Math.max(c0.xmax, cLast.xmax) + 36),
    };
  }, [cajas]);

  // Física de elevación del párrafo hacia el espectador (a partir de 0.9s)
  const popProgress = popBox
    ? spring({ frame: Math.max(0, frame - Math.round(fps * 0.9)), fps, config: { damping: 16, stiffness: 85 } })
    : 0;

  const blurFondoPop = popBox ? popProgress * 4.5 : 0;
  const blurTotalFondo = blurInicial + blurFondoPop;
  const brilloFondo = popBox ? interpolate(popProgress, [0, 1], [1.0, 0.72]) : 1.0;

  const zoom = interpolate(frame, [0, durFrames], [1.02, 1.15], { extrapolateRight: 'clamp' });
  const tiltX = interpolate(frame, [0, durFrames], [8, 2]);
  const tiltY = interpolate(frame, [0, durFrames], [-5, 3]);

  const fadeOut = interpolate(frame, [Math.max(0, durFrames - 12), durFrames], [1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  // Geometría del párrafo flotante en coordenadas de la página
  const pX = popBox ? (popBox.xmin / 1000) * innerW : 0;
  const pY = popBox ? (popBox.ymin / 1000) * innerH : 0;
  const pW = popBox ? Math.max(180, ((popBox.xmax - popBox.xmin) / 1000) * innerW) : 0;
  const pH = popBox ? Math.max(90, ((popBox.ymax - popBox.ymin) / 1000) * innerH) : 0;

  const targetScalePop = popBox ? Math.min(1.92, Math.max(1.22, 860 / pW)) : 1;
  const curScalePop = interpolate(popProgress, [0, 1], [1, targetScalePop]);
  const moveCenterX = popBox ? (innerW * 0.5 - (pX + pW * 0.5)) * popProgress : 0;
  const moveCenterY = popBox ? (innerH * 0.44 - (pY + pH * 0.5)) * popProgress : 0;

  return (
    <AbsoluteFill style={{ opacity: fadeOut, justifyContent: 'center', alignItems: 'center' }}>
      <div
        style={{
          marginTop: 70,
          width: docW,
          height: docH,
          position: 'relative',
          transform: `perspective(1400px) rotateX(${tiltX * (1 - popProgress * 0.65)}deg) rotateY(${tiltY * (1 - popProgress * 0.65)}deg) scale(${zoom})`,
        }}
      >
        {/* Capa 1: Plana completa del periódico sobre la mesa */}
        <div
          style={{
            width: docW,
            height: docH,
            backgroundColor: '#EFE6D5',
            border: '1px solid #C8B89E',
            borderRadius: 6,
            padding: 22,
            boxShadow: '0 34px 70px rgba(0,0,0,0.68), 0 8px 20px rgba(0,0,0,0.45)',
            filter: `${blurTotalFondo > 0.1 ? `blur(${blurTotalFondo.toFixed(2)}px) ` : ''}brightness(${brilloFondo.toFixed(2)})`,
            overflow: 'hidden',
            position: 'relative',
          }}
        >
          {origSrc ? (
            <div style={{ position: 'relative', width: innerW, height: innerH, backgroundColor: '#EAE0CC' }}>
              <Img
                src={staticFile(origSrc)}
                style={{ width: '100%', height: '100%', objectFit: 'fill', filter: 'contrast(1.06) sepia(0.14)' }}
              />

              {fotoCaja && (fotoVideoSrc || fotoImgSrc) ? (
                <div
                  style={{
                    position: 'absolute',
                    top: `${(fotoCaja.ymin / 10).toFixed(2)}%`,
                    left: `${(fotoCaja.xmin / 10).toFixed(2)}%`,
                    width: `${((fotoCaja.xmax - fotoCaja.xmin) / 10).toFixed(2)}%`,
                    height: `${((fotoCaja.ymax - fotoCaja.ymin) / 10).toFixed(2)}%`,
                    overflow: 'hidden',
                    border: '1px solid rgba(58,44,34,0.65)',
                    filter: 'contrast(1.05) sepia(0.18)',
                  }}
                >
                  {fotoVideoSrc ? (
                    <Loop durationInFrames={180}>
                      <OffthreadVideo src={staticFile(fotoVideoSrc)} muted style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
                    </Loop>
                  ) : (
                    <Img src={staticFile(fotoImgSrc || '')} style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
                  )}
                </div>
              ) : null}
            </div>
          ) : (
            <div style={{ padding: 48, fontFamily: 'Georgia, serif', color: '#2A2421' }}>
              <div style={{ fontSize: 22, color: '#6A1B1A', fontWeight: 700 }}>{periodico} • {fechaDoc}</div>
              <div style={{ fontSize: 42, fontWeight: 700, marginTop: 18 }}>{titular}</div>
            </div>
          )}
          <TexturaPapelArchivo />
        </div>

        {/* Capa 2: Párrafo impreso que se desprende de la plana y viene al frente (estilo El Profeta) */}
        {origSrc && popBox ? (
          <div
            style={{
              position: 'absolute',
              top: 22 + pY,
              left: 22 + pX,
              width: pW,
              height: pH,
              overflow: 'hidden',
              backgroundColor: '#F4ECE0',
              borderRadius: 4,
              border: `${Math.max(1, popProgress * 2)}px solid rgba(110, 38, 37, ${(0.1 + 0.55 * popProgress).toFixed(2)})`,
              boxShadow: `0 ${Math.round(28 * popProgress)}px ${Math.round(62 * popProgress)}px rgba(0,0,0,${(0.82 * popProgress).toFixed(2)})`,
              transform: `translate3d(${moveCenterX}px, ${moveCenterY}px, 0) scale(${curScalePop})`,
              transformOrigin: 'center center',
            }}
          >
            <Img
              src={staticFile(origSrc)}
              style={{
                position: 'absolute',
                top: -pY,
                left: -pX,
                width: innerW,
                height: innerH,
                objectFit: 'fill',
                filter: 'contrast(1.08) sepia(0.10)',
              }}
            />
            <TrazosRoughOCR
              cajas={cajas}
              docWidth={innerW}
              docHeight={innerH}
              offsetX={pX}
              offsetY={pY}
              frameLocal={frame}
              fps={fps}
            />
            <TexturaPapelArchivo />
          </div>
        ) : null}
      </div>
    </AbsoluteFill>
  );
};

const EscenaFotoPeriodicoRestaurada: React.FC<{
  imgSrc: string;
  videoSrc?: string;
  durFrames: number;
  periodico: string;
  fechaDoc: string;
  titular: string;
}> = ({ imgSrc, videoSrc, durFrames, periodico, fechaDoc, titular }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const op = interpolate(frame, [0, 14, Math.max(15, durFrames - 12), durFrames], [0, 1, 1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const sCard = spring({ frame, fps, config: { damping: 18, stiffness: 90 } });
  const zoom = interpolate(frame, [0, durFrames], [1.02, 1.12], { extrapolateRight: 'clamp' });

  return (
    <AbsoluteFill style={{ opacity: op, justifyContent: 'center', alignItems: 'center', padding: '0 62px' }}>
      <div
        style={{
          marginTop: 45,
          width: '100%',
          backgroundColor: '#F4EFE6',
          border: '1px solid #B7A58C',
          borderRadius: 6,
          padding: 24,
          boxShadow: '0 32px 68px rgba(0,0,0,0.75)',
          transform: `perspective(1350px) rotateX(2deg) scale(${0.94 + 0.06 * sCard})`,
          position: 'relative',
        }}
      >
        <div style={{ width: '100%', height: 820, overflow: 'hidden', backgroundColor: '#191310', border: '1px solid #8C7369' }}>
          {videoSrc ? (
            <Loop durationInFrames={180}>
              <OffthreadVideo src={staticFile(videoSrc)} muted style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
            </Loop>
          ) : (
            <Img src={staticFile(imgSrc)} style={{ width: '100%', height: '100%', objectFit: 'cover', transform: `scale(${zoom})` }} />
          )}
        </div>
        <div style={{ marginTop: 18, borderTop: '1px solid #B8A78F', paddingTop: 12 }}>
          <div style={{ fontFamily: 'Georgia, serif', fontSize: 15, letterSpacing: 1.8, color: '#6A1B1A', fontWeight: 700 }}>
            FOTOGRAFÍA DE HEMEROTECA RESTAURADA • {periodico.toUpperCase()} {fechaDoc ? `(${fechaDoc})` : ''}
          </div>
          <div style={{ fontFamily: 'Georgia, serif', fontSize: 28, fontWeight: 700, color: '#241B17', marginTop: 4, lineHeight: 1.22 }}>
            {titular}
          </div>
        </div>
        <TexturaPapelArchivo />
      </div>
    </AbsoluteFill>
  );
};

const EscenaFotografiaArchivo: React.FC<{
  escena: EscenaLabEditorial;
  idx: number;
  durFrames: number;
  periodico: string;
  fechaDoc: string;
}> = ({ escena, idx, durFrames, periodico, fechaDoc }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const op = interpolate(frame, [0, 12, Math.max(13, durFrames - 12), durFrames], [0, 1, 1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const sCard = spring({ frame, fps, config: { damping: 18, stiffness: 95 } });
  const zoomImg = interpolate(frame, [0, durFrames], [1.02, 1.13], { extrapolateRight: 'clamp' });
  const tilt = interpolate(frame, [0, durFrames], [idx % 2 === 0 ? -3.5 : 3.5, idx % 2 === 0 ? 3 : -3]);

  return (
    <AbsoluteFill style={{ opacity: op, justifyContent: 'center', alignItems: 'center', padding: '0 64px' }}>
      <div
        style={{
          marginTop: 40,
          width: '100%',
          backgroundColor: '#F4EFE6',
          border: '1px solid #B7A58C',
          borderRadius: 6,
          padding: 24,
          boxShadow: '0 30px 64px rgba(0,0,0,0.72)',
          transform: `perspective(1300px) rotateY(${tilt}deg) scale(${0.94 + 0.06 * sCard})`,
          position: 'relative',
        }}
      >
        <div style={{ width: '100%', height: 780, overflow: 'hidden', backgroundColor: '#1E1613', border: '1px solid #8C7369' }}>
          <Img src={staticFile(escena.imgSrc)} style={{ width: '100%', height: '100%', objectFit: 'contain', transform: `scale(${zoomImg})` }} />
        </div>
        <div style={{ marginTop: 20, borderTop: '1px solid #B8A78F', paddingTop: 14 }}>
          <div style={{ fontFamily: 'Georgia, serif', fontSize: 16, letterSpacing: 1.8, color: '#6A1B1A', fontWeight: 700 }}>
            {periodico.toUpperCase()} {fechaDoc ? `• ${fechaDoc}` : ''}
          </div>
          <div style={{ fontFamily: 'Georgia, serif', fontSize: 30, fontWeight: 700, color: '#241B17', marginTop: 4, lineHeight: 1.22 }}>
            {escena.titulo}
          </div>
          {escena.cita ? (
            <div style={{ fontFamily: 'Georgia, serif', fontSize: 21, fontStyle: 'italic', color: '#4A3D37', marginTop: 8, lineHeight: 1.32 }}>
              {escena.cita}
            </div>
          ) : null}
        </div>
        <TexturaPapelArchivo />
      </div>
    </AbsoluteFill>
  );
};

export const LabEditorial: React.FC<LabEditorialProps> = (props) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const tSec = frame / fps;

  const tieneFotoPeriodico = Boolean(props.fotoRestauradaImgSrc);
  const tieneEscenas = Boolean(props.escenas && props.escenas.length > 0);

  const prensaFrames = (tieneFotoPeriodico || tieneEscenas)
    ? Math.max(155, Math.floor(durationInFrames * 0.38))
    : durationInFrames;
  const fotoFrames = tieneFotoPeriodico
    ? Math.min(195, Math.max(120, Math.floor(durationInFrames * 0.28)))
    : 0;
  const restoFrames = Math.max(0, durationInFrames - prensaFrames - fotoFrames);
  const nEsc = tieneEscenas ? props.escenas.length : 0;
  const framesPorEsc = nEsc > 0 ? Math.floor(restoFrames / nEsc) : 0;

  const subActual = (props.subtitulos || []).find((s) => tSec >= s.start && tSec <= s.end);
  const esCierre = frame >= durationInFrames - Math.round(fps * 3.8);

  return (
    <AbsoluteFill style={{ background: 'radial-gradient(circle at 50% 35%, #2D201A 0%, #19120E 65%, #110B09 100%)' }}>
      <Sequence from={0} durationInFrames={prensaFrames}>
        <EscenaPrensa3D
          origSrc={props.origSrc || (props.escenas[0]?.imgSrc ?? '')}
          origAspect={props.origAspect || 0.74}
          fotoVideoSrc={props.fotoRestauradaVideoSrc}
          fotoImgSrc={props.fotoRestauradaImgSrc}
          fotoCaja={props.fotoCajaNorm}
          cajas={props.cajasResaltado || []}
          durFrames={prensaFrames}
          periodico={props.periodico}
          fechaDoc={props.fechaDoc}
          titular={props.titular}
        />
      </Sequence>

      {tieneFotoPeriodico && fotoFrames >= 60 ? (
        <Sequence from={prensaFrames} durationInFrames={fotoFrames}>
          <EscenaFotoPeriodicoRestaurada
            imgSrc={props.fotoRestauradaImgSrc || ''}
            videoSrc={props.fotoRestauradaVideoSrc}
            durFrames={fotoFrames}
            periodico={props.periodico}
            fechaDoc={props.fechaDoc}
            titular={props.titular}
          />
        </Sequence>
      ) : null}

      {tieneEscenas && restoFrames >= 60
        ? props.escenas.map((esc, idx) => {
            const startF = prensaFrames + fotoFrames + idx * framesPorEsc;
            const dF = idx === nEsc - 1 ? restoFrames - idx * framesPorEsc : framesPorEsc;
            return (
              <Sequence key={idx} from={startF} durationInFrames={Math.max(30, dF)}>
                <EscenaFotografiaArchivo
                  escena={esc}
                  idx={idx}
                  durFrames={Math.max(30, dF)}
                  periodico={props.periodico}
                  fechaDoc={props.fechaDoc}
                />
              </Sequence>
            );
          })
        : null}

      <div
        style={{
          position: 'absolute',
          top: 0,
          left: 0,
          right: 0,
          height: 220,
          background: 'linear-gradient(180deg, rgba(16,11,9,0.92) 0%, rgba(16,11,9,0.55) 60%, transparent 100%)',
          pointerEvents: 'none',
        }}
      />
      <div
        style={{
          position: 'absolute',
          bottom: 0,
          left: 0,
          right: 0,
          height: 360,
          background: 'linear-gradient(0deg, rgba(16,11,9,0.94) 0%, rgba(16,11,9,0.62) 55%, transparent 100%)',
          pointerEvents: 'none',
        }}
      />

      <div style={{ position: 'absolute', top: 48, left: 54, right: 175, pointerEvents: 'none' }}>
        <div style={{ fontFamily: 'Georgia, "Times New Roman", serif', fontSize: 15, letterSpacing: 2.8, color: '#D4AF37', fontWeight: 700 }}>
          LAS CORRELATIVAS MURCIANAS • {props.periodico.toUpperCase()} {props.fechaDoc ? `(${props.fechaDoc})` : ''}
        </div>
        <div style={{ fontFamily: 'Georgia, "Times New Roman", serif', fontSize: 28, fontWeight: 700, color: '#F5F0E6', marginTop: 5, lineHeight: 1.18 }}>
          {props.cofradia}
        </div>
      </div>

      {props.logoSrc ? (
        <div
          style={{
            position: 'absolute',
            top: 44,
            right: 52,
            width: 88,
            height: 88,
            backgroundColor: '#F4EFE6',
            borderRadius: 6,
            padding: 6,
            border: '1px solid #8C7369',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          <Img src={staticFile(props.logoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
        </div>
      ) : null}

      {props.escudoSrc ? (
        <div
          style={{
            position: 'absolute',
            bottom: 48,
            left: 52,
            width: 74,
            height: 74,
            backgroundColor: '#F4EFE6',
            borderRadius: 6,
            padding: 5,
            border: '1px solid #8C7369',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          <Img src={staticFile(props.escudoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
        </div>
      ) : null}

      {subActual ? (
        <div style={{ position: 'absolute', left: 78, right: 78, bottom: 185, display: 'flex', justifyContent: 'center' }}>
          <div
            style={{
              backgroundColor: 'rgba(20, 14, 11, 0.88)',
              borderLeft: '4px solid #D4AF37',
              padding: '12px 22px',
              fontFamily: 'Georgia, "Times New Roman", serif',
              fontSize: 33,
              fontWeight: 700,
              color: '#F5F0E6',
              textAlign: 'center',
              lineHeight: 1.28,
              boxShadow: '0 10px 26px rgba(0,0,0,0.65)',
            }}
          >
            {subActual.text}
          </div>
        </div>
      ) : null}

      {esCierre ? (
        <div
          style={{
            position: 'absolute',
            left: 150,
            right: 72,
            bottom: 62,
            textAlign: 'right',
            fontFamily: 'Georgia, "Times New Roman", serif',
            fontSize: 21,
            fontWeight: 700,
            color: '#E5D8BF',
          }}
        >
          📂 Comenta «ARCHIVO» para el documento completo
        </div>
      ) : null}

      <div style={{ position: 'absolute', left: 146, right: 52, bottom: 40, height: 3, backgroundColor: 'rgba(244,239,230,0.22)' }}>
        <div style={{ width: `${Math.min(100, (frame / Math.max(1, durationInFrames - 1)) * 100)}%`, height: '100%', backgroundColor: '#D4AF37' }} />
      </div>
    </AbsoluteFill>
  );
};