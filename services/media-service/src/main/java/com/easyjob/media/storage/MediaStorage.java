package com.easyjob.media.storage;

import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;

public interface MediaStorage {
    void put(String key, InputStream source, long size) throws IOException;
    InputStream open(String key, long offset, long length) throws IOException;
    long size(String key) throws IOException;
    void removeTree(String prefix) throws IOException;

    default void putFile(String key, Path file) throws IOException {
        try (InputStream source = Files.newInputStream(file)) {
            put(key, source, Files.size(file));
        }
    }
}
