import { describe, expect, it } from 'vitest'
import { checkReceipt, contentOf, signedBytes } from '../src/receipt'
import example from './receipt.json'

const { receipt, keys } = example
const text = (bytes: Uint8Array) => new TextDecoder().decode(bytes)

describe('a receipt that the Python side signed', () => {
  it('is valid in the browser too', async () => {
    expect(await checkReceipt(receipt, keys)).toBe('valid')
    expect(JSON.parse(contentOf(receipt)).predicate.verdict).toBe('confirmed')
  })

  it('is invalid after any change', async () => {
    const changed = contentOf(receipt).replace('confirmed', 'contradicted')
    expect(await checkReceipt({ ...receipt, payload: btoa(changed) }, keys)).toBe('invalid')
    expect(await checkReceipt({ ...receipt, payloadType: 'text/plain' }, keys)).toBe('invalid')
    expect(await checkReceipt(receipt, [])).toBe('invalid')
  })

  it('is called unsigned without a signature', async () => {
    expect(await checkReceipt({ ...receipt, signatures: [] }, keys)).toBe('unsigned')
  })
})

it('signs the type and the content with their lengths, like the example in the DSSE standard', () => {
  const found = signedBytes('http://example.com/HelloWorld', new TextEncoder().encode('hello world'))
  expect(text(found)).toBe('DSSEv1 29 http://example.com/HelloWorld 11 hello world')
})
