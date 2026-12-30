import type { components } from './schema'

type Schemas = components['schemas']
export type Board = Schemas['BoardView']
export type Row = Schemas['RowView']
export type ClaimDetail = Schemas['ClaimView']
export type CaseDetail = Schemas['CaseView']
export type Examination = Schemas['ExaminationView']
export type Ingredients = Schemas['IngredientsView']
export type Recipe = Schemas['RecipeView']
export type Sealed = Schemas['SealedView']
export type Forgery = Schemas['Forgery']
export type Witnessed = Schemas['WitnessedView']

/** An answer of the server that says what is wrong. The message is written for people. */
export class ApiError extends Error {}

async function ask<T>(path: string, init: RequestInit = {}): Promise<T> {
  let reply: Response
  try {
    reply = await fetch(path, init)
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new ApiError("The server can't be reached. Check your connection and try again.")
  }
  const body: unknown = await reply.json().catch(() => null)
  if (!reply.ok) {
    const detail = (body as { detail?: unknown } | null)?.detail
    throw new ApiError(typeof detail === 'string' ? detail : `The server answered with status ${reply.status}.`)
  }
  return body as T
}

const part = encodeURIComponent

export const api = {
  board: (signal?: AbortSignal) => ask<Board>('/api/board', { signal }),
  claim: (id: string, signal?: AbortSignal) => ask<ClaimDetail>(`/api/claims/${part(id)}`, { signal }),
  case: (id: string, name: string, signal?: AbortSignal) =>
    ask<CaseDetail>(`/api/claims/${part(id)}/cases/${part(name)}`, { signal }),
  ingredients: (signal?: AbortSignal) => ask<Ingredients>('/api/ingredients', { signal }),
  evaluate: (recipe: string) =>
    ask<Witnessed>('/api/evaluate', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ recipe }),
    }),
  sealedExample: (forgery?: Forgery, signal?: AbortSignal) =>
    ask<Sealed>(`/api/sealed/example${forgery ? `?forgery=${forgery}` : ''}`, { signal }),
  keys: () => ask<{ keys: JsonWebKey[] }>('/.well-known/scorewitness-keys.json'),
}
