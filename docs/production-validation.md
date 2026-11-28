# 일반 서버 적용 후 검증

2026-11-28 기준으로 일반 실행에도 세션별 송신 대기열을 기본 적용했다. 클라이언트의 숫자키·공격 키 입력 복구 처리를 유지했고, 서버와 클라이언트의 x64 Debug/Release 실행 파일을 모두 최신 소스로 빌드했다.

## 적용 내용

- 일반 `Server.exe`: 세션별 순서 보장 송신 대기열 사용. 네트워크 송신은 게임 로직의 전체 클라이언트 잠금 밖에서 실행한다.
- `Server.exe --load-test metrics.csv`: 같은 송신 대기열을 사용하고 루프백·DB 비활성·계측 설정을 적용한다.
- `Server.exe --load-test metrics.csv --sync-send`: 비교 측정을 위한 기존 동기 송신만 선택한다.
- TCP 분할 패킷의 나머지를 보존하고, 일반 모드에서도 패킷 종류별 길이를 확인한다.
- 시작 로그의 `sender=queued`, `database=connected/unavailable/disabled_for_load_test`로 송신 방식과 DB 상태를 구분한다. TCP 연결 자체를 DB 데이터 로드 성공으로 간주하지 않는다.
- 기존 `database.cpp`, `database.h`, DB 연결 설정·쿼리·저장 형식은 변경하지 않았다.

## 검증 결과

| 검증 | 결과 | 범위 |
|---|---|---|
| 서버·클라이언트 Debug/Release x64 빌드 | 통과 | 일반 실행 경로의 네 실행 파일 |
| 기본 일반 모드의 송신 순서 | 통과 | 4개 생산자, 4,000프레임의 손상·중복·순서 검사 |
| 대기열 상한 및 멈춘 송신 종료 | 통과 | 1MiB 상한, 종료 시 블로킹 송신 해제 및 join |
| 키 이벤트 누락·지연·중복·포커스 | 통과 | `test_key_press_edges.cpp` |
| TCP 분할·병합·잘못된 길이 | 통과 | 최신 실행 파일의 대기열·동기 비교 경로 |
| 일반 모드 로그인 및 재접속 | 통과 | 메모리 저장소의 레벨 17 테스트 캐릭터 |
| 일반 모드 이동 및 원거리 맵 이동 | 통과 | 이동 순서와 자기 좌표 응답 확인 |
| 공격 패킷과 스킬 방송 | 통과 | 공격 뒤 채팅 처리, 해금된 스킬의 효과 패킷 수신 |
| 실제 Debug 클라이언트의 숫자키·A키 | 통과 | 일반 모드·대기열 송신에 연결한 상태의 명령 로그 |
| 새 Release 실행 파일의 저부하 실행 | 통과 | 5세션 유지, 실패·타임아웃 0 |

일반 모드 통합 테스트는 **SQL 대신 메모리 저장소를 링크한 별도 테스트 실행 파일**로 수행했다. 게임·네트워크·AI는 일반 서버의 소스를 사용하고 `LoadTestMode=false`로 실행했다. 저장소의 레벨 17, HP·경험치·스킬 상태 로드와 이동 후 로그아웃·재접속 복원을 확인했다. 이 결과를 실제 SQL 드라이버·DSN·사용자 계정의 검증 결과로 주장하지 않는다. 사용자 계정 데이터에는 테스트 값을 쓰지 않았다.

`test_database_fixture.cpp`는 일반 Visual Studio 프로젝트에 포함하지 않는다. 전용 빌드 스크립트에서만 `database.cpp`를 제외하고 링크하며, 테스트 매크로가 없으면 컴파일되지 않는다. 출력 경로도 `.load-test/integration`으로 분리했다.

공격 입력 검증은 클라이언트 명령 실행과 서버의 패킷 처리 흐름에 해당한다. 전투 피해량·퀘스트 전체·장시간 안정성이나 SQL 성능을 측정한 테스트는 아니다. 기존 부하 측정의 CPU 증가와 단일 PC·DB 비활성 조건은 [부하 테스트 보고서](rpg-load-test.md)에 유지했다.

## 원본 기록

- [일반 모드 통합 결과](../benchmarks/production-queued-integration/result.json), [서버 로그](../benchmarks/production-queued-integration/server.log)
- [Debug 클라이언트 입력 결과](../benchmarks/production-input-validation/result.json), [입력 로그](../benchmarks/production-input-validation/game-input.log), [일반 모드 테스트 서버 로그](../benchmarks/production-input-validation/server.log)
- [최신 Release 저부하 측정](../benchmarks/production-default-smoke/summary.json), [요청별 CSV](../benchmarks/production-default-smoke/server.csv), [실행 조건](../benchmarks/production-default-smoke/metadata.json)

검증용 서버·클라이언트는 종료했다. 일반 게임은 기존처럼 Visual Studio에서 서버와 클라이언트를 실행하면 된다.

## 재현 명령

저장소 루트의 PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File tools/build_gameplay_test.ps1
python tools/test_gameplay.py --output benchmarks/new-production-integration
powershell -ExecutionPolicy Bypass -File tools/build_load_test.ps1
python tools/test_protocol.py
python tools/test_protocol.py --sync-send
```

x64 Native Tools Command Prompt:

```bat
cl /nologo /std:c++17 /EHsc /O2 /I Server\Server tools\test_sender.cpp Server\Server\packet_utils.cpp /Fe:.load-test\test_sender.exe /Fo:.load-test\ ws2_32.lib
.load-test\test_sender.exe
cl /nologo /EHsc /O2 /I Client\Client tools\test_key_press_edges.cpp /Fe:.load-test\test_key_press_edges.exe /Fo:.load-test\test_key_press_edges.obj
.load-test\test_key_press_edges.exe
```

입력 문제를 다시 추적할 때는 클라이언트 실행 폴더의 `game-input.log`에서 `key_event`, `recovered_key`, `action=map`, `action=attack`을 구분한다. 이 로그는 로컬 진단용이며 외부로 전송하지 않는다.
