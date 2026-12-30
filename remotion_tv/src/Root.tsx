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
  EscenaIlustrada,
  HistoriaIlustrada,
  PROPS_DEMO_HISTORIA_ILUSTRADA,
  calcularFramesHistoriaIlustrada,
} from './HistoriaIlustrada';
import {
  EscenaNocturna,
  ProcesionNocturna,
  PROPS_DEMO_PROCESION_NOCTURNA,
  calcularFramesProcesionNocturna,
} from './ProcesionNocturna';
import {
  CronicaAtmosferica,
  EscenaAtmosferica,
  PROPS_DEMO_CRONICA_ATMOSFERICA,
  calcularFramesCronicaAtmosferica,
} from './CronicaAtmosferica';
import {
  DioramaPapel,
  EscenaPapel,
  PROPS_DEMO_DIORAMA_PAPEL,
  calcularFramesDioramaPapel,
} from './DioramaPapel';
import {
  EscenaLeyenda,
  LeyendaAnimada,
  PROPS_DEMO_LEYENDA_ANIMADA,
  calcularFramesLeyendaAnimada,
} from './LeyendaAnimada';
import {
  CuadernoAcuarela,
  EscenaAcuarela,
  PROPS_DEMO_CUADERNO_ACUARELA,
  calcularFramesCuadernoAcuarela,
} from './CuadernoAcuarela';
import {
  EscenaGeometrica,
  PROPS_DEMO_SELLOS_GEOMETRICOS,
  SellosGeometricos,
  calcularFramesSellosGeometricos,
} from './SellosGeometricos';
import {
  AzulejoMurciano,
  EscenaAzulejo,
  PROPS_DEMO_AZULEJO_MURCIANO,
  calcularFramesAzulejoMurciano,
} from './AzulejoMurciano';
import {
  EscenaPopUp,
  LibroPopUp,
  PROPS_DEMO_LIBRO_POPUP,
  calcularFramesLibroPopUp,
} from './LibroPopUp';
import {
  EscenaOleo,
  OleoYCineArchivo,
  PROPS_DEMO_OLEO_CINE,
  calcularFramesOleoYCine,
} from './OleoYCineArchivo';
import {
  DioramaEstrategico,
  EscenaEstrategica,
  PROPS_DEMO_DIORAMA_ESTRATEGICO,
  calcularFramesDioramaEstrategico,
} from './DioramaEstrategico';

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
        component={HistoriaIlustrada as unknown as React.ComponentType<Record<string, unknown>>}
        durationInFrames={calcularFramesHistoriaIlustrada(PROPS_DEMO_HISTORIA_ILUSTRADA.escenas, 30)}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={PROPS_DEMO_HISTORIA_ILUSTRADA as unknown as Record<string, unknown>}
        calculateMetadata={({ props }) => ({
          durationInFrames: calcularFramesHistoriaIlustrada(
            Array.isArray(props.escenas) ? (props.escenas as EscenaIlustrada[]) : PROPS_DEMO_HISTORIA_ILUSTRADA.escenas,
            30,
          ),
        })}
      />
      <Composition
        id="ProcesionNocturna"
        component={ProcesionNocturna as unknown as React.ComponentType<Record<string, unknown>>}
        durationInFrames={calcularFramesProcesionNocturna(PROPS_DEMO_PROCESION_NOCTURNA.escenas, 30)}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={PROPS_DEMO_PROCESION_NOCTURNA as unknown as Record<string, unknown>}
        calculateMetadata={({ props }) => ({
          durationInFrames: calcularFramesProcesionNocturna(
            Array.isArray(props.escenas) ? (props.escenas as EscenaNocturna[]) : PROPS_DEMO_PROCESION_NOCTURNA.escenas,
            30,
          ),
        })}
      />
      <Composition
        id="CronicaAtmosferica"
        component={CronicaAtmosferica as unknown as React.ComponentType<Record<string, unknown>>}
        durationInFrames={calcularFramesCronicaAtmosferica(PROPS_DEMO_CRONICA_ATMOSFERICA.escenas, 30)}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={PROPS_DEMO_CRONICA_ATMOSFERICA as unknown as Record<string, unknown>}
        calculateMetadata={({ props }) => ({
          durationInFrames: calcularFramesCronicaAtmosferica(
            Array.isArray(props.escenas) ? (props.escenas as EscenaAtmosferica[]) : PROPS_DEMO_CRONICA_ATMOSFERICA.escenas,
            30,
          ),
        })}
      />
      <Composition
        id="DioramaPapel"
        component={DioramaPapel as unknown as React.ComponentType<Record<string, unknown>>}
        durationInFrames={calcularFramesDioramaPapel(PROPS_DEMO_DIORAMA_PAPEL.escenas, 30)}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={PROPS_DEMO_DIORAMA_PAPEL as unknown as Record<string, unknown>}
        calculateMetadata={({ props }) => ({
          durationInFrames: calcularFramesDioramaPapel(
            Array.isArray(props.escenas) ? (props.escenas as EscenaPapel[]) : PROPS_DEMO_DIORAMA_PAPEL.escenas,
            30,
          ),
        })}
      />
      <Composition
        id="LeyendaAnimada"
        component={LeyendaAnimada as unknown as React.ComponentType<Record<string, unknown>>}
        durationInFrames={calcularFramesLeyendaAnimada(PROPS_DEMO_LEYENDA_ANIMADA.escenas, 30)}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={PROPS_DEMO_LEYENDA_ANIMADA as unknown as Record<string, unknown>}
        calculateMetadata={({ props }) => ({
          durationInFrames: calcularFramesLeyendaAnimada(
            Array.isArray(props.escenas) ? (props.escenas as EscenaLeyenda[]) : PROPS_DEMO_LEYENDA_ANIMADA.escenas,
            30,
          ),
        })}
      />
      <Composition
        id="CuadernoAcuarela"
        component={CuadernoAcuarela as unknown as React.ComponentType<Record<string, unknown>>}
        durationInFrames={calcularFramesCuadernoAcuarela(PROPS_DEMO_CUADERNO_ACUARELA.escenas, 30)}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={PROPS_DEMO_CUADERNO_ACUARELA as unknown as Record<string, unknown>}
        calculateMetadata={({ props }) => ({
          durationInFrames: calcularFramesCuadernoAcuarela(
            Array.isArray(props.escenas) ? (props.escenas as EscenaAcuarela[]) : PROPS_DEMO_CUADERNO_ACUARELA.escenas,
            30,
          ),
        })}
      />
      <Composition
        id="SellosGeometricos"
        component={SellosGeometricos as unknown as React.ComponentType<Record<string, unknown>>}
        durationInFrames={calcularFramesSellosGeometricos(PROPS_DEMO_SELLOS_GEOMETRICOS.escenas, 30)}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={PROPS_DEMO_SELLOS_GEOMETRICOS as unknown as Record<string, unknown>}
        calculateMetadata={({ props }) => ({
          durationInFrames: calcularFramesSellosGeometricos(
            Array.isArray(props.escenas) ? (props.escenas as EscenaGeometrica[]) : PROPS_DEMO_SELLOS_GEOMETRICOS.escenas,
            30,
          ),
        })}
      />
      <Composition
        id="AzulejoMurciano"
        component={AzulejoMurciano as unknown as React.ComponentType<Record<string, unknown>>}
        durationInFrames={calcularFramesAzulejoMurciano(PROPS_DEMO_AZULEJO_MURCIANO.escenas, 30)}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={PROPS_DEMO_AZULEJO_MURCIANO as unknown as Record<string, unknown>}
        calculateMetadata={({ props }) => ({
          durationInFrames: calcularFramesAzulejoMurciano(
            Array.isArray(props.escenas) ? (props.escenas as EscenaAzulejo[]) : PROPS_DEMO_AZULEJO_MURCIANO.escenas,
            30,
          ),
        })}
      />
      <Composition
        id="LibroPopUp"
        component={LibroPopUp as unknown as React.ComponentType<Record<string, unknown>>}
        durationInFrames={calcularFramesLibroPopUp(PROPS_DEMO_LIBRO_POPUP.escenas, 30)}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={PROPS_DEMO_LIBRO_POPUP as unknown as Record<string, unknown>}
        calculateMetadata={({ props }) => ({
          durationInFrames: calcularFramesLibroPopUp(
            Array.isArray(props.escenas) ? (props.escenas as EscenaPopUp[]) : PROPS_DEMO_LIBRO_POPUP.escenas,
            30,
          ),
        })}
      />
      <Composition
        id="OleoYCineArchivo"
        component={OleoYCineArchivo as unknown as React.ComponentType<Record<string, unknown>>}
        durationInFrames={calcularFramesOleoYCine(PROPS_DEMO_OLEO_CINE.escenas, 30)}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={PROPS_DEMO_OLEO_CINE as unknown as Record<string, unknown>}
        calculateMetadata={({ props }) => ({
          durationInFrames: calcularFramesOleoYCine(
            Array.isArray(props.escenas) ? (props.escenas as EscenaOleo[]) : PROPS_DEMO_OLEO_CINE.escenas,
            30,
          ),
        })}
      />
      <Composition
        id="DioramaEstrategico"
        component={DioramaEstrategico as unknown as React.ComponentType<Record<string, unknown>>}
        durationInFrames={calcularFramesDioramaEstrategico(PROPS_DEMO_DIORAMA_ESTRATEGICO.escenas, 30)}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={PROPS_DEMO_DIORAMA_ESTRATEGICO as unknown as Record<string, unknown>}
        calculateMetadata={({ props }) => ({
          durationInFrames: calcularFramesDioramaEstrategico(
            Array.isArray(props.escenas) ? (props.escenas as EscenaEstrategica[]) : PROPS_DEMO_DIORAMA_ESTRATEGICO.escenas,
            30,
          ),
        })}
      />
    </>
  );
};