import unittest
from unittest.mock import MagicMock, patch

import solidarity_tech


def person(*labels):
    return {"custom_user_properties": {"membership-status": [{"label": l, "value": "x"} for l in labels]}}


def fake_response(people):
    r = MagicMock()
    r.json.return_value = {"data": people, "meta": {"total_count": len(people)}}
    r.raise_for_status.return_value = None
    r.status_code = 200
    return r


class CheckMembershipTests(unittest.TestCase):
    def check(self, people):
        with patch.object(solidarity_tech.requests, "get", return_value=fake_response(people)) as get:
            result = solidarity_tech.check_membership("someone@example.org")
        self.assertEqual(get.call_args.kwargs["params"]["email"], "someone@example.org")
        return result

    def test_good_standing_is_member(self):
        self.assertTrue(self.check([person("Member in Good Standing")]))

    def test_grace_period_member_counts(self):
        self.assertTrue(self.check([person("Member")]))

    def test_lapsed_quit_contributor_are_not(self):
        for status in ("Lapsed", "quit", "contributor"):
            self.assertFalse(self.check([person(status)]), status)

    def test_no_status_or_no_record(self):
        self.assertFalse(self.check([{"custom_user_properties": {}}]))
        self.assertFalse(self.check([{}]))
        self.assertFalse(self.check([]))

    def test_plain_string_status(self):
        self.assertTrue(self.check([{"custom_user_properties": {"membership-status": " member "}}]))

    def test_api_error_raises_instead_of_saying_not_member(self):
        r = MagicMock()
        r.raise_for_status.side_effect = solidarity_tech.requests.HTTPError("500")
        with patch.object(solidarity_tech.requests, "get", return_value=r):
            with self.assertRaises(solidarity_tech.requests.HTTPError):
                solidarity_tech.check_membership("someone@example.org")

    def test_waits_and_retries_when_rate_limited(self):
        limited = MagicMock(status_code=429, headers={"Retry-After": "2"})
        with patch.object(solidarity_tech.requests, "get", side_effect=[limited, fake_response([person("Member")])]), \
             patch.object(solidarity_tech.time, "sleep") as sleep:
            self.assertTrue(solidarity_tech.check_membership("someone@example.org"))
        sleep.assert_called_once_with(2)


if __name__ == "__main__":
    unittest.main()
