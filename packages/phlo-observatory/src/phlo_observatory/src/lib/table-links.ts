/** Finds the names of tables in text that a model wrote, so that they can link to the table. */

/** Puts known names between backticks, where the text has them bare. Code and addresses stay as they are. */
export function markNames(text: string, names: ReadonlyArray<string>) {
  if (!names.length) return text
  const known = [...names]
    .sort((one, other) => other.length - one.length)
    .map((name) => name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  const pattern = new RegExp(
    `(\`\`\`[\\s\\S]*?(?:\`\`\`|$)|\`[^\`]*\`|\\]\\([^)]*\\)|https?://[^\\s)]+)|(?<![\\w.])(${known.join('|')})(?![\\w]|\\.\\w)`,
    'gi',
  )
  return text.replace(pattern, (whole, kept: string | undefined) =>
    kept === undefined ? `\`${whole}\`` : whole,
  )
}
