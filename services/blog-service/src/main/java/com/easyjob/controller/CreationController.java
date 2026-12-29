package com.easyjob.controller;

import com.easyjob.service.CreationService;
import com.easyjob.utils.UserContext;
import com.easyjob.vo.ResponseVO;
import lombok.RequiredArgsConstructor;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequiredArgsConstructor
public class CreationController {
    private final CreationService creations;

    @GetMapping("/api/creations")
    public ResponseVO<?> mine(@RequestParam(defaultValue="all") String type,
                              @RequestParam(required=false) Integer state,
                              @RequestParam(defaultValue="1") int page,
                              @RequestParam(defaultValue="20") int size) {
        return ResponseVO.success(creations.list(UserContext.getUserId(), false, type, state, page, size));
    }

    @GetMapping("/api/admin/creations")
    public ResponseVO<?> reviews(@RequestParam(defaultValue="all") String type,
                                 @RequestParam(defaultValue="1") Integer state,
                                 @RequestParam(defaultValue="1") int page,
                                 @RequestParam(defaultValue="20") int size) {
        return ResponseVO.success(creations.list(UserContext.getUserId(), true, type, state, page, size));
    }
}
