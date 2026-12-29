#!/usr/bin/env python3
"""Проверка сайта перед выкладкой и после неё.

1. Все внутренние ссылки, картинки, видео и якоря существуют.
2. Ни одна страница не шире экрана на 320, 360 и 390.
3. Название и переключатель языка в шапке не прижаты к краю и не наезжают друг на друга.

Запуск из корня сайта: python3 .github/scripts/check_site.py [--root ПАПКА]
"""
import argparse
import functools
import pathlib
import sys
import threading
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

HOSTS = {"slagrecovery.com", "www.slagrecovery.com"}
SKIP = ("test.html", "google", "yandex_")
SKIP_DIRS = ("qewkxignlyx1j034hbqyjgtu", "developer-demo", "water-ad-demo")
WIDTHS = (320, 360, 390)


class Refs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs, self.ids, self.redirect = [], set(), False

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if a.get("id"):
            self.ids.add(a["id"])
        if tag == "a" and a.get("name"):
            self.ids.add(a["name"])
        if tag == "meta" and a.get("http-equiv", "").lower() == "refresh":
            self.redirect = True
        for k in ("href", "src", "poster"):
            if a.get(k):
                self.refs.append(a[k])
        if a.get("srcset"):
            self.refs += [p.split()[0] for p in a["srcset"].split(",") if p.strip()]


def parse(path):
    p = Refs()
    p.feed(path.read_text(encoding="utf-8"))
    return p


def check_links(root, pages):
    errors, parsed = [], {f: parse(f) for f in pages}
    for page, doc in parsed.items():
        for ref in doc.refs:
            u = urlsplit(ref.strip())
            if u.scheme not in ("", "http", "https") or (u.netloc and u.netloc not in HOSTS):
                continue
            path = unquote(u.path)
            if u.netloc or path.startswith("/"):
                target = root / path.lstrip("/")
            elif path:
                target = page.parent / path
            else:
                target = page
            target = target.resolve()
            if target.is_dir():
                target = target / "index.html"
            if not target.is_file():
                errors.append(f"{page.relative_to(root)}: нет файла по ссылке {ref}")
            elif u.fragment and target in parsed and unquote(u.fragment) not in parsed[target].ids:
                errors.append(f"{page.relative_to(root)}: нет якоря {ref}")
    return errors, [f for f, d in parsed.items() if not d.redirect]


JS = """(w) => {
  const bad = [];
  const sw = document.documentElement.scrollWidth;
  const clipped = e => { for (let p = e.parentElement; p && p !== document.body; p = p.parentElement)
    if (getComputedStyle(p).overflowX !== 'visible') return true; return false; };
  for (const e of document.body.querySelectorAll('*')) {
    if (e.closest('.ticker,.intro,.veil,.cursor,.cursor-dot,.scroll-progress')) continue;
    const b = e.getBoundingClientRect();
    if (b.width && b.height && b.right > w + 1 && !clipped(e))
      bad.push(e.tagName.toLowerCase() + '.' + e.className + ' «' + e.textContent.trim().slice(0, 40) + '» до ' + Math.round(b.right));
  }
  const out = [];
  if (sw > w || bad.length) out.push('шире экрана: ' + Math.max(sw, w) + ' из ' + w + '; ' + bad.slice(0, 3).join('; '));
  const parts = [...document.querySelectorAll('header .brand > *, header .lang')].map(e => e.getBoundingClientRect());
  if (parts.length) {
    const lang = parts[parts.length - 1];
    if (parts.some(b => b.left < 12 || b.right > w - 12)) out.push('шапка прижата к краю экрана');
    if (parts.slice(0, -1).some(b => b.right > lang.left && b.left < lang.right && b.bottom > lang.top + 2 && b.top < lang.bottom - 2))
      out.push('название в шапке наезжает на переключатель языка');
  }
  return out;
}"""


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def check_widths(root, pages):
    from playwright.sync_api import sync_playwright

    srv = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(root)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}/"
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        for w in WIDTHS:
            ctx = browser.new_context(viewport={"width": w, "height": 800}, is_mobile=True,
                                      has_touch=True, reduced_motion="reduce")
            # счётчик и форма Google на ширину не влияют, а загрузку тормозят
            ctx.route(lambda url: "mc.yandex" in url or "docs.google" in url, lambda r: r.abort())
            page = ctx.new_page()
            for f in pages:
                rel = f.relative_to(root).as_posix()
                page.goto(base + rel, wait_until="load")
                page.evaluate("document.fonts.ready.then(() => 0)")
                errors += [f"{rel} @{w}: {e}" for e in page.evaluate(JS, w)]
            ctx.close()
        browser.close()
    srv.shutdown()
    return errors


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    root = pathlib.Path(ap.parse_args().root).resolve()
    pages = sorted(f for f in root.rglob("*.html")
                   if not f.name.startswith(SKIP) and f.relative_to(root).parts[0] not in SKIP_DIRS and not any(p.startswith(".") for p in f.relative_to(root).parts))
    errors, pages = check_links(root, pages)
    errors += check_widths(root, pages)
    for e in errors:
        print("::error::" + e)
    print(f"Страниц: {len(pages)}, ширины {WIDTHS}, ошибок: {len(errors)}")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
