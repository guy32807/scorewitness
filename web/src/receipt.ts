/** Checks a receipt in the browser. It needs the public key, and nothing else from the server. */

export type Check = 'valid' | 'invalid' | 'unsigned' | 'unsupported'

interface Envelope {
  payloadType: string
  payload: string
  signatures: { keyid: string; sig: string }[]
}

const bytes = (base64: string) => Uint8Array.from(atob(base64), (c) => c.charCodeAt(0))

/** What DSSE signs: the type and the content, each with its length. */
export function signedBytes(type: string, payload: Uint8Array): Uint8Array<ArrayBuffer> {
  const text = new TextEncoder()
  const head = text.encode(`DSSEv1 ${text.encode(type).length} ${type} ${payload.length} `)
  const all = new Uint8Array(head.length + payload.length)
  all.set(head)
  all.set(payload, head.length)
  return all
}

export async function checkReceipt(receipt: unknown, keys: JsonWebKey[]): Promise<Check> {
  const { payloadType, payload, signatures } = receipt as Envelope
  const signature = signatures[0]
  if (!signature) return 'unsigned'
  const key = keys.find((k) => (k as { kid?: string }).kid === signature.keyid)
  if (!key) return 'invalid'
  try {
    const { kty, crv, x } = key
    const imported = await crypto.subtle.importKey('jwk', { kty, crv, x }, 'Ed25519', false, ['verify'])
    const message = signedBytes(payloadType, bytes(payload))
    return (await crypto.subtle.verify('Ed25519', imported, bytes(signature.sig), message)) ? 'valid' : 'invalid'
  } catch (e) {
    // Older browsers don't know this kind of key. That says nothing about the receipt.
    if (e instanceof DOMException && e.name === 'NotSupportedError') return 'unsupported'
    return 'invalid'
  }
}

export function contentOf(receipt: unknown): string {
  const text = new TextDecoder().decode(bytes((receipt as Envelope).payload))
  return JSON.stringify(JSON.parse(text), null, 2)
}
