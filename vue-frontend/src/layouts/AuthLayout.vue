<template>
  <div class="auth-root">
    <!-- 整页淡紫星光氛围装饰（覆盖全屏，无视觉边界） -->
    <div class="auth-decor">
      <div class="hero-glow hero-glow-1"></div>
      <div class="hero-glow hero-glow-2"></div>
      <span class="star s1"></span>
      <span class="star s2"></span>
      <span class="star s3"></span>
      <span class="star s4"></span>
      <span class="star s5"></span>
      <span class="star s6"></span>
    </div>

    <!-- 左侧品牌区：纯内容布局，无视觉边界 -->
    <aside class="auth-hero">
      <!-- 左上角 slogan -->
      <p class="hero-slogan-top">让每一次学习，<br />都有清晰的方向</p>

      <!-- 中央内容块（整体略上移）：logo + 品牌名 -->
      <div class="hero-stage">
        <img src="/zhitu-logo.png" class="hero-logo" alt="知途AI" />
        <div class="hero-meta">
          <h1 class="hero-brand">知途AI</h1>
          <p class="hero-tagline">
            <span class="brand-dot"></span>
            学习诊断 · 进步可见
          </p>
        </div>
      </div>
    </aside>

    <!-- 右侧表单区：无明显边界 -->
    <main class="auth-main">
      <div class="auth-card">
        <div class="auth-mobile-head">
          <img src="/zhitu-logo.png" class="mobile-logo" alt="知途AI" />
          <span class="mobile-name">知途AI</span>
        </div>
        <slot />
      </div>
    </main>
  </div>
</template>

<style scoped>
.auth-root {
  position: relative;
  min-height: 100vh;
  display: flex;
  overflow: hidden;
  /* 整个界面统一平台浅蓝背景，无视觉边界 */
  background: linear-gradient(135deg, #eff6ff 0%, #f5f7fb 60%, #fafbff 100%);
}

/* 整页淡紫星光氛围（绝对全屏，左右两侧都有，不形成区域边界） */
.auth-decor {
  position: absolute;
  inset: 0;
  pointer-events: none;
  z-index: 0;
}
.hero-glow {
  position: absolute;
  border-radius: 50%;
  filter: blur(100px);
  pointer-events: none;
}
.hero-glow-1 { width: 380px; height: 380px; background: #c7d2fe; opacity: 0.50; top: -120px; left: 8%; }
.hero-glow-2 { width: 340px; height: 340px; background: #ddd6fe; opacity: 0.42; bottom: -140px; right: 10%; }

/* 星光点缀（分布全屏） */
.star {
  position: absolute;
  width: 3px; height: 3px;
  border-radius: 50%;
  background: #a5b4fc;
  box-shadow: 0 0 6px rgba(165, 180, 252, 0.9);
  opacity: 0.7;
  animation: twinkle 3.5s ease-in-out infinite;
}
.s1 { top: 16%; left: 22%; }
.s2 { top: 28%; left: 64%; animation-delay: 0.6s; }
.s3 { top: 48%; left: 12%; animation-delay: 1.2s; }
.s4 { top: 62%; left: 70%; animation-delay: 1.8s; }
.s5 { top: 38%; left: 88%; animation-delay: 2.4s; }
.s6 { top: 74%; left: 44%; animation-delay: 3s; }
@keyframes twinkle {
  0%, 100% { opacity: 0.25; transform: scale(0.8); }
  50% { opacity: 0.9; transform: scale(1.3); }
}

/* ── 左侧品牌区：纯内容块，无任何背景/边框 ── */
.auth-hero {
  position: relative;
  z-index: 1;
  flex: 1 1 54%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 56px 48px 48px;
  /* 不设 background、border、box-shadow —— 与整体同背景，逻辑上划分 */
}

/* 左上 slogan */
.hero-slogan-top {
  position: absolute;
  top: 84px;
  left: 96px;
  margin: 0;
  font-size: 14px;
  line-height: 1.8;
  color: #4b5563;
  font-weight: 500;
  letter-spacing: 0.5px;
}

/* 中央内容块：logo + 品牌名，与登录框同步上移保持中线齐平；仅水平向右（向内）位移 */
.hero-stage {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
  margin-top: -64px;
  transform: translateX(44px);
}
.hero-logo {
  display: block;
  width: 100%;
  max-width: 360px;
  height: auto;
  object-fit: contain;
  filter: drop-shadow(0 14px 28px rgba(109, 78, 246, 0.20));
}

/* 下方品牌名 + 副文案 */
.hero-meta {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
}
.hero-brand {
  font-size: 30px;
  font-weight: 800;
  letter-spacing: 4px;
  line-height: 1.1;
  margin: 0;
  background: linear-gradient(90deg, #4f46e5 0%, #6d4ef6 60%, #8b5cf6 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}
.hero-tagline {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: #6b7280;
  letter-spacing: 1.5px;
  margin: 0;
}
.brand-dot {
  width: 6px; height: 6px; border-radius: 50%;
  background: #fbbf24;
  box-shadow: 0 0 8px rgba(251, 191, 36, 0.7);
}

/* ── 右侧表单区：无明显边界，整体向中线靠拢 ── */
.auth-main {
  position: relative;
  z-index: 1;
  flex: 1 1 46%;
  display: flex;
  align-items: center;
  justify-content: flex-start;
  padding: 24px 24px 24px 6%;
}
.auth-card {
  width: 100%;
  max-width: 380px;
  background: rgba(255, 255, 255, 0.55);
  border: 1px solid rgba(229, 231, 235, 0.6);
  border-radius: 16px;
  box-shadow: 0 8px 32px rgba(99, 102, 241, 0.06);
  padding: 32px 32px 28px;
  backdrop-filter: blur(8px);
}
.auth-mobile-head {
  display: none;
  align-items: center;
  gap: 10px;
  justify-content: center;
  margin-bottom: 18px;
}
.mobile-logo {
  width: 36px; height: 36px;
  border-radius: 8px;
}
.mobile-name { font-size: 16px; font-weight: 700; color: #1e293b; letter-spacing: 2px; }

/* ── 响应式 ── */
@media (max-width: 900px) {
  .auth-hero { display: none; }
  .auth-main { flex-basis: 100%; }
  .auth-mobile-head { display: flex; }
  .auth-card { background: #ffffff; backdrop-filter: none; }
}
@media (max-width: 1100px) {
  .hero-slogan-top { top: 60px; left: 64px; font-size: 13px; }
  .hero-logo { max-width: 300px; }
  .hero-brand { font-size: 26px; }
}
</style>