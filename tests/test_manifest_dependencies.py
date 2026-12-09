"""The manifest's Python dependency specs must admit what Hermes core ships.

Hermes core pins Pillow==13.0.0 (pyproject.toml, Python >= 3.14). A manifest cap
of <13 made every profile's plugin dependency check fail against the shared
managed environment, so this guards both the static spec and the live runtime.
"""
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import pytest
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]


def _manifest_requirements():
    reqs = []
    in_block = False
    for raw in (ROOT / 'plugin.yaml').read_text().splitlines():
        if raw.startswith('python_dependencies:'):
            in_block = True
            continue
        if in_block:
            stripped = raw.strip()
            if not stripped.startswith('- '):
                break
            reqs.append(Requirement(stripped[2:].strip().strip('"\'')))
    return reqs


def _pillow():
    matches = [r for r in _manifest_requirements() if r.name.lower() == 'pillow']
    assert len(matches) == 1, 'plugin.yaml must declare exactly one Pillow requirement'
    return matches[0]


@pytest.mark.parametrize('core_pin', ['13.0.0'])
def test_pillow_spec_admits_hermes_core_pin(core_pin):
    assert _pillow().specifier.contains(core_pin), (
        f'plugin.yaml Pillow spec {_pillow().specifier} excludes Hermes core pin {core_pin}')


def test_pillow_spec_keeps_the_tested_floor():
    assert _pillow().specifier.contains('10.0')
    assert not _pillow().specifier.contains('9.5')


def test_installed_pillow_satisfies_manifest():
    try:
        installed = version('Pillow')
    except PackageNotFoundError:  # pragma: no cover - render tests need Pillow anyway
        pytest.skip('Pillow not installed')
    assert _pillow().specifier.contains(installed), (
        f'installed Pillow {installed} not in manifest spec {_pillow().specifier}')
