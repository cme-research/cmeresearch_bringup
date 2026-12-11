#!/usr/bin/env python3
"""
Save SLAM maps and report which map the robot is using.

Runs next to slam_toolbox in the nav container. The webapp talks to it over the
mqtt_bridge, in JSON inside std_msgs/String:

  /map_manager/command   {"id": "...", "action": "save", "name": "hall_1"}
  /map_manager/status    mode, map_id, saved maps and the last result (2 s)

Saving <name> writes to maps_dir:

  <name>.posegraph/.data   slam_toolbox graph, loaded in localization mode
  <name>.pgm/.yaml         the usual image map, for RViz and map_server
  <name>.json              the mapping session the map was recorded in

Existing maps are never overwritten: saved poses refer to a map by name, so
replacing it would send the robot to the wrong place.
"""
import json
import os
import re
from datetime import datetime
from pathlib import Path

import rclpy
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile

NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$')
TMP_PREFIX = '.saving_'
GRAPH_SUFFIXES = ('.data', '.posegraph')
SAVE_TIMEOUT_S = 60.0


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
        from nav_msgs.msg import OccupancyGrid
        from slam_toolbox.srv import SerializePoseGraph
        from std_msgs.msg import String
        super().__init__('map_manager')
        self._String = String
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

        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.create_subscription(OccupancyGrid, '/map', self._on_map, latched)
        self.create_subscription(String, '~/command', self._on_command, 10)
        self._status_pub = self.create_publisher(String, '~/status', 10)
        self._client = self.create_client(
            SerializePoseGraph, '/slam_toolbox/serialize_map')
        self._clear_tmp()
        self.create_timer(2.0, self._publish_status)
        self.get_logger().info(
            f'mode: {self._mode}, maps in {self._dir}, '
            + (f'map: {self._map_name}' if self._mode == 'localization'
               else f'session: {self._session}'))

    def _on_map(self, msg):
        self._grid = msg

    def _publish_status(self):
        if self._saving and self.get_clock().now() > self._deadline:
            self._finish(False, 'Saving timed out')
        maps = list_maps(self._dir)
        self._status_pub.publish(self._String(data=json.dumps({
            'mode': self._mode,
            'map_id': current_map_id(
                self._mode, self._map_name, self._session, maps),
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
        self._finish(True, f'Map {name} saved')

    def _clear_tmp(self):
        for path in self._dir.glob(f'{TMP_PREFIX}*'):
            path.unlink(missing_ok=True)

    def _finish(self, ok, message):
        cmd_id, name = self._saving
        self._saving = None
        self._result = {'id': cmd_id, 'ok': ok, 'name': name, 'message': message}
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
