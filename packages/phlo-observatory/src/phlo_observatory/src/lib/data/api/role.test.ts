// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { changesRole, keepRole, keptRole } from './role'

describe('the role in use', () => {
  afterEach(() => keepRole(null))

  it('is kept for the next request, and dropped again', () => {
    keepRole('Sales Team')
    expect(document.cookie).toContain('phlo_role=Sales%20Team')
    expect(keptRole()).toBe('Sales Team')
    keepRole(null)
    expect(keptRole()).toBeNull()
  })

  it.each([
    ['USE ROLE sales', true],
    ['-- first\nuse role all;', true],
    ['/* note */ USE SECONDARY ROLES ALL', true],
    ['select * from role', false],
    ['use rolex', false],
  ])('knows %s', (sql, expected) => {
    expect(changesRole(sql)).toBe(expected)
  })
})
