import threading
import pystray
from PIL import Image, ImageDraw
from pystray import MenuItem as item
import os
import sys

def get_icon_path():
    """Get the path to the icon, handling PyInstaller's _MEIPASS."""
    if hasattr(sys, '_MEIPASS'):
        return os.path.join(sys._MEIPASS, 'icon.ico')
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), 'icon.ico')

class TrayManager:
    def __init__(self, app, on_quit):
        self.app = app
        self.on_quit = on_quit
        self.icon = None
        self.thread = None

    def get_image(self):
        """Get the tray icon image from file, or generate a default one."""
        icon_path = get_icon_path()
        if os.path.exists(icon_path):
            try:
                return Image.open(icon_path)
            except Exception:
                pass
        
        # Fallback to generated icon
        width = 64
        height = 64
        color1 = (124, 58, 237)  # Accent purple
        color2 = (6, 182, 212)   # Accent cyan

        image = Image.new('RGB', (width, height), color1)
        dc = ImageDraw.Draw(image)
        dc.rectangle(
            (width // 4, height // 4, width * 3 // 4, height * 3 // 4),
            fill=color2)
        return image

    def start(self):
        """Start the tray icon in a background thread."""
        if self.thread and self.thread.is_alive():
            return

        menu = pystray.Menu(
            item('Show Window', self._on_show),
            item('Quit', self._on_quit)
        )

        self.icon = pystray.Icon("soundboard", self.get_image(), "MIDI Soundboard", menu)
        # Double click default action
        self.icon.HAS_DEFAULT_ACTION = True
        
        # Override the default action (double click) to show window
        # Pystray uses the first menu item as default if HAS_DEFAULT_ACTION is set.

        self.thread = threading.Thread(target=self.icon.run, daemon=True)
        self.thread.start()

    def _on_show(self, icon, item):
        """Called when the user clicks 'Show Window'."""
        # Use .after to safely interact with Tkinter from this background thread
        self.app.after(0, self.app.show_window)

    def _on_quit(self, icon, item):
        """Called when the user clicks 'Quit'."""
        self.icon.stop()
        self.app.after(0, self.on_quit)
