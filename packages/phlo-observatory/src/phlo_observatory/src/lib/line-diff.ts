/** Finds which lines of a text are new, gone or the same. */

export type DiffLine = {
  kind: 'same' | 'added' | 'removed'
  text: string
  /** Its number in the text before, and in the text after. */
  before: number | null
  after: number | null
}

const lines = (text: string) =>
  text === '' ? [] : text.replace(/\n$/, '').split('\n')

/** The most pairs of lines to compare. Beyond it, the middle counts as replaced. */
const most = 4_000_000

/** The longest run of lines that both texts share, as pairs of places. */
function shared(a: Array<string>, b: Array<string>) {
  const pairs: Array<[number, number]> = []
  if (a.length * b.length > most) return pairs
  const width = b.length + 1
  const lengths = new Uint32Array((a.length + 1) * width)
  for (let i = a.length - 1; i >= 0; i--)
    for (let j = b.length - 1; j >= 0; j--)
      lengths[i * width + j] =
        a[i] === b[j]
          ? lengths[(i + 1) * width + j + 1] + 1
          : Math.max(lengths[(i + 1) * width + j], lengths[i * width + j + 1])
  let i = 0
  let j = 0
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) pairs.push([i++, j++])
    else if (lengths[(i + 1) * width + j] >= lengths[i * width + j + 1]) i++
    else j++
  }
  return pairs
}

export function diffLines(before: string, after: string): Array<DiffLine> {
  const a = lines(before)
  const b = lines(after)
  let head = 0
  while (head < a.length && head < b.length && a[head] === b[head]) head++
  let tail = 0
  while (
    tail < a.length - head &&
    tail < b.length - head &&
    a[a.length - 1 - tail] === b[b.length - 1 - tail]
  )
    tail++
  const pairs = shared(
    a.slice(head, a.length - tail),
    b.slice(head, b.length - tail),
  ).map(([i, j]) => [i + head, j + head] as const)
  const found: Array<DiffLine> = []
  let i = 0
  let j = 0
  const upTo = (nextA: number, nextB: number) => {
    for (; i < nextA; i++)
      found.push({ kind: 'removed', text: a[i], before: i + 1, after: null })
    for (; j < nextB; j++)
      found.push({ kind: 'added', text: b[j], before: null, after: j + 1 })
  }
  const same = () => {
    found.push({ kind: 'same', text: b[j], before: i + 1, after: j + 1 })
    i++
    j++
  }
  for (; i < head;) same()
  for (const [nextA, nextB] of pairs) {
    upTo(nextA, nextB)
    same()
  }
  upTo(a.length - tail, b.length - tail)
  while (j < b.length) same()
  return found
}

/** The parts with changes in them, each with a few lines around it. */
export function hunks(all: Array<DiffLine>, around = 3) {
  const parts: Array<Array<DiffLine>> = []
  let end = 0
  all.forEach((line, index) => {
    if (line.kind === 'same') return
    const from = Math.max(index - around, end)
    const until = Math.min(index + around + 1, all.length)
    if (from > end || !parts.length) parts.push([])
    parts.at(-1)?.push(...all.slice(from, until))
    end = Math.max(end, until)
  })
  return parts
}

const kinds: Record<string, DiffLine['kind'] | undefined> = {
  ' ': 'same',
  '+': 'added',
  '-': 'removed',
}

/** The parts of what Git says of a file, without the numbers of the lines. */
export const partsOfPatch = (patch: string) =>
  patch
    .split(/^@@.*\n?/m)
    .map((part) =>
      lines(part).flatMap((line): Array<DiffLine> => {
        const kind = kinds[line.charAt(0)]
        return kind
          ? [{ kind, text: line.slice(1), before: null, after: null }]
          : []
      }),
    )
    .filter((part) => part.length)

/** The numbers of the lines that are not in the text before. */
export const newLines = (before: string, after: string) =>
  diffLines(before, after).flatMap((line) =>
    line.kind === 'added' && line.after ? [line.after] : [],
  )
