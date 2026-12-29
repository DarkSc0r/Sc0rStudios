from pathlib import Path
from types import SimpleNamespace
import json
import unittest
from unittest.mock import patch

from studio import core


class AudioStemTests(unittest.TestCase):
    def test_track_ordinals_exclude_non_audio_streams(self):
        raw={"streams":[{"index":0,"codec_type":"video","width":1280,"height":720},
                        {"index":1,"codec_type":"audio","codec_name":"aac","tags":{"title":"Game"}},
                        {"index":4,"codec_type":"audio","codec_name":"aac","tags":{"title":"Mic"}}],
             "format":{"duration":"3"}}
        with (patch.object(core,"FFPROBE",Path(__file__)),
              patch.object(core,"run_capture",return_value=SimpleNamespace(returncode=0,stdout=json.dumps(raw)))):
            details=core.probe(Path(__file__))
        self.assertEqual(details["audio_streams"],2)
        self.assertEqual([(v["ordinal"],v["stream_index"],v["title"]) for v in details["audio_tracks"]],
                         [(0,1,"Game"),(1,4,"Mic")])

    def test_analysis_and_sync_tracks_are_independent_and_validated(self):
        asset={"media":{"audio_streams":2},"analysis_audio_track":1}
        self.assertEqual(core.audio_track(asset,"analysis"),1)
        self.assertEqual(core.audio_track(asset,"sync"),0)
        for invalid in (None,-1,2,True,"1"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                core.audio_track({**asset,"analysis_audio_track":invalid},"analysis")
