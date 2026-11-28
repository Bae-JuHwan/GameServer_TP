"""Regenerate the comparison CSV and portfolio draft from actual paired runs."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--input', default='benchmarks/final-paired')
parser.add_argument('--matched', help='optional directory with the extra matched-input pair')
parser.add_argument('--output', default='docs/rpg-load-test.md')
args = parser.parse_args()
source = Path(args.input).resolve()
destination = Path(args.output).resolve()
destination.parent.mkdir(parents=True, exist_ok=True)
runs = []
for path in source.glob('*/summary.json'):
    summary = json.loads(path.read_text(encoding='utf-8'))
    metadata = json.loads(path.with_name('metadata.json').read_text(encoding='utf-8'))
    runs.append((path.parent, summary, metadata))
runs.sort(key=lambda run: (run[1]['clients'], not run[2]['sync_send']))
assert len(runs) == 8, 'Expected one sync/queued pair for each of 5, 50, 100, 200 clients'
assert len({metadata['server_sha256'] for _, _, metadata in runs}) == 1, 'Use the same binary in both modes'
with (source / 'comparison.csv').open('w', newline='', encoding='utf-8') as stream:
    writer = csv.DictWriter(stream, fieldnames=['run', *runs[0][1]])
    writer.writeheader()
    for path, summary, _ in runs:
        writer.writerow(dict(run=path.name, **summary))

table = ['| 세션 | 송신 방식 | 목표 요청/s | 실제 송신/s | 서버 처리/s | 자기 이동 수신/s | 내부 p50/p95 ms | 잠금 대기 p95 ms | CPU % |',
         '|---:|---|---:|---:|---:|---:|---:|---:|---:|']
for _, s, m in runs:
    table.append(f"| {s['clients']} | {'동기' if m['sync_send'] else '대기열'} | {s['offered_rps']:.1f} | {s['sent']/s['duration_seconds']:.1f} | {s['processed_rps']:.1f} | "
                 f"{s['self_moves_received']/s['duration_seconds']:.1f} | {s['total_ms_p50']:.3f} / {s['total_ms_p95']:.3f} | "
                 f"{s['lock_wait_ms_p95']:.3f} | {s['server_cpu_one_core_percent_mean']:.1f} |")
sync200 = next(s for _, s, m in runs if s['clients'] == 200 and m['sync_send'])
queued200 = next(s for _, s, m in runs if s['clients'] == 200 and not m['sync_send'])
sync100 = next(s for _, s, m in runs if s['clients'] == 100 and m['sync_send'])
relative = lambda path: os.path.relpath(path, destination.parent).replace('\\', '/')
links = '\n'.join(f"- [{path.name}]({relative(path)}/summary.json): [요청별 CSV]({relative(path)}/server.csv), "
                  f"[세션·CPU]({relative(path)}/sessions.csv), [접속 이벤트]({relative(path)}/events.csv), "
                  f"[서버 로그]({relative(path)}/server.log), [명령·환경·실행 파일 해시]({relative(path)}/metadata.json)"
                  for path, _, _ in runs)
matched = []
for path in (Path(args.matched).resolve().glob('*/summary.json') if args.matched else []):
    s = json.loads(path.read_text(encoding='utf-8'))
    m = json.loads(path.with_name('metadata.json').read_text(encoding='utf-8'))
    assert m['server_sha256'] == runs[0][2]['server_sha256']
    matched.append((path.parent, s, m))
matched.sort(key=lambda run: not run[2]['sync_send'])
matched_text = ''
portfolio_result = f"200세션·120ms 설정에서 서버 처리량은 {sync200['processed_rps']:.1f} → {queued200['processed_rps']:.1f} 요청/s, 내부 처리 p95는 {sync200['total_ms_p95']:.3f} → {queued200['total_ms_p95']:.3f}ms였다. 대기열 방식의 CPU 증가와 부하 도구의 목표 입력률 미달도 함께 공개했다."
if len(matched) == 2:
    matched_rows = ['| 송신 방식 | 실제 송신/s | 서버 처리/s | 자기 이동 수신/s | 내부 p95 ms | CPU % |', '|---|---:|---:|---:|---:|---:|']
    for path, s, m in matched:
        matched_rows.append(f"| {'동기' if m['sync_send'] else '대기열'} | {s['sent']/s['duration_seconds']:.1f} | {s['processed_rps']:.1f} | {s['self_moves_received']/s['duration_seconds']:.1f} | {s['total_ms_p95']:.3f} | {s['server_cpu_one_core_percent_mean']:.1f} |")
        links += f"\n- [추가 비교 {path.name}]({relative(path)}/summary.json): [원본 CSV]({relative(path)}/server.csv), [세션·CPU]({relative(path)}/sessions.csv), [접속 이벤트]({relative(path)}/events.csv), [서버 로그]({relative(path)}/server.log), [실행 조건]({relative(path)}/metadata.json)"
    matched_text = '입력률을 맞춰 확인하기 위해 200명·240ms 주기(목표 833.3요청/s)로 양쪽을 각 15초 한 번 더 실행했다. 동일 바이너리·초기 월드·준비 조건을 사용했다.\n\n' + '\n'.join(matched_rows)
    before, after = matched[0][1], matched[1][1]
    portfolio_result = f"실제 입력률을 약 833요청/s로 맞춘 200세션·240ms 비교에서 서버 처리량은 {before['processed_rps']:.1f} → {after['processed_rps']:.1f} 요청/s, 내부 처리 p95는 {before['total_ms_p95']:.3f} → {after['total_ms_p95']:.3f}ms였다. CPU 사용량은 한 논리 프로세서 100% 기준 {before['server_cpu_one_core_percent_mean']:.1f}% → {after['server_cpu_one_core_percent_mean']:.1f}%로 증가했다. 120ms 조건에서는 부하 도구의 목표 입력률 미달도 기록했다."
document = f'''# RPG 서버 부하 테스트와 송신 병목 개선

> 현재 적용 범위: 일반 게임 서버에도 세션별 송신 대기열과 패킷 길이 검증을 기본 적용했다. 기존 동기 송신은 로컬 부하 테스트의 `--sync-send` 기준선에서만 사용한다. 아래 수치는 DB를 비활성화한 부하 측정 결과이며, 적용 후 일반 모드 회귀 검증은 [별도 기록](production-validation.md)으로 구분한다.

## 조건

- Windows 로컬 루프백 127.0.0.1:3500, Visual Studio 2026 MSBuild / v143, Release x64.
- 테스트 PC: AMD Ryzen 5 7500F, 물리 6코어 / 논리 12프로세서. OS: `{runs[0][2]['platform']}`.
- 서버와 Python {runs[0][2]['python']} 부하 도구를 같은 PC에서 실행했다. CPU·메모리·스케줄러·네트워크 자원을 공유하므로 독립된 부하 발생기 측정과 다를 수 있다.
- 실제 월드 배치: **몬스터 82,000마리, 포션 8,000개, 마을 NPC 4개**. 동시 접속은 **5/50/100/200명**이다. `NUM_NPCS=200000`은 실제 배치 수가 아니다.
- `--load-test`는 루프백에만 바인딩하며 DB 연결을 생략한다. `load_00000` 형태의 임시 이름을 사용한다. DB 읽기·저장 성능은 이 결과에 포함되지 않는다.
- 월드 배치·AI 난수 시드 20261128, 마을 내 결정적 시작 좌표. 몬스터·NPC AI는 활성 상태지만 마을 이동 시나리오이므로 전투 부하는 검증하지 않았다. 스레드 스케줄과 AI 실행 시점까지 결정적인 것은 아니다.
- 각 세션은 로그인 성공과 자기 아바타 수신 후, 시작 좌표와 오른쪽 한 칸 사이를 120ms마다 왕복 요청한다. 요청 속도를 RTT로 제한하지 않는다. 연결 시작 간격은 20ms이고, 연결 시작 구간 + 로그인 제한 시간 5초 후 준비 시간 3초를 둔다. 그동안에도 이동 요청을 보낸다. 이후 **15초 측정, 조건별 각 1회** 실행했다.
- 양쪽 모두 같은 실행 파일과 수신·계측 코드를 사용했다. 동기 기준선만 `--sync-send`를 지정하여 기존 직접 `send()` 경로를 사용한다. 동일 실행 파일 SHA-256: `{runs[0][2]['server_sha256']}`.

## 관찰

100명 동기 송신에서 내부 처리 p95는 {sync100['total_ms_p95']:.3f}ms, 잠금 대기 p95는 {sync100['lock_wait_ms_p95']:.3f}ms였다. 방송 구간 p50은 {sync100['broadcast_ms_p50']:.3f}ms로 잠금 보유 p50 {sync100['locked_ms_p50']:.3f}ms의 대부분을 차지했다. 각 이동마다 전체 접속자에게 동기 송신하는 동안 `clientsMutex`를 유지하여 다른 이동 요청이 대기했다. 가시 범위 갱신 p50은 {sync100['visibility_ms_p50']:.3f}ms였다. 각 구간의 백분위수는 서로 다른 표본이므로 합산해서 총 지연으로 해석하지 않는다.

## 변경

`SendAll`에서 세션별 송신 대기열에 패킷을 복사하고, 해당 세션의 송신 스레드가 순서대로 전송하도록 변경했다. 이미 대기 중인 패킷은 묶어서 송신하며 추가 패킷을 기다리는 지연은 두지 않았다. 패킷 복사·대기열 등록은 기존 잠금 구간에 남아 있지만 실제 네트워크 `send()`는 그 밖에서 실행된다. `SendAll=true`는 대기열 등록 성공을 뜻하며 전송 완료를 뜻하지 않는다.

대기 중인 페이로드는 세션당 1MiB로 제한했다. 전송 중인 배치는 별도다. 한도 초과나 송신 오류 시 소켓을 shutdown하여 수신 스레드의 정리를 유도한다. 종료 시 막힌 송신을 깨우고 스레드를 join한 후 소켓을 닫는다. 종료 로그에 최대 대기량, 한도 초과, 송신 실패 횟수를 남긴다. 송신 스레드가 세션마다 추가되므로 높은 접속 수에서 스케줄링 비용과 메모리 사용량이 늘 수 있다.

측정 신뢰성을 위해 TCP 수신의 분할 패킷 나머지를 보존하고 패킷 종류별 길이를 검증했다. 이 수정은 비교 양쪽에 동일하게 적용했으며, 별도의 처리량 개선 원인으로 주장하지 않는다.

## 결과

{chr(10).join(table)}

200명에서 측정 구간 서버 처리량은 **{sync200['processed_rps']:.1f} → {queued200['processed_rps']:.1f} 요청/s**, 내부 처리 p95는 **{sync200['total_ms_p95']:.3f} → {queued200['total_ms_p95']:.3f}ms**였다. 이 수치는 아래에 정의한 서버 내부 구간에만 해당한다. CPU 변화와 실제 수신량도 함께 비교해야 한다.

200명·120ms에서는 대기열 방식의 CPU와 같은 PC의 Python 부하 도구가 자원을 경쟁하여 실제 입력률이 목표보다 낮아졌다. 따라서 이 행을 목표 1,666.7요청/s를 모두 감당한 결과로 해석하지 않는다. 계측 루프가 늦게 깨어나면 실제 측정 시간이 15초를 조금 넘을 수 있으며, 모든 요청률과 CPU 평균은 기록된 실제 구간으로 계산한다.

{matched_text}

모든 시나리오의 접속·로그인·최소/최대 유지 세션 수와 실패·타임아웃은 원본 `summary.json` 및 이벤트 CSV에 기록했다. CPU는 프로세스의 kernel+user 누적 시간을 1초 간격으로 차분한 값이며, **논리 프로세서 하나를 완전히 사용하면 100%**이다. PC 전체 사용률에 가까운 비율로 보려면 12로 나눈다. 전체 PC CPU 측정값은 아니다.

## 지표의 범위

- `total_ms`: 완성된 이동 패킷의 switch 진입부터 해당 case 종료까지. 충돌 확인, 잠금 대기, 상태 갱신, 방송 또는 송신 대기열 등록, 가시 범위 동기화와 DB 호출 지점을 포함한다. 이 테스트의 DB는 비활성이다.
- TCP 전송 시간, OS 수신 버퍼에서의 대기, recv 전 대기, 이전 패킷 처리를 기다린 시간, 송신 대기열 체류 시간, 클라이언트 수신 시간은 `total_ms`에 포함되지 않는다. 요청별 CSV 쓰기와 flush도 측정 구간 밖이지만 실행 부하에는 영향을 준다.
- `lock_wait_ms`: 이동 case의 `clientsMutex` 획득 대기. `locked_ms`: 획득 후 해제 직전까지. `broadcast_ms`: 전체 플레이어 방송 함수 시간. 대기열 방식에서는 enqueue 비용이다. `visibility_ms`: 몬스터·포션·NPC 가시 범위 갱신.
- 프로토콜에 고유 요청 ID가 없어 **RTT p50/p95를 만들지 않았다**. 다른 플레이어의 방송을 응답으로 세지 않는다. 자기 이동 방송 수신량은 자기 object ID로만 세지만 지연 계산이나 요청별 성공 판정에는 쓰지 않는다.
- 서버 처리/s는 측정 구간에 완료된 이동 case 수이고, 거부된 이동도 포함한다. `accepted`를 별도로 남긴다. 송신 수·서버 처리 수·수신 수는 각각 독립된 시간 구간 집계이므로 경계에서 달라질 수 있다. 그 차이를 곧바로 패킷 유실이나 실패 수로 간주하지 않는다.
- 타임아웃은 접속·로그인·송신 drain의 제한 시간 초과다. 이동별 응답 타임아웃은 측정하지 않는다. 측정 종료 시 클라이언트를 닫고 1초 뒤 이 실행이 시작한 서버만 종료한다. 남은 요청의 완주를 보장하는 테스트는 아니다.
- 각 조건 15초 1회 결과이므로 장시간 안정성, 최대 수용 인원, WAN 지연, DB 병목 개선, 전투 성능을 주장하지 않는다. 더 긴 반복 측정 명령은 아래에 제공한다.

## 재현

저장소 루트의 PowerShell에서 실행한다. Visual Studio의 C++ v143 도구와 Windows SDK, Python 3.10 이상이 필요하며 Python 외부 패키지는 필요 없다. Lua 정적 라이브러리는 저장소의 NuGet 패키지를 사용한다.

```powershell
powershell -ExecutionPolicy Bypass -File tools/build_load_test.ps1
python tools/test_protocol.py
python tools/test_protocol.py --sync-send
python tools/run_benchmarks.py --output benchmarks/new-paired --duration 15
python tools/summarize_load_test.py --input benchmarks/new-paired --output docs/new-load-test.md
```

한 시나리오의 접속 수·주기·준비 시간·측정 시간은 다음처럼 바꾼다. 출력 폴더는 새 경로를 지정해야 기존 결과를 덮어쓰지 않는다.

```powershell
python tools/rpg_load_test.py --clients 100 --interval-ms 120 --ramp-ms 20 --warmup 3 --duration 15 --timeout 5 --output benchmarks/custom-queued
python tools/rpg_load_test.py --sync-send --clients 100 --interval-ms 120 --ramp-ms 20 --warmup 3 --duration 15 --timeout 5 --output benchmarks/custom-sync
# 실제 입력률을 맞춘 200명 추가 비교와 문서 생성
python tools/rpg_load_test.py --sync-send --clients 200 --interval-ms 240 --duration 15 --output benchmarks/new-matched/sync-200
python tools/rpg_load_test.py --clients 200 --interval-ms 240 --duration 15 --output benchmarks/new-matched/queued-200
python tools/summarize_load_test.py --input benchmarks/new-paired --matched benchmarks/new-matched --output docs/new-load-test.md
# 더 긴 반복 실행 예시(이번 결과에는 포함하지 않음)
python tools/run_benchmarks.py --clients 100 200 --repeats 3 --duration 60 --output benchmarks/repeated
```

송신 대기열 자체의 회귀 검증은 x64 Native Tools Command Prompt에서 실행한다.

```bat
cl /nologo /std:c++17 /EHsc /O2 /I Server\\Server tools\\test_sender.cpp Server\\Server\\packet_utils.cpp /Fe:.load-test\\test_sender.exe /Fo:.load-test\\ ws2_32.lib
.load-test\\test_sender.exe
```

실제로 Release x64 빌드, 4개 생산자의 패킷 순서·중복·손상 검사(4,000프레임), 대기열 한도 초과, 읽지 않는 수신자에 대한 송신 종료, 분할 로그인, 병합 이동 패킷과 불완전한 꼬리, 로그아웃, 잘못된 길이 거부를 검증했다. 실행 파일은 `.load-test/bin`에, 중간 빌드 파일은 `.load-test/obj`에 생성하여 기존 추적 파일과 분리한다.

## 원본

{links}

[전체 비교 CSV]({relative(source)}/comparison.csv). 최초 탐색 과정의 `benchmarks/baseline-*`, `profile-baseline-*`, `queued-5`, `paired`, `matched`는 별도 예비 측정이며 최종 표에 섞지 않았다.

## 포트폴리오 초안

**조건:** C++ 2D RPG 서버를 Windows 로컬 환경에서 Release x64로 실행하고, 별도 Python 부하 도구로 5/50/100/200개 세션의 로그인과 120ms 주기 이동 요청을 생성했다. 월드에 배치된 몬스터 82,000마리와 동시 접속자 수를 구분하고, DB를 비활성화한 마을 이동 시나리오를 사용했다.

**관찰:** 이동 요청의 서버 내부 구간과 전역 잠금 대기·보유·방송 구간을 나누어 계측했다. 접속자가 늘면서 전역 잠금을 유지한 동기 송신이 다른 요청을 대기시키는 병목을 확인했다. 요청 식별자가 없는 방송 프로토콜의 특성을 고려하여 방송을 RTT 응답으로 집계하지 않았다.

**변경:** 세션별 순서 보장 송신 대기열과 별도 송신 스레드를 적용해 실제 소켓 송신을 게임 로직 잠금 밖으로 옮겼다. 대기열 상한과 느린 연결 종료, 스레드 정리도 구현했다. TCP 분할·병합 수신을 보정하고 길이 검증 및 회귀 테스트를 추가했다.

**결과:** {portfolio_result} 이는 단일 PC의 단회 측정이며 RTT나 최대 동시 수용 인원을 의미하지 않는다.
'''
destination.write_text(document, encoding='utf-8')
manifest = {str(path.relative_to(ROOT)).replace('\\', '/'): hashlib.sha256(path.read_bytes()).hexdigest()
            for pattern in ('Server/Server/*.cpp', 'Server/Server/*.h', 'tools/*.py') for path in ROOT.glob(pattern)}
(source / 'source-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
print(destination)
