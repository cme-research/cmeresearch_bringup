#!/usr/bin/env python3
# Copyright 2026 CME Research
# SPDX-License-Identifier: GPL-3.0-only
"""
Save SLAM maps and report which map the robot is using.

Runs next to slam_toolbox in the nav container. The webapp talks to it over the
mqtt_bridge, in JSON inside std_msgs/String:

  /map_manager/command   {"id": "...", "action": "save", "name": "hall_1"}
                         with "navigate": true the robot's position is kept for
                         the next start in localization mode on that map
  /map_manager/status    mode, map_id, saved maps and the last result (2 s)

Saving <name> writes to maps_dir:

  <name>.posegraph/.data   slam_toolbox graph, loaded in localization mode
  <name>.pgm/.yaml         the usual image map, for RViz and map_server
  <name>.json              the mapping session the map was recorded in

Existing maps are never overwritten: saved poses refer to a map by name, so
replacing it would send the robot to the wrong place.
"""
from datetime import datetime
import json
import os
from pathlib import Path
import re
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy
from rclpy.qos import QoSProfile

NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$')
TMP_PREFIX = '.saving_'
GRAPH_SUFFIXES = ('.data', '.posegraph')
SAVE_TIMEOUT_S = 60.0
POSE_MAX_AGE_S = 2.0
# Position handed from "save & navigate" to the localization start after it.
START_POSE_FILE = '.start_pose.json'
START_POSE_MAX_AGE_S = 300.0
RELOCATE_TIMEOUT_S = 60.0


def valid_name(name):
    """Return True if name is usable as a map (and file) name."""
    return isinstance(name, str) and NAME_RE.fullmatch(name) is not None


def list_maps(maps_dir):
    """Return the complete saved maps in maps_dir, newest first."""
    maps = []
    for graph in Path(maps_dir).glob('*.posegraph'):
        name = graph.stem
        if not valid_name(name) or not graph.with_suffix('.data').is_file():
            continue
        try:
            meta = json.loads(graph.with_suffix('.json').read_text())
        except (OSError, ValueError):
            meta = {}
        if not isinstance(meta, dict):
            meta = {}
        maps.append({
            'name': name,
            'saved_at': datetime.fromtimestamp(graph.stat().st_mtime).isoformat(
                timespec='seconds'),
            'session': meta.get('session', ''),
        })
    return sorted(maps, key=lambda m: m['saved_at'], reverse=True)


def current_map_id(mode, map_name, session, maps):
    """
    Return the id saved poses belong to right now, or None if unknown.

    While mapping this is the session: every restart begins a new map with a
    new origin, so poses of an earlier session must not be reused.
    """
    if mode != 'localization':
        return session
    return map_name if any(m['name'] == map_name for m in maps) else None


def write_start_pose(maps_dir, map_name, pose):
    """Keep pose, a dict of x, y, z and w, for the next start on map_name."""
    path = Path(maps_dir) / START_POSE_FILE
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps({'map': map_name, 'time': time.time(), 'pose': pose}))
    os.replace(tmp, path)


def take_start_pose(maps_dir, map_name):
    """
    Return the pose kept for map_name, or None, and forget it.

    It is used once and only right after the switch: later the robot may have
    been moved, and a wrong start position is worse than none.
    """
    path = Path(maps_dir) / START_POSE_FILE
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        data = None
    path.unlink(missing_ok=True)
    try:
        if data['map'] != map_name:
            return None
        if not 0 <= time.time() - data['time'] <= START_POSE_MAX_AGE_S:
            return None
        return {key: float(data['pose'][key]) for key in ('x', 'y', 'z', 'w')}
    except (KeyError, TypeError, ValueError):
        return None


def grid_to_pgm(width, height, data):
    """Convert occupancy values (row 0 at the bottom) to a binary PGM."""
    pixels = bytearray()
    for row in range(height - 1, -1, -1):
        for value in data[row * width:(row + 1) * width]:
            pixels.append(205 if value < 0 else 0 if value >= 65 else 254)
    return f'P5\n{width} {height}\n255\n'.encode() + bytes(pixels)


def map_yaml(name, resolution, origin_x, origin_y):
    """Return the map_server description of <name>.pgm."""
    # free_thresh 0.196 keeps 205 ("unknown") from being read as free space.
    return (f'image: {name}.pgm\nmode: trinary\nresolution: {resolution:.3f}\n'
            f'origin: [{origin_x:.3f}, {origin_y:.3f}, 0]\n'
            'negate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.196\n')


class MapManager(Node):
    """Saves the current slam_toolbox map on request."""

    def __init__(self):
        """Set up parameters and interfaces."""
        # Imported here so the functions above can be tested without ROS messages.
        from geometry_msgs.msg import PoseStamped
        from geometry_msgs.msg import PoseWithCovarianceStamped
        from nav_msgs.msg import OccupancyGrid
        from slam_toolbox.srv import SerializePoseGraph
        from std_msgs.msg import String
        super().__init__('map_manager')
        self._String = String
        self._PoseWithCovarianceStamped = PoseWithCovarianceStamped
        self._SerializePoseGraph = SerializePoseGraph
        self._dir = Path(self.declare_parameter('maps_dir', '/maps').value)
        self._mode = self.declare_parameter('mode', 'mapping').value
        self._map_name = self.declare_parameter('map_name', '').value
        self._session = datetime.now().strftime('mapping-%Y%m%d-%H%M%S')
        self._result = None
        self._saving = None     # (id, name) of the save in progress
        self._deadline = None
        self._grid = None
        self._last_id = None
        self._pose = None        # (monotonic time, {x, y, z, w}) on the map
        self._keep_pose_for = None   # map the position is being kept for
        self._start_pose = None      # position still to be given to SLAM
        self._start_pose_sent = None
        self._relocate_failed = False

        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(OccupancyGrid, '/map', self._on_map, latched)
        self.create_subscription(String, '~/command', self._on_command, 10)
        self.create_subscription(PoseStamped, '/robot_pose', self._on_pose, 10)
        self._initialpose_pub = self.create_publisher(
            PoseWithCovarianceStamped, '/initialpose', 10)
        self._status_pub = self.create_publisher(String, '~/status', 10)
        self._client = self.create_client(
            SerializePoseGraph, '/slam_toolbox/serialize_map')
        self._clear_tmp()
        self._started = time.monotonic()
        if self._mode == 'localization':
            self._start_pose = take_start_pose(self._dir, self._map_name)
        else:
            (self._dir / START_POSE_FILE).unlink(missing_ok=True)
        self.create_timer(2.0, self._publish_status)
        self.create_timer(1.0, self._handle_start_pose)
        self.get_logger().info(
            f'mode: {self._mode}, maps in {self._dir}, '
            + (f'map: {self._map_name}' if self._mode == 'localization'
               else f'session: {self._session}'))

    def _on_map(self, msg):
        self._grid = msg

    def _on_pose(self, msg):
        p, q = msg.pose.position, msg.pose.orientation
        self._pose = (time.monotonic(), {'x': p.x, 'y': p.y, 'z': q.z, 'w': q.w})

    def _current_pose(self):
        if self._pose is None or time.monotonic() - self._pose[0] > POSE_MAX_AGE_S:
            return None
        return self._pose[1]

    def _handle_start_pose(self):
        if self._keep_pose_for:
            # Until this container is restarted, so that a robot that still
            # moved a little starts from where it really is.
            pose = self._current_pose()
            if pose:
                write_start_pose(self._dir, self._keep_pose_for, pose)
            return
        if self._start_pose is None or self._relocate_failed:
            return
        now = time.monotonic()
        if self._start_pose_sent is not None:
            if self._is_at(self._start_pose):
                self.get_logger().info('Position taken over from mapping')
                self._start_pose = None
                return
        if now - self._started > RELOCATE_TIMEOUT_S:
            self._relocate_failed = True
            self._result = {'id': '', 'ok': False, 'name': self._map_name, 'message':
                            'The robot could not be located on the map. Load the map again.'}
            self.get_logger().error(self._result['message'])
            return
        # SLAM has loaded the map once it publishes it. Repeat every 3 s.
        if self._grid is None or self._initialpose_pub.get_subscription_count() == 0:
            return
        if self._start_pose_sent is not None and now - self._start_pose_sent < 3.0:
            return
        msg = self._PoseWithCovarianceStamped()
        msg.header.frame_id = 'map'
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.pose.pose.position.x = self._start_pose['x']
        msg.pose.pose.position.y = self._start_pose['y']
        msg.pose.pose.orientation.z = self._start_pose['z']
        msg.pose.pose.orientation.w = self._start_pose['w']
        self._initialpose_pub.publish(msg)
        self._start_pose_sent = now

    def _is_at(self, target):
        pose = self._current_pose()
        if pose is None or self._pose[0] < self._start_pose_sent + 0.5:
            return False
        return (abs(pose['x'] - target['x']) < 0.3 and abs(pose['y'] - target['y']) < 0.3
                # |q1 . q2|: 0.98 is about 23 degrees
                and abs(pose['z'] * target['z'] + pose['w'] * target['w']) > 0.98)

    def _publish_status(self):
        if self._saving and self.get_clock().now() > self._deadline:
            self._finish(False, 'Saving timed out')
        maps = list_maps(self._dir)
        self._status_pub.publish(self._String(data=json.dumps({
            'mode': self._mode,
            # None also while the robot's position on the map is being restored,
            # so that nobody sends it to a pose meanwhile.
            'map_id': None if self._start_pose else current_map_id(
                self._mode, self._map_name, self._session, maps),
            'locating': self._start_pose is not None and not self._relocate_failed,
            'map_name': self._map_name if self._mode == 'localization' else '',
            'map_available': self._grid is not None,
            'maps': maps,
            'saving': bool(self._saving),
            'last_result': self._result,
        })))

    def _on_command(self, msg):
        try:
            cmd = json.loads(msg.data)
            action, name, cmd_id = cmd['action'], cmd.get('name', ''), cmd.get('id', '')
            navigate = cmd.get('navigate') is True
        except (ValueError, KeyError, TypeError, AttributeError):
            self.get_logger().warning('Ignoring malformed map command')
            return
        # MQTT QoS 1 may deliver a command twice.
        if cmd_id and cmd_id == self._last_id:
            return
        if action != 'save':
            self.get_logger().warning(f'Ignoring unknown map command {action!r}')
            return
        self._last_id = cmd_id
        error = self._why_not_save(name)
        if error:
            if self._saving:
                return  # keep the running save's result
            self._saving = (cmd_id, name if isinstance(name, str) else '')
            self._finish(False, error)
            return
        self._navigate = navigate
        self._start_save(cmd_id, name)

    def _why_not_save(self, name):
        if self._saving:
            return 'Another map is being saved'
        if self._mode == 'localization':
            return 'Only a map that is being recorded can be saved'
        if not valid_name(name):
            return 'Use only letters, digits, - and _ in the map name'
        if any(self._path(name, s).exists()
               for s in (*GRAPH_SUFFIXES, '.pgm', '.yaml', '.json')):
            return f'A map named {name} already exists'
        if self._grid is None:
            return 'There is no map yet'
        if not self._client.service_is_ready():
            return 'SLAM is not running'
        return None

    def _path(self, name, suffix):
        return self._dir / f'{name}{suffix}'

    def _start_save(self, cmd_id, name):
        self._saving = (cmd_id, name)
        self._deadline = self.get_clock().now() + rclpy.duration.Duration(
            seconds=SAVE_TIMEOUT_S)
        self.get_logger().info(f'Saving map {name}')
        request = self._SerializePoseGraph.Request()
        request.filename = str(self._dir / f'{TMP_PREFIX}{name}')
        token = self._saving
        self._client.call_async(request).add_done_callback(
            lambda future: self._on_serialized(future, token))
        self._publish_status()

    def _on_serialized(self, future, token):
        if self._saving is not token:
            return  # timed out meanwhile
        name = token[1]
        try:
            if future.result().result != 0:
                raise OSError('SLAM could not write the map')
            tmp = {s: self._path(f'{TMP_PREFIX}{name}', s) for s in GRAPH_SUFFIXES}
            for path in tmp.values():
                if not path.is_file() or path.stat().st_size == 0:
                    raise OSError('SLAM wrote no map file')
            grid, info = self._grid, self._grid.info
            self._path(name, '.pgm').write_bytes(
                grid_to_pgm(info.width, info.height, grid.data))
            self._path(name, '.yaml').write_text(map_yaml(
                name, info.resolution, info.origin.position.x, info.origin.position.y))
            self._path(name, '.json').write_text(json.dumps({'session': self._session}))
            # .posegraph last: it is what makes the map show up in the list.
            for suffix in GRAPH_SUFFIXES:
                os.replace(tmp[suffix], self._path(name, suffix))
        except Exception as e:
            # The name was free before, so everything under it is ours.
            for suffix in (*GRAPH_SUFFIXES, '.pgm', '.yaml', '.json'):
                self._path(name, suffix).unlink(missing_ok=True)
            self._finish(False, f'Map {name} could not be saved: {e}')
            return
        kept = False
        if self._navigate:
            pose = self._current_pose()
            try:
                if pose:
                    write_start_pose(self._dir, name, pose)
                    self._keep_pose_for = name
                    kept = True
            except OSError as e:
                self.get_logger().error(f'Could not keep the position: {e}')
        self._finish(True, f'Map {name} saved', start_pose=kept)

    def _clear_tmp(self):
        for path in self._dir.glob(f'{TMP_PREFIX}*'):
            path.unlink(missing_ok=True)

    def _finish(self, ok, message, start_pose=False):
        cmd_id, name = self._saving
        self._saving = None
        self._result = {'id': cmd_id, 'ok': ok, 'name': name, 'message': message,
                        'start_pose': start_pose}
        log = self.get_logger()
        if ok:
            log.info(message)
        else:
            log.error(message)
        try:
            self._clear_tmp()
        except OSError as e:
            self.get_logger().warning(f'Could not clean up {self._dir}: {e}')
        self._publish_status()


def main():
    """Run the node."""
    rclpy.init()
    node = MapManager()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
