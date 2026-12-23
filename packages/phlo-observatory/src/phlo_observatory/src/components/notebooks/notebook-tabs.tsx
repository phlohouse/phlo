/** A strip of open notebooks. Switching keeps each one's unsaved edits and results. */
import * as React from 'react'
import { Link, useNavigate } from '@tanstack/react-router'
import { XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  dirtyPaths,
  dropDraft,
  readTabs,
  subscribeTabs,
  writeTabs,
} from '@/lib/notebook-tabs'
import { cn } from '@/lib/utils'

function fileName(path: string) {
  return (path.split('/').at(-1) ?? path).replace(/\.ipynb$/, '')
}

function useTabs(env: string) {
  const snapshot = React.useRef({
    key: '',
    tabs: [] as Array<string>,
    dirty: [] as Array<string>,
  })
  const read = React.useCallback(() => {
    const tabs = readTabs(env)
    const dirty = dirtyPaths(env)
    const key = `${tabs.join('\n')}\u0000${dirty.join('\n')}`
    if (key !== snapshot.current.key) snapshot.current = { key, tabs, dirty }
    return snapshot.current
  }, [env])
  const server = React.useRef({
    key: '',
    tabs: [] as Array<string>,
    dirty: [] as Array<string>,
  })
  return React.useSyncExternalStore(subscribeTabs, read, () => server.current)
}

export function NotebookTabs({
  env,
  active,
  known,
}: {
  env: string
  active: string
  /** Notebooks that still exist, so a deleted one drops out */
  known: ReadonlyArray<string>
}) {
  const { tabs, dirty } = useTabs(env)
  const navigate = useNavigate()
  const shown = tabs.filter((path) => path === active || known.includes(path))
  const close = (path: string) => {
    if (
      dirty.includes(path) &&
      !window.confirm(`Close ${fileName(path)} without saving your changes?`)
    )
      return
    dropDraft(env, path)
    const rest = shown.filter((item) => item !== path)
    writeTabs(env, rest)
    if (path === active && rest.length)
      void navigate({ to: '/notebooks', search: { env, path: rest.at(-1) } })
  }
  return (
    <nav
      aria-label="Open notebooks"
      className="flex min-w-0 gap-1 overflow-x-auto [scrollbar-width:none]"
    >
      {(shown.includes(active) ? shown : [...shown, active]).map((path) => {
        const current = path === active
        return (
          <div
            key={path}
            className={cn(
              'flex h-9 max-w-[220px] shrink-0 items-center rounded-md border text-[13px] lg:h-[30px]',
              current
                ? 'border-border bg-soft text-foreground'
                : 'border-transparent text-text-3 hover:bg-soft',
            )}
          >
            <Link
              to="/notebooks"
              search={{ env, path }}
              aria-current={current ? 'page' : undefined}
              title={path}
              className="flex min-w-0 items-center gap-1.5 px-3 text-inherit no-underline"
            >
              <span className="truncate">{fileName(path)}</span>
              {dirty.includes(path) ? (
                <span aria-label="Has changes that are not saved">•</span>
              ) : null}
            </Link>
            {shown.length > 1 ? (
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label={`Close ${fileName(path)}`}
                onClick={() => close(path)}
                className="mr-1 -ml-2"
              >
                <XIcon className="size-3" />
              </Button>
            ) : null}
          </div>
        )
      })}
    </nav>
  )
}
