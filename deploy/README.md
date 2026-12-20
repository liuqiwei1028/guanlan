# www.boxtool.net 上的观澜投研 2.3.2

[登录](https://www.boxtool.net/#login) · [安卓版](https://www.boxtool.net/Guanlan-2.3.2.apk)

网页和安卓登录使用同一个应用账号。初始账号只供站点所有者使用，应用密码与 SSH 密码相互独立。第一次登录后，点击左侧邮箱，选择「修改密码」，再在其他设备重新登录。不要分发「本机账号」目录或把整个工作目录上传到服务器。

安卓版预填 www.boxtool.net，使用原预览版的独立包名和调试签名。旧版若已保存其他服务地址，退出后改为 https://www.boxtool.net 。请保留正式版的本地数据。网站不提供覆盖服务器公共数据的 CSV 写入操作，安卓及本机版仍可导入。公网使用模型和报告需要登录，模型地址使用公网 HTTPS 的 443 端口。

## 复盘报告

2.3.2 首次启动会在账号库中创建 ai_reports 表。请备份账号数据库并妥善保留原有加密密钥。先升级账号服务和 Nginx 的 /v1/reports 路由，再发布网页和安卓。登录后，同一账号同一交易日只保留最近一次成功保存的 AI 报告。本地复盘独立保存在当前设备。更新后的网页和 APP 会尝试补同步本机旧版已登录账号的真实 AI 报告，已有云端报告优先。

## 安卓应用内更新

网站业务版本 2.3.2 与安卓版本独立。2.3.1 起，当前分发包使用 [更新清单](https://www.boxtool.net/android/latest.json)。冷启动自动检查，距离上次检查满 6 小时后再次回到前台会重新检查。选择明天提醒对同一个版本生效 24 小时，不影响手动检查。

发布下一版时，递增 android/AndroidManifest.xml 中的 versionCode 并更新三段式 versionName，修改 android/update-notes.txt。保留现有分发渠道的包名和签名。GL_DEBUG=1 构建时会在「观澜投研 安卓版」生成同版本 APK、SHA-256 文件及 latest.json。正式签名渠道使用独立包名和 release.json，本网站目前仅发布原有渠道。

1. 使用 android/check_apk.py 验证构建产物，核对签名证书与前版相同。
2. 先把对应的 Guanlan-版本号.apk 放入 /var/www/guanlan-download。每次使用新版本文件名。确认公网下载文件大小和 SHA-256 与清单一致。
3. 将新清单暂存到同目录，再原子替换 latest.json。已部署的 Nginx 配置自动处理版本化路径和清单，后续同渠道发布无需重启业务服务。
4. 从公网检查清单。需要撤回提示时恢复上一份清单。已安装版本不会自动降级。

## 股指衍生品与量价标记

将 derivatives.py、world_market.py、flow_signal.py 与新版 feeds.py、monitor.py、app.py、account_server.py 和静态文件一起部署。将 guanlan-derivatives.service 和 guanlan-derivatives.timer 复制到 /etc/systemd/system，执行以下命令。

```sh
systemctl daemon-reload
systemctl start guanlan-derivatives.service
systemctl enable --now guanlan-derivatives.timer
journalctl -u guanlan-derivatives.service -n 20 --no-pager
```

采集程序读取中金所日行情、会员排名、交易日历和同日指数收盘价。每个交易日盘后多次检查发布情况，上午补采核验，缓存最近 11 个交易日。交割到期合约排除，净空日变化和隐含波动率日变化按相同到期月份对比。未披露的持仓留空，净空量仅反映公布的排名会员多空差额。月度平值 IV 用认购与认沽结算价平价推算远期，用零利率、实际天数除以 365 的 Black 76 模型计算。

微观资金信号仅在 VIP 启用后通过账号接口计算，输入为图表最近至多 128 根 K 线的日期、高低收及成交量。资金压力取 5 根按量加权的收盘位置，量比为本根量除以前 10 根均量。美股行情采用美东时间，外围分时为北京时间。

## VIP 市场追踪

账号服务在每次请求时重新读取会员等级。只有 VIP 可读取市场追踪快照和使用微观资金进出指标，管理员需要同时具备 VIP 等级。网页使用 /api/account，安卓使用 /v1/tracking。无需配置模型密钥。

安装 vip_tracking.py 至 /opt/guanlan/app，将同目录的 guanlan-tracking.service 和 guanlan-tracking.timer 放入 /etc/systemd/system 后执行以下命令。

```sh
systemctl daemon-reload
systemctl start guanlan-tracking.service
systemctl enable --now guanlan-tracking.timer
journalctl -u guanlan-tracking -n 20 --no-pager
```

定时器在工作日 09 到 16 时每 15 分钟调度，其他时间按配置补采。板块约每小时计算，场内 ETF 日线和份额采用盘后共同日期。新闻来自新浪焦点快讯，以标题去重和关键词归类。个股根据榜单样本跟踪最近 5 个交易日的信号，成本用新浪 R0 大额订单净额或东方财富主力净额作资金代理。价格估算可能受除权和数据延迟影响。实际持仓不可由这些统计直接确认。

快照由服务用户 guanlan 原子写入 /var/lib/guanlan-track，gl-auth 只读。开发环境可为采集和账号进程设置相同的 GUANLAN_TRACKING_DIR。不要映射到公共静态目录。上游中断时保留已有结果，超过 6 小时未核验提示延迟。

## 用户管理

[管理后台](https://www.boxtool.net/admin)与网站共用登录。管理员权限通过用户 ID 写入 administrators 表。升级为 VIP 不会授予管理权限。管理员可按邮箱、用户 ID 或会员等级筛选用户。旧用户缺失的注册时间和首次升级前的登录时间显示为横线。

新用户默认为普通会员。AI 深度报告默认允许所有已登录用户通过自己配置的模型使用。开启 VIP 限制后，服务端拒绝普通会员获取用于生成报告的模型凭据。自选、设置、行情和本地规则复盘不受影响。管理员保留 AI 权限。旧版安卓游客使用自己的本机密钥不经过账号服务，此开关仅管理账号服务提供的权限。

## Resend 发信配置

1. 在 [Resend 域名管理](https://resend.com/domains) 验证发信域名。在服务器的 /etc/guanlan/auth.env 中设置 GUANLAN_RESEND_FROM 为该域下的发件邮箱，重启账号服务。已有部署升级前也需设置此项。发件人显示名称为观澜投研。
2. 在 [Resend 密钥管理](https://resend.com/api-keys) 创建只允许该域名发信的密钥。进入[后台发信配置](https://www.boxtool.net/admin#mail)，填入 API Key。不要将密钥发到聊天、写入源码或放进安卓包。
3. 填入自己的收件地址，点击「发送测试邮件」。测试可使用未保存的密钥，不会启用注册邮件。Resend 接受请求后请确认实际收到。
4. 勾选「启用验证码发信」并保存。无需重启服务。注册和重置密码共用 60 秒限发间隔，验证码有效期 10 分钟。
5. 密钥加密存入服务端 SQLite。留空保存会保留原密钥，取消勾选并保存可暂停发信，删除密钥会同时关闭发信。首次保存 Resend 配置后不再回退到旧版 SMTP。

后台操作记录在 admin_events 表，不记录密钥、验证码或测试邮件内容。备份数据库时需单独保管主密钥。启用找回密码前，请确认管理员邮箱由站点所有者掌控。

## 维护

- Nginx 仅为 www.boxtool.net 增加独立站点 /etc/nginx/sites-available/guanlan，80 跳转 HTTPS 并保留 ACME 验证路径。443 反向代理到 127.0.0.1 的 8768 网页服务、8770 账号服务。Cloudflare 信任地址在 /etc/nginx/snippets/guanlan-cf.conf，仅在该站点生效。
- Certbot 使用 /var/www/guanlan-acme，证书由 certbot.timer 管理，续期后 /etc/letsencrypt/renewal-hooks/deploy/guanlan-nginx 校验并重载配置。Android 文件位于 /var/www/guanlan-download。
- 两个 systemd 服务分别运行于 guanlan 和 gl-auth 用户。代码路径 /opt/guanlan/app，Python 环境 /opt/guanlan/venv。前端与行情缓存目录 /var/lib/guanlan，账号库 /var/lib/guanlan-auth/accounts.sqlite3。为数据库做 SQLite 一致性备份，并单独保管 /etc/guanlan/auth.env 中的加密主密钥，避免替换密钥。
- 仅上传 static、seeds、服务所需的 Python 模块和依赖清单。不要上传 .venv、Windows 用户数据或本机凭据。更新 APK 后应同步修改 nginx.conf 中的文件名并校验 SHA-256。此目录只含配置模板，不含生产密钥。

```bash
systemctl status guanlan-auth guanlan-web nginx certbot.timer
journalctl -u guanlan-auth -u guanlan-web -n 50 --no-pager
nginx -t && systemctl reload nginx
curl -fsS https://www.boxtool.net/api/health
```
