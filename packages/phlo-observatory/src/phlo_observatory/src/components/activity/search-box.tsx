/** A search field that waits for someone to stop typing. */
import * as React from 'react'
import { Input } from '@/components/ui/input'

/** Searches once someone stops typing, so each letter is not a request. */
export function SearchBox({
  value,
  onChange,
  placeholder = 'Find a table or run',
  className = 'w-full @min-[40rem]/page:w-[220px]',
}: {
  value: string
  onChange: (value: string) => void
  placeholder?: string
  className?: string
}) {
  const [text, setText] = React.useState(value)
  const send = React.useRef(onChange)
  send.current = onChange
  React.useEffect(() => {
    if (text === value) return
    const timer = window.setTimeout(() => send.current(text.trim()), 300)
    return () => window.clearTimeout(timer)
  }, [text, value])
  return (
    <Input
      type="search"
      aria-label={placeholder}
      placeholder={placeholder}
      value={text}
      onChange={(event) => setText(event.target.value)}
      className={className}
    />
  )
}
