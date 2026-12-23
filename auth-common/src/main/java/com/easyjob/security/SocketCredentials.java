package com.easyjob.security;

import java.util.Arrays;
import java.util.Base64;
import java.util.List;
import java.nio.charset.StandardCharsets;

public final class SocketCredentials {
    public static final String HEADER = "Sec-WebSocket-Protocol";
    public static final String PROTOCOL = "easyjob-v1";
    private static final String BEARER = "easyjob-bearer.";

    private SocketCredentials() {}

    public static boolean blogSocket(String path) {
        return "/ws/draft".equals(path) || "/ws/article".equals(path) || "/ws/chat".equals(path);
    }

    public static String bearer(List<String> protocols) {
        List<String> encoded = protocols.stream()
                .flatMap(line -> Arrays.stream(line.split(",")))
                .map(String::trim)
                .filter(protocol -> protocol.startsWith(BEARER))
                .map(protocol -> protocol.substring(BEARER.length()))
                .limit(2)
                .toList();
        if (encoded.isEmpty()) return null;
        if (encoded.size() != 1) return "";
        try {
            return new String(Base64.getUrlDecoder().decode(encoded.getFirst()), StandardCharsets.US_ASCII);
        } catch (IllegalArgumentException malformed) {
            return "";
        }
    }
}
