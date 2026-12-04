import type { JobName, JobPayloads } from '@lasce/contracts'

export interface Schedule<K extends JobName = JobName> {
  /** Stable identifier for the scheduler entry. Renaming it creates a new one. */
  id: string
  name: K
  /** Standard five-field cron expression, evaluated in `timezone`. */
  cron: string
  timezone?: string
  data: JobPayloads[K]
}

/**
 * Every recurring job in the system, declared in one place.
 *
 * This list is intentionally independent of *how* the schedule fires. Two
 * mechanisms read it and both end up calling the same processors:
 *
 *   1. BullMQ's own scheduler — `pnpm jobs:register` writes these entries into
 *      Redis, which then enqueues them on time. Use this when something in your
 *      deployment runs continuously.
 *   2. An external cron caller — Vercel Cron, a GitHub Actions workflow, a
 *      Kubernetes CronJob — hitting `POST /api/jobs/[name]/trigger`. Use this on
 *      serverless, where nothing is guaranteed to stay alive.
 *
 * Switching between the two does not touch a single processor.
 */
export const schedules: Schedule[] = [
  // NOAA publishes one SUVI bundle per channel per hour, about 73 minutes after the hour ends, so
  // nothing exists before :13. Each channel runs twice an hour (a retry for a bundle that was still
  // incomplete), two minutes apart from the next, and avoids the minutes the other pipelines use
  // (20, 25, 35, 40, 45).
  {
    id: 'suvi-pipeline-fe093',
    name: 'suvi-pipeline',
    cron: '16,46 * * * *',
    data: {
      channel: 'Fe093',
      spacecraft: 19,
      lookbackHours: 6,
    },
  },
  {
    id: 'suvi-pipeline-fe131',
    name: 'suvi-pipeline',
    cron: '18,48 * * * *',
    data: {
      channel: 'Fe131',
      spacecraft: 19,
      lookbackHours: 6,
    },
  },
  {
    id: 'suvi-pipeline-fe171',
    name: 'suvi-pipeline',
    cron: '21,51 * * * *',
    data: {
      channel: 'Fe171',
      spacecraft: 19,
      lookbackHours: 6,
    },
  },
  {
    id: 'suvi-pipeline-fe195',
    name: 'suvi-pipeline',
    cron: '23,53 * * * *',
    data: {
      channel: 'Fe195',
      spacecraft: 19,
      lookbackHours: 6,
    },
  },
  {
    id: 'suvi-pipeline-fe284',
    name: 'suvi-pipeline',
    cron: '27,57 * * * *',
    data: {
      channel: 'Fe284',
      spacecraft: 19,
      lookbackHours: 6,
    },
  },
  {
    id: 'suvi-pipeline-he303',
    name: 'suvi-pipeline',
    cron: '29,59 * * * *',
    data: {
      channel: 'He303',
      spacecraft: 19,
      lookbackHours: 6,
    },
  },
  // NOAA publishes EXIS one file per day, around 04:20 UTC the next morning, and sometimes
  // republishes a day. Hourly at minute 20 is plenty: an unchanged window costs one listing and a
  // HEAD per day.
  {
    id: 'exis-pipeline-sfeu',
    name: 'exis-pipeline',
    cron: '20 * * * *',
    data: {
      product: 'SFEU',
      spacecraft: 19,
      lookbackDays: 3,
    },
  },
  {
    id: 'exis-pipeline-sfxr',
    name: 'exis-pipeline',
    cron: '20 * * * *',
    data: {
      product: 'SFXR',
      spacecraft: 19,
      lookbackDays: 3,
    },
  },
  // The S3 archive receives each MAG day around 02:16 UTC the next morning and re-uploads it
  // under the same name a week later (~03:35 UTC), so the window is 10 days. Hourly, five minutes
  // after EXIS so the two do not share a minute. An idle run is one or two listings, no HEAD.
  {
    id: 'mag-pipeline-geof',
    name: 'mag-pipeline',
    cron: '25 * * * *',
    data: {
      spacecraft: 19,
      lookbackDays: 10,
    },
  },
  // SEISS is copied to the S3 archive in irregular batches, sometimes over a month late (all of
  // November arrived on 2 December), so the window is 45 days. One entry per product, so a failed
  // run of one never holds up another, each hourly on its own minute after MAG so the daily
  // pipelines do not share a minute.
  {
    id: 'seiss-pipeline-ehis',
    name: 'seiss-pipeline',
    cron: '35 * * * *',
    data: {
      product: 'EHIS',
      spacecraft: 19,
      lookbackDays: 45,
    },
  },
  {
    id: 'seiss-pipeline-sgps',
    name: 'seiss-pipeline',
    cron: '40 * * * *',
    data: {
      product: 'SGPS',
      spacecraft: 19,
      lookbackDays: 45,
    },
  },
  {
    id: 'seiss-pipeline-mpsh',
    name: 'seiss-pipeline',
    cron: '45 * * * *',
    data: {
      product: 'MPSH',
      spacecraft: 19,
      lookbackDays: 45,
    },
  },
]
