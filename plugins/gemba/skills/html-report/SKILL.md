---
name: html-report
description: 把内容做成一份专业、好看、可以直接转发的 HTML 报告：先想清楚读者要什么，再自主决定结构、版面、图表和交互，并在浏览器里验证。覆盖原理讲解、数据分析、模型实验与 A/B 测试、策略与方案决策、系统架构、影响评估、调研、排查复盘、进度汇报。Use whenever the user asks for an HTML report, 报告, 分析报告, 讲解页, 说明文档, 整理成网页, 出个 html, 帮我把这次做的东西整理成一份 HTML 报告, 帮我写份报告 / 讲清楚 / 梳理一下 and the deliverable is an HTML page — in any project.
---

# HTML 报告

统一的是质量，不是样子。字体、颜色、间距和图表工艺由 `assets/base.html` 保证；讲什么、按什么顺序、用什么版面，由你根据这一次的内容和读者决定。如果把标题遮住就分不清这份和上一份报告，说明没有设计，只是换了字。

下面的路径都相对本 skill 目录。

## 1. 动笔前想清楚

从对话、代码、数据和文件里找答案，能查到的不要问用户：

- **谁读，读完要做什么决定？** 主管要结论和代价，同事要能接手，需求方要知道对他有什么影响。
- **如果只能记住一句话，是哪句？** 它就是标题或导语。
- **哪一张图最能说服人？** 它是主角，给它最大的位置，其他内容围着它安排。
- **哪些要展开讲，哪些折叠，哪些不写？** 做过的事不必都写进去。

再看读者的意图，读对应的一个文件（最多一主一辅）。里面是**这类读者会追问的问题**和常见的写坏方式，不是章节模板，顺序和取舍你来定。

| 读者想知道 | 文件 |
|---|---|
| 它怎么运作，为什么这样 | `types/explain.md` |
| 现在怎么样，数字说明什么 | `types/data.md` |
| 实验、模型、A/B 结果能不能信，要不要上 | `types/experiment.md` |
| 选哪个方案，策略该怎么定 | `types/decision.md` |
| 这是什么系统，由什么组成，从哪下手 | `types/overview.md` |
| 这个改动会波及谁 | `types/impact.md` |
| 外面有什么做法，证据够不够 | `types/research.md` |
| 出了什么事，怎么避免 | `types/postmortem.md` |
| 做到哪了，需要我做什么 | `types/status.md` |

默认自己判断并直接做，开工时用一句话告诉用户你的理解（给谁看、主结论是什么）。只有当两种理解会写出完全不同的报告、又查不到线索时，才问一次。

## 2. 设计和写作

读 `references/design.md`（版面、排版、颜色、可用部件）。有图、表、公式、流程图时读 `references/visualization.md`。读者动手试一下会更明白时，读 `references/interaction.md`。

`examples/` 里有三份完成度可以对标的报告，版面各不相同。需要参考时，挑结构最接近的一份，用 `node scripts/report.mjs source <样例>` 只看它自己写的部分；学它怎么取舍，不要照搬版面。

| 样例 | 可以学什么 |
|---|---|
| `experiment-churn-model.html` | 用区间图说明「没有差别」、阈值工作台、误差案例 |
| `explain-new-game-exposure.html` | 长文叙事、逐步推演、可调参数的模拟 |
| `architecture-realtime-scoring.html` | 架构图加故障切换、侧边目录、时序图、取舍记录 |

写文件时，基础样式和绘图库留空标签，由脚本填入，不用自己输出：

```html
<!doctype html>
<html lang="zh-CN" data-accent="teal" data-paper="cool">  <!-- 可选值见 design.md -->
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>…</title>
<style data-gemba="foundation"></style>
<style>/* 这份报告自己的版面 */</style>
</head>
<body>
<main class="page">…</main>
<script data-gemba="kit"></script>  <!-- 没有图表、连线、交互就删掉这行 -->
<script>/* 这份报告自己的图和交互 */</script>
</body></html>
```

## 3. 构建并亲眼看

```sh
node scripts/report.mjs build <报告.html>
node scripts/report.mjs check <报告.html>    # 约 10 秒，输出问题清单、截图和 PDF 的路径；--out 指定目录，默认放临时目录
```

`check` 会在桌面、平板、手机和深色模式下打开页面，逐个拨动控件，查脚本错误、溢出、文字重叠、对比度和离线依赖。error 必须修；warn 逐条判断。

**0 个 error 不等于好看。** 用 Read 看截图，至少看完桌面和手机的全部切片，深色看一张，再看一遍 PDF（折叠内容在里面是展开的，也最容易露出大半页空白、图被缩小）。逐张问：

- 三秒内能看出结论吗？眼睛先落在最重要的东西上吗？
- 有没有多条左边线、忽大忽小的间距、大块空白或挤成一团的地方？
- 每张图不看正文能懂吗？标签有没有压在线上？
- 哪一块删掉也没人会想念？删掉它。
- 把图里和正文里的同一个数字对一遍，对得上吗？

改完重跑，直到没有想改的地方。Node 或浏览器不可用时脚本会说明，这时要告诉用户「没有做视觉验证」。没有 Node 就把 `assets/base.html` 里两段 `data-gemba` 的内容手动复制进去。

## 4. 底线

- **不编造。** 真实数据写清来源、口径和时间范围；材料里缺、又影响读者决定的信息，在报告里写明「还不知道」，其余的在交付时告诉用户；代码写 `文件:行号`；推测标明是推测。用来演示的数据在页面开头和相关图上标明「模拟」。
- **结论先说**，标题写结论或问题，不写「概述」「分析」。不确定的、对结论不利的也要写。
- **说人话。** 读者聪明但不熟悉这个领域；术语第一次出现时用半句话解释。
- **单个文件、离线可开**，不引用外部脚本、字体或图片。
- **关键信息不只存在于颜色、悬停或交互里**，打印出来也要读得到。

## 5. 交付

默认存到当前目录的 `reports/YYYY-MM-DD-<主题>.html`，用户或项目 `CLAUDE.md` 另有要求（位置、品牌色、币种、语言、受众）就按他们的。告诉用户完整路径、核心结论（2–3 句）和验证情况，不复述全文。用户说「发给某人」时，只生成文件，由用户自己转发；要在线分享时，再问要不要发布成 Artifact。

## 越用越准

用户说「记下来 / 以后都这样」时改规范。**改源仓库**，不改插件缓存（会被覆盖）：`claude plugin marketplace list` 里 gemba 的目录，下面的 `plugins/gemba/skills/html-report/`。先想清楚这条意见适用于哪里，写成原则和理由，不要写成又一条「必须有某某部件」。

- 只关于某类读者 → `types/*.md`；关于样式、图、交互 → `references/*.md`；样式本身要变 → `assets/base.html`，然后对 `examples/*.html` 重跑 build 和 check
- 用户说某份报告做得好 → 去掉公司数据后放进 `examples/`，在上面的样例表加一行；样例保持在 5 份以内，替换掉重复的

改完在源仓库跑 `python3 -m unittest discover -s tests`，再跑 `claude plugin marketplace update gemba && claude plugin update gemba@gemba`，提醒用户 commit，并说明改了哪一条。
