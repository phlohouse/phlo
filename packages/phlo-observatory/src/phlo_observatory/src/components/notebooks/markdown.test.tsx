// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react'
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
      <Markdown source={'First:\n1. one\n2. two\n\n- a\n- b\nIn\n2026. Yes'} />,
    )
    expect(container.querySelectorAll('ol li')).toHaveLength(2)
    expect(container.querySelectorAll('ul li')).toHaveLength(2)
    expect(container.textContent).toContain('In 2026. Yes')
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
})
