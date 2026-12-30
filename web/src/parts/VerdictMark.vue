<script setup lang="ts">
import type { Examination } from '../api'
import { VERDICTS } from '../format'

defineProps<{ verdict: Examination['verdict'] }>()
</script>

<template>
  <span class="verdict" :class="verdict">
    <span aria-hidden="true">{{ VERDICTS[verdict].mark }}</span> {{ VERDICTS[verdict].word }}
  </span>
</template>
