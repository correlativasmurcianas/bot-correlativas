import React, { useMemo } from 'react';
import {
  AbsoluteFill,
  Easing,
  Img,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import rough from 'roughjs';

// =============================================================================
// TIPOS ESTRICTOS (cero `any`)
// =============================================================================

export type SubtituloPlataforma = {
  start: number;
  end: number;
  text: string;
};

export type PalabraPlataforma = {
  start: number;
  end: number;
  text: string;
};

export type EscenaApoyoPlataforma = {
  imgSrc: string;
  titulo: string;
  cita?: string;
};

export type CajaResaltadoPlataforma = {
  ymin: number;
  xmin: number;
  ymax: number;
  xmax: number;
};

export type PlataformaVideoProps = {
  durationInFrames: number;
  cofradia: string;
  periodico: string;
  fechaDoc: string;
  anio: number;
  titular: string;
  hookTitulo: string;
  preguntaDebate?: string;
  capituloLabel?: string;
  ctaTexto?: string;
  tunicaHex: string;
  acentoHex: string;
  fondoOscuroHex: string;
  logoSrc: string;
  escudoSrc: string;
  origSrc: string;
  origAspect?: number;
  escenas: EscenaApoyoPlataforma[];
  cajasResaltado?: CajaResaltadoPlataforma[];
  subtitulos: SubtituloPlataforma[];
  palabras?: PalabraPlataforma[];
};

const SERIF_FONT =
  "'Playfair Display', 'EB Garamond', 'Libre Baskerville', Georgia, 'Times New Roman', serif";
const SANS_FONT =
  "'Inter', 'Helvetica Neue', Arial, system-ui, -apple-system, sans-serif";

// =============================================================================
// DEFAULTS VERIFICADOS
// =============================================================================

export const defaultFacebookMemoriaProps: PlataformaVideoProps = {
  durationInFrames: 900,
  cofradia: 'Semana Santa de Murcia',
  periodico: 'Hemeroteca de Murcia',
  fechaDoc: '1948',
  anio: 1948,
  titular: 'Documento Histórico de Murcia',
  hookTitulo: 'Un episodio olvidado de Murcia',
  preguntaDebate: '¿Lo recordabas o te lo contaron en casa?',
  ctaTexto: 'Comenta ARCHIVO y recibe la lámina',
  tunicaHex: '#6A1B1A',
  acentoHex: '#C8A35A',
  fondoOscuroHex: '#1B1512',
  logoSrc: '',
  escudoSrc: '',
  origSrc: '',
  origAspect: 0.74,
  escenas: [],
  cajasResaltado: [],
  subtitulos: [],
  palabras: [],
};

export const defaultTikTokHookProps: PlataformaVideoProps = {
  ...defaultFacebookMemoriaProps,
  hookTitulo: 'MURCIA 1948: DATO DE ARCHIVO',
  ctaTexto: 'Guárdalo · Enlace en bio',
};

export const defaultDocumentalYT16x9Props: PlataformaVideoProps = {
  ...defaultFacebookMemoriaProps,
  durationInFrames: 1800,
  capituloLabel: 'CAPÍTULO I · ARCHIVO DOCUMENTAL',
  ctaTexto: 'Suscríbete y consulta las fuentes en la descripción',
  origAspect: 1.4,
};

// =============================================================================
// HELPERS DETERMINISTAS
// =============================================================================

function safeInterp(
  val: number,
  inRange: readonly number[],
  outRange: readonly number[],
  easing?: (t: number) => number,
): number {
  if (inRange.length < 2 || outRange.length !== inRange.length) {
    return outRange[0] ?? 0;
  }
  const sane: number[] = [inRange[0]];
  for (let i = 1; i < inRange.length; i++) {
    sane.push(Math.max(sane[i - 1] + 0.001, inRange[i]));
  }
  return interpolate(val, sane, [...outRange], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing,
  });
}

function agruparPalabras(palabras: PalabraPlataforma[], size = 4): SubtituloPlataforma[] {
  if (palabras.length === 0) return [];
  const grupos: SubtituloPlataforma[] = [];
  for (let i = 0; i < palabras.length; i += size) {
    const slice = palabras.slice(i, i + size);
    if (slice.length === 0) continue;
    grupos.push({
      start: slice[0].start,
      end: Math.max(slice[slice.length - 1].end, slice[0].start + 0.25),
      text: slice.map((w) => w.text).join(' '),
    });
  }
  return grupos;
}

function hexOrFallback(val: string | undefined, fb: string): string {
  const s = (val || '').trim();
  return /^#[0-9a-fA-F]{6}$/.test(s) ? s : fb;
}

const TexturaGranoSutil: React.FC = () => (
  <div
    style={{
      position: 'absolute',
      inset: 0,
      pointerEvents: 'none',
      opacity: 0.06,
      backgroundImage:
        'repeating-linear-gradient(0deg, rgba(255,244,225,0.08) 0px, rgba(255,244,225,0.08) 1px, transparent 1px, transparent 4px),' +
        'repeating-linear-gradient(90deg, rgba(0,0,0,0.22) 0px, rgba(0,0,0,0.22) 1px, transparent 1px, transparent 5px)',
    }}
  />
);

const TrazosSubrayadoRough: React.FC<{
  cajas: CajaResaltadoPlataforma[];
  w: number;
  h: number;
  frame: number;
  fps: number;
  acentoHex: string;
}> = ({ cajas, w, h, frame, fps, acentoHex }) => {
  const rutas = useMemo(() => {
    if (cajas.length === 0 || w <= 0 || h <= 0) return [];
    const gen = rough.generator();
    return cajas.slice(0, 3).map((c, idx) => {
      const x = (Math.max(0, Math.min(1000, c.xmin)) / 1000) * w;
      const y = (Math.max(0, Math.min(1000, c.ymin)) / 1000) * h;
      const rw = Math.max(24, ((Math.min(1000, c.xmax) - Math.max(0, c.xmin)) / 1000) * w);
      const rh = Math.max(16, ((Math.min(1000, c.ymax) - Math.max(0, c.ymin)) / 1000) * h);
      const dr = gen.rectangle(x - 4, y - 4, rw + 8, rh + 8, {
        stroke: acentoHex,
        strokeWidth: 4,
        roughness: 1.3,
        seed: idx + 17,
      });
      return { paths: gen.toPaths(dr), len: 2 * (rw + rh) + 40 };
    });
  }, [cajas, w, h, acentoHex]);

  if (rutas.length === 0) return null;

  return (
    <svg
      width={w}
      height={h}
      viewBox={`0 0 ${w} ${h}`}
      style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}
    >
      {rutas.map((it, i) => {
        const startF = Math.round(fps * (0.4 + i * 0.7));
        const p = safeInterp(frame, [startF, startF + Math.round(fps * 0.5)], [0, 1], Easing.out(Easing.cubic));
        if (p <= 0.01) return null;
        return it.paths.map((seg, sIdx) => (
          <path
            key={`${i}-${sIdx}`}
            d={seg.d}
            stroke={seg.stroke || acentoHex}
            strokeWidth={seg.strokeWidth || 4}
            fill="none"
            strokeLinecap="round"
            opacity={0.78}
            strokeDasharray={it.len}
            strokeDashoffset={it.len * (1 - p)}
          />
        ));
      })}
    </svg>
  );
};

// =============================================================================
// 1. COMPOSICIÓN NATIVA FACEBOOK (35-65+ MURCIA, 1080x1920)
// =============================================================================

export const FacebookMemoria: React.FC<PlataformaVideoProps> = (props) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const tSec = frame / fps;

  const tunica = hexOrFallback(props.tunicaHex, '#6A1B1A');
  const acento = hexOrFallback(props.acentoHex, '#C8A35A');
  const fondo = hexOrFallback(props.fondoOscuroHex, '#1B1512');

  const items = useMemo<EscenaApoyoPlataforma[]>(() => {
    const out: EscenaApoyoPlataforma[] = [];
    if (props.origSrc) {
      out.push({ imgSrc: props.origSrc, titulo: props.titular, cita: `${props.periodico} (${props.fechaDoc})` });
    }
    for (const e of props.escenas || []) {
      if (e.imgSrc) out.push(e);
    }
    if (out.length === 0) {
      out.push({ imgSrc: '', titulo: props.titular, cita: `${props.periodico} (${props.fechaDoc})` });
    }
    return out;
  }, [props.origSrc, props.escenas, props.titular, props.periodico, props.fechaDoc]);

  const idxEscena = Math.min(items.length - 1, Math.floor((frame / Math.max(1, durationInFrames)) * items.length));
  const durEscena = Math.max(1, Math.floor(durationInFrames / items.length));
  const fLocal = frame - idxEscena * durEscena;
  const esc = items[idxEscena];

  const zoom = safeInterp(fLocal, [0, durEscena], [1.0, 1.075], Easing.inOut(Easing.sin));
  const esCierre = frame >= durationInFrames - Math.round(fps * 4.2);
  const sCierre = spring({
    frame: Math.max(0, frame - (durationInFrames - Math.round(fps * 4.2))),
    fps,
    config: { damping: 14, stiffness: 130 },
  });

  const subActivo = (props.subtitulos || []).find((s) => tSec >= s.start && tSec <= s.end);

  return (
    <AbsoluteFill
      style={{
        background: `radial-gradient(circle at 50% 24%, ${tunica} 0%, ${fondo} 58%, #0E0B0A 100%)`,
      }}
    >
      <TexturaGranoSutil />

      {/* Banda superior con identidad de cofradía */}
      <div
        style={{
          position: 'absolute',
          top: 236,
          left: 64,
          right: 64,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          borderBottom: `3px solid ${acento}`,
          paddingBottom: 14,
          zIndex: 20,
        }}
      >
        <div style={{ flex: 1, paddingRight: 18 }}>
          <div style={{ fontFamily: SANS_FONT, fontSize: 18, fontWeight: 800, letterSpacing: 2, color: acento }}>
            MEMORIA DE MURCIA · {props.fechaDoc.toUpperCase()}
          </div>
          <div style={{ fontFamily: SERIF_FONT, fontSize: 34, fontWeight: 800, color: '#F7F2E8', marginTop: 4, lineHeight: 1.15 }}>
            {props.cofradia}
          </div>
        </div>
        {props.logoSrc ? (
          <div
            style={{
              width: 84,
              height: 84,
              borderRadius: 12,
              backgroundColor: '#F6F0E6',
              border: `2px solid ${acento}`,
              padding: 6,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            <Img src={staticFile(props.logoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
          </div>
        ) : null}
      </div>

      {/* Escenario principal amplio para lectura 35-65+ */}
      <div
        style={{
          position: 'absolute',
          top: 392,
          left: 64,
          right: 64,
          height: 760,
          borderRadius: 16,
          backgroundColor: '#EFE6D5',
          border: `3px solid ${acento}`,
          boxShadow: '0 28px 65px rgba(0,0,0,0.72)',
          overflow: 'hidden',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          padding: 18,
        }}
      >
        {esc.imgSrc ? (
          <div style={{ position: 'relative', width: '100%', height: '100%', overflow: 'hidden', borderRadius: 10 }}>
            <Img
              src={staticFile(esc.imgSrc)}
              style={{
                width: '100%',
                height: '100%',
                objectFit: 'contain',
                transform: `scale(${zoom})`,
                filter: 'contrast(1.06) sepia(0.08)',
              }}
            />
            {idxEscena === 0 && (props.cajasResaltado || []).length > 0 ? (
              <TrazosSubrayadoRough
                cajas={props.cajasResaltado || []}
                w={916}
                h={724}
                frame={fLocal}
                fps={fps}
                acentoHex={acento}
              />
            ) : null}
          </div>
        ) : (
          <div style={{ padding: 48, textAlign: 'center', fontFamily: SERIF_FONT, color: '#241B16' }}>
            <div style={{ fontSize: 28, color: tunica, fontWeight: 700 }}>{props.periodico}</div>
            <div style={{ fontSize: 48, fontWeight: 800, marginTop: 18, lineHeight: 1.2 }}>{props.titular}</div>
          </div>
        )}

        {/* Escudo exacto en esquina inferior izquierda si existe */}
        {props.escudoSrc ? (
          <div
            style={{
              position: 'absolute',
              bottom: 24,
              left: 24,
              width: 78,
              height: 78,
              borderRadius: 10,
              backgroundColor: 'rgba(247,242,232,0.95)',
              border: `2px solid ${acento}`,
              padding: 6,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            <Img src={staticFile(props.escudoSrc)} style={{ maxWidth: '100%', maxHeight: '100%', objectFit: 'contain' }} />
          </div>
        ) : null}

        {props.anio > 1600 ? (
          <div
            style={{
              position: 'absolute',
              top: 22,
              right: 22,
              backgroundColor: tunica,
              color: '#FAF5EC',
              border: `2px solid ${acento}`,
              padding: '6px 18px',
              borderRadius: 8,
              fontFamily: SERIF_FONT,
              fontSize: 32,
              fontWeight: 900,
            }}
          >
            {props.anio}
          </div>
        ) : null}
      </div>

      {/* Subtítulo grande y sereno (alta legibilidad 35-65+) */}
      {subActivo ? (
        <div
          style={{
            position: 'absolute',
            top: 1185,
            left: 64,
            right: 64,
            display: 'flex',
            justifyContent: 'center',
          }}
        >
          <div
            style={{
              backgroundColor: 'rgba(16,12,10,0.92)',
              border: `2px solid ${acento}`,
              borderRadius: 12,
              padding: '16px 26px',
              color: '#FAF6EE',
              fontFamily: SERIF_FONT,
              fontSize: 35,
              fontWeight: 700,
              lineHeight: 1.28,
              textAlign: 'center',
              boxShadow: '0 12px 30px rgba(0,0,0,0.55)',
            }}
          >
            {subActivo.text}
          </div>
        </div>
      ) : null}

      {/* Pregunta de debate y CTA de cierre */}
      {esCierre ? (
        <div
          style={{
            position: 'absolute',
            top: 1380,
            left: 64,
            right: 64,
            transform: `translateY(${(1 - sCierre) * 20}px)`,
            backgroundColor: '#F5EFE4',
            borderLeft: `10px solid ${tunica}`,
            borderRadius: 12,
            padding: '18px 24px',
            boxShadow: '0 14px 36px rgba(0,0,0,0.5)',
          }}
        >
          <div style={{ fontFamily: SERIF_FONT, fontSize: 30, fontWeight: 800, color: '#1F1814' }}>
            {props.preguntaDebate || '¿Lo recordabas tú o te hablaron de ello en casa?'}
          </div>
          <div style={{ fontFamily: SANS_FONT, fontSize: 22, fontWeight: 800, color: tunica, marginTop: 8 }}>
            {props.ctaTexto || 'Comenta ARCHIVO para recibir la lámina completa'}
          </div>
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

// =============================================================================
// 2. COMPOSICIÓN NATIVA TIKTOK (0-1.5s HOOK + CORTES RÁPIDOS, 1080x1920)
// =============================================================================

export const TikTokArchivoHook: React.FC<PlataformaVideoProps> = (props) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const tSec = frame / fps;

  const tunica = hexOrFallback(props.tunicaHex, '#6A1B1A');
  const acento = hexOrFallback(props.acentoHex, '#D4B062');
  const fondo = hexOrFallback(props.fondoOscuroHex, '#120E0C');

  const items = useMemo<EscenaApoyoPlataforma[]>(() => {
    const out: EscenaApoyoPlataforma[] = [];
    if (props.origSrc) out.push({ imgSrc: props.origSrc, titulo: props.titular });
    for (const e of props.escenas || []) {
      if (e.imgSrc) out.push(e);
    }
    if (out.length === 0) out.push({ imgSrc: '', titulo: props.titular });
    return out;
  }, [props.origSrc, props.escenas, props.titular]);

  // Cortes más ágiles estilo TikTok (~3.5s por plano máx.)
  const segFrames = Math.max(45, Math.round(fps * 3.5));
  const idx = Math.floor(frame / segFrames) % items.length;
  const fLoc = frame % segFrames;
  const esc = items[idx];

  const hookEnd = Math.round(fps * 2.0);
  const sHook = spring({ frame, fps, config: { damping: 12, stiffness: 210 } });
  const zoomFast = safeInterp(fLoc, [0, segFrames], [1.02, 1.12], Easing.out(Easing.cubic));
  const progPct = Math.min(100, (frame / Math.max(1, durationInFrames - 1)) * 100);

  const gruposPal = useMemo(() => agruparPalabras(props.palabras || [], 3), [props.palabras]);
  const usarPal = Boolean(props.palabras && props.palabras.length > 0);
  const bloqueActivo = usarPal
    ? gruposPal.find((g) => tSec >= g.start - 0.04 && tSec <= g.end + 0.08)
    : (props.subtitulos || []).find((s) => tSec >= s.start && tSec <= s.end);
  const palabrasVisibles = usarPal && bloqueActivo
    ? (props.palabras || []).filter((w) => w.start >= bloqueActivo.start - 0.04 && w.end <= bloqueActivo.end + 0.08)
    : [];

  return (
    <AbsoluteFill style={{ backgroundColor: fondo }}>
      <TexturaGranoSutil />

      {/* Fondo visual dinámico */}
      <div
        style={{
          position: 'absolute',
          top: 230,
          left: 72,
          right: 168,
          height: 920,
          borderRadius: 18,
          overflow: 'hidden',
          border: `3px solid ${acento}`,
          backgroundColor: '#1E1713',
          boxShadow: '0 24px 60px rgba(0,0,0,0.8)',
        }}
      >
        {esc.imgSrc ? (
          <Img
            src={staticFile(esc.imgSrc)}
            style={{
              width: '100%',
              height: '100%',
              objectFit: 'contain',
              transform: `scale(${zoomFast})`,
              filter: 'contrast(1.10)',
            }}
          />
        ) : (
          <div style={{ padding: 42, fontFamily: SERIF_FONT, color: '#F7F2E8', fontSize: 44, fontWeight: 800 }}>
            {props.titular}
          </div>
        )}
      </div>

      {/* Barra progreso superior segura */}
      <div style={{ position: 'absolute', top: 205, left: 72, right: 168, height: 6, borderRadius: 99, backgroundColor: 'rgba(255,255,255,0.2)', overflow: 'hidden' }}>
        <div style={{ width: `${progPct}%`, height: '100%', backgroundColor: acento }} />
      </div>

      {/* Logo + escudo discretos dentro de zona segura */}
      {props.logoSrc ? (
        <div style={{ position: 'absolute', top: 248, right: 184, width: 64, height: 64, borderRadius: 10, backgroundColor: '#F6F0E6', padding: 4, border: `2px solid ${acento}` }}>
          <Img src={staticFile(props.logoSrc)} style={{ width: '100%', height: '100%', objectFit: 'contain' }} />
        </div>
      ) : null}

      {/* Hook explosivo 0 - 2.0 s */}
      {frame <= hookEnd + 6 ? (
        <div
          style={{
            position: 'absolute',
            top: 256,
            left: 88,
            right: 260,
            transform: `scale(${0.88 + 0.12 * sHook})`,
            opacity: safeInterp(frame, [hookEnd - 6, hookEnd + 5], [1, 0]),
            backgroundColor: tunica,
            border: `2px solid ${acento}`,
            color: '#FFF9F0',
            padding: '12px 18px',
            borderRadius: 10,
            fontFamily: SANS_FONT,
            fontSize: 30,
            fontWeight: 900,
            textTransform: 'uppercase',
            lineHeight: 1.15,
            boxShadow: '0 14px 32px rgba(0,0,0,0.65)',
          }}
        >
          {(props.hookTitulo || props.titular).slice(0, 52)}
        </div>
      ) : null}

      {/* Subtítulos cinéticos palabra a palabra dentro del safe-rect TikTok */}
      {bloqueActivo ? (
        <div style={{ position: 'absolute', top: 1185, left: 72, right: 168, display: 'flex', justifyContent: 'center' }}>
          <div
            style={{
              backgroundColor: 'rgba(12,10,9,0.92)',
              borderLeft: `6px solid ${acento}`,
              borderRadius: 10,
              padding: '14px 20px',
              fontFamily: SANS_FONT,
              fontSize: 36,
              fontWeight: 900,
              color: '#FBF7F0',
              textAlign: 'center',
              lineHeight: 1.2,
              textTransform: 'uppercase',
            }}
          >
            {usarPal && palabrasVisibles.length > 0
              ? palabrasVisibles.map((w, i) => {
                  const activa = tSec >= w.start - 0.03 && tSec <= w.end + 0.05;
                  return (
                    <span
                      key={`${i}-${w.text}`}
                      style={{
                        display: 'inline-block',
                        marginRight: 10,
                        color: activa ? acento : '#FBF7F0',
                      }}
                    >
                      {w.text}
                    </span>
                  );
                })
              : bloqueActivo.text}
          </div>
        </div>
      ) : null}

      {/* CTA compacto cierre */}
      {frame >= durationInFrames - Math.round(fps * 3.0) ? (
        <div
          style={{
            position: 'absolute',
            top: 1365,
            left: 72,
            right: 168,
            display: 'flex',
            justifyContent: 'center',
          }}
        >
          <div
            style={{
              backgroundColor: acento,
              color: '#140F0C',
              fontFamily: SANS_FONT,
              fontSize: 22,
              fontWeight: 900,
              padding: '10px 22px',
              borderRadius: 99,
            }}
          >
            {props.ctaTexto || 'Guarda este documento · Enlace en bio'}
          </div>
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

// =============================================================================
// 3. COMPOSICIÓN NATIVA YOUTUBE DOCUMENTAL 16:9 (1920x1080 YPP + TV TCL C855)
// =============================================================================

export const DocumentalYT16x9: React.FC<PlataformaVideoProps> = (props) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  const tSec = frame / fps;

  const tunica = hexOrFallback(props.tunicaHex, '#6A1B1A');
  const acento = hexOrFallback(props.acentoHex, '#C8A35A');
  const fondo = hexOrFallback(props.fondoOscuroHex, '#14100E');

  const items = useMemo<EscenaApoyoPlataforma[]>(() => {
    const out: EscenaApoyoPlataforma[] = [];
    if (props.origSrc) {
      out.push({ imgSrc: props.origSrc, titulo: props.titular, cita: `${props.periodico} (${props.fechaDoc})` });
    }
    for (const e of props.escenas || []) {
      if (e.imgSrc) out.push(e);
    }
    if (out.length === 0) {
      out.push({ imgSrc: '', titulo: props.titular, cita: `${props.periodico} (${props.fechaDoc})` });
    }
    return out;
  }, [props.origSrc, props.escenas, props.titular, props.periodico, props.fechaDoc]);

  const idx = Math.min(items.length - 1, Math.floor((frame / Math.max(1, durationInFrames)) * items.length));
  const durLoc = Math.max(1, Math.floor(durationInFrames / items.length));
  const fLoc = frame - idx * durLoc;
  const esc = items[idx];

  const zoom = safeInterp(fLoc, [0, durLoc], [1.0, 1.07]);
  const sIntro = spring({ frame, fps, config: { damping: 16, stiffness: 110 } });
  const subActivo = (props.subtitulos || []).find((s) => tSec >= s.start && tSec <= s.end);
  const progPct = Math.min(100, (frame / Math.max(1, durationInFrames - 1)) * 100);

  return (
    <AbsoluteFill
      style={{
        background: `linear-gradient(125deg, ${fondo} 0%, ${tunica} 115%)`,
      }}
    >
      <TexturaGranoSutil />

      {/* Zona segura 16:9 (padding 96x54) */}
      <div
        style={{
          position: 'absolute',
          top: 54,
          left: 96,
          right: 96,
          bottom: 54,
          display: 'flex',
          flexDirection: 'column',
          justifyContent: 'space-between',
        }}
      >
        {/* Cabecera superior widescreen */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', borderBottom: `2px solid ${acento}`, paddingBottom: 14 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 18 }}>
            {props.escudoSrc ? (
              <div style={{ width: 60, height: 60, borderRadius: 8, backgroundColor: '#F6F0E6', padding: 5, border: `2px solid ${acento}` }}>
                <Img src={staticFile(props.escudoSrc)} style={{ width: '100%', height: '100%', objectFit: 'contain' }} />
              </div>
            ) : null}
            <div>
              <div style={{ fontFamily: SANS_FONT, fontSize: 16, fontWeight: 800, letterSpacing: 2.2, color: acento }}>
                {props.capituloLabel || `ARCHIVO DOCUMENTAL · ${props.periodico.toUpperCase()}`}
              </div>
              <div style={{ fontFamily: SERIF_FONT, fontSize: 30, fontWeight: 800, color: '#FAF5EC' }}>
                {props.cofradia} · {props.fechaDoc}
              </div>
            </div>
          </div>
          {props.logoSrc ? (
            <div style={{ width: 70, height: 70, borderRadius: 10, backgroundColor: '#F6F0E6', padding: 5, border: `2px solid ${acento}` }}>
              <Img src={staticFile(props.logoSrc)} style={{ width: '100%', height: '100%', objectFit: 'contain' }} />
            </div>
          ) : null}
        </div>

        {/* Escenario dividido 60 / 40 */}
        <div style={{ flex: 1, display: 'flex', gap: 38, marginTop: 28, marginBottom: 24, alignItems: 'stretch' }}>
          {/* Izquierda: Documento original o foto verificada animada */}
          <div
            style={{
              flex: '0 0 58%',
              borderRadius: 14,
              backgroundColor: '#EFE6D5',
              border: `3px solid ${acento}`,
              padding: 18,
              overflow: 'hidden',
              boxShadow: '0 24px 60px rgba(0,0,0,0.65)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            {esc.imgSrc ? (
              <Img
                src={staticFile(esc.imgSrc)}
                style={{
                  width: '100%',
                  height: '100%',
                  objectFit: 'contain',
                  transform: `scale(${zoom})`,
                  filter: 'contrast(1.06) sepia(0.08)',
                }}
              />
            ) : (
              <div style={{ fontFamily: SERIF_FONT, fontSize: 44, color: '#241B16', fontWeight: 800, textAlign: 'center', padding: 40 }}>
                {props.titular}
              </div>
            )}
          </div>

          {/* Derecha: Ficha histórica editorial legible en móvil y TV */}
          <div
            style={{
              flex: 1,
              display: 'flex',
              flexDirection: 'column',
              justifyContent: 'center',
              transform: `translateY(${(1 - sIntro) * 18}px)`,
            }}
          >
            {props.anio > 1600 ? (
              <div style={{ fontFamily: SERIF_FONT, fontSize: 96, fontWeight: 900, color: acento, lineHeight: 1, marginBottom: 14 }}>
                {props.anio}
              </div>
            ) : null}
            <div style={{ fontFamily: SERIF_FONT, fontSize: 46, fontWeight: 800, color: '#FAF5EC', lineHeight: 1.18 }}>
              {esc.titulo || props.titular}
            </div>
            {esc.cita ? (
              <div style={{ fontFamily: SERIF_FONT, fontSize: 27, fontStyle: 'italic', color: '#E8DFD0', marginTop: 22, borderLeft: `5px solid ${acento}`, paddingLeft: 20, lineHeight: 1.35 }}>
                {esc.cita}
              </div>
            ) : null}
            <div style={{ fontFamily: SANS_FONT, fontSize: 18, color: acento, fontWeight: 700, marginTop: 26, letterSpacing: 1.2 }}>
              Fuente: {props.periodico} · {props.fechaDoc}
            </div>
          </div>
        </div>

        {/* Subtítulo widescreen + barra de progreso */}
        <div>
          {subActivo ? (
            <div style={{ display: 'flex', justifyContent: 'center', marginBottom: 14 }}>
              <div
                style={{
                  backgroundColor: 'rgba(10,8,7,0.88)',
                  border: `1px solid ${acento}`,
                  borderRadius: 8,
                  padding: '10px 26px',
                  fontFamily: SANS_FONT,
                  fontSize: 30,
                  fontWeight: 700,
                  color: '#FAF5EC',
                  textAlign: 'center',
                }}
              >
                {subActivo.text}
              </div>
            </div>
          ) : null}
          <div style={{ height: 5, backgroundColor: 'rgba(255,255,255,0.18)', borderRadius: 99, overflow: 'hidden' }}>
            <div style={{ width: `${progPct}%`, height: '100%', backgroundColor: acento }} />
          </div>
        </div>
      </div>
    </AbsoluteFill>
  );
};
