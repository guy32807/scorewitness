<script setup lang="ts">
import { computed } from 'vue'
import { api } from '../api'
import { compute, percent, span } from '../format'
import { useLoaded } from '../load'
import OutcomeStrip from '../parts/OutcomeStrip.vue'
import QualityChart from '../parts/QualityChart.vue'
import VerdictMark from '../parts/VerdictMark.vue'

const { data, error, again } = useLoaded(
  () => 'board',
  (_, signal) => api.board(signal),
)
const ranked = computed(() => data.value?.rows.filter((r) => r.rank !== null) ?? [])
const rejected = computed(() => data.value?.rows.filter((r) => r.rank === null) ?? [])
const tied = computed(() => ranked.value.filter((r) => r.tied_with_best).length)
</script>

<template>
  <section class="intro">
    <h1>A score counts once someone else gets it too</h1>
    <p>
      Each score here was replayed from recorded answers before it got a place. Open one to see every question, and a
      signed receipt that you can check without this site.
    </p>
  </section>

  <p v-if="error" class="error" role="alert">{{ error }} <button type="button" @click="again">Try again</button></p>
  <p v-else-if="!data" role="status">Replaying all claims…</p>

  <template v-else>
    <section aria-labelledby="confirmed">
      <h2 id="confirmed">Confirmed scores</h2>
      <p>
        {{ data.title }}. The models are {{ data.models.join(', ') }}, alone and combined, and all ran on one laptop.
        <template v-if="tied > 1">
          {{ tied }} of the {{ ranked.length }} recipes could be equally good: with {{ data.cases }} questions, their
          distance to the first is within chance.
        </template>
      </p>
      <QualityChart :rows="ranked" />
      <div class="scroll" tabindex="0" role="region" aria-labelledby="confirmed">
        <table>
          <thead>
            <tr>
              <th scope="col">Rank</th>
              <th scope="col">Recipe</th>
              <th scope="col" class="number">Score</th>
              <th scope="col" class="number">95% interval</th>
              <th scope="col" class="number">Compute</th>
              <th scope="col">Each question, tall is right</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in ranked" :key="row.id">
              <td>{{ row.rank }}</td>
              <th scope="row">
                <a :href="`#/claims/${row.id}`">{{ row.title }}</a>
                <small v-if="row.tied_with_best && row.rank !== 1">could be tied with the first</small>
              </th>
              <template v-if="row.examination.found">
                <td class="number">{{ percent(row.examination.found.score) }}</td>
                <td class="number quiet">{{ span(row.examination.found) }}</td>
                <td class="number">{{ compute(row.examination.found.compute_per_case) }}</td>
                <td><OutcomeStrip :outcomes="row.examination.found.outcomes" /></td>
              </template>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <section aria-labelledby="rejected">
      <h2 id="rejected">Claims that didn't hold</h2>
      <p>These were broken on purpose, each in another way, to show what the witness finds.</p>
      <ul class="broken">
        <li v-for="row in rejected" :key="row.id">
          <VerdictMark :verdict="row.examination.verdict" />
          <a :href="`#/claims/${row.id}`">{{ row.title }}</a>
          <p>{{ row.examination.findings[0]?.message }}</p>
        </li>
      </ul>
    </section>
  </template>
</template>
