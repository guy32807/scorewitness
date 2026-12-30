import type { Examination } from './api'

export const percent = (share: number) => `${Math.round(share * 1000) / 10}%`
/** Whole points are enough for an interval. */
export const span = (found: { low: number; high: number }) =>
  `${Math.round(found.low * 100)}% to ${Math.round(found.high * 100)}%`
export const compute = (value: number) => value.toFixed(value < 10 ? 2 : 1)

export const VERDICTS: Record<Examination['verdict'], { mark: string; word: string }> = {
  confirmed: { mark: '✓', word: 'Confirmed' },
  contradicted: { mark: '✕', word: 'Contradicted' },
  not_checkable: { mark: '?', word: "Can't be checked" },
}
