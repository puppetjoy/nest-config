"""Run python3 files/nest-overview.py after changing backup POLICY or queries.

Keep layout in Grafana JSON. Materialize exact PromQL there so the desk
proxy can continue to allow only literal provisioned dashboard queries.
"""
import json
from pathlib import Path
import runpy

HERE = Path(__file__).parent
POLICY = runpy.run_path(str(HERE / 'backup-health.py'))['POLICY']
JOB = '{job="monitoring/backup-health"}'


def metric(name):
    return 'nest_backup_' + name + JOB


def label(expr, key, value, source='producer', pattern='.*'):
    return f'label_replace({expr},\n  "{key}", "{value}", "{source}", "{pattern}")'


# Match collect() in backup-health.py. The policy floor keeps names and order
# even through a complete outage. Include new live expectations immediately.
producers = {}
files = []
for name, (namespace, _, _, budget) in POLICY.items():
    key = name + '-backup' if budget else 'gitlab-cnpg-backup'
    producer = f'{namespace}/{key}'
    service = name.removesuffix('-test')
    title = {'gitlab': 'GitLab', 'gitlab-cnpg': 'GitLab DB'}.get(service) or service.title()
    producers[producer] = title + (' · Test' if namespace == 'test' else '')
    if budget:
        files.append(producer)


def floor(keys):
    return ' or\n  '.join(label('vector(1)', 'producer', k) for k in sorted(keys))


expected = metric('expected')
roster = f'({floor(producers)} or group by(producer) ({expected}))'
scan = metric('scan_seconds')
current = f"""min(up{JOB}) == 1 and count(up{JOB}) == 1
  and time() - max({scan}) >= 0 and time() - max({scan}) <= 1200"""
state = metric('state')
success = metric('success_seconds')
published = metric('published_seconds')
limit = metric('freshness_limit_seconds')
failures = metric('failures_since_success')
problems = 'stale|missing|blocked|repeated_failure|suspended|missing_schedule|observation_failed'
# Codes match panel 1 mappings. A first failed run while the previous
# success is still fresh is a warning, not a change to paging policy.
warning = f"""{failures} == 1 or {metric('retention_overdue')} == 1
    or {metric('scheduled_interval_seconds')} != {metric('cadence_seconds')}
    or {metric('deadline_seconds')[:-1]},producer!="default/gitlab-backup"}} != {metric('runtime_budget_seconds')}
    or {metric('deadline_seconds')[:-1]},producer="default/gitlab-backup"}} != 21600
    or {metric('active_seconds')[:-1]},producer="default/gitlab-backup"}} > {metric('runtime_budget_seconds')}"""
healthy = f"""nest_backup:status{{reason="healthy"}} == 1 and on(producer,reason) {state} == 1
    and on(producer) ({success} > 0 and {success} <= time() and time() - {success} <= {limit})
    and on(producer) ({published} > 0 and {published} <= time() and time() - {published} <= {limit})
    and on(producer) ({failures} >= 0 and {failures} < 2)"""
status = f"""(
  4 * group by(producer) (nest_backup:status{{reason=~"{problems}"}} == 1
    or {state[:-1]},reason=~"{problems}"}} == 1 or {failures} >= 2)
  or 2 * group by(producer) (nest_backup:status{{reason="maintenance"}} == 1 and on(producer,reason) {state} == 1)
  or ((3 * group by(producer) ({warning})
    or group by(producer) ({expected})) and on(producer) ({healthy}))
) and on(producer) {expected} == 1
  and on(producer) (count by(producer) ({state} == 1) == 1)
  and on(producer) (count by(producer) (nest_backup:status == 1) == 1)
  and on(producer) (time() - timestamp(nest_backup:status) <= 120)
  and on() ({current})"""
# Keep the left-hand inventory order, independent of severity or success age.
codes = f'{roster} * on(producer) group_left() (({status}) or 0 * {roster})'
age = f'max by(producer) (time() - ({success} > 0 and {success} <= time()))'
minutes = label(f'count_values by(producer) ("age", floor(({age} < 3600) / 60))', 'age', '$1 min', 'age', '(.+)')
hours = label(f'count_values by(producer) ("age", floor(({age} >= 3600) / 360) / 10)', 'age', '$1 hr', 'age', '(.+)')
unknown = label(roster, 'age', '—')
rows = label(f'{codes} * on(producer) group_left(age) ({minutes} or {hours} or on(producer) {unknown})', 'name', '$1', 'producer', '(.+)')
for producer, title in producers.items():
    rows = label(rows, 'name', title, 'producer', producer)
summary = f'count_values("code", {codes})'
for i, text in enumerate(['unknown', 'healthy', 'maintenance', 'warning', 'problem']):
    summary = label(summary, 'state', text, 'code', str(i))

# Require matching producer sets, not just matching counts. Never substitute
# zero for a missing measurement or sum a partial file inventory.
flag = metric('allocation_expected')
allocated = metric('allocated_bytes')
measured = metric('measured_seconds')
total = f"""sum({allocated} >= 0)
  and ({current})
  and count({flag} == 1) == count({allocated})
  and count({flag} == 1) == count({measured})
  unless on() (({floor(set(producers) - set(files))}) and on(producer) {flag} == 1)
  unless on() (({floor(files)}) unless on(producer) {flag} == 1)
  unless on() ({expected} == 1 unless ({flag} == 0 or {flag} == 1))
  unless on() ({flag} unless {expected} == 1)
  unless on() ({flag} == 1 unless {allocated} >= 0)
  unless on() ({flag} == 1 unless (time() - {measured} >= 0 and time() - {measured} <= 21600))"""
queries = {
    1: rows,
    2: f'sort_desc({summary})',
    3: f'(max({scan}) * 1000 and ({current})) or vector(0)',
    7: f'min({metric("available_bytes")}) and ({current})',
    8: f'({total}) or vector(-1)',
    10: f'({total}) or vector(0/0)',  # explicit gaps before converting time to elapsed hours
}
if __name__ == '__main__':
    path = HERE / 'nest-overview.json'
    dashboard = json.loads(path.read_text())
    for panel in dashboard['panels']:
        panel['targets'][0]['expr'] = queries[panel['id']]
    path.write_text(json.dumps(dashboard, indent=2, ensure_ascii=False) + '\n')
