"""Lazy process-level clients reset when the Agent lifespan ends."""


class ClientPool:
    def __init__(self, create, close):
        self.create = create
        self.close = close
        self.client = None

    def get(self):
        if self.client is None:
            self.client = self.create()
        return self.client

    async def shutdown(self):
        client, self.client = self.client, None
        if client is not None:
            await getattr(client, self.close)()
