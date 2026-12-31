/** What the app knows: six thousand harvests, and what someone adds, which stays in this browser. */
import * as React from 'react'
import type { Mark, MarkTone } from '@phlohouse/ui'

export type Bed = {
  id: string
  name: string
  tone: MarkTone
  says: string
  watered: string
  marks: Array<Mark>
  plants: Array<{ plant: string; rows: number; sown: string }>
}

const days = (pattern: string): Array<Mark> =>
  [...pattern].map((day) =>
    day === 'x'
      ? { tone: 'bad', says: 'Dry' }
      : day === 'w'
        ? { tone: 'warn', says: 'Watered late' }
        : { tone: 'ok', says: 'Watered' },
  )

export const beds: Array<Bed> = [
  {
    id: 'south',
    name: 'South bed',
    tone: 'bad',
    says: 'Dry for two days. The tomatoes come first.',
    watered: '2 days',
    marks: days('ooooowooxx'),
    plants: [
      { plant: 'Tomatoes', rows: 4, sown: '12 Mar' },
      { plant: 'Basil', rows: 1, sown: '2 Apr' },
    ],
  },
  {
    id: 'north',
    name: 'North bed',
    tone: 'ok',
    says: 'Watered this morning.',
    watered: '3 h',
    marks: days('oooooooooo'),
    plants: [
      { plant: 'Kale', rows: 6, sown: '20 Feb' },
      { plant: 'Leeks', rows: 3, sown: '1 Mar' },
      { plant: 'Chard', rows: 2, sown: '9 Mar' },
    ],
  },
  {
    id: 'glasshouse',
    name: 'Glasshouse',
    tone: 'warn',
    says: 'Warm: 31 °C at noon.',
    watered: '9 h',
    marks: days('owoowooooo'),
    plants: [{ plant: 'Cucumbers', rows: 2, sown: '28 Mar' }],
  },
]

export type Harvest = {
  id: number
  day: string
  plant: string
  bed: string
  kilos: number
  who: string
  note: string
}

export const plants = beds.flatMap((bed) =>
  bed.plants.map(({ plant }) => ({ plant, bed: bed.name })),
)
const people = ['Sam Field', 'Ada Moss', 'Lin Hedge']
const notes = ['', '', '', 'Some slug damage', 'Gave half to next door']

/** The same six thousand each time, newest first. */
const past: Array<Harvest> = Array.from({ length: 6000 }, (_, index) => {
  const roll = (index * 7919) % 6007
  return {
    id: 6000 - index,
    day: new Date(Date.UTC(2026, 8, 30) - index * 21_600_000)
      .toISOString()
      .slice(0, 10),
    ...plants[roll % plants.length],
    kilos: 0.2 + (roll % 48) / 10,
    who: people[roll % people.length],
    note: notes[roll % notes.length],
  }
})

export type Settings = {
  name: string
  units: 'metric' | 'imperial'
  tools: string
  remind: boolean
  frost: boolean
}
type Kept = { added: Array<Harvest>; settings: Settings }

const KEY = 'allotment'
const fresh: Kept = {
  added: [],
  settings: {
    name: 'Allotment',
    units: 'metric',
    tools: 'home',
    remind: true,
    frost: true,
  },
}

let kept = fresh
if (typeof window !== 'undefined')
  kept = { ...fresh, ...JSON.parse(localStorage.getItem(KEY) ?? '{}') }
const listeners = new Set<() => void>()
function keep(next: Partial<Kept>) {
  kept = { ...kept, ...next }
  localStorage.setItem(KEY, JSON.stringify(kept))
  for (const tell of listeners) tell()
}
const listen = (tell: () => void) => {
  listeners.add(tell)
  return () => void listeners.delete(tell)
}
const useKept = () =>
  React.useSyncExternalStore(
    listen,
    () => kept,
    () => fresh,
  )

export function useHarvests() {
  const { added } = useKept()
  return React.useMemo(() => [...added, ...past], [added])
}
export const useSettings = () => useKept().settings
export const saveSettings = (settings: Settings) => keep({ settings })
export const addHarvest = (harvest: Omit<Harvest, 'id' | 'bed'>) =>
  keep({
    added: [
      {
        ...harvest,
        id: past.length + kept.added.length + 1,
        bed: plants.find(({ plant }) => plant === harvest.plant)?.bed ?? '',
      },
      ...kept.added,
    ],
  })

/** In the unit that someone picked. */
export const weight = (kilos: number, units: Settings['units']) =>
  units === 'metric'
    ? `${kilos.toFixed(1)} kg`
    : `${(kilos * 2.20462).toFixed(1)} lb`
