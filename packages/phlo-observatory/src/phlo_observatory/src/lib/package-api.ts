/** How the page of a package asks the API, as the person who is signed in. */
import { proxyExtensionApi } from './data/api/extensions'
import type { z } from 'zod'

/** What was refused is something to put right on the page. Other errors are thrown. */
export type Answer<T> =
  | { state: 'ok'; data: T }
  | { state: 'refused'; status: number; message: string }

/** Asks an address below `/api/v1/` that the manifest of the package lists under `api`. */
export async function askApi<T>(
  path: string,
  schema: z.ZodType<T>,
  {
    method = 'GET',
    body,
  }: {
    method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
    body?: unknown
  } = {},
): Promise<Answer<T>> {
  const { ok, status, text } = await proxyExtensionApi({
    data: {
      path: `/api/v1/${path}`,
      method,
      body: body === undefined ? undefined : JSON.stringify(body),
    },
  })
  return ok
    ? { state: 'ok', data: schema.parse(JSON.parse(text)) }
    : { state: 'refused', status, message: text }
}

/** The data, where a refusal is as wrong as any other error. */
export async function given<T>(asked: Promise<Answer<T>>): Promise<T> {
  const answer = await asked
  if (answer.state === 'refused') throw new Error(answer.message)
  return answer.data
}

/** Where the browser gets a file of the API itself, to show in a frame or to download. */
export const apiFile = (path: string) => `/io/api/${path}`

/** A file as the API takes it inside JSON. */
export const base64 = (file: File) =>
  new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error(`${file.name} could not be read.`))
    // What it reads is an address, `data:...;base64,` and then the file.
    reader.onload = () => resolve(String(reader.result).replace(/^[^,]*,?/, ''))
    reader.readAsDataURL(file)
  })
