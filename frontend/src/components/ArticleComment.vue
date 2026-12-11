<template>
  <div class="comment-wrapper">
    <button v-if="!panelOpen" type="button" class="comment-quick-open" :class="isMobile ? 'mobile-comment-btn' : 'desktop-comment-btn'" aria-label="打开文章评论" aria-keyshortcuts="Control+Alt+M" title="打开评论 · Ctrl + Alt + M" @click="openComments()">
      <svg viewBox="0 0 1024 1024" width="24" height="24">
        <path fill="currentColor" d="M535.552 796.444444H739.555556q70.712889 0 120.661333-50.005333Q910.222222 696.490667 910.222222 625.777778V341.333333q0-70.712889-50.005333-120.661333Q810.268444 170.666667 739.555556 170.666667H284.444444q-70.712889 0-120.661333 50.005333Q113.777778 270.620444 113.777778 341.333333v284.444445q0 70.712889 50.005333 120.661333Q213.731556 796.444444 284.444444 796.444444h13.084445q4.266667 8.533333 9.898667 16.497778 21.219556 30.151111 55.751111 44.487111 34.531556 14.279111 70.883555 7.964445 39.310222-6.826667 68.152889-35.612445L535.552 796.444444zM739.555556 682.666667H512a56.888889 56.888889 0 0 0-40.220444 16.668444l-50.005334 50.005333q-6.485333 6.485333-15.018666 2.958223Q398.222222 748.771556 398.222222 739.555556a56.888889 56.888889 0 0 0-56.888889-56.888889H284.444444q-23.552 0-40.220444-16.668445T227.555556 625.777778V341.333333q0-23.552 16.668444-40.220444T284.444444 284.444444h455.111112q23.552 0 40.220444 16.668445T796.444444 341.333333v284.444445q0 23.552-16.668444 40.220444T739.555556 682.666667zM341.333333 540.444444a56.888889 56.888889 0 1 0 0-113.777777 56.888889 56.888889 0 0 0 0 113.777777z m170.666667 0a56.888889 56.888889 0 1 0 0-113.777777 56.888889 56.888889 0 0 0 0 113.777777z m170.666667 0a56.888889 56.888889 0 1 0 0-113.777777 56.888889 56.888889 0 0 0 0 113.777777z"/>
      </svg>
      <span class="btn-count" v-if="totalCount > 0">{{ formatCount(totalCount) }}</span>
      <span v-if="!isMobile">评论</span>
    </button>

    <!-- 移动端弹出面板 -->
    <Teleport to="body">
      <div v-if="isMobile && panelOpen" class="mobile-comment-overlay" @click.self="closeComments()">
        <section ref="mobilePanel" class="mobile-comment-panel" role="dialog" aria-label="文章评论" aria-modal="true" :style="mobilePanelStyle" @keydown="panelKeydown">
          <!-- 面板头部 -->
          <div class="panel-header">
            <div class="panel-title">评论 <span>{{ totalCount }}</span></div>
            <button type="button" class="close-panel" aria-label="关闭文章评论" @click="closeComments()">×</button>
          </div>

          <!-- 排序切换 -->
          <div class="panel-sort">
            <button type="button" :class="['tab', { active: sortType === 'hot' }]" :aria-pressed="sortType === 'hot'" @click="changeSortType('hot')">最热</button>
            <span class="divider">|</span>
            <button type="button" :class="['tab', { active: sortType === 'new' }]" :aria-pressed="sortType === 'new'" @click="changeSortType('new')">最新</button>
          </div>

          <!-- 评论列表 -->
          <div class="panel-content">
            <div class="comment-list" :class="{ 'is-loading': loading && comments.length > 0 }">
              <p v-if="fetchError" class="comments-load-error" role="alert">{{ fetchError }} <button type="button" @click="fetchComments()">重新加载</button></p>
              <div v-if="loading && comments.length > 0" class="loading-overlay">
                <div class="spinner"></div>
              </div>
              <div v-if="loading && comments.length === 0" class="loading-state">
                <div class="spinner"></div>
              </div>
              <div v-else-if="!loading && comments.length === 0 && !fetchError" class="empty-state">
                <p>快来发表第一条评论吧~</p>
              </div>
              <template v-else>
                <div v-for="comment in comments" :key="comment.commentId" class="comment-item" :data-comment-id="comment.commentId">
                  <SpaceAvatar :src="comment.userAvatar" :name="comment.userNickName" :user-id="comment.userId" alt="" class="avatar clickable" @click="goToUserSpace(comment.userId)" />
                  <div class="comment-body">
                    <div class="user-info">
                      <span class="username clickable" @click="goToUserSpace(comment.userId)">{{ comment.userNickName }}</span>
                      <span v-if="comment.userId === articleAuthorId" class="up-tag">UP</span>
                    </div>
                    <CommentQuotePreview :quote="comment.quote" @locate="emit('locateQuote', $event)" />
                    <div class="content">{{ comment.content }}</div>
                    <CommentImage :src="comment.imgPath" :sources="comment.imgPaths" />
                    <div class="meta">
                      <span class="time">{{ formatTime(comment.createTime) }}</span>
                      <span :class="['like-btn', { active: comment.hasLiked }]" @click="toggleLike(comment)">
                        <SpaceIcon site name="like" :active="comment.hasLiked">
                          <svg viewBox="0 0 1024 1024" width="14" height="14">
                            <path fill="currentColor" d="M939.358251 423.424662c-23.01825-37.252439-62.924121-60.779272-107.019409-63.209624-2.755764-0.38681-5.510504-0.579191-8.347109-0.579191l-152.202471-0.121773c6.649444-28.975938 10.015098-58.653865 10.015098-88.657202 0-28.223808-3.213181-57.139372-9.556657-85.952604-0.447185-2.043542-1.098008-4.006244-1.932002-5.866614-15.820314-57.302077-67.37755-96.841605-127.282918-96.841605-72.827679 0-132.081201 59.254545-132.081201 132.081201 0 3.334955 0.132006 6.66991 0.406253 10.015098-2.196015 57.211003-32.108279 109.947088-80.269162 141.363611-14.447037 9.42465-18.524912 28.773324-9.099239 43.220361 9.414417 14.437827 28.752858 18.535145 43.220361 9.099239 65.811892-42.925648 106.429984-115.325585 108.656699-193.684234 0.030699-1.332345-0.010233-2.663666-0.14224-3.996011-0.203638-2.012843-0.304945-4.016477-0.304945-6.019087 0-38.381146 31.233352-69.614497 69.614497-69.614497 32.57593 0 60.474326 22.204721 67.824735 53.997821 0.356111 1.534959 0.823761 3.019777 1.402953 4.453429 4.696975 22.814612 7.076162 45.579081 7.076162 67.743894 0 37.485753-6.222725 74.352405-18.494213 109.592001-3.324722 9.546424-1.819438 20.111037 4.02671 28.345582 5.856381 8.245801 15.332197 13.146415 25.448602 13.156648l193.226816 0.101307c1.423419 0.264013 2.857071 0.426719 4.300956 0.477884 24.116257 0.9967 45.935192 13.614066 58.603723 34.090423 7.838525 12.31242 11.438517 26.800389 10.431583 41.939181-0.080841 0.945535-0.121773 1.911536-0.11154 2.877537 0 0.854461 0.040932 1.697665 0.11154 2.53166 0.010233 0.335644-0.030699 0.661056-0.11154 0.976234-0.101307 0.376577-0.193405 0.772596-0.284479 1.159406l-74.972529 330.391802c-0.914836 1.281179-1.738597 2.6432-2.449795 4.046153-5.937223 11.762905-14.660908 21.48329-25.346271 28.172643-10.746762 6.812149-23.059182 10.614755-35.757388 11.06194-0.854461-0.061398-513.766226-0.224104-513.766226-0.224104-0.467651-0.020466-0.935302-0.030699-1.402953-0.030699 0 0-111.01542 0.172939-112.718201 0.457418-1.932002 0-3.446495-1.50426-3.446495-3.415796l0.299829-416.334173c0-1.901303 1.545192-3.446495 3.01466-3.456728l1.245364 0.121773c1.174756 0.132006 2.653433 0.284479 3.52836 0.193405l83.82822-0.222057 0 339.367221c0 17.253966 13.979386 31.233352 31.233352 31.233352s31.233352-13.979386 31.233352-31.233352L281.009092 435.350273c0-1.778506 0-8.631588 0-10.411117 0-17.253966-13.979386-30.928407-31.233352-30.928407-1.50426 0-117.547183 0.304945-119.402437 0.304945-36.34272 0-65.913199 29.566386-65.913199 65.893756l-0.299829 416.334173c0 36.337603 29.571503 65.902966 65.913199 65.902966 2.541893 0 111.406323-0.457418 111.406323-0.457418 0.457418 0.020466 0.925069 0.030699 1.382487 0.030699 0 0 511.458671 0.274246 512.505513 0.274246 25.469068 0 50.296523-7.197936 71.647807-20.73116 19.612687-12.281721 35.777855-29.881564 46.839795-50.967812 3.660366-5.622044 6.435573-11.875468 8.256034-18.615986 0.11154-0.416486 0.213871-0.823761 0.304945-1.240247l74.881454-330.340637c1.596358-6.212492 2.257413-12.586666 2.00261-18.992563C960.892707 473.366098 953.948551 446.331371 939.358251 423.424662z"/>
                            <path fill="currentColor" d="M450.027553 518.650467c-17.253966 0-31.233352 13.979386-31.233352 31.233352l0 30.470989c0 17.253966 13.979386 31.233352 31.233352 31.233352 17.253966 0 31.233352-13.979386 31.233352-31.233352l0-30.470989C481.260905 532.629853 467.281519 518.650467 450.027553 518.650467z"/>
                            <path fill="currentColor" d="M693.805696 518.650467c-17.253966 0-31.233352 13.979386-31.233352 31.233352l0 30.470989c0 17.253966 13.979386 31.233352 31.233352 31.233352 17.253966 0 31.233352-13.979386 31.233352-31.233352l0-30.470989C725.039048 532.629853 711.058638 518.650467 693.805696 518.650467z"/>
                            <path fill="currentColor" d="M648.940882 660.09492c-14.304797-9.393951-33.592073-5.398964-43.159986 8.763594-0.132006 0.193405-13.614066 19.754926-34.171264 19.754926-19.98824 0-32.423457-18.09717-33.266661-19.368116-9.17087-14.427594-28.254507-18.809391-42.834574-9.770528-14.650675 9.109472-19.155269 28.366048-10.055007 43.016723 11.214413 18.047028 41.96988 48.588625 86.156242 48.588625 43.962258 0 75.104535-30.318516 86.572728-48.222281C667.404396 688.461991 663.216004 669.500127 648.940882 660.09492z"/>
                          </svg>
                        </SpaceIcon>
                        {{ comment.likeCount || '' }}
                      </span>
                      <span :class="['dislike-btn', { active: comment.hasDisliked }]" @click="toggleDislike(comment)">
                        <svg viewBox="0 0 1024 1024" width="14" height="14"><path fill="currentColor" d="M952.566373 676.184433V178.198533c0-48.019605-39.069678-87.079283-87.079283-87.079283H559.269611c-69.579427 0-111.70908-45.279627-131.908914-75.109382-9.74992-14.389882-28.189768-19.859837-44.229636-13.159891-21.329824 8.909927-29.20976 35.019712-16.259866 54.159554 29.239759 43.199644 89.86926 107.259117 192.398416 107.259117h166.758627v525.835671h-75.34938c-90.489255 0-184.838478 71.199414-209.668274 158.208697l-16.469864 57.719525c-6.589946 23.07981-25.639789 41.699657-49.479593 44.469634-21.039827 2.44998-40.869664-6.12995-53.319561-22.629814-10.779911-14.299882-14.329882-32.259734-9.829919-49.509592l40.969663-108.019111c6.899943-18.21985 4.429964-38.649682-6.639945-54.66955a59.224512 59.224512 0 0 0-48.729599-25.569789H148.352994c-20.099835 0-40.189669-6.789944-54.389553-21.009827-18.939844-18.979844-25.899787-45.499625-19.119842-70.709418l91.12925-338.737212c12.599896-46.799615 50.239586-81.829326 96.079209-92.199241 16.189867-3.65997 28.349767-16.939861 28.349766-33.539723v-5.079959c0-21.619822-19.949836-37.859688-41.119661-33.439724-73.359396 15.299874-133.878898 70.769417-153.928733 145.268804L5.814167 573.535278c-11.429906 42.49965-6.329948 88.849269 18.339849 125.298969 27.599773 40.769664 72.319405 64.37947 121.029004 64.37947h132.198911l-35.419708 93.739228c-11.399906 39.909671-3.58997 81.799327 21.399824 114.939054 23.849804 31.60974 59.649509 50.359585 98.939185 52.019572 57.559526 2.42998 117.669031-45.569625 133.478902-100.969169l13.819886-48.439601c18.24985-63.959473 80.949334-111.279084 141.088838-111.279084h75.34938v0.049999H865.49709c48.009605-0.01 87.069283-39.069678 87.069283-87.089283z m-73.129398 0c0 7.689937-6.259948 13.939885-13.949885 13.939886h-66.319454V164.248648h66.319454c7.689937 0 13.949885 6.259948 13.949885 13.949885v497.9859z"/></svg>
                      </span>
                      <span class="reply-btn" @click="openReplyInput(comment, comment)">回复</span>
                      <span class="share-btn" @click="shareComment(comment)">
                        <SpaceIcon site name="link"><svg viewBox="0 0 24 24" width="14" height="14"><path fill="currentColor" d="M18 16.08c-.76 0-1.44.3-1.96.77L8.91 12.7c.05-.23.09-.46.09-.7s-.04-.47-.09-.7l7.05-4.11c.54.5 1.25.81 2.04.81 1.66 0 3-1.34 3-3s-1.34-3-3-3-3 1.34-3 3c0 .24.04.47.09.7L8.04 9.81C7.5 9.31 6.79 9 6 9c-1.66 0-3 1.34-3 3s1.34 3 3 3c.79 0 1.5-.31 2.04-.81l7.12 4.16c-.05.21-.08.43-.08.65 0 1.61 1.31 2.92 2.92 2.92s2.92-1.31 2.92-2.92-1.31-2.92-2.92-2.92z"/></svg></SpaceIcon>
                        分享
                      </span>
                      <span v-if="isMyComment(comment)" class="delete-btn" @click="deleteComment(comment)">
                        <svg viewBox="0 0 24 24" width="14" height="14"><path fill="currentColor" d="M6 19c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z"/></svg>
                        删除
                      </span>
                    </div>
                    <!-- 楼中楼回复输入框 -->
                    <div v-if="activeReplyId === comment.commentId && !activeReplyTarget" class="inline-reply-box">
                      <SpaceAvatar :src="myAvatar" :name="myNickName" :user-id="myUserId" alt="" class="reply-input-avatar" />
                      <div class="reply-input-area">
                        <textarea v-model="replyContent" maxlength="500" :disabled="submitting" @paste="replyImageInput[0]?.paste($event)" :placeholder="`回复 @${comment.userNickName}：`" class="reply-textarea" rows="1" @input="autoResize($event)"></textarea>
                        <div class="reply-toolbar">
                          <CommentImageInput :key="activeReplyId || undefined" ref="replyImageInput" v-model="replyImgPaths" :disabled="submitting" @busy="replyImgUploading = $event" @login="checkLogin" />
                          <div class="reply-actions">
                            <button class="cancel-btn" @click="closeReplyInput">取消</button>
                            <button class="send-btn" :disabled="(!replyContent.trim() && !replyImgPaths.length) || submitting || replyImgUploading" @click="submitReply">发布</button>
                          </div>
                        </div>
                        
                      </div>
                    </div>
                    <!-- 回复列表 -->
                    <div v-if="comment.replyCount > 0" class="reply-section">
                      <div v-if="!comment.showReplies" class="view-replies" @click="loadReplies(comment)">共{{ comment.replyCount }}条回复，点击查看<svg viewBox="0 0 24 24" width="14" height="14"><path fill="currentColor" d="M7.41 8.59L12 13.17l4.59-4.58L18 10l-6 6-6-6 1.41-1.41z"/></svg></div>
                      <template v-else>
                        <div v-for="reply in comment.replies" :key="reply.commentId" class="reply-item" :data-comment-id="reply.commentId">
                          <SpaceAvatar :src="reply.userAvatar" :name="reply.userNickName" :user-id="reply.userId" alt="" class="reply-avatar clickable" @click="goToUserSpace(reply.userId)" />
                          <div class="reply-body">
                            <div class="reply-user-info">
                              <span class="username clickable" @click="goToUserSpace(reply.userId)">{{ reply.userNickName }}</span>
                              <span v-if="reply.userId === articleAuthorId" class="up-tag">UP</span>
                              <template v-if="reply.replyUserId"><span class="reply-arrow">回复</span><span class="username clickable" @click="goToUserSpace(reply.replyUserId)">@{{ reply.replyNickName }}</span></template>
                              <span class="colon">：</span>
                            </div>
                            <span class="reply-text">{{ reply.content }}</span>
                            <CommentImage :src="reply.imgPath" :sources="reply.imgPaths" />
                            <div class="reply-meta">
                              <span class="time">{{ formatTime(reply.createTime) }}</span>
                              <span :class="['like-btn', { active: reply.hasLiked }]" @click="toggleLike(reply)">
                                <SpaceIcon site name="like" :active="reply.hasLiked">
                                  <svg viewBox="0 0 1024 1024" width="14" height="14">
                                    <path fill="currentColor" d="M939.358251 423.424662c-23.01825-37.252439-62.924121-60.779272-107.019409-63.209624-2.755764-0.38681-5.510504-0.579191-8.347109-0.579191l-152.202471-0.121773c6.649444-28.975938 10.015098-58.653865 10.015098-88.657202 0-28.223808-3.213181-57.139372-9.556657-85.952604-0.447185-2.043542-1.098008-4.006244-1.932002-5.866614-15.820314-57.302077-67.37755-96.841605-127.282918-96.841605-72.827679 0-132.081201 59.254545-132.081201 132.081201 0 3.334955 0.132006 6.66991 0.406253 10.015098-2.196015 57.211003-32.108279 109.947088-80.269162 141.363611-14.447037 9.42465-18.524912 28.773324-9.099239 43.220361 9.414417 14.437827 28.752858 18.535145 43.220361 9.099239 65.811892-42.925648 106.429984-115.325585 108.656699-193.684234 0.030699-1.332345-0.010233-2.663666-0.14224-3.996011-0.203638-2.012843-0.304945-4.016477-0.304945-6.019087 0-38.381146 31.233352-69.614497 69.614497-69.614497 32.57593 0 60.474326 22.204721 67.824735 53.997821 0.356111 1.534959 0.823761 3.019777 1.402953 4.453429 4.696975 22.814612 7.076162 45.579081 7.076162 67.743894 0 37.485753-6.222725 74.352405-18.494213 109.592001-3.324722 9.546424-1.819438 20.111037 4.02671 28.345582 5.856381 8.245801 15.332197 13.146415 25.448602 13.156648l193.226816 0.101307c1.423419 0.264013 2.857071 0.426719 4.300956 0.477884 24.116257 0.9967 45.935192 13.614066 58.603723 34.090423 7.838525 12.31242 11.438517 26.800389 10.431583 41.939181-0.080841 0.945535-0.121773 1.911536-0.11154 2.877537 0 0.854461 0.040932 1.697665 0.11154 2.53166 0.010233 0.335644-0.030699 0.661056-0.11154 0.976234-0.101307 0.376577-0.193405 0.772596-0.284479 1.159406l-74.972529 330.391802c-0.914836 1.281179-1.738597 2.6432-2.449795 4.046153-5.937223 11.762905-14.660908 21.48329-25.346271 28.172643-10.746762 6.812149-23.059182 10.614755-35.757388 11.06194-0.854461-0.061398-513.766226-0.224104-513.766226-0.224104-0.467651-0.020466-0.935302-0.030699-1.402953-0.030699 0 0-111.01542 0.172939-112.718201 0.457418-1.932002 0-3.446495-1.50426-3.446495-3.415796l0.299829-416.334173c0-1.901303 1.545192-3.446495 3.01466-3.456728l1.245364 0.121773c1.174756 0.132006 2.653433 0.284479 3.52836 0.193405l83.82822-0.222057 0 339.367221c0 17.253966 13.979386 31.233352 31.233352 31.233352s31.233352-13.979386 31.233352-31.233352L281.009092 435.350273c0-1.778506 0-8.631588 0-10.411117 0-17.253966-13.979386-30.928407-31.233352-30.928407-1.50426 0-117.547183 0.304945-119.402437 0.304945-36.34272 0-65.913199 29.566386-65.913199 65.893756l-0.299829 416.334173c0 36.337603 29.571503 65.902966 65.913199 65.902966 2.541893 0 111.406323-0.457418 111.406323-0.457418 0.457418 0.020466 0.925069 0.030699 1.382487 0.030699 0 0 511.458671 0.274246 512.505513 0.274246 25.469068 0 50.296523-7.197936 71.647807-20.73116 19.612687-12.281721 35.777855-29.881564 46.839795-50.967812 3.660366-5.622044 6.435573-11.875468 8.256034-18.615986 0.11154-0.416486 0.213871-0.823761 0.304945-1.240247l74.881454-330.340637c1.596358-6.212492 2.257413-12.586666 2.00261-18.992563C960.892707 473.366098 953.948551 446.331371 939.358251 423.424662z"/>
                                    <path fill="currentColor" d="M450.027553 518.650467c-17.253966 0-31.233352 13.979386-31.233352 31.233352l0 30.470989c0 17.253966 13.979386 31.233352 31.233352 31.233352 17.253966 0 31.233352-13.979386 31.233352-31.233352l0-30.470989C481.260905 532.629853 467.281519 518.650467 450.027553 518.650467z"/>
                                    <path fill="currentColor" d="M693.805696 518.650467c-17.253966 0-31.233352 13.979386-31.233352 31.233352l0 30.470989c0 17.253966 13.979386 31.233352 31.233352 31.233352 17.253966 0 31.233352-13.979386 31.233352-31.233352l0-30.470989C725.039048 532.629853 711.058638 518.650467 693.805696 518.650467z"/>
                                    <path fill="currentColor" d="M648.940882 660.09492c-14.304797-9.393951-33.592073-5.398964-43.159986 8.763594-0.132006 0.193405-13.614066 19.754926-34.171264 19.754926-19.98824 0-32.423457-18.09717-33.266661-19.368116-9.17087-14.427594-28.254507-18.809391-42.834574-9.770528-14.650675 9.109472-19.155269 28.366048-10.055007 43.016723 11.214413 18.047028 41.96988 48.588625 86.156242 48.588625 43.962258 0 75.104535-30.318516 86.572728-48.222281C667.404396 688.461991 663.216004 669.500127 648.940882 660.09492z"/>
                                  </svg>
                                </SpaceIcon>{{ reply.likeCount || '' }}
                              </span>
                              <span :class="['dislike-btn', { active: reply.hasDisliked }]" @click="toggleDislike(reply)"><svg viewBox="0 0 1024 1024" width="14" height="14"><path fill="currentColor" d="M952.566373 676.184433V178.198533c0-48.019605-39.069678-87.079283-87.079283-87.079283H559.269611c-69.579427 0-111.70908-45.279627-131.908914-75.109382-9.74992-14.389882-28.189768-19.859837-44.229636-13.159891-21.329824 8.909927-29.20976 35.019712-16.259866 54.159554 29.239759 43.199644 89.86926 107.259117 192.398416 107.259117h166.758627v525.835671h-75.34938c-90.489255 0-184.838478 71.199414-209.668274 158.208697l-16.469864 57.719525c-6.589946 23.07981-25.639789 41.699657-49.479593 44.469634-21.039827 2.44998-40.869664-6.12995-53.319561-22.629814-10.779911-14.299882-14.329882-32.259734-9.829919-49.509592l40.969663-108.019111c6.899943-18.21985 4.429964-38.649682-6.639945-54.66955a59.224512 59.224512 0 0 0-48.729599-25.569789H148.352994c-20.099835 0-40.189669-6.789944-54.389553-21.009827-18.939844-18.979844-25.899787-45.499625-19.119842-70.709418l91.12925-338.737212c12.599896-46.799615 50.239586-81.829326 96.079209-92.199241 16.189867-3.65997 28.349767-16.939861 28.349766-33.539723v-5.079959c0-21.619822-19.949836-37.859688-41.119661-33.439724-73.359396 15.299874-133.878898 70.769417-153.928733 145.268804L5.814167 573.535278c-11.429906 42.49965-6.329948 88.849269 18.339849 125.298969 27.599773 40.769664 72.319405 64.37947 121.029004 64.37947h132.198911l-35.419708 93.739228c-11.399906 39.909671-3.58997 81.799327 21.399824 114.939054 23.849804 31.60974 59.649509 50.359585 98.939185 52.019572 57.559526 2.42998 117.669031-45.569625 133.478902-100.969169l13.819886-48.439601c18.24985-63.959473 80.949334-111.279084 141.088838-111.279084h75.34938v0.049999H865.49709c48.009605-0.01 87.069283-39.069678 87.069283-87.089283z m-73.129398 0c0 7.689937-6.259948 13.939885-13.949885 13.939886h-66.319454V164.248648h66.319454c7.689937 0 13.949885 6.259948 13.949885 13.949885v497.9859z"/></svg></span>
                              <span class="reply-btn" @click="openReplyInput(reply, comment)">回复</span>
                              <span class="share-btn" @click="shareComment(reply)">
                                <SpaceIcon site name="link"><svg viewBox="0 0 24 24" width="14" height="14"><path fill="currentColor" d="M18 16.08c-.76 0-1.44.3-1.96.77L8.91 12.7c.05-.23.09-.46.09-.7s-.04-.47-.09-.7l7.05-4.11c.54.5 1.25.81 2.04.81 1.66 0 3-1.34 3-3s-1.34-3-3-3-3 1.34-3 3c0 .24.04.47.09.7L8.04 9.81C7.5 9.31 6.79 9 6 9c-1.66 0-3 1.34-3 3s1.34 3 3 3c.79 0 1.5-.31 2.04-.81l7.12 4.16c-.05.21-.08.43-.08.65 0 1.61 1.31 2.92 2.92 2.92s2.92-1.31 2.92-2.92-1.31-2.92-2.92-2.92z"/></svg></SpaceIcon>
                                分享
                              </span>
                              <span v-if="isMyComment(reply)" class="delete-btn" @click="deleteComment(reply, true, comment)">
                                <svg viewBox="0 0 24 24" width="14" height="14"><path fill="currentColor" d="M6 19c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z"/></svg>
                                删除
                              </span>
                            </div>
                            <div v-if="activeReplyId === reply.commentId" class="inline-reply-box">
                              <SpaceAvatar :src="myAvatar" :name="myNickName" :user-id="myUserId" alt="" class="reply-input-avatar" />
                              <div class="reply-input-area">
                                <textarea v-model="replyContent" maxlength="500" :disabled="submitting" @paste="replyImageInput[0]?.paste($event)" :placeholder="`回复 @${reply.userNickName}：`" class="reply-textarea" rows="1" @input="autoResize($event)"></textarea>
                                <div class="reply-toolbar">
                                  <CommentImageInput :key="activeReplyId || undefined" ref="replyImageInput" v-model="replyImgPaths" :disabled="submitting" @busy="replyImgUploading = $event" @login="checkLogin" />
                                  <div class="reply-actions">
                                    <button class="cancel-btn" @click="closeReplyInput">取消</button>
                                    <button class="send-btn" :disabled="(!replyContent.trim() && !replyImgPaths.length) || submitting || replyImgUploading" @click="submitReply">发布</button>
                                  </div>
                                </div>
                                
                              </div>
                            </div>
                          </div>
                        </div>
                        <div v-if="comment.hasMoreReplies" class="load-more" @click="loadMoreReplies(comment)">加载更多回复...</div>
                        <div class="fold-replies" @click="comment.showReplies = false">收起<svg viewBox="0 0 24 24" width="14" height="14"><path fill="currentColor" d="M7.41 15.41L12 10.83l4.59 4.58L18 14l-6-6-6 6 1.41 1.41z"/></svg></div>
                      </template>
                    </div>
                  </div>
                </div>
                <div v-if="hasMore" class="load-more-comments" @click="loadMoreComments">{{ loadingMore ? '加载中...' : '查看更多评论' }}</div>
              </template>
            </div>
          </div>

          <!-- 底部输入框 -->
          <div class="panel-input">
            <SpaceAvatar :src="myAvatar" :name="myNickName" :user-id="myUserId" alt="" class="input-avatar" />
            <div class="input-area">
              <textarea v-model="topCommentContent" maxlength="500" :disabled="submitting" @paste="topImageInput?.paste($event)" placeholder="发一条友善的评论" class="comment-textarea" rows="1" @input="autoResize($event)"></textarea>
              <CommentImageInput ref="topImageInput" v-model="topImgPaths" :disabled="submitting" @busy="topImgUploading = $event" @login="checkLogin" />
            </div>
            <button class="submit-btn" :disabled="(!topCommentContent.trim() && !topImgPaths.length) || submitting || topImgUploading" @click="submitTopComment">发布</button>
          </div>
          
        </section>
      </div>
    </Teleport>

    <div v-if="panelOpen && !isMobile" aria-hidden="true" :style="{ height: `${inlineHeight}px` }"></div>
    <!-- Moving the existing surface keeps the same composer and upload state. -->
    <Teleport to="#app" :disabled="!panelOpen">
    <section v-if="!isMobile" ref="desktopPanel" class="comment-section" :class="{ 'comments-sidebar': panelOpen }" :style="panelOpen ? desktopPanelStyle : undefined" :role="panelOpen ? 'dialog' : undefined" :aria-label="panelOpen ? '文章评论' : undefined" @keydown="panelKeydown">
    <header v-if="panelOpen" class="comments-sidebar-header"><div><h2>文章评论 <span>{{ totalCount }}</span></h2><p>边读边聊 · Ctrl + Alt + M 快速评论</p></div><button type="button" aria-label="关闭文章评论" @click="closeComments()">×</button></header>
    <!-- 顶部评论输入框 -->
    <div class="comment-input-box top-input">
      <SpaceAvatar :src="myAvatar" :name="myNickName" :user-id="myUserId" alt="" class="input-avatar" />
      <div class="input-area">
        <textarea
          v-model="topCommentContent" maxlength="500" :disabled="submitting" @paste="topImageInput?.paste($event)"
          placeholder="发一条友善的评论"
          class="comment-textarea"
          rows="1"
          @focus="topInputFocused = true"
          @input="autoResize($event)"
        ></textarea>
        <div class="input-toolbar" v-show="topInputFocused || topCommentContent">
          <div class="toolbar-left">
            <CommentImageInput ref="topImageInput" v-model="topImgPaths" :disabled="submitting" @busy="topImgUploading = $event" @login="checkLogin" />
          </div>
          <div class="toolbar-right">
            <span class="char-count">{{ topCommentContent.length }}/500</span>
            <button 
              class="submit-btn" 
              :disabled="(!topCommentContent.trim() && !topImgPaths.length) || submitting || topImgUploading"
              @click="submitTopComment"
            >发布</button>
          </div>
        </div>
      </div>
    </div>

    <!-- 评论头部 -->
    <div class="comment-header">
      <div class="comment-count">评论 <span>{{ totalCount }}</span></div>
      <div class="sort-tabs">
        <button type="button" :class="['tab', { active: sortType === 'hot' }]" :aria-pressed="sortType === 'hot'" @click="changeSortType('hot')">最热</button>
        <span class="divider">|</span>
        <button type="button" :class="['tab', { active: sortType === 'new' }]" :aria-pressed="sortType === 'new'" @click="changeSortType('new')">最新</button>
      </div>
    </div>

    <!-- 评论列表 -->
    <div class="comment-list" :class="{ 'is-loading': loading && comments.length > 0 }">
              <p v-if="fetchError" class="comments-load-error" role="alert">{{ fetchError }} <button type="button" @click="fetchComments()">重新加载</button></p>
      <!-- 加载覆盖层（切换排序时显示） -->
      <div v-if="loading && comments.length > 0" class="loading-overlay">
        <div class="spinner"></div>
      </div>

      <!-- 初始加载 -->
      <div v-if="loading && comments.length === 0" class="loading-state">
        <div class="spinner"></div>
      </div>

      <div v-else-if="!loading && comments.length === 0 && !fetchError" class="empty-state">
        <p>快来发表第一条评论吧~</p>
      </div>

      <template v-else>
        <div v-for="comment in comments" :key="comment.commentId" class="comment-item" :data-comment-id="comment.commentId">
          <SpaceAvatar
            :src="comment.userAvatar" :name="comment.userNickName" :user-id="comment.userId" alt=""
            class="avatar clickable"
            @click="goToUserSpace(comment.userId)" />
          <div class="comment-body">
            <div class="user-info">
              <span class="username clickable" @click="goToUserSpace(comment.userId)">{{ comment.userNickName }}</span>
              <span v-if="comment.userId === articleAuthorId" class="up-tag">UP</span>
            </div>
              <CommentQuotePreview :quote="comment.quote" @locate="emit('locateQuote', $event)" />
              <div class="content">{{ comment.content }}</div>
            <!-- 评论图片 -->
            <CommentImage :src="comment.imgPath" :sources="comment.imgPaths" />
            <div class="meta">
              <span class="time">{{ formatTime(comment.createTime) }}</span>
              <span :class="['like-btn', { active: comment.hasLiked }]" @click="toggleLike(comment)">
                <SpaceIcon site name="like" :active="comment.hasLiked">
                  <svg viewBox="0 0 1024 1024" width="16" height="16">
                    <path fill="currentColor" d="M939.358251 423.424662c-23.01825-37.252439-62.924121-60.779272-107.019409-63.209624-2.755764-0.38681-5.510504-0.579191-8.347109-0.579191l-152.202471-0.121773c6.649444-28.975938 10.015098-58.653865 10.015098-88.657202 0-28.223808-3.213181-57.139372-9.556657-85.952604-0.447185-2.043542-1.098008-4.006244-1.932002-5.866614-15.820314-57.302077-67.37755-96.841605-127.282918-96.841605-72.827679 0-132.081201 59.254545-132.081201 132.081201 0 3.334955 0.132006 6.66991 0.406253 10.015098-2.196015 57.211003-32.108279 109.947088-80.269162 141.363611-14.447037 9.42465-18.524912 28.773324-9.099239 43.220361 9.414417 14.437827 28.752858 18.535145 43.220361 9.099239 65.811892-42.925648 106.429984-115.325585 108.656699-193.684234 0.030699-1.332345-0.010233-2.663666-0.14224-3.996011-0.203638-2.012843-0.304945-4.016477-0.304945-6.019087 0-38.381146 31.233352-69.614497 69.614497-69.614497 32.57593 0 60.474326 22.204721 67.824735 53.997821 0.356111 1.534959 0.823761 3.019777 1.402953 4.453429 4.696975 22.814612 7.076162 45.579081 7.076162 67.743894 0 37.485753-6.222725 74.352405-18.494213 109.592001-3.324722 9.546424-1.819438 20.111037 4.02671 28.345582 5.856381 8.245801 15.332197 13.146415 25.448602 13.156648l193.226816 0.101307c1.423419 0.264013 2.857071 0.426719 4.300956 0.477884 24.116257 0.9967 45.935192 13.614066 58.603723 34.090423 7.838525 12.31242 11.438517 26.800389 10.431583 41.939181-0.080841 0.945535-0.121773 1.911536-0.11154 2.877537 0 0.854461 0.040932 1.697665 0.11154 2.53166 0.010233 0.335644-0.030699 0.661056-0.11154 0.976234-0.101307 0.376577-0.193405 0.772596-0.284479 1.159406l-74.972529 330.391802c-0.914836 1.281179-1.738597 2.6432-2.449795 4.046153-5.937223 11.762905-14.660908 21.48329-25.346271 28.172643-10.746762 6.812149-23.059182 10.614755-35.757388 11.06194-0.854461-0.061398-513.766226-0.224104-513.766226-0.224104-0.467651-0.020466-0.935302-0.030699-1.402953-0.030699 0 0-111.01542 0.172939-112.718201 0.457418-1.932002 0-3.446495-1.50426-3.446495-3.415796l0.299829-416.334173c0-1.901303 1.545192-3.446495 3.01466-3.456728l1.245364 0.121773c1.174756 0.132006 2.653433 0.284479 3.52836 0.193405l83.82822-0.222057 0 339.367221c0 17.253966 13.979386 31.233352 31.233352 31.233352s31.233352-13.979386 31.233352-31.233352L281.009092 435.350273c0-1.778506 0-8.631588 0-10.411117 0-17.253966-13.979386-30.928407-31.233352-30.928407-1.50426 0-117.547183 0.304945-119.402437 0.304945-36.34272 0-65.913199 29.566386-65.913199 65.893756l-0.299829 416.334173c0 36.337603 29.571503 65.902966 65.913199 65.902966 2.541893 0 111.406323-0.457418 111.406323-0.457418 0.457418 0.020466 0.925069 0.030699 1.382487 0.030699 0 0 511.458671 0.274246 512.505513 0.274246 25.469068 0 50.296523-7.197936 71.647807-20.73116 19.612687-12.281721 35.777855-29.881564 46.839795-50.967812 3.660366-5.622044 6.435573-11.875468 8.256034-18.615986 0.11154-0.416486 0.213871-0.823761 0.304945-1.240247l74.881454-330.340637c1.596358-6.212492 2.257413-12.586666 2.00261-18.992563C960.892707 473.366098 953.948551 446.331371 939.358251 423.424662z"/>
                    <path fill="currentColor" d="M450.027553 518.650467c-17.253966 0-31.233352 13.979386-31.233352 31.233352l0 30.470989c0 17.253966 13.979386 31.233352 31.233352 31.233352 17.253966 0 31.233352-13.979386 31.233352-31.233352l0-30.470989C481.260905 532.629853 467.281519 518.650467 450.027553 518.650467z"/>
                    <path fill="currentColor" d="M693.805696 518.650467c-17.253966 0-31.233352 13.979386-31.233352 31.233352l0 30.470989c0 17.253966 13.979386 31.233352 31.233352 31.233352 17.253966 0 31.233352-13.979386 31.233352-31.233352l0-30.470989C725.039048 532.629853 711.058638 518.650467 693.805696 518.650467z"/>
                    <path fill="currentColor" d="M648.940882 660.09492c-14.304797-9.393951-33.592073-5.398964-43.159986 8.763594-0.132006 0.193405-13.614066 19.754926-34.171264 19.754926-19.98824 0-32.423457-18.09717-33.266661-19.368116-9.17087-14.427594-28.254507-18.809391-42.834574-9.770528-14.650675 9.109472-19.155269 28.366048-10.055007 43.016723 11.214413 18.047028 41.96988 48.588625 86.156242 48.588625 43.962258 0 75.104535-30.318516 86.572728-48.222281C667.404396 688.461991 663.216004 669.500127 648.940882 660.09492z"/>
                  </svg>
                </SpaceIcon>
                {{ comment.likeCount || '' }}
              </span>
              <span :class="['dislike-btn', { active: comment.hasDisliked }]" @click="toggleDislike(comment)">
                <svg viewBox="0 0 1024 1024" width="16" height="16">
                  <path fill="currentColor" d="M952.566373 676.184433V178.198533c0-48.019605-39.069678-87.079283-87.079283-87.079283H559.269611c-69.579427 0-111.70908-45.279627-131.908914-75.109382-9.74992-14.389882-28.189768-19.859837-44.229636-13.159891-21.329824 8.909927-29.20976 35.019712-16.259866 54.159554 29.239759 43.199644 89.86926 107.259117 192.398416 107.259117h166.758627v525.835671h-75.34938c-90.489255 0-184.838478 71.199414-209.668274 158.208697l-16.469864 57.719525c-6.589946 23.07981-25.639789 41.699657-49.479593 44.469634-21.039827 2.44998-40.869664-6.12995-53.319561-22.629814-10.779911-14.299882-14.329882-32.259734-9.829919-49.509592l40.969663-108.019111c6.899943-18.21985 4.429964-38.649682-6.639945-54.66955a59.224512 59.224512 0 0 0-48.729599-25.569789H148.352994c-20.099835 0-40.189669-6.789944-54.389553-21.009827-18.939844-18.979844-25.899787-45.499625-19.119842-70.709418l91.12925-338.737212c12.599896-46.799615 50.239586-81.829326 96.079209-92.199241 16.189867-3.65997 28.349767-16.939861 28.349766-33.539723v-5.079959c0-21.619822-19.949836-37.859688-41.119661-33.439724-73.359396 15.299874-133.878898 70.769417-153.928733 145.268804L5.814167 573.535278c-11.429906 42.49965-6.329948 88.849269 18.339849 125.298969 27.599773 40.769664 72.319405 64.37947 121.029004 64.37947h132.198911l-35.419708 93.739228c-11.399906 39.909671-3.58997 81.799327 21.399824 114.939054 23.849804 31.60974 59.649509 50.359585 98.939185 52.019572 57.559526 2.42998 117.669031-45.569625 133.478902-100.969169l13.819886-48.439601c18.24985-63.959473 80.949334-111.279084 141.088838-111.279084h75.34938v0.049999H865.49709c48.009605-0.01 87.069283-39.069678 87.069283-87.089283z m-73.129398 0c0 7.689937-6.259948 13.939885-13.949885 13.939886h-66.319454V164.248648h66.319454c7.689937 0 13.949885 6.259948 13.949885 13.949885v497.9859z"/>
                </svg>
              </span>
              <span class="reply-btn" @click="openReplyInput(comment, comment)">回复</span>
              <span class="share-btn" @click="shareComment(comment)">
                <SpaceIcon site name="link"><svg viewBox="0 0 24 24" width="16" height="16">
                  <path fill="currentColor" d="M18 16.08c-.76 0-1.44.3-1.96.77L8.91 12.7c.05-.23.09-.46.09-.7s-.04-.47-.09-.7l7.05-4.11c.54.5 1.25.81 2.04.81 1.66 0 3-1.34 3-3s-1.34-3-3-3-3 1.34-3 3c0 .24.04.47.09.7L8.04 9.81C7.5 9.31 6.79 9 6 9c-1.66 0-3 1.34-3 3s1.34 3 3 3c.79 0 1.5-.31 2.04-.81l7.12 4.16c-.05.21-.08.43-.08.65 0 1.61 1.31 2.92 2.92 2.92s2.92-1.31 2.92-2.92-1.31-2.92-2.92-2.92z"/>
                </svg></SpaceIcon>
                分享
              </span>
              <span v-if="isMyComment(comment)" class="delete-btn" @click="deleteComment(comment)">
                <svg viewBox="0 0 24 24" width="16" height="16">
                  <path fill="currentColor" d="M6 19c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z"/>
                </svg>
                删除
              </span>
            </div>

            <!-- 楼中楼回复输入框 -->
            <div v-if="activeReplyId === comment.commentId && !activeReplyTarget" class="inline-reply-box">
              <SpaceAvatar :src="myAvatar" :name="myNickName" :user-id="myUserId" alt="" class="reply-input-avatar" />
              <div class="reply-input-area">
                <textarea
                  v-model="replyContent" maxlength="500" :disabled="submitting" @paste="replyImageInput[0]?.paste($event)"
                  :placeholder="`回复 @${comment.userNickName}：`"
                  class="reply-textarea"
                  rows="1"
                  ref="replyTextarea"
                  @input="autoResize($event)"
                ></textarea>
                <div class="reply-toolbar">
                  <CommentImageInput :key="activeReplyId || undefined" ref="replyImageInput" v-model="replyImgPaths" :disabled="submitting" @busy="replyImgUploading = $event" @login="checkLogin" />
                  <div class="reply-actions">
                    <button class="cancel-btn" @click="closeReplyInput">取消</button>
                    <button class="send-btn" :disabled="(!replyContent.trim() && !replyImgPaths.length) || submitting || replyImgUploading" @click="submitReply">发布</button>
                  </div>
                </div>
                
                
              </div>
            </div>

            <!-- 回复列表 -->
            <div v-if="comment.replyCount > 0" class="reply-section">
              <div v-if="!comment.showReplies" class="view-replies" @click="loadReplies(comment)">
                共{{ comment.replyCount }}条回复，点击查看
                <svg viewBox="0 0 24 24" width="14" height="14">
                  <path fill="currentColor" d="M7.41 8.59L12 13.17l4.59-4.58L18 10l-6 6-6-6 1.41-1.41z"/>
                </svg>
              </div>

              <template v-else>
                <div v-for="reply in comment.replies" :key="reply.commentId" class="reply-item" :data-comment-id="reply.commentId">
                  <SpaceAvatar
                    :src="reply.userAvatar" :name="reply.userNickName" :user-id="reply.userId" alt=""
                    class="reply-avatar clickable"
                    @click="goToUserSpace(reply.userId)" />
                  <div class="reply-body">
                    <div class="reply-user-info">
                      <span class="username clickable" @click="goToUserSpace(reply.userId)">{{ reply.userNickName }}</span>
                      <span v-if="reply.userId === articleAuthorId" class="up-tag">UP</span>
                      <template v-if="reply.replyUserId">
                        <span class="reply-arrow">回复</span>
                        <span class="username clickable" @click="goToUserSpace(reply.replyUserId)">@{{ reply.replyNickName }}</span>
                      </template>
                      <span class="colon">：</span>
                    </div>
                    <span class="reply-text">{{ reply.content }}</span>
                    <CommentImage :src="reply.imgPath" :sources="reply.imgPaths" />
                    <div class="reply-meta">
                      <span class="time">{{ formatTime(reply.createTime) }}</span>
                      <span :class="['like-btn', { active: reply.hasLiked }]" @click="toggleLike(reply)">
                        <SpaceIcon site name="like" :active="reply.hasLiked">
                          <svg viewBox="0 0 1024 1024" width="14" height="14">
                            <path fill="currentColor" d="M939.358251 423.424662c-23.01825-37.252439-62.924121-60.779272-107.019409-63.209624-2.755764-0.38681-5.510504-0.579191-8.347109-0.579191l-152.202471-0.121773c6.649444-28.975938 10.015098-58.653865 10.015098-88.657202 0-28.223808-3.213181-57.139372-9.556657-85.952604-0.447185-2.043542-1.098008-4.006244-1.932002-5.866614-15.820314-57.302077-67.37755-96.841605-127.282918-96.841605-72.827679 0-132.081201 59.254545-132.081201 132.081201 0 3.334955 0.132006 6.66991 0.406253 10.015098-2.196015 57.211003-32.108279 109.947088-80.269162 141.363611-14.447037 9.42465-18.524912 28.773324-9.099239 43.220361 9.414417 14.437827 28.752858 18.535145 43.220361 9.099239 65.811892-42.925648 106.429984-115.325585 108.656699-193.684234 0.030699-1.332345-0.010233-2.663666-0.14224-3.996011-0.203638-2.012843-0.304945-4.016477-0.304945-6.019087 0-38.381146 31.233352-69.614497 69.614497-69.614497 32.57593 0 60.474326 22.204721 67.824735 53.997821 0.356111 1.534959 0.823761 3.019777 1.402953 4.453429 4.696975 22.814612 7.076162 45.579081 7.076162 67.743894 0 37.485753-6.222725 74.352405-18.494213 109.592001-3.324722 9.546424-1.819438 20.111037 4.02671 28.345582 5.856381 8.245801 15.332197 13.146415 25.448602 13.156648l193.226816 0.101307c1.423419 0.264013 2.857071 0.426719 4.300956 0.477884 24.116257 0.9967 45.935192 13.614066 58.603723 34.090423 7.838525 12.31242 11.438517 26.800389 10.431583 41.939181-0.080841 0.945535-0.121773 1.911536-0.11154 2.877537 0 0.854461 0.040932 1.697665 0.11154 2.53166 0.010233 0.335644-0.030699 0.661056-0.11154 0.976234-0.101307 0.376577-0.193405 0.772596-0.284479 1.159406l-74.972529 330.391802c-0.914836 1.281179-1.738597 2.6432-2.449795 4.046153-5.937223 11.762905-14.660908 21.48329-25.346271 28.172643-10.746762 6.812149-23.059182 10.614755-35.757388 11.06194-0.854461-0.061398-513.766226-0.224104-513.766226-0.224104-0.467651-0.020466-0.935302-0.030699-1.402953-0.030699 0 0-111.01542 0.172939-112.718201 0.457418-1.932002 0-3.446495-1.50426-3.446495-3.415796l0.299829-416.334173c0-1.901303 1.545192-3.446495 3.01466-3.456728l1.245364 0.121773c1.174756 0.132006 2.653433 0.284479 3.52836 0.193405l83.82822-0.222057 0 339.367221c0 17.253966 13.979386 31.233352 31.233352 31.233352s31.233352-13.979386 31.233352-31.233352L281.009092 435.350273c0-1.778506 0-8.631588 0-10.411117 0-17.253966-13.979386-30.928407-31.233352-30.928407-1.50426 0-117.547183 0.304945-119.402437 0.304945-36.34272 0-65.913199 29.566386-65.913199 65.893756l-0.299829 416.334173c0 36.337603 29.571503 65.902966 65.913199 65.902966 2.541893 0 111.406323-0.457418 111.406323-0.457418 0.457418 0.020466 0.925069 0.030699 1.382487 0.030699 0 0 511.458671 0.274246 512.505513 0.274246 25.469068 0 50.296523-7.197936 71.647807-20.73116 19.612687-12.281721 35.777855-29.881564 46.839795-50.967812 3.660366-5.622044 6.435573-11.875468 8.256034-18.615986 0.11154-0.416486 0.213871-0.823761 0.304945-1.240247l74.881454-330.340637c1.596358-6.212492 2.257413-12.586666 2.00261-18.992563C960.892707 473.366098 953.948551 446.331371 939.358251 423.424662z"/>
                            <path fill="currentColor" d="M450.027553 518.650467c-17.253966 0-31.233352 13.979386-31.233352 31.233352l0 30.470989c0 17.253966 13.979386 31.233352 31.233352 31.233352 17.253966 0 31.233352-13.979386 31.233352-31.233352l0-30.470989C481.260905 532.629853 467.281519 518.650467 450.027553 518.650467z"/>
                            <path fill="currentColor" d="M693.805696 518.650467c-17.253966 0-31.233352 13.979386-31.233352 31.233352l0 30.470989c0 17.253966 13.979386 31.233352 31.233352 31.233352 17.253966 0 31.233352-13.979386 31.233352-31.233352l0-30.470989C725.039048 532.629853 711.058638 518.650467 693.805696 518.650467z"/>
                            <path fill="currentColor" d="M648.940882 660.09492c-14.304797-9.393951-33.592073-5.398964-43.159986 8.763594-0.132006 0.193405-13.614066 19.754926-34.171264 19.754926-19.98824 0-32.423457-18.09717-33.266661-19.368116-9.17087-14.427594-28.254507-18.809391-42.834574-9.770528-14.650675 9.109472-19.155269 28.366048-10.055007 43.016723 11.214413 18.047028 41.96988 48.588625 86.156242 48.588625 43.962258 0 75.104535-30.318516 86.572728-48.222281C667.404396 688.461991 663.216004 669.500127 648.940882 660.09492z"/>
                          </svg>
                        </SpaceIcon>
                        {{ reply.likeCount || '' }}
                      </span>
                      <span :class="['dislike-btn', { active: reply.hasDisliked }]" @click="toggleDislike(reply)">
                        <svg viewBox="0 0 1024 1024" width="14" height="14">
                          <path fill="currentColor" d="M952.566373 676.184433V178.198533c0-48.019605-39.069678-87.079283-87.079283-87.079283H559.269611c-69.579427 0-111.70908-45.279627-131.908914-75.109382-9.74992-14.389882-28.189768-19.859837-44.229636-13.159891-21.329824 8.909927-29.20976 35.019712-16.259866 54.159554 29.239759 43.199644 89.86926 107.259117 192.398416 107.259117h166.758627v525.835671h-75.34938c-90.489255 0-184.838478 71.199414-209.668274 158.208697l-16.469864 57.719525c-6.589946 23.07981-25.639789 41.699657-49.479593 44.469634-21.039827 2.44998-40.869664-6.12995-53.319561-22.629814-10.779911-14.299882-14.329882-32.259734-9.829919-49.509592l40.969663-108.019111c6.899943-18.21985 4.429964-38.649682-6.639945-54.66955a59.224512 59.224512 0 0 0-48.729599-25.569789H148.352994c-20.099835 0-40.189669-6.789944-54.389553-21.009827-18.939844-18.979844-25.899787-45.499625-19.119842-70.709418l91.12925-338.737212c12.599896-46.799615 50.239586-81.829326 96.079209-92.199241 16.189867-3.65997 28.349767-16.939861 28.349766-33.539723v-5.079959c0-21.619822-19.949836-37.859688-41.119661-33.439724-73.359396 15.299874-133.878898 70.769417-153.928733 145.268804L5.814167 573.535278c-11.429906 42.49965-6.329948 88.849269 18.339849 125.298969 27.599773 40.769664 72.319405 64.37947 121.029004 64.37947h132.198911l-35.419708 93.739228c-11.399906 39.909671-3.58997 81.799327 21.399824 114.939054 23.849804 31.60974 59.649509 50.359585 98.939185 52.019572 57.559526 2.42998 117.669031-45.569625 133.478902-100.969169l13.819886-48.439601c18.24985-63.959473 80.949334-111.279084 141.088838-111.279084h75.34938v0.049999H865.49709c48.009605-0.01 87.069283-39.069678 87.069283-87.089283z m-73.129398 0c0 7.689937-6.259948 13.939885-13.949885 13.939886h-66.319454V164.248648h66.319454c7.689937 0 13.949885 6.259948 13.949885 13.949885v497.9859z"/>
                        </svg>
                      </span>
                      <span class="reply-btn" @click="openReplyInput(reply, comment)">回复</span>
                      <span class="share-btn" @click="shareComment(reply)">
                        <SpaceIcon site name="link"><svg viewBox="0 0 24 24" width="14" height="14">
                          <path fill="currentColor" d="M18 16.08c-.76 0-1.44.3-1.96.77L8.91 12.7c.05-.23.09-.46.09-.7s-.04-.47-.09-.7l7.05-4.11c.54.5 1.25.81 2.04.81 1.66 0 3-1.34 3-3s-1.34-3-3-3-3 1.34-3 3c0 .24.04.47.09.7L8.04 9.81C7.5 9.31 6.79 9 6 9c-1.66 0-3 1.34-3 3s1.34 3 3 3c.79 0 1.5-.31 2.04-.81l7.12 4.16c-.05.21-.08.43-.08.65 0 1.61 1.31 2.92 2.92 2.92s2.92-1.31 2.92-2.92-1.31-2.92-2.92-2.92z"/>
                        </svg></SpaceIcon>
                        分享
                      </span>
                      <span v-if="isMyComment(reply)" class="delete-btn" @click="deleteComment(reply, true, comment)">
                        <svg viewBox="0 0 24 24" width="14" height="14">
                          <path fill="currentColor" d="M6 19c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z"/>
                        </svg>
                        删除
                      </span>
                    </div>

                    <!-- 二级评论的回复输入框 -->
                    <div v-if="activeReplyId === reply.commentId" class="inline-reply-box">
                      <SpaceAvatar :src="myAvatar" :name="myNickName" :user-id="myUserId" alt="" class="reply-input-avatar" />
                      <div class="reply-input-area">
                        <textarea
                          v-model="replyContent" maxlength="500" :disabled="submitting" @paste="replyImageInput[0]?.paste($event)"
                          :placeholder="`回复 @${reply.userNickName}：`"
                          class="reply-textarea"
                          rows="1"
                          ref="replyTextarea"
                          @input="autoResize($event)"
                        ></textarea>
                        <div class="reply-toolbar">
                          <CommentImageInput :key="activeReplyId || undefined" ref="replyImageInput" v-model="replyImgPaths" :disabled="submitting" @busy="replyImgUploading = $event" @login="checkLogin" />
                          <div class="reply-actions">
                            <button class="cancel-btn" @click="closeReplyInput">取消</button>
                            <button class="send-btn" :disabled="(!replyContent.trim() && !replyImgPaths.length) || submitting || replyImgUploading" @click="submitReply">发布</button>
                          </div>
                        </div>
                        
                      </div>
                    </div>
                  </div>
                </div>

                <div v-if="comment.hasMoreReplies" class="load-more" @click="loadMoreReplies(comment)">
                  加载更多回复...
                </div>
                <div class="fold-replies" @click="comment.showReplies = false">
                  收起
                  <svg viewBox="0 0 24 24" width="14" height="14">
                    <path fill="currentColor" d="M7.41 15.41L12 10.83l4.59 4.58L18 14l-6-6-6 6 1.41 1.41z"/>
                  </svg>
                </div>
              </template>
            </div>
          </div>
        </div>

        <!-- 加载更多评论 -->
        <div v-if="hasMore" class="load-more-comments" @click="loadMoreComments">
          {{ loadingMore ? '加载中...' : '查看更多评论' }}
        </div>
      </template>
    </div>

    </section>
    </Teleport>
  </div>
</template>

<script setup lang="ts">
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, ref, nextTick, watch, onMounted, onUnmounted } from 'vue'
import request from '../utils/request'
import CommentImageInput from './CommentImageInput.vue'
import CommentImage from './CommentImage.vue'
import { errorMessage, notify } from '@/utils/feedback'
import { latestRequest } from '@/utils/latestRequest'
import { eventBus, EVENT_AUTH_CHANGED, EVENT_AUTH_EXPIRED } from '@/utils/eventBus'
import SpaceAvatar from '@/components/SpaceAvatar.vue'
import SpaceIcon from '@/components/SpaceIcon.vue'
import CommentQuotePreview from './CommentQuotePreview.vue'
import type { CommentQuote } from '@/utils/commentAnchors'

const emit = defineEmits<{ locateQuote: [quote: CommentQuote]; changed: []; opened: [] }>()

const props = defineProps<{
  articleId: string
  articleAuthorId: string
  targetCommentId?: string  // URL中的评论ID，用于定位滚动
}>()

// 移动端检测
const isMobile = ref(false)
const panelOpen = ref(false), desktopPanel = ref<HTMLElement>(), mobilePanel = ref<HTMLElement>()
const inlineHeight = ref(0), panelTop = ref(88), viewportHeight = ref(innerHeight), keyboardBottom = ref(0)
const desktopPanelStyle = computed(() => ({ top: `${panelTop.value}px`, height: `${Math.max(180, viewportHeight.value - panelTop.value - 12)}px`, padding: '0' }))
const mobilePanelStyle = computed(() => ({ maxHeight: `${Math.max(180, viewportHeight.value * .82)}px`, bottom: `${keyboardBottom.value}px` }))
let previousFocus: HTMLElement | undefined, previousOverflow: string | undefined

function checkMobile() {
  isMobile.value = window.innerWidth <= 768
  panelTop.value = Math.max(12, (document.querySelector('.app-header')?.getBoundingClientRect().bottom || 64) + 12)
  viewportHeight.value = window.visualViewport?.height || innerHeight
  keyboardBottom.value = Math.max(0, innerHeight - viewportHeight.value - (window.visualViewport?.offsetTop || 0))
}

async function openComments(focusComposer = true) {
  if (!panelOpen.value) {
    previousFocus = document.activeElement as HTMLElement
    inlineHeight.value = desktopPanel.value?.getBoundingClientRect().height || 0
    panelOpen.value = true; emit('opened'); checkMobile()
  }
  if (!loading.value && comments.value.length === 0) void fetchComments()
  if (!focusComposer) return
  await nextTick()
  ;(isMobile.value ? mobilePanel.value : desktopPanel.value)?.querySelector<HTMLTextAreaElement>('.comment-textarea')?.focus({ preventScroll: true })
}

function closeComments(restoreFocus = true) {
  if (!panelOpen.value) return
  panelOpen.value = false
  if (restoreFocus) void nextTick(() => {
    const target = previousFocus?.isConnected ? previousFocus : document.querySelector<HTMLElement>('.comment-quick-open')
    target?.focus({ preventScroll: true })
  })
}
watch([panelOpen, isMobile], ([open, mobile]) => {
  if (open && mobile) {
    if (previousOverflow === undefined) previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
  } else if (previousOverflow !== undefined) { document.body.style.overflow = previousOverflow; previousOverflow = undefined }
})
function commentShortcut(event: KeyboardEvent) {
  if (event.defaultPrevented || event.isComposing || event.repeat || event.getModifierState('AltGraph')) return
  const target = event.target instanceof Element ? event.target : undefined
  if (target?.closest('.el-image-viewer__wrapper,.el-dialog')) return
  if (event.key === 'Escape' && panelOpen.value) { event.preventDefault(); closeComments(); return }
  if (event.code !== 'KeyM' || !event.ctrlKey || !event.altKey || event.metaKey || event.shiftKey) return
  if (target?.closest('input,textarea,select,[contenteditable]:not([contenteditable="false"]),[role="dialog"]')) return
  event.preventDefault(); void openComments()
}
function panelKeydown(event: KeyboardEvent) {
  if (event.key !== 'Tab' || !panelOpen.value || !isMobile.value) return
  const elements = Array.from(mobilePanel.value?.querySelectorAll<HTMLElement>('button:not(:disabled),a[href],textarea:not(:disabled),input:not([hidden]):not(:disabled)') || []).filter(element => element.getClientRects().length)
  const first = elements[0], last = elements.at(-1)
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus() }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus() }
}

function formatCount(count: number): string {
  if (count >= 10000) {
    return (count / 10000).toFixed(1) + '万'
  } else if (count >= 1000) {
    return (count / 1000).toFixed(1) + 'k'
  }
  return count.toString()
}

onMounted(() => {
  checkMobile()
  window.addEventListener('resize', checkMobile)
  window.visualViewport?.addEventListener('resize', checkMobile)
  window.addEventListener('keydown', commentShortcut)
  eventBus.on(EVENT_AUTH_CHANGED, authChanged)
  eventBus.on(EVENT_AUTH_EXPIRED, authChanged)
  // PC端自动加载评论
  if (isMobile.value && props.targetCommentId) void openComments(false)
  else if (!isMobile.value) {
    fetchComments()
  }
})

onUnmounted(() => {
  targetRequests.cancel()
  window.removeEventListener('resize', checkMobile)
  window.visualViewport?.removeEventListener('resize', checkMobile)
  window.removeEventListener('keydown', commentShortcut)
  eventBus.off(EVENT_AUTH_CHANGED, authChanged)
  eventBus.off(EVENT_AUTH_EXPIRED, authChanged)
  if (previousOverflow !== undefined) document.body.style.overflow = previousOverflow
})

// 评论数据
const comments = ref<any[]>([])
const targetRequests = latestRequest()
const fetchError = ref('')
const totalCount = ref(0)
const loading = ref(false)
const loadingMore = ref(false)
const hasMore = ref(false)
const page = ref(1)
const pageSize = 10
const sortType = ref<'hot' | 'new'>('hot')

// 顶部输入框
const topCommentContent = ref('')
const topInputFocused = ref(false)
const topImgPaths = ref<string[]>([])
const topImgUploading = ref(false)
const topImageInput = ref<InstanceType<typeof CommentImageInput>>()
const submitting = ref(false)

// 回复输入框
const activeReplyId = ref<string | null>(null)
const activeReplyTarget = ref<any>(null)  // 被回复的目标
const activeRootComment = ref<any>(null)  // 所属顶级评论
const replyContent = ref('')
const replyImgPaths = ref<string[]>([])
const replyImgUploading = ref(false)
const replyImageInput = ref<InstanceType<typeof CommentImageInput>[]>([])



// 用户信息
const myAvatar = ref(localStorage.getItem('avatar') || '')
const myNickName = ref(localStorage.getItem('nickName') || '')
const myUserId = ref(localStorage.getItem('userId') || '')
function authChanged() {
  const user = localStorage.getItem('userId') || ''
  if (user !== myUserId.value || !user) {
    topCommentContent.value = ''; topImgPaths.value = []; topImgUploading.value = false
    replyContent.value = ''; replyImgPaths.value = []; replyImgUploading.value = false; activeReplyId.value = null
  }
  myUserId.value = user
}

// 判断是否是自己的评论
function isMyComment(comment: any): boolean {
  return Boolean(myUserId.value) && comment.userId === myUserId.value
}

// 获取评论列表
async function fetchComments(isLoadMore = false) {
  fetchError.value = ''
  if (!isLoadMore) {
    loading.value = true
    page.value = 1
  } else {
    loadingMore.value = true
  }

  try {
    const res = await request.get('/comment/list', {
      params: {
        articleId: props.articleId,
        page: page.value,
        size: pageSize,
        sort: sortType.value
      }
    })
    if (res.code === 200) {
      const data = res.data
      if (isLoadMore) {
        const loadedIds = new Set(comments.value.map(comment => comment.commentId))
        comments.value.push(...data.records.filter((comment: any) => !loadedIds.has(comment.commentId)))
      } else {
        comments.value = data.records
      }
      totalCount.value = data.total
      hasMore.value = data.current < data.pages
    }
  } catch (err) {
    fetchError.value = errorMessage(err, '评论暂时无法读取，请重试')
  } finally {
    loading.value = false
    loadingMore.value = false
  }
  if (!isLoadMore && !fetchError.value && props.targetCommentId) void scrollToTargetComment()
}

async function scrollToTargetComment() {
  const commentId = props.targetCommentId
  if (!commentId) return
  const articleId = props.articleId
  const ticket = targetRequests.begin()
  const findTarget = () => (isMobile.value ? mobilePanel.value : desktopPanel.value)
    ?.querySelector<HTMLElement>(`[data-comment-id="${CSS.escape(commentId)}"]`)
  await nextTick()
  let element = findTarget()
  if (!element) {
    try {
      const response = await request.get('/comment/thread', {
        params: { articleId, commentId }, signal: ticket.signal
      })
      if (!ticket.isCurrent() || articleId !== props.articleId || commentId !== props.targetCommentId) return
      const [root, reply] = response.data
      if (!root) return
      let thread = comments.value.find(comment => comment.commentId === root.commentId)
      if (!thread) {
        comments.value.unshift(root)
        thread = comments.value[0]
      }
      if (reply) {
        const replies = thread.replies || []
        if (!replies.some((item: any) => item.commentId === reply.commentId)) replies.unshift(reply)
        thread.replies = replies
        thread.showReplies = true
        thread.hasMoreReplies ??= thread.replyCount > replies.length
      }
      await nextTick()
      element = findTarget()
    } catch (error) {
      if (ticket.isCurrent()) notify.warning(errorMessage(error, '暂时无法定位这条评论'))
    }
  }
  if (!ticket.isCurrent() || !element) return
  const target = element
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  target.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'center' })
  target.classList.add('comment-highlight')
  setTimeout(() => target.classList.remove('comment-highlight'), 3000)
}

function loadMoreComments() {
  if (loadingMore.value) return
  page.value++
  fetchComments(true)
}

function changeSortType(type: 'hot' | 'new') {
  if (sortType.value === type) return
  sortType.value = type
  fetchComments()
}

// 发布顶级评论
async function submitTopComment() {
  if ((!topCommentContent.value.trim() && !topImgPaths.value.length) || submitting.value || topImgUploading.value) return
  if (!checkLogin()) return

  submitting.value = true
  try {
    const res = await request.post('/comment/create', {
      articleId: props.articleId,
      articleUserId: props.articleAuthorId,
      content: topCommentContent.value.trim(),
      imgPaths: topImgPaths.value
    })
    if (res.code === 200) {
      topCommentContent.value = ''
      topImgPaths.value = []
      topInputFocused.value = false
      fetchComments()
      emit('changed')
    }
  } catch {
    notify.error('评论发布失败，内容已保留，请重试')
  } finally {
    submitting.value = false
  }
}

// 打开回复输入框
function openReplyInput(target: any, root: any) {
  if (!checkLogin()) return
  
  if (submitting.value) return
  replyImgUploading.value = false
  activeReplyId.value = target.commentId
  activeReplyTarget.value = target.commentId === root.commentId ? null : target
  activeRootComment.value = root
  replyContent.value = ''
  replyImgPaths.value = []
  
  nextTick(() => {
    const textarea = document.querySelector('.inline-reply-box .reply-textarea') as HTMLTextAreaElement
    textarea?.focus()
  })
}

function closeReplyInput() {
  if (submitting.value) return
  replyImgUploading.value = false
  activeReplyId.value = null
  activeReplyTarget.value = null
  activeRootComment.value = null
  replyContent.value = ''
  replyImgPaths.value = []
}

// 发布回复
async function submitReply() {
  if ((!replyContent.value.trim() && !replyImgPaths.value.length) || submitting.value || replyImgUploading.value) return
  if (!activeRootComment.value) return

  // 先保存引用，因为 closeReplyInput 会清空
  const rootComment = activeRootComment.value

  submitting.value = true
  try {
    const data: any = {
      articleId: props.articleId,
      articleUserId: props.articleAuthorId,
      content: replyContent.value.trim(),
      imgPaths: replyImgPaths.value,
      parentId: rootComment.commentId
    }
    
    // 回复二级评论时设置 replyUserId
    if (activeReplyTarget.value) {
      data.replyUserId = activeReplyTarget.value.userId
    }

    const res = await request.post('/comment/create', data)
    if (res.code === 200) {
      submitting.value = false
      closeReplyInput()
      // 刷新该评论的回复列表
      await loadReplies(rootComment)
      // 更新回复数
      rootComment.replyCount = (rootComment.replyCount || 0) + 1
      emit('changed')
    }
  } catch {
    notify.error('回复发布失败，内容已保留，请重试')
  } finally {
    submitting.value = false
  }
}

// 加载回复
async function loadReplies(comment: any) {
  try {
    const res = await request.get('/comment/replies', {
      params: { commentId: comment.commentId, page: 1, size: 5 }
    })
    if (res.code === 200) {
      comment.replies = res.data.records
      comment.showReplies = true
      comment.hasMoreReplies = res.data.hasMore ?? res.data.pages > 1
      comment.replyPage = 1
    }
  } catch (e) {
    console.error('加载回复失败', e)
  }
}

async function loadMoreReplies(comment: any) {
  const replyPage = (comment.replyPage ?? 0) + 1
  try {
    const res = await request.get('/comment/replies', {
      params: { commentId: comment.commentId, page: replyPage, size: 5 }
    })
    if (res.code === 200) {
      const loadedIds = new Set(comment.replies.map((reply: any) => reply.commentId))
      comment.replies.push(...res.data.records.filter((reply: any) => !loadedIds.has(reply.commentId)))
      comment.replyPage = replyPage
      comment.hasMoreReplies = res.data.hasMore ?? replyPage < res.data.pages
    }
  } catch (e) {
    console.error('加载更多回复失败', e)
  }
}

// 点赞/点踩
async function toggleLike(item: any) {
  if (!checkLogin()) return
  try {
    const res = await request.post(`/comment/${item.commentId}/action`, {
      actionType: 0,  // 0-点赞 1-点踩
      articleId: props.articleId,
      articleUserId: props.articleAuthorId
    })
    if (res.code === 200) {
      item.hasLiked = res.data.hasLiked
      item.hasDisliked = false  // 点赞时取消点踩
      item.likeCount = res.data.likeCount
    }
  } catch (e) {
    console.error('点赞失败', e)
  }
}

async function toggleDislike(item: any) {
  if (!checkLogin()) return
  try {
    const res = await request.post(`/comment/${item.commentId}/action`, {
      actionType: 1,  // 0-点赞 1-点踩
      articleId: props.articleId,
      articleUserId: props.articleAuthorId
    })
    if (res.code === 200) {
      item.hasDisliked = res.data.hasDisliked
      item.hasLiked = false  // 点踩时取消点赞
      item.likeCount = res.data.likeCount  // 更新点赞数（可能从点赞变点踩，需要-1）
    }
  } catch (e) {
    console.error('点踩失败', e)
  }
}

// 删除评论
async function deleteComment(comment: any, isReply: boolean = false, rootComment?: any) {
  try {
    await ElMessageBox.confirm('确定要删除这条评论吗？', '确认删除', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' })
  } catch {
    return
  }
  
  try {
    const res = await request.delete(`/comment/${comment.commentId}`)
    if (res.code === 200) {
      if (isReply && rootComment) {
        // 删除的是回复，刷新回复列表
        await loadReplies(rootComment)
        rootComment.replyCount = Math.max(0, (rootComment.replyCount || 0) - 1)
      } else {
        // 删除的是顶级评论，刷新评论列表
        await fetchComments()
      }
      emit('changed')
    }
  } catch (e: any) {
    ElMessage.error(e.message || '删除失败')
  }
}

// 分享评论
async function shareComment(comment: any) {
  if (!checkLogin()) return
  
  // 构建评论链接
  const url = `${window.location.origin}/article/${props.articleId}?commentId=${comment.commentId}`
  
  try {
    // 复制链接到剪贴板
    await navigator.clipboard.writeText(url)
    
    // 调用后端接口记录分享
    await request.post('/share/record', {
      articleId: props.articleId,
      articleUserId: props.articleAuthorId,
      commentId: comment.commentId,
      shareType: 0
    })
    
    // 显示成功提示
    showShareToast('评论链接已复制')
  } catch (error) {
    // 备用方案
    const input = document.createElement('input')
    input.value = url
    document.body.appendChild(input)
    input.select()
    document.execCommand('copy')
    document.body.removeChild(input)
    showShareToast('评论链接已复制')
  }
}

// 显示分享提示
function showShareToast(message: string) {
  const toast = document.createElement('div')
  toast.className = 'share-toast'
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
  svg.setAttribute('viewBox', '0 0 24 24')
  svg.setAttribute('width', '18')
  svg.setAttribute('height', '18')
  svg.style.fill = 'var(--ej-accent)'
  const checkmark = document.createElementNS(svg.namespaceURI, 'path')
  checkmark.setAttribute('d', 'M9 16.17L4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41L9 16.17z')
  svg.append(checkmark)
  const label = document.createElement('span')
  label.textContent = message
  toast.append(svg, label)
  document.body.appendChild(toast)
  
  setTimeout(() => {
    toast.classList.add('fade-out')
    setTimeout(() => {
      document.body.removeChild(toast)
    }, 300)
  }, 2000)
}

// 工具函数
function checkLogin(): boolean {
  if (!localStorage.getItem('token')) {
    notify.warning('请先登录后发表评论')
    return false
  }
  return true
}

function goToUserSpace(userId: string) {
  window.open(`/user-space/${userId}`, '_blank')
}

function formatTime(dateStr: string): string {
  if (!dateStr) return ''
  const date = new Date(dateStr)
  const now = new Date()
  const diff = now.getTime() - date.getTime()
  const minutes = Math.floor(diff / 60000)
  const hours = Math.floor(diff / 3600000)
  const days = Math.floor(diff / 86400000)
  if (minutes < 1) return '刚刚'
  if (minutes < 60) return `${minutes}分钟前`
  if (hours < 24) return `${hours}小时前`
  if (days < 30) return `${days}天前`
  return `${date.getFullYear()}-${String(date.getMonth()+1).padStart(2,'0')}-${String(date.getDate()).padStart(2,'0')}`
}


function autoResize(e: Event) {
  const textarea = e.target as HTMLTextAreaElement
  textarea.style.height = 'auto'
  textarea.style.height = Math.min(textarea.scrollHeight, 150) + 'px'
}

watch(() => props.articleId, () => {
  targetRequests.cancel()
  if (props.articleId && !isMobile.value) fetchComments()
})
watch(() => props.targetCommentId, commentId => {
  targetRequests.cancel()
  if (!commentId) return
  if (isMobile.value && !panelOpen.value) {
    void openComments(false)
  }
  if (!loading.value) void scrollToTargetComment()
})
defineExpose({ refresh: () => fetchComments(), open: openComments, close: closeComments, total: totalCount })
</script>

<style scoped src="./ArticleComment.scoped.css"></style>
