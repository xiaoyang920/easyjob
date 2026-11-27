"""Gemini Developer API integration, imported only for an opted-in deployment."""
from contextlib import aclosing

from google.genai.errors import ClientError
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import GoogleRateLimitError

from app.services.traced_chat_model import (
    MODEL_RATE_LIMIT_MESSAGE, ModelRateLimitError, TracedChatModelMixin,
)


def _rate_limit(error):
    return isinstance(error, GoogleRateLimitError) or (
        isinstance(error, ClientError) and error.code == 429
    )


class TracedGemini(TracedChatModelMixin, ChatGoogleGenerativeAI):
    @property
    def traced_model_name(self):
        return self.model

    def _generate(self, *args, **kwargs):
        try:
            return super()._generate(*args, **kwargs)
        except (GoogleRateLimitError, ClientError) as error:
            if _rate_limit(error):
                raise ModelRateLimitError(MODEL_RATE_LIMIT_MESSAGE) from None
            raise

    async def _agenerate(self, *args, **kwargs):
        try:
            return await super()._agenerate(*args, **kwargs)
        except (GoogleRateLimitError, ClientError) as error:
            if _rate_limit(error):
                raise ModelRateLimitError(MODEL_RATE_LIMIT_MESSAGE) from None
            raise

    async def _astream(self, *args, **kwargs):
        try:
            async with aclosing(super()._astream(*args, **kwargs)) as stream:
                async for chunk in stream:
                    yield chunk
        except (GoogleRateLimitError, ClientError) as error:
            if _rate_limit(error):
                raise ModelRateLimitError(MODEL_RATE_LIMIT_MESSAGE) from None
            raise
