"""The pre-flight check: plain lines with a fix each, a FAIL for a missing model key, and never a secret's value."""
import doctor


def run(monkeypatch, capsys, **env):
    monkeypatch.setattr(doctor, "RESULTS", [])
    monkeypatch.setattr(doctor, "browser", lambda: doctor.say("OK", "Browser (Chromium) starts"))  # the browser tests cover it
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    code = doctor.main([])
    return code, capsys.readouterr().out


def test_a_gemini_key_is_checked_but_never_shown(monkeypatch, capsys):
    monkeypatch.setattr(doctor.config, "MODEL", "gemini")
    code, out = run(monkeypatch, capsys, GEMINI_API_KEY="AIza-very-secret-value")
    assert code == 0 and "[OK  ] Model: Gemini" in out and "AIza-very-secret-value" not in out


def test_a_missing_key_fails_with_the_fix(monkeypatch, capsys):
    monkeypatch.setattr(doctor.config, "MODEL", "gemini")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    code, out = run(monkeypatch, capsys)
    assert code == 1 and "[FAIL] Model: Gemini" in out and "-> Set GEMINI_API_KEY" in out and "problem(s) to fix first" in out


def test_plain_text_passwords_and_a_short_lan_token_are_warned(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(doctor.config, "ROOT", tmp_path)
    (tmp_path / "secrets.json").write_text('{"A": {"value": "hunter2", "domains": ["a.example.com"]}}', encoding="utf-8")
    _, out = run(monkeypatch, capsys, HARNESS_SERVER_TOKEN="tok")
    assert "secrets.json holds passwords as plain text" in out and "python -m vault_store import" in out
    assert "HARNESS_SERVER_TOKEN is short" in out and "hunter2" not in out and "tok" not in out.replace("token", "")


def test_windows_without_utf8_is_warned(monkeypatch, capsys):
    monkeypatch.setattr(doctor.platform, "system", lambda: "Windows")
    monkeypatch.delenv("PYTHONUTF8", raising=False)
    _, out = run(monkeypatch, capsys)
    assert "not UTF-8" in out and "start.ps1" in out
