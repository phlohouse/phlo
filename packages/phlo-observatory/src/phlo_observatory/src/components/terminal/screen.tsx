/** The screen of one terminal, drawn by Ghostty's own terminal in the browser. */
import * as React from 'react'
import { TerminalLine } from '@/lib/terminal-line'

/** Dark in both themes: programs choose their colours for a dark screen. */
const colours = {
  background: '#16181d',
  foreground: '#d7dae0',
  cursor: '#7fb0ff',
  selectionBackground: '#3a5f9e',
  black: '#1f2229',
  red: '#ff9a8f',
  green: '#7ddba0',
  yellow: '#e8c26a',
  blue: '#7fb0ff',
  magenta: '#d3a6f2',
  cyan: '#76d3dd',
  white: '#d7dae0',
  brightBlack: '#8d94a3',
  brightRed: '#ffb3aa',
  brightGreen: '#a4ebbf',
  brightYellow: '#f5d999',
  brightBlue: '#a9caff',
  brightMagenta: '#e4c8fa',
  brightCyan: '#a3e6ed',
  brightWhite: '#ffffff',
}
const font = '"Geist Mono Variable", ui-monospace, monospace'

export type Typist = (text: string) => void

type Told = {
  /** Gives what types here, and null when the screen goes. */
  onReady: (typist: Typist | null) => void
  onUp: () => void
  /** The line is down, with a reason where one was given. */
  onDown: (reason: string | null) => void
  onEnded: (reason: string | null) => void
}

/** Puts a terminal in an element, until `gone`. */
async function put(
  element: HTMLElement,
  id: string,
  told: React.RefObject<Told>,
  gone: AbortSignal,
) {
  // It is large and draws on a canvas, so it comes only when someone opens a terminal.
  const [ghostty] = await Promise.all([
    import('ghostty-web'),
    document.fonts.load(`13px ${font}`),
  ])
  // Each has memory of its own. In shared memory a new screen begins with what stood on
  // the one before it.
  const memory = await ghostty.Ghostty.load()
  if (gone.aborted) return
  const screen = new ghostty.Terminal({
    ghostty: memory,
    fontSize: 13,
    fontFamily: font,
    theme: colours,
    cursorBlink: true,
    scrollback: 10_000,
  })
  const fit = new ghostty.FitAddon()
  screen.loadAddon(fit)
  screen.open(element)
  // What it said before is said again. What the screen answers to that was answered then.
  let replays = false
  const line = new TerminalLine(id, {
    words: (content, old) => {
      replays = old
      screen.write(content)
      replays = false
    },
    gap: () => {
      screen.reset()
      // It takes the memory of the old one, so its text and what scrolled away go too.
      screen.write('\x1b[2J\x1b[3J\x1b[H')
    },
    up: () => told.current.onUp(),
    down: (reason) => told.current.onDown(reason),
    ended: (reason) => told.current.onEnded(reason),
  })
  screen.onData((text) => {
    if (!replays) line.type(text)
  })
  screen.onResize(({ cols, rows }) => line.resize({ columns: cols, rows }))
  fit.fit()
  fit.observeResize()
  line.resize({ columns: screen.cols, rows: screen.rows })
  screen.focus()
  told.current.onReady((text) => {
    line.type(text)
    screen.focus()
  })
  gone.addEventListener('abort', () => {
    told.current.onReady(null)
    line.hangUp()
    fit.dispose()
    screen.dispose()
  })
}

export function Screen({
  id,
  name,
  onFailed,
  ...rest
}: Told & {
  id: string
  name: string
  /** The browser cannot draw it. */
  onFailed: () => void
}) {
  const element = React.useRef<HTMLDivElement>(null)
  const told = React.useRef<Told>(rest)
  told.current = rest
  const failed = React.useRef(onFailed)
  failed.current = onFailed
  React.useEffect(() => {
    const gone = new AbortController()
    if (element.current)
      put(element.current, id, told, gone.signal).catch(() => {
        if (!gone.signal.aborted) failed.current()
      })
    return () => gone.abort()
  }, [id])
  return (
    <div className="flex min-h-0 flex-1 bg-[#16181d] p-2 pl-3">
      <div
        ref={element}
        role="group"
        aria-label={name}
        className="min-h-0 min-w-0 flex-1 overflow-hidden outline-none"
      />
    </div>
  )
}
