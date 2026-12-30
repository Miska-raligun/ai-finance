<template>
  <div class="stage-progress">
    <ol class="milestones" aria-label="目标里程碑">
      <li v-for="m in milestones" :key="m.at" :class="{ unlocked: pct >= m.at }"
          :title="pct >= m.at ? '已解锁 ' + m.name : '还差 ' + (m.at - pct) + '% 解锁 ' + m.name">
        <span aria-hidden="true">{{ m.symbol }}</span>
        {{ m.name }} {{ m.at }}%
      </li>
    </ol>
    <div class="readout">
      <div class="track" role="progressbar" aria-label="目标进度" :aria-valuenow="pct">
        <div :style="{ width: pct + '%' }"></div>
      </div>
      <strong>{{ pct }}%</strong>
    </div>
  </div>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  current: { type: Number, default: 0 },
  target: { type: Number, default: 0 },
})

const pct = computed(() => {
  if (!props.target) return 0
  return Math.min(100, Math.max(0, Math.round(props.current / props.target * 100)))
})

const milestones = [
  { at: 25, name: '前奏', symbol: '♪' },
  { at: 50, name: '主歌', symbol: '♫' },
  { at: 75, name: '副歌', symbol: '♬' },
  { at: 100, name: '安可', symbol: '★' },
]
</script>

<style scoped>
.stage-progress { container-type: inline-size; }
.milestones {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  margin: 0;
  padding: 0;
  list-style: none;
  background: linear-gradient(90deg, var(--color-border-light), var(--color-border-light)) center 15px / 75% 1px no-repeat;
}
li {
  display: grid;
  justify-items: center;
  gap: 4px;
  font-size: 12px;
  color: var(--color-text);
}
li span {
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border-radius: 50%;
  background: var(--color-surface);
  box-shadow: inset 0 0 0 1px var(--color-border-light);
  font-size: 18px;
}
.unlocked { color: var(--color-primary); font-weight: 750; }
.unlocked span { color: var(--on-primary, white); background: var(--color-primary); box-shadow: none; }
.readout { display: flex; align-items: center; gap: 10px; margin-top: 6px; font-size: 13px; }
.track { flex: 1; background: var(--color-border-light); border-radius: 6px; }
.track div { height: 7px; border-radius: inherit; background: var(--color-primary); }
@container (max-width: 265px) {
  li { font-size: 11px; text-align: center; }
}
</style>
