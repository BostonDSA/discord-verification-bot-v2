import logging

import discord

log = logging.getLogger(__name__)


async def post(client: discord.Client, channel_id: str, text: str):
    # never raises, so a bad channel can't break /verify
    if not channel_id:
        return
    try:
        channel = client.get_channel(int(channel_id)) or await client.fetch_channel(int(channel_id))
        # no pings
        await channel.send(text, allowed_mentions=discord.AllowedMentions.none())
    except Exception as e:
        log.warning(f"Could not post to the mod channel: {type(e).__name__}")


def who(user: discord.abc.User) -> str:
    # name too, in case they leave the server
    return f"{user.mention} (`{user.name}`)"


class BadCodeCounter:
    # wrong /confirm codes per person, so mods hear once instead of on every typo

    def __init__(self, alert_at: int = 3):
        self.alert_at = alert_at
        self._counts: dict[str, int] = {}

    def failed(self, discord_id: str) -> bool:
        self._counts[discord_id] = self._counts.get(discord_id, 0) + 1
        return self._counts[discord_id] == self.alert_at

    def reset(self, discord_id: str):
        self._counts.pop(discord_id, None)
