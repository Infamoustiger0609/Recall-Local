"""Global hotkey support for RecallLocal."""

from __future__ import annotations

import logging
import sys
import threading
from typing import Callable

from pynput import keyboard


class HotkeyListener:
    """Wraps pynput global hotkey listener with safe lifecycle management."""

    def __init__(self, hotkey: str, callback: Callable[[], None]) -> None:
        """Store hotkey and callback, without starting listener yet."""
        self.hotkey = hotkey
        self.callback = callback
        self._listener: keyboard.GlobalHotKeys | None = None
        self._thread: threading.Thread | None = None
        self._running = False
        self._logger = logging.getLogger("recalllocal.hotkey")

    def start(self) -> None:
        """Start global hotkey listener in a daemon thread."""
        try:
            self._listener = keyboard.GlobalHotKeys({self.hotkey: self._on_trigger})
            self._thread = threading.Thread(
                target=self._listener.run,
                daemon=True,
                name="recalllocal-hotkey-listener",
            )
            self._thread.start()
            self._running = True
            self._logger.info("Hotkey listener started: %s", self.hotkey)
        except Exception as error:
            if sys.platform == "darwin":
                self._logger.error(
                    "Hotkey requires Accessibility permission on macOS.\n"
                    "Go to: System Settings -> Privacy & Security -> Accessibility\n"
                    "Enable your Terminal or the RecallLocal app, then restart."
                )
            self._logger.exception("Failed to start hotkey listener: %s", error)
            self._running = False

    def _on_trigger(self) -> None:
        """Dispatch hotkey callback in a daemon thread to avoid blocking listener."""
        self._logger.debug("Hotkey triggered")
        threading.Thread(
            target=self.callback,
            daemon=True,
            name="recalllocal-hotkey-callback",
        ).start()

    def stop(self) -> None:
        """Stop running hotkey listener safely."""
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception as error:
                self._logger.exception("Error stopping hotkey listener: %s", error)
        self._running = False
        self._logger.info("Hotkey listener stopped")

    @property
    def is_running(self) -> bool:
        """Return whether hotkey listener is currently active."""
        return self._running
