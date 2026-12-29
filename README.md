# 观澜投研 · 技术说明与复现指南

观澜投研是一套股票与指数研究工具。网页版和安卓应用共用页面、图表和大部分行情计算代码。登录同一账号后，两端可以同步自选股、模型配置和按交易日保存的 AI 复盘报告。

**第一次运行建议先启动网页端。** 只需 Python 和浏览器，即可用游客模式查看行情、切换 K 线和阅读本地复盘。注册、VIP 追踪、云端同步和 AI 报告需要额外的服务配置。

[运行网页](#run) · [技术架构](#design) · [功能与源码](#modules) · [构建安卓](#android) · [账号与双端同步](#accounts) · [常见问题](#faq)

<a id="run"></a>

## 1. 从零运行网页

准备 Git 和 Python 3.10 或 3.11。下面以 Windows PowerShell 为例，所有命令从仓库根目录执行。也可以在 GitHub 下载 ZIP 并解压，进入包含 `web` 和 `android` 的目录后，从第三行开始。

```powershell
git clone https://github.com/liuqiwei1028/guanlan.git
cd guanlan
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r web/requirements.txt
.\.venv\Scripts\python.exe web/app.py
```

macOS 或 Linux 在仓库根目录执行以下命令。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r web/requirements.txt
.venv/bin/python web/app.py
```

安装包列表见 [网页依赖](web/requirements.txt)。保持终端开启，打开 [本机首页](http://127.0.0.1:8768/)。按 `Ctrl+C` 停止服务。前端使用原生 JavaScript，直接由 Flask 提供，无需安装 Node.js 或运行前端打包器。

| 检查位置 | 正常结果 |
| --- | --- |
| [服务状态](http://127.0.0.1:8768/api/health) | 浏览器显示含 `app` 和 `version` 的 JSON，当前源码版本为 `2.4.3` |
| [微观分析](http://127.0.0.1:8768/#micro) | 联网搜索 `600519` 或 `AAPL`，切换分时、日 K、周 K |
| [收盘复盘](http://127.0.0.1:8768/#review) | 选择有收盘记录的日期，点击「本地复盘」。此操作无需模型密钥 |

第一次启动时，程序把 [四份历史快照](web/seeds/) 中尚未存在的文件复制到 `web/data/cache/`。这些公开历史数据支持首次展示和安卓离线查看，不会覆盖已更新的缓存。实时报价、快讯和新交易日数据仍需网络。旧版开发目录存在时，程序会沿用原有数据目录。

<a id="design"></a>

## 2. 两端如何共用代码

| 层次 | 技术 | 在项目中的作用 |
| --- | --- | --- |
| 共用界面 | HTML、CSS、原生 JavaScript、Canvas 2D、SVG | 按网址中的 `#micro` 等标记切换页面，绘制 K 线、指标和资金榜 |
| 行情与计算 | Python、Flask、Requests、线程池 | 从公开数据源获取行情，统一字段，计算指标，返回 JSON |
| 账号与存储 | Flask、Waitress、SQLite、Werkzeug、Fernet、Pillow | 管理用户、会话和 VIP 权限，哈希保存密码，加密模型配置及 AI 报告，生成图形验证码 |
| 安卓宿主 | Java、WebView、Chaquopy、Python 3.11 | 加载随 APK 分发的页面与 Python 模块，提供通知、文件选择和应用更新 |
| 公网运行 | HTTPS 反向代理、Waitress、定时采集脚本 | 接入网页和账号服务，为 VIP 功能生成共享行情快照 |

```mermaid
flowchart TD
    UI["共用界面 web/static"] --> Browser["浏览器"]
    UI --> Mobile["安卓 WebView"]
    Browser -->|HTTP /api| Flask["app.py · Flask 路由"]
    Mobile --> Bridge["phone.js → MainActivity.java → phone.py"]
    Bridge -->|进程内调用| Flask
    Flask --> Market["行情源 · 指标计算 · 历史快照"]
    Flask --> Client["account_client.py"]
    Client -->|/v1| Auth["account_server.py · 账号和权限"]
    Auth --> DB[("SQLite")]
    Auth --> VIP["VIP 追踪快照与资金信号"]
```

网页通过 `fetch` 请求 Flask。安卓把同一套页面和部分 Python 模块装进 APK。`phone.js` 调用 Java 暴露的 `Guanlan.query`，再由 `phone.py` 在应用进程内分派 Flask 请求。手机无需在本机开放 HTTP 端口。登录、报告同步和 VIP 鉴权仍要连接账号服务。

<a id="modules"></a>

## 3. 功能与源码对照

下面的界面文件位于 [web/static/](web/static/)，Python 文件位于 [web/](web/)。点击文件名可以直接查看实现。

| 功能 | 界面入口 | 后端与计算 |
| --- | --- | --- |
| 首页、导航、股票搜索、消息中心、安卓下载 | [index.html](web/static/index.html) · [app.js](web/static/app.js) · [main.css](web/static/main.css) | [app.py](web/app.py) 分派 `/api/*`，[monitor.py](web/monitor.py) 负责搜索与报价监测 |
| 我的面板、VIP 期限与新用户礼包 | [personal.js](web/static/personal.js) · [admin.js](web/static/admin.js) | [admin_service.py](web/admin_service.py) 处理期限与领取，[account_server.py](web/account_server.py) 核验登录和权限，[portfolio.py](web/portfolio.py) 保留 AI 回看 |
| 快讯搜索与历史 | [news.js](web/static/news.js) · [app.js](web/static/app.js) | [news_archive.py](web/news_archive.py) 归档新浪快讯并按标题、正文、日期和类别查询。[app.py](web/app.py) 提供 `POST /api/archive`，安卓端使用同一服务 |
| 市场总览、财经快讯、宏观分析 | [app.js](web/static/app.js) · [pages.js](web/static/pages.js) | [feeds.py](web/feeds.py) 的 `quotes`、`news`、`macro` |
| 宏观周频指标、ETF 份额与资金净流入 | [history.js](web/static/history.js) · [research.css](web/static/research.css) | [research.py](web/research.py) 的 `weekly`、`funds` |
| 沪深 300 全收益与二级债基比较 | [history.js](web/static/history.js) | [bond_site.py](web/bond_site.py) 校验公开序列，[bond_import.py](web/bond_import.py) 解析 CSV，表头为 `date,885007.WI`，可加第三列 `H00300` |
| A 股、美股分时与 K 线，均线、MACD、KDJ、RSI | [pages.js](web/static/pages.js) · [intraday.js](web/static/intraday.js) · [charts.js](web/static/charts.js) | [feeds.py](web/feeds.py) 获取行情，[technical.py](web/technical.py) 汇总周期并计算指标 |
| 融资融券账户统计 | [history.js](web/static/history.js) · [research.css](web/static/research.css) | [research.py](web/research.py) 的 `margin` 分页读取[东方财富两融账户统计](https://data.eastmoney.com/rzrq/zhtjday.html)，按披露日保存两项余额（亿元）与平均维持担保比例（%），缺值留空 |
| 仓位与 AI 回看 | [portfolio.js](web/static/portfolio.js) | [portfolio.py](web/portfolio.py) 按日期还原资产、成交和持仓，[app.py](web/app.py) 调用模型，[portfolio_review.py](web/portfolio_review.py) 核对股票代码和参考位并生成两栏笔记 |
| 我的持仓（登录可用） | [portfolio.js](web/static/portfolio.js) · [portfolio.css](web/static/portfolio.css) | [portfolio.py](web/portfolio.py) 处理加密账本、费用、盈亏曲线与测算，[portfolio_market.py](web/portfolio_market.py) 在账号服务后台采集公开价格 |
| 自选股、排序、多窗口看盘 | [watchlist.js](web/static/watchlist.js) · [account.js](web/static/account.js) | [account_client.py](web/account_client.py) 与 [account_server.py](web/account_server.py) 同步自选和修订号 |
| 外围情绪、纳指期货和韩国指数分时、异动提醒 | [world.js](web/static/world.js) · [world.css](web/static/world.css) | [world_market.py](web/world_market.py) 处理行情时段，[monitor.py](web/monitor.py) 计算短时异动 |
| 资金与消息跟踪、短线热点股票（VIP） | [tracking.js](web/static/tracking.js) · [tracking.css](web/static/tracking.css) | [vip_tracking.py](web/vip_tracking.py) 汇总近 30 日板块信息及近期连续上涨、涨停样本 |
| 短线题材周期与龙头（VIP） | [themes.js](web/static/themes.js) · [tracking.js](web/static/tracking.js) · [tracking.css](web/static/tracking.css) | [theme_cycle.py](web/theme_cycle.py) 归并同花顺 F10 概念，读取涨停原因和概念指数日线，标注周期阶段、主线、龙头候选与历史回撤观察区 |
| 股指期货与指数期权（VIP） | [derivatives.js](web/static/derivatives.js) · [markets.css](web/static/markets.css) | [derivatives.py](web/derivatives.py) 汇总多空、净空、升贴水、PCR、持仓和隐含波动率变化 |
| 分时主力资金监控 | [intraday.js](web/static/intraday.js) · [charts.js](web/static/charts.js) | [feeds.py](web/feeds.py) 提取分钟成交量，[technical.py](web/technical.py) 按最近交易日筛出最强的五个量价异动。红点为疑似进场，绿点为疑似离场 |
| 消息跳转 | [app.js](web/static/app.js) · [phone.js](android/phone.js) | [MainActivity.java](android/MainActivity.java) 将通知目标交给网页，打开对应快讯或外围市场异动。应用会在本地保留最近 40 条已提醒的快讯 |
| K 线资金进出标记（VIP） | [flow.js](web/static/flow.js) · [charts.js](web/static/charts.js) | [flow_signal.py](web/flow_signal.py) 用量价数据估算，红色 B 和绿色 S 分别表示疑似流入、流出 |
| 收盘复盘、AI 报告、历史回看 | [pages.js](web/static/pages.js) · [report.js](web/static/report.js) | [recap.py](web/recap.py) 生成快照，[reporting.py](web/reporting.py) 整理本地报告及模型上下文，[app.py](web/app.py) 请求模型，[account_server.py](web/account_server.py) 保存报告 |
| 注册、登录、验证码、找回密码、模型设置 | [account.js](web/static/account.js) · [pages.js](web/static/pages.js) | [account_client.py](web/account_client.py) 传递会话，[account_server.py](web/account_server.py) 负责验证和存储 |
| 管理后台、普通与 VIP 权限、联系邮箱、Resend 发信 | [admin.html](web/static/admin.html) · [admin.js](web/static/admin.js) | [admin_service.py](web/admin_service.py) 管理会员和发信配置，[hosted.py](web/hosted.py) 启动公网网页服务 |

### 个人面板与会员
登录后前往「我的面板」，按股票查看买卖数量、同价成交汇总和含费累计盈亏。新生成的 AI 回看按交易日保留最新一份，手动修改笔记不会覆盖 AI 原文。旧版未区分来源的记录列在「其他笔记与旧版回看」。AI 请求可在站内切页时继续，刷新、关闭网页或结束应用不保证收到结果。

管理后台「用户管理」支持设置 7 天、1 个月、3 个月、半年、一年和长期 VIP。设置后从当前时间重新计时，原有无到期时间的 VIP 维持长期。按北京时间计算自然月，月末无对应日期时取当月最后一天。升级后新注册的账号可在「我的礼包」领取一次，默认赠送 1 个月。管理员可调整未领取的礼包或暂停发放，有期限的 VIP 领取后从原到期时间顺延。服务端在每次授权时核对有效期。

### 盘中成交与市场广度

市场总览调用 `GET /api/breadth`。网页服务启动时由 [market_breadth.py](web/market_breadth.py) 开启单个采集线程，安卓通过配置的 HTTPS 服务读取同一份结果。沪深京 A 股按最新价相对昨收分组，剔除无成交股票，总成交额含平盘股。盘中约每 30 秒采集，时间为行情中位时间。批次缺项、行情跨日或校验失败时保留上次成功结果和时间。盘中记录单独保存到 `data/cache/market_breadth.json`，不写入收盘复盘。

TRIN 按涨跌家数比除以涨跌成交量比计算。MCL 沿用收盘复盘的 19 日与 39 日指数均线口径，当天只使用一条实时统计，始终从历史日数据重新计算。

### 安卓收盘复盘

安卓从已配置的 HTTPS 服务读取公开的 `GET /api/review?date=YYYY-MM-DD`，不传登录凭据。省略日期时使用最近的收盘记录。首页、历史复盘与报告生成使用相同的快照来源。按服务地址分别缓存最近查看的最多 60 个交易日（按交易日期保留），断网时可回看已缓存的内容。历史日期只有涨跌家数时会显示缺失提示，不用其他交易日的行情填充。

### 如何搜索和归档财经快讯

在「财经快讯」搜索时，空格分隔的关键词需要全部出现，标题和正文可以分别命中。历史页使用北京时间，按时间倒序加载，每次读取 50 条。服务器启动后在数据目录的 `news.sqlite3` 持续归档并逐批向前补录，自动删除超过三年的快讯。补录进度保存在数据库中，历史覆盖取决于来源可用性。可通过页面上的最早记录时间核对进度。安卓从配置的服务地址查询。独立部署请使用原有启动入口并保证单个采集进程和数据目录可写。

### 快讯收藏如何同步

登录同一账号后，网页和安卓通过 [bookmarks.js](web/static/bookmarks.js) 与 [account_server.py](web/account_server.py) 同步收藏。客户端复用 `/v1/favorites` 接口，`scope=news` 使用独立的收藏表和版本号，不改动股票自选。文章内容加密保存，取消收藏会保留删除标记，防止另一台设备导入旧收藏时将其恢复。进入收藏页或返回前台时拉取变更，前台也会约每 15 秒核对版本。离线操作在本机等待重试。

游客收藏仅保存在本机。旧版收藏未绑定账号，升级后请在原设备确认导入的目标账号。若跳过首次提示，可在「财经快讯 → 收藏」中点击「导入本机收藏」。

### 如何阅读短线热点

在「短线热点股票」选择主线卡片或切换概念，查看近五日热度变化、组内涨跌和龙头候选。一个股票可出现在多个概念，统计范围限于跟踪池。展开「题材周期指南」可查看阶段、量价权重、入选与失效条件。

采集脚本用特定概念指数最近十个交易日的最高收盘点，结合此前最多 120 个历史回撤的第 85 和 95 百分位估计冰点观察区。个股联动价只在数据充分、与指数关联较强时显示。修复观察还要求此前三日内出现冰点、收复区间上沿、组内过半上涨并且有龙头守住支撑。未经回测的情景估算不能确定底部或收益。

### 跟着一次请求读源码

以「搜索 AAPL，切换到日 K」为例，先看 [pages.js](web/static/pages.js) 的 `microPage()`。它调用 [app.js](web/static/app.js) 中的 `api()`。在浏览器开发者工具的「网络」面板筛选 `history`，可看到类似 [这条行情请求](http://127.0.0.1:8768/api/history?period=day&code=us.aapl)。

[app.py](web/app.py) 的 `resource()` 先校验代码和周期，再调用 `feeds.history()` 获取价格、`technical.enrich()` 计算指标。返回的 `bars` 用于绘图，`analysis` 用于显示最新指标。想改均线算法就从 `technical.py` 入手，想改蜡烛颜色就查看 `charts.js`。改完共享页面，刷新浏览器即可检查效果。安卓端需要重新打包。

<a id="android"></a>

## 4. 从源码构建安卓应用

[android/build.py](android/build.py) 会同时读取 `web/` 和 `android/`。请克隆完整仓库。当前构建脚本面向 Windows，直接调用 Android SDK 命令行工具。

| 文件 | 职责 |
| --- | --- |
| [AndroidManifest.xml](android/AndroidManifest.xml) · [res/](android/res/) | 包名、版本号、权限、更新文件提供器、图标和主题。最低 Android API 24 |
| [MainActivity.java](android/MainActivity.java) | 启动 Python，加载 WebView，连接 JavaScript，处理通知和文件读写 |
| [phone.js](android/phone.js) · [phone.css](android/phone.css) · [phone.py](android/phone.py) | 底部导航和移动布局、异步请求回调、Python 请求分派 |
| [AppUpdate.java](android/AppUpdate.java) · [UpdateRelease.java](android/UpdateRelease.java) · [UpdateProvider.java](android/UpdateProvider.java) | 检查版本、下载、校验安装包及签名、调用系统安装程序 |
| [build.ps1](android/build.ps1) · [fetch.py](android/fetch.py) · [build.py](android/build.py) | 安装依赖、获取 Chaquopy、编译 Java、打包 Python 与静态资源、签名 |

**准备环境。** 先完成第 1 节的 Python 环境安装。安装 PowerShell 7、JDK 和 Android SDK。此版本验证环境为 JDK 20、SDK Platform 34、Build Tools 35。确保 `java`、`javac`、`jar`、`keytool` 均能在终端运行。首次构建需要访问 PyPI 和 Maven Central。

**生成调试包。** 在仓库根目录的 PowerShell 7 中执行。SDK 若安装在其他位置，请修改第一行。

```powershell
$env:ANDROID_HOME = Join-Path $env:LOCALAPPDATA 'Android\Sdk'
Test-Path "$HOME\.android\debug.keystore"
pwsh -NoProfile -File .\android\build.ps1 -Preview
```

若第二行返回 `False`，请先在 Android Studio 中构建一次任意调试应用，生成本机的调试签名，再执行最后一行。构建完成后，将 `观澜投研 安卓版/Guanlan-2.4.3.apk` 复制到手机安装。已有 Android SDK Platform-Tools 时，也可以使用 `adb install -r` 安装同签名版本。自行编译的包可能与已安装版本签名不同，请用独立测试设备或模拟器验证，保留原有应用数据。

**独立发布。** 若要创建一条全新的正式签名渠道，首次构建可用 `-NewSigningKey` 代替 `-Preview`，后续构建不带这两个参数。签名保存在本机用户目录下的 `GuanlanSigning` 文件夹。请单独保管签名材料。已有应用的覆盖更新必须沿用原签名。

**改成自己的服务。** 当前安卓登录页会预填原项目的公网地址，独立部署时应先替换。登录页也能手动填写自己的 HTTPS 账号服务地址。

- [web/account_client.py](web/account_client.py) 的 `session()` 决定首次登录默认地址。
- [android/UpdateRelease.java](android/UpdateRelease.java) 的 `ORIGIN` 决定更新域名。[AppUpdate.java](android/AppUpdate.java) 根据包名选择 `/android/latest.json` 或 `/android/release.json`。
- [web/static/app.js](web/static/app.js) 的 `setup()` 决定网页下载入口。发布新版时同步修改 [版本号](android/AndroidManifest.xml) 和 [更新说明](android/update-notes.txt)，使用原签名构建，先上传 APK，再发布构建脚本生成的对应清单。

<a id="accounts"></a>

## 5. 按需接入账号和跨端功能

### 启动本机账号服务

[账号服务依赖](web/requirements-server.txt) 包含网页依赖和账号所需的加密、图像处理库。网页进程监听本机 `8768`，独立账号服务监听 `8770`。网页默认连接本机账号服务。另开一个终端进入仓库根目录，执行以下命令。

```powershell
.\.venv\Scripts\python.exe -m pip install -r web/requirements-server.txt
```

首次本地试跑可在当前 PowerShell 会话创建一个独立的临时账号目录和随机主密钥。下面的命令不显示密钥，仅适合空白测试库。长期使用时请为同一数据库持久保存并复用原密钥，避免重启后无法读取已有配置及报告。

```powershell
$env:GUANLAN_ACCOUNT_DIR = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
$env:GUANLAN_ACCOUNT_KEY = .\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
.\.venv\Scripts\python.exe web/account_server.py
```

启动后回到网页，点击左侧「登录 / 注册」。发验证码还需配置邮件服务。没有配置邮件时，游客行情和本地复盘仍可使用。

| 目标 | 配置与操作 |
| --- | --- |
| 首次注册 | 新账号库可先用 SMTP。在启动账号服务前设置 `GUANLAN_SMTP_HOST`、`GUANLAN_SMTP_PORT`、`GUANLAN_SMTP_USER`、`GUANLAN_SMTP_PASSWORD`。用自己的邮箱注册，验证码发送间隔 60 秒，有效期 10 分钟 |
| 联系邮箱 | 管理员在 `/admin#contact` 保存公开邮箱，留空保存可撤下地址。网页和安卓用户（含游客）打开「系统设置」时读取 `/v1/contact`，与验证码发件邮箱分开管理 |
| 管理员与 Resend | 在自有账号库的 `users` 表确认首位管理员的用户 ID，将该 ID 写入 `administrators.uid`。管理员和 VIP 分开授权。设置 `GUANLAN_RESEND_FROM` 为已验证域名的发信邮箱，重启账号服务，在公网后台 `/admin` 填入 Resend 密钥、测试并启用 |
| 持仓回看 | 在「我的持仓」录入总资产及生效日，市值除以手填总资产得到持仓占比，基准金额沿用到下次调整。选择交易日点击「AI 回看」会将交易明细、仓位和截至当日的历史价格发往已配置的模型。沿用后台 AI 权限，生成成功自动写入该日笔记。若生成期间账本更新，会拒绝覆盖 |
| AI 深度复盘 | 登录后在「系统设置」填写兼容 Chat Completions 的 HTTPS 接口、模型名及 API Key。生成时会把所选交易日的行情上下文发给模型服务商，可能计费。成功保存后，同账号可在另一端按日期查看，不必重新生成 |
| VIP 追踪 | 为账号服务和采集进程设置同一个可读写的 `GUANLAN_TRACKING_DIR`。使用同一 Python 环境保持 `web/theme_cycle.py` 与 `web/vip_tracking.py` 在同一目录，分别运行 `web/vip_tracking.py` 和 `web/derivatives.py`，定时更新 `sectors.json`、`hot.json`、`derivatives.json`。K 线 B/S 信号由账号服务按请求计算 |

### 网页与手机连接同一套服务

本机 `127.0.0.1` 在手机上指向手机自身。要在手机和浏览器之间同步，需要让两端接入同一个 HTTPS 账号服务。独立部署可按以下顺序连接。

持仓页使用沪深普通 A 股成交记录和腾讯不复权行情。用下方启动方式常驻运行账号服务，后台线程会在交易时段按分钟采集持仓标的价格。后台也从腾讯最近五个交易日分时数据补齐漏采价格，已保存的历史分时可继续回看。按北京时间逐分钟回放持仓、成交净额和费用，跳过午休。仍缺价时沿用当时最近的行情、昨收或成交价，界面标注估算，估算值不写入行情库。只有收盘价时保留日盈亏，不生成虚构的日内路径。若自行用 WSGI 启动，请在单个进程调用 `portfolio.start(database, Fernet(key))`。反向代理需允许安卓访问 `/v1/portfolio`。

1. 在服务器启动 `web/account_server.py`。`GUANLAN_ACCOUNT_DIR` 指定账号库目录，默认 `~/.guanlan-accounts/`。请分别保管数据库 `accounts.sqlite3` 和与之配对的主密钥。服务配置与用户数据放在仓库外。
2. 为网页进程设置 `GUANLAN_PUBLIC_HOST`（网站域名，不带协议）、`GUANLAN_WEB_DIR`（可写的数据根目录）。若账号服务独立部署，设置 `GUANLAN_ACCOUNT_URL` 为它的 HTTPS 根地址。运行 `web/hosted.py`。
3. 由反向代理处理 HTTPS。网页、`/static/`、`/api/`、`/admin` 转到本机 `8768`，保留网站 Host。将安卓需要的 `/v1/` 路由按白名单转到 `8770`，包括 `send`、`register`、`login`、`reset`、`password`、`profile`、`logout`、`favorites`、`model`、`credential`、`save`、`tracking`、`portfolio`、`contact` 和 `reports`。管理接口 `/v1/admin` 仅供网页服务内部调用。下载包和更新清单由静态文件服务提供。
4. 两端登录同一账号，在网页添加一只自选股，再到手机查看。生成一份 AI 报告后，在手机复盘页选择带 `AI` 标记的日期。当天有报告时，重新登录会自动展示。每个交易日保留最近一次成功保存的 AI 报告，本地规则报告独立保留在当前设备。

<a id="faq"></a>

## 6. 常见问题

| 现象 | 先检查什么 |
| --- | --- |
| 双击 HTML 后页面加载失败 | 用 `web/app.py` 启动服务，再访问本机首页。页面依赖 `/api/` 和 `/static/` |
| 8768 端口被占用 | 在启动网页的 PowerShell 中先执行 `$env:MARKET_PORT='8878'`，再打开 `http://127.0.0.1:8878/` |
| 本机访问 `/admin` 返回 404 | 本机模式关闭后台。配置公网模式并使用 `web/hosted.py` 启动 |
| 安卓构建提示找不到 SDK 或 Python 模块 | 检查 `ANDROID_HOME`、`platforms`、`build-tools` 和根目录 `.venv`，同时保留两个源码目录 |
| 页面能打开，但行情空缺或 VIP 追踪显示更新中 | 查看数据日期与源站提示，再检查采集脚本日志、目录权限和快照时间。公开行情可能延迟或中断 |

量价信号、成本和空间估算来自公开行情与统计模型，仅供研究。修改图标时请保留 [Lucide 许可](web/static/LUCIDE-LICENSE.txt)。
