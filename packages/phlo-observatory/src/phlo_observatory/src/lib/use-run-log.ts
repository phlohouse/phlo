/** Reads a run's log a stretch at a time: around the error first, then what someone asks for. */
import * as React from 'react'
import { getRunLines } from './data/api/activity'
import type { RunLines } from './data/api/activity'
import type { Env } from './data/types'

export type LogView = 'error' | 'problems' | 'all'
type Request = Omit<Parameters<typeof getRunLines>[0]['data'], 'env' | 'run'>
type Read = (request: Request) => Promise<RunLines>

const before = 40
const after = 60
/** How many lines are read at once. */
export const logStep = 200
const newest = Number.MAX_SAFE_INTEGER
const secondsBetweenLooks = 3

export type Asked = {
  view: LogView
  q: string
  debug: boolean
  /** The line All opens at. */
  line: number | null
}

const levelOf = ({ view, debug }: Asked) =>
  view === 'problems' ? 'problems' : debug ? 'debug' : 'info'

type Room = { before: number; after: number }
const wide: Room = { before, after }

/** The lines around one. */
const around = (
  read: Read,
  line: number,
  level: Request['level'],
  room = wide,
) => read({ level, before: line + room.after, limit: room.before + room.after })

/** The end of the log, or the first error when there is one. */
async function aroundError(
  read: Read,
  level: Request['level'],
  room = wide,
  table?: string,
) {
  const end = await read({
    level,
    table,
    before: newest,
    limit: room.before + room.after,
  })
  return end.first_error ? around(read, end.first_error, level, room) : end
}

/** The few lines that say most about a run, or about one table of it. */
export const readFewLines = (env: Env, run: string, table?: string) =>
  aroundError(
    (request) => getRunLines({ data: { env, run, ...request } }),
    'info',
    {
      before: 5,
      after: 5,
    },
    table,
  )

async function opening(read: Read, asked: Asked) {
  const level = levelOf(asked)
  if (!asked.q && asked.view === 'error') return aroundError(read, level)
  if (!asked.q && asked.view === 'all' && asked.line !== null)
    return around(read, asked.line, level)
  return read({ level, q: asked.q || undefined, limit: logStep })
}

const failure = (error: unknown) =>
  error instanceof Error ? error.message : 'The log could not be read.'

/** The log with more lines before or after it. */
function joined(
  shown: RunLines,
  page: RunLines,
  where: 'earlier' | 'later',
): RunLines {
  const known = new Set(shown.items.map((line) => line.number))
  const added = page.items.filter((line) => !known.has(line.number))
  return where === 'earlier'
    ? {
        ...page,
        items: [...added, ...shown.items],
        later: shown.later,
      }
    : {
        ...page,
        items: [...shown.items, ...added],
        earlier: shown.earlier,
      }
}

/** `asked` is null while something else than the lines is shown. */
export function useRunLog(
  env: Env,
  run: string,
  asked: Asked | null,
  finished: boolean,
) {
  const [log, setLog] = React.useState<RunLines | null>(null)
  const [busy, setBusy] = React.useState(true)
  const [error, setError] = React.useState<string>()
  // Counts what was asked for, so that an answer to an earlier question is dropped.
  const turn = React.useRef(0)
  const read = React.useCallback<Read>(
    (request) => getRunLines({ data: { env, run, ...request } }),
    [env, run],
  )
  const question = asked && JSON.stringify(asked)

  React.useEffect(() => {
    if (question === null) return
    const now: Asked = JSON.parse(question)
    const mine = ++turn.current
    setBusy(true)
    const start = () =>
      opening(read, now)
        .then(
          (next) => {
            if (mine !== turn.current) return
            setLog(next)
            setError(undefined)
          },
          (caught: unknown) => {
            if (mine === turn.current) setError(failure(caught))
          },
        )
        .finally(() => {
          if (mine === turn.current) setBusy(false)
        })
    // Wait for someone to stop typing.
    const timer = window.setTimeout(() => void start(), now.q ? 250 : 0)
    return () => window.clearTimeout(timer)
  }, [question, read])

  const more = React.useCallback(
    async (where: 'earlier' | 'later', edge: number) => {
      if (question === null) return
      const now: Asked = JSON.parse(question)
      const mine = turn.current
      try {
        const found = await read({
          level: levelOf(now),
          q: now.q || undefined,
          limit: logStep,
          ...(where === 'earlier' ? { before: edge } : { after: edge }),
        })
        if (mine !== turn.current) return
        setLog((shown) => shown && joined(shown, found, where))
        setError(undefined)
      } catch (caught) {
        if (mine === turn.current) setError(failure(caught))
      }
    },
    [question, read],
  )

  const first = log?.items[0]?.number ?? 1
  const last = log?.items.at(-1)?.number ?? 0
  // A run at work writes more: read on from the last line, unless later ones wait to be shown.
  const following = !finished && log !== null && !log.later && !busy
  React.useEffect(() => {
    if (!following) return
    const timer = window.setInterval(() => {
      if (!document.hidden) void more('later', last)
    }, secondsBetweenLooks * 1000)
    return () => window.clearInterval(timer)
  }, [following, last, more])

  return {
    log,
    busy,
    error,
    following,
    earlier: () => more('earlier', first),
    later: () => more('later', last),
  }
}
