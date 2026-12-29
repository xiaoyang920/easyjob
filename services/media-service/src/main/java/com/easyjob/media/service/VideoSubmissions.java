package com.easyjob.media.service;

import com.easyjob.media.mapper.MediaMapper;
import com.easyjob.media.mapper.SubmissionMapper;
import com.easyjob.media.model.VideoSubmission;
import com.easyjob.media.model.VideoSubmission.Fields;
import com.easyjob.media.model.VideoSubmission.Row;
import com.easyjob.media.model.VideoTags;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.LinkedHashSet;
import java.util.List;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.server.ResponseStatusException;

@Service
public class VideoSubmissions {
    private final SubmissionMapper submissions;
    private final MediaMapper media;
    private final ObjectMapper json;

    public VideoSubmissions(SubmissionMapper submissions, MediaMapper media, ObjectMapper json) {
        this.submissions = submissions;
        this.media = media;
        this.json = json;
    }

    private static ResponseStatusException conflict(String message) {
        return new ResponseStatusException(HttpStatus.CONFLICT, message);
    }

    private static String clean(String text) {
        return text == null ? "" : text.strip();
    }

    private static Fields validate(Fields input, boolean submitting) {
        if (input == null) throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "缺少稿件资料");
        String title = clean(input.title()), topic = clean(input.topic()), summary = clean(input.summary());
        if (title.length() > 100 || summary.length() > 600 || (!topic.isEmpty() && !MediaService.TOPICS.contains(topic))
                || (submitting && (title.isEmpty() || topic.isEmpty())))
            throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "请检查视频标题、分类和简介");
        var tags = new LinkedHashSet<String>();
        if (input.tags() != null) {
            for (String raw : input.tags()) {
                String tag = clean(raw);
                if (tag.isEmpty() || tag.length() > 20 || !tags.add(tag) || tags.size() > 5)
                    throw new ResponseStatusException(HttpStatus.UNPROCESSABLE_ENTITY, "最多 5 个不同标签，每个 1 至 20 字符");
            }
        }
        return new Fields(title, topic, summary, List.copyOf(tags));
    }

    // Lock the same media row as publication, cover replacement, moderation and deletion.
    private Row require(long owner, String id, Long expected) {
        Row row = submissions.find(owner, id, expected != null);
        if (row == null) throw new ResponseStatusException(HttpStatus.NOT_FOUND, "未找到该媒体");
        if (expected != null && row.editVersion() != expected) throw conflict("稿件已更新，请重新加载");
        return row;
    }

    private Fields fields(Row row) {
        if (row.draftJson() == null)
            return new Fields(clean(row.title()), clean(row.topic()), clean(row.summary()), VideoTags.read(row.tagsJson()));
        try {
            return json.readValue(row.draftJson(), Fields.class);
        } catch (JsonProcessingException e) {
            throw new IllegalStateException("Invalid video draft", e);
        }
    }

    private static String state(Row row) {
        if (row.draftJson() != null) return "draft";
        if ("private".equals(row.reviewStatus())) return row.title() == null ? "new" : "withdrawn";
        return row.reviewStatus();
    }

    public VideoSubmission detail(long owner, String id) {
        Row row = require(owner, id, null);
        return new VideoSubmission(id, row.editVersion(), state(row), row.publicationStatus(), row.status(), row.kind(), row.progress(),
                row.publishedAt(), row.reviewReason(), row.updatedAt(), fields(row));
    }

    @Transactional
    public VideoSubmission save(long owner, String id, long version, Fields fields) {
        Row row = require(owner, id, version);
        if ("pending".equals(row.reviewStatus())) throw conflict("请先撤回待审版本");
        if (row.kind() != null && !"video".equals(row.kind())) throw conflict("请选择视频素材");
        Fields valid = validate(fields, false);
        try {
            if (submissions.save(owner, id, json.writeValueAsString(valid)) != 1) throw conflict("无法保存稿件");
        } catch (JsonProcessingException e) {
            throw new IllegalStateException("Could not serialize video draft", e);
        }
        return detail(owner, id);
    }

    @Transactional
    public VideoSubmission submit(long owner, String id, long version) {
        Row row = require(owner, id, version);
        if (row.draftJson() == null) throw conflict("请先保存视频草稿");
        validate(fields(row), true);
        if (submissions.submit(owner, id) != 1) throw conflict("请等待视频转码完成后再送审");
        return detail(owner, id);
    }

    @Transactional
    public VideoSubmission withdraw(long owner, String id, long version) {
        Row row = require(owner, id, version);
        if (!List.of("pending", "approved").contains(row.reviewStatus())
                || media.publication(owner, id, null, null, null) != 1)
            throw conflict("只能撤回待审或已发布的视频");
        return detail(owner, id);
    }

    @Transactional
    public VideoSubmission discard(long owner, String id, long version) {
        Row row = require(owner, id, version);
        if (!List.of("draft", "withdrawn", "rejected").contains(state(row))
                || submissions.discard(owner, id) != 1) throw conflict("只能删除草稿、已撤回或已驳回的稿件");
        return detail(owner, id);
    }
}
