# 篮球技术台 · 单节回看（按比赛钟找判罚录像）

一个 Flask 单页式演示应用：上传某一节比赛原片后，裁判按**画面整秒**录入
**开表 / 停表 / 拨表**标记与开局/拨表后的剩余秒数；输入任意剩余秒数即可列出
全片所有连续命中的画面区间（停表长区间、走表单秒、拨表后重现都算），点选回放；
在命中区间内圈出待核片段并保存，服务端按**保存那一刻生效的计时**复核
“原片段整段是否仍对应原读数”，通过才确认存证，否则保留待核并提示重选。
计时标记与证据全部存入 SQLite，视频文件落数据目录，可用 Docker Compose 一键启动。

---

## 1. 快速开始（Docker Compose，推荐）

```bash
# 在仓库根目录（含 docker-compose.yml）
docker compose up --build
```

首次启动会构建镜像（安装 Flask + gunicorn），随后：

- 演示网页：<http://localhost:8000/>
- 健康检查：<http://localhost:8000/healthz>
- 宿主机端口可用 `PORT=8010 docker compose up --build` 改映射端口（容器内固定 8000）。

数据持久化在命名卷 `clock-review-data`（挂载到容器 `/app/data`）：

```
/app/data/clock_review.db      # SQLite：节次、标记、证据
/app/data/uploads/<uuid>.mp4   # 上传的原片与内置演示片副本
```

停止与清理：

```bash
docker compose down            # 停止，保留数据卷
docker compose down -v         # 停止并删除数据卷（清空所有节次/证据）
```

> 镜像已内置一段 90 秒、画面烧录了整秒数字的演示片 `static/demo/demo-quarter.mp4`
> （约 200KB，H.264）。打开首页点「**载入内置演示片段（90 秒）**」即可立即体验，
> 该演示节次自带一套覆盖全部规则的标记、1 条已确认证据和 1 条待核证据。

## 2. 本地直接运行（不使用 Docker）

需要 Python 3.11+（仅依赖 Flask；测试/生成演示片另需开发依赖）：

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # Flask + gunicorn
# 或 pip install -r requirements-dev.txt # 额外装 pytest/pillow/imageio-ffmpeg

python -m app.server                     # 默认 http://127.0.0.1:8000
# 生产式 WSGI 启动（与容器内一致）：
gunicorn -w 2 -b 0.0.0.0:8000 app.server:app
```

可选：重新生成内置演示视频（仓库已附带成品，通常无需执行；需要
`pillow` 与 `imageio-ffmpeg`，后者自带 ffmpeg 二进制）：

```bash
python tools/make_demo_video.py --seconds 90
# 或命令行直接播种演示数据：
python -m app.seed
```

环境变量：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `DATA_DIR` | `<仓库>/data` | SQLite 与 uploads 目录 |
| `HOST` | 本地运行 `127.0.0.1`；镜像内 `0.0.0.0` | 监听地址 |
| `PORT` | `8000` | 监听端口 |

## 3. 裁判操作流程（页面）

1. **建节次**：首页填写标题、开局剩余秒数（默认 600，**开局默认停表**），
   选择本节原片（浏览器会自动读取时长），上传后进入回看页；也可直接载入内置演示片。
2. **录标记**：播放/拖动视频到目标整秒画面，底部「当前整秒 / 计时读数 / 走表或停表」
   实时显示；「录入秒数」可手动修正（或点「取当前帧」）。
   - **▶ 开表**：该整秒画面起走表；
   - **⏸ 停表**：该整秒画面起停住；
   - **⏱ 拨表**：在输入框填拨表后剩余秒数（留空则取该整秒当前读数）。
   - 规则：**拨表只能在停表时办理**（前端即时预检 + 服务端强制 400）；
     同一整秒可按操作顺序连续录入「停表 → 拨表」；走到 0 自动停住，
     到零后需先拨表才能再开表；标记可删除，删除后全片重算。
   - 页面右上「开局剩余秒数」可随时修正并保存，时间轴立即按新开局读数重算。
3. **查区间**：右侧输入一个剩余秒数（整数）点「查询」，时间轴蓝色带与结果卡片列出
   **全部连续命中区间**，并标注来源：开局停表 / 停表区间 / 拨表重现 / 走表瞬间 / 到零停住。
   点「▶ 回放区间」即从该区间首秒播到末秒结束（覆盖闭区间整秒槽），左上角显示回放标签。
4. **圈选待核片段**：点区间卡片「✂ 圈选片段」，在面板里用起止滑块/数字框
   （或「设为起/止秒」取当前帧）把片段收窄到命中区间内部。
5. **保存确认**：点「保存结果并确认」。服务端以**保存时刻的当前标记**重算：
   - 圈选片段每个整秒的读数都等于原查询读数 → `confirmed`，证据按**原区间与原读数**快照复播；
   - 任一整秒不一致 → `pending`，返回首个不一致秒的实际读数与中文提示，
     证据进入「待核」列表，点「重新选择片段」按原命中区间重新圈选。
6. **证据复播 / 去重**：已确认证据卡片点「▶ 按原区间复播」；对同一
   （节次, 片段起, 片段止, 原读数）重复确认只保留一条并幂等返回；待核记录在
   重新保存且通过后原地转为已确认。证据与节次均可删除（删节次同时删视频文件）。

时间轴上：彩色竖条为三类标记，蓝色横带为当前查询命中区间，绿色横带为已确认证据，
琥珀色横带为待核片段，黑色细线为播放头；点击时间轴可跳到对应整秒。

## 4. 计时模型（验收口径）

- 视频按整秒划分为秒槽 `s = 0,1,2,…`，秒槽 `s` 对应画面时间 `[s, s+1)`
  （即 `currentTime` 向下取整的整秒帧）。时长 `D` 的最后一个有效秒槽为 `ceil(D)-1`。
- 秒槽 0 的初始状态：读数 = 开局填入的 `initial_remaining`，**停表**。
- 从秒槽 `s` 推进到 `s+1`：若 `s` 槽走表且读数 > 0，则读数减 1；减到 0 时自动停表。
  停表期间读数不变。
- 标记按 `(sec, 录入 id)` 排序，作用于对应秒槽：开表置走表；停表置停；
  拨表把该槽读数改为新值并置停。开表所在整秒画面仍显示开表前读数，下一秒才减一。
- 命中区间 = 读数等于查询值的**极大连续秒槽闭区间** `[start_sec, end_sec]`；
  回放映射到视频时间 `[start_sec, min(end_sec+1, duration))`。
- 确认复核 = 用保存时的全部标记重算 `[seg_start, seg_end]`，要求逐秒读数
  全部等于 `query_reading`；否则记录首个偏差（如「第 50 秒当前读数为 66，原读数 77」）。

内置演示脚本（开局 120s，90s 片）的关键预期，可用于人工/自动验收：

| 查询读数 | 命中区间（秒槽） | 来源 |
| --- | --- | --- |
| 120 | `[0, 3]` | 开局停表 + 开表所在秒 |
| 103 | `[20, 29]` | 第 20s 停表区间 |
| 103 | `[55, 60]` | 第 55s 拨回 103 后重现 |
| 77 | `[45, 49]` | 第 45s 停表（第 50s 又拨到 66） |
| 66 | `[50, 54]` | 拨表区间 |
| 90 | `[30, 32]` | 拨表后到开表秒 |
| 89 | `[33, 33]` | 走表单秒 |
| 93 | `[70, 89]` | 末次停表到片尾 |

种子数据另含：已确认证据 `读数103 / 命中[20,29] / 圈选[22,26]`；
待核证据 `读数77 / 命中[45,54] / 圈选[48,52]`（因第 50 秒补了拨表 77→66 而未通过）。

## 5. HTTP API（JSON）

| 方法与路径 | 说明 |
| --- | --- |
| `GET /healthz` | 健康检查 |
| `GET /` | 节次列表页 |
| `POST /quarters` | 表单上传（multipart，成功 302 到回看页，支持无 JS 渐进增强） |
| `POST /api/quarters` | multipart 上传建节次，返回 `{quarter, markers, evidence}`（201） |
| `GET /api/quarters` | 节次列表（含标记/证据计数） |
| `GET /api/quarters/<id>` | 节次详情 + 标记 + 证据 |
| `POST /api/quarters/<id>/meta` | 修改 `title / duration / initial_remaining` |
| `DELETE /api/quarters/<id>` | 删除节次及其标记、证据、视频文件 |
| `POST /api/quarters/<id>/markers` | 新增标记 `{kind: start|stop|adjust, sec:int, remaining?:int}`；规则失败 400 |
| `DELETE /api/quarters/<id>/markers/<mid>` | 删除标记并重算 |
| `GET /api/quarters/<id>/timeline` | 逐秒 `{last_sec, duration, slots:[{sec,remaining,running}]}` |
| `GET /api/quarters/<id>/intervals?reading=N` | 全部命中连续区间 |
| `POST /api/quarters/<id>/evidence` | 保存圈选 `{reading,hit_start,hit_end,seg_start,seg_end}`；返回 `{status,duplicate,valid,message,evidence}` |
| `DELETE /api/evidence/<eid>` | 删除证据 |
| `POST /api/demo/seed` | 载入（或幂等返回）内置演示节次 |
| `GET /media/quarters/<id>/<stored_name>` | 视频分发，支持 `Range`（206/416）与 HEAD |

## 6. 目录结构

```
.
├── app/
│   ├── clock.py        # 纯函数计时引擎：秒槽状态机、区间枚举、片段复核
│   ├── db.py           # SQLite schema/连接（WAL、外键）
│   ├── services.py     # 业务事务：节次/标记/证据写入与判定、幂等去重
│   ├── media.py        # Range 视频发送（206）
│   ├── seed.py         # 内置演示数据脚本（HTTP 路由与 python -m app.seed 共用）
│   ├── config.py       # DATA_DIR 解析
│   └── server.py       # Flask 应用工厂 + 页面/API/媒体路由 + gunicorn 入口 app:app
├── templates/          # base / index / quarter / error（Jinja，无外部 CDN 依赖）
├── static/
│   ├── css/styles.css
│   ├── js/toast.js / index.js / quarter.js   # 原生 JS，node --check 通过
│   └── demo/demo-quarter.mp4                 # 内置 90s 带秒数演示片（随镜像发布）
├── tests/              # pytest：引擎单测 + Flask test client API 端到端（20 例）
├── tools/make_demo_video.py                   # 重新生成演示片
├── Dockerfile
├── docker-compose.yml
├── requirements.txt / requirements-dev.txt
└── README.md
```

## 7. 自测记录（本次交付已实际执行）

- `python3 -m pytest tests/ -q`：**20 passed**（计时模型/规则/区间/复核 11 例，
  上传、Range、标记规则、查询、证据确认/待核/幂等/重选、演示种子、删除 9 例）。
- `node --check` 三个前端 JS 文件：全部通过。
- 以 `python -m app.server` 实际起服务做了 curl 端到端核对：
  首页/模板/静态资源 200；`/api/demo/seed` 生成 9 标记 + 1 确认 + 1 待核；
  `GET /quarters/1` 返回 10KB 页面且 `__INITIAL__` 数据完整；
  `intervals?reading=103` 返回 `[(20,29,'停表区间'),(55,60,'拨表重现')]`；
  视频 `Range: bytes=1000-1999` 返回 `206` + 正确 `Content-Range`；
  用真实生成的 mp4 走 multipart 上传（205310 字节一致）、录标记、
  确认通过/重复幂等（同 id、`duplicate=true`）、不匹配片段落待核并给出
  “第 50 秒实际 66”提示、走表中拨表返回 400 中文错误。
- 用 **jsdom 24** 加载真实运行页面执行前端交互冒烟：初始渲染 9 标记/1 确认/1 待核、
  查询出两个区间、圈选 `[55,60]` 保存后确认数变 2、重复确认出现“只记录一次”提示、
  第 33 秒走表时拨表被前端拦截且不发请求、补录停表后表格变 10 行、
  保存开局剩余秒数触发重算 —— 结果 **SMOKE PASS**。
- 用与 Dockerfile 相同的 gunicorn 命令（2 worker，`app.server:app`）实测启动：
  `/healthz`、播种、回看页、静态 JS、Range 206 均正常，信号优雅关闭。
- `python -m app.seed` CLI 在独立 `DATA_DIR` 下成功建库并复制演示片。
- `docker-compose.yml` 经 PyYAML 解析通过；Dockerfile 按 `python:3.11-slim`
  编写，`.dockerignore` 仅放行内置演示 mp4。

## 8. 交付核对

**已完成**

- Flask 单节回看页（上传原片、HTML5 播放器、整秒捕获/手动修正、时间轴、标记表）。
- 完整计时状态机：开局剩余秒数可填且默认停表；开/停/拨表按整秒录入；
  拨表仅限停表（前后端双重校验，同秒按录入顺序）；走表每秒减一；到零自动停住。
- 剩余秒数查询：枚举全片全部连续命中区间，覆盖停表长区间与拨回重现，标注来源，
  一键按区间回放（带范围结束控制与标签）。
- 裁判在命中区间内圈选片段（滑块/数字/取当前帧，约束在区间内）。
- 保存确认以服务端保存时刻的标记重算为准；整段对应原读数才确认，否则落待核、
  返回偏差明细并提示重选；待核可重新选择/重存，通过后转确认。
- 已确认证据保存原区间与原读数快照并可照此复播；同键重复确认幂等只记一次。
- SQLite 三张表（quarter/marker/evidence，外键 + 唯一约束 + WAL），
  视频文件按 UUID 落 `DATA_DIR/uploads`；提供删除节次/标记/证据。
- Dockerfile + docker-compose.yml（命名卷持久化、健康检查、gunicorn 入口），
  内置 90 秒带秒数演示片与一键种子脚本/按钮，开箱即可演示完整业务闭环。
- 20 个 pytest 用例、jsdom 交互冒烟、curl  live 核对、gunicorn 启动核对。

**已验证（在本构建环境中实际运行）**

- 后端规则与 API：pytest 全绿；live HTTP 全流程 curl 核对通过（见第 7 节）。
- 前端逻辑：`node --check` + jsdom 真实 DOM 交互冒烟通过。
- 容器入口等价物：gunicorn `app.server:app` 实测通过；Compose YAML 可解析。

**待补 / 已知限制（如实说明）**

- 本构建环境**没有 Docker 守护进程/CLI**，因此未能在此机实际执行
  `docker compose up --build` 构建镜像；镜像内依赖安装与启动路径已用同版本
  Python 3.11 + Flask 3.1.3 + gunicorn 23.0.0 在宿主机等价验证，
  但首次在装有 Docker 的机器上构建仍需联网拉取 `python:3.11-slim` 与 PyPI 包。
- 未做真实浏览器（Chrome/Edge）人工点击与视频画面观感验收；jsdom 不解码视频，
  播放/拖动的实际画面效果依赖浏览器对 H.264 mp4 的支持（内置片与常规手机录像均为
  H.264；若上传 HEVC/MKV 等浏览器不支持的编码，需先转码，应用不做服务端转码）。
- 定位为单机技术台演示工具：无登录鉴权、多用户与权限隔离；gunicorn 2 worker
  + SQLite WAL 适合低频演示，不建议直接用于高并发生产。
- 标记秒数基于 `Math.floor(currentTime)` 的整秒槽模型；若裁判需要亚秒级
  或按帧（如 25/30fps）精度，需要另行扩展数据模型与录入控件。
