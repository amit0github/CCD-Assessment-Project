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
    model_validator,
)

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Username = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
Password = Annotated[SecretStr, Field(min_length=1, max_length=4096)]


class CredentialFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: HttpUrl | None = None
    category: Label | None = None

    @field_validator("url")
    @classmethod
    def reject_embedded_credentials(cls, url: HttpUrl | None) -> HttpUrl | None:
        if url and (url.username is not None or url.password is not None):
            raise ValueError("Use the separate username and password fields")
        return url


class CredentialMetadata(CredentialFields):
    title: Label
    username: Username


class CredentialCreate(CredentialMetadata):
    password: Password


class CredentialUpdate(CredentialFields):
    title: Label | None = None
    username: Username | None = None
    password: Password | None = None

    @model_validator(mode="after")
    def validate_changes(self) -> "CredentialUpdate":
        if not self.model_fields_set:
            raise ValueError("Provide at least one field to update")
        for name in ("title", "username", "password"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError("Required fields cannot be cleared")
        return self


class CredentialView(CredentialMetadata):
    id: UUID
    created_at: int


class PasswordReveal(BaseModel):
    password: str


class CredentialSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(default="", max_length=256)
    category: Label | None = None
    limit: int = Field(default=50, ge=1, le=100, strict=True)
    offset: int = Field(default=0, ge=0, le=2**63 - 1, strict=True)


class DocumentMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str
    content_type: str
    size_bytes: int = Field(gt=0)


class StoredDocumentMetadata(DocumentMetadata):
    # Checkpoint 9 records predate the encrypted digest.
    content_digest: str | None = None


class DocumentView(DocumentMetadata):
    id: UUID
    created_at: int
