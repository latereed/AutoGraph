# AutoGraph 科研绘图工作台

AutoGraph 根据论文 PDF、Python 代码仓库、用户草图和参考图，生成带证据追踪的科研方法图。最终结果是自包含 HTML，并同时导出 SVG、draw.io 和 Figure IR。网页端可以直接在当前 HTML 图上拖动、缩放、修改文字、增加或删除组件。


## 1. 系统要求

- Windows 10/11（启动脚本为 PowerShell；后端和前端源码也可在 macOS/Linux 手动启动）
- Python 3.11 或更高版本
- Node.js 20 或更高版本，附带 npm
- Google Chrome 或 Microsoft Edge，用于 HTML 截图反馈循环
- 能处理文本和图片输入的 OpenAI 或 OpenAI 兼容 API

推荐模型职责：

- Planner、视觉分析、HTML Drawer：`gpt-5.6-sol`
- 构图草图：`gpt-image-2`

API 网关必须支持所选模型、图片输入以及对应 API 模式。仅仅接受 OpenAI 格式并不代表它支持所有模型。

## 2. 安装

在 PowerShell 中进入本目录：

```powershell
Set-Location path\to\package
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\setup.ps1
```

脚本会创建 `.venv`、安装后端依赖，并通过 `npm ci` 安装锁定版本的前端依赖。

也可以手动安装：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
Set-Location apps\web
npm ci
```

## 3. 配置 API

首次执行 `setup.ps1` 会根据 `.env.example` 创建 `.env`。编辑 `.env`：

```dotenv
OPENAI_API_KEY=your-api-key
OPENAI_BASE_URL=https://api.openai.com/v1
AUTOGRAF_OPENAI_MODEL=gpt-5.6-sol
AUTOGRAF_OPENAI_DRAWER_MODEL=gpt-5.6-sol
AUTOGRAF_OPENAI_IMAGE_MODEL=gpt-image-2
AUTOGRAF_OPENAI_API_MODE=responses
AUTOGRAF_OPENAI_DRAWER_API_MODE=responses
```

使用 OpenAI 兼容网关时，将 `OPENAI_BASE_URL` 改成网关的 `/v1` 地址。如果网关不支持 Structured Outputs，可把两个 API mode 改成：

```dotenv
AUTOGRAF_OPENAI_API_MODE=json
AUTOGRAF_OPENAI_DRAWER_API_MODE=json
```

不要把 `.env` 发给别人或提交到 Git。API Key 只通过进程环境读取，不会写入项目产物。

## 4. 启动

打开第一个 PowerShell 窗口：

```powershell
Set-Location path\to\package
.\start-backend.ps1
```

后端地址：<http://127.0.0.1:8000>  
API 文档：<http://127.0.0.1:8000/docs>

打开第二个 PowerShell 窗口：

```powershell
Set-Location path\to\package
.\start-frontend.ps1
```

浏览器打开：<http://127.0.0.1:3000>

两个窗口都需要保持运行。按 `Ctrl+C` 停止对应服务。

## 5. 准备输入

### 代码仓库

上传 ZIP 文件。解压后应直接包含项目目录和 Python 源码。系统使用 AST 提取模块、类、函数、调用关系、入口点和代码行证据。

### 论文

上传可复制文本的 PDF。扫描版 PDF 目前不会自动 OCR。系统保留页码、章节和原文片段，用于证据回溯。

### 用户草图（可选）

支持 PNG、JPEG、WebP。用户草图是硬布局约束：面板数量、相对位置、阅读顺序、分组、信息密度以及文字和图标的排列应尽量保持。

### 参考图（可选）

将多张 PNG、JPEG 或 WebP 放进 ZIP 后上传。参考图是软约束，用于学习信息密度、视觉层级、分组、面板比例、配色和文字/图标组合，不会把参考图中的科学事实复制到结果里。为控制请求大小，每次规划最多使用四张参考图。

## 6. 生成一张图

1. 在左侧创建项目。
2. 上传代码仓库 ZIP。
3. 按需上传论文、用户草图和参考图 ZIP。
4. Planner 选择 `AI required`。
5. Visual draft 选择 `AI sketch`，模型使用 `gpt-image-2`。
6. Final drawer 选择 `AI HTML`，模型使用 `Sol`。
7. 网关兼容性较弱时，Planner API 和 Drawer API 选择 `JSON compatibility`。
8. 点击 Generate，等待状态变为 Completed。

复杂项目可能需要数分钟。Planner 默认单次超时 420 秒，并在可重试网络错误后重试一次。

## 7. 工作流程

```text
PDF 文本切分 + Python AST 分析
                |
                v
Paper Map + Repository Map
                |
                v
论文/代码语义对齐 + Figure IR
                |
                v
Visual Design IR + 多模态视觉约束
                |
                v
gpt-image-2 构图草图（有用户草图时直接使用用户草图）
                |
                v
Sol 生成自包含 HTML/SVG
                |
                v
浏览器截图 -> Sol 对比草图 -> 修订 HTML（最多两轮）
```

Paper Map 会额外提取作者明确声明的结构，例如“该流程包含五步”。这类声明会约束顶层图形复杂度；代码函数和实现细节应折叠到作者步骤内部，而不是全部扩展为同级方块。

原始用户草图和参考图会直接输入 Planner、视觉约束分析和 Drawer，而不是只压缩成 JSON。

## 8. 主要产物

每个项目存放在：

```text
.autograf-data/workspaces/<项目名称>/
```

其中：

- `inputs/`：上传输入的本地副本
- `runs/<job-id>/`：每次运行及失败现场
- `current/`：当前最新有效产物
- `manifest.json`：阶段指纹、最近运行及缓存状态

常用文件：

- `paper-map.json`：论文方法、作者声明步骤和论文证据
- `repository-map.json`：仓库模块、类、函数和调用关系
- `code-context-selection.json`：送入联合规划的代码上下文
- `figure-ir.json`：与渲染器无关的科学结构、节点、边和证据绑定
- `visual-design.json`：画布、面板、视觉层级和组件设计
- `sketch-layout.json`：从草图与参考图解析出的视觉约束
- `visual-sketch.png`：生成或上传的构图目标
- `figure.html`：最终自包含网页矢量图
- `figure.svg`：SVG 导出
- `figure.drawio`：draw.io 导出
- `drawer-pass-*.html/png`：截图反馈的各轮中间结果
- `drawer-review.json`：截图反馈执行报告

输入或设置没有变化时，系统会复用匹配的阶段产物。失败后再次生成，不需要无条件重做所有步骤。

## 9. 编辑与版本

最终 AI HTML 图点击 `Edit HTML` 后，会在基于 Moveable、Selecto 和 SVG.js 的
自由画布编辑器中直接编辑当前 HTML：

- 单击或框选组件，按住 Shift 多选
- 自由拖动组件，拖动控制点调整尺寸
- 双击修改文字
- 选择、移动或删除 SVG 箭头
- Delete 或垃圾桶删除选中对象
- Undo 撤销
- Save 保存为新版本

这里编辑的是独立的完整 HTML 文档，不依赖 Figure IR 节点、证据映射或
`data-component-id`。保存时只产生新的 `figure.html` 版本；原 Figure IR、证据、
SVG、draw.io 和视觉规划产物保持不变。恢复旧版本时也会恢复该版本真实保存的
HTML，而不会根据 Figure IR 重新绘制。

## 10. 常见错误

### `APITimeoutError: Request timed out`

网关在限制时间内没有完成 Planner 请求。先重试；系统会复用已保存的中间产物。仍然超时时，可增加：

```dotenv
AUTOGRAF_OPENAI_PLANNING_TIMEOUT=600
AUTOGRAF_OPENAI_PLANNING_MAX_RETRIES=2
```

同时减少参考图数量，或检查网关是否支持多图输入。

### `404 ... no available provider`

API Key 所在网关分组没有配置当前模型。需要在网关后台为该 Key 的分组启用模型，或改用该分组已有的模型。

### `502`、`503`、`APIConnectionError`

通常是网关上游故障、DNS、代理或网络连接问题。检查 `OPENAI_BASE_URL`，访问 `/health` 确认本地后端正常，再重试生成。

### 前端无法连接

确认两个服务都在运行：

- <http://127.0.0.1:8000/health> 应返回 `{"status":"ok"}`
- <http://127.0.0.1:3000> 应显示工作台

### 截图反馈没有执行

确认机器安装了 Chrome 或 Edge。截图失败不会破坏首次生成的有效 HTML，原因会记录在 `drawer-review.json`。