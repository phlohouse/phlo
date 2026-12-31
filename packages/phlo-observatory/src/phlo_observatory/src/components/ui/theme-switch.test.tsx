// @vitest-environment jsdom
import { act, cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ThemeProvider } from '@/lib/theme'
import { ThemeMenuButton, ThemeSwitch } from './theme-switch'

let dark = false
const listeners = new Set<() => void>()
const systemTurns = (now: boolean) =>
  act(() => {
    dark = now
    for (const tell of listeners) tell()
  })
const isDark = () => document.documentElement.classList.contains('dark')
const pressed = () =>
  screen
    .getAllByRole('button', { pressed: true })
    .map((button) => button.textContent)

beforeEach(() => {
  dark = false
  listeners.clear()
  localStorage.clear()
  vi.stubGlobal('matchMedia', () => ({
    get matches() {
      return dark
    },
    addEventListener: (_: string, tell: () => void) => listeners.add(tell),
    removeEventListener: (_: string, tell: () => void) =>
      listeners.delete(tell),
  }))
})
afterEach(() => {
  cleanup()
  localStorage.clear()
  document.documentElement.classList.remove('dark')
  vi.unstubAllGlobals()
})

const open = (control = <ThemeSwitch />) =>
  render(<ThemeProvider>{control}</ThemeProvider>)

describe('the theme switch', () => {
  it('starts with the system and follows it while the page is open', () => {
    dark = true
    open()
    expect(pressed()).toEqual(['System'])
    expect(isDark()).toBe(true)
    systemTurns(false)
    expect(isDark()).toBe(false)
  })

  it('keeps a theme that someone chose, whatever the system does', async () => {
    const user = userEvent.setup()
    open()
    await user.click(screen.getByRole('button', { name: 'Light' }))
    systemTurns(true)
    expect(isDark()).toBe(false)
    expect(localStorage.getItem('phlo-theme')).toBe('light')

    await user.click(screen.getByRole('button', { name: 'System' }))
    expect(isDark()).toBe(true)
    expect(localStorage.getItem('phlo-theme')).toBe('system')
  })

  it('takes over what another tab chose, and the system when that is cleared', () => {
    localStorage.setItem('phlo-theme', 'dark')
    open()
    expect(pressed()).toEqual(['Dark'])
    const elsewhere = (key: string | null, newValue: string | null) =>
      act(() => {
        window.dispatchEvent(new StorageEvent('storage', { key, newValue }))
      })
    elsewhere('phlo-theme', 'light')
    expect(pressed()).toEqual(['Light'])
    elsewhere(null, null)
    expect(pressed()).toEqual(['System'])
  })

  it('offers the same three behind one button on phones', async () => {
    const user = userEvent.setup()
    open(<ThemeMenuButton />)
    await user.click(screen.getByRole('button', { name: /^Theme: System/ }))
    expect(
      (await screen.findAllByRole('menuitemradio')).map(
        (item) => item.textContent,
      ),
    ).toEqual(['System', 'Light', 'Dark'])
    await user.click(screen.getByRole('menuitemradio', { name: 'Dark' }))
    expect(isDark()).toBe(true)
    expect(screen.getByRole('button', { name: /^Theme: Dark/ })).toBeTruthy()
  })
})
