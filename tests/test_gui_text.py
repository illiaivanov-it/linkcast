"""Status wording for the window (no Tk window is created)."""

from host.gui import code_status_text


def test_more_than_a_minute_counts_minutes():
    assert code_status_text(3600) == "Code works for new displays for 60 more minutes"
    assert code_status_text(61) == "Code works for new displays for 2 more minutes"
    assert code_status_text(60) == "Code works for new displays for 1 more minute"


def test_under_a_minute_counts_seconds():
    assert code_status_text(45) == "Code works for new displays for 45 more seconds"
    assert code_status_text(1) == "Code works for new displays for 1 more second"


def test_expired():
    for value in (0, -3):
        text = code_status_text(value)
        assert text.startswith("Code expired")
        assert "keep working" in text
