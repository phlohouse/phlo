/** Every file and run that loaded a table from a source. */
import * as React from 'react'
import { DownloadIcon } from 'lucide-react'
import { getLoads } from '@/lib/data/api/loads'
import { useTimeZone } from '@/lib/time'
import { counted, number } from '@/lib/words'
import { SearchBox } from '@/components/activity/search-box'
import { Button } from '@/components/ui/button'
import { Fold } from '@/components/ui/fold'
import { Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import { ListPad, Split, usePicked } from '@/components/ui/split'
import { LoadPane, LoadRows, loadState } from './load-list'
import type { LoadObservation, LoadsPage } from '@/lib/data/api/loads'

function exportObservations(
  data: LoadsPage,
  items: Array<LoadObservation>,
  pages: number,
) {
  const url = URL.createObjectURL(
    new Blob(
      [
        JSON.stringify(
          { ...data, items, scope: 'filtered_loaded_pages', pages },
          null,
          2,
        ),
      ],
      {
        type: 'application/json',
      },
    ),
  )
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `phlo-load-observations-${data.env}.json`
  anchor.click()
  URL.revokeObjectURL(url)
}

export function LoadsInventory({ data }: { data: LoadsPage }) {
  return (
    <PagedLoadsInventory
      key={JSON.stringify([data.env, data.observed_at])}
      initial={data}
    />
  )
}

function PagedLoadsInventory({ initial }: { initial: LoadsPage }) {
  const [data, setData] = React.useState(initial)
  const [pages, setPages] = React.useState(1)
  const [loading, setLoading] = React.useState(false)
  const [error, setError] = React.useState('')
  const [status, setStatus] = React.useState('')
  const [source, setSource] = React.useState('')
  const [search, setSearch] = React.useState('')
  const [pick, setPick] = React.useState<string>()
  const zone = useTimeZone()
  const items = data.items.filter(
    (item) =>
      (!status || item.status === status) &&
      (!source || item.source === source) &&
      [item.name, item.upload_filename, item.relation, item.run_id, item.ref]
        .join(' ')
        .toLowerCase()
        .includes(search.toLowerCase()),
  )
  const picking = usePicked(items, ({ id }) => id, pick, setPick)
  const statuses = [...new Set(data.items.map((item) => item.status))].sort()
  const sources = [...new Set(data.items.map((item) => item.source))].sort()
  async function more() {
    if (loading || !data.next_cursor) return
    setLoading(true)
    setError('')
    try {
      const page = await getLoads({
        data: { env: data.env, after: data.next_cursor },
      })
      setData((current) => ({
        ...page,
        items: [
          ...current.items,
          ...page.items.filter(
            (item) =>
              !current.items.some((existing) => existing.id === item.id),
          ),
        ],
        truncated: current.truncated || page.truncated,
        limitations: [
          ...new Set([...current.limitations, ...page.limitations]),
        ],
      }))
      setPages((count) => count + 1)
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : 'phlo could not read more loads.',
      )
    } finally {
      setLoading(false)
    }
  }
  const now = data.observed_at
  return (
    <Split
      name="loads"
      side="detail"
      picked={pick !== undefined && picking.row !== undefined}
      list={
        <>
          <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-line px-3 py-1.5">
            <SearchBox
              value={search}
              placeholder="Find a file, table or run"
              onChange={(words) => {
                setSearch(words)
                setPick(undefined)
              }}
              className="w-full min-w-40 @min-[40rem]/page:flex-1"
            />
            <Select
              aria-label="Source"
              className="w-[158px]"
              value={source}
              onValueChange={(next) => {
                setSource(next)
                setPick(undefined)
              }}
              options={[
                { value: '', label: 'Every source' },
                ...sources.map((value) => ({ value, label: value })),
              ]}
            />
            <Select
              aria-label="How it went"
              className="w-[142px]"
              value={status}
              onValueChange={(next) => {
                setStatus(next)
                setPick(undefined)
              }}
              options={[
                { value: '', label: 'However it went' },
                ...statuses.map((value) => ({
                  value,
                  label: loadState(value),
                })),
              ]}
            />
            <Button
              variant="outline"
              size="icon"
              aria-label="Save this list as a file"
              title="Save this list as a file"
              onClick={() => exportObservations(data, items, pages)}
            >
              <DownloadIcon />
            </Button>
          </div>
          <LoadRows
            rows={items}
            zone={zone}
            now={now}
            picked={picking.id}
            onPick={setPick}
          />
          {data.next_cursor ? (
            <Button
              variant="more"
              disabled={loading}
              onClick={() => void more()}
            >
              {loading ? 'Reading…' : error ? 'Try again' : 'Show older loads'}
            </Button>
          ) : null}
          <ListPad className="flex flex-col gap-1">
            {error ? <Said tone="bad">{error}</Said> : null}
            <Said>
              {items.length === data.items.length
                ? `${counted(items.length, 'load')}.`
                : `${number(items.length)} of ${counted(data.items.length, 'load')}.`}
              {data.next_cursor
                ? ' There are older ones. Searching looks only at those shown so far.'
                : ''}
            </Said>
            <Fold title="How to read this list">
              <ul className="m-0 list-disc space-y-1 pl-4">
                {data.limitations.map((text) => (
                  <li key={text}>{text}</li>
                ))}
              </ul>
            </Fold>
          </ListPad>
        </>
      }
      detail={
        picking.row ? (
          <LoadPane
            key={picking.row.id}
            env={data.env}
            item={picking.row}
            zone={zone}
            now={now}
            previous={picking.previous}
            next={picking.next}
            onBack={() => setPick(undefined)}
          />
        ) : undefined
      }
    />
  )
}
