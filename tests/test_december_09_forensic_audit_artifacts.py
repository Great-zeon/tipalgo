"""Guardrails for the local-only Dec 9 forensic audit deliverables."""

from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]


def _numbered_rows(path: Path) -> list[str]:
    return [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if re.match(r"^\|\s*\d+\s*\|", line)
    ]


class December09AuditArtifactTests(unittest.TestCase):
    def test_fixture_audit_covers_all_25_transcribed_fixtures(self):
        rows = _numbered_rows(ROOT / "SPORTYMILL_DECEMBER_09_FIXTURE_AUDIT.md")
        self.assertEqual(len(rows), 25)
        report = (ROOT / "SPORTYMILL_DECEMBER_09_FIXTURE_AUDIT.md").read_text(encoding="utf-8")
        self.assertIn("Persekabpas", report)
        self.assertIn("Atlético Nacional", report)
        self.assertIn("Bolivia", rows[0])


    def test_history_audit_contains_provider_records_and_strict_venue_limit(self):
        report = ROOT / "SPORTYMILL_DECEMBER_09_HISTORICAL_FORM_AUDIT.md"
        rows = _numbered_rows(report)
        self.assertEqual(len(rows), 25)
        body = report.read_text(encoding="utf-8")
        self.assertIn("50/50", body)
        self.assertIn("venue", body.lower())
        self.assertIn("not", body.lower())


    def test_reports_separate_provider_identity_from_ui_payload_verification(self):
        fixture_report = (ROOT / "SPORTYMILL_DECEMBER_09_FIXTURE_AUDIT.md").read_text(
            encoding="utf-8"
        )
        self.assertIn("Provider fixture", fixture_report)
        self.assertIn("exact first-page card JSON", fixture_report)


    def test_discrepancy_register_preserves_high_risk_findings(self):
        register = (ROOT / "SPORTYMILL_DECEMBER_09_DISCREPANCY_REGISTER.md").read_text(
            encoding="utf-8"
        )
        for finding in ("Persekabpas", "timestamp", "venue classification", "official"):
            self.assertIn(finding.lower(), register.lower())


if __name__ == "__main__":
    unittest.main()

