package com.easyjob.constants;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.ObjectNode;

import java.text.Normalizer;
import java.util.Locale;
import java.util.regex.Pattern;

public final class ArticleTitlePinyinSchema {
    public static final String FULL = "titlePinyin";
    public static final String INITIALS = "titlePinyinInitials";
    public static final String VERSION_FIELD = "titlePinyinVersion";
    public static final int VERSION = 1;
    public static final int MAX_LENGTH = 1024;

    public static final String MAPPING = """
            {"properties":{
              "%s":{"type":"keyword","ignore_above":%d},
              "%s":{"type":"keyword","ignore_above":%d},
              "%s":{"type":"byte"}
            }}
            """.formatted(FULL, MAX_LENGTH, INITIALS, MAX_LENGTH, VERSION_FIELD);

    private static final Pattern MARKS = Pattern.compile("\\p{M}+");
    private static final Pattern SEPARATORS = Pattern.compile("[\\p{Z}\\s'’]+");
    private static final ObjectMapper JSON = new ObjectMapper();

    private ArticleTitlePinyinSchema() {}

    public static String normalize(String input) {
        String decomposed = Normalizer.normalize(input, Normalizer.Form.NFKD).toLowerCase(Locale.ROOT);
        String unaccented = MARKS.matcher(decomposed.replace("u\u0308", "v")).replaceAll("");
        return SEPARATORS.matcher(unaccented).replaceAll("");
    }

    public static String addMapping(String existing) {
        try {
            ObjectNode mapping = (ObjectNode) JSON.readTree(existing);
            mapping.withObject("properties").setAll((ObjectNode) JSON.readTree(MAPPING).path("properties"));
            return JSON.writeValueAsString(mapping);
        } catch (Exception error) {
            throw new IllegalStateException("Invalid article pinyin mapping", error);
        }
    }
}
