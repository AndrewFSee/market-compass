import faulthandler
import sys

from core import faults


def test_enable_once_per_process(tmp_path, monkeypatch):
    was_on = faulthandler.is_enabled()
    monkeypatch.setattr(faulthandler, "_hub_file", None, raising=False)
    log = tmp_path / "logs" / "hub_faults.log"
    try:
        assert faults.enable(log)
        assert faulthandler.is_enabled()
        assert not faults.enable(log)  # a rerun doesn't reopen or add a header
        faulthandler.dump_traceback(file=faulthandler._hub_file)  # what a crash would write
        faulthandler._hub_file.flush()
        text = log.read_text(encoding="utf-8")
        assert text.count("--- hub pid") == 1
        assert "test_enable_once_per_process" in text
    finally:
        faulthandler.disable()
        faulthandler._hub_file.close()
        if was_on:  # give pytest its handler back
            faulthandler.enable(file=sys.__stderr__)
