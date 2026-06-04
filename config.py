"""
Configuration persistence for the MIDI Soundboard.
Saves and loads pad assignments, device preferences, and volumes to JSON.
"""

import json
import os
from pathlib import Path
from typing import Optional, List, Dict, Any


# MIDI note name lookup
NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']


def midi_note_to_name(note: int) -> str:
    """Convert MIDI note number (0-127) to note name (e.g., C3, D#4)."""
    if note < 0 or note > 127:
        return "?"
    octave = (note // 12) - 1
    name = NOTE_NAMES[note % 12]
    return f"{name}{octave}"


def note_name_to_midi(name: str) -> Optional[int]:
    """Convert note name (e.g., C3, D#4) to MIDI note number."""
    try:
        # Parse note name and octave
        if '#' in name:
            note_name = name[:2]
            octave = int(name[2:])
        else:
            note_name = name[0]
            octave = int(name[1:])
        note_index = NOTE_NAMES.index(note_name)
        return (octave + 1) * 12 + note_index
    except (ValueError, IndexError):
        return None


class PadConfig:
    """Configuration for a single sound pad."""

    def __init__(self,
                 sound_file: Optional[str] = None,
                 midi_note: Optional[int] = None,
                 volume: float = 1.0,
                 display_name: str = ""):
        self.sound_file = sound_file
        self.midi_note = midi_note
        self.volume = volume
        self.display_name = display_name

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sound_file": self.sound_file,
            "midi_note": self.midi_note,
            "volume": self.volume,
            "display_name": self.display_name,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PadConfig":
        return cls(
            sound_file=data.get("sound_file"),
            midi_note=data.get("midi_note"),
            volume=data.get("volume", 1.0),
            display_name=data.get("display_name", ""),
        )

    @property
    def midi_note_name(self) -> str:
        if self.midi_note is not None:
            return midi_note_to_name(self.midi_note)
        return ""

    @property
    def has_sound(self) -> bool:
        return self.sound_file is not None and os.path.exists(self.sound_file)


# Pad array is dynamically sized based on num_pages * 16


class AppConfig:
    """Application-wide configuration."""

    CONFIG_FILENAME = "soundboard_config.json"

    def __init__(self):
        self.num_pages: int = 1
        self.pads: List[PadConfig] = [PadConfig() for _ in range(self.num_pages * 16)]
        self.midi_device_name: Optional[str] = None
        self.speaker_device_index: Optional[int] = None
        self.speaker_device_name: Optional[str] = None
        self.cable_device_index: Optional[int] = None
        self.cable_device_name: Optional[str] = None
        self.mic_device_index: Optional[int] = None
        self.mic_device_name: Optional[str] = None
        self.mic_volume: float = 1.0
        self.master_volume: float = 0.8
        self.run_on_startup: bool = False
        self.minimize_to_tray: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "num_pages": self.num_pages,
            "pads": [pad.to_dict() for pad in self.pads],
            "midi_device_name": self.midi_device_name,
            "speaker_device_index": self.speaker_device_index,
            "speaker_device_name": self.speaker_device_name,
            "cable_device_index": self.cable_device_index,
            "cable_device_name": self.cable_device_name,
            "mic_device_index": self.mic_device_index,
            "mic_device_name": self.mic_device_name,
            "mic_volume": self.mic_volume,
            "master_volume": self.master_volume,
            "run_on_startup": self.run_on_startup,
            "minimize_to_tray": self.minimize_to_tray,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppConfig":
        config = cls()
        config.num_pages = data.get("num_pages", 1)
        pads_data = data.get("pads", [])
        
        # Ensure we have the correct number of pads allocated
        config.pads = [PadConfig() for _ in range(config.num_pages * 16)]
        
        for i, pad_data in enumerate(pads_data):
            if i < len(config.pads):
                config.pads[i] = PadConfig.from_dict(pad_data)
        config.midi_device_name = data.get("midi_device_name")
        config.speaker_device_index = data.get("speaker_device_index")
        config.speaker_device_name = data.get("speaker_device_name")
        config.cable_device_index = data.get("cable_device_index")
        config.cable_device_name = data.get("cable_device_name")
        config.mic_device_index = data.get("mic_device_index")
        config.mic_device_name = data.get("mic_device_name")
        config.mic_volume = data.get("mic_volume", 1.0)
        config.master_volume = data.get("master_volume", 0.8)
        config.run_on_startup = data.get("run_on_startup", False)
        config.minimize_to_tray = data.get("minimize_to_tray", True)
        return config

    def get_config_path(self) -> Path:
        """Get the config file path (same directory as the script/executable)."""
        import sys
        if getattr(sys, 'frozen', False):
            # Running as compiled executable
            base_dir = Path(sys.executable).parent
        else:
            # Running as a script
            base_dir = Path(__file__).parent
        return base_dir / self.CONFIG_FILENAME

    def save(self):
        """Save configuration to JSON file."""
        config_path = self.get_config_path()
        try:
            with open(config_path, 'w', encoding='utf-8') as f:
                json.dump(self.to_dict(), f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"Error saving config: {e}")

    @classmethod
    def load(cls) -> "AppConfig":
        """Load configuration from JSON file, or create default."""
        config = cls()
        config_path = config.get_config_path()
        if config_path.exists():
            try:
                with open(config_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                config = cls.from_dict(data)
            except Exception as e:
                print(f"Error loading config, using defaults: {e}")
                config = cls()
        return config

    def get_pad_for_midi_note(self, note: int) -> Optional[int]:
        """Find the pad index assigned to a given MIDI note, or None."""
        for i, pad in enumerate(self.pads):
            if pad.midi_note == note:
                return i
        return None
