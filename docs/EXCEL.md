# Use your own Excel files

The supplied `config/mapping.json` is a sample, not a description of the client's real workbook. Both workbooks must be ordinary `.xlsx` files. With `OUTPUT_FORMAT=json`, only the catalog is required. Keep them on the server; do not send workbooks to OpenAI. The catalog is loaded on startup from `DATA_DIR/catalog.xlsx` (`data/catalog.xlsx` by default). The demo generator creates a 44-product synthetic workbook only when that file is absent. It does not overwrite or merge an existing catalog. Back up and edit the active workbook, preserving existing SKUs and units, then restart the backend. Do not reset a real database or workbook just to update the demo catalog.

## Catalog (`data/catalog.xlsx`)

| Logical field | Sample column | Requirement |
| --- | --- | --- |
| `sku` | A | Unique stable string, Excel text cells to preserve leading zeros |
| `name` | B | Official product name |
| `unit` | C | One canonical unit per SKU |
| `aliases` | D | Optional text, `|` separated synonyms; remove ambiguous aliases |

Set `catalog.sheet`, `first_row` and `columns` in the JSON. Omit `aliases` if the real workbook lacks it. SKU, name and unit must be nonempty strings. Preserve historical SKUs; the current model assumes a fixed catalog. Quantities are positive decimals with up to three fractional digits (unit conversion and packaging multipliers are not inferred). Customize this rule if the business has integer-only products, multiple package units, size limits or conversion rules.

## Output (`data/template.xlsx`)

`first_row` and `last_row` must be integer row numbers, not decimals, strings or Boolean values.

Map logical fields to columns. Required in the sample software contract: `order_id`, `customer`, `sku`, `quantity`. Optional: `product`, `unit`, `delivery_date`, `status`, `source` (stable configured source name). The customer field is the external sender ID (WhatsApp phone number or bridge sender such as email). For multiple sources, add `source` to the mapping if the destination must retain source provenance. If the existing Excel requires a separate client/account code, implement a trusted lookup mapping from that ID; never ask the LLM to invent one.

Set `export.sheet`, `first_row`, `last_row`, `columns`. Each line item is one row. Reserve blank unmerged preformatted cells in the mapped columns (unique physical column for each field), including sufficient capacity; unmapped formula columns are left unchanged. The application refuses to overwrite any nonempty mapped cell and fails if capacity is exceeded. It copies the template on export, does not overwrite the original, writes numeric quantities and real Excel dates, and forces string fields to text to avoid formula injection. Formulas are preserved where supported by openpyxl, but are not evaluated by the service. Confirm recalculation in Excel. External workbook links are not retained. Complex templates with macros, shapes or unsupported objects need an explicit compatibility check or alternative writer.

The default export includes all noncancelled orders (open and closed); use a delivery-date filter when appropriate. Closed orders are not automatically removed after export. If there is no delivery date, the record appears only in the unfiltered snapshot. The export blocks if any customer has unresolved messages. Agree whether the business needs a daily snapshot, per-delivery batch, or a separate dispatch ledger before changing this behavior.

## Acceptance checks with the actual files

Compare the original and generated workbook: sheet names, mapped values/types, styles, formulas, merged cells, number formats, print area, formulas recalculated in Excel, and downstream import. Verify capacity and that the real catalog names and units match the business vocabulary. No real workbook was provided for this initial package.

## Optional quantity review limits

Set the optional top-level `review_limits` object in `config/mapping.json`.
Example for synthetic product P002 only (not recommended commercial thresholds):

```json
"review_limits": {
  "P002": {
    "max_total": "20",
    "max_change": "10",
    "max_increase_factor": "3"
  }
}
```

Use the product's canonical unit. Each rule is optional; omit a SKU to leave
its commercial limits unset. Values are positive decimal strings using a dot
and up to three decimal places. The increase factor must be at least one.
Unknown SKUs, unknown fields and invalid values fail at startup.

- `max_total`: maximum consolidated line quantity before review.
- `max_change`: maximum absolute change from the previous order (zero for a
  new line; removal is a reduction to zero).
- `max_increase_factor`: maximum ratio of new to previous quantity when a
  positive previous quantity exists.

Threshold equality is allowed; exceeding any threshold forces review without
silently truncating the proposal. Complete cancellation already requires
review. The rules do not forbid a human from approving a legitimate large
order. They are applied by the built-in order validator, remain local and do
not alter the catalog payload sent to the model. Restart after editing mapping.
The default empty object imposes no commercial thresholds. Agree values with
the business before relying on them, and keep automatic acceptance disabled.
