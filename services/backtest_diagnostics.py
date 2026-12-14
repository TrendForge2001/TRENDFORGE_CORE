"""Export recorded simulation evidence without inventing unavailable history."""


def diagnostic_tables(report):
    tables = {}
    for title, key in (
        ("Daily Equity", "equity_curve"),
        ("Entry Allocations", "allocations"),
        ("Rejected Entry Samples", "rejection_samples"),
    ):
        rows = report.get(key) or []
        if rows:
            columns = list(dict.fromkeys(key for row in rows for key in row))
            tables[title] = (
                columns,
                [[row.get(key) for key in columns] for row in rows],
            )
    counts = report.get("rejection_counts") or {}
    if counts:
        tables["Rejection Counts"] = (["Reason", "Count"], list(counts.items()))
    excluded = (report.get("history_alignment") or {}).get("excluded_symbols") or []
    if excluded:
        columns = list(dict.fromkeys(key for row in excluded for key in row))
        tables["Excluded Symbols"] = (
            columns,
            [[row.get(key) for key in columns] for row in excluded],
        )
    return tables
