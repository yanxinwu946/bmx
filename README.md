# bmx — 浏览器书签的总库

书签攒到几万条，浏览器就开始卡：启动慢、书签栏翻不动、搜索框里搜不准。bmx 把这些书签从浏览器里搬出来，收进一个**本地、可搜索、可批量管理**的库：浏览器只留当下要用的那一小撮，其余都在库里，需要时按用途再导回去。

人用网页界面管理，AI 通过 MCP 检索；不联网抓取页面、不调大模型、不改动浏览器的原始文件。

![界面截图](docs/screenshot.png)

## 我的用法

**1. 一次性搬空浏览器**

几万条书签全部导进库里，然后把浏览器书签清空。

```bash
python bmx.py import --browser all          # 只读探测本机所有浏览器
python bmx.py import ~/Downloads/bookmarks.html   # 或导入导出的 HTML / 分享的 ZIP
```

`--browser all` 会逐个识别 Edge / Chrome / Brave / Firefox 等，多个配置分别列出，一键导入。导完把书签栏清掉——启动、同步、地址栏搜索立刻恢复，几万条不再压在浏览器里。库是唯一一份，也是能搜到的那一份。

**2. 在库里整理**

目录树看结构、FTS 搜关键词、`/stats` 看分布、批量移动或合并重复目录。整理发生在库里，浏览器不再参与。

**3. 按用途分组，分别导出给不同浏览器**

建「工作」「生活」「资料」几个分组，勾选几个主目录组成一组（父目录自动覆盖子目录，不重复计数），分组行右键导出，或：

```bash
python bmx.py export -g 工作 -o ~/Downloads/work.html
```

工作那组导进办公用的浏览器，生活那组导进日常用的浏览器，资料那组干脆不导、留在库里随搜随用。每个浏览器只装自己那一两千条，互不干扰，也都不卡。

**4. 定期把浏览器的新书签同步回来**

平时在浏览器里随手收藏是免不了的，隔一阵跑一次同一条命令就行：

```bash
python bmx.py import --browser all
```

导入按 URL 幂等：同一个链接不会多出一行，浏览器里挂到新目录的书签会作为一条新归属并进库里原有的目录树下。所以库始终是全集，浏览器始终是精简的工作集。

**几条边界**

- 浏览器里删掉的书签，同步后库里还在——库是全集的存放地，要删请在库里删。
- 在浏览器里改过的标题，同步时不会覆盖库里已有的标题；库里那份以库为准。
- 分组只是筛选视图，删分组不会删书签。

库是总仓，浏览器是工作台。

## 特性

- **AI 帮忙管理**：MCP 接入后，AI 直接在库里检索、查看、改标题与目录；删除、批量移动、新增走同一套本地接口。
- **本地索引**：SQLite + FTS5，中文按二元切分（bigram）建索引，查询与索引用同一套分词；零外部服务、零抓取。
- **导入**：Netscape 书签 HTML、Chromium `Bookmarks` JSON、ZIP 包；按目录名合并，重复导入是幂等的。
- **自动探测浏览器书签**：Edge / Chrome（含 Beta/Dev/Canary）/ Brave / Vivaldi / Chromium / Opera / Firefox，识别到多个配置就分别列出，一键导入。
- **目录树**：多级目录、子树计数、展开状态在刷新后保留；可新建 / 重命名 / 合并 / 解散 / 删除。
- **分组**：勾选几个主目录组成一组，可筛选、可导出。
- **批量操作**：支持书签条目多选移动 / 复制 / 移出目录 / 删除，方便又快捷。
- **导出**：整库、某个目录、某个分组，输出标准 Netscape HTML，可直接导回浏览器。

## 快速开始

需要 Python 3.10+，无第三方依赖。

```bash
python bmx.py serve -p 18765 --open
```

浏览器打开 <http://127.0.0.1:18765/>。Windows 也可以直接双击 `start-ui.cmd`。

首次运行会在 `data/bmx.db` 建库；导入书签：

```bash
python bmx.py import --browser all          # 从本机浏览器只读导入（Windows / Linux）
python bmx.py import ~/Downloads/bookmarks.html
python bmx.py import ~/Downloads/pack.zip
```

## CLI

| 命令 | 说明 |
| --- | --- |
| `import <文件…>` | 导入 HTML / JSON / ZIP，可多个 |
| `import --browser all` | 从本机浏览器只读导入（`edge` / `chrome` / `brave` / `firefox` …，Windows / Linux） |
| `search <关键词> [-n N] [--folder P] [--site H] [--json]` | 检索，支持 `folder:` / `site:` / `source:` / `#目录` 语法与 `OR` |
| `folders [前缀] [-n N]` | 查看目录树与子树计数 |
| `stats` | 概览：条数、站点、目录、热门站点、来源 |
| `folders-fix [--dry-run]` | 修复目录树（合并重复目录、补齐父级、清理空目录） |
| `export [目录] [-g 分组] [-o 文件]` | 导出为书签 HTML |
| `groups` | 查看分组 |
| `serve [-p 端口] [--open]` | 启动本地网页 UI（单实例，端口占用会提示） |
| `mcp` | 以 MCP server 方式运行（stdio） |
| `open <id>` | 在浏览器打开某条书签 |

## 网页界面

左栏是范围（全部 / 分组 / 目录树），中间是列表，右栏是详情。常用操作：

- 右侧详情「编辑」：维护标题、网址、目录与描述，保存后列表、目录树与检索同步刷新；AI 经 MCP `update_bookmark` 同源修改。
- 目录行右键：筛选 / 新建子目录 / 重命名 / **移动到目录** / 合并 / 解散 / 删除 / 加入分组 / 导出。
- 分组行右键：编辑分组（改名 + 勾选目录）/ 导出分组书签 / 删除；左键仍是筛选。
- 顶栏图表按钮进统计页，那里点站点 / 目录 / 来源可直接跳回筛选好的列表。
- 列表行右键：打开 / 复制链接 / 移动 / 复制 / 只看同站 / 删除。
- 批量模式：勾选后移动、复制、移出当前目录、删除、导出。
- **移动两种方式**：把书签行（或勾选的整批）直接拖到左栏目录树上松手；拖目录行还能给目录换父级，拖到树下方「放到最外层」即脱离上级。也可以右键「移动到…」，弹层里点右侧 ▾ 从全部目录中用下拉挑选（可继续输入关键字过滤），手输新路径则自动创建。

`/api/*` 是同一套 JSON 接口，`GET /api/stats`、`/api/overview`、`/api/search`、`/api/folders`（支持 `q=` 搜目录、`all=1` 连空目录一起列）、`/api/groups`、`/api/browsers`，`POST /api/import-browser`、`/api/batch`、`/api/folder-op` 等，方便脚本调用。

## 浏览器扩展

`extension/` 是配套的浏览器扩展「bmx 书签助手」（WXT + Preact + Manifest V3，约 113 KB），装在自己常用的浏览器里，只做三件事：

- **导入**：把当前浏览器（含登录账号同步下来的）全部书签按目录收进本机库，增量哈希去重，重复导入只更新不翻倍；收藏夹栏根上没分目录的书签自动归入「收藏夹栏 / 待分类」，库里不留无归属条目。
- **检索**：扩展面板里直接搜本机库，命中 1 ms 级，点一下就在浏览器里打开；库比浏览器自带搜索好用得多（支持 `folder:` / `site:` / 多词）。
- **批量删文件夹**：勾选浏览器里的任意书签文件夹，连同子目录整棵删除，删前二次确认；收藏夹栏 / 其他收藏夹 / 书签菜单 / 移动端等每个根上没归文件夹的书签分别列成一行「收藏夹栏 · 待分类」这样的待分类项，可单独清。「一键清空」会删掉浏览器里的全部书签和文件夹，只留根容器。只删浏览器里的副本，库里的书签不受影响。扩展不往浏览器写书签，分组仍由网页端导出 HTML 再导入。

装上之后，浏览器里新加 / 改名的书签会在 4 秒后自动同步进库（可在设置里关掉）。

对接方式是基于 `127.0.0.1` 的本机 HTTP + 配对令牌，不用 Native Messaging，也不用装任何中继：

```bash
python bmx.py serve -p 18765        # 1. 起服务
python bmx.py token                # 2. 取配对令牌（也可在网页「设置 → 浏览器扩展」一键复制）
```

然后浏览器加载已解压的扩展（`chrome://extensions` → 打开开发者模式 → 加载已解压的扩展 → 选 `extension/.output/chrome-mv3`），把地址和令牌填进扩展设置即可。`Ctrl+Shift+B` 可随时唤起搜索面板。详见 [extension/README.md](extension/README.md)。

后端为此新增 `/api/ext/*` 一组接口：`info` / `ping` / `summary` / `folders` / `groups` / `import`，带 `X-BMX-Token` 校验，CORS 只放行 `chrome-extension://`、`moz-extension://` 与本机来源。批量删除只走浏览器的 `bookmarks` API，不经过 bmx 服务。

## 接 MCP

`mcp` 用 stdio 通信，把命令填进客户端的 MCP 配置即可。网页「设置 → AI 接入（MCP）」直接复制完整配置 JSON（含本机 python 路径与 cwd），无需手写：

```json
{
  "mcpServers": {
    "bmx": { "command": "python", "args": ["E:/CODE/bmx/bmx.py", "mcp"] }
  }
}
```

## 性能

在本机约 4.4 万条书签 / 6,400 个目录 / 83 MB 的库上实测：

| 场景 | 耗时 |
| --- | --- |
| `stats` 概览 | ~10 ms（首次约 40 ms） |
| 小目录筛选（20 条） | ~10 ms |
| FTS 关键词 | 1–2 ms |
| 目录树首屏 | ~5 ms（缓存命中） |
| 导入 4.3 万条 HTML | ~20 s（纯 Python 分词 + 逐条 upsert） |

做法就三条：`(is_sep, host)` / `(is_sep, source)` 覆盖索引让 `stats` 的全表聚合变成索引扫描；目录筛选按子树规模在 `EXISTS` 与 `IN` 之间切换；`stats` 与目录树走进程内短缓存，任何写操作立即失效。

## 结构

```
bmx.py              # 入口：CLI + Web 服务 + MCP，按功能分节
schema.sql          # 表结构（唯一来源，启动时加载）
web/index.html      # 页面骨架
web/app.css         # 样式
web/app.js          # 前端逻辑（状态、目录树、分组、批量、刷新）
extension/          # 浏览器扩展（WXT + MV3，构建产物在 extension/.output）
tests/              # pytest：文本处理、导入导出、目录操作、分组、HTTP 接口、浏览器探测
data/bmx.db         # 本地库（不入库）
```

设计上刻意保持“薄”：单进程 stdlib HTTP、单文件后端、没有前后端构建步骤；能借的成熟轮子（SQLite FTS5、Netscape/Chromium 解析、MCP）都直接借。

## 开发

```bash
pip install -e ".[dev]"
pytest -q          # 45 个用例
ruff check .
```

## 数据与隐私

- 所有数据在 `data/bmx.db`，只有本机可以访问 `127.0.0.1`。
- 导入与浏览器探测都是只读；bmx 不会写回浏览器的书签文件。扩展的批量删除走浏览器官方 API，只删浏览器里的文件夹，库文件不动。
- 浏览器扩展只和本机服务通信：令牌存在 `data/ext-token`（权限 600），请求必须带 `X-BMX-Token`；服务只对扩展来源放行 CORS，网页面读不到令牌也调不动接口。
- `data/` 已在 `.gitignore` 里，库文件不会被提交。

## License

MIT
