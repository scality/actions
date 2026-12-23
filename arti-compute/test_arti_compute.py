#!/usr/bin/env python3
"""Pure unit tests for arti_compute.py: upgrade/upgradeprev support matrix,
OS-tuple gating, and OS-minor-aware snapshot selection.

Table-driven, no network / AWS / artifact lookups: instances are built with
``__new__`` and only the attributes the tested helper reads are set, so
``__init__`` never runs, and the snapshot selector is a pure classmethod called
directly. Every OS, version and snapshot is passed explicitly, so the file
is independent of the RING branch the script was taken from.
"""
import io
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))

import arti_compute as ac                                # noqa: E402
from arti_compute import ArtiCompute, _split_os_minor    # noqa: E402


def _ac(os_name, ring_version):
    """Build a minimal ArtiCompute instance without running __init__."""
    obj = ArtiCompute.__new__(ArtiCompute)
    obj.os_name = os_name
    obj._ring_installer = f"scality-ring-{ring_version}.run"
    obj._adi_ring_version = None
    return obj


def _upgrade_supported(os_name, to_version, from_version, is_previous):
    try:
        _ac(os_name, to_version).is_valid_upgrade(
            from_version, is_previous=is_previous)
        return True
    except ac.Unsupported:
        return False


# The workflow passes minor-qualified --os names (redhat8.10, redhat9.7, ...).
# get_options._fix_os_name lowercases and maps redhat->rhel but keeps minor;
# ArtiCompute.__init__ splits it (_split_os_minor) into a major-only os_name
# used for the support decision and an os_minor used for snapshot selection. So
# redhat9.7 and redhat9.8 resolve to rhel9 here; the raw --os input is kept
# in the ``raw_os`` column; the decision uses the canonical major-only name.

# (current_version, raw_os, canonical_os, upgrade_from, supported)
# upgrade_from is what _get_precedent_major(..., 'stable') resolves to.
# scalityos: the live upgrade FROM comes from the ADI manifest (that path is
# skipped for scalityos in __init__); these rows assert the is_valid_upgrade
# rule only.
UPGRADE_MATRIX = [
    ("8.5.12.0", "redhat8.10", "rhel8", "8.5.11", True),
    ("8.5.12.0", "rocky8.10", "rocky8", "8.5.11", True),
    ("8.5.13.0", "redhat8.10", "rhel8", "8.5.12", True),
    ("8.5.13.0", "rocky8.10", "rocky8", "8.5.12", True),
    ("9.5.2.0", "redhat8.10", "rhel8", "9.5.1", True),
    ("9.5.2.0", "redhat9.7", "rhel9", "9.5.1", True),
    ("9.5.2.0", "redhat9.8", "rhel9", "9.5.1", True),
    ("9.5.2.0", "rocky8.10", "rocky8", "9.5.1", True),
    ("9.5.2.0", "rocky9", "rocky9", "9.5.1", True),
    ("9.5.3.0", "redhat8.10", "rhel8", "9.5.2", True),
    ("9.5.3.0", "redhat9.7", "rhel9", "9.5.2", True),
    ("9.5.3.0", "redhat9.8", "rhel9", "9.5.2", True),
    ("9.5.3.0", "rocky8.10", "rocky8", "9.5.2", True),
    ("9.5.3.0", "rocky9", "rocky9", "9.5.2", True),
    ("9.5.4.0", "redhat8.10", "rhel8", "9.5.3", True),
    ("9.5.4.0", "redhat9.7", "rhel9", "9.5.3", True),
    ("9.5.4.0", "redhat9.8", "rhel9", "9.5.3", True),
    ("9.5.4.0", "rocky8.10", "rocky8", "9.5.3", True),
    ("9.5.4.0", "rocky9", "rocky9", "9.5.3", True),
    ("10.0.0.0", "redhat9.7", "rhel9", "9", True),
    ("10.0.0.0", "redhat9.8", "rhel9", "9", True),
    ("10.0.0.0", "rocky9", "rocky9", "9", True),
    ("10.0.0.0", "scalityos", "scalityos", "9", False),
    ("10.1.0.0", "redhat9.7", "rhel9", "10.0", True),
    ("10.1.0.0", "redhat9.8", "rhel9", "10.0", True),
    ("10.1.0.0", "rocky9", "rocky9", "10.0", True),
    ("10.1.0.0", "scalityos", "scalityos", "10.0", True),
    # 10.1.0 is not promoted, so a 10.2.0.0 build upgrades from the last
    # promoted 10.0.x, not from the 10.1 the 'stable' resolution computes.
    ("10.2.0.0", "redhat9.7", "rhel9", "10.0", True),
    ("10.2.0.0", "redhat9.8", "rhel9", "10.0", True),
    ("10.2.0.0", "rocky9", "rocky9", "10.0", True),
    ("10.2.0.0", "scalityos", "scalityos", "10.0", True),
]

# (current_version, raw_os, canonical_os, upgradeprev_from, supported)
# upgradeprev_from is what _get_precedent_major(..., 'previous') resolves to
# via TECH_TRAIN.
# rhel9/rocky9 upgradeprev is refused for a RING 9 target (previous tech-train
# is RING 8, no rhel9/rocky9 image) and allowed for RING >= 10 (previous
# tech-train 9.5.x is rhel9/rocky9-capable) — see RING-54645 (PR #7045).
UPGRADEPREV_MATRIX = [
    ("8.5.12.0", "redhat8.10", "rhel8", "7.4.10", False),
    ("8.5.12.0", "rocky8.10", "rocky8", "7.4.10", False),
    ("8.5.13.0", "redhat8.10", "rhel8", "7.4.10", False),
    ("8.5.13.0", "rocky8.10", "rocky8", "7.4.10", False),
    ("9.5.2.0", "redhat8.10", "rhel8", "8.5.12", True),
    ("9.5.2.0", "redhat9.7", "rhel9", "8.5.12", False),
    ("9.5.2.0", "redhat9.8", "rhel9", "8.5.12", False),
    ("9.5.2.0", "rocky8.10", "rocky8", "8.5.12", True),
    ("9.5.2.0", "rocky9", "rocky9", "8.5.12", False),
    ("9.5.3.0", "redhat8.10", "rhel8", "8.5.12", True),
    ("9.5.3.0", "redhat9.7", "rhel9", "8.5.12", False),
    ("9.5.3.0", "redhat9.8", "rhel9", "8.5.12", False),
    ("9.5.3.0", "rocky8.10", "rocky8", "8.5.12", True),
    ("9.5.3.0", "rocky9", "rocky9", "8.5.12", False),
    ("9.5.4.0", "redhat8.10", "rhel8", "8.5.12", True),
    ("9.5.4.0", "redhat9.7", "rhel9", "8.5.12", False),
    ("9.5.4.0", "redhat9.8", "rhel9", "8.5.12", False),
    ("9.5.4.0", "rocky8.10", "rocky8", "8.5.12", True),
    ("9.5.4.0", "rocky9", "rocky9", "8.5.12", False),
    ("10.0.0.0", "redhat9.7", "rhel9", "9.5.2", True),
    ("10.0.0.0", "redhat9.8", "rhel9", "9.5.2", True),
    ("10.0.0.0", "rocky9", "rocky9", "9.5.2", True),
    ("10.0.0.0", "scalityos", "scalityos", "9.5.2", False),
    ("10.1.0.0", "redhat9.7", "rhel9", "9.5.3", True),
    ("10.1.0.0", "redhat9.8", "rhel9", "9.5.3", True),
    ("10.1.0.0", "rocky9", "rocky9", "9.5.3", True),
    ("10.1.0.0", "scalityos", "scalityos", "9.5.3", False),
    ("10.2.0.0", "redhat9.7", "rhel9", "9.5.3", True),
    ("10.2.0.0", "redhat9.8", "rhel9", "9.5.3", True),
    ("10.2.0.0", "rocky9", "rocky9", "9.5.3", True),
    ("10.2.0.0", "scalityos", "scalityos", "9.5.3", False),
]


@pytest.mark.parametrize(
    "current,raw_os,canonical,upgrade_from,supported", UPGRADE_MATRIX,
    ids=[f"{c}-{o}" for c, o, _, _, _ in UPGRADE_MATRIX])
def test_upgrade_matrix(current, raw_os, canonical, upgrade_from, supported):
    assert _upgrade_supported(
        canonical, current, upgrade_from, is_previous=False) is supported


@pytest.mark.parametrize(
    "current,raw_os,canonical,upgradeprev_from,supported", UPGRADEPREV_MATRIX,
    ids=[f"{c}-{o}" for c, o, _, _, _ in UPGRADEPREV_MATRIX])
def test_upgradeprev_matrix(current, raw_os, canonical, upgradeprev_from,
                            supported):
    assert _upgrade_supported(
        canonical, current, upgradeprev_from, is_previous=True) is supported


# OS tuple is built from _ring_major; assert each OS's membership against the
# _ring_major resolved at import (testdata/VERSION via conftest.py) so this
# stays correct whichever RING version the action is pinned to.
@pytest.mark.parametrize("os_name,expected_present", [
    ("rhel9", ac._ring_major > 8),
    ("rocky9", ac._ring_major > 8),
    ("scalityos", ac._ring_major > 9),
    ("rhel8", ac._ring_major < 10),
    ("rocky8", ac._ring_major < 10),
])
def test_os_tuple_gating(os_name, expected_present):
    assert (os_name in ac.OS) is expected_present


SPLIT_OS_MINOR_CASES = [
    ("rhel9.6", ("rhel9", "9.6")),
    ("rhel9", ("rhel9", None)),
    ("rocky9", ("rocky9", None)),
    ("rocky8.10", ("rocky8", "8.10")),
    # double-digit major: the minor must not swallow the major's second digit
    ("rhel10.2", ("rhel10", "10.2")),
    ("scalityos-9.7", ("scalityos-9.7", None)),
]


@pytest.mark.parametrize("os_name,expected", SPLIT_OS_MINOR_CASES,
                         ids=[c[0] for c in SPLIT_OS_MINOR_CASES])
def test_split_os_minor(os_name, expected):
    assert _split_os_minor(os_name) == expected


ADI_OS_NAME_CASES = [
    ("adi-1.1.0", True),
    ("adi-1.2.0_rc1", True),
    ("adi-1.2.0_pw3", True),
    ("adi-1.2.0.d82cca92", True),
    # ADI development build AMI: adi-X.Y.Z.<sha8>_<build number>
    ("adi-1.2.0.9e835dbd_180", True),
    ("adi-1.2.0.9e835dbd.180", False),
    ("adi-1.2.0.9e835dbd_x", False),
    ("adi-1.2.0_180", False),
    ("adi-1.2", False),
    ("adi-foo", False),
]


@pytest.mark.parametrize("os_name,matches", ADI_OS_NAME_CASES,
                         ids=[c[0] for c in ADI_OS_NAME_CASES])
def test_adi_os_name(os_name, matches):
    """An ADI AMI name is Scality-managed and keeps its full name as the OS,
    including a development build name with an _<build number> suffix."""
    assert bool(ac.ADI_OS_REGEX.match(os_name)) is matches
    assert ac.is_scality_managed_os(os_name) is matches
    if matches:
        assert _split_os_minor(os_name) == (os_name, None)


SCALITYOS_OS_NAME_CASES = [
    ("scalityos", True),
    ("scalityos-9.8", True),
    ("scalityos-9.8-7", True),
    ("scalityos-9.8-9.ee6061df", True),
    # ScalityOS development build AMI: scalityos-X.Y-N.<sha8>_<build number>
    ("scalityos-9.8-9.ee6061df_39", True),
    ("scalityos-9.8-9.ee6061df_x", False),
    ("scalityos-9.8-9.ee6061d_39", False),
    ("scalityos-9.8-9_39", False),
    ("scalityos-9", False),
]


@pytest.mark.parametrize("os_name,matches", SCALITYOS_OS_NAME_CASES,
                         ids=[c[0] for c in SCALITYOS_OS_NAME_CASES])
def test_scalityos_os_name(os_name, matches):
    """A ScalityOS AMI name is Scality-managed, including a development build
    name with an _<build number> suffix after the 8-character sha."""
    assert bool(ac.SCALITYOS_VERSION_REGEX.match(os_name)) is matches
    assert ac.is_scality_managed_os(os_name) is matches


# Real platform_name snapshot tags (from live AWS). Bare-major tags (redhat9,
# rocky9) count as minor 0; two non-GA redhat9.6 tags test suffix filtering.
SNAPSHOTS = [
    "RING-9.5.2.6-redhat8-3nodes[GA]",
    "RING-9.5.2.6-redhat9-3nodes[GA]",
    "RING-9.5.2.6-redhat9.6-3nodes[GA]",
    "RING-9.5.2.6-redhat9.6-3nodes[9.5.2.6_pw1]",
    "RING-9.5.2.6-redhat9.6-3nodes[redhat96-test]",
    "RING-9.5.2.6-rocky8-3nodes[GA]",
    "RING-9.5.2.6-rocky9-3nodes[GA]",
    "RING-10.0.0.0-redhat9.6-3nodes[GA]",
    "RING-10.0.0.0-redhat9.7-3nodes[GA]",
    "RING-10.1.0.0-redhat9.7-3nodes[GA]",
    "RING-10.1.0.0-redhat9.8-3nodes[GA]",
]

# The trailing "9.9" is a middle segment: the anchored regex must read osver as
# the bare major (minor 0), never 9.9.
ANCHOR_SNAPSHOTS = [
    "RING-9.5.2.6-redhat9-3nodes-extra-redhat9.9[GA]",
    "RING-9.5.2.6-redhat9.5-3nodes[GA]",
]

# Only another major is present, so a major-9 request has no candidate at all.
OTHER_MAJOR_ONLY = ["RING-9.5.2.6-redhat8.10-3nodes[GA]"]

# Only a bare-major tag is present (minor 0).
BARE_MAJOR_ONLY = ["RING-9.5.2.6-redhat9-3nodes[GA]"]

# (id, snapshots, ring_version, family, major, minor, suffix, expected)
# minor is the full 'major.minor' or None; family is 'redhat', not 'rhel'.
SELECT_SNAPSHOT_CASES = [
    ("exact-minor", SNAPSHOTS, "10.0.0.0", "redhat", "9", "9.7", "GA",
     "RING-10.0.0.0-redhat9.7-3nodes[GA]"),
    # real CI anchor: 9.8 requested, highest available is 9.6
    ("highest-below-target", SNAPSHOTS, "9.5.2.6", "redhat", "9", "9.8", "GA",
     "RING-9.5.2.6-redhat9.6-3nodes[GA]"),
    ("never-higher-minor", SNAPSHOTS, "10.1.0.0", "redhat", "9", "9.6", "GA",
     None),
    ("major-only-highest", SNAPSHOTS, "10.1.0.0", "redhat", "9", None, "GA",
     "RING-10.1.0.0-redhat9.8-3nodes[GA]"),
    ("bare-major-minor0-fallback", SNAPSHOTS, "9.5.2.6", "redhat", "9", "9.5",
     "GA", "RING-9.5.2.6-redhat9-3nodes[GA]"),
    ("bare-major-rocky", SNAPSHOTS, "9.5.2.6", "rocky", "9", "9.9", "GA",
     "RING-9.5.2.6-rocky9-3nodes[GA]"),
    ("other-major-isolated", SNAPSHOTS, "9.5.2.6", "redhat", "8", "8.10", "GA",
     "RING-9.5.2.6-redhat8-3nodes[GA]"),
    ("suffix-mismatch-ignored", SNAPSHOTS, "9.5.2.6", "redhat", "9", "9.6",
     "GA", "RING-9.5.2.6-redhat9.6-3nodes[GA]"),
    ("wrong-ring-version", SNAPSHOTS, "9.9.9.9", "redhat", "9", "9.9", "GA",
     None),
    ("family-mismatch", SNAPSHOTS, "9.5.2.6", "redhat", "9", None, "GA",
     "RING-9.5.2.6-redhat9.6-3nodes[GA]"),
    ("empty-list", [], "9.5.2.6", "redhat", "9", "9.6", "GA", None),
    ("anchoring", ANCHOR_SNAPSHOTS, "9.5.2.6", "redhat", "9", "9.9", "GA",
     "RING-9.5.2.6-redhat9.5-3nodes[GA]"),
    # No candidate for the requested major at all -> None, both with and
    # without a requested minor (caller falls back to a fresh install).
    ("no-candidate-for-major", OTHER_MAJOR_ONLY, "9.5.2.6", "redhat", "9",
     "9.6", "GA", None),
    ("no-candidate-for-major-no-minor", OTHER_MAJOR_ONLY, "9.5.2.6", "redhat",
     "9", None, "GA", None),
    # Bare major is the only tag: eligible for a minor request and for a
    # major-only request alike.
    ("bare-major-only-with-minor", BARE_MAJOR_ONLY, "9.5.2.6", "redhat", "9",
     "9.7", "GA", "RING-9.5.2.6-redhat9-3nodes[GA]"),
    ("bare-major-only-no-minor", BARE_MAJOR_ONLY, "9.5.2.6", "redhat", "9",
     None, "GA", "RING-9.5.2.6-redhat9-3nodes[GA]"),
    # Requested suffix matches nothing -> None.
    ("suffix-matches-nothing", SNAPSHOTS, "9.5.2.6", "redhat", "9", "9.6",
     "no-such-suffix", None),
]


@pytest.mark.parametrize(
    "snapshots,ring_version,family,major,minor,suffix,expected",
    [c[1:] for c in SELECT_SNAPSHOT_CASES],
    ids=[c[0] for c in SELECT_SNAPSHOT_CASES])
def test_select_snapshot(snapshots, ring_version, family, major, minor, suffix,
                         expected):
    assert ArtiCompute._select_snapshot(
        snapshots, ring_version, family, major, minor, suffix) == expected


# Install thresholds (is_valid): lowest supported RING version per OS.
INSTALL_THRESHOLDS = [
    ("rhel8", "8.5.1.0", False),
    ("rhel8", "8.5.2.0", True),
    ("rocky8", "8.5.3.0", False),
    ("rocky8", "8.5.4.0", True),
    ("rhel9", "9.2.0.0", False),
    ("rhel9", "9.3.0.0", True),
    ("rocky9", "9.3.0.0", False),
    ("rocky9", "9.4.0.0", True),
    ("scalityos", "9.5.0.0", False),
    ("scalityos", "10.0.0.0", True),
]


@pytest.mark.parametrize("os_name,version,supported", INSTALL_THRESHOLDS,
                         ids=[f"{o}-{v}" for o, v, _ in INSTALL_THRESHOLDS])
def test_install_thresholds(os_name, version, supported):
    obj = _ac(os_name, version)
    if supported:
        obj.is_valid(os_name, version)
    else:
        with pytest.raises(ac.Unsupported):
            obj.is_valid(os_name, version)


# Upgrade target thresholds: lowest target version each OS may upgrade to.
# FROM equals the target so FROM stays valid and only the target is tested.
UPGRADE_TARGET_THRESHOLDS = [
    ("rhel8", "8.5.2.0", False),
    ("rhel8", "8.5.3.0", True),
    ("rocky8", "8.5.3.0", False),
    ("rocky8", "8.5.4.0", True),
    ("rhel9", "9.2.0.0", False),
    ("rhel9", "9.3.0.0", True),
    ("rocky9", "9.3.0.0", False),
    ("rocky9", "9.4.0.0", True),
]


@pytest.mark.parametrize("os_name,to_version,supported", UPGRADE_TARGET_THRESHOLDS,
                         ids=[f"{o}-{v}" for o, v, _ in UPGRADE_TARGET_THRESHOLDS])
def test_upgrade_target_thresholds(os_name, to_version, supported):
    assert _upgrade_supported(
        os_name, to_version, to_version, is_previous=False) is supported


def test_upgrade_target_below_ring8_unsupported():
    assert _upgrade_supported(
        "rhel8", "7.4.10.0", "7.4.9", is_previous=False) is False


# rhel8/rocky8 upgradeprev FROM threshold. NOTE: the code cutoff is 8.0.0.0
# (the message text says "9.0.0.0"); FROM below RING 8 is refused, RING 8+ ok.
@pytest.mark.parametrize("os_name", ["rhel8", "rocky8"])
@pytest.mark.parametrize("from_version,supported", [
    ("7.4.10", False),
    ("8.0.0.0", True),
    ("9.0.0.0", True),
])
def test_rhel8_rocky8_upgradeprev_from_threshold(os_name, from_version,
                                                 supported):
    # Target 9.5.3.0 keeps the target threshold satisfied for both OSes.
    assert _upgrade_supported(
        os_name, "9.5.3.0", from_version, is_previous=True) is supported


# scalityos is_valid_upgrade rule (live FROM is manifest-driven, not tested):
# upgrade needs FROM >= 10.0.0.0; upgradeprev is always refused.
@pytest.mark.parametrize("from_version,is_previous,supported", [
    ("9.5.2.0", False, False),
    ("10.0.0.0", False, True),
    ("10.0.0.0", True, False),
    ("9.5.2.0", True, False),
])
def test_scalityos_upgrade_rule(from_version, is_previous, supported):
    assert _upgrade_supported(
        "scalityos", "10.1.0.0", from_version, is_previous) is supported


# _get_precedent_major, 'stable': precedent in the same tech-train (decrement
# after dropping trailing zeros).
@pytest.mark.parametrize("from_string,expected", [
    ("scality-ring-8.5.13.0.run", "8.5.12"),
    ("scality-ring-8.5.12.0.run", "8.5.11"),
    ("scality-ring-9.5.4.0.run", "9.5.3"),
    ("scality-ring-9.5.3.0.run", "9.5.2"),
    ("scality-ring-9.5.2.0.run", "9.5.1"),
    ("scality-ring-10.2.0.0.run", "10.1"),
    ("scality-ring-10.1.0.0.run", "10.0"),
    ("scality-ring-10.0.0.0.run", "9"),
    ("10.0.0.1", "10.0.0.0"),
])
def test_get_precedent_major_stable(from_string, expected):
    assert ArtiCompute._get_precedent_major(
        from_string, version_type="stable") == expected


# _get_precedent_major, 'previous': previous tech-train via TECH_TRAIN.
@pytest.mark.parametrize("from_string,expected", [
    ("scality-ring-8.5.13.0.run", "7.4.10"),
    ("scality-ring-9.5.3.0.run", "8.5.12"),
    ("scality-ring-9.5.4.0.run", "8.5.12"),
    ("scality-ring-10.2.0.0.run", "9.5.3"),
    ("scality-ring-10.1.0.0.run", "9.5.3"),
    ("scality-ring-10.0.0.0.run", "9.5.2"),
])
def test_get_precedent_major_previous(from_string, expected):
    assert ArtiCompute._get_precedent_major(
        from_string, version_type="previous") == expected


# TECH_TRAIN must have an entry for each active current version.
@pytest.mark.parametrize("current", ["8.5.13", "9.5.4", "10.1.0", "10.2.0"])
def test_tech_train_has_key_for_current_versions(current):
    assert f"previous-{current}" in ac.TECH_TRAIN


def test_tech_train_missing_key_raises():
    with pytest.raises(RuntimeError):
        ArtiCompute._get_precedent_major(
            "scality-ring-9.9.9.0.run", version_type="previous")


# --- Upgrade fallback and scalityos RING version (RD-2740) ------------------

class _FakeResponse:
    ok = True
    reason = "OK"
    status_code = 200

    def __init__(self, text):
        self.text = text


def _install_fake_artifacts(monkeypatch, os_dir, promoted):
    """Patch requests.get with a fake artifact server and neutralise
    everything else __init__ would reach for (GA tags, S3, snapshots)."""
    suffix = "/installer/?format=txt"

    def fake_get(url, auth=None):
        if url.endswith(suffix):
            build = os.path.basename(url[:-len(suffix)])
            version = re.search(r"\d+(\.\d+){3}", build).group(0)
            return _FakeResponse(f"scality-ring-{version}.{os_dir}.run\n")
        return _FakeResponse("".join(f"{p}/\n" for p in promoted))

    monkeypatch.setattr(ac.requests, "get", fake_get)
    monkeypatch.setattr(
        ArtiCompute, "_is_released_GA", staticmethod(lambda version: []))
    monkeypatch.setattr(
        ArtiCompute, "_find_latest_s3_installer",
        staticmethod(lambda *a, **k: "s3-offline-10.0.0.0.tar.gz"))
    monkeypatch.setattr(
        ArtiCompute, "_find_snapshot", staticmethod(lambda *a, **k: "snap"))


@pytest.mark.parametrize("os_name,os_dir", [
    ("rocky9", "rocky_9"),
    ("rhel9", "rhel_9"),
])
def test_upgrade_fallback_skips_unpromoted_minor(monkeypatch, os_name, os_dir):
    """Regression: 10.1 is not promoted, so the fallback must continue to the
    promoted 10.0.x instead of failing to parse the short precedent version."""
    _install_fake_artifacts(
        monkeypatch, os_dir,
        promoted=["github:scality:ring:promoted-10.0.1.0",
                  "github:scality:ring:promoted-10.0.2.0"])
    obj = ArtiCompute(
        jobs=["upgrade"], os_name=os_name,
        ring_artifact="github:scality:ring:10.2.0.0", s3_artifact=None,
        offline=False, auth=None)
    assert obj.ring_upgrade_from.endswith(
        f"promoted-10.0.2.0/installer/scality-ring-10.0.2.0.{os_dir}.run")
    assert obj.ring_upgrade_from_version == "10.0.2.0"


def test_upgrade_fallback_nothing_found_error_message(monkeypatch):
    """Regression: with nothing promoted, the error must be the real
    'No matching stable RING version' one, not a version parse error."""
    _install_fake_artifacts(
        monkeypatch, "rocky_9", promoted=[])
    with pytest.raises(ac.VersionError) as excinfo:
        ArtiCompute(
            jobs=["upgrade"], os_name="rocky9",
            ring_artifact="github:scality:ring:10.2.0.0", s3_artifact=None,
            offline=False, auth=None)
    err = excinfo.value
    assert "Cannot extract RING version" not in str(err)
    assert ("No matching stable RING version found" in str(err)
            or "No matching stable RING version found" in str(err.__cause__))
    assert err.__cause__ is not None


def test_upgrade_no_fallback_for_promoted_target_guard(monkeypatch):
    """Guard (passes before and after the fix): a 9.5.3.0 target resolves to
    the latest promoted 9.5.2.x directly, without any fallback."""
    _install_fake_artifacts(
        monkeypatch, "rhel_9",
        promoted=["github:scality:ring:promoted-9.5.1.0",
                  "github:scality:ring:promoted-9.5.2.0",
                  "github:scality:ring:promoted-9.5.2.1"])
    obj = ArtiCompute(
        jobs=["upgrade"], os_name="rhel9",
        ring_artifact="github:scality:ring:9.5.3.0", s3_artifact=None,
        offline=False, auth=None)
    assert obj.ring_upgrade_from_version == "9.5.2.1"


_ADI_ENTRY = {
    "adi_version": "1.0.0",
    "components": {
        "ring": {"version": "10.1.0.0"},
        "s3c": {"version": "10.1.0.0"},
        "scos": {"version": "9.7-10"},
    },
}


def _install_fake_adi(monkeypatch):
    monkeypatch.setattr(
        ArtiCompute, "_fetch_adi_current_entry",
        classmethod(lambda cls, *a, **k: _ADI_ENTRY))
    monkeypatch.setattr(
        ArtiCompute, "_fetch_adi_manifest_history",
        classmethod(lambda cls, *a, **k: [_ADI_ENTRY]))
    monkeypatch.setattr(
        ArtiCompute, "_find_adi_entry_by_version",
        staticmethod(lambda manifest, version: _ADI_ENTRY))
    monkeypatch.setattr(
        ArtiCompute, "_find_latest_adi_artifact",
        classmethod(lambda cls, *a, **k: "github:scality:adi:promoted-1.0.0"))
    monkeypatch.setattr(
        ArtiCompute, "_find_adi_iso",
        classmethod(lambda cls, *a, **k: "https://example/scality-adi-1.0.0.iso"))
    monkeypatch.setattr(
        ArtiCompute, "_find_latest_s3_installer",
        staticmethod(lambda *a, **k: "s3-offline-10.2.0.0.tar.gz"))
    monkeypatch.setattr(
        ArtiCompute, "_find_ring_installer",
        classmethod(lambda cls, *a, **k: (
            "https://example/installer/scality-ring-10.2.0.0.run", "10.2.0.0")))


def _bash_vars(obj):
    out = io.StringIO()
    obj.as_bash_vars(outfile=out)
    return out.getvalue().splitlines()


def test_scalityos_ring_version_from_ring_build(monkeypatch):
    """Regression: without an ADI artifact the RING build defines the RING
    version; the ADI manifest RING version must not override it."""
    _install_fake_adi(monkeypatch)
    obj = ArtiCompute(
        jobs=["install"], os_name="scalityos",
        ring_artifact="github:scality:ring:10.2.0.0", s3_artifact=None,
        offline=False, auth=None)
    assert obj.ring_version == "10.2.0.0"
    lines = _bash_vars(obj)
    assert "RING_VERSION=10.2.0.0" in lines
    assert "RING_VERSION=10.1.0.0" not in lines


def test_scalityos_explicit_adi_keeps_manifest_ring_version_guard(monkeypatch):
    """Guard (passes before and after the fix): an explicit ADI artifact
    without ring_explicit takes the RING version from the ADI manifest."""
    _install_fake_adi(monkeypatch)
    obj = ArtiCompute(
        jobs=["install"], os_name="scalityos",
        ring_artifact="", s3_artifact=None, offline=False, auth=None,
        adi_artifact="github:scality:adi:promoted-1.0.0")
    assert obj.ring_version == "10.1.0.0"
    assert "RING_VERSION=10.1.0.0" in _bash_vars(obj)


def test_scalityos_explicit_adi_with_ring_explicit_uses_installer(monkeypatch):
    """New behaviour (differs from main, which let the ADI manifest override
    it): with ring_explicit=True the installer version wins."""
    _install_fake_adi(monkeypatch)
    obj = ArtiCompute(
        jobs=["install"], os_name="scalityos",
        ring_artifact="github:scality:ring:10.2.0.0", s3_artifact=None,
        offline=False, auth=None,
        adi_artifact="github:scality:adi:promoted-1.0.0", ring_explicit=True)
    assert obj.ring_version == "10.2.0.0"
    assert "RING_VERSION=10.2.0.0" in _bash_vars(obj)


# --- ADI / RING pairing guard on scalityos upgrade (RD-2822) ----------------

_ADI_PREV_ENTRY = {
    "adi_version": "0.9.0",
    "components": {
        "ring": {"version": "10.0.0.0"},
        "s3c": {"version": "10.0.0.0"},
        "scos": {"version": "9.6-1"},
    },
}

_ADI_ISO_URL = "https://example/scality-adi-1.0.0.iso"


def _install_pairing_fakes(monkeypatch, build_version, adi_ring_version):
    _install_fake_adi(monkeypatch)
    entry = {
        "adi_version": "1.0.0",
        "components": {
            "ring": {"version": adi_ring_version},
            "s3c": {"version": "10.1.0.0"},
            "scos": {"version": "9.7-10"},
        },
    }
    manifest = {"history": [_ADI_PREV_ENTRY, entry]}
    monkeypatch.setattr(
        ArtiCompute, "_fetch_adi_current_entry",
        classmethod(lambda cls, *a, **k: entry))
    monkeypatch.setattr(
        ArtiCompute, "_fetch_adi_manifest_history",
        classmethod(lambda cls, *a, **k: manifest))
    monkeypatch.setattr(
        ArtiCompute, "_find_adi_entry_by_version",
        staticmethod(lambda m, version: entry))
    monkeypatch.setattr(
        ArtiCompute, "_find_promoted_adi_artifact",
        classmethod(lambda cls, *a, **k: "github:scality:adi:promoted-0.9.0"))
    monkeypatch.setattr(
        ArtiCompute, "_find_adi_iso",
        classmethod(lambda cls, *a, **k: _ADI_ISO_URL))
    monkeypatch.setattr(
        ArtiCompute, "_find_adi_snapshot",
        classmethod(lambda cls, *a, **k: "adi-snap"))
    monkeypatch.setattr(
        ArtiCompute, "_find_ring_installer",
        classmethod(lambda cls, *a, **k: (
            f"https://example/installer/scality-ring-{build_version}.run",
            build_version)))


def _pairing_obj(jobs, build_version, **kwargs):
    return ArtiCompute(
        jobs=jobs, os_name="scalityos",
        ring_artifact=f"github:scality:ring:{build_version}",
        s3_artifact=None, offline=False, auth=None, **kwargs)


@pytest.mark.parametrize("build,adi_ring", [
    ("10.2.0.0", "10.1.0.0"),
    ("10.1.0.1", "10.1.0.0"),
])
def test_scalityos_upgrade_adi_ring_mismatch_unsupported(
        monkeypatch, build, adi_ring):
    """An ADI bundling a different RING base than the build cannot upgrade."""
    _install_pairing_fakes(monkeypatch, build, adi_ring)
    obj = _pairing_obj(["upgrade"], build, adi_artifact=None)
    assert obj.upgrade_adi_iso == ac.UNSUPPORTED
    assert obj.adi_iso
    assert obj.ring_version == build
    lines = _bash_vars(obj)
    assert "UPGRADE_ADI_ISO=__UNSUPPORTED__" in lines
    assert f"ADI_RING_VERSION={adi_ring}" in lines


def test_scalityos_upgrade_adi_ring_match_guard(monkeypatch):
    """Guard (passes before and after the fix): matching RING base keeps the
    previous ADI ISO."""
    _install_pairing_fakes(monkeypatch, "10.1.0.0", "10.1.0.0")
    obj = _pairing_obj(["upgrade"], "10.1.0.0", adi_artifact=None)
    assert obj.upgrade_adi_iso == _ADI_ISO_URL
    assert "UPGRADE_ADI_ISO=__UNSUPPORTED__" not in _bash_vars(obj)


@pytest.mark.parametrize("adi_ring", ["10.1.0.0_pw1", "10.1.0.0_rc1"])
def test_scalityos_upgrade_adi_ring_suffix_guard(monkeypatch, adi_ring):
    """Guard (passes before and after the fix): _pw/_rc suffixes in the ADI
    manifest do not count as a mismatch."""
    _install_pairing_fakes(monkeypatch, "10.1.0.0", adi_ring)
    obj = _pairing_obj(["upgrade"], "10.1.0.0", adi_artifact=None)
    assert obj.upgrade_adi_iso != ac.UNSUPPORTED
    assert obj.upgrade_adi_iso == _ADI_ISO_URL


def test_scalityos_upgrade_explicit_adi_guard(monkeypatch):
    """Guard (passes before and after the fix): with the RING taken from the
    explicit ADI there is no pairing check."""
    _install_pairing_fakes(monkeypatch, "10.2.0.0", "10.1.0.0")
    obj = ArtiCompute(
        jobs=["upgrade"], os_name="scalityos", ring_artifact="",
        s3_artifact=None, offline=False, auth=None,
        adi_artifact="github:scality:adi:promoted-1.0.0")
    assert obj.upgrade_adi_iso != ac.UNSUPPORTED
    assert obj.ring_version == "10.1.0.0"
    assert "UPGRADE_ADI_ISO=__UNSUPPORTED__" not in _bash_vars(obj)


def test_scalityos_install_adi_ring_mismatch_guard(monkeypatch):
    """Guard (passes before and after the fix): an install-only job is not
    affected by an ADI/RING mismatch."""
    _install_pairing_fakes(monkeypatch, "10.2.0.0", "10.1.0.0")
    obj = _pairing_obj(["install"], "10.2.0.0", adi_artifact=None)
    assert obj.adi_iso == _ADI_ISO_URL
    assert obj.upgrade_adi_iso != ac.UNSUPPORTED
    assert "UPGRADE_ADI_ISO=__UNSUPPORTED__" not in _bash_vars(obj)


# ---- ADI line (MAJOR.MINOR) resolution ------------------------------------

@pytest.mark.parametrize("version,line,expected", [
    ("1.2.0", "1.2", True),
    ("1.2.13", "1.2", True),
    ("1.12.0", "1.2", False),
    ("1.2", "1.2", False),
    ("1.3.0", "1.2", False),
    (None, "1.2", False),
])
def test_is_in_adi_line(version, line, expected):
    assert ArtiCompute._is_in_adi_line(version, line) is expected


@pytest.mark.parametrize("value", ["1.2", "1.2.3", "10.20.30"])
def test_adi_version_arg_accepts(value):
    assert ac._adi_version_arg(value) == value


@pytest.mark.parametrize("value", ["1", "1.2.3.4", "v1.2", ""])
def test_adi_version_arg_rejects(value):
    with pytest.raises(ac.argparse.ArgumentTypeError):
        ac._adi_version_arg(value)


# manifest-history.yaml, oldest first
_HISTORY = {"history": [
    {"adi_version": "1.0.0"}, {"adi_version": "1.0.9"},
    {"adi_version": "1.0.10"}, {"adi_version": "1.1.0"},
    {"adi_version": "1.4.0"},
]}


@pytest.mark.parametrize("line,expected", [
    ("1.0", "1.0.10"),  # version order, not text order: 1.0.10 > 1.0.9
    ("1.1", "1.1.0"),
    ("1.2", None),
])
def test_find_latest_adi_entry_in_line(line, expected):
    entry = ArtiCompute._find_latest_adi_entry_in_line(_HISTORY, line)
    assert (entry["adi_version"] if entry else None) == expected


def test_upgrade_adi_entry_from_line_without_release():
    """The caller asked for this upgrade source: no release is an error,
    not a skipped upgrade."""
    with pytest.raises(ac.ArtifactError, match="line 1.2"):
        ArtiCompute.__new__(ArtiCompute)._upgrade_adi_entry_from_line(
            _HISTORY, "1.2")


# ---- Fake artifacts.scality.net ---------------------------------------------
#
# One row per ADI staging build: (build number, commit, ISO version,
# successful). Commits are not in build order, and build 99 has fewer
# digits: a sort by name instead of by number gives a wrong order.
_ADI_BUILDS = [
    (99, "ffffffffff", "1.0.2", True),
    (112, "aaaaaaaaaa", "1.0.3", True),
    (118, "dddddddddd", "1.1.0", True),
    (124, "bbbbbbbbbb", "1.2.0", True),
    (125, "eeeeeeeeee", "1.2.1", False),  # failed after it made its ISO
    (126, "cccccccccc", None, False),     # failed before it made its ISO
]
_PROMOTED_VERSIONS = ["1.0.1", "1.4.0"]


def _staging(commit, number):
    return f"github:scality:adi:staging-{commit}.Build-ADI-ISO.{number}"


def _promoted(version):
    return f"{ac.ADI_PROMOTED_BUILD}{version}"


def _listing_url(build):
    return f"{ac.DEFAULT_ARTIFACT_URL}/{build}/?format=txt"


def _root_listing():
    builds = ([_staging(c, n) for n, c, _, _ in _ADI_BUILDS]
              + [_promoted(v) for v in _PROMOTED_VERSIONS]
              + ["github:scality:ring:promoted-10.1.0.0"])
    return {f"{ac.DEFAULT_ARTIFACT_URL}/?format=txt":
            "\n".join(f"{build}/" for build in builds)}


def _last_success_searches():
    search_url = (f"{ac.DEFAULT_SEARCH_URL}"
                  "/last_success/version/github/scality/adi/Build-ADI-ISO")
    return {f"{search_url}/{version}": _staging(commit, number)
            for number, commit, version, successful in _ADI_BUILDS
            if successful}


def _staging_build_listings():
    return {_listing_url(_staging(commit, number)):
            f"scality-adi-{version}.iso" if version else "sbom/"
            for number, commit, version, _ in _ADI_BUILDS}


def _promoted_build_listings():
    return {_listing_url(_promoted(version)): f"scality-adi-{version}.iso"
            for version in _PROMOTED_VERSIONS}


_FAKE_ARTIFACTS = {
    **_root_listing(),
    **_last_success_searches(),
    **_staging_build_listings(),
    **_promoted_build_listings(),
}


class _Response:
    def __init__(self, text="", status=200):
        self.text = text
        self.ok = status == 200
        self.status_code = status
        self.reason = "OK" if self.ok else "Not Found"


@pytest.fixture
def fake_artifacts(monkeypatch):
    def get(url, auth=None, **_):
        if url in _FAKE_ARTIFACTS:
            return _Response(_FAKE_ARTIFACTS[url])
        return _Response(status=404)
    monkeypatch.setattr(ac.requests, "get", get)


def test_list_adi_builds(fake_artifacts):
    staging_builds, promoted_versions = ArtiCompute._list_adi_builds()
    build_numbers = [int(build.rsplit(".", 1)[1]) for build in staging_builds]
    assert build_numbers == [126, 125, 124, 118, 112, 99]
    assert promoted_versions == _PROMOTED_VERSIONS


@pytest.mark.parametrize("line,expected", [
    # 1.2.1 (125) never succeeded: take 1.2.0
    ("1.2", ("1.2.0", _staging("bbbbbbbbbb", 124))),
    # Newest of the line (1.0.3, build 112), past the newer 1.1 and 1.2 builds
    ("1.0", ("1.0.3", _staging("aaaaaaaaaa", 112))),
    # No staging build: newest promoted version of the line
    ("1.4", ("1.4.0", _promoted("1.4.0"))),
])
def test_find_latest_adi_line_build(fake_artifacts, line, expected):
    assert ArtiCompute._find_latest_adi_line_build(line) == expected


def test_find_latest_adi_line_build_unknown_line(fake_artifacts):
    with pytest.raises(ac.ArtifactError, match="line 1.3"):
        ArtiCompute._find_latest_adi_line_build("1.3")


# ---- --adi-version: which manifest describes the selected build -------------

@pytest.fixture
def manifest_reads(monkeypatch):
    """Fake GitHub: record the commit of each manifest.yaml read."""
    commits = []

    def fetch(cls, adi_ref=None, adi_version=None, **_):
        commits.append(adi_ref)
        return {"adi_version": adi_version}
    monkeypatch.setattr(
        ArtiCompute, "_fetch_adi_current_entry", classmethod(fetch))
    return commits


def _with_adi_version(requested):
    """ArtiCompute with only what _resolve_requested_adi reads."""
    obj = ArtiCompute.__new__(ArtiCompute)
    obj.auth = None
    obj._requested_adi_version = requested
    obj._adi_manifest = _HISTORY
    return obj


def test_adi_version_line_reads_manifest_at_build_commit(
        fake_artifacts, manifest_reads):
    obj = _with_adi_version("1.2")
    obj._resolve_requested_adi(github_token=None)
    assert obj._adi_version == "1.2.0"
    assert manifest_reads == ["bbbbbbbbbb"]  # commit of build 124


def test_adi_version_exact_reads_manifest_at_build_commit(
        fake_artifacts, manifest_reads):
    obj = _with_adi_version("1.1.0")
    obj._resolve_requested_adi(github_token=None)
    assert obj._adi_version == "1.1.0"
    assert manifest_reads == ["dddddddddd"]  # commit of build 118


def test_adi_version_promoted_reads_manifest_history(
        fake_artifacts, manifest_reads):
    obj = _with_adi_version("1.4")
    obj._resolve_requested_adi(github_token=None)
    assert obj._adi_version == "1.4.0"
    assert manifest_reads == []  # a release: its manifest-history entry
