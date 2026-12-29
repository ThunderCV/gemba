# 图、表、公式

一张图回答一个问题。先写出这张图的结论句，再选能让这句话一眼可见的形式；写不出结论句，就不用画。下面的配色和工艺已经够用；形式拿不准，或要画这里没有的图时，再读 `dataviz` skill（可用时）。

## 选形式

| 要说的话 | 形式 |
|---|---|
| A 比 B 大多少 | 横向条形或点图，按值排序，直接标数 |
| 差别是真的还是波动 | 点 + 区间；配对差值配一条 0 线 |
| 随时间怎么变 | 折线，事件标在线上；多于 4 条时突出一条，其余用 `--context` 灰 |
| 分布、长尾、异常 | 直方图、点阵、箱线图；人数少时每人一个点 |
| 两个量的关系 | 散点；参数的影响用曲线，标出当前值 |
| 构成 | 一条堆叠条；类别超过 5 个改用条形 |
| 一步步剩多少 | 漏斗用等宽条形对齐画，标出每步的转化率 |
| 比例很小（3%） | 1,000 个点里标出 32 个 |
| 多个维度的同一关系 | 小多图，共用坐标轴 |
| 精确查数、属性对比 | 表格，关键列加热度 |
| 改动前后 | 同一个对象并排，只突出变了的部分 |
| 由什么组成、怎么连 | 关系图 `G.wires` |
| 谁先调谁、来回几次 | 时序图 `.seq` |
| 时间花在哪 | 时间线（甘特式横条） |
| 计划和实际差几天 | 里程碑时间线，标出今天 |

不用双 y 轴、3D、饼图套饼图。条形的轴从 0 开始；点图和折线可以不从 0，但要让人看得出来。

## 工艺

- `.fig-title` 写结论，`.fig-sub` 写单位、范围和口径，`<figcaption>` 只写读图提示或例外，不重复标题。
- 能直接标在图上的就不用图例。重点一个颜色，其余灰。
- 分类色按 `--s1` 到 `--s4` 的顺序取，跟着实体走：筛选之后同一个东西还是同一个颜色。散点类最多 3 类。超过 4 类就合并、分面或突出一个。
- 画出参照：基线、目标、随机水平、阈值。
- 真实数据按需要的粒度聚合后内嵌，不要塞几万行明细。数字由脚本算好写进页面，不手抄；只在显示时四舍五入一次，图、表、正文用同一份数。
- 标签不要被参考线穿过：换到线的另一侧，窄屏时移到数据上方。

## 绘图库 `G`

`base.html` 自带，无依赖，约 10 KB。它按容器的实际宽度重画，所以手机上字号不变；不要用固定 viewBox 的大 SVG 让浏览器去缩放，缩到手机上字只有 5px。

```html
<figure class="wide">
  <p class="fig-title">9 月下滑主要来自 X 渠道</p><p class="fig-sub">日存款，万元</p>
  <div id="trend"></div>
</figure>
```
```js
G.chart('#trend', {
  label: '给读屏软件的一句话结论', height: w => w < 520 ? 240 : 320, margin: { t: 24, r: 60, b: 34, l: 46 },
  draw(c) {                                   // c.w c.h 绘图区尺寸，c.narrow 窄屏，c.m 边距
    const x = G.linear([0, data.length - 1], [0, c.w]), y = G.linear([0, 120], [c.h, 0]);
    c.axes({ x, y, xf: i => data[i].d, yf: v => v, yl: '万元', xl: '' });   // xt/yt 刻度值或个数，grid:'x'|'y'|'xy'|''
    c.add('path', { d: G.line(data.map((d, i) => [x(i), y(d.v)])), style: 'fill:none;stroke:var(--accent);stroke-width:2.25' });
    c.text(c.w + 8, y(data.at(-1).v) + 4, 'X 渠道', { class: 'strong' });   // 直接标注代替图例
    c.hover(mx => { const i = Math.max(0, Math.min(data.length - 1, Math.round(x.invert(mx)))); return { x: x(i), y: y(data[i].v), html: `${data[i].d}<br>${data[i].v} 万` }; });
  }
});
```

`c.axes` 还可以传 `base: false` 不画底线。文字的 class：`strong` 加重，`on` 写在色块里。

最常用、又容易写坏的两种，照着改：

```js
// 点 + 区间：rows = [{ name, v, lo, hi }]，窄屏时名字移到线的上方
G.chart('#ci', { label: '…', height: w => rows.length * (w < 520 ? 54 : 40) + 40, margin: w => w < 520 ? { t: 6, l: 14, r: 14 } : { t: 6, l: 130, r: 170 },
  draw(c) {
    const x = G.linear([-2, 3], [0, c.w]), y = G.band(rows.map(r => r.name), [0, c.h]), n = c.narrow;
    c.axes({ x, grid: 'x' }); c.add('line', { x1: x(0), x2: x(0), y1: 0, y2: c.h, class: 'axis' });
    for (const r of rows) {
      const cy = y.mid(r.name) + (n ? 10 : 0), say = `${G.fmt.fixed(r.v, 2)}（${G.fmt.fixed(r.lo, 2)} 到 ${G.fmt.fixed(r.hi, 2)}）`;
      c.add('line', { x1: x(r.lo), x2: x(r.hi), y1: cy, y2: cy, style: 'stroke:var(--accent);stroke-width:2.5' });
      c.add('circle', { cx: x(r.v), cy, r: 5, style: 'fill:var(--accent)' });
      c.text(n ? 0 : -14, n ? cy - 16 : cy + 4, r.name, { 'text-anchor': n ? 'start' : 'end', class: 'strong' });
      c.text(n ? c.w : c.w + 14, n ? cy - 16 : cy + 4, say, { 'text-anchor': n ? 'end' : 'start' });
    }
  } });
// 里程碑：rows = [{ name, plan: '2026-12-19', done: '2026-12-23' 或 null, say }]，结论放在右侧固定一列，不会压到「今天」线
G.chart('#plan', { label: '…', height: w => rows.length * (w < 520 ? 54 : 42) + 60, margin: w => w < 520 ? { t: 26, l: 14, r: 14 } : { t: 26, l: 100, r: 150 },
  draw(c) {
    const x = G.time(['2026-12-01', '2027-01-15'], [0, c.w]), y = G.band(rows.map(r => r.name), [0, c.h]), n = c.narrow, now = '2026-12-29';
    c.axes({ x, xt: n ? 4 : 7, grid: '' });
    for (const r of rows) {
      const cy = y.mid(r.name) + (n ? 10 : 0), end = r.done || (r.plan < now ? now : r.plan);
      c.add('line', { x1: x(now), x2: x(now), y1: n ? cy - 7 : y(r.name) - 6, y2: n ? cy + 7 : y(r.name) + y.bw + 6, style: 'stroke:var(--ink-3)' });
      c.add('line', { x1: x(r.plan), x2: x(end), y1: cy, y2: cy, style: `stroke:var(${end > r.plan ? '--warn' : '--context'});stroke-width:4` });
      c.add('circle', { cx: x(r.plan), cy, r: 5, style: 'fill:var(--paper);stroke:var(--ink-2);stroke-width:2' });
      if (r.done) c.add('circle', { cx: x(r.done), cy, r: 5, style: 'fill:var(--ink)' });
      c.text(n ? 0 : -14, n ? cy - 16 : cy + 4, r.name, { 'text-anchor': n ? 'start' : 'end', class: 'strong' });
      c.text(n ? c.w : c.w + 16, n ? cy - 16 : cy + 4, r.say, { 'text-anchor': n ? 'end' : 'start' });
    }
    c.text(x(now), -10, '今天', { 'text-anchor': 'middle', class: 'strong' });
  } });
```

其他：`G.time([起, 止], range)`（日期写 `'YYYY-MM-DD'`，刻度自动按天、周、月）、`G.log(domain, range)`、`G.band(keys, range, 间隙)`（`.bw` 宽度，`.mid(k)` 中点）、`G.area(点, y0)`、`G.fmt.int/pct/fixed/wan`、`G.rng(种子)`。返回值有 `.render()`，数据变了就调用它。画在 `--paper` 以外的底色上时，设 `--chart-bg`；写在色块里的字加 `class="on"`。

关系复杂到超出它的能力（大规模网络、地图）时，先用 Python 算好布局或图片再内嵌。

## 关系图

节点写成普通 HTML，用自己的 grid 排位置；连线交给 `G.wires`。文字会自动换行，手机上可以改成另一种排法，连线跟着重算。

```html
<div class="diagram" id="arch" style="display:grid;grid-template-columns:repeat(3,1fr);gap:3rem 5rem">
  <div class="node" id="api"><b>评分 API</b><small>取特征、调模型</small></div>
  <div class="node key-node" id="store"><b>特征库</b><small>Redis，34 个特征</small></div>
  …
</div>
```
```js
G.wires('#arch', [
  ['api', 'store', { label: '按主键读', cls: 'hot' }],          // 同行或同列，自动选边
  ['api', 'bus', { out: 'b', outAt: .2, in: 't', inAt: .8, cls: 'dash' }],   // 指定边和位置，避免重叠
  ['bus', 'lake', { narrow: { out: 'b', in: 't', label: '' } }],  // 容器窄于 620px 时的改写；hide: true 不画
]);
```

- 有标签的地方，格子间距要放得下标签（一般 5rem 以上）。连线要穿过别的节点时，换格子位置比绕线好。
- 主路径用 `hot`，异步或可选用 `dash`；最多突出一两个节点。
- 用真实的模块名、表名、文件名，每个节点带一条有信息量的说明。
- 重复的箭头样式和颜色要在图注里说清含义。

## 时序图

```html
<div class="scroll"><ol class="seq" style="--n:3" aria-label="一次登录">
  <li class="actors"><span>前端</span><span>后端</span><span>第三方</span></li>
  <li style="--from:1;--to:2"><span>POST /login</span></li>
  <li style="--from:2;--to:3"><span>校验 token</span></li>
  <li class="back" style="--from:2;--to:3"><span>200，12 ms</span></li>
</ol></div>
```
`--from` 总是靠左的角色；`.back` 表示从右往左返回。

## 公式和代码

- 公式用 MathML（`<math display="block">`），浏览器原生支持，不需要外部库。先用一句话说清它在算什么，再给公式，然后代入一组数字算一遍。业务读者看得懂的变量名（「点击 + 50 × 8%」）比希腊字母好。
- 代码只贴说明问题的几行，标 `文件:行号`。

## 表格

- 行按读者关心的顺序排（通常是值，不是字母）。首列用 `<th scope="row">`，表头写单位。
- 列多就删，或者把次要的列放进折叠的完整表。
- 有整句文字的表，给 `table` 设 `min-width`（如 `36rem`）再套 `.scroll`，否则手机上每列只剩四五个字宽。
