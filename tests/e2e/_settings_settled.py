"""Wait for the Settings page's late reads, so a surface capture never shows a loading row."""

from __future__ import annotations

from playwright.sync_api import Page, expect


def wait_for_settings_rows(page: Page) -> None:
    """Every row of the open Settings page that fills from a read has its answer."""
    for row in ("#startupSummary", "#poolsSummary", "#aboutPid"):
        expect(page.locator(row)).not_to_have_text("—")
    expect(page.locator("#installSummary")).not_to_have_text("checking…")
    expect(page.locator("#dataStructure .data-structure-row").first).to_be_attached()
    expect(page.locator('#dataStructure .data-structure-row[data-state="checking"]')).to_have_count(0)
    expect(page.locator("[data-security-password-state]")).not_to_be_empty()
    expect(page.locator("#autoUpdateRow")).to_be_visible()
