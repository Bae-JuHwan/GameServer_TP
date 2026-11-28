"""Production-mode handlers with an in-memory DB fixture; never opens SQL."""
import argparse
import asyncio
import json
from pathlib import Path
import struct
import subprocess
import time

from rpg_load_test import ROOT, packet, receive

async def until(reader, predicate):
    async def wait():
        while True:
            kind, body = await receive(reader)
            if predicate(kind, body):
                return body
    return await asyncio.wait_for(wait(), 5)

async def login(name):
    reader, writer = await asyncio.open_connection('127.0.0.1', 3500)
    data = packet(0, name.encode('ascii').ljust(20, b'\0'))
    for part in (data[:1], data[1:3], data[3:10], data[10:]):
        writer.write(part)
        await writer.drain()
        await asyncio.sleep(.02)
    result = await until(reader, lambda k, b: k == 8)
    assert result[0], 'login failed'
    avatar = await until(reader, lambda k, b: k == 9)
    return reader, writer, struct.unpack('<iihhiiQBB', avatar)

async def logout(reader, writer):
    writer.write(packet(7))
    await writer.drain()
    await asyncio.wait_for(reader.read(), 5)  # EOF follows RemoveClient and sender join
    writer.close()
    await writer.wait_closed()

async def check():
    checks = []
    reader, writer, avatar = await login('persisted_fixture')
    player, _, x, y, hp, max_hp, exp, level, dash = avatar
    assert (x, y, hp, max_hp, exp, level, dash) == (805, 850, 200, 200, 350, 17, 1)
    checks.append('normal-mode login loads level 17 and saved status from fixture')
    moves = [packet(1, struct.pack('<hhi', x + i, y, 120)) for i in (1, 0, 1)]
    writer.write(moves[0] + moves[1] + moves[2][:7])
    await writer.drain()
    await asyncio.sleep(.03)
    writer.write(moves[2][7:])
    await writer.drain()
    positions = []
    while len(positions) < 3:
        body = await until(reader, lambda k, b: k == 12 and struct.unpack_from('<i', b)[0] == player)
        _, mx, my, move_time = struct.unpack('<ihhi', body)
        positions.append((mx, my, move_time))
    assert positions == [(806, 850, 120), (805, 850, 120), (806, 850, 120)], positions
    checks.append('fragmented/coalesced movement preserves request order and self updates')
    writer.write(packet(3, struct.pack('<i', 2)))  # A: attack
    writer.write(packet(2, b'after_attack'.ljust(200, b'\0')))
    await writer.drain()
    await until(reader, lambda k, b: k == 13 and b'after_attack' in b)
    checks.append('attack packet accepted; following chat processed on same session')
    writer.write(packet(6, struct.pack('<i', 2)))  # S: skill unlocked in fixture
    await writer.drain()
    await until(reader, lambda k, b: k == 17 and struct.unpack_from('<i', b)[0] == player)
    checks.append('skill effect broadcast delivered through production queued sender')
    await logout(reader, writer)
    reader, writer, avatar = await login('persisted_fixture')
    assert avatar[2:4] == (806, 850) and avatar[7:] == (17, 1), avatar
    checks.append('logout/reconnect retains fixture position, level and unlock state')
    # Numeric map keys send a distant C2S_MOVE with move_time=0.
    writer.write(packet(1, struct.pack('<hhi', 1100, 1000, 0)))
    await writer.drain()
    body = await until(reader, lambda k, b: k == 12 and struct.unpack_from('<i', b)[0] == avatar[0])
    assert struct.unpack('<ihhi', body)[1:] == (1100, 1000, 0)
    checks.append('map-key style distant movement accepted and echoed')
    await logout(reader, writer)
    reader, writer = await asyncio.open_connection('127.0.0.1', 3500)
    writer.write(packet(1))  # wrong size for move: reject before reading body
    await writer.drain()
    assert await asyncio.wait_for(reader.read(1), 5) == b''
    writer.close()
    await writer.wait_closed()
    checks.append('normal mode rejects malformed packet size without breaking server')
    reader, writer, avatar = await login('persisted_fixture')
    assert avatar[7] == 17
    await logout(reader, writer)
    return checks

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    parser.add_argument('--keep-open', action='store_true', help='keep fixture server for a separate GUI test')
    args = parser.parse_args()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    exe = ROOT / '.load-test/integration/Server.exe'
    log_path = output / 'server.log'
    with log_path.open('w', encoding='utf-8') as log:
        process = subprocess.Popen([str(exe)], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                   creationflags=subprocess.CREATE_NO_WINDOW)
        passed = False
        try:
            deadline = time.monotonic() + 60
            while 'READY load_test=0' not in (text := log_path.read_text(errors='replace')):
                if process.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError('fixture server not ready; see server.log')
                time.sleep(.1)
            assert 'RPG_TEST_DATABASE_FIXTURE: in-memory only; no SQL connections' in text
            assert 'sender=queued database=connected' in text
            checks = asyncio.run(check())
            result = dict(passed=True, mode='normal', sender='queued', database='in-memory fixture, not SQL',
                          checks=checks, server_pid=process.pid)
            (output / 'result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
            print(json.dumps(result, indent=2))
            passed = True
        finally:
            if not (passed and args.keep_open):
                if process.poll() is None:
                    process.terminate()
                process.wait(timeout=10)

if __name__ == '__main__':
    main()
