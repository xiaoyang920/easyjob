"""Provision only the local Java media schema and a dedicated local MySQL identity."""
import asyncio
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
from urllib.parse import quote

import pymysql
import yaml
from dotenv import dotenv_values
from auth_database_grants import grant_media, verify

ROOT = Path(__file__).resolve().parents[1]
AGENT = ROOT / 'services/python-agent'
sys.path.insert(0, str(AGENT))
from app.config import settings
from app.migrate import apply_product_features, db


async def migrate():
    await db.connect()
    try:
        await apply_product_features(db, '074_media.sql')
        await apply_product_features(db, '075_media_pipeline.sql')
        await apply_product_features(db, '085_video_channel.sql')
        await apply_product_features(db, '086_video_review_search.sql')
        await apply_product_features(db, '087_video_submissions.sql')
        await apply_product_features(db, '088_video_publication_status.sql')
        await apply_product_features(db, '089_video_analysis.sql')
    finally:
        await db.disconnect()


def main():
    if settings.MYSQL_HOST not in ('localhost', '127.0.0.1', '::1'):
        raise SystemExit('Local media provisioning requires a loopback database.')
    legacy = Path(os.getenv('MEDIA_DATA', ROOT / 'var/media')) / 'index.sqlite3'
    if legacy.exists():
        with sqlite3.connect(legacy.resolve().as_uri() + '?mode=ro', uri=True) as connection:
            if connection.execute('SELECT EXISTS(SELECT 1 FROM media)').fetchone()[0]:
                raise SystemExit('Existing SQLite library detected. Keep its files and migrate before switching storage.')
    target = ROOT / 'temp/media-runtime.yml'
    target.parent.mkdir(exist_ok=True)
    options = dict(host=settings.MYSQL_HOST, port=settings.MYSQL_PORT, database=settings.MYSQL_DB, autocommit=True)
    local = dotenv_values(AGENT / '.env.runtime.local')
    rsa = os.getenv('MYSQL_SERVER_RSA_PUBLIC_KEY') or local.get('MYSQL_SERVER_RSA_PUBLIC_KEY')
    jdbc = f'jdbc:mysql://{settings.MYSQL_HOST}:{settings.MYSQL_PORT}/{settings.MYSQL_DB}?useSSL=false&serverTimezone=UTC&characterEncoding=utf8'
    if rsa:
        options['server_public_key'] = Path(rsa).read_bytes()
        jdbc += '&serverRSAPublicKeyFile=' + quote(rsa, safe='')
    else:
        jdbc += '&allowPublicKeyRetrieval=true'
    if not target.exists() and (ROOT / 'var/media/minio-local.json').exists():
        raise SystemExit('Restore temp/media-runtime.yml before starting managed MinIO. Refusing local fallback.')
    if not target.exists():
        config = {'MEDIA_DB_URL': jdbc, 'MEDIA_DB_USER': 'ej_media_' + secrets.token_hex(6),
                  'MEDIA_DB_PASSWORD': secrets.token_urlsafe(36), 'REDIS_HOST': settings.REDIS_HOST,
                  'REDIS_PORT': settings.REDIS_PORT, 'REDIS_PASSWORD': settings.REDIS_PASSWORD or ''}
        with target.open('x', encoding='utf-8') as file:
            yaml.safe_dump(config, file)
    config = yaml.safe_load(target.read_text(encoding='utf-8'))
    user, password = config['MEDIA_DB_USER'], config['MEDIA_DB_PASSWORD']
    if not re.fullmatch('ej_media_[0-9a-f]{12}', user) or config['MEDIA_DB_URL'] != jdbc:
        raise SystemExit('Check the owned local media runtime configuration.')
    asyncio.run(migrate())
    with pymysql.connect(**options, user=settings.MYSQL_USER, password=settings.MYSQL_PASSWORD) as connection:
        with connection.cursor() as cursor:
            cursor.execute("CREATE USER IF NOT EXISTS %s@'localhost' IDENTIFIED BY %s", (user, password))
        grant_media(connection, settings.MYSQL_DB, user)
    with pymysql.connect(**options, user=user, password=password) as connection:
        verify(connection, 'media')
    print('Verified media migrations 074, 075, 085, 086, 087, 088, 089 and dedicated database grants.')


if __name__ == '__main__':
    main()
