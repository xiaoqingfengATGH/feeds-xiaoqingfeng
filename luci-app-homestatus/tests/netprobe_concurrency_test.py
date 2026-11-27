"""Cross-worker coalescing and kernel-lock recovery, isolated router /tmp only."""
import json

from netprobe_fixture import extract, router_fixture


pre = '''import {readfile,rename,open,access,mkdir,lstat,unlink} from 'fs';
function now(){return int(time());}
function read_config(){return {};}
function fixture_popen(cmd){
 let f=open(ARGV[0] + '/calls','a'); f.write('batch\\n'); f.close();
 sleep(500);
 let out='URL=https://www.baidu.com IDX=0 IP=1.2.3.4 CODE=200 NL=0.01 CT=0.02 AC=0.03 TT=0.04 ERR= EC=0\\nURL=https://www.google.com IDX=1 IP=1.2.3.4 CODE=200 NL=0.01 CT=0.02 AC=0.03 TT=0.04 ERR= EC=0\\n';
 return {read:function(x){return out;},close:function(){return 0;}};
}
'''


def main():
    with router_fixture(__doc__) as (run, path):
        run(f'cat > {path}/probe.uc', extract(pre) + "\nprint(sprintf('%J', netprobe()));")

        def probe():
            return json.loads(run(f'ucode {path}/probe.uc {path}'))

        # Spawn separate workers in one SSH session so SSH admission limits
        # don't get mistaken for a failure of probe coalescing.
        out = run(f'''set -e
            pids=''
            for i in 0 1 2 3 4; do
                ucode {path}/probe.uc {path} > {path}/worker.$i &
                pids="$pids $!"
            done
            for pid in $pids; do wait "$pid"; done
            for i in 0 1 2 3 4; do cat {path}/worker.$i; printf '\\n'; done''')
        results = [json.loads(line) for line in out.splitlines()]
        assert len(results) == 5
        assert all(r['result']['cn']['ok'] and r['result']['intl']['ok'] for r in results)
        assert len({r['updated'] for r in results}) == 1
        assert sum(not r['cached'] for r in results) == 1
        assert run(f'wc -l < {path}/calls').strip() == '1'
        print('PASS: five separate workers coalesce to one batch and one observation')

        # Kill the process that actually owns the lock; keep the original inode.
        run(f"flock -x -F {path}/runtime/lock sh -c 'touch {path}/held; kill -9 $$'; "
            f'test -f {path}/held && rm {path}/runtime/cache.json')
        assert not probe()['cached']
        assert run(f'wc -l < {path}/calls').strip() == '2'
        print('PASS: terminated lock owner leaves no stale lock')


if __name__ == '__main__':
    main()
