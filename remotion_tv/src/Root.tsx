import React from 'react';
import { Composition } from 'remotion';
import { DocumentalTV, DocumentalTVProps } from './DocumentalTV';
import { CineHuerta, CineHuertaProps } from './CineHuerta';
import { LabEditorial, LabEditorialProps } from './LabEditorial';
import {
  CuriosidadesCofrades,
  defaultCuriosidadesProps,
} from './CuriosidadesCofrades';
import {
  DocumentalYT16x9,
  FacebookMemoria,
  TikTokArchivoHook,
  defaultDocumentalYT16x9Props,
  defaultFacebookMemoriaProps,
  defaultTikTokHookProps,
} from './ModosPlataforma';
import {
  HistoriaIlustrada,
  PROPS_DEMO_HISTORIA_ILUSTRADA,
  calcularFramesHistoriaIlustrada,
} from './HistoriaIlustrada';
import {
  ProcesionNocturna,
  PROPS_DEMO_PROCESION_NOCTURNA,
  calcularFramesProcesionNocturna,
} from './ProcesionNocturna';
import {
  CronicaAtmosferica,
  PROPS_DEMO_CRONICA_ATMOSFERICA,
  calcularFramesCronicaAtmosferica,
} from './CronicaAtmosferica';
import {
  DioramaPapel,
  PROPS_DEMO_DIORAMA_PAPEL,
  calcularFramesDioramaPapel,
} from './DioramaPapel';

const defaultDocProps: DocumentalTVProps = {
  durationInFrames: 900,
  cofradia: 'Semana Santa de Murcia',
  periodico: 'Hemeroteca de Murcia',
  fechaDoc: '1900',
  anio: 1900,
  epocaNombre: 'Archivo Histórico',
  titular: 'Documento Histórico de Murcia',
  logoSrc: '',
  escudoSrc: '',
  origSrc: '',
  estudioSrc: '',
  ambienteImgSrc: '',
  ambienteVideoSrc: '',
  ambienteFrames: 150,
  torreSrc: '',
  escenas: [],
  subtitulos: [],
};

const defaultCineProps: CineHuertaProps = {
  durationInFrames: 900,
  cofradia: 'Semana Santa de Murcia',
  periodico: 'Hemeroteca de Murcia',
  fechaDoc: '1900',
  anio: 1900,
  titular: 'Documento Histórico de Murcia',
  logoSrc: '',
  escudoSrc: '',
  origSrc: '',
  ambienteImgSrc: '',
  ambienteVideoSrc: '',
  ambienteFrames: 150,
  torreSrc: '',
  escenas: [],
  subtitulos: [],
};

const defaultLabProps: LabEditorialProps = {
  durationInFrames: 900,
  estilo: 'prensa_macro',
  cofradia: 'Semana Santa de Murcia',
  periodico: 'Hemeroteca de Murcia',
  fechaDoc: '1900',
  anio: 1900,
  titular: 'Documento Histórico de Murcia',
  logoSrc: '',
  escudoSrc: '',
  origSrc: '',
  cajasResaltado: [],
  escenas: [],
  subtitulos: [],
};

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="DocumentalTV"
        component={DocumentalTV}
        durationInFrames={900}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={defaultDocProps}
        calculateMetadata={({ props }) => ({
          durationInFrames: Math.max(150, Number(props.durationInFrames) || 900),
        })}
      />
      <Composition
        id="CineHuerta"
        component={CineHuerta}
        durationInFrames={900}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={defaultCineProps}
        calculateMetadata={({ props }) => ({
          durationInFrames: Math.max(150, Number(props.durationInFrames) || 900),
        })}
      />
      <Composition
        id="LabEditorial"
        component={LabEditorial}
        durationInFrames={900}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={defaultLabProps}
        calculateMetadata={({ props }) => ({
          durationInFrames: Math.max(150, Number(props.durationInFrames) || 900),
        })}
      />
      <Composition
        id="CuriosidadesCofrades"
        component={CuriosidadesCofrades as any}
        durationInFrames={900}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={defaultCuriosidadesProps}
        calculateMetadata={({ props }) => ({
          durationInFrames: Math.max(150, Number((props as any).durationInFrames) || 900),
        })}
      />
      <Composition
        id="FacebookMemoria"
        component={FacebookMemoria}
        durationInFrames={900}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={defaultFacebookMemoriaProps}
        calculateMetadata={({ props }) => ({
          durationInFrames: Math.max(150, Number(props.durationInFrames) || 900),
        })}
      />
      <Composition
        id="TikTokArchivoHook"
        component={TikTokArchivoHook}
        durationInFrames={900}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={defaultTikTokHookProps}
        calculateMetadata={({ props }) => ({
          durationInFrames: Math.max(150, Number(props.durationInFrames) || 900),
        })}
      />
      <Composition
        id="DocumentalYT16x9"
        component={DocumentalYT16x9}
        durationInFrames={1800}
        fps={30}
        width={1920}
        height={1080}
        defaultProps={defaultDocumentalYT16x9Props}
        calculateMetadata={({ props }) => ({
          durationInFrames: Math.max(150, Number(props.durationInFrames) || 1800),
        })}
      />
      <Composition
        id="HistoriaIlustrada"
        component={HistoriaIlustrada}
        durationInFrames={calcularFramesHistoriaIlustrada(PROPS_DEMO_HISTORIA_ILUSTRADA.escenas, 30)}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={PROPS_DEMO_HISTORIA_ILUSTRADA}
        calculateMetadata={({ props }) => ({
          durationInFrames: calcularFramesHistoriaIlustrada(props.escenas, 30),
        })}
      />
      <Composition
        id="ProcesionNocturna"
        component={ProcesionNocturna}
        durationInFrames={calcularFramesProcesionNocturna(PROPS_DEMO_PROCESION_NOCTURNA.escenas, 30)}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={PROPS_DEMO_PROCESION_NOCTURNA}
        calculateMetadata={({ props }) => ({
          durationInFrames: calcularFramesProcesionNocturna(props.escenas, 30),
        })}
      />
      <Composition
        id="CronicaAtmosferica"
        component={CronicaAtmosferica}
        durationInFrames={calcularFramesCronicaAtmosferica(PROPS_DEMO_CRONICA_ATMOSFERICA.escenas, 30)}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={PROPS_DEMO_CRONICA_ATMOSFERICA}
        calculateMetadata={({ props }) => ({
          durationInFrames: calcularFramesCronicaAtmosferica(props.escenas, 30),
        })}
      />
      <Composition
        id="DioramaPapel"
        component={DioramaPapel}
        durationInFrames={calcularFramesDioramaPapel(PROPS_DEMO_DIORAMA_PAPEL.escenas, 30)}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={PROPS_DEMO_DIORAMA_PAPEL}
        calculateMetadata={({ props }) => ({
          durationInFrames: calcularFramesDioramaPapel(props.escenas, 30),
        })}
      />
    </>
  );
};