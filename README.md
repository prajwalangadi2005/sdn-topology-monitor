# Project #21 – Topology Change Detector

> **SDN Mininet Simulation | Orange Problem**  
> Detects changes in network topology dynamically — monitors switch/link events, updates a topology map, displays changes in real-time, and logs all updates.

---

## Problem Statement

In Software-Defined Networks (SDN), the controller has a global view of the network. When topology changes occur (switches joining/leaving, links going up/down, ports being added/removed), the controller must detect them instantly and update its view. This project implements a **Topology Change Detector** using:

- **Ryu** as the SDN controller
- **OpenFlow 1.3** for switch-controller communication
- **Mininet** for network emulation
- A **ring topology** of 4 switches and 4 hosts

---

## Topology

```
      h1      h2
       \      /
        s1---s2
        |     |
        s3---s4
       /      \
      h3      h4
```

| Node | IP / Role |
|------|-----------|
| h1 | 10.0.0.1 |
| h2 | 10.0.0.2 |
| h3 | 10.0.0.3 |
| h4 | 10.0.0.4 |
| s1–s4 | OVS switches (OpenFlow 1.3) |

---

## Features

| Feature | Description |
|---------|-------------|
| Switch monitoring | Logs switch join / leave events |
| Port monitoring | Logs port add / delete / modify with state (UP/DOWN) |
| Link monitoring | Logs link added / deleted between switches |
| MAC learning | Installs unicast flow rules to avoid flooding |
| Topology snapshot | Prints current topology map after every change |
| Structured logging | All events written to `topology_changes.log` + `topology_events.json` |

---

## Prerequisites

```bash
# Ubuntu 20.04 / 22.04 recommended
sudo apt update
sudo apt install -y mininet openvswitch-switch python3-pip wireshark iperf

pip3 install ryu eventlet==0.30.2
```

---

## Setup & Execution

### Step 1 – Clone the repository

```bash
git clone https://github.com/<your-username>/sdn-topology-change-detector.git
cd sdn-topology-change-detector
```

### Step 2 – Start the Ryu controller (Terminal 1)

```bash
ryu-manager topology_change_detector.py --observe-links
```

You should see:
```
Topology Change Detector – STARTED
Log file: /path/to/topology_changes.log
```

### Step 3 – Start the Mininet topology (Terminal 2)

```bash
sudo python3 custom_topology.py
```

This starts the network and drops into the Mininet CLI.

### Step 4 – Run test scenarios (choose one)

**Option A – Interactive via Mininet CLI:**

```bash
mininet> pingall               # Baseline connectivity
mininet> link s1 s2 down       # Simulate link failure
mininet> link s1 s2 up         # Restore link
mininet> iperf h1 h4           # Throughput test
mininet> sh ovs-ofctl dump-flows s1   # View flow table
```

**Option B – Automated scenarios (Terminal 3):**

```bash
sudo python3 test_scenarios.py
```

---

## Expected Output

### Controller terminal (on switch join)
```
[EVENT #1] SWITCH_JOINED
    dpid                 : 1
    port_count           : 3
    ports                : [1, 2, 3]
============================
  CURRENT TOPOLOGY SNAPSHOT
  Switches  : 1
    SW dpid=1      ports=[1, 2, 3]
  Links     : 0
============================
```

### Controller terminal (on link failure `link s1 s2 down`)
```
[EVENT #9] PORT_MODIFIED
    dpid                 : 1
    port_no              : 2
    port_name            : s1-eth2
    port_state           : DOWN
    hw_addr              : aa:bb:cc:dd:ee:01
```

### Flow table after learning (on s1)
```
cookie=0x0, table=0, priority=1,in_port=1,dl_src=00:00:00:00:00:01,dl_dst=00:00:00:00:00:03 actions=output:2
cookie=0x0, table=0, priority=0 actions=CONTROLLER:65535
```

---

## Test Scenarios

### Scenario 1 – Baseline Connectivity (Normal)
- All links up → `pingall` succeeds 0% packet loss
- Flow rules installed on each switch after first ping

### Scenario 2 – Link Failure
- `link s1 s2 down` → port status event detected
- Controller logs `PORT_MODIFIED` (state=DOWN) and `LINK_DELETED`
- Traffic re-routes or fails depending on path availability

---

## Proof of Execution

Screenshots and logs to be added here after lab execution:

- [ ] `pingall` output (0% packet loss baseline)
- [ ] Ryu controller console showing topology events
- [ ] `ovs-ofctl dump-flows` showing installed rules
- [ ] Link failure and recovery log entries
- [ ] `iperf` throughput result
- [ ] Wireshark LLDP/OpenFlow capture (optional)

---

## Files

| File | Description |
|------|-------------|
| `topology_change_detector.py` | Ryu controller – detects & logs topology changes |
| `custom_topology.py` | Mininet topology – 4 switches, 4 hosts, ring layout |
| `test_scenarios.py` | Automated test runner for both scenarios |
| `topology_changes.log` | Human-readable event log (generated at runtime) |
| `topology_events.json` | Machine-readable JSON event log (generated at runtime) |

---

## References

1. Ryu SDN Framework Documentation – https://ryu.readthedocs.io/
2. Mininet Documentation – http://mininet.org/
3. OpenFlow 1.3 Specification – https://opennetworking.org/wp-content/uploads/2014/10/openflow-spec-v1.3.0.pdf
4. Open vSwitch Documentation – https://docs.openvswitch.org/
5. SDN: Software Defined Networks – Nadeau & Gray, O'Reilly 2013
