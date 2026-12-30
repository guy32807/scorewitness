<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { api } from '../api'
import { compute, percent, span } from '../format'
import { useLoaded } from '../load'
import CaseDetail from '../parts/CaseDetail.vue'
import CaseGrid from '../parts/CaseGrid.vue'
import ReceiptPanel from '../parts/ReceiptPanel.vue'
import RecipeSteps from '../parts/RecipeSteps.vue'
import VerdictMark from '../parts/VerdictMark.vue'

const props = defineProps<{ id: string }>()
const { data, error, again } = useLoaded(
  () => props.id,
  (id, signal) => api.claim(id, signal),
)
const named = computed(() => data.value?.examination.findings.flatMap((f) => f.cases) ?? [])
const selected = ref<string>()
watch(data, () => (selected.value = named.value[0]))
const command = computed(
  () => `uvx --from git+https://github.com/guy32807/scorewitness scorewitness verify ${props.id}`,
)
</script>

<template>
  <p v-if="error" class="error" role="alert">
    {{ error }} <button type="button" @click="again">Try again</button> <a href="#/">Back to the board</a>
  </p>
  <p v-else-if="!data" role="status">Replaying this claim…</p>
  <template v-else>
    <section class="intro">
      <h1>{{ data.title }}</h1>
      <p><VerdictMark :verdict="data.examination.verdict" /></p>
      <p v-if="data.flaw">Broken on purpose. {{ data.flaw }}</p>
      <ul v-if="data.examination.findings.length" class="findings">
        <li v-for="finding in data.examination.findings" :key="finding.problem">{{ finding.message }}</li>
      </ul>
      <dl class="facts">
        <div>
          <dt>Claimed score</dt>
          <dd>{{ percent(data.claim.score) }}</dd>
        </div>
        <div>
          <dt>Claimed compute</dt>
          <dd>{{ compute(data.claim.compute_per_case) }}</dd>
        </div>
        <template v-if="data.examination.found">
          <div>
            <dt>Found score</dt>
            <dd>{{ percent(data.examination.found.score) }}</dd>
          </div>
          <div>
            <dt>95% interval</dt>
            <dd>{{ span(data.examination.found) }}</dd>
          </div>
          <div>
            <dt>Found compute</dt>
            <dd>{{ compute(data.examination.found.compute_per_case) }}</dd>
          </div>
        </template>
      </dl>
    </section>

    <section aria-labelledby="cases">
      <h2 id="cases">Every question</h2>
      <p>
        Choose a question to read what each model said.
        <template v-if="named.length">Framed ones are named in a finding.</template>
      </p>
      <CaseGrid
        :cases="data.cases"
        :outcomes="data.examination.found?.outcomes ?? ''"
        :named="named"
        :selected="selected"
        @select="selected = $event"
      />
      <CaseDetail v-if="selected" :claim="id" :name="selected" />
    </section>

    <section aria-labelledby="recipe">
      <h2 id="recipe">The recipe</h2>
      <RecipeSteps v-if="data.recipe" :recipe="data.recipe" />
      <pre tabindex="0">{{ data.claim.recipe }}</pre>
      <p>To replay it on your own computer:</p>
      <pre tabindex="0">{{ command }}</pre>
    </section>

    <section aria-labelledby="receipt">
      <h2 id="receipt">Receipt</h2>
      <ReceiptPanel :receipt="data.receipt" :name="id" />
      <p class="quiet">
        A replay proves that the score follows from the recorded answers. To see whether the models really answer like
        that, ask them again: add <code>--fresh</code> to the command above.
      </p>
    </section>
  </template>
</template>
