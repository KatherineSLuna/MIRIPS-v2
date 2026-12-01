"""Descriptive selection accounting, never an automatically certified PRISMA.

Counts concern local bibliographic record IDs, not independent clinical studies.
Dates filter the current state's own evidence timestamp, not updated_at.
"""
from __future__ import annotations
import csv
import json
from collections import Counter
from datetime import date
from pathlib import Path

from .corpus_project import is_new_evidence_eligible
from .localisation import reason_label


def selection_overview(project, *, stage='all', source='', since='', until=''):
    if stage not in {'all', 'screening', 'retrieval', 'fulltext'}:
        raise ValueError('Invalid stage')
    for value in (since, until):
        if value:
            date.fromisoformat(value)
    if since and until and since > until:
        raise ValueError('The start date must precede the end date.')
    with project.connection() as db:
        records = [dict(r) for r in db.execute('SELECT * FROM records ORDER BY record_id')]
        historical = [dict(r) for r in db.execute('SELECT * FROM historical_records ORDER BY record_id')]
        imports = [dict(r) for r in db.execute('SELECT * FROM imports ORDER BY import_id')]
    all_sources = sorted({s.strip() for r in records + historical for s in r.get('source_databases','').split('|') if s.strip()})
    def source_matches(r):
        return not source or source in [s.strip() for s in r.get('source_databases', r.get('source_database','')).split('|')]
    def dated(value):
        return not (since or until) or bool(value and (not since or value[:10] >= since) and (not until or value[:10] <= until))
    def selected(which, value):
        return stage in {'all', which} and dated(value)
    metrics = Counter({k:0 for k in (
        'local_record_ids','archived','possible_duplicate_unresolved','linked_previously_screened','screened_documented','confirmed_duplicate_links',
        'screening_include','screening_exclude','screening_uncertain','screening_skipped','screening_pending',
        'selected_for_retrieval','retrieval_attempt_documented','not_retrieved_closed','recovered_documented',
        'not_found_without_closure','assessed_documented','fulltext_include','fulltext_exclude','fulltext_uncertain')})
    warnings = []
    reasons = Counter()
    rows = []
    history_rows = project.selection_history()
    allowed_ids = set()
    catalog = {(s,r['reason_id']):r['label'] for s in ('screening','fulltext') for r in project.reason_options(s)}
    for historical_flag, universe in ((False, records),(True, historical)):
        for r in universe:
            if not source_matches(r):
                continue
            rid = r['record_id']
            allowed_ids.add(rid)
            active = not historical_flag and is_new_evidence_eligible(r)
            screening = r.get('screening_status','') if active else ''
            final = r.get('final_status','') if active else ''
            if not historical_flag and dated(r.get('created_at','')):
                metrics['local_record_ids'] += 1
                metrics['archived'] += bool(r.get('archived'))
                metrics['possible_duplicate_unresolved'] += r.get('duplicate_status') == 'POSSIBLE_DUPLICATE' and not r.get('duplicate_resolution')
                metrics['linked_previously_screened'] += r.get('duplicate_status') == 'ALREADY_SCREENED'
                metrics['confirmed_duplicate_links'] += r.get('duplicate_resolution') == 'EXISTING'
            if selected('screening',r.get('screening_date','')):
                metrics['screened_documented'] += screening in {'INCLUDE','EXCLUDE','UNCERTAIN'}
            for which,status,reason_field,date_field in (
                ('screening',screening,'exclusion_reason','screening_date'),
                ('fulltext',final,'final_exclusion_reason','final_date')):
                if which == 'screening' and status == 'PENDING' and selected(which,r.get('created_at','')):
                    metrics['screening_pending'] += 1
                if not active or not selected(which,r.get(date_field,'')):
                    continue
                label = status or ('PENDING' if which == 'fulltext' else '')
                if label:
                    metrics[which+'_'+label.lower()] += 1
                if status == 'EXCLUDE':
                    reason = r.get(reason_field,'') or 'NR_REASON_NOT_RECORDED'
                    reasons[(which,reason)] += 1
                    if reason == 'NR_REASON_NOT_RECORDED':
                        warnings.append({'record_id':rid,'issue':'HISTORICAL_EXCLUSION_WITHOUT_REASON','stage':which})
                if status and not r.get(date_field):
                    warnings.append({'record_id':rid,'issue':'DECISION_WITHOUT_DATE','stage':which})
            ft = r.get('fulltext_status','')
            sought = r.get('retrieval_sought_at','')
            closed = r.get('retrieval_closed_at','')
            recovered = ft == 'OBTAINED' and bool(r.get('fulltext_path') or r.get('fulltext_source'))
            assessed_at = r.get('fulltext_assessed_at','') or (r.get('final_date','') if final in {'INCLUDE','EXCLUDE','UNCERTAIN'} else '')
            if selected('retrieval',r.get('screening_date','')):
                metrics['selected_for_retrieval'] += active and screening in {'INCLUDE','UNCERTAIN'}
            if selected('retrieval',sought):
                metrics['retrieval_attempt_documented'] += bool(sought)
            if selected('retrieval',closed):
                metrics['not_retrieved_closed'] += bool(closed) and ft == 'NOT_FOUND' and bool(sought)
            if selected('retrieval',r.get('fulltext_date','')):
                metrics['recovered_documented'] += recovered
                metrics['not_found_without_closure'] += ft == 'NOT_FOUND' and not closed
            if selected('fulltext',assessed_at):
                metrics['assessed_documented'] += bool(assessed_at)
            if final and not recovered:
                warnings.append({'record_id':rid,'issue':'FINAL_DECISION_WITHOUT_CURRENT_RECOVERY_EVIDENCE','stage':'fulltext'})
            if closed and recovered:
                warnings.append({'record_id':rid,'issue':'RECOVERED_AFTER_RETRIEVAL_CLOSURE_HISTORY_RETAINED','stage':'retrieval'})
            if recovered and not assessed_at:
                disposition = 'RECOVERED_NOT_ASSESSED'
            elif final in {'INCLUDE','EXCLUDE','UNCERTAIN'}:
                disposition = 'FT_'+final
            elif closed and sought and ft == 'NOT_FOUND':
                disposition = 'SOUGHT_NOT_RETRIEVED_CLOSED'
            elif sought:
                disposition = 'RETRIEVAL_ATTEMPT_WITHOUT_FINAL_DISPOSITION'
            elif screening in {'INCLUDE','UNCERTAIN'}:
                disposition = 'SELECTED_NO_ATTEMPT_DOCUMENTED'
            else:
                disposition = 'NO_FT_TRANSITION_DOCUMENTED'
            rows.append({**r,'is_historical_index':historical_flag,'active_new_record':active,'documented_disposition':disposition})
    raw = sum(int(r['records_retrieved']) for r in imports if r.get('source_database') != 'HISTORICAL' and source_matches(r) and dated(r.get('retrieval_date','')))
    metrics['imported_occurrences'] = raw
    reason_rows = []
    for (which,reason),count in sorted(reasons.items()):
        denominator = metrics[which+'_exclude']
        reason_rows.append({'stage':which,'reason_id':reason,'label':reason_label(reason,catalog.get((which,reason),reason)),'count':count,
                            'denominator_confirmed_stage_exclusions':denominator,'percent':round(100*count/denominator,2) if denominator else None})
    filtered_history = [r for r in history_rows if r['record_id'] in allowed_ids and (stage == 'all' or r['stage'] == stage) and dated(r['created_at'])]
    return {'project':project.name,'unit':'LOCAL_BIBLIOGRAPHIC_RECORD_ID_NOT_INDEPENDENT_STUDY',
            'filters':{'stage':stage,'source':source,'since':since,'until':until},
            'date_policy':'Current states filtered by their own event date; not a historical as-of reconstruction.',
            'metrics':dict(metrics),'reasons':reason_rows,'records':rows,'events':filtered_history,'warnings':warnings,'sources':all_sources,
            'limitations':['Selected for retrieval is not an actual attempt. NOT_FOUND without documented closure is not final non-retrieval.',
                           'Legacy events are retained in activity, not fabricated as new selection_events.',
                           'Multi-source views overlap and must not be added. No independent study count is inferred.',
                           'Record export is the source-filtered inventory; stage/date filters apply to metrics and events, not removal of inventory rows.',
                           'Descriptive selection accounting, not a certified PRISMA flow.']}


def export_overview(report, destination):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    path = destination/'screening_overview.json'
    path.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    tables = {'metrics':[{'metric':k,'count':v} for k,v in sorted(report['metrics'].items())],
              'reasons':report['reasons'],'records':report['records'],'events':report['events'],'warnings':report['warnings']}
    for name, rows in tables.items():
        fields = list(dict.fromkeys(k for r in rows for k in r)) or ['no_rows']
        with (destination/('screening_'+name+'.csv')).open('w',encoding='utf-8-sig',newline='') as handle:
            writer = csv.DictWriter(handle,fieldnames=fields)
            writer.writeheader()
            # Prevent formula execution in spreadsheet programs; JSON is literal.
            writer.writerows({k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@')) else v) for k,v in r.items()} for r in rows)
    return path
