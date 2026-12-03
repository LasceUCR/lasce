import { z } from 'zod'

/**
 * The single source of truth for what can be put on the queue.
 *
 * The producer is TypeScript (`apps/web`) and the consumer is Python
 * (`apps/worker`), so nothing but this file keeps the two ends agreeing on the
 * shape of a payload. Run `pnpm contracts:export` after any change here: it
 * writes the JSON Schema that the worker's test suite checks its Pydantic
 * models against, which is what turns a silent drift into a failing test.
 */
export const JOB_NAMES = {
  ingestReadings: 'ingest-readings',
  queryGoesArchive: 'query-goes-archive',
  suviPipeline: 'suvi-pipeline',
  exisPipeline: 'exis-pipeline',
  magPipeline: 'mag-pipeline',
  seissPipeline: 'seiss-pipeline',
} as const

export type JobName = (typeof JOB_NAMES)[keyof typeof JOB_NAMES]

export const JOB_NAME_VALUES = Object.values(JOB_NAMES) as JobName[]

/** Pulls a time window of raw readings for one device and writes them to InfluxDB. */
export const ingestReadingsPayload = z.object({
  deviceId: z.string().min(1),
  from: z.iso.datetime({ offset: true }),
  to: z.iso.datetime({ offset: true }),
})

/** One UTC day of observed GOES L1b data from the CITIC archive. */
export const queryGoesArchivePayload = z.object({
  product: z.enum(['SFXR', 'SFEU', 'GEOF', 'MPSH', 'SGPS']),
  parameter: z.string().min(1).max(64),
  date: z.iso.date(),
  startTime: z.string().regex(/^(?:[01]\d|2[0-3]):[0-5]\d$/),
  endTime: z.string().regex(/^(?:[01]\d|2[0-3]):[0-5]\d$/),
})

/** Ingest the newest incomplete hourly SUVI bundle (long-exposure frames) for one channel. */
export const suviPipelinePayload = z.object({
  channel: z.enum(['Fe093', 'Fe131', 'Fe171', 'Fe195', 'Fe284', 'He303']),
  spacecraft: z.union([z.literal(16), z.literal(17), z.literal(18), z.literal(19)]).default(19),
  lookbackHours: z.number().int().min(1).max(48).default(6),
})

/**
 * Ingest one daily EXIS L1b file (every channel of one product) into InfluxDB.
 * Without `date`, the newest day within `lookbackDays` is used.
 */
export const exisPipelinePayload = z.object({
  product: z.enum(['SFEU', 'SFXR']),
  spacecraft: z.union([z.literal(16), z.literal(17), z.literal(18), z.literal(19)]).default(19),
  lookbackDays: z.number().int().min(1).max(31).default(3),
  date: z.iso.date().optional(),
})

/**
 * Ingest one daily MAG L2 geomagnetic field file (1-minute averages: EPN x/y/z and total) into
 * InfluxDB. Without `date`, the newest day within `lookbackDays` is used. The S3 archive publishes
 * a day about a day late and re-uploads it a week later, so the default window is 10 days.
 */
export const magPipelinePayload = z.object({
  spacecraft: z.union([z.literal(16), z.literal(17), z.literal(18), z.literal(19)]).default(19),
  lookbackDays: z.number().int().min(1).max(62).default(10),
  date: z.iso.date().optional(),
})

/**
 * Ingest one daily file of one SEISS product into InfluxDB: EHIS (L1b heavy ion 5-minute fluxes),
 * SGPS (L2 proton 1-minute averages) or MPSH (L2 electron and proton 1-minute averages). Without
 * `date`, the newest day within `lookbackDays` is used. The S3 archive receives SEISS in batches,
 * sometimes weeks late, so the default window is 45 days.
 */
export const seissPipelinePayload = z.object({
  product: z.enum(['EHIS', 'SGPS', 'MPSH']),
  spacecraft: z.union([z.literal(16), z.literal(17), z.literal(18), z.literal(19)]).default(19),
  lookbackDays: z.number().int().min(1).max(62).default(45),
  date: z.iso.date().optional(),
})

/** Lookup table used by `enqueue()` and by the HTTP trigger route to validate input. */
export const jobPayloads = {
  [JOB_NAMES.ingestReadings]: ingestReadingsPayload,
  [JOB_NAMES.queryGoesArchive]: queryGoesArchivePayload,
  [JOB_NAMES.suviPipeline]: suviPipelinePayload,
  [JOB_NAMES.exisPipeline]: exisPipelinePayload,
  [JOB_NAMES.magPipeline]: magPipelinePayload,
  [JOB_NAMES.seissPipeline]: seissPipelinePayload,
} as const satisfies Record<JobName, z.ZodType>

export type JobPayloads = {
  [K in JobName]: z.infer<(typeof jobPayloads)[K]>
}

/** The payload type for one specific job name. */
export type JobPayload<K extends JobName> = JobPayloads[K]

/** Narrows an arbitrary string to a known job name. */
export function isJobName(value: string): value is JobName {
  return JOB_NAME_VALUES.includes(value as JobName)
}
