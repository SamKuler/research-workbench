<script setup lang="ts">
defineProps<{ heading: string }>();

// Project a sampled surface into the illustration's coordinate system.
function point(x: number, y: number) {
  const peak = (u: number, v: number) => Math.exp(-(u * u + v * v));
  const z = 185 * peak((x - 0.25) * 3.3, (y + 0.24) * 2.8)
    + 100 * peak((x + 0.55) * 3.8, (y - 0.1) * 3.4)
    - 46 * peak(x * 3, (y - 0.4) * 3.6);
  return [360 + x * 226 + y * 115, 267 + y * 101 - x * 49 - z];
}

function trace(index: number, across: boolean) {
  const offset = index / 20 - 1;
  return Array.from({ length: 81 }, (_, step) => {
    const t = step / 40 - 1;
    const [x, y] = across ? point(t, offset) : point(offset, t);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(' ');
}
const markers = [[0.25, -0.25], [-0.55, 0.1], [0.55, 0.35]].map(([x, y]) => point(x, y));
</script>

<template>
  <main class="login-screen">
    <div class="login-context">
      <div class="login-brand">
        <img src="/workbench.svg" alt="" width="48" height="48" />
        <h1>研究工作台</h1>
        <p>跟踪实验进度，整理文献、数据与研究报告。</p>
      </div>
      <svg v-once class="surface-plot" viewBox="0 0 720 445" fill="none" aria-hidden="true">
        <defs>
          <linearGradient id="surface-ink" x1="0" y1="36" x2="0" y2="420" gradientUnits="userSpaceOnUse">
            <stop stop-color="#8df9e1" />
            <stop offset=".55" stop-color="#57bed7" />
            <stop offset="1" stop-color="#356c92" />
          </linearGradient>
        </defs>
        <g stroke="url(#surface-ink)" stroke-width="1">
          <polyline v-for="n in 41" :key="`row-${n}`" :points="trace(n - 1, true)" stroke-opacity=".82" />
          <polyline v-for="n in 41" :key="`column-${n}`" :points="trace(n - 1, false)" stroke-opacity=".42" />
        </g>
        <g v-for="([x, y], index) in markers" :key="index" :transform="`translate(${x} ${y})`">
          <path d="M0 -40V0" stroke="#9aece7" stroke-dasharray="3 4" />
          <circle r="10" stroke="#9aece7" stroke-opacity=".65" />
          <circle r="4" fill="#e0fffc" />
        </g>
      </svg>
    </div>
    <section class="login-form" aria-labelledby="auth-heading">
      <h2 id="auth-heading">{{ heading }}</h2>
      <slot />
    </section>
  </main>
</template>

<style scoped>
.login-screen {
  min-height: 100dvh;
  display: grid;
  grid-template-columns: 47% 1fr;
}
.login-context {
  background: #102e40;
  color: #fff;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: clamp(24px, 6vh, 72px);
  padding-block: 48px;
}
.login-brand { margin-inline: 12%; }
.login-brand img { display: block; }
.login-brand h1 {
  font-size: clamp(34px, 3.2vw, 54px);
  margin: 22px 0 12px;
}
.login-brand p { margin: 0; font-size: 16px; line-height: 1.75; color: #c2d7e2; }
.surface-plot { width: 98%; max-height: 46vh; align-self: center; }
.login-form {
  align-self: center;
  justify-self: center;
  width: min(380px, calc(100% - 64px));
  display: grid;
  gap: var(--form-gap);
  padding-block: 40px;
  overflow-wrap: anywhere;
}
.login-form h2 { font-size: 26px; margin: 0 0 8px; }
.login-form :deep(p) { margin-bottom: 0; }
.login-form :deep(input) { min-height: 46px; }
.login-form :deep(.primary) { min-height: 46px; font-size: 15px; }
.login-form :deep(.app-disclosure) { padding-top: 12px; border-top: 1px solid var(--border); }
@media (max-width: 740px) {
  .login-screen { grid-template-columns: 1fr; grid-template-rows: auto 1fr; }
  .login-context { position: relative; overflow: hidden; padding: 0; min-height: 104px; }
  .login-brand { display: flex; gap: 12px; align-items: center; margin: 0 24px; }
  .login-brand h1 { margin: 0; font-size: 23px; }
  .login-brand img { width: 36px; height: 36px; }
  .login-brand p { display: none; }
  .surface-plot { position: absolute; width: 280px; left: max(52%, 184px); bottom: -66px; }
  .login-form { align-self: start; width: min(380px, calc(100% - 48px)); }
  .login-form h2 { font-size: 22px; }
  .login-form :deep(input) { font-size: 16px; }
}
</style>
