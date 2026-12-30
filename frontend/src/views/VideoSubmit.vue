<template>
  <main class="video-submit-page">
    <div class="submit-shell">
      <!-- Top Bar -->
      <div class="top-row">
        <div class="top-links">
          <RouterLink to="/draft-box" class="pill-link">
            <ArrowLeft :size="15" />
            <span>草稿与审核</span>
          </RouterLink>
          <RouterLink to="/my-media" class="pill-link">
            <FolderOpen :size="15" />
            <span>我的媒体库</span>
          </RouterLink>
        </div>
        <div v-if="mediaId && submission" class="top-right-meta">
          <span v-if="submission.publishedAt" class="public-link-wrap">
            <RouterLink :to="'/video/' + mediaId" target="_blank" class="pill-link accent">
              <span>查看公开播放页 ↗</span>
            </RouterLink>
          </span>
          <button type="button" class="pill-btn" :disabled="loadingSubmission || writeBusy" @click="refreshAll(false)">
            <RefreshCw :size="14" :class="{ spin: loadingSubmission }" />
            <span>刷新状态</span>
          </button>
        </div>
      </div>

      <!-- Page Title -->
      <header class="page-head">
        <div>
          <h1>{{ mediaId ? '编辑视频稿件' : '投稿视频' }}</h1>
          <p class="page-sub">
            {{
              mediaId
                ? '可边上传边填写资料。保存、换封面、送审、撤回与丢弃修改按版本串行执行，避免并发覆盖。'
                : '上传新视频或从「我的媒体库」选择已有视频开始创作，审核通过后将公开到视频频道。'
            }}
          </p>
        </div>
      </header>

      <!-- Step 1: Source Picker (when no :id in route) -->
      <section v-if="!mediaId" class="picker-layout">
        <!-- Upload New Video -->
        <div
          class="upload-dropzone"
          :class="{ dragging, disabled: uploading }"
          @dragover.prevent="!uploading && (dragging = true)"
          @dragleave.prevent="dragging = false"
          @drop.prevent="onDropNewFile"
        >
          <div class="drop-icon">
            <Upload :size="28" />
          </div>
          <h2>上传新视频</h2>
          <p>支持 MP4、MOV、WebM、MKV 等常见格式，上传开始后即可直接填写标题、分类与简介。</p>
          <div class="spec-chips">
            <span>单文件 ≤ 512 MiB</span>
            <span>4 MiB 分片校验</span>
            <span>支持断点续传</span>
          </div>
          <button type="button" class="btn-primary" :disabled="uploading" @click="newFileInput?.click()">
            <Upload :size="15" />
            <span>{{ uploading ? '正在初始化上传…' : '选择视频文件' }}</span>
          </button>
          <input
            ref="newFileInput"
            hidden
            type="file"
            accept="video/*"
            @change="onPickNewFile"
          />
          <p v-if="uploadError" class="inline-error" role="alert">{{ uploadError }}</p>
        </div>

        <!-- Pick Existing Video from Library -->
        <section class="library-picker" aria-label="从我的媒体库选择视频">
          <div class="library-head">
            <div>
              <h2>从我的媒体库选用</h2>
              <p>选择已有视频素材继续编辑或重投；不会清空该素材已保存的草稿。</p>
            </div>
            <button type="button" class="pill-btn" :disabled="libraryLoading" @click="loadLibrary">
              <RefreshCw :size="14" :class="{ spin: libraryLoading }" />
              <span>刷新素材</span>
            </button>
          </div>

          <ContentState v-if="libraryLoading && !libraryItems.length" kind="loading" title="正在加载我的媒体库" />
          <ContentState
            v-else-if="libraryError"
            kind="error"
            title="无法读取媒体库"
            :description="libraryError"
            @retry="loadLibrary"
          />
          <div v-else-if="!selectableVideos.length" class="library-empty">
            <Film :size="24" />
            <p>暂无可选的视频素材</p>
            <span>可在左侧直接上传新视频，或前往我的媒体库管理文件。</span>
          </div>
          <ul v-else class="library-list">
            <li v-for="item in selectableVideos" :key="item.id" class="library-row">
              <div class="library-row-main">
                <div class="library-row-title">
                  <strong :title="item.videoTitle || item.name">{{ item.videoTitle || item.name }}</strong>
                  <span class="badge media" :class="item.status">{{ mediaStatusLabel(item.status) }}</span>
                  <span
                    v-if="item.publicationStatus && item.publicationStatus !== 'private'"
                    class="badge pub"
                    :class="item.publicationStatus"
                  >
                    {{ publicationStatusLabel(item.publicationStatus) }}
                  </span>
                </div>
                <div class="library-row-meta">
                  <span>{{ formatBytes(item.size) }}</span>
                  <span v-if="item.duration">· {{ runtime(item.duration) }}</span>
                  <span v-if="item.created">· {{ dateTimeLabel(item.created) }}</span>
                </div>
              </div>
              <button type="button" class="btn-secondary btn-sm" @click="selectExistingMedia(item.id)">
                {{ item.videoTitle ? '继续编辑' : '选用此视频' }}
              </button>
            </li>
          </ul>
        </section>
      </section>

      <!-- Step 2: Video Submission Workspace (when :id is present) -->
      <template v-else>
        <ContentState
          v-if="loadingSubmission && !submission"
          kind="loading"
          title="正在读取视频稿件详情"
        />
        <ContentState
          v-else-if="loadError && !submission"
          kind="error"
          title="无法读取视频稿件"
          :description="loadError"
          @retry="refreshAll(true)"
        />
        <div v-else-if="submission" class="workspace-grid">
          <!-- Independent Status Header Banner -->
          <section class="status-strip" aria-label="稿件与媒体状态">
            <div class="status-group">
              <div class="status-cell">
                <span class="status-kicker">稿件状态</span>
                <span class="badge state" :class="submission.state">{{ displaySubmissionState }}</span>
              </div>
              <div class="status-cell">
                <span class="status-kicker">发布状态</span>
                <span class="badge pub" :class="submission.publicationStatus">
                  {{ publicationStatusLabel(submission.publicationStatus) }}
                </span>
              </div>
              <div class="status-cell">
                <span class="status-kicker">转码状态</span>
                <span class="badge media" :class="effectiveMediaStatus">
                  <LoaderCircle v-if="effectiveMediaStatus === 'processing'" :size="12" class="spin" />
                  {{ mediaStatusLabel(effectiveMediaStatus) }}
                </span>
              </div>
            </div>
            <div class="status-timestamps">
              <span>编辑版本 v{{ submission.editVersion }}</span>
              <span v-if="submission.updatedAt">最后保存 {{ dateTimeLabel(submission.updatedAt) }}</span>
              <span v-if="submission.publishedAt">公开于 {{ dateTimeLabel(submission.publishedAt) }}</span>
            </div>
          </section>

          <!-- Review / Removal Reason Banner (including draft + removed!) -->
          <section
            v-if="showReviewReasonBanner"
            class="notice-banner danger"
            role="status"
          >
            <AlertTriangle :size="18" />
            <div class="notice-body">
              <strong>{{ reviewReasonLabel(submission.publicationStatus) }}</strong>
              <p>{{ submission.reviewReason }}</p>
              <small v-if="submission.state === 'draft' && submission.publicationStatus === 'removed'">
                管理员已下架此视频，但您未提交的修改草稿已完整保留，可继续编辑保存后重新送审。
              </small>
            </div>
          </section>

          <!-- Version Conflict Banner (409 — preserves local edits!) -->
          <section v-if="conflictNotice" class="notice-banner warn" role="alert">
            <AlertTriangle :size="18" />
            <div class="notice-body">
              <strong>稿件版本已变更（当前已同步至 v{{ submission.editVersion }}）</strong>
              <p>{{ conflictNotice }}</p>
              <div class="conflict-actions">
                <button type="button" class="btn-secondary btn-sm" @click="conflictNotice = ''">
                  保留当前本地输入
                </button>
                <button type="button" class="btn-quiet btn-sm" @click="adoptServerFields">
                  载入服务端最新内容
                </button>
              </div>
            </div>
          </section>

          <!-- Audio Kind Warning -->
          <section v-if="effectiveKind === 'audio'" class="notice-banner warn" role="alert">
            <AlertTriangle :size="18" />
            <div class="notice-body">
              <strong>当前素材为音频文件，无法投稿到视频频道</strong>
              <p>仅支持转码完成的视频文件送审发布。请返回选择视频素材或上传新视频。</p>
            </div>
          </section>

          <!-- Left Column: Media Upload/Transcode Progress, Cover & Preview -->
          <div class="media-column">
            <!-- Upload / Resume / Transcode Status Card -->
            <section class="panel-card">
              <div class="panel-head">
                <h2>视频文件与处理进度</h2>
                <code class="media-id-pill" :title="mediaId">{{ mediaId.slice(0, 10) }}…</code>
              </div>

              <div v-if="mediaItem" class="file-summary">
                <strong class="file-name" :title="mediaItem.name">{{ mediaItem.name }}</strong>
                <span class="file-meta">
                  {{ formatBytes(mediaItem.size) }}
                  <template v-if="mediaItem.duration"> · {{ runtime(mediaItem.duration) }}</template>
                  <template v-if="mediaItem.hls"> · HLS 多清晰度</template>
                </span>
              </div>

              <!-- Uploading Progress & Pause/Resume -->
              <div v-if="effectiveMediaStatus === 'uploading'" class="progress-panel">
                <div class="progress-top">
                  <span>{{ uploading ? '正在上传分片…' : '待续传' }}</span>
                  <strong>{{ uploadPercent }}%</strong>
                </div>
                <progress :value="mediaItem?.received || 0" :max="mediaItem?.size || 100" aria-label="上传进度" />
                <p class="progress-hint">
                  已上传 {{ formatBytes(mediaItem?.received || 0) }} / {{ formatBytes(mediaItem?.size || 0) }}。上传期间可直接填写右侧稿件信息并保存草稿。
                </p>
                <div class="progress-actions">
                  <button v-if="uploading" type="button" class="btn-secondary btn-sm" @click="pauseUpload">
                    <Pause :size="14" />
                    <span>暂停上传</span>
                  </button>
                  <button
                    v-else
                    type="button"
                    class="btn-primary btn-sm"
                    @click="pendingFile ? resumeUpload(pendingFile) : resumeFileInput?.click()"
                  >
                    <Upload :size="14" />
                    <span>{{ pendingFile ? '继续上传' : '选择原文件续传' }}</span>
                  </button>
                  <input
                    ref="resumeFileInput"
                    hidden
                    type="file"
                    accept="video/*"
                    @change="onPickResumeFile"
                  />
                </div>
              </div>

              <!-- Queued / Processing -->
              <div
                v-else-if="effectiveMediaStatus === 'queued' || effectiveMediaStatus === 'processing'"
                class="progress-panel"
              >
                <div class="progress-top">
                  <span>
                    <LoaderCircle :size="14" class="spin inline-icon" />
                    {{ effectiveMediaStatus === 'queued' ? '正在排队等待转码…' : '正在转码处理中…' }}
                  </span>
                  <strong>{{ effectiveProgress }}%</strong>
                </div>
                <progress :value="effectiveProgress" max="100" aria-label="转码进度" />
                <p class="progress-hint">
                  每 3 秒自动刷新进度。可先保存草稿，待转码完成且类型为视频后即可送审。
                </p>
              </div>

              <!-- Failed -->
              <div v-else-if="effectiveMediaStatus === 'failed'" class="progress-panel failed">
                <p class="failed-title">转码处理失败</p>
                <p class="failed-reason">
                  {{ mediaItem?.error || '视频文件无法解析或处理超限，请检查文件后重新上传。' }}
                </p>
                <p v-if="mediaItem?.retryAt && mediaItem.retryAt > 0" class="progress-hint">
                  系统将于 {{ new Date(mediaItem.retryAt).toLocaleTimeString() }} 自动重试。
                </p>
              </div>

              <!-- Ready -->
              <div v-else class="ready-strip">
                <CircleCheck :size="16" />
                <span>素材已就绪，可预览视频、更换封面并提交审核。</span>
              </div>

              <p v-if="uploadError" class="inline-error" role="alert">{{ uploadError }}</p>
            </section>

            <!-- Cover & Video Preview Card -->
            <section class="panel-card">
              <div class="panel-head">
                <h2>封面与预览</h2>
                <div class="cover-toolbar">
                  <button
                    type="button"
                    class="mini-btn"
                    :disabled="!canEditCover || writeBusy"
                    @click="coverFileInput?.click()"
                  >
                    <ImagePlus :size="13" />
                    <span>上传封面</span>
                  </button>
                  <button
                    type="button"
                    class="mini-btn"
                    :disabled="!canEditCover || writeBusy"
                    @click="toggleFramePicker"
                  >
                    <Film :size="13" />
                    <span>{{ showFramePicker ? '收起截帧' : '从视频截帧' }}</span>
                  </button>
                  <button
                    v-if="isReadyVideo"
                    type="button"
                    class="mini-btn"
                    @click="togglePreviewPlayer"
                  >
                    <Play :size="13" />
                    <span>{{ showPreviewPlayer ? '收起播放' : '预览视频' }}</span>
                  </button>
                </div>
                <input
                  ref="coverFileInput"
                  hidden
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  @change="onCoverFileSelected"
                />
              </div>

              <p v-if="coverLockHint" class="panel-hint">{{ coverLockHint }}</p>
              <p v-else class="panel-hint">
                支持 JPG / PNG（≤ 5 MiB）。更换封面会同步更新稿件版本号，不会覆盖下方尚未保存的表单输入，也不自动创建草稿。
              </p>

              <!-- Cover Preview -->
              <div class="cover-box">
                <img
                  v-if="coverSrc && !coverLoadFailed"
                  :src="coverSrc"
                  alt="视频封面"
                  class="cover-img"
                  @error="onCoverError"
                />
                <div v-else class="cover-empty">
                  <Film :size="24" />
                  <span>
                    {{
                      !isReadyVideo
                        ? '视频转码完成后自动生成默认封面'
                        : coverLoadFailed
                          ? '封面加载失败，可重新授权预览或上传自定义封面'
                          : '正在授权预览封面…'
                    }}
                  </span>
                  <button
                    v-if="isReadyVideo && coverLoadFailed"
                    type="button"
                    class="mini-btn"
                    @click="reauthorizePreview"
                  >
                    重新授权预览
                  </button>
                </div>
              </div>

              <!-- Frame Picker -->
              <div v-if="showFramePicker && isReadyVideo" class="frame-picker">
                <div class="frame-video-wrap">
                  <video
                    ref="frameVideo"
                    :src="frameVideoSrc"
                    muted
                    playsinline
                    preload="auto"
                    crossorigin="use-credentials"
                    @loadedmetadata="onFrameVideoReady"
                    @error="frameError = '暂时无法读取视频画面，可点击重新授权或直接上传本地图片'"
                  />
                </div>
                <p v-if="frameError" class="inline-error">{{ frameError }}</p>
                <template v-else-if="frameDuration > 0">
                  <div class="frame-scrubber">
                    <input
                      v-model.number="frameTime"
                      type="range"
                      min="0"
                      :max="frameDuration"
                      step="0.1"
                      aria-label="选择截帧时间"
                      @input="seekFrameVideo"
                    />
                    <span class="frame-time">{{ runtime(frameTime) }} / {{ runtime(frameDuration) }}</span>
                  </div>
                  <div class="frame-foot">
                    <div class="frame-presets">
                      <button
                        v-for="pct in [0.1, 0.3, 0.55, 0.8]"
                        :key="pct"
                        type="button"
                        class="preset-chip"
                        @click="jumpFrameRatio(pct)"
                      >
                        {{ Math.round(pct * 100) }}%
                      </button>
                    </div>
                    <button
                      type="button"
                      class="mini-btn accent"
                      :disabled="writeBusy"
                      @click="captureAndUploadFrame"
                    >
                      截取并设为封面
                    </button>
                  </div>
                </template>
                <p v-else class="panel-hint">正在载入视频帧…</p>
              </div>

              <!-- Inline Video Player Preview -->
              <div v-if="showPreviewPlayer && isReadyVideo" class="preview-player-wrap">
                <MediaVideo
                  :key="mediaId + '-' + previewTicketSeq"
                  :url="contentUrl(mediaId)"
                  :hls="Boolean(mediaItem?.hls)"
                  @failed="onPreviewPlayerError"
                />
                <div v-if="previewError" class="preview-error-row">
                  <span>{{ previewError }}</span>
                  <button type="button" class="mini-btn" @click="reauthorizePreview">重新授权播放</button>
                </div>
              </div>
            </section>

            <!-- Video Content Analysis & Article Draft Preview Card (when ready video) -->
            <section v-if="isReadyVideo && analysis" class="panel-card" aria-label="内容分析与文章草稿">
              <div class="panel-head">
                <h2>内容分析与文章草稿</h2>
                <span class="analysis-chip" :class="analysis.status">{{ analysisStatusLabel }}</span>
              </div>
              <p v-if="analysis.status === 'queued' || analysis.status === 'running'" class="panel-hint">
                <LoaderCircle :size="13" class="spin inline-icon" />
                正在识别视频语音与画面文字，每 5 秒自动更新（不影响保存或送审）。
              </p>
              <p v-else-if="analysis.status === 'disabled'" class="panel-hint">
                当前环境未启用视频内容分析服务。
              </p>
              <div v-else-if="analysis.status === 'failed'" class="analysis-row">
                <span class="panel-hint">内容分析任务失败，不影响投稿与播放。</span>
                <button
                  type="button"
                  class="mini-btn accent"
                  :disabled="analysisRetryBusy"
                  @click="retryVideoAnalysis"
                >
                  {{ analysisRetryBusy ? '提交中…' : '重试分析' }}
                </button>
              </div>
              <div v-else-if="analysis.status === 'ready'" class="analysis-ready-body">
                <p v-if="analysisTotalSegments === 0" class="panel-hint">未识别到语音或画面文字。</p>
                <p v-else class="panel-hint">
                  已识别 {{ analysisSpeechCount }} 条语音片段、{{ analysisFrameCount }} 条画面文字。可先预览文章草稿，确认后再保存到草稿箱。
                </p>
                <div v-if="analysisTotalSegments > 0" class="analysis-row">
                  <button
                    type="button"
                    class="mini-btn accent"
                    :disabled="draftPreviewLoading"
                    @click="openDraftPreview"
                  >
                    {{ draftPreviewLoading ? '生成预览中…' : '生成文章草稿' }}
                  </button>
                </div>
              </div>
              <p v-if="analysisError" class="inline-error" role="alert">{{ analysisError }}</p>
            </section>
          </div>

          <!-- Right Column: Metadata Form & Actions -->
          <section class="panel-card form-column" aria-label="视频稿件表单">
            <div class="panel-head">
              <h2>稿件资料</h2>
              <span v-if="isDirty" class="dirty-pill">有未保存修改</span>
              <span v-else-if="submission.state !== 'new'" class="saved-pill">已同步</span>
            </div>

            <p v-if="isPending" class="locked-notice">
              当前稿件正在审核中，不能修改资料、更换封面或删除稿件。如需修改，请先点击下方「撤回审核」。
            </p>
            <p v-else-if="submission.state === 'approved' || submission.publicationStatus === 'published'" class="info-notice">
              修改已公开视频的标题、分类、简介或标签并保存草稿时，当前公开版本不受影响；重新送审后会暂时撤下公开版本，审核通过后再公开。
            </p>
            <p v-else-if="submission.state === 'rejected' || submission.state === 'withdrawn'" class="info-notice">
              驳回或撤回后的稿件需先保存一次修改，才能再次提交审核（直接点击「提交审核」时会自动先保存）。
            </p>

            <form class="meta-form" @submit.prevent="handleSaveDraft">
              <label class="field">
                <span class="field-top">
                  <strong>标题 <em>*</em></strong>
                  <small>{{ form.title.length }} / 100</small>
                </span>
                <input
                  v-model="form.title"
                  type="text"
                  maxlength="100"
                  :disabled="isPending || writeBusy"
                  placeholder="填写视频标题（送审必填，最多 100 字）"
                />
              </label>

              <div class="field">
                <span class="field-top">
                  <strong>分类 <em>*</em></strong>
                  <small>送审必选</small>
                </span>
                <div class="topic-grid" role="radiogroup" aria-label="视频分类">
                  <button
                    v-for="t in topics"
                    :key="t"
                    type="button"
                    class="topic-chip"
                    :class="{ active: form.topic === t }"
                    :aria-checked="form.topic === t"
                    role="radio"
                    :disabled="isPending || writeBusy"
                    @click="form.topic = t"
                  >
                    {{ t }}
                  </button>
                </div>
              </div>

              <label class="field">
                <span class="field-top">
                  <strong>简介</strong>
                  <small>{{ form.summary.length }} / 600</small>
                </span>
                <textarea
                  v-model="form.summary"
                  rows="4"
                  maxlength="600"
                  :disabled="isPending || writeBusy"
                  placeholder="介绍视频的核心内容、适用人群或关键时间点（选填，最多 600 字）"
                />
              </label>

              <div class="field">
                <span class="field-top">
                  <strong>标签</strong>
                  <small>{{ form.tags.length }} / 5（单个最多 20 字）</small>
                </span>
                <div class="tags-editor">
                  <span v-for="(tag, idx) in form.tags" :key="tag" class="tag-chip">
                    <span>#{{ tag }}</span>
                    <button
                      v-if="!isPending"
                      type="button"
                      :aria-label="'移除标签 ' + tag"
                      :disabled="writeBusy"
                      @click="removeTag(idx)"
                    >
                      ×
                    </button>
                  </span>
                  <input
                    v-if="form.tags.length < 5 && !isPending"
                    v-model="tagInput"
                    type="text"
                    maxlength="20"
                    class="tag-input"
                    :disabled="writeBusy"
                    placeholder="输入标签后按回车添加"
                    @keydown.enter.prevent="commitTag"
                    @keydown.,.prevent="commitTag"
                    @blur="commitTag"
                  />
                </div>
              </div>

              <p v-if="actionError" class="inline-error" role="alert">{{ actionError }}</p>

              <!-- Primary & Lifecycle Actions -->
              <div class="form-actions">
                <button
                  v-if="!isPending"
                  type="submit"
                  class="btn-secondary"
                  :disabled="writeBusy"
                >
                  {{ savingAction === 'save' ? '保存中…' : '保存草稿' }}
                </button>

                <button
                  v-if="!isPending"
                  type="button"
                  class="btn-primary"
                  :disabled="writeBusy || !canSubmit"
                  :title="submitDisabledReason"
                  @click="handleSubmit"
                >
                  {{ savingAction === 'submit' ? '送审中…' : '提交审核' }}
                </button>

                <button
                  v-if="canWithdraw"
                  type="button"
                  class="btn-warn"
                  :disabled="writeBusy"
                  @click="handleWithdraw"
                >
                  {{ savingAction === 'withdraw' ? '撤回中…' : isPending ? '撤回审核' : '撤回公开' }}
                </button>

                <button
                  v-if="canDiscardOrDelete"
                  type="button"
                  class="btn-danger-ghost"
                  :disabled="writeBusy"
                  @click="handleDiscardOrDelete"
                >
                  {{
                    savingAction === 'delete'
                      ? '处理中…'
                      : submission.publishedAt
                        ? '丢弃修改'
                        : '删除稿件'
                  }}
                </button>
              </div>

              <p v-if="!isPending && submitDisabledReason" class="submit-hint">
                {{ submitDisabledReason }}
              </p>
            </form>
          </section>
        </div>
      </template>
    </div>

    <el-dialog
      v-model="draftDialogOpen"
      title="文章草稿预览"
      width="min(700px, 92vw)"
      append-to-body
      :close-on-click-modal="!draftSaveBusy"
    >
      <div v-if="draftPreview" class="draft-preview-dialog">
        <p class="panel-hint">仅预览，确认后才会保存为个人文章草稿，不会自动发布。</p>
        <strong class="draft-preview-heading">{{ draftPreview.draft.title }}</strong>
        <!-- eslint-disable-next-line vue/no-v-html -- Preview Markdown is rendered via renderEditorMarkdown and sanitized via DOMPurify safeHtml. -->
        <div class="draft-preview-content" v-html="renderSafeDraftHtml(draftPreview.draft.content)" />
        <p v-if="draftSaveError" class="inline-error" role="alert">{{ draftSaveError }}</p>
      </div>
      <template #footer>
        <div class="draft-dialog-actions">
          <button type="button" class="btn-secondary btn-sm" :disabled="draftSaveBusy" @click="draftDialogOpen = false">
            取消
          </button>
          <button type="button" class="btn-primary btn-sm" :disabled="draftSaveBusy || !draftPreview" @click="confirmSaveDraft">
            {{ draftSaveBusy ? '保存中…' : '保存为文章草稿' }}
          </button>
        </div>
      </template>
    </el-dialog>
  </main>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import {
  AlertTriangle,
  ArrowLeft,
  CircleCheck,
  Film,
  FolderOpen,
  ImagePlus,
  LoaderCircle,
  Pause,
  Play,
  RefreshCw,
  Upload,
} from '@lucide/vue'
import ContentState from '@/components/ContentState.vue'
import MediaVideo from '@/components/MediaVideo.vue'
import { renderEditorMarkdown } from '@/utils/aiMarkdown'
import { latestRequest } from '@/utils/latestRequest'
import request from '@/utils/request'
import { safeHtml } from '@/utils/safeHtml'
import { confirmAction, notify } from '@/utils/feedback'
import {
  contentUrl,
  coverContentUrl,
  createSerialQueue,
  dateTimeLabel,
  drawCropped16x9,
  extractApiError,
  isVideoFilename,
  MAX_COVER_BYTES,
  MAX_FILENAME_LENGTH,
  MAX_VIDEO_BYTES,
  mediaStatusLabel,
  normalizeVideoTags,
  publicationStatusLabel,
  reviewReasonLabel,
  runtime,
  sha256Hex,
  submissionStateLabel,
  topics,
  VIDEO_CHUNK_BYTES,
  type MediaStatus,
  type PublicationStatus,
  type VideoAnalysis,
  type VideoAnalysisStatus,
  type VideoArticlePreview,
  type VideoSubmission,
  type VideoSubmissionFields,
} from '@/utils/videoChannel'

type MediaLibraryItem = {
  id: string
  name: string
  size: number
  received: number
  status: MediaStatus
  kind: 'video' | 'audio' | null
  duration: number | null
  progress: number
  error: string | null
  retryAt: number
  hls: boolean
  created?: number
  hashes?: string[]
  editVersion?: number
  publicationStatus?: PublicationStatus | null
  publishedAt?: number | null
  videoTitle?: string | null
}

const route = useRoute()
const router = useRouter()

const mediaId = computed(() => {
  if (route.name !== 'SubmitVideo') return ''
  const raw = route.params.id
  return typeof raw === 'string' && raw.trim() ? raw.trim() : ''
})

// Serial write queue shared by save, cover upload, submit, withdraw, discard/delete
const enqueueWrite = createSerialQueue()

// Library picker state
const libraryItems = ref<MediaLibraryItem[]>([])
const libraryLoading = ref(false)
const libraryError = ref('')

// Submission & media state
const submission = ref<VideoSubmission | null>(null)
const mediaItem = ref<MediaLibraryItem | null>(null)
const loadingSubmission = ref(false)
const loadError = ref('')
const actionError = ref('')
const conflictNotice = ref('')
const writeBusy = ref(false)
const savingAction = ref<'' | 'save' | 'cover' | 'submit' | 'withdraw' | 'delete'>('')

// Form state
const form = reactive<VideoSubmissionFields>({
  title: '',
  topic: '',
  summary: '',
  tags: [],
})
const tagInput = ref('')
const lastSyncedSnapshot = ref('')

// Upload state
const newFileInput = ref<HTMLInputElement>()
const resumeFileInput = ref<HTMLInputElement>()
const dragging = ref(false)
const uploading = ref(false)
const activeUploadId = ref('')
const pendingFile = ref<File | null>(null)
const uploadError = ref('')
let uploadController: AbortController | undefined

// Cover & preview state
const coverFileInput = ref<HTMLInputElement>()
const frameVideo = ref<HTMLVideoElement>()
const coverStamp = ref(0)
const coverLoadFailed = ref(false)
const previewAuthorized = ref(false)
const previewTicketSeq = ref(0)
const showPreviewPlayer = ref(false)
const previewError = ref('')
const showFramePicker = ref(false)
const frameVideoSrc = ref('')
const frameDuration = ref(0)
const frameTime = ref(0)
const frameError = ref('')

// Video AI analysis state (independent of submission/transcode state)
const VALID_ANALYSIS_STATUSES = new Set<VideoAnalysisStatus>([
  'queued',
  'running',
  'ready',
  'failed',
  'disabled',
])
const analysis = ref<VideoAnalysis | null>(null)
const analysisError = ref('')
const analysisRetryBusy = ref(false)
const draftPreview = ref<VideoArticlePreview | null>(null)
const draftDialogOpen = ref(false)
const draftPreviewLoading = ref(false)
const draftSaveBusy = ref(false)
const draftSaveError = ref('')
const analysisRequests = latestRequest()
let analysisPollTimer: number | undefined

const analysisStatusLabel = computed(() => {
  const st = analysis.value?.status
  if (st === 'queued' || st === 'running') return '分析中'
  if (st === 'ready') return '已就绪'
  if (st === 'failed') return '分析失败'
  if (st === 'disabled') return '未启用'
  return ''
})
const analysisSegments = computed(() => (Array.isArray(analysis.value?.segments) ? analysis.value!.segments! : []))
const analysisTotalSegments = computed(() => analysisSegments.value.length)
const analysisSpeechCount = computed(
  () => analysisSegments.value.filter((s) => s.kind === 'speech' || s.kind === 'mixed').length,
)
const analysisFrameCount = computed(() => analysisSegments.value.filter((s) => s.kind === 'frame').length)

function renderSafeDraftHtml(markdown: string): string {
  return safeHtml(renderEditorMarkdown(markdown || ''))
}

function clearAnalysisPoll() {
  window.clearTimeout(analysisPollTimer)
  analysisPollTimer = undefined
}

function scheduleAnalysisPoll(id: string) {
  clearAnalysisPoll()
  if (disposed || document.hidden || mediaId.value !== id) return
  const st = analysis.value?.status
  if (st !== 'queued' && st !== 'running') return
  analysisPollTimer = window.setTimeout(() => {
    void loadVideoAnalysis(id)
  }, 5000)
}

async function loadVideoAnalysis(id: string) {
  clearAnalysisPoll()
  if (!id || !/^[a-f0-9]{32}$/.test(id)) return
  const run = analysisRequests.begin()
  try {
    checkAccount()
    const res = await request.get<VideoAnalysis>(`/media/${id}/analysis`, { signal: run.signal })
    if (!run.isCurrent() || disposed || mediaId.value !== id) return
    const payload = res.data
    if (!payload || typeof payload !== 'object' || Array.isArray(payload) || !VALID_ANALYSIS_STATUSES.has(payload.status)) {
      analysis.value = null
      return
    }
    analysis.value = payload
    analysisError.value = ''
    if (payload.status === 'queued' || payload.status === 'running') {
      scheduleAnalysisPoll(id)
    }
  } catch {
    if (run.isCurrent() && !disposed && mediaId.value === id) {
      analysis.value = null
    }
  }
}

async function retryVideoAnalysis() {
  const id = mediaId.value
  if (!id || analysisRetryBusy.value) return
  analysisRetryBusy.value = true
  analysisError.value = ''
  try {
    checkAccount()
    await request.post<boolean>(`/media/${id}/analysis/retry`)
    notify.success('已重新提交内容分析任务')
    await loadVideoAnalysis(id)
  } catch (e) {
    const info = extractApiError(e, '重试分析失败')
    analysisError.value = info.message
    if (info.status === 409) void loadVideoAnalysis(id)
  } finally {
    analysisRetryBusy.value = false
  }
}

async function openDraftPreview() {
  const id = mediaId.value
  if (!id || draftPreviewLoading.value) return
  draftPreviewLoading.value = true
  analysisError.value = ''
  draftSaveError.value = ''
  try {
    checkAccount()
    const res = await request.post<VideoArticlePreview>(`/media/${id}/article-preview`, null, {
      timeout: 30000,
    })
    if (disposed || mediaId.value !== id) return
    if (!res.data?.draft) {
      analysisError.value = '未获取到草稿预览内容'
      return
    }
    draftPreview.value = res.data
    draftDialogOpen.value = true
  } catch (e) {
    const info = extractApiError(e, '生成文章预览失败')
    analysisError.value = info.message
    if (info.status === 409) void loadVideoAnalysis(id)
  } finally {
    draftPreviewLoading.value = false
  }
}

async function confirmSaveDraft() {
  const draft = draftPreview.value?.draft
  if (!draft || draftSaveBusy.value) return
  draftSaveBusy.value = true
  draftSaveError.value = ''
  try {
    checkAccount()
    // Reuse the exact same draft.clientRequestId across retries
    const res = await request.post<{ articleId?: string; id?: string }>('/article/create', draft)
    const savedId = res.data?.articleId || res.data?.id
    if (!savedId) {
      draftSaveError.value = '已提交保存，但未返回文章 ID，请前往草稿箱查看。'
      return
    }
    draftDialogOpen.value = false
    notify.success('已保存为文章草稿')
    void router.push({ path: '/edit-article', query: { id: String(savedId) } })
  } catch (e) {
    draftSaveError.value = extractApiError(e, '保存失败，请直接重试（不会重复建稿）').message
  } finally {
    draftSaveBusy.value = false
  }
}

function handleVisibilityChange() {
  const id = mediaId.value
  if (!id) return
  if (document.hidden) {
    clearAnalysisPoll()
  } else if (analysis.value?.status === 'queued' || analysis.value?.status === 'running') {
    void loadVideoAnalysis(id)
  }
}

let pollTimer: number | undefined
let renewTimer: number | undefined
let disposed = false
const account = localStorage.getItem('userId')

function checkAccount() {
  if (localStorage.getItem('userId') !== account) {
    throw new Error('登录账号已变化，请重新进入投稿页')
  }
}

function serializeFields(fields: VideoSubmissionFields): string {
  return JSON.stringify({
    title: (fields.title || '').trim(),
    topic: fields.topic || '',
    summary: (fields.summary || '').trim(),
    tags: normalizeVideoTags(fields.tags || []),
  })
}

function applyFieldsToForm(fields?: Partial<VideoSubmissionFields> | null) {
  form.title = fields?.title || ''
  form.topic = fields?.topic || ''
  form.summary = fields?.summary || ''
  form.tags = normalizeVideoTags(fields?.tags || [])
  lastSyncedSnapshot.value = serializeFields(form)
}

const isDirty = computed(() => serializeFields(form) !== lastSyncedSnapshot.value)

const selectableVideos = computed(() =>
  libraryItems.value.filter(
    (item) => item.kind === 'video' || (!item.kind && isVideoFilename(item.name)),
  ),
)

const effectiveMediaStatus = computed<MediaStatus>(
  () => mediaItem.value?.status || submission.value?.mediaStatus || 'uploading',
)

const effectiveKind = computed<'video' | 'audio' | null>(
  () => mediaItem.value?.kind ?? submission.value?.kind ?? null,
)

const effectiveProgress = computed(() =>
  mediaItem.value?.progress ?? submission.value?.progress ?? 0,
)

const uploadPercent = computed(() => {
  const m = mediaItem.value
  if (!m || !m.size) return 0
  return Math.min(100, Math.floor((100 * (m.received || 0)) / m.size))
})

const isReadyVideo = computed(
  () => effectiveMediaStatus.value === 'ready' && effectiveKind.value === 'video',
)

const isPending = computed(
  () => submission.value?.state === 'pending' || submission.value?.publicationStatus === 'pending',
)

const isPublishedPublicly = computed(
  () =>
    submission.value?.publicationStatus === 'published' ||
    Boolean(submission.value?.publishedAt),
)

const displaySubmissionState = computed(() => {
  const sub = submission.value
  if (!sub) return ''
  if (sub.state === 'draft' && (sub.publicationStatus === 'published' || sub.publishedAt)) {
    return '修改草稿'
  }
  return submissionStateLabel(sub.state)
})

const showReviewReasonBanner = computed(() => {
  const sub = submission.value
  if (!sub?.reviewReason) return false
  return (
    sub.publicationStatus === 'removed' ||
    sub.publicationStatus === 'rejected' ||
    sub.state === 'rejected'
  )
})

const canEditCover = computed(() => {
  if (!submission.value || !isReadyVideo.value) return false
  if (isPending.value || isPublishedPublicly.value) return false
  return true
})

const coverLockHint = computed(() => {
  if (!isReadyVideo.value) return '视频转码完成且类型为视频后，可上传自定义封面或从视频截帧。'
  if (isPending.value) return '视频正在审核中，如需更换封面请先撤回审核。'
  if (isPublishedPublicly.value) return '已公开视频更换封面需先撤回公开（撤回会保留当前修改草稿）。'
  return ''
})

const coverSrc = computed(() => {
  if (!mediaId.value || !isReadyVideo.value) return ''
  if (!isPublishedPublicly.value && !previewAuthorized.value) return ''
  return coverContentUrl(mediaId.value, coverStamp.value || submission.value?.editVersion || 0)
})

const canWithdraw = computed(() => {
  if (!submission.value) return false
  return isPending.value || isPublishedPublicly.value
})

const canDiscardOrDelete = computed(() => {
  const st = submission.value?.state
  return st === 'draft' || st === 'rejected' || st === 'withdrawn'
})

const submitDisabledReason = computed(() => {
  if (!submission.value) return ''
  if (effectiveKind.value === 'audio') return '音频素材不支持提交到视频频道'
  if (!isReadyVideo.value) return '请等待视频上传并转码完成后再提交审核'
  if (!form.title.trim()) return '请先填写视频标题'
  if (!topics.includes(form.topic as (typeof topics)[number])) return '请先选择视频分类'
  return ''
})

const canSubmit = computed(() => !isPending.value && !submitDisabledReason.value)

function formatBytes(bytes?: number | null) {
  if (!bytes) return '0 B'
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KiB'
  if (bytes < 1024 ** 3) return (bytes / 1024 ** 2).toFixed(2) + ' MiB'
  return (bytes / 1024 ** 3).toFixed(2) + ' GiB'
}

function commitTag() {
  const raw = tagInput.value.trim()
  if (!raw) return
  const parts = raw.split(/[,，]/).map((s) => s.trim()).filter(Boolean)
  form.tags = normalizeVideoTags([...form.tags, ...parts])
  tagInput.value = ''
}

function removeTag(index: number) {
  form.tags.splice(index, 1)
}

async function loadLibrary() {
  libraryLoading.value = true
  libraryError.value = ''
  try {
    checkAccount()
    const res = await request.get<MediaLibraryItem[]>('/media')
    libraryItems.value = Array.isArray(res.data) ? res.data : []
  } catch (e) {
    libraryError.value = extractApiError(e, '无法读取媒体库').message
  } finally {
    libraryLoading.value = false
  }
}

function selectExistingMedia(id: string) {
  void router.push('/submit-video/' + id)
}

async function authorizePreview(id: string, force = false) {
  if (!id || (!force && (isPublishedPublicly.value || previewAuthorized.value))) return
  try {
    checkAccount()
    await request.post(`/media/${id}/play`)
    if (disposed || mediaId.value !== id) return
    previewAuthorized.value = true
    previewTicketSeq.value++
    coverLoadFailed.value = false
    previewError.value = ''
  } catch {
    // Allow user to trigger manual re-auth if ticket fails
  }
}

async function reauthorizePreview() {
  if (!mediaId.value) return
  await authorizePreview(mediaId.value, true)
  if (showFramePicker.value) {
    frameError.value = ''
    frameVideoSrc.value = `${contentUrl(mediaId.value)}stream?t=${Date.now()}`
  }
}

function onCoverError() {
  coverLoadFailed.value = true
}

function onPreviewPlayerError() {
  previewError.value = '播放凭证可能已过期，请点击重新授权播放。'
}

function syncSubmissionMetadata(data: VideoSubmission, overwriteForm: boolean) {
  submission.value = data
  coverStamp.value = data.editVersion
  if (overwriteForm) {
    applyFieldsToForm(data.fields)
  }
}

async function refreshAll(overwriteForm: boolean) {
  const id = mediaId.value
  if (!id) return
  loadingSubmission.value = true
  loadError.value = ''
  try {
    checkAccount()
    const [subRes, mediaRes] = await Promise.all([
      request.get<VideoSubmission>(`/media/submissions/${id}`),
      request.get<MediaLibraryItem>(`/media/${id}`).catch(() => null),
    ])
    if (disposed || mediaId.value !== id) return
    if (mediaRes?.data) {
      mediaItem.value = mediaRes.data
    }
    syncSubmissionMetadata(subRes.data, overwriteForm || !isDirty.value)
    if (subRes.data.mediaStatus === 'ready' && subRes.data.kind === 'video') {
      void authorizePreview(id)
      void loadVideoAnalysis(id)
    } else {
      clearAnalysisPoll()
      analysis.value = null
    }
  } catch (e) {
    if (!disposed && mediaId.value === id) {
      loadError.value = extractApiError(e, '无法加载视频稿件详情').message
    }
  } finally {
    if (!disposed && mediaId.value === id) {
      loadingSubmission.value = false
    }
  }
}

async function pollMediaProgress() {
  const id = mediaId.value
  if (!id || uploading.value) return
  const status = effectiveMediaStatus.value
  if (status !== 'queued' && status !== 'processing') return
  try {
    checkAccount()
    const res = await request.get<MediaLibraryItem>(`/media/${id}`)
    if (disposed || mediaId.value !== id) return
    const prevStatus = mediaItem.value?.status || submission.value?.mediaStatus
    mediaItem.value = res.data
    if (submission.value) {
      submission.value = {
        ...submission.value,
        mediaStatus: res.data.status,
        kind: res.data.kind,
        progress: res.data.progress,
      }
    }
    if (prevStatus !== 'ready' && res.data.status === 'ready') {
      const subRes = await request.get<VideoSubmission>(`/media/submissions/${id}`).catch(() => null)
      if (!disposed && mediaId.value === id && subRes?.data) {
        // Preserve unsaved local form fields when transcoding completes!
        syncSubmissionMetadata(subRes.data, false)
      }
      if (res.data.kind === 'video') {
        void authorizePreview(id)
        void loadVideoAnalysis(id)
      }
    }
  } catch {
    // Keep polling silently on transient network glitches
  }
}

// --- Chunked Upload & Resume ---
function onDropNewFile(event: DragEvent) {
  dragging.value = false
  if (uploading.value) return
  const file = event.dataTransfer?.files?.[0]
  if (file) void uploadFile(file)
}

function onPickNewFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) void uploadFile(file)
}

function onPickResumeFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (file) void resumeUpload(file)
}

function validateVideoFile(file: File) {
  if (!globalThis.crypto?.subtle) {
    throw new Error('请使用 HTTPS 或本机地址上传，以便校验文件分片')
  }
  if (!file.size || file.size > MAX_VIDEO_BYTES) {
    throw new Error('视频文件大小须在 1 字节至 512 MiB 之间')
  }
  if (file.name.length > MAX_FILENAME_LENGTH) {
    throw new Error('文件名长度不能超过 180 个字符')
  }
}

async function runChunkUploadLoop(id: string, file: File, initialReceived: number, hashes: string[], signal: AbortSignal) {
  pendingFile.value = file
  for (let offset = 0; offset < file.size; offset += VIDEO_CHUNK_BYTES) {
    signal.throwIfAborted()
    const data = await file.slice(offset, offset + VIDEO_CHUNK_BYTES).arrayBuffer()
    const hash = await sha256Hex(data)
    if (offset < initialReceived) {
      if (hash !== hashes[offset / VIDEO_CHUNK_BYTES]) {
        pendingFile.value = null
        throw new Error('已上传部分与所选文件不同，请重新选择原文件续传')
      }
      continue
    }
    checkAccount()
    const res = await request.put<MediaLibraryItem>(`/media/${id}/chunk`, data, {
      params: { offset },
      signal,
      timeout: 90000,
      headers: {
        'Content-Type': 'application/octet-stream',
        'X-Chunk-SHA256': hash,
      },
    })
    if (signal.aborted || disposed || mediaId.value !== id) return
    // Chunk responses return MediaItem, NEVER overwrite submission.fields or submission.editVersion!
    mediaItem.value = res.data
    if (submission.value) {
      submission.value = {
        ...submission.value,
        mediaStatus: res.data.status,
        kind: res.data.kind ?? submission.value.kind,
        progress: res.data.progress ?? submission.value.progress,
      }
    }
  }
  pendingFile.value = null
}

async function uploadFile(file: File, id = '') {
  if (uploading.value || disposed) return
  uploadError.value = ''
  uploading.value = true
  const controller = new AbortController()
  uploadController = controller
  const { signal } = controller
  try {
    checkAccount()
    validateVideoFile(file)
    if (id) {
      const detail = (await request.get<MediaLibraryItem & { hashes: string[] }>(`/media/${id}`, { signal })).data
      if (signal.aborted || disposed || mediaId.value !== id) return
      if (detail.name !== file.name || detail.size !== file.size) {
        pendingFile.value = null
        throw new Error(`请选择原文件「${detail.name}」续传`)
      }
      mediaItem.value = detail
      if (detail.status !== 'uploading') {
        pendingFile.value = null
        await refreshAll(false)
        return
      }
      await runChunkUploadLoop(id, file, detail.received || 0, detail.hashes || [], signal)
      return
    }
    const created = (await request.post<MediaLibraryItem>('/media', { name: file.name, size: file.size }, { signal })).data
    if (signal.aborted || disposed) return
    mediaItem.value = created
    activeUploadId.value = created.id
    previewAuthorized.value = false
    coverLoadFailed.value = false
    await router.replace('/submit-video/' + created.id)
    if (signal.aborted || disposed || mediaId.value !== created.id) return
    try {
      const subRes = await request.get<VideoSubmission>(`/media/submissions/${created.id}`, { signal })
      if (signal.aborted || disposed) return
      syncSubmissionMetadata(subRes.data, true)
    } catch {
      if (signal.aborted || disposed) return
      submission.value = {
        id: created.id,
        editVersion: 0,
        state: 'new',
        publicationStatus: 'private',
        mediaStatus: created.status,
        kind: created.kind,
        progress: created.progress || 0,
        publishedAt: null,
        reviewReason: null,
        updatedAt: null,
        fields: { title: '', topic: '', summary: '', tags: [] },
      }
      applyFieldsToForm(submission.value.fields)
    }
    await runChunkUploadLoop(created.id, file, 0, [], signal)
  } catch (e) {
    if (!signal.aborted && !disposed) {
      uploadError.value = extractApiError(e, pendingFile.value ? '上传中断，请点击继续上传' : '无法开始上传').message
    }
  } finally {
    if (uploadController === controller) {
      uploadController = undefined
      uploading.value = false
      activeUploadId.value = ''
    }
  }
}

function resumeUpload(file: File) {
  if (mediaId.value) void uploadFile(file, mediaId.value)
}

function pauseUpload() {
  uploadController?.abort()
}

// --- Cover Upload & Video Frame Capture ---
async function onCoverFileSelected(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || !submission.value) return
  actionError.value = ''
  if (file.type === 'image/jpeg' || file.type === 'image/png') {
    if (file.size > MAX_COVER_BYTES) {
      actionError.value = '封面图片超过 5 MiB 上限，请压缩后再试。'
      return
    }
    await pushCoverBytes(file, file.type)
    return
  }
  if (file.size > 15 * 1024 * 1024) {
    actionError.value = '所选图片过大，请选择 5 MiB 以内的 JPG/PNG 图片。'
    return
  }
  try {
    const objectUrl = URL.createObjectURL(file)
    try {
      const img = await new Promise<HTMLImageElement>((resolve, reject) => {
        const el = new Image()
        el.onload = () => resolve(el)
        el.onerror = () => reject(new Error('无法解析所选图片'))
        el.src = objectUrl
      })
      const blob = await drawCropped16x9(img, img.naturalWidth, img.naturalHeight)
      if (blob.size > MAX_COVER_BYTES) {
        actionError.value = '生成的封面超过 5 MiB，请更换图片。'
        return
      }
      await pushCoverBytes(blob, 'image/jpeg')
    } finally {
      URL.revokeObjectURL(objectUrl)
    }
  } catch (e) {
    actionError.value = extractApiError(e, '封面图片处理失败').message
  }
}

async function toggleFramePicker() {
  showFramePicker.value = !showFramePicker.value
  if (!showFramePicker.value) {
    frameVideoSrc.value = ''
    frameDuration.value = 0
    return
  }
  frameError.value = ''
  frameDuration.value = 0
  if (mediaId.value) {
    await authorizePreview(mediaId.value)
    frameVideoSrc.value = `${contentUrl(mediaId.value)}stream`
  }
}

function onFrameVideoReady() {
  const v = frameVideo.value
  if (!v || !Number.isFinite(v.duration) || v.duration <= 0) return
  frameDuration.value = v.duration
  const initial = v.duration > 2 ? Math.min(1.5, v.duration * 0.15) : 0
  frameTime.value = Number(initial.toFixed(1))
  v.currentTime = frameTime.value
}

function seekFrameVideo() {
  const v = frameVideo.value
  if (v && Number.isFinite(frameTime.value)) {
    v.currentTime = frameTime.value
  }
}

function jumpFrameRatio(ratio: number) {
  if (!frameDuration.value) return
  frameTime.value = Number((frameDuration.value * ratio).toFixed(1))
  seekFrameVideo()
}

async function captureAndUploadFrame() {
  const v = frameVideo.value
  if (!v || !v.videoWidth || !v.videoHeight) {
    frameError.value = '画面尚未就绪，请稍等片刻后重试'
    return
  }
  try {
    const blob = await drawCropped16x9(v, v.videoWidth, v.videoHeight)
    if (blob.size > MAX_COVER_BYTES) {
      frameError.value = '截取画面超过 5 MiB 上限，请换一帧或上传本地图片'
      return
    }
    showFramePicker.value = false
    frameVideoSrc.value = ''
    await pushCoverBytes(blob, 'image/jpeg')
  } catch (e) {
    frameError.value = extractApiError(e, '截取画面失败').message
  }
}

async function togglePreviewPlayer() {
  showPreviewPlayer.value = !showPreviewPlayer.value
  if (showPreviewPlayer.value && mediaId.value) {
    previewError.value = ''
    await authorizePreview(mediaId.value)
  }
}

// --- Serialized Author Write Operations ---
function currentFormPayload(): VideoSubmissionFields {
  commitTag()
  return {
    title: form.title.trim(),
    topic: form.topic,
    summary: form.summary.trim(),
    tags: normalizeVideoTags(form.tags),
  }
}

async function handleConflict(fallbackMessage: string) {
  const id = mediaId.value
  if (!id) return
  try {
    const latest = (await request.get<VideoSubmission>(`/media/submissions/${id}`)).data
    // Preserve unsaved local form inputs! Only sync editVersion & server statuses.
    syncSubmissionMetadata(latest, false)
  } catch {
    // Keep existing local state if refresh also fails
  }
  conflictNotice.value =
    fallbackMessage ||
    '稿件状态或版本号已在其他页面或管理端更新。您的本地输入已保留，请核对最新状态后再确认提交。'
}

function adoptServerFields() {
  if (!submission.value) return
  applyFieldsToForm(submission.value.fields)
  conflictNotice.value = ''
  actionError.value = ''
}

async function pushCoverBytes(body: Blob | File, contentType: string) {
  const id = mediaId.value
  if (!id || !submission.value) return
  writeBusy.value = true
  savingAction.value = 'cover'
  actionError.value = ''
  try {
    await enqueueWrite(async () => {
      checkAccount()
      if (!submission.value) return
      const res = await request.put<VideoSubmission>(`/media/${id}/cover`, body, {
        params: { editVersion: submission.value.editVersion },
        headers: { 'Content-Type': contentType },
      })
      // Directly adopt updated submission & editVersion while preserving unsaved form inputs!
      if (res.data && typeof res.data === 'object') {
        syncSubmissionMetadata(res.data, false)
      }
      coverLoadFailed.value = false
      conflictNotice.value = ''
    })
    notify.success('封面已更新')
  } catch (e) {
    const info = extractApiError(e, '封面上传失败')
    if (info.status === 409) {
      await handleConflict(info.message)
    } else {
      actionError.value = info.message
    }
  } finally {
    writeBusy.value = false
    savingAction.value = ''
  }
}

async function handleSaveDraft() {
  const id = mediaId.value
  if (!id || !submission.value || isPending.value) return
  writeBusy.value = true
  savingAction.value = 'save'
  actionError.value = ''
  try {
    await enqueueWrite(async () => {
      checkAccount()
      if (!submission.value) return
      const payload = currentFormPayload()
      const res = await request.put<VideoSubmission>(`/media/submissions/${id}`, payload, {
        params: { editVersion: submission.value.editVersion },
      })
      syncSubmissionMetadata(res.data, true)
      conflictNotice.value = ''
    })
    notify.success('视频草稿已保存')
  } catch (e) {
    const info = extractApiError(e, '保存草稿失败')
    if (info.status === 409) {
      await handleConflict(info.message)
    } else {
      actionError.value = info.message
    }
  } finally {
    writeBusy.value = false
    savingAction.value = ''
  }
}

async function handleSubmit() {
  const id = mediaId.value
  if (!id || !submission.value || !canSubmit.value) return
  commitTag()
  const payload = currentFormPayload()
  if (!payload.title) {
    actionError.value = '请先填写视频标题'
    return
  }
  if (!topics.includes(payload.topic as (typeof topics)[number])) {
    actionError.value = '请先选择视频分类'
    return
  }

  const warningText = isPublishedPublicly.value
    ? '重新送审会先撤下当前公开播放的视频版本，待管理员审核通过后才会重新公开。确认提交审核？'
    : '提交后稿件将进入管理员审核队列，审核期间不可修改资料或更换封面。确认提交审核？'

  const confirmed = await confirmAction(warningText, '提交视频审核', {
    confirmText: '确认送审',
  })
  if (!confirmed) return

  writeBusy.value = true
  savingAction.value = 'submit'
  actionError.value = ''
  try {
    await enqueueWrite(async () => {
      checkAccount()
      if (!submission.value) return
      // Save draft first if local edits are unsaved OR state is not 'draft' (e.g. new / rejected / withdrawn / approved)
      if (isDirty.value || submission.value.state !== 'draft') {
        const saved = await request.put<VideoSubmission>(`/media/submissions/${id}`, payload, {
          params: { editVersion: submission.value.editVersion },
        })
        syncSubmissionMetadata(saved.data, true)
      }
      const submitted = await request.post<VideoSubmission>(`/media/submissions/${id}/submit`, null, {
        params: { editVersion: submission.value.editVersion },
      })
      syncSubmissionMetadata(submitted.data, true)
      conflictNotice.value = ''
    })
    notify.success('已提交审核，审核通过后将公开展示')
  } catch (e) {
    const info = extractApiError(e, '提交审核失败')
    if (info.status === 409) {
      await handleConflict(info.message)
    } else {
      actionError.value = info.message
    }
  } finally {
    writeBusy.value = false
    savingAction.value = ''
  }
}

async function handleWithdraw() {
  const id = mediaId.value
  if (!id || !submission.value || !canWithdraw.value) return
  const wasPending = isPending.value
  const msg = wasPending
    ? '撤回后该稿件将退出审核队列，可继续编辑并重新保存送审。确认撤回？'
    : '撤回公开后访客将无法继续播放此视频；若存在未提交的修改草稿，修改内容会保留。确认撤回？'
  const confirmed = await confirmAction(msg, wasPending ? '撤回审核' : '撤回公开', {
    confirmText: '确认撤回',
  })
  if (!confirmed) return

  writeBusy.value = true
  savingAction.value = 'withdraw'
  actionError.value = ''
  try {
    await enqueueWrite(async () => {
      checkAccount()
      if (!submission.value) return
      const res = await request.post<VideoSubmission>(`/media/submissions/${id}/withdraw`, null, {
        params: { editVersion: submission.value.editVersion },
      })
      syncSubmissionMetadata(res.data, !isDirty.value)
      conflictNotice.value = ''
    })
    notify.success(wasPending ? '已撤回审核' : '已撤回公开')
  } catch (e) {
    const info = extractApiError(e, '撤回失败')
    if (info.status === 409) {
      await handleConflict(info.message)
    } else {
      actionError.value = info.message
    }
  } finally {
    writeBusy.value = false
    savingAction.value = ''
  }
}

async function handleDiscardOrDelete() {
  const id = mediaId.value
  if (!id || !submission.value || !canDiscardOrDelete.value) return
  const hasPublic = Boolean(submission.value.publishedAt)
  const msg = hasPublic
    ? '确定丢弃当前未提交的修改吗？已公开视频版本和底层素材均不受影响。'
    : '确定删除此视频稿件记录吗？仅清除稿件信息，底层视频素材会保留在「我的媒体库」中。'
  const confirmed = await confirmAction(msg, hasPublic ? '丢弃修改' : '删除稿件', {
    confirmText: hasPublic ? '丢弃修改' : '删除稿件',
    type: 'warning',
  })
  if (!confirmed) return

  writeBusy.value = true
  savingAction.value = 'delete'
  actionError.value = ''
  try {
    await enqueueWrite(async () => {
      checkAccount()
      if (!submission.value) return
      // ONLY call DELETE /media/submissions/{id}?editVersion=N — NEVER DELETE /media/{id}!
      const res = await request.delete<VideoSubmission>(`/media/submissions/${id}`, {
        params: { editVersion: submission.value.editVersion },
      })
      syncSubmissionMetadata(res.data, true)
      conflictNotice.value = ''
    })
    notify.success(hasPublic ? '已丢弃未提交修改' : '稿件已删除，底层素材已保留')
  } catch (e) {
    const info = extractApiError(e, '操作失败')
    if (info.status === 409) {
      await handleConflict(info.message)
    } else {
      actionError.value = info.message
    }
  } finally {
    writeBusy.value = false
    savingAction.value = ''
  }
}

// Creating a draft only assigns its URL. Switching drafts must not race a pending write.
onBeforeRouteUpdate((to, from) => to.params.id === from.params.id || !writeBusy.value)
watch(
  mediaId,
  (nextId, prevId) => {
    actionError.value = ''
    conflictNotice.value = ''
    showFramePicker.value = false
    frameVideoSrc.value = ''
    showPreviewPlayer.value = false
    previewError.value = ''

    if (nextId && nextId === activeUploadId.value && !prevId) return
    uploadController?.abort()
    pendingFile.value = null
    uploadError.value = ''
    tagInput.value = ''
    loadError.value = ''
    loadingSubmission.value = false
    previewAuthorized.value = false
    coverLoadFailed.value = false
    submission.value = null
    mediaItem.value = null
    clearAnalysisPoll()
    analysisRequests.cancel()
    analysis.value = null
    analysisError.value = ''
    draftPreview.value = null
    draftDialogOpen.value = false
    if (route.name !== 'SubmitVideo') return
    if (nextId) void refreshAll(true)
    else void loadLibrary()
  },
  { immediate: true },
)

onMounted(() => {
  document.addEventListener('visibilitychange', handleVisibilityChange)
  pollTimer = window.setInterval(() => {
    void pollMediaProgress()
  }, 3000)
  renewTimer = window.setInterval(() => {
    if (mediaId.value && previewAuthorized.value && isReadyVideo.value && !isPublishedPublicly.value) {
      void authorizePreview(mediaId.value, true)
    }
  }, 20 * 60 * 1000)
})

onBeforeUnmount(() => {
  disposed = true
  clearAnalysisPoll()
  analysisRequests.cancel()
  document.removeEventListener('visibilitychange', handleVisibilityChange)
  window.clearInterval(pollTimer)
  window.clearInterval(renewTimer)
  uploadController?.abort()
})
</script>

<style scoped>
.video-submit-page {
  min-height: 100vh;
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font-family: var(--ej-font);
  padding: calc(var(--ej-header-height, 72px) + 26px) clamp(16px, 4vw, 48px) 72px;
}

.submit-shell {
  max-width: 1180px;
  margin: 0 auto;
  display: grid;
  gap: 20px;
}

.top-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
}

.top-links,
.top-right-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.pill-link,
.pill-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 14px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-surface);
  color: var(--ej-ink);
  font: inherit;
  font-size: 13px;
  font-weight: 600;
  text-decoration: none;
  cursor: pointer;
  transition: background 160ms ease, border-color 160ms ease, color 160ms ease;
}

.pill-link:hover,
.pill-btn:hover:not(:disabled) {
  background: var(--studio-lime);
  border-color: var(--ej-ink);
  color: var(--ej-on-color);
}

.pill-link.accent {
  background: color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.5), var(--ej-surface));
  border-color: var(--ej-ink);
}

.page-head h1 {
  margin: 0;
  font-size: clamp(26px, 3.6vw, 38px);
  font-weight: 800;
  letter-spacing: -0.025em;
}

.page-sub {
  margin: 8px 0 0;
  color: var(--ej-muted);
  font-size: 14px;
  line-height: 1.65;
}

/* Picker Layout */
.picker-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr);
  gap: 20px;
  align-items: start;
}

.upload-dropzone,
.library-picker,
.panel-card {
  background: var(--ej-surface);
  border: 1.5px solid var(--ej-ink);
  border-radius: 20px;
  padding: 24px;
  box-shadow: var(--ej-shadow);
  min-width: 0;
}

.upload-dropzone {
  border-style: dashed;
  text-align: center;
  display: grid;
  justify-items: center;
  gap: 12px;
  padding: 40px 24px;
  transition: background 180ms ease, border-color 180ms ease;
}

.upload-dropzone.dragging {
  background: color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.4), var(--ej-surface));
}

.drop-icon {
  width: 58px;
  height: 58px;
  border-radius: 16px;
  border: 1.5px solid var(--ej-ink);
  background: var(--studio-lime);
  color: var(--ej-on-color);
  display: grid;
  place-items: center;
}

.upload-dropzone h2,
.library-head h2,
.panel-head h2 {
  margin: 0;
  font-size: 18px;
  font-weight: 750;
}

.upload-dropzone p,
.library-head p {
  margin: 0;
  color: var(--ej-muted);
  font-size: 13px;
  line-height: 1.6;
}

.spec-chips {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
}

.spec-chips span {
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  font-size: 12px;
  color: var(--ej-muted);
}

.library-picker {
  display: grid;
  gap: 16px;
}

.library-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.library-empty {
  padding: 36px 16px;
  border: 1px dashed var(--ej-line);
  border-radius: 14px;
  text-align: center;
  color: var(--ej-muted);
  display: grid;
  justify-items: center;
  gap: 6px;
}

.library-empty p {
  margin: 0;
  color: var(--ej-ink);
  font-weight: 650;
  font-size: 14px;
}

.library-empty span {
  font-size: 12.5px;
}

.library-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 10px;
  max-height: 440px;
  overflow-y: auto;
}

.library-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 14px;
  border-radius: 14px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
}

.library-row-main {
  min-width: 0;
  display: grid;
  gap: 5px;
}

.library-row-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.library-row-title strong {
  font-size: 14px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  max-width: 280px;
}

.library-row-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12px;
  color: var(--ej-muted);
}

/* Workspace Layout */
.workspace-grid {
  display: grid;
  grid-template-columns: minmax(0, 440px) minmax(0, 1fr);
  gap: 20px;
  align-items: start;
}

.status-strip,
.notice-banner {
  grid-column: 1 / -1;
}

.status-strip {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 14px 20px;
  padding: 16px 20px;
  border-radius: 18px;
  border: 1.5px solid var(--ej-ink);
  background: var(--ej-surface);
  box-shadow: var(--ej-shadow);
}

.status-group {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 16px 24px;
}

.status-cell {
  display: flex;
  align-items: center;
  gap: 8px;
}

.status-kicker {
  font-size: 12px;
  color: var(--ej-muted);
  font-weight: 600;
}

.status-timestamps {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 12px;
  color: var(--ej-muted);
  font-variant-numeric: tabular-nums;
}

.badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  color: var(--ej-ink);
  white-space: nowrap;
}

.badge.state.draft,
.badge.state.new {
  background: var(--ej-canvas);
}

.badge.state.pending,
.badge.pub.pending,
.badge.media.processing,
.badge.media.queued {
  background: color-mix(in srgb, #fff0d1 var(--ej-tint), var(--ej-surface));
  color: color-mix(in srgb, #8b631a var(--ej-shade), var(--ej-ink));
}

.badge.state.approved,
.badge.pub.published,
.badge.media.ready {
  background: color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.55), var(--ej-surface));
  border-color: var(--ej-ink);
}

.badge.state.rejected,
.badge.pub.rejected,
.badge.pub.removed,
.badge.media.failed {
  background: color-mix(in srgb, #ffe4dc var(--ej-tint), var(--ej-surface));
  color: color-mix(in srgb, #994735 var(--ej-shade), var(--ej-ink));
}

.notice-banner {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  padding: 15px 18px;
  border-radius: 16px;
  border: 1.5px solid var(--ej-ink);
}

.notice-banner.danger {
  background: color-mix(in srgb, #fff1e9 var(--ej-tint), var(--ej-surface));
  color: color-mix(in srgb, #8b3c2c var(--ej-shade), var(--ej-ink));
}

.notice-banner.warn {
  background: color-mix(in srgb, #fff6db var(--ej-tint), var(--ej-surface));
  color: color-mix(in srgb, #7a5410 var(--ej-shade), var(--ej-ink));
}

.notice-banner svg {
  flex-shrink: 0;
  margin-top: 2px;
}

.notice-body {
  display: grid;
  gap: 5px;
  min-width: 0;
}

.notice-body p,
.notice-body small {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.conflict-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 6px;
}

/* Left Media Column */
.media-column {
  display: grid;
  gap: 18px;
  min-width: 0;
}

.panel-card {
  display: grid;
  gap: 14px;
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}

.media-id-pill {
  padding: 3px 8px;
  border-radius: 6px;
  background: var(--ej-canvas);
  border: 1px solid var(--ej-line);
  font-size: 11px;
  color: var(--ej-muted);
}

.file-summary {
  display: grid;
  gap: 4px;
}

.file-name {
  font-size: 14px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-meta {
  font-size: 12px;
  color: var(--ej-muted);
}

.progress-panel {
  padding: 14px;
  border-radius: 14px;
  background: var(--ej-canvas);
  border: 1px solid var(--ej-line);
  display: grid;
  gap: 8px;
}

.progress-panel.failed {
  border-color: var(--studio-coral);
}

.progress-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 13px;
}

.inline-icon {
  vertical-align: -2px;
  margin-right: 4px;
}

progress {
  width: 100%;
  height: 8px;
  border-radius: 999px;
  accent-color: var(--ej-ink);
}

.progress-hint,
.panel-hint {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.6;
  color: var(--ej-muted);
}

.progress-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.failed-title {
  margin: 0;
  font-size: 13.5px;
  font-weight: 700;
  color: #b44a36;
}

.failed-reason {
  margin: 0;
  font-size: 13px;
  color: var(--ej-body);
}

.ready-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 12px;
  background: color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.35), var(--ej-canvas));
  font-size: 13px;
  font-weight: 600;
}

/* Cover & Preview */
.cover-toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.mini-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 10px;
  border-radius: 8px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font: inherit;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.mini-btn:hover:not(:disabled) {
  border-color: var(--ej-ink);
}

.mini-btn.accent {
  background: var(--studio-lime);
  border-color: var(--ej-accent);
  color: var(--ej-on-color);
}

.mini-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.cover-box {
  position: relative;
  aspect-ratio: 16 / 9;
  width: 100%;
  border-radius: 12px;
  overflow: hidden;
  border: 1px solid var(--ej-line);
  background: #141416;
  display: grid;
  place-items: center;
}

.cover-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.cover-empty {
  display: grid;
  justify-items: center;
  gap: 8px;
  padding: 18px;
  color: #a1a1aa;
  font-size: 12.5px;
  text-align: center;
}

.frame-picker {
  padding: 12px;
  border-radius: 12px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  display: grid;
  gap: 8px;
}

.frame-video-wrap {
  aspect-ratio: 16 / 9;
  border-radius: 8px;
  overflow: hidden;
  background: #000;
}

.frame-video-wrap video {
  width: 100%;
  height: 100%;
  object-fit: contain;
  display: block;
}

.frame-scrubber {
  display: flex;
  align-items: center;
  gap: 10px;
}

.frame-scrubber input[type='range'] {
  flex: 1;
}

.frame-time {
  font-size: 11.5px;
  color: var(--ej-muted);
  font-variant-numeric: tabular-nums;
}

.frame-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.frame-presets {
  display: flex;
  gap: 6px;
}

.preset-chip {
  padding: 3px 8px;
  border-radius: 6px;
  border: 1px solid var(--ej-line);
  background: var(--ej-surface);
  color: var(--ej-ink);
  font: inherit;
  font-size: 11px;
  cursor: pointer;
}

.preview-player-wrap {
  display: grid;
  gap: 8px;
}

.preview-error-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  font-size: 12.5px;
  color: #b44a36;
}

/* Right Form Column */
.dirty-pill,
.saved-pill {
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 700;
}

.dirty-pill {
  background: color-mix(in srgb, #fff0d1 var(--ej-tint), var(--ej-surface));
  color: color-mix(in srgb, #8b631a var(--ej-shade), var(--ej-ink));
}

.saved-pill {
  background: var(--ej-canvas);
  color: var(--ej-muted);
}

.locked-notice,
.info-notice {
  margin: 0;
  padding: 11px 14px;
  border-radius: 12px;
  font-size: 12.5px;
  line-height: 1.65;
  background: var(--ej-canvas);
  border: 1px solid var(--ej-line);
  color: var(--ej-body);
}

.locked-notice {
  border-color: #d99b38;
}

.meta-form {
  display: grid;
  gap: 16px;
}

.field {
  display: grid;
  gap: 8px;
}

.field-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 13.5px;
}

.field-top em {
  color: #c33;
  font-style: normal;
}

.field-top small {
  color: var(--ej-muted);
  font-size: 12px;
}

.meta-form input[type='text'],
.meta-form textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 10px 13px;
  border-radius: 12px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font: inherit;
  font-size: 14px;
  line-height: 1.5;
}

.meta-form input[type='text']:focus,
.meta-form textarea:focus {
  outline: 2px solid var(--ej-ink);
  outline-offset: 1px;
}

.topic-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.topic-chip {
  padding: 7px 14px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font: inherit;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: background 140ms ease, border-color 140ms ease;
}

.topic-chip:hover:not(:disabled) {
  border-color: var(--ej-ink);
}

.topic-chip.active {
  background: var(--studio-lime);
  border-color: var(--ej-accent);
  color: var(--ej-on-color);
}

.topic-chip:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.tags-editor {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 12px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  min-height: 44px;
}

.tag-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 999px;
  background: var(--ej-surface);
  border: 1px solid var(--ej-ink);
  font-size: 12.5px;
  font-weight: 600;
}

.tag-chip button {
  border: 0;
  background: transparent;
  color: var(--ej-muted);
  font-size: 15px;
  line-height: 1;
  padding: 0 2px;
  cursor: pointer;
}

.tag-input {
  flex: 1;
  min-width: 140px;
  border: 0 !important;
  background: transparent !important;
  padding: 4px !important;
  outline: none !important;
}

.inline-error {
  margin: 0;
  font-size: 13px;
  color: #b44a36;
  line-height: 1.5;
}

.form-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding-top: 6px;
}

.submit-hint {
  margin: 0;
  font-size: 12px;
  color: var(--ej-muted);
}

.btn-primary,
.btn-secondary,
.btn-warn,
.btn-danger-ghost,
.btn-quiet {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 9px 18px;
  border-radius: 999px;
  font: inherit;
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
  border: 1.5px solid var(--ej-ink);
  transition: transform 150ms ease, background 150ms ease;
}

.btn-sm {
  padding: 6px 13px;
  font-size: 12.5px;
}

.btn-primary {
  background: var(--studio-lime);
  color: var(--ej-on-color);
}

.btn-secondary {
  background: var(--ej-surface);
  color: var(--ej-ink);
}

.btn-warn {
  background: color-mix(in srgb, #fff0d1 var(--ej-tint), var(--ej-surface));
  color: color-mix(in srgb, #7a5410 var(--ej-shade), var(--ej-ink));
}

.btn-danger-ghost {
  margin-left: auto;
  border-color: var(--ej-line);
  background: transparent;
  color: #b44a36;
}

.btn-danger-ghost:hover:not(:disabled) {
  border-color: #b44a36;
  background: color-mix(in srgb, #ffe4dc var(--ej-tint), var(--ej-surface));
}

.btn-quiet {
  border-color: var(--ej-line);
  background: transparent;
  color: var(--ej-muted);
}

button:disabled {
  opacity: 0.48;
  cursor: not-allowed;
}

.spin {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 960px) {
  .picker-layout,
  .workspace-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 600px) {
  .upload-dropzone,
  .library-picker,
  .panel-card {
    padding: 18px;
  }

  .btn-danger-ghost {
    margin-left: 0;
  }
}

.analysis-chip {
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--ej-soft);
  color: var(--ej-muted);
  font-size: 12px;
  font-weight: 600;
}

.analysis-chip.ready {
  background: var(--ej-accent-soft);
  color: var(--ej-accent);
}

.analysis-chip.failed {
  background: rgba(240, 75, 75, 0.12);
  color: #dc2626;
}

.analysis-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}

.analysis-ready-body {
  display: grid;
  gap: 10px;
}

.draft-preview-dialog {
  display: grid;
  gap: 12px;
}

.draft-preview-heading {
  font-size: 16px;
  color: var(--ej-ink);
}

.draft-preview-content {
  max-height: 360px;
  overflow-y: auto;
  padding: 14px 16px;
  border-radius: 8px;
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font-size: 14px;
  line-height: 1.75;
}

.draft-dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
</style>
