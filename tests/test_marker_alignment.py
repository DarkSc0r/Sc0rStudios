import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import core, media


class MarkerAlignmentTests(unittest.TestCase):
    def test_reimport_can_supply_missing_clock_without_rescanning_and_enable_short(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "clean-gameplay.mkv"
            source.write_bytes(b"unchanged synthetic recording")
            marker = root / "markers.txt"
            marker.write_text("EVENT:START STREAM @ 2026-01-01 11:30:00\n"
                              "EVENT:START RECORDING @ 2026-01-01 12:00:00\n"
                              "HOTKEY:Potential Short @ 2026-01-01 12:00:12\n"
                              "0:00:12 Record Time Marker\n", encoding="utf8")
            stat = source.stat()
            recording = {"id":"video","path":str(source),"kind":"video","role":"clean","name":source.name,
                         "fingerprint":"existing","file_stamp":[stat.st_size,stat.st_mtime_ns],
                         "media":{"duration":60}}
            data = {"assets":[recording,{"kind":"marker","path":str(marker),"fingerprint":"markers"}]}
            self.assertIn("No valid recording start",core.match_markers(data)[0]["reason"])
            with (patch.object(core,"project",return_value=data),
                  patch.object(core,"save_project") as save,
                  patch.object(core,"file_metadata",side_effect=AssertionError("unchanged media was rescanned"))):
                core.add_paths("episode",[str(source)],{str(source):"2026-01-01 12:00:00"})
            save.assert_called_once_with(data)
            self.assertEqual(source.read_bytes(),b"unchanged synthetic recording")
            match = core.match_markers(data)[0]
            self.assertEqual((match["asset_id"],match["offset"],match["stream_seconds"]),("video",12,1812))
            with patch.object(core,"settings",return_value={}):
                self.assertEqual(len(media.short_candidates(core.candidates(data))),1)

    def test_marker_outside_recording_is_not_converted_to_zero_length_candidate(self):
        event = {"kind":"HOTKEY","label":"Potential Short","at_local":"2026-01-01 12:00:11"}
        data = {"assets":[{"id":"video","kind":"video","recording_start_local":"2026-01-01 12:00:00",
                           "media":{"duration":10}},{"kind":"marker","path":"markers.txt"}]}
        with patch.object(core,"parse_infowriter",return_value={"events":[event]}):
            result = core.match_markers(data)[0]
        self.assertIsNone(result["asset_id"])
        self.assertIn("outside recorded ranges",result["reason"])
