# 观澜投研 · 开发交接

## 2.1.0 变更

网页和安卓使用 account_client.py 与独立的 account_server.py 通信，部署详见 [ACCOUNTS.md](ACCOUNTS.md)。游客模式仍可单机运行。账号、分时 UI 分别在 static/account.js 和 static/intraday.js 中。两类指标不再提供演示模式。安装服务依赖后有 80 项测试。开发模式保留原 2.0.2 数据目录，独立 EXE 使用各自目录。安卓预览包用 .\android\build.ps1 -Preview 和已有的 Android 调试证书生成，包名 cn.guanlan.research.preview，正式签名构建请取消 GL_DEBUG。支持 SDK 34 和 Build Tools 34/35。

## 2.0.x 历史记录

截至 2026-12-18，桌面版为 2.0.2，安卓版为 2.0.3。当前包是本地文件快照，不包含聊天记录和 Git 历史。根目录 README.md 提供启动步骤。请以源码为准，使用说明以 `观澜投研 2.0.2/使用说明.md` 和 `观澜投研 安卓版/安装与使用说明.txt` 为准。

## 产品范围和进度

- 面向个人使用的中文股票研究工具。首页提供重大快讯、行情卡片和趋势图，支持新闻收藏与通知。宏观分析覆盖美联储、美国经济数据、主要央行、国内政策和黄金、比特币近五年走势。
- 宏观指标按周展示，可选从 2000 年起的区间，含巴菲特指标、股债比较、创业板与中证红利、联储利率周期、股债利差。沪深 300 全收益 H00300 与二级债基的比较默认采用 [用户指定站点](https://dul30984-cpu.github.io/hs300-vs-2ndbond/) 的标定重建序列，保留原始重建和本地 885007.WI 导入预览。网站点位为重建估计值。修改计算时务必核对展示单位、对齐日期和测试用例。
- 资金指标按日展示，可选从 2010 年起的区间，含 510300、510310、159919、510330 合计规模占沪深 300 流通市值比例及五类 ETF 份额、净流入。历史区间取决于实际数据覆盖，不能用零或模拟数据填补真实记录。
- 微观分析支持自选、2/4/9 窗口、量价、日周 K、支撑阻力、KDJ、MACD。外围情绪监测纳指期货和韩国 KOSPI 的短时异动。刷新速度受公开源限制。
- 收盘复盘包含市场宽度、涨跌成交额、TRIN、MCL、涨跌停、强弱概念与板块和个股资金进出榜。提供规则复盘和可选的 AI 深度报告，分析沪指、创业板和后续板块观察条件。应用不下单。

## 代码导航和验证

- `desktop.py` 用 Waitress 在本机启动，`app.py` 负责 Flask API、数据路径、缓存预热、模型配置与报告请求。`feeds.py` 获取行情新闻，`research.py` 计算周频和资金指标，`bond_site.py` 和 `bond_import.py` 管理债基数据。`technical.py`、`monitor.py` 处理技术指标与短时监测，`recap.py`、`reporting.py` 负责复盘和报告。
- `static/` 是两端共享的原生 HTML、CSS、JavaScript 和图标，无需 npm 构建。`seeds/` 只存四个基础快照。首次启动会初始化 `观澜投研 2.0.2/data/cache`。用户导入、自选和个人缓存未打包。自选及提醒保存在原浏览器对应站点的本地存储，换电脑不会自动同步。
- `python start_dev.py --offline --check` 在受支持的 Windows x64 环境中使用随包依赖。基线为 74 项 Python 测试，装有 Node.js 时还会检查脚本语法和安卓桥接回调。`python start_dev.py --serve` 只启动服务。检查 `/api/health` 返回应用名 guanlan 和版本 2.0.2。
- 本地复盘无需 API Key。AI 需要在应用内设置兼容接口，密钥仅留在进程中。切勿将密钥写进代码、提交到仓库或粘贴到聊天中。
- Windows 重新构建可在 PowerShell 运行 `.\build.ps1 -Python .\.venv\Scripts\python.exe`，需要联网获取 PyInstaller。产物将更新同名 EXE。打包前关闭对应 EXE。
- `python make_transfer.py` 可在包含两端现有产物的目录重建迁移包。若新增模块或更换发行版本，请更新打包清单。`CHECKSUMS.sha256` 描述解压时的文件，编辑后会变化。

## 安卓开发

`android/MainActivity.java` 提供 WebView、通知、系统文件选择和导出。`phone.js`、`phone.css` 负责移动导航和触控。`phone.py` 通过 Chaquopy 和 Flask 请求上下文在本机处理请求，不需要电脑提供服务。手机与桌面各自保存数据。

当前使用 Windows、JDK 11、Android SDK Platform 33、Build Tools 32.0.0、Python 3.10 作为构建环境。将 SDK 根目录设为 ANDROID_HOME，将 java、javac、jar、keytool 和 python 加入 PATH。首次由 pip 和 Maven Central 下载依赖，嵌入 Chaquopy 17.2.0 和 Python 3.11。无需在新机复用旧目录路径。

恢复签名后执行以下命令。构建将更新同名 APK 和 SHA256.txt，升级版本时需同步清单内版本号、构建文件名、应用版本与测试。

```powershell
.\android\build.ps1
python -I -S -X utf8 android\check_apk.py
python -I -S -X utf8 android\check_apk.py --online
```

当前 APK 已通过签名和宿主机包内资源、离线及联网接口检查。尚未在真机上安装测试。建议下一步验证安卓冷启动、行情加载、2/4/9 窗口、CSV 导入、系统通知、报告保存和返回键。后台或锁屏可能暂停监测。在线模型调用需另行配置和验证。

## 可选的安卓签名迁移

只编辑源码、开发桌面版或安装已有 APK 都无需迁移私钥。若需覆盖更新已安装的 2.0.3，请保留原签名。旧电脑的 `%LOCALAPPDATA%\GuanlanSigning` 保存密钥和由当前 Windows 用户保护的密码文件。仅复制这两个文件无法直接在新电脑解密。

两台 Windows 电脑都需可运行 JDK 的 keytool。在旧机原 Windows 账户下，打开项目根目录的 PowerShell，运行第一条命令。将示例路径替换为受控的离线存储位置，父文件夹应已存在。按提示设置并确认独立强密码，至少 16 个不含空格的可打印 ASCII 字符。通过单独的安全途径保存密码。

```powershell
.\android\transfer-signing.ps1 -Mode Export -File 'X:\Guanlan-backup.p12'
```

在新机自己的 Windows 账户下，进入解压后的 Guanlan 文件夹，运行第二条命令并输入同一密码。两端都会校验原版公开证书指纹。导入不会覆盖已有的本地签名。不要把备份放进项目或上传到聊天、代码仓库。保留旧机签名直至新机的更新安装通过。

```powershell
.\android\transfer-signing.ps1 -Mode Import -File 'X:\Guanlan-backup.p12'
```

原 APK 签名证书 SHA-256 为 `9ad0619860ece6c505dfc101e0228632e7fca50e8c640d8439e03aedc800ad9b`。没有原签名时，构建脚本会提示。仅在明确要创建独立签名且新机尚无签名时使用 `.\android\build.ps1 -NewSigningKey`。新签名不能直接覆盖原版，卸载原版将丢失其应用数据。
