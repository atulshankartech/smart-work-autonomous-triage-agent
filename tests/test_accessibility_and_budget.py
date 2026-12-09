"""WCAG 2.2 AA+ accessibility, color-contrast, and size-budget automated checks."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re
import unittest

from src.agent.constants import MAX_REPO_BYTES, MAX_UI_ASSETS_BYTES

ROOT_DIR = Path(__file__).resolve().parent.parent
UI_DIR = ROOT_DIR / "src" / "ui"


def _relative_luminance(hex_color: str) -> float:
    hex_color = hex_color.lstrip("#")
    channels = [int(hex_color[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast_ratio(fg: str, bg: str) -> float:
    l1 = _relative_luminance(fg)
    l2 = _relative_luminance(bg)
    lighter, darker = max(l1, l2), min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


class _LandmarkHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[str] = []
        self.h1_count = 0
        self.labels_for: set[str] = set()
        self.input_ids: list[str] = []
        self.has_lang = False
        self.has_viewport = False
        self.has_aria_live = False
        self.has_role_alert = False
        self.has_role_status = False
        self.has_th_scope = False
        self.inline_handlers: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        self.tags.append(tag)
        if tag == "html" and attr_map.get("lang"):
            self.has_lang = True
        if tag == "meta" and attr_map.get("name") == "viewport":
            self.has_viewport = True
        if tag == "h1":
            self.h1_count += 1
        if tag == "label" and attr_map.get("for"):
            self.labels_for.add(attr_map["for"] or "")
        if tag in {"input", "textarea", "select"} and attr_map.get("id"):
            self.input_ids.append(attr_map["id"] or "")
        if tag == "th" and attr_map.get("scope") == "col":
            self.has_th_scope = True
        if attr_map.get("aria-live") == "polite":
            self.has_aria_live = True
        if attr_map.get("role") == "alert":
            self.has_role_alert = True
        if attr_map.get("role") == "status":
            self.has_role_status = True
        for name in attr_map:
            if name.startswith("on"):
                self.inline_handlers.append(name)


class AccessibilityAndBudgetTests(unittest.TestCase):
    def test_wcag_22_aa_structure_and_security(self) -> None:
        html = (UI_DIR / "index.html").read_text(encoding="utf-8")
        css = (UI_DIR / "styles.css").read_text(encoding="utf-8")
        js = (UI_DIR / "app.js").read_text(encoding="utf-8")

        parser = _LandmarkHTMLParser()
        parser.feed(html)

        self.assertTrue(parser.has_lang)
        self.assertTrue(parser.has_viewport)
        self.assertEqual(parser.h1_count, 1)
        for landmark in ("header", "nav", "main", "section", "footer"):
            self.assertIn(landmark, parser.tags)
        for iid in parser.input_ids:
            self.assertIn(iid, parser.labels_for, f"Missing <label for='{iid}'>")
        self.assertTrue(parser.has_aria_live)
        self.assertTrue(parser.has_role_alert)
        self.assertTrue(parser.has_role_status)
        self.assertTrue(parser.has_th_scope)
        self.assertEqual(parser.inline_handlers, [])

        # Zero innerHTML usage in app.js (XSS-safe textContent only)
        self.assertNotIn("innerHTML", js)
        self.assertIn(":focus-visible", css)
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn("min-height: 44px", css)

    def test_contrast_ratios_meet_wcag_aa(self) -> None:
        pairs = [
            ("#111827", "#ffffff"),  # Light body text
            ("#374151", "#ffffff"),  # Light muted text
            ("#ffffff", "#1d4ed8"),  # Primary button
            ("#f8fafc", "#111827"),  # Dark mode text
            ("#ffffff", "#000000"),  # High-contrast text
            ("#991b1b", "#fef2f2"),  # Critical badge
            ("#065f46", "#ecfdf5"),  # Low badge
        ]
        for fg, bg in pairs:
            self.assertGreaterEqual(
                _contrast_ratio(fg, bg),
                4.5,
                f"Contrast ratio below 4.5:1 for {fg} on {bg}",
            )

    def test_size_budgets(self) -> None:
        ui_bytes = (UI_DIR / "styles.css").stat().st_size + (UI_DIR / "app.js").stat().st_size
        self.assertLessEqual(ui_bytes, MAX_UI_ASSETS_BYTES)

        total_repo = sum(
            p.stat().st_size
            for p in ROOT_DIR.rglob("*")
            if p.is_file() and ".git" not in p.parts and "__pycache__" not in p.parts
        )
        self.assertLessEqual(total_repo, MAX_REPO_BYTES)


if __name__ == "__main__":
    unittest.main()
