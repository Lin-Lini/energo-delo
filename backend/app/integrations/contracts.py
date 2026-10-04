from pydantic import BaseModel, ConfigDict, Field


class GuidanceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(max_length=80)
    title: str = Field(max_length=100)
    text: str = Field(max_length=800)


class GuidanceResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[GuidanceItem] = Field(max_length=3)
    kind: str
    version: str


class FinanceResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    total: str = Field(max_length=30)
    known_components: str = Field(max_length=30)
    exceeds_total: bool
    partial_components: bool
