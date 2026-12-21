# Warehouse schema

The Gold layer of the retail warehouse, in the `GOLD` schema of Snowflake (`HISTORY_RETAIL_AI_AGENT_DW.GOLD`),
plus load-tracking tables in `CONTROL`. Read [rules.md](rules.md) before writing SQL against it.

## GOLD.FCT_SALES
One row per transaction line: one item, at one location, on one day.

| Column | Type | Meaning |
|---|---|---|
| `TXN_ID` | TEXT | The basket. One transaction can have several lines |
| `TXN_LINE_NBR` | NUMBER | Line number within the transaction |
| `DAY_KY` | NUMBER | Joins `DIM_DAY.DAY_KY` (YYYYMMDD) |
| `ITEM_KY` | NUMBER | Joins `DIM_ITEM.ITEM_KY`: the item version on the day of the sale |
| `LOCN_KY` | NUMBER | Joins `DIM_LOCN.LOCN_KY`: the location version on the day of the sale |
| `WH_KY` | NUMBER | Joins `DIM_WH.WH_KY` |
| `RTN_FLG` | BOOLEAN | `TRUE` if the line is a return |
| `SLS_QTY` | NUMBER | Units sold; negative on a return |
| `UNIT_PRC_AMT` | NUMBER | Unit selling price |
| `GROSS_SLS_AMT` | NUMBER | Price × units, before discount; negative on a return |
| `DISC_AMT` | NUMBER | Discount on the line; negative on a return |
| `SLS_AMT` | NUMBER | Gross minus discount, as loaded; see [rules.md](rules.md) |
| `SRC_SYS_CD` | TEXT | Source system code |
| `BATCH_ID` | NUMBER | ETL batch identifier |
| `REC_INS_TS` | TIMESTAMP_NTZ | Record insert timestamp |
| `REC_UPDT_TS` | TIMESTAMP_NTZ | Record update timestamp |
| `CUSTOMER_KY` | NUMBER | Joins `DIM_CUSTOMER.CUSTOMER_KY`: the loyalty customer on the sale; `-1` when the sale has none |

## GOLD.DIM_CUSTOMER
Loyalty customers, one row per customer **version** (a customer promoted from Silver to Gold has two rows).
`CUSTOMER_KY` (surrogate), `CUSTOMER_ID` (business customer, e.g. `C0001`), `FULL_NAME`, `EMAIL`, `PHONE`,
`TIER` (`Silver`, `Gold`), `EFF_FROM_DT` (DATE), `EFF_TO_DT` (DATE), `CURR_FLG` (BOOLEAN).
400 customers (461 rows), plus a placeholder row `CUSTOMER_KY = -1` / `CUSTOMER_ID = '-1'` / `TIER = 'N/A'` for
sales without a loyalty customer (about 4.56M of 7.6M sales lines).
`FULL_NAME`, `EMAIL` and `PHONE` are personal: they come back masked as `[NAME]`, `[EMAIL]`, `[PHONE]`.
Answer with `CUSTOMER_ID`, never a name.

## GOLD.FCT_AGG_SALES_WK
Weekly sales aggregate at the week, subclass, and location grain.
`WK_KY`, `SUBCLASS_KY`, `LOCN_KY`, `SLS_QTY`, `SLS_AMT`, `SRC_SYS_CD`, `BATCH_ID`, `REC_INS_TS`, `REC_UPDT_TS`.

## Date dimensions (`GOLD`)
Normalized calendar hierarchy: `DIM_DAY` → `DIM_WEEK` / `DIM_MONTH` → `DIM_YEAR`.
- **`GOLD.DIM_DAY`** (one row per calendar day): `DAY_KY` (YYYYMMDD), `DAY_ID`, `CAL_DT` (DATE), `WK_KY`, `MTH_KY`, `SRC_SYS_CD`, `BATCH_ID`, `REC_INS_TS`, `REC_UPDT_TS`.
- **`GOLD.DIM_WEEK`**: `WK_KY`, `WK_ID`, `WK_START_DT` (DATE), `SRC_SYS_CD`, `BATCH_ID`, `REC_INS_TS`, `REC_UPDT_TS`.
- **`GOLD.DIM_MONTH`**: `MTH_KY`, `MTH_ID`, `MTH_NBR`, `YR_KY`, `SRC_SYS_CD`, `BATCH_ID`, `REC_INS_TS`, `REC_UPDT_TS`.
- **`GOLD.DIM_YEAR`**: `YR_KY`, `YR_ID`, `SRC_SYS_CD`, `BATCH_ID`, `REC_INS_TS`, `REC_UPDT_TS`.

## Item dimensions (`GOLD`)
Hierarchy: `DIM_DEPT` (`DIVISION_NM` → `GROUP_NM` → `DEPT_NM`) → `DIM_CLASS` → `DIM_SUBCLASS` → `DIM_ITEM`.
`BRAND_NM`, `SIZE_NM`, `COLOUR_CD`, `UOM_CD`, and `ITEM_STATUS_CD` sit on `DIM_ITEM`, outside the hierarchy.
- **`GOLD.DIM_ITEM`** (one row per item **version**): `ITEM_KY` (surrogate), `ITEM_ID` (business item), `ITEM_NM`, `BRAND_NM`, `SIZE_NM`, `COLOUR_CD`, `UOM_CD` (`EA`, `CS`), `ITEM_STATUS_CD` (`A`, `C`, `D`, `I`, `N/A`), `SUBCLASS_KY`, `CURR_FLG` (BOOLEAN), `EFF_FROM_DT` (DATE), `EFF_TO_DT` (DATE), `SRC_SYS_CD`, `BATCH_ID`, `REC_INS_TS`, `REC_UPDT_TS`.
- **`GOLD.DIM_SUBCLASS`**: `SUBCLASS_KY`, `SUBCLASS_ID`, `SUBCLASS_NM`, `CLASS_KY`, `SRC_SYS_CD`, `BATCH_ID`, `REC_INS_TS`, `REC_UPDT_TS`.
- **`GOLD.DIM_CLASS`**: `CLASS_KY`, `CLASS_ID`, `CLASS_NM`, `DEPT_KY`, `SRC_SYS_CD`, `BATCH_ID`, `REC_INS_TS`, `REC_UPDT_TS`.
- **`GOLD.DIM_DEPT`**: `DEPT_KY`, `DEPT_ID`, `DEPT_NM`, `GROUP_NM`, `DIVISION_NM`, `SRC_SYS_CD`, `BATCH_ID`, `REC_INS_TS`, `REC_UPDT_TS`.

## Location & warehouse dimensions (`GOLD`)
Hierarchy: `DIM_CHAIN` → `DIM_AREA` → `DIM_REGION` → `DIM_DISTRICT` → `DIM_LOCN`.
`LOCN_TYP` is `C` (Corporate Store), `F` (Franchise Store), or `W` (Web Store); the web store belongs to a district like any other location.
- **`GOLD.DIM_LOCN`** (one row per location **version**): `LOCN_KY` (surrogate), `LOCN_ID` (business location), `LOCN_NM`, `LOCN_TYP`, `DISTRICT_KY`, `CURRENCY_CD`, `COUNTRY_CD`, `CITY_NM`, `COMP_FLG` (BOOLEAN), `OPEN_DT` (DATE), `CLOSE_DT` (DATE), `CURR_FLG` (BOOLEAN), `EFF_FROM_DT` (DATE), `EFF_TO_DT` (DATE), `SRC_SYS_CD`, `BATCH_ID`, `REC_INS_TS`, `REC_UPDT_TS`.
- **`GOLD.DIM_DISTRICT`**: `DISTRICT_KY`, `DISTRICT_ID`, `DISTRICT_NM`, `REGION_KY`, `SRC_SYS_CD`, `BATCH_ID`, `REC_INS_TS`, `REC_UPDT_TS`.
- **`GOLD.DIM_REGION`**: `REGION_KY`, `REGION_ID`, `REGION_NM`, `AREA_KY`, `SRC_SYS_CD`, `BATCH_ID`, `REC_INS_TS`, `REC_UPDT_TS`.
- **`GOLD.DIM_AREA`**: `AREA_KY`, `AREA_ID`, `AREA_NM`, `CHAIN_KY`, `SRC_SYS_CD`, `BATCH_ID`, `REC_INS_TS`, `REC_UPDT_TS`.
- **`GOLD.DIM_CHAIN`**: `CHAIN_KY`, `CHAIN_ID`, `CHAIN_NM`, `SRC_SYS_CD`, `BATCH_ID`, `REC_INS_TS`, `REC_UPDT_TS`.
- **`GOLD.DIM_WH`**: `WH_KY`, `WH_ID`, `WH_NM`, `STATE_CD`, `COUNTRY_CD`, `SRC_SYS_CD`, `BATCH_ID`, `REC_INS_TS`, `REC_UPDT_TS`.

## Load tracking (`CONTROL`)
- **`CONTROL.C_LOAD_DATES`**: One row per target table with `TGT_TABLE`, `LAST_LOAD_DT`, `LAST_BATCH_ID`, `REC_UPDT_TS`.
- **`CONTROL.C_BATCH_LOG`**: One row per ETL script run with `BATCH_ID`, `RUN_ID`, `SCRIPT_NM`, `TGT_TABLE`, `STATUS`, `SRC_ROW_CNT`, `TGT_ROW_CNT`, `REJ_ROW_CNT`, `START_TS`, `END_TS`, `ELAPSED_SEC`, `FAILURE_REASON`.
