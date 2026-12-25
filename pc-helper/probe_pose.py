"""Step 1 check: print what VRChat's camera sends over OSC.

Run this with VRChat open, open the in-game camera, and move it around.
Copy the /usercamera/Pose lines you see and send them back.

    python probe_pose.py            # just listen
    python probe_pose.py --nudge    # also move the camera up 0.5 m once
"""

import argparse
import threading
import time

from pythonosc import dispatcher, osc_server, udp_client

ap = argparse.ArgumentParser()
ap.add_argument("--listen-port", type=int, default=9001)
ap.add_argument("--vrc-port", type=int, default=9000)
ap.add_argument("--nudge", action="store_true", help="Send the last pose back with Y raised by 0.5")
args = ap.parse_args()

last_pose: list = []


def on_msg(address, *values):
    global last_pose
    if address == "/usercamera/Pose":
        last_pose = list(values)
        kinds = ",".join(type(v).__name__ for v in values)
        print(f"{address}  count={len(values)} types=[{kinds}]  values={[round(v, 3) for v in values]}")
    else:
        print(f"{address}  {values}")


d = dispatcher.Dispatcher()
d.map("/usercamera/*", on_msg)
server = osc_server.ThreadingOSCUDPServer(("127.0.0.1", args.listen_port), d)
threading.Thread(target=server.serve_forever, daemon=True).start()
print(f"Listening on 127.0.0.1:{args.listen_port}. Open the VRChat camera and move it. Ctrl+C to stop.")

if args.nudge:
    client = udp_client.SimpleUDPClient("127.0.0.1", args.vrc_port)
    print("Waiting for a Pose message before nudging...")
    while not last_pose:
        time.sleep(0.1)
    nudged = list(last_pose)
    nudged[1] = float(nudged[1]) + 0.5
    client.send_message("/usercamera/Pose", nudged)
    print(f"Sent nudged pose: {nudged}")

try:
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    pass
