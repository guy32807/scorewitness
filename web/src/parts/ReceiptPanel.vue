<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api } from '../api'
import { messageOf } from '../load'
import { checkReceipt, contentOf, type Check } from '../receipt'

const props = defineProps<{ receipt: unknown; name: string }>()
const state = ref<Check | 'checking'>()
const error = ref<string>()
const content = computed(() => contentOf(props.receipt))
const file = computed(
  () => `data:application/json;charset=utf-8,${encodeURIComponent(JSON.stringify(props.receipt, null, 1))}`,
)
const MESSAGES: Record<Check | 'checking', string> = {
  checking: 'Checking…',
  valid: '✓ The signature fits. Your browser checked it with our public key.',
  invalid: "✕ The signature doesn't fit. Don't trust this receipt.",
  unsigned: 'This copy of Scorewitness has no key, so its receipts are unsigned.',
  unsupported: "Your browser can't check Ed25519 signatures yet. The command line can, with scorewitness check.",
}

watch(
  () => props.receipt,
  () => (state.value = undefined),
)

async function check() {
  state.value = 'checking'
  error.value = undefined
  try {
    const { keys } = await api.keys()
    state.value = await checkReceipt(props.receipt, keys)
  } catch (e) {
    state.value = undefined
    error.value = messageOf(e)
  }
}
</script>

<template>
  <div class="receipt">
    <p>
      The receipt names the claim, what the witness did and found, and the answers behind it. It uses two open formats,
      in-toto and DSSE.
    </p>
    <p class="actions">
      <button type="button" @click="check">Check the signature</button>
      <a class="button" :href="file" :download="`${name}.receipt.json`">Download</a>
    </p>
    <p v-if="state" role="status" :class="state">{{ MESSAGES[state] }}</p>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <details>
      <summary>Read the receipt</summary>
      <pre tabindex="0">{{ content }}</pre>
    </details>
  </div>
</template>
