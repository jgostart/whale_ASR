<p align="center">
  <img src="docs/whaleasr.png" alt="WhaleASR のキャラクター" width="240" />
</p>

# WhaleASR

**NAS・エージェント・Dify のためのローカル ASR ドック。**

[中文](README.zh.md) · [粤语](README.yue.md) · [English](README.en.md) · [日本語](README.ja.md) · [한국어](README.ko.md)

WhaleASR は FunASR の SenseVoice / FSMN-VAD モデルを
[llama.cpp / GGUF](https://github.com/ggml-org/llama.cpp) 上で動かし、完全オフラインの
Web サービスを提供します。音声や動画をアップロードすると、テキスト・SRT 字幕・
構造化 JSON に自動変換し、長い音声は自動分割します。Agent Skill、Dify
（OpenAI 互換）、コンテナデプロイにも対応しています。

> 非公式プロジェクトです。コア推論は上流の
> [FunASR runtime/llama.cpp](https://github.com/modelscope/FunASR/tree/main/runtime/llama.cpp)
> が提供します。モデル重みは FunASR Model License に従い、モデル名と出典を保持してください。

## 対応言語

モデル：[SenseVoiceSmall](https://www.modelscope.cn/models/iic/SenseVoiceSmall)。言語は自動判定されるため、Web UI で手動選択する必要はありません。

| 言語 | コード | 説明 |
| --- | --- | --- |
| 中国語 | `zh` | 標準中国語（普通話） |
| 広東語 | `yue` | 広東語 |
| 英語 | `en` | 英語 |
| 日本語 | `ja` | 日本語 |
| 韓国語 | `ko` | 韓国語 |

> 公式の SenseVoiceSmall checkpoint が対応するのは上記 5 言語です。論文や宣伝にある
> 「50+ 言語」はより広い研究範囲であり、本モデル／本プロジェクトの安定サポート範囲
> ではありません。混合言語、訛り、BGM、ノイズは区間ごとの言語判定と精度に影響します。

Web UI も中国語 / 広東語 / 英語 / 日本語 / 韓国語に対応しています。初回アクセス時は
`navigator.language` から自動選択し（`zh-HK` / `zh-MO` は広東語）、選択内容は端末と
サーバー設定の両方に保存されます。言語パックは
`whale_ASR_web/frontend/src/locales/` にあり、必要に応じて動的読み込みされます。

## モデル精度（micro-CER）

micro-CER は**文字誤り率**で、`(置換 + 削除 + 挿入) / 参照文字数` で計算します。**小さいほど良い**指標で、0% が完全一致です。「大きいほど良い」ではありません。

184 本の中国語普通話音声、`normalize_zh`、CPU 8 スレッドでの micro-CER ↓：

| モデル | micro-CER ↓ |
| --- | ---: |
| SenseVoiceSmall Q8 + FSMN-VAD（本プロジェクトの既定） | 8.01% |
| Fun-ASR-Nano Q8 + FSMN-VAD | 8.30% |
| Paraformer Q8 + FSMN-VAD | 9.85% |

同じ基準で whisper.cpp は 22–31% です。詳細な比較、fp32/Q8 の差、評価方法と注意点は [BENCHMARKS.md](whale_ASR_web/BENCHMARKS.md) を参照してください。これは中国語の基準であり、すべての言語や録音条件を表すものではありません。

## リアルタイムとリッチテキスト

- **リアルタイム文字起こし：現行版では非対応です。** 推論は完全な音声ファイル、または
  VAD / 自動分割後の区間単位で行われます。アップロード後はキューに並び、区間が完了すると
  結果を返します。WebSocket / SSE のストリーミング出力はなく、マイクに向かって話しながら
  リアルタイムに文字を出す用途には向きません。モデル自体は非自己回帰 CTC で単区間推論は
  高速ですが、本プロジェクトの経路はオフラインバッチ処理です。上流には
  `streaming-sensevoice` などの疑似ストリーミング（分割 + 打ち切り注意）がありますが、
  本プロジェクトには未統合です。
- **リッチテキスト情報：タスク単位で有効化できます。** アップロード欄の
  「リッチテキスト情報を出力（今回のタスクのみ）」をチェックするか、設定で既定オンに
  できます。オンの場合、バックエンドは推論プロセスに `--keep-tags` を付け、
  SenseVoiceSmall は次のように出力します：

  ```text
  <|en|><|HAPPY|><|Speech|><|withitn|>text...
  ```

  WhaleASR はタグを構造化フィールドに解析します。画面の区間表示と詳細では
  `EN · HAPPY · BGM` バッジを表示し、JSON とデータベースの `segments` には
  `lang / emotion / event / itn / tags` を保持します。**SRT / TXT のダウンロードでは
  リッチテキストを含めるか選べます**：既定はプレーンテキストで、
  「リッチテキストをダウンロード」をオンにすると各行の先頭に元の `<|...|>` タグが
  書き込まれます。設定画面には「リッチテキストタグの説明」があります。

## 機能

- **完全オフライン**：音声はクラウドに送信されず、CPU でも動作します。
- **音声 + 動画**：wav/mp3/flac はネイティブ対応。m4a/aac/opus や mp4/mkv/mov は ffmpeg が必要。
- **長い音声の自動分割**：既定で 30 分を超えると分割し、区間ごとに文字起こししてタイムスタンプを統合。
- **リッチテキスト情報（任意）**：言語 / 感情 / 音声イベントのタグをタスク単位で出力。
  画面にバッジ表示、SRT/TXT はリッチ出力を選択可能、JSON は構造化タグを保持。
- **多言語 UI**：中国語 / 広東語 / 英語 / 日本語 / 韓国語。ブラウザから自動選択し永続化。
- **複数バックエンド**：CPU 汎用 / CPU AVX2 / Vulkan / CUDA。AVX2 と GPU を自動検出し、失敗時は自動フォールバック。
- **SQLite 内蔵**：アカウント、セッション、API トークン、各文字起こし記録、再開チェックポイントを `whaleasr.db` に保存。
- **既定でアカウントパスワード**：初回起動時に強力なパスワード設定を強制し、認証情報 TXT をダウンロード。CLI での設定／リセットにも対応。
- **既定で全 API を認証**：ログイン／初回初期化／ヘルスチェック以外はセッションまたはトークンが必要。トークンは ASR/Skill/Dify などの機械向け API 用で、管理操作はブラウザセッションのみ。
- **トークン管理**：トークン記録・無効化・削除は SQLite。Skill 書き出しには有効なトークンが必須。完全な値は作成時に一度だけ表示され、管理操作は実行できません。
- **文字起こし履歴**：SQLite に永続化。再生／シーク、停止、再実行、削除、区間／SRT／プレーンテキスト表示に対応。
- **再開機能**：サーバー再起動後、待機中／実行中のタスクを自動再開し、完了済みの音声区間を再利用。
- **Web UI**：ドラッグ＆ドロップ（複数ファイル自動キュー）、キュー進捗、SRT/TXT/JSON ダウンロード、環境チェック、キャッシュ管理。
- **Agent Skill**：Web から `whaleasr-transcribe` をワンクリック生成。Python 標準ライブラリのみに依存。
- **Dify**：OpenAI 互換の `/v1/audio/transcriptions` を提供。
- **Docker**：Debian 13。CPU/AVX2/Vulkan と SenseVoice/FSMN-VAD モデルを内蔵し、CUDA は任意イメージ。
- **NAS 向け**：PUID/PGID、データ／モデルの分離ボリューム、容量／期間による自動クリーンアップ。

## ディレクトリ構成

```text
whale_ASR/
├── engine/                 # 上流推論バイナリ + SHA256SUMS
├── funasr-gguf/            # SenseVoice / FSMN-VAD モデル
├── whale_ASR_web/          # Web サービス（FastAPI）
│   ├── frontend/           # フロントエンド（Vite + ネイティブ ES モジュール、Node 24）
│   │   └── src/locales/    # zh / yue / en / ja / ko 言語パック
│   ├── static/             # ビルド済みフロントエンド（リポジトリに同梱）
│   └── build.bat / build.sh
├── integrations/dify/      # Dify 連携ドキュメントと OpenAPI
├── run_dependence/         # コンテナ内 root インストール補助（Go、127.0.0.1 のみ）
├── .env.dev / .env.dev.example  # ローカル開発用ポート設定（run.bat / npm run dev が読込）
├── Dockerfile
├── docker/
│   ├── Dockerfile.cuda
│   └── entrypoint.sh
└── docker-compose.yml
```

## クイックスタート

### ローカル / Windows

> 一般ユーザーはソースからビルドする必要はありません。[GitHub Releases](https://github.com/jgostart/whale_ASR/releases/latest) を確認するか、[Windows ZIP を直接ダウンロード](https://github.com/jgostart/whale_ASR/releases/latest/download/WhaleASR-windows-x64-avx2-vulkan.zip)してください。解凍後 `WhaleASR.exe` を実行します。

```powershell
cd L:\whale_ASR\whale_ASR_web
uv sync
run.bat
# ポートはリポジトリ直下の .env.dev の PORT（既定 12888）
```

`WHALEASR_HOST` / `PORT`、フロントエンドの `WEB_DEV_PORT`、Vite のプロキシ先
`WHALEASR_BACKEND` はリポジトリ直下の `.env.dev` で設定します。雛形は
`.env.dev.example` を参照してください。

初回起動時は管理者アカウントの初期化と強力なパスワード設定が必須で、成功すると
認証情報 TXT が自動ダウンロードされます。アカウント、トークン、表示言語、履歴は
`whaleasr.db` / `settings.json` に保存されます。パスワードを忘れた場合：

```powershell
uv run main.py --set-password
uv run main.py --reset-password   # 仮パスワードを発行。ログイン後に変更必須
```

フロントエンドは `whale_ASR_web/static/` にビルド済みのため、サービスの実行に
Node.js は不要です。フロントエンドを変更したら `whale_ASR_web/build.bat`（Windows）
または `./build.sh`（Linux/macOS）を実行してください。

### エンジンとモデル

`engine/` に上流 FunASR Release のバイナリを配置します：

- Windows：`funasr-llamacpp-windows-x64-avx2.zip` / `-cpu.zip` / `-vulkan.zip` を
  `engine/funasr-llamacpp-windows-x64-*` に解凍
- Linux：`funasr-llamacpp-linux-x64*.tar.gz` を保持（Docker ビルドが優先使用）。
  ローカル実行なら `engine/funasr-llamacpp-linux-x64*` に解凍
- 検証：`engine/SHA256SUMS` が上流 Release の `SHA256SUMS` と一致すること

ダウンロード：<https://github.com/modelscope/FunASR/releases>

モデル：

```text
L:\whale_ASR\funasr-gguf\sensevoice-small-q8.gguf
L:\whale_ASR\funasr-gguf\fsmn-vad.gguf
```

[SenseVoiceSmall-GGUF](https://huggingface.co/FunAudioLLM/SenseVoiceSmall-GGUF) と
[fsmn-vad-GGUF](https://huggingface.co/FunAudioLLM/fsmn-vad-GGUF) からダウンロードできます。
中国国内では ModelScope ミラーも利用できます。

バイナリは `engine/` から自動選択されます：AVX2 があれば AVX2、なければ汎用 CPU。
Vulkan 版があり、ハードウェア GPU が検出されればそちらを優先します。

### Docker Hub ですぐ実行

公開イメージ `jgostart/whale_asr` には SenseVoiceSmall Q8 と FSMN-VAD GGUF モデルが同梱されています。モデルのダウンロードや `/models` のマウントは不要です。

```bash
docker pull jgostart/whale_asr:avx2
docker run -d --name whaleasr --restart unless-stopped \
  -p 12888:12888 \
  -v "$PWD/data:/data" \
  -e PUID=1000 -e PGID=1000 \
  jgostart/whale_asr:avx2
# ブラウザで http://NAS-IP:12888 を開く
```

タグ：`avx2`（amd64、CPU + AVX2）、`avx2_vulkan`（amd64、CPU + AVX2 + Vulkan）、`arm64`（ARM64）。
Vulkan 版は `--device /dev/dri:/dev/dri --group-add video --group-add render` を追加します。

中国本土ではミラープレフィックスを利用できます：

```bash
docker pull docker.1ms.run/jgostart/whale_asr:avx2
docker pull docker.xuanyuan.me/jgostart/whale_asr:avx2
```

上記ミラーが制限されている場合は `docker.1panel.live/jgostart/whale_asr:avx2` を試してください。

fnOS：Docker → イメージリポジトリ → 右上の「設定」→「加速元設定」→「追加」で `https://docker.1ms.run`（または `https://docker.xuanyuan.me`）を入力し、一覧の先頭へドラッグして「保存して Docker を再起動」をクリックします。システム設定を変更せず、ミラープレフィックスだけを使うこともできます。

### Docker（Debian 13）

```bash
cd whale_ASR
# 先に Windows で root インストール補助をクロスコンパイル（イメージが COPY する）
run_dependence\build.bat
docker compose up -d --build
# http://NAS-IP:12888
```

Web UI の「環境チェック → apt インストール」は Python バックエンドから、コンテナ内で
root 実行される `run_dependence` に転送され、固定コマンド `apt install ffmpeg -y` を
実行します（前に `apt-get update`）。このサービスは `127.0.0.1` のみを監視します。
詳細は `run_dependence/README.md` を参照してください。

モデルは `./funasr-gguf:/models:ro` でマウントします。リリースイメージにはモデルが同梱されているため、このマウントは不要です。ビルド時は
`engine/funasr-llamacpp-linux-*.tar.gz` を優先し、なければ上流 Release からダウンロードして
SHA256 を検証します。

Vulkan（Intel/AMD 内蔵 GPU）は compose で `/dev/dri` を開放します。CUDA は：

```bash
docker compose --profile cuda up -d --build
```

## バックエンド検出

「環境チェック → 高速化バックエンド」では、AVX2、NVIDIA/CUDA、Vulkan デバイス、4 種類の
バイナリの有無、実際に選択されたバックエンドを表示します。優先順位：

```text
CUDA → Vulkan → AVX2 → CPU
```

AVX2 は CPU が実際に対応し、AVX2 バイナリが存在する場合のみ有効になります。それ以外は
汎用 CPU に自動フォールバックします。GPU 推論が失敗すると自動でフォールバックし、
そのバックエンドを 600 秒間無効化して、タスクごとの繰り返しクラッシュを防ぎます。
CPU モードでは「非常に遅い可能性がある」と明示的に警告します。

## Agent Skill

Web の「Skill 書き出し」で `whaleasr-transcribe-skill.zip` を生成し、次に解凍します：

```text
Claude Code : ~/.claude/skills/whaleasr-transcribe/
OpenCode    : ~/.config/opencode/skills/whaleasr-transcribe/
```

書き出しには有効な API トークンが必須です（skill の `config.json` に書き込まれます）。
長い音声の分割はサーバーが行うため、agent 側での分割は不要です。サービス URL は用途に
合わせてください：LAN 内なら LAN IP、インターネットから使うなら公開 IP またはドメインを
入力し、HTTPS リバースプロキシ経由のアクセスを推奨します。

## Dify

Dify は OpenAI-API-compatible の Speech-to-Text を使用します：

```text
Base URL : http://NAS-IP:12888/v1
Model    : whisper-1
API Key  : 「トークン管理」で作成した API トークン
```

詳細は [`integrations/dify/README.md`](integrations/dify/README.md)。

## HTTP API

| メソッド | パス | 説明 |
| --- | --- | --- |
| POST | `/upload` | アップロードして文字起こし |
| GET | `/task/{id}` | タスク進捗 |
| GET | `/api/tasks` | SQLite の文字起こし履歴 |
| POST | `/api/tasks/{id}/stop` | タスク停止 |
| POST | `/api/tasks/{id}/retry` | タスク再実行 |
| GET | `/api/tasks/{id}/export/{srt,txt}?rich=1` | プレーンまたはリッチな SRT/TXT を書き出し |
| GET | `/download/{date}/{name}` | 結果ダウンロード |
| GET | `/api/env` | 環境 / バックエンド検出 |
| GET/PUT | `/api/settings` | 設定（`ui_language` を含む） |
| GET/POST | `/api/tokens` | トークン一覧 / 作成 |
| POST | `/api/tokens/{id}/revoke` | トークン無効化 |
| DELETE | `/api/tokens/{id}` | トークン削除 |
| GET | `/api/storage` | キャッシュ一覧 |
| POST | `/api/storage/cleanup` | キャッシュ整理 |
| GET | `/api/skill.zip` | Skill ダウンロード |
| POST | `/v1/audio/transcriptions` | OpenAI 互換文字起こし（Dify） |
| GET | `/v1/models` | OpenAI 互換モデル一覧（トークン必須） |
| GET | `/health` | ヘルスチェック（ループバックは認証不要） |

詳細は [`whale_ASR_web/WEBUI.md`](whale_ASR_web/WEBUI.md)。

## 上流とライセンス

- 推論ランタイム：[FunASR](https://github.com/modelscope/FunASR)（MIT）·
  [llama.cpp](https://github.com/ggml-org/llama.cpp)（MIT）
- モデル：SenseVoiceSmall / FSMN-VAD。FunASR Model License に従い、モデル名と出典を保持
- ffmpeg はイメージに同梱されません（GPL/LGPL）。利用者が自身でインストールし、ライセンス遵守を確認してください
- 本プロジェクトのコードライセンス：[Apache License 2.0](LICENSE)。個人利用・改変・配布は自由です。Apache 2.0 自体は商用利用も許可しますが、商用の場合は作者に連絡して商用ライセンス・サポートを確認してください。詳細は [COMMERCIAL.md](COMMERCIAL.md)。

## 謝辞と関連情報

WhaleASR の文字起こし機能は、Alibaba のオープンソース音声プロジェクト [FunASR](https://github.com/modelscope/FunASR) を基盤としています。音声認識をパソコンや NAS で手軽に利用できるようにしてくださった開発チームとオープンソースコミュニティに感謝します。

大規模言語モデルにも興味がある方は、[Qwen3.8-27B](https://www.modelscope.cn/models/Qwen/Qwen3.8-27B) や、[Alibaba Cloud の Qwen 公式サイト](https://www.aliyun.com/product/qwen)で Qwen4 シリーズと今後の展開をご覧ください。文字起こし後のテキストをお使いの AI に渡して、要約・分析・知識の整理に活用することもできます。
