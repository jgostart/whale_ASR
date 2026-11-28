<p align="center">
  <img src="docs/whaleasr.png" alt="鯨聽 WhaleASR 形象" width="240" />
</p>

# 鯨聽 WhaleASR

**本地語音轉寫基地 · Local ASR dock for NAS, agents and Dify.**

[中文](README.zh.md) · [粤语](README.yue.md) · [English](README.en.md) · [日本語](README.ja.md) · [한국어](README.ko.md)

WhaleASR 將 FunASR 嘅 SenseVoice / FSMN-VAD 模型放喺
[llama.cpp / GGUF](https://github.com/ggml-org/llama.cpp) 上面行，提供一個完全離線嘅
Web 服務：上傳音頻或者影片，自動轉寫做文字、SRT 字幕同結構化 JSON；長音頻自動
切分；另外有 Agent Skill、Dify（OpenAI 兼容）同容器化部署。

> 非官方項目。核心推理由上游
> [FunASR runtime/llama.cpp](https://github.com/modelscope/FunASR/tree/main/runtime/llama.cpp)
> 提供；模型權重跟 FunASR Model License，請保留模型名稱同來源。

## 支援語言

模型：[SenseVoiceSmall](https://www.modelscope.cn/models/iic/SenseVoiceSmall)，自動識別語種，網頁端唔使手動揀。

| 語言 | 代碼 | 說明 |
| --- | --- | --- |
| 中文 | `zh` | 普通話 |
| 粵語 | `yue` | 粵語 |
| 英文 | `en` | 英文 |
| 日文 | `ja` | 日文 |
| 韓文 | `ko` | 韓文 |

> 官方發佈嘅 SenseVoiceSmall checkpoint 支援上面 5 種語言；論文/宣傳講嘅「50+ 語言」
> 屬於更廣泛嘅研究範圍，唔等同本模型或本項目嘅穩定支援範圍。混合語種、口音、
> 背景音樂同噪音會影響逐段語種判斷同識別準確率。

網頁介面同樣有中文 / 粵語 / 英文 / 日文 / 韓文五種語言：第一次訪問會根據
`navigator.language` 自動揀（`zh-HK` / `zh-MO` 會當係粵語），切換後會存喺本機並同步到伺服器設定。
語言包放喺 `whale_ASR_web/frontend/src/locales/`，按需要動態載入。

## 模型準確度（micro-CER）

micro-CER 係**字符錯誤率**，計法係 `(替換 + 刪除 + 插入) / 參考字符數`。**越低越好**，0% 代表完全正確；唔係越大越好。

184 條中文普通話音頻、`normalize_zh`、CPU 8 线程嘅 micro-CER ↓：

| 模型 | micro-CER ↓ |
| --- | ---: |
| SenseVoiceSmall Q8 + FSMN-VAD（本項目默認） | 8.01% |
| Fun-ASR-Nano Q8 + FSMN-VAD | 8.30% |
| Paraformer Q8 + FSMN-VAD | 9.85% |

同口徑 whisper.cpp 係 22–31%。完整對比、fp32/Q8 差異、測試方法同限制睇 [BENCHMARKS.md](whale_ASR_web/BENCHMARKS.md)。呢個係中文基準，唔代表所有語言同錄音環境。

## 實時與富文本

- **實時轉寫：目前版本唔支援。** 推理以完整音頻檔案或者 VAD / 自動切分後嘅分段為單位，
  上傳後排隊，整段完成先返結果；冇 WebSocket / SSE 流式輸出，唔適合用麥克風邊講邊出字。
  模型本身係非自回歸 CTC、單段推理好快，但本項目條鏈路係離線批處理。上游有
  `streaming-sensevoice` 等偽流式方案（分塊 + 截斷注意力），本項目暫時未集成。
- **富文本情感：支援按任務開啟。** 上傳區可以剔「輸出富文本情感（只限今次任務）」，
  設定頁可以設定係咪預設開啟。開啟後後端會俾推理程序加 `--keep-tags`，
  SenseVoiceSmall 會輸出類似：

  ```text
  <|en|><|HAPPY|><|Speech|><|withitn|>text...
  ```

  WhaleASR 會將標籤解析做結構化欄位：頁面分段同詳情會顯示 `EN · HAPPY · BGM`
  徽章；JSON 同資料庫 `segments` 會保留 `lang / emotion / event / itn / tags`。
  **下載 SRT / TXT 可以揀要唔要富文本**：預設純文字，剔「下載富文本」之後
  每句前面會寫返原始 `<|...|>` 標籤。設定頁嘅「富文本標籤說明」有逐項解釋。

## 功能

- **完全離線**：音頻唔會上雲，CPU 都行得。
- **音頻 + 影片**：wav/mp3/flac 原生支援；m4a/aac/opus 同 mp4/mkv/mov 等需要 ffmpeg。
- **長音頻自動切分**：預設超過 30 分鐘切分，逐段轉寫之後合併時間戳。
- **富文本情感（可選）**：按任務剔或者設定預設開啟，輸出語種 / 情感 / 音頻事件標籤，
  頁面顯示徽章，SRT/TXT 可以揀富文本，JSON 保留結構化標籤。
- **多語言介面**：中文 / 粵語 / 英文 / 日文 / 韓文，按瀏覽器自動揀並持久化。
- **多後端**：CPU 通用版 / CPU AVX2 / Vulkan / CUDA；自動偵測 AVX2 同 GPU，失敗自動退回。
- **內置 SQLite**：帳戶、工作階段、API 令牌、每次轉寫記錄同斷點全部存喺 `whaleasr.db`。
- **預設帳戶密碼**：第一次打開強制設定強密碼並下載憑據 TXT；支援命令行設定/重設密碼。
- **預設全接口鑑權**：除咗登入/首次初始化/健康檢查之外都需要工作階段或者令牌；令牌只用於
  ASR/Skill/Dify 等機器接口，管理類操作只准瀏覽器登入嘅工作階段。
- **令牌管理**：令牌記錄、吊銷、刪除都喺 SQLite；Skill 匯出一定要揀有效令牌。
  令牌只會喺建立時完整顯示一次，而且唔可以執行管理類操作（要瀏覽器登入）。
- **轉寫記錄**：SQLite 持久化每次轉寫，可以播放/拖進度、停止、重試、刪除記錄，睇分段/SRT/純文字。
- **斷點續傳**：服務重啟後自動恢復排隊中/執行中嘅任務，已完成嘅音頻分段會重用。
- **Web UI**：拖拽上傳（支援多檔案自動排隊）、隊列進度、SRT/TXT/JSON 下載、環境檢查、快取管理。
- **Agent Skill**：網頁一鍵產生 `whaleasr-transcribe`，只依賴 Python 標準庫。
- **Dify**：提供 OpenAI 兼容嘅 `/v1/audio/transcriptions`。
- **Docker**：Debian 13，鏡像內置 CPU/AVX2/Vulkan 同 SenseVoice/FSMN-VAD 模型；CUDA 係可選鏡像。
- **NAS 友好**：PUID/PGID、資料/模型分卷、按容量/時長自動清理。

## 目錄結構

```text
whale_ASR/
├── engine/                 # 上游推理二進位檔 + SHA256SUMS
├── funasr-gguf/            # SenseVoice / FSMN-VAD 模型
├── whale_ASR_web/          # Web 服務（FastAPI）
│   ├── frontend/           # 前端源碼（Vite + 原生 ES 模組，Node 24）
│   │   └── src/locales/    # zh / yue / en / ja / ko 語言包
│   ├── static/             # 前端建置產物（已隨倉庫提供）
│   └── build.bat / build.sh
├── integrations/dify/      # Dify 接入說明同 OpenAPI
├── run_dependence/         # 容器內 root 安裝助手（Go，只監聽 127.0.0.1）
├── .env.dev / .env.dev.example  # 本地開發端口等設定（run.bat / npm run dev 讀取）
├── Dockerfile
├── docker/
│   ├── Dockerfile.cuda
│   └── entrypoint.sh
└── docker-compose.yml
```

## 快速開始

### 本機 / Windows

> 普通用戶唔使由源碼建置。可以喺 [GitHub Releases](https://github.com/jgostart/whale_ASR/releases/latest) 睇發佈說明，或者 [直接下載 Windows ZIP](https://github.com/jgostart/whale_ASR/releases/latest/download/WhaleASR-windows-x64-avx2-vulkan.zip)；解壓後行 `WhaleASR.exe`。

```powershell
cd L:\whale_ASR\whale_ASR_web
uv sync
run.bat
# 端口取倉庫根目錄 .env.dev 嘅 PORT（預設 12888）
```

`WHALEASR_HOST` / `PORT`、前端 `WEB_DEV_PORT`、Vite 代理目標 `WHALEASR_BACKEND` 都喺
倉庫根目錄嘅 `.env.dev` 度設定，範本見 `.env.dev.example`。

第一次打開會強制初始化管理員帳戶並設定強密碼，成功後瀏覽器會自動下載憑據 TXT。
帳戶、令牌、介面語言同轉寫記錄會存喺 `whaleasr.db` / `settings.json`。
唔記得密碼可以喺命令行重設：

```powershell
uv run main.py --set-password
uv run main.py --reset-password   # 產生臨時密碼，登入後強制修改
```

前端已經建置好放喺 `whale_ASR_web/static/`，行服務唔需要 Node.js。
改完前端就執行 `whale_ASR_web/build.bat`（Windows）或者 `./build.sh`（Linux/macOS）。

### 引擎同模型

`engine/` 放入上游 FunASR Release 嘅二進位檔：

- Windows：解壓 `funasr-llamacpp-windows-x64-avx2.zip` / `-cpu.zip` / `-vulkan.zip`
  到 `engine/funasr-llamacpp-windows-x64-*`
- Linux：保留 `funasr-llamacpp-linux-x64*.tar.gz`（Docker 建置會優先使用），
  本機行可以解壓到 `engine/funasr-llamacpp-linux-x64*`
- 校驗：`engine/SHA256SUMS` 同上游 Release 嘅 `SHA256SUMS` 一致

下載地址：<https://github.com/modelscope/FunASR/releases>

模型放喺：

```text
L:\whale_ASR\funasr-gguf\sensevoice-small-q8.gguf
L:\whale_ASR\funasr-gguf\fsmn-vad.gguf
```

可以喺 [SenseVoiceSmall-GGUF](https://huggingface.co/FunAudioLLM/SenseVoiceSmall-GGUF)
同 [fsmn-vad-GGUF](https://huggingface.co/FunAudioLLM/fsmn-vad-GGUF) 下載，
國內可以用 ModelScope 鏡像。

二進位檔預設由 `engine/` 自動揀：有 AVX2 用 AVX2，否則用通用 CPU 版；
Vulkan 版存在而且偵測到硬件 GPU 時會優先使用。

### Docker Hub 一鍵運行

公開鏡像 `jgostart/whale_asr` 已經內置 SenseVoiceSmall Q8 同 FSMN-VAD GGUF 模型，唔使下載模型，亦唔使掛載 `/models`。

```bash
docker pull jgostart/whale_asr:avx2
docker run -d --name whaleasr --restart unless-stopped \
  -p 12888:12888 \
  -v "$PWD/data:/data" \
  -e PUID=1000 -e PGID=1000 \
  jgostart/whale_asr:avx2
# 用瀏覽器開 http://NAS-IP:12888
```

標籤：`avx2`（amd64，CPU + AVX2）、`avx2_vulkan`（amd64，CPU + AVX2 + Vulkan）、`arm64`（ARM64）。
Vulkan 版加 `--device /dev/dri:/dev/dri --group-add video --group-add render`。

國內可以用鏡像前綴：

```bash
docker pull docker.1ms.run/jgostart/whale_asr:avx2
docker pull docker.xuanyuan.me/jgostart/whale_asr:avx2
```

如果以上鏡像限流，可以用 `docker.1panel.live/jgostart/whale_asr:avx2`。

飛牛 fnOS：開 Docker → 鏡像倉庫 → 右上角「設定」→「加速源設定」→「新增」，填 `https://docker.1ms.run`（或者 `https://docker.xuanyuan.me`），確定之後拖去列表最頂，撳「儲存並重啟 Docker」。亦可以只喺使用時加鏡像前綴，唔改系統設定。

### Docker（Debian 13）

```bash
cd whale_ASR
# 先喺 Windows 本機交叉編譯 root 安裝助手（鏡像會 COPY 呢個檔案）
run_dependence\build.bat
docker compose up -d --build
# http://NAS-IP:12888
```

網頁「環境檢查 → apt 安裝」會經 Python 後端轉發俾容器內以 root 行嘅
`run_dependence`，執行固定命令 `apt install ffmpeg -y`（安裝前自動
`apt-get update`）。呢個服務只監聽 `127.0.0.1`，詳情睇 `run_dependence/README.md`。

模型經 `./funasr-gguf:/models:ro` 掛載；發佈鏡像已經內置模型，唔需要呢個掛載。建置時優先使用
`engine/funasr-llamacpp-linux-*.tar.gz`，冇就由上游 Release 下載並校驗 SHA256。

Vulkan（Intel/AMD 核顯）喺 compose 放開 `/dev/dri`；CUDA 用：

```bash
docker compose --profile cuda up -d --build
```

## 後端偵測

「環境檢查 → 加速後端」會顯示 AVX2、NVIDIA/CUDA、Vulkan 裝置、四套二進位檔存唔存在，
以及目前實際揀咗邊個後端。選擇順序：

```text
CUDA → Vulkan → AVX2 → CPU
```

AVX2 只會喺 CPU 實測支援而且 AVX2 版二進位檔存在時啟用；否則自動退回通用 CPU 版。
GPU 推理失敗會自動退回，並暫時停用該後端 600 秒，避免每個任務重複崩潰。
CPU 模式會明確提示「可能非常慢」。

## Agent Skill

Web 頁面「Skill 匯出」會產生 `whaleasr-transcribe-skill.zip`，解壓到：

```text
Claude Code : ~/.claude/skills/whaleasr-transcribe/
OpenCode    : ~/.config/opencode/skills/whaleasr-transcribe/
```

匯出時一定要揀一個有效 API 令牌（會寫入 skill 嘅 `config.json`）；伺服器負責切分
長音頻，agent 唔使再切。服務地址按使用場景填：只喺內網用就填內網 IP；
要由公網用就填公網 IP 或者域名，並建議經 HTTPS 反向代理訪問。

## Dify

Dify 用 OpenAI-API-compatible 嘅 Speech-to-Text：

```text
Base URL : http://NAS-IP:12888/v1
Model    : whisper-1
API Key  : 喺「令牌管理」頁建立嘅 API 令牌
```

詳情睇 [`integrations/dify/README.md`](integrations/dify/README.md)。

## HTTP API

| 方法 | 路徑 | 說明 |
| --- | --- | --- |
| POST | `/upload` | 上傳並轉寫 |
| GET | `/task/{id}` | 任務進度 |
| GET | `/api/tasks` | SQLite 轉寫記錄 |
| POST | `/api/tasks/{id}/stop` | 停止任務 |
| POST | `/api/tasks/{id}/retry` | 重試任務 |
| GET | `/api/tasks/{id}/export/{srt,txt}?rich=1` | 匯出純文字或者富文本 SRT/TXT |
| GET | `/download/{date}/{name}` | 下載結果 |
| GET | `/api/env` | 環境 / 後端檢查 |
| GET/PUT | `/api/settings` | 設定（包括 `ui_language`） |
| GET/POST | `/api/tokens` | 令牌列表 / 建立 |
| POST | `/api/tokens/{id}/revoke` | 吊銷令牌 |
| DELETE | `/api/tokens/{id}` | 刪除令牌 |
| GET | `/api/storage` | 快取列表 |
| POST | `/api/storage/cleanup` | 清理快取 |
| GET | `/api/skill.zip` | 下載 Skill |
| POST | `/v1/audio/transcriptions` | OpenAI 兼容轉寫（Dify） |
| GET | `/v1/models` | OpenAI 兼容模型列表（需要令牌） |
| GET | `/health` | 健康檢查（本機回環免鑑權） |

完整說明睇 [`whale_ASR_web/WEBUI.md`](whale_ASR_web/WEBUI.md)。

## 上游與許可

- 推理執行時：[FunASR](https://github.com/modelscope/FunASR)（MIT）·
  [llama.cpp](https://github.com/ggml-org/llama.cpp)（MIT）
- 模型：SenseVoiceSmall / FSMN-VAD，跟 FunASR Model License，要保留模型名稱同來源
- ffmpeg 唔會隨鏡像分發（GPL/LGPL），由使用者自己安裝並自行確認許可合規
- 本項目代碼許可證：[Apache License 2.0](LICENSE)。個人可以自由使用、修改同分發；Apache 2.0 本身都允許商用。商用請先聯絡作者確認商用授權同支援，詳情睇 [COMMERCIAL.md](COMMERCIAL.md)。

## 鳴謝與延伸閱讀

WhaleASR 嘅語音轉寫能力建基於阿里巴巴開源語音項目 [FunASR](https://github.com/modelscope/FunASR)。多謝上游團隊同開源社群，令語音識別可以更方便噉喺個人電腦同 NAS 上運行。

如果你都對大型語言模型有興趣，不妨睇吓 [Qwen3.8-27B](https://www.modelscope.cn/models/Qwen/Qwen3.8-27B)，或者透過[阿里雲千問官網](https://www.aliyun.com/product/qwen)留意 Qwen4 系列同之後嘅發展。轉寫完成後，你亦可以將文字交畀你用開嘅 AI，進一步總結、分析同整理知識。
