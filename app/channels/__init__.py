from app.channels.base import Channel


def get_channel(name: str) -> Channel:
    """Return the adapter that replies go out on (the one the message came in on)."""
    if name == "simulator":
        from app.channels.simulator_adapter import SimulatorChannel

        return SimulatorChannel()
    # "whatsapp" (Twilio) arrives in Phase 6.
    raise ValueError(f"Unknown channel: {name!r}")
