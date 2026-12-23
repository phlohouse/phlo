/** One line of a list of past changes: how it ended, and more about it below. */
import { Dot } from '@/components/phlo/status'
import type { Tone } from '@/lib/data/types'

export function HowItWent({
  outcome: { words, more, tone },
}: {
  outcome: { words: string; more?: string | null; tone: Tone }
}) {
  return (
    <span className="flex items-baseline gap-2">
      <Dot tone={tone} />
      <span className="min-w-0">
        {words}
        {more ? (
          <span className="block text-[12.5px] [overflow-wrap:anywhere] whitespace-pre-line text-muted-foreground">
            {more}
          </span>
        ) : null}
      </span>
    </span>
  )
}
