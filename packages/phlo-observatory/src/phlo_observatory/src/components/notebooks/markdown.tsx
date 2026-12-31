/** Renders the Markdown of notebooks and of a model's answers, as React elements and never raw HTML. */
import * as React from 'react'
import { SquareCheckIcon, SquareIcon } from 'lucide-react'
import { lexer } from 'marked'
import { cn } from '@/lib/utils'
import { listed } from '@/lib/words'
import { Separator } from '@/components/ui/separator'
import { DataTable } from '@/components/ui/table'
import type { MarkedToken, Token, Tokens } from 'marked'

/** What stands in place of some code, such as a link for the name of a table. */
type CodeLink = (code: string) => React.ReactNode | undefined

const entities: Partial<Record<string, string>> = {
  '&amp;': '&',
  '&lt;': '<',
  '&gt;': '>',
  '&quot;': '"',
  '&#39;': "'",
  '&nbsp;': '\u00a0',
}
const plain = (text: string) =>
  text.replace(/&(?:amp|lt|gt|quot|#39|nbsp);/g, (one) => entities[one] ?? one)

/** The words alone, for where no elements can go. */
const wordsOf = (tokens: Array<Token>): string =>
  tokens
    .map((token) =>
      'tokens' in token && token.tokens
        ? wordsOf(token.tokens)
        : 'text' in token
          ? plain(token.text)
          : ' ',
    )
    .join('')

function Code({ code, linkOf }: { code: string; linkOf?: CodeLink }) {
  return (
    linkOf?.(code) ?? (
      <code className="rounded-[4px] bg-soft px-1 py-px font-mono text-[12.5px] text-foreground">
        {code}
      </code>
    )
  )
}

/** Leads only to the web and to mail. What leads elsewhere keeps its words. */
function WebLink({ link, linkOf }: { link: Tokens.Link; linkOf?: CodeLink }) {
  return /^(https?:\/\/|mailto:)/i.test(link.href) ? (
    <a
      href={link.href}
      target="_blank"
      rel="noreferrer"
      title={link.href}
      className="text-link [overflow-wrap:anywhere] hover:underline"
    >
      <Inline tokens={link.tokens} />
    </a>
  ) : (
    <Inline tokens={link.tokens} linkOf={linkOf} />
  )
}

const isBreak = (html: string) => /^<br\s*\/?>$/i.test(html.trim())

const Plain = ({ children }: { children: string }) => plain(children)

function Tick({ done }: { done: boolean }) {
  const Box = done ? SquareCheckIcon : SquareIcon
  return (
    <Box
      role="img"
      aria-label={done ? 'Done' : 'Not done'}
      className="mr-1.5 inline size-3.5 align-[-2px] text-muted-foreground"
    />
  )
}

function Inline({
  tokens,
  linkOf,
}: {
  tokens: Array<Token>
  linkOf?: CodeLink
}) {
  return (tokens as Array<MarkedToken>).map((token, key) => {
    switch (token.type) {
      case 'codespan':
        return <Code key={key} code={token.text} linkOf={linkOf} />
      case 'strong':
        return (
          <strong key={key} className="font-medium text-foreground">
            <Inline tokens={token.tokens} linkOf={linkOf} />
          </strong>
        )
      case 'em':
        return (
          <em key={key}>
            <Inline tokens={token.tokens} linkOf={linkOf} />
          </em>
        )
      case 'del': {
        const inside = <Inline tokens={token.tokens} linkOf={linkOf} />
        // One tilde means "about", as in "~5 to ~10".
        return token.raw.startsWith('~~') ? (
          <del key={key}>{inside}</del>
        ) : (
          <React.Fragment key={key}>~{inside}~</React.Fragment>
        )
      }
      case 'link':
        return <WebLink key={key} link={token} linkOf={linkOf} />
      // Loading a picture would tell its address that someone reads this.
      case 'image':
        return <Plain key={key}>{token.text || token.href}</Plain>
      case 'br':
        return <br key={key} />
      case 'html':
        return isBreak(token.raw) ? <br key={key} /> : token.raw
      case 'checkbox':
        return <Tick key={key} done={token.checked} />
      case 'text':
        return token.tokens ? (
          <Inline key={key} tokens={token.tokens} linkOf={linkOf} />
        ) : (
          <Plain key={key}>{token.text}</Plain>
        )
      default:
        return <Plain key={key}>{wordsOf([token])}</Plain>
    }
  })
}

const isNumber = (words: string) =>
  /^[~<>≈+\-−]?\s?[£$€]?\d[\d,. ]*\s?(%|[a-zA-Z]{1,2})?$/.test(words)

function Table({ table, linkOf }: { table: Tokens.Table; linkOf?: CodeLink }) {
  const heads = table.header.map(({ tokens }) => wordsOf(tokens).trim())
  return (
    <DataTable
      label={`Table of ${listed(heads.filter(Boolean)) || 'values'}`}
      rows={table.rows}
      columns={table.header.map((head, at) => {
        const cells = table.rows
          .map((row) => wordsOf(row[at].tokens).trim())
          .filter((words) => !/^[-–—]?$/.test(words))
        return {
          key: String(at),
          head: <Inline tokens={head.tokens} linkOf={linkOf} />,
          cell: (row: Array<Tokens.TableCell>) => (
            <Inline tokens={row[at].tokens} linkOf={linkOf} />
          ),
          kind:
            cells.length && cells.every(isNumber)
              ? ('number' as const)
              : ('text' as const),
          wrap: true,
          // Words stay whole, so a table with many columns scrolls sideways.
          className: (row: Array<Tokens.TableCell>) =>
            cn(
              '[overflow-wrap:break-word]',
              // A date stays on one line too.
              !/\s/.test(wordsOf(row[at].tokens).trim()) && 'whitespace-nowrap',
            ),
        }
      })}
    />
  )
}

function List({ list, linkOf }: { list: Tokens.List; linkOf?: CodeLink }) {
  const Tag = list.ordered ? 'ol' : 'ul'
  return (
    <Tag
      start={list.ordered ? Number(list.start) : undefined}
      className={cn(
        'm-0 pl-5',
        list.ordered ? 'list-decimal' : 'list-disc',
        list.loose && 'flex flex-col gap-2',
      )}
    >
      {list.items.map((item, at) => (
        <li
          key={at}
          className={cn(
            item.task && '-ml-5 list-none',
            '[&>*+*]:mt-1.5 [&>*+ol]:mt-0 [&>*+ul]:mt-0',
          )}
        >
          <Blocks tokens={item.tokens} linkOf={linkOf} />
        </li>
      ))}
    </Tag>
  )
}

function Blocks({
  tokens,
  linkOf,
}: {
  tokens: Array<Token>
  linkOf?: CodeLink
}) {
  return (tokens as Array<MarkedToken>).map((token, key) => {
    switch (token.type) {
      case 'space':
      case 'def':
        return null
      case 'heading': {
        const Tag = (['h2', 'h3', 'h4'] as const)[Math.min(token.depth, 3) - 1]
        return (
          <Tag
            key={key}
            className={
              token.depth === 1
                ? 'text-xl font-semibold tracking-tight text-foreground'
                : 'text-[15px] font-semibold text-foreground'
            }
          >
            <Inline tokens={token.tokens} linkOf={linkOf} />
          </Tag>
        )
      }
      case 'list':
        return <List key={key} list={token} linkOf={linkOf} />
      case 'code':
        return (
          <pre
            key={key}
            className="m-0 overflow-x-auto rounded-md bg-sunken px-3 py-2 font-mono text-[12.5px] leading-5"
          >
            {token.text}
          </pre>
        )
      case 'table':
        return <Table key={key} table={token} linkOf={linkOf} />
      case 'blockquote':
        return (
          <blockquote
            key={key}
            className="m-0 flex flex-col gap-2 border-l-2 border-line pl-3 text-muted-foreground"
          >
            <Blocks tokens={token.tokens} linkOf={linkOf} />
          </blockquote>
        )
      case 'hr':
        return <Separator key={key} />
      case 'paragraph':
      case 'html':
        return (
          <p key={key} className="m-0">
            <Inline
              tokens={token.type === 'html' ? [token] : token.tokens}
              linkOf={linkOf}
            />
          </p>
        )
      // The words of a list's item have no paragraph of their own.
      default:
        return <Inline key={key} tokens={[token]} linkOf={linkOf} />
    }
  })
}

/** A line with a pipe outside code at the very end, with as much as there is of the line of dashes. */
const halfTable = /(?:^|\n)[^\n]*\|[^\n]*(?:\n[|:\- \t]*)?$/

/** Leaves out the last table until it has a row, so that its lines never show as text. */
function withoutHalfTable(tokens: Array<Token>) {
  const last = tokens.at(-1)
  const rest = tokens.slice(0, -1)
  if (last?.type === 'table') return last.rows.length ? tokens : rest
  // Two dashes below a line make it a heading, until a pipe follows them.
  if (last?.type !== 'paragraph' && last?.type !== 'heading') return tokens
  const at = last.raw
    .replace(/`[^`\n]*(`|$)/g, (code: string) => '.'.repeat(code.length))
    .search(halfTable)
  return at < 0 || last.raw.startsWith('#')
    ? tokens
    : [...rest, ...lexer(last.raw.slice(0, at))]
}

export function Markdown({
  source,
  growing = false,
  linkOf,
  className,
}: {
  source: string
  /** More of it is still being written. */
  growing?: boolean
  linkOf?: CodeLink
  className?: string
}) {
  const tokens = React.useMemo(() => lexer(source), [source])
  return (
    <div
      className={cn(
        'flex max-w-[90ch] flex-col gap-2 text-[13.5px] leading-6 text-text-2',
        className,
      )}
    >
      <Blocks
        tokens={growing ? withoutHalfTable(tokens) : tokens}
        linkOf={linkOf}
      />
    </div>
  )
}
