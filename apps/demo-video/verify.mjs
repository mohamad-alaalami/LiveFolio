// Local integration fixture. No preview or AWS resources are created.
// node verify.mjs scout <output-dir>, then prepare verification audio, then film.
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { record } from './record.mjs';

const mode = process.argv[2] || 'scout';
const out = resolve(process.argv[3] || 'out');
const html = `<!doctype html><html><head><style>
body{margin:0;background:#eef1f6;color:#202c42;font:22px sans-serif}header{padding:28px 60px;background:#243d6a;color:white}
main{padding:36px 60px}h1{margin:0;font-size:38px}p{color:#596a84}.board{display:flex;gap:22px;margin-top:28px}.column{width:29%;padding:22px;background:white;border-radius:16px}
button,input{font:inherit;padding:12px 18px;border-radius:9px;border:1px solid #bbc5d5}button{background:#2443d6;color:white;cursor:pointer}.task{padding:18px;background:#eef1f6;margin-top:14px;border-radius:9px}
</style></head><body><header><h1>Taskline</h1></header><main><h2>A clear view of your team's work</h2><p>Plan the next release together.</p>
<label>Task title <input aria-label="Task title" id="title" placeholder="A useful next step"></label> <button id="add" onclick="document.getElementById('todo').insertAdjacentHTML('beforeend','<div class=task>'+document.getElementById('title').value.replaceAll('<','&lt;')+'</div>')">Add task</button>
<div class="board"><section class="column"><h3>To do</h3><div id="todo"><div class="task">Review the homepage</div><div class="task">Write release notes</div></div></section>
<section class="column"><h3>In progress</h3><div class="task">Improve the search</div></section><section class="column"><h3>Done</h3><div class="task">Set up the project</div></section></div>
<p id="filter">Showing all tasks</p><button onclick="document.getElementById('filter').textContent='Showing this week’s work'">This week</button></main></body></html>`;
const server = createServer(async (req, res) => {
  if (/^\/audio-\d+\.pcm$/.test(req.url)) {
    try { res.end(await readFile(join(out, req.url.slice(1)))); } catch { res.writeHead(404).end(); }
  } else { res.setHeader('Content-Type', 'text/html'); res.end(html); }
});
await new Promise(done => server.listen(0, '127.0.0.1', done));
const origin = `http://127.0.0.1:${server.address().port}`;
try {
  const manifest = { mode, local: true, previewUrl: origin, uploads: {},
    intro: { projectName: 'Taskline', ownerName: 'LiveFolio demo', accent: '#2443d6' },
    outro: { address: 'demo.livefolio.site', line: 'Launch the live demo on my portfolio' } };
  if (mode === 'film') {
    manifest.plan = JSON.parse(await readFile(join(out, 'reviewed-plan.json'), 'utf8'));
    manifest.audio = JSON.parse(await readFile(join(out, 'audio.json'), 'utf8')).map((item, i) => ({ ...item, url: `${origin}/audio-${i}.pcm` }));
  }
  await record(manifest, {}, out);
  console.log(`${mode} verification complete: ${out}`);
} finally { server.close(); }
