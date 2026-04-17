"""
custom_topology.py – Mininet topology for Project #21

Topology Layout:
                  h1      h2
                   \      /
                    s1---s2
                    |     |
                    s3---s4
                   /      \
                  h3      h4

  4 switches (s1–s4) in a ring-mesh + 4 hosts (h1–h4)

Run (requires two terminals):
  Terminal 1:  ryu-manager topology_change_detector.py --observe-links
  Terminal 2:  sudo python3 custom_topology.py
"""

from mininet.net import Mininet
from mininet.node import RemoteController, OVSKernelSwitch
from mininet.cli import CLI
from mininet.log import setLogLevel, info
from mininet.link import TCLink
import time


def build_topology():
    """Create and return a Mininet instance with the defined topology."""
    net = Mininet(
        controller=RemoteController,
        switch=OVSKernelSwitch,
        link=TCLink,
        autoSetMacs=True,
    )

    info("*** Adding remote controller (Ryu on 127.0.0.1:6633)\n")
    c0 = net.addController(
        "c0",
        controller=RemoteController,
        ip="127.0.0.1",
        port=6633,
    )

    info("*** Adding switches\n")
    s1 = net.addSwitch("s1", protocols="OpenFlow13")
    s2 = net.addSwitch("s2", protocols="OpenFlow13")
    s3 = net.addSwitch("s3", protocols="OpenFlow13")
    s4 = net.addSwitch("s4", protocols="OpenFlow13")

    info("*** Adding hosts\n")
    h1 = net.addHost("h1", ip="10.0.0.1/24")
    h2 = net.addHost("h2", ip="10.0.0.2/24")
    h3 = net.addHost("h3", ip="10.0.0.3/24")
    h4 = net.addHost("h4", ip="10.0.0.4/24")

    info("*** Adding host-switch links\n")
    net.addLink(h1, s1, bw=10)
    net.addLink(h2, s2, bw=10)
    net.addLink(h3, s3, bw=10)
    net.addLink(h4, s4, bw=10)

    info("*** Adding switch-switch links (ring topology)\n")
    net.addLink(s1, s2, bw=100)
    net.addLink(s2, s4, bw=100)
    net.addLink(s4, s3, bw=100)
    net.addLink(s3, s1, bw=100)

    return net, c0


def run():
    setLogLevel("info")
    net, c0 = build_topology()

    info("\n*** Starting network\n")
    net.start()

    info("\n*** Waiting 3 s for topology discovery…\n")
    time.sleep(3)

    info("\n*** Running connectivity test (pingAll)\n")
    net.pingAll()

    info("\n*** Dropping into Mininet CLI\n")
    info("    Useful commands:\n")
    info("      pingall                 – test full connectivity\n")
    info("      iperf h1 h4             – throughput test\n")
    info("      link s1 s2 down         – simulate link failure\n")
    info("      link s1 s2 up           – restore link\n")
    info("      sh ovs-ofctl dump-flows s1  – view flow table on s1\n")
    info("      exit                    – stop the network\n")

    CLI(net)

    info("\n*** Stopping network\n")
    net.stop()


if __name__ == "__main__":
    run()
