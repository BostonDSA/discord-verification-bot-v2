import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock

import mod_alerts


class BadCodeCounterTests(unittest.TestCase):
    def test_alerts_once_on_third_try(self):
        c = mod_alerts.BadCodeCounter(alert_at=3)
        self.assertEqual([False, False, True, False, False], [c.failed("1") for _ in range(5)])

    def test_people_are_counted_separately(self):
        c = mod_alerts.BadCodeCounter(alert_at=2)
        c.failed("1")
        self.assertFalse(c.failed("2"))
        self.assertTrue(c.failed("1"))

    def test_reset_after_success(self):
        c = mod_alerts.BadCodeCounter(alert_at=2)
        c.failed("1")
        c.reset("1")
        self.assertFalse(c.failed("1"))


class PostTests(unittest.TestCase):
    def test_no_channel_set_does_nothing(self):
        client = MagicMock()
        asyncio.run(mod_alerts.post(client, "", "hi"))
        client.get_channel.assert_not_called()

    def test_posts_without_pinging(self):
        channel = MagicMock()
        channel.send = AsyncMock()
        client = MagicMock()
        client.get_channel.return_value = channel
        asyncio.run(mod_alerts.post(client, "123", "hi"))
        client.get_channel.assert_called_once_with(123)
        self.assertFalse(channel.send.call_args.kwargs["allowed_mentions"].users)

    def test_a_broken_channel_never_raises(self):
        client = MagicMock()
        client.get_channel.return_value = None
        client.fetch_channel = AsyncMock(side_effect=RuntimeError("no access"))
        asyncio.run(mod_alerts.post(client, "123", "hi"))  # must not raise


if __name__ == "__main__":
    unittest.main()
