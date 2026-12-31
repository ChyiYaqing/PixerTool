"""What this Mac is playing, whichever app plays it. Pixer Hub apps get it from ctx.now_playing().

macOS has no public interface for this. osascript, which macOS ships, may read the private MediaRemote
framework, so a macOS update can break it; read() then raises PixerError.
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from typing import Optional

from pixer import PixerError

__all__ = ["NowPlaying", "SAMPLE", "read"]

_SCRIPT = """
function run() {
  $.NSBundle.bundleWithPath('/System/Library/PrivateFrameworks/MediaRemote.framework').load;
  const request = $.NSClassFromString('MRNowPlayingRequest');
  if (request.isNil()) throw new Error('MRNowPlayingRequest is missing');
  const item = request.localNowPlayingItem;
  if (item.isNil()) return 'null';
  const info = item.nowPlayingInfo;
  const text = key => ObjC.unwrap(info.objectForKey('kMRMediaRemoteNowPlayingInfo' + key)) || '';
  return JSON.stringify({
    title: text('Title'), artist: text('Artist'), album: text('Album'),
    playing: Boolean(request.localIsPlaying),
    source: ObjC.unwrap(request.localNowPlayingPlayerPath.client.bundleIdentifier) || '',
  });
}
"""


@dataclass(frozen=True)
class NowPlaying:
    title: str
    artist: str  # empty when the player gives none, as for many videos
    album: str
    playing: bool  # False while paused
    source: str  # the player's bundle identifier, such as com.apple.Music


SAMPLE = NowPlaying("Clair de Lune", "Claude Debussy", "Suite bergamasque", True, "com.apple.Music")  # for previews


def read() -> Optional[NowPlaying]:
    """What is playing or paused now, or None when no player is active."""
    if sys.platform != "darwin":
        raise PixerError("reading what is playing needs macOS")
    try:
        done = subprocess.run(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", _SCRIPT],
            capture_output=True, encoding="utf-8", timeout=5, check=True,
        )
        playing = json.loads(done.stdout)
        return NowPlaying(**playing) if playing else None
    except subprocess.CalledProcessError as exc:
        raise PixerError(f"cannot read what is playing: {exc.stderr.strip()}") from None
    except subprocess.TimeoutExpired:  # its own message holds the whole script
        raise PixerError("cannot read what is playing: osascript timed out") from None
    except (OSError, ValueError, TypeError) as exc:
        raise PixerError(f"cannot read what is playing: {exc}") from None
