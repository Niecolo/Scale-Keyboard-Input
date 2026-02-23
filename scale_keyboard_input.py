#!/usr/bin/env python3
"""
SCALE KEYBOARD INPUT - ROBUST VERSION
A lightweight Windows system tray application that reads weight data 
from a serial scale and transmits it as keyboard input.

Features:
- Automatic weight detection and transmission
- Manual weight transmission via hotkey
- Configurable COM port and settings
- System tray interface
- Windows startup toggle
- Robust error handling and input validation
- Single instance enforcement
- Duplicate weight suppression
- Log rotation

Version: 2.0 (Robust)
"""

import sys
import os
import re
import time
import json
import logging
import threading
import ctypes
import winreg
import msvcrt
from logging.handlers import RotatingFileHandler
from typing import Optional, Dict, Any, List, Tuple, Callable
from enum import Enum
import tkinter as tk
from tkinter import ttk, messagebox

# ============================================================================
# CONSTANTS AND CONFIGURATION DEFAULTS
# ============================================================================

class ConnectionState(Enum):
    """Serial connection states"""
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    ERROR = "error"

# Default configuration with validation schema
DEFAULT_CONFIG: Dict[str, Any] = {
    "com_port": "COM4",
    "baud_rate": 9600,
    "decimal_places": 2,
    "auto_transmit": True,
    "hotkey": "ctrl+alt+w",
    "transmission_delay": 1,
    "start_with_windows": False,
    "show_notifications": True,
    "connection_timeout": 2,
    "max_retries": 3,
    "duplicate_threshold_ms": 500,
}

# Valid baud rates
VALID_BAUD_RATES: List[int] = [9600, 19200, 38400, 57600, 115200]

# Valid decimal places
VALID_DECIMAL_PLACES: List[int] = [0, 1, 2, 3, 4]

# Valid delay range
MIN_TRANSMISSION_DELAY: int = 0
MAX_TRANSMISSION_DELAY: int = 10

# Serial read settings
SERIAL_READ_TIMEOUT: float = 0.5
SERIAL_POLL_INTERVAL: float = 0.05
RECONNECT_DELAY: float = 1.0
RECONNECT_RESET_DELAY: float = 5.0  # Reset retry count after this delay

# Weight parsing thresholds
GRAMS_THRESHOLD: int = 100000  # Values above this are assumed to be in grams

# Logging settings
LOG_FORMAT: str = '%(asctime)s | %(levelname)s | %(message)s'
LOG_DATE_FORMAT: str = '%Y-%m-%d %H:%M:%S'
LOG_MAX_BYTES: int = 1024 * 1024  # 1 MB
LOG_BACKUP_COUNT: int = 5

# Single instance mutex
MUTEX_NAME: str = "Global\\ScaleKeyboardInput_SingleInstance_2E7D32A1"

# Message box types
MB_OK = 0x00000000
MB_ICONINFORMATION = 0x00000040
MB_ICONERROR = 0x00000010
MB_ICONWARNING = 0x00000030


# ============================================================================
# THREAD-SAFE MESSAGE BOX
# ============================================================================

def show_message_box_threaded(title: str, message: str, icon_type: int = MB_OK | MB_ICONINFORMATION) -> None:
    """
    Show a message box in a separate thread with its own message pump.
    This ensures the dialog is responsive and can be closed properly.
    """
    def _show_box():
        # Initialize COM for this thread (required for proper message pump)
        try:
            ctypes.windll.ole32.CoInitialize(None)
        except Exception:
            pass
        
        try:
            # Set up proper window station and desktop for the message box
            user32 = ctypes.windll.user32
            
            # Get the active window station and desktop
            hwinsta = user32.GetProcessWindowStation()
            hdesk = user32.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())
            
            # Show the message box
            user32.MessageBoxW(0, message, title, icon_type)
        finally:
            try:
                ctypes.windll.ole32.CoUninitialize()
            except Exception:
                pass
    
    # Run in a new thread with its own message pump
    thread = threading.Thread(target=_show_box, daemon=False)
    thread.start()

# ============================================================================
# SINGLE INSTANCE GUARD
# ============================================================================

class SingleInstance:
    """Enforces single application instance using Windows mutex"""
    
    def __init__(self):
        self._handle = None
        self._is_owner = False
    
    def try_acquire(self) -> bool:
        """
        Try to acquire the single-instance mutex.
        Returns True if this is the first instance, False otherwise.
        """
        try:
            # Create mutex
            self._handle = ctypes.windll.kernel32.CreateMutexW(
                None, 
                False,  # Not initially owned
                MUTEX_NAME
            )
            
            last_error = ctypes.get_last_error()
            
            if self._handle:
                # ERROR_ALREADY_EXISTS = 183
                if last_error == 183:
                    # Mutex already exists - another instance is running
                    return False
                else:
                    self._is_owner = True
                    return True
            else:
                # Failed to create mutex - allow to run
                return True
                
        except Exception as e:
            logging.warning(f"Mutex creation failed: {e}")
            return True  # Allow to run if mutex fails
    
    def release(self) -> None:
        """Release the mutex if we own it"""
        if self._handle and self._is_owner:
            try:
                ctypes.windll.kernel32.ReleaseMutex(self._handle)
                ctypes.windll.kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            finally:
                self._handle = None
                self._is_owner = False
    
    def __del__(self):
        self.release()


# ============================================================================
# CONFIGURATION VALIDATOR
# ============================================================================

class ConfigurationError(Exception):
    """Raised when configuration validation fails"""
    pass


class ConfigValidator:
    """Validates configuration values"""
    
    @staticmethod
    def validate(config: Dict[str, Any]) -> Tuple[bool, List[str]]:
        """
        Validate configuration dictionary.
        Returns (is_valid, list_of_errors)
        """
        errors: List[str] = []
        
        # Validate COM port
        com_port = config.get('com_port', '')
        if not com_port:
            errors.append("COM port cannot be empty")
        elif not isinstance(com_port, str):
            errors.append("COM port must be a string")
        elif not com_port.upper().startswith('COM'):
            errors.append("COM port must start with 'COM'")
        
        # Validate baud rate
        baud_rate = config.get('baud_rate', 0)
        if baud_rate not in VALID_BAUD_RATES:
            errors.append(f"Baud rate must be one of: {VALID_BAUD_RATES}")
        
        # Validate decimal places
        decimal_places = config.get('decimal_places', -1)
        if decimal_places not in VALID_DECIMAL_PLACES:
            errors.append(f"Decimal places must be one of: {VALID_DECIMAL_PLACES}")
        
        # Validate transmission delay
        transmission_delay = config.get('transmission_delay', -1)
        if not isinstance(transmission_delay, int):
            errors.append("Transmission delay must be an integer")
        elif transmission_delay < MIN_TRANSMISSION_DELAY or transmission_delay > MAX_TRANSMISSION_DELAY:
            errors.append(f"Transmission delay must be between {MIN_TRANSMISSION_DELAY} and {MAX_TRANSMISSION_DELAY}")
        
        # Validate hotkey
        hotkey = config.get('hotkey', '')
        if not hotkey:
            errors.append("Hotkey cannot be empty")
        elif not isinstance(hotkey, str):
            errors.append("Hotkey must be a string")
        
        # Validate auto_transmit
        auto_transmit = config.get('auto_transmit')
        if not isinstance(auto_transmit, bool):
            errors.append("Auto-transmit must be a boolean")
        
        # Validate connection timeout
        timeout = config.get('connection_timeout', 0)
        if not isinstance(timeout, (int, float)) or timeout <= 0:
            errors.append("Connection timeout must be a positive number")
        
        # Validate max retries
        max_retries = config.get('max_retries', -1)
        if not isinstance(max_retries, int) or max_retries < 0:
            errors.append("Max retries must be a non-negative integer")
        
        return (len(errors) == 0, errors)
    
    @staticmethod
    def validate_and_raise(config: Dict[str, Any]) -> None:
        """Validate configuration and raise exception if invalid"""
        is_valid, errors = ConfigValidator.validate(config)
        if not is_valid:
            raise ConfigurationError("; ".join(errors))


# ============================================================================
# WEIGHT FORMATTER (Single source of truth for weight formatting)
# ============================================================================

class WeightFormatter:
    """Centralized weight formatting logic"""
    
    def __init__(self, decimal_places: int):
        self.decimal_places = decimal_places
        self._format_spec = f".{decimal_places}f"
    
    def format(self, value: float) -> str:
        """Format weight value with configured decimal places"""
        try:
            formatted = f"{value:{self._format_spec}}"
            # Ensure consistent decimal separator
            formatted = formatted.replace(',', '.')
            return formatted
        except Exception as e:
            logging.error(f"Formatting error: {e}")
            return f"{0.0:{self._format_spec}}".replace(',', '.')


# ============================================================================
# SERIAL CONNECTION MANAGER
# ============================================================================

class SerialConnectionError(Exception):
    """Raised when serial connection fails"""
    pass


class SerialConnection:
    """
    Manages serial connection with proper error handling and reconnection.
    Thread-safe implementation with state management and retry recovery.
    """
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self._ser: Optional[Any] = None
        self._lock = threading.Lock()
        self._state = ConnectionState.DISCONNECTED
        self._error_message: str = ""
        self._retry_count: int = 0
        self._last_retry_time: float = 0
    
    @property
    def state(self) -> ConnectionState:
        """Get current connection state"""
        return self._state
    
    @property
    def error_message(self) -> str:
        """Get last error message"""
        return self._error_message
    
    @property
    def is_connected(self) -> bool:
        """Check if connected"""
        return self._state == ConnectionState.CONNECTED
    
    def connect(self) -> bool:
        """
        Establish serial connection.
        Returns True if successful, False otherwise.
        """
        with self._lock:
            try:
                self._state = ConnectionState.CONNECTING
                self._error_message = ""
                
                # Import here to defer dependency
                import serial
                from serial.serialutil import SerialException
                
                # Close existing connection if any
                if self._ser and self._ser.is_open:
                    try:
                        self._ser.close()
                    except Exception:
                        pass
                
                # Create new connection
                self._ser = serial.Serial(
                    port=self.config['com_port'],
                    baudrate=self.config['baud_rate'],
                    timeout=SERIAL_READ_TIMEOUT,
                    write_timeout=1.0,
                )
                
                self._state = ConnectionState.CONNECTED
                self._retry_count = 0  # Reset retry count on successful connection
                self._last_retry_time = 0
                logging.info(f"Serial connected to {self.config['com_port']} at {self.config['baud_rate']} baud")
                return True
                
            except SerialException as e:
                self._state = ConnectionState.ERROR
                self._error_message = f"Serial error: {str(e)}"
                logging.error(f"Failed to connect to serial port: {e}")
                return False
            except Exception as e:
                self._state = ConnectionState.ERROR
                self._error_message = f"Unexpected error: {str(e)}"
                logging.error(f"Unexpected connection error: {e}")
                return False
    
    def disconnect(self) -> None:
        """Close serial connection"""
        with self._lock:
            if self._ser:
                try:
                    if self._ser.is_open:
                        self._ser.close()
                    logging.info("Serial disconnected")
                except Exception as e:
                    logging.warning(f"Error closing serial: {e}")
                finally:
                    self._ser = None
            self._state = ConnectionState.DISCONNECTED
    
    def read_line(self) -> Optional[bytes]:
        """
        Read a line from serial port.
        Returns bytes or None if no data available.
        """
        with self._lock:
            if not self._ser or not self._ser.is_open:
                return None
            
            try:
                if self._ser.in_waiting > 0:
                    line = self._ser.readline()
                    return line
            except Exception as e:
                logging.error(f"Error reading from serial: {e}")
                self._state = ConnectionState.ERROR
                self._error_message = str(e)
                
        return None
    
    def reconnect(self) -> bool:
        """Attempt to reconnect with retry logic and automatic recovery"""
        max_retries = self.config.get('max_retries', 3)
        current_time = time.time()
        
        # Reset retry count if enough time has passed since last retry
        if current_time - self._last_retry_time > RECONNECT_RESET_DELAY:
            self._retry_count = 0
            logging.info("Retry count reset after timeout")
        
        # Check if we've exceeded max retries
        if self._retry_count >= max_retries:
            logging.warning(f"Max retries ({max_retries}) reached, will retry after {RECONNECT_RESET_DELAY}s timeout")
            self._last_retry_time = current_time
            return False
        
        self._retry_count += 1
        self._last_retry_time = current_time
        logging.info(f"Attempting reconnect ({self._retry_count}/{max_retries})...")
        
        self.disconnect()
        time.sleep(RECONNECT_DELAY)
        
        return self.connect()


# ============================================================================
# WEIGHT PARSER
# ============================================================================

class WeightParser:
    """Parses weight data from various scale formats"""
    
    # Pre-compiled regex patterns for efficiency
    _decimal_pattern = re.compile(r'([0-9]+\.[0-9]+)')
    _integer_pattern = re.compile(r'([0-9]+)')
    
    def __init__(self, formatter: WeightFormatter):
        self.formatter = formatter
    
    def parse(self, data: bytes) -> Optional[str]:
        """
        Parse weight from raw serial data.
        Returns formatted weight string or None if parsing fails.
        """
        try:
            # Decode ASCII, ignore errors for robustness
            text = data.decode('ascii', errors='ignore').strip()
            
            if not text:
                return None
            
            # Strategy 1: Look for reversed format (=123456)
            # Common in certain scale models
            if text.startswith('=') and len(text) >= 7 and text[1:7].isdigit():
                reversed_digits = text[1:7]
                value = int(reversed_digits[::-1]) / (10 ** self.formatter.decimal_places)
                return self.formatter.format(value)
            
            # Strategy 2: Look for standard decimal format (e.g., 123.45)
            match = self._decimal_pattern.search(text)
            if match:
                value = float(match.group(1))
                return self.formatter.format(value)
            
            # Strategy 3: Look for integer format
            match = self._integer_pattern.search(text)
            if match:
                value = float(match.group(1))
                # Adjust for grams if value is very large
                if value > GRAMS_THRESHOLD:
                    value = value / 1000  # Convert grams to kg
                return self.formatter.format(value)
            
            logging.debug(f"No weight found in: {text}")
            return None
            
        except Exception as e:
            logging.error(f"Weight parsing error: {e}")
            return None


# ============================================================================
# DUPLICATE WEIGHT FILTER
# ============================================================================

class DuplicateFilter:
    """Filters duplicate weight readings within a time threshold"""
    
    def __init__(self, threshold_ms: int):
        self.threshold_ms = threshold_ms
        self._last_weight: Optional[str] = None
        self._last_time: float = 0
    
    def should_transmit(self, weight: str) -> bool:
        """
        Check if this weight should be transmitted.
        Returns True if it's different from the last weight or enough time has passed.
        """
        current_time = time.time() * 1000  # Convert to milliseconds
        
        if weight != self._last_weight:
            self._last_weight = weight
            self._last_time = current_time
            return True
        
        # Same weight - check if enough time has passed
        if current_time - self._last_time >= self.threshold_ms:
            self._last_time = current_time
            return True
        
        return False
    
    def reset(self) -> None:
        """Reset the filter state"""
        self._last_weight = None
        self._last_time = 0


# ============================================================================
# STARTUP MANAGEMENT
# ============================================================================

class StartupManager:
    """Manages Windows startup registration via registry and/or startup folder"""
    
    APP_NAME = "ScaleKeyboardInput"
    STARTUP_FOLDER_NAME = "ScaleKeyboardInput"
    
    @staticmethod
    def _get_startup_command() -> str:
        """Get the command line for startup"""
        if getattr(sys, 'frozen', False):
            # Running as compiled executable
            app_path = sys.executable
            return f'"{app_path}" --silent'
        else:
            # Running as Python script
            python_exe = sys.executable
            script_path = os.path.abspath(__file__)
            return f'"{python_exe}" "{script_path}" --silent"'
    
    @staticmethod
    def _get_startup_folder_path() -> str:
        """Get the user's Windows Startup folder path"""
        try:
            # Try to use Windows API to get startup folder
            import subprocess
            result = subprocess.run(
                ['powershell', '-Command', 
                 '[Environment]::GetFolderPath("Startup")'],
                capture_output=True, text=True, timeout=10
            )
            if result.returncode == 0 and result.stdout.strip():
                return os.path.join(result.stdout.strip(), f"{StartupManager.STARTUP_FOLDER_NAME}.lnk")
        except Exception:
            pass
        
        # Fallback: construct path manually
        startup_path = os.path.join(
            os.environ.get('APPDATA', ''),
            'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Startup'
        )
        return os.path.join(startup_path, f"{StartupManager.STARTUP_FOLDER_NAME}.lnk")
    
    @classmethod
    def _create_shortcut(cls, shortcut_path: str, target_path: str, arguments: str = "--silent") -> bool:
        """Create a Windows shortcut (.lnk file)"""
        try:
            # Use Windows COM to create shortcut
            import win32com.client
            import pythoncom
            
            # Initialize COM for this thread
            pythoncom.CoInitialize()
            
            try:
                shell = win32com.client.Dispatch("WScript.Shell")
                shortcut = shell.CreateShortcut(shortcut_path)
                
                if getattr(sys, 'frozen', False):
                    # For executable
                    shortcut.TargetPath = target_path
                else:
                    # For Python script - use python.exe with script as argument
                    shortcut.TargetPath = sys.executable
                    shortcut.Arguments = f'"{target_path}" --silent'
                
                shortcut.WorkingDirectory = os.path.dirname(target_path)
                shortcut.Description = "Scale Keyboard Input - Weight Scale Reader"
                shortcut.WindowStyle = 7  # Minimized (run minimized)
                shortcut.Save()
                
                logging.info(f"Shortcut created: {shortcut_path}")
                return True
            finally:
                pythoncom.CoUninitialize()
                
        except ImportError:
            # Fallback: try to create shortcut using VBScript
            return cls._create_shortcut_fallback(shortcut_path, target_path, arguments)
        except Exception as e:
            logging.error(f"Failed to create shortcut: {e}")
            return cls._create_shortcut_fallback(shortcut_path, target_path, arguments)
    
    @staticmethod
    def _create_shortcut_fallback(shortcut_path: str, target_path: str, arguments: str = "--silent") -> bool:
        """Fallback method to create shortcut using VBScript"""
        try:
            # Get the app directory and icon path
            if getattr(sys, 'frozen', False):
                app_path = sys.executable
                icon_path = sys.executable  # Use executable's icon
            else:
                app_path = os.path.abspath(__file__)
                script_dir = os.path.dirname(app_path)
                icon_path = os.path.join(script_dir, "icon.ico")
            
            # Create VBScript to generate shortcut
            vbs_content = f'''Set WshShell = CreateObject("WScript.Shell")
Set shortcut = WshShell.CreateShortcut("{shortcut_path}")
shortcut.TargetPath = "{app_path}"
shortcut.Arguments = "--silent"
shortcut.WorkingDirectory = "{os.path.dirname(app_path)}"
shortcut.Description = "Scale Keyboard Input"
shortcut.WindowStyle = 7
'''
            if os.path.exists(icon_path):
                vbs_content += f'shortcut.IconLocation = "{icon_path}"\n'
            
            vbs_content += 'shortcut.Save\n'
            
            # Write and execute VBScript
            vbs_path = os.path.join(os.environ.get('TEMP', '.'), '_create_shortcut.vbs')
            with open(vbs_path, 'w') as f:
                f.write(vbs_content)
            
            import subprocess
            subprocess.run(['cscript', '//Nologo', vbs_path], 
                         capture_output=True, timeout=10)
            
            # Cleanup
            try:
                os.remove(vbs_path)
            except Exception:
                pass
            
            if os.path.exists(shortcut_path):
                logging.info(f"Shortcut created (fallback): {shortcut_path}")
                return True
            return False
            
        except Exception as e:
            logging.error(f"Failed to create shortcut (fallback): {e}")
            return False
    
    @classmethod
    def _delete_shortcut(cls, shortcut_path: str) -> bool:
        """Delete a Windows shortcut"""
        try:
            if os.path.exists(shortcut_path):
                os.remove(shortcut_path)
                logging.info(f"Shortcut removed: {shortcut_path}")
            return True
        except Exception as e:
            logging.error(f"Failed to remove shortcut: {e}")
            return False
    
    @classmethod
    def add_to_startup(cls, use_shortcut: bool = False) -> bool:
        """
        Add application to Windows startup.
        
        Args:
            use_shortcut: If True, create shortcut in Startup folder.
                         If False, use registry (default).
        
        Returns:
            True if successful, False otherwise.
        """
        if use_shortcut:
            return cls._add_via_shortcut()
        else:
            return cls._add_via_registry()
    
    @classmethod
    def _add_via_registry(cls) -> bool:
        """Add application to Windows startup via registry"""
        try:
            key = winreg.HKEY_CURRENT_USER
            subkey = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"
            
            with winreg.OpenKey(key, subkey, 0, winreg.KEY_SET_VALUE) as registry_key:
                winreg.SetValueEx(
                    registry_key, 
                    cls.APP_NAME, 
                    0, 
                    winreg.REG_SZ, 
                    cls._get_startup_command()
                )
            
            logging.info("Application added to Windows startup (registry)")
            return True
            
        except PermissionError:
            logging.error("Permission denied - requires admin rights")
            return False
        except Exception as e:
            logging.error(f"Failed to add to startup: {e}")
            return False
    
    @classmethod
    def _add_via_shortcut(cls) -> bool:
        """Add application to Windows startup via shortcut in Startup folder"""
        try:
            # Get the target path
            if getattr(sys, 'frozen', False):
                target_path = sys.executable
            else:
                target_path = os.path.abspath(__file__)
            
            # Get startup folder path
            shortcut_path = cls._get_startup_folder_path()
            
            # Create the shortcut
            return cls._create_shortcut(shortcut_path, target_path)
            
        except Exception as e:
            logging.error(f"Failed to add shortcut to startup: {e}")
            return False
    
    @classmethod
    def remove_from_startup(cls, use_shortcut: bool = False) -> bool:
        """
        Remove application from Windows startup.
        
        Args:
            use_shortcut: If True, remove shortcut from Startup folder.
                         If False, remove from registry (default).
        
        Returns:
            True if successful, False otherwise.
        """
        if use_shortcut:
            return cls._remove_via_shortcut()
        else:
            return cls._remove_via_registry()
    
    @classmethod
    def _remove_via_registry(cls) -> bool:
        """Remove application from Windows startup via registry"""
        try:
            key = winreg.HKEY_CURRENT_USER
            subkey = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"
            
            with winreg.OpenKey(key, subkey, 0, winreg.KEY_SET_VALUE) as registry_key:
                try:
                    winreg.DeleteValue(registry_key, cls.APP_NAME)
                    logging.info("Application removed from Windows startup (registry)")
                except FileNotFoundError:
                    logging.info("Application not in startup registry")
            
            return True
        
        except Exception as e:
            logging.error(f"Failed to remove from startup: {e}")
            return False
    
    @classmethod
    def _remove_via_shortcut(cls) -> bool:
        """Remove application from Windows startup via shortcut"""
        try:
            shortcut_path = cls._get_startup_folder_path()
            return cls._delete_shortcut(shortcut_path)
        except Exception as e:
            logging.error(f"Failed to remove shortcut from startup: {e}")
            return False
    
    @classmethod
    def is_in_startup(cls, use_shortcut: bool = False) -> bool:
        """
        Check if application is in Windows startup.
        
        Args:
            use_shortcut: If True, check Startup folder.
                         If False, check registry (default).
        
        Returns:
            True if in startup, False otherwise.
        """
        if use_shortcut:
            return cls._check_shortcut_startup()
        else:
            return cls._check_registry_startup()
    
    @classmethod
    def _check_registry_startup(cls) -> bool:
        """Check if application is in Windows startup via registry"""
        try:
            key = winreg.HKEY_CURRENT_USER
            subkey = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"
            
            with winreg.OpenKey(key, subkey, 0, winreg.KEY_READ) as registry_key:
                try:
                    winreg.QueryValueEx(registry_key, cls.APP_NAME)
                    return True
                except FileNotFoundError:
                    return False
        
        except Exception as e:
            logging.error(f"Failed to check startup status: {e}")
            return False
    
    @classmethod
    def _check_shortcut_startup(cls) -> bool:
        """Check if application shortcut exists in Startup folder"""
        try:
            shortcut_path = cls._get_startup_folder_path()
            return os.path.exists(shortcut_path)
        except Exception as e:
            logging.error(f"Failed to check shortcut startup: {e}")
            return False
    
    @classmethod
    def sync_startup_setting(cls, enabled: bool, use_shortcut: bool = False) -> bool:
        """
        Synchronize startup setting with actual state.
        Only adds/removes if needed.
        
        Args:
            enabled: Whether startup should be enabled
            use_shortcut: Use shortcut method if True
        
        Returns:
            True if successful, False otherwise
        """
        try:
            current_state = cls.is_in_startup(use_shortcut)
            
            if enabled and not current_state:
                return cls.add_to_startup(use_shortcut)
            elif not enabled and current_state:
                return cls.remove_from_startup(use_shortcut)
            
            return True  # Already in desired state
        except Exception as e:
            logging.error(f"Failed to sync startup setting: {e}")
            return False


# ============================================================================
# CONFIGURATION DIALOG
# ============================================================================

class ConfigDialog:
    """Configuration dialog with input validation and modern UI"""
    
    # Color scheme
    COLORS = {
        'primary': '#2E7D32',      # Green - main accent
        'secondary': '#1565C0',     # Blue - secondary accent
        'success': '#4CAF50',       # Green - success
        'warning': '#FF9800',       # Orange - warning
        'error': '#F44336',         # Red - error
        'bg': '#F5F5F5',            # Light gray - background
        'card_bg': '#FFFFFF',       # White - card background
        'text': '#333333',          # Dark gray - text
        'text_light': '#666666',   # Medium gray - light text
        'border': '#E0E0E0',        # Light border
    }
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config.copy()
        self.result: Optional[Dict[str, Any]] = None
        self.root = tk.Tk()
        self.root.title("Scale Keyboard Input")
        self.root.geometry("400x680")
        self.root.resizable(False, False)
        self.root.configure(bg=self.COLORS['bg'])
        
        # Handle window close button (X)
        self.root.protocol("WM_DELETE_WINDOW", self.cancel)
        
        # Set window icon
        self._set_icon()
        
        # Center window
        self._center_window(400, 680)
        
        # Connection test state
        self._connection_testing = False
        
        self.create_widgets()
    
    def _set_icon(self) -> None:
        """Set application icon"""
        try:
            script_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
            icon_path = os.path.join(script_dir, "icon.ico")
            
            if os.path.exists(icon_path):
                self.root.iconbitmap(icon_path)
            else:
                logging.warning(f"Icon file not found: {icon_path}")
        except Exception as e:
            logging.warning(f"Could not set window icon: {e}")
    
    def _center_window(self, width: int, height: int) -> None:
        """Center window on screen"""
        self.root.update_idletasks()
        x = (self.root.winfo_screenwidth() // 2) - (width // 2)
        y = (self.root.winfo_screenheight() // 2) - (height // 2)
        self.root.geometry(f"{width}x{height}+{x}+{y}")
    
    def _configure_styles(self) -> None:
        """Configure ttk styles for modern look"""
        style = ttk.Style()
        style.theme_use('clam')
        
        # Configure LabelFrame style
        style.configure(
            'Card.TLabelframe',
            background=self.COLORS['card_bg'],
            bordercolor=self.COLORS['border'],
            lightcolor=self.COLORS['card_bg'],
            darkcolor=self.COLORS['card_bg']
        )
        style.configure(
            'Card.TLabelframe.Label',
            background=self.COLORS['card_bg'],
            foreground=self.COLORS['primary'],
            font=('Segoe UI', 10, 'bold')
        )
        
        # Configure Button styles
        style.configure(
            'Primary.TButton',
            background=self.COLORS['primary'],
            foreground='white',
            font=('Segoe UI', 9, 'bold'),
            borderwidth=0,
            focuscolor='none'
        )
        style.map(
            'Primary.TButton',
            background=[('active', '#1B5E20'), ('pressed', '#1B5E20')]
        )
        
        style.configure(
            'Secondary.TButton',
            background=self.COLORS['secondary'],
            foreground='white',
            font=('Segoe UI', 9),
            borderwidth=0,
            focuscolor='none'
        )
        
        # Configure Entry style
        style.configure(
            'Modern.TEntry',
            fieldbackground=self.COLORS['card_bg'],
            bordercolor=self.COLORS['border'],
            lightcolor=self.COLORS['border'],
            darkcolor=self.COLORS['border'],
            insertcolor=self.COLORS['primary']
        )
        
        # Configure Combobox style
        style.configure(
            'Modern.TCombobox',
            fieldbackground=self.COLORS['card_bg'],
            background='white',
            bordercolor=self.COLORS['border'],
            lightcolor=self.COLORS['border'],
            darkcolor=self.COLORS['border'],
            arrowscolor=self.COLORS['text_light']
        )
        
        # Configure Spinbox style
        style.configure(
            'Modern.TSpinbox',
            fieldbackground=self.COLORS['card_bg'],
            background='white',
            bordercolor=self.COLORS['border'],
            lightcolor=self.COLORS['border'],
            darkcolor=self.COLORS['border'],
            arrowscolor=self.COLORS['text_light']
        )
    
    def create_widgets(self) -> None:
        """Create dialog widgets with modern card-based layout"""
        # Configure styles
        self._configure_styles()
        
        # Main container (no scrollbar - fits all content)
        main_frame = tk.Frame(self.root, bg=self.COLORS['bg'])
        main_frame.pack(fill='both', expand=True, padx=15, pady=15)
        
        # ===== HEADER =====
        header_frame = tk.Frame(main_frame, bg=self.COLORS['bg'])
        header_frame.pack(fill='x', pady=(0, 10))
        
        # Icon
        icon_label = tk.Label(
            header_frame,
            text="⚖️",
            font=('Segoe UI', 28),
            bg=self.COLORS['bg']
        )
        icon_label.pack(side='left', padx=(0, 8))
        
        # Title and subtitle
        title_frame = tk.Frame(header_frame, bg=self.COLORS['bg'])
        title_frame.pack(side='left')
        
        title = tk.Label(
            title_frame,
            text="Scale Keyboard Input",
            font=('Segoe UI', 16, 'bold'),
            fg=self.COLORS['primary'],
            bg=self.COLORS['bg']
        )
        title.pack(anchor='w')
        
        subtitle = tk.Label(
            title_frame,
            text="Configure your scale connection",
            font=('Segoe UI', 9),
            fg=self.COLORS['text_light'],
            bg=self.COLORS['bg']
        )
        subtitle.pack(anchor='w')
        
        # ===== STATUS CARD =====
        status_card = tk.Frame(main_frame, bg=self.COLORS['card_bg'], relief='solid', bd=1)
        status_card.pack(fill='x', pady=(0, 10))
        status_card.configure(highlightbackground=self.COLORS['border'], highlightthickness=1)
        
        self.lbl_status = tk.Label(
            status_card,
            text="● Disconnected",
            font=('Segoe UI', 10),
            fg=self.COLORS['error'],
            bg=self.COLORS['card_bg'],
            padx=10,
            pady=8
        )
        self.lbl_status.pack(fill='x')
        
        # ===== CONNECTION CARD =====
        conn_card = ttk.LabelFrame(main_frame, text=" Serial Connection ", style='Card.TLabelframe', padding=10)
        conn_card.pack(fill='x', pady=(0, 8))
        
        # COM Port row
        conn_row1 = tk.Frame(conn_card, bg=self.COLORS['card_bg'])
        conn_row1.pack(fill='x', pady=(0, 8))
        
        tk.Label(conn_row1, text="COM Port:", font=('Segoe UI', 10), bg=self.COLORS['card_bg'], fg=self.COLORS['text']).pack(side='left')
        
        port_frame = tk.Frame(conn_row1, bg=self.COLORS['card_bg'])
        port_frame.pack(side='left', padx=8)
        
        self.combo_ports = ttk.Combobox(
            port_frame, 
            width=8, 
            font=('Segoe UI', 10),
            style='Modern.TCombobox'
        )
        self.combo_ports.pack(side='left')
        
        self.btn_refresh = ttk.Button(
            port_frame, 
            text="⟳", 
            width=3, 
            command=self.refresh_ports,
            style='Secondary.TButton'
        )
        self.btn_refresh.pack(side='left', padx=(4, 0))
        
        # Baud rate
        tk.Label(conn_row1, text="Baud:", font=('Segoe UI', 10), bg=self.COLORS['card_bg'], fg=self.COLORS['text']).pack(side='left', padx=(15, 0))
        
        self.combo_baud = ttk.Combobox(
            conn_row1, 
            width=6, 
            values=[str(b) for b in VALID_BAUD_RATES], 
            font=('Segoe UI', 10),
            style='Modern.TCombobox'
        )
        self.combo_baud.pack(side='left', padx=8)
        
        # Test connection button
        self.btn_test = tk.Button(
            conn_card,
            text="Test Connection",
            font=('Segoe UI', 9),
            bg=self.COLORS['secondary'],
            fg='white',
            relief='flat',
            padx=12,
            pady=4,
            cursor='hand2',
            command=self.test_connection
        )
        self.btn_test.pack()
        
        # ===== TRANSMISSION CARD =====
        trans_card = ttk.LabelFrame(main_frame, text=" Transmission ", style='Card.TLabelframe', padding=10)
        trans_card.pack(fill='x', pady=(0, 8))
        
        # Auto-transmit checkbox
        self.var_auto = tk.BooleanVar()
        auto_check = tk.Checkbutton(
            trans_card,
            text="Auto-transmit weight when received",
            variable=self.var_auto,
            font=('Segoe UI', 10),
            bg=self.COLORS['card_bg'],
            fg=self.COLORS['text'],
            activebackground=self.COLORS['card_bg'],
            selectcolor=self.COLORS['card_bg'],
            cursor='hand2'
        )
        auto_check.pack(anchor='w', pady=(0, 8))
        
        # Delay row
        delay_frame = tk.Frame(trans_card, bg=self.COLORS['card_bg'])
        delay_frame.pack(fill='x')
        
        tk.Label(delay_frame, text="Transmission Delay:", font=('Segoe UI', 10), bg=self.COLORS['card_bg'], fg=self.COLORS['text']).pack(side='left')
        
        self.spin_delay = ttk.Spinbox(
            delay_frame, 
            from_=0, 
            to=10, 
            width=3, 
            font=('Segoe UI', 10),
            style='Modern.TSpinbox'
        )
        self.spin_delay.pack(side='left', padx=8)
        
        tk.Label(delay_frame, text="seconds", font=('Segoe UI', 9), bg=self.COLORS['card_bg'], fg=self.COLORS['text_light']).pack(side='left')
        
        # ===== OUTPUT CARD =====
        output_card = ttk.LabelFrame(main_frame, text=" Output Settings ", style='Card.TLabelframe', padding=10)
        output_card.pack(fill='x', pady=(0, 8))
        
        # Decimal places
        dec_frame = tk.Frame(output_card, bg=self.COLORS['card_bg'])
        dec_frame.pack(fill='x', pady=(0, 8))
        
        tk.Label(dec_frame, text="Decimal Places:", font=('Segoe UI', 10), bg=self.COLORS['card_bg'], fg=self.COLORS['text']).pack(side='left')
        
        self.spin_decimal = ttk.Spinbox(
            dec_frame, 
            from_=0, 
            to=4, 
            width=3, 
            font=('Segoe UI', 10),
            style='Modern.TSpinbox'
        )
        self.spin_decimal.pack(side='left', padx=8)
        
        # Hotkey
        hotkey_frame = tk.Frame(output_card, bg=self.COLORS['card_bg'])
        hotkey_frame.pack(fill='x')
        
        tk.Label(hotkey_frame, text="Hotkey:", font=('Segoe UI', 10), bg=self.COLORS['card_bg'], fg=self.COLORS['text']).pack(side='left')
        
        self.entry_hotkey = ttk.Entry(
            hotkey_frame, 
            width=12, 
            font=('Segoe UI', 10),
            style='Modern.TEntry'
        )
        self.entry_hotkey.pack(side='left', padx=8)
        
        # ===== SYSTEM CARD =====
        sys_card = ttk.LabelFrame(main_frame, text=" System ", style='Card.TLabelframe', padding=10)
        sys_card.pack(fill='x', pady=(0, 10))
        
        # Checkboxes row
        check_frame = tk.Frame(sys_card, bg=self.COLORS['card_bg'])
        check_frame.pack(fill='x')
        
        self.var_startup = tk.BooleanVar()
        startup_check = tk.Checkbutton(
            check_frame,
            text="Start with Windows",
            variable=self.var_startup,
            font=('Segoe UI', 10),
            bg=self.COLORS['card_bg'],
            fg=self.COLORS['text'],
            activebackground=self.COLORS['card_bg'],
            selectcolor=self.COLORS['card_bg'],
            cursor='hand2'
        )
        startup_check.pack(side='left', padx=(0, 15))
        
        self.var_notify = tk.BooleanVar()
        notify_check = tk.Checkbutton(
            check_frame,
            text="Show notifications",
            variable=self.var_notify,
            font=('Segoe UI', 10),
            bg=self.COLORS['card_bg'],
            fg=self.COLORS['text'],
            activebackground=self.COLORS['card_bg'],
            selectcolor=self.COLORS['card_bg'],
            cursor='hand2'
        )
        notify_check.pack(side='left')
        
        # ===== BUTTONS =====
        btn_frame = tk.Frame(main_frame, bg=self.COLORS['bg'])
        btn_frame.pack(fill='x', pady=(5, 0))
        
        # Start button (expanded)
        start_btn = tk.Button(
            btn_frame,
            text="▶ Start Application",
            font=('Segoe UI', 10, 'bold'),
            bg=self.COLORS['primary'],
            fg='white',
            relief='flat',
            padx=20,
            pady=8,
            cursor='hand2',
            command=self.start_app
        )
        start_btn.pack(side='left', fill='x', expand=True, padx=(0, 4))
        
        # Cancel button (expanded)
        cancel_btn = tk.Button(
            btn_frame,
            text="✕ Cancel",
            font=('Segoe UI', 10),
            bg='#9E9E9E',
            fg='white',
            relief='flat',
            padx=20,
            pady=8,
            cursor='hand2',
            command=self.cancel
        )
        cancel_btn.pack(side='left', fill='x', expand=True, padx=(4, 0))
        
        # ===== FOOTER =====
        footer = tk.Label(
            main_frame,
            text="💡 Press the hotkey to send the last weight reading",
            font=('Segoe UI', 8),
            fg=self.COLORS['text_light'],
            bg=self.COLORS['bg']
        )
        footer.pack(pady=(5, 0))
        
        # Load current config
        self.load_config()
        
        # Initial port scan
        self.refresh_ports()
    
    def refresh_ports(self) -> None:
        """Refresh available COM ports"""
        def refresh_thread():
            try:
                import serial.tools.list_ports
                ports = [p.device for p in serial.tools.list_ports.comports()]
                self.root.after(0, lambda: self._update_ports_list(ports))
            except ImportError:
                self.root.after(0, lambda: self._update_ports_list(['COM1', 'COM2', 'COM3', 'COM4']))
            except Exception as e:
                logging.error(f"Error refreshing ports: {e}")
                self.root.after(0, lambda: self._update_ports_list(['COM1', 'COM2', 'COM3', 'COM4']))
        
        threading.Thread(target=refresh_thread, daemon=True).start()
    
    def _update_ports_list(self, ports: List[str]) -> None:
        """Update ports dropdown"""
        self.combo_ports.config(values=ports)
        if ports and not self.combo_ports.get():
            self.combo_ports.set(ports[0])
    
    def test_connection(self) -> None:
        """Test serial connection to the selected port"""
        if self._connection_testing:
            return
        
        self._connection_testing = True
        self.btn_test.config(text="Testing...", state='disabled')
        self.lbl_status.config(text="◐ Testing connection...", fg=self.COLORS['warning'])
        
        def test_thread():
            result = False
            error_msg = ""
            
            try:
                import serial
                from serial.serialutil import SerialException
                
                # Get values from dialog
                com_port = self.combo_ports.get().strip()
                baud_rate = int(self.combo_baud.get())
                
                # Try to open the port
                ser = serial.Serial(
                    port=com_port,
                    baudrate=baud_rate,
                    timeout=1.0,
                    write_timeout=1.0
                )
                
                # Wait a bit for data
                time.sleep(0.5)
                
                # Try to read if there's data
                if ser.in_waiting > 0:
                    data = ser.readline()
                    logging.info(f"Test received: {data}")
                
                ser.close()
                result = True
                
            except SerialException as e:
                error_msg = str(e).lower()
                logging.error(f"Connection test failed: {e}")
            except Exception as e:
                error_msg = str(e).lower()
                logging.error(f"Connection test error: {e}")
            
            self.root.after(0, lambda: self._update_test_result(result, error_msg))
        
        threading.Thread(target=test_thread, daemon=True).start()
    
    def _update_test_result(self, success: bool, error_msg: str) -> None:
        """Update UI with test connection result"""
        self._connection_testing = False
        self.btn_test.config(text="Test Connection", state='normal')
        
        if success:
            self.lbl_status.config(text="● Connected successfully!", fg=self.COLORS['success'])
        else:
            if "could not be found" in error_msg or "no such file" in error_msg:
                self.lbl_status.config(text="✕ Port not found", fg=self.COLORS['error'])
            elif "access denied" in error_msg or "access is denied" in error_msg:
                self.lbl_status.config(text="✕ Access denied", fg=self.COLORS['error'])
            elif "in use" in error_msg or "being used" in error_msg:
                self.lbl_status.config(text="✕ Port in use", fg=self.COLORS['warning'])
            else:
                self.lbl_status.config(text="✕ Connection failed", fg=self.COLORS['error'])
    
    def load_config(self) -> None:
        """Load configuration into dialog"""
        self.combo_ports.set(self.config.get('com_port', 'COM4'))
        self.combo_baud.set(str(self.config.get('baud_rate', 9600)))
        self.spin_decimal.set(str(self.config.get('decimal_places', 2)))
        self.var_auto.set(self.config.get('auto_transmit', True))
        self.spin_delay.set(str(self.config.get('transmission_delay', 1)))
        self.entry_hotkey.insert(0, self.config.get('hotkey', 'ctrl+alt+w'))
        # Check if app is in startup (using shortcut method)
        self.var_startup.set(StartupManager.is_in_startup(use_shortcut=True))
        self.var_notify.set(self.config.get('show_notifications', True))
    
    def get_config_from_dialog(self) -> Optional[Dict[str, Any]]:
        """Get configuration from dialog values"""
        try:
            config = {
                'com_port': self.combo_ports.get().strip().upper(),
                'baud_rate': int(self.combo_baud.get()),
                'decimal_places': int(self.spin_decimal.get()),
                'auto_transmit': self.var_auto.get(),
                'transmission_delay': int(self.spin_delay.get()),
                'hotkey': self.entry_hotkey.get().strip().lower(),
                'start_with_windows': self.var_startup.get(),
                'startup_method': 'shortcut',  # Use shortcut method
                'show_notifications': self.var_notify.get(),
                'connection_timeout': self.config.get('connection_timeout', 2),
                'max_retries': self.config.get('max_retries', 3),
                'duplicate_threshold_ms': self.config.get('duplicate_threshold_ms', 500),
            }
            
            # Validate
            is_valid, errors = ConfigValidator.validate(config)
            if not is_valid:
                messagebox.showerror("Validation Error", "\n".join(errors))
                return None
            
            return config
            
        except ValueError as e:
            messagebox.showerror("Input Error", f"Invalid numeric input: {e}")
            return None
        except Exception as e:
            messagebox.showerror("Error", f"Error reading configuration: {e}")
            return None
    
    def start_app(self) -> None:
        """Handle Start button click"""
        config = self.get_config_from_dialog()
        if config:
            # Handle startup registration using shortcut method
            try:
                StartupManager.sync_startup_setting(
                    config.get('start_with_windows', False),
                    use_shortcut=True
                )
            except Exception as e:
                logging.warning(f"Could not update startup setting: {e}")
            
            self.result = config
            self.root.destroy()
    
    def cancel(self) -> None:
        """Handle Cancel button click"""
        self.result = None
        self.root.destroy()
    
    def show(self) -> Optional[Dict[str, Any]]:
        """Show dialog and return result"""
        self.root.mainloop()
        return self.result


# ============================================================================
# KEYBOARD INPUT HANDLER (Thread-safe)
# ============================================================================

class KeyboardInputHandler:
    """Handles keyboard input simulation in a thread-safe manner"""
    
    def __init__(self):
        self._lock = threading.Lock()
        self._keyboard = None
        self._pyautogui = None
        self._initialize_libraries()
    
    def _initialize_libraries(self) -> bool:
        """Initialize keyboard and pyautogui libraries"""
        try:
            import keyboard
            import pyautogui
            self._keyboard = keyboard
            self._pyautogui = pyautogui
            # Set pyautogui safety settings
            pyautogui.PAUSE = 0.05
            pyautogui.FAILSAFE = False
            return True
        except ImportError as e:
            logging.error(f"Failed to initialize keyboard libraries: {e}")
            return False
    
    def type_text(self, text: str, press_enter: bool = True) -> bool:
        """
        Type text at current cursor position.
        Thread-safe implementation.
        Returns True if successful.
        """
        with self._lock:
            try:
                if not self._keyboard or not self._pyautogui:
                    if not self._initialize_libraries():
                        return False
                
                # Get cursor position
                x, y = self._pyautogui.position()
                
                # Small delay for reliability
                time.sleep(0.05)
                
                # Click to ensure focus
                self._pyautogui.click(x, y)
                time.sleep(0.03)
                
                # Type the text
                self._keyboard.write(text)
                time.sleep(0.03)
                
                # Press Enter if requested
                if press_enter:
                    self._keyboard.press('enter')
                
                return True
                
            except Exception as e:
                logging.error(f"Keyboard input error: {e}")
                return False


# ============================================================================
# MAIN APPLICATION
# ============================================================================

class ScaleApp:
    """
    Main application class with robust error handling and state management.
    """
    
    def __init__(self, config: Dict[str, Any]):
        # Determine application directory
        self.app_dir = self._get_app_directory()
        
        # Set up paths - ALWAYS use app directory for portable config
        self.config_file = os.path.join(self.app_dir, 'config.json')
        self.app_data_dir = os.path.join(
            os.environ.get('APPDATA', '.'), 
            'ScaleKeyboardInput'
        )
        os.makedirs(self.app_data_dir, exist_ok=True)
        
        # Store config
        self.config = config
        ConfigValidator.validate_and_raise(config)
        
        # Application state
        self.running = False
        self.last_weight: str = "0.00"
        self._weight_lock = threading.Lock()
        
        # Set up logging
        self._setup_logging()
        
        # Create weight formatter (single source of truth)
        self.weight_formatter = WeightFormatter(config['decimal_places'])
        
        # Create duplicate filter
        self.duplicate_filter = DuplicateFilter(
            config.get('duplicate_threshold_ms', 500)
        )
        
        # Create keyboard handler
        self.keyboard_handler = KeyboardInputHandler()
        
        # Create serial connection manager
        self.serial_connection = SerialConnection(config)
        
        # Create weight parser
        self.weight_parser = WeightParser(self.weight_formatter)
        
        # Create tray icon reference
        self.tray_icon = None
        
        # Single instance guard
        self.single_instance = SingleInstance()
    
    def _get_app_directory(self) -> str:
        """Get the application directory"""
        if getattr(sys, 'frozen', False):
            return os.path.dirname(sys.executable)
        return os.path.dirname(os.path.abspath(__file__))
    
    def _get_log_directory(self) -> str:
        """Get the directory for log files - use app directory for portability"""
        log_dir = os.path.join(self.app_dir, 'logs')
        try:
            os.makedirs(log_dir, exist_ok=True)
            # Test if we can write to app directory
            test_file = os.path.join(log_dir, '.test')
            with open(test_file, 'w') as f:
                f.write('test')
            os.remove(test_file)
            return log_dir
        except Exception:
            # Fallback to AppData if app directory is not writable
            return self.app_data_dir
    
    def _setup_logging(self) -> None:
        """Set up logging with rotation"""
        log_dir = self._get_log_directory()
        log_path = os.path.join(log_dir, 'app.log')
        
        # Create rotating file handler
        file_handler = RotatingFileHandler(
            log_path,
            maxBytes=LOG_MAX_BYTES,
            backupCount=LOG_BACKUP_COUNT,
            encoding='utf-8'
        )
        file_handler.setFormatter(logging.Formatter(LOG_FORMAT, LOG_DATE_FORMAT))
        
        # Also log to console in debug mode
        handlers = [file_handler]
        
        # Add console handler if running from source
        if not getattr(sys, 'frozen', False):
            console_handler = logging.StreamHandler()
            console_handler.setFormatter(logging.Formatter(LOG_FORMAT, LOG_DATE_FORMAT))
            handlers.append(console_handler)
        
        # Configure logging
        logging.basicConfig(
            level=logging.DEBUG,
            format=LOG_FORMAT,
            datefmt=LOG_DATE_FORMAT,
            handlers=handlers
        )
        logging.info("=" * 50)
        logging.info("Application started (v2.0)")
        logging.info(f"App directory: {self.app_dir}")
        logging.info(f"Log directory: {log_dir}")
    
    def save_config(self) -> None:
        """Save configuration to file"""
        try:
            ConfigValidator.validate_and_raise(self.config)
            
            with open(self.config_file, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, indent=2)
            
            logging.info(f"Configuration saved to {self.config_file}")
        except ConfigurationError as e:
            logging.error(f"Invalid config - not saving: {e}")
        except Exception as e:
            logging.error(f"Error saving config: {e}")
    
    def create_tray_icon(self) -> None:
        """Create system tray icon"""
        try:
            import pystray
            from PIL import Image, ImageDraw
            
            logging.info("Creating tray icon...")
            
            # Try to load icon from file
            icon_path = os.path.join(self.app_dir, "icon.ico")
            
            if os.path.exists(icon_path):
                try:
                    icon_img = Image.open(icon_path)
                    logging.info(f"Loaded icon from: {icon_path}")
                except Exception as e:
                    logging.warning(f"Failed to load icon: {e}, using fallback")
                    icon_img = self._create_fallback_icon()
            else:
                logging.warning(f"Icon file not found: {icon_path}")
                icon_img = self._create_fallback_icon()
            
            # Create tray icon menu with useful options
            menu = pystray.Menu(
                pystray.MenuItem("Send Weight", self._tray_type_weight),
                pystray.MenuItem("View Status", self._tray_show_status),
                pystray.MenuItem("Configure", self._tray_configure),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Restart Serial", self._tray_restart_serial),
                pystray.MenuItem("About", self._tray_show_about),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Exit", self._tray_shutdown)
            )
            
            # Create icon
            self.tray_icon = pystray.Icon(
                "scale_keyboard_input",
                icon_img,
                "Scale Keyboard Input",
                menu=menu
            )
            
            # Run in separate thread
            def run_icon():
                try:
                    self.tray_icon.run()
                except Exception as e:
                    logging.error(f"Tray icon error: {e}")
            
            icon_thread = threading.Thread(target=run_icon, daemon=True)
            icon_thread.start()
            
            # Wait briefly to verify it started
            time.sleep(0.5)
            if icon_thread.is_alive():
                logging.info("Tray icon started successfully")
            else:
                logging.warning("Tray icon thread died")
                
        except ImportError as e:
            logging.error(f"Missing pystray library: {e}")
            self._show_message_box(
                "Library Missing", 
                "Required library pystray is missing. Please install it with: pip install pystray",
                0x10  # Error icon
            )
        except Exception as e:
            logging.error(f"Tray icon creation failed: {e}")
    
    def _create_fallback_icon(self):
        """Create a simple fallback icon"""
        from PIL import Image as PILImage, ImageDraw
        
        img = PILImage.new('RGBA', (64, 64), (255, 255, 255, 0))
        draw = ImageDraw.Draw(img)
        
        # Draw a simple scale icon
        draw.rectangle([8, 50, 56, 56], fill=(70, 130, 180))  # Base
        draw.rectangle([14, 34, 50, 50], fill=(220, 220, 220), outline=(100, 100, 100), width=2)  # Pan
        draw.ellipse([22, 22, 42, 38], fill=(255, 215, 0), outline=(218, 165, 32), width=2)  # Display
        draw.line([26, 30, 38, 30], fill=(0, 80, 160), width=2)  # Display line
        draw.line([30, 26, 30, 34], fill=(0, 80, 160), width=2)  # Display line
        
        return img
    
    def _show_message_box(self, title: str, message: str, icon_type: int) -> None:
        """Show a message box using Windows API"""
        try:
            ctypes.windll.user32.MessageBoxW(0, message, title, icon_type)
        except Exception as e:
            logging.error(f"Windows message box failed: {e}")
    
    def start(self) -> bool:
        """Start the application"""
        # Check for single instance
        if not self.single_instance.try_acquire():
            logging.error("Another instance is already running")
            self._show_message_box(
                "Already Running",
                "Scale Keyboard Input is already running.\n\nCheck the system tray for the icon.",
                0x40  # Info icon
            )
            return False
        
        self.running = True
        
        # Save config
        self.save_config()
        
        # Create tray icon
        self.create_tray_icon()
        
        # Start serial monitoring
        threading.Thread(target=self._serial_monitor_loop, daemon=True, name="SerialMonitor").start()
        
        # Register hotkey
        self._register_hotkey()
        
        logging.info("Application initialized successfully")
        return True
    
    def _register_hotkey(self) -> None:
        """Register global hotkey"""
        try:
            import keyboard
            
            hotkey = self.config.get('hotkey', 'ctrl+alt+w')
            keyboard.add_hotkey(hotkey, self.type_weight)
            logging.info(f"Hotkey registered: {hotkey}")
        except ImportError:
            logging.warning("keyboard library not available - hotkey disabled")
        except Exception as e:
            logging.warning(f"Hotkey registration failed: {e}")
    
    def _serial_monitor_loop(self) -> None:
        """Main serial monitoring loop"""
        logging.info("Serial monitor started")
        
        # Initial connection
        connected = self.serial_connection.connect()
        
        while self.running:
            try:
                if not connected:
                    # Try to reconnect
                    connected = self.serial_connection.reconnect()
                    if not connected:
                        time.sleep(RECONNECT_DELAY)
                        continue
                
                # Read data
                data = self.serial_connection.read_line()
                
                if data:
                    # Parse weight
                    weight = self.weight_parser.parse(data)
                    
                    if weight:
                        with self._weight_lock:
                            self.last_weight = weight
                        
                        logging.info(f"Weight received: {weight}")
                        
                        # Auto-transmit if enabled and not duplicate
                        if self.config.get('auto_transmit', True):
                            if self.duplicate_filter.should_transmit(weight):
                                self._auto_transmit(weight)
                else:
                    # No data, short sleep
                    time.sleep(SERIAL_POLL_INTERVAL)
                    
            except Exception as e:
                logging.error(f"Serial monitor error: {e}")
                connected = False
                time.sleep(RECONNECT_DELAY)
        
        # Cleanup
        self.serial_connection.disconnect()
        logging.info("Serial monitor stopped")
    
    def _auto_transmit(self, weight: str) -> None:
        """Automatically transmit weight to active application"""
        try:
            # Apply transmission delay
            delay = self.config.get('transmission_delay', 1)
            if delay > 0:
                time.sleep(delay)
            
            # Type the weight
            if self.keyboard_handler.type_text(weight, press_enter=True):
                logging.info(f"Auto-transmitted: {weight}")
                
                # Show notification if enabled
                if self.config.get('show_notifications', True):
                    self._show_notification(f"Weight transmitted: {weight}")
            else:
                logging.error("Auto-transmit failed - keyboard handler error")
                
        except Exception as e:
            logging.error(f"Auto-transmit error: {e}")
    
    def _show_notification(self, message: str) -> None:
        """Show a notification (if supported)"""
        try:
            # Try to show Windows toast notification
            import win10toast
            toast = win10toast.ToastNotifier()
            toast.show_toast("Scale Keyboard Input", message, duration=2)
        except ImportError:
            pass  # Silently skip if library not available
        except Exception as e:
            logging.debug(f"Notification error: {e}")
    
    def type_weight(self) -> None:
        """Manually transmit last weight"""
        try:
            with self._weight_lock:
                weight = self.last_weight
            
            # Type the weight
            if self.keyboard_handler.type_text(weight, press_enter=True):
                logging.info(f"Manual transmit: {weight}")
            else:
                logging.error("Manual transmit failed - keyboard handler error")
            
        except Exception as e:
            logging.error(f"Manual transmit failed: {e}")
    
    # === Tray menu callbacks (all have icon and item parameters) ===
    
    def _tray_type_weight(self, icon, item) -> None:
        """Tray menu: Send Weight"""
        self.type_weight()
    
    def _tray_show_status(self, icon, item) -> None:
        """Tray menu: View Status"""
        try:
            # Get connection state
            conn_state = self.serial_connection.state.value
            
            status_text = f"""Scale Keyboard Input Status

Last Weight: {self.last_weight}
COM Port: {self.config['com_port']}
Baud Rate: {self.config['baud_rate']}
Auto Transmit: {'Yes' if self.config['auto_transmit'] else 'No'}
Hotkey: {self.config['hotkey']}
Decimal Places: {self.config['decimal_places']}

Connection: {conn_state}
Running: {'Yes' if self.running else 'No'}"""
            
            # Use threaded message box for proper dialog handling
            show_message_box_threaded("Scale Input Status", status_text, MB_OK | MB_ICONINFORMATION)
            
        except Exception as e:
            logging.error(f"Status dialog error: {e}")
    
    def _tray_configure(self, icon, item) -> None:
        """Tray menu: Configure - shows info about changing settings"""
        config_text = f"""Current Settings:

COM Port: {self.config['com_port']}
Baud Rate: {self.config['baud_rate']}
Decimal Places: {self.config['decimal_places']}
Auto Transmit: {'Yes' if self.config['auto_transmit'] else 'No'}
Hotkey: {self.config['hotkey']}
Transmission Delay: {self.config['transmission_delay']} seconds
Start with Windows: {'Yes' if self.config['start_with_windows'] else 'No'}
Show Notifications: {'Yes' if self.config['show_notifications'] else 'No'}

═══════════════════════════════════════

To CHANGE settings:
1. Right-click tray icon → Exit
2. Run the app again
3. Configure your settings in the dialog
4. Click Start to run"""
        
        # Use threaded message box for proper dialog handling
        show_message_box_threaded("Configuration - Scale Input", config_text, MB_OK | MB_ICONINFORMATION)
    
    def _tray_restart_serial(self, icon, item) -> None:
        """Tray menu: Restart Serial"""
        logging.info("Restarting serial connection...")
        
        self.serial_connection.disconnect()
        time.sleep(0.5)
        
        if self.serial_connection.connect():
            show_message_box_threaded("Restart", "Serial connection restarted successfully!", MB_OK | MB_ICONINFORMATION)
        else:
            show_message_box_threaded("Restart Failed", f"Failed to reconnect to {self.config['com_port']}", MB_OK | MB_ICONERROR)
    
    def _tray_show_about(self, icon, item) -> None:
        """Tray menu: About"""
        log_dir = self._get_log_directory()
        about_text = f"""Scale Keyboard Input v2.0

A lightweight system tray application that 
reads weight data from a serial scale and 
transmits it as keyboard input.

Features:
• Automatic weight detection
• Manual weight via hotkey
• Configurable COM port settings
• System tray interface
• Windows startup option
• Input validation
• Single instance protection
• Duplicate weight suppression

Hotkey: {self.config.get('hotkey', 'ctrl+alt+w')}
Logs: {log_dir}

© 2026"""
        
        # Use threaded message box for proper dialog handling
        show_message_box_threaded("About Scale Input", about_text, MB_OK | MB_ICONINFORMATION)
    
    def _tray_shutdown(self, icon, item) -> None:
        """Tray menu: Exit"""
        self.shutdown()
    
    def shutdown(self) -> None:
        """Shutdown the application"""
        logging.info("Shutting down application...")
        
        self.running = False
        
        # Disconnect serial
        self.serial_connection.disconnect()
        
        # Sync startup setting (only remove if user disabled it)
        StartupManager.sync_startup_setting(
            self.config.get('start_with_windows', False),
            use_shortcut=True
        )
        
        # Release single instance mutex
        self.single_instance.release()
        
        # Stop tray icon
        if self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
        
        os._exit(0)


# ============================================================================
# MAIN ENTRY POINT
# ============================================================================

def main():
    """Main entry point"""
    try:
        # Check for silent mode
        silent_mode = "--silent" in sys.argv
        
        # Get app directory
        if getattr(sys, 'frozen', False):
            app_dir = os.path.dirname(sys.executable)
        else:
            app_dir = os.path.dirname(os.path.abspath(__file__))
        
        config_file = os.path.join(app_dir, 'config.json')
        
        # Load configuration
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    config = json.load(f)
                    
                    # Merge with defaults
                    cfg = DEFAULT_CONFIG.copy()
                    cfg.update(config)
                    config = cfg
            else:
                config = DEFAULT_CONFIG.copy()
        except Exception as e:
            logging.warning(f"Could not load config: {e}, using defaults")
            config = DEFAULT_CONFIG.copy()
        
        # Show configuration dialog (unless silent mode)
        if not silent_mode:
            dialog = ConfigDialog(config)
            result = dialog.show()
        else:
            result = config
        
        if result:
            # Start application
            app = ScaleApp(result)
            if app.start():
                # Main loop
                try:
                    while app.running:
                        time.sleep(0.5)
                except KeyboardInterrupt:
                    logging.info("Interrupted by user")
                    app.shutdown()
            else:
                # Failed to start (another instance running)
                os._exit(0)
        else:
            logging.info("Configuration cancelled")
            os._exit(0)
            
    except KeyboardInterrupt:
        logging.info("Interrupted by user")
        os._exit(0)
    except Exception as e:
        logging.critical(f"Unhandled exception: {e}", exc_info=True)
        
        try:
            ctypes.windll.user32.MessageBoxW(
                0,
                f"Application error:\n{str(e)}",
                "Scale Input Error",
                0x10
            )
        except Exception:
            pass
        
        os._exit(1)


if __name__ == "__main__":
    main()