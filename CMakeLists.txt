cmake_minimum_required(VERSION 3.8)
project(cmeresearch_bringup)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
    add_compile_options(-Wall -Wextra -Wpedantic)
endif()

# find dependencies
find_package(ament_cmake REQUIRED)
# uncomment the following section in order to fill in
# further dependencies manually.

if(BUILD_TESTING)
    find_package(ament_lint_auto REQUIRED)
    # the following line skips the linter which checks for copyrights
    # comment the line when a copyright and license is added to all source files
    set(ament_cmake_copyright_FOUND TRUE)
    # the following line skips cpplint (only works in a git repo)
    # comment the line when this package is in a git repo and when
    # a copyright and license is added to all source files
    set(ament_cmake_cpplint_FOUND TRUE)
    ament_lint_auto_find_test_dependencies()

    # Static consistency checks of launch files and configs (no other packages needed).
    find_package(ament_cmake_pytest REQUIRED)
    ament_add_pytest_test(test_bringup_config test/test_bringup_config.py TIMEOUT 120)
    ament_add_pytest_test(test_map_manager test/test_map_manager.py TIMEOUT 60)
endif()

## Mark other files for installation (e.g. launch and bag files, etc.)


install(FILES
 config/cmexa/joy.yaml
 config/cmexa/cmexa_base_mecanum_controllers.yaml
 config/cmexa/pdp.config.yaml
 config/cmexa/mqtt_bridge_params.yaml
 config/cmexa/mqtt_client_params.yaml
 config/cmexa/xbox.config.yaml
 config/cmexa/joy2twist_ugv.yaml
 config/cmexa/twist_mux_topics.yaml
 config/cmexa/twist_mux_locks.yaml
 config/cmexa/nav_params.yaml
 DESTINATION share/${PROJECT_NAME}/config/cmexa/
)

install(FILES
 config/cmexamini/joy.yaml
 config/cmexamini/cmexamini_base_diff_controllers.yaml
 config/cmexamini/diffbot_controllers.yaml
 config/cmexamini/mqtt_bridge_params.yaml
 config/cmexamini/nav_params.yaml
 config/cmexamini/slam_params.yaml
 config/cmexamini/slam_params_localization.yaml
 config/cmexamini/joy2twist_ugv.yaml
 config/cmexamini/twist_mux_topics.yaml
 config/cmexamini/twist_mux_locks.yaml
 DESTINATION share/${PROJECT_NAME}/config/cmexamini/
)


install(FILES
 config/cmexaiii/joy.yaml
 config/cmexaiii/base_mecanum_controllers.yaml
 config/cmexaiii/pdp.config.yaml
 config/cmexaiii/mqtt_bridge_params.yaml
 config/cmexaiii/mqtt_client_params.yaml
 config/cmexaiii/slam_params.yaml
 config/cmexaiii/slam_params_localization.yaml
 config/cmexaiii/xbox.config.yaml
 config/cmexaiii/joy2twist_ugv.yaml
 config/cmexaiii/twist_mux_topics.yaml
 config/cmexaiii/twist_mux_locks.yaml
 config/cmexaiii/nav_params.yaml
 DESTINATION share/${PROJECT_NAME}/config/cmexaiii/
)


install(FILES
 driver/teleop.launch.py
 driver/twist_mux.launch.py
 DESTINATION share/${PROJECT_NAME}/driver
)

install(FILES
 launch/cmexa_omni.launch.py
 launch/cmexamini_diff.launch.py
 launch/cmexamini_hardware.launch.py
 launch/cmexamini_nav_mapping.launch.py
 launch/cmexamini_nav_localization.launch.py
 launch/cmexa_omni_navi_mapping.launch.py
 launch/cmexaiii_omni_navi_mapping.launch.py
 launch/cmexaiii_hardware.launch.py
 launch/cmexaiii_nav_mapping.launch.py
 launch/cmexaiii_nav_localization.launch.py

 DESTINATION share/${PROJECT_NAME}/launch
)

install(FILES
    driver/teleop_twist_joy.launch.py
    driver/joy2twist.launch.py
    driver/teleop_xinput.launch.py
    driver/dual_laser_merger.launch.py
    DESTINATION share/${PROJECT_NAME}/launch
)

install(PROGRAMS
    scripts/map_manager.py
    DESTINATION lib/${PROJECT_NAME}
)

#ROS2
install(FILES
    config/unicomini/ros2/joy.yaml
    config/unicomini/ros2/pdp.config.yaml
    config/unicomini/ros2/unico_base_controllers.yaml
    DESTINATION share/${PROJECT_NAME}/config/unicomini/
)

ament_package()
