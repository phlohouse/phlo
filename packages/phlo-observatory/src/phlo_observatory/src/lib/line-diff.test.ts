/** The differences between two texts, line by line. */
import { describe, expect, it } from 'vitest'
import { diffLines, hunks, newLines, partsOfPatch } from './line-diff'

const shown = (before: string, after: string) =>
  diffLines(before, after).map(
    ({ kind, text }) => ({ same: ' ', added: '+', removed: '-' })[kind] + text,
  )

describe('the lines of a change', () => {
  it('keeps what both texts share', () => {
    expect(shown('a\nb\nc\nd\n', 'a\nx\nc\ny\nd\n')).toEqual([
      ' a',
      '-b',
      '+x',
      ' c',
      '+y',
      ' d',
    ])
  })

  it('numbers each line in the text it is in', () => {
    expect(diffLines('a\nb\n', 'b\nc\n')).toEqual([
      { kind: 'removed', text: 'a', before: 1, after: null },
      { kind: 'same', text: 'b', before: 2, after: 1 },
      { kind: 'added', text: 'c', before: null, after: 2 },
    ])
    expect(newLines('a\nb\n', 'b\nc\n')).toEqual([2])
  })

  it('does not count an end of line at the end of the text', () => {
    expect(newLines('a\n', 'a')).toEqual([])
    expect(shown('', 'a\n')).toEqual(['+a'])
    expect(shown('a\n', '')).toEqual(['-a'])
  })

  it('shows a few lines around each change, once', () => {
    const text = (changed: Array<number>) =>
      Array.from({ length: 30 }, (_, index) =>
        changed.includes(index) ? `new ${index}` : `${index}`,
      ).join('\n')
    const parts = hunks(diffLines(text([]), text([5, 8, 25])), 3)
    expect(parts.map((part) => part.length)).toEqual([12, 8])
    expect(parts[0][0].text).toBe('2')
    expect(parts[1][0].text).toBe('22')
  })

  it('shows every new line of a text that starts with the old one', () => {
    const [part] = hunks(diffLines('a\n', 'a\n\nb'))
    expect(part.map((line) => line.after)).toEqual([1, 2, 3])
  })

  it('reads the parts of a patch', () => {
    const parts = partsOfPatch(
      '@@ -1,2 +1,2 @@ select\n a\n-b\n+c\n@@ -9 +9,2 @@\n+\n\\ No newline at end of file\n',
    )
    expect(
      parts.map((part) => part.map(({ kind, text }) => [kind, text])),
    ).toEqual([
      [
        ['same', 'a'],
        ['removed', 'b'],
        ['added', 'c'],
      ],
      [['added', '']],
    ])
  })
})
