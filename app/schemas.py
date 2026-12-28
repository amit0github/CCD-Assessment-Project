"""Credential inputs and password-free API responses."""

from typing import Annotated
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    SecretStr,
    StringConstraints,
    field_validator,
)

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Username = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]


class CredentialMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Label
    username: Username
    url: HttpUrl | None = None
    category: Label | None = None

    @field_validator("url")
    @classmethod
    def reject_embedded_credentials(cls, url: HttpUrl | None) -> HttpUrl | None:
        if url and (url.username is not None or url.password is not None):
            raise ValueError("Use the separate username and password fields")
        return url


class CredentialCreate(CredentialMetadata):
    password: SecretStr = Field(min_length=1, max_length=4096)


class CredentialView(CredentialMetadata):
    id: UUID
    created_at: int
