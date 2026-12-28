"""tools/release_key.py and tools/release.py: what they make has to be what programs out there accept."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[1]
CHECK = """import sys
from khubin import host, update
for kind in ("mac", "win-x64", "win-arm64", "linux"):
    host.installer.kind = lambda: kind
    update.__version__ = "0.1"
    print(update.read(open(sys.argv[1], "rb").read()))
"""


@pytest.fixture
def project(tmp_path):
    """A copy, because the key is written into it."""
    p = tmp_path / "project"
    shutil.copytree(PROJECT / "khubin", p / "khubin", ignore=shutil.ignore_patterns("__pycache__", "web", "fonts"))
    shutil.copytree(PROJECT / "tools", p / "tools", ignore=shutil.ignore_patterns("__pycache__"))
    (p / "packaging").mkdir()
    shutil.copy(PROJECT / "packaging/news.json", p / "packaging")
    shutil.copy(PROJECT / "install.sh", p)
    dist = p / "dist"
    dist.mkdir()
    for name in ("Khubin-mac.dmg", "Khubin-Setup.exe", "Khubin-Setup-arm64.exe", "Khubin-linux.tar.gz", "install.sh"):
        (dist / name).write_bytes(name.encode())
    return p


def run(project, *command, **env):
    e = {k: v for k, v in os.environ.items() if k != "UPDATE_KEY"} | {"PYTHONPATH": str(project), "PYTHONUTF8": "1"} | env
    return subprocess.run([sys.executable, *map(str, command)], cwd=project, env=e, capture_output=True, text=True, encoding="utf-8", timeout=60)


def version():
    from khubin import __version__
    return __version__


def test_from_the_key_to_what_a_program_believes(project, tmp_path):
    secret = tmp_path / "key of mine"
    made = run(project, "tools/release_key.py", secret)
    assert made.returncode == 0 and secret.read_text().strip() not in made.stdout, made.stderr
    assert os.name == "nt" or secret.stat().st_mode & 0o777 == 0o600
    done = run(project, "tools/release.py", "dist", "--tag", f"v{version()}", UPDATE_KEY=secret.read_text())
    assert done.returncode == 0, done.stderr
    seen = run(project, "-c", CHECK, "dist/latest.json").stdout
    assert all(name in seen for name in ("Khubin-mac.dmg", "Khubin-Setup.exe", "Khubin-Setup-arm64.exe", "Khubin-linux.tar.gz")), seen
    assert len((project / "dist/SHA256SUMS").read_text().splitlines()) == 6
    if shutil.which("bash") and os.name != "nt":
        assert subprocess.run(["bash", "-n", project / "install.sh"]).returncode == 0

    second = tmp_path / "second"                                # a change of keys: both count
    assert run(project, "tools/release_key.py", second).returncode == 0
    for key in (secret, second):
        assert run(project, "tools/release.py", "dist", "--tag", f"v{version()}", UPDATE_KEY=key.read_text()).returncode == 0
        assert "Khubin-mac.dmg" in run(project, "-c", CHECK, "dist/latest.json").stdout


def test_a_key_is_never_written_over_nor_into_the_project(project, tmp_path):
    before = (project / "khubin/update.py").read_text("utf-8")
    (tmp_path / "there").write_text("x")
    for place in (tmp_path / "there", project / "key", project / "tools/key"):
        assert run(project, "tools/release_key.py", place).returncode
    assert (tmp_path / "there").read_text() == "x" and not (project / "key").exists() and (project / "khubin/update.py").read_text("utf-8") == before


def test_what_stops_a_release(project, tmp_path):
    def release(tag=f"v{version()}", key=None):
        r = run(project, "tools/release.py", "dist", "--tag", tag, **({"UPDATE_KEY": key} if key else {}))
        assert r.returncode and not (project / "dist/latest.json").exists()
        return r.stderr
    assert "no UPDATE_KEY" in release()
    assert "does not belong" in release(key="ab" * 32), "a key that no program knows"
    assert "the tag is" in release(tag="v0.0.1")
    run(project, "tools/release_key.py", tmp_path / "key")
    key = (tmp_path / "key").read_text()
    (project / "dist/Khubin-mac.dmg").unlink()
    assert "Khubin-mac.dmg" in release(key=key)
    (project / "dist/Khubin-mac.dmg").touch()
    news = json.loads((project / "packaging/news.json").read_text("utf-8"))
    (project / "packaging/news.json").write_text(json.dumps(news | {"version": "0.1"}))
    assert "tells about 0.1" in release(key=key)


def test_the_page_for_the_download_shows_only_what_lies_beside_it(project):
    from tools.check_release import site, unfinished
    shutil.copytree(PROJECT / "site", project / "site", dirs_exist_ok=True)
    assert site(project) == [] and not [x for x in unfinished(project) if x.startswith("site")]
    (project / "site/demo.th.gif").unlink()
    assert site(project) == ["site: demo.th.gif is not there"]
    (project / "README.md").write_text("There is a banner: there is nothing to download yet.")
    assert any("README.md" in x for x in unfinished(project)), "a release does not say that there is none"


def test_the_page_of_a_release_tells_about_this_one(project):
    from tools.check_release import broken_links, notes
    assert notes(PROJECT) == [] and not [x for x in broken_links(PROJECT) if x.startswith("packaging")]
    assert "does not say" in notes(project)[0], "it is not even there"
    text = (PROJECT / "packaging/notes.md").read_text("utf-8")
    (project / "packaging/notes.md").write_text(text.replace(version(), "0.1"), "utf-8")
    assert version() in notes(project)[0]
    release = PROJECT / ".github/workflows/release.yml"
    assert not release.exists() or "--notes-file packaging/notes.md" in release.read_text("utf-8")


def test_who_sees_only_the_page_of_a_release_learns_what_it_needs_and_what_leaves_the_computer():
    halves = (PROJECT / "packaging/notes.md").read_text("utf-8").split("\n---\n")
    for half, readme in zip(halves, ("README.th.md", "README.md"), strict=True):
        needs = re.search(r"Khubin-mac\.dmg\)\*\* \|.*\| (.+) \|", (PROJECT / readme).read_text("utf-8"))[1]
        assert f"({needs})" in half and "/blob/main/PRIVACY.md)" in half, readme


def test_how_to_open_it_the_first_time_stands_where_the_page_of_a_release_leads():
    """The link led to the table with the downloads, and what to press when a Mac or Windows refuses stood three screens of a phone below."""
    from tools.check_release import slug
    links = re.findall(r"khubin(?:/blob/main/(README\.th\.md))?#([^)]+)\)", (PROJECT / "packaging/notes.md").read_text("utf-8"))
    assert [page for page, _ in links] == ["README.th.md", ""]
    for page, anchor in links:
        parts = re.split(r"^## +(.+)$", (PROJECT / (page or "README.md")).read_text("utf-8"), flags=re.M)
        there = next(text for head, text in zip(parts[1::2], parts[2::2]) if slug(head) == anchor)
        assert "Open Anyway" in there and "Run anyway" in there, page


def test_the_list_of_the_owner_speaks_of_what_stands_on_the_first_pages():
    """It told them to take out a paragraph that was gone."""
    front = "".join((PROJECT / name).read_text("utf-8") for name in ("README.md", "README.th.md"))
    quoted = re.findall(r'\("([^"]+)…"\)', (PROJECT / "docs/RELEASE.md").read_text("utf-8"))
    assert len(quoted) == 2 and not [q for q in quoted if q not in front]


def test_the_project_itself():
    from khubin import update
    from tools.release_key import public_keys
    assert public_keys((PROJECT / "install.sh").read_text("utf-8")) == list(update.KEYS) == public_keys((PROJECT / "khubin/update.py").read_text("utf-8"))
    assert json.loads((PROJECT / "packaging/news.json").read_text("utf-8"))["version"] == version(), "say what is new"
    from tools.check_release import unfinished
    assert not [x for x in unfinished(PROJECT) if x.startswith("docs")], "RELEASE.md itself would stop the release"


def test_what_a_file_needs_is_what_its_installer_asks_for():
    """Or people would leave a Khubin that works for one that does not start."""
    from tools.release import FILES
    for file, line, kinds in ((PROJECT / "packaging/mac/build.py", r'^OLDEST_MACOS = "([\d.]+)"', ("mac",)), (PROJECT / "packaging/win/khubin.iss", r"^MinVersion=([\d.]+)", ("win-x64", "win-arm64"))):
        if file.exists():
            asks = re.search(line, file.read_text("utf-8"), re.M)[1]
            assert all(FILES[k][1] == asks for k in kinds), f"{file.name} asks for {asks}"


def test_the_workflows_give_strangers_nothing():
    """Everybody can send a pull request, and its code runs there. And a tag of somebody else's action can be moved to other code."""
    import yaml
    for file in sorted((PROJECT / ".github/workflows").glob("*.yml")):
        text = file.read_text("utf-8")
        w = yaml.safe_load(text)
        on = w.get("on", w.get(True))                       # YAML takes the word for a yes
        assert not {"pull_request_target", "workflow_run", "issue_comment", "issues"} & set(on), f"{file.name}: these run with our secrets for strangers"
        assert w["permissions"] == {"contents": "read"}, file.name
        for name, job in w["jobs"].items():
            steps = job.get("steps", [])
            for s in steps:
                if uses := s.get("uses", ""):
                    assert uses.startswith("./") or re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", uses), f"{file.name}: {uses}"
                if uses.startswith("actions/checkout@"):
                    assert s["with"]["persist-credentials"] is False, f"{file.name}, {name}: the key of the repository would lie in the folder"
                if uses.startswith("actions/cache@"):
                    assert file.name == "tests.yml", "what a cache brings must not get into a download"
                assert not re.search(r"\$\{\{[^}]*(?:github\.(?:event|head_ref|ref_name|actor)|inputs\.)", s.get("run", "")), f"{file.name}, {name}: somebody's words as a part of a script"
            if job.get("permissions"):
                assert job["environment"] == "release", f"{file.name}, {name}"
            if steps and re.search(r"secrets\.", str(job)):
                assert job.get("environment"), f"{file.name}, {name}: the owner has to agree first"
        assert "UPDATE_KEY" not in text or file.name == "release.yml"


def test_no_draft_without_every_gate_and_no_certificate_that_gets_lost_on_the_way():
    """GitHub does not say when a secret of an environment was not passed on: it is empty then, and the download goes out unsigned."""
    import yaml
    release = PROJECT / ".github/workflows/release.yml"
    if not release.exists():
        pytest.skip("a copy for trying, from which nothing is released")
    jobs = yaml.safe_load(release.read_text("utf-8"))["jobs"]
    assert set(jobs["draft"]["needs"]) == set(jobs) - {"ready", "draft"}
    signs = "${{ github.ref_type == 'tag' }}"
    for name, job in jobs.items():
        if uses := job.get("uses"):
            text = (PROJECT / uses).read_text("utf-8")
            called = yaml.safe_load(text)
            takes = (called.get("on") or called[True])["workflow_call"] or {}
            wanted = set(re.findall(r"secrets\.(\w+)", text))
            assert job.get("secrets", {}) == {s: f"${{{{ secrets.{s} }}}}" for s in wanted} and set(takes.get("secrets", {})) == wanted, name
            assert job.get("with", {}) == {i: signs if i == "sign" else True for i in takes.get("inputs", {})}, f"{name}: a gate is left out"
