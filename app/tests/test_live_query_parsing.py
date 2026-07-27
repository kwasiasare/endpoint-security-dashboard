"""Unit tests for app.data.live.rows_from_table — parsing a Log Analytics
query result table into row dicts, without the azure-monitor-query SDK or
any network access.
"""
from __future__ import annotations

from app.data.live import rows_from_table


class FakeColumn:
    def __init__(self, name: str):
        self.name = name


class FakeTable:
    def __init__(self, columns: list[str], rows: list[list]):
        self.columns = [FakeColumn(c) for c in columns]
        self.rows = rows


def test_rows_from_table_maps_columns_to_values():
    table = FakeTable(
        columns=["TimeGenerated", "Compliant", "CompliancePercentage"],
        rows=[
            ["2026-07-27T00:00:00Z", 100, 91.5],
            ["2026-07-27T01:00:00Z", 102, 92.1],
        ],
    )

    rows = rows_from_table(table)

    assert rows == [
        {"TimeGenerated": "2026-07-27T00:00:00Z", "Compliant": 100, "CompliancePercentage": 91.5},
        {"TimeGenerated": "2026-07-27T01:00:00Z", "Compliant": 102, "CompliancePercentage": 92.1},
    ]


def test_rows_from_table_handles_empty_rows():
    table = FakeTable(columns=["A", "B"], rows=[])

    assert rows_from_table(table) == []


def test_rows_from_table_handles_plain_string_columns():
    # azure-monitor-query columns are objects with .name, but the parser
    # should also accept plain strings for testability/robustness.
    table = FakeTable(columns=["A", "B"], rows=[[1, 2]])
    table.columns = ["A", "B"]  # simulate plain strings instead of column objects

    assert rows_from_table(table) == [{"A": 1, "B": 2}]


def test_rows_from_table_preserves_row_order():
    table = FakeTable(columns=["Severity"], rows=[["high"], ["low"], ["medium"]])

    rows = rows_from_table(table)

    assert [r["Severity"] for r in rows] == ["high", "low", "medium"]
