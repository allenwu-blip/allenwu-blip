"""Is every picture on the profile page newer than the thing it shows?

    python3 tools/check_fresh.py

Each image in README.md is listed below with the files it was made from. For every source file it asks
GitHub (gh api) when that file last changed, and compares that with when the image last changed on this
repo's main branch, which is what visitors see. A source that moved on after the image was committed is a
FAIL: the page is showing an old version (11-30: the Sparkle GIF was the old cut while the repo had the new
film). An image that is not on main yet is a FAIL too, for the same reason. An image in README.md that has
no row here is a FAIL, so a new image cannot slip past the check.

Only `gh` is used, with whatever login it already has. Nothing is printed about tokens. Exit code 1 on any FAIL.
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = "allenwu-blip/allenwu-blip"
SELF = "made here by tools/build.py, nothing upstream"
AUTO = "rebuilt daily by .github/workflows/activity.yml"

# image -> list of (repo, path) it shows, or a reason it has no upstream source
SOURCES = {
    "assets/hero.svg": SELF,
    "assets/terminal.svg": SELF,
    "assets/h-tools.svg": SELF,
    "assets/h-now.svg": SELF,
    "assets/h-build.svg": SELF,
    "assets/h-stack.svg": SELF,
    "assets/h-activity.svg": SELF,
    "assets/stack.svg": SELF,
    "assets/footer.svg": SELF,
    "profile-3d-contrib/profile-night-rainbow.svg": AUTO,
    "profile-3d-contrib/snake.svg": AUTO,
    # demo lines come from the README sample and the docs/demo.gif recording of the same run
    "assets/flag-vidsum.svg": [("allenwu-blip/vidsum", "README.md"), ("allenwu-blip/vidsum", "docs/demo.gif"),
                               ("allenwu-blip/vidsum", "vidsum/i18n.py")],
    # a real scan of the repo's own fixture; the output format lives in src/format.js
    "assets/flag-mcpaudit.svg": [("allenwu-blip/mcpaudit", "README.md"), ("allenwu-blip/mcpaudit", "src/format.js"),
                                 ("allenwu-blip/mcpaudit", "src/rules.js"), ("allenwu-blip/mcpaudit", "test/fixtures/vulnerable-server")],
    "assets/sparkle-story.gif": [("allenwu-blip/sparkle", "public/story/sparkle-story.mp4")],
    "assets/sparkle.svg": [("allenwu-blip/sparkle", "README.md")],
    "assets/card-slopguard.svg": [("allenwu-blip/slopguard", "README.md")],
    "assets/card-tokenstack.svg": [("allenwu-blip/tokenstack", "README.md")],
    "assets/card-embodied-data.svg": [("allenwu-blip/embodied-data", "README.md")],
    "assets/card-agenttoolbench-code.svg": [("allenwu-blip/agenttoolbench-code", "README.md")],
}


def gh(path):
    r = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    if r.returncode != 0:
        return None
    return json.loads(r.stdout)


def last_commit(repo, path):
    """(short sha, ISO time) of the last commit on the default branch that touched path, or None."""
    data = gh(f"repos/{repo}/commits?path={path}&per_page=1")
    if not data:
        return None
    c = data[0]
    return c["sha"][:7], c["commit"]["committer"]["date"]


def local_state(path):
    r = subprocess.run(["git", "-C", ROOT, "status", "--porcelain", "--", path], capture_output=True, text=True).stdout.strip()
    return {"": "", "M": "edited here, not pushed", "D": "deleted here", "??": "new here, not pushed"}.get(r[:2].strip(), r[:2])


def pin_check():
    """The mcpaudit demo was run at the commit mcpaudit's README pins. Has the README moved the pin?"""
    build = open(os.path.join(ROOT, "tools", "build.py"), encoding="utf-8").read()
    ours = re.search(r'MCPAUDIT_PIN = "([0-9a-f]{40})"', build)
    readme = gh("repos/allenwu-blip/mcpaudit/readme")
    if not (ours and readme):
        return "FAIL", "could not read the pin"
    import base64
    text = base64.b64decode(readme["content"]).decode("utf-8", "replace")
    theirs = re.search(r"allenwu-blip/mcpaudit#([0-9a-f]{40})", text)
    if not theirs:
        return "FAIL", "mcpaudit README no longer shows a pinned npx command"
    if theirs.group(1) != ours.group(1):
        return "FAIL", f"README pins {theirs.group(1)[:7]}, the demo was run at {ours.group(1)[:7]}"
    return "ok", f"demo run at {ours.group(1)[:7]}, the commit mcpaudit's README pins"


def main():
    readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
    shown = sorted(set(re.findall(r'<img src="([^"]+)"', readme)))
    rows, fails = [], 0
    for img in shown:
        src = SOURCES.get(img)
        if src is None:
            rows.append(("FAIL", img, "no source listed in tools/check_fresh.py", "", "", ""))
            fails += 1
            continue
        note = local_state(img)
        if isinstance(src, str):
            rows.append(("skip", img, src, "", "", note))
            continue
        pub = last_commit(PAGE, img)
        for repo, path in src:
            s = last_commit(repo, path)
            label = f"{repo.split('/')[1]}:{path}"
            if s is None:
                rows.append(("FAIL", img, label, "not found", pub[1][:16] if pub else "-", "source path or repo not readable"))
                fails += 1
            elif pub is None:
                rows.append(("FAIL", img, label, s[1][:16], "not on main", note or "never committed"))
                fails += 1
            elif s[1] > pub[1]:
                rows.append(("FAIL", img, label, s[1][:16], pub[1][:16], ("source is newer; " + note).strip("; ")))
                fails += 1
            else:
                rows.append(("ok", img, label, s[1][:16], pub[1][:16], note))
    st, msg = pin_check()
    rows.append((st, "assets/flag-mcpaudit.svg", "mcpaudit README pin", "", "", msg))
    fails += st == "FAIL"

    print(f"{'':5} {'image':38} {'source':48} {'source changed':17} {'image on main':17} note")
    for r in rows:
        print(f"{r[0]:5} {r[1]:38} {r[2]:48} {r[3]:17} {r[4]:17} {r[5]}")
    print(f"\n{fails} FAIL, {sum(r[0] == 'ok' for r in rows)} ok, {sum(r[0] == 'skip' for r in rows)} skipped (no upstream). Times are UTC.")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
