"""Builds one self-contained HTML deck from deck/src (no internet needed).

    python deck/build_deck.py          writes deck/voice-agent-lying.html

Keys: arrows, space or click to move. N shows speaker notes. F is fullscreen.
The mouse cursor hides after 1.5 s without movement and on any key press.
"""
import base64
import json
import pathlib
import re

HERE = pathlib.Path(__file__).parent
SRC, FONTS = HERE / "src", HERE / "fonts"


ASSETS = HERE / "assets"
# Images the Slides version serves from /_blob/<id>. Offline, we embed them.
BLOBS = {
    "/_blob/6cf61e0d1d8dcacb9d7255cba5a7357f": ("photo.jpg", "image/jpeg"),
    "/_blob/a5c78827c821aa4f66d31cde13afde89": ("qr-linkedin.png", "image/png"),
}


def inline_images(html):
    for url, (name, mime) in BLOBS.items():
        data = base64.b64encode((ASSETS / name).read_bytes()).decode()
        html = html.replace(url, f"data:{mime};base64,{data}")
    return html


def font_face(family, file, weight):
    data = base64.b64encode((FONTS / file).read_bytes()).decode()
    return (f"@font-face{{font-family:'{family}';font-style:normal;font-weight:{weight};"
            f"src:url(data:font/woff2;base64,{data}) format('woff2')}}")


index = json.loads((SRC / "deck.json").read_text())
slides = []
for n, sid in enumerate(index["order"], 1):
    html = (SRC / "slides" / f"{sid}.html").read_text().strip()
    html = inline_images(html)
    html = html.replace("<section ", f'<section data-n="{n}" ', 1)
    html = html.replace('class="ex"', f'class="ex" data-n="{n}"')
    slides.append(html)

fonts = "\n".join([
    font_face("Inter", "inter-latin-wght-normal.woff2", "100 900"),
    font_face("Oswald", "oswald-latin-500-normal.woff2", 500),
    font_face("Oswald", "oswald-latin-600-normal.woff2", 600),
    font_face("Oswald", "oswald-latin-700-normal.woff2", 700),
    font_face("Courier Prime", "courier-prime-latin-400-normal.woff2", 400),
    font_face("Courier Prime", "courier-prime-latin-700-normal.woff2", 700),
])

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%(title)s</title>
<style>
%(fonts)s
html, body { margin: 0; height: 100%%; background: #0B0A0E; overflow: hidden; }
#stage p, #stage h1, #stage h2, #stage h3, #stage ol, #stage ul, #stage pre { margin: 0; }
#stage *, #stage *::before, #stage *::after { box-sizing: border-box; }
body.hide-cursor, body.hide-cursor * { cursor: none !important; }
#stage { background: #121116; position: absolute; left: 50%%; top: 50%%; width: 1920px; height: 1080px; transform-origin: center center; overflow: hidden; }
%(css)s
#stage section { position: absolute; left: 0; top: 0; width: 1920px; height: 1080px; overflow: hidden; }
#stage section:not(.active) { display: none; }
#stage .ftr .ex::before { content: "EXHIBIT " attr(data-n); }
#stage section aside { display: none; }
#notes { position: fixed; left: 0; right: 0; bottom: 0; display: none; max-height: 38vh; overflow: auto; padding: 16px 28px 22px; background: rgba(0,0,0,.88); color: #F5F5EE; font: 20px/1.45 Inter, sans-serif; z-index: 5; }
@media print {
  @page { size: 1920px 1080px; margin: 0; }
  html, body { overflow: visible; height: auto; background: none; }
  #stage { position: static; transform: none !important; height: auto; overflow: visible; }
  #stage section { display: flex !important; position: relative; break-after: page; }
  #notes { display: none !important; }
}
</style>
</head>
<body>
<div id="stage">
%(slides)s
</div>
<div id="notes"></div>
<script>
(function () {
  var stage = document.getElementById('stage'), notes = document.getElementById('notes');
  var slides = Array.prototype.slice.call(stage.querySelectorAll('section')), i = 0, timer;
  function fit() {
    var s = Math.min(innerWidth / 1920, innerHeight / 1080);
    stage.style.transform = 'translate(-50%%,-50%%) scale(' + s + ')';
  }
  function show(n) {
    i = Math.max(0, Math.min(slides.length - 1, n));
    slides.forEach(function (s, k) { s.classList.toggle('active', k === i); });
    var a = slides[i].querySelector('aside');
    notes.textContent = a ? a.textContent : '';
    try { history.replaceState(null, '', '#' + (i + 1)); } catch (e) {}
  }
  function hideCursor() { document.body.classList.add('hide-cursor'); }
  function wake() {
    document.body.classList.remove('hide-cursor');
    clearTimeout(timer); timer = setTimeout(hideCursor, 1500);
  }
  addEventListener('resize', fit);
  addEventListener('mousemove', wake);
  addEventListener('keydown', function (e) {
    hideCursor();
    var k = e.key;
    if (['ArrowRight', 'PageDown', ' ', 'Enter'].indexOf(k) > -1) { e.preventDefault(); show(i + 1); }
    else if (['ArrowLeft', 'PageUp', 'Backspace'].indexOf(k) > -1) { e.preventDefault(); show(i - 1); }
    else if (k === 'Home') show(0);
    else if (k === 'End') show(slides.length - 1);
    else if (k === 'n' || k === 'N') notes.style.display = notes.style.display === 'block' ? 'none' : 'block';
    else if (k === 'f' || k === 'F') {
      if (document.fullscreenElement) document.exitFullscreen();
      else document.documentElement.requestFullscreen && document.documentElement.requestFullscreen();
    }
  });
  addEventListener('click', function (e) { show(e.clientX < innerWidth / 3 ? i - 1 : i + 1); });
  var x0 = null;
  addEventListener('touchstart', function (e) { x0 = e.touches[0].clientX; });
  addEventListener('touchend', function (e) {
    if (x0 === null) return;
    var dx = e.changedTouches[0].clientX - x0; x0 = null;
    if (Math.abs(dx) > 40) show(i + (dx < 0 ? 1 : -1));
  });
  addEventListener('hashchange', function () { show((parseInt(location.hash.slice(1), 10) || 1) - 1); });
  fit(); show((parseInt(location.hash.slice(1), 10) || 1) - 1); wake();
})();
</script>
</body>
</html>
"""

out = HERE / "voice-agent-lying.html"
out.write_text(PAGE % {"title": index["title"], "fonts": fonts,
                       "css": (SRC / "deck.css").read_text(), "slides": "\n".join(slides)})
print(f"wrote {out} ({out.stat().st_size // 1024} KB, {len(slides)} slides)")
