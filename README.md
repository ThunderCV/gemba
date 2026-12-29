# gemba

**現場（gemba）**：丰田生产方式里的原则——要弄清问题，亲自去现场看，不凭报告、不凭印象。

个人 Claude Code 插件。动手之前先去"现场"看清线上真实在跑什么，交付之前逐格核对，做完把教训沉淀下来（丰田里叫 *hansei* 反省）。原则：**插件只写流程，项目事实写在项目卡里**。

## gemba 现在有什么（0.15.0）

按一件活从接到手到上线后的顺序排。Status 一列写的是 eval 结论：Δ = 有 skill 减去没有 skill 的得分，评测用的是真实工作案例的回放。

| Component | Kind | Status | What it does |
|---|---|---|---|
| `gemba:analyze` | skill | ready, eval Δ +0.67 / +0.50 | 动手之前：先盘点线上真实在跑的路径（调用方、关联键、负责人），再列场景矩阵（每格写数据来源，标明查实 / 卡片 / 推测），先查致命条件，列出要人决定的问题，最后画系统地图。产出写进 `work/<项目>/` |
| `gemba:model-doc` | skill | ready, no eval | 模型项目：立项时拿通用设计清单对照需求，每项标 已确认 / 提案 / 待确认，能查数的自己查，其余整理成给需求方的白话对齐清单（附默认提案和影响），没过开工门槛不训练，看结果前预注册；交付时按读者写四层报告，发布为 HTML artifact（决策者速览 / 业务说明 / 技术模型卡 / 讲明白附录），每个数先过 check-number |
| `gemba:research` | skill | ready, eval Δ 0 (gate) / +0.20 (breadth) | 先过关卡：原因查清了吗、方向试尽了吗、约束允许吗。过了才把问题抽象一层，不限领域地找新方法，逐条判断适不适合，并交出最便宜的验证办法 |
| `gemba:review` | skill | ready, no eval | 评审 PR、分支或 diff：先回答能不能合，再讲问题 → 根因 → 方法，盘点线上调用方、评估影响，对比 2–3 个替代方案。自己开的 PR，只把挡合并的问题发到 PR 评论里 |
| `gemba:check-number` | skill | ready, eval Δ +0.25 | 报数之前：先写判定标准和噪声底线；逐条排除"这个数其实在量别的东西"（泄漏、训练和上线不一致、口径、join 放大、时间、标签成熟、分母、基线、挑切片），每条要有运行证据；问"为什么不是两倍"。结论只有 成立 / 无可测差异 / 存疑 |
| `gemba:done-check` | skill | ready, no eval | 交付之前：对着场景矩阵逐格核对证据，做横向检查，把漏掉的东西提议写进项目卡 `lessons`；会上线的改动顺带建生效链路卡 |
| `gemba:live-check` | skill | ready, eval Δ 0 (1.00 / 1.00) | 上线之后：从部署一路核到业务结果，每一环写预期、只读查询和负责人；找出第一处断点和负责人，每天巡检，到结案标准就提示结案。催办、群同步、异常说明只起草不发 |
| `gemba:overnight` | skill | ready, no eval | 用户不在时按合约自己迭代：可检查的完成标准、冻结的测量命令、基线和噪声、回归门、截止时间；每轮只改一处，测完超过噪声才保留，否则撤回，记一行决策（kept / reverted / decision / ask）；能用数据定的自己定，要人权衡的留成 ask；结束时独立复核，写晨报 |
| `scripts/overnight.py` | script | ready | `check` / `start` / `log` / `state` / `finish` / `ack`，以及三个 hook：Stop 让会话一直跑到出口条件（完成、截止、最多轮数、连续没进展、blocked，另有 200 次续跑的硬上限）；PreToolUse 拦 push、发布、合并、写生产、对外消息；SessionStart 在结束后提示晨报 |
| `scripts/live.py` | script | ready | `check` / `preflight` / `run` / `status` / `session-hook`：跑链路卡，找出最上游的断点，追加 `<卡>.log.tsv`，统计连续达标天数，判断能不能结案 |
| `scripts/facts.py` | script | ready | skill 第 0 步自动调用：找到并校验项目卡，事实过期（超过 30 天）或互相冲突时报 warning |
| `scripts/py` | script | ready | 用 Python ≥ 3.11 跑脚本（需要 tomllib），系统 `python3` 版本太旧时也能用 |
| live nudge | hook | ready | SessionStart：所有链路卡里，工作日今天还没巡检的、新出现断点的、可以结案的，合成一行提示；没有就不出声 |
| git guard | hook | ready | PreToolUse 阶段拦截 git / gh 和 MCP 建 PR，按项目卡 `[git]` 执行分支规矩：双胞胎分支、UAT 之前不开到 main 的 PR、不直推 main/dev、commit 带范围标签 |
| `gemba:learn` | skill | ready, no eval | 用户主动说"学习模式"时才用（会话结束时不再提醒记学习点）。从学习清单挑一条，结合当时的真实代码分层讲；每层先让你预测，再出检查题，最后用你自己的话结案；复习时只考不讲 |
| `gemba:html-report` | skill | ready, no eval | 先想清楚谁读、要做什么决定，再自主设计结构和版面；共用一套设计基础和无依赖绘图库，脚本在浏览器里检查多视口、深色、打印并截图；附三份样例 |

**决策原则**：查得到的事实、跑一次实验或查询就能定的事，由 agent 决定，并留下证据。要人权衡取舍的（范围、预算、产品取舍），agent 给出选项、数据和推荐，等你来定。不可撤回或对外的事（push、发布、写生产、发消息），只能由你来做。

## 项目卡

查找顺序：`<仓库>/.claude/gemba.toml` → `$GEMBA_HOME/projects/<主仓库目录名>.toml`（worktree 共用主仓库的卡）。`GEMBA_HOME` 默认 `~/Desktop/PROJECTS/gemba-work`，放项目卡、分析文件（`work/`）、个人设置（`user.toml`）和私有 eval，**不在本仓库里**。

字段：`[project]`、`[[dimensions]]`、`[[facts]]`（必须有 source + as_of）、`[[constraints]]`、`[[lessons]]`、`[git]`（可选，有它 git guard 才生效）。

卡会越用越全：每次 done-check 发现"分析时本该问到"的东西，就变成一条 `lessons`，下次 analyze 必须问到。

## 开发

```sh
python3 -m unittest discover -s tests                                         # 单元测试
plugins/gemba/scripts/py plugins/gemba/scripts/facts.py check <card.toml>       # 校验项目卡
claude plugin marketplace update gemba && claude plugin update gemba@gemba      # 改完后更新已装版本
```

Eval 用的是真实工作案例的回放，含公司内容，不在本仓库：放在 `$GEMBA_HOME/evals`，由那边的 `run-evals.sh` 同步到 `plugins/gemba/evals-private/`（gitignore）再跑。

**skill 里不写具体案例的例子**（写了就是泄题，eval 分数虚高），案例教训写进项目卡。
