from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from .events import group_name


class EventsConsumer(AsyncJsonWebsocketConsumer):
    """Pushes system samples, import progress and model changes. Accepts no commands."""

    async def connect(self):
        self.joined = []
        user = self.scope["user"]
        if not user.is_authenticated or user.must_change_password:
            await self.close(code=4401)
            return
        capabilities = await database_sync_to_async(lambda: user.capabilities)()
        self.joined = [f"user.{user.pk}", *(group_name(code) for code in capabilities)]
        for group in self.joined:
            await self.channel_layer.group_add(group, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        for group in self.joined:
            await self.channel_layer.group_discard(group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        return

    async def push(self, message):
        await self.send_json(message["event"])

    async def kick(self, message):
        await self.close(code=4403)
