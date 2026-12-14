"""Strict argument types shared by model calls and public query tools."""
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

# MySQL BIGINT and the Java/protobuf RPC contract use signed 64-bit IDs.
# Reject overflow while Main can still repair its decision, before any RPC.
BlogId = Annotated[int, Field(gt=0, le=2**63 - 1)]


class ToolArgs(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, strict=True)
