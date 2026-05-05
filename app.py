#!/usr/bin/env python3
"""
Linux Web Terminal - Python Flask + WebSocket SSH Terminal
Run this on your Linux server: python3 app.py
Then open browser: http://YOUR_SERVER_IP:5000
"""

import os
import sys
import json
import threading
import time
import select
import socket
import paramiko
from flask import Flask, render_template, request, jsonify, session
from flask_sock import Sock

app = Flask(__name__)
app.secret_key = os.urandom(24)  # Change this to a fixed secret in production

sock = Sock(app)

# Store active SSH sessions
ssh_sessions = {}
ssh_channels = {}
session_lock = threading.Lock()


def cleanup_session(session_id):
    """Clean up SSH session resources"""
    with session_lock:
        if session_id in ssh_channels:
            try:
                ssh_channels[session_id].close()
            except:
                pass
            del ssh_channels[session_id]
        if session_id in ssh_sessions:
            try:
                ssh_sessions[session_id].close()
            except:
                pass
            del ssh_sessions[session_id]


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/connect', methods=['POST'])
def connect_ssh():
    """Establish SSH connection"""
    data = request.get_json()
    host = data.get('host', '').strip()
    port = int(data.get('port', 22))
    username = data.get('username', '').strip()
    password = data.get('password', '')
    auth_type = data.get('auth_type', 'password')
    private_key_text = data.get('private_key', '')

    if not host or not username:
        return jsonify({'success': False, 'error': 'Host and username are required'})

    try:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

        connect_kwargs = {
            'hostname': host,
            'port': port,
            'username': username,
            'timeout': 15,
            'allow_agent': False,
            'look_for_keys': False,
        }

        if auth_type == 'key' and private_key_text:
            import io
            key_file = io.StringIO(private_key_text)
            try:
                pkey = paramiko.RSAKey.from_private_key(key_file)
            except:
                key_file.seek(0)
                try:
                    pkey = paramiko.Ed25519Key.from_private_key(key_file)
                except:
                    key_file.seek(0)
                    pkey = paramiko.ECDSAKey.from_private_key(key_file)
            connect_kwargs['pkey'] = pkey
        else:
            connect_kwargs['password'] = password

        client.connect(**connect_kwargs)

        # Generate session ID
        import secrets
        session_id = secrets.token_hex(16)

        with session_lock:
            ssh_sessions[session_id] = client

        return jsonify({
            'success': True,
            'session_id': session_id,
            'message': f'Connected to {username}@{host}:{port}'
        })

    except paramiko.AuthenticationException:
        return jsonify({'success': False, 'error': 'Authentication failed. Check username/password.'})
    except paramiko.SSHException as e:
        return jsonify({'success': False, 'error': f'SSH error: {str(e)}'})
    except socket.timeout:
        return jsonify({'success': False, 'error': 'Connection timed out. Check host and port.'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/disconnect', methods=['POST'])
def disconnect_ssh():
    """Disconnect SSH session"""
    data = request.get_json()
    session_id = data.get('session_id')
    if session_id:
        cleanup_session(session_id)
    return jsonify({'success': True})


@sock.route('/ws/terminal/<session_id>')
def terminal_ws(ws, session_id):
    """WebSocket handler for terminal I/O"""
    with session_lock:
        client = ssh_sessions.get(session_id)

    if not client:
        ws.send(json.dumps({'type': 'error', 'data': 'Session not found or expired'}))
        return

    try:
        # Open PTY channel
        channel = client.invoke_shell(term='xterm-256color', width=220, height=50)
        channel.setblocking(False)

        with session_lock:
            ssh_channels[session_id] = channel

        ws.send(json.dumps({'type': 'connected', 'data': ''}))

        def read_from_ssh():
            """Read output from SSH and send to WebSocket"""
            while True:
                try:
                    if channel.closed:
                        break
                    r, _, _ = select.select([channel], [], [], 0.05)
                    if r:
                        data = channel.recv(4096)
                        if not data:
                            break
                        ws.send(json.dumps({'type': 'output', 'data': data.decode('utf-8', errors='replace')}))
                except Exception:
                    break
            try:
                ws.send(json.dumps({'type': 'disconnected', 'data': '\r\n\033[31mConnection closed.\033[0m\r\n'}))
            except:
                pass

        reader_thread = threading.Thread(target=read_from_ssh, daemon=True)
        reader_thread.start()

        # Read from WebSocket and send to SSH
        while True:
            try:
                msg = ws.receive(timeout=60)
                if msg is None:
                    break
                data = json.loads(msg)
                msg_type = data.get('type')

                if msg_type == 'input':
                    if not channel.closed:
                        channel.send(data.get('data', ''))

                elif msg_type == 'resize':
                    cols = data.get('cols', 80)
                    rows = data.get('rows', 24)
                    channel.resize_pty(width=cols, height=rows)

                elif msg_type == 'ping':
                    ws.send(json.dumps({'type': 'pong'}))

            except Exception:
                break

    except Exception as e:
        try:
            ws.send(json.dumps({'type': 'error', 'data': str(e)}))
        except:
            pass
    finally:
        cleanup_session(session_id)


@app.route('/api/sftp/list', methods=['POST'])
def sftp_list():
    """List files via SFTP"""
    data = request.get_json()
    session_id = data.get('session_id')
    path = data.get('path', '/')

    with session_lock:
        client = ssh_sessions.get(session_id)

    if not client:
        return jsonify({'success': False, 'error': 'Session not found'})

    try:
        sftp = client.open_sftp()
        items = []
        for attr in sftp.listdir_attr(path):
            import stat
            is_dir = stat.S_ISDIR(attr.st_mode)
            items.append({
                'name': attr.filename,
                'is_dir': is_dir,
                'size': attr.st_size,
                'modified': attr.st_mtime,
                'permissions': oct(attr.st_mode)[-3:]
            })
        sftp.close()
        # Sort: folders first
        items.sort(key=lambda x: (not x['is_dir'], x['name'].lower()))
        return jsonify({'success': True, 'items': items, 'path': path})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


if __name__ == '__main__':
    # Auto-detect server IP
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        server_ip = s.getsockname()[0]
        s.close()
    except Exception:
        server_ip = "YOUR_SERVER_IP"

    print("=" * 60)
    print("  Linux Web Terminal - Starting Server")
    print("=" * 60)
    print(f"  Local:    http://127.0.0.1:5000")
    print(f"  Network:  http://{server_ip}:5000")
    print("=" * 60)
    print("  Press Ctrl+C to stop")
    print("=" * 60)
    app.run(host='0.0.0.0', port=5000, debug=False)
