# Dify 接入 WhaleASR 鲸听

两种方式，推荐第一种。

## 方式一：OpenAI-API-compatible（推荐）

Dify 的 Speech-to-Text 会调用 OpenAI 兼容接口：

```text
Dify → 设置 → 模型供应商 → OpenAI-API-compatible
Base URL : http://NAS-IP:12888/v1
API Key  : 在 WhaleASR「令牌管理」页创建的 API 令牌
Model    : whisper-1
模型类型  : Speech-to-Text
```

对应接口：

```http
GET  /v1/models
POST /v1/audio/transcriptions
```

`/v1/audio/transcriptions` 接受 `multipart/form-data`：

| 字段 | 说明 |
| --- | --- |
| `file` | 音频或视频文件 |
| `model` | `whisper-1` 或 `whaleasr`，仅用于兼容 |
| `response_format` | `json`（默认）/ `text` / `srt` / `verbose_json` |
| `language` | 仅回显，实际由 SenseVoice 自动识别 |

返回：

```json
{"text": "转写结果"}
```

`verbose_json` 会额外返回 `duration` 和带时间戳的 `segments`。

## 方式二：自定义工具（OpenAPI）

`whaleasr-openapi.yaml` 提供了 `/v1/audio/transcriptions` 的 OpenAPI 描述，
可在 Dify「工具 → 自定义工具」中导入。注意 Dify 的自定义工具对
`multipart/form-data` 文件上传支持因版本而异；如果上传文件失败，改用方式一。

## 认证

服务默认开启账户密码。Dify 的 API Key 填 WhaleASR「令牌管理」页面创建的令牌，
服务端同时接受：

```http
Authorization: Bearer <token>
X-Admin-Token: <token>
```

旧版 `ADMIN_TOKEN` 环境变量仍兼容，并会自动迁移到令牌表。
只有管理员显式关闭账户密码时，未携带令牌的请求才会被放行。

## 限制

- 上传大小：设置页 `max_upload_mb`，默认 4096 MB；
- 单段推理超时：`infer_timeout_sec`，默认 1800 秒；
- 超过 `autosplit_threshold_min`（默认 30 分钟）自动切分，Dify 不需要处理；
- 长音频会排队，Dify 侧请把超时设置得足够大（建议 ≥ 30 分钟）。

## 排查

- `401`：Dify 的 API Key 与「令牌管理」中的令牌不一致，或令牌已被吊销/过期；
- `413`：调大 `max_upload_mb`；
- `415 ffmpeg_required`：服务端没装 ffmpeg，m4a/视频无法处理，去「环境检测」页安装；
- `504`：单段超时，调大 `infer_timeout_sec` 或减小切分长度。
