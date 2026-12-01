import time
import threading
from app.config import settings

class SnowflakeGenerator:
    # 雪花算法 自定义46位时间戳 5位机器id 12位序列号
    def __init__(self,worker_id: int = 2):
        if not 0 <= worker_id <= 31:
            raise ValueError("AGENT_SNOWFLAKE_WORKER_ID must be between 0 and 31")
        self._worker_id = worker_id
        self._sequence = 0
        self._last_ts = -1
        self._lock = threading.Lock()
        self._epoch = 1609459200000
    def next_id(self)->int:
        with self._lock:
            ts = max(time.time_ns() // 1_000_000, self._last_ts)
            if ts == self._last_ts:
                self._sequence = (self._sequence + 1) & 0xFFF
                if self._sequence == 0:
                    ts += 1
            else:
                self._sequence = 0
            self._last_ts = ts
            return ((ts - self._epoch) << 17) | (self._worker_id << 12) | self._sequence

snowflake = SnowflakeGenerator(settings.AGENT_SNOWFLAKE_WORKER_ID)
