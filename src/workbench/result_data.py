import csv
import json
import re
from io import StringIO
from math import isfinite, sqrt
from statistics import mean, median, stdev

from fastapi import HTTPException
from pydantic import ValidationError
from scipy.stats import t

from .result_schemas import TablePayload

MAX_IMPORT_BYTES = 16 * 1024 * 1024


def validate_table(payload):
    try:
        return TablePayload.model_validate(payload).model_dump(mode='json')
    except ValidationError as exc:
        raise HTTPException(422, str(exc)) from None


def csv_number(value):
    if re.fullmatch(r"[+-]?(?:0|[1-9][0-9]*)", value):
        number = int(value)
        if abs(number) > 2**53 - 1:
            raise ValueError("Integer identifier exceeds exact numeric precision")
        return number
    if re.fullmatch(r"[+-]?(?:(?:0|[1-9][0-9]*)?\.[0-9]+|(?:0|[1-9][0-9]*)(?:\.[0-9]*)?[eE][+-]?[0-9]+)", value):
        number = float(value)
        if isfinite(number):
            return number
    raise ValueError("Preserve the original text")


def infer_table(rows, keys=None, *, csv_values=False):
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise HTTPException(422, 'Table JSON must contain an array of row objects')
    if len(rows) > 10000:
        raise HTTPException(422, 'Table exceeds 10000 rows')
    keys = keys if keys is not None else list(dict.fromkeys(key for row in rows for key in row))
    if not keys or len(keys) > 100 or len(keys) * len(rows) > 250000:
        raise HTTPException(422, 'Table requires 1–100 columns and at most 250000 cells')
    columns = []
    for key in keys:
        values = [row.get(key) for row in rows if row.get(key) is not None]
        kind = 'string'
        if csv_values and values:
            if all(value.lower() in ('true', 'false') for value in values):
                kind = 'boolean'
                for row in rows:
                    if row.get(key) is not None:
                        row[key] = row[key].lower() == 'true'
            else:
                try:
                    converted = [csv_number(row[key]) if row.get(key) is not None else None for row in rows]
                    kind = 'number'
                    for row, number in zip(rows, converted):
                        row[key] = number
                except (ValueError, OverflowError):
                    pass
        elif values:
            if all(type(value) is bool for value in values):
                kind = 'boolean'
            elif all(type(value) in (int, float) for value in values):
                kind = 'number'
            elif not all(type(value) is str for value in values):
                raise HTTPException(422, f'Column {key} contains mixed or unsupported types')
        columns.append({'key': key, 'type': kind})
    return validate_table({'columns': columns, 'rows': rows})


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate JSON field: {key}')
        result[key] = value
    return result


def parse_table(content, filename):
    if len(content) > MAX_IMPORT_BYTES:
        raise HTTPException(413, 'Table import exceeds 16 MiB')
    try:
        text = content.decode('utf-8-sig')
        if filename.lower().endswith('.csv'):
            reader = csv.reader(StringIO(text, newline=''), strict=True)
            keys = next(reader, [])
            if not keys or any(not key.strip() for key in keys) or len(set(keys)) != len(keys):
                raise HTTPException(422, 'CSV requires unique, nonempty column headers')
            rows = []
            for values in reader:
                if len(values) != len(keys):
                    raise HTTPException(422, 'CSV row width does not match its headers')
                rows.append(dict(zip(keys, [value if value != '' else None for value in values])))
                if len(rows) > 10000:
                    raise HTTPException(422, 'Table exceeds 10000 rows')
            return infer_table(rows, keys, csv_values=True)
        if not filename.lower().endswith('.json'):
            raise HTTPException(422, 'Import requires a CSV or JSON file')
        payload = json.loads(text, object_pairs_hook=unique_object)
        if isinstance(payload, dict):
            return validate_table(payload)
        return infer_table(payload)
    except (UnicodeDecodeError, ValueError, csv.Error, OverflowError, RecursionError) as exc:
        raise HTTPException(422, f'Invalid table file: {exc}') from None


def table_csv(payload):
    stream = StringIO(newline='')
    writer = csv.writer(stream)

    def safe(value):
        if isinstance(value, str) and (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(('=', '+', '-', '@'))):
            return "'" + value
        return value

    keys = [column['key'] for column in payload['columns']]
    writer.writerow([safe(key) for key in keys])
    for row in payload['rows']:
        writer.writerow([safe(row[key]) for key in keys])
    return stream.getvalue()


def aggregate_table(payload, recipe):
    columns = {column['key']: column for column in payload['columns']}
    group_by = recipe.group_by
    aliases = [aggregation.alias for aggregation in recipe.aggregations]
    if len(set(group_by)) != len(group_by) or len(set(group_by + aliases)) != len(group_by + aliases):
        raise HTTPException(422, 'Grouping and output column names must be unique')
    if any(key not in columns for key in group_by):
        raise HTTPException(422, 'Unknown grouping column')
    for aggregation in recipe.aggregations:
        column = columns.get(aggregation.column)
        if column is None:
            raise HTTPException(422, f'Unknown aggregation column: {aggregation.column}')
        allowed = ('number', 'boolean') if aggregation.op == 'rate' else ('number',)
        if aggregation.op != 'count' and column['type'] not in allowed:
            raise HTTPException(422, f'{aggregation.op} requires a numeric column (rate also accepts boolean)')
    groups = {} if group_by else {(): []}
    for row in payload['rows']:
        groups.setdefault(tuple(row[key] for key in group_by), []).append(row)
    rows = []
    for group, records in groups.items():
        row = dict(zip(group_by, group))
        for aggregation in recipe.aggregations:
            values = [record[aggregation.column] for record in records if record[aggregation.column] is not None]
            op = aggregation.op
            if op == 'count':
                value = len(values)
            elif not values:
                value = None
            elif op == 'rate':
                if any(value not in (0, 1) for value in values):
                    raise HTTPException(422, 'Rate requires boolean or 0/1 values')
                value = mean(values)
            elif op == 'std':
                value = stdev(values) if len(values) > 1 else None
            elif op in ('ci95_low', 'ci95_high'):
                width = float(t.ppf(.975, len(values) - 1)) * stdev(values) / sqrt(len(values)) if len(values) > 1 else None
                value = mean(values) + (-width if op == 'ci95_low' else width) if width is not None else None
            else:
                value = {'mean': mean, 'median': median, 'min': min, 'max': max, 'sum': sum}[op](values)
            if value is not None and not isfinite(value):
                raise HTTPException(422, 'Aggregation exceeds supported numeric range')
            row[aggregation.alias] = value
        rows.append(row)
    return validate_table({'columns': [columns[key] for key in group_by] + [
        {'key': name, 'type': 'number'} for name in aliases
    ], 'rows': rows})
