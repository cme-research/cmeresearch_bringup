# cmeresearch_bringup

Launch files and configuration for the CME Research AMRs on ROS 2 Jazzy, plus
the `map_manager` node (saving and loading SLAM maps).

The robots run this package inside the Docker images built by
[cmexa_install](https://github.com/cme-research/cmexa_install). Architecture,
development workflow, releases and robot operation are documented there in
`docs/`.

## Robots

| Robot | Drive | Launch files |
|---|---|---|
| CMEXA III (`cmexaiii`) | mecanum | `cmexaiii_hardware`, `cmexaiii_nav_mapping`, `cmexaiii_nav_localization` |
| CMEXA Mini (`cmexamini`) | diff drive | `cmexamini_hardware`, `cmexamini_nav_mapping`, `cmexamini_nav_localization` |
| CMEXA (`cmexa`, legacy) | mecanum | `cmexa_omni`, `cmexa_omni_navi_mapping` |

`<robot>_hardware.launch.py` runs in the hardware container (ros2_control,
stepper drivers, LiDAR, twist_mux, joystick, MQTT bridge, state machine).
`<robot>_nav_mapping.launch.py` / `<robot>_nav_localization.launch.py` run in
the nav container (Nav2, slam_toolbox, map_manager).

Not maintained:
- `cmexa_omni*` (CMEXA) reference a URDF and a controller file under old
  names; `test/test_bringup_config.py` lists them as known failures.
- `cmexaiii_omni_navi_mapping`, `cmexamini_diff` and `cmexa_omni*` start
  `mqtt_client`, which is not part of the workspace (the robots use `mqtt_bridge`).
- `unico_mini*` need `unico_*` packages that are not on GitHub; not installed.

## Layout

```
launch/            robot launch files (above)
driver/            reusable parts: teleop, joy2twist, twist_mux, dual_laser_merger
config/<robot>/    parameters per robot: controllers, twist_mux, joystick,
                   Nav2 (nav_params.yaml), slam_toolbox, mqtt_bridge topics
scripts/           map_manager.py
test/              static checks of launch files and configs, map_manager tests
docker/            older per-robot Dockerfiles (the release images are built in cmexa_install)
install/           host setup helpers (udev rules, Docker install, restart service)
```

## Build and test

```bash
cd ~/git/ros2_ws
colcon build --packages-select cmeresearch_bringup
colcon test --packages-select cmeresearch_bringup --ctest-args -LE linter --pytest-args -m "not linter"
# or quickly, without building:
cd src/cmeresearch_bringup && python3 -m pytest -q test
```

`test/test_bringup_config.py` checks that every launch file and config is
consistent (referenced files exist and are installed, controller names match,
mqtt_bridge `n_bridges`, ...). Known problems are marked `xfail`.

## License

GPL-3.0-only, see [LICENSE](LICENSE).
