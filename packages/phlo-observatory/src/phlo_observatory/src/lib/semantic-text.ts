/** Shows definitions the way semantic/*.yml has them. */

type Definition = Record<string, unknown>

/** Plain where YAML reads it back as the same text, and between quotes where it would not. */
function scalar(value: unknown) {
  const text = String(value)
  if (typeof value !== 'string') return text
  const plain =
    /^[A-Za-z_][^\n]*$/.test(text) &&
    !/: |:$| #|\s$/.test(text) &&
    !/^(true|false|null|yes|no|on|off)$/i.test(text)
  return plain ? text : JSON.stringify(text)
}

export function definitionsText(parts: Record<string, Array<Definition>>) {
  return Object.entries(parts)
    .filter(([, items]) => items.length)
    .map(([part, items]) =>
      [
        `${part}:`,
        ...items.flatMap((item) =>
          Object.entries(item)
            .filter(([, value]) => value !== '' && value !== null)
            .map(
              ([key, value], at) =>
                `${at ? '    ' : '  - '}${key}: ${scalar(value)}`,
            ),
        ),
      ].join('\n'),
    )
    .join('\n')
}
