# 观澜投研

观澜投研提供网页端、安卓应用、Windows 本机端和独立账号服务，支持行情分析、市场追踪、自选同步和按交易日保存 AI 复盘。

[在线使用](https://www.boxtool.net/) · [使用说明](使用说明.md) · [账号服务](ACCOUNTS.md) · [部署与更新](deploy/README.md)

## 安卓和网页 2.3.2 更新

[下载 2.3.2 安装包](https://www.boxtool.net/Guanlan-2.3.2.apk)。2.3.1 用户可在「系统设置」检查更新，更早版本请首次手动覆盖安装，保留原有应用数据。此后启动自动检查，或通过「系统设置 → 检查更新」查看新版本。

## 2.3.0 公网部署

[微观分析](https://www.boxtool.net/#micro) 可搜索美股代码（如 AAPL、BRK.B），显示美元价格和美东常规交易时段，手机与网页共用自选。VIP 可在日 K 或周 K 的均线旁启用「资金进出」，红色 B、绿色 S 分别表示量价推算的流入和流出。点按或悬停查看资金压力与量比。未收盘信号可能变化，标记不能确定真实交易主体。

[股指期货期权](https://www.boxtool.net/#derivatives) 对 VIP 开放，盘后展示中金所排名会员持仓、净空单、升贴水、期权成交与持仓 PCR、平值隐含波动率及变化。[外围情绪](https://www.boxtool.net/#world) 可为纳指期货和韩国 KOSPI 单独切换全天分时、日 K、周 K 或秒级。

网页和安卓的「市场追踪」新增 [资金与消息跟踪](https://www.boxtool.net/#sectors) 和 [短线热点股票](https://www.boxtool.net/#hot)，按账号的 VIP 等级授权。安卓启动名称为「观澜投研」，沿用上一版包名和签名，底栏按当前页面定位。

[用户管理](https://www.boxtool.net/admin) · [Resend 发信配置](https://www.boxtool.net/admin#mail) · [管理及运维说明](deploy/README.md)。后台随公网网站部署。

[网页登录](https://www.boxtool.net/#login) · [安卓安装包](https://www.boxtool.net/Guanlan-2.3.2.apk) · [运维与发信配置](deploy/README.md)。Windows 本机版与账号服务 EXE 保留 2.1.0。

## 2.1.0 更新

登录注册、找回密码、自选和模型配置同步的启用步骤见 [账号服务说明](ACCOUNTS.md)。未配置账号服务时仍可使用本机游客模式。微观分析新增单窗及多窗分时。宏观和资金指标仅使用真实来源及已有重建序列，收盘复盘仅展示实际数据。AI 深度报告按账号和日期加密保存，支持安卓和网页同步。

## 继续开发

建议安装 64 位 Python 3.11。首次安装依赖需要联网。双击 `Start-Dev.cmd`，首次运行会创建 `.venv` 并自动安装依赖。也可以在项目根目录运行下列命令。

```powershell
python start_dev.py --check
python start_dev.py
```

若 Windows 只识别 `py`，可用 `py -3` 替换 `python`。macOS、Linux 可使用 `python3`，需要可用的 venv、pip 和网络下载匹配的依赖。Windows EXE 和安卓打包脚本在 Windows 上运行。

启动后浏览器将打开 [本机首页](http://127.0.0.1:8768/)。调试时请关闭同端口运行的旧版，或先设置 `$env:MARKET_PORT='8878'` 使用另一端口。停止源码服务可在启动窗口按 Ctrl+C。

## 服务配置与构建

- 运行本机界面可使用游客模式。独立账号服务还需要安装 requirements-server.txt 中的依赖。选用 Resend 时，请先在账号服务环境设置 GUANLAN_RESEND_FROM，再从管理后台配置密钥。
- 安卓构建、Windows 打包及签名说明见 [开发交接](HANDOFF.md)。请使用自己的签名和服务配置。部署到其他域名时，替换网站地址、安卓更新地址和服务配置中的域名。
- 仓库仅提供源码、公开行情快照、测试和配置模板。安装包、个人行情导入记录、账户数据库、密钥及本机缓存不随源码分发。
