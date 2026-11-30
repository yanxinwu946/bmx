# BMX 扩展 · 搭配本机库的浏览器插件方案

> 目标：浏览器里装一个小扩展，和本地 `bmx.db` 配对，实现「把当前浏览器书签收进库」以及「在浏览器里直接搜库、把库里的分组导回浏览器」。
> 约束：现代、轻量、高效；沿用 bmx 的取向——单文件后端、无构建步骤、纯本地、零外网上报。

## 1. 为什么用扩展，而不是继续读书签文件

现有 `import --browser all` 直接解析各浏览器书签文件，优点是零安装，缺点也很明确：

| 维度 | 读文件（现状） | 扩展（新增） |
|---|---|---|
| 粒度 | 只能全量快照 | 可增量（`onCreated / onChanged / onRemoved`） |
| 方向 | 只读，不能回写 | 可经 `chrome.bookmarks` 安全写回，无需改文件 |
| 跨平台 | 每个浏览器路径、格式各一套 | 同一套 API，Chromium 系与 Firefox 通用 |
| 触发 | 手动跑命令 | 点一下、或后台自动 |

结论：**扩展开辟「实时、可回写」这条通道，读文件保留为未装扩展时的兜底**，两条路都走同一套入库逻辑。

## 2. 架构

```
浏览器（扩展）  ──HTTP/JSON──▶  本机 bmx 服务 (127.0.0.1:18765)  ──▶  data/bmx.db
   · 读 chrome.bookmarks 树                                        · 复用现有 upsert / FTS / 分组
   · 写回 chrome.bookmarks.create
```

- **本地**：在现有 `Handler` 上新增 `/api/ext/*` 路由、`OPTIONS` 预检、Token 校验、CORS 白名单。入库复用 `import_any` / upsert，幂等规则不变。
- **扩展**：MV3，纯原生 JS、无构建、无框架；只申请 `bookmarks`、`storage`、`alarms`，外加 `http://127.0.0.1/*` 这一条宿主权限。不申请 `tabs / history / <all_urls>`。

## 3. 通信方案：本机 HTTP + Token（而不是 Native Messaging）

| 方案 | 安装成本 | 安全边界 | 结论 |
|---|---|---|---|
| 本机 HTTP + Token | 零注册，服务本来就在跑 | 仅 127.0.0.1 可达 + Token 校验 + Origin 白名单 | **采用** |
| Native Messaging | 要把 host manifest 注册进浏览器/注册表，多一层安装 | 不占端口，但调试麻烦 | 备选，暂不做 |

## 4. 协议（JSON over HTTP，批量 500 条/请求）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/ext/ping` | 握手：返回 `{ok, version, name}` |
| POST | `/api/ext/import` | 接收书签树分片 `{root:{title,children:[{title,url,dateAdded,children}]}}`，返回 `{added, merged, new_folders}` |
| GET | `/api/ext/summary` | `{total, folders, last_import_at, db_size}`，给扩展显示状态 |
| POST | `/api/ext/push` | `{scope:"group"\|"folder", id/path, mode:"merge"}` → 返回标准书签树，供扩展写回 |
| 复用 | `/api/search`、`/api/folders`、`/api/bookmark-update`、`/api/folder-op` | 扩展内检索与管理 |

鉴权：请求头 `X-BMX-Token`；Token 在 `data/token` 生成（32 字节随机，权限 600），本地 UI 设置页展示与重置。比较用常量时间。

CORS：仅回显 `chrome-extension://*` 与 `http://127.0.0.1:<port>` 的 Origin，`OPTIONS` 返回 204 并允许 `X-BMX-Token, Content-Type`。

## 5. 扩展结构（约 8 个文件，全部可读源码）

```
extension/
├── manifest.json          # MV3，最小权限
├── popup.html / popup.js / popup.css   # 320×480，连接状态 + 一键导入 + 搜索
├── options.html / options.js           # 服务器地址、Token、自动同步开关、导入范围
├── background.js          # 事件监听、去抖队列、定时同步、Token 注入
└── icons/ 16/32/48/128
```

无打包、无 node_modules，`chrome://extensions` 加载已解压目录即可。

## 6. 关键流程

1. **配对**：本地 UI「设置 → 浏览器扩展」显示地址与 Token → 扩展选项页粘贴 → `ping` 通过。
2. **首次全量导入**：`chrome.bookmarks.getTree()` → 过滤分隔线（复用现有识别规则）→ 分批 POST → 进度条与结果统计。
3. **增量同步**（可选开关）：书签增删改事件进内存队列，3 秒去抖后批量推送；`Removed` 默认不联动删库。
4. **回写**：本地选分组 → 扩展取树 → 先 `chrome.bookmarks.create` 建目录，再逐条建书签并 `search({url})` 判重，限速写入。
5. **浏览器内检索**：popup 输入关键词 → `/api/search` → 列表 → 点开用 `chrome.tabs.create`，不申请 tabs 权限也能开新页。
6. **未分类收口**：入库时目录路径先做根名归一（`书签栏` / `Bookmarks bar` → `收藏夹栏`）；归宿只剩根名一条的（书签直接放在收藏夹栏上）自动补一级「待分类」，即 `收藏夹栏 / 待分类`。全量导入与增量同步走同一个入库函数，规则只此一处；搜索里的 `folder:收藏夹栏` 仍代表整个根，不受影响。

## 7. 幂等、冲突与性能

- **幂等**：沿用 `url_key`（host 小写去 www、去尾斜杠、剥跟踪参数）作为唯一键，重复导入只累加 `seen_count`，不产生新行。
- **冲突**：标题以库为准（延续现有规则）；浏览器删除不回删库、库里删除不回删浏览器，两个方向各自独立开关。
- **性能**：4.3 万条约 86 批 × 500；服务端现有 upsert 约 20 秒量级，扩展侧 `getTree` 一次几十毫秒。回写是逐条 API，约 1–3 ms/条，只在用户显式导出分组时触发。

## 8. 安全

- 服务只监听 `127.0.0.1`；Token 校验 + Origin 白名单，其他网页即使同机也读不到。
- 扩展无任何外网请求、无埋点、无遥测；`host_permissions` 只有本机回环地址。
- 回写通过浏览器官方 API，不碰书签文件；读文件通道依旧只读。

## 9. 里程碑

| 阶段 | 内容 | 改动量 |
|---|---|---|
| M1 | 本地：`/api/ext/*` + Token + CORS + `data/token` | 后端约 100 行 |
| M2 | 扩展骨架 + 配对 + 一键全量导入 | 8 个文件 |
| M3 | 浏览器内检索 / 打开 / 快速收藏当前页 | popup 扩展 |
| M4 | 增量同步（事件 + 去抖 + 定时） | background |
| M5 | 回写分组/目录到浏览器 | push + 写入限速 |

M1–M2 就是可用的最小闭环：装扩展、配对、点一下把浏览器书签全收进库。

## 10. 前端重构：按现行 MV3 规范重写（Preact）

最初是手写 DOM + 裸 CSS，逻辑能跑但不好维护。后来把**面板与设置页**这两块重写成组件化实现，后端与 `web/` 页面不动，风格仍是「现代、轻量、高效」。

**技术形态**：Preact 11 + `@preact/preset-vite`（放进 WXT 的 `vite` 配置；`@wxt-dev/module-preact` 在 npm 上不存在）。产物从 62 KB 涨到约 112 KB，主要是 Preact 运行时 + 组件拆分 + CSS 令牌。

**manifest 规范化**

| 项 | 现状 |
| --- | --- |
| 版本 / 最低浏览器 | `0.1.0` / `minimum_chrome_version: 116`（`commands._execute_action` 要用到） |
| 国际化 | `default_locale: zh_CN`，`name` / `description` / 动作标题走 `__MSG_*`，`public/_locales/{zh_CN,en}` |
| 权限 | 仍然只有 `bookmarks` + `storage` |
| host 权限 | 只留 `http://127.0.0.1/*`、`http://localhost/*`；`optional_host_permissions: ['http://*/*','https://*/*']` 供「服务不在本机」时按需申请 |
| 图标 | `action.default_icon` 补齐 16/32/48/128 |
| 入口 | `options_ui.open_in_tab: true`；`commands._execute_action` 绑 `Ctrl+Shift+B`（mac `Command+Shift+B`） |

**代码分层**

- `lib/config.ts`：`storage.defineItem('local:bmx:cfg')`，读取时统一补默认值、trim、去尾斜杠；写入先读再合并。
- `lib/job.ts`：任务状态类型 + `isStale()`（running 超 2 分钟视为被回收的僵尸任务）。
- `lib/messaging.ts`：`@webext-core/messaging` 的 `defineExtensionMessaging`，协议 `startImport` / `startDelete` / `getJob` / `clearJob` / `openOptions` 全部带类型。
- `lib/host.ts`：地址归一化、本机判定、`originPattern()`、`hasHostAccess()` / `ensureHostAccess()`（必须在用户手势内调用）。
- 待同步队列改放 `storage.session` 的 `bmx:pending`：后台被回收也不丢，重启后会补推一次。
- `lib/bookmarks.ts`：读浏览器书签树、算子树规模，供批量删除面板用。
- UI 层：`assets/tokens.css`（浅/深色两套令牌 + `prefers-reduced-motion`）、`assets/base.css`（原子类）、`components/`（Icon / Pill / EmptyState / JobCard / SearchBox / HitList / FolderPanel），两个 `App.tsx` 只负责状态机与编排。

**交互细节**：搜索 260 ms 防抖 + 序号丢弃过期响应；面板固定 480px 高，结果变化不跳动；`↑` `↓` 选中、`Enter` 打开、`Esc` 清空或关面板；任务完成 12 秒后自动收起进度卡；设置页以初始快照算「有改动」，保存时先归一化地址、再按需申请 host 权限、最后落盘并 ping。

**验证**：`tsc --noEmit` 零错误；构建约 114 KB；在 Chromium 无头 + CDP 里跑通 Preact 渲染、配对、导入（新增 1 / 合并 1）、检索（0.5 ms）、批量删除（父目录覆盖子目录、待分类）、增量同步（新书签 4 秒落库）、设置页测试连接。

## 11. 只读扩展：去掉回写，换成批量删浏览器文件夹

实际用法是「库是总仓、浏览器只留工作集」：回写会在浏览器里再造一份镜像，既要按 URL 判重，又要防库与浏览器互相灌，维护成本高，收益低。最终把方向收窄：

| 变化 | 说明 |
| --- | --- |
| 去掉回写 | 删除 popup 的「回写到浏览器」、`PushPanel`、`startPush` 消息、`/api/ext/push` 与 `ext_push()`；分组进浏览器改回网页端「导出分组书签」得到 HTML，再手动导入 |
| 扩展保持只读 | 导入与检索照旧；不再调用 `bookmarks.create`，旧版留下的「其他书签 / bmx」子树在导入和增量同步里继续跳过，避免重复 |
| 新增批量删除 | popup 第二个动作改为「批量删文件夹」：`lib/bookmarks.ts` 遍历 `getTree()` 算出每个文件夹的子图书签数与层级，`FolderPanel` 勾选、筛选（一次最多渲染 200 行）、父目录覆盖子目录；二次确认后经 `startDelete` 让后台逐棵 `removeTree`，任务卡显示「删掉 N 个文件夹 · M 条书签」 |
| 待分类按根拆开 | 每个根容器（Chrome 收藏夹栏 / 其他收藏夹 / 移动端，Firefox 书签菜单 / 收藏夹栏 / 其他收藏夹 / 移动端）上直接挂着、没归文件夹的书签，各占一行虚拟项，如「收藏夹栏 · 待分类」「其他收藏夹 · 待分类」（id `loose:<根 id>`），显示条数、可单独勾选；删除时按 bookmark id 逐条 `remove`，不造真实文件夹 |
| 一键清空 | 面板右上角「一键清空」：不依赖当前筛选，直接选中全部顶层文件夹与全部待分类项，确认文案给出总文件夹数 / 书签数；后台按同一套 `startDelete` 删除，只保留浏览器根容器 |
| 安全边界 | 浏览器根容器一律不可选（Chrome id 1/2/3，Firefox `menu________` / `toolbar_____` / `unfiled_____` / `mobile______`，以及任何直接挂在树根下的容器）；删除只动浏览器副本，库不受影响；删除不需要本机服务在线 |

**验证**：`tsc --noEmit` 零错误，Chrome / Firefox 双包构建通过。Chromium 无头 + CDP：书签栏 2 条散书签、其他书签 1 条散书签、两棵含子目录的测试文件夹；面板出现「收藏夹栏 · 待分类 2 条」「其他收藏夹 · 待分类 1 条」，只清收藏夹栏那行后其他散书签与文件夹都还在；再点「一键清空」，确认文案「3 个文件夹、4 条书签」，任务卡「删掉 3 个文件夹 · 4 条书签」，`getTree` 只剩两个空根容器。Firefox 145（Iceweasel 便携版）+ geckodriver 临时装载实测：同样的两行待分类正确出现，根容器没有被列入可删项；一键清空确认「4 个文件夹、8 条书签」，任务卡一致，四个根容器全部清空。

