package com.easyjob.media.worker;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.annotation.PostConstruct;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.TimeUnit;
import java.util.function.IntConsumer;
import org.springframework.stereotype.Component;

@Component
public class FfmpegTranscoder {
    private static final List<String> INPUT = List.of("-protocol_whitelist", "file", "-format_whitelist",
            "mov,matroska,webm,mp3,wav,flac,ogg,aac,avi,mpegts", "-threads", "2", "-i", "source");
    private static final List<String> ENCODER = List.of("ffmpeg", "-hide_banner", "-nostdin", "-v", "error",
            "-y", "-filter_threads", "2");
    private static final long MAX_OUTPUT = 768L * 1024 * 1024;
    private final ObjectMapper json;

    public FfmpegTranscoder(ObjectMapper json) {
        this.json = json;
    }

    public record Output(String kind, double duration, List<String> files) {}

    static final class InvalidSource extends IOException {
        InvalidSource(String message) {
            super(message);
        }
    }

    @PostConstruct
    public void check() throws IOException, InterruptedException {
        for (String binary : List.of("ffprobe", "ffmpeg")) {
            run(Path.of("."), List.of(binary, "-version"), 10, null);
        }
    }

    private void run(Path dir, List<String> args, int seconds, Path report) throws IOException, InterruptedException {
        ProcessBuilder builder = new ProcessBuilder(args).directory(dir.toFile())
                .redirectError(ProcessBuilder.Redirect.DISCARD);
        builder.redirectOutput(report == null ? ProcessBuilder.Redirect.DISCARD : ProcessBuilder.Redirect.to(report.toFile()));
        Process process = builder.start();
        try {
            process.getOutputStream().close();
            if (!process.waitFor(seconds, TimeUnit.SECONDS)) {
                throw new IOException(args.getFirst() + " 执行超时");
            }
            if (process.exitValue() != 0) {
                if (args.contains("-show_error") && report != null) {
                    // AVERROR_INVALIDDATA and AVERROR_EOF. Disk and process failures stay retryable.
                    int code = json.readTree(report.toFile()).path("error").path("code").asInt();
                    if (code == -1094995529 || code == -541478725) {
                        throw new InvalidSource("无法解析上传文件");
                    }
                }
                throw new IOException(args.getFirst() + " 异常退出 " + process.exitValue());
            }
        } finally {
            if (process.isAlive()) {
                process.destroyForcibly().waitFor(5, TimeUnit.SECONDS);
            }
        }
    }

    public Output transcode(Path dir, IntConsumer progress) throws IOException, InterruptedException {
        Path report = dir.resolve("probe.json");
        List<String> probe = new ArrayList<>(List.of("ffprobe", "-v", "error", "-show_error"));
        probe.addAll(INPUT);
        probe.addAll(List.of("-show_entries", "format=duration:stream=index,codec_type,width,height:stream_disposition=attached_pic",
                "-of", "json"));
        run(dir, probe, 30, report);
        JsonNode metadata = json.readTree(report.toFile());
        double duration = metadata.path("format").path("duration").asDouble();
        if (!Double.isFinite(duration) || duration <= 0 || duration > 7200) {
            throw new InvalidSource("时长须在两小时以内");
        }
        JsonNode video = null;
        boolean audio = false;
        for (JsonNode stream : metadata.path("streams")) {
            String type = stream.path("codec_type").asText();
            if (video == null && "video".equals(type) && stream.path("disposition").path("attached_pic").asInt() == 0) {
                video = stream;
            }
            audio |= "audio".equals(type);
        }
        List<String> args = new ArrayList<>(ENCODER);
        args.addAll(INPUT);
        if (video != null) {
            long pixels = video.path("width").asLong() * video.path("height").asLong();
            if (pixels < 1 || pixels > 4096L * 2160) {
                throw new InvalidSource("视频分辨率超过上限");
            }
            args.addAll(List.of("-map", "0:" + video.path("index").asInt(), "-map", "0:a:0?", "-vf",
                    "scale=w='min(iw,1920)':h='min(ih,1080)':force_original_aspect_ratio=decrease:force_divisible_by=2",
                    "-c:v", "libx264", "-force_key_frames", "expr:gte(t,n_forced*6)", "-pix_fmt", "yuv420p", "-crf", "23", "-preset", "veryfast"));
        } else if (audio) {
            args.addAll(List.of("-map", "0:a:0", "-vn"));
        } else {
            throw new InvalidSource("缺少音视频轨道");
        }
        progress.accept(12);
        String filename = video == null ? "audio.m4a" : "video.mp4";
        args.addAll(List.of("-map_metadata", "-1", "-map_chapters", "-1", "-c:a", "aac", "-b:a", "160k",
                "-threads", "2", "-movflags", "+faststart", "-t", "7200", "-fs", Long.toString(MAX_OUTPUT), filename));
        run(dir, args, 1800, null);
        long size = Files.size(dir.resolve(filename));
        if (size >= MAX_OUTPUT) {
            throw new InvalidSource("转码产物超过限制");
        }
        if (size == 0) {
            throw new IOException("转码产物为空");
        }
        if (video == null) {
            return new Output("audio", duration, List.of(filename));
        }
        progress.accept(45);
        List<String> cover = new ArrayList<>(ENCODER);
        if (duration > 2.0) {
            String seek = String.format(java.util.Locale.ROOT, "%.2f", Math.min(1.5, duration * 0.15));
            cover.addAll(List.of("-ss", seek));
        }
        cover.addAll(List.of("-i", filename, "-frames:v", "1", "-vf", "scale='min(1280,iw)':-2", "-q:v", "3", "cover.jpg"));
        run(dir, cover, 60, null);
        if (!Files.exists(dir.resolve("cover.jpg")) || Files.size(dir.resolve("cover.jpg")) == 0) {
            List<String> fallbackCover = new ArrayList<>(ENCODER);
            fallbackCover.addAll(List.of("-i", filename, "-frames:v", "1", "-vf", "scale='min(1280,iw)':-2", "-q:v", "3", "cover.jpg"));
            run(dir, fallbackCover, 60, null);
        }
        if (!Files.exists(dir.resolve("cover.jpg")) || Files.size(dir.resolve("cover.jpg")) == 0) {
            throw new IOException("未生成封面");
        }
        return new Output("video", duration, hls(dir, progress));
    }

    private List<String> hls(Path dir, IntConsumer progress) throws IOException, InterruptedException {
        Path info = dir.resolve("encoded.json");
        run(dir, List.of("ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                "stream=width,height", "-of", "json", "video.mp4"), 30, info);
        JsonNode encoded = json.readTree(info.toFile()).path("streams").path(0);
        int width = encoded.path("width").asInt();
        int height = encoded.path("height").asInt();
        if (width < 2 || height < 2) {
            throw new IOException("无有效视频画面");
        }
        List<String> files = new ArrayList<>(List.of("video.mp4", "cover.jpg", "master.m3u8"));
        StringBuilder master = new StringBuilder("#EXTM3U\n#EXT-X-VERSION:4\n");
        // Each rendition is one private object. HLS byte ranges avoid thousands of small uploads.
        int shortSide = Math.min(width, height);
        int level = 0;
        for (int target : new int[]{360, 720, shortSide}) {
            if (target > shortSide) {
                continue;
            }
            double ratio = (double) target / shortSide;
            int w = Math.max(2, (int) (width * ratio / 2) * 2);
            int h = Math.max(2, (int) (height * ratio / 2) * 2);
            int bitrate = target <= 360 ? 750 : target <= 720 ? 2200 : 4200;
            String name = "v" + level;
            List<String> args = new ArrayList<>(ENCODER);
            args.addAll(List.of("-threads", "2", "-i", "video.mp4", "-map", "0:v:0", "-map", "0:a:0?",
                    "-c:a", "copy"));
            if (target == shortSide) {
                args.addAll(List.of("-c:v", "copy"));
            } else {
                args.addAll(List.of("-vf", "scale=" + w + ":" + h, "-c:v", "libx264", "-preset", "veryfast",
                        "-threads", "2", "-b:v", bitrate + "k", "-maxrate", bitrate + "k", "-bufsize",
                        (bitrate * 2) + "k", "-force_key_frames", "expr:gte(t,n_forced*6)"));
            }
            args.addAll(List.of("-f", "hls", "-hls_time", "6", "-hls_playlist_type", "vod",
                    "-hls_flags", "single_file", "-hls_segment_filename", name + ".ts", name + ".m3u8"));
            run(dir, args, 1800, null);
            long size = Files.size(dir.resolve(name + ".ts"));
            if (size == 0 || size > MAX_OUTPUT * 2) {
                throw new IOException("视频分段大小超过限制");
            }
            master.append("#EXT-X-STREAM-INF:BANDWIDTH=").append((bitrate + 220) * 1000)
                    .append(",RESOLUTION=").append(w).append("x").append(h).append('\n').append(name).append(".m3u8\n");
            files.add(name + ".m3u8");
            files.add(name + ".ts");
            level++;
            progress.accept(45 + 12 * level);
            if (target == shortSide) {
                break;
            }
        }
        Files.writeString(dir.resolve("master.m3u8"), master);
        return files;
    }
}
