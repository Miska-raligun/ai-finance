<template>
  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor"
       stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
    <path :d="paths[name]" />
  </svg>
</template>

<script setup>
defineProps({ name: { type: String, required: true } })
const paths = {
  sun: 'M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0ZM12 1v2m0 18v2M1 12h2m18 0h2M4 4l1.5 1.5m13 13L20 20M4 20l1.5-1.5m13-13L20 4',
  moon: 'M21 14A9 9 0 0 1 10 3a9 9 0 1 0 11 11Z',
  bag: 'M4 8h16l1 13H3ZM8 10V7a4 4 0 1 1 8 0v3',
  clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 6v6l4 2',
  home: 'M3 10 12 3l9 7v9q0 2-2 2h-5v-7h-4v7H5q-2 0-2-2Z',
  chat: 'M4 17a9 9 0 1 1 4 3l-5 1Z M8 12h.1m3.9 0h.1m3.9 0h.1',
  ledger: 'M20 9V7H6a2 2 0 0 1 0-4h12v4M4 5v13q0 2 2 2h14v-4m1-5h-5a2.5 2.5 0 0 0 0 5h5Z',
  investment: 'M3 4v16h18M6 15l5-6 4 3 6-7m-5 0h5v5',
  reports: 'M5 3h10l4 4v14H5ZM9 16v-3m3 3V8m3 8v-5',
  travel: 'M3 8 21 3l-6 18-3-9Zm9 4 9-9',
  admin: 'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM4 21a8 7 0 0 1 16 0',
  arrow: 'M5 12h14m-6-6 6 6-6 6',
  plus: 'M4 12h16M12 4v16',
  check: 'M2 12h5l3-8 4 16 3-8h5',
  theme: 'M12 3a9 9 0 1 0 0 18c4 0-3-6 4-6 8 0 6-12-4-12ZM7 11h.2M10 7h.2M15 8h.2',
  key: 'M14 13a5.5 5.5 0 1 0-3-3l-8 8v3h4v-3h3v-2ZM16 8h.1',
  config: 'M3 7h4m4 0h10M3 17h10m4 0h4M7 5h4v4H7Zm6 10h4v4h-4Z',
  exit: 'M11 4H4v16h7m-1-8h11m-5-5 5 5-5 5',
}
</script>
