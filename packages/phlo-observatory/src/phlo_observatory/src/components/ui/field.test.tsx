// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, test } from 'vitest'
import { Field, FieldError, FieldLabel } from './field'
import { Input } from './input'

afterEach(cleanup)

const weight = (error?: string) => (
  <Field invalid={Boolean(error)}>
    <FieldLabel>Weight</FieldLabel>
    <Input />
    <FieldError>{error}</FieldError>
  </Field>
)

test('says with the field why it is wrong, until it is right', () => {
  const { rerender } = render(weight('Say how much it weighed.'))
  const input = screen.getByRole('textbox', {
    name: 'Weight',
    description: 'Say how much it weighed.',
  })
  expect(input.getAttribute('aria-invalid')).toBe('true')

  rerender(weight())
  expect(screen.queryByText('Say how much it weighed.')).toBeNull()
  expect(input.getAttribute('aria-invalid')).toBeNull()
})
