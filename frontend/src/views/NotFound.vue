<template>
  <main class="not-found">
    <h1>页面不存在</h1>
    <p>这条地址可能已变更。</p>
    <RouterLink to="/">返回首页</RouterLink>
  </main>
</template>

<style scoped>
.not-found {
  width: min(100% - 2rem, 42rem);
  margin: clamp(4rem, 14vh, 10rem) auto;
  text-align: center;
}
.not-found a {
  display: inline-block;
  margin-top: 1rem;
  padding: .6rem 1.15rem;
  border: 1px solid var(--ej-ink);
  border-radius: 999px;
  color: var(--ej-ink);
  text-decoration: none;
}
.not-found a:hover {
  background: var(--ej-ink);
  color: var(--ej-surface);
}
</style>
