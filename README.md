# 科研论文原始数据汇交管理平台

数据库应用开发课程综合项目（第二阶段：完整实现 + 测试 + 文档）。以「汇交批次」为核心组织论文成果与
科研材料的汇交、逐人确认、管理员审核、归档与按版本共享，重点解决"论文结论用了哪一版数据、谁能确认、
谁能下载"三个问题。

技术栈：MySQL 8.0.16+ / Python 3.10+ / Flask 3.1.3 / PyMySQL / Jinja2 服务端渲染（无前端构建）。

---

## 一、目录结构

```
2026-DataBase/
├─ app/                          # Flask 应用（后端 + 服务端渲染页面）
│  ├─ __init__.py                # 应用工厂、模板过滤器、413 处理
│  ├─ db.py                      # PyMySQL 连接、查询封装、显式事务 tx()
│  ├─ security.py                # 登录态、口令校验、权限装饰器
│  ├─ versions.py                # 稿件引用、批次校验和冻结
│  ├─ access.py                  # 统一访问策略（论文/批次/版本可见性与按版本授权）
│  ├─ services.py                # 查询封装、状态字典、看板/下载统计/追溯图布局
│  ├─ auth.py                    # 登录 / 退出
│  ├─ main.py                    # 个人待办 /todo（第一部分）
│  ├─ papers.py                  # 论文、作者、材料版本与批次冻结（第二部分）
│  ├─ batches.py                 # 批次详情、作者确认、管理员审核、看板（第三部分）
│  ├─ experiments.py             # 实验登记与结果追溯（第五部分）
│  ├─ sharing.py                 # 共享申请、审批、有效期、撤销、受控下载、下载统计
│  ├─ people.py                  # 研究所信息、人员档案与离所、账号与角色
│  ├─ templates/                 # Jinja 页面和局部模板
│  └─ static/css/app.css          # 样式（与静态原型同一套设计语言）
├─ db/
│  ├─ 01_schema.sql              # 27 张表：主键/外键/唯一/CHECK/索引
│  ├─ 02_init_data.sql           # 演示数据（2 所 9 人 3 论文 3 批次 4 申请）
│  ├─ 03_views.sql               # 汇交总览视图、论文版本视图
│  ├─ 04_queries.sql             # 三类查询（确认明细 / 未完成确认论文 / 结果反向追溯）
│  ├─ 05_procedures.sql          # 提交审核、受理、通过归档、退回（事务 + 条件校验）
│  ├─ 06_triggers.sql            # 审核/确认/材料版本审计、历史只读保护与实验引用校验
│  ├─ 07_explain.sql             # 四类代表查询的执行计划
│  ├─ 08_upgrade_versions.sql    # 仅从 aeae3ba 升级一次
│  ├─ 09_normalize_batch_run.sql # 旧库核对并精简实验快照，新库跳过
│  ├─ 10_review_decider.sql      # 旧库补齐审核结论人字段（新库直接使用 01）
│  ├─ 11_account_author_only.sql # 旧库扩展账号状态：仅作者确认
│  ├─ 12_experiment_required.sql # 旧库把实验登记改为必填（新库直接使用 01，之后重导 06）
│  └─ 13_experiment_drop_running.sql # 旧库删除“运行中”状态（新库直接使用 01，之后重导 06 与 05）
├─ tests/                        # 自动化测试（可重复执行）
│  ├─ common.py                  # 数据库重置、HTTP 会话、断言记录
│  ├─ test_setup_flow.py         # 录入与创建流程
│  ├─ test_main_flow.py          # 任务书第七节主流程 6 步
│  ├─ test_exception.py          # 异常场景 8 条
│  ├─ test_versions.py           # 版本快照、稿件引用和下载权限
│  ├─ test_concurrency.py        # 送审 vs 撤回、重复提交、重复确认
│  ├─ run_all.py                 # 主套件入口：python tests/run_all.py
│  ├─ part2/                     # 第二部分补充自动化测试（独立运行，不并入主 237 项）
│  └─ part5/                     # 第五部分补充自动化测试（隔离模式运行，不并入主 237 项）
├─ scripts/
│  ├─ make_demo_files.py         # 生成演示材料占位文件（下载可演示）
│  ├─ upgrade_password_hashes.py # 旧库：把 SHA-256 口令散列升级为 werkzeug 加盐哈希
│  ├─ backup_data.py / .bat      # 一次性备份数据库与 uploads/（可挂任务计划，默认保留 7 份）
│  ├─ health_check.py / .bat     # 巡检 /login、MySQL、上传目录与最近备份
│  ├─ verify_part4_db.py         # 第四部分专项验收（独立 Flask 和临时数据库）
│  ├─ verify_part4_upgrade.py    # 旧库升级路径验收（只使用 upgrade_* 临时库）
│  ├─ md_to_docx.py              # Markdown 转 Word（测试报告）
│  ├─ build_final_report.py      # 合并第一阶段报告与新增章节，生成最终报告
│  └─ build_report.py / draw_er.py / draw_state.py / build_ppt.py  # 第一阶段报告、E-R 图、状态图与 PPT
├─ prototype/index.html          # 第一阶段静态界面原型
├─ docs/                         # 报告、E-R 图、执行计划、测试报告、部署说明、演示分工
├─ uploads/                      # 材料文件落盘目录（库内只存元数据）
├─ requirements.txt
├─ .env.example
├─ start.bat                     # 一键启动（Windows）
└─ run.py                        # 开发服务器入口
```

## 二、快速开始

### 1. 建库与初始化（按顺序执行）

**已有旧库请先看[升级说明](docs/部署说明.md)。** 下列初始化会清空业务表，仅在空库或独立演示环境使用。先装好 Python 依赖并配置连接，再运行演示文件生成脚本。

```bash
mysql -u root -p < db/01_schema.sql
mysql -u root -p paper_hj < db/02_init_data.sql
mysql -u root -p paper_hj < db/03_views.sql
mysql -u root -p paper_hj < db/05_procedures.sql
mysql -u root -p paper_hj < db/06_triggers.sql
python scripts/make_demo_files.py      # 生成演示材料文件，否则下载会提示文件缺失
```

`04_queries.sql` 是三类查询的语句集（含参数占位），不需要导入；`07_explain.sql` 用于执行计划分析。

> 要求 MySQL 8.0.16 及以上（CHECK 约束与生成列）。

### 2. 安装依赖并配置

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
copy .env.example .env          # 按本机情况改数据库账号口令
```

`.env` 可配置 `SECRET_KEY`、`DB_HOST/PORT/USER/PASSWORD/NAME`、`UPLOAD_DIR`、`UPLOAD_MAX_MB`。

### 3. 启动

```bash
python run.py                   # 或双击 start.bat
```

必须从项目根目录启动（`load_dotenv()` 读当前工作目录的 `.env`；`start.bat` 已自动切目录）。
浏览器打开 <http://127.0.0.1:5000>。

演示账号（口令统一 `123456`）：

| 账号 | 姓名 | 角色 | 所属研究所 | 用途 |
|---|---|---|---|---|
| `wangjianguo` | 王建国 | 研究所 1 管理员 | 智能计算研究所 | 审核批次、审批/撤销共享、管理账号 |
| `lisiyuan` | 李思远 | 论文负责人 + 共同作者 | 智能计算研究所 | 创建论文、提交审核、创建新批次 |
| `zhangmin` / `chenhao` | 张敏 / 陈浩 | 共同作者 | 智能计算研究所 | 确认 / 撤回 / 提异议 |
| `zhaoyiming` | 赵一鸣 | 共同作者（外部） | 智能计算研究所 | **B2 当前未确认者**，演示 3/4 → 4/4 |
| `liuyang` | 刘洋 | 数据使用者（外部） | 智能计算研究所 | 共享申请与受控下载 |
| `sunli` | 孙立 | 研究所 2 管理员 | 数据科学研究所 | 对照所管理员，验证跨所隔离 |
| `zhoumin` / `wudi` | 周敏 / 吴迪 | 负责人 / 共同作者 | 数据科学研究所 | 对照论文（越权测试目标） |

账号口令以 werkzeug 加盐哈希（scrypt）存储，`db/02_init_data.sql` 与 `/people/new` 保持一致；旧库中遗留的 SHA-256 散列可用 `scripts/upgrade_password_hashes.py` 升级，新装无需此步。

## 三、功能与实现对应

| 功能 | 页面 | 关键实现 |
|---|---|---|
| 登录与个人待办 | `/login`、`/todo` | 会话 + `account_role` 取角色；待办按身份聚合四类事项 |
| 论文列表与筛选 | `/papers` | 展示当前账号可查看的论文（含外所 `PUBLIC` 与已结束批次），按负责人、作者、最新汇交状态、标题关键词筛选；最近一轮批次与确认进度取自汇交总览视图 `v_handover_overview` |
| 论文详情与维护 | `/papers/<id>`、`/papers/new`、`/papers/<id>/edit`、`/papers/<id>/authors` | 6 个 Tab：概览、人员与权限、材料版本、实验与结果、稿件引用、汇交批次；概览含开工检查；创建论文要求当前账号为本所在职内部人员且具有论文负责人角色，创建后当前账号自动为负责人；编辑论文信息维护元数据（负责人须为本所在职内部人员并具有论文负责人角色）、维护作者顺序/通讯作者/默认单位；本所管理员可把负责人变更给符合条件的人员；稿件引用单独保存 |
| 材料上传与版本 | `/papers/<id>?tab=materials` | 上传即新增版本，自动 SHA-256/大小/存储标识；触发器禁止改历史版本 |
| 实验登记 | `/papers/<id>/experiments/new` | 新建任务（目的即任务名，方案、评价指标必填）+ 运行（代码/数据/配置/日志版本、参数、软硬件环境、起止时间、状态均必填）+ 结果（指标、结论，可选）；任务与运行登记后不可修改。结果在论文中的图表编号不在这里填，在论文详情的「稿件引用」页签按稿件版本登记 |
| 汇交批次 | `/batches`、`/batches/new`、`/batches/<id>` | 一级模块：批次列表、发起新一轮冻结、统一批次详情；按角色提供确认/提交/受理/审核操作 |
| 作者确认与管理员审核 | `/batches/<id>` | 确认/撤回/异议，提交/受理/通过归档/退回；旧确认页与审核页路径会跳转到批次详情 |
| 汇交看板 | `/board` | 确认进度、未确认人员、异议人员，按状态筛选，按所隔离 |
| 实验追溯 | `/trace` | SVG 链路图：结果版本 → 运行 → 实际使用的代码/数据/配置/日志版本 |
| 共享授权 | `/sharing`、`/download/<version_id>` | 按版本申请与审批、有效期 1–365 天、撤销、下载统计与日志 |
| 组织与人员 | `/people/`、`/people/new`、`/people/institute`、`/people/<id>/edit` | 维护研究所信息、人员档案与离所/账号启停用（仍有未结束批次待确认的共同作者转为“仅作者确认”，批次结束后自动彻底停用）、录入人员并开通账号（至少分配一个角色）、角色分配（每个账号至少保留一个角色；撤销写 `revoked_at` 保留历史） |

### 版本管理操作

在「论文与材料」中上传稿件、代码、原始数据、配置、日志与结果。每次运行记录真实使用的版本、起止时间、参数和软硬件环境，这些信息在登记时即为必填，因为运行与任务写入后不可修改或删除；只有空白的内容会被数据库的检查约束拒绝。实验页按任务列出折叠卡片，展开后查看该任务的每一次运行；卡片上的「追加运行」会预选所属任务。点击结果文件反查对应运行。

图表编号属于“某一版稿件引用了某项结果”。负责人上传新版论文稿后，在论文详情的「稿件引用」页签中选择这版稿件，勾选它使用的结果并填写图号，点击「保存稿件引用」只保存稿件、结果、图号和结论，不会发起汇交。稿件一旦被汇交批次冻结，引用就随稿件版本定下来，不能再修改；要修改必须上传新版论文稿。已被冻结过的稿件可以继续用于下一轮发起确认，但提交的引用必须与冻结时保存的完全一致。需要送审时，进入一级模块「汇交批次」点击「发起新一轮汇交」，选择没有未结束批次的论文；在核对页补充本轮参数、环境和附加材料后，点击「冻结内容并发起全员确认」。仅补充环境描述无需重新上传文件，真正重跑时应另建运行。

- `paper_version_result` 保存各稿件的当前引用，`batch_result` 另存每轮确认的引用。稿件被批次冻结之后，它的 `paper_version_result` 不再改动，`batch_result` 另有只读触发器保护，两者都不会被后续操作改变。
- `batch_run` 按批次保留环境与参数，代码、数据、配置和日志均通过 run_id 追溯到不可变的实验运行。选中不同运行时可在同一轮收录同一材料的多个实际版本。
- `sp_check_snapshot` 在发起确认、正式送审和通过归档前检查冻结清单。批次列表中的每条批次都可打开统一的批次详情查看冻结快照。
- `paper_maintainer` 把维护范围限制到负责人在作者页按论文直接授权的项目；内部或外部在职且账号启用的人员均可被负责人直接指派，不再要求管理员预先分配 `MAINTAINER` 全局角色。访问策略统一在 `app/access.py`：论文负责人、授权维护成员始终可访问；本所管理员能看本所全部论文，但材料版本只能查看、下载冻结进批次的；当前论文作者可只读打开论文工作台，但材料、实验和稿件引用仍按其可见版本过滤，确认或撤回确认不改变可见性；批次作者可访问所属批次的冻结内容，历史批次仍可在“汇交批次 → 历史批次”中只读回看；材料版本的生效公开级别中，已归档版本取最近一次收录它的获批批次快照级别，未归档版本取论文当前的 `public_level`。`PUBLIC` 对所有登录用户开放，`INSTITUTE` 仅对本所在职内部成员开放，`PROJECT` 仅对当前论文作者开放，`CUSTOM` 仅对按版本批准且未过期的授权开放。按版本授权只针对具体版本，不扩展到论文详情、其他材料或新增版本；论文详情、材料列表、实验追溯、共享申请目录和下载使用同一套可见性判断。共享申请目录只展示论文标题、材料类型、版本号和材料名称。

## 四、数据库设计要点

- **批次即快照**：`batch` 保存标题、公开级别、作者总数快照，`batch_author`/`batch_material`/`batch_run`
  冻结本轮作者名单、材料版本与实验信息；发起确认后不再随当前值变化。
- **确认必须属于本批次名单**：`confirmation(batch_id, person_id)` 以复合外键指向
  `batch_author(batch_id, person_id)`，两个独立外键做不到这一点。
- **每篇论文只有一个未结束批次**：`batch.open_key` 生成列 + 唯一索引。
- **审核记录区分受理人与结论人**：`review.reviewer_person_id` 记受理管理员，`review.decider_person_id` 记作出通过/退回结论的管理员；审计触发器按结论人记日志。
- **一篇论文可多次归档**：`archive.batch_id` 唯一、`paper_id` 不重复约束；`paper.current_archive_id` 以循环外键指向档案。
- **授权到版本**：`access_request_item(request_id, version_id, valid_until)`，新增版本不自动继承授权；
  `access_request.revoked_at` 支持撤销；`download_log` 记录每次下载用于统计与审计。
- **多研究所隔离**：论文、批次、材料都带 `institute_id` 维度，服务端在每个入口校验，不依赖页面隐藏。
- **约束分层**：C1—C20 及实验必填、运行状态与结束时间一致性（C25、C26）为声明式约束；实验运行引用的版本必须类型正确且属于本论文（C22）由 `BEFORE INSERT` 触发器实现；其余跨表规则由存储过程与事务实现，清单见 `01_schema.sql` 末尾注释。

## 五、数据库编程

| 对象 | 文件 | 说明 |
|---|---|---|
| 视图 | `03_views.sql` | `v_handover_overview`（汇交总览，论文列表页读取它）、`v_paper_version`（论文版本） |
| 查询 | `04_queries.sql` | 确认明细（关联）、未完成确认论文（聚合 + 存在性判断）、结果反向追溯（多次自连接） |
| 存储过程 | `05_procedures.sql` | 提交审核 / 受理 / 通过归档 / 退回，以及快照校验 `sp_check_snapshot`（发起确认、送审、归档前检查冻结清单）；`SELECT ... FOR UPDATE` 锁批次行，`SIGNAL 45000` 报业务错误，`EXIT HANDLER` 异常回滚，受理/通过/退回复核本所管理员身份，且负责人不能审核自己论文的批次 |
| 触发器 | `06_triggers.sql` | 17 个：确认审计、材料版本只增不改、上传审计、审核结论留痕，2 个实验引用校验触发器（运行引用的代码/数据/配置/日志版本、结果引用的结果版本须类型正确且属于本论文），以及 11 个历史记录只读保护触发器（运行、结果、批次快照等不可改不可删） |
| 索引分析 | `07_explain.sql` + `docs/执行计划分析.md` | 复合索引、覆盖索引与 2 万行数据量实验 |

## 六、测试

```bash
python tests/run_all.py                    # 全部五个套件（默认模式，会重建 paper_hj）
python tests/run_all.py main               # 只跑主流程
python tests/run_all.py --isolated         # 隔离模式：临时库 + 临时上传目录 + 自动启动 Flask
python scripts/verify_part4_db.py          # 启动独立 Flask，只使用本次创建的 part4_* 库
python scripts/verify_part4_upgrade.py     # 只使用本次创建的 upgrade_* 库
```

- 默认模式每个套件开始前重建 `paper_hj` 并重新生成 `uploads/` 下的演示文件，测试互不影响、可重复执行。
- `--isolated` 模式不需要预先启动服务：自动创建 `paper_hj_test_*` 临时库与临时上传目录，在随机端口启动 Flask，结束后删除，不会改动 `paper_hj` 与 `uploads/`。
- 结果写入 `docs/测试结果.json` 与 `docs/测试结果.md`；详细报告见 `docs/测试报告.md`。
- 当前规模：[237 项回归检查通过](docs/测试结果.md)（录入创建 56 / 主流程 63 / 异常 49 / 版本管理 60 / 并发 9）；两个 `verify_part4_*.py` 脚本是常规套件外的数据库层/升级路径专项验收。
- 全路由权限矩阵：2026-12-20 在隔离临时库完成（41 条路由/51 个方法组合 × 未登录、普通用户、外所管理员三种身份），发现并修复 1 处跨所人员账号/角色越权；结果见 `docs/测试报告.md` 第十章。
- 第二部分补充自动化测试位于 `tests/part2/`，先启动服务后运行 `python tests/part2/run_part2.py`；当前 103 项，独立于主套件，测试前同样会重建 `paper_hj`。
- 第五部分补充自动化测试位于 `tests/part5/`，运行 `python tests/part5/run_part5.py`；复用主套件的隔离模式，不改动 `paper_hj` 与 `uploads/`；当前 111 项，独立于主套件。
- 第二部分已完成内容和剩余待办见 [第二部分完成情况与待办](docs/第二部分-完成情况与待办.md)。
- 第二部分接口与共享文件交接见 [第二部分跨部分交接](docs/第二部分-跨部分交接.md)；验收勾选见 [第二部分完工清单](docs/第二部分-完工清单.md)。

## 七、第二阶段交付物

| 交付物 | 位置 |
|---|---|
| 项目报告（续写第一阶段，合并为完整版） | `docs/科研论文原始数据汇交管理平台-最终报告.docx` / `.pdf` |
| 测试报告 | `docs/测试报告.docx` / `.md`、`docs/测试结果.json` |
| 执行计划与索引分析 | `docs/执行计划分析.md`、`db/07_explain.sql` |
| 部署说明 | `docs/部署说明.md` |
| 演示脚本与分工说明 | `docs/演示与分工说明.md` |
| 自动化测试 | `tests/`（`python tests/run_all.py`） |
| 演示材料占位文件 | `uploads/`（由 `scripts/make_demo_files.py` 生成） |

## 八、已知限制

- `uploads/` 中的演示文件是脚本生成的**合成占位文件**，体积与库中记录的原始 `file_size` 不一致；
  材料版本按“只增不改”原则不可回写，故保留汇交时的原始元数据。
- 并发控制依赖 InnoDB 行锁；存储过程、批次确认、撤回确认、异议、整体撤回与 `save_selection()`，以及第一部分的人员管理事务（`new_person()`、`update_roles()`、`institute_edit()`、`edit_person()`）已对 MySQL 1213/1205 做有限次重试，`verify_part4_db.py` 含 20 会话专项验证；数百连接容量/长时间压测和其他事务路径的统一重试未实现。
- 提高要求中未实现：邮件提醒与催办、大文件断点续传、对象存储；已实现多研究所隔离、
  授权有效期与撤销与下载统计、可视化追溯。
- 备份与巡检由 `scripts/backup_data.py`、`scripts/health_check.py` 配合 Windows 任务计划提供，
  未接入常驻监控平台、即时告警与自动恢复演练。

## 九、备份与巡检

```bat
:: 备份数据库与 uploads/（默认保留最近 7 份，可用 --keep / --out 调整）
.venv\Scripts\python.exe scripts\backup_data.py

:: 健康巡检（HTTP、MySQL、上传目录、最近备份）
.venv\Scripts\python.exe scripts\health_check.py
```

生成的备份在 `backups\paper_hj_<时间戳>\`（包含 `paper_hj.sql`、`uploads\` 和 `manifest.json`），巡检日志在 `logs\health_check.log`；两个目录都不纳入 Git。`health_check.py` 全部通过返回 0，有失败或警告返回非 0。两个脚本可配合 Windows 任务计划定期执行，配置示例见《部署说明》8.4 节。
