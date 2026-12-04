import type { Meta, StoryObj } from '@storybook/nextjs-vite'

import es from '@/messages/es.json'
import en from '@/messages/en.json'

import { ScientificDataReadingGuide } from './ScientificDataReadingGuide'

const meta: Meta<typeof ScientificDataReadingGuide> = {
  component: ScientificDataReadingGuide,
}
export default meta
type Story = StoryObj<typeof ScientificDataReadingGuide>

export const SolarFlux: Story = {
  args: { visualization: 'time-series', unit: es.scientificData.units.wPerM2 },
}
export const MagnesiumIndex: Story = {
  args: { ...SolarFlux.args, unit: es.scientificData.units.index },
}
export const MagneticField: Story = {
  args: { ...SolarFlux.args, unit: es.scientificData.units.nanotesla },
}
export const ParticleFlux: Story = {
  args: { ...SolarFlux.args, unit: es.scientificData.units.particles },
}
export const ProtonFlux: Story = {
  args: { ...SolarFlux.args, unit: es.scientificData.units.protonUnit },
}
export const IntegralProtonFlux: Story = {
  args: { ...SolarFlux.args, unit: es.scientificData.units.pfu },
}
export const HeavyIonFlux: Story = {
  args: { ...SolarFlux.args, unit: es.scientificData.units.ehisUnit },
}
export const RelativeIntensity: Story = {
  args: { ...SolarFlux.args, unit: es.scientificData.units.relativeIntensity },
}
export const DynamicSpectrum: Story = {
  args: { ...RelativeIntensity.args, visualization: 'dynamic-spectrum' },
}
export const SolarImages: Story = {
  args: { visualization: 'image-sequence', unit: es.scientificData.units.image },
}
export const UnknownUnit: Story = {
  args: { ...SolarFlux.args, unit: 'mW/m²' },
}
export const EnglishParticleFlux: Story = {
  globals: { locale: 'en' },
  args: { ...ParticleFlux.args, unit: en.scientificData.units.particles },
}
