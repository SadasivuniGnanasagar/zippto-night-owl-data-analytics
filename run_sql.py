import duckdb
from pathlib import Path

SQL_FILE = Path("analysis.sql")
if not SQL_FILE.exists():
    raise FileNotFoundError(
        "analysis.sql not found. Run this script from the project folder "
        "that contains analysis.sql and the data folder."
    )

# Remove SQL single-line comments before splitting statements.
# This prevents semicolons inside comments (for example, the Q6 comment)
# from being treated as SQL statement boundaries.
raw_sql = SQL_FILE.read_text(encoding="utf-8")
clean_lines = []
for line in raw_sql.splitlines():
    clean_lines.append(line.split("--", 1)[0])

sql_without_comments = "\n".join(clean_lines)
statements = [
    part.strip()
    for part in sql_without_comments.split(";")
    if part.strip()
]

con = duckdb.connect("zippto_analysis.db")

query_number = 0
try:
    for statement_number, statement in enumerate(statements, start=1):
        first_word = statement.lstrip().split(None, 1)[0].upper()

        # Run setup statements (CREATE VIEW, etc.) but don't print their
        # DuckDB metadata as if it were a business-question answer.
        result = con.execute(statement)

        if first_word not in {"SELECT", "WITH", "FROM", "PIVOT", "UNPIVOT"}:
            continue

        query_number += 1
        columns = [column[0] for column in result.description] if result.description else []
        rows = result.fetchall()

        print("\n" + "=" * 78)
        print(f"QUERY RESULT {query_number}")
        print("=" * 78)
        if columns:
            print(" | ".join(columns))
            print("-" * 78)

        if rows:
            for row in rows:
                print(" | ".join(str(value) for value in row))
        else:
            print("(No rows returned)")

    print("\n" + "=" * 78)
    print("SQL execution completed successfully.")
    print(f"Displayed {query_number} SELECT/WITH result set(s).")
    print("Database saved as zippto_analysis.db")

finally:
    con.close()
