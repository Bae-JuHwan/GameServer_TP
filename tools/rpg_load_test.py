"""Local-only RPG protocol driver (Python standard library, Windows CPU sampling)."""
import argparse
import asyncio
import csv
import ctypes
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import struct
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]

def packet(kind, body=b''):
    return struct.pack('<Bi', 5 + len(body), kind) + body

async def receive(reader):
    size = (await reader.readexactly(1))[0]
    if size < 5:
        raise ValueError(f'invalid packet size {size}')
    data = await reader.readexactly(size - 1)
    return struct.unpack_from('<i', data)[0], data[4:]

def percentile(values, q):
    values = sorted(values)
    return values[max(0, math.ceil(len(values) * q) - 1)] if values else None

def cpu_seconds(pid):
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.GetProcessTimes.argtypes = [ctypes.c_void_p] * 5
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    times = [ctypes.c_ulonglong() for _ in range(4)]
    try:
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            raise ctypes.WinError(ctypes.get_last_error())
        return (times[2].value + times[3].value) / 10_000_000
    finally:
        kernel.CloseHandle(handle)

async def run(args):
    out = Path(args.output).resolve()
    out.mkdir(parents=True, exist_ok=False)
    exe = Path(args.server).resolve()
    metadata = dict(vars(args), server_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
                    platform=platform.platform(), python=platform.python_version(),
                    logical_cpus=os.cpu_count(), shared_machine=True,
                    command=subprocess.list2cmdline([os.sys.executable, *os.sys.argv]),
                    git_revision=subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
                    git_diff=subprocess.check_output(['git', 'diff', '--', 'Server/Server/*.cpp', 'Server/Server/*.h'], cwd=ROOT, text=True, encoding='utf-8', errors='replace'))
    (out / 'metadata.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
    log = (out / 'server.log').open('w', encoding='utf-8')
    server_args = [str(exe), '--load-test', str(out / 'server.csv')]
    if args.sync_send:
        server_args.append('--sync-send')
    process = subprocess.Popen(server_args,
                               cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                               creationflags=subprocess.CREATE_NO_WINDOW)
    events = []
    states = [dict(connected=False, logged_in=False, active=False, sent=0, self_moves_received=0) for _ in range(args.clients)]
    phase = dict(start=float('inf'), end=float('inf'))
    stop = asyncio.Event()
    def event(index, kind, detail=''):
        events.append(dict(epoch_ms=int(time.time()*1000), client=index, event=kind, detail=detail))

    async def client(index):
        state = states[index]
        writer = None
        rx = None
        stage = 'connect'
        try:
            await asyncio.sleep(index * args.ramp_ms / 1000)
            reader, writer = await asyncio.wait_for(asyncio.open_connection('127.0.0.1', 3500), args.timeout)
            state['connected'] = True
            event(index, 'connected')
            stage = 'login'
            writer.write(packet(0, f'load_{index:05}'.encode().ljust(20, b'\0')))
            await writer.drain()
            async def login():
                success = False
                while True:
                    kind, body = await receive(reader)
                    if kind == 8:
                        if not body[0]:
                            raise ValueError('login rejected')
                        success = True
                    if kind == 9 and success:
                        state['player_id'], _, state['x'], state['y'] = struct.unpack_from('<iihh', body)
                        return
            await asyncio.wait_for(login(), args.timeout)
            state['logged_in'] = state['active'] = True
            event(index, 'logged_in')
            stage = 'session'
            origin_x, origin_y = state['x'], state['y']
            async def drain():
                while True:
                    kind, body = await receive(reader)
                    if kind == 12:
                        player, x, y, _ = struct.unpack('<ihhi', body)
                        if player == state['player_id']:
                            state['x'], state['y'] = x, y
                            if phase['start'] <= time.perf_counter() < phase['end']:
                                state['self_moves_received'] += 1
                    # Broadcasts are drained, never counted as request acknowledgements.
            rx = asyncio.create_task(drain())
            tick = 0
            deadline = time.perf_counter() + (index % 10) * args.interval_ms / 10000
            while not stop.is_set():
                if rx.done():
                    await rx
                now = time.perf_counter()
                if now < deadline:
                    await asyncio.sleep(min(deadline - now, .05))
                    continue
                target_x = origin_x + (1 if tick % 2 == 0 else 0)
                writer.write(packet(1, struct.pack('<hhi', target_x, origin_y, args.interval_ms)))
                await asyncio.wait_for(writer.drain(), args.timeout)
                if phase['start'] <= now < phase['end']:
                    state['sent'] += 1
                tick += 1
                deadline = max(deadline + args.interval_ms/1000, now)
        except asyncio.TimeoutError:
            event(index, 'timeout', stage)
        except (OSError, ValueError, asyncio.IncompleteReadError) as error:
            event(index, 'failure', f'{stage}: {error}')
        finally:
            state['active'] = False
            if rx:
                rx.cancel()
                await asyncio.gather(rx, return_exceptions=True)
            if writer:
                writer.close()
                try:
                    await writer.wait_closed()
                except OSError:
                    pass

    tasks = []
    try:
        ready_deadline = time.perf_counter() + 90
        while 'READY load_test=1' not in (out / 'server.log').read_text(encoding='utf-8', errors='replace'):
            if process.poll() is not None:
                raise RuntimeError('server exited; see server.log (port conflict or build error)')
            if time.perf_counter() > ready_deadline:
                raise RuntimeError('server readiness timed out')
            await asyncio.sleep(.1)
        tasks = [asyncio.create_task(client(i)) for i in range(args.clients)]
        await asyncio.sleep(args.clients * args.ramp_ms / 1000 + args.timeout)
        await asyncio.sleep(args.warmup)
        phase['start'] = time.perf_counter()
        target_end = phase['start'] + args.duration
        start_epoch = time.time() * 1000
        previous_time, previous_cpu = phase['start'], cpu_seconds(process.pid)
        initial_cpu = previous_cpu
        samples = []
        while time.perf_counter() < target_end:
            await asyncio.sleep(min(1, max(0, target_end - time.perf_counter())))
            now, cpu = time.perf_counter(), cpu_seconds(process.pid)
            samples.append(dict(epoch_ms=int(time.time()*1000), active_sessions=sum(s['active'] for s in states),
                                server_cpu_one_core_percent=100*(cpu-previous_cpu)/(now-previous_time)))
            previous_time, previous_cpu = now, cpu
        end_epoch = time.time() * 1000
        phase['end'] = time.perf_counter()
        stop.set()
        await asyncio.gather(*tasks)
        await asyncio.sleep(1)  # allow last server work to finish and flush; excluded from measurement
        rows = list(csv.DictReader((out / 'server.csv').open(encoding='utf-8')))
        moves = [r for r in rows if start_epoch <= int(r['epoch_ms']) < end_epoch]
        summary = dict(clients=args.clients, connected=sum(s['connected'] for s in states),
                       logged_in=sum(s['logged_in'] for s in states),
                       active_min=min(s['active_sessions'] for s in samples), active_max=max(s['active_sessions'] for s in samples),
                       duration_seconds=(end_epoch-start_epoch)/1000, start_epoch_ms=start_epoch, end_epoch_ms=end_epoch,
                       offered_rps=args.clients*1000/args.interval_ms,
                       sent=sum(s['sent'] for s in states), processed=len(moves),
                       self_moves_received=sum(s['self_moves_received'] for s in states),
                       processed_rps=len(moves)/((end_epoch-start_epoch)/1000),
                       accepted=sum(int(r['accepted']) for r in moves),
                       failures=sum(e['event']=='failure' for e in events), timeouts=sum(e['event']=='timeout' for e in events),
                       server_cpu_one_core_percent_mean=100*(previous_cpu-initial_cpu)/(previous_time-phase['start']))
        for field in ('total_ms', 'lock_wait_ms', 'locked_ms', 'broadcast_ms', 'visibility_ms'):
            for q in (.5, .95):
                summary[f'{field}_p{int(q*100)}'] = percentile([float(r[field]) for r in moves], q)
        (out / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
        for filename, data, fields in [('sessions.csv', samples, list(samples[0])),
                                      ('events.csv', events, ['epoch_ms', 'client', 'event', 'detail'])]:
            with (out / filename).open('w', newline='', encoding='utf-8') as stream:
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                writer.writerows(data)
        print(json.dumps(summary, indent=2))
    finally:
        stop.set()
        for task in tasks:
            if not task.done(): task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)
        log.close()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server', default=str(ROOT / '.load-test/bin/Server.exe'))
    parser.add_argument('--sync-send', action='store_true', help='baseline: send on the logic thread')
    parser.add_argument('--clients', type=int, default=5)
    parser.add_argument('--interval-ms', type=int, default=120)
    parser.add_argument('--ramp-ms', type=int, default=20)
    parser.add_argument('--warmup', type=float, default=3)
    parser.add_argument('--duration', type=float, default=10)
    parser.add_argument('--timeout', type=float, default=5)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    if not 1 <= args.clients <= 1000 or min(args.interval_ms, args.timeout, args.duration) <= 0 or min(args.warmup, args.ramp_ms) < 0:
        parser.error('local harness clients: 1..1000; interval/timeout/duration > 0; warmup/ramp >= 0')
    asyncio.run(run(args))

if __name__ == '__main__':
    main()
