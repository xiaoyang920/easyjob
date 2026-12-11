package com.easyjob.service.impl;

import com.easyjob.coin.CoinAccountService;
import com.easyjob.exception.BusinessException;
import com.easyjob.mapper.PluginShopMapper;
import com.easyjob.service.PluginShopService;
import com.easyjob.vo.PluginShopAcquisitionVO;
import com.easyjob.vo.PluginShopProductVO;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import java.util.List;
import java.util.Map;
import java.util.UUID;

@Service
public class PluginShopServiceImpl implements PluginShopService {
    private final PluginShopMapper store;
    private final CoinAccountService coins;

    public PluginShopServiceImpl(PluginShopMapper store, CoinAccountService coins) {
        this.store = store;
        this.coins = coins;
    }

    @Override
    public List<PluginShopProductVO> catalog(Long uid, int page) {
        requireUser(uid);
        return store.list(uid, (Math.clamp(page, 1, 10000) - 1) * 50).stream()
                .map(row -> new PluginShopProductVO((String) row.get("plugin_id"), (String) row.get("name"),
                        (String) row.get("description"), (String) row.get("category"), (String) row.get("example"),
                        CoinAccountService.intVal(row.get("coin_price")), CoinAccountService.isActiveStatus(row.get("acquired")),
                        (String) row.get("icon")))
                .toList();
    }

    @Override
    @Transactional
    public PluginShopAcquisitionVO acquire(Long uid, String id, Integer expectedPrice) {
        requireUser(uid);
        if (expectedPrice == null || expectedPrice < 0 || !id.matches("[a-z][a-z0-9_]{0,39}")) {
            throw new BusinessException(400, "插件或价格无效");
        }
        Map<String, Object> product = store.lockProduct(id);
        if (product == null) throw new BusinessException(404, "插件商品不存在");
        Long author = product.get("author_id") instanceof Number n ? n.longValue() : null;
        int price = CoinAccountService.intVal(product.get("coin_price"));
        boolean paysAuthor = price > 0 && author != null && !author.equals(uid);

        // Wallet transfers always lock account rows by ascending user ID.
        boolean authorFirst = paysAuthor && author < uid;
        Map<String, Object> authorAccount = authorFirst ? coins.lockAccount(author) : null;
        Map<String, Object> buyerAccount = coins.lockActiveAccount(uid);
        int balance = CoinAccountService.intVal(buyerAccount.get("current_coin_count"));
        if (uid.equals(author) || store.existingOrder(uid, id) != null) {
            return new PluginShopAcquisitionVO(true, balance);
        }
        if (!CoinAccountService.isActiveStatus(product.get("listed"))) throw new BusinessException(409, "插件已下架");
        if (price != expectedPrice) throw new BusinessException(409, "插件价格已变动，请刷新商城");
        if (paysAuthor) {
            if (!authorFirst) authorAccount = coins.lockAccount(author);
            coins.assertActive(authorAccount);
        }

        String orderId = UUID.randomUUID().toString();
        if (price > 0) {
            String name = (String) product.get("name");
            balance = coins.debitLocked(uid, balance, price, "PLUGIN_BUY", orderId, "PLUGIN", id, "获取插件 · " + name);
            if (paysAuthor) {
                coins.creditLocked(author, CoinAccountService.intVal(authorAccount.get("current_coin_count")),
                        price, "PLUGIN_SALE", orderId, "PLUGIN", id, "插件售出 · " + name);
            }
        }
        store.recordOrder(uid, id, orderId, price);
        return new PluginShopAcquisitionVO(true, balance);
    }

    private static void requireUser(Long uid) {
        if (uid == null) throw new BusinessException(401, "请先登录");
    }
}
