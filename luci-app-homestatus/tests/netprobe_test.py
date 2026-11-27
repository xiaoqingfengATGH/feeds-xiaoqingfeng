"""Run extracted production ucode on router; fixtures never touch production state."""
from netprobe_fixture import extract, router_fixture

pre = '''import { readfile, writefile, rename, unlink, mkdir, rmdir, open } from 'fs';
import { access as fs_access } from 'fs';
import { lstat, chmod, chown, symlink } from 'fs';
let clock = 1000;
function now() { return clock; }
let config = {};
function read_config() { return config; }
let calls = [];
let scenario = 'fail';
function access(path, mode) { return scenario != 'no-curl' && fs_access(path, mode); }
function fixture_popen(cmd) {
 push(calls, cmd);
 let out = '';
 if (scenario == 'missing') return { read: function(x) { return 'broken'; }, close: function() { return 0; } };
 let idx = 0;
 for (let url in ['https://www.baidu.com', 'https://www.google.com', 'https://www.jd.com', 'https://www.cloudflare.com/cdn-cgi/trace']) {
  if (index(cmd, url) < 0) continue;
  let good = scenario == 'success' || (scenario == 'backup' && index(url, 'jd.com') >= 0);
  let code = good ? 200 : (scenario == 'http' ? 403 : 0);
  let ec = code ? 0 : (scenario == 'executor' ? 2 : (scenario == 'ca-file' ? 77 : 28));
  out += `URL=${url} IDX=${idx++} IP=1.2.3.4 CODE=${code} NL=0.01 CT=0.02 AC=0.03 TT=0.04 ERR= EC=${ec}\\n`;
 }
 return { read: function(x) { return out; }, close: function() { return 0; } };
}
function check(ok, label) { if (!ok) die(`FAIL: ${label}\\n`); print(`PASS: ${label}\\n`); }
'''
post = '''
let a = netprobe();
check(a.result.cn.state == 'suspect', 'first transport failure is suspect');
check(length(a.result.cn.attempts) == 2, 'backup runs on primary failure');
let count = length(calls);
clock += 4;
let b = netprobe();
check(length(calls) == count && b.updated == a.updated, 'cache avoids new round');
clock += 12;
let c = netprobe();
check(c.result.cn.state == 'down' && c.result.cn.consecutive_failures == 2, 'second separated transport failure is down');
clock += 16; scenario = 'http';
let h = netprobe();
check(h.result.cn.state != 'down' && h.result.cn.attempts[0].http_received, 'HTTP 403 is not unreachable');
clock += 16; scenario = 'backup';
let d = netprobe();
check(d.result.cn.ok && d.result.cn.consecutive_failures == 0 && d.result.cn.last_success == clock, 'backup success immediately resets');
check(!d.result.intl.ok, 'sides independent');
clock += 16; scenario = 'success'; count = length(calls);
let e = netprobe();
check(e.result.cn.ok && length(e.result.cn.attempts) == 1 && length(calls) == count + 1, 'healthy primaries only one parallel batch');
check(e.result.cn.attempts[0].code == 200 && e.result.cn.attempts[0].ms == 40, 'attempt diagnostics retained');
clock += 16; scenario = 'missing';
let missing = netprobe();
check(missing.result.cn.state == 'unknown' && missing.result.cn.consecutive_failures == 0, 'missing curl output is unknown');
check(probe_url("https://example.com/';touch /tmp/no", 'fallback') == 'fallback', 'shell injection URL rejected');
check(probe_url('https://example.com/{a,b}', 'fallback') == 'fallback', 'curl glob URL rejected');
clock += 16; scenario = 'fail';
let f = netprobe();
check(!f.result.cn.ok && f.result.cn.last_success == e.updated, 'old success is history not current success');
clock += 16; scenario = 'http'; netprobe();
clock += 16; let http2 = netprobe();
check(http2.result.cn.state == 'suspect' && http2.result.cn.consecutive_failures == 0, 'repeated HTTP errors never confirm unreachable');
scenario = 'success'; config = { probe_cn: 'https://www.jd.com' };
let changed = netprobe();
check(!changed.cached && changed.targets.cn == 'https://www.jd.com', 'config identity invalidates cache');
'''

regressions = {
    'executor': post + r'''
for (let testcase in [{ name: 'executor', code: 2 }, { name: 'ca-file', code: 77 }]) {
 clock += 16; scenario = 'fail'; netprobe();
 clock += 16; scenario = testcase.name;
 let broken = netprobe().result.cn;
 check(broken.state == 'unknown' && broken.consecutive_failures == 0 && broken.exitcode == testcase.code,
       `executor error ${testcase.code} is unknown and resets streak`);
 clock += 16; scenario = 'fail';
 let resumed = netprobe().result.cn;
 check(resumed.state == 'suspect' && resumed.consecutive_failures == 1, 'transport streak starts over');
}
clock += 16; scenario = 'no-curl'; count = length(calls);
let unavailable = netprobe().result.cn;
check(unavailable.state == 'unknown' && unavailable.consecutive_failures == 0 && length(calls) == count,
      'missing curl is unknown and resets streak without invoking curl');
clock += 16; scenario = 'fail';
check(netprobe().result.cn.consecutive_failures == 1, 'transport streak starts over after missing curl');
''',
    'freshness': post + r'''
check(a.remaining_ttl == 45 && a.age == 0, 'new round advertises full display TTL and zero age');
check(b.remaining_ttl == 41 && b.age == 4, 'cached round advertises remaining TTL and age at response time');
''',
    'runtime': r'''
const other = ARGV[0] + '/other';
mkdir(other, 0700);
writefile(PROBE_BASE, 'untouched');
check(!netprobe().ok && readfile(PROBE_BASE) == 'untouched' && !length(calls), 'runtime refuses existing non-directory');
unlink(PROBE_BASE);
symlink(other, PROBE_BASE);
check(!netprobe().ok && !length(calls), 'runtime refuses symbolic link to a private directory');
unlink(PROBE_BASE);
mkdir(PROBE_BASE, 0700);
chmod(PROBE_BASE, 0755);
check(!netprobe().ok && lstat(PROBE_BASE).mode == 0755 && !length(calls), 'runtime refuses wrong mode without altering it');
chmod(PROBE_BASE, 0700);
chown(PROBE_BASE, 65534, 65534);
check(!netprobe().ok && lstat(PROBE_BASE).uid == 65534 && !length(calls), 'runtime refuses wrong owner without altering it');
rmdir(PROBE_BASE);
check(netprobe().ok && lstat(PROBE_BASE).uid == 0 && lstat(PROBE_BASE).mode == 0700,
      'round creates a private root-owned runtime');
writefile(other + '/sentinel', 'untouched');
symlink(other + '/sentinel', PROBE_BASE + '/cache.new');
clock += 16;
check(netprobe().ok && readfile(other + '/sentinel') == 'untouched' && !lstat(PROBE_BASE + '/cache.new'),
      'cache publication recovers a stale staging entry without following it');
''',
}


def main():
    with router_fixture(__doc__) as (run, path):
        failures = []
        for name, code in {'baseline': post, **regressions}.items():
            case = f'{path}/{name}'
            run(f'mkdir -m 700 {case}')
            try:
                print(run(f'ucode - {case}', extract(pre) + code), end='')
            except RuntimeError as exc:
                failures.append(f'{name}: {exc}')
        if failures:
            raise SystemExit('\n'.join(failures))


if __name__ == '__main__':
    main()
