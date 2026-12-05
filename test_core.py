"""Small offline smoke tests. Run: python -m unittest test_core.py"""
import unittest

from data import STARTUPS, KNOWN_SKILLS
from email_research import (
    valid_email_syntax,
    valid_source_url,
    discover_public_emails,
)
from matching import score_founder, make_email, extract_cv_facts


class CoreTests(unittest.TestCase):
    def test_startup_sample_and_scoring(self):
        self.assertEqual(len(STARTUPS), 12)

        profile = {
            "skills": "Python, React",
            "interests": "fintech",
            "experience": "APIs",
            "education": "B.Tech",
        }

        score, hits, reason = score_founder(profile, STARTUPS[0])

        self.assertGreaterEqual(score, 0)
        self.assertLessEqual(score, 100)
        self.assertTrue(hits)
        self.assertTrue(reason)

    def test_email_validation(self):
        self.assertTrue(valid_email_syntax("founder@example.com"))
        self.assertFalse(valid_email_syntax("not-an-email"))
        self.assertTrue(
            valid_source_url("https://example.com/contact")
        )
        self.assertFalse(
            valid_source_url("javascript:alert(1)")
        )

    def test_invalid_scan_is_rejected(self):
        result = discover_public_emails("not-a-url")
        self.assertTrue(result["skipped"])
        self.assertEqual(result["candidates"], [])

    def test_cv_fact_extraction_and_draft(self):
        facts = extract_cv_facts(
            "B.Tech Computer Science\nBuilt a Java API project",
            KNOWN_SKILLS,
        )

        self.assertIn("Java", facts["skills"])

        subject, body = make_email(
            {
                "name": "Aditi",
                "skills": "Java",
                "interests": "fintech",
            },
            STARTUPS[0],
            "Skills: java",
        )

        self.assertIn("Aditi", body)
        self.assertIn("Nithin", body)
        self.assertTrue(subject)


if __name__ == "__main__":
    unittest.main()