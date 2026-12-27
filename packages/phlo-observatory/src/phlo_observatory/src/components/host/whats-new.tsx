/** What is new in the phlo that an upgrade brings, from its release notes. */
import * as React from 'react'
import { Heading } from '@/components/ui/heading'
import { Block } from '@/components/ui/split'
import { newest } from '@/lib/upgrades'
import { counted } from '@/lib/words'
import type { ReleaseNote, WhatsNew } from '@/lib/data/api/upgrades'

export function WhatsNewBlock({ notes }: { notes: WhatsNew }) {
  const { sections, problem, link, left_out: leftOut } = notes
  return (
    <Block
      title="What’s new in phlo"
      aside={
        link ? (
          <a href={link} target="_blank" rel="noreferrer">
            Every change on GitHub
          </a>
        ) : undefined
      }
    >
      <div className="flex flex-col gap-3">
        {problem ? <p className="m-0 text-text-2">{problem}</p> : null}
        {!problem && !sections.length ? (
          <p className="m-0 text-text-2">
            The release notes have nothing new about this project’s tools.
          </p>
        ) : null}
        {sections.map(({ name, count, notes: shown }) => (
          <section key={name} className="flex flex-col gap-1">
            <Heading level={4} size="label">
              {newest[name]} ({count})
            </Heading>
            {/* As many columns as there is room for, so that no line gets too long to read. */}
            <ul className="m-0 columns-[60ch] list-disc gap-x-8 pl-4 leading-normal [overflow-wrap:anywhere] *:mb-1 *:break-inside-avoid">
              {shown.map((note) => (
                <Note key={`${note.about.join()} ${note.text}`} note={note} />
              ))}
            </ul>
            {count > shown.length ? (
              <p className="m-0 pl-4 text-muted-foreground">
                And {counted(count - shown.length, 'other')}.
              </p>
            ) : null}
          </section>
        ))}
        {leftOut ? (
          <p className="m-0 text-[12.5px] text-muted-foreground">
            {counted(leftOut, 'note')} left out: about tools that this project
            does not have, or about how phlo is made.
          </p>
        ) : null}
      </div>
    </Block>
  )
}

function Note({ note: { about, text } }: { note: ReleaseNote }) {
  return (
    <li>
      {about.length ? (
        <span className="text-muted-foreground">{about.join(', ')}: </span>
      ) : null}
      <Marked text={text} />
    </li>
  )
}

/** The notes are Markdown, and use only its code and bold. */
function Marked({ text }: { text: string }) {
  return text.split(/(`[^`]+`|\*\*[^*]+\*\*)/).map((part, at) =>
    at % 2 === 0 ? (
      <React.Fragment key={at}>{part}</React.Fragment>
    ) : part.startsWith('`') ? (
      <code key={at} className="font-mono text-[12px]">
        {part.slice(1, -1)}
      </code>
    ) : (
      <strong key={at}>{part.slice(2, -2)}</strong>
    ),
  )
}
