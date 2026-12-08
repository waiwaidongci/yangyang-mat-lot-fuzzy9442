"""Input contract for 运动地垫底纹分级."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.domain.sampling import DEFAULT_POLICY, POLICIES


SLUG = 'yangyang-mat-lot-fuzzy'
TITLE = '运动地垫底纹分级'
METHOD = '模糊 C 均值'
TEAM = '弈田体育地材厂两条覆纹线的来料实验室'
WORKFLOW = '每班从底纹卷材上裁片并在三个档位量摩擦、凸纹深度和压回量。原先把三读数换算成一个等级，双纹过渡片易碰到切线，返样又不能看见两种相邻等级的隶属差。'
DOWNSTREAM = '向裁片复核台交接有序纹组、次选等级和两组隶属度，过渡片可两档对照复测。'
RESOURCE = 'mat-underside-coupons'
SAMPLE_FILE = 'mat-grip-crossline-Q8.csv'
MIN_ROWS = 35


PRIMARY_OUTPUT = 'texture_grade'


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    dry_grip: float = Field(ge=0.05, le=2)
    wet_grip: float = Field(ge=0.02, le=1.6)
    relief_mm: float = Field(ge=0.03, le=5)
    recovery_pct: float = Field(ge=0, le=100)


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    fuzziness: float = Field(2, ge=1.4, le=2.8)
    # 校验样本抽取策略：representative_first（默认，三档保底代表）或 proportional（占比优先）。
    sampling_policy: Literal["representative_first", "proportional"] = DEFAULT_POLICY
    # 留空时按整批 20% 抽取（180 片 -> 36，与旧 holdout 规模一致）。
    validation_sample_size: int | None = Field(default=None, ge=3, le=180)

    def sampling_policy_value(self) -> str:
        return self.sampling_policy if self.sampling_policy in POLICIES else DEFAULT_POLICY


def normalize(rows):
    identifiers = {row["id"] for row in rows}
    if len(identifiers) != len(rows):
        raise ValueError("Observation IDs must be unique within a batch.")
    return rows
