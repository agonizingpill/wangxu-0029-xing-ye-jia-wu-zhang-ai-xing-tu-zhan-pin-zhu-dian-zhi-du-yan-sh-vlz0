# 星页架 · 无障碍星图展品珠点指读验收

东码头天文馆由一名保管员和四名无障碍展陈技师维护触摸星图。技师原用 `猎户触读牌点位表.csv` 记录凸珠顺序，另收蒙眼试读手记及实物盘号。版更后旧点位会混进验收，单路缺段容易当作通过，同一次读者的重复轨迹会被误当成两份证据。星页架管理实物盘、标星珠点、版内参考路线、独立试读和可追溯声明。试读信号为合成演示参数，声明用于馆内展品交接。

## 启动

```bash
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl -fsS http://localhost:18608/health
```

网关 18608、FastAPI 19608、PostgreSQL 18108，OpenAPI 在 `/openapi.json`。五容器为 Nginx、FastAPI、模型 worker、PostgreSQL、Redis 心跳。域模型与路由在 `backend/domain/`，约束在 `backend/migrations/`。本机可安装后端 requirements，配置 `PROJECT_ID`、`DATABASE_URL`、`REDIS_URL` 与 `JWT_SECRET`，运行 `uvicorn main:app`、`python -m core.queue_worker`。演示种子安装 `ORION-DEMO` 第 1 版与 30 条历史合格摘要。保管员、技师、观察员登录后使用 JWT Bearer。MIT License。

| 账号和密码 | 业务任务 |
|---|---|
| `admin / admin-wangxu-demo` | 登记展品与实物版本，核准校准摘要，签发盘级声明 |
| `operator / operator-wangxu-demo` | 建珠点及有序路线卡，见证蒙眼触读并提交采样，开馆前领取检修单 |
| `viewer / viewer-wangxu-demo` | 核对参考卡、降维证据与各路线的两份验收轨迹 |

## 示例剧本

1. 09:00 查看 `ORION-DEMO` 与 `PLATE-ORION-01`，核对台账版本。
2. 09:20 录入 `BEAD-M1` 至 `BEAD-M4` 的珠径，按路线给出起始边和转向。
3. 09:45 用甲、乙两名独立读者的留样记录停留、偏移和摸索次数，查看降维诊断。
4. 10:30 修正凸珠后新增第二版。旧盘采样仍可追溯，无法插入当前验收。
5. 11:15 在第二版腰带卡和肩点卡上重新试读，截断轨迹保留记录但没有放行资格。
6. 13:00 主管尝试冻结声明，肩点卡只有一份合格读者证据，得到拒绝。
7. 14:10 补齐另一位读者的完整路线，确认同一读者不能为同一张卡贡献两份证据。
8. 15:00 主管冻结声明并交给展台，查验员核对版内每张卡的两个轨迹编号。

## 指标及状态

模型特征为单条轨迹的停留时长中位数、横向偏移的九十分位数、平均摸索重试数、停留时长极差。参考摘要经 RobustScaler 与两维 PCA 投影，记录重建误差、按解释方差标准化的投影距离及解释率。训练诊断的 95 分位乘 1.25 形成审查界线，低于 0.35 的诊断界线使用 0.35。参考样本不足或独立变动维度不足拒绝打分，训练摘要 SHA-256 随证据保存。

完整路线要求实际珠点序列和卡片一致。合格资格还要求见证蒙眼和两项数值诊断达标。一张路线卡每位读者每版本最多贡献一次。声明需每张卡至少两位合格读者，签署后锁定版内资料。状态由当前版、完整路线、合格位和声明表推导，分别见 `exhibits.py`、`evaluations.py`、`declarations.py` 与迁移约束。

## 开馆前检修单

每块星图盘每个班期（按数据库日期）只发一张检修单、只查一颗珠点。技师 `POST /exhibits/{code}/maintenance-orders` 领单：首次领单时按当前版数据现场选点并落库，同班再次领取（包括两人同时提交）只能拿到同一张，`GET .../maintenance-orders/current` 或 `.../{shift_date}` 可查验。选点只依据本版完整且蒙眼的试读：合格轨迹充当对照，未过诊断的完整盲读充当异常。对每颗候选珠点，取同路线合格盲读在该珠位读数的中位数替换异常读数，再用原评分办法重算偏差（误差与投影距离各自对界线的比值取大者），记录偏差能降多少；轨迹原分照留，不回写。缺对照（无合格盲读）的路线不作依据。候选按各路线降偏差之和排序，单条路线降得最多者次之，单上写清选哪颗、凭哪几次试读及全部候选的两项数值。无任何换珠能降偏差时返回 409。订单生成后迟到的试读不影响本班结论，留待下一班期重新选点。

## 目录结构

```text
├── backend/                  FastAPI 应用、业务处理和后台任务
│   ├── main.py               应用入口，注册 API 路由并在启动时执行数据库迁移
│   ├── Dockerfile            构建 API 和 worker 共用的 Python 镜像
│   ├── requirements.txt      Python 依赖清单
│   ├── core/                 运行配置、权限、数据库、审计与任务队列
│   │   ├── config.py         读取数据库、Redis 和应用运行配置
│   │   ├── auth_routes.py    登录和身份查询接口
│   │   ├── jobs.py           后台任务入队与状态查询
│   │   └── queue_worker.py   从 PostgreSQL 取任务，执行后记录结果并更新 Redis 心跳
│   ├── domain/               触摸星图、珠点路线、独立试读和验收声明
│   │   ├── routes.py         业务 API 的路由入口
│   │   ├── cards.py          维护星图展品版内的参考路线卡
│   │   ├── traces.py         保存读者触摸路径及试读证据
│   │   ├── tactile_model.py  评估指读轨迹与参考路线的匹配
│   │   ├── declarations.py   生成绑定展品版本和试读证据的验收声明
│   │   ├── maintenance.py    按班期选出最值得检修的一颗珠点并签发检修单
│   │   ├── tasks.py          为 worker 注册本项目的异步任务
│   │   └── seed.py           准备业务演示数据
│   ├── migrations/           按编号执行的 PostgreSQL 迁移，覆盖实物盘、路线卡、读者试读、模型、声明和检修单
│   │   └── 001_core.sql      创建账号、审计事件和任务队列表
│   ├── tests/                检修单选点与领单行为的离线测试
│   └── scripts/              演示环境初始化命令
│       └── seed_demo.py      初始化演示账号并导入业务样例
├── gateway/                  Nginx 网关配置
│   └── default.conf          转发 HTTP 请求到 API，并限制登录频率
├── .env.example              本地启动所需的环境变量示例
└── docker-compose.yml        编排网关、API、worker、PostgreSQL 与 Redis
```
