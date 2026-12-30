<script setup lang="ts">
/** Quality against cost, with the 95% interval of each score. The line joins what nothing else beats. */
import { computed, ref } from 'vue'
import type { Row } from '../api'
import { compute, percent, span } from '../format'

const props = defineProps<{ rows: Row[] }>()
const W = 760
const H = 360
const M = { top: 16, right: 24, bottom: 44, left: 60 }

const points = computed(() =>
  props.rows.flatMap((row) => {
    const found = row.examination.found
    return found ? [{ row, found }] : []
  }),
)
const axis = computed(() => {
  const most = Math.max(1, ...points.value.map((p) => p.found.compute_per_case))
  const step = [1, 2, 5, 10, 20, 50].find((s) => most / s <= 6) ?? 100
  return { step, end: Math.ceil((most * 1.02) / step) * step }
})
const x = (cost: number) => M.left + (cost / axis.value.end) * (W - M.left - M.right)
const y = (share: number) => H - M.bottom - share * (H - M.top - M.bottom)
const ticks = computed(() =>
  Array.from({ length: Math.round(axis.value.end / axis.value.step) + 1 }, (_, i) => i * axis.value.step),
)
/** The best that a given amount of compute buys: flat until the next leader, then up. */
const line = computed(() =>
  points.value
    .filter((p) => p.row.on_frontier)
    .sort((a, b) => a.found.compute_per_case - b.found.compute_per_case)
    .map(({ found }, i) => {
      const [px, py] = [x(found.compute_per_case), y(found.score)]
      return i ? `H${px}V${py}` : `M${px} ${py}`
    })
    .join(''),
)
const active = ref<string>()
const tip = computed(() => {
  const point = points.value.find((p) => p.row.id === active.value)
  if (!point) return undefined
  const left = (x(point.found.compute_per_case) / W) * 100
  // Near an edge the box moves inwards, so it's never cut off.
  return { ...point, style: { left: `${left}%`, top: `${(y(point.found.high) / H) * 100}%`, '--shift': `-${left}%` } }
})
function open(id: string) {
  location.hash = `#/claims/${id}`
}
</script>

<template>
  <figure class="chart">
    <div class="plot">
      <svg :viewBox="`0 0 ${W} ${H}`" role="group" aria-label="Score against compute for each confirmed claim">
        <g class="grid">
          <g v-for="t in [0, 0.25, 0.5, 0.75, 1]" :key="t">
            <line :x1="M.left" :x2="W - M.right" :y1="y(t)" :y2="y(t)" />
            <text :x="M.left - 8" :y="y(t) + 4" text-anchor="end">{{ percent(t) }}</text>
          </g>
          <text v-for="t in ticks" :key="t" :x="x(t)" :y="H - M.bottom + 18" text-anchor="middle">{{ t }}</text>
          <text :x="(M.left + W - M.right) / 2" :y="H - 5" text-anchor="middle">Compute for each question</text>
        </g>
        <path class="frontier" :d="line" />
        <g
          v-for="{ row, found } in points"
          :key="row.id"
          class="point"
          :class="{ leads: row.on_frontier, dim: active && active !== row.id }"
          role="link"
          tabindex="0"
          :aria-label="`${row.title}: ${percent(found.score)}, compute ${compute(found.compute_per_case)}`"
          @pointerenter="active = row.id"
          @pointerleave="active = undefined"
          @focus="active = row.id"
          @blur="active = undefined"
          @click="open(row.id)"
          @keydown.enter="open(row.id)"
        >
          <line
            :x1="x(found.compute_per_case)"
            :x2="x(found.compute_per_case)"
            :y1="y(found.low)"
            :y2="y(found.high)"
          />
          <circle :cx="x(found.compute_per_case)" :cy="y(found.score)" r="6" />
          <circle class="hit" :cx="x(found.compute_per_case)" :cy="y(found.score)" r="16" />
        </g>
      </svg>
      <div v-if="tip" class="tip" :style="tip.style">
        <strong>{{ tip.row.title }}</strong>
        <span>{{ percent(tip.found.score) }} (95% interval {{ span(tip.found) }})</span>
        <span>Compute {{ compute(tip.found.compute_per_case) }}</span>
      </div>
    </div>
    <figcaption>
      Vertical lines are 95% intervals. Filled points are on the frontier: nothing else is both as good and as cheap.
      Compute is tokens times billions of parameters, divided by 1,000.
    </figcaption>
  </figure>
</template>
