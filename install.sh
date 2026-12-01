#!/bin/sh
# 深澜校园网自动认证 —— OpenWrt 安装脚本
# 用法: 把整个目录上传到路由器后执行 ./install.sh

set -e

[ "$(id -u)" = "0" ] || { echo "请用 root 用户运行"; exit 1; }

DIR=$(cd "$(dirname "$0")" && pwd)
TARGET=/root/srun

echo "==> 1/4 检查 Python 环境"
if ! command -v python3 >/dev/null 2>&1; then
	echo "    未检测到 python3，正在安装 python3-light ..."
	opkg update >/dev/null 2>&1 || true
	opkg install python3-light
fi
python3 -V

echo "==> 2/4 填写认证信息"
printf '    认证地址 (例 http://10.110.74.91): '; read -r PORTAL
printf '    ac_id (认证页地址栏里的 ac_id): '; read -r AC_ID
printf '    账号: '; read -r USER
printf '    密码: '
stty -echo 2>/dev/null || true
read -r PASS
stty echo 2>/dev/null || true
echo
printf '    运营商后缀 (@cmcc/@chinanet/@unicom/@xn，没有直接回车): '; read -r DOMAIN

[ -n "$PORTAL" ] || { echo "认证地址不能为空"; exit 1; }
[ -n "$USER" ] || { echo "账号不能为空"; exit 1; }
[ -n "$PASS" ] || { echo "密码不能为空"; exit 1; }

mkdir -p "$TARGET"
cat > "$TARGET/srun.conf" <<EOF
PORTAL=$PORTAL
AC_ID=${AC_ID:-1}
USERNAME=$USER
PASSWORD=$PASS
DOMAIN=$DOMAIN
NIGHT_START=23:30
NIGHT_END=06:00
EOF
chmod 600 "$TARGET/srun.conf"

echo "==> 3/4 安装文件"
cp "$DIR/srun_auth.py" "$TARGET/srun_auth.py"
chmod 700 "$TARGET/srun_auth.py"
cp "$DIR/files/srun.init" /etc/init.d/srun
chmod 755 /etc/init.d/srun

echo "==> 4/4 启动服务"
/etc/init.d/srun enable
/etc/init.d/srun restart
sleep 3

echo
echo "===== 当前状态 ====="
python3 "$TARGET/srun_auth.py" --status || true

echo
echo "===== 安装完成 ====="
echo "查看日志: cat /tmp/srun.log"
echo "查看状态: python3 $TARGET/srun_auth.py --status"
