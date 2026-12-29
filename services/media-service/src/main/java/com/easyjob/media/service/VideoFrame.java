package com.easyjob.media.service;

import com.easyjob.media.storage.MediaStorage;
import java.io.IOException;
import java.nio.charset.StandardCharsets;

/** Read one server-generated HLS byte range, never the entire MP4 for a viewer question. */
record VideoFrame(byte[] fragment, double start) {
    static VideoFrame read(MediaStorage storage, String prefix, double at) throws IOException {
        String key = prefix + "/v0.m3u8";
        long size = storage.size(key);
        if (size <= 0 || size > 256 * 1024) throw new IOException("Invalid playlist");
        String manifest;
        try (var in = storage.open(key, 0, size)) {
            manifest = new String(in.readNBytes((int) size), StandardCharsets.US_ASCII);
        }
        double time = 0, duration = 0;
        for (String line : manifest.lines().toList()) {
            if (line.startsWith("#EXTINF:")) {
                duration = Double.parseDouble(line.substring(8).split(",", 2)[0]);
            } else if (line.startsWith("#EXT-X-BYTERANGE:")) {
                if (at < time + duration) {
                    String[] range = line.substring("#EXT-X-BYTERANGE:".length()).split("@");
                    if (range.length != 2) throw new IOException("Missing offset");
                    int length = Integer.parseInt(range[0]);
                    long offset = Long.parseLong(range[1]);
                    if (length < 1 || length > 4 * 1024 * 1024 || offset < 0) throw new IOException("Invalid range");
                    try (var in = storage.open(prefix + "/v0.ts", offset, length)) {
                        return new VideoFrame(in.readNBytes(length), time);
                    }
                }
                time += duration;
                duration = 0;
            }
        }
        throw new IOException("No frame at this time");
    }
}
