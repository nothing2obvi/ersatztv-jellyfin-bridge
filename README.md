> **Vibecoded project**
>
> This project was developed primarily through AI-assisted coding (vibecoding) for a personal self-hosted environment.
>
> **Tested with ErsatzTV:** integration verification is pending for this migration. The installed ErsatzTV Legacy version at migration was 26.15.0; an installed version alone is not a compatibility test.
>
> It works in its own environment, but has not been extensively tested across other configurations or versions. Use at your own discretion.

# ersatztv-jellyfin-bridge

**Disclaimer**: This project was vibe-coded with Codex. However, I use it all the time.

## What This Does and Why

Jellyfin mistakes ErsatzTV streams for having a 20 Mbps bitrate even when the
actual bitrate is lower, including when the streams pass through Dispatcharr.
Until [Jellyfin issue #16230](https://github.com/jellyfin/jellyfin/issues/16230)
is fixed, this is a band-aid solution.

The bridge reads an M3U playlist and proxies streams with bitrate metadata Jellyfin
can read. It can measure bitrates automatically or inject configured bitrate hints
without probing the upstream stream.

The bridge **remuxes, without transcoding**: FFmpeg copies the original encoded
video and audio into a fragmented MP4 container and adds standard bitrate hints. It does not
re-encode the audio or video, so there is no quality loss from the bridge.
Jellyfin may remux the output again for clients, or transcode if client codec
support or playback settings require it.

In my experience, Jellyfin uses Direct Play with this bridge as long as the streams stay below the bitrate limits you set in Jellyfin.

## Important Notes

- Temporary upstream failures during probing or playback startup are retried
  twice, with one- and two-second delays. This may extend startup time when the
  upstream is unavailable; active playback is not restarted.

- `bitrate_mode: auto` (default) probes the input, measures missing bitrates, and
  caches results for five minutes. First playback may take longer. If a cached
  result expires and probing fails, the bridge reuses the stale cached result.
- `ffmpeg_input_timeout_seconds: 30` sets FFmpeg input network I/O timeout in seconds (default: 30). This does not change FFprobe timeouts.
- `ffmpeg_analyzeduration_seconds: 1` caps FFmpeg input analysis duration (default: 1 second).
- `ffmpeg_probesize_bytes: 1000000` caps input inspection data (default: 1 MB). Raise either value if streams lose audio/video tracks or fail to initialize.
- Startup timing diagnostics appear in logs: FFmpeg time to initial media output, request-to-first-byte, and time to first bytes delivered. These are bridge-side measurements, **not** Jellyfin client playback time.
- `log_playback_bitrate: true` (default) logs measured output bitrate and advertised
  video/audio hints **once per playback**, after at least 10 seconds of media.
  The measurement uses FFmpeg's output bytes and media timestamps, includes container
  overhead, and is an average of that opening sample. Short sessions may end before
  a report is available. A background reader starts after the first bytes are sent;
  this adds no probe or measurement wait before playback. It does not change the
  advertised hints. Set `log_playback_bitrate: false` and restart to disable this
  diagnostic and restore the previous FFmpeg command. No absolute zero-overhead
  guarantee is possible.
- `bitrate_mode: fixed` skips FFprobe entirely, using `video_bitrate` and
  `audio_bitrate` from `config.yml`. This avoids probe-related 502 errors and can
  reduce startup delay, but FFmpeg can still fail if the source is unavailable.
- `bitrate_mode: fallback` tries probing first and uses the configured bitrates
  if no cached or measurable result is available. Probe retries/timeouts still
  affect startup latency.
- Configured bitrates are **bits per second** (e.g. `6000000` = 6 Mbps),
  written as MP4 `btrt` bitrate hints (or `BPS` tags with NUT output). They **do not** control
  the actual output bitrate or re-encode content. Incorrect hints may affect
  Jellyfin's bitrate-limit and playback decisions. Use realistic values.
- Set `bitrate_cache_seconds: 0` to keep each channel's first successful bitrate
  until the bridge restarts. **Use with caution:** bitrate can change between
  programs, so the cached value may become inaccurate and cause incorrect
  playback decisions near your Jellyfin bitrate limits. The cache is in memory
  and is cleared on restart.
- Output defaults to fragmented MP4 (`output_container: mp4`) for broader Direct Play
  compatibility. Input can remain MPEG-TS in ErsatzTV and Dispatcharr. Direct Play
  still depends on client codec support, bitrate limits, and playback settings.
- After upgrading from NUT, refresh Jellyfin's Live TV guide/channel data so it
  reloads the M3U with `.mp4` URLs. Old `.nut` URLs continue serving legacy NUT.
- Set `output_container: nut` to restore the previous output for codecs or clients
  that do not work with fragmented MP4. Allow remuxing for clients that need it.
- Only HTTP(S) inputs are supported. Subtitles (unless burned-in), data tracks, and per-channel
  HTTP header options are not forwarded.
- Run on a trusted LAN; the proxy has no authentication.
- Keep your real URLs in `config.yml`, which is excluded from Git and the image.

## How to Use

Copy `config.example.yml` to `config.yml`. Set `m3u_url` to your upstream playlist
and `public_url` to the bridge address reachable from Jellyfin, using port 8121.
For probe-free playback, set `bitrate_mode: fixed`, `video_bitrate: 6000000`,
and `audio_bitrate: 192000` (adjust to match your channels).
`auto` is the default and preserves the previous configuration behavior.

Create `docker-compose.yml`:

```yaml
services:
  ersatztv-jellyfin-bridge:
    image: ghcr.io/nothing2obvi/ersatztv-jellyfin-bridge:latest
    ports:
      - "8121:8121"
    volumes:
      - ./config.yml:/app/config.yml:ro
    restart: unless-stopped
    init: true
```

Run `docker compose up -d`, then add
`http://YOUR-BRIDGE-HOST:8121/playlist.m3u` as an M3U tuner in Jellyfin.
Restart the container after changing configuration.


## Continuous-channel startup alignment

For continuous MPEG-TS channels with H.264 video and ADTS AAC audio, set
`keyframe_aligned_channels` to a list of channel keys taken from their bridge
playlist URLs. The default is an empty list; other channels retain their original
input handling. This setting does not change output URLs or bitrate hints.

Each opted-in session waits for PAT/PMT and a video random-access point before
remuxing. Earlier AAC frames are discarded at ADTS frame boundaries. The first
retained audio PES keeps that frame's original timestamp; remaining encoded audio
and video are copied without reencoding or a fixed audio offset. Audio PES packets
are repacketized with continuous transport counters. Storage is bounded to the
current and most recent complete AAC PES per track, transport tables and a partial
TS packet. Startup waits up to 15 seconds for a keyframe, with a 30-second upstream
read timeout. The internal aligned input route accepts loopback connections only.
Multi-packet PAT/PMT, audio-PCR clocks, LATM and non-AAC audio are not supported by
this opt-in path. Use it only with the stated source profile, not general IPTV.

Why this is needed: joining a stream mid-GOP can leave audio preceding the first
usable video keyframe in fragmented MP4, or fail video parameter discovery. Raising
FFmpeg analysis limits does not remove that leading audio. Each reader gets an
independent startup boundary; no shared broadcast process is restarted or sought.
The wait ends at the next keyframe, rather than adding a fixed playback delay.

Run `python -m unittest -v test_bridge test_join` with FFmpeg/FFprobe installed.
Regression fixtures measure decoded flash/tone alignment after mid-GOP joins,
check startup track gaps, encoded AAC preservation, timestamp wraparound, bounded
storage and external access rejection. Captured concurrent source streams also
retain matching packet timestamp differences across readers. These checks do not
replace playback verification on a particular Android TV or Fire TV device.

Deployment verification (December 16, 2026): 33 bridge regression checks passed
with FFmpeg 8.0.1, including flash/tone fixtures with music present and absent.
Measured onset error was at most 1 ms at 1 ms resolution. Sustained concurrent
source captures, a throttled reader and rapid joins/disconnections preserved media
packet cadence and relative timing. The operator confirmed that the original and
newly joined Jellyfin Android TV / Fire TV viewers stayed synchronized. This does
not establish compatibility with every client or upstream stream format.

## Releases

The public repository mirrors the canonical application implementation. Releases verify source and dependency parity with an existing AMD64/ARM64 image before assigning version tags to that immutable image index. The image builder maintains `latest`; public releases never rebuild or overwrite it. See `release-image.json` for the selected image digest.
