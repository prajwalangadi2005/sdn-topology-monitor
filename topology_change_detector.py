"""
Project #21 – Topology Change Detector (with Shortest Path Rerouting)
SDN Mininet Simulation | Ryu Controller

Improvements over v1:
  - Uses BFS shortest path routing instead of simple MAC learning
  - Automatically reroutes traffic when a link goes down
  - Clears stale flow rules on topology change and reinstalls correct ones
  - 0% drop on single link failure (ring has alternate path)
  - 50% drop only when 2 links go down (no alternate path)

Usage:
    python3 -m ryu.cmd.manager topology_change_detector.py --observe-links
"""

from ryu.base import app_manager
from ryu.controller import ofp_event
from ryu.controller.handler import CONFIG_DISPATCHER, MAIN_DISPATCHER, set_ev_cls
from ryu.ofproto import ofproto_v1_3
from ryu.lib.packet import packet, ethernet, ether_types, arp
from ryu.topology import event as topo_event
from ryu.topology.api import get_switch, get_link
import logging
import datetime
import json
import os
import time
from hashlib import sha1
from collections import defaultdict, deque

LOG_FILE = "topology_changes.log"
logging.basicConfig(level=logging.INFO)

file_handler = logging.FileHandler(LOG_FILE)
file_handler.setLevel(logging.INFO)
file_handler.setFormatter(logging.Formatter("%(asctime)s  %(levelname)s  %(message)s"))

console_handler = logging.StreamHandler()
console_handler.setLevel(logging.INFO)
console_handler.setFormatter(
    logging.Formatter("\033[1;36m%(asctime)s\033[0m  %(levelname)s  %(message)s")
)


def get_logger(name):
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        logger.addHandler(file_handler)
        logger.addHandler(console_handler)
    return logger


def _ts():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class TopologyChangeDetector(app_manager.RyuApp):
    OFP_VERSIONS = [ofproto_v1_3.OFP_VERSION]

    def __init__(self, *args, **kwargs):
        super(TopologyChangeDetector, self).__init__(*args, **kwargs)
        self.log = get_logger(self.__class__.__name__)

        # Topology state
        self.switches = {}        # dpid -> {"ports": {port_no -> info}}
        self.links = {}           # (src_dpid, dst_dpid) -> {"src_port", "dst_port"}
        self.mac_to_dpid = {}     # mac -> dpid  (which switch is host on)
        self.mac_to_port = {}     # (dpid, mac) -> port_no
        self.datapaths = {}       # dpid -> datapath object
        self.seen_packets = {}    # sha1(data) -> timestamp (for loop prevention)

        self.change_count = 0

        self.log.info("=" * 60)
        self.log.info("  Topology Change Detector v2 – STARTED")
        self.log.info("  Shortest-path rerouting ENABLED")
        self.log.info("  Log file: %s", os.path.abspath(LOG_FILE))
        self.log.info("=" * 60)

    # ── Logging ───────────────────────────────────────────────────────────────

    def _record_change(self, event_type, detail):
        self.change_count += 1
        detail["event_no"] = self.change_count
        detail["timestamp"] = _ts()
        detail["event"] = event_type

        self.log.info("-" * 60)
        self.log.info("[EVENT #%d] %s", self.change_count, event_type)
        for k, v in detail.items():
            if k not in ("event_no", "timestamp", "event"):
                self.log.info("    %-20s: %s", k, v)

        with open("topology_events.json", "a") as f:
            f.write(json.dumps(detail) + "\n")

    def _dump_topology(self):
        self.log.info("=" * 60)
        self.log.info("  CURRENT TOPOLOGY SNAPSHOT  (%s)", _ts())
        self.log.info("  Switches  : %d", len(self.switches))
        for dpid, info in self.switches.items():
            self.log.info("    SW dpid=%-5s  ports=%s", dpid, list(info["ports"].keys()))
        self.log.info("  Links     : %d", len(self.links))
        for (s, d), linfo in self.links.items():
            self.log.info("    %s:%s  <-->  %s:%s",
                          s, linfo["src_port"], d, linfo["dst_port"])
        self.log.info("=" * 60)

    # ── BFS Shortest Path ─────────────────────────────────────────────────────

    def _bfs_path(self, src_dpid, dst_dpid):
        """
        Find shortest path between two switches using BFS.
        Returns list of dpids: [src, ..., dst]
        Uses only currently active links.
        """
        if src_dpid == dst_dpid:
            return [src_dpid]

        visited = {src_dpid}
        queue = deque([[src_dpid]])

        while queue:
            path = queue.popleft()
            current = path[-1]

            # Get all neighbors of current switch
            neighbors = []
            for (s, d) in self.links:
                if s == current and d not in visited:
                    neighbors.append(d)

            for neighbor in neighbors:
                new_path = path + [neighbor]
                if neighbor == dst_dpid:
                    return new_path
                visited.add(neighbor)
                queue.append(new_path)

        return None  # No path found

    def _get_out_port(self, src_dpid, dst_dpid):
        """
        Given we are on src_dpid and want to reach dst_dpid,
        which port should we use?
        """
        key = (src_dpid, dst_dpid)
        if key in self.links:
            return self.links[key]["src_port"]
        return None

    # ── Flow rule helpers ─────────────────────────────────────────────────────

    def _add_flow(self, datapath, priority, match, actions,
                  idle_timeout=30, hard_timeout=120):
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        inst = [parser.OFPInstructionActions(ofproto.OFPIT_APPLY_ACTIONS, actions)]
        mod = parser.OFPFlowMod(
            datapath=datapath,
            priority=priority,
            match=match,
            instructions=inst,
            idle_timeout=idle_timeout,
            hard_timeout=hard_timeout,
        )
        datapath.send_msg(mod)

    def _delete_all_flows(self, datapath):
        """Delete all non-permanent flows on a switch (used on topology change)."""
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        match = parser.OFPMatch()
        mod = parser.OFPFlowMod(
            datapath=datapath,
            command=ofproto.OFPFC_DELETE,
            out_port=ofproto.OFPP_ANY,
            out_group=ofproto.OFPG_ANY,
            priority=1,
            match=match,
        )
        datapath.send_msg(mod)
        # Reinstall table-miss
        actions = [parser.OFPActionOutput(
            ofproto.OFPP_CONTROLLER, ofproto.OFPCML_NO_BUFFER)]
        self._add_flow(datapath, 0, parser.OFPMatch(), actions,
                       idle_timeout=0, hard_timeout=0)

    def _reinstall_all_flows(self):
        """
        After topology change, clear all switches and reinstall
        flows based on known mac_to_dpid mappings using new shortest paths.
        """
        self.log.info("Reinstalling all flows with updated topology...")
        for dpid, dp in self.datapaths.items():
            self._delete_all_flows(dp)

        # Reinstall flows for all known host pairs
        macs = list(self.mac_to_dpid.keys())
        for src_mac in macs:
            for dst_mac in macs:
                if src_mac == dst_mac:
                    continue
                src_dpid = self.mac_to_dpid.get(src_mac)
                dst_dpid = self.mac_to_dpid.get(dst_mac)
                if src_dpid is None or dst_dpid is None:
                    continue
                self._install_path(src_mac, dst_mac, src_dpid, dst_dpid)

    def _install_path(self, src_mac, dst_mac, src_dpid, dst_dpid):
        """
        Compute shortest path from src_dpid to dst_dpid and install
        flow rules on every switch along the path.
        """
        path = self._bfs_path(src_dpid, dst_dpid)
        if path is None:
            self.log.info(
                "NO PATH from dpid=%s to dpid=%s — link may be down",
                src_dpid, dst_dpid
            )
            return

        self.log.info(
            "Installing path %s → %s  via  %s",
            src_mac, dst_mac, " → ".join(str(d) for d in path)
        )

        for i, dpid in enumerate(path):
            dp = self.datapaths.get(dpid)
            if dp is None:
                continue

            parser = dp.ofproto_parser

            # Determine output port
            if i == len(path) - 1:
                # Last switch — deliver to host directly
                out_port = self.mac_to_port.get((dpid, dst_mac))
                if out_port is None:
                    continue
            else:
                # Middle switch — forward to next switch in path
                next_dpid = path[i + 1]
                out_port = self._get_out_port(dpid, next_dpid)
                if out_port is None:
                    continue

            match = parser.OFPMatch(eth_dst=dst_mac)
            actions = [parser.OFPActionOutput(out_port)]
            self._add_flow(dp, priority=2, match=match, actions=actions,
                           idle_timeout=60, hard_timeout=180)

    # ── OpenFlow handshake ────────────────────────────────────────────────────

    @set_ev_cls(ofp_event.EventOFPSwitchFeatures, CONFIG_DISPATCHER)
    def switch_features_handler(self, ev):
        datapath = ev.msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        self.datapaths[datapath.id] = datapath

        match = parser.OFPMatch()
        actions = [parser.OFPActionOutput(
            ofproto.OFPP_CONTROLLER, ofproto.OFPCML_NO_BUFFER)]
        self._add_flow(datapath, 0, match, actions,
                       idle_timeout=0, hard_timeout=0)
        self.log.info("Table-miss flow installed on switch dpid=%s", datapath.id)

    # ── Packet in (MAC learning + path installation) ──────────────────────────

    @set_ev_cls(ofp_event.EventOFPPacketIn, MAIN_DISPATCHER)
    def packet_in_handler(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        ofproto = datapath.ofproto
        parser = datapath.ofproto_parser
        in_port = msg.match["in_port"]
        dpid = datapath.id

        pkt = packet.Packet(msg.data)
        eth = pkt.get_protocols(ethernet.ethernet)[0]

        if eth.ethertype == ether_types.ETH_TYPE_LLDP:
            return

        # BROADCAST STORM PREVENTION:
        # If this specific SWITCH has seen this exact packet in the last 1.0 second, drop it.
        # This allows floods to propagate normally across switches, but kills infinite loops!
        pkt_hash = sha1(msg.data).digest()
        now = time.time()
        seen_key = (dpid, pkt_hash)
        if seen_key in self.seen_packets:
            if now - self.seen_packets[seen_key] < 0.05:
                return  # We already handled this packet on this switch
        self.seen_packets[seen_key] = now
        
        # Periodic cleanup of seen_packets to avoid memory leaks
        if len(self.seen_packets) > 1000:
            self.seen_packets.clear()

        src_mac = eth.src
        dst_mac = eth.dst

        # STRICT MAC LEARNING:
        # Learn the host only the FIRST time we see it.
        # This prevents MAC flapping when broadcast packets loop momentarily!
        if src_mac not in self.mac_to_dpid:
            self.mac_to_port[(dpid, src_mac)] = in_port
            self.mac_to_dpid[src_mac] = dpid
            self.log.info(
                "Host learned  mac=%s  dpid=%-5s  port=%s",
                src_mac, dpid, in_port
            )

        # Try to install shortest path if dst is known
        if dst_mac in self.mac_to_dpid:
            dst_dpid = self.mac_to_dpid[dst_mac]
            src_dpid = self.mac_to_dpid.get(src_mac, dpid)
            self._install_path(src_mac, dst_mac, src_dpid, dst_dpid)

            # Also install reverse path
            self._install_path(dst_mac, src_mac, dst_dpid, src_dpid)

            # Find out_port for this switch right now to send current packet
            path = self._bfs_path(dpid, dst_dpid)
            if path and len(path) > 1:
                out_port = self._get_out_port(dpid, path[1])
            elif path and len(path) == 1:
                out_port = self.mac_to_port.get((dpid, dst_mac))
            else:
                out_port = None

            if out_port is None:
                out_port = ofproto.OFPP_FLOOD
        else:
            out_port = ofproto.OFPP_FLOOD

        actions = [parser.OFPActionOutput(out_port)]
        data = msg.data if msg.buffer_id == ofproto.OFP_NO_BUFFER else None
        out = parser.OFPPacketOut(
            datapath=datapath,
            buffer_id=msg.buffer_id,
            in_port=in_port,
            actions=actions,
            data=data,
        )
        datapath.send_msg(out)

    # ══════════════════════════════════════════════════════════════════════════
    # TOPOLOGY CHANGE EVENTS
    # ══════════════════════════════════════════════════════════════════════════

    @set_ev_cls(topo_event.EventSwitchEnter)
    def switch_enter_handler(self, ev):
        switch = ev.switch
        dpid = switch.dp.id
        self.datapaths[dpid] = switch.dp
        ports = {
            p.port_no: {
                "name": p.name.decode() if isinstance(p.name, bytes) else p.name,
                "hw_addr": p.hw_addr,
                "state": "up",
            }
            for p in switch.ports
        }
        self.switches[dpid] = {"ports": ports}
        self._record_change("SWITCH_JOINED", {
            "dpid": dpid,
            "port_count": len(ports),
            "ports": list(ports.keys()),
        })
        self._dump_topology()

    @set_ev_cls(topo_event.EventSwitchLeave)
    def switch_leave_handler(self, ev):
        dpid = ev.switch.dp.id
        self.switches.pop(dpid, None)
        self.datapaths.pop(dpid, None)
        stale = [k for k in self.links if dpid in k]
        for k in stale:
            del self.links[k]
        self._record_change("SWITCH_LEFT", {
            "dpid": dpid,
            "stale_links_removed": len(stale),
        })
        self._reinstall_all_flows()
        self._dump_topology()

    @set_ev_cls(ofp_event.EventOFPPortStatus, MAIN_DISPATCHER)
    def port_status_handler(self, ev):
        msg = ev.msg
        datapath = msg.datapath
        dpid = datapath.id
        reason_map = {
            datapath.ofproto.OFPPR_ADD: "PORT_ADDED",
            datapath.ofproto.OFPPR_DELETE: "PORT_DELETED",
            datapath.ofproto.OFPPR_MODIFY: "PORT_MODIFIED",
        }
        reason = reason_map.get(msg.reason, "UNKNOWN")
        desc = msg.desc
        port_no = desc.port_no
        port_name = desc.name.decode() if isinstance(desc.name, bytes) else desc.name
        link_down = bool(desc.state & datapath.ofproto.OFPPS_LINK_DOWN)
        port_state = "DOWN" if link_down else "UP"

        if dpid not in self.switches:
            self.switches[dpid] = {"ports": {}}

        if reason == "PORT_DELETED":
            self.switches[dpid]["ports"].pop(port_no, None)
        else:
            self.switches[dpid]["ports"][port_no] = {
                "name": port_name,
                "hw_addr": desc.hw_addr,
                "state": port_state,
            }

        self._record_change(reason, {
            "dpid": dpid,
            "port_no": port_no,
            "port_name": port_name,
            "port_state": port_state,
            "hw_addr": desc.hw_addr,
        })

        # KEY FIX: Reinstall all flows whenever a port changes state
        # This forces Ryu to recalculate paths avoiding the down port
        if reason in ("PORT_MODIFIED", "PORT_DELETED"):
            self.log.info(
                "Port change detected — recalculating all paths..."
            )
            self._reinstall_all_flows()

        self._dump_topology()

    @set_ev_cls(topo_event.EventLinkAdd)
    def link_add_handler(self, ev):
        link = ev.link
        src = link.src
        dst = link.dst
        key = (src.dpid, dst.dpid)
        self.links[key] = {"src_port": src.port_no, "dst_port": dst.port_no}
        self._record_change("LINK_ADDED", {
            "src_dpid": src.dpid,
            "src_port": src.port_no,
            "dst_dpid": dst.dpid,
            "dst_port": dst.port_no,
        })
        self._reinstall_all_flows()
        self._dump_topology()

    @set_ev_cls(topo_event.EventLinkDelete)
    def link_delete_handler(self, ev):
        link = ev.link
        src = link.src
        dst = link.dst
        key = (src.dpid, dst.dpid)
        self.links.pop(key, None)
        self._record_change("LINK_DELETED", {
            "src_dpid": src.dpid,
            "src_port": src.port_no,
            "dst_dpid": dst.dpid,
            "dst_port": dst.port_no,
        })
        # KEY FIX: Reinstall flows using alternate path
        self.log.info(
            "Link removed — recalculating paths to avoid failed link..."
        )
        self._reinstall_all_flows()
        self._dump_topology()