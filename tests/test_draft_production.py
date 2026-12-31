from unittest import TestCase

from studio import cut_model,draft_audio,draft_captions,draft_production


def asset(key,kind="video",role="clean",start="2026-12-22 18:54:31"):
    return {"id":key,"kind":kind,"role":role,"recording_start_local":start,
            "media":{"duration":120,"audio_streams":1}}


class DraftProductionTests(TestCase):
    def test_legacy_duration_is_optional_but_must_be_finite_when_used(self):
        row={"asset_id":"clip","start":0,"end":1}
        for metadata in (None,{},{"duration":"15"},{"duration":True},{"duration":float("inf")}):
            self.assertFalse(draft_production.valid_range(row,{"clip":{"kind":"video","media":metadata}}))
        self.assertTrue(draft_production.valid_range(row,{"clip":asset("clip")}))

    def test_aligned_vertical_short_uses_only_matching_clock(self):
        sources=[asset("clean"),asset("phone",role="vertical",start="2026-12-22 18:54:41")]
        project={"assets":sources}
        row={"asset_id":"clean","id":"marker","start":12,"end":22}
        result=draft_production.seed_short(project,[row],"marker",native=True)["segments"][0]
        self.assertEqual((result["asset_id"],result["start"],result["end"]),("phone",2,12))

    def test_visible_spans_realign_stems_after_trim(self):
        project={"assets":[asset("clean"),asset("mic","audio","microphone","2026-12-22 18:54:41")]}
        cut={"fps":30,"tracks":[{"kind":"picture","clips":[{"id":"pic","asset":"clean","at":60,"in":240,"out":450}]}]}
        clip=draft_audio.aligned_stems(project,cut)[0]["clips"][0]
        self.assertEqual((clip["at"],clip["in"],clip["out"]),(120,0,150))

    def test_reorder_preserves_gap_and_total_even_with_unequal_clips(self):
        shots=[{"id":"a","asset":"clean","at":0,"in":0,"out":12},
               {"id":"b","asset":"clean","at":15,"in":50,"out":82}]
        cut={"fps":30,"tracks":[{"id":"picture","kind":"picture","clips":shots}]}
        changed=cut_model.execute(cut,{"action":"reorder","track":"picture","id":"b","direction":-1},
                                  {"clean":asset("clean")})
        self.assertEqual([(c["id"],c["at"]) for c in changed["tracks"][0]["clips"]],[("b",0),("a",35)])
        self.assertEqual(cut_model.draft_review(changed)["duration_frames"],47)

    def test_authored_caption_uses_visible_span_clock_and_limits_hold(self):
        vtt,srt=draft_captions.tracks({"fps":30},[
            {"asset":"v","start":45,"end":300,"caption":"Mixer & pipes"},
        ])
        self.assertIn("00:00:01.500 --> 00:00:07.500",vtt)
        self.assertIn("00:00:01,500 --> 00:00:07,500",srt)
        self.assertIn("Mixer &amp; pipes",vtt)
        self.assertIsNone(draft_captions.tracks({"fps":30},[{"asset":"v","start":0,"end":30}]))

    def test_hook_and_ending_keep_distinct_clips_and_contiguous_time(self):
        def make(key,label):
            return {"candidate_id":key,"label":label,"start":4,"end":12,"requires_visual_review":False}
        plan={"segments":[make("a","Setup"),make("b","Episode Ending"),make("c","Potential Short"),make("d","Mixer work")]}
        draft_production.place_hook(plan,[{"id":"c","marker":True,"format":"short"}])
        self.assertEqual([(x["candidate_id"],x["timeline_start"]) for x in plan["segments"]],
                         [("c",0),("a",8),("d",16),("b",24)])
