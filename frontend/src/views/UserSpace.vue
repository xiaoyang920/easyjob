<template>
  <div class="user-space-page">
    <!-- 用户信息头部 -->
    <div class="space-header">
      <ContentState v-if="profileLoading" kind="loading" title="正在加载个人空间" />
      <ContentState v-else-if="profileError" kind="error" title="个人空间暂时无法加载" :description="profileError" @retry="fetchUserInfo" />
      <div v-else class="space-profile-card">
        <SpaceBanner :url="userInfo.spaceBannerUrl" :position="userInfo.spaceBannerView?.y ?? userInfo.spaceBannerPosition ?? 50"
          :x="userInfo.spaceBannerView?.x" :ratio="userInfo.spaceBannerView?.ratio" />
        <div class="header-content">
        <SpaceAvatar class="user-avatar" :src="userInfo.avatar" :name="userInfo.nickName" :pendant-url="pendantUrl" alt="用户头像" />
        <div class="user-info">
          <div class="space-kicker">个人空间</div>
          <div class="username">
            <span v-if="userInfo.nickName">{{ userInfo.nickName }}</span>
            <span v-if="userInfo.role === 2" class="user-badge admin">管理员</span>
            <span v-else class="user-badge">普通用户</span>
          </div>
          <div v-if="userInfo.personIntroduction" class="user-intro">{{ userInfo.personIntroduction }}</div>
          <div class="user-stats">
            <div class="stat-item" @click="goToFollowers">
              <span class="stat-value">{{ userInfo.followerCount || 0 }}</span>
              <span class="stat-label">粉丝</span>
            </div>
            <div class="stat-item" @click="goToFollowing">
              <span class="stat-value">{{ userInfo.followingCount || 0 }}</span>
              <span class="stat-label">关注</span>
            </div>
            <div class="stat-item">
              <span class="stat-value">{{ userInfo.articleCount || 0 }}</span>
              <span class="stat-label">文章</span>
            </div>
            <div v-if="videoTotal !== null" class="stat-item" @click="switchTab('video')">
              <span class="stat-value">{{ videoTotal }}</span>
              <span class="stat-label">视频</span>
            </div>
          </div>
        </div>
        <div class="header-actions">
          <template v-if="isOwner">
            <RouterLink class="action-btn" to="/edit-profile">编辑资料</RouterLink>
            <RouterLink class="action-btn" to="/growth-shop">硬币商城</RouterLink>
            <RouterLink class="action-btn" to="/space-customization">空间装扮</RouterLink>
            <RouterLink class="action-btn" to="/my-media">我的媒体</RouterLink>
          </template>
          <template v-else>
            <FollowButton v-if="userId" :user-id="userId" @changed="followRelationshipChanged" />
            <button class="action-btn chat-btn" :disabled="chatBusy" @click="startChat">
              <svg width="16" height="16" viewBox="0 0 1024 1024" fill="currentColor">
                <path d="M535.552 796.444444H739.555556q70.712889 0 120.661333-50.005333Q910.222222 696.490667 910.222222 625.777778V341.333333q0-70.712889-50.005333-120.661333Q810.268444 170.666667 739.555556 170.666667H284.444444q-70.712889 0-120.661333 50.005333Q113.777778 270.620444 113.777778 341.333333v284.444445q0 70.712889 50.005333 120.661333Q213.731556 796.444444 284.444444 796.444444h13.084445q4.266667 8.533333 9.898667 16.497778 21.219556 30.151111 55.751111 44.487111 34.531556 14.279111 70.883555 7.964445 39.310222-6.826667 68.152889-35.612445L535.552 796.444444zM739.555556 682.666667H512a56.888889 56.888889 0 0 0-40.220444 16.668444l-50.005334 50.005333q-6.485333 6.485333-15.018666 2.958223Q398.222222 748.771556 398.222222 739.555556a56.888889 56.888889 0 0 0-56.888889-56.888889H284.444444q-23.552 0-40.220444-16.668445T227.555556 625.777778V341.333333q0-23.552 16.668444-40.220444T284.444444 284.444444h455.111112q23.552 0 40.220444 16.668445T796.444444 341.333333v284.444445q0 23.552-16.668444 40.220444T739.555556 682.666667zM341.333333 540.444444a56.888889 56.888889 0 1 0 0-113.777777 56.888889 56.888889 0 0 0 0 113.777777z m170.666667 0a56.888889 56.888889 0 1 0 0-113.777777 56.888889 56.888889 0 0 0 0 113.777777z m170.666667 0a56.888889 56.888889 0 1 0 0-113.777777 56.888889 56.888889 0 0 0 0 113.777777z"/>
              </svg>
              私聊
            </button>
          </template>
        </div>
        </div>
      </div>
    </div>

    <!-- 主要内容 -->
    <div class="main-content">
      <!-- 左侧内容 -->
      <div class="content-left">
        <!-- 标签页 -->
        <div class="tabs">
          <div 
            :class="['tab-item', { active: currentTab === 'article' }]"
            @click="switchTab('article')"
          >
            <SpaceIcon :pack="iconPack" name="article"><svg viewBox="0 0 24 24"><path d="M14 2H6c-1.1 0-2 .9-2 2v16c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V8l-6-6zM6 20V4h7v5h5v11H6z"/></svg></SpaceIcon>
            文章
            <span class="tab-badge">{{ userInfo.articleCount || 0 }}</span>
          </div>
          <div
            :class="['tab-item', { active: currentTab === 'video' }]"
            @click="switchTab('video')"
          >
            <svg viewBox="0 0 24 24" width="17" height="17" fill="currentColor" aria-hidden="true">
              <path d="M17 10.5V7c0-.55-.45-1-1-1H4c-.55 0-1 .45-1 1v10c0 .55.45 1 1 1h12c.55 0 1-.45 1-1v-3.5l4 4v-11l-4 4z"/>
            </svg>
            视频
            <span v-if="videoTotal !== null" class="tab-badge">{{ videoTotal }}</span>
          </div>
          <div 
            :class="['tab-item', { active: currentTab === 'collect' }]"
            @click="switchTab('collect')"
          >
            <SpaceIcon :pack="iconPack" name="collect"><svg viewBox="0 0 1059 1024"><path d="M253.488042 1024c-16.9 0-33.2875-5.1125-47.6125-15.3625-26.625-18.425-39.425-49.6625-34.3125-81.925l40.9625-251.9c1.5375-10.2375-1.5375-20.475-8.7-27.65L28.213042 466.4375c-22.0125-22.525-29.1875-55.3-19.45-84.9875 9.725-29.7 35.325-51.2 66.05-55.8125l237.575-36.35c10.75-1.5375 19.4625-8.1875 24.0625-17.925L441.388042 48.125c13.825-29.7 42.5-48.125 75.2625-48.125s61.4375 18.4375 75.2625 48.125l104.45 223.2375c4.6125 9.725 13.825 16.375 24.0625 17.925L958.000542 325.625a82.355 82.355 0 0 1 66.05 55.8125c10.2375 29.7 2.5625 62.4625-19.45 84.9875l-175.625 180.7375c-7.1625 7.175-10.2375 17.925-8.7 27.65l40.9625 251.9c5.125 31.75-8.1875 63.4875-34.3 81.925-26.1125 18.4375-59.9 20.4875-88.0625 4.6125l-206.85-114.6875c-9.725-5.1125-20.9875-5.1125-30.7125 0l-207.3625 115.2c-12.8125 6.65-26.6375 10.2375-40.4625 10.2375zM516.650542 51.2c-12.8 0-23.55 7.1625-29.1875 18.4375L383.525542 292.875c-11.775 25.0875-35.325 43.0125-62.975 47.1l-237.575 36.35c-12.2875 2.05-21.5 9.7375-25.6 21.5-4.1 11.775-1.025 24.0625 7.675 32.775L240.688042 611.325c18.4375 18.95 26.625 45.5625 22.525 71.675L222.250542 934.9125c-2.05 12.8 3.075 24.575 13.3125 31.7375 10.2375 7.175 23.0375 7.6875 33.7875 1.5375l207.3625-115.2c25.0875-13.825 55.3-13.825 80.3875 0l207.3625 115.2c10.75 6.1375 23.55 5.625 33.8-1.5375 10.2375-7.1625 15.3625-18.95 13.3125-31.7375L770.625542 683.0125c-4.1-26.1125 4.1-52.7375 22.525-71.675l175.625-180.7375c8.7-8.7 11.2625-20.9875 7.675-32.775-4.0875-11.775-13.3125-19.9625-25.6-21.5l-237.5625-36.35c-27.65-4.0875-51.2-22.0125-62.975-47.1L545.838042 69.6375c-5.625-11.2625-16.375-18.4375-29.1875-18.4375z m0 0" fill="currentColor"/></svg></SpaceIcon>
            收藏
          </div>
          <div 
            :class="['tab-item', { active: currentTab === 'like' }]"
            @click="switchTab('like')"
          >
            <SpaceIcon :pack="iconPack" name="like"><svg viewBox="0 0 1024 1024">
              <path d="M939.358251 423.424662c-23.01825-37.252439-62.924121-60.779272-107.019409-63.209624-2.755764-0.38681-5.510504-0.579191-8.347109-0.579191l-152.202471-0.121773c6.649444-28.975938 10.015098-58.653865 10.015098-88.657202 0-28.223808-3.213181-57.139372-9.556657-85.952604-0.447185-2.043542-1.098008-4.006244-1.932002-5.866614-15.820314-57.302077-67.37755-96.841605-127.282918-96.841605-72.827679 0-132.081201 59.254545-132.081201 132.081201 0 3.334955 0.132006 6.66991 0.406253 10.015098-2.196015 57.211003-32.108279 109.947088-80.269162 141.363611-14.447037 9.42465-18.524912 28.773324-9.099239 43.220361 9.414417 14.437827 28.752858 18.535145 43.220361 9.099239 65.811892-42.925648 106.429984-115.325585 108.656699-193.684234 0.030699-1.332345-0.010233-2.663666-0.14224-3.996011-0.203638-2.012843-0.304945-4.016477-0.304945-6.019087 0-38.381146 31.233352-69.614497 69.614497-69.614497 32.57593 0 60.474326 22.204721 67.824735 53.997821 0.356111 1.534959 0.823761 3.019777 1.402953 4.453429 4.696975 22.814612 7.076162 45.579081 7.076162 67.743894 0 37.485753-6.222725 74.352405-18.494213 109.592001-3.324722 9.546424-1.819438 20.111037 4.02671 28.345582 5.856381 8.245801 15.332197 13.146415 25.448602 13.156648l193.226816 0.101307c1.423419 0.264013 2.857071 0.426719 4.300956 0.477884 24.116257 0.9967 45.935192 13.614066 58.603723 34.090423 7.838525 12.31242 11.438517 26.800389 10.431583 41.939181-0.080841 0.945535-0.121773 1.911536-0.11154 2.877537 0 0.854461 0.040932 1.697665 0.11154 2.53166 0.010233 0.335644-0.030699 0.661056-0.11154 0.976234-0.101307 0.376577-0.193405 0.772596-0.284479 1.159406l-74.972529 330.391802c-0.914836 1.281179-1.738597 2.6432-2.449795 4.046153-5.937223 11.762905-14.660908 21.48329-25.346271 28.172643-10.746762 6.812149-23.059182 10.614755-35.757388 11.06194-0.854461-0.061398-513.766226-0.224104-513.766226-0.224104-0.467651-0.020466-0.935302-0.030699-1.402953-0.030699 0 0-111.01542 0.172939-112.718201 0.457418-1.932002 0-3.446495-1.50426-3.446495-3.415796l0.299829-416.334173c0-1.901303 1.545192-3.446495 3.01466-3.456728l1.245364 0.121773c1.174756 0.132006 2.653433 0.284479 3.52836 0.193405l83.82822-0.222057 0 339.367221c0 17.253966 13.979386 31.233352 31.233352 31.233352s31.233352-13.979386 31.233352-31.233352L281.009092 435.350273c0-1.778506 0-8.631588 0-10.411117 0-17.253966-13.979386-30.928407-31.233352-30.928407-1.50426 0-117.547183 0.304945-119.402437 0.304945-36.34272 0-65.913199 29.566386-65.913199 65.893756l-0.299829 416.334173c0 36.337603 29.571503 65.902966 65.913199 65.902966 2.541893 0 111.406323-0.457418 111.406323-0.457418 0.457418 0.020466 0.925069 0.030699 1.382487 0.030699 0 0 511.458671 0.274246 512.505513 0.274246 25.469068 0 50.296523-7.197936 71.647807-20.73116 19.612687-12.281721 35.777855-29.881564 46.839795-50.967812 3.660366-5.622044 6.435573-11.875468 8.256034-18.615986 0.11154-0.416486 0.213871-0.823761 0.304945-1.240247l74.881454-330.340637c1.596358-6.212492 2.257413-12.586666 2.00261-18.992563C960.892707 473.366098 953.948551 446.331371 939.358251 423.424662z" fill="currentColor"/>
              <path d="M450.027553 518.650467c-17.253966 0-31.233352 13.979386-31.233352 31.233352l0 30.470989c0 17.253966 13.979386 31.233352 31.233352 31.233352 17.253966 0 31.233352-13.979386 31.233352-31.233352l0-30.470989C481.260905 532.629853 467.281519 518.650467 450.027553 518.650467z" fill="currentColor"/>
              <path d="M693.805696 518.650467c-17.253966 0-31.233352 13.979386-31.233352 31.233352l0 30.470989c0 17.253966 13.979386 31.233352 31.233352 31.233352 17.253966 0 31.233352-13.979386 31.233352-31.233352l0-30.470989C725.039048 532.629853 711.058638 518.650467 693.805696 518.650467z" fill="currentColor"/>
              <path d="M648.940882 660.09492c-14.304797-9.393951-33.592073-5.398964-43.159986 8.763594-0.132006 0.193405-13.614066 19.754926-34.171264 19.754926-19.98824 0-32.423457-18.09717-33.266661-19.368116-9.17087-14.427594-28.254507-18.809391-42.834574-9.770528-14.650675 9.109472-19.155269 28.366048-10.055007 43.016723 11.214413 18.047028 41.96988 48.588625 86.156242 48.588625 43.962258 0 75.104535-30.318516 86.572728-48.222281C667.404396 688.461991 663.216004 669.500127 648.940882 660.09492z" fill="currentColor"/>
            </svg></SpaceIcon>
            点赞
          </div>
        </div>

        <!-- 过滤器 -->
        <div class="filter-bar">
          <button 
            v-for="filter in activeFilters"
            :key="filter.value"
            :class="['filter-btn', { active: currentOrder === filter.value }]"
            @click="changeOrder(filter.value)"
          >
            {{ filter.label }}
          </button>
        </div>

        <!-- 内容列表 -->
        <ContentState v-if="loading" kind="loading" title="正在加载内容" />
        <ContentState v-else-if="tabNeedsLogin" kind="empty" title="登录后查看收藏和点赞" description="收藏和点赞列表只对登录用户开放。">
          <button type="button" class="content-state-retry" @click="openAuthDialog()">登录</button>
        </ContentState>
        <ContentState v-else-if="articleError" kind="error" title="内容暂时无法加载" :description="articleError" @retry="fetchArticles()" />
        <template v-else-if="currentTab === 'video'">
          <ContentState v-if="videos.length === 0" kind="empty" title="暂无公开视频" />
          <div v-else class="video-space-grid">
            <VideoFeedCard
              v-for="video in videos"
              :key="video.id"
              :video="video"
              :author-name="userInfo.nickName"
              :to="{ name: 'VideoDetail', params: { id: video.id } }"
            />
          </div>
        </template>
        <ContentState v-else-if="articles.length === 0" kind="empty" title="暂无内容" />
        <div v-else class="article-grid">
          <div 
            v-for="article in articles"
            :key="article.articleId"
            class="article-card"
            tabindex="0"
            role="link"
            :aria-label="stripHtmlTags(article.title)"
            @keydown.enter="viewArticle(article.articleId)"
            @click="viewArticle(article.articleId)"
          >
            <div class="cover-wrapper">
              <img 
                v-if="articleCoverUrl(article.coverImage)"
                v-lazyload="{
                  src: getThumbUrl(articleCoverUrl(article.coverImage)) || articleCoverUrl(article.coverImage),
                  fallback: articleCoverUrl(article.coverImage)
                }"
                :alt="article.title" 
                class="article-cover"
                @error="handleCoverError($event, article.coverImage)"
              >
              <CoverPlaceholder v-else class="no-cover-placeholder" :title="stripHtmlTags(article.title)" />
              <div class="cover-mask">
                <div class="cover-metrics">
                  <span class="cover-metric">
                    <svg viewBox="0 0 18 18" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">
                      <path d="M2 9s2.7-4.5 7-4.5S16 9 16 9s-2.7 4.5-7 4.5S2 9 2 9Z" />
                      <circle cx="9" cy="9" r="2" />
                    </svg>
                    {{ article.viewCount || 0 }}
                  </span>
                  <span class="cover-metric">
                    <svg viewBox="0 0 18 18" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">
                      <path d="M6.5 8.5V15H4a1 1 0 0 1-1-1V9.5a1 1 0 0 1 1-1h2.5Zm0 0 2.4-5a1.5 1.5 0 0 1 2.8.8l-.6 3.2h3.1a1.5 1.5 0 0 1 1.4 1.9l-1.2 4.5a1.5 1.5 0 0 1-1.4 1.1H6.5" />
                    </svg>
                    {{ article.likeCount || 0 }}
                  </span>
                </div>
                <span v-if="article.requiredLevel > 0" class="reading-level-badge">L{{ article.requiredLevel }}</span>
              </div>
            </div>
            <div class="article-info">
              <div class="article-title">{{ article.title }}</div>
              <div class="article-meta">
                <span class="article-meta-stats">
                  <span>{{ article.collectCount || 0 }} 收藏</span>
                </span>
                <span class="space-card-index" aria-hidden="true"><SpaceIcon :pack="iconPack" name="link">↗</SpaceIcon></span>
              </div>
            </div>
          </div>
        </div>

        <!-- 分页 -->
        <div v-if="!loading && !articleError && currentTab === 'video' && (currentPage > 1 || videoMore)" class="pagination">
          <button
            class="page-btn"
            :disabled="currentPage === 1"
            @click="changePage(currentPage - 1)"
          >
            上一页
          </button>
          <span class="page-info">第 {{ currentPage }} 页</span>
          <button
            class="page-btn"
            :disabled="!videoMore"
            @click="changePage(currentPage + 1)"
          >
            下一页
          </button>
        </div>
        <div v-else-if="!loading && !articleError && currentTab !== 'video' && articles.length > 0" class="pagination">
          <button 
            class="page-btn" 
            :disabled="currentPage === 1"
            @click="changePage(currentPage - 1)"
          >
            上一页
          </button>
          <span class="page-info">{{ currentPage }} / {{ totalPages || 1 }}</span>
          <button 
            class="page-btn" 
            :disabled="currentPage >= totalPages"
            @click="changePage(currentPage + 1)"
          >
            下一页
          </button>
        </div>
      </div>

      <!-- 右侧边栏 -->
      <div class="content-right">
        <ReadingProgress v-if="userInfo.readingProgress" :progress="userInfo.readingProgress" class="space-reading-progress" />
        <!-- 空间公告 -->
        <div class="sidebar-card">
          <div class="card-title notice-title"><SpaceIcon :pack="iconPack" name="notice" /> 空间公告</div>
          <div class="notice-content">
            {{ userInfo.noticeInfo || '暂无公告' }}
          </div>
        </div>
        
        <!-- 硬币信息 -->
        <div v-if="isOwner" class="sidebar-card">
          <div class="card-title">硬币余额</div>
          <div class="coin-info">
            <div class="coin-item">
              <div class="coin-value">{{ userInfo.currentCoinCount || 0 }}</div>
              <div class="coin-label">当前硬币</div>
            </div>
            <div class="coin-item">
              <div class="coin-value">{{ userInfo.totalCoinCount || 0 }}</div>
              <div class="coin-label">累计获得</div>
            </div>
          </div>
        </div>
        
        <!-- 个人信息 -->
        <div class="sidebar-card">
          <div class="card-title">个人信息</div>
          <div class="user-detail-card">
            <!-- 邮箱只返回给本人，访客看不到这一行 -->
            <div v-if="userInfo.email" class="detail-item detail-item--wide" title="邮箱（仅自己可见）">
              <span class="detail-icon">
                <svg viewBox="0 0 24 24"><path d="M20 4H4c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2zm0 4l-8 5-8-5V6l8 5 8-5v2z"/></svg>
              </span>
              <span>{{ userInfo.email }}</span>
            </div>
            <div class="detail-item" title="生日">
              <span class="detail-icon">
                <svg viewBox="0 0 24 24"><path d="M19 3h-1V1h-2v2H8V1H6v2H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm0 16H5V9h14v10zM7 11h5v5H7z"/></svg>
              </span>
              <span><small class="detail-label">生日</small>{{ userInfo.birthday || '未设置' }}</span>
            </div>
            <div class="detail-item">
              <span class="detail-icon">
                <svg viewBox="0 0 24 24"><path d="M16 11c1.66 0 2.99-1.34 2.99-3S17.66 5 16 5s-3 1.34-3 3 1.34 3 3 3zm-8 0c1.66 0 2.99-1.34 2.99-3S9.66 5 8 5 5 6.34 5 8s1.34 3 3 3zm0 2c-2.33 0-7 1.17-7 3.5V19h14v-2.5c0-2.33-4.67-3.5-7-3.5zm8 0c-.29 0-.62.02-.97.05 1.16.84 1.97 1.97 1.97 3.45V19h6v-2.5c0-2.33-4.67-3.5-7-3.5z"/></svg>
              </span>
              <span><small class="detail-label">性别</small>{{ getSexText(userInfo.sex) }}</span>
            </div>
            <div class="detail-item">
              <span class="detail-icon">
                <svg viewBox="0 0 24 24"><path d="M5 13.18v4L12 21l7-3.82v-4L12 17l-7-3.82zM12 3L1 9l11 6 9-4.91V17h2V9L12 3z"/></svg>
              </span>
              <span><small class="detail-label">学校</small>{{ userInfo.school || '未填写' }}</span>
            </div>
            <div class="detail-item">
              <span class="detail-icon">
                <svg viewBox="0 0 24 24"><path d="M9 11H7v2h2v-2zm4 0h-2v2h2v-2zm4 0h-2v2h2v-2zm2-7h-1V2h-2v2H8V2H6v2H5c-1.11 0-1.99.9-1.99 2L3 20c0 1.1.89 2 2 2h14c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2zm0 16H5V9h14v11z"/></svg>
              </span>
              <span><small class="detail-label">加入</small>{{ formatDate(userInfo.joinTime) }}</span>
            </div>
            <div class="detail-item" title="最近登录">
              <span class="detail-icon">
                <svg viewBox="0 0 24 24"><path d="M11.99 2C6.47 2 2 6.48 2 12s4.47 10 9.99 10C17.52 22 22 17.52 22 12S17.52 2 11.99 2zM12 20c-4.42 0-8-3.58-8-8s3.58-8 8-8 8 3.58 8 8-3.58 8-8 8zm.5-13H11v6l5.25 3.15.75-1.23-4.5-2.67z"/></svg>
              </span>
              <span><small class="detail-label">最近登录</small>{{ formatDate(userInfo.lastLoginTime) }}</span>
            </div>
          </div>
        </div>

        <!-- 直播间 -->
        <div class="sidebar-card">
          <div class="card-title">直播间</div>
          <div class="live-status">
            <div class="live-tip">{{ isOwner ? '期待你的分享时刻~' : '期待 TA 的分享时刻~' }}</div>
            <button class="live-btn">前往直播间 ➜</button>
          </div>
        </div>
      </div>
    </div>

  </div>
</template>

<script setup lang="ts">
import { useAuthDialog } from '@/composables/useAuthDialog'
import FollowButton from '@/components/FollowButton.vue'
import ContentState from '@/components/ContentState.vue'
import CoverPlaceholder from '@/components/CoverPlaceholder.vue'
import { notify, errorMessage } from '@/utils/feedback'
import { latestRequest } from '@/utils/latestRequest'
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import request from '../utils/request'
import ReadingProgress from '@/components/ReadingProgress.vue'
import SpaceBanner from '@/components/SpaceBanner.vue'
import SpaceAvatar from '@/components/SpaceAvatar.vue'
import SpaceIcon from '@/components/SpaceIcon.vue'
import VideoFeedCard from '@/components/VideoFeedCard.vue'
import type { ChannelVideo, VideoPage } from '@/utils/videoChannel'
import { avatarPendantSlot, pendantImage, spaceIconsSlot } from '@/utils/spaceSkins'
import { localCalendarDate } from '@/utils/displayDate'
import { articleCoverUrl, getThumbUrl } from '../utils/image'
import { eventBus, EVENT_AUTH_EXPIRED, EVENT_AUTH_CHANGED } from '../utils/eventBus'

const route = useRoute()
const router = useRouter()
const accountUserId = ref(localStorage.getItem('token') ? localStorage.getItem('userId') : null)

const userInfo = ref<any>({})
const pendantUrl = computed(() => pendantImage(userInfo.value.equippedArtworks?.[avatarPendantSlot]))
const iconPack = computed(() => userInfo.value.equippedArtworks?.[spaceIconsSlot])
const articles = ref<any[]>([])
const videos = ref<ChannelVideo[]>([])
const videoMore = ref(false)
const videoTotal = ref<number | null>(null)
const videoCountRequests = latestRequest()
const loading = ref(false)
const profileLoading = ref(false)
const profileError = ref('')
const articleError = ref('')
const articleRequests = latestRequest()
const profileRequests = latestRequest()
const chatBusy = ref(false)
const currentTab = ref('article')
const currentOrder = ref('latest')
const currentPage = ref(1)
const totalPages = ref(0)
const isFollowing = ref(false)
const initialized = ref(false)

const filters = [
  { label: '最新发布', value: 'latest' },
  { label: '最多观看', value: 'hottest' },
  { label: '最多点赞', value: 'like' },
  { label: '最多收藏', value: 'collect' }
]
const videoFilters = [
  { label: '最新发布', value: 'latest' },
  { label: '最多播放', value: 'popular' }
]
const activeFilters = computed(() => (currentTab.value === 'video' ? videoFilters : filters))

// 收藏、点赞列表需要登录：匿名访客看到登录提示，而不是请求失败；文章与公开视频允许访客查看
const tabNeedsLogin = computed(
  () => !accountUserId.value && currentTab.value !== 'article' && currentTab.value !== 'video',
)

// 判断是否是自己的空间
const isOwner = computed(() => {
  const currentUserId = accountUserId.value
  const viewingUserId = route.params.id || currentUserId
  return currentUserId && currentUserId === String(viewingUserId)
})

// 获取用户ID
const userId = computed(() => {
  const paramId = route.params.id
  // 过滤无效值
  if (typeof paramId === 'string' && paramId && paramId !== 'undefined' && paramId !== 'null') {
    return paramId
  }
  return accountUserId.value
})

// 获取用户信息
async function fetchUserInfo() {
  const ticket = profileRequests.begin()
  profileLoading.value = true
  profileError.value = ''
  try {
    if (!userId.value) throw new Error('请先登录或选择要查看的用户')
    const res = await request.get(`/user/space/${userId.value}`, { signal: ticket.signal })
    if (!ticket.isCurrent()) return
    if (res.code === 200 && res.data) {
      userInfo.value = res.data
    } else throw new Error('未找到这个用户')
  } catch (error) {
    if (ticket.isCurrent()) profileError.value = errorMessage(error, '请检查网络后重试')
  } finally {
    if (ticket.isCurrent()) profileLoading.value = false
  }
}

function followRelationshipChanged(value:any){if(String(value.userId)!==String(userId.value))return;const before=isFollowing.value;isFollowing.value=!!value.isFollowing;if(before!==isFollowing.value)userInfo.value.followerCount=Math.max(0,(userInfo.value.followerCount||0)+(isFollowing.value?1:-1))}
// 获取关注状态
async function fetchFollowStatus() {
  isFollowing.value = false
  if (isOwner.value || !localStorage.getItem('token') || !userId.value) return
  const viewedId = userId.value
  
  try {
    const res = await request.get(`/user/${userId.value}/follow-status`)
    if (viewedId === userId.value && res.code === 200 && res.data) {
      isFollowing.value = res.data.isFollowing
    }
  } catch (error) {
    console.error('获取关注状态失败:', error)
  }
}

async function fetchUserVideoCount() {
  const ticket = videoCountRequests.begin()
  videoTotal.value = null
  if (!userId.value) return
  try {
    const res = await request.get<VideoPage>('/media/videos', {
      params: { authorId: userId.value, page: 1, sort: 'latest' },
      signal: ticket.signal,
    })
    if (!ticket.isCurrent()) return
    if (res.code === 200 && res.data && typeof res.data.total === 'number') {
      videoTotal.value = res.data.total
    }
  } catch {
    // Video count badge is optional.
  }
}

// 获取文章或视频列表
async function fetchArticles(reset = false) {
  const ticket = articleRequests.begin()
  if (reset) {
    currentPage.value = 1
  }
  
  articleError.value = ''
  if (tabNeedsLogin.value) {
    articles.value = []
    videos.value = []
    videoMore.value = false
    totalPages.value = 0
    loading.value = false
    initialized.value = true
    return
  }
  loading.value = true
  
  try {
    if (!userId.value) throw new Error('请先登录或选择要查看的用户')
    if (currentTab.value === 'video') {
      const res = await request.get<VideoPage>('/media/videos', {
        params: {
          authorId: userId.value,
          page: currentPage.value,
          sort: currentOrder.value === 'popular' ? 'popular' : 'latest',
        },
        signal: ticket.signal,
      })
      if (!ticket.isCurrent()) return
      if (res.code === 200 && res.data) {
        videos.value = Array.isArray(res.data.items) ? res.data.items : []
        videoMore.value = Boolean(res.data.more)
        if (typeof res.data.total === 'number') {
          videoTotal.value = res.data.total
        }
      } else {
        throw new Error('视频列表暂时不可用，请重新加载')
      }
      return
    }

    let url = ''
    if (currentTab.value === 'article') {
      url = `/article/user/${userId.value}?page=${currentPage.value}&size=12&order=${currentOrder.value}`
    } else if (currentTab.value === 'collect') {
      url = `/action/user/${userId.value}/collect?page=${currentPage.value}&size=12&order=${currentOrder.value}`
    } else if (currentTab.value === 'like') {
      url = `/action/user/${userId.value}/like?page=${currentPage.value}&size=12&order=${currentOrder.value}`
    }
    
    const res = await request.get(url, { signal: ticket.signal })
    if (!ticket.isCurrent()) return
    
    if (res.code === 200 && res.data) {
      articles.value = res.data.records || []
      totalPages.value = res.data.pages || 0
    } else throw new Error('内容列表暂时不可用，请重新加载')
  } catch (error) {
    if (ticket.isCurrent()) articleError.value = errorMessage(error, '请检查网络后重试')
  } finally {
    if (ticket.isCurrent()) { loading.value = false; initialized.value = true }
  }
}

// 切换标签
function switchTab(tab: string) {
  currentTab.value = tab
  currentOrder.value = 'latest'
  fetchArticles(true)
}

// 切换排序
function changeOrder(order: string) {
  currentOrder.value = order
  fetchArticles(true)
}

// 切换页码
function changePage(page: number) {
  currentPage.value = page
  fetchArticles()
  window.scrollTo({ top: 400, behavior: 'smooth' })
}

// 查看文章
function viewArticle(articleId: string) {
  window.open(`/article/${articleId}`, '_blank')
}
function goToFollowers() {
  router.push(`/followers-following?userId=${userId.value}&tab=followers`)
}

// 跳转到关注页
function goToFollowing() {
  router.push(`/followers-following?userId=${userId.value}&tab=following`)
}

// 开始私聊
async function startChat() {
  if (chatBusy.value) return
  const token = localStorage.getItem('token')
  if (!token) {
    openAuthDialog()
    return
  }
  
  chatBusy.value = true
  try {
    // 创建或获取聊天会话，传递对方用户ID
    await request.post('/chat/conversation/create', {
      targetUserId: userId.value
    })
    
    // 跳转到聊天页面
    router.push('/chat')
  } catch (error: any) {
    console.error('创建聊天失败:', error)
    notify.error(error.message || '创建聊天失败')
  } finally {
    chatBusy.value = false
  }
}

// 获取图片URL


function handleCoverError(e: Event, originalCoverImage?: string) {
  const target = e.target as HTMLImageElement
  const currentSrc = target.src
  
  // 如果当前是缩略图加载失败，回退到原图
  if (currentSrc.includes('/thumbnails/') && originalCoverImage) {
    target.src = articleCoverUrl(originalCoverImage)
    return
  }
  
  // 原图也加载失败，隐藏图片显示渐变背景
  target.style.display = 'none'
}

// 获取性别文本
function getSexText(sex: number | undefined): string {
  if (sex === 1) return '男'
  if (sex === 0) return '女'
  return '未知'
}

// 去除HTML标签
function stripHtmlTags(str: string): string {
  if (!str) return ''
  return str.replace(/<[^>]*>/g, '')
}

// 格式化日期
function formatDate(dateStr: string | undefined): string {
  if (!dateStr) return '-'
  const date = new Date(dateStr)
  if (isNaN(date.getTime())) return dateStr
  return localCalendarDate(date)
}

// 监听路由参数变化
watch(() => route.params.id, (newId, oldId) => {
  // 只有id真正变化时才重新获取
  if (newId !== oldId && route.name === 'UserSpace') {
    fetchUserInfo()
    fetchFollowStatus()
    fetchUserVideoCount()
    fetchArticles(true)
  }
})

// 登录弹窗状态
const openAuthDialog = useAuthDialog()

// 登录过期处理
function handleAuthExpired() {
  accountChanged()
  openAuthDialog()
}

function accountChanged() {
  accountUserId.value = localStorage.getItem('token') ? localStorage.getItem('userId') : null
  userInfo.value = {}
  fetchUserInfo()
  fetchFollowStatus()
  fetchUserVideoCount()
  fetchArticles(true)
}

onMounted(() => {
  eventBus.on(EVENT_AUTH_CHANGED, accountChanged)
  eventBus.on(EVENT_AUTH_EXPIRED, handleAuthExpired)
  fetchUserInfo()
  fetchFollowStatus()
  fetchUserVideoCount()
  fetchArticles(true)
})

onUnmounted(() => {
  eventBus.off(EVENT_AUTH_CHANGED, accountChanged)
  articleRequests.cancel()
  profileRequests.cancel()
  videoCountRequests.cancel()
  eventBus.off(EVENT_AUTH_EXPIRED, handleAuthExpired)
})
</script>

<style scoped>
.user-space-page {
  --space-accent: var(--ej-accent, #1e80ff);
  --space-accent-hover: var(--ej-accent-hover, #1171ee);
  --space-accent-soft: var(--ej-accent-soft, #eaf3ff);
  font-family: var(--ej-font);
  min-height: 100vh;
  position: relative;
  overflow-x: hidden;
  padding-bottom: 64px;
}

.user-space-page::before {
  content: '';
  position: fixed;
  inset: 0;
  background: var(--ej-canvas);
  z-index: -2;
}

/* 用户头部名片（保持 SpaceBanner 与 SpaceAvatar 挂件溢出可见） */
.space-header {
  margin-top: calc(var(--ej-header-height, 72px) + 22px);
  padding: 0 24px;
  position: relative;
  overflow: visible;
}

.header-content {
  max-width: 1240px;
  margin: 0 auto;
  padding: 18px 28px 22px;
  display: flex;
  align-items: flex-start;
  gap: 20px;
  overflow: visible;
}

.user-avatar {
  width: 112px;
  height: 112px;
  border-radius: 50%;
  border: 3px solid var(--ej-surface);
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.1);
  object-fit: cover;
  flex-shrink: 0;
}

.user-info {
  flex: 1;
  min-width: 0;
  color: var(--ej-ink);
  padding-top: 2px;
}

.space-kicker {
  display: none;
}

.username {
  font-size: 22px;
  font-weight: 700;
  margin-bottom: 6px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  line-height: 1.3;
}

.user-badge {
  display: inline-flex;
  align-items: center;
  background: var(--ej-soft);
  color: var(--ej-body);
  border: 0;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 500;
}

.user-badge.admin {
  background: var(--ej-accent-soft);
  color: var(--ej-accent);
}

.user-intro {
  font-size: 13.5px;
  color: var(--ej-muted);
  margin-bottom: 12px;
  line-height: 1.5;
}

.user-stats {
  display: flex;
  align-items: center;
  gap: 24px;
  font-size: 13px;
}

.stat-item {
  display: inline-flex;
  align-items: baseline;
  gap: 5px;
  cursor: pointer;
  transition: color 150ms ease;
}

.stat-item:hover .stat-value,
.stat-item:hover .stat-label {
  color: var(--space-accent);
}

.stat-value {
  font-size: 16px;
  font-weight: 700;
  color: var(--ej-ink);
  font-variant-numeric: tabular-nums;
}

.stat-label {
  font-size: 12.5px;
  color: var(--ej-muted);
}

.header-actions {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
  align-self: flex-end;
}

.action-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  height: 32px;
  padding: 0 15px;
  border: 1px solid var(--ej-hairline);
  background: var(--ej-surface);
  color: var(--ej-body);
  border-radius: 6px;
  cursor: pointer;
  font: inherit;
  font-size: 13px;
  font-weight: 500;
  text-decoration: none;
  white-space: nowrap;
  transition: border-color 150ms ease, color 150ms ease, background 150ms ease;
}

.action-btn:hover:not(:disabled) {
  border-color: var(--space-accent);
  color: var(--space-accent);
  background: var(--space-accent-soft);
}

.action-btn.chat-btn svg {
  width: 15px;
  height: 15px;
}

/* 主内容区 */
.main-content {
  max-width: 1240px;
  margin: 20px auto 0;
  padding: 0 24px;
  display: flex;
  gap: 24px;
  align-items: flex-start;
}

.content-left {
  flex: 1;
  min-width: 0;
}

.content-right {
  width: 300px;
  flex-shrink: 0;
}

/* B 站式清爽下划线标签页 */
.tabs {
  display: flex;
  align-items: center;
  gap: 26px;
  border-bottom: 1px solid var(--ej-hairline);
  margin-bottom: 14px;
  overflow-x: auto;
  scrollbar-width: none;
}

.tabs::-webkit-scrollbar {
  display: none;
}

.tab-item {
  --space-icon-size: 24px;
  padding: 12px 2px;
  color: var(--ej-body);
  font-size: 15px;
  font-weight: 500;
  cursor: pointer;
  position: relative;
  border-bottom: 2.5px solid transparent;
  margin-bottom: -1px;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  white-space: nowrap;
  flex-shrink: 0;
  transition: color 150ms ease, border-color 150ms ease;
}

.tab-item svg {
  width: 17px;
  height: 17px;
  fill: currentColor;
}

.tab-item:hover {
  color: var(--space-accent);
}

.tab-item.active {
  color: var(--space-accent);
  border-bottom-color: var(--space-accent);
  font-weight: 600;
}

.tab-badge {
  color: var(--ej-muted);
  font-size: 12.5px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}

.tab-item.active .tab-badge {
  color: var(--space-accent);
}

/* 轻柔筛选胶囊 */
.filter-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 16px;
}

.filter-btn {
  padding: 5px 14px;
  border: 0;
  background: var(--ej-soft);
  color: var(--ej-body);
  border-radius: 6px;
  cursor: pointer;
  font: inherit;
  font-size: 12.5px;
  font-weight: 500;
  transition: background 150ms ease, color 150ms ease;
}

.filter-btn:hover {
  color: var(--space-accent);
}

.filter-btn.active {
  background: var(--space-accent-soft);
  color: var(--space-accent);
  font-weight: 600;
}

/* 清爽无框内容流网格（文章与视频统一 16:9） */
.article-grid,
.video-space-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 20px 16px;
}

.article-card {
  display: flex;
  flex-direction: column;
  background: transparent;
  border: 0;
  border-radius: 0;
  overflow: visible;
  cursor: pointer;
  min-width: 0;
  outline: none;
}

.article-card:focus-visible .cover-wrapper {
  outline: 2px solid var(--space-accent);
  outline-offset: 2px;
}

.article-card .cover-wrapper {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 9;
  border-radius: 6px;
  overflow: hidden;
  background: var(--ej-soft);
  border: 1px solid color-mix(in srgb, var(--ej-ink) 7%, transparent);
}

.article-cover {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  transition: opacity 280ms ease, transform 280ms ease;
}

.article-card:hover .article-cover {
  transform: scale(1.04);
}

.article-cover.lazy-loading {
  opacity: 0;
}

.article-cover.lazy-loaded {
  opacity: 1;
}

.article-cover.lazy-error {
  opacity: 0.5;
}

.no-cover-placeholder {
  width: 100%;
  height: 100%;
  --cover-glyph-size: 68px;
  padding: 0;
}

.cover-mask {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 38px;
  padding: 0 8px 6px;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 6px;
  background: linear-gradient(180deg, transparent 0%, rgba(0, 0, 0, 0.68) 100%);
  color: #fff;
  font-size: 12px;
  line-height: 1;
  font-variant-numeric: tabular-nums;
  pointer-events: none;
}

.cover-metrics {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}

.cover-metric {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}

.reading-level-badge {
  padding: 1px 5px;
  border-radius: 4px;
  background: rgba(0, 0, 0, 0.65);
  color: #fff;
  font-size: 10.5px;
  font-weight: 600;
}

.article-info {
  padding: 9px 1px 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.article-title {
  font-size: 14.5px;
  font-weight: 550;
  color: var(--ej-ink);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  line-height: 1.45;
  height: calc(14.5px * 1.45 * 2);
  transition: color 150ms ease;
}

.article-card:hover .article-title {
  color: var(--space-accent);
}

.article-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  color: var(--ej-muted);
  min-height: 20px;
}

.article-meta-stats {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}

/* 保留 SpaceIcon name="link" 装饰位尺寸（30px） */
.space-card-index {
  --space-icon-size: 30px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--ej-muted);
  font-size: 14px;
  line-height: 1;
  opacity: 0.65;
  transition: opacity 150ms ease, color 150ms ease, transform 180ms ease;
}

.space-card-index :deep(.space-icon) {
  display: block;
}

.space-card-index:has(.space-icon) {
  opacity: 1;
}

.article-card:hover .space-card-index {
  opacity: 1;
  color: var(--space-accent);
  transform: translate(1px, -1px);
}

/* 分页 */
.pagination {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 14px;
  margin-top: 28px;
}

.page-btn {
  padding: 7px 16px;
  background: var(--ej-surface);
  border: 1px solid var(--ej-hairline);
  border-radius: 6px;
  color: var(--ej-body);
  cursor: pointer;
  font: inherit;
  font-size: 13px;
  transition: border-color 150ms ease, color 150ms ease;
}

.page-btn:hover:not(:disabled) {
  border-color: var(--space-accent);
  color: var(--space-accent);
}

.page-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.page-info {
  color: var(--ej-muted);
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}

/* 右侧边栏 */
.sidebar-card {
  background: var(--ej-surface);
  border: 1px solid var(--ej-hairline);
  border-radius: 10px;
  padding: 16px 18px;
  margin-bottom: 14px;
}

.card-title {
  font-size: 14.5px;
  font-weight: 600;
  color: var(--ej-ink);
  margin-bottom: 12px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--ej-hairline);
}

.notice-title {
  --space-icon-size: 26px;
  display: flex;
  align-items: center;
  gap: 6px;
}

.coin-info {
  display: flex;
  justify-content: space-around;
  padding: 4px 0;
}

.coin-item {
  text-align: center;
}

.coin-value {
  font-size: 22px;
  font-weight: 700;
  color: var(--space-accent);
  margin-bottom: 2px;
  font-variant-numeric: tabular-nums;
}

.coin-label {
  font-size: 12px;
  color: var(--ej-muted);
}

.notice-content {
  font-size: 13px;
  color: var(--ej-body);
  line-height: 1.65;
  padding: 10px 12px;
  background: var(--ej-canvas);
  border-radius: 8px;
  min-height: 52px;
}

/* 个人信息卡片 */
.user-detail-card {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 12px 10px;
}

.detail-item {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  font-size: 12.5px;
  color: var(--ej-body);
}

.detail-item > span:last-child {
  min-width: 0;
  overflow-wrap: anywhere;
}

.detail-item--wide {
  grid-column: 1 / -1;
}

.detail-label {
  display: block;
  margin-bottom: 1px;
  color: var(--ej-muted);
  font-size: 10.5px;
}

.detail-icon {
  width: 16px;
  height: 16px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.detail-icon svg {
  width: 100%;
  height: 100%;
  fill: var(--ej-muted);
}

/* 直播间 */
.live-status {
  text-align: center;
  padding: 14px 12px;
  background: var(--ej-canvas);
  border-radius: 8px;
}

.live-tip {
  font-size: 13px;
  color: var(--ej-muted);
  margin-bottom: 10px;
}

.live-btn {
  background: transparent;
  color: var(--space-accent);
  border: 1px solid var(--space-accent);
  padding: 6px 18px;
  border-radius: 6px;
  cursor: pointer;
  font: inherit;
  font-size: 13px;
  font-weight: 500;
  transition: background 150ms ease, color 150ms ease;
}

.live-btn:hover {
  background: var(--space-accent);
  color: #fff;
}

/* 响应式 */
@media (max-width: 1080px) {
  .article-grid,
  .video-space-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 900px) {
  .content-right {
    display: none;
  }
}

@media (max-width: 768px) {
  .space-header {
    margin-top: calc(var(--ej-header-height, 60px) + 14px);
    padding: 0 14px;
  }

  .header-content {
    flex-direction: column;
    align-items: center;
    text-align: center;
    padding: 14px 16px 18px;
    gap: 12px;
  }

  .user-avatar {
    width: 80px;
    height: 80px;
  }

  .username {
    font-size: 19px;
    justify-content: center;
  }

  .user-stats {
    justify-content: center;
    gap: 18px;
    flex-wrap: wrap;
  }

  .header-actions {
    align-self: center;
    justify-content: center;
  }

  .main-content {
    padding: 0 14px;
    margin-top: 14px;
    flex-direction: column;
  }

  .content-left {
    width: 100%;
  }

  .tabs {
    gap: 20px;
  }

  .tab-item {
    font-size: 14px;
  }
}

@media (max-width: 520px) {
  .article-grid,
  .video-space-grid {
    grid-template-columns: 1fr;
    gap: 18px;
  }
}

@media (max-width: 480px) {
  .tab-item {
    --space-icon-size: 22px;
  }

  .user-avatar {
    width: 70px;
    height: 70px;
  }

  .action-btn {
    padding: 0 12px;
    font-size: 12px;
    height: 30px;
  }
}
</style>

<style>
#app .user-space-page .relationship-control .follow-btn {
  height: 32px;
  min-height: 32px;
  padding: 0 18px;
  border: 0;
  border-radius: 6px;
  background: var(--ej-accent);
  color: var(--ej-on-accent, #fff);
  font-size: 13px;
  font-weight: 500;
  box-shadow: none;
  transform: none;
  transition: background 150ms ease;
}

#app .user-space-page .relationship-control .follow-btn:hover:not(:disabled) {
  background: var(--ej-accent-hover);
  color: var(--ej-on-accent, #fff);
  border-color: transparent;
  box-shadow: none;
  transform: none;
}

#app .user-space-page .relationship-control .follow-btn.following {
  background: var(--ej-soft);
  color: var(--ej-muted);
  border: 0;
}
</style>
