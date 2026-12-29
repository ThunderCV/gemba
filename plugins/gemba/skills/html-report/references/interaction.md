# 交互

交互要让读者**明白一件静态图说不清的事**。先写下这句话：「动一下 X，读者会发现 Y」。写不出来就用静态图。

| 想让读者明白 | 做法 |
|---|---|
| 参数怎么影响结果 | 滑块 + 实时重画，把当前结果写成一句话 |
| 阈值背后的取舍 | 滑块 + 混淆矩阵或成本曲线，标出最优点 |
| 权重改变排序 | 滑块 + 同一份列表重新排位，标出升降 |
| 算法一步步怎么走 | 分步演示，每步配一句解释 |
| 不同实验组、场景的差别 | 分段切换，图的位置和坐标轴不动，只变数据 |
| 故障或改动的影响范围 | 在关系图上切换场景，变色并说明影响停在哪里 |
| 策略长期会怎样 | 固定种子的模拟：展示一次运行，旁边给多次平均 |

## 写法

```html
<form id="f"><div class="controls">
  <label>阈值 <input type="range" name="t" min="0" max="1" step="0.01" value="0.5" data-fmt="pct:0"> <output name="t"></output></label>
</div><button type="reset">恢复默认</button></form>
<p id="say" aria-live="polite"></p>
```
```js
const chart = G.chart('#c', { label: '…', draw(c) { /* 读外层的 S */ } });
G.bind('#f', s => { S = s; chart.render(); G.$('#say').textContent = `阈值 ${s.t}：抓到 …，误伤 …`; });
```
`input` 要写在 `output` 前面。`data-fmt`：`int`、`pct:位数`、`fixed:位数`、`wan`，或 `data-unit=" ms"`。

```html
<fieldset class="seg"><label><input type="radio" name="g" value="a" checked><span>对照组</span></label>…</fieldset>
<div id="s"></div>
```
```js
G.steps('#s', 5, i => { /* 画第 i 步 */ });   // 默认停在最后一步，扫读和打印时看到的是完整结果
```

## 要求

- **默认状态就要有意义。** 不碰任何控件也能看到结论；大多数读者不会动它。
- **给出读数，不只给图。** 每次变化都更新一句人话。
- 控件不超过 4 个，默认值用真实设置，提供「恢复默认」。
- 极端值不能崩：拖到两头时不出现 NaN、空图；「算不出来」要写成一句话。
- 模型是简化的，就写明假设和它在哪里不准。模拟用 `G.rng(种子)`，让每个人看到一样的结果。
- **正文里关于参数的每一句话，都用模拟的输出核对过再写。**
- 计算超过约 100 ms 的，等手停下来再算。不自动播放；动画尊重 `prefers-reduced-motion`（基础样式已处理）。
