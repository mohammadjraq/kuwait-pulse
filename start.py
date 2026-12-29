"""Supervisor: runs the API and workers, restarts any that exit, forwards shutdown."""
import os, pwd, shutil, signal, subprocess, sys, time
from pathlib import Path

PORT = os.getenv('PORT', '8000')
COMMANDS = {
    # --host "" listens on IPv4 and IPv6 (Railway private networking).
    'api': ['-m', 'uvicorn', 'backend:app', '--host', '', '--port', PORT, '--no-access-log'],
    'monitor': ['workers.py', 'monitor'],
    'scanner': ['workers.py', 'scanner'],
    'backfill': ['workers.py', 'backfill'],
    'agent': ['workers.py', 'agent'],
}
# Each process gets only the secrets it uses.
SECRETS = {'OPENAI_API_KEY': {'api', 'monitor', 'backfill'}, 'YOUTUBE_API_KEY': {'api', 'monitor'},
           'X_BEARER_TOKEN': {'api', 'monitor'},
           'INSTAGRAM_ACCESS_TOKEN': {'api', 'monitor'}, 'ADMIN_TOKEN': {'api'},
           'SERPER_API_KEY': {'api', 'agent'}, 'AGENT_TOKEN': {'api'}}


def drop_privileges():
    """Volumes mount as root: hand the data folder to an unprivileged user before reading untrusted files."""
    if os.getuid() != 0:
        return
    try:
        user = pwd.getpwnam('pulse')
    except KeyError:
        return
    for path in {Path(os.getenv('PULSE_DB', 'pulse.db')).parent, Path(os.getenv('PULSE_CACHE', 'cache'))}:
        path.mkdir(parents=True, exist_ok=True)
        shutil.chown(path, user.pw_uid, user.pw_gid)
        for child in path.rglob('*'):
            shutil.chown(child, user.pw_uid, user.pw_gid)
    os.setgroups([])
    os.setgid(user.pw_gid)
    os.setuid(user.pw_uid)


def spawn(name):
    # The API needs the key only to report whether search is configured and run manual searches.
    env = {k: v for k, v in os.environ.items() if k not in SECRETS or name in SECRETS[k]}
    return subprocess.Popen([sys.executable, *COMMANDS[name]], env=env)


def main():
    drop_privileges()
    import store
    with store.db() as c:  # create the schema once, before processes race for it
        store.get_keywords(c)
    stopping = []
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopping.append(True))
    children = {name: (spawn(name), time.time(), 0) for name in COMMANDS}
    while not stopping:
        time.sleep(1)
        for name, (proc, started, failures) in list(children.items()):
            if proc.poll() is None or stopping:
                continue
            failures = 1 if time.time() - started > 300 else failures + 1
            print(f'{name} exited with {proc.returncode}; restart {failures}', flush=True)
            if name == 'api' and failures > 5:
                stopping.append(True)  # let the platform restart the whole container
                break
            time.sleep(min(60, 2 ** failures))
            children[name] = (spawn(name), time.time(), failures)
    for proc, *_ in children.values():
        proc.terminate()
    for proc, *_ in children.values():
        try:
            proc.wait(8)
        except subprocess.TimeoutExpired:
            proc.kill()
    sys.exit(0 if not any(f > 5 for *_, f in children.values()) else 1)


if __name__ == '__main__':
    main()
