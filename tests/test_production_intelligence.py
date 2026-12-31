from unittest import TestCase

from studio import creative_review,draft_captions,media,sequence_intelligence,temporal_events


class ProductionIntelligenceTests(TestCase):
    def test_visual_context_needs_diverse_active_phases_and_rejects_recurrence(self):
        phases=[{"activity":.4,"sweeping":.1,"luma":100} for _ in range(3)]
        window={"start":10,"end":28,"signals":[{}],
                "visual_sequence":{"phases":phases,"separation":[.12,.09,.16]}}
        index={"states":[[12,"active",.1],[16,"active",.09]],"duration":60}
        self.assertEqual(sequence_intelligence.evaluate(window,index),"")
        phases[0]["luma"]=20
        self.assertIn("Dark",sequence_intelligence.evaluate(window,index))
        phases[0]["luma"]=100
        index["states"]=[[12,"recurrent",.1],[16,"recurrent",.09]]
        self.assertIn("Repeated",sequence_intelligence.evaluate(window,index))

    def test_context_extension_demands_active_measured_source_edges(self):
        window={"start":19,"end":41}
        state={"duration":65,"states":[[12,"active",.1],[16,"active",.1],[44,"active",.1],[48,"still",.01]]}
        self.assertEqual(sequence_intelligence.context_bounds(state,window),(12,41))

    def test_crafting_and_exploration_require_specific_visible_readout(self):
        row={"kind":"crafting","subject":"Wooden pickaxe","relationship":"same_subject",
             "before":"The output slot is empty","during":"The recipe is arranged","after":"The completed pickaxe appears",
             "change":"measured_outcome","action":"recipe_output","outcome_quote":"Wooden Pickaxe"}
        self.assertEqual(temporal_events.evaluate(row)["selection"],"outcome_to_review")
        self.assertEqual(temporal_events.evaluate({**row,"outcome_quote":""})["selection"],"review")
        self.assertEqual(temporal_events.evaluate({**row,"kind":"exploration"})["selection"],"review")

    def test_distinct_short_list_avoids_clusters_and_unverified_duplicates(self):
        def shot(key,start,score,context=False):
            return {"id":key,"asset_id":"v","start":start,"end":start+17,"score":score,
                    "format":"short","label":"Storage inspection" if not context else "Visual review",
                    "visual_context":context,"requires_visual_review":context}
        result=media.short_candidates([shot("marked",20,.9),shot("same-story",54,.85),
                                       shot("review",120,.77,True),shot("review2",240,.74,True)])
        self.assertEqual([item["id"] for item in result],["marked","review"])

    def test_creator_review_keeps_unresolved_opening_and_payoff(self):
        plan={"segments":[{"candidate_id":"x","start":5,"end":14,"requires_visual_review":True}]}
        report=creative_review.assess(plan,[{"id":"x","requires_visual_review":True}],[])
        self.assertEqual(report["review_seconds"],9)
        self.assertTrue(report["requires_creator_review"])
        self.assertTrue(any("payoff" in item for item in report["findings"]))

    def test_reviewed_caption_fix_omits_subsecond_flashes(self):
        self.assertIsNone(draft_captions.tracks({"fps":30},[
            {"asset":"v","start":10,"end":39,"caption":"Look"},
        ]))

class NarrationBridgeTests(TestCase):
    def test_creator_take_uses_final_picture_position_and_checks_available_time(self):
        from pathlib import Path
        from unittest.mock import patch
        from studio import draft_audio,cut_playback
        recording=Path("fixture")/"Voiceovers"/"take.wav"
        project={"id":"fixture","voice_blocks":[{"candidate_id":"story","recording":str(recording)}]}
        cut={"fps":30,"tracks":[{"id":"v","kind":"picture","clips":[
            {"asset":"video","id":"shot","candidate_id":"story","at":30,"in":90,"out":180},
        ]}]}
        with patch.object(draft_audio.core,"project_path",return_value=Path("fixture")), \
                patch.object(draft_audio.media,"voice_file",return_value=recording), \
                patch.object(draft_audio.core,"file_metadata",return_value={"duration":2,"audio_streams":1}):
            assets,tracks,warnings=draft_audio.creator_narration(project,cut)
        self.assertEqual(warnings,[])
        narration=tracks[0]["clips"][0]
        self.assertEqual((narration["at"],narration["in"],narration["out"]),(36,0,60))
        self.assertEqual(len(cut_playback.audible_clips({"tracks":tracks},False,assets)),1)
        self.assertEqual(cut_playback.audible_clips({"tracks":tracks},False),[])

    def test_early_ending_marker_does_not_become_a_late_payoff(self):
        from studio import draft_production
        opening={"candidate_id":"a","asset_id":"v","start":5,"end":15,"label":"Episode Ending"}
        setup={"candidate_id":"b","asset_id":"v","start":70,"end":80,"label":"Context"}
        later={"candidate_id":"c","asset_id":"v","start":175,"end":189,"label":"Gameplay"}
        plan={"segments":[opening,setup,later]}
        draft_production.place_hook(plan,[])
        self.assertEqual([row["candidate_id"] for row in plan["segments"]],["a","b","c"])
        report=creative_review.assess(plan,[{"id":"a","marker":{"label":"Episode Ending"}}],[])
        self.assertIn("No explicit setup was verified. Check whether a viewer can understand the starting state.",report["findings"])
        self.assertIn("The visible payoff is unconfirmed. Review the ending before claiming a completed objective.",report["findings"])

class AutomaticRepairTests(TestCase):
    def test_cutting_freeze_splits_visible_source_and_keeps_original(self):
        from studio import draft_repair
        original={"fps":30,"automatic":True,"tracks":[{"kind":"picture","clips":[
            {"asset":"vid","id":"picture-1","candidate_id":"event","at":0,"in":300,"out":900},
        ]}]}
        updated=draft_repair.trim_holds(original,[(2,5.2)])
        clips=updated["tracks"][0]["clips"]
        self.assertEqual([(row["at"],row["in"],row["out"]) for row in clips],[(0,300,360),(60,456,900)])
        self.assertEqual(updated["automatic_repair_frames"],96)
        self.assertEqual(original["tracks"][0]["clips"][0]["out"],900)
        self.assertIsNone(draft_repair.trim_holds({**original,"automatic":False},[(2,6)]))

    def test_sequence_rejects_out_of_order_timestamps(self):
        times=[x*.5 for x in range(24)]
        times[4]=times[3]
        self.assertEqual(sequence_intelligence.visual_phases(times,[bytes(36)]*24,(6,6)),{})
