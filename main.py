"""
MIDI Soundboard — Entry Point
Initializes all engines, loads config, and launches the UI.
"""

import sys
import os


def main():
    import multiprocessing
    multiprocessing.freeze_support()

    # Suppress console windows spawned by subprocesses (like ffmpeg from pydub) on Windows
    if os.name == 'nt':
        import subprocess
        original_popen = subprocess.Popen
        def patched_popen(*args, **kwargs):
            kwargs['creationflags'] = kwargs.get('creationflags', 0) | subprocess.CREATE_NO_WINDOW
            return original_popen(*args, **kwargs)
        subprocess.Popen = patched_popen

    # Ensure the working directory is the script's directory
    # so config files are saved in the right place
    script_dir = os.path.dirname(os.path.abspath(__file__))
    os.chdir(script_dir)

    print("[*] MIDI Soundboard starting...")
    print(f"    Working directory: {script_dir}")

    # ── Load Configuration ──
    from config import AppConfig
    config = AppConfig.load()
    print("    Config loaded.")

    # ── Initialize Audio Engine ──
    from audio_engine import AudioEngine
    audio = AudioEngine()

    # List available output devices
    devices = audio.get_output_devices()
    print(f"\n    Available audio output devices:")
    for idx, name, channels in devices:
        print(f"      [{idx}] {name} ({channels} ch)")

    # ── Initialize MIDI Engine ──
    from midi_engine import MidiEngine
    midi = MidiEngine()

    # List available MIDI devices
    midi_devices = midi.get_input_devices()
    print(f"\n    Available MIDI input devices:")
    if midi_devices:
        for i, name in enumerate(midi_devices):
            print(f"      [{i}] {name}")
    else:
        print("      (none found)")

    print("\n    Launching UI...")

    # ── Launch UI ──
    from app import SoundboardApp
    app = SoundboardApp(config, audio, midi)
    app.mainloop()

    print("[*] Soundboard closed.")


if __name__ == "__main__":
    main()
