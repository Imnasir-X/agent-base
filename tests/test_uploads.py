"""Putting the person's file into a page, and keeping a file a page gives: on real pages, in Chromium."""
import io
from types import SimpleNamespace

import pytest

import areas
import attachments
import browser_tabs
import config
import done_gate
import downloads
import episode as episodes
import once
import runtime
import safety
import scope
import uploads
from action_schema import validate_all
from actions import Action
from approver import is_risky
from events import EventLog
from perception import observe
from settings import Settings
from state import TaskState
from test_form_batch import browser  # noqa: F401  (fixture)

HOST = "http://form.test"
FIELD = """<form method=post action=/sent onsubmit="document.title='sent:'+f.files[0].name;return false">
<label for=f>Your CV</label><input id=f name=f type=file accept=".pdf,.docx,text/*"><button>Send application</button></form>"""
HIDDEN = """<label for=h style="background:#ddd;padding:9px">Choose a picture</label>
<input id=h type=file accept="image/*" style="display:none" onchange="document.title=this.files[0].name">"""
OVERLAID = """<div style="position:relative;width:220px;height:60px;border:1px dashed">Drop files here
<input id=o type=file multiple aria-label="Drop files" style="opacity:0;position:absolute;inset:0;width:220px;height:60px"
 onchange="document.title=[...this.files].map(f=>f.name).join('+')"></div>"""
BUTTON = """<button onclick="const i=document.createElement('input');i.type='file';i.onchange=()=>document.title=i.files[0].name;i.click()">
Attach</button><button onclick="document.title='plain'">Other</button>"""
FRAME = """<h1>Apply</h1><iframe src="http://elsewhere.test/widget" width=400 height=200></iframe>"""
EXPORT = '<a href="/orders.csv">Export</a> <a href="/tool.exe">Tool</a> <a href="/fake.pdf">Leaflet</a>'
SERVED = {"/orders.csv": ("orders.csv", b"id,total\n1,20\n"), "/tool.exe": ("tool.exe", b"MZ"), "/fake.pdf": ("fake.pdf", b"<html>")}


@pytest.fixture
def desk(browser, monkeypatch, tmp_path):  # noqa: F811
    """open(html, *file names) -> (page, state attachments), with those files in the files folder."""
    monkeypatch.setattr(config, "RUN_DIR", tmp_path / "runs")
    monkeypatch.setenv("HARNESS_ALLOW_DOMAINS", "form.test")
    folder, made = tmp_path / "files", []

    def open_page(html, *names):
        def serve(route):
            path = "/" + route.request.url.split("/", 3)[-1]
            if path in SERVED:
                name, body = SERVED[path]
                return route.fulfill(body=body, headers={"Content-Disposition": f'attachment; filename="{name}"'})
            route.fulfill(content_type="text/html", body=FIELD if "elsewhere" in route.request.url else html)
        raw = browser.new_page(viewport=config.VIEWPORT)
        made.append(raw)
        raw.route("**/*", serve)
        page = browser_tabs.Tabs(raw, folder)
        page.goto(HOST + "/")
        return page, attachments.for_model([folder / attachments.store(folder, n, _bytes(n))["name"] for n in names])
    yield open_page
    for page in made:
        page.close()


def _bytes(name: str) -> bytes:
    if name.endswith(".png"):
        from PIL import Image
        out = io.BytesIO()
        Image.new("RGB", (8, 8), "red").save(out, "PNG")
        return out.getvalue()
    return b"%PDF-1.4 cv" if name.endswith(".pdf") else b"hello"


def _id(view, words: str) -> int:
    return next(el["id"] for el in view.elements if words in (el.get("text") or "") + (el.get("label") or ""))


def _play(page, given, turns, answer=True):
    """(episode, what each approval card asked)."""
    left, asked = list(turns), []

    def policy(view, state):
        return [left.pop(0)(view)] if left else [Action("done", {})]

    def owner(actions, snap):
        if is_risky(actions, snap):
            asked.append([(a.type, a.params) for a in actions])
            return answer
        return True
    episode = episodes.start(TaskState.new("Apply with my file", "t"), Settings(max_steps=6, ceiling=6), EventLog(), attachments=given)
    runtime.run(episode, page, policy, owner)
    return episode, asked


def put(words, *names):
    return lambda view: Action("upload", {"id": _id(view, words), "files": list(names)})


def press(words):
    return lambda view: Action("click_element", {"id": _id(view, words)})


@pytest.mark.parametrize("html, words, name", [(HIDDEN, "Choose a picture", "me.png"), (OVERLAID, "Drop files", "cv.pdf"),
                                               (BUTTON, "Attach", "cv.pdf")])
def test_every_shape_of_file_field_takes_the_file(desk, html, words, name):
    page, given = desk(html, name)
    episode, asked = _play(page, given, [put(words, name)])
    assert page.title() == name
    assert asked == [[("upload", {"id": asked[0][0][1]["id"], "files": [name]})]]  # one card, and it knows no path
    assert str(given[0]["path"]) not in repr([e.data for e in episode.log.events if e.kind != "attachments"])


def test_a_file_field_shows_what_is_in_it_and_then_the_form_is_sent(desk):
    page, given = desk(FIELD, "cv.pdf")
    before = next(el for el in observe(page).elements if el.get("file"))
    assert before["file"] == {"accept": ".pdf,.docx,text/*", "multiple": False, "has": []}
    _, asked = _play(page, given, [put("Your CV", "cv.pdf"), press("Send application")])
    assert page.title() == "sent:cv.pdf" and [a[0][0] for a in asked] == ["upload", "click_element"]
    after = next(el for el in observe(page).elements if el.get("file"))
    assert after["file"]["has"] == ["cv.pdf"] and "fakepath" not in repr(after)


def test_a_chosen_file_that_was_not_sent_holds_back_done(desk):
    page, given = desk(FIELD, "cv.pdf")
    episode, _ = _play(page, given, [put("Your CV", "cv.pdf")])
    assert done_gate.forms_of(page) == [{"fields": ["Your CV"], "button": "Send application"}]
    assert any("unsaved" in str(rec.get("reason")) for rec in episode.state.failures)


def test_no_upload_without_a_yes(desk):
    page, given = desk(HIDDEN, "me.png")
    _, asked = _play(page, given, [put("Choose a picture", "me.png")], answer=False)
    assert len(asked) == 1 and page.title() == ""


@pytest.mark.parametrize("names, why", [(["passwords.txt"], "not_attached"), (["/etc/passwd"], "not_attached"),
                                        (["cv.pdf", "me.png"], "one_file_only"), (["me.png"], "wrong_kind")])
def test_a_wrong_file_is_refused_before_anyone_is_asked(desk, names, why):
    page, given = desk(FIELD, "cv.pdf", "me.png")
    episode, asked = _play(page, given, [put("Your CV", *names)])
    assert not asked and any(str(rec["reason"]).startswith(why) for rec in episode.state.failures)
    assert page.evaluate("() => f.files.length") == 0


def test_a_file_that_left_the_folder_is_refused(desk, tmp_path):
    page, given = desk(FIELD, "cv.pdf")
    (tmp_path / "files" / "cv.pdf").unlink()
    episode, asked = _play(page, given, [put("Your CV", "cv.pdf")])
    assert not asked and any(str(rec["reason"]).startswith("file_gone") for rec in episode.state.failures)


def test_a_click_that_opens_a_file_window_is_explained(desk):
    page, given = desk(BUTTON, "cv.pdf")
    episode, _ = _play(page, given, [press("Attach")])
    assert any(str(rec["reason"]).startswith("needs_file") for rec in episode.state.failures)
    page, _ = desk(FIELD)  # nothing attached: say so, do not open a window
    episode, _ = _play(page, [], [press("Your CV")])
    assert any("none is attached" in str(rec["reason"]) for rec in episode.state.failures)


def test_what_a_small_model_means(desk):
    page, given = desk(FIELD, "cv.pdf")
    snap, state = observe(page), SimpleNamespace(attachments=given)
    eid = next(el["id"] for el in snap.elements if el.get("file"))
    meant = Action("upload", {"id": eid, "files": ["cv.pdf"]})
    assert uploads.adapt(Action("click_element", {"id": eid}), snap, state) == meant
    assert uploads.adapt(Action("type", {"id": eid, "text": "C:\\Users\\me\\CV.pdf"}), snap, state) == meant
    read = validate_all([{"type": "upload", "id": eid, "file": "cv.pdf", "paths": ["/etc/passwd"]}])
    assert read[0].params["files"] == ["cv.pdf"] and "paths" not in read[0].params


def test_an_upload_to_a_site_outside_the_allowlist_is_denied(desk):
    page, given = desk(FRAME, "cv.pdf")
    episode, asked = _play(page, given, [put("Your CV", "cv.pdf")])
    verdict = next(e.data for e in episode.log.events if e.kind == "safety")
    assert not asked and (verdict["decision"], verdict["reason"]) == ("deny", "domain:elsewhere.test")


def test_an_upload_always_asks_whatever_the_dial(desk):
    page, given = desk(FIELD, "cv.pdf")
    snap = observe(page)
    act = [Action("upload", {"id": 1, "files": ["cv.pdf"]})]
    assert is_risky(act, snap)
    assert areas.decide("alone", areas.kind(act, snap)) is None and areas.decide("draft", areas.kind(act, snap)) is False
    state = TaskState.new("t", "t")
    state.mandate = [{"kind": "send", "content": "cv.pdf", "target": "", "count": 1, "used": 0}]
    assert safety.check(act, snap, lambda *_: True, "send cv.pdf", state).reason != "mandated"


def test_the_same_file_twice_is_questioned():
    snap = SimpleNamespace(url=HOST, elements=[{"id": 1, "text": "Attach"}])
    act, state = Action("upload", {"id": 1, "files": ["cv.pdf"]}), TaskState.new("t", "t")
    state.commits = once.committed([act], [SimpleNamespace(success=True)], snap, state)
    assert once.again(act, state, snap).startswith("already_done")
    assert not once.again(Action("upload", {"id": 1, "files": ["letter.pdf"]}), state, snap)


def test_a_download_is_kept_and_belongs_to_the_task(desk, tmp_path):
    page, _ = desk(EXPORT)
    episode, _ = _play(page, [], [press("Export")])
    assert (tmp_path / "files" / "orders.csv").read_bytes() == SERVED["/orders.csv"][1]
    assert [(a["name"], a["downloaded"]) for a in episode.state.attachments] == [("orders.csv", True)]
    assert "1,20" in episode.state.attachments[0]["text"]
    assert next(e.data["file"]["name"] for e in episode.log.events if e.kind == "downloaded") == "orders.csv"
    assert next(a for a in episode.state.completed if a["type"] == "click_element")


@pytest.mark.parametrize("words, name", [("Tool", "tool.exe"), ("Leaflet", "fake.pdf")])
def test_a_program_or_a_false_name_is_not_kept(desk, tmp_path, words, name):
    page, _ = desk(EXPORT)
    episode, _ = _play(page, [], [press(words)])
    assert not (tmp_path / "files").exists() or not list((tmp_path / "files").iterdir())
    assert next(e.data["name"] for e in episode.log.events if e.kind == "download_refused") == name
    assert not episode.state.attachments


def test_a_stalled_download_does_not_hang_the_task(browser, monkeypatch, tmp_path):  # noqa: F811
    import socket
    import threading
    import time
    stalled = socket.create_server(("127.0.0.1", 0))

    def serve():  # the headers and three bytes of a thousand, then silence
        kept = []
        while True:
            try:
                conn, _ = stalled.accept()
            except OSError:
                return
            conn.recv(4096)
            conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/csv\r\nContent-Length: 1000\r\n"
                         b"Content-Disposition: attachment; filename=big.csv\r\n\r\na,b")
            kept.append(conn)
    threading.Thread(target=serve, daemon=True).start()
    monkeypatch.setattr(downloads, "WAIT_S", 1)
    raw = browser.new_page()
    page, told = browser_tabs.Tabs(raw, tmp_path / "files"), []
    raw.set_content(f'<a href="http://127.0.0.1:{stalled.getsockname()[1]}/big.csv">Big</a>')
    raw.click("a")
    page.pump()
    episode = SimpleNamespace(state=SimpleNamespace(attachments=[]), emit=lambda kind, **data: told.append((kind, data)))
    started = time.time()
    downloads.collect(episode, page)
    assert time.time() - started < 5 and told[0][0] == "download_refused" and "longer than" in told[0][1]["why"]
    assert raw.title() == ""  # the browser still answers
    raw.close()
    stalled.close()


def test_applying_for_a_job_asks_for_its_send_button():
    for task in ("Apply for the designer job", "Apply to this post with cv.pdf", "Submit the form"):
        assert not scope.outside(task, "Send application")
    assert scope.outside("Apply the discount and archive it", "Send") == {"send"}
    assert scope.outside("Apply for the designer job", "Pay now") == {"pay"}


def test_files_named_in_the_task(tmp_path):
    for name in ("cv.pdf", "old cv.pdf", "My CV.docx"):
        try:
            attachments.store(tmp_path, name, _bytes(name))
        except ValueError:
            (tmp_path / name).write_bytes(b"x")
    names = lambda task: sorted(p.name for p in downloads.named(tmp_path, task))  # noqa: E731
    assert names("Apply with my cv.docx") == ["My CV.docx"] and names("Send cv.pdf to Karim") == ["cv.pdf"]
    assert names("Send mycv.pdf") == names("Open http://x.test/cv.pdf") == names("Send my CV") == []


def test_an_upload_never_presses_send_or_pay(desk):
    page, given = desk('<form method=post action=/s><button>Send</button></form><button onclick="1">Pay now</button><button onclick="1">Attach</button>', "cv.pdf")
    snap, state = observe(page), SimpleNamespace(attachments=given)
    why = {el["text"]: uploads.refusal(Action("upload", {"id": el["id"], "files": ["cv.pdf"]}), snap, state) for el in snap.elements}
    assert why["Send"].startswith("not_a_file_field") and why["Pay now"].startswith("not_a_file_field") and why["Attach"] == ""


def test_a_refused_file_does_not_undo_a_press_that_worked():
    from actions import ActionResult

    class Bad:
        suggested_filename = "tool.exe"
        cancel = delete = staticmethod(lambda: None)
    episode = SimpleNamespace(state=SimpleNamespace(attachments=[]), emit=lambda *a, **k: None)
    out = downloads.collect(episode, SimpleNamespace(downloads=[Bad()], files_dir="x"), [ActionResult(True, "")])
    assert out[0].success and "download_refused" in out[0].reason


def test_a_download_in_a_new_tab_leaves_no_empty_tab(browser, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(config, "RUN_DIR", tmp_path / "runs")
    monkeypatch.setenv("HARNESS_ALLOW_DOMAINS", "form.test")
    raw = browser.new_page(viewport=config.VIEWPORT)
    raw.context.route("**/*", lambda route: route.fulfill(body=b"id,total\n1,20\n", headers={"Content-Disposition": 'attachment; filename="o.csv"'})
                      if "o.csv" in route.request.url else route.fulfill(content_type="text/html", body='<a href="/o.csv" target=_blank>Export</a>'))
    page = browser_tabs.Tabs(raw, tmp_path / "files")
    page.goto(HOST)
    left = ["click"]
    episode = episodes.start(TaskState.new("Export the orders", "t"), Settings(max_steps=3, ceiling=3), EventLog())
    runtime.run(episode, page, lambda view, state: [Action("click_element", {"id": view.elements[0]["id"]}) if left and left.pop() else Action("done", {})],
                lambda actions, snap: True)
    raw.context.unroute("**/*")
    assert (tmp_path / "files" / "o.csv").exists() and page.url.startswith(HOST) and episode.state.completed[0]["type"] == "click_element"
    page.close()
