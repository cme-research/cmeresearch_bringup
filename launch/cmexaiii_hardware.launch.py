# Copyright 2026 CME Research
# SPDX-License-Identifier: GPL-3.0-only
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.actions import RegisterEventHandler
from launch.event_handlers import OnProcessExit
from launch.substitutions import Command
from launch.substitutions import EnvironmentVariable
from launch.substitutions import FindExecutable
from launch.substitutions import LaunchConfiguration
from launch.substitutions import PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():
    declared_arguments = []
    declared_arguments.append(
        DeclareLaunchArgument(
            'gui',
            default_value='false',
            description='Start RViz2 automatically with this launch file.',
        )
    )
    declared_arguments.append(
        DeclareLaunchArgument(
            'use_mock_hardware',
            default_value='false',
            description='Start robot with mock hardware mirroring command to its states.',
        )
    )
    declared_arguments.append(
        DeclareLaunchArgument(
            'robot',
            default_value=EnvironmentVariable('ROBOT', default_value='cmexaiii'),
            description='Name of the robot: selects urdf/<robot>/ in cmeresearch_description '
                        'and config/<robot>/ here. cmexa and cmexaiii share this launch file.',
        )
    )
    declared_arguments.append(
        DeclareLaunchArgument(
            'use_sim_time',
            default_value='False',
            description='Use simulation time'),
    )

    use_mock_hardware = LaunchConfiguration('use_mock_hardware')
    robot = LaunchConfiguration('robot')

    robot_description_content = Command(
        [
            PathJoinSubstitution([FindExecutable(name='xacro')]),
            ' ',
            PathJoinSubstitution(
                [FindPackageShare('cmeresearch_description'), 'urdf', robot, ['robot.urdf.xacro']]
            ),
            ' ',
            'use_mock_hardware:=',
            use_mock_hardware,
        ]
    )

    robot_description = {
        'robot_description': ParameterValue(robot_description_content, value_type=str)}

    robot_controllers = PathJoinSubstitution(
        [
            FindPackageShare('cmeresearch_bringup'),
            'config',
            robot,
            'base_mecanum_controllers.yaml',
        ]
    )

    control_node = Node(
        package='controller_manager',
        executable='ros2_control_node',
        parameters=[robot_controllers],
        output='both',
    )

    robot_state_pub_node = Node(
        package='robot_state_publisher',
        executable='robot_state_publisher',
        output='both',
        parameters=[robot_description],
    )

    joint_state_broadcaster_spawner = Node(
        package='controller_manager',
        executable='spawner',
        arguments=['joint_state_broadcaster'],
    )

    robot_controller_spawner = Node(
        package='controller_manager',
        executable='spawner',
        arguments=[
            ['base_mecanum_controller'],
            '--param-file',
            robot_controllers,
            '--controller-ros-args',
            '-r /base_mecanum_controller/reference:=/base_mecanum_controller/cmd_vel',
            '--activate'
        ],
    )

    delay_joint_state_broadcaster_after_robot_controller_spawner = RegisterEventHandler(
        event_handler=OnProcessExit(
            target_action=robot_controller_spawner,
            on_exit=[joint_state_broadcaster_spawner],
        )
    )

    tf_odom_relay = Node(
        package='topic_tools',
        executable='relay',
        name='odom_tf_relay',
        parameters=[{
            'input_topic': '/base_mecanum_controller/tf_odometry',
            'output_topic': '/tf',
        }],
        output='screen',
    )

    # Joystick
    declared_arguments.append(
        DeclareLaunchArgument(
            'joy_config',
            default_value='joy2twist_ugv',
            description='Select configuration file for used joystick.',
        )
    )
    declared_arguments.append(
        DeclareLaunchArgument(
            'joy_vel',
            default_value='/base_mecanum_controller/cmd_vel',
            description='Topic to publish cmd_vel from joystick.',
        )
    )
    declared_arguments.append(
        DeclareLaunchArgument(
            'joy_dev',
            default_value='0',
            description='Param to specify joystick device id.',
        )
    )
    declared_arguments.append(
        DeclareLaunchArgument(
            'publish_stamped_twist',
            default_value='true',
            description='Publish stamped twist instead of raw',
        )
    )
    joy_config = LaunchConfiguration('joy_config')

    declared_arguments.append(
        DeclareLaunchArgument(
            'config_filepath',
            default_value=PathJoinSubstitution(
                [FindPackageShare('cmeresearch_bringup'), 'config', robot, [joy_config, '.yaml']]),
            description='Create filepath to config file',
        )
    )

    config_filepath = LaunchConfiguration('config_filepath')

    joy_linux_node = Node(
        package='joy_linux',
        executable='joy_linux_node',
        emulate_tty='true',
        remappings=[('/diagnostics', 'diagnostics')],
    )

    joy2twist_node = Node(
        package='joy2twist',
        executable='joy2twist',
        parameters=[config_filepath],
        emulate_tty='true',
        remappings=[('/cmd_vel', '/teleop/cmd_vel')],
    )

    # MQTT bridge
    declared_arguments.append(
        DeclareLaunchArgument(
            'mqtt_bridge_config',
            default_value=PathJoinSubstitution(
                [FindPackageShare('cmeresearch_bringup'), 'config', robot,
                 'mqtt_bridge_params.yaml']),
            description='Create filepath to config file',
        )
    )

    mqtt_bridge_config = LaunchConfiguration('mqtt_bridge_config')

    mqtt_bridge_node = Node(
        package='mqtt_bridge',
        executable='mqtt_bridge_node',
        name='mqtt_bridge_node',
        parameters=[mqtt_bridge_config],
        output='both',
    )

    # Twist mux
    default_config_locks = PathJoinSubstitution(
        [FindPackageShare('cmeresearch_bringup'), 'config', robot, 'twist_mux_locks.yaml'])
    default_config_topics = PathJoinSubstitution(
        [FindPackageShare('cmeresearch_bringup'), 'config', robot, 'twist_mux_topics.yaml'])

    declared_arguments.append(
        DeclareLaunchArgument(
            'config_locks',
            default_value=default_config_locks,
            description='Twist mux locks config',
        )
    )
    declared_arguments.append(
        DeclareLaunchArgument(
            'config_topics',
            default_value=default_config_topics,
            description='Twist mux topics config',
        )
    )
    declared_arguments.append(
        DeclareLaunchArgument(
            'cmd_vel_out',
            default_value='/base_mecanum_controller/cmd_vel',
            description='cmd vel output topic'),
    )

    twist_mux_node = Node(
        package='twist_mux',
        executable='twist_mux',
        output='screen',
        remappings=[('/cmd_vel_out', LaunchConfiguration('cmd_vel_out'))],
        parameters=[
            {'use_sim_time': LaunchConfiguration('use_sim_time')},
            LaunchConfiguration('config_locks'),
            LaunchConfiguration('config_topics')]
    )

    # LiDAR
    ldlidar_node_front_left = Node(
        package='ldlidar_stl_ros2',
        executable='ldlidar_stl_ros2_node',
        name='laser_front_left',
        output='screen',
        parameters=[
            {'product_name': 'LDLiDAR_LD19'},
            {'topic_name': 'scan_front_left'},
            {'frame_id': 'base_laser_front_left'},
            {'port_name': '/dev/ttyUSB1'},
            {'port_baudrate': 230400},
            {'laser_scan_dir': True},
            {'enable_angle_crop_func': True},
            {'angle_crop_min': 35.0},
            {'angle_crop_max': 135.0}
        ]
    )

    ldlidar_node_rear_right = Node(
        package='ldlidar_stl_ros2',
        executable='ldlidar_stl_ros2_node',
        name='laser_rear_right',
        output='screen',
        parameters=[
            {'product_name': 'LDLiDAR_LD19'},
            {'topic_name': 'scan_rear_right'},
            {'frame_id': 'base_laser_rear_right'},
            {'port_name': '/dev/ttyUSB0'},
            {'port_baudrate': 230400},
            {'laser_scan_dir': True},
            {'enable_angle_crop_func': True},
            {'angle_crop_min': 35.0},
            {'angle_crop_max': 135.0}
        ]
    )

    # Stepper drivers
    tinkerforge_driver_front_left_stepper = Node(
        package='cmeresearch_stepper_driver',
        executable='stepper_driver_node',
        # Restart the wheel driver if it ever dies (crash, brickd USB loss).
        respawn=True,
        respawn_delay=2.0,
        name='stepper_driver_left_stepper',
        remappings=[
            ('drive_input', '/cmexa_base/front_left/cmd_vel'),
            ('drive_output', '/cmexa_base/front_left/feedback'),
            ('state', '/cmexa_base/front_left/state')],
        parameters=[{'bricklet_host': 'localhost',
                     'bricklet_port': 4223,
                     'brick_position': 'a',
                     'step_resolution': 8,
                     'interpolation': True,
                     'acceleration': 10000,
                     'deceleration': 10000,
                     'steps_per_revolution': 200,
                     'gear_ratio': 5.0,
                     'mirror_direction': False,
                     'max_step_vel': 8000,
                     'wheel_name': 'front_left_wheel',
                     # Software e-stop (supplement, not a safety function): brake on
                     # STATE_EMERGENCY_STOP or when sm_robot's /robot_state heartbeat
                     # (every 200 ms) is silent for state_timeout seconds.
                     'robot_state_topic': '/robot_state',
                     'state_timeout': 1.0,
                     'feedback_rate': 50.0,  # Hz
                     'hw_simulation': False,
                     'standstill_current': 0,
                     'motor_run_current': 800,
                     'standstill_delay_time': 300,
                     'power_down_time': 1000,
                     'stealth_threshold': 4000,
                     'coolstep_threshold': 6000,
                     'classic_threshold': 10000,
                     'high_velocity_chopper_mode': False,
                     # Let the wheel freewheel at standstill (standstill_current=0
                     # only takes effect with freewheel_mode=1 on the SilentStepper V2).
                     'freewheel_mode': 1}]
    )

    tinkerforge_driver_front_right_stepper = Node(
        package='cmeresearch_stepper_driver',
        executable='stepper_driver_node',
        # Restart the wheel driver if it ever dies (crash, brickd USB loss).
        respawn=True,
        respawn_delay=2.0,
        name='stepper_driver_right_stepper',
        remappings=[
            ('drive_input', '/cmexa_base/front_right/cmd_vel'),
            ('drive_output', '/cmexa_base/front_right/feedback'),
            ('state', '/cmexa_base/front_right/state')],
        parameters=[{'bricklet_host': 'localhost',
                     'bricklet_port': 4223,
                     'brick_position': 'b',
                     'step_resolution': 8,
                     'interpolation': True,
                     'acceleration': 10000,
                     'deceleration': 10000,
                     'steps_per_revolution': 200,
                     'gear_ratio': 5.0,
                     'mirror_direction': True,
                     'max_step_vel': 8000,
                     'wheel_name': 'front_right_wheel',
                     # Software e-stop (supplement, not a safety function): brake on
                     # STATE_EMERGENCY_STOP or when sm_robot's /robot_state heartbeat
                     # (every 200 ms) is silent for state_timeout seconds.
                     'robot_state_topic': '/robot_state',
                     'state_timeout': 1.0,
                     'feedback_rate': 50.0,  # Hz
                     'hw_simulation': False,
                     'standstill_current': 0,
                     'motor_run_current': 800,
                     'standstill_delay_time': 300,
                     'power_down_time': 1000,
                     'stealth_threshold': 4000,
                     'coolstep_threshold': 6000,
                     'classic_threshold': 10000,
                     'high_velocity_chopper_mode': False,
                     # Let the wheel freewheel at standstill (standstill_current=0
                     # only takes effect with freewheel_mode=1 on the SilentStepper V2).
                     'freewheel_mode': 1}]
    )

    tinkerforge_driver_rear_left_stepper = Node(
        package='cmeresearch_stepper_driver',
        executable='stepper_driver_node',
        # Restart the wheel driver if it ever dies (crash, brickd USB loss).
        respawn=True,
        respawn_delay=2.0,
        name='stepper_driver_rear_left_stepper',
        remappings=[
            ('drive_input', '/cmexa_base/rear_left/cmd_vel'),
            ('drive_output', '/cmexa_base/rear_left/feedback'),
            ('state', '/cmexa_base/rear_left/state')],
        parameters=[{'bricklet_host': 'localhost',
                     'bricklet_port': 4223,
                     'brick_position': 'c',
                     'step_resolution': 8,
                     'interpolation': True,
                     'acceleration': 10000,
                     'deceleration': 10000,
                     'steps_per_revolution': 200,
                     'gear_ratio': 5.0,
                     'mirror_direction': False,
                     'max_step_vel': 8000,
                     'wheel_name': 'rear_left_wheel',
                     # Software e-stop (supplement, not a safety function): brake on
                     # STATE_EMERGENCY_STOP or when sm_robot's /robot_state heartbeat
                     # (every 200 ms) is silent for state_timeout seconds.
                     'robot_state_topic': '/robot_state',
                     'state_timeout': 1.0,
                     'feedback_rate': 50.0,  # Hz
                     'hw_simulation': False,
                     'standstill_current': 0,
                     'motor_run_current': 800,
                     'standstill_delay_time': 300,
                     'power_down_time': 1000,
                     'stealth_threshold': 4000,
                     'coolstep_threshold': 6000,
                     'classic_threshold': 10000,
                     'high_velocity_chopper_mode': False,
                     # Let the wheel freewheel at standstill (standstill_current=0
                     # only takes effect with freewheel_mode=1 on the SilentStepper V2).
                     'freewheel_mode': 1}]
    )

    tinkerforge_driver_rear_right_stepper = Node(
        package='cmeresearch_stepper_driver',
        executable='stepper_driver_node',
        # Restart the wheel driver if it ever dies (crash, brickd USB loss).
        respawn=True,
        respawn_delay=2.0,
        name='stepper_driver_rear_right_stepper',
        remappings=[
            ('drive_input', '/cmexa_base/rear_right/cmd_vel'),
            ('drive_output', '/cmexa_base/rear_right/feedback'),
            ('state', '/cmexa_base/rear_right/state')],
        parameters=[{'bricklet_host': 'localhost',
                     'bricklet_port': 4223,
                     'brick_position': 'd',
                     'step_resolution': 8,
                     'interpolation': True,
                     'acceleration': 10000,
                     'deceleration': 10000,
                     'steps_per_revolution': 200,
                     'gear_ratio': 5.0,
                     'mirror_direction': True,
                     'max_step_vel': 8000,
                     'wheel_name': 'rear_right_wheel',
                     # Software e-stop (supplement, not a safety function): brake on
                     # STATE_EMERGENCY_STOP or when sm_robot's /robot_state heartbeat
                     # (every 200 ms) is silent for state_timeout seconds.
                     'robot_state_topic': '/robot_state',
                     'state_timeout': 1.0,
                     'feedback_rate': 50.0,  # Hz
                     'hw_simulation': False,
                     'standstill_current': 0,
                     'motor_run_current': 800,
                     'standstill_delay_time': 300,
                     'power_down_time': 1000,
                     'stealth_threshold': 4000,
                     'coolstep_threshold': 6000,
                     'classic_threshold': 10000,
                     'high_velocity_chopper_mode': False,
                     # Let the wheel freewheel at standstill (standstill_current=0
                     # only takes effect with freewheel_mode=1 on the SilentStepper V2).
                     'freewheel_mode': 1}]
    )

    # Robot state machine + telemetry (sm_robot, nav_status, system_stats).
    # `driver_topics` is overridden from the package default
    # (/cmexa_base/<wheel>/state) because the cmexaiii stepper drivers above
    # publish their state on /cmexa_base/<wheel>/state. Without this override,
    # sm_robot would never see drivers and would force a 30s timeout
    # transition into Idle on every boot.
    sm_robot_node = Node(
        package='cmeresearch_robot_state',
        executable='sm_robot_node',
        name='sm_robot',
        output='screen',
        parameters=[{
            'driver_topics': [
                '/cmexa_base/front_left/state',
                '/cmexa_base/front_right/state',
                '/cmexa_base/rear_left/state',
                '/cmexa_base/rear_right/state',
            ],
            'init_timeout_sec': 30.0,
        }],
    )
    nav_status_node = Node(
        package='cmeresearch_robot_state',
        executable='nav_status_node',
        name='nav_status',
        output='screen',
    )
    system_stats_node = Node(
        package='cmeresearch_robot_state',
        executable='system_stats_node',
        name='system_stats',
        output='screen',
    )
    # Republishes the map->base_link TF as /robot_pose (PoseStamped) so the web
    # dashboard can show the robot's true map-frame pose. Works in mapping
    # (slam_toolbox) and localization (AMCL) modes.
    map_pose_node = Node(
        package='cmeresearch_robot_state',
        executable='map_pose_node',
        name='map_pose',
        output='screen',
    )

    # Dual laser merger
    laser_merger_node = Node(
        package='dual_laser_merger',
        executable='dual_laser_merger_node',
        name='dual_laser_merger',
        parameters=[{
            'laser_1_topic': '/scan_front_left',
            'laser_2_topic': '/scan_rear_right',
            'merged_scan_topic': '/scan_combined',
            'target_frame': 'base_link',
            'laser_1_x_offset': 0.0,
            'laser_1_y_offset': 0.0,
            'laser_1_yaw_offset': 0.0,
            'laser_2_x_offset': -0.04,
            'laser_2_y_offset': 0.0,
            'laser_2_yaw_offset': 0.0,
            'tolerance': 0.01,
            'queue_size': 5,
            'angle_increment': 0.008,  # ~0.46 deg; finer than native LD19 (~0.72 deg), ~785 beams
            'scan_time': 0.067,
            'range_min': 0.01,
            'range_max': 12.0,  # LD19 physical max (~12 m); beyond spec is noise
            'min_height': -1.0,
            'max_height': 1.0,
            'angle_min': -3.141592654,
            'angle_max': 3.141592654,
            'inf_epsilon': 1.0,
            'use_inf': True,
            'allowed_radius': 0.45,
            'enable_shadow_filter': True,
            'enable_average_filter': True,
        }],
        output='screen',
    )

    nodes = [
        control_node,
        robot_state_pub_node,
        robot_controller_spawner,
        delay_joint_state_broadcaster_after_robot_controller_spawner,
        joy_linux_node,
        joy2twist_node,
        mqtt_bridge_node,
        twist_mux_node,
        tinkerforge_driver_front_left_stepper,
        tinkerforge_driver_front_right_stepper,
        tinkerforge_driver_rear_left_stepper,
        tinkerforge_driver_rear_right_stepper,
        ldlidar_node_front_left,
        ldlidar_node_rear_right,
        laser_merger_node,
        tf_odom_relay,
        sm_robot_node,
        nav_status_node,
        system_stats_node,
        map_pose_node,
    ]

    return LaunchDescription(declared_arguments + nodes)
