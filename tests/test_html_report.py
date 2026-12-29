import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "plugins/gemba/skills/html-report"
SCRIPT = SKILL / "scripts/report.mjs"
NODE = shutil.which("node")

GOOD = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>测试</title>
<style data-gemba="foundation"></style></head><body><main class="page"><h1>标题</h1><p>正文</p>%s</main>
<script data-gemba="kit"></script>%s</body></html>"""


def run(*args):
    return subprocess.run([NODE, str(SCRIPT), *map(str, args)], capture_output=True, text=True, timeout=120)


class Docs(unittest.TestCase):
    def test_every_path_mentioned_in_skill_exists(self):
        for doc in [SKILL / "SKILL.md", *SKILL.glob("types/*.md"), *SKILL.glob("references/*.md")]:
            for path in re.findall(r"`((?:types|references|assets|scripts|examples)/[\w.-]+\.\w+)`", doc.read_text()):
                self.assertTrue((SKILL / path).exists(), f"{doc.name} 提到的 {path} 不存在")

    def test_skill_lists_every_type_and_example(self):
        text = (SKILL / "SKILL.md").read_text()
        for f in [*SKILL.glob("types/*.md"), *SKILL.glob("examples/*.html")]:
            self.assertIn(f.name, text)

    def test_classes_and_functions_in_references_exist(self):
        base = (SKILL / "assets/base.html").read_text()
        refs = "".join(f.read_text() for f in SKILL.glob("references/*.md"))
        for name in set(re.findall(r"G\.(\w+)", refs)):
            self.assertRegex(base, rf"\b{name}\b")
        for cls in set(re.findall(r"`\.([a-z][\w-]*)`", refs)):
            self.assertIn(f".{cls}", base)


@unittest.skipUnless(NODE, "需要 Node")
class Build(unittest.TestCase):
    def test_fills_empty_tags_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d, "r.html")
            f.write_text(GOOD % ("", ""))
            self.assertEqual(run("build", f).returncode, 0)
            once = f.read_text()
            self.assertIn("--accent", once)
            self.assertIn("const G =", once)
            run("build", f)
            self.assertEqual(once, f.read_text())

    def test_runs_through_a_symlinked_plugin_dir(self):
        with tempfile.TemporaryDirectory() as d:
            link = Path(d, "linked skill")
            link.symlink_to(SKILL)
            f = Path(d, "r.html")
            f.write_text(GOOD % ("", ""))
            r = subprocess.run([NODE, str(link / "scripts/report.mjs"), "build", str(f)], capture_output=True, text=True)
            self.assertIn("已填入", r.stdout)

    def test_source_prints_only_the_reports_own_part(self):
        out = run("source", SKILL / "examples/experiment-churn-model.html").stdout
        self.assertIn("G.chart('#models'", out)
        self.assertNotIn("const niceTicks", out)

    def test_examples_match_base(self):
        base = (SKILL / "assets/base.html").read_text()
        for tag, name in (("style", "foundation"), ("script", "kit")):
            pat = rf'<{tag} data-gemba="{name}">(.*?)</{tag}>'
            want = re.search(pat, base, re.S).group(1)
            for f in SKILL.glob("examples/*.html"):
                self.assertEqual(re.search(pat, f.read_text(), re.S).group(1), want, f"{f.name} 要重跑 build")


@unittest.skipUnless(NODE, "需要 Node")
class Check(unittest.TestCase):
    """用故意做坏的页面确认检查器抓得到。没有浏览器时脚本返回 2，跳过。"""

    def check(self, body="", script="", build=True):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d, "r.html")
            f.write_text(GOOD % (body, script))
            if build:
                run("build", f)
            r = run("check", f, "--no-shots", "--out", d)
        if r.returncode == 2:
            self.skipTest("没有可用的浏览器")
        return r

    def test_clean_page_passes(self):
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_catches_broken_page(self):
        r = self.check(
            '<div style="width:1500px">超宽的内容</div><p style="color:#ccc">看不清</p><a href="#nope">跳</a>'
            '<svg viewBox="0 0 900 100" width="900" aria-label="图"><text x="10" y="50">第一段文字</text><text x="20" y="52">第二段文字</text></svg>'
            '<button id="b">按我</button><h3>TODO</h3>',
            "<script>document.getElementById('b').onclick=()=>{throw new Error('boom')}</script>"
            '<script src="https://example.invalid/x.js"></script>',
        )
        self.assertEqual(r.returncode, 1, r.stdout)
        for want in ("横向溢出", "对比度太低", "锚点跳不到", "文字重叠", "文字太小", "boom", "外部资源", "占位内容"):
            self.assertIn(want, r.stdout)

    def test_code_samples_in_docs_draw_cleanly(self):
        """visualization.md 里可以照抄的两段图，各视口和打印都不能有问题。"""
        doc = (SKILL / "references/visualization.md").read_text()
        code = next(b for b in re.findall(r"```js\n(.*?)```", doc, re.S) if "'#ci'" in b)
        ci, plan = code.split("// 里程碑")
        r = self.check(
            '<figure class="wide"><div id="ci"></div></figure><figure class="wide"><div id="plan"></div></figure>',
            "<script>{const rows=[{name:'全部',v:.9,lo:.56,hi:1.24},{name:'桌面端',v:-.8,lo:-1.5,hi:-.1}];" + ci + "}\n"
            "{const rows=[{name:'在线服务',plan:'2026-12-19',done:'2026-12-23',say:'晚 4 天完成'},{name:'全量',plan:'2027-01-15',done:null,say:'计划 01-15'}];//"
            + plan + "}</script>",
        )
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("0 个 warn", r.stdout)

    def test_diagram_is_redrawn_for_print(self):
        """连线在打印时要按纸张宽度重画：屏幕上的坐标搬到纸上会穿过别的节点。"""
        nodes = "".join(f'<div class="node" id="n{i}"><b>节点 {i}</b></div>' for i in range(8))
        r = self.check(
            f'<div class="diagram full" id="d" style="display:grid;grid-template-columns:repeat(4,1fr);gap:4rem">{nodes}</div>',
            "<script>G.wires('#d',[['n0','n1'],['n1','n5'],['n2','n6'],['n6','n7']])</script>",
        )
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_embedded_image_data_is_not_read_as_text(self):
        img = '<img alt="图" src="data:image/png;base64,iVBORw0KGgoAxXxTODOFIXME/+aa==">'
        self.assertNotIn("占位内容", self.check(img).stdout)
        self.assertIn("占位内容", self.check(img + "<p>TODO</p>").stdout)

    def test_catches_unbuilt_page(self):
        self.assertIn("先跑 build", self.check(build=False).stdout)


if __name__ == "__main__":
    unittest.main()
