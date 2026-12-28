/** Checks the words and names around reports. */
import { describe, expect, it } from 'vitest'
import { asValue, forWhom, isReportName, reportName, titleIn } from './reports'

describe('the name of the file of a report', () => {
  it.each([
    ['Sales, week by week', 'sales_week_by_week'],
    ['2026 in numbers', 'in_numbers'],
    ['Über alles!', 'ber_alles'],
    ['日本', 'report'],
    ['', 'report'],
    ['x'.repeat(80), 'x'.repeat(56)],
  ])('%s', (title, name) => {
    expect(reportName(title)).toBe(name)
    expect(isReportName(name)).toBe(true)
  })

  it('is not one that is there already', () => {
    expect(reportName('Sales', ['sales', 'sales_2'])).toBe('sales_3')
  })

  it.each(['Sales', '1st', 'a-b', '../secrets', '', 'x'.repeat(65)])(
    'cannot be %s',
    (name) => expect(isReportName(name)).toBe(false),
  )
})

it.each([
  ['```report\ntitle: Sales\n```\n# Other', 'Sales'],
  ['title: "Sales: a week"', 'Sales: a week'],
  ['# Sales', ''],
])('finds the title in %j', (text, title) => {
  expect(titleIn(text)).toBe(title)
})

it.each([
  [{ users: [], roles: [], everyone: false }, 'Only its author and admins'],
  [
    { users: ['ada'], roles: ['sales'], everyone: false },
    'ada and the role sales',
  ],
  [
    { users: ['ada'], roles: [], everyone: true },
    'Everyone who can sign in here',
  ],
])('says whom it is for', (people, words) => {
  expect(forWhom(people)).toBe(words)
})

it.each([
  ['12', 1, 12],
  ['', 1, ''],
  ['twelve', 1, 'twelve'],
  ['12', 'a', '12'],
  ['true', false, true],
  ['1, 2,', [0], [1, 2]],
  ['a, b', [], ['a', 'b']],
])('reads %j as the kind of %j', (text, start, value) => {
  expect(asValue(text, start)).toEqual(value)
})
