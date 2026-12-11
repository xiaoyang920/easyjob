import type { AgentStreamState } from './agentStream'
import type { DraftEdit } from './draftEdit'
import type { EditorProposal } from './editorTools'
import type { WritingReference } from './writingReferences'

export interface ArticleCard {
  articleId: string  // 雪花ID用string避免精度丢失
  title: string
  coverImage: string
  authorName: string
  summary: string
  viewCount: number
  likeCount: number
}

export interface Citation {
  id: string
  articleId: string
  title: string
  chunkIndex: number
  excerpt: string
  url?: string
}

export interface ChatMessage {
  itemId?: string
  messageId?: string
  turnId?: string
  role: 'user' | 'assistant'
  content: string
  provisional?: boolean
  image?: string | null
  articles?: ArticleCard[]  // 文章卡片数据
  citations?: Citation[]
  editorEdits?: EditorProposal[]
  writingReferences?: (WritingReference & { id?: string })[]
  agent?: AgentStreamState
  runId?: string
  runGeneration?: number
  recoverable?: boolean
  draftRevision?: string
  editedDraft?: DraftEdit
  draftBackup?: DraftEdit
  approvalNotice?: string
  interrupted?: boolean  // 是否被 interrupt 暂停
  interruptPayload?: Record<string, any>  // interrupt 携带的数据（如草稿内容）
  isDraft?: boolean  // 当前内容是否为草稿
  draftArticleId?: string  // HITL 草稿确认后关联的 article_info.article_id，用 string 避免 JS 精度丢失
  draftTitle?: string  // 草稿标题，显示在"编辑草稿"按钮旁边
}

export interface SelectedImage {
  file: File
  preview: string
  path: string  // 上传后的服务器路径
}

