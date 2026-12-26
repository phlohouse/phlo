/** Asks whether phlo's API answers at all, before a page gives up what it shows. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { isAway, phloApi } from './client'

/** An API that answers with an error is there. A page that needs it then says what is wrong. */
export const getApiAnswers = createServerFn({ method: 'GET' }).handler(
  async () => {
    try {
      await phloApi('api/v1/me', z.unknown(), { timeoutMs: 5_000 })
      return true
    } catch (error) {
      return !isAway(error)
    }
  },
)
