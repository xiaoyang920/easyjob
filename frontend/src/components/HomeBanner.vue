<template>
  <section
    ref="stageRef"
    class="home-parallax-banner"
    :class="{ 'is-dark': isDarkMode }"
    aria-label="EasyJob 互动插画头图"
    @pointerenter="onPointerEnter"
    @pointermove="onPointerMove"
    @pointerleave="onPointerLeave"
  >
    <!-- Layer 0: 全景日/夜无缝切换底图（随鼠标缓慢平移） -->
    <div class="banner-layer layer-bg" :style="layerStyle(18, 3, 1.03)">
      <img :src="bgDay" alt="" class="banner-bg-img is-day" decoding="async" fetchpriority="high" />
      <img :src="bgNight" alt="" class="banner-bg-img is-night" decoding="async" />
    </div>

    <!-- Layer 1: 日间柔光光束 / 夜间星光氛围层 -->
    <div class="banner-layer layer-atmosphere" :style="layerStyle(26, 4)" aria-hidden="true">
      <span class="sunbeam sunbeam-1" />
      <span class="sunbeam sunbeam-2" />
      <span class="lantern-night-halo" />
    </div>

    <!-- Layer 2: 中远景飞鸟（中速视差 + 轻盈滑翔呼吸） -->
    <div class="banner-layer layer-birds" :style="layerStyle(38, 7)" aria-hidden="true">
      <img :src="midBirds" alt="" class="sprite-birds" decoding="async" />
    </div>

    <!-- Layer 3: 中景木桩橘猫（较快视差，夜间自动融入月光色调） -->
    <div class="banner-layer layer-cat" :style="layerStyle(54, 4)" aria-hidden="true">
      <img :src="midCat" alt="" class="sprite-cat" decoding="async" />
    </div>

    <!-- Layer 4: 近景左右秋枫枝叶 + 纸灯笼（贴边锚定 + 足够出血余量，鼠标移到最边缘也不露裁切缝） -->
    <div class="banner-layer layer-fg-left" aria-hidden="true">
      <img :src="fgLeft" alt="" class="sprite-fg" :style="fgStyle(26, 4, -1)" decoding="async" />
    </div>
    <div class="banner-layer layer-fg-right" aria-hidden="true">
      <img :src="fgRight" alt="" class="sprite-fg" :style="fgStyle(26, 4, 1)" decoding="async" />
    </div>

    <!-- Layer 5: 60fps 飘落秋叶 / 夜间萤火虫粒子画布（受鼠标横向风速驱动） -->
    <canvas ref="canvasRef" class="banner-particles" aria-hidden="true" />

    <!-- 顶部可读性暗角（托住透明导航栏文字） -->
    <div class="banner-top-scrim" aria-hidden="true" />

    <!-- 左下角极简氛围徽记（不重复顶栏 EasyJob Logo，保留画幅通透感） -->
    <div class="banner-brand-shell" aria-hidden="true">
      <div class="banner-mood-pill" :style="layerStyle(12, 2)">
        <span class="banner-mood-dot" />
        <span>{{ isDarkMode ? '星夜视界 · 技术与灵感社区' : '秋日视界 · 技术与灵感社区' }}</span>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import bgDay from '@/assets/banner/bg-day.webp'
import bgNight from '@/assets/banner/bg-night.webp'
import fgLeft from '@/assets/banner/fg-left.webp'
import fgRight from '@/assets/banner/fg-right.webp'
import midBirds from '@/assets/banner/mid-birds.webp'
import midCat from '@/assets/banner/mid-cat.webp'

const stageRef = ref<HTMLElement>()
const canvasRef = ref<HTMLCanvasElement>()

// 归一化鼠标位移 [-1, 1]（平滑插值驱动多图层视差）
const px = ref(0)
const py = ref(0)
const isDarkMode = ref(false)
let targetX = 0
let targetY = 0
let currentX = 0
let currentY = 0
let pointerVelX = 0
let lastPointerClientX: number | null = null
let rafId = 0
let reducedMotion = false
let themeObserver: MutationObserver | undefined
let resizeObserver: ResizeObserver | undefined

interface Particle {
  x: number
  y: number
  vx: number
  vy: number
  size: number
  angle: number
  spin: number
  phase: number
  depth: number
  color: string
  alpha: number
}

const LEAF_COLORS = ['#e05a3a', '#eb7a35', '#f2a93b', '#c93c2e', '#f5c451']
let particles: Particle[] = []
let canvasW = 0
let canvasH = 0

function layerStyle(mx: number, my: number, baseScale = 1) {
  const tx = (-px.value * mx).toFixed(2)
  const ty = (-py.value * my).toFixed(2)
  return {
    transform: `translate3d(${tx}px, ${ty}px, 0) scale(${baseScale})`,
  }
}

function fgStyle(mx: number, my: number, side: number) {
  const tx = (-px.value * mx).toFixed(2)
  const ty = (-py.value * my).toFixed(2)
  const rot = (px.value * 1.0 * side).toFixed(2)
  return {
    transform: `translate3d(${tx}px, ${ty}px, 0) rotate(${rot}deg)`,
  }
}

function onPointerEnter(e: PointerEvent) {
  if (e.pointerType !== 'mouse' || reducedMotion) return
  lastPointerClientX = e.clientX
}

function onPointerMove(e: PointerEvent) {
  if (e.pointerType !== 'mouse' || reducedMotion || !stageRef.value) return
  const rect = stageRef.value.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  const nx = ((e.clientX - rect.left) / rect.width) * 2 - 1
  const ny = ((e.clientY - rect.top) / rect.height) * 2 - 1
  targetX = Math.max(-1, Math.min(1, nx))
  targetY = Math.max(-1, Math.min(1, ny))
  if (lastPointerClientX !== null) {
    const dx = e.clientX - lastPointerClientX
    pointerVelX = Math.max(-18, Math.min(18, pointerVelX * 0.65 + dx * 0.16))
  }
  lastPointerClientX = e.clientX
}

function onPointerLeave() {
  targetX = 0
  targetY = 0
  lastPointerClientX = null
}

function seedParticles(width: number, height: number) {
  const count = width < 640 ? 12 : 22
  particles = Array.from({ length: count }, (_, i) => {
    const depth = 0.45 + (i % 5) * 0.16
    return {
      x: Math.random() * width,
      y: Math.random() * height,
      vx: (0.28 + Math.random() * 0.45) * depth,
      vy: (0.25 + Math.random() * 0.45) * depth,
      size: (3.2 + Math.random() * 4.4) * depth,
      angle: Math.random() * Math.PI * 2,
      spin: (Math.random() - 0.5) * 0.032,
      phase: Math.random() * Math.PI * 2,
      depth,
      color: LEAF_COLORS[i % LEAF_COLORS.length],
      alpha: 0.48 + Math.random() * 0.42,
    }
  })
}

function syncCanvasSize() {
  const canvas = canvasRef.value
  const stage = stageRef.value
  if (!canvas || !stage) return
  const dpr = Math.min(window.devicePixelRatio || 1, 2)
  const w = Math.max(1, Math.round(stage.clientWidth))
  const h = Math.max(1, Math.round(stage.clientHeight))
  if (w === canvasW && h === canvasH) return
  canvasW = w
  canvasH = h
  canvas.width = Math.round(w * dpr)
  canvas.height = Math.round(h * dpr)
  const ctx = canvas.getContext('2d')
  if (ctx) ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  if (!particles.length) seedParticles(w, h)
}

function drawMapleLeaf(ctx: CanvasRenderingContext2D, r: number) {
  ctx.beginPath()
  ctx.moveTo(0, -r)
  ctx.quadraticCurveTo(r * 0.55, -r * 0.4, r * 0.92, -r * 0.15)
  ctx.quadraticCurveTo(r * 0.42, r * 0.28, r * 0.55, r * 0.82)
  ctx.quadraticCurveTo(0, r * 0.42, -r * 0.55, r * 0.82)
  ctx.quadraticCurveTo(-r * 0.42, r * 0.28, -r * 0.92, -r * 0.15)
  ctx.quadraticCurveTo(-r * 0.55, -r * 0.4, 0, -r)
  ctx.closePath()
  ctx.fill()
}

function renderParticles(now: number) {
  const canvas = canvasRef.value
  if (!canvas || !canvasW || !canvasH) return
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.clearRect(0, 0, canvasW, canvasH)

  const t = now * 0.001
  const breeze = pointerVelX * 0.22

  for (const p of particles) {
    if (isDarkMode.value) {
      // 夜间：暖金萤火虫轻柔漂浮闪烁
      p.x += p.vx * 0.35 + breeze * p.depth + Math.sin(t * 1.1 + p.phase) * 0.22
      p.y += Math.cos(t * 0.85 + p.phase) * 0.24 - 0.08 * p.depth
      if (p.x > canvasW + 16) p.x = -16
      if (p.x < -16) p.x = canvasW + 16
      if (p.y < -12) p.y = canvasH + 12
      if (p.y > canvasH + 12) p.y = -12

      const pulse = 0.38 + 0.62 * (0.5 + 0.5 * Math.sin(t * 2.4 + p.phase))
      const glowR = p.size * 2.1
      const grad = ctx.createRadialGradient(p.x, p.y, 0.5, p.x, p.y, glowR)
      grad.addColorStop(0, `rgba(255, 232, 148, ${(p.alpha * pulse).toFixed(3)})`)
      grad.addColorStop(0.45, `rgba(255, 184, 72, ${(p.alpha * pulse * 0.45).toFixed(3)})`)
      grad.addColorStop(1, 'rgba(255, 184, 72, 0)')
      ctx.fillStyle = grad
      ctx.beginPath()
      ctx.arc(p.x, p.y, glowR, 0, Math.PI * 2)
      ctx.fill()
    } else {
      // 日间：秋日红枫与金叶随微风翻飞飘落
      p.x += p.vx + breeze * p.depth + Math.sin(t * 1.4 + p.phase) * 0.35
      p.y += p.vy + Math.abs(breeze) * 0.04
      p.angle += p.spin + breeze * 0.004
      if (p.x > canvasW + 20) p.x = -20
      if (p.x < -20) p.x = canvasW + 20
      if (p.y > canvasH + 20) {
        p.y = -14
        p.x = Math.random() * canvasW
      }

      const flip = 0.55 + 0.45 * Math.abs(Math.cos(t * 1.9 + p.phase))
      ctx.save()
      ctx.translate(p.x, p.y)
      ctx.rotate(p.angle)
      ctx.scale(1, flip)
      ctx.globalAlpha = p.alpha
      ctx.fillStyle = p.color
      drawMapleLeaf(ctx, p.size)
      ctx.restore()
    }
  }
}

function tick(now: number) {
  // 阻尼弹簧平滑插值
  currentX += (targetX - currentX) * 0.09
  currentY += (targetY - currentY) * 0.09
  pointerVelX *= 0.92
  if (Math.abs(currentX - px.value) > 0.0005 || Math.abs(currentY - py.value) > 0.0005) {
    px.value = currentX
    py.value = currentY
  }
  if (!reducedMotion && !document.hidden) {
    renderParticles(now)
  }
  rafId = window.requestAnimationFrame(tick)
}

function syncTheme() {
  isDarkMode.value = document.documentElement.classList.contains('dark')
}

onMounted(() => {
  reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  syncTheme()
  themeObserver = new MutationObserver(syncTheme)
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] })

  syncCanvasSize()
  if (stageRef.value) {
    resizeObserver = new ResizeObserver(syncCanvasSize)
    resizeObserver.observe(stageRef.value)
  }

  if (!reducedMotion) {
    rafId = window.requestAnimationFrame(tick)
  }
})

onBeforeUnmount(() => {
  if (rafId) window.cancelAnimationFrame(rafId)
  themeObserver?.disconnect()
  resizeObserver?.disconnect()
})
</script>

<style scoped>
.home-parallax-banner {
  position: relative;
  width: 100%;
  height: clamp(168px, 13.5vw, 206px);
  overflow: hidden;
  background: #232734;
  user-select: none;
  isolation: isolate;
  box-shadow: inset 0 -1px 0 rgba(0, 0, 0, 0.12);
}

.banner-layer {
  position: absolute;
  inset: 0;
  pointer-events: none;
  will-change: transform;
}

/* Layer 0: 全景底图，左右留足 8% 视差余量 */
.layer-bg {
  left: -4.5%;
  right: -4.5%;
  top: -5%;
  bottom: -5%;
  inset: -5% -4.5%;
}

.banner-bg-img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  object-position: center 56%;
  display: block;
}

.banner-bg-img.is-night {
  opacity: 0;
  transition: opacity 550ms ease;
}

.home-parallax-banner.is-dark .banner-bg-img.is-night {
  opacity: 1;
}

/* Layer 1: 阳光光束 & 夜间灯笼光晕 */
.sunbeam {
  position: absolute;
  top: -20%;
  width: 18%;
  height: 150%;
  background: linear-gradient(
    180deg,
    rgba(255, 241, 200, 0.24) 0%,
    rgba(255, 224, 158, 0.08) 58%,
    transparent 100%
  );
  transform: rotate(-28deg);
  filter: blur(10px);
  transition: opacity 550ms ease;
}

.sunbeam-1 { left: 16%; opacity: 0.9; }
.sunbeam-2 { left: 32%; width: 12%; opacity: 0.65; }

.home-parallax-banner.is-dark .sunbeam {
  opacity: 0;
}

.lantern-night-halo {
  position: absolute;
  right: 4.5%;
  top: 30%;
  width: 170px;
  height: 170px;
  border-radius: 50%;
  background: radial-gradient(circle, rgba(255, 186, 82, 0.42) 0%, rgba(255, 148, 52, 0.14) 45%, transparent 72%);
  opacity: 0;
  transition: opacity 550ms ease;
  animation: lantern-breathe 3.8s ease-in-out infinite;
}

.home-parallax-banner.is-dark .lantern-night-halo {
  opacity: 1;
}

@keyframes lantern-breathe {
  0%, 100% { transform: scale(0.96); }
  50% { transform: scale(1.06); }
}

/* Layer 2: 空中飞鸟 */
.layer-birds {
  z-index: 2;
}

.sprite-birds {
  position: absolute;
  left: 25%;
  top: 16%;
  height: 35%;
  width: auto;
  filter: drop-shadow(0 3px 6px rgba(40, 24, 12, 0.22));
  animation: birds-glide 6.5s ease-in-out infinite;
  transition: filter 550ms ease, opacity 550ms ease;
}

.home-parallax-banner.is-dark .sprite-birds {
  filter: brightness(0.62) contrast(1.08) drop-shadow(0 2px 6px rgba(0, 0, 0, 0.5));
  opacity: 0.72;
}

@keyframes birds-glide {
  0%, 100% { transform: translate3d(0, 0, 0); }
  50% { transform: translate3d(7px, -4px, 0); }
}

/* Layer 3: 中景木桩橘猫 */
.layer-cat {
  z-index: 3;
}

.sprite-cat {
  position: absolute;
  right: 17.5%;
  bottom: -10px;
  height: 67%;
  width: auto;
  filter: drop-shadow(0 4px 10px rgba(32, 18, 8, 0.34));
  transition: filter 550ms ease;
}

.home-parallax-banner.is-dark .sprite-cat {
  filter: brightness(0.76) saturate(0.92) drop-shadow(0 2px 12px rgba(255, 178, 82, 0.24));
}

/* Layer 4: 左右近景枫叶枝干 + 纸灯笼 */
.layer-fg-left,
.layer-fg-right {
  z-index: 4;
}

.layer-fg-left .sprite-fg {
  position: absolute;
  left: -36px;
  top: -16px;
  height: 122%;
  width: auto;
  transform-origin: 0% 0%;
  will-change: transform;
  filter: drop-shadow(3px 6px 10px rgba(20, 10, 4, 0.28));
  transition: filter 550ms ease;
}

.layer-fg-right .sprite-fg {
  position: absolute;
  right: -36px;
  top: -16px;
  height: 122%;
  width: auto;
  transform-origin: 100% 0%;
  will-change: transform;
  filter: drop-shadow(-3px 6px 10px rgba(20, 10, 4, 0.3));
  transition: filter 550ms ease;
}

.home-parallax-banner.is-dark .layer-fg-left .sprite-fg {
  filter: brightness(0.72) contrast(1.06) drop-shadow(3px 6px 10px rgba(0, 0, 0, 0.55));
}

.home-parallax-banner.is-dark .layer-fg-right .sprite-fg {
  filter: brightness(0.84) saturate(1.06) drop-shadow(-2px 4px 14px rgba(255, 168, 66, 0.32));
}

/* Layer 5: 动态落叶 / 萤火虫粒子画布 */
.banner-particles {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  z-index: 5;
  pointer-events: none;
}

/* 顶部渐变暗角，保障白色导航文字清晰度 */
.banner-top-scrim {
  position: absolute;
  inset: 0 0 auto 0;
  height: 92px;
  z-index: 6;
  pointer-events: none;
  background: linear-gradient(180deg, rgba(12, 16, 26, 0.54) 0%, rgba(12, 16, 26, 0.2) 58%, transparent 100%);
}

/* 左下角极简氛围徽记 */
.banner-brand-shell {
  position: relative;
  z-index: 7;
  max-width: 1480px;
  height: 100%;
  margin: 0 auto;
  padding: 0 clamp(18px, 3vw, 44px) 16px;
  display: flex;
  align-items: flex-end;
  pointer-events: none;
}

.banner-mood-pill {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 5px 12px;
  border-radius: 999px;
  background: rgba(18, 22, 32, 0.36);
  border: 1px solid rgba(255, 255, 255, 0.22);
  backdrop-filter: blur(8px);
  color: rgba(255, 255, 255, 0.94);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.06em;
  text-shadow: 0 1px 4px rgba(0, 0, 0, 0.35);
  will-change: transform;
}

.banner-mood-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #ffb74d;
  box-shadow: 0 0 8px rgba(255, 183, 77, 0.9);
}

.home-parallax-banner.is-dark .banner-mood-dot {
  background: #ffd97d;
  box-shadow: 0 0 10px rgba(255, 217, 125, 0.95);
}

@media (max-width: 1024px) {
  .sprite-cat {
    right: 11%;
    height: 58%;
  }
  .sprite-birds {
    left: 20%;
    height: 30%;
  }
}

@media (max-width: 768px) {
  .home-parallax-banner {
    height: 146px;
  }
  .layer-fg-left .sprite-fg {
    left: -20px;
    top: -8px;
    height: 98%;
  }
  .layer-fg-right .sprite-fg {
    right: -18px;
    top: -8px;
    height: 98%;
  }
  .sprite-cat {
    right: 8%;
    height: 52%;
  }
  .sprite-birds {
    display: none;
  }
  .banner-brand-shell {
    padding: 0 16px 12px;
  }
  .banner-mood-pill {
    padding: 4px 10px;
    font-size: 11px;
  }
}

@media (max-width: 520px) {
  .home-parallax-banner {
    height: 132px;
  }
  .layer-fg-left .sprite-fg {
    left: -28px;
    height: 82%;
  }
  .layer-fg-right .sprite-fg {
    right: -24px;
    height: 84%;
  }
  .sprite-cat {
    right: 10%;
    height: 46%;
  }
}

@media (prefers-reduced-motion: reduce) {
  .sprite-birds,
  .lantern-night-halo {
    animation: none;
  }
}
</style>
