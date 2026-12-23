<template><CollaborativeDocument :session="session" preview /></template>
<script setup lang="ts">
import CollaborativeDocument from '../../src/components/editor/CollaborativeDocument.vue'
const session = new URLSearchParams(location.search).get('session')!
</script>
<style>
body {
  margin: 0;
}
</style>
