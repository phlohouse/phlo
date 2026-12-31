/** Provides controls for choosing the colour theme. */
import { MonitorIcon, MoonIcon, SunIcon } from 'lucide-react'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from '@/components/ui/menu'
import { Segmented } from '@/components/ui/toggle-group'
import { Button } from '@/components/ui/button'
import { useTheme } from '@/lib/theme'
import { cn } from '@/lib/utils'

const choices = [
  { value: 'system', label: 'System', Icon: MonitorIcon },
  { value: 'light', label: 'Light', Icon: SunIcon },
  { value: 'dark', label: 'Dark', Icon: MoonIcon },
] as const

/** System / Light / Dark segmented switch (sidebar) — shares one setting with every screen and tab. */
export function ThemeSwitch({ className }: { className?: string }) {
  const { choice, setTheme } = useTheme()
  return (
    <Segmented
      aria-label="Theme"
      fills
      className={className}
      value={choice}
      onValueChange={setTheme}
      options={choices}
    />
  )
}

/** The same choice behind one icon, for the phone header. */
export function ThemeMenuButton({ className }: { className?: string }) {
  const { choice, setTheme } = useTheme()
  const { label, Icon } =
    choices.find((one) => one.value === choice) ?? choices[0]
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={<Button variant="ghost" size="icon" />}
        aria-label={`Theme: ${label}. Change theme`}
        className={cn('size-11 text-text-3', className)}
      >
        <Icon className="size-[18px]" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="min-w-[160px]">
        <DropdownMenuRadioGroup value={choice} onValueChange={setTheme}>
          {choices.map((one) => (
            <DropdownMenuRadioItem key={one.value} value={one.value}>
              <one.Icon className="size-4 text-muted-foreground" />
              {one.label}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
