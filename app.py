"""
MIDI Soundboard — Main UI
A modern dark-themed soundboard application built with customtkinter.
Features a 4x4 grid of sound pads, MIDI learn, and dual audio output.
"""

import os
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Optional, List

import customtkinter as ctk

from config import AppConfig, PadConfig, midi_note_to_name
from audio_engine import AudioEngine
from midi_engine import MidiEngine
from startup_manager import set_run_on_startup
from tray_manager import TrayManager


# ── Color Palette ──────────────────────────────────────────────────────────────

COLORS = {
    "bg_main":          "#0c0c1d",
    "bg_panel":         "#12122b",
    "bg_panel_border":  "#1e1e3f",
    "bg_pad_empty":     "#161638",
    "bg_pad_loaded":    "#1a2742",
    "bg_pad_hover":     "#1f3058",
    "bg_pad_playing":   "#6d28d9",
    "bg_pad_learning":  "#b45309",
    "accent_purple":    "#7c3aed",
    "accent_cyan":      "#06b6d4",
    "accent_pink":      "#ec4899",
    "text_primary":     "#e2e8f0",
    "text_secondary":   "#8892a8",
    "text_dim":         "#4a5268",
    "success":          "#10b981",
    "warning":          "#f59e0b",
    "error":            "#ef4444",
    "border_subtle":    "#2a2a4a",
    "slider_track":     "#1e1e3f",
    "slider_fill":      "#7c3aed",
}

# Pad accent colors — each row gets a different hue
PAD_ACCENTS = [
    "#7c3aed",  # Purple
    "#6d28d9",
    "#5b21b6",
    "#4c1d95",
    "#06b6d4",  # Cyan
    "#0891b2",
    "#0e7490",
    "#155e75",
    "#ec4899",  # Pink
    "#db2777",
    "#be185d",
    "#9d174d",
    "#f59e0b",  # Amber
    "#d97706",
    "#b45309",
    "#92400e",
]


# ── Sound Pad Widget ───────────────────────────────────────────────────────────

class SoundPad(ctk.CTkFrame):
    """
    A single sound pad in the grid.
    Displays sound name, MIDI note, and provides click-to-play + right-click menu.
    """

    def __init__(self, master, pad_id: int, app: "SoundboardApp", **kwargs):
        super().__init__(
            master,
            fg_color=COLORS["bg_pad_empty"],
            corner_radius=12,
            border_width=1,
            border_color=COLORS["border_subtle"],
            **kwargs,
        )

        self.pad_id = pad_id
        self.app = app
        self._is_playing = False
        self._is_learning = False
        self.accent = PAD_ACCENTS[pad_id % len(PAD_ACCENTS)]

        # Layout
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        # ── Header row: pad number + MIDI note ──
        header = ctk.CTkFrame(self, fg_color="transparent", height=24)
        header.grid(row=0, column=0, sticky="ew", padx=8, pady=(6, 0))
        header.grid_columnconfigure(1, weight=1)

        self.number_label = ctk.CTkLabel(
            header,
            text=str(pad_id + 1),
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=COLORS["text_dim"],
            anchor="w",
        )
        self.number_label.grid(row=0, column=0, sticky="w")

        self.midi_label = ctk.CTkLabel(
            header,
            text="",
            font=ctk.CTkFont(family="Consolas", size=11),
            text_color=COLORS["accent_cyan"],
            anchor="e",
        )
        self.midi_label.grid(row=0, column=1, sticky="e")

        # ── Main button area ──
        self.button = ctk.CTkButton(
            self,
            text="＋",
            font=ctk.CTkFont(family="Segoe UI", size=22, weight="bold"),
            text_color=COLORS["text_dim"],
            fg_color="transparent",
            hover_color=COLORS["bg_pad_hover"],
            corner_radius=8,
            border_width=0,
            command=self._on_click,
        )
        self.button.grid(row=1, column=0, sticky="nsew", padx=4, pady=2)

        # ── Footer: sound name ──
        self.name_label = ctk.CTkLabel(
            self,
            text="Empty",
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color=COLORS["text_dim"],
            anchor="center",
        )
        self.name_label.grid(row=2, column=0, sticky="ew", padx=8, pady=(0, 6))

        # ── Right-click context menu ──
        self.context_menu = tk.Menu(self, tearoff=0, bg="#1e1e3f", fg="white",
                                     activebackground="#7c3aed", activeforeground="white",
                                     font=("Segoe UI", 10), relief="flat", bd=0)
        self.context_menu.add_command(label="🔊  Load Sound...", command=self._load_sound)
        self.context_menu.add_command(label="🎹  Assign MIDI Note", command=self._start_learn)
        self.context_menu.add_command(label="🔈  Set Volume...", command=self._set_volume)
        self.context_menu.add_separator()
        self.context_menu.add_command(label="🗑️  Clear Pad", command=self._clear)

        # Bind right-click
        self.bind("<Button-3>", self._show_context_menu)
        self.button.bind("<Button-3>", self._show_context_menu)
        self.name_label.bind("<Button-3>", self._show_context_menu)
        self.number_label.bind("<Button-3>", self._show_context_menu)
        self.midi_label.bind("<Button-3>", self._show_context_menu)

    # ── UI Updates ─────────────────────────────────────────────────────────

    def rebind(self, new_pad_id: int):
        """Rebind this widget to a new pad ID (used for pagination)."""
        self.pad_id = new_pad_id
        self.accent = PAD_ACCENTS[new_pad_id % len(PAD_ACCENTS)]
        self.number_label.configure(text=str(new_pad_id + 1))
        
        config = self.app.config.pads[self.pad_id]
        self.update_display(config)
        self.set_playing(self.app.audio.is_playing(self.pad_id))

    def update_display(self, config: PadConfig):
        """Update the pad display from its configuration."""
        if config.has_sound:
            name = config.display_name or os.path.basename(config.sound_file)
            # Truncate long names
            if len(name) > 16:
                name = name[:14] + "…"
            self.name_label.configure(text=name, text_color=COLORS["text_secondary"])
            self.button.configure(
                text="▶",
                text_color=COLORS["text_primary"],
                font=ctk.CTkFont(family="Segoe UI", size=20),
            )
            self.configure(
                fg_color=COLORS["bg_pad_loaded"],
                border_color=self.accent,
            )
        else:
            self.name_label.configure(text="Empty", text_color=COLORS["text_dim"])
            self.button.configure(
                text="＋",
                text_color=COLORS["text_dim"],
                font=ctk.CTkFont(family="Segoe UI", size=22, weight="bold"),
            )
            self.configure(
                fg_color=COLORS["bg_pad_empty"],
                border_color=COLORS["border_subtle"],
            )

        if config.midi_note is not None:
            self.midi_label.configure(text=config.midi_note_name)
        else:
            self.midi_label.configure(text="")

    def set_playing(self, playing: bool):
        """Visual feedback for playing state."""
        self._is_playing = playing
        if playing:
            self.configure(
                fg_color=COLORS["bg_pad_playing"],
                border_color="#a78bfa",
            )
            self.button.configure(text="■", text_color="#ffffff")
        else:
            config = self.app.config.pads[self.pad_id]
            self.update_display(config)

    def set_learning(self, learning: bool):
        """Visual feedback for MIDI learn mode."""
        self._is_learning = learning
        if learning:
            self.configure(
                fg_color=COLORS["bg_pad_learning"],
                border_color=COLORS["warning"],
            )
            self.button.configure(text="🎹", text_color="#ffffff")
            self.name_label.configure(text="Press MIDI key...", text_color=COLORS["warning"])
        else:
            config = self.app.config.pads[self.pad_id]
            self.update_display(config)

    # ── Event Handlers ─────────────────────────────────────────────────────

    def _on_click(self):
        """Play sound when pad is clicked."""
        config = self.app.config.pads[self.pad_id]
        if config.has_sound:
            self.app.play_pad(self.pad_id)

    def _show_context_menu(self, event):
        """Show right-click context menu."""
        try:
            self.context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.context_menu.grab_release()

    def _load_sound(self):
        """Open file dialog to load a sound file."""
        file_path = filedialog.askopenfilename(
            title=f"Load Sound for Pad {self.pad_id + 1}",
            filetypes=[
                ("Audio Files", "*.wav *.mp3 *.flac *.ogg *.m4a"),
                ("WAV Files", "*.wav"),
                ("MP3 Files", "*.mp3"),
                ("OGG Files", "*.ogg"),
                ("All Files", "*.*"),
            ],
        )
        if file_path:
            self.app.assign_sound(self.pad_id, file_path)

    def _start_learn(self):
        """Enter MIDI learn mode for this pad."""
        self.app.start_midi_learn(self.pad_id)

    def _set_volume(self):
        """Open volume control dialog."""
        VolumeDialog(self, self.pad_id, self.app)

    def _clear(self):
        """Clear this pad's sound and MIDI assignment."""
        self.app.clear_pad(self.pad_id)


# ── Volume Dialog ──────────────────────────────────────────────────────────────

class VolumeDialog(ctk.CTkToplevel):
    """Small popup dialog for adjusting per-pad volume."""

    def __init__(self, parent, pad_id: int, app: "SoundboardApp"):
        super().__init__(parent)
        self.pad_id = pad_id
        self.app = app

        self.title(f"Volume — Pad {pad_id + 1}")
        self.geometry("280x140")
        self.resizable(False, False)
        self.configure(fg_color=COLORS["bg_panel"])

        # Grab focus
        self.transient(parent)
        self.grab_set()

        current_vol = app.config.pads[pad_id].volume

        label = ctk.CTkLabel(
            self,
            text=f"Pad {pad_id + 1} Volume",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=COLORS["text_primary"],
        )
        label.pack(pady=(16, 8))

        self.vol_var = ctk.DoubleVar(value=current_vol)
        self.vol_label = ctk.CTkLabel(
            self,
            text=f"{int(current_vol * 100)}%",
            font=ctk.CTkFont(family="Consolas", size=13),
            text_color=COLORS["accent_cyan"],
        )
        self.vol_label.pack()

        slider = ctk.CTkSlider(
            self,
            from_=0,
            to=1,
            variable=self.vol_var,
            command=self._on_change,
            fg_color=COLORS["slider_track"],
            progress_color=COLORS["accent_purple"],
            button_color=COLORS["accent_purple"],
            button_hover_color="#9b5de5",
            width=220,
        )
        slider.pack(pady=(8, 16))

    def _on_change(self, value):
        vol = float(value)
        self.vol_label.configure(text=f"{int(vol * 100)}%")
        self.app.config.pads[self.pad_id].volume = vol


# ── Status Indicator ───────────────────────────────────────────────────────────

class StatusIndicator(ctk.CTkFrame):
    """A small colored dot with label to show connection status."""

    def __init__(self, master, label_text: str, **kwargs):
        super().__init__(master, fg_color="transparent", **kwargs)

        self.grid_columnconfigure(1, weight=1)

        self.dot = ctk.CTkLabel(
            self,
            text="●",
            font=ctk.CTkFont(size=12),
            text_color=COLORS["text_dim"],
            width=16,
        )
        self.dot.grid(row=0, column=0, padx=(0, 6))

        self.label = ctk.CTkLabel(
            self,
            text=label_text,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=COLORS["text_secondary"],
            anchor="w",
        )
        self.label.grid(row=0, column=1, sticky="w")

    def set_status(self, connected: bool, text: Optional[str] = None):
        color = COLORS["success"] if connected else COLORS["error"]
        self.dot.configure(text_color=color)
        if text:
            self.label.configure(text=text)


# ── Main Application ──────────────────────────────────────────────────────────

class SoundboardApp(ctk.CTk):
    """Main Soundboard application window."""

    def __init__(self, config: AppConfig, audio_engine: AudioEngine, midi_engine: MidiEngine):
        super().__init__()

        self.config = config
        self.audio = audio_engine
        self.midi = midi_engine
        self.pad_widgets: List[SoundPad] = []
        self.current_page = 0
        self._learning_pad: Optional[int] = None
        self.tray = TrayManager(self, self.quit_app)

        # ── Window Setup ──
        self.title("🎵 MIDI Soundboard")
        from tray_manager import get_icon_path
        import os
        icon_path = get_icon_path()
        if os.path.exists(icon_path):
            try:
                self.iconbitmap(icon_path)
            except Exception:
                pass
        self.geometry("960x640")
        self.minsize(800, 520)
        self.configure(fg_color=COLORS["bg_main"])

        # Set dark mode
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        # ── Main Layout: sidebar + pad grid ──
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._create_sidebar()
        self._create_pad_grid()

        # ── Wire up MIDI ──
        self.midi.note_on_callback = self._on_midi_note

        # ── Initialize devices from config ──
        self._populate_device_dropdowns()
        self._restore_device_selections()
        self._load_pad_configs()

        # ── Start polling for finished sounds ──
        self._poll_finished_sounds()

        # ── Handle window close ──
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ── Sidebar ────────────────────────────────────────────────────────────

    def _create_sidebar(self):
        """Create the left settings panel."""
        sidebar = ctk.CTkScrollableFrame(
            self,
            width=260,
            fg_color=COLORS["bg_panel"],
            corner_radius=0,
            border_width=1,
            border_color=COLORS["bg_panel_border"],
        )
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_columnconfigure(0, weight=1)

        row = 0

        # ── Title ──
        title_frame = ctk.CTkFrame(sidebar, fg_color="transparent")
        title_frame.grid(row=row, column=0, sticky="ew", padx=16, pady=(20, 4))

        ctk.CTkLabel(
            title_frame,
            text="🎵 MIDI",
            font=ctk.CTkFont(family="Segoe UI", size=22, weight="bold"),
            text_color=COLORS["accent_purple"],
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_frame,
            text="Soundboard",
            font=ctk.CTkFont(family="Segoe UI", size=22, weight="bold"),
            text_color=COLORS["text_primary"],
        ).pack(anchor="w")

        row += 1

        # ── Separator ──
        sep = ctk.CTkFrame(sidebar, fg_color=COLORS["border_subtle"], height=1)
        sep.grid(row=row, column=0, sticky="ew", padx=16, pady=12)
        row += 1

        # ── MIDI Device ──
        ctk.CTkLabel(
            sidebar,
            text="MIDI Input",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=COLORS["text_secondary"],
        ).grid(row=row, column=0, sticky="w", padx=16, pady=(8, 4))
        row += 1

        self.midi_dropdown = ctk.CTkComboBox(
            sidebar,
            values=["No devices found"],
            command=self._on_midi_device_change,
            fg_color=COLORS["bg_pad_empty"],
            border_color=COLORS["border_subtle"],
            button_color=COLORS["accent_purple"],
            button_hover_color="#9b5de5",
            dropdown_fg_color=COLORS["bg_panel"],
            dropdown_hover_color=COLORS["accent_purple"],
            text_color=COLORS["text_primary"],
            font=ctk.CTkFont(family="Segoe UI", size=12),
            dropdown_font=ctk.CTkFont(family="Segoe UI", size=11),
            width=228,
            state="readonly",
        )
        self.midi_dropdown.grid(row=row, column=0, padx=16, pady=(0, 4))
        row += 1

        refresh_midi_btn = ctk.CTkButton(
            sidebar,
            text="↻ Refresh MIDI",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            fg_color="transparent",
            hover_color=COLORS["bg_pad_hover"],
            text_color=COLORS["text_secondary"],
            height=24,
            command=self._refresh_midi_devices,
        )
        refresh_midi_btn.grid(row=row, column=0, padx=16, sticky="w")
        row += 1

        # ── Separator ──
        sep2 = ctk.CTkFrame(sidebar, fg_color=COLORS["border_subtle"], height=1)
        sep2.grid(row=row, column=0, sticky="ew", padx=16, pady=12)
        row += 1

        # ── Speaker Device ──
        ctk.CTkLabel(
            sidebar,
            text="Speaker Output",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=COLORS["text_secondary"],
        ).grid(row=row, column=0, sticky="w", padx=16, pady=(8, 4))
        row += 1

        self.speaker_dropdown = ctk.CTkComboBox(
            sidebar,
            values=["Default"],
            command=self._on_speaker_change,
            fg_color=COLORS["bg_pad_empty"],
            border_color=COLORS["border_subtle"],
            button_color=COLORS["accent_purple"],
            button_hover_color="#9b5de5",
            dropdown_fg_color=COLORS["bg_panel"],
            dropdown_hover_color=COLORS["accent_purple"],
            text_color=COLORS["text_primary"],
            font=ctk.CTkFont(family="Segoe UI", size=12),
            dropdown_font=ctk.CTkFont(family="Segoe UI", size=11),
            width=228,
            state="readonly",
        )
        self.speaker_dropdown.grid(row=row, column=0, padx=16, pady=(0, 8))
        row += 1

        # ── Cable Device ──
        ctk.CTkLabel(
            sidebar,
            text="Virtual Mic (VB-Cable)",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=COLORS["text_secondary"],
        ).grid(row=row, column=0, sticky="w", padx=16, pady=(8, 4))
        row += 1

        self.cable_dropdown = ctk.CTkComboBox(
            sidebar,
            values=["None"],
            command=self._on_cable_change,
            fg_color=COLORS["bg_pad_empty"],
            border_color=COLORS["border_subtle"],
            button_color=COLORS["accent_cyan"],
            button_hover_color="#22d3ee",
            dropdown_fg_color=COLORS["bg_panel"],
            dropdown_hover_color=COLORS["accent_cyan"],
            text_color=COLORS["text_primary"],
            font=ctk.CTkFont(family="Segoe UI", size=12),
            dropdown_font=ctk.CTkFont(family="Segoe UI", size=11),
            width=228,
            state="readonly",
        )
        self.cable_dropdown.grid(row=row, column=0, padx=16, pady=(0, 8))
        row += 1

        # ── Separator ──
        sep3 = ctk.CTkFrame(sidebar, fg_color=COLORS["border_subtle"], height=1)
        sep3.grid(row=row, column=0, sticky="ew", padx=16, pady=12)
        row += 1

        # ── Microphone Input (passthrough) ──
        ctk.CTkLabel(
            sidebar,
            text="Microphone (Passthrough)",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=COLORS["text_secondary"],
        ).grid(row=row, column=0, sticky="w", padx=16, pady=(8, 4))
        row += 1

        self.mic_dropdown = ctk.CTkComboBox(
            sidebar,
            values=["None"],
            command=self._on_mic_change,
            fg_color=COLORS["bg_pad_empty"],
            border_color=COLORS["border_subtle"],
            button_color=COLORS["accent_pink"],
            button_hover_color="#f472b6",
            dropdown_fg_color=COLORS["bg_panel"],
            dropdown_hover_color=COLORS["accent_pink"],
            text_color=COLORS["text_primary"],
            font=ctk.CTkFont(family="Segoe UI", size=12),
            dropdown_font=ctk.CTkFont(family="Segoe UI", size=11),
            width=228,
            state="readonly",
        )
        self.mic_dropdown.grid(row=row, column=0, padx=16, pady=(0, 4))
        row += 1

        # Mic volume
        mic_vol_frame = ctk.CTkFrame(sidebar, fg_color="transparent")
        mic_vol_frame.grid(row=row, column=0, sticky="ew", padx=16, pady=(4, 0))
        mic_vol_frame.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            mic_vol_frame,
            text="Mic Volume",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=COLORS["text_dim"],
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        self.mic_vol_var = ctk.DoubleVar(value=self.config.mic_volume)
        self.mic_vol_label = ctk.CTkLabel(
            mic_vol_frame,
            text=f"{int(self.config.mic_volume * 100)}%",
            font=ctk.CTkFont(family="Consolas", size=11),
            text_color=COLORS["accent_pink"],
        )
        self.mic_vol_label.grid(row=0, column=1, sticky="e")

        self.mic_slider = ctk.CTkSlider(
            sidebar,
            from_=0,
            to=2,
            variable=self.mic_vol_var,
            command=self._on_mic_volume_change,
            fg_color=COLORS["slider_track"],
            progress_color=COLORS["accent_pink"],
            button_color=COLORS["accent_pink"],
            button_hover_color="#f472b6",
            width=228,
        )
        self.mic_slider.grid(row=row + 1, column=0, padx=16, pady=(0, 8))
        row += 2

        # ── Separator ──
        sep3b = ctk.CTkFrame(sidebar, fg_color=COLORS["border_subtle"], height=1)
        sep3b.grid(row=row, column=0, sticky="ew", padx=16, pady=12)
        row += 1

        # ── Run on Startup ──
        startup_frame = ctk.CTkFrame(sidebar, fg_color="transparent")
        startup_frame.grid(row=row, column=0, sticky="ew", padx=16, pady=(4, 8))
        startup_frame.grid_columnconfigure(0, weight=1)

        self.startup_var = ctk.BooleanVar(value=self.config.run_on_startup)
        startup_switch = ctk.CTkSwitch(
            startup_frame,
            text="Run on Startup",
            variable=self.startup_var,
            command=self._on_startup_toggle,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=COLORS["text_secondary"],
            progress_color=COLORS["accent_cyan"],
        )
        startup_switch.grid(row=0, column=0, sticky="w", pady=(0, 8))

        self.minimize_var = ctk.BooleanVar(value=self.config.minimize_to_tray)
        minimize_switch = ctk.CTkSwitch(
            startup_frame,
            text="Minimize to Tray on Close",
            variable=self.minimize_var,
            command=self._on_minimize_toggle,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=COLORS["text_secondary"],
            progress_color=COLORS["accent_cyan"],
        )
        minimize_switch.grid(row=1, column=0, sticky="w")
        row += 1

        # ── Separator ──
        sep3c = ctk.CTkFrame(sidebar, fg_color=COLORS["border_subtle"], height=1)
        sep3c.grid(row=row, column=0, sticky="ew", padx=16, pady=12)
        row += 1

        # ── Master Volume ──
        ctk.CTkLabel(
            sidebar,
            text="Master Volume",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=COLORS["text_secondary"],
        ).grid(row=row, column=0, sticky="w", padx=16, pady=(8, 4))
        row += 1

        vol_frame = ctk.CTkFrame(sidebar, fg_color="transparent")
        vol_frame.grid(row=row, column=0, sticky="ew", padx=16, pady=(0, 4))
        vol_frame.grid_columnconfigure(0, weight=1)

        self.master_vol_var = ctk.DoubleVar(value=self.config.master_volume)
        self.master_vol_label = ctk.CTkLabel(
            vol_frame,
            text=f"{int(self.config.master_volume * 100)}%",
            font=ctk.CTkFont(family="Consolas", size=13),
            text_color=COLORS["accent_purple"],
        )
        self.master_vol_label.grid(row=0, column=0, sticky="e")

        self.master_slider = ctk.CTkSlider(
            sidebar,
            from_=0,
            to=1,
            variable=self.master_vol_var,
            command=self._on_master_volume_change,
            fg_color=COLORS["slider_track"],
            progress_color=COLORS["accent_purple"],
            button_color=COLORS["accent_purple"],
            button_hover_color="#9b5de5",
            width=228,
        )
        self.master_slider.grid(row=row + 1, column=0, padx=16, pady=(0, 8))
        row += 2

        # ── Separator ──
        sep4 = ctk.CTkFrame(sidebar, fg_color=COLORS["border_subtle"], height=1)
        sep4.grid(row=row, column=0, sticky="ew", padx=16, pady=12)
        row += 1

        # ── Status Indicators ──
        ctk.CTkLabel(
            sidebar,
            text="Status",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=COLORS["text_secondary"],
        ).grid(row=row, column=0, sticky="w", padx=16, pady=(8, 4))
        row += 1

        self.midi_status = StatusIndicator(sidebar, "MIDI: Disconnected")
        self.midi_status.grid(row=row, column=0, sticky="ew", padx=16, pady=2)
        row += 1

        self.speaker_status = StatusIndicator(sidebar, "Speaker: Not set")
        self.speaker_status.grid(row=row, column=0, sticky="ew", padx=16, pady=2)
        row += 1

        self.cable_status = StatusIndicator(sidebar, "Virtual Mic: Not set")
        self.cable_status.grid(row=row, column=0, sticky="ew", padx=16, pady=2)
        row += 1

        self.mic_status = StatusIndicator(sidebar, "Mic: Not set")
        self.mic_status.grid(row=row, column=0, sticky="ew", padx=16, pady=2)
        row += 1

        # ── Spacer ──
        sidebar.grid_rowconfigure(row, weight=1)
        row += 1

        # ── Stop All Button ──
        stop_btn = ctk.CTkButton(
            sidebar,
            text="⏹  Stop All",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            fg_color=COLORS["error"],
            hover_color="#dc2626",
            text_color="white",
            height=36,
            corner_radius=8,
            command=self._stop_all,
        )
        stop_btn.grid(row=row, column=0, padx=16, pady=(8, 16), sticky="ew")

    # ── Pad Grid ───────────────────────────────────────────────────────────

    def _create_pad_grid(self):
        """Create the 4x4 grid of sound pads and pagination controls."""
        main_content = ctk.CTkFrame(self, fg_color="transparent")
        main_content.grid(row=0, column=1, sticky="nsew", padx=16, pady=16)
        main_content.grid_rowconfigure(0, weight=1)
        main_content.grid_columnconfigure(0, weight=1)

        grid_frame = ctk.CTkFrame(main_content, fg_color="transparent")
        grid_frame.grid(row=0, column=0, sticky="nsew", pady=(0, 16))

        # 4 columns, 4 rows, all equal weight
        for c in range(4):
            grid_frame.grid_columnconfigure(c, weight=1)
        for r in range(4):
            grid_frame.grid_rowconfigure(r, weight=1)

        self.pad_widgets = []
        for i in range(16):
            row = i // 4
            col = i % 4
            pad = SoundPad(grid_frame, i, self)
            pad.grid(row=row, column=col, sticky="nsew", padx=4, pady=4)
            self.pad_widgets.append(pad)

        # ── Pagination Controls ──
        page_frame = ctk.CTkFrame(main_content, fg_color="transparent")
        page_frame.grid(row=1, column=0, sticky="ew")
        page_frame.grid_columnconfigure((0, 4), weight=1)

        ctk.CTkButton(
            page_frame, text="➖ Remove Page", width=100,
            command=self._remove_page, fg_color=COLORS["bg_panel_border"]
        ).grid(row=0, column=1, padx=8)

        self.prev_btn = ctk.CTkButton(
            page_frame, text="◀", width=40, command=self._prev_page
        )
        self.prev_btn.grid(row=0, column=2, padx=4)

        self.page_label = ctk.CTkLabel(
            page_frame, text="Page 1", font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold")
        )
        self.page_label.grid(row=0, column=3, padx=16)

        self.next_btn = ctk.CTkButton(
            page_frame, text="▶", width=40, command=self._next_page
        )
        self.next_btn.grid(row=0, column=4, padx=4)

        ctk.CTkButton(
            page_frame, text="➕ Add Page", width=100,
            command=self._add_page, fg_color=COLORS["bg_panel_border"]
        ).grid(row=0, column=5, padx=8)

        self._update_page_ui()

    def _update_page_ui(self):
        """Update pad widgets to show current page's pads."""
        self.page_label.configure(text=f"Page {self.current_page + 1} of {self.config.num_pages}")
        self.prev_btn.configure(state="normal" if self.current_page > 0 else "disabled")
        self.next_btn.configure(state="normal" if self.current_page < self.config.num_pages - 1 else "disabled")
        
        start_idx = self.current_page * 16
        for i, widget in enumerate(self.pad_widgets):
            widget.rebind(start_idx + i)

    def _prev_page(self):
        if self.current_page > 0:
            self.current_page -= 1
            self._update_page_ui()

    def _next_page(self):
        if self.current_page < self.config.num_pages - 1:
            self.current_page += 1
            self._update_page_ui()

    def _add_page(self):
        self.config.num_pages += 1
        # Add 16 new PadConfigs
        from config import PadConfig
        self.config.pads.extend([PadConfig() for _ in range(16)])
        self.config.save()
        self.current_page = self.config.num_pages - 1
        self._update_page_ui()

    def _remove_page(self):
        if self.config.num_pages > 1:
            # Check if last page is empty before deleting
            start = (self.config.num_pages - 1) * 16
            for i in range(start, start + 16):
                if self.config.pads[i].has_sound:
                    # Don't delete if there are sounds on the last page
                    from tkinter import messagebox
                    messagebox.showwarning("Cannot Remove", "Please clear all pads on the last page before removing it.")
                    return
            
            self.config.num_pages -= 1
            self.config.pads = self.config.pads[:self.config.num_pages * 16]
            self.config.save()
            if self.current_page >= self.config.num_pages:
                self.current_page = self.config.num_pages - 1
            self._update_page_ui()

    # ── Device Management ──────────────────────────────────────────────────

    def _populate_device_dropdowns(self):
        """Populate audio and MIDI device dropdowns."""
        # Audio output devices
        output_devices = self.audio.get_output_devices()
        self._output_device_map = {}  # display_name -> device_index

        speaker_values = []
        cable_values = ["None"]

        for idx, name, channels in output_devices:
            display = f"{name}"
            self._output_device_map[display] = idx
            speaker_values.append(display)
            cable_values.append(display)

        if not speaker_values:
            speaker_values = ["No devices found"]

        self.speaker_dropdown.configure(values=speaker_values)
        self.cable_dropdown.configure(values=cable_values)

        # Audio input (mic) devices
        input_devices = self.audio.get_input_devices()
        self._input_device_map = {}  # display_name -> device_index
        mic_values = ["None"]
        for idx, name, channels in input_devices:
            display = f"{name}"
            self._input_device_map[display] = idx
            mic_values.append(display)
        self.mic_dropdown.configure(values=mic_values)

        # MIDI devices
        self._refresh_midi_devices()

    def _refresh_midi_devices(self):
        """Refresh the MIDI device dropdown."""
        midi_devices = self.midi.get_input_devices()
        if midi_devices:
            self.midi_dropdown.configure(values=midi_devices)
        else:
            self.midi_dropdown.configure(values=["No MIDI devices found"])

    def _restore_device_selections(self):
        """Restore device selections from saved config."""
        output_devices = self.audio.get_output_devices()
        device_names = {name: idx for idx, name, _ in output_devices}

        # Speaker
        speaker_set = False
        if self.config.speaker_device_name and self.config.speaker_device_name in device_names:
            idx = device_names[self.config.speaker_device_name]
            self.audio.set_speaker_device(idx)
            self.speaker_dropdown.set(self.config.speaker_device_name)
            self.speaker_status.set_status(True, f"Speaker: OK")
            speaker_set = True
        elif self.config.speaker_device_index is not None:
            try:
                self.audio.set_speaker_device(self.config.speaker_device_index)
                for idx, name, _ in output_devices:
                    if idx == self.config.speaker_device_index:
                        self.speaker_dropdown.set(name)
                        break
                self.speaker_status.set_status(True, "Speaker: OK")
                speaker_set = True
            except Exception:
                pass

        if not speaker_set:
            # Try to use default device
            default = self.audio.get_default_output_device()
            if default is not None:
                self.audio.set_speaker_device(default)
                for idx, name, _ in output_devices:
                    if idx == default:
                        self.speaker_dropdown.set(name)
                        self.config.speaker_device_index = default
                        self.config.speaker_device_name = name
                        break
                self.speaker_status.set_status(True, "Speaker: OK")

        # Cable
        if self.config.cable_device_name and self.config.cable_device_name in device_names:
            idx = device_names[self.config.cable_device_name]
            self.audio.set_cable_device(idx)
            self.cable_dropdown.set(self.config.cable_device_name)
            self.cable_status.set_status(True, "Virtual Mic: OK")
        elif self.config.cable_device_index is not None:
            try:
                self.audio.set_cable_device(self.config.cable_device_index)
                for idx, name, _ in output_devices:
                    if idx == self.config.cable_device_index:
                        self.cable_dropdown.set(name)
                        break
                self.cable_status.set_status(True, "Virtual Mic: OK")
            except Exception:
                pass

        # Mic
        if self.config.mic_device_name:
            input_devices = self.audio.get_input_devices()
            input_names = {name: idx for idx, name, _ in input_devices}
            if self.config.mic_device_name in input_names:
                idx = input_names[self.config.mic_device_name]
                self.audio.set_mic_device(idx)
                self.audio.mic_volume = self.config.mic_volume
                self.mic_dropdown.set(self.config.mic_device_name)
                self.mic_status.set_status(True, "Mic: Active")

        # MIDI
        if self.config.midi_device_name:
            midi_devices = self.midi.get_input_devices()
            if self.config.midi_device_name in midi_devices:
                if self.midi.connect(self.config.midi_device_name):
                    self.midi_dropdown.set(self.config.midi_device_name)
                    self.midi_status.set_status(True, f"MIDI: Connected")

    def _get_widget_for_pad(self, pad_id: int):
        """Return the SoundPad widget if the pad is currently on-screen, else None."""
        start_idx = self.current_page * 16
        if start_idx <= pad_id < start_idx + 16:
            return self.pad_widgets[pad_id - start_idx]
        return None

    def _load_pad_configs(self):
        """Load pad configs and preload sounds."""
        # Only update visual display for the active page, but preload everything
        for i, pad_config in enumerate(self.config.pads):
            if pad_config.has_sound:
                self.audio.preload_sound(pad_config.sound_file)
        self._update_page_ui()

    # ── Device Change Handlers ─────────────────────────────────────────────

    def _on_midi_device_change(self, value):
        """Handle MIDI device selection."""
        if value in ("No MIDI devices found", ""):
            return
        if self.midi.connect(value):
            self.config.midi_device_name = value
            self.midi_status.set_status(True, "MIDI: Connected")
            self.config.save()
        else:
            self.midi_status.set_status(False, "MIDI: Failed")

    def _on_speaker_change(self, value):
        """Handle speaker device selection."""
        if value in ("No devices found", ""):
            return
        device_idx = self._output_device_map.get(value)
        if device_idx is not None:
            self.audio.set_speaker_device(device_idx)
            self.config.speaker_device_index = device_idx
            self.config.speaker_device_name = value
            self.speaker_status.set_status(True, "Speaker: OK")
            self.config.save()

    def _on_cable_change(self, value):
        """Handle virtual cable device selection."""
        if value == "None":
            self.audio.set_cable_device(None)
            self.config.cable_device_index = None
            self.config.cable_device_name = None
            self.cable_status.set_status(False, "Virtual Mic: Not set")
        else:
            device_idx = self._output_device_map.get(value)
            if device_idx is not None:
                self.audio.set_cable_device(device_idx)
                self.config.cable_device_index = device_idx
                self.config.cable_device_name = value
                self.cable_status.set_status(True, "Virtual Mic: OK")
        self.config.save()

    def _on_mic_change(self, value):
        """Handle microphone device selection."""
        if value == "None":
            self.audio.set_mic_device(None)
            self.config.mic_device_index = None
            self.config.mic_device_name = None
            self.mic_status.set_status(False, "Mic: Not set")
        else:
            device_idx = self._input_device_map.get(value)
            if device_idx is not None:
                self.audio.set_mic_device(device_idx)
                self.config.mic_device_index = device_idx
                self.config.mic_device_name = value
                self.mic_status.set_status(True, "Mic: Active")
        self.config.save()

    def _on_mic_volume_change(self, value):
        """Handle mic volume slider change."""
        vol = float(value)
        self.audio.mic_volume = vol
        self.config.mic_volume = vol
        self.mic_vol_label.configure(text=f"{int(vol * 100)}%")

    def _on_master_volume_change(self, value):
        """Handle master volume slider change."""
        vol = float(value)
        self.audio.master_volume = vol
        self.config.master_volume = vol
        self.master_vol_label.configure(text=f"{int(vol * 100)}%")

    def _on_startup_toggle(self):
        """Handle toggle of 'Run on Startup'."""
        enable = self.startup_var.get()
        self.config.run_on_startup = enable
        self.config.save()
        set_run_on_startup(enable)

    def _on_minimize_toggle(self):
        """Handle toggle of 'Minimize to Tray on Close'."""
        self.config.minimize_to_tray = self.minimize_var.get()
        self.config.save()

    # ── Pad Actions ────────────────────────────────────────────────────────

    def play_pad(self, pad_id: int):
        """Play the sound assigned to a pad."""
        config = self.config.pads[pad_id]
        if not config.has_sound:
            return

        self.audio.play(pad_id, config.sound_file, config.volume)
        widget = self._get_widget_for_pad(pad_id)
        if widget:
            widget.set_playing(True)

        # Schedule a check for when the sound finishes based on file duration
        sound_data = self.audio.sound_cache.get(config.sound_file)
        if sound_data is not None:
            from audio_engine import CANONICAL_RATE
            duration_ms = int(len(sound_data) / CANONICAL_RATE * 1000) + 100
            self.after(duration_ms, lambda pid=pad_id: self._check_pad_finished(pid))

    def _check_pad_finished(self, pad_id: int):
        """Check if a pad's sound has finished playing."""
        if not self.audio.is_playing(pad_id):
            widget = self._get_widget_for_pad(pad_id)
            if widget:
                widget.set_playing(False)

    def assign_sound(self, pad_id: int, file_path: str):
        """Assign a sound file to a pad."""
        # Preload the sound
        if not self.audio.preload_sound(file_path):
            messagebox.showerror("Error", f"Failed to load audio file:\n{file_path}")
            return

        config = self.config.pads[pad_id]
        config.sound_file = file_path
        config.display_name = os.path.splitext(os.path.basename(file_path))[0]
        
        # Auto-assign a default MIDI note in the range C3-C5 (48-72) if not set
        if config.midi_note is None:
            for note in range(48, 73):
                if self.config.get_pad_for_midi_note(note) is None:
                    config.midi_note = note
                    break

        widget = self._get_widget_for_pad(pad_id)
        if widget:
            widget.update_display(config)
        self.config.save()

    def clear_pad(self, pad_id: int):
        """Clear a pad's sound and MIDI assignment."""
        self.audio.stop(pad_id)
        config = self.config.pads[pad_id]
        config.sound_file = None
        config.midi_note = None
        config.display_name = ""
        config.volume = 1.0
        widget = self._get_widget_for_pad(pad_id)
        if widget:
            widget.update_display(config)
        self.config.save()

    def start_midi_learn(self, pad_id: int):
        """Enter MIDI learn mode for a pad."""
        if not self.midi.is_connected:
            messagebox.showwarning("No MIDI Device", "Please connect a MIDI device first.")
            return

        # Cancel any existing learn
        if self._learning_pad is not None:
            old_widget = self._get_widget_for_pad(self._learning_pad)
            if old_widget:
                old_widget.set_learning(False)

        self._learning_pad = pad_id
        widget = self._get_widget_for_pad(pad_id)
        if widget:
            widget.set_learning(True)

        def on_learn(note: int):
            # This runs in the MIDI thread — schedule UI update
            self.after(0, lambda: self._complete_midi_learn(pad_id, note))

        self.midi.start_learn(on_learn)

    def _complete_midi_learn(self, pad_id: int, note: int):
        """Complete MIDI learn — assign the note to the pad."""
        # Check if another pad already has this note
        existing = self.config.get_pad_for_midi_note(note)
        if existing is not None and existing != pad_id:
            # Unassign from the other pad
            self.config.pads[existing].midi_note = None
            old_widget = self._get_widget_for_pad(existing)
            if old_widget:
                old_widget.update_display(self.config.pads[existing])

        self.config.pads[pad_id].midi_note = note
        self._learning_pad = None
        widget = self._get_widget_for_pad(pad_id)
        if widget:
            widget.set_learning(False)
            widget.update_display(self.config.pads[pad_id])
        self.config.save()

    # ── MIDI Input Handler ─────────────────────────────────────────────────

    def _on_midi_note(self, note: int, velocity: int):
        """
        Called from the MIDI thread when a note-on is received.
        Schedules UI update on the main thread.
        """
        self.after(0, lambda: self._handle_midi_note(note, velocity))

    def _handle_midi_note(self, note: int, velocity: int):
        """Handle MIDI note on the main thread."""
        pad_id = self.config.get_pad_for_midi_note(note)
        if pad_id is not None:
            self.play_pad(pad_id)

    # ── Polling ────────────────────────────────────────────────────────────

    def _poll_finished_sounds(self):
        """Poll the finished queue and update pad visuals."""
        while not self.audio.finished_queue.empty():
            try:
                pad_id = self.audio.finished_queue.get_nowait()
                widget = self._get_widget_for_pad(pad_id)
                if widget:
                    widget.set_playing(False)
            except Exception:
                break
        self.after(50, self._poll_finished_sounds)

    # ── Stop All ───────────────────────────────────────────────────────────

    def _stop_all(self):
        """Stop all playing sounds."""
        self.audio.stop_all()
        for widget in self.pad_widgets:
            widget.set_playing(False)

    # ── Shutdown & Tray ────────────────────────────────────────────────────

    def _on_close(self):
        """Hide window to system tray instead of closing, if enabled."""
        if self.config.minimize_to_tray:
            self.withdraw()
            self.tray.start()
        else:
            self.quit_app()

    def show_window(self):
        """Restore window from system tray."""
        self.deiconify()
        self.focus_force()

    def quit_app(self):
        """Fully exit the application."""
        self.config.save()
        self.audio.shutdown()
        self.midi.shutdown()
        self.destroy()
