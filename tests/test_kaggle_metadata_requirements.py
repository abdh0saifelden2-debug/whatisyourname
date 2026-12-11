"""Our Kaggle metadata must satisfy every documented rule, or the upload is rejected.

The rules are not guesses: they come from the SDK's own validator (its
``raise ValueError`` messages *are* the hard requirements), from
``Kaggle/kaggle-cli/docs/kernels_metadata.md`` and ``datasets_metadata.md``, and
from the templates ``kaggle kernels init`` / ``kaggle datasets init`` generate.
See ``plans/kaggle-requirements.md``.

The coupling that bit us: *"A kernel slug is always the title lowercased with
dashes replacing spaces."* Title and id are one identity, not two — which is why
a timestamped slug silently became a new notebook instead of a new version.
"""

from __future__ import annotations

import json

import pytest

from operator1.monitoring.kaggle_tests import (
    TESTS_DATASET_SLUG,
    TESTS_DATASET_TITLE,
    TESTS_KERNEL_SLUG,
    _write_tests_dataset_metadata,
    _write_tests_kernel_metadata,
)

_LICENSES = {
    "CC0-1.0",
    "CC-BY-SA-3.0",
    "CC-BY-SA-4.0",
    "CC-BY-NC-SA-4.0",
    "GPL-2.0",
    "ODbL-1.0",
    "DbCL-1.0",
    "copyright-authors",
    "other",
    "unknown",
    "CC-BY-4.0",
    "CC-BY-NC-4.0",
    "PDDL",
    "CC-BY-3.0",
    "CC-BY-3.0-IGO",
    "US-Government-Works",
    "CC-BY-NC-SA-3.0-IGO",
    "CDLA-Permissive-1.0",
    "CDLA-Sharing-1.0",
    "CC-BY-ND-4.0",
    "CC-BY-NC-ND-4.0",
    "ODC-BY-1.0",
    "LGPL-3.0",
    "AGPL-3.0",
    "FDL-1.3",
    "EU-ODP-Legal-Notice",
    "apache-2.0",
    "GPL-3.0",
}


@pytest.fixture
def written(tmp_path):
    """Actually write both metadata files, exactly as an upload would."""
    _write_tests_dataset_metadata(tmp_path, "abduk5")
    _write_tests_kernel_metadata(tmp_path, "abduk5", ["-q", "tests/"])
    ds = json.loads((tmp_path / "dataset-metadata.json").read_text(encoding="utf-8"))
    km = json.loads((tmp_path / "kernel-metadata.json").read_text(encoding="utf-8"))
    return tmp_path, ds, km


# ---------------------------------------------------------------------------
# Dataset metadata (docs/datasets_metadata.md + SDK validator)


def test_dataset_title_is_6_to_50_chars(written):
    _, ds, _ = written
    assert 6 <= len(ds["title"]) <= 50, ds["title"]


def test_dataset_slug_is_6_to_50_chars(written):
    """The SDK validator rejects < 6, which is stricter than the docs' 3."""
    _, ds, _ = written
    slug = ds["id"].split("/", 1)[1]
    assert 6 <= len(slug) <= 50, slug


def test_dataset_has_exactly_one_license(written):
    _, ds, _ = written
    assert isinstance(ds["licenses"], list)
    assert len(ds["licenses"]) == 1, "docs: 'Must have exactly one entry'"


def test_dataset_license_is_a_documented_value(written):
    _, ds, _ = written
    assert ds["licenses"][0]["name"] in _LICENSES, ds["licenses"][0]


def test_dataset_subtitle_is_absent_or_20_to_80(written):
    _, ds, _ = written
    if "subtitle" in ds:
        assert 20 <= len(ds["subtitle"]) <= 80, ds["subtitle"]


def test_dataset_metadata_is_not_a_template(written):
    """The validator rejects INSERT_TITLE_HERE / INSERT_SLUG_HERE."""
    _, ds, _ = written
    assert "INSERT" not in json.dumps(ds).upper()


def test_dataset_id_is_owner_slug(written):
    _, ds, _ = written
    owner, _, slug = ds["id"].partition("/")
    assert owner and slug and "/" not in slug
    assert slug == TESTS_DATASET_SLUG
    assert ds["title"] == TESTS_DATASET_TITLE


# ---------------------------------------------------------------------------
# Kernel metadata (docs/kernels_metadata.md + SDK validator)


def test_kernel_title_is_at_least_5_chars(written):
    _, _, km = written
    assert len(km["title"]) >= 5, km["title"]


def test_kernel_language_is_allowed(written):
    _, _, km = written
    assert km["language"] in {"python", "r", "rmarkdown"}, km["language"]


def test_kernel_type_is_allowed(written):
    _, _, km = written
    assert km["kernel_type"] in {"script", "notebook"}, km["kernel_type"]


def test_kernel_code_file_exists_in_the_upload_folder(written):
    """The validator rejects a code_file that is not on disk."""
    tmp_path, _, km = written
    assert (tmp_path / km["code_file"]).is_file(), km["code_file"]


def test_kernel_id_is_owner_slug(written):
    _, _, km = written
    owner, _, slug = km["id"].partition("/")
    assert owner == "abduk5"
    assert slug == TESTS_KERNEL_SLUG


def test_kernel_slug_equals_the_slugified_title(written):
    """docs: 'A kernel slug is always the title lowercased with dashes'.

    This is the invariant a timestamped slug broke: title and id are one
    identity. A slug that is not the title's slugified form is what silently
    produced a NEW NOTEBOOK per attempt instead of a new version.
    """
    _, _, km = written
    slug = km["id"].split("/", 1)[1]
    expected = km["title"].lower().replace(" ", "-")
    assert slug == expected, f"slug={slug!r} but title implies {expected!r}"


def test_our_slug_has_no_timestamp_suffix():
    """Regression guard: a timestamped slug is a NEW notebook, not a version."""
    import re

    assert not re.search(r"\d{8}", TESTS_KERNEL_SLUG), TESTS_KERNEL_SLUG
    assert not re.search(r"-\d{4,}$", TESTS_KERNEL_SLUG), TESTS_KERNEL_SLUG


def test_kernel_dataset_sources_are_owner_slug(written):
    _, _, km = written
    assert km["dataset_sources"], "the kernel needs its data mounted"
    for src in km["dataset_sources"]:
        owner, _, slug = src.partition("/")
        assert owner and slug, src


def test_kernel_enables_internet_because_it_pip_installs(written):
    """enable_internet defaults to FALSE; the kernel must pip install pytest."""
    _, _, km = written
    assert km["enable_internet"] is True, (
        "the kernel installs pytest and requirements-kaggle.txt at run time; "
        "with internet disabled those installs fail"
    )


def test_kernel_requests_no_accelerator(written):
    """A pytest run needs CPU only; asking for GPU would burn quota needlessly."""
    _, _, km = written
    assert km["enable_gpu"] is False
    assert km["enable_tpu"] is False
    assert km.get("machine_shape", "") in ("", None)


def test_kernel_is_private(written):
    """Default is true; a private kernel keeps the source out of public view."""
    _, _, km = written
    assert km["is_private"] is True


def test_kernel_has_no_foreign_sources(written):
    """We mount one dataset and nothing else -- no kernel/competition/model deps."""
    _, _, km = written
    for key in ("competition_sources", "kernel_sources", "model_sources"):
        assert km[key] == [], f"{key} should be empty, got {km[key]}"


def test_pinning_type_is_absent_or_valid(written):
    _, _, km = written
    if "docker_image_pinning_type" in km:
        assert km["docker_image_pinning_type"] in {"original", "latest"}
