# Copyright 2026 CME Research
# SPDX-License-Identifier: GPL-3.0-only
"""
CMEXA nav_localization bringup.

CMEXA and CMEXA III share drivers, controllers and parameters; only the robot
description differs (scanner positions, outer contour). This file runs
cmexaiii_nav_localization.launch.py with robot:=cmexa, which selects urdf/cmexa/ in
cmeresearch_description and config/cmexa/ here. Other arguments are passed on.
"""
import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource


def generate_launch_description():
    shared = os.path.join(
        get_package_share_directory('cmeresearch_bringup'), 'launch',
        'cmexaiii_nav_localization.launch.py')
    return LaunchDescription([
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(shared),
            launch_arguments={'robot': 'cmexa'}.items()),
    ])
