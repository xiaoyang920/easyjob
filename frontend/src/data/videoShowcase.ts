export type VideoTheme = 'coral' | 'violet' | 'lime'

export interface VideoChapter {
  timeSec: number
  label: string
  summary: string
}

export interface VideoTranscriptLine {
  startSec: number
  endSec: number
  text: string
}

export interface VideoCommentItem {
  id: string
  author: string
  avatarTone: VideoTheme
  createdAt: string
  content: string
  likes: number
  isAi?: boolean
  timestampSec?: number
}

export interface ShowcaseVideo {
  id: string
  title: string
  summary: string
  description: string
  category: string
  tags: string[]
  durationSec: number
  publishedAt: string
  publishedOrder: number
  views: number
  danmakuCount: number
  likes: number
  favorites: number
  hls: boolean
  maxQuality: '1080p' | '720p'
  theme: VideoTheme
  coverCode: string
  coverMetric: string
  coverUrl: string
  highlightBadge?: string
  recommendationReason: string
  author: {
    id: string
    name: string
    role: string
    followers: number
    tone: VideoTheme
  }
  aiSummary: string[]
  chapters: VideoChapter[]
  transcript: VideoTranscriptLine[]
  comments: VideoCommentItem[]
}

function escapeXml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;')
}

type CoverMotif = 'nodes' | 'bars' | 'hls' | 'funnel' | 'editor' | 'pulse' | 'bucket' | 'stream'

interface CoverPosterOptions {
  bgStart: string
  bgEnd: string
  glow: string
  accent: string
  accentText: string
  textColor?: string
  subColor?: string
  kicker: string
  title: string
  subtitle: string
  badge: string
  motif: CoverMotif
  light?: boolean
}

function renderCoverMotif(motif: CoverMotif, accent: string, light: boolean): string {
  const stroke = light ? 'rgba(17,17,15,0.16)' : 'rgba(255,255,255,0.18)'
  const softFill = light ? 'rgba(17,17,15,0.06)' : 'rgba(255,255,255,0.08)'
  switch (motif) {
    case 'nodes':
      return `<g transform="translate(388,48)">
        <rect x="0" y="18" width="210" height="194" rx="18" fill="${softFill}" stroke="${stroke}" stroke-width="1.5"/>
        <line x1="60" y1="68" x2="152" y2="96" stroke="${accent}" stroke-width="2.5" stroke-dasharray="5 5"/>
        <line x1="60" y1="68" x2="72" y2="158" stroke="${stroke}" stroke-width="2"/>
        <line x1="152" y1="96" x2="146" y2="168" stroke="${accent}" stroke-width="2.5"/>
        <line x1="72" y1="158" x2="146" y2="168" stroke="${stroke}" stroke-width="2"/>
        <circle cx="60" cy="68" r="18" fill="${accent}"/>
        <circle cx="152" cy="96" r="14" fill="${softFill}" stroke="${accent}" stroke-width="3"/>
        <circle cx="72" cy="158" r="13" fill="${softFill}" stroke="${stroke}" stroke-width="2.5"/>
        <circle cx="146" cy="168" r="17" fill="${accent}" fill-opacity="0.88"/>
        <rect x="24" y="34" width="66" height="8" rx="4" fill="${stroke}"/>
        <rect x="20" y="196" width="170" height="6" rx="3" fill="${accent}" fill-opacity="0.45"/>
      </g>`
    case 'bars':
      return `<g transform="translate(396,52)">
        <rect x="0" y="14" width="204" height="194" rx="18" fill="${softFill}" stroke="${stroke}" stroke-width="1.5"/>
        <rect x="24" y="128" width="24" height="54" rx="6" fill="${stroke}"/>
        <rect x="58" y="96" width="24" height="86" rx="6" fill="${stroke}"/>
        <rect x="92" y="64" width="24" height="118" rx="6" fill="${accent}" fill-opacity="0.65"/>
        <rect x="126" y="42" width="24" height="140" rx="6" fill="${accent}"/>
        <rect x="160" y="78" width="20" height="104" rx="6" fill="${accent}" fill-opacity="0.48"/>
        <path d="M24 120 L70 88 L104 60 L138 36 L172 64" fill="none" stroke="${accent}" stroke-width="3" stroke-linecap="round"/>
        <circle cx="138" cy="36" r="5" fill="#ffffff"/>
      </g>`
    case 'hls':
      return `<g transform="translate(384,60)">
        <rect x="0" y="0" width="214" height="186" rx="16" fill="${softFill}" stroke="${stroke}" stroke-width="1.5"/>
        <rect x="18" y="24" width="178" height="28" rx="8" fill="${accent}"/>
        <rect x="18" y="64" width="136" height="22" rx="7" fill="${accent}" fill-opacity="0.58"/>
        <rect x="18" y="98" width="160" height="22" rx="7" fill="${stroke}"/>
        <rect x="18" y="134" width="54" height="26" rx="6" fill="${accent}" fill-opacity="0.88"/>
        <rect x="78" y="134" width="54" height="26" rx="6" fill="${accent}" fill-opacity="0.52"/>
        <rect x="138" y="134" width="58" height="26" rx="6" fill="${stroke}"/>
        <polygon points="168,31 180,38 168,45" fill="#11110f"/>
      </g>`
    case 'funnel':
      return `<g transform="translate(388,54)">
        <rect x="0" y="10" width="210" height="192" rx="18" fill="${softFill}" stroke="${stroke}" stroke-width="1.5"/>
        <polygon points="22,42 188,42 160,82 50,82" fill="${accent}" fill-opacity="0.35" stroke="${accent}" stroke-width="2"/>
        <polygon points="50,92 160,92 136,132 74,132" fill="${accent}" fill-opacity="0.65" stroke="${accent}" stroke-width="2"/>
        <polygon points="74,142 136,142 120,178 90,178" fill="${accent}"/>
        <line x1="22" y1="62" x2="188" y2="62" stroke="#ffffff" stroke-opacity="0.25" stroke-dasharray="4 4"/>
        <circle cx="105" cy="160" r="6" fill="#ffffff"/>
      </g>`
    case 'editor':
      return `<g transform="translate(386,56)">
        <rect x="0" y="0" width="212" height="190" rx="16" fill="${softFill}" stroke="${stroke}" stroke-width="1.5"/>
        <circle cx="20" cy="20" r="5" fill="#ff5f56"/>
        <circle cx="36" cy="20" r="5" fill="#ffbd2e"/>
        <circle cx="52" cy="20" r="5" fill="#27c93f"/>
        <rect x="18" y="42" width="112" height="12" rx="4" fill="${accent}"/>
        <rect x="18" y="66" width="174" height="10" rx="4" fill="${stroke}"/>
        <rect x="18" y="86" width="144" height="10" rx="4" fill="${stroke}"/>
        <rect x="18" y="108" width="174" height="28" rx="8" fill="${accent}" fill-opacity="0.25" stroke="${accent}" stroke-width="1.8"/>
        <rect x="28" y="118" width="96" height="8" rx="4" fill="${accent}"/>
        <rect x="18" y="150" width="84" height="20" rx="6" fill="${stroke}"/>
        <rect x="110" y="150" width="82" height="20" rx="6" fill="${accent}" fill-opacity="0.72"/>
      </g>`
    case 'pulse':
      return `<g transform="translate(386,56)">
        <rect x="0" y="0" width="212" height="190" rx="18" fill="${softFill}" stroke="${stroke}" stroke-width="1.5"/>
        <path d="M12 106 H54 L72 52 L98 152 L120 74 L142 126 L160 106 H200" fill="none" stroke="${accent}" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>
        <circle cx="72" cy="52" r="6" fill="#ff6b6b"/>
        <circle cx="98" cy="152" r="6" fill="${accent}"/>
        <rect x="20" y="22" width="70" height="8" rx="4" fill="${stroke}"/>
        <rect x="20" y="164" width="172" height="8" rx="4" fill="${stroke}"/>
      </g>`
    case 'bucket':
      return `<g transform="translate(390,56)">
        <rect x="0" y="0" width="208" height="190" rx="18" fill="${softFill}" stroke="${stroke}" stroke-width="1.5"/>
        <rect x="44" y="42" width="120" height="114" rx="16" fill="none" stroke="${accent}" stroke-width="3.5"/>
        <rect x="56" y="116" width="96" height="28" rx="8" fill="${accent}"/>
        <rect x="56" y="84" width="96" height="24" rx="8" fill="${accent}" fill-opacity="0.58"/>
        <circle cx="76" cy="24" r="9" fill="${accent}"/>
        <circle cx="104" cy="20" r="8" fill="${accent}" fill-opacity="0.6"/>
        <circle cx="132" cy="26" r="7" fill="${stroke}"/>
        <rect x="26" y="168" width="156" height="6" rx="3" fill="${stroke}"/>
      </g>`
    case 'stream':
      return `<g transform="translate(386,58)">
        <rect x="0" y="0" width="212" height="186" rx="18" fill="${softFill}" stroke="${stroke}" stroke-width="1.5"/>
        <rect x="18" y="22" width="84" height="14" rx="7" fill="${accent}"/>
        <rect x="18" y="46" width="158" height="11" rx="5.5" fill="${stroke}"/>
        <rect x="18" y="66" width="132" height="11" rx="5.5" fill="${stroke}"/>
        <rect x="18" y="96" width="176" height="24" rx="8" fill="${accent}" fill-opacity="0.28" stroke="${accent}" stroke-width="1.8"/>
        <rect x="18" y="132" width="112" height="11" rx="5.5" fill="${stroke}"/>
        <rect x="18" y="152" width="144" height="11" rx="5.5" fill="${accent}" fill-opacity="0.65"/>
        <circle cx="176" cy="157" r="7" fill="${accent}"/>
      </g>`
  }
}

function buildCoverPoster(opts: CoverPosterOptions): string {
  const light = Boolean(opts.light)
  const textColor = opts.textColor ?? (light ? '#151412' : '#ffffff')
  const subColor = opts.subColor ?? (light ? '#4d483e' : 'rgba(255,255,255,0.82)')
  const gridColor = light ? 'rgba(17,17,15,0.045)' : 'rgba(255,255,255,0.06)'
  const badgeBg = light ? 'rgba(17,17,15,0.08)' : 'rgba(0,0,0,0.38)'
  const badgeStroke = light ? 'rgba(17,17,15,0.16)' : 'rgba(255,255,255,0.22)'
  const safeId = escapeXml(opts.kicker.replace(/[^a-zA-Z0-9]/g, '') || 'cv')
  const titleLines = opts.title.split('\n')
  const titleY = titleLines.length > 1 ? 132 : 148
  const titleSvg = titleLines
    .map(
      (line, i) =>
        `<tspan x="34" dy="${i === 0 ? 0 : 48}">${escapeXml(line)}</tspan>`,
    )
    .join('')

  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 360" width="640" height="360">
  <defs>
    <linearGradient id="bg-${safeId}" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="${opts.bgStart}"/>
      <stop offset="100%" stop-color="${opts.bgEnd}"/>
    </linearGradient>
    <radialGradient id="gl-${safeId}" cx="82%" cy="22%" r="68%">
      <stop offset="0%" stop-color="${opts.glow}" stop-opacity="0.72"/>
      <stop offset="100%" stop-color="${opts.glow}" stop-opacity="0"/>
    </radialGradient>
    <pattern id="gr-${safeId}" width="32" height="32" patternUnits="userSpaceOnUse">
      <path d="M 32 0 L 0 0 0 32" fill="none" stroke="${gridColor}" stroke-width="1"/>
    </pattern>
  </defs>
  <rect width="640" height="360" fill="url(#bg-${safeId})"/>
  <rect width="640" height="360" fill="url(#gl-${safeId})"/>
  <rect width="640" height="360" fill="url(#gr-${safeId})"/>
  ${renderCoverMotif(opts.motif, opts.accent, light)}
  <g>
    <rect x="34" y="34" width="${Math.max(94, opts.kicker.length * 11 + 26)}" height="28" rx="14" fill="${badgeBg}" stroke="${badgeStroke}" stroke-width="1.2"/>
    <circle cx="49" cy="48" r="4" fill="${opts.accent}"/>
    <text x="61" y="52.5" font-family="PingFang SC, Hiragino Sans GB, Microsoft YaHei, system-ui, sans-serif" font-size="13" font-weight="700" fill="${textColor}">${escapeXml(opts.kicker)}</text>
  </g>
  <text x="34" y="${titleY}" font-family="PingFang SC, Hiragino Sans GB, Microsoft YaHei, system-ui, sans-serif" font-size="40" font-weight="900" letter-spacing="-1" fill="${textColor}">${titleSvg}</text>
  <text x="34" y="${titleLines.length > 1 ? 222 : 196}" font-family="PingFang SC, Hiragino Sans GB, Microsoft YaHei, system-ui, sans-serif" font-size="17" font-weight="600" fill="${subColor}">${escapeXml(opts.subtitle)}</text>
  <g transform="translate(34,252)">
    <rect x="0" y="0" width="${Math.max(118, opts.badge.length * 12 + 30)}" height="32" rx="8" fill="${opts.accent}"/>
    <text x="15" y="21.5" font-family="PingFang SC, Hiragino Sans GB, Microsoft YaHei, system-ui, sans-serif" font-size="14" font-weight="800" fill="${opts.accentText}">${escapeXml(opts.badge)}</text>
  </g>
</svg>`

  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`
}

export function formatVideoTime(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds))
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`
}

export function formatCompactCount(value: number): string {
  if (value >= 10000) return `${(value / 10000).toFixed(1)}万`
  return String(value)
}

export const SHOWCASE_VIDEOS: ShowcaseVideo[] = [
  {
    id: 'vid-collab-ot',
    title: '从零拆解 EasyJob 多人实时协作：ProseMirror Step 定序与动态节点租约',
    summary: '深入讲解客户端 Rebase 保护、无状态 Node 校验器、增量快照与跨实例两阶段送审冻结。',
    description:
      '本期实战录屏完整拆解 EasyJob 多人协作引擎的核心架构：为什么放弃脆弱的 HTML↔Delta 转换，改用 ProseMirror 原生 Step 与 56 行无状态校验进程；如何通过 MySQL UTC 租约 + 单调时钟安全窗实现动态扩缩容下的零分叉协同。',
    category: '后端',
    tags: ['多人协作', 'ProseMirror', '分布式锁', 'Java'],
    durationSec: 842,
    publishedAt: '2 天前',
    publishedOrder: 8,
    views: 12840,
    danmakuCount: 318,
    likes: 642,
    favorites: 418,
    hls: true,
    maxQuality: '1080p',
    theme: 'coral',
    coverCode: 'STEP · OT · LEASE',
    coverMetric: '5端 450批 0分叉',
    coverUrl: buildCoverPoster({
      bgStart: '#182c4f',
      bgEnd: '#0d1a33',
      glow: '#ff7a59',
      accent: '#ff8a65',
      accentText: '#141312',
      kicker: 'OT 协同架构',
      title: '多人实时协作\n0 分叉实战',
      subtitle: 'ProseMirror Step · MySQL 动态租约',
      badge: '5 端压测 450 批',
      motif: 'nodes',
    }),
    highlightBadge: '1.3万播放',
    recommendationReason: '架构精选',
    author: {
      id: '101',
      name: '林深 · 系统架构',
      role: '后端与协同引擎作者',
      followers: 2840,
      tone: 'coral',
    },
    aiSummary: [
      '采用「Java 独占版本号 + 极薄 Node 校验进程共享 Schema」架构，避免前后端文档结构漂移。',
      '提交批次先在锁外完成校验和哈希计算，再进短事务 FOR UPDATE 串行化，绝不在数据库行锁内发起网络调用。',
      '通过每 100 批 / 30 秒增量快照 + Caffeine 热文档缓存，大幅降低高频编辑时的 MySQL 写放大。',
      '动态扩缩容基于 MySQL 15 秒租约与 JVM 12 秒单调时钟安全窗，送审前执行两阶段排空冻结并在事务内复核有效节点名单。',
    ],
    chapters: [
      { timeSec: 0, label: '为什么放弃 Delta 转向原生 Step', summary: '对比富文本树结构与纯文本差异模型，说明表格与嵌套块痛点。' },
      { timeSec: 165, label: '锁外校验 + 短事务定序', summary: '解析 DraftCollabStore 的无锁预演与幂等 request_hash 校验。' },
      { timeSec: 390, label: '客户端 Rebase 与撤销保护', summary: '展示如何拦截误删他人内容的 Ctrl+Z 与表格几何校验。' },
      { timeSec: 610, label: '动态集群租约与排空冻结', summary: '演示扩缩容途中送审回滚 409 与网络分区兜底同步。' },
    ],
    transcript: [
      { startSec: 0, endSec: 55, text: '大家好，今天我们直接看代码，拆解 EasyJob 的多人实时协作是怎么做到 0 分叉的。' },
      { startSec: 55, endSec: 165, text: '早期我们也试过 HTML 转 Delta，但遇到合并单元格和代码块时转换层非常脆弱，所以最终切到了 ProseMirror 原生 Step。' },
      { startSec: 165, endSec: 280, text: '关键原则只有一条：Java 独占版本号和数据库事务，56 行的 Node collab-engine 保持完全无状态，只复用前端同一份 Schema 做合法性校验。' },
      { startSec: 280, endSec: 390, text: '注意看 DraftCollabStore.handle，我们在事务外调完校验拿到新文档哈希，再进短事务 FOR UPDATE 复核版本，绝对不在行锁里等网络。' },
      { startSec: 390, endSec: 520, text: '客户端这边，普通 prosemirror-collab 只管不报错，我们补了 checkRebase 和 protectPeerHistory，防止并发删行丢字或 Ctrl+Z 误撤他人内容。' },
      { startSec: 520, endSec: 610, text: '性能上把每步全量写快照改成了每 100 批或 30 秒刷一次，配合 32 MiB 的 Caffeine 缓存，五端压测 P95 稳定在 220 毫秒左右。' },
      { startSec: 610, endSec: 740, text: '最后看动态节点租约：MySQL 用 UTC_TIMESTAMP 判 15 秒过期，Java 本地用 System.nanoTime 算 12 秒安全窗，彻底免疫时钟漂移。' },
      { startSec: 740, endSec: 842, text: '送审时先锁住新连接、逐节点收齐确认，在写事务末尾再用 FOR SHARE 复核节点名单，途中只要扩缩容就直接回滚返回 409。' },
    ],
    comments: [
      {
        id: 'c1',
        author: '陈墨',
        avatarTone: 'violet',
        createdAt: '6 小时前',
        content: '在行锁外算好候选快照、短事务里只做版本号比对和落盘，这个设计太干净了！',
        likes: 38,
      },
      {
        id: 'c2',
        author: '周屿',
        avatarTone: 'lime',
        createdAt: '3 小时前',
        content: '@AI 为什么本地安全窗设成 12 秒而数据库租约是 15 秒？',
        likes: 19,
        timestampSec: 610,
      },
      {
        id: 'c3',
        author: 'EasyJob AI',
        avatarTone: 'lime',
        createdAt: '3 小时前',
        content: '在 [10:10] 处提到：本地用单调时钟（System.nanoTime）提前 3 秒截止，是为网络抖动和 GC 停顿留出安全余量，避免节点本地以为租约还有效而实际数据库已过期。',
        likes: 47,
        isAi: true,
        timestampSec: 610,
      },
    ],
  },
  {
    id: 'vid-agent-tool-loop',
    title: 'Native Tool-Calling Agent 提速 59%：动态工具发现与批量审批实战',
    summary: '拆解如何把 25 个候选工具压缩到平均 7.2 个可见工具，并用统一注册表和中断审批守住写操作安全。',
    description:
      '当业务工具越来越多时，把全部 Schema 塞进 Prompt 会导致 Token 暴涨和调用准确率下降。本视频结合 EasyJob Agent 真实评测数据，讲解如何设计常驻高频核心工具 + tool_search 按需发现 + 并行只读调用 + 批量人工审批。',
    category: 'AI',
    tags: ['AI Agent', 'Tool Calling', 'LangGraph', 'MCP'],
    durationSec: 678,
    publishedAt: '4 天前',
    publishedOrder: 7,
    views: 9650,
    danmakuCount: 245,
    likes: 518,
    favorites: 376,
    hls: true,
    maxQuality: '1080p',
    theme: 'violet',
    coverCode: 'TOOL · SEARCH · MCP',
    coverMetric: 'Token -71.6% 估算',
    coverUrl: buildCoverPoster({
      bgStart: '#2d1b69',
      bgEnd: '#160d3a',
      glow: '#a78bfa',
      accent: '#c8ff3d',
      accentText: '#121210',
      kicker: 'AGENT 编排',
      title: 'Tool-Loop\n提速 59%',
      subtitle: '动态工具发现 · 批量人工审批',
      badge: 'Token -71.6%',
      motif: 'bars',
    }),
    recommendationReason: 'AI 热门',
    author: {
      id: '102',
      name: '苏明 · Agent 实验室',
      role: 'AI 编排与检索工程师',
      followers: 4120,
      tone: 'violet',
    },
    aiSummary: [
      '将高频核心工具（搜索、回读、编辑器读写）常驻上下文，低频业务工具按需通过 tool_search 延迟加载。',
      '只读工具和动态发现支持并发执行，减少多步查询的端到端等待时间。',
      '外部写操作与账号修改统一经 LangGraph interrupt 暂停，展示目标与参数卡片，经用户逐项批准后防重执行。',
    ],
    chapters: [
      { timeSec: 0, label: '工具数量膨胀带来的真实损耗', summary: '分析全量注入 25 个工具时的 Token 与误触发问题。' },
      { timeSec: 180, label: '高质量工具抽象与分层目录', summary: '对比按资源 type 分发与通用操作抽象的边界。' },
      { timeSec: 410, label: '并行执行与批量审批闭环', summary: '演示查余额与创建多条 Issue 如何自动拆分执行。' },
    ],
    transcript: [
      { startSec: 0, endSec: 90, text: '很多团队做 Agent 到后期都会撞墙：工具一上 20 个，模型首字变慢，而且开始乱调工具。' },
      { startSec: 90, endSec: 180, text: '我们实测把业务工具改成延迟加载后，平均可见工具数从 19.8 降到了 7.2，总输入 Token 下降了 59%。' },
      { startSec: 180, endSec: 320, text: '但光靠减少工具数量还不够，更核心的是抽象操作本身。比如编辑文档只暴露 read_editor 和 propose_editor_edits，润色、翻译、扩写都由模型自己完成。' },
      { startSec: 320, endSec: 410, text: '服务端通过 @agent_tool 统一注入当前登录 userId，绝不信任大模型自己传进来的用户身份参数。' },
      { startSec: 410, endSec: 560, text: '当一轮里同时包含「查余额」和「创建两条 GitHub Issue」时，运行时会先并行执行只读查询，再把两条写操作合并成一张可逐项勾兑的审批卡片。' },
      { startSec: 560, endSec: 678, text: '同一目标的通用 MCP 写操作则自动串行执行，避免并发写冲突；整套流程配合防重记录与 30 秒签名委托落地。' },
    ],
    comments: [
      {
        id: 'c4',
        author: '阿木',
        avatarTone: 'coral',
        createdAt: '1 天前',
        content: '把高频常驻和低频延迟加载分开，确实比把所有工具硬合并成一个超大 JSON 参数优雅多了。',
        likes: 26,
      },
    ],
  },
  {
    id: 'vid-hls-transcode',
    title: 'Java + FFmpeg 私有视频转码流水线：单 TS 对象 HLS 与断点续传',
    summary: '如何用 4 MiB SHA-256 分片校验、MySQL 心跳租约与单文件 Byte-Range HLS 构建轻量视频服务。',
    description:
      '传统 HLS 切片会往对象存储里塞进成千上万个零碎 .ts 文件，删除和迁移都非常痛苦。本期带你从头看懂单文件 Byte-Range HLS（-hls_flags single_file）、30 秒续租防重复消费、以及 HttpOnly 播放票据的完整实现。',
    category: '后端',
    tags: ['FFmpeg', 'HLS', 'Spring Boot', 'MinIO'],
    durationSec: 534,
    publishedAt: '5 天前',
    publishedOrder: 6,
    views: 7420,
    danmakuCount: 168,
    likes: 389,
    favorites: 295,
    hls: true,
    maxQuality: '1080p',
    theme: 'lime',
    coverCode: 'FFMPEG · HLS · RANGE',
    coverMetric: '360p / 720p / 1080p',
    coverUrl: buildCoverPoster({
      bgStart: '#0c3b35',
      bgEnd: '#071f1d',
      glow: '#34d399',
      accent: '#c8ff3d',
      accentText: '#11110f',
      kicker: '音视频流水线',
      title: '单文件 HLS\n断点续传',
      subtitle: '4 MiB 分片校验 · Byte-Range 播放',
      badge: '360p / 720p / 1080p',
      motif: 'hls',
    }),
    recommendationReason: '工程实践',
    author: {
      id: '103',
      name: '陆川 · 音视频工程',
      role: '媒体管道与存储开发者',
      followers: 1960,
      tone: 'lime',
    },
    aiSummary: [
      '上传端通过浏览器 Web Crypto 逐片算 SHA-256，服务端加媒体行锁按顺序校验偏移，支持刷新重选原文件续传。',
      '使用 -hls_flags single_file 让每个清晰度只产出一个 .ts 对象，通过 HTTP 206 Byte-Range 切片播放，极大降低对象存储碎片。',
      '转码 Worker 每次领取使用独立 jobToken 目录并每 30 秒续租，彻底杜绝迟到 Worker 覆盖新产物。',
    ],
    chapters: [
      { timeSec: 0, label: '4 MiB 分片校验与续传设计', summary: '前后端如何对齐已提交前缀并拦截篡改文件。' },
      { timeSec: 195, label: '单文件 Byte-Range HLS 参数拆解', summary: '360p/720p/原短边去重不放大与 m3u8 播放列表生成。' },
      { timeSec: 380, label: '租约续期、死信重试与播放票据', summary: '保障私有视频删除即失效的安全闭环。' },
    ],
    transcript: [
      { startSec: 0, endSec: 110, text: '做中小规模社区视频服务，最大的坑不是转码本身，而是断点续传状态混乱和海量 TS 小文件清理。' },
      { startSec: 110, endSec: 195, text: '前端每切 4 MiB 用 Web Crypto 算一次 SHA-256，服务端拿行锁校验偏移量，只认连续已提交的前缀。' },
      { startSec: 195, endSec: 380, text: '转码时加上 -hls_flags single_file，360p 和 720p 各只存一个 TS 对象，前端 hls.js 用 Range 请求按段拉取，失败自动无感回退 MP4。' },
      { startSec: 380, endSec: 534, text: '播放鉴权只把随机票据的 SHA-256 存进 Redis，Cookie 路径锁死在 /api/media/{id}/content，删除视频后原票据立刻失效。' },
    ],
    comments: [
      {
        id: 'c5',
        author: 'Kira',
        avatarTone: 'violet',
        createdAt: '2 天前',
        content: 'single_file + Byte-Range 这招太省心了，MinIO 桶里干干净净。',
        likes: 21,
      },
    ],
  },
  {
    id: 'vid-hybrid-rag',
    title: '站内混合检索首位命中率 97.9%：BM25 + KNN + RRF 与精排实测',
    summary: '576 次对照评测复盘：如何按 HTML 标题结构切块并用向量缓存把检索延迟压到毫秒级。',
    description:
      '纯关键词检索抓不住语义，纯向量检索又容易漏掉精确代码标识符和报错码。本视频展示 EasyJob Search-Index 服务如何结合 Outbox 增量索引、HTML 结构分块、BM25+KNN 双路召回与 RRF 融合精排。',
    category: 'AI',
    tags: ['RAG', 'Elasticsearch', 'Reranker', '检索'],
    durationSec: 715,
    publishedAt: '1 周前',
    publishedOrder: 5,
    views: 15320,
    danmakuCount: 412,
    likes: 812,
    favorites: 634,
    hls: true,
    maxQuality: '1080p',
    theme: 'violet',
    coverCode: 'BM25 + KNN · RRF',
    coverMetric: 'Top-1 85.4% → 97.9%',
    coverUrl: buildCoverPoster({
      bgStart: '#fff2e1',
      bgEnd: '#fde1c4',
      glow: '#fb7185',
      accent: '#ff5d47',
      accentText: '#ffffff',
      kicker: 'HYBRID RAG',
      title: '首位命中率\n飙升 97.9%',
      subtitle: 'BM25 + KNN 双路召回 · RRF 精排',
      badge: '576 次对照实测',
      motif: 'funnel',
      light: true,
    }),
    highlightBadge: '高赞收藏',
    recommendationReason: '高赞收藏',
    author: {
      id: '102',
      name: '苏明 · Agent 实验室',
      role: 'AI 编排与检索工程师',
      followers: 4120,
      tone: 'violet',
    },
    aiSummary: [
      '放弃固定字符长度暴力截断，改为按 HTML 标题层级（H1~H3）与代码块边界切分，保留完整语义上下文。',
      '双路召回（BM25 抓精确词 + KNN 抓语义）经 RRF 融合后再过轻量 Reranker 精排，Top-1 命中率从 85.42% 升至 97.92%。',
      '通过事务 Outbox 事件表驱动 Search-Index 异步更新 ES，避免业务写接口被向量化慢调用拖垮。',
    ],
    chapters: [
      { timeSec: 0, label: '为什么固定 500 字切块会毁掉技术文章', summary: '代码块被拦腰截断导致的召回失真案例。' },
      { timeSec: 230, label: 'BM25 + KNN 双路召回与 RRF 公式', summary: '无需手工调权重就能稳定融合两路分数。' },
      { timeSec: 480, label: '576 次对照评测与缓存优化', summary: '展示查询向量缓存如何降低 P95 延迟。' },
    ],
    transcript: [
      { startSec: 0, endSec: 140, text: '很多人一上来就按每 500 个字切一刀，结果把一段 Java 配置代码切成两半，检索回来大模型根本看不明白。' },
      { startSec: 140, endSec: 360, text: '我们改成按 HTML 标题结构切块，并把所属的各级标题拼进块的上下文里，再用 BM25 和 KNN 双路召回后走 RRF 融合。' },
      { startSec: 360, endSec: 715, text: '在 576 次对照检索里，相比纯 BM25，首位命中率从 85.42% 提到了 97.92%，MRR@3 提到 0.96 以上。' },
    ],
    comments: [],
  },
  {
    id: 'vid-tiptap-design',
    title: 'Vue 3 + Tiptap 双内核平滑迁移：斜杠菜单、块拖拽与 AI 划词追踪',
    summary: '在不影响老文章的前提下引入新富文本内核，用 ProseMirror Decoration 替代脆弱像素定位。',
    description:
      '编辑器替换最怕把历史草稿洗坏。这期前端实战拆解我们如何用 importGuard 做 HTML 双向往返语义核对、用 Decoration.inline 随 StepMap 自动跟随 AI 划词下划线，并保持和旧 wangEditor 100% 相同的对外契约。',
    category: '前端',
    tags: ['Vue 3', 'Tiptap', '富文本', 'UI 设计'],
    durationSec: 612,
    publishedAt: '1 周前',
    publishedOrder: 4,
    views: 6890,
    danmakuCount: 149,
    likes: 344,
    favorites: 241,
    hls: true,
    maxQuality: '1080p',
    theme: 'coral',
    coverCode: 'VUE3 · TIPTAP · PM',
    coverMetric: '双内核 零回归',
    coverUrl: buildCoverPoster({
      bgStart: '#431426',
      bgEnd: '#230b15',
      glow: '#fb7185',
      accent: '#fda4af',
      accentText: '#230b15',
      kicker: '前端编辑器',
      title: 'Tiptap 双内核\n平滑迁移',
      subtitle: '斜杠菜单 · 块拖拽 · AI 划词追踪',
      badge: '零回归兼容方案',
      motif: 'editor',
    }),
    recommendationReason: '前端必看',
    author: {
      id: '104',
      name: '许宁 · 交互工作室',
      role: '前端架构与设计系统',
      followers: 2310,
      tone: 'coral',
    },
    aiSummary: [
      '通过前端构建开关让新旧编辑器共存，对外暴露完全一致的 Props/Emits/Expose 契约。',
      '加载历史稿件前先走 importGuard 往返签名比对，一旦发现不兼容节点自动退回旧内核保护原稿。',
      'AI 划词高亮改用 ProseMirror Decoration + StepMap 映射，彻底摆脱 ResizeObserver 算坐标的卡顿与错位。',
    ],
    chapters: [
      { timeSec: 0, label: '双内核共存与 importGuard 守卫', summary: '保证老文章不被静默破坏的往返校验策略。' },
      { timeSec: 210, label: '块手柄拖拽与中文 IME 斜杠菜单', summary: '处理 compositionstart/end 避免中文输入误触发。' },
      { timeSec: 420, label: 'AI 划词 Decoration 与冲突比对', summary: '多人输入时高亮精准跟随且不丢焦点。' },
    ],
    transcript: [
      { startSec: 0, endSec: 210, text: '换编辑器千万别一刀切。我们先做了一层 importGuard，如果老草稿序列化往返签名不一致，立刻退回原编辑器。' },
      { startSec: 210, endSec: 420, text: '斜杠菜单在中文输入法下很容易误触，监听 compositionstart 和 compositionend 就能优雅避开组词过程。' },
      { startSec: 420, endSec: 612, text: '以前画 AI 引用下划线要靠 ResizeObserver 反复量像素，切到 ProseMirror Decoration 后，文字增删时选区天然跟着 StepMap 走。' },
    ],
    comments: [],
  },
  {
    id: 'vid-redis-chaos',
    title: '混沌压测实录：当 Redis 遭遇黑洞丢包与强杀，微服务如何优雅降级？',
    summary: '用可控 TCP 代理真实注入黑洞分区，现场抓出 60 秒 Lettuce 阻塞 Bug 与网关熔断表现。',
    description:
      '单元测试绿了不代表线上安全。本视频用真实 TCP 代理分别模拟 TCP RST 断开、静默黑洞丢包和 Redis SIGKILL 强杀，一步步复现 WebSocket 线程被 60 秒默认 Redis 超时卡死的现场，并给出异步解耦与 AOF 持久化加固方案。',
    category: '运维',
    tags: ['混沌工程', 'Redis', '网络分区', '高可用'],
    durationSec: 495,
    publishedAt: '2 周前',
    publishedOrder: 3,
    views: 8910,
    danmakuCount: 204,
    likes: 476,
    favorites: 352,
    hls: true,
    maxQuality: '720p',
    theme: 'lime',
    coverCode: 'CHAOS · REDIS · TCP',
    coverMetric: '3.6s 重启自愈',
    coverUrl: buildCoverPoster({
      bgStart: '#1f2428',
      bgEnd: '#0f1215',
      glow: '#f59e0b',
      accent: '#fbbf24',
      accentText: '#141312',
      kicker: '混沌工程',
      title: 'Redis 丢包强杀\n优雅降级实录',
      subtitle: '抓出 60s Lettuce 阻塞与熔断恢复',
      badge: '3.6s 重启自愈',
      motif: 'pulse',
    }),
    recommendationReason: '故障复盘',
    author: {
      id: '101',
      name: '林深 · 系统架构',
      role: '后端与协同引擎作者',
      followers: 2840,
      tone: 'lime',
    },
    aiSummary: [
      'TCP RST 与静默黑洞丢包表现完全不同：黑洞会让未配置超时的 Lettuce 客户端在同步线程卡死整整 60 秒。',
      '非关键路径的 Redis Pub/Sub 唤醒和光标广播应彻底异步化，避免拖垮核心 WebSocket 数据面。',
      '若 Redis 承载登录会话，生产务必开启 AOF 持久化，防止硬崩溃后在线用户被批量 401 踢出。',
    ],
    chapters: [
      { timeSec: 0, label: '搭建可控黑洞 TCP 代理', summary: '用 60 行 Python 实现 refuse 与 silent blackhole 两种故障模式。' },
      { timeSec: 170, label: '抓包定位 60 秒同步阻塞', summary: '还原 WebSocket 第二笔编辑超时掉线的完整时间线。' },
      { timeSec: 340, label: '异步化、超时加固与 AOF 恢复', summary: '对比修复前后的故障恢复曲线。' },
    ],
    transcript: [
      { startSec: 0, endSec: 170, text: '很多测试只测 kill -9，但真实机房里最可怕的是交换机静默丢包——连接不断、也不回 RST，线程就会一直傻等。' },
      { startSec: 170, endSec: 340, text: '我们在 Blog B 和 Redis 之间切入黑洞模式，连续发两笔编辑，第 1 笔落库后同步调了 convertAndSend，直接把 WS 线程卡住了。' },
      { startSec: 340, endSec: 495, text: '把广播改成有界队列异步发、并配上 2 秒 Redis 超时，同时开启 Redis AOF，重启后 3.6 秒就能无刷新自动恢复。' },
    ],
    comments: [],
  },
  {
    id: 'vid-gateway-limit',
    title: 'Spring Cloud Gateway 分级限流与熔断：Redis Lua 令牌桶源码精讲',
    summary: '拆解网关如何按接口桶与用户/IP 维度原子扣减令牌，并配合 Resilience4j 滑动窗口保护核心服务。',
    description:
      '高并发场景下，单一全局限流很容易误伤正常用户。本视频从网关全局过滤器出发，逐行拆解 Redis Lua 令牌桶的原子脚本、未登录 IP 与已登录 userId 双维度哈希键设计，以及 Resilience4j 熔断半开恢复策略。',
    category: '后端',
    tags: ['Gateway', 'Redis Lua', 'Resilience4j', '微服务'],
    durationSec: 648,
    publishedAt: '2 周前',
    publishedOrder: 2,
    views: 11240,
    danmakuCount: 264,
    likes: 584,
    favorites: 429,
    hls: true,
    maxQuality: '1080p',
    theme: 'coral',
    coverCode: 'GATEWAY · LUA · CB',
    coverMetric: '令牌桶原子限流',
    coverUrl: buildCoverPoster({
      bgStart: '#144454',
      bgEnd: '#0b222c',
      glow: '#22d3ee',
      accent: '#38bdf8',
      accentText: '#0a1922',
      kicker: '网关治理',
      title: '分级限流\n与熔断源码',
      subtitle: 'Redis Lua 令牌桶 · Resilience4j',
      badge: '高并发防护',
      motif: 'bucket',
    }),
    highlightBadge: '高赞推荐',
    recommendationReason: '高赞推荐',
    author: {
      id: '101',
      name: '林深 · 系统架构',
      role: '后端与协同引擎作者',
      followers: 2840,
      tone: 'coral',
    },
    aiSummary: [
      '网关按接口分类设置独立限流桶，鉴权后优先取 userId，游客回退客户端 IP 哈希，避免误伤同接口其他用户。',
      '通过 Redis Lua 脚本把「计算补充令牌 + 扣减 + 写回 TTL」做成单次原子操作，彻底消除并发超放。',
      '核心下游接入 Resilience4j 滑动窗口熔断器，连续异常率越界后快速降级，半开阶段放行探针验证自愈。',
    ],
    chapters: [
      { timeSec: 0, label: '为什么网关选过滤器而不是拦截器', summary: '对比 Servlet/WebFlux Filter 与 Spring MVC Interceptor 的层级差异。' },
      { timeSec: 210, label: 'Redis Lua 令牌桶键设计与原子扣减', summary: '演示 gateway:limit:{bucket}:{hash} 的并发压测表现。' },
      { timeSec: 440, label: 'Resilience4j 熔断窗口与半开探测', summary: '讲解 CLOSED / OPEN / HALF_OPEN 状态切换与兜底返回。' },
    ],
    transcript: [
      { startSec: 0, endSec: 210, text: 'Spring Cloud Gateway 基于 WebFlux，请求还没进 MVC Controller 就已经过了一层 GlobalFilter，非常适合做统一鉴权和限流。' },
      { startSec: 210, endSec: 440, text: '如果用 Java 代码先 GET 再 SET 算令牌，并发一高肯定超放；把整段补充和扣减放进 Lua 脚本里就能一次往返原子完成。' },
      { startSec: 440, endSec: 648, text: 'downstream 超时飙高时，Resilience4j 会按滑动窗口统计失败率并切到 OPEN，冷却后进入 HALF_OPEN 放行少量探针试探恢复。' },
    ],
    comments: [],
  },
  {
    id: 'vid-sse-virtual',
    title: '前端流式 SSE 渲染与虚拟列表优化：告别长对话卡顿与闪烁',
    summary: '如何处理分片 UTF-8 中文流、防丢帧增量序号校验，以及 500 条消息下的稳定滚动体验。',
    description:
      '做 AI 对话前端最容易踩两个坑：一是网络分片把一个中文或表情切成两半导致乱码，二是流式 Markdown 高频重绘卡住主线程。本期手把手带你复盘 EasyJob AI 对话页的 SSE 解析器与虚拟消息列表方案。',
    category: '前端',
    tags: ['Vue 3', 'SSE', '性能优化', '虚拟列表'],
    durationSec: 576,
    publishedAt: '3 周前',
    publishedOrder: 1,
    views: 8360,
    danmakuCount: 187,
    likes: 412,
    favorites: 308,
    hls: true,
    maxQuality: '1080p',
    theme: 'violet',
    coverCode: 'SSE · STREAM · FPS',
    coverMetric: '60fps 零闪烁',
    coverUrl: buildCoverPoster({
      bgStart: '#e8e4ff',
      bgEnd: '#d5e4ff',
      glow: '#6366f1',
      accent: '#4f46e5',
      accentText: '#ffffff',
      kicker: 'AI 前端性能',
      title: '流式 SSE 渲染\n告别长对话卡顿',
      subtitle: 'UTF-8 分片解码 · 虚拟列表防闪烁',
      badge: '60fps 丝滑滚动',
      motif: 'stream',
      light: true,
    }),
    recommendationReason: '性能专题',
    author: {
      id: '104',
      name: '许宁 · 交互工作室',
      role: '前端架构与设计系统',
      followers: 2310,
      tone: 'violet',
    },
    aiSummary: [
      '使用 TextDecoder({ stream: true }) 解码 SSE 字节流，确保跨 TCP 分片的中文与 Emoji 不乱码。',
      '每段消息块校验严格递增序号，遇到重复投递直接忽略，断线重连后无损衔接进度。',
      '长会话启用动态高度测量与缓冲窗口虚拟渲染，并锁定底部贴齐策略，消除打字机输出时的画面抖动。',
    ],
    chapters: [
      { timeSec: 0, label: 'SSE 协议解析与跨包 UTF-8 坑点', summary: '展示 CRLF 拆分、多行 data 与流式解码器的单元测试。' },
      { timeSec: 205, label: '增量序号防重与断线恢复', summary: '前端如何在切换标签页或抖动后无痛重连正在生成的回复。' },
      { timeSec: 390, label: '长消息虚拟列表与贴底滚动', summary: '减少 Markdown 重排并保持 60fps 的实用技巧。' },
    ],
    transcript: [
      { startSec: 0, endSec: 205, text: 'fetch 流式读字节时千万别直接 new TextDecoder().decode(chunk)，一定要传 stream: true，否则半个汉字就会变成问号。' },
      { startSec: 205, endSec: 390, text: '我们给每个 answer chunk 带上递增 seq，断线重连先核对已收到的位置，重复包直接丢弃，不会把同一句话拼两遍。' },
      { startSec: 390, endSec: 576, text: '对话上百轮以后，用可视区虚拟渲染加上按帧节流刷新 Markdown，主线程占用能直接降一半以上。' },
    ],
    comments: [],
  },
]

export function getShowcaseVideo(id: string): ShowcaseVideo | undefined {
  return SHOWCASE_VIDEOS.find((v) => v.id === id)
}

export function matchCategory(videoCategory: string, selectedCategoryName: string | null): boolean {
  if (!selectedCategoryName) return true
  const target = selectedCategoryName.toLowerCase()
  const vc = videoCategory.toLowerCase()
  return target.includes(vc) || vc.includes(target)
}

/** Deterministic local AI prototype answer grounded in the video's timestamped transcript. */
export function buildPrototypeAiAnswer(
  video: ShowcaseVideo,
  question: string,
  currentSec: number,
): { text: string; timestamps: number[] } {
  const q = question.trim()
  if (/总结|要点|讲了什么|概括|大纲/.test(q) && !/刚才|这里|现在|当前/.test(q)) {
    const bullets = video.aiSummary.map((line, i) => `${i + 1}. ${line}`).join('\n')
    const chapterHints = video.chapters
      .map((ch) => `[${formatVideoTime(ch.timeSec)}] ${ch.label}`)
      .join(' · ')
    return {
      text: `本视频核心要点如下：\n${bullets}\n\n关键章节定位：${chapterHints}`,
      timestamps: video.chapters.map((c) => c.timeSec),
    }
  }

  if (/章节|目录|笔记/.test(q)) {
    const lines = video.chapters
      .map((ch) => `• [${formatVideoTime(ch.timeSec)}] ${ch.label}：${ch.summary}`)
      .join('\n')
    return {
      text: `已为你按时间轴整理章节笔记：\n${lines}`,
      timestamps: video.chapters.map((c) => c.timeSec),
    }
  }

  if (/刚才|这里|现在|当前|这段/.test(q)) {
    const active =
      video.transcript.find((t) => currentSec >= t.startSec && currentSec < t.endSec) ||
      video.transcript.reduce((best, cur) =>
        Math.abs(cur.startSec - currentSec) < Math.abs(best.startSec - currentSec) ? cur : best,
      )
    const chapter = [...video.chapters].reverse().find((c) => c.timeSec <= active.startSec) || video.chapters[0]
    return {
      text: `当前进度在 [${formatVideoTime(currentSec)}]，属于「${chapter.label}」章节。\n\n这段口播的核心意思是（[${formatVideoTime(active.startSec)}]）：\n“${active.text}”\n\n点击上方时间戳可以直接跳回这段开头重听。`,
      timestamps: [active.startSec, chapter.timeSec],
    }
  }

  // Keyword lookup against transcript + chapters + tags
  const tokens = q
    .toLowerCase()
    .split(/[\s,，。？！?!、:：]+/)
    .filter((w) => w.length >= 2)
  const scored = video.transcript
    .map((line) => {
      const hay = line.text.toLowerCase()
      const score = tokens.reduce((acc, tk) => acc + (hay.includes(tk) ? 2 : 0), 0)
      return { line, score }
    })
    .filter((item) => item.score > 0)
    .sort((a, b) => b.score - a.score)

  if (scored.length > 0) {
    const top = scored.slice(0, 2)
    const quotes = top
      .map((item) => `• [${formatVideoTime(item.line.startSec)}] ${item.line.text}`)
      .join('\n')
    return {
      text: `我在视频字幕里为你定位到了最相关的片段：\n${quotes}\n\n（当前为前端原型演示，接入后端后将结合 ASR 字幕与按需关键帧识别作答。）`,
      timestamps: top.map((t) => t.line.startSec),
    }
  }

  const near =
    video.transcript.find((t) => currentSec >= t.startSec && currentSec < t.endSec) ||
    video.transcript[0]
  return {
    text: `结合《${video.title}》的内容，建议先看 [${formatVideoTime(near.startSec)}] 处的讲解：“${near.text}”\n\n核心结论是：${video.aiSummary[0]}`,
    timestamps: [near.startSec],
  }
}
