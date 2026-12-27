/** Says what someone can do about a reason that loads failed. */
import type { FailureReason } from './data/api/activity'

export type Fix = {
  title: string
  says: string
  /** Running it again is part of it. */
  run?: boolean
  /** It is done on the page that shows the row. */
  row?: boolean
}

type Failed = Pick<
  FailureReason,
  'kind' | 'subject' | 'file' | 'line' | 'stage'
>

const place = ({ file, line }: Failed) =>
  file ? `${file}${line ? ` line ${line}` : ''}` : null

function columnGone(
  subject: Failed['subject'],
  where: string | null,
): Array<Fix> {
  return [
    {
      title: 'It should be there',
      says: `Put the column ${subject} back where the data comes from, then run this again.`,
      run: true,
    },
    {
      title: 'It was renamed or removed on purpose',
      says: `Change the table to match${where ? `, in ${where}` : ''}: its schema, and anything that reads ${subject}.`,
    },
  ]
}

function newColumn(subject: Failed['subject']): Array<Fix> {
  const columns = subject ?? 'the column'
  const it = columns.includes(', ') ? 'them' : 'it'
  return [
    {
      title: `Keep ${it}`,
      says: `Add ${columns} to the schema of the table. Then run this again.`,
    },
    {
      title: 'Keep every new column from now on',
      says: 'Set on_schema_change="evolve" where the load is written, and phlo adds new columns to the table by itself. Then run this again.',
    },
    {
      title: `Do without ${it}`,
      says: `Take ${columns} out where the data comes from. Then run this again.`,
      run: true,
    },
  ]
}

function fileGone(
  subject: Failed['subject'],
  where: string | null,
): Array<Fix> {
  return [
    {
      title: 'It should be there',
      says: `Get ${subject} from where the data comes from, then run this again.`,
      run: true,
    },
    {
      title: 'There is none to load',
      says: `Change the load${where ? `, in ${where}` : ''} so that it takes no rows when there is no file.`,
    },
  ]
}

const checkFailed = (where: string | null): Array<Fix> => [
  {
    title: 'The data is wrong',
    says: 'Correct it where it comes from, then run this again.',
    run: true,
  },
  {
    title: 'The data is right',
    says: `Change the check to allow it${where ? `, in ${where}` : ', in the schema of the table'}. Then run this again.`,
  },
]

export function fixesFor(reason: Failed): Array<Fix> {
  const { kind, subject } = reason
  const where = place(reason)
  switch (kind) {
    case 'unreachable':
      return [
        {
          title: subject ? `Get ${subject} answering` : 'Check the connection',
          says: `Make sure ${subject ?? 'it'} is running and can be reached from phlo. Then run this again.`,
          run: true,
        },
      ]
    case 'refused':
      return [
        {
          title: 'Check the sign-in',
          says: `${subject ?? 'The other side'} answered and said no. Check that the user, password or key is right and still allowed in. Then run this again.`,
          run: true,
        },
      ]
    case 'table':
      return [
        {
          title: 'It has not been loaded',
          says: `Load ${subject} first, then run this again.`,
          run: true,
        },
        {
          title: 'The name is wrong',
          says: `Correct it${where ? `, in ${where}` : ' where it is read'}. Then run this again.`,
        },
      ]
    case 'column':
      return columnGone(subject, where)
    case 'new_column':
      return newColumn(subject)
    case 'file':
      return fileGone(subject, where)
    case 'check':
      return checkFailed(where)
    case 'row':
      return [
        {
          title: 'Look at the row',
          says: `It is in ${subject}. You can add a corrected file, load the others without it, or allow it.`,
          row: true,
        },
        {
          title: 'It has been corrected',
          says: 'Then run this again. phlo reads the files anew.',
          run: true,
        },
      ]
    case 'stopped':
      return [
        {
          title: 'Run it again',
          says: 'The process loading it was ended from outside. If this keeps happening it probably needs more memory.',
          run: true,
        },
      ]
    case 'code':
      return [
        {
          title: 'Fix the code',
          says: `The error is in ${where}. Change it, then run this again.`,
          run: true,
        },
      ]
    default:
      return [
        {
          title: 'Run it again',
          says: 'The lines around the error below usually say what went wrong.',
          run: true,
        },
      ]
  }
}
