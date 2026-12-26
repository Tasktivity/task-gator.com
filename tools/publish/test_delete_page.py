# Copyright (c) 2026 TaskGator LLC. All Rights Reserved.
# CONFIDENTIAL AND PROPRIETARY — unauthorized use, copying, or distribution
# of this file is strictly prohibited. See LICENSE or contact Sales@Task-Gator.com.
"""The deletion page asks its last question before it sends the request.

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


if __name__ == "__main__":
    unittest.main()
