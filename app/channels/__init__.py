from app.channels.base import Channel


def get_channel(name: str) -> Channel:
    """Return the adapter that replies go out on (the one the message came in on)."""
    if name == "simulator":
        from app.channels.simulator_adapter import SimulatorChannel

        return SimulatorChannel()
    if name == "whatsapp":
        from app.channels.whatsapp import get_whatsapp_channel

        return get_whatsapp_channel()
    raise ValueError(f"Unknown channel: {name!r}")
