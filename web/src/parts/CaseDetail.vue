<script setup lang="ts">
import { api } from '../api'
import { useLoaded } from '../load'

const props = defineProps<{ claim: string; name: string }>()
const { data, error, again } = useLoaded(
  () => [props.claim, props.name] as const,
  ([claim, name], signal) => api.case(claim, name, signal),
)
</script>

<template>
  <div class="case" aria-live="polite">
    <p v-if="error" class="error">{{ error }} <button type="button" @click="again">Try again</button></p>
    <template v-else-if="data">
      <h3>{{ data.id }}</h3>
      <p>{{ data.question }}</p>
      <p>
        Right answer: <strong>{{ data.expected }}</strong>.
        <template v-if="data.correct !== null">The recipe got it {{ data.correct ? 'right' : 'wrong' }}.</template>
        <template v-else>There is no result, because a recorded answer is missing or was changed.</template>
      </p>
      <details v-for="said in data.said" :key="said.step" open>
        <summary>
          {{ said.step }} said
          <span v-if="said.altered" class="error">(changed later: it doesn't match its fingerprint)</span>
        </summary>
        <pre tabindex="0">{{ said.text }}</pre>
      </details>
    </template>
  </div>
</template>
