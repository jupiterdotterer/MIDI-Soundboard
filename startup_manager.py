"""
Manages adding/removing the application to the Windows startup registry.
"""
import winreg
import sys
import os

REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "MIDISoundboard"

def set_run_on_startup(enable: bool):
    """
    Enable or disable the app running on Windows startup.
    When running as a python script, it points to pythonw.exe + script.
    When compiled as an exe, it points to the exe itself.
    """
    try:
        if enable:
            if getattr(sys, 'frozen', False):
                # Running as compiled PyInstaller executable
                exec_path = f'"{sys.executable}"'
            else:
                # Running as python script
                # Use pythonw.exe to avoid flashing a console window
                python_dir = os.path.dirname(sys.executable)
                pythonw = os.path.join(python_dir, 'pythonw.exe')
                script_path = os.path.abspath(sys.argv[0])
                exec_path = f'"{pythonw}" "{script_path}"'
                
            registry_key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PATH, 0,
                                          winreg.KEY_SET_VALUE)
            winreg.SetValueEx(registry_key, APP_NAME, 0, winreg.REG_SZ, exec_path)
            winreg.CloseKey(registry_key)
            print(f"Added to startup: {exec_path}")
        else:
            registry_key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PATH, 0,
                                          winreg.KEY_SET_VALUE)
            winreg.DeleteValue(registry_key, APP_NAME)
            winreg.CloseKey(registry_key)
            print("Removed from startup.")
    except FileNotFoundError:
        # Key didn't exist when trying to delete, which is fine
        pass
    except Exception as e:
        print(f"Error modifying startup registry: {e}")

def check_run_on_startup() -> bool:
    """Check if the app is currently registered to run on startup."""
    try:
        registry_key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PATH, 0,
                                      winreg.KEY_READ)
        value, _ = winreg.QueryValueEx(registry_key, APP_NAME)
        winreg.CloseKey(registry_key)
        return True
    except WindowsError:
        return False
