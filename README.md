# 科研论文原始数据汇交管理平台

数据库应用开发课程综合项目。以「汇交批次」为核心组织论文成果与科研材料的汇交、逐人确认、
管理员审核、归档与按版本共享，重点解决"论文结论用了哪一版数据、谁能确认、谁能下载"三个问题。

技术栈：MySQL 8.0.16+ / Python 3 + Flask / Jinja2 服务端渲染。

---

## 一、目录结构

```
2026-DataBase/
├─ app/                          # Flask 应用（后端 + 服务端渲染页面）
│  ├─ __init__.py                # 应用工厂、模板过滤器
│  ├─ config 相关                 # 配置来自 .env（见 .env.example）
│  ├─ db.py                      # PyMySQL 连接与查询封装
│  ├─ security.py                # 登录态、口令校验、权限装饰器
│  ├─ services.py                # 业务查询封装与状态字典
│  ├─ auth.py                    # 登录 / 退出
│  ├─ main.py                    # 待办、论文详情、作者确认、审核、实验追溯
│  ├─ sharing.py                 # 共享申请、审批、受控下载
│  ├─ people.py                  # 人员与账号、角色分配
│  ├─ templates/                 # 11 个 Jinja 模板
│  └─ static/css/app.css         # 样式（与静态原型同一套设计语言）
├─ db/
│  ├─ 01_schema.sql              # 23 张表：主键/外键/唯一/CHECK/索引
│  ├─ 02_init_data.sql           # 演示数据（1 所 6 人 1 论文 2 批次 1 运行 2 申请）
│  ├─ 03_views.sql               # 汇交总览视图、论文版本视图
│  ├─ 04_queries.sql             # 三类查询（确认明细 / 未完成确认论文 / 结果反向追溯）
│  ├─ 05_procedures.sql          # 提交审核、受理、通过归档、退回（事务 + 条件校验）
│  └─ 06_triggers.sql            # 确认审计、材料版本只增不改、审核结论留痕
├─ prototype/index.html          # 第一阶段静态界面原型（无需环境，双击可看）
├─ docs/                         # 第一阶段报告（docx/pdf）、E-R 图、汇报 PPT
├─ scripts/                      # 生成 E-R 图、状态图、报告与 PPT 的脚本
├─ requirements.txt
├─ .env.example
└─ run.py
```

## 二、快速开始

### 1. 建库与初始化（按顺序执行）

```bash
mysql -u root -p < db/01_schema.sql
mysql -u root -p paper_hj < db/02_init_data.sql
mysql -u root -p paper_hj < db/03_views.sql
mysql -u root -p paper_hj < db/05_procedures.sql
mysql -u root -p paper_hj < db/06_triggers.sql
```

`04_queries.sql` 是三类查询的语句集（含参数占位），不需要导入，直接在客户端里替换参数执行。

> 要求 MySQL 8.0.16 及以上（需要 CHECK 约束与生成列）。

### 2. 安装依赖并配置

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
copy .env.example .env          # 按本机情况改数据库账号口令
```

`.env` 中可配置 `SECRET_KEY`、`DB_HOST/PORT/USER/PASSWORD/NAME`、`UPLOAD_DIR`。

### 3. 启动

```bash
python run.py
```

浏览器打开 <http://127.0.0.1:5000>，用下列演示账号登录（口令统一 `123456`）：

| 账号 | 姓名 | 角色 | 用途 |
|---|---|---|---|
| `wangjianguo` | 王建国 | 研究所管理员 | 审核批次、审批共享、管理账号 |
| `lisiyuan` | 李思远 | 论文负责人 + 共同作者 | 提交审核、整体撤回、创建新批次 |
| `zhangmin` / `chenhao` | 张敏 / 陈浩 | 共同作者 | 确认 / 撤回 / 提异议 |
| `zhaoyiming` | 赵一鸣 | 共同作者（外部） | **B2 当前未确认的那位**，用于演示 3/4 → 4/4 |
| `liuyang` | 刘洋 | 数据使用者 | 共享申请与受控下载 |

## 三、功能与实现对应

| 功能 | 页面 | 关键实现 |
|---|---|---|
| 登录与个人待办 | `/login`、`/todo` | 会话 + `account_role` 取角色；待办按身份聚合四类事项 |
| 论文与材料 | `/papers`、`/papers/<id>` | 5 个 Tab：概览、作者、材料版本、实验、批次历史 |
| 作者确认 | `/batches/<id>/confirm` | 确认 / 撤回 / 提异议；异议即结束本轮（`DISPUTED`） |
| 管理员审核 | `/batches/<id>/review` | 受理、通过归档、退回；三条约束均由存储过程校验 |
| 实验追溯 | `/trace` | 结果版本 → 运行 → 实际使用的代码/数据/配置/日志版本 |
| 共享授权 | `/sharing` | 按版本申请、审批、下载鉴权（精确到 `version_id`） |
| 人员与账号 | `/people/` | 账号启停用、角色分配（撤销写 `revoked_at`，保留历史） |

## 四、数据库设计要点

- **批次即快照**：`batch` 保存标题、公开级别、作者总数快照，`batch_author`/`batch_material`/`batch_run`
  冻结本轮作者名单、材料版本与实验信息；发起确认后不再随当前值变化。
- **确认必须属于本批次名单**：`confirmation(batch_id, person_id)` 以复合外键指向
  `batch_author(batch_id, person_id)`，两个独立外键做不到这一点。
- **每篇论文只有一个未结束批次**：`batch.open_key` 生成列 + 唯一索引。
- **一篇论文可多次归档**：`archive.batch_id` 唯一、`paper_id` 不重复约束；`paper.current_archive_id` 以循环外键指向档案。
- **授权到版本**：`access_request_item(request_id, version_id)`，新增版本不自动继承授权。
- **约束分层**：C1—C20 为声明式约束（表结构已生效）；跨表规则由触发器与存储过程实现，
  清单见报告第三章表 3-8 与 `01_schema.sql` 末尾注释。

## 五、第一阶段交付物

| 交付物 | 位置 |
|---|---|
| 阶段性成果报告（33 页：任务书 / E-R / 逻辑结构 / 界面设计） | `docs/阶段性成果报告-第一阶段.docx` / `.pdf` |
| E-R 图（1 张总览 + 4 张分域）、状态流转图 | `docs/er-*.png`、`docs/state-flow.png` |
| 可交互界面原型（离线单文件） | `prototype/index.html` |
| 汇报 PPT（12 页，含讲稿备注） | `docs/科研数据汇交平台-第一阶段汇报.pptx` |
| 完整数据字典（23 表 / 179 字段） | 报告附录 A |
| 图、报告、PPT 的生成脚本 | `scripts/` |

## 六、已知限制

- 演示数据中的材料文件本体未随仓库提供，`download` 在文件缺失时返回提示页；
  `material_version.storage_key` 记录文件应存放的相对路径，把文件放进 `uploads/` 即可下载。
- 口令在初始化脚本中以 `SHA2('123456',256)` 存放，便于一行 SQL 造数据；
  应用层同时兼容 werkzeug 的加盐哈希，生产环境应改用后者。
- 并发控制目前依赖存储过程中的行锁（`SELECT ... FOR UPDATE`），高并发压测与死锁重试留到第二阶段。
- 第二阶段待办：执行计划分析、并发测试脚本、上传接口与文件落地、部署脚本。
