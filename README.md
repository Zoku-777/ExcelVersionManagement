# Excel 版本管理 · Excel Version Management

一个用于集中管理 Excel 项目、版本快照与变更记录的轻量级 Web 应用。
后端使用 **Python 3.12 + FastAPI + SQLAlchemy + SQLite**，前端为**零构建步骤**的原生
ES Module 单页应用（HTML + CSS + JavaScript），开箱即用，可直接以 Docker 容器部署。
容器版主要面向 **Ubuntu 22.04**，部署步骤见 [容器部署指南](docs/DEPLOYMENT.md)。

- 中英双语界面，可随时切换
- 用户 / 角色 / 权限三级权限模型，内置初始 `Admin` 账号（用户名固定，仅密码可重置）
- 每个项目保存完整版本历史，可下载或一键回滚任意历史版本
- 支持**网页端逐格编辑** Excel 数据，也支持**重新上传**整份文件
- 每次变更都有审计日志（谁、何时、以何种方式、改了什么）

---

## 目录

- [Excel 版本管理 · Excel Version Management](#excel-版本管理--excel-version-management)
  - [目录](#目录)
  - [功能总览](#功能总览)
  - [快速开始](#快速开始)
  - [Docker 部署](#docker-部署)
  - [Ubuntu 22.04 容器部署指南](docs/DEPLOYMENT.md)
  - [环境变量](#环境变量)
  - [默认账号](#默认账号)
  - [权限模型](#权限模型)
  - [API 概览](#api-概览)
    - [认证](#认证)
    - [用户](#用户)
    - [角色与权限](#角色与权限)
    - [项目、工作表与版本](#项目工作表与版本)
  - [前端页面与路由](#前端页面与路由)
  - [数据库设计](#数据库设计)
    - [单元格值编码](#单元格值编码)
  - [项目结构](#项目结构)
  - [测试](#测试)
  - [License](#license)

---

## 功能总览

对应需求逐条落地：

| #    | 需求                                         | 实现                                                                                                                                                                         |
| ---- | -------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1    | **用户管理**（含初始 admin）                 | `users` 表 + `/api/users`；首次启动自动创建 `Admin` 用户与 `manager/editor/viewer` 三个角色（`app/seed.py`）。新建用户默认 `manager` 且默认启用，启用 / 停用在列表里一键切换 |
| 2    | **用户权限管理**                             | `roles` 表以 JSON 数组保存 8 个权限码（能力 + 范围，含蕴含闭包），`manager` 为唯一的系统角色（不可改名 / 不可删除 / 恒为全部 8 项权限）；用户可绑定任意自定义角色            |
| 3    | **创建 Excel 版本管理项目**                  | `POST /api/projects`，支持负责人、描述、归档状态；创建即写入一条 `project_created` 日志                                                                                      |
| 4    | **上传初始 Excel 文件**                      | `POST /api/projects/{id}/upload`（`.xlsx` / `.xlsm`，默认上限 50 MB）。解析后写入 `sheets.rows_json`，并把原文件**原样**保存为 `v0001` 快照                                  |
| 5    | **记录用户对 Excel 的修改**                  | 网页编辑（`PUT .../sheets/{sid}`）与重新上传（`POST .../upload`）都会：计算单元格级 diff → 生成 `change_logs` 记录 → 写入 `vNNNN.xlsx` 不可变快照 → 递增版本号               |
| 页 1 | **中英切换**                                 | `app/static/js/i18n.js` 内的扁平词典（zh / en），`localStorage['evm.lang']` 持久化，切换后即时重绘当前视图                                                                   |
| 页 2 | **用户管理 / 项目管理两大板块**              | 侧边栏按权限动态显隐；后端每个接口独立校验权限，前端隐藏仅为体验优化                                                                                                         |
| 页 3 | **项目日志独立页面**（最多 10 条，超出省略） | `#/logs` 调用 `GET /api/activity`，支持项目 / 关键词 / 提交备注 / 日期区间筛选与重置；每条最多展示 5 处修改，超出显示「另有 N 条省略」，点「查看详情」可看完整明细           |
| 页 4 | **网页端查看与修改 Excel 数据**              | 项目详情内多工作表网格编辑器，支持增删行、逐格编辑，保存时按列类型自动还原（`"20.5"` → `20.5`），日期/时间以标记形式保真                                                     |
| 页 5 | **导入导出**                                 | 任意页面可导出当前项目（`GET /api/projects/{id}/export`）或下载历史快照（`GET .../versions/{vid}/download`），全部由后端实时生成 xlsx                                        |
| 部署 | **Docker 容器运行**                          | 提供的 `Dockerfile` + `compose.yaml` 多阶段构建、非 root 运行、数据卷和健康检查；附带 Ubuntu 22.04 安装、部署、备份恢复脚本与 Nginx 模板                                          |

其它内置能力：

- **版本备注（类似 Git 提交信息）**：网页编辑保存、文件上传、单表导入、版本回滚、新建项目以及项目列表的快捷导入，都会先弹出备注输入框（可留空），备注写入版本与变更日志，并同时出现在「变更日志」标签页与全局日志页，可按备注单独搜索。
- **项目归档（只读锁）**：把项目状态改为 `archived` 后，所有会改动数据的接口都会返回 `409 project.archived`，详情页顶部会出现橙色「已归档」徽标与只读提示条，编辑类按钮（上传、新增 / 重命名 / 删除工作表、保存单元格、回滚）全部隐藏；查看、导出与下载不受影响，改回 `active` 即可恢复编辑。状态文案随中英切换，列表页也可按状态筛选。
- **版本回滚**：`POST /api/projects/{id}/versions/{vid}/restore`，回滚本身也会产生新版本与新日志（不会丢失历史）；备注留空时自动填充 `vNNNN` 作为回滚来源标记。
- **审计日志**：记录 `source`（`initial` / `upload` / `web` / `restore` / `system`）与 `action`（`project_created` / `initial_upload` / `file_upload` / `web_edit` / `sheet_deleted` / `sheet_renamed` / `version_restore`），并附带单元格级明细与统计（新增行 / 删除行 / 变更单元格数）；每条日志还会带上该版本的原始文件名。
- **主题切换**：浅色 / 深色，`localStorage['evm.theme']` 持久化。
- **统一的界面控件**：所有按钮统一为「图标 + 文本」，所有搜索与筛选控件（包含下拉框）都带可见标签，任何页面的筛选条件都一目了然。
- **结构化错误**：所有错误统一返回 `{"detail": {"code", "message", "params"}}`，前端按 `code` 查词典渲染提示，因此切换语言后错误提示也会跟着本地化。

---

## 快速开始

本地开发需要 Python **3.12+**，也可以使用 [uv](https://docs.astral.sh/uv/)。

```bash
git clone <repo-url> && cd ExcelVersionManagement

# 方式一：uv（推荐）
uv sync                       # 创建 .venv 并安装依赖

# 方式二：pip（含测试依赖）
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

启动开发服务器：

```bash
.venv/bin/python main.py
# 或等价直接调用 uvicorn
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
```

浏览器打开 <http://localhost:8000>，首次启动会自动建库、建表并写入默认角色与 `Admin` 账号。

常用开发参数（通过环境变量覆盖，见[环境变量](#环境变量)）：

```bash
EVM_PORT=8010 EVM_RELOAD=1 EVM_DATA_DIR=/tmp/evm_dev .venv/bin/python main.py
```

前端没有构建步骤：编辑 `app/static/` 下的文件后刷新浏览器即可（静态资源带 `Cache-Control: no-cache`）。
如需本地验证 ES Module 依赖图没有断链：

```bash
bun build app/static/js/app.js --outfile=/tmp/evm_bundle.js --target=browser
```

---

## Docker 部署

推荐在 Ubuntu 22.04 上使用 Docker Engine + Compose v2 插件部署。完整说明（首次部署、
HTTPS、升级、备份恢复、排障）见 **[Ubuntu 22.04 容器部署指南](docs/DEPLOYMENT.md)**。

最简启动方式：

```bash
# 首次启动：自动生成 .env（随机密钥与管理员初始密码）、构建并启动
bash deploy/deploy.sh up

# 查看状态 / 日志
bash deploy/deploy.sh status
bash deploy/deploy.sh logs
```

默认只绑定宿主机回环地址 `127.0.0.1:8000`，不会直接暴露到公网；可配合 Nginx 和
Certbot 提供 HTTPS，或通过 SSH 隧道访问。需要局域网直连时，在 `.env` 中设置
`EVM_BIND_ADDRESS=0.0.0.0` 并放行防火墙端口。

数据（SQLite 数据库 + 全部 xlsx 快照）保存在命名卷 `evm-data`（容器内 `/data`）。
`docker compose down` 会保留卷，`docker compose down -v` 会连同数据一起删除：

```bash
docker compose down
docker compose down -v   # 仅在确认不需要数据时使用
```

也可以手动创建 `.env` 后直接使用 Compose（`.env.example` 中两个必填密钥为空，
未填写时 Compose 会拒绝启动）：

```bash
cp .env.example .env
chmod 600 .env
# 编辑 .env，填入 EVM_SECRET_KEY 与 EVM_ADMIN_PASSWORD
docker compose up -d --build
```

健康检查：`GET /api/health`（无需登录），镜像与 Compose 均已配置健康检查。备份与恢复
分别使用 `bash deploy/backup.sh` 和 `bash deploy/restore.sh <备份文件>`。

---

## 环境变量

所有配置都由 `app/config.py` 在导入时读取，因此**必须在启动前设置**（测试环境同理，见 `tests/conftest.py`）。

| 变量                       | 默认值                  | 说明                                                                                         |
| -------------------------- | ----------------------- | -------------------------------------------------------------------------------------------- |
| `EVM_DATA_DIR`             | `./data`                | 数据根目录，数据库与项目文件都放在这里（容器内为 `/data`）                                   |
| `EVM_DB_PATH`              | `<EVM_DATA_DIR>/app.db` | SQLite 数据库文件路径                                                                        |
| `EVM_SECRET_KEY`           | 内置开发用常量          | JWT 签名密钥，**生产环境务必随机化**；`compose.yaml` 强制要求非空                             |
| `EVM_ADMIN_USERNAME`       | `Admin`                 | 初始管理员用户名。仅首次启动生效：账号名写入后即固定，只有密码可以重置（登录时不区分大小写） |
| `EVM_ADMIN_PASSWORD`       | `admin123`              | 初始管理员密码，**登录后请立即修改**；Compose 部署强制要求非空                               |
| `EVM_TOKEN_EXPIRE_MINUTES` | `720`                   | 访问令牌有效期（分钟，默认 12 小时）                                                         |
| `EVM_MAX_UPLOAD_MB`        | `50`                    | 单次上传文件大小上限（MB）                                                                   |
| `EVM_MAX_SHEET_ROWS`       | `200000`                | 单个工作表最多解析的行数，超出即拒绝                                                         |
| `EVM_MAX_LOG_DETAILS`      | `200`                   | 单条日志最多保存的明细条数，超出置 `truncated`                                               |
| `EVM_DIFF_SMART_LIMIT`     | `20000`                 | 行数超过该值时改用索引式快速 diff                                                            |
| `EVM_HOST`                 | `0.0.0.0`               | 监听地址                                                                                     |
| `EVM_PORT`                 | `8000`                  | 监听端口                                                                                     |
| `EVM_RELOAD`               | `0`                     | 设为 `1` 开启 uvicorn 热重载（仅开发用）                                                     |
| `EVM_LOG_LEVEL`            | `info`                  | uvicorn 日志级别                                                                             |
| `EVM_BIND_ADDRESS`         | `127.0.0.1`             | 仅 `compose.yaml` 使用：宿主机监听地址；默认只监听回环地址                                   |
| `EVM_PUBLISH_PORT`         | `8000`                  | 仅 `compose.yaml` 使用：宿主机映射端口                                                       |
| `EVM_IMAGE` / `EVM_VERSION` | `excel-version-management` / `latest` | 仅 `compose.yaml` 使用：本地构建镜像名称与标签                                    |
| `PIP_INDEX_URL`            | `https://pypi.org/simple` | 仅镜像构建使用：pip 索引地址，可按网络环境替换为镜像站                                     |

> 上表中的“内置默认值”适用于本地开发和测试。生产环境的 Compose 配置不提供
> `EVM_SECRET_KEY` / `EVM_ADMIN_PASSWORD` 的默认值，必须通过 `.env` 提供随机值。

---

## 默认账号

首次启动会写入：

| 用户名  | 密码       | 角色                            |
| ------- | ---------- | ------------------------------- |
| `Admin` | `admin123` | `manager`（系统角色，全部权限） |

> ⚠️ 生产环境必须通过 `EVM_ADMIN_PASSWORD` 指定初始密码（容器部署脚本会自动生成随机值），或者登录后立刻在「个人设置 → 修改密码」中更换。
> 内置账号受保护：**用户名固定为 `Admin`，不可修改**（登录时不区分大小写，输入 `admin` 同样可以登录），不可改角色、不可停用、不可删除，**只有密码可以重置**。
> 若旧数据库里存在小写 `admin` 账号，首次启动时会自动重命名为 `Admin` 并入 `manager` 角色（升级日志会给出提示）。

---

## 权限模型

权限被拆成 **能力** 与 **范围** 两个维度：能力（`project.view` / `project.edit` / `project.delete`）作用于**自己拥有的项目**，范围（`*_all`）把同一能力扩展到**所有人的项目**。共 8 个权限码，分三组（`app/permissions.py` 的 `PERMISSION_CATALOGUE`，前端据此渲染矩阵）：

| 分组     | 权限码               | 含义                   | 自动包含                             |
| -------- | -------------------- | ---------------------- | ------------------------------------ |
| 用户     | `user.view`          | 查看用户与角色         | —                                    |
| 用户     | `user.edit`          | 管理用户与角色         | `user.view`                          |
| 项目     | `project.view`       | 查看自己拥有的项目     | —                                    |
| 项目     | `project.edit`       | 创建与修改自己的项目   | `project.view`                       |
| 项目     | `project.delete`     | 删除自己的项目         | `project.view`                       |
| 项目范围 | `project.view_all`   | 查看任何人拥有的项目   | `project.view`                       |
| 项目范围 | `project.edit_all`   | 创建与修改所有人的项目 | `project.edit`, `project.view_all`   |
| 项目范围 | `project.delete_all` | 删除所有人的项目       | `project.delete`, `project.view_all` |

两条蕴含规则让「不自洽」的角色无法被保存：**写权限必然带来读权限**（`edit` / `delete` ⇒ `view`），**范围权限必然带来对应的能力**（`*_all` ⇒ 同名能力 + `view_all`）。`app/permissions.py` 的 `expand_permissions()` 会在**写入与读出角色时都求一次传递闭包**，所以目录里列出的 `implies` 同时也是接口真正执行的规则，前端角色编辑器直接读取同一份规则来联动勾选框。

注意 `project.delete` **不**蕴含 `project.edit`：删除和修改是两种不同的授权，这样才能表达出「可以删帖但不能改帖」的角色（例如只持有 `project.view_all` + `project.delete_all` 的审核员）。

首次启动写入的角色：

| 角色      | 系统角色 | 权限                                                             |
| --------- | -------- | ---------------------------------------------------------------- |
| `manager` | ✅        | 全部 8 项（只读锁定：不可改名 / 不可改权限 / 不可删除）          |
| `editor`  | —        | `project.view`, `project.edit`, `project.delete`（仅自己的项目） |
| `viewer`  | —        | `project.view`                                                   |

角色与用户规则：

- **不存在单独的 `admin` 角色**：早期版本里它与 `manager` 权限完全相同，因此已合并进 `manager`——「管理员」与「经理」的区别只在于内置账号的名字。
- `manager` 是唯一的**系统角色**，恒等于全部 8 项权限，启动时由 `app/seed.py` 强制回写，因此权限永远不会漂移，同时不可改名 / 不可删除；内置 `Admin` 账号就持有该角色。
- 若旧库中仍存在 `admin` 角色，启动时会把所有属于它的账号改挂到 `manager` 并删除该角色（手工创建的同名非系统角色不受影响）。
- **升级旧库时只会补足、不会削减权限**：`app/seed.py` 的 `_upgrade_builtin_roles()` 仅当内置角色仍是「上一个版本原样写入的那一组权限」时才把它升级到当前定义（例如给 `editor` 补上 `project.delete`）；一旦管理员手工调整过该角色，升级就会跳过它。
- **新建用户默认分配 `manager` 角色**（`permissions.DEFAULT_USER_ROLE`），不存在「未分配角色」的用户；内置账号只在库中缺失时才会被重建。
- **启用 / 停用在用户列表里用一个按钮切换**（`PATCH /api/users/{id}` 的 `is_active`），编辑弹窗不再包含状态字段；系统账号与当前登录账号自身不可停用。
- **用户名一旦创建即不可修改**（修改会被拒绝为 `400 user.username_locked`），以保证审计日志与归属关系稳定。
- 角色权限以**排序去重后的 JSON 数组**保存，比较时无需关心顺序。
- 项目可见性：拥有 `project.view_all` 可看所有人的项目，否则仅能看到自己拥有的项目。
- **不可见、不可编辑与不可删除的项目一律返回 `404 project.not_found`**（而非 403），避免通过状态码泄露项目是否存在；列表 / 详情接口同时返回 `can_edit`、`can_delete` 与 `can_write`，前端据此决定是否显示上传、删除与单元格编辑。

项目状态（`projects.status`）：

- `active`（进行中）与 `archived`（已归档）两种取值，由 `PATCH /api/projects/{id}` 切换；状态值本身是机器可读的枚举，中英文文案分别由前端的 `projects.statusActive` / `projects.statusArchived` 提供。
- **`archived` 是真正的只读锁**：上传覆盖、导入工作表、新增 / 重命名 / 删除工作表、保存单元格、回滚版本这些会生成新版本或改动数据的接口一律返回 `409 project.archived`；前端相应地隐藏或禁用这些按钮。
- 归档**不是权限变更**：项目仍可查看、导出与下载历史版本，仍可重命名、删除、以及把状态改回 `active` 来继续编辑。
- `GET /api/projects` 支持 `status=active|archived` 筛选，列表页顶部有「按状态筛选」下拉框，并单独展示一列状态徽标。
- 删除仍被用户使用的角色返回 `409 role.in_use`；删除仍拥有项目的用户返回 `409 user.has_projects`。
- 传入目录之外的权限码返回 `400 role.unknown_permission`（不会静默丢弃）。

---

## API 概览

所有接口以 `/api` 为前缀，除 `GET /api/health` 外均需 `Authorization: Bearer <token>`。
列表接口统一返回 `{"total", "page", "size", "items"}`；`/api/roles` 与 `/api/users/options` 直接返回数组。

### 认证

| 方法 | 路径                        | 说明               |
| ---- | --------------------------- | ------------------ |
| POST | `/api/auth/login`           | 用户名密码换取 JWT |
| GET  | `/api/auth/me`              | 当前用户与权限     |
| POST | `/api/auth/change-password` | 修改自己的密码     |

> 登录时**用户名不区分大小写**（`Admin` / `admin` 均可登录内置管理员账号）。

### 用户

| 方法                 | 路径                       | 说明                                                                                                             |
| -------------------- | -------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| GET / POST           | `/api/users`               | 列表（`page`/`size`/`q`/`role_id`/`is_active`）/ 新建（`role_id` 省略时默认 `manager`，`is_active` 默认 `true`） |
| GET                  | `/api/users/options`       | 精简的用户下拉选项（仅需 `project.view`）                                                                        |
| GET / PATCH / DELETE | `/api/users/{id}`          | 详情 / 更新（改 `is_active` 即列表中的启用 / 停用按钮）/ 删除；改用户名返回 `400 user.username_locked`           |
| POST                 | `/api/users/{id}/password` | 管理员重置密码（系统账号仅支持此操作）                                                                           |
| GET                  | `/api/users/{id}/projects` | 该用户拥有的项目                                                                                                 |

### 角色与权限

| 方法           | 路径               | 说明                                               |
| -------------- | ------------------ | -------------------------------------------------- |
| GET            | `/api/permissions` | 权限目录（含分组、说明与蕴含规则）                 |
| GET            | `/api/roles`       | 角色列表（含 `user_count`），任意已登录用户可读    |
| POST           | `/api/roles`       | 新建角色（需 `user.edit`，权限码会先求闭包再入库） |
| PATCH / DELETE | `/api/roles/{id}`  | 更新 / 删除（系统角色与在用角色受限）              |

### 项目、工作表与版本

| 方法                 | 路径                                         | 说明                                                                                                                                 |
| -------------------- | -------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| GET                  | `/api/projects`                              | 项目列表，含 `can_edit`、`can_delete`、`latest_log`、`log_count`                                                                     |
| GET                  | `/api/projects/options`                      | 精简的项目下拉选项 `[{"id", "name"}]`（需 `project.view`）                                                                           |
| POST                 | `/api/projects`                              | 新建项目                                                                                                                             |
| GET / PATCH / DELETE | `/api/projects/{id}`                         | 详情（含 `can_edit`/`can_delete`）/ 更新元数据与归档（需 `project.edit`[`_all`]）/ 删除（需 `project.delete`[`_all`]，连带删除快照） |
| GET                  | `/api/activity`                              | 日志总览（`limit` 默认 5、最大 50；`project_id`、`q`、`comment`、`date_from`、`date_to` 均可选；`q` 同时匹配明细与备注）             |
| GET                  | `/api/projects/{id}/logs`                    | 该项目分页日志（同样支持 `q` 与 `comment`）                                                                                          |
| POST                 | `/api/projects/{id}/upload`                  | 上传初始文件（`replace=false`）或替换内容（`replace=true`）                                                                          |
| GET                  | `/api/projects/{id}/export`                  | 导出当前内容为 xlsx                                                                                                                  |
| GET                  | `/api/projects/{id}/versions`                | 版本列表                                                                                                                             |
| GET                  | `/api/projects/{id}/versions/{vid}/download` | 下载历史快照（缺失返回 `410 version.snapshot_missing`）                                                                              |
| POST                 | `/api/projects/{id}/versions/{vid}/restore`  | 回滚到指定版本                                                                                                                       |
| GET / POST           | `/api/projects/{id}/sheets`                  | 工作表列表 / 新建（新建时种子行为 `[["Column 1"]]`）                                                                                 |
| GET                  | `/api/projects/{id}/sheets/{sid}`            | 读取单元格数据（支持 `offset`/`limit`）                                                                                              |
| PUT                  | `/api/projects/{id}/sheets/{sid}`            | 保存整表内容；内容未变化时返回 `{"ok": true, "changed": false}` 且不产生新版本                                                       |
| PATCH / DELETE       | `/api/projects/{id}/sheets/{sid}`            | 重命名 / 删除（最后一个工作表不可删除，返回 `400 sheet.last_sheet`）                                                                 |
| GET                  | `/api/health`                                | 公开健康检查                                                                                                                         |
| GET                  | `/api/meta`                                  | 版本、语种与权限目录等元信息                                                                                                         |

错误响应统一为：

```json
{ "detail": { "code": "file.too_large", "message": "...", "params": { "max_mb": 50 } } }
```

---

## 前端页面与路由

前端是零构建的原生 ES Module SPA（`app/static/js`），由 `app.js` 里的 hash 路由表驱动，
侧边栏入口按权限动态显隐：

| 路由              | 页面     | 需要的权限     | 说明                                                                               |
| ----------------- | -------- | -------------- | ---------------------------------------------------------------------------------- |
| `#/projects`      | 项目管理 | `project.view` | 只保留筛选条件（项目名称 / 所有者）+ 项目表格，可导入导出                          |
| `#/projects/{id}` | 项目详情 | `project.view` | 概览 / 数据编辑 / 版本历史 / 变更日志 四个标签页                                   |
| `#/logs`          | 项目日志 | `project.view` | 独立的日志总览页：项目、修改内容、提交备注、修改日期区间筛选 + 重置按钮            |
| `#/users`         | 用户管理 | `user.view`    | 关键词 / 角色 / 状态筛选；列表内一键启用 / 停用（新建用户默认 `manager` + 已启用） |
| `#/roles`         | 角色权限 | `user.view`    | 角色列表与权限勾选（系统角色的删除与编辑入口禁用）                                 |
| `#/profile`       | 个人设置 | 登录即可       | 个人信息、权限清单、修改密码                                                       |

界面约定：

- 所有按钮统一为**图标 + 文本**（`ui.js` 的 `btn()` / `linkBtn()` 生成）。
- 所有搜索与筛选控件都使用 `filterField()` 包一层可见标签（包含 `<select>` 下拉框）。

---

## 数据库设计

SQLite（WAL 模式）。核心取舍：

- **工作簿内容以 JSON 矩阵存储**（`sheets.rows_json`）而不是把每个单元格拆成一行。
  单表读取即可还原整张表，避免十万行级别的行展开与 join；单元格写入只需重写一张工作表的 JSON 并整体更新该行。
- **版本快照是文件而非数据库行**：每次变更都写出 `data/projects/{project_id}/vNNNN.xlsx`（不可变，只写不覆盖）。
  回滚 = 读取历史快照重建 JSON 矩阵并生成**新**版本，历史永不丢失，下载历史版本也只是文件流。
- **日志明细有上限**：`change_logs.details_json` 最多 `MAX_LOG_DETAILS` 条，超出置 `truncated`；
  同时冗余保存 `stats`（`{"cells", "rows_added", "rows_deleted"}`）与 `change_count`，列表页无需展开 JSON。
- **冗余计数**：`projects.sheet_count` / `row_count` / `current_version_no` 由写入路径统一维护（`sync_counters`），
  列表页与详情页无需聚合查询。
- **索引**：`users(username)` 唯一、`projects(owner_id)`、`sheets(project_id, name)` 唯一、
  `project_versions(project_id, version_no)`、`change_logs(project_id, created_at)`。
- **连接参数**：`foreign_keys=ON`、`journal_mode=WAL`、`synchronous=NORMAL`、`busy_timeout=30000`，
  读写并发下不阻塞请求。

### 版本编号

版本号统一显示为 **`v0001` … `v9999`：至少 4 位、左侧补零**，初版即 `v0001`（项目刚建好、还没上传时是 `v0000`）。

- 数据库里存的始终是**整数** `version_no`，补零只发生在展示层与文件名上（`versioning.version_label()`）。
  这样排序、`(project_id, version_no)` 唯一约束、`current_version_no += 1` 都不需要改，也不用担心字符串排序把 `v10` 排在 `v9` 前面。
- 超过 9999 时标签自然变长（`v10000`），不会回绕。
- 快照文件名同步为 `vNNNN.xlsx`；改动前写下的 `v00001.xlsx` 依然可以下载，因为每一行的 `file_path` 已记录在 `project_versions` 里，读取只走这一列。
- API 直接给出拼好的字符串：项目对象带 `current_version_label`，版本对象带 `label`；前端 `versionLabel()` 处理只有数字的场景（如本地拼接的下载文件名）。

主要表：

| 表                 | 关键字段                                                                                                | 说明                                            |
| ------------------ | ------------------------------------------------------------------------------------------------------- | ----------------------------------------------- |
| `users`            | `username`(唯一)、`password_hash`、`role_id`、`is_active`、`is_system`                                  | 密码使用 PBKDF2-SHA256（260000 轮 + 随机盐）    |
| `roles`            | `name`(唯一)、`permissions`(JSON 数组)、`is_system`                                                     | 系统角色不可改不可删                            |
| `projects`         | `name`、`owner_id`、`status`（`active` / `archived`）、`current_version_no`、`sheet_count`、`row_count` | 冗余计数便于列表展示；`archived` 使项目变为只读 |
| `sheets`           | `project_id`+`name` 唯一、`position`、`rows_json`、`row_count`、`col_count`                             | 一张工作表 = 一行                               |
| `project_versions` | `project_id`、`version_no`、`file_path`、`file_size`、`change_count`、`created_by`                      | 版本号按项目自增，展示为 `v0001`                |
| `change_logs`      | `project_id`、`version_no`、`action`、`source`、`stats_json`、`details_json`、`truncated`、`created_by` | 审计流水                                        |

### 单元格值编码

网页端表格传回的都是字符串，为保持类型与日期保真，存储时使用统一编码（`app/matrix.py`）：

- 标量按 Python 类型直接存储（`int` / `float` / `str` / `bool` / `null`）；
- `Decimal` 转 `float`，`bytes` 转 UTF-8 字符串，`NaN` / `Inf` 转 `null`；
- 日期与时间用带标记的对象保存，避免被转成无时区的字符串：

```json
{ "$type": "datetime", "value": "2024-05-01T00:00:00" }
```

保存时 `coerce_matrix` 会以**该列的既有值为原型**做类型还原（插入的新行沿用列原型），
因此 `"20.5"` 会写回为 `20.5`、`"1"` 写回为 `1`，而无法解析的值保持原样。

---

## 项目结构

```
app/
  config.py            # 环境变量与路径
  database.py          # engine / SessionLocal / SQLite pragma
  models.py            # SQLAlchemy 模型
  schemas.py           # Pydantic 请求模型
  security.py          # PBKDF2 密码哈希 + JWT
  permissions.py       # 权限目录与默认角色
  deps.py              # 认证、权限依赖、项目可见性
  matrix.py            # 单元格编码 / 类型还原 / 行级 diff
  excel_io.py          # xlsx 解析与生成（openpyxl）
  serializers.py       # 输出序列化
  seed.py              # 首次启动播种
  main.py              # FastAPI 应用、SPA 静态托管、错误处理
  routers/             # auth / users / roles / projects 路由
  services/
    projects.py        # 项目用例：创建、上传、保存、回滚、导出
    versioning.py      # 版本快照、日志、计数器同步
  static/              # 零构建前端（index.html + css + js）
tests/                 # pytest 测试套件
deploy/
  deploy.sh            # 一键启动、更新、重启、查看日志
  backup.sh            # 在线备份 SQLite 数据库与版本快照
  restore.sh           # 从备份恢复并校验确认
  ubuntu22/
    install-docker.sh  # 在 Ubuntu 22.04 安装 Docker Engine + Compose v2
  nginx/
    evm.conf.example   # Nginx 反向代理模板
docs/
  DEPLOYMENT.md        # Ubuntu 22.04 容器部署、HTTPS、备份恢复指南
.github/
  workflows/ci.yml     # Ubuntu 22.04：pytest + 容器构建与健康检查
main.py                # 本地启动入口（读取 EVM_HOST / EVM_PORT）
Dockerfile             # 多阶段构建，非 root 运行
docker-entrypoint.sh   # 修正数据卷权限后降权启动应用
compose.yaml           # 生产 Compose 配置（数据卷、健康检查、日志轮转）
.env.example           # 部署环境变量模板（复制为 .env 后填写）
requirements.txt       # 运行依赖（精确版本）
requirements-dev.txt   # 开发与测试依赖
```

---

## 测试

测试套件使用 pytest + `TestClient`，覆盖认证、权限、用户、角色、项目、工作表、
Excel 读写、矩阵编码/差异算法以及前端 i18n 词典一致性。

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q          # 全量
.venv/bin/python -m pytest tests/test_matrix.py -v
```

当前状态：**208 passed**。

推送到 `main` 或提交 Pull Request 时，GitHub Actions 会在 `ubuntu-22.04` 上自动
执行全量测试、构建容器镜像并检查 `/api/health`。

测试通过环境变量把数据目录指向临时目录（`tests/conftest.py` 在导入 `app.*` **之前**设置 `EVM_DATA_DIR`），
每个用例执行前重建表并清空项目文件目录，因此不会污染 `./data`，也不需要额外准备数据库。

---

## License

见 [LICENSE](LICENSE)。
