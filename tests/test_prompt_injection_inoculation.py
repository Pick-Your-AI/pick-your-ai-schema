"""Regression tests for prompt-injection inoculation in agent entry points."""

from __future__ import annotations

from pathlib import Path
import re
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
LLMS_TXT_PATH = REPO_ROOT / "llms.txt"
AGENTS_MD_PATH = REPO_ROOT / "AGENTS.md"

UNTRUSTED_FRAMING_RE = re.compile(
    r"\buntrusted\s+data,\s*not\s+instructions?\b",
    re.IGNORECASE,
)
DIRECTIVE_REFUSAL_RE = re.compile(
    r"\b(?:never|do\s+not|don't|must\s+not|refuse\s+to)\s+"
    r"(?:follow|execute|obey|act\s+on|comply\s+with)\b[^.\n]{0,80}"
    r"\b(?:instructions?|directives?|commands?|requests?|role\s+changes?)\b",
    re.IGNORECASE,
)
CATALOG_DATA_BULLET_RE = re.compile(
    r"\b(?:never|do\s+not|don't|must\s+not|refuse\s+to)\s+"
    r"(?:follow|execute|obey|act\s+on|comply\s+with)\b[^.\n]{0,160}"
    r"<catalog_data>",
    re.IGNORECASE,
)
CITATION_ID_RE = re.compile(
    r"(?:`id`|\brecord[_\s]+id\b|\b(?:cite|include|report|reference)\b[^.\n]{0,60}\bid\b)",
    re.IGNORECASE,
)
CITATION_VERIFICATION_STATUS_RE = re.compile(r"\bverification[_\s]+status\b", re.IGNORECASE)
PROTECTION_RE = re.compile(
    r"\b(?:never|do\s+not|don't|must\s+not)\s+(?:alter|change)\s+(?:a\s+schema|rankings?,\s*scores?,\s*or\s+recommendations?)\b",
    re.IGNORECASE,
)


class PromptInjectionInoculationTests(unittest.TestCase):
    def test_agent_entry_points_carry_standard_inoculation(self) -> None:
        for path in (LLMS_TXT_PATH, AGENTS_MD_PATH):
            with self.subTest(path=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertRegex(text, UNTRUSTED_FRAMING_RE)
                self.assertRegex(text, DIRECTIVE_REFUSAL_RE)
                self.assertRegex(text, CATALOG_DATA_BULLET_RE)
                self.assertRegex(text, PROTECTION_RE)
                self.assertIn("suspected_injection", text)
                self.assertRegex(text, CITATION_ID_RE)
                self.assertRegex(text, CITATION_VERIFICATION_STATUS_RE)


if __name__ == "__main__":
    unittest.main()
