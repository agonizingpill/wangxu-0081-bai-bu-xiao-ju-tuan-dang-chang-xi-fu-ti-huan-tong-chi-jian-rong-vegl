# 摆补 · 小剧团当场戏服替换同尺兼容

松台小剧团有四名服装和舞台人员。开场前碰到原服破扣，备服只靠衣架尺码选，换色容易破坏同阵营色标，试穿后也可能被另一角色领走。摆补把演员、场次造型、备服实物、原衣留置和上场交接放在同组记录里。

```sh
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl http://127.0.0.1:18660/health
```

网关 18660、API 19660、数据库 18160。参数见 `GET /openapi.json`，以 `POST /auth/login` 登录后用 Bearer token。主管 `admin/admin-wangxu-demo` 登演出、角色和备服，签上场单。值班 `operator/operator-wangxu-demo` 报损、派匹配、封原衣和见证试穿。阅读 `viewer/viewer-wangxu-demo` 查演员穿用状态及交接。

1. 16:15 在 `CALL-MAT` 核对 `ROLE-SAGE` 的演员 `ACTOR-S6`，墨蓝长衣。原服 `COAT-OLD` 扣件损坏。
2. 录原服事故。原责物必须属于当天角色，不能拿另一演员的衣物报损。
3. worker 用 22 条试穿样本学习 Gower 距离下的五近邻加权表决。墨蓝 `COAT-GOOD` 最相似。红衣尺寸相当但不能作为同阵营替换。
4. 当场由该演员验证活动和快换，记录 `FIT-A`。原衣贴 `BAG-A` 临时保留在返修架。两件物资各留自己的编号。
5. 主管查试穿与留置后签演员交接。两角色都曾提同一件合用替换，先签的角色锁定实物，另一条留在待补。
6. 晚场另建一次通知并领可用蓝衣。返修袋中的原衣不能挪给另一场演员。

对胸围差、身高差、弹性按历史跨度缩放；阵营色、造型及快换用类别差，算 Gower 距离再找五个有结果的历史试穿。硬条件始终核对同色、轮廓、对象和物品独占。所有示例均为原创演出业务数据。

五服务为 Python 3.11/FastAPI、PostgreSQL、Redis、worker、Nginx。代码在 `backend/domain`、业务约束在 `backend/migrations`、种子在 `backend/scripts/seed_demo.py`。权限与状态见 `001_core.sql`、`020_damage_and_rank.sql`、`incident_book.py`。本地安装 `backend/requirements.txt`，配置数据库、Redis、JWT 后在 `backend` 运行 `uvicorn main:app` 及 `python -m core.queue_worker`。许可证见 [LICENSE](LICENSE)。

## 同尺松紧、毫米量法、穿证与名单冻结

旧版排序只用胸围/身高的**绝对差**，所以小一号的紧身衣（备服比原衣小）与宽一号的备服（备服比原衣大）在同差距下得到相同把握。`040_measurement_direction.sql` 起补齐这条链路：

- 服装组在报损流程里按毫米补录原衣与同尺备服的实量和**量法**（如平铺半围/全围软尺），记录是只追加的台账 `garment_measurements`；半围量法按 2 倍归一到全围基准。
- 排序以**原衣实量**为基准计算带符号毫米差 `chest_delta_mm = 备服毫米 - 原衣毫米`：负值 `tight`（偏紧）、正值 `loose`（偏松）、零 `exact`。Gower 五近邻仍学习只记差距大小的旧试穿单（数值特征用毫米差/10 的厘米当量，历史跨度不变），再叠加非对称方向因子（偏紧扣得更重，弹性缓解紧身风险）与真实穿证，得到最终 `fit_vote`、`conclusion` 和 `fit_eligible`。
- 实际试穿的**穿成/穿败**都进 `fit_evidence`（`ticket` 唯一，重试同一单只更新不重复）；本单某件备服有 `movement_passed=false` 证据时，该候选直接判不可试穿（`evidence_failed`）。正式见证仍写 `performer_witnesses` 并镜像为成功证据。
- 量法更正走同一台账的更正记录（`is_correction=true`、链到上一条）。**上场签字前**的报损单在补录/更正或重试排名后，`backup_ranks` 按 `(case_code,outfit)` 做 upsert 刷新，`GET /damage/{code}` 立即看到修正后的候补名单与结论；同一单重复排名只更新同一行，不生成重复候选，重复入队的同一工单复用已有 queued job。
- 主管签上场单时把当时名单与结论写入 `signed_list_snapshots` 并给 `backup_ranks.frozen_at` 盖章，案例状态转 `replaced`。**晚到的更正记录照常落账，但不会重算或改写已签单的名单、结论与快照**；对已签单再调排名返回 409。

新增接口（均经网关/Bearer 鉴权，`operator`/`admin` 可写量法与试穿证据，`admin` 签单，任意登录角色可读）：

```sh
# 报损单内补录毫米实量与量法（单条或 {"records":[...]} 批量；字段名兼容 chest_mm/胸围毫米、method/量法 等）
curl -X POST .../damage/CASE-X/measurements -H 'Authorization: Bearer <op>' -H 'Content-Type: application/json' -d '{
  "records":[
    {"outfit":"COAT-OLD","chest_mm":900,"height_mm":1700,"method":"平铺实测全围"},
    {"outfit":"COAT-GOOD","chest_mm":890,"height_mm":1690,"method":"平铺实测全围"}
  ]}'
# 更正（也可用 /measurements/corrections、/damage/{code}/corrections，或在上面的体里带 "correction": true）
curl -X POST .../damage/CASE-X/measurements/corrections -d '{"outfit":"COAT-OLD","chest_mm":902,"height_mm":1702,"method":"全围软尺","correction_reason":"复核"}'
# 实际穿成/穿败证据（/damage/{code}/tryon、/try-on、/evidence 同义；/fitting 传 movement_passed=false 也记穿败）
curl -X POST .../damage/CASE-X/tryon -d '{"performer":"ACTOR-S6","outfit":"COAT-GOOD","ticket":"FIT-A","movement_passed":true}'
# 读名单（alternatives/waitlist/candidates 同一份排序）、量法台账、证据与签字快照
curl .../damage/CASE-X | jq '.alternatives[] | {outfit,chest_delta_mm,chest_direction,fit_vote,fit_eligible,conclusion}'
curl .../damage/CASE-X/measurements ; curl .../damage/CASE-X/evidence ; curl .../damage/CASE-X/snapshot
# 大批量连续排名的同步入口（300 样本/40 备服/200 单在本机数秒内完成；常规路径仍是 /rank 入队由 worker 连续消费）
curl -X POST .../damage/rank-batch -d '{"codes":["CASE-001","CASE-002"]}'
```

规模基线（本机 Postgres 15、300 条试穿、40 套备服、200 张报损单）：worker 连续消费 200 个排名任务约 7 秒、全部成功且生成 8000 行无重复；`rank-batch` 共享一次 Gower 学习约 1.4 秒；端到端经 API 入队并等齐结果在 20 秒预算内。

## 目录结构

```text
├── backend/                   FastAPI 应用、业务处理和后台任务
│   ├── main.py                应用入口，注册 API 路由并在启动时执行数据库迁移
│   ├── Dockerfile             构建 API 和 worker 共用的 Python 镜像
│   ├── requirements.txt       Python 依赖清单
│   ├── core/                  运行配置、权限、数据库、审计与任务队列
│   │   ├── config.py          读取数据库、Redis 和应用运行配置
│   │   ├── auth_routes.py     登录和身份查询接口
│   │   ├── jobs.py            后台任务入队与状态查询
│   │   └── queue_worker.py    从 PostgreSQL 取任务，执行后记录结果并更新 Redis 心跳
│   ├── domain/                戏服库存、破损事件、同尺松紧排序与上场交接
│   │   ├── routes.py          业务 API 的路由入口（含量法补录/更正、穿证、批量排名）
│   │   ├── incident_book.py   登记演出中的戏服破损及换服需求
│   │   ├── gower_fit.py       以 Gower 距离比较混合型尺码和造型特征（numpy 向量化）
│   │   ├── measurements.py     毫米实量、量法归一、带符号松紧差与方向评分
│   │   ├── fit_evidence.py    实际穿成/穿败证据的登记与聚合
│   │   ├── candidate_rack.py  筛选并排序可用的实物备服（幂等 upsert、冻结保护）
│   │   ├── stage_handoff.py   核对试穿与原衣留置并登记上场交接
│   │   ├── stage_snapshot.py  签字时名单与结论的不可变快照
│   │   ├── tasks.py           为 worker 注册本项目的异步任务
│   │   └── seed.py            准备业务演示数据
│   ├── migrations/            按编号执行的 PostgreSQL 迁移，覆盖账号队列、库存、破损排序、已签替代与毫米量法
│   │   ├── 001_core.sql       创建账号、审计事件和任务队列表
│   │   ├── 020_damage_and_rank.sql  报损单、留置袋与候选排序表
│   │   ├── 030_signed_alternatives.sql  见证与上场交接卡
│   │   └── 040_measurement_direction.sql  毫米量法台账、穿证、松紧列与签字快照
│   └── scripts/               演示环境初始化命令
│       └── seed_demo.py       初始化演示账号并导入业务样例
├── gateway/                   Nginx 网关配置
│   └── default.conf           转发 HTTP 请求到 API，并限制登录频率
├── .env.example               本地启动所需的环境变量示例
└── docker-compose.yml         编排网关、API、worker、PostgreSQL 与 Redis
```
