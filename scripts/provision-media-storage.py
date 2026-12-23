"""Configure a dedicated loopback MinIO user. Copy committed objects only during explicit offline cutover."""
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys

import pymysql
import yaml

root = Path(__file__).resolve().parents[1]
media = root / 'var/media'
config = json.loads((media / 'minio-local.json').read_text())
runtime = root / 'temp/media-runtime.yml'
settings = yaml.safe_load(runtime.read_text())
bucket = 'easyjob-media'
account = 'easyjob-media-worker'
endpoint = 'http://127.0.0.1:19000'
mc = root / 'temp/media-bin/mc.exe'
admin = dict(os.environ, MC_HOST_ej=f"http://easyjob-local-admin:{config['root']}@127.0.0.1:19000")
worker = dict(os.environ, MC_HOST_ej=f"http://{account}:{config['secret']}@127.0.0.1:19000")


def command(*args, env=admin, stream=None):
    result = subprocess.run([mc, '--config-dir', root / 'temp/media-mc', *args], env=env,
                            stdout=stream or subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=300)
    if result.returncode:
        raise SystemExit('MinIO operation failed: ' + ' '.join(args[:2]) + ' (' + str(result.returncode) + ')')


def setup():
    command('mb', '--ignore-existing', 'ej/' + bucket)
    policy = root / 'temp/media-policy.json'
    policy.write_text(json.dumps({'Version': '2012-10-17', 'Statement': [
        {'Effect': 'Allow', 'Action': ['s3:ListBucket', 's3:GetBucketLocation', 's3:ListBucketMultipartUploads'],
         'Resource': ['arn:aws:s3:::' + bucket]},
        {'Effect': 'Allow', 'Action': ['s3:GetObject', 's3:PutObject', 's3:DeleteObject',
                                        's3:AbortMultipartUpload', 's3:ListMultipartUploadParts'],
         'Resource': ['arn:aws:s3:::' + bucket + '/*']}]}))
    command('admin', 'policy', 'create', 'ej', 'easyjob-media-rw', str(policy))
    command('admin', 'user', 'add', 'ej', account, config['secret'])
    command('admin', 'policy', 'attach', 'ej', 'easyjob-media-rw', '--user', account)
    command('ls', 'ej/' + bucket, env=worker)
    print('Private media bucket and restricted account ready.')


def migrate():
    if settings.get('MEDIA_STORAGE') == 'minio':
        raise SystemExit('Already on MinIO. Refusing to overwrite existing objects.')
    with socket.socket() as sock:
        if sock.connect_ex(('127.0.0.1', 8085)) == 0:
            raise SystemExit('Stop the local media worker before switching.')
    database = settings['MEDIA_DB_URL'].split('?')[0].rsplit('/', 1)[1]
    with pymysql.connect(host='127.0.0.1', user=settings['MEDIA_DB_USER'], password=settings['MEDIA_DB_PASSWORD'],
                         database=database) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT id, job_token, kind, status, received, hls FROM media_item WHERE status!='deleted' FOR UPDATE")
        copied = 0
        for key, token, kind, status, received, hls in cursor.fetchall():
            if status == 'processing' or not re.fullmatch('[a-f0-9]{32}', key):
                raise SystemExit('Finish processing before cutover.')
            if status == 'ready':
                if not re.fullmatch('[a-f0-9]{32}', token):
                    raise SystemExit('Invalid storage token')
                files = ['audio.m4a'] if kind == 'audio' else ['cover.jpg', 'video.mp4']
                if hls:
                    files += ['master.m3u8'] + [p.name for p in (media / 'objects' / key / token).glob('v*.*')]
                objects = [f'{key}/{token}/{name}' for name in files]
            elif status == 'failed':
                objects = [f'{key}/parts/{p.name}' for p in (media / 'objects' / key / 'parts').glob('*') if p.name.isdigit()]
            else:
                objects = [f'{key}/parts/{i}' for i in range((received + 4194303) // 4194304)]
            total = 0
            for name in objects:
                path = media / 'objects' / name
                target = 'ej/' + bucket + '/' + name
                with path.open('rb') as source:
                    digest = hashlib.file_digest(source, 'sha256').digest()
                command('cp', str(path), target, env=worker)
                with subprocess.Popen([mc, '--config-dir', root / 'temp/media-mc', 'cat', target], env=worker,
                                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
                    actual = hashlib.file_digest(process.stdout, 'sha256').digest()
                    if process.wait() or digest != actual:
                        raise SystemExit('Hash mismatch. Original files retained.')
                total += path.stat().st_size
                copied += 1
            cursor.execute('UPDATE media_item SET stored_bytes=%s WHERE id=%s', (total, key))
        connection.commit()
    settings.update(MEDIA_STORAGE='minio', MEDIA_MINIO_ENDPOINT=endpoint, MEDIA_MINIO_ACCESS_KEY=account,
                    MEDIA_MINIO_SECRET_KEY=config['secret'], MEDIA_MINIO_BUCKET=bucket)
    pending = runtime.with_suffix('.pending')
    pending.write_text(yaml.safe_dump(settings), encoding='utf-8')
    pending.replace(runtime)
    print('MinIO activated, files verified by SHA-256:', copied)


if __name__ == '__main__':
    if sys.argv[1:] == ['--setup']:
        setup()
    elif sys.argv[1:] == ['--migrate']:
        migrate()
    else:
        raise SystemExit('Specify --setup or --migrate.')
