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

export type CajaResaltadoOCR = {
  ymin: number;
  xmin: number;
  ymax: number;
  xmax: number;
  texto?: string;
};

export type EscenaLabEditorial = {
  imgSrc: string;
  titulo: string;
  cita: string;
};

export type SubtituloLab = {
  start: number;
  end: number;
  text: string;
};

export type LabEditorialProps = {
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
};

const TexturaPapelArchivo: React.FC<{ opacity?: number }> = ({ opacity = 0.085 }) => (
  <svg
    style={{
      position: 'absolute',
      inset: 0,
      width: '100%',
      height: '100%',
      opacity,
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
  color?: string;
}> = ({ cajas, docWidth, docHeight, offsetX = 0, offsetY = 0, frameLocal, fps, color = '#B92B27' }) => {
  const pathsPorCaja = useMemo(() => {
    const gen = rough.generator();
    return (cajas || []).slice(0, 4).map((c) => {
      const x = (Math.max(0, Math.min(1000, c.xmin)) / 1000) * docWidth - offsetX;
      const y = (Math.max(0, Math.min(1000, c.ymin)) / 1000) * docHeight - offsetY;
      const w = Math.max(24, ((c.xmax - c.xmin) / 1000) * docWidth);
      const h = Math.max(16, ((c.ymax - c.ymin) / 1000) * docHeight);

      const drawable = gen.line(x, y + h * 0.56, x + w, y + h * 0.56, {
        stroke: color,
        strokeWidth: Math.max(14, Math.min(34, h * 0.85)),
        roughness: 1.6,
        bowing: 0.9,
        seed: Math.round(x + y) || 19,
      });
      return { paths: gen.toPaths(drawable), len: w + 40 };
    });
  }, [cajas, docWidth, docHeight, offsetX, offsetY, color]);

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

// =============================================================================
// ESTILO 1: PRENSA MACRO CON PÁRRAFO POP-OUT FLOTANTE (ESTILO "EL PROFETA")
// =============================================================================
const EscenaPrensaMacro: React.FC<{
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

  const blurInicial = interpolate(frame, [0, Math.round(fps * 0.7)], [7, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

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

  const popProgress = popBox
    ? spring({ frame: Math.max(0, frame - Math.round(fps * 0.9)), fps, config: { damping: 16, stiffness: 85 } })
    : 0;

  // Capa estática pre-desenfocada animando solo opacity (evita recalcular blur en CPU cada frame)
  const opacidadBlurFondo = Math.min(1, blurInicial / 7 + (popBox ? popProgress * 0.85 : 0));

  const zoom = interpolate(frame, [0, durFrames], [1.02, 1.15], { extrapolateRight: 'clamp' });
  const tiltX = interpolate(frame, [0, durFrames], [8, 2]);
  const tiltY = interpolate(frame, [0, durFrames], [-5, 3]);

  const fadeOut = interpolate(frame, [Math.max(0, durFrames - 12), durFrames], [1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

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
        <div
          style={{
            width: docW,
            height: docH,
            backgroundColor: '#EFE6D5',
            border: '1px solid #C8B89E',
            borderRadius: 6,
            padding: 22,
            boxShadow: '0 34px 70px rgba(0,0,0,0.68), 0 8px 20px rgba(0,0,0,0.45)',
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

          {origSrc && opacidadBlurFondo > 0.01 ? (
            <div
              style={{
                position: 'absolute',
                inset: 22,
                opacity: opacidadBlurFondo,
                pointerEvents: 'none',
                overflow: 'hidden',
              }}
            >
              <Img
                src={staticFile(origSrc)}
                style={{
                  width: '100%',
                  height: '100%',
                  objectFit: 'fill',
                  filter: 'blur(5px) brightness(0.76) contrast(1.06) sepia(0.14)',
                }}
              />
            </div>
          ) : null}

          <TexturaPapelArchivo />
        </div>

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

// =============================================================================
// ESTILO 2: SPLIT-SCREEN DOCUMENTAL (FOTO EN VIVO ARRIBA + TABLERO CRÓNICA ABAJO)
// =============================================================================
const EscenaSplitDocumental: React.FC<{
  imgSrc: string;
  videoSrc?: string;
  durFrames: number;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  cita: string;
}> = ({ imgSrc, videoSrc, durFrames, periodico, fechaDoc, anio, titular, cita }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const op = interpolate(frame, [0, 10, Math.max(11, durFrames - 10), durFrames], [0, 1, 1, 0]);
  const sTop = spring({ frame, fps, config: { damping: 17, stiffness: 95 } });
  const sBottom = spring({ frame: Math.max(0, frame - 5), fps, config: { damping: 15, stiffness: 105 } });
  const zoomImg = interpolate(frame, [0, durFrames], [1.0, 1.12], { extrapolateRight: 'clamp' });

  return (
    <AbsoluteFill style={{ opacity: op, padding: '160px 48px 120px 48px', gap: 24, display: 'flex', flexDirection: 'column' }}>
      {/* Mitad superior: fotografía/vídeo en ventana documental */}
      <div
        style={{
          flex: '0 0 54%',
          backgroundColor: '#160E0B',
          borderRadius: 14,
          overflow: 'hidden',
          border: '2px solid rgba(212, 175, 55, 0.75)',
          boxShadow: '0 20px 50px rgba(0,0,0,0.85)',
          position: 'relative',
          transform: `scale(${0.94 + 0.06 * sTop})`,
        }}
      >
        {videoSrc ? (
          <Loop durationInFrames={180}>
            <OffthreadVideo src={staticFile(videoSrc)} muted style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
          </Loop>
        ) : imgSrc ? (
          <Img src={staticFile(imgSrc)} style={{ width: '100%', height: '100%', objectFit: 'cover', transform: `scale(${zoomImg})` }} />
        ) : null}
        <div style={{ position: 'absolute', top: 18, left: 22, backgroundColor: 'rgba(106, 27, 26, 0.92)', color: '#F5F0E6', padding: '6px 14px', borderRadius: 4, fontFamily: 'Georgia, serif', fontSize: 16, fontWeight: 700, letterSpacing: 1.5 }}>
          {anio > 1800 ? `MURCIA • AÑO ${anio}` : 'DOCUMENTO DE ARCHIVO'}
        </div>
      </div>

      {/* Mitad inferior: tarjeta tipo tablero de hemeroteca con titular y cita */}
      <div
        style={{
          flex: '1',
          backgroundColor: '#F4ECE0',
          borderRadius: 14,
          border: '2px solid #8C7369',
          borderLeft: '12px solid #6E2625',
          padding: '24px 30px',
          boxShadow: '0 16px 45px rgba(0,0,0,0.65)',
          transform: `translateY(${(1 - sBottom) * 40}px)`,
          position: 'relative',
          overflow: 'hidden',
          display: 'flex',
          flexDirection: 'column',
          justifyContent: 'center',
        }}
      >
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 15, letterSpacing: 2.2, color: '#6A1B1A', fontWeight: 700 }}>
          {periodico.toUpperCase()} {fechaDoc ? `(${fechaDoc})` : ''}
        </div>
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 32, fontWeight: 700, color: '#2A2421', marginTop: 6, lineHeight: 1.22 }}>
          {titular}
        </div>
        {cita ? (
          <div style={{ fontFamily: 'Georgia, serif', fontSize: 22, fontStyle: 'italic', color: '#5A4A42', marginTop: 12, lineHeight: 1.34 }}>
            {cita}
          </div>
        ) : null}
        <TexturaPapelArchivo opacity={0.12} />
      </div>
    </AbsoluteFill>
  );
};

// =============================================================================
// ESTILO 3: EXPEDIENTE HISTÓRICO Y COMPARATIVA (IMPACTO AÑO 0.4S + TARJETAS)
// =============================================================================
const EscenaExpedienteArchivo: React.FC<{
  origSrc: string;
  imgSrc?: string;
  durFrames: number;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  cita: string;
}> = ({ origSrc, imgSrc, durFrames, periodico, fechaDoc, anio, titular, cita }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const op = interpolate(frame, [0, 8, Math.max(9, durFrames - 10), durFrames], [0, 1, 1, 0]);

  // Apertura ultrarrápida: estampilla del año en frame 0 a 14
  const sSello = spring({ frame, fps, config: { damping: 13, stiffness: 140 } });
  const rotDoc = interpolate(frame, [0, durFrames], [-3.5, 3.5]);

  return (
    <AbsoluteFill style={{ opacity: op, justifyContent: 'center', alignItems: 'center', padding: '160px 52px 140px 52px' }}>
      {/* Sello de año grande de apertura */}
      <div
        style={{
          position: 'absolute',
          top: 175,
          left: 56,
          backgroundColor: '#6A1B1A',
          color: '#F4EFE6',
          border: '2px solid #D4AF37',
          padding: '8px 24px',
          borderRadius: 6,
          fontFamily: 'Georgia, serif',
          fontSize: 34,
          fontWeight: 700,
          letterSpacing: 3,
          boxShadow: '0 10px 24px rgba(0,0,0,0.7)',
          transform: `scale(${0.8 + 0.2 * sSello}) rotate(-2deg)`,
          zIndex: 10,
        }}
      >
        {anio > 1800 ? `AÑO ${anio}` : 'LEGAJO'}
      </div>

      {/* Expediente central con borde doble simulando encuadernación notarial */}
      <div
        style={{
          width: '100%',
          height: 1020,
          backgroundColor: '#EBE2D0',
          border: '3px solid #6E2625',
          borderRadius: 8,
          padding: 24,
          boxShadow: '0 28px 65px rgba(0,0,0,0.85)',
          transform: `perspective(1200px) rotateY(${rotDoc}deg)`,
          position: 'relative',
          display: 'flex',
          flexDirection: 'column',
          gap: 18,
          overflow: 'hidden',
        }}
      >
        <div style={{ flex: '1', overflow: 'hidden', borderRadius: 4, border: '1px solid #8C7369', backgroundColor: '#1A120E' }}>
          <Img
            src={staticFile(imgSrc || origSrc)}
            style={{ width: '100%', height: '100%', objectFit: 'contain', filter: 'contrast(1.08) sepia(0.22)' }}
          />
        </div>
        <div style={{ backgroundColor: '#F4EFE6', padding: '14px 20px', borderRadius: 4, border: '1px solid #C4B59E' }}>
          <div style={{ fontFamily: 'Georgia, serif', fontSize: 14, letterSpacing: 1.5, color: '#6A1B1A', fontWeight: 700 }}>
            {periodico.toUpperCase()} • {fechaDoc}
          </div>
          <div style={{ fontFamily: 'Georgia, serif', fontSize: 25, fontWeight: 700, color: '#2A2421', marginTop: 4, lineHeight: 1.22 }}>
            {titular}
          </div>
          {cita ? (
            <div style={{ fontFamily: 'Georgia, serif', fontSize: 18, fontStyle: 'italic', color: '#5A4A42', marginTop: 6 }}>
              {cita}
            </div>
          ) : null}
        </div>
        <TexturaPapelArchivo opacity={0.14} />
      </div>
    </AbsoluteFill>
  );
};

// =============================================================================
// ESTILO 4: DOSSIER DE CITAS KINÉTICO (FONDO PERGAMINO CLARO, ESTILO VOZ / NYT)
// =============================================================================
const EscenaDossierCitasClaro: React.FC<{
  origSrc: string;
  durFrames: number;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  cajas: CajaResaltadoOCR[];
}> = ({ origSrc, durFrames, periodico, fechaDoc, anio, titular, cajas }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const op = interpolate(frame, [0, 10, Math.max(11, durFrames - 10), durFrames], [0, 1, 1, 0]);
  const sDoc = spring({ frame, fps, config: { damping: 16, stiffness: 100 } });
  const sTexto = spring({ frame: Math.max(0, frame - 8), fps, config: { damping: 14, stiffness: 115 } });

  const citaPrincipal = useMemo(() => {
    const c = (cajas || []).find((x) => x.texto && x.texto.length >= 15);
    return c && c.texto ? c.texto : titular;
  }, [cajas, titular]);

  return (
    <AbsoluteFill style={{ opacity: op, padding: '160px 44px 120px 44px', display: 'flex', flexDirection: 'column', gap: 26, justifyContent: 'center' }}>
      {/* Plana histórica flotante */}
      <div
        style={{
          width: '100%',
          height: 640,
          backgroundColor: '#FFFFFF',
          border: '1px solid #C4B59E',
          borderRadius: 8,
          overflow: 'hidden',
          boxShadow: '0 22px 55px rgba(44, 28, 20, 0.28)',
          transform: `scale(${0.92 + 0.08 * sDoc}) rotate(-1.5deg)`,
          position: 'relative',
        }}
      >
        <Img src={staticFile(origSrc)} style={{ width: '100%', height: '100%', objectFit: 'contain' }} />
        <TrazosRoughOCR
          cajas={cajas}
          docWidth={990}
          docHeight={640}
          frameLocal={frame}
          fps={fps}
          color="#8B1E1D"
        />
        <div style={{ position: 'absolute', bottom: 12, right: 16, backgroundColor: 'rgba(244,239,230,0.92)', border: '1px solid #8C7369', padding: '4px 12px', borderRadius: 4, fontFamily: 'Georgia, serif', fontSize: 14, color: '#3B322E' }}>
          {periodico} {fechaDoc ? `• ${fechaDoc}` : ''}
        </div>
      </div>

      {/* Cita tipográfica gigante en fondo claro */}
      <div
        style={{
          backgroundColor: '#FFFFFF',
          borderRadius: 10,
          border: '1px solid #D5C7B0',
          borderLeft: '10px solid #8B1E1D',
          padding: '24px 28px',
          boxShadow: '0 14px 40px rgba(44, 28, 20, 0.18)',
          transform: `translateY(${(1 - sTexto) * 35}px)`,
        }}
      >
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 14, letterSpacing: 2, color: '#8B1E1D', fontWeight: 700 }}>
          {anio > 1800 ? `TESTIMONIO DE ${anio}` : 'TRANSCRIPCIÓN EXACTA'}
        </div>
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 32, fontWeight: 700, color: '#1A1412', marginTop: 8, lineHeight: 1.28 }}>
          «{citaPrincipal}»
        </div>
      </div>
    </AbsoluteFill>
  );
};

// =============================================================================
// COMPONENTE PRINCIPAL: LAB EDITORIAL
// =============================================================================
export const LabEditorial: React.FC<LabEditorialProps> = (props) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const tSec = frame / fps;

  const estilo = props.estilo || 'prensa_macro';
  const esClaro = estilo === 'dossier_citas';
  const esSplit = estilo === 'cronica_3d';
  const esExpediente = estilo === 'comparativa_archivo';

  // Fondos completamente contrastados según el estilo
  const bgStyle: React.CSSProperties = esClaro
    ? { background: 'linear-gradient(160deg, #F4EFE6 0%, #E9DECA 50%, #DDD1B8 100%)' }
    : esExpediente
      ? { background: 'radial-gradient(circle at 50% 25%, #2B1312 0%, #160808 65%, #0B0404 100%)' }
      : esSplit
        ? { background: 'linear-gradient(180deg, #1C120D 0%, #120A07 50%, #0D0705 100%)' }
        : { background: 'radial-gradient(circle at 50% 35%, #2D201A 0%, #19120E 65%, #110B09 100%)' };

  const subActual = (props.subtitulos || []).find((s) => tSec >= s.start && tSec <= s.end);
  const esCierre = frame >= durationInFrames - Math.round(fps * 3.8);

  const escenaActual = (props.escenas && props.escenas.length > 0)
    ? props.escenas[0]
    : { imgSrc: props.origSrc, titulo: props.titular, cita: '' };

  return (
    <AbsoluteFill style={bgStyle}>
      {/* 1. SELECCIÓN DE LENGUAJE VISUAL SEGÚN props.estilo */}
      {estilo === 'cronica_3d' ? (
        <Sequence from={0} durationInFrames={durationInFrames}>
          <EscenaSplitDocumental
            imgSrc={props.fotoRestauradaImgSrc || escenaActual.imgSrc}
            videoSrc={props.fotoRestauradaVideoSrc}
            durFrames={durationInFrames}
            periodico={props.periodico}
            fechaDoc={props.fechaDoc}
            anio={props.anio}
            titular={props.titular}
            cita={escenaActual.cita}
          />
        </Sequence>
      ) : estilo === 'comparativa_archivo' ? (
        <Sequence from={0} durationInFrames={durationInFrames}>
          <EscenaExpedienteArchivo
            origSrc={props.origSrc}
            imgSrc={escenaActual.imgSrc}
            durFrames={durationInFrames}
            periodico={props.periodico}
            fechaDoc={props.fechaDoc}
            anio={props.anio}
            titular={props.titular}
            cita={escenaActual.cita}
          />
        </Sequence>
      ) : estilo === 'dossier_citas' ? (
        <Sequence from={0} durationInFrames={durationInFrames}>
          <EscenaDossierCitasClaro
            origSrc={props.origSrc}
            durFrames={durationInFrames}
            periodico={props.periodico}
            fechaDoc={props.fechaDoc}
            anio={props.anio}
            titular={props.titular}
            cajas={props.cajasResaltado || []}
          />
        </Sequence>
      ) : (
        /* Modo prensa_macro por defecto */
        <Sequence from={0} durationInFrames={durationInFrames}>
          <EscenaPrensaMacro
            origSrc={props.origSrc}
            origAspect={props.origAspect || 0.74}
            fotoVideoSrc={props.fotoRestauradaVideoSrc}
            fotoImgSrc={props.fotoRestauradaImgSrc}
            fotoCaja={props.fotoCajaNorm}
            cajas={props.cajasResaltado || []}
            durFrames={durationInFrames}
            periodico={props.periodico}
            fechaDoc={props.fechaDoc}
            titular={props.titular}
          />
        </Sequence>
      )}

      {/* Degradados cinemáticos superiores e inferiores (solo en modos oscuros) */}
      {!esClaro ? (
        <>
          <div
            style={{
              position: 'absolute',
              top: 0,
              left: 0,
              right: 0,
              height: 200,
              background: 'linear-gradient(180deg, rgba(16,11,9,0.92) 0%, rgba(16,11,9,0.45) 60%, transparent 100%)',
              pointerEvents: 'none',
            }}
          />
          <div
            style={{
              position: 'absolute',
              bottom: 0,
              left: 0,
              right: 0,
              height: 320,
              background: 'linear-gradient(0deg, rgba(16,11,9,0.94) 0%, rgba(16,11,9,0.55) 55%, transparent 100%)',
              pointerEvents: 'none',
            }}
          />
        </>
      ) : null}

      {/* Cabecera oficial */}
      <div style={{ position: 'absolute', top: 48, left: 54, right: 175, pointerEvents: 'none' }}>
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 15, letterSpacing: 2.8, color: esClaro ? '#8B1E1D' : '#D4AF37', fontWeight: 700 }}>
          LAS CORRELATIVAS MURCIANAS • {props.periodico.toUpperCase()} {props.fechaDoc ? `(${props.fechaDoc})` : ''}
        </div>
        <div style={{ fontFamily: 'Georgia, serif', fontSize: 28, fontWeight: 700, color: esClaro ? '#2A2421' : '#F5F0E6', marginTop: 5, lineHeight: 1.18 }}>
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
            borderRadius: 8,
            padding: 6,
            border: '1px solid #8C7369',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            boxShadow: '0 6px 18px rgba(0,0,0,0.3)',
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
            borderRadius: 8,
            padding: 5,
            border: '1px solid #8C7369',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            boxShadow: '0 6px 18px rgba(0,0,0,0.3)',
          }}
        >
          <Img src={staticFile(props.escudoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
        </div>
      ) : null}

      {/* Subtítulos broadcast */}
      {subActual ? (
        <div style={{ position: 'absolute', left: 78, right: 78, bottom: 185, display: 'flex', justifyContent: 'center' }}>
          <div
            style={{
              backgroundColor: esClaro ? 'rgba(255, 255, 255, 0.94)' : 'rgba(20, 14, 11, 0.88)',
              border: esClaro ? '1px solid #D5C7B0' : undefined,
              borderLeft: `4px solid ${esClaro ? '#8B1E1D' : '#D4AF37'}`,
              padding: '12px 22px',
              fontFamily: 'Georgia, serif',
              fontSize: 33,
              fontWeight: 700,
              color: esClaro ? '#1A1412' : '#F5F0E6',
              textAlign: 'center',
              lineHeight: 1.28,
              boxShadow: '0 10px 26px rgba(0,0,0,0.4)',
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
            fontFamily: 'Georgia, serif',
            fontSize: 21,
            fontWeight: 700,
            color: esClaro ? '#6A1B1A' : '#E5D8BF',
          }}
        >
          📂 Comenta «ARCHIVO» para el documento completo
        </div>
      ) : null}

      {/* Barra de progreso */}
      <div style={{ position: 'absolute', left: 146, right: 52, bottom: 40, height: 3, backgroundColor: esClaro ? 'rgba(110,38,37,0.2)' : 'rgba(244,239,230,0.22)' }}>
        <div style={{ width: `${Math.min(100, (frame / Math.max(1, durationInFrames - 1)) * 100)}%`, height: '100%', backgroundColor: esClaro ? '#8B1E1D' : '#D4AF37' }} />
      </div>
    </AbsoluteFill>
  );
};
