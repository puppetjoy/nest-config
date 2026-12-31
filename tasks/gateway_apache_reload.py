#!/usr/bin/python3 -I
"""Validate the installed Gateway vhosts and gracefully reload Apache."""
import json
import socket
import subprocess
import sys


def run(*args):
    return subprocess.check_output(args, stderr=subprocess.DEVNULL).strip()


def active_pid():
    run('systemctl', 'is-active', '--quiet', 'apache2.service')
    pid = int(run('systemctl', 'show', '-p', 'MainPID', '--value', 'apache2.service'))
    if pid <= 1:
        raise ValueError
    return pid


def main():
    args = json.load(sys.stdin)
    if socket.gethostname().split('.')[0] != 'gateway':
        raise ValueError
    pid = active_pid()
    run('/usr/sbin/apache2', '-DFOREGROUND', '-t')
    reload_service = args.get('_noop', False) is False
    if reload_service:
        run('systemctl', 'reload', 'apache2.service')
    if active_pid() != pid:
        raise ValueError
    print(json.dumps({'syntax': 'ok', 'reloaded': reload_service, 'pid': pid}))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError):
        sys.exit('Gateway Apache check or reload failed; verify service state before retrying')
