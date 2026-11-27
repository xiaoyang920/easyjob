package com.easyjob.index;

import com.easyjob.constants.ArticleTitlePinyinSchema;
import com.github.houbb.pinyin.constant.enums.PinyinStyleEnum;
import com.github.houbb.pinyin.util.PinyinHelper;

import java.text.Normalizer;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Pattern;

record ArticleTitlePinyin(List<String> full, List<String> initials) {
    private static final Pattern PARTS = Pattern.compile("\\p{IsHan}+|[a-z0-9]+");
    private static final Pattern SYLLABLE = Pattern.compile("[a-z]+");

    static ArticleTitlePinyin fromTitle(String title) {
        if (title == null || title.isBlank()) {
            return new ArticleTitlePinyin(List.of(), List.of());
        }
        Set<String> full = new LinkedHashSet<>();
        Set<String> initials = new LinkedHashSet<>();
        StringBuilder wholeFull = new StringBuilder();
        StringBuilder wholeInitials = new StringBuilder();

        var parts = PARTS.matcher(Normalizer.normalize(title, Normalizer.Form.NFKC).toLowerCase(Locale.ROOT));
        while (parts.find()) {
            String part = parts.group();
            if (Character.UnicodeScript.of(part.codePointAt(0)) != Character.UnicodeScript.HAN) {
                wholeFull.append(part);
                wholeInitials.append(part);
                continue;
            }
            StringBuilder partFull = new StringBuilder();
            StringBuilder partInitials = new StringBuilder();
            for (String syllable : PinyinHelper.toPinyin(part, PinyinStyleEnum.NORMAL, " ").split(" ")) {
                String normalized = ArticleTitlePinyinSchema.normalize(syllable);
                if (SYLLABLE.matcher(normalized).matches()) {
                    partFull.append(normalized);
                    partInitials.append(normalized.charAt(0));
                }
            }
            add(full, partFull);
            add(initials, partInitials);
            wholeFull.append(partFull);
            wholeInitials.append(partInitials);
        }
        if (!full.isEmpty()) {
            add(full, wholeFull);
            add(initials, wholeInitials);
        }
        return new ArticleTitlePinyin(List.copyOf(full), List.copyOf(initials));
    }

    private static void add(Set<String> terms, StringBuilder term) {
        if (!term.isEmpty() && term.length() <= ArticleTitlePinyinSchema.MAX_LENGTH) {
            terms.add(term.toString());
        }
    }
}
