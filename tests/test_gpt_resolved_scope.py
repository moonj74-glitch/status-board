"""Synthetic resolved-path seam: Windows cannot create a link in this seat."""
import os
from pathlib import Path
from status_board.collect import collect_notes

def test_outside_resolved_target_refused_before_read(tmp_path,monkeypatch):
    allowed=tmp_path/"approved";allowed.mkdir()
    outside=tmp_path/"unapproved";outside.mkdir()
    apparent=allowed/"NOTES linked.md"
    apparent.write_text("# FICTIONAL-427\nOPEN: invented",encoding="utf-8")
    outside_target=outside/"fabricated.txt"
    outside_target.write_text("invented",encoding="utf-8")
    original=os.path.realpath
    def fake_realpath(value,*args,**kwargs):
        if Path(value)==apparent:
            return str(outside_target)
        return original(value,*args,**kwargs)
    monkeypatch.setattr(os.path,"realpath",fake_realpath)
    import status_board.collect as c
    reads=[]
    read=c._read_text
    def tracked(p):
        reads.append(p)
        return read(p)
    monkeypatch.setattr(c,"_read_text",tracked)
    collect_notes([allowed])
    assert apparent not in reads,"out-of-root resolved path was read"
