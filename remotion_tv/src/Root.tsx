import React from 'react';
import { Composition } from 'remotion';
import { DocumentalTV, DocumentalTVProps } from './DocumentalTV';
import { CineHuerta, CineHuertaProps } from './CineHuerta';
import { LabEditorial, LabEditorialProps } from './LabEditorial';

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
      <Composition<DocumentalTVProps>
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
      <Composition<CineHuertaProps>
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
      <Composition<LabEditorialProps>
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
    </>
  );
};