/** Descriptions that someone is going over: drafted ones to accept, and ones written by hand. */
import * as React from 'react'

export type Draft = { text: string; unsure: string }
export type Word = Draft & {
  state: 'draft' | 'editing' | 'accepted'
  /** What it goes back to, or null for what is saved now. */
  back: Omit<Word, 'back'> | null
}
type Words = Record<string, Word>

const drop = (words: Words, key: string) =>
  Object.fromEntries(Object.entries(words).filter(([one]) => one !== key))

export type Wording = ReturnType<typeof useWording>

/** Keeps them by a key, such as a column's name, until they are saved or discarded. */
export function useWording(
  /** Someone does not want these drafts. */
  onDropped?: (keys: Array<string>) => void,
) {
  const [words, setWords] = React.useState<Words>({})
  // An answer comes in parts, and what was discarded from it must not come back.
  const offered = React.useRef(new Set<string>())
  const set = (key: string, change: (word: Word) => Word | null) =>
    setWords((all) => {
      if (!(key in all)) return all
      const next = change(all[key])
      return next ? { ...all, [key]: next } : drop(all, key)
    })
  const goBack = (key: string) =>
    set(key, ({ back }) => back && { ...back, back: null })

  const offer = React.useCallback((drafts: Record<string, Draft>) => {
    const fresh = Object.entries(drafts).filter(
      ([key]) => !offered.current.has(key),
    )
    if (!fresh.length) return
    for (const [key] of fresh) offered.current.add(key)
    setWords((all) => ({
      ...Object.fromEntries(
        fresh.map(([key, draft]) => [
          key,
          { ...draft, state: 'draft' as const, back: null },
        ]),
      ),
      // What someone is writing already wins.
      ...all,
    }))
  }, [])
  const all = Object.entries(words)
  const accepted = Object.fromEntries(
    all
      .filter(([, word]) => word.state === 'accepted')
      .map(([key, word]) => [key, word.text.trim()]),
  )
  const dropped = (keys: Array<string>) => {
    const drafts = keys.filter(
      (key) => key in words && offered.current.has(key),
    )
    if (drafts.length) onDropped?.(drafts)
  }
  return {
    of: (key: string): Word | undefined => words[key],
    offer,
    discardAll: () => {
      dropped(Object.keys(words))
      offered.current.clear()
      setWords({})
    },
    discard: (key: string) => {
      dropped([key])
      set(key, () => null)
    },
    /** It is saved, so there is nothing left to go over. */
    saved: (key: string) => set(key, () => null),
    /** Opens it for changes, starting from the draft or from what it says now. */
    edit: (key: string, now: string) =>
      setWords((before) => ({
        ...before,
        [key]: {
          text: before[key]?.text ?? now,
          unsure: before[key]?.unsure ?? '',
          state: 'editing',
          back: before[key] ? { ...before[key] } : null,
        },
      })),
    write: (key: string, text: string) =>
      set(key, (word) => ({ ...word, text })),
    accept: (key: string) =>
      set(key, ({ text, unsure, state, back }) => ({
        text,
        unsure,
        state: 'accepted',
        // The way back from an edit is to before the edit.
        back: state === 'editing' ? back : { text, unsure, state },
      })),
    goBack,
    accepted,
    count: all.length,
    /** Drafted, and nobody looked at them yet. */
    left: all.filter(([, word]) => word.state !== 'accepted').length,
  }
}
