"""Floating search popup UI for RecallLocal."""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from typing import Any

import PIL.Image
import PIL.ImageGrab
import PIL.ImageTk

from retriever import SearchResult, open_file, reveal_in_explorer, search_engine, vector_store

DARK_BG = "#1e1e2e"
CARD_BG = "#2a2a3e"
ACCENT = "#7c6af7"
TEXT_PRIMARY = "#e0e0f0"
TEXT_MUTED = "#888899"
SUCCESS = "#4ecca3"
DANGER = "#ff6b6b"
RADIUS = 8
FONT_MAIN = ("Segoe UI", 10)
FONT_BOLD = ("Segoe UI", 10, "bold")
FONT_SMALL = ("Segoe UI", 8)
FONT_TITLE = ("Segoe UI", 13, "bold")


class SearchPopup:
    """Floating top-level search window with text/image search controls."""

    def __init__(self, master: tk.Tk) -> None:
        """Create and configure the popup window and all UI widgets."""
        self.master = master
        self.window = tk.Toplevel(master)
        self.window.withdraw()
        self.window.geometry("620x520")
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.attributes("-alpha", 0.97)
        self.window.configure(bg=DARK_BG)

        self._drag_offset_x = 0
        self._drag_offset_y = 0
        self._query_image: PIL.Image.Image | None = None
        self._query_image_preview: PIL.ImageTk.PhotoImage | None = None
        self._photo_refs: list[PIL.ImageTk.PhotoImage] = []
        self._placeholder_text = "Describe what you're looking for..."
        self._is_placeholder_active = True

        self._outer_canvas = tk.Canvas(
            self.window,
            bg=DARK_BG,
            highlightthickness=0,
            bd=0,
        )
        self._outer_canvas.pack(fill=tk.BOTH, expand=True)
        self._outer_canvas.bind("<Configure>", self._draw_background)

        self._content_frame = tk.Frame(self._outer_canvas, bg=DARK_BG)
        self._canvas_window_id = self._outer_canvas.create_window(
            0,
            0,
            anchor="nw",
            window=self._content_frame,
        )
        self._outer_canvas.bind("<Configure>", self._resize_content_frame, add="+")

        self._build_title_bar()
        self._build_search_input()
        self._build_drop_zone()
        self._build_search_button()
        self._build_results_area()
        self._build_status_bar()
        self._bind_global_events()
        self._enable_drag_and_drop()
        self._center_window()
        self._show_initial_status_message()
        self.update_status(f"Indexed: {vector_store.count()} pages", "idle")

    def show(self) -> None:
        """Show popup and focus the query entry."""
        self.window.deiconify()
        self.window.lift()
        self.window.focus_force()
        self._center_window()
        self.query_entry.focus_set()

    def hide(self) -> None:
        """Hide popup without destroying it."""
        self.window.withdraw()

    def update_status(self, text: str, state: str) -> None:
        """Update bottom status bar with state-aware color and text."""
        color = SUCCESS
        if state == "indexing":
            color = ACCENT
        elif state == "error":
            color = DANGER
        self.status_label.configure(text=f"\u2b24 {text}", fg=color)

    def _build_title_bar(self) -> None:
        """Create draggable title bar with app title and close control."""
        self.title_bar = tk.Frame(self._content_frame, bg=DARK_BG, height=36)
        self.title_bar.pack(fill=tk.X, padx=12, pady=(10, 8))
        self.title_bar.pack_propagate(False)

        title_label = tk.Label(
            self.title_bar,
            text="\U0001f50d RecallLocal",
            bg=DARK_BG,
            fg=TEXT_PRIMARY,
            font=FONT_TITLE,
        )
        title_label.pack(side=tk.LEFT)

        close_button = tk.Button(
            self.title_bar,
            text="\u00d7",
            command=self.hide,
            bg=DARK_BG,
            fg=TEXT_PRIMARY,
            activebackground=CARD_BG,
            activeforeground=TEXT_PRIMARY,
            bd=0,
            padx=8,
            pady=0,
            font=("Segoe UI", 14, "bold"),
            cursor="hand2",
        )
        close_button.pack(side=tk.RIGHT)

        for widget in (self.title_bar, title_label):
            widget.bind("<ButtonPress-1>", self._on_drag_start)
            widget.bind("<B1-Motion>", self._on_drag_motion)

    def _build_search_input(self) -> None:
        """Create query input row with placeholder behavior and key bindings."""
        row = tk.Frame(self._content_frame, bg=DARK_BG, height=44)
        row.pack(fill=tk.X, padx=12, pady=(0, 8))
        row.pack_propagate(False)

        self.query_entry = tk.Entry(
            row,
            bg=CARD_BG,
            fg=TEXT_MUTED,
            insertbackground=ACCENT,
            relief=tk.FLAT,
            font=FONT_MAIN,
            highlightthickness=1,
            highlightbackground=ACCENT,
            highlightcolor=ACCENT,
        )
        self.query_entry.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)
        self.query_entry.insert(0, self._placeholder_text)
        self.query_entry.bind("<FocusIn>", self._clear_placeholder)
        self.query_entry.bind("<FocusOut>", self._restore_placeholder_if_empty)
        self.query_entry.bind("<Return>", self._on_search_event)
        self.query_entry.bind("<Control-a>", self._select_all)

    def _build_drop_zone(self) -> None:
        """Create clipboard/drag image query zone."""
        row = tk.Frame(self._content_frame, bg=DARK_BG, height=90)
        row.pack(fill=tk.X, padx=12, pady=(0, 8))
        row.pack_propagate(False)

        self.drop_zone = tk.Label(
            row,
            bg=CARD_BG,
            fg=TEXT_MUTED,
            text="\U0001f4ce Drop screenshot here  or  Ctrl+V to paste",
            font=FONT_MAIN,
            relief=tk.SOLID,
            bd=1,
            anchor="center",
        )
        self.drop_zone.pack(fill=tk.BOTH, expand=True)

        self.drop_preview_label = tk.Label(self.drop_zone, bg=CARD_BG, text="")
        self.drop_filename_label = tk.Label(
            self.drop_zone,
            bg=CARD_BG,
            fg=SUCCESS,
            text="",
            font=FONT_SMALL,
        )
        self.clear_image_button = tk.Button(
            self.drop_zone,
            text="\u2715",
            command=self._clear_query_image,
            bg=CARD_BG,
            fg=TEXT_PRIMARY,
            activebackground=DARK_BG,
            activeforeground=TEXT_PRIMARY,
            bd=0,
            font=FONT_SMALL,
            cursor="hand2",
        )

    def _build_search_button(self) -> None:
        """Create primary search button row."""
        row = tk.Frame(self._content_frame, bg=DARK_BG, height=40)
        row.pack(fill=tk.X, padx=12, pady=(0, 8))
        row.pack_propagate(False)

        self.search_button = tk.Button(
            row,
            text="Search",
            command=self._on_search,
            bg=ACCENT,
            fg="white",
            activebackground="#6e5de0",
            activeforeground="white",
            font=FONT_BOLD,
            relief=tk.FLAT,
            cursor="hand2",
        )
        self.search_button.pack(fill=tk.BOTH, expand=True)

    def _build_results_area(self) -> None:
        """Create scrollable results container."""
        row = tk.Frame(self._content_frame, bg=DARK_BG)
        row.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 8))

        self.results_canvas = tk.Canvas(
            row,
            bg=DARK_BG,
            highlightthickness=0,
            bd=0,
        )
        self.results_scrollbar = tk.Scrollbar(
            row,
            orient=tk.VERTICAL,
            command=self.results_canvas.yview,
        )
        self.results_canvas.configure(yscrollcommand=self.results_scrollbar.set)

        self.results_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.results_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.results_inner = tk.Frame(self.results_canvas, bg=DARK_BG)
        self.results_window_id = self.results_canvas.create_window(
            0,
            0,
            anchor="nw",
            window=self.results_inner,
        )

        self.results_inner.bind("<Configure>", self._sync_results_scroll_region)
        self.results_canvas.bind("<Configure>", self._resize_results_inner)
        self.results_canvas.bind("<MouseWheel>", self._on_mousewheel)
        self.results_canvas.bind("<Button-4>", self._on_mousewheel_linux_up)
        self.results_canvas.bind("<Button-5>", self._on_mousewheel_linux_down)

        self.results_message = tk.Label(
            self.results_inner,
            bg=DARK_BG,
            fg=TEXT_MUTED,
            font=FONT_MAIN,
            text="",
        )
        self.results_message.pack(expand=True, pady=80)

    def _build_status_bar(self) -> None:
        """Create bottom status row."""
        row = tk.Frame(self._content_frame, bg=DARK_BG, height=24)
        row.pack(fill=tk.X, padx=12, pady=(0, 10))
        row.pack_propagate(False)

        self.status_label = tk.Label(
            row,
            text="",
            bg=DARK_BG,
            fg=SUCCESS,
            font=FONT_SMALL,
            anchor="w",
        )
        self.status_label.pack(fill=tk.X, expand=True)

    def _bind_global_events(self) -> None:
        """Bind global popup key and focus events."""
        self.window.bind("<Escape>", self._hide_event)
        self.window.bind("<FocusOut>", self._on_focus_out)
        self.window.bind("<Control-v>", self._paste_image_event)
        self.window.bind("<Control-V>", self._paste_image_event)

    def _enable_drag_and_drop(self) -> None:
        """Enable optional drag-and-drop image support when tkinterdnd2 is available."""
        try:
            from tkinterdnd2 import DND_FILES  # type: ignore
        except ImportError:
            return

        try:
            self.drop_zone.drop_target_register(DND_FILES)  # type: ignore[attr-defined]
            self.drop_zone.dnd_bind("<<Drop>>", self._on_drop_file)  # type: ignore[attr-defined]
        except Exception:
            return

    def _draw_background(self, event: tk.Event[Any]) -> None:
        """Draw soft rounded background effect on outer canvas."""
        width = max(event.width, 1)
        height = max(event.height, 1)
        self._outer_canvas.delete("bg")
        self._outer_canvas.create_rectangle(
            6,
            6,
            width - 6,
            height - 6,
            outline=CARD_BG,
            fill=CARD_BG,
            width=1,
            stipple="gray25",
            tags="bg",
        )

    def _resize_content_frame(self, event: tk.Event[Any]) -> None:
        """Keep inner content frame width synced with outer canvas."""
        self._outer_canvas.itemconfigure(self._canvas_window_id, width=event.width)

    def _on_drag_start(self, event: tk.Event[Any]) -> None:
        """Store drag offset when title bar press starts."""
        self._drag_offset_x = int(event.x)
        self._drag_offset_y = int(event.y)

    def _on_drag_motion(self, event: tk.Event[Any]) -> None:
        """Move popup based on drag delta while title bar is held."""
        x = self.window.winfo_x() + int(event.x) - self._drag_offset_x
        y = self.window.winfo_y() + int(event.y) - self._drag_offset_y
        self.window.geometry(f"+{x}+{y}")

    def _on_focus_out(self, event: tk.Event[Any]) -> None:
        """Hide window only if focus leaves the popup entirely."""
        _ = event
        self.window.after(10, self._hide_if_focus_outside)

    def _hide_if_focus_outside(self) -> None:
        """Hide popup when no focused widget belongs to this toplevel."""
        focused = self.window.focus_get()
        if focused is None:
            self.hide()
            return
        try:
            if focused.winfo_toplevel() != self.window:
                self.hide()
        except Exception:
            self.hide()

    def _hide_event(self, event: tk.Event[Any]) -> str:
        """Handle Escape key by hiding popup."""
        _ = event
        self.hide()
        return "break"

    def _clear_placeholder(self, event: tk.Event[Any]) -> None:
        """Clear entry placeholder text on focus."""
        _ = event
        if self._is_placeholder_active:
            self.query_entry.delete(0, tk.END)
            self.query_entry.configure(fg=TEXT_PRIMARY)
            self._is_placeholder_active = False

    def _restore_placeholder_if_empty(self, event: tk.Event[Any]) -> None:
        """Restore placeholder text when entry is left empty."""
        _ = event
        if self.query_entry.get().strip():
            return
        self.query_entry.delete(0, tk.END)
        self.query_entry.insert(0, self._placeholder_text)
        self.query_entry.configure(fg=TEXT_MUTED)
        self._is_placeholder_active = True

    def _select_all(self, event: tk.Event[Any]) -> str:
        """Select all text in the query entry."""
        _ = event
        self.query_entry.selection_range(0, tk.END)
        return "break"

    def _paste_image_event(self, event: tk.Event[Any]) -> str:
        """Handle Ctrl+V keybind for clipboard image paste."""
        _ = event
        self._paste_image()
        return "break"

    def _paste_image(self) -> None:
        """Read image from clipboard and attach as query image if present."""
        try:
            clip = PIL.ImageGrab.grabclipboard()
            if isinstance(clip, PIL.Image.Image):
                self._set_query_image(clip.copy(), "Image from clipboard")
        except Exception:
            return

    def _on_drop_file(self, event: tk.Event[Any]) -> None:
        """Handle optional drag-and-drop file event and attach first image."""
        try:
            raw = str(event.data).strip()
            if not raw:
                return
            cleaned = raw.strip("{}")
            dropped_path = Path(cleaned).expanduser()
            if dropped_path.suffix.lower() not in {".jpg", ".jpeg", ".png"}:
                return
            with PIL.Image.open(dropped_path) as opened:
                self._set_query_image(opened.convert("RGB").copy(), dropped_path.name)
        except Exception:
            return

    def _set_query_image(self, image: PIL.Image.Image, label: str) -> None:
        """Set current query image and refresh drop zone preview state."""
        self._query_image = image
        preview = image.copy()
        preview.thumbnail((80, 60), PIL.Image.LANCZOS)
        self._query_image_preview = PIL.ImageTk.PhotoImage(preview)
        self.drop_zone.configure(text="")
        self.drop_preview_label.configure(image=self._query_image_preview, bg=CARD_BG)
        self.drop_preview_label.place(x=12, y=12, width=80, height=60)
        self.drop_filename_label.configure(text=label, fg=SUCCESS, bg=CARD_BG)
        self.drop_filename_label.place(x=106, y=30)
        self.clear_image_button.place(relx=1.0, x=-14, y=10, anchor="ne")

    def _clear_query_image(self) -> None:
        """Clear query image and restore drop zone default text."""
        self._query_image = None
        self._query_image_preview = None
        self.drop_preview_label.place_forget()
        self.drop_filename_label.place_forget()
        self.clear_image_button.place_forget()
        self.drop_zone.configure(
            text="\U0001f4ce Drop screenshot here  or  Ctrl+V to paste",
            fg=TEXT_MUTED,
        )

    def _on_search_event(self, event: tk.Event[Any]) -> str:
        """Trigger search from Return key and prevent default beep."""
        _ = event
        self._on_search()
        return "break"

    def _on_search(self) -> None:
        """Start search worker if at least one query signal is present."""
        query_text = self._read_query_text()
        query_image = self._query_image
        if not query_text and query_image is None:
            self._flash_entry_error()
            return

        self.update_status("Indexing...", "indexing")
        self.search_button.configure(text="Searching...", state=tk.DISABLED, cursor="watch")
        self._clear_results()
        self._show_results_message("Searching...")

        threading.Thread(
            target=self._search_worker,
            args=(query_text, query_image),
            daemon=True,
            name="recalllocal-search-worker",
        ).start()

    def _search_worker(self, query_text: str, query_image: PIL.Image.Image | None) -> None:
        """Run retrieval in a worker thread and schedule UI update on completion."""
        try:
            results = search_engine.search(
                query_text=query_text,
                query_image=query_image,
                top_k=5,
            )
            self.window.after(0, self._display_results, results)
        except Exception as error:
            self.window.after(0, self._show_error, str(error))

    def _display_results(self, results: list[SearchResult]) -> None:
        """Render search results as cards and restore search controls."""
        self.search_button.configure(text="Search", state=tk.NORMAL, cursor="hand2")
        self._clear_results()
        self._photo_refs.clear()

        if not results:
            self._show_results_message("No results found. Try different keywords.")
            self.update_status(f"Indexed: {vector_store.count()} pages", "idle")
            return

        for index, result in enumerate(results):
            self._create_result_card(result=result)
            if index < len(results) - 1:
                separator = tk.Frame(self.results_inner, bg=TEXT_MUTED, height=1)
                separator.pack(fill=tk.X, padx=8, pady=(0, 8))

        self.update_status(f"Indexed: {vector_store.count()} pages", "idle")

    def _show_error(self, message: str) -> None:
        """Display a safe error state in UI after failed search."""
        self.search_button.configure(text="Search", state=tk.NORMAL, cursor="hand2")
        self._clear_results()
        self._show_results_message("No results found. Try different keywords.")
        self.update_status(f"Error: {message}", "error")

    def _create_result_card(self, result: SearchResult) -> None:
        """Create a single visual result card with actions and score bar."""
        normal_bg = CARD_BG
        hover_bg = self._lighten_color(CARD_BG, 0.08)

        card = tk.Frame(self.results_inner, bg=normal_bg, height=102)
        card.pack(fill=tk.X, padx=8, pady=(0, 8))
        card.pack_propagate(False)

        thumb_image = result.thumbnail if isinstance(result.thumbnail, PIL.Image.Image) else PIL.Image.new(
            "RGB",
            (80, 80),
            color=(150, 150, 150),
        )
        thumb = thumb_image.copy()
        thumb.thumbnail((80, 80), PIL.Image.LANCZOS)
        thumb_photo = PIL.ImageTk.PhotoImage(thumb)
        self._photo_refs.append(thumb_photo)

        thumb_label = tk.Label(card, image=thumb_photo, bg=normal_bg, width=80, height=80)
        thumb_label.pack(side=tk.LEFT, padx=10, pady=10)

        body = tk.Frame(card, bg=normal_bg)
        body.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, pady=10)

        display_name = self._truncate_filename(result.filename, 40)
        title = tk.Label(
            body,
            text=f"{display_name} - Page {result.page_number}",
            bg=normal_bg,
            fg=TEXT_PRIMARY,
            font=FONT_BOLD,
            anchor="w",
        )
        title.pack(fill=tk.X)

        reason = tk.Label(
            body,
            text=result.reason,
            bg=normal_bg,
            fg=TEXT_MUTED,
            font=FONT_SMALL,
            anchor="w",
        )
        reason.pack(fill=tk.X, pady=(2, 4))

        score_row = tk.Frame(body, bg=normal_bg)
        score_row.pack(fill=tk.X, pady=(0, 6))

        score_canvas = tk.Canvas(score_row, width=120, height=8, bg=normal_bg, highlightthickness=0, bd=0)
        score_canvas.pack(side=tk.LEFT)
        score_canvas.create_rectangle(0, 0, 120, 8, fill=DARK_BG, outline=DARK_BG)
        score_width = max(0, min(120, int(float(result.score) * 120)))
        score_canvas.create_rectangle(0, 0, score_width, 8, fill=SUCCESS, outline=SUCCESS)

        score_text = tk.Label(
            score_row,
            text=f"{float(result.score):.2f}",
            bg=normal_bg,
            fg=TEXT_PRIMARY,
            font=FONT_SMALL,
        )
        score_text.pack(side=tk.LEFT, padx=(8, 0))

        button_row = tk.Frame(body, bg=normal_bg)
        button_row.pack(fill=tk.X)

        open_button = tk.Button(
            button_row,
            text="Open File",
            command=lambda path=result.file_path: open_file(Path(path)),
            bg=ACCENT,
            fg="white",
            activebackground="#6e5de0",
            activeforeground="white",
            relief=tk.FLAT,
            font=FONT_SMALL,
            cursor="hand2",
            padx=8,
        )
        open_button.pack(side=tk.LEFT, padx=(0, 6))

        reveal_button = tk.Button(
            button_row,
            text="Show in Folder",
            command=lambda path=result.file_path: reveal_in_explorer(Path(path)),
            bg=CARD_BG,
            fg=TEXT_PRIMARY,
            activebackground=DARK_BG,
            activeforeground=TEXT_PRIMARY,
            relief=tk.SOLID,
            bd=1,
            font=FONT_SMALL,
            cursor="hand2",
            padx=8,
        )
        reveal_button.pack(side=tk.LEFT)

        self._bind_card_hover(
            card=card,
            widgets=[
                card,
                thumb_label,
                body,
                title,
                reason,
                score_row,
                score_canvas,
                score_text,
                button_row,
                reveal_button,
            ],
            normal_bg=normal_bg,
            hover_bg=hover_bg,
        )

    def _bind_card_hover(
        self,
        card: tk.Frame,
        widgets: list[tk.Widget],
        normal_bg: str,
        hover_bg: str,
    ) -> None:
        """Attach hover color effects to card and its child widgets."""

        def on_enter(_: tk.Event[Any]) -> None:
            for widget in widgets:
                self._set_widget_bg(widget, hover_bg)

        def on_leave(_: tk.Event[Any]) -> None:
            for widget in widgets:
                self._set_widget_bg(widget, normal_bg)

        for widget in widgets:
            widget.bind("<Enter>", on_enter)
            widget.bind("<Leave>", on_leave)
        card.bind("<Enter>", on_enter)
        card.bind("<Leave>", on_leave)

    def _set_widget_bg(self, widget: tk.Widget, color: str) -> None:
        """Set widget background color when supported."""
        try:
            widget.configure(bg=color)
        except Exception:
            return

    def _truncate_filename(self, text: str, limit: int) -> str:
        """Truncate long filenames with ellipsis."""
        if len(text) <= limit:
            return text
        return f"{text[: limit - 3]}..."

    def _clear_results(self) -> None:
        """Remove all widgets from result container."""
        for child in self.results_inner.winfo_children():
            child.destroy()

    def _show_results_message(self, message: str) -> None:
        """Show centered text message in results area."""
        label = tk.Label(
            self.results_inner,
            bg=DARK_BG,
            fg=TEXT_MUTED,
            font=FONT_MAIN,
            text=message,
        )
        label.pack(expand=True, pady=80)

    def _read_query_text(self) -> str:
        """Return current user query text excluding placeholder."""
        raw = self.query_entry.get().strip()
        if self._is_placeholder_active or raw == self._placeholder_text:
            return ""
        return raw

    def _flash_entry_error(self) -> None:
        """Flash entry border red briefly to indicate required input."""
        self.query_entry.configure(highlightbackground=DANGER, highlightcolor=DANGER)
        self.window.after(
            250,
            lambda: self.query_entry.configure(highlightbackground=ACCENT, highlightcolor=ACCENT),
        )

    def _sync_results_scroll_region(self, event: tk.Event[Any]) -> None:
        """Update canvas scrollregion to fit results content."""
        _ = event
        self.results_canvas.configure(scrollregion=self.results_canvas.bbox("all"))

    def _resize_results_inner(self, event: tk.Event[Any]) -> None:
        """Resize inner results frame width to match canvas width."""
        self.results_canvas.itemconfigure(self.results_window_id, width=event.width)

    def _on_mousewheel(self, event: tk.Event[Any]) -> None:
        """Handle mousewheel scrolling on Windows/macOS."""
        delta = int(getattr(event, "delta", 0))
        if delta != 0:
            self.results_canvas.yview_scroll(int(-delta / 120), "units")

    def _on_mousewheel_linux_up(self, event: tk.Event[Any]) -> None:
        """Handle Linux wheel-up scrolling."""
        _ = event
        self.results_canvas.yview_scroll(-1, "units")

    def _on_mousewheel_linux_down(self, event: tk.Event[Any]) -> None:
        """Handle Linux wheel-down scrolling."""
        _ = event
        self.results_canvas.yview_scroll(1, "units")

    def _show_initial_status_message(self) -> None:
        """Render initial results-pane idle message."""
        indexed_pages = vector_store.count()
        self._clear_results()
        self._show_results_message(f"Indexed: {indexed_pages} pages  •  Ready")

    def _center_window(self) -> None:
        """Center popup window on current screen."""
        self.window.update_idletasks()
        width = 620
        height = 520
        screen_width = self.window.winfo_screenwidth()
        screen_height = self.window.winfo_screenheight()
        x = int((screen_width - width) / 2)
        y = int((screen_height - height) / 2)
        self.window.geometry(f"{width}x{height}+{x}+{y}")

    def _lighten_color(self, hex_color: str, amount: float) -> str:
        """Lighten a hex color by a small fractional amount."""
        value = hex_color.lstrip("#")
        if len(value) != 6:
            return hex_color
        red = int(value[0:2], 16)
        green = int(value[2:4], 16)
        blue = int(value[4:6], 16)
        red = min(255, int(red + (255 - red) * amount))
        green = min(255, int(green + (255 - green) * amount))
        blue = min(255, int(blue + (255 - blue) * amount))
        return f"#{red:02x}{green:02x}{blue:02x}"


class RecallLocalApp:
    """Application wrapper that owns hidden root and popup lifecycle."""

    def __init__(self) -> None:
        """Initialize hidden Tk root and popup window."""
        self.root = tk.Tk()
        self.root.withdraw()
        self.popup = SearchPopup(self.root)

    def show(self) -> None:
        """Show, raise, focus, and center popup."""
        self.popup.window.deiconify()
        self.popup.window.lift()
        self.popup.window.focus_force()
        self.popup._center_window()

    def hide(self) -> None:
        """Hide popup window."""
        self.popup.window.withdraw()

    def run(self) -> None:
        """Run Tk main event loop."""
        self.root.mainloop()

    def stop(self) -> None:
        """Stop Tk main loop."""
        self.root.quit()
