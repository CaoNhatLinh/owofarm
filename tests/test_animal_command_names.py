import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, call, patch

from core.cogs.weapons import Weapons
from test_weapons_runtime import PET_STATS, make_bot, message
from utils import bot_control
from utils.weapon_equipment import TeamSlot
from utils.weapon_strategy import (
    ANIMAL_RANKS,
    caught_team_animals,
    first_zoo_pet,
    plan_team_changes,
    team_animals,
    zoo_animals,
)


def roster(first, second=None, third=None):
    return "Player's team\n" + "\n".join(
        f"[{position}] {animal}\n{PET_STATS}" if animal else f"[{position}] none"
        for position, animal in enumerate((first, second, third), start=1)
    )


class AnimalCommandNameTests(unittest.TestCase):
    def test_unknown_static_and_animated_symbols_keep_bare_command_and_numeric_identity(self):
        for symbol in ("<:future_pet:987654321>", "<a:future_pet:987654321>"):
            with self.subTest(symbol=symbol):
                from_zoo = zoo_animals(f"Player's zoo!\n<:hidden:9> {symbol}²")[0]
                from_catch = caught_team_animals(f"Player spent 5 and caught <:hidden:9> {symbol}!")[0]
                from_team = team_animals(f"Your team: [1]{symbol}")[1]
                for animal in (from_zoo, from_catch, from_team):
                    self.assertEqual(animal.key, "987654321")
                    self.assertEqual(animal.command, "future_pet")
                    self.assertNotIn(":", animal.command)
                self.assertEqual(from_zoo.rank, ANIMAL_RANKS["hidden"])
                self.assertEqual(from_catch.rank, ANIMAL_RANKS["hidden"])

    def test_same_emoji_id_keeps_identity_when_symbol_name_or_animation_changes(self):
        original = zoo_animals("<:hidden:9> <:futurepet:987654321>²")[0]
        renamed = team_animals("Your team: [1]<a:renamedpet:987654321>")[1]
        caught = caught_team_animals("You found: <a:renamedpet:987654321>!")[0]
        self.assertEqual({animal.key for animal in (original, renamed, caught)}, {"987654321"})
        self.assertEqual([animal.command for animal in (original, renamed, caught)],
                         ["futurepet", "renamedpet", "renamedpet"])

    def test_all_fifty_catalog_animals_generate_colon_free_commands_in_every_parser(self):
        path = Path(__file__).resolve().parents[1] / "utils" / "data" / "emojis.json"
        catalog = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(catalog), 50)
        for symbol, data in catalog.items():
            with self.subTest(symbol=symbol):
                parsed = (
                    zoo_animals(f"Player's zoo!\n{symbol}²")[0],
                    caught_team_animals(f"You found: {symbol}!")[0],
                    team_animals(f"Your team: [1]{symbol}")[1],
                )
                for animal in parsed:
                    self.assertEqual(animal.command, data["name"])
                    self.assertEqual(animal.key, data["name"])
                    self.assertNotIn(":", animal.command)

    def test_unicode_and_known_colon_aliases_still_normalize_to_species(self):
        for symbol, name in (("🐕", "dog"), (":dog2:", "dog"), ("🐈", "cat"), (":cow2:", "cow")):
            with self.subTest(symbol=symbol):
                self.assertEqual(zoo_animals(symbol + "²")[0].command, name)
                self.assertEqual(caught_team_animals("You found: " + symbol + "!")[0].command, name)
                self.assertEqual(team_animals("Your team: [1]" + symbol)[1].command, name)

    def test_team_zoo_and_catch_identity_prevents_duplicate_team_assignment(self):
        stock = zoo_animals("<:hidden:9> <:futurepet:987654321>²")
        members = team_animals("Your team: [1]<a:futurepet:987654321> [2]none [3]none")
        caught = caught_team_animals("You found: <:hidden:9> <a:futurepet:987654321>!")
        unique = {animal.key: animal for animal in (*stock, *caught)}
        self.assertEqual(len(unique), 1)
        self.assertEqual(members[1].key, stock[0].key)
        slots = [TeamSlot(1, True, None), TeamSlot(2, False, None), TeamSlot(3, False, None)]
        self.assertEqual(plan_team_changes(slots, members, unique.values()), [])

    def test_first_zoo_pet_returns_bare_name_and_ignores_zero_stock(self):
        self.assertEqual(first_zoo_pet(
            "Player's zoo!\n<:hidden:9> <:empty_pet:987654320>⁰ <a:future_pet:987654321>²",
        ), "future_pet")

    def test_rank_and_placeholder_emojis_never_become_species_arguments(self):
        animals = caught_team_animals(
            "You found: <:hidden:9> <:blank:10> <:question:11> <a:future_pet:987654321>!",
        )
        self.assertEqual([(animal.key, animal.command) for animal in animals], [("987654321", "future_pet")])


class AnimalCommandRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.config = {**bot_control.DEFAULTS, "teamSetupEnabled": True}
        self.enterContext(patch.object(bot_control, "get_settings", return_value=self.config))
        self.enterContext(patch.object(bot_control, "running_for", return_value=True))
        self.bot = make_bot()
        self.cog = Weapons(self.bot)

    async def test_team_changes_send_bare_names_and_confirm_raw_emoji_identities(self):
        stock = zoo_animals("<:hidden:9> <:future_pet:987654321>² <a:next_pet:987654322>²")
        self.cog._team_slots = [TeamSlot(position, False, None) for position in (1, 2, 3)]
        self.cog._request_response = AsyncMock(side_effect=[
            (None, "Player, Your team: [1]<a:future_pet:987654321>"),
            (None, "Player, Your team: [1]<a:future_pet:987654321> [3]<:next_pet:987654322>"),
            (None, roster("<a:future_pet:987654321>", None, "<:next_pet:987654322>")),
        ])
        self.assertTrue(await self.cog._apply_team_changes([(1, stock[0]), (3, stock[1])]))
        self.assertEqual(self.cog._request_response.await_args_list, [
            call("team_add", "team", "add future_pet 1"),
            call("team_add", "team", "add next_pet 3"),
            call("team", "team"),
        ])
        for request in self.cog._request_response.await_args_list[:2]:
            self.assertNotIn(":", request.args[2])
        self.assertEqual(self.cog._team_members[1].key, "987654321")
        self.assertEqual(self.cog._team_members[3].key, "987654322")

    async def test_legacy_first_pet_bootstrap_sends_bare_species_argument(self):
        self.config["teamSetupEnabled"] = False
        self.bot.settings_dict.autoWeapons.bootstrapFirstPet = True
        self.cog._request_response = AsyncMock(side_effect=[
            (None, "Player, Create one with `owo team add {animal}`"),
            (None, "Player's zoo!\n<:hidden:9> <a:future_pet:987654321>²"),
            (None, "Player, added a pet to the team"),
            (None, roster("<a:future_pet:987654321>")),
        ])
        slots = await self.cog._fetch_team()
        self.assertTrue(slots[0].has_pet)
        request = self.cog._request_response.await_args_list[2]
        self.assertEqual(request, call("team_add", "team", "add future_pet 1"))
        self.assertNotIn(":", request.args[2])

    async def test_repeated_catch_of_team_or_zoo_species_does_not_trigger_another_add(self):
        self.cog._team_requested = True
        symbol = "<a:futurepet:987654321>"
        self.cog._team_members = team_animals("Your team: [1]<:futurepet:987654321>")
        await self.cog.on_message(message(f"Player spent 5 and caught <:hidden:9> {symbol}!"))
        self.assertFalse(self.cog._wake.is_set())
        self.cog._team_members = {}
        stock = zoo_animals("<:hidden:9> <:futurepet:987654321>²")
        self.cog._zoo = {animal.key: animal for animal in stock}
        await self.cog.on_message(message(f"Player spent 5 and caught <:hidden:9> {symbol}!", message_id=201))
        self.assertFalse(self.cog._wake.is_set())
        self.assertEqual(self.cog._new_pets, {})
        self.assertEqual(self.cog._unranked_catches, set())
        self.bot.ch.put_queue.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
