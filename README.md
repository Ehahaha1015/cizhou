# 词舟 Lingo

词舟是一个可在本机运行的翻译与词典工作台。它内置 **223,526 条词典记录**，支持多语言文本翻译、PDF 与 Word 正文提取、扫描页 OCR，以及可导出的查词历史。离线查词可直接使用，联网翻译需要配置 DeepSeek API Key。

[Windows 桌面版](#windows-桌面版) · [Windows 双击启动](#windows-双击启动) · [Docker 快速启动](#docker-快速启动) · [界面与操作](#界面与操作) · [命令行](#命令行) · [架构](#架构) · [本地开发](#本地开发)

**[下载 Windows x64 桌面版（Cizhou.exe）](https://github.com/Ehahaha1015/cizhou/releases/latest/download/Cizhou.exe)** · [发布记录](https://github.com/Ehahaha1015/cizhou/releases/latest) · [SHA-256 校验文件](https://github.com/Ehahaha1015/cizhou/releases/latest/download/Cizhou.exe.sha256)

## Windows 桌面版

下载并双击 `Cizhou.exe`，即可在独立窗口使用文本与文档翻译、离线词典、查询历史和 TSV 导出。程序适用于 Windows x64，需要 .NET Framework 4.8 或更高版本及 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/#download-section)。发布文件为未签名构建，可用 `Get-FileHash .\Cizhou.exe -Algorithm SHA256` 对照校验文件核对下载内容。

![词舟 Windows 桌面窗口中的词典查询](docs/screenshots/desktop.png)

桌面版会复用正在运行的本地词舟服务。服务未运行时，程序会使用内置后端通过 [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) 自动启动服务。首次使用 Docker Desktop 时请完成初始化并使用 Linux 容器模式。首次构建需要联网，后续启动会复用镜像和数据卷。默认连接端口为 `8765`，可通过 Windows 的 `LINGO_WEB_PORT` 环境变量指定。桌面工作台拥有自己的会话，查询历史会随桌面会话保存。

使用 Docker 时，可打开「应用 → 打开后端目录」，在该目录的终端执行 `docker compose exec lingo bash run-platform ai-setup` 配置 DeepSeek。随后回到工作台检查配置。更新桌面版时，关闭旧窗口，再打开从 Releases 下载的新 EXE。应用仍会使用原有的本地会话和 Docker 数据卷。

### 从源码生成 EXE

在 64 位 Windows 上，从项目根目录运行以下命令。构建脚本使用系统的 .NET Framework C# 编译器，并下载和校验所需的 WebView2 SDK。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\desktop\publish-windows.ps1
```

生成的单文件程序位于 `build\desktop\Cizhou.exe`，包含桌面窗口所需的 WebView2 组件和后端构建文件。

## Windows 双击启动

克隆本仓库或解压源码 ZIP 后，双击根目录的 [Start-Cizhou.cmd](Start-Cizhou.cmd)。如果目录中有从 Releases 下载的 `Cizhou.exe`，或已有本地编译的 `build\desktop\Cizhou.exe`，启动器会打开桌面窗口，并沿用项目目录的 `.env`。缺少 EXE 时，启动器会打开浏览器。可运行 `.\Start-Cizhou.cmd --web` 直接进入网页版，默认地址为 [http://127.0.0.1:8765](http://127.0.0.1:8765)。

可以右键点击 `Start-Cizhou.cmd`，选择「显示更多选项 → 发送到 → 桌面快捷方式」，再将快捷方式改名为「启动词舟」。Docker 启动的服务会在关闭窗口后继续运行，可在项目目录执行 `docker compose down` 停止。

## Docker 快速启动

安装并启动 [Docker Desktop](https://docs.docker.com/get-docker/)（Windows 或 macOS），或准备带 Compose 插件的 Linux Docker Engine，然后在终端执行以下命令。

```bash
git clone https://github.com/Ehahaha1015/cizhou.git
cd cizhou
docker compose up -d --build --wait
```

打开 **[http://127.0.0.1:8765](http://127.0.0.1:8765)**，点击「词典查询」，输入 `socket` 即可试用。首次构建会下载系统依赖并运行核心测试。首次启动会导入本地词库，Compose 健康检查通过后即可查词。

### 启用 DeepSeek 翻译

在 [DeepSeek 开放平台](https://platform.deepseek.com/api_keys) 创建 API Key，然后在仓库目录执行以下命令。

```bash
docker compose exec lingo bash run-platform ai-setup
```

在终端提示符粘贴 Key。输入时不会回显，配置会保存在本机 Docker 数据卷。回到网页，点击「DeepSeek」→「检查配置」，然后选择目标语言并提交翻译。可用模型及费用见 [DeepSeek API 文档](https://api-docs.deepseek.com/)。

### 端口、数据和日常操作

| 操作 | 命令或设置 |
| --- | --- |
| 查看容器与健康状态 | `docker compose ps` |
| 查看运行日志 | `docker compose logs -f lingo` |
| 修改网页端口 | 在仓库目录的 `.env` 中写入 `LINGO_WEB_PORT=18765`，重新运行 `docker compose up -d --wait`，访问 `http://127.0.0.1:18765` |
| 指定 DeepSeek 模型 | 在 `.env` 中设置 `LINGO_DEEPSEEK_MODEL`，重新运行 `docker compose up -d --wait` |
| 停止服务 | `docker compose down`，保留 SQLite 数据库、词条变更、查词历史和本机配置 |
| 拉取并安装更新 | `git pull --ff-only`，然后执行 `docker compose up -d --build --wait` |

默认数据卷为 `cizhou_lingo-state`，挂载到容器内 `/app/.state`。`docker compose down -v` 会同时删除该卷。网页端口只绑定宿主机的 `127.0.0.1`，词典 TCP 端口只在容器内部使用。

## 界面与操作

### 文本与文档翻译

![词舟文本翻译工作台，原文和译文分栏显示，底部有可点击的例句](docs/screenshots/workbench.png)

输入或粘贴原文，选择目标语言，点击「翻译文本」或按 `Ctrl+Enter`。结果可复制或下载为 TXT。目标语支持下拉列表和自定义名称，例如「粤语」或「巴西葡萄牙语」。

使用「上传文档」可导入 PDF、DOC、DOCX 或 TXT。遇到扫描版 PDF 时会尝试用 Tesseract 提取文字。核对提取结果、确认源语言并点击「翻译文档」，工作台会分段提交原文。译文可下载为 TXT 或重新排版的 DOCX。

![导入示例 Word 文档后，工作台识别到英语并将提取的正文填入原文栏](docs/screenshots/document.png)

| 类型 | 处理上限 |
| --- | --- |
| 单次文本翻译 | 5,700 个 UTF-8 字节 |
| UTF-8 TXT 文件 | 5,700 字节 |
| PDF、DOC、DOCX 文件 | 20 MB |
| 文档提取后的正文 | 120,000 个 UTF-8 字节 |
| PDF 与 OCR | 每份 PDF 最多 80 页，最多对其中 16 页执行 OCR |

文档提取与 OCR 在本机运行。提交翻译时，待翻译文本通过 HTTPS 发往 DeepSeek。原文与译文保留在当前工作台，可按需下载。

### 本地词典

切换英汉、汉英、汉汉或英英方向，使用精确查询或前缀联想。试试英汉 `socket`、汉英 `套接字`，或用英汉前缀 `pro` 查看候选词。

![词典工作台的英汉查询示例，按方向、查询方式和输入词检索](docs/screenshots/dictionary.png)

| 词典方向 | 初始记录数 |
| --- | ---: |
| 汉英 | 198,779 |
| 英汉 | 24,699 |
| 汉汉 | 24 |
| 英英 | 24 |
| 合计 | **223,526** |

### 查询历史

精确查词会记录时间、方向、关键词和是否命中。浏览器档案通过 Cookie 区分，网页展示最近 100 次查询，可一键导出 TSV。在同一浏览器保留 Cookie，即可在服务重启后继续查看原档案。

![查询历史含命中和未命中记录，右上角可导出 TSV](docs/screenshots/history.png)

## 命令行

在仓库目录执行以下任意命令。Shell 客户端与网页共用词库，分别保留各自的查询历史。

```bash
docker compose exec lingo bash run-platform client
docker compose exec lingo bash run-platform client lookup en-zh 'file descriptor'
docker compose exec lingo bash run-platform client prefix en-zh pro
docker compose exec lingo bash run-platform client batch en-zh data/batch-demo.txt
docker compose exec lingo bash run-platform client history 10
docker compose exec lingo bash run-platform client translate ja '你好，欢迎使用词舟。'
```

在交互客户端输入 `/help` 查看命令。`/mode zh-en` 切换方向，`/prefix pro` 查看联想结果，`/export 文件名` 导出查询历史。Docker 中可将导出文件写入 `.state/`，再用 `docker compose cp lingo:/app/.state/文件名 .` 下载到宿主机。

管理员可以在终端添加、更新或删除词条。先设置口令，再重启服务使其生效。

```bash
docker compose exec lingo bash run-platform setup
docker compose restart lingo
docker compose up -d --wait
docker compose exec lingo bash run-platform client
```

进入交互客户端后用 `/login` 登录，然后使用 `/put` 或 `/delete`。管理员权限随当前 TCP 连接关闭而结束。

## 架构

```mermaid
flowchart LR
    desktop["Windows 桌面窗口"] -->|"WebView2 · 本机 HTTP"| gateway["Python Web 网关"]
    browser["浏览器"] -->|"HTTP / JSON"| gateway["Python Web 网关"]
    shell["Bash 客户端"] -->|"本机 TCP"| server["C17 词典服务"]
    gateway -->|"本机 TCP · UTF-8 文本帧"| server
    gateway -->|"提取正文 / OCR"| extract["Poppler · antiword · Tesseract"]
    server -->|"词条与历史"| db[("SQLite")]
    server -->|"HTTPS 翻译请求"| deepseek["DeepSeek API"]
```

| 位置 | 职责 |
| --- | --- |
| [web/](web/) | 原生 HTML、CSS 和 JavaScript 工作台 |
| [desktop/](desktop/) | Windows 桌面窗口、后端启动和 EXE 发布配置 |
| [web_gateway.py](web_gateway.py) | 静态页面和 HTTP API，转发词典与翻译请求 |
| [documents.py](documents.py) | 文档提取、OCR、源语言识别与 Word 导出 |
| [src/](src/) | POSIX Socket、pthread 并发服务、SQLite 数据层和 DeepSeek 客户端 |
| [client.sh](client.sh) | Bash 交互客户端、批量查词与历史导出 |
| [data/](data/) | 随项目分发的词库数据和复现脚本 |
| [tests/](tests/) | 核心协议、并发、持久化和模拟翻译端到端测试 |

## 本地开发

在 Ubuntu 24.04 或 WSL2 Ubuntu 24.04 中，将仓库克隆到 Linux 文件系统，再安装依赖。

```bash
sudo apt-get update
sudo apt-get install -y build-essential libsqlite3-dev libssl-dev libcurl4-openssl-dev libjson-c-dev \
  ca-certificates python3 poppler-utils antiword python3-langdetect python3-docx \
  tesseract-ocr tesseract-ocr-chi-sim tesseract-ocr-chi-tra tesseract-ocr-jpn \
  tesseract-ocr-kor tesseract-ocr-fra tesseract-ocr-deu tesseract-ocr-spa \
  tesseract-ocr-rus tesseract-ocr-ara
make test
bash run-platform serve
```

再开一个终端，在同一项目目录执行 `bash run-platform web`，然后打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)。若修改 TCP 端口，需要给服务端、网关和客户端设置同一个 `LINGO_PORT`。本地版数据保存在项目目录下的 `.state/`。可用 `bash run-platform ai-setup` 配置 DeepSeek，也可由进程环境提供 `DEEPSEEK_API_KEY`。

`make test` 使用临时数据库和端口，覆盖四向查词、权限、并发历史、词库升级与 TCP 分帧。翻译测试使用本地模拟服务，无需配置真实 Key。

### 常见问题

| 现象 | 处理方式 |
| --- | --- |
| Docker 无法从 Amazon ECR Public 拉取 Ubuntu 24.04 | 可在本地 `.env` 中设置 `LINGO_BASE_IMAGE=ubuntu:24.04`，从 Docker Hub 构建 |
| 网页打不开或显示服务未连接 | 使用 `docker compose ps` 和 `docker compose logs lingo` 确认服务已启动，按实际设置的端口访问 |
| DeepSeek 显示待配置 | 执行 `ai-setup`，然后在网页的 DeepSeek 对话框内点击「检查配置」 |
| Key 已检测到，翻译仍报错 | 根据界面提示检查 DeepSeek 账户余额、模型、网络或请求频率 |
| 扫描 PDF 的文字不完整 | 核对扫描清晰度和 OCR 支持的语种，必要时拆分 PDF，并在提交前校对正文 |

## 词库来源

汉英数据来自 **CC-CEDICT**，沿用 CC BY-SA 4.0。英汉数据来自 **FreeDict+WikDict**，沿用 CC BY-SA 3.0。数据版本、完整署名、授权和生成方式见 [开放词库说明](data/OPEN-LEXICON.md)。
