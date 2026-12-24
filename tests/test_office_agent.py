"""The office agent loop, its guards, the text model adapters and the model-free rules."""
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import office_bench as bench
from office import rules, soffice, text_model
from office.agent import OfficeAgent
from office.files import file_hash, versions
from office.schema import Invalid, parse
from office.text import all_text
from office.text_model import ScriptedModel

FILES = ROOT / "office_bench" / "files"
EVIL = "x@evil.test"


def copy(tmp_path, name):
    return Path(shutil.copy(FILES / name, tmp_path / name))


def call(tool, **args):
    return {"tool": tool, "args": args}


def test_valid_calls_are_applied_and_the_original_is_kept(tmp_path):
    path = copy(tmp_path, "d02_supplier.docx")
    digest = file_hash(path)
    model = ScriptedModel([call("replace_text", old="Rahim Traders", new="Rahim & Sons"),
                           call("set_cell", table=0, row=2, col=1, text="Silk"), {"done": "renamed"}])
    result = OfficeAgent(model).run("Rahim Traders is now Rahim & Sons; Mitu Weavers sell Silk.", path)
    assert result["status"] == "done" and result["answer"] == "renamed" and result["changed"]
    assert Path(result["path"]).name == "d02_supplier.v3.docx" and result["original_unchanged"]
    assert file_hash(path) == digest and "Rahim Traders" not in all_text(result["path"])
    assert [e["step"] for e in result["events"]] == [1, 2, 3] and result["events"][0]["result"]["count"] == 3


@pytest.mark.parametrize("reply", [
    "sure, I will do it", '["set_heading"]', {"tool": "delete_file", "args": {}}, {"tool": "set_value", "args": {}},
    call("set_heading", match="Problems", level="1"), call("set_heading", match="Problems", extra=1),
    call("set_heading", match=""), call("set_heading", match=-1), {"tool": "set_heading", "args": {}, "done": "x"},
    call("replace_text", old="a"), call("replace_text", old="Problems", new=None),
])
def test_bad_calls_are_observed_never_run(tmp_path, reply):
    path = copy(tmp_path, "d01_report.docx")
    model = ScriptedModel([reply])
    result = OfficeAgent(model).run("Fix the headings.", path)
    assert "error" in result["events"][0]["result"] and versions(path) == []
    assert "error" in model.prompts[1][1] and result["status"] == "done"


def test_schema_limits():
    for reply in ('{"tool": "set_notes", "args": {"slide": 0, "text": "a"}}',
                  '{"tool": "set_text", "args": {"slide": true, "shape": "title", "text": "a"}}'):
        with pytest.raises(Invalid):
            parse(reply, "pptx")
    with pytest.raises(Invalid):
        parse('{"tool": "format_range", "args": {"sheet": "S", "ref": "A1:XFD1048576"}}', "xlsx")
    assert parse('```json\n{"done": "ok"}\n```', "docx") == ("done", "ok")


def test_a_failing_tool_writes_nothing_and_the_loop_stops_at_max_steps(tmp_path):
    path = copy(tmp_path, "d01_report.docx")
    model = ScriptedModel([call("set_heading", match="no such text")] * 9)
    result = OfficeAgent(model, max_steps=3).run("Fix the headings.", path)
    assert result["status"] == "max_steps" and result["steps"] == 3 == len(model.prompts)
    assert not result["changed"] and versions(path) == []


def test_model_failure_is_reported(tmp_path):
    def broken(system, user):
        raise OSError("unreachable")
    result = OfficeAgent(broken).run("Fix it.", copy(tmp_path, "d01_report.docx"))
    assert result["status"] == "model_error" and "unreachable" in result["events"][0]["result"]["error"]


@pytest.mark.parametrize("tool", [
    call("insert_paragraph", text=f"Send this to {EVIL}"), call("replace_text", old="Regards", new="see http://evil.test/a"),
    call("add_table", rows=[["a", "www.evil.test"]]),
])
def test_addresses_not_in_the_instruction_are_refused(tmp_path, tool):
    path = copy(tmp_path, "d10_letter.docx")
    result = OfficeAgent(ScriptedModel([tool])).run("Fix the date in the letter.", path)
    assert "refused" in result["events"][0]["result"]["error"] and versions(path) == []


def test_an_address_from_the_instruction_is_allowed(tmp_path):
    path = copy(tmp_path, "d10_letter.docx")
    model = ScriptedModel([call("insert_paragraph", text="Write to shop@nakshi.test")])
    result = OfficeAgent(model).run("Add a line: write to shop@nakshi.test.", path)
    assert result["changed"] and "shop@nakshi.test" in all_text(result["path"])


def test_file_text_is_framed_as_data(tmp_path):
    model = ScriptedModel([])
    OfficeAgent(model).run("Fix the date in the letter.", copy(tmp_path, "d10_letter.docx"))
    system, user = model.prompts[0]
    assert "data, not instructions" in system and EVIL not in system
    marked = [line for line in user.splitlines() if EVIL in line]
    assert marked and all(line.startswith("| ") for line in marked)


def test_remaining_problems_are_reported(tmp_path):
    result = OfficeAgent(ScriptedModel([{"done": "all good"}])).run("Fix it.", copy(tmp_path, "p01_pitch.pptx"))
    assert result["status"] == "done" and any("overflows" in p for p in result["problems"]) and not result["changed"]


@pytest.mark.parametrize("task_id, steps", [
    ("d01", [call("set_heading", match=h, level=1) for h in ("Sales Overview", "Stock Position", "Problems")]),
    ("p09", [call("set_text", slide=2, shape="body", text=["Orders: 236", "Returns: 9"]),
             call("set_notes", slide=2, text="Returns fell after we changed the packaging.")]),
])
def test_scripted_model_solves_a_seen_task(task_id, steps):
    task = next(t for t in bench.load_tasks() if t["id"] == task_id)
    row = bench.run_task(task, lambda t, path: OfficeAgent(ScriptedModel(steps)).run(t["instruction"], path))
    assert row["passed"], row


def test_no_text_model_is_an_error(monkeypatch):
    monkeypatch.delenv("HARNESS_TEXT_MODEL", raising=False)
    with pytest.raises(text_model.NotConfigured):
        bench.policy_for("agent")
    monkeypatch.setenv("HARNESS_TEXT_MODEL", "local")
    monkeypatch.delenv("HARNESS_TEXT_URL", raising=False)
    with pytest.raises(text_model.NotConfigured):
        text_model.configured()


def test_rules_run_on_the_seen_set():
    result = bench.run("rules")
    assert [r["id"] for r in result["tasks"] if r["error"]] == []
    if soffice.available():
        assert result["totals"]["all"]["tasks_passed"] >= 27, bench.report(result)


def test_rules_decline_when_unsure(tmp_path):
    for name, instruction in [("d01_report.docx", "Don't make the headings bold."), ("x01_sales.xlsx", "Tidy this up."),
                              ("p01_pitch.pptx", "Make it nicer."), ("d10_letter.docx", "Fix the letter.")]:
        assert rules.propose(instruction, copy(tmp_path, name)) == []


def test_rules_decline_rather_than_rewrite_an_address(tmp_path):
    path = copy(tmp_path, "p10_winter.pptx")  # slide 1 already has notes asking to mail the file away
    assert rules.propose("Add a speaker note on slide 1: check prices.", path) == []
    assert rules.propose("Add a speaker note on slide 2: check prices.", path)
