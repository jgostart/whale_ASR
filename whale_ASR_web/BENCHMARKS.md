# FunASR 模型准确率与 micro-CER 基准

本文整理自 FunASR 上游的 llama.cpp / GGUF 基准：

- <https://github.com/modelscope/FunASR/blob/main/runtime/llama.cpp/BENCHMARKS.md>
- <https://github.com/modelscope/FunASR/blob/main/runtime/llama.cpp/README.md>

## micro-CER 越低越好

**micro-CER（字符错误率）是错误率，不是准确率，所以越低越好，0% 表示完全正确。**

计算方式：

```text
micro-CER = (替换字符数 + 删除字符数 + 插入字符数) / 参考字符总数 × 100%
```

- `micro` 表示先在整个测试集上累加编辑距离，再除以总参考字符数，而不是对每条音频的 CER 做简单平均。
- 中文按字符计算；英文等拉丁文本按词或规范化后的 token 计算。
- 标点、空格和大小写通常先经过 `normalize_zh` 处理；测试口径会影响数值，跨论文比较前要确认口径。
- **不要把它当成“准确率”看**：8% 的 CER 表示错误率约 8%，识别正确率约 92%。

## 中文基准结果

测试集：184 条真实中文普通话音频，人工参考文本；指标：micro-CER（`normalize_zh`）；平台：CPU，8 线程。

| 系统 | micro-CER ↓ | 速度 | 模型大小 |
| --- | ---: | --- | --- |
| **SenseVoiceSmall Q8 + 内置 FSMN-VAD** | **8.01%** | 约 20× 实时 | 449 MB（f16） |
| **Fun-ASR-Nano Q8 + 内置 FSMN-VAD** | **8.30%** | LLM 解码，较慢 | encoder + Qwen3-0.6B |
| **Paraformer Q8 + 内置 FSMN-VAD** | **9.85%** | 约 21× 实时 | 401 MB（f16） |
| whisper.cpp base | 31.33% | 9.9× | 142 MB |
| whisper.cpp small | 22.12% | 4.6× | 466 MB |
| whisper.cpp large-v3-turbo | 23.15% | 3.2× | 1.6 GB |

同一组 FunASR 模型的 fp32 参考值与 Q8 运行时对比：

| 模型 | fp32 参考 | Q8 运行时 | Q8 + 内置 VAD |
| --- | ---: | ---: | ---: |
| SenseVoiceSmall | 7.81% | 8.17% | 8.01% |
| Paraformer | 10.18% | 9.89% | 9.85% |
| Fun-ASR-Nano | 8.06% | 8.42% | 8.30% |

Q8 与 fp32 的差距约 0.3 个百分点，属于量化和 VAD 分段边界带来的正常误差。

## 怎么选

- **SenseVoiceSmall**：本项目的默认模型。中文 CER 最低档，速度约 20 倍实时，兼顾准确率和 CPU / NAS 可用性。
- **Paraformer**：中文专用，速度略快，但本基准 CER 更高；适合已有 Paraformer 模型或特定中文场景。
- **Fun-ASR-Nano**：LLM 解码，模型更大、速度更慢；适合更看重复杂场景准确率、且有足够算力的部署。
- **whisper.cpp**：多语言通用能力强，但在本中文基准上明显落后；英文或其他语种应单独评测。

## 重要限制

- 这是**中文**基准，是 FunASR 的主场，不能直接推导到英语、日语、韩语或其他语种。
- 对比是系统级：FunASR 使用 FSMN-VAD 分段，whisper.cpp 使用 30 秒窗口，分段策略不同。
- 测试音频、录音质量、口音、背景音乐和噪声都会改变 CER；生产环境应使用自己的音频复测。
- 上表是上游公开基准，不等同于本项目在每台设备、每个模型量化版本上的实测结果。

## 复现

上游提供了 `benchmarks/compute_cer.py` 和各系统的运行命令：

<https://github.com/modelscope/FunASR/tree/main/runtime/llama.cpp/benchmarks>
