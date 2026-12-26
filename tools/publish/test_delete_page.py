# Copyright (c) 2026 TaskGator LLC. All Rights Reserved.
# CONFIDENTIAL AND PROPRIETARY — unauthorized use, copying, or distribution
# of this file is strictly prohibited. See LICENSE or contact Sales@Task-Gator.com.
"""The deletion page asks its last question before it sends the request, and says what stays.

    python3 -m unittest discover -s tools/publish -p 'test_*.py' -v
"""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class DeletePage(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "delete-account.html"), encoding="utf-8") as f:
            self.page = f.read()
        self.script = next(x for x in re.findall(r"<script>(.*?)</script>", self.page, re.S) if "deletionForm" in x)

    def test_nothing_on_the_page_hides_the_browsers_question(self):
        """A variable named ``confirm`` hides ``window.confirm``: the call fails and the form goes out unasked."""
        self.assertEqual(self.script.count("= confirm("), 1)
        self.assertNotRegex(self.script, r"\b(?:const|let|var|function)\s+confirm\b")

    def test_the_box_and_the_address_are_still_required(self):
        self.assertIn("document.getElementById('confirm').checked", self.script)
        self.assertRegex(self.page, r'<input type="checkbox" id="confirm" name="confirm" required')
        self.assertRegex(self.page, r'<input type="email" id="email" name="email"[^>]*\brequired\b')

    def test_the_address_field_has_no_pattern(self):
        """Chrome never used the old one (#5). In force it would refuse addresses with capital letters."""
        self.assertNotIn("pattern=", self.page)


class WhatStays(unittest.TestCase):
    """The owner's decision 127 (26 December 2026): the page names what a deletion leaves behind."""

    def setUp(self):
        body = {}
        for name in ("delete-account.html", "deletion-success.html"):
            with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                body[name] = " ".join(f.read().split("<body>", 1)[1].split())
        self.form, self.after = body["delete-account.html"], body["deletion-success.html"]
        self.box = re.search(r'<label for="confirm">(.*?)</label>', self.form).group(1)
        self.question = re.search(r"= confirm\((.*?)\);", self.form).group(1)

    def test_neither_page_promises_that_nothing_is_left(self):
        for page in (self.form, self.after):
            self.assertNotRegex(page, r"(?i)irreversible|permanent|cannot be (?:recovered|undone|linked)|anonymized")

    def test_the_snapshot_and_the_record_are_named_wherever_the_student_decides(self):
        for place in (self.box, self.question, self.after):
            self.assertRegex(place, r"(?i)recovery snapshot (?:is kept )?for 30 days")
            self.assertRegex(place, r"(?i)a record of (?:the|this) deletion is kept")
            self.assertRegex(place, r"(?i)payment records stay with Stripe")

    def test_the_record_is_described_with_the_students_address(self):
        self.assertIn("It includes the email address on the account", self.form)
        self.assertIn("including my email address", self.box)
        self.assertIn("including your email address", self.after)


if __name__ == "__main__":
    unittest.main()
