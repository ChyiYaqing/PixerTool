"""Switchable e-ink application pages for Pixer 1872x1404 displays."""

from __future__ import annotations

from internal.ui.pages.base import Page, PageSpec
from internal.ui.pages.dashboard import DashboardPage
from internal.ui.pages.schedule import SchedulePage
from internal.ui.pages.status import StatusPage

__all__ = [
    "DashboardPage",
    "Page",
    "PageSpec",
    "SchedulePage",
    "StatusPage",
    "create_pages",
]


def create_pages() -> tuple[Page, ...]:
    """Instantiate the default ordered tuple of switchable application pages."""
    return (
        DashboardPage(),
        SchedulePage(),
        StatusPage(),
    )
