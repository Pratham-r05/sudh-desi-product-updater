# Product Excel updater

Updates the Product Excel from a Farmer Extract: **Sale Price** and **MRP** are overwritten and **Delivered Qnty** is
added to **Stock Quantity**. No other cell value changes; the sheet's filter, hidden rows and formatting are kept.

**Tools:** Python 3.10+, `openpyxl`, the standard library (`difflib` for spelling), `xlrd` only for old binary `.xls`
files, `pytest` for the tests. Matching is rule-based and offline: no LLM, no API key, same input gives same output.

## Run (from this folder; on Windows use `python`)

```
python3 -m pip install -r requirements.txt
python3 -m product_updater
python3 -m pytest -q
```

It reads `input/` and writes `output/`; `--product`, `--farmer`, `--out-dir` choose other files (`--help` for all).
The format is detected from the file content, so a `.xls` name holding `.xlsx` data (as supplied) works. A real old
binary `.xls` is read too; a product file in that format is saved as `.xlsx` with values only, and a warning says that
its formatting and filters are not carried over.

| `output/` file | Content |
|---|---|
| `Product Details XL (updated).xlsx` | The updated sheet |
| `change_log.csv` | Old and new value of every cell written, with warnings |
| `review_needed.csv` / `unmatched_products.csv` | Rows not applied and why, with candidate products / near misses |
| `decisions.csv` | Your answers to the open items |
| `run_log.json`, `applied_ledger.json` | Run details; the guard against applying an extract twice |

**Supplied files:** 3 applied (Palak, Yellow Capsicum, Raw Banana); 2 for review (Papaya is sold per kg but listed
per piece; Rose Apple has no 250 g variant); 4 unmatched, not in the catalogue (Cauliflower, Lettuce Green, Mint
Leaves, Beetroot Ooty). Six cells change.

## Review step

Run `python3 -m product_updater --review`: for each open row it lists the candidate products (and near misses); type
a number or an item code, `s` to skip, or Enter to leave it open. It asks for `units_per_pack` only when the sizes
differ, suggesting farmer pack size / product size; then only stock changes, by Delivered / Pack Size x
units_per_pack. Answers go to `output/decisions.csv` and are applied at once; nothing is pre-approved, and Ctrl-C keeps
the answers given so far. Editing `decisions.csv` by hand (`item_code` or `SKIP` in `decision`) and re-running also
works. Decisions stay in force for later weeks. Next week, pass last week's updated
workbook as `--product`, the new extract as `--farmer`, a new `--out-dir` and `--decisions output/decisions.csv`.

## Approach

1. Normalise names: lower case, singular forms, drop sizes (`250gm`) and filler words (`Natural`, `Organic`).
2. Match words in any order, literally or through synonyms kept in `product_updater/synonyms.txt` (English, Hinglish
   and some Devanagari: `Palak` = `Spinach`, `Aloo` = `Potato`). The longest phrase wins, so `Shimla Mirch` is
   capsicum, never chilli, and `Shakarkand` is sweet potato, never potato.
3. Spelling slips (`Plaak`, `Roseapple`), names with extra words, and products whose name adds a form word (`seed`,
   `powder`, `pickle`: `Methi` never prices fenugreek seeds) are only suggested for review, never applied.
4. Compare pack sizes (`0.25 kg` = `250 gm`, `bunch` = `bundle`).
5. Apply only when exactly one product fits with the same size; otherwise review. Missing or invalid values, a price
   above MRP and two rows hitting one product are reported and not applied.

## Judgement calls

- **Stock = + Delivered Qnty**, as the task says. Yellow Capsicum 250 g: 2 kg delivered adds 2, though that is 8 packs;
  it is flagged, and `--stock-mode packs` adds Delivered / Pack Size (8) instead.
- **Papaya and Rose Apple are held** rather than guessed, because a wrong price is worse than a late one.
- **No double apply:** feeding an updated workbook (or a copy or re-save of one) the same extract is refused
  (`--force` overrides); a run that changes nothing can be repeated.

## Limits

- A synonym match updates prices automatically, so add synonyms with care.
- The guard cannot recognise a workbook whose values were edited by hand after the run.
- Products that were not delivered are not listed; only farmer rows are reported.
