<script setup lang="ts">
import { computed, ref } from 'vue'
import { api, type Forgery } from '../api'
import { percent, span } from '../format'
import { useLoaded } from '../load'
import { contentOf } from '../receipt'

const FORGERIES: { value: Forgery | ''; label: string }[] = [
  { value: '', label: 'Leave it alone' },
  { value: 'score', label: 'Change the score' },
  { value: 'key', label: 'Change the score, and sign with my own key' },
  { value: 'evidence', label: 'The same, and also write false evidence for my key' },
]
const LESSONS: Record<Forgery | '', string> = {
  '': "This run used no protected hardware, so one check fails, and it should. Everything else fits. Don't use such a run for real secrets.",
  score: "The signature covers the whole receipt, so it doesn't fit any more.",
  key: "The signature fits now. But the evidence names the enclave's real key, and this isn't it.",
  evidence:
    'Only the hardware check is left. On protected hardware, Google signs the evidence, and a forger would need its key.',
}
const NAMES: Record<string, string> = {
  signature: 'Signature',
  approvals: 'Approvals',
  evidence: 'Evidence',
  hardware: 'Hardware',
  debug: 'Debugging',
  workload: 'Code',
  keys: 'Keys',
  terms: 'Terms',
}

const forgery = ref<Forgery | ''>('')
const { data, error, again } = useLoaded(
  () => forgery.value,
  async (how, signal) => ({ how, ...(await api.sealedExample(how || undefined, signal)) }),
)
const content = computed(() => data.value && contentOf(data.value.receipt))
const file = computed(
  () => `data:application/json;charset=utf-8,${encodeURIComponent(JSON.stringify(data.value?.receipt, null, 1))}`,
)
</script>

<template>
  <section class="intro">
    <h1>Test a model without seeing it</h1>
    <p>
      Good questions must stay secret, or models learn them. Good models are secret, too. In a double-blind run, both
      sides send their part, encrypted, to a sealed-off program that they have both checked. Only the agreed result
      comes out, with a receipt.
    </p>
  </section>

  <section aria-labelledby="who">
    <h2 id="who">Who sees what</h2>
    <div class="scroll" tabindex="0" role="region" aria-labelledby="who">
      <table class="who">
        <thead>
          <tr>
            <th scope="col"></th>
            <th scope="col">The questions</th>
            <th scope="col">The model</th>
            <th scope="col">Each answer</th>
            <th scope="col">The score</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <th scope="row">Evaluator</th>
            <td>yes, its own</td>
            <td>no</td>
            <td>no</td>
            <td>yes</td>
          </tr>
          <tr>
            <th scope="row">Model owner</th>
            <td>no</td>
            <td>yes, its own</td>
            <td>no</td>
            <td>yes</td>
          </tr>
          <tr>
            <th scope="row">Whoever runs the machine</th>
            <td>only encrypted, if the hardware is protected</td>
            <td>only encrypted, if the hardware is protected</td>
            <td>no, if the hardware is protected</td>
            <td>yes</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>

  <p v-if="error" class="error" role="alert">{{ error }} <button type="button" @click="again">Try again</button></p>
  <p v-else-if="!data" role="status">Loading the receipt…</p>
  <template v-if="data">
    <section aria-labelledby="forge">
      <h2 id="forge">Try to forge the receipt</h2>
      <p>
        This receipt comes from a real run: a small language model answered {{ data.released.cases }} questions that
        were made for it and then deleted. Tamper with it, and see which check notices.
      </p>
      <fieldset>
        <legend class="quiet">What do you do to it?</legend>
        <label v-for="f in FORGERIES" :key="f.value" class="choice">
          <input v-model="forgery" type="radio" name="forgery" :value="f.value" /> {{ f.label }}
        </label>
      </fieldset>
      <div aria-live="polite">
        <p class="says">
          The receipt says: <strong>{{ percent(data.released.score) }} right</strong>, 95% interval
          {{ span(data.released) }}
        </p>
        <ul class="checks">
          <li v-for="check in data.checks" :key="check.name">
            <span :class="check.passed ? 'valid' : 'invalid'">
              {{ check.passed ? '✓' : '✕' }} {{ NAMES[check.name] ?? check.name }}
            </span>
            {{ check.message }}
          </li>
        </ul>
        <p>{{ LESSONS[data.how] }}</p>
      </div>
      <p class="actions">
        <a class="button" :href="file" download="double-blind.receipt.json">Download this receipt</a>
      </p>
      <details>
        <summary>Read the receipt</summary>
        <pre tabindex="0">{{ content }}</pre>
      </details>
    </section>

    <section aria-labelledby="limits">
      <h2 id="limits">What it can't promise</h2>
      <ul class="findings">
        <li>A score always tells a little. Many runs with slightly different questions could tell a lot.</li>
        <li>It shows that this file got this score. It can't show that customers get the same model.</li>
        <li>Both sides must read the code first. A digest only shows that it's the code they read.</li>
      </ul>
      <p>
        The
        <a href="https://github.com/guy32807/scorewitness/blob/main/docs/adr/0006-double-blind.md">design notes</a>
        have the full list, and the
        <a href="https://github.com/guy32807/scorewitness/blob/main/docs/deploy-enclave.md">guide</a> shows how to run
        one yourself.
      </p>
    </section>
  </template>
</template>
