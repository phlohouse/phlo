/** Checks what setting a model up says, and what it asks the computer for. */
import { describe, expect, it } from 'vitest'
import {
  tooSmall,
  turningOff,
  usingCompany,
  usingModelHere,
} from './assistant-setup'
import type { ModelsHere } from '@/lib/data/api/assistant'

const here = {
  title: 'Ollama',
  running: false,
  in_container: false,
  program_bytes: 1e9,
  free_bytes: 100e9,
  memory_bytes: 32e9,
  suggests: 'small',
  models: [
    {
      name: 'small',
      title: 'Small',
      about: '',
      download_bytes: 5e9,
      memory_bytes: 6e9,
      here: false,
    },
  ],
} as unknown as ModelsHere

describe('a model on this computer', () => {
  it('says what it downloads, and nothing once it is here', () => {
    expect(usingModelHere(here, 'small', null).changes[0]).toMatch(
      /downloads 6.*Ollama, and the model/,
    )
    const got = {
      ...here,
      program_bytes: 0,
      models: [{ ...here.models[0], here: true }],
    }
    expect(usingModelHere(got, 'small', null).changes[0]).toMatch(
      /Nothing is downloaded/,
    )
  })

  it('names the step after it, or where the chat goes', () => {
    expect(usingModelHere(here, 'small', null).stays[1]).toMatch(/next step/)
    expect(usingModelHere(here, 'small', 'One').stays[1]).toMatch(/goes to One/)
  })

  it('needs the disk, and only warns about memory', () => {
    expect(tooSmall(here, 'small')).toEqual({ disk: null, memory: null })
    const small = { ...here, free_bytes: 5e9, memory_bytes: 8e9 }
    expect(tooSmall(small, 'small').disk).toMatch(/is free/)
    expect(tooSmall(small, 'small').memory).toMatch(/slow/)
  })
})

describe('a company', () => {
  const form = { company: 'one', key: ' the-key ', model: 'm-1' }

  it('gets the key, and no words on the page have it', () => {
    const change = usingCompany(form, 'One', true)
    expect(change.details).toEqual({
      company: 'one',
      model: 'm-1',
      only_chat: true,
      key: 'the-key',
    })
    expect(change.command).toBe('phlo assistant chat one --model m-1')
    expect(JSON.stringify({ ...change, details: null })).not.toMatch('the-key')
  })

  it('goes on with the key that the project has', () => {
    const change = usingCompany({ ...form, key: ' ' }, 'One', false)
    expect(change.details).not.toHaveProperty('key')
    expect(change.changes.join(' ')).not.toMatch(/restart/)
  })
})

it('keeps the model unless it is asked to delete it', () => {
  expect(turningOff(false).command).toBe('phlo assistant off')
  expect(turningOff(true).command).toBe('phlo assistant off --delete-model')
})
