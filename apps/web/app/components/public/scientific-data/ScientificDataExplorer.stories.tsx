import type { Meta, StoryObj } from '@storybook/nextjs-vite'

import {
  findScientificProduct,
  scientificSources,
  type DynamicSpectrumDataResult,
  type ImageSequenceDataResult,
  type ScientificDataQuery,
  type TimeSeriesDataResult,
} from '@/app/lib/scientific-data'

import { ScientificDataExplorer } from './ScientificDataExplorer'

const initialQuery: ScientificDataQuery = {
  source: 'GOES',
  product: 'SFXR',
  parameter: '0.1-0.8nm',
  date: '2026-09-10',
  startTime: '08:00',
  endTime: '09:00',
}

const resultFixture: TimeSeriesDataResult = {
  query: initialQuery,
  instrument: { code: 'EXIS', name: scientificSources[0]!.instruments[0]!.name },
  product: { code: 'SFXR', name: 'Flujo solar: rayos X' },
  parameter: { code: '0.1-0.8nm', label: 'Banda larga (0,1–0,8 nm)', unit: 'W/m²' },
  origin: {
    kind: 'observed',
    dataset: 'goesArchive',
    resolution: 'sampled',
    satellite: 18,
  },
  visualization: 'time-series',
  points: [
    { timestamp: '2026-09-10T08:00:00Z', value: 0.0000064 },
    { timestamp: '2026-09-10T08:15:00Z', value: 0.0000078 },
    { timestamp: '2026-09-10T08:30:00Z', value: 0.0000069 },
    { timestamp: '2026-09-10T08:45:00Z', value: 0.0000057 },
  ],
}

const rosacQuery: ScientificDataQuery = {
  source: 'ROSAC',
  product: 'ROSAC-I2',
  parameter: 'simulated-spectrum',
  date: '2026-09-10',
  startTime: '08:00',
  endTime: '08:10',
}

const rosacSpectrumFixture: DynamicSpectrumDataResult = {
  query: rosacQuery,
  instrument: { code: 'ROSAC-I2', name: 'Instrumento 2 (por definir)' },
  product: { code: 'ROSAC-I2', name: 'Espectro dinámico de prueba' },
  parameter: {
    code: 'simulated-spectrum',
    label: 'Intensidad espectral simulada',
    unit: 'intensidad relativa',
  },
  origin: {
    kind: 'simulated',
    dataset: 'rosac',
    resolution: 'sampled',
  },
  visualization: 'dynamic-spectrum',
  frequencyUnit: 'MHz',
  timestamps: ['2026-09-10T08:00:00Z', '2026-09-10T08:10:00Z'],
  frequencies: [100, 200],
  cells: [
    { timestamp: '2026-09-10T08:00:00Z', frequency: 100, value: 18 },
    { timestamp: '2026-09-10T08:00:00Z', frequency: 200, value: 36 },
    { timestamp: '2026-09-10T08:10:00Z', frequency: 100, value: 28 },
    { timestamp: '2026-09-10T08:10:00Z', frequency: 200, value: 62 },
  ],
}

const suviQuery: ScientificDataQuery = {
  source: 'GOES',
  product: 'Fe171',
  parameter: 'image',
  date: '2026-09-10',
  startTime: '08:00',
  endTime: '09:00',
}

const suviFixture: ImageSequenceDataResult = {
  query: suviQuery,
  instrument: { code: 'SUVI', name: 'Generador de imágenes solares ultravioleta' },
  product: { code: 'Fe171', name: 'Imágenes solares: 171 Å (Fe171)' },
  parameter: { code: 'image', label: 'Imagen calibrada', unit: 'imagen' },
  // A local image: this story does not query the SUVI archive.
  origin: { kind: 'observed', dataset: 'suvi', resolution: 'sampled', satellite: 19 },
  visualization: 'image-sequence',
  images: [
    {
      timestamp: '2026-09-10T08:30:00Z',
      imageUrl: '/images/decorative/Solar-Flare.png',
    },
  ],
}

const meta: Meta<typeof ScientificDataExplorer> = {
  component: ScientificDataExplorer,
  parameters: { layout: 'fullscreen' },
}

export default meta

type Story = StoryObj<typeof ScientificDataExplorer>

export const Default: Story = {
  args: {
    sources: scientificSources,
    initialQuery,
    goesAvailability: { today: '2026-09-11' },
  },
}

export const WithObservedResults: Story = {
  args: { ...Default.args, initialResult: resultFixture },
}

/** Fixed demonstration values; these stories never load observations from a data source. */
function unitDemo(
  product: ScientificDataQuery['product'],
  parameterCode: string,
  values: number[],
): Story {
  const source = product === 'ROSAC-I1' ? 'ROSAC' : 'GOES'
  const selection = findScientificProduct(source, product)!
  const parameter = selection.product.parameters.find(({ code }) => code === parameterCode)!
  const query = { ...initialQuery, source, product, parameter: parameterCode } as const
  const result: TimeSeriesDataResult = {
    ...resultFixture,
    query,
    instrument: selection.instrument,
    product: selection.product,
    parameter,
    origin:
      source === 'ROSAC'
        ? { kind: 'simulated', dataset: 'rosac', resolution: 'full' }
        : resultFixture.origin,
    points: values.map((value, index) => ({
      timestamp: resultFixture.points[index]!.timestamp,
      value,
    })),
  }
  return { args: { ...Default.args, initialQuery: query, initialResult: result } }
}

export const WithMagneticField = unitDemo('GEOF', 'EPN-x', [-15, -8, 6, 12])
export const WithMagnesiumIndex = unitDemo('SFEU', 'mgii_index', [0.16, 0.162, 0.161, 0.164])
export const WithHeavyIonFlux = unitDemo('EHIS', 'H:E1', [0.02, 0.04, 0.03, 0.025])
export const WithParticleFlux = unitDemo('MPSH', 'electron:T1:E1', [120, 180, 145, 160])
export const WithProtonFlux = unitDemo('SGPS', 'minus:P1', [0.4, 0.7, 0.6, 0.5])
export const WithIntegralProtonFlux = unitDemo('SGPS', 'plus:P11', [0.02, 0.05, 0.03, 0.04])
export const WithRelativeIntensity = unitDemo('ROSAC-I1', 'simulated-intensity', [18, 36, 28, 42])

export const WithoutResults: Story = {
  args: { ...Default.args, initialResult: { ...resultFixture, points: [] } },
}

export const WithRosacDynamicSpectrum: Story = {
  args: { ...Default.args, initialQuery: rosacQuery, initialResult: rosacSpectrumFixture },
}

export const WithSuviImages: Story = {
  args: { ...Default.args, initialQuery: suviQuery, initialResult: suviFixture },
}

export const WithUnavailableSuviBand: Story = {
  args: { ...WithSuviImages.args, initialResult: { ...suviFixture, images: [] } },
}

const pendingDownload = () => new Promise<never>(() => {})

/** A signed-in visitor without `download_goes_resources`: GOES image yes, GOES data no. */
export const WithDownloadsForVisitor: Story = {
  args: {
    ...WithObservedResults.args,
    signedIn: true,
    downloadGrants: ['download_resources'],
    requestDownload: pendingDownload,
    navigate: () => undefined,
  },
}

/** A user holding both download grants. */
export const WithDownloadsForGoesDataHolder: Story = {
  args: {
    ...WithDownloadsForVisitor.args,
    downloadGrants: ['download_resources', 'download_goes_resources'],
  },
}

/** Anonymous: buttons lead to sign-in. */
export const WithDownloadsSignedOut: Story = {
  args: { ...WithDownloadsForVisitor.args, signedIn: false, downloadGrants: [] },
}

/** ROSAC data is open to every account. */
export const WithRosacDownloads: Story = {
  args: {
    ...WithRosacDynamicSpectrum.args,
    ...WithDownloadsForVisitor.args,
    initialQuery: rosacQuery,
    initialResult: rosacSpectrumFixture,
  },
}

/** SUVI offers no download at all, whatever the grants. */
export const WithSuviAndAllGrants: Story = {
  args: {
    ...WithSuviImages.args,
    signedIn: true,
    downloadGrants: ['download_resources', 'download_goes_resources'],
    requestDownload: pendingDownload,
  },
}
