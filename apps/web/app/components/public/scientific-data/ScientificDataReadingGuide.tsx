'use client'

import { useTranslations } from 'next-intl'
import { useId } from 'react'

import type { ScientificDataResult } from '@/app/lib/scientific-data'

export interface ScientificDataReadingGuideProps {
  visualization: ScientificDataResult['visualization']
  unit: string
}

const explainedUnits = [
  'wPerM2',
  'index',
  'nanotesla',
  'particles',
  'relativeIntensity',
  'pfu',
  'protonUnit',
  'ehisUnit',
] as const

/** Unit names follow the localized result catalogue; unknown units are never guessed. */
export function ScientificDataReadingGuide({
  visualization,
  unit,
}: ScientificDataReadingGuideProps) {
  const t = useTranslations('scientificData.charts.guide')
  const tUnits = useTranslations('scientificData.units')
  const titleId = useId()
  const isImage = visualization === 'image-sequence'
  const isSpectrum = visualization === 'dynamic-spectrum'
  const unitKey = explainedUnits.find((key) => tUnits(key) === unit)
  const unitMeaning = unitKey ? t(`units.${unitKey}`) : t('unknownUnit', { unit })

  return (
    <div className="data-chart-guide" role="note" aria-labelledby={titleId}>
      <h3 id={titleId}>{t(isImage ? 'imageTitle' : 'title')}</h3>
      <dl className="data-chart-guide-axes">
        <div>
          <dt>{t(isImage ? 'wavelengthTitle' : 'verticalTitle')}</dt>
          <dd>
            {isImage ? t('wavelengthMeaning') : isSpectrum ? t('frequencyMeaning') : unitMeaning}
          </dd>
        </div>
        <div>
          <dt>{t(isImage ? 'captureTitle' : 'horizontalTitle')}</dt>
          <dd>{t(isImage ? 'captureMeaning' : 'horizontalMeaning')}</dd>
        </div>
        {isSpectrum ? (
          <div>
            <dt>{t('colorTitle')}</dt>
            <dd>{unitMeaning}</dd>
          </div>
        ) : null}
      </dl>
    </div>
  )
}
