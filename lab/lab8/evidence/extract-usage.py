"""Extract counters only, without conversation text or credentials.

Usage: python extract-usage.py MAIN_ROLLOUT REVIEW_ROLLOUT OUTPUT_JSON
"""
import json
import sys
from pathlib import Path


def read(path):
    rows = []
    for line in Path(path).open():
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass  # Active JSONL can end in an incomplete line.
    return rows


main, review = [read(path) for path in sys.argv[1:3]]
end = next(r for r in main if r.get('payload', {}).get('type') == 'task_complete')
start = next(r for r in main if r.get('payload', {}).get('type') == 'task_started')
cutoff = end['timestamp']
fields = ('input_tokens', 'cached_input_tokens', 'output_tokens',
          'reasoning_output_tokens', 'total_tokens')


def counters(rows):
    unique = {}
    for row in rows:
        if row.get('type') == 'token_usage_record' and row['timestamp'] <= cutoff:
            pl = row['payload']
            unique[pl['response_id']] = pl['usage']
    return {'responses': len(unique), **{
        field: sum(usage.get(field, 0) for usage in unique.values())
        for field in fields}}


def snapshot(row):
    pl = row['payload']
    return {'timestamp': row['timestamp'],
            'usage': pl['info']['total_token_usage'],
            'model_context_window': pl['info'].get('model_context_window'),
            'rate_limits': pl.get('rate_limits')}


m = counters(main)
r = counters(review)
events = [row for row in main
          if row.get('payload', {}).get('type') == 'token_count']
work = [row for row in events if row['timestamp'] <= cutoff]
assert all(m[field] == work[-1]['payload']['info']['total_token_usage'][field]
           for field in fields), 'Response totals differ from thread counters'
result = {
    'method': 'Sum unique token_usage_record.response_id per thread, bounded by first task_complete; cached/reasoning are subsets, not added twice.',
    'scope': 'Original lab8 development turn plus its independent reviewer; later questions and this extraction excluded.',
    'source_filenames': [Path(path).name for path in sys.argv[1:3]],
    'started_at': start['timestamp'], 'completed_at': cutoff,
    'main': m, 'reviewer': r,
    'combined': {field: m[field] + r[field] for field in fields},
    'first_recorded_limits_after_first_response': snapshot(work[0]),
    'development_end': snapshot(work[-1]),
    'latest_snapshot_at_extraction': snapshot(events[-1]),
    'money': None,
    'limitations': ['Rate limits are account snapshots, not exclusively attributable to this chat.', 'No monetary charge or tariff in the log.', 'No prospective token budget/pilot estimate was recorded during development.'],
}
Path(sys.argv[3]).write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
print(json.dumps({'main': m, 'reviewer': r, 'combined': result['combined'],
                  'started_at': result['started_at'], 'completed_at': cutoff},ensure_ascii=False))
