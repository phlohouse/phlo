/** Initialises, persists, and exposes the active colour theme. */
import * as React from 'react'

export type Theme = 'light' | 'dark'
/** What someone picks. `system` goes by the setting of their computer or phone. */
export type ThemeChoice = Theme | 'system'
const STORAGE_KEY = 'phlo-theme'
const systemIsDark = '(prefers-color-scheme: dark)'

/** Runs before paint (inlined in <head>) so the page never flashes the wrong theme. */
export const themeInitScript = `(function(){var t;try{t=localStorage.getItem('${STORAGE_KEY}')}catch(e){}if(t!=='light'&&t!=='dark'){t=window.matchMedia('${systemIsDark}').matches?'dark':'light'}document.documentElement.classList.toggle('dark',t==='dark')})()`

const ThemeContext = React.createContext<{
  /** The colours on screen now. */
  theme: Theme
  choice: ThemeChoice
  setTheme: (choice: ThemeChoice) => void
}>({
  theme: 'light',
  choice: 'system',
  setTheme: () => {},
})

/** Nothing stored, or something unknown, goes by the system. */
const choiceFrom = (stored: string | null): ThemeChoice =>
  stored === 'light' || stored === 'dark' ? stored : 'system'

function storedChoice() {
  try {
    return choiceFrom(localStorage.getItem(STORAGE_KEY))
  } catch {
    return 'system' // private mode
  }
}

const systemTheme = () =>
  window.matchMedia(systemIsDark).matches ? 'dark' : 'light'

/** What the inlined script does, for an app that only starts in the browser. */
export function showKeptTheme() {
  const choice = storedChoice()
  const shown = choice === 'system' ? systemTheme() : choice
  document.documentElement.classList.toggle('dark', shown === 'dark')
}

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const [choice, setChoice] = React.useState<ThemeChoice>('system')
  const [theme, setShown] = React.useState<Theme>('light')
  // What the listeners go by, which are added once.
  const chosen = React.useRef<ThemeChoice>('system')

  const apply = React.useCallback((next: ThemeChoice) => {
    const shown = next === 'system' ? systemTheme() : next
    chosen.current = next
    document.documentElement.classList.toggle('dark', shown === 'dark')
    setChoice(next)
    setShown(shown)
  }, [])

  React.useEffect(() => {
    apply(storedChoice())
    const onStorage = (e: StorageEvent) => {
      // Without a key, another tab cleared everything.
      if (e.key === STORAGE_KEY || e.key === null) apply(choiceFrom(e.newValue))
    }
    const onSystem = () => apply(chosen.current)
    const system = window.matchMedia(systemIsDark)
    window.addEventListener('storage', onStorage)
    system.addEventListener('change', onSystem)
    return () => {
      window.removeEventListener('storage', onStorage)
      system.removeEventListener('change', onSystem)
    }
  }, [apply])

  const setTheme = React.useCallback(
    (next: ThemeChoice) => {
      apply(next)
      try {
        localStorage.setItem(STORAGE_KEY, next)
      } catch {
        /* private mode */
      }
    },
    [apply],
  )

  return (
    <ThemeContext.Provider value={{ theme, choice, setTheme }}>
      {children}
    </ThemeContext.Provider>
  )
}

export const useTheme = () => React.useContext(ThemeContext)
