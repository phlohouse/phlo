/** How the text of a report is coloured: Markdown, with settings in YAML at its top. */
import { HighlightStyle, syntaxHighlighting } from '@codemirror/language'
import { EditorView } from '@codemirror/view'
import { tags as t } from '@lezer/highlight'
import { markdown } from '@codemirror/lang-markdown'
import { yamlLanguage } from '@codemirror/lang-yaml'
import type { Extension } from '@codemirror/state'

const colours = HighlightStyle.define([
  { tag: t.heading, color: 'var(--foreground)', fontWeight: '600' },
  { tag: t.strong, fontWeight: '600' },
  { tag: t.emphasis, fontStyle: 'italic' },
  { tag: [t.link, t.url], color: 'var(--link)' },
  { tag: [t.monospace, t.content], color: 'var(--foreground)' },
  { tag: t.definition(t.propertyName), color: 'var(--link)' },
  { tag: [t.processingInstruction, t.punctuation], color: 'var(--faint)' },
])

export const reportLanguage: Extension = [
  markdown({
    codeLanguages: (info) => (info.trim() === 'report' ? yamlLanguage : null),
  }),
  syntaxHighlighting(colours),
  EditorView.lineWrapping,
]
