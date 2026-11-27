"""Opt-in runner for extracted ucode, confined to a fresh router scratch directory."""
import argparse
import re
import shlex
import subprocess
from contextlib import contextmanager
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1] / 'root/usr/share/rpcd/ucode/homestatus.uc'


def extract(fixture):
    src = SOURCE.read_text(encoding='utf-8')
    block = src[src.index('const CURL ='):src.index('// ------------------------------------------------------------------ methods')]
    runtime = "const PROBE_BASE = '/tmp/homestatus-netprobe';"
    if block.count(runtime) != 1 or block.count('popen(') != 1:
        raise RuntimeError('fixture could not isolate the runtime path and curl executor')
    return fixture + block.replace(runtime, "const PROBE_BASE = ARGV[0] + '/runtime';").replace('popen(', 'fixture_popen(')


@contextmanager
def router_fixture(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument('--host', required=True, help='explicit SSH target, e.g. root@router')
    parser.add_argument('--identity', required=True, type=Path, help='SSH private key path')
    args = parser.parse_args()
    if not args.identity.is_file():
        parser.error('SSH identity file does not exist')
    ssh = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', '-o',
           'StrictHostKeyChecking=yes', '-i', str(args.identity), '--', args.host]

    def run(command, data=None):
        proc = subprocess.run(ssh + [command], input=data, text=True, encoding='utf-8',
                              capture_output=True, timeout=60)
        if proc.returncode:
            raise RuntimeError(f'{proc.stdout}{proc.stderr}'.strip() or f'SSH returned {proc.returncode}')
        return proc.stdout

    scratch = run('mktemp -d /tmp/homestatus-fixture.XXXXXX').strip()
    if not re.fullmatch(r'/tmp/homestatus-fixture\.[a-zA-Z0-9]{6}', scratch):
        raise RuntimeError('unexpected router scratch directory')
    path = shlex.quote(scratch)
    try:
        yield run, path
    finally:
        run(f'rm -rf -- {path}')
