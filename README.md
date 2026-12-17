# CiteBase

**用自己的文档回答问题。**

CiteBase 把 PDF 和 Word 文档转换成可检索的文本块。每次提问时，它从文档中挑选与当前问题最相关的片段，再把这些片段交给你配置的模型生成回答。你可以用网页连续提问，也可以通过命令行或 API 调用。

[界面预览](#界面预览) · [快速开始](#快速开始) · [命令行问答](#命令行问答) · [API](#api)

## 界面预览

![CiteBase 网页工作台，左侧为知识库文件列表，右侧显示示例问答](front/readme-workspace.png)

工作台将文件列表和对话放在同一页。上图展示前端内置的差旅报销示例。

<details>
<summary>查看示例引用和文档摘录</summary>

![点击示例回答中的引用后，界面弹出文档摘录](front/readme-reference.png)

示例回答中的引用可以点击。当前的文件列表和引用预览使用内置演示数据，实际问答使用后端索引中的文档。

</details>

## 快速开始

准备 Python 3.12+、uv、Node.js 20.9+ 和 npm。以下命令在项目根目录运行。

### 1. 配置模型服务

首次配置时，从模板创建 `.env`。

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

| 环境变量 | 用途 |
| --- | --- |
| `SILICONFLOW_API_KEY` | 默认向量服务的密钥。使用 [Hugging Face 本地向量模型](#hugging-face-本地向量模型) 时可省略 |
| `OPENROUTER_API_KEY` | 通过 OpenRouter 对检索结果重排序 |
| `LLM_BASE_URL` | 回答模型的 OpenAI 兼容 API 前缀，例如 `https://example.com/v1` |
| `LLM_API_KEY`、`LLM_MODEL` | 回答模型的 API 密钥和模型名称 |

如果已有 `.env`，直接补齐对应配置。程序会在 `LLM_BASE_URL` 后拼接 `/chat/completions`。

### 2. 准备文档

仓库自带 `md_lines.json`，可以直接用它试跑。要让网页问答使用自己的文档，运行对应的转换命令。

在项目根目录运行以下命令，将 PDF 或 Word 文档转换为检索脚本可直接读取的 UTF-8 字符串数组。

```powershell
uv run python -m document_parser "论文.pdf"
uv run python -m document_parser "论文.docx" --max-chars 800
```

默认写入当前目录的 `md_lines.json`，并替换同名文件。PDF 按页内空行分段，Word 按正文顺序读取段落和表格行。每块默认最多 500 个字符。扫描版 PDF 需先做 OCR，旧版 `.doc` 需先另存为 `.docx`。

Python 代码可用 `from document_parser import parse_document, write_md_lines`。调用 `parse_document(path)` 返回文本块，调用 `write_md_lines(path, output)` 写入 JSON。

### 3. 启动后端并初始化索引

```powershell
uv run fastapi dev backend/main.py
```

保持后端运行，在另一个终端初始化索引。以后替换 `md_lines.json` 时重新执行这条命令。

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/initialize
```

### 4. 打开网页

```powershell
npm --prefix front ci
npm --prefix front run dev
```

打开 [localhost:3000](http://localhost:3000)，点击「新建对话」，输入你想向文档提出的问题。前端默认连接 `http://127.0.0.1:8000`，可以在启动前设置 `CITEBASE_API_URL` 指向其他后端地址。

## 命令行问答

默认读取项目根目录的 `md_lines.json`，也可用 `--source` 直接传入 PDF、DOCX 或文本块 JSON。直接运行可逐轮输入问题，也可在命令里提出单个问题。`--model` 可覆盖 `LLM_MODEL`。

```powershell
uv run python main.py
uv run python main.py "这篇论文的主要结论是什么？" --source "论文.pdf" --min-similarity 0.5
```

每轮独立计算当前问题与文档块的余弦相似度。达到阈值的块进入重排序，再将排名前三的片段交给回答模型。达标片段不足三条时使用全部达标片段，无达标片段时直接提示证据不足。默认阈值为 `0.4`，可用 `--min-similarity` 调整。

`client.py` 的每个 `User` 实例各自保存角色、背景和对话历史，并复用 `backend/documents.py` 中的问答实现。可以用 `--role` 和 `--context` 配置命令行会话，也可以从 Python 创建用户。

```python
from client import User
from backend.documents import DocumentService

user = User(DocumentService("论文.pdf"), role="学术研究助理", context="我关注实证结果")
print(user.ask("论文的主要实证结论是什么？"))
```

## API

后端启动后，可以在 [Swagger UI](http://127.0.0.1:8000/docs) 调试以下接口。

| 接口 | 请求体 | 返回值 |
| --- | --- | --- |
| `POST /initialize` | 无 | 向量模型 `model`、文本块数量 `chunk_count`、是否复用已有索引 `reused` |
| `POST /sessions` | `{}`，可选 `role` 和 `context` | `session_id` |
| `POST /sessions/{session_id}/questions` | `{"question":"论文的主要结论是什么？"}` | `question`、`answer` |
| `GET /sessions/{session_id}/history` | 无 | `session_id`、按顺序排列的 `history` |

首次提问前执行 `POST /initialize`。它用配置的向量模型（默认 SiliconFlow 的 `BAAI/bge-m3`）分批生成全量向量，保存到 `backend/document_index.json`。索引可跨服务重启使用。更新 `md_lines.json` 后重新执行初始化。

提问时只向量化当前问题，和本地文档向量计算余弦相似度。达到 `0.4` 的候选中最多取前 20 段重排序，再取排名前三的片段生成回答。

连续提问时复用同一个 `session_id`。每个会话的历史独立保存在服务进程内存中，服务重启后清空。需要保留会话时使用单个 Uvicorn worker。

## Hugging Face 本地向量模型

安装可选依赖（远程模式无需安装）：

```sh
uv sync --extra local
```

在 `.env` 中配置兼容 Sentence Transformers 的本地模型目录，或已经缓存的 Hugging Face 模型 ID：

```dotenv
EMBEDDING_PROVIDER=huggingface
EMBEDDING_MODEL=/absolute/path/to/bge-m3
EMBEDDING_DEVICE=cpu
EMBEDDING_LOCAL_FILES_ONLY=true
```

也可以使用 `EMBEDDING_MODEL=BAAI/bge-m3`。首次下载时将 `EMBEDDING_LOCAL_FILES_ONLY=false`，下载完成后改回 `true` 即可离线加载；向量计算始终在本机执行。`EMBEDDING_DEVICE` 可设置为 `cuda` 或 `mps`，需安装对应设备支持的 PyTorch 并有足够内存。`EMBEDDING_REVISION` 可指定 Hugging Face commit SHA，固定模型版本。仅支持无需远程代码的 Sentence Transformers 模型。

命令行使用 `uv run --extra local python main.py`，服务端使用 `uv run --extra local fastapi dev backend/main.py`。本地模式不需要 `SILICONFLOW_API_KEY`；重排序和回答仍使用原来的远程服务，需要对应密钥。

服务端切换提供方、模型或版本后，重启服务并重新调用 `POST /initialize`。索引记录提供方、模型和版本，配置不匹配时会重新构建，旧的默认 SiliconFlow 索引仍可使用。替换同一路径中的模型文件时，应删除 `backend/document_index.json` 再初始化。进程内缓存并复用模型，修改模型文件后也需重启进程。

开发验证：`uv run python -m unittest discover -s tests -v`（使用模拟模型，无需下载权重）。

## 后端代码结构

`backend/main.py` 直接管理 FastAPI 会话、角色、背景和对话历史，并调用同包的 `backend/documents.py` 完成文档载入、索引构建、向量检索、重排序及回答生成。后端不再依赖根目录的 `client.py` 或 `router.py`。

命令行入口 `main.py` 和 Python 会话类 `client.User` 复用后端的 `DocumentService`；`router.py` 仅保留旧 Python 导入方式的兼容入口。HTTP 路径、请求体、返回格式和启动命令保持一致。
