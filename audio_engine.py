"""
Audio engine for the MIDI Soundboard.
Handles dual-output playback (speaker + virtual microphone via VB-Cable),
mic passthrough (mix real mic into cable output), sound loading, mixing,
and volume control.
"""

import threading
import queue
import os
from typing import Optional, List, Tuple, Dict, Callable
from pathlib import Path

import numpy as np
import sounddevice as sd


# ── Constants ──────────────────────────────────────────────────────────────────

CANONICAL_RATE = 48000  # Store audio at this rate; resample per-stream as needed
CHANNELS = 2
BLOCK_SIZE = 512        # ~10.7 ms at 48000 Hz — low latency
DTYPE = np.float32


# ── Sound Loading ──────────────────────────────────────────────────────────────

def load_sound_file(file_path: str, target_rate: int = CANONICAL_RATE) -> Optional[np.ndarray]:
    """
    Load an audio file and return it as a float32 numpy array
    with shape (samples, 2) at the given sample rate, stereo.

    Supports .wav, .flac, .ogg via soundfile, and .mp3 via pydub (requires ffmpeg).
    """
    ext = Path(file_path).suffix.lower()

    if ext in ('.wav', '.flac', '.ogg'):
        data = _load_with_soundfile(file_path, target_rate)
        if data is not None:
            return data
        return _load_with_pydub(file_path, target_rate)
    elif ext in ('.mp3', '.m4a', '.aac', '.wma'):
        return _load_with_pydub(file_path, target_rate)
    else:
        # Try soundfile first, then pydub
        data = _load_with_soundfile(file_path, target_rate)
        if data is not None:
            return data
        return _load_with_pydub(file_path, target_rate)


def _load_with_soundfile(file_path: str, target_rate: int) -> Optional[np.ndarray]:
    """Load audio using soundfile (no ffmpeg needed for wav/flac/ogg)."""
    try:
        import soundfile as sf
        data, sr = sf.read(file_path, dtype='float32')

        # Convert mono to stereo
        if data.ndim == 1:
            data = np.column_stack([data, data])

        # Take only first 2 channels if multi-channel
        if data.shape[1] > 2:
            data = data[:, :2]

        # Resample if needed
        if sr != target_rate:
            data = _resample(data, sr, target_rate)

        return data.astype(DTYPE)
    except Exception as e:
        print(f"soundfile failed to load '{file_path}': {e}")
        return None


def _load_with_pydub(file_path: str, target_rate: int) -> Optional[np.ndarray]:
    """Load audio using pydub (requires ffmpeg for mp3)."""
    try:
        from pydub import AudioSegment

        seg = AudioSegment.from_file(file_path)
        seg = seg.set_frame_rate(target_rate).set_channels(CHANNELS).set_sample_width(2)

        samples = np.array(seg.get_array_of_samples(), dtype=np.float32)
        samples = samples.reshape((-1, CHANNELS)) / 32768.0

        return samples.astype(DTYPE)
    except Exception as e:
        print(f"pydub failed to load '{file_path}': {e}")
        return None


def _resample(data: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
    """Simple linear-interpolation resample."""
    if orig_sr == target_sr:
        return data
    ratio = target_sr / orig_sr
    new_length = int(len(data) * ratio)
    indices = np.linspace(0, len(data) - 1, new_length)
    resampled = np.zeros((new_length, data.shape[1]), dtype=DTYPE)
    for ch in range(data.shape[1]):
        resampled[:, ch] = np.interp(indices, np.arange(len(data)), data[:, ch])
    return resampled


# ── Ring Buffer ────────────────────────────────────────────────────────────────

class RingBuffer:
    """Thread-safe ring buffer for streaming mic audio between callbacks."""

    def __init__(self, capacity: int = 48000, channels: int = CHANNELS):
        self.buffer = np.zeros((capacity, channels), dtype=DTYPE)
        self.capacity = capacity
        self.write_idx = 0
        self.read_idx = 0
        self.lock = threading.Lock()

    def write(self, data: np.ndarray):
        """Write audio frames into the buffer."""
        with self.lock:
            n = len(data)
            if n == 0:
                return
            # If data is larger than capacity, only keep the latest
            if n >= self.capacity:
                data = data[-self.capacity:]
                n = self.capacity

            end = self.write_idx + n
            if end <= self.capacity:
                self.buffer[self.write_idx:end] = data
            else:
                first_part = self.capacity - self.write_idx
                self.buffer[self.write_idx:] = data[:first_part]
                self.buffer[:n - first_part] = data[first_part:]
            self.write_idx = end % self.capacity

    def read(self, n: int) -> np.ndarray:
        """
        Read up to n frames from the buffer.
        Returns exactly n frames (zero-padded if not enough data available).
        """
        out = np.zeros((n, self.buffer.shape[1]), dtype=DTYPE)
        with self.lock:
            available = (self.write_idx - self.read_idx) % self.capacity

            # ── Latency Fix ──
            # If input and output clocks drift, the buffer can accumulate data
            # causing high latency. Cap the maximum buffered frames (e.g., ~85ms at 48kHz).
            max_latency_frames = 4096
            if available > max_latency_frames:
                # Advance read pointer to drop old data
                self.read_idx = (self.write_idx - max_latency_frames) % self.capacity
                available = max_latency_frames

            to_read = min(n, available)
            if to_read == 0:
                return out

            end = self.read_idx + to_read
            if end <= self.capacity:
                out[:to_read] = self.buffer[self.read_idx:end]
            else:
                first_part = self.capacity - self.read_idx
                out[:first_part] = self.buffer[self.read_idx:]
                out[first_part:to_read] = self.buffer[:to_read - first_part]
            self.read_idx = end % self.capacity
        return out


# ── Active Sound ───────────────────────────────────────────────────────────────

class ActiveSound:
    """Represents a sound currently being played across one or two streams."""

    def __init__(self, stream_data: list, volume: float, pad_id: int):
        """
        stream_data: [speaker_audio_or_None, cable_audio_or_None]
        Each entry is a numpy array resampled to that stream's rate, or None
        if that stream is inactive.
        """
        self.stream_data = stream_data
        self.volume = volume
        self.pad_id = pad_id
        self.positions = [0, 0]
        # Mark streams with no data as already finished
        self.finished = [stream_data[0] is None, stream_data[1] is None]

    def is_fully_finished(self) -> bool:
        return all(self.finished)


# ── Audio Engine ───────────────────────────────────────────────────────────────

class AudioEngine:
    """
    Manages dual-output audio playback with optional mic passthrough.
    Plays sounds simultaneously to a speaker device and a virtual cable device.
    Can capture mic input and mix it into the cable output so voice chat apps
    hear both your voice and soundboard sounds.
    """

    def __init__(self):
        # Output devices
        self.speaker_device: Optional[int] = None
        self.cable_device: Optional[int] = None
        self.speaker_stream: Optional[sd.OutputStream] = None
        self.cable_stream: Optional[sd.OutputStream] = None
        self.speaker_rate: int = CANONICAL_RATE
        self.cable_rate: int = CANONICAL_RATE

        # Mic input (for passthrough mixing into cable output)
        self.mic_device: Optional[int] = None
        self.mic_stream: Optional[sd.InputStream] = None
        self.mic_rate: int = CANONICAL_RATE
        self.mic_volume: float = 1.0
        self.mic_buffer: Optional[RingBuffer] = None

        self.master_volume: float = 0.8
        self.active_sounds: Dict[int, ActiveSound] = {}
        self.sound_cache: Dict[str, np.ndarray] = {}           # file -> data at CANONICAL_RATE
        self.resampled_cache: Dict[tuple, np.ndarray] = {}     # (file, rate) -> resampled data
        self.lock = threading.Lock()

        # Queue for notifying UI when sounds finish
        self.finished_queue: queue.Queue = queue.Queue()

        # Callback for pad playing state changes
        self.on_pad_playing: Optional[Callable[[int, bool], None]] = None

    # ── Device Enumeration ─────────────────────────────────────────────────

    @staticmethod
    def get_output_devices() -> List[Tuple[int, str, int]]:
        """
        Return list of output audio devices as (index, name, max_channels).
        Filters to WASAPI devices only (lowest latency on Windows) to avoid
        showing duplicates from MME, DirectSound, and WDM-KS APIs.
        Falls back to all output devices if WASAPI is not available.
        """
        devices = sd.query_devices()
        host_apis = sd.query_hostapis()

        # Find the WASAPI host API index
        wasapi_idx = None
        for i, api in enumerate(host_apis):
            if 'wasapi' in api['name'].lower():
                wasapi_idx = i
                break

        output_devices = []
        for i, dev in enumerate(devices):
            if dev['max_output_channels'] > 0:
                if wasapi_idx is not None and dev['hostapi'] != wasapi_idx:
                    continue
                output_devices.append((i, dev['name'], dev['max_output_channels']))

        if not output_devices:
            for i, dev in enumerate(devices):
                if dev['max_output_channels'] > 0:
                    output_devices.append((i, dev['name'], dev['max_output_channels']))

        return output_devices

    @staticmethod
    def get_input_devices() -> List[Tuple[int, str, int]]:
        """
        Return list of input (microphone) audio devices as (index, name, max_channels).
        Filters to WASAPI devices only, excluding virtual cable loopback devices.
        """
        devices = sd.query_devices()
        host_apis = sd.query_hostapis()

        wasapi_idx = None
        for i, api in enumerate(host_apis):
            if 'wasapi' in api['name'].lower():
                wasapi_idx = i
                break

        input_devices = []
        for i, dev in enumerate(devices):
            if dev['max_input_channels'] > 0:
                if wasapi_idx is not None and dev['hostapi'] != wasapi_idx:
                    continue
                input_devices.append((i, dev['name'], dev['max_input_channels']))

        if not input_devices:
            for i, dev in enumerate(devices):
                if dev['max_input_channels'] > 0:
                    input_devices.append((i, dev['name'], dev['max_input_channels']))

        return input_devices

    @staticmethod
    def find_device_by_name(name: str) -> Optional[int]:
        """Find device index by name substring match."""
        devices = sd.query_devices()
        for i, dev in enumerate(devices):
            if name.lower() in dev['name'].lower() and dev['max_output_channels'] > 0:
                return i
        return None

    @staticmethod
    def get_default_output_device() -> Optional[int]:
        """Get the default output device index."""
        try:
            default = sd.default.device[1]  # output device
            if default is not None and default >= 0:
                return int(default)
        except Exception:
            pass
        return None

    # ── Sound Cache ────────────────────────────────────────────────────────

    def load_sound(self, file_path: str) -> Optional[np.ndarray]:
        """Load a sound file into the cache at the canonical rate."""
        if file_path in self.sound_cache:
            return self.sound_cache[file_path]

        data = load_sound_file(file_path, CANONICAL_RATE)
        if data is not None:
            self.sound_cache[file_path] = data
        return data

    def _get_resampled(self, file_path: str, target_rate: int) -> Optional[np.ndarray]:
        """Get audio data resampled to a specific rate, with caching."""
        key = (file_path, target_rate)
        if key in self.resampled_cache:
            return self.resampled_cache[key]

        base_data = self.sound_cache.get(file_path)
        if base_data is None:
            return None

        if CANONICAL_RATE == target_rate:
            self.resampled_cache[key] = base_data
            return base_data

        resampled = _resample(base_data, CANONICAL_RATE, target_rate)
        self.resampled_cache[key] = resampled
        return resampled

    def preload_sound(self, file_path: str) -> bool:
        """Preload a sound file. Returns True if successful."""
        return self.load_sound(file_path) is not None

    def clear_cache(self):
        """Clear the sound caches."""
        self.sound_cache.clear()
        self.resampled_cache.clear()

    # ── Stream Management ──────────────────────────────────────────────────

    def set_speaker_device(self, device_index: Optional[int]):
        """Set the speaker output device and restart streams."""
        self.speaker_device = device_index
        self._restart_streams()

    def set_cable_device(self, device_index: Optional[int]):
        """Set the virtual cable output device and restart streams."""
        self.cable_device = device_index
        self._restart_streams()

    def set_mic_device(self, device_index: Optional[int]):
        """Set the microphone input device and restart mic stream."""
        self.mic_device = device_index
        self._restart_mic_stream()

    def _restart_streams(self):
        """Stop existing streams and start new ones with current device settings."""
        self._stop_streams()
        self._start_streams()
        # Restart mic too since it depends on cable rate
        self._restart_mic_stream()

    def _restart_mic_stream(self):
        """Stop and restart the mic input stream."""
        self._stop_mic_stream()
        self._start_mic_stream()

    def _start_streams(self):
        """Start output streams for configured devices, using each device's native sample rate."""
        if self.speaker_device is not None:
            try:
                dev_info = sd.query_devices(self.speaker_device)
                self.speaker_rate = int(dev_info['default_samplerate'])
                self.speaker_stream = sd.OutputStream(
                    device=self.speaker_device,
                    samplerate=self.speaker_rate,
                    channels=CHANNELS,
                    dtype=DTYPE,
                    blocksize=BLOCK_SIZE,
                    callback=self._make_callback(0),
                )
                self.speaker_stream.start()
            except Exception as e:
                print(f"Failed to start speaker stream: {e}")
                self.speaker_stream = None

        if self.cable_device is not None:
            try:
                dev_info = sd.query_devices(self.cable_device)
                self.cable_rate = int(dev_info['default_samplerate'])
                self.cable_stream = sd.OutputStream(
                    device=self.cable_device,
                    samplerate=self.cable_rate,
                    channels=CHANNELS,
                    dtype=DTYPE,
                    blocksize=BLOCK_SIZE,
                    callback=self._make_callback(1),
                )
                self.cable_stream.start()
            except Exception as e:
                print(f"Failed to start cable stream: {e}")
                self.cable_stream = None

    def _start_mic_stream(self):
        """Start the microphone input stream for passthrough mixing."""
        if self.mic_device is None:
            return

        try:
            dev_info = sd.query_devices(self.mic_device)
            mic_channels = min(int(dev_info['max_input_channels']), CHANNELS)
            native_rate = int(dev_info['default_samplerate'])

            # Try to open at the cable rate for seamless mixing
            target_rate = self.cable_rate if self.cable_stream else native_rate

            try:
                self.mic_stream = sd.InputStream(
                    device=self.mic_device,
                    samplerate=target_rate,
                    channels=mic_channels,
                    dtype=DTYPE,
                    blocksize=BLOCK_SIZE,
                    callback=self._mic_callback,
                )
                self.mic_rate = target_rate
            except Exception:
                # Fall back to native rate
                self.mic_stream = sd.InputStream(
                    device=self.mic_device,
                    samplerate=native_rate,
                    channels=mic_channels,
                    dtype=DTYPE,
                    blocksize=BLOCK_SIZE,
                    callback=self._mic_callback,
                )
                self.mic_rate = native_rate

            # Create ring buffer (1 second capacity)
            self.mic_buffer = RingBuffer(capacity=self.cable_rate, channels=CHANNELS)
            self.mic_stream.start()
        except Exception as e:
            print(f"Failed to start mic stream: {e}")
            self.mic_stream = None
            self.mic_buffer = None

    def _stop_streams(self):
        """Stop and close output streams."""
        for stream in [self.speaker_stream, self.cable_stream]:
            if stream is not None:
                try:
                    stream.stop()
                    stream.close()
                except Exception:
                    pass
        self.speaker_stream = None
        self.cable_stream = None

    def _stop_mic_stream(self):
        """Stop and close the mic input stream."""
        if self.mic_stream is not None:
            try:
                self.mic_stream.stop()
                self.mic_stream.close()
            except Exception:
                pass
            self.mic_stream = None
            self.mic_buffer = None

    # ── Mic Input Callback ─────────────────────────────────────────────────

    def _mic_callback(self, indata: np.ndarray, frames: int, time_info, status):
        """Receive mic audio and write to the ring buffer."""
        if self.mic_buffer is None:
            return

        data = indata.copy()

        # Convert mono mic to stereo
        if data.ndim == 1 or data.shape[1] == 1:
            if data.ndim == 1:
                data = data.reshape(-1, 1)
            data = np.column_stack([data, data])

        # Resample if mic rate differs from cable rate
        if self.mic_rate != self.cable_rate:
            data = _resample(data, self.mic_rate, self.cable_rate)

        self.mic_buffer.write(data)

    # ── Audio Output Callback ──────────────────────────────────────────────

    def _make_callback(self, stream_idx: int):
        """
        Create an audio callback for a specific output stream.
        stream_idx: 0 = speaker, 1 = cable
        """
        def callback(outdata: np.ndarray, frames: int, time_info, status):
            if status:
                pass  # Silently ignore xruns

            outdata[:] = 0  # Start with silence
            finished_pads = []

            # Mix in soundboard sounds
            with self.lock:
                for pad_id, sound in list(self.active_sounds.items()):
                    if sound.finished[stream_idx]:
                        continue

                    data = sound.stream_data[stream_idx]
                    if data is None:
                        sound.finished[stream_idx] = True
                        if sound.is_fully_finished():
                            finished_pads.append(pad_id)
                        continue

                    pos = sound.positions[stream_idx]
                    end_pos = pos + frames
                    data_len = len(data)

                    if pos >= data_len:
                        sound.finished[stream_idx] = True
                        if sound.is_fully_finished():
                            finished_pads.append(pad_id)
                        continue

                    # Get the chunk to play
                    chunk = data[pos:min(end_pos, data_len)]
                    chunk_len = len(chunk)

                    # Apply volume and mix into output
                    volume = sound.volume * self.master_volume
                    outdata[:chunk_len] += chunk * volume

                    # Advance position for this stream
                    sound.positions[stream_idx] = end_pos

                    # Mark finished if we've reached the end
                    if end_pos >= data_len:
                        sound.finished[stream_idx] = True
                        if sound.is_fully_finished():
                            finished_pads.append(pad_id)

                # Remove fully-finished sounds
                for pad_id in finished_pads:
                    del self.active_sounds[pad_id]

            # For cable stream only: mix in mic passthrough audio
            if stream_idx == 1 and self.mic_buffer is not None:
                mic_data = self.mic_buffer.read(frames)
                outdata[:] += mic_data * self.mic_volume

            # Clamp to prevent clipping
            np.clip(outdata, -1.0, 1.0, out=outdata)

            # Notify UI about finished sounds (thread-safe via queue)
            for pad_id in finished_pads:
                self.finished_queue.put(pad_id)

        return callback

    # ── Playback Control ───────────────────────────────────────────────────

    def play(self, pad_id: int, file_path: str, volume: float = 1.0):
        """
        Play a sound on a pad. If the pad is already playing, restart from beginning.
        Resamples audio to each stream's native sample rate as needed.
        """
        # Ensure the base sound is loaded
        if self.load_sound(file_path) is None:
            return

        # Prepare per-stream audio data (resampled to each stream's rate)
        stream_data: list = [None, None]

        if self.speaker_stream is not None:
            stream_data[0] = self._get_resampled(file_path, self.speaker_rate)
        if self.cable_stream is not None:
            stream_data[1] = self._get_resampled(file_path, self.cable_rate)

        if stream_data[0] is None and stream_data[1] is None:
            return  # No output devices

        with self.lock:
            self.active_sounds[pad_id] = ActiveSound(stream_data, volume, pad_id)

    def stop(self, pad_id: int):
        """Stop a specific pad's sound."""
        with self.lock:
            if pad_id in self.active_sounds:
                del self.active_sounds[pad_id]
                self.finished_queue.put(pad_id)

    def stop_all(self):
        """Stop all sounds."""
        with self.lock:
            pads = list(self.active_sounds.keys())
            self.active_sounds.clear()
        for pad_id in pads:
            self.finished_queue.put(pad_id)

    def is_playing(self, pad_id: int) -> bool:
        """Check if a pad is currently playing."""
        with self.lock:
            return pad_id in self.active_sounds

    # ── Lifecycle ──────────────────────────────────────────────────────────

    def shutdown(self):
        """Clean shutdown: stop all sounds and close all streams."""
        self.stop_all()
        self._stop_mic_stream()
        self._stop_streams()
        self.sound_cache.clear()
        self.resampled_cache.clear()
