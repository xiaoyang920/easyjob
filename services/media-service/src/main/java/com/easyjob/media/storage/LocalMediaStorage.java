package com.easyjob.media.storage;

import java.io.IOException;
import java.io.InputStream;
import java.nio.channels.Channels;
import java.nio.channels.FileChannel;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;
import org.springframework.util.FileSystemUtils;

@Component
@ConditionalOnProperty(name="media.storage", havingValue="local")
public class LocalMediaStorage implements MediaStorage {
    private final Path root;

    public LocalMediaStorage(@Value("${media.data}") Path data) throws IOException {
        root = Files.createDirectories(data.toAbsolutePath().normalize().resolve("objects"));
    }

    private Path path(String key) {
        Path file = root.resolve(key).normalize();
        if (file.equals(root) || !file.startsWith(root)) {
            throw new IllegalArgumentException("无效的对象路径");
        }
        return file;
    }

    @Override
    public void put(String key, InputStream source, long size) throws IOException {
        Path target = path(key);
        Files.createDirectories(target.getParent());
        Path temp = Files.createTempFile(target.getParent(), "part-", ".tmp");
        try {
            if (Files.copy(source, temp, StandardCopyOption.REPLACE_EXISTING) != size) {
                throw new IOException("写入长度不匹配");
            }
            try (FileChannel channel = FileChannel.open(temp, java.nio.file.StandardOpenOption.WRITE)) {
                channel.force(true);
            }
            Files.move(temp, target, StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
        } finally {
            Files.deleteIfExists(temp);
        }
    }

    @Override
    public InputStream open(String key, long offset, long length) throws IOException {
        FileChannel channel = FileChannel.open(path(key));
        try {
            channel.position(offset);
            return Channels.newInputStream(channel);
        } catch (IOException failure) {
            channel.close();
            throw failure;
        }
    }

    @Override
    public long size(String key) throws IOException {
        return Files.size(path(key));
    }

    @Override
    public void removeTree(String prefix) throws IOException {
        FileSystemUtils.deleteRecursively(path(prefix));
    }
}
