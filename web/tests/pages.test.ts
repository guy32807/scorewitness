import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import type { Row } from '../src/api'
import BoardPage from '../src/pages/BoardPage.vue'
import SealedPage from '../src/pages/SealedPage.vue'
import CaseGrid from '../src/parts/CaseGrid.vue'

afterEach(() => vi.unstubAllGlobals())

const reply = (status: number, body: unknown) => vi.fn().mockImplementation(async () => Response.json(body, { status }))

function row(id: string, change: Partial<Row>): Row {
  const found = { score: 0.5, low: 0.2, high: 0.8, cases: 4, compute_per_case: 1, outcomes: '1100' }
  const examination = { verdict: 'confirmed' as const, method: 'replay' as const, findings: [], found }
  const plain = { rank: 1, claimed_score: 0.5, tied_with_best: true, on_frontier: true, flaw: null }
  return { id, title: id, ...plain, examination, ...change }
}

it('ranks confirmed claims, and gives a reason for the others', async () => {
  const finding = { problem: 'missing_answers' as const, message: 'Nobody recorded them.', cases: [] }
  const rejected = { verdict: 'not_checkable' as const, method: 'replay' as const, findings: [finding], found: null }
  const rows = [row('first', {}), row('second', { rank: 2 }), row('lost', { rank: null, examination: rejected })]
  vi.stubGlobal('fetch', reply(200, { benchmark: 'b', title: 'Sums', cases: 4, models: ['A'], rows }))
  const page = mount(BoardPage)
  await flushPromises()
  expect(page.findAll('tbody tr')).toHaveLength(2)
  expect(page.get('tbody').text()).toContain('could be tied with the first')
  expect(page.get('.broken').text()).toContain('Nobody recorded them.')
  expect(page.get('.strip').attributes('aria-label')).toBe('2 of 4 right')
})

it('shows what the server says is wrong, and can try again', async () => {
  const fetch = reply(503, { detail: 'We are not ready yet.' })
  vi.stubGlobal('fetch', fetch)
  const page = mount(BoardPage)
  await flushPromises()
  expect(page.get('[role=alert]').text()).toContain('We are not ready yet.')
  await page.get('[role=alert] button').trigger('click')
  expect(fetch).toHaveBeenCalledTimes(2)
})

it('says right, wrong and named in words, not only in colour', async () => {
  const cases = ['a', 'b', 'c'].map((id) => ({ id, family: 'f' }))
  const grid = mount(CaseGrid, { props: { cases, outcomes: '10', named: ['b'] } })
  const labels = grid.findAll('button').map((b) => b.attributes('aria-label'))
  expect(labels).toEqual(['a: right', 'b: wrong, named in a finding', 'c: no result'])
  await grid.findAll('button')[1]!.trigger('click')
  expect(grid.emitted('select')).toEqual([['b']])
})

it('shows which check notices a forged receipt', async () => {
  const released = { cases: 60, correct: 30, score: 0.5, low: 0.4, high: 0.6, families: [], withheld: 0 }
  const fetch = vi.fn().mockImplementation(async (path: string) => {
    const passed = !path.includes('forgery=score')
    const checks = [{ name: 'signature', passed, message: passed ? 'It fits.' : "It doesn't fit." }]
    return Response.json({ released, checks, receipt: { payload: btoa('{}') } })
  })
  vi.stubGlobal('fetch', fetch)
  const page = mount(SealedPage)
  await flushPromises()
  expect(page.get('.checks').text()).toContain('✓ Signature')
  await page.get('input[value=score]').setValue()
  await flushPromises()
  expect(page.get('.checks').text()).toContain('✕ Signature')
  expect(page.text()).toContain('covers the whole receipt')
})
