#!/usr/bin/env python3
"""
Linux Web Terminal - Direct Shell (No SSH needed)
Run on your Linux server: python3 app.py
Open browser: http://YOUR_SERVER_IP:5000
"""

import os
import pty
import fcntl
import termios
import struct
import threading
import json
import subprocess
import signal
from flask import Flask, render_template
from flask_sock import Sock

app = Flask(__name__)
app.secret_key = 'change-this-secret-key-2024'
sock = Sock(app)

# Active terminal processes: { ws_id: { 'fd': fd, 'pid': pid } }
terminals = {}


@app.route('/')
def index():
    return render_template('index.html')


@sock.route('/ws/terminal')
def terminal_ws(ws):
    """WebSocket: open a real bash shell directly on this server"""

    # Create a PTY (pseudo-terminal) with bash
    pid, fd = pty.fork()

    if pid == 0:
        # ── CHILD: run bash ──
        os.execvpe('bash', ['bash'], {
            **os.environ,
            'TERM': 'xterm-256color',
            'HOME': os.environ.get('HOME', '/root'),
            'SHELL': '/bin/bash',
        })
    else:
        # ── PARENT: relay data between browser ↔ bash ──
        ws_id = id(ws)
        terminals[ws_id] = {'fd': fd, 'pid': pid}

        # Make fd non-blocking
        flags = fcntl.fcntl(fd, fcntl.F_GETFL)
        fcntl.fcntl(fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)

        stop_event = threading.Event()

        def read_bash_output():
            """Read bash output → send to browser"""
            import select
            while not stop_event.is_set():
                try:
                    r, _, _ = select.select([fd], [], [], 0.04)
                    if r:
                        data = os.read(fd, 4096)
                        if data:
                            ws.send(json.dumps({
                                'type': 'output',
                                'data': data.decode('utf-8', errors='replace')
                            }))
                except OSError:
                    break
                except Exception:
                    break
            try:
                ws.send(json.dumps({'type': 'exit', 'data': '\r\n\x1b[31mShell exited.\x1b[0m\r\n'}))
            except Exception:
                pass

        reader = threading.Thread(target=read_bash_output, daemon=True)
        reader.start()

        try:
            while True:
                msg = ws.receive(timeout=60)
                if msg is None:
                    break
                try:
                    data = json.loads(msg)
                    t = data.get('type')

                    if t == 'input':
                        # Browser → bash
                        os.write(fd, data['data'].encode('utf-8', errors='replace'))

                    elif t == 'resize':
                        # Resize PTY
                        cols = data.get('cols', 80)
                        rows = data.get('rows', 24)
                        fcntl.ioctl(fd, termios.TIOCSWINSZ,
                                    struct.pack('HHHH', rows, cols, 0, 0))

                    elif t == 'ping':
                        ws.send(json.dumps({'type': 'pong'}))

                except Exception:
                    pass

        except Exception:
            pass
        finally:
            stop_event.set()
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass
            try:
                os.close(fd)
            except Exception:
                pass
            terminals.pop(ws_id, None)


if __name__ == '__main__':
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        server_ip = s.getsockname()[0]
        s.close()
    except Exception:
        server_ip = "localhost"

    print("=" * 55)
    print("  Linux Web Terminal (Direct Shell - No SSH)")
    print("=" * 55)
    print(f"  Local:    http://127.0.0.1:5000")
    print(f"  Network:  http://{server_ip}:5000")
    print("=" * 55)
    print("  Press Ctrl+C to stop")
    print("=" * 55)
    app.run(host='0.0.0.0', port=5000, debug=False)
