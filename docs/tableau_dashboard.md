# Tableau dashboard

Motto: a number on a screen is only useful if you know what it says and what it leaves out.

Status: built on 2026-12-27 to 2026-12-29. Two pages, shown as images and PDF. All data is
synthetic. This is an independent project, no real hotel, guest or booking is in it.

## 1. The story so far

The platform was finished: raw hotel data in Snowflake, tested dbt models, orchestration, masked
guest data and governed KPI definitions. But a hotel director does not read SQL. The last step was
to put the numbers on a screen that a business person understands without help.

A front desk analogy: the back office has counted everything correctly. The dashboard is the
one page report that lands on the manager's desk in the morning.

The dashboard answers two questions:

| Page | Question |
|---|---|
| Group Performance | How much did the group earn, and where did it come from? |
| Bookings | Where do the bookings come from, and do they hold? |

![Group Performance, 2024](images/avenoirel_group_performance_2024.png)

![Bookings, 2024](images/avenoirel_bookings_2024.png)

## 2. How the data reaches the screen

```mermaid
flowchart LR
    A[Raw hotel tables] --> B[dbt staging and intermediate]
    B --> C[Marts in avenoirel_prod]
    C -->|Live, ANALYST_ROLE| D[Tableau data sources]
    D --> E[Worksheets]
    E --> F[2 dashboard pages]
    F --> G[PNG and PDF]
```

The rule: joins and business logic stay in dbt. Tableau only adds up and divides. If each report
calculated its own RevPAR, two reports would soon show two different values.

| Data source | Tables | One row is | Used by |
|---|---|---|---|
| Performance | `fct_revpar_daily` related to `dim_property` | One hotel on one day, 54,800 rows | Page 1 |
| Bookings | `fct_bookings` related to `dim_property` | One booking, 805,630 rows after filters | Page 2 |

Why two sources: a hotel day and a booking are different things. Joining them would repeat rows, and
repeated rows make totals too high. The `Bookings` source removes test records and duplicate
reservations (812,924 rows before, 805,630 after).

Tableau connects as `ANALYST_ROLE`. This role reads the prod marts and nothing else, and it sees
guest personal data only in masked form. The dashboard uses no guest names or contact data.

## 3. Concepts in plain words

| Term | Meaning |
|---|---|
| Dimension | What you group by: brand, country, channel |
| Measure | What you add up or divide: revenue, rooms sold |
| Worksheet | One chart |
| Dashboard | A page that holds several worksheets |
| Live connection | Every click asks Snowflake again. Like calling the front desk for the current number |
| Extract | A saved copy of the data. Like a printed arrivals list: works without the system, but does not update |
| Parameter | One value the reader picks. Here `Report Year` |
| Alias | A display name, the data does not change |
| Percentage point (pts) | The difference between two percentages. From 65.9% to 67.4% is +1.5 pts, not +1.5% |

**Why ratios are SUM / SUM.** Hotel A sells 1 room at EUR 200, hotel B sells 9 rooms at EUR 100. The
average of the two prices is EUR 150. But the group earned EUR 1,100 with 10 rooms, so the true ADR
is EUR 110. Always add up first, divide last.

**Why the year is a parameter and not a filter.** A filter on 2024 removes the 2023 rows, and then
there is nothing left to compare with. A parameter only names the year. The formulas then pick this
year and last year themselves.

**Why some changes are empty.** For 2022 there is no full 2021 to compare with, so the change is
empty. Empty means unknown. Zero would mean that nothing changed.

## 4. How it was built

| Step | What | How it was checked |
|---|---|---|
| 1 | Business questions and charts agreed before building | List approved |
| 2 | Direct connection to Snowflake as `ANALYST_ROLE` | A query showed the role of the session |
| 3 | Data source and KPI formulas for page 1 | RevPAR, ADR and occupancy match Snowflake for all three years |
| 4 | Page 1: 4 cards, monthly line, brand bar, country map | Compared with query results |
| 5 | Data source and charts for page 2 | Compared with query results |
| 6 | Polish: labels, axes, currency signs, order of the filters | Checked by eye on both pages |
| 7 | Export as PNG and PDF | The two images compared again with the known results |

### KPI definitions

| KPI | Definition | Page |
|---|---|---|
| Revenue | `SUM(room_revenue_eur)` | 1 |
| ADR (average daily rate) | `SUM(room_revenue_eur) / SUM(rooms_sold)` | 1 |
| Occupancy | `SUM(rooms_sold) / SUM(rooms_available)` | 1 |
| RevPAR (revenue per available room) | `SUM(room_revenue_eur) / SUM(rooms_available)` | 1 |
| Direct share | Bookings with no third party / all bookings | 2 |
| Cancellation rate | Cancelled bookings / all bookings | 2 |
| Average stay | Average nights of bookings that were not cancelled | 2 |

Page 1 counts nights by the date of the stay. Page 2 counts bookings by the check-in year.

### Details worth knowing

- **Year version of a KPI.** `RevPAR` covers all rows. `RevPAR This Year` covers only the year in
  `Report Year`. The line shows all 36 months, the cards, brand bar and map follow the chosen year.
- **Average stay leaves cancelled bookings empty, not 0.** An average ignores empty values, but a 0
  would pull it down.
- **The reference line on the cancellation chart is the total, not the average of the 8 bars.** The
  average of the bars would give a small channel the same weight as a big one.
- **Room above the line chart.** The label of the highest month was cut off. A fixed axis would cut
  off the luxury brand when a reader filters on it. A hidden reference line, `[RevPAR] * 1.15`, makes
  the axis grow with the data.

## 5. The numbers

| KPI | 2022 | 2023 | 2024 | 2022 to 2024 |
|---|---|---|---|---|
| Room revenue (EUR) | 47,667,852 | 56,061,158 | 59,710,134 | 163,439,144 |
| Room-nights sold | 395,835 | 421,264 | 431,969 | 1,249,068 |
| ADR (EUR) | 120.42 | 133.08 | 138.23 | 130.85 |
| Occupancy | 61.96% | 65.90% | 67.40% | 65.09% |
| RevPAR (EUR) | 74.61 | 87.70 | 93.16 | 85.17 |

| Bookings by check-in year | 2022 | 2023 | 2024 |
|---|---|---|---|
| Bookings | 248,725 | 264,927 | 272,586 |
| Direct share | 55.21% | 55.42% | 55.32% |
| Cancellation rate | 16.40% | 16.55% | 16.75% |
| Average stay (nights) | 1.90 | 1.90 | 1.90 |

## 6. The analysis, as a story

Each part goes from the number, to what it shows, to what it hides, to the next question.

The data is synthetic. The patterns below were put in by the data generator. They show how to read
the KPIs, they are not findings about the hotel market.

### 6.1 How much did the group earn?

In 2024 the group earned EUR 59.7M, 6.5% more than in 2023. RevPAR rose 6.2% to EUR 93.16.

**Why did revenue grow faster than RevPAR?** 2024 is a leap year, so the same 50 hotels had one more
night to sell. RevPAR is counted per room and night, so the extra day does not help it. That makes it
the fairer comparison.

### 6.2 Was it the price or the number of guests?

ADR x occupancy = RevPAR, so growth can come from two places. From 2022 to 2024:

| KPI | Growth |
|---|---|
| ADR | +14.8% |
| Occupancy | +8.8% (from 61.96% to 67.40%) |
| RevPAR | +24.9% |

Both helped, the price helped more.

**Was 2024 a weak year?** RevPAR rose 17.5% in 2023 and only 6.2% in 2024. But 2022 was a low start,
which made 2023 look very strong. In 2024 price and occupancy both still grew. Growth became slower,
performance did not fall.

### 6.3 Why were the hotels fuller?

There were more bookings, not longer stays. Bookings rose from 264,927 to 272,586 between 2023 and
2024, and the average stay was 1.90 nights in every year.

### 6.4 When does the group earn?

RevPAR is low in January and high in summer: August in 2022 and 2023, July in 2024 (EUR 115.97). The
lowest month is January 2022 (EUR 47.72). December shows a small rise.

**How to read it:** compare a month with the same month last year. January is always lower than
December, and that says nothing about performance.

### 6.5 Which brands?

| Brand | Stars | RevPAR 2024 | RevPAR 2022 to 2024 |
|---|---|---|---|
| Lumiere Hotels | 5 | 209.0 | 189.12 |
| Prestige Hotels | 4 | 112.2 | 102.29 |
| Midori Hotels | 3 | 76.5 | 70.22 |
| EcoStay | 2 | 49.0 | 45.32 |

All four brands are above their three year average in 2024, so the growth does not come from one
brand.

**What it hides:** a luxury brand always leads on RevPAR because its rooms cost more. That does not
make it better run. Compare a brand with its own last year and with similar hotels.

### 6.6 Which countries?

| Country | Hotels | RevPAR 2024 | RevPAR 2022 to 2024 |
|---|---|---|---|
| Germany (DE) | 7 | 101.6 | 91.88 |
| Italy (IT) | 6 | 100.0 | 91.84 |
| United Kingdom (UK) | 8 | 97.6 | 89.07 |
| France (FR) | 8 | 97.5 | 89.13 |
| Spain (ES) | 7 | 88.1 | 79.92 |
| Netherlands (NL) | 5 | 87.6 | 80.84 |
| Belgium (BE) | 5 | 77.5 | 71.13 |
| United Arab Emirates (AE) | 4 | not in the map view | 77.15 |

**Is Belgium a problem?** Not proven. Over the three years its ADR is EUR 111.13, 15% below the group
(EUR 130.85), while its occupancy of 64.01% is close to the group (65.09%). The rooms are sold, but at
a lower price. The next question is which brands the 5 hotels belong to. If most are budget hotels, a
lower price is normal. And with only 5 hotels, one of them can move the whole average.

### 6.7 Where do the bookings come from?

In 2024, 55.3% of bookings came without a third party. Online travel agencies (OTA) brought 31.2%:
23.1% through the primary and 8.1% through the secondary channel.

**Why does the card say 55.3% direct and the bar only 25.9%?** Both are right. The bar shows bookings
on a direct rate code. The card counts every booking where no third party is involved, so it also
holds loyalty members, the mobile app and other bookings without an agent.

### 6.8 Do the bookings hold?

In 2024, 16.7% of bookings were cancelled, almost the same as in 2023 (+0.2 pts). OTA bookings are
cancelled most (21.3% and 21.1%), group bookings least (6.9%).

**What it hides:** how much money was lost, and how late. A cancellation three months ahead can be
sold again. One on the day of arrival usually cannot.

### 6.9 How early do guests book?

In 2024, 37.9% of bookings were made in the last 7 days before arrival and 67.9% in the last 30 days.
A manager would use this to decide how long to wait before lowering a price.

## 7. What the dashboard does not tell you

**It shows revenue performance, not profit.** Two hotels show why this matters:

| | Hotel A | Hotel B |
|---|---|---|
| Rooms sold | 100% | 50% |
| Price | EUR 80 | EUR 160 |
| RevPAR | EUR 80 | EUR 80 |
| Rooms to clean | Twice as many | Half |

RevPAR is the same. Hotel B usually keeps more, because it cleans half as many rooms. RevPAR cannot
show this.

### 7.1 Important KPIs that are missing

| KPI | What it tells | Why it is missing | What it needs |
|---|---|---|---|
| GOPPAR (gross operating profit per available room) | What is left after operating costs | The source has no cost data | Cost data per hotel |
| TRevPAR (total revenue per available room) | Rooms plus breakfast, bar, parking and other revenue | The folios hold it, but the marts keep only room revenue | New dbt work. The first KPI to add |
| RGI (RevPAR index) | The position against competitors: own RevPAR / competitor RevPAR x 100 | No competitor data | A benchmark data set, usually bought |
| Net RevPAR | Room revenue after channel commission | No commission column | Commission per channel |
| Budget and forecast | Ahead of or behind the target | No budget data | A budget per hotel and month |
| Guest score | Whether guests were happy | No review data | Review or survey data |

These gaps were not filled with invented data. A made up cost would give a profit KPI that looks real
and means nothing.

### 7.2 KPIs on the dashboard that tell only part of the story

| KPI | What it hides | What completes it | On the dashboard |
|---|---|---|---|
| RevPAR | Costs, and revenue outside the room | GOPPAR, TRevPAR | No |
| ADR | Empty rooms | Occupancy | Yes, page 1 |
| Occupancy | Rooms sold too cheaply | ADR | Yes, page 1 |
| Revenue | Growth from more hotels or more nights | RevPAR | Yes, page 1. The 50 hotels are the same every year |
| Direct share | The commission saved. It counts bookings, not money | Commission data | No |
| Cancellation rate | How much money was lost and how late | `fct_cancellations` holds the amount and the days before check-in. The amount is in local currency and must be converted to EUR before adding it up | No |
| Average stay | One night and seven night guests disappear in one average | Groups by length of stay | No |

Further reading on using RevPAR together with TRevPAR, GOPPAR and competitors:
[What is RevPAR, EHL Insights](https://insights.ehl.edu/what-is-revpar).

## 8. Key decisions

| Decision | Rejected | Why | Tradeoff |
|---|---|---|---|
| Live connection to Snowflake | CSV files | Companies connect the tool to the warehouse. Files become old and exist in many copies | Needs a running Snowflake account |
| Tableau Desktop Free Edition | Public Edition | The Public Edition does not connect to databases | No publishing, no public link |
| Joins and logic in dbt | Logic in Tableau | One definition for every report | A small change needs a dbt change |
| Two data sources | One joined source | A hotel day and a booking are different grains | Brand and country filters work per page, only the year is shared |
| Year as a parameter | Year as a filter | The comparison needs last year's rows | Formulas are a little longer |
| Two pages | A third page about old KPI errors and their fix | A business dashboard answers business questions. The history of a fix belongs in the project documents (`phases/Phase_4.5.md`) | That story needs its own place |
| Map for countries | Bar chart | Easier to recognise at a glance | Harder to compare close values |

## 9. Known limitations

- **Static only.** The licence of the Free Edition allows sharing results in static form, such as
  images and PDF. Workbooks and data files are not shared, so none is in this repository.
- **Depends on the Snowflake account.** With a Live connection the workbook stops working when the
  account ends. The exported images and PDF stay.
- **The United Arab Emirates is not visible on the map.** The view is zoomed to Europe. Its 4 hotels
  are included in the cards, the line and the brand bar.
- **Lead time groups are made in Tableau.** They belong in dbt, but the build was already closed.
- **The role setting is not a security control.** The login user holds several roles, and the
  restriction to `ANALYST_ROLE` is set in the connection. In production a separate user with only this
  role would be used.
- **2025 is not a report year for bookings.** It holds future arrivals that still have time to cancel,
  so its cancellation rate (10.76%) looks better than it is.
- **Channel names are shown as codes**, for example `OTA_PRIMARY`.

## 10. Challenges

### Challenge 1: The connection used a much stronger role than expected

**What Challenge:** The login screen was set to the analyst role, but Tableau could see the dev and
preprod databases too.

**Root Cause:** The session ran as `ACCOUNTADMIN` with all secondary roles active. Changing the role
on the existing connection did not change the session.

**Fix:** A new connection with the role `ANALYST_ROLE` and the Initial SQL
`USE SECONDARY ROLES NONE;`. A query then showed `ANALYST_ROLE` and no secondary roles.

**Learning:** Ask the session which role it has. The login screen only shows what you asked for.

### Challenge 2: Spain was not found on the map

**What Challenge:** Tableau marked the country code `ES` as ambiguous.

**Root Cause:** Tableau found more than one possible country for the code. The likely reason is that
an older code list uses `ES` for another country. This was not confirmed.

**Fix:** Set to Spain by hand in Edit Locations.

**Learning:** Check every place on a map by eye. A full country name in `dim_property` would avoid the
question.

### Challenge 3: The map said 2024 but showed three years

**What Challenge:** Number labels were added to the map. The title said 2024 and the colours were
right, but Germany showed 91.9 instead of 101.6.

**Root Cause:** The label used `RevPAR`, which covers all years. The colour used `RevPAR This Year`,
which follows `Report Year`. Two fields with almost the same name were on one chart.

**Fix:** The label now uses the same field as the colour. The six countries with a known value were
compared with it and match.

**Learning:** A wrong number does not give an error. After every change, even a cosmetic one, compare
the chart with a known result. This one was found before anything was shared.

## 11. Questions to test yourself

| Question | Short answer |
|---|---|
| Why not average the daily RevPAR values? | Small and large hotels would count the same. Add up first, divide last |
| RevPAR rose. Is the hotel more profitable? | Unknown. RevPAR has no costs. GOPPAR would answer it |
| Occupancy rose and RevPAR fell. What happened? | Rooms were sold too cheaply. ADR fell more than occupancy rose |
| Why is the 2022 change empty and not 0%? | There is no full 2021. Empty means unknown |
| Is direct booking 55% or 26%? | Both. 26% is the direct rate code, 55% is every booking without a third party |
| Why is the KPI logic not in Tableau? | So that every report uses the same definition |
