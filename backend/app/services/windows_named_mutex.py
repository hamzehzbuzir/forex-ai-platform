from __future__ import annotations

import ctypes
import os
from types import TracebackType

ERROR_ALREADY_EXISTS = 183


class WindowsNamedMutex:
    """Keep exactly one process alive for a safety-critical Windows worker."""

    def __init__(self, name: str) -> None:
        self.name = str(name).strip()
        if not self.name:
            raise ValueError("Mutex name cannot be empty.")
        self._handle: int | None = None
        self._kernel32 = None

    def acquire(self) -> None:
        if os.name != "nt":
            raise RuntimeError("The MT5 runner mutex requires Windows.")
        if self._handle is not None:
            raise RuntimeError("This mutex instance is already acquired.")

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_bool,
            ctypes.c_wchar_p,
        ]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_bool

        ctypes.set_last_error(0)
        handle = kernel32.CreateMutexW(None, False, self.name)
        last_error = ctypes.get_last_error()

        if not handle:
            raise OSError(last_error, f"Could not create runner mutex: {self.name}.")
        if last_error == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            raise RuntimeError(
                "Another AI DEMO runner instance is already active."
            )

        self._kernel32 = kernel32
        self._handle = int(handle)

    def release(self) -> None:
        if self._handle is None or self._kernel32 is None:
            return
        self._kernel32.CloseHandle(ctypes.c_void_p(self._handle))
        self._handle = None
        self._kernel32 = None

    def __enter__(self) -> WindowsNamedMutex:
        self.acquire()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.release()
