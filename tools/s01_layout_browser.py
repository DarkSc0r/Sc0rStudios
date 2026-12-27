"""Render the actual Studio CSS in a disposable Edge profile with a synthetic import form."""
import argparse
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory


FORM = """<!doctype html><meta charset=utf-8>
<link rel="stylesheet" href="studio.css">
<div class="shell"><aside class="sidebar"><nav aria-label="Studio sections">
<button class="active" aria-current="page">Dashboard</button><button>Import Stream</button>
</nav></aside><div class="workspace"><main id="content"><div class="grid two">
<div class="panel"><h2>Create episode</h2><div class="field"><label for="title">Episode title</label>
<input id="title" value="Fixture episode"></div><div class="form-actions">
<label class="check-row"><input id="new-music" type="checkbox"> Use music from my approved library</label>
<button class="primary">Create episode</button></div></div><div class="panel"><h2>Import finished files</h2>
<button class="primary">Choose files</button></div></div></main></div></div>"""

HARNESS = """<!doctype html><meta charset=utf-8>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; frame-src file:; script-src 'unsafe-inline'; style-src 'unsafe-inline'">
<pre id="result"></pre>
<script>
const sizes = [320,375,760,1024];
Promise.all(sizes.map(width => new Promise(resolve => {
  const frame = document.createElement('iframe');
  frame.width = width; frame.height = 950; frame.style.border = '0';
  frame.onload = () => {
    const doc = frame.contentDocument;
    const control = doc.querySelector('.form-actions button');
    const label = doc.querySelector('.form-actions label');
    const artist = doc.querySelector('#new-music');
    const usable = control.getBoundingClientRect();
    const bounds = label.getBoundingClientRect();
    artist.focus();
    const focus = doc.activeElement === artist;
    resolve({width, viewport:doc.documentElement.clientWidth,
      overflowing:doc.documentElement.scrollWidth > doc.documentElement.clientWidth,
      stacked:usable.top >= bounds.bottom, focus,
      direction:frame.contentWindow.getComputedStyle(control.parentElement).flexDirection,
      within:usable.left >= 0 && usable.right <= width, visible:usable.width > 0});
  };
  frame.src = 'form.html';
  document.body.append(frame);
}))).then(results => document.querySelector('#result').textContent = JSON.stringify(results));
</script>"""


class NavigationMarkup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_nav = False
        self.name = None
        self.current = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "nav" and values.get("id") == "nav":
            self.in_nav = True
            self.name = values.get("aria-label")
        if self.in_nav and tag == "button" and values.get("aria-current"):
            self.current.append((values.get("data-view"),values["aria-current"]))

    def handle_endtag(self, tag):
        if tag == "nav":
            self.in_nav = False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--edge",type=Path,required=True)
    args = parser.parse_args()
    web = Path(__file__).resolve().parents[1]/"web"
    markup = NavigationMarkup()
    markup.feed((web/"index.html").read_text(encoding="utf8"))
    if markup.name != "Studio sections" or markup.current != [("dashboard","page")]:
        raise SystemExit("Studio navigation has an invalid landmark name or initial current page")
    with TemporaryDirectory(prefix="studio-s01-layout-") as temp:
        base = Path(temp)
        css = web/"style.css"
        (base/"studio.css").write_bytes(css.read_bytes())
        (base/"form.html").write_text(FORM,encoding="utf8")
        (base/"harness.html").write_text(HARNESS,encoding="utf8")
        result = subprocess.run([str(args.edge.resolve()),"--headless=new","--disable-gpu","--no-first-run",
                                 "--disable-background-networking","--disable-component-update","--disable-sync",
                                 "--no-default-browser-check","--allow-file-access-from-files",
                                 "--host-resolver-rules=MAP * ~NOTFOUND",
                                 "--user-data-dir="+str(base/"profile"),"--virtual-time-budget=3000","--dump-dom",
                                 (base/"harness.html").as_uri()],capture_output=True,timeout=35,check=True)
        match = re.search(r'<pre id="result">(.*?)</pre>',result.stdout.decode("utf8"),re.DOTALL)
        if not match or not match.group(1):
            raise SystemExit("Browser did not return a usable fixture result")
        rows = json.loads(html.unescape(match.group(1)))
        print(json.dumps(rows,indent=2))
        if (len(rows) != 4 or any(row["overflowing"] or not row["visible"] or not row["within"]
                                 or not row["focus"] or row["viewport"] != row["width"]
                                 or row["direction"] != ("column" if row["width"] <= 760 else "row")
                                 or (row["width"] <= 760 and not row["stacked"]) for row in rows)):
            raise SystemExit("Import layout fixture failed")


if __name__ == "__main__":
    main()
