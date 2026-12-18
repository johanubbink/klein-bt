# klein

Live visualization of BehaviorTree.CPP v4 behavior trees in your browser, for
ROS 2 / Nav2 robots or plain C++. Watch which nodes run, succeed and fail,
read the blackboard as it changes, and rewind or replay what happened: a
lightweight alternative to Groot2's monitor.
[See a demo](https://johanubbink.github.io/klein-bt/) in your browser: klein playing a
recorded session of its mock robot barista, no install.

![klein watching the barista mock live: the Tree view, the Blackboard on the left and the tree's statuses changing as it brews, then a click on the rail switches to the Timeline view, with the Log, the tree map, and each node's and key's activity scrolling by](https://raw.githubusercontent.com/johanubbink/klein-bt/main/assets/klein-demo.gif)

- **Live tree:** every node's status as the robot ticks; big trees fold.
- **Blackboard:** every subtree's values, which node writes and reads each key.
- **Record and rewind:** the last 10 minutes kept; step to the previous
  failure, scrub, play back.
- **Timeline and Log:** each node's running time and each key's value over
  time, and every transition in order.
- **Search** for any node or key; **Save** a recording as `.btlog` files
  Groot2 opens, and open them again in klein.

## Install

```bash
uv tool install klein-bt    # or: pipx install klein-bt
```

## Run

```bash
klein-bt                                          # robot on 127.0.0.1:1667
klein-bt --robot-host 10.0.0.5 --robot-port 1667  # robot elsewhere
klein-bt --open-log run.btlog                     # a saved recording
```

klein opens the dashboard at `http://localhost:8080` and waits for the robot.
`klein-bt --help` lists every flag; [docs/usage.md](https://github.com/johanubbink/klein-bt/blob/main/docs/usage.md)
explains the dashboard.

## Set up your robot

klein speaks the Groot2 protocol: if Groot2 can connect to your robot, klein
can too. In C++, add a publisher after creating the tree:

```cpp
#include "behaviortree_cpp/loggers/groot2_publisher.h"

BT::Groot2Publisher publisher(tree, 1667);   // also uses 1668
```

**ROS 2 / Nav2:** set `enable_groot_monitoring: true` on a `bt_navigator`
navigator and point klein at its `groot_server_port` (1667 for
NavigateToPose, 1669 for NavigateThroughPoses in Nav2's default params).

## Try it without a robot

```bash
klein-bt-mock --port 1777        # a 76-node robot barista
klein-bt --robot-port 1777       # in another terminal
```

## Docs

[Usage](https://github.com/johanubbink/klein-bt/blob/main/docs/usage.md) ·
[Blackboards](https://github.com/johanubbink/klein-bt/blob/main/docs/blackboards.md) ·
[Architecture](https://github.com/johanubbink/klein-bt/blob/main/docs/architecture.md) ·
[Protocol](https://github.com/johanubbink/klein-bt/blob/main/docs/protocol.md) ·
[Testing](https://github.com/johanubbink/klein-bt/blob/main/docs/testing.md)

## License

MIT, see [LICENSE](https://github.com/johanubbink/klein-bt/blob/main/LICENSE).
Bundles [D3.js](https://d3js.org) v7 (ISC), served locally so it works
offline.

klein is independent of, and not endorsed by, the BehaviorTree.CPP and
Groot2 projects; it talks to robots over the open-source Groot2 publisher
protocol and contains no code from either.
