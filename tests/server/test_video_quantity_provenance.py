import pytest

from tokenflash.schemas.model_usage import USAGE_QUANTITY_MAX
from tokenflash.schemas.videos import VideoUsageJob
from tokenflash.server.metrics_collector import (
    ModelUsageMetrics,
    _build_metered_video_metric,
)


@pytest.mark.parametrize(
    "count,duration,count_basis,duration_basis",
    [
        (2, 12000, "upstream_reported", "upstream_reported"),
        (0, 6000, "request_fallback", "reported_duration_request_count"),
        (2, None, "upstream_reported", "request_duration_reported_count"),
        (0, None, "request_fallback", "request_fallback"),
    ],
)
def test_equal_quantities_have_distinct_sources(
    count, duration, count_basis, duration_basis
):
    job = VideoUsageJob(
        job_key="fixture",
        model="demo",
        requested_count=2,
        requested_duration_ms=6000,
        requested_width=512,
        requested_height=768,
    )
    resolved = _build_metered_video_metric(
        ModelUsageMetrics(model="demo", media_count=count, output_duration_ms=duration),
        job,
    )
    assert (
        resolved.media_count,
        resolved.output_duration_ms,
        resolved.media_width,
        resolved.media_height,
    ) == (2, 12000, 512, 768)
    evidence = resolved._video_quantity_provenance
    assert (
        evidence.count_basis,
        evidence.duration_basis,
        evidence.resolution_basis,
    ) == (count_basis, duration_basis, "request_fallback")
    assert not evidence.count_at_limit and not evidence.duration_at_limit
    assert "video_quantity_provenance" not in resolved.model_dump()
    assert "_video_quantity_provenance" not in resolved.model_dump()


def test_limit_and_unknown_are_not_false_source_claims():
    job = VideoUsageJob(job_key="fixture", model="demo", requested_count=0)
    resolved = _build_metered_video_metric(ModelUsageMetrics(model="demo"), job)
    assert resolved.media_count == 1 and resolved.output_duration_ms is None
    assert resolved._video_quantity_provenance.count_basis == "request_fallback"
    assert resolved._video_quantity_provenance.duration_basis == "unknown"
    assert resolved._video_quantity_provenance.resolution_basis == "unknown"
    resolved = _build_metered_video_metric(
        ModelUsageMetrics(
            model="demo",
            media_count=USAGE_QUANTITY_MAX,
            output_duration_ms=USAGE_QUANTITY_MAX,
            media_width=640,
            media_height=480,
        ),
        job,
    )
    assert resolved._video_quantity_provenance.count_at_limit
    assert resolved._video_quantity_provenance.duration_at_limit
    assert resolved._video_quantity_provenance.resolution_basis == "upstream_reported"


def test_quantity_source_does_not_change_existing_settlement_branches():
    from itertools import product

    for ac, ad, rc, rd, aw, rw in product(
        [0, 1, 2, USAGE_QUANTITY_MAX],
        [None, 0, 13000, USAGE_QUANTITY_MAX],
        [0, 1, 3],
        [None, 7000, USAGE_QUANTITY_MAX],
        [(None, None), (512, 256), (512, None), (2**31, 512)],
        [(None, None), (1024, 768), (None, 768)],
    ):
        resolved = _build_metered_video_metric(
            ModelUsageMetrics(
                model="synthetic",
                media_count=ac,
                output_duration_ms=ad,
                media_width=aw[0],
                media_height=aw[1],
            ),
            VideoUsageJob(
                job_key="synthetic",
                model="synthetic",
                requested_count=rc,
                requested_duration_ms=rd,
                requested_width=rw[0],
                requested_height=rw[1],
            ),
        )
        count = min(max(ac if ac > 0 else max(rc, 1), 1), USAGE_QUANTITY_MAX)
        duration = (
            min(ad if ac > 0 else ad * count, USAGE_QUANTITY_MAX)
            if ad
            else (min(rd * count, USAGE_QUANTITY_MAX) if rd else None)
        )
        dims = aw if all(x is not None and 0 < x <= 2**31 - 1 for x in aw) else rw
        if not all(x is not None and 0 < x <= 2**31 - 1 for x in dims):
            dims = (None, None)
        assert (
            resolved.media_count,
            resolved.output_duration_ms,
            resolved.media_width,
            resolved.media_height,
        ) == (count, duration, *dims)
        evidence = resolved._video_quantity_provenance
        assert (evidence.duration_basis == "unknown") == (duration is None)
        assert (evidence.resolution_basis == "unknown") == (dims == (None, None))
        assert evidence.count_at_limit == (count == USAGE_QUANTITY_MAX)
        assert evidence.duration_at_limit == (duration == USAGE_QUANTITY_MAX)
