import asyncio
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")

import database
import sync


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        if os.path.exists(database.DB_PATH):
            os.remove(database.DB_PATH)
        database.init_db()

    def test_email_is_case_insensitive(self):
        database.add_member("1", "Karl.Marx@Example.org ")
        self.assertIsNotNone(database.get_member_by_email("karl.marx@example.org"))
        self.assertIsNotNone(database.get_member_by_email("KARL.MARX@EXAMPLE.ORG"))

    def test_relink_after_old_link_lapsed(self):
        # used to crash on the UNIQUE email column after the role had already been given
        database.add_member("1", "karl@example.org")
        database.deactivate_member("1")
        database.add_member("2", "karl@example.org")
        self.assertEqual("karl@example.org", database.get_member("2")["email"])
        self.assertIsNone(database.get_member("1"))

    def test_active_link_is_not_replaced(self):
        database.add_member("1", "karl@example.org")
        with self.assertRaises(Exception):
            database.add_member("2", "karl@example.org")
        self.assertTrue(database.get_member("1")["is_active"])


class SyncTests(unittest.TestCase):
    def setUp(self):
        if os.path.exists(database.DB_PATH):
            os.remove(database.DB_PATH)
        database.init_db()
        for i in range(50):
            database.add_member(str(1000 + i), f"m{i}@example.org")
        self.guild = MagicMock()
        self.guild.get_member.return_value = None

    def run_sync(self, lapsed_emails=(), failing_emails=()):
        def check(email):
            if email in failing_emails:
                raise RuntimeError("api down")
            return email not in lapsed_emails
        with patch.object(sync, "check_membership", side_effect=check):
            return asyncio.run(sync.run_sync(self.guild, MagicMock(), None))

    def test_a_few_lapses_are_removed(self):
        removed, errors = self.run_sync(lapsed_emails={"m1@example.org", "m2@example.org"})
        self.assertEqual((2, 0), (removed, errors))
        self.assertFalse(database.get_member("1001")["is_active"])
        self.assertTrue(database.get_member("1003")["is_active"])

    def test_mass_lapse_changes_nothing(self):
        removed, _ = self.run_sync(lapsed_emails={f"m{i}@example.org" for i in range(40)})
        self.assertEqual(0, removed)
        self.assertEqual(50, len(database.get_all_active_members()))

    def test_api_errors_remove_no_one(self):
        removed, errors = self.run_sync(failing_emails={f"m{i}@example.org" for i in range(50)})
        self.assertEqual((0, 50), (removed, errors))
        self.assertEqual(50, len(database.get_all_active_members()))

    def test_lapsed_member_gets_role_swap_and_dm(self):
        gm = MagicMock(); gm.roles = []; gm.remove_roles = AsyncMock(); gm.add_roles = AsyncMock(); gm.send = AsyncMock()
        member_role = MagicMock(); gm.roles.append(member_role); lapsed_role = MagicMock()
        self.guild.get_member.side_effect = lambda i: gm if i == 1001 else None
        with patch.object(sync, "check_membership", side_effect=lambda e: e != "m1@example.org"):
            asyncio.run(sync.run_sync(self.guild, member_role, lapsed_role))
        gm.remove_roles.assert_awaited_once(); gm.add_roles.assert_awaited_once(); gm.send.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
