/** What setting up the models of Ask phlo does, in words, and what to ask the computer for. */
import { size } from '@/lib/table-facts'
import type { HostChange } from '@/components/host/change-dialog'
import type { Company, ModelsHere } from '@/lib/data/api/assistant'

/** What the rest of the computer needs beside a model. */
const spareMemory = 4e9

const rowsStay = 'Rows, errors and logs stay out of it until you allow them.'
const goesOut = (title: string) =>
  `What people ask goes to ${title}, with the names, types and descriptions of tables and columns. ${title} charges for each question.`
const keyKept = 'The key is kept with the project’s passwords.'
const restarts =
  'Services that read the key restart, which takes about half a minute.'

export const modelHere = (here: ModelsHere, name: string) =>
  here.models.find((model) => model.name === name) ?? here.models[0]

/** What still has to come from the internet. */
export function toDownload(here: ModelsHere, name: string) {
  const model = modelHere(here, name)
  return here.program_bytes + (model.here ? 0 : model.download_bytes)
}

/** Why this computer may be too small for it. The disk stops it, and memory only slows it. */
export function tooSmall(here: ModelsHere, name: string) {
  const needed = toDownload(here, name) * 1.1
  const { memory_bytes, title } = modelHere(here, name)
  return {
    disk:
      here.free_bytes !== null && here.free_bytes < needed
        ? `This needs ${size(needed)} of disk space, and ${size(here.free_bytes)} is free.`
        : null,
    memory:
      here.memory_bytes !== null &&
      here.memory_bytes < memory_bytes + spareMemory
        ? `${title} takes ${size(memory_bytes)} of memory while it answers, and this computer has ${size(here.memory_bytes)}. It will be slow, or not start.`
        : null,
  }
}

export function usingModelHere(
  here: ModelsHere,
  name: string,
  chatAt: string | null,
): HostChange {
  const model = modelHere(here, name)
  const download = toDownload(here, name)
  return {
    kind: 'assistant.use.here',
    details: { model: model.name },
    title: 'Set up Ask phlo',
    changes: [
      download
        ? `phlo downloads ${size(download)}${here.program_bytes ? `: ${here.title}, and the model` : ''}. It goes on where it stopped if it breaks off.`
        : 'Nothing is downloaded: the model is here already.',
      ...(here.running
        ? []
        : [
            `${here.title} runs the model, as one of the project’s services${here.in_container ? ', in a container that phlo gets first' : ''}.`,
          ]),
      'It answers a question first. If it can’t, the settings stay as they are.',
      'Then people can have it write SQL, descriptions, models and metrics.',
    ],
    stays: [
      'Everything it is asked stays on this computer.',
      chatAt
        ? `The chat, which goes to ${chatAt}.`
        : 'There is no chat yet. That needs a company’s model, and is the next step if you want it.',
    ],
    command: `phlo assistant use here --model ${model.name}`,
    action: 'Set it up',
    doing: download ? 'Getting the model and trying it' : 'Trying the model',
    done: 'It works. You see its buttons in Query, on tables and in Build.',
  }
}

export type CompanyForm = { company: string; key: string; model: string }

export const usingCompany = (
  { company, key, model }: CompanyForm,
  title: string,
  onlyChat: boolean,
): HostChange => ({
  kind: 'assistant.use.company',
  details: {
    company,
    model,
    only_chat: onlyChat,
    ...(key.trim() ? { key: key.trim() } : {}),
  },
  title: onlyChat ? 'Set up the chat' : 'Set up Ask phlo',
  changes: [
    goesOut(title),
    'It answers a question first. If it can’t, nothing changes.',
    ...(key.trim() ? [`${keyKept} ${restarts}`] : []),
  ],
  stays: [
    rowsStay,
    ...(onlyChat ? ['Who writes SQL and drafts.'] : []),
    'It changes nothing by itself: people look at what it writes first.',
  ],
  command: `phlo assistant ${onlyChat ? 'chat' : 'use'} ${company}${model ? ` --model ${model}` : ''}`,
  action: onlyChat ? 'Set up the chat' : 'Set it up',
  doing: `Trying ${model || title}`,
  done: onlyChat
    ? 'The chat works. It is under “Ask phlo” in the menu.'
    : 'It works. The chat is under “Ask phlo” in the menu.',
})

export const havingNoChat: HostChange = {
  kind: 'assistant.chat.none',
  details: {},
  title: 'Have no chat',
  changes: [
    'Nobody can ask in the chat any more.',
    `phlo forgets the key of the chat. It still works where you made it, so cancel it there too. ${restarts}`,
  ],
  stays: ['Who writes SQL and drafts.'],
  command: 'phlo assistant chat none',
  action: 'Have no chat',
  doing: 'Taking the chat away',
  done: 'There is no chat now.',
}

export const turningOff = (deleteModel: boolean): HostChange => ({
  kind: 'assistant.off',
  details: { delete_model: deleteModel },
  title: 'Turn Ask phlo off',
  changes: [
    'Its buttons and the chat go away for everyone, and nothing is asked any more.',
    deleteModel
      ? 'The model is deleted from this computer. Turning it on again downloads it again.'
      : 'If phlo runs a model server for it, that stops.',
  ],
  stays: ['What it wrote, the chats, and its keys and settings.'],
  command: `phlo assistant off${deleteModel ? ' --delete-model' : ''}`,
  action: 'Turn it off',
  doing: 'Turning it off',
  done: 'Ask phlo is off.',
})

export const companyOf = (companies: Array<Company>, name: string) =>
  companies.find((company) => company.name === name) ?? null
