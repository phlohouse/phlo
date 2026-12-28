/** Shows the page of a report, which someone else may have written, where it can do little. */
import * as React from 'react'
import { usePane, usePanes } from '@/lib/panes/context'
import { cn } from '@/lib/utils'

/**
 * The page holds its own data and scripts. Without `allow-same-origin` it reaches
 * neither Observatory nor who is signed in, and its links open in a tab of their own.
 */
export function ReportFrame({
  title,
  html,
  className,
}: {
  title: string
  html: string
  className?: string
}) {
  const frame = React.useRef<HTMLIFrameElement>(null)
  const id = usePane()?.id
  const change = usePanes()?.change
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
      srcDoc={html}
      title={title}
      sandbox="allow-scripts allow-downloads allow-popups allow-popups-to-escape-sandbox"
      referrerPolicy="no-referrer"
      className={cn('min-h-0 w-full flex-1 border-0 bg-background', className)}
    />
  )
}
