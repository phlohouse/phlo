/** Someone marks the values on a workbook, and sees beside it the tables that this gives. */
import * as React from 'react'
import { useBlocker } from '@tanstack/react-router'
import { lookAtWorkbook } from '@/lib/data/api/workbooks'
import { errorWords } from '@/lib/words'
import { Heading } from '@/components/ui/heading'
import { Notice, Said } from '@/components/ui/notice'
import { SidePanel } from '@/components/ui/side'
import { ListPad } from '@/components/ui/split'
import { LayoutFrame } from './layout-frame'
import { WorkbookProblems, WorkbookTable } from './workbook-look'
import type { WorkbookLook } from '@/lib/data/api/workbooks'
import type { Env } from '@/lib/data/types'

const pause = 500

type Seen = {
  /** What the layout said when it was looked at. */
  text: string
  look: WorkbookLook | null
  refused: string | null
}

/** Reads the workbook with what the layout says, a moment after it changed. */
function useLook(env: Env, name: string, workbook: File, text: string | null) {
  const [seen, setSeen] = React.useState<Seen | null>(null)
  React.useEffect(() => {
    if (text === null) return
    let current = true
    const timer = window.setTimeout(() => {
      const data = new FormData()
      data.set('env', env)
      data.set('layout', name)
      data.set('text', text)
      data.set('file', workbook)
      lookAtWorkbook({ data }).then(
        (answer) => {
          if (current)
            setSeen({
              text,
              look: answer.state === 'ok' ? answer.data : null,
              refused: answer.state === 'refused' ? answer.message : null,
            })
        },
        (reason: unknown) => {
          if (current)
            setSeen({ text, look: null, refused: errorWords(reason) })
        },
      )
    }, pause)
    return () => {
      current = false
      window.clearTimeout(timer)
    }
  }, [env, name, workbook, text])
  return seen
}

export type Draft = {
  text: string | null
  /** Somebody changed what it said at first. */
  changed: boolean
  /** The workbook fits what the layout says now, and gives rows. */
  fits: boolean
}

/** What the layout gives as it is now, or what to do first. */
function Reads({ marked, seen }: { marked: boolean; seen: Seen | null }) {
  const problems = seen?.look?.problems ?? []
  const tables = seen?.look?.tables ?? []
  return !marked ? (
    <ListPad className="flex flex-col gap-1.5 text-[13px] text-text-2">
      <Heading level={3} size="small">
        Mark the values
      </Heading>
      <p className="m-0">
        Press Suggest, and accept what is right. Or select a cell or a table on
        the sheet yourself, and give it a name.
      </p>
      <p className="m-0">
        Under Matched by, choose a cell that tells this form from other
        workbooks, such as its title.
      </p>
      <p className="m-0">What phlo reads then shows up here.</p>
    </ListPad>
  ) : seen?.refused ? (
    <ListPad>
      <Notice tone="warn">{seen.refused}</Notice>
    </ListPad>
  ) : problems.length ? (
    <WorkbookProblems problems={problems} />
  ) : seen ? (
    tables.map((table) => <WorkbookTable key={table.table} table={table} />)
  ) : (
    <ListPad>
      <Said>Reading the workbook…</Said>
    </ListPad>
  )
}

export function LayoutDraft({
  env,
  name,
  workbook,
  start,
  version,
  saved,
  aside,
}: {
  env: Env
  /** The name of the layout, which its tables begin with. */
  name: string
  workbook: File
  start?: string
  version?: string
  /** Read when someone leaves, who is asked first while something is not saved. */
  saved: React.RefObject<boolean>
  /** What to do with the layout, above what it gives. */
  aside: (draft: Draft) => React.ReactNode
}) {
  const [text, setText] = React.useState<string | null>(null)
  const first = React.useRef<string>(undefined)
  const seen = useLook(env, name, workbook, text)
  // The first message only says that the workbook is open.
  const [changed, setChanged] = React.useState(false)
  const unsaved = () => changed && !saved.current
  useBlocker({
    shouldBlockFn: () =>
      unsaved() &&
      !window.confirm('Leave this page? What you marked is not saved.'),
    enableBeforeUnload: unsaved,
  })
  const fresh = seen !== null && seen.text === text
  const problems = seen?.look?.problems ?? []
  const tables = seen?.look?.tables ?? []
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto @two/page:flex-row @two/page:overflow-hidden">
      <LayoutFrame
        name={name}
        workbook={workbook}
        start={start}
        version={version}
        onChange={(next) => {
          first.current ??= next
          setText(next)
          if (next !== first.current) setChanged(true)
        }}
      />
      <SidePanel
        name="workbook-layout"
        usual={400}
        aria-label="What phlo reads"
        className="gap-0 p-0 @two/page:px-0"
      >
        <ListPad className="border-b border-line py-3">
          {aside({
            text,
            changed,
            fits: fresh && tables.length > 0 && !problems.length,
          })}
        </ListPad>
        <Reads marked={changed || start !== undefined} seen={seen} />
      </SidePanel>
    </div>
  )
}
