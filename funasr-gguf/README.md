# 模型

发布包已在 `models/` 目录内置以下 GGUF 模型，首次启动无需另行下载。Docker Hub 镜像 `jgostart/whale_asr` 的 `avx2` / `avx2_vulkan` / `arm64` 也已内置这两个模型。

- `sensevoice-small-q8.gguf`：SenseVoiceSmall 语音识别模型（Q8 量化）
- `fsmn-vad.gguf`：FSMN-VAD 语音端点检测模型

如需更新或替换模型，可从以下来源下载，并在设置页填写新的模型路径：

- https://huggingface.co/FunAudioLLM/SenseVoiceSmall-GGUF
- https://www.modelscope.cn/models/iic/SenseVoiceSmall
