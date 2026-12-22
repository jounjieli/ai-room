"""A kept message is not handed to a conversation that registered after it was written
(core/ai_room.py: _retry_unresolved).

poll_once never hands a conversation a message written before it registered
(tests/test_registration_time.py). A message whose addressee cannot be told at the time (a role
picked from the @ menu while the server's role list will not read, a typed name held for the roster)
is kept and handed out later through another path, which did not apply that rule: a conversation that
registered while the message was kept got it, with its hourglass, counted in its budget, and an
unread alert after.

Real rounds (poll_once) against the fake Discord of tests/test_registration_time.py, whose role list
can be made not to read. The first class fails without the rule; the second holds what must not
change.

    python -m unittest tests.test_kept_before_registering -v
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_registration_time as trt  # noqa: E402

MAIN, JJ, OWN, PEER_BOT, OLD, NEW, DAY = trt.MAIN, trt.JJ, trt.OWN, trt.PEER_BOT, trt.OLD, trt.NEW, trt.DAY
RELAY = "400000000000000007"
BOT_ROLE, TAG_ROLE = "600000000000000001", "600000000000000002"
ROLES = [{"id": BOT_ROLE, "name": "claude-bot", "managed": True, "tags": {"bot_id": OWN}, "permissions": "0"},
         {"id": TAG_ROLE, "name": "新對話", "permissions": "0", "mentionable": True}]


class Fixture(trt.Fixture):
    def setUp(self):
        super().setUp()
        self.roles = None  # the server's role list will not read
        self.collected_until(600)

    def api(self, token, method, path, body=None, files=None):
        if path.startswith("/guilds/1/roles"):
            if self.roles is None:
                raise RuntimeError("Discord 503: the role list will not read")
            return self.roles
        return super().api(token, method, path, body, files)

    def picked(self, ago, text, roles, author=JJ, **more):
        """A message `ago` seconds old that names these roles, picked from the @ menu."""
        mid = self.say(ago, " ".join(f"<@&{r}>" for r in roles) + " " + text, author)
        self.msgs[MAIN][-1].update(mention_roles=list(roles), **more)
        return mid

    def roles_read_again(self):
        self.roles = ROLES
        self.core._ROLES_RETRY["at"] = 0.0  # as two seconds later

    def kept(self):
        ctl = self.control()
        return sorted(e["m"]["id"] for key in ("unresolved", self.core.KEPT) for e in ctl.get(key) or [])


class RegisteredWhileItWasKept(Fixture):
    """Each test here fails without the rule in _retry_unresolved."""

    def test_the_bot_picked_while_the_role_list_would_not_read(self):
        self.config(unread_alert=0.05)  # an unread alert would come at once
        self.register(OLD, "舊對話", ago=2 * DAY)
        mid = self.picked(300, "大家看一下", [BOT_ROLE])
        self.poll()
        self.assertEqual((self.kept(), self.ids(OLD)), ([mid], []), "nobody can tell yet whom it is for: kept")
        self.register(NEW, "新對話", ago=30)  # registers while it is kept
        self.roles_read_again()
        self.poll()
        self.assertEqual(self.kept(), [], "handed out now")
        self.assertEqual(self.ids(OLD), [mid], "to the one that was registered when it was said")
        self.nothing_for(NEW)
        time.sleep(0.1)
        self.poll()
        self.assertEqual(self.hourglasses(), [mid])
        self.assertTrue(self.alerts(), "the unread alert comes for the one it was handed to")
        self.assertFalse([text for text in self.alerts() if "新對話" in text], "and never for the new one")
        after = self.picked(-1, "新對話在嗎", [BOT_ROLE])  # said after it registered
        self.poll()
        self.assertEqual(self.ids(NEW), [after], "from its registration on it is handed everything")

    def test_an_ais_kept_message_counts_nothing_against_its_budget(self):
        self.register(OLD, "舊對話", ago=2 * DAY)
        mid = self.picked(300, "進度更新", [BOT_ROLE], author=PEER_BOT)
        self.poll()
        self.assertEqual(self.kept(), [mid])
        self.register(NEW, "新對話", ago=30)
        self.roles_read_again()
        self.poll()
        self.assertEqual(self.ids(OLD), [mid])
        self.assertEqual(len(self.control()["wakes"][OLD]), 1, "it counts for the one it was handed to")
        self.nothing_for(NEW)

    def test_a_name_tag_role_of_a_conversation_that_left_and_came_back(self):
        self.register(OLD, "舊對話", ago=2 * DAY)
        self.register(NEW, "新對話", ago=2 * DAY)
        mid = self.picked(300, "幫我看", [TAG_ROLE])
        self.poll()
        self.assertEqual(self.kept(), [mid])
        self.leave(NEW)
        self.register(NEW, "新對話", ago=30)  # the same conversation, the same tag: a new registration
        self.roles_read_again()
        self.poll()
        self.assertEqual(self.kept(), [])
        self.nothing_for(NEW)
        self.assertEqual(self.ids(OLD), [], "nor is it anybody else's")

    def test_a_relays_answer_kept_as_discord_gave_it(self):
        self.config(relay_bots=[RELAY], allow=[JJ, OWN, PEER_BOT, RELAY])
        self.register(OLD, "舊對話", ago=2 * DAY)
        mid = self.picked(300, "大家看一下", [BOT_ROLE], author=RELAY, type=20,
                          interaction_metadata={"user": {"id": JJ, "username": "jj"}})
        self.poll()
        self.assertEqual([e["m"]["id"] for e in self.control().get(self.core.KEPT) or []], [mid])
        self.register(NEW, "新對話", ago=30)
        self.roles_read_again()
        self.poll()
        self.assertEqual((self.kept(), self.ids(OLD)), ([], [mid]))
        self.nothing_for(NEW)


class WhatStays(Fixture):
    """These pass with and without the rule: it must change none of them."""

    def test_those_registered_when_it_was_said_all_get_it(self):
        self.register(OLD, "舊對話", ago=2 * DAY)
        self.register(NEW, "新對話", ago=DAY)
        mid = self.picked(300, "大家看一下", [BOT_ROLE])
        self.poll()
        self.assertEqual(self.kept(), [mid])
        self.roles_read_again()
        self.poll()
        self.assertEqual((self.ids(OLD), self.ids(NEW)), ([mid], [mid]))
        self.assertEqual((self.waiting_for(OLD), self.waiting_for(NEW)), ([mid], [mid]))

    def test_an_entry_that_does_not_say_when_it_registered_is_judged_as_before(self):
        self.register(OLD, "舊對話", ago=2 * DAY)
        mid = self.picked(300, "大家看一下", [BOT_ROLE])
        self.poll()
        self.register(NEW, "新對話", ago=30, joined=False)  # written by an older build, or by hand
        self.roles_read_again()
        self.poll()
        self.assertEqual((self.ids(OLD), self.ids(NEW)), ([mid], [mid]))

    def test_a_clock_running_ahead_does_not_lose_what_was_kept_right_after_registering(self):
        self.register(OLD, "舊對話", ago=2 * DAY)
        self.register(NEW, "新對話", ago=-20)  # this computer's clock is 20 seconds ahead of Discord's
        mid = self.picked(0, "新對話在嗎", [TAG_ROLE])
        self.poll()
        self.assertEqual(self.kept(), [mid])
        self.roles_read_again()
        self.poll()
        self.assertEqual(self.ids(NEW), [mid])

    def test_one_still_not_told_stays_kept(self):
        self.register(OLD, "舊對話", ago=2 * DAY)
        mid = self.picked(300, "大家看一下", [BOT_ROLE])
        self.poll()
        self.register(NEW, "新對話", ago=30)
        self.core._ROLES_RETRY["at"] = 0.0
        self.poll()  # the role list still will not read
        self.assertEqual((self.kept(), self.ids(OLD), self.ids(NEW)), ([mid], [], []))


if __name__ == "__main__":
    import unittest
    unittest.main()
