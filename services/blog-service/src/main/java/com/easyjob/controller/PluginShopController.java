package com.easyjob.controller;

import com.easyjob.dto.PluginShopPurchaseDTO;
import com.easyjob.service.PluginShopService;
import com.easyjob.utils.UserContext;
import com.easyjob.vo.PluginShopAcquisitionVO;
import com.easyjob.vo.PluginShopProductVO;
import com.easyjob.vo.ResponseVO;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

@RestController
@RequestMapping("/api/coins/plugins")
public class PluginShopController {
    private final PluginShopService shop;

    public PluginShopController(PluginShopService shop) {
        this.shop = shop;
    }

    @GetMapping
    public ResponseVO<List<PluginShopProductVO>> catalog(@RequestParam(defaultValue = "1") int page) {
        return ResponseVO.success(shop.catalog(UserContext.getUserId(), page));
    }

    @PostMapping("/{id}/acquire")
    public ResponseVO<PluginShopAcquisitionVO> acquire(@PathVariable String id, @RequestBody PluginShopPurchaseDTO purchase) {
        return ResponseVO.success(shop.acquire(UserContext.getUserId(), id, purchase.expectedPrice()));
    }
}
