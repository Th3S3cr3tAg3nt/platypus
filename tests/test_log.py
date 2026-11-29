from platypus.log import log_path, record, tail


def test_record_tail_and_redact_secrets(tmp_path):
    record(
        tmp_path,
        "cli",
        command="wifi start",
        psk="hunter2",
        pin="123456",
        result="ok",
    )
    record(tmp_path, "auth", result="denied", client="127.0.0.1")

    lines = tail(tmp_path)

    assert len(lines) == 2
    assert "CLI command=wifi start" in lines[0]
    assert "psk=<redacted>" in lines[0]
    assert "pin=<redacted>" in lines[0]
    assert "hunter2" not in lines[0]
    assert "123456" not in lines[0]
    assert "result=ok" in lines[0]
    assert "AUTH" in lines[1] and "result=denied" in lines[1]
    assert tail(tmp_path, limit=1) == lines[1:]


def test_log_write_failure_is_ignored(tmp_path):
    log_path(tmp_path).mkdir(parents=True)

    record(tmp_path, "cli", command="status")

    assert tail(tmp_path) == []
