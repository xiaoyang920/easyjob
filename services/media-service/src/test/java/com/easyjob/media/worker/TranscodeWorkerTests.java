package com.easyjob.media.worker;

import com.easyjob.media.mapper.MediaMapper;
import com.easyjob.media.model.MediaItem;
import com.easyjob.media.storage.MediaStorage;
import java.io.IOException;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.amqp.rabbit.core.RabbitTemplate;

import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class TranscodeWorkerTests {
    private final MediaMapper mapper = mock(MediaMapper.class);
    private final MediaStorage storage = mock(MediaStorage.class);
    private final FfmpegTranscoder encoder = mock(FfmpegTranscoder.class);
    private final TranscodeWorker worker = new TranscodeWorker(mapper, storage, encoder, mock(RabbitTemplate.class), "test");
    private final String id = "a".repeat(32);

    @Test
    void encoderTimeoutPreservesPartsForRetry() throws Exception {
        MediaItem job = new MediaItem();
        job.id = id;
        job.hashJson = "[]";
        when(mapper.claim(eq(id), anyString())).thenReturn(1);
        when(mapper.job(eq(id), anyString())).thenReturn(job);
        when(encoder.transcode(any(), any())).thenThrow(new IOException("timeout"));
        worker.process(id);
        verify(mapper).fail(eq(id), anyString(), anyString(), eq(true), eq(false));
        verify(storage).removeTree(matches(id + "/[a-f0-9]{32}"));
        verifyNoMoreInteractions(storage);
    }

    @Test
    void renewedLeaseKeepsArtifactsAndExpiredLeaseCleansOnlyOldToken() throws Exception {
        MediaItem job = new MediaItem();
        job.id = id;
        job.jobToken = "b".repeat(32);
        when(mapper.expired()).thenReturn(List.of(job));
        when(mapper.fail(eq(id), eq(job.jobToken), anyString(), eq(true), eq(true))).thenReturn(0, 1);
        worker.dispatch();
        verifyNoInteractions(storage);
        worker.dispatch();
        verify(storage).removeTree(id + "/" + job.jobToken);
        verifyNoMoreInteractions(storage);
    }
}
