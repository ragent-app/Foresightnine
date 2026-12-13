"""Evidence-backed operating observations. They do not issue investment ratings."""
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class OperatingComponent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    key: str = Field(min_length=1)
    label: str = Field(min_length=1)
    value: str = Field(min_length=1, max_length=100)
    unit: str = Field(min_length=1)
    formula: str = Field(min_length=1)
    sources: list[str] = Field(min_length=1)

    @field_validator("value")
    @classmethod
    def finite(cls, value: str) -> str:
        try:
            if Decimal(value).is_finite():
                return value
        except InvalidOperation:
            pass
        raise ValueError("Expected a finite decimal")

    @field_validator("sources")
    @classmethod
    def locators(cls, values: list[str]) -> list[str]:
        if any(not v.strip() for v in values):
            raise ValueError("Missing component source")
        return list(dict.fromkeys(values))


class OperatingReview(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    method: Literal["corporate_cash_v1", "bank_capital_v1"]
    period_end: str
    prior_period_end: str | None = None
    status: Literal["observed", "partial", "unavailable"]
    interpretation: Literal["temporary", "persistent", "mixed", "unresolved",
                            "capital_constraint", "capital_headroom"] = "unresolved"
    summary: str = Field(min_length=1)
    components: list[OperatingComponent] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    alternatives: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    watch: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_scope(self) -> "OperatingReview":
        end = date.fromisoformat(self.period_end)
        if self.prior_period_end is not None and date.fromisoformat(self.prior_period_end) >= end:
            raise ValueError("Prior period must precede current period")
        if len({component.key for component in self.components}) != len(self.components):
            raise ValueError("Duplicate component")
        if self.interpretation != "unresolved":
            if self.interpretation.startswith("capital_") != (self.method == "bank_capital_v1"):
                raise ValueError("Explanation incompatible with operating method")
            if self.status == "unavailable" or not self.components:
                raise ValueError("Unsubstantiated operating explanation")
        return self


class OperatingExpectation(BaseModel):
    """Falsifiable next-filing test, stored at origin. No investment outcome is inferred."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    origin_version_id: str
    registered_at: str
    origin_period_end: str
    method: Literal["corporate_cash_v1", "bank_capital_v1"]
    metric: Literal["fcf_per_share_current", "cet1_buffer_bps"]
    unit: Literal["USD/share", "bps"]
    origin_value: str
    sources: list[str]
    test: str
    deadline: Literal["next_comparable_periodic_disclosure"] = "next_comparable_periodic_disclosure"


def expectation_for(review: OperatingReview | None, version: str, registered_at: str) -> OperatingExpectation | None:
    if not review or review.status == "unavailable":
        return None
    corporate = review.method == "corporate_cash_v1"
    if corporate and review.status != "observed":
        return None
    key = "fcf_per_share_current" if corporate else "cet1_buffer_bps"
    unit = "USD/share" if corporate else "bps"
    item = next((p for p in review.components if p.key == key and p.unit == unit), None)
    if not item:
        return None
    return OperatingExpectation(
        origin_version_id=version, registered_at=registered_at, origin_period_end=review.period_end,
        method=review.method, metric=key, unit=unit, origin_value=item.value, sources=item.sources,
        test=("下次可比定期披露若每股自由现金流低于本期，复核现金转换和股数口径。"
              if corporate else "下次可比定期披露若资本缓冲低于本期，分开核对实际比率和适用要求。"),
    )
