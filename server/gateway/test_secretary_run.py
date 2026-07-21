import json
import secretary_run


def test_missing_key_fails_visibly(monkeypatch, capsys, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(secretary_run.config, "KB_REPO", tmp_path)
    rc = secretary_run.main([])
    assert rc == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_runs_pass_when_key_present(monkeypatch, capsys, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setattr(secretary_run.config, "KB_REPO", tmp_path)
    monkeypatch.setattr(secretary_run.secretary, "run_pass",
                        lambda repo: {"status": "noop", "summary": "nothing to do"})
    rc = secretary_run.main([])
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["status"] == "noop"
