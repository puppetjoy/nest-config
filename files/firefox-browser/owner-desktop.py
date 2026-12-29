"""Owner desktop controls: private peer-authenticated IPC, never a public API."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import secrets
import socket
import socketserver
import struct
import threading

SOCKET_PATH = "/tmp/nest-firefox/owner-desktop.sock"
MAX_LINE = 4096
SCOPE = re.compile(r"kanban:[A-Za-z0-9_.-]+:t_[A-Za-z0-9_-]+\Z")


def visible_windows(windows):
    with windows.operation():
        return [{"scope": scope, "label": "Owner window" if scope == "owner" else scope.replace("kanban:", "Task ", 1)}
                for scope, record in sorted(windows.state.get("windows", {}).items(), key=lambda item: (item[0] != "owner", item[0]))
                if record.get("state") == "open" and record.get("epoch") == windows.epoch
                and (scope == "owner" or SCOPE.fullmatch(scope))][:12]


def native_window_id(windows, client_window):
    from firefox_windows import driver_request
    session = windows.state['controller']['session']
    path = '/session/' + session
    driver_request('POST', path + '/moz/context', {'context': 'chrome'})
    try:
        handle = driver_request('POST', path + '/execute/sync', {'script': '''
          const {windowManager}=ChromeUtils.importESModule("chrome://remote/content/shared/WindowManager.sys.mjs");
          const w=windowManager.getWindowById(arguments[0]);
          if(!w)throw new Error('exact native window unavailable');
          const handle=w.docShell.treeOwner.QueryInterface(Ci.nsIBaseWindow).nativeHandle;
          const {ctypes}=ChromeUtils.importESModule('resource://gre/modules/ctypes.sys.mjs');
          const gdk=ctypes.open('libgdk-3.so.0');
          try {
            const top=gdk.declare('gdk_window_get_toplevel',ctypes.default_abi,ctypes.voidptr_t,ctypes.voidptr_t);
            const xid=gdk.declare('gdk_x11_window_get_xid',ctypes.default_abi,ctypes.unsigned_long,ctypes.voidptr_t);
            return xid(top(ctypes.voidptr_t(ctypes.UInt64(handle)))).toString();
          } finally {gdk.close();}
        ''', 'args': [client_window]})
    finally:
        driver_request('POST', path + '/moz/context', {'context': 'content'})
    if not isinstance(handle, str) or not re.fullmatch(r'(?:0x[0-9a-fA-F]+|[0-9]+)', handle):
        raise ValueError('native window identity unavailable')
    return str(int(handle, 16 if handle.startswith('0x') else 10))


def focus_native_window(handle, pid):
    import ctypes as c
    import subprocess
    import time
    identity = subprocess.check_output(['xprop', '-id', handle, '_NET_WM_PID'], text=True, timeout=2)
    if identity.strip() != f'_NET_WM_PID(CARDINAL) = {pid}':
        raise ValueError('native X window process changed')
    x = c.CDLL('libX11.so.6')
    class Message(c.Structure):
        _fields_ = [('type', c.c_int), ('serial', c.c_ulong), ('send_event', c.c_int), ('display', c.c_void_p),
                    ('window', c.c_ulong), ('message_type', c.c_ulong), ('format', c.c_int), ('data', c.c_long * 5)]
    class Event(c.Union):
        _fields_ = [('message', Message), ('pad', c.c_long * 24)]
    x.XOpenDisplay.argtypes = [c.c_char_p]
    x.XOpenDisplay.restype = c.c_void_p
    x.XDefaultRootWindow.argtypes = [c.c_void_p]
    x.XDefaultRootWindow.restype = c.c_ulong
    x.XInternAtom.argtypes = [c.c_void_p, c.c_char_p, c.c_int]
    x.XInternAtom.restype = c.c_ulong
    x.XSendEvent.argtypes = [c.c_void_p, c.c_ulong, c.c_int, c.c_long, c.POINTER(Event)]
    x.XFlush.argtypes = [c.c_void_p]
    x.XCloseDisplay.argtypes = [c.c_void_p]
    display = x.XOpenDisplay(None)
    if not display:
        raise ValueError('owner display unavailable')
    try:
        root = x.XDefaultRootWindow(display)
        event = Event()
        event.message.type = 33
        event.message.display = display
        event.message.window = root
        event.message.message_type = x.XInternAtom(display, b'_NEST_OWNER_FOCUS', False)
        event.message.format = 32
        event.message.data[0] = int(handle)
        if not x.XSendEvent(display, root, False, (1 << 19) | (1 << 20), c.byref(event)):
            raise ValueError('owner focus request refused')
        x.XFlush(display)
    finally:
        x.XCloseDisplay(display)
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        current = subprocess.check_output(['xdotool', 'getwindowfocus'], text=True, timeout=2).strip()
        if current == handle:
            return
        time.sleep(.05)
    raise ValueError('owner focus not observed; selection was not retried')


def select_window(windows, scope, epoch):
    with windows.operation():
        if (not isinstance(scope, str) or not isinstance(epoch, str) or epoch != windows.epoch
                or scope != "owner" and not SCOPE.fullmatch(scope)):
            raise ValueError("stale selection")
        record = windows.state.get("windows", {}).get(scope)
        if not isinstance(record, dict) or record.get("state") != "open" or record.get("epoch") != epoch:
            raise ValueError("stale selection")
        context = windows._resolve(record)
        cid = context.get("context")
        if not isinstance(cid, str) or cid != record.get("context"):
            raise ValueError("stale selection")
        # Deliberate owner focus only. Agent dispatch never calls this path and
        # never follows the foreground window. No prompt is dismissed or accepted.
        handle = native_window_id(windows, record['window'])
        windows._resolve(record)
        focus_native_window(handle, windows.state['controller']['pid'])


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            self.request.settimeout(5)
            peer = self.request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            _pid, uid, _gid = struct.unpack("3i", peer)
            if uid != self.server.peer_uid:
                return
            raw = self.rfile.readline(MAX_LINE + 1)
            if len(raw) > MAX_LINE or not raw.endswith(b"\n"):
                raise ValueError("invalid")
            request = json.loads(raw)
            if not isinstance(request, dict) or request.get("command") not in {"list", "select"}:
                raise ValueError("invalid")
            if request["command"] == "list" and set(request) != {"command", "owner_capability"}:
                raise ValueError("invalid")
            if request["command"] == "select" and set(request) != {"command", "scope", "epoch", "owner_capability"}:
                raise ValueError("invalid")
            with self.server.windows.operation():
                owner = self.server.windows.state.get('windows', {}).get('owner', {})
                capability = request.get('owner_capability')
                if (not isinstance(capability, str) or not 20 <= len(capability) <= 200
                        or owner.get('state') != 'open' or owner.get('epoch') != self.server.windows.epoch
                        or not secrets.compare_digest(owner.get('viewer', ''), capability)):
                    raise ValueError('owner authentication required')
                if request["command"] == "list":
                    result = {"status": "ok", "epoch": self.server.windows.epoch, "windows": visible_windows(self.server.windows)}
                else:
                    select_window(self.server.windows, request["scope"], request["epoch"])
                    result = {"status": "ok"}
        except Exception:
            result = {"status": "error", "message": "Window unavailable or selection uncertain. No automatic retry or fallback."}
        try:
            self.wfile.write(json.dumps(result, separators=(",", ":")).encode() + b"\n")
        except (BrokenPipeError, ConnectionResetError):
            pass  # Never repeat an owner selection after a lost acknowledgement.


class OwnerSocket:
    def __init__(self, path, windows, peer_uid=None):
        self.path, self.windows = str(path), windows
        self.peer_uid = os.getuid() if peer_uid is None else peer_uid
        self.server = self.thread = None

    def start(self):
        parent = Path(self.path).parent
        parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(parent, 0o700)
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass
        self.server = socketserver.ThreadingUnixStreamServer(self.path, _Handler)
        self.server.daemon_threads = True
        self.server.windows, self.server.peer_uid = self.windows, self.peer_uid
        os.chmod(self.path, 0o600)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            if self.thread:
                self.thread.join(timeout=2)
            try:
                os.unlink(self.path)
            except FileNotFoundError:
                pass


class OwnerPanel:
    """Controller-spawned native UI with a non-addressable inherited channel.

    Desktop access is the owner boundary. No task capability authenticates this
    channel, and neither HTTP clients nor same-UID socket clients can open it.
    The legacy private capability socket remains separate for compatibility.
    """
    def __init__(self, windows):
        self.windows = windows
        self.server, self.client = socket.socketpair()
        self.thread = self.process = None
        self.stopping = threading.Event()
        self.handles = {}
        self.return_window = None

    def directory(self):
        # Native owner-created windows have no agent lease. Discover them from
        # the private native tree, without assigning custody or altering state.
        live = {}
        for context in self.windows._tree():
            if isinstance(context.get('clientWindow'), str):
                live.setdefault(context['clientWindow'], context['context'])
        records = {}
        entries = []
        for item in visible_windows(self.windows):
            record = self.windows.state['windows'][item['scope']]
            if record['window'] in live:
                records[item['scope']] = record
                entries.append(item)
        managed = {record['window'] for record in records.values()}
        # Before the first agent acquisition there is deliberately no owner
        # lease/capability. Remember the initial native owner window privately;
        # do not make the UI depend on an agent allocating one. Never replace a
        # retained owner binding or silently adopt another window after closure.
        if 'owner' not in self.windows.state['windows']:
            if self.return_window is None or self.return_window[0] != self.windows.epoch:
                active = list(live) if len(live) == 1 else [
                    item['clientWindow'] for item in self.windows._call('browser.getClientWindows', {}).get('clientWindows', [])
                    if item.get('active') is True and item.get('clientWindow') in live]
                if len(active) == 1:
                    self.return_window = (self.windows.epoch, active[0])
            if self.return_window and self.return_window[0] == self.windows.epoch and self.return_window[1] in live:
                native = self.return_window[1]
                scope = 'desktop:' + native
                entries.insert(0, {'scope': scope, 'label': 'Owner window'})
                records[scope] = {'context': live[native], 'window': native}
                managed.add(native)
        for index, native in enumerate(sorted(set(live) - managed), 2):
            scope = 'desktop:' + native
            entries.append({'scope': scope, 'label': f'Owner window {index}'})
            records[scope] = {'context': live[native], 'window': native}
        return entries, records

    def dispatch(self, request):
        if not isinstance(request, dict):
            raise ValueError('invalid')
        command = request.get('command')
        required = {'command'} if command == 'list' else {'command', 'scope', 'epoch'}
        if command not in {'list', 'select'} or set(request) != required:
            raise ValueError('invalid')
        with self.windows.operation():
            if command == 'select':
                scope = request['scope']
                if not isinstance(scope, str) or request['epoch'] != self.windows.epoch:
                    raise ValueError('stale selection')
                if scope.startswith('desktop:'):
                    _, records = self.directory()
                    record = records.get(scope)
                    if not record:
                        raise ValueError('stale selection')
                    handle = native_window_id(self.windows, record['window'])
                    _, current = self.directory()
                    if current.get(scope) != record:
                        raise ValueError('stale selection')
                    focus_native_window(handle, self.windows.state['controller']['pid'])
                else:
                    select_window(self.windows, scope, request['epoch'])
                return {'status': 'ok'}
            entries, records = self.directory()
            # Cache only native identity, keyed by immutable generation/binding.
            active = set()
            import subprocess
            focus = subprocess.check_output(['xdotool', 'getwindowfocus'], text=True, timeout=2).strip()
            current = None
            for entry in entries:
                scope = entry['scope']
                record = records[scope]
                key = (self.windows.epoch, scope, record['context'], record['window'])
                active.add(key)
                if key not in self.handles:
                    self.handles[key] = native_window_id(self.windows, record['window'])
                if self.handles[key] == focus:
                    current = scope
            self.handles = {key: value for key, value in self.handles.items() if key in active}
            return {'status': 'ok', 'epoch': self.windows.epoch, 'windows': entries, 'current': current}

    def serve(self):
        try:
            with self.server.makefile('rb') as stream:
                while True:
                    raw = stream.readline(MAX_LINE + 1)
                    if not raw:
                        return
                    if len(raw) > MAX_LINE or not raw.endswith(b'\n'):
                        return
                    try:
                        response = self.dispatch(json.loads(raw))
                    except Exception:
                        response = {'status': 'error', 'message': 'Window unavailable or selection uncertain. No automatic retry or fallback.'}
                    self.server.sendall(json.dumps(response).encode() + b'\n')
        except (OSError, ValueError):
            pass  # Channel loss never replays an owner selection.

    def start(self):
        import subprocess
        import sys
        env = dict(os.environ)
        # A supported controller refresh may not inherit the desktop bus.
        session = Path('/tmp/nest-firefox/session.env')
        for line in session.read_text().splitlines() if session.exists() else []:
            key, value = line.split('=', 1)
            if key == 'DBUS_SESSION_BUS_ADDRESS':
                env[key] = value
        env.update(DISPLAY=os.environ.get('DISPLAY', ':1'), NO_AT_BRIDGE='0', GTK_MODULES='atk-bridge', ATSPI_DISABLE_P2P='1')
        def launch():
            self.process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--gtk', '--fd', str(self.client.fileno())],
                                            pass_fds=(self.client.fileno(),), env=env)
            self.client.close()

        def supervise():
            try:
                while True:
                    # Never overlap dispatch or carry unread bytes into a new panel.
                    self.serve()
                    self.server.close()
                    assert self.process is not None
                    if self.process.poll() is None:
                        try:
                            self.process.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            self.process.terminate()
                            self.process.wait(timeout=5)
                    if self.stopping.wait(2):
                        return
                    self.server, self.client = socket.socketpair()
                    launch()
            finally:
                self.client.close()
                self.server.close()

        launch()
        self.thread = threading.Thread(target=supervise, daemon=True)
        self.thread.start()

    def close(self):
        self.stopping.set()
        try:
            self.server.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
        if self.thread:
            self.thread.join(timeout=5)
        else:
            self.client.close()
            self.server.close()


def gtk_main(fd):
    import subprocess
    import gi
    gi.require_version('Gtk', '3.0')
    gi.require_version('GdkX11', '3.0')
    from gi.repository import Gtk, Gdk, GdkX11, GLib, Pango

    channel = socket.socket(fileno=fd)
    channel.setblocking(False)
    pending = None
    slow_timer = None
    incoming = bytearray()

    def request(command, **kwargs):
        nonlocal pending, slow_timer
        if pending is not None:
            return
        def slow():
            nonlocal slow_timer
            slow_timer = None
            status.set_text('Selection pending' if command == 'select' else 'Waiting for list')
            return False

        pending = command
        slow_timer = GLib.timeout_add_seconds(3, slow)
        payload = json.dumps({'command': command, **kwargs}).encode() + b'\n'
        try:
            # One short nonblocking write. A partial frame is terminal, not a
            # reason to resend a selection on this or a replacement channel.
            if len(payload) > MAX_LINE or channel.send(payload) != len(payload):
                Gtk.main_quit()
        except OSError:
            Gtk.main_quit()

    def receive(_source, condition):
        nonlocal pending, slow_timer
        try:
            chunk = channel.recv(65537 - len(incoming))
            if not chunk or pending is None:
                raise ValueError('closed or unsolicited')
            incoming.extend(chunk)
            if len(incoming) > 65536:
                raise ValueError('oversized')
            if b'\n' not in incoming:
                return True
            if incoming.index(b'\n') != len(incoming) - 1:
                raise ValueError('unexpected frame')
            response = json.loads(incoming)
            incoming.clear()
            command, pending = pending, None
            if slow_timer is not None:
                GLib.source_remove(slow_timer)
                slow_timer = None
            status.set_text('Windows')
            if command == 'select':
                if response.get('status') != 'ok':
                    combo.set_tooltip_text('Selection unavailable or uncertain; no retry')
                refresh()
            elif not combo.get_property('popup-shown'):
                display(response)
            return True
        except (ValueError, OSError, KeyError, TypeError, AttributeError, RecursionError):
            Gtk.main_quit()
            return False

    window = Gtk.Window(title='Firefox windows')
    window.set_type_hint(Gdk.WindowTypeHint.DOCK)
    window.set_keep_above(True)
    window.set_focus_on_map(False)
    window.set_resizable(False)
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    box.set_border_width(3)
    status = Gtk.Label(label='Windows')
    box.pack_start(status, False, False, 3)
    combo = Gtk.ComboBoxText()
    # Grid-style single-column placement anchors the menu below this top-edge
    # dock. GTK's default active-row alignment puts preceding choices above
    # the framebuffer when a later window is selected.
    combo.set_wrap_width(1)
    combo.set_hexpand(True)
    combo.set_size_request(80, -1)
    for cell in combo.get_cells():
        cell.set_property('ellipsize', Pango.EllipsizeMode.END)
        cell.set_property('width-chars', 16)
    box.pack_start(combo, True, True, 0)
    owner = Gtk.Button(label='Return to owner')
    box.pack_start(owner, False, False, 0)
    window.add(box)
    cache = {'entries': [], 'epoch': None, 'updating': False, 'owner_scope': None}

    def choose(scope):
        if cache['updating'] or not scope:
            return
        if pending is None:
            combo.set_tooltip_text(None)
            combo.set_sensitive(False)
            owner.set_sensitive(False)
            request('select', scope=scope, epoch=cache['epoch'])
        else:
            status.set_text('Busy: not sent')
            cache['updating'] = True
            try:
                combo.set_active_id(cache.get('current'))
            finally:
                cache['updating'] = False

    def refresh():
        if pending is None and not combo.get_property('popup-shown'):
            request('list')
        return True

    def display(response):
        cache['updating'] = True
        try:
            if response.get('status') != 'ok':
                combo.set_sensitive(False)
                owner.set_sensitive(False)
                combo.set_tooltip_text('Window list temporarily unavailable')
                return
            entries = response['windows']
            if entries != cache['entries'] or response['epoch'] != cache['epoch']:
                combo.remove_all()
                cache.update(entries=entries, epoch=response['epoch'])
                for item in entries:
                    combo.append(item['scope'], item['label'])
            current = response.get('current')
            cache['current'] = current
            if current:
                combo.set_active_id(current)
            elif combo.get_active_id() not in {item['scope'] for item in entries}:
                combo.set_active(-1)
            combo.set_sensitive(bool(entries))
            cache['owner_scope'] = next((item['scope'] for item in entries if item['label'] == 'Owner window'), None)
            owner.set_sensitive(cache['owner_scope'] is not None)
        finally:
            cache['updating'] = False

    combo.set_sensitive(False)
    owner.set_sensitive(False)
    GLib.io_add_watch(fd, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, receive)
    combo.connect('changed', lambda *_: choose(combo.get_active_id()))
    owner.connect('clicked', lambda *_: choose(cache['owner_scope']))
    window.connect('destroy', Gtk.main_quit)
    screen = window.get_screen()
    def geometry(*_args):
        monitor = Gdk.Display.get_default().get_monitor(0).get_geometry()
        width = monitor.width
        window.set_size_request(width, -1)
        height = max(1, window.get_preferred_height()[1])
        window.resize(width, height)
        window.move(0, 0)
        if window.get_realized():
            xid = GdkX11.X11Window.get_xid(window.get_window())
            height = window.get_allocated_height()
            subprocess.run(['xprop', '-id', str(xid), '-f', '_NET_WM_STRUT_PARTIAL', '32c', '-set', '_NET_WM_STRUT_PARTIAL',
                            f'0, 0, {height}, 0, 0, 0, 0, 0, 0, {width - 1}, 0, 0'], check=True, capture_output=True)
    screen.connect('size-changed', geometry)
    window.connect('size-allocate', geometry)
    geometry()
    window.show_all()
    geometry()
    GLib.idle_add(request, 'list')
    GLib.timeout_add_seconds(2, refresh)
    Gtk.main()


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--gtk', action='store_true')
    parser.add_argument('--fd', type=int, required=True)
    args = parser.parse_args()
    if not args.gtk:
        raise SystemExit('controller is started by firefox-bridge-server')
    gtk_main(args.fd)
