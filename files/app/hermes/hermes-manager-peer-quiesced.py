#!/usr/bin/python3
"""Fail closed unless the other manager's matching Hermes instance is quiescent."""

import os
import pwd
import re
import subprocess
import sys

PROPERTIES = ('Id', 'LoadState', 'ActiveState', 'SubState', 'UnitFileState', 'Job', 'MainPID', 'ControlPID', 'RefuseManualStart')
PEER_UNIT = re.compile(
    r'(?:hermes-(?:gateway|dashboard)@[a-z0-9_-]+\.service|'
    r'hermes-agent-request-gitlab-mr-notes(?:-dev)?\.(?:service|timer))'
)


def quiesced(stdout, unit, *, require_mask=False):
    pairs = [line.split('=', 1) for line in stdout.splitlines()]
    if any(len(pair) != 2 for pair in pairs):
        return False
    values = dict(pairs)
    if len(pairs) != len(PROPERTIES) or set(values) != set(PROPERTIES):
        return False
    if require_mask and (values['LoadState'], values['UnitFileState']) != ('masked', 'masked'):
        return False
    return (
        values['Id'] == unit
        and (values['ActiveState'], values['SubState']) == ('inactive', 'dead')
        and values['Job'] in ('', '0')
        and values['MainPID'] == values['ControlPID'] == '0'
        and (
            (values['LoadState'], values['UnitFileState']) in {
                ('masked', 'masked'), ('not-found', ''),
            }
            or (values['LoadState'] == 'loaded'
                and values['UnitFileState'] in {'disabled', 'static'}
                and values['RefuseManualStart'] == 'yes')
        )
    )


def main(args):
    if len(args) != 3:
        return 1
    manager, user, unit = args
    if (manager not in ('user', 'masked-user', 'system') or not re.fullmatch(r'[a-z_][a-z0-9_-]*', user)
            or not PEER_UNIT.fullmatch(unit)):
        return 1
    command = ['/usr/bin/systemctl']
    env = {'PATH': '/usr/bin:/usr/sbin', 'LC_ALL': 'C'}
    try:
        if manager in ('user', 'masked-user'):
            uid = pwd.getpwnam(user).pw_uid
            if os.geteuid() != uid:
                return 1
            runtime = f'/run/user/{uid}'
            env.update(XDG_RUNTIME_DIR=runtime, DBUS_SESSION_BUS_ADDRESS=f'unix:path={runtime}/bus')
            command.append('--user')
        result = subprocess.run(command + ['show', unit, *[f'-p{key}' for key in PROPERTIES]],
                                capture_output=True, text=True, timeout=5, check=False, env=env)
    except (OSError, KeyError, subprocess.TimeoutExpired, UnicodeError):
        return 1
    return int(result.returncode != 0 or not quiesced(result.stdout, unit, require_mask=manager == 'masked-user'))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
