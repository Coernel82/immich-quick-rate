#!/usr/bin/env python3
"""End-to-end check in demo mode with Playwright (chromium, headless) + README screenshots.

Usage:  py -3.12 tools/e2e_demo.py [--shots docs]
Needs:  pip install playwright && playwright install chromium   (development only; the app itself has no dependencies)
"""
import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def until(page, expr, timeout=10.0):
    """Poll a JS expression until truthy. (page.wait_for_function evaluates strings, which the app's CSP forbids.)"""
    end = time.time() + timeout
    while time.time() < end:
        if page.evaluate("() => !!(" + expr + ")"):
            return
        time.sleep(0.1)
    raise AssertionError("timeout waiting for: " + expr)


def open_section(page, sec):
    """Open a collapsible filter section with a click on its heading (if it is closed)."""
    if not page.evaluate("(id) => document.getElementById(id).open", sec):
        page.click("#" + sec + " > summary")


def set_status(page, *values):
    """Choose the rating in the filter panel's dropdown: 'unrated', 'all' or ticks of '1'-'5' / 'rejected' (revision)."""
    if not page.evaluate("() => document.getElementById('fStatusDd').open"):
        page.click("#fStatusDd > summary")
    for v in values:
        page.click(f"#fStatusMenu input[value='{v}']")
    page.click("#fStatusDd > summary")


def start_server(tag, extra_env=None):
    port = free_port()
    tmp = os.path.join(ROOT, "temp", "e2e-data-" + tag)
    shutil.rmtree(tmp, ignore_errors=True)
    env = dict(os.environ, DATA_DIR=tmp, PORT=str(port), HOST="127.0.0.1", **(extra_env or {}))
    env.pop("BASE_PATH", None)
    log = open(os.path.join(ROOT, "temp", "e2e-server-" + tag + ".log"), "w", encoding="utf-8")    # a file, not a pipe: nobody would drain a pipe
    proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py"), "--demo"], env=env, stdout=log, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            urllib.request.urlopen(url + "/healthz", timeout=1)
            break
        except OSError:
            time.sleep(0.2)
    return proc, url, log


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", default=os.path.join(ROOT, "docs"))
    ap.add_argument("--lang", default="en")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright

    port = free_port()
    tmp = os.path.join(ROOT, "temp", "e2e-data")
    shutil.rmtree(tmp, ignore_errors=True)
    env = dict(os.environ, DATA_DIR=tmp, PORT=str(port), HOST="127.0.0.1")
    env.pop("BASE_PATH", None)
    log_path = os.path.join(ROOT, "temp", "e2e-server.log")     # a file, not a pipe: nobody would drain a pipe
    log_file = open(log_path, "w", encoding="utf-8")
    srv = subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py"), "--demo"], env=env,
                           stdout=log_file, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(url + "/healthz", timeout=1)
                break
            except OSError:
                time.sleep(0.2)
        os.makedirs(a.shots, exist_ok=True)
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1440, "height": 860}, locale=a.lang, color_scheme="dark")
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

            # --- login page: key guide, demo keys, wrong key, missing permissions
            # QR scan of the key: the browser's BarcodeDetector is replaced by a stub that "reads" demo-alex from a chosen image
            page.add_init_script("window.BarcodeDetector = class { async detect() { return [{rawValue: 'demo-alex'}]; } };")
            page.goto(url + "/")
            assert page.url.endswith("/login"), page.url
            page.set_viewport_size({"width": 1100, "height": 900})
            assert page.locator("#hint").count() == 0
            assert page.locator("#howto li").count() >= 6 and page.locator("#howto code").count() == 10     # the steps and the ten permissions
            assert page.get_attribute("#key", "autocomplete") == "off" and page.get_attribute("#key", "spellcheck") == "false"
            assert page.locator("#howto a").count() == 0                       # IMMICH_PUBLIC_URL is not set in demo mode: no link
            assert page.locator("#demoBox button").count() == 2
            assert page.locator("#howto .opt").count() == 2 and page.is_checked("#narrow")       # the two ways to give the key its rights; reducing is ticked
            page.click("#scanKey")
            page.set_input_files(".qrbox input[type=file]", os.path.join(ROOT, "immich_quick_rate", "static", "favicon-32.png"))
            until(page, "document.getElementById('key').value === 'demo-alex'")
            assert page.locator(".qrbox").count() == 0 and "Key read" in page.inner_text("#msg")
            page.fill("#key", "")
            page.evaluate("() => { document.getElementById('msg').textContent = '' }")        # no leftover note in the screenshots
            page.screenshot(path=os.path.join(a.shots, "login.png"))
            page.fill("#key", "not-a-real-key")
            page.click("button[type=submit]")
            until(page, "document.getElementById('msg').textContent.length > 0")
            print("wrong key message:", page.inner_text("#msg"))
            assert "not-a-real-key" not in page.content()
            page.fill("#key", "demo-limited")
            page.click("button[type=submit]")
            until(page, "document.getElementById('msg').textContent.includes('folder.read')")
            print("missing rights message:", page.inner_text("#msg"))
            page.click("#demoBox button >> nth=0")                              # fills in the first demo key
            assert page.input_value("#key") == "demo-alex"
            page.click("#toggleKey")
            assert page.get_attribute("#key", "type") == "text"
            page.click("button[type=submit]")
            page.wait_for_url(url + "/")
            errors.clear()          # the 401 / 403 answers above are expected
            page.set_viewport_size({"width": 1440, "height": 860})
            page.wait_for_selector("#dname:not(:empty)")
            assert page.is_hidden("#btnUsers")                                  # one account: no people selector yet
            cookies = [c for c in ctx.cookies() if c["name"].endswith("session")]
            assert cookies and cookies[0]["httpOnly"] and "demo-alex" not in cookies[0]["value"], cookies

            # --- add another account: wrong key, the same account twice, then Sam
            page.click("#btnMenu")
            page.click("#btnAddAccount")
            page.wait_for_selector("#addAcct.show")
            page.fill("#addKey", "wrong-wrong-key")
            page.click("#addForm button[type=submit]")
            until(page, "document.getElementById('addMsg').textContent.length > 0")
            print("add: wrong key:", page.inner_text("#addMsg"))
            page.fill("#addKey", "demo-alex")
            page.click("#addForm button[type=submit]")
            until(page, "document.getElementById('addMsg').textContent.includes('Alex')")
            print("add: twice:", page.inner_text("#addMsg"))
            page.fill("#addKey", "demo-limited")
            page.click("#addForm button[type=submit]")
            until(page, "document.getElementById('addMsg').textContent.includes('asset.view') === false && document.getElementById('addMsg').textContent.includes('folder.read')")
            page.screenshot(path=os.path.join(a.shots, "add-account.png"))
            page.fill("#addKey", "demo-sam")
            page.click("#addForm button[type=submit]")
            until(page, "!document.getElementById('addAcct').classList.contains('show')")
            until(page, "document.getElementById('btnUsers') && !document.getElementById('btnUsers').hidden")
            page.wait_for_selector("#dname:not(:empty)")
            errors.clear()          # 401 / 409 / 403 of the rejected keys above are expected

            # --- main view (state: first folder with unrated images)
            page.wait_for_selector("#dname:not(:empty)")
            until(page, "document.getElementById('image').complete && document.getElementById('image').naturalWidth > 0")
            first = page.inner_text("#dname")
            pos1 = page.inner_text("#pos")
            print("start:", page.inner_text("#path"), "|", pos1)
            page.screenshot(path=os.path.join(a.shots, "screenshot-desktop.png"))

            # --- rate with the keyboard -> next unrated image; badge shows the stars
            page.keyboard.press("4")
            until(page, "document.getElementById('pos').textContent.trim().startsWith('2 /')")
            page.keyboard.press("ArrowLeft")
            until(page, "document.getElementById('badge').textContent.trim().length > 0 && !document.getElementById('badge').classList.contains('unrated')")
            assert page.inner_text("#badge").startswith("\u2605" * 4), page.inner_text("#badge")
            # wait until the save went through (no error banner, progress updated)
            time.sleep(0.8)
            assert page.is_hidden("#banner")
            # --- undo restores 'unrated'
            page.keyboard.press("u")
            until(page, "document.getElementById('badge').classList.contains('unrated')")
            print("undo ok:", page.inner_text("#badge"))
            # --- rate with a click on a star button, rate + remove with 0
            page.click(".star[data-r='5']")
            time.sleep(0.5)
            page.keyboard.press("ArrowLeft")
            page.keyboard.press("0")
            until(page, "document.getElementById('badge').classList.contains('unrated')")

            # --- keyboard overlay (?), theme toggle, Space = skip
            page.keyboard.press("?")
            page.wait_for_selector("#help.show")
            assert page.locator("#helpBox dt").count() >= 10 and "Space" in page.inner_text("#helpBox")
            page.screenshot(path=os.path.join(a.shots, "screenshot-shortcuts.png"))
            page.keyboard.press("Escape")
            until(page, "!document.getElementById('help').classList.contains('show')")

            assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark"
            page.click("#btnMenu")
            page.click("#themeSeg [data-set-theme=light]")
            until(page, "document.documentElement.getAttribute('data-theme') === 'light'")
            bg_light = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
            page.screenshot(path=os.path.join(a.shots, "screenshot-desktop-light.png"))
            page.click("#themeSeg [data-set-theme=dark]")
            until(page, "document.documentElement.getAttribute('data-theme') === 'dark'")
            assert bg_light != page.evaluate("() => getComputedStyle(document.body).backgroundColor")
            page.keyboard.press("Escape")
            page.reload()                                              # the choice is stored in the browser
            page.wait_for_selector("#dname:not(:empty)")
            assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark"

            def current_id():
                return page.evaluate("() => document.getElementById('image').dataset.id")

            before_id = current_id()
            page.keyboard.press(" ")                                   # Space = Skip (no rating, no scrolling)
            until(page, "document.getElementById('image').dataset.id !== '" + before_id + "'")
            assert page.evaluate("() => window.scrollY") == 0
            page.click("#btnFilter")                                   # ... but not while a panel / field has the focus
            page.wait_for_selector("#filter.show")
            time.sleep(0.4)
            assert page.evaluate("() => { const b = document.getElementById('filterBody'); return b.scrollHeight <= b.clientHeight + 1; }"), \
                "the filter panel (default sections) must fit at 1440x860 without scrolling"
            open_section(page, "secMore")
            page.click("#fName")
            before_id = current_id()
            page.keyboard.type("a b")
            time.sleep(0.3)
            assert page.input_value("#fName") == "a b" and current_id() == before_id, "Space must type in a field"
            page.fill("#fName", "")
            page.keyboard.press("Escape")
            until(page, "!document.getElementById('filter').classList.contains('show')")
            page.keyboard.press(" ")                                   # panel closed again: Space skips again
            until(page, "document.getElementById('image').dataset.id !== '" + before_id + "'")
            time.sleep(0.6)                                            # the closing filter panel still slides: wait until the layout has settled
            page.screenshot(path=os.path.join(a.shots, "screenshot-desktop.png"))

            # --- folder search
            page.keyboard.press("o")
            page.wait_for_selector("#finder.show")
            page.fill("#search", "wedding")
            until(page, "document.querySelectorAll('#results li[data-k]').length === 1")
            page.screenshot(path=os.path.join(a.shots, "screenshot-folders.png"))
            page.keyboard.press("Enter")
            until(page, "document.getElementById('path').textContent.toLowerCase().includes('wedding')")
            print("jumped to:", page.inner_text("#path"))

            # --- neighbours also in a folder with a single photo: they come from the previous / next folder
            page.keyboard.press("o")
            page.wait_for_selector("#finder.show")
            page.fill("#search", "single shot")
            until(page, "document.querySelectorAll('#results li[data-k]').length === 1")
            page.keyboard.press("Enter")
            until(page, "document.getElementById('path').textContent.includes('Single shot')")
            until(page, "document.querySelectorAll('#left .th.other').length >= 1 && document.querySelectorAll('#right .th.other').length >= 1")
            assert page.is_visible("#left .th.other >> nth=0") and page.is_visible("#right .th.other >> nth=0")
            until(page, "[...document.querySelectorAll('.th.other img')].every(i => i.complete && i.naturalWidth > 0)")
            print("neighbours in a single-photo folder:", page.locator("#left .th.other").count(), "+", page.locator("#right .th.other").count())
            assert page.get_attribute("#left .th:last-child", "data-d") == "-1" and page.get_attribute("#right .th:first-child", "data-d") == "1"   # -1 / +1 next to the photo
            n_wide = page.locator("#left .th").count()
            page.set_viewport_size({"width": 1920, "height": 1080})            # more room: more thumbnails, the context is asked for again
            until(page, "document.querySelectorAll('#left .th:not(.empty)').length > " + str(n_wide))
            until(page, "[...document.querySelectorAll('.th img')].every(i => i.complete && i.naturalWidth > 0)")
            page.set_viewport_size({"width": 1440, "height": 860})
            until(page, "document.querySelectorAll('#left .th').length === " + str(n_wide))
            page.screenshot(path=os.path.join(a.shots, "screenshot-neighbours.png"))
            page.click("#right .th.other >> nth=0")                    # a click opens that photo's folder
            until(page, "!document.getElementById('path').textContent.includes('Single shot')")


            # --- compare mode: City break has a burst of 4 photos (0-7 s apart), a single one and a burst of 3
            page.keyboard.press("o")
            page.wait_for_selector("#finder.show")
            page.fill("#search", "city break")
            until(page, "document.querySelectorAll('#results li[data-k]').length === 1")
            page.keyboard.press("Enter")
            until(page, "document.getElementById('path').textContent.includes('City break') && !S.locked")
            assert page.get_attribute("#btnCompare", "aria-pressed") == "false" and page.is_hidden("#cmp")
            page.keyboard.press("c")
            until(page, "document.getElementById('stage').classList.contains('cmp') && document.querySelectorAll('#cmpGrid .tile').length === 4")
            until(page, "[...document.querySelectorAll('#cmpGrid img')].every(i => i.complete && i.naturalWidth > 0)")
            head = page.inner_text("#cmpHead")
            print("compare:", head)
            assert "4 similar photos" in head and "\u00b115 min" in head, head
            assert page.get_attribute("#btnCompare", "aria-pressed") == "true" and page.evaluate("() => document.getElementById('btnCompare').classList.contains('on')")
            assert page.is_hidden("#middle") and page.is_hidden("#left") and page.is_hidden("#right") and page.is_visible("#stars")
            assert page.locator("#cmpGrid .tile.active").get_attribute("data-k") == "0" and page.locator("#cmpGrid .rmark").count() == 1
            sizes = page.evaluate("() => [...document.querySelectorAll('#cmpGrid .timg')].map(e => Math.round(e.getBoundingClientRect().width))")
            assert min(sizes) > 200 and max(sizes) - min(sizes) <= 2, sizes
            page.keyboard.press("ArrowRight")                          # arrows move the active tile
            assert page.locator("#cmpGrid .tile.active").get_attribute("data-k") == "1"
            page.click("#cmpGrid .tile >> nth=0")                      # a click activates a tile
            assert page.locator("#cmpGrid .tile.active").get_attribute("data-k") == "0"
            def tile_stars(k):          # lit stars of a tile (starsHtml always writes five; the dark ones sit in .off)
                return page.evaluate("(k) => { const st = document.querySelectorAll('#cmpGrid .tile')[k].querySelector('.st'); "
                                     "return st ? st.textContent.length - (st.querySelector('.off') ? st.querySelector('.off').textContent.length : 0) : 0; }", k)
            page.keyboard.press("4")                                   # rates the active tile and moves on to the next one
            until(page, "document.querySelector('#cmpGrid .tile.active').dataset.k === '1'")
            assert tile_stars(0) == 4
            page.keyboard.press("u")                                   # undo reverts the tile in place, the group stays
            until(page, "document.querySelector('#cmpGrid .tile.active').dataset.k === '0' && document.querySelectorAll('#cmpGrid .tcap .unr').length === 4")
            page.keyboard.press("5")
            until(page, "document.querySelector('#cmpGrid .tile.active').dataset.k === '1'")
            assert tile_stars(0) == 5
            time.sleep(0.5)
            page.screenshot(path=os.path.join(a.shots, "screenshot-compare.png"))
            page.keyboard.press("3")
            page.keyboard.press("3")
            until(page, "document.querySelector('#cmpGrid .tile.active').dataset.k === '3'")
            assert page.locator("#cmpGrid .tile.active").count() == 1 and page.inner_text("#pos").strip().startswith("1 /")
            page.keyboard.press("3")                                   # the last tile: the app leaves the group for the next photo (a single one)
            until(page, "document.querySelectorAll('#cmpGrid .tile').length === 3")         # photo 5 has no similar ones: skipped
            assert page.inner_text("#pos").strip().startswith("6 /"), page.inner_text("#pos")
            time.sleep(0.8)
            assert page.is_hidden("#banner")                           # all five ratings were saved
            page.keyboard.press("Escape")                              # Esc leaves the mode: the normal view with the photo again
            until(page, "!document.getElementById('stage').classList.contains('cmp')")
            assert page.is_visible("#middle") and page.get_attribute("#btnCompare", "aria-pressed") == "false"
            page.keyboard.press("c")                                   # on again: Space skips the whole group
            until(page, "document.getElementById('stage').classList.contains('cmp')")
            page.keyboard.press(" ")
            until(page, "document.querySelectorAll('#cmpGrid .tile').length === 3")
            assert page.inner_text("#pos").strip().startswith("1 /"), page.inner_text("#pos")      # the rest of the folder has no similar photos: the next folder
            page.click("#btnCompare")                                  # the button toggles, too
            until(page, "!document.getElementById('stage').classList.contains('cmp')")
            page.reload()                                              # the choice is remembered ...
            page.wait_for_selector("#dname:not(:empty)")
            assert page.get_attribute("#btnCompare", "aria-pressed") == "false"
            page.keyboard.press("c")
            page.reload()
            page.wait_for_selector("#cmpGrid .tile")
            assert page.get_attribute("#btnCompare", "aria-pressed") == "true"
            page.keyboard.press("c")                                   # ... and off again for the rest of the run
            until(page, "!document.getElementById('stage').classList.contains('cmp')")
            page.keyboard.press("o")                                   # back to the folder the next sections start from
            page.wait_for_selector("#finder.show")
            page.fill("#search", "ski trip")
            until(page, "document.querySelectorAll('#results li[data-k]').length === 1")
            page.keyboard.press("Enter")
            until(page, "document.getElementById('path').textContent.includes('Ski trip') && !S.locked")

            # --- filters: panel, shortcuts rest while it is open, chips, dimmed context, folder counts
            def pos_index():
                m = re.search(r"(\d+)", page.inner_text("#pos"))
                return int(m.group(1))

            def chips():
                return page.locator("#chips .chip > span").all_inner_texts()

            def apply_and_wait(expect_path=None):
                page.click("#fApply")
                until(page, "!document.getElementById('filter').classList.contains('show') && !document.getElementById('busy').classList.contains('show')", 20)
                time.sleep(0.4)

            assert page.is_visible("#btnFilter")
            before = page.inner_text("#badge")
            page.keyboard.press("f")
            page.wait_for_selector("#filter.show")
            until(page, "document.querySelectorAll('#dlMakes option').length >= 3 && document.querySelectorAll('#fsPeople .plist li[data-id]').length >= 3")
            page.keyboard.press("3")                       # rating shortcuts must rest while the panel is open
            page.keyboard.press("o")
            time.sleep(0.5)
            assert page.inner_text("#badge") == before and not page.locator("#finder.show").count(), "shortcut fired behind the panel"
            # a draft for the screenshot: several criteria, nothing applied yet
            page.click("#fsMedia label:has(input[value=both])")
            set_status(page, "all")
            page.click(".quick [data-q=gt10]")
            page.fill("#fDateFrom", "2019-01-01")
            open_section(page, "secCamera")
            page.fill("#fMake", "Canon")
            page.fill("#fCountry", "Italy")
            open_section(page, "secContent")
            page.click("#fsPeople .psearch")
            page.click("#fsPeople .plist li[data-id] >> nth=0")
            page.fill("#fsTags .psearch", "holi")
            page.screenshot(path=os.path.join(a.shots, "screenshot-filter.png"))
            page.keyboard.press("Escape")                  # closing discards the draft
            until(page, "!document.getElementById('filter').classList.contains('show')")
            assert page.is_hidden("#chips") and not chips()
            page.keyboard.press("3")                       # shortcuts work again (rates the current photo ...)
            until(page, "document.getElementById('badge').textContent.trim().length > 0")
            time.sleep(0.6)

            # videos larger than 100 MB, any rating
            page.click("#btnFilter")
            page.wait_for_selector("#filter.show")
            page.click("#fsMedia label:has(input[value=video])")
            set_status(page, "all")
            page.click(".quick [data-q=gt100]")
            until(page, "/\\d/.test(document.getElementById('fCount').textContent)")            # live hit count before applying
            print("live count:", page.inner_text("#fCount"))
            apply_and_wait()
            until(page, "document.querySelectorAll('#chips .chip').length >= 3")
            assert len(chips()) == 3, chips()
            until(page, "document.getElementById('vbadge').textContent.length > 0")
            print("video filter:", chips(), "|", page.inner_text("#path"), "|", page.inner_text("#pos"))
            assert "Ski trip" in page.inner_text("#path")
            assert page.locator("#left .th.dim, #right .th.dim").count() >= 2            # the neighbours stay, dimmed
            page.screenshot(path=os.path.join(a.shots, "screenshot-filtered.png"))
            page.keyboard.press("o")
            page.wait_for_selector("#finder.show")
            until(page, "document.querySelectorAll('#results li[data-k]').length === 2")   # only folders with hits ...
            assert page.locator("#results .cnt").count() == 2                                # ... with their number of hits
            page.keyboard.press("Escape")

            # remove one chip (the size): still videos, any size
            page.click("#chips .chip >> nth=2 >> .x")
            until(page, "document.querySelectorAll('#chips .chip').length === 2")
            # exactly 1 star (look at the 1-star photos again before deleting them)
            page.click("#btnFilter")
            page.wait_for_selector("#filter.show")
            page.click("#fsMedia label:has(input[value=photo])")
            set_status(page, "1", "rejected")                # revision: tick several ratings ...
            until(page, "/\\d/.test(document.getElementById('fCount').textContent)")
            assert "1" in page.inner_text("#fStatusText") and page.locator("#fStatusMenu input:checked").count() == 2
            page.click("#fStatusDd > summary")
            page.screenshot(path=os.path.join(ROOT, "temp", "e2e-revision.png"))
            page.keyboard.press("Escape")                     # Esc closes the dropdown first, the panel stays
            assert page.locator("#filter.show").count() == 1 and not page.evaluate("() => document.getElementById('fStatusDd').open")
            set_status(page, "rejected")                      # ... and untick one again: exactly 1 star
            assert page.locator("#fStatusMenu input:checked").count() == 1
            apply_and_wait()
            until(page, "document.getElementById('chips').textContent.includes('1')")
            until(page, "document.getElementById('badge').textContent.trim().startsWith('\u2605')")
            print("1 star:", page.inner_text("#path"), "|", page.inner_text("#progNums"))
            assert page.locator("#chips .chip").count() == 1
            # arrows only visit matching photos: favourites of any rating
            page.click("#btnFilter")
            page.wait_for_selector("#filter.show")
            page.click("#fReset")
            set_status(page, "all")
            open_section(page, "secMore")
            page.check("#fFavorite")
            apply_and_wait()
            until(page, "document.getElementById('chips').textContent.length > 0")
            first = pos_index()
            page.keyboard.press("ArrowRight")
            time.sleep(0.3)
            second = pos_index()
            print("favourites: image", first, "->", second)
            assert second - first > 1, (first, second)
            # filters survive a reload (stored on the server)
            page.reload()
            page.wait_for_selector("#chips:not([hidden])")
            assert len(chips()) == 2, chips()
            # reset everything with the chip row
            page.click("#chipsReset")
            until(page, "document.getElementById('chips').hidden")
            until(page, "document.getElementById('dname').textContent.length > 0")
            assert page.is_visible("#btnFilter") and page.is_hidden("#filterCount")

            # --- video: choose videos, the play button starts the playback (never by itself)
            page.click("#btnFilter")
            page.wait_for_selector("#filter.show")
            page.click("#fsMedia label:has(input[value=video])")
            set_status(page, "all")
            apply_and_wait()
            until(page, "document.getElementById('vbadge').textContent.length > 0")
            ranges = []
            page.on("response", lambda r: ranges.append((r.status, r.headers.get("content-range"))) if "/api/video/" in r.url else None)
            assert page.is_visible("#playBtn") and page.is_hidden("#player") and not page.evaluate("() => !!document.getElementById('player').getAttribute('src')")
            page.click("#playBtn")
            until(page, "!document.getElementById('player').paused && document.getElementById('player').currentTime > 0.3", 15)
            assert any(st == 206 for st, _ in ranges), ranges
            page.screenshot(path=os.path.join(a.shots, "screenshot-video.png"))
            page.keyboard.press("k")                                   # K = pause / play
            until(page, "document.getElementById('player').paused")
            page.keyboard.press("k")
            until(page, "!document.getElementById('player').paused")
            t0 = page.evaluate("() => document.getElementById('player').currentTime")
            page.keyboard.press("l")                                   # L = 10 s forward (the demo clip is shorter: it ends)
            time.sleep(0.4)
            assert page.evaluate("() => document.getElementById('player').currentTime") >= t0
            page.click("#player", position={"x": 200, "y": 150})        # a click on the video toggles play; the player has the focus now ...
            time.sleep(0.7)
            page.click("#player", position={"x": 200, "y": 150})        # (two separate clicks: not a double click = no full screen)
            before_id = current_id()
            page.keyboard.press(" ")                                   # ... and Space still means "skip" and stops the video
            until(page, "document.getElementById('image').dataset.id !== '" + before_id + "'", 15)
            assert page.evaluate("() => !document.getElementById('player').getAttribute('src') && document.getElementById('player').hidden")
            print("video: played, Range answered with 206, K/L/Space ok")
            page.keyboard.press("c")                                   # compare mode on a video: the normal view, the mode stays on
            until(page, "document.getElementById('btnCompare').getAttribute('aria-pressed') === 'true'")
            assert not page.evaluate("() => document.getElementById('stage').classList.contains('cmp')") and page.is_visible("#middle")
            assert page.inner_text("#vbadge") != ""
            page.keyboard.press("c")
            until(page, "document.getElementById('btnCompare').getAttribute('aria-pressed') === 'false'")
            page.click("#chipsReset")
            until(page, "document.getElementById('chips').hidden")

            # --- phone
            m = browser.new_context(viewport={"width": 390, "height": 800}, device_scale_factor=2, has_touch=True, is_mobile=True,
                                    locale=a.lang, color_scheme="dark", storage_state=ctx.storage_state())
            mp = m.new_page()
            mp.on("pageerror", lambda e: errors.append(str(e)))
            mp.goto(url + "/")
            mp.wait_for_selector("#dname:not(:empty)")
            until(mp, "document.getElementById('image').complete && document.getElementById('image').naturalWidth > 0")
            assert mp.locator("#left .th").count() == 3 and mp.locator("#right .th").count() == 3
            # the gap between -1 and +1 marks the place of the photo on the screen (desktop: no marker, the photo stands between the grids)
            assert mp.evaluate("() => { const r = id => document.getElementById(id).getBoundingClientRect(), h = r('here');"
                               " return h.width > 0 && r('left').right <= h.left + 0.5 && h.right <= r('right').left + 0.5; }")
            assert page.evaluate("() => getComputedStyle(document.getElementById('here')).display") == "none"
            mp.screenshot(path=os.path.join(a.shots, "screenshot-mobile.png"))

            # --- Immich's size can be wrong: the loaded picture corrects the layout once, and the correction is remembered
            def mid_width(pg_):
                until(pg_, "document.getElementById('image').complete && document.getElementById('image').naturalWidth > 0")
                time.sleep(0.5)
                return pg_.evaluate("() => document.getElementById('middle').getBoundingClientRect().width")
            good = browser.new_context(viewport={"width": 1440, "height": 860}, locale=a.lang, color_scheme="dark", storage_state=ctx.storage_state())
            gp = good.new_page()
            gp.goto(url + "/")
            gp.wait_for_selector("#dname:not(:empty)")
            expected = mid_width(gp)
            bad = browser.new_context(viewport={"width": 1440, "height": 860}, locale=a.lang, color_scheme="dark", storage_state=ctx.storage_state())
            bp = bad.new_page()

            def wrong_ar(route):                                           # deliberately wrong: every shape turned by a quarter
                r = route.fetch()
                data = r.json()
                for im in data.get("images", []):
                    if im.get("ar"):
                        im["ar"] = round(1 / im["ar"], 4)
                route.fulfill(response=r, body=json.dumps(data))
            bp.route("**/api/images*", wrong_ar)
            bp.goto(url + "/")
            bp.wait_for_selector("#dname:not(:empty)")
            assert abs(mid_width(bp) - expected) < 3, ("not corrected", mid_width(bp), expected)
            bp.keyboard.press("ArrowRight")
            until(bp, "document.getElementById('image').complete")
            mid_width(bp)
            bp.keyboard.press("ArrowLeft")                                 # back at the corrected photo: no flip-flop
            assert abs(mid_width(bp) - expected) < 3
            good.close()
            bad.close()

            # --- the filter panel on the phone
            mp.click("#btnFilter")
            mp.wait_for_selector("#filter.show")
            until(mp, "document.querySelectorAll('#dlMakes option').length >= 3")
            assert mp.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"), "horizontal overflow"
            mp.screenshot(path=os.path.join(a.shots, "screenshot-filter-mobile.png"))
            mp.keyboard.press("Escape")

            # --- users dropdown: deselect one user -> folders change
            page.click("#btnUsers")
            assert page.locator("#usersMenu input").count() == 2 and page.locator("#usersMenu button[data-rm]").count() == 2
            page.uncheck("#usersMenu input >> nth=0")
            page.screenshot(path=os.path.join(a.shots, "screenshot-users.png"))
            page.keyboard.press("Escape")
            until(page, "document.getElementById('path').textContent.includes('Ski trip')")
            print("after selecting only Sam:", page.inner_text("#path"))

            # --- owner filter in the filter panel (the same choice as the users menu): a chip shows it, the panel can change it
            assert "Owner:" in page.inner_text("#chips"), page.inner_text("#chips")
            page.click("#btnFilter")
            page.wait_for_selector("#filter.show")
            assert page.is_visible("#fsOwners") and page.locator("#fOwners input").count() == 2 and page.locator("#fOwners input:checked").count() == 1
            page.check("#fOwners input >> nth=0")
            page.click("#fApply")
            until(page, "!document.getElementById('filter').classList.contains('show') && !document.getElementById('busy').classList.contains('show')")
            until(page, "!document.getElementById('chips').textContent.includes('Owner:')")
            assert page.locator("#usersMenu input:checked").count() == 2
            page.click("#btnFilter")
            page.wait_for_selector("#filter.show")
            page.uncheck("#fOwners input >> nth=1")
            page.click("#fApply")
            until(page, "document.getElementById('chips').textContent.includes('Owner:')")
            page.click("#chips .x")                                    # removing the chip selects everybody again
            until(page, "!document.getElementById('chips').textContent.includes('Owner:')")
            assert page.locator("#usersMenu input:checked").count() == 2

            assert not errors, errors        # no JS errors, no CSP violations
            # --- remove an account: Sam goes, only Alex is left (and the key of Sam is gone from the session)
            page.click("#btnUsers")
            page.click("#usersMenu button[data-rm] >> nth=1")
            until(page, "document.getElementById('btnUsers').hidden")
            page.wait_for_selector("#dname:not(:empty)")
            sessions = open(os.path.join(tmp, "sessions.json"), encoding="utf-8").read()
            assert "demo-sam" not in sessions and "demo-alex" in sessions

            # --- sign out: the session (and its key) is deleted on the server
            page.click("#btnMenu")
            page.click("#btnLogout")
            page.wait_for_url(url + "/login")
            page.goto(url + "/")
            assert page.url.endswith("/login")
            assert "demo-alex" not in open(os.path.join(tmp, "sessions.json"), encoding="utf-8").read()

            # --- too many failed attempts -> a message with the waiting time (own server: the brake is per client)
            srv2, url2, log2 = start_server("brake")
            try:
                lp = browser.new_context(viewport={"width": 900, "height": 700}, locale=a.lang, color_scheme="dark").new_page()
                lp.goto(url2 + "/login")
                for _ in range(5):
                    lp.fill("#key", "wrong-wrong-key")
                    lp.click("button[type=submit]")
                    time.sleep(0.2)
                lp.fill("#key", "demo-alex")                                   # even the right key waits: nothing is asked of Immich
                lp.click("button[type=submit]")
                until(lp, "/\\d/.test(document.getElementById('msg').textContent)")
                print("too many attempts message:", lp.inner_text("#msg"))
                lp.close()
            finally:
                srv2.terminate()
                log2.close()

            # --- screenshots of the login page for the review: demo, light / dark, desktop / phone
            temp_shots = os.path.join(ROOT, "temp")
            for scheme in ("light", "dark"):
                for name, vp, mobile in (("desktop", {"width": 1100, "height": 900}, False), ("phone", {"width": 390, "height": 844}, True)):
                    c = browser.new_context(viewport=vp, locale=a.lang, color_scheme=scheme, device_scale_factor=2 if mobile else 1,
                                            is_mobile=mobile, has_touch=mobile)
                    sp = c.new_page()
                    sp.goto(url + "/login")
                    assert sp.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1"), "horizontal overflow on " + name
                    sp.screenshot(path=os.path.join(temp_shots, f"login-{scheme}-{name}.png"), full_page=True)
                    c.close()
            browser.close()
        print("E2E OK")
        return 0
    finally:
        srv.terminate()
        try:
            srv.wait(5)
        except subprocess.TimeoutExpired:
            srv.kill()
        log_file.close()


if __name__ == "__main__":
    sys.exit(main())
