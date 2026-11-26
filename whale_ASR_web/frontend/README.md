# WhaleASR 前端（Vite + 原生 ES 模块）

这是鲸听 WhaleASR 的 Web 前端源码。使用 **Node.js 24+** 构建，产物输出到上一层的
`static/` 目录，由 FastAPI 直接托管。运行服务本身不需要 Node。

## 构建

在 `whale_ASR_web/` 目录执行：

```bat
build.bat
```

```bash
./build.sh
```

脚本会在首次运行时自动 `npm install`，然后执行 `npm run build`。产物：

```text
static/index.html
static/assets/index-<hash>.js
static/assets/index-<hash>.css
```

## 开发

仓库根目录的 `.env.dev` 保存开发参数（模板 `.env.dev.example`），然后：

```bash
npm install
npm run dev
```

`npm run dev` 即 `vite --mode dev`，会读取根目录的 `.env.dev`：dev server 端口取
`WEB_DEV_PORT`（默认 5173），`/api`、`/upload`、`/task`、`/stats`、`/health` 代理到
`WHALEASR_BACKEND`（默认 `http://127.0.0.1:12888`）。

## 目录

```text
frontend/
├── index.html              # 页面骨架（Vite 入口）
├── vite.config.js          # base=/static/，构建到 ../static
├── src/
│   ├── main.js             # 事件绑定、启动流程
│   ├── core/
│   │   ├── api.js          # fetch 封装、错误与 toast
│   │   ├── dom.js          # $ / $$ / esc
│   │   ├── format.js       # 时间、大小、SRT 解析
│   │   ├── icons.js        # 内联 SVG 图标
│   │   └── state.js        # 全局状态
│   ├── components/
│   │   └── transcript.js   # 可复用「歌词式」转写阅读器 + 播放器
│   ├── features/
│   │   ├── auth.js         # 登录 / 首次设置 / 修改密码
│   │   ├── env.js          # 环境检测、ffmpeg 安装
│   │   ├── transcribe.js   # 文件选择、上传与批量队列
│   │   ├── history.js      # 转写记录手风琴 + 多选删除
│   │   ├── storage.js      # 缓存管理
│   │   ├── settings.js     # 设置
│   │   ├── tokens.js       # API 令牌
│   │   └── skill.js        # Agent Skill 导出
│   └── styles/             # 拆分的 CSS（Vite 合并压缩）
└── package.json
```

## 交互约定

- 记录行左侧复选框用于多选删除；删除时可分别勾选清理转录文本、源文件和提取音频。
- 记录行的 ▶ 图标负责播放/暂停；点击行本身展开或收起详情。
- 详情使用 `TranscriptView`，播放时当前句高亮并自动滚动。
- 点击任意一句或任意 SRT cue 会跳转到对应时间。
- 「跟随高亮」关闭后，滚动详情不会打断阅读；底部会出现「回到播放位置」。
- 所有阅读器共享同一个播放通道，同一时间只会有一条音频在播放。
