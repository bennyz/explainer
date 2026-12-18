"""Tests for explainer. Run: python3 -m unittest discover -s tests"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "skills", "explainer")
SCRIPTS = os.path.join(SKILL, "scripts")
sys.path.insert(0, SCRIPTS)

from explainerlib import gitdiff, parse, render  # noqa: E402

CLI = os.path.join(SCRIPTS, "explainer")


def read(*parts: str) -> str:
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


def sh(cwd: str, *args: str) -> str:
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout


def make_repo() -> str:
    d = tempfile.mkdtemp(prefix="explainer-test-")
    sh(d, "git", "init", "-q", "-b", "main")
    sh(d, "git", "config", "user.email", "t@example.com")
    sh(d, "git", "config", "user.name", "T")
    os.makedirs(os.path.join(d, "src"))
    with open(os.path.join(d, "src", "app.py"), "w") as f:
        f.write("def greet(name):\n    return 'hi ' + name\n\n\ndef unused():\n    pass\n")
    sh(d, "git", "add", "-A")
    sh(d, "git", "commit", "-qm", "init")
    sh(d, "git", "checkout", "-qb", "feat/x")
    with open(os.path.join(d, "src", "app.py"), "w") as f:
        f.write("def greet(name, loud=False):\n    msg = f'hi {name}'\n    return msg.upper() if loud else msg\n")
    with open(os.path.join(d, "src", "new.py"), "w") as f:
        f.write("def helper():\n    return 42\n")
    return d


def run_cli(cwd: str, *args: str) -> tuple[int, str]:
    p = subprocess.run([sys.executable, CLI, *args], cwd=cwd, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


class HunkParsing(unittest.TestCase):
    def test_counts_and_numbers(self):
        patch = "@@ -1,3 +1,4 @@ def f():\n a\n-b\n+B\n+C\n c\n@@ -10 +11 @@\n-x\n+y\n"
        hs = gitdiff.parse_hunks(patch)
        self.assertEqual(len(hs), 2)
        self.assertEqual(hs[0].section, "def f():")
        kinds = [(ln.kind, ln.old, ln.new) for ln in hs[0].lines]
        self.assertEqual(kinds, [(" ", 1, 1), ("-", 2, None), ("+", None, 2), ("+", None, 3), (" ", 3, 4)])
        self.assertEqual([(ln.kind, ln.old, ln.new) for ln in hs[1].lines], [("-", 10, None), ("+", None, 11)])

    def test_sql_comment_lines_are_not_headers(self):
        hs = gitdiff.parse_hunks("@@ -1,2 +1,2 @@\n--- old comment\n+-- new comment\n keep\n")
        self.assertEqual([ln.kind for ln in hs[0].lines], ["-", "+", " "])
        self.assertEqual(hs[0].lines[0].text, "-- old comment")


class DocParsing(unittest.TestCase):
    def test_title_brief_and_layout(self):
        doc = parse.parse(
            "# Title here\n\nBrief text.\n\n```diff\nfile: a.py\nsummary: s\n```\n\n```code\nfile: b.py\n```\n\n"
            "```model before\nentity t\n  a int\n```\n```model after\nentity t\n  a text\n```\n"
        )
        self.assertEqual(doc.title, "Title here")
        self.assertEqual(doc.brief, "Brief text.")
        self.assertEqual([b["type"] for b in doc.blocks], ["tabs", "columns"])

    def test_note_anchor_forms(self):
        doc = parse.parse('# T\n\n```diff\nfile: a.py\nnote "x: y": colon inside quote\nnote L4: line\n'
                          'note before L2: old\nnote: general\n```\n')
        notes = doc.blocks[0]["notes"]
        self.assertEqual(notes[0]["match"], "x: y")
        self.assertEqual((notes[1]["line"], notes[1]["side"]), (4, "after"))
        self.assertEqual((notes[2]["line"], notes[2]["side"]), (2, "before"))
        self.assertNotIn("line", notes[3])

    def test_model_field_named_type(self):
        doc = parse.parse("# T\n\n```model\nentity users\n  type text\n  role text [was varchar(20)]\n```\n")
        ents = doc.blocks[0]["entities"]
        self.assertEqual(len(ents), 1)
        self.assertEqual([f["name"] for f in ents[0]["fields"]], ["type", "role"])
        self.assertEqual(ents[0]["fields"][1]["was"], "varchar(20)")

    def test_api_params_and_examples(self):
        doc = parse.parse("# T\n\n```api\nPOST /x [added]\nReturns the token: prose\nparam body name string required: n\n"
                          "response 200: ok\n{\"a\": 1}\nresponse 401: no\n```\n")
        ep = doc.blocks[0]["endpoints"][0]
        self.assertEqual(ep["change"], "added")
        self.assertEqual(ep["params"][0]["name"], "name")
        self.assertTrue(ep["params"][0]["required"])
        self.assertEqual(ep["responses"][0]["example"], '{"a": 1}')
        self.assertIn("Returns the token", ep["md"])

    def test_mermaid_subset(self):
        doc = parse.parse("# T\n\n```mermaid\nflowchart LR\n  subgraph API\n    a[Login]:::modified\n  end\n"
                          "  a -->|\"rotate [added]\"| db[(sessions)]:::added\n  x[Label [new]] --> a\n  A-->B\n```\n")
        d = doc.blocks[0]
        self.assertEqual(d["direction"], "LR")
        self.assertEqual(d["nodes"]["db"]["shape"], "db")
        self.assertEqual(d["nodes"]["x"]["label"], "Label")
        self.assertEqual(d["nodes"]["x"]["change"], "added")
        self.assertIn("B", d["nodes"])
        self.assertEqual(d["edges"][0]["change"], "added")
        self.assertFalse([p for p in doc.problems if p.level == "error"])

    def test_mermaid_semicolon_inside_labels(self):
        doc = parse.parse('# T\n\n```mermaid\nflowchart LR\n  a["x; y"] --> b; b -->|p; q| c[(r; s)]\n'
                          "  c -->|memory charge;<br>no vCPUs| d\n```\n")
        d = doc.blocks[0]
        self.assertEqual([(e["from"], e["to"], e["label"]) for e in d["edges"]],
                         [("a", "b", ""), ("b", "c", "p; q"), ("c", "d", "memory charge;<br>no vCPUs")])
        self.assertEqual((d["nodes"]["a"]["label"], d["nodes"]["c"]["label"]), ("x; y", "r; s"))
        self.assertEqual([p for p in doc.problems if "diagram" in p.msg], [])

    def test_mermaid_unreadable_statement_is_an_error(self):
        for stmt in ("a --> b ?? c", "a[unclosed --> b"):
            doc = parse.parse(f"# T\n\n```mermaid\nflowchart LR\n  {stmt}\n```\n")
            errs = [p.msg for p in doc.problems if p.level == "error" and p.line == 5]
            self.assertEqual(len(errs), 1, stmt)
            self.assertIn("could not read", errs[0])

    def test_typo_hint(self):
        doc = parse.parse("# T\n\n```wirefame\n<div></div>\n```\n")
        self.assertTrue(any("did you mean ```wireframe" in p.msg for p in doc.problems))


class DiagramLayout(unittest.TestCase):
    """How diagrams are laid out, and what the build warns about."""

    # `byuse` has no inbound edge, so it is stacked first in "Control plane", above the
    # nodes its edges skip over.
    DETOURS = """flowchart LR
  subgraph Node
    info[GetNodeInfo]
  end
  subgraph Control plane
    monitor[Resource monitor]
    row[(vms.memory)]
    charge[vm_memory_charge]
    byuse[vm_charged_by_use]
    sched[push_candidate_hosts]
  end
  info --> monitor
  monitor --> row
  row --> charge
  byuse --> charge
  charge --> sched
  byuse -->|vCPUs not counted| sched
"""

    def render(self, diagram: str) -> tuple[str, str, list]:
        """The source, the diagram's <figure> and the diagram warnings."""
        src = f"# T\n\nBrief.\n\n```mermaid\n{diagram}```\n"
        doc = parse.parse(src)
        html, problems = render.render_page(doc, None, None, [], {"id": "t"})
        fig = html[html.index('<figure class="ex-diagram'):]
        return src, fig[:fig.index("</figure>")], [p for p in problems if "diagram:" in p.msg]

    def lanes(self, html: str) -> list[list[str]]:
        return [re.findall(r'data-node="([^"]+)"', lane) for lane in re.split(r'class="ex-dg-lane(?: labelled)?"', html)[1:]]

    def test_subgraphs_keep_the_order_written(self):
        _, html, _ = self.render("flowchart LR\n  subgraph API\n    api[API]\n  end\n  subgraph Workers\n"
                                 "    cron[Cron]\n    job[Job]\n  end\n  subgraph Storage\n    db[(Postgres)]\n  end\n"
                                 "  web[Web] --> api\n  api --> job\n  cron --> job\n  job --> db\n")
        self.assertEqual(re.findall(r'class="ex-dg-lane-label">([^<]+)', html), ["API", "Workers", "Storage"])
        # the node outside every subgraph keeps its place by rank: first
        self.assertEqual(self.lanes(html), [["web"], ["api"], ["cron", "job"], ["db"]])

    def test_warns_about_edges_that_skip_boxes_in_their_lane(self):
        src, html, problems = self.render(self.DETOURS)
        self.assertEqual(self.lanes(html)[1], ["byuse", "monitor", "row", "charge", "sched"])
        lines = src.splitlines()
        self.assertEqual([(p.level, p.line) for p in problems],
                         [("warning", lines.index("  byuse --> charge") + 1),
                          ("warning", lines.index("  byuse -->|vCPUs not counted| sched") + 1)])
        self.assertIn('`byuse` → `charge` skips over `monitor`, `row` in subgraph "Control plane"', problems[0].msg)
        self.assertIn("another subgraph", problems[0].msg)
        self.assertIn("`monitor`, `row`, `charge`", problems[1].msg)

    def test_warns_about_edges_that_cross_a_lane(self):
        src, _, problems = self.render("flowchart LR\n  a[A] --> b[B] --> c[C]\n  a --> c\n")
        self.assertEqual([(p.level, p.line) for p in problems], [("warning", src.splitlines().index("  a --> c") + 1)])
        self.assertIn("`a` → `c` crosses over the lane with `b`", problems[0].msg)

    def test_no_warnings_when_edges_connect_neighbours(self):
        _, html, problems = self.render("""flowchart LR
  subgraph Node
    info[GetNodeInfo]
  end
  subgraph Control plane
    monitor[Resource monitor]
    row[(vms.memory)]
    charge[vm_memory_charge]
    sched[push_candidate_hosts]
  end
  subgraph Policy
    byuse[vm_charged_by_use]
  end
  info --> monitor
  monitor --> row
  row --> charge
  byuse --> charge
  charge --> sched
  byuse -->|vCPUs not counted| sched
""")
        self.assertEqual(self.lanes(html), [["info"], ["monitor", "row", "charge", "sched"], ["byuse"]])
        self.assertEqual(problems, [])


class DocsExamples(unittest.TestCase):
    """Every example in the reference docs must parse without errors."""

    def examples(self):
        for name in ("blocks.md", "wireframes.md"):
            text = read(SKILL, "references", name)
            for m in re.finditer(r"````markdown\n(.*?)\n````", text, re.S):
                yield name, m.group(1)
        skill = read(SKILL, "SKILL.md")
        for m in re.finditer(r"````markdown\n(.*?)\n````", skill, re.S):
            yield "SKILL.md", m.group(1)

    def test_examples_parse(self):
        n = 0
        for name, ex in self.examples():
            n += 1
            doc = parse.parse("# Example\n\nBrief.\n\n" + ex)
            errs = [p for p in doc.problems if p.level == "error"]
            self.assertFalse(errs, f"{name} example failed:\n{ex}\n{errs}")
            if "```" in ex:
                self.assertTrue(any(b["type"] != "markdown" for b in doc.blocks), f"{name}: no block parsed from\n{ex}")
        self.assertGreater(n, 15)

    def test_examples_render_without_repo(self):
        for name, ex in self.examples():
            doc = parse.parse("# Example\n\nBrief.\n\n" + ex)
            _, problems = render.render_page(doc, None, None, [], {"id": "t"})
            errs = [p for p in problems if p.level == "error" and "not in this diff" not in p.msg
                    and "was not found" not in p.msg and "not found" not in p.msg and "lists `" not in p.msg]
            self.assertFalse(errs, f"{name} example failed to render:\n{ex}\n{errs}")


class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = make_repo()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.repo, ignore_errors=True)

    def write(self, text: str) -> str:
        folder = os.path.join(self.repo, ".explainer", "feat-x")
        with open(os.path.join(folder, "explainer.md"), "w") as f:
            f.write(text)
        return folder

    def test_1_init_creates_draft_and_ignores_folder(self):
        code, out = run_cli(self.repo, "init")
        self.assertEqual(code, 0, out)
        self.assertIn("src/new.py", out)
        self.assertIn("[uncommitted]", out)
        self.assertTrue(os.path.exists(os.path.join(self.repo, ".explainer", "feat-x", "explainer.md")))
        self.assertNotIn(".explainer", sh(self.repo, "git", "status", "--porcelain"))
        code, out = run_cli(self.repo, "build")
        self.assertEqual(code, 1)
        self.assertIn("TODO", out)
        self.assertIn("NEXT:", out)

    def test_2_good_doc_builds(self):
        run_cli(self.repo, "init")
        folder = self.write(
            "# Greet can shout\n\nAdds a `loud` flag.\n\n```files\nsrc/app.py: new flag\n```\n\n## Key changes\n\n"
            "```diff\nfile: src/app.py\nsummary: Adds `loud`.\nnote \"loud=False\": default keeps old behaviour\n"
            "note before L5: removed dead code\n```\n\n"
            "```code\nfile: src/new.py\nsummary: helper\nnote \"return 42\": the answer\n```\n"
        )
        code, out = run_cli(self.repo, "build")
        self.assertEqual(code, 0, out)
        html = read(folder, "index.html")
        self.assertIn("default keeps old behaviour", html)
        self.assertNotIn("http://", re.sub(r"http://www\.w3\.org/2000/svg", "", html).split("<script>")[0],
                         "page must not reference remote resources")

    def test_3_bad_anchor_suggests_closest_line(self):
        run_cli(self.repo, "init")
        self.write("# T\n\nBrief.\n\n```diff\nfile: src/app.py\nsummary: s\nnote \"return msg.uper()\": typo\n```\n")
        code, out = run_cli(self.repo, "build")
        self.assertEqual(code, 1)
        self.assertIn("was not found", out)
        self.assertIn("return msg.upper() if loud else msg", out)
        self.assertRegex(out, r"explainer\.md:8: error")

    def test_4_unknown_file_suggests_path(self):
        run_cli(self.repo, "init")
        self.write("# T\n\nBrief.\n\n```diff\nfile: app.py\nsummary: s\n```\n")
        code, out = run_cli(self.repo, "build")
        self.assertEqual(code, 1)
        self.assertIn("Did you mean: `src/app.py`", out)

    def test_7_fence_word_order(self):
        doc = parse.parse("# T\n\n```wireframe before popover\n<div></div>\n```\n```wireframe after popover\n<div></div>\n```\n")
        self.assertEqual(doc.blocks[0]["type"], "columns")
        self.assertEqual(doc.blocks[0]["columns"][0]["block"]["surface"], "popover")

    def test_5_show_prints_line_numbers(self):
        run_cli(self.repo, "init")
        code, out = run_cli(self.repo, "show", "src/app.py")
        self.assertEqual(code, 0, out)
        self.assertIn("@@ hunk 1", out)
        self.assertRegex(out, r"\s+1 \+\| def greet\(name, loud=False\):")


if __name__ == "__main__":
    unittest.main()
