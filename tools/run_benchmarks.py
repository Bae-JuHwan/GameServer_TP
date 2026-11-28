"""Paired, sequential matrix; both modes use the same Release x64 executable."""
import argparse
import subprocess
import sys
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', default='benchmarks/paired')
parser.add_argument('--duration', type=float, default=15)
parser.add_argument('--clients', nargs='+', type=int, default=[5, 50, 100, 200])
parser.add_argument('--repeats', type=int, default=1)
args = parser.parse_args()
for clients in args.clients:
    for repeat in range(1, args.repeats + 1):
        for mode in ('sync', 'queued'):
            command = [sys.executable, str(Path(__file__).with_name('rpg_load_test.py')),
                       '--clients', str(clients), '--duration', str(args.duration),
                       '--output', str(Path(args.output) / f'{mode}-{clients}-r{repeat}')]
            if mode == 'sync':
                command.append('--sync-send')
            subprocess.run(command, check=True)
