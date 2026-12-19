package com.easyjob.agent.component;

import com.easyjob.mapper.UserActionMapper;
import com.easyjob.mapper.UserActionMapper.Change;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.amqp.core.MessagePostProcessor;
import org.springframework.amqp.rabbit.connection.CorrelationData;
import org.springframework.amqp.rabbit.core.RabbitTemplate;

import static org.mockito.Mockito.*;

class FavoriteCacheRelayTests {
    private final Change change = new Change(7L, 42L);
    private final UserActionMapper store = mock(UserActionMapper.class);
    private final RabbitTemplate rabbit = mock(RabbitTemplate.class);
    private final FavoriteCacheRelay relay = new FavoriteCacheRelay(store, rabbit);

    @Test void competingPublisherCannotDeliverWithoutClaim() {
        when(store.pendingFavorites()).thenReturn(List.of(change));
        relay.relay();
        verify(store, never()).confirmFavorites(any());
        verify(rabbit).setMandatory(true);
        verifyNoMoreInteractions(rabbit);
    }

    @ParameterizedTest @ValueSource(booleans={true, false})
    void onlyConfirmedMessagesClearTheMatchingRevision(boolean ack) {
        when(store.pendingFavorites()).thenReturn(List.of(change));
        when(store.claimFavorites(change)).thenReturn(1);
        doAnswer(call -> {
            CorrelationData receipt = call.getArgument(4);
            receipt.getFuture().complete(new CorrelationData.Confirm(ack, null));
            return null;
        }).when(rabbit).convertAndSend(eq(""), eq(FavoriteCacheRelay.QUEUE),
            eq(Map.of("userId", 7L, "revision", 42L)), any(MessagePostProcessor.class), any(CorrelationData.class));
        relay.relay();
        verify(store, times(ack ? 1 : 0)).confirmFavorites(change);
    }
}
