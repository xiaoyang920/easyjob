#!/usr/bin/env bash
# Install just our own cron block and preserve other user jobs.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
[[ "$PWD" == "$HOME/easyjob" && -f deploy/compose.public.yml ]]
state=$HOME/.local/state/easyjob
mkdir -p "$state"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
if ! crontab -l >"$tmp/old" 2>"$tmp/err"; then
    grep -q 'no crontab' "$tmp/err" || { cat "$tmp/err" >&2; exit 1; }
fi
cp "$tmp/old" "$state/crontab.before-$(date -u +%Y%m%dT%H%M%S)"
sed '/^# BEGIN easyjob operations$/,/^# END easyjob operations$/d' "$tmp/old" > "$tmp/new"
cat >> "$tmp/new" <<'CRON'
# BEGIN easyjob operations
MAILTO=""
17 4 * * * umask 077 && cd "$HOME/easyjob" && bash deploy/ops/backup.sh > "$HOME/.local/state/easyjob/backup-last.log" 2>&1
37 3 * * 0 umask 077 && docker builder prune -f --filter until=168h > "$HOME/.local/state/easyjob/builder-last.log" 2>&1
*/10 * * * * umask 077 && cd "$HOME/easyjob" && timeout 80 bash deploy/ops/check.sh > "$HOME/.local/state/easyjob/check-last.log" 2>&1
# END easyjob operations
CRON
crontab "$tmp/new"
