# 2D 멀티플레이 RPG

Windows C++ 서버와 클라이언트로 구성된 프로젝트입니다.

[부하 테스트 결과와 포트폴리오 초안](docs/rpg-load-test.md)에 테스트 조건, 병목 근거, 송신 개선, 실제 측정값, 원본 CSV와 재현 명령을 정리했습니다. 월드의 몬스터 배치 수와 동시 접속 수를 구분하고, 서버 내부 처리 시간과 RTT를 구분합니다.

저장소 루트의 PowerShell에서 로컬 테스트용 Release x64 서버를 빌드합니다. Visual Studio의 C++ v143 도구 및 Windows SDK와 Python 3.10 이상이 필요합니다.

```powershell
powershell -ExecutionPolicy Bypass -File tools/build_load_test.ps1
python tools/test_protocol.py
python tools/rpg_load_test.py --clients 5 --warmup 3 --duration 15 --output benchmarks/my-smoke-test
```

부하 도구는 자신이 시작한 서버만 종료하며, 서버의 `--load-test` 모드는 루프백 접속만 받고 DB 연결을 생략합니다. 일반 게임 서버는 기존 Visual Studio 솔루션 `Server/Server.sln`으로 빌드할 수 있습니다.

일반 게임 서버와 부하 테스트 모두 세션별 송신 대기열을 기본으로 사용합니다. 기존 동기 송신은 `--load-test metrics.csv --sync-send` 비교 실행에서만 사용합니다. 일반 모드의 게임 처리와 저장 상태 복원 검증은 [적용 후 검증 기록](docs/production-validation.md)에 정리했습니다.
