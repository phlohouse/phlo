// @vitest-environment jsdom
import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { Markdown } from './markdown'

afterEach(cleanup)

describe('markdown', () => {
  it('leaves the underscores of names alone', () => {
    const { container } = render(
      <Markdown source="Not dim_products or raw_orders, but _this_ is." />,
    )
    expect(container.textContent).toBe(
      'Not dim_products or raw_orders, but this is.',
    )
    expect(screen.getByText('this').tagName).toBe('EM')
    expect(container.querySelectorAll('em')).toHaveLength(1)
  })

  it('makes lists of numbers and of points', () => {
    const { container } = render(
      <Markdown
        source={'First:\n1. one\n2. two\n\n- a\n- b\n\nIn\n2026. Yes'}
      />,
    )
    expect(container.querySelectorAll('ol li')).toHaveLength(2)
    expect(container.querySelectorAll('ul li')).toHaveLength(2)
    expect(container.textContent).toMatch(/In\s2026\. Yes/)
  })

  it('puts a link in place of code that has one', () => {
    render(
      <Markdown
        source="See `orders` and `x`."
        linkOf={(code) =>
          code === 'orders' ? <a href="/orders">orders</a> : undefined
        }
      />,
    )
    expect(screen.getByRole('link').textContent).toBe('orders')
    expect(screen.getByText('x').tagName).toBe('CODE')
  })

  it('shows a table, with links and numbers in it', () => {
    render(
      <Markdown
        source={
          'By name:\n| Table | Rows | Note |\n|---|---|:-:|\n| `orders` | 1,204 | **new**<br>today |\n| `a_b` | ~30% |'
        }
        linkOf={(code) =>
          code === 'orders' ? <a href="/orders">orders</a> : undefined
        }
      />,
    )
    const table = screen.getByRole('table', {
      name: 'Table of Table, Rows and Note',
    })
    expect(within(table).getAllByRole('row')).toHaveLength(3)
    expect(within(table).getByRole('link').textContent).toBe('orders')
    expect(within(table).getByText('new').tagName).toBe('STRONG')
    expect(table.querySelectorAll('br')).toHaveLength(1)
    expect(within(table).getByText('1,204').className).toContain('text-right')
    expect(table.textContent).not.toContain('|')
  })

  it('shows no part of a table before its first row, while it is still being written', () => {
    const { container, rerender } = render(<Markdown growing source="Look:" />)
    for (const table of [
      '\n\n| Step | Name |\n|---|---|\n| a | b |',
      '\n| Step | Name |\n|---|---|\n| a | b |',
      '\n\nStep | Name\n--|--\na | b',
      '\nStep | Name\n--|--\na | b',
    ]) {
      const head = table.lastIndexOf('\n') + 1
      for (let end = table.indexOf('|') + 1; end <= head; end++) {
        rerender(<Markdown growing source={`Look:${table.slice(0, end)}`} />)
        expect(container.textContent).toBe('Look:')
      }
      rerender(<Markdown growing source={`Look:${table}`} />)
      expect(screen.getByRole('table')).toBeDefined()
    }
    rerender(<Markdown growing source="Use `a | b` here" />)
    expect(container.textContent).toBe('Use a | b here')
    rerender(<Markdown source="| not a table" />)
    expect(container.textContent).toBe('| not a table')
  })

  it('nests lists, and marks code inside bold', () => {
    const { container } = render(
      <Markdown
        source={
          '1. **run `x`**\n   - in\n\n   ```sql\n   select 1\n   ```\n2. two\n- [x] done'
        }
      />,
    )
    expect(container.querySelector('ol > li > ul > li')?.textContent).toBe('in')
    expect(container.querySelector('strong > code')?.textContent).toBe('x')
    expect(container.querySelector('li pre')?.textContent).toBe('select 1')
    expect(screen.getByRole('img', { name: 'Done' })).toBeDefined()
  })

  it('shows quotes, lines and struck words, and leaves "about" alone', () => {
    const { container } = render(
      <Markdown source={'> said\n\n---\n\n~~old~~ ~5 to ~10~ R&amp;D \\*'} />,
    )
    expect(container.querySelector('blockquote')?.textContent).toBe('said')
    expect(screen.getByRole('separator')).toBeDefined()
    expect(container.querySelectorAll('del')).toHaveLength(1)
    expect(container.textContent).toContain('~5 to ~10~ R&D *')
  })

  it('links only to the web, and loads no pictures', () => {
    const { container } = render(
      <Markdown source="[docs](https://phlohouse.com) [bad](javascript:alert(1)) ![pic](https://x.test/p.png)" />,
    )
    expect(screen.getAllByRole('link')).toHaveLength(1)
    expect(screen.getByRole('link').getAttribute('href')).toBe(
      'https://phlohouse.com',
    )
    expect(container.querySelector('img')).toBeNull()
    expect(container.textContent).toBe('docs bad pic')
  })
})
