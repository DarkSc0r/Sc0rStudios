from pathlib import Path
import tempfile
import unittest

from studio import core, media, visual


class EvidenceTests(unittest.TestCase):
    def test_record_and_stream_clocks_do_not_bleed_across_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "markers.txt"
            p.write_text(
                "EVENT:START STREAM @ 2026-01-01 12:00:00\n"
                "EVENT:SCENE CHANGED TO BRB @ 2026-01-01 12:00:20\n"
                "EVENT:SCENE CHANGED TO Live Scene @ 2026-01-01 12:00:35\n"
                "HOTKEY:Potential Short @ 2026-01-01 12:02:00\n"
                "0:00:00 Record Time Marker (not recording)\n"
                "0:02:01 Stream Time Marker\n"
                "EVENT:STOP STREAM @ 2026-01-01 12:03:00\n"
                "HOTKEY:Potential Short @ 2026-01-01 12:03:05\n"
                "0:00:00 Stream Time Marker (not streaming)\n", encoding="utf8")
            log = {"kind":"marker","path":str(p)}
            vod = {"id":"vod","kind":"video","role":"vod","media":{"duration":182},
                   "recording_start_local":"2026-01-01 12:00:00"}
            data = {"assets":[vod, log]}
            matched, outside = core.match_markers(data)
            self.assertEqual(matched["offset"],121)
            self.assertIsNone(matched["record_seconds"])
            self.assertIsNone(outside["stream_seconds"])
            self.assertIsNone(outside["asset_id"])
            self.assertEqual(visual.away_ranges(data, vod),[(20,35)])
            self.assertEqual(visual.away_ranges(data,{**vod,"role":"clean"}),[])

    def test_multi_source_overlap_allows_staggered_starts(self):
        prev = {"id":"vod","kind":"video","role":"vod","media":{"duration":600},
                "recording_start_local":"2026-01-01 12:00:00"}
        clean = {**prev,"id":"clean","role":"clean","recording_start_local":"2026-01-01 12:01:33"}
        vertical = {**prev,"id":"vert","role":"vertical","recording_start_local":"2026-01-01 12:02:33"}
        data = {"assets":[prev,clean,vertical]}
        self.assertEqual(core.gameplay_for(data,prev,120),(clean,-93))
        self.assertEqual(core.gameplay_for(data,prev,80),(prev,0))
        self.assertEqual(media.short_picture(data,clean,100,20),(vertical,40))
        shot = {"asset_id":"vod","start":120,"end":140,"format":"short","score":.75}
        same = {**shot,"asset_id":"clean","start":27,"end":47,"score":.90}
        later = {**same,"start":80,"end":100}
        self.assertEqual(media.short_candidates([shot,same,later],data),[same,later])
        data["assets"].append({**clean,"id":"ambiguous"})
        self.assertEqual(core.gameplay_for(data,prev,120),(prev,0))

    def test_shorts_reject_each_invalid_candidate_before_sorting(self):
        clip = dict(asset_id="a", start=0, end=12, score=1, format="short")
        self.assertEqual(media.short_candidates([clip]),[clip])
        for change in (dict(end=0),dict(start=20),dict(end=float("inf")),dict(start=float("nan")),
                       dict(score=float("nan")),dict(score=float("inf")),dict(score=None)):
            with self.subTest(change=change):
                self.assertEqual(media.short_candidates([{**clip,**change}]),[])

    def test_away_window_uses_union_of_scene_ranges(self):
        self.assertTrue(visual.away_window(0,20,[(8,14),(1,6)]))
        self.assertFalse(visual.away_window(0,20,[(1,7),(2,8)]))
        self.assertTrue(visual.away_window(0,20,[(-3,5),(5,11)]))
        self.assertFalse(visual.away_window(2,2,[(0,9)]))

    def test_region_clips_rectangles_at_frame_edges(self):
        width, height = visual.WIDTH, visual.HEIGHT
        pixels = bytes(i % 251 for i in range(width*height))
        self.assertEqual(visual.region(pixels,-2,-1,3,2),pixels[:3]+pixels[width:width+3])
        self.assertEqual(visual.region(pixels,width-1,height-1,width+10,height+8),pixels[-1:])
        self.assertEqual(visual.region(pixels,4,3,4,9),b"")
        self.assertEqual(visual.region(b"abc",0,0,4,2),b"abc")

    def test_visual_requires_change_that_persists(self):
        dark, light, grey = bytes([30]*100), bytes([180]*100), bytes([95]*100)
        self.assertEqual(visual.classify([dark]*4)[0],"static")
        self.assertEqual(visual.classify([dark,light,dark,light])[0],"motion without a clear transition")
        self.assertEqual(visual.classify([dark,dark,light,light])[0],"persistent transition")
        self.assertNotEqual(visual.classify([dark,dark,light,grey])[0],"persistent transition")
