# Copyright 2026 CME Research
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the parts of map_manager that need no running ROS system."""
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'map_manager.py'
spec = importlib.util.spec_from_file_location('map_manager', SCRIPT)
mm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mm)


@pytest.mark.parametrize('name', ['hall', 'Hall_1', 'cmexaiii_house', 'a', '2nd-floor'])
def test_valid_names(name):
    assert mm.valid_name(name)


@pytest.mark.parametrize('name', [
    '', '.hidden', '../etc', 'a/b', 'a b', 'a;reboot', 'a\n', '-x', 'x' * 65, None, 3])
def test_invalid_names(name):
    assert not mm.valid_name(name)


def make_map(folder, name, suffixes=('.posegraph', '.data')):
    for suffix in suffixes:
        (folder / f'{name}{suffix}').write_text('x')


def test_list_maps_skips_incomplete_and_unfinished(tmp_path):
    make_map(tmp_path, 'good')
    (tmp_path / 'good.json').write_text('{"session": "mapping-1"}')
    make_map(tmp_path, 'by_hand')
    (tmp_path / 'by_hand.json').write_text('not json')
    make_map(tmp_path, 'half', ('.posegraph',))
    make_map(tmp_path, mm.TMP_PREFIX + 'new')
    maps = {m['name']: m['session'] for m in mm.list_maps(tmp_path)}
    assert maps == {'good': 'mapping-1', 'by_hand': ''}


def test_list_maps_without_folder(tmp_path):
    assert mm.list_maps(tmp_path / 'missing') == []


def test_current_map_id():
    maps = [{'name': 'hall'}]
    assert mm.current_map_id('mapping', '', 'mapping-1', maps) == 'mapping-1'
    assert mm.current_map_id('localization', 'hall', 'mapping-1', maps) == 'hall'
    assert mm.current_map_id('localization', 'gone', 'mapping-1', maps) is None


def test_pgm_is_flipped_and_trinary():
    # Bottom row: free, occupied. Top row: unknown, free.
    pgm = mm.grid_to_pgm(2, 2, [0, 100, -1, 0])
    assert pgm == b'P5\n2 2\n255\n' + bytes([205, 254, 254, 0])


def test_yaml_keeps_unknown_unknown():
    import yaml
    data = yaml.safe_load(mm.map_yaml('hall', 0.05, -1.5, 2.0))
    assert data['image'] == 'hall.pgm'
    assert data['origin'] == [-1.5, 2.0, 0]
    unknown = (255 - 205) / 255
    assert data['free_thresh'] <= unknown < data['occupied_thresh']


POSE = {'x': 1.5, 'y': -2.0, 'z': 0.6, 'w': 0.8}


def test_start_pose_is_used_once(tmp_path):
    mm.write_start_pose(tmp_path, 'hall', POSE)
    assert mm.take_start_pose(tmp_path, 'hall') == POSE
    assert mm.take_start_pose(tmp_path, 'hall') is None
    assert list(tmp_path.iterdir()) == []


def test_start_pose_of_another_map_is_dropped(tmp_path):
    mm.write_start_pose(tmp_path, 'hall', POSE)
    assert mm.take_start_pose(tmp_path, 'office') is None
    assert mm.take_start_pose(tmp_path, 'hall') is None


@pytest.mark.parametrize('shift', [-mm.START_POSE_MAX_AGE_S - 1, 3600])
def test_start_pose_must_be_recent(tmp_path, monkeypatch, shift):
    now = mm.time.time()
    monkeypatch.setattr(mm.time, 'time', lambda: now + shift)
    mm.write_start_pose(tmp_path, 'hall', POSE)
    monkeypatch.setattr(mm.time, 'time', lambda: now)
    assert mm.take_start_pose(tmp_path, 'hall') is None


@pytest.mark.parametrize('text', ['', 'x', '[]', '{}', 'null', '{"map": "hall"}',
                                  '{"map": "hall", "time": "x", "pose": {}}'])
def test_broken_start_pose_is_ignored(tmp_path, text):
    (tmp_path / mm.START_POSE_FILE).write_text(text)
    assert mm.take_start_pose(tmp_path, 'hall') is None
