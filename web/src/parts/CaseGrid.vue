<script setup lang="ts">
/** One cell for each question. A mark tells right from wrong without colour. A frame means a finding names it. */
import { computed } from 'vue'

interface Cell {
  id: string
  right: boolean | undefined
  named: boolean
}
const props = defineProps<{
  cases: { id: string; family: string }[]
  outcomes: string
  named: string[]
  selected?: string
}>()
defineEmits<{ select: [id: string] }>()

const families = computed(() => {
  const groups = new Map<string, Cell[]>()
  props.cases.forEach(({ id, family }, i) => {
    const said = props.outcomes[i]
    const cell = { id, right: said === undefined ? undefined : said === '1', named: props.named.includes(id) }
    groups.set(family, [...(groups.get(family) ?? []), cell])
  })
  return [...groups].map(([name, cells]) => ({ name, cells, right: cells.filter((c) => c.right).length }))
})
const label = ({ id, right, named }: Cell) =>
  `${id}: ${right === undefined ? 'no result' : right ? 'right' : 'wrong'}${named ? ', named in a finding' : ''}`
</script>

<template>
  <div class="cases">
    <div v-for="family in families" :key="family.name" class="family">
      <span>{{ family.name }}</span>
      <div class="cells">
        <button
          v-for="cell in family.cells"
          :key="cell.id"
          type="button"
          :class="{ right: cell.right, named: cell.named }"
          :aria-pressed="selected === cell.id"
          :aria-label="label(cell)"
          :title="label(cell)"
          @click="$emit('select', cell.id)"
        >
          {{ cell.right === undefined ? '' : cell.right ? '✓' : '·' }}
        </button>
      </div>
      <span class="count">{{ outcomes ? `${family.right} of ${family.cells.length}` : '' }}</span>
    </div>
  </div>
</template>
