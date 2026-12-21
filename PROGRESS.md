# にじたま 工具箱 —— 项目交接文档

> 给「重新开始一个会话的 AI」看。
> 最后更新：2026-12-21，版本 **1.13.3**
> 新会话请先读完这份 + `CHANGELOG.md` 最近十来个版本，就能直接接手；更早的历史在 `CHANGELOG-旧版本.md`，不用读。

---

## 〇、最快接手方式

1. 读本文件 + `CHANGELOG.md`（了解最近的历史，旧版本都在 `CHANGELOG-旧版本.md`，别读）
2. 需要改哪块就看对应文件头部注释（都写了职责）
3. 改完**不用**每次都升版本：攒够 5 处改动、或用户明确说「升版本 / 写总结」时，再一起做这四件事：**升版本号** → **写 CHANGELOG** → **同步 `功能说明.md`（根目录 + docs/ 两份）** → **README 更新日志表换一行**
4. 不要没被要求就打包、就跑游戏测试

---

## 一、这是什么

自动刷 `https://nijitama.app/`（にじたま / 魂これ）副本的工具。
Python + PySide6 做界面，Playwright 通过 CDP 驱动真实 Chrome 操作游戏。

**核心原则**：战斗全程不干预，只在「任務報告書」出现后点一次「承認する」。

**两个运行模式**：
- `attach`（默认）：用户自己开游戏，工具箱连上去
- `oneclick`：工具箱自己启动浏览器

---

## 二、文件结构

```
nijitama-farm/
├── app.py           界面主程序（页面 + 主窗口，约 2100 行）
├── uiwidgets.py     通用控件（卡片/开关/计划方块…约 430 行）
├── gamebot.py       游戏驱动（约 2000 行，Playwright + Cocos JS）
├── worker.py        后台线程：BotWorker / ListWorker / HomeWorker
├── farmcore.py      刷本核心流程（与界面解耦）
├── config.py        配置读写（data/config.json）
├── paths.py         路径定位（区分源码/打包）
├── version.py       版本号唯一来源
├── docwatch.py      说明文档自动留档
├── sessionlog.py    滚动会话日志（写 data/session.log，512KB 裁一次）
├── weekdaylog.py    曜日任務留档（候选池 + 按游戏日的历史，写 data/weekday_history.json）
├── build_weekday_pool.py  从游戏主数据表重新生成曜日候选池
├── updater.py       检查更新 + 一键更新（只对打包版生效，源码版跳过）
├── make_icon.py     从 keyvisual.jpg 生成 app.ico
├── farm.py          CLI 版本（旧，保留但基本不用）
├── CHANGELOG.md     版本历史（只留最近 10 版，升版本时更新）
├── CHANGELOG-旧版本.md  老版本流水账（1.0 ~ 1.9.3，不用读）
├── PROGRESS.md      本文件
├── README.md        GitHub 首页说明
├── LICENSE          MIT
├── 功能说明.md       功能清单（给用户看，同步到 docs/）
├── assets/          app.ico / app.png / banner.png / keyvisual.jpg / icons/
├── docs/            使用说明.txt + 功能说明.md（打包时带上）
├── data/            config.json、日志、doc_history/、error.log
├── profile/         浏览器登录态（约 3.7 GB，不要删，也不许提交）
└── steps/           出错截图输出目录
```

**打包**：PyInstaller onedir，产物 `dist/nijitama-toolbox/`。
更新时只需替换 exe（约 3.6MB），运行库 `_internal/` 一般不变。

---

## 三、当前功能（v1.12.0）

| 模块 | 说明 |
|---|---|
| 启动游戏 | CDP 9222 驱动系统 Chrome/Edge，窗口小/全屏，声音开关 |
| 刷本 | 四个入口（净化巡历/四方山绘卷/夏日祭典/曜日任務），话和关卡从游戏里读 |
| 一直刷 | 只勾一个关卡时出现勾选框，勾上 `runs=0` 一直打，点停止才停 |
| 刷本计划 | 勾多关后成一行小方块（序号/次数/拖动/✕ 取消）；场次=计划总次数，跑一遍就停 |
| 暂停 | 立刻停手，本场由游戏自己打完停在结算界面；点「继续」先结算再接着刷 |
| 点不动自愈 | 关卡点了进不去 → 重建列表 → 重载自救（每场一次）；窗口冻结/没战场直接提示 |
| 曜日自動填充 | 跨天自动按 `assets/weekday_pool.json` 填好当天的关卡并全勾上，不用点刷新；开刷前跟游戏里的实际名单核一次；界面上那一行显示 `金曜日（周五）` |
| 曜日提醒 | 池子里没有当天数据时（游戏加了新关卡）才弹窗问是否刷新 |
| 检查更新 | 启动 8 秒后查一次 Releases（只查打包版），有新版弹窗：稍后 / 去网页 / 一键更新；刷本中不打扰 |
| 魂守优先级 | 运行设置里选「按数量」/「按种类」（小→中 可换序），只在「魂守不足」时生效 |
| 曜日留档 | 读到曜日关卡就按游戏日记进 `data/weekday_history.json`（留 120 天，跨天不清）；日志打一行「曜日留档：…」 |
| 汉化适配 | 中日文双语的卡片匹配 + 序号兜底 |
| 设置 | 窗口大小、声音、无头、GPU、清理浏览器缓存、**重启程序** |
| 日志 | 实时日志 + 「错误日志」/「会话日志」按钮，分别打开 error.log 和 session.log |
| 异常捕获 | 全局 excepthook + threading.excepthook，写 error.log 并弹窗 |
| 帮助 | 内置帮助面板（首次启动弹出，可勾不再提示）|
| 文档留档 | docwatch 每 3 分钟检查内容哈希，变化就存档 |

---

## 四、核心机制（改代码前必读）

### 1. 坐标换算
```
页面坐标 = 画布矩形 + 画布内坐标 × (rect.width / canvas.width)
```
用 `cc.view.getViewportRect()` 得到游戏可视区，**不要用 ScrollView 节点包围盒**。

### 2. 关卡列表是 InfiniteScroller
卡片只有滚到附近才创建。所以：
- 读列表必须 `collect_all_cards()`（边滚边收集）
- 找卡片必须 `click_card_smart()`（打分匹配 + 序号兜底）
- 不许只读容器里现成节点

### 3. 界面判定的坑
- `hasCardSub()` 只认 `activeInHierarchy` 的节点——退回菜单后旧卡片还挂着但都是 inactive
- 顶部菜单那一行是**一个节点带多个 Label**，里面的「曜日任務」会误命中正则
- 所以正则写成 `[月火水木金土日]曜(?!日任務)`

### 4. 滑动必须等惯性停
`swipe_list()` 结束后调 `wait_scroll_idle()`（连续两次偏移不变才算停），
否则算出的坐标是旧的，会点偏（曾经点到「四方山絵巻」横幅）。

### 5. 结算判定
- `Result` 节点在战斗中就有标签，**不能只看有没有标签**
- 正确信号：`Result/FinalResult` 激活 = 報告書出现
- 承認用 `ResultGamen.Approval()`（组件方法，与语言无关）
- 章末：`chapterEnd` 激活 + 点 `chapterEnd/dicision/stage`

### 6. 曜日任務入口
出陣菜单上**没有「曜日任務」按钮文字**，入口是 `topBtns/weekdayBtn`
（显示为「期間限定 金曜密着取材」卡片）。
优先用 `press()` 调 `StageWeekdayBtn@Buttons`，**不要靠坐标点击**。

### 7. 汉化适配
装了汉化脚本后关卡标题/副标题变中文：
- 打分：标题一致 +100，包含 +60；副标题一致 +50；数字一致 +25；类型一致 +20
- ≥120 才点，避免点到同名的素材关
- 不够分 → 按序号定位（序号语言无关）
- **序号必须按「全列表位置」记**：读取时若先过滤了剧情关再编号，点击时又用未过滤的列表，就会错位点到剧情关

### 8. 点击安全区与贴边
`scroll_card_into_view()` 里可用区是 `y1+95 ~ y2-110`（避开顶部横幅和底部工具栏）。
卡片只差几十像素时**不要判失败**——列表滚到底就再也动不了，会空转 8 次。
现在 `|y - 钳位后的y| <= 40` 就把点击点钳进可用区，照样点在卡片上。

### 9. 暂停 / 停止的语义（v1.6.1 起）
- **停止**：`_stop` 置位，所有导航函数、战斗循环都接 `stop_check`，1 秒内退出；游戏里那场照常打完
- **暂停**：`_pause`（`threading.Event`）置位 → `run_battle` 立刻返回 `paused`，**不再点承認**，
  这一场由游戏自己打完停在报告书；worker 挂起等恢复，恢复时先 `settle_to_list()` 把这场收尾
- 停止优先级高于暂停：`request_stop()` 会顺手清掉 `_pause`
- 新加任何长循环（导航、等待）都要带上 `stop_check` / `pause_check`，否则又会出现「按了没反应」
- 1.9.1 的教训：`to_home()` 当初就没这个参数，入浴那条链
  （`bath_heal → open_bath → to_home`）一路全是长等待，按停止还要再转半分钟才收手。
  **凡是会被别人长流程调用的函数，签名里都留 `stop_check=None` 并往下传**，
  别指望调用方在外面等它。

### 10. 窗口被遮挡会冻结游戏
Chrome 在 Windows 上会检测窗口是否被完全遮挡，被挡住就当成 hidden：rAF 停止、定时器降频，
Cocos 的逻辑全挂在 rAF 上，于是一起冻住。
启动参数已加：`--disable-backgrounding-occluded-windows`、`--disable-renderer-backgrounding`、
`--disable-background-timer-throttling`，并在 `--disable-features` 里加了
`CalculateNativeWinOcclusion,IntensiveWakeUpThrottling`。
**最小化仍然会停**，那是真 hidden，参数救不回来。

### 11. 输入卡死：鼠标只按下没松开，之后点什么都没反应Cocos 的点击靠「按下 → 抬起」配对。一次拖拽如果只发出按下、抬起丢失了
（脚本被强杀、Playwright 连接断开、`mouse.down()` 后抛异常都可能），
游戏内部会一直认为有一根手指还按着，之后所有点击都被当成那次拖拽的延续被吞掉。

表现很有欺骗性：画面照常在动（rAF 一秒 160 多帧）、按钮看着正常、
`pointerdown / mousedown / mouseup / click` 事件全都正常到达 canvas，但界面毫无反应。
关掉 `fade`、`mekakushiUD/L/R` 这些遮罩也没用——不是遮罩挡的。
**`press()`（直接调按钮 handler）不受影响**，所以脚本还能导航，
失效的只是所有靠鼠标坐标的点击：卡片、返回、出陣。

唯一可靠的恢复办法是重载页面（`reload_and_home()`），把游戏的输入状态整个重置。
2026-11-16 实测：卡住后无论 `mouse.up()`、关遮罩还是换新连接点，都不恢复；
`page.reload()` 之后点 MENU 立刻正常。

**1.6.5 起的处理**（改代码时别把这几条弄丢）：
- `Game.release_mouse()`：连接游戏后、以及 worker 的 `finally` 里各补一次 `mouse.up()`，
  正常退出路径不会再留下「按下」；被 SIGKILL 强杀时 finally 不执行，这一档挡不住
- 关卡点了进不去（`farmcore.run_once` 返回 `click_dead`）时：
  第 1 次 → `settle_to_list(force_refresh=True)` 重建列表；
  第 2 次 → `reload_and_home()` 重载自救，整场刷本只重载一次（`BotWorker._reloaded`）
- 重载前先用 `Game.frame_alive()` 读 `cc.director.getTotalFrames()` 有没有在涨：
  不涨说明是窗口最小化/被完全遮挡，直接提示停手，不白重载
- 列表 0 张卡（`no_cards`）先重建一次确认，还是空就直接说「这一话没有可打的战场」

### 12. 副本入口 → 话 → 关卡（1.7.0 起的结构）

选关界面是三层，判定只看 `stageState().type`：

| 层 | 判定 | 内容 |
|---|---|---|
| 入口菜单 | `type == 0` 且没卡片 | 顶部一排入口按钮（`topBtns/*`）|
| 章节列表 | `type == 0` 且有卡片 | 每话一张卡（`texts[0]` 话名、`texts[1]` 副标题）|
| 战场列表 | `type == 2` | 每关一张卡（`texts[0]` 关卡名、`texts[1]` 战场名）|

入口表在 `gamebot.ENTRIES`（显示名 / 内部键 / 节点名），加新入口只要加一行：

```python
("净化巡历", "junreki", "junrekiBtn"),       # 浄化巡歴
("四方山绘卷", "ayakashi", "ayakashiBtn"),   # あやかし討伐，进去标题才是「四方山绘卷」
("夏日祭典", "summer", "specialBtn1"),       # 期間限定1
("曜日任務", "weekday", "weekdayBtn"),       # 没有「话」这一层
```

流程：`open_entry()` 退到入口菜单 → 点入口 → 等章节列表 →
`enter_chapter()` 点话卡 → 切戦闘 → 等 `type == 2`。

- `read_chapters()` / `read_stages()` 是读取入口，都走同一套导航 + `collect_all_cards()` 滚动收集
- 卡片文字第 4 个字段（时间/地名/倒计时）是节点复用的残留，**不能当数据**，只认前两个
- 收集结果里会混进「戻る」返回按钮节点，`_clean_cards()` 会剔掉
- `_chapter_list_of` / `_battle_list_of` 记着「现在停在哪」，命中就不重复导航；
  `boot()` 和重载后要清零
- 关卡序号 `idx` 是**当前话战场列表里的位置**，跟读到的列表一起存，不再跨话通用

### 13. 刷本计划（1.8.0 起）

- 界面：lst_stages（CheckList：点整行切勾选，不选中所以不滚动）+ 计划区 PlanChip 两列网格
  （序号 / 关卡名 / 次数 / ✕），**竖向滚动，一屏两行半**（高度 90）
- 拖动时**边缘自动滚**：`_auto_timer`（30 ms）在指针进入视口上下 18 px 时按距离滚 2~14 px，
  滚完重算高亮。只靠 mousemove 事件驱动是不够的——指针停着不动就滚不起来
- 存法：`entries[entry].selected[章节键] = [{title, sub, times}, ...]`，**数组顺序就是刷本顺序**
- 顺序模式：`stage_order` = `picked`（默认，按勾选先后，**拖动**调）/ `list`（按关卡列表顺序，拖动禁用）
- 拖动：`PlanChip` 自己看按下/移动/抬起，松手把全局坐标交给 `_chip_moved` 算落在哪个方块上；
  **两个方块直接对调**（`sel[src], sel[tgt] = sel[tgt], sel[src]`），不是把后面整串挪一格；
  **不要**用 Qt 的拖放框架（InternalMove 会在拖完再删一次源行，第 1.8.2 版就栽在这上面）
- 勾选逻辑：勾上追加到末尾，取消摘掉，已有 `times` 保留
- 进度落盘：`run_progress = {sig, done, target, saved_at, why}` 写在 config 里；
  `sig` 是「入口 + 话 + 关卡×次数 + 顺序模式」的 sha1 前 16 位，计划一变就对不上。
  `_ask_resume()` 在 on_start 里问「继续 / 从头」，`BotWorker(start_done=N)` 从第 N 场接着跑；
  跑满 / 选从头 / 指纹不符三种情况都会清记录（日志各有一行）
- 摊平在 `worker.py`：`plan = [关卡 × times …]`，然后 `plan[done % len(plan)]`；
  `runs` 由计划自动求和（1.8.1 起没有手填的刷本次数），跑完一遍就停
- `CheckList.mousePressEvent` 故意不调父类，一次解决三件事：不触发「选中」→ 不自动滚动、
  不用瞄准小方框、也不会出现「Qt 勾一次 + 自己勾一次」的二次切换
- 次数框是 `ChipSpinBox`（1.8.8 起）：`focusInEvent` 里 `QTimer.singleShot(0, selectAll)`
  （直接 selectAll 会被随后的光标定位覆盖），`mousePressEvent` 只在点中 lineEdit 区域时全选
  （点上下箭头不该全选）；`Qt.NoContextMenu` 要同时设在 QSpinBox 和它的 `lineEdit()` 上，
  只设外层右键还有菜单

### 14. 曜日任務留档（1.9.7 起）

`weekdaylog.py` 干两件事，别把它当刷本流程的一部分——它只读不写游戏状态，出错全吞：

- `assets/weekday_pool.json`：从游戏主数据表 `Chapter` 段抽的候选池，
  7 天 50 条（36 常规 + 14 夏祭り）。字段 `name` = 任务名（`金曜出張任務　初級`）、
  `field` = 战场名（`やってる感のあるデータ収集`）。
- `data/weekday_history.json`：按游戏日（0 点重置那套算法）归档，留 120 天。
  同一天重复读只更新 `last_seen` / `reads`；列表变了把旧的塞进 `previous`（最多 5 份）。

匹配顺序：先找「任务名 + 战场名」都一致的（`exact`），一圈扫完没有才退到只对任务名。
**别改成先撞先返回**——同一任务名在池子里有多条（初級/中級、甲/乙），会串。
真机验证：`実地試験中の術式の改良` 一开始被错配到 `やってる感のあるデータ収集`（都是金曜出張任務 初級）。

池子里同时存原文和译文（`name`/`name_cn`、`field`/`field_cn`），
`pool_stages(lang=)` 按 `lang_mode` 挑：zh 中文、ja 日文、auto 优先中文。
`match()` 也两套都比，否则装了汉化时「这批属于哪一天」对不上。
游戏更新关卡后重跑 `python build_weekday_pool.py`，会把汉化表一起读进去。

1.9.8 起池子还兼任「每天自动填充」：`weekdaylog.pool_stages()` 按游戏日取当天名单，
`app._maybe_remind_weekday` 直接写进 config 的 `stages` / `selected`（同时标 `source="pool"`），
跨天不再弹窗。开刷时 `BotWorker` 看到 `source=="pool"` 会读一次真实列表替换掉，
读不到才继续用池子的——池子过时也不会点错关。

游戏加新关卡后重跑 `python build_weekday_pool.py`，池子重新生成。
池子放在 `assets/`，打包命令里的 `--add-data "assets;assets"` 已经带上。

---

### 15. 界面快照（1.12.0 起）

`Game.snapshot()` 一次 JS 调用（`__gt.snap()`）拍出当前界面，别再到处零散问 `ui_active`。

- 判断顺序**弹框优先**：先看 `Canvas/Confirm`、`Canvas/Info`。这俩是全屏遮罩，
  开着的时候游戏里按钮的 handler 全被短路（坑 #31、#39 都是它），先关框再谈别的
- 再认全屏界面：`battle`（reportReady 后变 `result`）/ `chapter_end` / `team` / `select` / `bath`
- 最后才认 `Canvas/UI`：`home` / `title` / `stage`（层级分 `entry` / `chapter` / `battle` / `weekday`）
- **只读 activeInHierarchy，不滚动、不收集卡片**（坑 #4：判定里滚一下就被当成点击）
- `screen_label()` 翻成人话，日志统一打「当前界面：选关/战场列表」
- `ensure_stage_select()` 按快照分派：认得出就直走，认不出退一层重拍，
  连退四轮才走 `to_home()`；`to_home()` 自己也加了「认不出先按返回」
- `screen_kind()` 保留老返回值（home / chapter_list / …），内部改成调 `snapshot()`，
  别处调用不用动

### 16. 浏览器选择（1.12.0 起）

- `config.browser`：`auto` / `edge` / `chrome` / `custom`，新配置默认 `edge`；
  **老配置迁移时写成 `chrome`**（别让升级一下就把登录目录换掉）
- `find_chrome(browser, custom_path)` 按偏好找，`auto` 是 Edge 优先
- 用户目录按浏览器分开：Chrome 用老的 `profile/`（登录态和篡改猴都在这），
  Edge 用 `profile-edge/`，自定义用 `profile-other/`
- 启动参数里加了 `msSleepingTabs,msEfficiencyMode`（Edge 私有省电功能），
  Chrome 不认识会忽略；但真机最稳还是去 Edge 设置里关掉那两个

### 17. 自动登录（1.12.0 起）

- 登录页是**普通网页表单**，不是游戏画布：`#email`（type=email）、
  `#password`（type=password）、`input[type=submit]`（value「ログイン」），页面里没有 canvas
- 所以 `page.fill()` + `click(submit)` 就够，**不用碰**手动操作时那个「点一下才出输入区」的弹窗
- `gamebot.auto_login(page, email, pw, log, stop_check)` 返回
  `ok / no_cred / no_form / failed / stopped`；点不到按钮按回车兜底，
  40 秒还停在 `/login` 就判失败，并把页面提示抄进日志
- `on_login_page(page)` 只认 URL 里的 `/login`
- 账号密码存 `data/account.json`，用 **DPAPI** 加密（`account.py`，纯 ctypes 调 crypt32），
  换 Windows 账户或换机器解不开；**空密码表示「不改」**，不会把已存的覆盖成空
  （以前是「没密码就整个不存」，只填邮箱的人什么都存不进去）
- 设置页那一行有自己的「保存」按钮（`save_account`），跟下面「保存设置」互不影响；
  只填邮箱时会弹「还差密码」，不假装成功
- 状态点「未检测到」的老 bug：`uiwidgets.ConnProbe` 调 `cdp_port_open`，那个函数文件里没有，
  异常被吞 → 永远 False。1.12.0 补上了实现（socket 探端口）
- 接入点：`BotWorker.run` / `ListWorker.run` 在 boot 前试一次；界面启动游戏后
  `LoginProbe` 线程 7 秒后试一次（正在刷本时跳过，免得两个 Playwright 抢同一个窗口）

---

### 18. Fluent 界面与主题（1.13.0 起）

- 主窗口无边框 + 半透明（`Qt.FramelessWindowHint` + `WA_TranslucentBackground`），
  `TitleBar` 自己处理拖动和最小化/最大化/关闭
- 颜色集中在 `THEMES`（dark / glass / light）和 `QSS_TEMPLATE`，`build_qss()` 生成样式；
  切换主题写 `config.ui_theme` 并 `QApplication.setStyleSheet`
- 左侧 `SidePane` 导航（主页 / 任务 / 设置 / 日志）；任务页顶部 `_farm_tab_btns` +
  `_farm_pages` 三个子选项卡
- 嵌套滚动：`CheckList.wheelEvent` 和 `InnerScrollArea.wheelEvent` 吃掉滚轮，不带动整页
- `ui_samples/` 只是界面样品，不打包

---

## 五、踩过的坑（别再踩）

| # | 坑 | 修法 |
|---|---|---|
| 1 | 战斗刚开始就点承認 → 卡死 | 看 `FinalResult` 是否激活 |
| 2 | 曜日任務只读到 2 关 | 正则要求「任務」太窄，改成「X曜」 |
| 3 | 剧情关卡被当战斗关 | 副标题 `クリア条件` 或无副标题 → 跳过 |
| 4 | 刷新时在菜单乱点 | 判定里滚动收集会拖屏，被当成点击；改轻量判定 |
| 5 | 点卡片点到横幅 | 等惯性停 + 二次确认坐标 |
| 6 | pythonw 异常静默 | 全局 excepthook + error.log + 弹窗 |
| 7 | 加序号时漏改返回值 | `_current_stage` 要返回 5 元组（含 cidx）|
| 8 | 界面卡顿 | 连接检测放后台线程，只在状态变化时更新样式 |
| 9 | 快捷方式图标空白 | Shell 读不到工作区目录，图标文件放 `%LOCALAPPDATA%` |
| 10 | 任务栏是 Python 图标 | pythonw 进程改不了，只有打包 exe 才行 |
| 11 | Chrome 吃 4GB 磁盘 | 启动参数禁 `OptimizationGuideModelDownloading` |
| 12 | 序号兜底点到剧情关 | 读取时过滤剧情关再编号、点击时不过滤，整体错一位；改成按全列表位置记 + 剧情关不点 |
| 13 | 最后一关永远点不进去 | 卡片 426 超出可用区上限 425（差 1px），列表到底滑不动；贴边 40px 内钳进可用区 |
| 14 | 按了停止还在导航 | 导航函数不查停止标志，一次 `to_battle_list` 要 75 秒；现在全接 `stop_check` |
| 15 | 窗口被挡住游戏就不动 | Chrome 遮罩检测→判 hidden→rAF 停；启动参数禁 occlusion 与 timer 节流（最小化仍会停） |
| 16 | 游戏画面偶发冻住 | 独显直连 + `--use-angle=d3d11` 下驱动重置（`nvlddmkm` Id 153）；显卡模式改三档，默认 auto 不加 GPU 参数 |
| 17 | 改了参数一边生效一边没有 | 启动参数曾在 `spawn_chrome()` 和【启动游戏】各拼一份，1.6.2 只改了一边。现在统一走 `gamebot.chrome_args()` |
| 18 | 脚本被强杀后游戏点什么都没反应，人手点也没用 | 拖拽只发了按下、抬起丢了，Cocos 一直等那次触摸结束。重载页面才能恢复（见第四节第 11 条） |
| 19 | 退层时按 `chapterBase/firstMenuBtn`，游戏直接回主页 | 那个按钮（`ChapterBackParentBtn`）是「回主菜单」，不是回上一层。只用 `backBtn` 一层层退，且等界面真的变了再按下一层 |
| 20 | 写死的关卡标题装了汉化就对不上 | 原来是日文原文 + 序号兜底在跑。1.7.0 起列表从游戏里读，读到的就是显示文字，语言无关 |
| 21 | 点靠下的关卡，列表自己往上滚 | QListWidget 选中某项时会把它滚到完整可见。自己处理 mousePressEvent、不走选中，顺带做到「点整行就勾」（CheckList）|
| 22 | 一点「读取」就 `name 'gamebot' is not defined` | `worker.py` 只写了 `from gamebot import PROFILE, Game, ...`，却在日志里用 `gamebot.ENTRY_NAME`。1.7.0 加了那两行文案，1.8.10 才补上 `import gamebot`。**改了 import 要顺手搜一遍模块名用法** |
| 23 | 日志框右键菜单是白底 | QMenu 是独立弹窗，样式表里没写规则就是系统默认色；而且它的 parent 可能是空的，只挂窗口样式管不到。要给 `QMenu` 写规则 + `QApplication.setStyleSheet(QSS)` |
| 24 | 曜日任務的列表和勾选跨天不清 | `_maybe_remind_weekday` 只弹窗、从没清过；`weekday.day` 写进去没人比对。曜日按天轮换，旧关卡点不到 → 一直撞「点不动」。跨天时清 `stages`/`selected`、`day` 置空 |
| 25 | 勾第 2 关后计划区只显示左边一半 | `QScrollArea` 不因内部重建重算 `sizeHint`，宽度停在 228；`widgetResizable` 把两块压成 105。`_fill_plan` 里按第一排方块自己算宽度设 `setMinimumWidth`（**不能读 `chip_lay.sizeHint()`，addWidget 后还没重算**） |
| 29 | 读别的入口（如四方山）概率性失败 | 1.8.16 只修了 `back_to_entry_menu`；`_wait_chapter_list` 和 `open_entry` 早退判断仍用 `stageState().type == 0`，游戏记着上次的 type=2 就判失败。改成看界面 + `_ensure_chapter_layer()` 退层 |
| 31 | 确认框出现却「没反应」 | 通用确认框挂在 `Canvas/Confirm`，**不在 `Canvas/UI` 下面**，所以 `screens()` 看不到它（以前把「弹了框」误判成「点了没动」）。要用 `confirm_open()` 单独查 |
| 32 | 按钮「按了没反应」 | 两件事：①鼠标坐标点击在入浴/确认框界面落不进去；②`press()` 直接调 handler，跳过按钮的按下/抬起状态，弹窗类按钮不吃这套。正解是 `tap_button()`：构造 `EventTouch` 调 `_onTouchBegan/_onTouchEnded` |
| 34 | 在入浴界面停住时，回主页白等 80 秒 | `to_home()` 只认识 Home/Team/StageSelect 等，入浴/选人这类子界面全不认识，转去等「開始」按钮。现在先按全局返回键 `DownBack/BackBtn`（handler `HomeBtn`） |
| 33 | 选人列表项的 Button 找不到 | `cc.Button` 挂在 `EnptyIcon/UIselectBtn/btn` 上，不在 `UIselectBtn` 本身 |
| 30 | 负伤停手后卡在编队界面 | `to_home()` 的界面表里没有 `Team`，转去等「開始」按钮（编队界面没有）→ 白等 80 秒失败两次。先按 `Team/returnBtn` 退回 |
| 28 | 进不去选关，一直「未进入战场列表」 | `back_to_entry_menu` 拿 `stageState().type` 当层数，游戏会记住上次的层（type=2），重开出陣时界面其实已在入口菜单。按 type 判断 → 多按一次 backBtn → 整个 StageSelect 被关掉 → 判失败。改成看界面：topBtns 亮着 + 没卡片 |
| 27 | 没人受伤也报负伤、直接停手 | 1.8.14 的词表里放了裸的「負傷/受伤」，又扫整个场景，撞上「承受伤害」「「负伤」时会加快CP」这类说明文案。只认带后缀的「負傷中/受伤中」，外加「整っていません」这类整句 |
| 26 | 角色负伤时反复重载游戏 | 弹窗「出陣の条件が整っていません / 安房(負傷中)」不匹配 `shortage_text()` 的词表（`整っていません` 是「いません」）；`start_battle` 干等 6 次 → 判卡死 → 重载。1.8.13 加 `blocked_text()` 认这句话，返回 `"wounded"` 让上层停手 || 35 | 刚切到战场列表，「滚动全列表也没找到」，可卡就在列表里 | `is_list_at_bottom()` 读不到滚动范围（内容还没撑开，`max.y` 是 0）就当成「已经到底」，一轮收工。改成「读不到 = 还没到底」，交给 `max_steps` 兜底 |
| 36 | 切界面那一下 `scroll_list_top()` 失败，之后只会往下滚 | JS 拿不到 scrollView 就回不了顶，`locate_card_by_scroll()` 又只会往下滚，顶部那几张永远看不见。回顶返回 False 时改用手势往下拉 6 次 |
| 37 | 负伤后卡在编队界面，白等 80 秒 | `press(Team/returnBtn)` 只调 handler，编队界面不吃这套（连按 12 次没反应）。改成 tap_button → 坐标点击 → press → 全局返回 四档，全失败就直接认输，不再去等「開始」 |
| 39 | 四档都「调用成功」，界面还是不动（1.9.5 挖到真凶：`Canvas/Info` 提示框挡着） | 把 `Buttons.TeamReturnBtn` 源码 dump 出来才看清：开头是 `&&` 短路，先查一个 `GV` 内部状态，不成立就整句跳过（连 SE 都不播）。按钮没坏、handler 也进去了，是游戏状态把「返回」挡掉——和第四节第 11 条「输入卡死」一个表现。现在先补 `mouse.up()`，四档仍失败就 `reload_and_home()` 重载自救（60 秒内只重载一次） |
| 38 | 按了停止还要再转 27 秒 | `to_home()` 没 `stop_check`，`bath_heal → open_bath → to_home` 整条链不查停止标志。补上参数并往下传 |

---

## 六、用户偏好（很重要）

1. **不要没让跑就跑游戏**——测试必须先问
2. **少截图**——一张图 1000-2000 token；能用文字/断言就别看图
3. **改完一次性打包**，不要反复构建
4. 文档由 AI 维护，但他会亲自改措辞去掉「AI 味」——**改之前先存档，尽量只增不删**；
   写文档别用模板腔（"首先/其次/总之"、排比句、过度总结），像人写的
5. 界面深色卡片风（参考 BetterGI）
6. 版本号：修 bug 升第三位、新功能升第二位、大改升第一位
7. 一次会话做很多事后**建议他开新会话**（每轮都要重发历史，越用越贵）；
   轮次 ≥100 时主动提醒（计数见工作区 `AGENTS.md`）
8. **PROGRESS.md / CHANGELOG.md / 功能说明.md 由 AI 维护**，用户不再手改；
   需求由用户提出，改完由 AI 一次性同步三份文档
9. 装软件默认放 **E 盘**（`E:\Apps\`），别占 C 盘；Squirrel 类安装包不认自定义路径时，
   先装默认位置再用 `mklink /J` 做目录联接

---

## 七、当前配置（data/config.json，config_version = 2）

```json
{
  "config_version": 2,
  "entry": "junreki",               // junreki / ayakashi / summer / weekday
  "entries": {
    "junreki": {
      "chapters": [ {...} ],        // 读到的话，新的在前
      "chapter": {"title": "...", "sub": "第一话"},
      "stage_lists": {"<标题\0副标题>": [ {"title","sub","idx"} ]},
      "selected":    {"<标题\0副标题>": [ {"title","sub"} ]}   // 勾了要刷的，按勾选顺序
    },
    "ayakashi": { ... }, "summer": { ... },
    "weekday": {"stages": [...], "selected": [...], "day": "2026-11-16"}
  },
  "chapter": {"title": "...", "sub": "第一话"},   // 运行中要刷的那一话
  "stages": [ {"title","sub","idx"} ],            // 运行中要轮刷的关卡（按顺序）
  "lang_mode": "auto", "runs": 5, "interval": 2.0,
  "mode": "attach", "after": "keep",
  "weekday_remind_day": "2026-11-09"
}
```

读写的入口：`config.get_entry / entry_stages / entry_selected / set_entry_selected`，
别直接动 `entries` 里的键。

游戏日 = `now.strftime("%Y-%m-%d")`（0 点重置，和游戏本体一致）

---

## 八、常用命令

```powershell
cd D:\Documents\deepseek-harness\default-workspace\nijitama-farm

# 语法检查
python -m py_compile app.py worker.py farmcore.py gamebot.py config.py paths.py version.py docwatch.py

# 源码运行
python app.py

# 重新打包
python -m PyInstaller --noconfirm --clean --windowed --onedir `
  --name nijitama-toolbox --icon "assets\app.ico" `
  --collect-all playwright --add-data "assets;assets" --add-data "docs;docs" `
  --hidden-import worker --hidden-import farmcore --hidden-import gamebot `
  --hidden-import config --hidden-import paths --hidden-import version `
  --hidden-import docwatch --hidden-import uiwidgets --hidden-import PySide6.QtSvg app.py

# 清掉测试残留的 Chrome
Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" |
  Where-Object { $_.CommandLine -like "*nijitama-farm*profile*" } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

# git（本机没装独立 git，用 GitHub Desktop 自带那份）
& "$env:DSH_HOME\git.ps1" status --short
& "$env:DSH_HOME\git.ps1" add -A
& "$env:DSH_HOME\git.ps1" commit -m "fix: ..."
& "$env:DSH_HOME\git.ps1" push origin main
```

**PowerShell 坑**：命令行里传含日文/引号的 Python 代码很容易被转义搞坏。
要跑多行 Python，**写成临时 .py 文件再执行**，别用 `python -c "..."`。

---

## 九、已知限制

| 限制 | 说明 |
|---|---|
| 战斗中无法中断 | 暂停只是脚本停手，游戏里那场要等它打完 |
| 角色负伤不能出阵 | 游戏会弹「出陣の条件が整っていません」；1.8.13 起脚本认这句并停手提示（1.8.14 又加固了一轮），但不会自己去治疗，得手动治 |
| 窗口最小化会停 | 被判成真 hidden，启动参数救不回来；挂着刷时别最小化，露一条边也行 |
| 同账号不能双开 | bot 和手动浏览器共用 profile |
| 换浏览器要重新登录 | 三个浏览器各一套用户目录（profile / profile-edge / profile-other），换来换去等于换登录态，汉化插件也要重装 |
| 打包版会自己查更新 | 1.10.0 起启动即检查，可一键更新（只换 exe 和 docs/）；源码版不检查，改完重开就生效 |
| 界面滑动观感一般 | 为了定位准确故意放慢，不要轻易改 |
| 脚本被强杀后可能点不动 | 触摸卡在「按下」状态，人手点也没用；重载页面恢复（见第四节第 11 条）|

---

## 十、待办（用户还没要，别自作主张做）

- [ ] 战斗失败/撤退检测
- [ ] 多套关卡配置
- [ ] 掉落物品名映射
- [x] **一直刷**（1.9.0 已完成，走方案 B）：只勾一个关卡时计划区出现「一直刷」勾选框，
      勾上 `runs=0`（worker 里 0 = 无限），收尾时不写「跑满」也不留续跑记录
- [x] **负伤自动入浴恢复**（1.9.0 已完成）：检测到角色负伤 → 自动放进浴槽 → 停手提示恢复时间
      （泡着不能出阵，所以不能边泡边刷；治愈时间 ∝ 掉血量，实测 4% 血约 1 小时）
      **已抓到的结构（2026-12-10）**：
      - 入口：`mainMenu/bathBtn` → handler `BathBtn`
      - 四个槽：`Bath/{u,d}/bathPlate` 和 `.../bathPlate copy`
      - 槽状态：`face`(BathTouchFace) 亮 = 有人泡着，`nokori/countdown/{hr,min,sec}` 读剩余时间；
        `SelectBtn`(KunitamaSetBtn) 亮 = 空闲可点；`quickBtn`(QQBtn) 亮 = **该槽已解锁**
        （锁着的槽 quickBtn 是 off，别点它的 SelectBtn，会弹购买）
      - 选人界面：`Select`，列表项 `scrollView/view/content/EnptyIcon[i]/UIselectBtn`（handler Touch，只能真点），
        血条 `.../UIselectBtn/hpBar/{red,bar}`，**血量 = bar.width / red.width**（满血 50）
      - 排序：`Select/sortParts/sortBtn`(SelectChangeSortType) 可切到「負傷度」
      - 加速 `QQBtn` 要花资源，默认不用
- [x] **魂守不足自动换魂守**（1.9.0 已完成）：出陣时魂守不够/耐久耗尽 → 自动换成可用的。
      **已确认**：列表项 `Select/scrollView/view/content/EnptyIcon[i]/UIselectBtn/btn`；
      `numberUp.num` = 耐久（20=小 / 50=中 / ≥100=大），`timeLimit/myNumber.num` = 所持；
      「全員」= `Select/flagBtn`(SelectFlagBtn)，所持 >6 才用；换装不扣所持，打过一场才消耗

---

## 十一、GitHub

仓库：https://github.com/pangXiongYuan/nijitama-toolbox （MIT）

**发版流程**：

1. 改 `version.py` → 写 CHANGELOG → 同步 `功能说明.md`
   （根目录和 `docs/` 是两份副本，**都要改**）→ README 的「更新日志」表加一行
   （只留最近三版，最老的一行删掉）
2. `git add -A` → `git commit -m "..."` → `git tag -f vX.Y.Z`
3. `git push origin main` → `git push -f origin vX.Y.Z`
4. 建 Release：**说明里只放下载信息，不要抄更新日志**（用户明确要求），
   更新记录看 README 的「更新日志」表和 CHANGELOG
5. 打包 → 两个 zip 传到 Release，**文件名带版本号**：
   - `nijitama-toolbox-vX.Y.Z-full.zip`：整个 `dist/nijitama-toolbox/`（约 86 MB，含运行环境）
   - `nijitama-toolbox-vX.Y.Z-update.zip`：**exe + docs/ 两份说明**（约 3.5 MB）。
  目录结构照安装目录来：

  ```
  nijitama-toolbox.exe
  docs/使用说明.txt
  docs/功能说明.md
  ```

  为什么要带 `docs/`：`load_doc()` 的查找顺序是「exe 旁边 → exe 旁边的 docs/ →
  内置 _internal/docs/」，把说明放进 update.zip 的 `docs/` 就能盖掉内置那份，
  一键更新时文档跟着一起换。只放 exe 的话，用户更新完看到的还是旧说明。
   - 下载页提示写「第一次用下带 full 的，更新下带 update 的」，提示本身不带版本号，
     这样每次发版只换文件、不用改文案

`profile/`、`data/`、`steps/` 已在 `.gitignore` 里，别解开。

---

## 十二、交接状态（2026-12-21）

**当前**：版本 **1.13.3**，**已打包、已发版**。
tag `v1.13.3`，Release 上两个 zip 都在；线上最新就是这版。
- 发布提交 / tag / 当时远端 main：`1e4f80bb876b4ab47d990660a5d608a81892874e`（2026-12-21 01:45 发布）
- Release：https://github.com/pangXiongYuan/nijitama-toolbox/releases/tag/v1.13.3
- 两个 zip 上传后用 GitHub API 的 sha256 digest 核对过，和本地产物一致；本机直连 github.com 下载 Release 文件会被 reset，是网络问题，不是资源坏了
- 改文档前的备份在 `data/doc_backup_202612210141/`

**1.13.3 改了什么**（细节见 CHANGELOG）

- 自动更新下载进度窗：`updater.download(progress=, status=)` + `app.UpdateProgress`，显示连接状态和 MB/百分比，下载完解压替换
- 浏览器设置和用户目录对不上时提示：`profile_has_game_login()` + `_check_profile_mismatch()`，启动 3 秒后和点「启动」时各查一次；当前浏览器目录没登录记录、别的目录有就写日志并弹窗（只弹一次），提示去设置换浏览器或把旧目录改名换回来
- `profile_for("auto")` 跟 `find_chrome` 一样 Edge 优先，有 Edge 时用 `profile-edge/`（修掉自动浏览器错用 Chrome 目录）
- `app.py` 补 `from pathlib import Path`，读 Chrome 启动日志不再被吞 NameError
- 验证：`py_compile` 通过；临时目录测了 `profile_has_game_login` 空目录/有 cookie、`profile_for("auto")` 有/无 Edge、离屏 `_check_profile_mismatch` 只弹一次

**1.13.2 改了什么**（细节见 CHANGELOG）

- 自动更新检查的 curl 兜底强制 UTF-8 解码，不再因为中文 Windows 默认 GBK 而失败

**1.13.1 改了什么**（历史记录）

- 按钮加了按下、焦点和禁用反馈；主页启动按钮连上游戏后变灰显示「游戏中」，关掉窗口恢复「启动」
- 计划次数框整块显示文本输入光标
- 旧 profile 启动会多开恢复的旧标签页：启动前清会话记录，并加启动参数禁用会话恢复

**1.13.0 改了什么**（历史记录）

- 全新 Fluent 风格界面：左侧导航（主页 / 任务 / 设置 / 日志），无边框窗口 + 自绘标题栏
- 深色 / 半透明 / 亮色三套主题，默认深色，切换记在 `config.json` 的 `ui_theme`
- 任务页顶部子选项卡：任务 / 运行设置 / 最近日志；运行控制卡片压成两行
- 关卡列表和刷本计划各自滚轮；计划框与关卡列表同宽；关卡列表固定高度 132
- 修入浴满槽等待、出阵拦截原因误判、魂守逐个装 0 个 / 按种类不换档、曜日不再自动勾选等

**1.12.0 改了什么**（历史记录）

- 界面快照 `Game.snapshot()` + `ensure_stage_select()`：刷本前和每轮开头先认界面，
  停在编队 / 入浴 / 报告书 / 公告上能自己退回来（机制见第四节第 15 条）
- 浏览器可选：设置页一行「浏览器」（自动 / Edge / Chrome / 自定义 + 路径），
  新配置默认 Edge，老配置迁移成 Chrome；三个浏览器各一套用户目录（第四节第 16 条）
- 自动登录：登录页是普通表单，`fill` + 点按钮即可；账号密码 DPAPI 加密存在
  `data/account.json`（第四节第 17 条）
- 「浏览器路径」那个输入框去掉，「自定义…」选中即弹文件选择框
- 删掉「清理浏览器缓存」整块功能（卡片 + 两个方法 + 四个辅助函数）
- `config_version` 2 → 3

**下次发版**：重打包 → `make_release_zip.py` → 按本节下面的 API 流程推代码、
建 tag、传两个 zip（update 必须带 `docs/使用说明.txt` + `docs/功能说明.md`）。

打包产物（1.13.3，2026-12-21 构建）：

| 文件 | 大小 | 说明 |
|---|---|---|
| `dist/nijitama-toolbox/` | 约 225 MB | onedir 产物目录 |
| `dist/nijitama-toolbox-v1.13.3-full.zip` | 88.60 MB | 整包，第一次用下这个 |
| `dist/nijitama-toolbox-v1.13.3-update.zip` | 5.51 MB | exe + docs 两份说明，老用户覆盖即更新 |

桌面 `D:\Deskstop\nijitama-toolbox-v1.13.3-full.zip` 也放了一份（给朋友用）。

exe 单独约 5.78 MB。两个 zip 由 `make_release_zip.py` 生成，别再手搓。

**发版网络（2026-12-12 实测）**：`git push` 直连 `github.com:443` 还是会被 reset
（重试三次全挂），但 `api.github.com` / `uploads.github.com` 直连正常。
所以代码和文档改走 GitHub API 推（blobs → trees → commits → PATCH ref），
tag 和 Release 也在 API 里建，两个 zip 用 curl 传（update 5 秒、full 13 秒）。
下次发版按这个来，别在 `git push` 上耗时间。

**这次发版（1.13.3）的流程记录**：blobs → tree（base_tree 用当时远端 main 的 tree）→ commit → PATCH main → 建轻量 tag → 建 draft Release → 传两个 zip → PATCH draft=false；共推了 10 个文件（app.py / gamebot.py / updater.py / version.py / CHANGELOG.md / README.md / PROGRESS.md / 功能说明.md / docs/功能说明.md / docs/使用说明.txt）。

**本地 git 没同步**：本地 HEAD 还停在 `54e9aa4`（1.13.2），远端 1.13.2 的提交是 `40dc7516...`，两边有几个文件的 blob 不一样（如 CHANGELOG.md、`assets/weekday_pool.json`、`nijitama-toolbox.spec`），但工作区内容已经和远端一致。**下次发版别拿本地 HEAD 当基准，先用 API 读远端 main 的 commit/tree。** 本地 `git status` 里那 10 个 M 是这次已经通过 API 推上去的改动，不是没提交的活。

**发版通道备忘（这台机器专用）**：
- `api.github.com` → `--resolve ...:140.82.112.6` 可用
- `uploads.github.com` → **只有** `20.205.243.161` 能传，`140.82.113.6` 会返回 `404 Not Found`
- token 在凭据管理器「GitHub - https://api.github.com/pangXiongYuan」，blob 是 **UTF-8**，40 字符（`gho_` 开头）

**这轮改了什么（1.6.5 → 1.9.1）**

- 1.6.5：输入卡死自救（`release_mouse` / `frame_alive` / 点不动就重载一次）
- 1.7.0：副本改成「入口 → 话 → 关卡」三层，**关卡列表改为从游戏里读**，配置迁到 v2
- 1.7.1~1.7.3：UI 修补（深色列表、字号 +2、勾选框蓝底白勾、列表宽度 420、按钮不截字）
- 1.8.0~1.8.8：刷本计划（每关次数、拖动对调、chip 两列网格、拖动高亮）
- 1.8.9：删掉 `_bootstrap.py`（商店版 Python 的兜底，环境换到 3.13 后已经空跑）
- 1.8.10：`worker.py` 漏了 `import gamebot`，一点「读取」就 `name 'gamebot' is not defined`；
  QMenu 补深色样式并把 QSS 挂到 `QApplication`
- 1.8.11：曜日任務的列表和勾选跨天自动清空（`_maybe_remind_weekday` 里补的，
  放在「是否正在刷本」判断之后，清完照旧弹提醒）
- 1.8.12：计划区宽度跟着方块数长开（`_fill_plan` 里按第一排方块算最小宽度，
  读 `chip_lay.sizeHint()` 会拿到旧值，得自己算）
- 1.8.13：认出「出陣の条件が整っていません / 負傷中」，负伤时停手提示
  （`gamebot.blocked_text()` + 新状态 `"wounded"`，farmcore 透传、worker 停手）
- 1.8.14：1.8.13 真机没生效（三次出阵全空、没有「拦下」日志）→ 点完出阵改成
  每 400ms 查一次连查 3.2 秒（弹窗可能一闪而过）、扫描范围从 `Canvas/UI` 放到整个场景、
  Label + RichText 都读、词表加「受傷/受伤/整いません/出阵条件不足」；
  三次都没开打时额外打印 `visible_texts()`（界面所有文字），方便下次直接对结构
- 1.8.15：1.8.14 的词表太宽（裸的「負傷/受伤」），砸中「承受伤害」「负伤时会加快CP」
  这类说明文字，误判成负伤直接停手。收紧成「負傷中/负伤中/受傷中/受伤中」
- 1.8.16：`back_to_entry_menu` 改看界面（`_at_entry_menu`）而不是 `stageState().type`——
  游戏会记住上次停的层，type=2 但界面已是入口菜单，导致按 backBtn 把 StageSelect 关掉、
  一路判「没进净化巡历」；`to_stage_select` 补坐标点击兜底和失败现场日志
- 1.8.17：刷本进度落盘（`run_progress`：计划指纹 + done/target + 停止原因），
  再点开始时弹「继续 / 从头」；`BotWorker(start_done=...)` 从第几场接着跑，
  跑满/选从头/指纹不符都会清记录
- 1.8.18：`_wait_chapter_list` / `open_entry` 也改成看界面判层（1.8.16 漏的两处），
  新增 `_ensure_chapter_layer()` 从战场列表退一层；`to_home()` 认识 `Team`（编队）；
  续跑的总场数改记 `_run_target`
- 1.9.0：魂守不足自动换魂守（`blocked_reason()` 区分 `tamamori`，`equip_tamamori()` 按
  「耐久 20=小 / 50=中 / ≥100=大」挑，所持 >6 走「全員」，否则逐个装；换装不扣所持）
- 1.9.0：负伤自动入浴（`gamebot.bath_*`，worker 里 wounded 分支改成「入浴 → 等恢复 → 接着刷」，
  设置页加开关和加速阈值）
- 1.9.1：真机撞出来的三个问题一起修（选关干等、编队界面退不出来、按停止不响应）。
  `to_home()` 补 `stop_check` 并往下传；`is_list_at_bottom()` 读不到滚动范围不再当「到底」；
  `scroll_list_top()` 失败改用手势拉回顶部；编队返回改四档兜底（tap / click / press / 全局返回）；
  `bath_heal()` 的失败拆成 `-1`（没进浴界面）和 `0`（没空槽），提示文案分开
- 1.9.2：`Buttons.TeamReturnBtn` 源码是 `&&` 短路，游戏内部 `GV` 状态不成立就整句跳过
  ——按钮没坏、handler 也进去了（`press` 返回 `TeamReturnBtn@Buttons`），是状态把返回挡掉，
  和输入卡死同款。处理：先补 `release_mouse()`，仍失败就 `reload_and_home()` 重载自救
- 1.9.3：`TeamGamen` 有个 `ReturnToChapter`，源码是单句 `changeGamen.Change(Gamen.X)`，
  外面没有那层 `GV` 短路。现在退出编队先调它（第一档），重载降成第五档兜底
- 1.9.4：`returnchapter` 真机生效，但接着卡在关卡界面——`ChapterBackBtn` 同一个毛病，
  而根子是那条负伤提示没关掉（确认框是全屏遮罩，挡着的时候所有按钮 handler 都被短路）。
  `to_home` 进门先关确认框，关卡返回改四档（`PushBackBtn` 打头），
  `_dismiss_hint()` 加日志，`scene_probe()` 命中时带上节点路径
- 1.9.5：原来负伤提示挂在 **`Canvas/Info/honbun`**，不归 `Canvas/Confirm` 管，
  所以 1.9.4 那套「关确认框」压根没碰到它。现在 `info_open()` / `close_info()`
  用 `InfoGamen.CloseBtn()` 关（真机一次就关），`_dismiss_hint` 进门先查 Info 框
- 1.9.6：泡完澡 worker 直接接着刷，人还在 Bath 界面，出陣按钮不存在 →
  连点 4 次「可点=False」被判卡死重载，白丢 70 秒。现在泡完先 `to_home()` 并清界面缓存
- 1.9.7：新增 `weekdaylog.py` —— 曜日候选池（`assets/weekday_pool.json`，从游戏主数据表
  `Chapter` 段抽的 50 条）+ 按游戏日的历史（`data/weekday_history.json`，留 120 天）。
  挂在 `ListWorker` 读列表和 `BotWorker` 开刷两处，日志打一行「曜日留档：…」。
  另有 `build_weekday_pool.py`，游戏加关卡后重跑即可更新池子
- 顺手修掉的坑：#18 输入卡死、#19 `firstMenuBtn` 是回主菜单、#20 汉化后硬编码标题对不上、
  #21 列表选中会自动滚动、#22 worker 里漏 import、#23 QMenu 白底、#24 曜日跨天不清、
  #25 计划区宽度不跟着长、#26 负伤弹窗被当成卡死；
  `boot(reuse=True)` 不再把商店/澡堂当成「不在游戏里」而重载页面

**怎么快速看效果**：桌面快捷方式「にじたま 工具箱」（`D:\Deskstop\`）跑的是**源码**
（`pythonw app.py`），改完保存、关掉再双击就是新的，标题栏显示版本号。项目根还有个同作用的
`启动源码版（免打包）.lnk`。两个指向的 `pythonw.exe` 在 2026-11-17 换成了
`E:\Apps\Python313\pythonw.exe`（原来指商店版，卸掉后点不开）。**不要**用 `dist/` 里的 exe 试新界面。

**下一轮接着做**

1. 界面已经换成 Fluent 风格，左侧导航 + 主题切换（`ui_theme`）；后续小改按实际使用再调
2. 待办见第十节，用户没提就别开工
3. 发版走 GitHub API（`git push` 连不上）；tag 用 `v1.13.x`
4. 当前线上最新是 v1.13.3，没有做了一半的功能；未跟踪的 `PROGRESS.md.bak-20261221-0125`、`ui_samples/`、两个「看…样品.bat」不要提交/打包

**验证手段提醒**：`gamebot` 的 `tap_button()` 是唯一能把弹窗按钮按下去的方式（触摸回调），
坐标点击在入浴/确认框界面不生效；确认框在 `Canvas/Confirm`，不在 `Canvas/UI`。

**最近几版做了什么**

| 版本 | 内容 |
|---|---|
| 1.5.1 | 修最后一关卡点不进去（贴边 1px）、修序号错位点到剧情关 |
| 1.5.2 | 停止时立刻中断导航；恢复流程按副本类型分流 |
| 1.6.0 | 新增暂停/继续 |
| 1.6.1 | 暂停改成「立刻停手，本场自己打完」 |
| 1.6.2 | 关掉 Chrome 遮挡检测与定时器节流，窗口被挡住不再冻结 |
| 1.6.3 | 会话日志 `data/session.log`（512KB 自动裁剪）+【日志】页「会话日志」按钮 |
| 1.6.4 | 启动参数统一走 `gamebot.chrome_args()`；显卡渲染改三档（自动/独显/软件）|
| 1.6.5 | 补 `release_mouse()` + 点不动时重载自救；`frame_alive()` 分清冻结与输入卡死 |
| 1.7.0 | 入口/话/关卡三层，列表改为读取，配置 v2，可勾多关轮刷 |
| 1.7.1 | 关卡列表补深色样式（原来白底浅灰字）+ 最小高度 |
| 1.7.2 | 字号整体 +2；任务设置靠左；读取按钮自适应宽度不再截字 |
| 1.7.3 | 勾选框改蓝底白勾；关卡列表宽度 420，右边按钮不动 |
| 1.8.0 | 刷本计划表（每关次数/顺序）；CheckList 点整行勾选、不再自动滚动 |
| 1.8.1 | 次数改成数字框；计划表与列表左对齐、表高按实际行算；删旧刷本次数、间隔挪进运行模式 |
| 1.8.2 | 已选关卡改成拖动排序（PlanTable 自己处理 dropEvent），删掉 ▲▼ 按钮 |
| 1.8.3 | 拖动改用 DragDrop+Copy（不然 Qt 会二次删行）；boot 不再把商店等界面误判成「不在游戏里」而重载 |
| 1.8.4 | 计划区从表格换成 chip（PlanChip，自己处理拖动），省一整张表 |
| 1.8.5 | chip 改两列网格、竖向滚动；横向滚动条关掉（会压字）|
| 1.8.6 | 拖动时高亮目标 chip（ChipDrop 样式）；数字框 46x20、方块高 28 |
| 1.8.7 | 拖动改成两关直接对调（swap），不再是插到别处顺移；拖动只高亮那一个目标 |
| 1.8.8 | 计划区高度 70→90（露半行）；拖到边缘自动滚（QTimer 30ms）；次数框点一下全选、去右键菜单 |
| 1.8.9 | 删掉 `_bootstrap.py`（商店版 Python 的兜底）；开发环境换到 Python 3.13 并重打验证 |
| 1.8.10 | 修 `worker.py` 漏 `import gamebot` 导致「读取话列表」报 NameError；QMenu 补深色样式并挂到 QApplication |
| 1.8.11 | 曜日任務列表和勾选跨天自动清空（`_maybe_remind_weekday` 里补的）|
| 1.8.12 | 计划区宽度跟着方块数长开（勾第 2 关不再被压成半块）|
| 1.8.13 | 认出「出陣の条件が整っていません / 負傷中」→ 停手提示，不再误判卡死重载 |
| 1.8.14 | 负伤提示再修：扫整场景 + Label/RichText + 连查 3.2 秒；出阵失败打印界面文字 |
| 1.8.15 | 负伤关键词收紧成「負傷中/受伤中」，不再命中说明文字里的「受伤」 |
| 1.8.16 | 进不去选关：层数判断改看界面（topBtns + 卡片），不再信 stageState().type |
| 1.8.17 | 刷本进度落盘，中途停掉可接着刷（开始前问「继续 / 从头」）|
| 1.8.18 | 读别的入口概率性失败（层数判断还有两处看 type）、负伤后卡编队界面 |
| 1.9.0 | 负伤自动入浴（含加速）、魂守不足自动换、单关一直刷、设置页加「重启程序」|
| 1.9.1 | 1.9.0 真机撞出的三个问题：选关干等 35 秒、编队界面退不出来、按停止不响应 |
| 1.9.2 | 编队返回被游戏内部状态短路挡掉时，先补 mouse.up，再退回重载页面自救 |
| 1.9.3 | 退出编队先调 `TeamGamen.ReturnToChapter`（游戏自己的单句切换），重载降为最后兜底 |
| 1.9.4 | 提示框先关再导航；关卡返回键四档（`PushBackBtn` 打头）；提示语命中带节点路径 |
| 1.9.5 | 认出负伤提示挂在 `Canvas/Info`（不是 Confirm），`InfoGamen.CloseBtn()` 一次关 |
| 1.9.6 | 泡完澡先回主页再接着刷，不再空点出陣、误判卡死重载 |
| 1.9.7 | 曜日任務留档：候选池（50 条）+ 按游戏日的历史文件，日志多一行 |
| 1.9.8 | 曜日任務按池子自动填好当天关卡（不用点刷新）；滚动条改黑底白条 |
| 1.9.9 | 「话」下拉框和「副本」对齐；曜日任務那行显示星期几；滚动条再短一点 |
| 1.9.10 | 副本 / 话 / 关卡三行左对齐，两个读取按钮等宽，内容框右边界对齐 |
| 1.10.0 | 检查更新 + 一键更新（失败自动转 Releases 下载）；滚动条再收短 |
| 1.11.0 | 魂守优先级可选；曜日池子双语；「读取」挪到副本行；窗口高度自适应 + 刷本页可滚 |
| 1.11.1 | 曜日任務按 0 点换天（之前误按 23:00，池子会提前一天） |

**环境**：CPython **3.13.17**（`E:\Apps\Python313\python.exe`）、PySide6 6.12.0、
playwright 1.64.1、PyInstaller 6.22.3。原商店版 Python 3.11.9 已于 2026-11-17 卸载，
`py -3.11` 报「No suitable Python runtime found」是正常的；`E:\dafeiyu\uv\` 下那个
3.12.16 是大肥鱼项目的，别动。pip 源是清华镜像，缓存放 `E:\Apps\Python313\pip-cache`。
git 走 `~/.dsh/git.ps1`（GitHub Desktop 自带 2.56）；发布用 `~/.dsh/ghtoken.ps1`
读 Windows 凭据管理器里的 token。

**下次接着做**：等用户提需求。待办列表在第十节，别自作主张开工。
