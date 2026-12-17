// Synthetic internet-like topology backdrop for the topology view.
// Preferential attachment gives the power-law degree distribution the
// Orbis paper measures for real AS graphs (gamma ~ 2.1), then a force
// layout bakes x,y positions so the page only has to draw.
const { forceSimulation, forceManyBody, forceLink, forceCenter } = require('/home/claude/globedep/node_modules/d3-force');
const N = 9000, M = 2;
function mulberry32(a){ return function(){ a|=0; a=a+0x6D2B79F5|0; let t=Math.imul(a^a>>>15,1|a); t=t+Math.imul(t^t>>>7,61|t)^t; return ((t^t>>>14)>>>0)/4294967296; } }
const rnd = mulberry32(42);
const nodes = [], links = [], targets = [];
for (let i = 0; i < N; i++){
  nodes.push({ id: i });
  if (i === 0) { targets.push(0); continue; }
  const m = Math.min(M, i);
  for (let j = 0; j < m; j++){
    const t = targets[Math.floor(rnd() * targets.length)];
    links.push({ source: i, target: t });
    targets.push(t);
  }
  targets.push(i); if (i > 2) targets.push(i);
}
const deg = new Array(N).fill(0);
links.forEach(l => { deg[l.source]++; deg[l.target]++; });
const sim = forceSimulation(nodes)
  .force('charge', forceManyBody().strength(-8).theta(0.9).distanceMax(900))
  .force('link', forceLink(links).distance(14).strength(0.6))
  .force('center', forceCenter(0, 0))
  .stop();
const t0 = Date.now();
for (let i = 0; i < 220; i++) sim.tick();
console.error('layout', (Date.now()-t0)/1000, 's');
const out = {
  nodes: nodes.map((n, i) => [Math.round(n.x*10)/10, Math.round(n.y*10)/10, deg[i]]),
  links: links.map(l => [l.source.id ?? l.source.index ?? l.source, l.target.id ?? l.target.index ?? l.target].map(Number))
};
// links after sim hold node objects
out.links = links.map(l => [l.source.index, l.target.index]);
require('fs').writeFileSync('topo_layout.json', JSON.stringify(out));
console.error('nodes', N, 'links', links.length);
