package com.easyjob.media.model;

public record MediaOverview(long total, long storedBytes, long queued, long processing, long failed, long ready) {}
