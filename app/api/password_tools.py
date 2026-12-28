from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from app.security.sessions import CurrentUser
from app.services.password_tools import (
    CHARACTER_SETS,
    STRENGTH_LABELS,
    estimate_strength,
    generate_password,
)

router = APIRouter(prefix="/api/v1/passwords", tags=["Password tools"])


class GenerationOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    length: int = Field(default=20, ge=8, le=72)
    lowercase: bool = True
    uppercase: bool = True
    digits: bool = True
    symbols: bool = True

    @model_validator(mode="after")
    def require_group(self) -> "GenerationOptions":
        if not any(getattr(self, name) for name in CHARACTER_SETS):
            raise ValueError("Enable at least one character group")
        return self


class GeneratedPassword(BaseModel):
    password: str


class StrengthInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: SecretStr = Field(min_length=1, max_length=72)


class StrengthResult(BaseModel):
    score: int = Field(ge=0, le=4)
    label: str


@router.post("/generate")
def generate(options: GenerationOptions, user: CurrentUser) -> GeneratedPassword:
    """Generate a password with at least one character from each selected group."""
    groups = [group for name, group in CHARACTER_SETS.items() if getattr(options, name)]
    return GeneratedPassword(password=generate_password(options.length, groups))


@router.post("/strength")
def strength(data: StrengthInput, user: CurrentUser) -> StrengthResult:
    """Estimate strength locally. Return a score and label without echoing the input."""
    score = estimate_strength(data.password.get_secret_value())
    return StrengthResult(score=score, label=STRENGTH_LABELS[score])
