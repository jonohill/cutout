import asyncio

import pytest

from cutout.worker import ffmpeg
from cutout.worker.ffmpeg import (
    _aac_quality_args,
    _build_filtergraph,
    _output_sample_rate,
)


@pytest.mark.parametrize(
    ("source_rate", "expected"),
    [
        (96_000, 48_000),
        (48_000, 48_000),
        (44_100, 44_100),
        (22_050, 44_100),
        (None, 48_000),
    ],
)
def test_xhe_sample_rate_is_44k1_or_48k(source_rate, expected):
    assert _output_sample_rate("libfdk_xhe_aac", source_rate) == expected


@pytest.mark.parametrize(
    ("source_rate", "expected"),
    [(48_000, 32_000), (22_050, 22_050), (None, 32_000)],
)
def test_aac_sample_rate_is_capped(source_rate, expected):
    assert _output_sample_rate("libfdk_aac", source_rate) == expected


@pytest.mark.parametrize(("channels", "kbps"), [(1, 24), (2, 32), (6, 32)])
def test_xhe_default_bitrate_by_channels(channels, kbps):
    assert _aac_quality_args("libfdk_xhe_aac", None, channels) == ["-b:a", f"{kbps}k"]


def test_configured_bitrate_overrides_xhe_default():
    assert _aac_quality_args("libfdk_xhe_aac", 40, 1) == ["-b:a", "40k"]


_LIMIT = "aresample=44100,alimiter=limit=1:level=disabled:latency=1[aout]"


def test_filtergraph_is_unlimited_by_default():
    assert _build_filtergraph([(0, None)]) == (
        "[0:a]atrim=start=0,asetpts=PTS-STARTPTS[aout]"
    )
    assert _build_filtergraph([(0, 10), (20, None)]).endswith(
        "[a0][a1]concat=n=2:v=0:a=1[aout]"
    )


@pytest.mark.parametrize("segments", [[(0, None)], [(0, 10), (20, None)]])
def test_filtergraph_limits_last_after_resampling(segments):
    graph = _build_filtergraph(segments, limit_at_rate=44_100)
    assert graph.endswith(f";[cut]{_LIMIT}")
    assert graph.count("[aout]") == 1
    assert graph.count("[cut]") == 2


@pytest.mark.parametrize(
    ("codec", "encoder", "rate"),
    [("aac", "libfdk_aac", 32_000), ("xhe-aac", "libfdk_xhe_aac", 44_100)],
)
def test_movie_timescale_is_output_sample_rate(
    monkeypatch, tmp_path, codec, encoder, rate
):
    calls: list[list[str]] = []

    async def fake(value):
        return value

    async def run(*args):
        calls.append(list(args))
        return b""

    monkeypatch.setattr(ffmpeg, "probe_duration", lambda _: fake(3600.0))
    monkeypatch.setattr(ffmpeg, "_probe_audio", lambda _: fake((44_100, 2)))
    monkeypatch.setattr(ffmpeg, "_probe_has_cover", lambda _: fake(True))
    monkeypatch.setattr(ffmpeg, "_aac_encoder", lambda _: fake(encoder))
    monkeypatch.setattr(ffmpeg, "_run", run)
    monkeypatch.setattr(ffmpeg.os, "replace", lambda *_: None)

    chapters = [{"start": 0, "end": 3600, "title": "all", "is_ad": False}]
    asyncio.run(
        ffmpeg.cut_audio(tmp_path / "src", tmp_path / "dst", chapters, codec=codec)
    )

    final = calls[-1]
    i = final.index("-movie_timescale")
    assert final[i + 1] == str(rate)
