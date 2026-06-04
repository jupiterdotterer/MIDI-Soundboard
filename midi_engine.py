"""
MIDI engine for the MIDI Soundboard.
Handles MIDI input device enumeration, connection, and note callbacks.
Works at the OS level — receives MIDI input even when the app window is not focused.
"""

import threading
from typing import Optional, List, Callable

import rtmidi


class MidiEngine:
    """
    Manages MIDI input using python-rtmidi.
    Receives MIDI messages in a background thread (OS-level),
    so messages are captured even when the application is not in focus.
    """

    def __init__(self):
        self._midi_in: Optional[rtmidi.MidiIn] = None
        self._connected = False
        self._port_name: Optional[str] = None

        # Callback for note-on events: fn(note: int, velocity: int)
        self.note_on_callback: Optional[Callable[[int, int], None]] = None

        # One-shot callback for MIDI learn mode: fn(note: int)
        self._learn_callback: Optional[Callable[[int], None]] = None
        self._learn_lock = threading.Lock()

    # ── Device Enumeration ─────────────────────────────────────────────────

    @staticmethod
    def get_input_devices() -> List[str]:
        """Return list of available MIDI input device names."""
        try:
            midi_in = rtmidi.MidiIn()
            ports = []
            for i in range(midi_in.get_port_count()):
                ports.append(midi_in.get_port_name(i))
            del midi_in
            return ports
        except Exception as e:
            print(f"Error enumerating MIDI devices: {e}")
            return []

    # ── Connection ─────────────────────────────────────────────────────────

    def connect(self, port_name: str) -> bool:
        """
        Connect to a MIDI input device by name.
        Returns True if successful.
        """
        self.disconnect()

        try:
            self._midi_in = rtmidi.MidiIn()
            ports = []
            for i in range(self._midi_in.get_port_count()):
                ports.append(self._midi_in.get_port_name(i))

            # Find the port index by name
            port_index = None
            for i, name in enumerate(ports):
                if name == port_name:
                    port_index = i
                    break

            if port_index is None:
                # Try partial match
                for i, name in enumerate(ports):
                    if port_name.lower() in name.lower():
                        port_index = i
                        break

            if port_index is None:
                print(f"MIDI device '{port_name}' not found")
                self._midi_in = None
                return False

            self._midi_in.open_port(port_index)
            self._midi_in.set_callback(self._midi_callback)
            self._connected = True
            self._port_name = port_name
            print(f"Connected to MIDI device: {port_name}")
            return True

        except Exception as e:
            print(f"Error connecting to MIDI device '{port_name}': {e}")
            self._midi_in = None
            self._connected = False
            return False

    def disconnect(self):
        """Disconnect from the current MIDI device."""
        if self._midi_in is not None:
            try:
                if self._connected:
                    self._midi_in.close_port()
            except Exception:
                pass
            self._midi_in = None
        self._connected = False
        self._port_name = None

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def connected_device(self) -> Optional[str]:
        return self._port_name if self._connected else None

    # ── MIDI Learn ─────────────────────────────────────────────────────────

    def start_learn(self, callback: Callable[[int], None]):
        """
        Enter MIDI learn mode. The next note-on event will trigger the
        callback with the note number, then learn mode is exited.
        """
        with self._learn_lock:
            self._learn_callback = callback

    def cancel_learn(self):
        """Cancel MIDI learn mode."""
        with self._learn_lock:
            self._learn_callback = None

    @property
    def is_learning(self) -> bool:
        with self._learn_lock:
            return self._learn_callback is not None

    # ── MIDI Callback ──────────────────────────────────────────────────────

    def _midi_callback(self, event, data=None):
        """
        Called by python-rtmidi in a background thread when MIDI data arrives.
        Parses Note On messages and dispatches to registered callbacks.
        """
        message, delta_time = event
        if len(message) < 3:
            return

        status = message[0]
        note = message[1]
        velocity = message[2]

        # Note On: status byte 0x90-0x9F (channel 1-16)
        is_note_on = (status & 0xF0) == 0x90 and velocity > 0

        if is_note_on:
            # Check learn mode first (one-shot)
            with self._learn_lock:
                if self._learn_callback is not None:
                    learn_cb = self._learn_callback
                    self._learn_callback = None
                    try:
                        learn_cb(note)
                    except Exception as e:
                        print(f"MIDI learn callback error: {e}")
                    return

            # Normal note-on dispatch
            if self.note_on_callback is not None:
                try:
                    self.note_on_callback(note, velocity)
                except Exception as e:
                    print(f"MIDI note callback error: {e}")

    # ── Lifecycle ──────────────────────────────────────────────────────────

    def shutdown(self):
        """Clean shutdown."""
        self.cancel_learn()
        self.disconnect()
