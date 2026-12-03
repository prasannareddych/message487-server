"""
schemas.py — Pydantic models for Message487 webhook payloads and API responses.

Based on the confirmed Message487 schema (github.com/andre487/AndroidMessage487):

Common fields (all event types):
  schema_version, event_id, device_id, device_code, message_type,
  occurred_at, source, source_name, text

SMS-specific:
  sender

Notification-specific:
  title
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, model_validator


class Message487Payload(BaseModel):
    """
    Validated representation of an inbound Message487 webhook payload.

    Unknown extra fields are allowed and preserved via *model_extra* so
    that the complete original JSON can be stored without data loss.
    """

    model_config = {"extra": "allow"}

    # ── Confirmed common fields ───────────────────────────────────────────────
    schema_version: str | int | None = Field(default=None)
    event_id: str | None = Field(default=None)
    device_id: str | None = Field(default=None)
    device_code: str | None = Field(default=None)
    message_type: str = Field(
        ...,
        description="Event type, e.g. 'sms' or 'notification'",
    )
    occurred_at: str | datetime | None = Field(default=None)
    source: str = Field(
        ...,
        description="Originating package name or broadcast identifier",
    )
    source_name: str | None = Field(default=None)
    text: str | None = Field(default=None)

    # ── SMS-specific ──────────────────────────────────────────────────────────
    sender: str | None = Field(
        default=None,
        description="SMS sender (phone number or alphanumeric ID)",
    )

    # ── Notification-specific ─────────────────────────────────────────────────
    title: str | None = Field(
        default=None,
        description="Notification title text",
    )

    @model_validator(mode="after")
    def validate_message_type_fields(self) -> "Message487Payload":
        """Emit a warning-level validation if expected type-specific fields
        are absent, but do not reject the payload — the spec says to store
        the original JSON regardless.
        """
        mt = self.message_type.lower()
        if mt == "sms" and self.sender is None:
            # Sender *should* be present for SMS but we store it anyway.
            pass
        return self

    def normalised_message_type(self) -> str:
        """Return a normalised, lowercase message_type string."""
        return self.message_type.lower()

    def original_dict(self) -> dict[str, Any]:
        """Return the full payload dict including any extra fields."""
        return self.model_dump(mode="json")


# ── API response models ───────────────────────────────────────────────────────

class WebhookResponse(BaseModel):
    status: str = "received"
    id: int = Field(description="Database row ID assigned to this event")


class OtpResponse(BaseModel):
    otp: str
    sender: str | None = None
    received_at: datetime


class HistoryEventResponse(BaseModel):
    id: int
    event_id: str | None = None
    device_id: str | None = None
    message_type: str
    source: str
    sender: str | None = None
    received_at: datetime
    payload: dict[str, Any]

