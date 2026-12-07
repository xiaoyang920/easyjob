package com.easyjob.coin;

import com.easyjob.utils.UserContext;
import com.easyjob.vo.ResponseVO;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/coins/plugins")
public class PluginShopController {
    private final PluginShopService shop;

    public PluginShopController(PluginShopService shop) {
        this.shop = shop;
    }

    public record Purchase(Integer expectedPrice) {}

    @GetMapping
    public ResponseVO<?> catalog(@RequestParam(defaultValue = "1") int page) {
        return ResponseVO.success(shop.catalog(UserContext.getUserId(), page));
    }

    @PostMapping("/{id}/acquire")
    public ResponseVO<?> acquire(@PathVariable String id, @RequestBody Purchase purchase) {
        return ResponseVO.success(shop.acquire(UserContext.getUserId(), id, purchase.expectedPrice()));
    }
}
