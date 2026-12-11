package com.easyjob.controller;

import com.easyjob.coin.CoinAccountService;
import com.easyjob.mapper.PluginShopMapper;
import com.easyjob.service.impl.PluginShopServiceImpl;
import com.easyjob.utils.UserContext;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import java.util.List;
import java.util.Map;

import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

class PluginShopControllerTests {
    private final PluginShopMapper mapper = mock(PluginShopMapper.class);
    private final CoinAccountService coins = mock(CoinAccountService.class);
    private final MockMvc http = MockMvcBuilders.standaloneSetup(
            new PluginShopController(new PluginShopServiceImpl(mapper, coins))).build();

    @BeforeEach
    void signIn() {
        UserContext.setUserId(7L);
    }

    @AfterEach
    void clearUser() {
        UserContext.clear();
    }

    @Test
    void catalogReturnsProductFieldsThroughServiceInterface() throws Exception {
        when(mapper.list(7L, 50)).thenReturn(List.of(Map.of("plugin_id", "test_plugin", "name", "测试插件",
                "description", "介绍", "category", "测试", "example", "使用示例", "coin_price", 2, "acquired", 1)));

        http.perform(get("/api/coins/plugins").param("page", "2"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data[0].id").value("test_plugin"))
                .andExpect(jsonPath("$.data[0].coinPrice").value(2))
                .andExpect(jsonPath("$.data[0].acquired").value(true));
    }

    @Test
    void acquireReadsPurchaseDtoAndReturnsAcquisitionFields() throws Exception {
        when(mapper.lockProduct("test_plugin")).thenReturn(Map.of("name", "测试插件", "coin_price", 0, "listed", true));
        when(coins.lockActiveAccount(7L)).thenReturn(Map.of("current_coin_count", 20));

        http.perform(post("/api/coins/plugins/test_plugin/acquire")
                        .contentType(MediaType.APPLICATION_JSON).content("{\"expectedPrice\":0}"))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.data.acquired").value(true))
                .andExpect(jsonPath("$.data.balance").value(20));
        verify(mapper).recordOrder(eq(7L), eq("test_plugin"), anyString(), eq(0));
    }
}
