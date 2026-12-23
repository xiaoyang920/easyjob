package com.easyjob.media.storage;

import io.minio.BucketExistsArgs;
import io.minio.GetObjectArgs;
import io.minio.ListObjectsArgs;
import io.minio.MinioClient;
import io.minio.PutObjectArgs;
import io.minio.RemoveObjectArgs;
import io.minio.Result;
import io.minio.StatObjectArgs;
import io.minio.messages.Item;
import java.io.IOException;
import java.io.InputStream;
import java.util.concurrent.Callable;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Component;

@Component
@ConditionalOnProperty(name="media.storage", havingValue="minio")
public class MinioMediaStorage implements MediaStorage {
    private final MinioClient client;
    private final String bucket;

    public MinioMediaStorage(@Value("${media.minio.endpoint}") String endpoint,
                             @Value("${media.minio.access-key}") String accessKey,
                             @Value("${media.minio.secret-key}") String secretKey,
                             @Value("${media.minio.bucket}") String bucket) throws IOException {
        this.bucket = bucket;
        client = MinioClient.builder().endpoint(endpoint).credentials(accessKey, secretKey).build();
        if (!execute(() -> client.bucketExists(BucketExistsArgs.builder().bucket(bucket).build()))) {
            throw new IOException("请先创建媒体私有桶");
        }
    }

    private <T> T execute(Callable<T> operation) throws IOException {
        try {
            return operation.call();
        } catch (Exception failure) {
            throw new IOException("媒体对象存储不可用", failure);
        }
    }

    @Override
    public void put(String key, InputStream source, long size) throws IOException {
        execute(() -> client.putObject(PutObjectArgs.builder().bucket(bucket).object(key)
                .stream(source, size, -1).build()));
    }

    @Override
    public InputStream open(String key, long offset, long length) throws IOException {
        return execute(() -> client.getObject(GetObjectArgs.builder().bucket(bucket).object(key)
                .offset(offset).length(length).build()));
    }

    @Override
    public long size(String key) throws IOException {
        return execute(() -> client.statObject(StatObjectArgs.builder().bucket(bucket).object(key).build())).size();
    }

    @Override
    public void removeTree(String prefix) throws IOException {
        execute(() -> {
            ListObjectsArgs args = ListObjectsArgs.builder().bucket(bucket).prefix(prefix + "/").recursive(true).build();
            for (Result<Item> item : client.listObjects(args)) {
                client.removeObject(RemoveObjectArgs.builder().bucket(bucket).object(item.get().objectName()).build());
            }
            return null;
        });
    }
}
