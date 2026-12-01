# srun-openwrt

OpenWrt 路由器上的**深澜（Srun）校园网自动认证**。装在路由器上认证一次，家里/宿舍所有设备（手机、电脑、电视、平板）都不用再手动登录。

```
认证流程：每 60 秒问一次门户"我还在线吗" → 掉线了才发起认证 → 在线时什么都不做
夜间 23:30-06:00 完全不发请求（这段时间学校本来就断网）
```

## 特性

- **掉线自动恢复**：轮询间隔 60 秒，掉线后一分钟内自动重新认证
- **夜间静默**：可配置时段内零请求，不白撞门户、不刷日志
- **开机自启 + 崩溃自愈**：procd 托管，进程挂了自动拉起
- **密码不进 Git**：配置独立在 `srun.conf`，已加入 `.gitignore`
- **零第三方依赖**：只用 Python 标准库，装个 `python3-light`（约 3MB）就能跑

## 工作原理

校园网认证是按**出口 IP** 绑定的。路由器 WAN 口拿到 `10.x.x.x` 的地址后，对它做一次认证，后面的所有 LAN 设备通过 NAT 共用这个出口，于是全都算"已认证"。这就是为什么装在路由器上一次就够，不用每台设备装客户端。

认证协议（深澜 `SRunCGIAuthIntfSvr V1.18`）分三步，全部按门户自己的 `Portal.js` 复刻：

1. `GET /cgi-bin/get_challenge` 拿到本次的 `challenge` 作为 token，并返回服务端看到的客户端 IP
2. 本地计算三个值：
   - `hmd5 = MD5(密码 + token)`
   - `info = "{SRBX1}" + Base64(XXTEA(用户信息 JSON, token))`，其中 Base64 用深澜的**自定义字母表** `LVoJPiCN2R8G90yg+hmFHuacZ1OWMnrsSTXkYpUq/3dlbfKwv6xztjI7DeBE45QA`
   - `chksum = SHA1(token + 账号 + token + hmd5 + token + ac_id + token + ip + token + 200 + token + 1 + token + info)`
3. `GET /cgi-bin/srun_portal?action=login&...` 带上以上参数

在线状态用 `GET /cgi-bin/rad_user_info` 判断，返回 `error: ok` 即在线。

## 环境要求

- OpenWrt（21.02 及以上均可，procd 是标配）
- 可用空间 ≥ 5MB（`python3-light` 约 3MB）
- 能 SSH 登录路由器

## 快速开始

**1. 把整个目录传到路由器**

```bash
scp -r srun-openwrt root@192.168.1.1:/root/
```

Windows 下用 PowerShell 也一样，`scp` 是系统自带的。

**2. 登录路由器执行安装**

```bash
ssh root@192.168.1.1
cd /root/srun-openwrt
sh install.sh
```

脚本会先检查并安装 `python3-light`，然后依次问你要这几项：

```
认证地址 (例 http://10.110.74.91):
ac_id (认证页地址栏里的 ac_id):
账号:
密码:
运营商后缀 (@cmcc/@chinanet/@unicom/@xn，没有直接回车):
```

**3. 确认**

```bash
python3 /root/srun/srun_auth.py --status
```

看到 `"error": "ok"` 就说明已经在线了。

## 三个参数怎么找

| 参数 | 从哪看 | 例子 |
|---|---|---|
| `PORTAL` | 浏览器打开认证页时地址栏里的 IP | `http://10.110.74.91` |
| `AC_ID` | 地址栏里的 `ac_id=` 参数 | `srun_portal_pc?ac_id=4&theme=pro` → `4` |
| `DOMAIN` | 登录框旁边"运营商/网络"下拉框的选项值 | `@cmcc`（中国移动） |

如果登录页没有下拉框，`DOMAIN` 直接回车留空。

## 配置项说明

`srun.conf`（权限 600，只有 root 可读）：

| 键 | 说明 | 必填 |
|---|---|---|
| `PORTAL` | 认证服务器地址，结尾不要带 `/` | 是 |
| `AC_ID` | 认证设备号 | 是 |
| `USERNAME` | 账号 | 是 |
| `PASSWORD` | 密码 | 是 |
| `DOMAIN` | 运营商后缀，留空则不加 | 否 |
| `NIGHT_START` | 夜间静默开始时间 | 否 |
| `NIGHT_END` | 夜间静默结束时间 | 否 |

改完配置重启服务生效：

```bash
/etc/init.d/srun restart
```

## 日常使用

| 命令 | 作用 |
|---|---|
| `cat /tmp/srun.log` | 看日志：什么时候掉过线、什么时候入夜静默 |
| `python3 /root/srun/srun_auth.py --status` | 查当前在线信息（IP、套餐、流量） |
| `python3 /root/srun/srun_auth.py --force` | 立即强制认证一次（夜间静默期也可用） |
| `python3 /root/srun/srun_auth.py --logout` | 主动下线 |
| `/etc/init.d/srun restart` | 重启服务 |
| `/etc/init.d/srun status` | 服务状态 |
| `/etc/init.d/srun disable` | 取消开机自启 |

日志长这样：

```
[2026-12-01 20:58:51] 常驻模式，检查间隔 60s；夜间 23:30-06:00 静默不认证
[2026-12-01 23:30:02] 进入夜间静默时段（23:30-06:00），暂停认证
[2026-12-02 06:00:04] 夜间静默结束，恢复检查
[2026-12-02 06:00:04] 掉线，开始认证 (20230001@cmcc)
[2026-12-02 06:00:05] 认证成功: E0000: Login is successful.
```

日志写在 `/tmp`（内存盘），重启后清空，不磨损闪存，单文件上限 64KB。

## 夜间静默

默认 `23:30 - 06:00` 之间不发任何请求。理由很简单：这段时间学校本来就断网，认证必然失败，整夜重试只会白发请求。

06:00 之后第一次循环（最多 60 秒后）自动恢复检查，网络一放行就完成认证。

不想要这个功能，把 `srun.conf` 里那两行删掉即可（删掉后按默认值走，同样是 23:30-06:00）；想换成别的时段就改这两行的时间。

## 常见问题

**认证一直失败怎么看？**

看 `/tmp/srun.log` 里的 `error=` 值：

| 错误 | 含义 | 处理 |
|---|---|---|
| `E0000` / `error: ok` | 成功 | 无需处理 |
| `ip_already_online_error` | 这个 IP 已在线 | 正常，说明不用认证 |
| `password_error` | 密码错误 | 检查 `PASSWORD` |
| `chksum error` | 校验和不对 | 门户协议变了，需要重新对照 `Portal.js` |
| `challenge_expire_error` | token 过期 | 网络太慢，重试即可 |
| `E2620` | 在线设备数超限 | 去自助服务页踢掉旧设备 |
| `not_online_error` | 当前不在线 | 正常状态，会触发认证 |

**装不上 python3-light？**

空间不足先看看：`df -h /overlay`。至少需要 5MB 空闲。也可以试试只装 `python3-base`（本项目不需要 urllib，会自动改用 curl/wget 发请求）。

**重启路由器后没有自动认证？**

```bash
/etc/init.d/srun enabled && echo 已启用
ls -l /etc/rc.d/S95srun
```

如果 `enabled` 报未启用，执行 `/etc/init.d/srun enable` 再重启验证。

**会不会被学校检测到或者封号？**

脚本只在**掉线时**才发认证请求，在线时每分钟只发一次轻量的状态查询（`rad_user_info`，局域网内请求），夜间完全不发。不存在刷认证的行为。

**换密码 / 换学校怎么办？**

改 `/root/srun/srun.conf` 后 `/etc/init.d/srun restart`。换学校同时要改 `PORTAL`、`AC_ID`、`DOMAIN`。

**支持 IPv6 吗？**

不支持。本脚本只处理 IPv4 认证。

**能不能装在电脑上？**

可以。`srun_auth.py` 本身跨平台（有 urllib 就直接用，没有就用 curl/wget），把 `srun.conf` 放在同目录即可：

```bash
python3 srun_auth.py --force
```

开机自启请自行用任务计划 / systemd 配置。

## 项目结构

```
srun-openwrt/
├── srun_auth.py          主程序（认证 + 轮询 + 夜间静默）
├── srun.conf.example     配置模板
├── install.sh            一键安装（OpenWrt）
├── uninstall.sh          卸载
├── files/
│   └── srun.init         procd 服务定义
├── LICENSE
└── README.md
```

安装后路由器上的布局：

```
/root/srun/srun_auth.py   主程序
/root/srun/srun.conf      配置（600，含密码）
/etc/init.d/srun          服务
/tmp/srun.log             日志
```

## 卸载

```bash
cd /root/srun-openwrt && sh uninstall.sh
```

## 适配其他学校

本项目按 `SRunCGIAuthIntfSvr V1.18`（`{SRBX1}` 加密）实现，已在某校实测通过：`ac_id=4`、`@cmcc`、门户 `10.110.74.91`。

其他学校大概率有差异，**先确认门户的协议版本再动手**：

1. 打开认证页，查看源码里的 `static/themes/<主题>/js/Portal.js`
2. 搜索 `{SRBX1}`、`{SRUN3}`、`srun_portal`、`chksum` 这几个关键词
3. 如果加密方式不同（比如老版 `{SRUN3}` 的字符混淆、或 V2 的 `/v1/srun_portal`），需要相应修改 `login()` 里的参数拼装

`ac_id`、`DOMAIN`、`PORTAL` 三项通常改配置就能解决，不用动代码。

## 免责声明

本项目仅供个人在自己设备上简化登录使用。请遵守所在学校的网络管理规定，不要用于绕过计费、共享账号或其他违规用途。使用风险自负。

## License

[MIT](LICENSE)
