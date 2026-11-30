# bmx 书签助手（浏览器扩展）

给本机 [bmx](../README.md) 书签库配的浏览器扩展。Manifest V3 + [WXT](https://wxt.dev) + [Preact](https://preactjs.com)，构建产物约 113 KB，只做三件事：**把浏览器书签收进库**、**在浏览器里搜库**、**批量删除浏览器里的书签文件夹**。

数据不出本机：默认只和 `127.0.0.1` / `localhost` 上的 bmx 服务说话，没有账号、没有云同步、没有远程请求；把服务放到别的机器上时，地址权限会在设置页点击「保存」的当下向你申请。

## 装之前

1. 起服务（保持开着，导入与检索都靠它）：

   ```bash
   python bmx.py serve -p 18765
   ```

2. 取配对令牌，二者任一：

   ```bash
   python bmx.py token          # 打印令牌；--reset 重新生成
   ```

   或在网页里点「设置 → 浏览器扩展 → 复制配对信息」，一次复制「地址 + 令牌」两行。

## 安装

**用现成产物**：Edge / Chrome 打开 `edge://extensions` 或 `chrome://extensions`，打开「开发人员模式」，点「加载解压缩的扩展」，选 `extension/.output/chrome-mv3` 目录。

**Firefox**：Firefox 正式版不允许直接安装未签名扩展。打开 `about:debugging#/runtime/this-firefox`，点「临时载入附加组件」，选解压后的 `.output/firefox-mv3/manifest.json`。临时载入在浏览器重启后失效；要长期使用需把包提交 AMO 签名后安装。已在 Iceweasel 145 实测可加载。

**自己构建**：

```bash
cd extension
npm install
npm run dev                 # 开发：自动重建 + 自动打开带扩展的浏览器
npm run build               # Chrome 产物：.output/chrome-mv3
npm run zip                 # Chrome 包：.output/bmx-extension-*-chrome.zip
npm run build -- -b firefox # Firefox 产物：.output/firefox-mv3
npm run zip -- -b firefox   # Firefox 包 + AMO 源码包：.output/bmx-extension-*-firefox.zip / *-sources.zip
```

## 首次配对

点扩展图标 → 右上齿轮进设置页，填入：

- **服务地址**：默认 `http://127.0.0.1:18765`，改过端口就改这里；
- **配对令牌**：上面拿到的令牌；
- **书签有增改时自动同步进库**：默认开，关掉就只在点「导入」时同步。

点「测试连接」显示「已连接 · bmx 0.1.x」即通。设置页在标签页里打开，改完点「保存」。

按 `Ctrl+Shift+B`（mac `Command+Shift+B`）也能直接唤起面板，不用去点图标。

## 三个动作

| 动作 | 做什么 | 细节 |
| --- | --- | --- |
| 导入浏览器书签 | 读 `chrome.bookmarks.getTree()`，按目录摊平后分批（400 条/批）发给 `/api/ext/import` | 服务端按 URL 归一化去重（`utm_*`、`ref` 等跟踪参数会先剥掉），最后一批才重建一次 FTS 索引，批次越多也不会反复全量重建；收藏夹栏根上没有分目录的书签落进「收藏夹栏 / 待分类」 |
| 搜索 | 面板里输入即搜 `/api/search`，防抖 260 ms，过期响应按序号丢弃 | 结果行点击直接在浏览器开标签页；`↑` `↓` 选中、`Enter` 打开、`Esc` 清空或关面板；支持 `folder:` / `site:` / 多词，和网页端同一套查询 |
| 批量删文件夹 | 点「批量删文件夹」列出浏览器书签树（带每棵子树的书签条数），勾选后二次确认，整棵 `removeTree` | 父目录勾上后子目录自动变灰、随父目录一起删；可按名称 / 路径筛选，一次最多渲染 200 行；根容器不可选，但每个根（收藏夹栏 / 其他收藏夹 / 书签菜单 / 移动端）上没归文件夹的书签会各占一行「收藏夹栏 · 待分类」这样的待分类项，可单独清；「一键清空」勾选全部顶层文件夹与全部待分类项，确认后清空浏览器书签；只删浏览器里的副本，bmx 库不受影响，也不需要服务在线 |

进度写在 `chrome.storage.local` 的 `bmx:job`，面板里实时显示「新增 / 合并 / 跳过」或「删掉 N 个文件夹 · M 条书签」；任务做完 12 秒后自动收起。后台被浏览器回收导致任务中断时，面板会提示「上次的任务没跑完」，再点一次即可。

分组要装进浏览器时，仍走网页端：分组行右键「导出分组书签」得到标准 HTML，在浏览器书签管理器里导入即可。扩展不再往浏览器写书签。

## 两个约定

- **不改你的书签树**：导入只读；删除只在你勾选并确认之后整棵删，不碰没选中的目录。
- **不会自激**：旧版「回写」留在「其他书签 / bmx」下的子树，导入和增量同步会跳过；想收进库就先在批量删除里把这棵子树删掉，再重新导入。
- 增量同步监听 `bookmarks.onCreated` / `onChanged`，待同步的 id 先进 `chrome.storage.session` 的 `bmx:pending`，4 秒去抖后只推变化的子树；后台被回收再启动会把队列补推一次，服务没开就静默失败，下次全量导入补齐。

## 目录结构

```
wxt.config.ts        # manifest：bookmarks + storage，host 权限只留本机，其余按需申请
key.pub              # 固定公钥 → 固定扩展 ID（重装/换机器身份不变）
lib/config.ts        # 地址 / 令牌 / 自动同步：storage item 落盘 + 统一兜底
lib/job.ts           # 任务状态类型 + 僵尸任务判定（running 超 2 分钟视为已回收）
lib/messaging.ts     # 类型化消息协议（@webext-core/messaging）
lib/host.ts          # 地址归一化、本机判定、host 权限检测与申请
lib/api.ts           # 和服务通信：ApiError、各接口封装
lib/urlkey.ts        # 复刻 Python 侧 URL 归一化，保证两侧判重口径一致
assets/tokens.css    # 设计令牌（浅 / 深色两套）
assets/base.css      # 元素样式 + 原子类
components/          # Icon / Pill / EmptyState / JobCard / SearchBox / HitList / FolderPanel
lib/bookmarks.ts     # 读浏览器书签树、算子树规模，供批量删除面板用
entrypoints/background.ts        # 后台：导入 / 批量删除 / 增量同步 / 消息分发
entrypoints/popup/                # 面板：App.tsx + 组件组合
entrypoints/options/              # 设置：地址、令牌、自动同步、测试连接
public/_locales/{zh_CN,en}/       # manifest 文案国际化
scripts/urlkey-check.ts           # URL 归一化与 Python 侧逐字对照（devDependency 运行）
```

## 协议

所有请求都带 `X-BMX-Token`（`GET /api/ext/info` 除外，它只返回地址和令牌，方便网页端一键复制）。

| 接口 | 说明 |
| --- | --- |
| `GET /api/ext/info` | `{url, token, version, name}`，网页端「复制配对信息」用 |
| `GET /api/ext/ping` | 鉴权探活，返回版本 |
| `GET /api/ext/summary` | 总条数、目录数、分组数、库大小、上次导入时间与来源 |
| `GET /api/ext/folders` | 目录列表（供扩展展示范围） |
| `GET /api/ext/groups` | 分组列表 + 每组条目数 |
| `POST /api/ext/import` | `{items:[{title,url,folder:[...],added_at}], last, browser}` → `{received, added, updated, skipped, total}` |

`OPTIONS` 预检返回 204，CORS 只放行 `chrome-extension://`、`moz-extension://`、`127.0.0.1` 与 `localhost`。

## 为什么不用 Native Messaging

Native Messaging 要在系统里注册 host 清单文件，Edge/Chrome/Firefox 路径各不相同，还要处理安装、升级、权限提示；而 bmx 本来就有本地 HTTP 服务。选「本机 HTTP + 令牌」的好处：

- 扩展零本地安装，双击加载目录即可用；
- 后端已经存在，只加一组路由；
- 令牌走文件（600 权限），泄露面比 host 清单小；
- 后续想把服务跑在另一台机器上也只需填地址。

代价是要保持 `bmx.py serve` 在跑——本来网页端和 MCP 也需要它，不算额外负担。

## 已知限制

- 只实现了书签这一块：不碰历史、标签页、页面内容，也没有页面注入脚本。
- Firefox 理论可用（用的是 WebExtension API），但只在 Chromium 系（Edge / Chrome）实测过。
- 批量删除不可撤销，也没有「移到废纸篓」；勾选父目录会连子目录一起删，面板里用二次确认兜底。
- 不再支持把库里的分组写回浏览器；需要时用网页端导出分组 HTML，再在浏览器里手动导入。
- 旧版「回写」留下的「其他书签 / bmx」子树默认不收进库；要收就先在批量删除里删掉它。
