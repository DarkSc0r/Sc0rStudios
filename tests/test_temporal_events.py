from unittest import TestCase

from studio import annotations, editorial, event_sequences, style_import, temporal_events


class GameplayTemporalTests(TestCase):
    def test_installation_can_support_story_without_machine_output(self):
        evidence = dict(kind="automation", subject="lower pipe", before="Lower pipe ends at a gap",
                        during="A pipe segment is placed in the gap",
                        after="After rotation the new segment remains in the gap",
                        relationship="same_subject", change="persistent_physical_change",
                        action="connect", outcome_quote="")
        self.assertEqual(temporal_events.evaluate(evidence)["selection"], "supporting_clip")
        view_only = dict(evidence, change="uncertain")
        self.assertEqual(temporal_events.evaluate(view_only)["selection"], "review")
        wrong_subject = dict(evidence, subject="same_subject")
        self.assertEqual(temporal_events.evaluate(wrong_subject)["selection"], "review")
        machine = dict(evidence, kind="operation", change="measured_outcome", action="readout_changed")
        self.assertEqual(temporal_events.evaluate(machine)["selection"], "review")
        self.assertEqual(temporal_events.evaluate(dict(machine, outcome_quote="Buffer: 13 mB"))["selection"],
                         "outcome_to_review")

    def test_review_import_is_idempotent_and_preserves_human_changes(self):
        dataset = {}
        lead = dict(id="l1", asset_id="scene", at=16, frame_times=[10, 16, 19],
                    kind="operation", selection="review", before="Readout not visible")
        item, = annotations.import_temporal_suggestions(dataset, [lead])
        self.assertEqual(item["status"], "suggestion")
        self.assertEqual(item["start"], 10)
        self.assertEqual(item["temporal_observation"]["before"], "Readout not visible")
        annotations.confirm_annotation(dataset, item["id"], "Editor", kind="ordinary")
        self.assertEqual(annotations.import_temporal_suggestions(dataset, [lead]), [])
        self.assertEqual(item["event_kind"], "ordinary")
        self.assertEqual(item["proposal"]["event_kind"], "automation")

    def test_human_story_links_distant_phases_and_excludes_unverified_drafts(self):
        clips = [dict(id=phase, asset_id="a", start=start, end=start+8, label=phase,
                      confidence=.9, human_annotation=i+1, review_story="pipe-route", review_phase=phase)
                 for i, (phase, start) in enumerate(zip(event_sequences.PHASES, [10, 150, 800]))]
        sequence, = event_sequences.group_sequences(clips)
        self.assertTrue(sequence["complete_arc"])
        segment = dict(candidate_id="process", asset_id="a", start=150, end=158, timeline_start=8,
                       requires_visual_review=True, narration="The pipe completed the quest")
        slot, = editorial.recording_slots({"segments": [segment]}, clips)
        self.assertEqual(slot["suggested"], "")
        self.assertEqual(slot["timeline_start"], 8.5)
        self.assertEqual(slot["source_end"], 158)

    def test_narration_excerpt_cannot_reorder_or_add_transcript_claims(self):
        evidence = ["Transcript: I connected the pipes. The gauge still reads empty."]
        self.assertTrue(editorial.transcript_excerpt("The gauge still reads empty.", evidence))
        self.assertFalse(editorial.transcript_excerpt("The gauge reads full.", evidence))
        self.assertFalse(editorial.transcript_excerpt("I connected the gauge.", evidence))

    def test_exchange_round_trip_preserves_cuts_at_frame_resolution(self):
        shots = [{"asset_id":"a","start":10.19,"end":15.29,"timeline_start":0},
                 {"asset_id":"b","start":40,"end":45.113,"timeline_start":5.1}]
        edl, mapping = style_import.export_edl({"segments":shots}, 30)
        cuts = style_import.edl_cuts(edl, 30, mapping["reels"], mapping["timeline_start"])
        self.assertEqual(len(cuts), 2)
        self.assertEqual(cuts[0]["cut_end"], cuts[1]["cut_start"])
        for shot, cut in zip(shots, cuts):
            self.assertAlmostEqual(shot["start"],cut["source_start"],delta=1/30)
            self.assertAlmostEqual(shot["end"],cut["source_end"],delta=1/30)
