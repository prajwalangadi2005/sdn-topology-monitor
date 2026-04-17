"""
test_scenarios.py – Automated test scenarios for Project #21

Run AFTER the network is up and the Ryu controller is running.
This script uses Mininet's Python API to trigger topology changes
programmatically, so you can observe and screenshot controller logs.

Usage (run in a 3rd terminal while controller + topology are running):
    sudo python3 test_scenarios.py
"""

from mininet.net import Mininet
from mininet.node import RemoteController, OVSKernelSwitch
from mininet.link import TCLink
from mininet.log import setLogLevel, info
import time
import subprocess


SEPARATOR = "=" * 60


def print_scenario(title):
    print(f"\n{SEPARATOR}")
    print(f"  SCENARIO: {title}")
    print(f"{SEPARATOR}\n")
    time.sleep(1)


def dump_flow_table(switch_name):
    """Print the OpenFlow flow table for a switch."""
    print(f"\n--- Flow table: {switch_name} ---")
    result = subprocess.run(
        ["ovs-ofctl", "-O", "OpenFlow13", "dump-flows", switch_name],
        capture_output=True, text=True
    )
    print(result.stdout or result.stderr)


def run_scenarios():
    setLogLevel("info")

    net = Mininet(
        controller=RemoteController,
        switch=OVSKernelSwitch,
        link=TCLink,
        autoSetMacs=True,
    )

    c0 = net.addController("c0", controller=RemoteController, ip="127.0.0.1", port=6633)
    s1 = net.addSwitch("s1", protocols="OpenFlow13")
    s2 = net.addSwitch("s2", protocols="OpenFlow13")
    s3 = net.addSwitch("s3", protocols="OpenFlow13")
    s4 = net.addSwitch("s4", protocols="OpenFlow13")

    h1 = net.addHost("h1", ip="10.0.0.1/24")
    h2 = net.addHost("h2", ip="10.0.0.2/24")
    h3 = net.addHost("h3", ip="10.0.0.3/24")
    h4 = net.addHost("h4", ip="10.0.0.4/24")

    net.addLink(h1, s1); net.addLink(h2, s2)
    net.addLink(h3, s3); net.addLink(h4, s4)
    net.addLink(s1, s2); net.addLink(s2, s4)
    net.addLink(s4, s3); net.addLink(s3, s1)

    net.start()
    time.sleep(3)

    # ──────────────────────────────────────────────────────────────────────────
    # SCENARIO 1 – Normal connectivity (baseline)
    # ──────────────────────────────────────────────────────────────────────────
    print_scenario("1 – Baseline Connectivity (all links UP)")
    info("Running pingAll to establish MAC table entries…\n")
    net.pingAll()
    time.sleep(2)
    dump_flow_table("s1")
    dump_flow_table("s2")

    # ──────────────────────────────────────────────────────────────────────────
    # SCENARIO 2 – Link failure simulation
    # ──────────────────────────────────────────────────────────────────────────
    print_scenario("2 – Link Failure: s1 <--> s2 goes DOWN")
    info("Bringing down link s1-s2 …\n")
    net.configLinkStatus("s1", "s2", "down")
    time.sleep(3)  # Give controller time to detect + log

    info("Testing connectivity after link failure:\n")
    result = net.ping([h1, h2])
    print(f"h1 → h2 ping loss after failure: {result}%")

    info("Pinging all hosts (traffic should re-route or fail):\n")
    net.pingAll()

    # ──────────────────────────────────────────────────────────────────────────
    # SCENARIO 3 – Link recovery
    # ──────────────────────────────────────────────────────────────────────────
    print_scenario("3 – Link Recovery: s1 <--> s2 comes BACK UP")
    info("Restoring link s1-s2 …\n")
    net.configLinkStatus("s1", "s2", "up")
    time.sleep(3)

    info("Testing connectivity after link recovery:\n")
    net.pingAll()
    dump_flow_table("s1")

    # ──────────────────────────────────────────────────────────────────────────
    # SCENARIO 4 – iperf throughput measurement
    # ──────────────────────────────────────────────────────────────────────────
    print_scenario("4 – Throughput Test: h1 <--> h3 via iperf (10 s)")
    info("Starting iperf server on h3 …\n")
    h3.cmd("iperf -s &")
    time.sleep(1)
    info("Running iperf client on h1 for 10 seconds …\n")
    result = h1.cmd("iperf -c 10.0.0.3 -t 10")
    print(result)
    h3.cmd("kill %iperf")

    # ──────────────────────────────────────────────────────────────────────────
    print_scenario("ALL SCENARIOS COMPLETE – check topology_changes.log")
    # ──────────────────────────────────────────────────────────────────────────

    net.stop()


if __name__ == "__main__":
    run_scenarios()
