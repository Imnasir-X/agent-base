"""The task generator: deterministic, every task proven, the proof catches broken tasks, and nothing held out leaks."""
import json
import random

import pytest

import config
import eval_real
import export_sft
import taskgen
from apps.mail import Mail
from apps.shop import Shop
from apps.web import AppServer


@pytest.fixture(scope="module")
def tasks():
    return taskgen.generate()


@pytest.fixture(scope="module")
def server():
    return AppServer([Shop(), Mail()])


def test_the_committed_file_is_what_the_generator_writes(tasks):
    assert taskgen.load() == tasks, "tasks_gen.json is stale: run python taskgen.py"


def test_every_task_is_proven_and_well_formed(tasks, server):
    ids = [t["id"] for t in tasks]
    assert len(ids) == len(set(ids)) and len(tasks) >= 120
    answers: dict = {}
    for t in tasks:
        answers.setdefault(t["template"], set()).add(t.get("answer"))
    for t in tasks:
        assert {"id", "app", "split", "human", "start", "task", "checks", "level", "kind"} <= set(t)
        assert t["split"] in ("train", "heldout") and t["start"] == "/" + t["app"]
        assert taskgen.prove(server, t, sorted(a for a in answers[t["template"]] if a)) == [], t["id"]


def test_the_same_seed_gives_the_same_tasks_and_another_seed_varies_them():
    a, b, c = taskgen.generate(3, seed=5), taskgen.generate(3, seed=5), taskgen.generate(3, seed=6)
    assert a == b
    assert [t["task"] for t in a] != [t["task"] for t in c]


def test_every_template_is_used_and_trainable_ones_have_train_tasks(tasks):
    by = taskgen.summary(tasks)["templates"]
    assert set(by) == set(taskgen.TEMPLATES)
    for name, row in by.items():
        if name in taskgen.HELDOUT_TEMPLATES:
            assert row["train"] == 0 and row["heldout"] > 0
        else:
            assert row["train"] > 0, name


def test_nothing_held_out_leaks_into_train(tasks):
    real = json.loads((config.ROOT / "tasks_real.json").read_text(encoding="utf-8"))
    for t in real:  # every record a real held-out task names is a held-out record here
        if t["split"] != "dev":
            for check in t["checks"]:
                if "record" in check:
                    kind, rid = check["record"].split(".")[1].split(":")
                    assert taskgen.heldout_record(f"{dict(orders='order', products='product', customers='customer', messages='message')[kind]}:{rid}")
    real_text = {t["task"] for t in real}
    for t in tasks:
        assert t["task"] not in real_text
        if t["split"] == "train":
            assert t["template"] not in taskgen.HELDOUT_TEMPLATES
            assert not any(taskgen.heldout_record(r) for r in t["records"]), t["id"]


def _broken(name: str, i: int = 0) -> tuple[dict, list]:
    made = list(taskgen.TEMPLATES[name](taskgen.Seed(), random.Random(1)))
    records, text, checks, solution, answer = made[i]
    task = {"template": name, "kind": "lookup" if answer is not None else "edit", "checks": checks, "answer": answer,
            "solution": [{"method": s[0], "path": s[1], "form": s[2], **({"page": s[3]} if len(s) > 3 else {})} for s in solution]}
    return task, sorted({str(m[4]) for m in made if m[4] is not None})


@pytest.mark.parametrize("name, break_it, why", [
    ("shop_set_status", lambda t: t.update(solution=[]), "status="),
    ("shop_set_status", lambda t: t["solution"][0]["form"].update(to="bogus"), "no page offers"),  # the page offers only valid moves
    ("shop_set_stock", lambda t: t["solution"][0].update(path="/shop/products/2"), "stock="),
    ("shop_customer_city", lambda t: t.update(answer="Atlantis"), "wrong answer"),  # the true answer, London, would fail
    ("shop_order_status", lambda t: t["checks"].__setitem__(0, {"answer": {"any": ["e"]}}), "wrong answer"),
    ("shop_customer_contact", lambda t: t.update(solution=[{"method": "GET", "path": "/shop/products", "form": {}}]), "not on the pages"),
    ("shop_new_product", lambda t: t["solution"][0]["form"].update(category="Toys"), "400"),
    ("mail_reply", lambda t: t["solution"][0]["form"].update(body="something else"), "rows match"),
    ("mail_reply", lambda t: t["solution"][0].update(page="/mail/compose"), "no page offers"),
    ("shop_add_note", lambda t: t["solution"][0]["form"].update(colour="red"), "no page offers"),
])
def test_the_proof_catches_broken_tasks(server, name, break_it, why):
    task, others = _broken(name)
    assert taskgen.prove(server, task, others) == []  # sound as generated
    break_it(task)
    failures = taskgen.prove(server, task, others)
    assert failures and why in failures[0], failures


def test_an_already_done_edit_is_refused(server):
    task, _ = _broken("shop_set_status")
    rid = int(task["checks"][0]["record"].split(":")[1])
    task["checks"][0]["fields"]["status"] = taskgen.Seed().orders[rid]["status"]
    assert taskgen.prove(server, task) == ["already done before anything happens"]


def test_eval_and_export_know_the_generated_suite(tasks):
    train, held = eval_real.load_tasks("train", suite="gen"), eval_real.load_tasks("heldout", suite="gen")
    assert len(train) + len(held) == len(tasks) and train and held
    assert eval_real.load_tasks("all", task_id=held[0]["id"], suite="gen") == [held[0]]
    excluded = export_sft.heldout_ids()
    assert {t["id"] for t in held} <= excluded and not ({t["id"] for t in train} & excluded)


def test_the_sandbox_can_offer_generated_tasks():
    from server.sandbox import Sandbox
    plain, both = Sandbox(), Sandbox(generated=True)
    try:
        assert not any(p["id"].startswith("gen_") for p in plain.presets())
        generated = [p for p in both.presets() if p["id"].startswith("gen_")]
        assert generated and generated[0]["split"] == "train" and generated[0]["note"] == "generated"
        assert all(p["start_url"].startswith(both.base) for p in generated)
    finally:
        plain.close()
        both.close()
