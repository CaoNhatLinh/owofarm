import asyncio
import unittest
from unittest.mock import patch

from core.cogs.weapons import Weapons, _Pending
from test_weapons_runtime import make_bot, message
from utils import bot_control


def zoo_text(owner):
    return f"🌿 🌱 🌳** {owner}'s zoo! **🌳 🌿 🌱\n:dog2:¹\n**Zoo Points: __1__**"


class ZooResponseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.object(bot_control, "get_settings", return_value=dict(bot_control.DEFAULTS)))
        self.bot = make_bot()
        self.bot.user.name = self.bot.user.display_name = self.bot.username = "kamlingg_"
        self.bot.get_nick = lambda _: "kamlingg_"
        self.cog = Weapons(self.bot)

    async def test_source_style_decorated_zoo_completes_request(self):
        good = message(zoo_text("kamlingg_"), message_id=101)

        async def dispatch(payload):
            self.assertEqual(payload["cmd_name"], "zoo")
            await self.cog.on_message(message("owo zoo", author=42, message_id=100))
            await self.cog.on_message(good)

        self.bot.ch.put_queue.side_effect = dispatch
        result = await self.cog._request_response("zoo", "zoo")
        self.assertIs(result[0], good)
        self.assertIsNone(self.cog._pending)
        self.bot.log.assert_not_awaited()

    async def test_foreign_and_similar_zoo_owners_are_rejected(self):
        for name in ("other_user", "kamlingg", "kamlingg__", "prefixkamlingg_"):
            with self.subTest(name=name):
                future = asyncio.get_running_loop().create_future()
                self.cog._pending = _Pending("zoo", future, sent_id=100)
                await self.cog.on_message(message(zoo_text(name) + "\nkamlingg_", message_id=101))
                self.assertFalse(future.done())
                future.cancel()

    async def test_escaped_underscore_matches_the_exact_owner(self):
        future = asyncio.get_running_loop().create_future()
        self.cog._pending = _Pending("zoo", future, sent_id=100)
        await self.cog.on_message(message(zoo_text(r"kamlingg\_"), message_id=101))
        self.assertTrue(future.done())

    async def test_unrecognized_escape_does_not_change_the_owner(self):
        future = asyncio.get_running_loop().create_future()
        self.cog._pending = _Pending("zoo", future, sent_id=100)
        await self.cog.on_message(message(zoo_text(r"kamlingg\q_"), message_id=101))
        self.assertFalse(future.done())
        future.cancel()

    async def test_zoo_response_still_requires_correct_channel_author_and_new_message(self):
        future = asyncio.get_running_loop().create_future()
        self.cog._pending = _Pending("zoo", future, sent_id=100)
        text = zoo_text("kamlingg_")
        for bad in (
            message(text, channel=98, message_id=101),
            message(text, author=407, message_id=102),
            message(text, message_id=99),
        ):
            await self.cog.on_message(bad)
            self.assertFalse(future.done())
        good = message(text, message_id=103)
        await self.cog.on_message(good)
        self.assertIs(future.result()[0], good)

    async def test_zoo_is_not_accepted_before_our_command_is_observed(self):
        future = asyncio.get_running_loop().create_future()
        self.cog._pending = _Pending("zoo", future, command="owo zoo")
        await self.cog.on_message(message(zoo_text("kamlingg_"), message_id=101))
        self.assertFalse(future.done())
        future.cancel()

    async def test_unknown_header_decoration_is_not_stripped(self):
        future = asyncio.get_running_loop().create_future()
        self.cog._pending = _Pending("zoo", future, sent_id=100)
        text = zoo_text("kamlingg_").replace("🌿 🌱 🌳", "🌿 🌱 🌴", 1)
        await self.cog.on_message(message(text, message_id=101))
        self.assertFalse(future.done())
        future.cancel()


if __name__ == "__main__":
    unittest.main()
