# 容器部署指南（Ubuntu 22.04）

本文档面向 **Ubuntu 22.04 LTS** 上的容器化部署。应用镜像基于
`python:3.12-slim-bookworm`，自带 Python 运行时与零构建前端，宿主机不需要安装
Python 3.12；只需 Docker Engine、Compose v2 插件和约 1 GB 以上可用磁盘空间。

> 默认只把应用监听在服务器回环地址 `127.0.0.1:8000`，由 Nginx 负责对外提供
> HTTPS。这样数据库和管理后台不会直接暴露到公网。

## 1. 准备 Ubuntu 22.04

```bash
sudo apt-get update
sudo apt-get install -y git ca-certificates curl
```

如果服务器尚未安装 Docker，在项目根目录执行官方仓库安装脚本：

```bash
sudo bash deploy/ubuntu22/install-docker.sh
```

脚本会安装 Docker Engine、Buildx 和 `docker compose` 插件，并把执行 `sudo`
的普通用户加入 `docker` 组。**退出 SSH 并重新登录**后，组权限才会生效。确认：

```bash
docker --version
docker compose version
```

`docker` 组权限等同于 root 权限，只应授予需要管理容器的用户。

## 2. 获取代码并启动

```bash
git clone https://github.com/Zoku-777/ExcelVersionManagement.git
cd ExcelVersionManagement
bash deploy/deploy.sh up
```

首次执行会：

1. 从 `.env.example` 生成本地 `.env`（权限 `600`），随机生成 JWT 密钥和管理员初始密码；
2. 构建镜像并启动 `evm` 服务；
3. 在输出中显示一次管理员初始密码。

请立即保存输出的管理员账号和密码，并按下方提示登录后修改密码。之后再次执行
`bash deploy/deploy.sh up` 不会重新生成密钥或重置密码。

常用管理命令：

```bash
bash deploy/deploy.sh status          # 容器和健康状态
bash deploy/deploy.sh logs            # 跟随日志
bash deploy/deploy.sh restart         # 重启应用
bash deploy/deploy.sh update          # 拉取最新基础镜像并重建、重启
bash deploy/deploy.sh down            # 停止并删除容器，数据卷保留
```

在本机验证：

```bash
curl -fsS http://127.0.0.1:8000/api/health
# {"status":"ok","version":"0.1.0"}
```

## 3. 配置访问方式

### 方式 A：域名 + Nginx + HTTPS（推荐）

Docker 保持默认的 `EVM_BIND_ADDRESS=127.0.0.1`。在宿主机上安装 Nginx 和 Certbot：

```bash
sudo apt-get install -y nginx certbot python3-certbot-nginx
```

参考 [nginx 配置模板](.bash deploy/nginx/evm.conf.example)，将模板中的
`evm.example.com` 改为实际域名，再启用站点：

```bash
sudo cp deploy/nginx/evm.conf.example /etc/nginx/sites-available/evm
sudo sed -i 's/evm.example.com/你自己的域名/g' /etc/nginx/sites-available/evm
sudo ln -sf /etc/nginx/sites-available/evm /etc/nginx/sites-enabled/evm
sudo nginx -t
sudo systemctl reload nginx
sudo certbot --nginx -d 你自己的域名
```

如果修改了 `EVM_MAX_UPLOAD_MB`，请同时把 Nginx 的 `client_max_body_size` 调到
略大于该值（默认 50 MB，对应模板中的 60m）。Certbot 会自动安装续期定时任务。

### 方式 B：通过 SSH 隧道临时访问

不开放公网端口，在自己的电脑上执行：

```bash
ssh -N -L 8000:127.0.0.1:8000 用户名@服务器地址
```

然后在浏览器打开 `http://127.0.0.1:8000`。保持 SSH 会话打开即可，最后记得在页面
中修改管理员密码。

### 方式 C：局域网直接访问

只有确实需要时才把端口直接暴露到网络：

```bash
sed -i 's/^EVM_BIND_ADDRESS=.*/EVM_BIND_ADDRESS=0.0.0.0/' .env
docker compose up -d
```

随后在服务器防火墙中仅放行可信网段到 `EVM_PUBLISH_PORT`（默认 8000）的 TCP
访问，例如使用 UFW。不要在公网上用未加密的 HTTP 直接暴露登录口令；正式域名
部署请使用方式 A。

## 4. 手动使用 Docker Compose

不使用辅助脚本时，必须显式创建并填写 `.env`。`.env.example` 中两个必填密钥为空，
Compose 会拒绝启动，避免误用固定默认密码：

```bash
cp .env.example .env
chmod 600 .env
sed -i "s/^EVM_SECRET_KEY=.*/EVM_SECRET_KEY=$(openssl rand -hex 32)/" .env
sed -i "s/^EVM_ADMIN_PASSWORD=.*/EVM_ADMIN_PASSWORD=$(openssl rand -hex 16)/" .env

# 查看解析后的配置（不会启动服务）
docker compose config

docker compose up -d --build
docker compose ps
docker compose logs -f evm
```

`.env` 已被 `.gitignore` 忽略，不要提交、截图或发送到聊天工具。修改应用配置后
执行 `docker compose up -d` 即可；修改 `requirements.txt`、`Dockerfile` 或应用
代码后需要 `--build`。

## 5. 环境变量

| 变量 | 默认值（compose） | 说明 |
| --- | --- | --- |
| `EVM_SECRET_KEY` | 无，必填 | JWT 签名密钥，建议至少 32 字节随机值；更换后所有已登录会话失效 |
| `EVM_ADMIN_PASSWORD` | 无，必填 | 首次启动创建管理员时使用；之后不会覆盖已修改的密码 |
| `EVM_ADMIN_USERNAME` | `Admin` | 内置管理员账号名，默认 `Admin`；不要随意更改 |
| `EVM_BIND_ADDRESS` | `127.0.0.1` | 宿主机监听地址；`0.0.0.0` 才会直接暴露到网络 |
| `EVM_PUBLISH_PORT` | `8000` | 宿主机映射端口；容器内始终是 8000 |
| `EVM_TOKEN_EXPIRE_MINUTES` | `720` | 登录令牌有效期（分钟） |
| `EVM_MAX_UPLOAD_MB` | `50` | 单次上传大小上限（MB），反向代理需同步调整 |
| `EVM_MAX_SHEET_ROWS` | `200000` | 单个工作表最大解析行数 |
| `EVM_MAX_LOG_DETAILS` | `200` | 单条日志保存的修改明细上限 |
| `EVM_DIFF_SMART_LIMIT` | `20000` | 超过该行数时改用快速 diff 算法 |
| `EVM_LOG_LEVEL` | `info` | Uvicorn 日志级别 |
| `EVM_IMAGE` / `EVM_VERSION` | `excel-version-management` / `latest` | 本地构建镜像的名称和标签 |
| `PIP_INDEX_URL` | `https://pypi.org/simple` | 构建镜像时使用的 PyPI 源，国内可换成镜像站 |

管理员初始密码只在首次建库时生效。登录后请在「个人设置 → 修改密码」中更换。
容器入口会检查 `EVM_SECRET_KEY` 与 `EVM_ADMIN_PASSWORD` 非空，即使绕过 Compose
直接 `docker run`，也不会退回应用内置的开发默认值。

## 6. 数据、升级与回滚

SQLite 数据库和全部 `.xlsx` 版本快照都在命名卷 `evm-data` 中，容器内路径为
`/data`。实际 Docker 卷名通常是 `<项目目录名>_evm-data`，可用
`docker volume ls` 查看。

```bash
docker compose down       # 保留数据卷
docker compose down -v    # 同时删除数据卷！仅在确认不需要数据时使用
```

升级前先备份，再重建镜像：

```bash
git pull
bash deploy/backup.sh
bash deploy/deploy.sh update
```

数据库结构在应用启动时自动补齐。**不要删除数据卷来升级**。如果确实需要回到旧版
代码，切回上一个 Git 提交或标签后执行 `bash deploy/deploy.sh up`；跨版本降级前建议
先在测试环境验证，并保留升级前备份。

如果要改用宿主机目录绑定数据，把 `compose.yaml` 的卷映射改为绝对路径，例如
`/srv/evm/data:/data`。容器启动时会以 root 修正 `/data` 的属主，再降权为 UID/GID
`10001:10001` 运行应用，因此旧卷升级后不会因权限问题无法写入。

## 7. 备份与恢复

创建在线备份会使用 SQLite 的 backup API 导出一致性数据库，并打包全部工作簿快照；
应用无需停机：

```bash
bash deploy/backup.sh
# 备份默认写入 ./backups/evm-backup-<UTC时间>.tar.gz（仅当前用户可读）
```

可设置 `EVM_BACKUP_DIR` 指向其他备份目录，例如独立磁盘挂载点。定时任务示例
（路径按实际项目目录修改）：

```cron
0 3 * * * cd /opt/ExcelVersionManagement && bash deploy/backup.sh >> /var/log/evm-backup.log 2>&1
```

请把备份复制到另一台机器或对象存储，并定期验证能够解包恢复。恢复会**替换当前
数据库和全部快照**，需要手动输入 `RESTORE` 确认：

```bash
bash deploy/backup.sh                       # 先在需要时备份当前数据
bash deploy/restore.sh "$(ls -1t backups/evm-backup-*.tar.gz | head -n 1)"
docker compose ps
```

恢复时应用会短暂停止。脚本会清除旧的 SQLite `-wal` / `-shm` 文件，避免新旧数据
混用；若恢复命令失败，会尝试重新启动旧容器，但失败率最高的阶段是覆盖数据，
因此仍建议保留多份异地备份。

## 8. 安全与运维检查

- 生产环境使用 HTTPS（Nginx + Certbot），并保持 `EVM_BIND_ADDRESS=127.0.0.1`。
- `.env` 权限设为 `600`，不要放进 Git、镜像、工单或聊天记录；泄露后更换
  `EVM_SECRET_KEY` 和数据库中的管理员密码。
- 首次登录后立即修改管理员密码，按最小权限为成员分配角色。
- 不要把 Docker socket、数据目录或备份目录暴露给不可信用户；`docker` 组等同于 root。
- 定期执行备份并做恢复演练，监控磁盘空间和 `/api/health`。
- 升级 Docker 基础镜像后执行 `bash deploy/deploy.sh update`，并重新跑测试。

## 9. 常见问题

**Compose 提示 `EVM_SECRET_KEY is required` / `EVM_ADMIN_PASSWORD is required`**

`.env` 不存在或两个变量为空。执行 `bash deploy/deploy.sh up` 自动生成，或按第 4 节
手动填写。两个值必须是非空字符串。

**端口 8000 已被占用**

修改 `.env` 的 `EVM_PUBLISH_PORT`，同时更新 Nginx `proxy_pass` 中的端口，然后执行
`docker compose up -d`。

**容器显示 `unhealthy`**

```bash
docker compose ps
docker compose logs --tail=200 evm
docker inspect --format '{{json .State.Health}}' "$(docker compose ps -q evm)"
```

确认 `.env` 中变量有效、数据目录可写且磁盘未满，然后重新启动。

**上传大文件返回 413**

同时调大 `.env` 的 `EVM_MAX_UPLOAD_MB` 与 Nginx 的 `client_max_body_size`，然后
`docker compose up -d`（无需重建镜像）并重载 Nginx。

**升级后提示权限不足**

新镜像入口会以 root 修正 `/data` 属主后切换到 UID `10001`。如曾手动修改镜像或
卷权限，可停服务后执行：

```bash
docker compose stop evm
docker compose run --rm --no-deps --user 0:0 --entrypoint sh evm \
  -c 'chown -R 10001:10001 /data'
docker compose start evm
```
