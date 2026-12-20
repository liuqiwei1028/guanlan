# 观澜投研 2.1.0 账号服务

网页和安卓仍在各自设备上运行行情、指标和复盘。登录、验证码、自选与模型配置由一台独立的账号服务器管理。未配置服务时可直接以游客身份使用行情功能。不要把本机网页服务 8768 暴露到公网。

## 公网网站

www.boxtool.net 的管理后台和 Resend 配置见 [公网部署说明](deploy/README.md)。以下 Windows 说明适用于独立的本机服务。

## 在 Windows 上启用账号

1. 在一台能持续运行的电脑上打开 PowerShell，进入本项目的 Guanlan 目录，执行下方命令。按提示输入 SMTP 服务器、端口、完整邮箱和邮件服务商提供的应用密码或授权码。465 使用隐式 TLS，587 使用 STARTTLS。该窗口需保持运行。
2. 双击「观澜投研 2.1.0」中的「观澜投研.exe」，浏览器会打开本机页面。若旧版本占用 8768，先退出旧版本，或在新窗口设置其他 MARKET_PORT 启动。左侧「登录 / 注册」可创建账号。同机默认使用 http://127.0.0.1:8770 访问账号服务。
3. 手机上使用「观澜投研 安卓版」中的 Guanlan-2.3.2.apk。它使用独立包名和调试签名，可与旧版并存。原签名需由原持有人恢复，正式构建请参见 HANDOFF.md。不要卸载旧版来迁移自选。

```powershell
powershell.exe -NoProfile -File ".\账号服务 2.1.0\Start-Accounts.ps1"
```

启动脚本只将随机主密钥以 Windows 用户保护的形式保存到用户目录下的 .guanlan-accounts/master.dpapi。SMTP 授权码在本次进程中使用。数据库为同目录下的 accounts.sqlite3。请限制目录访问权限，备份数据库和密钥。DPAPI 文件依赖当前 Windows 账号与设备。需要跨机迁移时，请在首次运行前自行生成并安全托管 GUANLAN_ACCOUNT_KEY。丢失或替换密钥会导致模型密钥无法解密、会话与未用验证码失效。

## 开启手机和网页同步

在账号服务器前配置可信证书和 HTTPS 反向代理，只转发 /v1/ 路由。安卓需要能访问该域名。使用现有 Caddy 时，可将示例域名换成自己的域名，配置 DNS，并在反向代理或网关设置登录和邮件发送频率限制。请勿记录 Authorization、请求体及响应体。

```caddyfile
accounts.example.com {
    reverse_proxy /v1/* 127.0.0.1:8770
}
```

安卓左上角菜单进入「登录 / 注册」，填入该服务根地址，例如 https://accounts.example.com ，不附加 /v1 或网页端口。只使用自己管理或信任的服务。地址在登录成功后保留。手机上的 127.0.0.1 指手机自身。

网页与账号服务在同一台电脑时可以保留默认连接。若网页在另一台电脑上，退出正在运行的网页程序，在该电脑的 PowerShell 执行以下命令。更换服务地址后需要重新登录。

```powershell
$env:GUANLAN_ACCOUNT_URL = 'https://accounts.example.com'
& '.\观澜投研 2.1.0\观澜投研.exe'
```

## 验收步骤

- 使用有效邮箱注册，密码至少 8 位。注册和找回密码共用同一邮箱的 60 秒发信间隔。六位验证码限对应用途，10 分钟有效，重新发送后旧码作废，连续填错 5 次需重新获取。
- 在账号面板查看唯一 ID。连续输错登录密码 3 次后必须填写图形验证码。图片限用一次，3 分钟失效。使用「忘记密码」并通过邮箱验证后，所有设备上的旧会话失效。正常登录最长保留 30 天。
- 登录后可手动合并当前设备的游客自选。添加、删除和排序自动提交，另一端前台每 15 秒或恢复显示时检查更新。离线未提交的编辑会留在本机，需使用同一账号联网重试。两端同时操作时，会在最新列表上重放编辑。导入文件、窗口排列和报告仍留在本机。
- 在系统设置填写 HTTPS 模型接口、模型名和密钥。登录后完整表单移开焦点时自动保存，也可点「保存配置」。另一端重新打开设置核对。密钥在服务器加密存储，设置页不回显原值。生成 AI 报告时，已登录的客户端后端取回密钥并调用所配置的模型。只使用可信服务和设备。游客使用本机进程配置。
- 微观分析的单窗、2、4、9 窗均可切换分时、日 K 和周 K。分时页显示分钟成交量加权均价、成交量和数据时间，北京时间 09:25 至 15:05 页面可见时每 30 秒刷新。行情可能延迟，缺失时不会补模拟数据。

## 源码部署与测试

运行账号服务需要另装服务端依赖。网页和安卓客户端不需要安装这些依赖。可在部署环境设置下列变量，使用现有密钥管理器注入敏感值。

| 变量 | 说明 |
| --- | --- |
| GUANLAN_ACCOUNT_KEY | 固定的 Fernet 密钥，32 个随机字节经 URL 安全的 Base64 编码。用 cryptography.fernet.Fernet.generate_key() 生成一次并妥善保管 |
| GUANLAN_ACCOUNT_DIR | 可选，数据库目录，默认 ~/.guanlan-accounts |
| GUANLAN_SMTP_HOST、GUANLAN_SMTP_PORT | SMTP 地址和端口，端口默认 465 |
| GUANLAN_SMTP_USER、GUANLAN_SMTP_PASSWORD | 认证邮箱和授权码 |
| GUANLAN_RESEND_FROM | 启用 Resend 时必填，使用已验证域名的发信邮箱，在账号服务启动前设置 |
| GUANLAN_SMTP_FROM | 可选，发件地址，默认使用认证邮箱 |

```powershell
py -3.10 start_dev.py --offline --check
.\.venv\Scripts\python.exe -m pip install -r requirements-server.txt
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -q
.\.venv\Scripts\python.exe -X utf8 account_server.py
```

需要更新 Windows 账号服务程序时，安装 PyInstaller 后在项目根目录运行 `python -m PyInstaller --onefile --name GuanlanAccounts --distpath "账号服务 2.1.0" account_server.py`。缺少服务端依赖时，基础测试会跳过账号测试。服务端仅监听本机 8770。适用于单机 SQLite 部署，不要在多台服务器上分别创建数据库。邮件默认还限制同一来源地址每小时 30 次请求，反向代理后可能共用该额度。若出现发送失败，检查 SMTP 登录授权、端口、网络及证书。不要在群聊或源码中保存账号密钥、邮箱授权码或模型密钥。
