from concurrent.futures import ThreadPoolExecutor

import bibtexparser
from fastapi.testclient import TestClient
import pytest
import rispy

from workbench.app import create_app
from workbench.reference_formats import normalize_doi


@pytest.fixture
def workspace(tmp_path):
    app = create_app(tmp_path, "test-secret")
    with TestClient(app, headers={"Authorization": "Bearer test-secret"}) as client:
        project = client.post("/api/projects", json={"name": "Bibliography"}).json()
        yield client, app, project["id"]


def payload(project_id, content, format="bibtex", **kwargs):
    return {"project_id": project_id, "content": content, "format": format, **kwargs}


BIB = r'''@string{venue = "Conference"}
@inproceedings{paper,
 title = {A {Nested} Study},
 author = {Doe, Jane and {Research Group}},
 year = {2025},
 booktitle = venue,
 doi = {https://doi.org/10.1234/ABC},
 pages = {11--21},
 abstract = {Line one.
Line two.},
 customfield = {Keep me},
 _custom = {Keep this too}
}'''


def test_bibtex_preview_import_export_roundtrip_and_metadata(workspace):
    client, _, project = workspace
    request = payload(project, BIB)
    preview = client.post('/api/references/import/preview', json=request)
    assert preview.status_code == 200, preview.text
    row = preview.json()['entries'][0]
    assert row['fields']['title'] == 'A {Nested} Study'
    assert row['fields']['venue'] == 'Conference'
    assert row['doi_normalized'] == '10.1234/abc'
    assert row['duplicates'] == [] and row['error'] is None
    assert client.get('/api/references').json() == []
    response = client.post('/api/references/import', json=request)
    assert response.status_code == 200, response.text
    saved = response.json()['results'][0]['reference']
    assert saved['bibliography']['entry']['pages'] == '11--21'
    exported = client.get('/api/references/export', params={'project_id':project, 'format':'bibtex'})
    assert exported.status_code == 200, exported.text
    bib = bibtexparser.loads(exported.text).entries[0]
    assert bib['ID'] == 'ref_' + saved['id'].replace('-', '')
    assert bib['customfield'] == 'Keep me' and bib['pages'] == '11--21'
    assert bib['_custom'] == 'Keep this too'
    ris = client.get('/api/references/export', params={'project_id':project, 'format':'ris'})
    parsed = rispy.loads(ris.text)[0]
    assert parsed['title'] == saved['title']
    second = client.post('/api/projects', json={'name':'Roundtrip'}).json()['id']
    result = client.post('/api/references/import', json=payload(second, ris.text, 'ris')).json()['results'][0]['reference']
    assert result['bibliography']['entry']['customfield'] == 'Keep me'
    assert result['doi_normalized'] == saved['doi_normalized']


def test_ris_multiline_repeated_authors_unknown_tags(workspace):
    client, _, project = workspace
    text = 'TY  - JOUR\nTI  - 中文论文\nAU  - Zhang, A\nAU  - Li, B\nPY  - 2024/01/02\nJO  - Journal\nDO  - doi:10.9999/ONE\nAB  - First line\n  Second line\nZZ  - preserved\nUR  - https://example.org/a\nUR  - https://example.org/b\nER  - \n'
    response = client.post('/api/references/import', json=payload(project,text,'ris'))
    assert response.status_code == 200, response.text
    saved = response.json()['results'][0]['reference']
    assert saved['authors'] == 'Zhang, A and Li, B' and saved['year'] == 2024
    exported = client.get('/api/references/export',params={'project_id':project,'format':'ris'})
    parsed = rispy.loads(exported.text)[0]
    assert parsed['unknown_tag']['ZZ'] == ['preserved']
    assert parsed['urls'] == ['https://example.org/a','https://example.org/b']
    # Alternate URLs remain in the preserved original fields even when the editable primary URL is used.
    reimport = client.post('/api/references/import/preview',json=payload(project,exported.text,'ris')).json()['entries'][0]
    assert reimport['bibliography']['entry']['urls'] == ['https://example.org/a','https://example.org/b']


def test_duplicate_skip_update_preserves_uuid_notes_and_version_conflicts(workspace):
    client, _, project = workspace
    first = client.post('/api/references',json={'project_id':project,'title':'Existing','doi':'DOI: 10.1234/abc','notes':'My notes','reading_status':'read'}).json()
    request = payload(project,BIB)
    preview = client.post('/api/references/import/preview',json=request).json()['entries'][0]
    assert preview['duplicates'][0]['id'] == first['id']
    assert client.post('/api/references/import',json=request).json()['results'][0]['status'] == 'skipped'
    decision = {'index':0,'action':'update','reference_id':first['id'],'version':first['version']}
    saved = client.post('/api/references/import',json={**request,'decisions':[decision]}).json()['results'][0]['reference']
    assert saved['id'] == first['id'] and saved['version'] == 2
    assert saved['notes'] == 'My notes' and saved['reading_status'] == 'read'
    assert saved['title'] == 'A {Nested} Study'
    conflict = client.post('/api/references/import',json={**request,'decisions':[decision]}).json()['results'][0]
    assert conflict['status'] == 'conflict'
    assert client.get(f"/api/references/{first['id']}").json() == saved


def test_repeated_file_doi_and_racing_creates_do_not_duplicate(workspace):
    client, _, project = workspace
    text = '@article{a,title={One},doi={10.1/A}}\n@article{b,title={Two},doi={https://doi.org/10.1/a}}'
    preview = client.post('/api/references/import/preview',json=payload(project,text)).json()['entries']
    assert preview[1]['duplicate_indices'] == [0]
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _:client.post('/api/references/import',json=payload(project,text)).json(), range(2)))
    assert sum(item['status'] == 'created' for response in responses for item in response['results']) == 1
    assert len(client.get('/api/references').json()) == 1


@pytest.mark.parametrize('format,text',[
 ('bibtex','@article{a,title={Good}}\n@article{b,title={Unclosed}'),
 ('ris','TY  - JOUR\nTI  - Missing end\n'),
 ('ris','TY  - JOUR\nTI  - Missing end\nTY  - JOUR\nTI  - Next\nER  - \n'),
 ('bibtex','nothing here'),
])
def test_malformed_input_is_rejected_before_writes(workspace,format,text):
    client,_,project=workspace
    assert client.post('/api/references/import',json=payload(project,text,format)).status_code == 422
    assert client.get('/api/references').json() == []


def test_invalid_row_partial_result_and_export_scope(workspace):
    client,_,project=workspace
    text = '@article{a,title={Good}}\n@article{b,doi={10.1/missingtitle}}'
    preview=client.post('/api/references/import/preview',json=payload(project,text)).json()['entries']
    assert preview[1]['error']
    response=client.post('/api/references/import',json=payload(project,text,decisions=[{'index':1,'action':'create'}])).json()['results']
    assert [entry['status'] for entry in response] == ['created','error']
    saved=response[0]['reference']
    other=client.post('/api/projects',json={'name':'Other'}).json()['id']
    assert client.get('/api/references/export',params={'project_id':other,'format':'bibtex','ids':saved['id']}).status_code == 404
    assert client.get('/api/references/export',params={'project_id':project,'format':'bibtex','ids':saved['id']}).status_code == 200


def test_batch_partial_conflict_and_project_authorization(workspace):
    client,app,project=workspace
    def create(title,project_id=project):
        return client.post('/api/references',json={'project_id':project_id,'title':title}).json()
    first,second=create('One'),create('Two')
    other=client.post('/api/projects',json={'name':'Other'}).json()['id']
    foreign=create('Other',other)
    client.put(f"/api/references/{first['id']}",json={'version':1,'notes':'Concurrent'})
    request={'project_id':project,'action':'reading_status','reading_status':'read','items':[{'id':row['id'],'version':1} for row in [first,second,foreign]]}
    results=client.post('/api/references/batch',json=request).json()['results']
    assert [row['status'] for row in results] == ['conflict','updated','error']
    assert client.get(f"/api/references/{first['id']}").json()['reading_status'] == 'unread'
    assert client.get(f"/api/references/{second['id']}").json()['reading_status'] == 'read'
    token=client.post(f'/api/projects/{project}/tokens',json={'name':'Reader','permissions':['read']}).json()['token']
    with TestClient(app,headers={'Authorization':f'Bearer {token}'}) as reader:
        assert reader.post('/api/references/batch',json=request).status_code == 403
        assert reader.post('/api/references/import/preview',json=payload(project,BIB)).status_code == 403
        assert reader.post('/api/references/import',json=payload(project,BIB)).status_code == 403
        assert reader.get('/api/references/export',params={'project_id':other,'format':'bibtex'}).status_code == 404
        assert reader.get('/api/references/export',params={'project_id':project,'format':'bibtex'}).status_code == 200
    trash=client.post('/api/references/batch',json={'project_id':project,'action':'trash','items':[{'id':second['id'],'version':2}]}).json()['results']
    assert trash[0]['status'] == 'trashed'
    assert client.get(f"/api/references/{second['id']}").status_code == 404


def test_normalized_doi_changes_on_manual_edit(workspace):
    client,_,project=workspace
    saved=client.post('/api/references',json={'project_id':project,'title':'A','doi':'https://DX.doi.org/10.1234/A%2FB'}).json()
    assert saved['doi_normalized'] == '10.1234/a/b'
    edited=client.put(f"/api/references/{saved['id']}",json={'version':1,'doi':''}).json()
    assert edited['doi_normalized'] == ''
    assert normalize_doi(' doi: 10.1234/A ') == '10.1234/a'


def test_ris_repeated_scalar_is_rejected_instead_of_losing_a_value(workspace):
    client,_,project=workspace
    response=client.post('/api/references/import',json=payload(project,'TY  - JOUR\nTI  - One\nTI  - Two\nER  - \n','ris'))
    assert response.status_code == 422
    assert client.get('/api/references').json() == []


def test_edited_special_characters_export_as_valid_records(workspace):
    client,_,project=workspace
    saved=client.post('/api/references',json={'project_id':project,'title':'Closing } and opening { and trailing {','notes':'First\nTY  - JOUR\nTI  - Text, not an extra record'}).json()
    bib=client.get('/api/references/export',params={'project_id':project,'format':'bibtex'})
    assert len(bibtexparser.loads(bib.text).entries) == 1
    ris=client.get('/api/references/export',params={'project_id':project,'format':'ris'})
    entries=rispy.loads(ris.text)
    assert len(entries) == 1 and entries[0]['title'] == saved['title']
    assert entries[0]['notes'] == saved['notes'].splitlines()


def test_crossref_export_retargets_stable_ids_and_subset_expands_parent_fields(workspace):
    client,_,project=workspace
    source='@proceedings{conf,title={Proceedings},year={2025},publisher={Publisher}}\n@inproceedings{paper,title={Child},author={Author},crossref={conf}}'
    imported=client.post('/api/references/import',json=payload(project,source))
    assert imported.status_code == 200, imported.text
    refs=[item['reference'] for item in imported.json()['results']]
    all_export=client.get('/api/references/export',params={'project_id':project,'format':'bibtex'})
    assert all_export.status_code == 200, all_export.text
    entries=bibtexparser.loads(all_export.text).entries
    child=next(entry for entry in entries if entry['title']=='Child')
    parent=next(entry for entry in entries if entry['title']=='Proceedings')
    assert child['crossref']==parent['ID']
    assert child['publisher']=='Publisher' and child['year']=='2025'
    assert all(not key.startswith('_') for entry in entries for key in entry)
    child_id=next(ref['id'] for ref in refs if ref['title']=='Child')
    selected=client.get('/api/references/export',params={'project_id':project,'format':'bibtex','ids':child_id})
    entry=bibtexparser.loads(selected.text).entries[0]
    assert 'crossref' not in entry and entry['publisher']=='Publisher'
    roundtrip=client.post('/api/references/import/preview',json=payload(project,all_export.text))
    assert roundtrip.status_code==200, roundtrip.text
    assert len(roundtrip.json()['entries'])==2


@pytest.mark.parametrize('metadata',[
 {'format':'bibtex','entry':{'pages':123}},
 {'format':'bibtex','entry':{'ENTRYTYPE':'article{bad'}},
 {'format':'bibtex','entry':{'bad}={injection':'value'}},
 {'format':'ris','entry':{'authors':'not a list'}},
 {'format':'ris','entry':{'unknown_tag':{'ER':['record boundary']}}},
])
def test_untrusted_roundtrip_metadata_cannot_break_exports(workspace,metadata):
    import base64
    import json
    client,_,project=workspace
    encoded=base64.urlsafe_b64encode(json.dumps(metadata).encode()).decode()
    source='@article{a,title={Normal},workbench_metadata={workbench:'+encoded+'}}'
    response=client.post('/api/references/import',json=payload(project,source))
    assert response.status_code==200,response.text
    saved=response.json()['results'][0]['reference']
    assert saved['bibliography']['entry']['title']=='Normal'
    for format in ['bibtex','ris']:
        exported=client.get('/api/references/export',params={'project_id':project,'format':format})
        assert exported.status_code==200,exported.text
        preview=client.post('/api/references/import/preview',json=payload(project,exported.text,format))
        assert preview.status_code==200,preview.text
        assert len(preview.json()['entries'])==1
