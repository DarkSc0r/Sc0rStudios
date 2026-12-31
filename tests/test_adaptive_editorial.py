from unittest import TestCase

from studio import adaptive_editor,creative_brief,creative_techniques


def clip(key,label,*,evidence=(),confidence=.6,visual_review=False):
    return {"id":key,"asset_id":"source","start":12,"end":26,"label":label,"format":"episode",
            "evidence":list(evidence),"confidence":confidence,"requires_visual_review":visual_review}


class AdaptiveEditorialTests(TestCase):
    def test_content_and_evidence_change_priorities(self):
        footage=[clip("one","Inventory demonstration",evidence=["Transcript: Open the inventory and select the slot."])]
        tutorial=creative_brief.generate({"editorial_options":{"objective":"Tutorial to demonstrate inventory"}},footage,180,{})
        highlights=creative_brief.generate({"mode":"funny"},footage,180,{})
        self.assertEqual(tutorial["content_type"],"tutorial")
        self.assertGreater(tutorial["priorities"]["information"],highlights["priorities"]["information"])
        self.assertGreater(highlights["priorities"]["entertainment"],tutorial["priorities"]["entertainment"])
        self.assertEqual(tutorial["intensity"],"restrained")
        self.assertEqual(highlights["intensity"],"energetic")

    def test_story_importance_does_not_change_detection_confidence(self):
        explanation=clip("explain","Inventory explanation",evidence=["Transcript: The first slot is the input."],confidence=.59)
        unrelated=clip("other","Fast landscape travel",confidence=.96,visual_review=True)
        brief=creative_brief.generate({"editorial_options":{"objective":"Tutorial: inventory explanation"}},[explanation,unrelated],60,{})
        ranked,summary=adaptive_editor.rank([unrelated,explanation],brief,{},[])
        self.assertEqual(ranked[0]["id"],"explain")
        decision=next(row for row in summary if row["candidate_id"]=="explain")
        self.assertEqual(decision["detection_confidence"],.59)
        self.assertGreater(decision["priorities"]["information"],brief["priorities"]["information"])
        self.assertEqual(decision["intensity"],"restrained")

    def test_feedback_is_scoped_to_supplied_project_records(self):
        shots=[clip("one","One"),clip("two","Two")]
        brief=creative_brief.generate({},shots,60,{})
        kept,decisions=adaptive_editor.rank(shots,brief,{},[{"candidate_id":"one","action":"reject"}])
        self.assertEqual([row["id"] for row in kept],["two"])
        self.assertTrue(decisions[0]["excluded_by_creator"])
        self.assertEqual(len(adaptive_editor.rank(shots,brief,{},[])[0]),2)

    def test_creator_weights_and_technique_statuses(self):
        sample=dict(zip(creative_brief.CATEGORIES,[41,23,16,12,8,0]))
        brief=creative_brief.generate({"creative_brief_overrides":{"priorities":sample}},[],120,{})
        self.assertEqual(brief["priorities"]["entertainment"],.41)
        self.assertEqual(brief["priorities"]["originality"],0)
        for invalid in (float("inf"),True,-1):
            with self.assertRaises(ValueError):
                creative_brief.validate_overrides({"priorities":{**sample,"entertainment":invalid}})
        self.assertEqual(creative_techniques.catalog()["timelapse"]["status"],"proposed")
        self.assertEqual(creative_techniques.catalog()["jump_cut"]["status"],"implemented")
