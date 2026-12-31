**中文** · [English](./README_EN.md)

# B站字幕提取器

> **浏览器打开即用，粘贴链接自动提取 BV 号，一键获取官方 / AI 字幕或转写无字幕视频，输出 `SRT + TXT + JSON`。**
> 核心与 Web 服务均基于 **Python 3.10+ 标准库零强制依赖**；主推本地 **Web 可视化界面**，同时保留 **CLI 命令行版** 便于批量脚本与定时任务。

[![CI](https://github.com/huanweide/bili-subtitle-extractor/actions/workflows/ci.yml/badge.svg)](https://github.com/huanweide/bili-subtitle-extractor/actions/workflows/ci.yml)
[![License](https://img.shields.io/github/license/huanweide/bili-subtitle-extractor)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![tests](https://img.shields.io/badge/tests-104%2F104-3a8ee6)](tests/)
[![Deps](https://img.shields.io/badge/deps-zero--stdlib--core-4ecca3)](https://github.com/huanweide/bili-subtitle-extractor)

<p align="center">
  <img src="assets/web-ui.jpg" alt="B站字幕提取器 Web 界面截图" width="820">
</p>

[核心亮点](#核心亮点) · [Web 快速开始](#web-快速开始) · [Web 界面与功能](#web-界面与功能) · [无字幕 ASR 配置](#无字幕-asr-配置) · [CLI 命令行版](#cli-命令行版次要) · [输出与目录结构](#输出与目录结构) · [架构与测试](#架构与测试) · [安全与隐私](#安全与隐私)

---

## 核心亮点

- **零依赖 Web 服务**：`python web_app.py` 即可启动本地网页，无需安装 Flask / FastAPI 或前端构建工具。
- **BV 号提取自动联动**：粘贴含追踪参数的完整 B站链接、任意带 BV 号文本或纯 BV 号，自动解析标准 12 位 BV 号及 `?p=N` 分P，并同步到提取栏。
- **官方字幕直提 + 无字幕 ASR**：优先提取官方 / AI 中文字幕（真实时间戳）；无字幕时自动下载最低码率音轨并走 **本地 `faster-whisper`**（免 Key、真实时间戳、Web 一键安装/卸载）或 **硅基流动 API**。
- **单视频、全分P与合集批量提取**：查询视频信息时自动识别所属合集（`ugc_season`），支持分栏筛选、批量勾选、后台进度条、实时日志与单集失败跳过继续。
- **并行预取与批处理加速**：多分P / 合集默认开启跨任务并行预下载（`prefetch=2`）与 `faster-whisper` 批处理推理（`batch_size=4`），将网络下载与 GPU 转写重叠执行。
- **三件套输出与历史管理**：落盘 `subtitle.srt` + `subtitle.txt` + `metadata.json`，Web 端支持格式切换预览、复制、下载以及带确认弹窗的历史删除。
- **兼顾自动化场景**：提供功能对齐的 [CLI 命令行版](#cli-命令行版次要)，方便写进脚本、CI 或定时任务。

---

## Web 快速开始

### 1. 克隆并启动

```bash
git clone https://github.com/huanweide/bili-subtitle-extractor.git
cd bili-subtitle-extractor
python web_app.py
```

启动后会默认监听 `http://127.0.0.1:8000/` 并自动打开浏览器。

> **环境说明**
> - 核心运行只需 **Python 3.10+**，无需强制 `pip install`。
> - Web 端选择输出文件夹调用系统原生 `tkinter` 文件对话框（Windows / macOS 官方安装包自带；精简版 Linux 如缺失可安装 `python3-tk`）。
> - 虚拟环境启动时将 `python` 替换为对应解释器即可（如 Windows `.venv\Scripts\python.exe web_app.py`）。
> - 可选增强依赖见 [`requirements.txt`](requirements.txt)：`faster-whisper`（本地 ASR，推荐直接在 Web 界面一键安装）和 `yt-dlp`（音频兜底下载）。

### 2. Web 启动参数

| 参数 | 说明 | 默认 |
|---|---|---|
| `--host` | 监听地址 | `127.0.0.1` |
| `--port` | 监听端口 | `8000` |
| `--no-open` | 启动时不自动打开浏览器 | 关（默认自动打开） |

```bash
python web_app.py --port 8080 --no-open
```

---

## Web 界面与功能

界面自上而下分为顶部状态栏与四个功能卡片，贴合日常「粘贴 → 查询 → 提取 → 预览/管理」的操作路径：

### 1. 顶部状态栏

实时展示当前版本（`v1.0.0`）与运行环境状态徽章：

- **零依赖内核**：提示核心仅依赖 Python 标准库。
- **本地 ASR 状态按钮**：实时显示 `本地 ASR 已就绪` / 未安装等状态，点击可查看或跳转安装 `faster-whisper`。
- **`yt-dlp` 状态徽章**：检测是否已安装可选兜底下载工具 `yt-dlp`。

### 2. BV 号提取模块（工具模块）

- 支持粘贴含 tracking 参数的完整 B站视频链接、带 BV 号的任意文本，或直接输入纯 BV 号，通过字母数字边界校验提取标准 12 位 BV 号。
- 链接含 `?p=N` 时自动识别分P页码，并生成不含追踪参数的纯净视频链接。
- 默认开启 **「自动联动字幕提取」**，提取后免复制自动同步到下方主流程；关闭开关后可独立使用，并提供 **粘贴 / 清空 / 复制 BV 号 / 复制链接 / 同步到字幕提取** 操作。
- 暂不自动展开 `b23.tv` 短链接，遇到时会提示在浏览器打开后粘贴完整链接或 BV 号。

### 3. 字幕提取（主流程）

- **直接输入 BV 号或完整链接**：点击 **「查询视频信息」** 可预览标题、UP主、各分P时长与可用字幕轨道；点击 **「提取字幕」** 直接执行提取。
- **分P选择**：支持单个分P（默认第 1P）或 **全部分P**。
- **输出目录（必选）**：点击 **「选择文件夹」** 弹出系统原生文件夹选择器；服务端仅保存内存不透明令牌，不在界面、接口或日志中暴露本机完整路径。
- **合集（`ugc_season`）批量提取**：若查询的视频属于 B站合集，会自动展开「所属合集」面板，支持：
  - 按分栏筛选、**全选 / 全不选 / 反选**；
  - 设置合集内多分P视频策略（仅提 P1 或提全部分P）；
  - 后台异步任务执行，实时展示进度条、完成统计、总耗时与逐集日志；单集失败自动跳过继续并生成 `season_manifest.json`。
- **无字幕快捷提示**：查询到无字幕分P且尚未就绪本地 ASR 时，视频信息面板会直接给出 **「一键安装本地 ASR」** 快捷按钮。

### 4. 高级选项（无字幕 ASR、代理、缓存、下载方式）

展开「高级选项」即可按需调整所有运行参数：

| 选项组 | 功能与默认值 |
|---|---|
| **本地 ASR 管理卡片** | 展示 `faster-whisper` 安装状态、脱敏后的包环境与模型缓存位置；支持 **一键安装 / 卸载 / 重新检测** 并实时输出日志（兼容 `pip` / `uv` / `ensurepip`），安装完成后无需重启服务 |
| **ASR 引擎** | 默认 `本地 faster-whisper`（免 Key，真实时间戳）；可选 `自动（有 Key 走硅基流动，否则本地 faster-whisper）` 或 `硅基流动 API（需 Key）` |
| **云端 ASR Key / 模型** | 仅在选择硅基流动或 `auto` 且填写 Key 时使用，默认模型 `FunAudioLLM/SenseVoiceSmall`；Key 仅用于当前请求，不写入仓库或本地文件 |
| **HTTP 代理（可选）** | 填写如 `http://127.0.0.1:7890`，对 API、音频下载与一键安装均生效（默认读取环境变量 `BILI_PROXY`） |
| **本地 ASR 模型** | 默认 `small`（约 465MB）；可选 `tiny`（约 75MB）/ `base`（约 145MB）/ `small` / `medium`（约 1.5GB）/ `large-v3-turbo`（约 1.6GB）/ `large-v3`（约 3.1GB） |
| **本地设备 / 计算精度** | 默认 `cuda`（NVIDIA 显卡）+ `float16`；纯 CPU 环境请切换为 `cpu` + `int8`；也支持 `auto` / `default` / `int8_float16` / `float32` |
| **识别语言** | 默认 `zh-hans`（简体中文，避免中文视频输出繁体）；可选 `auto`、`zh-hant`、`zh`、`en`、`ja`、`ko`、`yue` |
| **批处理 / 束搜索** | Batch Size 默认 `4`（可选 `1` / `4` / `8` / `16`，`>1` 时启用 `BatchedInferencePipeline` 加速）；Beam Size 默认 `5`（可选 `5` / `2` / `1`） |
| **Silero VAD 过滤** | 默认关闭；`Batch Size > 1` 时批处理会自动启用 VAD 切分，需完全关闭请选择 `Batch Size = 1` |
| **缓存 / 下载 / 并行** | 默认启用 **24h 本地缓存**；可选 **使用 `yt-dlp` 下载音频（兜底）**、**跳过 SSL 证书验证（不推荐）**；**预下载并行** 默认 `2`（可选 `0` / `1` / `2` / `3`） |

### 5. 结果预览与下载 & 已保存字幕

- **字幕结果**：提取完成后自动显示，支持在 **纯文本 (TXT) / 带时间戳 (SRT) / 元信息 (JSON)** 与多分P标签之间切换；元信息栏展示来源、时间戳模式、耗时（含 `batch=N` 徽章）等信息，支持 **复制当前内容** 以及 **下载 SRT / TXT / JSON**。
- **已保存字幕**：选择输出文件夹后自动列出其中的字幕记录（兼容单视频目录与一层合集目录 `*_season<id>/`），支持 **刷新列表**、重新查看与 **删除**（含确认弹窗，同步清理 `.cache` 中对应缓存条目及被删空的合集目录）。

---

## 无字幕 ASR 配置

有官方 / AI 字幕的视频**无需任何 ASR 配置**。遇到无字幕视频时，二选一即可：

### 方式 A：本地 `faster-whisper`（默认推荐，免 API Key，真实时间戳）

- **Web 一键安装（推荐）**：启动 `python web_app.py`，点击顶部「本地 ASR」状态按钮或展开「高级选项」中的管理卡片，点击 **「一键安装 faster-whisper」**（如需代理请先填入 HTTP 代理）。安装完成即可直接使用，无需重启服务。
- **手动安装**：`faster-whisper` 内置 PyAV，可直接解码 `.m4a`，无需单独安装 `ffmpeg`：

```bash
pip install faster-whisper
# 使用虚拟环境时（如 Windows）：
# .venv\Scripts\python.exe -m pip install faster-whisper
```

- **包环境与模型缓存**：
  - Python 包始终安装到当前运行环境（如 `.venv/Lib/site-packages`），不会改动系统全局 Python；Web 端点击 **「卸载」** 仅卸载 `faster-whisper` 包本身，不会误删共享依赖或模型缓存。
  - 模型权重首次转写时自动下载到 Hugging Face 默认缓存目录（`~/.cache/huggingface/hub`），也可通过环境变量 `BILI_ASR_MODEL_DIR` 或 CLI 参数 `--asr-model-dir` 自定义（独立于 `output/.cache`）。
- **硬件建议**：
  - **NVIDIA 显卡**：保持默认 `cuda` + `float16` + `batch_size=4`（显存充足可试 `8`）。
  - **纯 CPU**：将设备改为 `cpu`、计算精度改为 `int8`，必要时选用 `tiny` 或 `base` 模型。

### 方式 B：硅基流动 API（零额外本地依赖）

在 Web 高级选项中将「ASR 引擎」切换为 `硅基流动 API（需 Key）` 并填入 Key，或预先设置环境变量：

```bash
export SILICONFLOW_API_KEY="sk-xxx"        # Linux / macOS
$env:SILICONFLOW_API_KEY="sk-xxx"          # Windows PowerShell
```

> 云端 SenseVoiceSmall 仅返回纯文本，程序会按中文标点断句生成估算时间戳，并在 `metadata.json` 与 Web 结果栏标注 `timestamp_mode: estimated`。请勿将任何 API Key 写入仓库文件。

---

## CLI 命令行版（次要）

如果你需要在无图形界面环境、脚本、CI 或定时任务中使用，可以直接运行 `bili_subtitle_extractor.py`，与 Web 版共享同一套核心流水线。

### 常用示例

```bash
# 提取单个视频第 1P（支持纯 BV 号或完整链接）
python bili_subtitle_extractor.py BV1xx411c7mD
python bili_subtitle_extractor.py https://www.bilibili.com/video/BV1xx411c7mD

# 预览视频信息、各分P字幕轨道与所属合集（不提取）
python bili_subtitle_extractor.py BV1xx411c7mD --list

# 提取全部分P并指定输出目录
python bili_subtitle_extractor.py BV1xx411c7mD --page all -o ./我的字幕

# 提取所属合集指定集数与分栏
python bili_subtitle_extractor.py BV1xx411c7mD --season --episodes 1-5,8 --section 正片

# 无字幕视频：纯 CPU 本地 faster-whisper
python bili_subtitle_extractor.py BV1xx411c7mD --asr-provider faster-whisper --asr-model small --asr-device cpu --asr-compute-type int8

# 无字幕视频：使用硅基流动 API
python bili_subtitle_extractor.py BV1xx411c7mD --asr-provider siliconflow --asr-key sk-xxx

# 使用 yt-dlp 兜底下载音频并走代理
python bili_subtitle_extractor.py BV1xx411c7mD --use-yt-dlp --proxy http://127.0.0.1:7890
```

### CLI 参数速查

| 参数 | 说明 | 默认 |
|---|---|---|
| `bvid` | BV 号或包含 BV 号的 URL（必填） | — |
| `-o, --output-dir` | 输出目录 | `./output` |
| `-p, --page` | 分P页码，`all` 为全部 | `1` |
| `--season` | 提取视频所属合集（`ugc_season`）中的视频字幕 | 关 |
| `--episodes` | 合集集数选择，如 `1-5,8` | `all` |
| `--section` | 合集分栏筛选（留空表示全部分栏） | 空 |
| `--season-delay` | 合集相邻集请求间隔秒数 | `0.4` |
| `--asr-provider` | ASR 引擎：`auto` / `siliconflow` / `faster-whisper` | `faster-whisper` |
| `--asr-key` | 硅基流动 API Key | 环境变量 `SILICONFLOW_API_KEY` |
| `--asr-model` | ASR 模型（留空按引擎默认：`FunAudioLLM/SenseVoiceSmall` / `small`） | 按引擎默认 |
| `--asr-device` | 本地 ASR 设备：`auto` / `cpu` / `cuda` | `cuda` |
| `--asr-compute-type` | 本地 ASR 计算精度：`default` / `int8` / `float16` / `int8_float16` / `float32` | `float16` |
| `--asr-language` | 本地 ASR 语言代码：`auto` / `zh-hans` / `zh-hant` / `zh` / `en` / `ja` / `ko` / `yue` | `zh-hans` |
| `--asr-model-dir` | 本地 ASR 模型缓存目录 | 环境变量 `BILI_ASR_MODEL_DIR` 或 HF 默认缓存 |
| `--asr-vad` / `--no-asr-vad` | 开启 / 关闭本地 ASR 的 Silero VAD 静音过滤 | 关 |
| `--asr-batch-size` | 本地 ASR 批处理大小（`1`=逐窗，`>1` 启用批处理） | `4` |
| `--asr-beam-size` | 本地 ASR 束搜索宽度（1–10，越小越快） | `5` |
| `--prefetch` | 合集 / 多分P并行预下载队列长度（`0`=串行） | `2` |
| `--use-yt-dlp` | 强制使用 `yt-dlp` 下载音频（需自行安装） | 关 |
| `--proxy` | HTTP 代理（对 API 与下载生效） | 环境变量 `BILI_PROXY` |
| `--no-ssl-verify` | 跳过 SSL 证书验证（不推荐） | 关 |
| `--list` | 仅列出视频信息、可用字幕与所属合集，不提取 | 关 |
| `--cache-dir` | 缓存目录 | `./output/.cache` |
| `-V, --version` | 打印版本 | — |

**环境变量**：`SILICONFLOW_API_KEY`（硅基流动 Key）、`BILI_ASR_MODEL_DIR`（本地模型缓存目录）、`BILI_PROXY`（HTTP 代理地址）。

---

## 输出与目录结构

- **单视频 / 分P**：保存到 `{输出目录}/{BV号}_p{页码}_{标题}/`
  - `subtitle.srt`：带时间戳字幕（官方字幕与本地 `faster-whisper` 为真实时间戳；硅基流动为估算时间戳）
  - `subtitle.txt`：纯文本字幕，方便阅读或直接喂给 AI
  - `metadata.json`：BV / aid / cid / UP主 / 字幕来源 / `timestamp_mode` / 分阶段与总耗时（`elapsed_seconds`、`timing`）等元信息
- **合集（`ugc_season`）**：归档到 `{输出目录}/{合集标题}_season{season_id}/`
  - 每个分集子目录：`{序号}_{BV号}_p{页码}_{分P标题}/`（如 `01_BV1xx..._p1_第一集/`）
  - `season_manifest.json`：合集汇总统计、成功/缓存/失败列表与总耗时
- **缓存**：默认保存在 `output/.cache`（有效期 24 小时），损坏或过期会自动视为未命中。

---

## 架构与测试

### 仓库结构

| 路径 | 职责 |
|---|---|
| `web_app.py` | 零依赖本地 Web 服务（`ThreadingHTTPServer`）、API 路由、BV 号解析、系统文件夹选择、本地 ASR 安装/卸载、合集后台任务与历史管理 |
| `web/index.html` · `web/styles.css` · `web/app.js` | 原生静态前端界面（无构建步骤，统一使用 `textContent` 渲染） |
| `bili_subtitle_extractor.py` | 核心五步流水线与 CLI 入口（视频信息 → 字幕择优 `ai-zh` > 中文 > 任意 → 最低码率音频与 Range 断点续传 → 本地/云端 ASR 与并行预取 → 落盘与缓存） |
| `tests/test_web_app.py` | Web 服务与接口单元测试（33 条，不联网） |
| `tests/test_extractor.py` | 核心逻辑、合集与并发流水线单元测试（71 条，不联网） |

### Web 接口一览

- `GET`：`/api/config`、`/api/local-asr/status`、`/api/season/status`、`/api/history`、`/api/history/item`、`/api/download`
- `POST`：`/api/extract-bvid`、`/api/video-info`、`/api/select-folder`、`/api/local-asr/install`、`/api/local-asr/uninstall`、`/api/history/delete`、`/api/extract`、`/api/season/extract`

### 运行测试与检查

```bash
python -m compileall -q .
python -m unittest discover -s tests   # 共 104 条用例（71 + 33），不联网
node --check web/app.js               # 可选：前端脚本语法检查
```

---

## 安全与隐私

- **仅限本地访问**：Web 服务默认绑定 `127.0.0.1`。
- **路径不泄露**：输出目录通过内存不透明令牌 `folder_token` 引用，接口响应与日志中不暴露本机完整路径。
- **边界与同源校验**：静态资源与下载文件采用白名单与路径边界校验，拒绝符号链接；安装、卸载、合集提取、删除等写操作校验同源请求。
- **不内置任何密钥**：云端 API Key 仅从环境变量、表单输入或 `--asr-key` 读取，不落盘不入库。
- **合规边界**：本项目不绕过权限或破解付费内容，仅用于获取你有权观看的视频字幕，输出仅供个人学习与无障碍辅助。

---

## 与其他工具对比

| | **本仓库 · bili-subtitle-extractor** | [bili-subtitle-universal](https://github.com/huanweide/bili-subtitle-universal) |
|---|---|---|
| 形态 | **本地 Web 界面（主）+ Python CLI（辅）** | 浏览器油猴脚本 |
| 覆盖范围 | 专注 B站（单视频 / 多分P / 合集） | B站 + YouTube + 任意网页 `<video>` |
| 依赖 | **Python 3.10+ 标准库零强制依赖** | Tampermonkey + 浏览器 |
| 无字幕转写 | **本地 `faster-whisper`（一键安装、真实时间戳）**或硅基流动 API | 分段解码 → ASR |
| 批量与自动化 | **合集批量 + `--page all` + 可写脚本 / CI** | 当前页面随手提取 |

---

## License

MIT — 详见 [LICENSE](LICENSE)。B站相关名称归其各自所有者。

**作者**：huanweide（[@huanweide](https://github.com/huanweide)）

**同一作者的其他工具**：
- [bili-subtitle-universal](https://github.com/huanweide/bili-subtitle-universal) · 全网视频字幕提取（浏览器油猴脚本，含 YouTube）
- [live-subtitle](https://github.com/huanweide/live-subtitle) · 直播 / 会议实时中文字幕（本地识别）
- [zhihuishu-helper](https://github.com/huanweide/zhihuishu-helper) · 智慧树网课自动播放 / 断点续播
- [全部仓库](https://github.com/huanweide?tab=repositories)
