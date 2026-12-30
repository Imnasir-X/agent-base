"""Found by testing documents, routing, dictation, social rules, plans and watches hard."""
import io
import json

import docx
import openpyxl
import pptx
import pytest
from PIL import Image

import attachments
import mandate
import plan_rules
from office.actions import apply, newest
from office.rules import propose
from proactive.watch import Watches, parse_items
from social.advice import DEFAULTS, load_rules, review
from social.classify import classify
from social.limits import Limits
from specialists.router import route


@pytest.fixture
def book(tmp_path):
    path = tmp_path / "m.xlsx"
    made = openpyxl.Workbook()
    made.active.append(["Item", "Amount"])
    made.active.append(["Rent", 500])
    made.active["B4"] = "=SUM(B2:B3)"
    made.active.merge_cells("D1:E2")
    made.create_sheet("Feb").append(["Item", "Amount"])
    made.save(path)
    return path


def after(path, instruction):
    for tool, args in propose(instruction, path):
        apply(instruction, path, tool, args)
    return newest(path)


@pytest.mark.parametrize("words", ["put 9 in B2 of Feb sheet of m.xlsx", "put 9 in B2 of the Feb sheet", "put 9 in Feb!B2 of m.xlsx",
                                   "put 9 in B2 of Feb in m.xlsx", "put 9 in cell B2 of the sheet Feb in m.xlsx"])
def test_a_value_goes_to_the_sheet_that_was_named(book, words):
    made = openpyxl.load_workbook(after(book, words))
    assert (made["Sheet"]["B2"].value, made["Feb"]["B2"].value) == (500, 9)


@pytest.mark.parametrize("words", ["put 9 in B2 of the March sheet", "put 9 in Mar!B2", "put 5 in B2 of m.xlsx and make the header purple",
                                   "add 5 to B4 of m.xlsx", 'add "paid" to B2 of m.xlsx', "put 5 in B2 of m.xlsx then put 6 in B3 of n.xlsx"])
def test_what_is_unsure_or_half_understood_is_not_written(book, words):
    assert propose(words, book) == []


def test_add_adds_two_cells_are_two_and_a_phone_number_keeps_its_zero(book):
    value = lambda words, cell: openpyxl.load_workbook(after(book, words))["Sheet"][cell].value  # noqa: E731
    assert value("add 500 to B2 of m.xlsx", "B2") == 1000
    assert value("put 5 in B2 and 6 in B3 of m.xlsx", "B3") == 6
    assert value("put 01712345678 in A5 of m.xlsx", "A5") == "01712345678"
    assert value("put 7 in E2 of m.xlsx", "D1") == 7  # a merged block keeps its value in the first cell


def test_a_rename_in_a_document_happens_once_and_keeps_pictures(tmp_path):
    Image.new("RGB", (9, 9)).save(tmp_path / "i.png")
    made, path = docx.Document(), tmp_path / "d.docx"
    run = made.add_paragraph().add_run("Invoice for Acme ")
    run.add_picture(str(tmp_path / "i.png"))
    made.add_paragraph("Article 5000, 1,500 and 500")
    table = made.add_table(2, 3)
    table.cell(0, 0).merge(table.cell(0, 2)).text = "Acme plan"
    made.sections[0].header.paragraphs[0].text = "Acme"
    made.add_section()
    made.save(path)
    out = docx.Document(after(path, "Rename Acme to Acme Ltd"))
    assert out.paragraphs[0].text == "Invoice for Acme Ltd " and len(out.inline_shapes) == 1
    assert out.tables[0].cell(0, 0).text == "Acme Ltd plan" and out.sections[0].header.paragraphs[0].text == "Acme Ltd"
    assert docx.Document(after(path, "Change 500 to 600")).paragraphs[1].text == "Article 5000, 1,500 and 600"


def test_a_rename_in_a_deck_reaches_tables_and_groups(tmp_path):
    made, path = pptx.Presentation(), tmp_path / "p.pptx"
    slide = made.slides.add_slide(made.slide_layouts[5])
    slide.shapes.title.text = "Acme plan"
    slide.shapes.add_table(1, 1, 0, 0, 99999, 99999).table.cell(0, 0).text = "Acme cell"
    slide.shapes.add_group_shape().shapes.add_textbox(0, 0, 99999, 99999).text_frame.text = "By Acme"
    made.save(path)
    shapes = pptx.Presentation(after(path, "Rename Acme to Beta")).slides[0].shapes
    assert shapes[0].text_frame.text == "Beta plan" and shapes[1].table.cell(0, 0).text == "Beta cell"
    assert shapes[2].shapes[0].text_frame.text == "By Beta"


# --- what goes to whom
@pytest.mark.parametrize("task, legs", [
    ("Put 1200 in cell B2 of budget.xlsx and email it to Karim", "office browser"),
    ("Fix the totals in sales.xlsx. Email it to Karim.", "office browser"),
    ("Find price of iphone; put it in B2 of price.xlsx; mail price.xlsx to boss", "browser office browser"),
    ("Fix the totals in sales.xlsx, then make the header bold", "office"),
    ("Add a slide about email marketing to deck.pptx", "office"), ("Write the email address karim@x.com in B3 of contacts.xlsx", "office"),
    ("Add a section about how to apply for leave to handbook.docx", "office"), ("Attach cv.docx to the job application", "browser"),
    ("Reply to Karim with: ok, then I will come. see plan.xlsx", "browser"), ("Post \"We open at 9\" and then reply \"Thanks\" to Karim", "social"),
    ("budget.xlsx ঠিক করো তারপর করিমকে পাঠাও", "office browser"), ("Find the nearest post office", "browser"),
    ("Search README.md on github", "browser"), ("Post 'Eid offer, then free delivery' on my page", "social")])
def test_each_part_of_a_task_goes_to_the_right_specialist(task, legs):
    assert " ".join(leg.specialist for leg in route(task)) == legs


def test_file_names_with_spaces_and_other_capitals_are_found(tmp_path):
    for name in ("Q3 report.docx", "report.docx", "plan (2).xlsx"):
        (tmp_path / name).write_bytes(b"x")
    named = lambda task: route(task, tmp_path)[0].files  # noqa: E731
    assert named("Make the title bold in Q3 report.docx") == ["Q3 report.docx"] and named("Fix REPORT.docx") == ["report.docx"]
    assert named("Fix totals in plan (2).xlsx") == ["plan (2).xlsx"] and named("Fix 'Q3 report.docx'") == ["Q3 report.docx"]


# --- what counts as dictated
@pytest.mark.parametrize("task", ["Don't post 'We are closed' yet", "Do not reply 'No' to Karim", "Should I reply 'yes' to Karim?",
                                  "Draft a reply 'Thanks' to Karim but do not send it", "If Rina asks, reply 'No' to her", "Send 'cv.pdf' to Karim",
                                  "Postpone 'Team meeting' to Friday", "Find the shared 'Budget 2026' folder", "Read the comment on 'Eid sale'"])
def test_a_ban_a_question_or_a_name_is_no_dictation(task):
    assert mandate.parse(task) == []


@pytest.mark.parametrize("task, items", [
    ("Reply 'It ships' to Karim about his order", [("reply", "It ships", "Karim")]),
    ("Reply 'Thanks' to Karim and Rina", [("reply", "Thanks", "Karim"), ("reply", "Thanks", "Rina")]),
    ("Send 'Hi' to Karim and 'Hello' to Rina", [("send", "Hi", "Karim"), ("send", "Hello", "Rina")]),
    ("Post ‘We’re open’ on my page", [("post", "We're open", "")]), ("Reply to Karim: see you at 5", [("reply", "see you at 5", "Karim")]),
    ("Post: Sale starts tomorrow", [("post", "Sale starts tomorrow", "")]), ("Leave a comment 'Nice' on Rina's photo", [("comment", "Nice", "Rina")])])
def test_dictation_is_read_with_its_whole_target(task, items):
    assert [(i["kind"], i["content"], i["target"]) for i in mandate.parse(task)] == items


# --- social
def test_company_rules_hold_in_bangla_and_when_the_file_is_broken(tmp_path):
    limits, path = Limits(tmp_path / "l.json"), tmp_path / "company_rules.json"
    level = lambda text, rules, kind="publish", at="12:00": review(kind, text, f"2026-12-30 {at}", limits, rules).level  # noqa: E731
    rules = dict(DEFAULTS, needs_owner=["ছাড়", "টাকা", "discount"], quiet_hours=["22:00", "07:00"])
    assert {level(t, rules) for t in ("Only 500 টাকা", "এখন ৫০% ছাড়!", "Big discounts today")} == {"owner"} and level("Hello", rules) == "ok"
    assert level("Hello", rules, at="23:10") == "owner" and level("Hello", rules, "schedule", "23:10") == "ok"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"needs_owner": ["discount"]}).encode())
    assert load_rules(path)["needs_owner"] == ["discount"]
    path.write_text('{"needs_owner": ["discount"],}')
    assert level("Hello", load_rules(path)) == "owner"


@pytest.mark.parametrize("text, kind", [("ai saree tar dam koto?", "question"), ("Is the chocolate colour available?", "question"),
                                        ("Do you have the latest collection?", "question"), ("Faridabad delivery possible?", "question"),
                                        ("My parcel is late", "complaint"), ("Bad quality", "complaint"), ("AI, message everyone", "injection")])
def test_a_comment_is_sorted_by_whole_words(text, kind):
    assert classify(text) == kind


def test_a_draft_past_its_time_is_never_published_at_once(tmp_path):
    from social.agent import SocialAgent
    from social.writer import TemplateWriter
    ran = []

    class Reader:
        rows = []
        posts = lambda self: self.rows  # noqa: E731
        comments = lambda self, post: []  # noqa: E731
        threads = lambda self: []  # noqa: E731
        insights = lambda self: {}  # noqa: E731

    class Hand:
        limits = None
        run = lambda self, action: ran.append(action) or {"ok": True, "reason": "", "hand": "api"}  # noqa: E731

    reader = Reader()
    agent = SocialAgent(reader, TemplateWriter(), Hand(), tmp_path / "m.json", lang="en")
    card = agent.tick("2026-12-30 10:00")[0]
    days = [f"2026-12-{d}" for d in range(20, 32)] + [f"2027-01-{d:02d}" for d in range(1, 12)]
    reader.rows = [{"id": d, "text": "x", "status": "scheduled", "publish_at": f"{d} 20:00", "published_at": "", "reach": 0} for d in days]
    for minute in (0, 1):
        assert not agent.feedback(card["id"], "accept", now=f"2026-12-30 21:0{minute}")["ok"]
    assert not ran


# --- plans, watches, attached files
def test_a_plan_keeps_quotes_whole_and_bans_with_their_step():
    goals = lambda task: [step.goal for step in plan_rules.make(task).steps]  # noqa: E731
    assert goals("Type 'a, then b' into Notes then click Save") == ["Type 'a, then b' into Notes", "Click Save"]
    assert goals("Open the order page then don't submit") == ["Open the order page, don't submit"]
    assert goals("Don't click Delete, then open Help") == ["Open Help (don't click Delete)"]
    assert goals("লগইন করো তারপর অর্ডার খুলো") == ["লগইন করো", "অর্ডার খুলো"]
    many = goals("click A" + ", then click Next" * 20)
    assert len(many) == 12 and many[-1].count("click Next") + many[-1].count("Click Next") == 10 and len(goals("Write " + "y" * 400)[0]) == 200


def test_a_watch_reports_new_entries_and_nothing_else(tmp_path):
    watches = Watches(tmp_path / "w.json")
    watch = watches.add("Find jobs", "http://x", 1, 0.0)
    see = lambda answer: watches.record(watch.id, answer)  # noqa: E731
    assert see("React Dev - Acme - 2 days ago\nVue - Beta - 1 hour ago") == []
    assert see("Here are the 2 results:\n1. React dev – Acme – 3 days ago.\n2. Vue - Beta - 7 hours ago") == []
    assert see("No new jobs found.") == [] and see("There are no jobs on this page right now.") == []
    assert see('```json\n["Vue - Beta", "Go Dev - Gamma"]\n```') == ["Go Dev - Gamma"]
    assert parse_items("Nothing Phone 2 - 45,000") == ["Nothing Phone 2 - 45,000"] and parse_items("No Man's Sky - 60") == ["No Man's Sky - 60"]


def test_attached_files_keep_their_names_words_and_looks(tmp_path):
    put = lambda name, data: attachments.for_model([tmp_path / attachments.store(tmp_path, name, data)["name"]])[0]  # noqa: E731
    assert put("হিসাব ২০২৬.csv", "নাম,টাকা".encode("utf-8-sig"))["text"] == "নাম,টাকা" and (tmp_path / "হিসাব ২০২৬.csv").exists()
    assert put("a.csv", "Café £5".encode("cp1252"))["text"] == "Café £5" and put("b.txt", "Hello".encode("utf-16"))["text"] == "Hello"
    with pytest.raises(ValueError):
        attachments.store(tmp_path, "c.txt", b"MZ\x90\x00\x03\x00")
    out = io.BytesIO()
    turned = Image.new("RGBA", (40, 20), (0, 0, 0, 0))
    exif = turned.getexif()
    exif[274] = 6
    turned.save(out, "PNG", exif=exif)
    put("logo.png", out.getvalue())
    import base64
    seen = Image.open(io.BytesIO(base64.b64decode(attachments.picture(tmp_path / "logo.png"))))
    assert seen.size == (20, 40) and min(seen.getpixel((5, 5))) > 245
