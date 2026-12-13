import json
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from core.cogs.gems import Gems, gem_tiers
from utils import bot_control, gem_control
from utils.config_models.settings import Gems as GemsSettings


ACCOUNT_A = "100000000000000001"
ACCOUNT_B = "100000000000000002"


def legacy_settings():
    return NS(
        tiers={tier: tier not in {"mythical", "legendary", "fabled"} for tier in gem_tiers},
        gemsToUse=dict(huntGem=True, empoweredGem=True, luckyGem=True, specialGem=True),
        dynamicSpecialGem=False, disableHuntIfNoGems=False,
    )


def make_bot(settings=None, account_id=None):
    bot = NS(
        settings_dict=NS(autoUse=NS(gems=settings or legacy_settings())),
        alias={name: {"normal": name} for name in ("use", "inv")},
        ch=NS(put_queue=AsyncMock(return_value=True)), stats=NS(no_gem=False),
        user=NS(id=42, name="Player", display_name="Player"),
        get_nick=lambda _: "Player", channel_id=99, owo_bot_id=408,
        ongoing_owobot_event=True, hunt_disabled=False, log=AsyncMock(),
    )
    if account_id is not None:
        bot._dashboard_account_id = account_id
    return bot


class GemTierPolicyTests(unittest.TestCase):
    def setUp(self):
        self.bot = make_bot()
        self.cog = Gems(self.bot)
        self.stock = {tier: dict.fromkeys(ids, 0) for tier, ids in gem_tiers.items()}

    def fill(self, tier, count=2):
        self.stock[tier] = dict.fromkeys(gem_tiers[tier], count)

    def choose(self, order="low_to_high", cap="none", occupied=()):
        config = {**bot_control.DEFAULTS, "gemOrder": order, "gemSkipAtOrAbove": cap}
        with patch.object(bot_control, "get_settings", return_value=config):
            return self.cog.find_gems_to_use(self.stock, occupied)

    def test_none_cap_uses_only_legendary_and_fabled_stock_for_every_enabled_type(self):
        self.stock["legendary"].update({"056": 2, "077": 3})
        self.stock["fabled"].update({"071": 4, "085": 5})
        self.assertEqual(self.choose(), ["056", "071", "077", "085"])
        self.assertEqual(self.choose("high_to_low"), ["056", "071", "077", "085"])

    def test_high_to_low_picks_fabled_even_when_legacy_high_tiers_are_false(self):
        self.fill("common")
        self.fill("legendary")
        self.fill("fabled")
        self.assertEqual(self.choose("high_to_low"), gem_tiers["fabled"])

    def test_low_to_high_falls_back_to_legendary_when_lower_stock_is_empty(self):
        self.fill("legendary")
        self.fill("fabled")
        self.assertEqual(self.choose("low_to_high"), gem_tiers["legendary"])
        self.stock["legendary"]["077"] = 0
        self.assertEqual(self.choose("low_to_high"), ["056", "070", "078", "084"])

    def test_mythical_stock_is_also_available_with_explicit_none_cap(self):
        self.fill("mythical")
        self.assertFalse(self.bot.settings_dict.autoUse.gems.tiers["mythical"])
        self.assertEqual(self.choose(), gem_tiers["mythical"])

    def test_fabled_cap_allows_legendary_and_blocks_fabled_in_both_orders(self):
        self.fill("legendary")
        self.fill("fabled")
        for order in ("low_to_high", "high_to_low"):
            with self.subTest(order=order):
                self.assertEqual(self.choose(order, "fabled"), gem_tiers["legendary"])

    def test_legendary_cap_blocks_legendary_and_fabled_regardless_of_legacy_flags(self):
        self.fill("legendary")
        self.fill("fabled")
        for legacy_enabled in (False, True):
            self.bot.settings_dict.autoUse.gems.tiers.update(
                mythical=legacy_enabled, legendary=legacy_enabled, fabled=legacy_enabled,
            )
            for order in ("low_to_high", "high_to_low"):
                with self.subTest(legacy_enabled=legacy_enabled, order=order):
                    self.assertIsNone(self.choose(order, "legendary"))
        self.fill("mythical")
        self.bot.settings_dict.autoUse.gems.tiers["mythical"] = False
        self.assertEqual(self.choose("high_to_low", "legendary"), gem_tiers["mythical"])

    def test_type_switches_active_slots_and_dynamic_special_rule_are_preserved(self):
        self.fill("fabled")
        settings = self.bot.settings_dict.autoUse.gems
        settings.gemsToUse["empoweredGem"] = False
        self.assertEqual(self.choose("high_to_low", occupied={"huntGem"}), ["078", "085"])
        settings.dynamicSpecialGem = True
        self.bot.ongoing_owobot_event = False
        self.assertEqual(self.choose("high_to_low", occupied={"huntGem"}), ["078"])

    def test_selection_does_not_mutate_stock_or_legacy_configuration(self):
        self.fill("legendary")
        self.fill("fabled")
        stock_before = deepcopy(self.stock)
        tiers_before = deepcopy(self.bot.settings_dict.autoUse.gems.tiers)
        self.assertEqual(self.choose("high_to_low"), gem_tiers["fabled"])
        self.assertEqual(self.choose("low_to_high"), gem_tiers["legendary"])
        self.assertEqual(self.stock, stock_before)
        self.assertEqual(self.bot.settings_dict.autoUse.gems.tiers, tiers_before)

    def test_partial_legacy_configuration_without_dashboard_cap_retains_tier_filter(self):
        self.fill("common")
        self.fill("legendary")
        self.fill("fabled")
        with patch.object(bot_control, "get_settings", return_value={"gemOrder": "high_to_low"}):
            self.assertEqual(self.cog.find_gems_to_use(self.stock), gem_tiers["common"])

    def test_shared_none_cap_and_account_fabled_override_select_independently(self):
        self.fill("legendary")
        self.fill("fabled")
        shared = {**bot_control.DEFAULTS, "gemOrder": "high_to_low", "gemSkipAtOrAbove": "none"}
        overrides = {ACCOUNT_A: {"gemSkipAtOrAbove": "fabled"}}
        account_a = make_bot(account_id=ACCOUNT_A)
        account_b = make_bot(account_id=ACCOUNT_B)
        with patch.object(bot_control, "_settings", shared), patch.object(bot_control, "_account_settings", overrides):
            self.assertEqual(Gems(account_a).find_gems_to_use(self.stock), gem_tiers["legendary"])
            self.assertEqual(Gems(account_b).find_gems_to_use(self.stock), gem_tiers["fabled"])
            self.assertFalse(gem_control.command_allowed("ouse 57 71 78 85", "o", {}, account_a))
            self.assertTrue(gem_control.command_allowed("ouse 56 70 77 84", "o", {}, account_a))
            self.assertTrue(gem_control.command_allowed("ouse 57 71 78 85", "o", {}, account_b))


class GemTierRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_hunt_inventory_flow_equips_high_stock_with_actual_legacy_settings_model(self):
        path = Path(__file__).resolve().parents[1] / "config" / "examples" / "settings.json"
        legacy = json.loads(path.read_text(encoding="utf-8"))["autoUse"]["gems"]
        settings = GemsSettings(legacy)
        self.assertEqual({tier: settings.tiers[tier] for tier in ("mythical", "legendary", "fabled")},
                         {"mythical": False, "legendary": False, "fabled": False})
        bot = make_bot(settings=settings)
        cog = Gems(bot)

        async def message(message_id, content):
            await cog.on_message(NS(id=message_id, content=content, channel=NS(id=99), author=NS(id=408)))

        config = {**bot_control.DEFAULTS, "gemOrder": "low_to_high", "gemSkipAtOrAbove": "none"}
        with patch.object(bot_control, "get_settings", return_value=config):
            await message(100, "Player spent 5 cowoncy and caught a fox")
            bot.ch.put_queue.assert_awaited_once_with(cog.inv_cmd, priority=True, wait=False)
            self.assertTrue(cog.inventory_check)
            await message(101, "**====== Player's Inventory ======**\n"
                              "`056`<:lgem1:11>² `071`<:fgem3:12>² `077`<:lgem4:13>² `085`<:fstar:14>²")
        self.assertEqual(bot.ch.put_queue.await_count, 2)
        queued = bot.ch.put_queue.await_args.args[0]
        self.assertEqual(queued["id"], "gems")
        self.assertEqual(queued["cmd_arguments"], "56 71 77 85")
        self.assertFalse(queued["checks"])
        self.assertFalse(cog.inventory_check)
        self.assertEqual(cog.pending_use_ids, ("056", "071", "077", "085"))
        for tier, gem_id in (("legendary", "056"), ("fabled", "071"), ("legendary", "077"), ("fabled", "085")):
            self.assertEqual(cog.available_gems[tier][gem_id], 2)
        self.assertFalse(bot.stats.no_gem)
        self.assertFalse(bot.hunt_disabled)
        bot.log.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
