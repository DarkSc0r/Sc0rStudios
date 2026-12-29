from unittest import TestCase
from unittest.mock import patch

from studio import core, jobs, local_ai, media, style_reference


def asset(identifier, role, seconds=90, start=0, kind="audio"):
    return {"id": identifier, "role": role, "kind": kind,
            "recording_start_local": f"2026-01-01T10:00:{start:02d}",
            "media": {"duration": seconds, "audio_streams": 1}}


class ProductionInputTests(TestCase):
    def test_stem_selection_and_analysis_boundary(self):
        picture = asset("picture", "gameplay", kind="video")
        mic = asset("mic", "microphone", start=3)
        game = asset("game", "game_audio", start=2)
        data = {"assets": [picture, mic, game], "audio_sync": {"game:picture": {
            "timestamp_offset": 2, "offset": 2.5}}}
        self.assertEqual(core.gameplay_for(data, mic, 10), (picture, 3))
        self.assertEqual(media.gameplay_audio(data, picture, 10, 12), (game, 7.5))
        self.assertEqual(media.gameplay_audio(data, picture, 1, 2), (picture, 1))
        self.assertEqual(jobs.analysis_audio_sources(data), [picture, mic])
        data["assets"].append(asset("other-game", "game_audio"))
        self.assertIsNone(media.gameplay_audio(data, picture, 10, 12))

    def test_episode_duration_accepts_creator_budget_and_legacy_presets(self):
        self.assertEqual(core.episode_target_seconds("12 min"), 720)
        self.assertEqual(core.episode_target_seconds("standard"), 1080)
        self.assertEqual(core.episode_target_seconds("60 minutes"), 3600)
        self.assertEqual(core.episode_target_seconds("400 minutes"), 360)

    def test_shorts_exclude_unverified_visual_motion(self):
        lead = {"id":"lead","asset_id":"video","score":.78,"start":5,"end":18,
                "format":"short","requires_visual_review":True}
        marked = dict(lead, id="marked", marker={"label":"Potential Short"})
        self.assertEqual(media.short_candidates([lead, marked]), [marked])

    def test_vision_model_checks_capabilities_and_excludes_cloud_aliases(self):
        models = [{"name":"example-cloud","size":1},{"name":"configured","size":3},
                  {"name":"regular","size":2},{"name":"vision","size":4}]
        with (patch.object(core,"settings",return_value={"ollama_model":"configured"}),
              patch.object(local_ai,"installed_models",return_value=models),
              patch.object(local_ai,"_request",side_effect=[
                  {"capabilities":["completion"]}, {"capabilities":["completion"]},
                  {"capabilities":["vision"]}]) as request):
            self.assertEqual(local_ai.vision_model(), "vision")
        self.assertEqual([args.args[1]["model"] for args in request.call_args_list],
                         ["configured","regular","vision"])

    def test_measure_reference_coverage_and_overlap(self):
        spans = [{"source":"raw","source_start":15,"source_end":25,"cut_start":1,"cut_end":6},
                 {"source":"raw","source_start":22,"source_end":28,"cut_start":8,"cut_end":14}]
        result = style_reference.summarize(15, {"raw":60}, spans)
        self.assertEqual(result["median_shot_seconds"], 5.5)
        self.assertEqual(result["unmapped_seconds"], 4)
        self.assertEqual(result["unique_source_seconds"], {"raw":13})
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            style_reference.summarize(15, {"raw":60}, [spans[0],dict(spans[1],cut_start=5)])

