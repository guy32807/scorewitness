<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api, type Witnessed } from '../api'
import { compute, percent, span } from '../format'
import { messageOf, useLoaded } from '../load'
import OutcomeStrip from '../parts/OutcomeStrip.vue'
import ReceiptPanel from '../parts/ReceiptPanel.vue'
import { writeRecipe, type Combine } from '../recipe'

const { data, error, again } = useLoaded(
  () => 'ingredients',
  (_, signal) => api.ingredients(signal),
)
const chosen = ref<string[]>([])
const combine = ref<Combine>('agree')
const needed = ref(2)
const text = ref('')
const result = ref<Witnessed>()
const problem = ref<string>()
const busy = ref(false)

watch(data, (found) => (chosen.value = found?.models.slice(0, 3).map((m) => m.id) ?? []))
watch(chosen, (now) => (needed.value = Math.max(2, Math.min(needed.value, now.length))))
const written = computed(() =>
  data.value && chosen.value.length
    ? writeRecipe(chosen.value, combine.value, needed.value, data.value.instruction)
    : '',
)
watch(written, (line) => (text.value = line))
// A result belongs to one recipe. When the recipe changes, the old result would be wrong.
watch(text, () => (result.value = problem.value = undefined))

function toggle(id: string) {
  chosen.value = chosen.value.includes(id) ? chosen.value.filter((m) => m !== id) : [...chosen.value, id]
}

async function run() {
  const asked = text.value
  busy.value = true
  problem.value = undefined
  try {
    const found = await api.evaluate(asked)
    if (asked === text.value) result.value = found
  } catch (e) {
    if (asked === text.value) problem.value = messageOf(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="intro">
    <h1>Try a recipe</h1>
    <p>
      Every model here has answered every question once. So any vote between them can be scored right away, without
      running a model.
    </p>
  </section>
  <p v-if="error" class="error" role="alert">{{ error }} <button type="button" @click="again">Try again</button></p>
  <p v-else-if="!data" role="status">Loading the models…</p>
  <form v-else @submit.prevent="run">
    <fieldset>
      <legend>Models, asked in the order you choose them</legend>
      <label v-for="model in data.models" :key="model.id" class="choice">
        <input type="checkbox" :checked="chosen.includes(model.id)" @change="toggle(model.id)" />
        {{ model.title }}
        <span v-if="chosen.includes(model.id)" class="quiet">number {{ chosen.indexOf(model.id) + 1 }}</span>
      </label>
    </fieldset>
    <fieldset v-if="chosen.length > 1">
      <legend>How their answers become one</legend>
      <label class="choice">
        <input v-model="combine" type="radio" value="agree" /> Ask in turn, and stop when enough agree
      </label>
      <label class="choice">
        <input v-model="combine" type="radio" value="vote" /> Ask all, and take the most common answer
      </label>
      <label v-if="combine === 'agree' && chosen.length > 2" class="choice">
        How many must agree
        <select v-model.number="needed">
          <option v-for="n in chosen.length - 1" :key="n" :value="n + 1">{{ n + 1 }}</option>
        </select>
      </label>
    </fieldset>
    <label for="line">The same recipe as one line of url4, which you can also edit</label>
    <textarea id="line" v-model="text" rows="6" spellcheck="false" maxlength="16000"></textarea>
    <p><button type="submit" class="main" :disabled="busy || !text.trim()">Score this recipe</button></p>
  </form>

  <p v-if="problem" class="error" role="alert">{{ problem }}</p>
  <section v-if="result?.examination.found" aria-labelledby="result">
    <h2 id="result">
      {{ percent(result.examination.found.score) }} right, for compute
      {{ compute(result.examination.found.compute_per_case) }} a question
    </h2>
    <p role="status">
      95% interval: {{ span(result.examination.found) }}. If you try many recipes, the best one will look better than it
      is. Test it on new questions before you believe it.
    </p>
    <OutcomeStrip class="large" :outcomes="result.examination.found.outcomes" />
    <ReceiptPanel :receipt="result.receipt" name="my-recipe" />
  </section>
</template>
