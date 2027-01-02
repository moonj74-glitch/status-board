"""Invented private markers only. No actual notes or provider calls."""
from pathlib import Path
import pytest
from status_board.collect import collect_notes,build_board
from status_board.render import to_html

def test_duplicate_redaction_preserves_provenance(tmp_path):
    private=tmp_path/"diary"
    plain=tmp_path/"ordinary"
    private.mkdir();plain.mkdir()
    text="# Fictional private title CEDAR-942\nOPEN: fictional private detail PINE-861\n"
    (private/"NOTES 2027-01-01.md").write_text(text,encoding="utf-8")
    (plain/"NOTES 2027-01-01.md").write_text(text,encoding="utf-8")
    notes=collect_notes([tmp_path])
    assert len(notes)==2,"retain both provenances, even if both are redacted"
    page=to_html(build_board([tmp_path]))
    assert "CEDAR-942" not in page and "PINE-861" not in page,"private content visible through ordinary mirrored copy"

def test_link_scope_is_respected(tmp_path):
    allowed=tmp_path/"approved";allowed.mkdir()
    outside=tmp_path/"unapproved";outside.mkdir()
    original=outside/"fabricated.txt"
    marker="FICTITIOUS-OUTSIDE-472"
    original.write_text("# "+marker+"\nOPEN: "+marker,encoding="utf-8")
    link=allowed/"NOTES link.md"
    try:
        link.symlink_to(original)
    except OSError as exc:
        pytest.skip(f"platform cannot make synthetic link: {exc}")
    notes=collect_notes([allowed])
    page=to_html(build_board([allowed]))
    assert marker not in page, "notes collector followed out-of-root link"
