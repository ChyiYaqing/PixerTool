"""Read what this Mac is playing, with osascript replaced."""

import json
import subprocess
import unittest
from unittest import mock

from pixer import PixerError, nowplaying

SONG = {"title": "晴天", "artist": "周杰伦", "album": "叶惠美", "playing": False, "source": "com.apple.Music"}


class NowPlayingTests(unittest.TestCase):
    def read(self, platform="darwin", **result):
        with mock.patch.object(nowplaying.sys, "platform", platform), \
                mock.patch.object(nowplaying.subprocess, "run", **result):
            return nowplaying.read()

    def test_a_song_and_no_player(self):
        done = subprocess.CompletedProcess([], 0, json.dumps(SONG), "")
        self.assertEqual(self.read(return_value=done), nowplaying.NowPlaying(**SONG))
        self.assertIsNone(self.read(return_value=subprocess.CompletedProcess([], 0, "null\n", "")))

    def test_a_failure_is_not_silence(self):
        failures = (
            {"side_effect": subprocess.CalledProcessError(1, "osascript", stderr="MRNowPlayingRequest is missing")},
            {"side_effect": subprocess.TimeoutExpired("osascript", 5)},
            {"return_value": subprocess.CompletedProcess([], 0, "not JSON", "")},
        )
        for failure in failures:
            with self.subTest(failure=failure), self.assertRaisesRegex(PixerError, "cannot read"):
                self.read(**failure)
        with self.assertRaisesRegex(PixerError, "^cannot read what is playing: osascript timed out$"):
            self.read(side_effect=subprocess.TimeoutExpired(["osascript", "script"], 5))
        with self.assertRaisesRegex(PixerError, "needs macOS"):
            self.read(platform="linux", side_effect=AssertionError)


if __name__ == "__main__":
    unittest.main()
