// State
let lastLineCount = 0;
let eventsHistory = [];
let networkState = {
    switches: new Set(),
    links: new Map(), // key: "s1-s2", value: boolean (isUp)
    activeEvents: 0
};

// DOM Elements
const eventsContainer = document.getElementById('events-container');
const svgCanvas = document.getElementById('topology-svg');
const statEvents = document.getElementById('stat-events');
const statSwitches = document.getElementById('stat-switches');
const statLinks = document.getElementById('stat-links');

// Polling setup
const POLLING_INTERVAL = 1000; // 1 second

async function fetchLogFile() {
    try {
        // Cache buster to ensure Chrome doesn't cache local files
        const response = await fetch(`topology_events.json?t=${new Date().getTime()}`);
        if (!response.ok) throw new Error('File not found');
        const text = await response.text();
        
        processLogData(text);
    } catch (e) {
        console.error("Error fetching topology_events.json:", e);
    }
}

function processLogData(text) {
    const lines = text.trim().split('\n').filter(line => line.trim().length > 0);
    
    if (lines.length > lastLineCount) {
        // We have new events
        const newLines = lines.slice(lastLineCount);
        
        // Remove placeholder if present
        const placeholder = document.querySelector('.placeholder-text');
        if (placeholder) placeholder.remove();

        newLines.forEach(lineStr => {
            try {
                const eventObj = JSON.parse(lineStr);
                eventsHistory.push(eventObj);
                updateNetworkState(eventObj);
                renderEventCard(eventObj);
            } catch (e) {
                console.error("Failed to parse line:", lineStr);
            }
        });
        
        lastLineCount = lines.length;
        statEvents.textContent = lines.length;
        statSwitches.textContent = networkState.switches.size;
        
        // Count unique bidirectional active links
        const activeLinkIds = new Set();
        for (const [linkId, isUp] of networkState.links.entries()) {
            if (isUp) {
                // Ensure bidirectional links are only counted once (s1-s2 and s2-s1)
                const [src, dst] = linkId.split('-');
                const sortedId = [parseInt(src), parseInt(dst)].sort((a,b) => a-b).join('-');
                activeLinkIds.add(sortedId);
            }
        }
        statLinks.textContent = activeLinkIds.size;
        
        renderTopology();
        
        // Scroll to bottom
        eventsContainer.scrollTop = eventsContainer.scrollHeight;
    }
}

function updateNetworkState(ev) {
    if (ev.event === 'SWITCH_JOINED') {
        networkState.switches.add(ev.dpid);
    } 
    else if (ev.event === 'SWITCH_LEFT') {
        networkState.switches.delete(ev.dpid);
        // Remove links connected to this switch
        for (const linkId of networkState.links.keys()) {
            const [src, dst] = linkId.split('-');
            if (parseInt(src) === ev.dpid || parseInt(dst) === ev.dpid) {
                networkState.links.delete(linkId);
            }
        }
    }
    else if (ev.event === 'LINK_ADDED') {
        // Unidirectional register
        networkState.links.set(`${ev.src_dpid}-${ev.dst_dpid}`, true);
    }
    else if (ev.event === 'LINK_DELETED') {
        // Mark down instead of delete to show the broken link animation
        if (networkState.links.has(`${ev.src_dpid}-${ev.dst_dpid}`)) {
            networkState.links.set(`${ev.src_dpid}-${ev.dst_dpid}`, false);
        }
    }
}

function getEventDescription(ev) {
    if (ev.event === 'SWITCH_JOINED') return `Datapath ${ev.dpid} connected. Ports: ${ev.ports ? ev.ports.join(', ') : 'None'}`;
    if (ev.event === 'SWITCH_LEFT') return `Datapath ${ev.dpid} disconnected.`;
    if (ev.event === 'LINK_ADDED') return `s${ev.src_dpid} (port ${ev.src_port}) \u2192 s${ev.dst_dpid} (port ${ev.dst_port})`;
    if (ev.event === 'LINK_DELETED') return `Connection severed: s${ev.src_dpid} \u2717 s${ev.dst_dpid}`;
    if (ev.event.startsWith('PORT_')) return `s${ev.dpid} Port ${ev.port_no} (${ev.port_name}) is ${ev.port_state || 'down'}`;
    return JSON.stringify(ev);
}

function renderEventCard(ev) {
    const card = document.createElement('div');
    
    // Add specific CSS class for styling
    let eventClass = ev.event;
    if (ev.event.startsWith('PORT_MODIFIED')) {
        eventClass = `PORT_MODIFIED.${ev.port_state}`;
    }
    card.className = `event-card event-${eventClass.replace(/\./g, '\\.')}`; 
    // ^ Handles escaping the dot for querySelector if we ever needed it, but using raw string here

    card.innerHTML = `
        <div class="event-header">
            <span class="event-type">${ev.event}</span>
            <span class="event-time">${ev.timestamp.split(' ')[1]}</span>
        </div>
        <div class="event-details">
            ${getEventDescription(ev)}
        </div>
    `;
    
    eventsContainer.appendChild(card);
    
    // Safety check - keep max 500 events in DOM to prevent lag
    if (eventsContainer.children.length > 500) {
        eventsContainer.removeChild(eventsContainer.firstChild);
    }
}

// Draw the interactive topology map
function renderTopology() {
    // Clear canvas
    svgCanvas.innerHTML = '';
    
    if (networkState.switches.size === 0) return;
    
    const width = svgCanvas.clientWidth;
    const height = svgCanvas.clientHeight;
    
    const centerX = width / 2;
    const centerY = height / 2;
    // Base radius dependent on container size
    const offset = Math.min(width, height) / 4; 
    
    const nodes = Array.from(networkState.switches).sort();
    const nodePositions = {};

    // Explicit square layout mapped to switches 1-4
    nodes.forEach(dpid => {
        let x = centerX;
        let y = centerY;
        if (dpid === 1) { x = centerX - offset; y = centerY - offset; }
        else if (dpid === 2) { x = centerX + offset; y = centerY - offset; }
        else if (dpid === 3) { x = centerX - offset; y = centerY + offset; }
        else if (dpid === 4) { x = centerX + offset; y = centerY + offset; }
        
        nodePositions[dpid] = { x, y };
    });
    
    // Track bidirectional drawn links to avoid drawing two overlapping lines
    const drawnLinks = new Set();

    // 0. Draw Host links & Host items (which just attach permanently to the switches)
    nodes.forEach(dpid => {
        const p = nodePositions[dpid];
        let hx = p.x, hy = p.y;
        if (dpid === 1) { hx -= offset * 0.7; hy -= offset * 0.7; }
        else if (dpid === 2) { hx += offset * 0.7; hy -= offset * 0.7; }
        else if (dpid === 3) { hx -= offset * 0.7; hy += offset * 0.7; }
        else if (dpid === 4) { hx += offset * 0.7; hy += offset * 0.7; }
        
        // Host Link
        const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
        line.setAttribute('x1', p.x);
        line.setAttribute('y1', p.y);
        line.setAttribute('x2', hx);
        line.setAttribute('y2', hy);
        line.setAttribute('class', 'link-line up');
        line.style.opacity = '0.5';
        svgCanvas.appendChild(line);
        
        // Host Circle
        const g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
        const circle = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
        circle.setAttribute('cx', hx);
        circle.setAttribute('cy', hy);
        circle.setAttribute('r', 15);
        circle.style.fill = 'var(--accent-teal)';
        
        const text = document.createElementNS('http://www.w3.org/2000/svg', 'text');
        text.setAttribute('x', hx);
        text.setAttribute('y', hy);
        text.setAttribute('class', 'switch-label');
        text.style.fill = '#000';
        text.textContent = `h${dpid}`;
        
        g.appendChild(circle);
        g.appendChild(text);
        svgCanvas.appendChild(g);
    });

    // 1. Draw Links
    networkState.links.forEach((isUp, linkId) => {
        const [src, dst] = linkId.split('-').map(Number);
        
        // Sorting IDs produces a unique key for the bidirectional pair
        const undirectedId = [src, dst].sort((a,b) => a-b).join('-');
        
        if (!drawnLinks.has(undirectedId) && nodePositions[src] && nodePositions[dst]) {
            drawnLinks.add(undirectedId);
            
            // If the map has ANY false for either direction, it is down
            const forwardUp = networkState.links.get(`${src}-${dst}`);
            const reverseUp = networkState.links.get(`${dst}-${src}`);
            const linkIsUp = forwardUp !== false && reverseUp !== false;
            
            const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
            line.setAttribute('x1', nodePositions[src].x);
            line.setAttribute('y1', nodePositions[src].y);
            line.setAttribute('x2', nodePositions[dst].x);
            line.setAttribute('y2', nodePositions[dst].y);
            line.setAttribute('class', `link-line ${linkIsUp ? 'up' : 'down'}`);
            
            svgCanvas.appendChild(line);
        }
    });
    
    // 2. Draw Switches (on top of links)
    nodes.forEach(dpid => {
        const pos = nodePositions[dpid];
        
        const g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
        
        const circle = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
        circle.setAttribute('cx', pos.x);
        circle.setAttribute('cy', pos.y);
        circle.setAttribute('r', 25);
        circle.setAttribute('class', 'switch-circle');
        
        const text = document.createElementNS('http://www.w3.org/2000/svg', 'text');
        text.setAttribute('x', pos.x);
        text.setAttribute('y', pos.y);
        text.setAttribute('class', 'switch-label');
        text.textContent = `S${dpid}`;
        
        g.appendChild(circle);
        g.appendChild(text);
        svgCanvas.appendChild(g);
    });
}

// Handle window resize dynamically rebuilding SVG
window.addEventListener('resize', renderTopology);

// Start polling
setInterval(fetchLogFile, POLLING_INTERVAL);
fetchLogFile(); // Initial fetch
