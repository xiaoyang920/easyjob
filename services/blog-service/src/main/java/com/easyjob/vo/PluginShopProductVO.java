package com.easyjob.vo;

public record PluginShopProductVO(String id, String name, String description, String category, String example,
                                  int coinPrice, boolean acquired, String icon) {}
