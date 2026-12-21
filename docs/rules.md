# Rules for querying the warehouse

Each rule comes with the reason, so you can tell when it applies.

1. **Use the transaction date.** Join `GOLD.FCT_SALES.DAY_KY` to `GOLD.DIM_DAY.DAY_KY` (and `DIM_WEEK`,
   `DIM_MONTH`, `DIM_YEAR` as needed). The warehouse has no load date on sales rows, and trading is
   always reported by the day the sale happened (`CAL_DT`).
2. **Weeks are ISO weeks.** A week starts on Monday and belongs to the year that holds its Thursday,
   so use `WEEKISO(CAL_DT)` with `YEAROFWEEKISO(CAL_DT)` in Snowflake, never `YR_ID` / `YR_KY`.
   Quarters and months use the calendar year (`DIM_MONTH.YR_KY` / `DIM_YEAR.YR_ID` and
   `DIM_MONTH.MTH_NBR`).
3. **Pick the right version of an item or location.**
   - Joining on `ITEM_KY` / `LOCN_KY` gives the version that was true on the day of the sale.
     Use this for "what was sold as Menswear at the time".
   - To group by today's hierarchy (the usual case for a report), join to the current row through the
     business id: `GOLD.DIM_ITEM` on `ITEM_ID` with `CURR_FLG = TRUE`, `GOLD.DIM_LOCN` on `LOCN_ID`
     with `CURR_FLG = TRUE`.
   - Never join `GOLD.FCT_SALES` to every version of an item: totals by department then count some
     sales twice.
4. **Returns are negative lines.** `SLS_QTY`, `GROSS_SLS_AMT`, and `DISC_AMT` are negative on a
   return. Sum them in; don't filter them out unless the question asks for gross sales before returns.
5. **Compute Net Sales from gross and discount.** A few loaded rows have a `SLS_AMT` that doesn't
   equal gross minus discount. Use `SUM(GROSS_SLS_AMT - DISC_AMT)`.
6. **Data runs up to the last load.** `CONTROL.C_LOAD_DATES` (`LAST_LOAD_DT`) says when the
   warehouse was last loaded; "today" in a question means the day after the last loaded day.
7. **Personal data stays out of answers.** Loyalty customers are in `GOLD.DIM_CUSTOMER`, joined from
   `GOLD.FCT_SALES.CUSTOMER_KY`. A sale without a loyalty customer points to the placeholder row
   `CUSTOMER_KY = -1` (`CUSTOMER_ID = '-1'`, `TIER = 'N/A'`), which holds most sales: leave it out with
   `CUSTOMER_KY <> -1` when ranking or counting customers. Name a customer by
   `CUSTOMER_ID` only, never by name, email or phone, and prefer totals and counts. A customer's
   current tier is on the row with `CURR_FLG = TRUE`; count customers with `COUNT(DISTINCT CUSTOMER_ID)`,
   because a promoted customer has two rows.
