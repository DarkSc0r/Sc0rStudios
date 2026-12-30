from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from studio import annotations,edit_quality,footage_intel,visual


class ProductionQualityTests(TestCase):
    def test_detectors_keep_complete_and_open_tail_intervals(self):
        log=("lavfi.freezedetect.freeze_start: 3.5\nfreeze_duration: 4\n"
             "lavfi.freezedetect.freeze_end: 7.5\nfreeze_start: 12\n"
             "silence_start: -0.06\nsilence_end: 20")
        self.assertEqual(edit_quality.intervals(log,"freeze",20),[[3.5,7.5],[12,20]])
        self.assertEqual(edit_quality.intervals(log,"silence",20),[[0,20]])

    def test_frozen_intervals_trim_but_keep_the_marker(self):
        parts=edit_quality.active_parts(0,34,[(13.8,18.7),(26.7,30.9)],12)
        self.assertEqual(len(parts),3)
        self.assertTrue(any(start<=12<=end for start,end in parts))
        self.assertLess(sum(end-start for start,end in parts),27)
        self.assertEqual(edit_quality.active_parts(0,20,[(4,10)],7),[(0,20)])

    def test_av_qa_checks_both_clip_boundaries(self):
        normal={"video_start":0,"audio_start":.01,"video_duration":24,"audio_duration":23.99}
        self.assertFalse(edit_quality.av_alignment(normal)["timing_warning"])
        self.assertTrue(edit_quality.av_alignment({**normal,"audio_start":.33})["timing_warning"])
        self.assertTrue(edit_quality.av_alignment({**normal,"audio_duration":23.7})["timing_warning"])

    def test_timeline_flags_replays_orphan_shots_and_offset_errors(self):
        timeline={"segments":[{"asset_id":"a","start":20,"end":23,"timeline_start":0},
                              {"asset_id":"a","start":21,"end":22,"timeline_start":3.3}]}
        concerns=edit_quality.timeline_concerns(timeline)
        self.assertEqual([item["clip"] for item in concerns],[2,2,2])

    def test_uncertain_temporal_lead_remains_reviewable_without_creating_short(self):
        asset={"id":"a","name":"source","path":"fixture.mkv"}
        cue={"asset_id":"a","at":20,"signal":"persistent change","strength":.7}
        event={"kind":"automation","subject":"Bronze Mixer","before":"Pipe beside machine","after":"Pipe in front",
               "selection":"review","reason":"Other frames do not establish a changed connection"}
        with (patch.object(footage_intel,"ranked_leads",return_value=[cue]),
              patch.object(footage_intel,"adaptive_review",return_value=([],[])),
              patch("studio.local_ai.vision_model",return_value="local-model"),
              patch("studio.local_ai._request",return_value={"models":[{"name":"local-model"}]}),
              patch("studio.temporal_events.review",return_value=event)):
            clips,report=footage_intel.inspect({"assets":[asset]},{"a":{"samples":20,"duration":100}},
                                             [],Path("."),lambda:False,lambda *_:None,vision=True)
        self.assertFalse(clips)
        self.assertEqual(report["corroborated_events"],0)
        self.assertEqual(report["sequence_supported_clips"],0)
        self.assertEqual(report["selection_counts"],{"review":1})
        self.assertEqual(report["discovery"][0]["subject"],"Bronze Mixer")


class FootageAnnotationTests(TestCase):
    def test_timestamp_parsing_and_pending_suggestions(self):
        self.assertEqual(annotations.seconds("1:02:03.5"),3723.5)
        with self.assertRaises(ValueError):
            annotations.seconds("0:80")
        dataset={}
        item=annotations.add_annotation(dataset,asset_id="scene",start="0:08",end="0:11",kind="automation",
                                        note="Model suggested placement",status="suggestion")
        with self.assertRaisesRegex(ValueError,"No independently confirmed"):
            annotations.score_confirmed(dataset,[],tolerance=2)
        annotations.confirm_annotation(dataset,item["id"],"Fixture reviewer",kind="false_positive",note="New angle only")
        self.assertEqual(item["proposal"]["event_kind"],"automation")
        self.assertEqual(item["status"],"human-confirmed")
        result=annotations.score_confirmed(dataset,[{"asset_id":"scene","at":9,"event_kind":"false_positive"}],
                                           tolerance=0,exhaustive=True)
        self.assertEqual((result["precision"],result["recall"]),(1,1))

    def test_only_explicit_positive_annotations_enter_editorial_candidates(self):
        dataset={}
        positive=annotations.add_annotation(dataset,asset_id="scene",start="0:08",end="0:18",
            kind="automation",note="Mixer installed",status="suggestion")
        self.assertEqual(annotations.confirmed_candidates(dataset,[{"id":"scene","kind":"video",
                                                                  "media":{"duration":100}}]),[])
        annotations.confirm_annotation(dataset,positive["id"],"Fixture reviewer")
        annotations.add_annotation(dataset,asset_id="scene",start=30,end=45,kind="false_positive",note="No change",
                                   status="human-confirmed",reviewer="Fixture reviewer")
        choices=annotations.confirmed_candidates(dataset,[{"id":"scene","kind":"video","media":{"duration":100}}])
        self.assertEqual([clip["human_annotation"] for clip in choices],[positive["id"]])

    def test_sequence_support_rejects_inferred_placement_or_unchanged_output(self):
        row={"status":"work_visible","observation":"A machine and pipes are visible","visible_cue":"none",
             "before_value":"","after_value":""}
        self.assertIsNone(visual.sequence_support(row))
        self.assertEqual(visual.sequence_support({**row,"visible_cue":"Block placed"})["cue"],"block placed")
        self.assertIsNone(visual.sequence_support({**row,"status":"outcome_visible",
            "visible_cue":"Output count changed","before_value":"18","after_value":"18"}))
