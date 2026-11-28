<p align="center">
  <img src="docs/whaleasr.png" alt="WhaleASR 캐릭터" width="240" />
</p>

# WhaleASR

**NAS, 에이전트, Dify를 위한 로컬 ASR 도크.**

[中文](README.zh.md) · [粤语](README.yue.md) · [English](README.en.md) · [日本語](README.ja.md) · [한국어](README.ko.md)

WhaleASR은 FunASR의 SenseVoice / FSMN-VAD 모델을
[llama.cpp / GGUF](https://github.com/ggml-org/llama.cpp) 위에서 실행하여 완전 오프라인
웹 서비스를 제공합니다. 오디오나 비디오를 업로드하면 텍스트, SRT 자막, 구조화 JSON으로
자동 전사하고 긴 오디오는 자동으로 분할합니다. Agent Skill, Dify(OpenAI 호환),
컨테이너 배포도 지원합니다.

> 비공식 프로젝트입니다. 핵심 추론은 업스트림
> [FunASR runtime/llama.cpp](https://github.com/modelscope/FunASR/tree/main/runtime/llama.cpp)가
> 제공합니다. 모델 가중치는 FunASR Model License를 따르며 모델 이름과 출처를 유지해야 합니다.

## 지원 언어

모델: [SenseVoiceSmall](https://www.modelscope.cn/models/iic/SenseVoiceSmall). 언어를 자동 인식하므로 웹 UI에서 직접 선택할 필요가 없습니다.

| 언어 | 코드 | 설명 |
| --- | --- | --- |
| 중국어 | `zh` | 표준 중국어(보통화) |
| 광둥어 | `yue` | 광둥어 |
| 영어 | `en` | 영어 |
| 일본어 | `ja` | 일본어 |
| 한국어 | `ko` | 한국어 |

> 공식 SenseVoiceSmall checkpoint가 지원하는 언어는 위 5개입니다. 논문/홍보의
> “50+ 언어”는 더 넓은 연구 범위이며, 이 모델이나 프로젝트의 안정 지원 범위가 아닙니다.
> 혼합 언어, 억양, 배경 음악, 노이즈는 구간별 언어 판단과 정확도에 영향을 줍니다.

웹 UI도 중국어 / 광둥어 / 영어 / 일본어 / 한국어를 지원합니다. 첫 방문 시
`navigator.language`로 자동 선택하며(`zh-HK` / `zh-MO`는 광둥어), 선택한 언어는 기기와
서버 설정에 저장됩니다. 언어 팩은 `whale_ASR_web/frontend/src/locales/`에 있으며 필요할 때
동적으로 로드됩니다.

## 모델 정확도(micro-CER)

micro-CER은 **문자 오류율**이며 `(치환 + 삭제 + 삽입) / 참조 문자 수`로 계산합니다. **낮을수록 좋고**, 0%는 완전히 정확한 전사입니다. 높을수록 좋은 지표가 아닙니다.

184개의 중국어 보통화 오디오, `normalize_zh`, CPU 8스레드 기준 micro-CER ↓:

| 모델 | micro-CER ↓ |
| --- | ---: |
| SenseVoiceSmall Q8 + FSMN-VAD(이 프로젝트 기본값) | 8.01% |
| Fun-ASR-Nano Q8 + FSMN-VAD | 8.30% |
| Paraformer Q8 + FSMN-VAD | 9.85% |

같은 기준에서 whisper.cpp는 22–31%입니다. 전체 비교, fp32/Q8 차이, 평가 방법과 주의사항은 [BENCHMARKS.md](whale_ASR_web/BENCHMARKS.md)를 참고하세요. 중국어 기준이므로 모든 언어와 녹음 환경을 대표하지 않습니다.

## 실시간 및 리치 텍스트

- **실시간 전사: 현재 버전에서는 지원하지 않습니다.** 추론은 전체 오디오 파일 또는
  VAD / 자동 분할 구간 단위로 이루어집니다. 업로드 후 대기열에 들어가고 구간이 끝나면
  결과를 반환합니다. WebSocket / SSE 스트리밍 출력이 없어 마이크로 말하면서 실시간으로
  글자를 받는 용도에는 적합하지 않습니다. 모델 자체는 비자기회귀 CTC이고 단일 구간 추론은
  빠르지만, 이 프로젝트의 경로는 오프라인 배치 처리입니다. 업스트림에는
  `streaming-sensevoice` 같은 의사 스트리밍(청크 + 절단 어텐션)이 있지만 아직 통합하지
  않았습니다.
- **리치 텍스트 메타데이터: 작업 단위로 켤 수 있습니다.** 업로드 영역의
  “리치 텍스트 메타데이터 출력(이번 작업만)”을 체크하거나 설정에서 기본값을 켤 수
  있습니다. 켜면 백엔드가 추론 프로세스에 `--keep-tags`를 추가하고 SenseVoiceSmall은
  다음과 같이 출력합니다:

  ```text
  <|en|><|HAPPY|><|Speech|><|withitn|>text...
  ```

  WhaleASR은 태그를 구조화 필드로 파싱합니다. 화면의 구간과 상세 보기에는
  `EN · HAPPY · BGM` 배지가 표시되고, JSON과 데이터베이스 `segments`에는
  `lang / emotion / event / itn / tags`가 유지됩니다. **SRT / TXT 다운로드 시 리치
  텍스트 포함 여부를 선택할 수 있습니다**: 기본은 일반 텍스트이며 “리치 텍스트 다운로드”를
  켜면 각 줄 앞에 원본 `<|...|>` 태그가 기록됩니다. 설정 화면의 “리치 텍스트 태그 안내”에
  항목별 설명이 있습니다.

## 기능

- **완전 오프라인**: 오디오가 클라우드로 전송되지 않으며 CPU로도 실행됩니다.
- **오디오 + 비디오**: wav/mp3/flac은 기본 지원. m4a/aac/opus와 mp4/mkv/mov는 ffmpeg 필요.
- **긴 오디오 자동 분할**: 기본 30분 초과 시 분할하고 구간별로 전사한 뒤 타임스탬프를 병합.
- **리치 텍스트 메타데이터(선택)**: 작업 단위로 언어 / 감정 / 오디오 이벤트 태그 출력.
  화면 배지, SRT/TXT 리치 다운로드 선택, JSON 구조화 태그 유지.
- **다국어 UI**: 중국어 / 광둥어 / 영어 / 일본어 / 한국어. 브라우저에서 자동 선택 후 영구 저장.
- **다중 백엔드**: CPU 일반 / CPU AVX2 / Vulkan / CUDA. AVX2와 GPU를 자동 감지하고 실패 시 자동 대체.
- **SQLite 내장**: 계정, 세션, API 토큰, 모든 전사 기록, 재개 체크포인트를 `whaleasr.db`에 저장.
- **기본 계정 비밀번호**: 첫 실행 시 강력한 비밀번호 설정을 강제하고 자격 증명 TXT를 다운로드. CLI 설정/재설정 지원.
- **기본 전체 API 인증**: 로그인/초기 설정/헬스 체크 외에는 세션 또는 토큰이 필요. 토큰은 ASR/Skill/Dify 같은 기계용 API에 사용하고 관리 작업은 브라우저 세션만 허용.
- **토큰 관리**: 토큰 기록, 폐기, 삭제 모두 SQLite. Skill 내보내기에는 유효한 토큰이 필수. 토큰 전체 값은 생성 시 한 번만 표시되며 관리 작업은 불가.
- **전사 기록**: SQLite에 영구 저장. 재생/탐색, 중지, 재시도, 삭제, 구간/SRT/일반 텍스트 보기 지원.
- **재시작 후 재개**: 서버 재시작 후 대기/실행 중 작업을 자동 재개하고 완료된 오디오 구간을 재사용.
- **Web UI**: 드래그 앤 드롭(여러 파일 자동 대기열), 대기열 진행률, SRT/TXT/JSON 다운로드, 환경 점검, 캐시 관리.
- **Agent Skill**: 웹에서 `whaleasr-transcribe`를 원클릭 생성. Python 표준 라이브러리만 사용.
- **Dify**: OpenAI 호환 `/v1/audio/transcriptions` 제공.
- **Docker**: Debian 13, CPU/AVX2/Vulkan 및 SenseVoice/FSMN-VAD 모델 내장. CUDA는 선택 이미지.
- **NAS 친화적**: PUID/PGID, 데이터/모델 분리 볼륨, 용량/기간 기준 자동 정리.

## 디렉터리 구조

```text
whale_ASR/
├── engine/                 # 업스트림 추론 바이너리 + SHA256SUMS
├── funasr-gguf/            # SenseVoice / FSMN-VAD 모델
├── whale_ASR_web/          # 웹 서비스 (FastAPI)
│   ├── frontend/           # 프런트엔드 소스 (Vite + 네이티브 ES 모듈, Node 24)
│   │   └── src/locales/    # zh / yue / en / ja / ko 언어 팩
│   ├── static/             # 빌드된 프런트엔드 (저장소에 포함)
│   └── build.bat / build.sh
├── integrations/dify/      # Dify 연동 문서 및 OpenAPI
├── run_dependence/         # 컨테이너 내 root 설치 도우미 (Go, 127.0.0.1 전용)
├── .env.dev / .env.dev.example  # 로컬 개발 포트 설정 (run.bat / npm run dev에서 읽음)
├── Dockerfile
├── docker/
│   ├── Dockerfile.cuda
│   └── entrypoint.sh
└── docker-compose.yml
```

## 빠른 시작

### 로컬 / Windows

> 일반 사용자는 소스에서 빌드할 필요가 없습니다. [GitHub Releases](https://github.com/jgostart/whale_ASR/releases/latest)를 확인하거나 [Windows ZIP을 직접 다운로드](https://github.com/jgostart/whale_ASR/releases/latest/download/WhaleASR-windows-x64-avx2-vulkan.zip)한 뒤 압축을 풀고 `WhaleASR.exe`를 실행하세요.

```powershell
cd L:\whale_ASR\whale_ASR_web
uv sync
run.bat
# 포트는 저장소 루트 .env.dev의 PORT (기본 12888)
```

`WHALEASR_HOST` / `PORT`, 프런트엔드 `WEB_DEV_PORT`, Vite 프록시 대상 `WHALEASR_BACKEND`는
저장소 루트의 `.env.dev`에서 설정합니다. 템플릿은 `.env.dev.example`을 참고하세요.

첫 실행 시 관리자 계정 초기화와 강력한 비밀번호 설정이 강제되며, 성공하면 자격 증명 TXT가
자동 다운로드됩니다. 계정, 토큰, UI 언어, 전사 기록은 `whaleasr.db` / `settings.json`에
저장됩니다. 비밀번호를 잊었다면 CLI에서 재설정하세요:

```powershell
uv run main.py --set-password
uv run main.py --reset-password   # 임시 비밀번호 발급, 로그인 후 변경 필수
```

프런트엔드는 `whale_ASR_web/static/`에 빌드되어 있어 서비스 실행에 Node.js가 필요하지
않습니다. 프런트엔드를 수정한 뒤 `whale_ASR_web/build.bat`(Windows) 또는
`./build.sh`(Linux/macOS)를 실행하세요.

### 엔진과 모델

`engine/`에 업스트림 FunASR Release 바이너리를 둡니다:

- Windows: `funasr-llamacpp-windows-x64-avx2.zip` / `-cpu.zip` / `-vulkan.zip`을
  `engine/funasr-llamacpp-windows-x64-*`에 압축 해제
- Linux: `funasr-llamacpp-linux-x64*.tar.gz` 유지(Docker 빌드가 우선 사용). 로컬 실행은
  `engine/funasr-llamacpp-linux-x64*`에 압축 해제
- 검증: `engine/SHA256SUMS`가 업스트림 Release의 `SHA256SUMS`와 일치

다운로드: <https://github.com/modelscope/FunASR/releases>

모델:

```text
L:\whale_ASR\funasr-gguf\sensevoice-small-q8.gguf
L:\whale_ASR\funasr-gguf\fsmn-vad.gguf
```

[SenseVoiceSmall-GGUF](https://huggingface.co/FunAudioLLM/SenseVoiceSmall-GGUF)와
[fsmn-vad-GGUF](https://huggingface.co/FunAudioLLM/fsmn-vad-GGUF)에서 다운로드할 수 있으며,
중국에서는 ModelScope 미러를 사용할 수 있습니다.

바이너리는 `engine/`에서 자동 선택됩니다: AVX2가 있으면 AVX2, 없으면 일반 CPU.
Vulkan 빌드가 있고 하드웨어 GPU가 감지되면 우선 사용합니다.

### Docker Hub 빠른 실행

공개 이미지 `jgostart/whale_asr`에는 SenseVoiceSmall Q8 및 FSMN-VAD GGUF 모델이 포함되어 있어 모델을 따로 다운로드하거나 `/models`를 마운트할 필요가 없습니다.

```bash
docker pull jgostart/whale_asr:avx2
docker run -d --name whaleasr --restart unless-stopped \
  -p 12888:12888 \
  -v "$PWD/data:/data" \
  -e PUID=1000 -e PGID=1000 \
  jgostart/whale_asr:avx2
# 브라우저에서 http://NAS-IP:12888 열기
```

태그: `avx2`(amd64, CPU + AVX2), `avx2_vulkan`(amd64, CPU + AVX2 + Vulkan), `arm64`(ARM64).
Vulkan 버전은 `--device /dev/dri:/dev/dri --group-add video --group-add render`를 추가합니다.

중국 본토에서는 미러 접두사를 사용할 수 있습니다:

```bash
docker pull docker.1ms.run/jgostart/whale_asr:avx2
docker pull docker.xuanyuan.me/jgostart/whale_asr:avx2
```

위 미러가 제한되면 `docker.1panel.live/jgostart/whale_asr:avx2`를 사용하세요.

fnOS: Docker → 이미지 저장소 → 오른쪽 위 설정 → 가속 소스 설정 → 추가에서 `https://docker.1ms.run`(또는 `https://docker.xuanyuan.me`)을 입력하고 목록 맨 위로 드래그한 뒤 Docker 저장 및 재시작을 누릅니다. 시스템 설정을 바꾸지 않고 미러 접두사만 사용할 수도 있습니다.

### Docker (Debian 13)

```bash
cd whale_ASR
# 먼저 Windows에서 root 설치 도우미를 크로스 컴파일 (이미지가 COPY함)
run_dependence\build.bat
docker compose up -d --build
# http://NAS-IP:12888
```

웹 UI의 “환경 점검 → apt 설치”는 Python 백엔드를 거쳐 컨테이너 내부에서 root로 실행되는
`run_dependence`로 전달되며, 고정 명령 `apt install ffmpeg -y`를 실행합니다
(실행 전 `apt-get update`). 이 서비스는 `127.0.0.1`만 수신합니다. 자세한 내용은
`run_dependence/README.md`를 참고하세요.

모델은 `./funasr-gguf:/models:ro`로 마운트합니다. 릴리스 이미지에는 모델이 포함되어 있어 이 마운트가 필요하지 않습니다. 빌드 시
`engine/funasr-llamacpp-linux-*.tar.gz`를 우선 사용하고, 없으면 업스트림 Release에서
다운로드하여 SHA256을 검증합니다.

Vulkan(Intel/AMD 내장 GPU)은 compose에서 `/dev/dri`를 개방합니다. CUDA는:

```bash
docker compose --profile cuda up -d --build
```

## 백엔드 감지

“환경 점검 → 가속 백엔드”는 AVX2, NVIDIA/CUDA, Vulkan 장치, 네 가지 바이너리의 존재 여부와
실제 선택된 백엔드를 표시합니다. 우선순위:

```text
CUDA → Vulkan → AVX2 → CPU
```

AVX2는 CPU가 실제로 지원하고 AVX2 바이너리가 있을 때만 활성화되며, 아니면 일반 CPU로
자동 대체됩니다. GPU 추론이 실패하면 자동으로 대체되고 해당 백엔드를 600초 동안 비활성화하여
작업마다 반복 충돌하는 것을 방지합니다. CPU 모드에서는 “매우 느릴 수 있음”을 명확히
경고합니다.

## Agent Skill

웹의 “Skill 내보내기”에서 `whaleasr-transcribe-skill.zip`을 생성하고 다음 위치에 압축을
풉니다:

```text
Claude Code : ~/.claude/skills/whaleasr-transcribe/
OpenCode    : ~/.config/opencode/skills/whaleasr-transcribe/
```

내보내기에는 유효한 API 토큰이 필요하며 skill의 `config.json`에 기록됩니다. 긴 오디오
분할은 서버가 담당하므로 agent에서 다시 분할할 필요가 없습니다. 서비스 주소는 사용 환경에
맞게 입력하세요: LAN 내부용이면 LAN IP, 인터넷에서 사용하려면 공인 IP 또는 도메인을
입력하고 HTTPS 리버스 프록시를 통한 접근을 권장합니다.

## Dify

Dify는 OpenAI-API-compatible Speech-to-Text를 사용합니다:

```text
Base URL : http://NAS-IP:12888/v1
Model    : whisper-1
API Key  : “토큰 관리”에서 만든 API 토큰
```

자세한 내용: [`integrations/dify/README.md`](integrations/dify/README.md).

## HTTP API

| 메서드 | 경로 | 설명 |
| --- | --- | --- |
| POST | `/upload` | 업로드 및 전사 |
| GET | `/task/{id}` | 작업 진행률 |
| GET | `/api/tasks` | SQLite 전사 기록 |
| POST | `/api/tasks/{id}/stop` | 작업 중지 |
| POST | `/api/tasks/{id}/retry` | 작업 재시도 |
| GET | `/api/tasks/{id}/export/{srt,txt}?rich=1` | 일반 또는 리치 SRT/TXT 내보내기 |
| GET | `/download/{date}/{name}` | 결과 다운로드 |
| GET | `/api/env` | 환경 / 백엔드 감지 |
| GET/PUT | `/api/settings` | 설정 (`ui_language` 포함) |
| GET/POST | `/api/tokens` | 토큰 목록 / 생성 |
| POST | `/api/tokens/{id}/revoke` | 토큰 폐기 |
| DELETE | `/api/tokens/{id}` | 토큰 삭제 |
| GET | `/api/storage` | 캐시 목록 |
| POST | `/api/storage/cleanup` | 캐시 정리 |
| GET | `/api/skill.zip` | Skill 다운로드 |
| POST | `/v1/audio/transcriptions` | OpenAI 호환 전사 (Dify) |
| GET | `/v1/models` | OpenAI 호환 모델 목록 (토큰 필요) |
| GET | `/health` | 헬스 체크 (루프백은 인증 불필요) |

자세한 내용: [`whale_ASR_web/WEBUI.md`](whale_ASR_web/WEBUI.md).

## 업스트림 및 라이선스

- 추론 런타임: [FunASR](https://github.com/modelscope/FunASR) (MIT) ·
  [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT)
- 모델: SenseVoiceSmall / FSMN-VAD, FunASR Model License를 따르며 모델 이름과 출처 유지 필요
- ffmpeg는 이미지에 포함되지 않습니다(GPL/LGPL). 사용자가 직접 설치하고 라이선스 준수를 확인해야 합니다
- 프로젝트 코드 라이선스: [Apache License 2.0](LICENSE). 개인 사용, 수정, 배포는 자유입니다. Apache 2.0 자체는 상업적 사용도 허용하지만, 상업적 사용 전에 작성자에게 연락해 상업적 승인과 지원을 확인해 주세요. 자세한 내용은 [COMMERCIAL.md](COMMERCIAL.md).

## 감사의 말 및 관련 정보

WhaleASR의 음성 전사 기능은 Alibaba의 오픈소스 음성 프로젝트인 [FunASR](https://github.com/modelscope/FunASR)를 기반으로 합니다. 개인용 컴퓨터와 NAS에서 음성 인식을 더 편리하게 사용할 수 있도록 기여한 개발팀과 오픈소스 커뮤니티에 감사드립니다.

대규모 언어 모델에도 관심이 있다면 [Qwen3.8-27B](https://www.modelscope.cn/models/Qwen/Qwen3.8-27B)를 살펴보거나, [Alibaba Cloud Qwen 공식 사이트](https://www.aliyun.com/product/qwen)에서 Qwen4 시리즈와 향후 소식을 확인해 보세요. 전사가 끝난 텍스트를 사용 중인 AI에 전달해 요약, 분석, 지식 정리에 활용할 수도 있습니다.
