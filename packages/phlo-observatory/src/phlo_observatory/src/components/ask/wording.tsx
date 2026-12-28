/** Says what something is, in the place where it shows: by hand, or from a draft that someone accepts. */
import * as React from 'react'
import { Link, useRouter } from '@tanstack/react-router'
import { CheckIcon, PencilIcon, SparklesIcon, XIcon } from 'lucide-react'
import { counted, errorWords, listed } from '@/lib/words'
import { useAssistant } from '@/components/ask/assistant'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/input'
import { Notice, Said } from '@/components/ui/notice'
import type { SavedWords } from '@/lib/data/api/assistant'
import type { Drafting } from '@/lib/use-drafted-words'
import type { Wording } from '@/lib/use-wording'

/** Saves accepted descriptions, and says where they went. */
export function useSaveWords(
  { wording, saved: settle }: Pick<Drafting, 'wording' | 'saved'>,
  save: (words: Record<string, string>) => Promise<SavedWords>,
) {
  const router = useRouter()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [saved, setSaved] = React.useState<SavedWords | null>(null)
  return {
    busy,
    error,
    saved,
    save: async (words: Record<string, string>) => {
      setBusy(true)
      setError(null)
      setSaved(null)
      try {
        const done = await save(words)
        setSaved(done)
        await settle(Object.keys(words), done.change)
        for (const key of Object.keys(words)) wording.saved(key)
        await router.invalidate()
      } catch (reason) {
        setError(errorWords(reason))
      } finally {
        setBusy(false)
      }
    },
  }
}
type Saving = ReturnType<typeof useSaveWords>

/** One description, with what can be done to it. */
export function Words({
  id,
  name,
  now,
  wording,
  saving,
  canWrite,
}: {
  /** Which one it is, in the wording. */
  id: string
  /** What it is about, for people who listen to the page. */
  name: string
  now: string | null
  wording: Wording
  saving: Saving
  canWrite: boolean
}) {
  const word = wording.of(id)
  const field = React.useRef<HTMLTextAreaElement>(null)
  const editing = word?.state === 'editing'
  React.useEffect(() => {
    // Someone pressed the pencil, so they are about to write.
    if (editing) field.current?.focus()
  }, [editing])
  if (!word)
    return (
      <span className="group/words flex items-start gap-2">
        <span className="min-w-0 flex-1">
          {now || (
            <span className="text-muted-foreground">Nobody has said yet</span>
          )}
        </span>
        {canWrite ? (
          <Button
            size="icon-xs"
            variant="ghost"
            aria-label={`${now ? 'Change' : 'Write'} the description of ${name}`}
            // Where nobody has said it yet, how to say it is always in sight.
            className={cn(
              'lg:-my-0.5',
              now &&
                'lg:opacity-0 lg:group-focus-within/words:opacity-100 lg:group-hover/words:opacity-100 lg:[tr:hover_&]:opacity-100',
            )}
            onClick={() => wording.edit(id, now ?? '')}
          >
            <PencilIcon />
          </Button>
        ) : null}
      </span>
    )
  if (editing) {
    // The only one, so there is nothing else to wait for.
    const alone = wording.count === 1
    const same = word.text.trim() === (now ?? '')
    const done = () => {
      if (same) wording.discard(id)
      else if (alone) void saving.save({ [id]: word.text.trim() })
      else wording.accept(id)
    }
    return (
      <span className="flex flex-col gap-1.5 py-1">
        <Textarea
          ref={field}
          aria-label={`Description of ${name}`}
          rows={2}
          maxLength={2000}
          className="px-2.5 py-1.5 text-[13px]"
          value={word.text}
          onChange={(event) =>
            wording.write(id, event.target.value.replace(/\s*\n\s*/g, ' '))
          }
          onKeyDown={(event) => {
            if (event.key === 'Escape') wording.goBack(id)
            if (event.key !== 'Enter' || event.nativeEvent.isComposing) return
            event.preventDefault()
            if (!saving.busy) done()
          }}
        />
        <span className="flex gap-1.5">
          <Button size="xs" disabled={saving.busy} onClick={done}>
            {alone ? (saving.busy ? 'Saving…' : 'Save') : 'Accept'}
          </Button>
          <Button
            size="xs"
            variant="ghost"
            disabled={saving.busy}
            onClick={() => wording.goBack(id)}
          >
            Cancel
          </Button>
        </span>
      </span>
    )
  }
  if (word.state === 'accepted')
    return (
      <span className="flex items-start gap-2">
        <span className="min-w-0 flex-1">
          {word.text || (
            <span className="text-muted-foreground">No description</span>
          )}
        </span>
        <span className="flex shrink-0 items-center gap-1.5 text-[12.5px] text-ok-text">
          <CheckIcon className="size-3.5" aria-hidden /> Accepted
          <Button
            variant="link"
            className="text-[12.5px]"
            aria-label={`Undo accepting the description of ${name}`}
            onClick={() => wording.goBack(id)}
          >
            Undo
          </Button>
        </span>
      </span>
    )
  return (
    <span className="flex flex-wrap items-start gap-x-2 gap-y-1.5 py-0.5">
      <SparklesIcon
        aria-label="Drafted"
        className="mt-[5px] size-3.5 shrink-0 text-link"
      />
      <span className="min-w-0 flex-1 basis-40 py-0.5">
        {word.text}
        {word.unsure ? (
          <span className="block text-[12.5px] text-warn-ink">
            Not sure. {word.unsure}
          </span>
        ) : null}
      </span>
      <span className="flex shrink-0 gap-1">
        <Button
          size="xs"
          variant="outline"
          aria-label={`Accept the draft for ${name}`}
          onClick={() => wording.accept(id)}
        >
          Accept
        </Button>
        <Button
          size="icon-xs"
          variant="ghost"
          aria-label={`Change the draft for ${name}`}
          onClick={() => wording.edit(id, word.text)}
        >
          <PencilIcon />
        </Button>
        <Button
          size="icon-xs"
          variant="ghost"
          aria-label={`Discard the draft for ${name}`}
          onClick={() => wording.discard(id)}
        >
          <XIcon />
        </Button>
      </span>
    </span>
  )
}

/** Above the list: how many have no description, and the drafts for them. */
export function DraftBar({
  missing,
  drafting,
  saving,
  onDraft,
}: {
  /** Such as "9 of 12 columns have no description". Null when all have one. */
  missing: string | null
  drafting: Drafting
  saving: Saving
  onDraft: () => void
}) {
  const { ready } = useAssistant()
  const { asking, wording, round, stop } = drafting
  const { busy, trouble } = asking
  const drafts = wording.count > 0 && round !== null
  const discard = () => {
    // Those that were ready by then can still be of use.
    if (busy) stop()
    else wording.discardAll()
  }
  return (
    <>
      <SavedNote saving={saving} />
      {trouble ? <Notice tone="bad">{trouble}</Notice> : null}
      {busy || drafts ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg bg-primary-soft px-3 py-2 text-[13px] text-primary-ink">
          <SparklesIcon className="size-3.5 shrink-0" aria-hidden />
          <span className="min-w-0 flex-1 basis-56" role="status">
            {busy ? (
              `${asking.doing}…`
            ) : (
              <>
                <span className="font-medium">
                  {counted(wording.count, 'description')} drafted
                </span>{' '}
                from {listed(round?.shown ?? [], 0)}.
                {round?.shown.includes('a few rows')
                  ? ''
                  : ' No rows were read.'}
              </>
            )}
          </span>
          <Button variant="outline" onClick={discard}>
            {busy ? 'Stop' : 'Discard them'}
          </Button>
        </div>
      ) : missing && ready ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-[13px]">
          <span className="min-w-0 flex-1 text-muted-foreground">
            {missing}.
          </span>
          <Button
            variant="outline"
            onClick={() => {
              wording.discardAll()
              onDraft()
            }}
          >
            <SparklesIcon /> Draft descriptions
          </Button>
        </div>
      ) : null}
    </>
  )
}

/** Where the words went, with the way to undo them or to have them reviewed. */
export function SavedNote({
  saving: { saved, error },
}: {
  saving: Pick<Saving, 'saved' | 'error'>
}) {
  const { env } = useAssistant()
  if (error) return <Notice tone="bad">{error}</Notice>
  if (!saved) return null
  const live = saved.state === 'live'
  return (
    <Notice tone={live ? 'ok' : 'info'}>
      {live
        ? 'Saved in the project’s files. '
        : saved.state === 'waits_for_review'
          ? 'Kept as a change. It shows once someone approved it. '
          : 'Kept as a change. Someone who may put changes live has to do that. '}
      <Link
        to="/changes/$changeId"
        params={{ changeId: saved.change }}
        search={{ env }}
        className="text-link underline-offset-4 hover:underline"
      >
        {live ? 'See or undo it' : 'Open the change'}
      </Link>
    </Notice>
  )
}

/** Below the list, while there is something to save. */
export function SaveWords({
  wording,
  saving,
}: {
  wording: Wording
  saving: Saving
}) {
  const words = wording.accepted
  const count = Object.keys(words).length
  return count ? (
    <div className="sticky bottom-0 mt-auto flex shrink-0 flex-wrap items-center gap-2 border-t border-line bg-sunken px-3 py-2 text-[13px]">
      <Said as="span" tone="info" className="mr-auto">
        <span className="font-medium">{count} accepted</span>
        {wording.left ? `, ${wording.left} left to look at` : ''}
      </Said>
      <Button disabled={saving.busy} onClick={() => void saving.save(words)}>
        {saving.busy ? 'Saving…' : `Save ${counted(count, 'description')}`}
      </Button>
    </div>
  ) : null
}
