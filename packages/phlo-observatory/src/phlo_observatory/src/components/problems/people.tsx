/** The people around a problem, by name and by face. */
import { MessageSquareTextIcon } from 'lucide-react'
import { Avatar } from '@/components/ui/avatar'
import type { Person } from '@/lib/data/api/problems'

/** "Maya Lin" and "maya.lin@acme.example" are both ML. */
export function initialsOf(name: string) {
  const words = name
    .replace(/@.*$/, '')
    .split(/[\s._-]+/)
    .filter(Boolean)
  const letters = [words.at(0), words.length > 1 ? words.at(-1) : undefined]
  return letters.map((word) => word?.charAt(0).toUpperCase() ?? '').join('')
}

export const nameOf = ({ name, you }: Person) => (you ? 'You' : name)

/** The same inside a sentence. */
export const nameInside = ({ name, you }: Person) => (you ? 'you' : name)

export const Face = ({
  who,
  over = false,
}: {
  who: Person
  over?: boolean
}) => (
  <Avatar
    initials={initialsOf(who.name)}
    tone={who.you ? 'dark' : 'teal'}
    title={`${nameOf(who)} ${over ? (who.you ? 'were' : 'was') : who.you ? 'are' : 'is'} on it`}
  />
)

/** What stands before a problem that a person reported. */
export const ReportMark = () => (
  <MessageSquareTextIcon
    aria-label="Reported by a person"
    className="size-3.5 text-warn"
  />
)
