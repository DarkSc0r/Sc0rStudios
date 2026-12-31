from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase,skipUnless

from studio import contextual_events,core,cut_model,cut_playback


def scene(key,start,label,*,source="video",review=False):
    return {"id":key,"asset_id":source,"start":start,"end":start+8,"label":label,
            "marker":{"label":label},"requires_visual_review":review,"confidence":.61}


class ContextualTests(TestCase):
    def test_problem_to_action_requires_shared_subject(self):
        bug=scene("bug",1,"Inventory error")
        action=scene("action",12,"Configure inventory")
        foreign=scene("foreign",24,"Configure inventory",source="elsewhere")
        uncertain=scene("uncertain",35,"Configure inventory",review=True)
        graph=contextual_events.relationships([bug,action,foreign,uncertain])
        self.assertEqual([(link["from"],link["to"]) for link in graph["edges"]],[("bug","action")])

    def test_unconnected_visual_ranges_are_not_used_as_filler(self):
        anchor=scene("anchor",1,"Inventory error")
        candidates=[anchor,*[dict(scene(str(index),index*30+20,"Visual"),marker=None,visual_context=True) for index in range(3)]]
        kept,held=contextual_events.constrain(candidates,{"edges":[]})
        self.assertEqual(len(kept),2)
        self.assertEqual(held,["1","2"])

    def test_speed_ripples_later_picture_and_uses_source_frames(self):
        assets={"video":{"kind":"video","media":{"duration":25}}}
        original={"fps":30,"tracks":[{"id":"picture","kind":"picture","clips":[
            {"id":"first","asset":"video","at":0,"in":0,"out":145},
            {"id":"second","asset":"video","at":145,"in":300,"out":450}]}]}
        edited=cut_model.execute(original,{"action":"picture-treatment","track":"picture",
                                 "id":"first","rate":4,"zoom":125,"callout":"Progress"},assets)
        spans,frames=cut_playback.picture_spans(edited)
        self.assertEqual((frames,spans[0]["source_frames"],spans[1]["start"]),(187,145,37))
        self.assertEqual(original["tracks"][0]["clips"][1]["at"],145)
        self.assertEqual(spans[0]["callout"],"Progress")

    @skipUnless(core.FFMPEG.is_file() and core.FFPROBE.is_file(),"FFmpeg runtime required")
    def test_real_treatment_render_preserves_frame_count(self):
        with TemporaryDirectory() as location:
            folder=Path(location)
            source=folder/"source.mp4"
            capture=core.run_capture([core.FFMPEG,"-v","error","-f","lavfi","-i","testsrc2=size=320x180:rate=30",
                                      "-t","5","-c:v","libx264","-y",source],timeout=30)
            self.assertEqual(capture.returncode,0,capture.stderr)
            assets={"video":{"kind":"video","path":str(source),"name":"Source","media":{"duration":5}}}
            cut={"fps":30,"tracks":[{"id":"picture","kind":"picture","clips":[
                {"id":"shot","asset":"video","at":0,"in":0,"out":145,"rate":2,"zoom":125,"callout":"Progress 100%"}]}]}
            qa=cut_playback.render(cut,assets,folder/"out",preview=True,audio_allowed=False,
                                   progress=lambda *_:None,stopped=lambda:False)
            self.assertEqual(qa["timeline_frames"],73)
            self.assertTrue(qa["full_decode_passed"])
