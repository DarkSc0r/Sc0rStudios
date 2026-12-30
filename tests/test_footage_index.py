import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from studio import editorial, footage_index, footage_intel


class FootageIndexTests(TestCase):
    def write_proxy(self,path,times,values):
        with ZipFile(path,"w") as archive:
            archive.writestr("timing.json",json.dumps({"version":1,"count":len(times),"timestamps":times}))
            archive.writestr("frames.gray",b"".join(bytes([value])*footage_index.FRAME_BYTES for value in values))

    def test_timestamped_proxy_spans_chunk_boundaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Path(tmp)/"one.zip", Path(tmp)/"two.zip"
            self.write_proxy(first,[0,4,8,12],[12,12,12,220])
            self.write_proxy(second,[16,20,24,28,32,36],[220]*6)
            states, signals = footage_index.describe_proxy([first,second],lambda:False)
            self.assertEqual([signal["at"] for signal in signals],[10.0])
            self.assertEqual(footage_intel.idle_spans(states),[(12,36)])
            self.assertEqual(states[0],[0,"unmeasured",None])

    def test_missing_keyframe_coverage_uses_fixed_rate_and_reuses_proxy(self):
        def decode(source,start,end,raw,logs,stopped,*,keyframes):
            times = [0,40] if keyframes else list(range(0,41,4))
            raw.write_bytes(bytes(len(times)*footage_index.FRAME_BYTES))
            return times
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)/"proxy.zip"
            with patch.object(footage_index,"decode",side_effect=decode) as called:
                info,cached=footage_index.segment_proxy(Path("video"),output,0,43,lambda:False)
                self.assertEqual(info["mode"],"fixed-rate fallback")
                self.assertFalse(cached)
                final,reused=footage_index.segment_proxy(Path("video"),output,0,43,lambda:False)
                self.assertTrue(reused)
                self.assertEqual(info,final)
                self.assertEqual(called.call_count,2)

    def test_changed_source_uses_a_different_proxy_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/"source"
            file.write_bytes(b"test")
            old=footage_index.proxy_key(file,file.stat(),300.0)
            file.write_bytes(b"longer")
            self.assertNotEqual(old,footage_index.proxy_key(file,file.stat(),300.0))

    def test_review_budget_uses_distinct_timeline_regions_and_marker_context(self):
        index={"duration":800,"states":[],
               "signals":[{"at":time,"strength":strength,"signal":"persistent transition","key":sig}
                          for time,strength,sig in [(36,.22,"first"),(80,.21,"another"),(350,.17,"distinct"),
                                                    (540,.14,"distinct")]]}
        marker={"asset_id":"game","start":335,"end":359,"marker":{"label":"Quest"},
                "confidence":.92}
        results=footage_intel.ranked_leads({"game":index},[marker])
        self.assertEqual([result["at"] for result in results],[350,36])
        self.assertTrue(results[0]["marked_nearby"])
        self.assertEqual(footage_intel.ranked_leads({"game":index},[],limit=0),[])

    def test_evidence_plan_can_fit_more_without_replaying_footage(self):
        assets = [{"id":"game","path":"original.mkv"}]
        def shot(label,start,end):
            return {"id":label,"asset_id":"game","start":start,"end":end,"confidence":.9,
                    "label":label,"evidence":["creator"],"marker":{"label":label}}
        shots = [shot("setup",0,35),shot("build",60,90),shot("test",95,124)]
        result = editorial.coverage_alternate({"assets":assets},shots,"1 min")
        self.assertEqual(result["duration"],59)
        self.assertEqual([clip["label"] for clip in result["segments"]],["build","test"])

    def test_native_review_recovers_and_keeps_model_claims_out_of_draft(self):
        asset = {"id":"game","name":"recording","path":"sample.mkv"}
        cue = {"asset_id":"game","at":30,"signal":"persistent transition"}
        first = {"kind":"automation","subject":"bronze mixer","before":"Empty","after":"Unproven flow"}
        later = {**first,"subject":"mixer outlet"}
        with (patch.object(footage_intel,"ranked_leads",return_value=[cue,dict(cue,at=90)]),
              patch("studio.local_ai.vision_model",return_value="local-model"),
              patch("studio.local_ai._request",return_value={"models":[{"name":"local-model"}]}),
              patch("studio.visual.confirm_progress",side_effect=[RuntimeError("Invalid result"),first,later]),
              patch("studio.visual.confirm_sequence_work",return_value={"status":"work_visible",
                                                                        "observation":"Pipe installation visible"})):
            clips, report = footage_intel.inspect({"assets":[asset]},{"game":{"samples":40,"duration":200}},
                                                [],Path("."),lambda:False,lambda *_:None,vision=True)
        self.assertEqual(report["reviewed_windows"],2)
        self.assertEqual(report["corroborated_events"],1)
        self.assertEqual(clips[0]["label"],"Automation clip to review")
        self.assertTrue(clips[0]["requires_visual_review"])
        self.assertNotIn("Unproven flow",str(clips[0]["evidence"]))
