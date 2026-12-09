<template>
  <svg class="app-icon" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path v-if="name === 'home'" d="M3.5 10.5 12 3.7l8.5 6.8v8.7a1.3 1.3 0 0 1-1.3 1.3H4.8a1.3 1.3 0 0 1-1.3-1.3v-8.7Z M9 20.5v-6.3h6v6.3" />
    <path v-else-if="name === 'chart'" d="M4 19.5V11m6 8.5V5m6 14.5v-6m5 6H2.5" />
    <path v-else-if="name === 'knowledge'" d="M6 6.2 12 3l6 3.2v5.6L12 15l-6-3.2V6.2Z M6 12v5.4l6 3.1 6-3.1V12 M12 15v5.5" />
    <path v-else-if="name === 'book'" d="M5 4.2h10.5A2.5 2.5 0 0 1 18 6.7v13.1H7.2A2.7 2.7 0 0 1 4.5 17V4.7c0-.3.2-.5.5-.5Z M7.2 16.2H18 M8.5 8h6" />
    <path v-else-if="name === 'folder'" d="M3 7.5h7l2-2h9v13H3v-11Z M3 10h18" />
    <path v-else-if="name === 'play'" d="M4.5 5.5h15v13h-15v-13Z M10 9l5 3-5 3V9Z" />
    <path v-else-if="name === 'paper'" d="M6 3.5h9l3 3v14H6v-17Z M14.5 3.5V7H18 M9 11h6M9 15h6" />
    <path v-else-if="name === 'spark'" d="M12 3.2 13.8 8l4.8 1.8-4.8 1.8L12 16.4l-1.8-4.8-4.8-1.8L10.2 8 12 3.2Z M18.2 15.5l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8.8-2Z" />
    <path v-else-if="name === 'search'" d="m20.3 20.3-4.5-4.5 M10.8 18a7.2 7.2 0 1 1 0-14.4 7.2 7.2 0 0 1 0 14.4Z" />
    <path v-else-if="name === 'user'" d="M12 12a4.2 4.2 0 1 0 0-8.4 4.2 4.2 0 0 0 0 8.4Z M4.5 21a7.5 7.5 0 0 1 15 0" />
    <path v-else-if="name === 'grid'" d="M4 4h6v6H4V4Zm10 0h6v6h-6V4ZM4 14h6v6H4v-6Zm10 0h6v6h-6v-6Z" />
    <path v-else-if="name === 'settings'" d="M12 15.2a3.2 3.2 0 1 0 0-6.4 3.2 3.2 0 0 0 0 6.4Z M19.4 15l1.1 1.8-2 2-1.8-1.1-2.1.9-.5 2.1h-2.8l-.5-2.1-2.1-.9-1.8 1.1-2-2L6 15l-.9-2.1-2.1-.5V9.6l2.1-.5L6 7 4.9 5.2l2-2L8.7 4l2.1-.9.5-2.1h2.8l.5 2.1 2.1.9 1.8-.8 2 2L19.4 7l.9 2.1 2.1.5v2.8l-2.1.5-.9 2.1Z" />
    <path v-else-if="name === 'arrow'" d="m9 5 7 7-7 7" />
    <path v-else-if="name === 'check'" d="m5 12.5 4.2 4.2L19 7" />
    <path v-else-if="name === 'menu'" d="M4 6h16M4 12h16M4 18h16" />
    <path v-else d="M12 3v18M3 12h18" />
  </svg>
</template>
<script setup lang="ts">defineProps<{ name: string }>()</script>
<style scoped>.app-icon{width:1em;height:1em;display:block;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}</style>
