package com.easyjob.service;

import com.easyjob.vo.PluginShopAcquisitionVO;
import com.easyjob.vo.PluginShopProductVO;

import java.util.List;

public interface PluginShopService {
    List<PluginShopProductVO> catalog(Long uid, int page);

    PluginShopAcquisitionVO acquire(Long uid, String id, Integer expectedPrice);
}
