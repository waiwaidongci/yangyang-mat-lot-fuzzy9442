from pydantic import BaseModel, ConfigDict, Field


class ReadbackBatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(min_length=1, max_length=256)
    lot_fingerprint: str | None = Field(default=None, min_length=64, max_length=64,
                                        pattern=r"^[0-9a-f]{64}$")
