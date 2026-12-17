"""Account contracts. Personal data kept: e-mail, optional display name, password hash."""

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,189}\.[a-z]{2,24}$", re.IGNORECASE)
CONTROL = re.compile(r"[\x00-\x1f\x7f​-‏‪-‮⁦-⁩]")


def normalise_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 254 or not EMAIL.match(email):
        raise ValueError("Adresse e-mail invalide.")
    return email


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128)
    remember: bool = Field(default=False, description="Rester connecté 30 jours sur cet appareil")

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        return normalise_email(value)


class SignUp(Credentials):
    name: str | None = Field(default=None, max_length=80)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        name = " ".join(CONTROL.sub("", value).split())
        return name or None


class User(BaseModel):
    id: str
    email: str
    name: str | None = None
    created_at: datetime


class Me(BaseModel):
    user: User
    cv_id: str | None = Field(description="The account's current CV, None before the first upload")


class AccountDeletion(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class PersonalToken(BaseModel):
    token: str = Field(description="Shown once: give it to an MCP host as CAREERMATCH_TOKEN")
    expires_at: datetime


class Application(BaseModel):
    """An offer the candidate applied to (« J'ai postulé »): public offer details only."""

    key: str = Field(min_length=1, max_length=600)
    source: Literal["pfebooks", "keejob", "linkedin", "document"]
    url: str | None = Field(default=None, max_length=600)
    title: str = Field(min_length=1, max_length=300)
    company: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    logo: str | None = Field(default=None, max_length=600)
    score: int | None = Field(default=None, ge=0, le=100)
    verdict: str | None = Field(default=None, max_length=40)
    applied: int = Field(ge=0, description="Milliseconds since epoch, set by the server")


class DismissedOffer(BaseModel):
    """An offer the candidate removed from the search (« Ne plus afficher »): never shown
    again by any later search of this account, until restored. Public offer details only."""

    key: str = Field(min_length=1, max_length=600)
    source: Literal["pfebooks", "keejob", "linkedin"]
    url: str | None = Field(default=None, max_length=600)
    title: str = Field(min_length=1, max_length=300)
    company: str | None = Field(default=None, max_length=200)
    dismissed: int = Field(
        default=0, ge=0, description="Milliseconds since epoch, set by the server"
    )


class ImportedOffer(BaseModel):
    """An offer sent from LinkedIn with the one-click bookmarklet."""

    id: str = Field(min_length=1, max_length=64)
    url: str | None = Field(default=None, max_length=500)
    title: str | None = Field(default=None, max_length=200)
    company: str | None = Field(default=None, max_length=120)
    text: str = Field(min_length=40, max_length=20_000)
    received: int = Field(ge=0)


ItemKind = Literal["applied", "imported"]
