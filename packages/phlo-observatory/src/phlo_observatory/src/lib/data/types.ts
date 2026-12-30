/** Shared domain and presentation types for phlo. */

export type Env = string
export type Layer = 'bronze' | 'silver' | 'gold'
export type LayerOrCatalog = Layer | 'catalog'
export type Tone = 'bad' | 'warn' | 'ok' | 'branch' | 'info' | 'neutral'

/** One character per day: g = met SLA, a = late, r = breached */
export type DayCode = 'g' | 'a' | 'r'

/** One character per run: s = succeeded, w = slow, f = failed, k = skipped, p = paused, n = none */
export type RunCode = 's' | 'w' | 'f' | 'k' | 'p' | 'n'
