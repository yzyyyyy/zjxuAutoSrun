#!/bin/sh
# 深澜校园网自动认证 —— 卸载脚本

[ "$(id -u)" = "0" ] || { echo "请用 root 用户运行"; exit 1; }

/etc/init.d/srun stop 2>/dev/null || true
/etc/init.d/srun disable 2>/dev/null || true
rm -f /etc/init.d/srun
rm -rf /root/srun

echo "已卸载。"
echo "python3-light 如不再需要: opkg remove python3-light"
