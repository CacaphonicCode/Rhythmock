"""Small local web UI for watching and editing a workspace.

    rhythmock ui --workspace workspace --port 8800      -> http://127.0.0.1:8800
    rhythmock-mcp ... --ui-port 8800                    (same UI next to the MCP server)

It reads and writes the same workspace files as the MCP server, so it
shows an agent's edits within about a second and an agent sees yours on
its next call.  Standard library only.
"""
from __future__ import annotations

import base64
import inspect
import json
import tempfile
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .api import ORIENTS, ApiError, Session
from .tools import build_tools, check_arguments

def tool_table(S: Session) -> dict:
    """Every tool of the MCP server, callable from the page. The person at the
    UI is the owner, so the helper and constraint tools are always included."""
    return {fn.__name__: fn for fn in build_tools(S, allow_auto=True, allow_constraints=True)}


def describe_tools(tools: dict) -> list[dict]:
    out = []
    for name, fn in tools.items():
        params = []
        for pname, par in inspect.signature(fn).parameters.items():
            ann = par.annotation if isinstance(par.annotation, str) else getattr(par.annotation, "__name__", str(par.annotation))
            params.append({"name": pname, "type": ann, "required": par.default is inspect.Parameter.empty,
                           "default": None if par.default is inspect.Parameter.empty else par.default})
        out.append({"name": name, "doc": inspect.getdoc(fn) or "", "params": params,
                    "image": bool(getattr(fn, "returns_image", False))})
    return out


def _state(S: Session, design: str) -> dict:
    l = S.lay(design)
    d = S.run_drc(design, limit=60)
    out = {"design": design, "rev": S.revision(design), "bbox": l.bbox(), "grid": S.pdk.mfg_grid,
           "layers": S.pdk.layer_names(),
           "via_defs": sorted(S.pdk.tech.via_defs) + sorted(n for n, v in S.pdk.fixed_vias().items() if v["placeable"]),
           "orients": list(ORIENTS),
           "counts": S.layout_query(design, limit=0)["object_counts"],
           "constraints": [{k: v for k, v in c.items() if k != "snapshot"} for c in l.constraints],
           "frozen": l.constraints_frozen,
           "drc": {k: d[k] for k in ("clean", "n_violations", "summary", "violations", "constraint_violations",
                                     "n_constraint_violations", "unsupported_rules", "decks")},
           "library_internal": d["library_internal"]["count"], "lvs": None, "schematic": None, "unplaced": []}
    if S.has_schematic(design):
        s = S.sch(design)
        out["schematic"] = s.summary()
        out["unplaced"] = sorted(set(s.instances) - {o["name"] for o in l.instances()})
        out["lvs"] = S.lvs_summary(design, n_errors=60)
    out["done"] = bool(out["drc"]["clean"] and out["lvs"] and out["lvs"]["match"])
    return out


def make_handler(S: Session, lock: threading.Lock):
    tools = tool_table(S)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):          # keep stdout/stderr quiet (stdio MCP uses them)
            pass

        def _send(self, code: int, body: bytes, ctype: str, headers: dict | None = None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200):
            self._send(code, json.dumps(obj).encode(), "application/json")

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if u.path == "/":
                    return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
                if u.path == "/favicon.ico":
                    return self._send(204, b"", "image/x-icon")
                with lock:
                    if u.path == "/api/designs":
                        return self._json({**S.list_designs(), "pdk": S.pdk.name})
                    if u.path == "/api/tools":
                        return self._json({"tools": describe_tools(tools)})
                    if u.path == "/api/activity":
                        return self._json(S.activity(q.get("design") or None, int(q.get("limit", 25))))
                    if u.path == "/api/rev":
                        return self._json({"rev": S.revision(q["design"])})
                    if u.path == "/api/state":
                        return self._json(_state(S, q["design"]))
                    if u.path == "/schematic.svg":
                        return self._send(200, S.sch(q["design"]).to_svg().encode(), "image/svg+xml")
                    if u.path == "/img":
                        bbox = [float(x) for x in q["bbox"].split(",")] if q.get("bbox") else None
                        layers = [x for x in q.get("layers", "").split(",") if x] or None
                        w = int(q.get("w", 1000))
                        box = bbox or S.lay(q["design"]).bbox()
                        if q.get("maxh") and box:       # fit the picture into the visible area
                            aspect = max(box[2] - box[0], 1e-6) / max(box[3] - box[1], 1e-6)
                            w = max(200, min(w, int(int(q["maxh"]) * aspect)))
                        with tempfile.TemporaryDirectory() as td:
                            p = S.render(q["design"], bbox, layers, w,
                                         q.get("drc") == "1", str(Path(td) / "v.png"))
                            data = Path(p).read_bytes()
                        return self._send(200, data, "image/png", {"X-View": json.dumps(S.last_view)})
                self._json({"error": "not found"}, 404)
            except (ApiError, KeyError, ValueError) as e:
                self._json({"error": str(e)}, 400)
            except Exception as e:      # pragma: no cover
                traceback.print_exc()
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        def do_POST(self):
            try:
                n = int(self.headers.get("Content-Length", 0))
                req = json.loads(self.rfile.read(n) or b"{}")
                method, args = req.get("method"), req.get("args", {})
                if urlparse(self.path).path != "/api/call" or method not in tools:
                    return self._json({"error": f"no such tool: {method}"}, 400)
                fn = tools[method]
                problem = check_arguments(fn, args)
                if problem:
                    S.log_call("ui", method, args, False, problem, 0.0)
                    return self._json({"error": problem}, 400)
                t0 = time.perf_counter()
                try:
                    with lock:
                        if method in ("constraint_add", "constraint_remove"):
                            # the person at the UI owns the obstacles, even when they are frozen for agents
                            l = S.lay(args["design"], create=method == "constraint_add")
                            frozen, l.constraints_frozen = l.constraints_frozen, False
                            try:
                                res = fn(**args)
                            finally:
                                l.constraints_frozen = frozen
                                S._save(args["design"])
                        else:
                            allow, S.allow_auto = S.allow_auto, True
                            try:
                                res = fn(**args)
                            finally:
                                S.allow_auto = allow
                        if getattr(fn, "returns_image", False):
                            res = {"path": res, "image_png_base64": base64.b64encode(Path(res).read_bytes()).decode()}
                except Exception as e:
                    S.log_call("ui", method, args, False, str(e), (time.perf_counter() - t0) * 1000)
                    raise
                S.log_call("ui", method, args, True, None, (time.perf_counter() - t0) * 1000)
                self._json({"result": res})
            except (ApiError, KeyError, TypeError, ValueError) as e:
                self._json({"error": str(e)}, 400)
            except Exception as e:      # pragma: no cover
                traceback.print_exc()
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    return Handler


def serve(session: Session, host: str = "127.0.0.1", port: int = 8800, block: bool = True):
    httpd = ThreadingHTTPServer((host, port), make_handler(session, threading.Lock()))
    httpd.daemon_threads = True
    if block:
        print(f"rhythmock UI: http://{host}:{httpd.server_address[1]}  (workspace {session.ws})")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        return httpd
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>rhythmock</title>
<style>
*{box-sizing:border-box} body{margin:0;font:13px/1.4 system-ui,sans-serif;color:#1c2330;background:#f3f5f8}
header{display:flex;gap:12px;align-items:center;padding:8px 14px;background:#1c2330;color:#fff}
header b{font-size:15px} header select,header button{font:inherit}
#wrap{display:flex;height:calc(100vh - 44px)}
#left{flex:1;min-width:0;display:flex;flex-direction:column;padding:10px}
#bar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:8px}
#stage{flex:1;overflow:auto;background:#fff;border:1px solid #ccd3dd;position:relative}
#canvas{position:relative;display:inline-block;cursor:crosshair;user-select:none}
#canvas img{display:block;max-width:none} #sel{position:absolute;border:2px dashed #0a58ca;background:rgba(10,88,202,.12);display:none;pointer-events:none}
#right{width:400px;overflow:auto;padding:10px;border-left:1px solid #ccd3dd;background:#fff}
h3{margin:14px 0 6px;font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:#556}
.pill{display:inline-block;padding:2px 8px;border-radius:10px;font-weight:600}
.ok{background:#d7f5df;color:#11602a}.bad{background:#fde0e0;color:#8f1d1d}.na{background:#e6e9ee;color:#556}
button{font:inherit;padding:3px 9px;border:1px solid #9aa6b5;background:#fff;border-radius:4px;cursor:pointer}
button:hover{background:#eef2f7} input,select{font:inherit;padding:2px 5px;border:1px solid #9aa6b5;border-radius:4px}
table{border-collapse:collapse;width:100%} td{padding:2px 4px;border-bottom:1px solid #eef0f3;vertical-align:top}
.row{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin:4px 0} .lnk{color:#0a58ca;cursor:pointer}
#msg{color:#8f1d1d;min-height:18px;white-space:pre-wrap} code{background:#eef0f3;padding:0 3px;border-radius:3px}
.muted{color:#778}
</style></head><body>
<header><b>rhythmock</b><span id="pdk" class="muted"></span>
 <label>design <select id="design"></select></label>
 <span id="done" class="pill na">-</span><span id="agent" class="pill na" title="">no agent</span>
 <span id="live" class="muted"></span><span id="wsp" class="muted" style="margin-left:auto"></span></header>
<div id="wrap"><div id="left">
 <div id="bar">
  <button onclick="fit()">Fit</button><button onclick="zoomSel()">Zoom to selection</button>
  <label><input type="checkbox" id="drc" onchange="draw()"> DRC markers</label>
  <label>layers <input id="layers" size="22" placeholder="all (e.g. metal1,metal2,via1)" onchange="draw()"></label>
  <a id="schlink" target="_blank" class="lnk">schematic</a>
  <span id="pos" class="muted"></span>
 </div>
 <div id="stage"><div id="canvas"><img id="img" draggable="false"><div id="sel"></div></div></div>
</div>
<div id="right">
 <div id="msg"></div>
 <h3>Status</h3><div id="status"></div>
 <h3>Selection</h3>
 <div class="muted">Drag on the picture to select a region.</div>
 <div id="selinfo" class="row"></div>
 <div class="row"><select id="rlayer"></select><input id="rnet" size="8" placeholder="net (opt.)"><button onclick="addRect()">Draw rectangle</button></div>
 <div class="row"><select id="vdef"></select><button onclick="addVia()">Place via at centre</button></div>
 <div class="row"><input id="ltext" size="8" placeholder="port name"><button onclick="addLabel()">Add label at centre</button> <span class="muted">on the layer chosen above</span></div>
 <div class="row"><input id="iname" size="7" placeholder="instance"><input id="imaster" size="9" placeholder="cell (if not in schematic)"><select id="iorient"></select><button onclick="placeInst()">Place at lower-left corner</button></div>
 <div class="row"><select id="ckind"><option>keepout</option><option>locked</option></select>
  <input id="clayers" size="12" value="all" title="all, or comma-separated layers">
  <select id="cmode"><option>notify</option><option>enforce</option></select>
  <button onclick="addCons()">Add region constraint</button></div>
 <div class="row"><button onclick="listSel()">List objects in selection</button></div>
 <div id="objs"></div>
 <h3>Actions</h3>
 <div class="row"><button onclick="call('layout_undo',{})">Undo (edits made here)</button>
  <button onclick="call('auto_place',{})">Auto place</button><button onclick="call('add_power_straps',{})">Power straps</button>
  <button onclick="call('auto_route',{rip_up:true})">Auto route</button>
  <button onclick="if(confirm('Remove all drawn shapes, vias and labels?'))call('layout_clear',{scope:'routing'})">Clear routing</button>
  </div>
 <h3>Import / export (Virtuoso exchange)</h3>
 <div class="row"><input id="iopath" size="34" placeholder="file path on this computer (blank = workspace default)"></div>
 <div class="row">import
  <button onclick="imp('layout_import')" title="GDSII / OASIS, e.g. Virtuoso Stream Out">layout GDS/OASIS</button>
  <button onclick="imp('schematic_import')" title="CDL / SPICE / gate-level Verilog netlist">schematic netlist</button>
  <input id="iotop" size="8" placeholder="top (opt.)"></div>
 <div class="row">export
  <button onclick="exp('export_layout',{fmt:'gds'})">GDS</button><button onclick="exp('export_layout',{fmt:'oasis'})">OASIS</button>
  <button onclick="exp('export_layout',{fmt:'skill'})" title="SKILL script that rebuilds the layout natively in Virtuoso">SKILL</button>
  <button onclick="exp('schematic_export',{fmt:'spice'})">CDL netlist</button><button onclick="exp('schematic_export',{fmt:'verilog'})">Verilog netlist</button></div>
 <h3>Region constraints</h3><div id="cons"></div>
 <h3>Activity (tool calls by agents and from this page)</h3><div id="actl" class="muted">-</div>
 <h3>DRC</h3><div id="drcl"></div>
 <h3>LVS</h3><div id="lvsl"></div>
 <h3>All tools (same set as the MCP server)</h3>
 <div class="row"><select id="tname" onchange="pickTool()"></select><button id="trun" onclick="runTool()">Run</button></div>
 <div id="tdoc" class="muted" style="white-space:pre-wrap"></div>
 <div id="targs"></div>
 <img id="timg" style="max-width:100%;display:none">
 <pre id="tout" style="white-space:pre-wrap;word-break:break-all;background:#f3f5f8;padding:6px;max-height:420px;overflow:auto"></pre>

</div></div>
<script>
let D=null, view=null, cur=null, sel=null, rev=null, st=null, busy=false;
const $=id=>document.getElementById(id), esc=s=>String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
function say(t,ok){$('msg').style.color=ok?'#11602a':'#8f1d1d';$('msg').textContent=t||''}
async function get(u){const r=await fetch(u);const j=await r.json();if(j.error)throw new Error(j.error);return j}
async function call(method,args){say('');try{const r=await fetch('/api/call',{method:'POST',body:JSON.stringify({method,args:{design:D,...args}})});
  const j=await r.json();if(j.error){say(j.error);return null}
  const w=(j.result.added||[j.result]).flatMap(a=>a&&a.constraint_warnings||[]);if(w.length)say('warning: enters '+w.map(x=>x.kind+' '+x.constraint).join(', '));
  await refresh();return j.result}catch(e){say(e.message);return null}}
function agentPill(a){const p=$('agent');if(!a||!a.attached){p.className='pill na';p.textContent='no agent attached';p.title='No MCP server is running on this workspace.';return}
  p.className='pill ok';p.textContent='agent attached'+(a.freeze_constraints?' · areas frozen':'')+(a.helpers_hidden?' · no helpers':'');
  p.title=`MCP server pid ${a.pid}, started ${a.started}, ${a.transport}${a.address?' at '+a.address:''}`}
async function init(){const j=await get('/api/designs');$('pdk').textContent=j.pdk;$('wsp').textContent='workspace '+j.workspace;agentPill(j.agent_server);const s=$('design');const old=s.value;
  s.innerHTML=j.designs.map(d=>`<option>${esc(d)}</option>`).join('');if(j.designs.includes(old))s.value=old;
  if(!j.designs.length){say('No designs in the workspace yet. Create one with "rhythmock flow" or through the MCP server.');return}
  if(D!==s.value){D=s.value;cur=null;sel=null;await refresh()}}
$('design').onchange=()=>{D=$('design').value;cur=null;sel=null;refresh()};
async function refresh(){if(!D||busy)return;busy=true;try{st=await get('/api/state?design='+encodeURIComponent(D));rev=st.rev;panels();await draw()}catch(e){say(e.message)}busy=false}
async function draw(){if(!D||!st||!st.bbox){$('img').removeAttribute('src');return}
  let u=`/img?design=${encodeURIComponent(D)}&w=${Math.max(400,$('stage').clientWidth-6)}&maxh=${Math.max(300,$('stage').clientHeight-6)}&drc=${$('drc').checked?1:0}&layers=${encodeURIComponent($('layers').value.replace(/\s/g,''))}`;
  if(cur)u+='&bbox='+cur.join(',');
  const r=await fetch(u);if(!r.ok){say((await r.json()).error);return}
  view=JSON.parse(r.headers.get('X-View'));$('img').src=URL.createObjectURL(await r.blob());showSel()}
function fit(){cur=null;draw()} function zoomSel(){if(sel){cur=sel.slice();sel=null;draw()}}
function um(e){const b=$('img').getBoundingClientRect(),v=view.view;return [v[0]+(e.clientX-b.left)/b.width*(v[2]-v[0]), v[3]-(e.clientY-b.top)/b.height*(v[3]-v[1])]}
function snap(x){const g=st.grid;return Math.round(Math.round(x/g)*g*1e6)/1e6}
let drag=null;
$('canvas').onmousedown=e=>{if(!view)return;drag=um(e);sel=null;showSel()};
$('canvas').onmousemove=e=>{if(!view)return;const p=um(e);$('pos').textContent=`x ${p[0].toFixed(4)}  y ${p[1].toFixed(4)} um`;
  if(drag){sel=[Math.min(drag[0],p[0]),Math.min(drag[1],p[1]),Math.max(drag[0],p[0]),Math.max(drag[1],p[1])].map(snap);showSel()}};
window.onmouseup=()=>{drag=null;if(sel&&(sel[0]==sel[2]||sel[1]==sel[3])){sel=null;showSel()}};
function showSel(){const s=$('sel');if(!sel||!view){s.style.display='none';$('selinfo').textContent='';return}
  const b=$('img'),v=view.view,W=b.width,H=b.height;s.style.display='block';
  s.style.left=(sel[0]-v[0])/(v[2]-v[0])*W+'px';s.style.width=(sel[2]-sel[0])/(v[2]-v[0])*W+'px';
  s.style.top=(v[3]-sel[3])/(v[3]-v[1])*H+'px';s.style.height=(sel[3]-sel[1])/(v[3]-v[1])*H+'px';
  $('selinfo').innerHTML=`<code>[${sel.join(', ')}]</code> &nbsp; ${(sel[2]-sel[0]).toFixed(4)} x ${(sel[3]-sel[1]).toFixed(4)} um`}
function need(){if(!sel){say('Drag a region on the picture first.');return false}return true}
function addRect(){if(need())call('layout_add_shapes',{shapes:[{type:'rect',layer:$('rlayer').value,bbox:sel,...($('rnet').value?{net:$('rnet').value}:{})}]})}
function ctr(){return [snap((sel[0]+sel[2])/2),snap((sel[1]+sel[3])/2)]}
function addVia(){if(!need())return;const c=ctr();call('layout_add_shapes',{shapes:[{type:'via',viadef:$('vdef').value,x:c[0],y:c[1],...($('rnet').value?{net:$('rnet').value}:{})}]})}
function addLabel(){if(!need())return;const t=$('ltext').value.trim();if(!t){say('Give the port name for the label.');return}
  const c=ctr();call('layout_add_shapes',{shapes:[{type:'label',layer:$('rlayer').value,x:c[0],y:c[1],text:t}]})}
function placeInst(){if(!need())return;const n=$('iname').value.trim();if(!n){say('Give the instance name.');return}
  const a={instance:n,x:sel[0],y:sel[1],orient:$('iorient').value};if($('imaster').value.trim())a.master=$('imaster').value.trim();call('layout_place',a)}
function addCons(){if(!need())return;const l=$('clayers').value.trim();call('constraint_add',{kind:$('ckind').value,bbox:sel,layers:(!l||l=='all')?'all':l.split(',').map(s=>s.trim()),mode:$('cmode').value})}
async function listSel(){if(!need())return;const r=await fetch('/api/call',{method:'POST',body:JSON.stringify({method:'layout_query',args:{design:D,bbox:sel,limit:80}})});
  const j=await r.json();if(j.error){say(j.error);return}
  $('objs').innerHTML='<table>'+j.result.objects.map(o=>`<tr><td>${o.id}</td><td>${o.type}</td><td>${esc(o.layer||o.viadef||o.master||'')}</td><td>${esc(o.net||o.name||o.text||'')}</td><td><span class="lnk" onclick="call('layout_delete',{ids:['${o.id}']}).then(listSel)">delete</span></td></tr>`).join('')+'</table>'+(j.result.truncated?'<div class="muted">more not shown</div>':'')}
function imp(m){const p=$('iopath').value.trim();if(!p){say('Give the path of the file to import.');return}
  const a={path:p};if($('iotop').value.trim())a.top=$('iotop').value.trim();
  call(m,a).then(r=>{if(r){cur=null;say('imported: '+JSON.stringify(r.imported||r.cell_counts||r),1)}})}
function exp(m,a){const p=$('iopath').value.trim();call(m,p?{...a,path:p}:a).then(r=>r&&say('written: '+r.path,1))}
let TOOLS=[];
async function loadTools(){TOOLS=(await get('/api/tools')).tools;$('tname').innerHTML=TOOLS.map(t=>`<option>${t.name}</option>`).join('');pickTool()}
function pickTool(){const t=TOOLS.find(x=>x.name==$('tname').value);if(!t)return;$('tdoc').textContent=t.doc;$('tout').textContent='';$('timg').style.display='none';
  $('targs').innerHTML=t.params.map(p=>`<div class="row"><label style="width:110px">${p.name}${p.required?' *':''}</label><input data-arg="${p.name}" size="30" value="${p.name=='design'&&D?esc(D):''}" placeholder="${esc(p.type)}${p.default!=null?' = '+esc(JSON.stringify(p.default)):''}"></div>`).join('')}
async function runTool(){const t=TOOLS.find(x=>x.name==$('tname').value);const args={};
  for(const el of $('targs').querySelectorAll('input')){const v=el.value.trim();if(v==='')continue;let x=v;try{x=JSON.parse(v)}catch(e){}
    const p=t.params.find(q=>q.name==el.dataset.arg);if(typeof x=='number'&&/^str/.test(p.type))x=v;args[el.dataset.arg]=x}
  $('tout').textContent='running...';$('timg').style.display='none';
  try{const r=await fetch('/api/call',{method:'POST',body:JSON.stringify({method:t.name,args})});const j=await r.json();
    if(j.error){$('tout').textContent='error: '+j.error;return}
    if(j.result&&j.result.image_png_base64){$('timg').src='data:image/png;base64,'+j.result.image_png_base64;$('timg').style.display='block';$('tout').textContent=j.result.path}
    else $('tout').textContent=JSON.stringify(j.result,null,1);
    await init();if(args.design&&args.design!=D){const o=[...$('design').options].map(o=>o.value);if(o.includes(args.design)){$('design').value=args.design;D=args.design;cur=null}}
    refresh()}catch(e){$('tout').textContent='error: '+e.message}}
async function loadActivity(){if(!D)return;try{const a=await get('/api/activity?limit=12&design='+encodeURIComponent(D));
  $('actl').innerHTML=`<div>${a.n_calls} calls, ${a.n_errors} errors</div><table>`+a.recent.slice().reverse().map(r=>`<tr><td>${esc(r.t.slice(11))}</td><td>${esc(r.source)}</td><td>${esc(r.tool)}</td><td>${r.ok?'':'<span class="pill bad" title="'+esc(r.error||'')+'">error</span>'}</td><td>${Math.round(r.ms)} ms</td></tr>`).join('')+'</table>'}catch(e){}}
function zoomTo(b){const m=Math.max(0.3,(b[2]-b[0]),(b[3]-b[1]));cur=[b[0]-m,b[1]-m,b[2]+m,b[3]+m];$('drc').checked=true;draw()}
function panels(){const s=st;$('schlink').href='/schematic.svg?design='+encodeURIComponent(D);$('schlink').style.display=s.schematic?'':'none';
  $('done').className='pill '+(s.done?'ok':'bad');$('done').textContent=s.done?'done: DRC clean, LVS match':'not finished';
  if(!$('vdef').options.length){$('vdef').innerHTML=s.via_defs.map(v=>`<option>${esc(v)}</option>`).join('');$('iorient').innerHTML=s.orients.map(o=>`<option>${o}</option>`).join('')}
  if(!$('rlayer').options.length)$('rlayer').innerHTML=s.layers.map(l=>`<option${l=='metal1'?' selected':''}>${l}</option>`).join('');
  const c=s.counts,sc=s.schematic;
  $('status').innerHTML=`<table>
   <tr><td>schematic</td><td>${sc?`${sc.n_instances} cells, ${sc.n_primitive_devices} primitive devices, ${sc.n_nets} nets`:'none'}</td></tr>
   <tr><td>layout objects</td><td>${Object.entries(c).map(([k,v])=>v+' '+k).join(', ')||'empty'}</td></tr>
   <tr><td>unplaced cells</td><td>${s.unplaced.length?esc(s.unplaced.slice(0,30).join(', ')):'none'}</td></tr>
   <tr><td>DRC</td><td><span class="pill ${s.drc.clean?'ok':'bad'}">${s.drc.n_violations} rule, ${s.drc.n_constraint_violations} region</span> <span class="muted">${s.library_internal} inside library cells, not counted</span>${s.drc.decks.map(k=>`<div class="muted">deck ${esc(k.name)}: ${k.available?k.n_violations+' violation(s)':'not run ('+esc(k.reason)+')'}</div>`).join('')}</td></tr>
   <tr><td>LVS</td><td>${s.lvs?`<span class="pill ${s.lvs.match?'ok':'bad'}">${s.lvs.match?'match':'mismatch'}</span> ${s.lvs.level=='cell'?s.lvs.nets_ok+'/'+s.lvs.nets_total+' nets ok':'transistor level'}`:'<span class="pill na">not run</span>'}</td></tr></table>`;
  $('cons').innerHTML=(s.constraints.length?'<table>'+s.constraints.map(k=>`<tr><td>${k.id}</td><td>${k.kind}</td><td>${esc(k.layers=='all'?'all layers':k.layers.join(','))}</td><td class="lnk" onclick="zoomTo([${k.bbox}])">[${k.bbox.join(', ')}]</td><td>${k.mode}</td><td title="owner: an agent cannot remove it">${esc(k.by||'owner')}</td><td><span class="lnk" onclick="call('constraint_remove',{id:'${k.id}'})">remove</span></td></tr>`).join('')+'</table>':'<span class="muted">none</span>')+(s.frozen?'<div class="muted">frozen for agents</div>':'');
  const vs=s.drc.constraint_violations.concat(s.drc.violations);
  $('drcl').innerHTML=vs.length?'<table>'+vs.map(v=>`<tr><td>${esc(v.rule)}</td><td>${v.measured!=null?v.measured+' / '+v.required:''}</td><td class="lnk" onclick="zoomTo([${v.bbox}])">show</td></tr>`).join('')+'</table>':'<span class="muted">no violations</span>';
  $('lvsl').innerHTML=s.lvs&&s.lvs.errors.length?'<table>'+s.lvs.errors.map(e=>`<tr><td>${e.type}</td><td>${esc(e.net||(e.nets||[]).join(' + ')||e.port||e.instance||(e.instances||[]).join(', ')||e.label||[e.layout,e.schematic].filter(x=>x).join(' / ')||e.detail||'')}</td><td>${e.pieces?esc(e.pieces.map(p=>p.join(' ')).join('  |  ')):''}${e.bbox?`<span class="lnk" onclick="zoomTo([${e.bbox}])">show</span>`:''}</td></tr>`).join('')+'</table>':'<span class="muted">'+(s.lvs?'no errors':'-')+'</span>'}
setInterval(async()=>{try{await init();if(!D)return;const r=await get('/api/rev?design='+encodeURIComponent(D));
  $('live').textContent='live';loadActivity();if(r.rev!==rev)refresh()}catch(e){$('live').textContent='server not reachable'}},1500);
init();loadTools();
</script></body></html>
"""
