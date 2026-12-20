# Copyright 2026 CME Research
# SPDX-License-Identifier: GPL-3.0-only
"""
Static consistency checks for cmeresearch_bringup launch files and configs.

Pure file analysis (yaml + ast), so it needs no other cme packages at test time.

Known, not-yet-fixed problems are listed in KNOWN_BROKEN_* and marked as strict
xfail: CI stays green and documents them, any *new* breakage fails CI, and
fixing a known one makes the xfail "unexpectedly pass" so the list gets cleaned up.
"""

import ast
from collections import defaultdict
import math
import pathlib
import re

import pytest
import yaml

PKG = 'cmeresearch_bringup'
ROOT = pathlib.Path(__file__).resolve().parent.parent
LAUNCH_PY = sorted(
    p for d in ('launch', 'driver') for p in (ROOT / d).glob('*.launch.py'))
YAML_FILES = sorted(
    p for d in ('config',) for ext in ('*.yaml', '*.yml')
    for p in (ROOT / d).rglob(ext))
ROBOTS_WITH_TWIST_MUX = ('cmexa', 'cmexaiii', 'cmexamini')
# Robots deployed with <robot>_hardware / <robot>_nav_* launch files.
ROBOTS = ('cmexa', 'cmexaiii', 'cmexamini')
# Robots that run another robot's launch files with robot:=<name>; they differ
# only in the description (urdf/<robot>/) and in config/<robot>/.
SHARED_LAUNCH = {'cmexa': 'cmexaiii'}

# Launch file -> config path (relative to the package share dir) that it loads
# but that is missing from the source tree or the CMake install rules.
KNOWN_BROKEN_REFERENCES = {
}
# Launch file -> cmeresearch_description xacro it loads that does not exist.
KNOWN_BROKEN_DESCRIPTION = {
}
# Launch files present in the repo but not installed by CMakeLists.txt.
KNOWN_UNINSTALLED_LAUNCH = {
}


def rel(p):
    return p.relative_to(ROOT).as_posix()


# --- CMake install rules -------------------------------------------------------

def installed_files():
    """Map installed path (relative to share/<pkg>) -> source path."""
    cmake = (ROOT / 'CMakeLists.txt').read_text()
    cmake = re.sub(r'#.*', '', cmake)
    out = {}
    for files, dest in re.findall(
            r'install\s*\(\s*FILES(.*?)DESTINATION\s+share/\$\{PROJECT_NAME\}/?(\S*)\s*\)',
            cmake, re.S):
        for src in files.split():
            out[(pathlib.PurePosixPath(dest) / pathlib.PurePosixPath(src).name).as_posix()] = src
    return out


INSTALLED = installed_files()


def test_install_rules_reference_existing_files():
    missing = sorted(src for src in INSTALLED.values() if not (ROOT / src).exists())
    assert not missing, f'CMakeLists.txt installs files that do not exist: {missing}'


# --- YAML ---------------------------------------------------------------------

@pytest.mark.parametrize('path', YAML_FILES, ids=rel)
def test_yaml_parses(path):
    yaml.safe_load(path.read_text())


# --- launch files ---------------------------------------------------------------

def parse(path):
    return ast.parse(path.read_text(), filename=str(path))


@pytest.mark.parametrize('path', LAUNCH_PY, ids=rel)
def test_launch_file_defines_generate_launch_description(path):
    tree = parse(path)
    names = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
    assert 'generate_launch_description' in names


def call_name(node):
    f = node.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, 'id', None)


def literal_path(parts):
    """Join path parts if they are all literals rooted at this package's share dir."""
    if not parts:
        return None
    head, rest = parts[0], parts[1:]
    if not (isinstance(head, ast.Call)
            and call_name(head) in ('FindPackageShare', 'get_package_share_directory')
            and head.args and isinstance(head.args[0], ast.Constant)
            and head.args[0].value == PKG):
        return None
    strs = []
    for part in rest:
        if not (isinstance(part, ast.Constant) and isinstance(part.value, str)):
            return None  # built from a launch argument / substitution
        strs.append(part.value.strip('/'))
    path = '/'.join(s for s in strs if s)
    return path if '.' in pathlib.PurePosixPath(path).name else None


def referenced_configs(path):
    refs = set()
    for node in ast.walk(parse(path)):
        if not isinstance(node, ast.Call):
            continue
        name = call_name(node)
        if name == 'PathJoinSubstitution' and node.args and isinstance(node.args[0], ast.List):
            p = literal_path(node.args[0].elts)
        elif name == 'join':  # os.path.join
            p = literal_path(node.args)
        else:
            continue
        if p:
            refs.add(p)
    return refs


REFERENCES = sorted((rel(lf), ref) for lf in LAUNCH_PY for ref in referenced_configs(lf))


def test_reference_extraction_finds_configs():
    assert len(REFERENCES) >= 10, 'static launch-file analysis stopped finding config paths'


def _ref_param(launch_file, ref):
    reason = KNOWN_BROKEN_REFERENCES.get((launch_file, ref))
    marks = [pytest.mark.xfail(strict=True, reason=reason)] if reason else []
    return pytest.param(launch_file, ref, id=f'{launch_file}:{ref}', marks=marks)


@pytest.mark.parametrize(
    'launch_file,ref', [_ref_param(lf, r) for lf, r in REFERENCES])
def test_referenced_config_exists_and_is_installed(launch_file, ref):
    assert ref in INSTALLED, f'{launch_file} loads {ref}, which CMakeLists.txt does not install'
    assert (ROOT / INSTALLED[ref]).exists(), f'{INSTALLED[ref]} does not exist'


def test_known_broken_list_is_current():
    stale = sorted(set(KNOWN_BROKEN_REFERENCES) - set(REFERENCES))
    assert not stale, f'KNOWN_BROKEN_REFERENCES entries no longer referenced: {stale}'


@pytest.mark.parametrize('path', [
    pytest.param(p, id=rel(p), marks=[pytest.mark.xfail(
        strict=True, reason=KNOWN_UNINSTALLED_LAUNCH[rel(p)])]
        if rel(p) in KNOWN_UNINSTALLED_LAUNCH else [])
    for p in LAUNCH_PY if rel(p).startswith('launch/')])
def test_launch_file_is_installed(path):
    assert f'launch/{path.name}' in INSTALLED


# --- twist_mux ------------------------------------------------------------------

EXPECTED_PRIORITY_ORDER = ['joystick', 'keyboard', 'mqtt', 'navigation']


@pytest.mark.parametrize('robot', ROBOTS_WITH_TWIST_MUX)
def test_twist_mux_priorities(robot):
    data = yaml.safe_load((ROOT / 'config' / robot / 'twist_mux_topics.yaml').read_text())
    topics = data['twist_mux']['ros__parameters']['topics']
    assert set(EXPECTED_PRIORITY_ORDER) <= set(topics), f'missing inputs in {robot}'
    prios = [topics[name]['priority'] for name in EXPECTED_PRIORITY_ORDER]
    # Documented order: joystick 100 > keyboard 90 > MQTT 80 > Nav2 10.
    assert prios == sorted(prios, reverse=True) and len(set(prios)) == len(prios), prios
    assert topics['joystick']['topic'] == '/teleop/cmd_vel'
    assert topics['mqtt']['topic'] == '/mqtt/cmd_vel'
    for name, t in topics.items():
        assert 0 <= t['priority'] <= 255, name
        assert t['timeout'] > 0, name
    assert len({t['topic'] for t in topics.values()}) == len(topics), 'duplicate input topic'


# --- software e-stop ---------------------------------------------------------------
# sm_robot publishes /hardware/e_stop (std_msgs/Bool) and provides the Trigger
# services below. This is a software stop supplementing the hardware e-stop,
# not a safety function.

E_STOP_TOPIC = '/hardware/e_stop'
E_STOP_RESET_SRV = '/hardware/e_stop_reset'
E_STOP_TRIGGER_SRV = '/hardware/e_stop_trigger'


@pytest.mark.parametrize('robot', ROBOTS_WITH_TWIST_MUX)
def test_twist_mux_e_stop_lock_blocks_every_input(robot):
    locks = yaml.safe_load((ROOT / 'config' / robot / 'twist_mux_locks.yaml').read_text())
    locks = locks['twist_mux']['ros__parameters']['locks']
    assert locks.get('e_stop') == {'topic': E_STOP_TOPIC, 'timeout': 0.0, 'priority': 255}, (
        f'{robot}: e_stop lock missing or wrong: {locks.get("e_stop")}')
    topics = yaml.safe_load((ROOT / 'config' / robot / 'twist_mux_topics.yaml').read_text())
    topics = topics['twist_mux']['ros__parameters']['topics']
    # twist_mux only blocks inputs whose priority is below the lock's.
    above = {name: t['priority'] for name, t in topics.items() if t['priority'] >= 255}
    assert not above, f'{robot}: inputs not stopped by the e_stop lock: {above}'


@pytest.mark.parametrize('robot', ROBOTS)
def test_joystick_e_stop_uses_the_state_machine_services(robot):
    cfg = yaml.safe_load((ROOT / 'config' / robot / 'joy2twist_ugv.yaml').read_text())
    e_stop = cfg['/**']['ros__parameters']['e_stop']
    assert e_stop == {'present': True, 'topic': E_STOP_TOPIC,
                      'reset_srv': E_STOP_RESET_SRV,
                      'trigger_srv': E_STOP_TRIGGER_SRV}, f'{robot}: {e_stop}'


# --- stepper driver nodes ---------------------------------------------------------

def kwarg(call, name):
    return next((k.value for k in call.keywords if k.arg == name), None)


def literal_items(dict_node):
    out = {}
    for k, v in zip(dict_node.keys, dict_node.values):
        try:
            out[ast.literal_eval(k)] = ast.literal_eval(v)
        except ValueError:
            pass  # value comes from a launch substitution
    return out


def stepper_nodes(path):
    nodes = []
    for node in ast.walk(parse(path)):
        if not (isinstance(node, ast.Call) and call_name(node) == 'Node'):
            continue
        exe = kwarg(node, 'executable')
        if not (isinstance(exe, ast.Constant) and exe.value == 'stepper_driver_node'):
            continue
        params = {}
        p = kwarg(node, 'parameters')
        if isinstance(p, ast.List):
            for d in p.elts:
                if isinstance(d, ast.Dict):
                    params.update(literal_items(d))
        remaps = {}
        r = kwarg(node, 'remappings')
        if isinstance(r, ast.List):
            for t in r.elts:
                try:
                    a, b = ast.literal_eval(t)
                    remaps[a] = b
                except ValueError:
                    pass
        nodes.append((node.lineno, params, remaps))
    return nodes


STEPPER_LAUNCH = [p for p in LAUNCH_PY if stepper_nodes(p)]


def test_stepper_launch_files_found():
    assert STEPPER_LAUNCH, 'no launch file starts stepper_driver_node'


@pytest.mark.parametrize('path', STEPPER_LAUNCH, ids=rel)
def test_stepper_node_parameters(path):
    ports = defaultdict(list)
    wheels = []
    for line, params, remaps in stepper_nodes(path):
        where = f'{rel(path)}:{line}'
        res = params.get('step_resolution', 8)
        assert res in [2 ** i for i in range(9)], f'{where}: invalid step_resolution {res}'
        pos = str(params.get('brick_position', 'a'))
        assert re.fullmatch(r'[a-hA-H]', pos), f'{where}: invalid brick_position {pos!r}'
        ports[(params.get('bricklet_host', 'localhost'), pos.lower())].append(where)
        assert params.get('gear_ratio', 1.0) > 0, where
        assert params.get('steps_per_revolution', 200) > 0, where
        assert params.get('max_step_vel', 1000) > 0, where
        assert 0 <= params.get('freewheel_mode', 0) <= 3, where
        wheel = params.get('wheel_name')
        wheels.append(wheel)
        if wheel and {'drive_input', 'drive_output'} <= set(remaps):
            prefix = wheel.removesuffix('_wheel')
            for key in ('drive_input', 'drive_output'):
                assert f'/{prefix}/' in remaps[key], (
                    f'{where}: wheel {wheel} remaps {key} to {remaps[key]}')
            assert remaps['drive_input'].endswith('/cmd_vel'), where
            assert remaps['drive_output'].endswith('/feedback'), where
    dup_ports = {k: v for k, v in ports.items() if len(v) > 1}
    assert not dup_ports, f'two drivers on the same bricklet port: {dup_ports}'
    named = [w for w in wheels if w]
    assert len(named) == len(set(named)), f'duplicate wheel_name: {wheels}'


@pytest.mark.parametrize('path', STEPPER_LAUNCH, ids=rel)
def test_stepper_nodes_respawn(path):
    """A dead wheel driver must come back on its own (nothing else restarts it)."""
    for node in ast.walk(parse(path)):
        if not (isinstance(node, ast.Call) and call_name(node) == 'Node'):
            continue
        exe = kwarg(node, 'executable')
        if not (isinstance(exe, ast.Constant) and exe.value == 'stepper_driver_node'):
            continue
        respawn = kwarg(node, 'respawn')
        assert isinstance(respawn, ast.Constant) and respawn.value is True, (
            f'{rel(path)}:{node.lineno}: stepper_driver_node without respawn=True')


@pytest.mark.parametrize('path', STEPPER_LAUNCH, ids=rel)
def test_stepper_nodes_share_drive_geometry(path):
    """All wheels of one robot should use the same step/gear configuration."""
    keys = ('step_resolution', 'steps_per_revolution', 'gear_ratio', 'max_step_vel')
    configs = {tuple(params.get(k) for k in keys) for _, params, _ in stepper_nodes(path)}
    assert len(configs) == 1, f'{rel(path)}: wheels differ in {keys}: {configs}'


# cmexa_base names its ROS node after the ros2_control <ros2_control name="...">
# in cmeresearch_description and publishes/subscribes the wheel topics as
# ~/<wheel>/cmd_vel and ~/<wheel>/feedback. Every robot uses the component name
# "cmexa_base", so the topics are the same everywhere; a driver remapped to
# anything else never gets a command. Launch files are discovered, not listed:
# a new robot is covered automatically.
WHEEL_TOPIC = re.compile(r'^/cmexa_base/(front|rear)_(left|right)/(cmd_vel|feedback|state)$')
ROBOT_STEPPER_LAUNCH = [p for p in STEPPER_LAUNCH if p.name.startswith('cmexa')]
# Launch files without sm_robot, whose state topics are not remapped.
NO_STATE_REMAP = set()


@pytest.mark.parametrize('path', ROBOT_STEPPER_LAUNCH, ids=rel)
def test_stepper_topics_match_hardware_component(path):
    launch_file = rel(path)
    nodes = stepper_nodes(path)
    states = []
    for line, params, remaps in nodes:
        where = f'{launch_file}:{line}'
        suffixes = {'drive_input': 'cmd_vel', 'drive_output': 'feedback', 'state': 'state'}
        if launch_file in NO_STATE_REMAP:
            del suffixes['state']
        wheels = set()
        for key, suffix in suffixes.items():
            assert key in remaps, f'{where}: {key} not remapped'
            m = WHEEL_TOPIC.match(remaps[key])
            assert m and m.group(3) == suffix, (
                f'{where}: {key} -> {remaps[key]}, expected /cmexa_base/<wheel>/{suffix}')
            wheels.add(m.group(1, 2))
        assert len(wheels) == 1, f'{where}: remaps mix several wheels: {remaps}'
        states.append(remaps['drive_input'])
    assert len(states) == len(set(states)), f'drivers share a wheel: {states}'


@pytest.mark.parametrize('path', ROBOT_STEPPER_LAUNCH, ids=rel)
def test_stepper_nodes_follow_the_state_machine_heartbeat(path):
    """Drivers brake on e-stop and when /robot_state is silent for 1 s."""
    for line, params, _ in stepper_nodes(path):
        where = f'{rel(path)}:{line}'
        assert params.get('robot_state_topic') == '/robot_state', where
        assert params.get('state_timeout') == 1.0, where
        assert params.get('feedback_rate') == 50.0, where


def controller_wheel_joints(robot):
    """Wheel joints commanded by the robot's diff/mecanum base controller."""
    joints = set()
    for path in (ROOT / 'config' / robot).glob('*controllers.yaml'):
        for section in yaml.safe_load(path.read_text()).values():
            params = (section or {}).get('ros__parameters', {})
            joints.update(params.get('left_wheel_names', []))
            joints.update(params.get('right_wheel_names', []))
            joints.update(v for k, v in params.items()
                          if k.endswith('_wheel_command_joint_name'))
    return joints


@pytest.mark.parametrize('robot', ROBOTS)
def test_every_controller_wheel_has_a_stepper_driver(robot):
    # cmexamini: only rear_left and front_right are driven; a controller wheel
    # without a driver reports 0 and corrupts the closed-loop odometry.
    joints = controller_wheel_joints(robot)
    assert joints, f'{robot}: no wheel joints in config/{robot}/*controllers.yaml'
    launch = ROOT / 'launch' / f'{SHARED_LAUNCH.get(robot, robot)}_hardware.launch.py'
    driven = set()
    for _, params, remaps in stepper_nodes(launch):
        wheel = params['wheel_name']
        assert f"/{wheel.removesuffix('_wheel')}/feedback" in remaps['drive_output']
        driven.add(f'{wheel}_joint')
    missing = sorted(joints - driven)
    assert not missing, f'{robot}: controller wheels without a stepper driver: {missing}'


# --- robot description ------------------------------------------------------------

def description_xacros(path):
    for node in ast.walk(parse(path)):
        if not (isinstance(node, ast.Call) and call_name(node) == 'PathJoinSubstitution'
                and node.args and isinstance(node.args[0], ast.List)):
            continue
        head, *rest = node.args[0].elts or [None]
        if not (isinstance(head, ast.Call) and call_name(head) == 'FindPackageShare'
                and head.args and isinstance(head.args[0], ast.Constant)
                and head.args[0].value == 'cmeresearch_description'):
            continue
        if all(isinstance(r, ast.Constant) and isinstance(r.value, str) for r in rest):
            yield node.lineno, '/'.join(r.value.strip('/') for r in rest)


@pytest.mark.parametrize('path', [
    pytest.param(p, id=rel(p), marks=[pytest.mark.xfail(
        strict=True, reason=KNOWN_BROKEN_DESCRIPTION[rel(p)])]
        if rel(p) in KNOWN_BROKEN_DESCRIPTION else [])
    for p in LAUNCH_PY])
def test_description_xacro_paths(path):
    """cmeresearch_description ships every robot as urdf/<robot>/robot.urdf.xacro."""
    for line, ref in description_xacros(path):
        if ref.endswith('.xacro'):
            assert re.fullmatch(r'urdf/\w+/robot\.urdf\.xacro', ref), (
                f'{rel(path)}:{line}: {ref} is not a cmeresearch_description robot model')


# --- controllers ------------------------------------------------------------------

@pytest.mark.parametrize('path', sorted((ROOT / 'config').rglob('*controllers.yaml')), ids=rel)
def test_controller_yaml_shape(path):
    data = yaml.safe_load(path.read_text())
    cm = data.get('controller_manager', {}).get('ros__parameters', {})
    assert cm.get('update_rate', 0) > 0, 'controller_manager.update_rate must be > 0'
    declared = {k for k, v in cm.items() if isinstance(v, dict) and 'type' in v}
    assert declared, 'no controllers declared'
    for name in declared:
        if name == 'joint_state_broadcaster':
            continue
        assert name in data and 'ros__parameters' in data[name], (
            f'controller {name} declared without a parameter section')
        params = data[name]['ros__parameters']
        for key, val in params.items():
            if key.startswith('wheel') and isinstance(val, (int, float)):
                assert math.isfinite(val) and val > 0, f'{name}.{key} = {val}'


LIMIT_KEY = re.compile(r'(max|min)_(velocity|acceleration|deceleration|jerk)(_reverse)?')


@pytest.mark.parametrize('path', sorted((ROOT / 'config').rglob('*controllers.yaml')), ids=rel)
def test_controller_limits_are_not_zero(path):
    """
    control_toolbox::RateLimiter applies every limit that is not NaN.

    The has_*_limits flags are ignored by current ros2_controllers, so a limit of
    0.0 (e.g. max_jerk: 0.0 meant as "unused") is active and pins the commanded
    velocity at 0: the robot never moves. Leave an unused limit out instead.
    """
    data = yaml.safe_load(path.read_text())
    for ctrl, section in data.items():
        params = (section or {}).get('ros__parameters', {})
        for key, val in params.items():
            last = key.rsplit('.', 1)[-1]
            if LIMIT_KEY.fullmatch(last) and isinstance(val, (int, float)):
                assert val != 0, f'{ctrl}.{key} = 0 blocks the axis (omit it to disable)'


# Odometry topic of each base controller type (Jazzy ros2_controllers).
ODOM_TOPIC = {
    'diff_drive_controller/DiffDriveController': 'odom',
    'mecanum_drive_controller/MecanumDriveController': 'odometry',
}


def _odometry_topics(robot):
    topics = set()
    for path in (ROOT / 'config' / robot).glob('*controllers.yaml'):
        data = yaml.safe_load(path.read_text())
        cm = data.get('controller_manager', {}).get('ros__parameters', {})
        for name, section in data.items():
            # the type is set in the controller's section or in controller_manager's
            kind = ((section or {}).get('ros__parameters', {}).get('type')
                    or (cm.get(name) or {}).get('type'))
            if kind in ODOM_TOPIC:
                topics.add(f'/{name}/{ODOM_TOPIC[kind]}')
    return topics


@pytest.mark.parametrize('robot', ROBOTS)
def test_nav2_reads_the_base_controller_odometry(robot):
    """Nothing publishes /odom: Nav2 must read the base controller's topic."""
    topics = _odometry_topics(robot) or _odometry_topics(SHARED_LAUNCH.get(robot, robot))
    assert len(topics) == 1, topics
    nav = yaml.safe_load((ROOT / 'config' / robot / 'nav_params.yaml').read_text())
    for node in ('controller_server', 'velocity_smoother'):
        assert nav[node]['ros__parameters'].get('odom_topic') in topics, node


# --- mqtt_bridge -------------------------------------------------------------

CONFIG_DIR = ROOT / 'config'
# Only the ROS 2 parameter format.
BRIDGE_FILES = sorted(p for p in CONFIG_DIR.glob('*/mqtt_bridge_params.yaml')
                      if 'mqtt_bridge_node' in (yaml.safe_load(p.read_text()) or {}))


def _bridges(path):
    params = yaml.safe_load(path.read_text())['mqtt_bridge_node']['ros__parameters']
    return params, params['bridge']


@pytest.mark.parametrize('path', BRIDGE_FILES, ids=lambda p: p.parent.name)
def test_mqtt_bridge_count_matches(path):
    # mqtt_bridge only reads bridge1..bridge<n_bridges>: a bridge appended
    # without raising n_bridges is silently ignored.
    params, bridges = _bridges(path)
    assert sorted(bridges) == sorted(f'bridge{i}' for i in range(1, params['n_bridges'] + 1))


@pytest.mark.parametrize('robot', ROBOTS)
def test_webapp_navigation_goal_is_bridged_to_nav2(robot):
    # Webapp "Navigate to pose" publishes a map-frame PoseStamped on
    # ~/amr_control/move_base_goal; Nav2's bt_navigator listens on /goal_pose.
    _, bridges = _bridges(CONFIG_DIR / robot / 'mqtt_bridge_params.yaml')
    assert ['mqtt_bridge.bridge:MqttToRosBridge', 'geometry_msgs.msg:PoseStamped',
            '~/amr_control/move_base_goal', '/goal_pose'] in bridges.values()


@pytest.mark.parametrize('robot', ROBOTS)
def test_motor_feedback_bridge_matches_hardware_component(robot):
    # The webapp's motor panel reads ~/base/<wheel>/feedback, bridged from the
    # topic the stepper driver publishes (= cmexa_base's ~/<wheel>/feedback).
    _, bridges = _bridges(CONFIG_DIR / robot / 'mqtt_bridge_params.yaml')
    feedback = [b[2] for b in bridges.values() if b[1].endswith('TinkerStepperFeedback')]
    assert feedback, f'{robot}: no motor feedback bridged'
    for topic in feedback:
        assert WHEEL_TOPIC.match(topic), f'{robot}: no stepper driver publishes {topic}'


NAV_LAUNCH = sorted(p for p in ROOT.glob('launch/*_nav_*.launch.py')
                    if p.name.split('_nav_')[0] not in SHARED_LAUNCH)


@pytest.mark.parametrize('path', NAV_LAUNCH, ids=rel)
def test_nav_launch_has_one_localizer_and_the_map_manager(path):
    text = path.read_text()
    assert "'use_localization': 'False'" in text, (
        f'{rel(path)}: Nav2 would start AMCL and map_server next to slam_toolbox')
    assert "executable='map_manager.py'" in text
    mode = 'localization' if 'localization' in path.name else 'mapping'
    assert f"'mode': '{mode}'" in text


@pytest.mark.parametrize('kind', ['hardware', 'nav_mapping', 'nav_localization'])
@pytest.mark.parametrize('robot', sorted(SHARED_LAUNCH))
def test_shared_launch_file_runs_the_other_robot_with_its_name(robot, kind):
    # cmexa_hardware.launch.py must start cmexaiii_hardware.launch.py with
    # robot:=cmexa, so the description and config/cmexa/ are used.
    text = (ROOT / 'launch' / f'{robot}_{kind}.launch.py').read_text()
    assert f"'{SHARED_LAUNCH[robot]}_{kind}.launch.py'" in text
    assert f"{{'robot': '{robot}'}}" in text
    shared = (ROOT / 'launch' / f'{SHARED_LAUNCH[robot]}_{kind}.launch.py').read_text()
    assert re.search(r'DeclareLaunchArgument\(\s*[\'"]robot[\'"]', shared), (
        'shared file has no robot argument')
    assert f'config/{SHARED_LAUNCH[robot]}' not in shared, 'shared file hard-codes its config dir'


@pytest.mark.parametrize('kind', ['hardware', 'nav_mapping', 'nav_localization'])
@pytest.mark.parametrize('robot', ROBOTS)
def test_robot_has_launch_and_configs(robot, kind):
    assert (ROOT / 'launch' / f'{robot}_{kind}.launch.py').exists()
    for name in ('nav_params.yaml', 'slam_params.yaml', 'slam_params_localization.yaml',
                 'mqtt_bridge_params.yaml', 'twist_mux_topics.yaml', 'twist_mux_locks.yaml'):
        assert (CONFIG_DIR / robot / name).exists(), f'{robot}: config/{robot}/{name} missing'


@pytest.mark.parametrize('robot', ROBOTS)
def test_map_manager_is_bridged(robot):
    _, bridges = _bridges(CONFIG_DIR / robot / 'mqtt_bridge_params.yaml')
    wired = list(bridges.values())
    assert ['mqtt_bridge.bridge:MqttToRosBridge', 'std_msgs.msg:String',
            '~/map/command', '/map_manager/command'] in wired
    assert ['mqtt_bridge.bridge:RosToMqttBridge', 'std_msgs.msg:String',
            '/map_manager/status', '~/map/status'] in wired


# cmexamini product limit (risk assessment: 2 kg at 0.3 m/s = 0.09 J). Every
# layer that can command the wheels must stay within it.
CMEXAMINI_MAX_SPEED = 0.3  # m/s


def test_cmexamini_speed_limit():
    cfg = ROOT / 'config' / 'cmexamini'
    ctrl = yaml.safe_load((cfg / 'cmexamini_base_diff_controllers.yaml').read_text())
    diff = ctrl['cmexa_base_diff_controller']['ros__parameters']
    radius, track = diff['wheel_radius'], diff['wheel_separation']
    limit = CMEXAMINI_MAX_SPEED + 1e-6

    # 1. Stepper drivers: hard cap per wheel, enforced by the bricklet.
    nodes = stepper_nodes(ROOT / 'launch' / 'cmexamini_hardware.launch.py')
    assert nodes
    for line, p, _ in nodes:
        rev_per_s = p['max_step_vel'] / (p['steps_per_revolution'] * p['step_resolution']
                                         * p.get('gear_ratio', 1.0))
        speed = rev_per_s * 2 * math.pi * radius
        assert speed <= limit, f'line {line}: wheel cap {speed:.3f} m/s'

    # 2. Base controller: linear and turning wheel speed.
    assert max(abs(diff['linear.x.max_velocity']), abs(diff['linear.x.min_velocity'])) <= limit
    w = max(abs(diff['angular.z.max_velocity']), abs(diff['angular.z.min_velocity']))
    assert w * track / 2 <= limit

    # 3. Joystick and Nav2.
    joy = yaml.safe_load((cfg / 'joy2twist_ugv.yaml').read_text())['/**']['ros__parameters']
    assert max(joy['linear_velocity_factor'].values()) <= limit
    nav = yaml.safe_load((cfg / 'nav_params.yaml').read_text())
    smoother = nav['velocity_smoother']['ros__parameters']
    xy = smoother['max_velocity'][:2] + smoother['min_velocity'][:2]
    assert max(abs(v) for v in xy) <= limit
