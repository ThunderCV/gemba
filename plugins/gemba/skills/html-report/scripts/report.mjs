#!/usr/bin/env node
// 报告的构建和检查。零依赖：Node ≥ 22（自带 WebSocket）+ 本机 Chrome / Edge / Brave / Chromium。
//   node report.mjs build <报告.html ...>   把 base.html 里的样式和绘图库填进空的 data-gemba 标签（可重复跑）
//   node report.mjs source <报告.html>      打印去掉基础样式和绘图库之后的部分，读样例或旧报告时用
//   node report.mjs check <报告.html ...> [--out 目录] [--no-shots]
//       真的在浏览器里打开：桌面 / 平板 / 手机 × 浅色 / 深色，逐个拨动控件，查错误、溢出、重叠、对比度，并截图、出 PDF
// 退出码：0 没有 error，1 有 error，2 环境不支持（没有浏览器，等于没验证）
import { readFileSync, writeFileSync, mkdirSync, mkdtempSync, existsSync, readdirSync, realpathSync, rmSync } from 'node:fs';
import { spawn } from 'node:child_process';
import { tmpdir, homedir } from 'node:os';
import { basename, dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const BASE = join(dirname(fileURLToPath(import.meta.url)), '../assets/base.html');
const block = (tag, name) => new RegExp(`(<${tag}\\b[^>]*\\bdata-gemba="${name}"[^>]*>)([\\s\\S]*?)(</${tag}>)`);
const PARTS = [['style', 'foundation'], ['script', 'kit']];

export function build(html, base = readFileSync(BASE, 'utf8')) {
  for (const [tag, name] of PARTS) {
    const src = base.match(block(tag, name));
    if (!src) throw new Error(`base.html 里找不到 data-gemba="${name}"`);
    html = html.replace(block(tag, name), (_, open, __, close) => open + src[2] + close);
  }
  return html;
}

// ---------- 静态检查：不需要浏览器 ----------
export function lint(html) {
  const out = [], add = (level, msg) => out.push({ level, where: '源码', msg });
  const bare = html.replace(/<!--[\s\S]*?-->/g, '').replace(/data:[\w.+-]+\/[\w.+-]+;base64,[A-Za-z0-9+/=]+/g, 'data:'),   // 内嵌图片的编码里什么字母组合都有，不参与文字检查
    body = bare.replace(/<(style|script)\b[\s\S]*?<\/\1>/g, '');
  for (const [tag, name] of PARTS) { const m = bare.match(block(tag, name)); if (m && !m[2].trim()) add('error', `data-gemba="${name}" 还是空的，先跑 build`); }
  if (!/<html[^>]*\blang=/.test(bare)) add('error', '<html> 没写 lang');
  if (!/<meta[^>]*name="viewport"/.test(bare)) add('error', '没有 viewport，手机上会缩成一团');
  if (!/<title>\s*[^<\s]/.test(bare) || /<title>报告标题</.test(bare)) add('error', '<title> 没填');
  for (const m of bare.matchAll(/<(?:script|img|iframe|source|video)\b[^>]*\bsrc="(https?:)?\/\/[^"]+"|<link\b[^>]*href="(https?:)?\/\/[^"]+"|@import\s+(?:url\()?["']?https?:[^;]+|url\(["']?https?:[^)]+\)/g)) add('error', `依赖外部资源，离线打不开：${m[0].slice(0, 110)}`);
  const ph = body.match(/\{\{[^}]*\}\}|lorem ipsum|TODO|FIXME|待补充|XXX/i); if (ph) add('error', `留着占位内容：${ph[0]}`);
  const kb = Math.round(html.length / 1024); if (kb > 1500) add('warn', `文件 ${kb} KB，偏大；检查是不是塞了没聚合的明细数据或大图`);
  return out;
}

// ---------- 浏览器 ----------
function findBrowser() {
  const c = [process.env.CHROME_PATH,
    ...['Google Chrome', 'Chromium', 'Microsoft Edge', 'Brave Browser'].flatMap(n => ['', homedir()].map(h => `${h}/Applications/${n}.app/Contents/MacOS/${n}`)),
    ...['google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'microsoft-edge'].flatMap(n => [`/usr/bin/${n}`, `/usr/local/bin/${n}`, `/snap/bin/${n}`]),
    ...['PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA'].filter(k => process.env[k]).flatMap(k => [`${process.env[k]}/Google/Chrome/Application/chrome.exe`, `${process.env[k]}/Microsoft/Edge/Application/msedge.exe`])];
  return c.find(p => p && existsSync(p));
}

async function launch(bin) {
  const dir = mkdtempSync(join(tmpdir(), 'gemba-chrome-'));
  const proc = spawn(bin, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${dir}`, '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-gpu', '--hide-scrollbars', '--mute-audio', '--window-size=1280,1700', 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'] });
  const url = await new Promise((ok, no) => {
    let buf = ''; const t = setTimeout(() => no(new Error('浏览器 15 秒没起来')), 15000);
    proc.stderr.on('data', d => { buf += d; const m = buf.match(/ws:\/\/\S+/); if (m) { clearTimeout(t); ok(m[0]); } });
    proc.on('exit', c => no(new Error(`浏览器退出（${c}）`)));
  });
  const ws = new WebSocket(url); await new Promise((ok, no) => { ws.onopen = ok; ws.onerror = no; });
  let id = 0; const wait = new Map(), subs = new Set();
  ws.onmessage = e => { const m = JSON.parse(e.data); if (m.id) { const w = wait.get(m.id); wait.delete(m.id); m.error ? w?.no(new Error(m.error.message)) : w?.ok(m.result); } else subs.forEach(f => f(m)); };
  const send = (method, params = {}, sessionId) => new Promise((ok, no) => { wait.set(++id, { ok, no }); ws.send(JSON.stringify({ id, method, params, sessionId })); });
  const close = async () => { const gone = new Promise(r => proc.on('exit', r)); await send('Browser.close').catch(() => {}); await Promise.race([gone, sleep(3000)]); proc.kill(); try { rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 }); } catch {} };
  return { send, subs, close };
}
const sleep = ms => new Promise(r => setTimeout(r, ms));

// ---------- 在页面里跑的检查 ----------
function probe() {
  const out = [], W = innerWidth, seen = new Set();
  const add = (level, msg) => { if (!seen.has(msg)) { seen.add(msg); out.push({ level, msg }); } };
  const name = e => { const t = (e.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 24); return `<${e.tagName.toLowerCase()}${e.id ? '#' + e.id : ''}${e.classList?.length ? '.' + [...e.classList].slice(0, 2).join('.') : ''}>${t ? `「${t}」` : ''}`; };
  const shown = e => { const s = getComputedStyle(e), b = e.getBoundingClientRect(); return b.width > 0 && b.height > 0 && s.visibility !== 'hidden' && +s.opacity > .05 && !e.closest('[hidden]'); };
  const scroller = e => { for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) if (/auto|scroll|hidden|clip/.test(getComputedStyle(p).overflowX)) return p; };
  const ownText = e => [...e.childNodes].some(n => n.nodeType === 3 && n.data.trim());
  const all = [...document.body.querySelectorAll('*')].filter(e => !/^(SCRIPT|STYLE|TEMPLATE)$/.test(e.tagName) && shown(e));

  // 溢出
  if (document.documentElement.scrollWidth > W + 1) {
    const bad = all.filter(e => e.getBoundingClientRect().right > W + 1 && !scroller(e)), leaf = bad.filter(e => !bad.some(o => o !== e && e.contains(o)));
    add('error', `页面横向溢出 ${document.documentElement.scrollWidth - W}px：${leaf.slice(0, 3).map(name).join('、') || '找不到具体元素'}`);
  }
  for (const e of all) {
    if (e instanceof SVGElement || e.matches('input,select,textarea')) continue;
    const s = getComputedStyle(e);
    if (s.display !== 'inline' && e.scrollWidth > e.clientWidth + 2 && e.clientWidth && ownText(e)) {
      if (/hidden|clip/.test(s.overflowX)) add('error', `文字被裁掉：${name(e)}`);
      else if (s.overflowX === 'visible' && e.getBoundingClientRect().left + e.scrollWidth > (e.parentElement.getBoundingClientRect().right + 2)) add('warn', `文字撑出容器：${name(e)}`);
    }
  }

  if (W < 500) for (const p of document.querySelectorAll('p')) if (shown(p) && p.textContent.trim().length > 60 && p.clientWidth < W * .6) add('error', `正文栏过窄（只有 ${p.clientWidth}px）：${name(p)}`);

  for (const c of document.querySelectorAll('td,th')) if (shown(c) && c.clientWidth < 110 && c.textContent.trim().length > 4 && ownText(c)) { const g = document.createRange(); g.selectNodeContents(c); if (new Set([...g.getClientRects()].map(q => Math.round(q.top))).size > (c.clientWidth < 72 ? 3 : 4)) add('warn', `单元格被挤成竖条，给 table 或这一列设 min-width：${name(c)}`); }

  // SVG 文字：重叠、出界、过小
  const over = (a, b, p = 2) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > p && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > p;
  for (const svg of document.querySelectorAll('svg')) {
    if (!shown(svg)) continue;
    const box = svg.getBoundingClientRect(), T = [...svg.querySelectorAll('text')].filter(t => t.textContent.trim() && shown(t)).map(t => [t, t.getBoundingClientRect()]);
    for (let i = 0; i < T.length; i++) {
      const [t, r] = T[i];
      for (let j = i + 1; j < T.length; j++) if (!t.getAttribute('transform') && over(r, T[j][1])) add('error', `图里文字重叠：「${t.textContent.trim().slice(0, 18)}」和「${T[j][0].textContent.trim().slice(0, 18)}」`);
      if (r.left < box.left - 3 || r.right > box.right + 3 || r.top < box.top - 3 || r.bottom > box.bottom + 3) add(r.right > W + 1 || r.left < 0 ? 'error' : 'warn', `图里文字超出画布：「${t.textContent.trim().slice(0, 24)}」`);
      const cross = [...svg.querySelectorAll('line:not(.grid):not(.axis):not(.cross)')].find(l => { if (!shown(l) && !l.getBoundingClientRect().height) return false; const b = l.getBoundingClientRect(); return b.width < 1.5 ? b.left > r.left + 2 && b.left < r.right - 2 && b.top < r.top + r.height * .6 && b.bottom > r.top + r.height * .4 : b.height < 1.5 && b.top > r.top + r.height * .3 && b.top < r.top + r.height * .7 && b.left < r.right - 4 && b.right > r.left + 4; });
      if (cross) add('warn', `图里的文字被线穿过：「${t.textContent.trim().slice(0, 24)}」`);
      const m = t.getScreenCTM(), px = parseFloat(getComputedStyle(t).fontSize) * Math.hypot(m.a, m.b);
      if (px < 10.5) add(px < 9 ? 'error' : 'warn', `图里文字太小（${px.toFixed(1)}px）：「${t.textContent.trim().slice(0, 18)}」`);
    }
    if (!svg.closest('[aria-hidden="true"]') && box.width > 48 && !svg.getAttribute('aria-label') && !svg.querySelector('title') && !svg.getAttribute('aria-labelledby')) add('warn', `图没有文字说明（aria-label 或 <title>）：${name(svg.parentElement)}`);
  }
  // 关系图：连线穿过无关节点、标签被节点盖住
  for (const svg of document.querySelectorAll('svg.wires')) {
    const o = svg.getBoundingClientRect(), nodes = [...svg.parentElement.querySelectorAll('[data-wired]')].filter(shown).map(n => [n, n.getBoundingClientRect()]);
    for (const g of svg.querySelectorAll('g')) {
      const p = g.querySelector('path:not(.head)'), L = p.getTotalLength(), { from, to } = g.dataset;
      for (const [n, r] of nodes) {
        if (n.id === from || n.id === to || n.contains(document.getElementById(from)) || n.contains(document.getElementById(to))) continue;
        for (let d = 0; d < L; d += 6) { const q = p.getPointAtLength(d), x = q.x + o.left, y = q.y + o.top; if (x > r.left + 2 && x < r.right - 2 && y > r.top + 2 && y < r.bottom - 2) { add('error', `连线 ${from}→${to} 穿过节点 #${n.id}`); break; } }
      }
      const t = g.querySelector('text'); if (t) for (const [n, r] of nodes) if (over(t.getBoundingClientRect(), r)) add('error', `连线标签「${t.textContent}」被节点 #${n.id} 盖住`);
      if (t) { const b = t.getBBox(); for (const k of svg.querySelectorAll('g')) { if (k === g) continue; const q = k.querySelector('path:not(.head)'), M = q.getTotalLength(); for (let d = 0; d < M; d += 4) { const z = q.getPointAtLength(d); if (z.x > b.x && z.x < b.x + b.width && z.y > b.y + 1 && z.y < b.y + b.height - 1) { add('warn', `连线标签「${t.textContent}」压在 ${k.dataset.from}→${k.dataset.to} 这条线上`); break; } } } }
    }
  }

  // 对比度：用画布把任意颜色写法换成 RGB
  const cv = document.createElement('canvas'); cv.width = cv.height = 1; const cx = cv.getContext('2d', { willReadFrequently: true });
  const memo = {}, rgb = c => memo[c] ||= (cx.clearRect(0, 0, 1, 1), cx.fillStyle = c, cx.fillRect(0, 0, 1, 1), [...cx.getImageData(0, 0, 1, 1).data]);
  const mix = (a, b) => a.slice(0, 3).map((v, i) => v * a[3] / 255 + b[i] * (1 - a[3] / 255)).concat(255);
  const lum = c => { const [r, g, b] = c.map(v => (v /= 255) <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4); return .2126 * r + .7152 * g + .0722 * b; };
  const behind = e => { const st = []; for (let p = e; p; p = p.parentElement) { const c = rgb(getComputedStyle(p).backgroundColor); if (c[3]) st.push(c); if (c[3] === 255) break; } return st.reduceRight((b, c) => mix(c, b), [255, 255, 255, 255]); };
  for (const e of all) {
    if (!ownText(e) || e.closest(':disabled')) continue;
    const s = getComputedStyle(e), svg = e.closest('svg'); let bg = behind(svg ? svg.parentElement : e), fg = rgb(svg ? s.fill : s.color);
    if (svg) { const r = e.getBoundingClientRect(), x = (r.left + r.right) / 2, y = (r.top + r.bottom) / 2; for (const k of svg.querySelectorAll('rect,circle')) { if (!(k.compareDocumentPosition(e) & 4)) break; const b = k.getBoundingClientRect(), ks = getComputedStyle(k); if (ks.fill !== 'none' && x > b.left && x < b.right && y > b.top && y < b.bottom) { const f = [...rgb(ks.fill)]; f[3] *= ks.fillOpacity * ks.opacity; bg = mix(f, bg); } } }
    const [a, b] = [lum(mix(fg, bg)), lum(bg)].sort((p, q) => q - p), k = (a + .05) / (b + .05), px = parseFloat(s.fontSize), big = px >= 24 || px >= 18.6 && s.fontWeight >= 600;
    if (k < (big ? 3 : 4.5) - .02) add(k < 3 ? 'error' : 'warn', `对比度太低（${k.toFixed(1)}:1）：${name(e)}`);
    if (!svg && px < (matchMedia('print').matches ? 9 : 11)) add('warn', `正文文字太小（${px}px）：${name(e)}`);
  }

  // 结构与可访问性
  const H = [...document.querySelectorAll('h1,h2,h3,h4,h5')], h1 = H.filter(h => h.tagName === 'H1').length;
  if (h1 !== 1) add('error', `h1 有 ${h1} 个，应该正好 1 个`);
  H.forEach((h, i) => { if (i && +h.tagName[1] > +H[i - 1].tagName[1] + 1) add('warn', `标题跳级：${name(H[i - 1])} 后面直接是 ${name(h)}`); });
  if (!document.querySelector('main')) add('warn', '没有 <main>');
  const ids = {}; document.querySelectorAll('[id]').forEach(e => ids[e.id] = (ids[e.id] || 0) + 1); for (const k in ids) if (ids[k] > 1) add('error', `id 重复：#${k}`);
  document.querySelectorAll('a[href^="#"]').forEach(a => { const k = decodeURIComponent(a.getAttribute('href').slice(1)); if (k && !document.getElementById(k)) add('error', `锚点跳不到：#${k}`); });
  document.querySelectorAll('img:not([alt])').forEach(i => add('warn', `图片没有 alt：${i.src.slice(0, 60)}`));
  document.querySelectorAll('button,input:not([type=hidden]),select,textarea').forEach(e => { if (shown(e) && !(e.textContent.trim() || e.getAttribute('aria-label') || e.getAttribute('aria-labelledby') || e.labels?.length)) add('warn', `控件没有名字：${name(e)}`); });
  return out;
}

// 逐个拨动控件，看会不会报错或撑破页面。返回拨动次数和发现的问题
async function fuzz() {
  const bad = [], tick = () => new Promise(r => requestAnimationFrame(() => setTimeout(r))); let n = 0;
  const wide = () => document.documentElement.scrollWidth > innerWidth + 1, was = wide();
  const after = async what => { n++; await tick(); if (!was && wide()) bad.push(`操作「${what}」后页面横向溢出`); if (/\b(NaN|undefined|Infinity)\b/.test(document.body.innerText)) bad.push(`操作「${what}」后页面出现 NaN / undefined`); };
  const label = e => (e.labels?.[0]?.textContent || e.getAttribute('aria-label') || e.textContent || e.name || e.id).trim().replace(/\s+/g, ' ').slice(0, 24);
  const fire = e => { e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); };
  if (/\b(NaN|undefined|Infinity)\b/.test(document.body.innerText)) bad.push('页面一打开就有 NaN / undefined');
  for (const e of document.querySelectorAll('input[type=range]')) { const v = e.value; for (const x of [e.min || 0, e.max || 100, v]) { e.value = x; fire(e); await after(`${label(e)} = ${x}`); } }
  for (const e of document.querySelectorAll('select')) { const v = e.value; for (const o of [...e.options]) { e.value = o.value; fire(e); await after(`${label(e)} = ${o.text}`); } e.value = v; fire(e); }
  for (const e of document.querySelectorAll('input[type=radio],input[type=checkbox]')) { e.click(); await after(label(e)); }
  for (const e of [...document.querySelectorAll('button,summary')].slice(0, 80)) { if (!e.isConnected || e.disabled) continue; e.click(); await after(label(e)); }
  return { n, bad: [...new Set(bad)] };
}

const VIEWS = [
  { key: 'desktop', label: '桌面 1280 浅色', w: 1280, h: 900, scheme: 'light', shot: true },
  { key: 'desktop-dark', label: '桌面 1280 深色', w: 1280, h: 900, scheme: 'dark', shot: true },
  { key: 'tablet', label: '平板 820', w: 820, h: 1100, scheme: 'light' },
  { key: 'mobile', label: '手机 390', w: 390, h: 844, scheme: 'light', shot: true, mobile: true },
];

async function checkFile(br, file, outDir, shots) {
  const issues = lint(readFileSync(file, 'utf8')), files = []; let ops = 0;
  const stem = basename(file).replace(/\.html?$/, '');
  let turn = Promise.resolve();   // 截图要排队：几个标签页同时截会互相串画面
  await Promise.all(VIEWS.map(async v => {
    const { targetId } = await br.send('Target.createTarget', { url: 'about:blank' });
    const { sessionId } = await br.send('Target.attachToTarget', { targetId, flatten: true });
    const S = (m, p) => br.send(m, p, sessionId), add = (level, msg) => issues.push({ level, where: v.label, msg });
    let loaded; const onLoad = new Promise(r => loaded = r);
    const sub = m => {
      if (m.sessionId !== sessionId) return;
      if (m.method === 'Page.loadEventFired') loaded();
      if (m.method === 'Runtime.exceptionThrown') add('error', `脚本报错：${(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text).split('\n').slice(0, 2).join(' ')}`);
      if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') add('error', `console.error：${m.params.args.map(a => a.value ?? a.description).join(' ').slice(0, 160)}`);
      if (m.method === 'Network.requestWillBeSent' && /^https?:/.test(m.params.request.url)) add('error', `请求了网络，离线会缺：${m.params.request.url.slice(0, 100)}`);
    };
    br.subs.add(sub);
    const run = async (fn, ...a) => { const r = await S('Runtime.evaluate', { expression: `(${fn})(${a.map(x => JSON.stringify(x)).join()})`, awaitPromise: true, returnByValue: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text); return r.result.value; };
    await S('Page.enable'); await S('Runtime.enable'); await S('Network.enable');
    await S('Emulation.setDeviceMetricsOverride', { width: v.w, height: v.h, deviceScaleFactor: v.mobile ? 2 : 1, mobile: !!v.mobile });
    await S('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: v.scheme }, { name: 'prefers-reduced-motion', value: 'reduce' }] });
    await S('Page.navigate', { url: pathToFileURL(file).href });
    await Promise.race([onLoad, sleep(15000)]); await sleep(250);
    for (const i of await run(probe)) add(i.level, i.msg);

    if (shots && v.shot) await (turn = turn.then(async () => {   // 切成一屏屏的图：整页长图缩小后看不清
      await br.send('Target.activateTarget', { targetId });
      const H = await run(() => Math.ceil(document.documentElement.scrollHeight)), step = v.mobile ? 1700 : 1500;
      await S('Emulation.setDeviceMetricsOverride', { width: v.w, height: step, deviceScaleFactor: v.mobile ? 1.5 : 1, mobile: !!v.mobile });
      const blocks = await run(() => [...document.querySelectorAll('figure,table,.chart,.diagram,.seq,h1,h2,h3,p,li')].map(e => e.getBoundingClientRect()).filter(b => b.height).map(b => [b.top + scrollY, b.bottom + scrollY]));
      for (let y = 0, i = 1, next; y < H; y = next, i++) {
        next = y + step; const cut = Math.min(...blocks.filter(([t, b]) => t < next && b > next && t > y + step * .35).map(b => b[0])); if (cut < next) next = Math.floor(cut) - 12;   // 尽量不把图切成两半
        const { data } = await S('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true, clip: { x: 0, y, width: v.w, height: Math.min(next, H) - y, scale: 1 } });
        const p = join(outDir, `${stem}.${v.key}-${String(i).padStart(2, '0')}.png`); writeFileSync(p, Buffer.from(data, 'base64')); files.push(p);
      }
      await S('Emulation.setDeviceMetricsOverride', { width: v.w, height: v.h, deviceScaleFactor: 1, mobile: !!v.mobile }); await sleep(60);
    }));
    if (v.key === 'desktop') await run(`() => { matchMedia('print').addEventListener('change', e => { if (e.matches) window.__print = (${probe})(); }); }`);   // 在打印布局生效的那一刻查一遍
    if (v.key === 'desktop') { const { data } = await S('Page.printToPDF', { printBackground: true, preferCSSPageSize: true }); if (shots) { const p = join(outDir, `${stem}.pdf`); writeFileSync(p, Buffer.from(data, 'base64')); files.push(p); } await sleep(100); for (const i of await run(() => window.__print || [])) issues.push({ ...i, where: '打印' }); }
    if (v.key === 'desktop' || v.key === 'mobile') {
      const f = await run(fuzz); ops += f.n; f.bad.forEach(m => add('error', m));
      const known = new Set(issues.filter(i => i.where === v.label).map(i => i.msg));   // 操作后（含展开的折叠内容）再查一遍
      for (const i of await run(probe)) if (!known.has(i.msg)) add(i.level, `操作控件后：${i.msg}`);
    }
    br.subs.delete(sub); await br.send('Target.closeTarget', { targetId });
  }));
  return { issues, files: files.sort(), ops };
}

async function main([cmd, ...rest]) {
  const opt = n => { const i = rest.indexOf(n); return i < 0 ? null : rest.splice(i, 2)[1]; }, flag = n => { const i = rest.indexOf(n); return i >= 0 && !!rest.splice(i, 1); };
  let out = opt('--out'); const shots = !flag('--no-shots'), files = rest.map(f => resolve(f));
  if (!['build', 'check', 'source'].includes(cmd) || !files.length) { console.log('用法：node report.mjs build|source|check <报告.html ...> [--out 目录] [--no-shots]'); return 2; }
  if (cmd === 'source') { for (const f of files) console.log(PARTS.reduce((h, [tag, name]) => h.replace(block(tag, name), (_, a, __, z) => a + z), readFileSync(f, 'utf8'))); return 0; }
  if (cmd === 'build') {
    for (const f of files) {
      const src = readFileSync(f, 'utf8'); if (!block('style', 'foundation').test(src)) { console.log(`${f}：没有 <style data-gemba="foundation">，没动`); continue; }
      const res = build(src); if (res !== src) writeFileSync(f, res); console.log(`${f}：${res === src ? '已是最新' : '已填入'}，${Math.round(res.length / 1024)} KB`);
    }
    return 0;
  }
  const bin = typeof WebSocket === 'undefined' ? null : findBrowser();
  if (!bin) {
    for (const f of files) for (const i of lint(readFileSync(f, 'utf8'))) console.log(`${i.level === 'error' ? '✗' : '!'} [${i.where}] ${i.msg}`);
    console.log('没有可用的浏览器（或 Node < 22），只做了源码检查，视觉效果没有验证。可用 CHROME_PATH 指定浏览器。'); return 2;
  }
  out = out ? resolve(out) : mkdtempSync(join(tmpdir(), 'gemba-report-')); mkdirSync(out, { recursive: true });
  const br = await launch(bin); let errors = 0;
  try {
    for (const f of files) {
      const stem = basename(f).replace(/\.html?$/, '');
      for (const old of readdirSync(out)) if (old.startsWith(stem + '.') && /\.(png|pdf)$/.test(old)) rmSync(join(out, old));
      let timer; const limit = new Promise((_, no) => { timer = setTimeout(() => no(new Error(`${basename(f)}：90 秒没查完，页面可能有死循环`)), 90000); });
      const r = await Promise.race([checkFile(br, f, out, shots), limit]).finally(() => clearTimeout(timer)), group = new Map();
      for (const i of r.issues) { const k = i.level + i.msg; if (!group.has(k)) group.set(k, { ...i, where: [] }); group.get(k).where.push(i.where); }
      const list = [...group.values()].sort((a, b) => (a.level > b.level) - (a.level < b.level)), e = list.filter(i => i.level === 'error').length; errors += e;
      console.log(`\n${basename(f)}：${e} 个 error，${list.length - e} 个 warn（拨动控件 ${r.ops} 次）`);
      const kinds = new Map();   // 同一类问题只列前 3 个，其余报数量
      for (const i of list) { const k = i.level + i.msg.split('：').slice(0, i.msg.startsWith('操作控件后') ? 2 : 1).join().replace(/[\d.]+/g, '#'); kinds.set(k, [...(kinds.get(k) || []), i]); }
      for (const g of kinds.values()) { for (const i of g.slice(0, 3)) console.log(`  ${i.level === 'error' ? '✗' : '!'} ${i.msg}  [${i.where.join('、')}]`); if (g.length > 3) console.log(`    …同类还有 ${g.length - 3} 处`); }
      if (r.files.length) console.log(`  截图和 PDF：${out}\n    ${r.files.map(p => basename(p)).join('  ')}`);
    }
  } finally { await br.close(); }
  return errors ? 1 : 0;
}
// 用真实路径比：插件目录可能是软链接，直接比字符串会静默什么都不做
if (process.argv[1] && realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url))) main(process.argv.slice(2)).then(c => process.exit(c), e => { console.error(e.message || e); process.exit(2); });
