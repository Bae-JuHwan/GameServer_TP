"""Integration checks against an explicit local load-test server."""
import asyncio
import struct
import subprocess
import tempfile
import time
import sys
from pathlib import Path
from rpg_load_test import ROOT, packet, receive

async def main():
    reader, writer = await asyncio.open_connection('127.0.0.1', 3500)
    login = packet(0, b'load_frame_test'.ljust(20, b'\0'))
    # Split the length, enum and body across separate TCP writes.
    for part in (login[:1], login[1:3], login[3:10], login[10:]):
        writer.write(part)
        await writer.drain()
        await asyncio.sleep(.03)
    while True:
        kind, body = await asyncio.wait_for(receive(reader), 5)
        if kind == 9:
            player, _, x, y = struct.unpack_from('<iihh', body)
            break
    # Two complete packets and a partial tail in one write; then finish the tail.
    moves = [packet(1, struct.pack('<hhi', x + (i % 2), y, 120)) for i in range(3)]
    writer.write(moves[0] + moves[1] + moves[2][:7])
    await writer.drain()
    await asyncio.sleep(.05)
    writer.write(moves[2][7:])
    await writer.drain()
    count = 0
    while count < 3:
        kind, body = await asyncio.wait_for(receive(reader), 5)
        if kind == 12 and struct.unpack_from('<i', body)[0] == player:
            count += 1
    writer.write(packet(7))
    await writer.drain()
    writer.close()
    await writer.wait_closed()
    # A move with a truncated declared size must disconnect without an out-of-bounds read.
    reader, writer = await asyncio.open_connection('127.0.0.1', 3500)
    writer.write(packet(1))
    await writer.drain()
    assert await asyncio.wait_for(reader.read(1), 5) == b''
    writer.close()
    await writer.wait_closed()
    print('PASS fragmented login, coalesced moves, partial tail, logout, invalid size')

if __name__ == '__main__':
    temporary_root = (ROOT / '.load-test').resolve()
    temporary_root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='rpg-protocol-', dir=temporary_root) as directory:
        # Validate the target before the context manager's recursive cleanup.
        assert Path(directory).resolve().parent == temporary_root
        log_path = Path(directory) / 'server.log'
        with log_path.open('w') as log:
            command = [str(ROOT / '.load-test/bin/Server.exe'), '--load-test', str(Path(directory) / 'metrics.csv')]
            if '--sync-send' in sys.argv:
                command.append('--sync-send')
            process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                deadline = time.monotonic() + 90
                while 'READY load_test=1' not in log_path.read_text(errors='replace'):
                    if process.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError('test server did not become ready')
                    time.sleep(.1)
                asyncio.run(main())
            finally:
                process.terminate()
                process.wait(timeout=10)
