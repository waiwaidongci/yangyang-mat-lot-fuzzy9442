# 运动地垫底纹分级

弈田体育地材厂两条覆纹线的来料实验室的纯后端工作流。每班从底纹卷材上裁片并在三个档位量摩擦、凸纹深度和压回量。原先把三读数换算成一个等级，双纹过渡片易碰到切线，返样又不能看见两种相邻等级的隶属差。向裁片复核台交接有序纹组、次选等级和两组隶属度，过渡片可两档对照复测。

## 目录结构

```text
├── backend/                   构建 FastAPI 服务和后台计算进程
│   ├── migrations/            PostgreSQL 建表脚本（001 schema、002 索引、003 批次/复测/冻结清单）
│   ├── scripts/               装载演示账号和样本数据；verify_refactor 验收；readback_bench 压测
│   │   ├── seed_demo.py       创建演示用户并导入本项目的样本批次（同时登记实物批次）
│   │   ├── verify_refactor.py 五工位不变性/抽样冲突/复测守卫/P95 纯进程验收
│   │   └── readback_bench.py  32 路并发回读 P95 基准（进程内或真实 HTTP）
│   ├── tests/                 编号不变性、占比抽样冲突、复测守卫、回读 P95 等回归用例
│   ├── src/                   API 和后台任务共用的 Python 源码
│   │   ├── app.py             FastAPI 应用入口，挂载路由和中间件
│   │   ├── worker.py          后台进程入口，领取并执行队列中的计算任务
│   │   ├── domain/            分级输入约束、模糊 C 均值、实物身份、工位轮转、分层抽样与交接编排
│   │   │   ├── contract.py    观测字段、取值范围和计算参数（含抽样策略）
│   │   │   ├── algorithm.py   实现模糊 C 均值
│   │   │   ├── identity.py    实物批次/单片内容指纹，换编号不变身份
│   │   │   ├── stations.py    五个覆纹工位轮转与起始工位重编号
│   │   │   ├── sampling.py    按档占比分层校验抽样与稀有档冲突策略留痕
│   │   │   ├── grading.py     编号无关的分级、抽样与准入对比编排
│   │   │   ├── decision.py    交接门槛（holdout_mean_distance ≤ 0.52）
│   │   │   ├── retest.py      晚到复测的交接守卫与读数合并
│   │   │   ├── readback.py    32 路并发回读与 P95 统计
│   │   │   └── fixture.py     生成演示用的合成观测数据
│   │   ├── models/            读写 PostgreSQL 中的用户、数据集、任务、批次、冻结清单和审计记录
│   │   ├── routes/            登录、数据集、任务、审核、实物批次、复测记录与清单回读接口
│   │   ├── schemas/           校验数据集、计算任务、批次、复测和回读请求字段
│   │   └── services/          数据导入与批次登记、计算执行、审核冻结、复测分流与回读
│   ├── Dockerfile             构建 API 和后台进程共用的镜像
│   └── requirements.txt       后端 Python 依赖
├── gateway/                   Nginx 入口配置，将 HTTP 请求转发至后端 API
└── docker-compose.yml         配置网关、API、后台进程、PostgreSQL 和 Redis
```

## 本机启动

```bash
cp .env.example .env
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18284/healthz
curl --fail http://127.0.0.1:18284/api/workflow
```

直接访问 API 使用端口 19284，通过网关使用 18284，PostgreSQL 映射至 17784。所有对外端口绑定到回环地址。`/openapi.json` 提供请求与响应结构。Redis、PostgreSQL、API、后台作业和 Nginx 网关各自带健康检查。

首次启动会按 `SEED_DEMO=true` 准备 `mat-grip-crossline-Q8.csv` 的合成观测及三种角色。可在容器里执行 `docker compose exec -T backend python -m scripts.seed_demo` 重跑装载。密码 `Local-mat-2026!` 仅供本地演示。非演示部署应设置独立的 `JWT_SECRET` 和 `POSTGRES_PASSWORD`，禁用 `SEED_DEMO`，并按部署环境配置 TLS。手工清理使用 `docker compose down`。只有明确要清除本地数据时才加 `-v`。

| 用户 | 角色权限 |
|---|---|
| analyst | 导入观测、提交计算、浏览并下载已发布产物 |
| reviewer | 审核门槛、记录最终结论、读取审计、下载已发布产物 |
| reader | 查看观测、运行摘要和已发布产物 |

## 按班次交接

1. 分析员在 08:30 从 `POST /api/auth/login` 获得令牌。
2. 值班员通过 `GET /api/mat-underside-coupons` 定位 `mat-grip-crossline-Q8.csv`。自有批次通过 `POST /api/mat-underside-coupons` 以名称和 JSON 行导入。
3. 通过 `POST /api/runs` 提交 `dataset_id` 及可选 `parameters`。重复请求复用 `Idempotency-Key`。
4. 运行从 `queued` 进入 `running`，最终保存 `succeeded` 或 `failed`。使用 `GET /api/runs/{id}` 获取结果。该结果的 `handoff.review_ids` 列出待复核项。
5. 审核员检查 模糊 C 均值 指标 `holdout_mean_distance`。门槛为 ≤ 0.52，低质量输出只能拒绝。
6. 审核员向 `PUT /api/runs/{id}/review` 写入 `approve` 或 `reject` 及说明。
7. 下游从 `GET /api/runs/{id}/release` 取带输入 SHA-256 的发布清单，并从同前缀的 `release.csv` 获取观测级或特征级交付。

登录请求样例

```bash
curl --fail http://127.0.0.1:18284/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"Local-mat-2026!"}'
```

后续请求需提供 `Authorization: Bearer <access_token>`。读接口使用 `limit`、`offset` 分页。数据名称在同一工程内唯一，重复上传相同内容返回同一批次 ID。

## 业务发布接口

审批通过后，`GET /api/runs/{id}/release/mat-grade-memberships` 发布运动地垫底纹分级的交接结果，主字段为 `texture_grade`。
参数 `mode=all|routine|review` 用于筛选，`limit` 和 `offset` 用于分页。
按 `texture_grade` 返回分组数量和复核数，可把 `group_totals` 中的键传给 `group` 取得组内分页。
响应包含原始观测批次 SHA-256，便于下游追踪。

## 换起始工位重编号的交接改造

五个覆纹工位按固定轮转顺序送片。同一批 180 片实物只换起始工位重新编号时，旧流程把导入 `id` 同时用于数据集校验和、按 id 排序的 `::5` 校验留片和复核片号，导致整批准入结论翻转、复核片号随标签漂移。改造后把“实物”和“编号”分开：

- **实物身份与编号映射**：`src/domain/identity.py` 用四个测量通道的内容指纹生成单片 `coupon_key` 和与行序/标签无关的整批 `lot_fingerprint`。首次导入登记为 canonical 实物批次，其 `id` 即**原编号**；之后任何换工位重编号（或乱序导入）按内容匹配并合并 `label_map`，同一指纹只认一个实物批次。`src/domain/stations.py` 实现五工位轮转数学与 `rotate_numbering(rows, start_station)`。
- **结论与复核片号不变**：计算管线 `src/domain/grading.py` 全程按内容键与规范内容序进行，抽样种子由批次指纹派生；运行报告的 `handoff.review_ids` 一律回写为**原编号**，并附 `review_coupon_keys`。worker 还会把重编号运行与该批次首个已完成运行做 `invariance` 交叉核对（`verdict_unchanged`、`review_codes_unchanged`）。已验证 Q8 批在起始工位 0–4 及乱序下指标恒为 `0.311231`、准入恒为合格、9 个复核原编号恒为 `mat-lot-fu-005/033/059/060/086/113/114/167/168`。
- **按档占比的校验样本**：`src/domain/sampling.py` 先对整批定级得到三档占比，再按比例（Hamilton 最大余数）分配校验名额，默认样本量为整批 20%（180 片 = 36，与旧 holdout 同规模）。默认策略 `representative_first`（代表优先）保证三个档位各至少 1 片，余量按占比分配；另一策略 `proportional`（占比优先）严格按比例。参数 `parameters.sampling_policy` 与 `parameters.validation_sample_size` 可在 `POST /api/runs` 时切换。
- **占比与稀有档冲突时选边并留痕**：计划里给出每档 `proportion / proportional_quota / proportional_allocation / allocated / status`、`conflict`、`rare_grades`、`omitted_grades`、`under_sampled_grades`（含 `shortfall_seats`）和中文 `resolution_note`；`admission_assessment` 同时给出所选策略、另一策略以及旧 id 步长留片的指标与准入，并用 `sampling_conflict_changes_admission` 标明冲突选边是否改变准入。以 180 片档分布 165/13/2、样本 36 为例：代表优先分配 `{1:31,2:4,3:1}`，稀有档 G3 保底 1 片，**少抽档位为 G1（较严格比例 33 片少 2 片）**；占比优先分配 `{1:33,2:3,3:0}`，**稀有档 G3 完全无代表（少抽/漏抽）**。
- **晚到复测守卫**：`POST /api/retest-records` 接收仅带 `original_id`（也可带 `lot_fingerprint/dataset_id/run_id`）的复测记录。`src/domain/retest.py` 按批次是否已签发清单分流：未交接批次把复测读数按原编号并入实物行、在同一实物批次下建复测数据集并入队重判（`disposition=rejudged`，响应带新 `run`）；已交接批次只登记记录并返回冻结回读（`disposition=frozen_readback`），**不重判、不改写已发清单**。
- **已发清单按原编号回读原结论**：审核 `approve` 时 `src/models/manifests.py` 把全部 180 片结论以 `(run_id, original_id)` 幂等冻结到 `issued_manifests`，结论内带当时的 `handoff`、判决与审核人。`GET /api/manifests/readback/{original_id}`（可选 `?lot=<fingerprint>`）与 `POST /api/manifests/readback/batch` 只做索引读取，永不重算。
- **32 路并发回读 P95 ≤ 2 秒**：回读路径为单行/批量索引查询，连接池 `max_size=6` 配合快速本地查询；`src/domain/readback.py` 提供 32 线程 fan-out 与 P95 统计，`scripts/readback_bench.py` 可压进程内或真实 HTTP（`--http --base-url ... --token ...`）。本机真实栈（PostgreSQL 15 + Redis 7 + uvicorn）三轮 32 并发 HTTP 回读 P95 分别约 48/37/24 ms。

新增接口一览（均需登录；写操作需 analyst，审核仍需 reviewer）：

| 方法与路径 | 作用 |
|---|---|
| `GET /api/lots` | 实物批次列表（状态、编号映射规模） |
| `GET /api/lots/{fingerprint}` | 批次详情：编号映射、关联数据集/运行、冻结清单数 |
| `GET /api/lots/{fingerprint}/numbering` | 原编号↔各次重编号映射 |
| `POST /api/lots/{fingerprint}/renumber` | 以 `{"start_station":0..4}` 生成同实物换工位重编号数据集并导入，返回 180 条编号链 |
| `POST /api/retest-records` | 晚到复测记录；按交接状态返回 `rejudged`（含新 run）或 `frozen_readback`（含原结论） |
| `GET /api/retest-records`、`GET /api/retest-records/{id}` | 复测记录查询 |
| `GET /api/manifests/readback/{original_id}` | 按原编号回读冻结原结论 |
| `POST /api/manifests/readback/batch` | 批量原编号回读（≤256 个） |

数据库变更见 `backend/migrations/003_lot_identity_handoff.sql`（`datasets.lot_fingerprint`、`physical_lots`、`retest_records`、`issued_manifests`），服务启动时由 `src/database.py` 自动迁移。

## 验证

```bash
cd backend
python -m pytest tests/ -q          # 39 个领域/契约/性能回归用例
python scripts/verify_refactor.py   # 五工位不变性 + 稀有档冲突 + 复测守卫 + P95
python scripts/readback_bench.py    # 进程内 32 路并发基准
```

完整 HTTP 链路可按上文“本机启动”用 Compose 起栈后，走“导入 Q8 → 提交运行 → reviewer 批准 → 原编号回读 → 换工位重编再运行 → 晚到复测”验证；`scripts/readback_bench.py --http` 可对网关 `18284` 或 API `19284` 做 32 路压测。

## 观测与算法

每行均需提供批次内唯一的 `id`。范围、参数默认值和错误由 `/api/workflow` 与 API 共同约束。

| 字段 | 输入范围 |
|---|---|
| `dry_grip` | 0.05–2 |
| `wet_grip` | 0.02–1.6 |
| `relief_mm` | 0.03–5 |
| `recovery_pct` | 0–100 |

调优字段为 `fuzziness`。可查阅 `backend/src/domain/algorithm.py` 中的拟合、指标和导出字段。`fixture.py` 固定模拟数据随机种子，作业保存输入哈希及算法参数。演示数据用于验证代码和交接流程，门槛为该模拟团队的验收设置。

## 源码

- `backend/src/domain/` 定义观测、算法、复核门槛和样本。
- `backend/src/routes/`、`schemas/`、`services/`、`models/` 分别处理 HTTP、数据结构、业务和查询。
- `backend/src/worker.py` 执行后台任务。PostgreSQL 保存队列和领取租约，Redis 加速唤醒并执行请求配额。
- `backend/migrations/` 保存数据库约束。角色、作业状态及审核枚举同时见 `backend/src/enums.py`。

本地开发可在宿主机运行 Python 3.11。安装 `backend/requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后，在 `backend/` 执行 `uvicorn src.app:app` 及 `python -m src.worker`。也可以直接通过 Compose 验证完整工作流。

License: MIT
