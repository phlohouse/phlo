/** Provides controls for selecting and toggling the active colour theme. */
import { MoonIcon, SunIcon } from 'lucide-react'
import { Segmented } from '@/components/ui/toggle-group'
import { Button } from '@/components/ui/button'
import { useTheme } from '@/lib/theme'
import { cn } from '@/lib/utils'

/** Light / Dark segmented switch (sidebar) — shares one setting with every screen and tab. */
export function ThemeSwitch({ className }: { className?: string }) {
  const { theme, setTheme } = useTheme()
  return (
    <Segmented
      aria-label="Theme"
      fills
      className={className}
      value={theme === 'dark' ? 'dark' : 'light'}
      onValueChange={setTheme}
      options={[
        { value: 'light', label: 'Light' },
        { value: 'dark', label: 'Dark' },
      ]}
    />
  )
}

/** Icon-only toggle for the phone header. */
export function ThemeToggleButton({ className }: { className?: string }) {
  const { theme, setTheme } = useTheme()
  const next = theme === 'dark' ? 'light' : 'dark'
  return (
    <Button
      variant="ghost"
      size="icon"
      onClick={() => setTheme(next)}
      aria-label={`Switch to ${next} mode`}
      className={cn(
        'inline-flex size-11 cursor-pointer items-center justify-center rounded-lg text-text-3 hover:bg-soft',
        className,
      )}
    >
      {theme === 'dark' ? (
        <SunIcon className="size-[18px]" />
      ) : (
        <MoonIcon className="size-[18px]" />
      )}
    </Button>
  )
}
