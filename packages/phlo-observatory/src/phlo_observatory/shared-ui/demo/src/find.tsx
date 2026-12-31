/** Jumps to a page or a bed by name, with Ctrl K. */
import * as React from 'react'
import { SearchIcon } from 'lucide-react'
import { useNavigate } from 'react-router'
import {
  Button,
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  Dialog,
  DialogContent,
  DialogTitle,
  DialogTrigger,
} from '@phlohouse/ui'
import { beds } from './data'
import { menu } from './links'

const places = [
  {
    heading: 'Pages',
    items: menu.flatMap(({ pages }) => pages),
  },
  {
    heading: 'Beds',
    items: beds.map(({ id, name }) => ({ label: name, to: `/beds/${id}` })),
  },
]

export function Find() {
  const [open, setOpen] = React.useState(false)
  const navigate = useNavigate()
  React.useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'k' || !(event.metaKey || event.ctrlKey)) return
      event.preventDefault()
      setOpen(true)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger
        render={<Button variant="outline" className="justify-start" />}
      >
        <SearchIcon /> Find
        <kbd className="ml-auto font-sans text-xs text-muted-foreground">
          Ctrl K
        </kbd>
      </DialogTrigger>
      <DialogContent showClose={false} className="max-w-md">
        <DialogTitle className="sr-only">Find a page or a bed</DialogTitle>
        <Command>
          <CommandInput placeholder="Find a page or a bed" />
          <CommandList>
            <CommandEmpty>Nothing is called that.</CommandEmpty>
            {places.map(({ heading, items }) => (
              <CommandGroup key={heading} heading={heading}>
                {items.map(({ label, to }) => (
                  <CommandItem
                    key={to}
                    onSelect={() => {
                      setOpen(false)
                      void navigate(to)
                    }}
                  >
                    {label}
                  </CommandItem>
                ))}
              </CommandGroup>
            ))}
          </CommandList>
        </Command>
      </DialogContent>
    </Dialog>
  )
}
