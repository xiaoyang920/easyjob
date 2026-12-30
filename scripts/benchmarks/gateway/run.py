"""Bounded local Docker lab using real EasyJob services and disposable gateways."""
import argparse
import json
import os
import re
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[3]
os.chdir(ROOT)
COMPOSE = ['compose','-p','easyjob-container','--env-file','deploy/.env','-f','deploy/compose.yml']
CLIENT = 'ej-load-client'
PREFIX = 'easyjob-container-'
def docker(*args, data=None):
    result = subprocess.run(['docker', *args], input=data, capture_output=True, text=True, timeout=100)
    if result.returncode:
        raise RuntimeError(result.stderr[-600:])
    return result.stdout.strip()

def counters():
    values = docker('exec',PREFIX+'redis-1','redis-cli','info','commandstats')
    calls = sum(int(r.split('calls=')[1].split(',')[0]) for r in values.splitlines() if r.startswith(('cmdstat_evalsha:', 'cmdstat_eval:')))
    selects = docker('exec', PREFIX+'mysql-1','sh','-c',"""MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -N -uroot -e "SHOW GLOBAL STATUS LIKE 'Com_select'" """)
    return calls, int(selects.split()[-1])

def sample(names, profile, rate, seconds, seed, nodes):
    before = counters()
    stats = subprocess.Popen(['docker','stats','--format','{{.Name}} {{.CPUPerc}} {{.MemUsage}}',*names],text=True,stdout=subprocess.PIPE)
    try:
        started = time.time()
        row = json.loads(docker('exec','-i',CLIENT,'node','--input-type=module','-',profile,str(rate),str(seconds),str(nodes),str(seed),
                                data=Path(__file__).with_name('load.mjs').read_text()))
    finally:
        stats.terminate()
        lines = stats.communicate(timeout=10)[0]
    row['epoch'] = int(started)
    row['deltaEval'], row['deltaSelect'] = [b-a for a,b in zip(before,counters())]
    row['resources'] = {}
    for line in lines.splitlines():
        parts = line.split()
        if len(parts)<3: continue
        name = parts[0].split('H')[-1].removeprefix(PREFIX).removesuffix('-1')
        if parts[2]=='0B': continue
        row['resources'].setdefault(name,[]).append([float(parts[1].rstrip('%')),parts[2]])
    return row

def run():
    parser = argparse.ArgumentParser()
    parser.add_argument('out',type=Path)
    parser.add_argument('stages',nargs='+',help='article:100:10 etc.')
    parser.add_argument('--nodes',type=int,choices=(1,2),default=1)
    images = parser.add_mutually_exclusive_group()
    images.add_argument('--shared',action='store_true',help='Use the retained local shared 350 QPS image')
    images.add_argument('--baseline',action='store_true',help='Use the retained local pre-global image')
    args = parser.parse_args()
    for stage in args.stages:
        if not re.fullmatch(r'(article|auth|search|mixed|authHot|searchHot|single):[1-9]\d*:[1-9]\d*', stage):
            parser.error('Invalid read-only stage')
        _, rate, seconds = stage.split(':')
        if int(rate)>2000 or int(seconds)>60:
            parser.error('Maximum 2000 QPS for 60 seconds per stage')
    if sum(int(s.split(':')[2]) for s in args.stages)>900:
        parser.error('Maximum 15 minutes per run')
    if not docker('context','inspect','--format','{{.Endpoints.docker.Host}}').startswith('unix://') or os.getenv('DOCKER_HOST'):
        raise SystemExit('Local Unix Docker context only')
    names = [CLIENT]+[PREFIX+n+'-1' for n in ('blog','auth','mysql','redis','elasticsearch')]
    # Pin the gateway image and never pull a service or run the app entrypoint in the driver.
    image_tag = PREFIX+'gateway:'+('before-global-b5464b7' if args.baseline else 'before-service-1fdbd00b' if args.shared else 'latest')
    # Don't attach load instances to the small subnet used for trusted Web ingress.
    overlay = f"services:\n  gateway:\n    image: {image_tag}\n    networks: !override [default]\n"
    available = docker('image','ls','--format','{{.Repository}}:{{.Tag}}').splitlines()
    client_image = PREFIX+'collab-engine:latest' if PREFIX+'collab-engine:latest' in available else 'node:24-bookworm-slim'
    if image_tag not in available or client_image not in available:
        raise SystemExit('Missing local images: check '+image_tag+' and '+client_image)
    owned = []
    with args.out.open('x') as out:
        try:
            owned.append(docker('run','--pull','never','-d','--rm','--network','easyjob-container_default','--name',CLIENT,'--entrypoint','sleep',client_image,'1800'))
            ip = docker('inspect',CLIENT,'--format','{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}')
            for i in range(args.nodes):
                name = 'ej-load-gw'+str(i+1)
                owned.append(docker(*COMPOSE,'-f','-','run','--pull','never','-d','--rm','--no-deps','--name',name,
                                    '-e','GATEWAY_TRUSTED_CLIENT_IP_PROXIES='+ip,'gateway',data=overlay).splitlines()[-1])
                names.append(name)
            for name in names[6:]:
                for _ in range(45):
                    if docker('inspect',name,'--format','{{.State.Health.Status}}')=='healthy': break
                    time.sleep(1)
                else: raise RuntimeError(name+' not ready')
            image = docker('inspect',names[6],'--format','{{.Image}}')
            for idx, stage in enumerate(args.stages):
                profile,rate,seconds = stage.split(':')
                r = sample(names,profile,int(rate),int(seconds),idx*829,args.nodes)
                r['image'] = image
                print(json.dumps(r,separators=(',',':')),file=out,flush=True)
                print(stage,r['results'],'p99',r['ms'][2],'skipped',r['skipped'],'dispatch99',r['dispatchMs'][2],flush=True)
                if sum(v for k,v in r['results'].items() if k not in ('200','429')) > int(rate)*int(seconds)*0.02:
                    raise RuntimeError('More than 2% errors, stopping')
        finally:
            for cid in reversed(owned):
                if re.fullmatch('[0-9a-f]{64}',cid):
                    subprocess.run(['docker','stop','-t','4',cid],stdout=subprocess.DEVNULL)
if __name__ == '__main__':
    run()
