const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(require('path').join(__dirname, '../htdocs/luci-static/resources/view/homestatus/overview.js'), 'utf8');
let payload, monotonic = 100, wall = 1700000000000, expiry, delay, renders = 0;
class BrowserDate extends Date { static now() { return wall; } }
const ctx = { Date: BrowserDate, Promise, console, performance: {now: () => monotonic},
 window: {setTimeout:(cb,ms)=>{expiry=cb; delay=ms; return 1;},clearTimeout:()=>{expiry=null;}},
 state: { mounted: true, lastNorm: {} }, render: () => {renders++;}, document: {hidden:false},
 loadApi: () => Promise.resolve({hsNetprobe: () => Promise.resolve(payload)}),
 L: {resolveDefault: (p,d) => p.catch(() => d)},
 stateValue: (v,c) => ({v,c}), dot: () => null,
 kpiCard: (...args) => ({args, setAttribute(k,v){this[k]=v;}}) };
vm.createContext(ctx);
vm.runInContext(src.slice(src.indexOf('\tvar probe ='), src.indexOf('\tfunction renderKpis')),ctx);
const d = { inetUp:true, sideRouter:true, gateway:'192.168.1.1' };
function value(){ return ctx.inetKpi(d).args[1]; }
(async()=>{
 assert.equal(value().c,'m','initial unknown must not be green');
 const updated = wall/1000 + 86400;
 const side = {ok:true,state:'up',updated,consecutive_failures:0,attempts:[{target:'https://www.baidu.com',code:200,ms:25}]};
 payload={ok:true,updated,expires:updated+45,remaining_ttl:3,age:42,result:{cn:side,intl:side}};
 ctx.internetProbe(); await new Promise(setImmediate);
 assert.equal(value().c,'g','router clock ahead by one day is still fresh');
 assert.match(ctx.inetKpi(d).title,/数据年龄：42 秒/);
 assert.equal(delay,3000,'timer uses only remaining TTL');
 wall += 2 * 86400000;
 monotonic += 2999;
 assert.equal(value().c,'g','forward browser wall-clock jump cannot expire live data');
 wall -= 3 * 86400000;
 monotonic++;
 const beforeExpiry = renders;
 expiry();
 assert.equal(renders,beforeExpiry+1,'expiry proactively repaints');
 assert.equal(value().c,'m','backward clock jump cannot retain expired green');
 ctx.internetProbe(); await new Promise(setImmediate);
 assert.equal(value().c,'g');
 payload=null;ctx.internetProbe();await new Promise(setImmediate);
 assert.equal(value().c,'m','RPC failure discards old green');
 payload={ok:true,updated,expires:updated+45,remaining_ttl:0,age:100,result:{cn:side,intl:side}};
 ctx.internetProbe();await new Promise(setImmediate);
 assert.equal(value().c,'m','zero server TTL is already stale');
 payload={ok:true,updated:wall/1000,expires:wall/1000+45,result:{cn:side,intl:side}};
 ctx.internetProbe();await new Promise(setImmediate);
 assert.equal(value().c,'m','no fallback to absolute timestamps when TTL is missing');
 for(const [state,color] of [['suspect','w'],['down','r'],['unknown','m']]){
 payload={ok:true,updated,remaining_ttl:45,age:0,result:{cn:{ok:false,state},intl:{ok:false,state}}};
 ctx.internetProbe();await new Promise(setImmediate);assert.equal(value().c,color,state);
 }
 let requestArgs, reply = {result:[0,{ok:true}]};
 const rpc = {declare:()=>()=>{},getBaseURL:()=>'/admin/ubus',getSessionID:()=> 'fixture-session'};
 const modules = {rpc,fs:{},request:{post:(...args)=>{requestArgs=args;return Promise.resolve({json:()=>reply});}}};
 const apiCtx = {Date,Promise,L:{require:name=>Promise.resolve(modules[name]),resolveDefault:(p,d)=>p.catch(()=>d)}};
 vm.createContext(apiCtx);
 vm.runInContext(src.slice(src.indexOf('\tvar api ='),src.indexOf('\tfunction soft')),apiCtx);
 const api = await apiCtx.loadApi();
 assert.equal((await api.hsNetprobe()).ok,true);
 assert.equal(requestArgs[2].timeout,45000);
 assert.equal(requestArgs[2].nobatch,true);
 assert.equal(requestArgs[1].params[2],'netprobe');
 reply={result:[6]};await assert.rejects(api.hsNetprobe());
 console.log('PASS: pending, success under skew, monotonic expiry under clock jumps, RPC failure, stale/missing TTL, suspect, down, unknown; dedicated unbatched 45s RPC transport');
})().catch(e=>{console.error(e);process.exitCode=1;});
