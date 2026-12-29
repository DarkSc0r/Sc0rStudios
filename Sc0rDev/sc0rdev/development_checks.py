"""Trusted post-change checks for locally prepared data-processing capabilities."""

CHECKS = {
    "S03.04": """
from studio.scripts import script_title
assert script_title(None) == ""
assert script_title("  example  ") == "example"
assert script_title("x"*151) == "x"*150
assert script_title(123) == 123
""",
    "F04.02": """
from studio.transcribe import analysis_ranges
assert analysis_ranges(20,None) == [(0,20)]
assert analysis_ranges(20,[]) == []
assert analysis_ranges(20,[(8,14),(-2,3),(3,9),(19,40),(17,16)]) == [(0,14),(19,20)]
assert analysis_ranges(0,None) == []
""",
    "S03.02": """
from studio.scripts import export
assert export({"title":"Draft"},True) == "# Draft\\n"
assert export({"title":"Draft","sections":None},False) == "Draft\\n"
draft={"title":"Draft","sections":[{"heading":"Part","text":"Line"}],"hooks":["Hook"]}
assert export(draft,True) == "# Draft\\n\\n## Part\\n\\nLine\\n\\n## Alternative hooks\\n\\n- Hook\\n"
""",
    "F03.03": """
from studio.visual import away_window
assert away_window(0,20,[(1,6),(8,14)])
assert not away_window(0,20,[(1,7),(2,8)])
assert away_window(0,20,[(-3,5),(5,11)])
assert not away_window(2,2,[(0,9)])
assert not away_window(3,2,[(0,9)])
""",
    "F03.02": """
from studio.visual import WIDTH, HEIGHT, region
frame=bytes(i % 251 for i in range(WIDTH * HEIGHT))
assert region(frame,-2,-1,3,2) == frame[:3] + frame[WIDTH:WIDTH+3]
assert region(frame,WIDTH-1,HEIGHT-1,WIDTH+10,HEIGHT+8) == frame[-1:]
assert region(frame,4,3,4,9) == b''
assert region(b'abc',0,0,4,2) == b'abc'
""",
    "F05.01": """
from studio.media import short_candidates
sample=dict(asset_id='clip',start=0,end=10,score=.8,format='short')
invalid=[dict(sample,end=0),dict(sample,start=12),dict(sample,end=float('inf')),
         dict(sample,start=float('nan')),dict(sample,score=float('nan')),dict(sample,score=float('inf'))]
good=[dict(sample,asset_id=str(i),score=.8+i*.01) for i in range(6)]
for item in invalid:
    assert short_candidates([item]) == [], item
assert short_candidates([dict(sample,score=1)]) == [dict(sample,score=1)]
assert short_candidates(invalid+good) == good[:0:-1]
assert short_candidates([dict(sample,score=.65)]) == []
assert short_candidates([sample,dict(sample,score=.9)]) == [dict(sample,score=.9)]
""",
    "F03.05": """
from studio.visual import distance
assert distance(b'',b'') == 1.0
assert distance(b'abc',b'a') == 1.0
assert distance(bytes([0,255]),bytes([0,255])) == 0
assert distance(bytes([0,255]),bytes([255,0])) == 1.0
""",
    "F04.01": """
from studio.transcribe import caption_cues
a=dict(start=8.,end=9.,text='later')
b=dict(start=1.,end=2.,text='first')
c=dict(start=1.,end=3.,text='second')
assert caption_cues([a,b,c,dict(a,end=float('inf'))]) == [b,c,a]
assert caption_cues([dict(a,start=float('nan')),dict(a,start=10)]) == []
""",
}
