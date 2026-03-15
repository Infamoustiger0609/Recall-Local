"""System tray integration for RecallLocal."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from tkinter import messagebox
from typing import Any, Callable, Protocol

import pystray
from PIL import Image, ImageDraw


class IndexerService(Protocol):
    """Protocol for indexer operations used by tray actions."""

    def reindex_all(self) -> None:
        """Queue all watched files for reindexing."""


def _create_tray_icon_image() -> Image.Image:
    """Create a 64x64 transparent tray icon with a magnifying glass glyph."""
    try:
        image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)

        lens_center = (24, 24)
        outer_radius = 16
        inner_radius = 10
        glare_radius = 6
        dark = (42, 42, 62, 255)
        white = (245, 245, 255, 255)

        draw.ellipse(
            (
                lens_center[0] - outer_radius,
                lens_center[1] - outer_radius,
                lens_center[0] + outer_radius,
                lens_center[1] + outer_radius,
            ),
            fill=white,
            outline=dark,
            width=2,
        )
        draw.ellipse(
            (
                lens_center[0] - inner_radius,
                lens_center[1] - inner_radius,
                lens_center[0] + inner_radius,
                lens_center[1] + inner_radius,
            ),
            fill=dark,
        )
        draw.ellipse(
            (
                lens_center[0] - glare_radius,
                lens_center[1] - glare_radius,
                lens_center[0] + glare_radius,
                lens_center[1] + glare_radius,
            ),
            fill=white,
        )
        draw.line((36, 36, 54, 54), fill=(60, 60, 75, 255), width=6)
        return image
    except Exception:
        return Image.new("RGBA", (64, 64), (124, 106, 247, 255))


class TrayIcon:
    """Manages system tray icon and menu actions."""

    def __init__(
        self,
        on_show: Callable[[], None],
        on_quit: Callable[[], None],
        on_reindex: Callable[[], None],
    ) -> None:
        """Store callbacks and initialize tray state."""
        self.on_show = on_show
        self.on_quit = on_quit
        self.on_reindex = on_reindex
        self._icon: pystray.Icon | None = None
        self._paused = False
        self._indexer_ref: IndexerService | None = None
        self._tooltip = "RecallLocal - Ready"
        self._logger = logging.getLogger("recalllocal.tray")

    def set_indexer(self, indexer: IndexerService) -> None:
        """Attach an indexer service for tray actions."""
        self._indexer_ref = indexer

    def _build_menu(self) -> pystray.Menu:
        """Build tray menu with open, reindex, pause/resume, settings, and quit."""
        pause_label = "Resume Indexing" if self._paused else "Pause Indexing"
        return pystray.Menu(
            pystray.MenuItem("Open RecallLocal", self._on_show),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Reindex All Files", self._on_reindex),
            pystray.MenuItem(pause_label, self._on_toggle_pause),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Settings", self._on_settings),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", self._on_quit),
        )

    def run(self) -> None:
        """Run tray icon loop; this call blocks until icon is stopped."""
        self._icon = pystray.Icon(
            name="RecallLocal",
            icon=_create_tray_icon_image(),
            title=self._tooltip,
            menu=self._build_menu(),
        )
        self._icon.run()

    def stop(self) -> None:
        """Stop tray icon if running."""
        if self._icon is not None:
            self._icon.stop()

    def update_tooltip(self, text: str) -> None:
        """Update tray tooltip text."""
        self._tooltip = text
        if self._icon is not None:
            self._icon.title = text

    def _on_show(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        """Forward open action to callback."""
        _ = icon
        _ = item
        self.on_show()

    def _on_reindex(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        """Trigger full reindex in a background daemon thread."""
        _ = icon
        _ = item
        if self._indexer_ref is not None:
            threading.Thread(
                target=self._indexer_ref.reindex_all,
                daemon=True,
                name="recalllocal-tray-reindex",
            ).start()
            self.update_tooltip("RecallLocal - Reindexing...")
        self._logger.info("Reindex triggered from tray")

    def _on_toggle_pause(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        """Toggle pause/resume state and refresh menu label."""
        _ = item
        self._paused = not self._paused
        if self._indexer_ref is not None:
            if self._paused:
                if hasattr(self._indexer_ref, "pause"):
                    getattr(self._indexer_ref, "pause")()
                else:
                    self._logger.info("TODO: indexer pause() not implemented")
            else:
                if hasattr(self._indexer_ref, "resume"):
                    getattr(self._indexer_ref, "resume")()
                else:
                    self._logger.info("TODO: indexer resume() not implemented")
        if self._icon is not None:
            self._icon.menu = self._build_menu()
            self._icon.update_menu()
        self._logger.info("Indexing %s from tray", "paused" if self._paused else "resumed")

    def _on_settings(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        """Show placeholder settings info dialog."""
        _ = icon
        _ = item
        self._logger.info("Settings not yet implemented")

        def show_settings_dialog() -> None:
            """Show settings placeholder dialog text."""
            messagebox.showinfo(
                "RecallLocal Settings",
                "Settings UI coming soon.\n\nEdit config.yaml to change settings.\n"
                f"Config location: {Path.home() / '.recalllocal' / 'config.yaml'}",
            )

        threading.Thread(
            target=show_settings_dialog,
            daemon=True,
            name="recalllocal-tray-settings",
        ).start()

    def _on_quit(self, icon: pystray.Icon, item: pystray.MenuItem) -> None:
        """Forward quit action to app-level shutdown callback."""
        _ = icon
        _ = item
        self.on_quit()
        self._logger.info("Quit triggered from tray")
