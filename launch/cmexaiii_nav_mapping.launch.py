# Copyright 2026 CME Research
# SPDX-License-Identifier: GPL-3.0-only
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.actions import IncludeLaunchDescription
from launch.actions import TimerAction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import EnvironmentVariable
from launch.substitutions import LaunchConfiguration
from launch.substitutions import PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():
    declared_arguments = []
    declared_arguments.append(
        DeclareLaunchArgument(
            'rosbridge_port', default_value='9090',
            description='WebSocket port of rosbridge (live map in the webapp)'))

    declared_arguments.append(
        DeclareLaunchArgument(
            'robot',
            default_value=EnvironmentVariable('ROBOT', default_value='cmexaiii'),
            description='Name of the robot: selects config/<robot>/. '
                        'cmexa and cmexaiii share this launch file.'))
    robot = LaunchConfiguration('robot')

    declared_arguments.append(
        DeclareLaunchArgument(
            'use_sim_time',
            default_value='False',
            description='Use simulation time'),
    )

    declared_arguments.append(
        DeclareLaunchArgument(
            'nav_config_filepath',
            default_value=PathJoinSubstitution(
                [FindPackageShare('cmeresearch_bringup'), 'config', robot, 'nav_params.yaml']),
            description='Path to nav2 params file',
        )
    )

    declared_arguments.append(
        DeclareLaunchArgument(
            'slam_config_filepath',
            default_value=PathJoinSubstitution(
                [FindPackageShare('cmeresearch_bringup'), 'config', robot, 'slam_params.yaml']),
            description='Path to slam_toolbox config file',
        )
    )

    declared_arguments.append(
        DeclareLaunchArgument(
            'maps_dir', default_value='/maps', description='Folder with the saved maps'))

    nav_config_filepath = LaunchConfiguration('nav_config_filepath')
    maps_dir = LaunchConfiguration('maps_dir')
    use_sim_time = LaunchConfiguration('use_sim_time')
    slam_config_filepath = LaunchConfiguration('slam_config_filepath')

    nav2_launch_file_dir = os.path.join(get_package_share_directory('nav2_bringup'), 'launch')

    nav2_bringup = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([nav2_launch_file_dir, '/bringup_launch.py']),
        launch_arguments={
            'use_namespace': 'False',
            # slam_toolbox alone provides /map and map->odom, in both modes. Without
            # this, Nav2 also starts AMCL and a map_server: a second localizer
            # and a second, different /map.
            'use_localization': 'False',
            'use_sim_time': use_sim_time,
            'params_file': nav_config_filepath,
        }.items(),
    )

    slam_toolbox_launch_dir = os.path.join(get_package_share_directory('slam_toolbox'), 'launch')

    slam_toolbox = IncludeLaunchDescription(
        PythonLaunchDescriptionSource([slam_toolbox_launch_dir, '/online_async_launch.py']),
        launch_arguments={
            'use_sim_time': use_sim_time,
            'slam_params_file': slam_config_filepath,
        }.items(),
    )

    # Delay slam_toolbox startup to allow laser merger to stabilise
    delayed_slam = TimerAction(period=10.0, actions=[slam_toolbox])

    # rosbridge WebSocket server for the web dashboard's live SLAM viewer.
    # Locked down: topics_glob allows a read-only /map subscription only, and
    # services_glob is empty, so a web client can view the map but cannot
    # publish commands (e.g. cmd_vel) or call any service.
    rosbridge_websocket = Node(
        package='rosbridge_server',
        executable='rosbridge_websocket',
        name='rosbridge_websocket',
        output='screen',
        parameters=[{
            'port': ParameterValue(LaunchConfiguration('rosbridge_port'), value_type=int),
            'topics_glob': '[/map]',
            'services_glob': '[]',
            'params_glob': '[]',
        }],
    )

    # Saves maps for the webapp and reports which map is in use.
    map_manager = Node(
        package='cmeresearch_bringup',
        executable='map_manager.py',
        name='map_manager',
        output='screen',
        respawn=True,
        respawn_delay=2.0,
        parameters=[{
            'mode': 'mapping',
            'maps_dir': maps_dir,
        }],
    )

    return LaunchDescription(
        declared_arguments + [nav2_bringup, delayed_slam, rosbridge_websocket, map_manager])
