"""Publish labeled synthetic results to a configured Research Workbench instance."""

from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import tempfile

from research_workbench import Client


# Static synthetic fixtures; the example requires only the SDK.
SYNTHETIC_PNG = 'iVBORw0KGgoAAAANSUhEUgAAAUAAAACgCAIAAADywSLLAAAB9ElEQVR4nO3TQQ2AMBAAwbOGCEQgp14whJN64NNsMskI2M/O9XxA1BwvAH4zMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMYQaGMANDmIEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMYQaGMANDmIEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMYQaGMANDmIEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIWzudwFRBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMYQaGMANDmIEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMYQaGMANDmIEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMIMDGEGhjADQ5iBIczAEGZgCDMwhBkYwgwMYQaGMANDmIEhzMAQZmAIMzCEGRjCDAxhBoYwA0OYgSHMwBBmYAgzMIQZGMI2OLeGZ8mCplEAAAAASUVORK5CYII='
SYNTHETIC_PDF = 'JVBERi0xLjQKMSAwIG9iago8PCAvVHlwZSAvQ2F0YWxvZyAvUGFnZXMgMiAwIFIgPj4KZW5kb2JqCjIgMCBvYmoKPDwgL1R5cGUgL1BhZ2VzIC9LaWRzIFszIDAgUl0gL0NvdW50IDEgPj4KZW5kb2JqCjMgMCBvYmoKPDwgL1R5cGUgL1BhZ2UgL1BhcmVudCAyIDAgUiAvTWVkaWFCb3ggWzAgMCA1MDAgMTYwXSAvUmVzb3VyY2VzIDw8IC9Gb250IDw8IC9GMSA0IDAgUiA+PiA+PiAvQ29udGVudHMgNSAwIFIgPj4KZW5kb2JqCjQgMCBvYmoKPDwgL1R5cGUgL0ZvbnQgL1N1YnR5cGUgL1R5cGUxIC9CYXNlRm9udCAvSGVsdmV0aWNhID4+CmVuZG9iago1IDAgb2JqCjw8IC9MZW5ndGggNjkgPj4Kc3RyZWFtCkJUIC9GMSAxOCBUZiA0MCAxMDAgVGQgKFNZTlRIRVRJQyBXb3JrYmVuY2ggYWNjZXB0YW5jZSBmaXh0dXJlKSBUaiBFVAplbmRzdHJlYW0KZW5kb2JqCnhyZWYKMCA2CjAwMDAwMDAwMDAgNjU1MzUgZiAKMDAwMDAwMDAwOSAwMDAwMCBuIAowMDAwMDAwMDU4IDAwMDAwIG4gCjAwMDAwMDAxMTUgMDAwMDAgbiAKMDAwMDAwMDI0MSAwMDAwMCBuIAowMDAwMDAwMzExIDAwMDAwIG4gCnRyYWlsZXIKPDwgL1NpemUgNiAvUm9vdCAxIDAgUiA+PgpzdGFydHhyZWYKNDMwCiUlRU9GCg=='


def publish_examples(client: Client, project_id: str) -> dict:
    """Create local deterministic fixtures; no model or paid experiment calls."""
    results = {}
    columns = [{'key': 'variant', 'type': 'string'}, {'key': 'score', 'type': 'number'},
               {'key': 'success', 'type': 'boolean'}]
    rows = [{'variant': variant, 'score': score, 'success': score >= .7}
            for variant, scores in [('baseline', [.5, .6, .7]), ('candidate', [.7, .8, .9])]
            for score in scores]
    with tempfile.TemporaryDirectory(prefix='workbench-synthetic-') as directory:
        assets = Path(directory)
        csv_path = assets / 'synthetic.csv'
        csv_path.write_text('variant,score,success\n' + ''.join(
            f"{row['variant']},{row['score']},{str(row['success']).lower()}\n" for row in rows), encoding='utf-8')
        json_path = assets / 'synthetic.json'
        json_path.write_text(json.dumps(rows), encoding='utf-8')
        image_path = assets / 'synthetic-colors.png'
        image_path.write_bytes(base64.b64decode(SYNTHETIC_PNG))
        pdf_path = assets / 'synthetic-report.pdf'
        pdf_path.write_bytes(base64.b64decode(SYNTHETIC_PDF))
        with client.run(project_id, '[SYNTHETIC] General result acceptance', total=6,
                        config={'synthetic': True, 'purpose': 'general-results-acceptance', 'seed': 0}) as run:
            run.log_records([{'sample_id': f'synthetic-{i}', 'y_true': i % 2 == 0,
                              'y_pred': i % 3 == 0, 'score': .8 if i % 3 == 0 else .2,
                              'native_score': row['score']} for i, row in enumerate(rows)])
            for step, score in enumerate([.4, .5, .55, .65, .75]):
                run.log_metrics({'synthetic_accuracy': score}, step=step)
            results['metrics'] = run.log_result_metrics('scores', '[SYNTHETIC] Math scores',
                {'accuracy': .75, 'unsampled': None}, directions={'accuracy': 'maximize'},
                metadata={'synthetic': True}, expected_revision=0)
            results['table'] = run.log_table('ablation', '[SYNTHETIC] Ablation samples', rows,
                                             columns=columns, expected_revision=0)
            results['aggregate'] = run.aggregate_result(results['table']['id'],
                revision=results['table']['revision'], key='ablation-stats', title='[SYNTHETIC] Mean and CI95',
                group_by=['variant'], aggregations=[
                    {'column': 'score', 'op': 'count', 'as': 'n'},
                    {'column': 'score', 'op': 'mean', 'as': 'mean'},
                    {'column': 'score', 'op': 'std', 'as': 'std'},
                    {'column': 'score', 'op': 'ci95_low', 'as': 'ci95_low'},
                    {'column': 'score', 'op': 'ci95_high', 'as': 'ci95_high'},
                    {'column': 'success', 'op': 'rate', 'as': 'success_rate'}])
            results['chart'] = run.log_chart('curve', '[SYNTHETIC] Five rounds', [
                {'name': 'baseline', 'points': [{'x': step, 'y': value} for step, value in enumerate([.4, .5, None, .6, .65])]},
                {'name': 'candidate', 'points': [{'x': step, 'y': value} for step, value in enumerate([.4, .5, .55, .65, .75])]},
            ], x_label='Round', y_label='Score')
            results['text'] = run.log_text('notes', '[SYNTHETIC] Notes',
                '## Synthetic acceptance data\nDeterministic fixtures for result rendering.', format='markdown')
            results['image'] = run.log_image('image', '[SYNTHETIC] Image', image_path,
                                             caption='Synthetic color fixture; no experimental claim.')
            results['csv_import'] = run.import_table('csv-import', '[SYNTHETIC] CSV import', csv_path)
            results['json_import'] = run.import_table('json-import', '[SYNTHETIC] JSON import', json_path)
            for name, path in [('csv_file', csv_path), ('json_file', json_path), ('pdf_file', pdf_path)]:
                results[name] = run.log_file(name, f'[SYNTHETIC] {path.name}', path)
            run.heartbeat(stage='Synthetic fixtures complete', completed=6, cost_usd=0,
                          input_tokens=0, output_tokens=0)
        frozen = results['text']
        completed_note = client.get_result(frozen['id'])
        updated = run.log_text('notes', '[SYNTHETIC] Notes',
            '## Synthetic acceptance data\nRevision two, published after completion.',
            format='markdown', expected_revision=completed_note['revision'])
        fixed = client.get_result(frozen['id'], revision=frozen['revision'])
        latest = client.get_result(frozen['id'])
        assert fixed['payload'] == frozen['payload']
        assert latest['revision'] == updated['revision'] > fixed['revision']
        repeat = run.log_text('notes', '[SYNTHETIC] Notes', updated['payload']['text'], format='markdown')
        assert repeat['revision'] == updated['revision']
        versions = client.revisions(frozen['id'])
        assert {fixed['revision'], updated['revision']} <= {item['revision'] for item in versions}
        results['text_updated'] = latest
        listed = client.list_results(project_id, run_id=run.id, limit=200)
        assert {item['id'] for item in results.values()} <= {item['id'] for item in listed}
        return {'synthetic': True, 'project_id': project_id, 'run_id': run.id,
                'results': {key: {'id': result['id'], 'revision': result['revision'], 'kind': result['kind']}
                            for key, result in results.items()}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-id', default=os.environ.get('WORKBENCH_PROJECT_ID'))
    parser.add_argument('--output', type=Path, help='Write result IDs and fixed revisions as JSON')
    args = parser.parse_args()
    if not args.project_id:
        parser.error('--project-id or WORKBENCH_PROJECT_ID is required')
    with Client.from_env() as client:
        manifest = publish_examples(client, args.project_id)
    output = json.dumps(manifest, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(output + '\n', encoding='utf-8')
    print(output)


if __name__ == '__main__':
    main()
