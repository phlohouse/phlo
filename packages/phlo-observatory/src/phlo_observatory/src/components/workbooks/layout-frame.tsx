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
  z.object({
    type: z.literal('stencil:workbook'),
    filename: z.string(),
    workbook: z.instanceof(ArrayBuffer),
  }),
  z.object({
    type: z.literal('stencil:state'),
    canUndo: z.boolean(),
    advanced: z.boolean(),
    selected: z
      .object({ name: z.string(), column: z.string().nullable() })
      .nullable(),
  }),
])

/** What the buttons around the sheet show, and what someone is changing on it. */
export type EditorState = Omit<
  Extract<z.infer<typeof said>, { type: 'stencil:state' }>,
  'type'
>

/** What the page around it can ask of the editor. */
export type EditorHandle = {
  undo: () => void
  advanced: (open: boolean) => void
  /** Goes to a value, or to one column of a table. */
  show: (name: string, column?: string) => void
}

/**
 * Shows a workbook with a name on each value that phlo reads. `onChange` gets the layout as text,
 * once when it is open and then after every edit, and the kind of the form that the sheet shows.
 */
export function LayoutFrame({
  ref,
  name,
  workbook,
  start,
  onChange,
  onWorkbook,
  onState,
}: {
  ref: React.Ref<EditorHandle>
  /** What a new layout is called. */
  name: string
  workbook: File
  /** What the layout says so far. Nothing for a new one. */
  start?: string
  onChange: (text: string, kind?: string) => void
  /** Someone opened a workbook of their own on the sheet, for another kind of the form. */
  onWorkbook: (workbook: File) => void
  onState: (state: EditorState) => void
}) {
  const frame = React.useRef<HTMLIFrameElement>(null)
  const { theme } = useTheme()
  const id = usePane()?.id
  const change = usePanes()?.change
  // The frame keeps what someone marked, so it is opened once, with what was true then.
  const opened = React.useRef({ name, workbook, start, theme })
  const tell = React.useEffectEvent(onChange)
  const tellWorkbook = React.useEffectEvent(onWorkbook)
  const tellState = React.useEffectEvent(onState)
  React.useImperativeHandle(ref, () => {
    const ask = (message: { type: string; [key: string]: unknown }) =>
      frame.current?.contentWindow?.postMessage(message, window.location.origin)
    return {
      undo: () => ask({ type: 'stencil:undo' }),
      advanced: (open) => ask({ type: 'stencil:advanced', open }),
      show: (mark, column) => ask({ type: 'stencil:show', name: mark, column }),
    }
  }, [])
  React.useEffect(() => {
    const listen = (event: MessageEvent) => {
      const page = frame.current?.contentWindow
      if (!page || event.source !== page) return
      if (event.origin !== window.location.origin) return
      const message = said.safeParse(event.data)
      if (!message.success) return
      if (message.data.type === 'stencil:change') {
        tell(message.data.schema, message.data.version)
        return
      }
      if (message.data.type === 'stencil:workbook') {
        const { workbook: data, filename } = message.data
        tellWorkbook(new File([data], filename))
        return
      }
      if (message.data.type === 'stencil:state') {
        const { type: _, ...state } = message.data
        tellState(state)
        return
      }
      const { workbook: file, start: schema, ...rest } = opened.current
      void file.arrayBuffer().then((data) =>
        page.postMessage(
          {
            type: 'stencil:open',
            app: 'phlo',
            workbook: data,
            schema,
            ...rest,
          },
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
