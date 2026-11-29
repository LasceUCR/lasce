import { screen } from '@testing-library/react'
import { describe, expect, test } from 'vitest'

import { renderWithIntl } from '@/app/lib/i18n/testing'

import {
  ScientificDataReadingGuide,
  type ScientificDataReadingGuideProps,
} from './ScientificDataReadingGuide'
import {
  DynamicSpectrum,
  EnglishParticleFlux,
  HeavyIonFlux,
  IntegralProtonFlux,
  MagneticField,
  MagnesiumIndex,
  ParticleFlux,
  ProtonFlux,
  RelativeIntensity,
  SolarFlux,
  SolarImages,
  UnknownUnit,
} from './ScientificDataReadingGuide.stories'

describe('ScientificDataReadingGuide', () => {
  test.each([
    ['solar irradiance', SolarFlux, 'W/m² (vatios por metro cuadrado)'],
    ['Mg II', MagnesiumIndex, 'relación sin unidades'],
    ['magnetic field', MagneticField, 'nT (nanoteslas)'],
    [
      'differential particles',
      ParticleFlux,
      'partículas por cm², segundo, estereorradián (sr) y kiloelectronvoltio (keV)',
    ],
    [
      'differential protons',
      ProtonFlux,
      'protones por cm², segundo, estereorradián (sr) y kiloelectronvoltio (keV)',
    ],
    [
      'integral protons',
      IntegralProtonFlux,
      '1 pfu es un protón por cm², segundo y estereorradián (sr)',
    ],
    ['heavy ions', HeavyIonFlux, 'MeV por nucleón'],
    ['simulated intensity', RelativeIntensity, 'sin unidad física definida'],
  ] as const)('explains %s and UTC in a compact note', (_name, story, meaning) => {
    renderWithIntl(
      <ScientificDataReadingGuide {...(story.args as ScientificDataReadingGuideProps)} />,
    )
    const guide = screen.getByRole('note', { name: 'Cómo leer esta gráfica' })
    expect(guide).toHaveTextContent(meaning)
    expect(guide).toHaveTextContent('tiempo de izquierda a derecha, en UTC')
    expect(guide.textContent!.length).toBeLessThan(280)
  })

  test('explains the frequency axis and simulated colour of a dynamic spectrum', () => {
    renderWithIntl(
      <ScientificDataReadingGuide {...(DynamicSpectrum.args as ScientificDataReadingGuideProps)} />,
    )
    const guide = screen.getByRole('note', { name: 'Cómo leer esta gráfica' })
    expect(guide).toHaveTextContent('MHz (megahercios)')
    expect(guide).toHaveTextContent('Color:')
    expect(guide).toHaveTextContent('intensidad relativa simulada')
  })

  test('explains wavelength and capture time for images without inventing chart axes', () => {
    renderWithIntl(
      <ScientificDataReadingGuide {...(SolarImages.args as ScientificDataReadingGuideProps)} />,
    )
    const guide = screen.getByRole('note', { name: 'Cómo leer estas imágenes' })
    expect(guide).toHaveTextContent('10 Å equivalen a 1 nanómetro')
    expect(guide).toHaveTextContent('momento de captura de cada imagen, en UTC')
    expect(guide).not.toHaveTextContent('Eje')
  })

  test('uses the English unit catalogue and guide together', () => {
    renderWithIntl(
      <ScientificDataReadingGuide
        {...(EnglishParticleFlux.args as ScientificDataReadingGuideProps)}
      />,
      { locale: 'en' },
    )
    const guide = screen.getByRole('note', { name: 'How to read this chart' })
    expect(guide).toHaveTextContent(
      'particles per cm², second, steradian (sr) and kiloelectronvolt (keV)',
    )
    expect(guide).toHaveTextContent('UTC (Coordinated Universal Time)')
  })

  test('preserves an unfamiliar unit without assigning it a known physical meaning', () => {
    renderWithIntl(
      <ScientificDataReadingGuide {...(UnknownUnit.args as ScientificDataReadingGuideProps)} />,
    )
    const guide = screen.getByRole('note', { name: 'Cómo leer esta gráfica' })
    expect(guide).toHaveTextContent('unidad indicada por la fuente: mW/m²')
    expect(guide).not.toHaveTextContent('vatios por metro cuadrado')
  })
})
