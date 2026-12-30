<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, useTemplateRef } from 'vue'
import BoardPage from './pages/BoardPage.vue'
import ClaimPage from './pages/ClaimPage.vue'
import SealedPage from './pages/SealedPage.vue'
import TryPage from './pages/TryPage.vue'

const hash = ref(location.hash)
const main = useTemplateRef('main')
const claim = computed(() => /^#\/claims\/([\w.-]+)$/.exec(hash.value)?.[1])
const trying = computed(() => hash.value === '#/try')
const sealed = computed(() => hash.value === '#/double-blind')

async function follow() {
  hash.value = location.hash
  await nextTick()
  scrollTo(0, 0)
  main.value?.focus({ preventScroll: true })
}
onMounted(() => addEventListener('hashchange', follow))
onBeforeUnmount(() => removeEventListener('hashchange', follow))
</script>

<template>
  <header class="top">
    <a class="brand" href="#/"><img src="/icon.svg" alt="" width="24" height="24" />Scorewitness</a>
    <nav>
      <a href="#/" :aria-current="!claim && !trying && !sealed ? 'page' : undefined">Board</a>
      <a href="#/try" :aria-current="trying ? 'page' : undefined">Try a recipe</a>
      <a href="#/double-blind" :aria-current="sealed ? 'page' : undefined">Double-blind</a>
      <a href="https://github.com/guy32807/scorewitness">Code</a>
    </nav>
  </header>
  <main ref="main" tabindex="-1">
    <ClaimPage v-if="claim" :id="claim" :key="claim" />
    <TryPage v-else-if="trying" />
    <SealedPage v-else-if="sealed" />
    <BoardPage v-else />
  </main>
  <footer>
    <p>
      An independent practice project. It reads recipes with <a href="https://pypi.org/project/url4/">url4</a>, and it
      isn't part of ScreamingFace or OpenMined.
    </p>
  </footer>
</template>
