# gemba

**現場（gemba）**：丰田生产方式里的原则——要弄清问题，亲自去现场看，不凭报告、不凭印象。

个人 Claude Code 插件。动手之前先去"现场"看清线上真实在跑什么，交付之前逐格核对，做完把教训沉淀下来（丰田里叫 *hansei* 反省）。原则：**插件只写流程，项目事实写在项目卡里**。

## 现有组件（0.11.0）

| 组件 | 什么时候用 | 做什么 |
|---|---|---|
| `gemba:analyze` | 接需求、讨论方向、动手之前 | 先盘点线上真实在跑的路径（调用方、关联键、负责人）→ 场景矩阵（每格数据来源 + 查实/卡片/推测）→ 致命条件先查 → 要人决定的问题 → 系统地图，写进 `work/<项目>/` |
| `gemba:review` | 要看懂 / 评审一个 PR、分支或 diff 时 | 讲清问题 → 根因 → 方法（改动地图）；自己盘点线上调用方，逐项过兼容性、上线和回滚，给影响等级；列 2–3 个替代方案按标准对比，判断这个解法是不是最合适；正确性问题分级；评审回在聊天里，自己开的 PR 另外把挡合并的问题发到 PR 评论；顺带提学习点 |
| `gemba:done-check` | 提 PR、交 QA、说"做完了"之前 | 对着矩阵逐格核对证据，横向检查，把漏掉的东西提议写进项目卡 `lessons` |
| `gemba:check-number` | 报一个数、写进汇报、据此上线或换模型之前 | 跑之前写下要报的原句、决策阈值和噪声底线；逐条排除"量到了别的东西"（泄漏、训练/上线不一致、样本口径、join 放大、时间、标签成熟、分母、基线、挑切片），每条要有运行证据；问"为什么不是两倍"；确认工作真的发生了；换算成业务影响；结论只有 成立 / 无可测差异 / 存疑 |
| `gemba:live-check` | 上线之后、观察项到期复查、done-check 收尾 | 把链路拆成一环一环（部署 → 配置/模型 → 流量 → 触发 → 下游接收 → 下游处理 → 用户看到 → 业务结果），每环写预期、只读查询脚本、负责人；`scripts/live.py` 跑全链路、找第一处断点、记运行日志、算连续达标天数和能否结案；数字过 check-number；催办、群同步（附数据）、异常说明只起草不发 |
| `gemba:research` | 想找新方法 / SOTA 之前 | 先过关卡（原因查清？方向试尽？约束允许？），再把问题抽象一层、不限领域地搜（同族改进 / 换方法族 / 改问题定义 / 不靠换模型），逐条做适配判断、交出最便宜的验证 |
| git guard（hook） | 每次 Bash 里的 git / gh、MCP 建 PR | 按项目卡 `[git]` 执行分支规矩：工作分支从 main 切、双胞胎从 dev 切且不直接 commit、UAT 前不开到 main 的 PR（双胞胎 PR 已合则问人）、不直推 main/dev、commit 带范围标签 |
| `gemba:learn`（`/gemba:learn`） | 空闲时学习 / 复习 | 从清单挑一条，结合当时的真实代码，分层讲（讲义是逐层增长的 HTML Artifact，对话只问答）、每层先让你预测；检查题；用你自己的话结案（`learning.py done`）；中途停下记进度；复习只考不讲 |
| learning nudge（Stop hook） | 工作会话收尾时 | 改了 ≥3 个文件或有 commit、又没记学习点时，提醒记 1–3 条（没有就一行带过）；记过或提醒过后要再做 2 倍的活才会再提醒；学习会话不提醒 |
| `gemba:html-report` | 要出 HTML 报告 / 讲解页时 | 按读者意图（原理 / 影响 / 了解项目 / 数据 / 决策 / 复盘 / 进度）选规范写；"记下来"类的改动改本仓库源文件 |
| `gemba:plan`（`/gemba:plan`） | 问今天/本周做什么、记口头或群消息派的活、做完上线、收工 | 本地任务板 `$GEMBA_HOME/tasks.md`：今天 / 本周 / 待办 / 等别人 / 观察中 / 已完成。上线后的活进「观察中」，必须写结案标准和复查日期，到期提醒复查；等别人超过 3 天提醒催办 |
| task nudge（SessionStart hook） | 每次开会话 | 有今天的活、逾期、到期复查或该催办的，提示一行；没有就不出声 |
| `scripts/facts.py` | skill 第 0 步自动调用 | 找到并校验项目卡；过期（>30 天）或冲突的事实会报 warning |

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
