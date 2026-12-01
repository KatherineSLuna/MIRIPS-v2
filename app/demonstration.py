"""Explicit fictional projects; never selected by environment or normal startup."""
from __future__ import annotations
import csv
from pathlib import Path
from uuid import uuid4

DEMO_KEY='demonstration_project'
DEMO_VALUE='FICTIONAL_DATA_ONLY'
TITLE_PREFIX='FICTIONAL DEMONSTRATION RECORD '

def is_demo_project(project):
    return project is not None and project.get_meta(DEMO_KEY,'')==DEMO_VALUE

def reject_demo_rows_in_research(project,rows):
    if not is_demo_project(project) and any(str(row.get('title','')).startswith(TITLE_PREFIX) for row in rows):
        raise ValueError('Demonstration records cannot be imported into a research project. Open the separate demo project instead.')

def reject_demo_sources_in_research(project,sources):
    """Reject our marked examples before preserving any imported source file."""
    if is_demo_project(project):return
    marker=TITLE_PREFIX.encode('ascii')
    for source in sources:
        with Path(source.path).open('rb') as stream:
            tail=b''
            while chunk:=stream.read(65536):
                data=tail+chunk
                if marker in data:
                    raise ValueError('Demonstration records cannot be imported into a research project. Open the separate demo project instead.')
                tail=data[-len(marker):]

def create_demo_project(parent):
    """Create a new isolated folder, only after the user chooses Open demo project."""
    from .project import ReviewProject
    from .importer import SourceSpec
    folder=Path(parent).expanduser().resolve()/('MIRIPS_demo_'+uuid4().hex[:12])
    project=ReviewProject.create(folder,'Demonstration - FICTIONAL DATA','Fictional reviewer')
    project.set_meta(DEMO_KEY,DEMO_VALUE)
    project.set_eligibility_criteria('FICTIONAL DATA ONLY. Training workspace; not clinical evidence or an actual review.')
    source=folder/'FICTIONAL_DEMONSTRATION_ONLY.csv'
    with source.open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.writer(stream)
        writer.writerow(['Title','Authors','Publication Year','Journal/Book','Abstract'])
        for n in range(1,13):
            writer.writerow([TITLE_PREFIX+f'{n:02d}',f'Fictional author {n:02d}',2026,
                'Fictional demonstration source','Invented training record. Not a real publication or clinical evidence.'])
    project.append_search_batch(*project.prepare_corpus_sources([SourceSpec('Other',source,notes='DEMONSTRATION · FICTIONAL DATA')]))
    # The near-identical invented titles intentionally exercise duplicate checks.
    # Resolve only these generated examples; no real publication is adjudicated.
    for record in project.list_records('possible_duplicates'):
        project.resolve_duplicate(record['record_id'],'TREAT_AS_NEW','Generated fictional records, distinct by fixture design.')
    records=project.list_records('screening')
    project.save_screening_decision(records[0]['record_id'],'EXCLUDE','Fictional reviewer','POPULATION','Fictional training decision.')
    project.save_screening_decision(records[1]['record_id'],'INCLUDE','Fictional reviewer',comment='Fictional training decision.')
    return project
