/** Home of a lakehouse with nothing in it: the ways to begin, and what comes after. */
import * as React from 'react'
import { Link, useNavigate } from '@tanstack/react-router'
import { FileUpIcon, FlaskConicalIcon, PlugIcon } from 'lucide-react'
import { keepSampleOrders } from '@/lib/data/api/file-tables'
import { retainCsvUpload } from '@/lib/data/api/uploads'
import { cn } from '@/lib/utils'
import { PageTitle } from '@/components/activity/panel'
import { Button, buttonVariants } from '@/components/ui/button'
import { Heading } from '@/components/ui/heading'
import { FactGrid } from '@/components/ui/facts'
import { Notice } from '@/components/ui/notice'
import { errorWords } from '@/lib/words'
import { PickFile } from './pick-file'
import type { LucideIcon } from 'lucide-react'
import type { Env } from '@/lib/data/types'

function Way({
  Icon,
  tone,
  title,
  says,
  first = false,
  children,
}: {
  Icon: LucideIcon
  tone: string
  title: string
  says: string
  first?: boolean
  children: React.ReactNode
}) {
  return (
    <section
      className={cn(
        'flex flex-col items-start gap-2 rounded-xl border p-5',
        first ? 'border-primary ring-1 ring-primary' : 'border-border-card',
      )}
    >
      <span
        aria-hidden
        className={cn(
          'inline-flex size-9 items-center justify-center rounded-lg',
          tone,
        )}
      >
        <Icon className="size-4" />
      </span>
      <Heading level={3} className="pt-1">
        {title}
      </Heading>
      <p className="m-0 pb-1.5 text-[13px] leading-normal text-text-2">
        {says}
      </p>
      <div className="mt-auto">{children}</div>
    </section>
  )
}

/** Hands a file to phlo and opens the page that asks about it. */
export function useNewFile(env: Env) {
  const navigate = useNavigate()
  const [busy, setBusy] = React.useState<'file' | 'sample' | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const open = async (
    kind: 'file' | 'sample',
    keep: () => Promise<{ upload_id: string }>,
  ) => {
    setBusy(kind)
    setError(null)
    try {
      const { upload_id: upload } = await keep()
      await navigate({ to: '/file-tables/new', search: { env, upload } })
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      setBusy(null)
    }
  }
  return {
    busy,
    error,
    setError,
    file: (file: File) => {
      const data = new FormData()
      data.set('env', env)
      data.set('file', file)
      return open('file', () => retainCsvUpload({ data }))
    },
    sample: () => open('sample', () => keepSampleOrders({ data: { env } })),
  }
}

const journey = [
  {
    title: 'Load some data',
    says: 'It lands in a table you can open and scroll through.',
  },
  {
    title: 'Check it looks right',
    says: 'Say what must be true, like “amount is never below 0”.',
  },
  {
    title: 'Ask it something',
    says: 'Write a query, or start from one phlo suggests.',
  },
  {
    title: 'Keep it up to date',
    says: 'Choose how often phlo looks for new data.',
  },
]

const glossary = [
  ['Source', 'Where data comes from: a file, a database, an app.'],
  ['Table', 'Rows and columns you can query.'],
  ['Run', 'One go at loading or building a table.'],
  ['Model', 'A saved query that builds a table from other tables.'],
]

export function Start({
  env,
  sources = true,
  files = true,
}: {
  env: Env
  /** Whether a package can make a table of a file. */
  files?: boolean
  /** Offer the other sources too. */
  sources?: boolean
}) {
  const start = useNewFile(env)
  return (
    <div className="flex flex-col gap-8">
      {sources ? (
        <PageTitle title="Your lakehouse is ready. Put something in it.">
          {files ? 'Pick any one of these to begin. ' : ''}Everything you do
          here can be undone.
        </PageTitle>
      ) : (
        <PageTitle title="Make a table from a file">
          phlo shows you what it read before it saves anything. You can take the
          table back afterwards.
        </PageTitle>
      )}
      <div
        className={cn(
          'grid gap-3.5',
          sources && files
            ? '@two/page:grid-cols-3'
            : '@min-[40rem]/page:grid-cols-2',
        )}
      >
        {files ? (
          <Way
            first
            Icon={FileUpIcon}
            tone="bg-info-soft text-info"
            title="Upload a file"
            says="A CSV from your computer becomes a table. phlo works out the columns and shows you before it saves."
          >
            <PickFile
              disabled={start.busy !== null}
              onProblem={start.setError}
              onPick={(file) => void start.file(file)}
            >
              {start.busy === 'file' ? 'Reading it…' : 'Choose a file'}
            </PickFile>
          </Way>
        ) : null}
        {sources ? (
          <Way
            first={!files}
            Icon={PlugIcon}
            tone="bg-ok-soft text-ok-text"
            title="Connect a source"
            says="A database, an app or a folder of files. phlo keeps the table up to date for you."
          >
            <Link
              to="/sources"
              search={{ env, tab: 'add' }}
              className={buttonVariants({ variant: 'outline' })}
            >
              See the sources
            </Link>
          </Way>
        ) : null}
        {files ? (
          <Way
            Icon={FlaskConicalIcon}
            tone="bg-branch-soft text-branch"
            title="Try it with sample orders"
            says="200 made-up shop orders, with one mistake waiting so you can practise fixing it."
          >
            <Button
              variant="outline"
              disabled={start.busy !== null}
              onClick={() => void start.sample()}
            >
              {start.busy === 'sample' ? 'Getting them…' : 'Load the sample'}
            </Button>
          </Way>
        ) : null}
      </div>
      <Notice tone="bad">{start.error}</Notice>
      <section className="flex flex-col gap-4">
        <Heading level={3}>From a file to an answer</Heading>
        <ol className="m-0 grid list-none gap-5 p-0 @min-[40rem]/page:grid-cols-2 @two/page:grid-cols-4">
          {journey.map(({ title, says }, index) => (
            <li key={title} className="flex flex-col gap-1 text-[13px]">
              <span
                aria-hidden
                className={cn(
                  'mb-1 inline-flex size-6 items-center justify-center rounded-full text-xs',
                  index
                    ? 'border border-border-strong text-text-2'
                    : 'bg-primary text-primary-foreground',
                )}
              >
                {index + 1}
              </span>
              <span className="font-medium">{title}</span>
              <span className="leading-normal text-text-3">{says}</span>
            </li>
          ))}
        </ol>
      </section>
      <section className="flex flex-col gap-3.5 rounded-xl bg-sunken p-5">
        <Heading level={3}>Words you’ll see</Heading>
        <FactGrid
          className="@min-[40rem]/page:grid-cols-2 @two/page:grid-cols-4"
          items={glossary.map(([word, meaning]) => [word, meaning] as const)}
        />
      </section>
    </div>
  )
}
