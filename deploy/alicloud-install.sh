#!/usr/bin/env bash
# =============================================================================
# 云信通短信平台 —— 阿里云单机一键安装（Ubuntu 22.04 / 24.04）
#
# 用法（在服务器上以 sudo 执行）：
#   curl -fsSL https://raw.githubusercontent.com/ilaodai/sms-platform/main/deploy/alicloud-install.sh | sudo bash
#
# 默认行为：
#   1. 内存不足 4G 且无 swap 时创建 2G swap（构建前端时防止 OOM）
#   2. 安装 Docker（已装则跳过）
#   3. 拉代码到 /opt/sms，生成 .env（随机 SECRET_KEY、随机超管口令）
#   4. 只起 api 容器，并绑定到 127.0.0.1:8000（不占用 80 端口）
#   5. 在宿主机 nginx 追加站点配置，反代到 127.0.0.1:8000
#   6. 健康检查通过后打印访问地址与超管口令
#
# 可选环境变量：
#   SMS_DOMAIN=your.domain.com   配置域名（不填则用 IP 直连）
#   SMS_DIR=/opt/sms             安装目录
#   SMS_REPO=<git 仓库地址>       自定义仓库
# 注意：本脚本不会自动申请 HTTPS 证书，见文件末尾提示。
# =============================================================================
set -euo pipefail

SMS_DIR="${SMS_DIR:-/opt/sms}"
SMS_REPO="${SMS_REPO:-https://github.com/ilaodai/sms-platform.git}"
SMS_DOMAIN="${SMS_DOMAIN:-}"
NGINX_CONF="/etc/nginx/conf.d/sms-platform.conf"

log() { echo -e "\033[1;36m[安装]\033[0m $*"; }
warn() { echo -e "\033[1;33m[注意]\033[0m $*"; }
die() { echo -e "\033[1;31m[失败]\033[0m $*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "请用 sudo 执行"

# ---------- 1. swap（2C/3.5G 构建前端时容易内存不足） ----------
mem_kb=$(awk '/MemTotal/{print $2}' /proc/meminfo)
swap_kb=$(awk '/SwapTotal/{print $2}' /proc/meminfo)
if [ "$mem_kb" -lt 4200000 ] && [ "$swap_kb" -lt 1048576 ]; then
  log "内存 ${mem_kb}KB 且无 swap，创建 2G swap"
  fallocate -l 2G /swapfile 2>/dev/null || dd if=/dev/zero of=/swapfile bs=1M count=2048 status=none
  chmod 600 /swapfile
  mkswap /swapfile >/dev/null
  swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# ---------- 2. Docker ----------
if command -v docker >/dev/null 2>&1; then
  log "Docker 已安装：$(docker --version)"
else
  log "安装 Docker（阿里云镜像源）"
  curl -fsSL https://get.docker.com | bash -s docker --mirror Aliyun
  systemctl enable --now docker
fi
docker compose version >/dev/null 2>&1 || die "未找到 docker compose 插件，请确认 Docker 版本 ≥ 20.10"

# ---------- 3. 代码 ----------
if [ -d "$SMS_DIR/.git" ]; then
  log "目录已存在，拉取最新代码"
  git -C "$SMS_DIR" pull --ff-only
else
  command -v git >/dev/null 2>&1 || apt-get install -y git
  log "克隆代码到 $SMS_DIR"
  git clone "$SMS_REPO" "$SMS_DIR"
fi
cd "$SMS_DIR"

# ---------- 4. .env ----------
if [ -f .env ]; then
  warn ".env 已存在，保留原配置不覆盖"
else
  log "生成 .env"
  cp .env.example .env
  secret=$(openssl rand -hex 32)
  admin_pwd=$(openssl rand -base64 18 | tr -d '/+=' | cut -c1-16)
  sed -i "s|^SECRET_KEY=.*|SECRET_KEY=${secret}|" .env
  sed -i "s|^ADMIN_PASSWORD=.*|ADMIN_PASSWORD=${admin_pwd}|" .env
  sed -i "s|^APP_ENV=.*|APP_ENV=production|" .env
  # 单机小内存场景先用 SQLite（数据落在 ./backend/data，已持久化）；
  # 规模上来后改 DATABASE_URL 到 PostgreSQL 即可，业务代码无需改动
  sed -i "s|^DATABASE_URL=.*|DATABASE_URL=sqlite:////app/backend/data/sms.db|" .env
  echo "$admin_pwd" > /root/sms-admin-password.txt
  chmod 600 /root/sms-admin-password.txt
fi

# 容器内以 uid 10001 运行，绑定挂载目录属主必须匹配
mkdir -p backend/data backup
chown -R 10001:10001 backend/data

# ---------- 5. 端口只绑定回环，避免绕过 nginx 直接暴露 ----------
cat > docker-compose.override.yml <<'YAML'
# 由 deploy/alicloud-install.sh 生成：只监听 127.0.0.1，公网流量统一走宿主机 nginx
services:
  api:
    ports:
      - "127.0.0.1:8000:8000"
YAML

log "构建并启动容器（首次约 5-10 分钟）"
docker compose up -d --build

log "等待健康检查"
for i in $(seq 1 40); do
  if curl -fsS -m 3 http://127.0.0.1:8000/api/health >/dev/null 2>&1; then
    log "应用已启动：$(curl -fsS -m 3 http://127.0.0.1:8000/api/health)"
    break
  fi
  [ "$i" -eq 40 ] && die "启动超时，请执行 cd $SMS_DIR && docker compose logs --tail=100 api 查看日志"
  sleep 5
done

# ---------- 6. 宿主机 nginx 反代 ----------
server_name="${SMS_DOMAIN:-_}"
cat > "$NGINX_CONF" <<NGINX
# 由 deploy/alicloud-install.sh 生成
server {
    listen 80;
    server_name ${server_name};
    client_max_body_size 20m;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 120s;
    }

    location /assets/ {
        proxy_pass http://127.0.0.1:8000;
        expires 30d;
        add_header Cache-Control "public, max-age=2592000";
    }
}
NGINX

nginx -t >/dev/null 2>&1 || die "nginx 配置校验失败，请检查 $NGINX_CONF"
systemctl reload nginx
log "nginx 已加载站点配置"

# ---------- 7. 汇总 ----------
ip=$(curl -fsS -m 5 https://api.ipify.org 2>/dev/null || hostname -I | awk '{print $1}')
echo
echo "============================================================"
echo " 部署完成"
echo "============================================================"
echo " 访问地址 : http://${SMS_DOMAIN:-$ip}"
echo " 超管账号 : admin"
if [ -f /root/sms-admin-password.txt ]; then
  echo " 超管口令 : $(cat /root/sms-admin-password.txt)"
  echo "            （已存于 /root/sms-admin-password.txt，登录后请立即修改）"
fi
echo " 安装目录 : $SMS_DIR"
echo " 数据目录 : $SMS_DIR/backend/data"
echo
echo " 常用命令："
echo "   查看日志 : cd $SMS_DIR && docker compose logs -f api"
echo "   重启服务 : cd $SMS_DIR && docker compose restart api"
echo "   更新版本 : cd $SMS_DIR && git pull && docker compose up -d --build"
echo
echo " 建议接下来："
echo "   1) 登录后立即改超管口令，并开启二次验证"
echo "   2) 配置每日备份：0 3 * * * cd $SMS_DIR && ./scripts/backup.sh >> /var/log/sms-backup.log 2>&1"
echo "   3) 备案通过后配 HTTPS：apt install -y certbot python3-certbot-nginx && certbot --nginx -d 你的域名"
echo "============================================================"
