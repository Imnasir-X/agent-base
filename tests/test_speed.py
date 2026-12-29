"""The profiler: a part's time is its own, a cut-off turn is left out, and the shares are of the whole."""
import time

import speed


def test_nested_parts_are_not_counted_twice(monkeypatch):
    monkeypatch.setattr(speed, "TURNS", [])
    shot = speed.timed("screenshot", lambda: time.sleep(0.05))

    class Episode:
        class state:
            task = "t"
    act = speed.timed("act", lambda: (time.sleep(0.02), shot()))
    speed._turn(lambda episode: act())(Episode)
    turn = speed.TURNS[0]
    assert turn["screenshot"] >= 0.05 and turn["act"] < 0.05 and turn["other"] < 0.02
    assert abs(turn["total"] - turn["screenshot"] - turn["act"] - turn["other"]) < 0.005


def test_a_report_skips_the_turn_that_was_cut_off():
    text = speed.report([{"task": "t", "total": 4.0, "model": 3.0, "other": 1.0, "tries": [["503", 1.0]]}, {"task": "t", "model": 9.0}])
    assert text.startswith("1 turns, 4.0 s") and "model" in text.splitlines()[1] and "75.0%" in text and "tries" not in text
