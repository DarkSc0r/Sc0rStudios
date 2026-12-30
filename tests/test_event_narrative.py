from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from studio import core, editorial, event_eval, event_sequences, footage_intel, style_import


def marked(identity, label, start, end):
    return {"id":identity,"asset_id":"game","label":label,"start":start,"end":end,"confidence":.95,
            "score":.8,"marker":{"label":label,"offset":(start+end)/2},"evidence":[],"format":"episode"}


class NarrativeSequenceTests(TestCase):
    def test_group_counts_only_authored_ordered_phases(self):
        clips=[marked("setup","Furnace setup",0,8),marked("process","Furnace progress",11,18),
               marked("result","Furnace showcase",20,27),marked("other","Gardening showcase",29,36)]
        sequences=event_sequences.group_sequences(clips)
        self.assertEqual(len(sequences),2)
        self.assertTrue(sequences[0]["complete_arc"])
        self.assertFalse(sequences[1]["complete_arc"])
        review=editorial.arc_review({"segments":[{"candidate_id":key} for key in ("setup","result")]},sequences)
        self.assertEqual(review["complete_arcs"],0)
        self.assertEqual(review["payoff_sequences"],1)

    def test_dense_transient_requires_visible_return_and_stable_picture(self):
        width,height=event_sequences.DENSE_DIMENSIONS
        quiet=bytes([30])*(width*height)
        active=bytearray(quiet)
        for row in range(1,18):
            for col in range(2,34,2):
                active[row*width+col]=210
        times=[index*.5 for index in range(8)]
        events=event_sequences.interface_excursions(times,[quiet,quiet,bytes(active),bytes(active),quiet,quiet,quiet,quiet])
        self.assertEqual([event["at"] for event in events],[1.0])
        self.assertFalse(event_sequences.interface_excursions(times,[quiet,quiet,*[bytes(active)]*6]))

    def test_dense_schedule_preserves_marker_pivot_and_budget(self):
        indexes={"game":{"duration":200}}
        clips=[marked("a","Important Progress",60,80),marked("b","Potential Short",140,158)]
        options=event_sequences.rescans(indexes,clips,[{"asset_id":"game","at":72},{"asset_id":"game","at":24}],limit=2)
        self.assertEqual([(item["center"],item["origin"]) for item in options],
                         [(70.0,"creator marker"),(24,"persistent visual cue")])

    def test_approved_reference_timing_changes_edit_without_removing_marker(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(core,"DATA",Path(tmp)):
            style_import.save_profile("Example editor",{"mapped_fraction":.95,"clip_count":8,"median_shot_seconds":12},
                                      {},confirmed=True)
            limit=style_import.approved_shot_seconds("Example editor")
            clip=editorial.editorial_trim(marked("payoff","Furnace showcase",10,44),limit)
            self.assertEqual(clip["end"]-clip["start"],12)
            self.assertLessEqual(clip["start"],clip["marker"]["offset"])
            self.assertGreaterEqual(clip["end"],clip["marker"]["offset"])
            with self.assertRaises(ValueError):
                style_import.approved_shot_seconds("Unapproved")

    def test_creator_marker_scores_do_not_treat_other_events_as_errors(self):
        annotations=event_eval.creator_anchors([{"kind":"HOTKEY","asset_id":"game","offset":20,
                                                "confidence":.95,"label":"Important Progress"}])
        hits=[{"asset_id":"game","at":21},{"asset_id":"game","at":100}]
        result=event_eval.measured_events(annotations,hits,tolerance=5)
        self.assertEqual(result["label_coverage"],1)
        self.assertIsNone(result["precision"])
        self.assertIsNone(result["recall"])
        labels=[{**annotations["labels"][0],"event_kind":"quest","start":20,"end":21},
                {**annotations["labels"][0],"event_kind":"quest","start":21,"end":22}]
        dataset={**annotations,"labels":labels,"scope_exhaustive":True}
        result=event_eval.measured_events(dataset,[{**hits[0],"event_kind":"quest"}],tolerance=0,classify=True)
        self.assertEqual((result["precision"],result["recall"]),(1,.5))

    def test_adaptive_cue_can_refine_nearby_coarse_lead_without_double_review(self):
        assets={"game":{"id":"game"}}
        indexes={"game":{"duration":120}}
        original=[{"asset_id":"game","at":40}]
        points=[{"at":41,"strength":.2},{"at":42,"strength":.1}]
        with patch.object(event_sequences,"scan_window",return_value={"sample_count":18,"signals":points}):
            refined,_=footage_intel.adaptive_review(assets,indexes,[],original,Path("."),lambda:False)
        self.assertEqual([(lead["at"],lead["refines_at"]) for lead in refined],[(41,40)])
