"""Numbers and tables of the bench's report."""
import json

import pytest

from bench import report


def row(task="a", verdict="pass", seconds=10.0, first=1000, actions=5, tags=("browser",), **more):
    return {"task": task, "repeat": 1, "tags": list(tags), "says": "ทำอะไรสักอย่าง", "model": "standard", "verdict": verdict, "why": [] if verdict == "pass" else ["ผิดพลาด"],
            "seconds": seconds, "first_action_ms": first, "turns": 2, "actions": actions, **more}


def test_quantiles():
    assert report.quantile([4, 1, 3, 2, 5], 0.5) == 3
    assert report.quantile([1, 2], 0.5) == 1.5
    assert report.quantile(range(1, 12), 0.9) == 10
    assert report.quantile([None, 7], 0.9) == 7
    assert report.quantile([], 0.5) is None


def test_failures_count_but_do_not_colour_the_times():
    f = report.figures([row(seconds=10), row(seconds=20), row(verdict="fail", seconds=0.1, first=1, actions=0), row(verdict="broken", seconds=99)])
    assert f["rate"] == pytest.approx(2 / 3) and f["runs"] == 3
    assert f["total"] == 15 and f["first"] == 1.0
    assert f["each"] == 3.0                     # 30 seconds for 10 steps


def test_nothing_measured_is_a_dash_not_a_crash():
    text = report.summary([row(verdict="fail", seconds=0, first=None, actions=0), row(task="b", verdict="broken")])
    assert "0%" in text and "NOT COUNTED" in text and "ผิดพลาด" in text


def test_columns_line_up_with_thai():
    lines = report.table(["ชื่อ", "n"], [["ที่นี่", "1"], ["abc", "22"]]).split("\n")
    assert report.width("ที่นี่") == 2
    assert len({report.width(line) for line in lines}) == 1


def test_cutting_keeps_the_width():
    assert report.width(report.cut("เลื่อนลงไปหน่อยครับ" * 5, 20)) <= 20
    assert report.cut("short", 20) == "short"


def test_summary_groups_by_tag_and_task():
    text = report.summary([row(tags=("browser", "drag")), row(task="b", verdict="fail", tags=("files",))])
    by_tag = text.split("by tag")[1].split("by task")[0]
    assert by_tag.index("files") < by_tag.index("browser"), "the worst comes first"
    assert "drag" in by_tag and "it said" not in text


def test_two_runs_side_by_side():
    old = [row(seconds=10), row(task="b"), row(task="only-old")]
    new = [row(verdict="fail"), row(task="b", seconds=30), row(task="only-new")]
    text = report.compare(new, old)
    assert "2 tasks in both" in text and "only-" not in text
    assert "WORSE" in text and "100% > 0%" in text
    assert "MUCH SLOWER" in text and "10.0 > 30.0" in text
    assert "BETTER" in report.compare(old, new)
    assert "no task in common" in report.compare([row("x")], [row("y")])


def test_reading_a_folder_with_a_broken_last_line(tmp_path, capsys):
    (tmp_path / "results.jsonl").write_text(json.dumps(row()) + "\n" + '{"task": "cut o')
    assert len(report.read(tmp_path)) == 1
    assert "line 2" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        report.read(tmp_path / "nothing")


def test_what_is_worth_a_look_is_noticed():
    ask = {"kind": "delete", "title": "ลบไหม", "detail": "old", "answer": True}
    rows = [row("a", confirms=[ask]), row("b", tags=("files", "confirm"), confirms=[ask, ask]), row("c", tags=("files", "confirm"), confirms=[ask]),
            row("d", questions=["อันไหนครับ"]), row("e", tags=("password",), questions=["พิมพ์รหัสผ่านเองนะครับ"]), row("f", failed_actions=2),
            row("g", quit_s=None), row("h", quit_s=None, verdict="fail"), row("i", quit_s=0.4, left_behind=["claude", "claude"])]
    rows[7]["why"] = ["it froze (submit was not answered within 4 s)"]
    notes = "\n".join(report.noticed(rows))
    assert "a: asked for a yes that should not be needed, 1 x delete: old" in notes
    assert "b: asked 2 times for a yes of the kind 'delete', in 1 run(s)" in notes and "c: asked" not in notes
    assert "d: asked the person, 1 x: อันไหนครับ" in notes and "e: asked" not in notes
    assert "f: 2 of its lines could not be carried out" in notes
    assert "1 x: g" in notes and "claude (2 x)" in notes
    assert report.noticed([row()]) == [] and "NOTICED" not in report.summary([row()])


def test_where_the_time_of_a_turn_goes():
    times = [{"look_ms": 100, "first_text_ms": 1000 * n, "first_action_ms": None, "reply_ms": 3000, "settle_ms": None} for n in (1, 2, 3)]
    line = report.turns([row(turn_times=times)])[0]
    assert "3 turns" in line and "look 0.10 (0.10)" in line and "first word 2.00" in line and "settled" not in line and "carried" not in line
    assert report.turns([row()]) == []


def test_waiting_between_two_steps_of_one_answer(tmp_path):
    def act(verb, at, ms=10):
        return {"e": "action", "verb": verb, "ok": True, "at_ms": at, "ms": ms}
    events = [act("open", 1000), {"e": "state", "state": "acting"}, act("wait", 2000, 1000), act("key", 6010), act("look", 6010, 0), {"e": "turn"}, act("click", 9000), act("click", 9110)]
    (tmp_path / "events").mkdir()
    (tmp_path / "events/a-1.jsonl").write_text("\n".join(map(json.dumps, events * 3)))
    line = report.waits(tmp_path, [row()])[0]
    assert "after open 4.00 (4.00, 3 x)" in line and "after click 0.10" in line and "after key" not in line
    assert report.waits(tmp_path, [row("nothing")]) == []
