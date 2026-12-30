<script setup lang="ts">
import { computed } from 'vue'
import type { Recipe } from '../api'

const props = defineProps<{ recipe: Recipe }>()
const result = computed(() => {
  const { result, needed, members } = props.recipe
  if (result === 'take') return `The answer of ${members[0]} counts.`
  if (result === 'vote') return 'All are asked at once, and the most common answer counts.'
  return `They are asked one after another until ${needed} agree. If they never do, the most common answer counts.`
})
</script>

<template>
  <ol class="steps">
    <li v-for="step in recipe.steps" :key="step.name">
      <strong>{{ step.name }}</strong> asks <code>{{ step.model }}</code><template v-if="step.reads.length"
        >, which also reads the answers of {{ step.reads.join(' and ') }}</template
      >.
    </li>
  </ol>
  <p>{{ result }}</p>
</template>
