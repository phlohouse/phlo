/** Places for alerts as the API lists them, one of them from a package that does not exist. */
import type { AlertPlace, AskedField } from '@/lib/data/api/host'

const field = (
  name: string,
  label: string,
  more: Partial<AskedField> = {},
): AskedField => ({
  name,
  label,
  kind: 'text',
  required: true,
  default: '',
  placeholder: '',
  help: null,
  help_url: null,
  ...more,
})

export const alertPlaces: Array<AlertPlace> = [
  { name: 'observatory', label: 'Here in Observatory', fields: [] },
  {
    name: 'email',
    label: 'Email',
    fields: [
      field('to', 'Send to', { kind: 'emails' }),
      field('server', 'Mail server'),
      field('port', 'Port', { kind: 'port', default: '587' }),
      field('password', 'Password', { kind: 'password', required: false }),
    ],
  },
  {
    name: 'carrier-pigeon',
    label: 'A carrier pigeon',
    fields: [
      field('loft', 'Its loft', {
        kind: 'link',
        help: 'Pigeons fly home.',
        help_url: 'https://pigeons.example.com',
      }),
    ],
  },
]
