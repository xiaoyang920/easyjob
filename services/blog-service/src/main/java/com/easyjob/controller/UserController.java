package com.easyjob.controller;

import cn.hutool.core.bean.BeanUtil;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.easyjob.component.RedisComponent;
import com.easyjob.dto.UserUpdateDTO;
import com.easyjob.entity.User;
import com.easyjob.entity.UserFocus;
import com.easyjob.exception.BusinessException;
import com.easyjob.service.UserFocusService;
import com.easyjob.service.UserService;
import com.easyjob.service.SpaceCustomizationService;
import com.easyjob.utils.JwtUtil;
import com.easyjob.utils.UserContext;
import com.easyjob.vo.ResponseVO;
import com.easyjob.vo.SpaceArtwork;
import com.easyjob.vo.UserSpaceVO;
import com.easyjob.vo.SpaceCustomization.Appearance;
import jakarta.servlet.http.HttpServletRequest;
import lombok.extern.slf4j.Slf4j;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.web.bind.annotation.*;

import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * 用户相关接口
 * 需要登录才能访问
 */
@RestController
@RequestMapping("/api/user")
@Slf4j
public class UserController {

    @Autowired
    UserService userService;
    @Autowired private com.easyjob.service.SocialService social;
    @Autowired
    UserFocusService userFoucsService;
    @Autowired
    private RedisComponent redisComponent;
    @Autowired private com.easyjob.service.ReadingGrowthService readingGrowth;
    @Autowired private JwtUtil jwtUtil;
    @Autowired private SpaceCustomizationService customization;

    private static List<Long> spaceUserIds(String ids) {
        if (ids.length() > 1000 || !ids.matches("[1-9][0-9]{0,18}(,[1-9][0-9]{0,18}){0,49}")) {
            throw new BusinessException(400, "用户编号列表无效");
        }
        try {
            return Arrays.stream(ids.split(",")).map(Long::valueOf).distinct().toList();
        } catch (NumberFormatException error) {
            throw new BusinessException(400, "用户编号无效");
        }
    }

    // Cards only need display names. Avoid loading an entire profile for each creator.
    @GetMapping("/space/names")
    public ResponseVO<Map<String, String>> publicNames(@RequestParam String ids) {
        List<Long> users = spaceUserIds(ids);
        Map<String, String> names = new HashMap<>();
        userService.list(Wrappers.<User>query().select("user_id", "nick_name")
                .eq("status", 1).in("user_id", users)).forEach(user -> {
            if (user.getNickName() != null) names.put(user.getUserId().toString(), user.getNickName());
        });
        return ResponseVO.success(names);
    }

    @GetMapping("/space/pendants")
    public ResponseVO<Map<String, String>> publicPendants(@RequestParam String ids) {
        List<Long> users = spaceUserIds(ids);
        Map<String, String> urls = new HashMap<>();
        customization.wornArtworks(users, SpaceArtwork.PENDANT).forEach((userId, artwork) -> {
            String image = artwork.assets().images().get("image");
            if (image != null) urls.put(userId.toString(), image);
        });
        return ResponseVO.success(urls);
    }

    /**
     * 获取用户信息
     * 个人空间对所有人公开（拦截器已排除），邮箱和最近登录 IP 只返回给本人。
     * @param userId
     * @return
     */
    @GetMapping("/space/{userId}")
    public ResponseVO<?> getUserInfo(@PathVariable Long userId, HttpServletRequest request) {
        UserSpaceVO userSpaceVO=null;
        try {
             userSpaceVO = redisComponent.getUserSpaceVO(userId);
        } catch (Exception e) {
            throw new BusinessException(500, "redis出现错误");
        }
        if (userSpaceVO == null){
            if (redisComponent.isUserSpaceMissing(userId)) throw new BusinessException(404, "用户不存在");
            var user = userService.getById(userId);
            if (user == null) {
                redisComponent.saveUserSpaceMissing(userId);
                throw new BusinessException(404, "用户不存在");
            }
            userSpaceVO = BeanUtil.copyProperties(user, UserSpaceVO.class);
            redisComponent.saveUserSpaceVO(userId, userSpaceVO);
        }
        // Older profile counters can drift even after Redis expires.
        userSpaceVO.setArticleCount(userService.countPublishedArticles(userId));
        userSpaceVO.setReadingProgress(readingGrowth.summary(userId));
        Appearance appearance = customization.appearance(userId);
        userSpaceVO.setEquippedArtworks(appearance.equippedArtworks());
        userSpaceVO.setSpaceBannerUrl(appearance.spaceBannerUrl());
        userSpaceVO.setSpaceBannerPosition(appearance.spaceBannerPosition());
        userSpaceVO.setSpaceBannerView(appearance.bannerView());
        if (!userId.equals(jwtUtil.resolveOptionalUserId(request.getHeader("Authorization")))) {
            userSpaceVO.setEmail(null);
            userSpaceVO.setLastLoginIp(null);
        }
        return ResponseVO.success(userSpaceVO);
    }
    /**
     * 修改用户信息
     */
    @PutMapping("/update")
    public ResponseVO<?> updateUserInfo(@RequestBody UserUpdateDTO userUpdateDTO) {
        userUpdateDTO.validateAndThrow();
        userService.updateUserSpaceInfo(userUpdateDTO);
        redisComponent.deleteUserSpaceVO(UserContext.getUserId());
        return ResponseVO.success("修改成功");
    }
    /**
     * 获取用户粉丝列表
     */
    @GetMapping("/{userId}/followers")
    public ResponseVO<?> getUserFollowers(@PathVariable Long userId,Integer page,Integer size) {
        return ResponseVO.success(userFoucsService.getUserFollowers(userId, page, size));
    }
    /**
     * 获取用户关注列表
     */
    @GetMapping("/{userId}/following")
    public ResponseVO<?> getUserFollowing(@PathVariable Long userId,Integer page,Integer size) {
        return ResponseVO.success(userFoucsService.getUserFollowing(userId, page, size));
    }
    /**
     * 关注
     */
    @PostMapping("/{userId}/follow")
    public ResponseVO<?> follow(@PathVariable Long userId) {
        userService.follow(userId);
        return ResponseVO.success("关注成功");
    }
    /**
     * 取消关注
     */
    @PostMapping("/{userId}/unfollow")
    public ResponseVO<?> unfollow(@PathVariable Long userId) {
        userService.unfollow(userId);
        return ResponseVO.success("取消关注成功");
    }
    
    /**
     * 检查关注状态
     */
    @GetMapping("/{userId}/follow-status")
    public ResponseVO<?> getFollowStatus(@PathVariable Long userId) {
        return ResponseVO.success(social.relationship(UserContext.getUserId(),userId));
    }

}
