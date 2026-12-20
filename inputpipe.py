"""Persistent USB input channel. No shell text is accepted from callers.

The caller must validate freshness, window identity, geometry, and focus first.
A lost acknowledgment cannot establish whether Android already handled a touch.
Never retry, including via a separate adb command.
"""
import os
import re
import secrets
import select
import subprocess
import threading
import time

_SERIAL = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}')
_FAILURE = re.compile(rb'error|exception|fail(?:ed|ure)?|denied|invalid|not found|unknown command|usage:', re.I)
_MAX_REPLY = 8192
_ACK_SECONDS = 1.5


def _command(serial, layer, args):
    if type(serial) is not str or not _SERIAL.fullmatch(serial):
        raise OSError('Invalid USB serial')
    if type(layer) is not int or not 1 <= layer <= 2147483647:
        raise OSError('Invalid input layer')
    if type(args) is not list:
        raise OSError('Invalid touch arguments')
    parts = tuple(args)
    if not parts or type(parts[0]) is not str:
        raise OSError('Invalid touch command')
    if parts[0] == 'tap' and len(parts) == 3:
        coord, ms = parts[1:], 0
    elif parts[0] == 'swipe' and len(parts) == 6:
        coord, ms = parts[1:-1], parts[-1]
        if type(ms) is not int or not 80 <= ms <= 1500:
            raise OSError('Invalid swipe duration')
    else:
        raise OSError('Unsupported touch command')
    if any(type(n) is not int or not 0 <= n < 16000 for n in coord):
        raise OSError('Invalid touch coordinates')
    text = 'input ' + ' '.join(map(str, parts)) + ' --layerid ' + str(layer)
    return text.encode('ascii'), ms


class InputPipe:
    """One request at a time. close() can interrupt a pending acknowledgment."""

    def __init__(self, adb):
        try:
            adb = os.fspath(adb)
        except TypeError:
            raise OSError('Invalid adb executable') from None
        if type(adb) is not str or not os.path.isabs(adb) or '\x00' in adb:
            raise OSError('An absolute adb path is required')
        self.adb = adb
        self._state = threading.Lock()
        self._busy = threading.Lock()
        self._proc = self._serial = None

    def _close_locked(self):
        proc = self._proc
        self._proc = self._serial = None
        if proc is None:
            return
        # Kill the local client before discarding the pipes, including on timeout.
        try:
            if proc.poll() is None:
                proc.kill()
        except OSError:
            pass
        for pipe in (proc.stdin, proc.stdout):
            try:
                pipe.close()
            except OSError:
                pass
        try:
            proc.wait(timeout=.15)
        except (OSError, subprocess.TimeoutExpired):
            pass

    def close(self):
        with self._state:
            self._close_locked()

    def _begin(self, serial, payload, current):
        with self._state:
            if current and not current():raise OSError('Input cancelled')
            if self._serial != serial:
                self._close_locked()
            if self._proc is None:
                self._proc = subprocess.Popen(
                    [self.adb, '-s', serial, 'shell', '-T', 'sh'],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, bufsize=0, close_fds=True)
                self._serial = serial
                os.set_blocking(self._proc.stdin.fileno(), False)
            proc = self._proc
            # One atomic write, short enough for PIPE_BUF. Never complete a short write.
            if current and not current():raise OSError('Input cancelled')
            if proc.poll() is not None or proc.stdin.write(payload) != len(payload):
                raise OSError('Input pipe closed')
            return proc, proc.stdout.fileno()

    def _ack(self, proc, fd, marker, deadline):
        data = bytearray()
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise OSError('Input acknowledgment timed out')
            # Short bounded waits permit close() from a different thread.
            readable = select.select([fd], [], [], min(.05, left))[0]
            with self._state:
                if self._proc is not proc:
                    raise OSError('Input cancelled')
                if not readable:
                    continue
                packet = os.read(fd, 4096)
            if not packet or len(data) + len(packet) > _MAX_REPLY:
                raise OSError('Invalid input acknowledgment')
            data.extend(packet)
            start = data.find(marker)
            if start < 0 or b'\n' not in data[start + len(marker):]:
                continue
            if (data[start + len(marker):] != b'0\n' or
                    _FAILURE.search(data, 0, start) or time.monotonic() > deadline):
                raise OSError('Input was not confirmed')
            return

    def send(self, serial, layer, args, current=None):
        command, ms = _command(serial, layer, args)
        # Do not queue clicks behind a slow request. Their window checks may expire.
        if not self._busy.acquire(blocking=False):
            raise OSError('Input already in progress')
        try:
            nonce = secrets.token_hex(16).encode('ascii')
            tag = b'__PICO_INPUT_' + nonce + b'__:'
            payload = command + b" </dev/null; printf '\\n" + tag + b"%d\\n' \"$?\"\n"
            deadline = time.monotonic() + _ACK_SECONDS + ms / 1000
            proc, fd = self._begin(serial, payload, current)
            self._ack(proc, fd, b'\n' + tag, deadline)
        except (OSError, ValueError, subprocess.SubprocessError):
            self.close()
            # Metadata only. Never expose the acknowledgment or re-send the input.
            raise OSError('未收到可靠点按回执，请检查画面。操作未重试。') from None
        finally:
            self._busy.release()
