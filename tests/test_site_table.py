"""The one site table and the skills that read it.

    python3 -m pytest tests/test_site_table.py -q

Cluster facts (launcher, MPI, OpenFOAM source, environment lines, queues, billing) lived in four tables and inline in
a dozen skills, mostly written for one site; on another cluster a worker copied the wrong recipe. They are now one
table, docs/shared-source-of-truth/HPC_SITES.md, installed beside the three site skills. Allocation facts (account, partition, qos,
scratch) never live there: they come from the hpc tool at run time.
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TABLE = REPO / "docs" / "shared-source-of-truth" / "HPC_SITES.md"
SITE_SKILLS = ("cfd_worker/cfd-hpc-site", "cfd_architect/cfd-site-recon", "_common/hpc-site-profile")
# A site recipe literal: a project path, a pinned module version, an account flag, a site's queue as a rule.
RECIPE = re.compile(r"m4756|/global/cfs|cray-mpich/[0-9]|PrgEnv-|-A m[0-9]{4}|-q (?:shared|regular|debug)\b|"
                    r"--qos[= ](?:shared|regular|debug)\b|mpi-system|-C cpu\b|/pscratch/|/anvil/scratch|"
                    r"auto-sources? (?:OF|OpenFOAM)")
# Where a recipe literal is legitimate: the table itself (docs/shared-source-of-truth/, not scanned), a case's own provenance, and the
# generic scheduler references.
EXEMPT = ("_common/cfd/cfd-examples/cases/", "_common/hpc-skills/")
# Every top-level skill folder is either this repository's own or upstream's (the default team's); a new folder
# must be named here, so the scan below can never silently skip one of ours.
OURS = ("cfd_analyst", "cfd_architect", "cfd_judge", "cfd_worker", "_common", "_gate", "ml_scientist", "optimizer",
        "plan_verifier", "task_judge", "work-breakdown")
UPSTREAM = ("experimental-design", "exploratory-data-analysis", "launch-hpc-job", "literature-search",
            "machine-learning", "peer-review", "perlmutter", "pytorch-lightning", "scholar-evaluation",
            "scientific-writing", "statistical-analysis", "statistical-power")
GATES = ("skills/_gate/cfd/gate-cfd.sh", "skills/_gate/gate-ml.sh", "skills/_gate/gate-opt.sh")


def _rows():
    import yaml
    return yaml.safe_load(re.search(r"```yaml\n(.*?)```", TABLE.read_text(), re.S).group(1))


class TheTable(unittest.TestCase):
    def test_each_row_has_what_a_reader_needs(self):
        try:
            rows = _rows()
        except ImportError:
            self.skipTest("PyYAML not installed")
        self.assertGreaterEqual(len(rows), 2)
        for site, row in rows.items():
            with self.subTest(site=site):
                for key in ("name", "status", "detect", "backend", "cpu_parallel", "never"):
                    self.assertIn(key, row)
                self.assertIn(row["status"], ("VERIFIED", "TEMPLATE"))
                self.assertTrue(row["detect"].get("scratch_prefix"))
                cpu = row["cpu_parallel"]
                self.assertIn("launcher", cpu)
                if row["status"] == "VERIFIED":
                    self.assertIn("{n}", cpu["launcher"])       # campaign_lib.launcher_cmd fills {n} and {solver}
                    self.assertIn("{solver}", cpu["launcher"])
                    self.assertIsInstance(cpu["env_lines"], list)

    def test_a_value_is_pasteable_or_must_verify(self):
        """A value is copied into a script as written: an unknown one is exactly `must_verify` (the library refuses
        it), never prose around a guess; explanations live in `*_note` keys."""
        try:
            rows = _rows()
        except ImportError:
            self.skipTest("PyYAML not installed")

        def walk(v, path):
            if isinstance(v, dict):
                for k, x in v.items():
                    if not str(k).endswith(("_note", "_notes")):
                        yield from walk(x, f"{path}.{k}")
            elif isinstance(v, list):
                for i, x in enumerate(v):
                    yield from walk(x, f"{path}[{i}]")
            else:
                yield path, v
        for site, row in rows.items():
            for path, v in walk(row, site):
                if isinstance(v, str) and "must_verify" in v:
                    with self.subTest(value=path):
                        self.assertEqual(v, "must_verify")

    def test_no_row_borrows_another_sites_environment(self):
        """A row that does not know a value says `must_verify`; it never carries another site's lines."""
        try:
            rows = _rows()
        except ImportError:
            self.skipTest("PyYAML not installed")
        for site, row in rows.items():
            env = row["cpu_parallel"].get("env_lines")
            if not isinstance(env, list):
                continue
            for other, orow in rows.items():
                oenv = orow["cpu_parallel"].get("env_lines")
                if other != site and isinstance(oenv, list) and oenv:
                    with self.subTest(site=site, other=other):
                        self.assertFalse(set(env) & set(oenv), f"{site} carries {other}'s environment lines")


class OnlyTheTableHoldsRecipes(unittest.TestCase):
    def test_the_site_skills_point_to_the_table(self):
        for s in SITE_SKILLS:
            with self.subTest(skill=s):
                self.assertIn("HPC_SITES.md", (REPO / "skills" / s / "SKILL.md").read_text())
        self.assertIn("HPC_SITES.md", (REPO / "agent_teams/cfd/prompts/cfd_worker_system_prompt.aa.j2").read_text())

    def test_every_skill_folder_is_ours_or_upstreams(self):
        top = {p.name for p in (REPO / "skills").iterdir() if p.is_dir() and not p.name.startswith((".", "__"))}
        self.assertEqual(top - set(OURS) - set(UPSTREAM), set(), "a new skill folder: name it in OURS or UPSTREAM")
        for d in OURS:
            with self.subTest(folder=d):
                self.assertTrue(list((REPO / "skills" / d).rglob("*.md")), f"skills/{d} holds no markdown")

    def test_no_skill_or_prompt_hard_codes_a_site_recipe(self):
        files = [*[f for d in OURS for f in sorted((REPO / "skills" / d).rglob("*.md"))],
                 *sorted((REPO / "agent_teams").rglob("*.j2")), *[REPO / g for g in GATES]]
        self.assertGreater(len(files), 100)
        for f in files:
            rel = f.relative_to(REPO).as_posix()
            if any(x in "/" + rel for x in EXEMPT):
                continue
            for n, line in enumerate(f.read_text(errors="replace").splitlines(), 1):
                if f.suffix == ".sh" and line.lstrip().startswith("#"):
                    continue          # a gate's comment is provenance; only the messages an agent reads count
                if RECIPE.search(line):
                    with self.subTest(file=rel, line=n):
                        self.fail(f"{rel}:{n} hard-codes a site recipe ({RECIPE.search(line).group(0)!r}): "
                                  "name the key of the active row in docs/shared-source-of-truth/HPC_SITES.md instead")


if __name__ == "__main__":
    unittest.main()
