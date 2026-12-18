# Copyright 2026 CME Research
# SPDX-License-Identifier: GPL-3.0-only
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.actions import IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch.substitutions import PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():
    joy2twist_cfg_path = PathJoinSubstitution(
        [FindPackageShare('cmeresearch_bringup'), 'config/cmexa/', 'joy2twist_ugv.yaml']
    )

    joy2twist_params_file_argument = DeclareLaunchArgument(
        'joy2twist_params_file',
        default_value=joy2twist_cfg_path,
        description='ROS2 parameters file to use with joy2twist node',
    )

    joy2twist_launch = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            [
                PathJoinSubstitution(
                    [FindPackageShare('joy2twist'), 'launch', 'joy2twist.launch.py']
                )
            ]
        ),
        launch_arguments={
            'joy2twist_params_file': LaunchConfiguration('joy2twist_params_file'),
        }.items(),
    )

    joy_linux_node = Node(
        package='joy_linux',
        executable='joy_linux_node',
        emulate_tty='true',
        remappings=[('/diagnostics', 'diagnostics')],
    )

    actions = [
        joy2twist_params_file_argument,
        joy2twist_launch,
        joy_linux_node,
    ]

    return LaunchDescription(actions)
