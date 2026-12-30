/** Draws a branch next to the one it goes into: where it split off, and what each has since. */
import { Tooltip } from '@/components/ui/menu'
import { cn } from '@/lib/utils'

type Commit = { hash: string; message: string }
type Graph = {
  /** Where the branch split off. */
  base: string
  /** The branch's own commits, oldest first. */
  commits: Array<string>
  /** How many commits the target has since then. */
  behind: number
}

const STEP = 88
const LEFT = 88
const LANE = { branch: 48, target: 96 }
const HEIGHT = 132
/** About what a letter of a name takes. */
const LETTER = 6.7

type Dot = {
  x: number
  lane: keyof typeof LANE
  filled?: boolean
  tip?: string
  caption?: string
}

function layout({ base, commits, behind }: Graph, target: string) {
  const at = (column: number) => LEFT + column * STEP
  const dots: Array<Dot> = [
    { x: at(0), lane: 'target' },
    { x: at(1), lane: 'target' },
    { x: at(2), lane: 'target', filled: true, tip: base, caption: base },
  ]
  const since = Math.min(behind, 3)
  for (let one = 1; one <= since; one++)
    dots.push({
      x: at(2 + one),
      lane: 'target',
      caption: one === since ? `+${behind} on ${target}` : undefined,
    })
  // However many there are, the branch's commits share the same room.
  const own = commits.map((hash, index): Dot => {
    const last = index === commits.length - 1
    return {
      x: at(
        3 + (commits.length > 1 ? (index * 2) / (commits.length - 1) : 0.5),
      ),
      lane: 'branch',
      filled: last,
      tip: hash,
      caption: last || commits.length <= 3 ? hash : undefined,
    }
  })
  if (!own.length)
    own.push({ x: at(3.5), lane: 'branch', tip: 'No commits yet' })
  return { dots, own, split: at(2), end: at(2 + since) }
}

function DotMark({ dot, tip }: { dot: Dot; tip?: string }) {
  const branch = dot.lane === 'branch'
  const mark = (
    <span
      className={cn(
        'block size-3 rounded-full border-2',
        dot.filled ? (branch ? 'bg-branch' : 'bg-foreground') : 'bg-card',
      )}
      style={{ borderColor: branch ? 'var(--branch)' : 'var(--text-3)' }}
    />
  )
  return (
    <span
      className="absolute"
      style={{ left: dot.x - 6, top: LANE[dot.lane] - 6 }}
    >
      {tip ? <Tooltip content={tip}>{mark}</Tooltip> : mark}
      {dot.caption ? (
        <span
          className="pointer-events-none absolute left-1/2 -translate-x-1/2 font-mono text-[11px] whitespace-nowrap text-muted-foreground"
          style={branch ? { bottom: 18 } : { top: 18 }}
        >
          {/^\+/.test(dot.caption) ? dot.caption : dot.caption.slice(0, 7)}
        </span>
      ) : null}
    </span>
  )
}

function Name({
  children,
  lane,
  left,
}: {
  children: string
  lane: keyof typeof LANE
  left: number
}) {
  return (
    <span
      className={cn(
        'absolute inline-flex h-5 items-center rounded-[5px] px-1.5 font-mono text-[11px] whitespace-nowrap',
        lane === 'target'
          ? 'bg-soft text-text-2'
          : 'bg-branch-soft text-branch',
      )}
      style={{ left, top: LANE[lane] - 10 }}
    >
      {children}
    </span>
  )
}

export function BranchGraph({
  name,
  targetName,
  graph,
  commits = [],
}: {
  name: string
  targetName: string
  graph: Graph
  /** What the commits say, for whoever points at one. */
  commits?: Array<Commit>
}) {
  const { dots, own, split, end } = layout(graph, targetName)
  const messages = new Map(commits.map(({ hash, message }) => [hash, message]))
  const said = (hash?: string) =>
    hash && messages.has(hash) ? `${hash} · ${messages.get(hash)}` : hash
  // The target's name is before its first commit, however long it is.
  const before = Math.max(0, targetName.length * LETTER + 24 - LEFT)
  const last = own.at(-1)?.x ?? split
  const width =
    before + Math.max(end + 72, last + 16 + name.length * LETTER + 24)
  const count = graph.commits.length
  const label = `Branch ${name} forks from ${targetName} at commit ${graph.base} and adds ${count} commit${count === 1 ? '' : 's'}; ${targetName} has ${graph.behind || 'no'} new commit${graph.behind === 1 ? '' : 's'} since.`
  return (
    <div>
      <div role="group" aria-label={label} className="overflow-x-auto">
        <div className="relative" style={{ width, height: HEIGHT }}>
          <div className="absolute inset-0" style={{ left: before }}>
            <svg
              aria-hidden
              className="absolute inset-0"
              width={width - before}
              height={HEIGHT}
              fill="none"
              strokeWidth={2}
            >
              <path
                d={`M${LEFT} ${LANE.target}H${end}`}
                stroke="var(--border-strong)"
              />
              <path
                d={`M${split} ${LANE.target}V${LANE.branch + 14}q0 -14 14 -14H${last}`}
                stroke="var(--branch)"
              />
            </svg>
            {[...dots, ...own].map((dot) => (
              <DotMark
                key={`${dot.lane}:${dot.x}`}
                dot={dot}
                tip={said(dot.tip)}
              />
            ))}
            <Name lane="branch" left={last + 16}>
              {name}
            </Name>
          </div>
          <Name lane="target" left={0}>
            {targetName}
          </Name>
        </div>
      </div>
      <div className="sr-only">
        <p>{label}</p>
        <ul>
          <li>
            {targetName}: fork point {said(graph.base)}
            {graph.behind ? `, then ${graph.behind} newer commits` : ''}
          </li>
          {graph.commits.map((hash) => (
            <li key={hash}>
              {name}: {said(hash)}
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
