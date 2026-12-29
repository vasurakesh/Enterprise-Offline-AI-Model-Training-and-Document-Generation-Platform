"""Spreadsheets. Older formats are converted to .xlsx first."""

import csv
import datetime
import re
from itertools import zip_longest

import openpyxl
from openpyxl.utils import get_column_letter

from .blocks import Block, ExtractionError, clean, table_blocks
from .context import Context
from .textfile import read_text

ROWS_PER_BLOCK = 100  # the header is repeated in every part, so each part can stand alone
MAX_CELLS = 1_000_000
MAX_COLUMNS = 500


def cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        return f"{value:.10g}" if abs(value) < 1e15 else repr(value)
    if isinstance(value, datetime.datetime):
        return value.date().isoformat() if value.time() == datetime.time() else value.isoformat(" ")
    return clean(value)


def _is_number(text: str) -> bool:
    return bool(re.fullmatch(r"[-+(]?[\d.,\s%₹$€£]*\d[\d.,\s%)]*", text))


class SheetReader:
    """Splits one sheet into tables at empty rows, and finds the header of each table."""

    def __init__(self, context: Context, name: str):
        self.context, self.name = context, name
        self.rows: list[tuple[int, list[str]]] = []
        self.formulas: dict[int, dict[str, str]] = {}

    def add(self, number: int, values: list[str], formulas: dict[str, str] | None = None):
        if not any(values):
            self.flush()
            return
        self.rows.append((number, values))
        if formulas:
            self.formulas[number] = formulas

    def flush(self):
        rows, formulas = self.rows, self.formulas
        self.rows, self.formulas = [], {}
        # Single cells above a table are its title or a remark.
        while (
            rows
            and sum(map(bool, rows[0][1])) == 1
            and (len(rows) > 1 or not _is_number("".join(rows[0][1])))
        ):
            self.context.add(Block(kind="paragraph", text="".join(rows.pop(0)[1])))
        if not rows:
            return
        used = sorted({index for _, row in rows for index, cell in enumerate(row) if cell})
        first, last = used[0], used[-1]
        table = [(number, [*v, *[""] * (last + 1 - len(v))][first : last + 1]) for number, v in rows]
        header: list[str] = []
        cells = [cell for cell in table[0][1] if cell]
        if len(table) > 1 and len(cells) >= max(2, len(used) / 2) and not any(map(_is_number, cells)):
            header = table.pop(0)[1]
        for start in range(0, len(table), ROWS_PER_BLOCK):
            part = table[start : start + ROWS_PER_BLOCK]
            found = {}
            for number, _ in part:
                found |= formulas.get(number, {})
            area = f"{get_column_letter(first + 1)}{part[0][0]}:{get_column_letter(last + 1)}{part[-1][0]}"
            self.context.add(
                *table_blocks(
                    [v for _, v in part], header=header, sheet=self.name, range=area, formulas=found
                )
            )


def extract_xlsx(context: Context, path=None):
    path = path or context.source
    try:
        values = openpyxl.load_workbook(path, read_only=True, data_only=True, keep_links=False)
        formulas = openpyxl.load_workbook(path, read_only=True, keep_links=False)
    except Exception as exc:  # openpyxl raises many kinds of errors for damaged files
        raise ExtractionError("The spreadsheet is damaged and can't be opened.") from exc
    result, properties = context.result, values.properties
    for key, value in {
        "title": properties.title,
        "author": properties.creator,
        "subject": properties.subject,
        "creationDate": properties.created,
        "modDate": properties.modified,
    }.items():
        if value and value != "openpyxl":
            result.metadata[key] = str(value)
    names = [sheet.title for sheet in values.worksheets]
    result.page_count, result.page_kind = len(names), "sheet"
    cells = 0
    for index, name in enumerate(names):
        context.report(10 + 80 * index // len(names), f"Reading sheet {name}")
        sheet, raw = values[name], formulas[name]
        sheet.reset_dimensions()
        raw.reset_dimensions()
        first = len(result.blocks)
        context.add(Block(kind="heading", text=name, level=1))
        reader = SheetReader(context, name)
        rows = zip_longest(
            sheet.iter_rows(values_only=True),
            raw.iter_rows(values_only=True),
            fillvalue=(),
        )
        for number, (row, source) in enumerate(rows, 1):
            found, texts = {}, []
            for column, (value, formula) in enumerate(
                zip_longest(row[:MAX_COLUMNS], source[:MAX_COLUMNS]), 1
            ):
                text = cell_text(value)
                # Array formulas are objects with a `text`.
                formula = getattr(formula, "text", formula)
                if isinstance(formula, str) and formula.startswith("=") and formula != value:
                    found[f"{get_column_letter(column)}{number}"] = formula
                    if value is None:
                        text = formula
                        result.warn("Some formulas have no saved result, so the formula is shown instead.")
                texts.append(text)
            cells += len(texts)
            if cells > MAX_CELLS:
                result.warn(f"The spreadsheet is very large. Reading stopped in sheet {name}, row {number}.")
                break
            reader.add(number, texts, found)
        reader.flush()
        for block in result.blocks[first:]:
            block.page = index + 1
        if cells > MAX_CELLS:
            break
    values.close()
    formulas.close()


def extract_csv(context: Context):
    text = read_text(context.source)
    try:
        dialect = csv.Sniffer().sniff(text[:20_000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    csv.field_size_limit(10_000_000)
    reader, cells = SheetReader(context, ""), 0
    try:
        for number, row in enumerate(csv.reader(text.splitlines(keepends=True), dialect), 1):
            cells += len(row)
            if cells > MAX_CELLS:
                context.result.warn(f"The file is very large. Reading stopped at row {number}.")
                break
            reader.add(number, [clean(cell) for cell in row[:MAX_COLUMNS]])
    except csv.Error as exc:
        raise ExtractionError("The CSV file is damaged.") from exc
    reader.flush()
