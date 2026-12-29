package com.easyjob.media.model;

import com.fasterxml.jackson.annotation.JsonIgnore;
import com.fasterxml.jackson.annotation.JsonInclude;
import java.util.List;

public class MediaItem {
    public String id;
    public String name;
    public long size;
    public long received;
    public String status;
    public String kind;
    public long created;
    public Double duration;
    public String error;
    public int attempts;
    public int progress;
    public boolean hls;
    public Long publishedAt;
    public String reviewStatus;
    public String publicationStatus;
    public long reviewVersion;
    public long editVersion;
    public String reviewReason;
    public Long submittedAt;
    public Long reviewedAt;
    public String videoTitle;
    public String videoTopic;
    public String videoSummary;
    public long storedBytes;
    public long retryAt;
    public boolean retryable;
    @JsonInclude(JsonInclude.Include.NON_NULL)
    public List<String> hashes;
    @JsonIgnore public String jobToken;
    @JsonIgnore public String hashJson;
}
