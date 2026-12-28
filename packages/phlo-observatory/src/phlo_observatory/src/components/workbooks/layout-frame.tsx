/** The editor that comes with the package that reads workbooks, in a frame. */
import * as React from 'react'
import { z } from 'zod'
import { useTheme } from '@/lib/theme'
import { usePane, usePanes } from '@/lib/panes/context'

const said = z.discriminatedUnion('type', [
  z.object({ type: z.literal('stencil:ready') }),
  z.object({
    type: z.literal('stencil:change'),
    schema: z.string(),
    version: z.string().optional(),
  }),
])

/**
 * Shows a workbook, where someone selects cells and names them. `onChange` gets the layout as
 * text, once when it is open and then after every edit.
 */
export function LayoutFrame({
  name,
  workbook,
  start,
  version,
  onChange,
}: {
  /** What a new layout is called. */
  name: string
  workbook: File
  /** What the layout says so far. Nothing for a new one. */
  start?: string
  /** The version of the layout to show first. */
  version?: string
  onChange: (text: string) => void
}) {
  const frame = React.useRef<HTMLIFrameElement>(null)
  const { theme } = useTheme()
  const id = usePane()?.id
  const change = usePanes()?.change
  // The frame keeps what someone marked, so it is opened once, with what was true then.
  const opened = React.useRef({ name, workbook, start, version, theme })
  const tell = React.useEffectEvent(onChange)
  React.useEffect(() => {
    const listen = (event: MessageEvent) => {
      const page = frame.current?.contentWindow
      if (!page || event.source !== page) return
      if (event.origin !== window.location.origin) return
      const message = said.safeParse(event.data)
      if (!message.success) return
      if (message.data.type === 'stencil:change') {
        tell(message.data.schema)
        return
      }
      const { workbook: file, start: schema, ...rest } = opened.current
      void file
        .arrayBuffer()
        .then((data) =>
          page.postMessage(
            { type: 'stencil:open', workbook: data, schema, ...rest },
            window.location.origin,
            [data],
          ),
        )
    }
    window.addEventListener('message', listen)
    return () => window.removeEventListener('message', listen)
  }, [])
  React.useEffect(() => {
    opened.current.theme = theme
    frame.current?.contentWindow?.postMessage(
      { type: 'stencil:theme', theme },
      window.location.origin,
    )
  }, [theme])
  React.useEffect(() => {
    // A click inside it is not a click here, so this says which pane someone works in.
    const onBlur = () => {
      if (id !== undefined && document.activeElement === frame.current)
        change?.((now) => (now.focused === id ? now : { ...now, focused: id }))
    }
    window.addEventListener('blur', onBlur)
    return () => window.removeEventListener('blur', onBlur)
  }, [id, change])
  return (
    <iframe
      ref={frame}
      src="/io/workbook-editor/index.html#embed"
      title={`${workbook.name}, to mark what phlo reads`}
      className="min-h-[60vh] w-full flex-1 border-0 bg-background @two/page:min-h-0"
    />
  )
}
