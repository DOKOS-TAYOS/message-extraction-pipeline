"""Bind a desktop import dialog to the service session it was opened against."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.desktop_service import DesktopService


@dataclass(frozen=True)
class ConnectedSession:
    thread: object
    address: str
    profile: str
    model: str

    @classmethod
    def capture(cls, service: "DesktopService") -> "ConnectedSession | None":
        if not service.ready or service.active_mode != "connected":
            return None
        return cls(
            service.thread,
            service.address,
            service.active_profile,
            service.active_model,
        )

    def matches(self, service: "DesktopService") -> bool:
        return (
            service.ready
            and service.active_mode == "connected"
            and service.thread is self.thread
            and service.address == self.address
            and service.active_profile == self.profile
            and service.active_model == self.model
        )
