# NI category catalogue (2026/27)

Owner: Data Analyst. Ticket SNOV-378 (milestone M5, delivery reference M5-02).
The reference list is [`ni-category-catalog.csv`](./ni-category-catalog.csv). The
framework catalogue in `backend/app/core/payroll_framework.py` is generated from
it, and `GET /api/v1/framework` serves it under `ni_categories`. Tests:
`backend/tests/test_ni_category_catalog.py`.

## 1. Purpose

The category list used to hold eight letters. HMRC's full list is wider: it adds
Freeport and Investment Zone categories and state-pensioner and deferment variants.
Clients need the complete list, with a description and applicability for each, so
the frontend and integrations can show it without a code change.

## 2. Categories

Sixteen letters, from the gov.uk page
[Rates and thresholds for employers 2026 to 2027](https://www.gov.uk/guidance/rates-and-thresholds-for-employers-2026-to-2027).

| Letter | Treatment | Employee contributions | Upper secondary threshold |
|---|---|---|---|
| A | Standard | Standard | none |
| B | Reduced rate (married women and widows) | Reduced | none |
| C | Over State Pension age | Nil | none |
| D | Investment Zone, deferment | Standard, deferred | Freeport and Investment Zone |
| E | Investment Zone, reduced rate | Reduced | Freeport and Investment Zone |
| F | Freeport | Standard | Freeport and Investment Zone |
| H | Apprentice under 25 | Standard | Apprentice |
| I | Freeport, reduced rate | Reduced | Freeport and Investment Zone |
| J | Can defer National Insurance | Deferred | none |
| K | Investment Zone, state pensioner | Nil | Freeport and Investment Zone |
| L | Freeport, deferment | Deferred | Freeport and Investment Zone |
| M | Under 21 | Standard | Under 21 |
| N | Investment Zone | Standard | Freeport and Investment Zone |
| S | Freeport, state pensioner | Nil | Freeport and Investment Zone |
| V | Veteran in first civilian job | Standard | Veteran |
| Z | Under 21, can defer | Deferred | Under 21 |

The full description and applicability text for each letter is in the CSV.

## 3. New threshold

Eight of the new letters use the **Freeport and Investment Zone upper secondary
threshold** (`FIUST`): £481 per week, £2,083 per month, £25,000 per year. Employer
NI is nil up to it and 15% above it. The threshold is seeded in
[`ni-reference-data.csv`](./ni-reference-data.csv), and the rates in
[`ni-category-rates.csv`](./ni-category-rates.csv).

## 4. Acceptance criteria (from SNOV-378)

| Criterion | How it is met | Test |
|---|---|---|
| Categories cover standard, reduced, deferred, pension age, under-21, apprentice, veteran, Freeport, Investment Zone and exempt treatments | All sixteen letters, with a `group` and `employee_contributions` value per letter | `test_the_catalogue_covers_each_requested_treatment` |
| Each category carries its description and applicability | `description` and `applicability` on every row, served by the endpoint | `test_the_framework_endpoint_serves_descriptions_and_applicability` |
| Served through `GET /api/v1/framework` | `ni_categories` in `PayrollFrameworkRead` | same as above |
| Angular picks up new categories with no code change | The endpoint's list grows; the response shape is additive | `test_the_framework_endpoint_serves_descriptions_and_applicability` (shape); frontend not tested here |

## 5. What changed in the API

`ni_categories` items now carry `description` and `applicability` as well as
`code` and `label`. The change is additive, so existing clients that read only
`code` and `label` keep working.

## 6. Consistency checks

The tests also check that:

- the generated catalogue matches the CSV, field for field;
- every category has a rate row, and the rate matrix covers exactly the catalogue;
- each category's upper secondary threshold matches its rate row;
- letters with nil employee contributions have zero rates;
- every threshold code is a known one.

## 7. Scope and open items

1. **"Exempt" is not a word on the gov.uk page.** The ticket asks for exempt
   treatments. This catalogue treats nil employee contributions (letters C, K and
   S) as the exempt treatment. Confirm this mapping with HMRC guidance before the
   client sees it.
2. **Labels for A, B, C and J come from the framework catalogue.** The gov.uk page
   gives no label for them, so their wording is the existing catalogue wording,
   not HMRC's.
3. **Qualifying criteria are not on the rates page.** The Freeport, Investment Zone,
   deferment and state-pensioner descriptions say what the letter is for, not who
   qualifies. Those rules are HMRC's category guidance, not the rates page, and are
   not checked here.
4. **Letter G is not on the page.** It is not in the list, so it is not in the catalogue.
5. **Zone capture.** The employee record does not yet hold a Freeport or Investment
   Zone flag, so a Freeport letter can be stored but the engine cannot yet decide
   it applies. That is M5 engine work.
6. **Repository.** The ticket names `national-insurance`. The catalogue is kept in
   `core-data-model` on `feature/SNOV-378-Expanded-HMRC-NI-category`.
