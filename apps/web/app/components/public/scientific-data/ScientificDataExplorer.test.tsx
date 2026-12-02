import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, test, vi } from 'vitest'

import { renderWithIntl } from '@/app/lib/i18n/testing'
import { findScientificProduct, getScientificSources } from '@/app/lib/scientific-data'
import { scientificDataHref } from '@/app/lib/scientific-data-navigation'
import en from '@/messages/en.json' with { type: 'json' }

import { ScientificDataExplorer, type ScientificDataExplorerProps } from './ScientificDataExplorer'
import {
  Default,
  WithDownloadsForGoesDataHolder,
  WithDownloadsForVisitor,
  WithDownloadsSignedOut,
  WithObservedResults,
  WithRosacDownloads,
  WithRosacDynamicSpectrum,
  WithoutResults,
  WithSuviAndAllGrants,
  WithSuviImages,
} from './ScientificDataExplorer.stories'

const defaultArgs = Default.args as ScientificDataExplorerProps
const withResultsArgs = WithObservedResults.args as ScientificDataExplorerProps
const withoutResultsArgs = WithoutResults.args as ScientificDataExplorerProps
const spectrumArgs = WithRosacDynamicSpectrum.args as ScientificDataExplorerProps
const resultFixture = withResultsArgs.initialResult!
const suviArgs = WithSuviImages.args as ScientificDataExplorerProps
const visitorDownloadArgs = WithDownloadsForVisitor.args as ScientificDataExplorerProps
const goesHolderDownloadArgs = WithDownloadsForGoesDataHolder.args as ScientificDataExplorerProps
const signedOutDownloadArgs = WithDownloadsSignedOut.args as ScientificDataExplorerProps
const rosacDownloadArgs = WithRosacDownloads.args as ScientificDataExplorerProps
const suviDownloadArgs = WithSuviAndAllGrants.args as ScientificDataExplorerProps

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('ScientificDataExplorer', () => {
  test.each([
    ['GOES', 'GEOF', 'EPN-x', /nanoteslas/],
    ['GOES', 'EHIS', 'H:E1', /MeV/],
    ['GOES', 'MPSH', 'electron:T1:E1', /keV/],
    ['GOES', 'SGPS', 'minus:P1', /keV/],
    ['GOES', 'SGPS', 'plus:P11', /pfu/],
    ['ROSAC', 'ROSAC-I1', 'simulated-intensity', /simulad/],
  ] as const)('explains the unit for %s %s %s', (source, product, parameterCode, meaning) => {
    const selection = findScientificProduct(source, product)!
    const parameter = selection.product.parameters.find(({ code }) => code === parameterCode)!
    renderWithIntl(
      <ScientificDataExplorer
        {...withResultsArgs}
        initialResult={{
          ...resultFixture,
          query: { ...resultFixture.query, source, product, parameter: parameterCode },
          instrument: selection.instrument,
          product: selection.product,
          parameter,
        }}
      />,
    )
    expect(screen.getByRole('note', { name: 'Cómo leer esta gráfica' })).toHaveTextContent(meaning)
  })

  test.each([
    [spectrumArgs, 'Cómo leer esta gráfica', /MHz/],
    [suviArgs, 'Cómo leer estas imágenes', /ángstroms/],
  ] as const)('includes a guide for image and spectrum results', (args, title, meaning) => {
    renderWithIntl(<ScientificDataExplorer {...args} />)
    expect(screen.getByRole('note', { name: title })).toHaveTextContent(meaning)
  })

  test('omits the reading guide when a query has no observations', () => {
    renderWithIntl(<ScientificDataExplorer {...withoutResultsArgs} />)
    expect(screen.queryByRole('note', { name: 'Cómo leer esta gráfica' })).not.toBeInTheDocument()
  })

  test.each([
    ['es', 'SFXR', '0.05-0.4nm', 'Flujo (W/m²)'],
    ['en', 'SFXR', '0.1-0.8nm', 'Flux (W/m²)'],
    ['es', 'SFEU', '1216', 'Flujo (W/m²)'],
    ['en', 'SFEU', '304', 'Flux (W/m²)'],
    ['es', 'SFEU', 'mgii_index', null],
    ['en', 'SFEU', 'mgii_index', null],
  ] as const)(
    'labels %s %s %s with its quantity and unit',
    (locale, productCode, parameterCode, axisLabel) => {
      const sources = locale === 'en' ? getScientificSources(en) : defaultArgs.sources
      const selection = findScientificProduct('GOES', productCode, sources)!
      const parameter = selection.product.parameters.find(({ code }) => code === parameterCode)!
      renderWithIntl(
        <ScientificDataExplorer
          {...withResultsArgs}
          sources={sources}
          initialResult={{
            ...resultFixture,
            query: { ...resultFixture.query, product: productCode, parameter: parameterCode },
            product: { code: productCode, name: selection.product.name },
            parameter,
          }}
        />,
        { locale },
      )

      const guideName = locale === 'es' ? 'Cómo leer esta gráfica' : 'How to read this chart'
      if (axisLabel) {
        expect(screen.getByText(axisLabel)).toBeInTheDocument()
        expect(screen.getByRole('note', { name: guideName })).toBeInTheDocument()
      } else {
        expect(screen.queryByText(/^(Flujo|Flux) \(/)).not.toBeInTheDocument()
        expect(screen.getByRole('note', { name: guideName })).toHaveTextContent(/Mg II/)
      }
    },
  )

  test('accepts historical dates and lets visitors stop waiting for a pending query', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 202,
      json: async () => ({ state: 'pending', jobId: 'goes-test', progress: 25 }),
    })
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    renderWithIntl(
      <ScientificDataExplorer
        {...defaultArgs}
        initialQuery={{ ...defaultArgs.initialQuery, date: '2025-01-05' }}
      />,
    )
    await user.click(screen.getByRole('button', { name: 'Consultar datos' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Cargando datos')
    expect(screen.getByRole('progressbar', { name: 'Cargando datos' })).toHaveAttribute(
      'value',
      '25',
    )
    expect(fetchMock.mock.calls[0]![0]).toContain('date=2025-01-05')
    await user.click(screen.getByRole('button', { name: 'Cancelar consulta' }))
    expect(screen.getByRole('button', { name: 'Consultar datos' })).toBeEnabled()
    expect(fetchMock.mock.calls[0]![1].signal.aborted).toBe(true)
  })
  test('offers observed GOES products and identifies products not yet integrated', async () => {
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

    expect(screen.getByRole('combobox', { name: 'Fuente de datos' })).toHaveValue('GOES')
    const product = screen.getByRole('combobox', { name: 'Instrumento y producto' })
    await user.click(product)
    const options = screen.getByRole('tree', { name: 'Instrumento y producto' })
    expect(within(options).getAllByRole('treeitem')).toHaveLength(4)
    await user.click(within(options).getByRole('treeitem', { name: /^EXIS/ }))
    expect(product).toHaveValue('SFXR')
    expect(within(options).getByRole('treeitem', { name: /EUV/ })).toBeInTheDocument()
    expect(product).toHaveTextContent('EXIS')
    expect(product).toHaveTextContent('Sensores de irradiancia ultravioleta extrema y rayos X')
    expect(
      screen.queryByRole('combobox', { name: 'Instrumento científico' }),
    ).not.toBeInTheDocument()
    await user.click(screen.getByRole('treeitem', { name: /^SEISS/ }))
    expect(product).toHaveValue('SFXR')
    expect(within(options).queryByRole('treeitem', { name: /EUV/ })).not.toBeInTheDocument()
    expect(
      within(options).getByRole('treeitem', { name: /Iones pesados energéticos/ }),
    ).not.toHaveAttribute('aria-disabled', 'true')
    expect(within(options).getByRole('treeitem', { name: /baja energía/ })).toHaveAttribute(
      'aria-disabled',
      'true',
    )
    await user.click(within(options).getByRole('treeitem', { name: /media y alta/ }))
    expect(product).toHaveValue('MPSH')
    expect(screen.getByRole('combobox', { name: 'Canal o parámetro' })).toHaveValue(
      'electron:T1:E1',
    )
    expect(screen.getByLabelText('Fecha')).not.toHaveAttribute('min')
    expect(screen.getByText('Datos medidos por satélite')).toBeInTheDocument()
    expect(
      screen.getByText('Mediciones reales registradas por instrumentos a bordo de satélites.'),
    ).toBeInTheDocument()
  })

  test('says what each SUVI band shows, in the menu and under the selected product', async () => {
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

    await user.click(screen.getByRole('combobox', { name: 'Instrumento y producto' }))
    await user.click(screen.getByRole('treeitem', { name: /^SUVI/ }))
    for (const [band, description] of [
      ['94 Å', 'Fulguraciones y plasma muy caliente'],
      ['131 Å', 'Fulguraciones (el plasma más caliente)'],
      ['171 Å', 'Corona tranquila y bucles'],
      ['195 Å', 'Corona y agujeros coronales'],
      ['284 Å', 'Regiones activas'],
      ['304 Å', 'Cromosfera y protuberancias'],
    ] as const) {
      const option = screen.getByRole('treeitem', { name: new RegExp(`: ${band} \\(`) })
      expect(option).toHaveAccessibleDescription(description)
      expect(option).toHaveTextContent(description)
    }

    await user.click(screen.getByRole('treeitem', { name: /304 Å/ }))
    expect(
      screen.getByRole('combobox', { name: 'Instrumento y producto' }),
    ).toHaveAccessibleDescription(/Cromosfera y protuberancias/)
  })

  test('describes the SUVI bands in English', async () => {
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} sources={getScientificSources(en)} />, {
      locale: 'en',
    })

    await user.click(screen.getByRole('combobox', { name: 'Instrument and product' }))
    await user.click(screen.getByRole('treeitem', { name: /^SUVI/ }))
    expect(screen.getByRole('treeitem', { name: /171 Å/ })).toHaveAccessibleDescription(
      'Quiet corona and loops',
    )
    expect(screen.getByText('Satellite-measured data')).toBeInTheDocument()
  })

  test('switches to provisional ROSAC instruments without presenting them as observations', async () => {
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

    await user.click(screen.getByRole('combobox', { name: 'Fuente de datos' }))
    await user.click(screen.getByRole('option', { name: /ROSAC/ }))

    expect(screen.getByText('Simulación')).toBeInTheDocument()
    expect(
      screen.getByText(
        'Valores de demostración generados por computadora; no son mediciones reales.',
      ),
    ).toBeInTheDocument()
    expect(screen.queryByText('Datos medidos por satélite')).not.toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Instrumento y producto' })).toHaveValue('ROSAC-I1')
    expect(screen.getByRole('combobox', { name: 'Instrumento y producto' })).toHaveTextContent(
      'ROSAC-I1',
    )
    expect(
      screen.queryByText(/instrumentos y datos reales aún no están definidos/i),
    ).not.toBeInTheDocument()
  })

  test('queries and visualizes the exact selected GOES criteria', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => resultFixture,
    })
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

    await user.click(screen.getByRole('button', { name: 'Consultar datos' }))

    const results = await screen.findByRole('region', { name: 'Flujo solar: rayos X (SFXR)' })
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/scientific-data?source=GOES&product=SFXR&parameter=0.1-0.8nm&date=2026-09-10&startTime=08%3A00&endTime=09%3A00',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    )
    expect(within(results).getByRole('img', { name: /Gráfica de Flujo solar/ })).toBeInTheDocument()
    expect(within(results).getByText('Flujo (W/m²)')).toBeInTheDocument()
    expect(within(results).getByText(/^Intervalo:/)).toHaveTextContent(
      'Intervalo: 10 sept 2026, 08:00:00 – 10 sept 2026, 08:45:00 UTC',
    )
    expect(within(results).getByText('08:00–09:00 UTC')).toBeInTheDocument()
    expect(within(results).getByText(/Observaciones históricas/)).toBeInTheDocument()
    expect(within(results).queryByRole('link')).not.toBeInTheDocument()
  })

  test('runs a restored query on load so its graph is ready to download', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => resultFixture })
    vi.stubGlobal('fetch', fetchMock)
    renderWithIntl(
      <ScientificDataExplorer {...signedOutDownloadArgs} initialResult={undefined} consultOnLoad />,
    )

    const results = await screen.findByRole('region', { name: 'Flujo solar: rayos X (SFXR)' })
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(within(results).getByRole('img', { name: /Gráfica de Flujo solar/ })).toBeInTheDocument()
    expect(
      within(results).getByRole('button', { name: 'Inicie sesión para descargar la gráfica' }),
    ).toBeInTheDocument()
  })

  test('waits for the visitor to consult when nothing was restored', () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

    expect(fetchMock).not.toHaveBeenCalled()
  })

  test('renders a ROSAC dynamic spectrum with an accessible values table', () => {
    renderWithIntl(<ScientificDataExplorer {...spectrumArgs} />)

    const results = screen.getByRole('region', { name: 'Espectro dinámico de prueba (ROSAC-I2)' })
    expect(
      within(results).getByRole('img', { name: 'Espectro dinámico simulado de ROSAC' }),
    ).toBeInTheDocument()
    expect(within(results).getByText('Ver valores del espectro (4)')).toBeInTheDocument()
    expect(within(results).getByText(/Datos simulados para preparar/)).toBeInTheDocument()
  })

  test('rejects equal start and end times beside the time fields, before making a request', async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

    const endTime = screen.getByLabelText('Hora de fin (UTC)')
    await user.clear(endTime)
    await user.type(endTime, '08:00')
    await user.click(screen.getByRole('button', { name: 'Consultar datos' }))

    // The notes sit below the fields and the button, in the form, and are linked by aria-describedby.
    const timeFields = screen.getByLabelText('Hora de inicio (UTC)').closest('form')!
    const alert = within(timeFields).getByRole('alert')
    expect(alert).toHaveTextContent('La hora de inicio y la de fin no pueden ser iguales.')
    for (const input of [
      screen.getByLabelText('Hora de inicio (UTC)'),
      screen.getByLabelText('Hora de fin (UTC)'),
    ]) {
      expect(input).toHaveAttribute('aria-invalid', 'true')
      expect(input.getAttribute('aria-describedby')).toContain(alert.id)
    }
    expect(fetchMock).not.toHaveBeenCalled()

    await user.clear(endTime)
    await user.type(endTime, '09:00')
    expect(within(timeFields).queryByRole('alert')).not.toBeInTheDocument()
  })

  test('accepts a range across midnight and says it ends on the next day', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => resultFixture })
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

    const startTime = screen.getByLabelText('Hora de inicio (UTC)')
    const endTime = screen.getByLabelText('Hora de fin (UTC)')
    await user.clear(startTime)
    await user.type(startTime, '23:00')
    await user.clear(endTime)
    await user.type(endTime, '01:00')

    expect(screen.getByText(/el rango termina al día siguiente/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Consultar datos' }))

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining('startTime=23%3A00&endTime=01%3A00'),
      expect.anything(),
    )
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  test('states the UTC difference next to the time fields', () => {
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

    // The notes sit below the fields and the button, in the form, and are linked by aria-describedby.
    const timeFields = screen.getByLabelText('Hora de inicio (UTC)').closest('form')!
    expect(within(timeFields).getByText(/Costa Rica está 6 horas atrás \(UTC−6\)/)).toBeVisible()
    expect(
      screen.getByLabelText('Hora de inicio (UTC)').getAttribute('aria-describedby'),
    ).toContain('scientific-time-hint')
  })

  test('shows the Costa Rica equivalent of the interval in the results', () => {
    renderWithIntl(<ScientificDataExplorer {...withResultsArgs} />)

    const results = screen.getByRole('region', { name: 'Flujo solar: rayos X (SFXR)' })
    expect(within(results).getByText('08:00–09:00 UTC')).toBeInTheDocument()
    expect(within(results).getByText('Hora de Costa Rica (UTC−6)')).toBeInTheDocument()
    expect(within(results).getByText('02:00–03:00')).toBeInTheDocument()
  })

  test('names the satellite in the results header and keeps the metadata to six entries', () => {
    renderWithIntl(<ScientificDataExplorer {...withResultsArgs} />)

    const results = screen.getByRole('region', { name: 'Flujo solar: rayos X (SFXR)' })
    expect(within(results).getByText('Satélite GOES-18')).toBeInTheDocument()
    const metadataLabels = [
      'Instrumento',
      'Canal',
      'Fecha',
      'Intervalo',
      'Hora de Costa Rica (UTC−6)',
      'Fuente',
    ]
    const terms = within(results)
      .getAllByRole('term')
      .map((term) => term.textContent)
      .filter((label): label is string => label !== null && metadataLabels.includes(label))
    expect(terms).toHaveLength(6)
    expect(within(results).queryByText('Satélite')).not.toBeInTheDocument()
  })

  test('names the day of a local time that falls outside the UTC day', () => {
    renderWithIntl(
      <ScientificDataExplorer
        {...withResultsArgs}
        initialResult={{
          ...resultFixture,
          query: { ...resultFixture.query, startTime: '03:00', endTime: '04:00' },
        }}
      />,
    )

    expect(screen.getByText('21:00 (día anterior)–22:00 (día anterior)')).toBeInTheDocument()
  })

  test('shows a range across midnight in the results with its local equivalent', () => {
    renderWithIntl(
      <ScientificDataExplorer
        {...withResultsArgs}
        initialResult={{
          ...resultFixture,
          query: { ...resultFixture.query, startTime: '23:00', endTime: '01:00' },
        }}
      />,
    )

    expect(screen.getByText(/23:00–01:00 UTC/)).toHaveTextContent('(termina al día siguiente)')
    expect(screen.getByText('17:00–19:00')).toBeInTheDocument()
  })

  test('does not let the calendar reach days that have no data yet', async () => {
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

    // EXIS publishes with a delay, so its latest day is the day before today (2026-09-11).
    expect(screen.getByLabelText('Fecha')).toHaveAttribute('max', '2026-09-10')
    expect(screen.getByText('Último día con datos: 10 de septiembre de 2026.')).toBeInTheDocument()

    await user.click(screen.getByRole('combobox', { name: 'Instrumento y producto' }))
    await user.click(screen.getByRole('treeitem', { name: /^SUVI/ }))
    await user.click(screen.getByRole('treeitem', { name: /171 Å/ }))
    expect(screen.getByLabelText('Fecha')).toHaveAttribute('max', '2026-09-11')

    await user.click(screen.getByRole('combobox', { name: 'Fuente de datos' }))
    await user.click(screen.getByRole('option', { name: /ROSAC/ }))
    expect(screen.getByLabelText('Fecha')).not.toHaveAttribute('max')
  })

  test('moves a date that is too recent back to the latest day when the instrument changes', async () => {
    const user = userEvent.setup()
    renderWithIntl(
      <ScientificDataExplorer
        {...defaultArgs}
        initialQuery={{
          ...defaultArgs.initialQuery,
          source: 'ROSAC',
          product: 'ROSAC-I1',
          parameter: 'simulated-intensity',
          date: '2026-09-11',
        }}
      />,
    )

    await user.click(screen.getByRole('combobox', { name: 'Fuente de datos' }))
    await user.click(screen.getByRole('option', { name: 'GOES' }))

    expect(screen.getByLabelText('Fecha')).toHaveValue('2026-09-10')
  })

  test('refuses a date that has no published data yet, without making a request', async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

    fireEvent.change(screen.getByLabelText('Fecha'), { target: { value: '2026-09-11' } })
    await user.click(screen.getByRole('button', { name: 'Consultar datos' }))

    expect(screen.getByRole('alert')).toHaveTextContent(
      'Esa fecha todavía no tiene datos publicados. Seleccione el 10 de septiembre de 2026 o una fecha anterior.',
    )
    expect(fetchMock).not.toHaveBeenCalled()
  })

  describe('after a query', () => {
    function stubScrolling(reducedMotion: boolean) {
      const scrollIntoView = vi.fn()
      Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', {
        configurable: true,
        value: scrollIntoView,
      })
      vi.stubGlobal(
        'matchMedia',
        vi.fn().mockImplementation((media: string) => ({
          matches: reducedMotion && media.includes('reduce'),
          media,
        })),
      )
      return scrollIntoView
    }

    afterEach(() => {
      Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView')
    })

    test('scrolls the results into view and moves focus to their heading', async () => {
      const scrollIntoView = stubScrolling(false)
      vi.stubGlobal(
        'fetch',
        vi.fn().mockResolvedValue({ ok: true, json: async () => resultFixture }),
      )
      const user = userEvent.setup()
      renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

      await user.click(screen.getByRole('button', { name: 'Consultar datos' }))

      const heading = await screen.findByRole('heading', { name: 'Flujo solar: rayos X (SFXR)' })
      await waitFor(() => expect(heading).toHaveFocus())
      expect(scrollIntoView).toHaveBeenCalledWith({ behavior: 'smooth', block: 'start' })
    })

    test('scrolls without animation when the visitor prefers reduced motion', async () => {
      const scrollIntoView = stubScrolling(true)
      vi.stubGlobal(
        'fetch',
        vi.fn().mockResolvedValue({ ok: true, json: async () => resultFixture }),
      )
      const user = userEvent.setup()
      renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

      await user.click(screen.getByRole('button', { name: 'Consultar datos' }))

      await waitFor(() =>
        expect(scrollIntoView).toHaveBeenCalledWith({ behavior: 'auto', block: 'start' }),
      )
    })
  })

  test('keeps the form available when CITIC has no matching data', () => {
    renderWithIntl(<ScientificDataExplorer {...withoutResultsArgs} />)

    expect(screen.getByRole('status')).toHaveTextContent('No hay datos disponibles')
    expect(screen.getByRole('button', { name: 'Consultar datos' })).toBeEnabled()
    expect(screen.getByRole('combobox', { name: 'Instrumento y producto' })).toBeEnabled()
    expect(screen.queryByRole('img', { name: /Gráfica/ })).not.toBeInTheDocument()
  })

  test('shows a GOES-specific error when the observed source fails', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')))
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

    await user.click(screen.getByRole('button', { name: 'Consultar datos' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'No fue posible consultar la fuente GOES en este momento.',
    )
  })

  test('renders supplied observations without requesting data', () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    renderWithIntl(<ScientificDataExplorer {...withResultsArgs} />)

    expect(screen.getByRole('region', { name: 'Flujo solar: rayos X (SFXR)' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /descargar/i })).not.toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  test('keeps both banners hidden before consultation', () => {
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
    expect(screen.queryByRole('note')).not.toBeInTheDocument()
  })

  test('shows only the selected instrument permissions after consultation', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => resultFixture }))
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)
    await user.click(screen.getByRole('button', { name: 'Consultar datos' }))
    const banner = screen.getByRole('complementary', { name: 'Permisos de consulta y descarga' })
    expect(
      screen.getByText(/Puede consultar los datos de GOES \(EXIS\) sin una cuenta/),
    ).toBeInTheDocument()
    expect(banner).toHaveTextContent(
      'Para GOES (EXIS), solo está disponible la descarga de la gráfica en PNG',
    )
    expect(banner).toHaveTextContent('Para descargar, necesita una cuenta e iniciar sesión')
    expect(banner).toHaveTextContent('Cada enlace de descarga vence en 30 minutos')
    expect(banner).not.toHaveTextContent(/ROSAC|SUVI/)

    await user.click(screen.getByRole('combobox', { name: 'Fuente de datos' }))
    await user.click(screen.getByRole('option', { name: /ROSAC/ }))
    expect(banner).toHaveTextContent(
      'Todos los datos de ROSAC (ROSAC-I1) están disponibles para descargar en CSV',
    )
    expect(banner).not.toHaveTextContent('GOES')
    expect(screen.getByRole('note')).toHaveTextContent('todos los resultados son simulados')
    expect(screen.getByRole('note')).not.toHaveTextContent('GOES')

    await user.click(screen.getByRole('combobox', { name: 'Fuente de datos' }))
    await user.click(screen.getByRole('option', { name: 'GOES' }))
    expect(banner).toHaveTextContent('Para GOES (EXIS)')
    expect(banner).not.toHaveTextContent('ROSAC')

    await user.click(screen.getByRole('combobox', { name: 'Instrumento y producto' }))
    await user.click(screen.getByRole('treeitem', { name: /^SUVI/ }))
    await user.click(screen.getByRole('treeitem', { name: /171 Å/ }))
    expect(banner).toHaveTextContent('Las descargas de GOES (SUVI) no están disponibles')
    expect(banner).not.toHaveTextContent(/EXIS|PNG|iniciar sesión|30 minutos/)
    expect(screen.getByRole('note')).toHaveTextContent('GOES (SUVI)')
  })

  test('keeps banners above loading and inputs while waiting, then shows results below inputs', async () => {
    let resolveResponse!: (value: unknown) => void
    vi.stubGlobal(
      'fetch',
      vi.fn().mockReturnValue(
        new Promise((resolve) => {
          resolveResponse = resolve
        }),
      ),
    )
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)
    await user.click(screen.getByRole('button', { name: 'Consultar datos' }))
    const banner = screen.getByRole('complementary')
    const progress = screen.getByRole('progressbar', { name: 'Cargando datos' })
    const source = screen.getByRole('combobox', { name: 'Fuente de datos' })
    // Document order is also the reading and keyboard order of these sections.
    expect(
      screen.getByRole('note').compareDocumentPosition(banner) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
    expect(banner.compareDocumentPosition(progress) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(progress.compareDocumentPosition(source) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(progress).not.toHaveAttribute('value')
    expect(screen.getByRole('button', { name: 'Consultando…' })).toBeDisabled()

    await act(async () => resolveResponse({ ok: true, json: async () => resultFixture }))
    const results = await screen.findByRole('region', { name: 'Flujo solar: rayos X (SFXR)' })
    expect(source.compareDocumentPosition(results) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  })

  test('clears loading when switching source and ignores the previous response', async () => {
    let resolveResponse!: (value: unknown) => void
    const fetchMock = vi.fn().mockReturnValue(
      new Promise((resolve) => {
        resolveResponse = resolve
      }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)
    await user.click(screen.getByRole('button', { name: 'Consultar datos' }))
    await user.click(screen.getByRole('combobox', { name: 'Fuente de datos' }))
    await user.click(screen.getByRole('option', { name: /ROSAC/ }))
    expect(fetchMock.mock.calls[0]![1].signal.aborted).toBe(true)
    await act(async () => resolveResponse({ ok: true, json: async () => resultFixture }))
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    expect(
      screen.queryByRole('region', { name: 'Flujo solar: rayos X (SFXR)' }),
    ).not.toBeInTheDocument()
    expect(screen.getByRole('complementary')).toHaveTextContent('Todos los datos de ROSAC')
  })

  test('explains unavailable downloads for an account without download permissions', () => {
    renderWithIntl(<ScientificDataExplorer {...visitorDownloadArgs} downloadGrants={[]} />)
    expect(screen.getByRole('complementary')).toHaveTextContent(
      'Su cuenta no tiene permiso para descargar recursos de GOES (EXIS)',
    )
    expect(screen.getByRole('complementary')).not.toHaveTextContent('30 minutos')
  })

  test('translates banners and loading feedback into English', async () => {
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise(() => {})))
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />, { locale: 'en' })
    await user.click(screen.getByRole('button', { name: 'Query data' }))
    expect(
      screen.getByRole('complementary', { name: 'Consultation and download permissions' }),
    ).toHaveTextContent('For GOES (EXIS), only the chart is available')
    expect(screen.getByRole('progressbar', { name: 'Loading data' })).toBeInTheDocument()
  })

  test('shows the product hint from the sources it receives, in English', () => {
    renderWithIntl(
      <ScientificDataExplorer
        {...defaultArgs}
        sources={getScientificSources(en)}
        initialQuery={{ ...defaultArgs.initialQuery, product: 'EHIS', parameter: 'H:E1' }}
        initialResult={undefined}
      />,
      { locale: 'en' },
    )

    expect(screen.getByText(/Select the mass group and energy band/)).toBeInTheDocument()
    expect(screen.queryByText(/Seleccione el grupo de masa/)).not.toBeInTheDocument()
  })

  test('offers the GOES chart image but not GOES data without the GOES data grant', () => {
    renderWithIntl(<ScientificDataExplorer {...visitorDownloadArgs} />)

    expect(screen.getByRole('button', { name: 'Descargar gráfica (PNG)' })).toBeEnabled()
    expect(screen.queryByRole('button', { name: 'Descargar datos (CSV)' })).not.toBeInTheDocument()
  })

  test('offers GOES data to a holder of the GOES data grant', () => {
    renderWithIntl(<ScientificDataExplorer {...goesHolderDownloadArgs} />)

    expect(screen.getByRole('button', { name: 'Descargar datos (CSV)' })).toBeEnabled()
    expect(screen.getByRole('complementary')).toHaveTextContent(
      'Sus permisos permiten descargar los datos de GOES (EXIS) en CSV',
    )
  })

  test('requests the shown query and opens the returned link', async () => {
    const requestDownload = vi.fn().mockResolvedValue({
      ok: true,
      url: 'http://minio/signed',
      filename: 'GOES_EXIS_SFXR.png',
      expiresAt: '2026-09-10T10:00:00.000Z',
    })
    const navigate = vi.fn()
    const user = userEvent.setup()
    renderWithIntl(
      <ScientificDataExplorer
        {...visitorDownloadArgs}
        navigate={navigate}
        requestDownload={requestDownload}
      />,
    )

    await user.click(screen.getByRole('button', { name: 'Descargar gráfica (PNG)' }))

    expect(requestDownload).toHaveBeenCalledWith({ query: resultFixture.query, format: 'png' })
    expect(navigate).toHaveBeenCalledWith('http://minio/signed')
    expect(await screen.findByRole('status')).toHaveTextContent(
      'La descarga de GOES_EXIS_SFXR.png comenzó. El enlace vence en 30 minutos.',
    )
  })

  test('sends anonymous visitors to sign in instead of requesting a download', async () => {
    const requestDownload = vi.fn()
    const navigate = vi.fn()
    const user = userEvent.setup()
    renderWithIntl(
      <ScientificDataExplorer
        {...signedOutDownloadArgs}
        loginHref="/acceso?next=%2Fdatos&reason=auth"
        navigate={navigate}
        requestDownload={requestDownload}
      />,
    )

    expect(screen.queryByRole('button', { name: /CSV/ })).not.toBeInTheDocument()
    await user.click(
      screen.getByRole('button', { name: 'Inicie sesión para descargar la gráfica' }),
    )

    expect(requestDownload).not.toHaveBeenCalled()
    expect(navigate).toHaveBeenCalledWith(
      `/acceso?${new URLSearchParams({ next: scientificDataHref(resultFixture.query), reason: 'auth' })}`,
    )
  })

  test('sends a visitor whose session expired to sign in', async () => {
    const navigate = vi.fn()
    const user = userEvent.setup()
    renderWithIntl(
      <ScientificDataExplorer
        {...visitorDownloadArgs}
        loginHref="/acceso?next=%2Fdatos&reason=auth"
        navigate={navigate}
        requestDownload={vi.fn().mockResolvedValue({
          ok: false,
          reason: 'unauthenticated',
          message: 'Inicie sesión para descargar recursos.',
        })}
      />,
    )

    await user.click(screen.getByRole('button', { name: 'Descargar gráfica (PNG)' }))

    expect(navigate).toHaveBeenCalledWith(
      `/acceso?${new URLSearchParams({ next: scientificDataHref(resultFixture.query), reason: 'auth' })}`,
    )
  })

  test('shows why a download was refused and lets the visitor try again', async () => {
    const user = userEvent.setup()
    renderWithIntl(
      <ScientificDataExplorer
        {...visitorDownloadArgs}
        requestDownload={vi.fn().mockResolvedValue({
          ok: false,
          reason: 'failed',
          message: 'No fue posible preparar la descarga. Inténtelo nuevamente más tarde.',
        })}
      />,
    )

    await user.click(screen.getByRole('button', { name: 'Descargar gráfica (PNG)' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'No fue posible preparar la descarga.',
    )
    expect(screen.getByRole('button', { name: 'Descargar gráfica (PNG)' })).toBeEnabled()
  })

  test('reports a download that could not reach the server', async () => {
    const user = userEvent.setup()
    renderWithIntl(
      <ScientificDataExplorer
        {...visitorDownloadArgs}
        requestDownload={vi.fn().mockRejectedValue(new Error('offline'))}
      />,
    )

    await user.click(screen.getByRole('button', { name: 'Descargar gráfica (PNG)' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'No fue posible preparar la descarga. Inténtelo nuevamente más tarde.',
    )
  })

  test('reuses the job that answered an asynchronous query for its download', async () => {
    const pending = { state: 'pending', jobId: 'goes-job-1', progress: 50 }
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce({ ok: true, status: 202, json: async () => pending })
        .mockResolvedValueOnce({ ok: true, status: 200, json: async () => resultFixture }),
    )
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const requestDownload = vi.fn().mockReturnValue(new Promise(() => {}))
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    renderWithIntl(
      <ScientificDataExplorer
        {...visitorDownloadArgs}
        initialResult={undefined}
        requestDownload={requestDownload}
      />,
    )

    await user.click(screen.getByRole('button', { name: 'Consultar datos' }))
    await vi.advanceTimersByTimeAsync(2000)
    await user.click(await screen.findByRole('button', { name: 'Descargar gráfica (PNG)' }))
    vi.useRealTimers()

    expect(requestDownload).toHaveBeenCalledWith({
      query: resultFixture.query,
      format: 'png',
      jobId: 'goes-job-1',
    })
    expect(screen.getByRole('button', { name: 'Preparando descarga…' })).toBeDisabled()
  })

  test('offers ROSAC data to every account', () => {
    renderWithIntl(<ScientificDataExplorer {...rosacDownloadArgs} />)

    expect(screen.getByRole('button', { name: 'Descargar gráfica (PNG)' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Descargar datos (CSV)' })).toBeEnabled()
    expect(screen.getByRole('complementary')).toHaveTextContent(
      'Todos los datos de ROSAC (ROSAC-I2)',
    )
  })

  test('offers no download for SUVI images, whatever the grants', () => {
    renderWithIntl(<ScientificDataExplorer {...suviDownloadArgs} />)

    expect(screen.queryByRole('button', { name: /descargar/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'Descargas' })).not.toBeInTheDocument()
  })

  test('identifies the source only as GOES while preserving observation notices', () => {
    renderWithIntl(<ScientificDataExplorer {...withResultsArgs} />)
    expect(screen.getByRole('combobox', { name: 'Fuente de datos' })).toHaveTextContent(/^GOES$/)
    expect(screen.getByText(/Observaciones de GOES\./)).toBeInTheDocument()
    expect(screen.queryByText(/CITIC|LASCE|NOAA/)).not.toBeInTheDocument()
  })

  test('describes a result in the visitor language, whatever language the server named it in', () => {
    renderWithIntl(
      <ScientificDataExplorer {...withResultsArgs} sources={getScientificSources(en)} />,
      { locale: 'en' },
    )
    const results = screen.getByRole('region', { name: 'Solar flux: X-rays (SFXR)' })

    expect(within(results).getByText('Long band (0.1–0.8 nm)')).toBeInTheDocument()
    expect(within(results).getByText(/^Historical level 1b observations\./)).toBeInTheDocument()
    expect(within(results).getByText(/Observations from GOES\./)).toBeInTheDocument()
    expect(within(results).queryByText(/Flujo solar|Banda larga|Observaciones/)).toBeNull()
  })

  test('offers the download formats in the visitor language', () => {
    renderWithIntl(
      <ScientificDataExplorer {...goesHolderDownloadArgs} sources={getScientificSources(en)} />,
      { locale: 'en' },
    )

    expect(screen.getByRole('button', { name: 'Download chart (PNG)' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Download data (CSV)' })).toBeInTheDocument()
  })

  test('switches instruments and their parameters without requesting observations', async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)
    const product = screen.getByRole('combobox', { name: 'Instrumento y producto' })
    await user.click(product)
    await user.click(screen.getByRole('treeitem', { name: /^MAG/ }))
    expect(product).toHaveValue('SFXR')
    await user.click(screen.getByRole('treeitem', { name: /Campo geomagnético/ }))
    expect(product).toHaveTextContent('Magnetómetro')
    expect(screen.getByRole('combobox', { name: 'Instrumento y producto' })).toHaveValue('GEOF')
    expect(screen.getByRole('combobox', { name: 'Canal o parámetro' })).toHaveValue('EPN-x')
    await user.click(product)
    await user.click(screen.getByRole('treeitem', { name: /^EXIS/ }))
    await user.click(screen.getByRole('treeitem', { name: /EUV/ }))
    expect(screen.getByRole('combobox', { name: 'Instrumento y producto' })).toHaveValue('SFEU')
    expect(screen.getByRole('combobox', { name: 'Canal o parámetro' })).toHaveValue('1175')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  test('queries the selected EXIS product and channel through the unchanged API', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => resultFixture })
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)
    await user.click(screen.getByRole('combobox', { name: 'Instrumento y producto' }))
    await user.click(screen.getByRole('treeitem', { name: /^EXIS/ }))
    await user.click(screen.getByRole('treeitem', { name: /EUV/ }))
    expect(screen.getByRole('combobox', { name: 'Canal o parámetro' })).toHaveValue('1175')
    await user.click(screen.getByRole('button', { name: 'Consultar datos' }))
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining('product=SFEU&parameter=1175'),
      expect.anything(),
    )
  })

  test('keeps manual SUVI consultation without loading images until submission', async () => {
    const fetchMock = vi.fn()
    vi.stubGlobal('fetch', fetchMock)
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...suviArgs} initialResult={undefined} />)
    expect(screen.queryByRole('radio')).not.toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: 'Instrumento y producto' })).toHaveTextContent(
      'SUVI',
    )
    await user.click(screen.getByRole('combobox', { name: 'Instrumento y producto' }))
    await user.click(screen.getByRole('treeitem', { name: /^SUVI/ }))
    await user.click(screen.getByRole('treeitem', { name: /195 Å/ }))
    expect(screen.getByRole('combobox', { name: 'Instrumento y producto' })).toHaveValue('Fe195')
    expect(screen.queryByRole('img')).not.toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
  })
})

describe('ScientificDataExplorer: loading placeholders', () => {
  /** A request that stays pending until the test answers it. */
  function pendingFetch() {
    let answer!: (value: unknown) => void
    const fetchMock = vi.fn().mockReturnValue(
      new Promise((resolve) => {
        answer = resolve
      }),
    )
    vi.stubGlobal('fetch', fetchMock)
    return { fetchMock, answer: (value: unknown) => answer(value) }
  }

  function resultsArea(container: HTMLElement) {
    return container.querySelector<HTMLElement>('#scientific-results')
  }

  test('draws the results card as a chart while a time series loads, then the result in place', async () => {
    const request = pendingFetch()
    const user = userEvent.setup()
    const { container } = renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

    await user.click(screen.getByRole('button', { name: 'Consultar datos' }))

    const area = resultsArea(container)!
    expect(area).toHaveAttribute('aria-busy', 'true')
    const placeholders = area.querySelector('[inert]')!
    expect(placeholders).toHaveAttribute('aria-hidden', 'true')
    expect(placeholders.querySelector('[data-visualization="time-series"]')).not.toBeNull()
    expect(screen.queryByText('No hay datos disponibles')).not.toBeInTheDocument()

    await act(async () => request.answer({ ok: true, json: async () => resultFixture }))

    expect(resultsArea(container)).toBe(area)
    expect(area).not.toHaveAttribute('aria-busy')
    expect(
      within(area).getByRole('region', { name: 'Flujo solar: rayos X (SFXR)' }),
    ).toBeInTheDocument()
  })

  test('draws an image grid while SUVI images load', async () => {
    pendingFetch()
    const user = userEvent.setup()
    const { container } = renderWithIntl(
      <ScientificDataExplorer {...suviArgs} initialResult={undefined} />,
    )

    await user.click(screen.getByRole('button', { name: 'Consultar datos' }))

    const placeholders = resultsArea(container)!.querySelector('[inert]')!
    expect(placeholders.querySelector('[data-visualization="image-sequence"]')).not.toBeNull()
    expect(placeholders.querySelectorAll('li')).toHaveLength(4)
  })

  test('announces the load once, through the progress bar', async () => {
    pendingFetch()
    const user = userEvent.setup()
    renderWithIntl(<ScientificDataExplorer {...defaultArgs} />, { locale: 'en' })

    await user.click(screen.getByRole('button', { name: 'Query data' }))

    expect(
      screen.getAllByRole('status').filter((status) => status.textContent?.includes('Loading')),
    ).toHaveLength(1)
  })

  test('removes the placeholders and shows the error when the query fails', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('offline')))
    const user = userEvent.setup()
    const { container } = renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

    await user.click(screen.getByRole('button', { name: 'Consultar datos' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('No fue posible consultar')
    expect(resultsArea(container)).toBeNull()
    expect(container.querySelector('[aria-busy]')).toBeNull()
  })

  test('removes the placeholders when the visitor cancels the query', async () => {
    pendingFetch()
    const user = userEvent.setup()
    const { container } = renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

    await user.click(screen.getByRole('button', { name: 'Consultar datos' }))
    await user.click(screen.getByRole('button', { name: 'Cancelar consulta' }))

    expect(resultsArea(container)).toBeNull()
    expect(screen.getByRole('button', { name: 'Consultar datos' })).toBeEnabled()
  })

  test('shows the empty result in place of the placeholders when nothing matched', async () => {
    const request = pendingFetch()
    const user = userEvent.setup()
    const { container } = renderWithIntl(<ScientificDataExplorer {...defaultArgs} />)

    await user.click(screen.getByRole('button', { name: 'Consultar datos' }))
    await act(async () =>
      request.answer({ ok: true, json: async () => withoutResultsArgs.initialResult }),
    )

    const area = resultsArea(container)!
    expect(area).not.toHaveAttribute('aria-busy')
    expect(within(area).getByRole('status')).toHaveTextContent('No hay datos disponibles')
    expect(area.querySelector('[inert]')).toBeNull()
  })
})
