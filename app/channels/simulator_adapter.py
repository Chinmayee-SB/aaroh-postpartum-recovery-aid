"""Simulator channel: "delivering" a message means saving it; the simulator page
polls the Message table (HTMX) and shows new replies."""

from app.channels.base import Channel, OutgoingMessage, record_outgoing


class SimulatorChannel(Channel):
    name = "simulator"

    def send(self, msg: OutgoingMessage) -> None:
        record_outgoing(msg, channel=self.name)
