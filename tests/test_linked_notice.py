import unittest
from unittest.mock import patch

import email_verification as ev


class LinkedNoticeTests(unittest.TestCase):
    def setUp(self):
        ev._pending.clear()
        ev._notices.clear()

    @patch("email_verification._send")
    def test_owner_gets_a_notice_not_a_code(self, send):
        ev.send_linked_notice("2", "karl@example.org")
        to, _, body = send.call_args.args
        self.assertEqual("karl@example.org", to)
        self.assertNotRegex(body, r"\d{6}")

    @patch("email_verification._send")
    def test_looks_like_a_normal_send(self, send):
        ev.send_linked_notice("2", "karl@example.org")
        self.assertTrue(ev.has_pending("2"))
        self.assertEqual("karl@example.org", ev.pending_email("2"))

    @patch("email_verification._send")
    def test_no_code_works(self, send):
        ev.send_linked_notice("2", "karl@example.org")
        for guess in ["000000", "123456", "None", ""]:
            self.assertEqual((False, None), ev.verify_code("2", guess))

    @patch("email_verification._send")
    def test_owner_isnt_spammed(self, send):
        ev.send_linked_notice("2", "karl@example.org")
        ev._pending.clear()
        ev.send_linked_notice("3", "karl@example.org")
        self.assertEqual(1, send.call_count)


if __name__ == "__main__":
    unittest.main()
