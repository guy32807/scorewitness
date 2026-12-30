<script setup lang="ts">
/** All results as one strip: a tall bar is right, a short one is wrong. Two strips can be compared by eye. */
import { computed } from 'vue'

const props = defineProps<{ outcomes: string }>()
const right = computed(() => props.outcomes.split('1').length - 1)
const path = computed(() =>
  [...props.outcomes].map((o, i) => (o === '1' ? `M${i * 3 + 1} 0V16` : `M${i * 3 + 1} 12V16`)).join(''),
)
</script>

<template>
  <svg
    class="strip"
    :viewBox="`0 0 ${outcomes.length * 3 - 1} 16`"
    preserveAspectRatio="none"
    role="img"
    :aria-label="`${right} of ${outcomes.length} right`"
  >
    <path :d="path" />
  </svg>
</template>
