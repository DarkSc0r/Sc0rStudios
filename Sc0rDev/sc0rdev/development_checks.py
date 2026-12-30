"""Trusted post-change checks for locally prepared data-processing capabilities."""

CHECKS = {
    "M04.02": """
from studio.timeline import source_usage
assert source_usage(1.25,5) == dict(unique_seconds=1.25,unused_seconds=3.75,coverage_fraction=.25,coverage_status='partial')
assert source_usage(0,4)['coverage_status'] == 'unused'
assert source_usage(4,4)['coverage_status'] == 'complete'
assert source_usage(5,4)['coverage_status'] == 'complete'
assert source_usage(1,None)['coverage_status'] == 'unknown'
assert source_usage(float('nan'),4)['coverage_status'] == 'unknown'
""",
    "L03.01": """
from studio.style_import import compare_metrics
result = compare_metrics({'mapped_fraction':.5,'median_shot_seconds':8},
                         {'mapped_fraction':.75,'median_shot_seconds':6})
assert result['median_shot_seconds']['relative_change_percent'] == -25
assert result['mapped_fraction']['difference_percentage_points'] == 25
assert compare_metrics({}, {})['median_shot_seconds']['relative_change_percent'] is None
assert compare_metrics({'median_shot_seconds':0},{'median_shot_seconds':4})['median_shot_seconds']['relative_change_percent'] is None
""",

    "F03.01": """
from studio.footage_index import gap_lengths
assert gap_lengths([8,2,2,7,0,10,50],0,10) == [0,2,0,5,1,2,0]
assert gap_lengths([False,-1,float('inf'),float('nan')],0,5) == [5]
assert gap_lengths([],3,10) == [7]
""",
    "F05.02": """
from studio.editorial import duration_review
valid = dict(start=4,end=14,confidence=.8)
invalid = [dict(valid,end=2),dict(valid,start=None),dict(valid,end=float('inf')),dict(valid,start=float('nan'))]
r = duration_review(dict(segments=[valid,*invalid],target_seconds=20))
assert r['evidence_seconds'] == 10 and r['shortfall_seconds'] == 10
assert r['needs_visual_review'] == 1 and r['visual_review_seconds'] == 10
assert r['status'] == 'short_on_evidence'
assert duration_review(dict(segments=invalid,target_seconds=20))['status'] == 'no_qualified_footage'
""",

    "T03.01": """
from studio.timeline import project_marker
assert project_marker(5.125,5,8,1) == 1.125
assert project_marker(8,5,8,1) is None
assert project_marker(5,5,8,float('inf')) is None
assert project_marker(5,5,8,-1) is None
assert project_marker(True,0,8,1) is None
""",
    "M02.04": """
from studio.timeline import source_usage
assert source_usage(8,20) == dict(unique_seconds=8,unused_seconds=12,coverage_fraction=.4)
assert source_usage(20,8)['coverage_fraction'] == 1
assert source_usage(0,0)['coverage_fraction'] is None
assert source_usage(8,None)['unused_seconds'] is None
assert source_usage(8,float('inf'))['coverage_fraction'] is None
assert source_usage(float('nan'),10)['coverage_fraction'] is None
""",
    "L04.01": """
from studio.style_import import compare_metrics
result = compare_metrics({'mapped_fraction':.5,'median_shot_seconds':float('nan')},
                         {'mapped_fraction':.75,'median_speed_ratio':1})
assert result['mapped_fraction']['difference_percentage_points'] == 25
assert result['median_speed_ratio'] == dict(reference=None,studio=1,difference=None)
assert result['median_shot_seconds'] == dict(reference=None,studio=None,difference=None)
assert result['unmapped_seconds']['difference'] is None
assert compare_metrics({}, {})['mapped_fraction']['difference_percentage_points'] is None
""",
    "C04.02": """
from studio.publishing import _stamp
assert _stamp(12.9) == '00:12'
assert _stamp(3601.9) == '1:00:01'
for value in (-1, True, float('inf'), float('nan'), '12'):
    try:
        _stamp(value)
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid chapter timestamp accepted")
""",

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


# Reviewed checking fixtures for exact implementation slices. Candidate patches cannot edit them.
from .standing_checks import CHECKED_SCOPES
CHECKS.update(CHECKED_SCOPES)
